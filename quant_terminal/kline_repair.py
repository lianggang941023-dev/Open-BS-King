# -*- coding: utf-8 -*-
"""v2.453 (2026-12-06 用户 m24930) 「数据修复」—— 三块查漏补缺。

为什么要有这个模块
------------------
「快照更新」(`server.py:_run_kline_update_snapshot`) 的设计目标是**补今天这一根**:
它先 `fuyao.snapshot_all()` 一次批量拉完全市场(最多 12 页), 然后逐只比对本地末行。
一旦本地末行落后 >= 2 个交易日, `server.py:9626` 的缺口检测会把**全市场 5593 只**
全部判成「缺口」, 逐只丢给 `_tencent_rewrite_tail()` —— 那是**单线程串行 + 每只
`time.sleep(1.3)`** 的腾讯 fqkline 重写, 5593 x 1.3s ≈ 2 小时, 而且腾讯那个接口
本来就在风控(`server.py:9168` 注释: ifzq 主域被 501 风控时自动切 web 子域/proxy)。
所以「落后一两周」正好撞在它最弱的地方: 又慢又一直失败。

本模块换一条路: 同花顺 `historical` 接口, 并发拉, 实测 8 并发 11.7 次/秒,
5593 只约 8~16 分钟, 完全不碰腾讯。

🔴 三条与《BSKing_K线补齐与前复权修正_实现说明》不同的口径(实测得出, 不是猜的)
------------------------------------------------------------------------------
① **成交量必须取 `adjust=none`**, 不能取 `forward`。
   实测 8 只(本地 volume 单位=手, 同花顺=股, 正确比值应为 100):
     SH603596  none/本地=100.00 (266/266 天吻合)  fwd/本地=170.52 (只 19/266 吻合)
     SH688809  none/本地=100.00 (225/225 天吻合)  fwd/本地=134.49 (只 31/225 吻合)
     其余 6 只 两者都是 100.00
   即**同花顺的 forward 会把成交量也一起调整**, 除权日前的量被放大 1.4~1.7 倍。
   文档第七章取 forward 的 volume/100, 对除权股会写错量。
   ⇒ 本模块: OHLC 取 forward, volume 取 none ÷ 100。

② **市值三列必须保留**, 不能按文档「只写最新行」清掉。
   本机实测个股 CSV **最近 19 行都有值**(最早 2026-11-10), 照文档写会丢 18 行历史市值。
   ⇒ 历史行的第 7/8/9 列一个字节不动; 新行的后三列沿用本地最后一个有值的行
     (与 `server.py:9567`「自由流通股本不随价格变, 直接沿用末行原值」同一先例)。
   ⚠ 副作用: 修复刚完成时, 新增那几行的市值是**沿用值**, 真实值要等下一次
     「快照更新」补上 —— 这是有意为之(留空会让 auction_scan 的 160 亿门槛读到更旧的行)。

③ **不用重启服务**, 落盘后调 `server.py:_clear_data_caches()` 即可
   (文档第九章第 15 条说必须重启, 本机有现成的清缓存函数)。

算法(与文档第三章一致, 只补尾部)
--------------------------------
  factor = fwd收盘(重叠日) / 本地收盘(重叠日)
  |factor - 1| <= 0.001  -> 直接追加新行
  |factor - 1| >  0.001  -> 本地**全部历史行** open/close/high/low 各乘 factor, 再追加
接缝连续: 乘完之后本地最后一行正好等于同花顺同一天的收盘价, 追加不会跳空。
历史行里原有的「本地 vs 同花顺」算法差(实测最多 1.4%)被原样保留, 不变坏。

请求数优化
----------
只在 factor 明显 != 1 时才发第 2 个 `adjust=none` 请求取量 —— 实测无除权的票
forward 与 none 的 volume 逐日完全相同(6/8 只全部 266 天一致)。所以绝大多数票
只发 1 个请求。
"""
import io
import os
import time
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

WORKERS = 5              # 文档第九章第 14 条: 并发 5 稳定, >8 易 429
RETRY = 3
RETRY_SLEEP = 1.2
OVERLAP_DAYS = 15        # 文档第三章: start 比本地末行再往前推 15 天, 应对停牌
FACTOR_TOL = 0.001       # 文档第三章: 0.1% 阈值
MAX_YEARS = 5            # 同花顺单次窗口上限
CAL_TRUST_DAYS = 5       # 本地交易日历落后超过这么多天就不信它, 改为全量请求

REPAIR_STATE = {
    'running': False, 'done': False, 'ok': False,
    'phase': '', 'started': 0.0, 'elapsed': 0.0,
    'msg': '', 'result': None, 'log': [],
}
_LOCK = threading.Lock()


def _set(**kw):
    with _LOCK:
        REPAIR_STATE.update(kw)


def _logline(s):
    with _LOCK:
        REPAIR_STATE['log'].append(s)
        if len(REPAIR_STATE['log']) > 200:
            del REPAIR_STATE['log'][:100]


def state():
    with _LOCK:
        d = dict(REPAIR_STATE)
    d['log'] = list(d.get('log') or [])
    return d


# ------------------------------------------------------------------ 本地文件
def _daily_dir(base):
    return os.path.join(base, 'kline_data', 'daily')


def _read_lines(path):
    try:
        with io.open(path, encoding='utf-8', errors='replace') as fh:
            return fh.read().splitlines()
    except Exception:
        return []


def _last_date(lines):
    """本地最后一根的日期; 空文件返回 ''"""
    for l in reversed(lines[1:] if lines else []):
        d = l.split(',')[0].strip()
        if len(d) == 10 and d[4] == '-':
            return d
    return ''


def _cal_last(base):
    """本地交易日历最后一天 = 上证日K末行 (kline_data/index_daily/SH000001.csv)"""
    p = os.path.join(base, 'kline_data', 'index_daily', 'SH000001.csv')
    return _last_date(_read_lines(p))


def _ms(dt):
    return int(time.mktime(dt.timetuple()) * 1000)


# ------------------------------------------------------------------ 同花顺取数
def _hist(fq, code, adjust, start_ms, end_ms):
    """调同花顺个股历史日K -> {date: {o,c,h,l,v}}; 失败抛异常"""
    d = fq._req('/api/a-share/prices/historical',
                {'thscode': fq.to_thscode(code), 'interval': '1d',
                 'start': start_ms, 'end': end_ms, 'adjust': adjust},
                timeout=25, api_name='repair')
    out = {}
    for it in (d.get('item') or []):
        try:
            ms = it.get('date_ms')
            if not ms:
                continue
            day = datetime.datetime.fromtimestamp(ms / 1000.0).strftime('%Y-%m-%d')
            out[day] = {'o': float(it['open_price']), 'c': float(it['close_price']),
                        'h': float(it['high_price']), 'l': float(it['low_price']),
                        'v': float(it['volume'])}
        except Exception:
            continue
    return out


def _hist_retry(fq, code, adjust, start_ms, end_ms):
    """带退避重试; 限流(FuyaoRateLimited)睡久一点"""
    last = None
    for k in range(RETRY):
        try:
            return _hist(fq, code, adjust, start_ms, end_ms)
        except Exception as e:
            last = e
            name = type(e).__name__
            if name == 'FuyaoRateLimited':
                time.sleep(RETRY_SLEEP * (k + 2))
            else:
                time.sleep(RETRY_SLEEP * (k + 1))
    raise last


# ------------------------------------------------------------------ 单只修复
def _repair_one(fq, daily_dir, fn, ref_date):
    """修复一只。返回 (status, info)
    status: 'skip' / 'ok' / 'fixed' / 'nolast' / 'fail' / 'gone'
    """
    code = fn[:-4]
    path = os.path.join(daily_dir, fn)
    lines = _read_lines(path)
    header = lines[0] if lines else 'date,open,close,high,low,volume,总市值,流通市值,自由流通股本'
    ncol = len(header.split(','))
    last = _last_date(lines) if len(lines) > 1 else ''
    # 🔴 v2.453b B1: 只有表头 / 完全没有数据行 —— 原来直接 return 'nolast' 跳过,
    #   结果新股文件(BZ920319 / SH688845, 上市才 2~3 天)被"修"完还是空壳, 而同花顺
    #   明明有这几天数据(实测 BZ920319 fwd 12-03/12-04、SH688845 fwd 12-02/03/04 全有)。
    #   ⇒ 改成「拉满 MAX_YEARS 历史整段补齐」, last 留空 -> factor 无重叠日 = 1.0 不缩放。
    empty_local = not last

    # 本地日历可信且末行已到最新 -> 一个请求都不发 (空文件没有 last, 不走这条)
    if last and ref_date and last >= ref_date:
        return 'skip', {'code': code}

    start_dt = None
    if last:
        try:
            y, m, d = (int(x) for x in last.split('-'))
            start_dt = datetime.datetime(y, m, d) - datetime.timedelta(days=OVERLAP_DAYS)
        except Exception:
            start_dt = None
    floor = datetime.datetime.now() - datetime.timedelta(days=365 * MAX_YEARS)
    clipped = False
    if start_dt is None:
        start_dt = floor          # 空文件: 从 5 年前拉起
        clipped = True
    elif start_dt < floor:
        start_dt = floor
        clipped = True
    start_ms, end_ms = _ms(start_dt), _ms(datetime.datetime.now())

    try:
        fwd = _hist_retry(fq, code, 'forward', start_ms, end_ms)
    except Exception as e:
        return 'fail', {'code': code, 'why': '%s: %s' % (type(e).__name__, str(e)[:90])}

    if not fwd:
        # code=1002 退市/长期停牌 -> 不算失败
        return 'gone', {'code': code, 'why': '同花顺无数据(退市/长期停牌)'}

    # 重叠日算 factor
    factor, overlap = 1.0, ''
    for day in sorted(fwd, reverse=True):
        if day <= last:
            for l in reversed(lines[1:]):
                q = l.split(',')
                if q[0].strip() == day:
                    try:
                        lc = float(q[2])
                    except Exception:
                        lc = 0.0
                    if lc > 0:
                        factor = fwd[day]['c'] / lc
                        overlap = day
                    break
            break

    scaled = abs(factor - 1.0) > FACTOR_TOL

    # 新行 = 日期 > 本地末行
    new_days = sorted(x for x in fwd if x > last)
    if not new_days and not scaled:
        return 'skip', {'code': code}

    # 量: 🔴 一律取 adjust=none, 不做任何推断。
    #   forward 会把**除权日之前**所有 bar 的成交量一起调整(实测 SH603596 fwd/本地=170.52
    #   只 19/266 天吻合, none/本地=100.00 266/266 吻合; SH688809 fwd=134.49 / none=100.00)。
    #   送股/转增类除权才调量, 纯派息不调(实测 SH600380 两者都 100.00)。
    #   曾经想用「重叠日量比 != 100 就取 none」来省一次请求 —— 错: 重叠日(本地末行)在除权日
    #   之前时它的量本来就被调整过, 量比正常; 而真正危险的是除权日落在补缺窗口内的情况,
    #   那种情况重叠日量比确实会偏离, 但这依赖"除权类型"的推断, 推断错了就写错量。
    #   ⇒ 补缺时多发一个请求换确定性, 值得(只有真正落后的票才会走到这里)。
    vol_map = None
    need_none = bool(new_days)
    if need_none:
        try:
            vol_map = _hist_retry(fq, code, 'none', start_ms, end_ms)
        except Exception as e:
            # 拿不到 none 就**不写这一只**, 绝不用 forward 的量冒充
            return 'fail', {'code': code, 'why': '取 none 量失败: %s' % str(e)[:80]}

    # 市值三列: 本地 = 股本 x 收盘价, 股本不随日期变
    # (实测 9 只: 8 只股本波动 <=0.008%, 推算误差 <=0.0058%; SH600380/SZ002532 那种
    #  股本真变了的票除外 —— 那是除权/配股, 靠下一次「快照更新」按真值重写)
    # 所以新行用「末行股本 x 新收盘价」推算, 比沿用末行旧市值准得多。
    # ⚠ 自由流通股本(第9列, 万股) 不随价格变, 直接沿用末行原值
    #   (与 server.py:9567 注释「自由流通股本不随价格变, 直接沿用末行原值」同一先例)
    # 🔴 v2.453b B3: 原来只在「末行三列有值」时才推股本, 否则 sh_t=0 -> 新行市值全写空。
    #   实测: 市值列只有最近 8 个交易日有值(最早 2026-11-10), 落后 8 天时末行市值恰好是空的,
    #   结果 358 只票市值列被写空(最大差 32646 亿)。auction_scan.py:618 与 mcap.py:212 都是
    #   「从尾部找最近一次有值」的读法, 写空会让它们读到更早的旧值或 None。
    #   ⇒ 改成往前找「总市值与流通市值都有值且 close>0」的第一行, 拿它推股本。
    # 🔴 v2.453c: 总市值列与流通市值列的"有值行"位置**不一样**, 必须分别找。
    #   实测 SH601398: 总市值/流通市值只有最近 6 行有值(2026-11-27 起),
    #   自由流通股本有 19 行(11-10 起)。落后 8 天时那 6 行全被砍掉 =>
    #   「三列都有值的行」根本不存在 => sh_t=0 => 新行市值全写空(实测 319 只 / 2708 格)。
    #   ⇒ 总股本取「最近一行 总市值有值 且 close>0」, 流通股本取「最近一行 流通市值有值 且 close>0」,
    #     两者允许来自不同行。推不出来就留空(绝不用旧市值冒充), 但要如实计数。
    sh_t = sh_f = 0.0
    tail_free = ''
    for l in reversed(lines[1:]):
        q = l.split(',')
        if len(q) > 8 and q[8].strip() and not tail_free:
            tail_free = q[8]            # 自由流通股本不随价格变, 取最近一次有值的
        try:
            lc = float(q[2])
        except Exception:
            continue
        if lc <= 0:
            continue
        if sh_t <= 0 and len(q) > 6 and q[6].strip():
            try:
                sh_t = float(q[6]) / lc
            except Exception:
                sh_t = 0.0
        if sh_f <= 0 and len(q) > 7 and q[7].strip():
            try:
                sh_f = float(q[7]) / lc
            except Exception:
                sh_f = 0.0
        if sh_t > 0 and sh_f > 0:
            break

    out = [header]
    for l in lines[1:]:
        if not l.strip():
            continue
        q = l.split(',')
        if scaled and len(q) >= 5:
            try:
                q[1] = '%.3f' % (float(q[1]) * factor)
                q[2] = '%.3f' % (float(q[2]) * factor)
                q[3] = '%.3f' % (float(q[3]) * factor)
                q[4] = '%.3f' % (float(q[4]) * factor)
            except Exception:
                pass
        out.append(','.join(q))

    for day in new_days:
        b = fwd[day]
        nb = vol_map.get(day)
        if nb is None:
            # none 缺这一天 -> 宁可整只不写, 也不混用 forward 的量
            return 'fail', {'code': code, 'why': 'none 量缺 %s' % day}
        v = nb['v']
        # 🔴 v2.453b B2: volume 用 floor 不是 round。
        #   实测 8 个 ±1 手差异格: floor 匹配 3/8、round 匹配 0/8
        #   (SH600011 11-30 同花顺 145261651 股 = 1452616.51 手, 备份 1452616 = floor;
        #    SH600028 11-30 3429070.51 手, 备份 3429070 = floor)。
        #   剩下 5 个不匹配的(4815925.45 -> 备份 4815926)是「快照更新」那套进位口径, 属两源固有差。
        row = ['%s' % day, '%.3f' % b['o'], '%.3f' % b['c'],
               '%.3f' % b['h'], '%.3f' % b['l'],
                 # 🔴 v2.453d: 实测本地 volume 的取整口径是混的 —— SH600011 全 floor、
                 #   SH600028 多数 floor 但 4 天 round、SH600157/SH600410 还有比 round 大 1 手的。
                 #   floor 版实测不匹配 17295 格(5190 只) vs round 版只 39 格(44 只)
                 #   ⇒ round 明显更接近本地口径。v2.453b 改成 floor 是错的, 这里改回。
                 '%.0f' % (v / 100.0)]
        if ncol > 6:
            # 市值 = 末行股本 x 新收盘价; 股本推不出来就留空, 绝不用旧市值冒充
            if sh_t > 0:
                row.append('%.2f' % (sh_t * b['c']))
            else:
                row.append('')
            if ncol > 7:
                if sh_f > 0:
                    row.append('%.2f' % (sh_f * b['c']))
                else:
                    row.append('')
            if ncol > 8:
                row.append(tail_free)
        out.append(','.join(row))

    tmp = path + '.tmp'
    try:
        with io.open(tmp, 'w', encoding='utf-8', newline='') as fh:
            fh.write('\n'.join(out) + '\n')
        os.replace(tmp, path)
    except Exception as e:
        return 'fail', {'code': code, 'why': '写盘失败 %s' % str(e)[:60]}

    return ('fixed' if scaled else 'ok'), {
        'code': code, 'added': len(new_days), 'factor': round(factor, 6),
        'overlap': overlap, 'clipped': clipped,
        'vol_from_none': vol_map is not None,
        'need_none': need_none,
        # 市值三列推算情况(诚实上报, 推不出来就是 None)
        'cap_shares': round(sh_t, 6) if sh_t > 0 else None,
        'free_shares': round(sh_f, 6) if sh_f > 0 else None,
        'cap_blank': (ncol > 6 and sh_t <= 0),
    }


# ------------------------------------------------------------------ 主流程
def run_repair(base, clear_caches=None):
    """跑一遍三块修复。clear_caches: 无参函数, 落盘后调一次(传 server._clear_data_caches)"""
    t0 = time.time()
    res = {'daily': {}, 'sector': {}, 'maps': {}, 'fails': []}
    try:
        from quant_terminal import fuyao as fq
        if not fq.configured():
            _set(ok=False, phase='失败', done=True, running=False,
                 msg='未配置同花顺 API Key（数据源设置 → 同花顺 fuyao）')
            return state()

        # ---------- ① 个股日K ----------
        dd = _daily_dir(base)
        files = sorted(f for f in os.listdir(dd) if f.endswith('.csv')) if os.path.isdir(dd) else []
        cal = _cal_last(base)
        ref = ''
        if cal:
            try:
                cy, cm, cd = (int(x) for x in cal.split('-'))
                gap = (datetime.datetime.now().date() - datetime.date(cy, cm, cd)).days
                if 0 <= gap <= CAL_TRUST_DAYS:
                    ref = cal
            except Exception:
                ref = ''
        _logline('本地日历末行=%s 可信=%s -> 参考日=%s' % (cal or '(无)', bool(ref), ref or '(全量请求)'))

        _set(phase='① 个股日K（%d 个文件）' % len(files), result=None)
        cnt = {'skip': 0, 'ok': 0, 'fixed': 0, 'nolast': 0, 'fail': 0, 'gone': 0}
        added_bars = 0
        done = 0
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(_repair_one, fq, dd, fn, ref): fn for fn in files}
            for fu in as_completed(futs):
                done += 1
                try:
                    st, info = fu.result()
                except Exception as e:
                    st, info = 'fail', {'code': futs[fu][:-4],
                                        'why': '%s: %s' % (type(e).__name__, str(e)[:90])}
                cnt[st] = cnt.get(st, 0) + 1
                if st in ('ok', 'fixed'):
                    added_bars += info.get('added', 0)
                if st == 'fail':
                    res['fails'].append('%s: %s' % (info.get('code'), info.get('why')))
                if done % 200 == 0:
                    _set(phase='① 个股日K %d/%d（已补 %d 根 / 除权修正 %d 只）'
                         % (done, len(files), added_bars, cnt['fixed']))
        res['daily'] = {'files': len(files), 'counts': cnt, 'added_bars': added_bars,
                        'ref_date': ref, 'cal_last': cal}
        _logline('个股完成: %s  新增 %d 根' % (cnt, added_bars))

        # ---------- ② 板块指数 ----------
        _set(phase='② 板块指数（行业 + 概念）')
        try:
            from quant_terminal import sector_kline as SK
            r = SK.sync_daily(workers=WORKERS, days=400,
                              tags=('industry', 'cn_concept'), verbose=False)
            still = SK.gap_report(tags=('industry', 'cn_concept'), lag=5)
            res['sector'] = {'ok': r.get('ok'), 'fail': r.get('fail'),
                             'added': r.get('added'), 'changed': r.get('changed'),
                             'codes': r.get('codes'), 'elapsed': r.get('elapsed'),
                             'still_lag': len(still)}
            _logline('板块完成: 新增 %s 根 / 修正 %s 根 / 仍落后 %d 个'
                     % (r.get('added'), r.get('changed'), len(still)))
        except Exception as e:
            res['sector'] = {'error': '%s: %s' % (type(e).__name__, str(e)[:120])}
            _logline('板块失败: %s' % res['sector']['error'])

        # ---------- ③ 映射表 ----------
        _set(phase='③ 行业/概念映射表')
        try:
            from quant_terminal import fuyao_index as FI
            r = FI.sync_maps(force=True, verbose=False)
            if r.get('ok'):
                res['maps'] = {'ok': True, 'elapsed': r.get('elapsed'),
                               'changed': r.get('total_changed'),
                               'added': r.get('total_added')}
            else:
                res['maps'] = {'ok': False, 'error': r.get('error') or 'sync_maps not ok'}
            _logline('映射表: %s' % res['maps'])
        except Exception as e:
            res['maps'] = {'ok': False, 'error': '%s: %s' % (type(e).__name__, str(e)[:120])}
            _logline('映射表失败: %s' % res['maps']['error'])

        # ---------- ④ 清缓存 ----------
        _set(phase='④ 清理内存缓存')
        cleared = []
        if callable(clear_caches):
            try:
                cleared = clear_caches() or []
            except Exception as e:
                cleared = ['清缓存异常: %s' % str(e)[:60]]
        res['cleared'] = cleared

        res['fails'] = res['fails'][:80]
        res['elapsed'] = round(time.time() - t0, 1)
        _set(ok=True, phase='完成', result=res, done=True, running=False,
             elapsed=res['elapsed'], msg=_summary(res))
    except Exception as e:
        _set(ok=False, phase='失败', done=True, running=False,
             elapsed=round(time.time() - t0, 1),
             msg='%s: %s' % (type(e).__name__, str(e)[:200]))
    return state()


def _summary(res):
    d = res.get('daily') or {}
    c = d.get('counts') or {}
    s = res.get('sector') or {}
    m = res.get('maps') or {}
    parts = ['个股 %d 只：补 %d 只 / 除权修正 %d 只 / 已最新 %d / 退市跳过 %d / 失败 %d，新增 %d 根'
             % (d.get('files', 0), c.get('ok', 0), c.get('fixed', 0), c.get('skip', 0),
                c.get('gone', 0), c.get('fail', 0), d.get('added_bars', 0))]
    if 'error' in s:
        parts.append('板块指数失败（%s）' % s['error'])
    else:
        parts.append('板块指数新增 %s 根 / 修正 %s 根 / 仍落后 %s 个'
                     % (s.get('added'), s.get('changed'), s.get('still_lag')))
    if m.get('ok'):
        parts.append('映射表改动 %s 行 / 新增 %s 行' % (m.get('changed'), m.get('added')))
    else:
        parts.append('映射表失败（%s）' % m.get('error'))
    parts.append('用时 %.1f 秒' % res.get('elapsed', 0))
    return '；'.join(parts)


def start(base, clear_caches=None):
    """起后台线程跑修复。已在跑则拒绝。"""
    with _LOCK:
        if REPAIR_STATE.get('running'):
            return {'ok': False, 'running': True, 'msg': '数据修复已在运行中'}
        REPAIR_STATE.update({'running': True, 'done': False, 'ok': False,
                             'phase': '准备中…', 'started': time.time(),
                             'elapsed': 0.0, 'msg': '', 'result': None, 'log': []})
    threading.Thread(target=run_repair, args=(base, clear_caches),
                     daemon=True, name='kline_repair').start()
    return {'ok': True, 'started': True, 'msg': '已开始数据修复'}
