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
    with _daily_lock:
        _daily_state.pop('mark',None)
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
    if not holiday and 915 <= hm < 1535:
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
        if not check and hit and hit[0] == mark and t-hit[1] < 3:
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
        if group in ('daily','bars'):
            v = daily_manifest(check)[group]
        elif group == 'index':
            v = content(K/'index_daily'/'SH000001.csv')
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


# 日期只是结算边界。逐文件保存内容摘要，市值补列不影响量价计算。
# 目录换名或文件替换立即复核，外部原地写入最多隔 3 秒复核一次。
_daily_lock = threading.RLock()
_daily_state = {}


def _bar_hash(raw):
    h = hashlib.sha256()
    for line in raw.splitlines()[1:]:
        h.update(b','.join(line.split(b',', 6)[:6]) + b'\n')
    return h.hexdigest()[:32]


def daily_manifest(check=False):
    global _daily_state
    path = daily_dir()
    with _daily_lock:
        mark = (str(path), stat(path))
        cached = _daily_state
        if not check and cached.get('mark') == mark and time.monotonic()-cached['at'] < 3:
            return cached
        prev = cached.get('files') if cached.get('path') == str(path) else None
        if not prev:
            prev = get('daily_manifest', str(path)) or {}
        files = {}
        try:
            with os.scandir(path) as entries:
                for f in entries:
                    if not f.name.lower().endswith('.csv'):
                        continue
                    s = f.stat()
                    k = [s.st_size, s.st_mtime_ns]
                    entry = prev.get(f.name) if isinstance(prev,dict) else None
                    if not isinstance(entry,list) or len(entry)!=4 or entry[:2]!=k:
                        raw = Path(f.path).read_bytes()
                        if tuple(k) != stat(f.path):
                            raise OSError('日线正在写入')
                        entry = k + [hashlib.sha256(raw).hexdigest()[:32], _bar_hash(raw)]
                    files[f.name] = entry
            if mark[1] != stat(path):
                raise OSError('日线目录变化')
        except OSError:
            # 读写冲突的批次不可能通过落盘前的二次校验
            nonce = str(time.monotonic_ns())
            return dict(files={}, daily=nonce, bars=nonce)
        if files == prev and cached.get('files') is prev:
            cached.update(mark=mark,at=time.monotonic())
            return cached
        if files and files != prev:
            put('daily_manifest', str(path), files)
        keys = sorted(files)
        data = dict(path=str(path), files=files, mark=mark, at=time.monotonic())
        for group,i in [('daily',2),('bars',3)]:
            data[group] = digest((str(path),[(k,files[k][i]) for k in keys]))
        _daily_state = data
        return data


def file_keys():
    return {k:v[2] for k,v in daily_manifest()['files'].items()}


def trend_version(parent=False):
    from quant_terminal import intraday
    if parent:
        return session() + '-' + digest((stamp('bars','index','maps','sector'),intraday.gen()))
    return version('bars','index','maps','sector','trend')


def pool_key(day):
    if not day:
        return ''
    files = [(p.name,content(p)) for p in sorted(
        (K/'fuyao_cache').glob('pool_*_'+day.replace('-','')+'.json'))]
    empty = [content(STORE/('empty_limit-'+kind+'-pool.json')) for kind in ('up','down','break')]
    return digest((files,empty))


@lru_cache(128)
def _content(path, mark):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:32]


def content(path):
    try:
        return _content(Path(path),stat(path))
    except OSError:
        return ''


def settled_file(path, day, cutoff=1535):
    # 只复用采集时刻在指定交易日最终发布时间之后的文件。
    try:
        t = dt.datetime.fromtimestamp(os.path.getmtime(path),now().tzinfo)
        return bool(day and t <= now() and
                    (t.date().isoformat(),t.hour*100+t.minute) >= (day,cutoff))
    except (OSError,ValueError):
        return False

def previous(name):
    # 只供逐文件匹配，不能直接把上一个批次当作有效整表。
    doc = read(STORE/(name+'.json'))
    payload = doc.get('payload')
    return payload if doc.get('format')==1 and isinstance(payload,dict) else {}
