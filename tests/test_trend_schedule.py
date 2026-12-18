"""主升的补扫、坏档隔离和前台让路。测试不访问外部网络。"""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_terminal import server, trend_hist as hist


class TrendSafetyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'data_archive' / 'scan_100'
        self.now = datetime(2026, 12, 18, 16, 10)
        self.day = self.now.date().isoformat()
        self.bar = b'date,open,close,high,low,volume\n2026-12-18,1,2,3,1,500\n'
        for name in ['index_daily/SH000001', 'daily/SH600000', 'daily/SZ000001','daily/SZ000333']:
            p = self.root / 'kline_data' / (name + '.csv')
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(self.bar)

    def test_wait_for_kline_update_and_majority(self):
        with patch.object(server, 'BASE_DIR', self.root), patch.object(server, 'UPDATE_STATE', {'running': False}):
            self.assertFalse(server._trend_eod_ready(self.now.replace(hour=15, minute=44)))
            self.assertTrue(server._trend_eod_ready(self.now))
            with server.SNAP_CSV_LOCK:
                self.assertFalse(server._trend_eod_ready(self.now))
            server.UPDATE_STATE['running'] = True
            self.assertFalse(server._trend_eod_ready(self.now))
            server.UPDATE_STATE['running'] = False
            (self.root / 'kline_data/daily/SZ000333.csv').write_bytes(b'')
            self.assertFalse(server._trend_eod_ready(self.now))

    def test_dont_interrupt_foreground(self):
        now = datetime.now()
        with patch.object(server, 'SCAN_STATE', {'scan_id': 5,'running': True}), \
                patch.object(server, 'QuantEngine') as factory, \
                patch.object(server, '_archive_trend') as save:
            with self.assertRaises(server._ScanCancelled):
                server._trend_eod_once(now, '4')
            factory.assert_not_called()
            server.SCAN_STATE['running'] = False
            def replace_scan(*args):
                server.SCAN_STATE['scan_id'] += 1
                return 5
            with patch.object(server, '_build_trend_pool', side_effect=replace_scan):
                with self.assertRaises(server._ScanCancelled):
                    server._trend_eod_once(now, '4')
            save.assert_not_called()

    def test_manual_write_failure_keeps_manual_scan(self):
        with patch.object(server, 'SCAN_STATE', {'scan_id': 0}), \
                patch.object(server, '_build_trend_pool', return_value=10), \
                patch.object(server, 'QuantEngine') as factory, \
                patch.object(server, '_archive_trend', side_effect=OSError('disk')), \
                patch.object(server, '_cache_scan_slot') as cache, \
                patch.object(server, '_swlog'), patch.object(server, 'notify_sse'):
            factory.return_value.scan.return_value = [{'code':'600000'}]
            server.run_scan_async('100', '4', 'auto')
            self.assertFalse(server.SCAN_STATE['running'])
            self.assertTrue(server.SCAN_STATE['done'])
            self.assertIsNone(server.SCAN_STATE['error'])
            self.assertIn('存档失败', server.SCAN_STATE['archive_warning'])
            self.assertEqual(server.SCAN_STATE['results'], [{'code':'600000'}])
            cache.assert_called_once()

    def test_incomplete_refresh_and_bad_documents(self):
        def record(q, **kw):
            return hist.record([], 'auto', '4', {'pool':100, 'quoted':q},
                               now=self.now, folder=self.folder, root=self.root, **kw)
        self.assertFalse(record(1)['usable'])
        self.assertFalse(record(100, holiday=True)['usable'])
        self.assertTrue(record(100)['usable'])
        self.assertTrue(hist.has_close(self.day, self.folder))
        good = next(self.folder.glob('*.json'))
        broken = json.loads(good.read_bytes())
        broken['n'] = 1
        broken['rows'] = [{'code':'600000'}]
        test = self.folder / '100_20261218_bad.json'
        test.write_bytes(json.dumps(broken).encode())
        for key in ['source', 'usable', 'coverage']:
            with self.subTest(key=key):
                raw = dict(broken)
                raw[key] = 'false'
                test.write_bytes(json.dumps(raw).encode())
                d = hist.report({}, folder=self.folder, root=self.root, now=self.now)
                self.assertEqual((d['damaged'],d['sessions'],d['total']['count']), (1,1,0))

