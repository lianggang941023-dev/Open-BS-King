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
  beginChart commitChart loadKline loadSectorKline pickIndex showMaMembers scanStamp485 viewCached
  scanProgress scanRunning startScan startScanPoll listenSSE poolMeter484 _bmsg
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
  vm.runInContext(html.match(/var KL_DEN_GUTTER = \d+;/)[0]+'\n'+extract('fitVolumeGrid')+'\n' + extract('drawChart'),c);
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
  vm.runInNewContext(extract('fitCompactLabels')+';fitCompactLabels(buttons)',{buttons});
  for(const [i,b] of buttons.entries()){
    if(!boxes[i][0]){assert.deepEqual(b.style,{});continue}
    assert.equal(b.classList.cls,'compact-label');
    assert.deepEqual(b.style,{width:boxes[i][0]+'px',height:boxes[i][1]+'px'});
  }
});

test('first draw and explicit replay animate, subsequent switches draw complete candles',()=>{
  const c={klOvDrop:noop,_klDrawId:0,klHasShown487:false};
  vm.runInNewContext(extract('klDrawStart'),c);
  for(const [arg,animated] of [[true,true],[true,false],[true,false],[undefined,true]]){
    c.klDrawStart(arg);
    assert.equal(c._klRevWant,animated);assert.equal(c._klPendingML,animated);
  }
  assert.equal(c._klDrawId,4);
});
test('ticker preserves scroll range, manual jumps, wrapping and bounded rendering',()=>{
  const el={addEventListener(k,f){this[k]=f}},box={style:{}};
  const c={NT_H:15,NT_HOLD:3000,setTimeout:noop,clearTimeout:noop,$:id=>id==='bar'?el:box,
    _ntRows:rows=>rows};
  vm.runInNewContext(extract('ntWindow487')+';'+extract('_ntFill'),c);
  for(const n of [0,1,2,3,16,55,435,436]){
    const items=Array.from({length:n},(_,i)=>i);
    c._ntFill('bar',items,false,'','red');
    const full=n>2?items.concat([0,1]):items;
    for(const i of [...items,n,0,n,1,0]){
      el.scrollTop=i*15;el.scroll();
      const lo=parseInt(box.style.paddingTop)/15;
      assert.ok(box.innerHTML.length<=16);
      assert.equal(lo+box.innerHTML.length+parseInt(box.style.paddingBottom)/15,full.length);
      assert.deepEqual(box.innerHTML.slice(i-lo,i-lo+2),full.slice(i,i+2));
    }
  }
});
test('periodic requests share only identical in-flight work, release on completion',async()=>{
  let lines=3,calls=0;
  const c={api:async p=>{calls++;return p},AbortController,setTimeout,clearTimeout,curLines:()=>lines,pollPending487:new Map()};
  vm.runInNewContext(extract('pollStatus487'),c);
  const a=c.pollStatus487(false);
  assert.equal(a,c.pollStatus487(false));
  assert.notEqual(a,c.pollStatus487(true));lines=4;
  assert.notEqual(a,c.pollStatus487(false));await a;
  assert.equal(calls,3);await c.pollStatus487(false);assert.equal(calls,4);
});
test('selection skips unchanged rows only, keeps real quote and reference changes',async()=>{
  let draws=0,writes=0,price=2,ref=3;
  const list=[{code:'000001',price:2,change_pct:1}],refs=[{code:'000002',price:3,change_pct:1}];
  const c={MCAP:{},isAucMode:()=>false,_simSeq478:0,_pxSeq478:1,_listSeq:1,scanResults:list,maMembers:null,API:'',setTimeout,clearTimeout,
    bareCode:x=>x,pxFlashMark:noop,pxDistRecalc:()=>({}),pxSkipTblIn:noop,renderTable:()=>draws++,
    chartTarget:null,term:noop,slotKeyNow:()=>({}),_pxWrites478:Promise.resolve(),post:async()=>writes++,
    fetch:async()=>({ok:true,json:async()=>({token:'ok',missing:[],prices:{
      '000001':{price,change_pct:1},'000002':{price:ref,change_pct:1}}})})};
  c.window=c;vm.runInNewContext(extract('pxRun478'),c);
  const job={seq:1,page:1,list,fromSelection:true,ctl:new AbortController()};
  async function run(expected){
    assert.equal((await c.pxRun478(job,[],false,refs)).token,'ok');assert.equal(draws,expected);
  }
  await run(0);price++;await run(1);ref++;await run(2);await run(2);
  c.pxDistRecalc=()=>({dist_pct:1});await run(3);
  c.pxDistRecalc=()=>({});job.fromSelection=false;await run(4);
  await c._pxWrites478;assert.equal(writes,6);
});

test('late market cap fills the second label without replacing auction rows',()=>{
  const label={textContent:'--'},attrs={};
  const cell={getAttribute:()=> '000001',querySelector:()=>label,setAttribute:(k,v)=>attrs[k]=v};
  const c={$:()=>({querySelectorAll:()=>[cell]}),MCAP:{'000001':[60,21]},
    aucCapTxt:String,aucCodeTip2:r=>r.code+' cap'};
  vm.runInNewContext(extract('fillAuctionCaps487'),c);
  c.fillAuctionCaps487();assert.equal(label.textContent,'21');
  assert.equal(attrs['data-bs-tip'],'000001 cap');
});

// v3.0: responses must only update the classification and date range that requested them.
function marketScene(){
  const nodes={}, pending=[];
  const c={pending, boardSt:{kind:'industry',level:2,rows:[]}, boardSlot:()=>({}),
    boardSortRows:noop, boardRenderAll:noop,boardSetMsg:noop,boardTsPaint:noop,
    boardStash:noop,boardSelect:noop, rpsSetMsg:noop,rpsRenderAll:noop,
    rpsSt:{kind:'industry',level:2,days:30,dates:[]},RPS_DIM:{industry:'industry'},
    $:id=>nodes[id]??={classList:{add:noop,remove:noop}},
    api:url=>new Promise(resolve=>pending.push({url,resolve}))};
  vm.runInNewContext(['boardLoad','boardKindLabel','boardCacheKey','boardRestore','rpsLoad']
    .map(extract).join('\n'),c);
  return c;
}
test('late industry results cannot overwrite the concept view or end its loading state',async()=>{
  const c=marketScene();
  const first=c.boardLoad(false);
  c.pending[0].resolve({ok:false});
  await tick();
  c.boardSt.kind='concept';
  c.boardRestore('concept',2);
  const second=c.boardLoad(false);
  c.pending[1].resolve({ok:true,rows:[{name:'old'}]});
  await first;
  assert.equal(c.boardSt.loading,true);
  assert.equal(c.boardSt.rows.length,0);
  c.pending[2].resolve({ok:false});
  await tick();
  assert.match(c.pending[3].url,/kind=concept/);
  c.pending[3].resolve({ok:true,rows:[{name:'current'}]});
  await second;
  assert.equal(c.boardSt.sel,'current');
  assert.equal(c.boardSt.loading,false);
});
test('a stale board snapshot cannot start a rank request for a new level',async()=>{
  const c=marketScene();
  const load=c.boardLoad(false);
  c.boardSt.level=1;
  c.boardRestore('industry',1);
  c.pending[0].resolve({ok:true,payload:{rows:[{name:'wrong'}]}});
  await load;
  assert.equal(c.pending.length,1);
  assert.equal(c.boardSt.rows.length,0);
});
test('rotation keeps the latest day range when results arrive out of order',async()=>{
  const c=marketScene();
  c.rpsLoad(false);
  c.rpsSt.days=7;
  c.rpsLoad(false);
  c.rpsLoad(false);
  assert.equal(c.pending.length,2);
  assert.match(c.pending[1].url,/days=7/);
  c.pending[1].resolve({ok:true,dates:['latest'],count:2});
  await tick();
  c.pending[0].resolve({ok:true,dates:['old'],count:9});
  await tick();
  assert.equal(c.rpsSt.dates[0],'latest');
  assert.equal(c.rpsSt.rows,2);
  assert.equal(c.rpsSt.loading,false);
});

// v3.1: exercise independent daily/intraday requests and retained chart instances.
function previewScene(){
  const nodes={}, pending=[], draws=[];
  const c={pending,draws,stkSt:{open:true,code:'A',name:'A',seq:0,months:6},
    $:id=>nodes[id]??={textContent:'old',style:{}},
    api:url=>new Promise(resolve=>pending.push({url,resolve})),
    stkDrawDaily:d=>draws.push(d.id),stkDrawMinute:d=>draws.push(d.id),
    stkErrBox:noop,stkLoading:noop,stkPaintInfo:noop,stkPaintHead:noop,winShrink:noop};
  vm.runInNewContext(['stkLoad','stkClearCharts','stkSetRange','stkClose'].map(extract).join('\n'),c);
  return c;
}
test('daily preview paints before minute response and range change needs no network',async()=>{
  const c=previewScene(), load=c.stkLoad();
  assert.equal(c.$('stk-kread').textContent,'');
  c.pending[0].resolve({id:'daily',ohlc:[[1,2,1,2]]});
  await tick();
  assert.deepEqual(c.draws,['daily']);
  c.stkSetRange(12);
  c.stkSetRange(12);
  assert.equal(c.pending.length,2);
  c.pending[1].resolve({id:'minute',points:Array(6)});
  await load;
  assert.deepEqual(c.draws,['daily','daily','minute']);
});
test('late preview responses cannot replace another stock or draw after close',async()=>{
  const c=previewScene(), first=c.stkLoad();
  c.stkSt.code='B';
  const second=c.stkLoad();
  c.pending[3].resolve({id:'minuteB',points:Array(6)});
  await tick();
  assert.deepEqual(c.draws,['minuteB']);
  c.pending[0].resolve({id:'A',ohlc:[[1,2,1,2]]});
  c.pending[1].resolve({id:'minuteA',points:Array(6)});
  await first;
  c.stkClose();
  c.pending[2].resolve({id:'B',ohlc:[[1,2,1,2]]});
  await second;
  assert.deepEqual(c.draws,['minuteB']);
  assert.equal(c.stkSt.kdata,null);
});
test('maximizing and restoring preserves all nine charts without rebuilding',()=>{
  let resized=0;
  const w={style:{},querySelectorAll:()=>[]};
  const c={mtxSt:{open:true,max:false,charts:Array.from({length:9},()=>({
    isDisposed:()=>false,resize:()=>resized++
  }))},$:id=>id==='mtx-win'?w:null,mtxGeo:()=>({top:32,left:0,width:c.mtxSt.max?1707:1512,height:800})};
  vm.runInNewContext(['mtxResize','mtxToggleMax'].map(extract).join('\n'),c);
  c.mtxToggleMax();
  assert.equal(w.style.width,'1707px');
  c.mtxToggleMax();
  assert.equal(w.style.width,'1512px');
  assert.equal(resized,18);
});

// v3.2: test reading behaviour without sending messages or calling a model.
test('streamed text follows the end but respects a reader who scrolled up',()=>{
  const box={scrollTop:32,scrollHeight:800,clientHeight:250},answer={};
  const c={AIW:{msgs:[{content:'a'}]},$:id=>id==='ai-msgs'?box:answer};
  vm.runInNewContext([extract('aiEvent'),extract('readingUpdate')].join('\n'),c);
  c.aiEvent(0,'delta',{t:'b'});
  assert.equal(answer.textContent,'ab');
  assert.equal(box.scrollTop,32);
  c.readingUpdate(box,'history',true);
  assert.equal(box.scrollTop,32);
  box.scrollTop=550;
  c.aiEvent(0,'delta',{t:'c'});
  assert.equal(answer.textContent,'abc');
  assert.equal(box.scrollTop,800);
});
test('news zoom leaves a separate readable area for analysis on shorter windows',()=>{
  const nodes={'news-win':{clientHeight:585},'nd-hd':{style:{}},'nd-body':{style:{}},'news-detail':{clientHeight:520},'nd-stat':{offsetHeight:65}};
  const c={$:id=>nodes[id],_nzIdx:4,NEWS_ZOOM:[1,1.25,1.5,1.75,2]};
  vm.runInNewContext(extract('newsZoomFit'),c);
  c.newsZoomFit();
  assert.ok(520-65-parseFloat(nodes['nd-hd'].style.maxHeight)>=180);
  assert.equal(nodes['nd-body'].style.maxHeight,'none');
});
test('news metadata keeps the filtered count and restores totals on reset',()=>{
  const nodes={'news-meta':{},'news-list':{}};
  const c={$:id=>nodes[id],NEWS:{data:{items:[{id:'one',src:'cls'},{id:'two',src:'ths'}]},f:{src:'cls'}},
    newsSplit:()=>({hot:[]}),newsHM:()=>'',escAttr:String,newsLinkify:()=>'',NEWS_WIN_N:50,NEWS_WIN_N_FLT:120};
  vm.runInNewContext(['newsFiltered','newsRenderList'].map(extract).join('\n'),c);
  c.newsRenderList();
  assert.match(nodes['news-meta'].textContent,/1\/2/);
  c.NEWS.f.src='all';
  c.newsRenderList();
  assert.doesNotMatch(nodes['news-meta'].textContent,/1\/2/);
  assert.equal(nodes['news-list'].innerHTML.match(/nw-row/g).length,2);
});

test('tooltip follows the latest pointer once per frame and cancels on exit',()=>{
  const frames=new Map(),moves=[];
  const c={_bsOwner:{isConnected:true},_bsX:0,_bsY:0,_bsMoveFrame:null,
    requestAnimationFrame:fn=>{frames.set(0,fn);return 0},
    cancelAnimationFrame:id=>frames.delete(id),
    document:{getElementById:()=>null},bsTipMove:e=>moves.push([e.clientX,e.clientY])};
  vm.runInNewContext(['bsQueueMove','bsTipOff'].map(extract).join('\n'),c);
  for(let i=0;i<100;i++){c._bsX=i;c._bsY=i+2;c.bsQueueMove()}
  assert.equal(frames.size,1);
  const run=frames.get(0);frames.clear();run();
  assert.deepEqual(moves,[[99,101]]);
  c.bsQueueMove();assert.equal(frames.size,1);
  c.bsTipOff();assert.equal(frames.size,0);
});
test('closed anchored panels skip geometry reads during resize',()=>{
  let reads=0,resize;
  const nodes={'bk-win':{style:{display:'none'}},'ma-modal':{style:{display:'none'}}};
  const c={window:{addEventListener:(k,fn)=>resize=fn},bkSt:{},$:id=>nodes[id],aiPlace:noop,
    bkGeo:()=>{reads++;return {left:20,top:10,width:600,height:400}}};
  vm.runInNewContext(extract('bkBindResize'),c);
  c.bkBindResize();resize();assert.equal(reads,0);
  nodes['ma-modal'].style.display='block';resize();
  assert.equal(reads,1);assert.equal(nodes['ma-modal'].style.width,'600px');
});

test('news follow-up keeps draft, attributes original news and waits for send',()=>{
  let focused=0,opened=0;
  const inp={value:'已有草稿',focus(){focused++}};
  const c={AI:{source:{title:'示例',src:'cls',body:'示例：未签约',t:1700000000}},AIW:{},
    escWinOpen:()=>false,aiOpenWin:()=>opened++,aiReference:r=>c.ref=r,$:()=>inp};
  vm.runInNewContext(extract('newsAsk'),c);c.newsAsk();
  assert.equal(inp.value,'已有草稿');assert.equal(opened,1);assert.equal(focused,1);
  assert.match(c.ref.text,/财联社/);assert.match(c.ref.text,/未签约/);
  assert.equal(c.ref.text.split('示例').length,2);
});

test('news reference travels with its turn and failed exchanges stay local',()=>{
  const c={AIW:{msgs:[
    {role:'user',content:'中止的问题'},{role:'assistant',failed:true,content:'半截'},
    {role:'user',content:'谁受影响',ref:{text:'原文'}},{role:'assistant',done:true,content:'上一轮'},
    {role:'user',content:'为什么'}]}};
  vm.runInNewContext(extract('aiHistory'),c);
  const sent=c.aiHistory(4);
  assert.equal(sent.length,3);assert.match(sent[0].content,/原文/);assert.equal(sent[2].content,'为什么');
});

test('aborted stream cannot overwrite immediate retry or release its controls',async()=>{
  const pending=[];
  const c={AIW:{msgs:[{role:'user',content:'问题'}]},API:'',aiRenderMsgs:noop,aiPaintSend:noop,
    fetch:()=>new Promise((resolve,reject)=>pending.push({resolve,reject})),onApiFail:noop,onApiOk:noop,
    AbortController,TextDecoder,$:()=>null};
  vm.runInNewContext(['aiHistory','aiRunChat','aiRetry','aiAbort','aiNote','aiEvent'].map(extract).join('\n'),c);
  c.aiRunChat();c.aiAbort();c.aiRetry();
  pending[0].reject(new Error('stale'));await tick();
  assert.equal(c.AIW.busy,true);assert.equal(c.AIW.msgs.length,2);assert.equal(c.AIW.msgs[1].content,'');
  const parts=[{value:Buffer.from('{"ev":"delta","d":{"t":"新回答"}}\n{"ev":"done","d":{}}\n')},{done:true}];
  pending[1].resolve({ok:true,body:{getReader:()=>({read:async()=>parts.shift()})}});
  await tick();await tick();
  assert.equal(c.AIW.busy,false);assert.equal(c.AIW.msgs[1].content,'新回答');assert.ok(c.AIW.msgs[1].done);
});

test('cancelled data fetches and slow endpoints cannot report a dead server',async()=>{
  const c={API:'',healthPending:null,healthNext:0,healthEpoch:0,srvFailStreak:0,
    backendOnline:true,srvState:'connected',setSrvState:s=>c.srvState=s,term:noop,
    fetch:async()=>{throw Object.assign(new Error('cancel'),{name:'AbortError'})},
    healthPid:async()=>{throw new Error('unexpected probe')},loadInitData:noop};
  vm.runInNewContext(['api','onApiFail','onApiOk'].map(extract).join('\n'),c);
  for(let i=0;i<4;i++)await c.api('/test',{aborted:true});
  assert.equal(c.srvFailStreak,0);
  let calls=0;
  c.healthPid=async()=>{calls++;return 42};
  await Promise.all([c.onApiFail(),c.onApiFail(),c.onApiFail()]);
  assert.equal(calls,1);assert.ok(c.backendOnline);
  c.healthPid=async()=>0;
  for(let i=0;i<3;i++){c.healthNext=0;await c.onApiFail()}
  assert.equal(c.srvState,'disconnected');
  c.onApiOk();assert.equal(c.srvState,'connected');
});
test('overlapping sentiment ticks share a single request',async()=>{
  let release,calls=0;
  const c={sentimentPending:null,updateSentiment:()=>new Promise(resolve=>{calls++;release=resolve})};
  vm.runInNewContext(extract('fetchSentiment'),c);
  const a=c.fetchSentiment();
  assert.equal(c.fetchSentiment(),a);assert.equal(calls,1);
  release();await a;
  const b=c.fetchSentiment();assert.equal(calls,2);release();await b;
});

test('fullscreen Escape closes the active layer, exits on the main page and pairs with minimize',async()=>{
  const events={},button={setAttribute(k,v){this[k]=v}},open=new Set();
  let closed=0, warnings=0, minimized=0, unlocked=0, requested='',exits=0;
  const listen=(k,f)=>{events[k]=f};
  const document={fullscreenEnabled:true,addEventListener:listen,
    documentElement:{async requestFullscreen(){document.fullscreenElement=this;await events.fullscreenchange();}},
    async exitFullscreen(){exits++;document.fullscreenElement=null;await events.fullscreenchange();}};
  const keyboard={lock:async keys=>{requested=keys.join(',')},unlock:()=>unlocked++};
  const ctx={document,window:{navigator:{keyboard},addEventListener:listen},$:()=>button,term:()=>warnings++,
    escWinOpen:id=>open.has(id),_escT:{'ds-win':1,'signal-his-win':2},
    escMinimizeWindow:()=>minimized++,closeDSWin:()=>{closed++;open.delete('ds-win')},
    trendHisClose:()=>open.delete('signal-his-win'),alertCancel:()=>open.delete('alert-win')};
  const src=html.slice(html.indexOf('function syncTerminalFullscreen('),html.indexOf('function escMinimizeWindow('));
  for(const [,name] of src.matchAll(/\['[\w-]+',(\w+)\]/g))ctx[name]??=noop;
  vm.runInNewContext(src,ctx);
  const esc=(repeat=false)=>{
    let stopped=false;
    const e={key:'Escape',repeat,preventDefault(){this.defaultPrevented=true},stopImmediatePropagation(){stopped=true}};
    events.keydown(e);
    if(!stopped)ctx.escHandler(e);
  };
  await ctx.toggleTerminalFullscreen();
  assert.equal(closed,1);assert.equal(requested,'Escape');
  assert.equal(button.textContent,'退出全屏');
  open.add('ds-win');open.add('signal-his-win');open.add('alert-win');
  esc(true);assert.equal(open.size,3);
  esc();assert.equal(open.size,2);
  esc();assert.deepEqual([...open],['ds-win']);
  esc();assert.equal(closed,2);assert.equal(exits,0);assert.equal(minimized,0);
  esc();assert.equal(exits,1);assert.equal(minimized,0);assert.equal(unlocked,1);
  assert.equal(button.textContent,'进入全屏');
  esc();assert.equal(minimized,1);
  keyboard.lock=async()=>{throw Error('denied')};
  await ctx.toggleTerminalFullscreen();assert.equal(warnings,1);
  await ctx.toggleTerminalFullscreen();
  document.documentElement.requestFullscreen=async()=>{throw Error('denied')};
  await ctx.toggleTerminalFullscreen();assert.equal(warnings,2);
});

test('hover ticks follow actual selection changes and skip stationary redraws',()=>{
  const events={},ticks=[],ctx={document:{addEventListener:(k,f)=>events[k]=f},snd:x=>ticks.push(x)};
  vm.runInNewContext(html.slice(html.indexOf('  var tickTargets='),html.indexOf('  window.sndTickReset=')),ctx);
  const enter=(el,x)=>events.mouseover({clientX:x,clientY:2,target:{nodeType:1,closest:()=>el}});
  const row={};enter(row,12);enter(row,14);events.mousemove({clientX:14,clientY:2});
  enter({},14);enter({},23);
  assert.deepEqual(ticks,['tick','tick']);
  assert.match(ctx.tickTargets,/scan-stamp/);assert.doesNotMatch(ctx.tickTargets,/nt-row/);
  assert.doesNotMatch(extract('hotPanelLoad'),/hot-heat|r\.heat/);
  assert.match(extract('hotFullLoad'),/hot-heat/);
});


test('auction reference keeps one header toggle and resets the ten-row preview',()=>{
  const window={_aurRefs:[],_aurCollapsed:true};
  const ctx={window,AUR_SHOW:10,aurOn:()=>true,aurRefRow:()=>'<tr></tr>',aurRender:noop};
  vm.runInNewContext(['aurRefHtml','aurToggleCollapse','aurToggleMore'].map(extract).join('\n'),ctx);
  assert.equal(ctx.aurRefHtml(),'');
  for(const n of [5,10,11,32]){
    window._aurRefs=Array(n).fill({});
    const bar=ctx.aurRefHtml();
    assert.match(bar,/aur-toggle.*展开参考/);
    assert.doesNotMatch(bar,/aur-more|<table/);
    ctx.aurToggleCollapse();
    const preview=ctx.aurRefHtml();
    assert.match(preview,/aur-toggle.*收起参考<\/button><\/div><\/div><table>/);
    assert.doesNotMatch(preview,/aur-note|aur-bar bot/);
    assert.equal(preview.match(/<tr><\/tr>/g).length,Math.min(n,10));
    assert.equal(preview.includes('展开全部'),n>10);
    if(n>10){
      ctx.aurToggleMore();
      assert.match(ctx.aurRefHtml(),/只看前 10 只.*收起参考/);
      assert.equal(ctx.aurRefHtml().match(/<tr><\/tr>/g).length,n);
    }
    ctx.aurToggleCollapse();
    assert.equal(window._aurMore,false);
    assert.equal(ctx.aurRefHtml(),bar);
  }
});

// The intro must always relinquish the screen, even without rAF, canvas or audio.
function splashFixture(enabled=true){
  const listeners=new Map(),timers=new Set(),frames=new Set(),nodes={};
  function element(id){
    return nodes[id]??={children:[],style:{},classList:{toggle:noop},
      querySelectorAll:()=>[],remove(){this.removed=true;}};
  }
  const root=new Set(enabled?['splashing']:[]);
  const ctx={
    console:{warn:noop},document:{getElementById:element,documentElement:{
      classList:{contains:k=>root.has(k),remove:k=>root.delete(k)}
    }},
    window:{devicePixelRatio:1,addEventListener:(k,f)=>listeners.set(k,f),
      removeEventListener:k=>listeners.delete(k)},
    requestAnimationFrame:f=>frames.add(f)&&f,cancelAnimationFrame:f=>frames.delete(f),
    setTimeout:f=>timers.add(f)&&f,clearTimeout:f=>timers.delete(f)
  };
  const js=html.split('<script id="splash-engine">')[1].split('</script>')[0];
  vm.runInNewContext(js,ctx);
  return {listeners,timers,frames,sp:nodes.splash,root,js};
}
test('intro opt-out, skip, timeout and canvas failure always release the terminal',()=>{
  for(const action of ['nosplash','pointerdown','Escape','pagehide','timeout','canvas failure']){
    const {listeners,timers,frames,sp,root}=splashFixture(action!=='nosplash');
    if(action==='pointerdown')listeners.get(action)();
    if(action==='Escape')listeners.get('keydown')({key:'Escape',stopImmediatePropagation:noop,preventDefault:noop});
    if(action==='pagehide')listeners.get(action)();
    if(action==='canvas failure')[...frames][0]();
    if(action==='pointerdown'||action==='Escape')assert.equal(sp.style.opacity,'0');
    for(const f of [...timers])f();
    assert.equal(sp.removed,true,action);
    assert.equal(root.size+frames.size+listeners.size+timers.size,0,action);
  }
});

test('intro indicators wait for actual data and distinguish disabled AI',()=>{
  const {js}=splashFixture();
  const items=Array.from({length:4},()=>({classList:{toggle(k,v){this[k]=v;}}}));
  const ctx={window:{},sp:{},link:{classList:{toggle:noop}},items,document:{querySelector:()=>null}};
  const code=js.slice(js.indexOf('  function indicators('),js.indexOf('  // 单一时钟'));
  vm.runInNewContext(code,ctx);
  ctx.indicators(3200);
  assert.equal(ctx.link.textContent,'CONNECTING');
  assert.ok(items.every(e=>!e.classList['sp-ok']));
  Object.assign(ctx.window,{srvState:'connected',_lastSentiment:{indices:{a:{price:95}}}});
  ctx.sp.scanReady=true;ctx.sp.aiReady=false;ctx.document.querySelector=()=>({});
  ctx.indicators(3200);
  assert.equal(ctx.link.textContent,'SYSTEM ONLINE');
  assert.deepEqual(items.map(e=>e.classList['sp-ok']),[true,true,true,false]);
  assert.equal(items[3].classList['sp-idle'],true);
  ctx.sp.aiReady=true;
  ctx.indicators(3200);
  assert.equal(items[3].classList['sp-ok'],true);
});

test('responsive chart keeps default density, manual zoom and locked bar count separate',()=>{
  const c=vm.createContext({width:740,WIN_DEF:100,_winFresh:true,_winAuto:true,_winLock:false,
    _winS:null,_winE:null,_winBars:100,chartMode:'kline',kd:{dates:Array(320)},
    KL_VOL_H:150,KL_SLIDER_H:28,KL_SLIDER_BOTTOM:6,KL_LABEL_BAND:16,KL_GRID0_BOTTOM:200});
  c.document={getElementById:()=>({clientWidth:c.width})};
  const calls=[];
  c.ch={dispatchAction:(arg,opt)=>calls.push([arg.type,opt.silent]),getOption:()=>({dataZoom:[{start:30,end:50}]})};
  vm.runInContext(['defaultChartBars','resizeDefaultRange','_winRange','_winSave','fitVolumeGrid'].map(extract).join('\n'),c);
  c._winRange(320);
  assert.equal(c._winBars,100);
  c.width=531;
  c.resizeDefaultRange();
  assert.equal(c._winBars,72);
  assert.deepEqual(calls,[['dataZoom',true]]);
  c._winSave();
  c.width=1120;
  c.resizeDefaultRange();
  assert.deepEqual([c._winS,c._winE,calls.length],[30,50,1]);
  c._winLock=true;c._winLockBars=84;c._winFresh=true;
  c._winRange(320);c.width=740;c.resizeDefaultRange();
  assert.equal(c._winBars,84);
  for(const height of [235,354,498,745,1150]){
    c.fitVolumeGrid(height);
    assert.equal(c.KL_GRID0_BOTTOM,c.KL_VOL_H+50);
    assert.ok(height-c.KL_GRID0_BOTTOM>height*.5);
  }
  assert.equal(c.KL_VOL_H,150);
});

test('dragged windows stay reachable after switching to a smaller display',()=>{
  const fit=vm.runInNewContext('('+extract('fitFloatingPanel')+')');
  assert.deepEqual({...fit(1500,860,660,450,1280,696)},{x:620,y:246});
  assert.deepEqual({...fit(-40,-10,720,880,1280,696)},{x:0,y:0});
  assert.deepEqual({...fit(195,223,660,450,1707,1043)},{x:195,y:223});
});

test('empty scans and missing slots share one short message, populated slots keep the timestamp',async()=>{
  const c=scene(),msg=c.$('scan-msg');
  c.w2RestoreFactors=noop;
  for(const [mode,data] of [['auction2',{found:false,have_lines:'3'}],['100',{found:true,slot:{results:[]}}],
    ['w2spre',{found:true,slot:{results:[],scan_time:'2026-12-17 19:36'}}]]){
    c.api=async()=>data;
    await c.viewCached(mode);
    assert.equal(msg.innerHTML,'<span class="scan-empty">无结果，双击再次选股</span>');
  }
  c.api=async()=>({found:true,slot:{results:[{}],scan_time:'2026-12-17 19:36'}});
  await c.viewCached('20');
  assert.match(msg.innerHTML,/数据时刻.*12-17.*19:36/);
});
test('scan progress follows the stream and restores the divider on zero hits or rejection',async()=>{
  const c=scene(),bar=c.$('prog-bar'),events={},msg=c.$('scan-msg');
  Object.assign(c,{API:'',sndScan:noop,setInterval:()=>1,clearInterval:noop,
    EventSource:class {addEventListener(k,fn){events[k]=d=>fn({data:JSON.stringify(d)})}close(){}},
    api:async()=>({started:true})});
  await c.startScan('auction2');
  assert.equal(bar.style.width,'0%');
  events.init({running:true,progress:1,total:4});
  assert.equal(bar.style.width,'25%');
  events.progress({progress:3,total:5,msg:'3 / 5'});
  assert.equal(bar.style.width,'60%');
  events.done({count:0});
  assert.equal(bar.style.width,'100%');
  assert.match(msg.innerHTML,/无结果，双击再次选股/);
  c.api=async()=>({started:false,msg:'启动失败'});
  await c.startScan('20');
  assert.equal(bar.style.width,'100%');
  assert.match(msg.innerHTML,/启动失败/);
});
test('poll fallback and batch cancellation return to a full bar, preserving actual errors',async()=>{
  const c=scene(),bar=c.$('prog-bar'),msg=c.$('scan-msg');
  let poll,scan;
  Object.assign(c,{api:async()=>({scan}),setInterval:fn=>{poll=fn;return 1},clearInterval:noop,
    sndScan:noop,rbSet:noop,BATCH_LABEL:{'20':'趋势反转'}});
  for(const error of [null,'扫描异常']){
    c.startScanPoll();
    scan={running:true,progress:1,total:2};
    await poll();assert.equal(bar.style.width,'50%');
    scan={done:true,running:false,result_count:0,error};
    await poll();assert.equal(bar.style.width,'100%');
    assert.match(msg.innerHTML,error?/扫描异常/:/无结果，双击再次选股/);
  }
  const batch=c._batch={i:0,list:['20','55']};
  c.poolMeter484(batch,0);assert.equal(bar.style.width,'0%');
  c.poolMeter484(batch,0.5);assert.equal(bar.style.width,'25%');
  c._batch=null;c.poolMeter484(null);assert.equal(bar.style.width,'100%');
  c.poolMeter484(batch,1);assert.equal(bar.style.width,'100%');
});

test('auction grade ordering keeps manual sorts until changing mode',()=>{
  const c={window:{},AUC_GRADES:['核心','强选','潜力','推荐','观察','谨慎','回避'],
    isAucMode:m=>m==='auction'||m==='auction2',renderTable:noop};
  vm.runInNewContext(['aucGradeCompare','aucGradeCounts','aucGradeColor','aucRestoreOrder','sortResetIfModeChanged'].map(extract).join('\n'),c);
  c.window._scanMode='auction';
  c.sortResetIfModeChanged('auction');
  assert.equal(c.sortCol,'aucGrade');
  const rows=['回避','强选','观察','核心','强选'].map((verdict_tx,i)=>({verdict_tx,auct_pct:i}));
  assert.deepEqual(rows.sort(c.aucGradeCompare).map(x=>x.auct_pct),[3,4,1,2,0]);
  c.AUC_GRADE_COLORS=[];
  assert.match(c.aucGradeCounts(rows),/核心 <b>1.*强选 <b>2.*潜力 <b>0/);
  c.sortCol='vol_ratio';
  c.sortResetIfModeChanged('auction');
  assert.equal(c.sortCol,'vol_ratio');
  c.aucRestoreOrder();
  assert.equal(c.sortCol,'aucGrade');
  c.sortResetIfModeChanged('auction2');
  assert.equal(c.sortCol,'auct_pct');
});

test('auction amount preferences are independent from auction2',()=>{
  const store=new Map([['qt_auc_amt_side','yday']]);
  const c={window:{},AUC_AMT_LS:'qt_auc_amt_side',localStorage:{getItem:k=>store.get(k)}};
  vm.runInNewContext(['hdrAmtKey','hdrAmtRead'].map(extract).join('\n'),c);
  c.hdrAmtRead('auction');
  assert.equal(c.AUC_AMT_SIDE,'now');
  c.hdrAmtRead('auction2');
  assert.equal(c.AUC_AMT_SIDE,'yday');
  store.set(c.hdrAmtKey('auction'),'yday');
  store.set(c.hdrAmtKey('auction2'),'now');
  c.hdrAmtRead('auction');
  assert.equal(c.AUC_AMT_SIDE,'yday');
  c.hdrAmtRead('auction2');
  assert.equal(c.AUC_AMT_SIDE,'now');
});

test('slow auction history response cannot replace a newer filter',async()=>{
  const pending=[],painted=[];
  const c={URLSearchParams,AbortSignal,AUC_HIS:{seq:0,group:'grade',pick:'合计'},mwBody:()=>({querySelector:()=>true}),
    mwMet:noop,api:()=>new Promise(resolve=>pending.push(resolve)),aucHisPaint:d=>painted.push(d.pick)};
  vm.runInNewContext(extract('aucHisLoad'),c);
  c.aucHisLoad();
  c.aucHisLoad();
  pending[1]({ok:true,stats:[],pick:'核心'});
  pending[0]({ok:true,stats:[],pick:'观察'});
  await tick();
  assert.deepEqual(painted,['核心']);
});


// 趋势主升历史不碰前台扫描，关闭、切换分组和快速切周期都不能被旧响应反写。
test('trend history keeps the scan gestures, window group and close shortcut',()=>{
  const button=html.match(/<button id="btn-scan-100"[^>]*>/)[0];
  assert.match(button,/onclick="viewCached\('100'\)"/);
  assert.match(button,/ondblclick="startScan\('100'\)"/);
  assert.match(button,/oncontextmenu="return trendHisCtx\(event\)"/);
  assert.match(html,/var MW_BLOCK = \[.*'signal-his-win'/);
  assert.match(html,/\['signal-his-win',trendHisClose\]/);
  const ui={TREND_HIS:{id:'signal-his-win',seq:5,page:3},mwClose:noop,
    mwWin:noop,mwBlockOpen:noop,trendHisLoad:()=>ui.loads++,
    $:()=>({classList:{contains:()=>ui.open}}),loads:0};
  vm.runInNewContext(['trendHisCtx','trendHisClose'].map(extract).join('\n'),ui);
  let prevent=0;
  assert.equal(ui.trendHisCtx({preventDefault(){prevent++},stopPropagation:noop}),false);
  assert.equal(prevent,1);assert.equal(ui.loads,1);assert.equal(ui.TREND_HIS.page,1);
  ui.open=true;ui.trendHisCtx();
  assert.equal(ui.TREND_HIS.seq,6);assert.equal(ui.loads,1);
});
test('trend report isolates overlapping responses and rank drilldown',async()=>{
  const bd={querySelector:()=>({})},requests=[],painted=[];
  const a={id:'signal-his-win',view:'rank',seq:0,days:0,horizon:5,lines:'all',phase:'all',pool:'auto',factor:'base',page:2,pick:'X'};
  const ui={TREND_HIS:a,URLSearchParams,AbortSignal,mwBody:()=>bd,mwMet:noop,mwClose:noop,
    trendHisPaint:d=>painted.push(d.pick),api:path=>new Promise(resolve=>requests.push({path,resolve}))};
  vm.runInNewContext(['trendHisLoad','trendHisChange','trendHisClose'].map(extract).join('\n'),ui);
  const first=ui.trendHisLoad(),second=ui.trendHisChange('drill','sync');
  assert.match(requests[0].path,/^\/api\/100\/history.*rank=1/);
  assert.match(requests[1].path,/group=sync/);
  assert.equal(a.page,1);assert.equal(a.pick,'合计');assert.equal(a.view,'groups');
  requests[1].resolve({ok:true,stats:[],page:1,pick:'合计'});await second;
  requests[0].resolve({ok:true,stats:[],page:1,pick:'旧'});await first;
  assert.deepEqual(painted,['合计']);
  const third=ui.trendHisChange('horizon','10');ui.trendHisClose();
  requests[2].resolve({ok:true,stats:[],page:1,pick:'已关闭'});await third;
  assert.deepEqual(painted,['合计']);
});


test('stock history menus keep existing scan gestures and request the current lane',async()=>{
  for(const mode of ['55','20','ai','smart','dragon','glue','rebound','wave']){
    const button=html.split('\n').find(l=>l.includes('id="btn-scan-'+mode+'"'));
    for(const js of ["viewCached('"+mode+"')","startScan('"+mode+"')","trendHisCtx(event,'"+mode+"')"]){
      assert.ok(button.includes(js),js);
    }
  }
  const a={id:'test',mode:'dragon',view:'groups',seq:0,factor:'heat',page:3,pick:'X'};
  const q=[],ui={TREND_HIS:a,URLSearchParams,AbortSignal,mwBody:()=>({querySelector:noop}),
    mwMet:noop,trendHisPaint:noop,api:path=>{
      q.push(path);
      return Promise.resolve({ok:true,stats:[],page:1,pick:'合计',group:'signal',lane:'pullback'});
    }};
  vm.runInNewContext(['trendHisLoad','trendHisChange'].map(extract).join('\n'),ui);
  await ui.trendHisChange('lane','pullback');
  assert.match(q[0],/^\/api\/dragon\/history\?lane=pullback/);
  assert.ok(!q[0].includes('heat'));
  assert.equal(a.factor,'signal');
  assert.equal(a.page,1);
});

test('industry and concept member lists enlarge only the table and keep stock links',()=>{
  const ctx={B_COL:{},bEsc:String,bPct:String,bPctCol:noop,bScoreCol:noop,boardKindLabel:()=>ctx.kind};
  vm.runInNewContext(extract('boardFocusBodyHtml'),ctx);
  for(const kind of ['行业','概念']){
    ctx.kind=kind;
    const rows=Array.from({length:201},()=>({code:'002696',name:'百洋股份',score:84}));
    const [cards,table]=ctx.boardFocusBodyHtml({},{members:rows}).split('class="board-members"');
    assert.ok(cards.includes('本'+kind+'三龙头'));
    assert.equal((table.match(/<tr onclick=/g)||[]).length,200);
    assert.ok(table.includes("boardPickStock('002696')"));
    assert.ok(table.includes('font-size:18px'));
    assert.ok(table.includes('共 201 只'));
    assert.ok(table.includes('position:sticky'));
  }
  assert.match(html,/\.board-members table\{[^}]*font-size:20px/);
});

test('light text, quote and indicator colors remain readable on light surfaces',()=>{
  const css=html.match(/html\[data-theme="light"\]\s*\{[^}]*--bg0:[^}]+\}/)[0];
  const tokens=Object.fromEntries([...css.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\s*;/gi)].map(m=>[m[1],m[2]]));
  function luminance(rgb){
    const [r,g,b]=rgb.substring(1).match(/../g).map(h=>{
      const n=parseInt(h,16)/255;
      return n<=.04045?n/12.92:((n+.055)/1.055)**2.4;
    });
    return .2126*r+.7152*g+.0722*b;
  }
  const bg=['bg1','bg2','bg3','win','tip-bg'].map(k=>tokens[k]);
  for(const surface of bg)assert.ok(luminance(surface)>.89,'light surface '+surface);
  assert.ok(luminance(tokens.bg1)>luminance(tokens.bg2)&&luminance(tokens.bg2)>luminance(tokens.bg3));
  assert.ok(luminance(tokens.bg1)>.95 && luminance(tokens.tx0)<.02);
  assert.ok((luminance(tokens['on-accent'])+.05)/(luminance(tokens.cyan)+.05)>=4.5);
  const tbl=html.match(/html\[data-theme="light"\] #result-table\{[^}]*--rt-head:[^}]*\}/)[0];
  for(const k of ['sel','over','focus'])bg.push(tbl.match(new RegExp('--rt-'+k+':(#[0-9a-f]{6})'))[1]);
  const names='tx0 tx1 tx2 tx3 up dn gold cyan green red orange purple pink lyellow lgreen mode-purple ma5 ma10 ma21 ma55 ma120 ma250 kl-axis'.split(' ');
  const rainbow=css.match(/--rainbow:linear-gradient\([^;]+\)/)[0].match(/#[0-9a-f]{6}/g);
  assert.ok(rainbow.length>=6);
  for(const ink of [...names.map(k=>tokens[k]),...rainbow]){
    for(const surface of bg)assert.ok((luminance(surface)+.05)/(luminance(ink)+.05)>=4.5,ink+' on '+surface);
  }
  assert.equal(tokens.up,tokens.red);
  assert.equal(tokens.dn,tokens.green);
  assert.equal(new Set(['5','10','21','55','120','250'].map(k=>tokens['ma'+k])).size,6);
});


test('copy only the six stock digits, preserving zeros and rejecting unrelated values',()=>{
  const ctx={};
  vm.runInNewContext(['bareCode','stockCopyCode'].map(extract).join('\n'),ctx);
  for(const code of ['000001','SZ000001','sz000001','000001.sz',' 000001.SZ '])
    assert.equal(ctx.stockCopyCode(code),'000001');
  for(const code of ['SH600519','BJ920001','BZ830000','600519.SH'])
    assert.equal(ctx.stockCopyCode(code),code.match(/\d{6}/)[0]);
  for(const bad of ['','sh60051',null,'1234567','20261219','000001.X','SH000001.SH','涨幅 600519','index:000001'])
    assert.equal(ctx.stockCopyCode(bad),'');
});
test('copy uses plain text and cleans up the fallback on both success and failure',async()=>{
  const calls=[],listeners=new Set();
  const document={
    addEventListener:(name,fn)=>listeners.add(fn),removeEventListener:(name,fn)=>listeners.delete(fn),
    execCommand:cmd=>{
      assert.equal(cmd,'copy');
      listeners.forEach(fn=>fn({preventDefault:noop,clipboardData:{setData:(type,v)=>calls.push([type,v])}}));
      return true;
    }
  };
  const ctx={document,navigator:{clipboard:{writeText:async v=>calls.push(v)}}};
  vm.runInNewContext(extract('writeStockCode'),ctx);
  assert.equal(await ctx.writeStockCode(''),false);
  assert.equal(await ctx.writeStockCode('000001'),true);
  ctx.navigator.clipboard.writeText=async()=>{throw Error('blocked')};
  assert.equal(await ctx.writeStockCode('600519'),true);
  assert.equal(listeners.size,0);
  delete ctx.navigator.clipboard;
  document.execCommand=()=>{throw Error('blocked')};
  assert.equal(await ctx.writeStockCode('600520'),false);
  assert.equal(listeners.size,0);
  assert.deepEqual(calls,['000001',['text/plain','600519']]);
});


test('stock row double click copies once, cancels the popup, and rejects a changed ticker',async()=>{
  const handlers={},writes=[],timers=new Set(),opened=[];
  const doc={
    addEventListener:(k,fn)=>handlers[k]=fn,body:{appendChild:noop},
    createElement:()=>({style:{},setAttribute:noop})
  };
  const ctx={document:doc,writeStockCode:async c=>{writes.push(c);return true},
    setTimeout:fn=>{timers.add(fn);return fn},clearTimeout:fn=>timers.delete(fn)};
  const start=html.indexOf('(function bindStockCopy(){');
  assert.ok(start>=0);
  vm.runInNewContext(['bareCode','stockCopyCode','stockCopyRow'].map(extract).join('\n')+
    '\n'+html.slice(start,html.indexOf('\n})();',start)+6),ctx);
  const row={dataset:{stockCode:'SZ000001'},isConnected:true,getClientRects:()=>[1],
    hasAttribute:name=>name==='data-stock-open',onclick:()=>opened.push('popup')};
  const target={closest:s=>s.includes('[data-stock-code]')?row:null};
  function send(type,detail,button=0){
    handlers[type]({target,detail,button,preventDefault:noop,stopPropagation:noop,stopImmediatePropagation:noop});
  }
  function press(n){send('mousedown',n);send('click',n);}
  function flush(){for(const fn of timers)fn();timers.clear();}
  press(1);flush();
  assert.deepEqual(opened,['popup']);
  assert.deepEqual(writes,[]);
  press(1);press(2);send('dblclick',2);await tick();flush();
  assert.deepEqual(opened,['popup']);
  assert.deepEqual(writes,['000001']);
  press(1);row.dataset.stockCode='600519';press(2);send('dblclick',2);
  send('dblclick',2,2);await tick();flush();
  assert.deepEqual(writes,['000001']);
  assert.deepEqual(opened,['popup']);
});

