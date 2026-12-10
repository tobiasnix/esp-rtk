// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./lib/mock-board"),audits=require("./lib/audits");
const pendingVisualStates=["export","project","running","ready","failed"].map(name=>({
 name:"export."+name,route:"projects",landmarks:[".project-sheet"],
 fixture:mock=>{const original=mock.fixture;mock.fixture=route=>{
  if(new URL(route.request().url()).pathname!=="/api/tracking/export")return original(route);
  return name==="failed"?route.fulfill({status:400,contentType:"application/json",body:JSON.stringify({message:"Synthetic export refused"})}):route.fulfill({contentType:"application/geo+json",body:geojson});
 };},
 ready:async page=>{
  await page.waitForSelector(".project-menu");await page.locator(".project-menu").first().click();await page.waitForSelector(".project-sheet[open]");
  if(name==="running")await page.evaluate(()=>{const original=fetch;globalThis.fetch=(url,options)=>new URL(url,location.href).pathname!=="/api/tracking/export"?original(url,options):Promise.resolve(new Response(new ReadableStream({start(controller){const producer=globalThis.__visualExportStream={controller,signal:options.signal,frozen:true,closed:false,chunks:0};options.signal.addEventListener("abort",()=>{producer.closed=true;controller.error(new DOMException("Aborted","AbortError"));},{once:true});}}),{headers:{"Content-Type":"application/geo+json"}}));});
  if(["running","ready","failed"].includes(name)){await page.locator('[data-export-action="start"]').click();await page.waitForSelector('.export-flow[data-phase="'+(name==="running"?"transferring":name)+'"]');}
 }
}));
require("./lib/visual-other-export").strengthen(pendingVisualStates);
const geojson=JSON.stringify({type:"FeatureCollection",features:[]});
// This independent server envelope is pinned against the real producer by test_ui_export.py.
const csvHeader="id,type,name,longitude,latitude,altitude_msl_m,altitude_ellipsoid_m,geoid_separation_m,antenna_height_m,ground_height_msl_m,height_reference,line_id,chainage_m,lateral_offset_m,side,fix_status,satellites,hdop,correction_age_sec,samples,rtk_fixed_samples,horizontal_max_deviation_m,vertical_max_deviation_m,gst_samples,gst_horizontal_sigma_mean_m,gst_horizontal_sigma_max_m,gst_vertical_sigma_mean_m,gst_vertical_sigma_max_m,station_id,ntrip_mount,reference_frame,reference_frame_epoch,reference_frame_source,gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note";
const archive=[{record:"header",kind:"survey_backup",schema_version:5,profiles:[]},{record:"project",project:{id:"p1",name:"Synthetic export"}},
 {record:"footer",active_project_id:"p1",active_line_id:null,auto_distance_m:1},{record:"integrity",algorithm:"sha256",content_sha256:"0".repeat(64),records:3}].map(row=>JSON.stringify(row)).join("\n")+"\n";
const formats={geojson:{body:geojson,type:"application/geo+json",extension:"geojson"},csv:{body:csvHeader+"\r\n",type:"text/csv",extension:"csv"},backup:{body:archive,type:"application/x-ndjson",extension:"ndjson"}};
pendingVisualStates.push(...require("./lib/visual-other-export-extra").states(formats));
const hook='globalThis.__projectExportTest={owner:()=>projectSheetOwner,open:(project,tracking,section)=>openProjectSheet(project,tracking,section,activeController.signal),tracking:()=>store.state.tracking};';
async function setup(browser,html,variant={language:"en",theme:"light",width:390}){
 const mock=createMockBoard({html}),page=await browser.newPage({viewport:{width:variant.width,height:900},acceptDownloads:true}),errors=[],requests=[];
 mock.tracking.projects[0].name=variant.projectName||"Synthetic export";mock.tracking.projects[0].feature_count=42;
 await page.addInitScript(({language,theme})=>{localStorage.setItem("rtk-language",language);localStorage.setItem("rtk-theme",theme);},variant);
 page.on("pageerror",error=>errors.push(error.message));
 await page.route("**/*",async route=>{
  const url=new URL(route.request().url());assert.equal(url.origin,"http://local.test","all requests stay synthetic");
  if(url.pathname==="/app.js"){const source=fs.readFileSync("app.js","utf8"),body=source.replace(/\}\)\(\);\n$/,hook+"})();\n");assert.notEqual(body,source);return route.fulfill({contentType:"application/javascript",body});}
  if(url.pathname==="/api/tracking/export"){requests.push({method:route.request().method(),project:url.searchParams.get("project_id"),format:url.searchParams.get("format")});const spec=formats[url.searchParams.get("format")];assert(spec);return route.fulfill({contentType:spec.type,body:spec.body,headers:{"Content-Length":String(Buffer.byteLength(spec.body))}});}
  return mock.fixture(route);
 });
 await page.goto("http://local.test/#projects");await page.waitForSelector(".project-menu");
 return{mock,page,errors,requests};
}
// Plan #116 E2 Task 2.1: one sheet with both panels; "…" opens it, there is no section to choose.
async function open(row){
 await row.page.locator(".project-menu").first().click();await row.page.waitForSelector(".project-sheet[open]");
}
async function closed(page){await page.waitForSelector(".project-sheet",{state:"detached"});await page.waitForTimeout(30);}
async function behavior(browser,html){
 const row=await setup(browser,html),{page,mock,requests}=row;
 try{
  const before=await page.evaluate(()=>history.length),t=await page.evaluate(()=>RtkI18n.dictionaries.en);
  await open(row);assert.equal(requests.length,0,"opening never exports");
  const same=await page.locator(".project-sheet").elementHandle(),history=await page.evaluate(()=>history.length);
  assert.equal(history,before+1,"opening writes one history entry");
  assert.equal(await page.locator("[data-project-section]").count(),0,"no section switch");
  for(const panel of ["export","project"])assert(await page.locator('.project-sheet [data-project-panel="'+panel+'"]').isVisible(),panel+" panel visible");
  assert.equal(await page.locator(".project-sheet h2:not(.kit-section-label)").textContent(),t["export.title"].replace("{name}","Synthetic export"),"title names export and project");
  assert.equal(await page.locator('.project-sheet [data-project-panel="project"] h2.kit-section-label').textContent(),t["export.more"],"More");
  assert(await page.evaluate(()=>document.activeElement?.matches('[data-project-action="rename"]')),"… puts the focus on the first action of More");
  await page.locator('[data-export-format="csv"]').click();await page.locator('[data-export-format="geojson"]').click();
  assert(await same.evaluate(node=>node.isConnected&&node===document.querySelector(".project-sheet")));assert.equal(await page.evaluate(()=>history.length),history,"format changes add no history entry");
  for(const [format,apiFormat]of [["geojson","geojson"],["csv","csv"],["archive","backup"]]){
   await page.locator('[data-export-format="'+format+'"]').click();await page.locator('[data-export-action="start"]').click();
   await page.waitForSelector('.export-flow[data-phase="ready"]');assert.equal(requests.at(-1).method,"GET");assert.equal(requests.at(-1).project,"p1");assert.equal(requests.at(-1).format,apiFormat);
   assert.equal(await page.locator('[data-export-action="share"]').count(),0,"download remains available without Web Share");
   const download=page.waitForEvent("download");await page.locator('[data-export-action="download"]').click();
   assert.equal((await download).suggestedFilename(),"Synthetic export."+formats[apiFormat].extension);
   await page.locator('[data-export-action="discard"]').click();assert.equal(await page.locator('.export-flow[data-phase="idle"]').count(),1);
  }
  await page.locator('[data-export-action="start"]').click();await page.waitForSelector('.export-flow[data-phase="ready"]');
  await page.locator(".project-sheet > form > .sheet-actions > button").click();await page.waitForSelector('.export-close-question[data-question="ready"][open]');
  await page.keyboard.press("Escape");await page.waitForSelector(".export-close-question",{state:"detached"});assert(await same.evaluate(node=>node.open));
  await page.locator('[data-project-action="rename"]').click();await page.waitForSelector('.export-close-question[data-question="ready"][open]');
  assert.equal(mock.requestLog.filter(r=>r.method==="POST"&&r.path==="/api/tracking").length,0,"project mutation waits for file decision");
  await page.locator(".export-close-question button.danger").click();await page.waitForSelector('dialog[open] input[name="name"]');
  assert.equal(await page.locator(".project-sheet").count(),0,"rename begins after export sheet leaves");await page.keyboard.press("Escape");await closed(page);
  assert.equal(mock.requestLog.filter(r=>r.method==="POST"&&r.path==="/api/tracking").length,0,"cancelled rename writes nothing");
  await page.waitForFunction(()=>document.activeElement?.matches(".project-menu")&&!document.activeElement.disabled);
  await open(row);await page.evaluate(()=>{const owner=__projectExportTest.owner(),tracking=__projectExportTest.tracking();__projectExportTest.open(tracking.projects[0],tracking,"export");globalThis.sameExportOwner=owner===__projectExportTest.owner();});
  assert(await page.evaluate(()=>sameExportOwner));assert.equal(await page.locator(".project-sheet[open]").count(),1,"overlapping launch joins one sheet");
  await page.keyboard.press("Escape");await closed(page);
  // The page's Export entry ("export") keeps the sheet's standard focus.
  await page.evaluate(()=>{const tracking=__projectExportTest.tracking();__projectExportTest.open(tracking.projects[0],tracking,"export");});await page.waitForSelector(".project-sheet[open]");
  assert(!(await page.evaluate(()=>document.activeElement?.matches("[data-project-action]"))),"export entry: the standard focus");
  await page.keyboard.press("Escape");await closed(page);
  mock.tracking.active_line={id:"line-locked",state:"recording"};await page.reload();await page.waitForSelector(".project-menu");await open(row);
  for(const action of ["archive","delete"]){assert(await page.locator('[data-project-action="'+action+'"]').isDisabled());assert(await page.locator('[data-project-action="'+action+'"] .kit-reason').isVisible());}
  assert(!(await page.locator('[data-project-action="rename"]').isDisabled()));assert.deepStrictEqual(row.errors,[]);
 }finally{await page.close();}
}
async function layout(browser,html){
 let checked=0;const folder=process.env.RTK_EXPORT_ARTIFACT_DIR||path.join("/tmp","m3-export-"+Date.now());fs.mkdirSync(folder,{recursive:true});
 for(const language of ["en","de"])for(const theme of ["light","dark","high-contrast"])for(const width of [320,360,390,480,1280]){
  const row=await setup(browser,html,{language,theme,width}),{page}=row;
  try{
   await open(row);
   if(width===1280){const box=await page.evaluate(()=>{const r=document.querySelector(".project-sheet").getBoundingClientRect();return{mid:r.left+r.width/2,width:r.width,view:innerWidth/2};});
    assert(Math.abs(box.mid-box.view)<=2,"1280: the sheet is centred");assert(box.width<=520,"1280: the sheet is at most 520 px wide");}
   for(const format of ["geojson","csv","archive"]){await page.locator('[data-export-format="'+format+'"]').click();const label=[language,theme,width,format].join("-");
    audits.assertLayout(await audits.layoutAudit(page),label);assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");assert.deepStrictEqual(await audits.auditContrast(page,".project-sheet *"),[],label+" contrast");
    assert.deepStrictEqual(await audits.auditNonText(page,".project-sheet *"),[],label+" nontext");assert.deepStrictEqual(await audits.auditOverlap(page),[],label+" overlap");
    if(width===320)await page.screenshot({path:path.join(folder,label+".png")});checked++;
   }
   assert.deepStrictEqual(await audits.auditFocus(page,12,{nonText:true}),[],"sheet focus");assert.deepStrictEqual(row.errors,[]);
  }finally{await page.close();}
 }
 console.log("project-export-matrix="+checked);
}
async function main(){const {chromium}=require("playwright"),browser=await chromium.launch(),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8");try{await behavior(browser,html);await require("./lib/project-export-recovery").recovery(browser,html,{setup,open,closed,formats});await require("./lib/project-export-faults").transferFaults(browser,html,{setup,open,closed,formats});await layout(browser,html);}finally{await browser.close();}console.log("project-export=ok");}
module.exports={main,behavior,layout,setup,open,closed,formats,...require("./lib/visual").splitVisualStates(pendingVisualStates,["export.export"])};if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
