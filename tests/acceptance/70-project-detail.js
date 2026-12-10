// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path"),audits=require("./lib/audits");
const {createMockBoard}=require("./lib/mock-board"),dictionary=require(path.resolve(__dirname,"../../i18n.js"));
const pendingVisualStates=require("./lib/visual-other-project-detail").states();
async function setup(browser,html,variant={}){
 const mock=createMockBoard({html}),page=await browser.newPage({viewport:{width:variant.width||390,height:variant.height||900}}),errors=[];
 mock.tracking.projects[0].updated_at=846720000;mock.tracking.projects[0].name='Survey <&> "field"';
 mock.tracking.projects[0].frames={unknown:3531};mock.tracking.projects[0].unknown_frames=true;
 if(variant.inactive)mock.tracking.active_project_id="p2";
 mock.tracking.projects.push({id:"p3",name:"Large project",line_count:1,point_count:600,updated_at:846720000});
 await page.addInitScript(v=>{localStorage.setItem("rtk-language",v.language||"en");localStorage.setItem("rtk-theme",v.theme||"light");},variant);
 page.on("pageerror",error=>errors.push(error.message));
 const control={map:variant.map||"ok",defaults:"prefilled",previewHold:null,writeHold:null,preview:{total:3397,other_unknown:134,recorded_frame_count:2,points:1,lines:[],scope_token:"scope65"},posts:[]};
 const original=mock.fixture;
 await page.route("http://local.test/**",async route=>{
  const url=new URL(route.request().url()),request=route.request();
  if(url.pathname==="/api/tracking/map"&&control.map==="failed")return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({message:"Synthetic map unavailable"})});
  if(url.pathname==="/api/tracking/map"&&control.map==="held"){await control.mapHold;}
  if(url.pathname==="/api/field-setup"){
   if(control.defaults==="unavailable")return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({message:"Synthetic defaults unavailable"})});
   return route.fulfill({contentType:"application/json",body:JSON.stringify({values:control.defaults==="empty"?{}:{reference_frame:"Synthetic ETRS89",reference_frame_epoch:"2010.0"}})});
  }
  if(url.pathname==="/api/tracking"&&request.method()==="POST"){
   const body=request.postDataJSON();control.posts.push(body);
   if(body.action==="frame_assignment_preview"){if(control.previewHold)await control.previewHold;return route.fulfill({contentType:"application/json",body:JSON.stringify(control.preview)}).catch(()=>{});}
   if(body.action==="assign_reference_frame"||body.action==="revoke_reference_frame")return route.fulfill({contentType:"application/json",body:"{}"});
   if(control.writeHold)await control.writeHold;
  }
  return original(route);
 });
 if(control.map==="held")control.mapHold=new Promise(resolve=>control.releaseMap=resolve);
 if(variant.before)await variant.before(page,mock);
 await page.goto("http://local.test/#projects/p1");await page.waitForSelector(variant.map==="failed"?'[data-project-fallback]':variant.map==="held"?'[data-project-map-loading]':".project-tabs");
 return{page,mock,errors,control};
}
const EXPORT='#header-extra [data-action="project-export"]',PRIMARY="#shell-action-bar .btn.primary",LINE_SHEET="dialog.project-line-sheet[open]";
const openProject=async(page,id)=>{await page.evaluate(id=>location.hash="projects/"+id,id);await page.waitForSelector(".project-tabs");};
const check=async(page,label)=>{audits.assertLayout(await audits.layoutAudit(page),label);assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");assert.deepStrictEqual(await audits.auditContrast(page,await page.locator("dialog[open]").count()?"dialog[open] *":".project-workspace *"),[],label+" contrast");};
async function behavior(browser,html){
 const row=await setup(browser,html,{inactive:true}),{page,control}=row;
 try{
  assert.equal(await page.locator("#view-title").textContent(),'Survey <&> "field"');assert.equal(await page.locator(".project-header h2").count(),0,"the header carries the project name");assert.equal(await page.locator(".project-header img").count(),0);
  assert((await page.locator(".project-counts").textContent()).includes("2026-10-31"));assert((await page.locator(".project-activation").textContent()).includes("Archive"));
  await page.locator('[data-project-tab="points"]').click();await page.locator('select[aria-label="Filter object points"]').selectOption("valve");await page.locator(".point-row").first().click();await page.waitForSelector(".point-card");assert((await page.locator(".point-card").textContent()).includes("98.200 m"));
  await page.locator(".map-menu > summary").click();for(const button of await page.locator(".map-layers button").all())await button.click();assert.deepStrictEqual(await page.locator(".map-layers button").evaluateAll(nodes=>nodes.map(node=>node.getAttribute("aria-pressed"))),["false","false","false"]);
  await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");assert.equal(await page.locator('[data-project-tab="points"]').getAttribute("aria-selected"),"true");assert.equal(await page.locator('select[aria-label="Filter object points"]').inputValue(),"valve");assert.deepStrictEqual(await page.locator(".map-layers button").evaluateAll(nodes=>nodes.map(node=>node.getAttribute("aria-pressed"))),["false","false","false"]);
  await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").first().click();await page.waitForSelector(LINE_SHEET+" .kit-card");await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
  await page.locator('[data-project-tab="stakeout"]').click();await page.waitForSelector('#project-stakeout .stakeout-page:visible');assert.equal(control.posts.filter(p=>p.action==="select_project").length,0,"the stakeout tab activates nothing");
  await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');
  await page.waitForSelector('.project-sheet [data-project-panel="project"]:visible');await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
  for(const defaults of ["prefilled","empty","unavailable"]){control.defaults=defaults;await page.locator('[data-action="assign-frame"]').click();await page.waitForSelector(".frame-assignment-sheet[open]");assert.equal(await page.locator('[name="reference_frame"]').inputValue(),defaults==="prefilled"?"Synthetic ETRS89":"");assert.deepStrictEqual(await page.locator("[data-frame-count] b").allTextContents(),["3,397","134","2"]);await page.keyboard.press("Escape");await page.waitForSelector(".frame-assignment-sheet",{state:"detached"});}
  await page.locator(PRIMARY).click();await page.waitForSelector('.project-activation a[href="/#measure"]');assert.deepStrictEqual(control.posts.filter(p=>p.action==="select_project"),[{action:"select_project",project_id:"p1"}]);assert.equal(await page.locator(PRIMARY).count(),0,"the active project has no primary action");assert.deepStrictEqual(row.errors,[]);
 }finally{await page.close();}
}
async function ownership(browser,html){
 for(const phase of ["stale","preview","accepted"]){const {page,control,errors}=await setup(browser,html,{inactive:true});let release,oldButton;try{
  if(phase==="stale")oldButton=await page.locator('[data-action="assign-frame"]').elementHandle();
  else if(phase==="preview"){control.previewHold=new Promise(resolve=>release=resolve);await page.locator('[data-action="assign-frame"]').click();await page.waitForFunction(()=>true);while(!control.posts.length)await page.waitForTimeout(10);}
  else{control.writeHold=new Promise(resolve=>release=resolve);await page.locator(PRIMARY).click();while(!control.posts.some(p=>p.action==="select_project"))await page.waitForTimeout(10);}
  await page.evaluate(()=>location.hash="device/display");await page.waitForSelector('[data-card="language"]');if(phase==="stale")await oldButton.evaluate(node=>node.click());if(release)release();await page.waitForTimeout(150);assert.equal(await page.locator("dialog[open]").count(),0);if(phase==="preview")assert.equal(await page.locator('.feedback-dock .feedback-item[data-key="frame:p1"]').count(),1,"preview: the ended frame check leaves one note (#139)");assert.equal(await page.evaluate(()=>location.hash),"#device/display");assert.equal(await page.locator(EXPORT+","+PRIMARY+",.project-workspace").count(),0,phase+": nothing of the project page on the next page");assert.equal(control.posts.filter(p=>p.action!=="frame_assignment_preview").length,phase==="accepted"?1:0);assert.deepStrictEqual(errors,[]);
 }finally{if(release)release();await page.close();}}
}
async function matrix(browser,html){
 let checked=0;const folder=process.env.RTK_PROJECT_ARTIFACT_DIR||"/tmp/m3-65-native";fs.mkdirSync(folder,{recursive:true});
 for(const language of ["en","de"])for(const theme of ["light","dark","high-contrast"])for(const viewport of [{width:320,height:900},{width:360,height:900},{width:390,height:900},{width:480,height:900},{width:1280,height:900},{width:844,height:390}]){
  const row=await setup(browser,html,{language,theme,...viewport,inactive:true}),{page,control}=row,label=[language,theme,viewport.width].join("-");try{
   assert.equal((await page.locator(PRIMARY).innerText()).trim(),language==="de"?dictionary.v2de["Activate for measurement"]:"Activate for measurement");assert.equal((await page.locator(EXPORT).innerText()).trim(),dictionary.dictionaries[language]["project.export"]);
   const canvas=await page.locator(".map-canvas").boundingBox(),info=await page.locator(".project-info").boundingBox();if(viewport.width>=900)assert(info.x>=canvas.x+canvas.width-1,label+" map beside information");else{assert(info.y>=canvas.y+canvas.height-1,label+" map above information");assert(Math.abs(info.width-canvas.width)<1,label+" full width map");}await check(page,label+" inactive");const overlap=await page.evaluate(()=>{const controls=[...document.querySelectorAll(".map-tools > button,.map-menu > summary,.map-canvas > .project-map-note")].map(node=>({name:node.getAttribute("aria-label")||node.textContent,rect:node.getBoundingClientRect()})),found=[];for(let i=0;i<controls.length;i++)for(let j=i+1;j<controls.length;j++){const a=controls[i].rect,b=controls[j].rect;if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1)found.push([controls[i].name,controls[j].name]);}return found;});assert.deepStrictEqual(overlap,[],label+" independent map controls");assert.deepStrictEqual(await audits.auditFocus(page,16,{nonText:true}),[],label+" focus");if(viewport.width===320)await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});if(viewport.width===320)await page.screenshot({path:path.join(folder,label+"-map.png"),fullPage:true});checked++;
   await page.locator('[data-project-tab="lines"]').focus();await page.keyboard.press("ArrowRight");await page.keyboard.press("Enter");assert.equal(await page.locator('[data-project-tab="points"]').getAttribute("aria-selected"),"true");await page.locator(".point-row").first().click();await check(page,label+" point detail");checked++;
   await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").first().click();await page.waitForSelector(LINE_SHEET+" .kit-card");await check(page,label+" line sheet");await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});checked++;
   await page.locator(".map-menu > summary").click();await check(page,label+" tools");for(const button of await page.locator(".map-layers button").all())await button.click();assert.deepStrictEqual(await page.locator(".map-layers button").evaluateAll(nodes=>nodes.map(node=>node.getAttribute("aria-pressed"))),["false","false","false"]);await check(page,label+" no layers");checked++;
   for(const button of await page.locator(".map-layers button").all())await button.click();assert.equal(await page.locator(".map-menu > .btn").count(),0,label+": no full screen");assert.equal(await page.locator(".map-tools button").count(),4);await page.locator(".map-menu > summary").click();
   await page.locator('[data-project-tab="stakeout"]').click();await page.waitForSelector('#project-stakeout .stakeout-page:visible');await check(page,label+" stakeout tab");checked++;
   for(const defaults of ["prefilled","empty","unavailable","assigned"]){control.defaults=defaults;control.preview.assignment=defaults==="assigned"?{reference_frame:"Existing statement",reference_frame_epoch:"2020.0",count:3397}:null;await page.locator('[data-action="assign-frame"]').click();await page.waitForSelector(".frame-assignment-sheet[open]");assert.equal(await page.locator('[name="reference_frame"]').inputValue(),defaults==="assigned"?"Existing statement":defaults==="prefilled"?"Synthetic ETRS89":"");await check(page,label+" frame "+defaults);const sheet=page.locator(".frame-assignment-sheet"),geometry=await sheet.evaluate(node=>({width:node.clientWidth,scroll:node.scrollWidth}));assert(geometry.scroll<=geometry.width+1,label+" frame horizontal scroll");const submit=sheet.locator(".sheet-actions .primary");await submit.scrollIntoViewIfNeeded();const buttonBox=await submit.boundingBox();assert(buttonBox.y>=0&&buttonBox.y+buttonBox.height<=viewport.height+1,label+" frame confirmation reachable by native scroll");assert(await submit.evaluate(node=>{const b=node.getBoundingClientRect(),hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);return hit===node||node.contains(hit);}),label+" frame confirmation uncovered");await page.keyboard.press("Escape");await page.waitForSelector(".frame-assignment-sheet",{state:"detached"});checked++;}
   await page.locator(PRIMARY).click();await page.waitForSelector('.project-activation a[href="/#measure"]');await check(page,label+" active");checked++;
   for(const id of ["p2","p3"]){await openProject(page,id);await check(page,label+" "+id);checked++;}
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");control.map="failed";await page.evaluate(()=>location.hash="projects/p1");await page.reload();
   await page.waitForSelector('[data-project-fallback]');await check(page,label+" unavailable");checked++;
   if(viewport.width===320)await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});if(viewport.width===320)await page.screenshot({path:path.join(folder,label+"-unavailable.png"),fullPage:true});
   control.map="held";control.mapHold=new Promise(resolve=>control.releaseMap=resolve);await page.reload();await page.waitForSelector("[data-project-map-loading]");await assertLoadingPresentationAny(page,label+" loading");checked++;control.map="ok";control.releaseMap();await page.waitForSelector(".project-tabs");assert.deepStrictEqual(row.errors,[]);
  }finally{if(control.releaseMap)control.releaseMap();await page.close();}
 }
 console.log("project-detail-matrix="+checked);
}
// Task 2.1: kit tabs. The choice is the project's (no hash, no history entry); a focus bookmark applies once per navigation.
const deferred=()=>{let release;const promise=new Promise(resolve=>release=resolve);promise.release=release;return promise;};
// Reloads into the project list. After a reload the app asks the device once whether a storage operation is still running
// and drops its route cache when that probe is answered. A project page takes its cached metadata from this list read, so
// the read is let through only after the probe ended; in the other order the page has no metadata to show and waits for
// the read the test holds.
async function reloadLibrary(page){
 await page.evaluate(()=>location.hash="projects");const since=Date.now();
 const probe=page.waitForResponse(response=>{const url=new URL(response.url());return url.pathname==="/api/tracking/line"&&url.searchParams.get("line_id")==="0"&&response.request().timing().startTime>=since;}).then(response=>response.finished());
 const order=async route=>{if(route.request().method()==="GET")await probe;return route.fallback();};
 await page.route("http://local.test/api/tracking",order);
 try{await page.reload();await page.waitForSelector(".project-list");}finally{await page.unroute("http://local.test/api/tracking",order);}
}
const tabState=page=>page.evaluate(()=>({selected:[...document.querySelectorAll('.project-tabs [role="tab"]')].filter(tab=>tab.getAttribute("aria-selected")==="true").map(tab=>tab.dataset.projectTab),shown:["lines","points","stakeout"].filter(id=>!document.getElementById("project-"+id).hidden),focus:document.activeElement&&document.activeElement.dataset.projectTab||null,hash:location.hash,entries:history.length}));
// Marks the page instance so that the next one can be awaited after a rebuild.
const rebuilt=async(page,cause)=>{await page.evaluate(()=>{document.querySelector(".project-tabs").dataset.seen="1";});await cause();await page.waitForSelector(".project-tabs:not([data-seen])");};
const hideAndShow=page=>page.evaluate(()=>{Object.defineProperty(document,"hidden",{configurable:true,get:()=>true});document.dispatchEvent(new Event("visibilitychange"));delete document.hidden;document.dispatchEvent(new Event("visibilitychange"));});
async function tabs(browser,html){
 for(const width of [390,1280]){
  const row=await setup(browser,html,{width,inactive:true}),{page,mock,errors}=row,label="tabs "+width;let hold=null;
  await page.route("http://local.test/api/tracking",async route=>{if(route.request().method()==="GET"&&hold)await hold;return route.fallback();});
  try{
   assert.equal(await page.locator('.project-tabs.kit-tabs[role="tablist"]').count(),1,label);
   assert.deepStrictEqual(await page.locator('.project-tabs [role="tab"]').evaluateAll(nodes=>nodes.map(node=>node.dataset.projectTab)),["lines","points","stakeout"],label);
   const first=await tabState(page);assert.deepStrictEqual([first.selected,first.shown],[["lines"],["lines"]],label);
   const same=async step=>{const now=await tabState(page);assert.equal(now.hash,first.hash,label+" "+step+": hash");assert.equal(now.entries,first.entries,label+" "+step+": history");return now;};
   await page.locator('[data-project-tab="lines"]').focus();await page.keyboard.press("ArrowRight");let now=await same("arrow");assert.deepStrictEqual([now.focus,now.selected,now.shown],["points",["lines"],["lines"]],label+": an arrow only moves the focus");
   await page.keyboard.press("Enter");now=await same("enter");assert.deepStrictEqual([now.selected,now.shown],[["points"],["points"]],label);
   await page.keyboard.press("End");now=await same("end");assert.deepStrictEqual([now.focus,now.selected],["stakeout",["points"]],label);
   await page.keyboard.press(" ");now=await same("space");assert.deepStrictEqual([now.selected,now.shown],[["stakeout"],["stakeout"]],label);
   await page.keyboard.press("Home");now=await same("home");assert.deepStrictEqual([now.focus,now.selected],["lines",["stakeout"]],label);
   assert.deepStrictEqual(await page.locator('.project-tabs [role="tab"]').evaluateAll(nodes=>nodes.map(node=>{const count=node.querySelector(".kit-count");return count.hidden?null:count.textContent;})),[...await page.evaluate(()=>[".line-row",".point-row"].map(rows=>String(document.querySelectorAll(rows).length))),null],label+": counts, none on stakeout");
   // #113 A1: the tab holds the lane's target list (no bridge row to the old overview).
   assert(await page.locator('#project-stakeout .stakeout-page').isVisible(),label);assert.equal(await page.locator('#project-stakeout [data-bridge]').count(),0,label+": no bridge row");
   await check(page,label+" stakeout tab");
   // Returning to the project shows the tab chosen last.
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");assert.deepStrictEqual((await tabState(page)).selected,["stakeout"],label+": the choice is kept");
   // A bookmark opens its tab; rebuilds of the same visit keep the user's later choice.
   await page.evaluate(()=>location.hash="projects/p1/points");await page.waitForFunction(()=>document.querySelector('[data-project-tab="points"][aria-selected="true"]'));
   await page.locator('[data-project-tab="lines"]').click();await rebuilt(page,()=>hideAndShow(page));assert.deepStrictEqual((await tabState(page)).selected,["lines"],label+": shown again");
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");
   mock.tracking.projects[0].point_count+=1;hold=deferred();
   await page.evaluate(()=>location.hash="projects/p1/points");await page.waitForFunction(()=>document.querySelector('[data-project-tab="points"][aria-selected="true"]'));assert.equal(await page.locator(".stale-stamp").count(),1,label+": the cached page is shown while its revalidation waits");
   await page.locator('[data-project-tab="lines"]').click();await rebuilt(page,async()=>{const gate=hold;hold=null;gate.release();});assert.deepStrictEqual((await tabState(page)).selected,["lines"],label+": a revalidation with new data");
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await page.evaluate(()=>location.hash="projects/p1/points");await page.waitForFunction(()=>document.querySelector('[data-project-tab="points"][aria-selected="true"]'));
   // #113 A1: the stakeout tab is the target list in place; the old overview page is gone.
   await page.locator('[data-project-tab="stakeout"]').click();await page.waitForSelector('#project-stakeout .stakeout-page:visible');assert.equal(await page.locator(".stakeout-overview").count(),0,label);assert.deepStrictEqual(errors,[],label);
  }finally{if(hold)hold.release();await page.close();}
 }
}
// Task 2.2: Export in the header, exactly one primary action, one way back. Every visible control that leads back, found
// by its glyph or by the first word of its name in either language (from the dictionary): only the header's link is allowed.
const BACK_WORDS=[...new Set(["Back to projects",dictionary.v2de["Back to projects"],dictionary.dictionaries.en["shell.back_to"],dictionary.dictionaries.de["shell.back_to"]].map(text=>text.split(" ")[0]))];
const backControls=page=>page.evaluate(words=>[...document.querySelectorAll("a,button")].filter(node=>node.checkVisibility()&&!node.closest("dialog")&&(/^[‹←<]$/.test(node.textContent.trim())||words.some(word=>(node.getAttribute("aria-label")||node.title||"").startsWith(word)))).map(node=>node.id||node.className),BACK_WORDS);
async function assertChrome(page,label,active){
 assert.equal(await page.locator(EXPORT).count(),1,label+": one header export");assert.equal(await page.locator(".project-action-bar,.project-back,.map-stakeout,.project-header h2,.project-activation button").count(),0,label+": no action bar, back button, map overlay or second title in the page");
 assert.equal(await page.locator(PRIMARY).count(),active?0:1,label+": primary action");assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+": one primary on the whole page");
 assert.deepStrictEqual(await backControls(page),["view-back"],label+": the header's back link is the only way back");assert.equal(await page.locator("#view-back").getAttribute("href"),"/#projects",label);
 assert(await page.locator("#view-title").evaluate(title=>title.scrollWidth<=title.clientWidth+1&&title.scrollHeight<=title.clientHeight+1),label+": the project name is fully visible");
 assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");audits.assertLayout(await audits.layoutAudit(page),label);
}
async function chrome(browser,html){
 for(const language of ["en","de"])for(const width of [320,390,1280]){
  const label=["chrome",language,width].join(" "),texts=dictionary.dictionaries[language];
  let row=await setup(browser,html,{language,width,inactive:true}),{page,control,errors}=row;
  try{
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");
   await assertChrome(page,label,false);assert.equal(await page.locator("#view-title").textContent(),'Survey <&> "field"',label);assert.equal((await page.locator(EXPORT).innerText()).trim(),texts["project.export"],label);
   // The export sheet: one history entry, the project actions in its More panel (#116 E2: no section), Back closes it, Back again leaves.
   const entries=await page.evaluate(()=>history.length),headerHeight=(await page.locator(".app-header").boundingBox()).height;await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');assert.equal(await page.evaluate(()=>history.length),entries+1,label+": the sheet writes one entry");
   // The open sheet leaves the header as it was: the export button is neither busy nor disabled and the header keeps its height.
   await page.waitForTimeout(100);assert.deepStrictEqual(await page.locator(EXPORT).evaluate(node=>[node.dataset.state,node.disabled]),["ready",false],label+": export while its sheet is open");assert.equal((await page.locator(".app-header").boundingBox()).height,headerHeight,label+": header height with the sheet open");
   for(const action of ["rename","archive","delete"])assert(await page.locator('.project-sheet [data-project-action="'+action+'"]').isVisible(),label+": "+action);
   await page.goBack();await page.waitForSelector(".project-sheet",{state:"detached"});assert.equal(await page.evaluate(()=>location.hash),"#projects/p1",label+": Back closes the sheet only");
   await page.waitForFunction(()=>document.activeElement&&document.activeElement.dataset.action==="project-export");
   await page.goBack();await page.waitForSelector(".project-list");assert.equal(await page.evaluate(()=>location.hash),"#projects",label);assert.equal(await page.locator(EXPORT+","+PRIMARY).count(),0,label+": the library has neither");
   // A rebuild keeps one export and one primary action; activating leaves no primary action.
   await openProject(page,"p1");await rebuilt(page,()=>hideAndShow(page));await assertChrome(page,label+" rebuilt",false);
   await page.locator(PRIMARY).click();await page.waitForSelector('.project-activation a[href="/#measure"]');await assertChrome(page,label+" active",true);
   assert.deepStrictEqual(control.posts.filter(p=>p.action==="select_project"),[{action:"select_project",project_id:"p1"}],label);assert.deepStrictEqual(errors,[],label);
  }finally{await page.close();}
  // The same chrome while the map is held and when it failed; leaving takes it away, in both orders of answer and leaving.
  for(const map of ["held","failed"]){
   row=await setup(browser,html,{language,width,inactive:true,map});page=row.page;control=row.control;
   try{
    await assertChrome(page,label+" "+map,false);await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
    if(map==="held"){
     await page.evaluate(()=>location.hash="device/display");await page.waitForSelector('[data-card="language"]');control.map="ok";control.releaseMap();await page.waitForTimeout(150);
     assert.equal(await page.locator(EXPORT+","+PRIMARY+",.project-workspace").count(),0,label+": a map answer after leaving builds nothing");
     control.map="held";control.mapHold=new Promise(resolve=>control.releaseMap=resolve);await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector("[data-project-map-loading]");
     control.map="ok";control.releaseMap();await page.waitForSelector(".project-tabs");await assertChrome(page,label+" after the map",false);
     await page.evaluate(()=>location.hash="device/display");await page.waitForSelector('[data-card="language"]');assert.equal(await page.locator(EXPORT+","+PRIMARY).count(),0,label+": leaving takes the chrome away");
    }
    assert.deepStrictEqual(row.errors,[],label+" "+map);
   }finally{if(control.releaseMap)control.releaseMap();await page.close();}
  }
 }
}
// Task 2.3: below 900 px the map itself is 260 px high with legend and image credit below it; from 900 px map and
// content stand side by side.
const geometry=page=>page.evaluate(()=>{
 const box=node=>{if(!node||!node.checkVisibility())return null;const r=node.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};},one=selector=>box(document.querySelector(selector));
 return{innerWidth,innerHeight,canvas:one(".project-workspace .map-canvas"),map:one(".map-canvas > .survey-map"),info:one(".project-info"),legend:one(".map-canvas > .map-legend"),credit:one(".map-canvas > .imagery-attribution"),
  header:one(".app-header"),counts:one(".project-counts"),frame:one(".frame-block"),tabs:one(".project-tabs"),bar:one("#shell-bottom"),nav:one("#mobile-nav"),
  controls:[...document.querySelectorAll(".map-tools > .btn,.map-menu > summary,.map-canvas > .stale-stamp,.map-canvas > .project-map-note")].filter(node=>node.checkVisibility({visibilityProperty:true})).map(node=>({name:node.getAttribute("aria-label")||node.className||node.tagName,...box(node)}))};
});
const assertMapControls=(found,label,count)=>{
 assert.equal(found.controls.length,count,label+": controls on the map "+JSON.stringify(found.controls.map(item=>item.name)));
 for(const item of found.controls)assert(item.x>=found.map.x-1&&item.right<=found.map.right+1&&item.y>=found.map.y-1&&item.bottom<=found.map.bottom+1,`${label}: ${item.name} lies inside the map ${JSON.stringify([item,found.map])}`);
 for(let i=0;i<found.controls.length;i++)for(let j=i+1;j<found.controls.length;j++){const a=found.controls[i],b=found.controls[j];assert(!(a.x<b.right-1&&b.x<a.right-1&&a.y<b.bottom-1&&b.y<a.bottom-1),`${label}: ${a.name} overlaps ${b.name}`);}
};
async function layout(browser,html){
 const pixels=Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><path fill="#19384e" d="M0 0h256v256H0z"/></svg>');
 for(const language of ["en","de"])for(const viewport of [{width:320,height:780},{width:390,height:844},{width:844,height:390},{width:899,height:900},{width:900,height:900},{width:1280,height:900}]){
  const row=await setup(browser,html,{language,...viewport,inactive:true}),{page,errors}=row,label=["layout",language,viewport.width+"x"+viewport.height].join(" "),wide=viewport.width>=900;let hold=null;
  await page.route("http://local.test/api/tracking",async route=>{if(route.request().method()==="GET"&&hold){const fail=await hold;if(fail)return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({message:"Synthetic busy"})});}return route.fallback();});
  await page.route("https://**/*",route=>route.fulfill({status:200,contentType:"image/svg+xml",headers:{"Access-Control-Allow-Origin":"*","Cache-Control":"no-store"},body:pixels}).catch(()=>{}));
  try{
   // A cached page with its revalidation held: the stamp is on the map together with the tools and the menu.
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");hold=deferred();await openProject(page,"p1");await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="refreshing"]');
   let found=await geometry(page);
   if(wide){
    assert(found.info.x>=found.canvas.x+found.canvas.width-1,label+": content right of the map "+JSON.stringify([found.canvas,found.info]));assert(Math.abs(found.info.y-found.canvas.y)<=1,label+": map and content start together");
    assert(found.canvas.y<found.innerHeight&&found.info.y<found.innerHeight,label+": both in the first screen");assert(found.info.width>=340-1&&found.info.width<=420+1,label+": content column "+found.info.width);assert(found.canvas.width>=300,label+": the map keeps a usable width "+found.canvas.width);
    const expected=Math.max(400,Math.min(viewport.height-180,900));assert(Math.abs(found.canvas.height-expected)<=1,`${label}: map column height ${found.canvas.height}, expected ${expected}`);
   }else{
    assert(Math.abs(found.map.height-260)<=1,`${label}: map height ${found.map.height}`);assert(Math.abs(found.info.width-found.canvas.width)<=1&&found.info.y>=found.canvas.bottom-1,label+": one column, content below the map");
    assert(found.legend.y>=found.map.bottom-1,label+": the legend is below the map, not in it");
   }
   assertMapControls(found,label,6);
   // The design's phone (390 x 844): counts line and frame block are in the first viewport, above bar and navigation. Since
   // the two-row header below 521 px the tab bar may start under the bar; scrolled into view it lies fully between
   // the sticky header and bar and navigation.
   if(viewport.width===390){
    for(const part of ["counts","frame"])for(const edge of ["bar","nav"])assert(found[part].bottom<=found[edge].y+1,`${label}: ${part} ends above the ${edge} ${JSON.stringify([found[part],found[edge]])}`);
    await page.locator(".project-tabs").scrollIntoViewIfNeeded();const scrolled=await geometry(page);await page.evaluate(()=>scrollTo(0,0));
    assert(scrolled.tabs.y>=scrolled.header.bottom-1,`${label}: scrolled tabs below the header ${JSON.stringify([scrolled.tabs,scrolled.header])}`);
    for(const edge of ["bar","nav"])assert(scrolled.tabs.bottom<=scrolled[edge].y+1,`${label}: scrolled tabs end above the ${edge} ${JSON.stringify([scrolled.tabs,scrolled[edge]])}`);
   }
   audits.assertLayout(await audits.layoutAudit(page),label);
   // The revalidation fails: the stamp grows by its retry button and still fits beside the other controls.
   hold.release(true);hold=null;await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="failed"] button:visible');found=await geometry(page);assertMapControls(found,label+" failed stamp",6);
   assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");
   // Imagery on: the credit is visible below the map, which keeps its height.
   await page.locator(".map-menu > summary").click();await page.locator("[data-imagery-toggle]").click();await page.waitForSelector(".map-canvas > .imagery-attribution:not([hidden])");await page.locator(".map-menu > summary").click();
   found=await geometry(page);assert(found.credit&&found.credit.y>=found.map.bottom-1,label+": the image credit is below the map");
   if(!wide)assert(Math.abs(found.map.height-260)<=1,`${label}: map height with imagery ${found.map.height}`);
   audits.assertLayout(await audits.layoutAudit(page),label+" imagery");assert.deepStrictEqual(errors,[],label);
  }finally{if(hold)hold.release();await page.close();}
 }
}
// Task 2.4: the point detail and the counts line use the locale formatters handed over by the formats lane (#111).
async function pointDe(browser,html){
 const map={revision:1,lines:[],profiles:{"profile-1a2b3c4d":{fix_quality:"RTK_FIXED",min_satellites:10,max_hdop:1.5,max_correction_age_sec:2.5,max_gst_horizontal_sigma_m:0.035,max_gst_vertical_sigma_m:0.05}},points:[
  {id:"a1",type:"valve",name:"Synthetic low point",note:"",coordinate:[800000000,5000000000,-1234],chainage_m:2.5,measurement:{precision:"e8",profile_id:"profile-1a2b3c4d",fix_quality:4,fix_status:"RTK_FIXED",satellites:18,hdop:.7,correction_age_sec:.8,geoid_sep_mm:47100,alt_ellipsoid_mm:45866,antenna_height_mm:1800,receiver_accuracy:{horizontal_sigma_mean_m:.012,vertical_sigma_mean_m:.024,samples:5},accuracy_observation:{samples:5,duration_sec:4.2},quality:{accepted:true,reasons:[]}}},
  {id:"a2",type:"valve",name:"Synthetic legacy point",note:"",coordinate:[800050000,5000050000,100500],chainage_m:3.5,measurement:{precision:"legacy_float32",fix_quality:4,fix_status:"RTK_FIXED",satellites:16,hdop:.8,quality:{accepted:true,reasons:[]}}}]};
 for(const language of ["de","en"]){
  const row=await setup(browser,html,{language,inactive:true}),{page,errors}=row,mark=language==="de"?",":".",other=language==="de"?".":",",label="point "+language;
  try{
   await page.route("http://local.test/api/tracking/map**",route=>route.fulfill({contentType:"application/json",body:JSON.stringify(map)}));await page.reload();await page.waitForSelector(".project-tabs");
   assert((await page.locator(".project-counts").textContent()).endsWith(language==="de"?"31.10.2026":"2026-10-31"),label+": the date in the language's form");
   await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").first().click();await page.waitForSelector(".point-card");
   const rows=()=>page.locator(".point-card .data-row").evaluateAll(nodes=>nodes.map(node=>[node.className.replace("data-row","").trim(),node.querySelector("b").textContent]));
   let shown=await rows();const heights=shown.filter(([kind])=>kind==="height-row").map(([,value])=>value);
   assert.deepStrictEqual(heights,["-1"+mark+"234 m","45"+mark+"866 m","47"+mark+"100 m","1"+mark+"800 m","-3"+mark+"034 m"],label+": heights");
   assert.equal(shown[1][1],"50"+mark+"00000000 / 8"+mark+"00000000 · -1"+mark+"234 m",label+": position");
   const profile=shown.find(([kind])=>kind==="gate-profile")[1];assert(profile.includes("HDOP ≤1"+mark+"5")&&profile.includes("H ≤0"+mark+"035 m")&&!profile.includes("1"+other+"5"),label+": gate profile "+profile);
   assert.deepStrictEqual(await audits.auditLocaleText(page,language,".point-card,.point-card *"),[],label+" locale text");
   await page.locator(".point-row").nth(1).click();await page.waitForFunction(()=>document.querySelector(".point-card h3").textContent==="Synthetic legacy point");shown=await rows();
   assert.equal(shown[1][1],"50"+mark+"0005000 / 8"+mark+"0005000 · 100"+mark+"500 m",label+": legacy position");assert.equal(await page.locator(".point-card .precision-badge").count(),1,label);
   assert.deepStrictEqual(await audits.auditLocaleText(page,language,".point-card,.point-card *"),[],label+" legacy locale text");assert.deepStrictEqual(errors,[],label);
  }finally{await page.close();}
 }
}
// Task 2.5 (#92): the map loads behind a state form (state, cause, one action) while metadata, frame block and chrome stand.
const STATUS="[data-project-map-status]",CANCEL='[data-action="map-cancel"]';
async function assertLoadingPresentation(page,label){
 await page.waitForSelector(STATUS+'[data-project-map-status="loading"] '+CANCEL+":visible");
 assert.deepStrictEqual(await audits.auditStateForm(page,STATUS),[],label+" state form");assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+" one primary");
 const cancel=await page.locator(CANCEL).boundingBox();assert(cancel.width>=48&&cancel.height>=48,`${label}: cancel target ${cancel.width}x${cancel.height}`);
 assert.equal(await page.locator(".screen-skeleton,[data-loading-cancel],.project-back").count(),0,label+": no skeleton, no whole-page cancel, no second way back");
 assert.equal(await page.locator(STATUS+' [data-part="state"]').innerText(),dictionary.v2de["Loading project map"],label+": state word");
 await check(page,label);
}
async function loadingPresentation(browser,html){
 for(const theme of ['light','high-contrast'])for(const width of [320,390]){
  const {page,control,errors}=await setup(browser,html,{theme,language:'de',width,map:'held'});
  try{await assertLoadingPresentation(page,["loading",theme,width].join(" "));control.map='ok';control.releaseMap();await page.waitForSelector('.project-tabs');assert.equal(await page.locator(STATUS).count(),0);assert.deepEqual(errors,[]);}finally{control.releaseMap?.();await page.close();}
 }
}
// Review focus 7: a synthetic maximum. One line of 2 000 vertices (served simplified to 500 with truncated:true) and one
// stakeout set of 500 targets; the times are a printed metric, the only limits are the order and a catastrophe bound.
async function largeProject(browser,html){
 const coordinates=Array.from({length:500},(_,index)=>[800000000+index*400,5000000000+((index*37)%200)*300,100000]);
 const map={revision:1,truncated:true,profiles:{},lines:[{id:"l1",name:"Large line",coordinates,vertex_count:2000,length_m:1234.5,state:"finished"}],points:[]};
 for(const width of [390,1280]){
  const row=await setup(browser,html,{width,inactive:true}),{page,mock,control,errors}=row,label="large "+width,texts=dictionary.dictionaries.en;let hold=null,asked=0;
  Object.assign(mock.tracking.projects[0],{line_count:1,point_count:0,feature_count:2000});
  mock.stakeoutReset();const stake=mock.stakeoutMock,set=structuredClone(mock.STAKEOUT_SET_DOC),first=set.targets[0];stake.wp4a=true;stake.progressLive=true;
  set.targets=Array.from({length:500},(_,index)=>({...first,name:"Synthetic target "+(index+1),coord_index:index,lat_e8:5000000000+index*120,lon_e8:800000000+index*400,seq:index+1,tid:first.part_id+"/"+(index+1)}));stake.sets={p1:[set],p2:[]};
  await page.route("http://local.test/api/tracking/map**",async route=>{asked++;if(hold)await hold;return route.fulfill({contentType:"application/json",body:JSON.stringify(map)}).catch(()=>{});});
  const now=()=>page.evaluate(()=>performance.now());
  try{
   // From the library (its metadata is known) with the map held: everything but the map is there at once.
   await reloadLibrary(page);hold=deferred();const started=await now(),before=asked;
   await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector("[data-project-map-loading] .project-counts");const meta=await now()-started;
   await page.waitForSelector(STATUS+'[data-project-map-status="loading"]');assert.equal(asked,before+1,label+": one map read");
   for(const selector of [".project-counts",".project-activation",".frame-block",EXPORT,PRIMARY,STATUS,CANCEL])assert(await page.locator(selector).isVisible(),label+": "+selector+" stands while the map is held");
   assert.equal(await page.locator(".project-tabs,.survey-map").count(),0,label);assert((await page.locator(STATUS+' [data-part="cause"]').innerText()).startsWith(texts["project.map_loading_cause"].replace("{count}","2,000")),label+": the cause names the point count");
   assert.deepStrictEqual(await audits.auditStateForm(page,STATUS),[],label+" state form");assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+" one primary");
   // Cancel unloads only the map: the page, its export, its primary action and the frame block stay and work. The target
   // tab of the fallback (#113) carries hidden error slots per set; only a visible critical notice is a whole-page cancel.
   await page.locator(CANCEL).click();await page.waitForSelector(STATUS+'[data-project-map-status="cancelled"]');
   assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.closest("[data-project-map-status]")&&document.activeElement.textContent),"Try again",label+": the focus follows from Cancel to Try again");
   assert.equal(await page.locator(STATUS+' [data-part="cause"]').innerText(),texts["ui.loading_cancelled"],label);assert.equal(await page.locator('#app-main [data-notice="load-cancelled"]:visible,#app-main .notice.critical:visible').count(),0,label+": not the whole-page cancel");
   assert.equal(await page.evaluate(()=>location.hash),"#projects/p1",label);assert.equal(await page.locator("#view-title").textContent(),'Survey <&> "field"',label);
   assert.deepStrictEqual(await audits.auditStateForm(page,STATUS),[],label+" cancelled state form");assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+" cancelled one primary");assert.deepStrictEqual(await backControls(page),["view-back"],label);
   await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
   await page.locator('[data-action="assign-frame"]').click();await page.waitForSelector(".frame-assignment-sheet[open]");await page.keyboard.press("Escape");await page.waitForSelector(".frame-assignment-sheet",{state:"detached"});
   assert.equal(control.posts.filter(body=>body.action!=="frame_assignment_preview").length,0,label+": nothing was written");assert(await page.locator(PRIMARY).isVisible(),label);
   // Try again loads the map; then the target layer really holds its 500 targets.
   hold.release();hold=deferred();await page.locator(STATUS).getByRole("button",{name:"Try again",exact:true}).click();await page.waitForSelector(STATUS+'[data-project-map-status="loading"]');
   const released=await now();hold.release();hold=null;await page.waitForSelector(".map-canvas > .survey-map");const mapTime=await now()-released;await page.waitForSelector(".project-tabs");
   assert.equal(await page.locator(STATUS).count(),0,label);assert.equal(await page.locator(".map-line .map-stroke").evaluate(node=>node.getAttribute("points").trim().split(/\s+/).length),500,label+": the simplified line");
   await page.locator(".map-menu > summary").click();const toggled=await now();await page.locator("[data-map-target-toggle]").click();
   await page.waitForFunction(()=>document.querySelectorAll(".project-target-layer .stakeout-target").length===500);const targets=await now()-toggled;
   await page.waitForFunction(text=>document.querySelector(".project-target-status").textContent===text,texts["ui.map_targets_loaded"]);
   assert(mapTime<5000,`${label}: map render took ${mapTime} ms`);console.log(`project-detail-render-ms=meta:${Math.round(meta)},map:${Math.round(mapTime)},targets:${Math.round(targets)} (${width} px)`);
   audits.assertLayout(await audits.layoutAudit(page),label);assert.deepStrictEqual(errors,[],label);
  }finally{if(hold)hold.release();await page.close();}
 }
}
// Review of unit 2 (fix round 1): the controls of a page instance survive its loading transitions, a refused project
// action is shown, and the retry of a page that ended does nothing.
async function transitions(browser,html){
 for(const width of [390,1280]){
  const label="transitions "+width,busy=JSON.stringify({message:"Synthetic map unavailable"});
  // (1) Activation pending, the map read cancelled: the same disabled button, one write.
  let row=await setup(browser,html,{width,inactive:true,map:"held"}),{page,control,errors}=row,release;
  try{
   control.writeHold=new Promise(resolve=>release=resolve);await page.locator(PRIMARY).evaluate(node=>{node.dataset.kept="1";});await page.locator(EXPORT).evaluate(node=>{node.dataset.kept="1";});
   await page.locator(PRIMARY).click();while(!control.posts.some(body=>body.action==="select_project"))await page.waitForTimeout(10);
   await page.locator(CANCEL).click();await page.waitForSelector(STATUS+'[data-project-map-status="cancelled"]');
   assert.equal(await page.locator(PRIMARY+"[data-kept],"+EXPORT+"[data-kept]").count(),2,label+": the same activation and export buttons after the cancel");
   assert.equal(await page.locator(PRIMARY).isDisabled(),true,label+": the activation stays busy");await page.locator(PRIMARY).evaluate(node=>node.click());await page.waitForTimeout(100);
   assert.equal(control.posts.filter(body=>body.action==="select_project").length,1,label+": one activation write");
   release();release=null;await page.waitForSelector('.project-activation a[href="/#measure"]');assert.equal(control.posts.filter(body=>body.action==="select_project").length,1,label);assert.deepStrictEqual(errors,[],label);
  }finally{if(release)release();if(control.releaseMap)control.releaseMap();await page.close();}
  // (2) Export opened while the map loads, the read fails behind the sheet: closing returns the focus to the same button.
  // The retry of that view dies with its page.
  row=await setup(browser,html,{width,inactive:true});page=row.page;control=row.control;errors=row.errors;let hold=deferred();
  try{
   await page.route("http://local.test/api/tracking/map**",async route=>{const gate=hold;if(gate){await gate;return route.fulfill({status:503,contentType:"application/json",body:busy}).catch(()=>{});}return route.fallback();});
   await page.reload();await page.waitForSelector(STATUS+'[data-project-map-status="loading"]');await page.locator(EXPORT).evaluate(node=>{node.dataset.kept="1";});
   await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');
   hold.release();await page.waitForSelector(STATUS+'[data-project-map-status="failed"]',{state:"attached"});assert.equal(await page.locator(EXPORT+"[data-kept]").count(),1,label+": the same export button after the failure");
   await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
   await page.waitForFunction(()=>document.activeElement&&document.activeElement.dataset.action==="project-export"&&document.activeElement.dataset.kept==="1");
   const retry=await page.locator(STATUS).getByRole("button",{name:"Try again",exact:true}).elementHandle();
   await page.evaluate(()=>location.hash="device/display");await page.waitForSelector('[data-card="language"]');await page.evaluate(()=>{document.querySelector("#app-main").firstElementChild.dataset.kept="1";});
   await retry.evaluate(node=>node.click());await page.waitForTimeout(200);assert.equal(await page.locator("#app-main > [data-kept]").count(),1,label+": a retired retry rebuilds nothing");assert.equal(await page.evaluate(()=>location.hash),"#device/display",label);assert.deepStrictEqual(errors,[],label);
  }finally{hold.release();await page.close();}
  // (4) R-156: renamed metadata arrives late for the view without a map. The control the user is on (Export, then the
  // frame block's button) keeps the focus and is the same node; the title follows. Then the map arrives behind a focused
  // frame button.
  for(const control of [EXPORT,'[data-action="assign-frame"]']){
   row=await setup(browser,html,{width,inactive:true});page=row.page;errors=row.errors;const mock=row.mock,name=mock.tracking.projects[0].name;let gate=null,failMap=true;
   try{
    await page.route("http://local.test/api/tracking",async route=>{if(route.request().method()==="GET"&&gate)await gate;return route.fallback();});
    await page.route("http://local.test/api/tracking/map**",route=>failMap?route.fulfill({status:503,contentType:"application/json",body:busy}).catch(()=>{}):route.fallback());
    await reloadLibrary(page);gate=deferred();
    await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(STATUS+'[data-project-map-status="failed"]');
    await page.locator(control).evaluate(node=>{node.dataset.kept="1";node.focus();});assert.equal(await page.evaluate(()=>document.activeElement.dataset.kept),"1",label+": focused "+control);
    mock.tracking.projects[0].name="Synthetic renamed";const open=gate;gate=null;open.release();await page.waitForFunction(()=>document.getElementById("view-title").textContent==="Synthetic renamed");
    assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.dataset.kept),"1",label+": "+control+" keeps the focus when the renamed metadata arrives");
    assert.equal(await page.locator(control+"[data-kept]").count(),1,label+": the same node");assert.equal(await page.title().then(text=>text.startsWith("Synthetic renamed")),true,label+": the document title follows");
    assert.deepStrictEqual(errors,[],label);mock.tracking.projects[0].name=name;
   }finally{if(gate)gate.release();await page.close();}
  }
  row=await setup(browser,html,{width,inactive:true,map:"held"});page=row.page;control=row.control;errors=row.errors;
  try{
   await page.locator('[data-action="assign-frame"]').evaluate(node=>{node.dataset.kept="1";node.focus();});control.map="ok";control.releaseMap();await page.waitForSelector(".project-tabs");
   assert.equal(await page.evaluate(()=>document.activeElement&&document.activeElement.dataset.kept),"1",label+": the frame button keeps the focus when the map arrives");assert.deepStrictEqual(errors,[],label);
  }finally{if(control.releaseMap)control.releaseMap();await page.close();}
  // (3) The device refuses an archive chosen in the export sheet: the refusal is shown, nothing is left unhandled, Export stays usable.
  row=await setup(browser,html,{width,inactive:true});page=row.page;errors=row.errors;
  try{
   await page.route("http://local.test/api/tracking",route=>{const request=route.request();if(request.method()==="POST"&&request.postDataJSON().action==="archive_project")return route.fulfill({status:409,contentType:"application/json",body:JSON.stringify({error:"recording_active",message:"Synthetic refusal"})});return route.fallback();});
   await page.locator(EXPORT).click();await page.locator('.project-sheet [data-project-action="archive"]').click();
   await page.locator("dialog.action-sheet[open] button[type=submit]").click();
   await page.waitForFunction(()=>[...document.querySelectorAll("#feedback-dock .feedback-item.critical")].some(node=>node.textContent.includes("Synthetic refusal")));
   assert.equal(await page.locator("#feedback-dock .feedback-item.critical").count(),1,label+": the refusal is shown once");assert.equal(await page.evaluate(()=>location.hash),"#projects/p1",label);
   assert.deepStrictEqual(await page.locator(EXPORT).evaluate(node=>[node.dataset.state,node.disabled]),["ready",false],label+": Export stays usable");
   await page.locator(EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
   await page.waitForTimeout(100);assert.deepStrictEqual(errors,[],label+": no unhandled rejection");
  }finally{await page.close();}
 }
}
// The same form in any language and theme (the state word is checked per language by loadingPresentation).
async function assertLoadingPresentationAny(page,label){await page.waitForSelector(STATUS+'[data-project-map-status="loading"] '+CANCEL+":visible");assert.deepStrictEqual(await audits.auditStateForm(page,STATUS),[],label+" state form");await check(page,label);}
// Task 3.1 (#117 unit 3): the map carries only zoom, centre, fit and a "Layers" menu (lines, points, receiver, targets,
// imagery); a simplified map says so in a note inside the map, not in the information column.
const mapParts=page=>page.locator(".map-canvas").evaluate(node=>[...node.children].map(child=>child.classList[0]||child.tagName.toLowerCase()));
// At normal text the drawing is the map area: it starts at the canvas top and fills rows 1-4 (down to the legend or the
// imagery credit), and every control lies inside the drawing. Only with enlarged text (relaxed=true) may the map area
// grow taller than the drawing, which is then at most as tall as wide and sits at its bottom (styles/65-map.css): there
// the controls are measured against the area from the canvas top to the drawing's bottom.
const mapOverlaps=(page,relaxed=false)=>page.evaluate(relaxed=>{const box=node=>node.getBoundingClientRect(),drawing=box(document.querySelector(".map-canvas > .survey-map")),canvas=document.querySelector(".project-workspace .map-canvas"),found=[];
 const outer=box(canvas),inner={left:outer.left+canvas.clientLeft,top:outer.top+canvas.clientTop,right:outer.left+canvas.clientLeft+canvas.clientWidth},
  below=[...canvas.querySelectorAll(":scope > .map-legend,:scope > .imagery-attribution")].filter(node=>node.checkVisibility()).map(node=>box(node).top),
  area={left:inner.left,right:inner.right,top:inner.top,bottom:Math.min(outer.top+canvas.clientTop+canvas.clientHeight,...below)};
 if(!relaxed&&["left","right","top","bottom"].some(side=>Math.abs(drawing[side]-area[side])>1))found.push("the drawing does not fill the map area "+JSON.stringify([drawing,area]));
 const map=relaxed?{left:drawing.left,right:drawing.right,top:outer.top,bottom:drawing.bottom}:drawing;
 const controls=[...document.querySelectorAll(".map-tools > button,.map-menu > summary,.map-canvas > .stale-stamp,.map-canvas > .project-map-note")].filter(node=>node.checkVisibility()).map(node=>({name:node.getAttribute("aria-label")||node.className||node.tagName,rect:box(node)}));
 for(const c of controls)if(c.rect.left<map.left-1||c.rect.right>map.right+1||c.rect.top<map.top-1||c.rect.bottom>map.bottom+1)found.push(c.name+" outside the map "+JSON.stringify([c.rect,map]));
 for(let i=0;i<controls.length;i++)for(let j=i+1;j<controls.length;j++){const a=controls[i].rect,b=controls[j].rect;if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1)found.push(controls[i].name+" / "+controls[j].name);}
 return found;},relaxed);
const layerState=page=>page.evaluate(()=>({pressed:[...document.querySelectorAll(".map-layers button")].map(node=>node.getAttribute("aria-pressed")),
 shown:[".map-line",".map-point",".map-position"].map(selector=>[...document.querySelectorAll(".map-canvas "+selector)].filter(node=>!node.hasAttribute("hidden")).length),entries:history.length,hash:location.hash}));
async function mapChrome(browser,html){
 for(const language of ["en","de"])for(const theme of ["light","dark","high-contrast"])for(const width of [320,390,1280]){
  const row=await setup(browser,html,{language,theme,width,inactive:true}),{page,errors}=row,label=["map chrome",language,theme,width].join(" "),texts=dictionary.dictionaries[language];let hold=null;
  await page.route("http://local.test/api/tracking",async route=>{if(route.request().method()==="GET"&&hold)await hold;return route.fallback();});
  try{
   // A cached page with its revalidation held: the stamp is one of the map's parts, beside the tools and the menu.
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");hold=deferred();await openProject(page,"p1");await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="refreshing"]');
   assert.deepStrictEqual(await mapParts(page),["survey-map","map-tools","map-menu","stale-stamp","map-legend","imagery-attribution"],label+": the map's parts in order");
   assert.equal(await page.locator(".map-tools > button").count(),4,label+": four map tools");
   assert.equal(await page.locator(".quality-chip,.map-zoom,.map-menu-state,.project-map-note").count(),0,label+": no chip, zoom display, layer count or note");
   assert.equal((await page.locator(".map-menu > summary").innerText()).trim(),texts["project.layers"],label+": the menu is called Layers");
   assert.deepStrictEqual(await mapOverlaps(page),[],label+": map controls");await check(page,label);
   hold.release();hold=null;
   // The menu holds the three survey layers, the plan targets and the imagery; switching writes no history entry.
   const before=await layerState(page);assert.deepStrictEqual(before.pressed,["true","true","true"],label);assert(before.shown.every(count=>count>0),label+": every layer shown "+JSON.stringify(before.shown));
   await page.locator(".map-menu > summary").click();assert.equal(await page.locator(".map-layers button").count(),3,label);
   for(const selector of ["[data-map-target-toggle]","[data-imagery-toggle]"])assert.equal(await page.locator(".map-menu "+selector).count(),1,label+": "+selector+" in the menu");
   for(const button of await page.locator(".map-layers button").all())await button.click();
   let now=await layerState(page);assert.deepStrictEqual([now.pressed,now.shown],[["false","false","false"],[0,0,0]],label+": every survey layer off");await check(page,label+" layers off");
   await page.locator(".map-menu > summary").click();now=await layerState(page);assert.deepStrictEqual([now.entries,now.hash],[before.entries,before.hash],label+": the menu writes no history entry");
   // The layers stay off after leaving and returning.
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");
   now=await layerState(page);assert.deepStrictEqual([now.pressed,now.shown],[["false","false","false"],[0,0,0]],label+": the layers are kept");
   // A simplified map: the note is in the map, not in the information column.
   await openProject(page,"p3");await page.waitForSelector(".map-canvas > .project-map-note");
   assert.deepStrictEqual((await mapParts(page)).filter(part=>part!=="stale-stamp"),["survey-map","map-tools","map-menu","project-map-note","map-legend","imagery-attribution"],label+": large map parts");
   assert.deepStrictEqual(await page.locator(".map-canvas > .project-map-note").evaluate(node=>[node.getAttribute("role"),node.textContent]),["status",texts["project.map_simplified"]],label+": the note");
   assert.equal(await page.locator(".project-info .project-map-note").count(),0,label);assert(!(await page.locator(".project-info").innerText()).includes(texts["project.map_simplified"]),label+": no note in the information column");
   assert.deepStrictEqual(await mapOverlaps(page),[],label+": large map controls");await check(page,label+" large");
   assert.deepStrictEqual(errors,[],label);
  }finally{if(hold)hold.release();await page.close();}
 }
}
// Fix rounds 1 and 2 (review P2-1; re-review r1 P2 and P3): a simplified map shows its note alone, under the hidden
// stamp of a cached page whose revalidation succeeded, or under a failed stamp with Retry - at normal text and with the
// text enlarged to 150 % and 200 % (every HTML text box scaled, as a phone's text-size setting does). Note, stamp, Retry,
// scale bar, scale label, the four tools and the Layers summary never cover each other; note, stamp and Retry stay in
// the map (at normal text the drawing itself, which fills the map area; enlarged, the area from the canvas top to the
// drawing's bottom); nothing leaves the canvas sideways. Every landmark is asserted present before any geometry is measured, and
// the wording is checked by its own part (mapNoteWording), so a wording fault and a geometry fault each fail on their own.
const enlargeText=(page,factor)=>page.evaluate(factor=>{const nodes=[...document.querySelectorAll("body *")].filter(node=>!(node instanceof SVGElement)),marked=window.__rtkEnlarged||(window.__rtkEnlarged=new WeakSet());
 for(const node of nodes)if(marked.has(node)){node.style.fontSize="";node.style.lineHeight="";}
 const base=nodes.map(node=>{const style=getComputedStyle(node);return[parseFloat(style.fontSize),style.lineHeight];});
 nodes.forEach((node,i)=>{const [size,line]=base[i];marked.add(node);node.style.fontSize=size*factor+"px";if(/px$/.test(line))node.style.lineHeight=parseFloat(line)*factor+"px";});
 return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));},factor);
const mapLandmarks=(page,relaxed)=>page.evaluate(relaxed=>{const shown=node=>Boolean(node)&&node.checkVisibility({visibilityProperty:true}),rect=node=>{const r=node.getBoundingClientRect();return{left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};};
 const canvas=document.querySelector(".project-workspace .map-canvas"),map=document.querySelector(".map-canvas > .survey-map"),note=document.querySelector(".map-canvas > .project-map-note"),stamp=document.querySelector(".map-canvas > .stale-stamp"),retry=stamp&&stamp.querySelector("button"),
  scale=map&&map.querySelector(":scope > .map-scale"),label=map&&map.querySelector(":scope > .map-label"),tools=[...document.querySelectorAll(".map-tools > button")].filter(shown),summary=document.querySelector(".map-menu > summary");
 const present={canvas:shown(canvas),map:shown(map),note:shown(note),stamp:stamp?stamp.dataset.stamp:"none",stampShown:shown(stamp),retry:shown(retry),scale:shown(scale),label:shown(label),tools:tools.length,summary:shown(summary)};
 if(!present.canvas||!present.map||!present.note||!present.scale||!present.label||present.tools!==4||!present.summary)return{present};
 // The scale path's box has no height; widen it by half its stroke on screen.
 const bar=rect(scale),half=parseFloat(getComputedStyle(scale).strokeWidth)*map.getScreenCTM().a/2;bar.top-=half;bar.bottom+=half;bar.height+=2*half;
 const items=[["note",rect(note)],["scale bar",bar],["scale label",rect(label)],["Layers",rect(summary)],...tools.map(tool=>[tool.getAttribute("aria-label"),rect(tool)])];
 if(present.stampShown)items.push(["stamp",rect(stamp)]);if(present.retry)items.push(["Retry",rect(retry)]);
 const r=present.retry&&retry.getBoundingClientRect(),inset=8,corners=r?[[r.left+inset,r.top+inset],[r.right-inset,r.top+inset],[r.left+inset,r.bottom-inset],[r.right-inset,r.bottom-inset],[r.left+r.width/2,r.top+r.height/2]]:[];
 const drawing=rect(map),box=rect(canvas);
 return{present,items,canvas:box,map:relaxed?{left:drawing.left,right:drawing.right,top:box.top,bottom:drawing.bottom}:drawing,overflow:[canvas.scrollWidth,canvas.clientWidth],retryShown:corners.every(([x,y])=>{const hit=document.elementFromPoint(x,y);return Boolean(hit)&&(hit===retry||retry.contains(hit));}),
  hits:corners.map(([x,y])=>{const hit=document.elementFromPoint(x,y);return hit&&(hit.className&&hit.className.baseVal!==undefined?hit.className.baseVal:hit.className||hit.tagName);})};},relaxed);
const intersects=(a,b)=>a.left<b.right-.5&&b.left<a.right-.5&&a.top<b.bottom-.5&&b.top<a.bottom-.5;
function assertMapLandmarks(found,state,label){
 const {present}=found,stamp={alone:"none",fresh:"fresh",failed:"failed"}[state];
 // Presence first: a missing landmark fails here, never passes the geometry below.
 assert.deepStrictEqual(present,{canvas:true,map:true,note:true,stamp,stampShown:state==="failed",retry:state==="failed",scale:true,label:true,tools:4,summary:true},label+": the map's landmarks");
 const {items,map,canvas}=found;
 for(let i=0;i<items.length;i++)for(let j=i+1;j<items.length;j++){const [a,ra]=items[i],[b,rb]=items[j];if(new Set([a,b]).has("stamp")&&new Set([a,b]).has("Retry"))continue;
  assert(!intersects(ra,rb),`${label}: ${a} and ${b} overlap by ${(Math.min(ra.bottom,rb.bottom)-Math.max(ra.top,rb.top)).toFixed(1)} px ${JSON.stringify([ra,rb])}`);}
 for(const [name,item] of items){assert(item.left>=canvas.left-1&&item.right<=canvas.right+1,`${label}: the ${name} leaves the canvas sideways ${JSON.stringify([item,canvas])}`);
  if(["note","stamp","Retry"].includes(name))assert(item.left>=map.left-1&&item.right<=map.right+1&&item.top>=map.top-1&&item.bottom<=map.bottom+1,`${label}: the ${name} lies inside the map ${JSON.stringify([item,map])}`);}
 assert(found.overflow[0]<=found.overflow[1],label+": the canvas overflows sideways "+JSON.stringify(found.overflow));
 if(state==="failed"){const retry=items.find(([name])=>name==="Retry")[1];assert(retry.width>=48-.5&&retry.height>=48-.5,`${label}: Retry is ${retry.width} x ${retry.height}`);assert(found.retryShown,label+": Retry is fully visible "+JSON.stringify(found.hits));}
}
async function mapNoteStamp(browser,html){
 for(const language of ["en","de"])for(const [width,factor] of [[320,1],[390,1],[320,1.5],[320,2]]){
  const row=await setup(browser,html,{language,width,height:844,inactive:true}),{page,errors}=row,label=["map note and stamp",language,width,factor*100+"%"].join(" ");let hold=null;
  await page.route("http://local.test/api/tracking",async route=>{if(route.request().method()==="GET"&&hold){const fail=await hold;if(fail)return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({message:"Synthetic busy"})});}return route.fallback();});
  const measure=async state=>{if(factor!==1)await enlargeText(page,factor);assertMapLandmarks(await mapLandmarks(page,factor!==1),state,label+" "+state);assert.deepStrictEqual(await mapOverlaps(page,factor!==1),[],label+" "+state+": map controls");if(factor===1)await check(page,label+" "+state);};
  const reopen=async fail=>{await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");hold=deferred();await openProject(page,"p3");
   await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="refreshing"]');hold.release(fail);hold=null;};
  try{
   // The note alone (first visit, nothing cached).
   await openProject(page,"p3");await page.waitForSelector(".map-canvas > .project-map-note");await measure("alone");
   // A cached page whose revalidation succeeded: the stamp keeps its (hidden) box.
   await reopen(false);await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="fresh"]',{state:"attached"});await measure("fresh");
   // A cached page whose revalidation failed: the stamp names it and offers Retry.
   await reopen(true);await page.waitForSelector('.map-canvas > .stale-stamp[data-stamp="failed"] button:visible');await measure("failed");
   assert.deepStrictEqual(errors,[],label);
  }finally{if(hold)hold.release();await page.close();}
 }
}
// The note's wording (review P3-3), on its own: the dictionary text, and no number - the map is cut by vertices, not by
// a feature total.
async function mapNoteWording(browser,html){
 for(const language of ["en","de"]){
  const {page,errors}=await setup(browser,html,{language,width:390,inactive:true}),label="map note wording "+language,text=dictionary.dictionaries[language]["project.map_simplified"];
  try{
   await openProject(page,"p3");await page.waitForSelector(".map-canvas > .project-map-note");
   assert.deepStrictEqual(await page.locator(".map-canvas > .project-map-note").evaluate(node=>[node.getAttribute("role"),node.textContent]),["status",text],label+": the note");
   assert(!/\d/.test(text),label+": the note claims no limit: "+text);assert.deepStrictEqual(errors,[],label);
  }finally{await page.close();}
 }
}
// Task 4.1 (S40a): the line detail is a sheet. Two synthetic lines in the map payload shape of tracking/exports.py (no
// created_at); each line read can be held, refused or answered and carries the line's dates.
const LINE_MAP={lines:[{id:"l1",name:"Synthetic line A",state:"finished",vertex_count:11,length_m:24472.83,coordinates:[[800000000,5000000000,100000],[800100000,5000100000,101000]]},
 {id:"l2",name:"Synthetic line B",state:"recording",vertex_count:22,length_m:12.5,coordinates:[[800000000,5000200000,100000],[800100000,5000300000,101000]]}],points:[]};
const lineAnswer=(line,offset)=>({id:line.id,name:line.name,state:line.state,created_at:846720000,finished_at:line.state==="finished"?846720000+3*3600+7*60:null,vertex_count:line.vertex_count,length_m:line.length_m,quality_accepted_count:line.vertex_count-1,quality_total_count:line.vertex_count,legacy_vertex_count:0,warnings:[],vertex_offset:offset,has_more_vertices:offset===0,
 vertices:[{number:offset+1,precision:"e8",fix_status:"RTK_FIXED",satellites:18,hdop:.7,correction_age_sec:1,segment_length_m:offset?1:null,recorded_at_utc:"2026-08-26T11:09:24Z",clock_unsynced:false,receiver_accuracy:{horizontal_sigma_m:.01,altitude_sigma_m:.02}}]});
async function lineSetup(browser,html,variant={}){
 const lines={holds:{},status:{},answers:[]};
 const row=await setup(browser,html,{...variant,before:async(page,mock)=>{mock.mapModel.on=true;mock.mapModel.maps.p1=structuredClone(LINE_MAP);if(variant.name)mock.mapModel.maps.p1.lines[0].name=variant.name;if(variant.app)await variant.app(page);
  await page.route("http://local.test/api/tracking/line**",async route=>{const url=new URL(route.request().url()),id=url.searchParams.get("line_id"),offset=Number(url.searchParams.get("offset")||0),hold=lines.holds[id],line=LINE_MAP.lines.find(item=>item.id===id);
   if(url.pathname!=="/api/tracking/line"||!line)return route.fallback();
   if(hold){delete lines.holds[id];await hold;}lines.answers.push(id+"@"+offset);
   if(lines.status[id])return route.fulfill({status:lines.status[id],contentType:"application/json",body:JSON.stringify({message:"Synthetic line not found"})}).catch(()=>{});
   return route.fulfill({contentType:"application/json",body:JSON.stringify(lineAnswer(line,offset))}).catch(()=>{});});}});
 const {page}=row,until=async(test,label)=>{for(let i=0;i<150;i++){if(await test())return;await page.waitForTimeout(20);}throw new Error(label);};
 return{...row,lines,until,row:id=>page.locator(`.line-row[data-line-id="${id}"]`),facts:()=>page.locator(LINE_SHEET+" .kit-card .data-row b").allInnerTexts(),description:()=>page.locator(LINE_SHEET+" .kit-sheet-content > p:first-child").innerText(),title:()=>page.locator(LINE_SHEET+" h2").innerText(),
  closed:()=>page.waitForSelector("dialog.project-line-sheet",{state:"detached"}),open:()=>page.locator("dialog[open]").count(),selection:()=>page.evaluate(()=>({rows:[...document.querySelectorAll(".line-row.selected")].map(node=>node.dataset.lineId),features:document.querySelectorAll(".map-line.selected").length}))};
}
// line-sheet-ownership: each opening owns its answer; a late answer of a closed or replaced sheet, an ended page or a full map
// answer changes nothing; "Load more" belongs to one opening; a restored line selection opens no sheet and writes no history.
async function lineSheetOwnership(browser,html){
 const f=await lineSetup(browser,html),{page,lines,mock,until}=f,answered=(id,count)=>until(()=>lines.answers.filter(item=>item===id+"@0").length===count,id+" answered "+count);
 try{
  // Answer B before the late answer A.
  let holdA=lines.holds.l1=deferred();
  await f.row("l1").click();await page.waitForSelector(LINE_SHEET);assert.equal(await f.title(),"Synthetic line A");assert.equal(await page.locator(LINE_SHEET+" .kit-progress").count(),1,"A is loading");
  await page.keyboard.press("Escape");await f.closed();
  const holdB=lines.holds.l2=deferred();await f.row("l2").click();await page.waitForSelector(LINE_SHEET);assert.equal(await f.title(),"Synthetic line B");
  // The description takes date and state from the detail answer: the map payload has no date, and the line finished meanwhile.
  assert.equal(await f.description(),"— · running","before the answer: no date known");LINE_MAP.lines[1].state="finished";
  try{holdB.release();await page.waitForSelector(LINE_SHEET+" .kit-card");}finally{LINE_MAP.lines[1].state="recording";}assert.equal((await f.facts())[0],"22");
  assert.equal(await f.description(),"2026-10-31 · finished","after the answer: its date and state");
  holdA.release();await answered("l1",1);await page.waitForTimeout(150);
  assert.equal(await f.title(),"Synthetic line B","the late answer A leaves B");assert.equal((await f.facts())[0],"22");assert.equal(await f.open(),1);
  // "Load more" belongs to this opening: B opened again starts with page 1.
  await page.locator(LINE_SHEET+" details.kit-disclosure > summary").click();assert.equal(await page.locator(LINE_SHEET+" .vertex-row").count(),1);
  await page.locator(LINE_SHEET).getByRole("button",{name:"Load more line points",exact:true}).click();await until(async()=>await page.locator(LINE_SHEET+" .vertex-row").count()===2,"B page 2");
  await page.keyboard.press("Escape");await f.closed();await f.row("l2").click();await page.waitForSelector(LINE_SHEET+" .kit-card");
  assert.equal(await page.locator(LINE_SHEET+" details.kit-disclosure[open]").count(),0,"the line points start folded");assert.equal(await page.locator(LINE_SHEET+" .vertex-row").count(),1,"page 1 from the start");
  await page.keyboard.press("Escape");await f.closed();
  // The late answer A of a closed sheet arrives before the next opening: no sheet appears, B shows B.
  holdA=lines.holds.l1=deferred();await f.row("l1").click();await page.waitForSelector(LINE_SHEET);await page.keyboard.press("Escape");await f.closed();
  holdA.release();await answered("l1",2);await page.waitForTimeout(150);assert.equal(await f.open(),0,"a closed sheet stays closed");
  await f.row("l2").click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal((await f.facts())[0],"22");await page.keyboard.press("Escape");await f.closed();
  // Back key before the answer: Back closes the sheet and stays on the page; the answer after it paints nothing.
  holdA=lines.holds.l1=deferred();await f.row("l1").click();await page.waitForSelector(LINE_SHEET);await page.goBack();await f.closed();
  assert.equal(await page.evaluate(()=>location.hash),"#projects/p1");holdA.release();await answered("l1",3);await page.waitForTimeout(150);assert.equal(await f.open(),0,"back: nothing after the answer");
  // Hidden document and pagehide end the sheet's owner: the answer after them paints nothing.
  for(const end of ["hidden","pagehide"]){holdA=lines.holds.l1=deferred();const count=lines.answers.filter(item=>item==="l1@0").length;await f.row("l1").click();await page.waitForSelector(LINE_SHEET);
   if(end==="hidden")await rebuilt(page,()=>hideAndShow(page));else await page.evaluate(()=>dispatchEvent(new Event("pagehide")));
   await f.closed();holdA.release();await answered("l1",count+1);await page.waitForTimeout(150);assert.equal(await f.open(),0,end+": nothing after the answer");}
  // A full map answer closes an open sheet and clears the selection, also with its read still pending.
  for(const pending of [false,true]){if(pending)holdA=lines.holds.l1=deferred();const count=lines.answers.filter(item=>item==="l1@0").length;
   await f.row("l1").click();await page.waitForSelector(pending?LINE_SHEET:LINE_SHEET+" .kit-card");assert.deepStrictEqual(await f.selection(),{rows:["l1"],features:1});
   mock.mapFullOnDelta=true;mock.mapModel.revision+=1;try{await f.closed();}finally{mock.mapFullOnDelta=false;}
   assert.deepStrictEqual(await f.selection(),{rows:[],features:0},"a full answer clears the selection");assert.equal(await page.evaluate(()=>location.hash),"#projects/p1");
   if(pending){holdA.release();await answered("l1",count+1);await page.waitForTimeout(150);assert.equal(await f.open(),0,"the read of a closed sheet paints nothing");}}
  // The full answer first, then a sheet: it opens as usual.
  await f.row("l2").click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal((await f.facts())[0],"22");await page.keyboard.press("Escape");await f.closed();
  // A stored line selection is restored without a sheet and without a history entry.
  await page.locator(".map-line").first().dispatchEvent("click");await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),"Synthetic line A");await page.keyboard.press("Escape");await f.closed();
  await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");const length=await page.evaluate(()=>history.length);
  await until(async()=>(await f.selection()).features===1,"the stored line is selected again");await page.waitForTimeout(200);
  assert.deepStrictEqual(await f.selection(),{rows:["l1"],features:1});assert.equal(await f.open(),0,"a restored selection opens no sheet");assert.equal(await page.evaluate(()=>history.length),length,"and writes no history entry");
  assert.deepStrictEqual(f.errors,[]);
 }finally{await page.close();}
 console.log("line-sheet-ownership=ok");
}
// line-sheet (390/1280, EN/DE): the row opens one sheet with one history entry; Back closes it; known figures, folded line
// points with "Load more"; "Show on map" keeps the line marked; a refused read stays in the sheet; nothing inline.
async function lineSheet(browser,html){
 for(const language of ["en","de"])for(const width of [390,1280]){
  const f=await lineSetup(browser,html,{language,width}),{page,lines,until}=f,label=language+"-"+width,words=dictionary.dictionaries[language],legacy=text=>language==="de"?dictionary.v2de[text]:text;
  try{
   await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await openProject(page,"p1");const length=await page.evaluate(()=>history.length);
   await f.row("l1").click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),"Synthetic line A",label);
   // #117 follow-up: the finished line's state in the dictionary's wording, the same in the row tag and the sheet's subtitle.
   const finished=words["project.line_finished"],tag=await f.row("l1").locator(".state-tag").textContent();if(language==="de")assert.equal(finished,"abgeschlossen");
   assert.equal(await f.description(),(language==="de"?"31.10.2026":"2026-10-31")+" · "+finished,label+": subtitle");assert.equal(tag,finished,label+": row tag and subtitle agree");
   assert.equal(await f.row("l2").locator(".state-tag").textContent(),words["measuring.running"],label+": recording row tag");
   assert.equal(await page.evaluate(()=>history.length),length+1,label+": one history entry");
   assert.deepStrictEqual(await page.locator(LINE_SHEET+" .kit-card .data-row span").allInnerTexts(),[legacy("Recorded vertices"),words["project.line_length"],words["project.line_duration"],legacy("Accepted quality")],label+" labels");
   assert.deepStrictEqual(await f.facts(),["11",language==="de"?"24472,8 m":"24472.8 m","3 h 07 min","10 / 11"],label+" figures");
   const points=page.locator(LINE_SHEET+" details.kit-disclosure");assert.equal(await points.count(),1);assert.equal(await points.evaluate(node=>node.open),false,label+": line points folded");assert.equal((await points.locator("summary b").innerText()).trim(),words["project.line_points"]);
   await points.locator("summary").click();await page.waitForSelector(LINE_SHEET+" .vertex-row");
   await page.locator(LINE_SHEET).getByRole("button",{name:legacy("Load more line points"),exact:true}).click();await until(async()=>await page.locator(LINE_SHEET+" .vertex-row").count()===2,label+" more");
   assert.equal(await page.locator("#app-main .line-detail,#app-main .line-quality,#app-main .vertex-row").count(),0,label+": nothing inline");
   if(width===1280){const box=await page.locator(LINE_SHEET).boundingBox(),view=page.viewportSize();assert(box.width<=520,label+" sheet width "+box.width);assert(Math.abs(box.y-(view.height-box.y-box.height))<=2,label+" centred");}
   await check(page,label+" line sheet");
   await page.goBack();await f.closed();assert.equal(await page.evaluate(()=>location.hash),"#projects/p1",label+": Back closes the sheet");assert.deepStrictEqual(await f.selection(),{rows:["l1"],features:1});
   await f.row("l2").click();await page.waitForSelector(LINE_SHEET+" .kit-card");await page.locator(LINE_SHEET).getByRole("button",{name:words["project.line_show"],exact:true}).click();await f.closed();
   assert.deepStrictEqual(await f.selection(),{rows:["l2"],features:1},label+": Show on map keeps the line marked");assert.equal(await page.evaluate(()=>location.hash),"#projects/p1");
   lines.status.l1=404;await f.row("l1").click();await page.waitForSelector(LINE_SHEET+" .notice.critical");assert.equal(await page.locator(LINE_SHEET+" .notice.critical").innerText(),"Synthetic line not found");assert.equal(await page.evaluate(()=>location.hash),"#projects/p1",label+": no page change");delete lines.status.l1;
   await page.keyboard.press("Escape");await f.closed();await page.goBack();await page.waitForSelector(".project-list");assert.equal(await page.evaluate(()=>location.hash),"#projects",label+": Back again leaves the page");
   assert.deepStrictEqual(f.errors,[]);
  }finally{await page.close();}
 }
 console.log("line-sheet=ok");
}
// line-sheet-missing (R-259 P2-1): a project that goes missing while a line sheet reads ends the sheet and its reader, in a
// mount with list metadata (its tracking read) and in a cached view (its revalidation); the late line answer changes nothing.
async function lineSheetMissing(browser,html){
 for(const entry of ["mount","revalidation"]){
  const f=await lineSetup(browser,html),{page,lines,mock,until}=f,aborted=[];let held=null;
  page.on("requestfailed",request=>{if(new URL(request.url()).pathname==="/api/tracking/line")aborted.push(request.url());});
  try{
   await page.evaluate(()=>location.hash="projects");if(entry==="mount")await page.reload();
   await page.waitForSelector(".project-list");await page.waitForTimeout(300);held=mock.holdTracking();
   await page.evaluate(()=>location.hash="projects/p1");await page.waitForSelector(".project-tabs");
   const hold=lines.holds.l1=deferred();await f.row("l1").click();await page.waitForSelector(LINE_SHEET+" .kit-progress");
   const removed=mock.tracking.projects.find(item=>item.id==="p1");mock.tracking.projects=mock.tracking.projects.filter(item=>item!==removed);held.release();
   await page.waitForSelector("#app-main .empty-state h2");
   await until(async()=>await f.open()===0,entry+": the missing project closes the line sheet");
   await until(async()=>aborted.length===1,entry+": the line read is aborted");
   const shown=await page.locator("#app-main").innerText();hold.release();await until(()=>lines.answers.includes("l1@0"),entry+" answered");await page.waitForTimeout(150);
   assert.equal(await f.open(),0,entry+": the late answer opens nothing");assert.equal(await page.locator("#app-main").innerText(),shown,entry+": the late answer changes nothing");
   assert.equal(await page.locator("#app-main .empty-state h2").innerText(),"Project not found");assert.deepStrictEqual(f.errors,[]);
  }finally{if(held)held.release();mock.trackingHold=null;await page.close();}
 }
 console.log("line-sheet-missing=ok");
}
// line-sheet-focus (R-259 P2-3): closing a sheet returns focus by line id: to the current map node for a sheet opened from the
// map (opening redraws the map), to the current row when a delta replaced the rows while the sheet was open.
async function lineSheetFocus(browser,html){
 const f=await lineSetup(browser,html),{page,mock,until}=f,focused=()=>page.evaluate(()=>{const node=document.activeElement;return{row:node.matches(".line-row")?node.dataset.lineId:null,map:[...document.querySelectorAll(".map-line")].indexOf(node)};});
 try{
  await page.locator(".map-line").first().click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),"Synthetic line A");
  await page.keyboard.press("Escape");await f.closed();assert.deepStrictEqual(await focused(),{row:null,map:0},"map, Escape: the current map node of line A");
  await page.locator(".map-line").nth(1).click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),"Synthetic line B");
  await page.locator(LINE_SHEET).getByRole("button",{name:"Show on map",exact:true}).click();await f.closed();assert.deepStrictEqual(await focused(),{row:null,map:1},"map, Show on map: the current map node of line B");
  await f.row("l2").focus();await page.keyboard.press("Enter");await page.waitForSelector(LINE_SHEET+" .kit-card");
  await page.evaluate(()=>{document.querySelector('.line-row[data-line-id="l2"]').dataset.old="1";});mock.mapModel.revision+=1;
  await until(()=>page.evaluate(()=>!document.querySelector('.line-row[data-line-id="l2"]').dataset.old),"a delta replaces the rows");assert.equal(await f.open(),1,"a delta keeps the sheet");
  await page.keyboard.press("Escape");await f.closed();assert.deepStrictEqual(await focused(),{row:"l2",map:-1},"replaced row: the current row of line B");
  assert.deepStrictEqual(f.errors,[]);
 }finally{await page.close();}
 console.log("line-sheet-focus=ok");
}
// line-sheet-keys (R-261): Enter and Space on a focused map line open the sheet, and the same key press leaves it open (no
// scroll by Space); Escape and Close return focus to the current map node of that line.
async function lineSheetKeys(browser,html){
 const f=await lineSetup(browser,html,{height:600}),{page}=f,mapNode=()=>page.evaluate(()=>[...document.querySelectorAll(".map-line")].indexOf(document.activeElement)),
  scrolled=()=>page.evaluate(()=>[scrollX,scrollY,...[...document.querySelectorAll("*")].filter(node=>node.scrollTop||node.scrollLeft).map(node=>node.className+":"+node.scrollTop+":"+node.scrollLeft)].join()),frames=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
 try{
  for(const [index,key,close] of [[0,"Enter","Escape"],[1,"Space","button"]]){const label=key+" on map line "+index,title=LINE_MAP.lines[index].name;
   await page.locator(".map-line").nth(index).focus();assert.equal(await mapNode(),index,label+": focused");const before=await scrolled();
   await page.keyboard.press(key);await frames();
   assert.equal(await page.locator("dialog.project-line-sheet[open]").count(),1,label+": the sheet is open after the key press");
   await page.waitForSelector(LINE_SHEET+" .kit-card");await frames();assert.equal(await page.locator("dialog.project-line-sheet[open]").count(),1,label+": and stays open");
   assert.equal(await f.title(),title,label);if(key==="Space")assert.equal(await scrolled(),before,label+": the page did not scroll");
   if(close==="Escape")await page.keyboard.press("Escape");else await page.locator(LINE_SHEET).getByRole("button",{name:"Close",exact:true}).click();
   await f.closed();assert.equal(await mapNode(),index,label+", "+close+": focus on the current map node of the line");}
  assert.deepStrictEqual(f.errors,[]);
 }finally{await page.close();}
 console.log("line-sheet-keys=ok");
}
// line-sheet-gone (R-261): the line is gone when its sheet closes (a delta refresh removed it while the sheet was open) →
// focus goes to the Lines tab. The device's delta has no line removal (mergeMapDelta), so the served app.js drops the line
// named by window.__rtkDropLine after merging a delta.
async function lineSheetGone(browser,html){
 const merged="map=mergeMapDelta(map,answer);",app=async page=>page.route(url=>url.pathname==="/app.js",route=>{const source=fs.readFileSync(path.resolve(__dirname,"../../app.js"),"utf8");assert.equal(source.split(merged).length,2,"one delta merge in app.js");
  return route.fulfill({contentType:"text/javascript",body:source.replace(merged,merged+'if(answer&&answer.delta&&window.__rtkDropLine)map.lines=map.lines.filter(line=>line.id!==window.__rtkDropLine);')});});
 const f=await lineSetup(browser,html,{app}),{page,mock,until}=f;
 try{
  await f.row("l2").click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),"Synthetic line B");
  await page.evaluate(()=>{window.__rtkDropLine="l2";});mock.mapModel.revision+=1;await until(async()=>await f.row("l2").count()===0,"a delta removes line B");assert.equal(await f.open(),1,"the delta keeps the sheet");
  await page.keyboard.press("Escape");await f.closed();
  assert.deepStrictEqual(await page.evaluate(()=>{const node=document.activeElement;return[node.getAttribute("role"),node.dataset.projectTab||null];}),["tab","lines"],"line gone: focus on the Lines tab");
  assert.deepStrictEqual(f.errors,[]);
 }finally{await page.close();}
 console.log("line-sheet-gone=ok");
}
// line-sheet-long-name (R-259 P2-4): an allowed 80-character name without a break point wraps in the sheet heading at 390 and
// 1280 px: nothing in the sheet overflows it or the page, and the close control stays visible inside the viewport.
async function lineSheetLongName(browser,html){
 for(const width of [390,1280]){
  const name="W".repeat(80),f=await lineSetup(browser,html,{width,name}),{page}=f,label="long name "+width;
  try{
   await f.row("l1").click();await page.waitForSelector(LINE_SHEET+" .kit-card");assert.equal(await f.title(),name,label);
   const audit=await page.evaluate(selector=>{const dialog=document.querySelector(selector),box=dialog.getBoundingClientRect(),name=el=>el.tagName.toLowerCase()+[...el.classList].map(c=>"."+c).join(""),wide=[];
    for(const el of [dialog,...dialog.querySelectorAll("*")]){const rect=el.getBoundingClientRect();if(rect.width&&(rect.left<box.left-1||rect.right>box.right+1)||el.clientWidth>0&&el.scrollWidth>el.clientWidth+1)wide.push(name(el));}
    return{wide,page:document.documentElement.scrollWidth-innerWidth};},LINE_SHEET);
   assert.deepStrictEqual(audit,{wide:[],page:0},label+": no horizontal overflow");
   const close=page.locator(LINE_SHEET).getByRole("button",{name:"Close",exact:true}),view=page.viewportSize();assert(await close.isVisible(),label+": close control visible");
   const box=await close.boundingBox();assert(box.x>=0&&box.x+box.width<=view.width&&box.y>=0&&box.y+box.height<=view.height,label+": close control inside the viewport "+JSON.stringify(box));
   await close.click();await f.closed();assert.deepStrictEqual(f.errors,[]);
  }finally{await page.close();}
 }
 console.log("line-sheet-long-name=ok");
}
// RTK_PROJECT_ONLY=name,name runs single parts while developing; the suite itself always runs all of them.
const parts={loadingPresentation,frame:(browser,html)=>require("./lib/project-frame-preview").run(browser,html,setup),behavior,ownership,tabs,chrome,layout,pointDe,largeProject,transitions,mapChrome,mapNoteWording,mapNoteStamp,lineSheet,lineSheetOwnership,lineSheetMissing,lineSheetFocus,lineSheetKeys,lineSheetGone,lineSheetLongName,matrix};
async function main(){const {chromium}=require("playwright"),browser=await chromium.launch(),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),only=process.env.RTK_PROJECT_ONLY;try{for(const [name,part] of Object.entries(parts))if(only?only.split(",").includes(name):name!=="matrix"||!process.env.RTK_PROJECT_BEHAVIOR_ONLY)await part(browser,html);}finally{await browser.close();}console.log(only?"project-detail-parts="+only:"project-detail=ok");}
module.exports={main,setup,behavior,ownership,tabs,chrome,layout,pointDe,largeProject,transitions,mapChrome,mapNoteWording,mapNoteStamp,lineSheet,lineSheetOwnership,lineSheetMissing,lineSheetFocus,lineSheetKeys,lineSheetGone,lineSheetLongName,matrix,loadingPresentation,assertLoadingPresentation,...require("./lib/visual").splitVisualStates(pendingVisualStates,["project.small-active","project.line-detail"])};if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
