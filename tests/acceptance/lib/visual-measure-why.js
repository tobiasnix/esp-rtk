// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),{names,scenario,withWhyFixture}=require('./why-fixture'),common=require('./visual-measure-common');
const FIRST={float:'accuracy','network-error':'caster','auth-error':'caster','mount-error':'caster','switched-off':null,incomplete:null,'late-corrections':null,'silent-receiver':'receiver',hotspot:null,'recovery-configured':null,'recovery-rollback':null,'recovery-unavailable':null,'no-data':'app'};
// Independent named input/mark contracts. Do not derive expectations from the
// actual DOM, whyNotSteps(), correctionsCause(), or scenario() output.
const ERRORS={'network-error':{state:'backoff',code:'network_error'},'auth-error':{state:'auth_error',code:'auth_error'},'mount-error':{state:'mount_error',code:'mount_error'}};
const BASE_INPUT={'current_fix.qual':4,'current_fix.fix_status_text':'RTK_FIXED','current_fix.stale':false,'current_fix.fix_age_ms':800,'current_fix.correction_age_sec':1.2,'link.receiver':'ok','link.uart_silence_ms':80,'link.corrections':'ok','network.net_mode':'STA','network.access_state':'ONLINE','network.ntrip_state':'streaming','network.ntrip_config':'complete','network.last_ntrip_error_code':undefined,'network.last_wifi_error':undefined,'rtcm.mount':'FIELD','rtcm.epoch_age_sec':.7,'rtcm.arrival_age_sec':.2,'rtcm.stale':false,'gnss_accuracy.state':'receiving','current_quality.accepted':true,'current_quality.reasons':[]};
const INPUT={float:{'current_fix.qual':5,'current_fix.fix_status_text':'RTK_FLOAT','current_quality.accepted':false,'current_quality.reasons':['rtk_fixed_required']},'switched-off':{'network.ntrip_state':'disabled','network.ntrip_config':'switched_off','link.corrections':'off'},incomplete:{'network.ntrip_state':'disabled','network.ntrip_config':'incomplete','link.corrections':'off'},'late-corrections':{'link.corrections':'stale','rtcm.stale':true,'rtcm.epoch_age_sec':7},'silent-receiver':{'link.receiver':'silent','link.uart_silence_ms':12000},hotspot:{'network.net_mode':'AP_SETUP','network.access_state':'SETUP','network.ntrip_state':'waiting_wifi'},'recovery-configured':{'network.net_mode':'AP_RECOVERY','network.access_state':'RECOVERY','network.ntrip_state':'waiting_wifi','network.last_wifi_error':'authentication_failed'},'recovery-rollback':{'network.net_mode':'AP_RECOVERY','network.access_state':'RECOVERY','network.ntrip_state':'waiting_wifi','network.last_wifi_error':null},'recovery-unavailable':{'network.net_mode':'AP_RECOVERY','network.access_state':null,'network.ntrip_state':'waiting_wifi','network.last_wifi_error':null}};
const MARKS={float:{accuracy:'fail'},'network-error':{caster:'fail',corrections:'na'},'auth-error':{caster:'fail',corrections:'na'},'mount-error':{caster:'fail',corrections:'na'},'switched-off':{caster:'off',corrections:'off'},incomplete:{caster:'warn',corrections:'off'},'late-corrections':{corrections:'warn'},'silent-receiver':{receiver:'fail'},hotspot:{wifi:'off',caster:'warn',corrections:'na'},'recovery-configured':{wifi:'warn',caster:'warn',corrections:'na'},'recovery-rollback':{wifi:'warn',caster:'warn',corrections:'na'},'recovery-unavailable':{wifi:'na',caster:'warn',corrections:'na'},'no-data':{receiver:'na',wifi:'na',caster:'na',corrections:'na',accuracy:'na'}};
function assertInput(live,name,with57){
 const expected={...BASE_INPUT,...INPUT[name]};if(ERRORS[name])Object.assign(expected,{'network.ntrip_state':ERRORS[name].state,'network.last_ntrip_error_code':ERRORS[name].code});
 for(const [path,value] of Object.entries(expected))assert.deepStrictEqual(path.split('.').reduce((node,key)=>node?.[key],live),value,name+' input contract '+path);
 const optional=!!ERRORS[name]&&with57;for(const [key,value] of [['ntrip_attempt',3],['ntrip_error_age_sec',4]]){assert.equal(Object.hasOwn(live.network,key),optional,name+' optional field presence '+key);if(optional)assert.equal(live.network[key],value,name+' optional field value '+key);}
}
function states(){return names.flatMap(name=>[true,false].map(with57=>({
 name:'why.'+name+'.'+(with57?'57':'0'),route:'measure/why',landmarks:['dialog.why-sheet','dialog.why-sheet .kit-steps','dialog.why-sheet .sheet-actions'],
 coverage:common.coverage(62,['06'],'52-why behavior/matrix: '+name+' optional57='+with57,{equivalenceCandidate:!['network-error','auth-error','mount-error'].includes(name)?'why.'+name+'.57':null,equivalenceReview:'unapproved; preserve both input cases; compare relevant optional fields and visible state in both CI variants'}),
 fixture(mock){scenario(mock,name,with57);withWhyFixture(mock);common.expose(mock);return{mock,name,with57,statusReads:0};},
 async prepare(page){await common.stopInput(page);await page.evaluate(()=>__whyTest.freeze(true));if(name==='no-data')await page.evaluate(()=>__whyTest.ageLost());},
 async ready(page){await page.waitForSelector('dialog.why-sheet[open]');await page.waitForFunction(()=>document.querySelectorAll('dialog.why-sheet .kit-steps li').length===6);if(name!=='no-data')await page.waitForFunction(()=>document.querySelector('dialog.why-sheet')?.innerText.includes(RtkI18n.t('why.log_count',{count:3})));else await page.waitForFunction(()=>document.querySelector('dialog.why-sheet .kit-steps li')?.dataset.state==='fail');},
 async assertState(page,variant={language:'de'}){
  const proof=await page.evaluate(()=>({steps:[...document.querySelectorAll('dialog.why-sheet .kit-steps li')].map(n=>({id:n.dataset.step||n.id,state:n.dataset.state,mark:n.querySelector('.kit-mark')?.dataset.state,current:n.getAttribute('aria-current'),text:n.innerText,detail:n.querySelector('div>span')?.textContent||''})),text:document.querySelector('dialog.why-sheet').innerText,live:__visualMeasure.live(),freshness:__visualMeasure.freshness(),cause:{visible:document.querySelector('.why-cause').checkVisibility(),text:document.querySelector('.why-cause').innerText},actions:[...document.querySelectorAll('dialog.why-sheet .sheet-actions button')].filter(n=>n.checkVisibility()).map(n=>({text:n.innerText.trim(),disabled:n.disabled})),bodyActions:[...document.querySelectorAll('dialog.why-sheet .kit-sheet-content button')].filter(n=>n.checkVisibility()).map(n=>n.innerText.trim())}));
  assertInput(proof.live,name,with57);
  const ids=['app','receiver','wifi','caster','corrections','accuracy'];assert.equal(proof.steps.length,6);
  const expectedMarks={receiver:'ok',wifi:'ok',caster:'ok',corrections:'ok',accuracy:'ok',...MARKS[name]};
  for(let i=0;i<ids.length;i++){
   const label=await common.text(page,'ui.why_step_'+ids[i]),row=proof.steps[i];assert(row.text.includes(label),'visible ordered named step '+ids[i]);
   const mark=i===0?(name==='no-data'?'fail':proof.freshness.link==='live'?'ok':'warn'):expectedMarks[ids[i]];
   assert.equal(row.mark,mark,name+' rendered '+ids[i]+' SVG state');assert.equal(row.state,mark==='fail'?'fail':mark==='ok'?'done':'pending',name+' rendered '+ids[i]+' step state');
  }
  const first=proof.steps.findIndex(s=>s.state==='fail'),firstIndex=FIRST[name]===null?-1:ids.indexOf(FIRST[name]);assert.equal(first,firstIndex,'first actual red step for '+name);assert.deepEqual(proof.steps.map((s,i)=>s.current==='step'?i:null).filter(i=>i!==null),firstIndex<0?[]:[firstIndex],'native active cause step');assert.equal(proof.cause.visible,firstIndex>=0);
  const decimal=value=>Number(value).toFixed(1).replace('.',variant.language==='de'?',':'.'),translated=(key,values)=>common.text(page,key,values);
  const has=async(index,key,values)=>{const expected=await translated(key,values);assert.notEqual(expected,key);assert(proof.steps[index].detail.includes(expected),name+' rendered '+ids[index]+' diagnosis '+key);return expected;};
  const lacks=async(index,key,values)=>{const unexpected=await translated(key,values);assert(!proof.steps[index].detail.includes(unexpected),name+' excludes different diagnosis '+key);};
  let causeText=null;
  if(name==='no-data'){
   assert.equal(proof.freshness.link,'lost');assert(proof.freshness.age>=12000);causeText=await has(0,'ui.live_lost_title',{seconds:12});
   for(let i=1;i<6;i++)await has(i,'ui.why_no_data');assert(!proof.text.includes('ECONNRESET'));assert(!proof.text.includes('Field <&> Wi-Fi'));
   assert(!proof.text.includes(await translated('why.log_count',{count:3})));
  }else{
   assert.notEqual(proof.freshness.link,'lost');await has(4,'why.gga_age',{seconds:decimal(1.2)});await has(4,'why.epoch_age',{seconds:decimal(name==='late-corrections'?7:.7)});
   if(!['hotspot','recovery-configured','recovery-rollback','recovery-unavailable'].includes(name)){await has(2,'ui.why_wifi_online');assert(proof.steps[2].detail.includes('Field <&> Wi-Fi'));}
   else assert(!proof.steps[2].detail.includes('Field <&> Wi-Fi'),'hotspot/recovery does not claim active SSID');
  }
  if(name==='float')causeText=await has(5,'gate.rtk_fixed_required',{fix:'RTK FLOAT'});
  if(ERRORS[name]){
   const key={ 'network-error':'ui.cause_failed_text','auth-error':'ui.cause_auth_text','mount-error':'ui.cause_mount_text'}[name];causeText=await has(3,key,name==='network-error'?{error:await translated('ntrip_error.network_error')}:undefined);
   for(const other of Object.keys(ERRORS).filter(v=>v!==name))await lacks(3,{'network-error':'ui.cause_failed_text','auth-error':'ui.cause_auth_text','mount-error':'ui.cause_mount_text'}[other],other==='network-error'?{error:await translated('ntrip_error.network_error')}:undefined);
   await has(3,'ntrip_error.'+ERRORS[name].code);assert(proof.steps[3].detail.includes('ECONNRESET <&>'));await has(3,'why.retry',{seconds:decimal(8)});
  }
  if(name==='switched-off'){await has(3,'ui.cause_off_text');await lacks(3,'ui.cause_incomplete_text');await has(4,'ui.why_corrections_none');}
  if(name==='incomplete'){await has(3,'ui.cause_incomplete_text');await lacks(3,'ui.cause_off_text');await has(4,'ui.why_corrections_none');}
  if(name==='late-corrections')await has(4,'ui.why_corrections_late',{seconds:decimal(7)});
  if(name==='silent-receiver')causeText=await has(1,'ui.why_uart_silent',{seconds:12});
  if(name==='hotspot'){await has(2,'ui.why_wifi_setup');await lacks(2,'why.recovery');await has(3,'ui.cause_waiting_wifi_text');}
  if(name.startsWith('recovery-')){
   await lacks(2,'ui.why_wifi_setup');await has(3,'ui.cause_waiting_wifi_text');const authentication=await common.local(page,'Wi-Fi authentication failed');
   if(name==='recovery-configured'){assert(proof.steps[2].detail.includes(authentication),'rendered configured recovery authentication failure');await lacks(2,'why.recovery');}
   else{await has(2,'why.recovery');assert(!proof.steps[2].detail.includes(authentication),'generic recovery does not manufacture auth failure');}
  }
  const attempt=await translated('why.attempt',{attempt:3,seconds:3}),errorAge=await translated('why.error_age',{seconds:decimal(4),attempt:4});
  if(ERRORS[name]&&with57){assert(proof.steps[3].detail.includes(attempt));assert(proof.steps[3].detail.includes(errorAge));}
  else{assert(!proof.steps[3].detail.includes(attempt),'absent optional attempt must not render');assert(!proof.steps[3].detail.includes(errorAge),'absent optional error age must not render');}
  if(causeText)assert(proof.cause.text.includes(causeText),'cause card repeats named diagnosis');
  const actionKeys=['ui.why_close','ui.route_connections',name==='no-data'?'ui.log':'why.log_count'],expectedActions=[];
  for(const key of actionKeys)expectedActions.push({text:await translated(key,key==='why.log_count'?{count:3}:undefined),disabled:false});
  assert.deepEqual(proof.actions,expectedActions,'native close/connections/log actions and capabilities');assert.deepEqual(proof.bodyActions,[],'no fabricated diagnosis action');
  assert(await page.locator('dialog.why-sheet .kit-mark svg').count()>=6,'CSS/SVG state cues survive');return proof;
 },cleanup:common.cleanup
})));}
module.exports={states};
