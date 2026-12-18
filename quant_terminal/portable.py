"""8799 便携运行时。只镜像界面偏好，不读取浏览器文件或其他站点的数据。"""
import hashlib
import json
import os
from pathlib import Path
import re
import threading

ROOT = Path(__file__).resolve().parents[1]
INSTANCE = hashlib.sha256(os.path.normcase(str(ROOT)).encode('utf-8')).hexdigest()[:20]
PREFS = ROOT / 'user_data' / 'preferences.json'
LOCK = threading.Lock()
NAMES = frozenset("""
bk_mini_split v2321 qt_ai_pos qt_ai_slot qt_auc_amt_side qt_auc_cd_side
qt_auc_et_side qt_auc_grade_amt_side qt_auc_ratio_side qt_auc_seal_side
qt_auc_sec_side qt_auc_turn_side qt_auc_vcol_side qt_board_flt qt_board_kind
qt_col_widths qt_hot_mode qt_idx_slot_v1 qt_idxcg_idx qt_idxcg_rng qt_idxlist_v1
qt_idxpair_v1 qt_kl_density qt_lines qt_lines_off qt_mh_tier_flt qt_mini_pf_page
qt_mini_prefetch qt_mtx_v1 qt_news_zoom qt_pool_src qt_qcy_on qt_rec_open
qt_scan_mode qt_snd qt_stk_density qt_theme qt_vis_ma qt_win_lock qt_yuntu_v1 qt_zt_flt
""".split())
DYNAMIC = r'^(?:qt_collapsed_[a-zA-Z0-9_-]{1,48}|bs\.w2\.slot\.[0-9]{1,2})$'

def validate(values, *, patch=False):
    if not isinstance(values, dict) or len(values) > 192:
        raise ValueError('invalid preferences')
    for k, v in values.items():
        if k not in NAMES and not re.fullmatch(DYNAMIC, k):
            raise ValueError('unknown preference')
        if not (patch and v is None) and (not isinstance(v, str) or len(v) > 24576):
            raise ValueError('invalid value')
    if len(json.dumps(values, ensure_ascii=False).encode('utf-8')) > 131072:
        raise ValueError('preferences too large')
    return values

def load():
    if not PREFS.exists():
        return {}
    return validate(json.loads(PREFS.read_text(encoding='utf-8')))

def update(delta):
    validate(delta, patch=True)
    with LOCK:
        old = load()
        values = dict(old)
        for name, value in delta.items():
            if value is None:
                values.pop(name, None)
            else:
                values[name] = value
        validate(values)
        if old == values and PREFS.exists():
            return
        PREFS.parent.mkdir(exist_ok=True)
        tmp = PREFS.with_suffix('.json.tmp')
        with tmp.open('w', encoding='utf-8', newline='\n') as f:
            json.dump(values, f, ensure_ascii=False, sort_keys=True, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, PREFS)

def handle(req, post=False):
    port = req.server.server_port
    host = req.headers.get('Host', '').lower()
    if (req.client_address[0] != '127.0.0.1' or
        host not in (f'127.0.0.1:{port}', f'localhost:{port}') or
        req.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin' or
        (post and (req.headers.get('Origin') != 'http://' + host or
                   req.headers.get_content_type() != 'application/json'))):
        return req.send_error(403)
    try:
        if post:
            size = int(req.headers.get('Content-Length', '0'))
            if not 0 < size <= 131072:
                return req.send_error(413)
            req.connection.settimeout(5)
            update(json.loads(req.rfile.read(size).decode('utf-8')))
            data = b'{"ok":true}'
        else:
            with LOCK:
                prefs = load()
            script = Path(__file__).with_name('preferences.js').read_bytes()
            args = json.dumps([prefs, sorted(NAMES), DYNAMIC], ensure_ascii=True)
            data = script + b'(...' + args.encode('ascii') + b');'
    except (ValueError, OSError, RecursionError):
        return req.send_error(422, 'Unable to read or save preferences')
    req.send_response(200)
    req.send_header('Content-Type', ('application/json' if post else 'application/javascript') + '; charset=utf-8')
    req.send_header('Cache-Control', 'no-store')
    req.send_header('Cross-Origin-Resource-Policy', 'same-origin')
    req.send_header('X-Content-Type-Options', 'nosniff')
    req.send_header('Content-Length', str(len(data)))
    req.end_headers()
    req.wfile.write(data)

