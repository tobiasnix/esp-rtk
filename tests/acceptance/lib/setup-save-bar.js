// SPDX-License-Identifier: AGPL-3.0-only
// #115 T2.1: the field setup save bar appears only while the editor has changes, with a change count and
// "Discard changes"; the ordinary save and the frame adoption write under the editor owner (W0): a write whose
// owner ended before it was sent sends nothing and says nothing, an answer after the page was left draws no bar.
const assert=require('assert'),audits=require('./audits'),{open,visit}=require('./setup-rule-commands');
const FIELD='/api/field-setup',SESSION='/api/session',BAR='#shell-action-bar',SAVE='[data-action="save-field-setup"]',DISCARD='[data-action="discard-field-setup"]',ADOPT='[data-action="adopt-frame"]';
const NAMES=['antenna_height_m','reference_frame','reference_frame_epoch'],input=(page,name)=>page.locator('[data-card="field-setup"] [name="'+name+'"]');
const countText=(words,count)=>words[count===1?'setup.change':'setup.changes'].replace('{count}',count);
// What the shell bar shows: nothing, or Discard and Save with the visible count line of Save.
const bar=page=>page.evaluate(([selector,save,discard])=>{const node=document.querySelector(selector),button=node.querySelector(save),sub=button&&[...button.querySelectorAll('small')].find(small=>!small.classList.contains('kit-reason')&&!small.hidden);return{children:node.children.length,save:!!button,discard:!!node.querySelector(discard),count:sub?sub.textContent:null,saveDisabled:button?button.disabled:null};},[BAR,SAVE,DISCARD]);
const noBar=async(page,message)=>{await page.waitForFunction(selector=>document.querySelector(selector).children.length===0,BAR);assert.equal(await page.locator(SAVE).count(),0,message+': no Save in the document');};
const counted=async(session,count,message)=>{const {page,words}=session;if(!count)return noBar(page,message);await page.waitForFunction(([save,text])=>document.querySelector(save)?.textContent.includes(text),[SAVE,countText(words,count)]);const shown=await bar(page);assert.deepEqual([shown.save,shown.discard,shown.count],[true,true,countText(words,count)],message+': Discard and Save with the count');};
const feedback=page=>page.evaluate(()=>window.__feedback.splice(0));
const quiet=async(session,message)=>{assert.equal(await session.page.evaluate(()=>window.__rejections),0,message+': no unhandled rejection');assert.deepEqual(session.errors,[],message+': no page error');};
// Counts every moment the shell bar had children, from now on.
const watchBar=page=>page.evaluate(selector=>{window.__barSeen=0;new MutationObserver(()=>{if(document.querySelector(selector).children.length)window.__barSeen++;}).observe(document.querySelector(selector),{childList:true});},BAR);
// Leaving with changes asks once; "discard" leaves, "stay" keeps the page.
async function leaveAnswering(session,answer='discard'){const {page}=session;await page.evaluate(()=>{location.hash='device';});await page.waitForSelector('dialog.kit-sheet[open]');await page.locator(answer==='discard'?'dialog button[type="submit"]':'dialog button[type="button"]').click();if(answer==='discard')await page.waitForSelector('.device-overview');else await page.waitForFunction(()=>!document.querySelector('dialog[open]')&&!__setupTest.owner()?.pending&&location.hash==='#measure/setup');}
const leaveClean=session=>visit(session,'device','.device-overview');
const reported=()=>({state:'new',reference_frame:'Reported synthetic frame',reference_frame_epoch:'2020.0',anchor:'global'});
async function withSuggestion(session){session.state.suggestion=reported();session.publish();await leaveClean(session);await visit(session);await session.page.waitForSelector(ADOPT);}

async function barOnlyOnChange(browser,html,fixture){for(const language of ['en','de']){const session=await open(browser,html,fixture,{language}),{page,state,net}=session;try{
 await noBar(page,'clean page');assert.equal(await page.evaluate(()=>__setupTest.guard()),null);
 await input(page,'antenna_height_m').fill('1.5');await counted(session,1,'one change');
 await page.locator(DISCARD).click();await noBar(page,'discarded');assert.equal(await input(page,'antenna_height_m').inputValue(),'2','Discard restores the saved value');
 assert.equal(await page.evaluate(()=>document.activeElement?.dataset.slot),'saved','the focus leaves the vanished bar for the saved line (T2.2)');assert.equal(net.sent(FIELD,'PUT').length,0,'Discard sends nothing');assert.equal(await page.evaluate(()=>__setupTest.guard()),null,'nothing left to ask');
 await input(page,'reference_frame').fill('Typed synthetic frame');await counted(session,1,'typed again');
 const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(SAVE).click();await put.arrived;
 for(const selector of [SAVE,DISCARD])assert(await page.locator(selector).isDisabled(),selector+' is disabled while the save runs');
 assert.deepEqual(await audits.auditDisabledReason(page,BAR+' *'),[],'the disabled bar shows why');assert((await page.locator(BAR).innerText()).includes(session.words['setup.saving']),'the reason is the running save');
 await page.evaluate(selector=>document.querySelector(selector).click(),DISCARD);assert.equal(await input(page,'reference_frame').inputValue(),'Typed synthetic frame','a click on the disabled Discard changes nothing');
 put.release();await noBar(page,'saved');assert.equal(state.values.reference_frame,'Typed synthetic frame');assert.equal(net.sent(FIELD,'PUT').length,1);await quiet(session,'bar only on change '+language);
}finally{await session.close();}}}

async function barAnswerBeforeLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{
 await input(page,'antenna_height_m').fill('1.6');await counted(session,1,'changed');await feedback(page);
 const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(SAVE).click();await put.arrived;put.release();
 await noBar(page,'answered on the page');assert.equal(await page.evaluate(()=>document.activeElement?.dataset.slot),'saved','the focus returns to the saved line (T2.2)');
 assert.deepEqual(await feedback(page),[session.words['ui.field_setup_saved']],'one success');assert.equal(await page.evaluate(()=>__setupTest.guard()),null);await quiet(session,'answer before leave');
}finally{await session.close();}}

async function barAnswerAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 await input(page,'antenna_height_m').fill('1.6');await counted(session,1,'changed');
 const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(SAVE).click();await put.arrived;await leaveAnswering(session);
 const before=await page.locator(BAR).innerHTML();await feedback(page);put.release();await page.waitForFunction(()=>window.__feedback.length>0);await page.waitForTimeout(300);
 assert.equal(await page.locator(BAR).innerHTML(),before,'the answer draws nothing into the bar of the other page');assert.equal(await page.locator(SAVE+','+DISCARD).count(),0,'no Save or Discard');
 assert.deepEqual(await feedback(page),[session.words['ui.field_setup_saved']],'exactly one message');assert.equal(state.values.antenna_height_m,1.6);
 await visit(session);await noBar(page,'the new page is clean');assert.equal(await input(page,'antenna_height_m').inputValue(),'1.6');await quiet(session,'answer after leave');
}finally{await session.close();}}

async function saveBeforeSendAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{
 await input(page,'antenna_height_m').fill('1.6');await counted(session,1,'changed');
 const token=net.gate(SESSION,'GET',{hold:true});await page.locator(SAVE).click();await token.arrived;await leaveAnswering(session);
 await feedback(page);token.release();await page.waitForResponse(response=>new URL(response.url()).pathname===SESSION);await page.waitForTimeout(400);
 assert.equal(net.sent(FIELD,'PUT').length,0,'no PUT after the editor ended');assert.deepEqual(await feedback(page),[],'a write that was never sent is silent');assert.equal(state.values.antenna_height_m,2);
 await visit(session);await noBar(page,'back on the page');assert.equal(await input(page,'antenna_height_m').inputValue(),'2');await quiet(session,'save before send');
}finally{await session.close();}}

// counterAcrossTheEditor: refusals (409), a lost connection and a write deadline (TimeoutError) keep the bar and its count.
async function counterAcrossTheEditor(browser,html,fixture){const session=await open(browser,html,fixture),{page,state,net,mock}=session;try{
 const saved={antenna_height_m:'2',reference_frame:'',reference_frame_epoch:''},changed={antenna_height_m:'1.5',reference_frame:'Typed synthetic frame',reference_frame_epoch:'2015.0'};
 for(const name of NAMES){await input(page,name).fill(changed[name]);await counted(session,1,name+' alone');await input(page,name).fill(saved[name]);await counted(session,0,name+' typed back');}
 for(const [index,name] of NAMES.entries()){await input(page,name).fill(changed[name]);await counted(session,index+1,'changed '+(index+1));}
 for(const [index,name] of NAMES.entries()){await input(page,name).fill(saved[name]);await counted(session,2-index,'typed back '+(index+1));}
 await input(page,'antenna_height_m').fill('');await counted(session,1,'an emptied height is a change');await input(page,'antenna_height_m').fill('2');await counted(session,0,'restored');
 await input(page,'antenna_height_m').fill('1.80');await counted(session,1,'1.80');await page.locator(SAVE).click();await noBar(page,'the device answers 1.8');assert.equal(await input(page,'antenna_height_m').inputValue(),'1.8','the field shows the answer');
 for(const failure of [409,'network']){state.failure=failure;await input(page,'antenna_height_m').fill('1.7');await counted(session,1,failure+' before');await page.locator(SAVE).click();
  await page.waitForFunction(selector=>{const node=document.querySelector(selector);return node&&!node.disabled&&!node.hasAttribute('aria-busy');},SAVE);await counted(session,1,failure+': the bar stays with its count');assert.equal(await page.locator(SAVE).isDisabled(),false,failure+': Save is free');state.failure=null;}
 // R-253 (3): a real TimeoutError of the 15 s write deadline on the page clock; the held PUT is answered only afterwards.
 {const put=net.gate(FIELD,'PUT',{hold:true,status:503});await counted(session,1,'timeout before');await feedback(page);await page.clock.install();await page.clock.pauseAt(new Date());
  await page.locator(SAVE).evaluate(node=>node.click());await put.arrived;await page.clock.runFor(15100);await page.clock.resume();
  await page.waitForFunction(selector=>{const node=document.querySelector(selector);return node&&!node.disabled&&!node.hasAttribute('aria-busy');},SAVE);put.release();
  await page.waitForFunction(()=>window.__feedback.length>0);assert.deepEqual(await feedback(page),['Request timed out. Please try again.'],'timeout: the deadline is reported once');
  await counted(session,1,'timeout: the bar stays with its count');assert.equal(await page.locator(SAVE).isDisabled(),false,'timeout: Save is free');}
 await input(page,'reference_frame').fill('Typed synthetic frame');await counted(session,2,'two before a redraw');
 await page.evaluate(()=>document.dispatchEvent(new Event('rtk-language-change')));await page.waitForSelector('.field-setup-layout');await counted(session,2,'a redraw keeps the count');
 await leaveAnswering(session,'stay');await counted(session,2,'Stay keeps the count');
 state.values.antenna_height_m=2.5;state.values.reference_frame_epoch='2030.0';session.publish();await page.waitForFunction(()=>__setupTest.live()?.measurement_defaults?.reference_frame_epoch==='2030.0',null,{timeout:15000});
 await counted(session,2,'a foreign packet does not rebase the count');await input(page,'reference_frame_epoch').fill('2015.0');await counted(session,3,'typing after the packet counts against the own base');
 state.values.reference_frame='Foreign synthetic frame';session.publish();await page.waitForFunction(()=>__setupTest.live()?.measurement_defaults?.reference_frame==='Foreign synthetic frame',null,{timeout:15000});await counted(session,3,'a packet after typing changes nothing');
 const puts=net.sent(FIELD,'PUT').length;await page.evaluate(()=>{location.hash='device';});await page.waitForSelector('dialog.kit-sheet[open]');assert.equal(await page.locator('dialog.kit-sheet[open]').count(),1,'exactly one leave question');await page.locator('dialog button[type="submit"]').click();await page.waitForSelector('.device-overview');
 assert.equal(await page.locator('dialog[open]').count(),0,'no second question');assert.equal(net.sent(FIELD,'PUT').length,puts,'leaving sends nothing');void mock;await quiet(session,'counter');
}finally{await session.close();}}

async function adoptionNeverShowsAnEmptyBar(browser,html,fixture){
 for(const how of ['held','free']){const session=await open(browser,html,fixture),{page,net}=session;try{await withSuggestion(session);await watchBar(page);
  const put=net.gate(FIELD,'PUT',{hold:how==='held'});await page.locator(ADOPT).click();await put.arrived;if(how==='held'){assert.equal((await bar(page)).children,0,'no bar while the clean adoption runs');put.release();}
  await page.waitForFunction(()=>document.querySelector('[name="reference_frame"]')?.value==='Reported synthetic frame');await page.waitForTimeout(200);
  assert.equal(await page.evaluate(()=>window.__barSeen),0,how+': the bar never had children');await noBar(page,how+' adopted');await quiet(session,'clean adoption '+how);
 }finally{await session.close();}}
 {const session=await open(browser,html,fixture),{page,net}=session;try{await withSuggestion(session);await input(page,'antenna_height_m').fill('1.6');await counted(session,1,'height changed');
  const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(ADOPT).click();await put.arrived;assert(await page.locator(SAVE).isDisabled(),'Save is disabled during the adoption');
  assert.deepEqual(await audits.auditDisabledReason(page,BAR+' *'),[],'with a visible reason');assert((await page.locator(BAR).innerText()).includes(session.words['setup.saving']));
  put.release();await page.waitForFunction(()=>document.querySelector('[name="reference_frame"]')?.value==='Reported synthetic frame');await counted(session,1,'the height is still the one change');await quiet(session,'changed adoption');
 }finally{await session.close();}}
 for(const dirty of [false,true]){const session=await open(browser,html,fixture),{page,net}=session;try{await withSuggestion(session);await watchBar(page);if(dirty){await input(page,'antenna_height_m').fill('1.6');await counted(session,1,'changed');}
  await feedback(page);const refusal=net.gate(FIELD,'PUT',{status:500});await page.locator(ADOPT).click();await refusal.arrived;await page.waitForFunction(()=>window.__feedback.length>0);await page.waitForFunction(selector=>!document.querySelector(selector)?.disabled,ADOPT);
  if(dirty)await counted(session,1,'refused, changed: the bar stays');else{await noBar(page,'refused, clean');assert.equal(await page.evaluate(()=>window.__barSeen),0,'refused, clean: never a bar');}
  assert.equal((await feedback(page)).length,1,'one message');await quiet(session,'refused adoption');
 }finally{await session.close();}}
}

// B: the answer arrives after the page was left and drawn anew; the new card is not touched and no bar appears.
async function adoptAfterLeaveWritesNoBar(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{await withSuggestion(session);
 const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(ADOPT).click();await put.arrived;await leaveClean(session);await visit(session);await watchBar(page);
 const before=await page.evaluate(()=>[...document.querySelectorAll('[data-card="field-setup"] input[name]')].map(node=>node.value));await feedback(page);
 put.release();await page.waitForResponse(response=>new URL(response.url()).pathname==='/api/field-setup'&&response.request().method()==='PUT');await page.waitForTimeout(300);
 assert.equal(await page.evaluate(()=>window.__barSeen),0,'no bar from the old adoption');await noBar(page,'new card');assert.deepEqual(await page.evaluate(()=>[...document.querySelectorAll('[data-card="field-setup"] input[name]')].map(node=>node.value)),before,'the new card keeps its values');
 assert.deepEqual(await feedback(page),[],'the ended adoption says nothing');await quiet(session,'adopt after leave');
}finally{await session.close();}}

// C (N6): the editor owner ends while the adoption waits for its token: nothing is sent, nothing is shown or stored.
async function adoptBeforeSendAfterLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{await withSuggestion(session);
 const token=net.gate(SESSION,'GET',{hold:true});await page.locator(ADOPT).click();await token.arrived;await leaveClean(session);await watchBar(page);await feedback(page);
 token.release();await page.waitForResponse(response=>new URL(response.url()).pathname===SESSION);await page.waitForTimeout(400);
 assert.equal(net.sent(FIELD,'PUT').length,0,'no PUT');assert.deepEqual(await feedback(page),[],'no message');assert.equal(await page.evaluate(()=>window.__barSeen),0,'no bar');
 assert.equal(await page.evaluate(()=>__setupTest.live().measurement_defaults.reference_frame),'','nothing stored in the live copy');assert.equal(state.values.reference_frame,'');await quiet(session,'adopt before send');
}finally{await session.close();}}

// D: the PUT is sent, then the page is left: the answer draws nothing and says nothing.
async function adoptSentThenLeave(browser,html,fixture){const session=await open(browser,html,fixture),{page,net,state}=session;try{await withSuggestion(session);
 const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(ADOPT).click();await put.arrived;await leaveClean(session);await watchBar(page);await feedback(page);
 put.release();await page.waitForResponse(response=>new URL(response.url()).pathname==='/api/field-setup'&&response.request().method()==='PUT');await page.waitForTimeout(300);
 assert.equal(net.sent(FIELD,'PUT').length,1,'the sent write was not cancelled');assert.equal(state.values.reference_frame,'Reported synthetic frame');assert.equal(await page.evaluate(()=>window.__barSeen),0,'no bar');assert.deepEqual(await feedback(page),[],'no message');await quiet(session,'adopt sent then leave');
}finally{await session.close();}}

// E: a redraw while the adoption waits for its token keeps the editor: one PUT, the new card shows the adopted frame.
async function adoptRemountWhileEditorLives(browser,html,fixture){const session=await open(browser,html,fixture),{page,net}=session;try{await withSuggestion(session);
 const token=net.gate(SESSION,'GET',{hold:true});await page.locator(ADOPT).click();await token.arrived;await page.evaluate(()=>document.dispatchEvent(new Event('rtk-language-change')));await watchBar(page);
 await page.waitForFunction(()=>!document.querySelector('.field-setup-layout'));assert(await page.evaluate(()=>!!__setupTest.owner()?.pendingWrite),'the redraw waits for the write of the living editor');
 token.release();await page.waitForFunction(()=>document.querySelector('[name="reference_frame"]')?.value==='Reported synthetic frame');await page.waitForTimeout(300);
 assert.equal(net.sent(FIELD,'PUT').length,1,'exactly one PUT');assert.equal(await page.evaluate(()=>window.__barSeen),0,'no bar');await noBar(page,'adopted after the redraw');await quiet(session,'adopt across a redraw');
}finally{await session.close();}}

const cases={barOnlyOnChange,barAnswerBeforeLeave,barAnswerAfterLeave,saveBeforeSendAfterLeave,counterAcrossTheEditor,adoptionNeverShowsAnEmptyBar,adoptAfterLeaveWritesNoBar,adoptBeforeSendAfterLeave,adoptSentThenLeave,adoptRemountWhileEditorLives};
async function main(browser,html,fixture,names=Object.keys(cases)){for(const name of names){await cases[name](browser,html,fixture);console.log('setup-save-bar='+name);}}
module.exports={main,cases,helpers:{input,bar,counted,noBar,quiet,feedback,countText,BAR,SAVE,DISCARD,FIELD}};
