"""选股信号的离线收益。按市场日历定位 T+1 开盘与 T+N 收盘，不顺延停牌日。"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from math import isfinite
from pathlib import Path

if __package__:
    from .auction_scan import zt_price
    from .mcap import prefixed
else:
    from auction_scan import zt_price
    from mcap import prefixed

_CN = timezone(timedelta(hours=8))
_INDICES = ('SH000001', 'SZ399001', 'SH000300', 'SZ399006')


def _clock(now):
    now = now or datetime.now(_CN)
    return now.astimezone(_CN) if now.tzinfo else now


def _version(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 and isfinite(number) else None


@lru_cache(maxsize=16)
def _index_days(path, version):
    # 仅解析日期和收盘价，跳过表头、空行、非交易日及损坏的记录。
    days = set()
    with path.open('rb') as f:
        for line in f:
            fields = line.split(b',', 3)
            if len(fields) < 3 or not _positive(fields[2]):
                continue
            try:
                day = date.fromisoformat(fields[0].decode('ascii'))
            except ValueError:
                continue
            if day.weekday() < 5:
                days.add(day.isoformat())
    return days


def daily_dir(root):
    # 运行时与引擎使用同一可配置路径。显式传入的独立数据集不接触用户配置。
    if Path(root).resolve() == Path(__file__).resolve().parents[1]:
        from . import engine
        return Path(engine.KLINE_DIR)
    return Path(root) / 'kline_data' / 'daily'


def _sessions(root, now):
    folder = daily_dir(root).parent / 'index_daily'
    days = set()
    for symbol in _INDICES:
        path = folder / (symbol + '.csv')
        try:
            days.update(_index_days(path, _version(path)))
        except OSError:
            continue
    today = now.date().isoformat()
    closed = sorted(d for d in days if d < today)
    if today in days:
        if (now.hour, now.minute) >= (15, 6):
            closed.append(today)
        elif (now.hour, now.minute) >= (9, 30):
            return closed, today
    return closed, None


def calendar(root, now=None):
    """本地宽基指数的已收盘交易日并集，上海时间 15:06 后才确认当日。"""
    return _sessions(root, _clock(now))[0]


@lru_cache(maxsize=4096)
def _bars(path, version, dates):
    """逐个股只读覆盖所需日期的尾部，缓存命中的少数日期，日线重写后重新取价。"""
    wanted = {d.encode('ascii'): d for d in dates}
    earliest = min(wanted)
    window = 8192
    size = version[1]
    with path.open('rb') as f:
        while True:
            offset = max(0, size - window)
            f.seek(offset)
            if offset:
                f.readline()  # 可能从某行中间开始
            lines = f.read().splitlines()
            if not offset or (lines and lines[0][:10] <= earliest and len(lines[0]) >= 10):
                break
            window *= 2
    result = {}
    for line in lines:
        if line[:10] not in wanted:
            continue
        fields = line.split(b',', 6)
        if len(fields) < 6 or fields[0] not in wanted:
            continue
        # date,open,close,high,low,volume,总市值,流通市值,自由流通股本
        day = wanted[fields[0]]
        if _positive(fields[5]):
            result[day] = tuple(_positive(v) for v in fields[1:5])
    return result


def _settle(row, bars, live):
    first, last = row['entry_date'], row['exit_date']
    buy = bars.get(first)
    sell = bars.get(last) if last != live else None
    entry = row['entry'] = buy[0] if buy else None
    exit_px = row['exit'] = sell[1] if sell else None
    if first == live:
        return  # 盘中能展示已知开盘价，全天一字与否仍未确定
    if not entry:
        row['status'] = 'missing'
        return
    # 仅全日四价相同且达到该板块涨停价时排除。前收也取自同一份前复权日线。
    if all(p == entry for p in buy):
        signal = bars.get(row['date'])
        if not signal or not signal[1]:
            row['status'] = 'missing'
            return
        if abs(entry - zt_price(row['code'], signal[1])) <= 0.005:
            row['status'] = 'locked'
            return
    if not last or last == live:
        return
    if not exit_px:
        row['status'] = 'missing'
        return
    ret = (exit_px / entry - 1.0) * 100.0
    if isfinite(ret):
        row.update(ret=ret, status='ok')
    else:
        row['status'] = 'missing'


def evaluate(rows, horizon, root, now=None):
    """原地填入百分比收益与价格。仅 status=ok 进入胜率和平均收益的分母。"""
    if horizon not in (2, 3, 5, 10, 20) or not isinstance(horizon, int):
        raise ValueError('unsupported horizon')
    if not rows:
        return rows
    now = _clock(now)
    today = now.date().isoformat()
    days, live = _sessions(root, now)
    if live:
        days.append(live)
    positions = {d: i for i, d in enumerate(days)}
    by_code = defaultdict(list)
    for row in rows:
        row.update(entry_date=None, exit_date=None, entry=None, exit=None, ret=None, status='missing')
        day, code = row.get('date'), row.get('code')
        if not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit():
            continue
        if day == today and now.weekday() < 5 and (now.hour, now.minute) < (15, 6):
            row['status'] = 'pending'
            continue
        i = positions.get(day) if isinstance(day, str) else None
        if i is None:
            continue
        row['status'] = 'pending'
        if i + 1 >= len(days):
            continue
        row['entry_date'] = days[i + 1]
        if i + horizon < len(days):
            row['exit_date'] = days[i + horizon]
        by_code[code].append(row)

    daily = daily_dir(root)
    for code, signals in by_code.items():
        path = daily / (prefixed(code) + '.csv')
        dates = {r[k] for r in signals for k in ('date', 'entry_date', 'exit_date') if r[k]}
        try:
            bars = _bars(path, _version(path), tuple(sorted(dates)))
        except OSError:
            bars = {}
        for row in signals:
            _settle(row, bars, live)
    return rows
