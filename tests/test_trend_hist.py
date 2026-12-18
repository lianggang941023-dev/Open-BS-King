"""主升战绩端到端测试。行情、扫描日期、档位、存档目录均独立于实际终端。"""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quant_terminal import engine, trend_hist as hist


class TrendReportTests(unittest.TestCase):
    friday = '2026-12-11'
    monday = '2026-12-14'
    tuesday = '2026-12-15'
    wednesday = '2026-12-16'

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'data_archive' / 'scan_100'
        self.daily = self.root / 'kline_data' / 'daily'
        self.daily.mkdir(parents=True)
        indices = self.root / 'kline_data' / 'index_daily'
        indices.mkdir()
        self.days = [self.friday, self.monday, self.tuesday, self.wednesday]
        self.header = 'date,open,close,high,low,volume\n'
        (indices / 'SH000001.csv').write_bytes((self.header + ''.join(
            f'{d},100,100,101,99,100\n' for d in self.days)).encode())

    def bars(self, code, end, entry='10,10,10.4,9.7,500'):
        text = self.header + f'{self.friday},10,10,10.4,9.5,200\n'
        if entry:
            text += f'{self.monday},{entry}\n'
        text += f'{self.tuesday},10,{end},11,9,400\n{self.wednesday},10,9.5,10,9.2,500\n'
        (self.daily / f'SH{code}.csv').write_bytes(text.encode())

    def sample(self, code='600001', day=None, base=24, **overrides):
        # 列表扁平字段与引擎原始通道同时传入，验证总分、基础分和加分互相独立。
        raw = dict(kline_date=day or self.friday, kline_close=10, is_valid=True, breakout_age=0,
                   pool_hits=['百日新高', '趋势选股'], breakout={'channel': {'dist_atr': -.3}},
                   m4_verify={'passed': 3}, discipline={'time_stop_days': 10})
        summary = dict(code=code, name='样本', price=10, cons_base_score=base, cons_bonus=4,
                       cons_score=base + 4, score_detail={'quality': 6, 'v_breakout': 2, 'v_shrink': 1},
                       dm_signal='BREAKOUT', dm_confidence=4, gap_atr=.3, sync_pct=70,
                       dist_pct=-1, body_pct=60, sector_status='强多头', sector_strength=2.5,
                       sector_src='sector', ind_t='强多头', con_t='强多头', bias_val=12, m4_passed=3)
        summary.update(overrides)
        return hist.capture(raw, summary)

    def record(self, rows, day=None, at='16:20', lines='4', pool='auto', quoted=10, **kw):
        stamp = datetime.fromisoformat((day or self.friday) + 'T' + at)
        return hist.record(rows, pool, lines, {'pool': 10, 'quoted': quoted},
                           root=self.root, folder=self.folder, now=stamp, **kw)

    def report(self, day=None, **qs):
        return hist.report({'horizon': '2', **qs}, root=self.root, folder=self.folder,
                           now=datetime.fromisoformat((day or self.wednesday) + 'T16:30'))

    def test_actual_engine_result_keeps_source_fields(self):
        q = engine.QuantEngine.__new__(engine.QuantEngine)
        q.account = 200000
        q.sector_returns = {}
        end = datetime.fromisoformat(self.friday)
        bars = []
        for i in range(260):
            c = 10 + i / 100
            bars.append(dict(date=(end - timedelta(days=259 - i)).date().isoformat(),
                             open=c - .01, high=c + .10, low=c - .10, close=c, volume=1000))
        bars[-4].update(high=13, close=12.9, volume=2100)
        bars[-1].update(high=13.1, close=13, volume=1800)
        hits = ['百日新高', '趋势选股', '寻找趋势龙']
        raw = q.scan_single('SH600001', {'pool_hits': hits}, 13, 1, '100', kline_override=bars)
        self.assertTrue(raw['is_valid'])
        c = raw['consensus']
        flat = dict(code=raw['code'], name='样本', price=raw['price'], cons_score=c['score'],
                    cons_base_score=c['base_score'], cons_bonus=c['bonus'], score_detail=c['score_detail'],
                    dm_signal=raw['breakout']['signal'], dm_confidence=raw['breakout']['confidence'])
        self.record([hist.capture(raw, flat)])
        row = self.report()['rows'][0]
        self.assertEqual((row['hits'], row['age'], row['v_breakout']), ('＋'.join(hits), 3, 3))
        self.assertEqual(row['score'], row['base'] + row['bonus'])
        self.assertEqual(row['kline_date'], self.friday)

    def test_settlement_uses_next_open_no_mutation_and_no_lookahead(self):
        self.record([self.sample()])
        path, = self.folder.glob('100_*.json')
        before = path.read_bytes()
        self.bars('600001', 10.5)
        pending = self.report(day=self.monday)
        self.assertEqual((pending['total']['pending'], pending['total']['n']), (1, 0))
        self.assertIsNone(pending['total']['win'])
        self.assertIsNone(pending['rows'][0]['ret'])
        row = self.report()['rows'][0]
        self.assertEqual((row['entry_date'], row['exit_date']), (self.monday, self.tuesday))
        self.assertAlmostEqual(row['ret'], 5)
        self.assertAlmostEqual(self.report(horizon='3')['total']['avg'], -5)
        self.assertEqual(self.report(horizon='5')['total']['pending'], 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn(b'"ret":', before)

    def test_phase_lines_source_dedup_and_multiple_days(self):
        self.record([self.sample(base=16)], at='10:00')
        self.record([self.sample(base=22)], at='15:42')
        self.record([self.sample(base=24)], at='16:11', lines='3', source='eod')
        self.record([self.sample(base=25)], at='17:01', pool='file')
        self.record([self.sample(day=self.monday, base=23)], day=self.monday)
        data = self.report(group='date')
        self.assertEqual(data['sessions'], 2)
        self.assertEqual([r['base'] for r in data['rows']], [23, 24])
        self.assertEqual(self.report(phase='live')['rows'][0]['base'], 16)
        self.assertEqual(self.report(lines='4', phase='close')['rows'][1]['base'], 22)
        self.assertEqual(self.report(lines='3')['rows'][0]['source'], 'eod')
        self.assertEqual(self.report(pool='file')['rows'][0]['base'], 25)
        self.assertEqual(self.report(pool='all')['rows_total'], 2)
        self.assertEqual(self.report(lines='6')['sessions'], 0)
        self.assertEqual(len(list(self.folder.glob('100_*.json'))), 5)

    def test_no_quote_empty_pool_stale_review_and_incomplete_signal_do_not_displace(self):
        self.record([self.sample(base=23)])
        self.assertTrue(hist.has_close(self.friday, self.folder))
        bad = hist.capture({}, {'code': '600002'})
        for row, opts in [(self.sample(), {'quoted': 0}), (self.sample(), {'pool_size': 0}),
                          (self.sample(day='2026-12-10'), {}), (bad, {}),
                          (self.sample(), {'day': '2026-12-12'})]:
            self.assertFalse(self.record([row], at='18:00', **opts)['usable'])
        self.assertFalse(hist.has_close('2026-12-12', self.folder))
        sample = self.report()
        self.assertEqual(sample['sessions'], 1)
        self.assertEqual(sample['rows'][0]['base'], 23)
        self.assertEqual(sample['inactive'], 5)

    def test_filters_and_groups_use_frozen_fields_and_valid_denominators(self):
        self.record([self.sample(), self.sample('600002', base=23, dist_pct=5, sector_src='self20'),
                     self.sample('600003', base=17, dist_pct=5.1, dm_signal='PULLBACK'),
                     self.sample('600004', base=11, dm_signal='NEAR_HIGH'),
                     self.sample('600005', base=6, gap_atr=None)])
        self.bars('600001', 10.5)
        self.bars('600002', 10)
        self.bars('600003', 9.5)
        self.bars('600004', 10.5, entry=None)
        self.bars('600005', 11, entry='11,11,11,11,500')
        d = self.report(group='base', rank='1')
        self.assertEqual((d['total']['n'], d['total']['wins'], d['total']['locked'],
                          d['total']['missing']), (3, 1, 1, 1))
        self.assertAlmostEqual(d['total']['win'], 100 / 3)
        self.assertAlmostEqual(d['total']['avg'], 0)
        rank = {s['key']: s for s in d['rank']}
        self.assertAlmostEqual(rank['base']['ret_rho'], 1)
        self.assertEqual(rank['strength']['n'], 2)
        self.assertIsNone(rank['strength']['ret_rho'])
        self.assertEqual(self.report(group='rainbow', pick='彩虹')['rows_total'], 4)
        self.assertEqual(self.report(group='signal', pick='回踩')['rows'][0]['code'], '600003')
        self.assertEqual(self.report(group='hits')['stats'][0]['label'], '百日新高＋趋势选股')
        for key in hist.LABELS:
            with self.subTest(group=key):
                r = self.report(group=key, rows='0')
                self.assertEqual(r['group'], key)
                self.assertEqual(r['rows'], [])
                self.assertEqual(sum(s['n'] for s in r['stats']), 3)
                self.assertEqual(sum(s['count'] for s in r['stats']), 5)

    def test_empty_sessions_and_pagination(self):
        self.assertEqual(self.report()['sessions'], 0)
        self.record([], day=self.friday)
        self.record([self.sample(str(600000 + i), self.monday)
                     for i in range(hist.PER_PAGE + 1)], day=self.monday)
        d = self.report(group='date', page='2')
        self.assertEqual((d['sessions'], d['pages'], d['page']), (2, 2, 2))
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows_total'], hist.PER_PAGE + 1)
        self.assertEqual(self.report(group='date', pick=self.friday)['rows_total'], 0)


if __name__ == '__main__':
    unittest.main()
