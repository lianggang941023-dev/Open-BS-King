"""选股信号存档与统计。原始快照只写一次，结算只读日线，不回写快照。"""
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from itertools import groupby
import json
import math
import os
from pathlib import Path
from statistics import mean, median
from uuid import uuid4

from . import signal_returns

ROOT = Path(__file__).resolve().parents[1]


def save(folder, doc, guard=None):
    """完整快照包括空选。日期置于第二段，兼容 archive.scan_days。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    day = doc['trade_date'].replace('-', '')
    tag = doc['pool'] + doc['lines']
    stamp = datetime.fromisoformat(doc['ts']).strftime('%Y%m%d-%H%M%S%f')
    path = folder / f"{doc['mode']}_{day}_{stamp}_{tag}_{uuid4().hex[:12]}.json"
    tmp = path.with_suffix('.tmp')
    try:
        with tmp.open('x', encoding='utf-8', newline='\n') as f:
            json.dump(doc, f, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        if guard:
            guard()
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


@lru_cache(maxsize=300)
def _load(path, mtime_ns, size):
    doc = json.loads(path.read_bytes())
    if not isinstance(doc, dict) or not isinstance(doc.get('rows'), list):
        raise ValueError('invalid snapshot')
    if not all(isinstance(r, dict) and isinstance(r.get('code'), str) for r in doc['rows']):
        raise ValueError('invalid rows')
    return doc


def snapshots(folder, mode, day=''):
    docs, bad = [], 0
    for p in Path(folder).glob(f"{mode}_{day.replace('-', '') or '[0-9]*'}_*.json"):
        try:
            st = p.stat()
            doc = _load(p, st.st_mtime_ns, st.st_size)
            if (doc.get('mode') != mode or doc.get('pool') not in ('auto', 'file')
                    or doc.get('lines') not in ('3', '4', '5', '6')
                    or doc.get('phase') not in ('close', 'live', 'review')
                    or not isinstance(doc.get('coverage', {}), dict)
                    or any(type(doc.get('coverage', {}).get(k, 0)) is not int for k in ('pool', 'quoted'))
                    or type(doc.get('usable')) is not bool or doc.get('source') not in ('scan', 'eod')
                    or doc.get('n') != len(doc['rows'])
                    or datetime.fromisoformat(doc['trade_date']).strftime('%Y%m%d') != p.name.split('_')[1]):
                raise ValueError('bad metadata')
            if datetime.fromisoformat(doc['ts']).date().isoformat() != doc['trade_date']:
                raise ValueError('invalid date')
            docs.append(doc)
        except (KeyError, ValueError, TypeError, OSError, IndexError):
            bad += 1
    return docs, bad


def select(docs, pool, lines, phase, days):
    """先按来源和档位过滤，再选各槽最新完整快照。合并查看时同日同股仅计一次。"""
    chosen = {}
    for doc in docs:
        if not doc.get('usable') or doc['phase'] == 'review':
            continue
        if pool != 'all' and doc['pool'] != pool or lines != 'all' and doc['lines'] != lines:
            continue
        if phase != 'all' and doc['phase'] != phase:
            continue
        key = doc['trade_date'], doc['pool'], doc['lines']
        coverage = doc.get('coverage') or {}
        fraction = coverage.get('quoted', 0) / max(1, coverage.get('pool', 0))
        rank = (doc['phase'] == 'close', fraction, doc['ts'])
        if key not in chosen or rank > chosen[key][0]:
            chosen[key] = rank, doc
    dates = sorted({key[0] for key in chosen}, reverse=True)
    if days:
        dates = dates[:days]
    include = set(dates)
    rows = {}
    skipped = 0
    for _, doc in sorted(chosen.values(), key=lambda x: (x[0][0], x[1]['ts']), reverse=True):
        day = doc['trade_date']
        if day not in include:
            continue
        for row in doc['rows']:
            if row.get('excluded'):
                skipped += 1
                continue
            key = day, row['code']
            if key not in rows:
                rows[key] = dict(row, date=day, phase=doc['phase'], pool=doc['pool'],
                                 lines=doc['lines'], ts=doc['ts'], source=doc['source'])
    return dates, list(rows.values()), skipped


def stats(rows, label):
    done = [r for r in rows if r['status'] == 'ok']
    vals = [r['ret'] for r in done]
    n = len(vals)
    wins = sum(v > 0 for v in vals)
    gain = sum(v for v in vals if v > 0)
    loss = -sum(v for v in vals if v < 0)
    return dict(label=label, count=len(rows), n=n, wins=wins,
                dates=len({r['date'] for r in done}),
                win=100*wins/n if n else None, avg=mean(vals) if n else None,
                median=median(vals) if n else None, worst=min(vals, default=None),
                pf=gain/loss if loss else None, no_loss=bool(gain and not loss),
                pending=sum(r['status'] == 'pending' for r in rows),
                locked=sum(r['status'] == 'locked' for r in rows),
                missing=sum(r['status'] == 'missing' for r in rows))


def _rank(values):
    """同值取平均秩，含二元胜负的并列情况。"""
    result = [0.] * len(values)
    pos = 0
    for _, indices in groupby(sorted(range(len(values)), key=values.__getitem__), values.__getitem__):
        group = list(indices)
        rank = pos + (len(group) - 1) / 2
        for i in group:
            result[i] = rank
        pos += len(group)
    return result


def _rho(x, y):
    center = (len(x) - 1) / 2
    xx = [a - center for a in x]
    yy = [b - center for b in y]
    den = math.sqrt(sum(a*a for a in xx) * sum(b*b for b in yy))
    if not den:
        return None
    return max(-1., min(1., sum(a*b for a, b in zip(xx, yy)) / den))


def correlations(rows, factors):
    """逐个因子配对删除缺值，不将未知值当作 0。使用未经分箱的原始数值。"""
    out = []
    done = [r for r in rows if r['status'] == 'ok']
    for key, title in factors:
        data = [r for r in done if isinstance(r.get(key), (int, float)) and math.isfinite(r[key])]
        n = len(data)
        wr = profit = None
        if n >= 3:
            x = _rank([r[key] for r in data])
            wr = _rho(x, _rank([r['ret'] > 0 for r in data]))
            profit = _rho(x, _rank([r['ret'] for r in data]))
        out.append(dict(key=key, label=title, n=n, dates=len({r['date'] for r in data}),
                        win_rho=wr, ret_rho=profit))
    return out


def table(rows, dates, group, classify, pick, order=None):
    by_label = defaultdict(list)
    if group == 'date':
        for day in dates:
            by_label[day] = []
    for row in rows:
        by_label[classify(row)].append(row)
    if pick not in by_label:
        pick = '合计'
    keys = list(by_label)
    if order:
        keys.sort(key=lambda x: order.index(x) if x in order else len(order))
    summary = [stats(by_label[k], k) for k in keys]
    return summary, pick, rows if pick == '合计' else by_label[pick]


def settle(rows, horizon, root, now):
    signal_returns.evaluate(rows, horizon, root, now=now)
    return stats(rows, '合计')

