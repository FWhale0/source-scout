import unittest, io, contextlib
from types import SimpleNamespace
from research import db, save, local, clean, valid, scan, index

class IndexTest(unittest.TestCase):
    def setUp(self):
        self.c=db(':memory:')
        self.id='a'*24
        self.card=[self.id,'质量因子研究','作者','b'*24]
        self.a=SimpleNamespace(topic='test',limit=10,term='质量',unread=True,author='',topic_only=True,scroll=1,new_only=True)

    def tearDown(self):self.c.close()

    def query(self):
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):local(self.c,self.a)
        return buf.getvalue()

    def test_topics(self):
        self.assertEqual(save(self.c,'test','质量',self.card),1)
        self.assertEqual(save(self.c,'two','质量',self.card),0)
        self.assertIn(self.id,self.query())
        self.c.execute("INSERT INTO marks VALUES('test',?,'跟进','')",(self.id,))
        self.assertFalse(self.query())
        self.a.topic='two'
        self.assertIn(self.id,self.query())

    def test_index(self):
        save(self.c,'test','质量',self.card)
        self.c.execute("UPDATE notes SET body='营运资本效率'")
        index(self.c,self.id)
        self.a.term='营运资本'
        self.assertIn(self.id,self.query())

    def test_scan(self):
        pages=iter([[self.card],[self.card,['c'*24,'新','作者','']]])
        ui=SimpleNamespace(cards=lambda:next(pages),scroll=lambda:None)
        with contextlib.redirect_stdout(io.StringIO()):scan(self.c,ui,self.a)
        self.assertEqual(self.c.execute('SELECT count(*) FROM notes').fetchone()[0],2)

    def test_clean(self):
        self.assertFalse(valid('../path'))
        self.assertEqual(clean('https://example.com/a?xsec_token=x'),'https://example.com/a')

class OCRTest(unittest.TestCase):
    def test_high_score_numbers(self):
        from research import review_page
        _,flags,lines=review_page("普通行\n收益率 7.8%\nY=X+1",[.99,.99,.99],True)
        self.assertEqual(len(lines),2)
        self.assertIn("数值或公式",lines[0])

    def test_low_and_empty(self):
        from research import review_page
        _,_,lines=review_page("普通行\n可疑行",[.99,.8499],True)
        self.assertEqual(lines,["行2 [低分 0.8499] 可疑行"])
        self.assertIn("未识别到文字",review_page("",[])[1])

    def test_old_cache(self):
        from research import review_page
        self.assertEqual(review_page("旧文本")[0],"未评分")
        self.assertEqual(review_page("第一行\n第二行",[.99])[0],"未评分")

    def test_cached_scores(self):
        from research import recognize,show_ocr
        import hashlib,json
        con=db(":memory:")
        key=hashlib.sha256(b"page").hexdigest()
        con.execute("INSERT INTO pages VALUES(?,?)",(key,"测试"))
        con.execute("INSERT INTO page_scores VALUES(?,?)",(key,"[0.61]"))
        pages,hashes=recognize(con,SimpleNamespace(slides=lambda n:[b"page",b"page"]),2)
        self.assertEqual(pages,["测试"])
        con.execute("INSERT INTO note_scores VALUES(?,?)",("id",json.dumps(hashes)))
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            show_ocr(con,dict(id="id",ocr=json.dumps(pages)),True)
        self.assertIn("低分 0.6100",buf.getvalue())
        con.close()

class DiscoveryTest(unittest.TestCase):
    def test_new_limit_and_route(self):
        con=db(':memory:')
        old=['a'*24,'old','','']
        new=['b'*24,'new','','']
        save(con,'old','old',old)
        pages=iter([[old],[old,new]])
        ui=SimpleNamespace(cards=lambda:next(pages),scroll=lambda:False)
        a=SimpleNamespace(topic='test',term='term',sort='latest',limit=1,new_only=True,scroll=1)
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):scan(con,ui,a)
        self.assertIn(new[0],buf.getvalue())
        self.assertNotIn(old[0],buf.getvalue())
        route=con.execute('select ordering,depth from routes where id=?',(new[0],)).fetchone()
        self.assertEqual(tuple(route),('latest',1))
        con.close()

    def test_stop_at_bottom(self):
        con=db(':memory:')
        scrolls=[]
        ui=SimpleNamespace(cards=lambda:[['a'*24,'title','','']],scroll=lambda:scrolls.append(1) or True)
        a=SimpleNamespace(topic='test',term='term',limit=10,new_only=True,scroll=20)
        with contextlib.redirect_stdout(io.StringIO()):scan(con,ui,a)
        self.assertEqual(len(scrolls),3)
        con.close()

    def test_seek_no_new_records(self):
        con=db(':memory:')
        opened=[]
        ui=SimpleNamespace(cards=lambda:[['a'*24,'title','','']],open_card=opened.append)
        a=SimpleNamespace(term='term',scroll=0)
        scan(con,ui,a,'a'*24)
        self.assertEqual(opened,['a'*24])
        self.assertEqual(con.execute('SELECT count(*) FROM notes').fetchone()[0],0)
        con.close()
