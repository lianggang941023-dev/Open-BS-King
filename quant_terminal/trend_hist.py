"""个股模式战绩。只统计选出时可见的数据，保留空选及重复扫描快照。"""
from datetime import datetime
import math
import re

from . import signal_history as history
from . import signal_returns, stock_profiles as profiles

MODE = '100'
ROOT = history.ROOT
DIR = ROOT / 'data_archive' / 'scan_100'
HORIZONS = (2, 3, 5, 10, 20)
PER_PAGE = 100
PHASES = ('all', 'close', 'live')
SIGNALS = {'BREAKOUT': '放量突破', 'PULLBACK': '回踩', 'BREAKOUT_WEAK': '弱突破',
           'NEAR_HIGH': '高位观察'}
# 分类与数值分开。相关系数使用连续原值，而非分档序号。
CATEGORIES = {'signal': '突破形态', 'hits': '入池条件', 'tier': '板块档位',
              'rainbow': '彩虹组合', 'limit_label': '涨跌停', 'date': '选股日期'}
# 各元组为显示名、单位、切点、等于切点时是否归入低一档。
METRICS = {
    'base': ('基础评分', '分', (6, 12, 18, 24), False),
    'score': ('排序总分', '分', (18, 24, 28, 32), False),
    'bonus': ('排序加分', '分', (1, 3, 6), False),
    'gap': ('距峰ATR', '', (.3, .7, 1.2, 2), True),
    'dist': ('距峰幅度', '%', (-3, -1, 5, 10), False),
    'age': ('突破天数', '日', (0, 2), True),
    'volume': ('当日量比', '倍', (.8, 1, 1.5, 2), True),
    'bias': ('乖离率', '%', (0, 5, 8, 12, 15), True),
    'sync': ('量价同步', '%', (50, 70), False),
    'body': ('实体量质', '分', (55, 60), False),
    'm4': ('适配通过', '项', (1, 2, 3), False),
    'strength': ('板块涨幅', '%', (-2, 0, 2, 5), True),
    'change': ('个股涨幅', '%', (0, 3, 5, 9.5), False),
    'quality': ('突破质量', '分', (3, 5, 7), False),
    'price_q': ('价格质量', '分', (1, 2, 3), False),
    'v_breakout': ('突破放量', '分', (1, 2, 3), False),
    'v_shrink': ('后续缩量', '分', (1, 2, 3), False),
    'trend': ('趋势评分', '分', (5, 6), False),
}
LABELS = {**CATEGORIES, **{k: v[0] for k, v in METRICS.items()}}
_TIPS = {
    'base': '原始基础分决定推荐档，不含排序加分和界面临时降档。',
    'score': '基础评分加排序加分，仅影响排序。',
    'bonus': '额外排序加分，不改变基础推荐档。',
    'hits': '百日新高、趋势选股、寻找趋势龙可同时命中，组合单列。',
    'signal': '强势突破需放量且高出左峰超过 0.5 ATR，其余按引擎原信号。',
    'gap': '选股日线收盘与左峰距离的绝对值，单位为 ATR。',
    'dist': '扫描时股价相对左峰的有符号涨幅。',
    'age': '近 20 根日线首次收盘严格高于本次左峰至今的交易日数，未越峰不算作零。',
    'volume': '选股所用日线成交量 ÷ 含该日在内的 20 日均量。',
    'bias': '相对 MA21 的乖离率，超过 12% 扣分，超过 15% 触发适配警告。',
    'sync': '按引擎记录的近 50 根日线量价同步率。',
    'body': '按引擎记录的近 50 根日线实体量质分。',
    'strength': '仅采用真实行业或概念涨幅，不把个股自身 20 日涨幅当作板块涨幅。',
    'tier': '行业、概念各取实际命中档位，双强单列。',
    'rainbow': '行业强多头、距峰 −1% 至 5%、量价同步 ≥70%、实体量质 ≥60。',
    'v_breakout': '突破日成交量相对突破前 20 日均量的得分。',
    'v_shrink': '突破后缩量相对突破日的得分。',
    'm4': '板块、MA21 乖离和涨跌停三项适配的通过数。',
}


def directory(mode):
    if mode not in profiles.NAMES:
        raise ValueError('无效的选股模式')
    return ROOT / 'data_archive' / ('scan_' + mode)


def capture(r, summary, mode=MODE, lane='', data_date=None):
    if mode not in profiles.TREND:
        row = dict(summary, lane=lane, kline_date=r.get('kline_date') or data_date,
                   m4_verify=r.get('m4_verify'))
        if mode == 'ai':
            row['flow_mv'] = (r.get('limit') or {}).get('flow_mv')
            row['limit'] = r.get('limit')
        if mode == 'smart':
            row['zt_age'] = r.get('zt_age')
        if (not re.fullmatch('[0-9]{6}', str(row.get('code', ''))) or not row.get('kline_date')
                or not row.get('price') or lane not in profiles.LANES.get(mode, {'':''})):
            row['excluded'] = '信号不完整'
        return row

    """把原始扫描和同档位展示值一起固定，不读取未来行情、账户或前端分页。"""
    s = summary
    detail = s.get('score_detail') or {}
    bo = r.get('breakout') or {}
    channel = bo.get('channel') or {}
    row = {**s, 'pool_hits': r.get('pool_hits') or [], 'kline_date': r.get('kline_date'),
           'upper_peak': r.get('upper_peak'), 'kline_close': r.get('kline_close'), 'breakout_age': r.get('breakout_age'),
           'breakout': bo, 'm4_verify': r.get('m4_verify'), 'discipline': r.get('discipline')}
    if (not re.fullmatch('[0-9]{6}', str(s.get('code', ''))) or not channel
            or not r.get('is_valid') or not detail or not r.get('kline_date')):
        row['excluded'] = '信号不完整'
    return row


def record(rows, pool, lines, coverage, *, source='scan', now=None, folder=None, guard=None,
           root=ROOT, pool_size=None, holiday=False, mode=MODE, meta=None):
    folder = folder or directory(mode)
    now = now or datetime.now()
    today = now.date().isoformat()
    hhmm = now.hour * 100 + now.minute
    dates = signal_returns.calendar(root, now)
    if holiday or now.weekday() >= 5 or hhmm < 925:
        phase = 'review'
    elif hhmm < 1507:
        phase = 'live'
    else:
        phase = 'close' if today in dates else 'review'
    if pool not in ('auto', 'file') or str(lines) not in ('3', '4', '5', '6'):
        raise ValueError('无效的股池或均线档位')
    saved = []
    for r in rows:
        row = dict(r)
        if not row.get('excluded'):
            if (row['kline_date'] > today or (phase == 'close' and row['kline_date'] != today)
                    or (phase == 'live' and dates and row['kline_date'] < dates[-1])):
                row['excluded'] = '日线与选股日不符'
        saved.append(row)
    n_ok = sum(not row.get('excluded') for row in saved)
    # 接口分批超时可能只返回少数报价；保留原档，不用残缺批次替代有效样本。
    usable = bool(phase != 'review' and coverage.get('quoted', 0) >= .9 * coverage.get('pool', 0)
                  and coverage.get('pool', 0) > 0 and pool_size != 0 and (n_ok or not saved))
    doc = dict(fmt=1, mode=mode, meta=meta or {}, trade_date=today, ts=now.isoformat(timespec='microseconds'),
               pool=pool, lines=str(lines), n=len(saved), valid=n_ok, phase=phase,
               source=source, coverage=coverage, usable=usable, rows=saved)
    history.save(folder, doc, guard)
    return dict(usable=usable, n=len(saved), valid=n_ok, phase=phase)


def _documents(folder, day='', mode=MODE):
    docs, bad = history.snapshots(folder, mode, day)
    accepted = []
    for doc in docs:
        try:
            for row in doc['rows']:
                if row.get('excluded'):
                    continue
                if (not re.fullmatch('[0-9]{6}', row['code'])
                        or not isinstance(row.get('kline_date'), str)):
                    raise ValueError('incomplete signal')
                if mode in profiles.TREND and (not isinstance(row.get('score_detail'), dict)
                                               or not isinstance(row.get('pool_hits'), list)):
                    raise ValueError('incomplete trend signal')
                lane = row.get('lane', '')
                if lane not in profiles.LANES.get(mode, {'':''}):
                    raise ValueError('invalid lane')
                cats, fields, *_ = profiles.profile(mode, lane, CATEGORIES, METRICS, _TIPS)
                values = _features(dict(row, date=doc['trade_date'], ts=doc['ts'],
                                        phase=doc['phase'], lines=doc['lines'],
                                        pool=doc['pool'], source=doc['source']), mode)
                if any(v is not None and (not isinstance(v, (float, int)) or not math.isfinite(v))
                       for v in (values.get(k) for k in fields)):
                    raise ValueError('invalid factor value')
                if any(values.get(k) is not None and not isinstance(values[k], str) for k in cats):
                    raise ValueError('invalid label')
            accepted.append(doc)
        except (KeyError, TypeError, ValueError, OverflowError):
            bad += 1
    return accepted, bad


def has_close(day, folder=None, mode=MODE):
    docs, _ = _documents(folder or directory(mode), day, mode)
    return any(d['phase'] == 'close' and d['pool'] == 'auto' and d.get('usable') for d in docs)


def _features(r, mode=MODE):
    if mode not in profiles.TREND:
        values = {k:r.get(k) for k in ('code','name','date','ts','lines','pool','phase','source',
                                       'sector','price','kline_date','lane')}
        values.update(profiles.numbers(mode, r))
        return values
    d = r['score_detail']
    signal = SIGNALS.get(r.get('dm_signal'), '其他')
    if r.get('dm_signal') == 'BREAKOUT' and r.get('dm_confidence') == 4:
        signal = '强势突破'
    ind, con = r.get('ind_t'), r.get('con_t')
    tier = ('双强多头' if ind == con == '强多头' else '行业强' if ind == '强多头'
            else '概念强' if con == '强多头' else '仅偏多' if '偏多' in (ind, con) else '未记录')
    rainbow = '未记录'
    if all(r.get(k) is not None for k in ('sync_pct', 'body_pct', 'dist_pct', 'sector_status')):
        rainbow = '彩虹' if (r['sector_status'] == '强多头' and -1 <= r['dist_pct'] <= 5
                             and r['sync_pct'] >= 70 and r['body_pct'] >= 60) else '其他'
    peak, close = r.get('upper_peak'), r.get('kline_close')
    return dict(code=r['code'], name=r.get('name', ''), date=r['date'], ts=r['ts'],
                headroom=round((peak / close - 1) * 100, 4) if peak and close else None,
                lines=r['lines'], pool=r['pool'], phase=r['phase'], source=r['source'],
                signal=signal, tier=tier, rainbow=rainbow, hits='＋'.join(r['pool_hits']) or '未记录',
                base=r.get('cons_base_score'), score=r.get('cons_score'), bonus=r.get('cons_bonus'),
                gap=r.get('gap_atr'), dist=r.get('dist_pct'), age=r.get('breakout_age'),
                volume=r.get('volume_ratio'), bias=r.get('bias_val'), m4=r.get('m4_passed'),
                strength=r.get('sector_strength') if r.get('sector_src') in ('sector', 'concept') else None,
                sync=r.get('sync_pct'), body=r.get('body_pct'), change=r.get('change_pct'),
                quality=d.get('quality'), price_q=d.get('q_price'), v_breakout=d.get('v_breakout'),
                v_shrink=d.get('v_shrink'), trend=d.get('trend'), limit_label=r.get('limit_label'),
                sector=r.get('sector'), price=r.get('price'), kline_date=r.get('kline_date'))


def _groups(group, categories=CATEGORIES, metrics=METRICS):
    if group in categories:
        return lambda r: r.get(group) or '未记录', None
    _, unit, cuts, lower = metrics[group]
    # 界面距峰彩色区间的两个端点均包含在内。
    inclusive = [lower] * len(cuts) if group != 'dist' else [False, False, True, True]
    labels = [('≤' if inclusive[0] else '＜') + str(cuts[0]) + unit]
    for i in range(1, len(cuts)):
        labels.append(('(' if inclusive[i-1] else '[') + f'{cuts[i-1]}, {cuts[i]}'
                      + (']' if inclusive[i] else ')') + unit)
    labels.append(('＞' if inclusive[-1] else '≥') + str(cuts[-1]) + unit)
    if group == 'first_min':
        labels = ['≤09:30','09:31–10:00','10:01–11:30','13:00–14:00','＞14:00']
    elif group == 'base':
        labels = ['＜6', '6–11', '12–17', '18–23', '≥24']
    elif group == 'age':
        labels = ['当日', '1–2 日', '≥3 日']
    elif group in ('m4', 'price_q', 'v_breakout', 'v_shrink'):
        labels = [str(i) + unit for i in range(4)]
    def classify(row):
        value = row[group]
        if value is None:
            return '未越峰' if group == 'age' else '未记录'
        for i, cut in enumerate(cuts):
            if value < cut or (value == cut and inclusive[i]):
                return labels[i]
        return labels[-1]
    return classify, labels


def report(qs, *, root=ROOT, folder=None, now=None, mode=MODE):
    def choice(key, options, default):
        v = qs.get(key)
        return v if v in options else default
    folder = folder or directory(mode)
    lanes = profiles.LANES.get(mode,{})
    lane = choice('lane', lanes, next(iter(lanes), ''))
    cats, fields, tips, primary, default = profiles.profile(mode, lane, CATEGORIES, METRICS, _TIPS)
    labels = {**cats, **{k:v[0] for k,v in fields.items()}}
    group = choice('group', labels, default)
    lines = choice('lines', ('3', '4', '5', '6', 'all'), 'all')
    pool = choice('pool', ('auto', 'file', 'all'), 'auto')
    phase = choice('phase', PHASES, 'all')
    horizon = int(choice('horizon', tuple(map(str, HORIZONS)), '5'))
    days = int(choice('days', ('5', '10', '20', '60', '120'), '0'))
    docs, bad = _documents(folder, mode=mode)
    # 必须在同日同股去重之前分流。空口径的真实空选日仍要保留。
    if lane:
        docs = [dict(doc, rows=[r for r in doc['rows'] if r.get('lane') == lane]) for doc in docs]
    if any(d['phase'] == 'live' for d in docs):
        calendar = signal_returns.calendar(root, now)
        if calendar:
            # 盘中尚未落盘的交易日先待定。日历推进后，排除已确认的休市日。
            market_days = set(calendar)
            docs = [d for d in docs if d['phase'] != 'live' or d['trade_date'] > calendar[-1]
                    or d['trade_date'] in market_days]
    dates, records, skipped = history.select(docs, pool, lines, phase, days)
    rows = [_features(r, mode) for r in records]
    total = history.settle(rows, horizon, root, now)
    classify, order = _groups(group, cats, fields)
    stats, pick, selected = history.table(rows, dates, group, classify, qs.get('pick'), order)
    rank = history.correlations(rows, [(k, v[0]) for k, v in fields.items()]) if qs.get('rank') == '1' else []
    selected = sorted(selected, key=lambda r: (r['date'], r.get('score') or 0, r['code']), reverse=True)
    p = str(qs.get('page', '1'))
    pages = max(1, (len(selected) + PER_PAGE - 1) // PER_PAGE)
    page = min(pages, max(1, int(p) if re.fullmatch('[0-9]{1,7}', p) else 1))
    start = (page - 1) * PER_PAGE
    details = selected[start:start+PER_PAGE] if qs.get('rows') != '0' else []
    return dict(ok=True, mode=mode, name=profiles.NAMES[mode], group=group,
                lanes=lanes, lane=lane, primary=primary, default=default, pick=pick, horizon=horizon, days=days,
                phase=phase, pool=pool, lines=lines, sessions=len(dates), total=total,
                start=dates[-1] if dates else '', end=dates[0] if dates else '',
                stats=stats, rows=details, rows_total=len(selected), page=page, pages=pages,
                labels=labels, tips=tips, units={k: v[1] for k, v in fields.items()},
                has_file=any(d['pool']=='file' for d in docs),
                rank=rank, damaged=bad, skipped=skipped, snapshots=len(docs),
                inactive=sum(not d.get('usable') for d in docs))



def view(qs,mode):
    # 一个模式一个槽。筛选条件、页码、归档、结算行情变化才更换。
    from quant_terminal import close_cache as cc
    if not cc.session() or mode not in profiles.NAMES:
        return report(qs,mode=mode)
    name = 'signals_'+mode
    def token():
        idx = signal_returns.daily_dir(ROOT).parent/'index_daily'
        return cc.digest((cc.version('bars'),cc.folder(directory(mode),True),
                          [cc.stat(idx/(code+'.csv')) for code in signal_returns._INDICES],
                          sorted((k,v) for k,v in qs.items() if k not in ('force','_'))))
    with cc.lock(name):
        key = token()
        hit = None if qs.get('force')=='1' else cc.get(name,key)
        if hit and hit.get('ok'):
            return hit
        data = report(qs,mode=mode)
        if (data.get('ok') and data.get('snapshots') and not data.get('damaged')
                and key==token()):
            cc.put(name,key,data)
        return data
