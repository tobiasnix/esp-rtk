// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./lib/mock-board"),audits=require("./lib/audits"),visual=require("./lib/visual");
const HOOK='globalThis.deviceTest={store,acceptLive,renderRoute,resolveRoute,liveBindings,liveDialogChecks,stale:()=>{liveAt=performance.now()-60000;tickFreshness();}};';
const READY='.device-page[data-ready="true"]';
// #118 E2 (R-191, as 497c7fc): a closed sheet removes its history entry with history.back() from its close event, a task
// after the dialog closed; wait until that back has landed, or a reload or navigation right after lands in it and Chromium drops it.
async function closeSheet(page){await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));}
// One held answer: arrived resolves when the request reached the mock, release lets it go on.
function gate(){const hold={};hold.arrived=new Promise(resolve=>{hold.arrive=resolve;});hold.promise=new Promise(resolve=>{hold.release=resolve;});hold.fn=()=>{hold.arrive();return hold.promise;};return hold;}
// R-256/R-257: the current jump entry is semibold; that must not resize the desktop jump column, or every section (and the
// feedback flow anchor) moves sideways while scrolling. Each of the five entries is made current and checked before its measurement.
const JUMPS=["status","connections","access","display","maintenance"];
async function assertSteadyJumpColumn(page,language){
 await page.evaluate(l=>RtkI18n.setLanguage(l),language);await page.waitForSelector(READY);
 const rows=await page.evaluate(()=>{const bar=document.querySelector(".kit-jump"),first=document.querySelector('[data-section="status"]');return bar.kitModel().items.map(item=>{bar.update({value:item.id});return{id:item.id,buttons:[...bar.children].map(node=>node.dataset.jump),current:[...bar.querySelectorAll('[aria-current="location"]')].map(node=>node.dataset.jump),left:first.getBoundingClientRect().left};});});
 assert.deepEqual(rows.map(row=>[row.id,row.buttons,row.current]),JUMPS.map(id=>[id,JUMPS,[id]]),`desktop ${language}: five jump entries, the measured one is the only current entry`);
 const lefts=rows.map(row=>row.left);
 assert(Math.max(...lefts)-Math.min(...lefts)<0.5,`desktop ${language}: the sections move sideways with the current jump entry (${lefts.join(", ")})`);
}
// R-257: the regular face can arrive after the semibold one (font-display:swap, independent faces) or never; while it renders in
// the fallback font the regular label may be the wider one, so the column must not depend on which entry is current then either.
async function regularFaceMissing(browser,html){
 const mock=fixture(html),context=await browser.newContext({viewport:{width:1280,height:900}}),page=await context.newPage(),errors=[];page.on("pageerror",error=>errors.push(error.message));
 await context.route("http://local.test/**",route=>new URL(route.request().url()).pathname==="/fonts/fira-sans-400.woff2"?route.abort("failed"):mock.fixture(route));
 try{
  await page.goto("http://local.test/#device");await page.waitForSelector(READY);await page.evaluate(()=>document.fonts.ready);
  assert.deepEqual(await page.evaluate(()=>[...document.fonts].filter(face=>face.family.replace(/"/g,"")==="RTK Sans").map(face=>face.weight+":"+face.status).sort()),["400:error","600:loaded"],"only the semibold face is loaded");
  for(const language of["en","de"])await assertSteadyJumpColumn(page,language);
  const labels=await page.evaluate(()=>document.querySelector(".kit-jump").kitModel().items.map(item=>item.label)),bar=page.locator(".kit-jump");
  assert.deepEqual(await bar.locator("button").evaluateAll(nodes=>nodes.map(node=>node.textContent)),labels,"the reserved copies add no text");
  for(const label of labels)assert.equal(await bar.getByRole("button",{name:label,exact:true}).count(),1,"accessible name is the label only: "+label);
  assert.deepEqual(errors,[]);
 }finally{await context.close();}
}
// #118 E1: the device page as one page. Every asynchronous path is run in both orders (answer first, end first).
async function pageCases(t){
 const {page,mock,count,open,errors}=t,text=key=>page.evaluate(key=>RtkI18n.t(key),key);
 const enter=async(hash="device/status")=>{await page.evaluate(hash=>{location.hash=hash;},hash);await page.waitForSelector(READY);};
 const leave=async()=>{await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");};
 const step=async(name,fn)=>{try{await fn();}catch(error){error.message=name+": "+error.message;throw error;}};
 const sections=()=>page.locator(".device-page > section[data-section]").evaluateAll(nodes=>nodes.map(node=>node.dataset.section));
 await step("page fills all sections once and marks ready",async()=>{
  await open("projects");const before={status:count("/status"),config:count("/api/config")};await enter("device");
  assert.deepEqual(await sections(),["status","connections","access","display","maintenance"]);
  assert.deepEqual([count("/status")-before.status,count("/api/config")-before.config],[1,1],"two reads for the whole page");
  for(const path of ["/changelog.txt","/api/access","/api/label","/qr.js"])assert.equal(count(path),0,path+" is not read on entry");
  assert.deepEqual(await page.locator(".device-page > section").evaluateAll(nodes=>nodes.map(node=>{const heading=node.querySelector(":scope > h2");return node.getAttribute("aria-labelledby")===heading.id&&heading.textContent.trim().length>0;})),[true,true,true,true,true]);
  assert.deepEqual(await page.evaluate(()=>[document.querySelector("#view-title").textContent,document.querySelector("#app").dataset.shellRoot,document.querySelector("#view-back").checkVisibility(),document.querySelectorAll('a.header-link[href="/#device/diagnostics"]').length]),[await text("app.device"),"true",false,1],"device header");
  assert.deepEqual(await page.locator(".kit-jump button").evaluateAll(nodes=>nodes.map(node=>node.dataset.jump)),["status","connections","access","display","maintenance"]);
 });
 await step("leaving during the first read leaves no binding and no content",async()=>{
  await leave();const bindings=await page.evaluate(()=>deviceTest.liveBindings.size+deviceTest.liveDialogChecks.size);
  for(const held of ["status","config"]){
   const hold=gate();t.hold[held]=hold.fn;await page.evaluate(()=>{location.hash="device";});await hold.arrived;
   await leave();hold.release();await page.waitForTimeout(150);
   assert.equal(await page.locator(".device-page,.device-section").count(),0,held+": no page content after leaving");
   assert.equal(await page.evaluate(()=>deviceTest.liveBindings.size+deviceTest.liveDialogChecks.size),bindings,held+": no binding survives");
   assert.equal(await page.evaluate(()=>location.hash),"#projects");
  }
 });
 await step("early jump during held /status lands after the mount",async()=>{
  for(const held of ["status","config"]){
   await leave();const hold=gate();t.hold[held]=hold.fn;await page.evaluate(()=>{location.hash="device";});await hold.arrived;
   await page.waitForSelector(".device-page");
   const before=await page.evaluate(()=>{window.__devicePage=document.querySelector(".device-page");window.__hashChanges=0;window.__countHash=()=>window.__hashChanges++;addEventListener("hashchange",window.__countHash);return history.length;}),reads=count("/status");
   await page.locator('.kit-jump [data-jump="status"]').click();await page.waitForTimeout(80);
   assert.equal(await page.evaluate(()=>location.hash),"#device",held+": no hash while the mount reads");
   hold.release();await page.waitForSelector(READY);await page.waitForFunction(()=>location.hash==="#device/status");
   assert.deepEqual(await page.evaluate(()=>{removeEventListener("hashchange",window.__countHash);return[window.__devicePage===document.querySelector(".device-page"),window.__hashChanges,history.length];}),[true,0,before],held+": the hash is written in place, without a navigation");
   await page.waitForTimeout(150);assert.equal(count("/status"),reads,held+": no second mount");
   assert.equal(await page.locator('.kit-jump [aria-current="location"]').getAttribute("data-jump"),"status");
  }
 });
 await step("early jump then leave writes no hash",async()=>{
  await leave();const hold=gate();t.hold.status=hold.fn;await page.evaluate(()=>{location.hash="device";});await hold.arrived;await page.waitForSelector(".device-page");
  await page.locator('.kit-jump [data-jump="status"]').click();await leave();hold.release();await page.waitForTimeout(200);
  assert.equal(await page.evaluate(()=>location.hash),"#projects");assert.equal(await page.locator(".device-page").count(),0);
 });
 await step("jump",async()=>{
  await open("device");await page.waitForSelector(READY);await page.setViewportSize({width:390,height:500});
  const before=await page.evaluate(()=>{window.__pushes=0;const push=history.pushState;history.pushState=function(...args){window.__pushes++;return push.apply(this,args);};window.__devicePage=document.querySelector(".device-page");return history.length;}),reads=count("/status");
  await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
  await page.locator('.kit-jump [data-jump="status"]').click();
  await page.evaluate(()=>new Promise(resolve=>{let last=-1,stable=0;const tick=()=>{stable=scrollY===last?stable+1:0;last=scrollY;stable>=5?resolve():requestAnimationFrame(tick);};tick();}));
  const state=await page.evaluate(()=>{const section=document.querySelector('[data-section="status"]'),header=document.querySelector(".app-header"),bar=document.querySelector(".kit-jump"),stuck=node=>["sticky","fixed"].includes(getComputedStyle(node).position),top=section.getBoundingClientRect().top,covered=Math.max(0,stuck(header)?header.getBoundingClientRect().bottom:0,getComputedStyle(bar).flexDirection==="row"?bar.getBoundingClientRect().bottom:0);
   return{hash:location.hash,focused:document.activeElement===section,visible:top>=covered-1,close:top<=covered+40,history:history.length,pushes:window.__pushes,same:window.__devicePage===document.querySelector(".device-page")};});
  assert.deepEqual(state,{hash:"#device/status",focused:true,visible:true,close:true,history:before,pushes:0,same:true});
  assert.equal(count("/status"),reads,"a jump reads nothing");
  // Every section jump writes its hash in place: no history entry, the section focused, the same page root (five cases).
  const jumped=[];
  for(const id of ["connections","access","display","maintenance","status"]){await page.locator('.kit-jump [data-jump="'+id+'"]').click();await page.waitForFunction(id=>location.hash==="#device/"+id,id);
   assert.deepEqual(await page.evaluate(id=>({focused:document.activeElement===document.querySelector('[data-section="'+id+'"]'),history:history.length,pushes:window.__pushes,same:window.__devicePage===document.querySelector(".device-page")}),id),{focused:true,history:before,pushes:0,same:true},id);jumped.push(id);}
  assert.equal(jumped.length,5,"all five jumps ran");assert.equal(count("/status"),reads,"jumps read nothing");
  assert.equal(await page.evaluate(()=>window.__devicePage===document.querySelector(".device-page")),true);
  await page.setViewportSize({width:390,height:900});
  // A direct call keeps its hash and focuses the section.
  await open("device/status");await page.waitForSelector(READY);assert.equal(await page.evaluate(()=>location.hash),"#device/status");assert(await page.evaluate(()=>document.activeElement===document.querySelector('[data-section="status"]')));
  await page.evaluate(()=>{location.hash="device/status";});await page.waitForFunction(()=>location.hash==="#device/status");await page.waitForSelector(READY);
 });
 await step("a failed status read keeps the page, its access section and sign-out",async()=>{
  t.set.failStatus(true);await open("device");
  assert.deepEqual(await page.evaluate(()=>({ready:Boolean(document.querySelector('.device-page[data-ready="true"]')),signout:document.querySelectorAll('main [data-shell-signout]').length,access:Boolean(document.querySelector('[data-section="access"] [data-group="access"]')),notice:Boolean(document.querySelector('[data-section="status"] [data-notice="status-unavailable"]'))})),{ready:true,signout:1,access:true,notice:true},"after the final failed read");
  t.set.failStatus(false);await page.locator('[data-section="status"]').getByRole("button",{name:"Try again",exact:true}).click();await page.waitForFunction(()=>document.querySelector('[data-section="status"]').innerText.includes("VTEST"));
  assert.deepEqual(errors,[]);
 });
 await step("status rows are words and numbers",async()=>{
  await open("device");await page.waitForSelector(READY);await page.evaluate(()=>RtkI18n.setLanguage("en"));await page.waitForSelector(READY);
  const status=page.locator('[data-section="status"]'),row=key=>status.locator(".data-row").filter({hasText:new RegExp("^"+key)});
  assert.equal(await status.locator(".kit-mark:visible,.kit-hero").count(),0,"no bare state marks");
  const words=await status.innerText();
  for(const part of ["VTEST","RTK-TEST","Quectel LC29H","GPS FIX · 12 satellites","2 min 0 s · 192.0.2.1","0.6 / 1.0 MB free · survey data 1 %","2 errors since the start"])assert(words.includes(part),part+" in "+words);
  assert(!/\?|undefined|null/.test(words),words);
  assert.equal(await status.locator("[data-changelog]").count(),1);assert.equal(await status.locator("[data-changelog][open]").count(),0);assert.equal(count("/changelog.txt"),0);
  await page.evaluate(()=>deviceTest.stale());
  for(const key of ["GNSS","Storage"])assert((await row(key).locator("b").innerText()).startsWith("Last: "),key+" is marked as last seen");
  await page.evaluate(()=>{const live=deviceTest.store.state.live;window.__deviceSaved=live;deviceTest.acceptLive({...live,current_fix:{...live.current_fix,sats:null},board:{fs_total_bytes:1000000,fs_free_bytes:null},capacity:{percent:null}});});
  assert((await row("Storage").innerText()).includes("— / 1.0 MB free · survey data — %"));assert((await row("GNSS").innerText()).includes("— satellites"));
  assert(!(await row("Storage").innerText()).includes(await text("stakeout.error.storage_reserve")),"unknown free space is not low");
  await page.evaluate(()=>{const live=window.__deviceSaved;deviceTest.acceptLive({...live,current_fix:{...live.current_fix},board:{fs_total_bytes:1000000,fs_free_bytes:1000}});});
  assert((await row("Storage").innerText()).includes(await text("stakeout.error.storage_reserve")),"low storage is said in words");
  await page.evaluate(()=>{deviceTest.acceptLive({...window.__deviceSaved,current_fix:{...window.__deviceSaved.current_fix}});delete window.__deviceSaved;});
  const mutations=await page.evaluate(async()=>{let count=0;const observer=new MutationObserver(records=>count+=records.length);observer.observe(document.querySelector("main"),{subtree:true,attributes:true,childList:true,characterData:true});for(const paint of deviceTest.liveBindings)paint();for(const paint of deviceTest.liveBindings)paint();await Promise.resolve();observer.disconnect();return count;});assert.equal(mutations,0,"equal live presentation preserves DOM");
  const beforeStatus=count("/status");await page.waitForTimeout(5200);assert.equal(count("/status"),beforeStatus,"no status polling owner");
 });
 await step("safe mode names state, cause and one action",async()=>{
  const system=mock.status.system,stats=mock.status.stats;
  for(const language of ["en","de"]){
   mock.status.system={...system,safe_mode:true,boot_count:5};await open("device");await page.waitForSelector(READY);await page.evaluate(language=>RtkI18n.setLanguage(language),language);await page.waitForSelector(READY);
   const form=page.locator('[data-section="status"] [data-state-form]');assert.equal(await form.count(),1);assert.deepEqual(await audits.auditStateForm(page),[]);
   assert.equal(await form.locator('[data-part="state"]').innerText(),await text("device.safe_mode"));assert((await form.locator('[data-part="cause"]').innerText()).includes("5"));
   assert.equal(await form.locator('a[href="/#device/diagnostics/log"]').count(),1);
   mock.status.system=system;mock.status.stats={...stats,storage_reset:{op:"append",errno:28,streak:1}};await open("device");await page.waitForSelector(READY);
   assert.deepEqual(await audits.auditStateForm(page),[]);assert.equal(await form.locator('[data-part="state"]').innerText(),await text("device.storage_reset"));assert((await form.locator('[data-part="cause"]').innerText()).includes("append"));
   mock.status.stats={...stats,storage_reset:{op:"append",errno:5,streak:1}};await open("device");await page.waitForSelector(READY);assert((await form.locator('[data-part="cause"]').innerText()).includes("5"));
   assert.deepEqual(await audits.auditTargets(page),[],"state form targets");assert.deepEqual(await audits.auditContrast(page,"main *"),[],"state form contrast");
   mock.status.stats=stats;
  }
  await page.evaluate(()=>RtkI18n.setLanguage("en"));await open("device");await page.waitForSelector(READY);assert.equal(await page.locator("[data-state-form]").count(),0);
 });
 await step("diagnostics count keeps its badge",async()=>{await assertDiagnosticCount(page,2);});
 await step("page layout",async()=>{
  for(const {width,theme,language} of visual.matrix()){
   await page.setViewportSize({width,height:900});await page.evaluate(([t,l])=>{RtkI18n.setTheme(t);RtkI18n.setLanguage(l);},[theme,language]);await page.waitForSelector(READY);
   audits.assertLayout(await audits.layoutAudit(page),`${width}/${theme}/${language}`);assert.deepEqual(await audits.auditTargets(page),[],"targets");assert.deepEqual(await audits.auditContrast(page,"main *"),[],"contrast");
  }
  await page.setViewportSize({width:1280,height:900});await page.waitForSelector(READY);
  assert.deepEqual(await page.evaluate(()=>{const bar=document.querySelector(".kit-jump").getBoundingClientRect(),first=document.querySelector('[data-section="status"]').getBoundingClientRect();return[getComputedStyle(document.querySelector(".kit-jump")).flexDirection,bar.right<=first.left+1,Math.abs(bar.top-first.top)<=24];}),["column",true,true],"desktop: the jump bar is a column beside the sections");
  for(const language of["en","de"])await assertSteadyJumpColumn(page,language);
  await page.setViewportSize({width:390,height:900});await page.evaluate(()=>{RtkI18n.setTheme("light");RtkI18n.setLanguage("en");});await page.waitForSelector(READY);
  assert.deepEqual(await audits.auditFocus(page,8),[],"page keyboard focus");assert.deepEqual(errors,[]);
 });
}
function fixture(html){const mock=createMockBoard({html});Object.assign(mock.status,{wifi:{role:"fallback",profile:"network-2",unseen:["network-1"],scan_age_sec:120},log_counts:{total:4,error:2,warn:1,info:1,debug:0}});Object.assign(mock.status.stats,{ntrip_state:"streaming",ntrip_endpoint:"fallback"});mock.live.network={ntrip_state:"streaming",ntrip_attempt:null,ntrip_error_age_sec:null,ntrip_trial:null};return mock;}
// Connections (task 1.2): words from the live packet, everything read once from /status marked as seen at page load.
async function connectionCases(t){
 const {page,mock,count,open,errors}=t,text=key=>page.evaluate(key=>RtkI18n.t(key),key);
 const enter=async(hash="device/connections")=>{await page.evaluate(hash=>{location.hash=hash;},hash);await page.waitForSelector(READY);};
 const leave=async()=>{await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");};
 const step=async(name,fn)=>{try{await fn();}catch(error){error.message=name+": "+error.message;throw error;}};
 const section=page.locator('[data-section="connections"]'),row=focus=>section.locator('a[href="/#device/connections/edit/'+focus+'"]'),word=focus=>row(focus).locator(".kit-row-status > span:last-child"),mark=focus=>row(focus).locator(".kit-row-status").getAttribute("data-state");
 const stats=mock.status.stats,board=mock.status.board,network=mock.live.network,wire=JSON.parse(fs.readFileSync("tests/fixtures/m3_live_wire_v2.json","utf8")).wire;
 const loadedAs=async value=>(await text("device.at_load")).replace("{value}",value),isLoaded=async value=>value.startsWith((await text("device.at_load")).split("{value}")[0]);
 await step("connections show a live word and load-time details",async()=>{
  mock.status.stats={...stats,access_state:"ONLINE",ap_ip:"192.0.2.129"};mock.status.board={...board,ap_clients:1};mock.live.network={...network,access_state:"ONLINE"};
  await open("projects");const reads={access:count("/api/access"),label:count("/api/label"),qr:count("/qr.js")};await enter();
  for(const language of ["en","de"]){
   await page.evaluate(language=>RtkI18n.setLanguage(language),language);await page.waitForSelector(READY);await row("wifi").waitFor();
   assert.equal(await section.locator('a[href="/#device/connections/edit"]').count(),1,"one way into the editor");assert.equal(await section.locator("button").count(),0,"no row without a target");
   assert.equal(await word("wifi").innerText(),await text("ui.guided_step_connected"));assert.equal(await mark("wifi"),"ok");
   assert.equal(await row("wifi").locator("small").first().innerText(),await loadedAs(["Field",await text("device.fallback"),"-55 dBm"].join(" · ")),"network, role and RSSI are load-time facts");
   assert(await isLoaded(await section.locator("p.muted").innerText()),"networks not found are a load-time fact");assert((await section.locator("p.muted").innerText()).includes("Field"));
   assert.equal(await word("ntrip").innerText(),await text("device.streaming"));assert.equal(await mark("ntrip"),"ok");
   assert.equal(await word("fallback").innerText(),await loadedAs(await text("device.active")),"the fallback caster in use is a load-time fact");
   assert.equal(await section.locator(".data-row b").innerText(),await loadedAs((await text("device.hotspot_on")).replace("{ip}","192.0.2.129").replace("{n}","1")),"hotspot facts are load-time facts");
  }
  await page.evaluate(()=>RtkI18n.setLanguage("en"));await page.waitForSelector(READY);await row("wifi").waitFor();const wifiFacts=await row("wifi").locator("small").first().innerText();
  // An SSE-shaped packet (no RSSI, no hotspot clients, no version) changes the words and nothing that was read once.
  await page.evaluate(packet=>deviceTest.acceptLive(packet),{...wire,network:{...wire.network,access_state:"RECOVERY",ntrip_state:"backoff"}});
  assert.equal(await word("wifi").innerText(),await text("device.wifi_recovery"));assert.equal(await mark("wifi"),"warn");assert.equal(await word("ntrip").innerText(),await text("device.backoff"));assert.equal(await mark("ntrip"),"warn");
  assert.equal(await row("wifi").locator("small").first().innerText(),wifiFacts);assert.equal(await word("fallback").innerText(),await loadedAs(await text("device.active")));
  for(const [state,key,kind] of [["CONNECTING","device.connecting","busy"],["APPLYING","device.connecting","busy"],["SETUP","device.wifi_setup","warn"],["ONLINE","ui.guided_step_connected","ok"]]){
   await page.evaluate(packet=>deviceTest.acceptLive(packet),{...wire,network:{...wire.network,access_state:state}});assert.equal(await word("wifi").innerText(),await text(key),state);assert.equal(await mark("wifi"),kind,state);}
  assert((await page.locator('[data-section="status"]').innerText()).includes("VTEST"),"the firmware row keeps the version of the first read");
  // A lost link marks the live words as last seen; the load-time facts keep their own mark.
  await page.evaluate(()=>deviceTest.stale());assert.equal(await word("wifi").innerText(),"Last: "+await text("ui.guided_step_connected"));assert.equal(await mark("wifi"),"stale");assert.equal(await row("wifi").locator("small").first().innerText(),wifiFacts);
  // Without a live packet the state words of /status are shown, marked as read at page load.
  await page.evaluate(()=>{deviceTest.store.state.live=null;for(const paint of [...deviceTest.liveBindings])paint();});
  assert.equal(await word("wifi").innerText(),await loadedAs(await text("ui.guided_step_connected")));assert.equal(await word("ntrip").innerText(),await loadedAs(await text("device.streaming")));
  assert.deepEqual([count("/api/access")-reads.access,count("/api/label")-reads.label,count("/qr.js")-reads.qr],[0,0,0],"connections read no access data");
  // Standby fallback and a hotspot that is off.
  mock.status.stats={...stats,access_state:"ONLINE",ap_ip:"N/A",ntrip_state:"streaming",ntrip_endpoint:"primary"};await open("device/connections");await page.waitForSelector(READY);
  assert.equal(await word("fallback").innerText(),await loadedAs(await text("device.standby")));assert.equal(await mark("fallback"),"off");assert.equal(await section.locator(".data-row b").innerText(),await loadedAs(await text("device.disabled")));
  mock.status.stats=stats;mock.status.board=board;mock.live.network=network;
 });
 await step("connection details",async()=>{
  await open("device/connections");await page.waitForSelector(READY);assert.equal(await page.locator(".configuration-layout").count(),0);
  assert(await page.evaluate(()=>document.activeElement===document.querySelector('[data-section="connections"]')),"the old connections URL focuses its section");assert.equal(await page.evaluate(()=>location.hash),"#device/connections");
  // The mount scroll puts the section under the header and the bar, where the bar itself counts it as current (all widths).
  for(const [width,height] of [[390,900],[1280,900],[720,360],[320,700]]){
   await page.setViewportSize({width,height});await open("device/connections");await page.waitForSelector(READY);await page.waitForTimeout(250);
   const placed=await page.evaluate(()=>{const target=document.querySelector('[data-section="connections"]'),header=document.querySelector(".app-header"),bar=document.querySelector(".kit-jump"),stuck=node=>["sticky","fixed"].includes(getComputedStyle(node).position),top=target.getBoundingClientRect().top,covered=Math.max(0,stuck(header)?header.getBoundingClientRect().bottom:0,getComputedStyle(bar).flexDirection==="row"?bar.getBoundingClientRect().bottom:0);
    return{current:bar.querySelector('[aria-current="location"]').dataset.jump,visible:top>=covered-1,close:top<=covered+40,top,covered};});
   assert.deepEqual({current:placed.current,visible:placed.visible,close:placed.close},{current:"connections",visible:true,close:true},`mount scroll at ${width}x${height}: ${placed.top} vs ${placed.covered}`);
  }
  // A long state word goes to its own line instead of squeezing the row text (German, 320 px).
  await page.setViewportSize({width:320,height:900});await page.evaluate(()=>RtkI18n.setLanguage("de"));await page.waitForSelector(READY);await row("ntrip").waitFor();
  assert.deepEqual(await row("ntrip").evaluate(node=>{const body=node.querySelector(".kit-row-body").getBoundingClientRect(),title=document.createRange();title.selectNodeContents(node.querySelector(".kit-row-body b"));return[body.width>=140,title.getClientRects().length];}),[true,1],"the NTRIP row keeps its text readable");
  await page.evaluate(()=>RtkI18n.setLanguage("en"));
  await page.setViewportSize({width:390,height:900});await open("device/connections");await page.waitForSelector(READY);
  const profiles=JSON.parse(fs.readFileSync("tests/fixtures/m3_device_wifi_profiles.json","utf8")),savedWifi=mock.status.wifi;
  for(const profile of profiles){t.set.config(profile.api);mock.status.wifi=profile.wifi;await open("device/connections");await page.waitForSelector(READY);const missing=await section.locator("p.muted").innerText();assert(missing.includes("Not found at last connection: "+profile.missing),profile.name+": "+missing);assert(!missing.includes("Unknown"));}
  t.set.config(null);mock.status.wifi=savedWifi;await open("device/connections");await page.waitForSelector(READY);
  const trialPacket={...mock.live,current_fix:{...mock.live.current_fix},network:{ntrip_state:"connecting",ntrip_attempt:3,ntrip_error_age_sec:4,last_ntrip_error_code:"connect_failed",ntrip_trial:{state:"running",remaining_sec:23}}};
  await page.evaluate(packet=>deviceTest.acceptLive(packet),trialPacket);const freshTrial=await page.locator(".device-trial").innerText();assert(!freshTrial.startsWith("Last:"));
  await page.evaluate(()=>deviceTest.stale());const staleTrial=await page.locator(".device-trial").innerText();assert.equal(staleTrial,"Last: "+freshTrial);await page.waitForTimeout(1100);assert.equal(await page.locator(".device-trial").innerText(),staleTrial,"stale connected seconds/attempt/error age do not advance");
  await page.evaluate(packet=>deviceTest.acceptLive(packet),{...trialPacket,current_fix:{...trialPacket.current_fix},network:{ntrip_state:"streaming",ntrip_attempt:null,ntrip_error_age_sec:null,last_ntrip_error_code:null,ntrip_trial:{state:"confirmed",remaining_sec:0}}});const recovered=await page.locator(".device-trial").innerText();assert(!recovered.startsWith("Last:"));assert(recovered.includes("confirmed"));assert(!recovered.includes("Attempt 3"));
  const mutations=await page.evaluate(async()=>{let count=0;const observer=new MutationObserver(records=>count+=records.length);observer.observe(document.querySelector("main"),{subtree:true,attributes:true,childList:true,characterData:true});for(const paint of deviceTest.liveBindings)paint();for(const paint of deviceTest.liveBindings)paint();await Promise.resolve();observer.disconnect();return count;});assert.equal(mutations,0,"equal live presentation preserves DOM");
  for(const trial of [{state:"running",remaining_sec:60},{state:"running",remaining_sec:0},{state:"confirmed",remaining_sec:0},{state:"reverted",remaining_sec:0},null]){
   await page.evaluate(trial=>deviceTest.acceptLive({...deviceTest.store.state.live,current_fix:{...deviceTest.store.state.live.current_fix},network:{ntrip_state:"connecting",ntrip_attempt:2,ntrip_error_age_sec:null,last_ntrip_error_code:"connect_failed",ntrip_trial:trial}}),trial);
   const line=await page.locator(".device-trial").innerText();if(trial)assert(line.includes(trial.state));else assert(!line.includes("Trial:"));assert(line.includes("— s"),"unknown error age");
  }
  const savedStats=mock.status.stats,savedCounts=mock.status.log_counts,savedNetwork=mock.live.network;
  t.set.fallback(false);mock.status.wifi={role:null,unseen:null,scan_age_sec:null};mock.status.stats={...savedStats,ntrip_endpoint:null,ntrip_state:"disabled"};mock.live.network={ntrip_state:"disabled",ntrip_trial:null};
  await open("device/connections");await page.waitForSelector(READY);assert.equal(await section.locator("p.muted").isVisible(),false);assert.equal(await word("fallback").innerText(),await text("device.not_configured"));assert.equal(await word("ntrip").innerText(),await text("device.disabled"));assert.equal(await mark("ntrip"),"off");
  await row("fallback").click();await page.waitForSelector('[name="ntrip_fallback_host"]');assert(await page.locator('[name="ntrip_fallback_host"]').evaluate(node=>node===document.activeElement));assert.equal(await page.locator(".configuration-layout").count(),1);assert.equal(await page.locator('[name="ntrip_fallback_host"]').inputValue(),"");assert.equal(await page.locator('[name="ntrip_pass"]').inputValue(),"");
  assert.equal(await page.locator("#view-back").getAttribute("href"),"/#device/connections","the editor goes back to its section");
  await page.reload();await page.waitForFunction(()=>document.activeElement?.name==="ntrip_fallback_host");await page.goBack();await page.waitForSelector(READY);await row("fallback").waitFor();
  await section.locator('a[href="/#device/connections/edit"]').click();await page.waitForSelector("form.configuration-layout");await page.locator("#view-back").click();await page.waitForSelector(READY);assert.equal(await page.evaluate(()=>location.hash),"#device/connections");
  t.set.fallback(true);mock.status.wifi=savedWifi;mock.status.stats=savedStats;mock.status.log_counts=savedCounts;mock.live.network=savedNetwork;
 });
 await step("config retry fills the section",async()=>{
  t.set.failConfig(true);await open("device/connections");await page.waitForSelector(READY);await section.locator('[data-notice="config-unavailable"]').waitFor();
  assert.equal(await row("wifi").count(),0);assert.equal(await section.locator('a[href="/#device/connections/edit"]').count(),1);assert((await page.locator('[data-section="status"]').innerText()).includes("VTEST"),"the other sections are filled");
  t.set.failConfig(false);const hold=gate();t.hold.config=hold.fn;await section.getByRole("button",{name:"Try again",exact:true}).click();await hold.arrived;hold.release();
  await row("wifi").waitFor();assert.equal(await section.locator('[data-notice="config-unavailable"]').count(),0);assert.equal(await word("wifi").innerText(),await text("device.unknown"));
 });
 await step("config retry after leaving writes nothing",async()=>{
  for(const end of ["leave","pagehide"]){
   t.set.failConfig(true);await open("device/connections");await page.waitForSelector(READY);await section.locator('[data-notice="config-unavailable"]').waitFor();
   t.set.failConfig(false);const hold=gate();t.hold.config=hold.fn;await section.getByRole("button",{name:"Try again",exact:true}).click();await hold.arrived;
   if(end==="leave")await leave();else await page.evaluate(()=>{window.__section=document.querySelector('[data-section="connections"]');dispatchEvent(new Event("pagehide"));});
   hold.release();await page.waitForTimeout(150);
   if(end==="leave")assert.equal(await page.locator(".device-page").count(),0);else assert.deepEqual(await page.evaluate(()=>[window.__section.querySelectorAll('a[href*="/edit/"]').length,window.__section.querySelectorAll('[data-notice="config-unavailable"]').length]),[0,1],"pagehide: the late answer fills nothing");
  }
  assert.deepEqual(errors,[]);
 });
}
// Maintenance on the device page (task 1.4). The cases of the former maintenance page keep their wording (moved from the
// display suite); new are the readable refusals, the rebuild after a refusal in both orders (P31) and the section jump.
async function maintenanceCases(browser,html){
 const context=await browser.newContext({viewport:{width:390,height:900},acceptDownloads:true}),page=await context.newPage(),mock=createMockBoard({html}),errors=[],writes=[],downloads=[];
 const backup=fs.readFileSync('tests/fixtures/m3_maintenance_backup.json','utf8'),INVALID={error:'invalid_backup',message:'The backup is invalid: field_setup: synthetic section error'};
 let live={...mock.live,active_line:null,measurement_progress:null,system:{...mock.live.system,boot_id:'12345678'}},mode=400,refusal=INVALID,holdRead=null,holdBackup=null,holdStatus=null,holdWrite=null,statusReads=0,session=200,badBackup=false,result=false,visit=0;
 const HOOK='globalThis.maintTest={store,finishRestartWatch,renderRestartPanel,restartOutcomeView,restartSteps,state:()=>restartWatchState};';
 page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));page.on('download',d=>downloads.push(d));await page.clock.install();
 await page.route('**/*',async route=>{const url=new URL(route.request().url()),path=url.pathname;assert.equal(url.origin,'http://local.test');
  if(path==='/app.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,HOOK+'})();\n')});
  if(path==='/api/ui/live'){if(holdRead)await holdRead();return route.fulfill({contentType:'application/json',body:JSON.stringify(live)}).catch(()=>{});}
  if(path==='/status'){statusReads++;if(holdStatus){const fn=holdStatus;holdStatus=null;await fn();}}
  if(path==='/api/session')return route.fulfill({status:session,contentType:'application/json',body:JSON.stringify({authenticated:session===200,csrf_token:'csrf'})});
  if(path==='/api/config-result'&&result)return route.fulfill({contentType:'application/json',body:JSON.stringify({status:'connected',apply_id:writes.at(-1).id,details:{ssid:'Synthetic field'}})});
  if(path==='/api/config/backup'){if(holdBackup)await holdBackup;return route.fulfill({contentType:'application/json',body:badBackup?'SYNTHETIC_MALFORMED_SECRET':backup}).catch(()=>{});}
  if(path==='/api/config/restore'||path==='/api/reboot'){writes.push({path,body:route.request().postData(),id:url.searchParams.get('apply_id')});if(holdWrite){const fn=holdWrite;holdWrite=null;await fn();}if(mode==='abort')return route.abort('failed');const body=mode===200?{ok:true,restarting:true,restored:true,sections:['connections','measurement','field_setup','stakeout'],kept:['wifi']}:refusal;return route.fulfill({status:mode,contentType:'application/json',body:JSON.stringify(body)});}
  return mock.fixture(route).catch(()=>{});
 });
 const text=key=>page.evaluate(key=>RtkI18n.t(key),key),action=name=>page.locator('main').getByRole('button',{name,exact:true});
 // The restart watch on the virtual clock: one watch interval at a time, each step ends when a request of the watch was
 // answered, until the outcome stands (no fixed number of steps, no real-time wait).
 const WATCH_READS=/^\/api\/(ui\/live|config-result|session)$/;
 const advanceUntil=async(done,steps=12)=>{for(let i=0;i<steps&&!await page.evaluate(done);i++){const answered=page.waitForResponse(response=>WATCH_READS.test(new URL(response.url()).pathname),{timeout:3000}).catch(()=>null);await page.clock.fastForward(3000);await answered;}await page.waitForFunction(done);};
 const open=async()=>{await page.goto('http://local.test/?maintenance='+writes.length+'-'+(++visit)+'#device/maintenance');await page.waitForSelector(READY);await page.waitForSelector('.maintenance-layout');};
 const leave=async()=>{await page.evaluate(()=>{location.hash='projects';});await page.waitForSelector('.project-list');};
 const choose=async(name='Restore device configuration')=>{const chooser=page.waitForEvent('filechooser');await action(name).click();await(await chooser).setFiles({name:'synthetic.json',mimeType:'application/json',buffer:Buffer.from(backup)});};
 const confirmRestore=()=>page.getByRole('dialog').getByRole('button',{name:'Restore and restart',exact:true}).click();
 const step=async(name,fn)=>{try{await fn();}catch(error){error.message=name+': '+error.message;throw error;}};
 try{
  await open();assert.equal(await page.locator('[data-backup-section]').count(),5);assert.match(await page.locator('.maintenance-layout').innerText(),/stakeout sets, BLE PIN and stream key/);assert(!/SYNTHETIC_.*SECRET|SYNTHETIC_DEVICE_CODE/.test(await page.locator('body').innerText()));assert.equal(await page.locator('main a[href="/setup"],main a[href="/label"],main a[href="/diagnostics"]').count(),0);
  assert(await page.evaluate(()=>document.activeElement===document.querySelector('[data-section="maintenance"]')),'the old maintenance URL focuses its section');assert.equal(await page.evaluate(()=>location.hash),'#device/maintenance');
  await step('configuration backup asks before the download',async()=>{
   await action('Back up (JSON)').click();await page.waitForSelector('dialog');assert.equal(downloads.length,0);assert(!/SYNTHETIC_.*SECRET/.test(await page.getByRole('dialog').innerText()));await Promise.all([page.waitForEvent('download'),page.getByRole('dialog').getByRole('button',{name:'Download',exact:true}).click()]);assert.deepEqual(JSON.parse(fs.readFileSync(await downloads[0].path(),'utf8')),JSON.parse(backup));
   badBackup=true;await action('Back up (JSON)').click();await page.waitForTimeout(40);assert.equal(await page.locator('dialog').count(),0);assert(!/SYNTHETIC_MALFORMED_SECRET/.test(await page.locator('body').innerText()));badBackup=false;});
  // Running point and line consequences use one fresh confirmation read, Cancel is default.
  live={...live,active_line:{state:'recording'},measurement_progress:{active:true}};await action('Restart device').click();await page.waitForSelector('dialog');assert.match(await page.getByRole('dialog').innerText(),/will resume after restart/);assert.match(await page.getByRole('dialog').innerText(),/measurement is running/);assert.equal(await page.evaluate(()=>document.activeElement.textContent),'Cancel');await page.getByRole('dialog').getByRole('button',{name:'Cancel',exact:true}).click();assert.equal(writes.length,0);
  await step('a refused restore rebuilds the page and shows its reason',async()=>{
   live={...live,active_line:null,measurement_progress:null};await page.evaluate(()=>{window.__before=document.querySelector('.device-page');});await choose();await page.waitForSelector('dialog');assert.match(await page.getByRole('dialog').innerText(),/Hotspot password and device code.*not restored/);await confirmRestore();await page.waitForSelector('[data-card="config-backup"] [data-notice=restore]');
   assert.equal(await page.locator('[data-notice=restore]').innerText(),await text('maint.refused_invalid'));assert(!/field_setup|synthetic section error|The backup is invalid/.test(await page.locator('body').innerText()),'no raw device text');
   assert.equal(writes.length,1);assert.equal(writes[0].body,backup);assert(writes[0].id);
   assert.deepEqual(await page.evaluate(()=>{const root=document.querySelector('.device-page');return[root!==window.__before,root.dataset.ready,window.__before.isConnected,document.querySelectorAll('[data-notice=restore]').length,document.querySelectorAll('.feedback-item[data-key="maintenance-refusal"]').length];}),[true,'true',false,1,0],'the notice stands in the rebuilt page only');
   assert(!(await action('Restore device configuration').isDisabled()));await action('Back up (JSON)').click();await page.waitForSelector('dialog');await page.keyboard.press('Escape');await page.waitForFunction(()=>!document.querySelector('dialog[open]'));
   // The same refusal in German, and an unknown refusal of the restart by its status; never the raw device text.
   await page.evaluate(()=>RtkI18n.setLanguage('de'));await page.waitForSelector(READY);await choose(await text('ui.guided_backup_restore'));await page.waitForSelector('dialog');await page.locator('dialog button[type=submit]').click();await page.waitForSelector('[data-card="config-backup"] [data-notice=restore]');assert.equal(await page.locator('[data-notice=restore]').innerText(),await text('maint.refused_invalid'));assert.equal(writes.length,2);
   await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.waitForSelector(READY);refusal={error:'unavailable',message:'SYNTHETIC RAW REFUSAL'};await action('Restart device').click();await page.getByRole('dialog').getByRole('button',{name:'Restart device',exact:true}).click();await page.waitForSelector('[data-card="restart"] [data-notice=restore]');
   assert.equal(await page.locator('[data-card="restart"] [data-notice=restore]').innerText(),(await text('maint.refused_other')).replace('{status}','400'));assert(!/SYNTHETIC RAW REFUSAL/.test(await page.locator('body').innerText()));assert.equal(writes.length,3);assert.equal(writes[2].path,'/api/reboot');refusal=INVALID;writes.length=1;});
  await step('refusal, held rebuild, leave and re-enter, release: no notice on the newer page, the dock reports it',async()=>{
   await open();const hold=gate();await choose();await page.waitForSelector('dialog');holdStatus=hold.fn;await confirmRestore();await hold.arrived;
   await leave();await page.evaluate(()=>{location.hash='device/maintenance';});await page.waitForSelector(READY);hold.release();await page.waitForTimeout(200);
   assert.equal(await page.locator('[data-notice=restore]').count(),0,'the newer page gets no notice');assert.equal(await page.locator('.feedback-item[data-key="maintenance-refusal"] .feedback-text').innerText(),await text('maint.refused_invalid'));
   await page.locator('.feedback-item[data-key="maintenance-refusal"] [data-feedback-dismiss]').click();
   // The same with the user staying away: the dock reports it on the other page.
   await open();const away=gate();await choose();await page.waitForSelector('dialog');holdStatus=away.fn;await confirmRestore();await away.arrived;await leave();away.release();await page.waitForTimeout(200);
   assert.equal(await page.locator('.device-page').count(),0);assert.equal(await page.locator('.feedback-item[data-key="maintenance-refusal"]').count(),1);await page.locator('.feedback-item[data-key="maintenance-refusal"] [data-feedback-dismiss]').click();writes.length=1;});
  await step('leave and re-enter before the refusal: the re-entered page is not rebuilt, the dock reports it once',async()=>{
   await open();const held=gate();holdWrite=held.fn;await choose();await page.waitForSelector('dialog');await confirmRestore();await held.arrived;
   await page.evaluate(()=>{location.hash='projects';});await page.waitForSelector('.restart-hold');await page.evaluate(()=>{location.hash='device/maintenance';});await page.waitForSelector('.restart-hold');
   const reads=statusReads;held.release();await page.waitForFunction(()=>document.querySelector('.feedback-item[data-key="maintenance-refusal"],[data-notice=restore]'));await page.waitForSelector(READY);
   assert.deepEqual(await page.evaluate(()=>[document.querySelectorAll('[data-notice=restore]').length,document.querySelectorAll('.feedback-item[data-key="maintenance-refusal"]').length]),[0,1],'one dock notice, none in the page');
   assert.equal(statusReads-reads,1,'the re-entered page is built once, not rebuilt');assert.equal(await page.locator('.feedback-item[data-key="maintenance-refusal"] .feedback-text').innerText(),await text('maint.refused_invalid'));
   await page.locator('.feedback-item[data-key="maintenance-refusal"] [data-feedback-dismiss]').click();writes.length=1;});
  await step('maintenance keeps its owner across section jumps',async()=>{
   await open();const hold=gate();await choose();await page.waitForSelector('dialog');holdRead=hold.fn;await confirmRestore();await hold.arrived;await page.waitForFunction(()=>!document.querySelector('dialog[open]'));
   await page.locator('.kit-jump [data-jump="status"]').click();await page.waitForFunction(()=>location.hash==='#device/status');holdRead=null;hold.release();
   await page.waitForSelector('[data-card="config-backup"] [data-notice=restore]');assert.equal(await page.locator('[data-notice=restore]').innerText(),await text('maint.refused_invalid'));assert.equal(writes.length,2);assert.equal(await page.evaluate(()=>location.hash),'#device/status');writes.length=1;});
  // Owner ends during file read, confirmation read, preflight or completed-file preparation: no late write/download.
  await open();await page.evaluate(()=>{window.originalText=File.prototype.text;File.prototype.text=function(){return new Promise(resolve=>window.releaseFile=()=>resolve('{}'));};});await choose();await page.waitForFunction(()=>window.releaseFile);await leave();await page.evaluate(()=>{releaseFile();File.prototype.text=originalText;});await page.waitForTimeout(30);assert.equal(writes.length,1);assert.equal(await page.locator('dialog').count(),0);
  await open();let release;{const held=new Promise(r=>release=r);holdRead=()=>held;}await action('Restart device').click();await page.waitForTimeout(30);await leave();release();holdRead=null;await page.waitForTimeout(30);assert.equal(writes.length,1);assert.equal(await page.locator('dialog').count(),0);
  await open();await action('Restart device').click();await page.waitForSelector('dialog');{const held=new Promise(r=>release=r);holdRead=()=>held;}await page.getByRole('dialog').getByRole('button',{name:'Restart device',exact:true}).click();await page.waitForTimeout(30);await page.evaluate(()=>dispatchEvent(new Event('pagehide')));release();holdRead=null;await page.waitForTimeout(30);assert.equal(writes.length,1);
  await step('leave during blob read asks nothing',async()=>{await open();holdBackup=new Promise(r=>release=r);await action('Back up (JSON)').click();await page.waitForTimeout(30);await leave();release();holdBackup=null;await page.waitForTimeout(30);assert.equal(downloads.length,1);assert.equal(await page.locator('dialog').count(),0);
   await open();holdBackup=new Promise(r=>release=r);await action('Back up (JSON)').click();await page.waitForTimeout(30);await page.evaluate(()=>dispatchEvent(new Event('pagehide')));release();holdBackup=null;await page.waitForTimeout(30);assert.equal(downloads.length,1);assert.equal(await page.locator('dialog').count(),0);
   // The answer is there, its text is still being read (after blob(), inside text()): leaving or pagehide asks nothing.
   for(const end of ['leave','pagehide']){await open();await page.evaluate(()=>{window.blobText=Blob.prototype.text;Blob.prototype.text=function(){return new Promise(resolve=>{window.releaseBlob=()=>resolve(window.blobText.call(this));});};});await action('Back up (JSON)').click();await page.waitForFunction(()=>window.releaseBlob);
    if(end==='leave')await leave();else await page.evaluate(()=>dispatchEvent(new Event('pagehide')));await page.evaluate(()=>{Blob.prototype.text=window.blobText;window.releaseBlob();delete window.releaseBlob;});await page.waitForTimeout(60);assert.equal(downloads.length,1,end);assert.equal(await page.locator('dialog').count(),0,end+': no question after the page ended');}});
  // Accepted restore keeps the existing persisted scope/kept marker and #58 re-login stepper.
  await open();mode=200;await choose();await confirmRestore();await page.waitForSelector('.restart-watch');assert.equal(writes.length,2);const marker=await page.evaluate(()=>JSON.parse(sessionStorage.getItem('rtk-restart-watch')));assert.deepEqual(marker.kept,['wifi']);assert.deepEqual(marker.sections,['connections','measurement','field_setup','stakeout']);
  session=401;await advanceUntil(()=>document.querySelector('.restart-progress').textContent.includes('Sign in'));assert(!/SYNTHETIC_.*SECRET|SYNTHETIC_DEVICE_CODE/.test(await page.evaluate(()=>JSON.stringify(Object.entries(sessionStorage)))));session=200;await page.evaluate(()=>maintTest.finishRestartWatch());
  // Successful restore runs the real watch: a new boot plus this apply id, not HTTP reachability.
  await open();await choose();await confirmRestore();await page.waitForSelector('.restart-watch');result=true;live={...live,system:{...live.system,boot_id:'87654321'},network:{...live.network,access_state:'ONLINE',ntrip_state:'disabled',ntrip_config:'switched_off'},tracking_startup:{state:'ready'}};
  await advanceUntil(()=>Boolean(document.querySelector('.restart-watch[data-outcome=connected]')));assert.match(await page.locator('.restart-watch').innerText(),/Backup restored: connected/);assert.match(await page.locator('.restart-watch').innerText(),/kept its Wi-Fi access/);await page.evaluate(()=>maintTest.finishRestartWatch());
  // A manual reboot uses the existing one-write engine and all four truthful readiness steps.
  await open();await action('Restart device').click();await page.getByRole('dialog').getByRole('button',{name:'Restart device',exact:true}).click();await page.waitForSelector('.restart-watch');assert.equal(writes.at(-1).path,'/api/reboot');assert(JSON.parse(writes.at(-1).body).apply_id);live={...live,system:{...live.system,boot_id:'abcdef12'}};await advanceUntil(()=>Boolean(document.querySelector('.restart-watch[data-outcome=done]')));assert.equal(await page.locator('.restart-progress li').count(),4);await page.evaluate(()=>maintTest.finishRestartWatch());
  // Lost restore response stays uncertain and does not replay its body.
  await open();mode='abort';const sent=writes.length;await choose();await confirmRestore();await page.waitForSelector('.restart-watch');assert.equal(writes.length,sent+1);assert.equal(await page.evaluate(()=>JSON.parse(sessionStorage.getItem('rtk-restart-watch')).uncertain),true);assert(!/Backup restored:/.test(await page.locator('.restart-watch').innerText()));await page.evaluate(()=>maintTest.finishRestartWatch());mode=200;

  await open();for(const {width,theme,language} of visual.matrix()){await page.setViewportSize({width,height:900});await page.evaluate(([t,l])=>{RtkI18n.setTheme(t);RtkI18n.setLanguage(l);},[theme,language]);await page.waitForSelector(READY);audits.assertLayout(await audits.layoutAudit(page),`maintenance ${width}/${theme}/${language}`);if(process.env.RTK_CAPTURE_DIR&&width===390&&language==='de')await page.screenshot({path:process.env.RTK_CAPTURE_DIR+'/maintenance-'+theme+'.png',fullPage:true});assert.deepEqual(await audits.auditTargets(page),[]);assert.deepEqual(await audits.auditContrast(page,'main *'),[]);}await page.setViewportSize({width:844,height:390});assert.deepEqual(await audits.auditFocus(page,3),[]);assert.deepEqual(errors,[]);
 }finally{await context.close();}
}
// #118 E2 (task 2.2): access. Code and PIN stand masked until Show, which reads the label of this page once; the label sheet;
// the data streams folded and read when opened; writes with the page as owner. When the page ends (route, hidden document,
// pagehide) the access group is removed and emptied in the same event, and no late answer, refill or clipboard answer
// brings anything back.
async function accessCases(t){
 const {page,mock,count,open,errors}=t,text=key=>page.evaluate(key=>RtkI18n.t(key),key);
 const step=async(name,fn)=>{try{await fn();}catch(error){error.message=name+": "+error.message;throw error;}};
 const section=page.locator('[data-section="access"]'),group=section.locator('[data-group="access"]'),SECRETS=["CODE","123456"];
 const enter=async(hash="device/access")=>{await open(hash);await page.waitForSelector(READY);};
 const leave=async()=>{await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");};
 const show=async()=>{await group.getByRole("button",{name:await text("ui.show"),exact:true}).click();await page.waitForFunction(()=>document.querySelector('[data-group="access"]').innerText.includes("123456"));};
 const streams=async()=>{await group.locator("details.kit-disclosure > summary").click();await page.waitForSelector(".stream-details .stream-key");};
 const revealKey=async()=>{await page.getByRole("button",{name:"Reveal stream key"}).click();await page.waitForFunction(()=>{const key=document.querySelector(".stream-details .stream-key");return key&&key.textContent!=="••••••••";});};
 const rotate=async()=>{await page.getByRole("button",{name:await text("ui.rotate_stream_key"),exact:true}).click();await page.waitForSelector("dialog[open]");};
 const submit=()=>page.locator('dialog[open] button[type="submit"]').click();
 const dock=()=>page.locator('.feedback-item[data-key="device-access"] .feedback-text').allInnerTexts();
 const dismiss=async()=>{for(const button of await page.locator('.feedback-item[data-key="device-access"] [data-feedback-dismiss]').all())await button.click();};
 const settled=()=>page.waitForFunction(()=>{const slot=document.querySelector(".stream-details");return slot&&!slot.dataset.pending&&slot.querySelector(".stream-key");});
 // The three ways a page ends. pagehide and a hidden document end it in their own event: they return, from that same task,
 // what is still in the document. A route change ends it when the router replaces the page; it is checked once that has happened.
 const END={leave:async()=>{await leave();return page.evaluate(secrets=>secrets.filter(secret=>document.querySelector("main").innerText.includes(secret)).concat(document.querySelector('[data-group="access"]')?["group"]:[]),[...SECRETS,mock.streamToken]);},
  pagehide:()=>page.evaluate(secrets=>{dispatchEvent(new Event("pagehide"));return secrets.filter(secret=>document.querySelector("main").innerText.includes(secret)).concat(document.querySelector('[data-group="access"]')?["group"]:[]);},[...SECRETS,mock.streamToken]),
  hidden:()=>page.evaluate(secrets=>{Object.defineProperty(document,"hidden",{configurable:true,value:true});document.dispatchEvent(new Event("visibilitychange"));return secrets.filter(secret=>document.querySelector("main").innerText.includes(secret)).concat(document.querySelector('[data-group="access"]')?["group"]:[]);},[...SECRETS,mock.streamToken])};
 // A write is answered and its refill has replaced the stream details.
 const written=async before=>{for(let i=0;i<200&&mock.streamRotations===before;i++)await page.waitForTimeout(25);assert.equal(mock.streamRotations,before+1,"one write");await page.waitForFunction(()=>{const key=document.querySelector(".stream-details .stream-key");return key&&key!==window.__key&&!document.querySelector(".stream-details[data-pending]");});};
 const mark=()=>page.evaluate(()=>{window.__key=document.querySelector(".stream-details .stream-key");});
 const visible=()=>page.evaluate(()=>{Object.defineProperty(document,"hidden",{configurable:true,value:false});document.dispatchEvent(new Event("visibilitychange"));});
 const after=async end=>{if(end==="hidden"){await visible();await page.waitForSelector(READY);}};
 const nothing=async label=>{const main=await page.locator("main").innerText();for(const secret of [...SECRETS,mock.streamToken])assert(!main.includes(secret),label+": "+secret+" is not shown");assert.equal(await page.locator(".label-grid,.qr-graphic,.stream-details .stream-key").count(),0,label+": no access details");};
 await step("access shows masked codes and reads nothing on entry",async()=>{
  await open("projects");const reads=["/api/access","/api/label","/qr.js"].map(count);await page.evaluate(()=>{location.hash="device/access";});await page.waitForSelector(READY);
  assert.equal(await page.evaluate(()=>location.hash),"#device/access","the retired access URL resolves to its canonical route");assert(await page.evaluate(()=>document.activeElement===document.querySelector('[data-section="access"]')));
  assert.deepEqual(["/api/access","/api/label","/qr.js"].map(count),reads,"nothing of the access details is read on entry");await nothing("on entry");
  assert((await group.innerText()).includes("local.test"),"the address is shown");assert.equal(await group.locator("code.device-secret").count(),2,"code and PIN masked");assert.equal(await group.locator("details.kit-disclosure[open]").count(),0,"data streams folded");assert.equal(await page.locator(".configuration-layout").count(),0);
 });
 await step("label is read once per page and only on request",async()=>{
  const reads=count("/api/label");await show();assert.equal(count("/api/label"),reads+1);assert.equal(count("/qr.js"),0,"no QR module for the codes");
  const hide=group.getByRole("button",{name:await text("ui.hide"),exact:true});await hide.click();assert(!(await group.innerText()).includes("123456"),"hidden again");
  await show();await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:undefined}));await streams();await revealKey();assert.equal(await page.locator(".stream-key").innerText(),mock.streamToken);
  await group.getByRole("button",{name:await text("device.label_sheet")}).click();await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);await closeSheet(page);
  assert.equal(count("/api/label"),reads+1,"one label read for code, key and sheet");
 });
 await step("access keeps the section frame",async()=>{
  assert.deepEqual(await page.evaluate(()=>{const access=document.querySelector('[data-section="access"]'),heading=access.querySelector(":scope > h2"),out=access.querySelector("[data-shell-signout]"),body=access.querySelector(":scope > .device-section-body");
   return[heading.id,access.getAttribute("aria-labelledby"),document.querySelectorAll(".device-page > section[data-section]").length,document.querySelectorAll("[data-shell-signout]").length,body.lastElementChild===out,access.querySelector('[data-group="access"]').parentElement===body,out.checkVisibility(),out.getBoundingClientRect().height>=47.5];}),["device-section-access","device-section-access",5,1,true,true,true,true]);
  await page.setViewportSize({width:1280,height:900});assert.equal(await page.locator("[data-shell-signout]").isVisible(),false,"the sidebar signs out from 900 px");await page.setViewportSize({width:390,height:900});
 });
 await step("revealed code hides on leave, hidden document and pagehide",async()=>{
  for(const end of ["leave","pagehide","hidden"]){
   await enter();await show();await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:undefined}));await streams();await revealKey();assert((await page.locator(".stream-key").innerText()).includes(mock.streamToken));
   assert.deepEqual(await END[end](),[],end+": no secret and no group once the page has ended");
   if(end!=="leave"){await nothing(end);assert.deepEqual(await page.evaluate(()=>{const access=document.querySelector('[data-section="access"]');return[access.querySelector(":scope > h2").id,document.querySelectorAll(".device-page > section").length,access.querySelectorAll("[data-shell-signout]").length];}),["device-section-access",5,1],end+": the frame stays");}
   await after(end);if(end==="hidden"){await nothing("visible again");assert.equal(await group.getByRole("button",{name:await text("ui.show"),exact:true}).count(),1,"the new page offers Show again");}
  }
 });
 await step("a late label answer after leaving, hiding or pagehide shows nothing",async()=>{
  for(const end of ["leave","pagehide","hidden"]){
   await enter();const gateway=gate();t.hold.label=gateway.fn;await group.getByRole("button",{name:await text("ui.show"),exact:true}).click();await gateway.arrived;
   assert.deepEqual(await END[end](),[],`${end}: nothing at the end`);gateway.release();await page.waitForTimeout(200);await nothing(`${end} after the late answer`);
   if(end!=="leave")assert.equal(await page.locator('[data-group="access"]').count(),0,`${end}: the group stays removed`);await after(end);
  }
 });
 await step("data streams load when opened and work as before",async()=>{
  await enter();const reads=[count("/api/access"),count("/status")];await streams();assert.deepEqual([count("/api/access"),count("/status")],reads.map(n=>n+1),"one read each when opened");
  const details=page.locator(".stream-details");assert((await details.innerText()).includes("7"));assert((await details.innerText()).includes("locked"));assert(!(await page.locator("main").innerText()).includes(mock.streamToken),"the key stays masked");assert.equal(await page.locator('[data-stream-key],[data-manage-stream]').count(),0);
  await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:undefined}));await revealKey();assert((await page.locator(".stream-key").innerText()).includes(mock.streamToken));assert((await details.innerText()).includes("manually"));assert.equal(await page.locator(".stream-key").evaluate(node=>getComputedStyle(node).userSelect),"all");assert.deepEqual(await audits.auditFocus(page,8),[],"access keyboard focus");
  const beforeRotate=mock.streamRotations;await rotate();assert((await page.locator("dialog").innerText()).includes("disconnected"));await closeSheet(page);assert.equal(mock.streamRotations,beforeRotate);
  await details.getByRole("switch").click();await page.waitForSelector("dialog[open]");await closeSheet(page);assert(mock.tcpAuthRequired);assert.equal(await details.getByRole("switch").getAttribute("aria-checked"),"true");
  t.set.portal(null);await enter();await streams();assert((await page.locator(".data-row").filter({hasText:"Portal sign-in failures"}).innerText()).includes("—"));
  t.set.portal({auth_failures:0,blocked:0,since:"boot"});await enter();await streams();assert((await page.locator(".data-row").filter({hasText:"Portal sign-in failures"}).innerText()).includes("0"));t.set.portal({auth_failures:7,blocked:1,since:"boot"});
  t.set.failAccess(true);await enter();await group.locator("details.kit-disclosure > summary").click();await page.waitForSelector('[data-notice="access-unavailable"]');t.set.failAccess(false);await page.getByRole("button",{name:"Try again",exact:true}).click();await page.waitForSelector(".stream-details .stream-key");
  t.set.failLabel(true);await enter();await group.getByRole("button",{name:await text("ui.show"),exact:true}).click();await page.waitForFunction(text=>document.querySelector('[data-group="access"]').innerText.includes(text),await text("ui.label_unavailable"));t.set.failLabel(false);await show();
  for(const {width,theme,language} of visual.matrix()){
   await page.setViewportSize({width,height:900});await page.evaluate(([t,l])=>{RtkI18n.setTheme(t);RtkI18n.setLanguage(l);},[theme,language]);await page.waitForSelector(READY);assert(!(await group.innerText()).includes("123456"),"a re-render hides the codes");await show();await streams();
   // The chevron turns for 0.15 s when the streams open; mid-turn its box is wider than at rest.
   await page.waitForFunction(()=>!document.querySelector('[data-section="access"] details.kit-disclosure').getAnimations({subtree:true}).length);
   audits.assertLayout(await audits.layoutAudit(page),`access ${width}/${theme}/${language}`);assert.deepEqual(await audits.auditTargets(page),[],"access targets");assert.deepEqual(await audits.auditContrast(page,"main *"),[],"access contrast");
  }
  await page.setViewportSize({width:390,height:900});await page.evaluate(()=>{RtkI18n.setTheme("light");RtkI18n.setLanguage("en");});await page.waitForSelector(READY);
 });
 await step("newer load wins over an older answer; an older answer after a reopen or after leaving writes nothing",async()=>{
  await enter();const gateway=gate();t.hold.access=gateway.fn;await group.locator("details.kit-disclosure > summary").click();await gateway.arrived;
  await group.locator("details.kit-disclosure > summary").click();await group.locator("details.kit-disclosure > summary").click();await page.waitForSelector(".stream-details .stream-key");
  t.set.portal({auth_failures:5,blocked:0,since:"boot"});gateway.release();await page.waitForTimeout(200);assert((await page.locator(".data-row").filter({hasText:"Portal sign-in failures"}).innerText()).includes("7"),"the newer load stays");t.set.portal({auth_failures:7,blocked:1,since:"boot"});
  await enter();const late=gate();t.hold.access=late.fn;await group.locator("details.kit-disclosure > summary").click();await late.arrived;await leave();late.release();await page.waitForTimeout(200);await nothing("streams after leaving");
 });
 await step("key copied reports success",async()=>{
  await enter();await page.evaluate(()=>{window.__copied=[];Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:value=>{window.__copied.push(value);return Promise.resolve();}}});});await streams();
  await revealKey();await page.waitForFunction(()=>document.querySelector(".stream-details [role=status]").textContent==="Stream key copied");assert.deepEqual(await page.evaluate(()=>window.__copied),[mock.streamToken]);
  await enter();await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:()=>Promise.reject(Error("denied"))}}));await streams();await revealKey();assert((await page.locator(".stream-details").innerText()).includes("manually"));
 });
 await step("rotation during the clipboard write reports a changed key",async()=>{
  await enter();await streams();await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:()=>new Promise(resolve=>{window.__copy=resolve;})}}));await revealKey();await page.waitForFunction(()=>window.__copy);
  const reads=count("/api/label"),before=mock.streamRotations;await mark();await rotate();await submit();await written(before);
  await page.evaluate(()=>window.__copy());await page.waitForFunction(text=>document.querySelector(".stream-details [role=status]").textContent===text,await text("device.key_changed"));
  await page.evaluate(()=>{delete window.__copy;Object.defineProperty(navigator,"clipboard",{configurable:true,value:undefined});});await revealKey();assert.equal(await page.locator(".stream-key").innerText(),mock.streamToken,"the rotated key, as acknowledged");assert.equal(count("/api/label"),reads,"no second label read after the acknowledged rotation");await dismiss();
 });
 await step("leave during clipboard writes nothing",async()=>{
  for(const end of ["pagehide","hidden","leave"]){
   await enter();await streams();await page.evaluate(()=>{Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:()=>new Promise(resolve=>{window.__copy=resolve;})}});});await revealKey();await page.waitForFunction(()=>window.__copy);
   await page.evaluate(()=>{window.__hint=document.querySelector(".stream-details [role=status]");window.__key=document.querySelector(".stream-key");});const manual=await page.evaluate(()=>window.__hint.textContent);
   assert.deepEqual(await END[end](),[],end+": the shown key is gone at the end");await page.evaluate(()=>window.__copy());await page.waitForTimeout(100);
   assert.deepEqual(await page.evaluate(()=>[window.__hint.textContent,window.__hint.isConnected,window.__key.isConnected]),[manual,false,false],end+": the late clipboard answer writes no hint");await nothing(end+" after the clipboard answer");
   await page.evaluate(()=>{delete window.__copy;delete window.__hint;delete window.__key;});await after(end);
  }
 });
 await step("rotate asks and writes once; an open question writes nothing once the page ended",async()=>{
  await enter();await streams();const rotations=mock.streamRotations;await mark();await rotate();await submit();await written(rotations);assert.deepEqual(await dock(),[await text("ui.stream_key_rotated")]);await dismiss();
  for(const end of ["leave","pagehide","hidden"]){await enter();await streams();const before=mock.streamRotations;await rotate();assert.deepEqual(await END[end](),[]);const confirm=page.locator('dialog[open] button[type="submit"]');if(await confirm.count())await confirm.click().catch(()=>{});await page.waitForTimeout(150);assert.equal(mock.streamRotations,before,end+": no write after the page ended");await page.keyboard.press("Escape");await after(end);}
 });
 await step("csrf answered then leave: write sent, dock reports; csrf held, leave or pagehide, release: no write",async()=>{
  await enter();await streams();const write=gate(),rotations=mock.streamRotations,reads=count("/api/access");t.hold.rotate=write.fn;await rotate();await submit();await write.arrived;await leave();write.release();
  await page.waitForFunction(()=>document.querySelectorAll('.feedback-item[data-key="device-access"]').length===1);assert.equal(mock.streamRotations,rotations+1,"the write was sent");assert.deepEqual(await dock(),[await text("ui.stream_key_rotated")],"late success after leaving reports in the dock");assert.equal(count("/api/access"),reads,"no refresh after leaving");await nothing("late success");await dismiss();
  for(const end of ["leave","pagehide"]){
   await enter();await streams();const session=gate(),posts=count("/api/stream-token/rotate");t.hold.session=session.fn;await rotate();await submit();await session.arrived;assert.deepEqual(await END[end](),[]);session.release();await page.waitForTimeout(200);
   assert.equal(count("/api/stream-token/rotate"),posts,end+": no write after the page ended while the token was read");assert.deepEqual(await dock(),[],end+": nothing to report");
  }
 });
 await step("late failure after leaving reports in the dock; an unknown outcome forgets the label",async()=>{
  await enter();await streams();const write=gate();t.hold.rotate=write.fn;t.set.rotate(503);await rotate();await submit();await write.arrived;await leave();write.release();
  await page.waitForFunction(()=>document.querySelectorAll('.feedback-item[data-key="device-access"]').length===1);assert.deepEqual(await dock(),[await page.evaluate(()=>RtkI18n.t("maint.refused_other",{status:"503"}))]);await dismiss();
  await enter();await show();const reads=count("/api/label");await streams();t.set.rotate("abort");await rotate();await submit();await page.waitForFunction(()=>document.querySelectorAll('.feedback-item[data-key="device-access"]').length===1);t.set.rotate(null);
  assert.deepEqual(await dock(),[await text("device.write_unknown")]);await settled();await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{configurable:true,value:undefined}));await revealKey();assert.equal(count("/api/label"),reads+1,"the label is read again");await dismiss();
 });
 await step("newer run's refresh is not overwritten by an older answer",async()=>{
  await enter();await streams();const refill=gate();await rotate();t.hold.access=refill.fn;await submit();await refill.arrived;
  await group.locator("details.kit-disclosure > summary").click();await group.locator("details.kit-disclosure > summary").click();await page.waitForSelector(".stream-details .stream-key");
  t.set.portal({auth_failures:5,blocked:0,since:"boot"});refill.release();await page.waitForTimeout(200);assert((await page.locator(".data-row").filter({hasText:"Portal sign-in failures"}).innerText()).includes("7"),"the newer load stays");t.set.portal({auth_failures:7,blocked:1,since:"boot"});await dismiss();
 });
 await step("hidden document scrubs the access group synchronously",async()=>{
  await enter();await show();assert.deepEqual(await END.hidden(),[]);await visible();await page.waitForSelector(READY);await nothing("after hidden");assert.deepEqual(errors,[]);
 });
}
// #118 E2 task 2.1: the label sheet (S40-3). Two QR codes and print; never the device code as text; nothing after the page or the sheet ended.
async function labelCases(t){
 const {page,mock,count,open,errors}=t,text=key=>page.evaluate(key=>RtkI18n.t(key),key);
 const step=async(name,fn)=>{try{await fn();}catch(error){error.message=name+": "+error.message;throw error;}};
 const enter=async()=>{await open("device/access");await page.waitForSelector(READY);};
 const row=async()=>page.locator('[data-section="access"]').getByRole("button",{name:await text("device.label_sheet")});
 const sheetOpen=async()=>{await (await row()).click();await page.waitForSelector("dialog.label-sheet[open]");};
 const drawn=()=>page.locator(".label-sheet .qr-graphic svg").count();
 const nothing=async label=>{assert.equal(await page.locator(".label-grid,.qr-graphic").count(),0,label+": nothing drawn");assert(!(await page.evaluate(()=>document.body.innerText)).includes("123456"),label+": no PIN");};
 await step("label sheet draws two codes and enables print",async()=>{
  await enter();const reads=count("/api/label");await sheetOpen();await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);
  const print=page.locator(".label-sheet").getByRole("button",{name:await text("device.print")});assert.equal(await print.isDisabled(),false,"print is enabled once both codes stand");
  const sheet=await page.locator(".label-sheet").innerText();assert.equal(await page.locator(".label-sheet h2").first().innerText(),await text("nav.label"));assert(sheet.includes("123456"),"the PIN");assert(sheet.includes("RTK-1A2B-SETUP"),"the hotspot name");
  for(const secret of ["CODE",mock.streamToken])assert(!sheet.includes(secret),secret+" is not shown as text");assert(!sheet.includes("PASS"),"no hotspot password");
  await closeSheet(page);await page.waitForFunction(()=>!document.querySelector("dialog.label-sheet"));await sheetOpen();await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);
  assert.equal(count("/api/label"),reads+1,"the label is read once per page");await closeSheet(page);
 });
 await step("print shows only the label and no device code text",async()=>{
  await enter();await sheetOpen();await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);await page.emulateMedia({media:"print"});
  const printed=await page.evaluate(()=>document.body.innerText);assert(printed.includes("123456"),"the label prints");for(const hidden of ["CODE",mock.streamToken,await text("device.section_display"),await text("device.print")])assert(!printed.includes(hidden),hidden+" is not printed");
  assert.equal(await page.locator(".label-sheet .qr-graphic svg").evaluateAll(nodes=>nodes.filter(node=>node.getBoundingClientRect().width>0).length),2,"both codes print");
  await page.emulateMedia({media:"screen"});await closeSheet(page);
 });
 await step("closing the sheet or pagehide before the label arrives draws nothing",async()=>{
  for(const end of ["close","pagehide","leave"]){
   await enter();const gateway=gate();t.hold.label=gateway.fn;await sheetOpen();await gateway.arrived;
   if(end==="close")await closeSheet(page);else if(end==="pagehide")await page.evaluate(()=>dispatchEvent(new Event("pagehide")));else{await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");}
   await page.waitForFunction(()=>!document.querySelector("dialog.label-sheet"));gateway.release();await page.waitForTimeout(200);await nothing("label "+end);
  }
 });
 await step("closing the sheet or pagehide before the QR module loads draws nothing",async()=>{
  for(const end of ["close","pagehide","leave"]){
   await enter();const gateway=gate();t.hold.qr=gateway.fn;await sheetOpen();await gateway.arrived;
   if(end==="close")await closeSheet(page);else if(end==="pagehide")await page.evaluate(()=>dispatchEvent(new Event("pagehide")));else{await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");}
   await page.waitForFunction(()=>!document.querySelector("dialog.label-sheet"));gateway.release();await page.waitForTimeout(200);await nothing("qr "+end);
  }
 });
 await step("retry after a QR failure draws the codes",async()=>{
  t.set.failQr(true);await enter();await sheetOpen();await page.waitForSelector('.label-sheet [data-notice="qr-unavailable"]');assert.equal(await page.locator(".label-sheet").getByRole("button",{name:await text("device.print")}).isDisabled(),true,"no print without the codes");
  t.set.failQr(false);await page.locator('.label-sheet [data-notice="qr-unavailable"] button').click();await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);await closeSheet(page);
 });
 await step("retry after leaving does nothing",async()=>{
  t.set.failQr(true);await enter();await sheetOpen();await page.waitForSelector('.label-sheet [data-notice="qr-unavailable"]');await page.evaluate(()=>{window.__retry=document.querySelector('.label-sheet [data-notice="qr-unavailable"] button');});t.set.failQr(false);
  await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");const reads=[count("/api/label"),count("/qr.js")];
  await page.evaluate(()=>window.__retry.click());await page.waitForTimeout(200);assert.equal(await page.locator("dialog.label-sheet").count(),0,"no sheet after leaving");assert.deepEqual([count("/api/label"),count("/qr.js")],reads,"no read after leaving");await nothing("retry after leaving");await page.evaluate(()=>{delete window.__retry;});
  assert.deepEqual(errors,[]);
 });
}
const pendingVisualStates=[
 {name:"device.overview",route:"device",ready:'.device-page[data-ready="true"]',landmarks:[".device-page",'[data-section="status"]'],fixture:mock=>{mock.status.log_counts={error:2};mock.live.board={...mock.status.board,fs_free_bytes:1000};}},
 {name:"device.connections-running",route:"device/connections",ready:".device-trial",landmarks:["#app-main"],fixture:mock=>{mock.status.wifi={role:"fallback",unseen:["network-1"],scan_age_sec:120};mock.live.network={ntrip_state:"connecting",ntrip_attempt:2,ntrip_trial:{state:"running",remaining_sec:23,previous_label:"SYNTH",reason:null}};}},
 {name:"device.access-blocked",route:"device/access",ready:READY,landmarks:["[data-group=access]"],prepare:async page=>{await page.locator('[data-section="access"] details.kit-disclosure > summary').click();await page.waitForSelector(".stream-details .stream-key");},fixture:mock=>{const original=mock.fixture;mock.fixture=route=>new URL(route.request().url()).pathname==="/api/access"?route.fulfill({contentType:"application/json",body:JSON.stringify({hostname:"synthetic.local",nmea_tcp:{canonical_port:10110,authentication_required:true},ble_nus:{name:"Synthetic"},portal:{auth_failures:7,blocked:1,since:"boot"}})}):original(route);}},
 {name:"device.info",route:"device/status",ready:'.device-page[data-ready="true"]',landmarks:["#app-main"],fixture:()=>{}}
];
require("./lib/visual-other-seeds").strengthen(pendingVisualStates,require("./lib/visual-other-seeds").device);
pendingVisualStates.push(...require("./lib/visual-other-device").states());
async function assertDiagnosticCount(page,count){
 const row=page.locator('.device-overview a[href="/#device/diagnostics"]'),badges=row.locator('.kit-badge');assert.equal(await row.count(),1);assert.equal(await badges.count(),count>0?1:0);
 if(count>0){const badge=badges.first(),mark=badge.locator('[role=img][data-state-cue]');assert.equal(await badge.getAttribute('data-state'),'critical');assert.equal(await mark.count(),1);assert.equal(await mark.textContent(),'×');assert.equal(await mark.getAttribute('aria-label'),await page.evaluate(()=>RtkI18n.t('kit.critical')));assert.equal(await badge.locator(':scope > span').nth(1).textContent(),String(count));assert.equal(await badge.textContent(),'×'+count,'the retained log count has one Kit critical mark');}
}
async function diagnosticCounts(browser,html){
 for(const theme of ['light','high-contrast'])for(const error of [13,0]){
  const mock=fixture(html);mock.status.log_counts={total:error?40:1,error,warn:error?7:0,info:1};mock.logLevels=error>0;const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage();await context.addInitScript(theme=>localStorage.setItem('rtk-theme',theme),theme);await context.route('http://local.test/**',mock.fixture);
  try{await page.goto('http://local.test/#device');await page.waitForSelector('.device-page[data-ready="true"]');await assertDiagnosticCount(page,error);assert.equal(mock.status.log_counts.error,error);await page.locator('.device-overview a[href="/#device/diagnostics"]').click();await page.waitForSelector('.diagnostics-summary');assert.equal(await page.evaluate(()=>location.hash),'#device/diagnostics');assert.match(await page.locator('[role=tab][aria-selected=true]').innerText(),/^Log/);await page.waitForSelector('.log-console');assert.equal(await page.getByRole('button',{name:'Error '+error,exact:true}).count(),1);assert.equal(await page.locator('.log-entry.error').count(),error?1:0,'retained error count is independent of the current browser log rows');}finally{await context.close();}
 }
}
async function main(){
 const {chromium}=require("playwright"),browser=await chromium.launch({headless:true});
 const mock=fixture(fs.readFileSync(process.env.RTK_APP_HTML,"utf8")),requests=[],errors=[];
 let fallbackConfigured=true,wifiConfig=null,failConfig=false,failStatus=false;
 const config=()=>({wifi_ssid:"Field",wifi_pass_set:true,wifi_networks:[{ssid:"Fallback",password_set:true}],ntrip_host:"caster",ntrip_port:2101,ntrip_mount:"MOUNT",ntrip_user:"user",ntrip_pass_set:true,ntrip_fallback_host:fallbackConfigured?"alternate.invalid":"",ntrip_fallback_port:2101,ntrip_fallback_mount:fallbackConfigured?"ALT":"",staging:{revision:"c0ffee01-0",keys:[],restart_required:false},...wifiConfig});
 const hold={};let portal={auth_failures:7,blocked:1,since:"boot"},failAccess=false,failLabel=false,failQr=false,rotateFailure=null,holdConfig=null,holdStatus=null,holdRotate=null,holdLabel=null;
 const page=await browser.newPage({viewport:{width:390,height:900}});
 page.on("pageerror",error=>errors.push(error.message));
 await page.route("**/*",async route=>{const url=new URL(route.request().url()),name=url.pathname;assert.equal(url.origin,"http://local.test","no external network");requests.push([name,route.request().method()]);
   if(name==="/app.js")return route.fulfill({contentType:"application/javascript",body:fs.readFileSync("app.js","utf8").replace(/\}\)\(\);\n$/,HOOK+"})();\n")});
   if(name==="/changelog.txt")return route.fulfill({contentType:"text/plain",body:fs.readFileSync("changelog.txt","utf8")});
   if(name==="/api/config"&&hold.config){const fn=hold.config;hold.config=null;await fn();}
   if(name==="/status"&&hold.status){const fn=hold.status;hold.status=null;await fn();}
   if(name==="/api/config"&&holdConfig){const fn=holdConfig;holdConfig=null;await fn();}
   if(name==="/api/config"&&route.request().method()==="GET")return route.fulfill(failConfig?{status:503,body:"Unavailable"}:{contentType:"application/json",body:JSON.stringify(config())});
   if(name==="/status"&&holdStatus){const fn=holdStatus;holdStatus=null;await fn();}
   if(name==="/status"&&failStatus)return route.fulfill({status:503,body:"Unavailable"});
   for(const [key,path] of [["access","/api/access"],["label","/api/label"],["qr","/qr.js"],["rotate","/api/stream-token/rotate"],["session","/api/session"]])if(name===path&&hold[key]){const fn=hold[key];hold[key]=null;await fn();}
   if(name==="/api/label"&&holdLabel){const fn=holdLabel;holdLabel=null;await fn();}
   if(name==="/api/stream-token/rotate"&&holdRotate){const fn=holdRotate;holdRotate=null;await fn();}
   if(name==="/api/access")return route.fulfill({status:failAccess?503:200,contentType:"application/json",body:JSON.stringify(failAccess?{}:{hostname:"receiver.local",nmea_tcp:{canonical_port:10110,authentication_required:mock.tcpAuthRequired},ble_nus:{name:"Receiver"},...(portal?{portal}:{})})});
   if(name==="/api/label"&&failLabel)return route.fulfill({status:503,body:"Unavailable"});
   // The device answers a rotation with the new key (web.py); a refusal or a lost answer on request.
   if(name==="/api/stream-token/rotate"&&route.request().method()==="POST"){if(rotateFailure==="abort"){mock.streamRotations+=1;mock.streamToken="TOKEN-"+mock.streamRotations;return route.abort();}if(rotateFailure)return route.fulfill({status:rotateFailure,contentType:"application/json",body:"{}"});mock.streamRotations+=1;mock.streamToken="TOKEN-"+mock.streamRotations;return route.fulfill({contentType:"application/json",body:JSON.stringify({stream_token:mock.streamToken})});}
   if(name==="/qr.js"&&failQr)return route.abort();
   return mock.fixture(route);
 });
 const open=async hash=>{await page.goto("http://local.test/#"+hash);await page.reload();await page.waitForFunction(()=>document.querySelector("main").getAttribute("aria-busy")==="false");};
 const count=name=>requests.filter(row=>row[0]===name).length;
 try{
 await diagnosticCounts(browser,fs.readFileSync(process.env.RTK_APP_HTML,"utf8"));
 await regularFaceMissing(browser,fs.readFileSync(process.env.RTK_APP_HTML,"utf8"));
 await maintenanceCases(browser,fs.readFileSync(process.env.RTK_APP_HTML,"utf8"));
 await pageCases({page,mock,count,open,errors,hold,set:{failStatus:value=>{failStatus=value;}}});
 await open("device");await page.waitForSelector(READY);await page.locator('[data-section="status"] [data-changelog] summary').click();await page.locator("[data-changelog] .changelog-notes details").first().waitFor();assert.equal(count("/changelog.txt"),1);
 await connectionCases({page,mock,count,open,errors,hold,set:{config:value=>{wifiConfig=value;},fallback:value=>{fallbackConfigured=value;},failConfig:value=>{failConfig=value;}}});
 await accessCases({page,mock,count,open,errors,hold,set:{portal:value=>{portal=value;},failAccess:value=>{failAccess=value;},failLabel:value=>{failLabel=value;},failQr:value=>{failQr=value;},rotate:value=>{rotateFailure=value;}}});
 await labelCases({page,mock,count,open,errors,hold,set:{failQr:value=>{failQr=value;}}});
 // A held read cannot install or focus the editor after its route has ended.
 let release,arrive;const arrived=new Promise(resolve=>arrive=resolve);holdConfig=()=>{arrive();return new Promise(resolve=>release=resolve);};await page.evaluate(()=>location.hash="device/connections/edit/fallback");await arrived;await page.evaluate(()=>location.hash="device/status");await page.waitForSelector(READY);assert.equal(await page.evaluate(()=>location.hash),"#device/status","the retired Info URL resolves to its canonical route");release();await page.waitForTimeout(100);assert.equal(await page.locator(".configuration-layout").count(),0);
 assert.deepEqual(errors,[]);
 await page.setViewportSize({width:720,height:360});await open("device/connections");await page.waitForSelector(READY);audits.assertLayout(await audits.layoutAudit(page),"short landscape");
 if(process.env.RTK_VISUAL_ARTIFACT_DIR){fs.mkdirSync(process.env.RTK_VISUAL_ARTIFACT_DIR,{recursive:true});await page.setViewportSize({width:390,height:900});await page.evaluate(()=>RtkI18n.setTheme("light"));for(const [name,route] of [["overview","device"],["connections","device/connections"],["access","device/access"]]){await open(route);await page.waitForSelector(READY);await page.screenshot({path:path.join(process.env.RTK_VISUAL_ARTIFACT_DIR,"device-69-"+name+"-pending.png"),fullPage:true});}}
 }finally{await browser.close();}
 console.log("device=ok");
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={main,assertDiagnosticCount,diagnosticCounts,...require("./lib/visual").splitVisualStates(pendingVisualStates,["device.overview"])};
