// SPDX-License-Identifier: AGPL-3.0-only
// #139 (unit 1 of #117): the frame block of the project page and its sheets, on a stateful synthetic device.
// Own routing on top of the suite's setup (mock-board.js unchanged); every held or delayed preview and write answer carries
// tracking_live. Preview precedence (preview assignment > field setup > empty) and launcher ownership stay covered.
const assert=require("assert"),fs=require("fs"),path=require("path"),audits=require("./audits");
const defaults={reference_frame:"Synthetic ETRS89",reference_frame_epoch:"2010.0"};
const BLOCK=".frame-notice-slot [data-frame-block]",NAME='Survey <&> "field"';
async function until(page,test,label){for(let i=0;i<1000;i++){if(await test())return;await page.waitForTimeout(10);}assert.fail(label);}
const deferred=()=>{let release;const promise=new Promise(resolve=>release=resolve);promise.release=release;return promise;};
function record(name,value){if(process.env.RTK_FRAME_PROOF_DIR){fs.mkdirSync(process.env.RTK_FRAME_PROOF_DIR,{recursive:true});fs.writeFileSync(path.join(process.env.RTK_FRAME_PROOF_DIR,name+".json"),JSON.stringify(value,null,2)+"\n");}}

// The synthetic project of the #139 draft §12: line A 20 RTK + 3 non-RTK without a frame, line B 5 RTK with a recorded
// frame, one RTK and one non-RTK object point. Every stored write changes the scope and assignment tokens.
async function synthetic(browser,html,setup,variant={}){
 const row=await setup(browser,html,{inactive:true,...variant}),{page,mock}=row,p1=mock.tracking.projects[0];
 const dev={version:0,assignment:null,extra:0,posts:[],gets:0,previewHold:null,writeHold:null,abortWrite:null,trackingHold:null,trackingFail:false,afterGet:null,assignedAt:846720000};
 const total=()=>21+dev.extra,scope=()=>"scope-"+dev.version,live=revision=>({revision});
 dev.stored=()=>dev.assignment&&{reference_frame:dev.assignment.reference_frame,reference_frame_epoch:dev.assignment.reference_frame_epoch,assigned_at:dev.assignedAt,count:dev.assignment.count,token:"assign-"+dev.version};
 dev.sync=()=>{const a=dev.assignment;Object.assign(p1,{frames:a?{"Recorded-Frame":5,[a.reference_frame]:a.count,unknown:4+total()-a.count}:{"Recorded-Frame":5,unknown:4+total()},mixed_frames:true,unknown_frames:!a||total()>a.count,frame_assignment:dev.stored()});};
 dev.commit=body=>{
  if(body.action==="assign_reference_frame"){if(body.scope_token!==scope())return[409,{error:"frame_scope_changed",message:"The points of this project changed during the check; review the assignment again."}];dev.version++;dev.assignment={reference_frame:body.reference_frame,reference_frame_epoch:body.reference_frame_epoch,count:body.expected_count};}
  else{const now=dev.stored();if(!now||body.assignment_token!==now.token)return[409,{error:"frame_assignment_changed",message:"The frame assignment of this project changed meanwhile; check it again."}];dev.version++;dev.assignment=null;}
  dev.sync();return[200,{project_id:body.project_id,frame_assignment:dev.stored(),tracking_live:live(mock.live.revision||1)}];};
 dev.preview=()=>({project_id:"p1",total:total(),other_unknown:4,recorded_frame_count:5,new_unknown:total()-(dev.assignment?dev.assignment.count:0),lines:[{id:"l1",name:"Line A",count:20+dev.extra}],more_lines:0,points:1,scope_token:scope(),assignment:dev.stored(),tracking_live:{revision:1e9,active_project:{id:"p1",frames:{"Leaked-Frame":99},mixed_frames:true,frame_assignment:null}}});
 dev.writes=()=>dev.posts.filter(body=>body.action!=="frame_assignment_preview");
 dev.previews=()=>dev.posts.filter(body=>body.action==="frame_assignment_preview").length;
 await page.route("http://local.test/api/tracking",async route=>{
  const request=route.request(),json=(status,body)=>route.fulfill({status,contentType:"application/json",body:JSON.stringify(body)}).catch(()=>{});
  if(request.method()==="GET"){dev.gets++;if(dev.trackingHold)await dev.trackingHold;if(dev.afterGet)dev.afterGet();if(dev.trackingFail)return route.abort("failed").catch(()=>{});return route.fallback();}
  const body=request.postDataJSON();if(!["frame_assignment_preview","assign_reference_frame","revoke_reference_frame"].includes(body.action))return route.fallback();
  dev.posts.push(body);
  if(body.action==="frame_assignment_preview"){if(dev.previewHold)await dev.previewHold;return json(200,dev.preview());}
  if(dev.writeHold)await dev.writeHold;
  if(dev.abortWrite){const commit=dev.abortWrite==="commit";dev.abortWrite=null;if(commit)dev.commit(body);return route.abort("failed").catch(()=>{});}
  const [status,answer]=dev.commit(body);return json(status,answer);
 });
 // The live feed agrees with the inactive project list: p2 is the active project.
 mock.live.active_project={id:"p2",name:"Archive",line_count:0,point_count:0,frame_assignment:null};mock.live.active_line=null;
 dev.sync();await page.reload();await page.waitForSelector(BLOCK);
 return{...row,dev,p1};
}
const kind=page=>page.locator(BLOCK).getAttribute("data-frame-block");
const lines=async page=>(await page.locator(BLOCK+" p").allInnerTexts()).map(text=>text.trim());
const frameNotes=page=>page.locator('.feedback-dock .feedback-item[data-key="frame:p1"] .feedback-text').allInnerTexts();
async function dictionary(page){return page.evaluate(()=>{const language=RtkI18n.getLanguage(),keys=["frame.ended","frame.uncertain","frame.change_new","frame.assigned","frame.still_unknown","frame.assign_count","frame.recording","frame.recording_loaded","frame.unknown_points","frame.date_unknown","frame.same","frame.mixed_nothing","ui.frame_mix_warning"],out={language};for(const key of keys)out[key]=RtkI18n.t(key);out.date=RtkI18n.formatDate(new Date((846720000+946684800)*1e3));out.notFound=language==="de"&&RtkI18n.v2de["Project not found"]||"Project not found";return out;});}
const fill=(text,values)=>Object.keys(values).reduce((out,key)=>out.split("{"+key+"}").join(values[key]),text);
async function waitKind(page,value,label){await page.waitForSelector(`${BLOCK}[data-frame-block="${value}"]`,{timeout:10000}).catch(async()=>assert.fail(label+": block "+value+" / shown "+(await page.locator(BLOCK).count()?await page.locator(BLOCK).getAttribute("data-frame-block")+" "+await page.locator(BLOCK).innerText():"none")+" / dock "+(await page.locator(".feedback-dock").innerText().catch(()=>""))));}
async function openSheet(page,action="assign-frame"){await page.locator(`[data-action="${action}"]`).click();await page.waitForSelector(".frame-assignment-sheet[open]");}
async function closeSheet(page){await page.keyboard.press("Escape");await page.waitForSelector("dialog[open]",{state:"detached"});}
async function submit(page){await page.locator("dialog[open] button[type=submit]").click();await page.waitForSelector("dialog[open]",{state:"detached"});}
async function audit(page,label,language){
 const scope=".frame-notice-slot, .frame-notice-slot *, dialog[open], dialog[open] *";
 audits.assertLayout(await audits.layoutAudit(page),label);
 assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");
 assert.deepStrictEqual(await audits.auditContrast(page,await page.locator("dialog[open]").count()?"dialog[open] *":".frame-notice-slot *"),[],label+" contrast");
 assert.deepStrictEqual(await audits.auditDisabledReason(page,scope),[],label+" disabled reason");
 assert.deepStrictEqual(await audits.auditMinFontSize(page,{scope}),[],label+" font size");
 assert.deepStrictEqual(await audits.auditSinglePrimary(page,".frame-notice-slot, dialog[open]"),[],label+" one primary");
 assert.deepStrictEqual(await audits.auditLocaleText(page,language,scope),[],label+" locale text");
}

// frame-139-cycle: no number before a check, visible seconds while it runs, one check per project, the stored
// assignment never offered again, the same assignment blocked with a visible reason, the change covers new points.
async function cycle(browser,html,setup){
 for(const language of ["en","de"]){
  const {page,dev,errors}=await synthetic(browser,html,setup,{language,width:390});
  try{
   const d=await dictionary(page),number=value=>value.toLocaleString(language==="de"?"de-DE":"en-US");
   assert.equal(await kind(page),"unknown");assert((await lines(page))[0].includes("Recorded-Frame 5"),"tally line");
   assert.equal(/\d/.test(await page.locator('[data-action="assign-frame"]').innerText()),false,"no number before a check");
   await audit(page,language+" unknown",language);
   dev.previewHold=deferred();const old=await page.locator('[data-action="assign-frame"]').elementHandle();
   await old.click();await waitKind(page,"busy",language);
   const first=await page.locator("[data-frame-elapsed]").innerText();await page.waitForTimeout(1200);
   assert.notEqual(await page.locator("[data-frame-elapsed]").innerText(),first,"the seconds grow");
   assert.equal(await page.locator(BLOCK+" button").count(),0,"no action while checking");await audit(page,language+" busy",language);
   await old.evaluate(node=>node.click());await page.locator('[data-action="assign-frame"]').click({timeout:200}).catch(()=>{});
   dev.previewHold.release();dev.previewHold=null;await page.waitForSelector(".frame-assignment-sheet[open]");
   assert.equal(dev.previews(),1,"one check");
   assert.deepStrictEqual(await page.locator("[data-frame-count] b").allTextContents(),["21","4","5"]);
   assert.equal((await page.locator("dialog[open] button[type=submit]").innerText()).trim(),fill(d["frame.assign_count"],{count:"21"}));
   await audit(page,language+" sheet",language);
   await page.locator('dialog[open] [name="reference_frame"]').fill("Synthetic-Frame");await page.locator('dialog[open] [name="reference_frame_epoch"]').fill("");await submit(page);
   await waitKind(page,"assigned",language);
   await page.waitForFunction(([selector,text])=>[...document.querySelectorAll(selector)].some(node=>node.innerText.trim()===text),[BLOCK+" p",fill(d["frame.still_unknown"],{count:"4"})]);
   const shown=await lines(page);
   assert.equal(shown[0],fill(d["frame.assigned"],{frame:"Synthetic-Frame",count:"21",date:d.date}));if(language==="en")assert(shown[0].endsWith("2026-10-31"));
   assert(shown.includes(fill(d["frame.still_unknown"],{count:"4"})),"remaining 4: "+JSON.stringify([shown,d["frame.still_unknown"]]));assert(shown.some(text=>text.includes("Recorded-Frame 5")),"tally");
   assert.equal(await page.locator('[data-action="assign-frame"]').count(),0,"never offered again");
   assert.equal(await page.locator('[data-action="change-frame"]').count(),1);assert.equal(await page.locator('[data-action="revoke-frame"]').count(),1);
   await audit(page,language+" assigned",language);
   // Change with the same values: blocked with a visible reason; another epoch frees it, back to the same blocks again.
   await openSheet(page,"change-frame");const save=page.locator("dialog[open] button[type=submit]");
   assert.equal(await save.isDisabled(),true);assert.equal(await page.locator("#frame-same-reason").isVisible(),true);
   assert.equal((await page.locator("#frame-same-reason").innerText()).trim(),d["frame.same"]);await audit(page,language+" same",language);
   await page.locator('dialog[open] [name="reference_frame_epoch"]').fill("2020.0");assert.equal(await save.isDisabled(),false);
   await page.locator('dialog[open] [name="reference_frame_epoch"]').fill("");assert.equal(await save.isDisabled(),true);
   await closeSheet(page);assert.equal(dev.writes().length,1);
   // Two RTK points recorded since then: the change includes them.
   dev.extra=2;dev.sync();await openSheet(page,"change-frame");
   assert((await page.locator("dialog[open] .kit-sheet-content").innerText()).includes(fill(d["frame.change_new"],{count:"2"})));
   assert.equal(await save.isDisabled(),false);await submit(page);await until(page,()=>dev.writes().length===2,"change POST");
   assert.equal(dev.writes()[1].expected_count,23);assert.equal(dev.writes()[1].reference_frame,"Synthetic-Frame");
   await page.waitForFunction(count=>document.querySelector('[data-frame-block="assigned"]')?.innerText.includes(count),number(23));
   await page.locator('[data-action="revoke-frame"]').click();await page.waitForSelector("dialog[open]");await submit(page);
   await waitKind(page,"unknown",language);assert.deepStrictEqual(dev.writes().map(body=>body.action),["assign_reference_frame","assign_reference_frame","revoke_reference_frame"]);
   assert.deepStrictEqual(errors,[]);console.log("frame-139-cycle="+language+":ok");
  }finally{await page.close();}
 }
}

// frame-instance-end: every end of the page instance before the tap ends the check visibly, sends nothing, and a new check works.
async function instanceEnd(browser,html,setup){
 for(const name of ["a-leave","b-pqp","c-hidden","d-offline","e-focus","f-export-hidden","g-missing"]){
  const variant=name==="g-missing"?{map:"failed"}:{},{page,dev,errors,mock}=await synthetic(browser,html,setup,variant);
  try{
   const d=await dictionary(page);let expected=NAME+": "+d["frame.ended"];
   if(["a-leave","b-pqp","e-focus","f-export-hidden"].includes(name)){dev.previewHold=deferred();await page.locator('[data-action="assign-frame"]').click();await until(page,()=>dev.previews()===1,"preview sent");}
   if(name==="a-leave"){await page.evaluate(()=>location.hash="device/display");await page.waitForSelector('[data-card="language"]');}
   if(name==="b-pqp")await page.evaluate(()=>{location.hash="device/display";location.hash="projects/p1";});
   if(name==="e-focus")await page.evaluate(()=>location.hash="projects/p1/points");
   if(name==="f-export-hidden"){await page.locator('#header-extra [data-action="project-export"]').click();await page.waitForSelector("dialog.export-sheet[open]");
    await page.evaluate(()=>{Object.defineProperty(document,"hidden",{configurable:true,get:()=>true});document.dispatchEvent(new Event("visibilitychange"));});
    await page.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event("visibilitychange"));});}
   if(name==="c-hidden"){await openSheet(page);
    await page.evaluate(()=>{Object.defineProperty(document,"hidden",{configurable:true,get:()=>true});document.dispatchEvent(new Event("visibilitychange"));});
    await page.waitForTimeout(15000);await page.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event("visibilitychange"));});}
   if(name==="d-offline"){const held=deferred();await page.route("http://local.test/api/field-setup",async route=>{await held;route.fulfill({contentType:"application/json",body:JSON.stringify({values:defaults})}).catch(()=>{});});
    await page.locator('[data-action="assign-frame"]').click();await page.waitForSelector('[data-frame-block="busy"]');await page.context().setOffline(true);await page.waitForTimeout(200);held.release();await page.context().setOffline(false);}
   if(name==="g-missing"){
    // A cached library, no cached page: the metadata answer follows the map failure (70:31) and no longer lists p1.
    await page.evaluate(()=>location.hash="projects");await page.reload();await page.waitForSelector(".project-list");
    dev.trackingHold=deferred();await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector("[data-project-fallback] "+".frame-notice-slot [data-frame-block]");
    await openSheet(page);mock.tracking.projects.splice(0,1);dev.trackingHold.release();dev.trackingHold=null;expected=NAME+": "+d.notFound;
    await page.waitForSelector(".frame-assignment-sheet",{state:"detached"});}
   if(dev.previewHold){dev.previewHold.release();dev.previewHold=null;}
   if(name==="f-export-hidden"){await page.waitForTimeout(300);assert.equal(await page.locator("dialog.export-sheet[open]").count(),1,"the export sheet stays");assert.equal(await page.locator(".frame-assignment-sheet").count(),0);await page.keyboard.press("Escape");await page.waitForSelector("dialog.export-sheet",{state:"detached"});}
   await page.waitForTimeout(300);
   assert.equal(await page.locator(".frame-assignment-sheet").count(),0,name+": no frame sheet");assert.deepStrictEqual(dev.writes(),[],name+": nothing sent");
   await until(page,async()=>(await frameNotes(page)).length===1,name+": one note");assert.deepStrictEqual(await frameNotes(page),[expected],name);
   assert(await page.locator('.feedback-dock .feedback-item[data-key="frame:p1"]').isVisible(),name+": note visible");
   if(name!=="g-missing"){
    await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(".project-tabs");await waitKind(page,"unknown",name);
    assert.equal((await page.locator(BLOCK).innerText()).includes("Leaked-Frame"),false,name+": the discarded preview's tracking_live never reaches the page");
    const before=dev.previews();await openSheet(page);assert.equal(dev.previews(),before+1,name+": a new check");await closeSheet(page);}
   assert.deepStrictEqual(errors,[],name);record("instance-end-"+name,{notes:await frameNotes(page),writes:dev.writes()});console.log("frame-instance-end="+name+":ok");
  }finally{await page.context().setOffline(false).catch(()=>{});await page.close();}
 }
}

// frame-deferred-rebuild: a revalidation with a changed signature waits for the run; the sheet opens once; one rebuild after.
async function deferredRebuild(browser,html,setup){
 const {page,dev,p1,errors}=await synthetic(browser,html,setup);
 try{
  await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");
  dev.trackingHold=deferred();await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(".map-workspace .stale-stamp");
  await page.evaluate(()=>{document.querySelector(".map-workspace").__probe="cached";window.__frameSheets=0;new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)if(node.nodeType===1&&node.matches(".frame-assignment-sheet"))window.__frameSheets++;}).observe(document.body,{childList:true,subtree:true});});
  dev.previewHold=deferred();await page.locator('[data-action="assign-frame"]').click();await until(page,()=>dev.previews()===1,"preview");
  p1.updated_at=846720999;p1.name=NAME+" renamed";dev.trackingHold.release();dev.trackingHold=null;await page.waitForTimeout(2500);
  assert.equal(await page.evaluate(()=>document.querySelector(".map-workspace").__probe),"cached","no rebuild during the run");
  dev.previewHold.release();dev.previewHold=null;await page.waitForSelector(".frame-assignment-sheet[open]");
  assert.equal(await page.evaluate(()=>document.querySelector(".map-workspace").__probe),"cached","no rebuild with the sheet open");
  await closeSheet(page);await page.waitForFunction(()=>!document.querySelector(".map-workspace")?.__probe);
  await page.waitForTimeout(500);assert.equal(await page.evaluate(()=>window.__frameSheets),1,"the sheet opened once");
  assert.deepStrictEqual(dev.writes(),[]);assert.deepStrictEqual(errors,[]);console.log("frame-deferred-rebuild=ok");
 }finally{await page.close();}
}

// frame-uncertain / frame-revoke-lost: a lost answer is neither success nor failure; the stored state is read once and shown.
async function uncertain(browser,html,setup){
 for(const stored of [true,false]){
  const {page,dev,errors}=await synthetic(browser,html,setup);
  try{
   await openSheet(page);await page.locator('dialog[open] [name="reference_frame"]').fill("Synthetic-Frame");
   const gets=dev.gets;let warned=false;dev.afterGet=()=>{warned=true;};dev.abortWrite=stored?"commit":"lost";await submit(page);
   await waitKind(page,stored?"assigned":"unknown","uncertain "+stored);await until(page,()=>warned,"stored state read");await page.waitForTimeout(400);
   assert.equal(dev.gets,gets+1,"exactly one tracking read after the POST");
   assert.equal(await page.locator(".feedback-dock .feedback-item.critical").count(),0);assert.equal(await page.locator(".feedback-dock .feedback-item.ok").count(),0);
   assert.deepStrictEqual(await frameNotes(page),[],"the read notice ends with the read");
   if(!stored){
    assert.equal(await page.locator('[data-action="assign-frame"]').isDisabled(),false);
    await openSheet(page);dev.version++;await page.locator('dialog[open] [name="reference_frame"]').fill("Synthetic-Frame");await submit(page);
    await page.waitForSelector(".feedback-dock .feedback-item.critical");
    assert.deepStrictEqual(await page.locator(".feedback-dock .feedback-item.critical .feedback-text").allInnerTexts(),[NAME+": The points of this project changed during the check; review the assignment again."]);}
   assert.deepStrictEqual(errors,[]);console.log("frame-uncertain="+(stored?"stored":"not-stored")+":ok");
  }finally{await page.close();}
 }
 for(const readFails of [false,true]){
  const {page,dev,errors}=await synthetic(browser,html,setup);
  try{
   await openSheet(page);await page.locator('dialog[open] [name="reference_frame"]').fill("Synthetic-Frame");await submit(page);await waitKind(page,"assigned","revoke setup");
   await page.waitForSelector(".feedback-dock .feedback-item.ok",{state:"detached",timeout:10000});
   const gets=dev.gets;dev.abortWrite=readFails?"lost":"commit";dev.trackingFail=readFails;
   await page.locator('[data-action="revoke-frame"]').click();await page.waitForSelector("dialog[open]");await submit(page);
   if(readFails){await page.waitForSelector(".feedback-dock .feedback-item.critical");
    assert.deepStrictEqual(await frameNotes(page),[NAME+": Failed to fetch"]);assert.equal(await kind(page),"assigned","the block keeps the shown state");
    assert.equal(await page.locator('[data-action="revoke-frame"]').isDisabled(),false);assert.equal(await page.locator('[data-action="change-frame"]').isDisabled(),false);}
   else{await waitKind(page,"unknown","revoke read");assert.equal(dev.gets,gets+1);assert.equal(await page.locator(".feedback-dock .feedback-item.ok").count(),0);}
   assert.deepStrictEqual(errors,[]);console.log("frame-revoke-lost="+(readFails?"read-failed":"read")+":ok");
  }finally{await page.close();}
 }
}

// frame-states: mixed without unknown, object points only, an unset clock, a recording line, a removed project.
async function states(browser,html,setup){
 const {page,dev,p1,mock,errors}=await synthetic(browser,html,setup);
 try{
  const d=await dictionary(page),reload=async()=>{await page.reload();await page.waitForSelector(".project-tabs");};
  Object.assign(p1,{frames:{A:2,B:3},mixed_frames:true,unknown_frames:false,frame_assignment:null});await reload();
  assert.equal(await kind(page),"mixed");assert.equal(await page.locator(BLOCK+" button").count(),0);assert.equal((await lines(page)).pop(),d["frame.mixed_nothing"]);
  Object.assign(p1,{frames:{unknown:2},mixed_frames:false,unknown_frames:true,line_count:0,point_count:2});await reload();
  assert.deepStrictEqual(await lines(page),[fill(d["frame.unknown_points"],{count:"2"})]);
  dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};dev.version=1;dev.assignedAt=12;dev.sync();await reload();
  assert((await lines(page))[0].endsWith(d["frame.date_unknown"]),"unset clock");
  // Recording only known from the read: the lock names the last read state; revoke stays free.
  p1.progress="recording";await reload();
  assert.equal(await page.locator('[data-action="change-frame"]').isDisabled(),true);
  assert((await page.locator(BLOCK).innerText()).includes(d["frame.recording_loaded"]));assert.equal(await page.locator('[data-action="revoke-frame"]').isDisabled(),false);
  await audit(page,"recording loaded","en");
  // A fresh live line of this project that records: the live reason.
  mock.tracking.active_project_id="p1";mock.live.active_project={id:"p1",name:NAME,line_count:1,point_count:1,frames:p1.frames,mixed_frames:true,unknown_frames:true,frame_assignment:dev.stored()};
  mock.live.active_line={id:"ls1",name:"Line A",state:"recording",recording_mode:"manual",vertex_count:1,length_m:0,recording_sec:1};mock.live.revision=(mock.live.revision||1)+5;
  await page.waitForFunction(text=>document.querySelector('[data-frame-block="assigned"]')?.innerText.includes(text),d["frame.recording"],{timeout:10000});
  assert.equal(await page.locator('[data-action="revoke-frame"]').isDisabled(),false);
  mock.live.active_line=null;mock.tracking.active_project_id="p2";mock.live.active_project={id:"p2",name:"Archive",line_count:0,point_count:0};delete p1.progress;
  // Removed by another client while the check runs (the revalidation no longer lists it): a note, no sheet.
  dev.assignment=null;dev.assignedAt=846720000;dev.sync();await reload();await waitKind(page,"unknown","states before removal");
  await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");
  dev.trackingHold=deferred();await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(".map-workspace .stale-stamp");
  dev.previewHold=deferred();await page.locator('[data-action="assign-frame"]').click();await until(page,()=>dev.previews()===1,"preview");
  const removed=mock.tracking.projects.splice(0,1)[0];dev.trackingHold.release();dev.trackingHold=null;
  await until(page,async()=>(await frameNotes(page)).length===1,"missing note");dev.previewHold.release();dev.previewHold=null;await page.waitForTimeout(500);
  assert.deepStrictEqual(await frameNotes(page),[NAME+": "+d.notFound]);assert.equal(await page.locator(".frame-assignment-sheet").count(),0);assert.deepStrictEqual(dev.writes(),[]);
  mock.tracking.projects.unshift(removed);assert.deepStrictEqual(errors,[]);console.log("frame-states=ok");
 }finally{await page.close();}
}

// Audits of the block and its sheets at 320/390/1280 × light/dark/high contrast × EN/DE.
async function auditMatrix(browser,html,setup){
 let checked=0;
 for(const language of ["en","de"])for(const theme of ["light","dark","high-contrast"])for(const width of [320,390,1280]){
  const label=[language,theme,width].join("-"),{page,dev,errors}=await synthetic(browser,html,setup,{language,theme,width,height:900});
  try{
   await audit(page,label+" unknown",language);dev.previewHold=deferred();await page.locator('[data-action="assign-frame"]').click();await waitKind(page,"busy",label);await audit(page,label+" busy",language);
   dev.previewHold.release();dev.previewHold=null;await page.waitForSelector(".frame-assignment-sheet[open]");await audit(page,label+" sheet",language);
   if(width===1280)assert((await page.locator(".frame-assignment-sheet").evaluate(node=>node.getBoundingClientRect().width))<=520,label+" sheet width");
   await page.locator('dialog[open] [name="reference_frame"]').fill("Synthetic-Frame");await submit(page);await waitKind(page,"assigned",label);await audit(page,label+" assigned",language);
   await openSheet(page,"change-frame");await audit(page,label+" same",language);await closeSheet(page);
   await page.locator('[data-action="revoke-frame"]').click();await page.waitForSelector("dialog[open]");await audit(page,label+" revoke",language);await closeSheet(page);
   assert.deepStrictEqual(errors,[]);checked+=6;
  }finally{await page.close();}
 }
 console.log("frame-audit-matrix="+checked);
}

// Preview precedence and launcher ownership (B60): a cached assignment that the preview no longer has is never prefilled.
const stale={reference_frame:"Revoked cached frame",reference_frame_epoch:"1999.0",count:6,token:"stale-token"};
const fresh={reference_frame:"Current preview frame",reference_frame_epoch:"2021.0",count:3397};
async function fixture(browser,html,setup,mode="prefilled"){
 const row=await setup(browser,html,{inactive:true}),{page,mock,control}=row;
 mock.tracking.projects[0].frame_assignment={...stale};control.preview.assignment=null;
 const io={gets:0,hold:null};
 await page.route("http://local.test/api/field-setup",async route=>{
  assert.equal(route.request().method(),"GET","prefilling only reads field setup");io.gets++;
  if(io.hold)await io.hold;
  const body=mode==="missing-values"?{defaults:{reference_frame:"Do not infer these defaults",reference_frame_epoch:"1900.0"}}:{values:mode==="empty"?{}:defaults};
  await route.fulfill({status:mode==="unavailable"?503:200,contentType:"application/json",body:JSON.stringify(mode==="unavailable"?{message:"Synthetic field setup unavailable"}:body)}).catch(()=>{});
 });
 await page.reload();await page.waitForSelector('[data-frame-block="assigned"]');
 return{...row,io};
}
const values=async page=>({reference_frame:await page.locator('[name="reference_frame"]').inputValue(),reference_frame_epoch:await page.locator('[name="reference_frame_epoch"]').inputValue()});
const mutations=control=>control.posts.filter(body=>body.action!=="frame_assignment_preview");
async function precedence(browser,html,setup){
 for(const mode of ["prefilled","empty","missing-values","unavailable","current","missing-assignment"]){
  const row=await fixture(browser,html,setup,mode),{page,control,io,errors}=row;
  try{
   if(mode==="current")control.preview.assignment={...fresh};
   if(mode==="missing-assignment")delete control.preview.assignment;
   await openSheet(page,"change-frame");
   const observed={values:await values(page),defaultsGets:io.gets,mutations:mutations(control)};record(mode,observed);
   const expected=mode==="current"?{reference_frame:fresh.reference_frame,reference_frame_epoch:fresh.reference_frame_epoch}:["empty","missing-values","unavailable"].includes(mode)?{reference_frame:"",reference_frame_epoch:""}:defaults;
   assert.deepStrictEqual(observed.values,expected,mode+": fresh preview must never resurrect revoked cached values");
   assert.equal(io.gets,mode==="current"?0:1,mode+": only a current preview assignment suppresses actual defaults GET");
   assert.deepStrictEqual(mutations(control),[],mode+": opening/prefilling never assign");
   if(mode==="prefilled"){
    await page.locator('[name="reference_frame"]').fill("Explicit new frame");await page.locator('[name="reference_frame_epoch"]').fill("2025.0");
    await page.locator(".frame-assignment-sheet .sheet-actions .primary").click();await until(page,()=>mutations(control).length===1,"assignment POST");
    assert.deepStrictEqual(mutations(control),[{action:"assign_reference_frame",project_id:"p1",reference_frame:"Explicit new frame",reference_frame_epoch:"2025.0",expected_count:3397,scope_token:"scope65"}],"existing exact count/token mutation body");
   }else{await closeSheet(page);assert.deepStrictEqual(mutations(control),[]);}
   assert.deepStrictEqual(errors,[]);console.log("frame-preview-precedence="+mode+":ok");
  }finally{await page.close();}
 }
}
async function ownership(browser,html,setup){
 for(const phase of ["stale-launcher","before-get","during-get","after-get","same-path-return"]){
  const {page,control,io,errors}=await fixture(browser,html,setup);let release,oldButton;
  try{
   if(phase==="stale-launcher")oldButton=await page.locator('[data-action="change-frame"]').elementHandle();
   else if(phase==="before-get"){
    control.previewHold=new Promise(resolve=>release=resolve);await page.locator('[data-action="change-frame"]').click();await until(page,()=>control.posts.some(p=>p.action==="frame_assignment_preview"),"preview read");
   }else if(phase==="after-get"){await openSheet(page,"change-frame");await page.locator('[name="reference_frame"]').fill("Unsubmitted dirty frame");await page.locator('[name="reference_frame_epoch"]').fill("2030.0");oldButton=await page.locator(".frame-assignment-sheet .sheet-actions .primary").elementHandle();assert.equal(io.gets,1);}
   else{io.hold=new Promise(resolve=>release=resolve);await page.locator('[data-action="change-frame"]').click();await until(page,()=>io.gets===1,"held actual defaults GET");}
   // #118: device/display is a root section without a Back link; Diagnostics is the sub-page whose Back link takes the focus below.
   await page.evaluate(()=>location.hash="device/diagnostics");await page.waitForSelector(".diagnostics-summary");
   if(["same-path-return","stale-launcher"].includes(phase)){await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(".project-tabs");}
   const expectedHash=await page.evaluate(()=>{document.getElementById("view-back").focus();return location.hash;});
   if(oldButton)await oldButton.evaluate(node=>node.click());if(release)release();await page.waitForTimeout(180);
   assert.equal(await page.evaluate(()=>location.hash),expectedHash,phase+": route retained");assert(await page.evaluate(()=>document.activeElement===document.getElementById("view-back")),phase+": no stale focus");
   assert.equal(await page.locator("dialog[open]").count(),0,phase+": no stale sheet");assert.deepStrictEqual(mutations(control),[],phase+": no stale mutation");
   assert.equal(io.gets,["stale-launcher","before-get"].includes(phase)?0:1,phase+": defaults read ownership");assert.deepStrictEqual(errors,[]);
   record(phase,{defaultsGets:io.gets,mutations:mutations(control),route:expectedHash});console.log("frame-preview-owner="+phase+":ok");
  }finally{if(release)release();await page.close();}
 }
}
async function run(browser,html,setup){
 await precedence(browser,html,setup);await ownership(browser,html,setup);await cycle(browser,html,setup);await instanceEnd(browser,html,setup);
 await deferredRebuild(browser,html,setup);await uncertain(browser,html,setup);await states(browser,html,setup);await auditMatrix(browser,html,setup);
 console.log("frame-preview-null=ok");
}
module.exports={run,cycle,instanceEnd,deferredRebuild,uncertain,states,auditMatrix};
if(require.main===module)(async()=>{const {chromium}=require("playwright"),browser=await chromium.launch();try{const only=process.env.RTK_FRAME_ONLY,lib=module.exports,html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),setup=require("../70-project-detail").setup;if(only)for(const name of only.split(","))await lib[name](browser,html,setup);else await run(browser,html,setup);}finally{await browser.close();}})().catch(error=>{console.error(error);process.exitCode=1;});
