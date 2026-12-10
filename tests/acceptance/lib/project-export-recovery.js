// SPDX-License-Identifier: AGPL-3.0-only
// Actual API, Kit sheets, history and export controller. Only the synthetic response transport varies.
const assert=require("assert");
async function recovery(browser,html,suite){
 const clean=row=>{assert.deepStrictEqual(row.errors,[]);assert.equal(row.mock.requestLog.filter(r=>r.method==="POST").length,0,"read-only recovery never writes");};
 for(const scenario of ["waiters","history-gap","history-overlap","same-closing","foreign-waiters","abort-waiter"]){
  const row=await suite.setup(browser,html),{page}=row;
  try{
   await suite.open(row);
   await page.evaluate(scenario=>{
    const old=__projectExportTest.owner(),tracking=__projectExportTest.tracking(),next={...tracking.projects[0],id:"next-synthetic",name:"Next synthetic"};
    globalThis.ownerProbe={max:1,old:old.id};
    const watch=new MutationObserver(()=>{ownerProbe.max=Math.max(ownerProbe.max,document.querySelectorAll(".project-sheet[open]").length);});watch.observe(document.querySelector("#overlay-root"),{childList:true,subtree:true,attributes:true,attributeFilter:["open"]});ownerProbe.watch=watch;
    if(scenario.startsWith("history")||scenario==="same-closing")old.dialog.addEventListener("close",()=>{
     ownerProbe.ownerAtClose=__projectExportTest.owner()?.id;ownerProbe.settled=false;old.result.then(()=>ownerProbe.settled=true);
     __projectExportTest.open(scenario==="same-closing"?tracking.projects[0]:next,tracking,"export");ownerProbe.newOpenedBeforeSettlement=!!document.querySelector(".project-sheet[open]");
    });
    if(scenario==="history-gap"||scenario==="same-closing")old.dialog.close("cancel");
    else{
     __projectExportTest.open(next,tracking,"export");
     if(scenario==="waiters")__projectExportTest.open(next,tracking,"export");
     if(scenario==="foreign-waiters")__projectExportTest.open({...next,id:"third-synthetic",name:"Third synthetic"},tracking,"export");
     if(scenario==="abort-waiter")location.hash="#measure";
    }
   },scenario);
   if(scenario==="abort-waiter"){
    await page.waitForFunction(()=>location.hash==="#measure"&&!document.querySelector("dialog[open]")&&!__projectExportTest.owner());
   }else if(scenario==="same-closing"){
    await page.waitForFunction(()=>!__projectExportTest.owner()&&!document.querySelector("dialog[open]")&&!history.state?.rtkSheet);
    assert.deepStrictEqual(await page.evaluate(()=>[ownerProbe.ownerAtClose,ownerProbe.newOpenedBeforeSettlement]),["p1",false]);
   }else{
    const id=scenario==="foreign-waiters"?"third-synthetic":"next-synthetic";
    await page.waitForFunction(id=>__projectExportTest.owner()?.id===id&&document.querySelectorAll(".project-sheet[open]").length===1,id);
    const state=await page.evaluate(()=>({max:ownerProbe.max,old:ownerProbe.old,ownerAtClose:ownerProbe.ownerAtClose,newOpenedBeforeSettlement:ownerProbe.newOpenedBeforeSettlement,history:history.state}));
    assert.equal(state.max,1,scenario+" one native sheet");assert(state.history.rtkSheet,scenario+" owns native history");
    if(scenario.startsWith("history")){assert.equal(state.ownerAtClose,state.old);assert.equal(state.newOpenedBeforeSettlement,false);}
    await page.keyboard.press("Escape");await page.waitForFunction(()=>!__projectExportTest.owner()&&!document.querySelector("dialog[open]")&&!history.state?.rtkSheet);
   }
   await page.evaluate(()=>ownerProbe.watch.disconnect());clean(row);console.log("export-recovery-owner="+scenario);
  }finally{await page.close();}
 }
 // A refused close keeps the existing file; an aborted route cannot revive a waiting foreign launch.
 for(const choice of ["keep","route"]){
  const row=await suite.setup(browser,html),{page}=row;
  try{
   await suite.open(row);await page.locator('[data-export-action="start"]').click();await page.waitForSelector('.export-flow[data-phase="ready"]');
   await page.evaluate(()=>{const t=__projectExportTest.tracking();__projectExportTest.open({...t.projects[0],id:"foreign-synthetic",name:"Foreign synthetic"},t,"export");});
   await page.waitForSelector('.export-close-question[open]');
   if(choice==="keep"){
    await page.keyboard.press("Escape");await page.waitForSelector('.export-close-question',{state:"detached"});
    assert.equal(await page.evaluate(()=>__projectExportTest.owner().id),"p1");assert.equal(await page.locator('.export-flow[data-phase="ready"]').count(),1);
   }else{
    const retired=await page.locator('.export-close-question button.danger').elementHandle();await page.evaluate(()=>{location.hash="#measure";});
    await page.waitForSelector('dialog[open]',{state:"detached"});await retired.evaluate(node=>node.click());await page.waitForTimeout(100);
    assert.equal(await page.locator('.project-sheet').count(),0);assert.equal(await page.evaluate(()=>__projectExportTest.owner()),null);
   }
   clean(row);console.log("export-recovery-close-guard="+choice);
  }finally{await page.close();}
 }
 for(const scenario of ["slow","cancel-real","cancel-ignores","late-rejection","route-ignores","blob-only","blob-cancel","header-stall","stream-stall"]){
  const row=await suite.setup(browser,html),{page}=row,downloads=[];page.on("download",download=>downloads.push(download));
  try{
   await suite.open(row);
   await page.evaluate(scenario=>{
    const original=fetch.bind(window),p=globalThis.bodyProbe={aborted:false,sent:0,finished:false,requests:0};
    globalThis.fetch=(url,options)=>{
     if(new URL(url,location.href).pathname!=="/api/tracking/export")return original(url,options);
     p.requests++;p.url=url;p.method=options.method||"GET";p.keepBodySignal=options.keepBodySignal;
     if(scenario==="header-stall")return new Promise((resolve,reject)=>options.signal.addEventListener("abort",()=>{p.aborted=true;reject(new DOMException("Aborted","AbortError"));},{once:true}));
     const bytes=new TextEncoder().encode(JSON.stringify({type:"FeatureCollection",features:[],synthetic:"x".repeat(60000)}));let controller;
     const stream=new ReadableStream({start(c){controller=c;}});
     options.signal.addEventListener("abort",()=>{p.aborted=true;if(scenario==="cancel-real"||scenario==="stream-stall"){p.finished=true;controller.error(new DOMException("Aborted","AbortError"));}},{once:true});
     p.finish=reject=>{if(p.finished)return;p.finished=true;clearInterval(p.interval);if(reject)controller.error(Error("late synthetic body rejection"));else{controller.enqueue(bytes.subarray(p.sent));p.sent=bytes.length;controller.close();}};
     if(scenario==="slow")p.interval=setInterval(()=>{controller.enqueue(bytes.subarray(p.sent,p.sent+1000));p.sent+=1000;},3000);
     if(scenario==="blob-only")p.finish();
     const response=new Response(stream,{headers:{"Content-Type":"application/geo+json"}});
     if(scenario!=="stream-stall")Object.defineProperty(response,"body",{value:null});
     if(scenario.startsWith("blob"))Object.defineProperty(response,"arrayBuffer",{value:undefined});
     return Promise.resolve(response);
    };
   },scenario);
   await page.locator('[data-export-action="start"]').click();const started=Date.now();
   if(scenario==="header-stall"||scenario==="stream-stall"){
    await page.waitForSelector('.export-flow[data-outcome="stalled"]',{timeout:35000});
    assert(Date.now()-started>=29000,"actual visible no-data watchdog");
    assert(await page.evaluate(()=>bodyProbe.aborted));assert.equal(await page.locator('[data-export-action="download"]').count(),0);
   }else if(scenario==="blob-only"){
    await page.waitForSelector('.export-flow[data-phase="ready"]');assert.equal(await page.locator('[data-export-action="download"]').count(),1);
   }else{
    await page.waitForSelector('.export-flow[data-phase="transferring"]');
    if(scenario==="slow"){
     await page.waitForTimeout(31500);
     const before=await page.evaluate(()=>({phase:document.querySelector('.export-flow').dataset.phase,aborted:bodyProbe.aborted,sent:bodyProbe.sent,meta:document.querySelector('.export-flow-meta').textContent}));
     assert.equal(before.phase,"transferring");assert.equal(before.aborted,false);assert(before.sent>=10000);assert(!/kB|MB|received|%/.test(before.meta),"opaque transfer has elapsed only");
     await page.evaluate(()=>bodyProbe.finish());await page.waitForSelector('.export-flow[data-phase="ready"]');
     assert(Date.now()-started>=31500);assert.equal(await page.locator('[data-export-action="download"]').count(),1);
     console.log("export-recovery-opaque-slow="+JSON.stringify({elapsedMs:Date.now()-started,...before}));
    }else{
     if(scenario==="route-ignores")await page.evaluate(()=>{location.hash="#measure";});else await page.locator('[data-export-action="cancel"]').click();
     if(scenario==="route-ignores")await page.waitForSelector('.project-sheet',{state:"detached"});
     else{
      await page.waitForSelector('.export-flow[data-phase="cancelled"]',{timeout:1000});
      assert(!await page.locator('[data-export-action="start"]').isDisabled());
      assert.equal(await page.locator('[data-export-format]:disabled').count(),0);assert.equal(await page.locator('[data-export-action="download"]').count(),0);
     }
     assert(await page.evaluate(()=>bodyProbe.aborted),"actual API fetch signal aborts pending body");
     const before=await page.locator('.export-flow').count()?await page.locator('.export-flow').textContent():null;
     await page.evaluate(scenario=>bodyProbe.finish(scenario==="late-rejection"),scenario);await page.waitForTimeout(100);
     assert.equal(await page.locator('[data-export-action="download"]').count(),0);assert.equal(await page.locator('.export-flow').count()?await page.locator('.export-flow').textContent():null,before);
    }
   }
   assert.equal(await page.evaluate(()=>bodyProbe.requests),1,"no retry or automatic extra request");
   assert.deepStrictEqual(await page.evaluate(()=>[bodyProbe.method,bodyProbe.keepBodySignal,new URL(bodyProbe.url,location.href).searchParams.get("project_id")]),["GET",true,"p1"]);
   assert.deepStrictEqual(downloads,[],"no automatic download");clean(row);console.log("export-recovery-body="+scenario);
  }finally{await page.evaluate(()=>{clearInterval(globalThis.bodyProbe?.interval);globalThis.bodyProbe?.finish?.();}).catch(()=>{});await page.close();}
 }
}
module.exports={recovery};
