// SPDX-License-Identifier: AGPL-3.0-only
// Descriptor adapters only: expose real controllers; never replace application rendering.
const assert=require('assert');
const HOOK=`globalThis.__visualMeasure={
 stopInput:()=>{liveSource.stop();clearInterval(pollTimer);++requestSerial;},
 retire:()=>{liveSource.stop();clearInterval(pollTimer);++requestSerial;activeController?.abort();if(fieldSetupOwner)fieldSetupClose(fieldSetupOwner);},
 live:()=>store.state.live,freshness:()=>liveView(livePollIntervalMs(MEASURE_ROUTE)),
 publish:acceptLive,translate:localText,steps:()=>whyNotSteps(store.state.live,liveView(livePollIntervalMs(MEASURE_ROUTE))),
 never:()=>{liveSource.stop();clearInterval(pollTimer);++requestSerial;store.state.live=null;liveAt=null;liveSince=performance.now()-12000;measureLastFix=null;measureLastAt=null;updateStatus({});},
 progressView:(payload,error,options)=>{const owner=new AbortController(),cancel=ui.button('secondary',{label:localText('Cancel measurement'),signal:owner.signal});const view=measurementProgressView({signal:owner.signal,cancel});const dialog=ui.sheet({title:tr('measure.point','Measure point'),className:'measurement-sheet measuring-sheet',signal:owner.signal,submit:null,content:view.node,actions:[cancel]});view.update(payload,options||{});if(error)view.fail(error);dialog.addEventListener('close',()=>{view.dispose();owner.abort();},{once:true});return true;}
};\n`;
function expose(mock){
 const original=mock.fixture;
 mock.fixture=route=>{
  if(new URL(route.request().url()).pathname!=='/app.js')return original(route);
  return original(new Proxy(route,{get(target,key){
   if(key==='fulfill')return options=>{const body=String(options.body),tail='})();\n';assert(body.endsWith(tail),'native app closure tail for visual controller hook');return target.fulfill({...options,body:body.slice(0,-tail.length)+HOOK+tail});};
   const value=Reflect.get(target,key);return typeof value==='function'?value.bind(target):value;
  }}));
 };
 return mock;
}
const stopInput=page=>page.evaluate(()=>__visualMeasure.stopInput());
const cleanup=page=>page.evaluate(()=>__visualMeasure?.retire());
async function text(page,key,values){return page.evaluate(({key,values})=>RtkI18n.t(key,values),{key,values});}
const local=(page,value)=>page.evaluate(value=>__visualMeasure.translate(value),value);
async function visible(page,selector){assert(await page.locator(selector).evaluateAll(nodes=>nodes.some(node=>node.checkVisibility()&&node.getBoundingClientRect().width>0)),'visible '+selector);}
async function contains(page,selector,key,values){const expected=await text(page,key,values);assert.notEqual(expected,key,'known translation '+key);assert((await page.locator(selector).innerText()).includes(expected),selector+' contains '+key);return expected;}
async function protectedSlots(page){
 const slots=await page.evaluate(()=>['.readiness-hero','#shell-action-bar','#shell-capture','#feedback-dock'].flatMap(selector=>[...document.querySelectorAll(selector)].filter(n=>n.checkVisibility()&&n.getBoundingClientRect().width).map(n=>({selector,text:n.innerText,box:n.getBoundingClientRect().toJSON()}))));
 assert(slots.length,'real protected slots present');return slots;
}
function coverage(issue,screens,behavior,extra={}){return{issue,screens,behavior,referenceEligible:false,...extra};}
module.exports={expose,stopInput,cleanup,text,local,visible,contains,protectedSlots,coverage};
