// SPDX-License-Identifier: AGPL-3.0-only
// #115 T1.0: one measurement rule command (edit or reset) at a time for the whole app, owned by the route of its
// click and not by the card node; a changed rule sheet asks before Back, Cancel or Escape closes it.
// T1.1: the rules are a section of the field setup page; measure/setup/rules is a focus of that page.
// T1.2: the method write is owned by the route of its click as well (methodWriteAfterLeave).
// T1.3: two equal columns from 900 px (twoEqualColumns).
// R-166: a submitted command survives a redraw and ends only when the route is left (commandsSurviveARedraw); the card
// ends on a read issued after the last command activity (cardEndsOnALaterRead).
// Every case holds or refuses real requests of the mock device and reads the page, the request log and the
// announcements of the feedback live region (one entry per showError/showSuccess call).
const assert=require('assert'),audits=require('./audits');
const GATE='/api/measurement-gate',SESSION='/api/session';
// Where the rules are edited: a section of the one field setup page.
const ROUTE='measure/setup',PAGE='.field-setup-layout',EDIT='[data-action="edit-rules"]',RESET='[data-card=gate] .setup-reset>.btn',WINDOW='[data-card=gate] .setup-rules dd:nth-of-type(2)';
const texts=(language='en')=>require(process.cwd()+'/i18n.js').dictionaries[language];

// Requests pass through to the fixture unless a gate waits for them: a gate holds the next matching request
// until release() and then lets it through, or answers it with its HTTP status instead. An early gate takes the
// fixture's answer at the arrival of the request (the device state of that moment) and delivers it at release().
function network(next){
 const waiting=[],log=[];
 const gate=(path,method,options={})=>{const entry={path,method,hold:false,...options};entry.arrived=new Promise(resolve=>{entry.arrive=resolve;});entry.released=new Promise(resolve=>{entry.release=resolve;});waiting.push(entry);return entry;};
 const handle=async route=>{
  const request=route.request(),path=new URL(request.url()).pathname,method=request.method();
  log.push({path,method,body:method==='GET'?null:request.postData()});
  const index=waiting.findIndex(entry=>entry.path===path&&entry.method===method);
  if(index<0)return next(route);
  const [entry]=waiting.splice(index,1);entry.arrive();
  if(entry.early){let answer;await next({request:()=>request,fulfill:value=>{answer=value;},abort:()=>{}});await entry.released;return route.fulfill(answer).catch(()=>{});}
  if(entry.hold)await entry.released;
  if(entry.status)return route.fulfill({status:entry.status,contentType:'application/json',body:JSON.stringify({error:'refused',message:'Synthetic refusal '+entry.status})}).catch(()=>{});
  return Promise.resolve(next(route)).catch(()=>{});
 };
 const sent=(path,method,since=0)=>log.slice(since).filter(entry=>entry.path===path&&entry.method===method);
 return{gate,handle,log,sent,releaseAll:()=>waiting.splice(0).forEach(entry=>entry.release())};
}

async function open(browser,html,fixture,{language='en',fallback=false,width=390,theme=null}={}){
 const data=fixture(html),net=network(route=>data.mock.fixture(route)),context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];
 page.on('pageerror',error=>errors.push(error.message));
 if(fallback)await context.addInitScript(()=>Object.defineProperty(window,'navigation',{value:undefined,configurable:true}));
 await context.addInitScript(([language,theme])=>{
  localStorage.setItem('rtk-language',language);if(theme)localStorage.setItem('rtk-theme',theme);
  window.__rejections=0;addEventListener('unhandledrejection',()=>{window.__rejections++;});
  window.__feedback=[];
  new MutationObserver(records=>{for(const record of records)if(record.target.id==='rtk-feedback-live')for(const node of record.addedNodes)window.__feedback.push(node.textContent);}).observe(document,{childList:true,subtree:true});
 },[language,theme]);
 await context.route('http://local.test/**',net.handle);
 await page.goto('http://local.test/#measure');await page.waitForSelector('[data-slot="readiness"],.readiness-hero');
 const session={...data,net,page,errors,language,words:texts(language),close:async()=>{net.releaseAll();data.state.hold=null;data.mock.releaseLive();await context.close();}};
 await visit(session);return session;
}
const settled=page=>page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
async function visit(session,route=ROUTE,selector=PAGE){await session.page.evaluate(route=>{location.hash=route;},route);await session.page.waitForSelector(selector);await settled(session.page);}
const leave=session=>visit(session,'device','.device-overview');
const feedback=page=>page.evaluate(()=>window.__feedback.splice(0));
// What a rule button shows: disabled, and the reason text that is visible inside it.
const shown=(page,selector)=>page.locator(selector).evaluate(node=>{const reason=node.querySelector('.kit-reason');return{disabled:node.disabled,reason:reason&&!reason.hidden&&reason.getBoundingClientRect().height>0?reason.textContent:''};});
const free=async(session,message)=>{await session.page.waitForFunction(([edit,reset])=>[edit,reset].every(selector=>{const node=document.querySelector(selector);return node&&!node.disabled;}),[EDIT,RESET]);assert.equal(await session.page.evaluate(()=>__setupTest.rule()),null,message+': no rule command is left running');};
const locked=async(session,selector,message)=>{const state=await shown(session.page,selector);assert(state.disabled,message+': disabled');assert.equal(state.reason,session.words['setup.rules_busy'],message+': the visible reason names the running command');assert.deepEqual(await audits.auditDisabledReason(session.page,PAGE+' *'),[],message+': every disabled control shows why');};
// The quality window is the rule every case edits; the card shows it as one value.
const windowValue=page=>page.locator(WINDOW).first().textContent();
const showsWindow=(page,value)=>page.waitForFunction(([selector,value])=>document.querySelector(selector)?.textContent===value,[WINDOW,String(value)]);
const sheet=page=>page.locator('dialog.kit-sheet[open]');
async function openSheet(session){await session.page.locator(EDIT).click();await session.page.waitForSelector('dialog.kit-sheet[open] [name=quality_window_samples]');}
const typeWindow=(session,value)=>session.page.locator('dialog [name=quality_window_samples]').fill(String(value));
const submit=session=>session.page.locator('dialog.kit-sheet[open]').last().locator('button[type=submit]').click();
const closed=page=>page.waitForFunction(()=>!document.querySelector('dialog[open]')&&!(history.state&&history.state.rtkSheet));
const puts=(session,since=0)=>session.net.sent(GATE,'PUT',since).map(entry=>JSON.parse(entry.body));
const quiet=async(session,message)=>{assert.equal(await session.page.evaluate(()=>window.__rejections),0,message+': no unhandled rejection');assert.deepEqual(session.errors,[],message+': no page error');};
async function confirmReset(session){await session.page.locator(RESET).click();await session.page.waitForSelector('dialog.kit-sheet[open]');await submit(session);}

// Reset first: while its DELETE runs the edit is locked with a visible reason; afterwards an edit is saved.
async function rulesResetThenEdit(browser,html,fixture,language='en'){const session=await open(browser,html,fixture,{language}),{page,net,state}=session;try{
 const since=net.log.length,held=net.gate(GATE,'DELETE',{hold:true});await confirmReset(session);await held.arrived;await closed(page);
 await locked(session,EDIT,'edit during the reset');assert((await shown(page,RESET)).disabled,'reset during the reset');
 await page.locator(EDIT).evaluate(node=>node.click());await page.waitForTimeout(150);
 assert.equal(await page.locator('dialog[open]').count(),0,'no rule sheet opens during the reset');assert.equal(puts(session).length,0);
 held.release();await free(session,'after the reset');await page.waitForTimeout(200);assert.equal(net.sent(GATE,'GET',since).length,1,'the reset refreshes its card exactly once');
 const edit=net.log.length;await openSheet(session);await typeWindow(session,9);await submit(session);await closed(page);await showsWindow(page,9);await free(session,'after the edit');await page.waitForTimeout(200);
 assert.equal(net.sent(GATE,'GET',edit).length,2,'the edit reads once for its sheet and refreshes its card exactly once');
 assert.deepEqual(puts(session).map(body=>body.quality_window_samples),[9],'exactly one PUT carries the edited value');assert.equal(state.window,9);
 assert.equal(net.sent(GATE,'DELETE').length,1);await quiet(session,'reset then edit');
}finally{await session.close();}}

// Edit first: while its PUT runs the reset is locked with a visible reason; afterwards a reset is sent once.
async function rulesEditThenReset(browser,html,fixture,language='en'){const session=await open(browser,html,fixture,{language}),{page,net,state}=session;try{
 await openSheet(session);await typeWindow(session,9);const held=net.gate(GATE,'PUT',{hold:true});await submit(session);await held.arrived;await closed(page);
 await locked(session,RESET,'reset during the edit');assert((await shown(page,EDIT)).disabled,'edit during the edit');
 await page.locator(RESET).evaluate(node=>node.click());await page.waitForTimeout(150);
 assert.equal(await page.locator('dialog[open]').count(),0,'no reset question during the edit');assert.equal(net.sent(GATE,'DELETE').length,0);
 held.release();await showsWindow(page,9);await free(session,'after the edit');assert.deepEqual(puts(session).map(body=>body.quality_window_samples),[9]);
 await confirmReset(session);await closed(page);await showsWindow(page,5);await free(session,'after the reset');
 assert.equal(net.sent(GATE,'DELETE').length,1,'exactly one DELETE');assert.equal(state.window,5);await quiet(session,'edit then reset');
}finally{await session.close();}}

// A changed sheet asks once on Back, Cancel and Escape; Stay keeps the sheet and the typed value, which Save then sends.
async function rulesSheetAsksOnBack(browser,html,fixture,fallback=false){const session=await open(browser,html,fixture,{fallback}),{page,words}=session;try{
 const calm=()=>page.waitForFunction(()=>document.querySelectorAll('dialog[open]').length===1&&history.state&&history.state.rtkSheet&&__setupTest.idle());
 const questions=()=>page.locator('dialog.kit-sheet[open]').evaluateAll((nodes,title)=>nodes.filter(node=>node.querySelector('h2')?.textContent===title).length,words['setup.rules_discard']);
 const asked=async how=>{await page.waitForFunction(()=>document.querySelectorAll('dialog[open]').length===2);assert.equal(await questions(),1,how+' asks exactly once');assert.equal(await page.locator('dialog[open]').count(),2,how+': the sheet and one question');};
 // Stay settles once the question is dismissed (its close removed it and took its history step) and that step has
 // landed (idle); only then has the guard its answer, and the next Back, Cancel or Escape asks again.
 const stay=async how=>{const question=sheet(page).last(),node=await question.elementHandle();assert.equal(await question.locator('button[type=button]').innerText(),words['shell.sign_out_stay'],how+': the question offers Stay');await question.locator('button[type=button]').click();await page.waitForFunction(node=>!node.isConnected,node);await calm();
  assert.equal(await page.locator('dialog [name=quality_window_samples]').inputValue(),'9',how+': Stay keeps the typed value');assert.equal(await page.evaluate(()=>location.hash),'#'+ROUTE,how+': Stay keeps the page');};
 await openSheet(session);await page.goBack();await closed(page);assert.equal(await questions(),0);assert.equal(await page.evaluate(()=>location.hash),'#'+ROUTE,'Back closes an unchanged sheet without a question');await free(session,'unchanged sheet closed');
 await openSheet(session);await typeWindow(session,9);
 await page.goBack();await asked('Back');await stay('Back');
 await sheet(page).locator('.sheet-actions button[type=button]').click();await asked('Cancel');await stay('Cancel');
 await page.keyboard.press('Escape');await asked('Escape');await stay('Escape');
 await page.goBack();await asked('a second Back');await page.goBack();await calm();assert.equal(await page.locator('dialog [name=quality_window_samples]').inputValue(),'9','Back inside the question keeps the sheet');
 assert.equal(puts(session).length,0,'no question sends anything');
 await submit(session);await closed(page);await showsWindow(page,9);await free(session,'after Stay and Save');assert.deepEqual(puts(session).map(body=>body.quality_window_samples),[9],'Save after Stay sends the kept value once');
 await openSheet(session);await typeWindow(session,12);await page.goBack();await asked('Back before Discard');await submit(session);await closed(page);await free(session,'after Discard');
 assert.equal(puts(session).length,1,'Discard sends nothing');assert.equal(await windowValue(page),'9');assert.equal(await page.evaluate(()=>location.hash),'#'+ROUTE);
 await page.goBack();await page.waitForFunction(route=>location.hash!=='#'+route,ROUTE);assert.equal(await page.locator('dialog[open]').count(),0,'one Back leaves the page: no orphaned sheet entry');await quiet(session,'sheet question');
}finally{await session.close();}}

// The PUT was sent, then the page was left: the answer shows nothing on the other page; the rules are saved.
async function rulesSaveAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 await openSheet(session);await typeWindow(session,9);const held=net.gate(GATE,'PUT',{hold:true});await submit(session);await held.arrived;await closed(page);
 await feedback(page);await leave(session);const since=net.log.length;await page.evaluate(()=>{window.__devicePage=document.querySelector('.device-overview');});
 held.release();await page.waitForFunction(()=>__setupTest.rule()===null);await page.waitForTimeout(200);
 assert.deepEqual(await feedback(page),[],'no message on another page');assert.equal(net.sent(GATE,'GET',since).length,0,'no rules read for a page that is gone');
 assert(await page.evaluate(()=>window.__devicePage===document.querySelector('.device-overview')&&!document.querySelector('[data-card=gate]')&&!document.querySelector('dialog[open]')),'the other page is untouched');assert.equal(state.window,9,'the sent command took effect');
 await visit(session);await showsWindow(page,9);await free(session,'back on the rules');await quiet(session,'save after leave');
}finally{await session.close();}}

// The page was left while the write still waited for its token: nothing is sent, nothing is shown. (A redraw of the
// same page does not end the command: commandsSurviveARedraw.)
async function rulesSaveBeforeSendAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 await openSheet(session);await typeWindow(session,9);const token=net.gate(SESSION,'GET',{hold:true});await submit(session);await token.arrived;await closed(page);
 await feedback(page);await leave(session);
 token.release();await page.waitForFunction(()=>__setupTest.rule()===null);await page.waitForTimeout(200);
 assert.equal(puts(session).length,0,'no PUT after the page was left');assert.deepEqual(await feedback(page),[],'a write that was never sent is silent');assert.equal(state.window,7);
 await visit(session);await showsWindow(page,7);await free(session,'the rules afterwards');await quiet(session,'save before send');
}finally{await session.close();}}
async function resetBeforeSendAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 state.window=9;await visit(session,'measure','[data-slot="readiness"],.readiness-hero');await visit(session);await showsWindow(page,9);
 const token=net.gate(SESSION,'GET',{hold:true});await confirmReset(session);await token.arrived;await closed(page);
 await feedback(page);await leave(session);token.release();await page.waitForFunction(()=>__setupTest.rule()===null);await page.waitForTimeout(200);
 assert.equal(net.sent(GATE,'DELETE').length,0,'no DELETE after the page ended');assert.deepEqual(await feedback(page),[]);assert.equal(state.window,9);
 await visit(session);await showsWindow(page,9);await free(session,'back on the rules');await quiet(session,'reset before send');
}finally{await session.close();}}

const remount=async session=>{await session.page.evaluate(()=>{window.__oldGate=document.querySelector('[data-card=gate]');document.dispatchEvent(new Event('rtk-language-change'));});await session.page.waitForFunction(()=>{const card=document.querySelector('[data-card=gate]');return card&&card!==window.__oldGate;});await settled(session.page);};
async function heldEdit(session){await openSheet(session);await typeWindow(session,9);const held=session.net.gate(GATE,'PUT',{hold:true});await submit(session);await held.arrived;await closed(session.page);return held;}
// The page is drawn again while the command runs: the new card is locked and refreshes itself exactly once; the
// command reports its answer once on that page.
const SAVED='Measurement acceptance rules saved';
async function rulesRemountDuringCommand(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{
 const held=await heldEdit(session);await remount(session);await locked(session,RESET,'a card drawn during the command');await locked(session,EDIT,'a card drawn during the command');
 const since=net.log.length;await feedback(page);held.release();await showsWindow(page,9);await free(session,'after the command');await page.waitForTimeout(200);
 assert.equal(net.sent(GATE,'GET',since).length,1,'exactly one refresh of the card that is on the page');assert.deepEqual(await feedback(page),[SAVED],'the answer is reported once');await quiet(session,'remount during the command');
}finally{await session.close();}}
// That refresh fails: its one message after the answer, the card keeps its values and both buttons are free.
async function foreignRefreshFails(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{
 const held=await heldEdit(session);await remount(session);await feedback(page);net.gate(GATE,'GET',{status:500});held.release();await free(session,'after the failed refresh');await page.waitForFunction(()=>window.__feedback.length>1);await page.waitForTimeout(200);
 assert.deepEqual(await feedback(page),[SAVED,'Synthetic refusal 500'],'the answer and exactly one refresh message');assert.equal(await windowValue(page),'7','the card keeps its last values');assert.equal(await page.locator('[data-card=gate]').count(),1);await quiet(session,'foreign refresh fails');
 await openSheet(session);await submit(session);await closed(page);await showsWindow(page,9);await free(session,'a later command runs normally');
}finally{await session.close();}}
// The new page is left before its refresh answers: nothing more than the answer that came before.
async function foreignRefreshAborted(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{
 const held=await heldEdit(session);await remount(session);await feedback(page);const read=net.gate(GATE,'GET',{hold:true,status:500});held.release();await read.arrived;
 await leave(session);read.release();await page.waitForTimeout(300);
 assert.deepEqual(await feedback(page),[SAVED],'a left page reports nothing, neither when it ends nor when the answer comes');assert.equal(await page.evaluate(()=>__setupTest.rule()),null);await quiet(session,'foreign refresh aborted');
}finally{await session.close();}}
// R-166 finding 2: only the newest refresh has authority. The refresh of a card drawn during a Save is older than the
// refresh of the next Save; when it fails after that Save succeeded, nothing changes: no message, the newest values.
async function olderRefreshFailsLate(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{
 const held=await heldEdit(session);await remount(session);const older=net.gate(GATE,'GET',{hold:true,status:500});held.release();await older.arrived;await free(session,'after the first Save');
 await openSheet(session);await typeWindow(session,11);const newer=net.gate(GATE,'GET',{hold:true});await feedback(page);await submit(session);await newer.arrived;await closed(page);
 older.release();await page.waitForTimeout(300);newer.release();await showsWindow(page,11);await free(session,'after the newer Save');await page.waitForTimeout(200);
 assert.deepEqual(await feedback(page),[SAVED],'only the newer Save is reported');assert.equal(await page.locator('[data-card=gate]').count(),1);await quiet(session,'older refresh fails late');
}finally{await session.close();}}

// R-166 round 2, one rule: a read of the rules changes the card only if no command started or ended since it was
// issued and it is the newest; the end of a command issues one fresh read of the open page. Real api.write, every
// read held with the device state of its arrival, both answer orders.
const RESTORED='Default acceptance rules restored';
async function cardEndsOnALaterRead(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 const ends=async(value,label)=>{await page.waitForSelector(WINDOW);await settled(page);await page.waitForTimeout(300);await settled(page);
  assert.equal(await windowValue(page),String(value),label+': the card shows the device value');assert.equal(await page.locator('[data-card=gate]').count(),1,label+': one card');await free(session,label);};
 const command=async(kind)=>{const held=net.gate(GATE,kind==='save'?'PUT':'DELETE',{hold:true});if(kind==='save'){await openSheet(session);await typeWindow(session,9);await submit(session);}else await confirmReset(session);await held.arrived;await closed(page);return held;};
 const start=async value=>{state.window=value;await redrawn(page,'language');await showsWindow(page,value);await feedback(page);return net.log.length;};
 const language=()=>page.evaluate(()=>document.dispatchEvent(new Event('rtk-language-change')));
 // Finding 1: the read of a redraw is held with the old rules while a Save of 9 / a reset to 5 settles.
 for(const [kind,value] of [['save',9],['reset',5]])for(const order of ['command first','read first']){
  const label='redraw read, '+kind+', '+order,since=await start(7),held=await command(kind),read=net.gate(GATE,'GET',{early:true}),drawn=net.log.length;await language();await read.arrived;
  // The redraw sends its page read next to its rules read; the count below starts after both have arrived.
  while(!net.sent('/api/field-setup','GET',drawn).length)await page.waitForTimeout(10);const reads=net.log.length;
  // R-173: the end during the skeleton issues its one fresh read at once; the page is drawn from it while the old read waits.
  if(order==='command first'){held.release();await page.waitForFunction(()=>window.__feedback.length>0&&__setupTest.rule()===null);await showsWindow(page,value);read.release();}
  else{read.release();await page.waitForSelector(WINDOW);held.release();}
  await ends(value,label);if(order==='command first')assert.deepEqual([net.sent(GATE,'GET',reads).length,net.sent('/api/field-setup','GET',reads).length],[1,0],label+': one fresh read, the page is not loaded again');assert.deepEqual(await feedback(page),[kind==='save'?SAVED:RESTORED],label+': one message, the command\'s own');
  assert.equal(net.sent(GATE,kind==='save'?'PUT':'DELETE',since).length,1,label+': sent once');assert.equal(state.window,value,label+': the device took it');
 }
 // Finding 2: Save 9, a redraw, the refresh held; a second command ends without a write (Cancel, a refusal before
 // emission – its token is refused –, a cancelled reset); before or after it the refresh is released.
 for(const second of ['cancel','refusal','reset'])for(const order of ['refresh first','end first']){
  const label='stranded refresh, '+second+', '+order;await start(7);const held=await command('save');await redrawn(page,'language');
  const refresh=net.gate(GATE,'GET',{early:true});held.release();await refresh.arrived;await page.waitForFunction(()=>__setupTest.rule()===null);
  if(second==='reset'){await page.locator(RESET).click();await page.waitForSelector('dialog.kit-sheet[open]');}else{if(second==='refusal')await page.evaluate(()=>__setupTest.dropToken());await openSheet(session);}
  const end=async()=>{if(second==='refusal'){net.gate(SESSION,'GET',{status:500});await submit(session);}else await sheet(page).locator('.sheet-actions button[type=button]').click();await closed(page);await page.waitForFunction(()=>__setupTest.rule()===null);};
  if(order==='refresh first'){refresh.release();await page.waitForTimeout(300);await end();}else{await end();refresh.release();}
  await ends(9,label);assert.deepEqual(await feedback(page),second==='refusal'?[SAVED,'Synthetic refusal 500']:[SAVED],label+': the Save\'s own message only');assert.equal(state.window,9);
 }
 // A held read released after the page was left changes nothing and issues nothing (a redraw read and a refresh).
 for(const which of ['redraw read','refresh']){
  const label='left, '+which;await start(7);const held=await command('save'),read=net.gate(GATE,'GET',{early:true});
  if(which==='refresh'){await redrawn(page,'language');held.release();}else{await language();held.release();}
  await read.arrived;await page.waitForFunction(()=>window.__feedback.length>0&&__setupTest.rule()===null);await leave(session);const since=net.log.length;read.release();await page.waitForTimeout(400);
  assert.equal(net.sent(GATE,'GET',since).length,0,label+': no read');assert.equal(await page.locator('.device-overview').count(),1,label+': the other page stays');assert.equal(await page.locator('[data-card=gate]').count(),0,label);
  assert.deepEqual(await feedback(page),[SAVED],label+': nothing but the answer');await visit(session);
 }
 // An older read's error after a newer successful command: the success message and the new value stay.
 {const label='older read fails';await start(7);const held=await command('save'),read=net.gate(GATE,'GET',{hold:true,status:500});await language();await read.arrived;
  held.release();await page.waitForFunction(()=>window.__feedback.length>0&&__setupTest.rule()===null);read.release();
  await ends(9,label);assert.deepEqual(await feedback(page),[SAVED],label+': no message of the read');}
 await quiet(session,'card ends on a later read');
}finally{await session.close();}}

// R-166 finding 1: a redraw (language, offline/online, hidden/visible) ends the drawing, never a submitted command.
// In both orders – redrawn while the write waits for its token, or redrawn after it was emitted – the rule Save, the
// reset and the method tap are sent once by the real write function and settle on the page that is there now: one
// message, the device value on the card. A reload before the first order empties the token cache.
const REDRAWS={
 language:page=>page.evaluate(()=>document.dispatchEvent(new Event('rtk-language-change'))),
 online:page=>page.evaluate(()=>{dispatchEvent(new Event('offline'));dispatchEvent(new Event('online'));}),
 visible:page=>page.evaluate(()=>{const hide=value=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>value});document.dispatchEvent(new Event('visibilitychange'));};hide(true);hide(false);})};
async function redrawn(page,how){await page.evaluate(selector=>{window.__oldLayout=document.querySelector(selector);},PAGE);await REDRAWS[how](page);await page.waitForFunction(selector=>{const node=document.querySelector(selector);return node&&node!==window.__oldLayout;},PAGE);await settled(page);}
async function commandsSurviveARedraw(browser,html,fixture){for(const how of Object.keys(REDRAWS)){const session=await open(browser,html,fixture),{page,net,state,words}=session;try{
 const message={save:SAVED,reset:'Default acceptance rules restored',method:words['ui.method_saved']};
 for(const [command,value,order] of [['save',9,'token'],['reset',5,'token'],['save',11,'write'],['reset',5,'write'],['method',10,'token'],['method',1,'write']]){
  const label=how+' '+command+(order==='token'?' redraw → token':' token → emission → redraw'),write=command==='reset'?'DELETE':'PUT';
  if(order==='token'){await page.reload();await page.waitForSelector(PAGE);await settled(page);}
  const sent=net.sent(GATE,write).length,held=order==='token'?net.gate(SESSION,'GET',{hold:true}):net.gate(GATE,write,{hold:true});
  if(command==='save'){await openSheet(session);await typeWindow(session,value);await submit(session);}else if(command==='reset')await confirmReset(session);else await page.locator('[data-method="'+value+'"]').click();
  await held.arrived;if(command!=='method')await closed(page);await feedback(page);
  assert.equal(net.sent(GATE,write).length-sent,order==='token'?0:1,label+(order==='token'?': the write waits for its token':': the write was emitted'));
  await redrawn(page,how);held.release();await page.waitForFunction(()=>window.__feedback.length>0);
  if(command==='method')await page.waitForFunction(value=>document.querySelector('.measurement-choice [aria-checked="true"]')?.dataset.method===String(value)&&!document.querySelector('.measurement-choice button:disabled'),value);
  else{await showsWindow(page,value);await free(session,label);}
  await page.waitForTimeout(200);
  assert.equal(net.sent(GATE,write).length-sent,1,label+': sent once');assert.deepEqual(await feedback(page),[message[command]],label+': one message on the page that is there now');
  assert.equal(command==='method'?state.samples:state.window,value,label+': the device took it');
 }
 await quiet(session,'redraw '+how);
}finally{await session.close();}}}

// Every failing step releases the lock, reports once on the living page and leaves the next command free.
async function rulesLockReleasedOnFailure(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 const failed=async(what,texts)=>{await page.waitForFunction(count=>window.__feedback.length>=count,texts.length);await free(session,what);await closed(page);await page.waitForTimeout(100);assert.deepEqual(await feedback(page),texts,what+': reported once');await quiet(session,what);};
 await feedback(page);
 net.gate(SESSION,'GET',{status:500});await confirmReset(session);await failed('reset: the token request fails',['Synthetic refusal 500']);assert.equal(net.sent(GATE,'DELETE').length,0);
 net.gate(GATE,'GET',{status:500});await page.locator(EDIT).click();await failed('edit: the first read fails',['Synthetic refusal 500']);assert.equal(await page.locator('dialog[open]').count(),0);
 state.failure=409;await openSheet(session);await typeWindow(session,9);await submit(session);await failed('edit: the write is refused',['Rules refused']);state.failure=null;assert.equal(state.window,7);
 net.gate(GATE,'DELETE',{status:500});await confirmReset(session);await failed('reset: the DELETE fails',['Synthetic refusal 500']);
 await openSheet(session);await typeWindow(session,9);net.gate(GATE,'GET',{status:500});await submit(session);await failed('edit: the refresh fails',['Measurement acceptance rules saved','Synthetic refusal 500']);assert.equal(state.window,9);
 await confirmReset(session);await closed(page);await showsWindow(page,5);await free(session,'a later reset runs normally');assert.equal(state.window,5);
 await openSheet(session);await typeWindow(session,11);await submit(session);await closed(page);await showsWindow(page,11);await free(session,'a later edit runs normally');assert.equal(state.window,11);
}finally{await session.close();}}

// One section with all eight values, the edit action and the factory reset; the old address is a focus of the same page.
async function rulesOnThePage(browser,html,fixture){for(const language of ['en','de']){const session=await open(browser,html,fixture,{language}),{page,words}=session;try{
 const legacy=require(process.cwd()+'/i18n.js').v2de,local=text=>language==='de'?legacy[text]:text,comma=language==='de'?',':'.';
 assert.deepEqual(await page.locator('[data-card=gate] .setup-rules').evaluate(list=>[...list.children].map(node=>[node.tagName,node.textContent])),
  [['DT',words['setup.rule_fix']],['DD','RTK FIXED'],['DT',words['setup.rule_window']],['DD','7'],['DT','H ≤'],['DD','0'+comma+'035 m'],['DT',local('Satellites ≥')],['DD','10'],['DT','V ≤'],['DD','0'+comma+'10 m'],['DT','HDOP ≤'],['DD','1'+comma+'5'],['DT',local('Correction age ≤')],['DD','5 s'],['DT',local('Horizontal spread ≤')],['DD','0'+comma+'05 m']],language+' all eight rule values');
 assert.equal(await page.locator('[data-card=gate] a').count(),0,'no link to a sub page');assert.equal(await page.locator('.setup-rules-layout,[data-card=gate] .kit-list-row').count(),0);
 assert.deepEqual(await page.locator('[data-card=gate] button').evaluateAll(nodes=>nodes.map(node=>[node.dataset.action||'',node.querySelector(':scope>span:not(.kit-mark)')?.textContent,node.disabled,node.classList.contains('primary')])),[['edit-rules',words['setup.rules_edit'],false,false],['',words['ui.rules_reset'],false,false]],language+' edit and factory reset');
 assert.equal(await page.locator(RESET).count(),1);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),language+' no overflow');
 const length=await page.evaluate(()=>history.length),node=await page.evaluateHandle(()=>document.querySelector('.field-setup-layout'));
 await page.evaluate(()=>{location.hash='measure/setup/rules';});await page.waitForFunction(()=>document.activeElement?.dataset.action==='edit-rules'&&document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
 assert.deepEqual(await page.evaluate(()=>[location.hash,document.querySelectorAll('.field-setup-layout').length,document.querySelectorAll('[data-card=gate]').length,document.querySelectorAll('dialog[open]').length]),['#measure/setup/rules',1,1,0],language+' the rules address is the same page');
 assert.equal(await page.evaluate(()=>history.length),length+1,language+' the focus address adds its own history entry and nothing else');
 await page.reload();await page.waitForFunction(()=>document.activeElement?.dataset.action==='edit-rules');assert.equal(await page.evaluate(()=>location.hash),'#measure/setup/rules',language+' a direct visit stays on the address and focuses the edit action');
 await openSheet(session);await typeWindow(session,9);await submit(session);await closed(page);await showsWindow(page,9);await free(session,'edit from the focus address');assert.equal(await page.evaluate(()=>location.hash),'#measure/setup/rules');
 await page.goBack();await page.waitForFunction(()=>location.hash==='#measure/setup'&&document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');assert.equal(await page.locator('.field-setup-layout').count(),1);await quiet(session,'rules on the page');
}finally{await session.close();}}}
// With a field draft: the rules focus never asks, every way out of the page asks once, Stay keeps address and draft.
async function rulesFocusKeepsTheDraft(browser,html,fixture,fallback=false){const session=await open(browser,html,fixture,{fallback}),{page,state}=session;try{
 const frame=page.locator('[name=reference_frame]'),calm=()=>page.waitForFunction(()=>!document.querySelector('dialog[open]')&&!__setupTest.owner()?.pending&&!__setupTest.owner()?.moving&&document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
 const kept=async(hash,how)=>{assert.equal(await page.evaluate(()=>location.hash),hash,how+': the address');assert.equal(await frame.inputValue(),'draft frame',how+': the draft');assert(await page.evaluate(()=>!!__setupTest.guard()),how+': still unsaved');};
 const asks=async how=>{await page.waitForSelector('dialog.kit-sheet[open]');await page.waitForTimeout(150);assert.equal(await page.locator('dialog[open]').count(),1,how+' asks exactly once');};
 await frame.fill('draft frame');
 await page.evaluate(()=>{location.hash='measure/setup/rules';});await page.waitForFunction(()=>location.hash==='#measure/setup/rules'&&document.activeElement?.dataset.action==='edit-rules');await calm();
 await kept('#measure/setup/rules','the rules focus');
 await openSheet(session);assert.equal(await page.locator('dialog[open]').count(),1,'editing the rules never asks about the field draft');await typeWindow(session,9);await submit(session);await closed(page);await showsWindow(page,9);await free(session,'rules saved beside a draft');await kept('#measure/setup/rules','after saving the rules');
 await page.evaluate(()=>{location.hash='device/display';});await asks('a hash change to another page');await sheet(page).locator('button[type=button]').click();await calm();await kept('#measure/setup/rules','Stay after the hash change');
 await page.goBack();await page.waitForFunction(()=>location.hash==='#measure/setup');await calm();assert.equal(await page.locator('dialog[open]').count(),0,'Back inside the page never asks');await kept('#measure/setup','Back inside the page');
 await page.goBack();await asks('Back out of the page');await sheet(page).locator('button[type=button]').click();await calm();await kept('#measure/setup','Stay after Back');
 await page.evaluate(()=>{location.hash='device/display';});await asks('leaving again');await submit(session);await page.waitForFunction(()=>location.hash==='#device/display'&&!document.querySelector('.field-setup-layout')&&document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
 assert.equal(state.puts.length,0,'discarding sends no field setup');assert.deepEqual(puts(session).map(body=>body.quality_window_samples),[9],'only the rules were written');await quiet(session,'rules focus with a draft');
}finally{await session.close();}}

// The method write waits for its token while the page is left (left, or left and opened again): nothing is sent and
// nothing is said; a card drawn meanwhile is locked until the write has settled and then shows the unchanged device
// value; the next choice is written once. (A redraw of the same page keeps the write: commandsSurviveARedraw.)
async function methodWriteAfterLeave(browser,html,fixture){for(const how of ['leave','return']){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 const chosen=()=>page.locator('.measurement-choice [aria-checked="true"]').getAttribute('data-method'),lockedTiles=()=>page.locator('.measurement-choice button:disabled').count();
 assert.equal(await chosen(),'5');const token=net.gate(SESSION,'GET',{hold:true});await page.locator('[data-method="10"]').click();await token.arrived;assert.equal(await lockedTiles(),4,how+': locked while the write waits for its token');
 await feedback(page);await leave(session);if(how==='return')await visit(session);
 if(how!=='leave'){assert.equal(await lockedTiles(),4,how+': a card drawn meanwhile is locked');assert.deepEqual(await audits.auditDisabledReason(session.page,PAGE+' *'),[],how+': the locked tiles show why');}
 token.release();if(how!=='leave')await page.waitForFunction(()=>!document.querySelector('.measurement-choice button:disabled'));await page.waitForTimeout(400);
 assert.equal(net.sent(GATE,'PUT').length,0,how+': no PUT after the page instance ended');assert.deepEqual(await feedback(page),[],how+': a write that was never sent is silent');assert.equal(state.samples,5);
 if(how==='leave')await visit(session);assert.equal(await chosen(),'5',how+': the device value stays selected');assert.equal(await lockedTiles(),0,how+': the tiles are free');
 await page.locator('[data-method="10"]').click();await page.waitForFunction(()=>document.querySelector('[data-method="10"]')?.getAttribute('aria-checked')==='true');
 assert.deepEqual(net.sent(GATE,'PUT').map(entry=>JSON.parse(entry.body)),[{samples:10}],how+': the next choice is written once');assert.equal(state.samples,10);await quiet(session,'method write, '+how);
}finally{await session.close();}}}

// From 900 px two columns of equal height (method and rules | antenna and frame); below that one column in reading order.
async function twoEqualColumns(browser,html,fixture){for(const language of ['en','de'])for(const width of [320,390,899,900,1280]){const session=await open(browser,html,fixture,{language,width}),{page}=session;try{
 const layout=await page.evaluate(()=>{const box=node=>{const rect=node.getBoundingClientRect();return{top:rect.top,bottom:rect.bottom,left:rect.left,right:rect.right,height:rect.height,width:rect.width};},root=document.querySelector('.field-setup-layout');
  return{children:[...root.children].map(node=>node.className),columns:[...root.querySelectorAll(':scope>.setup-column')].map(node=>({box:box(node),cards:[...node.children].map(card=>({name:card.dataset.card,box:box(card),shown:card.checkVisibility()&&card.getBoundingClientRect().height>0}))})),intro:box(root.querySelector('.field-setup-intro')),rules:getComputedStyle(root.querySelector('.setup-rules')).gridTemplateColumns.split(' ').length,overflow:document.documentElement.scrollWidth-innerWidth};});
 const label=language+' '+width,[left,right]=layout.columns;
 assert.deepEqual(layout.children,['field-setup-intro','setup-column','setup-column'],label+' intro and two columns');assert.deepEqual(layout.columns.map(column=>column.cards.map(card=>card.name)),[['method','gate'],['field-setup']],label+' reading order');
 assert(layout.columns.every(column=>column.cards.length&&column.cards.every(card=>card.shown)),label+' no empty column');assert(layout.overflow<=0,label+' no overflow');assert(layout.intro.bottom<=left.box.top,label+' the introduction comes first');
 if(width>=900){assert(Math.abs(left.box.top-right.box.top)<=1&&Math.abs(left.box.height-right.box.height)<=1,label+' two columns of equal height');assert(right.box.left>=left.box.right,label+' side by side');assert(Math.abs(left.box.width-right.box.width)<=1,label+' equal widths');
  assert(Math.abs(left.cards.at(-1).box.bottom-right.cards.at(-1).box.bottom)<=1,label+' the last cards end on one line');assert(layout.intro.width>=left.box.width+right.box.width,label+' the introduction spans both columns');assert.equal(layout.rules,4,label+' rules in two value pairs per row');}
 else{assert(right.box.top>=left.box.bottom,label+' one column: the field setup follows the rules');assert(left.cards[1].box.top>=left.cards[0].box.bottom,label+' the rules follow the method');assert.equal(layout.rules,2,label+' one value pair per row');}
 for(const [name,findings]of Object.entries({targets:await audits.auditTargets(page),contrast:await audits.auditContrast(page,'.field-setup-layout *,#shell-action-bar *'),nonText:await audits.auditNonText(page,'.field-setup-layout *,#shell-action-bar *'),cues:await audits.auditStateCueText(page),font:await audits.auditMinFontSize(page,{scope:'.field-setup-layout *'})}))assert.deepEqual(findings,[],label+' '+name);
 await quiet(session,label);
}finally{await session.close();}}}

const cases={commandsSurviveARedraw,olderRefreshFailsLate,cardEndsOnALaterRead,twoEqualColumns,methodWriteAfterLeave,rulesOnThePage,rulesFocusKeepsTheDraft,rulesResetThenEdit,rulesEditThenReset,rulesSheetAsksOnBack,rulesSaveAfterLeave,rulesSaveBeforeSendAfterLeave,resetBeforeSendAfterLeave,rulesRemountDuringCommand,foreignRefreshFails,foreignRefreshAborted,rulesLockReleasedOnFailure};
async function main(browser,html,fixture,names=Object.keys(cases)){for(const name of names){await cases[name](browser,html,fixture);console.log('setup-rules='+name);}await rulesSheetAsksOnBack(browser,html,fixture,true);console.log('setup-rules=rulesSheetAsksOnBack fallback');await rulesFocusKeepsTheDraft(browser,html,fixture,true);console.log('setup-rules=rulesFocusKeepsTheDraft fallback');await rulesResetThenEdit(browser,html,fixture,'de');console.log('setup-rules=rulesResetThenEdit de');}
module.exports={main,cases,network,open,visit,ROUTE,EDIT,RESET};
