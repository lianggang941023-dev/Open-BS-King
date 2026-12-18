import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from quant_terminal import datasource as ds,ai_news as news

class LocalAITest(unittest.TestCase):
    def test_save_swap_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ds,'CFG_FILE',str(Path(tmp)/'test.json')), patch.object(ds,'_sync_tdx_token'),patch.object(ds,'_CACHE',dict(ds._CACHE)):
            cfg=copy.deepcopy(ds.DEFAULT_CONFIG)
            cfg['online']['tdx']['lib_dir']=tmp
            cfg['ai']['order']=['backup','local','primary']
            for k in ['primary','backup','local']:
                cfg['ai'][k]['key']='fixture-'+k
            for k in ['tdx','fuyao']:
                cfg['online'].setdefault(k,{})['key']='fixture-'+k
            cfg['ai']['local']['base']='http://localhost:8912/custom/v1'
            self.assertTrue(ds.save(cfg)[0])
            form=copy.deepcopy(cfg)
            for group,k in [('ai','primary'),('ai','backup'),('ai','local'),('online','tdx'),('online','fuyao')]:
                form[group][k]['key']=''
            self.assertTrue(ds.swap_ai(form)[0])
            saved=json.loads(Path(ds.CFG_FILE).read_bytes())
            self.assertEqual(news.chain_order(saved['ai']),('primary','local','backup'))
            for key,original in [('primary','backup'),('backup','primary'),('local','local')]:
                self.assertEqual(saved['ai'][key]['key'],'fixture-'+original)
            for k in ('tdx','fuyao'):
                self.assertEqual(saved['online'][k]['key'],'fixture-'+k)
            self.assertEqual(saved['ai']['local']['base'],'http://localhost:8912/custom/v1')
            form['ai']['order']=['primary','primary','local']
            self.assertFalse(ds.save(form)[0])
