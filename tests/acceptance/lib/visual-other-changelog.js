// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),contract=require('./visual-other-contract');
// #118 E4: the notes open inline at the firmware row of the device page; there is no version read of their own.
const HOOK='globalThis.changelogVisual={blocks:changelogBlocks};';
const NOTES='[data-section="status"] [data-changelog]';
function states(){return ['current','history','loading','notes-error'].map(name=>{
 const state={name:'changelog.'+name,route:'device',allowBusy:name==='loading',ready:'.device-page[data-ready="true"]',landmarks:['[data-changelog]','.changelog-notes'],fixture:mock=>{
  const c=contract.control(mock,{heldRequests:[],requests:[],notes:fs.readFileSync('changelog.txt','utf8')});mock.status.system.version='ESP-RTK V17.0.0-rc1';
  const original=mock.fixture;mock.fixture=async route=>{const url=new URL(route.request().url());
   if(name==='loading'&&url.pathname==='/')return original(new Proxy(route,{get(target,key){if(key==='fulfill')return options=>{const versions=[...String(options.body).matchAll(/data-asset-version="([^"]+)"/g)];assert.equal(versions.length,1,'actual app document asset version');c.version=versions[0][1];assert.equal(c.heldRequests.length,0,'one document and one owned notes operation');c.heldRequests=[require('./visual').createHeldRequest(c.owner,{method:'GET',path:'/changelog.txt?v='+encodeURIComponent(c.version),count:1})];return target.fulfill(options);};const value=Reflect.get(target,key);return typeof value==='function'?value.bind(target):value;}}));
   if(url.pathname==='/app.js'){const source=fs.readFileSync('app.js','utf8');return route.fulfill({contentType:'application/javascript',body:contract.unique(source,'addEventListener("hashchange",()=>renderRoute());',HOOK+'addEventListener("hashchange",()=>renderRoute());')});}
   if(url.pathname==='/changelog.txt'){c.requests.push(url.search);if(name==='loading')return c.heldRequests[0].capture(route);return route.fulfill({status:name==='notes-error'?503:200,contentType:'text/plain; charset=utf-8',body:name==='notes-error'?'Unavailable':c.notes});}return original(route);};return contract.bindOwner(c);
 },prepare:async(page,variant,c)=>{
  await page.waitForSelector('.device-page[data-ready="true"]');assert.equal(c.requests.length,0,'the device page does not prefetch Changes');
  if(name==='loading'){assert.equal(c.version,await page.locator('body').getAttribute('data-asset-version'));assert.equal(c.heldRequests.length,1);}
  await page.locator(NOTES+' > summary').click();
  if(name==='loading'){await c.heldRequests[0].arrived;await page.waitForSelector(NOTES+' .changelog-notes [role=status]');}
  else if(name==='notes-error')await page.waitForSelector(NOTES+' [data-notice="changelog-unavailable"] button');
  else{await page.locator(NOTES+' .changelog-notes > details').first().waitFor();if(name==='history'){await page.locator(NOTES+' .changelog-notes > details').last().locator(':scope > summary').click();await page.waitForSelector(NOTES+' .changelog-notes > details:last-of-type[open]');}}
  await page.waitForFunction(()=>document.querySelector('#app-main').getAttribute('aria-busy')==='false');
 },assertState:async(page,variant,c)=>{
  await contract.prove(page,state,c);assert.equal(c.requests.length,1);assert.equal(new URLSearchParams(c.requests[0]).get('v'),await page.locator('body').getAttribute('data-asset-version'));
  assert.equal(await page.locator(NOTES+'[open]').count(),1);
  if(name==='loading'){assert.equal(await page.locator(NOTES+' .changelog-notes > details').count(),0);assert.match(await page.locator(NOTES+' .changelog-notes').innerText(),new RegExp(await page.evaluate(()=>RtkI18n.t('changelog.loading'))));}
  else if(name==='notes-error'){await contract.visible(page,[NOTES+' [data-notice="changelog-unavailable"] button']);assert.equal(await page.locator(NOTES+' .changelog-notes > details').count(),0);}
  else{const parsed=await page.evaluate(text=>changelogVisual.blocks(text),c.notes),releases=page.locator(NOTES+' .changelog-notes > details');assert.equal(await releases.count(),parsed.releases.length);if(name==='history')assert.equal(await releases.last().getAttribute('open'),'');assert.match(await page.locator(NOTES+' .changelog-notes > .kit-callout').innerText(),/V17.0.0-rc1/);}
 }};return state;
});}
module.exports={states};
