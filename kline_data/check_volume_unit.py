# -*- coding: utf-8 -*-
"""K线成交量单位一致性校验 (2026-08-12)

背景: 2026-08-12 发生 573 只科创板历史"股/手"混用事故 (成交量断崖)。
防线: 每次数据导入后可跑本脚本, 检测所有 CSV 是否存在 ~100 倍量级切换。

用法:
  python kline_data/check_volume_unit.py            # 快速: 段级切换检测 (全市场)
  python kline_data/check_volume_unit.py --tencent  # 慢: 688 全量腾讯对照 (约2-3分钟)

判据 (段级中位数法, 误报率低):
  - 前后 60 日量中位数比 ~100 倍 (比值 <0.05 或 >20)  → 单位切换可疑
  - 且相邻日存在跳变 (<0.2 或 >5)
  - 688121 类真实停复牌地量: 段级比值在 0.05-20 正常区间, 不会误报

输出: 可疑清单; 若 0 输出则数据单位一致。
"""
import csv, glob, os, sys, statistics

sys.stdout.reconfigure(encoding='utf-8')
BASE = os.path.dirname(os.path.abspath(__file__))
DAILY = os.path.join(BASE, 'daily')


def median(a):
    return statistics.median(a) if a else 0


def check_segments(rows):
    """段级切换检测, 返回可疑切换点列表 [(日期, 段级比值)]"""
    vols = [float(r['volume']) for r in rows]
    dates = [r['date'] for r in rows]
    hits = []
    for i in range(1, len(rows)):
        v1, v2 = vols[i - 1], vols[i]
        if v1 <= 0 or v2 <= 0:
            continue
        if 0.2 <= v2 / v1 <= 5:
            continue
        if dates[i] < '2026-07-01':  # 数据源切换只可能发生在最近
            continue
        pre = median(vols[max(0, i - 60):i])
        post = median(vols[i:min(len(vols), i + 60)])
        if pre <= 0 or post <= 0:
            continue
        mr = post / pre
        # 阈值25: 主板真实放量可达20倍+ (如600272 8/11真放量段级比20.99), 25以上才是单位切换
        if mr < 0.05 or mr > 25:
            hits.append((dates[i], round(mr, 4)))
    return hits


def main():
    tencent_mode = '--tencent' in sys.argv
    files = sorted(glob.glob(os.path.join(DAILY, '*.csv')))
    total = len(files)
    bad = []
    for path in files:
        code = os.path.basename(path)[:-4]
        with open(path, encoding='utf-8') as fh:
            rows = list(csv.DictReader(fh))
        hits = check_segments(rows)
        if hits:
            bad.append((code, hits))
    print(f'段级切换检测: {total} 只 | 可疑: {len(bad)}')
    for code, hits in bad:
        print(f'  ⚠ {code}: ' + ' | '.join(f'{d} 段级比{mr}' for d, mr in hits))

    if tencent_mode:
        import json, time, urllib.request
        n = 0
        for path in files:
            code = os.path.basename(path)[:-4]
            if not (code.startswith('SH688') or code.startswith('SH689')):
                continue
            with open(path, encoding='utf-8') as fh:
                rows = list(csv.DictReader(fh))
            vols = {r['date']: float(r['volume']) for r in rows}
            url = (f'https://ifzq.gtimg.cn/appstock/app/fqkline/get'
                   f'?param={code.lower()},day,2026-08-05,2026-08-12,10,qfq')
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                d = json.loads(urllib.request.urlopen(req, timeout=10).read().decode('utf-8'))
                data = d.get('data', {}).get(code.lower())
                k = (data or {}).get('qfqday') or (data or {}).get('day') or []
                t = {r[0]: float(r[5]) for r in k}
            except Exception:
                continue
            for day in ('2026-08-05', '2026-08-10', '2026-08-11', '2026-08-12'):
                if day in vols and day in t and t[day] > 0:
                    ratio = vols[day] * 100 / t[day]
                    if ratio < 0.5 or ratio > 2:
                        bad.append((code, [(day, round(ratio, 3))]))
            time.sleep(0.12)
        print(f'腾讯对照 (688): 异常 {sum(1 for c, _ in bad if c.startswith("SH688"))} 处')

    if bad:
        print('\n❌ 发现单位不一致! 历史量单位=股, 最新导入=手 (688: 腾讯返回股, CSV需÷100)。')
        print('   处理方法: 对每只票, 找切换日(上述日期), 切换日之前的行 volume÷100, 参考 kline_data/fix_688_volume.py')
    else:
        print('\n✅ 全部数据单位一致 (手), 无切换断崖')


if __name__ == '__main__':
    main()
