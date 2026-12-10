// SPDX-License-Identifier: AGPL-3.0-only
// Delayed HTTP snapshots must not overwrite a newer live authority already observed.
const assert=require('assert');
const {fixture}=require('./ntrip-recovery');

async function run(browser){
 const cases=[
  {missingFence:true,remaining:60},{missingFence:true,remaining:0},
  {remaining:60},{remaining:0},{sameLoad:true,remaining:60},
  {older:true,missingFence:true,remaining:60},{newBoot:true,remaining:60},
  {newerEdit:true,remaining:60}
 ];
 for(const options of cases){
  let release,reached,armed=false;
  const hold=new Promise(resolve=>release=resolve),captured=new Promise(resolve=>reached=resolve);
  const f=await fixture(browser,{...options,trial:!options.newerEdit,onLive:async({state})=>{
   if(armed&&state.liveAfterWrite===2){reached();await hold;}
  }});
  try{
   await f.save();armed=true;f.state.liveAfterWrite=0;
   if(options.newerEdit)await f.page.locator('[name=ntrip_pass]').fill('synthetic-later');
   f.state.live.network.ntrip_trial=options.newerEdit?null:{state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null};
   f.state.live.network.msm_age_sec=0;await f.publish();
   if(options.missingFence)await f.page.locator('.ntrip-progress>button').click();
   await captured;
   const before=await f.snap();
   f.state.config.ntrip_revision='12345678:2';f.state.config.ntrip_host='newer.synthetic.invalid';
   f.state.config.staging.revision='12345678-3';f.state.rawSecret='synthetic-other';
   if(!options.older&&!options.sameLoad)f.state.live.network.ntrip_config_loads=12;
   if(options.newBoot)f.state.live.system.boot_id='87654321';
   f.state.live.network.ntrip_trial={state:'running',remaining_sec:options.remaining,previous_label:'SYNTH',reason:null};
   f.state.live.network.msm_age_sec=null;await f.publish();
   assert((await f.snap()).disabled,'new running authority locks before HTTP settlement');
   release();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);
   const after=await f.snap();
   assert(after.disabled&&after.bar.every(Boolean),'older HTTP cannot unlock running/zero trial');
   assert.equal(after.baseline,before.baseline,'older HTTP cannot replace the saved baseline');
   assert.equal(after.secret,options.newerEdit?'synthetic-later':'synthetic-transient');
   assert.equal(after.dirty,'true');assert(!/Accepted:/.test(after.progress));
   assert.equal(f.state.writes.length,1,'no replay');
  }finally{release();await f.finish();}
 }
 // New objects, advancing ages, and unrelated telemetry are not competing authority.
 for(const missingFence of [false,true]){
  let release,reached,armed=false;
  const hold=new Promise(resolve=>release=resolve),captured=new Promise(resolve=>reached=resolve);
  const f=await fixture(browser,{trial:true,missingFence,onLive:async({state})=>{
   if(armed&&state.liveAfterWrite===2){reached();await hold;}
  }});
  try{
   await f.save();armed=true;f.state.liveAfterWrite=0;
   f.state.live.network.ntrip_trial={state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null};
   f.state.live.network.msm_age_sec=0;await f.publish();
   if(missingFence)await f.page.locator('.ntrip-progress>button').click();
   await captured;
   for(let index=1;index<=5;index++){
    f.state.live.system.uptime_sec=100+index;f.state.live.network.msm_age_sec=index;
    f.state.live.network.reconnects=index;await f.publish();
   }
   release();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);
   const after=await f.snap();assert(!after.disabled&&after.bar.every(value=>!value));
   assert.equal(after.baseline,f.state.config.ntrip_host);
   assert.equal(after.secret,missingFence?'synthetic-transient':'');
   assert.equal(after.dirty,missingFence?'true':'false');
   assert.equal(/Accepted:/.test(after.progress),!missingFence);
   assert.equal(f.state.writes.length,1);
  }finally{release();await f.finish();}
 }
 // A same-source proof arriving during an older HTTP snapshot triggers one fresh read,
 // rather than poisoning the accepted revision as a permanent source conflict.
 {
  let release,reached;
  const hold=new Promise(resolve=>release=resolve),captured=new Promise(resolve=>reached=resolve);
  const f=await fixture(browser,{onLive:async({state})=>{if(state.liveAfterWrite===2){reached();await hold;}}});
  try{
   await f.save(false);await captured;
   f.state.live.network.msm_age_sec=0;await f.publish();release();
   await f.page.waitForFunction(()=>document.querySelector('.ntrip-progress').textContent.includes('Accepted:'));
   const after=await f.snap();assert.equal(after.secret,'');assert.equal(after.dirty,'false');
   assert.equal(f.state.liveAfterWrite,4,'one new bounded verification for new proof');assert.equal(f.state.writes.length,1);
  }finally{release();await f.finish();}
 }
 {
  const f=await fixture(browser,{immediate:true});try{
   await f.save();await f.page.waitForFunction(()=>!document.querySelector('.ntrip-progress>button').disabled);
   const requests=[f.state.reads,f.state.liveReads];
   const quiet=await f.page.evaluate(async()=>{
    const root=document.querySelector('.configuration-layout'),bar=document.querySelector('#shell-action-bar'),records=[];
    const observer=new MutationObserver(changes=>records.push(...changes));for(const node of [root,bar])observer.observe(node,{subtree:true,attributes:true,childList:true,characterData:true});
    const live=review70.store.state.live;for(let index=0;index<20;index++)review70.publish(live);
    await Promise.resolve();observer.disconnect();return{mutations:records.length,sameBar:bar===document.querySelector('#shell-action-bar')};
   });
   assert.deepEqual(quiet,{mutations:0,sameBar:true});assert.deepEqual([f.state.reads,f.state.liveReads],requests);
  }finally{await f.finish();}
 }
 console.log('ntrip-live-authority=ok');
}
module.exports={run};
