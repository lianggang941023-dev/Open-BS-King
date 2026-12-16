// Run with node --test tests/terminal_frontend.test.cjs. No service, account or live quotes.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const ec=require('../quant_terminal/echarts.min.js');
const html=fs.readFileSync(path.join(__dirname,'../quant_terminal/terminal.html'),'utf8').replace(/\r\n/g,'\n');
const tick=()=>new Promise(done=>setImmediate(done));
const noop=()=>{};

// Execute the page's own functions, leaving out boot, polling and other page-level side effects.
function extract(name){
  const start=html.search(new RegExp('^(?:async )?function '+name+'\\(', 'm'));
  assert.notEqual(start,-1,name);
  const line=html.indexOf('\n',start);
  return html.slice(start,html[line-1]==='}'?line:html.indexOf('\n}',start)+2);
}
const functions=`bareCode dtlIsIndexCode dtlNameOf chartCanBuy syncChartControls chartStatus
  beginChart commitChart loadKline loadSectorKline pickIndex showMaMembers viewCached
  applyTierFilter simAdd klineSimBuy stopIntraday switchChart loadIntraday
  cancelStockSearch searchStockInput reselectByCode klRightInset klDensityMarkData scanStamp485`;
const page=new vm.Script(functions.split(/\s+/).map(extract).join('\n'));
const day=name=>({name,dates:['2026-12-11'],ohlc:[[10,11,9,12]],last_close:11});
function scene(){
  const nodes={},pending=[],timers=new Set(),draws=[],posts=[],dialogs=[];
  function node(){
    const attrs=new Map();
    return {style:{setProperty:noop},value:'',setAttribute:(k,v)=>attrs.set(k,v),
      getAttribute:k=>attrs.get(k),hasAttribute:k=>attrs.has(k),removeAttribute:k=>attrs.delete(k),querySelectorAll:()=>[]};
  }
  const c={pending,timers,draws,posts,dialogs,$:id=>nodes[id]??=node(),
    api:url=>new Promise(done=>pending.push({url,done})),
    post:async(url,body)=>{posts.push({url,body});return {ok:true}},
    confirm:s=>{dialogs.push(s);return true},
    setTimeout:(fn,ms)=>{const t={fn,ms};timers.add(t);return t},clearTimeout:t=>timers.delete(t),
    fire:async()=>{const t=timers.values().next().value;timers.delete(t);t.fn();await tick()},
    _listSeq:0,_klineSeq:0,_klDrawId:0,intradaySeq:0,intradayTimer:null,_searchSeq:0,_searchTimer:null,
    _dtlSkel:'',_klineStyleKeep:false,_klineTabLabel:noop,klDrawStart:noop,klOvDrop:noop,
    _winReset:noop,dtAnim:noop,drawChart:()=>draws.push('kline'),drawMinuteChart:()=>draws.push('minute'),
    drawM5Chart:()=>draws.push('m5'),chartMode:'kline',tradingStatus:'MORNING',selRow:null,kd:null,
    chartTarget:null,scanResults:[],maMembers:null,term:noop,renderStockDetail:noop,dtlSkelFail:noop,renderStockDetailMinimal:noop,setTip:noop,
    fmt:(x,k)=>Number(x).toFixed(k),curLines:()=>'4',curPoolSource:()=>'auto',setStPool:noop,
    setListLit:noop,ratingColor:noop,renderMaMembers:noop,saveScanMode:noop,setStMode:noop,
    resetTableHead:noop,aurSetRefs:noop,escAttr:s=>s,PAGE_N:30,renderTable:()=>draws.push('list'),
    simTradable:()=>true,SIM_MAX_BUY_TIMES:5,loadSimState:noop};
  c.window=c;page.runInNewContext(c);
  c.stock=()=>{c.$('k-code').value='600206';c.kd={code:'600206',name:'样本'};
    c.commitChart('stock','600206','样本')};
  return c;
}

test('all inline scripts parse',()=>{
  for(const m of html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi))new vm.Script(m[1]);
});
test('sector search loads the index once, even without any members',async()=>{
  const c=scene();c.stock();c.pickIndex('test','concept',encodeURIComponent('芯片概念'));
  assert.equal(c.$('k-code').value,'芯片概念');
  assert.equal(c.$('k-sim-buy').disabled,true);
  assert.equal(c.pending.length,2);
  c.pending.find(r=>r.url.includes('sector_kline')).done(day('芯片概念'));
  c.pending.find(r=>r.url.includes('ma_members')).done({name:'芯片概念',count:0,members:[]});
  await tick();assert.equal(c.chartTarget.kind,'sector');
  assert.equal(c.$('m5-tab').disabled,true);
  c.switchChart('minute');await c.klineSimBuy();
  assert.equal(c.pending.length,2);assert.deepEqual(c.draws,['kline']);
});
test('late sector and cache responses cannot change the last selection',async()=>{
  const c=scene();
  c.showMaMembers('sector','A');c.showMaMembers('sector','B');
  for(const i of [2,0]){
    const name=i===2?'B':'A';
    c.pending[i].done(day(name));c.pending[i+1].done({name,members:[{name}]});await tick();
  }
  assert.equal(c.chartTarget.code,'B');assert.equal(c.maMembers[0].name,'B');
  c.viewCached('100');c.viewCached('20');
  for(const i of [5,4]){c.pending[i].done({found:true,slot:{results:[{code:i}]}});await tick()}
  assert.equal(c.scanResults[0].code,5);assert.deepEqual(c.draws,['kline','list']);
});
test('draft, loading, failed and index states do not allow simulated buy',async()=>{
  const c=scene();c.stock();c.$('k-code').value='000001';c.searchStockInput();
  assert.equal(c.$('k-sim-buy').disabled,true);
  await c.klineSimBuy();assert.equal(c.pending.length,0);
  const first=c.loadKline();await c.klineSimBuy();
  c.pending[0].done({error:'fixture'});await first;await c.klineSimBuy();
  c.$('k-code').value='sh000001';const index=c.loadKline();
  c.pending[1].done({...day('上证指数'),is_index:true});await index;await c.klineSimBuy();
  assert.equal(c.pending.length,2);assert.equal(c.dialogs.length,0);assert.equal(c.posts.length,0);
});
test('simulated confirmation and posted code match; target change cancels a pending quote',async()=>{
  const c=scene();c.stock();
  const account={prices:{600206:10},cash:100000,nav:100000,positions:[]};
  let req=c.klineSimBuy();c.pending[0].done(account);await req;
  assert.match(c.dialogs[0],/600206 样本/);assert.equal(c.posts[0].body.code,'600206');
  req=c.klineSimBuy();c.beginChart('600207',false);c.pending[1].done(account);await req;
  assert.equal(c.dialogs.length,1);assert.equal(c.posts.length,1);
});
for(const mode of ['minute','m5']){
  test(mode+' ignores delayed prices after return to daily, and only retries once',async()=>{
    const c=scene();c.stock();c.switchChart(mode);c.switchChart('kline');
    c.pending[0].done({bars:Array(10),points:Array(10)});await tick();
    assert.deepEqual(c.draws,['kline']);assert.equal(c.timers.size,0);
    c.switchChart(mode);c.pending[1].done({_err:'offline'});await tick();
    assert.equal(c.timers.size,1);await c.fire();c.pending[2].done({_err:'offline'});await tick();
    assert.equal(c.timers.size,0);assert.equal(c.chartMode,'kline');
    c.switchChart(mode);c.pending[3].done({bars:Array(10),points:Array(10)});await tick();
    assert.equal(c.draws.at(-1),mode);assert.equal(c.timers.size,1);
    c.beginChart('000001',false);assert.equal(c.timers.size,0);
  });
}
test('clearing search invalidates already pending results',async()=>{
  const c=scene();c.stock();const input=c.$('k-code');
  input.value='样本';c.searchStockInput();await c.fire();
  input.value='';c.searchStockInput();
  c.pending.forEach(x=>x.done({results:[{name:'样本',code:'600206'}]}));await tick();
  assert.equal(c.$('stock-suggest').style.display,'none');
});
test('selection uses data-code, not the row index or a coincidental text match',()=>{
  const c=scene(),selected=[];
  c.$('tbl-body').querySelectorAll=()=>['000001','SH600206'].map(code=>({
    textContent:'600206',getAttribute:()=>code,classList:{toggle:(k,on)=>{if(on)selected.push(code)}}}));
  c.reselectByCode('600206');assert.deepEqual(selected,['SH600206']);
});

test('actual ECharts renderer places density labels past the final candle, volume aligned',()=>{
  const c=scene();c.stock();
  const width=740;
  Object.assign(c,{ch:null,klineStyle:'k',_klPendingML:false,klDensity:true,
    klRevArm:noop,visMA:{},_winRange:()=>({s:0,e:100}),_winSave:noop,limitOf:()=>null,
    KL_SLIDER_H:28,KL_SLIDER_BOTTOM:6,KL_VOL_H:150,KL_GRID0_BOTTOM:200,
    KL_DEN_COLOR:'#F97316',KL_DEN_LBL:'#F97316',KL_DEN_OPACITY:0.7,
    TH:{up:'#ff3344',dn:'#00bb77',bg1:'#18181b',volUp:'#e23',volDn:'#0a8'},
    echarts:{init:()=>ec.init(null,null,{renderer:'svg',ssr:true,width,height:620})},
    buildDrawLines:()=>c.klDensity?c.klDensityMarkData([
      {value:10,strong:true,label:'成交密集区(POC)'},{value:10.01,label:'成交密集区'},
      {value:11,label:'成交密集区'}],4,410):[]});
  Object.assign(c.kd,{dates:['a','b','c'],ohlc:[[10,11,9,12],[10,11,9,12],[10,11,9,12]],volume:[1,2,3]});
  vm.runInContext(html.match(/var KL_DEN_GUTTER = \d+;/)[0]+'\n'+extract('drawChart'),c);
  try{
    c.drawChart();
    const svg=c.ch.renderToSVGString();
    const tags=[...svg.matchAll(/<text [^>]*transform="translate\(([\d.]+) [^>]*>(POC|密集) ([\d.]+)<\/text>/g)];
    assert.deepEqual(tags.map(m=>m[3]).sort(),['10.00','11.00']);
    const edge=width-c.ch.getOption().grid[0].right;
    assert.ok(tags.every(m=>+m[1]>edge && +m[1]<width-48));
    const x=i=>c.ch.convertToPixel({xAxisIndex:i},2);
    assert.equal(x(0),x(1));assert.ok(x(0)<edge);
    c.klDensity=false;c.drawChart();
    assert.equal(c.ch.getOption().grid[0].right,15);
    assert.doesNotMatch(c.ch.renderToSVGString(),/POC |密集 /);
  }finally{if(c.ch)c.ch.dispose()}
});

test('only the most recent confirmed stock can enable the chart action',async()=>{
  const c=scene();c.stock();c.selRow=0;
  c.scanResults=[{code:'000001',name:'A'},{code:'600207',name:'B'}];
  c.$('k-code').value='000001';const a=c.loadKline();
  c.$('k-code').value='600207';const b=c.loadKline();
  c.pending[1].done({...day('B'),code:'600207'});await b;
  c.pending[0].done({...day('A'),code:'000001'});await a;
  assert.equal(c.$('k-target').textContent,'600207 B');assert.equal(c.chartCanBuy(),true);
  c.$('k-code').value='000001';const mismatch=c.loadKline();
  c.pending[2].done({...day('B'),code:'600207'});await mismatch;
  assert.equal(c.chartCanBuy(),false);assert.equal(c.$('k-sim-buy').disabled,true);
});
test('compact controls preserve measured outer dimensions and skip hidden buttons',()=>{
  const boxes=[[59,15],[25,13],[29.625,13],[0,0]];
  const buttons=boxes.map(([width,height])=>({getBoundingClientRect:()=>({width,height}),
    style:{},classList:{contains:()=>false,add(cls){this.cls=cls}}}));
  const settings={offsetWidth:29,offsetHeight:11,style:{},classList:{contains:k=>k==='ds-test',add:noop},
    getBoundingClientRect:()=>({width:21,height:8})};
  const c={buttons,settings};
  vm.runInNewContext(extract('fitCompactLabels')+'\nfitCompactLabels([...buttons,settings])',c);
  assert.deepEqual(settings.style,{width:'29px',height:'11px'});
  for(const [i,b] of buttons.entries()){
    if(!boxes[i][0]){assert.deepEqual(b.style,{});continue}
    assert.equal(b.classList.cls,'compact-label');
    assert.deepEqual(b.style,{width:boxes[i][0]+'px',height:boxes[i][1]+'px'});
  }
});

// Exercise the real templates and event handlers on fixture data, with no service calls.
function windows(names,overrides={}){
  const c=Object.assign(scene(),overrides);
  vm.runInNewContext(names.split(/\s+/).map(extract).join('\n'),c);
  return c;
}
test('only auction tables offer a switchable code / float column, without losing the saved side',()=>{
  const c=windows('resetTableHead isAucMode setDragonHead peakMark _lpCdClick',{
    sortTable:k=>{c.key=k},_lpCdFired:false
  });
  for(const side of ['cap','code']){
    c.AUC_CD_SIDE=side;
    for(const mode of ['auction','100','55','20','ai','smart','glue','wave','rebound','dragon','auction2']){
      if(mode==='dragon')c.setDragonHead();else c.resetTableHead(mode);
      const th=c.$('tbl-head').innerHTML.match(/<th\b.*?<\/th>/g)[1];
      if(['auction','auction2'].includes(mode)){
        assert.match(th,/data-col2="mcap_f"/);
        assert.match(th,/_lpCdDown/);
        assert.match(th,/代码.*流通值/);
      }else{
        assert.match(th,/>代码<\/th>/);
        assert.doesNotMatch(th,/mcap_f|hdr-swap|_lpCd/);
      }
      if(mode!=='dragon'){
        c.key=null;
        vm.runInNewContext('(function(event){'+th.match(/onclick="([^"]+)"/)[1]+'})({})',c);
        assert.equal(c.key,side==='cap'&&mode.startsWith('auction')?'mcap_f':'code',mode);
      }
      if(mode==='glue')assert.match(c.$('tbl-head').innerHTML,/data-col="mcap_f".*流通市值/);
      assert.equal(c.AUC_CD_SIDE,side);
    }
  }
});
test('board labels follow the current category, including the hero, matrix and leaders',()=>{
  const c=windows('boardKindLabel boardHeroHtml boardRailHtml boardFocusBodyHtml bEsc bPctCol',{
    boardSt:{q:''},B_COL:{}
  });
  for(const [kind,label] of [['industry','行业'],['concept','概念'],['industry','行业']]){
    c.boardSt.kind=kind;
    const hero=c.boardHeroHtml([]);
    assert.ok(hero.includes('最强'+label)&&hero.includes('涨跌'+label));
    assert.ok(c.boardRailHtml([]).includes(label+'矩阵'));
    assert.ok(c.boardFocusBodyHtml({},{members:[]}).includes('本'+label+'三龙头'));
  }
});
test('range controls retain a single pressed choice through navigation and resize',()=>{
  const c=windows('stkPaintHead',{stkSt:{list:[],view:'daily'},stkTag:()=>null});
  for(const m of [6,12,6]){
    c.stkSt.months=m;c.stkPaintHead();
    for(const n of [6,12])assert.equal(c.$('stk-r-'+n).getAttribute('aria-pressed'),String(n===m));
  }
});
test('an index or sector cannot dispatch a stock action from the matrix menu',()=>{
  const calls=[];
  const c=windows('mtxMenuOpen mtxAct mtxMenuClose',{mtxSt:{},mtxSlot:()=>c.slot,
    simBuy:k=>calls.push(k),openAlertWin:()=>calls.push('alert'),mtxLabelOf:()=>'',innerWidth:1400,innerHeight:900});
  for(const t of ['index','sector','stock']){
    c.slot={t,c:'fixture'};
    for(const action of ['buy','alert']){
      c.mtxMenuOpen({clientX:200,clientY:200},0);
      const menu=c.$('mtx-menu').innerHTML;
      assert.ok(menu.includes('主图展示')&&menu.includes('移出本格'));
      assert.equal(menu.includes('模拟买入'),t==='stock');
      assert.equal(menu.includes('价格预警'),t==='stock');
      c.mtxAct(action);
    }
  }
  assert.deepEqual(calls,['fixture','alert']);
});
function ranking(){
  return windows('lh2StockAttrs ldrEsc lh2Inst lh2Pick lh2Dept lh2Load lh2Paint lh2Pills lh2Row lh2Money ldrPctClr',{
    LH2:{cur:'',viewSeq:0,tab:'all'},lh2Pane:noop,lh2TabsPaint2:noop,
    lh2Met:noop,lh2When:noop,lh2PaintBtn:noop,selectStock:noop,KD:{name:'旧图名称'}
  });
}
test('ranking names travel with the clicked code and empty filters remove stale cards',()=>{
  const c=ranking();
  const row={name:'样本"甲"',ticker:'000530',net_value:12};
  c.lh2Paint({rows:[row]},'all');
  for(const id of ['lh2-pills','lh2-body']){
    const markup=c.$(id).innerHTML;
    assert.match(markup,/data-code="000530" data-name="样本&quot;甲&quot;"/);
    assert.match(markup,/lh2Pick\(this.dataset.code, this.dataset.name\)/);
  }
  c.lh2Paint({hot_money:[],rows:[]},'hm');
  assert.equal(c.$('lh2-pills').innerHTML,'');
  assert.match(c.$('lh2-body').innerHTML,/暂无上榜记录/);
});
test('stale ranking, department and seat responses cannot overwrite a newer stock',async()=>{
  const c=ranking(),bd=c.$('lh2-body');
  const list=c.lh2Load('all');
  c.pending.shift().done({});await list;
  const refresh=c.pending.shift();
  c.lh2Pick('000530','样本甲');const first=c.pending.shift();
  c.lh2Pick('000531','样本乙');c.pending.shift().done({ok:true,date:'2026-12-11'});await tick();
  const current=bd.innerHTML;
  assert.match(current,/样本乙/);assert.equal(current.match(/000531/g).length,1);
  first.done({ok:true,date:'yesterday'});refresh.done({ok:true,rows:[]});await tick();
  assert.equal(bd.innerHTML,current);
  c.lh2Dept('x','营业部');const old=c.pending.shift();
  c.lh2Inst(c.LH2.cur,c.LH2.curName);c.pending.shift().done({ok:true,date:'2026-12-11'});
  old.done({ok:false});await tick();assert.equal(bd.innerHTML,current);
  c.lh2Pick('000532');c.pending.shift().done({ok:true});await tick();
  assert.equal(bd.innerHTML.match(/000532/g).length,1);
  assert.doesNotMatch(bd.innerHTML,/旧图名称|样本乙/);
});
test('both history views render full dates, names and 100% rows and refit when a row overflows',()=>{
  const c=windows('auctionSummaryWidths auctionTradeWidths aucHisPaint auc2HisPaint aucHisFit auc2HisFit _ahTooWide _mwEsc _mwClr aucHisTypeHtml aucHisTypeCls aucHisTypeCol aucHisPct aucHisW aucHisWc auc2TierHtml auc2TierCls auc2TierCol auc2Vr5',{
    AUC_HIS:{},AUC_HIS_LBL:{},AUC2_HIS:{},AUC2_HIS_LBL:{},AUC2_HIS_TIER_LBL:{},
    AUC2_VR_HI:1.5,AUC2_VR_MID:1.3,mwMet:noop,mwTabs:noop,mwBody:id=>c.$(id)
  });
  const group={n:2,o:{avg:11.21,win:100},c:{avg:-11.13,win:0}};
  const fixture={meta:{days:2,n_used:2},cap:'zt',types:[{...group,type:'首板'}],
    tiers:[{...group,key:'h15',label:'>1.5'}],total:group,
    rows:[{code:'000530',name:'四字简称',date:'2026-12-11',apct:4.25,vr5:2.5,r1o:11.21,r1c:-11.13}]};
  for(const prefix of ['auc','auc2']){
    const bd=c.$(prefix+'-his-win');
    const row={clientWidth:730,get scrollWidth(){return 28*parseInt(bd.style.fontSize)+6*8}};
    Object.assign(bd,{children:[{}],clientHeight:780,querySelector:()=>null,
      querySelectorAll:sel=>sel==='.mw-row'?[row]:[]});
    c[prefix+'HisPaint'](fixture);
    for(const s of ['100.0%','+11.21%','-11.13%','2026-12-11','四字简称','000530'])assert.ok(bd.innerHTML.includes(s),s);
    assert.equal(bd.style.fontSize,'24px');
    row.clientWidth=610;c[prefix+'HisFit'](bd);
    assert.equal(bd.style.fontSize,'20px');
  }
});
test('market tabs mark just the current page, and empty monitoring results cannot be cleared',()=>{
  const c=windows('mktPaintTitle mktMonRender',{MKT_TAB_DEF:['overview','regime'],
    MKT_TAB_LBL:{overview:'市场总览',regime:'市场环境'},mktSt:{monTab:'result',mon:{results:[]}},
    mEsc:String,mPctCol:noop,mNum:String,mPct:String});
  for(const page of c.MKT_TAB_DEF){
    c.mktSt.page=page;c.mktPaintTitle();
    const h=c.$('mkt-tags').innerHTML;
    assert.ok(h.includes('aria-current="page">'+c.MKT_TAB_LBL[page]));
    assert.doesNotMatch(h,/当前页/);
    assert.equal((h.match(/aria-current/g)||[]).length,1);
  }
  c.mktMonRender();
  assert.equal(c.$('mkt-mon-clear').disabled,true);
  c.mktSt.mon.results.push({code:'000530',hit_price:10,hit_pct:4,target:10});
  c.mktMonRender();
  assert.equal(c.$('mkt-mon-clear').disabled,false);
});
