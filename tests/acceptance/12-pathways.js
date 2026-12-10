// SPDX-License-Identifier: AGPL-3.0-only
// Pathways (#110 Task 9, acceptance Z2 #124): the thirteen core click paths of the field app, counted with real
// activations. Every click, tap, select-list choice or Enter submit through tap() is one activation, also confirming a dialog; typing into
// a field and picking a file do not count. Each path starts on #measure after a reload with a fresh mock board.
// count <= baseline always holds (no path may get worse); count === target only once the owner lane lands the path (landed).
const assert=require("assert"),fs=require("fs"),path=require("path");
const LANES=["#112","#113","#115","#116","#117","#118","#119","#120"];
const busy=page=>page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
const navLink=(page,area)=>page.locator(`${page.viewportSize().width>=900?"#desktop-nav":"#mobile-nav"} a[data-route="${area}"]`);
const posts=(mock,action)=>mock.requestLog.filter(entry=>entry.path==="/api/tracking"&&entry.method==="POST"&&String(entry.body).includes('"'+action+'"'));
const GEOJSON={type:"FeatureCollection",features:[{type:"Feature",properties:{name:"Synthetic"},geometry:{type:"Point",coordinates:[11.5,48.1]}}]};
// baseline: measured on integration/ux e573b0d before this lane (bridges in place); target: redesign target.
const PATHS=[
 {id:"measure-point",task:"Measure a point",baseline:2,target:1,lane:"#112",landed:false,ready:true,capture:true,
  run:async(page,tap,mock)=>{await tap(page.locator('[data-action="object-point"]'));await page.locator("dialog.asset-sheet[open]").waitFor();
   await tap(page.locator("dialog.asset-sheet[open] .sheet-actions button[type=submit]"));await page.locator("dialog.asset-sheet").waitFor({state:"detached"});
   await page.waitForFunction(()=>document.querySelector("#shell-capture .feedback-item.ok"));assert.equal(mock.trackingPostLog.at(-1).action,"add_asset");}},
 {id:"line",task:"Start and finish a line",baseline:5,target:2,lane:"#112",landed:false,ready:true,capture:true,
  run:async(page,tap,mock)=>{await tap(page.locator('[data-action="start-line"]'));const sheet=page.locator("dialog.kit-sheet[open]");await sheet.waitFor();
   await sheet.locator("[name=name]").fill("Synthetic line");await tap.select(sheet.locator("[name=recording_mode]"),"route");
   await tap(sheet.locator(".sheet-actions button[type=submit]"));await page.locator("dialog.kit-sheet").waitFor({state:"detached"});
   await tap(page.locator('[data-action="finish-line"]'));await page.locator("dialog.kit-sheet[open]").waitFor();
   await tap(page.locator("dialog.kit-sheet[open] .sheet-actions button[type=submit]"));await page.waitForSelector('[data-action="start-line"]');
   assert.equal(mock.trackingPostLog.at(-1).action,"finish");}},
 {id:"why",task:"Check why measuring is blocked",baseline:1,target:1,lane:"#112",landed:true,
  run:async(page,tap)=>{await tap(page.locator("#live-state"));await page.waitForSelector(".readiness-hero details.kit-disclosure[open] .kit-steps li");assert.equal(await page.locator("dialog[open]").count(),0,"why opens in place");}},
 // R-164: the field sheet links to the project page (no inline selection until #116), so the path stays at its baseline.
 {id:"switch-project",task:"Switch the active project",baseline:3,target:2,lane:"#112",landed:false,flow:true,
  run:async(page,tap,mock)=>{await tap(page.locator("#view-title-action button"));await tap(page.locator('dialog[open] a.kit-list-row[href="/#projects/p2"]'));await page.waitForSelector(".project-activation");
   assert.equal(posts(mock,"select_project").length,0);
   await tap(page.getByRole("button",{name:"Activate for measurement"}));await page.waitForFunction(()=>document.querySelector('.project-activation a[href="/#measure"]'));
   assert.equal(posts(mock,"select_project").length,1);}},
 // Plan #116 E3 Task 3.1 (S32-1): one sheet with "activate now" - Projects, "New project", "Create and activate".
 {id:"new-project",task:"Create and activate a project",baseline:4,target:3,lane:"#116",landed:true,flow:true,
  route:(mock,request)=>{const url=new URL(request.url());if(url.pathname!=="/api/tracking"||request.method()!=="POST"||request.postDataJSON().action!=="create_project")return null;
   const project={id:"p4",name:request.postDataJSON().name,line_count:0,point_count:0,created_at:2000000,updated_at:2000000};mock.tracking.projects.push(project);return project;},
  run:async(page,tap,mock)=>{await tap(navLink(page,"projects"));await page.waitForSelector(".project-list");
   await tap(page.locator("#header-extra button.primary"));const sheet=page.locator("dialog.project-create-sheet[open]"),name=sheet.locator("[name=name]");await name.waitFor();await name.fill("Synthetic new");
   await tap(sheet.locator(".sheet-actions button[type=submit]"));await page.waitForFunction(()=>location.hash==="#projects/p4");await page.waitForSelector('.project-activation a[href="/#measure"]');
   assert.deepStrictEqual(mock.requestLog.filter(entry=>entry.path==="/api/tracking"&&entry.method==="POST").map(entry=>JSON.parse(entry.body).action),["create_project","select_project"]);}},
 // Plan #116 E2 Task 2.1 (R-121 Q2): one sheet, no section tap – Projects, "…", Export, Download.
 {id:"export",task:"Export a project",baseline:5,target:4,lane:"#117",landed:true,
  route:(mock,request)=>new URL(request.url()).pathname==="/api/tracking/export"?{raw:JSON.stringify(GEOJSON),type:"application/geo+json"}:null,
  run:async(page,tap)=>{await tap(navLink(page,"projects"));await page.waitForSelector(".project-menu");
   await tap(page.locator(".project-menu"));await page.waitForSelector(".project-sheet[open]");
   await tap(page.locator('[data-export-action="start"]'));
   await page.waitForSelector('.export-flow[data-phase="ready"]');const [download]=await Promise.all([page.waitForEvent("download"),tap(page.locator('[data-export-action="download"]'))]);
   assert.match(download.suggestedFilename(),/\.geojson$/);}},
 {id:"antenna",task:"Change the antenna height",baseline:2,target:2,lane:"#112",landed:false,
  run:async(page,tap,mock)=>{const before=mock.requestLog.filter(entry=>entry.method==="PUT").length;await tap(page.locator('#header-extra a[href="/#measure/setup"]'));await page.waitForSelector(".field-setup-layout");
   await page.locator("#field-setup-antenna-height").fill("1.85");await tap(page.locator('[data-action="save-field-setup"]'));
   await page.waitForFunction(()=>document.querySelector("#feedback-dock").innerText.includes("Field setup saved"));assert.equal(mock.requestLog.filter(entry=>entry.method==="PUT").length,before+1);}},
 {id:"rules",task:"Edit the measurement rules",baseline:4,target:3,lane:"#115",landed:true,
  run:async(page,tap)=>{await tap(page.locator('#header-extra a[href="/#measure/setup"]'));await page.waitForSelector(".field-setup-layout");
   await tap(page.locator('[data-action="edit-rules"]'));const sheet=page.locator("dialog.kit-sheet[open]");await sheet.waitFor();
   await sheet.locator('[name="quality_window_samples"]').fill("9");
   await Promise.all([page.waitForResponse(response=>response.url().endsWith("/api/measurement-gate")&&response.request().method()==="PUT"),tap(sheet.locator('button[type="submit"]'))]);
   await page.waitForFunction(()=>!document.querySelector("dialog[open]"));}},
 {id:"stake-target",task:"Go to a stakeout target (the field's stakeout mode)",baseline:2,target:1,lane:"#112/#113",landed:true,stakeout:true,
  // #113 B1.2: the field's stakeout mode opens in place on the next open target.
  run:async(page,tap)=>{await tap(page.locator('.field-modebar [role="radio"]').nth(1));await page.waitForSelector(".field-lead .stakeout-guide .guide-name");}},
 // R-285: the field's stakeout mode no longer bridges to the project tab; the path goes through existing controls
 // (Projects, the project, tab Stakeout, Import more targets, submit). Baseline and target are the measured count; the owner is told.
 {id:"import",task:"Import stakeout targets",baseline:5,target:5,lane:"#113",landed:true,stakeout:true,
  // #113 A2: from the stakeout tab, "Import more targets" opens the import sheet above the list; the own answer closes it.
  run:async(page,tap,mock)=>{await tap(navLink(page,"projects"));await page.waitForSelector(".project-list");await tap(page.locator('.project-list a.project-card[href="/#projects/p1"]'));
   await tap(page.getByRole("tab",{name:/^Stakeout/}));await page.waitForSelector("#project-stakeout .targets-filled:not([hidden])");
   await tap(page.locator("#project-stakeout .targets-filled > .inline-actions > .kit-button").last());await page.waitForSelector("dialog.stakeout-import-sheet[open] input[type=file]",{state:"attached"});
   await page.setInputFiles("dialog.stakeout-import-sheet input[type=file]",path.join(process.cwd(),"tests/fixtures/stakeout_sample.geojson"));await page.waitForSelector(".stakeout-import-sheet .import-preview .import-part");
   await tap(page.locator('.stakeout-import-sheet [data-action="submit"]'));await page.waitForSelector("dialog.stakeout-import-sheet[open]",{state:"detached"});
   assert.equal(await page.getByRole("tab",{name:/^Stakeout/}).getAttribute("aria-selected"),"true","back on the stakeout tab");assert.equal(mock.stakeoutMock.imports.length,1);}},
 {id:"ntrip",task:"Change the NTRIP caster",baseline:5,target:4,lane:"#118",landed:true,ntrip:true,
  run:async(page,tap,mock)=>{await tap(navLink(page,"device"));await page.waitForSelector(".device-overview");
   await tap(page.locator('[data-section="connections"] a[href="/#device/connections/edit"]'));await page.waitForSelector("form.configuration-layout");
   await page.locator('[name="ntrip_host"]').fill("candidate.invalid");await tap(page.locator("#shell-action-bar button").last());
   await page.waitForSelector(".config-review:not([hidden])");
   await Promise.all([page.waitForResponse(response=>new URL(response.url()).pathname==="/api/config"&&response.request().method()==="PUT"),tap(page.locator(".config-review button").first())]);assert(mock.requestLog.some(entry=>entry.path==="/api/config"&&entry.method==="PUT"&&String(entry.body).includes("candidate.invalid")),"PUT /api/config");}},
 {id:"log-error",task:"Check an error in the log",baseline:3,target:3,lane:"#120",landed:false,
  setup:mock=>{mock.logLevels=true;mock.status.log_counts={total:7,error:4,warn:2};},
  run:async(page,tap)=>{await tap(navLink(page,"device"));await page.waitForSelector(".device-overview");
   await tap(page.locator('.device-overview a[href="/#device/diagnostics"]'));await page.waitForSelector(".diag-layout [role=tab]",{state:"attached"});
   await tap(page.getByRole("tab",{name:/^Log/}));await page.waitForSelector(".log-console .log-entry.error");}},
 {id:"restart",task:"Restart the device",baseline:4,target:3,lane:"#118",landed:false,
  route:(mock,request)=>new URL(request.url()).pathname==="/api/reboot"?{ok:true,restarting:true}:null,
  run:async(page,tap,mock)=>{await tap(navLink(page,"device"));await page.waitForSelector(".device-overview");
   await page.waitForSelector('[data-card="restart"]');
   await tap(page.getByRole("button",{name:"Restart device",exact:true}));await page.waitForSelector("dialog[open]");
   await tap(page.getByRole("dialog").getByRole("button",{name:"Restart device",exact:true}));
   await page.waitForFunction(()=>document.querySelector(".restart-watch"));assert(mock.requestLog.some(entry=>entry.path==="/api/reboot"&&entry.method==="POST"),"POST /api/reboot");}},
];

async function runPath(browser,html,item,audits){
 const {createMockBoard}=require("./lib/mock-board"),{state,fixture}=require("./lib/measure-fixture");
 const mock=fixture(createMockBoard({html})),errors=[];
 if(item.ready)state(mock,"ready");if(item.capture){mock.captureState={epoch:"a1b2c3d4",stack:[],order:40};mock.actionAnswers={};}
 if(item.flow)mock.flow.on=true;if(item.stakeout){mock.stakeoutReset();mock.stakeoutMock.wp4a=true;mock.stakeoutMock.progressLive=true;}
 if(item.setup)item.setup(mock);
 const context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true});
 await context.addInitScript(()=>{try{localStorage.setItem("rtk-language","en");}catch(_){}});
 const page=await context.newPage();page.on("pageerror",error=>errors.push(error.message));
 let ntripConfig=null;
 await page.route("http://local.test/**",async route=>{
  const request=route.request(),url=new URL(request.url());
  if(item.ntrip&&url.pathname==="/api/config"){
   if(!ntripConfig)ntripConfig={wifi_ssid:"Field",wifi_pass_set:true,wifi_networks:[],ntrip_revision:"12345678:0",ntrip_enabled:true,ntrip_host:"caster.invalid",ntrip_port:2101,ntrip_mount:"SYNTH",ntrip_user:"synthetic",ntrip_pass_set:true,ntrip_fallback_host:"",ntrip_fallback_port:2101,ntrip_fallback_mount:"",ntrip_fallback_user:"",ntrip_fallback_pass_set:false,staging:{keys:[],revision:"12345678-1",restart_required:false}};
   if(request.method()==="PUT"){mock.requestLog.push({path:"/api/config",method:"PUT",body:request.postData()||""});const changes=request.postDataJSON();Object.assign(ntripConfig,changes,{ntrip_revision:"12345678:1"});
    return route.fulfill({contentType:"application/json",body:JSON.stringify({restart_required:false,staging_revision:"12345678-2",staged:[],applied:Object.keys(changes),trial:{applies:false,window_sec:0,load_before:10,revision:"12345678:1"}})});}
   return route.fulfill({contentType:"application/json",body:JSON.stringify(ntripConfig)});
  }
  const answer=item.route&&item.route(mock,request);
  if(answer){mock.requestLog.push({path:url.pathname,method:request.method(),body:request.postData()||""});return answer.raw?route.fulfill({contentType:answer.type,body:answer.raw}):route.fulfill({contentType:"application/json",body:JSON.stringify(answer)});}
  return mock.fixture(route);
 });
 let count=0;
 const tap=async locator=>{const target=locator.first();await target.waitFor({state:"visible"});await target.click();count+=1;};
 // Choosing a value in a select list is one activation as well (finding 9, R-47).
 tap.select=async(locator,value)=>{await locator.first().selectOption(value);count+=1;};
 try{
  await page.goto("http://local.test/#measure");await page.reload();await page.waitForSelector(".readiness-hero");await busy(page);
  if(item.ready)await page.waitForSelector(".readiness-hero.ready");
  await item.run(page,tap,mock);
  if(typeof audits.auditDisabledReason==="function"){const known=Object.keys(item.knownDisabled||{}),found=(await audits.auditDisabledReason(page,"#app-main *,#shell-bottom *,dialog[open] *")).filter(entry=>!known.some(name=>String(entry[0]).includes(name)));assert.deepStrictEqual(found,[],item.id+" disabled reasons");}
  assert.deepStrictEqual(errors,[],item.id+" page errors");
 }catch(error){await page.screenshot({path:path.join(process.env.RTK_PATHWAYS_ARTIFACT_DIR||"/tmp/esp-rtk-pathways-artifacts",item.id+"-failure.png"),fullPage:true}).catch(()=>{});error.message=item.id+": "+error.message;throw error;}
 finally{await context.close();}
 return count;
}

async function main(){
 const {chromium}=require("playwright"),audits=require("./lib/audits"),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8");
 const artifacts=process.env.RTK_PATHWAYS_ARTIFACT_DIR||"/tmp/esp-rtk-pathways-artifacts";fs.mkdirSync(artifacts,{recursive:true});
 const only=(process.env.RTK_PATHWAYS_ONLY||"").split(",").filter(Boolean),measure=process.env.RTK_PATHWAYS_MEASURE==="1";
 const browser=await chromium.launch({headless:true}),results=[];
 try{
  for(const item of PATHS){
   if(only.length&&!only.includes(item.id))continue;
   const count=await runPath(browser,html,item,audits);results.push({id:item.id,count,baseline:item.baseline,target:item.target,landed:item.landed});
   if(!measure){assert(count<=item.baseline,`${item.id}: ${count} activations, more than the measured ${item.baseline}`);if(item.landed)assert.equal(count,item.target,item.id+" reaches its target");}
  }
 }finally{await browser.close();fs.writeFileSync(path.join(artifacts,"pathways.json"),JSON.stringify(results,null,2));}
 console.log("pathways: "+results.map(row=>`${row.id}=${row.count}/${row.baseline}->${row.target}`).join(" "));
 console.log("pathways=ok");
}
module.exports={visualStates:[],main,PATHS,LANES};
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
