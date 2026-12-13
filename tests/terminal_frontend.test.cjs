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
  cancelStockSearch searchStockInput reselectByCode klRightInset klDensityMarkData`;
const page=new vm.Script(functions.split(/\s+/).map(extract).join('\n'));
const day=name=>({name,dates:['2026-12-11'],ohlc:[[10,11,9,12]],last_close:11});
function scene(){
  const nodes={},pending=[],timers=new Set(),draws=[],posts=[],dialogs=[];
  function node(){
    const attrs=new Map();
    return {style:{setProperty:noop},value:'',setAttribute:(k,v)=>attrs.set(k,v),
      hasAttribute:k=>attrs.has(k),removeAttribute:k=>attrs.delete(k),querySelectorAll:()=>[]};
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
    style:{},classList:{add(cls){this.cls=cls}}}));
  const first=html.indexOf('(function(){',html.indexOf('统一读完尺寸'));
  const end=html.indexOf('})();',first);
  assert.ok(first>0&&end>first);
  vm.runInNewContext(html.slice(first,end+5),{document:{querySelectorAll:()=>buttons}});
  for(const [i,b] of buttons.entries()){
    if(!boxes[i][0]){assert.deepEqual(b.style,{});continue}
    assert.equal(b.classList.cls,'compact-label');
    assert.deepEqual(b.style,{width:boxes[i][0]+'px',height:boxes[i][1]+'px'});
  }
});
