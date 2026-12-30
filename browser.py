"""Visible UI only. Own one temporary tab in the authorized dedicated browser."""
import base64, json, os, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import unquote
from contextlib import contextmanager
import websocket

HOME="https://www.xiaohongshu.com/explore"

def endpoint():
    port=os.getenv("XHS_CDP_PORT")
    if not port:
        file=os.getenv("XHS_CDP_PORT_FILE")
        if not file:
            cfg=Path.home()/".codex/skills/xiaohongshu-search/local.json"
            file=json.loads(cfg.read_text(encoding="utf-8-sig"))["port_file"]
        port=Path(file).expanduser().read_text(encoding="utf-8-sig").splitlines()[0]
    return "http://127.0.0.1:"+str(int(port))

@contextmanager
def tab(url=HOME):
    ep=endpoint()
    target=json.load(urlopen(Request(ep+"/json/new?"+url,method="PUT"),timeout=8))
    try:
        ws=websocket.create_connection(target["webSocketDebuggerUrl"],suppress_origin=True,timeout=12)
        try:
            ui=UI(ws)
            ui.wait("document.readyState!='loading' && location.hostname=='www.xiaohongshu.com'")
            yield ui
        finally:
            ws.close()
    finally:
        urlopen(ep+"/json/close/"+target["id"],timeout=5).close()

class UI:
    def __init__(self,ws):
        self.ws=ws
        self.seq=0

    def call(self,method,**params):
        self.seq+=1
        self.ws.send(json.dumps(dict(id=self.seq,method=method,params=params)))
        while True:
            msg=json.loads(self.ws.recv())
            if msg.get("id")==self.seq:
                if "error" in msg: raise RuntimeError("Browser command failed: "+method)
                return msg["result"]

    def js(self,exp):
        res=self.call("Runtime.evaluate",expression=exp,returnByValue=True)
        if "exceptionDetails" in res: raise RuntimeError("Page layout changed")
        return res["result"].get("value")

    def check(self):
        if self.js("""location.hostname!='www.xiaohongshu.com' ||
          [...document.querySelectorAll('.login-container,.login-modal,#captcha,.verify-container')].some(x=>x.getClientRects().length) ||
          /安全验证|访问频繁|请完成验证|请先登录后/.test(document.body?.innerText.slice(0,200))"""):
            raise RuntimeError("请在专用浏览器检查登录、验证或访问限制")

    def wait(self,exp):
        for _ in range(30):
            if self.js(exp): return
            time.sleep(.4)
        self.check()
        raise RuntimeError("等待页面超时，请检查专用浏览器")

    def search(self,query):
        self.wait("!!document.querySelector('#search-input')")
        self.check()
        self.js("document.querySelector('#search-input').select()")
        self.call("Input.insertText",text=query)
        time.sleep(.7)
        self.js("document.querySelector('.search-icon').click()")
        self.wait("location.pathname.startsWith('/search_result') && document.querySelector('section a.cover')!=null")
        time.sleep(2)
        self.check()
        value=self.js("new URL(location.href).searchParams.get('keyword')") or ""
        if query not in (value,unquote(value)):
            raise RuntimeError("搜索词未匹配")

    def sort(self,mode):
        if mode=='default':return
        label={'latest':'最新','likes':'最多点赞','comments':'最多评论','saves':'最多收藏'}[mode]
        target=self.js("""(()=>{const r=document.querySelector('.filter')?.getBoundingClientRect();
            return r && [r.x+r.width/2,r.y+r.height/2]})()""")
        if not target:raise RuntimeError('排序入口不可用')
        def hover():
            self.call('Input.dispatchMouseEvent',type='mouseMoved',x=target[0],y=target[1])
            time.sleep(.8)
        hover()
        pick="""[...document.querySelectorAll('.filters .tags')].find(x=>x.getClientRects().length && x.innerText.trim()=='%s')"""%label
        self.wait('!!'+pick)
        before=[c[0] for c in self.cards()][:8]
        self.js(pick+'.click()')
        time.sleep(2)
        self.check()
        self.call('Input.dispatchMouseEvent',type='mouseMoved',x=20,y=200)
        time.sleep(.6)
        hover()
        self.wait(pick+"?.classList.contains('active')")
        self.call('Input.dispatchMouseEvent',type='mouseMoved',x=20,y=200)
        time.sleep(.7)
        after=self.cards()
        if not after or before==[c[0] for c in after][:8]:
            raise RuntimeError('无法确认排序结果已更新，未收录本轮')

    def cards(self):
        self.check()
        return self.js(r"""Array.from(document.querySelectorAll('section.note-item')).map(x=>[
          x.querySelector('a.cover')?.pathname?.split('/').pop(),
          x.querySelector('.title')?.innerText||x.innerText.split('\n')[0],
          x.querySelector('.author .name,.author-wrapper .name')?.innerText||'',
          x.querySelector('a[href*="/user/profile/"]')?.pathname?.split('/').pop()||''])""")

    def scroll(self):
        bottom=self.js("""(()=>{let x=document.querySelector('section.note-item')?.parentElement;
        while(x && !(x.scrollHeight>x.clientHeight && /auto|scroll/.test(getComputedStyle(x).overflowY)))x=x.parentElement;
        x=x||document.scrollingElement;x.scrollBy(0,Math.max(440,x.clientHeight*1.6));return x.scrollTop+x.clientHeight>=x.scrollHeight-3})()""")
        time.sleep(1.5)
        return bottom

    def open_card(self,nid):
        click="""(()=>{const x=[...document.querySelectorAll('a.cover')].find(x=>x.pathname.endsWith('/%s'));
          if(!x)return false;x.click();return true})()"""%nid
        if not self.js(click):raise RuntimeError("笔记未加载")
        self.wait("location.pathname.endsWith('/%s') && !!document.querySelector('.note-detail-mask,#detail-desc,#detail-title')"%nid)
        time.sleep(2)
        self.check()

    def detail(self,limit,replies=0):
        expanded=0;stalled=0
        count="document.querySelectorAll('.comment-item .content').length"
        for _ in range(min(10,2+limit//6+replies) if limit else 0):
            self.check()
            n=self.js(count)
            if expanded<replies:
                clicked=self.js("""(()=>{const items=[...document.querySelectorAll('.comment-item')].slice(0,%d);
                  for(let x of document.querySelectorAll('.parent-comment .show-more')){
                    const parent=x.closest('.parent-comment')?.querySelector('.comment-item');
                    if(!parent || !items.includes(parent) || !x.getClientRects().length ||
                        !/^展开.*回复/.test(x.innerText.trim()))continue;
                    x.scrollIntoView({block:'center'});x.click();return true}
                  return false})()"""%max(0,limit-1))
                if clicked:
                    expanded+=1
                    time.sleep(1.5)
                    if self.js(count)<=n:break
                    continue
            if n>=limit:break
            if not self.js("""(()=>{let c=document.querySelector('.comments-container,.comments-el,.parent-comment');
              while(c && !(c.scrollHeight>c.clientHeight && /scroll|auto/.test(getComputedStyle(c).overflowY)))c=c.parentElement;
              if(!c||c===document.body)return false;c.scrollBy(0,Math.max(450,c.clientHeight));return true})()"""):break
            time.sleep(1.4)
            stalled=stalled+1 if self.js(count)<=n else 0
            if stalled>=2:break
        self.check()
        return self.js("""(()=>{const items=[...document.querySelectorAll('.comment-item')].filter(x=>x.querySelector('.content')).slice(0,%d);
          return [document.querySelector('#detail-title')?.innerText||'',
          document.querySelector('#detail-desc')?.innerText||'',
          items.map((x,i)=>{
            let root=x.closest('.parent-comment')?.querySelector('.comment-item');
            let k=items.indexOf(root);
            let level=x.classList.contains('comment-item-sub')?(k>=0 && k<i?'回复主楼'+(k+1):'回复，主楼未定位'):'主楼';
            return '['+(i+1)+' '+level+(x.querySelector('.xhs-tag-author')?' · 作者':'')+'] '+x.querySelector('.content').innerText.slice(0,600)
          })]})()"""%limit)

    def slides(self,limit):
        for i in range(limit):
            self.check()
            box=self.js("""(()=>{let x=document.querySelector('.swiper-slide-active img');if(!x||!x.naturalWidth)return null;
             let b=x.getBoundingClientRect();return {x:b.x+scrollX,y:b.y+scrollY,width:b.width,height:b.height,scale:1}})()""")
            if not box:return
            yield base64.b64decode(self.call("Page.captureScreenshot",format="png",clip=box,captureBeyondViewport=False)["data"])
            if i+1==limit or not self.js("""(()=>{let x=document.querySelector('.arrow-controller.right:not(.forbidden)');if(!x)return false;x.click();return true})()"""):return
            time.sleep(1.2)
