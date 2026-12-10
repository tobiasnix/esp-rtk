// SPDX-License-Identifier: AGPL-3.0-only
// #113 A1 (S14): the target list is the project's stakeout tab (mountProjectTargets). The hook keeps the tab's context.
const {chromium}=require("playwright"),assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./lib/mock-board");
const audits=require("./lib/audits"),dictionary=require(path.resolve(__dirname,"../../i18n.js")).dictionaries;
const HOOK='globalThis.stakeoutListTest={ctx:null,forget:()=>stakeoutSetCache.clear(),order:id=>(stakeoutOrders.get(id)||{ids:[]}).ids.slice(),mode:id=>(stakeoutOrders.get(id)||{}).mode,refresh:()=>stakeoutListTest.ctx.refreshOverview()};';
const CTX='ctx=createStakeoutContext(null,signal,project,tracking,{kind:"targets"}),';
const TAB="#project-stakeout";
function fixture(mock){const original=mock.fixture;return async route=>{const url=new URL(route.request().url());if(url.origin!=="http://local.test")throw Error("external request");if(url.pathname==="/app.js"){const source=fs.readFileSync("app.js","utf8");assert.equal(source.split(CTX).length,2,"the tab hook matches once");return route.fulfill({contentType:"application/javascript",body:source.replace(CTX,"ctx=stakeoutListTest.ctx="+CTX.slice(4)).replace('addEventListener("hashchange",()=>renderRoute());',HOOK+'addEventListener("hashchange",()=>renderRoute());')});}return original(route);};}
function configure(mock,count=1){mock.stakeoutReset();const m=mock.stakeoutMock;const original=m.sets.p1[0];m.sets.p1=Array.from({length:count},(_,i)=>{const doc=structuredClone(original),id="so-0000000"+(i+1);doc.set_id=id;doc.reference_frame=i?null:"ETRS89";doc.reference_frame_epoch=i?null:"2010.0";doc.source.filename="Synthetic targets "+i+".geojson";doc.parts=doc.parts.slice(0,2).map((part,j)=>({...part,part_id:id+"/"+(j+1)}));doc.targets=doc.targets.slice(0,6).map((target,j)=>({...target,tid:id+"/"+(j<4?1:2)+"/"+(j<4?j+1:j-3),part_id:id+"/"+(j<4?1:2),name:"Target "+(j+1),props:{code:"C"+j,type:"marker",description:"Synthetic <img src=x>"}}));return doc;});m.wp4a=true;m.progressLive=true;for(const doc of m.sets.p1){const a=doc.targets;m.targets[a[1].tid]={status:"confirmed",gen:0,mode:"verified",point_id:"synthetic-point",deviation:[.031,.02,.024]};m.targets[a[2].tid]={status:"confirmed",gen:0,mode:"manual",point_id:null};m.targets[a[3].tid]={status:"skipped",gen:0,mode:null,point_id:null};}return m;}
const rows=page=>page.locator(TAB+" [data-target-list] [data-tid]");
const order=page=>rows(page).evaluateAll(nodes=>nodes.map(node=>node.dataset.tid));
const settled=page=>page.waitForFunction(()=>{const ctx=stakeoutListTest.ctx;return Boolean(ctx&&ctx.overview&&ctx.setsState!=="loading");});
const lead=page=>page.locator(TAB+' [data-action="guide"]');
async function openTab(page,hash="projects/p1/stakeout",ready=settled){await page.goto("http://local.test/#"+hash);await page.waitForSelector(TAB+":not([hidden]) .stakeout-page");if(ready)await ready(page);}
// Every visible disabled control names its reason, at most one primary action on the whole page, nothing narrower than a touch target.
async function audit(page,label){
  assert.deepStrictEqual(await audits.auditDisabledReason(page,TAB+" *"),[],label+": disabled reasons");
  assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+": one primary action on the whole page (tab and action bar)");
  assert.deepStrictEqual(await audits.auditContrast(page,TAB+" *"),[],label+": contrast");
  const geometry=await page.evaluate(tab=>{const shown=el=>el.checkVisibility()&&el.getBoundingClientRect().height>0;return{overflow:document.documentElement.scrollWidth>innerWidth,small:[...document.querySelectorAll(tab+" button,"+tab+" a[href],"+tab+" summary")].filter(shown).filter(el=>el.getBoundingClientRect().height<47.5).map(el=>el.className||el.tagName)};},TAB);
  assert.deepStrictEqual(geometry,{overflow:false,small:[]},label+": geometry");
}
async function newPage(browser,mock,width=390,language="en"){const page=await browser.newPage({viewport:{width,height:900}}),errors=[];await page.addInitScript(language=>localStorage.setItem("rtk-language",language),language);page.on("pageerror",error=>errors.push(error.message));return{page,errors};}

// Bookmarks: the canonical target-list link selects the tab, and retired aliases fall back to the project.
async function testBookmarks(browser){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});configure(mock);const {page,errors}=await newPage(browser,mock);
  try{
    await page.route("**/*",fixture(mock));
    // Fix round 1 (finding 7): the count is taken before the navigation; the bookmark adds its one entry, its canonical
    // form none (a pushState in canonicalization fails here).
    await page.goto("http://local.test/#projects");await page.waitForFunction(()=>document.querySelector("main")?.children.length>0);const entries=await page.evaluate(()=>history.length);
    await page.evaluate(()=>{location.hash="projects/p1/stakeout/targets";});await page.waitForFunction(()=>location.hash==="#projects/p1");
    assert.equal(await page.evaluate(()=>history.length),entries+1,"one history entry for the navigation, none for its canonical form");
    await openTab(page);
    assert.equal(await page.locator('[data-project-tab="stakeout"]').getAttribute("aria-selected"),"true");
    // #113 B1: #measure/stakeout is the field page's stakeout mode (no redirect).
    await page.goto("http://local.test/#measure/stakeout");await page.waitForSelector(".field-lead .stakeout-guide");
    assert.match(await page.evaluate(()=>location.hash),/^#measure\/stakeout(\/|$)/,"the field page's stakeout mode (it names its target in place)");
    await page.goto("http://local.test/#projects/p1/stakeout/target/so-00000001%2F1%2F1");await page.waitForFunction(()=>location.hash==="#projects/p1");
    assert.equal(await page.locator(".stakeout-overview").count(),0,"the overview page is gone");
    await openTab(page);await lead(page).click();await page.waitForFunction(()=>location.hash==="#measure/stakeout/so-00000001%2F1%2F1");await page.waitForSelector(".stakeout-guide");
    assert.deepStrictEqual(errors,[]);console.log("stakeout-list-bookmarks=ok");
  }finally{await page.close();}
}

// Read completeness: the distance snapshot survives partial reads; retry lives in the set's disclosure; a late read after
// leaving changes nothing.
async function testReadCompleteness(browser){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")}),m=configure(mock,2),{page,errors}=await newPage(browser,mock),ids=["so-00000001","so-00000002"],normal=fixture(mock);let hold=false,held=[],fail="";
  m.targets={};m.sets.p1.forEach((doc,i)=>{doc.parts=doc.parts.slice(0,1);doc.targets=doc.targets.slice(0,2);doc.targets.forEach((target,j)=>{target.part_id=doc.parts[0].part_id;target.lat_e8=m.packet.position.lat_e8+[[3000,100],[1000,5000]][i][j];target.lon_e8=m.packet.position.lon_e8;});});
  await page.route("**/*",route=>{const url=new URL(route.request().url()),id=url.searchParams.get("set_id");if(url.pathname==="/api/stakeout"&&id){if(fail==="all"||fail===id)return route.fulfill({status:503,contentType:"application/json",body:'{"error":"synthetic_read_failure","message":"Synthetic set read failed"}'});if(hold&&id===ids[1]){held.push(route);return;}}return normal(route);});
  const waitHeld=async()=>{for(let i=0;i<100&&!held.length;i++)await page.waitForTimeout(20);assert(held.length);},release=async()=>{hold=false;for(const route of held)await route.fulfill({contentType:"application/json",body:JSON.stringify(m.sets.p1[1])}).catch(()=>{});held=[];};
  try{
    await openTab(page,"projects/p1/stakeout",page=>page.waitForFunction(()=>stakeoutListTest.ctx?.setsState==="ready"));
    await page.locator(TAB).getByRole("radio",{name:"Distance",exact:true}).click();const expected=[ids[0]+"/1/2",ids[1]+"/1/1",ids[0]+"/1/1",ids[1]+"/1/2"];assert.deepStrictEqual(await order(page),expected);
    // Loading: the lead is locked with its reason, never "no open target".
    hold=true;await page.evaluate(()=>{stakeoutListTest.forget();stakeoutListTest.refresh();});await waitHeld();
    assert(await lead(page).isDisabled());assert((await page.locator(TAB+" .targets-head").innerText()).includes("Loading"));await audit(page,"loading");
    await release();await page.waitForFunction(()=>stakeoutListTest.ctx.setsState==="ready");
    // Partial: no rows, the lead says why, the progress counts stay; the snapshot is kept.
    fail="all";await page.evaluate(()=>{stakeoutListTest.forget();stakeoutListTest.refresh();});await page.waitForFunction(()=>stakeoutListTest.ctx.setsState==="partial");
    assert.equal(await rows(page).count(),0);assert(await lead(page).isDisabled());assert((await page.locator(TAB+" .targets-head").innerText()).includes("unavailable"));assert(!(await page.locator(TAB+" .targets-head").innerText()).includes(dictionary.en["stakeout.all_done"]));
    assert.deepStrictEqual(await page.evaluate(()=>stakeoutListTest.order("p1")),expected);await audit(page,"partial");
    fail=ids[1];const first=page.locator(TAB+' [data-set-id="'+ids[0]+'"]');await first.locator("summary").click();await first.getByRole("button",{name:"Try again",exact:true}).click();
    await page.waitForFunction(()=>stakeoutListTest.ctx.setsState==="partial"&&document.querySelectorAll('#project-stakeout [data-target-list] [data-tid]').length===2);
    fail="";const second=page.locator(TAB+' [data-set-id="'+ids[1]+'"]');await second.locator("summary").click();await second.getByRole("button",{name:"Try again",exact:true}).click();
    await page.waitForFunction(()=>stakeoutListTest.ctx.setsState==="ready");assert.deepStrictEqual(await order(page),expected);assert(!await lead(page).isDisabled());
    // A late read after leaving the page repaints nothing and republishes no order.
    hold=true;await page.evaluate(()=>{stakeoutListTest.forget();stakeoutListTest.refresh();});await waitHeld();await page.evaluate(()=>location.hash="#measure");await page.waitForSelector(".readiness-hero");await release();await page.waitForTimeout(30);
    assert.equal(await page.locator(".stakeout-page").count(),0);assert.deepStrictEqual(await page.evaluate(()=>stakeoutListTest.order("p1")),expected);assert.deepStrictEqual(errors,[]);
    console.log("stakeout-order-faults=ok");
  }finally{await page.close();}
}

// The tab's writes and its quiet repaint: switches, settings, removal with the confirmed count.
async function testWrites(browser){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")}),m=configure(mock),{page,errors}=await newPage(browser,mock);
  try{
    await page.route("**/*",fixture(mock));await openTab(page);
    assert.equal(await rows(page).count(),6);const texts=await rows(page).allInnerTexts();
    assert(texts[1].includes("0.03 m")&&texts[1].includes(dictionary.en["stakeout.status.confirmed"]),texts[1]);assert(texts[2].includes(dictionary.en["stakeout.list.manual"]),texts[2]);
    assert.equal(await page.locator(TAB+" img").count(),0,"user data stays text");
    const defaultOrder=await order(page);await page.locator(TAB).getByRole("radio",{name:"Distance",exact:true}).click();
    const result=await page.evaluate(async()=>{const ctx=stakeoutListTest.ctx,list=document.querySelector("#project-stakeout [data-target-list]"),before=[...list.children];let mutations=0;const observer=new MutationObserver(records=>mutations+=records.length);observer.observe(list,{attributes:true,subtree:true,childList:true,characterData:true});for(let i=0;i<10;i++)ctx.notify("tick",performance.now());await Promise.resolve();observer.disconnect();return{mutations,same:before.every((row,i)=>list.children[i]===row)};});
    assert.deepStrictEqual(result,{mutations:0,same:true},"an equal model changes no list DOM");
    await page.locator(TAB).getByRole("radio",{name:"Import order",exact:true}).click();assert.deepStrictEqual(await order(page),defaultOrder);
    const card=page.locator(TAB+' [data-set-id="so-00000001"]');await card.locator("summary").click();await audit(page,"set disclosure open");
    assert.equal(await card.locator("a[download]").count(),2);assert((await card.locator("a[download]").evaluateAll(links=>links.map(a=>a.getAttribute("href")))).every(href=>href.includes("set_id=so-00000001")));
    await card.locator("[role=switch]").first().click();await page.waitForFunction(()=>document.querySelector("#project-stakeout [data-target-list] [data-tid]").dataset.tid.endsWith("/1/4"));
    m.actionAnswers.set_order=[{status:409,body:{error:"recording_active",message:"Synthetic refusal"}}];
    const reopened=page.locator(TAB+' [data-set-id="so-00000001"]');if(!await reopened.evaluate(node=>node.open))await reopened.locator("summary").click();
    await reopened.locator("[role=switch]").last().click();await page.waitForSelector(TAB+" [data-set-error]:not([hidden])");assert.equal(await reopened.locator("[role=switch]").last().getAttribute("aria-checked"),"false");
    // Settings: a refused pair stays in the sheet; defaults and a retry save.
    await page.locator(TAB+" .targets-controls .kit-button").last().click();await page.waitForSelector("dialog.stakeout-settings[open]");
    await page.locator("dialog input[name=tolerance_m]").fill("1");await page.locator("dialog input[name=fine_radius_m]").fill("1");await page.getByRole("button",{name:"Save",exact:true}).click();await page.waitForSelector("dialog [role=alert]:not([hidden])");assert.equal(m.settingsPuts.length,0);
    await page.getByRole("button",{name:"Factory defaults",exact:true}).click();await page.getByRole("button",{name:"Save",exact:true}).click();await page.waitForSelector("dialog.stakeout-settings",{state:"detached"});assert.equal(m.settingsPuts.length,1);
    // Removal: the dialog names the confirmed count; a changed count keeps the set and shows why.
    m.actionAnswers.delete_set=[{status:409,body:{error:"confirmed_changed",message:"Changed"}}];const target=page.locator(TAB+' [data-set-id="so-00000001"]');if(!await target.evaluate(node=>node.open))await target.locator("summary").click();
    await target.locator(".danger").click();assert((await page.locator("dialog[open]").innerText()).includes("2 confirmed"));await page.locator("dialog[open] .danger").click();await page.waitForSelector(TAB+" [data-set-error]:not([hidden])");
    assert.equal(m.sets.p1.length,1);assert.deepStrictEqual(errors,[]);console.log("stakeout-list-writes=ok");
  }finally{await page.close();}
}

// The ten states of the tab (plan A1.1 step 3) and, since fix round 1, the empty inactive project; each audited at a phone and a desktop width, in both languages.
const STATES=[
  ["empty",({mock})=>configure(mock,0),async page=>{assert(await page.locator(TAB+" .targets-empty").isVisible());assert(!await page.locator(TAB+" .targets-filled").isVisible());}],
  ["loading",({mock,hold})=>{configure(mock);hold.sets=true;},async page=>{assert(await lead(page).isDisabled());},page=>page.waitForSelector(TAB+' [data-action="guide"]')],
  ["import order",({mock})=>configure(mock),async page=>{assert.equal(await rows(page).count(),6);assert(!await lead(page).isDisabled());}],
  ["distance",({mock})=>configure(mock),async page=>{await page.locator(TAB).getByRole("radio",{name:/Distance|Entfernung/}).click();assert.equal(await page.evaluate(()=>stakeoutListTest.mode("p1")),"distance");}],
  ["without position",({mock})=>{const m=configure(mock);m.packet.position=null;m.packet.stale=true;},async page=>{assert(await page.locator(TAB).getByRole("radio",{name:/Distance|Entfernung/}).isDisabled());}],
  ["inactive empty",({mock})=>{configure(mock,0);mock.tracking.active_project_id="p2";},async page=>{assert(await page.locator(TAB+" .targets-empty").isVisible());assert.equal(await page.locator(TAB+" .targets-empty .primary").count(),0);}],
  ["inactive",({mock})=>{configure(mock);mock.tracking.active_project_id="p2";},async page=>{assert(await lead(page).isDisabled());assert.equal(await page.locator(TAB+" [data-target-list] a[href]").count(),0);}],
  ["partial read",({mock,hold})=>{configure(mock);hold.fail=true;},async page=>{assert(await lead(page).isDisabled());assert.equal(await rows(page).count(),0);}],
  ["progress missing",({mock})=>{const m=configure(mock);m.progressFail="busy";},async page=>{assert(await page.locator(TAB+' [data-notice="stakeout-progress"]').isVisible());assert(await lead(page).isDisabled());}],
  ["frame banner",({mock})=>configure(mock,2),async page=>{assert.equal(await page.locator(TAB+" .kit-callout").count(),1);}],
  ["set disclosure open",({mock})=>configure(mock),async page=>{await page.locator(TAB+" .kit-disclosure summary").first().click();assert(await page.locator(TAB+" .kit-disclosure .danger").first().isVisible());}],
];
async function testStates(browser){
  let count=0;
  for(const [name,setup,check,ready] of STATES)for(const [width,language] of [[320,"en"],[1280,"en"],[360,"de"]]){
    const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")}),hold={},{page,errors}=await newPage(browser,mock,width,language),normal=fixture(mock);setup({mock,hold});
    await page.route("**/*",route=>{const url=new URL(route.request().url());if(url.pathname==="/api/stakeout"&&url.searchParams.get("set_id")){if(hold.sets)return;if(hold.fail)return route.fulfill({status:503,contentType:"application/json",body:'{"error":"synthetic_read_failure","message":"Synthetic set read failed"}'});}return normal(route);});
    try{await openTab(page,"projects/p1/stakeout",ready||settled);await check(page);await audit(page,name+" "+width+" "+language);assert.deepStrictEqual(errors,[],name);count++;}finally{await page.close();}
  }
  assert.equal(count,STATES.length*3);console.log("stakeout-list-states="+count);
}

async function main(){
  const browser=await chromium.launch({headless:true});
  try{await testBookmarks(browser);await testReadCompleteness(browser);await testWrites(browser);await testStates(browser);}finally{await browser.close();}
  console.log("stakeout-list=ok");
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
const pendingVisualStates=[{name:"stakeout.list-mixed",count:1},{name:"stakeout.list-empty",count:0},{name:"stakeout.list-four",count:4},{name:"stakeout.list-stale",count:1,stale:true}].map(state=>({name:state.name,route:"projects/p1/stakeout",landmarks:[TAB,".app-header"],fixture:mock=>{configure(mock,state.count);if(state.stale){mock.stakeoutMock.packet.position=null;mock.stakeoutMock.packet.stale=true;}mock.fixture=fixture(mock);},ready:TAB+" .stakeout-page",prepare:page=>page.waitForFunction(()=>stakeoutListTest.ctx&&stakeoutListTest.ctx.sequence!==null)}));
require("./lib/visual-other-stakeout").list(pendingVisualStates);
pendingVisualStates.push(...require("./lib/visual-other-list").states({fixture,configure}));
module.exports={main,fixture,configure,...require("./lib/visual").splitVisualStates(pendingVisualStates,["stakeout.list-mixed"])};
