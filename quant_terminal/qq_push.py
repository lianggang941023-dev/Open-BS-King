# -*- coding: utf-8 -*-
"""v2.473 (2026-12-14 用户 m39151): 「竞价转强」结果 → QQ 群推送 (经一阶 OneBot 网关/米团)

用户定案 (m39151):
  · 每个交易日 09:25:30 自动跑「竞价转强」, 跑完后把列表里的票发到 QQ 群
  · 竞价涨幅 >7% → 建议观望 / ≤7% 且 >5% → 轻仓参与 / ≤5% → 推荐买进
  · 有票: 竞价转强今日结论：<简称>：竞价涨幅8.05%，昨VR5：3.66，建议观望。...
  · 无票: 竞价转强今日结论：建议空仓。

配置: 同目录 qq_push.json (本机私有, 不进版本库/不同步开源版):
  {"enabled": true, "api": "http://127.0.0.1:3000", "token": "...", "group_id": 76133514}
  没这个文件 / enabled=false → 什么都不做 (开源版/别人机器上自然静默)。

发送: OneBot v11 HTTP  POST {api}/send_group_msg  Authorization: Bearer {token}
  body {"group_id": N, "message": "..."}
失败只回 (False, why) 绝不抛异常影响扫描主流程。

命令行自检:
  python -m quant_terminal.qq_push --dry   # 用今天最新归档拼一条消息打印, 不发送
  python -m quant_terminal.qq_push --test  # 发一条测试消息到群
"""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_FILE = os.path.join(HERE, 'qq_push.json')

# 竞价涨幅分档 (用户 m39151 原文)
ADVICE_HI = 7.0     # >7% 建议观望
ADVICE_MID = 5.0    # ≤7% 且 >5% 轻仓参与  /  ≤5% 推荐买进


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


def advice_for(ap):
    """竞价涨幅 → 结论 (用户 m39151): >7% 建议观望 / >5% 轻仓参与 / ≤5% 推荐买进"""
    ap = _num(ap)
    if ap is None:
        return '建议观望'
    if ap > ADVICE_HI:
        return '建议观望'
    if ap > ADVICE_MID:
        return '轻仓参与'
    return '推荐买进'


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
    """竞价转强 → QQ 群。返回 (ok, why, msg)。"""
    msg = build_message(rows)
    ok, why = send_group_text(msg)
    return ok, why, msg


# ---------------------------------------------------------------- 自检
def _load_latest_rows():
    """读 data_archive/scan_auction2/auction2_latest.json 的 rows (自检用)"""
    try:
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
        rows = _load_latest_rows()
        print(build_message(rows))
        print('--- 行数: %d ---' % len(rows))
    elif '--test' in args:
        print(send_group_text('竞价转强 推送测试 (v2.473)'))
    else:
        print('用法: python -m quant_terminal.qq_push --dry | --test')
