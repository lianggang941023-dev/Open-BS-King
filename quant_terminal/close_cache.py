"""8799 盘后派生缓存。只保存可重建的结果，不作为原始日档。"""
import datetime as dt
import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parent.parent
K = ROOT / 'kline_data'
Q = ROOT / 'quant_terminal'
STORE = ROOT / 'data_archive' / 'views_2477'
_M = {}
_guard = threading.RLock()
_locks = [threading.RLock() for _ in range(37)]


def now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))


def lock(name):
    return _locks[sum(map(ord, name)) % len(_locks)]


def stat(p):
    try:
        s = os.stat(p)
        return (s.st_size, s.st_mtime_ns)
    except OSError:
        return (0, 0)


def read(p):
    try:
        with open(p, encoding='utf-8-sig') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def digest(data):
    return hashlib.blake2s(repr(data).encode(), digest_size=16).hexdigest()


def dirty():
    with _guard:
        _M.clear()


@lru_cache(4)
def _calendar(sig):
    return (read(K/'fuyao_cache'/'trading_days.json').get('days') or [])


def session():
    # 结算前不把盘中临时值当日终档。只查本地，不在读档时请求日历。
    n = now()
    day = n.date().isoformat()
    cal = _calendar(stat(K/'fuyao_cache'/'trading_days.json'))
    hm = n.hour*100+n.minute
    holiday = n.weekday() >= 5 or (cal and cal[0] <= day <= cal[-1] and day not in cal)
    if not holiday and 925 <= hm < 1535:
        return ''
    d = n.date() if hm >= 1535 and not holiday else n.date()-dt.timedelta(days=1)
    while d.weekday() >= 5 or (cal and cal[0] <= d.isoformat() <= cal[-1] and d.isoformat() not in cal):
        d -= dt.timedelta(days=1)
    return d.isoformat()


def daily_dir():
    try:
        from quant_terminal import engine as e
        return Path(e.KLINE_DIR)
    except Exception:
        return K/'daily'


def folder(p, check=False):
    # 一次按名称、纳秒时间和大小汇总全部文件。写入端主动失效，外部覆盖定期复核。
    p = Path(p)
    t = time.monotonic()
    mark = stat(p)
    with _guard:
        hit = _M.get(p)
        if not check and hit and hit[0] == mark and t-hit[1] < 90:
            return hit[2]
        try:
            rows = []
            with os.scandir(p) as files:
                for f in files:
                    if f.name.lower().endswith(('.csv','.json','.xlsx','.xls','.txt')):
                        st = f.stat()
                        rows.append((f.name,st.st_size,st.st_mtime_ns))
            v = (len(rows),digest(sorted(rows)))
        except OSError:
            v = (0, '')
        _M[p] = (mark,t,v)
        return v


def stamp(*groups, check=False):
    data = []
    for group in groups:
        if group == 'daily':
            d = daily_dir()
            v = (str(d),folder(d,check))
        elif group == 'index':
            v = stat(K/'index_daily'/'SH000001.csv')
        elif group == 'sector':
            v = (folder(K/'sector_index',check),folder(K/'ths_index',check))
        elif group == 'maps':
            v = tuple(stat(K/f) for f in ('industry_map.csv','concept_map.csv',
                        'industry_parent.csv','sub_to_ind.csv')) + (stat(Q/'concept_blocklist.txt'),)
        elif group == 'trend':
            from quant_terminal import engine as e, intraday
            v = (folder(Path(e.POOL_DIR),check),intraday.gen())
        else:
            raise ValueError(group)
        data.append((group,v))
    return digest(data)


def version(*groups,check=False):
    return session() + '-' + stamp(*groups,check=check)


def get(name,key):
    if not key:
        return None
    doc = read(STORE/(name+'.json'))
    return doc.get('payload') if doc.get('key') == key and doc.get('format') == 1 else None


def put(name,key,payload):
    if not key or not payload:
        return False
    tmp = None
    try:
        STORE.mkdir(exist_ok=True,parents=True)
        with tempfile.NamedTemporaryFile(mode='w',dir=STORE,encoding='utf-8',newline='',
                                         suffix='.tmp',delete=False) as f:
            tmp = f.name
            json.dump(dict(format=1,key=key,generated_at=now().isoformat(),payload=payload),
                      f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        os.replace(tmp,STORE/(name+'.json'))
        return True
    except (OSError,ValueError,TypeError) as ex:
        print('[views]',name,type(ex).__name__,str(ex)[:100])
        return False
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def index_date():
    try:
        with open(K/'index_daily'/'SH000001.csv','rb') as f:
            f.seek(max(0,f.seek(0,2)-512))
            return f.read().strip().splitlines()[-1][:10].decode('ascii')
    except (OSError,ValueError,IndexError):
        return ''


def valid_close(day):
    return bool(day and day == session() and index_date() == day)


def ui_version():
    return version('daily','index','maps','sector','trend')

