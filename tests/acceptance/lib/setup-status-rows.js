// SPDX-License-Identifier: AGPL-3.0-only
// #115 T2.2: the field setup card ends in two status rows that never claim something unknown. The saved line says
// "Saved · for new measurements" while the bar is hidden (the phrase is visible exactly once, R-S05-06) and "changed on
// the device from elsewhere" when the live copy holds other device values than the editor's own base; the device's own
// answer to a save is no foreign change, in either order of the live packets (N5). The correction row names the
// correction source only from a live view (R-S05-07): late or offline views say "last known", unknown states "unknown";
// a route end (offline, hidden page) leaves it held (N4); it leads to the NTRIP connection.
const assert=require('assert'),{open,visit}=require('./setup-rule-commands'),{helpers}=require('./setup-save-bar');
const {input,counted,noBar,quiet,countText,SAVE,DISCARD,FIELD}=helpers;
const ROW='[data-slot="correction"]',SAVED='[data-slot="saved"]',LIVE='/api/ui/live',LINK='/#device/connections/edit/ntrip';
// What the correction row shows: the state of its status and the word next to it.
const rowState=page=>page.evaluate(selector=>{const status=document.querySelector(selector)?.querySelector('.kit-row-status');return status?{state:status.dataset.state,text:status.children[1].textContent}:null;},ROW);
const row=async(page,state,text,message)=>{await page.waitForFunction(([selector,state,text])=>{const status=document.querySelector(selector)?.querySelector('.kit-row-status');return status&&status.dataset.state===state&&status.children[1].textContent===text;},[ROW,state,text],{timeout:8000}).catch(()=>{});assert.deepEqual(await rowState(page),{state,text},message);};
// What the saved line shows: visible or not, its mark and its text.
const savedState=page=>page.evaluate(selector=>{const line=document.querySelector(selector);return line?{shown:line.checkVisibility(),state:line.querySelector('[data-state-mark]').dataset.state,text:line.textContent}:null;},SAVED);
const saved=async(session,state,key,message)=>{const {page,words}=session,text=words[key];await page.waitForFunction(([selector,state,text])=>{const line=document.querySelector(selector);return line&&line.checkVisibility()&&line.querySelector('[data-state-mark]').dataset.state===state&&line.textContent===text;},[SAVED,state,text],{timeout:8000}).catch(()=>{});assert.deepEqual(await savedState(page),{shown:true,state,text},message);};
const held=(words,key)=>words['setup.correction_held'].replace('{state}',words[key]);
// A live packet of the mock device, delivered now; the network view stays with the device for the next polls.
const feed=(session,network)=>{const live=session.mock.live;if(network!==undefined)live.network=network;return session.page.evaluate(packet=>__setupTest.feed(packet),{...live,current_fix:{...live.current_fix}});};
// Visible leaf nodes that show a text, and how often the scope phrase is visible on the page.
const visible=(page,text)=>page.evaluate(text=>[...document.querySelectorAll('body *')].filter(node=>node.textContent.includes(text)&&![...node.children].some(child=>child.textContent.includes(text))&&node.checkVisibility()).length,text);
const phraseCount=(page,phrase)=>page.evaluate(phrase=>document.body.innerText.toLowerCase().split(phrase).length-1,phrase);

async function newMeasurementsOnce(browser,html,fixture){for(const language of ['en','de']){const session=await open(browser,html,fixture,{language}),{page,words}=session;try{
 const phrase=words['ui.new_measurements_only'].toLowerCase().replace(/^(for|f\u00fcr) /,'');
 await saved(session,'ok','setup.saved_line','clean '+language);
 assert.deepEqual([await visible(page,words['setup.saved_line']),await visible(page,countText(words,1)),await phraseCount(page,phrase)],[1,0,1],language+' clean: the saved line alone says it');
 await input(page,'antenna_height_m').fill('1.5');await counted(session,1,'changed '+language);
 assert.deepEqual([await visible(page,words['setup.saved_line']),await visible(page,countText(words,1)),await phraseCount(page,phrase)],[0,1,1],language+' changed: the bar alone says it');
 assert.equal((await savedState(page)).shown,false,'the saved line hides while the bar shows');await quiet(session,'new measurements once '+language);
}finally{await session.close();}}}

async function correctionRow(browser,html,fixture){for(const language of ['en','de']){const session=await open(browser,html,fixture,{language}),{page,words}=session;try{
 const steps=[[{ntrip_state:'connecting'},'busy','setup.correction_connecting'],[{ntrip_state:'streaming'},'ok','setup.correction_ok'],
  [{ntrip_state:'backoff',last_ntrip_error_code:'connect_failed'},'fail','ui.cause_failed_short'],[{ntrip_state:'waiting_wifi'},'warn','ui.cause_waiting_wifi_short'],[{ntrip_state:'mystery'},'na','setup.correction_unknown']];
 for(const [network,state,key] of steps){await feed(session,network);await row(page,state,words[key],language+' '+network.ntrip_state);}
 assert.equal(await page.locator('a[href="'+LINK+'"]').count(),1,'one link to the NTRIP connection');assert.equal(await page.locator('[data-card="field-setup"] a[href="/#device/connections/edit"]').count(),0,'the old configuration link is gone');
 assert.equal(await page.locator(ROW+' .kit-row-status>:last-child').evaluate(node=>getComputedStyle(node).fontSize),'14px',language+': the state text has the 14 px body size (R-258)');
 assert((await page.locator(ROW).boundingBox()).height>=48,'the row is a 48 px target');assert((await page.locator(ROW).innerText()).includes(words['shell.connections_edit']),'the row names where it leads');
 await page.evaluate(()=>{location.hash='measure/setup/correction';});await page.waitForFunction(selector=>document.activeElement===document.querySelector(selector),ROW);
 await quiet(session,'correction row '+language);
}finally{await session.close();}}}

// A left page: the row of the old section is never painted again.
async function correctionRowAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,words}=session;try{
 await feed(session,{ntrip_state:'streaming'});await row(page,'ok',words['setup.correction_ok'],'live');
 await page.evaluate(selector=>{window.__oldRow=document.querySelector(selector);},ROW);await visit(session,'device','.device-overview');
 const before=await page.evaluate(()=>__oldRow.textContent);assert(!before.includes(words['setup.correction_ok'])||before.includes(held(words,'setup.correction_ok')),'the left row never stays connected');
 await feed(session,{ntrip_state:'backoff'});await page.waitForTimeout(1500);
 assert.equal(await page.evaluate(()=>__oldRow.textContent),before,'no paint after leaving');assert.equal(await page.locator(ROW).count(),0);await quiet(session,'correction row after leave');
}finally{await session.close();}}

// Batches of DOM writes into the row from now on (one terminal paint is one batch), and whether the row's paint still
// hears the live packets or the ticker.
const watchWrites=page=>page.evaluate(selector=>{const node=document.querySelector(selector);window.__rowWrites=0;window.__rowPaint=node.closest('[data-card="field-setup"]').setupCorrection;new MutationObserver(()=>{window.__rowWrites++;}).observe(node,{subtree:true,childList:true,attributes:true,characterData:true});},ROW);
const rowWrites=page=>page.evaluate(()=>({writes:__rowWrites,watching:__setupTest.watching(__rowPaint)}));
// A changed live packet that the mock device does not keep for its next polls.
const foreign=(session,network)=>session.page.evaluate(packet=>__setupTest.feed(packet),{...session.mock.live,network,current_fix:{...session.mock.live.current_fix}});

// P2-1 (R-258): pagehide ends the row's callbacks (live binding, ticker, deadline) after one terminal held paint, although
// the route lives on; neither ageing nor a changed packet writes into it afterwards.
async function correctionRowAfterPagehide(browser,html,fixture){const session=await open(browser,html,fixture),{page,words}=session;try{
 await feed(session,{ntrip_state:'streaming'});await row(page,'ok',words['setup.correction_ok'],'live');await watchWrites(page);
 await page.evaluate(()=>dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
 assert.deepEqual(await rowState(page),{state:'stale',text:held(words,'setup.correction_ok')},'pagehide leaves the row held');
 await page.waitForTimeout(1500);await foreign(session,{ntrip_state:'backoff',last_ntrip_error_code:'connect_failed'});await page.waitForTimeout(300);
 assert.deepEqual(await rowWrites(page),{writes:1,watching:false},'one terminal paint, then no callback and no write');
 assert.equal(await page.evaluate(()=>location.hash),'#measure/setup','the route itself lives on');await quiet(session,'correction row after pagehide');
}finally{await session.close();}}

// The row's paint as the card holds it now, the pending timers that call it and the pagehide listeners still alive
// (setTimeout and window listeners tracked from now on).
const trackTimers=page=>page.evaluate(()=>{const pending=window.__rowTimers=new Map(),set=window.setTimeout,clear=window.clearTimeout,listen=window.addEventListener,hides=window.__hides=[];window.addEventListener=function(type,fn,options){if(type==='pagehide')hides.push(options&&options.signal);return listen.apply(this,arguments);};window.setTimeout=(fn,ms,...rest)=>{const id=set(()=>{pending.delete(id);fn(...rest);},ms);pending.set(id,fn);return id;};window.clearTimeout=id=>{pending.delete(id);clear(id);};});
const rowTimers=page=>page.evaluate(selector=>{const paint=document.querySelector(selector).closest('[data-card="field-setup"]').setupCorrection;return{timers:[...__rowTimers.values()].filter(fn=>fn===paint).length,watching:__setupTest.watching(paint),watchers:__setupTest.watchers(),lives:__hides.filter(signal=>signal&&!signal.aborted).length};},ROW);
const pageshow=(page,persisted)=>page.evaluate(persisted=>dispatchEvent(new PageTransitionEvent('pageshow',{persisted})),persisted);

// R-260: a persisted pageshow (back-forward cache) re-attaches both rows while their route is still mounted: watchers
// and the deadline anew, one immediate paint from the live state; an ordinary pageshow attaches nothing, the cycles
// leave exactly one watcher set and one deadline timer, and after leaving the route nothing attaches.
async function correctionRowAfterPageshow(browser,html,fixture){const session=await open(browser,html,fixture),{page,words,state}=session;try{
 const ok={state:'ok',text:words['setup.correction_ok']},stale={state:'stale',text:held(words,'setup.correction_ok')};
 await feed(session,{ntrip_state:'streaming'});await row(page,ok.state,ok.text,'live');await trackTimers(page);const before=await rowTimers(page);assert.equal(before.watching,true,'attached');
 for(const cycle of [1,2,3]){await page.evaluate(()=>dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));assert.deepEqual(await rowState(page),stale,cycle+': pagehide holds the row');
  await pageshow(page,false);await feed(session);assert.equal((await rowTimers(page)).watching,false,cycle+': an ordinary pageshow attaches nothing');assert.deepEqual(await rowState(page),stale,cycle+': and paints nothing');
  await pageshow(page,true);assert.deepEqual(await rowState(page),ok,cycle+': a persisted pageshow paints the live state at once');assert.equal((await rowTimers(page)).watching,true,cycle+': and re-attaches the row');}
 await pageshow(page,true);await foreign(session,{ntrip_state:'backoff',last_ntrip_error_code:'connect_failed'});await row(page,'fail',words['ui.cause_failed_short'],'a fresh packet reaches the row');
 await feed(session,{ntrip_state:'streaming'});await row(page,ok.state,ok.text,'connected again');
 state.values.antenna_height_m=2.5;session.publish();await feed(session);await saved(session,'warn','setup.saved_differs','a foreign change reaches the saved row');
 assert.deepEqual(await rowTimers(page),{timers:1,watching:true,watchers:before.watchers,lives:1},'one deadline timer, one watcher set and one life after the cycles');
 await page.evaluate(selector=>{window.__oldRow=document.querySelector(selector);window.__oldWrites=0;new MutationObserver(()=>{window.__oldWrites++;}).observe(__oldRow,{subtree:true,childList:true,attributes:true,characterData:true});window.__oldPaint=__oldRow.closest('[data-card="field-setup"]').setupCorrection;},ROW);
 await visit(session,'device','.device-overview');await page.evaluate(()=>{window.__oldWrites=0;});await pageshow(page,true);await foreign(session,{ntrip_state:'backoff'});await page.waitForTimeout(300);
 assert.deepEqual(await page.evaluate(()=>({writes:__oldWrites,watching:__setupTest.watching(__oldPaint),timers:[...__rowTimers.values()].filter(fn=>fn===__oldPaint).length})),{writes:0,watching:false,timers:0},'after leaving the route a persisted pageshow attaches nothing');
 await quiet(session,'correction row after pageshow');
}finally{await session.close();}}

// N4: the offline handler and a hidden page end the route; the visible row is held at once, never "connected".
async function correctionRowOffline(browser,html,fixture){const session=await open(browser,html,fixture),{page,words}=session;try{
 const ok=words['setup.correction_ok'],stale={state:'stale',text:held(words,'setup.correction_ok')};
 for(const [end,resume] of [[()=>dispatchEvent(new Event('offline')),()=>dispatchEvent(new Event('online'))],
  [()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));},()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'));}]]){
  await feed(session,{ntrip_state:'streaming'});await row(page,'ok',ok,'live before the end');
  await page.evaluate(selector=>{window.__oldRow=document.querySelector(selector);},ROW);await watchWrites(page);await page.evaluate(end);
  assert.deepEqual(await rowState(page),stale,'the ended route leaves the row held without another packet');
  await page.waitForTimeout(1500);await foreign(session,{ntrip_state:'backoff'});await page.waitForTimeout(300);
  assert.deepEqual(await rowState(page),stale,'and nothing paints it again');assert.deepEqual(await rowWrites(page),{writes:1,watching:false},'exactly one terminal paint');
  await page.evaluate(resume);await page.waitForFunction(selector=>document.querySelector(selector)&&document.querySelector(selector)!==__oldRow,ROW);await feed(session);await row(page,'ok',ok,'a new mount shows a fresh row');}
 await quiet(session,'correction row offline');
}finally{await session.close();}}

// The held threshold of this route (5 s polls): 3 s + 3 s slack = 6 s without a packet. P2-2 (R-258): the row owns a
// deadline on that threshold, re-armed by every accepted packet, so "connected" never outlives it (page clock). R-260:
// the shared ticker was set up at boot on the real clock and reads the page clock, so one pulse could paint the held
// state in place of a missing deadline; the row is taken off the ticker here, and only packets and its deadline paint
// it (one real second before the last read lets a pulse fall in on every run).
async function correctionRowAges(browser,html,fixture){const session=await open(browser,html,fixture),{page,words,mock}=session;try{
 mock.holdPolls=new Promise(()=>{});await page.waitForTimeout(500);mock.live.network={ntrip_state:'streaming'};
 const ok={state:'ok',text:words['setup.correction_ok']},packet=()=>page.evaluate(packet=>__setupTest.feed(packet),{...mock.live,current_fix:{...mock.live.current_fix}});
 await page.clock.install();await page.clock.pauseAt(new Date());
 assert.equal(await page.evaluate(selector=>__setupTest.untick(document.querySelector(selector).closest('[data-card="field-setup"]').setupCorrection),ROW),true,'the row leaves the ticker');
 await packet();assert.deepEqual(await rowState(page),ok,'fresh');
 await page.clock.runFor(5900);assert.deepEqual(await rowState(page),ok,'5.9 s without a packet: still connected');
 await packet();await page.clock.runFor(5900);assert.deepEqual(await rowState(page),ok,'a packet at 5.9 s re-arms the deadline');
 await page.clock.runFor(600);await page.waitForTimeout(1100);assert.deepEqual(await rowState(page),{state:'stale',text:held(words,'setup.correction_ok')},'held 6.5 s after the last packet');
 await page.clock.resume();await quiet(session,'correction row ages');
}finally{await session.close();}}

async function foreignPacketThenEdit(browser,html,fixture){const session=await open(browser,html,fixture),{page,state}=session;try{
 await saved(session,'ok','setup.saved_line','clean');state.values.antenna_height_m=2.5;session.publish();await feed(session);
 await saved(session,'warn','setup.saved_differs','a foreign value');assert.equal(await input(page,'antenna_height_m').inputValue(),'2','the field keeps the own base');
 await input(page,'reference_frame').fill('Typed synthetic frame');await counted(session,1,'typing counts against the own base');assert.equal((await savedState(page)).shown,false);await quiet(session,'foreign then edit');
}finally{await session.close();}}

async function editThenForeignPacket(browser,html,fixture){const session=await open(browser,html,fixture),{page,state}=session;try{
 await input(page,'antenna_height_m').fill('1.5');await counted(session,1,'changed');state.values.antenna_height_m=2.5;session.publish();await feed(session);await page.waitForTimeout(300);
 await counted(session,1,'the packet changes no count');assert.equal(await input(page,'antenna_height_m').inputValue(),'1.5','the draft stays');assert.equal((await savedState(page)).shown,false);
 await page.locator(DISCARD).click();await noBar(page,'discarded');await saved(session,'warn','setup.saved_differs','after Discard the device values differ');await quiet(session,'edit then foreign');
}finally{await session.close();}}

// N5: the confirmed own save is no foreign change, whichever live packet comes first; only a foreign value is.
async function ownSaveIsNotForeign(browser,html,fixture){for(const order of ['old first','new first']){const session=await open(browser,html,fixture),{page,state,net}=session;try{
 const old=net.gate(LIVE,'GET',{early:true});await old.arrived;
 await input(page,'antenna_height_m').fill('2.4');await page.locator(SAVE).click();await noBar(page,order+': saved');assert.equal(state.values.antenna_height_m,2.4);
 await saved(session,'ok','setup.saved_line',order+': the own answer');
 const late=()=>{const answered=page.waitForResponse(response=>new URL(response.url()).pathname===LIVE);old.release();return answered;};
 if(order==='old first'){await late();await page.waitForTimeout(300);await saved(session,'ok','setup.saved_line','the old packet changes nothing');await feed(session);}
 else{await feed(session);await saved(session,'ok','setup.saved_line','the new packet agrees');await late();await page.waitForTimeout(300);}
 await saved(session,'ok','setup.saved_line',order+': still saved');assert.equal(await input(page,'antenna_height_m').inputValue(),'2.4');
 state.values.antenna_height_m=2.5;session.publish();await feed(session);await saved(session,'warn','setup.saved_differs',order+': a foreign value');await quiet(session,'own save '+order);
}finally{await session.close();}}}

// Every way out of a changed page asks exactly once; Stay keeps the values and the count. The correction row is one
// (desktop width: the sidebar holds the navigation and Sign out).
async function exitsAskOnce(browser,html,fixture){const session=await open(browser,html,fixture,{width:1280}),{page,net}=session;try{
 await input(page,'antenna_height_m').fill('1.5');await counted(session,1,'changed');
 const exits=[['Field',()=>page.locator('#desktop-nav a[data-route="measure"]').click()],['Projects',()=>page.locator('#desktop-nav a[data-route="projects"]').click()],['Device',()=>page.locator('#desktop-nav a[data-route="device"]').click()],
  ['view back',()=>page.locator('#view-back').click()],['browser back',()=>page.goBack()],['correction row',()=>page.locator(ROW).click()],['sign out',()=>page.locator('#sign-out').click()]];
 for(const [name,exit] of exits){await exit();await page.waitForSelector('dialog[open]');await page.waitForTimeout(200);assert.equal(await page.locator('dialog[open]').count(),1,name+': one question');
  await page.locator('dialog[open] button[type="button"]').click();
  await page.waitForFunction(()=>!document.querySelector('dialog[open]')&&location.hash==='#measure/setup'&&!__setupTest.owner()?.pending&&!__setupTest.owner()?.moving);
  assert.equal(await input(page,'antenna_height_m').inputValue(),'1.5',name+': Stay keeps the value');await counted(session,1,name+': Stay keeps the count');}
 await page.locator(ROW).click();await page.waitForSelector('dialog.kit-sheet[open]');await page.locator('dialog button[type="submit"]').click();await page.waitForFunction(link=>location.hash===link.slice(1),LINK);
 assert.equal(net.sent(FIELD,'PUT').length,0,'no exit writes');await quiet(session,'exits ask once');
}finally{await session.close();}}

const cases={newMeasurementsOnce,correctionRow,correctionRowAfterLeave,correctionRowAfterPagehide,correctionRowAfterPageshow,correctionRowOffline,correctionRowAges,foreignPacketThenEdit,editThenForeignPacket,ownSaveIsNotForeign,exitsAskOnce};
async function main(browser,html,fixture,names=Object.keys(cases)){for(const name of names){await cases[name](browser,html,fixture);console.log('setup-status-rows='+name);}}
module.exports={main,cases};
