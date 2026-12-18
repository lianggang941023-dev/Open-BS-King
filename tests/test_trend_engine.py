"""趋势主升扫描快照。仅使用合成日线和模拟行情，不读写选股存档。"""
from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from quant_terminal import engine


def daily_bars():
    rows = []
    for i in range(260):
        c = 10 + i / 100
        rows.append(dict(date=(date(2025, 1, 1) + timedelta(days=i)).isoformat(),
                         open=c - .01, high=c + .10, low=c - .10, close=c, volume=1000))
    return rows


class TrendMetadataTests(TestCase):
    def setUp(self):
        self.q = engine.QuantEngine.__new__(engine.QuantEngine)
        self.q.account = 200000
        self.q.sector_returns = {}

    def test_pool_preserves_all_matches_and_no_duplicates(self):
        rows = daily_bars()
        rows[-1].update(close=14, high=14)
        files = ['SH600001.csv', 'BZ920000.csv', 'SZ000002.csv']
        with patch.object(engine.os, 'listdir', return_value=files), \
             patch.object(engine, '_read_csv_tail', side_effect=lambda path, n:
                          rows if path.endswith('SH600001.csv') else rows[:70]):
            pool = engine.build_pool_conds('100')
            self.assertEqual(list(pool), ['SH600001'])
            self.assertEqual(pool['SH600001']['pool_hits'], ['百日新高', '趋势选股', '寻找趋势龙'])
            for mode in ('55', '20'):
                # 收盘高于 MA250，短期趋势股单独命中。
                self.assertEqual(engine.build_pool_conds(mode)['SH600001']['pool_hits'], ['短期趋势股'])
            # 早期高价抬高 MA250、MA120，不影响近 55 根新高和短期均线。
            for bar in rows[:-60]:
                bar.update(open=18, high=19, low=17, close=18)
            for mode in ('55', '20'):
                hits = engine.build_pool_conds(mode)['SH600001']['pool_hits']
                self.assertEqual(hits, [mode+'日新高', '短期趋势股'])

    def test_daily_basis_and_first_breakout_are_frozen_at_selection(self):
        rows = daily_bars()
        rows[-4].update(high=13, close=12.9, volume=2100)
        rows[-1].update(high=13.1, close=13, volume=1800)
        info = {'pool_hits': ['百日新高', '趋势选股']}
        r = self.q.scan_single('SH600001', info, 13.5, 1, '100', kline_override=rows)
        self.assertTrue(r['is_valid'])
        self.assertEqual(r['price'], 13.5)
        self.assertEqual(r['kline_date'], rows[-1]['date'])
        self.assertEqual(r['kline_close'], 13)
        self.assertEqual(r['breakout_age'], 3)
        self.assertEqual(r['consensus']['score_detail']['v_breakout'], 3)
        info['pool_hits'].clear()
        self.assertEqual(r['pool_hits'], ['百日新高', '趋势选股'])

    def test_strict_breakout_is_distinct_from_equal_price_and_no_bars(self):
        rows = daily_bars()
        peak = rows[-6]['high']
        for close, expected in [(peak, None), (peak + .01, 0)]:
            rows[-1].update(high=close, close=close, volume=2200)
            r = self.q.scan_single('SH600001', {}, 13, 1, '100', kline_override=rows)
            self.assertEqual(r['breakout_age'], expected)
            self.assertEqual(r['pool_hits'], [])
        empty = self.q.scan_single('SH600001', {}, 13, 1, '100', kline_override=[])
        self.assertEqual(empty['kline_date'], '')
        self.assertIsNone(empty['kline_close'])
        self.assertIsNone(empty['breakout_age'])

    def test_shorter_trends_record_next_peak_and_basis(self):
        for mode in ('20', '55'):
            r = self.q.scan_single('SH600001', {}, 13, 1, mode, kline_override=daily_bars())
            self.assertEqual(r['upper_peak'], engine.LeftPeakEngine.quick_left_peak(daily_bars(), 100 if mode=='55' else 55))
            self.assertTrue({'kline_date','kline_close','pool_hits','breakout_age'} <= r.keys())

    @patch.object(engine, 'load_realtime_multihead_union', return_value=(None,) * 4)
    def test_quote_coverage_counts_only_valid_pool_quotes_before_filtering(self, _):
        q = self.q
        q.mh_lines = '4'
        q.mh_ind = q.mh_con = set()
        q.pool = {'SH600001': {}, 'SH600002': {}, 'SH600003': {}}
        quotes = {'SH600001': {'price': 13}, 'SH600002': {'price': 0}, 'SZ000004': {'price': 7}}
        q.calc_sector_returns = Mock()
        q.scan_single = Mock(return_value={'is_valid': False})
        q._fetch_realtime = Mock(side_effect=[{}, quotes, {}])
        self.assertEqual(q.scan('55'), [])
        self.assertEqual(q.trend_coverage, {'pool': 3, 'quoted': 0})
        self.assertEqual(q.scan('100'), [])
        self.assertEqual(q.trend_coverage, {'pool': 3, 'quoted': 1})
        self.assertEqual(q.scan('100'), [])
        self.assertEqual(q.trend_coverage, {'pool': 3, 'quoted': 0})
