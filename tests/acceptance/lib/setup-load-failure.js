// SPDX-License-Identifier: AGPL-3.0-only
// #115 T2.4 (R-S41-04, N7): a failed field setup read is one state form – "Not loaded", its real cause and one
// "Try again": an HTTP status names the error, a lost connection or the 8 s request deadline is "no answer", an
// answer that could not be decoded is "not readable" (never "no answer"); no save bar, a tap reads exactly once.
// R-S34-02 / review r1-7: the page in light, dark and high-contrast at 390 and 1280 px – clean, changed, changed with a
// frame suggestion, while a save is written, and after a failed read – passes the audits with at most one primary.
const assert=require('assert'),audits=require('./audits'),{open,visit,ROUTE}=require('./setup-rule-commands');
const FIELD='/api/field-setup',CARD='[data-card="field-setup"]',FORM=CARD+' [data-state-form]',BAR='#shell-action-bar',ADOPT='[data-action="adopt-frame"]';
const SCOPE='.field-setup-layout *,'+BAR+' *';
const leave=session=>visit(session,'device','.device-overview');
// What the failed card shows: its state forms, state word, cause, visible actions, and whether an editor or a bar exists.
const shown=page=>page.evaluate(([form,card,bar])=>{const forms=[...document.querySelectorAll(form)],first=forms[0],part=name=>first&&first.querySelector('[data-part="'+name+'"]').textContent;
 return{forms:forms.length,state:part('state'),cause:part('cause'),actions:first?[...first.querySelectorAll('button,a[href]')].filter(node=>node.checkVisibility()).length:0,inputs:document.querySelectorAll(card+' input').length,bar:document.querySelector(bar).children.length};},[FORM,CARD,BAR]);
// The next field setup GET of the page gets this answer; everything else reaches the mock device.
async function failedVisit(session,answer){const {page}=session;await leave(session);const handler=route=>route.request().method()==='GET'?answer(route):route.fallback();await page.route('**'+FIELD,handler);await visit(session);await page.unroute('**'+FIELD,handler);}
async function expectForm(session,cause,label){const {page,words}=session,got=await shown(page);
 assert.equal(got.forms,1,label+': exactly one state form');assert.deepEqual(await audits.auditStateForm(page,FORM),[],label+': state form audit');
 assert.equal(got.state,words['setup.load_failed'],label+': state word');assert.equal(got.cause,cause,label+': cause');assert.notEqual(got.cause,got.state,label+': the cause is not the state word');
 assert.deepEqual([got.actions,got.inputs,got.bar],[1,0,0],label+': one action, no editor, no save bar');}

async function loadFailedForm(browser,html,fixture){for(const language of ['en','de']){const session=await open(browser,html,fixture,{language}),{page,words,net}=session;try{
 const http=words['setup.cause_http'].replace('{status}','500');assert(http.includes('500'));
 await failedVisit(session,route=>route.fulfill({status:500,contentType:'application/json',body:JSON.stringify({error:'internal',message:'Synthetic failure'})}));await expectForm(session,http,language+' HTTP 500');
 await failedVisit(session,route=>route.abort('failed'));await expectForm(session,words['setup.cause_network'],language+' lost connection');
 await failedVisit(session,route=>route.fulfill({status:200,contentType:'application/json',body:'{"values":'}));await expectForm(session,words['setup.cause_unreadable'],language+' undecodable answer');
 // The 8 s request deadline on the page clock: the GET is held until the deadline has passed.
 await leave(session);let arrived=false,release;const held=new Promise(resolve=>{release=resolve;}),handler=async route=>{if(route.request().method()!=='GET')return route.fallback();arrived=true;await held;await route.abort('failed').catch(()=>{});};
 await page.route('**'+FIELD,handler);await page.clock.install();await page.clock.pauseAt(new Date());await page.evaluate(route=>{location.hash=route;},ROUTE);
 for(let step=0;step<200&&!arrived;step++)await page.clock.runFor(50);assert(arrived,language+': the read was sent');
 await page.clock.runFor(8100);await page.clock.resume();await page.waitForSelector(FORM);release();await page.unroute('**'+FIELD,handler);
 await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');await expectForm(session,words['setup.cause_network'],language+' deadline');
 // Try again reads the field setup exactly once and shows the editor.
 const since=net.log.length;await page.locator(FORM+' button').click();await page.waitForSelector(CARD+' input[name="reference_frame"]');await page.waitForTimeout(300);
 assert.equal(net.sent(FIELD,'GET',since).length,1,language+': Try again reads once');assert.equal((await shown(page)).forms,0,language+': the form is gone');
 assert.equal(await page.evaluate(()=>window.__rejections),0,language+': no unhandled rejection');assert.deepEqual(session.errors,[],language+': no page error');
}finally{await session.close();}}console.log('setup-load-failure=form');}

async function auditAll(session,label,{disabled=false}={}){const {page,language}=session;
 const found={targets:await audits.auditTargets(page),contrast:await audits.auditContrast(page,SCOPE),nonText:await audits.auditNonText(page,SCOPE),cueText:await audits.auditStateCueText(page),
  primary:await audits.auditSinglePrimary(page,'#app-main,#shell-bottom,'+BAR),locale:await audits.auditLocaleText(page,language,SCOPE),font:await audits.auditMinFontSize(page,{scope:SCOPE})};
 if(disabled)found.reason=await audits.auditDisabledReason(page,SCOPE);
 assert.deepEqual(found,Object.fromEntries(Object.keys(found).map(key=>[key,[]])),label+" "+JSON.stringify(found));}

// Named exemption deviceEpochExempt (R-258): the epoch the device reports is shown raw in the suggestion sentence, also
// in German ("2020.0") - an older defect of frameSuggestionBox, follow-up #124, not this unit. Exactly those characters
// of the sentence are taken out of the locale audit; the rest of the sentence is still audited.
const DEVICE_EPOCH='2020.0';
const deviceEpochExempt=page=>page.evaluate(epoch=>{const sentence=document.querySelector('[data-notice="frame-suggestion"] p:nth-of-type(2)'),text=sentence&&sentence.firstChild,at=text&&sentence.childNodes.length===1&&text.nodeType===3?text.data.indexOf(epoch):-1;
 if(at<0||text.data.indexOf(epoch,at+1)>=0)return 0;const raw=text.splitText(at),span=document.createElement('span');raw.splitText(epoch.length);span.dataset.localeExempt='device-epoch';raw.replaceWith(span);span.append(raw);return 1;},DEVICE_EPOCH);

async function themeAudits(browser,html,fixture){for(const theme of ['light','dark','high-contrast'])for(const width of [390,1280]){
 const language=width===390?'de':'en',label=theme+' '+width+' '+language,session=await open(browser,html,fixture,{language,width,theme}),{page,net,state}=session;try{
  assert.equal(await page.evaluate(()=>document.documentElement.dataset.theme||localStorage.getItem('rtk-theme')),theme,label+': theme');
  await auditAll(session,label+' clean');
  state.suggestion={state:'new',reference_frame:'Reported synthetic frame',reference_frame_epoch:DEVICE_EPOCH,anchor:'global'};session.publish();await leave(session);await visit(session);await page.waitForSelector(ADOPT);
  await page.locator(CARD+' [name="reference_frame"]').fill('Typed synthetic frame');await page.waitForSelector(BAR+' [data-action="save-field-setup"]');
  assert.equal(await page.locator(ADOPT).count(),1,label+': the suggestion stays');assert.equal(await deviceEpochExempt(page),1,label+': the device epoch is shown once');await auditAll(session,label+' changed with suggestion');
  await page.locator('[data-action="dismiss-frame"]').click();await page.waitForFunction(selector=>!document.querySelector(selector),ADOPT);await auditAll(session,label+' changed');
  const put=net.gate(FIELD,'PUT',{hold:true});await page.locator(BAR+' [data-action="save-field-setup"]').click();await put.arrived;
  await page.waitForFunction(()=>document.querySelector('[data-action="save-field-setup"]')?.disabled);await auditAll(session,label+' saving',{disabled:true});
  put.release();await page.waitForFunction(selector=>document.querySelector(selector).children.length===0,BAR);
  await failedVisit(session,route=>route.fulfill({status:500,contentType:'application/json',body:'{}'}));assert.equal((await shown(page)).forms,1,label+': failed');await auditAll(session,label+' load failed');
 }finally{await session.close();}}console.log('setup-load-failure=themes');}

const cases={loadFailedForm,themeAudits};
async function main(browser,html,fixture,names=Object.keys(cases)){for(const name of names)await cases[name](browser,html,fixture);}
module.exports={main,cases};
