# -*- coding: utf-8 -*-
"""竞价打板战绩。排除开盘涨停，严格按市场次日计价，缺价不顺延。
旧接口仍提供开到次开、开到次收。评级视图可用最近已收盘交易日的收盘价单列代估。
按日恢复 v457 排位和新评级，保留存档原文。"""
import datetime
import math
import json
import os

try:
    from quant_terminal import auction_scan as _A
except Exception:                                   # server.py 在 quant_terminal 里跑时
    import auction_scan as _A

try:
    from quant_terminal import archive as _arc
except Exception:
    _arc = None

# 档位（用户 m31696 原话：「≤3%，≤5%，≤7%，＜涨停价」）—— 都是**上限**，累积口径
CAPS = ('a3', 'a5', 'a7', 'zt')
CAP_TXT = {'a3': '≤3%', 'a5': '≤5%', 'a7': '≤7%', 'zt': '<涨停价(全部)'}
_CAP_LIM = {'a3': 3.0, 'a5': 5.0, 'a7': 7.0}

# 逐笔最多给多少笔（用户 m32896：「逐笔历史至多只展示最近 100 笔」）
ROWS_MAX = 100

# 缓存：档位切换、反复开关窗口都命中它。TTL 是为了「第二天早上 K 线补录后自动失效」
#   —— 存档指纹只能发现新存档，发现不了"旧存档的次日 K 线刚到手"。
_TTL = 180.0
_CACHE = {'key': '', 'at': 0.0, 'recs': [], 'meta': {}}


# ============================================================
# 存档清单
# ============================================================
def scan_dir():
    if _arc is not None:
        try:
            return _arc.SCAN_DIR
        except Exception:
            pass
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(base), 'data_archive', 'scan')


def _files():
    """该目录下全部 `auction_<日期>_...json`（排除 auction_latest.json —— 它和某一份重复）"""
    d = scan_dir()
    out = []
    try:
        for nm in os.listdir(d):
            if not nm.startswith('auction_'):
                continue
            if nm == 'auction_latest.json':
                continue
            if not nm.endswith('.json'):
                continue
            out.append(os.path.join(d, nm))
    except Exception:
        return []
    return sorted(out)


from quant_terminal import close_cache as _cc
def _fingerprint(paths):
    parts = []
    for p in paths:
        try:
            st = os.stat(p)
        except Exception:
            continue
        parts.append('%s|%d|%d' % (os.path.basename(p), st.st_size, st.st_mtime_ns))
    return ';'.join(parts)


def _load_archives(paths):
    """按 trade_date 去重（同一天留 saved_ts 最新的那份），返回 [(trade_date, rows)]"""
    by_day = {}
    for p in paths:
        try:
            with open(p, 'r', encoding='utf-8') as f:
                j = json.load(f)
        except Exception:
            continue
        td = str(j.get('trade_date') or '')
        if len(td) == 8:
            td = '%s-%s-%s' % (td[:4], td[4:6], td[6:8])
        if len(td) != 10:
            continue
        ts = j.get('saved_ts') or 0
        rows = j.get('rows') or []
        old = by_day.get(td)
        if old is None or ts > old[0]:
            by_day[td] = (ts, rows)
    return [(d, by_day[d][1]) for d in sorted(by_day)]


# ============================================================
# 单笔：从 K 线追判类型 + 算收益
# ============================================================
def _kl(code, count=90):
    """读这只票的 K 线尾部（90 根够用：追判最多看 6 根、收益看次日 1 根）"""
    c = str(code or '')
    if len(c) != 6:
        return []
    pre = 'SH' if c[0] == '6' else ('BJ' if c[0] in '48' else 'SZ')
    p = os.path.join(_A.kline_dir(), pre + c + '.csv')
    if not os.path.exists(p):
        return []
    return _A.read_csv_tail(p, count)


def _prev5_before(hist):
    """昨日之前的 5 日均量（手）—— 直接复用生产口径，不自己算"""
    return _A._prev5_vol_before(hist)


def _judge(code, hist):
    """按当前规则追判类型 —— 组装成与生产行**同名字段**的 dict，再交给 type_text()

    ★ 关键：type_text() 读的就是这 5 个字段（lianban_y / prev_yin / prev_up_vol /
      prev_zt5 / prev_vr5）。这里按 auction_scan.evaluate_one() 的算法逐个重算，
      然后调用**同一个** type_text —— 判据逻辑只有一份。
    """
    yday = hist[-1]
    pv5 = _prev5_before(hist)
    fake = {
        'lianban_y': _A._lianban_before(hist),
        'prev_yin': yday['close'] < yday['open'],
        'prev_up_vol': (len(hist) >= 2 and yday['vol'] > hist[-2]['vol']),
        'prev_dn_vol': (len(hist) >= 2 and yday['vol'] < hist[-2]['vol']),
        'prev_vr5': (round(yday['vol'] / pv5, 2) if pv5 > 0 else None),
        'prev_zt5': _A._limitup_within(hist, _A.W2S_ZT_LOOKBACK),
    }
    return _A.type_text(fake), fake


def _trade_calendar(days):
    """指数日线决定实际 T+1。日历可补个股停牌日，不能用个股复牌日冒充次日。"""
    if not days:
        return []
    idx = os.path.join(os.path.dirname(_A.kline_dir()), 'index_daily', 'SH000001.csv')
    dates = {k['date'] for k in _A.read_csv_tail(idx, max(100, len(days) * 2 + 30))}
    dates.update(td for td, _ in days)
    planned = _cc._calendar(_cc.stat(_cc.K/'fuyao_cache'/'trading_days.json'))
    last = max(dates)
    dates.update(d for d in planned if days[0][0] <= d <= last)
    return sorted(dates)


def _replay(td, row, bars, next_date, allow_close, drop):
    """价格用同一复权序列，涨停用当时的分价，特征只看决策日前的日线。"""
    if not bars:
        drop['无K线'] += 1
        return
    bar = bars.get(td)
    if not bar or bar['open'] <= 0 or bar['vol'] <= 0:
        drop['K线无决策日'] += 1
        return
    hist = [k for d,k in bars.items() if d < td]
    if len(hist) < 21:
        drop['历史不足21根'] += 1
        return
    yclose, op = hist[-1]['close'], bar['open']
    prev = _A._f(row.get('prev')) or yclose
    if prev <= 0 or abs(yclose - prev) / prev > .02:
        drop['昨收不符'] += 1
        return
    code = row['code']
    ap = row.get('auct_pct')
    ap = float(ap) if ap is not None else round((op/yclose-1)*100, 2)
    # 某些早期实时档只有 price，须与竞涨和日线交叉校验，不能把盘后刷价当开盘。
    raw_open = _A._f(row.get('open'))
    if not row.get('prev'):
        quote = raw_open or _A._f(row.get('price'))
        if quote > 0 and abs(quote/op-1) < .02:
            ref = round(quote / (1 + ap/100), 2)
            if ref > 0 and abs((quote/ref-1)*100-ap) < .006:
                prev, raw_open = ref, quote
    if not raw_open:
        raw_open = round(prev*(1+ap/100), 2) if row.get('prev') else op
    if abs(raw_open - _A.zt_price(code, prev)) < .005:
        drop['一字板(买不进)'] += 1
        return
    typ, factors = _judge(code, hist)
    factors.update(limitup_20=_A.had_limit_up(hist), type_tx=typ, prev=prev,
                   open=raw_open, price=raw_open, auct_pct=ap)
    candidate = dict(row, **factors)
    passed, _ = _A.hard_gate(candidate)
    nb = bars.get(next_date)
    valid = nb and nb['open'] > 0 and nb['vol'] > 0
    rec = dict(date=td, code=code, name=row.get('name') or '', apct=ap,
               vr=row.get('vol_ratio'), ar=row.get('auct_ratio'), amt=row.get('auct_amt'),
               yamt=row.get('auct_amt_yday'),
               vr5=factors['prev_vr5'], typ=typ, verdict=row.get('verdict_tx') or '',
               gate=passed, grade='未过门槛', old='未过门槛',
               r1o=(nb['open']/op-1)*100 if valid else None,
               r1c=(nb['close']/op-1)*100 if valid and nb['close'] > 0 else None,
               estimate=(bar['close']/op-1)*100 if allow_close and bar['close'] > 0 else None)
    return rec, candidate, abs(round((op/yclose-1)*100, 2) - ap)


def build_records(force=False):
    """不改存档。按日重判后缓存，切换区间或维度只需分组。"""
    with _cc.lock('auction_hist'):
        return _build_records(force)


def _build_records(force):
    paths = _files()
    session = _cc.session()
    key = _cc.digest(('hist3100', _A.RULE_VER, _A.RATING_VER, _fingerprint(paths),
                      _cc.stamp('daily', 'index'), session))
    now = datetime.datetime.now().timestamp()
    if not force and _CACHE['key'] == key and (session or now - _CACHE['at'] < _TTL):
        return _CACHE['recs'], _CACHE['meta']
    if not force and session:
        saved = _cc.get('auction_hist', key)
        if saved and saved.get('meta'):
            _CACHE.update(key=key, at=now, recs=saved['recs'], meta=saved['meta'])
            return saved['recs'], saved['meta']
    days = _load_archives(paths)
    calendar = _trade_calendar(days)
    following = dict(zip(calendar, calendar[1:]))
    recs, diffs, stocks = [], [], {}
    drop = dict.fromkeys(('无K线','K线无决策日','历史不足21根','昨收不符','一字板(买不进)'), 0)
    chk = dict(compared=0, agree=0, bad=[])
    for td, rows in days:
        today = []
        for row in rows:
            code = row.get('code') or ''
            if code not in stocks:
                stocks[code] = {k['date']: k for k in _kl(code, max(90, len(days)*2+32))}
            result = _replay(td, row, stocks[code], following.get(td),
                             td == session and td == calendar[-1], drop)
            if not result:
                continue
            rec, candidate, diff = result
            recs.append(rec)
            diffs.append(diff)
            if rec['gate']:
                today.append((rec, candidate))
            if row.get('type_tx'):
                chk['compared'] += 1
                if row['type_tx'] == rec['typ']:
                    chk['agree'] += 1
                elif len(chk['bad']) < 40:
                    chk['bad'].append(dict(date=td, code=code, name=rec['name'],
                                           saved=row['type_tx'], calc=rec['typ'], rule_v=row.get('rule_v')))
        _A.regrade([r for _, r in today])
        for rec, candidate in today:
            rec.update(grade=candidate['verdict_tx'], old=candidate['legacy_verdict_tx'])
    chk['pct'] = round(chk['agree']*100/chk['compared'], 1) if chk['compared'] else None
    meta = {'days': len(days), 'dates': [d for d, _ in days],
            'from': days[0][0] if days else '', 'to': days[-1][0] if days else '',
            'n_raw': sum(len(rows) for _, rows in days), 'n_used': len(recs), 'drop': drop,
            'apct_max_diff': round(max(diffs), 3) if diffs else None, 'chk': chk,
            'built_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'scan_dir': scan_dir()}
    _CACHE.update(key=key, at=now, recs=recs, meta=meta)
    if session and recs:
        _cc.put('auction_hist', key, dict(recs=recs, meta=meta))
    return recs, meta


def _stat(vals):
    """均值 / 胜率 / 最好 / 最差 —— vals 里 None 已剔除"""
    v = [x for x in vals if x is not None]
    if not v:
        return None
    return {
        'n': len(v),
        'avg': round(sum(v) / len(v), 2),
        'win': round(len([x for x in v if x > 0]) * 100.0 / len(v), 1),
        'best': round(max(v), 2),
        'worst': round(min(v), 2),
    }


# 类型展示顺序：先「昨日没涨停」的三家（弱转强打头，用户 m31696「弱转强最突出」），
#   再按连板梯队 n 进 n+1 从小到大。不按笔数排 —— 笔数多不代表该先看。
_TYPE_ORDER = {'弱转强': 0, '反包': 1, '首板': 2}


def _type_key(t):
    if t in _TYPE_ORDER:
        return (_TYPE_ORDER[t], 0, t)
    # 「一进二」→ (3, 1, ...)；「五进六」→ (3, 5, ...)
    try:
        n = int(str(t).split('进')[0]
                .replace('一', '1').replace('二', '2').replace('三', '3')
                .replace('四', '4').replace('五', '5').replace('六', '6')
                .replace('七', '7').replace('八', '8').replace('九', '9')
                .replace('十', '10'))
        return (3, n, t)
    except Exception:
        return (9, 99, t)


def _cap_ok(rec, cap):
    if cap == 'zt':
        return True                      # 一字板在上面已经剔掉了 = 全部都在涨停价以下
    lim = _CAP_LIM.get(cap)
    if lim is None:
        return True
    return rec['apct'] <= lim


# 闭区间下限，金额以元存储。7% 按评级的闭区间上沿独立处理。
_GROUPS = {
    'grade': _A.RATING_ORDER + ('未过门槛',),
    'old': ('主推','推荐','备选','备选*','观察','谨慎','未过门槛'),
    'compare': ('新核心＋强选','原主推＋推荐＋备选','共同命中','仅新命中','仅原命中'),
    'amount': ('＜3000万','3000–5000万','5000–7000万','7000万–1亿','≥1亿','缺数据'),
    'yamount': ('＜100万','100–300万','300–500万','500–1000万','1000–3000万','≥3000万','缺数据'),
    'volume': ('＜10','10–20','20–30','30–50','≥50','缺数据'),
    'gap': ('≤3%','3%–5%','5%–7%','＞7%')
}


def _labels(r, group):
    if group in ('grade', 'old', 'typ'):
        return [r[group]]
    labels = _GROUPS[group]
    if group == 'compare':
        new = r['grade'] in ('核心','强选')
        old = r['old'] in ('主推','推荐','备选')
        return [k for k, ok in zip(labels, (new, old, new and old, new and not old, old and not new)) if ok]
    if group == 'gap':
        return [labels[sum(r['apct'] > v for v in (3, 5, 7))]]
    if group == 'yamount':
        return [_bucket(r.get('yamt'), (1e6,3e6,5e6,10e6,30e6), labels)]
    amount = group == 'amount'
    value = r['amt' if amount else 'vr']
    cuts = (30e6, 50e6, _A.TRACK_AMOUNT, _A.RATING_AMOUNT) if amount else (10, 20, 30, 50)
    return [_bucket(value, cuts, labels)]


def _performance(rows, label):
    vals = [r['ret'] for r in rows if r['ret'] is not None]
    losses = -sum(v for v in vals if v < 0)
    gains = sum(v for v in vals if v > 0)
    extra = {}
    if rows and 'secondary' in rows[0]:
        valid = [r['repair_hit'] for r in rows if r.get('repair_hit') is not None]
        extra = dict(hits=sum(valid), signals=len(valid),
                     hit_rate=round(100*sum(valid)/len(valid), 2) if valid else None)
    return dict(**extra, label=label, n=len(vals), wins=sum(v > 0 for v in vals),
                win=round(sum(v > 0 for v in vals)*100/len(vals), 2) if vals else None,
                avg=round(sum(vals)/len(vals), 2) if vals else None,
                worst=round(min(vals), 2) if vals else None,
                pf=round(gains/losses, 2) if losses else None, no_loss=not losses and gains>0,
                estimated=sum(r['ret'] is not None and 'r1o' in r and r['r1o'] is None for r in rows),
                close=_stat([r.get('secondary', r['r1c']) for r in rows]))



# v3.10.0 共享分组及下钻逻辑。只从历史快照取因子，收益独立核算。
def _bucket(value, cuts, labels):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return '缺数据'
    return labels[sum(value >= cut for cut in cuts)] if math.isfinite(value) else '缺数据'


def _report(selected, dates, group, labels, order, pick, want_rows, period, **extra):
    groups = {}
    for row in selected:
        for key in labels(row, group):
            groups.setdefault(key, []).append(row)
    if group == 'date':
        order = sorted(groups, reverse=True)
    elif group == 'typ':
        order = sorted(groups, key=_type_key)
    if pick not in groups:
        pick = '合计'
    stats = [_performance(groups[k], k) for k in order if k in groups]
    total = _performance(selected, '合计')
    out = dict(ok=True, group=group, pick=pick, days=period, start=dates[0] if dates else '',
               end=dates[-1] if dates else '', sessions=len(dates), stats=stats, total=total,
               pending=len(selected)-total['n'], estimated=total['estimated'], **extra)
    if want_rows:
        rows = sorted(groups.get(pick, selected), key=lambda r:(r['date'], r['code']), reverse=True)
        out['rows'] = rows[:ROWS_MAX]
        out['rows_total'] = len(rows)
    return out


def _period(period):
    return int(period) if str(period) in ('5', '10', '20') else 0


def rating_stats(cap='zt', period=None, group=None, scope=None, estimate=True, want_rows=True, pick=None):
    records, meta = build_records()
    group = group if group in _GROUPS or group == 'typ' else 'grade'
    cap = cap if cap in CAPS else 'zt'
    period = _period(period)
    dates = meta['dates'][-period:]
    scope = 'all' if scope == 'all' else 'current'
    selected = [dict(r, ret=r['r1o'] if r['r1o'] is not None or not estimate else r['estimate'])
                for r in records if dates and r['date'] >= dates[0] and
                (scope == 'all' or r['gate']) and _cap_ok(r, cap)]
    return _report(selected, dates, group, _labels, _GROUPS.get(group), pick, want_rows,
                   period, cap=cap, scope=scope, estimate=estimate)


def strength_stats(qs, records, dates):
    """转强的昨量档按原始 VR5 判定，来源可追溯，补录不与实选重复计数。"""
    tiers = {'h15':'＞1.5', 'm13':'1.3–1.5', 'l12':'1.2–1.3'}
    sources = {'w2s':'转强存档', 'pad':'打板补录'}
    order = {'tier':tuple(tiers.values()), 'source':tuple(sources.values()),
             **{k:_GROUPS[k] for k in ('amount','yamount','volume','gap')}}
    group = qs.get('group') if qs.get('group') in order else 'tier'
    period = _period(qs.get('days'))
    cap = qs.get('cap') if qs.get('cap') in CAPS else 'zt'
    src = qs.get('source') if qs.get('source') in sources else 'all'
    if isinstance(dates, dict):
        dates = dates[src]
    dates = sorted(set(dates))[-period:]
    def labels(row, field):
        if field == 'source':
            return [sources[row['src']]]
        if field == 'tier':
            return [tiers[row['tier']]]
        return _labels(row, field)
    selected = [dict(r, ret=r['r1o']) for r in records if dates and r['date'] >= dates[0]
                and (src == 'all' or src == r['src']) and _cap_ok(r, cap)]
    return _report(selected, dates, group, labels, order[group], qs.get('pick'),
                   qs.get('rows') != '0', period, source=src, cap=cap,
                   pads=sum(r['src']=='pad' for r in selected))


def prediction_stats(qs, records, dates):
    # 预判只用选出日已知因子分组。转强判定和两种卖法有各自的有效分母。
    specs = {
        'vr5': ((1.5, 2, 3, 5), ('＜1.5','1.5–2','2–3','3–5','≥5')),
        'repair': ((2, 4, 6, 8), ('＜2%','2%–4%','4%–6%','6%–8%','≥8%')),
        'pct': ((-5, -2, 0, 3), ('＜−5%','−5%–−2%','−2%–0%','0%–3%','≥3%')),
        'zt_age': ((2, 3, 4, 5), ('前1日','前2日','前3日','前4日','前5日')),
        'cap_f': ((30, 60, 100, 200), ('＜30亿','30–60亿','60–100亿','100–200亿','≥200亿'))
    }
    group = qs.get('group') if qs.get('group') in specs else 'date'
    period = _period(qs.get('days'))
    dates = sorted(set(dates))[-period:]
    selected = [dict(r, ret=r['r1c'], secondary=r['r2o']) for r in records
                if dates and r['date'] >= dates[0]]
    def labels(row, field):
        return [row['date'] if field == 'date' else _bucket(row.get(field), *specs[field])]
    order = specs[group][1] + ('缺数据',) if group in specs else ()
    return _report(selected, dates, group, labels, order, qs.get('pick'), qs.get('rows')!='0', period)


def stats(cap='zt', want_rows=True, typ=None):
    """战绩统计。cap ∈ CAPS，默认 zt（全部）。

    v2.463 (用户 m32896): 逐笔不再写死「弱转强」——
      typ  要哪一类逐笔（'弱转强'/'反包'/'首板'/'一进二'…），默认弱转强；找不到就退回弱转强。

    返回:
      meta        存档概况（天数/范围/剔除原因/追判一致率）
      cap         当前档位
      cap_list    [{key,label,n}] —— 每个档位的**可算收益笔数**，给按钮上显示
      total       合计行
      types       [{type,n,o:{avg,win,best,worst},c:{...}}] 按 _type_key 排
      rows        所选类型的逐笔（want_rows=False 时不给，省流量）
                  按日期**从近到远**排，最多 ROWS_MAX 笔
      rows_typ    本次逐笔是哪个类型
      rows_total  该类型在本次档位下的总笔数（可能 > len(rows)，超了才截断）
      pending     缺次日行情、没进笔数的条数
    """
    recs, meta = build_records()
    cap = cap if cap in CAPS else 'zt'

    # 每个档位各有多少笔（笔数 = 有次日行情的，与胜率分母一致）
    cap_list = []
    for k in CAPS:
        n = len([r for r in recs if _cap_ok(r, k) and r['r1o'] is not None])
        cap_list.append({'key': k, 'label': CAP_TXT[k], 'n': n})

    picked = [r for r in recs if _cap_ok(r, cap)]
    done = [r for r in picked if r['r1o'] is not None or r['r1c'] is not None]
    pending = len(picked) - len(done)

    grp = {}
    for r in done:
        grp.setdefault(r['typ'], []).append(r)

    types = []
    for t in sorted(grp.keys(), key=_type_key):
        g = grp[t]
        row = {'type': t,
               'n': len(g),
               'o': _stat([x['r1o'] for x in g]),
               'c': _stat([x['r1c'] for x in g])}
        types.append(row)

    total = {'n': len(done),
             'o': _stat([x['r1o'] for x in done]),
             'c': _stat([x['r1c'] for x in done])}

    out = {
        'ok': True,
        'cap': cap,
        'cap_list': cap_list,
        'meta': {k: v for k, v in meta.items() if k != 'chk'},
        'chk': meta.get('chk'),
        'total': total,
        'types': types,
        'pending': pending,
    }
    if want_rows:
        # 点哪个类型就出哪个类型的逐笔（用户 m32896：「点击反包、首板这些行也要能切换」）
        want = str(typ or '').strip() or '弱转强'
        rows = [r for r in picked if r['typ'] == want]
        if not rows and want != '弱转强':
            # 该类型在当前档位下一笔都没有 —— 回落到弱转强，别给个空窗还不说原因
            want = '弱转强'
            rows = [r for r in picked if r['typ'] == '弱转强']
        # 2026-12-11 用户 m32896：「从上到下要按从近到远的历史排序」
        #   同日多笔按代码升序，保证同一天内部稳定（不然每次刷新顺序会飘）
        rows.sort(key=lambda x: (x['date'], x['code']), reverse=True)
        out['rows_typ'] = want
        out['rows_total'] = len(rows)
        out['rows'] = rows[:ROWS_MAX]
    return out


# ============================================================
# 自检
# ============================================================
def selftest():
    """跑一遍并核对几个硬指标 —— 改完这个模块先跑它，别直接开窗口"""
    recs, meta = build_records(force=True)
    st = stats('zt')
    out = []
    out.append('存档 %d 份 / %d 个交易日 %s ~ %s'
               % (len(_files()), meta['days'], meta['from'], meta['to']))
    out.append('原始 %d 笔 → 可买 %d 笔；剔除 %s'
               % (meta['n_raw'], meta['n_used'], meta['drop']))
    out.append('竞价涨幅 重算 vs 存档 最大差 %s（应 ≤0.01）' % meta['apct_max_diff'])
    out.append('类型追判 vs 存档自带：一致 %d/%d = %s%%（旧存档版本会低，正常）'
               % (meta['chk']['compared'], meta['chk']['compared'],
                  meta['chk']['pct']))
    out.append('档位笔数 %s' % {c['key']: c['n'] for c in st['cap_list']})
    out.append('缺次日行情 %d 笔（最后一两个交易日，未计入笔数）' % st['pending'])
    out.append('%-8s %5s %8s %7s %8s %7s' % ('类型', '笔数', '开→次开', '胜率', '开→次收', '胜率'))
    for t in st['types']:
        o, c = t['o'] or {}, t['c'] or {}
        out.append('%-8s %5d %+7.2f%% %6.1f%% %+7.2f%% %6.1f%%'
                   % (t['type'], t['n'], o.get('avg', 0), o.get('win', 0),
                      c.get('avg', 0), c.get('win', 0)))
    o, c = st['total']['o'] or {}, st['total']['c'] or {}
    out.append('%-8s %5d %+7.2f%% %6.1f%% %+7.2f%% %6.1f%%'
               % ('合计', st['total']['n'], o.get('avg', 0), o.get('win', 0),
                  c.get('avg', 0), c.get('win', 0)))
    return '\n'.join(out)


if __name__ == '__main__':
    print(selftest())
