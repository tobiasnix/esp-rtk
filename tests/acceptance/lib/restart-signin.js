// SPDX-License-Identifier: AGPL-3.0-only
// #119 V3: the restart list ends with "Sign in"; its button opens once the device reports the lost session and leaves once.
// Against the bundled app; synthetic local.test requests only.
const assert=require('assert'),fs=require('fs');
const {createMockBoard}=require('./mock-board'),audits=require('./audits'),visual=require('./visual');
const HOOK='globalThis.signinTest={beginRestartHold,finishRestartWatch,renderRestartPanel,restartOutcomeView,restartSteps};';
const words=language=>require(process.cwd()+'/i18n.js').dictionaries[language];
const CONFIG={wifi_ssid:'Field',wifi_pass_set:true,wifi_networks:[],ntrip_revision:'12345678:0',ntrip_enabled:true,ntrip_host:'caster.invalid',ntrip_port:2101,ntrip_mount:'SYNTH',ntrip_user:'synthetic',ntrip_pass_set:true,ntrip_fallback_host:'',ntrip_fallback_port:2101,ntrip_fallback_mount:'',ntrip_fallback_user:'',ntrip_fallback_pass_set:false,staging:{keys:[],revision:'12345678-1',restart_required:false}};
const SIGNED_IN={status:200,contentType:'application/json',body:'{"authenticated":true,"csrf_token":"synthetic"}'};

// The connections page; `state.session` is the answer of /api/session. After a 401 every page load is the sign-in page, as on
// the device, whose sessions live only in memory. Document loads, probes and dialogs are counted.
async function open(browser,{language='en',viewport={width:390,height:900}}={}){
 const context=await browser.newContext({viewport}),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),errors=[];
 const state={config:structuredClone(CONFIG),session:SIGNED_IN,signedOut:false,documents:0,loginLoads:0,probes:0,puts:0,applies:0,dialogs:[]};
 page.on('pageerror',error=>errors.push(error.message));page.on('dialog',dialog=>{state.dialogs.push(dialog.type());dialog.dismiss().catch(()=>{});});
 page.on('request',request=>{if(request.resourceType()==='document'&&request.frame()===page.mainFrame())state.documents++;});
 await context.addInitScript(value=>localStorage.setItem('rtk-language',value),language);
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()),method=route.request().method();assert.equal(url.origin,'http://local.test','external network refused');
  if(url.pathname==='/'&&state.signedOut){state.loginLoads++;return route.fulfill({contentType:'text/html',body:fs.readFileSync(process.env.RTK_LOGIN_HTML,'utf8')});}
  if(url.pathname==='/api/session'){if(state.watching)state.probes++;if(state.session.status===401)state.signedOut=true;return route.fulfill(state.session);}
  if(url.pathname==='/app.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')});
  if(url.pathname==='/api/config'){
   if(method==='PUT'){state.puts++;const changes=route.request().postDataJSON();Object.assign(state.config,changes);return route.fulfill({contentType:'application/json',body:JSON.stringify({restart_required:true,staging_revision:'12345678-2',staged:Object.keys(changes),applied:[],trial:{applies:false,window_sec:0,load_before:10,revision:state.config.ntrip_revision}})});}
   return route.fulfill({contentType:'application/json',body:JSON.stringify(state.config)});
  }
  if(url.pathname==='/api/config/apply'){state.applies++;return route.fulfill({contentType:'application/json',body:'{"applying":true}'});}
  if(url.pathname==='/api/config-result')return route.fulfill({contentType:'application/json',body:'{"status":"none","apply_id":null,"boot_id":null}'});
  return mock.fixture(route);
 });
 await page.goto('http://local.test/#device/connections/edit');
 await page.waitForFunction(()=>document.querySelector('main form.configuration-layout')&&document.querySelector('#app-main[aria-busy="false"]'));
 // A Wi-Fi change saved with "Save and restart": one PUT, one POST, then the real restart watch (probes counted from here).
 const restart=async()=>{await page.locator('[name="wifi_ssid"]').fill('Changed field');await page.locator('#shell-action-bar .kit-actions button').last().click();
  await page.waitForSelector('.config-review[data-restart="true"]:not([hidden])');await page.locator('.config-review button').first().click();await page.waitForSelector('.restart-watch');state.watching=true;
  assert.deepEqual([state.puts,state.applies],[1,1],'one PUT and one POST');};
 const nextProbe=async()=>{const before=state.probes;for(let i=0;i<600&&state.probes===before;i++)await page.waitForTimeout(10);assert(state.probes>before,'the watch probes again');await page.waitForTimeout(100);};
 const button=()=>page.locator('.restart-watch .restart-actions button').filter({hasText:words(language)['restart.signin']});
 const seen=()=>page.evaluate(()=>{const node=document.querySelector('.restart-watch'),rows=[...node.querySelectorAll('.restart-progress li')];
  return{phase:node.dataset.phase,rows:rows.map(li=>li.dataset.state),buttons:node.querySelectorAll('.restart-actions button').length};});
 return {page,context,state,errors,restart,nextProbe,button,seen,dict:words(language),close:async()=>{assert.deepEqual(errors,[]);await context.close();}};
}

// signin-stays-locked-while-only-reachable (W2a): 403, 503 and 200 without a session prove HTTP only; the button stays locked
// with its reason until the 401.
async function lockedWhileReachable(browser){
 const f=await open(browser),{page,state,dict}=f,label='signin-stays-locked-while-only-reachable';
 await f.restart();
 for(const answer of [{status:403,body:'{}'},{status:503,body:'{}'},{status:200,body:'{"authenticated":false}'}]){
  state.session={contentType:'application/json',...answer};await f.nextProbe();
  const view=await f.seen(),name=label+' '+answer.status+' '+answer.body;
  assert.deepEqual([view.phase,view.rows],['restarting',['done','pending']],name+': HTTP proved, the sign-in lies ahead');
  assert.equal(await f.button().count(),1,name+': one sign-in button');assert(await f.button().isDisabled(),name+': locked');
  assert((await f.button().innerText()).includes(dict['restart.signin_wait']),name+': the reason is shown');
  await f.button().click({force:true});await page.waitForTimeout(100);assert.deepEqual([state.documents,state.loginLoads],[1,0],name+': no reload');
 }
 state.session={status:401,contentType:'application/json',body:'{"authenticated":false}'};
 await page.waitForSelector('.restart-watch[data-phase="back"]');assert.equal(await f.button().isDisabled(),false,label+': the 401 opens the button');
 await f.close();
}

// signin-button-leaves-once: after the 401 a tap reloads exactly once to the sign-in page (no second reload from the watch);
// without a tap the watch reloads after 1.5 s like today; an unsaved form never asks on this way.
async function leavesOnce(browser){
 for(const [tap,dirty] of [[true,false],[false,false],[true,true]]){
  const f=await open(browser),{page,state,dict}=f,label='signin-button-leaves-once'+(tap?' tap':' wait')+(dirty?' unsaved':'');
  await f.restart();
  if(dirty)await page.evaluate(()=>{document.querySelector('form.configuration-layout').dataset.dirty='true';});
  state.session={status:401,contentType:'application/json',body:'{"authenticated":false}'};
  await page.waitForSelector('.restart-watch[data-phase="back"]');
  assert.deepEqual((await f.seen()).rows,['done','active'],label+': the sign-in runs');
  assert.equal(await page.locator('.restart-progress [aria-current="step"]').innerText().then(value=>value.includes(dict['restart.signin'])),true,label+': aria-current on the sign-in');
  if(tap)await f.button().click();
  await page.locator('#v2-device-code').waitFor({timeout:10000});
  await page.waitForFunction(text=>(document.querySelector('#v2-login-state')||{}).textContent?.includes(text),dict['login.resume'],{timeout:5000}).catch(async error=>{error.message=label+': the sign-in page continues the check ('+await page.locator('#v2-login-state').innerText()+'): '+error.message;throw error;});
  await page.waitForTimeout(2500);
  assert.deepEqual([state.documents,state.loginLoads,state.dialogs],[2,1,[]],label+': exactly one reload, no question');
  assert.equal(await page.locator('dialog[open]').count(),0,label+': no sheet');
  await f.close();
 }
}

// Layout, targets and contrast of the panel with the locked and the active button over the matrix.
async function layout(browser){
 const f=await open(browser),{page}=f;
 for(const phase of ['restarting','back']){
  await page.evaluate(phase=>{const t=signinTest;t.finishRestartWatch();t.beginRestartHold();const marker={v:1,kind:'apply',phase,started_ms:Date.now(),boot_id:'old',apply_id:'0123456789abcdef'};
   globalThis.signinPaint=()=>t.renderRestartPanel(t.restartOutcomeView(null,marker,{phase}),marker,{phase,steps:t.restartSteps(null,true)});signinPaint();},phase);
  for(const {width,theme,language} of visual.matrix()){
   await page.setViewportSize({width,height:900});await page.evaluate(([theme,language])=>{RtkI18n.setTheme(theme);RtkI18n.setLanguage(language);signinPaint();},[theme,language]);
   const name=`signin ${phase} ${width}/${theme}/${language}`,control=page.locator('.restart-watch .restart-actions button').filter({hasText:words(language)['restart.signin']});
   assert.equal(await control.isDisabled(),phase!=='back',name+': locked until the session is gone');
   audits.assertLayout(await audits.layoutAudit(page),name);assert.deepEqual(await audits.auditTargets(page),[],name);assert.deepEqual(await audits.auditContrast(page,'.restart-watch *'),[],name);
  }
 }
 await page.evaluate(()=>signinTest.finishRestartWatch());await f.close();
}

async function run(browser){
 await lockedWhileReachable(browser);
 await leavesOnce(browser);
 await layout(browser);
 console.log('restart-signin=ok');
}
module.exports={run};
