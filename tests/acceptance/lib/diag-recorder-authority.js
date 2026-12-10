// SPDX-License-Identifier: AGPL-3.0-only
// Recorder reads have one owner through body completion; writes invalidate older polls; the session owner (#120 N13).
const assert=require('assert'),fs=require('fs'),{createMockBoard}=require('./mock-board');
async function run(browser){
 const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8')}),errors=[];
 let field={enabled:false,segments:2,stored_bytes:300,limit_bytes:1048576,samples_this_boot:7,dropped_events:0,dropped_nmea:0,dropped_rtcm_bytes:0,error:null},reads=0,writes=0,held=[],hold=false,failDelete=false;
 page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(10000);await page.clock.install();
 await page.route('**/*',async route=>{const path=new URL(route.request().url()).pathname;assert.equal(new URL(route.request().url()).origin,'http://local.test');
  if(path==='/api/field-diagnostics'){
   if(route.request().method()==='POST'){writes++;const action=route.request().postDataJSON().action;
    if(action==='delete'&&failDelete){field={...field,segments:1,stored_bytes:100,error:'delete_failed'};return route.fulfill({status:503,contentType:'application/json',body:'{"error":"diagnostics_storage_error"}'});}
    if(action==='start')field={...field,enabled:true};if(action==='stop')field={...field,enabled:false};
    return route.fulfill({contentType:'application/json',body:JSON.stringify(field)});
   }
   reads++;const snapshot={...field};if(hold)await new Promise(resolve=>held.push(resolve));return route.fulfill({contentType:'application/json',body:JSON.stringify(snapshot)}).catch(()=>{});
  }
  return mock.fixture(route);
 });
 const {leaveDiagnostics,openFieldMenu}=require('../85-diag');
 const status=()=>page.locator('#field-diagnostics-state').innerText();
 const action=name=>page.locator('.field-diagnostics-card').getByRole('button',{name,exact:true});
 const settle=()=>page.waitForTimeout(50);
 // One recorder tick in three steps, so the live polls of the shell are answered in between (the fixture keeps the gate idle).
 const tick=async()=>{for(let i=0;i<3;i++){await page.clock.fastForward(1000);await page.waitForTimeout(20);}await settle();};
 const open=async()=>{await page.goto('http://local.test/?recorder='+reads+'#device/diagnostics/field');await page.waitForSelector('.field-diagnostics-card');};
 // N14: every attribute, child and text write inside the recorder card counts, also one with an unchanged value.
 const observe=()=>page.evaluate(()=>{window.recorderFocus=document.activeElement;window.recorderMutations=[];if(window.recorderObserver)recorderObserver.disconnect();window.recorderObserver=new MutationObserver(rows=>recorderMutations.push(...rows.map(r=>({type:r.type,name:r.attributeName,node:r.target.nodeName,text:r.target.textContent.slice(0,70)}))));recorderObserver.observe(document.querySelector('.field-diagnostics-card'),{attributes:true,attributeOldValue:true,childList:true,characterData:true,subtree:true});});
 const quiet=async label=>{const rows=await page.evaluate(()=>recorderMutations);assert.deepEqual(rows,[],label+' '+JSON.stringify(rows.slice(0,6)));};
 // Unit D: one toggle (the primary button) and the "⋯" menu with the field log and delete.
 const recorderButtons=['Add marker','Delete recordings','Download field log'];
 try{
  // (1) the field tab of the diagnostics page; (2) normal cadence: three ticks, three reads, no DOM write, focus kept.
  // A2: automatic reads need a fresh live frame without a recording (R-127); the fixture's frames say "idle".
  mock.live.active_line=null;mock.live.measurement_progress=Object.assign({},mock.live.measurement_progress,{active:false});
  await open();await page.clock.fastForward(5001);await settle();await page.locator('.field-diagnostics-card button.primary').focus();await observe();
  const before=reads;await tick();await tick();await tick();assert.equal(reads,before+3,'normal polling cadence remains');
  await quiet('stopped: three identical answers write nothing');assert(await page.evaluate(()=>document.activeElement===recorderFocus));
  // (3) At t3/t6 there is one held read. A tick during it starts no second GET (it does not queue behind it); the old
  // snapshot shows until the next tick.
  hold=true;const first=reads;await tick();assert.equal(held.length,1);field={...field,enabled:true,samples_this_boot:8};await tick();assert.equal(held.length,1);assert.equal(reads,first+1);
  held.shift()();hold=false;await settle();assert.match(await status(),/stopped/);await tick();assert.match(await status(),/running/);assert.equal(reads,first+2);
  await observe();await tick();await tick();await tick();await quiet('running: three identical answers write nothing');
  // (4) The pre-write poll cannot overwrite a successful POST, even after more timer ticks.
  hold=true;await tick();assert.equal(held.length,1);await action('Stop field diagnostics').click();await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state').textContent.includes('stopped'));await tick();assert.equal(held.length,1);held.shift()();hold=false;await settle();assert.match(await status(),/stopped/);assert.equal(writes,1);
  // (5) A failed delete leaves the state unknown (S3): nothing is offered, the tab mark is unknown, "Try again" shows. The
  // read-back waits for the old read, then starts one FRESH read; the old answer is not applied.
  hold=true;await tick();assert.equal(held.length,1);const deletionReads=reads;failDelete=true;await openFieldMenu(page);await action('Delete recordings').click();await page.getByRole('dialog').getByRole('button',{name:'Delete recordings',exact:true}).click();await settle();assert.equal(writes,2);assert.equal(reads,deletionReads);
  assert.equal(await page.locator('[role=tab][aria-selected=true] .kit-mark').getAttribute('data-state'),'na','tab mark unknown in S3');assert(await action('Try again').isVisible(),'"Try again" in S3');
  assert(await page.locator('.field-diagnostics-card button.primary').isDisabled(),'toggle disabled in S3');for(const name of recorderButtons)assert(await page.locator('.field-diagnostics-card').getByRole('button',{name:new RegExp('^'+name)}).isDisabled(),name+' disabled in S3');
  await observe();await tick();assert.equal(reads,deletionReads,'busy timer does not race mandatory readback');await tick();await tick();await quiet('S3: three ticks write nothing');
  held.shift()();await settle();assert.equal(reads,deletionReads+1);assert.equal(held.length,1,'fresh mandatory read is now pending');assert(!(await status()).includes('storage error'),'invalidated old answer was not applied');await tick();assert.equal(reads,deletionReads+1);held.shift()();hold=false;await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state').textContent.includes('storage error'));assert(!(await action('Delete recordings').isDisabled()),'delete offered again for the remaining segment');assert(!(await action('Try again').isVisible()));failDelete=false;
  // (6) Settled identical error payload also does not mutate; focus survives.
  await page.evaluate(()=>document.querySelector('.field-diagnostics-card button.primary').focus());await observe();await tick();await quiet('identical error payload');assert(await page.evaluate(()=>document.activeElement===recorderFocus));
  // (7) Re-entering the page creates a new page instance; the old read is ignored after the new page read its state.
  hold=true;await tick();assert.equal(held.length,1);const old=held.shift();hold=false;field={...field,enabled:true,error:null};await leaveDiagnostics(page);await page.evaluate(()=>location.hash='device/diagnostics/field');await page.waitForFunction(()=>document.querySelector('#field-diagnostics-state')?.textContent.includes('running'));old();await settle();assert.match(await status(),/running/);
  // (8) Leaving cancels the owned reader and cannot paint or create a second poll.
  hold=true;await tick();assert.equal(held.length,1);await leaveDiagnostics(page);const departed=reads;held.shift()();hold=false;await tick();assert.equal(reads,departed);assert.equal(await page.locator('.field-diagnostics-card').count(),0);assert.deepEqual(errors,[]);
 }finally{held.forEach(resolve=>resolve());await context.close();}
 console.log('diag-recorder-authority=ok');
}
module.exports={run};
