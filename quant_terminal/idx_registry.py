# -*- coding: utf-8 -*-
"""指数登记表 —— **全仓唯一一份**（v2.360，2026-11-21 用户 m38439/m38512）

为什么要有这个文件
------------------
在这之前，指数代码在至少六处各写一份：engine.INDEX_DAILY_CODES、
engine.MarketSentiment.INDEX_MAP、engine.MarketSentiment.fetch() 里的 codes 列表、
server.INDEX_CODES、server.INDEX_NAMES、terminal.html 的 IDX_NAMES / idxNames / MTX_IDX。
用户 m38439 要求「顶栏沪深300、中证500 两格可以右键换成别的指数」后，再加一份就是七处，
改一个漏一个会静默出错（顶栏显示的是旧指数 / 点进去 K 线画的是别人）。所以抽成这里。

用户 m38512 的五条拍板（照抄，别再自行发挥）
--------------------------------------------
1. 中证2000（932000）三边都取不到日K/分时 ⇒ 候选里换成「中证全指」sh000985。
2. **只有沪深300(sh000300) 和 中证500(sz399905) 这两格可换**，其余五格是最常用指数，
   不许换掉。
3. 交互是**原位替换**：右键沪深300 → 候选 → 点「同花顺全A」→ 该格变成全A；
   再右键全A → 候选里含沪深300 → 点回即还原。
4. 选择要**记住**（前端 localStorage，键 qt_idx_slot_v1）。
5. 「拉取指数的时候也要增加这些指数，不管它是否在主页显示」—— 即所有候选指数都要
   参与盘中实时刷新与盘后存档，和其它指数完全一致的节奏（见 BAR_CODES）。

来源（src）决定怎么取数，两条通路彼此不通，别混
------------------------------------------------
- 'tencent'：腾讯 fqkline。7 大 + 上证50/中证1000/中证全指/中证红利 都走这条。
- 'ths'    ：同花顺网页自编指数（48_ 前缀）。**只有同花顺全A 883957** ——
             腾讯/新浪/东财都没有它，fuyao 只有实时快照没有历史。
- 'em'     ：东财（v2.367 起）。**只给 5 只沪深300ETF 用** —— ETF 不是指数，
             腾讯/同花顺的指数接口一律取不到，只有东财 stock/kline + stock/get 有。
             实际取数在 etf_src.py（那边也是『全仓唯一一份』：代码/短名/东财 secid）。
- 'sector' ：同花顺板块指数（v2.454 起）。**只有 881157 证券** ——
             它的日K在 kline_data/sector_index/TI881157.csv（sector_kline.read_kline 读），
             而 engine._idx_fpath() 会 .upper() 走 index_daily/ 6 列路径 ⇒ 两边物理不通，
             必须单独开一条通路。实时价走 sector_kline.snapshot_indexes(['881157.TI'])。
             🔴 **它不进 BAR_CODES** —— BAR_CODES 会被 fetch_sina() / index_daily 落盘 /
             _index_guard_loop 当成「普通指数」处理，881157 去了只有 6 位数字、
             会被拼成垃圾 sina 代码。顶栏那格要它走指数通路，靠 SECTOR_CODES 单独判。
"""

# 单一登记表：code -> {'name': 顶栏全名, 'short': 短名, 'src': 取数通路}
ALL = {
    # ── 七格默认（其中 sh000300 / sz399905 可被替换）────────────────────
    'sh000001': {'name': '上证指数', 'short': '上证', 'src': 'tencent'},
    'sz399001': {'name': '深证成指', 'short': '深证成指', 'src': 'tencent'},
    'sz399006': {'name': '创业板指', 'short': '创业板指', 'src': 'tencent'},
    'sh000680': {'name': '科创综指', 'short': '科创综指', 'src': 'tencent'},
    'sh000688': {'name': '科创50', 'short': '科创50', 'src': 'tencent'},
    'sh000300': {'name': '沪深300', 'short': '沪深300', 'src': 'tencent'},
    'sz399905': {'name': '中证500', 'short': '中证500', 'src': 'tencent'},

    # ── 可换进那两格的候选（也全部参与实时刷新 + 盘后存档）───────────────
    # 用户点名要的；2018-05-17 起 2067 根，唯一源 = 同花顺网页接口
    '883957':   {'name': '同花顺全A', 'short': '同花顺全A', 'src': 'ths'},
    'sh000852': {'name': '中证1000', 'short': '中证1000', 'src': 'tencent'},
    'sh000985': {'name': '中证全指', 'short': '中证全指', 'src': 'tencent'},   # 换掉拿不到的中证2000
    'sh000016': {'name': '上证50', 'short': '上证50', 'src': 'tencent'},

    # ── 特色指标的分母。不在顶栏，但要和别的一样被刷新/存档 ───────────────
    # ── 特色指标的分母。不在顶栏，但要和别的一样被刷新/存档 ───────────────
    'sh000922': {'name': '中证红利', 'short': '中证红利', 'src': 'tencent'},

    # ── v2.367 (用户 m40047)：5 只沪深300ETF，进「指数一览」+ 做特色指标分子的成分 ──
    #   为什么 src 单独开一条 'em'：ETF 不是指数，腾讯/同花顺的指数接口都取不到，
    #   只有东财 stock/kline + stock/get 能拿到（见 etf_src.py 的模块说明）。
    #   **名称必须用去重后的短名** —— 用户原话「ETF 的名称比较长，需要简化一下前端显示
    #   就叫300华泰，300易方，300华夏，300嘉实，300天弘」。
    'sh510300': {'name': '沪深300ETF华泰柏瑞', 'short': '300华泰', 'src': 'em'},
    'sh510310': {'name': '沪深300ETF易方达', 'short': '300易方', 'src': 'em'},
    'sh510330': {'name': '沪深300ETF华夏', 'short': '300华夏', 'src': 'em'},
    'sz159919': {'name': '沪深300ETF嘉实', 'short': '300嘉实', 'src': 'em'},
    'sh515330': {'name': '沪深300ETF天弘', 'short': '300天弘', 'src': 'em'},

    # ── v2.409 (用户 m11025): 14 个海外指数。src 单独开一条 'overseas' ──
    #   为什么单独一条通路: 代码是带点前缀(us.DJI / hk.HSI ...), 6 位数字那套
    #   源(腾讯/新浪A股/同花顺/东财ETF)一个都取不到。取数与分时全在
    #   overseas_index.py 里(那边也是「全仓唯一一份」: 代码/短名/源符号/东财 secid)。
    #   🔴 纳指综合 us.ixic 的分时借用东财 100.NDX —— 实测那个 secid 的数值
    #   与新浪 gb_$ixic(纳斯达克综合)完全一致, 真正的纳指100 东财没有分时。
    'us.dji': {'name': '道琼斯', 'short': '道指', 'src': 'overseas'},
    'us.ixic': {'name': '纳斯达克', 'short': '纳指', 'src': 'overseas'},
    'us.ndx': {'name': '纳斯达克100', 'short': '纳100', 'src': 'overseas'},
    'us.inx': {'name': '标普500', 'short': '标普', 'src': 'overseas'},
    'hk.hsi': {'name': '恒生指数', 'short': '恒生', 'src': 'overseas'},
    'jp.n225': {'name': '日经225', 'short': '日经', 'src': 'overseas'},
    'kr.ks11': {'name': '韩国KOSPI', 'short': '韩国', 'src': 'overseas'},
    'tw.twii': {'name': '台湾加权', 'short': '台湾', 'src': 'overseas'},
    'au.as51': {'name': '澳大利亚标普200', 'short': '澳洲', 'src': 'overseas'},
    'uk.ftse': {'name': '英国富时100', 'short': '富时100', 'src': 'overseas'},
    'de.gdaxi': {'name': '德国DAX30', 'short': '德国', 'src': 'overseas'},
    'fr.fchi': {'name': '法国CAC40', 'short': '法国', 'src': 'overseas'},
    'in.sensex': {'name': '印度孟买SENSEX', 'short': '印度', 'src': 'overseas'},
    'sg.cn00y': {'name': '富时中国A50期货', 'short': 'A50', 'src': 'overseas'},

    # ── v2.454 (用户 m26227): 证券 —— 顶栏后两格的右键候选 ─────────────────
    #   用户原话「给顶部指数栏后两个指数的右键备选指数菜单增加"证券"，口径暂时用你说的D来定
    #   （后面可能会改）……当满足条件的时候，"证券"二字变成"券商启动"并渲染成彩色」。
    #   🔴 为什么 src 单独开一条 'sector'（而不是塞进 'ths'）:
    #     · 它的日K在 kline_data/sector_index/TI881157.csv（8 列, sector_kline.read_kline 读），
    #       而 engine._idx_fpath() 会 .upper() 走 index_daily/ 的 6 列路径 —— 物理上不通；
    #     · 分时走 sector_minute('881157')（实测通: 241 点, pre=1276.316），
    #       与 ths_index.minute('883957') 是两个模块；
    #     · 实时快照必须带 .TI 后缀 —— 实测 snapshot_indexes(['881157']) 报
    #       `同花顺错误 code=1002: Invalid parameter format: thscodes`，
    #       snapshot_indexes(['881157.TI']) 才返 {close,open,high,low,prev,pct,volume,turnover,ts}。
    #   🔴 **它不进 BAR_CODES**（见下方 BAR_CODES 的说明）—— 进了就会被 fetch_sina() /
    #      index_daily 落盘 / _index_guard_loop 当普通指数处理，只有 6 位数字的 881157
    #      会被拼成垃圾 sina 代码。顶栏那格要它走指数通路，靠 SECTOR_CODES 单独判。
    '881157':   {'name': '证券', 'short': '证券', 'src': 'sector'},
}

# v2.367: ETF 子集（顺序 = 特色指标分子的固定顺序，别随手调）
ETF_CODES = ('sh510300', 'sh510310', 'sh510330', 'sz159919', 'sh515330')

# 顶栏七格的固定顺序（用户 m2xx 定的七格，不许随登记表顺序变）
TOP7 = ('sh000001', 'sz399001', 'sz399006', 'sh000680', 'sh000688',
        'sh000300', 'sz399905')

# 哪两格可以右键换、能换成什么（用户 m38512 第 2 条：只有这两格）
SLOTS = {
    # v2.363 (用户 m39345): 中证红利 sh000922 也进候选 —— 它是「特色指标」的分母，
    #   用户要能在顶栏直接看它。放在最后一位，保持原有六项顺序不动。
    # v2.412 (用户 m12024): 再加 4 个海外指数 —— 道指 / 纳指 / 日经 / 韩国。
    #   用户要求: 换到顶栏后, 在**对应市场盘中时段**也要自动刷新
    #   (A 股收盘后 /api/sentiment 不再轮询, 所以另开了一条只补海外价的轻量定时器,
    #    见 terminal.html 的 idxOvsTick)。原有七项顺序一个不动, 新增的接在最后。
    # v2.454 (用户 m26227): 再加 881157 证券 —— 用户原话「给顶部指数栏后两个指数的
    #   右键备选指数菜单增加"证券"」。同样接在最后，原有各项顺序一个不动。
    #   触发「券商启动」的口径 D（涨幅≥2% 且 量比≥2.0，分母=前10个交易日均量）
    #   由 engine.broker_signal() 现算，登记表这里只管「它是谁 / 走哪条路」。
    'sh000300': ('sh000300', '883957', 'sh000852', 'sh000985', 'sh000016', 'sz399905', 'sh000922',
                 'us.dji', 'us.ixic', 'jp.n225', 'kr.ks11', '881157'),
    'sz399905': ('sz399905', '883957', 'sh000852', 'sh000985', 'sh000016', 'sh000300', 'sh000922',
                 'us.dji', 'us.ixic', 'jp.n225', 'kr.ks11', '881157'),
}

# v2.454: src='sector' 的指数 —— 走 sector_kline 那条通路（读 sector_index/*.csv），
#   **不进 BAR_CODES**。顶栏/AI/指数一览要认它们走指数通路时，用这个集合单独判。
SECTOR_CODES = tuple(c for c, it in ALL.items() if it['src'] == 'sector')

# v2.409: 海外指数代码 (顺序 = 指数一览左列顺序)
OVERSEAS_CODES = ('us.dji', 'us.ixic', 'us.ndx', 'us.inx', 'hk.hsi', 'jp.n225', 'kr.ks11', 'tw.twii', 'au.as51', 'uk.ftse', 'de.gdaxi', 'fr.fchi', 'in.sensex', 'sg.cn00y')

# 所有需要本地日K + 实时 + 存档的指数（= 登记表里**非 sector** 的全集，顺序稳定便于日志对齐）
# 🔴 v2.454: 为什么把 881157 排除在外 —— 这个元组是 engine.INDEX_DAILY_CODES /
#   server.INDEX_CODES / server.INDEX_NAMES / MarketSentiment.INDEX_MAP 的唯一来源，
#   而那些消费方全都假设「6 位 sh/sz 前缀的普通指数」：fetch_sina() 会拿它拼 sina 代码、
#   _index_guard_loop 会往 index_daily/ 写 6 列 CSV、sync_all_index_daily 会去腾讯拉。
#   881157 一样都不满足（它的库在 sector_index/ 下、8 列、只有同花顺有）。
#   要它走指数通路的地方（顶栏那格 / /api/kline / /api/minute / AI 工具）一律另判 SECTOR_CODES。
BAR_CODES = tuple(c for c, _it in ALL.items() if _it['src'] != 'sector')

# 「指数一览」页的 12 只（用户 m39345：七大 + 可替换候选全都要 + 中证红利）
#   ⚠ 顺序 = 页面左列从上到下的顺序，别随手调。七大在前是因为最常用。
LIST_CODES = (TOP7
              + ('883957', 'sh000852', 'sh000985', 'sh000016', 'sh000922')
              # v2.367 (用户 m40047)：5 只沪深300ETF 接在最后 —— 顺序 = 页面左列从上到下
              + ETF_CODES
              # v2.409 (用户 m11025)：14 个海外指数接在最后。顺序 = 页面左列从上到下,
              #   美股 → 亚太 → 欧洲 → 其它。
              + OVERSEAS_CODES)


def name_of(code):
    """顶栏全名；登记表没有就返回大写代码，不抛异常。"""
    it = ALL.get((code or '').strip().lower())
    return it['name'] if it else (code or '').upper()


def short_of(code):
    it = ALL.get((code or '').strip().lower())
    return it['short'] if it else (code or '').upper()


def norm(code):
    """把 '883957' / 'SH000001' / ' sh000300 ' 统一成小写登记键；不认识的返回小写原串。"""
    c = str(code or '').strip().lower()
    if c in ALL:
        return c
    # 裸 6 位但表里有两位前缀写法时（例如 '000300'）不猜 —— 指数号段与个股重叠，猜错就是错数据
    return c


def is_index(code):
    """是不是我们认得的指数。**不认识的号段一律 False**（宁可当个股，也不乱认）。"""
    return norm(code) in ALL


def src_of(code):
    """取数通路：'tencent' | 'ths' | 'em' | 'overseas' | ''（不认识的返回空串）。"""
    it = ALL.get(norm(code))
    return it['src'] if it else ''


def slots_payload():
    """给前端用：两格的候选列表 + 显示名，一次拿全，避免前端再写一遍名字。"""
    return {
        'top7': [{'code': c, 'name': name_of(c), 'short': short_of(c)} for c in TOP7],
        'slots': {k: [{'code': c, 'name': name_of(c), 'short': short_of(c)} for c in v]
                  for k, v in SLOTS.items()},
        'names': {c: name_of(c) for c in ALL},
        'shorts': {c: short_of(c) for c in ALL},
        # v2.412: 取数通路上也发给前端 —— 顶栏要知道「这格是不是海外指数」,
        #   只有海外才需要那条独立轮询 (A 股指数走 /api/sentiment 就够了, 不能白白多发请求)。
        'srcs': {c: (ALL.get(c) or {}).get('src', '') for c in ALL},
    }


def selftest():
    ok = True
    for c in TOP7:
        if c not in ALL:
            print('!! TOP7 里的 %s 不在登记表' % c); ok = False
    for slot, cands in SLOTS.items():
        if slot not in cands:
            print('!! 槽 %s 的候选里必须含它自己（能切回默认）' % slot); ok = False
        for c in cands:
            if c not in ALL:
                print('!! 槽 %s 的候选 %s 不在登记表' % (slot, c)); ok = False
    for c, it in ALL.items():
        if it['src'] not in ('tencent', 'ths', 'em', 'overseas', 'sector'):
            print('!! %s 的 src=%r 不认识' % (c, it['src'])); ok = False
    # v2.454: sector 通路的代码绝不能漏进 BAR_CODES —— 漏进去就会被
    #   fetch_sina() / index_daily 落盘 / _index_guard_loop 当普通指数处理（静默写垃圾行）。
    for c in SECTOR_CODES:
        if c in BAR_CODES:
            print('!! %s 是 sector 通路却出现在 BAR_CODES 里' % c); ok = False
    if not SECTOR_CODES:
        print('!! SECTOR_CODES 是空的 —— 登记表里没有 src=sector 的条目？'); ok = False
    print('登记表 %d 只 / 顶栏 %d 格 / 可换 %d 格 / BAR_CODES %d 只 / sector %d 只'
          % (len(ALL), len(TOP7), len(SLOTS), len(BAR_CODES), len(SECTOR_CODES)))
    print('OK' if ok else 'FAIL')
    return ok


if __name__ == '__main__':
    import io
    import sys
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    raise SystemExit(0 if selftest() else 1)
