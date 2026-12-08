# -*- coding: utf-8 -*-
"""
竞价选股 (auction2) —— 独立模块 · v2.449 · 2026-12-05

=====================================================================
🔴 硬约束 (用户 m22333 原话):
   「做"竞价选股"模式全程不能导致"竞价打板"模式的代码和数据被篡改。」
   ⇒ 本文件**只 import auction_scan, 绝不修改它**。
     auction_scan.py 的常量 / 函数 / 落盘 / 归档一个字节都不动。
     打板的一切行为保持原样。
=====================================================================

与「竞价打板」的唯一差别 (用户 m22500 逐条拍板):
  ① 流通市值    < 160 亿        →  160 ~ 400 亿 (含两端)
  ② 昨成交额    >= 5000 万      →  >= 1 亿
  ③ 昨竞价额    (无入场闸)      →  > 1000 万才进列表
       用户原话:「昨竞价额只要＞1000万就放进去, 我自己会根据"昨竞额(万)"这个表头
                 来二次筛选」
  ④ 现价上限    < 50 元         →  < 100 元
  ⑤ 20日内涨停  保留 (用户原话「没有涨停就没有资金关注度」)
  ⑥ 昨阳线      **v2.456 起废止** (与打板同步, 用户 m28590 明确「一起改」)
       原为照搬打板 (用户 m22569), 打板已于 v2.456 去掉这条, 选股同步去掉。
       理由同打板: 「弱转强」判据本身要求昨阴线, 两条规则互斥。
  ⑦ 其余条件 (竞价涨幅>=1% / 竞总比>=2% / 量比>=5 / 结论五条规则 / 主推区间
     [4.5%,6%] / 淘汰线 7% / 弱转强判据) **全部与打板一致**。

为什么「昨竞价额」这道闸必须新写一段取数:
   打板的 auct_amt_yday 是在 **screen() 之后**的「竞昨比」段才填的(只给进列表的
   20~40 只算, 省网络)。而本模式要把它当**入场条件**, 必须在 hard_gate 之前就
   拿到 —— 所以这里对**粗筛后的全部候选**提前取一次昨日 09:30 定格 bar。
   粗筛后约 100~200 只, 16 线程 ≈ 1~2 秒。

为什么昨竞价额取不到就整票不放行:
   用户口径是「>1000万就放进去」—— 拿不到数据就无法证明它 >1000万, 只能拦掉。
   拦掉的数量会单独打日志, 不会静默清空列表。
"""

import os
import math
import time
import sys

import auction_scan as _A

# ---- 从打板模块原样取用 (只读, 不改) --------------------------------
#   ★ 只 import 本文件真正用到的符号; 其余(换手/涨停统计/量比等)由
#     evaluate_one() / to_scan_rows() / type_text() 在打板模块内部自己用。
from auction_scan import (
    # 时间/工具
    _now, _today, _data_date_from_ts,
    in_auction_window,
    # 板块/涨停
    is_main_board, is_st, limit_up_pct, zt_price,
    # 取数
    fetch_quotes, fetch_index_auction, fetch_auction_bar, fetch_day_kline,
    _prev5_vol,
    # K线/市值/封板率
    kline_dir, read_csv_tail, _cap_of, seal_rate,
    # 判定
    evaluate_one, screen, type_text,
    # 一字板参考旁路
    scan_refs,
)

# =====================================================================
# 本模式自己的常量 —— 与打板同名但取值不同, 互不干扰
# =====================================================================
MODE_KEY = 'auction2'
MODE_NAME = '竞价选股'
RULE_VER = 'v457'          # 供 _rejudge_old_auction_rows 判断要不要重判

# ① 市值区间 (亿元, 昨收口径, 含两端)
MKT_CAP_MIN = 160.0
MKT_CAP_MAX = 400.0

# ④ 现价上限 (元, 用今开价) —— 打板是 50
PRICE_MAX = 100.0

# ② 昨成交额下限 (元) —— 打板是 5e7
YDAY_AMT_MIN = 1e8
HARD_PREV_AMT_MIN = YDAY_AMT_MIN

# ③ 昨竞价额入场闸 (元) —— 打板没有这道闸, 打板只用它做 A/B/C 分组(3000万)
AUCT_AMT_YDAY_MIN = 1e7
#   结论分组的「昨竞价额门槛」跟着入场闸走, 否则分组恒为 C
AY_STRONG = AUCT_AMT_YDAY_MIN

# ---- 以下与打板完全一致, 直接沿用打板模块的值 (不复制, 免得两处漂移) ----
AUCT_PCT_MIN = _A.AUCT_PCT_MIN            # 1.0
AUCT_RATIO_MIN = _A.AUCT_RATIO_MIN        # 2.0
AUCT_PCT_HI = _A.AUCT_PCT_HI              # 7.0  淘汰线
AUCT_PCT_MAIN_LO = _A.AUCT_PCT_MAIN_LO    # 4.5  主推区间下沿
AUCT_PCT_MAIN_HI = _A.AUCT_PCT_MAIN_HI    # 6.0  主推区间上沿
VOLRATIO_MIN = _A.VOLRATIO_MIN            # 5.0
HARD_PCT_MIN = _A.HARD_PCT_MIN            # 1.0
HARD_RATIO_MIN = _A.HARD_RATIO_MIN        # 2.0
HARD_VOLRATIO_MIN = _A.HARD_VOLRATIO_MIN  # 5.0
VR_STRONG = _A.VR_STRONG                  # 30.0
VR_MID = _A.VR_MID                        # 10.0
CAUT_LO = _A.CAUT_LO                      # 7.0
INDEX_DROP_HALF = _A.INDEX_DROP_HALF      # -0.3
SEAL_WINDOW = _A.SEAL_WINDOW
SEAL_TOUCH_PCT = _A.SEAL_TOUCH_PCT
SEAL_LOCK_PCT = _A.SEAL_LOCK_PCT
TURN_SWITCH_MIN = _A.TURN_SWITCH_MIN
PRICE_SOFT = _A.PRICE_SOFT                # 只影响 price_over20 标记, 不淘汰

LOG_DIR = _A.LOG_DIR


# =====================================================================
# 日志 (独立文件 auction2_YYYYMMDD.log, 绝不与打板的 auction_*.log 混写)
# =====================================================================
def log_writer(date_str=None):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
    except Exception:
        pass

    def _path_for(ds):
        return os.path.join(LOG_DIR, 'auction2_%s.log'
                            % ((ds or _today()).replace('-', '')))

    state = {'path': _path_for(date_str), 'lines': []}

    def _w(msg):
        line = '[%s] %s' % (_now().strftime('%H:%M:%S'), msg)
        try:
            with open(state['path'], 'a', encoding='utf-8') as f:
                f.write(line + '\n')
            state['lines'].append(line)
        except Exception:
            pass
        try:
            print(line, file=sys.stderr, flush=True)
        except Exception:
            pass

    def _set_date(ds):
        if not ds:
            return
        new_path = _path_for(ds)
        if new_path == state['path']:
            return
        moved = list(state['lines'])
        if moved:
            try:
                old = ''
                if os.path.exists(state['path']):
                    with open(state['path'], 'r', encoding='utf-8') as f:
                        old = f.read()
                tail = '\n'.join(moved) + '\n'
                if old.endswith(tail):
                    rest = old[:-len(tail)]
                    if rest.strip():
                        with open(state['path'], 'w', encoding='utf-8') as f:
                            f.write(rest)
                    else:
                        try:
                            os.remove(state['path'])
                        except OSError:
                            with open(state['path'], 'w', encoding='utf-8') as f:
                                f.write('')
                with open(new_path, 'a', encoding='utf-8') as f:
                    f.write(tail)
            except Exception:
                pass
        state['path'] = new_path
        _w.path = state['path']

    _w.path = state['path']
    _w.set_date = _set_date
    return _w


# =====================================================================
# 判定 —— 与打板 classify()/hard_gate() 逐条对齐, 只换上面那几个阈值
# =====================================================================
def classify2(r):
    """→ ('exec' | 'watch' | 'no', 原因)

    十二条与 auction_scan.classify() 一一对应, 差别只在:
      ③ 市值改成区间 (160~400, 含两端)
      ④ 现价上限 100
      ⑩ 昨成交额下限 1 亿
      ⑬ 新增: 昨竞价额 > 1000 万 (打板没有这条)
    ⑤ 昨阳线 **照搬打板** (用户 m22569 明确不许动)
    """
    miss = []
    # ① 主板 ② 非ST —— 已在粗筛排除
    # ③ 流通市值 160~400 亿 (含两端)
    _mc = r.get('mkt_cap')
    if not _mc or _mc < MKT_CAP_MIN or _mc > MKT_CAP_MAX:
        miss.append('流通市值%s亿不在%g~%g' % (_mc, MKT_CAP_MIN, MKT_CAP_MAX))
    # ④ 现价 < 100 元
    if r['price'] >= PRICE_MAX:
        miss.append('现价%.2f≥%g' % (r['price'], PRICE_MAX))
    # ⑤ 昨日阳线 —— v2.456 起与打板同步废止 (用户 m28590 明确「一起改」)
    #   原注释: 照搬打板 (用户 m22569 明确不许动); 打板已于 v2.456 去掉, 选股同步去掉。
    #   ⚠ prev_bullish / prev_yin 字段仍照旧下发 (前端彩虹染色要用 prev_yin)。
    # ⑥ 20日内现涨停 (不含当日) —— 用户明确不可取消
    if not r['limitup_20']:
        miss.append('20日内无涨停')
    # ⑦ 量比 >= 5
    if r['vol_ratio'] < VOLRATIO_MIN:
        miss.append('量比%.2f<%g' % (r['vol_ratio'], VOLRATIO_MIN))
    # ⑧ 竞价涨幅 >= 1%
    if r['auct_pct'] < AUCT_PCT_MIN:
        miss.append('竞价%.2f%%<%g%%' % (r['auct_pct'], AUCT_PCT_MIN))
    # ⑨ 竞价额占比 >= 2%
    if r['auct_ratio'] < AUCT_RATIO_MIN:
        miss.append('占比%.2f%%<%g%%' % (r['auct_ratio'], AUCT_RATIO_MIN))
    # ⑩ 昨日成交额 >= 1 亿 (打板是 5000 万)
    if r['prev_amt'] < YDAY_AMT_MIN:
        miss.append('昨成交%.2f亿<%g万' % (r['prev_amt'] / 1e8, YDAY_AMT_MIN / 1e4))
    # ⑪ 今开 ≠ 涨停价 (一字板买不进)
    _zt = zt_price(r['code'], r['prev'])
    if _zt and abs(r['price'] - _zt) < 0.005:
        miss.append('一字涨停买不进')
    # ⑬ 昨竞价额 > 1000 万 (本模式新增的入场条件)
    _ay = r.get('auct_amt_yday')
    try:
        _ay = None if _ay is None else float(_ay)
    except Exception:
        _ay = None
    if _ay is None:
        miss.append('昨竞价额取不到')
    elif _ay <= AUCT_AMT_YDAY_MIN:
        miss.append('昨竞价额%.0f万≤%g万' % (_ay / 1e4, AUCT_AMT_YDAY_MIN / 1e4))

    if miss:
        return 'no', ' / '.join(miss)

    if r['auct_pct'] < AUCT_PCT_MIN:
        return 'no', '竞价%.2f%%<%g%%' % (r['auct_pct'], AUCT_PCT_MIN)
    if r['auct_pct'] >= AUCT_PCT_HI:
        return 'no', '竞价%.2f%%≥%g%%淘汰' % (r['auct_pct'], AUCT_PCT_HI)
    if AUCT_PCT_MAIN_LO <= r['auct_pct'] <= AUCT_PCT_MAIN_HI:
        return 'exec', '全条件达标'
    if r['auct_pct'] > AUCT_PCT_MAIN_HI:
        return 'watch', '竞价%.2f%%>%g%%(超区间, 只观察)' % (
            r['auct_pct'], AUCT_PCT_MAIN_HI)
    return 'watch', '竞价%.2f%%未达%g%%(只观察)' % (r['auct_pct'], AUCT_PCT_MAIN_LO)


def hard_gate2(r):
    """六道硬门槛 → (pass: bool, 原因: str)

    打板是五道 (竞价涨幅 / 竞总比 / 量比 / 昨成交额 / 20日内无涨停), 本模式多一道「昨竞价额」。
    被拦下的票**根本不进列表**, 连 sample 都不进 —— 与打板同一语义。
    边界: 打板五道取闭区间 >=, 本模式新增的昨竞价额按用户原话取严格 >。
    """
    miss = []
    if (r.get('auct_pct') or 0) < HARD_PCT_MIN:
        miss.append('竞价%.2f%%<%g%%' % (r.get('auct_pct') or 0, HARD_PCT_MIN))
    if (r.get('auct_ratio') or 0) < HARD_RATIO_MIN:
        miss.append('占比%.2f%%<%g%%' % (r.get('auct_ratio') or 0, HARD_RATIO_MIN))
    if (r.get('vol_ratio') or 0) < HARD_VOLRATIO_MIN:
        miss.append('量比%.2f<%g' % (r.get('vol_ratio') or 0, HARD_VOLRATIO_MIN))
    if (r.get('prev_amt') or 0) < HARD_PREV_AMT_MIN:
        miss.append('昨额%.2f亿<%g亿' % ((r.get('prev_amt') or 0) / 1e8,
                                        HARD_PREV_AMT_MIN / 1e8))
    _ay = r.get('auct_amt_yday')
    try:
        _ay = None if _ay is None else float(_ay)
    except Exception:
        _ay = None
    if _ay is None:
        miss.append('昨竞价额取不到')
    elif _ay <= AUCT_AMT_YDAY_MIN:
        miss.append('昨竞价额%.0f万≤%g万' % (_ay / 1e4, AUCT_AMT_YDAY_MIN / 1e4))
    # v2.457 (2026-12-09 用户 m29024): 第 6 道硬门槛「20 日内无涨停」, 与打板同口径。
    #   用户口径: 「不是单纯淘汰掉它们就行了」—— 这些票**根本不应该出现在列表里**。
    if not r.get('limitup_20'):
        miss.append('20日内无涨停')
    if miss:
        return False, ' / '.join(miss)
    return True, ''


# =====================================================================
# 结论五条规则 —— 与打板 judge_verdicts() 逐字同构, 只换 AY_STRONG
# =====================================================================
def judge_verdicts2(rows, log=None):
    """给每行写 verdict_tx / type_tx / vgrp / vrank (原地改 rows)

    与 auction_scan.judge_verdicts() 的唯一差别: ay_ok 的门槛是 1000 万而不是 3000 万。
    涨停判据一字不改 —— 仍然只用 auct_pct 反推开盘价, 绝不碰会被
    _patch_scan_slot() 覆盖成收盘价的 price (v2.430 栽过一次的坑)。
    """
    log = log or (lambda *a: None)
    sample = list(rows or [])
    grp = {'A': [], 'B': [], 'C': [], '': []}

    for r in sample:
        ay = r.get('auct_amt_yday')
        vr = r.get('vol_ratio')
        try:
            ay = None if ay is None else float(ay)
        except Exception:
            ay = None
        try:
            vr = None if vr is None else float(vr)
        except Exception:
            vr = None
        ay_ok = (ay is not None and ay > AY_STRONG)
        vr30 = (vr is not None and vr > VR_STRONG)
        vr10 = (vr is not None and vr > VR_MID)
        if ay_ok and vr30:
            k = 'A'
        elif ay_ok and vr10:
            k = 'B'
        elif ay_ok != vr30:
            k = 'C'
        else:
            k = ''
        r['_vgrp'] = k
        grp[k].append(r)

    def _ap(x):
        v = x.get('auct_pct')
        try:
            return float(v)
        except Exception:
            return 0.0

    for k in ('A', 'B', 'C'):
        grp[k].sort(key=_ap)

    def _in_caut(r):
        return _ap(r) > CAUT_LO

    stats = {'主推': 0, '推荐': 0, '备选': 0, '备选*': 0, '谨慎': 0, '观察': 0, '参考': 0}

    for r in sample:
        # ① 竞价即涨停 → 参考 (最高优先)
        #   ★ 只能用 auct_pct 反推开盘价, 绝不能拿 price 去比涨停价:
        #     _patch_scan_slot() 会把 price 覆盖成现价(收盘价), 那样判出来的是
        #     「今天收盘涨停」而不是「竞价涨停」(v2.430 第一版就栽在这里)。
        _prev = r.get('prev') or 0.0
        _is_zt = False
        try:
            zt = zt_price(r.get('code') or '', _prev)
        except Exception:
            zt = None
        if zt and _prev:
            try:
                _pv = float(r.get('auct_pct'))
                if _pv > 0:
                    _imp = _prev * (1.0 + _pv / 100.0)
                    _imp = math.floor(_imp * 100.0 + 0.5) / 100.0
                    if abs(_imp - zt) < 0.005:
                        _is_zt = True
            except Exception:
                pass
        if (not _is_zt) and (not _prev):
            try:
                _lp = limit_up_pct(r.get('code') or '')
            except Exception:
                _lp = 10.0
            if (_ap(r) > 0) and (abs(_ap(r) - _lp) <= 0.20):
                _is_zt = True
        if _is_zt:
            r['verdict_tx'] = '参考'
            r['vrank'] = 0
            stats['参考'] += 1
            r['type_tx'] = type_text(r)
            continue

        k = r.get('_vgrp') or ''
        if k == 'A':
            rank = grp['A'].index(r) + 1
        elif k == 'B':
            rank = grp['B'].index(r) + 1
        elif k == 'C':
            rank = grp['C'].index(r) + 1
        else:
            rank = 0

        if _in_caut(r):
            tx = '谨慎'
        elif k == 'A':
            tx = '主推' if rank == 1 else '推荐'
        elif k == 'B':
            tx = '备选' if rank == 1 else '备选*'
        else:
            tx = '观察'

        r['verdict_tx'] = tx
        r['vrank'] = rank
        r['type_tx'] = type_text(r)
        stats[tx] = stats.get(tx, 0) + 1

    log('[结论] 竞价选股 → 主推%d / 推荐%d / 备选%d / 备选*%d / 谨慎%d / 观察%d / 参考%d'
        % (stats['主推'], stats['推荐'], stats['备选'], stats['备选*'],
           stats['谨慎'], stats['观察'], stats['参考']))
    log('[结论] 分组: A(昨竞价额>%g万且量比>%g) %d 只 / B(且量比>%g) %d 只 / '
        'C(仅满足其一) %d 只 / 都不满足 %d 只'
        % (AY_STRONG / 1e4, VR_STRONG, len(grp['A']),
           VR_MID, len(grp['B']), len(grp['C']), len(grp[''])))
    return stats


# =====================================================================
# 主流程 —— 与 auction_scan.scan() 逐段同构
# =====================================================================
def scan2(progress_callback=None, log=None, with_ann=False, limit=0):
    """竞价选股 完整流程

    返回 dict 与 auction_scan.scan() 同构 (server.py 按同一套代码消费)。
    """
    t0 = time.time()
    date_str = _today()
    log = log or log_writer(date_str)
    stages = {}

    def _p(i, n, msg=''):
        if progress_callback:
            try:
                progress_callback(i, n, msg)
            except Exception:
                pass

    live = in_auction_window()
    mode = 'live' if live else 'replay'
    log('=' * 66)
    log('[启动] 竞价选股 · 日期 %s · 数据模式=%s (%s)' % (
        date_str,
        '实盘竞价' if live else '历史回放/非竞价时点',
        _now().strftime('%H:%M:%S')))
    log('[口径] 市值 %g~%g亿 / 现价<%g元 / 昨成交额>=%g亿 / 昨竞价额>%g万 / '
        '20日涨停必留 / 昨阳线已废止(v2.456)'
        % (MKT_CAP_MIN, MKT_CAP_MAX, PRICE_MAX, YDAY_AMT_MIN / 1e8,
           AUCT_AMT_YDAY_MIN / 1e4))

    # ---- 第一步: 全主板快照 ---------------------------------------
    _p(0, 6, '拉取主板快照...')
    d = kline_dir()
    files = []
    try:
        files = [fn for fn in os.listdir(d) if fn.lower().endswith('.csv')]
    except OSError:
        log('[错误] K线目录不可用: %s' % d)

    nums = []
    for fn in files:
        c = fn[:-4].upper()
        if not (c.startswith('SH') or c.startswith('SZ')):
            continue
        n = c[2:]
        if is_main_board(n):
            nums.append(n)
    t_snap = time.time()
    log('[快照] 本地K线目录 %s → 主板候选 %d 只' % (d, len(nums)))
    quotes = fetch_quotes(nums, workers=20)
    stages['snapshot'] = round(time.time() - t_snap, 2)
    log('[快照] 腾讯快照成功 %d / %d 只, 耗时 %.2f 秒' % (
        len(quotes), len(nums), stages['snapshot']))

    snap_date = _data_date_from_ts(
        next(iter(quotes.values())).get('ts')) if quotes else None
    if not snap_date:
        snap_date = _today()
        log('[快照] 快照无时间戳, 退回用系统日期 %s (有跨日风险)' % snap_date)
    else:
        log('[快照] 快照行情日期 = %s (系统日期 %s, %s)' % (
            snap_date, _today(),
            '一致' if snap_date == _today() else '⚠️ 不一致 — 按快照日期决策'))
    if snap_date != date_str:
        date_str = snap_date
        if hasattr(log, 'set_date'):
            log.set_date(date_str)

    idx = fetch_index_auction(date=None if live else date_str)
    log('[快照] 上证 9:25 竞价 = %s' % (
        ('%+.4f%%' % idx) if idx is not None else '未取到'))
    _p(1, 6, '粗筛中...')

    # ---- 第二步: 本地 K 线粗筛 (零网络) ----------------------------
    t_coarse = time.time()
    cands = []
    drop = {'st': 0, 'no_quote': 0, 'open0': 0, 'short_k': 0, 'cap_lo': 0,
            'cap_hi': 0, 'price': 0, 'auct_le0': 0}
    for n in nums:
        q = quotes.get(n)
        if not q:
            drop['no_quote'] += 1
            continue
        if is_st(q.get('name')):
            drop['st'] += 1
            continue
        if (q.get('open') or 0) <= 0 or (q.get('prev') or 0) <= 0:
            drop['open0'] += 1
            continue
        if q['open'] >= PRICE_MAX:
            drop['price'] += 1
            continue
        q_prev = q['prev']
        if (q['open'] - q_prev) / q_prev * 100 < AUCT_PCT_MIN:
            drop['auct_le0'] += 1
            continue
        pref = ('SH' if n.startswith(('6', '9')) else 'SZ') + n
        rows = read_csv_tail(os.path.join(d, pref + '.csv'), 90)
        if len(rows) < 21:
            drop['short_k'] += 1
            continue
        cap_t, cap_f = _cap_of(rows)
        last_close = next((r['close'] for r in reversed(rows) if r['close'] > 0), 0.0)
        if cap_f > 0 and last_close > 0:
            cap_yday = (cap_f * 1e8 / last_close) * q_prev / 1e8
        else:
            cap_yday = cap_f
        # ★ 本模式与打板唯一的粗筛差别: 市值是**区间**而不是单边上限
        if cap_yday <= 0 or cap_yday < MKT_CAP_MIN:
            drop['cap_lo'] += 1
            continue
        if cap_yday > MKT_CAP_MAX:
            drop['cap_hi'] += 1
            continue
        cands.append((n, q, rows, cap_yday))

    stages['coarse'] = round(time.time() - t_coarse, 2)
    log('[粗筛] %d → %d 只  (耗时 %.2f 秒)' % (len(nums), len(cands), stages['coarse']))
    log('[粗筛] 剔除明细: 无快照%d / ST%d / 停牌%d / 竞价<%g%%%d / 价格≥%g元%d / '
        'K线不足%d / 市值<%g亿%d / 市值>%g亿%d'
        % (drop['no_quote'], drop['st'], drop['open0'],
           AUCT_PCT_MIN, drop['auct_le0'], PRICE_MAX, drop['price'],
           drop['short_k'], MKT_CAP_MIN, drop['cap_lo'], MKT_CAP_MAX, drop['cap_hi']))

    # ---- 第二步半: 锁定今日 09:30 竞价量/额 ------------------------
    auct_src = 'snapshot'
    if not live and cands:
        t_lock = time.time()
        _p(2, 6, '锁定 09:30 竞价数据...')

        def _one_auct(item):
            return item[0], fetch_auction_bar(item[0], date_str)

        got = 0
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=16) as ex:
                qmap = {it[0]: it[1] for it in cands}
                for n, ab in ex.map(_one_auct, cands):
                    if ab:
                        got += 1
                        q = qmap.get(n)
                        if q is not None:
                            q['vol_day'] = q.get('vol')
                            q['vol'] = ab['vol']
                            q['amt'] = ab['amt']
        except Exception:
            for it in cands:
                ab = fetch_auction_bar(it[0], date_str)
                if ab:
                    got += 1
                    it[1]['vol_day'] = it[1].get('vol')
                    it[1]['vol'] = ab['vol']
                    it[1]['amt'] = ab['amt']
        stages['lock'] = round(time.time() - t_lock, 2)
        if got:
            auct_src = 'day0930'
            log('[锁定] 从 day/query 取回 %d/%d 只的 09:30 竞价量额, 耗时 %.2f 秒'
                % (got, len(cands), stages['lock']))
        else:
            log('[锁定] ⚠️ 一只都没取到 09:30 竞价数据 (该日可能不在腾讯最近5个交易日内), '
                '量比/占比仍是全天口径, 只作观察')

    # ---- 第二步半二: 昨日竞价额 (本模式新增的入场闸要用) -----------
    #   打板是在 screen() 之后的「竞昨比」段才填 auct_amt_yday(只给进列表的票算);
    #   本模式要拿它当**入场条件**, 必须在 hard_gate 之前拿到, 所以对全部候选提前取。
    t_ay = time.time()
    n_ay = 0
    if cands:
        _p(2, 6, '取昨日竞价额...')

        def _one_ay(item):
            _n, _q, _kl, _cap = item
            _hist = [r for r in _kl if r['date'] < date_str]
            if not _hist:
                return _n, None
            return _n, fetch_auction_bar(_n, _hist[-1]['date'])

        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=16) as ex:
                _aypairs = list(ex.map(_one_ay, cands))
        except Exception:
            _aypairs = [(it[0], fetch_auction_bar(it[0],
                            ([r for r in it[2] if r['date'] < date_str] or [{}])[-1].get('date')))
                        for it in cands]
        for _n, _ab in _aypairs:
            _q = None
            for _it in cands:
                if _it[0] == _n:
                    _q = _it[1]
                    break
            if _q is None:
                continue
            _a = (_ab or {}).get('amt') or None
            _q['amt_yday'] = _a
            if _a:
                n_ay += 1
    stages['auct_yday'] = round(time.time() - t_ay, 2)
    log('[昨竞价额] 取回 %d/%d 只的昨日 09:30 定格竞价额 (耗时 %.2f 秒; '
        '腾讯 day/query 只保留最近5个交易日)'
        % (n_ay, len(cands), stages['auct_yday']))

    _p(3, 6, '算昨日成交额...')

    # ---- 第三步: 昨日成交额 + 前5日均量 (与打板同口径) -------------
    BOUNDARY_PCT = 5.0
    RATIO_EDGE_PCT = 5.0
    t_amt = time.time()
    amt_map = {}
    n_local = 0
    near_edge = []
    for n, q, kl_rows, cap_yday in cands:
        hist = [r for r in kl_rows if r['date'] < date_str]
        if len(hist) < 2:
            amt_map[n] = (None, None)
            continue
        y = hist[-1]
        amt = y['vol'] * 100.0 * ((y['high'] + y['low'] + y['close']) / 3.0)
        p5 = _prev5_vol(hist) or None
        amt_map[n] = (amt or None, p5)
        if not amt:
            continue
        n_local += 1
        edge = abs(amt - HARD_PREV_AMT_MIN) <= HARD_PREV_AMT_MIN * BOUNDARY_PCT / 100.0
        if not edge:
            a_amt = q.get('amt') or 0.0
            if a_amt > 0:
                est_ratio = a_amt / amt * 100.0
                if abs(est_ratio - HARD_RATIO_MIN) <= HARD_RATIO_MIN * RATIO_EDGE_PCT / 100.0:
                    edge = True
        if edge:
            near_edge.append(n)
    n_fixed = 0
    if near_edge:
        def _refetch(code):
            kl = fetch_day_kline(code, count=8)
            if not kl:
                return code, None
            hh = [k for k in kl if k['date'] < date_str]
            if not hh:
                return code, None
            return code, (hh[-1].get('amt') or None)

        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=8) as ex:
                for code, real_amt in ex.map(_refetch, near_edge):
                    if real_amt:
                        old = amt_map[code][0]
                        amt_map[code] = (real_amt, amt_map[code][1])
                        n_fixed += 1
                        if (old >= HARD_PREV_AMT_MIN) != (real_amt >= HARD_PREV_AMT_MIN):
                            log('[成交额] 边界复核纠正 %s: 估算 %.0f万 → 实际 %.0f万 (门槛 %g万)'
                                % (code, old / 1e4, real_amt / 1e4,
                                   HARD_PREV_AMT_MIN / 1e4))
        except Exception as _e:
            log('[成交额] 边界复核失败(忽略, 仍用估算): %s' % _e)
    stages['amount'] = round(time.time() - t_amt, 2)
    log('[成交额] 本地算出 %d/%d 只昨日成交额 (零网络); 边界复核 %d 只→联网校 %d 只; '
        '总耗时 %.2f 秒' % (n_local, len(cands), len(near_edge), n_fixed, stages['amount']))
    _p(4, 6, '逐只判定...')

    # ---- 第四步: 逐只判定 -----------------------------------------
    t_eval = time.time()
    rows = []
    hdrop = {'pct': 0, 'ratio': 0, 'vr': 0, 'amt': 0, 'ay': 0, 'ay_miss': 0, 'zt20': 0}
    n_hard = 0
    for n, q, kl_rows, cap_yday in cands:
        amt, p5 = amt_map.get(n, (None, None))
        r = evaluate_one(n, q.get('name'), kl_rows, q, prev_amt=amt, prev5_vol=p5,
                         data_date=date_str)
        if not r:
            continue
        # ★ 昨竞价额必须在 hard_gate 之前挂到行上 (打板是 screen 之后才填的)
        _ay = q.get('amt_yday')
        _amt_now = r.get('auct_amt') or 0.0
        if _ay and _amt_now > 0:
            r['auct_amt_yday'] = round(float(_ay), 0)
            r['auct_ratio_yy'] = round(_amt_now / float(_ay), 2)
        else:
            r['auct_amt_yday'] = None
            r['auct_ratio_yy'] = None
        passed, why_hard = hard_gate2(r)
        if not passed:
            n_hard += 1
            if (r.get('auct_pct') or 0) < HARD_PCT_MIN:
                hdrop['pct'] += 1
            if (r.get('auct_ratio') or 0) < HARD_RATIO_MIN:
                hdrop['ratio'] += 1
            if (r.get('vol_ratio') or 0) < HARD_VOLRATIO_MIN:
                hdrop['vr'] += 1
            if (r.get('prev_amt') or 0) < HARD_PREV_AMT_MIN:
                hdrop['amt'] += 1
            _v = r.get('auct_amt_yday')
            if _v is None:
                hdrop['ay_miss'] += 1
            elif float(_v) <= AUCT_AMT_YDAY_MIN:
                hdrop['ay'] += 1
            if not r.get('limitup_20'):
                hdrop['zt20'] += 1
            continue
        v, why = classify2(r)
        r['verdict'] = v
        r['reason'] = why
        rows.append(r)
    stages['evaluate'] = round(time.time() - t_eval, 2)
    if n_hard:
        log('[硬门槛] 淘汰 %d 只不进入列表 (竞价<%.1f%% %d / 占比<%.1f%% %d / '
            '量比<%.1f %d / 昨额<%g亿 %d / 昨竞价额≤%g万 %d / 昨竞价额取不到 %d / '
            '20日无涨停 %d; 可重复计数)'
            % (n_hard, HARD_PCT_MIN, hdrop['pct'], HARD_RATIO_MIN, hdrop['ratio'],
               HARD_VOLRATIO_MIN, hdrop['vr'], HARD_PREV_AMT_MIN / 1e8, hdrop['amt'],
               AUCT_AMT_YDAY_MIN / 1e4, hdrop['ay'], hdrop['ay_miss'], hdrop['zt20']))
        if hdrop['ay_miss'] and hdrop['ay_miss'] == n_hard:
            log('[硬门槛] ⚠️ 全部候选都取不到「昨竞价额」—— 腾讯 day/query 只回最近5个'
                '交易日, 该日可能已超出窗口。列表为空是数据原因, 不是没有符合条件的票。')
    log('[判定] 有效样本 %d 只 (exec %d / watch %d / no %d)'
        % (len(rows),
           sum(1 for r in rows if r['verdict'] == 'exec'),
           sum(1 for r in rows if r['verdict'] == 'watch'),
           sum(1 for r in rows if r['verdict'] == 'no')))

    # ---- 第五步: 出结论 -------------------------------------------
    res = screen(rows, index_pct=idx, log=log)

    # 封板率 (与打板同口径)
    t_seal = time.time()
    n_seal = 0
    for r in (res.get('sample') or []):
        try:
            _code = r['code']
            _pref = ('SH' if _code.startswith(('6', '9')) else 'SZ') + _code
            _big = read_csv_tail(os.path.join(d, _pref + '.csv'), SEAL_WINDOW + 20)
            rate, touched, locked = seal_rate(_big, SEAL_WINDOW)
            r['seal_rate'] = round(rate, 2) if rate is not None else None
            r['seal_touched'] = touched
            r['seal_locked'] = locked
            if rate is not None:
                n_seal += 1
        except Exception:
            r['seal_rate'] = None
            r['seal_touched'] = 0
            r['seal_locked'] = 0
    stages['seal'] = round(time.time() - t_seal, 2)
    log('[封板率] 给 %d/%d 只算了封板率, 耗时 %.2f 秒'
        % (n_seal, len(res.get('sample') or []), stages['seal']))

    # ---- 结论五条规则 ---------------------------------------------
    _vstat = {}
    try:
        _vstat = judge_verdicts2(res.get('sample') or [], log=log)
    except Exception as _ve:
        log('[结论] 判定失败 (退回旧口径): %s' % _ve)
    if _vstat:
        res['n_main'] = _vstat.get('主推', 0)
        res['n_rec'] = _vstat.get('推荐', 0)
        res['n_alt'] = _vstat.get('备选', 0)
        res['n_alt2'] = _vstat.get('备选*', 0)
        res['n_caut'] = _vstat.get('谨慎', 0)
        res['n_obs'] = _vstat.get('观察', 0)
        res['n_ref_in_list'] = _vstat.get('参考', 0)
        res['buy'] = (_vstat.get('主推', 0) + _vstat.get('推荐', 0)) > 0
        _half_txt = ''
        if res.get('half'):
            _half_txt = ' · 上证竞价 %+.3f%% < %g%% → 降半仓' % (
                (idx or 0.0), INDEX_DROP_HALF)
        res['note'] = ('主推%d · 推荐%d · 备选%d · 备选*%d · 谨慎%d · 观察%d%s'
                       % (_vstat.get('主推', 0), _vstat.get('推荐', 0),
                          _vstat.get('备选', 0), _vstat.get('备选*', 0),
                          _vstat.get('谨慎', 0), _vstat.get('观察', 0), _half_txt))

    if mode == 'replay' and auct_src == 'day0930':
        mode = 'locked'

    # 一字板参考旁路 —— 与打板同源, 独立通道不进 results
    _t_ref = time.time()
    try:
        _refs = scan_refs(quotes=quotes, date_str=date_str, log=log)
    except Exception as _re:
        _refs = []
        log('[参考] 一字板参考通道失败 (不影响主结果): %s' % _re)
    _ref_el = round(time.time() - _t_ref, 1)

    res.update({
        'ok': True, 'mode': mode, 'date': date_str, 'auct_src': auct_src,
        'elapsed': round(time.time() - t0, 1),
        'stages': stages, 'log_path': getattr(log, 'path', ''),
        'n_snapshot': len(quotes), 'n_main_board': len(nums),
        'n_sample': len(rows),
        'warn': ('' if mode != 'replay' else '数据非竞价口径'),
        'auction_window': live,
        'refs': _refs, 'n_refs': len(_refs), 'ref_elapsed': _ref_el,
    })
    log('[结果] 候选池 %d 只 · 主推 %s · 备选 %s' % (
        len(rows),
        ('%s %s %.2f%%' % (res['main']['code'], res['main']['name'],
                           res['main']['auct_pct'])) if res['main'] else '空仓',
        ('%s %s %.2f%%' % (res['alt']['code'], res['alt']['name'],
                           res['alt']['auct_pct'])) if res['alt'] else '空仓'))
    log('[结果] %s' % res.get('note'))
    log('[完成] 总耗时 %.1f 秒' % res['elapsed'])
    return res


# =====================================================================
# 转终端表格行 —— 直接复用打板的 to_scan_rows(), 只改「模式身份」三个字段
# =====================================================================
def to_scan_rows2(res):
    """→ 与打板 to_scan_rows() 逐字段同构的列表

    复用打板自己的转换函数(不复制那份 100 行的字段表, 免得两处漂移),
    转换完只把三处「模式身份」改成本模式的:
      mode / mode_detail / rule_v
    """
    rows = _A.to_scan_rows(res)
    for r in rows:
        r['mode'] = MODE_KEY
        r['mode_detail'] = MODE_NAME
        r['rule_v'] = RULE_VER
    return rows


# =====================================================================
# 旧缓存重判 —— 与打板 backfill + judge_verdicts 同流程, 换本模式阈值
# =====================================================================
def backfill_prev_fields2(rows, data_date=None):
    return _A.backfill_prev_fields(rows, data_date)


# ★ v2.457 (2026-12-09): 无后缀别名 —— server.py 的 _rejudge_old_auction_rows() 是按
#   mode 取模块后直接调 `_A.backfill_prev_fields(...)` / `_A.judge_verdicts(...)` 的
#   (server.py:3225 / :3229)。v2.449 只定义了带 2 后缀的版本, 没给无后缀别名,
#   于是 AttributeError 被那里的 except 吞掉 ⇒ 竞价选股的旧缓存**从来没被重判过**。
#   本次规则升到 v457 后必须补上, 否则「反包」在竞价选股的旧缓存里出不来。
#   ⚠️ 只在本文件加别名, 绝不碰 auction_scan.py (用户 m22333 硬约束)。
backfill_prev_fields = backfill_prev_fields2
judge_verdicts = judge_verdicts2


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='竞价选股 自测')
    ap.add_argument('--top', type=int, default=12, help='打印前 N 只')
    a = ap.parse_args()

    print('=' * 74)
    print('竞价选股 自测   %s' % _now().strftime('%Y-%m-%d %H:%M:%S'))
    print('口径: 市值 %g~%g亿 / 现价<%g / 昨成交额>=%g亿 / 昨竞价额>%g万'
          % (MKT_CAP_MIN, MKT_CAP_MAX, PRICE_MAX, YDAY_AMT_MIN / 1e8,
             AUCT_AMT_YDAY_MIN / 1e4))
    print('=' * 74)

    r = scan2()
    print()
    print('数据模式:', r['mode'], '| 耗时:', r['elapsed'], '秒')
    print('上证竞价:', r['index_pct'], '| 降半仓:', r['half'])
    print('候选池:', r['n_sample'], '(exec', r['n_exec'], '/ watch', r['n_watch'],
          '/ no', r['n_no'], ')')
    print('结论:', r['note'])
    print('\n--- 前 %d 只 ---' % a.top)
    for x in (r.get('sample') or [])[:a.top]:
        print('  %-6s %-6s %-4s 竞价%+7.2f%% 量比%7.2f 占比%6.2f%% 市值%6.1f亿 '
              '昨竞额%8s万  %s'
              % (x['code'], (x['name'] or '')[:6], x['verdict'],
                 x['auct_pct'], x['vol_ratio'], x['auct_ratio'],
                 x['mkt_cap'],
                 ('%.0f' % (x['auct_amt_yday'] / 1e4)) if x.get('auct_amt_yday') else '--',
                 (x.get('reason') or '')[:34]))
    print('\n日志:', r['log_path'])
