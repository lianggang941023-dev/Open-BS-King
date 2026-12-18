"""离线收益口径测试。所有行情文件均在独立临时目录。"""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quant_terminal import signal_returns as sr


class SignalReturnsTest(unittest.TestCase):
    # 周五发出信号，次周一休市。两个市场指数各缺一天。
    days = ('2026-01-02', '2026-01-06', '2026-01-07', '2026-01-08')
    now = datetime(2026, 1, 8, 15, 6)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.indices = self.root / 'kline_data' / 'index_daily'
        self.daily = self.root / 'kline_data' / 'daily'
        self.indices.mkdir(parents=True)
        self.daily.mkdir()
        d0, d1, d2, d3 = self.days
        self.index('SH000001', [d0, d2, d3])
        self.index('SZ399001', [d0, d1, d3])

    def index(self, code, days):
        data = 'date,open,close,high,low,volume\n'
        data += ''.join(f'{d},10,11,12,9,100\n' for d in days)
        (self.indices / (code + '.csv')).write_bytes(data.encode())

    def stock(self, prices, code='SH600000', days=None):
        data = 'date,open,close,high,low,volume,总市值,流通市值,自由流通股本\r\n'
        for d, bar in zip(days or self.days, prices):
            if bar is not None:
                data += f'{d},{bar},,,\r\n'
        (self.daily / (code + '.csv')).write_bytes(data.encode())

    def result(self, horizon=2, day=None, code='600000', now=None):
        row = {'date': day or self.days[0], 'code': code, 'price': 900}
        sr.evaluate([row], horizon, self.root, now or self.now)
        return row

    def test_union_calendar_and_shanghai_close(self):
        self.index('SH000300', ['2026-01-03', '2026-01-04', '2026-01-09', 'invalid'])
        self.index('US.DJI', ['2026-01-05'])
        self.assertEqual(sr.calendar(self.root, self.now), list(self.days))
        utc = datetime(2026, 1, 8, 7, 5, 59, tzinfo=timezone.utc)
        self.assertEqual(sr.calendar(self.root, utc), list(self.days[:-1]))
        self.assertEqual(sr.calendar(self.root, utc + timedelta(seconds=1)), list(self.days))

    def test_precision_next_open_exact_horizon_and_reset(self):
        self.stock(['8,9,10,7,55', '10.012,11,12,10,50', '11,12.345,13,10,60', '12,9,13,8,61'])
        row = self.result()
        self.assertEqual(row['status'], 'ok')
        self.assertEqual((row['entry_date'], row['exit_date']), self.days[1:3])
        self.assertAlmostEqual(row['ret'], (12.345 / 10.012 - 1) * 100, places=10)
        self.assertLess(self.result(3)['ret'], 0)
        sr.evaluate([row], 5, self.root, self.now)
        self.assertEqual(row['status'], 'pending')
        self.assertEqual(row['entry'], 10.012)
        for k in ('exit', 'exit_date', 'ret'):
            self.assertIsNone(row[k])

    def test_live_open_allowed_but_live_close_not_counted(self):
        self.stock(['8,9,10,7,55', '10,10,10,10,50', '11,12,13,10,60'])
        first = self.result(now=datetime(2026, 1, 6, 10))
        self.assertEqual((first['entry'], first['status']), (10, 'pending'))
        last = self.result(now=datetime(2026, 1, 7, 15, 5))
        self.assertEqual((last['entry'], last['exit'], last['ret'], last['status']),
                         (10, None, None, 'pending'))
        self.assertEqual(self.result(now=datetime(2026, 1, 7, 15, 6))['status'], 'ok')
        self.assertEqual(self.result(day=self.days[3], now=self.now.replace(hour=11))['status'], 'pending')

    def test_empty_calendar_unknown_signal_and_missing_symbol(self):
        self.stock(['8,9,10,7,55', '10,10,10,10,50', '11,12,13,10,60'])
        self.assertEqual(self.result(day='2026-01-05')['status'], 'missing')
        self.assertEqual(self.result(code='000001')['status'], 'missing')
        self.assertEqual(self.result(code='60000/')['status'], 'missing')
        self.index('SH000001', [])
        self.index('SZ399001', [])
        self.assertEqual(self.result()['status'], 'missing')

    def test_gap_halt_and_invalid_prices_never_roll_forward(self):
        good = '10,10,11,9,10'
        for first, last in [(None, good), (good, None), ('10,10,11,9,0', good),
                            (good, '10,10,11,9,0'), ('nan,10,11,9,5', good),
                            (good, '10,inf,11,9,5'), (good, '10,0,11,9,5')]:
            with self.subTest(first=first, last=last):
                self.stock([good, first, last, '12,99,100,11,55'])
                row = self.result()
                self.assertEqual(row['status'], 'missing')
                self.assertEqual((row['entry_date'], row['exit_date']), self.days[1:3])
                self.assertIsNone(row['ret'])

    def test_limit_rounding_and_identical_prices_only(self):
        cases = [('SH600000', 4.55, '5.01,5.01,5.01,5.01,1', 'locked'),
                 ('SZ300001', 10, '12,12,12,12,2', 'locked'),
                 ('BZ920001', 10, '13,13,13,13,3', 'locked'),
                 ('SH688001', 10, '11,11,11,11,1', 'ok'),
                 ('SZ000001', 10, '11,11,11,10.99,1', 'ok'),
                 ('SH600001', 10, '10,10,10,10,1', 'ok')]
        for code, prev, first, expected in cases:
            with self.subTest(code=code):
                self.stock([f'{prev},{prev},{prev},{prev},5', first, '11,12,13,10,60'], code)
                row = self.result(code=code[2:])
                self.assertEqual(row['status'], expected)
                if expected == 'locked':
                    self.assertIsNone(row['ret'])

    def test_long_horizons_updates_and_repeated_signals(self):
        start = date(2025, 1, 1)
        days = [(start + timedelta(days=i)).isoformat() for i in range(360)
                if (start + timedelta(days=i)).weekday() < 5]
        self.index('SH000001', days)
        prices = [f'10,{10+i},500,7,100' for i in range(len(days))]
        self.stock(prices, days=days)
        for h in (2, 3, 5, 10, 20):
            rows = [dict(date=d, code='600000') for d in days[:2]]
            sr.evaluate(rows, h, self.root, self.now)
            self.assertAlmostEqual(rows[0]['ret'], h * 10)
            self.assertAlmostEqual(rows[1]['ret'], (h + 1) * 10)
        prices[2] = '10,10.000,500,7,100'
        self.stock(prices, days=days)
        self.assertEqual(self.result(day=days[0])['ret'], 0.0)
        with self.assertRaises(ValueError):
            self.result(horizon=1)


if __name__ == '__main__':
    unittest.main()
