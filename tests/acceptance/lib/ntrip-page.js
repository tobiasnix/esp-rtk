// SPDX-License-Identifier: AGPL-3.0-only
// #119 connections page: its own mount, title and focus, against the bundled app. Synthetic local.test requests only.
const assert=require('assert'),fs=require('fs');
const {createMockBoard}=require('./mock-board'),audits=require('./audits'),visual=require('./visual'),{openFallback,leaveForm}=require('./ntrip-recovery');
const HOOK='globalThis.ntripPage={publish(live){acceptLive(live);},store,hold(){beginRestartHold();},release(){endRestartHold();}};';
const words=language=>require(process.cwd()+'/i18n.js').dictionaries[language];
const CONFIG={wifi_ssid:'Field',wifi_pass_set:true,wifi_networks:[],ntrip_revision:'12345678:0',ntrip_enabled:true,ntrip_host:'caster.invalid',ntrip_port:2101,ntrip_mount:'SYNTH',ntrip_user:'synthetic',ntrip_pass_set:true,ntrip_fallback_host:'',ntrip_fallback_port:2101,ntrip_fallback_mount:'',ntrip_fallback_user:'',ntrip_fallback_pass_set:false,staging:{keys:[],revision:'12345678-1',restart_required:false}};

// One page on the connections form: config, live and the stored result are synthetic and may be replaced per case.
async function open(browser,{hash='#device/connections/edit',config={},live={},result=null,language='en',marker=null,clock=null}={}){
 const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),errors=[],writes=[];
 const state={config:Object.assign(structuredClone(CONFIG),config),live:structuredClone(mock.live),result};
 state.live.system={...state.live.system,boot_id:'12345678'};state.live.tracking_startup={state:'ready'};
 state.live.network={...state.live.network,access_state:'ONLINE',ntrip_state:'streaming',ntrip_config_loads:10,ntrip_trial:null,msm_age_sec:0};
 Object.assign(state.live,live,live.system?{system:{...state.live.system,...live.system}}:{});
 if(clock!==null)await page.clock.setFixedTime(clock);
 page.on('pageerror',e=>errors.push(e.message));await context.addInitScript(value=>localStorage.setItem('rtk-language',value),language);
 if(marker)await context.addInitScript(value=>{if(!sessionStorage.getItem('rtk-restart-seeded')){sessionStorage.setItem('rtk-restart-seeded','1');sessionStorage.setItem('rtk-restart-watch',JSON.stringify({...value,started_ms:Date.now()}));}},marker);
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()),method=route.request().method();assert.equal(url.origin,'http://local.test','external network refused');
  if(url.pathname==='/api/session')return route.fulfill({contentType:'application/json',body:'{"authenticated":true,"csrf_token":"synthetic"}'});
  if(url.pathname==='/app.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')});
  if(url.pathname==='/api/config'){
   if(method==='PUT'){
    // An accepted caster change without a trial: the device loads it once (fence 10 -> 11); proof follows with a live packet.
    const changes=route.request().postDataJSON();writes.push(changes);if(state.refuse)return route.fulfill(state.refuse(changes));
    for(const [key,value] of Object.entries(changes)){if(key.endsWith('_pass'))state.config[key+'_set']=true;else state.config[key]=value;}
    state.config.ntrip_revision='12345678:'+writes.length;state.live.network={...state.live.network,ntrip_config_loads:11,msm_age_sec:null};
    return route.fulfill({contentType:'application/json',body:JSON.stringify({restart_required:false,staging_revision:'12345678-2',staged:[],applied:Object.keys(changes),trial:{applies:false,window_sec:0,load_before:10,revision:state.config.ntrip_revision}})});
   }
   return route.fulfill({contentType:'application/json',body:JSON.stringify(state.config)});
  }
  if(url.pathname==='/api/config-result'){state.resultReads=(state.resultReads||0)+1;if(state.resultHold)await state.resultHold;}
  if(url.pathname==='/api/config-result')return route.fulfill({contentType:'application/json',body:JSON.stringify(state.result||{status:'none',apply_id:null,boot_id:null})});
  if(url.pathname==='/api/ui/live')return state.liveDown?route.fulfill({status:503,contentType:'application/json',body:'{"error":"busy"}'}):route.fulfill({contentType:'application/json',body:JSON.stringify(state.live)});
  return mock.fixture(route);
 });
 await page.goto('http://local.test/'+hash);
 await page.waitForFunction(form=>(!form||document.querySelector('main form.configuration-layout'))&&document.querySelector('#app-main[aria-busy="false"]'),hash!=='#device');
 const publish=async()=>page.evaluate(live=>ntripPage.publish(live),state.live);
 // Save through the review: change -> Save and connect -> confirm in the review; returns when the form is no longer busy.
 const save=async()=>{await page.locator('#shell-action-bar button').last().click();await page.waitForSelector('.config-review:not([hidden])');await page.locator('.config-review button').first().click();await page.waitForFunction(()=>!document.querySelector('form.configuration-layout').configBusy);};
 return {page,context,mock,state,writes,errors,publish,save,close:async()=>{assert.deepEqual(errors,[]);await context.close();}};
}

// page-mounts-every-focus: the four canonical and three old hashes land on one form with the route title, the canonical hash,
// the back link to the connections overview and the focus of the route.
async function pageMountsEveryFocus(browser){
 const cases=[['#device/connections/edit','#device/connections/edit',null],['#device/connections/edit/wifi','#device/connections/edit/wifi',null],
  ['#device/connections/edit/ntrip','#device/connections/edit/ntrip','ntrip_host'],['#device/connections/edit/fallback','#device/connections/edit/fallback','ntrip_fallback_host'],
  ['#device/connections/edit','#device/connections/edit',null],['#device/connections/edit','#device/connections/edit',null],['#device/connections/edit/fallback','#device/connections/edit/fallback','ntrip_fallback_host']];
 for(const language of ['en','de'])for(const [hash,canonical,focus] of cases){
  const label=`page-mounts-every-focus ${language} ${hash}`,f=await open(browser,{hash,language});
  await f.page.waitForFunction(hash=>location.hash===hash,canonical);
  assert.equal(await f.page.locator('#view-title').innerText(),words(language)['shell.connections_edit'],label+': title');
  assert.equal(await f.page.locator('main form.configuration-layout').count(),1,label+': one form');
  assert.equal(await f.page.locator('#view-back').getAttribute('href'),'/#device/connections',label+': back');
  assert.equal(await f.page.evaluate(()=>{const active=document.activeElement;return active&&active.closest('form.configuration-layout')?active.name:null;}),focus,label+': focus');
  if(focus)assert(await f.page.locator(`[name="${focus}"]`).isVisible(),label+': the focused field is visible');
  await f.close();
 }
}

// The note under an input: the text of its aria-describedby target when that is visible, otherwise null.
const noteOf=(page,name)=>page.evaluate(name=>{const input=document.querySelector(`[name="${name}"]`),id=input.getAttribute('aria-describedby'),note=id&&document.getElementById(id.split(' ')[0]);return note&&!note.hidden?note.innerText.trim():null;},name);

// stored-word-in-the-field: a saved secret shows the kit word inside its empty field, never its value and never a word below.
async function storedWordInTheField(browser){
 for(const language of ['en','de']){
  const label='stored-word-in-the-field '+language,word=words(language)['kit.stored'],f=await open(browser,{hash:'#device/connections/edit/ntrip',language,config:{wifi_pass_set:true,ntrip_pass_set:true,ntrip_fallback_pass_set:false}}),page=f.page;
  const secrets=['wifi_pass','ntrip_pass','ntrip_fallback_pass'],look=()=>page.evaluate(names=>names.map(name=>{const input=document.querySelector(`[name="${name}"]`);return [input.value,input.placeholder,input.getAttribute('value')];}),secrets);
  assert.deepEqual(await look(),[['',word,null],['',word,null],['','',null]],label+': empty fields, word inside, no value attribute');
  for(const name of ['wifi_pass','ntrip_pass'])assert.equal(await noteOf(page,name),null,label+': no line below '+name);
  await page.evaluate(()=>{const form=document.querySelector('form.configuration-layout');form.setLocked(true);});
  const locked=await noteOf(page,'wifi_pass');assert(locked&&!locked.includes(word),label+': only the lock reason below while locked: '+locked);
  await page.evaluate(()=>document.querySelector('form.configuration-layout').setLocked(false));
  await page.locator('[name="ntrip_pass"]').fill('synthetic-new');await f.save();f.state.live.network.msm_age_sec=0;await f.publish();
  await page.waitForFunction(()=>document.querySelector('form.configuration-layout').dataset.dirty==='false');
  assert.deepEqual((await look())[1],['',word,null],label+': saved secret field empty with the word');
  assert(!(await page.evaluate(()=>document.documentElement.outerHTML)).includes('synthetic-new'),label+': the value never reaches the DOM');
  f.state.config.ntrip_pass_set=false;await page.reload();await page.waitForFunction(()=>document.querySelector('main form.configuration-layout')&&document.querySelector('#app-main[aria-busy="false"]'));
  assert.equal(await page.locator('[name="ntrip_pass"]').getAttribute('placeholder')||'','',label+': no word once nothing is stored');
  await f.close();
 }
}

// networks-help-toggle: one help line under "further networks"; "?" adds the format and takes it back, without history or edits.
async function networksHelpToggle(browser){
 for(const language of ['en','de']){
  const label='networks-help-toggle '+language,dict=words(language),f=await open(browser,{language}),page=f.page;
  assert.equal(await page.locator('textarea[name="wifi_networks"]').getAttribute('placeholder'),dict['ntrip.networks_placeholder'],label+': placeholder');
  assert.equal(await noteOf(page,'wifi_networks'),dict['ntrip.networks_help'],label+': one help line');
  const more=page.getByRole('button',{name:dict['ntrip.networks_more'],exact:true});assert.equal(await more.count(),1,label+': one ? button');
  assert.equal(await more.getAttribute('aria-expanded'),'false');const box=await more.boundingBox();assert(box.width>=48&&box.height>=48,label+': target '+JSON.stringify(box));
  const entries=await page.evaluate(()=>history.length),dirty=await page.locator('form.configuration-layout').getAttribute('data-dirty');
  await more.click();assert.equal(await more.getAttribute('aria-expanded'),'true');const long=await noteOf(page,'wifi_networks');
  assert(long.startsWith(dict['ntrip.networks_help'])&&long.endsWith(dict['ui.network_format_help']),label+': format after ?: '+long);
  await more.click();assert.equal(await more.getAttribute('aria-expanded'),'false');assert.equal(await noteOf(page,'wifi_networks'),dict['ntrip.networks_help'],label+': back to one line');
  assert.equal(await page.evaluate(()=>history.length),entries,label+': no history entry');assert.equal(await page.locator('form.configuration-layout').getAttribute('data-dirty'),dirty,label+': no edit');
  // While the form is locked the "?" is disabled with it and names the visible reason (the note of the field it explains).
  await page.evaluate(()=>document.querySelector('form.configuration-layout').setLocked(true));assert(await more.isDisabled(),label+': locked with the form');
  assert.deepEqual(await audits.auditDisabledReason(page,'form.configuration-layout .config-help *'),[],label+': a visible reason while locked');
  await f.close();
 }
}

// networks-help-owner-ended: once the form's owner ended (route or pagehide) "?" changes nothing, whether it was used before or not.
async function networksHelpOwnerEnded(browser){
 for(const [end,first] of [['route',false],['route',true],['pagehide',false],['pagehide',true]]){
  const label=`networks-help-owner-ended ${end} ${first?'click-then-end':'end-then-click'}`,f=await open(browser),page=f.page;
  await page.evaluate(()=>{globalThis.helpForm=document.querySelector('form.configuration-layout');globalThis.helpButton=helpForm.querySelector('.config-help > button');});
  const look=()=>page.evaluate(()=>[helpButton.getAttribute('aria-expanded'),helpForm.querySelector('.config-help small').textContent]);
  if(first){await page.evaluate(()=>helpButton.click());assert.equal((await look())[0],'true',label+': open before the end');}
  const before=await look();
  if(end==='route')await leaveForm(page);else await page.evaluate(()=>dispatchEvent(new Event('pagehide')));
  assert(await page.evaluate(()=>helpForm.uiSignal.aborted),label+': owner ended');
  if(end==='pagehide')assert(await page.evaluate(()=>helpButton.isConnected),label+': the button is still on the page');
  await page.evaluate(()=>helpButton.click());await page.waitForTimeout(50);
  assert.deepEqual(await look(),before,label+': no change after the end');
  await f.close();
 }
}

// sections-and-footer: two labelled sections, no old headings, the plain save label and a hotspot footer that follows the live mode.
async function sectionsAndFooter(browser){
 for(const language of ['en','de']){
  const label='sections-and-footer '+language,dict=words(language),f=await open(browser,{language}),page=f.page,form=page.locator('form.configuration-layout');
  assert.deepEqual(await form.locator('.config-section .kit-section-label').allInnerTexts(),[dict['ntrip.section_wifi'],dict['ntrip.section_caster']],label+': sections');
  assert.equal(await form.locator('.config-section').count(),2);
  assert.equal(await form.locator('fieldset.config-fields h2:not(.kit-section-label), fieldset.config-fields h3').count(),0,label+': no old headings');
  assert.equal((await page.locator('#shell-action-bar button').last().innerText()).trim(),dict['ntrip.save_connect'],label+': save label without subtitle');
  const foot=form.locator('p.config-foot');assert.equal(await foot.innerText(),dict['ntrip.hotspot'],label+': footer without a live packet');
  for(const mode of ['AP_RECOVERY','AP_SETUP','STA']){f.state.live.network={...f.state.live.network,net_mode:mode};await f.publish();
   assert.equal(await foot.innerText(),dict[mode==='STA'?'ntrip.hotspot':'ntrip.hotspot_ap'],label+': footer '+mode);}
  await f.close();
 }
 // Layout, targets and contrast of the page across the visual matrix.
 const f=await open(browser),page=f.page;await f.publish();
 for(const {width,theme,language} of visual.matrix()){await page.setViewportSize({width,height:900});await page.evaluate(([theme,language])=>{RtkI18n.setTheme(theme);RtkI18n.setLanguage(language);},[theme,language]);await f.publish();
  audits.assertLayout(await audits.layoutAudit(page),`connections page ${width}/${theme}/${language}`);assert.deepEqual(await audits.auditTargets(page),[]);assert.deepEqual(await audits.auditContrast(page,'.configuration-layout *'),[]);}
 await f.close();
}

const fold=page=>page.locator('form.configuration-layout details.kit-disclosure');
const foldState=page=>page.evaluate(()=>{const node=document.querySelector('form.configuration-layout details.kit-disclosure');return {open:node.open,title:node.querySelector('summary b').innerText,sub:node.querySelector('summary small').hidden?null:node.querySelector('summary small').innerText};});
const startSave=async page=>{await page.locator('#shell-action-bar button').last().click();};

// fallback-folded: the fallback caster is one closed row with the state as its subtitle; its fields stay in the form.
async function fallbackFolded(browser){
 for(const language of ['en','de']){
  const dict=words(language),label='fallback-folded '+language;let f=await open(browser,{language}),page=f.page;
  assert.deepEqual(await foldState(page),{open:false,title:dict['ntrip.fallback'],sub:dict['ntrip.fallback_empty']},label+': empty');
  for(const key of ['host','port','mount','user','pass']){const name='ntrip_fallback_'+key;assert.equal(await page.evaluate(name=>Boolean(document.querySelector('form.configuration-layout').elements[name]),name),true,label+': '+name+' in the form');assert.equal(await page.locator(`[name="${name}"]`).isVisible(),false,label+': '+name+' folded');}
  const entries=await page.evaluate(()=>history.length);await fold(page).locator('summary').click();assert.equal((await foldState(page)).open,true);await fold(page).locator('summary').click();assert.equal((await foldState(page)).open,false);
  assert.equal(await page.evaluate(()=>history.length),entries,label+': no history entry');assert.equal(await page.locator('form.configuration-layout').getAttribute('data-dirty'),'false',label+': no edit');
  await f.close();
  f=await open(browser,{language,config:{ntrip_fallback_host:'backup.invalid',ntrip_fallback_port:2101,ntrip_fallback_mount:'SYNTHB'}});page=f.page;
  assert.deepEqual(await foldState(page),{open:false,title:dict['ntrip.fallback'],sub:'SYNTHB @ backup.invalid:2101'},label+': set up');
  await f.close();
 }
}

// fallback-saves-while-folded: a value entered and folded away is still saved; the subtitle follows the saved state.
async function fallbackSavesWhileFolded(browser){
 const f=await open(browser),page=f.page;await openFallback(page);await page.locator('[name="ntrip_fallback_host"]').fill('backup.invalid');await page.locator('[name="ntrip_fallback_mount"]').fill('SYNTHB');
 await fold(page).locator('summary').click();assert.equal((await foldState(page)).open,false);await f.save();
 assert.equal(f.writes.length,1);assert.equal(f.writes[0].ntrip_fallback_host,'backup.invalid','fallback-saves-while-folded: PUT body');
 f.state.live.network.msm_age_sec=0;await f.publish();await page.waitForFunction(()=>document.querySelector('form.configuration-layout').dataset.dirty==='false');await f.publish();
 assert.equal((await foldState(page)).sub,'SYNTHB @ backup.invalid:2101','fallback-saves-while-folded: subtitle follows the saved state');
 await f.close();
}

// fallback-invalid-opens: an invalid folded field opens the fold and takes the focus; nothing is sent, no review opens.
async function fallbackInvalidOpens(browser){
 const f=await open(browser),page=f.page;await openFallback(page);await page.locator('[name="ntrip_fallback_port"]').fill('');await fold(page).locator('summary').click();
 await startSave(page);await page.waitForFunction(()=>document.querySelector('form.configuration-layout details.kit-disclosure').open);
 assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.name),'ntrip_fallback_port','fallback-invalid-opens: focus');
 assert.equal(f.writes.length,0);assert.equal(await page.locator('.config-review:not([hidden])').count(),0,'fallback-invalid-opens: no review');
 await f.close();
}

// fallback-refused-opens: a field the device refuses opens the fold, is marked invalid and focused.
async function fallbackRefusedOpens(browser){
 const f=await open(browser),page=f.page;f.state.refuse=()=>({status:400,contentType:'application/json',body:JSON.stringify({error:'invalid_configuration',message:'The configuration is invalid: ntrip_fallback_host rejected'})});
 await openFallback(page);await page.locator('[name="ntrip_fallback_host"]').fill('backup.invalid');await fold(page).locator('summary').click();
 await f.save();await page.waitForFunction(()=>document.querySelector('[name="ntrip_fallback_host"]').getAttribute('aria-invalid')==='true');
 assert.equal((await foldState(page)).open,true,'fallback-refused-opens: open');assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.name),'ntrip_fallback_host','fallback-refused-opens: focus');
 await f.close();
}

// fallback-edit-again-opens: "Edit again" from a failed result restores a fallback value into an open fold, marked changed.
async function fallbackEditAgainOpens(browser){
 const marker={v:1,kind:'apply',route:'device/connections/edit',phase:'final',apply_id:'0123456789abcdef',boot_id:'12345678',uncertain:false,host:null,target_ssid:'Changed field',
  attempt:{keys:['wifi_ssid','ntrip_fallback_host'],wifi_ssid:'Changed field',ntrip_fallback_host:'backup.invalid'},outcome:{state:'failed',code:'access_point_not_found',restored:[]}};
 const f=await open(browser,{marker}),page=f.page,dict=words('en');
 await page.locator('section.restart-watch').getByRole('button',{name:dict['ui.guided_action_edit'],exact:true}).click();
 await page.waitForFunction(()=>document.querySelector('[name="ntrip_fallback_host"]')?.value==='backup.invalid');
 assert.equal((await foldState(page)).open,true,'fallback-edit-again-opens: open');
 assert(await page.locator('[name="ntrip_fallback_host"]').isVisible());assert.match(await page.locator('label.kit-field:has([name="ntrip_fallback_host"])').innerText(),new RegExp(dict['kit.changed']||'changed'),'fallback-edit-again-opens: changed');
 await f.close();
}

// fallback-readback-opens: opened during a foreign fallback trial, the read-back after a rollback leaves the trial values as
// changed fields (G4 keeps them) and opens the fold so they stay visible; a confirmation that matches the form leaves it closed.
async function fallbackReadbackOpens(browser){
 const dict=words('en'),trial={ntrip_fallback_host:'backup.invalid',ntrip_fallback_port:2101,ntrip_fallback_mount:'SYNTHB'};
 for(const outcome of ['reverted','confirmed']){
  const label='fallback-readback-opens '+outcome,f=await open(browser,{config:trial}),page=f.page,form=page.locator('form.configuration-layout');
  f.state.live.network={...f.state.live.network,ntrip_trial:{state:'running',remaining_sec:30,previous_label:'SYNTH',reason:null}};await f.publish();
  assert.deepEqual(await foldState(page),{open:false,title:dict['ntrip.fallback'],sub:'SYNTHB @ backup.invalid:2101'},label+': closed during the trial');
  Object.assign(f.state.config,outcome==='reverted'?{ntrip_fallback_host:'',ntrip_fallback_mount:'',ntrip_revision:'12345678:1'}:{ntrip_revision:'12345678:1'});
  f.state.live.network={...f.state.live.network,ntrip_trial:{state:outcome,remaining_sec:0,previous_label:'SYNTH',reason:null},msm_age_sec:0};await f.publish();
  await page.waitForFunction(()=>document.querySelector('form.configuration-layout').configBaseline.ntrip_revision==='12345678:1');
  if(outcome==='reverted'){
   assert.equal(await form.getAttribute('data-dirty'),'true',label+': G4 keeps the trial values as edits');
   assert.equal((await foldState(page)).open,true,label+': the fold opens');
   assert(await page.locator('[name="ntrip_fallback_host"]').isVisible(),label+': the changed field is visible');
   assert.equal(await page.locator('[name="ntrip_fallback_host"]').inputValue(),'backup.invalid',label+': the retained value');
   assert.match(await page.locator('label.kit-field:has([name="ntrip_fallback_host"])').innerText(),new RegExp(dict['kit.changed']),label+': marked changed');
  }else{
   assert.equal(await form.getAttribute('data-dirty'),'false',label+': nothing changed');
   assert.equal((await foldState(page)).open,false,label+': the fold stays closed');
  }
  await f.close();
 }
}

// fallback-focus-opens and the lock: the fallback focus opens the fold; while locked the summary still opens and the fields give the reason.
async function fallbackFocusAndLock(browser){
 let f=await open(browser,{hash:'#device/connections/edit/fallback'}),page=f.page;
 assert.equal((await foldState(page)).open,true,'fallback-focus-opens: open');assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.name),'ntrip_fallback_host');
 await f.close();
 f=await open(browser);page=f.page;await page.evaluate(()=>document.querySelector('form.configuration-layout').setLocked(true));
 await fold(page).locator('summary').click();assert.equal((await foldState(page)).open,true,'locked: the summary still opens');
 assert(await page.locator('[name="ntrip_fallback_host"]').isDisabled(),'locked: field disabled');assert(await noteOf(page,'ntrip_fallback_host'),'locked: a visible reason');
 await f.close();
}

// The last recorded result: one kit line first in the form, a time only with proven provenance, the kit close button only.
const RESULT=(over={})=>Object.assign({status:'failed',details:{code:'access_point_not_found'},uptime_sec:380,boot_id:'12345678',apply_id:null},over);
const lastLine=page=>page.locator('form.configuration-layout [data-notice="last-change"]');
const lastText=page=>page.evaluate(()=>{const line=document.querySelector('form.configuration-layout [data-notice="last-change"]');return line?line.querySelector(':scope > div').textContent.trim():null;});
const settled=async(f,reads=1)=>{for(let i=0;i<200&&(f.state.resultReads||0)<reads;i++)await f.page.waitForTimeout(10);await f.page.waitForTimeout(150);};
async function lastResultOneLineWithTime(browser){
 const T=Date.UTC(2026,0,5,10,0,0);
 for(const language of ['en','de']){
  const dict=words(language),label='last-result-one-line-with-time '+language;let f=await open(browser,{language,clock:T,result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}}),page=f.page;
  await lastLine(page).waitFor();
  assert.equal(await page.locator('form.configuration-layout aside.kit-callout[data-notice="last-change"][data-state="warn"]').count(),1,label+': one warning line');
  assert(await page.evaluate(()=>{const first=document.querySelector('form.configuration-layout').firstElementChild;return first.dataset.noticeRegion==='last-change'&&first.firstElementChild.dataset.notice==='last-change';}),label+': first in the form, inside its region');
  // The line arrives after the page inside the polite status region primed at mount: time and result are announced together.
  assert.equal(await lastLine(page).evaluate(line=>line.parentElement.getAttribute('role')),'status',label+': inside a status region');
  assert.equal(await page.getByRole('status').filter({hasText:dict['ui.guided_cause_access_point_not_found']}).count(),1,label+': exposed as status with the result');
  assert.equal(await page.evaluate(()=>{const line=document.querySelector('form.configuration-layout [data-notice="last-change"]');return Boolean(line.closest('[aria-hidden="true"],[aria-live="off"]'))||line.parentElement.parentElement.closest('[role="status"],[aria-live]')!==null;}),false,label+': neither hidden nor nested in another live region');
  const time=await page.evaluate(at=>RtkI18n.formatTime(new Date(at)),T-120000),body=await lastText(page);
  assert.equal((await lastLine(page).innerText()).includes(time),true,label+': the time inside the region');
  assert(body.startsWith(time+' · '),label+': time first: '+body);assert(body.includes(dict['ui.guided_cause_access_point_not_found']),label+': the cause');
  assert.equal(await lastLine(page).getByRole('button',{name:dict['ui.guided_action_edit'],exact:true}).count(),0,label+': no edit button');
  assert.deepEqual(await lastLine(page).locator('button:visible').allInnerTexts(),[dict['ui.why_close']],label+': the kit close button only');
  await f.close();
  f=await open(browser,{language,clock:T,result:RESULT({status:'connected',details:{ssid:'Field'}}),live:{system:{boot_id:'12345678',uptime_sec:500}}});await lastLine(f.page).waitFor();
  assert.equal(await lastLine(f.page).getAttribute('data-state'),'info',label+': connected is information');await f.close();
  f=await open(browser,{language,clock:T,result:RESULT({boot_id:null}),live:{system:{boot_id:'12345678',uptime_sec:500}}});await lastLine(f.page).waitFor();
  assert(!(await lastText(f.page)).startsWith(time),label+': no time without a boot id');await f.close();
 }
}
async function lastResultNoTimeWithoutProof(browser){
 const T=Date.UTC(2026,0,5,10,0,0);
 for(const uptime of [undefined,'500']){
  const f=await open(browser,{clock:T,result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:uptime}}});await lastLine(f.page).waitFor();
  const time=await f.page.evaluate(at=>RtkI18n.formatTime(new Date(at)),T-120000),body=await lastText(f.page);
  assert(!body.includes(' · ')||!body.startsWith(time),'last-result-no-time-without-proof '+uptime+': '+body);assert(!/^\d/.test(body),'last-result-no-time-without-proof '+uptime+': no time');
  await f.close();
 }
}
// last-result-needs-a-live-answer: an old packet in the store proves nothing about this read; without a live answer no line.
async function lastResultNeedsALiveAnswer(browser){
 const f=await open(browser,{hash:'#device',result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}}),page=f.page;
 await f.publish();assert.equal(await page.evaluate(()=>ntripPage.store.state.live?.system?.boot_id),'12345678');
 f.state.liveDown=true;const reads=f.state.resultReads||0;await page.evaluate(()=>{location.hash='device/connections/edit';});
 await page.waitForFunction(()=>document.querySelector('main form.configuration-layout')&&document.querySelector('#app-main[aria-busy="false"]'));await settled(f,reads+1);
 assert.equal(await page.evaluate(()=>ntripPage.store.state.live?.system?.boot_id),'12345678','the store still holds the old packet');
 assert.equal(await lastLine(page).count(),0,'last-result-needs-a-live-answer: no line');
 await f.close();
}
// last-result-region-primed (F3): an empty status region is in the form from mount on; the result is placed inside that same
// element, so assistive technology announces a change of a known region (a region inserted with its content may stay silent).
async function lastResultRegionPrimed(browser){
 let release;const f=await open(browser,{hash:'#device',result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}}),page=f.page;
 f.state.resultHold=new Promise(resolve=>release=resolve);const reads=f.state.resultReads||0;await page.evaluate(()=>{location.hash='device/connections/edit';});
 await page.waitForSelector('main form.configuration-layout');for(let i=0;i<200&&(f.state.resultReads||0)===reads;i++)await page.waitForTimeout(10);
 const before=await page.evaluate(()=>{const form=document.querySelector('form.configuration-layout'),regions=form.querySelectorAll('[data-notice-region="last-change"]'),region=regions[0];window.__lastChangeRegion=region||null;
  return {count:regions.length,role:region?region.getAttribute('role'):null,empty:region?region.childNodes.length===0:null,first:region?form.firstElementChild===region:null};});
 assert.deepEqual(before,{count:1,role:'status',empty:true,first:true},'last-result-region-primed: one empty status region first in the form before the result');
 release();f.state.resultHold=null;await lastLine(page).waitFor();
 const after=await page.evaluate(()=>{const form=document.querySelector('form.configuration-layout'),line=form.querySelector('[data-notice="last-change"]'),region=window.__lastChangeRegion;
  return {same:line.parentElement===region&&region.isConnected,count:form.querySelectorAll('[data-notice-region="last-change"]').length,lines:region.querySelectorAll('[data-notice="last-change"]').length,
   lineRole:line.getAttribute('role'),nested:region.querySelectorAll('[role="status"],[aria-live]').length,outer:region.parentElement.closest('[role="status"],[aria-live]')!==null};});
 assert.deepEqual(after,{same:true,count:1,lines:1,lineRole:null,nested:0,outer:false},'last-result-region-primed: the result fills that same region, one line, no second live region');
 assert.equal(await page.getByRole('status').filter({hasText:words('en')['ui.guided_cause_access_point_not_found']}).count(),1,'last-result-region-primed: exactly one status region carries the result');
 await lastLine(page).getByRole('button',{name:words('en')['ui.why_close'],exact:true}).click();
 assert.deepEqual(await page.evaluate(()=>{const region=window.__lastChangeRegion;return {connected:region.isConnected,empty:region.childNodes.length===0};}),{connected:true,empty:true},'last-result-region-primed: Close empties the region, the region stays');
 await f.close();
}
// last-result-dismiss: Close removes the line; leaving and coming back shows none (module state, as today).
async function lastResultDismiss(browser){
 const f=await open(browser,{result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}}),page=f.page;await lastLine(page).waitFor();
 await lastLine(page).getByRole('button',{name:words('en')['ui.why_close'],exact:true}).click();assert.equal(await lastLine(page).count(),0,'last-result-dismiss: removed');
 await leaveForm(page);const reads=f.state.resultReads||0;await page.evaluate(()=>{location.hash='device/connections/edit';});await page.waitForSelector('main form.configuration-layout');await page.waitForTimeout(300);
 assert.equal(await lastLine(page).count(),0,'last-result-dismiss: none after coming back');assert.equal(f.state.resultReads||0,reads,'last-result-dismiss: not read again');
 await f.close();
}
// last-result-after-leaving and -not-during-watch: a held read answers after the page ended or a watch began; no line anywhere.
// "Not during a watch" holds for a result that answers after the watch began; a line shown before stays (last-result-before-watch).
async function lastResultAfterLeavingOrWatch(browser){
 for(const end of ['route','watch']){
  let release;const f=await open(browser,{hash:'#device',result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}}),page=f.page;
  f.state.resultHold=new Promise(resolve=>release=resolve);const reads=f.state.resultReads||0;await page.evaluate(()=>{location.hash='device/connections/edit';});
  await page.waitForSelector('main form.configuration-layout');for(let i=0;i<200&&(f.state.resultReads||0)===reads;i++)await page.waitForTimeout(10);
  if(end==='route')await leaveForm(page);else await page.evaluate(()=>ntripPage.hold());
  release();f.state.resultHold=null;await page.waitForTimeout(200);
  assert.equal(await page.locator('[data-notice="last-change"]').count(),0,'last-result-'+(end==='route'?'after-leaving':'not-during-watch')+': no line');
  if(end==='watch')await page.evaluate(()=>ntripPage.release());
  await f.close();
 }
 const marker={v:1,kind:'apply',route:'device/connections/edit',phase:'restarting',apply_id:'0123456789abcdef',boot_id:'12345678',uncertain:false,host:null,target_ssid:'Changed field',attempt:{keys:['wifi_ssid'],wifi_ssid:'Changed field'}};
 const f=await open(browser,{marker,result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}});await f.page.waitForTimeout(300);
 assert.equal(await f.page.locator('[data-notice="last-change"]').count(),0,'last-result-not-during-watch: a marker shows no line');
 await f.close();
 // last-result-before-watch: the result answers first, then a watch begins: today the line stays (it is not taken back).
 const later=await open(browser,{result:RESULT(),live:{system:{boot_id:'12345678',uptime_sec:500}}});await lastLine(later.page).waitFor();
 await later.page.evaluate(()=>ntripPage.hold());await later.page.waitForTimeout(200);
 assert.equal(await lastLine(later.page).count(),1,'last-result-before-watch: the line shown before the watch stays');
 await later.page.evaluate(()=>ntripPage.release());await later.close();
}
// A result of another device start: no line (as today).
async function lastResultOtherBoot(browser){
 const f=await open(browser,{result:RESULT({boot_id:'87654321'}),live:{system:{boot_id:'12345678',uptime_sec:500}}});await settled(f);
 assert.equal(await lastLine(f.page).count(),0,'last-result-other-boot: no line');await f.close();
}

async function run(browser){await pageMountsEveryFocus(browser);await storedWordInTheField(browser);await networksHelpToggle(browser);await networksHelpOwnerEnded(browser);await sectionsAndFooter(browser);await fallbackFolded(browser);await fallbackSavesWhileFolded(browser);await fallbackInvalidOpens(browser);await fallbackRefusedOpens(browser);await fallbackEditAgainOpens(browser);await fallbackReadbackOpens(browser);await fallbackFocusAndLock(browser);await lastResultOneLineWithTime(browser);await lastResultNoTimeWithoutProof(browser);await lastResultNeedsALiveAnswer(browser);await lastResultRegionPrimed(browser);await lastResultDismiss(browser);await lastResultAfterLeavingOrWatch(browser);await lastResultOtherBoot(browser);console.log('ntrip-page=ok');}

module.exports={run,open};
