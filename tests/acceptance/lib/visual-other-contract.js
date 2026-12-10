// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert');
function unique(source,anchor,replacement){assert.equal(source.split(anchor).length-1,1,'unique real-controller hook: '+anchor);return source.replace(anchor,replacement);}
async function slots(page){
 const marks=await page.evaluate(()=>(()=>{const selectors=['#app-main','#live-state','#shell-action-bar','#shell-capture','#feedback-dock','#overlay-root','#header-end','.app-header'];if(!window.__visualOtherSlots)window.__visualOtherSlots=selectors.map(selector=>document.querySelector(selector));return selectors.map((selector,index)=>{const node=document.querySelector(selector);return {selector,count:document.querySelectorAll(selector).length,connected:!!node?.isConnected&&window.__visualOtherSlots[index]===node};});})());
 assert(marks.every(mark=>mark.count===1&&mark.connected),'protected shell slots retained');
}
async function visible(page,selectors){for(const selector of selectors)assert(await page.locator(selector).first().isVisible(),'visible '+selector);}
function control(mock,extra={}){return {owner:{mock},mock,...extra};}
function bindOwner(c){
 const original=c.mock.fixture;
 c.mock.fixture=route=>{
  if(new URL(route.request().url()).pathname!=='/app.js')return original(route);
  const proxy=new Proxy(route,{get(target,key){if(key==='fulfill')return options=>{
   assert.equal(typeof options.body,'string','real bundled app source required');
   let source=unique(options.body,'stateMark.hidden=true;start.dataset.exportAction="start";','stateMark.hidden=true;start.dataset.exportAction="start";node.__visualOtherExportState=()=>({phase,fileSize:file?.size??null,fileFormat:node.dataset.fileFormat??null,runActive:!!run,signalAborted:signal.aborted,disposed});');
   source=unique(source,'let received=0,lastData=startedAt,reader=null,outcome=null,failure=null,streamed=false;','let received=0,lastData=startedAt,reader=null,outcome=null,failure=null,streamed=false;node.__visualOtherExportTransfer=()=>({received,streamed,aborted:controller.signal.aborted,owner:current,format:spec.format});');options={...options,body:unique(source,'addEventListener("hashchange",()=>renderRoute());','globalThis.__visualOtherOwner={controller:()=>activeController,path:()=>currentRoute().path,retire:()=>{const owner=activeController;owner.abort();clearInterval(pollTimer);liveSource.stop();return owner.signal.aborted;}};addEventListener("hashchange",()=>renderRoute());')};
   options={...options,body:require("./visual-native-certificate").transform(c,options.body)};
   return target.fulfill(options);
  };const value=Reflect.get(target,key);return typeof value==='function'?value.bind(target):value;}});return original(proxy);
 };if(!c.cleanup)c.cleanup=async page=>{if(await page.locator('#app-main').count())await retire(page);};return c;
}
async function exportState(page){return page.locator('.export-flow').evaluate(node=>{const state=node.__visualOtherExportState(),transfer=node.__visualOtherExportTransfer?.();if(transfer){if(!window.__visualOtherExportRun)window.__visualOtherExportRun=transfer.owner;if(window.__visualOtherExportRun!==transfer.owner)throw Error('export operation owner changed during capture');}return {...state,received:transfer?.received??null,streamed:transfer?.streamed??false,aborted:transfer?.aborted??false,format:transfer?.format??node.dataset.export};});}
async function retire(page){assert(await page.evaluate(()=>__visualOtherOwner.retire()),'real route owner retired before context disposal');}
async function prove(page,state,owned){assert(owned?.owner?.mock===owned.mock,'case owns exactly the supplied mock');if(state.document!=='login')await slots(page);await visible(page,state.landmarks||[]);if(state.document!=='login'){
 assert.equal(await page.evaluate(()=>location.hash),'#'+state.route);
 assert(await page.evaluate(()=>{const current=__visualOtherOwner.controller();if(!window.__visualOtherCaptureOwner)window.__visualOtherCaptureOwner=current;return current===window.__visualOtherCaptureOwner&&!current.signal.aborted;}),'current real route owner remains live and unchanged');
 }}
module.exports={unique,slots,visible,control,bindOwner,retire,exportState,prove};
