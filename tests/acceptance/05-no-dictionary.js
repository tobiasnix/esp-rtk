// SPDX-License-Identifier: AGPL-3.0-only
// Z1d (R-112): the app without its dictionary. The build ships tr("key") without the English fallback, so when
// /i18n.js fails to load the shell shows keys and one persistent English line (#i18n-missing, ui.py). These checks
// answer i18n.js with 404 and assert: canonical routes and their titles, real accessible names (Chromium's
// accessibility tree: aria-labelledby before aria-label; an empty referenced label stays empty), the line after a
// failed and after a cancelled sign-out, the stakeout settings sheet (an explicit "" fallback keeps its behaviour),
// and the sign-in page, which keeps its own English fallbacks.
const {chromium}=require("playwright"),assert=require("assert"),fs=require("fs");
const {createMockBoard}=require("./lib/mock-board");
const i18n=require(process.cwd()+"/i18n.js");
const EN=i18n.dictionaries.en;
const NOTICE="Language file not loaded – reload the page.";
// Each route: its title key (null: a data title), representative controls ("role:name") with and without the
// dictionary, and whether it renders completely without it. #measure, #measure/why and #measure/setup already fail
// without the dictionary on 0e2f317 (direct RtkI18n calls); they keep the shell.
// #118: the device page raises no page error without the dictionary; only its display section, which needs the
// dictionary object for language and theme, stays empty (so the page is not complete).
const SHELL=["link:shell.skip_content","link:shell.nav_field","link:app.projects","link:app.device"];
const SHELL_EN=["link:Skip to content","link:Field","link:Projects","link:Device"];
// #112 L1a: the field page (also with the Why focus) names the active project – a data title; the Stakeout entry is gone.
const ROUTES=[
  // #112 B1: the locked primary button names its reason ("Locked · <first red row>"); the bar's "Why not?" is gone (B2).
  ["#measure",null,["button:Measure point Locked · Fix type"],[],false],
  // #112 B2: Why is the open disclosure of the gate card (no sheet): its jumps are buttons of the page.
  ["#measure/why",null,["button:Check connections ›","button:Log"],[],false],
  ["#measure/setup","ui.route_field_setup",["link:Back to Field","radio:Single shot"],["link:shell.back_to"],false],
  ["#projects","app.projects",["button:New project","searchbox:Find a project","tab:Current 2","button:Actions for Project"],
    ["button:New project","searchbox:projects.search","tab:projects.tab_current 2","button:ui.project_menu"],true],
  ["#projects/p1",null,["button:Zoom in","button:Export","tab:Lines 1","tab:Stakeout"],
    ["link:shell.back_to","button:project.zoom_in","button:project.export","tab:project.tab_lines 1","tab:project.tab_points 2","tab:stakeout.entry"],true],
  ["#device","app.device",["link:Diagnostics","button:Sign out"],["link:ui.route_diagnostics"],false],
  ["#device/display","app.device",["radio:English","radio:Contrast"],["link:ui.route_diagnostics"],false],
  ["#device/maintenance","app.device",["button:Restart device","button:Back up (JSON)"],
    ["link:ui.route_diagnostics","button:ui.device_restart","button:ui.guided_backup_restore","button:ui.route_connections"],false]];
// Page errors without the dictionary (0e2f317 had one on #device, gone with #118); with the dictionary there are none.
const KNOWN_ERRORS={};
// A name with a colon makes the snapshot quote the whole line ('link "WLAN at page load: ..."'); the role still counts.
const CONTROL=/^\s*- '?(button|link|textbox|checkbox|radio|switch|tab|combobox|menuitem|spinbutton|searchbox|slider)(?: "((?:[^"\\]|\\.)*)")?/;
const HOOK='globalThis.stakeoutListTest={ctx:null,settings:()=>openStakeoutSettings(stakeoutListTest.ctx)};';

function controls(snapshot){
  return snapshot.split("\n").map(line=>line.match(CONTROL)).filter(Boolean).map(m=>({role:m[1],name:m[2]===undefined?"":JSON.parse('"'+m[2]+'"')}));
}
function unnamed(list){const out={};for(const c of list)if(!c.name.trim())out[c.role]=(out[c.role]||0)+1;return out;}
const FOOTER="})();\n";
const PROBE='liveDialogChecks.add(()=>{globalThis.__z1dTicks=(globalThis.__z1dTicks||0)+1;});'+
  'store.subscribe(state=>{if(state.live&&state.live!==globalThis.__z1dLive){globalThis.__z1dLive=state.live;'+
  'globalThis.__z1dAnswers=(globalThis.__z1dAnswers||0)+1;}});\n';
// Upper bound for one route; the live poll runs every 2 s (Measure, projects) or 5 s (elsewhere).
const SETTLE_MS=15000;
function served(mock,{dictionary,hook=false,probe=false}){
  return async route=>{
    const url=new URL(route.request().url());
    if(url.origin!=="http://local.test")throw Error("external request "+url);
    if(!dictionary&&url.pathname==="/i18n.js")return route.fulfill({status:404,contentType:"text/plain",body:"missing"});
    if(probe&&url.pathname==="/app.js"){
      // Test-only counters in the served copy (never in app.js): the freshness ticker's checks and each new live
      // answer, both registered before any route, so a later reading means that tick or answer was fully handled.
      const source=fs.readFileSync("app.js","utf8");
      assert(source.endsWith(FOOTER));
      return route.fulfill({contentType:"application/javascript",body:source.slice(0,-FOOTER.length)+PROBE+FOOTER});
    }
    if(hook&&url.pathname==="/app.js"){
      // #113 A1: the stakeout settings live on the project's stakeout tab (mountProjectTargets keeps the context).
      const tab='ctx=createStakeoutContext(null,signal,project,tracking,{kind:"targets"}),',raw=fs.readFileSync("app.js","utf8");
      assert.equal(raw.split(tab).length,2,"the tab hook matches once");
      const source=raw.replace(tab,"ctx=stakeoutListTest.ctx="+tab.slice(4));
      assert(source.includes('addEventListener("hashchange",()=>renderRoute());'));
      return route.fulfill({contentType:"application/javascript",body:source.replace('addEventListener("hashchange",()=>renderRoute());',HOOK+'addEventListener("hashchange",()=>renderRoute());')});
    }
    return mock.fixture(route);
  };
}
async function visit(browser,dictionary){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});
  const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",served(mock,{dictionary,probe:true}));
  const seen={};
  for(const [hash] of ROUTES){
    errors.length=0;
    // Without the dictionary #device raises its known error from the ticker's device checks: wait for exactly it.
    const expected=dictionary?[]:KNOWN_ERRORS[hash]||[];
    const arrivals=expected.map(message=>page.waitForEvent("pageerror",{predicate:error=>error.message===message,timeout:SETTLE_MS}));
    await page.goto("http://local.test/"+hash);
    await page.waitForFunction(()=>document.getElementById("app").getAttribute("aria-busy")==="false");
    // Then one more freshness tick and one more live answer after the route has rendered, both fully handled.
    const before=await page.evaluate(()=>[globalThis.__z1dTicks||0,globalThis.__z1dAnswers||0]);
    await page.waitForFunction(([ticks,answers])=>(globalThis.__z1dTicks||0)>ticks&&(globalThis.__z1dAnswers||0)>answers,before,{timeout:SETTLE_MS});
    await Promise.all(arrivals);
    seen[hash]={hash:await page.evaluate(()=>location.hash),title:(await page.locator("#view-title").textContent()).trim(),
      notice:await page.evaluate(()=>{const n=document.getElementById("i18n-missing");return n&&{hidden:n.hidden,text:n.textContent};}),
      controls:controls(await page.locator("body").ariaSnapshot()),text:await page.evaluate(()=>document.body.innerText),
      errors:[...new Set(errors)]};
  }
  return {page,mock,errors,seen};
}

async function routesAndNames(browser){
  const withDictionary=await visit(browser,true),without=await visit(browser,false);
  try{
    for(const [hash,key,representative,representativeKeys,complete] of ROUTES){
      const a=withDictionary.seen[hash],b=without.seen[hash],names=list=>list.map(c=>c.role+":"+c.name);
      assert.equal(b.hash,hash,"route "+hash+" resolves to itself without the dictionary");
      assert.equal(a.hash,hash,"route "+hash+" resolves to itself");
      if(key){assert.equal(b.title,key,hash+": the title is its key");assert.equal(a.title,EN[key],hash+": the title is the EN text");}
      else assert.equal(b.title,a.title,hash+": a data title stays");
      assert.deepEqual(a.errors,[],hash+": no page error with the dictionary");
      assert.deepEqual(b.errors,KNOWN_ERRORS[hash]||[],hash+": exactly the page errors of 0e2f317 without the dictionary "+JSON.stringify(b.errors));
      assert.deepEqual(b.notice,{hidden:false,text:NOTICE},hash+": the persistent line is shown");
      assert.deepEqual(a.notice,{hidden:true,text:NOTICE},hash+": the line stays hidden with the dictionary");
      for(const name of [...SHELL_EN,...representative])assert(names(a.controls).includes(name),hash+": control "+name+" with the dictionary");
      for(const name of [...SHELL,...representativeKeys])assert(names(b.controls).includes(name),hash+": control "+name+" without the dictionary");
      // A route that renders without the dictionary keeps every control; only the names become keys.
      if(complete)assert.deepEqual(b.controls.map(c=>c.role),a.controls.map(c=>c.role),hash+": the same controls in the same order");
      for(const c of b.controls)assert(!/\b(?:undefined|null)\b/.test(c.name),hash+": no undefined/null name: "+c.name);
      assert(!/\b(?:undefined|null)\b/.test(b.text),hash+": no undefined/null text");
      const lost=unnamed(b.controls),before=unnamed(a.controls);
      for(const [role,count] of Object.entries(lost))assert(count<=(before[role]||0),hash+": "+count+" unnamed "+role+" without the dictionary, "+(before[role]||0)+" with it");
    }
  }finally{await withDictionary.page.close();await without.page.close();}
}

async function signOut(browser){
  for(const mode of ["failed","cancelled"]){
    const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});
    const page=await browser.newPage({viewport:{width:1280,height:900}}),errors=[];let deletes=0;
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",async route=>{const url=new URL(route.request().url());
      if(url.pathname==="/api/session"&&route.request().method()==="DELETE"){deletes++;return route.fulfill({status:500,contentType:"application/json",body:'{"error":"unavailable","message":"Temporarily unavailable"}'});}
      return served(mock,{dictionary:false})(route);});
    try{
      await page.goto("http://local.test/#device/maintenance");
      await page.waitForFunction(()=>document.getElementById("app").getAttribute("aria-busy")==="false");
      if(mode==="cancelled"){
        // An unsaved configuration form makes logout() ask first; the question is cancelled.
        await page.evaluate(()=>{const form=document.createElement("div");form.className="configuration-layout";form.dataset.dirty="true";document.getElementById("app-main").append(form);});
        await page.locator("#sign-out").click();await page.waitForSelector("dialog[open]");
        await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
        await page.waitForFunction(()=>document.getElementById("app").getAttribute("aria-busy")==="false"&&!document.getElementById("shell-lock").textContent);
        assert.equal(deletes,0,"a cancelled sign-out sends nothing");
      }else{
        await page.locator("#sign-out").click();
        await page.waitForFunction(()=>document.getElementById("app").getAttribute("aria-busy")==="false"&&!document.getElementById("shell-lock").textContent);
        assert.equal(deletes,1,"the failed sign-out reached the device");
      }
      assert.deepEqual(errors,[],mode+" sign-out: no page error");
      assert.equal(await page.locator("#shell-lock").textContent(),"",mode+" sign-out: the lock slot is released");
      assert.deepEqual(await page.evaluate(()=>{const n=document.getElementById("i18n-missing");return {hidden:n.hidden,text:n.textContent};}),{hidden:false,text:NOTICE},mode+" sign-out keeps the line");
      assert(await page.locator("#i18n-missing").isVisible(),mode+" sign-out: the line is visible");
      assert.equal(await page.evaluate(()=>location.hash),"#device/maintenance");
    }finally{await page.close();}
  }
}

async function stakeoutSettings(browser){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});
  mock.stakeoutReset();const m=mock.stakeoutMock;
  const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",served(mock,{dictionary:false,hook:true}));
  try{
    await page.goto("http://local.test/#projects/p1/stakeout");
    await page.waitForFunction(()=>globalThis.stakeoutListTest&&stakeoutListTest.ctx);
    await page.evaluate(()=>stakeoutListTest.settings());await page.waitForSelector("dialog.stakeout-settings[open]");
    await page.locator('dialog input[name=tolerance_m]').fill("1");await page.locator('dialog input[name=fine_radius_m]').fill("1");
    const before=m.settingsPuts.length;
    // The save button's label is that empty fallback too, so the button has no size to click: activate it directly.
    await page.locator('dialog [data-action=save-settings]').evaluate(button=>button.click());
    await page.waitForTimeout(1000);
    // stakeoutSettingsError returns tr("stakeout.settings_pair","") - an explicit empty fallback the build keeps. The
    // falsy "" lets the sheet go on exactly as before Z1d (measured on 0e2f317: no validation alert, no PUT); a
    // removed fallback would give the truthy key and show "stakeout.settings_pair" in the alert.
    assert.equal(await page.locator("dialog [role=alert]:not([hidden])").count(),0,"no validation alert, as before Z1d");
    assert(!(await page.evaluate(()=>document.body.innerText)).includes("stakeout.settings_pair"),"the validation key is not shown");
    assert.equal(m.settingsPuts.length,before,"nothing is sent, as before Z1d");
    assert.deepEqual(errors,[],"the stakeout list and its sheet run without page errors, as on 0e2f317: "+errors.join(" | "));
  }finally{await page.close();}
}

async function signIn(browser){
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_LOGIN_HTML,"utf8")});
  const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  const respond=served(mock,{dictionary:false});
  let status=401;
  await page.route("http://local.test/**",route=>{
    if (new URL(route.request().url()).pathname !== "/api/session" || route.request().method() !== "POST") return respond(route);
    if (status === 0) return route.abort();
    return route.fulfill({status, contentType:"application/json", body:"{}"});
  });
  try{
    await page.clock.install();
    await page.goto("http://local.test/");
    const submit=page.getByRole("button",{name:"Sign in",exact:true});
    const input=page.getByLabel("Device code",{exact:true});
    const notice=page.locator("#v2-login-state");
    assert.equal(await page.locator(".login-panel h1").textContent(),"Rover <7>");
    assert(await page.locator(".login-switches").isHidden());
    await page.getByRole("button",{name:"Show",exact:true}).click();
    assert.equal(await input.getAttribute("type"),"text");
    await page.getByRole("button",{name:"Hide",exact:true}).click();
    assert.equal(await input.getAttribute("type"),"password");
    await input.fill("ABC");
    await submit.click();
    await notice.filter({hasText:"The device code was not accepted."}).waitFor();
    status=429;
    await submit.click();
    await notice.filter({hasText:"Too many attempts."}).waitFor();
    assert(await submit.isDisabled());
    await page.clock.runFor(61000);
    assert(await submit.isEnabled());
    status=0;
    await submit.click();
    await notice.filter({hasText:"No complete answer from the device."}).waitFor();
    status=200;
    await submit.click();
    await page.waitForURL("http://local.test/?signed_in=1#measure");
    assert.deepEqual(errors,[]);
  }finally{await page.close();}
}

async function main(){
  const browser=await chromium.launch({headless:true});
  try{await routesAndNames(browser);await signOut(browser);await stakeoutSettings(browser);await signIn(browser);}
  finally{await browser.close();}
  console.log("no-dictionary=ok");
}

if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={visualStates:[]};
