"""设置目录的离线测试。使用临时目录和模拟资源管理器。"""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quant_terminal import source_catalog as sc, datasource as ds


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = copy.deepcopy(ds.DEFAULT_CONFIG)
        self.cfg['local']['tdx_export_dir']='mock/empty'
        self.cfg['online']['tdx']['lib_dir']='mock/lib'

    def test_archives_have_independent_folders(self):
        for key, folder in [('auction','scan'),('auction2','scan_auction2'),('w2spre','scan_w2spre')]:
            p = self.root/'data_archive'/folder
            p.mkdir(parents=True)
            (p/(key+'_latest.json')).write_text('{}')
            (p/(key+'_20260102_test.json')).write_text('{}')
            self.assertEqual(sc.check(self.cfg,key,self.root)['detail'],'1 个文件')
            with patch.object(sc.os,'startfile',create=True) as launch:
                self.assertTrue(sc.open_folder(self.cfg,key,self.root)['ok'])
                launch.assert_called_once_with(str(p.resolve()),'open')

    def test_custom_file_and_folder(self):
        p = self.root/'自定义文件'
        p.mkdir()
        f = p/'记录.csv'
        self.cfg['local'].update(limit_history=str(f), kline_dir=str(p))
        with patch.object(sc.os,'startfile',create=True) as launch:
            for k in ('kline_dir','limit_history'):
                self.assertFalse(sc.check(self.cfg,k,self.root)['ok'])
                self.assertTrue(sc.open_folder(self.cfg,k,self.root)['ok'])
                launch.assert_called_with(str(p.resolve()),'open')
        f.write_text('1')
        report = sc.check_all(self.cfg,self.root)
        for k in ('kline_dir','limit_history'):
            self.assertTrue(report[k]['ok'])
        self.assertEqual(set(report),{x['id'] for x in sc.describe(self.cfg,self.root)['files']})

    def test_legacy_paths_stay_out_of_local_catalog(self):
        # 旧配置或文件仍在时，目录、批量检查、单项操作使用同一份现行清单。
        old = self.root/'旧池'
        old.mkdir()
        (old/'旧表.xlsx').write_bytes(b'old')
        self.cfg['local'].update(snapshot_dir='旧池', snapshot_files=['旧表.xlsx'],
                                 pool_mode_20=['旧表.xlsx'], tdx_export_dir='旧池')
        q = self.root/'quant_terminal'
        q.mkdir()
        (q/'sector_idx_cache.json').write_text('{}')
        (q/'sector_breakout_cache.json').write_text('{}')
        entries = sc.describe(self.cfg,self.root)['files']
        ids = {row['id'] for row in entries}
        self.assertNotIn('兼容数据', {row['group'] for row in entries})
        report = sc.check_all(self.cfg,self.root)
        self.assertEqual(set(report),ids)
        self.assertTrue({'tdx_lib','sector_kline','breakout','auction','w2spre'} <= ids)
        self.assertTrue(report['breakout']['ok'])
        with patch.object(sc.os,'startfile',create=True) as launch:
            for key in ('snapshot_dir','tdx_export_dir','sector_idx','snapshot_files_0','pool_mode_20_0'):
                self.assertNotIn(key,ids)
                self.assertFalse(sc.check(self.cfg,key,self.root)['ok'])
                self.assertFalse(sc.open_folder(self.cfg,key,self.root)['ok'])
            launch.assert_not_called()

    def test_nonexistent_and_unregistered(self):
        with patch.object(sc.os,'startfile',create=True) as launch:
            for k in (None,{},'auction','unknown',str(self.root)):
                self.assertFalse(sc.open_folder(self.cfg,k,self.root)['ok'])
            launch.assert_not_called()
        self.assertFalse((self.root/'data_archive').exists())

    def test_same_terminal(self):
        self.assertTrue(sc.local_request('127.0.0.1:8799','http://127.0.0.1:8799','127.0.0.1',8799))
        self.assertTrue(sc.local_request('localhost:8799','http://localhost:8799','127.0.0.1',8799))
        self.assertFalse(sc.local_request('localhost:8799',None,'127.0.0.1',8799))

    def test_origin_of_market_data(self):
        cfg = self.cfg
        cfg['online']['realtime'].update(primary='tencent',backup='sina')
        cfg['online']['fuyao'].update(key='dummy-value',base='https://example.org/api?a=dummy-value')
        data = sc.describe(cfg,self.root)
        public = json.dumps(data,ensure_ascii=False)
        self.assertNotIn('dummy-value',public)
        self.assertIn('腾讯 → 新浪',public)
        self.assertIn('example.org', public)
        for word in ['同花顺','中证指数','东方财富','通达信','乐咕乐股','纽约联储','中国银行',
                     'AKShare','财联社','ETF','海外指数','股东户数','涨停池','竞价转强']:
            self.assertIn(word,public)
        self.assertEqual(len(data['files']),len(set(row['id'] for row in data['files'])))
