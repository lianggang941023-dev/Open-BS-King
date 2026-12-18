"""竞价打板的展示评级和历史统计。使用合成数据，不访问行情服务。"""
import unittest
from collections import Counter
from unittest.mock import patch

from quant_terminal import auction_hist as hist, auction_scan as scan


class AuctionRatingTests(unittest.TestCase):
    def test_priority_and_boundaries(self):
        def grade(pct=7, amount=100_000_000, vr=20, kind='首板', old='观察'):
            return scan.priority_rating(dict(auct_pct=pct, auct_amt=amount,
                vol_ratio=vr, type_tx=kind, verdict_tx=old))[0]

        self.assertEqual(grade(old='参考'), '参考')
        self.assertEqual(grade(7.01, kind='弱转强'), '谨慎')
        self.assertEqual(grade(kind='弱转强'), '核心')
        self.assertEqual(grade(amount=99_999_999, kind='弱转强'), '强选')
        self.assertEqual(grade(amount=70_000_000), '潜力')
        self.assertEqual(grade(amount=69_999_999), '观察')
        self.assertEqual(grade(vr=19.99, old='主推'), '推荐')
        self.assertEqual(grade(vr=19, old='备选*'), '观察')
        self.assertEqual(grade(vr=19, kind='反包'), '回避')

    def test_regrade_ignores_live_price_and_is_repeatable(self):
        self.assertEqual(scan.zt_price('600000', 17.15), 18.87)
        stock = dict(code='600000', name='样本', prev=17.15, price=18.87,
                     auct_pct=5, auct_amt=100_000_000, auct_ratio=6,
                     auct_amt_yday=40_000_000, vol_ratio=35, mkt_cap=20)
        limit = dict(stock, code='600001', auct_pct=10.03, price=17.85)
        for _ in range(2):
            counts = scan.regrade([stock, limit])
            self.assertEqual(sum(counts.values()), 1)
            self.assertEqual(counts['核心'], 1)
            self.assertEqual(limit['verdict_tx'], '参考')
            self.assertEqual(stock['legacy_verdict_tx'], '主推')
        with patch.object(scan, 'load_ind_con', return_value=({}, {})):
            row = scan.to_scan_rows({'sample': [stock]})[0]
            self.assertEqual(row['verdict_tx'], '核心')
            self.assertEqual(row['legacy_verdict_tx'], '主推')
            self.assertEqual(row['rating_v'], scan.RATING_VER)

    def test_no_delayed_sale_or_future_features(self):
        dates = ['2026-12-%02d' % i for i in range(1, 25)]
        bars = {td:dict(date=td, open=10, close=10, high=10, low=10, vol=100)
                for td in dates}
        td = dates[21]
        bars[td].update(open=10.5, close=11.55)
        del bars[dates[22]]
        bars[dates[23]]['open'] = 14
        row = dict(code='600000', prev=10, auct_pct=5, auct_ratio=4,
                   prev_amt=90_000_000, vol_ratio=31, auct_amt=75_000_000)
        drop = Counter()
        rec, candidate, _ = hist._replay(td, row, bars, dates[22], False, drop)
        self.assertIsNone(rec['r1o'])
        self.assertIsNone(rec['estimate'])
        self.assertFalse(candidate['limitup_20'])
        rec, _, _ = hist._replay(td, row, bars, None, True, drop)
        self.assertAlmostEqual(rec['estimate'], 10)
        row.update(open=11, auct_pct=10)
        self.assertIsNone(hist._replay(td, row, bars, dates[22], False, drop))
        self.assertEqual(drop['一字板(买不进)'], 1)

    def test_filters_pairing_and_estimates(self):
        dates = ['2026-11-%02d' % i for i in range(1, 7)]
        base = dict(date=dates[-1], code='600000', gate=True, typ='首板',
                    grade='核心', old='主推', apct=7, vr=20, amt=1e8,
                    r1o=5, r1c=1, estimate=None)
        rows = [base, dict(base, grade='强选', old='观察', r1o=-2),
                dict(base, grade='推荐', r1o=None, r1c=None, estimate=3),
                dict(base, grade='未过门槛', old='未过门槛', gate=False),
                dict(base, date=dates[0], apct=8, grade='谨慎', old='谨慎')]
        with patch.object(hist, 'build_records', return_value=(rows, dict(dates=dates, to=dates[-1]))):
            x = hist.rating_stats(group='compare', period=5, pick='仅新命中')
            self.assertEqual([s['n'] for s in x['stats']], [2, 2, 1, 1, 1])
            self.assertEqual(x['total']['n'], 3)
            self.assertEqual(x['total']['pf'], 4)
            self.assertEqual(x['total']['worst'], -2)
            self.assertEqual(x['total']['close']['n'], 2)
            self.assertEqual(x['estimated'], 1)
            self.assertEqual(x['rows_total'], 1)
            y = hist.rating_stats(cap='a7', estimate=False, want_rows=False)
            self.assertEqual((y['total']['n'], y['pending'], y['estimated']), (2, 1, 0))
            self.assertNotIn('rows', y)
            self.assertEqual(hist.rating_stats(scope='all')['total']['n'], 5)
            self.assertEqual(hist.rating_stats(group='amount')['stats'][0]['label'], '≥1亿')
            self.assertEqual(hist.rating_stats(group='volume')['stats'][0]['label'], '20–30')
            self.assertNotIn('ret', base)
            self.assertEqual(hist.stats()['total']['n'], 4)


if __name__ == '__main__':
    unittest.main()
