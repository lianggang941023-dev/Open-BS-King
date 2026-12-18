"""三种战绩视图和终端模型选择回归。全部离线，不访问个人配置。"""
import unittest
from unittest.mock import patch
from quant_terminal import auction_hist as hist, auction_hist2 as strong
from quant_terminal import ai_chat, ai_news as ai, news_dedup, board_rps_ai as rps


class Reports(unittest.TestCase):
    def test_yesterday_amount_no_imputation(self):
        for amount, group in [(None,'缺数据'),(0,'＜100万'),(1000000,'100–300万'),
                              (5000000,'500–1000万'),(30000000,'≥3000万')]:
            self.assertEqual(hist._labels({'amt':80000000,'yamt':amount},'yamount'), [group])

    def test_default_gate_and_estimate(self):
        row = dict(code='000001', date='2026-12-17', r1o=None, r1c=None,
                   estimate=1, grade='观察', gate=True)
        with patch.object(hist, 'build_records', return_value=([row,dict(row,gate=False)],{'dates':[row['date']]})):
            self.assertEqual(hist.rating_stats()['estimated'],1)
            out = hist.rating_stats(estimate=False)
            self.assertEqual((out['pending'],out['total']['n'],out['rows_total']),(1,0,1))

    def test_source_and_dates(self):
        row = dict(code='000001', date='2026-12-17', r1o=2, r1c=-1, tier='h15', src='w2s')
        pad = dict(row, date='2026-12-10', src='pad')
        dates = dict(w2s=[row['date']],pad=[pad['date']],all=[row['date'],pad['date']])
        d = hist.strength_stats({'group':'source','source':'w2s'},[row,pad],dates)
        self.assertEqual((d['sessions'],d['pads'],d['total']['n']),(1,0,1))
        d = hist.strength_stats({'group':'source','pick':'打板补录'},[row,pad],dates)
        self.assertEqual((d['pads'],d['rows_total'],d['total']['n']),(1,1,2))
        self.assertEqual(d['rows'][0]['src'],'pad')

    def test_suspension(self):
        bars = [dict(date=str(i),close=10,open=10,vol=2) for i in range(21)]
        bars += [dict(date='T',close=10,open=10,vol=1),dict(date='T+2',open=12,close=12,vol=1)]
        with patch.object(strong,'_kl',return_value=bars),patch.object(strong,'_judge',return_value=('弱转强',False,2)):
            r,_=strong._judge_one('000001','T',{},'T+1')
            self.assertIsNone(r['r1o'])
            self.assertIsNone(r['r1c'])

    def test_prediction_independent_denominators(self):
        r = dict(date='2026-12-15',code='000001',repair_hit=1,r1c=2,r2o=None)
        rows = [r,dict(r,code='000002',repair_hit=0,r1c=-2,r2o=1),
                dict(r,code='000003',repair_hit=None,r1c=None)]
        d = hist.prediction_stats({'group':'repair'},rows,[r['date']])
        t = d['total']
        self.assertEqual((t['n'],t['close']['n'],t['signals'],d['pending']),(2,1,2,1))
        self.assertEqual((t['win'],t['close']['win'],t['hit_rate']),(50,100,50))
        self.assertEqual(d['stats'][0]['label'],'缺数据')


class Routing(unittest.TestCase):
    def setUp(self):
        self.cfg = {s:dict(name=s,key='fixture',model='model',base='http://localhost') for s in ai.SLOTS}
        self.cfg.update(enabled=True, order=['backup','local','primary'],max_tokens=100,timeout=1)
        self.seen = []
        self.msg = [{'role':'user','content':'hello'}]
        self.mode = ''
        for name, fn in [('ai_cfg',lambda:self.cfg),('_stream_once',self.stream),('_cache_put',lambda *a:None)]:
            p=patch.object(ai,name,fn)
            p.start()
            self.addCleanup(p.stop)

    def stream(self,slot,*args,**kwargs):
        s = slot['_slot']
        self.seen.append(s)
        if self.mode=='tool' and len(self.seen)==1:
            yield 'done',dict(tool_calls=[dict(id='x',name='search_stock',args='{}')])
            return
        if s=='backup':
            if self.mode=='partial':
                yield 'delta',{'text':'part'}
            raise ai._AIErr('net','offline')
        yield 'done',dict(text='OK')

    def chat(self,s):
        return list(ai_chat.chat_stream(s,self.msg,lambda *a:'fixture'))

    def test_order(self):
        for run in [lambda:self.chat('auto'),lambda:list(ai._run_chain('fixture',self.msg,self.cfg)),
                    lambda:ai._complete(self.msg,self.cfg,100),
                    lambda:ai._complete(self.msg,self.cfg,100,news_dedup._ai_slots(self.cfg))]:
            self.seen.clear()
            run()
            self.assertEqual(self.seen,['backup','local'])
        self.assertEqual(ai.chain_order({'order':['bad']}), ai.DEFAULT_ORDER)

    def test_auto_meta_and_manual(self):
        reply=self.chat('auto')
        self.assertEqual([e for e,p in reply],['meta','done'])
        self.assertEqual(reply[0][1]['slot'],'local')
        self.seen.clear()
        self.assertEqual(self.chat('backup')[-1][0],'err')
        self.assertEqual(self.seen,['backup'])

    def test_no_replay_after_output_or_tool(self):
        self.mode='partial'
        self.assertEqual(self.chat('auto')[-1][0],'err')
        self.assertEqual(self.seen,['backup'])
        self.seen.clear()
        self.mode='tool'
        self.assertEqual(self.chat('auto')[-1][0],'err')
        self.assertEqual(self.seen,['backup','backup'])

    def test_rps_and_local(self):
        self.cfg['backup']['name']='DeepSeek'
        self.assertIsNone(rps.rps_slot(self.cfg))
        self.cfg['primary']['model']='deepseek-flash'
        self.assertEqual(rps.rps_slot(self.cfg),'primary')
        self.assertEqual(len(ai._proxy_routes('http://127.0.0.1:8811/v1')),1)
        self.assertEqual(len(ai._proxy_routes('https://example.org')),2)
        self.cfg['enabled']=False
        self.assertEqual(self.chat('auto')[-1][1]['code'],'disabled')
        self.assertFalse(self.seen)
