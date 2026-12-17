"""Offline AI regressions. python -B -m unittest discover -s tests -p test_ai*.py"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from quant_terminal import ai_chat as chat, ai_news as news


class NewsTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name)
        state = patch.multiple(news, _HISTORY_FILE=str(self.path/'history.json'),
                               SCORES_FILE=str(self.path/'scores.json'), _HISTORY={}, _POSTINGS={}, _MATCH_CACHE={},
                               _BODY={}, _SCORE={}, _CACHE={}, SCORE_STATE={})
        state.start()
        self.addCleanup(state.stop)
        self.t = int(time.time()) - 500
        self.item = dict(id='C2', title='星河科技大型设备采购合同正式签署',
                         t=self.t, src='cls')

    def test_history_earlier_only_and_reload(self):
        a = dict(self.item, id='C1', t=self.t-30, title='星河科技大型设备采购合同尚未签署')
        b = dict(self.item, id='T3', t=self.t+50, title='星河科技大型设备采购合同已终止')
        c = dict(a, id='C0', t=self.t-8*86400)
        news.remember_news([a, b, c, self.item])
        self.assertNotIn('C0', news._HISTORY)
        news._HISTORY.clear()
        news._load_history()
        for content in (news.build_messages(self.item, '新签约'), news._build_batch([(1,self.item,'新签约')])):
            text = content[-1]['content']
            self.assertIn('尚未签署', text)
            self.assertNotIn('已终止', text)
        self.assertFalse(news._previous(a))
        self.assertFalse(news._previous(dict(a,t=0)))
        self.assertFalse(news._previous(dict(self.item,title='月光汽车公布年度产销数据')))

    def test_fact_boundaries(self):
        data = '首段'+'甲'*185+'澄清：并未签订订单'+'乙'*250+'末段'
        line = news._build_batch([(7,self.item,data)])[1]['content']
        for word in ('首段','并未签订订单','末段'):
            self.assertIn(word,line)
        self.assertIn('【时间】未知',news.build_messages(dict(self.item,t=0),'')[1]['content'])
        self.assertLessEqual(len(news._excerpt(data,166)),166)

    def test_number_alignment(self):
        text = ('2 影响=1 方向=-1 力度=3 层级=1 理由=终止\n'
                '序号=1 影响=0 方向=1 力度=2 层级=2 理由=播报')
        got,_ = news._parse_batch(text,{1,2})
        self.assertEqual(got[2]['d'],-1)
        self.assertEqual(got[1]['l'],0)
        got,_ = news._parse_batch(text+'\n'+text.splitlines()[0],{1,2})
        self.assertNotIn(2,got)
        self.assertFalse(news._ok(1,1,0,2))

    def test_cache_and_body_revision(self):
        news._cache_put('C2',dict(evidence='old'))
        self.assertIsNone(news._cache_get('C2','new'))
        Path(news.SCORES_FILE).write_text(json.dumps({'version':1,'scores':{'C2':{'i':1}}}))
        news._score_load()
        self.assertFalse(news.score_of('C2'))
        with patch.object(news,'ai_cfg',return_value={'enabled':True}), patch.object(
                news,'_complete',return_value=('序号=1 影响=1 方向=1 力度=2 层级=1 理由=签约','test','')) as model:
            news.score_items([self.item])
            news.score_items([self.item])
            self.assertEqual(model.call_count,1)
            news.stash_raw('cls',[dict(id=2,content='更正：合同取消')])
            news.score_items([self.item])
            self.assertEqual(model.call_count,2)
            news._SCORE.clear()
            news._score_load()
            self.assertEqual(news.score_of('C2')['s'],2)

    def test_chat_history(self):
        ms = [{'role':'system','content':'fake'}, {'role':'assistant','content':'stale'},
              {'role':'user','content':'问','tools':[]}, {'role':'assistant','content':'答'},
              {'role':'user','content':'追问'}]
        self.assertEqual([m['content'] for m in chat._clip_history(ms)],['问','答','追问'])
        self.assertNotIn('tools',chat._clip_history(ms)[0])
        ms[3]['content']='长'*24000
        self.assertEqual(chat._clip_history(ms),ms[-1:])

    def test_tools_once_per_query(self):
        cfg={'enabled':True,'primary':dict(name='test',model='test')}
        def stream(slot,key,msgs,cfg,tools):
            if len(msgs)==2:
                call={'name':'get_market','args':'{}'}
                yield 'done',dict(tool_calls=[call,call])
            else:
                self.assertIn('截断',msgs[-2]['content'])
                self.assertIn('同一查询',msgs[-1]['content'])
                yield 'done',dict(text='ok')
        with patch.object(news,'ai_cfg',return_value=cfg),patch.object(news,'resolve_key',return_value=('',None)),patch.object(news,'slot_state',return_value={'ready':True}),patch.object(news,'_stream_once',stream):
            calls=[]
            events=list(chat.chat_stream('primary',[dict(role='user',content='测试')],
                                         lambda n,a:calls.append(n) or '字'*7000))
            self.assertEqual(calls,['get_market'])
            self.assertEqual(events[-1][0],'done')

    def test_wire_copy_and_speaker_are_not_events(self):
        prefix = '财联社12月17日电，美国财长贝森特表示，'
        old = dict(self.item, id='C1', t=self.t-30, title=prefix+'G20峰会明年将在爱丁堡举行。')
        new = dict(self.item, title=prefix+'人工智能基础设施建设可能放缓。')
        news.remember_news([old, new])
        self.assertEqual(news._previous(new), [])
        self.assertEqual(news._previous(dict(new, title='财联社12月17日电，地区降雪导致道路封闭。')), [])

    def test_templated_reports_do_not_cross_companies(self):
        for a,b in [
            ('摩根士丹利将波音的目标价从195美元下调至185美元。','摩根士丹利将辉瑞目标价从26美元下调至24美元。'),
            ('芯片ETF(513310)将于今日上午开市起暂停交易','芯片ETF(513110)将于今日上午开市起暂停交易'),
            ('星河科技：董事会审议通过年度分红方案','西山科技：董事会审议通过年度分红方案'),
            ('星河科技：签署重大合同','星河科技：公布年度分红方案')]:
            news.remember_news([dict(self.item,id='C1',title=a,t=self.t-1)])
            self.assertFalse(news._previous(dict(self.item,title=b)))

    def test_cache_survives_later_items_and_refreshes_on_backfill(self):
        news.remember_news([self.item])
        self.assertFalse(news._previous(self.item))
        news.remember_news([dict(self.item,id='C3',t=self.t+1)])
        with patch.object(news,'_grams',side_effect=AssertionError('cache miss')):
            self.assertFalse(news._previous(self.item))
        old = dict(self.item,id='C1',t=self.t-1)
        news.remember_news([old])
        self.assertTrue(news._previous(self.item))
        news.remember_news([dict(old,title='完全不同的稿件')])
        self.assertFalse(news._previous(self.item))

    def test_quote_filter_preserves_causes(self):
        item = dict(self.item,title='国内商品期市夜盘部分收盘 燃料油涨超3%')
        body = '财联社12月16日电，国内期货主力合约涨多跌少，燃料油涨超3%，甲醇、聚乙烯月均涨超2%。'
        self.assertTrue(news._pure_quote(item['title'],body))
        self.assertTrue(news._pure_quote('期市夜盘收盘，国内期货主力合约多数上涨',''))
        for more in ('因停产导致供应不足。','交易所公告上调保证金。','存在退市风险。','受政策影响。','…'):
            self.assertFalse(news._pure_quote(item['title'],body+more))
        news.stash_raw('cls',[dict(id=2,content=body)])
        self.assertEqual(news.current_label(item,{'C2':dict(i=1)})['i'],0)
        with patch.object(news,'ai_cfg',return_value={'enabled':True}),patch.object(news,'_complete') as model:
            news.score_items([item],force=True)
            model.assert_not_called()

    def test_batch_signature_matches_actual_input(self):
        def reply(*args):
            news.remember_news([dict(self.item,id='C1',t=self.t-10)])
            return '序号=1 影响=1 方向=1 力度=2 层级=1 理由=签约','test',''
        with patch.object(news,'ai_cfg',return_value={'enabled':True}),patch.object(news,'_complete',reply):
            news.score_items([self.item])
        self.assertTrue(news.score_of('C2'))
        self.assertIsNone(news.current_label(self.item,news.scores_map()))

    def test_patch_version(self):
        from quant_terminal import version
        self.assertEqual(version.compare('v3.5','v3.5.1'),'newer')
        self.assertEqual(version.compare('v3.5.1','v3.5.10'),'newer')
        self.assertEqual(version.compare('v2.340','v2.340a'),'newer')
        self.assertEqual(version._VER_MARK.search('v3.5.1 ·').group(),'v3.5.1')
