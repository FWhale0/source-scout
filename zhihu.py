"""Read visible Zhihu content, including previously saved HTML. No private APIs."""
import re

from contextlib import contextmanager
from urllib.parse import urlsplit, urlencode, urljoin
from pathlib import Path

BASE = "https://www.zhihu.com"
ID = re.compile(r"zh:(?:p:[0-9]+|q:[0-9]+:a:[0-9]+)")
ARTICLE = ".Post-RichText,.Post-content .RichText,article .RichText"


def normalize(value):
    if ID.fullmatch(value):
        return value
    u = urlsplit(value)
    if u.scheme != "https" or u.netloc not in ("www.zhihu.com","zhuanlan.zhihu.com"):
        raise ValueError("仅支持知乎回答或专栏文章 HTTPS 链接")
    if u.netloc == "zhuanlan.zhihu.com":
        m = re.fullmatch(r"/p/([0-9]+)/?", u.path)
        if m:return "zh:p:"+m[1]
    else:
        m = re.fullmatch(r"/question/([0-9]+)/answer/([0-9]+)/?", u.path)
        if m:return f"zh:q:{m[1]}:a:{m[2]}"
    raise ValueError("请指定单条回答或文章链接")

def link(key):
    parts=normalize(key).split(":")
    if parts[1]=="p":return "https://zhuanlan.zhihu.com/p/"+parts[2]
    return BASE+"/question/"+parts[2]+"/answer/"+parts[4]

@contextmanager
def session(folder,login=False,offline=False):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        if offline:
            browser=p.chromium.launch(channel="msedge",headless=True)
            ctx=browser.new_context(java_script_enabled=False,service_workers="block")
            ctx.route("**/*",lambda route:route.abort())
        else:
            ctx=p.chromium.launch_persistent_context(str(folder/"zhihu-profile"),channel="msedge",
                    headless=not login,locale="zh-CN")
        try:
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(7000)
            yield page
        finally:
            if not login or ctx.pages:ctx.close()
            if offline:browser.close()

def check(page):
    intro=page.locator("body").inner_text()[:300]
    if "暂时限制本次访问" in intro or "您当前请求存在异常" in intro:
        raise RuntimeError("知乎暂时限制本次访问，已停止读取，请稍后在专用浏览器检查")
    if urlsplit(page.url).hostname not in ("www.zhihu.com","zhuanlan.zhihu.com"):
        raise RuntimeError("知乎跳转到其他站点，已停止")
    if ("安全验证" in page.title() or "/signin" in page.url or
        page.locator(".SignFlow,.Captcha,.SignContainer").first.is_visible() or
        "请您登录后查看更多" in page.locator("body").inner_text()[:300]):
        raise RuntimeError("知乎要求登录或验证，请使用 xhs login --source zhihu 在独立 Edge 中手动完成")

def navigate(page,url):
    page.goto(url,wait_until="domcontentloaded",timeout=30000)
    page.wait_for_timeout(1800)
    check(page)

def text(root,selector):
    x=root.locator(selector).first
    return x.inner_text().strip() if x.count() else ""

def cards(page):
    result={}
    for item in page.locator(".SearchResult-Card,.SearchResult-item,.List-item .ContentItem").all():
        a=item.locator("h2 a[href],.ContentItem-title a[href]").first
        if not a.count():continue
        try:key=normalize(urljoin(BASE,a.get_attribute("href") or ""))
        except ValueError:continue
        title=a.inner_text().strip()
        if title:result[key]=[key,title,text(item,".AuthorInfo-name"),""]
    return list(result.values())

def search(page,a,store):
    navigate(page,BASE+"/search?"+urlencode({"type":"content","q":a.term}))
    seen=set()
    added=stale=0
    for depth in range(a.scroll+1):
        check(page)
        previous=len(seen)
        for card in cards(page):
            if card[0] in seen:continue
            seen.add(card[0])
            fresh=store(card)
            added+=fresh
            if fresh or not a.new_only:print(*card[:3])
            if (added if a.new_only else len(seen))>=a.limit or len(seen)>=200:break
        stale=stale+1 if len(seen)==previous else 0
        if (added if a.new_only else len(seen))>=a.limit or len(seen)>=200 or stale>=3 or depth==a.scroll:break
        page.mouse.wheel(0,1000)
        page.wait_for_timeout(1400)
    if not seen:raise RuntimeError("没有可确认的回答或专栏链接，检查登录和网页结构")
    print(f"知乎本轮 {len(seen)} 新增 {added} 已收录 {len(seen)-added} 滚动 {depth}")

def root_for(page,key):
    if key.startswith("zh:p:"):return page.locator("body")
    ident=key.split(":")[-1]
    roots=page.locator(".AnswerItem")
    for item in roots.all():
        if item.locator(f'a[href$="/answer/{ident}"],meta[itemprop="url"][content$="/answer/{ident}"]').count():
            return item
    if roots.count()==1 and not roots.first.locator('meta[itemprop="url"],a[href*="/answer/"]').count():
        return roots.first
    raise RuntimeError("无法唯一定位回答，已停止")

def extract(page,key):
    root=root_for(page,key)
    title=text(page,"h1.QuestionHeader-title,h1.Post-Title,h1")
    body=root.locator(ARTICLE if key.startswith("zh:p:") else ".RichContent-inner,.RichText").first
    if not body.count() or not body.inner_text().strip():
        raise RuntimeError("未读取到正文，不覆盖缓存")
    if root.locator("button.ContentItem-expandButton:visible").count():
        raise RuntimeError("回答折叠，未保存截断正文")
    return root,body,title or page.title(),text(root,".AuthorInfo-name,.UserLink-link")

def comments(page,root,limit,offline=False):
    if not limit:return []
    if not offline:
        btn=root.locator('button:visible').filter(has_text=re.compile(r'^\s*(?:查看全部\s*)?[0-9,]+\s*条评论\s*$')).first
        if not btn.count():return []
        btn.click()
        page.wait_for_timeout(1400)
        check(page)
    items=page.locator(".CommentContent,.CommentItem-content,.CommentListV2 .RichText,.Comments-container .RichText,[role=dialog] .RichText")
    results=[]
    for item in items.all():
        if not item.is_visible() or item.locator(".CommentContent,.RichText").count():continue
        line=item.inner_text().strip()
        if line:results.append(line)
        if len(results)>=limit:break
    return results

class Images:
    def __init__(self,page,body):
        self.page=page
        self.body=body

    def slides(self,limit):
        for image in self.body.locator("img").all()[:limit]:
            image.scroll_into_view_if_needed()
            self.page.wait_for_timeout(600)
            check(self.page)
            if image.is_visible() and image.evaluate("x=>x.complete && x.naturalWidth>0"):
                yield image.screenshot(timeout=5000)

def load_html(page,path,key):
    data=Path(path).read_text(encoding="utf-8-sig")
    if "<meta" in data.lower() and re.search(r'http-equiv\s*=\s*["\x27]?refresh',data,re.I):
        raise ValueError("拒绝自动跳转页面")
    page.set_content(data,wait_until="domcontentloaded")
    canonical=page.locator('link[rel="canonical"]').first
    if not canonical.count() or normalize(canonical.get_attribute("href") or "")!=key:
        raise ValueError("保存页面的 canonical 链接缺失或与指定 ID 不一致")
