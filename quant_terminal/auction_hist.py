# -*- coding: utf-8 -*-
"""竞价打板 · 历史战绩统计（v2.462 2026-12-11 用户 m31696）

用途：「竞价打板」按钮**右键**弹出的战绩窗口。数据 = data_archive/scan/ 的全部
竞价打板存档 + 本地 K 线（kline_data/daily/）—— 这两样在 9:25 那一刻都已经在
磁盘上，所以这是**纯离线复盘**：零网络、零未来函数、随时可跑。

───────────────────────────────────────────────────────────────────────────
★ 为什么必须「追判类型」，不能直接读存档里的 type_tx
───────────────────────────────────────────────────────────────────────────
  ① 存档的 type_tx 是 2026-12-01（v2.425）才开始写的 —— 11-13 ~ 11-30 那 12 份
     一个字段都没有（整列不存在）。
  ② 12-01 ~ 12-03 那三份是**旧规则**落的：当时还没有「反包」这个类型（v2.457 才加），
     弱转强门槛还是 1.5（v2.445 才降到 1.2），也没有「5 日内必须有涨停」那条。
  所以直接读 = 同一套规则被算成三种口径，比不出来。
  ⇒ 这里**一律按当前规则从 K 线重算**：判据不另写一份，直接调用 auction_scan 的
    _lianban_before / _limitup_within / type_text —— 以后规则再改，这里自动跟着改，
    不会出现"两处各写一套、慢慢分家"。
  ⇒ 与存档自带的 type_tx 做交叉校验（stats() 返回 chk 字段），结果：随存档版本
     从旧到新是 73% → 100%，差异**全部**来自旧规则，不是追判算错。

───────────────────────────────────────────────────────────────────────────
★ 口径（每一项都跟生产代码对齐，不自己发明）
───────────────────────────────────────────────────────────────────────────
  决策日      = 存档里的 trade_date（不是文件名、不是今天）
  昨日        = 决策日之前那根 K 线（hist[-1]），hist 严格排除决策日
  一字板      = 决策日**开盘价 == 涨停价** ⇒ 买不进，不进统计
                涨停价用 auction_scan.zt_price()（round-half-up，不是 Python round）
  收益「开→次开」= (次日开盘 - 当日开盘) / 当日开盘 ×100   ← 用户口径「今日买明日开盘必卖」
  收益「开→次收」= (次日收盘 - 当日开盘) / 当日开盘 ×100   ← 多拿一天（对齐用）
  缺次日行情   = 最后一两个交易日的票，收益算不出来 ⇒ 不计入笔数，单独报数

★ 为什么收益用本地 K 线而不是存档里的 price:
  存档的 price 在 9:30 之后会被实时行情覆盖成收盘价（_patch_scan_slot 的已知行为），
  拿它算收益等于"用收盘价当买入价"。K 线的 open 才是那一天真正的开盘价。

★ 性能：583 笔 × 读 K 线 CSV 尾部 90 行 ≈ 0.4 秒（read_csv_tail 是 seek 倒读，
  不是把 1650 行全解析）。窗口打开时现算完全够用，没必要落盘一份会过期的中间文件；
  但档位切换（≤3%/≤5%/≤7%/全部）不该重新算一遍 ⇒ 记录缓存在内存里，只重算聚合。
"""
import datetime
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
def _kl(code):
    """读这只票的 K 线尾部（90 根够用：追判最多看 6 根、收益看次日 1 根）"""
    c = str(code or '')
    if len(c) != 6:
        return []
    pre = 'SH' if c[0] == '6' else ('BJ' if c[0] in '48' else 'SZ')
    p = os.path.join(_A.kline_dir(), pre + c + '.csv')
    if not os.path.exists(p):
        return []
    return _A.read_csv_tail(p, 90)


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


def build_records(force=False):
    """全部历史逐笔记录（缓存 180 秒 / 存档变动即失效）

    每条: {date, code, name, apct, vr, ar, typ, verdict, r1o, r1c}
      apct  竞价涨幅（用 K 线真实开盘价重算，存档那份做交叉校验用）
      r1o/r1c 两种卖法的收益(%)；None = 缺次日行情
    返回 (recs, meta)
    """
    paths = _files()
    key = _fingerprint(paths)
    key=_cc.digest((key,_cc.stamp('daily','index','maps'),_cc.session()))
    now = datetime.datetime.now().timestamp()
    if (not force) and _CACHE['key'] == key and _CACHE['recs'] \
            and (_cc.session() or (now - _CACHE['at']) < _TTL):
        return _CACHE['recs'], _CACHE['meta']

    if not force and _cc.session():
        saved=_cc.get('auction_hist',key)
        if saved and saved.get('recs') and saved.get('meta'):
            _CACHE.update(key=key,at=now,recs=saved['recs'],meta=saved['meta'])
            return saved['recs'],saved['meta']
    recs = []
    drop = {'无K线': 0, 'K线无决策日': 0, '历史不足21根': 0, '昨收不符': 0,
            '一字板(买不进)': 0}
    days = _load_archives(paths)
    n_raw = 0
    apct_diff = []
    chk = {'compared': 0, 'agree': 0, 'bad': []}

    for td, rows in days:
        for r in rows:
            n_raw += 1
            code = str(r.get('code') or '')
            kp = _kl(code)
            if not kp:
                drop['无K线'] += 1
                continue
            dates = [x['date'] for x in kp]
            if td not in dates:
                drop['K线无决策日'] += 1
                continue
            i = dates.index(td)
            if i < 21:                       # 与 evaluate_one 同门槛（要 21 根历史才判）
                drop['历史不足21根'] += 1
                continue
            hist = kp[:i]                    # 决策日之前 —— 严格不含当日，无未来函数
            bar = kp[i]
            yday = hist[-1]
            prev = yday['close']
            if prev <= 0 or bar['open'] <= 0:
                drop['昨收不符'] += 1
                continue
            # 交叉校验：本地昨收 必须 ≈ 存档快照里的昨收（防除权/数据不同步）
            qprev = r.get('prev')
            try:
                qprev = float(qprev) if qprev else 0.0
            except Exception:
                qprev = 0.0
            if qprev > 0 and abs(prev - qprev) / qprev > 0.02:
                drop['昨收不符'] += 1
                continue
            op = bar['open']
            # 一字板（开盘即涨停）⇒ 买不进，不进统计。涨停价用生产的 zt_price()
            zt = _A.zt_price(code, prev)
            if zt and abs(op - zt) < 0.005:
                drop['一字板(买不进)'] += 1
                continue
            apct = (op - prev) / prev * 100.0
            # 存档里的竞价涨幅（只用于交叉校验，不参与统计）
            try:
                _as = float(r.get('auct_pct')) if r.get('auct_pct') is not None else None
            except Exception:
                _as = None
            if _as is not None:
                apct_diff.append(abs(round(apct, 2) - _as))
            typ, fake = _judge(code, hist)
            # 追判 vs 存档自带 type_tx（只有 12-01 起的存档才有这个字段）
            _st = r.get('type_tx')
            if _st:
                chk['compared'] += 1
                if _st == typ:
                    chk['agree'] += 1
                elif len(chk['bad']) < 40:
                    chk['bad'].append({'date': td, 'code': code, 'name': r.get('name'),
                                       'saved': _st, 'calc': typ,
                                       'rule_v': r.get('rule_v')})
            # 收益：当日开盘买 → 次日开盘 / 次日收盘
            r1o = r1c = None
            if i + 1 < len(kp):
                nb = kp[i + 1]
                if nb['open'] > 0:
                    r1o = (nb['open'] - op) / op * 100.0
                if nb['close'] > 0:
                    r1c = (nb['close'] - op) / op * 100.0
            # v2.463 (用户 m32896): 逐笔要显示「昨VR5」—— 追判时已经算出来了
            #   （fake['prev_vr5']，就是昨量 ÷ 前5日均量），之前没往记录里存，现在补上。
            _v5 = fake.get('prev_vr5')
            recs.append({
                'date': td, 'code': code, 'name': r.get('name') or '',
                'apct': round(apct, 2),
                'vr': r.get('vol_ratio'), 'ar': r.get('auct_ratio'),
                'vr5': (round(_v5, 2) if _v5 is not None else None),
                'typ': typ, 'verdict': r.get('verdict_tx') or '',
                'r1o': (round(r1o, 2) if r1o is not None else None),
                'r1c': (round(r1c, 2) if r1c is not None else None),
            })

    meta = {
        'days': len(days),
        'from': days[0][0] if days else '',
        'to': days[-1][0] if days else '',
        'n_raw': n_raw,
        'n_used': len(recs),
        'drop': drop,
        'apct_max_diff': (round(max(apct_diff), 3) if apct_diff else None),
        'chk': {'compared': chk['compared'], 'agree': chk['agree'],
                'pct': (round(chk['agree'] * 100.0 / chk['compared'], 1)
                        if chk['compared'] else None),
                'bad': chk['bad']},
        'built_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'scan_dir': scan_dir(),
    }
    if _cc.session() and recs:
        _cc.put('auction_hist',key,dict(recs=recs,meta=meta))
    _CACHE.update({'key': key, 'at': now, 'recs': recs, 'meta': meta})
    return recs, meta


# ============================================================
# 聚合
# ============================================================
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
