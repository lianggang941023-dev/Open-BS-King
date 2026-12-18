"""多模式选股存档、独立统计、日期与缺失因子。"""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from quant_terminal import stock_profiles as profiles, trend_hist as hist


class StockArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = datetime(2026, 12, 18, 16)
        index = self.root/'kline_data/index_daily'
        index.mkdir(parents=True)
        (index/'SH000001.csv').write_bytes(b'date,open,close,high,low,volume\n2026-12-18,10,10,11,9,100\n')

    def capture(self, mode, lane='', **kw):
        return hist.capture({}, dict(code='600000',name='测试',price=10,**kw),
                            mode, lane, '2026-12-18')

    def record(self, mode, rows):
        return hist.record(rows, 'auto', 3, dict(pool=100,quoted=100), now=self.now,
                           mode=mode, folder=self.root/mode, root=self.root)

    def report(self, mode, **kw):
        return hist.report(dict(rank='1', **kw), folder=self.root/mode,
                           root=self.root, now=self.now, mode=mode)

    def test_lanes_are_separate_before_dedup(self):
        for mode in ('dragon', 'wave'):
            lanes = profiles.LANES[mode]
            rows = [self.capture(mode, key, score=i, gap=i, signal='企稳') for i,key in enumerate(lanes)]
            self.assertTrue(self.record(mode,rows)['usable'])
            self.record(mode,rows)
            for i,key in enumerate(lanes):
                d = self.report(mode, lane=key)
                self.assertEqual(d['total']['count'],1)
                self.assertEqual(d['total']['pending'],1)
                self.assertEqual(d['rows'][0]['score' if mode=='dragon' else 'line_gap'],i)
                self.assertEqual(d['lane'],key)
                self.assertEqual(d['damaged'],0)
        self.assertIn('days_since', self.report('dragon',lane='pullback')['labels'])
        self.assertNotIn('days_since', self.report('dragon',lane='dragon')['labels'])

    def test_empty_other_lane_and_bad_dates(self):
        self.record('wave',[self.capture('wave','low|close')])
        d=self.report('wave',lane='low|low')
        self.assertEqual((d['sessions'],d['total']['count']), (1,0))
        self.assertFalse(self.record('wave',[self.capture('wave','other')])['usable'])
        row=self.capture('smart',kind='不破开')
        row['kline_date']='2026-12-17'
        self.assertFalse(self.record('smart',[row])['usable'])
        self.assertEqual(self.report('smart')['sessions'],0)

    def test_modes_defaults_and_groups(self):
        self.assertEqual(len(set(hist.directory(k) for k in profiles.NAMES)),9)
        with self.assertRaises(ValueError):
            hist.directory('../scan')
        for mode,default in dict(smart='kind',ai='peak_label',rebound='variant_tx',
                                 glue='glue',wave='line_gap',dragon='score',
                                 **{'100':'base','55':'headroom','20':'headroom'}).items():
            d=self.report(mode,group='invalid',lane='invalid')
            self.assertEqual(d['group'],default)
            self.assertTrue(all(k in d['labels'] for k in d['primary']))
            self.assertTrue(d['rank'])
        self.assertEqual(self.report('55')['labels']['headroom'],'距100日峰')
        self.assertEqual(self.report('20')['labels']['headroom'],'距55日峰')
        self.assertEqual(self.report('glue')['units']['vol_ratio'],'倍')
        self.assertEqual(self.report('smart')['units']['vol_ratio'],'%')

    def test_missing_vs_real_zero_and_minutes(self):
        self.record('ai',[self.capture('ai',zhaban=0)])
        self.assertIsNone(self.report('ai')['rows'][0]['zhaban'])
        row = profiles.numbers('ai',dict(first_time='09:35:00',lianban=1,zhaban=0))
        self.assertEqual((row['zhaban'],row['first_min']), (0,575))
        self.assertEqual(profiles.numbers('wave',dict(gap=0))['line_gap'],0)

