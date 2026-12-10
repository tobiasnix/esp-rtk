// SPDX-License-Identifier: AGPL-3.0-only
// Actual bundled controllers, synthetic local routes only. No board/caster traffic.
const assert=require('assert'),fs=require('fs');
const {createMockBoard}=require('./lib/mock-board'),audits=require('./lib/audits'),visual=require('./lib/visual');
const pendingVisualStates=[
 {name:'diag.log-errors',route:'device/diagnostics/log',ready:'.log-console',landmarks:['.log-layout'],fixture:mock=>{mock.logLevels=true;mock.status.log_counts={total:7,error:4,warn:2};}},
 {name:'diag.rtcm-stale',route:'device/diagnostics/rtcm',ready:'.diag-rtcm-state',landmarks:['.diag-rtcm-state'],fixture:mock=>{mock.rtcmOverride={stale:true,epoch_age_sec:60};}},
 {name:'diag.recorder',route:'device/diagnostics/field',ready:'.field-diagnostics-card',landmarks:['.field-diagnostics-card'],fixture:()=>{}},
 {name:'diag.console',route:'device/diagnostics/console',ready:'.module-console',landmarks:['.module-console'],fixture:()=>{}}
];
require("./lib/visual-other-seeds").strengthen(pendingVisualStates,require("./lib/visual-other-seeds").diag);
pendingVisualStates.push(...require("./lib/visual-other-diag").states());
async function assertFilterMarkContrast(page,index){
 const paint=await page.locator('.filter-chips button').nth(index).evaluate(button=>{
  const mark=button.querySelector('.kit-mark[data-state="fail"],.kit-mark[data-state="warn"]'),svg=mark.querySelector('svg'),parse=value=>value.match(/[\d.]+/g).slice(0,3).map(Number),lum=rgb=>rgb.map(value=>{value/=255;return value<=.04045?value/12.92:((value+.055)/1.055)**2.4;}).reduce((sum,value,i)=>sum+value*[.2126,.7152,.0722][i],0),ink=getComputedStyle(svg).stroke,surface=getComputedStyle(button).backgroundColor,a=lum(parse(ink)),b=lum(parse(surface));
  return {ink,surface,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),path:svg.querySelector('path').getAttribute('d'),mark:mark.dataset.state,selected:button.getAttribute('aria-pressed')};
 });
 assert.equal(paint.selected,'true');assert(paint.path&&paint.mark===(index===1?'fail':'warn'),'native error/warning glyph retained');assert(paint.ratio>=3,'selected filter glyph contrasts against its actual surface: '+JSON.stringify(paint));return paint;
}
async function filterPresentation(browser,html){
 for(const theme of ['light','dark','high-contrast']){
  const mock=createMockBoard({html});mock.logLevels=true;const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage();await context.addInitScript(theme=>{localStorage.setItem('rtk-theme',theme);},theme);await context.route('http://local.test/**',mock.fixture);
  try{await page.goto('http://local.test/#device/diagnostics/log');await page.waitForSelector('.log-entry');const chips=page.locator('.filter-chips button');for(const index of [1,2]){await chips.nth(index).click();await assertFilterMarkContrast(page,index);assert.equal(await page.locator('.log-entry').count(),1);assert.equal(await page.locator(index===1?'.log-entry.error':'.log-entry.warn').count(),1);}await chips.first().click();assert.equal(await page.locator('.log-entry').count(),3);}finally{await context.close();}
 }
}
async function openFieldMenu(page){const more=page.locator('.field-diagnostics-card').getByRole('button',{name:new RegExp('^('+I18N.dictionaries.en['diag.more']+'|'+I18N.dictionaries.de['diag.more']+')$')});if(await more.getAttribute('aria-expanded')!=='true')await more.click();}
async function assertRecorderReasons(page,running){
 // Unit D: the field log is a kit button in the "⋯" menu; while the recorder runs it is disabled with that state as its reason.
 await openFieldMenu(page);const card=page.locator('.field-diagnostics-card'),marker=card.locator('select'),download=card.getByRole('button',{name:/^Download field log/});
 assert.equal(await marker.isDisabled(),!running);assert.equal(await download.isDisabled(),running);
 const id=await marker.getAttribute('aria-describedby');assert.equal(id,running?null:'field-diagnostics-state','the marker field carries the state as reason only while disabled');
 if(!running){const reason=page.locator('#'+id);assert(await reason.isVisible());assert((await reason.innerText()).includes('Field diagnostics stopped'));}
 const why=download.locator('.kit-reason');assert.equal(await why.isVisible(),running);if(running)assert.equal(await why.innerText(),'Field diagnostics running');else assert.equal(await download.getAttribute('aria-describedby'),null,'enabled control does not retain a stale eligibility reason');
}
// ---- unit A (#120): page, tabs, the session's recorder owner (synthetic device, every request can be held) ----
const FD='/api/field-diagnostics';
async function diagWorld(browser){
 const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true}),page=await context.newPage();
 const w={mock,context,page,errors:[],requests:[],downloads:[],rules:[],logs:0,gnss:{status:200,body:'synthetic accepted'},fail:null,caseId:0,
  field:{enabled:false,segments:2,stored_bytes:300,limit_bytes:1048576,samples_this_boot:7,dropped_events:0,dropped_nmea:0,dropped_rtcm_bytes:0,error:null}};
 page.on('pageerror',e=>w.errors.push(e.message));page.on('download',d=>w.downloads.push(d));page.setDefaultTimeout(10000);await page.clock.install();
 // hold(method,path,once) holds matching requests until release(); release('abort') aborts them; once holds only the next one.
 w.hold=(method,path,once=false)=>{const rule={method,path,once,waiting:[]};w.rules.push(rule);return how=>{const at=w.rules.indexOf(rule);if(at>=0)w.rules.splice(at,1);rule.waiting.splice(0).forEach(fn=>fn(how));};};
 w.count=(method,path)=>w.requests.filter(row=>row[0]===method&&row[1]===path).length;
 await page.route('**/*',async route=>{const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();w.requests.push([method,path,url.search]);if(path==='/api/ui/live'&&w.liveHold)await w.liveHold;
  // appHook: test access inserted before the closing })(); of the served app.js copy, never in src/*.js or app.js.
  if(path==='/app.js'&&w.appHook){const source=fs.readFileSync('app.js','utf8'),served=source.replace(/\}\)\(\);\n$/,w.appHook+'})();\n');assert.notEqual(served,source,'app.js test access inserted');return route.fulfill({contentType:'application/javascript',body:served}).catch(()=>{});}
  const snapshot={...w.field},status=path==='/status'?{...mock.status,field_diagnostics:snapshot}:null,logName=path==='/api/log'?['first','second','third'][w.logs++]||'later':null,rule=w.rules.find(r=>r.method===method&&r.path===path);
  let how;if(rule){if(rule.once)w.rules.splice(w.rules.indexOf(rule),1);how=await new Promise(resolve=>rule.waiting.push(resolve));}
  if(how==='abort')return route.abort().catch(()=>{});
  const json=(body,code=200)=>route.fulfill({status:code,contentType:'application/json',body:JSON.stringify(body)}).catch(()=>{});
  if(status)return json(status);
  if(path===FD){if(method==='GET')return json(snapshot);const body=route.request().postDataJSON();if(w.fail){const code=w.fail;w.fail=null;if(body.action==='delete')w.field={...w.field,segments:1,stored_bytes:100,error:'delete_failed'};return json({error:'diagnostics_storage_error'},code);}
   if(body.action==='start')w.field={...w.field,enabled:true};if(body.action==='stop')w.field={...w.field,enabled:false};if(body.action==='delete')w.field={...w.field,segments:0,stored_bytes:0,freed_bytes:300};return json(w.field);}
  if(path==='/api/log')return json({generation:1,cursor:'1:'+w.logs,entries:[{seq:w.logs,elapsed_sec:1,level:'INFO',source:'SYNTH',message:'synthetic entry '+logName}],has_more:false});
  if(path==='/gnss')return route.fulfill(method==='GET'?{contentType:'text/plain',body:'synthetic responses'}:{status:w.gnss.status,contentType:'text/plain',body:w.gnss.body}).catch(()=>{});
  if(path===FD+'/export')return route.fulfill({contentType:'application/x-ndjson',body:'{"synthetic":true}\n'}).catch(()=>{});
  if(path==='/api/ntrip/sourcetable')return json(w.source||{});
  if(path==='/api/diagnostics')return route.fulfill(w.supportStatus?{status:w.supportStatus,contentType:'application/json',body:'{"error":"busy"}'}:{contentType:'application/json',body:'{"synthetic":true}'}).catch(()=>{});
  return mock.fixture(route);
 });
 w.open=async(route,ready='.diagnostics-summary')=>{await page.goto('http://local.test/?unit-a='+ ++w.caseId+'#'+route);if(ready)await page.waitForSelector(ready,{state:'attached'});};
 w.settle=(ms=40)=>page.waitForTimeout(ms);
 w.until=async(test,label)=>{for(let i=0;i<100;i++){if(await test())return;await page.waitForTimeout(20);}throw new Error('timed out: '+label);};
 w.request=(method,path,n)=>w.until(()=>w.count(method,path)>=n,method+' '+path+' #'+n);
 w.tab=name=>page.getByRole('tab',{name:new RegExp('^'+name)}).click();
 w.selected=()=>page.locator('[role=tab][aria-selected=true]').innerText();
 w.panel=index=>page.locator('.diag-panel').nth(index);
 // Unit D: the toggle shows one of Start/Stop, and download/delete live in the "⋯" menu (hidden until opened; the helpers
 // that read a menu item open the menu first).
 w.button=name=>page.locator('.field-diagnostics-card').getByRole('button',{name:new RegExp('^'+name)});
 const inMenu=name=>['Download field log','Delete recordings'].includes(name);
 // D2: the toggle is the card's only primary button; flip(action) checks it shows that action, then taps it.
 w.toggle=()=>page.locator('.field-diagnostics-card button.primary');
 w.flip=async action=>{assert.equal(await w.toggle().count(),1,'one toggle');assert.match(await w.toggle().innerText(),new RegExp('^'+action+' field diagnostics'));await w.toggle().click();};
 w.menu=()=>openFieldMenu(page);w.download=async()=>{await w.menu();return w.button('Download field log');};
 w.state=()=>page.locator('#field-diagnostics-state').innerText();
 w.fieldMark=()=>page.getByRole('tab',{name:/^Field diagnostics/}).locator('.kit-mark').getAttribute('data-state');
 w.reason=async name=>{if(inMenu(name))await w.menu();return w.button(name).locator('.kit-reason').innerText();};
 w.dock=async()=>(await page.locator('#feedback-dock').innerText().catch(()=>'')).trim();
 w.offers=async()=>{const out=[];for(const name of ['Start field diagnostics','Stop field diagnostics','Add marker','Delete recordings']){if(inMenu(name))await w.menu();if(await w.button(name).count()&&await w.button(name).isEnabled())out.push(name.split(' ')[0]);}return out;};
 w.leave=()=>leaveDiagnostics(page);
 w.back=async(focus='field')=>{await page.evaluate(focus=>location.hash='device/diagnostics/'+focus,focus);await page.waitForSelector('.diagnostics-summary',{state:'attached'});};
 w.confirmDelete=async()=>{await w.menu();await w.button('Delete recordings').click();await page.getByRole('dialog').getByRole('button',{name:'Delete recordings',exact:true}).click();};
 return w;
}
async function tabOwner(browser){
 const w=await diagWorld(browser),{page}=w;
 try{
  console.log('diag tab owner');
  // (a) the log read is held, RTCM is chosen, the answer arrives: the log panel stays empty.
  let release=w.hold('GET','/api/log',true);await w.open('device/diagnostics/log');await w.request('GET','/api/log',1);await w.tab('RTCM');await page.waitForSelector('.diag-source-result',{state:'attached'});release();await w.settle();
  assert.equal(await w.panel(0).evaluate(node=>node.childElementCount),0);assert.deepEqual(w.errors,[]);
  // (b) the answer first, then RTCM.
  await w.open('device/diagnostics/log','.log-entry');await w.tab('RTCM');await page.waitForSelector('.diag-source-result',{state:'attached'});assert.equal(await w.panel(0).evaluate(node=>node.childElementCount),0);
  // (c) log (held) -> RTCM -> log; the first answer is released last: only the second pane's entries.
  w.logs=0;let logGets=w.count('GET','/api/log');release=w.hold('GET','/api/log',true);await w.open('device/diagnostics/log');await w.request('GET','/api/log',logGets+1);await w.tab('RTCM');await w.tab('Log');await page.waitForSelector('.log-entry');release();await w.settle();
  assert.deepEqual(await page.locator('.log-entry').allInnerTexts().then(rows=>rows.map(row=>/synthetic entry (\w+)/.exec(row)[1])),['second']);
  // (d) /status held, the user leaves for #device: no summary paints afterwards.
  const statusReads=w.count('GET','/status');release=w.hold('GET','/status',true);await w.open('device/diagnostics',null);await w.request('GET','/status',statusReads+1);await w.leave();release();await w.settle();assert.equal(await page.locator('.diagnostics-summary').count(),0);
  // (e) a tab change writes the route in place.
  await w.open('device/diagnostics/log','.log-console');const length=await page.evaluate(()=>history.length);
  for(const [name,id] of [['RTCM','rtcm'],['Field diagnostics','field'],['Log','log']]){await w.tab(name);assert.equal(await page.evaluate(()=>location.hash),'#device/diagnostics/'+id);assert.match(await w.selected(),new RegExp('^'+name));}
  assert.equal(await page.evaluate(()=>history.length),length);
  // (f) an open sheet refuses the tab change: neither selection nor hash nor panel change.
  await page.locator('.diag-footer .kit-list-row').first().click();await page.waitForSelector('dialog[open]');assert(await page.evaluate(()=>Boolean(history.state&&history.state.rtkSheet)));
  await page.evaluate(()=>[...document.querySelectorAll('[role=tab]')][1].dispatchEvent(new MouseEvent('click',{bubbles:true})));await w.settle();
  assert.match(await w.selected(),/^Log/);assert.equal(await page.evaluate(()=>location.hash),'#device/diagnostics/log');assert.equal(await page.locator('.diag-source-result').count(),0);
  await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();await page.waitForSelector('dialog[open]',{state:'detached'});
  // (g) a tab click while the route is busy navigates through the router instead of switching in place.
  const mounts=w.count('GET','/status');await page.evaluate(()=>document.querySelector('main').setAttribute('aria-busy','true'));await w.tab('RTCM');await w.request('GET','/status',mounts+1);await page.waitForSelector('.diag-source-result',{state:'attached'});assert.equal(await page.evaluate(()=>location.hash),'#device/diagnostics/rtcm');
  // (h) the loading line of an ended pane runs no timer: the emptied panel stays untouched.
  release=w.hold('GET','/api/log',true);await w.open('device/diagnostics/log','.diag-loading');await w.tab('RTCM');await w.until(()=>w.panel(0).evaluate(node=>node.childElementCount===0),'log panel emptied');
  await w.panel(0).evaluate(node=>{window.panelRows=[];new MutationObserver(rows=>panelRows.push(...rows)).observe(node,{attributes:true,childList:true,characterData:true,subtree:true});});await page.clock.fastForward(5000);await w.settle();release();await w.settle();assert.equal(await page.evaluate(()=>panelRows.length),0);
  // (i) every tab shows the four figures with the fixture's values and the time of the read.
  for(const name of ['Log','RTCM','Field diagnostics']){await w.tab(name);assert.equal(await page.locator('.diagnostics-summary article.metric').count(),4);const text=await page.locator('.diagnostics-summary').innerText();assert(text.includes(w.mock.status.fix.fix_status_text||'NO FIX')&&/Snapshot/.test(text),text);}
  // (j) the old console address opens the field tab with the console open; the field address keeps it closed until expanded.
  let reads=w.count('GET','/gnss');await w.open('device/diagnostics/console','.module-console');assert.match(await w.selected(),/^Field diagnostics/);assert.equal(w.count('GET','/gnss'),reads+1);
  reads=w.count('GET','/gnss');await w.open('device/diagnostics/field','.field-diagnostics-card');await w.settle();assert.equal(await page.locator('.module-console').count(),0);assert.equal(w.count('GET','/gnss'),reads);
  await page.locator('.diag-recorder summary').last().click();await page.waitForSelector('.module-console');assert.equal(w.count('GET','/gnss'),reads+1);
  const recorderText=await page.locator('.diag-recorder').innerText();for(const gone of ['Task restarts','Firmware'])assert(!recorderText.includes(gone),gone);assert.equal(await page.locator('.diag-recorder a[href*="maintenance"]').count(),0);
  // (k) a send is held, the tab changes, the answer arrives: nothing is written into the ended pane, no second read.
  await w.open('device/diagnostics/console','.module-console');reads=w.count('GET','/gnss');release=w.hold('POST','/gnss');const sends=w.count('POST','/gnss');await page.getByRole('button',{name:'Send',exact:true}).click();await w.request('POST','/gnss',sends+1);await w.tab('Log');release();await w.settle();await page.clock.fastForward(2000);await w.settle();
  assert.equal(await w.panel(2).evaluate(node=>node.childElementCount),0);assert.equal(w.count('GET','/gnss'),reads);
  // (l) N11: the token is held at the first send, the tab changes, the token arrives: zero POST /gnss; control: one.
  for(const leave of [true,false]){await w.open('device/diagnostics/console','.module-console');const posts=w.count('POST','/gnss'),sessions=w.count('GET','/api/session');release=w.hold('GET','/api/session',true);await page.getByRole('button',{name:'Send',exact:true}).click();await w.request('GET','/api/session',sessions+1);if(leave)await w.tab('Log');release();await w.settle(80);assert.equal(w.count('POST','/gnss'),posts+(leave?0:1),'POST /gnss after the token, pane '+(leave?'ended':'alive'));}
  // (m) #143: a refused command shows its text, the field is free again.
  w.gnss={status:400,body:'Command not permitted'};await w.open('device/diagnostics/console','.module-console');await page.getByRole('button',{name:'Send',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.diag-console [role=status]').textContent.includes('Command not permitted'));await w.until(()=>page.locator('.diag-console input').isEnabled(),'command field free');w.gnss={status:200,body:'synthetic accepted'};
  // (n) the console focus is used once: collapse, Log, Field -> closed, no read; leaving and #device/diagnostics/field -> closed.
  reads=w.count('GET','/gnss');await w.open('device/diagnostics/console','.module-console');assert.equal(w.count('GET','/gnss'),reads+1);await page.locator('.diag-recorder summary').last().click();await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');await w.settle();
  assert.equal(await page.locator('.module-console').count(),0);assert.equal(w.count('GET','/gnss'),reads+1);await w.leave();await w.back('field');await page.waitForSelector('.field-diagnostics-card');await w.settle();assert.equal(await page.locator('.module-console').count(),0);assert.equal(w.count('GET','/gnss'),reads+1);
  // (o) "Load now" refreshes the Log tab's count from the accepted /status answer, like the "All" chip: 3 -> 11.
  w.mock.status.log_counts={total:3,error:0,warn:0,info:3};await w.open('device/diagnostics/log','.log-console');assert.match(await w.selected(),/^Log\s*3$/);
  const loads=w.count('GET','/status');w.mock.status.log_counts={total:11,error:0,warn:0,info:11};await page.getByRole('button',{name:'Load now',exact:true}).click();await w.request('GET','/status',loads+1);
  await w.until(async()=>/^All 11$/.test((await page.locator('.filter-chips button').first().innerText()).trim()),'All 11');assert.match(await w.selected(),/^Log\s*11$/);
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function recorderOwner(browser){
 const w=await diagWorld(browser),{page}=w;
 try{
  console.log('diag recorder owner');
  // (a)/(b) the write is held across a tab change: every recorder action is refused with "Working"; the answer paints.
  for(const [action,running] of [['Start',false],['Stop',true]]){w.field={...w.field,enabled:running,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');const release=w.hold('POST',FD);await w.flip(action);await w.request('POST',FD,1);
   await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');assert.deepEqual(await w.offers(),[]);assert.equal(await w.toggle().count(),1,'one toggle');assert(await w.toggle().isDisabled(),'the toggle waits for the owner');for(const name of [action+' field diagnostics','Delete recordings'])assert.equal(await w.reason(name),'Working',name);
   release();await page.waitForFunction(text=>document.querySelector('#field-diagnostics-state')?.textContent.includes(text),running?'stopped':'running');assert.equal(await w.fieldMark(),running?'off':'ok');w.requests.length=0;}
  // (c) a held read loses against the Start answer that arrives first.
  w.field={...w.field,enabled:false};await w.open('device/diagnostics/field','.field-diagnostics-card');let release=w.hold('GET',FD,true);await page.clock.fastForward(3001);await w.request('GET',FD,2);await w.button('Start field diagnostics').click();await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state')?.textContent.includes('running'));release();await w.settle();assert.match(await w.state(),/running/);
  // (d) the other order: the read answers first, then the held Start: running.
  w.requests.length=0;w.field={...w.field,enabled:false};await w.open('device/diagnostics/field','.field-diagnostics-card');const get=w.hold('GET',FD,true),post=w.hold('POST',FD);await page.clock.fastForward(3001);await w.request('GET',FD,2);await w.button('Start field diagnostics').click();await w.request('POST',FD,1);get();await w.settle();post();await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state')?.textContent.includes('running'));
  // (e) a held delete fails (503) while another tab is open: one dock error, one read-back, "storage error" on return.
  w.requests.length=0;w.field={...w.field,enabled:false,segments:2,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');release=w.hold('POST',FD);await w.confirmDelete();await w.request('POST',FD,1);await w.tab('Log');const gets=w.count('GET',FD);w.fail=503;release();await w.request('GET',FD,gets+1);await w.settle();
  assert.match(await w.dock(),/storage|diagnostics_storage_error/i);await w.tab('Field diagnostics');await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state')?.textContent.includes('storage error'));
  // (f) a held delete, the route is left: no read-back, no success notice.
  w.requests.length=0;w.field={...w.field,segments:2,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');await page.evaluate(()=>document.querySelector('#feedback-dock')&&document.querySelector('#feedback-dock').replaceChildren());release=w.hold('POST',FD);await w.confirmDelete();await w.request('POST',FD,1);await w.leave();const after=w.count('GET',FD);release();await w.settle(80);assert.equal(w.count('GET',FD),after);assert(!/freed|deleted/i.test(await w.dock()));
  // (g) the tab mark follows Start, Stop and an error without another /status read.
  w.field={...w.field,enabled:false,error:null,segments:2};await w.open('device/diagnostics/field','.field-diagnostics-card');const statusReads=w.count('GET','/status');assert.equal(await w.fieldMark(),'off');
  await w.flip('Start');await w.until(async()=>await w.fieldMark()==='ok','mark ok');await w.flip('Stop');await w.until(async()=>await w.fieldMark()==='off','mark off');
  w.field={...w.field,error:'storage'};await page.clock.fastForward(3001);await w.until(async()=>await w.fieldMark()==='fail','mark fail');assert.equal(w.count('GET','/status'),statusReads);
  // (h) the token is held, Start, the route is left, the token arrives: zero POST.
  w.field={...w.field,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');const posts=w.count('POST',FD),sessions=w.count('GET','/api/session');release=w.hold('GET','/api/session',true);await w.button('Start field diagnostics').click();await w.request('GET','/api/session',sessions+1);await w.leave();release();await w.settle(80);assert.equal(w.count('POST',FD),posts);
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function recorderPairs(browser){
 const w=await diagWorld(browser),{page}=w;
 try{
  console.log('diag recorder pairs');
  // (R2)/(R3) a held read and a change, the read's (older) answer last; the tab is re-entered in between.
  for(const [action,running] of [['Start',false],['Stop',true]]){w.requests.length=0;w.field={...w.field,enabled:running,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');const get=w.hold('GET',FD,true);await page.clock.fastForward(3001);await w.request('GET',FD,2);
   await w.flip(action);await w.until(async()=>(await w.state()).includes(running?'stopped':'running'),action+' answered');await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');get();await w.settle();
   assert.match(await w.state(),running?/stopped/:/running/);assert.deepEqual(await w.offers(),running?['Start','Delete']:['Stop','Add']);assert.match(await w.toggle().innerText(),running?/^Start/:/^Stop/);assert.equal(w.count('POST',FD),1);}
  // (R8) the Start answer is lost and so is the read-back: state unknown, nothing offered, "Try again", export blocked; a read ends it.
  w.requests.length=0;w.field={...w.field,enabled:false};await w.open('device/diagnostics/field','.field-diagnostics-card');let post=w.hold('POST',FD),get=w.hold('GET',FD,true);await w.flip('Start');await w.request('POST',FD,1);w.field={...w.field,enabled:true};post('abort');await w.request('GET',FD,2);get('abort');await w.settle();
  const readsBefore=w.count('GET',FD);get=w.hold('GET',FD,true);await w.tab('Log');await w.tab('Field diagnostics');await w.request('GET',FD,readsBefore+1);get('abort');await page.waitForSelector('.field-diagnostics-card');await w.settle();
  assert.equal(await w.fieldMark(),'na');assert.deepEqual(await w.offers(),[]);assert(await w.toggle().isDisabled(),'the toggle offers nothing in S3');assert(await w.button('Try again').isVisible());const download=await w.download();
  assert(await download.isDisabled());assert.match(await w.reason('Download field log'),/^State unknown/);assert.match(await w.state(),/unknown/i);
  await w.button('Try again').click();await w.until(async()=>(await w.state()).includes('running'),'read ends S3');assert.deepEqual(await w.offers(),['Stop','Add']);assert.equal(await w.fieldMark(),'ok');
  // Delete's reason follows the state: "No recordings" only in S0; "Working" while a change runs; the unknown state in S3, also when
  // the last read had no segment (zero segments, Start executes, its answer is lost, the read-back is held).
  w.requests.length=0;w.field={...w.field,enabled:false,segments:0,stored_bytes:0,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');await w.request('GET',FD,1);await w.settle();assert.equal(await w.reason('Delete recordings'),'No recordings');
  post=w.hold('POST',FD);await w.button('Start field diagnostics').click();await w.request('POST',FD,1);await w.settle();assert.equal(await w.reason('Delete recordings'),'Working');
  const segmentReads=w.count('GET',FD);get=w.hold('GET',FD,true);w.field={...w.field,enabled:true,segments:1,stored_bytes:100};post('abort');await w.request('GET',FD,segmentReads+1);await w.until(async()=>await w.fieldMark()==='na','S3');
  assert.match(await w.reason('Delete recordings'),/^State unknown/);get();await w.until(async()=>(await w.state()).includes('running'),'read-back ends S3');assert.equal(await w.reason('Delete recordings'),'Field diagnostics running');
  // (R11) the export holds the slot: nothing is offered, ticks read nothing, the re-entered tab paints "Cancel" at once.
  w.requests.length=0;w.field={...w.field,enabled:false};await w.open('device/diagnostics/field','.field-diagnostics-card');const exportHold=w.hold('GET',FD+'/export');await (await w.download()).click();await w.request('GET',FD+'/export',1);
  const reads=w.count('GET',FD);await page.clock.fastForward(9001);await w.settle();assert.equal(w.count('GET',FD),reads);assert.deepEqual(await w.offers(),[]);
  await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');assert(await page.locator('.field-diagnostics-card .diag-transfer').getByRole('button',{name:'Cancel',exact:true}).isVisible());assert.equal(w.count('GET',FD),reads);
  exportHold();await page.waitForSelector('dialog[open]');await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();await w.until(async()=>(await w.offers()).includes('Start'),'export released');assert.equal(w.downloads.length,0);
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function recorderSession(browser){
 const w=await diagWorld(browser),{page}=w;
 const away={navigation:async()=>{await w.leave();await w.back('field');},'hide/show':async()=>{await hideShow(page);await page.waitForSelector('.diagnostics-summary',{state:'attached'});}};
 try{
  console.log('diag recorder session');
  // (a)/(b) N10: a held Start (Stop) outlives its page; the new page's /status still says otherwise; nothing can be sent twice.
  for(const [action,running,exit] of [['Start',false,'navigation'],['Stop',true,'hide/show']]){w.requests.length=0;w.field={...w.field,enabled:running,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');const release=w.hold('POST',FD);await w.flip(action);await w.request('POST',FD,1);
   await away[exit]();await page.waitForSelector('.field-diagnostics-card');assert.equal(await w.toggle().count(),1,'one toggle');assert.match(await w.toggle().innerText(),new RegExp('^'+action));assert.equal(await w.reason(action+' field diagnostics'),'Working');assert.deepEqual(await w.offers(),[]);await w.toggle().click({force:true});await w.settle();assert.equal(w.count('POST',FD),1);
   release();await w.until(async()=>(await w.state()).includes(running?'stopped':'running'),action+' arrives');assert.equal(w.count('POST',FD),1,exit);assert.match(await w.toggle().innerText(),running?/^Start/:/^Stop/);}
  // (c) a held marker, the route is left and not re-entered: no notice; on return: running.
  w.field={...w.field,enabled:true};await w.open('device/diagnostics/field','.field-diagnostics-card');await page.evaluate(()=>document.querySelector('#feedback-dock')&&document.querySelector('#feedback-dock').replaceChildren());let release=w.hold('POST',FD);const marks=w.count('POST',FD);await w.button('Add marker').click();await w.request('POST',FD,marks+1);await w.leave();release();await w.settle(80);assert(!/marker/i.test(await w.dock()));await w.back('field');await w.until(async()=>(await w.state()).includes('running'),'running on return');
  // (d) a held delete across hide/show: 0 segments shown, no notice, one POST.
  w.requests.length=0;w.field={...w.field,enabled:false,segments:2};await w.open('device/diagnostics/field','.field-diagnostics-card');await page.evaluate(()=>document.querySelector('#feedback-dock')&&document.querySelector('#feedback-dock').replaceChildren());release=w.hold('POST',FD);await w.confirmDelete();await w.request('POST',FD,1);await away['hide/show']();release();
  await w.until(async()=>/^0\.00 \//.test(await page.locator('.field-diagnostics-card .muted').first().innerText()),'0 MB shown');assert(!/freed|deleted/i.test(await w.dock()));assert.equal(w.count('POST',FD),1);
  // (e) the token is held, hide/show, the token arrives: no POST; Start is offered again after the read.
  w.requests.length=0;w.field={...w.field,enabled:false,segments:2};await w.open('device/diagnostics/field','.field-diagnostics-card');release=w.hold('GET','/api/session',true);await w.flip('Start');await w.request('GET','/api/session',1);await away['hide/show']();release();await w.settle(80);assert.equal(w.count('POST',FD),0);await w.until(async()=>(await w.offers()).includes('Start'),'Start offered again');
  // (f) S3 survives the page: Start answer and read-back are lost; leave and return with a held /status: nothing offered; release: running.
  w.requests.length=0;await w.open('device/diagnostics/field','.field-diagnostics-card');let post=w.hold('POST',FD),get=w.hold('GET',FD,true);await w.flip('Start');await w.request('POST',FD,1);w.field={...w.field,enabled:true};post('abort');await w.request('GET',FD,2);get('abort');await w.until(async()=>await w.fieldMark()==='na','mark unknown');
  await w.leave();await w.settle();const status=w.hold('GET','/status',true);const statusReads=w.count('GET','/status');await page.evaluate(()=>location.hash='device/diagnostics/field');await w.request('GET','/status',statusReads+1);await w.settle();assert.equal(await page.locator('.field-diagnostics-card').count(),0);status();await page.waitForSelector('.field-diagnostics-card');await w.until(async()=>(await w.state()).includes('running'),'running after the read');assert.deepEqual(await w.offers(),['Stop','Add']);assert.match(await w.toggle().innerText(),/^Stop field diagnostics/);
  // (g) the export ends with its page: leave during the export, return: Start offered, nothing downloaded.
  w.requests.length=0;w.field={...w.field,enabled:false};await w.open('device/diagnostics/field','.field-diagnostics-card');release=w.hold('GET',FD+'/export');await (await w.download()).click();await w.request('GET',FD+'/export',1);await w.leave();await w.back('field');await w.until(async()=>(await w.offers()).includes('Start'),'Start after the page ended');release();await w.settle(80);assert.equal(w.downloads.length,0);assert.equal(await page.locator('dialog[open]').count(),0);
  // (h) re-entering the tab during the export paints at once with "Cancel" and reads nothing until the export ends.
  w.requests.length=0;await w.open('device/diagnostics/field','.field-diagnostics-card');release=w.hold('GET',FD+'/export');await (await w.download()).click();await w.request('GET',FD+'/export',1);const gets=w.count('GET',FD);
  await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');assert(await page.locator('.field-diagnostics-card .diag-transfer').getByRole('button',{name:'Cancel',exact:true}).isVisible());await page.clock.fastForward(6001);await w.settle();assert.equal(w.count('GET',FD),gets);
  await page.locator('.field-diagnostics-card .diag-transfer').getByRole('button',{name:'Cancel',exact:true}).click();release();await w.until(async()=>w.count('GET',FD)>gets||(await w.offers()).includes('Start'),'reads resume after the export');
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function pollLedger(browser){
 const w=await diagWorld(browser),{page,mock}=w,logUrls=()=>w.requests.filter(row=>row[1]==='/api/log'&&/cursor=/.test(row[2])).map(row=>row[2]),logReads=()=>logUrls().length;
 const fieldReads=()=>w.count('GET',FD),scroll=()=>page.locator('.log-head [role=switch] small:not(.kit-reason)').innerText(),paused=()=>page.locator('.diag-paused').innerText();
 const text={unknown:'Paused until the device reports a current state',paused:'Paused while a line or a measurement is recording'};
 const idle=()=>{w.liveHold=null;mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});};
 const ticks=async(n,ms)=>{for(let i=0;i<n;i++){await page.clock.fastForward(ms);await w.settle();}};
 const fresh=async()=>{idle();await ticks(1,5001);await w.settle(60);};
 const auto=()=>page.getByRole('switch',{name:/^Live/});
 try{
  console.log('diag poll ledger');
  // Abort listeners per living signal, for (r): added minus removed; a signal that aborted no longer counts.
  await page.addInitScript(()=>{const registry=new Map(),add=AbortSignal.prototype.addEventListener,remove=AbortSignal.prototype.removeEventListener;
   AbortSignal.prototype.addEventListener=function(type,fn,options){if(type==='abort'){if(!registry.has(this))registry.set(this,new Set());registry.get(this).add(fn);}return add.call(this,type,fn,options);};
   AbortSignal.prototype.removeEventListener=function(type,fn,options){if(type==='abort'&&registry.has(this))registry.get(this).delete(fn);return remove.call(this,type,fn,options);};
   window.__abortListeners=()=>{let n=0;for(const [signal,set] of registry)if(!signal.aborted)n+=set.size;return n;};});
  // (a) no live state at all: zero automatic reads; the reason at the live switch and in the field pane.
  w.liveHold=new Promise(()=>{});await w.open('device/diagnostics/log','.log-console');let logs=logReads();await ticks(3,5001);assert.equal(logReads(),logs);assert.equal(await scroll(),text.unknown);
  await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');let fields=fieldReads();await ticks(3,3001);assert.equal(fieldReads(),fields);assert.equal(await paused(),text.unknown);
  // (c) a fresh idle frame: one read per tick from the next tick on.
  await w.open('device/diagnostics/log','.log-console');await fresh();logs=logReads();await ticks(2,5001);assert.equal(logReads(),logs+2);assert.equal(await scroll(),'New entries every 5 s');
  // (b)/(d) the frames stop: once the last one is older than 6 s, no read; frames again: reads resume.
  w.liveHold=new Promise(()=>{});await ticks(2,5001);logs=logReads();await ticks(2,5001);assert.equal(logReads(),logs);assert.equal(await scroll(),text.unknown);
  await fresh();logs=logReads();await ticks(2,5001);assert(logReads()>=logs+1,'reads resume');
  // (e) a recording in the live frame pauses with its reason; its end resumes.
  mock.live.active_line={state:'recording'};await ticks(1,5001);logs=logReads();await ticks(2,5001);assert.equal(logReads(),logs);assert.equal(await scroll(),text.paused);
  await fresh();logs=logReads();await ticks(2,5001);assert(logReads()>=logs+1,'reads resume after the recording');
  // (f) the answer before Live off: its entries stay.
  let count=await page.locator('.log-entry').count();await ticks(1,5001);await w.until(async()=>await page.locator('.log-entry').count()>count,'entry appended');await auto().click();count=await page.locator('.log-entry').count();assert(count>0);await auto().click();
  // (g) Live off before the answer: nothing appended, the panel stays, the next run reads from the same cursor.
  let release=w.hold('GET','/api/log',true);logs=logReads();await ticks(1,5001);await w.until(()=>logReads()>logs,'held read');let url=logUrls().slice(-1)[0];count=await page.locator('.log-entry').count();
  await auto().click();release();await w.settle(80);assert.equal(await page.locator('.log-entry').count(),count);assert(await page.locator('.log-console').isVisible());await auto().click();await ticks(1,5001);assert.equal(logUrls().slice(-1)[0],url,'same cursor');
  // (h) the same with a recording start instead of Live off.
  release=w.hold('GET','/api/log',true);logs=logReads();await ticks(1,5001);await w.until(()=>logReads()>logs,'held read');url=logUrls().slice(-1)[0];count=await page.locator('.log-entry').count();
  mock.live.active_line={state:'recording'};await ticks(1,5001);release();await w.settle(80);assert.equal(await page.locator('.log-entry').count(),count);await fresh();await ticks(1,5001);assert.equal(logUrls().slice(-1)[0],url,'same cursor after the recording');
  // (n) a held automatic read fails after Live off: no error line.
  release=w.hold('GET','/api/log',true);logs=logReads();await ticks(1,5001);await w.until(()=>logReads()>logs,'held read');await auto().click();release('abort');await w.settle(80);assert(await page.locator('.log-layout [role=status] .kit-callout').evaluate(node=>node.hidden),'no failure line');await auto().click();
  // (q) Live off with a fresh idle gate: two complete 5-s ticks read nothing; switched on again, the next tick reads.
  await fresh();await auto().click();logs=logReads();await ticks(2,5001);assert.equal(logReads(),logs,'no automatic read while Live is off');assert.equal(await auto().getAttribute('aria-checked'),'false');assert.equal(await page.locator('.diag-scroll').innerText(),'Live off');await auto().click();await ticks(1,5001);assert.equal(logReads(),logs+1,'the next tick reads again');
  // (r) 30 runs started by a tick and stopped by Live off: the abort listeners on living signals stay bounded.
  await w.settle(80);const listeners=await page.evaluate(()=>window.__abortListeners());for(let i=0;i<30;i++){await ticks(1,5001);await auto().click();await auto().click();}await w.settle(80);
  const after=await page.evaluate(()=>window.__abortListeners());assert(after-listeners<=5,'abort listeners bounded: '+listeners+' -> '+after);
  // (k) "Load now": the log, then /status; the snapshot time follows the successful read.
  const statusReads=w.count('GET','/status'),snapshot=await page.locator('.diag-snapshot').innerText();await page.clock.fastForward(61000);await w.settle();await page.getByRole('button',{name:'Load now',exact:true}).click();await w.request('GET','/status',statusReads+1);await w.until(async()=>await page.locator('.diag-snapshot').innerText()!==snapshot,'snapshot time moves');
  // (i)/(m) field: an automatic read is held, a recording starts and ends again, the answer is dropped without an error.
  w.field={...w.field,enabled:false,error:null};await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');await fresh();await page.evaluate(()=>document.querySelector('#feedback-dock')&&document.querySelector('#feedback-dock').replaceChildren());
  release=w.hold('GET',FD,true);fields=fieldReads();await ticks(1,3001);await w.request('GET',FD,fields+1);w.field={...w.field,enabled:true};mock.live.active_line={state:'recording'};await ticks(1,5001);await fresh();release();await w.settle(80);assert.match(await w.state(),/stopped/);assert.equal(await w.dock(),'');
  // (o) a one-off read beats an automatic one: S3, read-back held, "Try again", a tick, the gate closes: the button's read is accepted.
  w.field={...w.field,enabled:false};await fresh();let post=w.hold('POST',FD);const posts=w.count('POST',FD);await w.button('Start field diagnostics').click();await w.request('POST',FD,posts+1);let get=w.hold('GET',FD,true);fields=fieldReads();post('abort');await w.request('GET',FD,fields+1);
  await w.until(async()=>await w.button('Try again').isVisible(),'Try again');w.field={...w.field,enabled:true};await w.button('Try again').click();await ticks(1,3001);mock.live.active_line={state:'recording'};await ticks(1,5001);get('abort');await w.request('GET',FD,fields+2);await w.until(async()=>(await w.state()).includes('running'),'one-off read accepted with the gate closed');assert.equal(await paused(),text.paused);assert.equal(fieldReads(),fields+2,'the automatic tick did not read');
  // (l) silent expiry: no frame after an idle one; 7 s later the reason shows without a packet, the field log is refused, nothing is read.
  w.field={...w.field,enabled:false};await fresh();await ticks(1,3001);w.liveHold=new Promise(()=>{});await page.clock.fastForward(7001);await w.settle(80);fields=fieldReads();assert.equal(await paused(),text.unknown);
  assert(await (await w.download()).isDisabled());assert.equal(await w.reason('Download field log'),text.unknown);await ticks(2,3001);assert.equal(fieldReads(),fields);
  // (p) closed for more than 30 s: no automatic read; leaving the tab and opening it again reads exactly once.
  await ticks(11,3001);assert.equal(fieldReads(),fields);await w.tab('Log');await w.tab('Field diagnostics');await w.request('GET',FD,fields+1);await w.settle(80);assert.equal(fieldReads(),fields+1);
  // (j) the RTCM tab, another route, a hidden document: no automatic read.
  await fresh();await w.tab('RTCM');logs=logReads();fields=fieldReads();await ticks(2,5001);assert.deepEqual([logReads(),fieldReads()],[logs,fields]);
  await w.back('field');await page.waitForSelector('.field-diagnostics-card');await hideShow(page,async()=>{fields=fieldReads();await ticks(2,3001);assert.equal(fieldReads(),fields);});
  await w.leave();logs=logReads();fields=fieldReads();await fresh();await ticks(2,5001);assert.deepEqual([logReads(),fieldReads()],[logs,fields]);
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
// Fix round 1 (R-228): the log pane's reads end with the document (pagehide); a persisted page coming back builds the page
// again; "Load now" while a read runs queues exactly one manual read (and its /status) after it, never after the owner ended.
async function logLifecycle(browser){
 const w=await diagWorld(browser),{page,mock}=w,rows=()=>page.locator('.log-entry').count(),cursors=()=>w.requests.filter(row=>row[1]==='/api/log'&&/cursor=/.test(row[2])).map(row=>new URLSearchParams(row[2]).get('cursor'));
 const tick=async()=>{await page.clock.fastForward(5001);await w.settle();},load=()=>page.getByRole('button',{name:'Load now',exact:true}),statuses=()=>w.count('GET','/status');
 const fresh=async()=>{w.liveHold=null;mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});await tick();await w.settle(60);};
 const transition=(type,persisted)=>page.evaluate(([type,persisted])=>dispatchEvent(new PageTransitionEvent(type,{persisted})),[type,persisted]);
 const clearDock=()=>page.evaluate(()=>document.querySelector('#feedback-dock')&&document.querySelector('#feedback-dock').replaceChildren());
 try{
  console.log('diag log lifecycle');
  // (a) an automatic read is held, pagehide, the answer arrives: no rows, no feedback, no further read; "Load now" is inert.
  await w.open('device/diagnostics/log','.log-entry');await fresh();await tick();let n=await rows(),reads=cursors().length,release=w.hold('GET','/api/log',true);await tick();await w.until(()=>cursors().length>reads,'held automatic read');
  await clearDock();await transition('pagehide',true);release();await w.settle(80);assert.equal(await rows(),n,'no rows after pagehide');assert.equal(await w.dock(),'','no feedback after pagehide');
  reads=w.count('GET','/api/log');let status=statuses();await tick();await tick();await load().click({force:true}).catch(()=>{});await w.settle(80);assert.equal(w.count('GET','/api/log'),reads,'no read after pagehide');assert.equal(statuses(),status,'no /status after pagehide');
  // (b) the persisted page comes back: one fresh page with its own /status and log read; it reads again per tick.
  await transition('pageshow',true);await w.request('GET','/status',status+1);await page.waitForSelector('.log-entry');await w.settle(80);
  assert.equal(await page.locator('.log-layout').count(),1);assert.equal(await page.locator('.diagnostics-summary').count(),1);await fresh();reads=cursors().length;await tick();assert.equal(cursors().length,reads+1,'the rebuilt page reads per tick');
  // (c) automatic read held -> "Load now" three times: nothing sent while busy; after the answer exactly one manual read from
  // the answer's cursor and one /status; rows +2.
  await w.settle(80);n=await rows();reads=cursors().length;status=statuses();release=w.hold('GET','/api/log',true);await tick();await w.until(()=>cursors().length===reads+1,'held automatic read');
  for(let i=0;i<3;i++)await load().click();await w.settle(80);assert.equal(cursors().length,reads+1,'no second read while one runs');const logs=w.logs;release();
  await w.request('GET','/status',status+1);await w.settle(120);assert.deepEqual(cursors().slice(reads),[cursors()[reads],'1:'+logs],'the queued read uses the answer\'s cursor');assert.equal(cursors().length,reads+2,'exactly one queued read');assert.equal(statuses(),status+1,'one /status');assert.equal(await rows(),n+2);
  // (d) "Load now" held -> an automatic tick: no second read; the manual read and its /status complete; the next tick reads on.
  n=await rows();reads=cursors().length;status=statuses();release=w.hold('GET','/api/log',true);await load().click();await w.until(()=>cursors().length===reads+1,'held manual read');await tick();assert.equal(cursors().length,reads+1,'the tick sends nothing while the manual read runs');
  const held=w.logs;release();await w.request('GET','/status',status+1);await w.settle(120);assert.equal(cursors().length,reads+1);assert.equal(statuses(),status+1);assert.equal(await rows(),n+1);
  await tick();assert.deepEqual(cursors().slice(reads+1),['1:'+held],'the next tick reads from the manual answer\'s cursor');assert.equal(statuses(),status+1);assert.equal(await rows(),n+2);
  // (e) a queued read never runs after its owner ended: automatic read held, "Load now", the RTCM tab, the answer.
  reads=w.count('GET','/api/log');status=statuses();release=w.hold('GET','/api/log',true);await tick();await w.request('GET','/api/log',reads+1);await load().click();await w.tab('RTCM');await page.waitForSelector('.diag-source-result',{state:'attached'});release();await w.settle(120);
  assert.equal(w.count('GET','/api/log'),reads+1,'nothing queued runs after the owner ended');assert.equal(statuses(),status);
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function transfers(browser){
 const w=await diagWorld(browser),{page,mock}=w;
 const support=()=>page.locator('.diag-footer .kit-list-row').first(),line=()=>page.locator('.diag-footer .diag-transfer'),fieldLine=()=>page.locator('.field-diagnostics-card .diag-transfer');
 const cause=async(node=line())=>(await node.locator('[data-part=cause]').innerText()).trim(),download=()=>w.button('Download field log');
 const dialogCancel=()=>page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click(),dialogOk=()=>page.getByRole('dialog').getByRole('button',{name:'Download',exact:true}).click();
 const idle=async()=>{w.liveHold=null;mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});await page.clock.fastForward(5001);await w.settle(60);};
 const text={timeout:'The device did not finish in time; nothing was downloaded.',cancelled:'Cancelled; nothing was downloaded.',busy:'The device is busy; try again in a moment.'};
 // The rendered support row once its operation ended: offered again, no reason shown or referenced.
 const rowIdle=async label=>{const row=await support().evaluate(node=>{const why=node.querySelector('.kit-reason');return{disabled:node.getAttribute('aria-disabled'),reason:why.hidden?null:why.textContent,described:node.getAttribute('aria-describedby')};});assert.deepEqual(row,{disabled:'false',reason:null,described:null},label+' '+JSON.stringify(row));};
 try{
  console.log('diag transfers');
  // (a) the support package is held: the seconds run, a second tap starts nothing.
  await w.open('device/diagnostics/log','.log-console');let release=w.hold('GET','/api/diagnostics');await support().click();await w.request('GET','/api/diagnostics',1);await page.clock.fastForward(2100);await w.settle();
  assert.match(await cause(),/· 2 s$/);await support().click({force:true});await w.settle();assert.equal(w.count('GET','/api/diagnostics'),1);
  // (b) the deadline runs to the end of the body: 20 s without the end -> timeout, nothing offered.
  await page.clock.fastForward(18000);await w.settle(80);assert.equal(await cause(),text.timeout);release('abort');assert.equal(await page.locator('dialog[open]').count(),0);
  // (c) Cancel: cancelled, the state form is whole.
  release=w.hold('GET','/api/diagnostics');await support().click();await w.request('GET','/api/diagnostics',2);await line().getByRole('button',{name:'Cancel',exact:true}).click();await w.settle();assert.equal(await cause(),text.cancelled);assert.deepEqual(await audits.auditStateForm(page,'.diag-footer [data-state-form]'),[]);release('abort');await rowIdle('support row after cancel');
  // (d) 503 -> the device is busy.
  w.supportStatus=503;await support().click();await w.until(async()=>await cause()===text.busy,'busy cause');w.supportStatus=null;
  // (e)/(f) the confirmation is open: the row is refused with its reason, a direct start sends nothing; cancelled: no file, no error; a new tap asks again.
  let reads=w.count('GET','/api/diagnostics');await support().click();await page.waitForSelector('dialog[open]');assert.equal(await support().getAttribute('aria-disabled')||String(await support().isDisabled()),'true');await page.evaluate(()=>document.querySelector('.diag-footer .kit-list-row').click());await w.settle();assert.equal(w.count('GET','/api/diagnostics'),reads+1);
  await dialogCancel();await w.settle();assert.equal(w.downloads.length,0);assert(await line().evaluate(node=>node.hidden));await support().click();await page.waitForSelector('dialog[open]');assert.equal(w.count('GET','/api/diagnostics'),reads+2);await dialogCancel();
  // (g) the hand-off fails (no object URL): the failure line, the lock is free, the next tap starts again.
  await page.evaluate(()=>{window.__realObjectURL=URL.createObjectURL;URL.createObjectURL=()=>{throw new Error('synthetic hand-off failure');};});reads=w.count('GET','/api/diagnostics');await support().click();await page.waitForSelector('dialog[open]');await dialogOk();await w.until(async()=>/synthetic hand-off failure/.test(await cause()),'hand-off failure named');
  assert.match(await line().locator('[data-part=state]').innerText(),/not downloaded/);await rowIdle('support row after a failure');await page.evaluate(()=>{URL.createObjectURL=window.__realObjectURL;});await support().click();await page.waitForSelector('dialog[open]');assert.equal(w.count('GET','/api/diagnostics'),reads+2);await dialogCancel();
  // (h) leaving during the request and during the confirmation: no dialog stays, nothing is downloaded, no page error.
  release=w.hold('GET','/api/diagnostics');await support().click();await w.settle();await w.leave();release();await w.settle(80);assert.equal(await page.locator('dialog[open]').count(),0);
  await w.back('log');await support().click();await page.waitForSelector('dialog[open]');await w.leave();await w.settle(80);assert.equal(await page.locator('dialog[open]').count(),0);assert.equal(w.downloads.length,0);
  // (i) the field log takes 9 s: confirmation, no failure line.
  w.field={...w.field,enabled:false,error:null};await w.back('field');await page.waitForSelector('.field-diagnostics-card');await idle();release=w.hold('GET',FD+'/export');await w.menu();await download().click();await w.request('GET',FD+'/export',1);await page.clock.fastForward(9000);await w.settle();
  // (j) while it runs: Start and Delete are refused with a reason (unit D: the field log is being downloaded), no recorder
  // read, also after re-entering the tab.
  assert.deepEqual(await w.offers(),[]);assert.equal(await w.reason('Start field diagnostics'),I18N.dictionaries.en['diag.export_running']);reads=w.count('GET',FD);await w.tab('Log');await w.tab('Field diagnostics');await page.waitForSelector('.field-diagnostics-card');await page.clock.fastForward(6001);await w.settle();assert.equal(w.count('GET',FD),reads);
  release();await page.waitForSelector('dialog[open]');assert(await fieldLine().evaluate(node=>node.hidden));await dialogCancel();await w.until(async()=>(await w.offers()).includes('Start'),'Start after the export');
  // (k) a delete is running: the field log is refused, no export request.
  let exports=w.count('GET',FD+'/export');const deletes=w.count('POST',FD);release=w.hold('POST',FD);await w.confirmDelete();await w.request('POST',FD,deletes+1);assert(await download().isDisabled());assert.equal(await w.reason('Download field log'),'Working');await download().dispatchEvent('click');await w.settle();assert.equal(w.count('GET',FD+'/export'),exports);release();await w.settle(80);
  // (l) a recording line closes the gate: the field log is refused with the pause reason.
  mock.live.active_line={state:'recording'};await page.clock.fastForward(5001);await w.settle(80);assert(await download().isDisabled());assert.match(await w.reason('Download field log'),/recording/);assert.match(await page.locator('.diag-paused').innerText(),/recording/);await download().dispatchEvent('click');await w.settle();assert.equal(w.count('GET',FD+'/export'),exports);await idle();
  // (m) state unknown (S3): the field log is refused, its reason is the unknown state.
  let post=w.hold('POST',FD),get;const posts=w.count('POST',FD);await w.button('Start field diagnostics').click();await w.request('POST',FD,posts+1);get=w.hold('GET',FD,true);post('abort');await w.until(async()=>await w.fieldMark()==='na','S3');
  assert(await download().isDisabled());assert.match(await w.reason('Download field log'),/^State unknown/);assert.match(await w.state(),/unknown/i);w.field={...w.field,enabled:false};get();await w.until(async()=>(await w.offers()).includes('Start'),'S0 again');
  // (n) the gate expired silently (no frame for 7 s): the field log is disabled with the pause reason, a dispatched click sends
  // no export request (unit D: the disabled kit button; lock.begin()'s own gate check is RecorderModel (R11)).
  await idle();w.liveHold=new Promise(()=>{});await page.clock.fastForward(7001);await w.settle(80);assert(await download().isDisabled());assert.match(await w.reason('Download field log'),/^Paused until/);await download().dispatchEvent('click');await w.settle(80);assert.equal(w.count('GET',FD+'/export'),exports);
  // (o) the export answered, its confirmation open, the page is hidden and shown: no dialog, no file, Start offered on the new page.
  await idle();await w.menu();await download().click();await page.waitForSelector('dialog[open]');await hideShow(page);await page.waitForSelector('.field-diagnostics-card');await w.settle(80);assert.equal(await page.locator('dialog[open]').count(),0);assert.equal(w.downloads.length,0);await w.until(async()=>(await w.offers()).includes('Start'),'Start on the new page');
  // (p) a successful hand-off: the file is saved and the row is offered again without a reason.
  await support().click();await page.waitForSelector('dialog[open]');await dialogOk();await w.until(()=>w.downloads.length===1,'support package saved');await w.settle();await rowIdle('support row after a successful hand-off');
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
// Every exit of the lane suites goes through here (N9; lane L6 changes only the landmark in the body).
// ---- unit B (#120): the log tab (toolbar in one row, live switch, level marks, seconds since start, start lines) ----
const I18N=require(require('path').join(__dirname,'..','..','i18n.js'));
const LOG_ROWS=[{seq:0,elapsed_sec:0.4,level:'',source:'',message:'[      0.4] ----- Start: cause synthetic, failed boots 0 | V0'},
 {seq:1,elapsed_sec:1,level:'ERROR',source:'SYNTH',message:'synthetic failure'},{seq:2,elapsed_sec:2.5,level:'WARN',source:'SYNTH',message:'synthetic warning'},
 {seq:3,elapsed_sec:3,level:'INFO',source:'SYNTH',message:'synthetic info'},
 // #142: the stamping firmware (utc = device seconds since 2000, start lines without the raw prefix); the last row is a backward clock step.
 {seq:4,elapsed_sec:5,utc:Date.UTC(2026,10,18,10,22,3)/1000-946684800,level:'',source:'',message:'----- Start: cause synthetic | V1'},
 {seq:5,elapsed_sec:6,utc:Date.UTC(2026,10,18,10,22,4)/1000-946684800,level:'INFO',source:'CLOCK',message:'stamped today'},
 {seq:6,elapsed_sec:7,utc:Date.UTC(2026,10,17,23,59,58)/1000-946684800,level:'INFO',source:'CLOCK',message:'stamped earlier day'}];
async function logWorld(browser,{width=390,height=844,language='en',secure=false}={}){
 const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),context=await browser.newContext({viewport:{width,height},acceptDownloads:true,timezoneId:'UTC'}),page=await context.newPage();
 const w={mock,context,page,errors:[],reads:0,downloads:[],next:[],seen:LOG_ROWS.length,d:I18N.dictionaries[language],local:value=>language==='de'&&I18N.v2de[value]||value};
 page.on('pageerror',e=>w.errors.push(e.message));page.on('download',d=>w.downloads.push(d));page.setDefaultTimeout(10000);
 await context.addInitScript(([language,secure])=>{localStorage.setItem('rtk-language',language);if(secure){Object.defineProperty(window,'isSecureContext',{value:true});navigator.canShare=()=>true;navigator.share=async()=>{window.shares=(window.shares||0)+1;if(window.shareError)throw new DOMException('synthetic share refusal',window.shareError);};}},[language,secure]);
 Object.assign(mock.status,{log_counts:{total:4,error:1,warn:1}});await page.clock.install({time:Date.UTC(2026,10,18,12)});
 await page.route('**/*',route=>{const url=new URL(route.request().url());assert.equal(url.origin,'http://local.test');if(url.pathname==='/api/log'){const initial=!url.searchParams.has('cursor');if(!initial)w.reads++;
  // w.next: entries the next cursor read appends once (same generation).
  const entries=initial?LOG_ROWS:w.next.splice(0);if(!initial)w.seen+=entries.length;
  return route.fulfill({contentType:'application/json',body:JSON.stringify({generation:1,cursor:'1:'+(initial?LOG_ROWS.length:w.seen),entries,has_more:false})}).catch(()=>{});}return mock.fixture(route);});
 w.idle=()=>{mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});};
 w.ticks=async(n,ms=5001)=>{for(let i=0;i<n;i++){await page.clock.fastForward(ms);await page.waitForTimeout(40);}};
 w.live=()=>page.locator('.log-layout [role=switch]');w.dock=async()=>(await page.locator('#feedback-dock').innerText().catch(()=>'')).trim();
 await page.goto('http://local.test/#device/diagnostics/log');await page.waitForSelector('.log-entry');
 return w;
}
async function logLayout(browser){
 console.log('diag log layout');
 for(const [width,height] of [[390,844],[1280,800]])for(const language of ['en','de']){
  const w=await logWorld(browser,{width,height,language}),{page,d}=w,label=width+'/'+language;
  try{
   // (a) chips and search share one row at both widths, and the whole toolbar is on the first screen.
   const box=await page.evaluate(()=>{const rect=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {top:r.top,bottom:r.bottom};};return {chips:rect('.log-tools .filter-chips'),search:rect('.log-tools .search-input'),tools:rect('.log-tools'),inner:innerHeight,scroll:scrollY};});
   assert(box.chips.top<box.search.bottom&&box.search.top<box.chips.bottom,label+': chips and search in one row '+JSON.stringify(box));assert.equal(box.scroll,0);assert(box.tools.bottom<box.inner,label+': toolbar on the first screen '+JSON.stringify(box));
   // (b) one live switch; on with a fresh idle gate: a read per tick; off: nothing over three ticks.
   assert.equal(await w.live().count(),1);assert.match(await w.live().innerText(),new RegExp('^'+d['diag.live']));assert.equal(await w.live().getAttribute('aria-checked'),'true');
   w.idle();await w.ticks(2);let reads=w.reads;await w.ticks(1);assert.equal(w.reads,reads+1,label+': the switch on reads');assert.match(await w.live().innerText(),new RegExp(d['diag.live_sub']));
   await w.live().click();assert.equal(await w.live().getAttribute('aria-checked'),'false');reads=w.reads;await w.ticks(3);assert.equal(w.reads,reads,label+': Live off reads nothing');assert.equal(await page.locator('.diag-scroll').innerText(),d['diag.live_off']);
   // (c) no segmented time switch any more.
   assert.equal(await page.locator('.diag-panel .kit-segmented').count(),0);
   // (d) the level is a mark before the word, not colour alone.
   const error=page.locator('.log-entry.error');assert.equal(await error.locator('.kit-mark[data-state=fail]').count(),1);assert.match(await error.innerText(),/ERROR/);assert.equal(await page.locator('.log-entry.warn .kit-mark[data-state=warn]').count(),1);
   // (e) one primary action at most, every disabled control with its reason, no tiny text in the log tab (the metrics above
   // the tabs are unit A's shared metric markup), no English numbers in German.
   for(const [name,found] of [['primary',await audits.auditSinglePrimary(page)],['reason',await audits.auditDisabledReason(page)],['font',await audits.auditMinFontSize(page,{scope:'.diag-panel *'})],['locale',await audits.auditLocaleText(page,language)]])
    assert.deepEqual(found,[],label+' '+name+': '+JSON.stringify(found));
   // (f) seconds since the entry's own start, with the language's decimal sign.
   assert.equal(await error.locator('span').first().innerText(),language==='de'?'+1,0 s':'+1.0 s');
   // #142: a stamped row shows the device clock time (date too when not today), in the device's order, never sorted.
   const times=(await page.locator('.log-entry > span:first-child').allInnerTexts()).map(t=>t.replace(/\u202f/g,' '));
   assert.deepEqual(times,language==='de'?['+0,4 s','+1,0 s','+2,5 s','+3,0 s','10:22:03','10:22:04','17.11.2026 23:59:58']:['+0.4 s','+1.0 s','+2.5 s','+3.0 s','10:22:03 AM','10:22:04 AM','2026-11-17 11:59:58 PM'],label+': times '+JSON.stringify(times));
   // (g) a start line the device wrote: the word "Start" instead of a level, its text without the raw prefix.
   const starts=page.locator('.log-entry.log-start'),start=starts.first();assert.equal(await starts.count(),2,label+': both firmware formats mark the start');assert.deepEqual(await starts.locator('b').allInnerTexts(),[d['diag.log_start'],d['diag.log_start']]);
   assert.deepEqual(await starts.locator('code').allInnerTexts(),['Start: cause synthetic, failed boots 0 | V0','Start: cause synthetic | V1']);assert(!(await start.innerText()).includes('['),label+': no raw prefix');
   // #142: a later poll appends after the existing rows in received order, also a line whose clock stepped back.
   const stamp=s=>Date.UTC(2026,10,18,10,s)/1000-946684800;w.next.push({seq:7,elapsed_sec:8,utc:stamp(23),level:'INFO',source:'CLOCK',message:'appended'},{seq:8,elapsed_sec:9,utc:stamp(21),level:'INFO',source:'CLOCK',message:'stepped back'});
   await w.live().click();await w.ticks(1);await page.waitForFunction(()=>document.querySelectorAll('.log-entry').length===9);
   const later=(await page.locator('.log-entry > span:first-child').allInnerTexts()).map(t=>t.replace(/\u202f/g,' '));
   assert.deepEqual(later,[...times,...(language==='de'?['10:23:00','10:21:00']:['10:23:00 AM','10:21:00 AM'])],label+': appended times '+JSON.stringify(later));
   // (h) the filtered download keeps the device's order and always writes the date for a stamped line (R-293).
   await page.getByRole('button',{name:d['diag.download_filtered'],exact:true}).click();const dialog=page.getByRole('dialog');await dialog.waitFor();
   const [download]=await Promise.all([page.waitForEvent('download'),dialog.getByRole('button',{name:w.local('Download'),exact:true}).click()]);const lines=fs.readFileSync(await download.path(),'utf8').split('\n');
   const today=language==='de'?t=>'18.11.2026 '+t:t=>'2026-11-18 '+t+' AM',at=language==='de'?{one:'+1,0 s',start:'+0,4 s',day:'17.11.2026 23:59:58'}:{one:'+1.0 s',start:'+0.4 s',day:'2026-11-17 11:59:58 PM'},plain=lines.map(t=>t.replace(/\u202f/g,' '));
   const want=['['+at.start+']   [      0.4] ----- Start: cause synthetic, failed boots 0 | V0','['+at.one+'] ERROR SYNTH synthetic failure','['+today('10:22:04')+'] INFO CLOCK stamped today','['+at.day+'] INFO CLOCK stamped earlier day','['+today('10:23:00')+'] INFO CLOCK appended','['+today('10:21:00')+'] INFO CLOCK stepped back'];
   assert.deepEqual(plain.filter(line=>want.includes(line)),want,label+': file lines in order '+JSON.stringify(plain));
   // B2: the log fills the height. With the toolbar scrolled up under the sticky header, the console takes more than half of
   // the viewport and the actions stay on screen above the bottom navigation, without scrolling inside the page any further.
   await page.locator('.log-tools').evaluate(node=>{const header=document.querySelector('.app-header').getBoundingClientRect().bottom;scrollBy(0,node.getBoundingClientRect().top-header);});
   const fill=await page.evaluate(()=>{const rect=selector=>document.querySelector(selector).getBoundingClientRect(),nav=document.querySelector('.mobile-nav'),floor=nav&&nav.checkVisibility()?rect('.mobile-nav').top:innerHeight;
    return {tools:rect('.log-tools').top,header:rect('.app-header').bottom,console:rect('.log-console').height,actions:rect('.log-actions').bottom,floor,nav:floor<innerHeight,inner:innerHeight};});
   assert.equal(fill.nav,width<900,label+': the phone layout has its bottom navigation');assert(Math.abs(fill.tools-fill.header)<2,label+': toolbar under the header '+JSON.stringify(fill));assert(fill.console>fill.inner/2,label+': console fills more than half '+JSON.stringify(fill));
   assert(fill.actions<=fill.floor,label+': actions visible above the navigation '+JSON.stringify(fill));
   if(width<900){
    // R-228: phone scrolling reaches the diagnostics footer; with the search focused and the viewport reduced to 390x500 (the
    // keyboard open), the search and both actions remain reachable by scrolling, clear of the sticky header and the navigation.
    const band=()=>page.evaluate(()=>({top:document.querySelector('.app-header').getBoundingClientRect().bottom,floor:document.querySelector('.mobile-nav').getBoundingClientRect().top}));
    await page.evaluate(()=>scrollTo(0,document.scrollingElement.scrollHeight));let room=await band(),footer=await page.locator('.diag-footer').evaluate(node=>node.getBoundingClientRect().bottom);assert(footer<=room.floor+1,label+': footer reachable '+JSON.stringify({footer,room}));
    await page.setViewportSize({width:390,height:500});await page.locator('.log-tools .search-input').focus();
    for(const target of [page.locator('.log-tools .search-input'),...await page.locator('.log-actions .btn').all()]){
     await target.evaluate(node=>node.scrollIntoView({block:'center'}));room=await band();const box=await target.evaluate(node=>{const r=node.getBoundingClientRect();return {top:r.top,bottom:r.bottom};});
     assert(box.top>=room.top-1&&box.bottom<=room.floor+1,label+': reachable at 390x500 '+JSON.stringify({box,room}));}
    assert.equal(await page.locator('.log-actions .btn').count(),2);
   }
   assert.deepEqual(w.errors,[]);
  }finally{await w.context.close();}
 }
 // (i) sharing in a secure context: a refusal is a dock error, a cancelled share stays silent; (j) the pane ends while the
 // confirmation is open: the dialog closes and nothing is shared.
 const w=await logWorld(browser,{secure:true}),{page}=w,share=()=>page.locator('.log-actions').getByRole('button',{name:w.local('Share filtered'),exact:true}),confirm=()=>page.getByRole('dialog').getByRole('button',{name:w.local('Share filtered'),exact:true});
 try{
  await page.evaluate(()=>window.shareError='NotAllowedError');await share().click();await confirm().click();await page.waitForFunction(()=>window.shares===1);
  for(let i=0;i<50&&!await w.dock();i++)await page.waitForTimeout(20);assert(await w.dock(),'a refused share is named in the dock');
  await page.evaluate(()=>{window.shareError='AbortError';document.querySelector('#feedback-dock').replaceChildren();});await share().click();await confirm().click();await page.waitForFunction(()=>window.shares===2);await page.waitForTimeout(80);assert.equal(await w.dock(),'','a cancelled share stays silent');
  await share().click();await page.getByRole('dialog').waitFor();await leaveDiagnostics(page);await page.waitForTimeout(80);assert.equal(await page.locator('dialog[open]').count(),0,'the confirmation closes with its pane');
  assert.equal(await page.evaluate(()=>window.shares),2,'nothing shared after the pane ended');
  // (k) R-228: the document ends (pagehide) while the confirmation is open: the dialog closes and nothing is shared.
  await page.evaluate(()=>location.hash='device/diagnostics/log');await page.waitForSelector('.log-entry');await share().click();await page.getByRole('dialog').waitFor();
  await page.evaluate(()=>dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));await page.waitForTimeout(80);assert.equal(await page.locator('dialog[open]').count(),0,'the confirmation closes with the document');
  assert.equal(await page.evaluate(()=>window.shares),2,'nothing shared after pagehide');
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
// ---- unit D (#120, S20-5): one toggle, the "⋯" menu, the marker reason and the storage hint ----
async function fieldTab(browser){
 const w=await diagWorld(browser),{page,mock}=w,en=I18N.dictionaries.en,de=I18N.dictionaries.de,card=()=>page.locator('.field-diagnostics-card'),toggle=()=>card().locator('button.primary');
 const more=(d=en)=>card().getByRole('button',{name:d['diag.more'],exact:true}),seen=name=>w.button(name).isVisible();
 const idle=async()=>{w.liveHold=null;mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});await page.clock.fastForward(5001);await w.settle(60);};
 const MiB=1048576,hint=()=>card().locator('.notice.warn'),audit=async(language,label)=>{for(const [name,found] of [['primary',await audits.auditSinglePrimary(page)],['reason',await audits.auditDisabledReason(page)],['targets',await audits.auditTargets(page)],['contrast',await audits.auditContrast(page,'main *')],['font',await audits.auditMinFontSize(page,{scope:'.diag-panel *'})],['locale',await audits.auditLocaleText(page,language)]])assert.deepEqual(found,[],label+' '+name+': '+JSON.stringify(found));};
 try{
  console.log('diag field tab');
  // (a) exactly one primary button, the toggle; (c) the marker is disabled with "only after the start".
  w.field={...w.field,enabled:false,segments:0,stored_bytes:0,limit_bytes:4*MiB,error:null};await w.open('device/diagnostics/field','.field-diagnostics-card');await w.request('GET',FD,1);await w.settle();await idle();
  assert.equal(await toggle().count(),1);assert.match(await toggle().innerText(),/^Start field diagnostics/);assert.equal(await w.button('Stop field diagnostics').count(),0);
  assert(await w.button('Add marker').isDisabled());assert.equal(await w.reason('Add marker'),en['diag.marker_after_start']);assert(await card().locator('select').isDisabled());
  // (b) "⋯" opens the menu in place: aria-expanded false -> true, download and delete visible, no history entry.
  const length=await page.evaluate(()=>history.length);assert.equal(await more().getAttribute('aria-expanded'),'false');assert.equal(await seen('Download field log'),false);assert.equal(await seen('Delete recordings'),false);
  await more().click();assert.equal(await more().getAttribute('aria-expanded'),'true');assert(await seen('Download field log'));assert(await seen('Delete recordings'));assert.equal(await page.evaluate(()=>history.length),length);
  const controls=await more().getAttribute('aria-controls');assert(controls&&await page.locator('#'+controls).isVisible(),'the menu the button controls');
  // (d) no segments: delete disabled with "No recordings".
  assert(await w.button('Delete recordings').isDisabled());assert.equal(await w.reason('Delete recordings'),en['diag.no_recordings']);
  // (g) audits with the menu open, stopped.
  await audit('en','stopped');
  // (a) the toggle starts; the same button then stops. (d) running with segments: delete disabled with the running state;
  // (f) the field log disabled with the running state.
  w.field={...w.field,segments:2,stored_bytes:300};let posts=w.count('POST',FD);await toggle().click();await w.until(async()=>/^Stop field diagnostics/.test(await toggle().innerText()),'the toggle stops');
  assert.equal(w.count('POST',FD),posts+1);assert.equal(await toggle().count(),1);assert.equal(await w.button('Start field diagnostics').count(),0);assert(await w.button('Add marker').isEnabled());
  assert(await w.button('Delete recordings').isDisabled());assert.equal(await w.reason('Delete recordings'),'Field diagnostics running');
  assert(await w.button('Download field log').isDisabled());assert.equal(await w.reason('Download field log'),'Field diagnostics running');await audit('en','running');
  posts=w.count('POST',FD);await toggle().click();await w.until(async()=>/^Start field diagnostics/.test(await toggle().innerText()),'the toggle starts again');assert.equal(w.count('POST',FD),posts+1);
  // (d) with segments: delete asks first (#93); Cancel sends nothing.
  await w.menu();assert(await w.button('Delete recordings').isEnabled());posts=w.count('POST',FD);await w.button('Delete recordings').click();const dialog=page.getByRole('dialog');await dialog.waitFor();
  await dialog.getByRole('button',{name:'Cancel',exact:true}).click();await dialog.waitFor({state:'detached'});await w.settle();assert.equal(w.count('POST',FD),posts);
  // (f) the export runs: the field log and the toggle are disabled with "the field log is being downloaded".
  let release=w.hold('GET',FD+'/export');await w.button('Download field log').click();await w.request('GET',FD+'/export',1);
  for(const name of ['Download field log','Start field diagnostics'])assert.equal(await w.reason(name),en['diag.export_running'],name);
  release();await page.waitForSelector('dialog[open]');await dialog.getByRole('button',{name:'Cancel',exact:true}).click();await w.until(async()=>(await w.offers()).includes('Start'),'export ended');
  // (f) a recording closes the gate: the field log is disabled with the pause reason.
  mock.live.active_line={state:'recording'};await page.clock.fastForward(5001);await w.settle(80);assert(await w.button('Download field log').isDisabled());assert.equal(await w.reason('Download field log'),en['diag.live_paused']);await idle();
  assert(await w.button('Download field log').isEnabled());
  // (e) 3.8 of 4 MiB, stopped: "storage nearly full"; running or below 90 %: no hint.
  for(const [enabled,stored,shown] of [[false,3.8*MiB,true],[true,3.8*MiB,false],[false,3*MiB,false]]){w.field={...w.field,enabled,segments:3,stored_bytes:stored};await w.open('device/diagnostics/field','.field-diagnostics-card');await w.until(async()=>(await w.state()).includes(enabled?'running':'stopped'),'state read');
   assert.equal(await hint().isVisible(),shown,JSON.stringify([enabled,stored]));if(shown)assert.equal(await hint().innerText(),en['diag.nearly_full']);}
  // (g) the same audits in German, the menu open.
  w.field={...w.field,enabled:false,stored_bytes:3.8*MiB};await w.open('device/diagnostics/field','.field-diagnostics-card');await page.evaluate(()=>RtkI18n.setLanguage('de'));await page.waitForSelector('.field-diagnostics-card');await w.until(async()=>(await more(de).count())===1,'German menu');
  await more(de).click();assert.equal(await toggle().locator(':scope > span:not(.kit-mark)').first().innerText(),I18N.v2de['Start field diagnostics']);assert.equal(await hint().innerText(),de['diag.nearly_full']);await audit('de','German');await page.evaluate(()=>RtkI18n.setLanguage('en'));
  assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
// Unit C (#120 S20-1…4): the RTCM tab is a snapshot of one /rtcm read: a state line, four labelled figures, a table of the received
// types (plus the unobserved types of each received MSM family), the provider hint and the configured endpoint. Nothing of an ended
// pane, tab or document is painted or sent.
async function rtcmTab(browser){
 const w=await diagWorld(browser),{page,mock}=w,en=I18N.dictionaries.en,de=I18N.dictionaries.de,v2de=I18N.v2de,MOUNT='SYNTH-MOUNT',HOST='caster.invalid';
 const panel=()=>w.panel(1),line=()=>page.locator('.diag-rtcm-state'),lookup=()=>panel().getByRole('button',{name:en['diag.lookup'],exact:true});
 const show=async override=>{mock.rtcmOverride={mount:MOUNT,host:HOST,...override};await w.open('device/diagnostics/rtcm','.diag-rtcm-state');};
 const rows=()=>page.locator('.diag-rtcm-table tbody tr').evaluateAll(list=>list.map(row=>[...row.children].map(cell=>cell.textContent)));
 const disclosure=title=>panel().locator('details.kit-disclosure',{has:page.locator('summary',{hasText:title})});
 const transition=(type,persisted)=>page.evaluate(([type,persisted])=>dispatchEvent(new PageTransitionEvent(type,{persisted})),[type,persisted]);
 w.source={source:'ntrip_str.misc',endpoint:'primary',frame:null,state:'available',note:'synthetic provider note',age_sec:0,error:null,redacted:false,truncated:false};
 // The live store and the connection state (private in 30-connection.js, no DOM for a success) are read through the served copy only.
 w.appHook='globalThis.diagTest={store,connection:()=>connectionState};';
 try{
  console.log('diag rtcm tab');mock.status.stats.ntrip_state='streaming';
  // (a) one state line with a mark and the stream word, the age of the last message and the family; no hero; never the mountpoint.
  await show({arrival_age_sec:0.3,last_msg_age_sec:0.3,epoch_age_sec:1.1,stale:false,msm:['MSM5'],messages:{1075:2,1085:3}});
  assert.equal(await page.locator('.stream-hero').count(),0);assert.equal(await page.locator('p.diag-rtcm-state[role=status]').count(),1);assert.equal(await line().locator('.kit-mark[data-state=ok]').count(),1);
  let text=await line().innerText();assert(text.includes(en['diag.flow'])&&text.includes(en['diag.last_message'].replace('{seconds}','0.3'))&&text.includes('MSM5'),text);
  assert(text.includes(en['diag.snapshot_at'].replace('{time}','').trim()),text);assert(!text.includes(MOUNT)&&!text.includes(HOST),text);
  // (b) four labelled figures with the fixture's values, in German: decimal comma, "—" without an epoch, the sum of the counts, MB.
  await page.evaluate(()=>RtkI18n.setLanguage('de'));await show({arrival_age_sec:0.3,last_msg_age_sec:0.3,epoch_age_sec:null,stale:false,msm:['MSM5'],messages:{1005:1,1075:2,1085:3},bytes_total:3145728});
  assert.deepEqual(await panel().locator('.diag-rtcm-figures .kit-metric').evaluateAll(list=>list.map(node=>[node.querySelector('span').textContent,node.querySelector('b').textContent])),
   [[de['ui.arrival_age'],'0,3 s'],[de['ui.epoch_age'],'—'],[de['diag.messages_total'],'6'],[v2de['Received'],'3,0 MB']]);
  text=await line().innerText();assert(text.includes(de['diag.flow'])&&text.includes(de['diag.last_message'].replace('{seconds}','0,3')),text);
  // (c) the table: four column headers; a share bar per row against the sum; unobserved types of the received family, no warning mark.
  assert.deepEqual(await panel().locator('.diag-rtcm-table th[scope=col]').allTextContents(),[de['diag.type'],de['diag.content'],de['diag.share'],de['diag.count']]);
  assert.deepEqual((await rows()).map(row=>[row[0],row[3]]),[['1005','1'],['1075','2'],['1085','3'],['1095',de['diag.not_observed']],['1125',de['diag.not_observed']]]);
  assert.deepEqual(await panel().locator('.diag-rtcm-table tbody progress').evaluateAll(list=>list.map(node=>[node.max,node.value])),[[6,1],[6,2],[6,3],[6,0],[6,0]]);
  assert.equal(await panel().locator('.diag-rtcm-table .kit-mark').count(),0);assert.equal(await panel().locator('.diag-rtcm-table tr.diag-rtcm-absent').count(),2);
  // (c1) rc31 finding 3: the content column breaks words only at spaces and hyphens; the page never scrolls sideways (EN and DE).
  const brokenWords=()=>page.evaluate(()=>{const out=[];for(const cell of document.querySelectorAll('.diag-rtcm-table tbody td:nth-child(2)')){const walk=document.createTreeWalker(cell,NodeFilter.SHOW_TEXT);
   for(let t=walk.nextNode();t;t=walk.nextNode())for(const m of t.textContent.matchAll(/[^\s-]+/g)){const r=document.createRange();r.setStart(t,m.index);r.setEnd(t,m.index+m[0].length);
    if(new Set([...r.getClientRects()].filter(x=>x.width>0).map(x=>Math.round(x.top))).size>1)out.push(m[0]);}}
   const table=document.querySelector(".diag-rtcm-table"),box=table.closest(".diag-rtcm-scroll")||table;return{broken:out,page:document.documentElement.scrollWidth>innerWidth,table:box.getBoundingClientRect().right>box.parentElement.getBoundingClientRect().right+0.5,bar:Math.min(...[...table.querySelectorAll('progress')].map(p=>p.getBoundingClientRect().width))>=32};});
  // Fix round 1 (R-276 2): with 1033 (the longest German word) and the text enlarged to 200 % (audits.enlargeText), a wider
  // table scrolls inside its own bounded container; the page still never scrolls sideways and no word breaks.
  for(const lang of ['de','en']){await page.evaluate(l=>RtkI18n.setLanguage(l),lang);await show({msm:['MSM5'],messages:{1005:1,1006:1,1008:1,1033:1,1085:3,1230:1}});
   for(const factor of [1,2])for(const width of factor===1?[320,360,390]:[320,390]){await page.setViewportSize({width,height:900});await audits.enlargeText(page,factor);
    assert.deepStrictEqual(await brokenWords(),{broken:[],page:false,table:false,bar:true},'rtcm content words '+lang+' '+width+' '+factor*100+' %');}
   // Fix round 2 (R-277 P2): at 320 px and 200 % the scroll container is reached with Tab from the RTCM tab, carries a non-empty
   // accessible name, shows the house focus outline, and in German (where the table is wider than the container) the arrow keys scroll it.
   await page.setViewportSize({width:320,height:900});await audits.enlargeText(page,2);await page.locator('[role=tab][aria-selected=true]').focus();
   for(let i=0;i<6&&!await page.evaluate(()=>document.activeElement.matches('.diag-rtcm-scroll'));i++)await page.keyboard.press('Tab');
   const scroller=()=>page.evaluate(()=>{const el=document.activeElement,ids=(el.getAttribute('aria-labelledby')||'').split(/\s+/).filter(Boolean);
    const name=(el.getAttribute('aria-label')||ids.map(id=>(document.getElementById(id)||{}).textContent||'').join(' ')).trim(),style=getComputedStyle(el);
    return{scroll:el.matches('.diag-rtcm-scroll'),tabIndex:el.tabIndex,named:name.length>0,visible:el.matches(':focus-visible')&&style.outlineStyle==='solid'&&parseFloat(style.outlineWidth)>=3,left:el.scrollLeft,room:el.scrollWidth-el.clientWidth};});
   const focused=await scroller();assert.deepStrictEqual([focused.scroll,focused.tabIndex,focused.named,focused.visible],[true,0,true,true],'rtcm scroll focus '+lang+' '+JSON.stringify(focused));
   if(lang==='de'){assert(focused.room>0&&focused.left===0,'rtcm scroll room '+JSON.stringify(focused));for(let i=0;i<3;i++)await page.keyboard.press('ArrowRight');
    await page.waitForFunction(()=>document.activeElement.scrollLeft>0,null,{timeout:2000}).catch(()=>{});assert((await scroller()).left>0,'rtcm arrow keys scroll the table');}
   await audits.enlargeText(page,1);}
  await page.setViewportSize({width:390,height:900});
  await page.evaluate(()=>RtkI18n.setLanguage('en'));await show({msm:['MSM4','MSM7'],messages:{1074:1,1077:1}});
  assert.deepEqual((await rows()).map(row=>row[0]),['1074','1077','1084','1087','1094','1097','1124','1127']);assert.equal(await panel().locator('tr.diag-rtcm-absent').count(),6);
  const many={};for(let type=0;type<4096;type++)many[type]=1;await show({msm:[],messages:many});
  assert.equal(await panel().locator('.diag-rtcm-table tbody tr').count(),32);assert((await panel().innerText()).includes(en['diag.more_types'].replace('{count}','4064')));
  // (c2) P3-3: an empty family list (never seen, initial caster failure, restart) carries no family footnote; a received
  // undocumented family keeps it.
  const differs='The received family differs';
  for(const [state,override] of [['connecting',{epoch_age_sec:null}],['error',{bytes_total:0}],['streaming',{bytes_total:0,epoch_age_sec:null}]]){mock.status.stats.ntrip_state=state;
   await show({stale:false,arrival_age_sec:null,last_msg_age_sec:null,messages:{},msm:[],...override});const all=await panel().innerText();assert(!all.includes(differs)&&!all.includes('is documented for'),state+': '+all);}
  mock.status.stats.ntrip_state='streaming';await show({msm:['MSM6'],messages:{1076:1}});assert((await panel().innerText()).includes(differs),'an undocumented received family');
  // (d) the provider hint is closed; opened without a 1300 message it links to the frame step; with one there is no link.
  await show({msm:['MSM5'],messages:{1075:2}});let hint=disclosure(en['diag.provider']);assert.equal(await hint.evaluate(node=>node.open),false);
  await hint.locator('summary').click();assert.equal(await hint.evaluate(node=>node.open),true);assert(await hint.locator('a[href="/#measure/setup/frame"]').isVisible());
  await show({msm:['MSM5'],messages:{1075:2,1300:1}});hint=disclosure(en['diag.provider']);assert.equal(await panel().locator('a[href="/#measure/setup/frame"]').count(),0);assert((await hint.locator('summary').innerText()).includes(en['diag.frame_present']));
  // (e) the provider note: an answer before the tab change is painted; after the tab change or pagehide nothing is painted.
  const held=async()=>{await disclosure(en['diag.provider']).locator('summary').click();const posts=w.count('POST','/api/ntrip/sourcetable'),release=w.hold('POST','/api/ntrip/sourcetable',true);await lookup().click();await w.request('POST','/api/ntrip/sourcetable',posts+1);return release;};
  await show({});let release=await held();release();await w.until(async()=>(await panel().locator('.diag-source-result').innerText()).includes('synthetic provider note'),'note painted');await w.tab('Log');
  await show({});release=await held();await w.tab('Log');release();await w.settle(80);assert.equal(await panel().evaluate(node=>node.childElementCount),0);assert.equal(await page.locator('.diag-source-result').count(),0);
  await show({});release=await held();await transition('pagehide',true);release();await w.settle(80);assert.equal(await panel().locator('.diag-source-result').innerText(),'','nothing painted after pagehide');
  // (f) W0: the token is held at the lookup; the tab changes or the document ends; the token arrives: no POST. Control: one POST.
  for(const end of ['tab','pagehide',null]){await show({});await disclosure(en['diag.provider']).locator('summary').click();const posts=w.count('POST','/api/ntrip/sourcetable'),sessions=w.count('GET','/api/session');release=w.hold('GET','/api/session',true);
   await lookup().click();await w.request('GET','/api/session',sessions+1);if(end==='tab')await w.tab('Log');if(end==='pagehide')await transition('pagehide',true);release();await w.settle(80);
   assert.equal(w.count('POST','/api/ntrip/sourcetable'),posts+(end?0:1),'POST /api/ntrip/sourcetable after the token, '+(end||'pane alive'));}
  // The /rtcm read is held; the tab changes or the document ends; the answer arrives: nothing is painted. Control: painted.
  for(const end of ['tab','pagehide',null]){const reads=w.count('GET','/rtcm');release=w.hold('GET','/rtcm',true);mock.rtcmOverride={mount:MOUNT,host:HOST};await w.open('device/diagnostics/rtcm');await w.request('GET','/rtcm',reads+1);
   if(end==='tab'){await w.tab('Log');await page.waitForSelector('.log-entry');}if(end==='pagehide')await transition('pagehide',true);release();await w.settle(80);
   assert.equal(await line().count(),end?0:1,'state line, '+(end||'pane alive'));assert.equal(await panel().locator('.diag-loading').count(),end==='pagehide'?1:0,'loading line, '+(end||'pane alive'));}
  // (f2) P2-2: the /rtcm body is complete, then the owner ends (tab change or pagehide), then the awaited parse resolves: nothing is
  // painted and no connection feedback is given (error feedback: no pill DOM change; success feedback writes no DOM, so its
  // private state is read). Control: painted, feedback given (the observer sees the error feedback's pill writes).
  const parseHeld=()=>page.evaluate(()=>{const json=Response.prototype.json,gate=new Promise(resolve=>{window.__rtcmRelease=resolve;});window.__rtcmBody=false;
   Response.prototype.json=async function(){const value=await json.call(this);if(new URL(this.url).pathname==='/rtcm'){Response.prototype.json=json;window.__rtcmBody=true;await gate;}return value;};});
  for(const flowing of [false,true])for(const end of ['tab','pagehide',null]){const label=(flowing?'flowing, ':'interrupted, ')+(end||'pane alive');
   mock.rtcmOverride={mount:MOUNT,host:HOST,stale:false,msm:['MSM5'],messages:{1075:2},arrival_age_sec:flowing?0.3:null,last_msg_age_sec:flowing?0.3:null};
   await w.open('device/diagnostics/log','.log-entry');await parseHeld();await w.tab('RTCM');await w.until(()=>page.evaluate(()=>window.__rtcmBody),'body complete, '+label);
   if(end==='tab'){await w.tab('Log');await page.waitForSelector('.log-entry');}if(end==='pagehide')await transition('pagehide',true);await w.settle(80);
   const before=await page.evaluate(()=>{window.__pillWrites=0;new MutationObserver(list=>{window.__pillWrites+=list.length;}).observe(document.getElementById('live-state'),{subtree:true,childList:true,characterData:true,attributes:true});return diagTest.connection().label;});
   await page.evaluate(()=>window.__rtcmRelease());await w.settle(80);const [writes,after]=await page.evaluate(()=>[window.__pillWrites,diagTest.connection().label]);
   assert.equal(await line().count(),end?0:1,'state line, '+label);
   if(end){assert.equal(writes,0,'pill DOM writes, '+label);assert.equal(after,before,'connection state, '+label);}
   else{assert.equal(after,flowing?'Corrections live':'Corrections interrupted',label);if(!flowing)assert(writes>0,'the observer sees error feedback');}}
  // (g) a fallback caster is active: the details name the configured host and mountpoint as configured, never as the active source.
  mock.status.stats.ntrip_endpoint='fallback';mock.live.network={...(mock.live.network||{}),ntrip_state:'streaming'};await show({});assert(!(await line().innerText()).includes(MOUNT));
  const details=disclosure('Technical stream details');await details.locator('summary').click();
  const values=await details.locator('.data-row').evaluateAll(list=>list.map(row=>[row.children[0].textContent,row.children[1].textContent]));
  assert.deepEqual(values.filter(([,value])=>value===MOUNT||value===HOST),[[en['diag.configured_host'],HOST],[en['diag.configured_mount'],MOUNT]]);
  assert.equal((await panel().textContent()).split(MOUNT).length-1,1,'the mountpoint appears once, as configured');
  // (g2) P2-1: the stream state comes from the newest compatible observation. A fresh live frame the device produced before the
  // /status answer (uptime 100 < 120; later polls held) loses against that answer, both ways; a later one (uptime 130) wins. EN and DE.
  const conflict=async(cached,current,uptime=100)=>{mock.live.network={...(mock.live.network||{}),ntrip_state:cached};mock.live.system={...mock.live.system,uptime_sec:uptime};mock.status.stats.ntrip_state=current;
   mock.rtcmOverride={mount:MOUNT,host:HOST,stale:false,arrival_age_sec:0.3,last_msg_age_sec:0.3,msm:['MSM5'],messages:{1075:2}};const lives=w.count('GET','/api/ui/live'),release=w.hold('GET','/status',true);
   await w.open('device/diagnostics/rtcm',null);await w.request('GET','/api/ui/live',lives+1);await w.until(()=>page.evaluate(state=>(diagTest.store.state.live?.network||{}).ntrip_state===state,cached),'cached live frame');
   let resume;w.liveHold=new Promise(resolve=>{resume=resolve;});release();await page.waitForSelector('.diag-rtcm-state');const text=(await line().locator('b').innerText()).trim();w.liveHold=null;resume();return text;};
  for(const language of ['en','de']){const dict=I18N.dictionaries[language],disabled=language==='de'?v2de['Disabled']:'Disabled';await page.evaluate(language=>RtkI18n.setLanguage(language),language);
   assert.equal(await conflict('disabled','streaming'),dict['diag.flow'],language+': cached disabled, fresh /status streaming');
   assert.equal(await conflict('streaming','disabled'),disabled,language+': cached streaming, fresh /status disabled');
   // Equal uptime (one counter step): "disabled" from either side wins, never a false "flowing".
   assert.equal(await conflict('disabled','streaming',120),disabled,language+': equal uptime, live disabled, /status streaming');
   assert.equal(await conflict('streaming','disabled',120),disabled,language+': equal uptime, live streaming, /status disabled');
   mock.live.system={...mock.live.system,uptime_sec:130};const lives=w.count('GET','/api/ui/live');await page.clock.fastForward(5001);await w.request('GET','/api/ui/live',lives+1);await w.settle(80);const tabs=page.locator('[role=tab]');await tabs.nth(0).click();await tabs.nth(1).click();await page.waitForSelector('.diag-rtcm-state');
   assert.equal((await line().locator('b').innerText()).trim(),dict['diag.flow'],language+': a live frame after the /status answer wins');}
  await page.evaluate(()=>RtkI18n.setLanguage('en'));mock.status.stats.ntrip_state='streaming';mock.live.network={...mock.live.network,ntrip_state:'streaming'};
  // (h) audits with both disclosures open, in German, at phone and desktop width.
  await page.evaluate(()=>RtkI18n.setLanguage('de'));
  for(const width of [390,1280]){await page.setViewportSize({width,height:900});await show({msm:['MSM5'],messages:{1075:2,1085:3},bytes_total:1048576});for(const summary of await panel().locator('details.kit-disclosure>summary').all())await summary.click();
   for(const [name,found] of [['primary',await audits.auditSinglePrimary(page)],['reason',await audits.auditDisabledReason(page)],['font',await audits.auditMinFontSize(page,{scope:'.diag-panel *'})],['locale',await audits.auditLocaleText(page,'de')],['targets',await audits.auditTargets(page)],['contrast',await audits.auditContrast(page,'.diag-panel *')]])
    assert.deepEqual(found,[],width+' '+name+': '+JSON.stringify(found));}
  await page.evaluate(()=>RtkI18n.setLanguage('en'));assert.deepEqual(w.errors,[]);
 }finally{await w.context.close();}
}
async function leaveDiagnostics(page){await page.evaluate(()=>location.hash='device/status');await page.waitForSelector('.device-page[data-ready="true"]',{state:'attached'});}
// Hide and show the document as the browser does (src/99-boot.js: hidden aborts the page, shown renders it again); whileHidden
// runs the assertions that belong between the two.
async function hideShow(page,whileHidden=null){for(const hidden of [true,false]){await page.evaluate(hidden=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>hidden});Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>hidden?'hidden':'visible'});document.dispatchEvent(new Event('visibilitychange'));},hidden);if(hidden&&whileHidden)await whileHidden();}}
async function main(){const {chromium}=require('playwright'),browser=await chromium.launch({headless:true});try{await filterPresentation(browser,fs.readFileSync(process.env.RTK_APP_HTML,'utf8'));await screens(browser);await shares(browser);await tabOwner(browser);await recorderOwner(browser);await recorderPairs(browser);await recorderSession(browser);await pollLedger(browser);await logLifecycle(browser);await transfers(browser);await logLayout(browser);await fieldTab(browser);await rtcmTab(browser);await require("./lib/diag-recorder-authority").run(browser);}finally{await browser.close();}console.log('diagnostics=ok');console.log('diag=ok');}
async function screens(browser){
 const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true}),page=await context.newPage(),errors=[],requests=[],downloads=[];
 Object.assign(mock.status,{log_counts:{total:913,error:7,warn:21}});mock.status.stats.ntrip_state='streaming';
 let sourceAnswer={source:'ntrip_str.misc',endpoint:'primary',frame:null,state:'available',note:'<img src=x onerror=alert(1)> synthetic provider',age_sec:0,error:null,redacted:false,truncated:false},sourceStatus=200,sourceHold=null,consoleHold=null,fileHold=null,fieldHold=null,fieldGetHold=null,fieldFailed=false,fileType='application/json',fileBody='{"synthetic":true}',statusReads=0,seq=500,logGeneration=3,logInitial=200,logBurst=0,caseId=0,field={enabled:false,segments:2,stored_bytes:300,limit_bytes:1048576,samples_this_boot:7,dropped_events:1,dropped_nmea:2,dropped_rtcm_bytes:3,error:null};
 page.on('pageerror',e=>errors.push(e.message));page.on('download',d=>downloads.push(d));page.setDefaultTimeout(10000);await page.clock.install();
 await page.route('**/*',async route=>{const url=new URL(route.request().url()),path=url.pathname,method=route.request().method();assert.equal(url.origin,'http://local.test');requests.push([path,method,route.request().postData()]);
  const json=body=>route.fulfill({contentType:'application/json',body:JSON.stringify(body)}).catch(()=>{});
  if(path==='/status')statusReads++;
  if(path==='/api/ntrip/sourcetable'){assert.equal(method,'POST');assert.deepEqual(Object.keys(route.request().postDataJSON()),['endpoint']);assert(['primary','fallback'].includes(route.request().postDataJSON().endpoint));if(sourceHold)await sourceHold;return route.fulfill({status:sourceStatus,contentType:'application/json',body:JSON.stringify(sourceAnswer)}).catch(()=>{});}
  if(path==='/api/log'){const initial=!url.searchParams.has('cursor'),count=initial?logInitial:logBurst,start=seq;seq+=count;return json({generation:logGeneration,cursor:logGeneration+':'+seq,entries:Array.from({length:count},(_,i)=>({seq:start+i,elapsed_sec:start+i,level:i%3===0?'ERROR':i%3===1?'WARN':'INFO',source:'SYNTH',message:'synthetic entry '+(start+i)})),has_more:false});}
  if(path==='/gnss'&&method==='POST'){if(consoleHold)await consoleHold;return route.fulfill({contentType:'text/plain',body:'synthetic accepted'}).catch(()=>{});}
  if(path==='/api/field-diagnostics'){if(method==='POST'){const body=route.request().postDataJSON();if(fieldHold)await fieldHold;if(fieldFailed){field={...field,segments:1,stored_bytes:100,error:'delete_failed'};return route.fulfill({status:503,contentType:'application/json',body:'{"error":"diagnostics_storage_error"}'}).catch(()=>{});}if(body.action==='start')field.enabled=true;if(body.action==='stop')field.enabled=false;if(body.action==='delete')field={...field,segments:0,stored_bytes:0,freed_bytes:300};return json(field);}const snapshot={...field};if(fieldGetHold)await fieldGetHold;return json(snapshot);}
  if(path==='/api/field-diagnostics/export')return route.fulfill({contentType:'application/x-ndjson',body:'{"synthetic":true}\npartial tail'});
  if(path==='/api/diagnostics'){if(fileHold)await fileHold;return route.fulfill({contentType:fileType,body:fileBody}).catch(()=>{});}
  return mock.fixture(route);
 });
 const open=async(route,ready)=>{await page.goto('http://local.test/?diag='+ ++caseId+'#'+route);await page.waitForSelector(ready,{state:'attached'});};
 const nav=async(route,ready)=>{await page.evaluate(route=>location.hash=route,route);await page.waitForSelector(ready,{state:'attached'});};
 const action=(name,root=page.locator('main'))=>root.getByRole('button',{name,exact:true});
 const count=path=>requests.filter(row=>row[0]===path).length,support=()=>page.locator('.diag-footer .kit-list-row').first();
 await open('device','.device-overview');await require('./75-device').assertDiagnosticCount(page,7);console.log('diag source');await open('device/diagnostics/rtcm','.diag-source-result');assert.equal(count('/api/ntrip/sourcetable'),0);assert.match(await page.locator('[role=tab][aria-selected=true]').innerText(),/^RTCM/);assert.match(await page.locator('.diag-rtcm-state').innerText(),/Stream is flowing/);assert(await page.locator('a[href="/#measure/setup/frame"]').count());
 await page.locator('.diag-panel summary',{hasText:'Provider frame hint'}).click();await action('Read provider note').click();await page.waitForFunction(()=>document.querySelector('.diag-source-result').textContent.includes('<img'));assert.equal(await page.locator('.diag-source-result img').count(),0);assert.match(await page.locator('.diag-source-result').innerText(),/primary · STR Misc · Snapshot · 0 s/);assert.equal(await page.locator('main').getByRole('button',{name:/Apply/}).count(),0);
 sourceAnswer={...sourceAnswer,endpoint:'fallback',note:'must not display',redacted:true,truncated:true};await page.locator('.kit-field select').selectOption('fallback');await action('Read provider note').click();await page.waitForFunction(()=>document.querySelector('.diag-source-result').textContent.includes('hidden'));assert(!/must not display/.test(await page.locator('.diag-source-result').innerText()));
 for(const code of ['sourcetable_busy','endpoint_unavailable','invalid_chunk','configuration_changed','timeout','forbidden']){sourceStatus=code==='forbidden'?403:code.includes('unavailable')||code.includes('busy')?409:200;sourceAnswer={...sourceAnswer,state:'unknown',note:null,error:code};await action('Read provider note').click();await page.waitForFunction(code=>document.querySelector('.diag-source-result').textContent.includes(code),code);}
 let release;sourceHold=new Promise(resolve=>release=resolve);await Promise.all([page.waitForRequest(r=>new URL(r.url()).pathname==='/api/ntrip/sourcetable'),action('Read provider note').click()]);await page.waitForFunction(()=>document.querySelector('.kit-field select').disabled);const started=count('/api/ntrip/sourcetable');await page.locator('[role=tab]').first().click();await page.waitForSelector('.log-console');release();sourceHold=null;await page.waitForTimeout(50);assert.equal(await page.locator('.diag-source-result').count(),0);assert.equal(count('/api/ntrip/sourcetable'),started);
 // Backend retained counts, never browser ring counts; timer doesn't poll status.
 assert.equal(await page.locator('.diag-scroll').innerText(),'Live');assert.equal(await action('All 913').count(),1);assert.equal(await action('Error 7').count(),1);assert.equal(await action('Warn 21').count(),1);assert.match(await page.locator('.diag-older').innerText(),/500 earlier/);const reads=statusReads,shown=await page.locator('.log-entry').count();logBurst=200;await page.clock.fastForward(5100);
 // The timer's read has to be shown before "Load now" is pressed: a press during a read is queued and presses coalesce.
 await page.waitForFunction(count=>document.querySelectorAll('.log-entry').length>count,shown);await page.waitForTimeout(30);assert.equal(statusReads,reads);
 await page.locator('.log-console').evaluate(node=>node.scrollTop=400);await page.waitForFunction(()=>document.querySelector('.diag-scroll').textContent==='Holding scroll');const anchor=await page.locator('.log-console').evaluate(list=>{const box=list.getBoundingClientRect(),node=[...list.children].find(n=>n.getBoundingClientRect().bottom>box.top);return {text:node.textContent,offset:node.getBoundingClientRect().top-box.top};});
 for(let i=0;i<3;i++){await action('Load now').click();await page.waitForFunction(()=>!document.querySelector('.log-actions .kit-button.busy'));}
 console.log('diag log scroll');const after=await page.locator('.log-console').evaluate((list,text)=>{const node=[...list.children].find(n=>n.textContent===text);return node&&node.getBoundingClientRect().top-list.getBoundingClientRect().top;},anchor.text);assert(Math.abs(after-anchor.offset)<2,'three appends retain scroll anchor');assert.equal(await page.locator('.log-entry').count(),1000);assert.equal(await action('Error 7').count(),1);
 await action('Error 7').click();assert(await page.locator('.log-entry.error').count());assert.equal(await page.locator('.log-entry.warn').count(),0);await page.locator('input[type=search]').fill('not present');assert.equal(await page.locator('.log-entry').count(),0);await page.locator('input[type=search]').fill('');
 await action('Download filtered').click();await page.waitForSelector('dialog');assert.equal(downloads.length,0);await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();assert.equal(downloads.length,0);await action('Download filtered').click();await Promise.all([page.waitForEvent('download'),page.getByRole('dialog').getByRole('button',{name:'Download',exact:true}).click()]);assert.equal(downloads.length,1);
 logGeneration++;seq=0;logBurst=2;await action('Load now').click();await page.waitForFunction(()=>/^0 earlier/.test(document.querySelector('.diag-older').textContent));assert.equal(await page.locator('.log-entry').count(),1);
 // Actual recorder write/poll generation and partial-delete recovery.
 console.log('diag recorder');await open('device/diagnostics/field','.field-diagnostics-card');await assertRecorderReasons(page,false);assert.match(await page.locator('main').innerText(),/not anonymous/);let releasePoll;fieldGetHold=new Promise(resolve=>releasePoll=resolve);await page.clock.fastForward(3001);await page.waitForTimeout(30);await action('Start field diagnostics').click();await page.waitForFunction(()=>document.querySelector('.field-diagnostics-card').textContent.includes('diagnostics running'));releasePoll();fieldGetHold=null;await page.waitForTimeout(30);assert.match(await page.locator('.field-diagnostics-card').innerText(),/diagnostics running/,'old poll cannot overwrite completed start');await assertRecorderReasons(page,true);assert(await page.locator('.field-diagnostics-card button.danger').isDisabled());const exports=count('/api/field-diagnostics/export');await page.locator('.field-diagnostics-card').getByRole('button',{name:/^Download field log/}).dispatchEvent('click');assert.equal(count('/api/field-diagnostics/export'),exports);await action('Add marker').click();await page.waitForFunction(()=>!document.querySelector('.field-diagnostics-card button.secondary').disabled);await action('Stop field diagnostics').click();await page.waitForFunction(()=>!document.querySelector('.field-diagnostics-card .danger').disabled);await assertRecorderReasons(page,false);
 fieldFailed=true;await openFieldMenu(page);await action('Delete recordings').click();assert.equal(await page.evaluate(()=>document.activeElement.textContent),'Cancel');await page.getByRole('dialog').getByRole('button',{name:'Delete recordings',exact:true}).click();await page.waitForFunction(()=>document.querySelector('.field-diagnostics-card').textContent.includes('storage error'));assert.equal(field.segments,1);fieldFailed=false;
 await openFieldMenu(page);await action('Download field log').click();await page.waitForSelector('dialog');assert.match(await page.getByRole('dialog').innerText(),/field-diagnostics.ndjson/);await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();
 fileType='text/html';await support().click();await page.waitForSelector('.diag-footer .diag-transfer:not([hidden]) [data-part=cause]');assert.equal(await page.locator('dialog').count(),0);assert.equal(downloads.length,1);fileType='application/json';fileBody='broken';await support().click();await page.waitForFunction(()=>!document.querySelector('.diag-footer .kit-list-row,.diag-footer [aria-busy=true]')||true);await page.waitForTimeout(50);assert.equal(await page.locator('dialog').count(),0);fileBody='{"synthetic":true}';await support().click();await page.waitForSelector('dialog');await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();
 fileHold=new Promise(resolve=>release=resolve);await Promise.all([page.waitForRequest(r=>new URL(r.url()).pathname==='/api/diagnostics'),support().click()]);await leaveDiagnostics(page);release();fileHold=null;await page.waitForTimeout(40);assert.equal(await page.locator('dialog').count(),0);assert.equal(downloads.length,1);await open('device/diagnostics/field','.field-diagnostics-card');
 fieldHold=new Promise(resolve=>release=resolve);await action('Start field diagnostics').click();await page.waitForTimeout(30);await leaveDiagnostics(page);release();fieldHold=null;await page.waitForTimeout(40);assert.equal(await page.locator('.field-diagnostics-card').count(),0);
 await open('device/diagnostics/console','.module-console');const consoleReads=count('/gnss');await action('Send').click();await page.waitForFunction(()=>document.querySelector('.diag-console [role=status]').textContent==='synthetic accepted');assert.equal(count('/gnss'),consoleReads+1);await page.clock.fastForward(1201);await page.waitForFunction(()=>!document.querySelector('.diag-console .kit-button').disabled);assert.equal(count('/gnss'),consoleReads+2);consoleHold=new Promise(resolve=>release=resolve);await action('Send').click();await page.waitForTimeout(30);await leaveDiagnostics(page);release();consoleHold=null;await page.clock.fastForward(2000);assert.equal(await page.locator('.module-console').count(),0);assert.equal(count('/changelog.txt'),0);
 // Exact RTCM producer states: stale is independent of arrival; no-data differs from unknown.
 for(const [state,rtcm,text] of [['streaming',{stale:true,epoch_age_sec:90,arrival_age_sec:0},/Corrections stale/],['disabled',{stale:false,arrival_age_sec:0},/Disabled/],['connecting',{stale:false,arrival_age_sec:null,last_msg_age_sec:null},/No correction data observed/],[null,{stale:false,arrival_age_sec:null,last_msg_age_sec:null},/Unknown/]]){mock.status.stats.ntrip_state=state;mock.rtcmOverride=rtcm;await open('device/diagnostics/rtcm','.diag-rtcm-state');assert.match(await page.locator('.diag-rtcm-state').innerText(),text);}
 mock.status.stats.ntrip_state='streaming';mock.rtcmOverride={messages:{1075:2,1085:3,1095:4,1300:1},msm:['MSM5'],stale:false,arrival_age_sec:0};await open('device/diagnostics/rtcm','.diag-rtcm-state');assert.deepEqual(await page.locator('.diag-rtcm-table tbody th').allTextContents(),['1075','1085','1095','1125','1300']);assert.match(await page.locator('main').innerText(),/RTCM frame messages present/);assert.equal(await page.locator('a[href="/#measure/setup/frame"]').count(),0);
 // Every owned screen in all30 real theme/language/width combinations.
 console.log('diag matrix');for(const [route,ready] of [['log','.log-console'],['rtcm','.diag-source-result'],['console','.module-console'],['field','.field-diagnostics-card']]){await open('device/diagnostics/'+route,ready);for(const {width,theme,language} of visual.matrix()){await page.setViewportSize({width,height:900});await page.evaluate(([t,l])=>{RtkI18n.setTheme(t);RtkI18n.setLanguage(l);},[theme,language]);await page.waitForSelector(ready,{state:'attached'});audits.assertLayout(await audits.layoutAudit(page),route+'/'+width+'/'+theme+'/'+language);assert.deepEqual(await audits.auditTargets(page),[],route+' targets');assert.deepEqual(await audits.auditContrast(page,'main *'),[],route+' contrast');if(route==='field'){assert.equal(await page.locator('.diag-recorder select').count(),1,'native recorder marker');assert.deepEqual(await audits.auditNonText(page,'.diag-recorder select'),[],'recorder marker frame '+width+'/'+theme+'/'+language);}if(process.env.RTK_DIAG_SHOTS&&width===390&&language==='de')await page.screenshot({path:process.env.RTK_DIAG_SHOTS+'/'+route+'-'+theme+'.png',fullPage:true});}await page.setViewportSize({width:844,height:390});assert.deepEqual(await audits.auditFocus(page,3),[]);}
 await page.evaluate(()=>RtkI18n.setLanguage('en'));mock.status.log_counts={total:0,error:0,warn:0};logInitial=0;logBurst=0;seq=0;await open('device/diagnostics/log','.log-console');assert.equal(await page.locator('.log-entry').count(),0);assert.equal(await action('All 0').count(),1);assert.match(await page.locator('.diag-older').innerText(),/^0 earlier/);
 assert.equal(count('/api/ntrip/sourcetable'),started,'no automatic source requests in any route/matrix');assert.deepEqual(errors,[]);await context.close();
}
async function shares(browser){const context=await browser.newContext(),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),downloads=[];page.on('download',d=>downloads.push(d));await context.addInitScript(()=>{Object.defineProperty(window,'isSecureContext',{value:true});navigator.canShare=()=>true;navigator.share=async()=>{window.shares=(window.shares||0)+1;throw new DOMException('Cancelled','AbortError');};});await page.route('**/*',r=>{assert.equal(new URL(r.request().url()).origin,'http://local.test');return mock.fixture(r);});await page.goto('http://local.test/#device/diagnostics/log');await page.waitForSelector('.log-console');await page.getByRole('button',{name:'Share filtered',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'Share filtered',exact:true}).click();await page.waitForFunction(()=>window.shares===1);assert.equal(downloads.length,0);assert.equal(await page.locator('dialog').count(),0);await page.evaluate(()=>navigator.share=async()=>{window.shares++;});await page.getByRole('button',{name:'Share filtered',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'Share filtered',exact:true}).click();await page.waitForFunction(()=>window.shares===2);assert.equal(downloads.length,0);await context.close();}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});module.exports={main,leaveDiagnostics,hideShow,openFieldMenu,screens,tabOwner,recorderOwner,recorderPairs,recorderSession,pollLedger,logLifecycle,transfers,logLayout,fieldTab,rtcmTab,filterPresentation,assertFilterMarkContrast,assertRecorderReasons,...require("./lib/visual").splitVisualStates(pendingVisualStates,["diag.rtcm-streaming","diag.log-errors"])};
