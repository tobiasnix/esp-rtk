// SPDX-License-Identifier: AGPL-3.0-only
// Actual bundled-app recovery/race cases. Synthetic local.test requests only.
const assert=require('assert'),fs=require('fs');
const {createMockBoard}=require('./mock-board');
const HOOK='globalThis.review70={publish:acceptLive,logout,store};';
const original={wifi_ssid:'SyntheticField',wifi_pass_set:true,wifi_networks:[],ntrip_revision:'12345678:0',ntrip_enabled:true,ntrip_host:'old.synthetic.invalid',ntrip_port:2101,ntrip_mount:'SYNTH',ntrip_user:'synthetic',ntrip_pass_set:true,ntrip_fallback_host:'',ntrip_fallback_port:2101,ntrip_fallback_mount:'',ntrip_fallback_user:'',ntrip_fallback_pass_set:false,staging:{keys:[],revision:'12345678-1',restart_required:false}};

// Leave the connections form for the device page (navigate=false: the hash was already set); no wait on a page of #118.
async function leaveForm(page,navigate=true){if(navigate)await page.evaluate(()=>{location.hash='device';});await page.waitForFunction(()=>!document.querySelector('main form.configuration-layout')&&document.querySelector('#app-main[aria-busy="false"]'));}
// The fallback caster is folded (#119): open it before a case fills or scrolls to one of its fields.
async function openFallback(page){const fold=page.locator('form.configuration-layout details.kit-disclosure');if(!(await fold.evaluate(node=>node.open)))await fold.locator('summary').click();}
async function fixture(browser,options={}){
 const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),errors=[];
 const secretField=options.secretField||'ntrip_pass';
 const state={revisionSerial:0,liveAfterWrite:0,config:structuredClone(original),live:structuredClone(mock.live),writes:[],reads:0,liveReads:0,readFailure:false,holdRead:null,rawSecret:options.noop?'synthetic-transient':options.firstSetup?'':'synthetic-old'};
 state.live.system.boot_id='12345678';state.live.network={access_state:'ONLINE',ntrip_state:'streaming',ntrip_config_loads:10,ntrip_trial:null,msm_age_sec:0};state.live.tracking_startup={state:'ready'};
 const bump=()=>state.config.ntrip_revision='12345678:'+(++state.revisionSerial);
 const wait=async part=>{if(state.holdAt===part){state.held=part;await state.hold;}};
 if(secretField==='ntrip_fallback_pass')state.config.ntrip_fallback_pass_set=true;
 if(options.saturated)state.live.network.ntrip_config_loads=536870911;
 if(options.older)delete state.live.network.ntrip_config_loads;
 if(options.noop)state.config.ntrip_host='candidate.synthetic.invalid';
 if(options.firstSetup){state.config.ntrip_host='';state.config.ntrip_mount='';state.config.ntrip_user='';state.config.ntrip_pass_set=false;}
 page.on('pageerror',e=>errors.push(e.message));await context.addInitScript(()=>localStorage.setItem('rtk-language','en'));await page.clock.install();
 await page.route('**/*',async route=>{
   const url=new URL(route.request().url());assert.equal(url.origin,'http://local.test','external network refused');
   if(url.pathname==='/app.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')});
   if(url.pathname==='/'&&state.loggedOut)return route.fulfill({contentType:'text/html',body:'<!doctype html><p>Synthetic signed-out destination</p>'});
   if(url.pathname==='/api/session'){if(route.request().method()==='DELETE')state.loggedOut=true;return route.fulfill({contentType:'application/json',body:'{"authenticated":true,"csrf_token":"synthetic"}'});}
   if(url.pathname==='/api/config'){
     if(route.request().method()==='PUT'){
       const changes=route.request().postDataJSON(),fence=state.live.network.ntrip_config_loads;state.writes.push(changes);if(changes[secretField]!==undefined)state.rawSecret=changes[secretField];if(!options.noop)bump();
       for(const[key,value]of Object.entries(changes))if(key.endsWith('_pass'))state.config[key+'_set']=true;else state.config[key]=value;
       state.config.staging={keys:[],revision:'12345678-2',restart_required:false};
       state.live.network={...state.live.network,ntrip_config_loads:options.older?undefined:options.coalesced?fence:Math.min(fence+(options.noop?0:1)+(options.reloads||0),536870911),msm_age_sec:options.immediate||options.noop?0:null,ntrip_trial:options.trial?{state:'running',remaining_sec:60,previous_label:'SYNTH',reason:null}:null};
       return route.fulfill({contentType:'application/json',body:JSON.stringify({restart_required:false,staging_revision:'12345678-2',staged:[],applied:options.noop?[]:Object.keys(changes),trial:{applies:Boolean(options.trial),window_sec:options.trial?60:0,load_before:options.missingFence?null:fence,revision:Object.hasOwn(options,'acceptedRevision')?options.acceptedRevision:state.config.ntrip_revision}})});
     }
     state.reads++;if(state.writes.length)await wait('config');if(state.holdRead)await state.holdRead;
     const actual={...state.config};if(Object.hasOwn(options,'readbackRevision')&&state.writes.length)actual.ntrip_revision=options.readbackRevision;const readback=JSON.stringify(state.readFailure?{error:'busy'}:actual);
     if(options.onConfig&&state.writes.length)await options.onConfig({state,page,readback});
     if(options.race&&state.writes.length&&!state.raced){state.raced=true;if(options.race!=='secret')state.config.ntrip_host='other.synthetic.invalid';else state.rawSecret='synthetic-other';bump();state.config.staging.revision='12345678-3';state.live.network.ntrip_config_loads=12;state.live.network.msm_age_sec=0;}
     return route.fulfill({status:state.readFailure?503:200,contentType:'application/json',body:readback});
   }
   if(url.pathname==='/api/ui/live'){state.liveReads++;if(state.writes.length){state.liveAfterWrite++;await wait(state.liveAfterWrite===1?'before':'after');if(options.coalesced&&!state.coalesced){state.coalesced=true;state.rawSecret='synthetic-other';bump();if(options.coalesced==='aba'){state.rawSecret=state.writes[0][secretField];bump();}state.live.network.ntrip_config_loads=11;state.live.network.msm_age_sec=0;}}const body=JSON.stringify(state.live);if(options.onLive&&state.writes.length)await options.onLive({state,page,body});return route.fulfill({contentType:'application/json',body});}
   return mock.fixture(route);
 });
 await page.goto('http://local.test/#device/connections/edit/ntrip');await page.waitForSelector('.ntrip-progress',{state:'attached'});
 const publish=()=>page.evaluate(live=>review70.publish(live),state.live);
 await publish();
 const save=async(wait=true)=>{
   await page.locator('[name=ntrip_host]').fill('candidate.synthetic.invalid');
   if(options.firstSetup)await page.locator('[name=ntrip_mount]').fill('SYNTH');
   if(!options.noSecret){if(secretField==='ntrip_fallback_pass')await openFallback(page);await page.locator('[name='+secretField+']').fill('synthetic-transient');}
   await page.locator('#shell-action-bar button').last().click();await page.waitForSelector('.config-review:not([hidden])');await page.locator('.config-review button').first().click();
   if(wait){await page.waitForFunction(()=>!document.querySelector('.configuration-layout').configBusy);await publish();}
 };
 const snap=()=>page.evaluate(secretField=>{const f=document.querySelector('.configuration-layout');return{baseline:f.configBaseline.ntrip_host,input:f.elements.ntrip_host.value,secret:f.elements[secretField].value,dirty:f.dataset.dirty,disabled:f.elements.ntrip_host.disabled,bar:[...document.querySelectorAll('#shell-action-bar .kit-actions button')].map(x=>x.disabled),progress:document.querySelector('.ntrip-progress').innerText};},secretField);
 return{context,page,state,publish,save,snap,finish:async()=>{assert.deepEqual(errors,[]);await context.close();}};
}

async function run(browser){
 for(const race of ['host','secret']){
  const f=await fixture(browser,{race});try{
   await f.save();await f.page.waitForTimeout(50);let seen=await f.snap();assert(f.state.raced);if(race==='secret'){assert.equal(f.state.config.ntrip_host,'candidate.synthetic.invalid');assert.notEqual(f.state.rawSecret,f.state.writes[0].ntrip_pass);}assert.equal(seen.dirty,'true');assert.equal(seen.secret,'synthetic-transient');assert(!/Accepted:/.test(seen.progress));
   // A later stable retry cannot retroactively attribute a different source/secret to this write.
   await f.page.locator('.ntrip-progress>button').click();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);seen=await f.snap();assert.equal(seen.dirty,'true');assert.equal(seen.secret,'synthetic-transient');assert(!/Accepted:/.test(seen.progress));assert.equal(f.state.writes.length,1);
  }finally{await f.finish();}
 }
 for(const secretField of ['ntrip_pass','ntrip_fallback_pass'])for(const coalesced of ['ab','aba']){
  const f=await fixture(browser,{coalesced,secretField});try{
   await f.save();await f.page.waitForFunction(()=>document.querySelector('.ntrip-progress').textContent.includes('not confirmed'));
   await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);
   assert(f.state.coalesced);assert.equal(f.state.live.network.ntrip_config_loads,11,'one completed load for multiple accepted tuples');
   assert.equal(f.state.revisionSerial,coalesced==='aba'?3:2);
   if(coalesced==='ab')assert.notEqual(f.state.rawSecret,f.state.writes[0][secretField]);else assert.equal(f.state.rawSecret,f.state.writes[0][secretField]);
   for(let check=0;check<2;check++){
    const seen=await f.snap();assert.equal(seen.secret,'synthetic-transient');assert.equal(seen.dirty,'true');assert(!/Accepted:/.test(seen.progress));assert(!seen.disabled,'unknown terminal result permits explicit correction');
    await f.page.locator('.ntrip-progress>button').click();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);
   }
   assert.equal(f.state.writes.length,1,'readback never replays a write');assert(!Object.hasOwn(f.state.writes[0],'ntrip_revision'),'readonly authority is not echoed as input');
  }finally{await f.finish();}
 }
 for(const field of ['acceptedRevision','readbackRevision'])for(const value of [undefined,null,'12345678:536870911','87654321:1','12345678:01']){
  const f=await fixture(browser,{immediate:true,[field]:value});try{
   await f.save();await f.page.waitForFunction(()=>document.querySelector('.ntrip-progress').textContent.includes('not confirmed'));
   const seen=await f.snap();assert.equal(seen.secret,'synthetic-transient');assert.equal(seen.dirty,'true');assert(!/Accepted:/.test(seen.progress));assert.equal(f.state.writes.length,1);
  }finally{await f.finish();}
 }
 for(const options of [{immediate:true},{noop:true},{immediate:true,reloads:3},{noop:true,reloads:3}]){
  const f=await fixture(browser,options);try{await f.save();const seen=await f.snap();assert.match(seen.progress,/Accepted:/);assert.equal(seen.dirty,'false');assert.equal(seen.secret,'');assert.equal(f.state.writes.length,1);}finally{await f.finish();}
 }
 {
  const f=await fixture(browser,{firstSetup:true});try{
   await f.save();let seen=await f.snap();assert.equal(seen.baseline,f.state.config.ntrip_host);assert.equal(seen.secret,'synthetic-transient');assert(!/Accepted:/.test(seen.progress));
   await f.page.clock.fastForward(60001);await f.publish();seen=await f.snap();assert.match(seen.progress,/No complete correction proof during 60 seconds/);assert.equal(seen.baseline,f.state.config.ntrip_host);
   await f.page.locator('[name=ntrip_host]').fill('later.synthetic.invalid');await f.page.locator('#shell-action-bar .kit-actions button').first().click();await f.page.getByRole('dialog').getByRole('button',{name:'Discard',exact:true}).click();await f.page.waitForFunction(()=>document.querySelector('.configuration-layout').dataset.dirty==='false');seen=await f.snap();assert.equal(seen.input,f.state.config.ntrip_host);assert.equal(seen.secret,'');assert(!/Accepted:/.test(seen.progress));assert.equal(f.state.writes.length,1);
   await f.page.locator('[name=ntrip_mount]').fill('CORRECTED');await f.page.locator('#shell-action-bar button').last().click();await f.page.locator('.config-review button').first().click();await f.page.waitForFunction(()=>!document.querySelector('.configuration-layout').configBusy);assert.deepEqual(f.state.writes[1],{ntrip_mount:'CORRECTED'});
  }finally{await f.finish();}
 }
 {
  const f=await fixture(browser,{firstSetup:true,noSecret:true});try{await f.save();const seen=await f.snap();assert.equal(seen.baseline,f.state.config.ntrip_host);assert.equal(seen.dirty,'false');assert(!/Accepted:/.test(seen.progress));await f.page.locator('#shell-action-bar .kit-actions button').first().click();assert.equal(await f.page.getByRole('dialog').count(),0);assert.equal((await f.snap()).input,f.state.config.ntrip_host);assert.equal(f.state.writes.length,1);}finally{await f.finish();}
 }
 for(const mode of ['missing','saturated','older','absent'])for(const terminal of ['confirmed','reverted']){
  const f=await fixture(browser,{trial:true,missingFence:mode==='missing',saturated:mode==='saturated',older:['older','absent'].includes(mode)});try{
   await f.save();f.state.live.network.ntrip_trial={state:terminal,remaining_sec:0,previous_label:'SYNTH',reason:'timeout'};if(mode==='missing')f.state.live.network.ntrip_config_loads=12;if(terminal==='reverted'){f.state.config={...structuredClone(original),ntrip_revision:'12345678:2'};f.state.revisionSerial=2;}f.state.live.network.msm_age_sec=0;if(mode==='absent')delete f.state.live.network.ntrip_trial;await f.publish();await f.page.waitForFunction(()=>document.querySelector('.ntrip-progress').textContent.includes('not confirmed'));
   f.state.readFailure=true;await f.page.locator('.ntrip-progress>button').click();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);assert((await f.snap()).disabled,'failed readback keeps unresolved writer authority');
   f.state.readFailure=false;await f.page.locator('.ntrip-progress>button').click();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);let seen=await f.snap();assert(!seen.disabled&&seen.bar.every(value=>!value));assert.equal(seen.baseline,f.state.config.ntrip_host);assert.equal(seen.secret,'synthetic-transient');assert.equal(seen.dirty,'true');assert(!/Accepted:/.test(seen.progress));assert.equal(f.state.writes.length,1);
   // A genuinely running/reverting trial still locks every editing control.
   f.state.live.network.ntrip_trial={state:'running',remaining_sec:0,previous_label:'SYNTH',reason:null};await f.publish();assert((await f.snap()).disabled);await f.page.locator('.ntrip-progress>button').click();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);assert((await f.snap()).disabled);assert.equal(f.state.writes.length,1);
  }finally{await f.finish();}
 }
 for(const holdAt of ['before','config','after'])for(const exit of ['route','pagehide','logout']){
  const f=await fixture(browser,{immediate:true});let release;
  try{
   f.state.holdAt=holdAt;f.state.hold=new Promise(resolve=>release=resolve);
   await f.save(false);
   for(let attempts=0;!f.state.held&&attempts<100;attempts++)await f.page.waitForTimeout(10);
   assert.equal(f.state.held,holdAt,'owned request reached its held boundary');
   await f.page.evaluate(()=>{globalThis.oldNtripForm=document.querySelector('.configuration-layout');});
   if(exit==='route')await leaveForm(f.page);
   else if(exit==='pagehide')await f.page.evaluate(()=>dispatchEvent(new Event('pagehide')));
   else{await f.page.evaluate(()=>{review70.logout();});await f.page.getByRole('dialog').getByRole('button',{name:'Discard changes',exact:true}).click();await f.page.waitForURL('http://local.test/');}
   if(exit!=='logout')assert.deepEqual(await f.page.evaluate(()=>[oldNtripForm.uiSignal.aborted,oldNtripForm.elements.ntrip_pass.value]),[true,'']);
   const header=await f.page.locator('h1').allTextContents();release();f.state.holdAt=null;await f.page.waitForTimeout(50);
   assert.deepEqual(await f.page.locator('h1').allTextContents(),header,'late proof does not replace another screen');assert.equal(f.state.writes.length,1);
   if(exit==='route')assert.equal(await f.page.locator('.configuration-layout').count(),0);
   if(exit==='pagehide')assert.equal(await f.page.locator('[name=ntrip_pass]').inputValue(),'');
  }finally{if(release)release();await f.finish();}
 }
 console.log('ntrip-recovery-races=ok');
}
module.exports={run,fixture,leaveForm,openFallback};
