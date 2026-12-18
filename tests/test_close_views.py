"""盘后视图。隔离目录、模拟报源，不使用个人数据。"""
import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from quant_terminal import close_cache as cc, regime_scan as rg
from quant_terminal import board_rank as br, fuyao_limit as fl

DAY = '2026-12-18'
clock = dt.datetime(2026,12,18,18,30,tzinfo=dt.timezone(dt.timedelta(hours=8)))


class CloseViews(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.daily = self.path/'daily'
        self.daily.mkdir()
        self.f = self.daily/'SH600000.csv'
        self.f.write_bytes(b'date,o,c,h,l,v,total\n2026-12-18,1,2,3,1,200,45\n')
        for obj,key,val in [
            (cc,'STORE',self.path/'views'),(cc,'K',self.path),(cc,'daily_dir',lambda:self.daily),
            (cc,'_daily_state',{}),(cc,'now',lambda:clock),(cc,'_calendar',lambda sig:[]),
            (fl,'CACHE_DIR',str(self.path)),(fl,'_MEM',{}),(fl,'_SRC',{}),(fl,'_FETCH',{}),
            (fl,'_POOL_TOTAL',{}),(rg,'_C',{}),(rg,'_SERIES',{}),(rg,'_ML',{})]:
            p=patch.object(obj,key,val)
            p.start()
            self.addCleanup(p.stop)

    def test_session(self):
        for d,h,m,expected in [(18,9,14,'2026-12-17'),(18,9,15,''),(18,15,34,''),
                               (18,15,35,DAY),(19,11,11,DAY),(21,9,14,DAY),(21,9,30,'')]:
            with patch.object(cc,'now',return_value=clock.replace(day=d,hour=h,minute=m)):
                self.assertEqual(cc.session(),expected)

    def test_dependencies(self):
        def tokens():
            return cc.stamp('daily',check=True),cc.stamp('bars')
        original=tokens()
        os.utime(self.f,(1,1))
        self.assertEqual(original,tokens())
        self.f.write_bytes(self.f.read_bytes().replace(b',45',b',500'))
        cap=tokens()
        self.assertNotEqual(original[0],cap[0])
        self.assertEqual(original[1],cap[1])
        self.f.write_bytes(self.f.read_bytes().replace(b'200,',b'8100,'))
        self.assertNotEqual(cap[1],tokens()[1])
        cc._daily_state.clear()
        with patch.object(cc,'_bar_hash',side_effect=AssertionError('重读日线')):
            self.assertNotEqual(cap[1],tokens()[1])

    def test_atomic_replace_and_bad_file(self):
        for i in range(10):
            self.assertTrue(cc.put('view',str(i),dict(i=i)))
        self.assertEqual(len(list(cc.STORE.iterdir())),1)
        self.assertIsNone(cc.get('view','8'))
        self.assertEqual(cc.get('view','9'),dict(i=9))
        (cc.STORE/'view.json').write_bytes(b'{')
        self.assertIsNone(cc.get('view','9'))

    def test_regime_reload_and_force(self):
        def compute(span):
            rg._C.update(coverage_ok=True,lu_by_day={DAY:[]})
            return [dict(date=DAY)]
        with patch.object(rg,'_compute',side_effect=compute) as fn:
            self.assertTrue(rg.history(250)['complete'])
            rg._SERIES.clear()
            rg.history(250)
            self.assertEqual(fn.call_count,1)
            rg.history(250,force=True)
            self.assertEqual(fn.call_count,2)
            self.f.write_bytes(self.f.read_bytes()+b'2026-12-21,1,3,3,1,300,56\n')
            cc.dirty()
            rg.history(250)
            self.assertEqual(fn.call_count,3)

    def test_quotes_not_reloaded_after_restart(self):
        from quant_terminal import engine
        bars=[dict(close=1,volume=120),dict(date=DAY,close=2,high=3,low=1,volume=100,free=10,cap_f=1)]
        with patch.object(br,'_CACHE',dict(ts=0,key='',facts={})), \
             patch.object(br,'_RT',dict(ts=0,data={})), \
             patch.object(engine,'load_industry_concept_maps',return_value=({'600000':'I'},{})), \
             patch.object(br,'_tail_rows',return_value=bars) as tails, \
             patch.object(br,'_realtime_quotes',return_value={'600000':dict(qdate=DAY,price=2)}) as pull:
            self.assertTrue(br._facts())
            self.assertTrue(br._CACHE['final'])
            br._CACHE.update(facts={},key='')
            self.assertTrue(br._facts())
            self.assertEqual(pull.call_count,1)
            self.assertEqual(tails.call_count,1)

    def test_pool_cutoff_and_manual(self):
        f=self.path/'pool_limit-down-pool_20261218.json'
        f.write_bytes(b'[{"code":"000001"}]')
        def stamp(hour):
            t=clock.replace(hour=hour,minute=0).timestamp()
            os.utime(f,(t,t))
        stamp(16)
        pull=Mock(return_value=[dict(code='000002')])
        self.assertEqual(fl._cached_pool(fl.POOL_DOWN,DAY,pull)[0]['code'],'000001')
        self.assertFalse(pull.called)
        stamp(14)
        self.assertEqual(fl._cached_pool(fl.POOL_DOWN,DAY,pull)[0]['code'],'000002')
        with fl.manual_refresh(True):
            fl._cached_pool(fl.POOL_DOWN,DAY,pull)
        self.assertEqual(pull.call_count,2)

    def test_reader_does_not_wait_for_network(self):
        from quant_terminal import idx_store as ids, engine
        from concurrent.futures import ThreadPoolExecutor
        path = self.daily/'SH000001.csv'
        path.write_bytes(b'date,open,close,high,low,volume\n2026-12-18,1,2,3,1,100\n')
        with patch.object(engine,'_idx_fpath',return_value=str(path)), \
             patch.object(ids,'_MEM',{}), ThreadPoolExecutor(1) as executor:
            with ids._LK, engine._IDX_SYNC_LOCK:
                rows = executor.submit(ids.load,'sh000001').result(timeout=2)
        self.assertEqual(rows[0]['date'],DAY)

    def test_index_close_and_anomaly(self):
        from quant_terminal import idx_store as ids
        rows=[dict(date=DAY,volume=100,open=1,close=2,high=3,low=1)]
        self.assertTrue(ids.settled('sh000001',rows,DAY))
        self.assertFalse(ids.settled('sh000001',rows,'2026-12-21'))
        rows.append(dict(date=DAY,volume=1,open=1,close=1,high=1,low=1))
        self.assertFalse(ids.settled('sh000001',rows,DAY))
