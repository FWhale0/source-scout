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
