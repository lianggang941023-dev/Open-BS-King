# -*- coding: utf-8 -*-
"""竞价 09:25:30 静默探针 —— 只跑一遍拍卖竞价扫描, 结果写到独立目录, 绝不碰正式归档。

背景 (用户 m07309, 2026-11-27):
    竞价数据理论 09:25:01 就定死了。现有 09:27:20 那条任务是为了保险留的余量。
    用户想验证「09:25:30 跑」与「09:27:20 跑」结果是否完全一致 ——
    如果一致, 以后就能把时间提前, 给自己留更多二次筛选的时间。

设计铁律 (缺一不可):
    ① 绝不写 SCAN_STATE / scan_cache.json / data_archive/scan/ ——
       那三处是正式结果的唯一去处, 探针一碰就没法跟 09:27 那份对比了。
       本模块只调 auction_scan.scan() (它本身不写任何全局状态),
       然后自己把返回值落盘。
    ② 独立日志文件 logs/auction_probe_YYYYMMDD.log, 不追加到
       logs/auction_YYYYMMDD.log (否则两份日志混在一起, 事后没法拆)。
    ③ 独立输出目录 data_archive/scan_probe/, 文件名带 tag,
       同一天可以跑多个不同 tag 的探针。
    ④ 页面没开也要能跑 (用户要的是"后台静默", 不能依赖前端心跳)。
    ⑤ 一天同一 tag 只跑一次, 状态落 scan_probe/_state.json, 重启不重复。

对外只有三个函数:
    enabled()                  探针总开关 (靠 .enabled 哨兵文件)
    already_done(tag) / mark_done(tag)
    run_probe(tag='0925')      同步跑一次 (调用方自己起线程)
"""

import io
import json
import os
import time
import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE_DIR = os.path.join(BASE_DIR, 'data_archive', 'scan_probe')
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
ENABLE_FILE = os.path.join(PROBE_DIR, '.enabled')
STATE_FILE = os.path.join(PROBE_DIR, '_state.json')

PROBE_FMT = 1


def _ensure_dir():
    try:
        os.makedirs(PROBE_DIR, exist_ok=True)
    except OSError:
        pass


def enabled():
    """哨兵文件在 = 探针启用。删掉即彻底休眠, 代码留着不碍事。"""
    try:
        return os.path.isfile(ENABLE_FILE)
    except OSError:
        return False


def _read_state():
    try:
        with io.open(STATE_FILE, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_state(d):
    _ensure_dir()
    try:
        with io.open(STATE_FILE, 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=1))
        return True
    except Exception:
        return False


def already_done(tag='0925'):
    """当天这个 tag 是否已经跑过"""
    today = datetime.datetime.now().strftime('%Y-%m-%d')
    return _read_state().get(str(tag)) == today


def mark_done(tag='0925'):
    """先记账再跑 —— 宁可这一天漏跑, 也不能因为异常/重启跑两遍
    (跑两遍会连打两次腾讯快照, 且第二份 JSON 覆盖第一份, 没意义)。"""
    d = _read_state()
    d[str(tag)] = datetime.datetime.now().strftime('%Y-%m-%d')
    return _write_state(d)


ALIVE_FILE = os.path.join(PROBE_DIR, '_alive.json')
_ALIVE_LAST = [0.0]


def mark_alive(force=False):
    """守护线程心跳 —— 服务是 pythonw 起的, print 全丢, 靠这个文件确认线程在跑。
    每分钟最多写一次 (force=True 立即写), 避免 5 秒轮询变成磁盘抖动。"""
    try:
        t = time.time()
        if not force and t - _ALIVE_LAST[0] < 60.0:
            return False
        _ALIVE_LAST[0] = t
        _ensure_dir()
        with io.open(ALIVE_FILE, 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps({
                'at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'ts': round(t, 1),
                'enabled': enabled(),
                'done_0925': _read_state().get('0925') or '',
                'pid': os.getpid(),
            }, ensure_ascii=False, indent=1))
        return True
    except Exception:
        return False


def _probe_logger(path):
    """给 auction_scan.scan(log=...) 用的最小 logger。
    只需要: 可调用(单字符串参数) / .path / .set_date(ds)。
    写 UTF-8 + 立刻 flush, 服务是 pythonw 起的, 不 flush 会丢。"""
    st = {'path': path}

    def _w(msg):
        try:
            line = msg if isinstance(msg, str) else str(msg)
            if not line.endswith('\n'):
                line += '\n'
            with io.open(st['path'], 'a', encoding='utf-8', newline='\n') as f:
                f.write(line)
                f.flush()
        except Exception:
            pass
        try:
            print(line, end='')
        except Exception:
            pass

    def _set_date(ds):
        try:
            p = os.path.join(LOG_DIR, 'auction_probe_%s.log' % str(ds).replace('-', ''))
            st['path'] = p
        except Exception:
            pass

    _w.set_date = _set_date
    try:
        _w.path = st['path']
    except Exception:
        pass
    return _w


def _code_of(x):
    try:
        return (x or {}).get('code') or ''
    except Exception:
        return ''


def run_probe(tag='0925'):
    """同步跑一次竞价扫描并落盘。返回 {'ok','path','n','elapsed','error'}。

    调用方负责起线程 (scan 要拉 3000 只票的快照, 阻塞 20~60 秒)。
    """
    _ensure_dir()
    t0 = time.time()
    at = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    ymd = datetime.datetime.now().strftime('%Y%m%d')
    out_path = os.path.join(PROBE_DIR, 'probe_%s_%s.json' % (ymd, str(tag)))
    log_path = os.path.join(LOG_DIR, 'auction_probe_%s.log' % ymd)

    rec = {
        'fmt': PROBE_FMT,
        'tag': str(tag),
        'at': at,
        'ok': False,
        'error': '',
        'elapsed': 0.0,
    }

    try:
        import auction_scan as A
    except Exception:
        # 兜底: 若 quant_terminal 目录不在 sys.path (取决于启动路径/已 import 的模块
        # 有没把 HERE 塞进去), 走包内相对导入。
        try:
            from quant_terminal import auction_scan as A
        except Exception as e:
            rec['error'] = 'import auction_scan 失败: %s' % e
            rec['elapsed'] = round(time.time() - t0, 2)
            _dump(out_path, rec)
            return {'ok': False, 'path': out_path, 'n': 0,
                    'elapsed': rec['elapsed'], 'error': rec['error']}

    lg = _probe_logger(log_path)
    lg('[探针] ===== 09:25 静默探针 tag=%s 开始于 %s =====' % (str(tag), at))

    try:
        res = A.scan(log=lg)
    except Exception as e:
        import traceback
        try:
            lg('[探针] ✗ scan() 抛异常: %s' % e)
            lg(traceback.format_exc())
        except Exception:
            pass
        rec['error'] = '%s: %s' % (type(e).__name__, e)
        rec['elapsed'] = round(time.time() - t0, 2)
        _dump(out_path, rec)
        return {'ok': False, 'path': out_path, 'n': 0,
                'elapsed': rec['elapsed'], 'error': rec['error']}

    if not isinstance(res, dict):
        res = {}

    # ★ 只挑出「会随时间变」的字段单独标注, 其余原样存 ——
    #   对比脚本要靠这个清单把必然不同的字段排除掉。
    vol_keys = ['elapsed', 'stages', 'log_path', 'ts', 'at', 'ref_elapsed', 'now']

    rec.update({
        'ok': bool(res.get('ok')),
        'date': res.get('date') or '',
        'mode': res.get('mode') or '',
        'auct_src': res.get('auct_src') or '',
        'index_pct': res.get('index_pct'),
        'half': res.get('half'),
        'buy': res.get('buy'),
        'note': res.get('note') or '',
        'n_exec': res.get('n_exec'),
        'n_watch': res.get('n_watch'),
        'n_no': res.get('n_no'),
        'n_sample': res.get('n_sample'),
        'n_snapshot': res.get('n_snapshot'),
        'n_main_board': res.get('n_main_board'),
        'n_refs': res.get('n_refs'),
        'warn': res.get('warn') or '',
        'auction_window': res.get('auction_window'),
        'main_code': _code_of(res.get('main')),
        'alt_code': _code_of(res.get('alt')),
        'alt2_code': _code_of(res.get('alt2')),
        'stages': res.get('stages') or {},
        'log_path': res.get('log_path') or '',
        'volatile_keys': vol_keys,
        'res_keys': sorted([k for k in res.keys()]),
        'sample': res.get('sample') or [],
        'refs': res.get('refs') or [],
    })
    rec['elapsed'] = round(time.time() - t0, 2)

    try:
        lg('[探针] 完成: mode=%s auct_src=%s sample=%s refs=%s index=%s half=%s buy=%s 用时 %.1fs'
           % (rec['mode'], rec['auct_src'], rec['n_sample'], rec['n_refs'],
              rec['index_pct'], rec['half'], rec['buy'], rec['elapsed']))
    except Exception:
        pass

    _dump(out_path, rec)
    return {'ok': rec['ok'], 'path': out_path, 'n': len(rec['sample']),
            'elapsed': rec['elapsed'], 'error': ''}


def _dump(path, rec):
    try:
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(rec, ensure_ascii=False, indent=1, default=str))
        return True
    except Exception as e:
        try:
            print('[探针] 写盘失败 %s: %s' % (path, e))
        except Exception:
            pass
        return False


if __name__ == '__main__':
    # 手动跑 (调试用): python -m quant_terminal.auction_probe 0925
    import sys
    tg = sys.argv[1] if len(sys.argv) > 1 else 'manual'
    r = run_probe(tg)
    print(json.dumps(r, ensure_ascii=False, indent=1))
