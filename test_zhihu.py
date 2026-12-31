import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from importlib.util import find_spec

import research
import zhihu

URL="https://www.zhihu.com/question/12/answer/34"
HTML="""<link rel="canonical" href="https://www.zhihu.com/question/12/answer/34">
<h1 class="QuestionHeader-title">盈利稳定性</h1>
<script>document.body.innerHTML='bad'</script>
<div class="AnswerItem"><a href="/question/12/answer/56">其它</a><div class="RichText">其它回答</div></div>
<div class="AnswerItem"><meta itemprop="url" content="https://www.zhihu.com/question/12/answer/34">
<div class="RichContent-inner"><div class="RichText">目标回答正文</div></div></div>
<div class="Comments-container"><div class="RichText">第一条评论</div><div class="RichText">第二条评论</div></div>"""

class Routes(unittest.TestCase):
    def test_roundtrip(self):
        for url in (URL,"https://zhuanlan.zhihu.com/p/34"):
            self.assertEqual(zhihu.link(zhihu.normalize(url+"?a=b#c")),url)
        self.assertNotEqual(zhihu.normalize(URL),zhihu.normalize("https://zhuanlan.zhihu.com/p/34"))

    def test_invalid(self):
        for url in [URL.replace("zhihu.com","zhihu.com.evil"),"file:///a","zh:p:a","https://www.zhihu.com/question/123"]:
            with self.assertRaises(ValueError):zhihu.normalize(url)

@unittest.skipUnless(find_spec('playwright'),'需要安装 zhihu 附加依赖')
class Pages(unittest.TestCase):
    def test_cards_and_post(self):
        with tempfile.TemporaryDirectory() as d,zhihu.session(Path(d),offline=True) as page:
            page.set_content("""<div class="SearchResult-Card"><h2><a href="/question/12/answer/34?utm=x">标题</a></h2></div>
            <div class="SearchResult-Card"><h2><a href="/question/12">无回答</a></h2></div>
            <div class="SearchResult-Card"><h2><a href="https://zhuanlan.zhihu.com/p/88">专栏</a></h2></div>""")
            self.assertEqual([x[0] for x in zhihu.cards(page)],['zh:q:12:a:34','zh:p:88'])
            page.set_content('<article><h1>专栏标题</h1><div class="Post-RichText">测试正文</div></article>')
            self.assertEqual(zhihu.extract(page,'zh:p:88')[1].inner_text(),'测试正文')
            f=Path(d)/'a.html'
            f.write_text(HTML,encoding='utf8')
            with self.assertRaises(ValueError):zhihu.load_html(page,f,'zh:q:12:a:89')

    def test_import_cache(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'a.html'
            f.write_text(HTML,encoding='utf8')
            a=SimpleNamespace(term='zh:q:12:a:34',html=f,refresh=False,ocr=0,comments=1,topic='example')
            con=research.db(':memory:')
            research.zh_fetch(con,a,Path(d))
            row=con.execute('SELECT * FROM notes').fetchone()
            self.assertEqual(row['body'],'目标回答正文')
            self.assertEqual(row['comments'],'第一条评论')
            self.assertEqual(con.execute("SELECT count(*) FROM idx WHERE idx MATCH '目标回答'").fetchone()[0],1)
            a.html=None
            with patch('zhihu.session',side_effect=AssertionError):research.zh_fetch(con,a,Path(d))
            con.close()

    def test_online_adapter_locally(self):
        import io,contextlib
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            def serve(route):
                html="""<div class="SearchResult-Card"><h2><a href="/question/12/answer/34">回答</a></h2></div>
                <div style="height:3000px"></div>
                <script>window.onscroll=()=>document.body.insertAdjacentHTML('beforeend',
                '<div class="SearchResult-Card"><h2><a href="https://zhuanlan.zhihu.com/p/88">文章</a></h2></div>')</script>"""
                if '/answer/' in route.request.url:
                    html=HTML.replace("<script>document.body.innerHTML='bad'</script>","").replace('目标回答正文',
                        """目标回答正文<img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='520' height='120'%3E%3Crect width='100%25' height='100%25' fill='white'/%3E%3Ctext x='20' y='75' font-size='48'%3EROE 15%25%3C/text%3E%3C/svg%3E">""")
                route.fulfill(content_type='text/html; charset=utf-8',body=html)
            page.route('**/*',serve)
            a=SimpleNamespace(term='测试',new_only=True,scroll=2,limit=1)
            keys=[]
            def store(card):
                keys.append(card[0])
                return int(card[0]=='zh:p:88')
            with contextlib.redirect_stdout(io.StringIO()):zhihu.search(page,a,store)
            self.assertEqual(keys,['zh:q:12:a:34','zh:p:88'])
            zhihu.navigate(page,URL)
            body=zhihu.extract(page,zhihu.normalize(URL))[1]
            if find_spec('rapidocr_onnxruntime'):
                con=research.db(':memory:')
                pages,_=research.recognize(con,zhihu.Images(page,body),1)
                self.assertIn('15',pages[0])
                con.close()
            browser.close()

class AccessTest(unittest.TestCase):
    def test_access_restricted(self):
        from unittest.mock import Mock
        page=Mock()
        page.locator.return_value.inner_text.return_value='{"error":{"message":"您当前请求存在异常，暂时限制本次访问。"}}'
        with self.assertRaisesRegex(RuntimeError,'知乎暂时限制'):
            zhihu.check(page)
