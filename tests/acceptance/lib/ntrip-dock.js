// SPDX-License-Identifier: AGPL-3.0-only
// #119 V2: the caster steps live in the action bar from the save on, against the bundled app. Synthetic local.test requests only.
const assert=require('assert'),fs=require('fs');
const {createMockBoard}=require('./mock-board'),audits=require('./audits'),visual=require('./visual'),{openFallback,leaveForm}=require('./ntrip-recovery');
const HOOK='globalThis.dockTest={publish(live){acceptLive(live);},stale(){liveAt=performance.now()-20000;liveDialogChecks.forEach(fn=>fn());}};';
const words=language=>require(process.cwd()+'/i18n.js').dictionaries[language];
const fill=(text,values)=>text.replace(/\{(\w+)\}/g,(_,key)=>String(values[key]));
const CONFIG={wifi_ssid:'Field',wifi_pass_set:true,wifi_networks:[],ntrip_revision:'12345678:0',ntrip_enabled:true,ntrip_host:'caster.invalid',ntrip_port:2101,ntrip_mount:'SYNTH',ntrip_user:'synthetic',ntrip_pass_set:true,ntrip_fallback_host:'',ntrip_fallback_port:2101,ntrip_fallback_mount:'',ntrip_fallback_user:'',ntrip_fallback_pass_set:false,staging:{keys:[],revision:'12345678-1',restart_required:false}};
// The firmware's refusal while a trial runs or its journal is locked (web._ntrip_trial_refused): the same text for both codes.
const REFUSAL='The caster trial must finish before another caster change.';
const refusal=code=>({status:409,contentType:'application/json',body:JSON.stringify({error:code,message:REFUSAL})});

// One connections page: `trial` decides whether an accepted caster change starts a trial; PUT can be held or refused, the
// first `failures` reads of the configuration fail, the live link can drop, the Wi-Fi scan can be held, a restart marker seeded.
async function open(browser,{language='en',trial=true,viewport={width:390,height:900},clock=false,marker=null,failures=0,form=true}={}){
 const context=await browser.newContext({viewport}),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),errors=[];
 const state={config:structuredClone(CONFIG),live:structuredClone(mock.live),trial,writes:0,applies:0,reads:0,putHold:null,refuse:null,failures,liveDown:false,scans:0,scanHold:null,applyId:null,connected:false,proof:false};
 state.live.system={...state.live.system,boot_id:'12345678'};state.live.tracking_startup={state:'ready'};
 state.live.network={...state.live.network,access_state:'ONLINE',ntrip_state:'streaming',ntrip_config_loads:10,ntrip_trial:null,msm_age_sec:0};
 page.on('pageerror',e=>errors.push(e.message));await context.addInitScript(value=>localStorage.setItem('rtk-language',value),language);if(clock)await page.clock.install();
 if(marker)await context.addInitScript(value=>{if(!sessionStorage.getItem('rtk-restart-seeded')){sessionStorage.setItem('rtk-restart-seeded','1');sessionStorage.setItem('rtk-restart-watch',JSON.stringify({...value,started_ms:Date.now()}));}},marker);
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()),method=route.request().method();assert.equal(url.origin,'http://local.test','external network refused');
  if(url.pathname==='/api/session'){if(method==='DELETE')state.signedOut=true;return route.fulfill({contentType:'application/json',body:'{"authenticated":true,"csrf_token":"synthetic"}'});}
  if(url.pathname==='/app.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')});
  if(url.pathname==='/api/config'){
   if(method==='PUT'){
    state.writes++;if(state.putHold)await state.putHold;if(state.refuse)return route.fulfill(state.refuse).catch(()=>{});
    const changes=route.request().postDataJSON(),caster=Object.keys(changes).some(key=>key.startsWith('ntrip_')),applies=caster&&state.trial,wifi=Object.keys(changes).filter(key=>key.startsWith('wifi_'));
    for(const [key,value] of Object.entries(changes)){if(key.endsWith('_pass'))state.config[key+'_set']=true;else state.config[key]=value;}
    state.config.ntrip_revision='12345678:'+state.writes;
    if(caster)state.live.network={...state.live.network,ntrip_config_loads:11,msm_age_sec:state.proof?0:null,ntrip_trial:applies?{state:'running',remaining_sec:60,previous_label:'SYNTH',reason:null}:null};
    // A Wi-Fi change waits in the device memory for a restart (staged); the caster part applies now.
    return route.fulfill({contentType:'application/json',body:JSON.stringify({restart_required:wifi.length>0,staging_revision:'12345678-2',staged:wifi,applied:Object.keys(changes).filter(key=>!key.startsWith('wifi_')),trial:{applies,window_sec:applies?60:0,load_before:10,revision:state.config.ntrip_revision}})}).catch(()=>{});
   }
   state.reads++;if(state.failures>0){state.failures--;return route.fulfill({status:503,contentType:'application/json',body:'{"error":"busy"}'});}
   return route.fulfill({contentType:'application/json',body:JSON.stringify(state.config)});
  }
  if(url.pathname==='/api/config/apply'){state.applies++;state.applyId=route.request().postDataJSON().apply_id;return route.fulfill({contentType:'application/json',body:'{"applying":true}'});}
  if(url.pathname==='/api/config-result')return route.fulfill({contentType:'application/json',body:JSON.stringify(state.connected?{status:'connected',apply_id:state.applyId,boot_id:state.live.system.boot_id,details:{ssid:'Changed field'}}:{status:'none',apply_id:null,boot_id:null})});
  if(url.pathname==='/api/wifi-scan'){state.scans++;if(state.scanHold)await state.scanHold;return route.fulfill({contentType:'application/json',body:JSON.stringify({status:'ready',networks:[{ssid:'Field',rssi:-50}]})}).catch(()=>{});}
  if(url.pathname==='/api/ui/live')return state.liveDown?route.fulfill({status:503,contentType:'application/json',body:'{"error":"busy"}'}):route.fulfill({contentType:'application/json',body:JSON.stringify(state.live)});
  return mock.fixture(route);
 });
 await page.goto('http://local.test/#device/connections/edit/ntrip');
 const mounted=()=>page.waitForFunction(()=>document.querySelector('main form.configuration-layout')&&document.querySelector('#app-main[aria-busy="false"]'));if(form)await mounted();
 const publish=async()=>page.evaluate(live=>dockTest.publish(live),state.live);if(form)await publish();
 const hold=()=>{let release;state.putHold=new Promise(resolve=>release=resolve);return()=>{state.putHold=null;release();};};
 // Change the host and confirm "Save" in the review; returns once the request left (held or answered).
 const startSave=async(host='candidate.invalid')=>{const before=state.writes;if(host)await page.locator('[name="ntrip_host"]').fill(host);await page.locator('#shell-action-bar .kit-actions button').last().click();await page.waitForSelector('.config-review:not([hidden])');await page.locator('.config-review button').first().click();for(let i=0;i<200&&state.writes===before;i++)await page.waitForTimeout(10);assert.equal(state.writes,before+1,'the save sent one PUT');};
 const settle=()=>page.waitForFunction(()=>!document.querySelector('form.configuration-layout').configBusy);
 // What the dock shows: visibility of the list, the two buttons, the note and the dock buttons; the rows; the status line.
 const dock=()=>page.evaluate(()=>{const v=node=>Boolean(node&&node.checkVisibility()),root=document.querySelector('#shell-action-bar .config-dock'),panel=root&&root.querySelector('.ntrip-progress'),note=root&&root.querySelector('.config-dock-note'),own=[...(root?root.querySelectorAll('.inline-actions button'):[])],form=document.querySelector('form.configuration-layout');
  return{list:v(panel),bar:v(root&&root.querySelector('.kit-actions')),note:v(note)?note.textContent:null,edit:v(own[0]),close:v(own[1]),rows:panel?[...panel.querySelectorAll('.kit-steps li')].map(li=>li.dataset.state):[],
   status:form?form.querySelector('p.notice[role=status]').textContent:null,inForm:form?form.querySelectorAll('.ntrip-progress').length:null,visible:[...document.querySelectorAll('#shell-action-bar button')].filter(v).length,dirty:form&&form.dataset.dirty};});
 const until=(check,label)=>page.waitForFunction(check,null,{timeout:5000}).catch(error=>{error.message=label+': '+error.message;throw error;});
 const ownButton=name=>page.locator('#shell-action-bar .config-dock .inline-actions').getByRole('button',{name,exact:true});
 return {page,context,state,errors,publish,mounted,hold,startSave,settle,dock,until,ownButton,dict:words(language),close:async()=>{assert.deepEqual(errors,[]);await context.close();}};
}
const reason=(page,name)=>page.evaluate(name=>{const input=document.querySelector(`[name="${name}"]`),note=input.getAttribute('aria-describedby');return{disabled:input.disabled,note:note?document.getElementById(note).textContent:''};},name);
const listShown=()=>document.querySelector('#shell-action-bar .ntrip-progress').checkVisibility();
const listHidden=()=>!document.querySelector('#shell-action-bar .ntrip-progress').checkVisibility();

// dock-not-before-save, dock-appears-with-the-save, dock-names-the-fall-back-target, dock-covers-while-locked, dock-close.
async function dockFromTheSave(browser,language){
 const label=`dock ${language}`,f=await open(browser,{language}),{page,state,dict}=f;
 let seen=await f.dock();
 assert.deepEqual([seen.list,seen.inForm,seen.visible,seen.bar],[false,0,2,true],label+': dock-not-before-save');
 assert.equal(await page.locator('#shell-action-bar .config-dock .ntrip-progress').count(),1,label+': the list is attached in the action bar');
 await page.locator('[name="ntrip_host"]').fill('candidate.invalid');await page.locator('#shell-action-bar .kit-actions button').last().click();await page.waitForSelector('.config-review:not([hidden])');
 assert.equal((await f.dock()).list,false,label+': the review alone shows no list');
 const release=f.hold();await page.locator('.config-review button').first().click();
 await f.until(listShown,label+': dock-appears-with-the-save');
 await f.until(()=>!document.querySelector('#shell-action-bar .kit-actions').checkVisibility(),label+': the locked buttons are covered');
 assert.equal(await page.locator('#shell-action-bar .ntrip-progress .kit-steps li').first().getAttribute('aria-current'),'step',label+': the check runs');
 assert.equal(await page.locator('#shell-action-bar .ntrip-progress .kit-section-label').textContent(),dict['ntrip.progress'],label+': title');
 const locked=await reason(page,'ntrip_host');assert(locked.disabled&&locked.note.includes(dict['ntrip.busy']),label+': fields locked with the busy reason');
 for(let i=0;i<200&&state.writes===0;i++)await page.waitForTimeout(10);assert.equal(state.writes,1,label+': one held PUT');release();await f.settle();
 // dock-names-the-fall-back-target: the running trial names the source it returns to; the corrections row counts down.
 state.live.network.ntrip_trial={state:'running',remaining_sec:42,previous_label:'SYNTH',reason:null};await f.publish();
 await f.until(()=>document.querySelector('#shell-action-bar .config-dock-note').checkVisibility(),label+': note');
 seen=await f.dock();
 assert.equal(seen.note,fill(dict['ntrip.dock_fallback'],{endpoint:'SYNTH'}),label+': fall-back target');
 assert.match(await page.locator('#shell-action-bar .ntrip-progress .kit-steps li').nth(3).innerText(),/42/,label+': remaining seconds');
 assert.deepEqual([seen.list,seen.bar,seen.edit,seen.close],[true,false,false,false],label+': dock-covers-while-locked during the trial');
 state.live.network.ntrip_trial.remaining_sec=0;await f.publish();
 assert((await page.locator('#shell-action-bar .ntrip-progress .kit-steps li').nth(3).innerText()).includes(dict['ntrip.reverting']),label+': reverting');
 assert.equal((await f.dock()).note,fill(dict['ntrip.dock_fallback'],{endpoint:'SYNTH'}),label+': the note stays at zero');
 state.live.network.ntrip_trial={state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null};state.live.network.msm_age_sec=0;await f.publish();
 await f.until(()=>[...document.querySelectorAll('#shell-action-bar .ntrip-progress .kit-steps li')].every(li=>li.dataset.state==='done')&&document.querySelector('#shell-action-bar .kit-actions').checkVisibility(),label+': confirmed');
 seen=await f.dock();
 assert.deepEqual([seen.list,seen.note,seen.close,seen.edit,seen.bar],[true,null,true,false,true],label+': confirmed shows Close and the two buttons');
 assert.equal(await page.locator('#shell-action-bar .kit-actions button').last().isDisabled(),false,label+': save unlocked');
 // dock-close: hides the list only; the form and its status line stay; a new save shows it again.
 const before=await f.dock();await f.ownButton(dict['ui.guided_action_close']).click();
 seen=await f.dock();assert.deepEqual([seen.list,seen.status,seen.dirty],[false,before.status,before.dirty],label+': dock-close');
 await f.startSave('second.invalid');await f.until(listShown,label+': a new save shows the list again');assert.equal(state.writes,2);
 await f.settle();await f.close();
}

// dock-covers-while-locked (T7): without a trial the list and the two buttons show together.
async function dockWithoutTrial(browser){
 const f=await open(browser,{trial:false}),label='dock T7';
 await f.startSave();await f.settle();await f.publish();
 await f.until(()=>document.querySelector('#shell-action-bar .kit-actions').checkVisibility(),label+': buttons');
 const seen=await f.dock();assert.deepEqual([seen.list,seen.bar],[true,true],label+': list and buttons together');
 await f.close();
}

// dock-edit-again-after-revert: "Edit again" focuses the first changed field and opens the fold around it.
async function dockEditAgain(browser){
 for(const fold of [false,true]){
  const f=await open(browser),{page,state,dict}=f,label=`dock edit again ${fold?'fallback':'primary'}`;
  if(fold){await openFallback(page);await page.locator('[name="ntrip_fallback_host"]').fill('backup.invalid');await page.locator('[name="ntrip_fallback_mount"]').fill('SYNTHB');await f.startSave(null);}
  else await f.startSave();
  await f.settle();
  state.config={...structuredClone(CONFIG),ntrip_revision:'12345678:2'};state.live.network.ntrip_config_loads=12;state.live.network.ntrip_trial={state:'reverted',remaining_sec:0,previous_label:'SYNTH',reason:'timeout'};await f.publish();
  await page.waitForFunction(()=>document.querySelector('#shell-action-bar .ntrip-progress').textContent.includes('Reverted to'));
  await f.until(()=>document.querySelector('#shell-action-bar .config-dock .inline-actions button').checkVisibility(),label+': edit shown');
  if(fold){const details=page.locator('form.configuration-layout details.kit-disclosure');await details.locator('summary').click();assert.equal(await details.evaluate(node=>node.open),false);}
  await f.ownButton(dict['ui.guided_action_edit']).click();
  assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.name),fold?'ntrip_fallback_host':'ntrip_host',label+': focus');
  if(fold)assert.equal(await page.locator('form.configuration-layout details.kit-disclosure').evaluate(node=>node.open),true,label+': the fold opens');
  assert.equal(state.writes,1);await f.close();
 }
}

// dock-close-does-not-hide-a-later-revert: a closed result comes back for a newer trial, and with its revert.
async function dockCloseThenLaterRevert(browser){
 const f=await open(browser),{state,dict}=f,label='dock later revert';
 // An observed revert without an own save: the list shows the cause and offers Close.
 state.live.network={...state.live.network,ntrip_config_loads:11,ntrip_trial:{state:'reverted',remaining_sec:0,previous_label:'SYNTH',reason:'timeout'}};await f.publish();
 await f.until(listShown,label+': observed revert');
 let seen=await f.dock();assert.deepEqual([seen.list,seen.close,seen.edit],[true,true,false],label+': close offered');
 await f.ownButton(dict['ui.guided_action_close']).click();await f.until(listHidden,label+': closed');
 await f.publish();assert.equal((await f.dock()).list,false,label+': the same packet keeps it closed');
 state.live.network={...state.live.network,ntrip_config_loads:12,ntrip_trial:{state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null}};await f.publish();
 await f.until(listShown,label+': a newer trial shows the list');
 state.live.network={...state.live.network,ntrip_config_loads:13,ntrip_trial:{state:'reverted',remaining_sec:0,previous_label:'SYNTH',reason:'timeout'}};await f.publish();
 await f.until(()=>document.querySelector('#shell-action-bar .config-dock .inline-actions button:last-child').checkVisibility(),label+': close again');
 seen=await f.dock();assert.equal(seen.list,true,label+': its revert stays');
 assert.match(await f.page.locator('#shell-action-bar .ntrip-progress').innerText(),/Reverted to/,label+': with the cause');
 assert.equal(state.writes,0);await f.close();
}

// dock-trial-refusal-ends-with-the-trial (R-177 F2): the 409 text leaves the status line once a seen running trial has ended.
async function dockTrialRefusal(browser,language){
 const f=await open(browser,{language}),{page,state,dict}=f,label=`dock refusal ${language}`,shown=REFUSAL;
 const network=trial=>{state.live.network={...state.live.network,ntrip_trial:trial};return f.publish();};
 const status=async()=>(await f.dock()).status;
 // (a) refused while no trial is seen; the text stays without a seen trial and while it runs; it leaves after the end.
 state.refuse=refusal('ntrip_trial_pending');await f.startSave();await f.settle();
 assert.equal(await status(),shown,label+': (a) the refusal is shown');
 await network(null);assert.equal(await status(),shown,label+': (a) no trial seen, the text stays');
 await network({state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null});
 const locked=await reason(page,'ntrip_host');assert(locked.disabled&&locked.note.includes(dict['ntrip.trial_busy']),label+': (a) locked by the trial');
 assert.equal(await status(),shown,label+': (a) the text stays while the trial runs');
 await network({state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null});await network(null);
 await f.until(()=>document.querySelector('form.configuration-layout p.notice[role=status]').textContent==='',label+': (a) cleared after the end');
 assert.equal((await reason(page,'ntrip_host')).disabled,false,label+': (a) the form is free');assert.equal(state.writes,1);
 // (b) the end is a revert, or the trial disappears.
 for(const end of [{state:'reverted',remaining_sec:0,previous_label:'SYNTH',reason:'timeout'},null]){
  await f.startSave();await f.settle();assert.equal(await status(),shown,label+': (b) refused again');
  await network({state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null});await network(end);
  await f.until(()=>document.querySelector('form.configuration-layout p.notice[role=status]').textContent==='',label+': (b) cleared after '+(end?end.state:'null'));
 }
 // (c) a newer message stays: a Wi-Fi save before the trial; a new caster save forgets the refusal.
 await f.startSave();await f.settle();assert.equal(await status(),shown,label+': (c) refused');
 state.refuse=null;await page.locator('[name="ntrip_host"]').fill('caster.invalid');await page.locator('[name="wifi_ssid"]').fill('Changed field');
 await page.locator('#shell-action-bar .kit-actions button').last().click();await page.waitForSelector('.config-review:not([hidden])');await page.locator('.config-review button').nth(1).click();await f.settle();
 const newer=await status();assert.notEqual(newer,shown,label+': (c) the Wi-Fi save replaced the text');
 await network({state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null});await network(null);await page.waitForTimeout(50);
 assert.equal(await status(),newer,label+': (c) the newer message stays');
 state.refuse=refusal('ntrip_trial_pending');await f.startSave();await f.settle();assert.equal(await status(),shown);
 state.refuse=null;state.trial=false;await f.startSave('third.invalid');await f.settle();const own=await status();
 await network({state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null});await network(null);await page.waitForTimeout(50);
 assert.equal(await status(),own,label+': (c) a new caster save forgot the refusal');
 // (d) a locked trial journal: the firmware text stays after a trial.
 state.refuse=refusal('ntrip_trial_storage');await f.startSave('fourth.invalid');await f.settle();assert.equal(await status(),shown,label+': (d) storage refusal');
 await network({state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null});await network({state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null});await network(null);await page.waitForTimeout(50);
 assert.equal(await status(),shown,label+': (d) the storage text stays');
 assert.equal(state.writes,8,label+': one PUT per save');await f.close();
}

// Layout with the list in the bar: audits over the matrix, the last field reachable, the bar in the flow on a low screen.
async function dockLayout(browser){
 const f=await open(browser,{viewport:{width:390,height:844}}),{page,state}=f,label='dock layout';
 await f.startSave();await f.settle();state.live.network.ntrip_trial={state:'running',remaining_sec:42,previous_label:'SYNTH',reason:null};await f.publish();await f.until(listShown,label);
 for(const {width,theme,language} of visual.matrix()){
  await page.setViewportSize({width,height:844});await page.evaluate(([theme,language])=>{RtkI18n.setTheme(theme);RtkI18n.setLanguage(language);},[theme,language]);await f.publish();
  const where=`${label} ${width}/${theme}/${language}`;audits.assertLayout(await audits.layoutAudit(page),where);assert.deepEqual(await audits.auditTargets(page),[],where);assert.deepEqual(await audits.auditContrast(page,'#shell-bottom *'),[],where);
 }
 await page.setViewportSize({width:390,height:844});await page.evaluate(()=>RtkI18n.setLanguage('en'));await f.publish();
 await openFallback(page);
 const last=await page.evaluate(()=>{scrollTo(0,document.documentElement.scrollHeight);const field=[...document.querySelectorAll('form.configuration-layout .kit-input')].filter(node=>node.checkVisibility()).pop();return{bottom:field.getBoundingClientRect().bottom,bar:document.querySelector('#shell-bottom').getBoundingClientRect().top};});
 assert(last.bottom<=last.bar,label+': the last field is reachable above the bar');
 await page.setViewportSize({width:844,height:390});await f.publish();
 assert.equal(await page.evaluate(()=>getComputedStyle(document.querySelector('#shell-bottom')).position),'static',label+': the bar is in the flow');
 await page.locator('[name="ntrip_mount"]').scrollIntoViewIfNeeded();assert(await page.locator('[name="ntrip_mount"]').isVisible(),label+': the form stays visible');
 await f.close();
}

// ---- Task 2.3: both event orders on today's automaton with the steps in the action bar (writes = PUT, applies = POST apply).
const statusIs=text=>document.querySelector('form.configuration-layout p.notice[role=status]').textContent===text;
const panelHas=text=>document.querySelector('#shell-action-bar .ntrip-progress').textContent.includes(text);
const hide=page=>page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});Object.defineProperty(document,'visibilityState',{configurable:true,get:()=>'hidden'});document.dispatchEvent(new Event('visibilitychange'));});
const show=page=>page.evaluate(()=>{delete document.hidden;delete document.visibilityState;document.dispatchEvent(new Event('visibilitychange'));});
const back=async f=>{await f.page.evaluate(()=>{location.hash='device/connections/edit/ntrip';});await f.mounted();await f.publish();};
const running=(seconds=30)=>({state:'running',remaining_sec:seconds,previous_label:'SYNTH',reason:null});
const ended=end=>({state:end,remaining_sec:0,previous_label:'SYNTH',reason:end==='reverted'?'timeout':null});
// The device returns to the previous source: its configuration and load counter go back.
// P3-2 (R-215): every Task 2.3 case ends with the PUT and the POST count it expects.
const counts=(f,puts,posts,label)=>assert.deepEqual([f.state.writes,f.state.applies],[puts,posts],label+': PUT and POST count');
const revert=state=>{state.config={...structuredClone(CONFIG),ntrip_revision:'12345678:9'};state.live.network={...state.live.network,ntrip_config_loads:12,ntrip_trial:ended('reverted'),msm_age_sec:0};};

// dock-answer-before-timeout, dock-timeout-then-trial: 14 s keeps the trial; after 15 s the page knows nothing and stays honest.
async function dockAnswerAndTimeout(browser){
 for(const late of [false,true]){
  const f=await open(browser,{clock:true}),{page,state,dict}=f,label=late?'dock-timeout-then-trial':'dock-answer-before-timeout',release=f.hold();
  await f.startSave();await page.clock.fastForward(late?15001:14000);
  if(!late){
   release();await f.settle();await f.publish();await f.until(()=>document.querySelector('#shell-action-bar .config-dock-note').checkVisibility(),label+': the trial runs (T3)');
   assert.notEqual((await f.dock()).status,dict['ui.guided_uncertain'],label+': no "no answer" text');counts(f,1,0,label);await f.close();continue;
  }
  await page.waitForFunction(statusIs,dict['ui.guided_uncertain']);
  let seen=await f.dock();assert(!seen.rows.includes('done'),label+': no step done');
  assert(await page.evaluate(()=>document.querySelector('#shell-action-bar .ntrip-progress>button').checkVisibility()),label+': the check is offered');
  state.live.network={...state.live.network,ntrip_config_loads:11,msm_age_sec:null,ntrip_trial:running(60)};await f.publish();
  const locked=await reason(page,'ntrip_host');assert(locked.disabled&&locked.note.includes(dict['ntrip.trial_busy']),label+': locked by the trial');
  seen=await f.dock();assert(!seen.bar||await page.locator('#shell-action-bar .kit-actions button').last().isDisabled(),label+': save hidden or locked');
  await page.evaluate(()=>{document.querySelector('#shell-action-bar .kit-actions button:last-child').click();document.querySelector('form.configuration-layout').requestSubmit();});
  await page.waitForTimeout(50);assert.equal(await page.locator('.config-review:not([hidden])').count(),0,label+': no review');
  release();await page.waitForTimeout(80);assert.equal((await f.dock()).status,dict['ui.guided_uncertain'],label+': the late answer changes nothing');
  state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};await f.publish();
  await page.waitForFunction(()=>!document.querySelector('[name="ntrip_host"]').disabled);
  assert(!await page.evaluate(panelHas,dict['ntrip.confirmed']),label+': no acceptance by itself');
  await page.locator('#shell-action-bar .ntrip-progress>button').click();await page.waitForFunction(()=>!document.querySelector('#shell-action-bar .ntrip-progress>button').disabled);
  // Today the uncertain transaction stays unknown: the accepted keys (tx.applied) never arrived.
  assert(!await page.evaluate(panelHas,dict['ntrip.confirmed']),label+': still no acceptance after the check');assert(await page.evaluate(panelHas,dict['ntrip.unknown']));
  counts(f,1,0,label);await f.close();
 }
}

// dock-link-lost-during-trial: (a) proof, then the link drops; (b) the link drops, the trial ends at the device, the link returns.
async function dockLinkLost(browser){
 {
  const f=await open(browser),{page,state,dict}=f,label='dock-link-lost-during-trial (a)';
  await f.startSave();await f.settle();state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};await f.publish();
  await page.waitForFunction(panelHas,dict['ntrip.confirmed']);state.liveDown=true;await page.evaluate(()=>dockTest.stale());await page.waitForTimeout(50);
  const seen=await f.dock();assert(seen.list&&seen.rows[3]==='done',label+': the result stays '+JSON.stringify(seen.rows));assert(await page.evaluate(panelHas,dict['ntrip.confirmed']));
  counts(f,1,0,label);await f.close();
 }
 for(const end of ['confirmed','reverted']){
  const f=await open(browser,{clock:true}),{page,state,dict}=f,label='dock-link-lost-during-trial (b) '+end;
  await f.startSave();await f.settle();await f.publish();state.liveDown=true;await page.evaluate(()=>dockTest.stale());
  const marks=()=>page.evaluate(()=>[...document.querySelectorAll('#shell-action-bar .ntrip-progress .kit-steps li')].slice(2).map(li=>li.querySelector('.kit-mark').dataset.state));
  await page.waitForFunction(()=>[...document.querySelectorAll('#shell-action-bar .ntrip-progress .kit-steps li')].slice(2).every(li=>li.querySelector('.kit-mark').dataset.state==='stale'));
  if(end==='confirmed')state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};else revert(state);
  await page.clock.fastForward(2500);await page.waitForTimeout(100);
  assert.deepEqual(await marks(),['stale','stale'],label+': rows 3 and 4 stay stale');assert((await reason(page,'ntrip_host')).disabled,label+': the lock stays');
  assert(!await page.evaluate(panelHas,dict['ntrip.confirmed']),label+': no success while stale');
  const reads=state.reads;state.liveDown=false;await f.publish();
  await page.waitForFunction(text=>document.querySelector('#shell-action-bar .ntrip-progress').textContent.includes(text),end==='confirmed'?dict['ntrip.confirmed']:'Reverted to');
  await page.waitForTimeout(100);assert.equal(state.reads,reads+1,label+': exactly one read-back');counts(f,1,0,label);await f.close();
 }
}

// dock-leave-and-return: the page left while its PUT was held; back during the trial it shows the observed trial (G4 on a revert).
async function dockLeaveAndReturn(browser){
 for(const end of ['confirmed','reverted']){
  const f=await open(browser),{page,state,dict}=f,label='dock-leave-and-return '+end,release=f.hold();
  await f.startSave();await leaveForm(page);release();await page.waitForTimeout(80);
  assert.equal(await page.locator('#shell-action-bar .config-dock').count(),0,label+': no dock on the target page');assert.equal(state.applies,0);
  state.live.network={...state.live.network,ntrip_trial:running(30)};await back(f);await f.until(listShown,label+': observed trial');
  assert(await page.evaluate(panelHas,dict['ntrip.observed'].split('{state}')[0]),label+': observed text');
  assert.equal((await f.dock()).note,fill(dict['ntrip.dock_fallback'],{endpoint:'SYNTH'}),label+': fall-back target');
  assert((await reason(page,'ntrip_host')).disabled,label+': locked');assert.equal(state.writes,1);
  if(end==='confirmed'){
   state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};await f.publish();await f.until(listHidden,label+': the list goes');
   await page.waitForFunction(()=>!document.querySelector('[name="ntrip_host"]').disabled);
   assert.deepEqual(await page.evaluate(()=>{const form=document.querySelector('form.configuration-layout');return[form.elements.ntrip_host.value,form.dataset.dirty];}),[state.config.ntrip_host,'false'],label+': the device state');
  }else{
   revert(state);await f.publish();
   await page.waitForFunction(()=>document.querySelector('form.configuration-layout').configBaseline.ntrip_host==='caster.invalid');
   await f.until(()=>document.querySelector('#shell-action-bar .config-dock .inline-actions button:last-child').checkVisibility(),label+': close offered');
   // G4: the base follows the device, the fields keep the reverted trial's values as unsaved changes.
   assert.deepEqual(await page.evaluate(()=>{const form=document.querySelector('form.configuration-layout');return[form.elements.ntrip_host.value,form.dataset.dirty];}),['candidate.invalid','true'],label+': G4');
   await f.ownButton(dict['ui.guided_action_close']).click();await f.until(listHidden,label+': closed');
   await page.locator('#shell-action-bar .kit-actions button').first().click();await page.getByRole('dialog').getByRole('button',{name:dict['ntrip.discard'],exact:true}).click();
   await page.waitForFunction(()=>document.querySelector('form.configuration-layout').dataset.dirty==='false');assert.equal(await page.locator('[name="ntrip_host"]').inputValue(),'caster.invalid',label+': discard restores the device state');
  }
  counts(f,1,0,label);await f.close();
 }
}

// dock-hide-and-show: a hidden tab ends the form; shown again, the new page shows the trial as observed (or its end).
async function dockHideAndShow(browser){
 for(const end of [null,'confirmed','reverted']){
  const f=await open(browser),{page,state,dict}=f,label='dock-hide-and-show '+(end||'running');
  await page.locator('[name="ntrip_pass"]').fill('synthetic-new');await f.startSave();await f.settle();await f.publish();await f.until(listShown,label+': own trial');
  await page.evaluate(()=>{globalThis.oldDockForm=document.querySelector('form.configuration-layout');});await hide(page);
  assert.deepEqual(await page.evaluate(()=>[oldDockForm.uiSignal.aborted,oldDockForm.elements.ntrip_pass.value]),[true,''],label+': the old form ended');
  if(end==='confirmed')state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};else if(end)revert(state);
  await show(page);await page.waitForFunction(()=>{const form=document.querySelector('main form.configuration-layout');return form&&form!==oldDockForm&&document.querySelector('#app-main[aria-busy="false"]');});await f.publish();
  if(!end){await f.until(listShown,label+': observed');assert(await page.evaluate(panelHas,dict['ntrip.observed'].split('{state}')[0]));assert((await reason(page,'ntrip_host')).disabled,label+': locked');}
  else if(end==='confirmed'){await page.waitForTimeout(100);assert.equal((await f.dock()).list,false,label+': no list');}
  else{await f.until(listShown,label+': the revert');await f.until(()=>document.querySelector('#shell-action-bar .config-dock .inline-actions button:last-child').checkVisibility(),label+': close');assert(await page.evaluate(panelHas,'Reverted to'));}
  counts(f,1,0,label);await f.close();
 }
}

// wifi-only-save-shows-no-caster-list: a Wi-Fi change is led by the restart panel; saved without restart it waits in memory.
async function wifiOnlySave(browser){
 for(const restart of [true,false]){
  const f=await open(browser),{page,state}=f,label='wifi-only-save-shows-no-caster-list '+(restart?'restart':'later');
  await page.locator('[name="wifi_ssid"]').fill('Changed field');await page.locator('#shell-action-bar .kit-actions button').last().click();
  await page.waitForSelector('.config-review[data-restart="true"]:not([hidden])');await page.locator('.config-review button').nth(restart?0:1).click();
  if(restart){await page.waitForSelector('.restart-watch');assert.equal(state.applies,1,label+': one apply');}
  else{await f.settle();await page.waitForSelector('.config-staged');assert.equal(state.applies,0);}
  // During the restart hold the shell empties the bar; the restart panel leads with its own steps.
  if(restart)assert.deepEqual(await page.evaluate(()=>[[...document.querySelectorAll('.ntrip-progress')].some(node=>node.checkVisibility()),document.querySelectorAll('.restart-watch li').length>0]),[false,true],label+': no caster list, the panel steps');
  else assert.deepEqual(await page.evaluate(()=>[document.querySelector('#shell-action-bar .ntrip-progress').checkVisibility(),document.querySelector('#shell-action-bar .kit-actions').hidden]),[false,false],label+': no list, buttons not covered');
  counts(f,1,restart?1:0,label);await f.close();
 }
}

// dock-second-tap: a double tap, a submit during the held PUT and a tap during the trial send one PUT.
async function dockSecondTap(browser){
 const f=await open(browser),{page,state}=f,label='dock-second-tap';
 await page.locator('[name="ntrip_host"]').fill('candidate.invalid');await page.locator('#shell-action-bar .kit-actions button').last().click();await page.waitForSelector('.config-review:not([hidden])');
 const release=f.hold();await page.locator('.config-review button').first().dblclick();
 for(let i=0;i<200&&state.writes===0;i++)await page.waitForTimeout(10);
 await page.evaluate(()=>document.querySelector('form.configuration-layout').requestSubmit());release();await f.settle();await f.publish();
 await page.evaluate(()=>{document.querySelector('#shell-action-bar .kit-actions button:last-child').click();document.querySelector('form.configuration-layout').requestSubmit();});
 await page.waitForTimeout(80);counts(f,1,0,label);await f.close();
}

// dock-mixed-save: Wi-Fi + caster with a restart; the list stays in the bar through the hold and says "unknown" after the new boot (T10).
// Session assumption: the mock keeps the session across the restart (/api/session stays authenticated), so the watch sees the new boot
// and the result without a sign-in and the page reattaches the list in place. The firmware drops every session with a restart; on the
// device this path ends with "Sign in" and a reload instead. P3-1 (R-215): the first reattached frame, recorded by an observer before
// another packet is published, already claims no acceptance across the boot.
async function dockMixedSave(browser){
 const f=await open(browser,{clock:true}),{page,state,dict}=f,label='dock-mixed-save';
 await page.locator('[name="wifi_ssid"]').fill('Changed field');await page.locator('[name="ntrip_host"]').fill('candidate.invalid');
 await page.locator('#shell-action-bar .kit-actions button').last().click();await page.waitForSelector('.config-review[data-restart="true"]:not([hidden])');await page.locator('.config-review button').first().click();
 await page.waitForSelector('.restart-watch');assert.equal(state.applies,1,label+': one apply');
 assert.deepEqual(await page.evaluate(()=>[document.querySelector('#shell-bottom').hidden,document.querySelectorAll('#shell-action-bar .config-dock').length]),[true,0],label+': the bar is hidden during the hold');
 await page.evaluate(()=>{const record=()=>{const list=document.querySelector('#shell-action-bar .config-dock .ntrip-progress');if(globalThis.firstReattach||document.querySelector('#shell-bottom').hidden||!list||!list.checkVisibility())return;
  globalThis.firstReattach={rows:[...list.querySelectorAll('.kit-steps li')].map(li=>li.dataset.state),text:list.textContent};observer.disconnect();},observer=new MutationObserver(record);
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});});
 state.connected=true;state.live.system.boot_id='87654321';state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};
 await page.clock.fastForward(3000);await page.waitForTimeout(100);
 const first=await page.evaluate(()=>globalThis.firstReattach||null);
 assert(first,label+': the list is reattached before another packet is published');
 assert(!first.text.includes(dict['ntrip.confirmed'])&&!first.rows.every(row=>row==='done'),label+': the first reattached frame claims no acceptance '+JSON.stringify(first.rows));
 await page.clock.fastForward(3000);await f.publish();
 await page.waitForSelector('.restart-watch[data-outcome="connected"]');await f.until(()=>!document.querySelector('#shell-bottom').hidden&&document.querySelector('#shell-action-bar .config-dock .ntrip-progress').checkVisibility(),label+': the list is back in the bar after the hold');
 await page.waitForFunction(panelHas,dict['ntrip.unknown']);assert(!await page.evaluate(panelHas,dict['ntrip.confirmed']),label+': no acceptance across the boot (T10)');
 counts(f,1,1,label);await f.close();
}

// caster-only-save (no POST, no panel) with proof before and after the read-back; a reload during the own trial observes it.
async function casterOnlySave(browser){
 for(const proofFirst of [true,false]){
  const f=await open(browser,{trial:false}),{page,state,dict}=f,label='caster-only-save '+(proofFirst?'proof before read-back':'read-back before proof');
  state.proof=proofFirst;await f.startSave();await f.settle();
  if(!proofFirst){const reads=state.reads;assert(!await page.evaluate(panelHas,dict['ntrip.confirmed']),label+': waits for proof');state.live.network.msm_age_sec=0;await f.publish();await page.waitForFunction(panelHas,dict['ntrip.confirmed']);assert.equal(state.reads,reads+1,label+': one more read-back');}
  else{await f.publish();await page.waitForFunction(panelHas,dict['ntrip.confirmed']);}
  assert.deepEqual([state.writes,state.applies,await page.locator('.restart-watch').count()],[1,0,0],label);await f.close();
 }
 const f=await open(browser),{page,state}=f,label='caster-only-save reload during the trial';
 await f.startSave();await f.settle();await page.reload();await f.mounted();await f.publish();await f.until(listShown,label+': observed');
 state.live.network={...state.live.network,ntrip_trial:ended('confirmed'),msm_age_sec:0};await f.publish();await f.until(listHidden,label+': ended');
 await page.waitForFunction(host=>{const form=document.querySelector('form.configuration-layout');return form.configBaseline.ntrip_host===host&&form.dataset.dirty==='false';},state.config.ntrip_host);
 counts(f,1,0,label);await f.close();
}

// wrong-wifi-recovery (R3): the panel names the cause; Edit again focuses the field; the name comes from the marker, never a password.
async function wrongWifiRecovery(browser){
 for(const code of ['authentication_failed','access_point_not_found']){
  const marker={v:1,kind:'apply',route:'device/connections/edit',phase:'final',apply_id:'0123456789abcdef',boot_id:'12345678',uncertain:false,host:null,target_ssid:'Changed field',
   attempt:{keys:['wifi_pass','wifi_ssid'],wifi_ssid:'Changed field'},outcome:{state:'failed',code,restored:['wifi_ssid']}};
  const f=await open(browser,{marker}),{page,dict}=f,label='wrong-wifi-recovery '+code;
  await page.waitForSelector('section.restart-watch');assert((await page.locator('section.restart-watch').innerText()).includes(dict['ui.guided_cause_'+code]),label+': cause');
  await page.locator('section.restart-watch').getByRole('button',{name:dict['ui.guided_action_edit'],exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('[name="wifi_ssid"]')?.value==='Changed field');
  assert.deepEqual(await page.evaluate(()=>[document.activeElement&&document.activeElement.name,document.querySelector('[name="wifi_pass"]').value]),[code==='authentication_failed'?'wifi_pass':'wifi_ssid',''],label+': focus, no password');
  counts(f,0,0,label);await f.close();
 }
}

// page-load-fails-then-retries (F1a/F1b): two failures then the form; three failures a notice with "Try again"; leaving in the pause ends it.
async function pageLoadRetries(browser){
 const reached=async(state,count)=>{for(let i=0;i<300&&state.reads<count;i++)await new Promise(resolve=>setTimeout(resolve,10));assert(state.reads>=count,'read '+count+' reached');};
 // The pauses (750 ms, then 1500 ms) run on the page clock.
 for(const failures of [2,3]){
  const f=await open(browser,{failures,form:false,clock:true}),{page,state}=f,label='page-load-fails-then-retries '+failures;
  await reached(state,1);await page.clock.fastForward(800);await reached(state,2);await page.clock.fastForward(1600);await reached(state,3);
  if(failures===2){await f.mounted();assert.equal(state.reads,3,label+': the third read mounts');}
  else{
   await page.waitForFunction(()=>document.querySelector('main .notice.critical'));assert.equal(await page.locator('main form.configuration-layout').count(),0,label+': no form');
   await page.locator('main').getByRole('button',{name:'Try again',exact:true}).click();await f.mounted();assert.equal(state.reads,4,label+': the retry reads once');
  }
  counts(f,0,0,label);await f.close();
 }
 const f=await open(browser,{failures:1,form:false,clock:true}),{page,state}=f,label='page-load-fails-then-retries leave';
 await reached(state,1);await page.evaluate(()=>{location.hash='device';});await page.clock.fastForward(3000);await page.waitForTimeout(100);
 assert.equal(await page.locator('main form.configuration-layout').count(),0,label+': no late form');counts(f,0,0,label);await f.close();
}

// scan-owner-ends (wait point 2): the owner ends during the scan; no sheet, no lock in the new form.
async function scanOwnerEnds(browser){
 const f=await open(browser),{page,state}=f,label='scan-owner-ends';let release;state.scanHold=new Promise(resolve=>release=resolve);
 await page.locator('form.configuration-layout').getByRole('button',{name:'Scan networks',exact:true}).click();for(let i=0;i<200&&state.scans===0;i++)await page.waitForTimeout(10);
 await leaveForm(page);await back(f);release();state.scanHold=null;await page.waitForTimeout(100);
 assert.equal(await page.locator('dialog[open]').count(),0,label+': no sheet');
 assert.deepEqual(await page.evaluate(()=>[...document.querySelectorAll('form.configuration-layout input,form.configuration-layout select,form.configuration-layout textarea')].some(node=>node.disabled)),false,label+': nothing locked');
 counts(f,0,0,label);await f.close();
}

// leave-dirty-asks-once: back link, navigation and sign-out each ask once; Cancel keeps the value; the fold and "?" never ask.
async function leaveDirtyAsksOnce(browser){
 for(const trial of [false,true]){
  const f=await open(browser,{viewport:{width:1280,height:900}}),{page,state,dict}=f,label='leave-dirty-asks-once'+(trial?' during a trial':'');
  if(trial){await f.startSave();await f.settle();await f.publish();await f.until(listShown,label+': trial');}
  else await page.locator('[name="ntrip_host"]').fill('candidate.invalid');
  if(!trial){const fold=page.locator('form.configuration-layout details.kit-disclosure summary'),help=page.locator('form.configuration-layout .config-help>.btn');
   await fold.click();await help.click();await fold.click();await help.click();assert.equal(await page.locator('dialog[open]').count(),0,label+': fold and help never ask');}
  const exits=[['back',page.locator('#view-back')],['navigation',page.getByRole('link',{name:dict['shell.nav_field'],exact:true}).filter({visible:true}).first()],['sign-out',page.locator('#sign-out')]];
  for(const [name,control] of exits){
   const hash=await page.evaluate(()=>location.hash);await control.click();await page.waitForSelector('dialog[open]');assert.equal(await page.locator('dialog[open]').count(),1,label+' '+name+': one question');
   await page.getByRole('dialog').getByRole('button',{name:dict['action.cancel'],exact:true}).click();await page.waitForFunction(()=>!document.querySelector('dialog[open]'));
   assert.deepEqual(await page.evaluate(()=>[location.hash,document.querySelector('form.configuration-layout').dataset.dirty,document.querySelector('[name="ntrip_host"]').value]),[hash,'true','candidate.invalid'],label+' '+name+': cancel keeps all');
  }
  assert(!state.signedOut,label+': no sign-out');
  await page.locator('#view-back').click();await page.getByRole('dialog').getByRole('button',{name:'Discard changes',exact:true}).click();
  await page.waitForFunction(()=>location.hash==='#device/connections');counts(f,trial?1:0,0,label);await f.close();
 }
}

async function run(browser){
 for(const language of ['en','de'])await dockFromTheSave(browser,language);
 await dockWithoutTrial(browser);
 await dockEditAgain(browser);
 await dockCloseThenLaterRevert(browser);
 for(const language of ['en','de'])await dockTrialRefusal(browser,language);
 await dockLayout(browser);
 // Task 2.3
 await dockAnswerAndTimeout(browser);
 await dockLinkLost(browser);
 await dockLeaveAndReturn(browser);
 await dockHideAndShow(browser);
 await wifiOnlySave(browser);
 await dockSecondTap(browser);
 await dockMixedSave(browser);
 await casterOnlySave(browser);
 await wrongWifiRecovery(browser);
 await pageLoadRetries(browser);
 await scanOwnerEnds(browser);
 await leaveDirtyAsksOnce(browser);
 console.log('ntrip-dock=ok');
}
module.exports={run,open};
