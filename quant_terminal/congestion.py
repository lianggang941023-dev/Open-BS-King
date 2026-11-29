# -*- coding: utf-8 -*-
"""
quant_terminal/congestion.py —— 市场拥挤度 (A股资金拥挤度)

v2.418 新建。复刻 legulegu.com/stockdata/ashares-congestion 的「市场拥挤度」指标。

## 指标定义
    市场拥挤度(%) = 成交额最大的前 5% 个股的成交额合计 ÷ 全市场成交额 × 100
值越高说明资金越集中在少数票上(拥挤), 越低说明越分散。

## 数据源(2026-11-29 实测)
- **乐咕乐股 API**(免费部分): GET https://legulegu.com/api/stockdata/ashares-congestion
    - 必须先访问页面拿 cookie(acw_tc/LAAA/JSESSIONID), 否则 401
    - token = md5(YYYY-MM-DD)  —— 与 equity_bond.py 同一套机制
    - 返回 {"items":[{date, close, congestion, congestionPercent,
                       top5Amount, top5AmountYi, totalAmount, totalAmountYi}]}
    - **3,692 行 / 其中 3,642 行有值 / 2011-09-05 ~ 2026-09-10 / 中间零空洞**
    - **2026-09-11 起 congestionPercent 全为 None = 乐咕 VIP 隐藏的最近一段**
    - `close` 是上证指数收盘
- **本地自算**(接在乐咕后面): 用 kline_data/daily/*.csv
    - 成交额 = volume(手) × 100 × close / 1e8  (亿元)
    - 每天按成交额降序, 取前 k = round(n × 5%) 只
    - 本地 K 线只能回溯到 **2020-01-02**, 所以只能用来接乐咕尾部, 不能替代乐咕历史
    - **与乐咕重叠 1,618 天实测**: 最近 250 天 |差| 中位 0.12 / 最大 0.96 个百分点,
      接缝那天(2026-09-10) 本地 44.20 vs 乐咕 44.33, 只差 0.13 ⇒ 直接接不会有台阶
      (差异来源: 本地 CSV 不含已退市股, 早年总额偏低, 越近越准)

## 口径选择
前 5% 取几只: `round` / `floor` / `ceil` 三种都试过, 与乐咕对拍(1618 天):
    round MAE 0.6566 / floor 0.6291 / ceil 0.6874      (最近 250 天)
    round MAE 0.1864 / floor 0.1952 / ceil 0.1885
两者差异 < 0.1 个百分点, 本模块用 **round**（与乐咕尾部接缝一致）。

## 存档
`<kline_data>/congestion/congestion.csv` —— 纯 LF, 原子写, 列: date,pct,top5,tot,src
  src = 'LG'(乐咕) / 'LOCAL'(本地自算)
每日增量: 乐咕整份重拉(760KB, 秒级), 本地只算「接缝之后」的日期, 不重算全历史。

## 指数线
上证 / 科创50 / 创业板指 三条可选的叠加线, 全部读本地
`kline_data/index_daily/{SH000001,SH000688,SZ399006}.csv` —— 不发额外网络请求。
科创50 只有 2020 年起, 更早的位置是 None(前端 connectNulls:false)。
"""
import csv
import datetime
import hashlib
import http.cookiejar
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36')
TIMEOUT = 25
LG_PAGE = 'https://legulegu.com/stockdata/ashares-congestion'
LG_API = 'https://legulegu.com/api/stockdata/ashares-congestion'
LG_HDR = {'Referer': LG_PAGE, 'X-Requested-With': 'XMLHttpRequest',
          'Accept': 'application/json, text/plain, */*'}

TOPK_RATIO = 0.05
FILE = 'congestion'
COLS = ('pct', 'top5', 'tot', 'src')

# 三条可选指数线: (key, 显示名, 本地文件名)
IDX = (('sh', '上证指数', 'SH000001'),
       ('kc50', '科创50', 'SH000688'),
       ('cyb', '创业板指', 'SZ399006'))
IDX_DEF = 'sh'

_RLOCK = threading.RLock()
_MEM = {}
_MTIME = {}


# ---------------------------------------------------------------- 基础设施
def _kline_dir():
    from quant_terminal import engine as E
    return os.path.dirname(E.KLINE_DIR)


def _dir():
    """存档目录: <kline_data>/congestion"""
    d = os.path.join(_kline_dir(), 'congestion')
    if not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    return d


def _fpath(name):
    return os.path.join(_dir(), name + '.csv')


def _opener_with_cookies():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                       urllib.request.HTTPCookieProcessor(jar))


def _noproxy():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _raw(url, headers=None, timeout=TIMEOUT, opener=None):
    """直连 GET(系统代理常开, 走代理打这些站点会 502)"""
    op = opener or _noproxy()
    h = {'User-Agent': UA}
    if headers:
        h.update(headers)
    try:
        r = op.open(urllib.request.Request(url, headers=h), timeout=timeout)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b''
    except Exception as e:
        sys.stderr.write('[congestion] GET 失败 %s: %s\n' % (url[:110], repr(e)[:110]))
        return None, b''


def _jget(url, headers=None, timeout=TIMEOUT, opener=None):
    st, b = _raw(url, headers, timeout, opener)
    if st != 200 or not b:
        return None
    try:
        return json.loads(b.decode('utf-8', 'replace'))
    except Exception:
        return None


def _read_csv(name):
    """读存档 → [dict]; 不存在返 []; 坏行丢弃"""
    p = _fpath(name)
    if not os.path.exists(p):
        return []
    try:
        if _MEM.get(p) is not None and _MTIME.get(p) == os.path.getmtime(p):
            return _MEM[p]
    except Exception:
        pass
    out = []
    try:
        with open(p, 'r', encoding='utf-8', newline='') as f:
            rd = csv.DictReader(f)
            for r in rd:
                try:
                    d = {'date': r['date'], 'src': (r.get('src') or '').strip()}
                    for k in ('pct', 'top5', 'tot'):
                        v = r.get(k)
                        d[k] = float(v) if v not in (None, '') else None
                    out.append(d)
                except Exception:
                    continue
    except Exception as e:
        sys.stderr.write('[congestion] 读 %s 失败: %r\n' % (name, e))
        return []
    out.sort(key=lambda x: x['date'])
    try:
        _MEM[p] = out
        _MTIME[p] = os.path.getmtime(p)
    except Exception:
        pass
    return out


def _write_csv(name, rows):
    """原子写(同目录 tmp + os.replace), 纯 LF"""
    p = _fpath(name)
    if not rows:
        return False
    tmp = p + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['date'] + list(COLS))
            for r in rows:
                w.writerow([r['date']] +
                           ['' if r.get(c) in (None, '') else r.get(c) for c in COLS])
        os.replace(tmp, p)
        _MEM.pop(p, None)
        _MTIME.pop(p, None)
        return True
    except Exception as e:
        sys.stderr.write('[congestion] 写 %s 失败: %r\n' % (name, e))
        try:
            os.remove(tmp)
        except Exception:
            pass
        return False


def _today():
    return datetime.date.today().strftime('%Y-%m-%d')


# ---------------------------------------------------------------- 一、乐咕
def fetch_legulegu(retries=2):
    """拉乐咕全量 → {date: pct}; 失败返 None(绝不覆盖已有存档)"""
    tok = hashlib.md5(_today().encode()).hexdigest()
    for _i in range(retries + 1):
        op = _opener_with_cookies()
        _raw(LG_PAGE, {'Referer': 'https://legulegu.com/'}, opener=op)   # 拿 cookie
        d = _jget('%s?token=%s' % (LG_API, tok), LG_HDR, 60, op)
        items = (d or {}).get('items') or []
        if items:
            out = {}
            for it in items:
                try:
                    ds = str(it.get('date') or '')[:10]
                    v = it.get('congestionPercent')
                    if not ds or v is None:
                        continue
                    out[ds] = {'date': ds, 'pct': round(float(v), 2),
                               'top5': (round(float(it.get('top5AmountYi')), 2)
                                        if it.get('top5AmountYi') is not None else None),
                               'tot': (round(float(it.get('totalAmountYi')), 2)
                                       if it.get('totalAmountYi') is not None else None),
                               'src': 'LG'}
                except Exception:
                    continue
            if out:
                return out
        if _i < retries:
            time.sleep(1.5)
    return None


# ---------------------------------------------------------------- 二、本地自算
def _read_tail_lines(path, tail_bytes=131072):
    """只读文件尾部 tail_bytes —— 增量算最近几天够用了, 不用全量解析 8M 行"""
    try:
        sz = os.path.getsize(path)
        with open(path, 'rb') as f:
            if sz > tail_bytes:
                f.seek(sz - tail_bytes)
                buf = f.read()
                # 丢掉被切开的半行
                k = buf.find(b'\n')
                buf = buf[k + 1:] if k >= 0 else b''
            else:
                buf = f.read()
        return buf.decode('utf-8', 'replace').splitlines()
    except Exception:
        return []


def _compute_local_since(cutoff):
    """算 date > cutoff 的每日前 5% 成交额占比

    返回 {date: pct}。成交额 = volume(手) × 100 × close / 1e8 (亿元)
    """
    from quant_terminal import engine as E
    D = E.KLINE_DIR
    if not os.path.isdir(D):
        return {}
    per = {}
    for fn in os.listdir(D):
        if not fn.endswith('.csv') or fn.startswith('.'):
            continue
        lines = _read_tail_lines(os.path.join(D, fn))
        if not lines:
            continue
        for line in lines:
            a = line.split(',', 6)
            if len(a) < 6:
                continue
            ds = a[0]
            if ds <= cutoff:
                continue
            try:
                v = float(a[5])
                c = float(a[2])
            except ValueError:
                continue
            if v <= 0 or c <= 0:
                continue
            per.setdefault(ds, []).append(v * 100.0 * c / 1e8)
    out = {}
    for ds, vals in per.items():
        if len(vals) < 20:
            continue
        vals.sort(reverse=True)
        n = len(vals)
        k = int(round(n * TOPK_RATIO))
        if k < 1:
            k = 1
        tot = sum(vals)
        if tot <= 0:
            continue
        out[ds] = {'date': ds,
                   'pct': round(sum(vals[:k]) / tot * 100.0, 2),
                   'top5': round(sum(vals[:k]), 2),
                   'tot': round(tot, 2),
                   'src': 'LOCAL'}
    return out


# ---------------------------------------------------------------- 三、刷新 / 读取
def refresh(log=None):
    """全量刷新: 乐咕整份 + 本地只补接缝之后的

    返回 {ok, n, n_lg, n_local, lg_last, local_last, seam, added, secs, error}
    """
    t0 = time.time()
    with _RLOCK:
        old = {r['date']: r for r in _read_csv(FILE)}
        rows = dict(old)

        # ① 乐咕(整份重拉; 失败则沿用存档, 不报错不覆盖)
        lg = None
        try:
            lg = fetch_legulegu()
        except Exception as e:
            if log:
                log('乐咕失败: %r' % (e,))
        if lg:
            for ds, r in lg.items():
                rows[ds] = r
            if log:
                log('乐咕 %d 天 (%s ~ %s)' % (len(lg), min(lg), max(lg)))

        # ② 接缝 = 乐咕最后一个有值的日期
        lg_dates = [d for d, r in rows.items() if r.get('src') == 'LG']
        seam = max(lg_dates) if lg_dates else ''

        added = 0
        if seam:
            try:
                loc = _compute_local_since(seam)
            except Exception as e:
                loc = {}
                if log:
                    log('本地自算失败: %r' % (e,))
            for ds, r in loc.items():
                if ds not in rows or rows[ds].get('src') != 'LG':
                    if ds not in rows:
                        added += 1
                    rows[ds] = r

        out_rows = [rows[d] for d in sorted(rows) if rows[d].get('pct') is not None]
        if out_rows and (added or len(out_rows) != len(old)):
            _write_csv(FILE, out_rows)

        loc_dates = [d for d, r in rows.items() if r.get('src') == 'LOCAL']
        res = {
            'ok': bool(out_rows),
            'n': len(out_rows),
            'n_lg': len(lg_dates),
            'n_local': len(loc_dates),
            'lg_last': seam,
            'local_last': max(loc_dates) if loc_dates else '',
            'seam': seam,
            'added': added,
            'secs': round(time.time() - t0, 1),
            'error': '' if out_rows else '没有任何数据',
        }
        if log:
            log('总计 %d 天 · 乐咕至 %s · 本地至 %s · 新增 %d · %.1fs'
                % (res['n'], res['lg_last'], res['local_last'], res['added'], res['secs']))
        return res


def snapshot_today(force=False):
    """每日收盘后增量归档(15:35 那轮调用)

    盘中(<15:31)不写 —— 本地 K 线 15:31 才写完当天那根, 之前算出来的是半天数据。
    """
    now = datetime.datetime.now()
    if not force:
        if now.weekday() >= 5:
            return 'skip-weekend'
        if now.strftime('%H%M') < '1531':
            return 'skip-intraday'
    try:
        r = refresh()
        return 'ok-%ss-n%d' % (r.get('secs'), r.get('added', 0))
    except Exception as e:
        return 'fail-%s' % repr(e)[:60]


def _index_closes(dates):
    """三条指数线的收盘序列, 按 dates 对齐; 没有的给 None"""
    from quant_terminal import engine as E
    base = os.path.dirname(E.KLINE_DIR)
    out = {}
    for key, _nm, fn in IDX:
        m = {}
        p = os.path.join(base, 'index_daily', fn + '.csv')
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8', newline='') as f:
                    rd = csv.DictReader(f)
                    for r in rd:
                        ds = (r.get('date') or '')[:10]
                        try:
                            m[ds] = round(float(r.get('close')), 2)
                        except (TypeError, ValueError):
                            continue
            except Exception:
                pass
        out[key] = [m.get(d) for d in dates]
    return out


def view():
    """给前端: {dates, pct, closes:{sh,kc50,cyb}, ...} —— 纯本地读, 零网络"""
    rows = [r for r in _read_csv(FILE) if r.get('pct') is not None]
    if not rows:
        # 存档还没有(首次部署): 试着现算一次
        try:
            refresh()
        except Exception:
            pass
        rows = [r for r in _read_csv(FILE) if r.get('pct') is not None]
    if not rows:
        return {'ok': False, 'error': '还没有拥挤度数据 —— 等收盘后自动补, 或点「同步」'}
    dates = [r['date'] for r in rows]
    pct = [r['pct'] for r in rows]
    # v2.419 (用户 m14435): 乐咕原图主图下方还有「全市总成交额」柱状图,
    # 数据本来就在存档里(tot 列), 直接带出去, 前端不用再算。
    tot = [r.get('tot') for r in rows]
    top5 = [r.get('top5') for r in rows]
    closes = _index_closes(dates)
    n_lg = len([r for r in rows if r.get('src') == 'LG'])
    n_local = len(rows) - n_lg
    lg_last = ''
    for r in rows:
        if r.get('src') == 'LG':
            lg_last = r['date']
    return {
        'ok': True,
        'n': len(rows),
        'start': dates[0],
        'end': dates[-1],
        'dates': dates,
        'pct': pct,
        'tot': tot,
        'top5': top5,
        'closes': closes,
        'idx_names': {k: nm for k, nm, _f in IDX},
        'n_lg': n_lg,
        'n_local': n_local,
        'lg_last': lg_last,
        'cur': pct[-1],
    }


def meta():
    rows = _read_csv(FILE)
    return {'ok': True, 'n': len(rows),
            'start': rows[0]['date'] if rows else '',
            'end': rows[-1]['date'] if rows else '',
            'dir': _dir()}


def selftest():
    print('=' * 90)
    print('存档目录: %s' % _dir())
    r = _read_csv(FILE)
    print('  %s.csv  %d 行  %s' % (FILE, len(r),
                                   ('%s ~ %s' % (r[0]['date'], r[-1]['date'])) if r else '(空)'))
    if r:
        lg = [x for x in r if x.get('src') == 'LG']
        lo = [x for x in r if x.get('src') == 'LOCAL']
        print('  乐咕 %d 行 %s ~ %s' % (len(lg), lg[0]['date'], lg[-1]['date']) if lg else '  乐咕 0 行')
        print('  本地 %d 行 %s ~ %s' % (len(lo), lo[0]['date'], lo[-1]['date']) if lo else '  本地 0 行')
        print('  最近 5 天:')
        for x in r[-5:]:
            print('    %s  %.2f%%  src=%s' % (x['date'], x['pct'], x['src']))
    print('--- refresh ---')
    print(json.dumps(refresh(log=lambda m: print('  ' + m)), ensure_ascii=False))
    print('--- view ---')
    v = view()
    print('  ok=%s n=%s %s~%s lg=%s local=%s' % (v.get('ok'), v.get('n'), v.get('start'),
                                                 v.get('end'), v.get('n_lg'), v.get('n_local')))
    print('=' * 90)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'sync':
        print(json.dumps(refresh(log=lambda m: print('  ' + m)), ensure_ascii=False, indent=1))
    elif len(sys.argv) > 1 and sys.argv[1] == 'meta':
        print(json.dumps(meta(), ensure_ascii=False, indent=1))
    else:
        selftest()
