// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),{createMockBoard}=require('./mock-board');
// Deterministic barriers surround the real guard and real mount; settlement is the
// actual language listener's render promise, never a guessed browser delay.
const HOOK=`
const displayFocusTest={pending:[],gate:null,after:null,originalGuard:fieldSetupBeforeRoute,originalMount:VIEW_MOUNTS.device,originalLanguage:displayLanguageRender};
fieldSetupBeforeRoute=async function(){if(displayFocusTest.gate){const gate=displayFocusTest.gate;displayFocusTest.gate=null;const accepted=await gate.promise;if(!accepted)return false;}return displayFocusTest.originalGuard();};
VIEW_MOUNTS.device=async function(route,signal){await displayFocusTest.originalMount(route,signal);if(displayFocusTest.after){const after=displayFocusTest.after;displayFocusTest.after=null;await after.promise;}};
displayLanguageRender=function(){const promise=displayFocusTest.originalLanguage();displayFocusTest.pending.push(promise);return promise;};
globalThis.__displayFocus={
 hold(where='gate'){let resolve;const promise=new Promise(r=>resolve=r);displayFocusTest[where]={promise,resolve};this.release=resolve;},
 settle:()=>Promise.all(displayFocusTest.pending),
 abort:()=>activeController.abort(),
 render:()=>renderRoute(),
 throwing:()=>renderRoute(0,()=>{throw Error('synthetic focus handoff');}),
 clean:()=>displayLanguageFocusCancel===null,
};
`;
async function main(browser,html){
 for(const fallback of [false,true]){
  const context=await browser.newContext(),page=await context.newPage(),mock=createMockBoard({html}),errors=[];
  if(fallback)await context.addInitScript(()=>Object.defineProperty(window,'navigation',{value:undefined,configurable:true}));
  page.on('pageerror',error=>errors.push(error.message));
  await context.route('http://local.test/**',route=>new URL(route.request().url()).pathname==='/app.js'?route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')}):mock.fixture(route));
  const selected=()=>page.locator('[data-card=language] [aria-checked=true]');
  let visit=0;
  const open=async()=>{await page.goto('http://local.test/?focuscase='+(++visit)+'#device/display');await page.waitForSelector('.device-page[data-ready="true"]');await selected().focus();};
  const start=async(where='gate')=>{await page.evaluate(where=>{__displayFocus.hold(where);RtkI18n.setLanguage(RtkI18n.getLanguage()==='en'?'de':'en');},where);};
  const release=async(accepted=true)=>page.evaluate(async accepted=>{__displayFocus.release(accepted);await __displayFocus.settle();},accepted);
  const noRadio=async()=>assert.equal(await page.evaluate(()=>document.activeElement.matches('[data-card=language] [role=radio]')),false);
  try{
   await open();assert.equal(await page.evaluate(()=>!!globalThis.navigation),!fallback);
   // The device page mounts with two reads, so the handoff settles after the language has changed.
   await page.keyboard.press('Home');await page.waitForFunction(()=>RtkI18n.getLanguage()==='de');await page.evaluate(()=>__displayFocus.settle());assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('aria-checked')),'true');
   await page.keyboard.press('ArrowRight');await page.waitForFunction(()=>RtkI18n.getLanguage()==='en');await page.evaluate(()=>__displayFocus.settle());assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('aria-checked')),'true');
   await start();await release();assert.equal(await page.evaluate(()=>document.activeElement.getAttribute('aria-checked')),'true','accepted guard restores successor');

   await open();await start();await release(false);assert(await selected().evaluate(node=>node===document.activeElement),'denial retains original radio');assert(await page.evaluate(()=>__displayFocus.clean()));
   await page.evaluate(()=>__displayFocus.render());await noRadio();

   await open();await start();await page.evaluate(()=>__displayFocus.abort());await release();await noRadio();assert(await page.evaluate(()=>__displayFocus.clean()));

   await open();await start();await page.locator('#live-state').focus();await release();assert.equal(await page.evaluate(()=>document.activeElement.id),'live-state','intervening focus remains owned by user');

   await open();await start();await page.evaluate(()=>document.activeElement.blur());await release();await noRadio();

   await open();await start('after');await page.waitForFunction(()=>document.querySelector('.settings-layout')&&document.activeElement===document.body);
   await page.locator('#live-state').focus();await release();assert.equal(await page.evaluate(()=>document.activeElement.id),'live-state','late focus is not stolen at completion');

   await open();await start('after');await page.waitForFunction(()=>document.activeElement===document.body);await page.evaluate(()=>__displayFocus.abort());await release();await noRadio();

   await open();await start();await page.evaluate(()=>location.hash='projects');await page.waitForSelector('.project-list');await release();await noRadio();assert.equal(new URL(page.url()).hash,'#projects');

   await open();await start();await page.evaluate(()=>{location.hash='projects';location.hash='device/display';});await release();await noRadio();
   // Another section of the same page is another entry: the handoff ends there as well.
   await open();await start();await page.evaluate(()=>{location.hash='device/status';});await release();await noRadio();assert.equal(new URL(page.url()).hash,'#device/status');

   await open();await start();await page.evaluate(()=>RtkI18n.setLanguage(RtkI18n.getLanguage()==='en'?'de':'en'));await page.waitForFunction(()=>document.activeElement.getAttribute('aria-checked')==='true');await release();await noRadio();assert(await page.evaluate(()=>__displayFocus.clean()),'superseded completion leaves no listener owner');

   await open();await page.evaluate(async()=>{RtkI18n.setLanguage('de');RtkI18n.setLanguage('en');await __displayFocus.settle();});await noRadio();assert(await page.evaluate(()=>__displayFocus.clean()),'two concurrent replacements cannot inherit each other');

   await open();await page.evaluate(()=>__displayFocus.throwing());await page.waitForSelector('.settings-layout');assert.equal(await page.locator('#app-main').getAttribute('aria-busy'),'false','throwing optional hook cannot block mount');

   // Real dirty-editor cancellation: a language render never focuses foreign content.
   await page.goto('http://local.test/#measure/setup');await page.locator('[name=reference_frame]').fill('focus draft');
   await page.locator('#view-back').click();await page.waitForSelector('dialog.kit-sheet[open]');
   await page.evaluate(async()=>{RtkI18n.setLanguage('de');await __displayFocus.settle();});
   assert.equal(await page.locator('[name=reference_frame]').inputValue(),'focus draft');assert.equal(await page.locator('[data-card=language]').count(),0);
   await page.locator('dialog button[type=button]').click();await page.waitForFunction(()=>!document.querySelector('dialog[open]'));
   assert.equal(await page.locator('[name=reference_frame]').inputValue(),'focus draft');
   assert(await page.evaluate(()=>__displayFocus.clean()));assert.deepEqual(errors,[]);
   console.log('display-language-focus-'+(fallback?'fallback':'navigation')+'=ok');
  }finally{mock.releaseLive();await context.close();}
 }
}
module.exports={main};
