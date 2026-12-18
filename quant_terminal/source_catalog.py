"""8799 设置页。只登记用途及位置，测试和打开目录均按服务端登记的标识解析。"""
from fnmatch import fnmatch
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).absolute().parent.parent


def _paths(cfg, root=ROOT):
    """每项对应一个目录。pattern 仅供只读检查，不接受来自页面的文件名或路径。"""
    local = cfg.get('local', {})
    online = cfg.get('online', {})
    def at(key, default):
        return root / (str(local.get(key) or default).strip() or default)

    daily = at('kline_dir', 'kline_data/daily')
    k = root / 'kline_data'
    q = root / 'quant_terminal'
    archive = root / 'data_archive'
    win = archive / 'window'
    views = archive / 'views_2477'
    fq = k / 'fuyao_cache'
    ths = k / 'ths_index'
    logs = q / 'logs'
    tdx = root / (online.get('tdx', {}).get('lib_dir') or 'tdx/lib')
    items = {}

    def add(key, label, path, pattern='', note=''):
        if key in items:
            raise ValueError(key)
        items[key] = (group, label, path, pattern, note)

    group = '选股与战绩'
    add('trend100', '趋势主升', archive/'scan_100', '100_[0-9]*.json', '每次扫描独立存档。收盘后 15:45 起检查自建池并补扫，按保存时的均线档位统计战绩和因子相关性。')
    from quant_terminal.stock_profiles import NAMES
    for mode, title in NAMES.items():
        if mode != '100':
            add('signal_'+mode, title, archive/('scan_'+mode), mode+'_[0-9]*.json',
                '每次扫描独立存档。交易日 15:45 起按模式补扫，右键查看因子分组、相关性和逐日战绩。')
    add('auction', '竞价打板', archive/'scan', 'auction_[0-9]*.json', '另存 auction_latest.json，测试按日期文件计数。原始竞价记录、评级回看和转强补录')
    add('auction2', '竞价转强', archive/'scan_auction2', 'auction2_[0-9]*.json', '另存 auction2_latest.json，测试按日期文件计数。仅本模式实选，补录来自竞价打板')
    add('w2spre', '转强预判', archive/'scan_w2spre', 'w2spre_[0-9]*.json', '另存 w2spre_latest.json，测试按日期文件计数。收盘预判、次日转强和后日开盘统计')
    add('probe', '竞价采样', archive/'scan_probe', 'probe_*.json', '分时点快照，含探针状态 _state.json、_alive.json')
    add('scan_cache', '各模式最近扫描', q/'scan_cache.json', note='自选池、自动池、不同均线档的上次结果')
    add('reports', '历史战绩缓存', views, 'auction_hist*.json history_w2spre.json', '打板、转强、预判重新计算的结果')
    add('review', '竞价分析报告', logs, 'scan_perf_*.txt scan_cross_*.txt scan_factor_*.txt vr_review_*.txt', '业绩、交叉统计、因子和量比复盘')
    add('scan_log', '竞价运行日志', logs, 'auction_*.log auction2_*.log', '打板、转强和竞价采样日志')

    group = '行情与日线'
    add('kline_dir', '本地历史 K 线', daily, '*.csv', '前复权个股日线、成交量和市值')
    add('limit_history', '涨停史文件', at('limit_history', 'dragon_data/limit_up_history.csv'), note='龙头战法、妖性评分')
    add('index_daily', '指数与 ETF 日线', daily.parent/'index_daily', '*.csv', '宽基、海外、同花顺指数和 ETF')
    if daily.parent != k:
        add('builtin_index', '固定指数库', k/'index_daily', '*.csv', '宏观基准和部分复盘日历')
        add('builtin_daily', '固定日线库', k/'daily', '*.csv', '板块计算及离线复盘脚本')
    add('intraday', '盘中快照', q/'intraday_snapshots.json', note='午间和收盘快照')
    add('exrights', '除权修正记录', q/'exrights_log.json')
    add('mcap', '市值更新标记', k/'.mcap_written.json')
    add('mini', '浮窗分时', k/'mini_minute_cache.json', note='个股、板块、概念和指数小图')
    add('bank', '银行避险分时', k/'bank_minute_cache.json')
    add('turnover', '成交额与量能', q/'turnover_data.json')
    add('holders', '股东户数', k/'holder_num.csv')
    add('holder_fail', '股东户数补拉清单', k/'holder_num_fail.csv')
    add('kzz', '转债正股标记', k/'kzz_cache.json')
    add('calendar', '交易日历', fq/'trading_days.json')
    add('pool', '涨跌停与炸板池', fq, 'pool_*.json', '同花顺按交易日缓存')
    add('lhb', '龙虎榜与机构明细', fq, 'lhb_*.json lhbinst_*.json', '全榜、机构、游资及个股机构席位')
    add('hot', '同花顺热榜', fq, 'hot_*.json', '日榜、小时榜')

    group = '板块与趋势'
    for key, title in [('industry_map','个股行业归属'),('concept_map','个股概念归属'),
                       ('industry_parent','上级行业映射'),('sub_to_ind','细分行业映射')]:
        add(key, title, at(key, 'kline_data/'+key+'.csv'))
    add('block', '概念排除名单', q/'concept_blocklist.txt')
    add('catalog', '同花顺板块目录', ths, 'catalog.json meta.json ths_*.csv', '一、二级行业及概念清单')
    add('members', '板块成分股', ths/'members.json')
    add('tickers', '证券代码与简称', ths/'tickers.json')
    add('map_new', '待比对板块映射', ths/'map_new', '*.csv', '增量同步生成的行业和概念对照表')
    add('map_sync', '映射同步记录', ths, 'map_sync* map_diff.txt report.txt t2_shadow.json ma_probe.json')
    add('sector_kline', '板块指数日线', k/'sector_index', '*.csv', '行业与概念 K 线')
    add('sector_ma', '板块均线扫描', k/'sector_index/ma_scan.json')
    add('sector_pct', '板块涨跌幅', k/'sector_index/zdf.json')
    add('sector_hot', '板块热度', q/'sector_hot.json')
    add('ma', '均线基准', q/'ma_baseline.json')
    add('trend', '行业与概念趋势', q/'trend_data.json')
    add('parent', '上级行业趋势', q/'parent_trend.json')
    add('breakout', '板块突破', q/'sector_breakout_cache.json')
    add('monitor', '板块监控', q/'monitor_state.json')

    group = '市场与宏观'
    add('macro', '宏观指标', k/'macro', '*.csv _meta.json', '国内外经济、利率、美元汇率和美股基准')
    add('macro_daily', '大盘每日记录', q/'macro_daily.json', note='RSRS 与市场情绪')
    add('eb', '股债利差', k/'equity_bond', 'eb_*.csv')
    add('pe', '市盈率走势', k/'pe_ratio', 'pe_*.csv')
    add('congestion', '市场拥挤度', k/'congestion/congestion.csv')
    add('etf', '沪深 300 头部占比', daily.parent/'etf_head_ratio.json')
    add('regime', '市场环境', k/'regime_cache.json')

    group = '窗口快照'
    for key, title, mask in [
            ('overview', '市场总览', 'market_overview.json'),
            ('boards', '行业与概念榜', 'board_*.json'),
            ('cloud', '大盘云图', 'yuntu_*.json'),
            ('ladder', '涨跌停梯队', 'ladder_*.json'),
            ('lhb', '龙虎榜', 'lhb_*.json'),
            ('trend', '行业、概念与上级趋势', 'trend_*.json'),
            ('emotion', '市场环境与情绪周期', 'regime_*.json phase_*.json'),
            ('indices', '指数一览与特色指标', 'idx_*.json'),
            ('macro', '估值与宏观面板', 'pe_ratio.json congestion.json macro_panel.json'),
            ('matrix', '多股同列', 'mtx_watch.json')]:
        add('win_'+key, title, win, mask, '上一次窗口内容')
    add('lastgood', '上次有效数据', archive/'lastgood', '*.json', '梯队、龙虎榜等接口失败时的备用快照')
    add('overview_cache', '市场计算缓存', views, 'overview*.json index_regime.json regime_*.json phase_*.json', '收盘总览、指数环境和市场阶段')
    add('rotate_cache', '轮动与趋势缓存', views, 'rotate_*.json trend_ready.json top5_*.json board_facts.json yuntu_*.json', 'RPS 轮动、趋势、板块榜、云图和前五名')

    group = '自选、模拟与 AI'
    add('watch', '自选股票', q/'watchlist.json')
    add('watch_cache', '自选股行情', q/'watchlist_cache.json')
    add('sim', '模拟账户与持仓', q/'sim_state.json')
    add('sim_hist', '模拟历史收益', q/'sim_hist.json')
    add('recap', 'AI 大盘复盘', k/'ai_market_recaps.json')
    add('history', 'AI 新闻历史', q/'ai_news_history.json')
    add('scores', 'AI 新闻打标', q/'ai_news_scores.json')
    add('dedup', '新闻跨源去重', q/'news_dedup.json')

    group = '配置与日志'
    add('ds', '数据源与 AI 设置', q/'data_sources.json', note='同目录 .bak 为上次备份，仅定位文件夹')
    add('preferences', '界面偏好', root/'user_data/preferences.json', note='主题、列布局和常用选项，新浏览器首次打开时自动载入')
    add('qq', 'QQ 推送设置', q/'qq_push.json')
    add('task', '自动任务状态', q/'auto_task_state.json')
    add('tdx_calls', '通达信调用记录', q/'tdx_calls_log.json')
    add('tdx_lib', '通达信本地接口', tdx/'tdxaidata/lib', '*.ini', 'SDK 配置目录，仅定位文件夹')
    add('service', '终端运行日志', q, '*.log', '启动、看守、报价轮换、同花顺、可转债和异常记录')
    add('stdout', '服务输出日志', logs/'server_stdout.log')
    add('klogs', '日线下载与恢复记录', k, 'download_log.txt import_recover_*.log')
    add('sector_log', '板块日线日志', k/'sector_index/sector_kline.log')
    add('fylog', '涨停池与榜单日志', fq/'fuyao_limit.log')
    return items


def _host(url):
    try:
        return urlsplit(str(url or '')).hostname or '未设置'
    except ValueError:
        return '地址格式异常'



def _sources(cfg):
    """按用途列出配置链及独立接口。不得返回 key、请求头、配置 URL 的查询参数。"""
    online = cfg.get('online', {})
    rt = online.get('realtime', {})
    cn = {'sina':'新浪', 'tencent':'腾讯'}
    chain = ' → '.join(cn.get(rt.get(k), '未设置') for k in ('primary','backup'))
    fq = _host(online.get('fuyao', {}).get('base') or 'https://fuyao.aicubes.cn')
    def host(key, field='url'):
        return _host(online.get(key, {}).get(field))
    result = []
    def add(title, source, use, endpoint):
        result.append(dict(group=group, label=title, source=source, note=use, endpoint=endpoint))

    group = '实时报价'
    add('扫描与复盘', chain, '实时行情按已保存的主备配置切换，股票简称也使用腾讯。',
        '新浪 '+host('realtime','sina_url')+' · 腾讯 '+host('realtime','tencent_url'))
    add('列表轮换', '同花顺 fuyao / 腾讯 / 新浪', '行情刷新单独轮换，按可用性取数。',
        fq+'/api/a-share/prices/snapshot · qt.gtimg.cn · hq.sinajs.cn')
    add('行情快照', '同花顺 fuyao / 通达信 / 腾讯 / 新浪', '全市场午间、收盘快照。手动补价另有腾讯、新浪备用来源。通达信 SDK 调用可能消耗积分。',
        fq+'/api/a-share/prices/snapshot · tdxaidata.get_market_snapshot_batch')
    add('市值与股本', '通达信 / 腾讯', '行情日期、总市值、流通市值和自由流通股本，部分字段由腾讯补齐。',
        'tdxaidata.get_more_info_batch · qt.gtimg.cn')
    add('新股与成交额', '腾讯 / 新浪', '新股行情用腾讯，成交额统计使用腾讯与新浪。', 'qt.gtimg.cn · hq.sinajs.cn')
    add('竞价取数', '腾讯', '竞价打板、竞价转强、指数竞价、今昨竞价额和历史回补。',
        'qt.gtimg.cn · web.ifzq.gtimg.cn/appstock/app/day/query · newfqkline/get')
    add('行业板块实时报价', '同花顺 fuyao / 腾讯', '同花顺提供板块快照，腾讯补充资金等信息，本地日线补充多日涨幅。', fq+' · '+host('sector_board')+' · board/index')

    group = 'K 线与分时'
    add('股票与指数 K 线', '腾讯', '在线 K 线、缺口与新股补拉、指数历史及复权校正。不同市场使用不同域名。',
        '配置 '+host('kline')+' · web.ifzq.gtimg.cn · ifzq.gtimg.cn · proxy.finance.qq.com · fqkline / newfqkline')
    add('指数与分钟 K 线', '新浪', '部分宽基历史日线和个股、指数 5 分钟 K 线。', 'quotes.sina.cn/cn/api/json_v2.php')
    add('个股日线修复', '同花顺 fuyao', '数据修复中的历史行情与复权处理。', fq+'/api/a-share/prices/historical')
    add('板块与自编指数', '同花顺官方', '行业、概念及同花顺全 A 的分时与指数日线。', 'd.10jqka.com.cn/v6/time · /v6/line')
    add('分时图与浮窗', '腾讯 / 同花顺', '普通大盘指数和个股走分时图主备地址，个股失败后再试同花顺。AI 分时工具也复用分时图。',
        '主 '+host('minute','url_primary')+' · 备 '+host('minute','url_backup')+' · d.10jqka.com.cn/v6/time')
    add('银行避险情绪', '同花顺 → 腾讯合成', '银行和国有大行指数取不到时，用腾讯成分股分钟数据合成。', 'd.10jqka.com.cn · ifzq.gtimg.cn')
    add('海外指数日线', '新浪', '海外股指、期货及其他全球基准的历史行情。', 'stock.finance.sina.com.cn · gi.finance.sina.com.cn')
    add('海外指数分时', '东方财富', '海外指数浮窗和即时报价。', 'push2his.eastmoney.com · trends2/get · push2.eastmoney.com · stock/get')
    add('ETF 行情与份额', '东方财富', 'ETF 日线、实时行情、季报份额与沪深 300 头部占比。', 'push2his.eastmoney.com · push2.eastmoney.com · fundf10.eastmoney.com')

    group = '板块与榜单'
    add('板块指数', '同花顺 fuyao', '行业、概念指数快照与历史 K 线。', fq+'/api/a-share-index/prices · snapshot / historical')
    add('行业与概念映射', '同花顺 fuyao', '板块目录、成分股、证券简称与上市信息。', fq+' · ths-index-list · ths-stock-list · /api/meta/tickers/list')
    add('交易日历', '同花顺 fuyao / 新浪 / 腾讯', '交易日清单，部分休市判断使用行情日期。', fq+'/api/a-share/calendar/trading-days · hq.sinajs.cn · qt.gtimg.cn')
    add('龙头战法涨停池', '东方财富 → 同花顺 fuyao', '直连东财，涨停原因由同花顺补充，失败时可回退至本地快照。', 'push2ex.eastmoney.com/getTopicZTPool · '+fq)
    add('涨跌停与梯队', '同花顺 fuyao', '涨停、跌停、炸板、连板梯队和涨停统计。', fq+' · limit-up-pool / limit-down-pool / limit-break-pool / limit-up-ladder / limit-up-statistics')
    add('龙虎榜', '同花顺 fuyao', '全榜、机构、游资、席位与营业部历史战绩。', fq+' · dragon-tiger-list / stock-institution / department-classic-record / department-history')
    add('个股热榜', '同花顺 fuyao', '小时榜、日榜与热门个股。', fq+' · hot-stock-list')

    group = '公司与资讯'
    add('财报与基本面', '东方财富', '个股财务指标、EPS 和 ROE。', host('fundamental'))
    add('股东户数', '东方财富', '股东人数增量更新。', 'emweb.securities.eastmoney.com · fetch_holder_num.py')
    add('可转债正股', '东方财富', '可转债与对应正股清单。', 'datacenter-web.eastmoney.com')
    add('公告核查（已停用）', '东方财富', '仅保留旧公告模块，竞价扫描不再请求。', 'np-anotice-stock.eastmoney.com/api/security/ann')
    add('财经电报', '财联社', '滚动快讯，供新闻池及 AI 分析使用。', 'www.cls.cn/v1/roll/get_roll_list')
    add('财经快讯', '同花顺', '股票资讯，供新闻池和跨源去重使用。', 'news.10jqka.com.cn/tapp/news/push/stock')

    group = '估值与宏观'
    add('指数市盈率', '乐咕乐股 / 中证指数 / 东方财富', 'PE 走势图、历史估值和指数数据。', 'legulegu.com · www.csindex.com.cn · datacenter-web.eastmoney.com')
    add('股债利差', '乐咕乐股 / 中证指数 / 东方财富', '股债利差、估值与国债收益率。', 'legulegu.com · www.csindex.com.cn · datacenter-web.eastmoney.com')
    add('市场拥挤度', '乐咕乐股', 'A 股资金拥挤度。', 'legulegu.com/api/stockdata/ashares-congestion')
    add('国内宏观', 'AKShare', 'LPR、CPI、PPI、PMI、GDP、M1 和 M2。', 'macro_china_lpr / cpi / ppi / pmi / gdp / money_supply')
    add('利率与汇率', 'AKShare / 中国银行', '中美国债、期限利差、中美利差和美元兑人民币牌价。', 'bond_zh_us_rate · currency_boc_safe')
    add('美国宏观与指数', 'AKShare / 新浪', '美国 CPI、费城半导体、道琼斯和纳斯达克。', 'macro_usa_cpi_yoy · macro_global_sox_index · index_us_stock_sina')
    add('联邦基金利率', '纽约联储', '美联储政策利率与有效利率 EFFR。', 'markets.newyorkfed.org/api/rates/unsecured/effr/search.json')

    group = '数据同步'
    add('行情文件同步', 'GitHub', '手动同步日线及涨停史，不参与盘中报价。', 'raw.githubusercontent.com · codeload.github.com · github.com')
    group = '兼容接口'
    add('停用的通用行情源', '东方财富 / AKShare', '普通个股实时行情不使用东财 push2 或 AKShare 个股、行业接口。ETF 和海外市场仍单独使用东财。', 'eastmoney_push2 · akshare_stock_api · akshare_industry_api')
    return result



def describe(cfg, root=ROOT):
    entries = []
    for key, (group, title, path, mask, note) in _paths(cfg, root).items():
        entries.append(dict(id=key, group=group, label=title, note=note, path=str(path),
                            relative=str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
                            kind='dir' if mask else 'file', pattern=mask))
    return dict(files=entries, online=_sources(cfg))


def _target(entries, key):
    if not isinstance(key, str):
        return None
    item = entries.get(key)
    if not item:
        return None
    _, _, p, mask, _ = item
    # 只处理登记的本机路径。目录操作永远不会把数据文件交给关联程序。
    if not p.is_absolute() or str(p).startswith(('\\\\','//')) or '..' in p.parts:
        return None
    folder = p if mask else p.parent
    return p, mask, folder


def _result(ok, detail):
    return dict(ok=ok, detail=detail)


def check_all(cfg, root=ROOT):
    entries = _paths(cfg, root)
    return {key: _check(_target(entries, key)) for key in entries}


def check(cfg, key, root=ROOT):
    return _check(_target(_paths(cfg, root), key))


def _check(entry):
    if entry is None:
        return _result(False, '未登记的本地项目')
    p, mask, folder = entry
    try:
        if not folder.is_dir():
            return _result(False, '目录不存在')
        if not mask:
            if not p.is_file():
                return _result(False, '暂无文件')
            stat = p.stat()
            if not stat.st_size:
                return _result(False, '文件为空')
            return _result(True, time.strftime('%m-%d %H:%M', time.localtime(stat.st_mtime)))
        # 只查本行文件类型，避免把相邻缓存或无关文件算进去。绝不递归读取。
        patterns = mask.split()
        with os.scandir(folder) as files:
            count = sum(1 for f in files if f.is_file() and
                        any(fnmatch(f.name, pat) for pat in patterns) and f.stat().st_size)
        return _result(count > 0, f'{count} 个文件' if count else '暂无匹配文件')
    except (OSError, ValueError):
        return _result(False, '无法检查目录')


def open_folder(cfg, key, root=ROOT):
    target = _target(_paths(cfg, root), key)
    if target is None:
        return _result(False, '未登记的本地项目')
    folder = target[2]
    try:
        if not folder.is_dir():
            return _result(False, '目录不存在，可能尚未生成')
        dest = folder.resolve(strict=True)
        if not dest.is_dir() or str(dest).startswith(('\\\\','//')):
            return _result(False, '不是本机目录')
        os.startfile(str(dest), 'open')
        return _result(True, '已打开文件夹')
    except (OSError, ValueError, AttributeError, RuntimeError):
        return _result(False, '无法启动文件管理器')


def local_request(host, origin, peer, port):
    allowed = {f'{name}:{port}' for name in ('127.0.0.1','localhost','[::1]')}
    return peer in ('127.0.0.1','::1') and host in allowed and origin == 'http://' + host
