import unittest
from types import SimpleNamespace
from unittest.mock import patch
import research
import sources


class SourceTests(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(sources.gh_id('https://github.com/Org/Repo/issues/2#x'),'gh:org/repo/issues/2')
        for path in ['org/..','https://example.org/org/repo','org/repo/pull/1']:
            with self.assertRaises(ValueError):
                sources.gh_id(path)

    @patch('sources.zh_get')
    def test_quota(self,get):
        for rows in [[],[dict(APIID='zhihu_search',RemainingQuota=1)]]:
            get.reset_mock()
            get.return_value=rows
            with self.assertRaises(RuntimeError):
                list(sources.zh_search('term',None,20,'fixture'))
            self.assertEqual(get.call_count,1)

    @patch('sources.zh_get')
    def test_summary(self,get):
        get.side_effect=[[dict(APIID='zhihu_search',RemainingQuota=3)],
                         dict(Items=[dict(Url='https://zhuanlan.zhihu.com/p/595717883',ContentText='sample')])]
        rows=list(sources.zh_search('term','likes',20,'fixture'))
        self.assertEqual(rows[0][0],'zh:p:595717883')
        self.assertEqual(get.call_args.args[1]['Count'],10)

    @patch('sources.gh_get')
    def test_cache(self,get):
        con=research.db(':memory:')
        self.addCleanup(con.close)
        args=SimpleNamespace(term='gh:org/repo',topic='demo',comments=0,refresh=False,
            source='github',issues=False,sort=None,limit=1,new_only=False,preview=0)
        get.return_value=dict(encoding='base64',content='Ym9keQ==')
        research.gh_fetch(con,args)
        research.gh_fetch(con,args)
        self.assertEqual(get.call_count,1)
        get.return_value=dict(items=[dict(html_url='https://github.com/org/repo',full_name='org/repo',
            owner=dict(login='org'),description='summary')],total_count=1)
        research.api_search(con,args)
        self.assertEqual(con.execute('select body from notes').fetchone()[0],'body')
        self.assertEqual(con.execute("select count(*) from idx where idx match 'body AND summary'").fetchone()[0],1)
