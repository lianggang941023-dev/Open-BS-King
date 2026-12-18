# -*- coding: utf-8 -*-
"""转强预判 · 从独立日档取名单，按同一份本地日线的前复权价格计算。"""
import datetime
import math
import os
from collections import defaultdict

if __package__:
    from . import archive, auction_scan as A
else:
    import archive
    import auction_scan as A


def _calendar(span):
    # 本地指数日线只用于辨认下一市场交易日，防止个股停牌时把复牌日当次日。
    root = os.path.join(os.path.dirname(os.path.normpath(A.kline_dir())), 'index_daily')
    days = set()
    for fn in ('SH000001.csv', 'SZ399001.csv'):
        for b in A.read_csv_tail(os.path.join(root, fn), max(90, span+5)):
            if b.get('close', 0) > 0:
                days.add(b['date'])
    days = sorted(days)
    return dict(zip(days, days[1:]))


def _next_session(day, calendar):
    if day in calendar:
        return calendar[day]
    # 没有可用交易日历时，只认可紧接的工作日。长假后等待指数日线补全。
    d = datetime.date.fromisoformat(day) + datetime.timedelta(days=1)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    return d.isoformat()


_BY_CODE={}
def _records():
    days, picks = set(), defaultdict(dict)
    for item in archive.list_scans('w2spre', limit=100000, scan_dir=archive.W2SPRE_DIR):
        doc = archive.load_scan(item['file'], scan_dir=archive.W2SPRE_DIR)
        if not isinstance(doc, dict) or doc.get('mode') != 'w2spre':
            continue
        try:
            day = datetime.datetime.strptime(str(doc['trade_date']), '%Y%m%d').date().isoformat()
        except (KeyError, ValueError):
            continue
        if day in days or not isinstance(doc.get('rows'), list):
            continue
        days.add(day)  # 清单按修改时间逆序，同日重扫只用最新一份，含空档
        for row in doc['rows']:
            if not isinstance(row, dict):
                continue
            code = str(row.get('code', ''))
            if len(code) == 6 and code.isdigit() and A.is_main_board(code):
                picks[code][day] = row
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    today = now.date().isoformat()
    def price(bar, key):
        if not bar or (key == 'close' and bar['date'] == today and now.hour < 15):
            return None
        try:
            p = float(bar.get(key) or 0)
        except (ValueError, TypeError):
            return None
        return p if p and p > 0 and math.isfinite(p) else None

    calendar = _calendar((now.date()-datetime.date.fromisoformat(min(days))).days) if days else {}
    records = []
    for code, dates in picks.items():
        path = os.path.join(A.kline_dir(), ('SH' if code[0] == '6' else 'SZ') + code + '.csv')
        # 按最早档的自然日跨度取尾部，不把三个月前的入选记录截掉。
        span = (now.date() - datetime.date.fromisoformat(min(dates))).days
        # 归档变化只补受影响代码。已兑现条目的金额、涨幅等仍按原公式计算。
        sig=(_cc.stat(path),path,min(dates))
        cached=_BY_CODE.get(code)
        if cached and cached[0]==sig:
            bars=cached[1]
        else:
            bars=A.read_csv_tail(path,max(90,span+5))
            if bars:
                _BY_CODE[code]=(sig,bars)
        index = {b['date']: i for i, b in enumerate(bars)}
        for day, row in dates.items():
            i = index.get(day)
            seq = bars[i:i+3] if i is not None else []
            buy = price(seq[0], 'close') if seq else None
            # 无 T 日线仍保留原始记录，不用两套复权口径拼出收益。
            if not seq and (day < today or (day == today and now.hour >= 15)):
                buy = price({'date': day, 'close': row.get('close') or row.get('price')}, 'close')
            c1 = price(seq[1], 'close') if len(seq)>1 else None
            o2 = price(seq[2], 'open') if len(seq)>2 else None
            # 原盈亏按原有序列保留。新标签要求时间严格相邻、收盘已确定且当日有量。
            signal = None
            next_day = _next_session(day, calendar)
            t_open = price(seq[0], 'open') if seq else None
            o1 = price(seq[1], 'open') if len(seq)>1 and seq[1]['date']==next_day else None
            if (row.get('w2_closed') is not False and t_open and o1 and c1 and
                    next_day <= today and seq[1].get('vol', 0)>0):
                signal = int(c1 > o1 and c1 >= t_open)
            # 战绩窗口使用市场日历，停牌时不顺延；旧接口收益字段保持兼容。
            day2 = _next_session(next_day, calendar)
            by_date = {b['date']: b for b in seq}
            def trade_price(date, key):
                bar = by_date.get(date)
                if not bar or date > today or bar.get('vol', 0) <= 0:
                    return None
                return price(bar,key)
            x1, x2 = trade_price(next_day,'close'), trade_price(day2,'open')
            factors = row.get('w2_factors') or {}
            records.append(dict(code=code, name=row.get('name') or code, date=day,
                                buy=buy, close1=c1, open2=o2, strict_close=x1, strict_open=x2,
                                vr5=factors.get('vr5',row.get('vr5')),
                                repair=factors.get('repair'), zt_age=factors.get('zt_age'),
                                pct=factors.get('pct',row.get('change_pct')),
                                cap_f=factors.get('cap_f',row.get('cap_f')),
                                repair_hit=signal, open1=o1, t_open=t_open,
                                day1=next_day if o1 else None,
                                w2_schema=row.get('w2_schema'), w2_closed=row.get('w2_closed'),
                                w2_factors=row.get('w2_factors'),
                                r1c=(c1-buy)/buy*100 if buy and c1 else None,
                                r2o=(o2-buy)/buy*100 if buy and o2 else None))
    records.sort(key=lambda r: r['code'])
    records.sort(key=lambda r: r['date'], reverse=True)
    return records, sorted(days)


def _stat(rows, field):
    values = [r[field] for r in rows if r[field] is not None]
    n = len(values)
    wins = sum(v > 0 for v in values)
    return dict(n=n, wins=wins, win=round(100*wins/n, 2) if n else None,
                avg=round(sum(values)/n, 2) if n else None)


from quant_terminal import close_cache as _cc

def _record_key():
    return _cc.digest(('hist3100',_cc.stamp('daily','index'), _cc.stat(_cc.K/'index_daily'/'SZ399001.csv'), _cc.folder(archive.W2SPRE_DIR,True),
                       str(_cc.now().date()), _cc.now().hour>=15))

def stats(want_rows=True, report=None):
    with _cc.lock('history_w2spre'):
        key = _record_key()
        hit = _cc.get('history_w2spre',key)
        if hit and 'days' in hit and isinstance(hit.get('rows'),list):
            rows,days=hit['rows'],hit['days']
        else:
            rows,days=_records()
            if days and key==_record_key():
                _cc.put('history_w2spre',key,dict(days=days,rows=rows))
    if report is not None:
        from quant_terminal.auction_hist import prediction_stats
        records = []
        for r in rows:
            price = r['buy']
            c1, o2 = r['strict_close'], r['strict_open']
            valid = price and r.get('w2_closed') is not False
            records.append({**{k:r.get(k) for k in ('date','code','name','buy','repair_hit','vr5','repair','pct','zt_age','cap_f','w2_closed')},
                            'r1c':(c1-price)/price*100 if valid and c1 else None,
                            'r2o':(o2-price)/price*100 if valid and o2 else None})
        return prediction_stats(report, records, days)
    days = len(days)
    total = dict(n=len(rows), c1=_stat(rows, 'r1c'), o2=_stat(rows, 'r2o'))
    valid = [r['repair_hit'] for r in rows if r['repair_hit'] is not None]
    repair = dict(n=len(valid), hits=sum(valid),
                  rate=round(100*sum(valid)/len(valid), 2) if valid else None)
    return dict(ok=True, days=days, total=total, repair=repair, rows=rows if want_rows else [])
