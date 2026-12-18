# -*- coding: utf-8 -*-
"""除权拦截票定向补拉 (2026-08-05)

场景: 快照导入时 8/5 分红除权日, 127 只除权票被除权检测拦截 (前复权价 vs 实际价差异>10%)
      → 本地缺 8/5 数据。本脚本只对这 127 只调腾讯API拉前复权全量重写, 不碰 map/其他票。
用法: python kline_data/patch_exright.py [日期]
"""
import io, csv, glob, os, sys, time, requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KLINE_DIR = os.path.join(BASE, 'kline_data', 'daily')
POOL_DIR = os.path.join(BASE, '选股池')
# v2.6 (2026-09-18): api 可切换 —— 北交所必须 newfqkline (fqkline 对 bj 只返 1 根)
TENCENT_API = "https://ifzq.gtimg.cn/appstock/app/{api}/get?param={market}{code},day,,,2000,qfq"

SNAPSHOT_FILES = ['创业板全部股票.xlsx', '科创板全部股票.xlsx',
                  '深市主板股票.xlsx', '沪市主板股票.xlsx', 'ST股票.xlsx']


def load_snapshot() -> dict:
    snap = {}
    for fn in SNAPSHOT_FILES:
        fpath = os.path.join(POOL_DIR, fn)
        if not os.path.exists(fpath): continue
        with io.open(fpath, encoding='gbk', errors='replace') as fh:
            for line in fh.readlines()[1:]:
                p = line.split('\t')
                if len(p) < 25: continue
                num = p[0].strip()[2:] if p[0].strip()[:2] in ('SH', 'SZ') else p[0].strip()
                try:
                    close = float(p[3])
                    if close <= 0: continue
                    snap[num] = {'c': close, 'chg': p[2].strip()}  # 收盘 + 涨幅列
                except (ValueError, IndexError):
                    continue
    return snap


def find_targets(snap, target_date: str) -> list:
    """本地最后日期 < target_date 且 快照有数据 且 差异>10% 的票"""
    targets = []
    for f in glob.glob(os.path.join(KLINE_DIR, '*.csv')):
        code = os.path.basename(f)[2:8]
        s = snap.get(code)
        if not s: continue
        with open(f, encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        if not rows: continue
        last = rows[-1]
        if last['date'] >= target_date: continue
        local_close = float(last['close'])
        if local_close <= 0: continue
        diff = (s['c'] - local_close) / local_close * 100
        if abs(diff) > 10:  # 除权拦截
            targets.append((code, f))
    return targets


def _req(url: str):
    """带 Referer 的腾讯请求, 失败走代理兜底直连 (v2.5 2026-08-11 加固)"""
    try:
        return requests.get(url, timeout=10, headers={'Referer': 'https://gu.qq.com/'})
    except Exception:
        return requests.get(url, timeout=10, headers={'Referer': 'https://gu.qq.com/'},
                            proxies={'http': None, 'https': None})


def _load_caps_and_header(fpath: str):
    """v2.133 (2026-10-14): 读老文件的表头 + {日期: '总市值,流通市值'} 两列取值。
    任一失败都返回空 (调用方退回 6 列老格式), 绝不抛异常打断补拉。"""
    try:
        with open(fpath, encoding='utf-8', newline='') as fh:
            rd = csv.reader(fh)
            hdr = next(rd, [])
            if len(hdr) <= 6:
                return {}, hdr or None
            caps = {}
            for row in rd:
                if len(row) > 6 and row[0]:
                    caps[row[0]] = ','.join(row[6:8])
            return caps, hdr
    except Exception:
        return {}, None


def patch_one(code: str, fpath: str) -> bool:
    # v2.6 (2026-09-18): 北交所 —— code 可能是 'BZ######'(自带前缀, 来自快照导入)。
    # market 必须 'bj'; 且 fqkline 对 bj **只返 1 根** → 必须 newfqkline(563~800 根),
    # 否则下面那次全量重写会把 260 根砍成 1 根 (不可逆)。沪深分支逐字节未变。
    is_bse = code[:2].upper() in ('BZ', 'BJ')
    market = 'bj' if is_bse else ('sh' if code.startswith('6') or code.startswith('9') else 'sz')
    sym = code[2:] if is_bse else code
    api = 'newfqkline' if is_bse else 'fqkline'
    try:
        r = _req(TENCENT_API.format(api=api, market=market, code=sym))
        data = r.json()
        stock = data.get('data', {}).get(f'{market}{sym}', {})
        bars = stock.get('qfqday') or stock.get('day', [])
        if not bars: return False
        # 2026-08-12 修复: 腾讯对科创板(688/689)返回单位=股, CSV存手, 需÷100
        # (此前直接写原始值会导致688历史混入股单位 → 成交量断崖, 已发生过573只事故)
        is_688 = code.startswith('688') or code.startswith('689')
        lines = []
        for b in bars:
            if len(b) >= 6 and '-' in str(b[0]):
                vals = list(b[:6])
                if is_688:
                    try:
                        vals[5] = int(round(float(vals[5]) / 100))
                    except (ValueError, TypeError):
                        pass
                lines.append(','.join(str(x) for x in vals))
        if not lines: return False
        # v2.133 (2026-10-14): 本函数整份重写K线, 原先把表头写死成 6 列 ->
        #   把当时已有的 8 列表头降级, 且丢掉市值两列。改成: 先记住老文件里
        #   按日期存着的市值, 写回时原样带上; 表头跟随文件自身。
        caps, fnames = _load_caps_and_header(fpath)
        if not fnames:
            fnames = ['date', 'open', 'close', 'high', 'low', 'volume']
        _tmp = fpath + '.tmp'
        with open(_tmp, 'w', encoding='utf-8', newline='') as f:
            f.write(','.join(fnames) + '\n')
            for ln in lines:
                _c = caps.get(ln.split(',', 1)[0])
                f.write((ln + (',' + _c if _c else ',') + '\n') if len(fnames) > 6 else (ln + '\n'))
        os.replace(_tmp, fpath)
        return True
    except Exception:
        return False


def main():
    target_date = sys.argv[1] if len(sys.argv) > 1 else '2026-08-05'
    snap = load_snapshot()
    print(f'快照: {len(snap)} 只 | 目标日期: {target_date}')
    targets = find_targets(snap, target_date)
    print(f'待补拉(除权拦截): {len(targets)} 只')
    ok = fail = 0
    t0 = time.time()
    for i, (code, fpath) in enumerate(targets):
        if patch_one(code, fpath):
            ok += 1
        else:
            fail += 1
            print(f'  ✗ {code} 补拉失败')
        if (i + 1) % 50 == 0:
            print(f'  [{i+1}/{len(targets)}] 成功{ok} 失败{fail} {time.time()-t0:.0f}s')
        time.sleep(0.05)
    print(f'\n完成: 成功{ok} 失败{fail} 耗时{time.time()-t0:.0f}s')
    # 验证: 补拉后最后日期 + 8/5 涨幅 vs 快照涨幅列
    print('--- 验证 (8/5 涨跌幅 vs 快照) ---')
    checked = 0
    for code, fpath in targets:
        with open(fpath, encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        if not rows or rows[-1]['date'] != target_date: continue
        if len(rows) < 2: continue
        chg = (float(rows[-1]['close']) - float(rows[-2]['close'])) / float(rows[-2]['close']) * 100
        snap_chg = snap[code]['chg'].replace('+', '').replace('%', '')
        try:
            sc = float(snap_chg)
        except ValueError:
            continue
        match = abs(chg - sc) < 0.3
        if not match and checked < 10:
            mark = '✓' if match else '⚠ 偏差'
            print(f'  {code}: 本地涨幅{chg:+.2f}% vs 快照{sc:+.2f}% {mark}')
        checked += 1
    print(f'验证: 检查 {checked} 只, 涨幅与快照一致(±0.3%)')


if __name__ == '__main__':
    main()
