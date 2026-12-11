// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),{createMockBoard}=require('./lib/mock-board'),audits=require('./lib/audits'),visual=require('./lib/visual');
const visualStates=[],pendingVisualStates=[{name:'display.http',route:'device/display',ready:'.settings-layout',landmarks:['.settings-layout'],fixture:()=>{}},{name:'maintenance.scope',route:'device/maintenance',ready:'.maintenance-layout',landmarks:['.maintenance-layout'],fixture:()=>{}}];
require("./lib/visual-other-seeds").strengthen(pendingVisualStates,require("./lib/visual-other-seeds").display);
pendingVisualStates.push(...require("./lib/visual-other-display").states(),...require("./lib/visual-other-maintenance").states("maintenance"));
async function main(){const {chromium}=require('playwright'),browser=await chromium.launch({headless:true});try{await display(browser);await require('./lib/display-language-focus').main(browser,fs.readFileSync(process.env.RTK_APP_HTML,'utf8'));}finally{await browser.close();}console.log('display-maintenance=ok');console.log('display=ok');}
// #118 task 1.3: display is a section of the device page: one container, two rows, four short theme options on one line.
async function display(browser){
 const html=fs.readFileSync(process.env.RTK_APP_HTML,'utf8'),READY='.device-page[data-ready="true"]';
 for(const [secure,supported] of [[false,true],[true,false],[true,true]]){
  const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),mock=createMockBoard({html}),errors=[],paths=[];
  page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));
  await context.addInitScript(({secure,supported})=>{localStorage.setItem('rtk-keep-awake','true');Object.defineProperty(window,'isSecureContext',{value:secure});window.wakeRequests=0;window.wakeReleases=0;window.wakeHold=null;Object.defineProperty(navigator,'wakeLock',{value:supported?{request:async()=>{wakeRequests++;if(window.wakeHold)await window.wakeHold;const lock=new EventTarget();lock.release=async()=>{wakeReleases++;lock.dispatchEvent(new Event('release'));};return lock;}}:undefined});},{secure,supported});
  await page.route('**/*',route=>{assert.equal(new URL(route.request().url()).origin,'http://local.test');paths.push(new URL(route.request().url()).pathname);return mock.fixture(route);});
  const text=key=>page.evaluate(key=>RtkI18n.t(key),key),section=page.locator('[data-section="display"]');
  try{await page.goto('http://local.test/#device/display');await page.waitForSelector(READY);await page.waitForSelector('.settings-layout');
   assert.equal(await page.getByRole('switch').count(),secure&&supported?1:0);assert.equal(await page.evaluate(()=>wakeRequests),secure&&supported?1:0);assert(!paths.some(path=>['/api/access','/api/label','/api/ntrip/sourcetable'].includes(path)),'the display section reads nothing of its own');
   // One sentence for the browser scope and the wake lock, per context and language.
   for(const language of ['en','de']){await page.evaluate(language=>RtkI18n.setLanguage(language),language);await page.waitForSelector(READY);
    assert.deepEqual(await section.locator('.display-note').allInnerTexts(),[await text(!secure?'display.scope_http':supported?'display.scope':'display.scope_unsupported')+' '+await text('display.method_hint')],language+' scope sentence');
    assert.equal(await section.locator('.kit-callout').count(),0);}
   await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.waitForSelector(READY);
   // Geometry (R-S15-05): one container, two rows; the four theme options share one line at every width in both languages.
   assert.deepEqual(await page.evaluate(()=>{const body=document.querySelector('[data-section="display"] .settings-layout');return[body.querySelectorAll(':scope > .kit-card').length,[...body.querySelectorAll(':scope > .kit-card > .display-row')].map(row=>[row.dataset.card,row.querySelectorAll('.kit-segmented').length])];}),[1,[['language',1],['display',1]]]);
   assert.equal(await page.locator('video').count(),0);assert.equal(await page.locator('[data-card=display] [role=radio]').count(),4);
   if(!secure)for(const language of ['en','de'])for(const width of [320,390,1280]){await page.setViewportSize({width,height:900});await page.evaluate(language=>RtkI18n.setLanguage(language),language);await page.waitForSelector(READY);
    const line=await page.locator('[data-card=display] [role=radio]').evaluateAll(nodes=>nodes.map(node=>{const r=node.getBoundingClientRect(),words=document.createRange();words.selectNodeContents(node.children[1]);return[Math.round(r.top),r.height>=47.5,node.scrollWidth<=node.clientWidth+1&&words.getClientRects().length===1];}));
    assert.deepEqual(line,[0,1,2,3].map(()=>[line[0][0],true,true]),`four theme options on one line, no broken word, at ${width} ${language}`);
    assert.deepEqual(await page.locator('[data-card=display] [role=radio]').allInnerTexts(),[await text('display.theme_auto'),await text('ui.theme_light'),await text('ui.theme_dark'),await text('display.theme_contrast')]);}
   await page.setViewportSize({width:390,height:900});await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.waitForSelector(READY);
   const theme=page.locator('.theme-choice');await theme.locator('[aria-checked=true]').focus();await page.keyboard.press('End');assert.equal(await page.evaluate(()=>RtkI18n.getTheme()),'high-contrast');await page.reload();await page.waitForSelector(READY);assert.equal(await page.evaluate(()=>RtkI18n.getTheme()),'high-contrast');
   // P3 A: language switch on device/display keeps the radio focused and visible (hash with and without the focus).
   const focusedRadio=()=>page.evaluate(()=>{const node=document.activeElement,r=node.getBoundingClientRect(),header=document.querySelector('.app-header').getBoundingClientRect();return[node.matches('[data-card="language"] [role="radio"]'),node.getAttribute('aria-checked'),r.top>=header.bottom-1&&r.bottom<=innerHeight+1];});
   await page.locator('[data-card=language] [aria-checked=true]').focus();await page.keyboard.press('Home');await page.waitForFunction(()=>RtkI18n.getLanguage()==='de');await page.waitForFunction(()=>document.activeElement.matches('[data-card="language"] [role="radio"]')&&document.querySelector('.device-page').dataset.ready==='true');
   assert.deepEqual(await focusedRadio(),[true,'true',true],'device/display: radio focused and visible');await page.keyboard.press('ArrowRight');await page.waitForFunction(()=>RtkI18n.getLanguage()==='en');await page.waitForFunction(()=>document.activeElement.matches('[data-card="language"] [role="radio"]')&&document.querySelector('.device-page').dataset.ready==='true');assert.deepEqual(await focusedRadio(),[true,'true',true]);
   await page.setViewportSize({width:390,height:500});await page.goto('http://local.test/?plain=1#device');await page.waitForSelector(READY);
   // Without scroll anchoring (as in browsers that have none) the sections filling above would push the radio out of view.
   await page.addStyleTag({content:'*{overflow-anchor:none!important}'});await page.locator('[data-card=language] [aria-checked=true]').focus();await page.keyboard.press('Home');await page.waitForFunction(()=>RtkI18n.getLanguage()==='de');await page.waitForFunction(()=>document.activeElement.matches('[data-card="language"] [role="radio"]')&&document.querySelector('.device-page').dataset.ready==='true');
   assert.deepEqual(await focusedRadio(),[true,'true',true],'device: radio focused and scrolled into view');assert.equal(await page.evaluate(()=>location.hash),'#device');await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.setViewportSize({width:390,height:900});await page.goto('http://local.test/#device/display');await page.waitForSelector(READY);
   if(secure&&supported){const before=await page.evaluate(()=>wakeReleases);await page.getByRole('switch').click();await page.waitForFunction(n=>wakeReleases>n,before);assert.equal(await page.evaluate(()=>localStorage.getItem('rtk-keep-awake')),'false');
    // P36 A: switch on requests one lock.
    const calls=await page.evaluate(()=>wakeRequests);await page.getByRole('switch').click();await page.waitForFunction(n=>wakeRequests===n+1,calls);assert.equal(await page.evaluate(()=>localStorage.getItem('rtk-keep-awake')),'true');
    await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));});await page.waitForFunction(n=>wakeReleases>n,before+1);await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'));});await page.waitForFunction(n=>wakeRequests===n+2,calls);await page.waitForSelector(READY);
    // P36 B: leave while the lock request is pending: no page write, the lock follows keepAwake.
    await page.getByRole('switch').click();await page.waitForFunction(()=>localStorage.getItem('rtk-keep-awake')==='false');
    const pending=await page.evaluate(()=>{window.wakeHold=new Promise(resolve=>{window.wakeGo=resolve;});window.__old=document.querySelector('.device-page');window.__writes=0;new MutationObserver(records=>{window.__writes+=records.length;}).observe(window.__old,{subtree:true,childList:true,attributes:true,characterData:true});return[wakeRequests,wakeReleases];});
    await page.getByRole('switch').click();await page.waitForFunction(n=>wakeRequests===n+1,pending[0]);await page.evaluate(()=>{location.hash='projects';});await page.waitForSelector('.project-list');
    // Leaving itself takes back what the access section revealed; only what the late lock answer does afterwards counts.
    await page.evaluate(()=>new Promise(requestAnimationFrame));await page.evaluate(()=>{window.__writes=0;window.wakeHold=null;window.wakeGo();});await page.waitForTimeout(100);
    assert.deepEqual(await page.evaluate(()=>[window.__writes,wakeReleases,localStorage.getItem('rtk-keep-awake'),window.__old.isConnected]),[0,pending[1],'true',false],'late lock answer: no write into the ended page, the lock is kept');
    await page.evaluate(()=>{location.hash='device/display';});await page.waitForSelector(READY);assert.equal(await page.getByRole('switch').getAttribute('aria-checked'),'true');}
   if(!secure){for(const {width,theme,language} of visual.matrix()){await page.setViewportSize({width,height:900});await page.evaluate(([t,l])=>{RtkI18n.setTheme(t);RtkI18n.setLanguage(l);},[theme,language]);await page.waitForSelector(READY);audits.assertLayout(await audits.layoutAudit(page),`display ${width}/${theme}/${language}`);if(process.env.RTK_CAPTURE_DIR&&width===390&&language==='de')await page.screenshot({path:process.env.RTK_CAPTURE_DIR+'/display-'+theme+'.png',fullPage:true});assert.deepEqual(await audits.auditTargets(page),[]);assert.deepEqual(await audits.auditContrast(page,'main *'),[]);}await page.setViewportSize({width:844,height:390});assert.deepEqual(await audits.auditFocus(page,3),[]);}
   assert.deepEqual(errors,[]);
  }finally{await context.close();}
 }
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});module.exports={main,visualStates,pendingVisualStates};
