"""Offline checks for quote fan-out, timeouts and independent local health checks."""
import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest

from quant_terminal import netv4

source = (Path(__file__).resolve().parents[1]/'quant_terminal/server.py').read_text(encoding='utf8')
tree = ast.parse(source)


def isolated(name, **env):
    fn = next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name==name)
    env.update(time=time, Dict=dict)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'server.py','exec'),env)
    return env[name]


class QuoteTests(unittest.TestCase):
    def test_concurrent_market_fetch(self):
        calls=[]
        def get(symbols):
            calls.append(len(symbols))
            time.sleep(.02)
            return {code:dict(price=5) for code in symbols}
        cache={'prices':{},'ts':0}
        fn=isolated('get_realtime_prices_cached',RT_CACHE=cache,_RT_REFRESH=threading.Lock(),
                    is_trading_time=lambda:True,ds=SimpleNamespace(quote_batch=get),
                    load_industry_concept_maps=lambda:({str(600000+i):1 for i in range(1750)},{}),
                    _sc_of=lambda code:'sh'+code)
        with ThreadPoolExecutor(6) as pool:
            sizes=list(pool.map(lambda _:len(fn()),range(6)))
        self.assertEqual(calls,[1750])
        self.assertEqual(sizes,[1750]*6)
        self.assertLessEqual(cache['ts'],time.time())

    def test_sentiment_once(self):
        calls=[]
        def fetch(*, top):
            self.assertTrue(top)
            calls.append(1)
            time.sleep(.01)
            return {'score':1}
        noop=lambda *args,**kwargs:None
        fn=isolated('_sentiment_snapshot',_SENTIMENT_REFRESH=threading.Lock(),
             _SENTIMENT_CACHE={'until':0},ds=SimpleNamespace(last_session=lambda _:True),
             get_trading_status=lambda:'MORNING',turnover=SimpleNamespace(ensure=noop,capture_bj=noop),
             macro_daily=SimpleNamespace(record=noop,view=noop),index_hist_recent=noop,
             MarketSentiment=lambda:SimpleNamespace(fetch=fetch),_swlog=noop)
        from unittest.mock import patch
        with patch('quant_terminal.engine.broker_signal',return_value={}):
            with ThreadPoolExecutor(4) as pool:
                self.assertEqual(list(pool.map(lambda _:fn()['score'],range(4))),[1]*4)
        self.assertEqual(len(calls),1)

    def test_address_family_never_leaks_across_threads(self):
        with netv4.dual_stack():
            with ThreadPoolExecutor(1) as pool:
                self.assertTrue(netv4._dual.get())
                self.assertFalse(pool.submit(netv4._dual.get).result())
        self.assertFalse(netv4._dual.get())

    def test_top_quote_date_and_no_duplicate_bar(self):
        from datetime import date
        from unittest.mock import patch
        from quant_terminal import engine
        today=date.today().isoformat()
        quote=dict(qdate=today,price=22,low=20,high=23)
        with patch.object(engine,'read_index_daily',side_effect=lambda *_:[dict(date=today,close=21)]):
            rows=engine._top_regime_rows('sh000001',quote)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[-1]['close'],22)
        with patch.object(engine,'read_index_daily',side_effect=lambda *_:[dict(date='2020-01-01')]):
            self.assertEqual(len(engine._top_regime_rows('sh510300',quote)),2)
            self.assertFalse(engine._top_regime_rows('sh510300',dict(quote,qdate='2020-01-01')))
