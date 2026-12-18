"""个股选股模式的战绩口径。仅解释选出时冻结的字段，不重跑选股。"""

NAMES = {'100':'趋势主升', '55':'趋势延续', '20':'趋势反转', 'ai':'涨停突破',
         'smart':'涨停回调', 'dragon':'龙头战法', 'glue':'均线粘合',
         'rebound':'超跌反弹', 'wave':'波段低吸'}
TREND = ('100', '55', '20')
LANES = {
    'dragon': {'dragon': '妖龙榜', 'pullback': '龙回头'},
    'wave': {'low|close':'低 / 收', 'low|low':'低 / 低', 'low|open':'低 / 开',
             'close|close':'收 / 收', 'close|low':'收 / 低', 'close|open':'收 / 开'},
}

# 数值项依次为标题、单位、分界点、等值归入较低一档。纯文本为互斥分类。
VR = ('五日量比', '倍', (.6, .8, 1, 1.5, 2), False)
BOARD = {
    'lianban': ('连板高度','板',(2,3,4),False),
    'first_min': ('首次封板','',(570,600,690,840),True),
    'zhaban': ('炸板次数','次',(1,2,4),False),
    'seal_yi': ('封单金额','亿',(.2,.5,1,3),False),
    'seal_ratio': ('封流占比','%',(1,3,5,10),False),
    'turnover': ('换手率','%',(3,8,15,25),False),
}
DRAGON = {'score':('战法评分','分',(50,60,70,80,90),False),
          'limit20':('近20日涨停','次',(2,3,4,5),False)}
PROFILES = {
    'ai': {'peak_label':'突破峰期','peak_gap':('突破幅度','%',(1,3,5,8),False),
           'gap':('距峰ATR','',(.3,.7,1.2,2),True), **BOARD},
    'smart': {'kind':'回调支撑', 'zt_cnt':('涨停次数','次',(2,3),False),
              'zt_age':('距涨停日','日',(2,5,10,15),True),
              'vol_ratio':('缩量占比','%',(20,30,40,50),True),
              'zt_gap':('距涨停收','%',(-5,0,3,6),False),
              'pk_recent_d':('距最近峰','%',(-5,0,5),False),
              'pk_d55_d':('距55日峰','%',(-10,-5,0,5),False),
              'pk_d100_d':('距百日峰','%',(-15,-5,0,5),False),
              'nz_pct':('距牛桩开','%',(0,3,7,12),False)},
    'dragon': {**DRAGON, **BOARD,'heat':('板块涨停','家',(2,3,5,10),False),'board_state':'封板状态'},
    'pullback': {'signal':'企稳信号',**DRAGON,
                 'pullback_pct':('高点回撤','%',(15,20,25,30),True),
                 'days_since':('距高点','日',(3,5,10,15),True),
                 'stable_shrink':('横盘缩量','倍',(.3,.5,.7,1),True),
                 'shrink':('回调量比','倍',(.3,.5,.7,1),True),
                 'sector_trend':'板块多头'},
    'glue': {'glue':('粘合度','%',(.5,1,2,3),True),
             'g510':('5/10间距','%',(.5,1,2,3),True),
             'g1021':('10/21间距','%',(.5,1,2,3),True),
             'gap5_21':('5/21间距','%',(1,2,3,5),True),
             'p5':('距MA5','%',(2,3,4),True), 'p10':('距MA10','%',(3,4,5,6),True),
             'p21':('距MA21','%',(4,6,8),True),
             's5':('MA5斜率','%',(.5,1,2,4),True),
             's10':('MA10斜率','%',(.5,1,2,4),True),
             's21':('MA21斜率','%',(.5,1,2,4),True),'vol_ratio':VR},
    'rebound': {'variant_tx':'探底类型','drop5':('百高跌幅','%',(-50,-40,-35),True),
                'near':('距百日低','%',(-2,-1,0,1),True),
                'days5':('探底天数','日',(1,2,3),False),
                'rebound':('反弹幅度','%',(3,5,8,10),True),
                'depth':('破位深度','%',(0,1,2),True),
                'ma_state':'MA5方向','vol_ratio':VR},
    'wave': {'line_gap':('距趋势线','%',(.3,.6,.9,1.2),True),
             'slope':('日均斜率','%',(.2,.5,1,2),True),
             'span':('AB跨度','日',(9,11,13),True),
             'pull':('较A点涨幅','%',(5,10,15,25),True),
             'c_days':('C段天数','日',(2,4,6),True),
             'vr':('缩量倍数','倍',(.5,.7,1,1.5),False),'sig':'形态信号'},
}
NOTES = {
    'ai':'当日涨停突破的最高级别左峰。封板数据缺失时不按零次炸板统计。',
    'smart':'以前 20 日涨停为锚，区分不破收、不破中和不破开。',
    'dragon':'妖龙榜按当日连板、封板质量、近期涨停、换手及板块热度评分。',
    'pullback':'龙回头按高点回撤、缩量和企稳信号独立评分。',
    'glue':'MA5、10、21 多头且走平或向上，粘合度取两组相邻均线间距的较大值。',
    'rebound':'区分低价未破、收盘未破和假跌破收回三类探底。',
    'wave':'A / B 为两个锚点的取价方式。一次只统计一套组合，避免重复样本。',
}
TIPS = {
    'first_min':'首次封板时间，相关系数按当天经过的分钟数计算，数值越大封板越晚。',
    'seal_ratio':'封单金额占流通市值的百分比。',
    'zt_age':'从最近涨停到选出日相隔的个股交易日数。',
    'stable_shrink':'横盘期间的成交量相对前期放量水平，数值越低缩量越强。',
    'vol_ratio':'当日成交量相对前五日均量。',
    'line_gap':'选股引擎按当前取价组合计算的价格距趋势线幅度。',
    'slope':'AB 连线斜率按 A 点价格折算为每日百分比。',
    'near':'近五日最低价相对剔除近 20 日的百日低点，负数表示跌破。',
    'vr':'盘中用昨日成交量，盘后用当日成交量，分母均为此前五日均量。',
}
for _n in (5,10,21):
    TIPS['s'+str(_n)] = f'MA{_n} 相对五个交易日前同一均线的涨幅。'


def profile(mode, lane, categories, metrics, tips):
    if mode in TREND:
        labels = dict(categories)
        fields = dict(metrics)
        notes = dict(tips)
        if mode != '100':
            higher, current = ('100','55') if mode == '55' else ('55','20')
            fields = {'headroom':('距'+higher+'日峰','%',(2,5,10,20),True), **fields}
            notes['headroom'] = f'{current} 日信号上方到 {higher} 日左峰的空间，按选股日线收盘价计算。'
            notes['hits'] = f'{current}日新高与短期趋势股的单独或复合命中。'
        return labels, fields, notes, ('base','signal'), 'base' if mode=='100' else 'headroom'
    name = lane if mode == 'dragon' else mode
    specs = PROFILES[name]
    labels = {k:v for k,v in specs.items() if isinstance(v,str)}
    fields = {k:v for k,v in specs.items() if isinstance(v,tuple)}
    shared = ['change','bias','m4','strength']
    if mode in ('ai','smart'):
        shared.extend(('sync','body'))
    fields.update({k:metrics[k] for k in shared})
    labels.update(industry='行业状态',date='选股日期')
    notes = {**tips, **TIPS}
    if mode == 'smart':
        notes['vol_ratio'] = '当日成交量占前 20 日最高成交量的百分比，入选上限 60%。'
    first, second = tuple(specs)[:2]
    if mode == 'dragon':
        first,second = ('score','signal' if lane=='pullback' else 'lianban')
    if mode == 'wave':
        first,second = 'line_gap','sig'
    notes[next(iter(specs))] = NOTES[name]
    return labels, fields, notes, (first,second), next(iter(specs))


def _minutes(raw):
    t = str(raw or '').replace(':','').strip()
    if not t.isdigit() or not 3 <= len(t) <= 6:
        return None
    hm = int(t[:len(t)-2] if len(t)>4 else t)
    h, m = divmod(hm,100)
    return h*60+m if 9<=h<=15 and m<60 else None


def numbers(mode, r):
    """把展示单位与模型字段一一对应。快照降级产生的占位零不参与统计。"""
    key = r['lane'] if mode=='dragon' else mode
    fields = {k:r.get(k) for k in PROFILES[key]}
    fields.update(industry=r.get('sector_status') or '未记录',
                  change=r.get('pct', r.get('change_pct')), m4=r.get('m4_passed'),
                  bias=r.get('bias_val'), sync=r.get('sync_pct'), body=r.get('body_pct'),
                  strength=r.get('sector_strength') if r.get('sector_src') in ('sector','concept') else None)
    if key in ('ai','dragon'):
        fields['first_min'] = _minutes(r.get('first_time'))
        seal = r.get('seal_money') or 0
        fields['seal_yi'] = seal / 1e8 if seal > 0 else None
        mv = r.get('flow_mv') or 0
        fields['seal_ratio'] = seal*100/mv if mv>0 and seal>0 else None
        if mode=='ai':
            fields.update(peak_gap=r.get('dist_pct'),gap=r.get('gap_atr'),turnover=r.get('turnover_rate'))
        else:
            fields['board_state'] = '烂板' if r.get('rotten') else '非烂板'
        if not fields['first_min'] and not r.get('lianban'):
            for k in ('lianban','zhaban','turnover','board_state'):
                fields[k] = None
    elif key=='pullback':
        fields['sector_trend'] = '是' if r.get('sector_trend') else '否'
    elif mode=='smart':
        fields['zt_gap'] = r.get('dist_pct')
        for k in ('pk_recent','pk_d55','pk_d100'):
            if not r.get(k):
                fields[k+'_d'] = None
    elif mode=='rebound':
        fields['ma_state'] = '向上' if r.get('ma5up') else '未向上'
    elif mode=='wave':
        fields['line_gap'] = r.get('gap')
    return fields

