"""选股快照与因子统计的离线测试。仅使用临时目录和构造样本。"""
import json
from math import sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quant_terminal import signal_history as history


DAY = '2026-01-06'
PREV = '2026-01-05'


def doc(*codes, day=DAY, lines='4', pool='auto', phase='close', at='16:00',
        usable=True, source='scan'):
    rows = [{'code': c} for c in codes]
    return dict(fmt=1, mode='100', trade_date=day, ts=f'{day}T{at}:00.000000',
                pool=pool, lines=lines, phase=phase, rows=rows, n=len(rows),
                source=source, usable=usable)


def done(value, day=DAY, **extra):
    return dict(date=day, status='ok', ret=value, **extra)


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'scan_100'

    def test_cancel_and_serialization_error_leave_no_partial_files(self):
        path = history.save(self.folder, doc('600001'))
        before = path.read_bytes()

        def cancel():
            self.assertEqual(list(self.folder.glob('*.json')), [path])
            raise RuntimeError('replaced')

        with self.assertRaisesRegex(RuntimeError, 'replaced'):
            history.save(self.folder, doc('600002'), guard=cancel)
        with self.assertRaises(ValueError):
            history.save(self.folder, dict(doc('600003'), bad=float('nan')))
        self.assertEqual(list(self.folder.iterdir()), [path])
        self.assertEqual(path.read_bytes(), before)

    def test_distinct_scans_and_isolated_bad_files(self):
        sample = doc('600001')
        p = history.save(self.folder, sample)
        q = history.save(self.folder, sample)
        self.assertNotEqual(p, q)
        self.assertEqual(json.loads(p.read_bytes()), sample)
        history.save(self.folder, doc(day=PREV))
        history.save(self.folder, dict(doc('600002'), n=0))
        (self.folder / '100_20260106_broken.json').write_bytes(b'{"rows":[')
        (self.folder / 'auction_20260106_other.json').write_bytes(b'{')
        docs, bad = history.snapshots(self.folder, '100', DAY)
        self.assertEqual((len(docs), bad), (2, 2))
        self.assertEqual(history.snapshots(self.folder, '100', PREV), ([doc(day=PREV)], 0))

    def test_latest_valid_close_per_slot_keeps_original(self):
        kept = doc('600002', '600003', at='16:30', source='eod')
        kept['rows'][1]['excluded'] = '日线与选股日不符'
        docs = [doc('600001', phase='live', at='10:30'), kept,
                doc('600004', at='16:00'), doc('600005', at='18:00', usable=False),
                doc('600006', phase='review', at='19:00')]
        dates, rows, skipped = history.select(docs, 'auto', '4', 'all', 0)
        self.assertEqual((dates, skipped), ([DAY], 1))
        self.assertEqual([(r['code'], r['source']) for r in rows], [('600002', 'eod')])
        rows[0]['ret'] = 1
        self.assertNotIn('ret', kept['rows'][0])
        live = history.select(docs, 'auto', '4', 'live', 0)[1]
        self.assertEqual([r['code'] for r in live], ['600001'])

    def test_pool_and_line_filter_before_daily_dedup(self):
        docs = [doc('600001', '600002', lines='3', at='16:30'),
                doc('600001', '600003', lines='6', at='16:45'),
                doc('600001', '600004', pool='file', at='17:00'),
                doc('600001', day=PREV), doc('600002', phase='live', at='11:00')]
        def selected(pool, lines, days):
            rows = history.select(docs, pool, lines, 'all', days)[1]
            return sorted((r['code'], r['lines'], r['pool']) for r in rows)
        self.assertEqual(len(selected('all', 'all', 0)), 5)
        self.assertEqual(selected('all', 'all', 1)[0], ('600001', '4', 'file'))
        self.assertEqual(selected('auto', 'all', 1),
                         [('600001', '6', 'auto'), ('600002', '3', 'auto'), ('600003', '6', 'auto')])
        self.assertEqual(selected('auto', '3', 0),
                         [('600001', '3', 'auto'), ('600002', '3', 'auto')])

    def test_empty_session_and_date_drilldown(self):
        docs = [doc('600001', day=PREV), doc('600002', at='15:30'), doc(at='16:00')]
        self.assertEqual(history.select(docs, 'all', 'all', 'all', 1), ([DAY], [], 0))
        dates, rows, _ = history.select(docs, 'all', 'all', 'all', 0)
        rows[0].update(status='pending', ret=None)
        groups, pick, detail = history.table(rows, dates, 'date', lambda r: r['date'], DAY)
        self.assertEqual([(g['label'], g['count']) for g in groups], [(DAY, 0), (PREV, 1)])
        self.assertEqual((pick, detail), (DAY, []))


class StatisticsTest(unittest.TestCase):
    def test_only_settled_rows_count_and_flat_is_not_a_win(self):
        rows = [done(8), done(-2), done(0, PREV)] + [
            dict(status=status, ret=None) for status in ('pending', 'locked', 'missing')]
        s = history.stats(rows, '合计')
        self.assertEqual((s['count'], s['n'], s['wins'], s['dates']), (6, 3, 1, 2))
        self.assertAlmostEqual(s['win'], 100/3)
        self.assertEqual((s['avg'], s['median'], s['worst'], s['pf']), (2, 0, -2, 4))
        self.assertEqual((s['pending'], s['locked'], s['missing']), (1, 1, 1))
        self.assertTrue(history.stats([done(1)], '盈利')['no_loss'])
        empty = history.stats(rows[3:], '待定')
        for key in ('win', 'avg', 'median', 'pf', 'worst'):
            self.assertIsNone(empty[key])
        self.assertFalse(empty['no_loss'])

    def test_order_and_pick_after_changing_group(self):
        rows = [done(-2, label='低'), done(2, label='高'), done(1, label='高')]
        def table(pick):
            return history.table(rows, [DAY], 'base', lambda r: r['label'], pick, ['高', '低'])
        groups, pick, detail = table('高')
        self.assertEqual([(g['label'], g['n']) for g in groups], [('高', 2), ('低', 1)])
        self.assertEqual((pick, detail), ('高', rows[1:]))
        self.assertEqual(table('过期分组')[1:], ('合计', rows))

    def test_spearman_average_ranks_and_pairwise_missing_values(self):
        rows = [done(-1, PREV, x=1), done(2, x=1), done(2, x=2), done(1, x=3),
                done(5, x=None), done(8, x=float('nan')), done(4),
                dict(status='pending', x=4, ret=None)]
        s, = history.correlations(rows, [('x', '分值')])
        self.assertEqual((s['n'], s['dates']), (4, 2))
        # 平均秩从零计，x=[0.5,0.5,2,3]，收益=[0,2.5,2.5,1]，胜负=[0,2,2,2]。
        self.assertAlmostEqual(s['ret_rho'], 1/18)
        self.assertAlmostEqual(s['win_rho'], 2/sqrt(13.5))

    def test_constant_columns_and_short_sample_do_not_imply_zero_correlation(self):
        rows = [done(3, x=1, y=5), done(2, x=2, y=5), done(1, x=3, y=5)]
        x, y = history.correlations(rows, [('x', '反向'), ('y', '常数')])
        self.assertIsNone(x['win_rho'])
        self.assertEqual(x['ret_rho'], -1)
        short, = history.correlations(rows[:2], [('x', '样本不足')])
        for s in (short, y):
            self.assertIsNone(s['win_rho'])
            self.assertIsNone(s['ret_rho'])
