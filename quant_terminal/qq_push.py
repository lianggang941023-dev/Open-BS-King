# -*- coding: utf-8 -*-
"""v2.473 (2026-12-14 用户 m39151): 「竞价转强」结果 → QQ 群推送 (经一阶 OneBot 网关/米团)
2026-12-18: 增加「竞价打板」结果推送; 两种模式各自跑完各推一条群消息。

推送口径 (2026-12-18 用户定案):
  · 竞价转强: 按竞价涨幅给推荐度 —— ≤5% ★★★★★ / ≤7%且>5% ★★★★ / >7% ★
    有票: 竞价转强今日结论：<简称>：竞价涨幅8.05%，昨VR5：3.66，推荐度★。...
    无票: 竞价转强今日结论：建议空仓。
  · 竞价打板: 只推 核心/强选/潜力/推荐 四档 (只认带 rating_v 的新评级)
    核心 ★★★★★ / 强选 ★★★★ / 潜力 ★★★ / 推荐 ★★
    有票: 竞价打板今日结论：<简称>（核心）：竞价涨幅2.57%，推荐度★★★★★。...
    无票: 竞价打板今日结论：暂无核心/强选/潜力/推荐档股票。
  · 是否推送、何时推送由 server 自动扫描路径决定 (手动选股不推送)。

配置: 同目录 qq_push.json (本机私有, 不进版本库/不同步开源版):
  {"enabled": true, "api": "http://127.0.0.1:3000", "token": "...", "group_id": 76133514}
  没这个文件 / enabled=false → 什么都不做 (开源版/别人机器上自然静默)。

发送: OneBot v11 HTTP  POST {api}/send_group_msg  Authorization: Bearer {token}
  body {"group_id": N, "message": "..."}
失败只回 (False, why) 绝不抛异常影响扫描主流程。

命令行自检:
  python -m quant_terminal.qq_push --dry             # 最新竞价转强归档 → 打印, 不发送
  python -m quant_terminal.qq_push --dry --auction   # 最新竞价打板归档 → 打印, 不发送
  python -m quant_terminal.qq_push --test            # 发一条测试消息到群
"""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(HERE, 'qq_push.json')

# 竞价转强 竞价涨幅分档 (用户 m39151 原文; 2026-12-18 改为推荐度星数):
#   ≤5% → ★★★★★ / ≤7% 且 >5% → ★★★★ / >7% → ★
ADVICE_HI = 7.0
ADVICE_MID = 5.0

STAR = '★'
# 竞价打板 新评级 (auction_scan.apply_priority → verdict_tx) → 推荐度星数
AUCTION_STARS = {'核心': 5, '强选': 4, '潜力': 3, '推荐': 2}


# ---------------------------------------------------------------- 配置
def load_cfg():
    """读 qq_push.json；不存在 / 没开 / 缺字段 → 返回 {} (静默不推送)"""
    try:
        with open(CFG_FILE, 'r', encoding='utf-8') as fh:
            cfg = json.load(fh) or {}
    except Exception:
        return {}
    if not cfg.get('enabled'):
        return {}
    if not cfg.get('group_id'):
        return {}
    return cfg


# ---------------------------------------------------------------- 格式化
def _num(x):
    try:
        v = float(x)
    except Exception:
        return None
    if v != v:          # NaN
        return None
    return v


def _fmt(v):
    """2 位小数去尾零: 8.05 → '8.05'; 8.00 → '8'"""
    return ('%.2f' % v).rstrip('0').rstrip('.')


def stars_for_gain(ap):
    """竞价转强 竞价涨幅 → 推荐度星数: ≤5% 5星 / >5%且≤7% 4星 / >7% 1星; 无效 0。"""
    ap = _num(ap)
    if ap is None:
        return 0
    if ap > ADVICE_HI:
        return 1
    if ap > ADVICE_MID:
        return 4
    return 5


def advice_for(ap):
    """竞价涨幅 → 推荐度文案 (2026-12-18 用户定案): 推荐度 + 星数。"""
    n = stars_for_gain(ap)
    return ('推荐度' + STAR * n) if n else '推荐度未知'


def build_message(rows):
    """rows = 竞价转强扫描结果行 (含 name / auct_pct / prev_vr5)

    按竞价涨幅降序 (与屏幕默认排序一致)；缺 auct_pct 的行跳过。
    一条都没有 → 竞价转强今日结论：建议空仓。
    """
    items = []
    for r in (rows or []):
        try:
            ap = _num(r.get('auct_pct'))
            if ap is None:
                continue
            name = str(r.get('name') or r.get('code') or '').strip()
            if not name:
                continue
            vr = _num(r.get('prev_vr5'))
            vs = ('昨VR5：' + _fmt(vr)) if vr is not None else '昨VR5：--'
            items.append((ap, '%s：竞价涨幅%s%%，%s，%s。' % (
                name, _fmt(ap), vs, advice_for(ap))))
        except Exception:
            continue
    if not items:
        return '竞价转强今日结论：建议空仓。'
    items.sort(key=lambda t: -t[0])
    return '竞价转强今日结论：' + ''.join(t[1] for t in items)


def auction_push_rows(rows):
    """竞价打板只推 核心/强选/潜力/推荐 四档 (2026-12-18 用户定案)。

    ★ 只认 auction_scan.apply_priority() 写入的新评级: verdict_tx∈四档 且 带 rating_v。
      缺 rating_v 的老缓存/老归档行 (旧 verdict_tx 五档口径, 如旧「推荐/备选」) 一律
      不推 —— 免得把旧档的「推荐」误当新四档的「推荐」。
    返回按 (星级降序, 竞价涨幅降序) 排好的 (stars, auct_pct, name) 元组列表; 只用于计数/组装。
    """
    items = []
    for r in (rows or []):
        try:
            if not isinstance(r, dict):
                continue
            grade = str(r.get('verdict_tx') or '')
            if grade not in AUCTION_STARS:
                continue
            if not r.get('rating_v'):
                continue
            ap = _num(r.get('auct_pct'))
            if ap is None:
                continue
            name = str(r.get('name') or r.get('code') or '').strip()
            if not name:
                continue
            items.append((AUCTION_STARS[grade], ap, name, grade))
        except Exception:
            continue
    items.sort(key=lambda t: (-t[0], -t[1]))
    return items


def build_auction_message(rows):
    """rows = 竞价打板扫描结果行 (name / auct_pct / verdict_tx / rating_v)。

    只推 核心/强选/潜力/推荐 四档, 每只带档位和星级 (核心★5 / 强选★4 / 潜力★3 / 推荐★2)。
    没有任何四档票 → 竞价打板今日结论：暂无核心/强选/潜力/推荐档股票。
    """
    items = auction_push_rows(rows)
    if not items:
        return '竞价打板今日结论：暂无核心/强选/潜力/推荐档股票。'
    return '竞价打板今日结论：' + ''.join(
        '%s（%s）：竞价涨幅%s%%，推荐度%s。' % (name, grade, _fmt(ap), STAR * stars)
        for stars, ap, name, grade in items)


# ---------------------------------------------------------------- 发送
def _post_json(url, payload, token, timeout=8):
    """POST JSON。**直连** (ProxyHandler({})) —— 本机 127.0.0.1 不走系统代理"""
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    req.add_header('Content-Type', 'application/json; charset=utf-8')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        body = r.read().decode('utf-8', 'replace')
    try:
        return json.loads(body)
    except Exception:
        return {'raw': body}


def send_group_text(text, cfg=None):
    """把 text 发到配置里的 QQ 群。返回 (ok, why)。绝不抛异常。"""
    cfg = cfg or load_cfg()
    if not cfg:
        return False, 'qq_push 未启用 (没有 qq_push.json 或 enabled=false)'
    api = str(cfg.get('api') or '').rstrip('/')
    if not api.startswith('http'):
        api = 'http://127.0.0.1:3000'
    try:
        gid = int(cfg.get('group_id'))
    except Exception:
        return False, 'qq_push.json 里 group_id 不是数字'
    token = str(cfg.get('token') or '')
    if not str(text or '').strip():
        return False, '消息为空, 不发'
    try:
        j = _post_json(api + '/send_group_msg',
                       {'group_id': gid, 'message': text}, token)
    except Exception as e:
        return False, '发送失败: %s' % e
    if isinstance(j, dict) and (j.get('status') == 'ok' or j.get('retcode') == 0):
        return True, 'ok'
    return False, '网关拒绝: %s' % str(j)[:200]


def push_auction2(rows):
    """竞价转强 → QQ 群 (单发一条)。返回 (ok, why, msg)。"""
    msg = build_message(rows)
    ok, why = send_group_text(msg)
    return ok, why, msg


def push_auction(rows):
    """竞价打板 → QQ 群 (单发一条, 只含核心/强选/潜力/推荐四档)。返回 (ok, why, msg)。"""
    msg = build_auction_message(rows)
    ok, why = send_group_text(msg)
    return ok, why, msg


# ---------------------------------------------------------------- 自检
def _load_latest_rows(kind='auction2'):
    """读最新归档的 rows (自检用): auction2→scan_auction2/, auction→scan/。"""
    try:
        if kind == 'auction':
            p = os.path.join(os.path.dirname(HERE), 'data_archive',
                             'scan', 'auction_latest.json')
        else:
            p = os.path.join(os.path.dirname(HERE), 'data_archive',
                             'scan_auction2', 'auction2_latest.json')
        with open(p, 'r', encoding='utf-8') as fh:
            d = json.load(fh) or {}
        return d.get('rows') or []
    except Exception:
        return []


if __name__ == '__main__':
    args = sys.argv[1:]
    if '--dry' in args:
        if '--auction' in args:
            rows = _load_latest_rows('auction')
            print(build_auction_message(rows))
        else:
            rows = _load_latest_rows('auction2')
            print(build_message(rows))
        print('--- 行数: %d ---' % len(rows))
    elif '--test' in args:
        print(send_group_text('竞价转强 推送测试 (v2.473)'))
    else:
        print('用法: python -m quant_terminal.qq_push --dry [--auction] | --test')
