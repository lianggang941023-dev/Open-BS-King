# -*- coding: utf-8 -*-
"""竞价转强 · 历史战绩统计（v2.464 2026-12-12 用户 m33714）

用途：「竞价转强」按钮**右键**弹出的战绩窗口（与「竞价打板」右键那颗同款）。
数据 = data_archive/scan_auction2/ 的全部竞价转强存档 + 本地 K 线（kline_data/daily/）
—— 这两样在 9:25 那一刻都已经在磁盘上，所以这是**纯离线复盘**：零网络、随时可跑。

───────────────────────────────────────────────────────────────────────────
★ 与「竞价打板」战绩窗（auction_hist.py）的三处根本差异
───────────────────────────────────────────────────────────────────────────
  ① 目录不同：本模式写 data_archive/scan_auction2/（与打板 scan/ 同级、不同名），
     两边**互不覆盖** —— 打板那份真竞价快照不可再生，绝不能混着读。
  ② 主表分组不再是「类型」：竞价转强 v2.464 起 W2S_ONLY=True，**只收弱转强**，
     全都是弱转强就没有类型可区分 ⇒ 主表按**昨VR5 三档**分组（用户 m33714 原话：
     「VR5的门槛改成分为三档。>1.5为彩虹色，≤1.5但≥1.3为金色，≥1.2但<1.3为淡黄色」
     「方便我根据昨VR5配置仓位」—— 所以这三档就是配仓位的依据，必须单独统计）。
  ③ 逐笔不再按类型切换：同上，只有一种类型 ⇒ 逐笔直接给全部（最近 ROWS_MAX 笔）。

───────────────────────────────────────────────────────────────────────────
★ 为什么是「追判」而不是直接读存档
───────────────────────────────────────────────────────────────────────────
  旧存档（12-04~12-11 那批）是**旧规则**落的：当时还没有「只收弱转强 / 市值 0~500 /
  剔除一字板」这些 v2.464 条件，里面混着「一进二」之类的票，rule_v 也是 v449/v457。
  所以这里**一律按当前规则从 K 线重算**，判据不另写一份，直接调用 auction_scan 的
  _lianban_before / _limitup_within / type_text —— 规则以后改了这里自动跟着改，
  不会出现"两处各写一套、慢慢分家"。
  ⇒ 于是旧存档里那些「一进二」会被自然过滤掉（type_text 追判 ≠ 弱转强 ⇒ 不收），
    这正是用户要的「后面重新累积数据」—— 旧文件不删，靠新规则自然筛。

───────────────────────────────────────────────────────────────────────────
★ 口径（每一项都跟生产代码对齐，不自己发明）
───────────────────────────────────────────────────────────────────────────
  决策日      = 存档里的 trade_date（不是文件名、不是今天）
  昨日        = 决策日之前那根 K 线（hist[-1]），hist 严格排除决策日
  只收弱转强  = 追判 type_text(...) == '弱转强'（判据见 auction_scan.type_text）
  一字板      = 决策日**开盘价 == 涨停价** ⇒ 买不进，不进统计
                 涨停价用 auction_scan.zt_price()（round-half-up，不是 Python round）
  收益「开→次开」= (次日开盘 - 当日开盘) / 当日开盘 ×100   ← 用户口径「今日买明日开盘必卖」
  收益「开→次收」= (次日收盘 - 当日开盘) / 当日开盘 ×100   ← 多拿一天（对齐用）
  缺次日行情   = 最后一两个交易日的票，收益算不出来 ⇒ 不计入笔数，单独报数

★ 为什么收益用本地 K 线而不是存档里的 price:
  存档的 price 在 9:30 之后会被实时行情覆盖成收盘价（_patch_scan_slot 的已知行为），
  拿它算收益等于"用收盘价当买入价"。K 线的 open 才是那一天真正的开盘价。

★ 性能：读 K 线 CSV 尾部 90 行（read_csv_tail 是 seek 倒读，不是把 1650 行全解析）。
  窗口打开时现算完全够用；但档位切换不该重新算一遍 ⇒ 记录缓存在内存里，只重算聚合。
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

# 竞价涨幅档位（沿用打板那颗的累积口径，方便两边对照）—— 都是**上限**
CAPS = ('a3', 'a5', 'a7', 'zt')
CAP_TXT = {'a3': '≤3%', 'a5': '≤5%', 'a7': '≤7%', 'zt': '<涨停价(全部)'}
_CAP_LIM = {'a3': 3.0, 'a5': 5.0, 'a7': 7.0}

# 昨VR5 三档（★ 与 terminal.html 的 auc2Vr5() **逐位对齐**，改一边必须改另一边）
#   > 1.5          → 彩虹 (rainbow)
#   1.3 ≤ v ≤ 1.5  → 金色 (gold)
#   1.2 ≤ v < 1.3  → 淡黄 (lyellow)
#   ⚠ 分档用**未四舍五入的原始值**判定：1.504 若先 round 成 1.50 会被错判成金档。
VR_TIERS = ('h15', 'm13', 'l12')
# v2.467 (用户 m35475): 档位文字不再带「彩虹 / 金 / 淡黄」——颜色本身已经染在字上了，
#   再写一遍颜色描述是重复信息。只留区间。
VR_TXT = {'h15': '>1.5', 'm13': '1.3~1.5', 'l12': '1.2~1.3'}
VR_RANK = {'h15': 0, 'm13': 1, 'l12': 2}
VR_LO = 1.2          # 与 auction_scan.W2S_VR_LO 一致（入选闸，严格大于）
VR_MID = 1.3
VR_HI = 1.5

# 逐笔最多给多少笔（与打板那颗一致：用户 m32896「逐笔历史至多只展示最近 100 笔」）
ROWS_MAX = 100

# ── 打板存档补录（v2.465 2026-12-12 用户 m35057） ────────────────────────
# 用户原话：「能不能把『竞价打板』里的弱转强的数据拷过来…这边的条件起码是完全包含
# 『竞价打板』那边的弱转强的…但不希望这边的记录太少，当前只有一条东华软件。」
#
# 为什么要补：scan_auction2/ 是 v2.450 才建的独立目录，只有 12-04 之后的数据，
# 而打板 scan/ 从 11-13 就在跑 ⇒ 转强这边几乎白纸一张。
# 怎么补：**不是**直接照抄打板的 type_tx（那是打板旧规则判的），而是把打板存档里的
# **每一行**（724 行）都拿 v2.464 的转强规则重判一遍 —— 弱转强 + 一字板剔除 +
# 昨VR5 ≥1.2 + 追判一致 才算数。这样两边口径永远一致，将来规则再改也自动跟。
# 两边同一天同一只票都有时**以 scan_auction2 为准**（它才是本模式真出的票）。
PAD_SUPPLEMENT = True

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
            return _arc.SCAN2_DIR
        except Exception:
            pass
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(base), 'data_archive', 'scan_auction2')


def _files():
    """该目录下全部 `auction2_<日期>_...json`（排除 auction2_latest.json —— 它和某一份重复）"""
    d = scan_dir()
    out = []
    try:
        for nm in os.listdir(d):
            if not nm.startswith('auction2_'):
                continue
            if nm == 'auction2_latest.json':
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
# 打板存档（补录用）—— 与 scan_dir() 并列的第二来源
# ============================================================
def pad_dir():
    """『竞价打板』的存档目录 data_archive/scan/（只读，绝不写）"""
    if _arc is not None:
        try:
            return _arc.SCAN_DIR
        except Exception:
            pass
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(base), 'data_archive', 'scan')


def _pad_files():
    """打板目录下全部 `auction_<日期>_...json`（排除 auction_latest.json）"""
    if not PAD_SUPPLEMENT:
        return []
    d = pad_dir()
    if not os.path.isdir(d):
        return []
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
    vr5 = (yday['vol'] / pv5) if pv5 > 0 else None
    fake = {
        'lianban_y': _A._lianban_before(hist),
        'prev_yin': yday['close'] < yday['open'],
        'prev_up_vol': (len(hist) >= 2 and yday['vol'] > hist[-2]['vol']),
        'prev_dn_vol': (len(hist) >= 2 and yday['vol'] < hist[-2]['vol']),
        'prev_vr5': (round(vr5, 2) if vr5 is not None else None),
        'prev_zt5': _A._limitup_within(hist, _A.W2S_ZT_LOOKBACK),
    }
    return _A.type_text(fake), fake, vr5


def vr_tier(v):
    """昨VR5 → 三档 key。★ 与 terminal.html:auc2Vr5() 逐位对齐。
    v 为 None 或低于入选线 ⇒ None（这种行本来就不会出现在本模式里，
      但旧存档可能残留，一律不收）。"""
    if v is None:
        return None
    v = float(v)
    if v > VR_HI:
        return 'h15'
    if v >= VR_MID:
        return 'm13'
    if v >= VR_LO:
        return 'l12'
    return None


def _judge_one(code, td, r, next_day):
    """单笔 → 记录 dict；被剔除时返回 (None, drop_key)

    ★ 这是 build_records 的**唯一**逐笔逻辑 —— 转强存档与打板补录都走它，
      保证两个来源口径完全一致（用户 m35057 的核心诉求：宁可多几只也要同口径）。
    """
    kp = _kl(code)
    if not kp:
        return None, '无K线'
    dates = [x['date'] for x in kp]
    if td not in dates:
        return None, 'K线无决策日'
    i = dates.index(td)
    if i < 21:                       # 与 evaluate_one 同门槛（要 21 根历史才判）
        return None, '历史不足21根'
    hist = kp[:i]                    # 决策日之前 —— 严格不含当日，无未来函数
    bar = kp[i]
    yday = hist[-1]
    prev = yday['close']
    if prev <= 0 or bar['open'] <= 0:
        return None, '昨收不符'
    # 交叉校验：本地昨收 必须 ≈ 存档快照里的昨收（防除权/数据不同步）
    qprev = r.get('prev')
    try:
        qprev = float(qprev) if qprev else 0.0
    except Exception:
        qprev = 0.0
    if qprev > 0 and abs(prev - qprev) / qprev > 0.02:
        return None, '昨收不符'
    op = bar['open']
    # 一字板（开盘即涨停）⇒ 买不进，不进统计。涨停价用生产的 zt_price()
    zt = _A.zt_price(code, prev)
    if zt and abs(op - zt) < 0.005:
        return None, '一字板(买不进)'
    typ, fake, vr5 = _judge(code, hist)
    if typ != '弱转强':
        # 旧存档里混进来的「一进二 / 反包 / 首板」—— v2.464 起本模式不收，直接跳过
        return None, '非弱转强(旧存档残留)'
    tier = vr_tier(vr5)
    if tier is None:
        return None, '昨VR5 未达 1.2'
    apct = (op - prev) / prev * 100.0
    # 收益：当日开盘买 → 次日开盘 / 次日收盘
    r1o = r1c = None
    if i + 1 < len(kp) and kp[i+1]["date"] == next_day and kp[i+1].get("vol",0)>0:
        nb = kp[i + 1]
        if nb['open'] > 0:
            r1o = (nb['open'] - op) / op * 100.0
        if nb['close'] > 0:
            r1c = (nb['close'] - op) / op * 100.0
    rec = {
        'date': td, 'code': code, 'name': r.get('name') or '',
        'apct': round(apct, 2),
        'amt': r.get('auct_amt'), 'yamt': r.get('auct_amt_yday'),
        'vr': r.get('vol_ratio'), 'ar': r.get('auct_ratio'),
        'vr5': (round(vr5, 2) if vr5 is not None else None),
        'tier': tier,
        'verdict': r.get('verdict_tx') or '',
        'r1o': r1o,
        'r1c': r1c,
    }
    # 存档里的竞价涨幅（只用于交叉校验，不参与统计）
    try:
        _as = float(r.get('auct_pct')) if r.get('auct_pct') is not None else None
    except Exception:
        _as = None
    diff = (abs(round(apct, 2) - _as) if _as is not None else None)
    return rec, diff


def build_records(force=False):
    """全部历史逐笔记录（缓存 180 秒 / 存档变动即失效）

    每条: {date, code, name, apct, vr, ar, vr5, tier, verdict, r1o, r1c, src}
      apct  竞价涨幅（用 K 线真实开盘价重算，存档那份做交叉校验用）
      vr5   昨VR5（**显示用**四舍五入 2 位）
      tier  'h15'/'m13'/'l12' —— 用未四舍五入的原始值判档
      r1o/r1c 两种卖法的收益(%)；None = 缺次日行情
      src   'w2s' = 竞价转强自己出的票 / 'pad' = 从打板存档补录的
    返回 (recs, meta)
    """
    paths = _files()
    ppaths = _pad_files()
    key = _fingerprint(paths) + ' || ' + _fingerprint(ppaths) + ' || ' + ('1' if PAD_SUPPLEMENT else '0')
    key=_cc.digest(('hist3100b',key,_cc.stamp('daily','index','maps'),_cc.session()))
    now = datetime.datetime.now().timestamp()
    if (not force) and _CACHE['key'] == key and _CACHE['recs'] \
            and (_cc.session() or (now - _CACHE['at']) < _TTL):
        return _CACHE['recs'], _CACHE['meta']

    if not force and _cc.session():
        saved=_cc.get('auction_hist2',key)
        if saved and saved.get('recs') and saved.get('meta'):
            _CACHE.update(key=key,at=now,recs=saved['recs'],meta=saved['meta'])
            return saved['recs'],saved['meta']
    recs = []
    drop = {'无K线': 0, 'K线无决策日': 0, '历史不足21根': 0, '昨收不符': 0,
            '一字板(买不进)': 0, '非弱转强(旧存档残留)': 0, '昨VR5 未达 1.2': 0}
    days = _load_archives(paths)
    pdays = _load_archives(ppaths) if ppaths else []
    from quant_terminal.auction_hist import _trade_calendar
    dates = sorted({d for d, _ in days + pdays})
    calendar = _trade_calendar([(d, []) for d in dates])
    following = dict(zip(calendar, calendar[1:]))
    n_raw = 0
    apct_diff = []

    # ① 本模式自己出的票（scan_auction2/）
    for td, rows in days:
        for r in rows:
            n_raw += 1
            rec, dd = _judge_one(str(r.get('code') or ''), td, r, following.get(td))
            if rec is None:
                drop[dd] = drop.get(dd, 0) + 1
                continue
            if dd is not None:
                apct_diff.append(dd)
            rec['src'] = 'w2s'
            recs.append(rec)

    # ② 打板存档补录（scan/，只读）—— 同一 (日期,代码) 以 ① 为准
    seen = set((r['date'], r['code']) for r in recs)
    n_pad_raw = 0
    n_pad_used = 0
    pad_drop = {'无K线': 0, 'K线无决策日': 0, '历史不足21根': 0, '昨收不符': 0,
                '一字板(买不进)': 0, '非弱转强(旧存档残留)': 0, '昨VR5 未达 1.2': 0}
    if ppaths:
        for td, rows in pdays:
            for r in rows:
                n_pad_raw += 1
                code = str(r.get('code') or '')
                if (td, code) in seen:
                    continue          # 本模式自己出过，不重复计
                rec, dd = _judge_one(code, td, r, following.get(td))
                if rec is None:
                    pad_drop[dd] = pad_drop.get(dd, 0) + 1
                    continue
                rec['src'] = 'pad'
                seen.add((td, code))
                recs.append(rec)
                n_pad_used += 1

    # 日期范围按**全部记录**算（含补录），否则窗口头会写成 12-04~12-11 却显示 16 笔
    all_dates = sorted(set(r['date'] for r in recs))
    if all_dates:
        d_from, d_to = all_dates[0], all_dates[-1]
        n_days = len(all_dates)
    else:
        d_from = d_to = ''
        n_days = 0

    meta = {
        'days': len(days),                # 本模式自己的存档天数（保留原义）
        'dates': dates,
        'archive_dates': {'w2s':[td for td, _ in days], 'pad':[td for td, _ in pdays], 'all':dates},
        'days_all': n_days,               # 含补录后的总交易日数
        'from': d_from,
        'to': d_to,
        'n_raw': n_raw,
        'n_used': len([r for r in recs if r.get('src') == 'w2s']),
        'drop': drop,
        'apct_max_diff': (round(max(apct_diff), 3) if apct_diff else None),
        'built_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'scan_dir': scan_dir(),
        # ── 补录相关（用户 m35057：把打板那边的弱转强拷过来）──
        'pad_on': bool(PAD_SUPPLEMENT),
        'pad_dir': pad_dir(),
        'pad_days': (len(pdays) if ppaths else 0),
        'pad_raw': n_pad_raw,
        'pad_used': n_pad_used,
        'pad_drop': pad_drop,
        'n_all': len(recs),
    }
    if _cc.session() and recs:
        _cc.put('auction_hist2',key,dict(recs=recs,meta=meta))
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


def _cap_ok(rec, cap):
    if cap == 'zt':
        return True                      # 一字板在上面已经剔掉了 = 全部都在涨停价以下
    lim = _CAP_LIM.get(cap)
    if lim is None:
        return True
    return rec['apct'] <= lim


def stats(cap='zt', want_rows=True):
    """战绩统计。cap ∈ CAPS，默认 zt（全部）。

    返回:
      meta        存档概况（天数/范围/剔除原因/交叉校验）
      cap         当前档位
      cap_list    [{key,label,n}] —— 每个档位的**可算收益笔数**，给按钮上显示
      total       合计行
      tiers       [{key,label,vr5,n,o:{...},c:{...}}] 按昨VR5 从高到低排
      rows        逐笔（want_rows=False 时不给，省流量）
                  按日期**从近到远**排，最多 ROWS_MAX 笔
      rows_total  本次档位下的总笔数（可能 > len(rows)，超了才截断）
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
        grp.setdefault(r['tier'], []).append(r)

    tiers = []
    for k in sorted(grp.keys(), key=lambda x: VR_RANK.get(x, 9)):
        g = grp[k]
        # 该档 VR5 的实际范围，给窗口写「实测 1.31~1.49」这种说明用
        vs = [x['vr5'] for x in g if x['vr5'] is not None]
        tiers.append({
            'key': k,
            'label': VR_TXT.get(k, k),
            'vr5_lo': (round(min(vs), 2) if vs else None),
            'vr5_hi': (round(max(vs), 2) if vs else None),
            'n': len(g),
            'o': _stat([x['r1o'] for x in g]),
            'c': _stat([x['r1c'] for x in g]),
        })

    total = {'n': len(done),
             'o': _stat([x['r1o'] for x in done]),
             'c': _stat([x['r1c'] for x in done])}

    out = {
        'ok': True,
        'cap': cap,
        'cap_list': cap_list,
        'meta': meta,
        'total': total,
        'tiers': tiers,
        'pending': pending,
    }
    if want_rows:
        # 这个模式只有一种类型（弱转强），逐笔不再按类型切 —— 直接全部给
        rows = list(picked)
        # 与打板那颗一致：从上到下按从近到远；同日多笔按代码升序（保证顺序稳定不飘）
        rows.sort(key=lambda x: (x['date'], x['code']), reverse=True)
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
    out.append('【本模式存档】%d 份 / %d 个交易日'
               % (len(_files()), meta['days']))
    out.append('  原始 %d 笔 → 可统计 %d 笔；剔除 %s'
               % (meta['n_raw'], meta['n_used'], meta['drop']))
    if meta.get('pad_on'):
        out.append('【打板补录】%d 份 / %d 个交易日（%s）'
                   % (len(_pad_files()), meta.get('pad_days', 0), meta.get('pad_dir', '')))
        out.append('  原始 %d 笔 → 补录 %d 笔；剔除 %s'
                   % (meta.get('pad_raw', 0), meta.get('pad_used', 0), meta.get('pad_drop', {})))
        out.append('  合计 %d 笔（本模式 %d + 补录 %d）· %s ~ %s'
                   % (meta.get('n_all', 0), meta['n_used'], meta.get('pad_used', 0),
                      meta['from'], meta['to']))
    out.append('竞价涨幅 重算 vs 存档 最大差 %s（应 ≤0.01）' % meta['apct_max_diff'])
    out.append('档位笔数 %s' % {c['key']: c['n'] for c in st['cap_list']})
    out.append('缺次日行情 %d 笔（最后一两个交易日，未计入笔数）' % st['pending'])
    out.append('%-14s %5s %8s %7s %8s %7s' % ('昨VR5档', '笔数', '开→次开', '胜率', '开→次收', '胜率'))
    for t in st['tiers']:
        o, c = t['o'] or {}, t['c'] or {}
        rng = ('%.2f~%.2f' % (t['vr5_lo'], t['vr5_hi'])
               if t['vr5_lo'] is not None else '--')
        out.append('%-14s %5d %+7.2f%% %6.1f%% %+7.2f%% %6.1f%%   (实测 %s)'
                   % (t['label'], t['n'], o.get('avg', 0), o.get('win', 0),
                      c.get('avg', 0), c.get('win', 0), rng))
    o, c = st['total']['o'] or {}, st['total']['c'] or {}
    out.append('%-14s %5d %+7.2f%% %6.1f%% %+7.2f%% %6.1f%%'
               % ('合计', st['total']['n'], o.get('avg', 0), o.get('win', 0),
                  c.get('avg', 0), c.get('win', 0)))
    return '\n'.join(out)


if __name__ == '__main__':
    print(selftest())
