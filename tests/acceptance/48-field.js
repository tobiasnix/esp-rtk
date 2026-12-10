// SPDX-License-Identifier: AGPL-3.0-only
// Suite "field" (#112 L1a): the field frame – places, mode switch, header, map and context columns.
const assert=require('assert'),{openField,chooseMode,waitMode}=require('./lib/field-fixture');
const withTargets=({mock})=>mock.stakeoutReset();
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(check,message,timeout=5000){const end=Date.now()+timeout;while(!await check()){assert(Date.now()<end,message);await wait(25);}}
// The provider's reads (live, progress); the frame's own overview read for the open target count is not one of them.
const stakeoutReads=(f,since)=>f.requests.filter(r=>r.at>=since&&r.path.startsWith('/api/stakeout/'));
async function modeLateAnswer(browser){
 const f=await openField(browser,{hook:true,before:withTargets});
 try{const hold=f.holds['/api/stakeout/progress']=f.held();await chooseMode(f.page,'Stake out');await waitMode(f.page,'stakeout');await until(()=>hold.arrived,'field.mode-late-answer progress read arrives');
  await chooseMode(f.page,'Measure');await waitMode(f.page,'measure');const back=Date.now();hold.release();await wait(3000);
  assert.equal(await f.page.locator('[data-test-provider]').count(),0,'field.mode-late-answer no stakeout DOM after the late answer');
  assert.deepStrictEqual(stakeoutReads(f,back+50).map(r=>r.path),[],'field.mode-late-answer no stakeout request after the switch');
  assert.equal(f.page.url().split('#')[1],'measure','field.mode-late-answer route is measure');assert.deepStrictEqual(f.errors,[],'field.mode-late-answer errors');}finally{await f.close();}
}
async function uiLiveHeldAcrossSwitches(browser){
 const f=await openField(browser,{hook:true,before:withTargets}),marker=()=>{const live=f.mock.servedLive();return{...live,current_fix:{...live.current_fix,fix_seq:4242}};},seq=()=>f.page.evaluate(()=>(__fieldTest.store.state.live.current_fix||{}).fix_seq);
 try{let hold=f.holds['/api/ui/live']=Object.assign(f.held(),{body:marker});await until(()=>hold.arrived,'field.ui-live-held first poll held',6000);
  await chooseMode(f.page,'Stake out');await waitMode(f.page,'stakeout');hold.release();await wait(400);
  assert.notEqual(await seq(),4242,'field.ui-live-held-across-switches the held measure answer is dropped in stakeout');
  await chooseMode(f.page,'Measure');await waitMode(f.page,'measure');await wait(2500);
  hold=f.holds['/api/ui/live']=Object.assign(f.held(),{body:marker});await until(()=>hold.arrived,'field.ui-live-held second poll held',6000);
  await chooseMode(f.page,'Stake out');await waitMode(f.page,'stakeout');await chooseMode(f.page,'Measure');await waitMode(f.page,'measure');
  // #112 B1: the refreshing reason stands on each locked button (#measure-action-reason is gone).
  const refreshing=await f.page.evaluate(()=>RtkI18n.t('measure.locked',{reason:RtkI18n.t('field.mode_refreshing')})),reasons=()=>f.page.locator('.measure-actions>button[data-action] .kit-reason:not([hidden])').allInnerTexts();
  await until(async()=>{const shown=await reasons();return shown.length>0&&shown.every(text=>text===refreshing);},'field.ui-live-held-across-switches buttons wait with the refreshing reason');
  assert(await f.page.locator('.measure-actions>button[data-action]').evaluateAll(nodes=>nodes.length>0&&nodes.every(n=>n.disabled||n.getAttribute('aria-disabled')==='true')),'field.ui-live-held-across-switches writing buttons locked');
  hold.release();await wait(400);assert.notEqual(await seq(),4242,'field.ui-live-held-across-switches the old answer is dropped after the return');
  await until(async()=>!(await reasons()).includes(refreshing),'field.ui-live-held-across-switches the next regular snapshot unlocks',6000);
  assert.notEqual(await seq(),4242,'field.ui-live-held-across-switches the regular snapshot is adopted');assert.deepStrictEqual(f.errors,[],'field.ui-live-held errors');}finally{await f.close();}
}
async function requestLedger(browser){
 const f=await openField(browser,{hook:true,stream:true,before:withTargets}),streams=()=>f.page.evaluate(()=>__fieldStream.instances.map(s=>s.readyState));
 try{await until(async()=>(await streams()).length===1,'field.request-ledger-10s the stream opens');await f.page.evaluate(live=>__fieldStream.push(live),f.mock.servedLive());
  await chooseMode(f.page,'Stake out');await waitMode(f.page,'stakeout');const start=Date.now(),opened=(await streams()).length;await wait(10000);const ledger=f.requests.filter(r=>r.at>=start&&r.at<start+10000),count=path=>ledger.filter(r=>r.path===path).length;
  assert(count('/api/stakeout/live')<=11,'field.request-ledger-10s stakeout live '+count('/api/stakeout/live'));assert(count('/api/stakeout/progress')<=2,'field.request-ledger-10s progress '+count('/api/stakeout/progress'));
  assert.equal(count('/api/ui/live'),0,'field.request-ledger-10s no ui live in stakeout');assert.equal((await streams()).length,opened,'field.request-ledger-10s no new stream');assert((await streams()).every(state=>state===2),'field.request-ledger-10s the stream is closed in stakeout');
  for(const path of ['/api/stakeout/live','/api/stakeout/progress','/api/ui/live'])assert(((f.open.max||{})[path]||0)<=1,'field.request-ledger-10s at most one open '+path);
  const back=Date.now();await chooseMode(f.page,'Measure');await waitMode(f.page,'measure');await wait(3000);const after=f.requests.filter(r=>r.at>=back),states=await streams();
  assert.equal(states.filter(state=>state!==2).length,1,'field.request-ledger-10s exactly one open stream after the return');assert(after.filter(r=>r.path==='/api/ui/live').length<=1,'field.request-ledger-10s at most the one fresh poll after the return');
  assert.deepStrictEqual(stakeoutReads(f,back+50).map(r=>r.path),[],'field.request-ledger-10s stakeout reads end');assert.deepStrictEqual(f.errors,[],'field.request-ledger errors');}finally{await f.close();}
}
async function modeHistory(browser){
 const f=await openField(browser,{hook:true,route:'projects',before:withTargets});
 try{await f.page.evaluate(()=>{location.hash='measure';});await f.page.waitForSelector('.field-layout');await f.page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');const length=await f.page.evaluate(()=>history.length);
  await chooseMode(f.page,'Stake out');await waitMode(f.page,'stakeout');assert.equal(f.page.url().split('#')[1],'measure/stakeout','field.mode-history stakeout route');await chooseMode(f.page,'Measure');await waitMode(f.page,'measure');
  assert.equal(await f.page.evaluate(()=>history.length),length,'field.mode-history history length +0');await f.page.goBack();await f.page.waitForFunction(()=>location.hash==='#projects');assert.equal(await f.page.locator('.field-layout').count(),0,'field.mode-history back leaves the field route');assert.deepStrictEqual(f.errors,[],'field.mode-history errors');}finally{await f.close();}
}

async function layoutBreakpoints(browser){
 for(const [width,columns] of [[899,1],[900,2],[1179,2],[1180,3]]){
  const f=await openField(browser,{width,height:800});
  try{const geometry=await f.page.evaluate(()=>{const left=slot=>Math.round(document.querySelector('[data-field-slot='+slot+']').getBoundingClientRect().left);return{lefts:['lead','map','context'].map(left),scroll:document.documentElement.scrollWidth,width:innerWidth,layout:document.documentElement.dataset.layout};});
   assert.equal(new Set(geometry.lefts).size,columns,'field.layout-breakpoints '+width+' columns '+JSON.stringify(geometry.lefts));
   assert(geometry.scroll<=geometry.width,'field.layout-breakpoints '+width+' no horizontal scroll');assert.equal(geometry.layout,'field','field.layout-breakpoints '+width+' field layout');
   assert.deepStrictEqual(f.errors,[],'field.layout-breakpoints '+width+' errors');}finally{await f.close();}
 }
}

const optionState=(page,index)=>page.locator('.field-modebar [role="radio"]').nth(index).evaluate(n=>({disabled:n.disabled,reason:n.querySelector('small').hidden?null:n.querySelector('small').textContent,count:n.querySelector('.kit-count').hidden?null:n.querySelector('.kit-count').textContent,described:n.getAttribute('aria-describedby')}));
async function lockedWithoutTargets(browser){
 const audits=require('./lib/audits');
 for(const [name,sets,points,want] of [['none',0,0,'field.mode_no_targets'],['measured points',0,1,null],['eleven',11,0,null]]){
  const f=await openField(browser,{before:({mock})=>{mock.stakeoutReset();mock.live.active_project.point_count=points;const doc=mock.stakeoutMock.sets.p1[0];mock.stakeoutMock.sets.p1=sets?[{...doc,targets:Array.from({length:sets},(_,i)=>({...doc.targets[0],tid:doc.set_id+'/1/'+i,seq:i}))}]:[];}});
  try{const text=await f.page.evaluate(key=>key&&RtkI18n.t(key),want),open=await f.page.evaluate(()=>RtkI18n.t('field.mode_open',{n:'11'}));
   await until(async()=>{const s=await optionState(f.page,1);return want?s.disabled&&s.reason===text:!s.disabled&&s.count===(sets?open:null);},'field.mode-switch-locked-without-targets '+name+' '+JSON.stringify(await optionState(f.page,1)));
   const s=await optionState(f.page,1);if(want)assert(s.described,'field.mode-switch-locked-without-targets reason is described');
   assert.deepStrictEqual(await audits.auditDisabledReason(f.page),[],'field.mode-switch-locked-without-targets '+name+' disabled reasons');assert.deepStrictEqual(f.errors,[],name+' errors');}finally{await f.close();}
 }
}
async function lockedDuringCapture(browser){
 const {state}=require('./lib/measure-fixture'),{createMockBoard}=require('./lib/mock-board'),fs=require('fs'),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')});
 state(mock,'ready');mock.captureState={epoch:'a1b2c3d4',stack:[],order:40};mock.stakeoutReset();let release;mock.actionAnswers={add_asset:{hold:new Promise(resolve=>{release=resolve;})}};
 const f=await openField(browser,{mock});
 try{await f.page.waitForSelector('.readiness-hero.ready');await until(async()=>!(await optionState(f.page,1)).disabled,'field.mode-switch-locked-during-capture stakeout open first');
  await f.page.locator('[data-action="object-point"]').click();await f.page.locator('dialog.asset-sheet[open] .sheet-actions button[type=submit]').click();await f.page.locator('dialog.asset-sheet').waitFor({state:'detached'});
  const running=await f.page.evaluate(()=>RtkI18n.t('measure.locked',{reason:RtkI18n.v2de&&RtkI18n.getLanguage()==='de'?RtkI18n.v2de['Measurement running']:'Measurement running'}));
  await until(async()=>{const s=await optionState(f.page,1);return s.disabled&&s.reason===running;},'field.mode-switch-locked-during-capture locked with reason '+JSON.stringify(await optionState(f.page,1)));
  release();await until(async()=>!(await optionState(f.page,1)).disabled,'field.mode-switch-locked-during-capture free again',6000);assert.deepStrictEqual(f.errors,[],'locked-during-capture errors');}finally{release();await f.close();}
}
async function largeProjectNoGeometry(browser){
 const {fieldLargeProject}=require('./lib/mock-board'),f=await openField(browser,{before:({mock})=>fieldLargeProject(mock)});
 try{const open=await f.page.evaluate(()=>RtkI18n.t('field.mode_open',{n:(2000).toLocaleString('en-US')}));await until(async()=>(await optionState(f.page,1)).count===open,'field.large-project-no-geometry count '+JSON.stringify(await optionState(f.page,1)));await wait(2500);
  const reads=f.requests.filter(r=>/^\/api\/(tracking\/map|stakeout)/.test(r.path)||/set_id/.test(r.search));
  assert.deepStrictEqual(reads.map(r=>r.path+r.search),['/api/stakeout?project_id=p1'],'field.large-project-no-geometry exactly one overview read');assert.deepStrictEqual(f.errors,[],'large-project errors');}finally{await f.close();}
}

// R-164: the sheet selects nothing; a foreign row is a link to the project's page (the reviewed activation lives there).
const projectB=({mock})=>{mock.stakeoutReset();mock.tracking.projects.push({id:'p3',name:'Synthetic project B',line_count:0,point_count:0,created_at:950,updated_at:990});};
async function headerProjectChip(browser){
 for(const width of [320,390,1280]){
  const f=await openField(browser,{width,height:width===1280?900:844,before:projectB});
  try{const label='field.header-project-chip '+width;await until(async()=>(await f.page.locator('#view-title').innerText())==='Project',label+' title is the project');
   assert.equal(await f.page.locator('#desktop-context-nav').count(),0,label+' no context navigation');
   const pill=await f.page.evaluate(()=>{const node=document.querySelector('#live-state'),hero=document.querySelector('.readiness-hero .hero-state b');return{fits:[...node.querySelectorAll('*')].every(n=>n.scrollWidth<=n.clientWidth+1),text:node.innerText,hero:hero?hero.textContent:''};});
   assert(pill.fits,label+' pill text fits');assert(!pill.hero||!pill.text.includes(pill.hero),label+' the pill carries no gate word '+JSON.stringify(pill));
   if(width!==390){continue;}
   const chip=f.page.locator('#view-title-action button'),box=await chip.boundingBox();assert(box.width>=47.5&&box.height>=47.5,label+' chip target');
   const lineCase=async state=>{f.mock.live.active_line={id:'l2',name:'Synthetic line',state,recording_mode:'route',recording_sec:5,vertex_count:2,length_m:1};await wait(2300);await chip.click();const row=f.page.locator('dialog[open] .kit-list-row',{hasText:'Synthetic project B'});await row.waitFor();
    const reason=await f.page.evaluate(()=>RtkI18n.t('field.project_switch_line'));assert(await row.isDisabled(),label+' '+state+' line: foreign row locked');assert((await f.page.locator('dialog[open]').innerText()).includes(reason),label+' '+state+' line: reason shown');
    await f.page.keyboard.press('Escape');await f.page.waitForFunction(()=>!document.querySelector('dialog[open]'));};
   await lineCase('recording');await lineCase('paused');f.mock.live.active_line=null;await wait(2300);
   await chip.click();const row=f.page.locator('dialog[open] a.kit-list-row[href="/#projects/p3"]',{hasText:'Synthetic project B'});await row.waitFor();assert(!(await row.isDisabled()),label+' row free without a line');
   const rowBox=await row.boundingBox();assert(rowBox.height>=47.5,label+' row target '+JSON.stringify(rowBox));
   assert.equal(await f.page.locator('dialog[open] a.kit-list-row[href="/#projects"]').count(),1,label+' last row leads to Projects');
   await row.click();await f.page.waitForFunction(()=>location.hash==='#projects/p3'&&!document.querySelector('dialog[open]'));
   // #117 E2: the project page names its project in the shell title (no own heading); its header row marks the page.
   await until(async()=>(await f.page.evaluate(()=>location.hash))==='#projects/p3'&&(await f.page.locator('#view-title').innerText().catch(()=>''))==='Synthetic project B'&&await f.page.locator('.project-header').count()===1,label+' lands on the project page');
   const posts=f.requests.filter(r=>r.path==='/api/tracking'&&r.method==='POST');assert.equal(posts.length,0,label+' following a row sends nothing');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
 }
}
async function headerOneAction(browser){
 for(const [width,text] of [[390,true],[1280,false]]){
  const f=await openField(browser,{width,height:width===1280?900:844});
  try{const label='field.header-one-action '+width,state=await f.page.evaluate(()=>{const extra=document.querySelector('#header-extra'),link=extra.querySelector('a'),box=link.getBoundingClientRect(),title=document.querySelector('#view-title');return{children:extra.children.length,href:link.getAttribute('href'),name:link.getAttribute('aria-label'),labelWidth:link.querySelector('.header-action-label').getBoundingClientRect().width,icon:link.querySelector('.field-setup-icon').checkVisibility(),w:box.width,h:box.height,title:title.innerText,titleShown:title.checkVisibility()};});
   assert(state.children<=1,label+' one header action');assert.equal(state.href,'/#measure/setup',label+' field setup');assert.equal(state.name,await f.page.evaluate(()=>RtkI18n.t('ui.field_setup')),label+' accessible name');
   assert(state.w>=47.5&&state.h>=47.5,label+' target '+JSON.stringify(state));assert(state.titleShown&&state.title,label+' title visible');
   assert.deepStrictEqual([state.icon,state.labelWidth>1],text?[true,false]:[false,true],label+' icon on the phone, text from 900 px '+JSON.stringify(state));assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
 }
}

async function mapColumn(browser){
 let f=await openField(browser,{width:1280,height:900});
 try{await f.page.waitForSelector('[data-field-slot=map] .session-map[data-field-map=session]');const box=await f.page.locator('[data-field-slot=map]').boundingBox(),lead=await f.page.locator('[data-field-slot=lead]').boundingBox(),side=await f.page.locator('[data-field-slot=context]').boundingBox();
  assert(box.width>=400,'field.map-column 1280 middle column width '+box.width);assert(lead.x<box.x&&box.x<side.x,'field.map-column 1280 the map is the middle column');assert.deepStrictEqual(f.errors,[],'map-column 1280 errors');}finally{await f.close();}
 f=await openField(browser,{width:390,height:844});
 try{const vertex=n=>({kind:'vertex',line_id:'l9',index:n,record_order:60+n,inventory_epoch:'a1b2c3d4',coordinate:[800000000+n*300,5000000000+n*300,100000],label:'V-'+(n+1)});
  for(const n of [0,1]){f.mock.live.active_line={id:'l9',name:'Synthetic line',state:'recording',recording_mode:'route',recording_sec:5+n,vertex_count:n+1,length_m:n};f.mock.live.undo_candidate=vertex(n);f.mock.live.revision=(f.mock.live.revision||1)+5;f.mock.live.current_fix={...f.mock.live.current_fix,lat_e8:5000000000+n*300,lon_e8:800000000+n*300};await wait(2300);}
  await until(async()=>await f.page.locator('.session-map .map-line').count()===1,'field.map-column a running line draws a path after two vertices',6000);
  const geo=await f.page.evaluate(()=>{const hero=document.querySelector('.readiness-hero').getBoundingClientRect(),map=document.querySelector('.session-map-canvas .survey-map').getBoundingClientRect();return{hero:hero.bottom,top:map.top,height:map.height};});
  assert(Math.abs(geo.height-180)<=2,'field.map-column 390 map height '+JSON.stringify(geo));assert(geo.top>=geo.hero,'field.map-column 390 the map sits below the readiness card');assert.deepStrictEqual(f.errors,[],'map-column 390 errors');}finally{await f.close();}
}

async function context13px(browser){
 const audits=require('./lib/audits');
 for(const width of [390,1280]){const f=await openField(browser,{width,height:900});
  try{const label='field.context-13px '+width;await f.page.waitForSelector('[data-field-slot=context] .conditions');
   if(width<900)for(const summary of await f.page.locator('[data-field-slot=context] .kit-disclosure summary').all())await summary.click();
   assert.equal(await f.page.evaluate(()=>getComputedStyle(document.querySelector('[data-field-slot=context]')).fontSize),'13px',label+' context text 13 px');
   assert.deepStrictEqual(await audits.auditMinFontSize(f.page,{scope:'[data-field-slot=context] *'}),[],label+' minimum font size');
   for(const gone of ['.field-context','.recording-capacity','.measure-reminders','.control-help'])assert.equal(await f.page.locator(gone).count(),0,label+' old card gone '+gone);
   const open=await f.page.locator('[data-field-slot=context] details.kit-disclosure').evaluateAll(nodes=>nodes.map(n=>n.open));assert.deepStrictEqual(open,[true,true],label+' disclosures open');
   assert.equal(await f.page.locator('[data-field-slot=context] [data-field-capacity]').count(),1,label+' capacity row');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}}
 const f=await openField(browser,{width:390,height:900});
 try{assert.deepStrictEqual(await f.page.locator('[data-field-slot=context] details.kit-disclosure').evaluateAll(nodes=>nodes.map(n=>n.open)),[false,false],'field.context-13px phone disclosures closed');}finally{await f.close();}
}
const fieldState=async(f,name,extra)=>{const {state}=require('./lib/measure-fixture');state(f.mock,name);if(extra)extra(f.mock);f.mock.live.undo_candidate={kind:'asset',feature_id:'a1',index:null,record_order:30,inventory_epoch:'a1b2c3d4',label:'P-30',quality:{f:4,h:.012,v:.023,n:5,r:5,a:true}};await f.page.reload();await f.page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');await f.page.waitForSelector('.readiness-hero');await wait(2500);await f.page.evaluate(()=>scrollTo(0,0));};
async function mobile844(browser){
 for(const language of ['de','en']){const f=await openField(browser,{width:390,height:844,language});
  // R-233: the longest block reason (GST missing, its request failed; three lines in German before) while a line runs.
  const gstUart=mock=>{mock.setVerdict(['gst_required','hdop_too_high']);mock.live.gnss_accuracy={state:'uart_error',attempts:3};};
  try{for(const [name,extra,shown] of [['ready'],['required_fix_not_met'],['recording'],['recording',gstUart,'gst-uart-line']]){await fieldState(f,name,extra);const label='field.mobile-844 '+language+' '+(shown||name);
    const parts=await f.page.evaluate(()=>{const bottom=selector=>{const n=document.querySelector(selector);return n&&n.checkVisibility()?n.getBoundingClientRect().bottom:null;};return{height:innerHeight,scroll:scrollY,hero:bottom('.readiness-hero'),metrics:bottom('.readiness-hero .metric-grid'),map:bottom('[data-field-slot=map] .session-map'),last:bottom('.status-last'),buttons:[...document.querySelectorAll('#shell-action-bar button')].filter(n=>n.checkVisibility()).map(n=>n.getBoundingClientRect().bottom)};});
    // R-230: every state (ready with "All 6 conditions met", blocked, line running) ends at least 8 px above the fold.
    const limit=parts.height-8,fits=['hero','metrics','map','last'].every(key=>parts[key]!==null&&parts[key]<=limit)&&parts.buttons.length&&parts.buttons.every(b=>b<=limit);
    assert(fits,label+' parts and bar 8 px above the fold '+JSON.stringify(parts));assert.equal(parts.scroll,0,label+' scroll 0');}
   assert.deepStrictEqual(f.errors,[],'mobile-844 errors');}finally{await f.close();}}
}
async function landscape(browser){
 const audits=require('./lib/audits');
 for(const [width,height] of [[640,320],[915,412]]){const f=await openField(browser,{width,height});
  try{const label='field.landscape '+width+'x'+height;await fieldState(f,'ready');
   const primary=f.page.locator('#shell-action-bar button[data-action="object-point"]');await primary.scrollIntoViewIfNeeded();assert(await primary.isVisible()&&await primary.isEnabled(),label+' primary action reachable');
   assert.deepStrictEqual(await audits.auditOverlap(f.page),[],label+' overlap');
   // PENDING L1b (R-148 finding 9): the fixed bar of the plan is NOT established in landscape; the shell lets it flow when it would
   // cover the readiness card (#110 hysteresis). This case checks reachability and the fixed navigation only.
   const fixed=await f.page.evaluate(()=>{const bottom=document.querySelector('#shell-bottom');return{nav:getComputedStyle(document.querySelector('#mobile-nav')).position,bar:bottom.dataset.placement==='flow'?'flow':getComputedStyle(bottom).position};});
   assert.equal(fixed.nav,'fixed',label+' navigation stays fixed');assert(['fixed','flow'].includes(fixed.bar),label+' bar fixed or in the shell flow '+JSON.stringify(fixed));assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}}
}
async function geometry320(browser){
 const f=await openField(browser,{width:320,height:640,language:'de'});
 try{await fieldState(f,'ready');const geo=await f.page.evaluate(()=>{const hero=document.querySelector('.readiness-hero').getBoundingClientRect(),buttons=[...document.querySelectorAll('#shell-action-bar button')].filter(n=>n.checkVisibility()).map(n=>n.getBoundingClientRect().toJSON());return{height:innerHeight,width:innerWidth,scroll:document.documentElement.scrollWidth,hero:hero.toJSON(),buttons};});
  assert(geo.hero.top<geo.height&&geo.hero.height>0,'field.geometry-320 readiness visible at scroll 0 '+JSON.stringify(geo.hero));assert(geo.buttons.length&&geo.buttons.every(b=>b.bottom<=geo.height&&b.right<=geo.width),'field.geometry-320 actions at scroll 0 '+JSON.stringify(geo.buttons));
  assert(geo.scroll<=geo.width,'field.geometry-320 no horizontal scroll');assert.deepStrictEqual(f.errors,[],'geometry-320 errors');}finally{await f.close();}
}

// R-148 finding 7: on a phone the closed capacity disclosure shows the 80 % and 90 % warnings (real visibility, innerText).
async function capacityWarningVisible(browser){
 const f=await openField(browser,{width:390,height:844});
 try{for(const [used,key] of [[4000,'Recording capacity is running low'],[4500,'Archive a project soon']]){
   f.mock.live.capacity={used,limit:5000,remaining:5000-used,level:used<4500?'notice':'warning',writable:true};
   const text=await f.page.evaluate(k=>RtkI18n.getLanguage()==='de'&&RtkI18n.v2de[k]||k,key),summary=f.page.locator('[data-field-slot=context] details.kit-disclosure:has([data-field-capacity]) summary');
   await until(async()=>(await summary.innerText()).includes(text),'field.capacity-warning '+used+' summary shows the warning',6000);
   assert(await summary.isVisible(),'field.capacity-warning '+used+' summary visible');assert.equal(await summary.locator('.kit-mark').first().isVisible(),true,'field.capacity-warning '+used+' state mark visible');
   assert.equal(await f.page.locator('[data-field-slot=context] details.kit-disclosure:has([data-field-capacity])').evaluate(n=>n.open),false,'field.capacity-warning '+used+' disclosure stays closed');}
  assert.deepStrictEqual(f.errors,[],'capacity-warning errors');}finally{await f.close();}
}
// #112 L1b B6: full capacity and no project are each ONE state form in the hero: one state, one cause, one visible action.
// The count is exact; the negative probe removes the action and the same check must fail.
const heroForm=page=>page.evaluate(()=>{const seen=n=>n.checkVisibility()&&n.getBoundingClientRect().width>0,forms=[...document.querySelectorAll('.readiness-hero [data-state-form]')].filter(seen),form=forms[0];
 return{forms:forms.length,state:form?[...form.querySelectorAll('[data-part=state]')].filter(seen).length:0,cause:form?[...form.querySelectorAll('[data-part=cause]')].filter(seen).length:0,actions:form?[...form.querySelectorAll('button,a[href]')].filter(seen).length:0,
  texts:form?[...form.querySelectorAll('[data-part=state],[data-part=cause],button')].filter(seen).map(n=>n.tagName==='BUTTON'?n.querySelector(':scope>span:not(.kit-mark)').innerText:n.innerText):[]};});
async function exactForm(f,label,texts){const audits=require('./lib/audits'),one={forms:1,state:1,cause:1,actions:1};
 const form=await heroForm(f.page);assert.deepStrictEqual({forms:form.forms,state:form.state,cause:form.cause,actions:form.actions},one,label+' exactly one form, state, cause and action '+JSON.stringify(form));
 assert.deepStrictEqual(form.texts,texts,label+' texts');assert.deepStrictEqual(await audits.auditStateForm(f.page,'.readiness-hero [data-state-form]'),[],label+' auditStateForm');
 const had=await f.page.evaluate(()=>{const button=document.querySelector('.readiness-hero [data-state-form] button');if(button)button.remove();return!!button;});
 const removed=await heroForm(f.page);assert(had&&removed.actions===0,label+' negative probe removed the action');
 assert.notDeepStrictEqual({forms:removed.forms,state:removed.state,cause:removed.cause,actions:removed.actions},one,label+' negative probe: the same check fails without the action');}
async function capacityReached(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.capacity-reached';
  await fieldState(f,'full',mock=>{const p=mock.tracking.projects;p[0].feature_count=20;p[1].feature_count=5;p.push({id:'p3',name:'Synthetic project C',line_count:0,point_count:8,feature_count:8,created_at:950,updated_at:990});mock.tracking.active_line=null;});
  const t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]);
  await exactForm(f,label,[await t('field.cap_reached',{used:'5,000',limit:'5,000'}),await t('field.cap_reached_cause'),'Choose project to archive']);
  assert.equal(await f.page.locator('.readiness-hero .field-reason').isVisible(),false,label+' the hero names no second cause beside the form');
  await f.page.reload();await f.page.waitForSelector('.readiness-hero [data-state-form]:not([hidden])');
  const row=await f.page.locator('[data-field-capacity]').evaluate(n=>({critical:n.classList.contains('critical'),count:n.querySelector('.capacity-count').textContent}));
  assert(row.critical&&row.count.startsWith('5,000 / 5,000'),label+' the capacity row is critical with its count '+JSON.stringify(row));
  const locked=await t('measure.locked',{reason:await t('field.capacity')}),why=await f.page.locator('#shell-action-bar button[data-action="object-point"]').evaluate(n=>({disabled:n.disabled,reason:n.querySelector('.kit-reason').innerText}));
  assert.deepStrictEqual(why,{disabled:true,reason:locked},label+' the locked button names the capacity');
  // E0 (C-RELOAD): after a load on Measure the first tap is refused until the device has confirmed its storage state.
  const since=f.requests.length,chooser=f.page.locator('dialog[open] select[name="project_id"]');
  for(let tap=0;tap<3&&!await chooser.count();tap++){await f.page.locator('.readiness-hero [data-state-form] button').click();await chooser.waitFor({timeout:3000}).catch(()=>{});}
  assert.equal(await chooser.count(),1,label+' the action opens the chooser');
  const offered=await f.page.locator('dialog[open] select[name="project_id"] option').evaluateAll(list=>list.map(n=>n.value));
  assert.deepStrictEqual(offered,['p3','p2'],label+' the offer never lists the active project and sorts by points');
  await f.page.keyboard.press('Escape');await f.page.waitForFunction(()=>!document.querySelector('dialog[open]'));await wait(500);
  assert.equal(f.requests.slice(since).filter(r=>r.method==='POST').length,0,label+' cancelling the chooser writes nothing');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
async function noProject(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.no-project';await fieldState(f,'ready',mock=>{mock.live.active_project=null;});
  const t=key=>f.page.evaluate(k=>RtkI18n.t(k),key);
  await exactForm(f,label,['No project selected',await t('field.no_project_cause'),await t('ui.switch_project')]);
  const stakeout=await optionState(f.page,1);assert(stakeout.disabled&&stakeout.reason===await t('field.mode_no_project'),label+' the mode switch is locked with its reason '+JSON.stringify(stakeout));
  await f.page.reload();await f.page.waitForSelector('.readiness-hero [data-state-form]:not([hidden])');
  const since=f.requests.length;await f.page.locator('.readiness-hero [data-state-form] button').click();await f.page.waitForFunction(()=>location.hash==='#projects');
  assert.equal(f.requests.slice(since).filter(r=>r.method==='POST').length,0,label+' the action only opens the projects');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
// #112 M1 (#126, #127): the start form names the estimated reach; below 1 km a question asks first; its archive offer runs
// the storage owner's chooser (never the shown project) and starts nothing.
const trackingPosts=f=>{const list=[];f.page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname==='/api/tracking')list.push(JSON.parse(r.postData()||'{}').action);});return list;};
const startState=(remaining,counts)=>mock=>{mock.live.active_line=null;mock.tracking.active_line=null;mock.live.capacity={used:5000-remaining,limit:5000,remaining,percent:Math.floor((5000-remaining)/50),level:remaining<100?'critical':'ok',writable:true};
 if(counts)mock.tracking.projects.forEach((p,i)=>{p.feature_count=counts[i]||0;});};
async function openStart(f){await f.page.locator('#shell-action-bar button[data-action="start-line"]').click();const form=f.page.locator('dialog.kit-sheet[open]');await form.waitFor();return form;}
async function askStart(f,title){const form=await openStart(f);await form.locator('[name=name]').fill('Synthetic line');await form.locator('.sheet-actions button[type=submit]').click();
 const question=f.page.locator('dialog.kit-sheet[open]',{hasText:title});await question.waitFor();return question;}
const closed=f=>f.page.waitForFunction(()=>!document.querySelector('dialog[open]'));
// E0 (C-RELOAD): after a load the first storage run is refused until the device confirmed its storage state - ask again.
async function offerFromQuestion(f,title,shown){const offer=await f.page.evaluate(()=>RtkI18n.t('field.cap_offer_archive'));
 for(let tap=0;tap<3;tap++){const question=await askStart(f,title);await question.getByRole('button',{name:offer}).click();
  if(await shown().waitFor({timeout:3000}).then(()=>true,()=>false))return true;await closed(f);}
 return false;}
async function capacityStartEstimate(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.capacity-start-estimate';await fieldState(f,'ready',startState(1372));
  const t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]),form=await openStart(f),hint=form.locator('[data-hint="auto_distance_m"]'),distance=form.locator('[name=auto_distance_m]');
  const expected=await t('field.cap_start_hint',{points:'1,372',reach:'≈ 1.4 km',d:'1.00'});
  await until(async()=>(await hint.innerText())===expected,label+' 1 m names about 1.4 km: '+expected);
  await distance.fill('2');await until(async()=>(await hint.innerText())===await t('field.cap_start_hint',{points:'1,372',reach:'≈ 2.7 km',d:'2.00'}),label+' 2 m names about 2.7 km');
  await distance.fill('0');await until(async()=>(await hint.innerText())==='1,372 points available',label+' 0 m names only the points, no distance');
  await f.page.keyboard.press('Escape');await closed(f);assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
async function capacityStartConfirm(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.capacity-start-confirm-below-1km',posts=trackingPosts(f);await fieldState(f,'ready',startState(100,[20,5]));
  const t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]),title=await t('field.cap_confirm_title',{reach:'≈ 100 m'});
  let question=await askStart(f,title);await question.getByRole('button',{name:await t('action.cancel'),exact:true}).click();await closed(f);await wait(500);
  assert.deepStrictEqual(posts,[],label+' cancel starts nothing');
  const chooser=()=>f.page.locator('dialog[open] select[name="project_id"]');
  assert(await offerFromQuestion(f,title,chooser),label+' the offer opens the project chooser');
  assert.deepStrictEqual(await chooser().locator('option').evaluateAll(list=>list.map(n=>n.value)),['p2'],label+' the chooser never lists the shown project');
  await f.page.keyboard.press('Escape');await closed(f);await wait(500);assert.deepStrictEqual(posts,[],label+' the offer starts nothing and cancelling archives nothing');
  question=await askStart(f,title);await question.locator('.sheet-actions button[type=submit]').click();
  await until(async()=>posts.includes('start_line'),label+' start anyway sends the start',6000);await wait(500);
  assert.deepStrictEqual(posts,['start_line'],label+' exactly one start');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
async function capacityStartActiveOnly(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.capacity-start-confirm-active-only',posts=trackingPosts(f);await fieldState(f,'ready',startState(100,[20,0]));
  const title=await f.page.evaluate(()=>RtkI18n.t('field.cap_confirm_title',{reach:'≈ 100 m'})),hint=()=>f.page.locator('dialog[open]',{hasText:'There are no projects with recorded points to archive.'});
  assert(await offerFromQuestion(f,title,hint),label+' the offer ends with the storage owner\'s hint');
  await f.page.keyboard.press('Escape');await closed(f);await wait(500);
  assert.deepStrictEqual(posts,[],label+' no archive, no start');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
// The alarm tone of M2 needs an audio context resumed inside the user's gesture: the tap on "Start line" primes it.
const AUDIO_DOUBLE=()=>{window.__audio=[];window.AudioContext=class{constructor(){this.state='suspended';window.__audio.push(['new',navigator.userActivation.isActive]);window.__audioContext=this;}
 resume(){window.__audio.push(['resume',navigator.userActivation.isActive]);if(navigator.userActivation.isActive)this.state='running';return Promise.resolve();}};};
async function capacityAudioPrimed(browser){
 const f=await openField(browser,{width:390,height:844,before:({context})=>context.addInitScript(AUDIO_DOUBLE)});
 try{const label='field.capacity-audio-primed-in-gesture';await fieldState(f,'ready',startState(4900));
  const audio=()=>f.page.evaluate(()=>({log:window.__audio,state:window.__audioContext&&window.__audioContext.state}));
  // Every Playwright call into the page carries a user gesture (CDP userGesture): the scripted click runs 6 s later, after that
  // activation expired (5 s), with no call into the page meanwhile.
  await f.page.evaluate(()=>{setTimeout(()=>document.querySelector('#shell-action-bar button[data-action="start-line"]').click(),6000);});await wait(7000);
  await f.page.locator('dialog.kit-sheet[open]').waitFor();
  assert.deepStrictEqual(await audio(),{log:[['new',false],['resume',false]],state:'suspended'},label+' a programmatic call without a gesture plays nothing');
  await f.page.keyboard.press('Escape');await closed(f);await openStart(f);
  assert.deepStrictEqual(await audio(),{log:[['new',false],['resume',false],['resume',true]],state:'running'},label+' the tap resumes the one context inside the gesture');
  await f.page.keyboard.press('Escape');await closed(f);assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
// #112 M2 (#126): the capacity pause banner follows the device state on every page; vibration and tone only at the observed
// transition of the started line; across both announcement regions exactly ONE announcement of the pause (finding 16).
const ALARM_DOUBLE=()=>{const log=window.__alarm={vibrate:0,osc:0,announcer:[],feedback:[]};Navigator.prototype.vibrate=function(){log.vibrate++;return true;};
 window.AudioContext=class{constructor(){this.state='suspended';this.currentTime=0;this.destination={};}resume(){if(navigator.userActivation.isActive)this.state='running';return Promise.resolve();}
  createOscillator(){log.osc++;return{frequency:{},connect:g=>g,start(){},stop(){}};}createGain(){return{gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect:d=>d};}};
 addEventListener('DOMContentLoaded',()=>{for(const [id,list] of [['rtk-announcer','announcer'],['rtk-feedback-live','feedback']]){const node=document.getElementById(id);
  new MutationObserver(()=>log[list].push(node.textContent)).observe(node,{childList:true,characterData:true,subtree:true});}});};
const banner=page=>page.evaluate(()=>{const host=document.getElementById('shell-capacity'),seen=n=>n.checkVisibility()&&n.getBoundingClientRect().width>0;
 return{shown:!!host&&seen(host),state:host&&(host.querySelector('[data-part=state]')||{}).textContent,cause:host&&(host.querySelector('[data-part=cause]')||{}).textContent,
  buttons:host?[...host.querySelectorAll('button')].filter(seen).length:0,dismiss:host?host.querySelectorAll('[data-feedback-dismiss]').length:0,role:host&&host.getAttribute('role'),live:host&&host.getAttribute('aria-live')};});
async function capacityPausedAlarm(browser){
 const f=await openField(browser,{width:390,height:844,hook:true,before:({context})=>context.addInitScript(ALARM_DOUBLE)});
 try{const label='field.capacity-paused-alarm',t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]),alarm=()=>f.page.evaluate(()=>window.__alarm),v2=k=>f.page.evaluate(k=>RtkI18n.getLanguage()==='de'&&RtkI18n.v2de[k]||k,k);
  // A receiver with a new fix_seq in every packet keeps the hero ready while the line records (else the local expiry, R-89 Q-C,
  // would block it after 3 s and the hero's "blocked" transition would not be tested).
  await fieldState(f,'ready',mock=>{startState(4969)(mock);delete mock.live.current_fix.fix_seq;});f.mock.captureState={epoch:'a1b2c3d4',stack:[],order:40};
  // The tap on "Start line" primes the tone (M1); above 1 km the form starts the (route) line without a question.
  const form=await openStart(f);await form.locator('[name=name]').fill('Synthetic line');await form.locator('[name=recording_mode]').selectOption('route');
  await form.locator('.sheet-actions button[type=submit]').click();await closed(f);
  await f.page.waitForFunction(()=>(__fieldTest.store.state.live.active_line||{}).state==='recording',null,{timeout:8000});await wait(1500);
  assert.equal((await banner(f.page)).shown,false,label+' no banner while recording');
  assert.equal(await f.page.evaluate(()=>document.querySelector('.readiness-hero').classList.contains('ready')),true,label+' the hero is ready while the line records');
  await f.page.evaluate(()=>{window.__alarm.announcer=[];window.__alarm.feedback=[];});f.mock.capacityTransition();
  const paused=await t('field.cap_paused_state'),cause=await t('field.cap_paused_cause',{used:'5,000',limit:'5,000'});
  await until(async()=>(await banner(f.page)).shown,label+' the banner appears with the pause',8000);await wait(1500);
  assert.deepStrictEqual(await banner(f.page),{shown:true,state:paused,cause,buttons:1,dismiss:0,role:null,live:null},label+' one state, one cause, one action, no close, no live role');
  let log=await alarm();assert.deepStrictEqual([log.vibrate,log.osc],[1,1],label+' one vibration and one tone at the transition');
  const limit=await v2('Point limit reached');
  assert.deepStrictEqual([log.feedback,log.announcer],[[limit],[]],label+' exactly one announcement across both regions '+JSON.stringify(log));
  const hero=await f.page.evaluate(()=>document.querySelector('.readiness-hero .hero-state b').textContent);
  assert.equal(hero,await v2('Recording paused — point limit reached'),label+' the same packet: the hero shows the same pause');
  await f.page.locator('#shell-capacity button').focus();await wait(3500);log=await alarm();
  assert.deepStrictEqual([log.vibrate,log.osc,log.feedback.length,log.announcer.length],[1,1,1,0],label+' further frames of the same pause: nothing more');
  assert.equal(await f.page.evaluate(()=>document.activeElement===document.querySelector('#shell-capacity button')),true,label+' the focus stays on the banner action');
  await f.page.reload();await f.page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
  await until(async()=>(await banner(f.page)).shown,label+' reload: the banner from the state',8000);await wait(2500);log=await alarm();
  assert.deepStrictEqual([log.vibrate,log.osc],[0,0],label+' reload into the pause: no alarm');
  f.mock.live.active_line={...f.mock.live.active_line,state:'recording',pause_reason:null};f.mock.live.capacity={...f.mock.live.capacity,used:31,remaining:4969,percent:1,level:'ok'};
  await until(async()=>!(await banner(f.page)).shown,label+' resumed: the banner is gone',8000);await wait(1500);
  await f.page.evaluate(()=>{window.__alarm.announcer=[];});f.mock.failLive=true;
  await until(async()=>(await alarm()).announcer.length>0,label+' the next hero transition (connection lost) is announced as before',25000);
  assert.deepStrictEqual(f.errors,[],label+' errors');}finally{f.mock.failLive=false;await f.close();}
}
async function capacityWarning90(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.capacity-warning-90',t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]),entry=f.page.locator('#feedback-dock .feedback-item[data-key="capacity-reach"]');
  await fieldState(f,'recording',mock=>{mock.live.capacity={used:4550,limit:5000,remaining:450,percent:91,level:'warning',writable:true};});
  const reach=await t('field.cap_warn_reach',{percent:91,reach:'≈ 190 m'});
  await until(async()=>await entry.count()===1&&(await entry.innerText()).includes(reach),label+' a recording line at 91 % names where it stops: '+reach,8000);
  assert(await entry.isVisible(),label+' visible on the field page');
  f.mock.live.active_line={...f.mock.live.active_line,vertex_count:5,auto_distance_m:0};
  await until(async()=>(await entry.innerText()).includes('Only 450 points available'),label+' without an estimate: the points text',8000);
  assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
// R-148 finding 8: with a lost connection the conditions summary never counts the unknown rows as met.
async function conditionsLostSummary(browser){
 const f=await openField(browser,{width:1280,height:900});
 try{const box=f.page.locator('[data-field-slot=context] details.conditions summary');await until(async()=>/\d/.test(await box.innerText()),'field.conditions-lost summary counts first');
  f.mock.failLive=true;await f.page.waitForFunction(()=>document.querySelector('.readiness-hero.stale-critical')&&[...document.querySelectorAll('.condition-list>.condition')].every(n=>n.classList.contains('unknown')),null,{timeout:25000});
  const noData=await f.page.evaluate(()=>RtkI18n.t('ui.why_no_data'));await until(async()=>(await box.innerText()).includes(noData),'field.conditions-lost summary says no current data',4000);
  assert(!/\d+ (of|von) \d+/.test(await box.innerText()),'field.conditions-lost no met count over unknown rows');}finally{f.mock.failLive=false;await f.close();}
}
// R-164 decision 2: the switch's pause answer adopts nothing; the switch to Stake out follows the device's own data.
async function modePauseFollowsDevice(browser){
 for(const device of ['paused','still-recording']){
  const f=await openField(browser,{before:({mock,page})=>{mock.stakeoutReset();mock.live.active_line={id:'l2',name:'Synthetic line',state:'recording',recording_mode:'route',recording_sec:5,vertex_count:2,length_m:1};
   return page.route('http://local.test/api/tracking',route=>{const request=route.request();if(request.method()!=='POST'||request.postDataJSON().action!=='pause')return route.fallback();
    if(device==='paused')mock.live.active_line.state='paused';mock.live.revision=(mock.live.revision||1)+1;
    // The answer claims a paused line in both cases; with 'still-recording' the device data says otherwise (Resume elsewhere).
    return route.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,tracking_live:{revision:mock.live.revision,active_line:{...mock.live.active_line,state:'paused'}}})});});}});
  try{const label='field.mode-pause-follows-device '+device;await until(async()=>!(await optionState(f.page,1)).disabled,label+' stake out open');
   await chooseMode(f.page,'Stake out');const dialog=f.page.locator('dialog[open]');await dialog.waitFor();await dialog.getByRole('button',{name:'Pause',exact:true}).click();
   if(device==='paused'){await f.page.waitForFunction(()=>location.hash==='#measure/stakeout',null,{timeout:6000});}
   else{const text=await f.page.evaluate(()=>RtkI18n.t('field.pause_wait'));await until(async()=>(await f.page.locator('#feedback-dock').innerText()).includes(text),label+' message after the bound',12000);
    assert.equal(f.page.url().split('#')[1],'measure',label+' stays in Measure');assert.equal(await f.page.evaluate(()=>document.querySelector('.field-layout').dataset.fieldMode),'measure',label+' mode measure');
    assert(!(await optionState(f.page,1)).disabled,label+' the switch stays usable');assert(await f.page.locator('#shell-action-bar button[data-action]:not([disabled])').count()>0,label+' measure actions usable');}
   const posts=f.requests.filter(r=>r.path==='/api/tracking'&&r.method==='POST');assert.equal(posts.length,1,label+' exactly one pause post');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
 }
}
// #112 B1 field.held-values: silence keeps the card and the tiles in place; the tiles hold their values grey with a growing age,
// the gate stays closed (never empty, never ok); fresh data brings the green ready state back.
// A ready board whose receiver delivers a new fix_seq with every packet (the measure fixture pins one; the local expiry, R-89 Q-C,
// would end it after 3 s).
const readyBoard=({mock})=>{require('./lib/measure-fixture').state(mock,'ready');delete mock.live.current_fix.fix_seq;};
async function heldValues(browser){
 const f=await openField(browser,{width:1280,height:900,before:readyBoard});
 try{const page=f.page,label='field.held-values';await page.waitForSelector('.readiness-hero.ready');await wait(2500);
  const look=()=>page.evaluate(()=>{const r=n=>{const b=n.getBoundingClientRect();return[b.left,b.top,b.width];},hero=document.querySelector('.readiness-hero'),tiles=[...hero.querySelectorAll('.kit-metric')];
   return{hero:r(hero),tiles:tiles.map(r),ready:hero.classList.contains('ready'),states:tiles.map(n=>n.querySelector('.kit-mark').dataset.state),values:tiles.map(n=>n.querySelector('.num').textContent),notes:tiles.map(n=>(n.querySelector('.kit-metric-note')||{}).textContent||''),cls:window.__fieldShift};});
  await page.evaluate(()=>{window.__fieldShift=0;new PerformanceObserver(list=>{for(const e of list.getEntries())if(!e.hadRecentInput)window.__fieldShift+=e.value;}).observe({type:'layout-shift'});});
  const before=await look();assert(before.ready&&before.states.every(s=>s==='ok'),label+' starts ready '+JSON.stringify(before));
  f.mock.blockLive();const ages=[];
  for(let second=1;second<=12;second++){await wait(1000);const now=await look();
   // Until the loss (10 s) nothing moves; the loss names itself in one reason line under the title (one shift, CLS below).
   if(second<10)for(const [i,box] of now.tiles.entries())for(const [k,v] of box.entries())assert(Math.abs(v-before.tiles[i][k])<=0.5,label+' tile '+i+' stays in place at '+second+' s '+JSON.stringify([before,now]));
   for(const [k,v] of now.hero.slice(0,3).entries())assert(Math.abs(v-before.hero[k])<=0.5,label+' card stays in place at '+second+' s');
   if(second>=4){assert(!now.ready,label+' the gate is closed at '+second+' s');assert.deepStrictEqual(now.states.slice(0,2),['stale','stale'],label+' H/V held grey at '+second+' s');
    assert.deepStrictEqual(now.values.slice(0,2),before.values.slice(0,2),label+' held values unchanged at '+second+' s');assert(now.states.every(s=>s!=='ok'),label+' never ok while silent');
    const age=Number((now.notes[0].match(/\d+/)||[])[0]);assert(Number.isFinite(age),label+' the note names an age '+now.notes[0]);ages.push(age);}}
  assert(ages.every((a,i)=>!i||a>=ages[i-1])&&ages.at(-1)>=ages[0]+6,label+' the age grows '+JSON.stringify(ages));
  const after=await look();assert(after.cls<0.01,label+' layout shift '+after.cls);
  f.mock.releaseLive();await until(async()=>{const now=await look();return now.ready&&now.states.every(s=>s==='ok');},label+' fresh data are ready and ok again',8000).catch(async e=>{throw Error(e.message+' '+JSON.stringify(await look()));});
  assert.deepStrictEqual(f.errors,[],label+' errors');}finally{f.mock.releaseLive();await f.close();}
}
// #112 B1 field.local-expiry (R-89 Q-C): the same fix_seq for 3 s closes only the hero; the buttons stay as the device says.
async function localExpiry(browser){
 const label='field.local-expiry';
 const pin=async f=>{await f.page.waitForSelector('.readiness-hero.ready');const seq=await f.page.evaluate(()=>__fieldTest.store.state.live.current_fix.fix_seq)+5;f.mock.live.current_fix={...f.mock.live.current_fix,fix_seq:seq,fix_age_ms:100};return seq;};
 const hero=f=>f.page.evaluate(()=>{const h=document.querySelector('.readiness-hero');return{ready:h.classList.contains('ready'),title:h.querySelector('.hero-state b').textContent};});
 const button=(f,id)=>f.page.evaluate(id=>{const b=document.querySelector('#shell-action-bar button[data-action="'+id+'"]');return b&&{disabled:b.disabled,text:b.innerText};},id);
 const outdated=f=>until(async()=>{const h=await hero(f),text=await f.page.evaluate(()=>RtkI18n.t('ui.fix_stale_short'));return!h.ready&&h.title===text;},label+' the hero leaves ready after 3 s',9000);
 let f=await openField(browser,{width:390,height:844,hook:true,before:readyBoard});
 try{const seq=await pin(f);await outdated(f);const locked=await f.page.evaluate(()=>RtkI18n.t('measure.locked',{reason:''}));
  for(const id of ['object-point','start-line']){const b=await button(f,id);assert(b&&!b.disabled&&!b.text.includes(locked),label+' (a) '+id+' stays usable '+JSON.stringify(b));}
  f.mock.live.current_fix={...f.mock.live.current_fix,stale:true};
  await until(async()=>{const b=await button(f,'object-point');return b&&b.disabled;},label+' (c) a stale device fix locks the buttons',8000);assert(!(await hero(f)).ready,label+' (c) never ready');
  f.mock.live.current_fix={...f.mock.live.current_fix,stale:false,fix_seq:seq+100,fix_age_ms:100};
  await until(async()=>(await hero(f)).ready,label+' (c) a new fix_seq makes the hero ready again',9000);
  assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
 f=await openField(browser,{width:390,height:844,hook:true,before:readyBoard});
 try{const posts=[];f.page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname==='/api/tracking')posts.push(JSON.parse(r.postData()||'{}'));});
  f.mock.live.active_line={id:'l7',name:'Synthetic line',state:'recording',recording_mode:'route',recording_sec:5,vertex_count:1,length_m:0,auto_distance_m:0};await until(async()=>!!(await button(f,'add-vertex')),label+' (b) the manual line offers a line point',6000);
  await pin(f);await outdated(f);await f.page.locator('#shell-action-bar button[data-action="add-vertex"]').click();
  await until(async()=>posts.some(p=>p.action==='add_vertex'),label+' (b) the tap sends',8000);await wait(1500);
  assert.equal(posts.filter(p=>p.action==='add_vertex').length,1,label+' (b) exactly one add_vertex post');assert.deepStrictEqual(f.errors,[],label+' (b) errors');}finally{await f.close();}
}
async function main(){const {chromium}=require('playwright'),browser=await chromium.launch();let checked=0;
 try{for(const [name,run] of Object.entries(CASES)){await run(browser);checked++;console.log('field case ok: '+name);}}finally{await browser.close();}
 console.log('field-cases='+checked);console.log('field=ok');}
// #114 S41-Z: a failed survey load names its cause in words (every code the firmware sends: main.py:288, main.py:330 without
// a code in safe mode, tracking/restore.py:756/780/784) and offers the raw export as two plain download links under the
// form and on the device's maintenance page; nothing of it once the survey loaded, and none of it writes.
async function startupRawExport(browser){
 const f=await openField(browser,{width:390,height:844});
 try{const label='field.startup-error',t=(key,values)=>f.page.evaluate(([k,v])=>RtkI18n.t(k,v),[key,values]),since=f.requests.length;
  const box=scope=>f.page.evaluate(scope=>{const node=document.querySelector(scope+' .raw-export'),seen=n=>n.checkVisibility()&&n.getBoundingClientRect().width>0;if(!node||!seen(node))return null;
   return{links:[...node.querySelectorAll('a[href]')].filter(seen).map(a=>[a.getAttribute('href'),a.hasAttribute('download'),a.innerText.trim(),a.getBoundingClientRect().height>=47.5]),text:node.innerText};},scope);
  const cause=()=>f.page.evaluate(()=>document.querySelector('.readiness-hero [data-state-form] [data-part=cause]')?.innerText);
  await fieldState(f,'ready',mock=>{mock.live.tracking_startup={state:'error',code:'survey_recovery_failed'};});
  const expected=[['/api/tracking/raw',true,await t('measure.raw_export'),true],['/api/tracking/raw?archives=1',true,await t('measure.raw_export_archives'),true]];
  let got=await box('.readiness-hero');assert(got,label+' the links are shown');assert.deepStrictEqual(got.links,expected,label+' two plain download links');
  for(const key of ['measure.raw_private','measure.raw_retry'])assert(got.text.includes(await t(key)),label+' '+key);
  assert.deepStrictEqual(await require('./lib/audits').auditStateForm(f.page,'.readiness-hero [data-state-form]'),[],label+' the form keeps one action');
  for(const [code,key] of [['survey_recovery_failed','measure.startup_recovery_failed'],['restore_commit_unreadable','measure.startup_restore_unreadable'],['restore_install_failed','measure.startup_restore_install'],[undefined,'measure.startup_safe_mode'],['a_future_code','measure.startup_unknown']]){
   f.mock.live.tracking_startup={state:'error',code};const want=await t(key)+(code==='a_future_code'?' ('+code+')':'');
   await until(async()=>await cause()===want,label+' cause for '+code+': '+await cause()+' != '+want,8000);}
  f.mock.live.tracking_startup={state:'loading'};await until(async()=>await box('.readiness-hero')===null,label+' no links while the survey loads',8000);
  f.mock.live.tracking_startup={state:'error',code:'survey_recovery_failed'};await until(async()=>await box('.readiness-hero')!==null,label+' the links again',8000);
  await f.page.evaluate(()=>{location.hash='device/maintenance';});await f.page.waitForSelector('.maintenance-layout');
  got=await box('.maintenance-layout');assert(got,label+' the maintenance page offers the links too');assert.deepStrictEqual(got.links,expected,label+' maintenance links');
  // Fix 2: the open maintenance page follows the device without a remount or a second read, in both directions.
  const follow=async(startup,shown,what)=>{const reads=f.requests.length;await f.page.evaluate(()=>{window.__s41zMaint=document.querySelector('.maintenance-layout');});f.mock.live.tracking_startup=startup;
   await until(async()=>(await box('.maintenance-layout')!==null)===shown,label+' '+what,15000);assert(await f.page.evaluate(()=>window.__s41zMaint===document.querySelector('.maintenance-layout')),label+' '+what+': no remount');
   const other=f.requests.slice(reads).filter(r=>r.path!=='/api/ui/live').map(r=>r.method+' '+r.path);assert.deepStrictEqual(other,[],label+' '+what+': no second request');};
  await follow({state:'loading'},false,'no maintenance links while the survey loads');
  await follow({state:'error',code:'survey_recovery_failed'},true,'an error frame brings them back');
  await follow({state:'ready'},false,'healthy data removes the maintenance links');
  await f.page.evaluate(()=>{location.hash='measure';});await f.page.waitForSelector('.readiness-hero');
  await fieldState(f,'ready',mock=>{mock.live.tracking_startup={state:'ready'};});
  assert.equal(await box('.readiness-hero'),null,label+' nothing once the survey loaded');
  await f.page.evaluate(()=>{location.hash='device/maintenance';});await f.page.waitForSelector('.maintenance-layout');await wait(500);
  assert.equal(await box('.maintenance-layout'),null,label+' no maintenance row once the survey loaded');
  await follow({state:'error',code:'survey_recovery_failed'},true,'an error frame after the mount brings the links');f.mock.live.tracking_startup={state:'ready'};
  assert.deepStrictEqual(f.requests.slice(since).filter(r=>r.method!=='GET'||r.path==='/api/tracking/raw'),[],label+' nothing written or fetched');assert.deepStrictEqual(f.errors,[],label+' errors');}finally{await f.close();}
}
const CASES={'layout-breakpoints':layoutBreakpoints,'mode-late-answer':modeLateAnswer,'ui-live-held-across-switches':uiLiveHeldAcrossSwitches,'request-ledger-10s':requestLedger,'mode-history':modeHistory,'mode-switch-locked-without-targets':lockedWithoutTargets,'mode-switch-locked-during-capture':lockedDuringCapture,'large-project-no-geometry':largeProjectNoGeometry,'header-project-chip':headerProjectChip,'mode-pause-follows-device':modePauseFollowsDevice,'header-one-action':headerOneAction,'map-column':mapColumn,'context-13px':context13px,'mobile-844':mobile844,'landscape (fixed bar pending L1b)':landscape,'geometry-320':geometry320,'capacity-warning':capacityWarningVisible,'capacity-reached':capacityReached,'no-project':noProject,'capacity-start-estimate':capacityStartEstimate,'capacity-start-confirm-below-1km':capacityStartConfirm,'capacity-start-confirm-active-only':capacityStartActiveOnly,'capacity-audio-primed-in-gesture':capacityAudioPrimed,'capacity-paused-alarm':capacityPausedAlarm,'capacity-warning-90':capacityWarning90,'conditions-lost':conditionsLostSummary,'held-values':heldValues,'local-expiry':localExpiry,'startup-raw-export':startupRawExport};
module.exports={main,CASES};if(require.main===module)main().catch(e=>{console.error(e);process.exit(1);});
