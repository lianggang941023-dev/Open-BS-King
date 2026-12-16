# -*- coding: utf-8 -*-
"""转强预判 v2.475。只读本地日线和名称表，不用盘中现价替换选出日收盘价。"""
import datetime
import io
import json
import math
import os
import re
import time
from collections import Counter
from decimal import Decimal
from statistics import mean, median

if __package__:
    from . import auction_scan as A, rebound_scan as R
else:
    import auction_scan as A
    import rebound_scan as R


def _meta():
    # 不调 load_meta()/tickers()，缓存过期时它们会联网补取。
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    names, st = {}, set()
    try:
        with io.open(os.path.join(root, 'kline_data', 'ths_index', 'tickers.json'),
                     encoding='utf-8-sig', newline='') as f:
            names = {str(k): v for k, v in json.load(f).items() if isinstance(v, str) and v}
    except (OSError, ValueError, AttributeError):
        pass
    for fn in ('沪市主板.xlsx', '深市主板.xlsx', 'ST股票.xlsx'):
        for code, name, _ in R._read_pool_table(fn):
            if name:
                names.setdefault(code[-6:], name)
            if fn == 'ST股票.xlsx':
                st.add(code[-6:])
    ind, con = R._engine.load_industry_concept_maps() if R._engine else ({}, {})
    return names, ind, con, st


def _read(path, day):
    # 回看日期可能早于常用的尾部窗口。只把 T 及以前的数据送入筛选。
    n = 48
    while True:
        bars = A.read_csv_tail(path, n)
        if not day:
            return bars
        past = [b for b in bars if b['date'] <= day]
        if len(past) >= 21 or len(bars) < n or n >= 32768:
            return past
        n *= 2


def evaluate_one(code, name, bars):
    if len(bars) < 21 or not A.is_main_board(code) or A.is_st(name):
        return None
    today, hist = bars[-1], bars[:-1]
    prev = hist[-1]['close']
    op, hi, lo, close, vol = (today[k] for k in ('open', 'high', 'low', 'close', 'vol'))
    _, cap = A._cap_of(bars)
    if not all(math.isfinite(x) and x > 0 for x in (prev, op, hi, lo, close, vol)):
        return None
    if not (0 <= cap <= 500 and close < 100 and close < op and vol > hist[-1]['vol']):
        return None
    if close >= A.zt_price(code, prev) or not A._limitup_within(hist, 5):
        return None
    mean5 = A._prev5_vol_before(bars, 5)
    if not math.isfinite(mean5) or mean5 <= 0 or vol / mean5 <= 1.2:
        return None
    # 先比较三倍成交额，边界不做显示舍入。
    triple = Decimal(str(vol)) * 100 * sum(Decimal(str(p)) for p in (hi, lo, close))
    if triple <= 150000000:
        return None
    return dict(code=code, name=name, date=today['date'], open=op, close=close,
                price=close, change_pct=(close-prev)/prev*100, vol=vol,
                prev_vol=hist[-1]['vol'], vr5=vol/mean5, cap_f=cap,
                amount=float(triple/3), prev=prev)


def _pct(current, base):
    return (current-base)/base*100 if base and base > 0 else None


def _snapshot(bars, code, row):
    """T 日快照 v1。只读截至 T 的日线，缺失留空，筛选及排序不使用这些因子。"""
    t = bars[-1]
    op, hi, lo, close, vol = (t[k] for k in ('open', 'high', 'low', 'close', 'vol'))
    # 入选已保证最近五根中至少有一次涨停。每次取两根，复用同一涨停判据。
    recent = [age for age in range(1, 6) if A._limitup_within(bars[-age-2:-age], 1)]
    age = recent[0]
    z = bars[-1-age]
    last20 = bars[-20:]
    top = max(b['high'] for b in last20)
    bot = min(b['low'] for b in last20)
    ceiling = A.zt_price(code, close)
    free = t.get('free') or None
    def bias(n):
        values = [b['close'] for b in bars[-n:]]
        return _pct(close, mean(values)) if all(p > 0 and math.isfinite(p) for p in values) else None
    x = dict(
        prev=row['prev'], open=op, high=hi, low=lo, close=close, vol=vol,
        prev_vol=row['prev_vol'], avg_vol5=A._prev5_vol_before(bars, 5),
        cap_f=t['cap_f'] if t['cap_f']>0 else None, free=free, amount=row['amount'],
        vr5=row['vr5'], pct=row['change_pct'], opening_gap=_pct(op, row['prev']),
        repair=_pct(op, close), limit_next=ceiling, reachable=int(ceiling>=op),
        clv=(close-lo)/(hi-lo)*100 if hi>lo else None,
        upper=(hi-op)/(hi-lo)*100 if hi>lo else None,
        range_pct=(hi-lo)/row['prev']*100, from_high=_pct(close, hi), from_low=_pct(close, lo),
        touched=int(hi>=A.zt_price(code, row['prev'])),
        last_zt_day=z['date'], last_zt_close=z['close'], last_zt_vol=z['vol'],
        zt_age=age, zt5=len(recent), zt_gap=_pct(close, z['close']),
        zt_ratio=vol/z['vol'] if z['vol']>0 else None, zt_one=int(z['high']==z['low']),
        y_ratio=vol/row['prev_vol'] if row['prev_vol']>0 else None,
        turn=A.turnover_pct(vol, free), bias5=bias(5), bias10=bias(10), bias21=bias(21),
        pos20=100*(close-bot)/(top-bot) if top>bot else None, ret5=_pct(close, bars[-6]['close']))
    return {k: (None if not math.isfinite(v) else round(v, 10))
            if isinstance(v, float) else v for k, v in x.items()}



def _peer_snapshot(x, peers, code):
    other = [v for c, v in peers.items() if c != code]
    ref = median(other) if len(other) >= 5 else None
    x['peer_n'] = len(other)
    x['peer_median'] = ref
    x['peer_up'] = 100*mean(v>0 for v in other) if ref is not None else None
    x['industry_excess'] = x['pct']-ref if ref is not None else None


def scan(progress_callback=None, rt_prices=None, log=None, asof=None):
    start = time.monotonic()
    day = datetime.date.fromisoformat(str(asof)[:10]).isoformat() if asof else None
    def progress(i, text):
        if progress_callback:
            progress_callback(i, 3, text)
    progress(0, '转强预判 · 读取本地日线')
    folder = A.kline_dir()
    files = sorted(fn for fn in os.listdir(folder)
                   if re.fullmatch(r'(SH6|SZ0)[0-9]{5}\.csv', fn, re.I)
                   and A.is_main_board(fn[2:8]))
    names, ind, con, st = _meta()
    if not names:
        raise ValueError('本地缺少股票名称表，无法核实 ST 标记')
    counts, hits, groups = Counter(), [], {}
    for i, fn in enumerate(files):
        if i % 300 == 0:
            progress(1, '转强预判 · %d/%d' % (i, len(files)))
        bars = _read(os.path.join(folder, fn), day)
        if len(bars) < 21 or (day and bars[-1]['date'] != day):
            continue
        td, code = bars[-1]['date'], fn[2:8]
        counts[td] += 1
        if code in st or not names.get(code):
            continue
        sector = ind.get(code, '')
        if sector and not A.is_st(names[code]) and bars[-1]['vol'] > 0 and bars[-2]['close'] > 0:
            change = _pct(bars[-1]['close'], bars[-2]['close'])
            if math.isfinite(change):
                groups.setdefault((td, sector), {})[code] = change
        row = evaluate_one(code, names[code], bars)
        if row:
            row.update(sector=ind.get(code, ''), concept=con.get(code, ''))
            row['w2_factors'] = _snapshot(bars, code, row)
            hits.append(row)
    progress(2, '转强预判 · 核对观察日')
    day = day or max(counts, key=lambda d: (counts[d], d), default='')
    out = sorted((r for r in hits if r['date'] == day), key=lambda r: (-r['vr5'], r['code']))
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    today_key = now.date().isoformat()
    closed = bool(day and (day < today_key or (day == today_key and now.hour >= 15)))
    for row in out:
        row['w2_schema'] = 1
        row['w2_closed'] = closed
        _peer_snapshot(row['w2_factors'], groups.get((day, row['sector']), {}), row['code'])
    note = '本地日线 %s · 入选 %d 只' % (day, len(out)) if counts else '观察日无可用本地日线'
    if log:
        log(note)
    progress(3, note)
    return dict(ok=bool(counts), mode='w2spre', date=day, n_pool=len(files),
                n_total=counts[day], n_hit=len(out), rows=out, note=note,
                w2_schema=1, w2_closed=closed,
                elapsed=round(time.monotonic()-start, 3))


def to_scan_rows(res):
    return [dict(r, code=str(r['code'])[-6:], mode='w2spre', mode_detail='转强预判',
                 cons_score=r['vr5'], cons_rec='转强预判', vol_ratio=r['vr5'],
                 is_valid=True, zt_cnt=0) for r in res.get('rows', [])]
