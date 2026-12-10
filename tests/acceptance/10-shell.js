// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const WHY=".readiness-hero details.kit-disclosure",WHY_OPEN=WHY+"[open]";
const {createMockBoard}=require("./lib/mock-board");
const audits=require("./lib/audits"),{auditTargets,auditContrast,auditFocus,layoutAudit,assertLayout}=audits;
// The root matrix leaves #shell-bottom out: Measure's legacy dock keeps its screen text sizes until #112 replaces it;
// the shell's own action bar is audited with setActionBar below.
const CHROME_SCOPE=".app-header *,.mobile-nav *,.app-sidebar *,#shell-bottom *,#shell-connection *";
const DICT=()=>require(path.join(process.cwd(),"i18n.js")).dictionaries;
const roots=[["measure",".readiness-hero"],["projects",".project-list"],["device",".device-overview"]];
// #110: further roots and the area (or bridge entry) they mark as current.
const extraRoots=[["device/status",'.device-page[data-ready="true"]',"device"],["device/connections",'.device-page[data-ready="true"]',"device"],["device/display",'.device-page[data-ready="true"]',"device"],["archive",".project-library-tabs","projects"],["measure/why",".readiness-hero","measure"]];
// #113 A1: measure/stakeout is no page of its own any more; it lands on the active project's stakeout tab (tested below).
const hook='window.__shellTest={shell,modal,shellSignOut,quietLive:()=>{clearInterval(pollTimer);liveSource.stop();},updateGlobalStatus,ageLive:ms=>{liveAt=performance.now()-ms;},showFeedback,renderFeedback,dismissFeedback,renderRoute,store,currentRoute,routeParent,signal:()=>activeController.signal,VIEW_MOUNTS,onMeasureScreen,refreshCaptureBar,setCaptureRun:value=>{captureRun=value;applyCaptureLock();},pollLive,pollBusy:()=>pollBusy};\n';
async function main(){
  const {chromium}=require("playwright"),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),mock=createMockBoard({html});
  mock.stakeoutReset();
  const artifacts=process.env.RTK_SHELL_ARTIFACT_DIR||"/tmp/esp-rtk-shell-artifacts";fs.mkdirSync(artifacts,{recursive:true});
  const browser=await chromium.launch({headless:true}),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  await page.addInitScript(()=>{window.__sheetPushes=[];const push=history.pushState.bind(history);history.pushState=(state,...args)=>{window.__sheetPushes.push(state);return push(state,...args);};});
  await page.route("http://local.test/**",route=>{
    if(new URL(route.request().url()).pathname==="/changelog.txt")return route.fulfill({contentType:"text/plain",body:fs.readFileSync(path.join(process.cwd(),"changelog.txt"),"utf8")});
    if(new URL(route.request().url()).pathname==="/app.js"){
      const source=fs.readFileSync(path.join(process.cwd(),"app.js"),"utf8"),served=source.replace(/\}\)\(\);\n$/,hook+"})();\n");assert.notEqual(source,served);return route.fulfill({contentType:"application/javascript",body:served});
    }return mock.fixture(route);
  });
  const ready=async selector=>{await page.waitForSelector(selector);await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");};
  const go=async(route,selector)=>{
    const dirty=await page.locator('.configuration-layout[data-dirty="true"]').count(),before=await page.evaluate(()=>location.hash);
    await page.evaluate(route=>window.__shellTest.shell.navigate(route),route);
    if(dirty&&before!=="#"+route){const dialog=page.locator("dialog[open]");await dialog.waitFor();assert.equal(await page.evaluate(()=>location.hash),before,"dirty navigation waits for consent");await dialog.locator("button[type=button]").click();await page.waitForFunction(()=>!document.querySelector("dialog[open]"));assert.equal(await page.evaluate(()=>location.hash),before,"cancel keeps configuration");await page.evaluate(route=>window.__shellTest.shell.navigate(route),route);await page.locator("dialog[open] button[type=submit]").click();}
    await page.waitForFunction(route=>location.hash==="#"+route&&window.__shellTest.store.state.route.path===route,route);await ready(selector);
  };
  const geometry=()=>page.evaluate(()=>{const rect=selector=>{const node=document.querySelector(selector),r=node.getBoundingClientRect();return{top:r.top,bottom:r.bottom,left:r.left,right:r.right,width:r.width,height:r.height,hidden:!node.checkVisibility()};};return{scrollY,viewport:{width:innerWidth,height:innerHeight},hero:rect(".readiness-hero"),footer:rect("#shell-bottom"),capture:rect("#shell-capture"),actions:rect("#shell-action-bar"),mode:document.querySelector("#shell-bottom").dataset.placement||"fixed"};});
  const sessionDeletes=[];page.on("request",request=>{if(new URL(request.url()).pathname==="/api/session"&&request.method()==="DELETE")sessionDeletes.push(request.url());});
  // Header model (#110 Task 3): Device action, back target, breadcrumb from 900 px, the #112 configuration at 320/390.
  const headerChecks=async()=>{
    await page.setViewportSize({width:390,height:844});await go("device",".device-overview");
    assert.equal(await page.locator('#header-extra > a.header-link[href="/#device/diagnostics"]').count(),1,"Device action");
    assert((await page.locator("#header-extra > a.header-link").boundingBox()).height>=47.5,"Device action height");
    // #118: the device sections are roots; Diagnostics is the sub-page with the back target "Device".
    await go("device/diagnostics",".diagnostics-summary");
    for(const [language,label] of ["en","de"].map(language=>[language,DICT()[language]["shell.back_to"].replace("{context}",DICT()[language]["app.device"])])){await page.evaluate(language=>RtkI18n.setLanguage(language),language);await ready(".diagnostics-summary");assert.equal(await page.locator("#view-back").getAttribute("aria-label"),label);}
    await page.evaluate(()=>RtkI18n.setLanguage("en"));await ready(".diagnostics-summary");
    assert(!await page.locator("#view-kicker").isVisible(),"no breadcrumb below 900 px");
    await page.setViewportSize({width:1280,height:900});assert.equal(await page.locator("#view-kicker").innerText(),"Device /","breadcrumb from 900 px");
    for(const width of [320,390]){
      await page.setViewportSize({width,height:844});await go("measure",".readiness-hero");
      await page.evaluate(()=>{const t=window.__shellTest,b=(label,text)=>{const node=document.createElement("button");node.type="button";node.className="btn secondary";node.setAttribute("aria-label",label);node.textContent=text;return node;};t.shell.setHeader({kind:"root",title:"Project with a long readable name",titleAction:b("Switch project","⇄"),action:b("Field setup","⚙"),signal:t.signal()});});
      const parts=await page.evaluate(()=>{const r=node=>node.getBoundingClientRect(),title=document.querySelector("#view-title"),swap=document.querySelector("#view-title-action button"),pill=document.querySelector("#live-state"),action=document.querySelector("#header-extra button"),header=document.querySelector(".app-header"),cut=(a,b)=>a.left<b.right-.5&&b.left<a.right-.5&&a.top<b.bottom-.5&&b.top<a.bottom-.5;
        return{title:title.checkVisibility()&&r(title).width>0&&title.textContent.length>0,cuts:[cut(r(title),r(pill)),cut(r(title),r(action)),cut(r(pill),r(action)),cut(r(swap),r(pill))],swap:[r(swap).width,r(swap).height],fits:header.scrollWidth<=header.clientWidth};});
      assert(parts.title&&parts.fits&&parts.cuts.every(cut=>!cut)&&parts.swap.every(size=>size>=47.5),"#112 header "+width+" "+JSON.stringify(parts));
      assert.deepStrictEqual(await auditTargets(page),[],"#112 header targets "+width);
    }
    await go("projects",".project-list");
  };
  // Sign-out (#110 Task 3, R-14): an unsaved field setup gets its own question before the session DELETE.
  const signOutConsent=async()=>{
    const dict=DICT();
    await page.setViewportSize({width:1280,height:900});
    for(const language of ["de","en"]){
      await page.evaluate(language=>RtkI18n.setLanguage(language),language);await go("measure/setup",".field-setup-layout");
      const height=page.locator("#field-setup-antenna-height");await height.fill(language==="de"?"1,23":"1.23");
      const before=sessionDeletes.length;await page.locator("#sign-out").click();await page.waitForSelector("dialog[open]");
      assert.equal(await page.locator("dialog[open]").count(),1,"one question");
      assert.equal(await page.locator("dialog[open] h2").first().innerText(),dict[language]["shell.sign_out_unsaved"],language+" sign-out question");
      assert(!(await page.locator("dialog[open]").innerText()).includes(dict[language]["ui.sign_in_again"]),"not the session question");
      assert.equal(sessionDeletes.length,before,"no DELETE before consent");
      await page.locator("dialog[open]").getByRole("button",{name:dict[language]["shell.sign_out_stay"],exact:true}).click();await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      assert.equal(await height.inputValue(),language==="de"?"1,23":"1.23","Stay keeps the draft");assert.equal(sessionDeletes.length,before,"Stay sends no DELETE");
      const live=await page.waitForResponse(response=>new URL(response.url()).pathname==="/api/ui/live",{timeout:10000}).catch(()=>null);assert(!live||live.status()===200,"session kept");
    }
    // Finding 1 (R-47): a failed sign-out releases the lock and keeps the draft.
    const consent=async()=>{await page.locator("#sign-out").click();await page.waitForSelector("dialog[open]");await page.locator("dialog[open]").getByRole("button",{name:DICT().en["shell.sign_out_discard"],exact:true}).click();};
    const locked=()=>page.evaluate(()=>["#field-setup-antenna-height","#mobile-nav","#desktop-nav",'[data-action="save-field-setup"]',"#live-state","#sign-out"].map(selector=>Boolean(document.querySelector(selector).closest("[inert]"))));
    const puts=[];page.on("request",request=>{if(request.method()==="PUT")puts.push(new URL(request.url()).pathname);});
    await page.evaluate(()=>{const t=window.__shellTest;for(const key of ["one","two","three"])t.showFeedback({key,kind:"critical",text:"Message "+key});});
    let held=mock.holdNext((path,method)=>path==="/api/session"&&method==="DELETE",500);await consent();
    await Promise.race([held.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("sign-out DELETE not held")),5000))]);
    assert.deepStrictEqual(await locked(),[true,true,true,true,true,true],"editing, actions, header and navigation are inert while the DELETE is pending");
    // S1 fix wave B4 (D8): the locked UI says why: app root busy, one "Signing out …" line in the dock and the announcer, busy control.
    // R-58 item 4: its own slot (never pushed out by other messages) and a status region outside the busy app.
    const why=()=>page.evaluate(()=>{const lock=document.querySelector("#shell-lock");return{busy:document.querySelector("#app").getAttribute("aria-busy"),line:lock.checkVisibility()&&lock.getBoundingClientRect().height>0?lock.textContent:null,role:lock.getAttribute("role"),outside:!lock.closest("[aria-busy=true]"),control:document.querySelector("#sign-out").getAttribute("aria-busy")};});
    const signing=DICT().en["shell.signing_out"];
    assert.deepStrictEqual(await why(),{busy:"true",line:signing,role:"status",outside:true,control:"true"},"pending sign-out shows why the UI is locked");
    // C1 (R-50): the dirty field setup's Save in the action strip cannot write while the DELETE is pending (pointer or keyboard).
    const putsBefore=puts.length,save=await page.locator('[data-action="save-field-setup"]').boundingBox();
    await page.mouse.click(save.x+save.width/2,save.y+save.height/2);
    await page.evaluate(()=>document.querySelector('[data-action="save-field-setup"]').focus());await page.keyboard.press("Enter");await page.keyboard.press("Space");
    await page.waitForTimeout(300);assert.equal(puts.length,putsBefore,"no PUT during the pending sign-out");
    held.release();await page.waitForFunction(()=>!document.querySelector("#app-main").inert&&document.querySelector(".feedback-item.critical"));
    assert.deepStrictEqual(await locked(),[false,false,false,false,false,false],"a failed sign-out releases the lock");
    assert.deepStrictEqual(await page.evaluate(()=>[document.querySelector("#app").getAttribute("aria-busy"),document.querySelector("#shell-lock").textContent]),["false",""],"a failed sign-out clears the busy state");
    await page.waitForFunction(()=>document.activeElement===document.querySelector("#sign-out"),null,{timeout:2000}).catch(()=>assert.fail("focus returns to the sign-out control"));
    assert.equal(await page.locator("#field-setup-antenna-height").inputValue(),"1.23","the draft survives a failed sign-out");
    await page.evaluate(()=>document.querySelectorAll(".feedback-item.critical").forEach(node=>node.remove()));
    // Consent, pending DELETE: an edit attempt changes nothing, a second activation adds nothing, one DELETE, no later question.
    const before=sessionDeletes.length;held=mock.holdNext((path,method)=>path==="/api/session"&&method==="DELETE");await consent();
    await Promise.race([held.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("sign-out DELETE not held")),5000))]);
    assert.equal(await page.locator("#field-setup-antenna-height").isEditable({timeout:500}).catch(()=>false)&&await page.locator("#field-setup-antenna-height").evaluate(node=>!node.closest("[inert]")),false,"the editor is inert");
    await page.evaluate(()=>{document.querySelector("#sign-out").click();});assert.equal(await page.locator("dialog[open]").count(),0,"a second activation asks nothing");
    held.release();await page.waitForFunction(()=>location.hash==="#measure"&&document.querySelector(".readiness-hero"));await ready(".readiness-hero");
    assert.equal(sessionDeletes.length,before+1,"one DELETE after consent");assert.equal(await page.locator("dialog[open]").count(),0,"no second question");
    await page.setViewportSize({width:390,height:844});await go("device",".device-overview");
    const mobile=page.locator("[data-shell-signout]");assert.equal(await mobile.count(),1);assert(await mobile.isVisible()&&!await page.locator("#sign-out").isVisible(),"mobile bridge row");assert((await mobile.boundingBox()).height>=47.5);
    // Both controls share one pending sign-out: two activations, exactly one DELETE.
    const clean=sessionDeletes.length,both=mock.holdNext((path,method)=>path==="/api/session"&&method==="DELETE");
    await page.evaluate(()=>{document.querySelector("[data-shell-signout]").click();document.querySelector("#sign-out").click();});
    await Promise.race([both.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("sign-out DELETE not held")),5000))]);await page.evaluate(()=>document.querySelector("#sign-out").click());both.release();
    await page.waitForFunction(()=>location.hash==="#measure"&&document.querySelector(".readiness-hero"));await ready(".readiness-hero");
    assert.equal(sessionDeletes.length,clean+1,"a clean page signs out once, without a question");
  };
  // Focus after navigation (#110 F2-12) and the chrome tab order.
  const focusOrder=async()=>{
    await page.setViewportSize({width:390,height:844});await go("projects",".project-list");
    await page.evaluate(()=>{const t=window.__shellTest,b=text=>{const node=document.createElement("button");node.className="btn";node.textContent=text;return node;};t.shell.setActionBar([b("One"),b("Two")],"equal");document.activeElement&&document.activeElement.blur();});
    const order=[];await page.locator(".skip-link").focus();
    for(let i=0;i<60;i++){if(i)await page.keyboard.press("Tab");const step=await page.evaluate(()=>{const node=document.activeElement;return{id:node.id,cls:node.className,route:node.dataset&&node.dataset.route,inMain:Boolean(node.closest("#app-main")),action:Boolean(node.closest("#header-extra")),bar:Boolean(node.closest("#shell-action-bar")),nav:Boolean(node.closest("#mobile-nav"))};});order.push(step);if(step.nav&&step.route==="device")break;}
    const kind=step=>step.cls.includes("skip-link")?"skip":step.id==="live-state"?"pill":step.action?"action":step.inMain?"main":step.bar?"bar":step.nav?"nav":"other:"+step.id+step.cls;
    const kinds=order.map(kind).filter((item,index,all)=>item!==all[index-1]);
    // Plan #116 E1: "New project" is the library's header action, between the pill and the page.
    assert.deepStrictEqual(kinds,["skip","pill","action","main","bar","nav"],"tab order "+JSON.stringify(kinds));
    await go("device",".device-overview");await page.locator('#mobile-nav a[data-route="projects"]').click();await ready(".project-list");
    assert(await page.evaluate(()=>document.activeElement===document.querySelector('#mobile-nav a[data-route="projects"]')),"navigation link keeps the focus");
    await page.locator('.project-card[href="/#projects/p1"]').click();await ready(".map-workspace");
    assert(await page.evaluate(()=>document.activeElement===document.querySelector("#app-main")),"a vanished link hands the focus to main");
    await page.goBack();await ready(".project-list");assert(await page.evaluate(()=>document.activeElement===document.querySelector("#app-main")||!document.activeElement.closest("#app-main")&&document.activeElement!==document.body),"Back keeps focus in main or chrome");
    await page.locator('#mobile-nav a[data-route="device"]').click();await ready(".device-overview");
    await page.evaluate(()=>window.__shellTest.shell.navigate("device/connections/edit/ntrip"));await ready('[name="ntrip_host"]');
    assert.equal(await page.evaluate(()=>document.activeElement.getAttribute("name")),"ntrip_host","the mount focus stays");
    await page.evaluate(()=>window.__shellTest.shell.navigate("device/connections/edit/fallback"));await page.waitForFunction(()=>location.hash==="#device/connections/edit/fallback");await ready('[name="ntrip_fallback_host"]');
    assert.equal(await page.evaluate(()=>document.activeElement.getAttribute("name")),"ntrip_fallback_host","the fallback mount focus stays");
    await page.goBack();await page.waitForFunction(()=>location.hash==="#device/connections/edit/ntrip");await ready('[name="ntrip_host"]');
    assert(await page.evaluate(()=>{const node=document.activeElement;return node!==document.body&&node.isConnected;}),"Back leaves the focus on a connected element");
  };
  // Desktop grid and small heights (#110 Task 4): sidebar exactly from 900 x 500, field columns by width, chrome flows below 500 px.
  const layoutBreakpoints=async()=>{
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
    for(const [route,selector] of [["measure",".readiness-hero"],["projects",".project-list"],["device/diagnostics",".diagnostics-summary"]]){
      for(const [width,cols] of [[899,"1"],[900,"2"],[1179,"2"],[1180,"3"]]){
        await page.setViewportSize({width,height:900});await go(route,selector);
        const state=await page.evaluate(()=>{const side=document.querySelector(".app-sidebar"),nav=document.querySelector("#mobile-nav");return{side:side.checkVisibility(),sideWidth:side.getBoundingClientRect().width,nav:nav.checkVisibility(),cols:getComputedStyle(document.querySelector("#app")).getPropertyValue("--field-cols").trim()};});
        assert.equal(state.side,width>=900,route+" "+width+" sidebar");if(state.side)assert(Math.abs(state.sideWidth-200)<=1,route+" sidebar width "+state.sideWidth);
        assert.equal(state.nav,width<900,route+" "+width+" bottom navigation");assert.equal(state.cols,cols,route+" "+width+" field columns");
        assertLayout(await layoutAudit(page),route+" "+width);
      }
    }
    await page.setViewportSize({width:1280,height:900});
    await go("measure",".readiness-hero");assert(await page.locator("#app-main").evaluate(node=>node.getBoundingClientRect().width)>960,"Field uses the full width");
    await go("projects",".project-list");assert(await page.locator("#app-main").evaluate(node=>node.getBoundingClientRect().width)<=960,"Projects keeps the reading width");
    await page.setViewportSize({width:1280,height:480});await go("projects",".project-list");
    assert(!await page.locator(".app-sidebar").isVisible(),"no sidebar at 1280 x 480");assert.equal(await page.locator(".app-header").evaluate(node=>getComputedStyle(node).position),"static");
  };
  // Landscape and short screens (#110 Task 4, RF 5): chrome static, hero and actions apart, every shell sheet submit reachable.
  const landscape=async()=>{
    const submitVisible=async label=>{const submit=page.locator("dialog[open] button[type=submit]").last();await submit.scrollIntoViewIfNeeded();
      const box=await submit.evaluate(node=>{const r=node.getBoundingClientRect();return{top:r.top,bottom:r.bottom,left:r.left,right:r.right,height:innerHeight,width:innerWidth};});
      assert(box.top>=0&&box.left>=0&&box.bottom<=box.height+.5&&box.right<=box.width+.5,label+" submit visible "+JSON.stringify(box));};
    const close=async()=>{await page.locator("dialog[open] button[type=button]").filter({hasNotText:/^$/}).first().click();await page.waitForFunction(()=>!document.querySelector("dialog[open]"));};
    for(const size of [{width:640,height:320},{width:640,height:360},{width:915,height:412}]){
      await page.setViewportSize(size);const label=size.width+"x"+size.height;
      for(const [route,selector] of [["measure",".readiness-hero"],["projects/p1/stakeout","#project-stakeout .stakeout-page"],["device/diagnostics/log",".log-console"],["device/connections/edit",".configuration-layout"]]){
        await go(route,selector);const state=await page.evaluate(()=>({side:document.querySelector(".app-sidebar").checkVisibility(),header:getComputedStyle(document.querySelector(".app-header")).position,nav:getComputedStyle(document.querySelector(".mobile-nav")).position,bottom:document.querySelector("#shell-bottom").hidden?"hidden":getComputedStyle(document.querySelector("#shell-bottom")).position,placement:document.querySelector("#shell-bottom").dataset.placement||null}));
        // Finding 2 (R-47): the Field page keeps its navigation fixed and the action strip placed by the shell (fixed, or in
        // flow when it would cover the hero); every other page lets the whole chrome flow below 500 px height.
        const field=route.startsWith("measure");
        assert.deepStrictEqual({...state,bottom:undefined,placement:undefined},{side:false,header:"static",nav:field?"fixed":"static",bottom:undefined,placement:undefined},route+" "+label);
        if(!field)assert(["static","hidden"].includes(state.bottom),route+" "+label+" actions flow");else if(state.bottom!=="hidden")assert.equal(state.bottom,state.placement==="flow"?"static":"fixed",route+" "+label+" actions placed");
        assertLayout(await layoutAudit(page),route+" "+label);
        if(field&&state.bottom!=="hidden"){const parts=await page.evaluate(()=>{const r=s=>{const b=document.querySelector(s).getBoundingClientRect();return{top:b.top,bottom:b.bottom,left:b.left,right:b.right};};return{nav:r(".mobile-nav"),bottom:r("#shell-bottom")};});assert(parts.bottom.bottom<=parts.nav.top+.5||parts.bottom.top>=parts.nav.bottom-.5,route+" "+label+" actions and navigation apart "+JSON.stringify(parts));}
        if(route==="measure"){await page.evaluate(()=>scrollTo(0,0));const actual=await geometry();assert(!intersects(actual.hero,actual.footer),label+" hero and actions apart");}
      }
      await go("measure",".readiness-hero");await page.locator("#live-state").click();await page.waitForSelector(WHY_OPEN);assertLayout(await layoutAudit(page),"why "+label);
      await page.locator(WHY+">summary").click();await page.waitForSelector(WHY_OPEN,{state:"detached"});
      await go("measure",".readiness-hero");
      await page.evaluate(()=>{window.__shellTest.modal({title:"Three fields",fields:[{name:"a",label:"First"},{name:"b",label:"Second"},{name:"c",label:"Third"}],submit:"Save"});});
      await page.waitForSelector("dialog[open]");await submitVisible("modal "+label);await close();
      await go("device/connections/edit",".configuration-layout");await page.locator('input[name="wifi_ssid"]').fill("Unsaved network");
      await page.waitForFunction(()=>document.querySelector("form.configuration-layout").dataset.dirty==="true");
      await page.evaluate(()=>{const link=document.createElement("a");link.href="/#device";document.querySelector("#app-main").append(link);link.click();link.remove();});
      await page.waitForSelector("dialog[open]");await submitVisible("dirty configuration "+label);await page.locator("dialog[open] button[type=submit]").click();await ready(".device-overview");
      await go("measure/setup",".field-setup-layout");const antenna=page.locator("#field-setup-antenna-height"),saved=await antenna.inputValue();await antenna.fill("1.11");
      await page.evaluate(()=>{window.__signOut=window.__shellTest.shellSignOut();});await page.waitForSelector("dialog[open]");await submitVisible("sign-out question "+label);
      await page.locator("dialog[open]").getByRole("button",{name:/^(Stay|Bleiben)$/}).click();await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      await page.evaluate(()=>window.__signOut);await antenna.fill(saved);
    }
    // At 320 x 480 the Measure action strip goes in flow (data-placement), so the protected capture reveal can run.
    await page.setViewportSize({width:320,height:480});await go("measure",".readiness-hero");
    assert.equal(await page.locator("#shell-bottom").getAttribute("data-placement"),"flow","320 x 480 measure actions in flow");
    assert.equal(await page.locator(".mobile-nav").evaluate(node=>getComputedStyle(node).position),"fixed","320 x 480 measure navigation fixed");
    await page.setViewportSize({width:390,height:844});
  };
  // shell.onFocus (#110 Task 6, R-8): the pill on a page with a focus handler changes the hash in place, without remount or entry.
  const focusHandler=async()=>{
    await page.setViewportSize({width:390,height:844});await go("measure",".readiness-hero");
    await page.evaluate(()=>{const t=window.__shellTest;window.__focusCalls=[];window.__hashchanges=0;addEventListener("hashchange",()=>{window.__hashchanges++;});
      const mark=document.createElement("i");mark.id="focus-mark";document.querySelector("#app-main").append(mark);window.__mark=mark;
      window.__focusRegistered=t.shell.onFocus(route=>window.__focusCalls.push(route.path),t.signal());});
    assert(await page.evaluate(()=>window.__focusRegistered),"handler registered");
    const length=await page.evaluate(()=>history.length);
    for(const calls of [1,2]){
      await page.locator("#live-state").click();await page.waitForFunction(calls=>window.__focusCalls.length===calls,calls);
      const state=await page.evaluate(()=>({hash:location.hash,mark:window.__mark.isConnected,length:history.length,hashchanges:window.__hashchanges,dialog:Boolean(document.querySelector("dialog[open]")),focus:document.activeElement.id}));
      assert.deepStrictEqual(state,{hash:"#measure/why",mark:true,length,hashchanges:0,dialog:false,focus:"live-state"},"focus handler call "+calls);
    }
    await go("projects",".project-list");await go("measure",".readiness-hero");
    const before=await page.evaluate(()=>window.__focusCalls.length);await page.locator("#live-state").click();await page.waitForSelector(WHY_OPEN);
    assert.equal(await page.evaluate(()=>window.__focusCalls.length),before,"a new route drops the handler; the page's own handler opens Why in place");
    await page.locator(WHY+">summary").click();await page.waitForSelector(WHY_OPEN,{state:"detached"});await go("measure",".readiness-hero");
  };
  // +0 history (#110 Task 6, RF 4): area navigation adds one entry and no sheet entry; replaceRoute adds none and keeps main.
  const historyPlusZero=async()=>{
    await page.setViewportSize({width:390,height:844});await go("measure",".readiness-hero");await page.evaluate(()=>window.__sheetPushes=[]);
    for(const [route,selector] of [["projects",".project-list"],["device",".device-overview"],["device/display",".settings-layout"]]){
      const length=await page.evaluate(()=>history.length);await go(route,selector);
      assert.deepStrictEqual(await page.evaluate(()=>[history.length,window.__sheetPushes.length]),[length+1,0],route+" history");
    }
    // A real tab replacement (Diagnostics -> Field -> Diagnostics): +0 entries, no hashchange, no remount, header unchanged.
    // C2 (R-50): the watchers stay installed across event-loop turns; content identity is checked after each step settled.
    await go("device/diagnostics",".diagnostics-summary");
    await page.evaluate(()=>{const main=document.querySelector("#app-main");window.__tabWatch={length:history.length,node:main.firstElementChild,hashchanges:0,remounts:0,renders:0};
      window.__tabCount=()=>{window.__tabWatch.hashchanges++;};addEventListener("hashchange",window.__tabCount);
      window.__tabObserver=new MutationObserver(records=>{for(const record of records)if([...record.removedNodes].includes(window.__tabWatch.node))window.__tabWatch.remounts++;});window.__tabObserver.observe(main,{childList:true});
      window.__tabBusy=new MutationObserver(()=>{if(main.getAttribute("aria-busy")==="true")window.__tabWatch.renders++;});window.__tabBusy.observe(main,{attributes:true,attributeFilter:["aria-busy"]});});
    const settle=()=>page.evaluate(()=>new Promise(resolve=>setTimeout(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve)),400)));
    const step=async(path,label)=>{const replaced=await page.evaluate(path=>{const route=window.__shellTest.shell.replaceRoute(path);return route&&route.path;},path);await settle();
      const state=await page.evaluate(()=>({hash:location.hash,path:window.__shellTest.store.state.route.path,length:history.length-window.__tabWatch.length,hashchanges:window.__tabWatch.hashchanges,remounts:window.__tabWatch.remounts,renders:window.__tabWatch.renders,kept:window.__tabWatch.node===document.querySelector("#app-main").firstElementChild&&window.__tabWatch.node.isConnected,title:document.querySelector("#view-title").textContent}));
      assert.deepStrictEqual({replaced,...state},{replaced:path,hash:"#"+path,path,length:0,hashchanges:0,remounts:0,renders:0,kept:true,title:DICT().en["ui.route_diagnostics"]},label);};
    await step("device/diagnostics/field","tab to Field in place");await step("device/diagnostics","tab back in place");
    await page.evaluate(()=>{removeEventListener("hashchange",window.__tabCount);window.__tabObserver.disconnect();window.__tabBusy.disconnect();});
    // Another page is never replaced in place: the dirty guard is consulted and the target mounts (finding 3, R-47).
    await go("device/connections/edit",".configuration-layout");await page.locator('input[name="wifi_ssid"]').fill("Unsaved network");
    await page.waitForFunction(()=>document.querySelector("form.configuration-layout").dataset.dirty==="true");
    assert.equal(await page.evaluate(()=>window.__shellTest.shell.replaceRoute("device/access")),null,"no in-place replacement across pages");
    await page.waitForSelector("dialog[open]");assert.equal(await page.evaluate(()=>location.hash),"#device/connections/edit","the guard asks before leaving");
    await page.locator("dialog[open] button[type=submit]").click();await page.waitForFunction(()=>location.hash==="#device/access");await ready('[data-group="access"]');
    assert.equal(await page.locator("form.configuration-layout").count(),0,"the access page is mounted, not the edit form");
    // A replacement while the mount is still pending goes through the router and ends on the matching URL and header.
    await go("device",".device-overview");
    const held=mock.holdNext((path,method)=>path==="/status"&&method==="GET");
    await page.evaluate(()=>window.__shellTest.shell.navigate("device/diagnostics"));
    await Promise.race([held.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("diagnostics did not reach the hold")),5000))]);
    assert.equal(await page.evaluate(()=>window.__shellTest.shell.replaceRoute("device/diagnostics/field")),null,"no in-place replacement while mounting");
    held.release();await page.waitForFunction(()=>location.hash==="#device/diagnostics/field");await ready(".diagnostics-summary");
    assert.deepStrictEqual(await page.evaluate(()=>({path:window.__shellTest.store.state.route.path,title:document.querySelector("#view-title").textContent})),{path:"device/diagnostics/field",title:DICT().en["ui.route_diagnostics"]},"pending replacement ends matching");
    // #112 B2: Why is a focus of the measure page, opened in place (no sheet entry, no new history entry); the sheet guard of
    // replaceRoute is covered by test_navigation (history.state.rtkSheet).
    await page.evaluate(()=>window.__sheetPushes=[]);await go("measure",".readiness-hero");const whyLength=await page.evaluate(()=>history.length);await page.locator("#live-state").click();await page.waitForSelector(WHY_OPEN);
    assert.deepStrictEqual(await page.evaluate(()=>({sheets:window.__sheetPushes.filter(state=>state&&state.rtkSheet).length,hash:location.hash,length:history.length,dialogs:document.querySelectorAll("dialog[open]").length})),{sheets:0,hash:"#measure/why",length:whyLength,dialogs:0},"Why opens in place without a sheet entry");
    await page.goBack();await page.waitForFunction(()=>location.hash!=="#measure/why");assert.notEqual(await page.evaluate(()=>location.hash),"#measure","Back leaves the page: the focus replaced #measure in place");
    await go("archive",".project-library-tabs");assert.deepStrictEqual(await page.evaluate(()=>({root:document.querySelector("#app").dataset.shellRoot,back:document.querySelector("#view-back").checkVisibility(),current:document.querySelector('#mobile-nav [aria-current="page"]').dataset.route})),{root:"true",back:false,current:"projects"},"archive is a Projects root");
  };
  // shell.replace-mount (#112 A0): two pages of one mount switch in place. With the stakeout bridge pointed at the Measure
  // mount (what the field suite's test provider does), focus, the custom header and both announcement regions stay,
  // history gains no entry, and the shell adopts the route for the action context and the navigation selection.
  const replaceMount=async()=>{
    await page.setViewportSize({width:390,height:844});await go("measure",".readiness-hero");await page.evaluate(()=>window.__shellTest.quietLive());
    await page.evaluate(()=>{const t=window.__shellTest,b=(label,text)=>{const node=document.createElement("button");node.type="button";node.className="btn secondary";node.setAttribute("aria-label",label);node.textContent=text;return node;};
      t.shell.setHeader({kind:"sub",title:"Synthetic header",context:"Synthetic context",action:b("Synthetic action","⚙"),signal:t.signal()});
      const main=document.querySelector("#app-main"),focus=main.querySelector("button:not([disabled])");focus.focus();
      const live=document.querySelector("#rtk-feedback-live"),announcer=document.querySelector("#rtk-announcer");
      window.__mountWatch={focus,node:main.firstElementChild,length:history.length,live,announcer,texts:[live.textContent,announcer.textContent],writes:0,busy:0,hashchanges:0,
        header:[document.querySelector("#view-title").textContent,document.querySelector("#view-kicker").textContent,document.querySelector("#header-extra").firstElementChild]};
      window.__mountObservers=[new MutationObserver(()=>{window.__mountWatch.writes++;}),new MutationObserver(()=>{if(main.getAttribute("aria-busy")==="true")window.__mountWatch.busy++;})];
      for(const region of [live,announcer])window.__mountObservers[0].observe(region,{childList:true,characterData:true,subtree:true});window.__mountObservers[1].observe(main,{attributes:true,attributeFilter:["aria-busy"]});
      window.__mountHash=()=>{window.__mountWatch.hashchanges++;};addEventListener("hashchange",window.__mountHash);
      window.__savedStakeoutMount=t.VIEW_MOUNTS.stakeout;t.VIEW_MOUNTS.stakeout=t.VIEW_MOUNTS.measure;});
    const state=()=>page.evaluate(()=>{const w=window.__mountWatch,main=document.querySelector("#app-main");return{hash:location.hash,path:window.__shellTest.store.state.route.path,length:history.length-w.length,hashchanges:w.hashchanges,busy:w.busy,
      kept:w.node===main.firstElementChild&&w.node.isConnected,focus:document.activeElement===w.focus,context:document.querySelector("#shell-bottom").getAttribute("data-context"),
      current:[...new Set([...document.querySelectorAll('[data-route][aria-current="page"]')].map(link=>link.dataset.route))],
      header:[document.querySelector("#view-title").textContent,document.querySelector("#view-kicker").textContent,document.querySelector("#header-extra").firstElementChild===w.header[2]],
      regions:[document.querySelector("#rtk-feedback-live")===w.live,document.querySelector("#rtk-announcer")===w.announcer,w.live.textContent===w.texts[0],w.announcer.textContent===w.texts[1],w.writes]};});
    const settle=()=>page.evaluate(()=>new Promise(resolve=>setTimeout(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve)),400)));
    const header=await page.evaluate(()=>window.__mountWatch.header.slice(0,2));
    for(const [path,context,current] of [["measure/stakeout","stakeout",["measure"]],["measure",null,["measure"]]]){
      assert.equal(await page.evaluate(path=>window.__shellTest.shell.replaceMount(path).then(route=>route&&route.path),path),path,"in place to "+path);await settle();
      assert.deepStrictEqual(await state(),{hash:"#"+path,path,length:0,hashchanges:0,busy:0,kept:true,focus:true,context,current,header:[...header,true],regions:[true,true,true,true,0]},"replace-mount "+path);
    }
    await page.evaluate(()=>{window.__shellTest.modal({title:"Open sheet",fields:[],submit:"Save"});});await page.waitForSelector("dialog[open]");
    assert.equal(await page.evaluate(()=>window.__shellTest.shell.replaceMount("measure/stakeout")),null,"no replace-mount over an open sheet");
    assert.equal(await page.evaluate(()=>location.hash),"#measure","the sheet keeps the route");
    // The closed sheet removes its history entry with history.back() from its close event, a task after the dialog closed;
    // wait until that back has landed, or it lands during the language loop's reload below and Chromium drops the reload.
    await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
    await page.evaluate(()=>{const t=window.__shellTest;t.VIEW_MOUNTS.stakeout=window.__savedStakeoutMount;removeEventListener("hashchange",window.__mountHash);window.__mountObservers.forEach(observer=>observer.disconnect());});
  };
  // Full pill (#110 Task 7, provisional R-10 Q2): one line, fix + correction age (+ words and satellites from 900 px), no gate word;
  // the mock's GPS fix carries no receiver correction age, so the value reads "—" (S1 fix wave A1);
  // disconnected it reads "disconnected · N s ago" and the age counts up.
  const pillLine=async()=>{
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
    for(const width of [1280,320]){
      await page.setViewportSize({width,height:900});await go("measure",".readiness-hero");await page.waitForFunction(()=>/( s|—)$/.test(document.querySelector("#live-state .pill-value").textContent));
      const pill=await page.evaluate(()=>{const node=document.querySelector("#live-state"),line=node.querySelector("span:last-child"),shown=part=>node.querySelector(part).checkVisibility();return{text:line.innerText.replace(/\s+/g," ").trim(),fits:line.scrollWidth<=line.clientWidth+1,height:node.getBoundingClientRect().height,word:shown(".pill-word")&&node.querySelector(".pill-word").textContent.includes("Corrections"),sats:shown(".pill-more")&&/sat/.test(node.querySelector(".pill-more").textContent),gate:node.innerText.includes("blocked")};});
      assert(pill.height>=47.5&&!pill.gate,"pill "+width+" "+JSON.stringify(pill));
      if(width===1280)assert(pill.fits&&pill.word&&pill.sats&&/( s|—) · \d+ sat$/.test(pill.text),"full pill "+JSON.stringify(pill));
      else assert(!pill.word&&!pill.sats&&/( s|—)$/.test(pill.text),"short pill "+JSON.stringify(pill));
      if(typeof audits.auditMinFontSize==="function")assert.deepStrictEqual(await audits.auditMinFontSize(page,{scope:".app-header *,.mobile-nav *,.app-sidebar *"}),[],"pill font "+width);
    }
    const cut=route=>route.abort();await page.route("http://local.test/api/ui/live",cut);await page.route("http://local.test/api/events",cut);
    try{
      await page.evaluate(()=>window.__shellTest.quietLive());
      await page.waitForFunction(()=>/^disconnected/.test(document.querySelector("#live-state b").textContent),null,{timeout:20000});
      const age=()=>page.evaluate(()=>Number((document.querySelector("#live-state small").textContent.match(/(\d+)/)||[])[1]));
      const first=await age();await page.waitForTimeout(2200);const second=await age();
      assert(Number.isFinite(first)&&second>first,"the disconnected age counts up "+first+" -> "+second);
      assert(["lost","error"].includes(await page.locator("#live-state").getAttribute("data-link")),"lost link state");
    }finally{await page.unroute("http://local.test/api/ui/live",cut);await page.unroute("http://local.test/api/events",cut);}
    await page.reload();await ready(".readiness-hero");await page.setViewportSize({width:390,height:844});
  };
  // S1 fix wave A1: the pill and the Measure metric name one correction age (the receiver's), never the RTCM epoch age.
  const pillCorrections=async()=>{
    await page.setViewportSize({width:1280,height:900});await page.evaluate(()=>RtkI18n.setLanguage("en"));await go("measure",".readiness-hero");
    const saved={fix:mock.live.current_fix,rtcm:mock.live.rtcm};
    mock.live.current_fix={...saved.fix,correction_age_sec:7};mock.live.rtcm={...saved.rtcm,epoch_age_sec:0.2,last_msg_age_sec:0.2};
    try{
      await page.waitForFunction(()=>/7\.0 s/.test(document.querySelector("#live-state small").textContent),null,{timeout:15000});
      const shown=await page.evaluate(()=>{const metric=[...document.querySelectorAll("#app-main .kit-metric")].find(node=>node.firstChild.textContent.startsWith("Corrections"));return{pill:document.querySelector("#live-state small").textContent,metric:metric&&metric.querySelector("b.num").textContent};});
      assert(shown.metric&&shown.pill.includes(shown.metric+" s")&&!shown.pill.includes("0.2"),"pill and Measure metric show the receiver correction age "+JSON.stringify(shown));
    }finally{mock.live.current_fix=saved.fix;mock.live.rtcm=saved.rtcm;}
  };
  // S1 fix wave A5/A6: the pill is DOM text (no CSS content), never clipped: stacked below 360 px, fix and correction age
  // from 360 px, word and satellites from 900 px; with title, back and a header action, in DE and EN, live/held/lost/startup.
  const pillGeometry=async()=>{const headerHeights={};
    await page.setViewportSize({width:390,height:844});await go("device/display",".settings-layout");await page.evaluate(()=>window.__shellTest.quietLive());
    const frame=(extra={},fix={})=>page.evaluate(([extra,fix])=>{const t=window.__shellTest,live=t.store.state.live;t.store.state.live={...live,...extra,current_fix:{...live.current_fix,qual:5,fix_status_text:"RTK_FLOAT",sats:31,correction_age_sec:12.3,stale:false,fix_age_ms:0,fix_seq:(live.current_fix.fix_seq||0)+1,...fix}};t.updateGlobalStatus(t.store.state.live);},[extra,fix]);
    const states={live:()=>frame({tracking_startup:{state:"ready"},active_line:null}),startup:()=>frame({tracking_startup:{state:"loading"}}),recording:()=>frame({tracking_startup:{state:"ready"},active_line:{id:9,name:"Line 9",state:"recording",recording_sec:65}}),held:()=>page.evaluate(()=>{const t=window.__shellTest;t.ageLive(6000);t.updateGlobalStatus(t.store.state.live);}),stale:()=>frame({tracking_startup:{state:"ready"}},{stale:true,fix_age_ms:4000}),lost:()=>page.evaluate(()=>{const t=window.__shellTest;t.ageLive(16000);t.updateGlobalStatus(t.store.state.live);})};
    for(const language of ["de","en"]){
      await page.evaluate(language=>RtkI18n.setLanguage(language),language);await ready(".settings-layout");
      for(const width of [320,390,900]){
        await page.setViewportSize({width,height:844});
        await page.evaluate(()=>{const t=window.__shellTest,b=document.createElement("button");b.type="button";b.className="btn secondary";b.setAttribute("aria-label","Action");b.textContent="⚙";t.shell.setHeader({kind:"sub",title:document.querySelector("#view-title").textContent,context:"Device",back:{href:"/#device",title:"Device"},action:b,signal:t.signal()});});
        for(const [name,apply] of Object.entries(states)){
          await apply();
          const got=await page.evaluate(()=>{const pill=document.querySelector("#live-state"),r=node=>node.getBoundingClientRect(),shown=node=>node.checkVisibility()&&r(node).width>0,parts=[pill,...pill.querySelectorAll("span,b,small")].filter(shown),
            // R-58 item 6: inline parts have no client box; each text rectangle must lie inside the pill's own box.
            box=r(pill),clipped=[...(pill.scrollWidth>pill.clientWidth+.5?["pill"]:[]),...parts.filter(node=>node!==pill&&[...node.getClientRects()].some(rect=>rect.width>0&&(rect.left<box.left-.5||rect.right>box.right+.5||rect.top<box.top-.5||rect.bottom>box.bottom+.5))).map(node=>node.className||node.tagName)],
            cut=(a,b)=>a.left<b.right-.5&&b.left<a.right-.5&&a.top<b.bottom-.5&&b.top<a.bottom-.5,header=document.querySelector(".app-header"),
            others=["#view-back","#view-title","#header-extra button"].map(selector=>document.querySelector(selector)).filter(shown);
            return{clipped,overlap:others.filter(node=>cut(r(node),r(pill))).map(node=>node.id||node.tagName),fits:header.scrollWidth<=header.clientWidth,
              css:[...pill.querySelectorAll("*")].some(node=>["::before","::after"].some(where=>/attr\(|[A-Za-z]/.test(getComputedStyle(node,where).content.replace(/^none$|^normal$/,"")))),
              rec:pill.querySelector("span").textContent===RtkI18n.t("shell.pill_rec"),word:shown(pill.querySelector(".pill-word")),more:shown(pill.querySelector(".pill-more")),value:pill.querySelector(".pill-value").textContent,
              stacked:r(pill.querySelector("b")).bottom<=r(pill.querySelector("small")).top+.5,label:pill.querySelector("b").textContent,height:r(pill).height,link:pill.dataset.link};});
          // R-63 item 3: the header grows with a wrapping pill and --shell-header-space follows it (sticky content below).
          const space=await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve({header:Math.ceil(document.querySelector(".app-header").getBoundingClientRect().height),space:Number.parseFloat(document.documentElement.style.getPropertyValue("--shell-header-space")),overflow:document.documentElement.scrollWidth>innerWidth})))));
          assert(space.space===space.header&&!space.overflow,`header space ${name} ${language} ${width} `+JSON.stringify(space));
          headerHeights[width]=Math.max(headerHeights[width]||0,space.header);
          const label=`pill ${name} ${language} ${width} `+JSON.stringify(got);
          assert(!got.clipped.length&&!got.overlap.length&&got.fits&&!got.css&&got.height>=47.5,label);
          assert(got.label&&(name==="live"||name==="startup"||name==="recording"?/\d s$/.test(got.value):/\d/.test(got.value)),label);
          // Stacked below 360 px; from 360 px a live pill keeps one line, a longer held or disconnected line may wrap rather than clip.
          if(width<360||name==="live"||name==="recording")assert.equal(got.stacked,width<360,label+" stacked");
          // R-58 item 6: each case reaches its state; Display polls every 5 s, so "disconnected" starts at 10 + 3 s there.
          assert.equal(got.link,{live:"live",startup:"live",recording:"live",held:"held",stale:"held",lost:"lost"}[name],label+" state");
          if(name==="stale")assert.equal(got.label,DICT()[language]["ui.fix_stale_short"],label+" stale label");
          if(name==="lost")assert.equal(got.label,DICT()[language]["shell.pill_lost"],label+" disconnected word");
          if(name==="live"||name==="startup"||name==="recording")assert.deepStrictEqual([got.word,got.more],[width>=900,width>=900],label+" word and satellites");
          assert.equal(got.rec,name==="recording",label+" recording mark");
          if(name==="recording"&&typeof audits.auditMinFontSize==="function")assert.deepStrictEqual(await audits.auditMinFontSize(page,{scope:"#live-state *"}),[],label+" font");
        }
      }
    }
    console.log("shell: pill header height max "+JSON.stringify(headerHeights));
    await page.reload();await ready(".settings-layout");await page.setViewportSize({width:390,height:844});
  };
  // #114 S41-Z: the banner under the header follows the pill's own link state on every page (never on a held pill), says
  // it once through the existing announcer, and is plain text (R-297 fallback): no control, polling reconnects on its own.
  const connectionBanner=async()=>{
    const start=mock.requestLog.length,quiet=()=>page.evaluate(()=>window.__shellTest.quietLive());
    const look=()=>page.evaluate(()=>{const host=document.getElementById("shell-connection");return{link:document.getElementById("live-state").dataset.link,shown:host.checkVisibility(),parts:[...host.children].map(node=>node.tagName),state:host.querySelector("b")?.textContent??"",controls:host.querySelectorAll("button,a,input,select,textarea,[tabindex]").length};});
    const age=ms=>page.evaluate(ms=>{const t=window.__shellTest;t.ageLive(ms);t.updateGlobalStatus(t.store.state.live);},ms);
    const fresh=()=>page.evaluate(()=>{const t=window.__shellTest,live=t.store.state.live;t.ageLive(0);t.store.state.live={...live,current_fix:{...live.current_fix,stale:false,fix_age_ms:0,fix_seq:(live.current_fix.fix_seq||0)+1}};t.updateGlobalStatus(t.store.state.live);});
    const hidden=label=>page.waitForFunction(()=>document.getElementById("shell-connection").hidden).then(()=>label);
    await page.setViewportSize({width:390,height:844});mock.blockLive();
    try{
      for(const language of ["de","en"]){
        const label=`banner ${language} `,dict=DICT()[language];
        await page.evaluate(language=>RtkI18n.setLanguage(language),language);await go("projects",".project-list");await quiet();
        await fresh();assert.equal((await look()).shown,false,label+"live");
        await age(6000);assert.deepStrictEqual(await look().then(got=>[got.link,got.shown]),["held",false],label+"held but connected");
        // One freshness tick on this page first: the announcer stays silent about the state a page is entered in.
        await page.waitForTimeout(1200);
        await page.evaluate(()=>{const seen=window.__bannerSeen={banner:[],announcer:0};new MutationObserver(records=>seen.banner.push(records.length)).observe(document.getElementById("shell-connection"),{subtree:true,childList:true,characterData:true,attributes:true});new MutationObserver(()=>{seen.announcer++;}).observe(document.getElementById("rtk-announcer"),{subtree:true,childList:true,characterData:true});});
        await age(16000);let got=await look();
        assert.deepStrictEqual([got.link,got.shown,got.state],["lost",true,dict["shell.conn_lost"]],label+JSON.stringify(got));
        assert.deepStrictEqual([got.parts,got.controls],[["B"],0],label+"one line in the one batch, the banner has no control");assert.deepStrictEqual(await auditContrast(page,"#shell-connection *"),[],label+"contrast");
        // Fix 4: one channel speaks the loss (rtk-announcer); the visible banner is no live region, also not by its slot.
        assert.deepStrictEqual(await page.evaluate(()=>{const regions=[];for(let n=document.querySelector("#shell-connection b");n;n=n.parentElement)if(["status","alert","log"].includes(n.getAttribute("role"))||(n.getAttribute("aria-live")||"off")!=="off")regions.push(n.id||n.tagName);return regions;}),[],label+"no live region holds the banner");
        await page.waitForTimeout(3500);
        const seen=await page.evaluate(()=>window.__bannerSeen);
        assert.equal(seen.banner.length,1,label+"the banner changes once when it appears, never while it stays "+JSON.stringify(seen));
        assert.equal(seen.announcer,1,label+"one announcement through the existing announcer, none over further ticks "+JSON.stringify(seen));
        // Fix 5: a language change relabels the banner in place: the same node stays, nothing is announced.
        const other=language==="de"?"en":"de";await page.evaluate(()=>{window.__s41zText=document.querySelector("#shell-connection b");window.__bannerSeen.announcer=0;});
        await page.evaluate(language=>RtkI18n.setLanguage(language),other);await page.waitForTimeout(1200);got=await look();
        assert.deepStrictEqual([got.state,await page.evaluate(()=>document.querySelector("#shell-connection b")===window.__s41zText),await page.evaluate(()=>window.__bannerSeen.announcer)],[DICT()[other]["shell.conn_lost"],true,0],label+"language change while shown");
        await page.evaluate(language=>RtkI18n.setLanguage(language),language);
        // Lost, then the page changes: the banner stays. The page changes, then the link is lost: it appears there too.
        await go("device",".device-overview");await quiet();assert.equal((await look()).shown,true,label+"lost, then page change");
        await fresh();await hidden();await go("projects",".project-list");await quiet();assert.equal((await look()).shown,false,label+"page change while live");
        await age(16000);assert.equal((await look()).shown,true,label+"page change, then lost");
        // The field page names the loss in its own card (which must not move, field.held-values): no banner there.
        // Fix 3: by route, not by mounted controls: entering the field page while lost shows no banner frame; leaving shows it.
        await page.evaluate(()=>{const seen=window.__s41zFrames=[],host=document.getElementById("shell-connection"),tick=()=>{seen.push([window.__shellTest.store.state.route.path,host.checkVisibility()]);if(seen.length<90)requestAnimationFrame(tick);};requestAnimationFrame(tick);});
        await go("measure",".readiness-hero");
        assert.deepStrictEqual(await page.evaluate(()=>window.__s41zFrames.filter(([path,shown])=>path==="measure"&&shown).length),0,label+"no banner frame while entering the field page");
        await quiet();await fresh();await page.waitForTimeout(1200);await page.evaluate(()=>{const seen=window.__bannerSeen={announcer:0};new MutationObserver(()=>{seen.announcer++;}).observe(document.getElementById("rtk-announcer"),{subtree:true,childList:true,characterData:true});});
        await age(16000);await page.waitForTimeout(3500);
        assert.deepStrictEqual(await look().then(got=>[got.link,got.shown]),["lost",false],label+"the field card names the loss itself");
        assert.equal(await page.evaluate(()=>window.__bannerSeen.announcer),1,label+"one announcement of the loss on the field page");
        await go("projects",".project-list");await quiet();assert.equal((await look()).shown,true,label+"leaving the field page shows it");
        await fresh();await hidden();
      }
      // A short loss (offline, back before the age threshold) is announced once, on a non-field and on the field page; staying
      // lost, the later age-based loss of the same outage and a language change add no write.
      const writes=()=>page.evaluate(()=>window.__bannerSeen.announcer);
      for(const [route,selector] of [["projects",".project-list"],["measure",".readiness-hero"]]){
        await go(route,selector);await quiet();await fresh();await page.waitForTimeout(1200);
        await page.evaluate(()=>{const seen=window.__bannerSeen={announcer:0};new MutationObserver(()=>{seen.announcer++;}).observe(document.getElementById("rtk-announcer"),{subtree:true,childList:true,characterData:true});});
        await page.evaluate(()=>dispatchEvent(new Event("offline")));await page.waitForTimeout(3500);
        assert.equal(await writes(),1,route+": a short loss is announced once");
        await age(16000);await page.waitForTimeout(1200);assert.equal(await writes(),1,route+": the age-based loss of the same outage says nothing more");
        await page.evaluate(()=>RtkI18n.setLanguage("de"));await page.waitForTimeout(1200);await page.evaluate(()=>RtkI18n.setLanguage("en"));await page.waitForTimeout(1200);
        assert.equal(await writes(),1,route+": a language change says nothing");
        await fresh();await hidden();
      }
    }finally{mock.releaseLive();}
    assert.deepStrictEqual(mock.requestLog.slice(start).filter(entry=>entry.method!=="GET"),[],"the banner never writes");
    await go("projects",".project-list");await page.reload();await ready(".project-list");await quiet();
  };
  // S1 fix wave B1: at 320 px the longest DE titles wrap onto at most two lines and show their full text (no ellipsis).
  const titleWrap=async()=>{
    await page.evaluate(()=>RtkI18n.setLanguage("de"));await page.setViewportSize({width:320,height:844});
    for(const [route,selector] of [["measure/setup",".field-setup-layout"],["device/connections/edit/ntrip",".configuration-layout"],["device/diagnostics",".diagnostics-summary"]]){
      await go(route,selector);
      const title=await page.evaluate(()=>{const node=document.querySelector("#view-title"),style=getComputedStyle(node),line=Number.parseFloat(style.lineHeight)||Number.parseFloat(style.fontSize)*1.2;return{text:node.textContent,width:[node.scrollWidth,node.clientWidth],height:[node.scrollHeight,node.clientHeight],lines:Math.round(node.getBoundingClientRect().height/line)};});
      assert(title.text&&title.width[0]<=title.width[1]&&title.height[0]<=title.height[1]+.5&&title.lines<=2,"title "+route+" "+JSON.stringify(title));
    }
    await page.evaluate(()=>RtkI18n.setLanguage("en"));await page.setViewportSize({width:390,height:844});
  };
  // S1 fix wave B2, since #119: the connections page has one route title for every focus, NTRIP included.
  const bridgeTitles=async()=>{
    await page.setViewportSize({width:390,height:844});
    for(const language of ["en","de"]){
      await page.evaluate(language=>RtkI18n.setLanguage(language),language);
      for(const route of ["device/connections/edit","device/connections/edit/wifi","device/connections/edit/ntrip"]){
        await go(route,".configuration-layout");
        assert.deepStrictEqual(await page.evaluate(()=>[document.querySelector("#view-title").textContent,document.querySelector("#view-back").getAttribute("href")]),[DICT()[language]["shell.connections_edit"],"/#device/connections"],route+" "+language);
      }
    }
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
  };
  // S1 fix wave B3: main is named by the page title and the document title follows it (history entries carry names).
  const pageNames=async()=>{
    for(const [route,selector] of [["device/display",".settings-layout"],["projects/p1",".map-workspace"],["measure",".readiness-hero"]]){
      await go(route,selector);
      const names=await page.evaluate(()=>({labelledby:document.querySelector("main").getAttribute("aria-labelledby"),title:document.querySelector("#view-title").textContent,document:document.title}));
      assert.deepStrictEqual(names,{labelledby:"view-title",title:names.title,document:names.title+" · RTK Field App"},route+" "+JSON.stringify(names));
      assert(names.title,route+" title");
    }
    // S1 fix wave B7: no two chrome landmarks share one accessible name (the sidebar aside and its navigation were both "Primary navigation").
    for(const width of [390,1280]){
      await page.setViewportSize({width,height:900});await go("projects",".project-list");
      const landmarks=await page.evaluate(()=>[...document.querySelectorAll("header,nav,main,aside,[role=region],section[aria-label]")].filter(node=>node.checkVisibility()&&!node.parentElement.closest("main")).map(node=>{const by=node.getAttribute("aria-labelledby");return[node.localName,by?document.getElementById(by).textContent:node.getAttribute("aria-label")];}).filter(([,name])=>name));
      const names=landmarks.map(([,name])=>name);assert.equal(new Set(names).size,names.length,"landmark names "+width+" "+JSON.stringify(landmarks));
    }
    await page.setViewportSize({width:390,height:844});
  };
  // R-63 item 2: the link state is the age of the last accepted frame plus the offline event: a failed page mount or map
  // read with healthy frames stays connected; no frames: held from 3 s, disconnected from 10 s (2 s route); frames resume.
  const transportFailures=async()=>{
    await page.setViewportSize({width:390,height:844});await page.evaluate(()=>RtkI18n.setLanguage("en"));await go("measure",".readiness-hero");
    const refuse=route=>route.fulfill({status:500,contentType:"application/json",body:'{"message":"refused"}'});
    await page.route("http://local.test/api/config",refuse);
    try{
      await page.evaluate(()=>{location.hash="device/connections/edit";});
      await page.waitForSelector("#app-main .notice.critical",{timeout:15000});
      await page.waitForTimeout(300);
      assert.equal(await page.locator("#live-state").getAttribute("data-link"),"live","a failed page mount keeps the link");
    }finally{await page.unroute("http://local.test/api/config",refuse);}
    await go("projects/p1",".map-workspace");
    await page.route("http://local.test/api/tracking/map**",refuse);
    try{
      const links=[];for(let i=0;i<8;i++){await page.waitForTimeout(500);links.push(await page.locator("#live-state").getAttribute("data-link"));}
      assert.deepStrictEqual([...new Set(links)],["live"],"failed map reads with healthy frames keep the link "+links);
    }finally{await page.unroute("http://local.test/api/tracking/map**",refuse);}
    const cut=route=>route.abort();await page.route("http://local.test/api/ui/live",cut);
    try{
      const start=Date.now();
      await page.waitForFunction(()=>document.querySelector("#live-state").dataset.link==="held",null,{timeout:6000});
      await page.waitForFunction(()=>document.querySelector("#live-state").dataset.link==="lost",null,{timeout:15000});
      assert(Date.now()-start>=8000,"disconnected only after the lost threshold");
    }finally{await page.unroute("http://local.test/api/ui/live",cut);}
    await page.waitForFunction(()=>document.querySelector("#live-state").dataset.link==="live",null,{timeout:10000});
    await page.evaluate(()=>dispatchEvent(new Event("offline")));
    assert.equal(await page.locator("#live-state").getAttribute("data-link"),"error","the offline event disconnects at once");
    await page.evaluate(()=>dispatchEvent(new Event("online")));  // the boot handler re-renders; the next accepted frame clears it
    await page.waitForFunction(()=>document.querySelector("#live-state").dataset.link==="live",null,{timeout:10000});
  };
  // R-58 item 5: the diagnostics summary names its RTCM value the correction link age; "Corrections" stays the receiver's age.
  const diagnosticsLabels=async()=>{
    for(const language of ["en","de"]){
      await page.evaluate(language=>RtkI18n.setLanguage(language),language);await go("device/diagnostics",".diagnostics-summary");
      const labels=await page.evaluate(()=>[...document.querySelectorAll(".diagnostics-summary article>span")].map(node=>node.textContent));
      assert(labels.includes(DICT()[language]["diag.link_age"])&&!labels.includes(DICT()[language]["shell.pill_corrections"]),"diagnostics labels "+language+" "+JSON.stringify(labels));
    }
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
  };
  // R-58 item 7: on short screens a sub-page's last row ends above the bottom navigation.
  const shortSubpages=async()=>{
    for(const size of [{width:320,height:480},{width:640,height:360}]){
      await page.setViewportSize(size);
      for(const [route,selector] of [["device/display",".settings-layout"],["measure/setup",".field-setup-layout"]]){
        await go(route,selector);await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));
        const got=await page.evaluate(()=>{const last=[...document.querySelectorAll("#app-main *")].filter(node=>node.checkVisibility()&&node.getBoundingClientRect().height>0).pop(),nav=document.querySelector("#mobile-nav");return{last:last.getBoundingClientRect().bottom,nav:nav.getBoundingClientRect().top,visible:nav.checkVisibility(),height:innerHeight};});
        assert(got.visible&&got.last<=got.nav+.5&&got.last<=got.height,route+" "+size.width+"x"+size.height+" last row above the navigation "+JSON.stringify(got));
      }
    }
    await page.setViewportSize({width:390,height:844});
  };
  // B (R-50): entering Measure with cached live data, a point activated while the mount details are pending: the mount's
  // completion must not take the focus (the protected reveal needs body or the activating button), so the result is revealed once.
  const focusDuringMeasureMount=async()=>{
    const out={};
    const measureFixture=require("./lib/measure-fixture"),board=measureFixture.fixture(createMockBoard({html}));measureFixture.state(board,"recording");
    board.captureState={epoch:"a1b2c3d4",stack:[],order:40};board.actionAnswers={};let releaseAsset;board.actionAnswers.add_vertex={hold:new Promise(resolve=>{releaseAsset=resolve;})};
    board.live.capacity={used:4900,limit:5000,remaining:100,percent:98,writable:true,level:"critical"};
    // #112 B1: the card and the bar are shorter (no footnote, no next step); 360 px height keeps the saved result below the fold.
    const probe=await browser.newPage({viewport:{width:320,height:360}});
    await probe.addInitScript(()=>{localStorage.setItem("rtk-language","en");window.__revealCalls=[];const original=Element.prototype.scrollIntoView;Element.prototype.scrollIntoView=function(options){if(this.matches("#shell-capture>.feedback-item"))window.__revealCalls.push(options);return original.call(this,options);};});
    await probe.route("http://local.test/**",board.fixture);
    try{
      await probe.goto("http://local.test/#projects");await probe.waitForSelector(".project-list");await probe.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false"&&window.__measureTest.live());
      const details=board.holdNext((path,method)=>path==="/status"&&method==="GET");
      await probe.evaluate(()=>{location.hash="measure";});
      await Promise.race([details.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("measure details not held")),5000))]);
      await probe.waitForSelector('[data-action="add-vertex"]:not([disabled])');assert.equal(await probe.evaluate(()=>document.querySelector("#app-main").getAttribute("aria-busy")),"true","mount still pending");
      const posted=probe.waitForRequest(request=>request.method()==="POST"&&new URL(request.url()).pathname==="/api/tracking");
      await probe.locator('[data-action="add-vertex"]').focus();await probe.keyboard.press("Enter");await posted;
      if(await probe.locator("dialog.measurement-sheet[open]").count())await probe.keyboard.press("Escape");await probe.waitForFunction(()=>!document.querySelector("dialog[open]"));
      out.focusBefore=await probe.evaluate(()=>document.activeElement.tagName);
      await probe.waitForFunction(()=>window.__measureTest.refs().activation);
      details.release();await probe.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
      assert.notEqual(await probe.evaluate(()=>document.activeElement.id),"app-main","the mount completion leaves the focus alone during the activation");
      releaseAsset();await probe.waitForFunction(()=>!window.__measureTest.refs().activation);await probe.evaluate(()=>new Promise(resolve=>requestAnimationFrame(resolve)));
      assert.equal(await probe.evaluate(()=>window.__revealCalls.length),1,"the saved result is revealed once "+JSON.stringify(await probe.evaluate(()=>[window.__revealCalls,document.getElementById("shell-bottom").dataset.placement,document.querySelector("#shell-capture>.feedback-item")?.getBoundingClientRect().toJSON(),innerHeight,document.activeElement.outerHTML.slice(0,80)])));
      assert.notEqual(await probe.evaluate(()=>document.activeElement.id),"app-main","focus not on main "+JSON.stringify(out));
    }finally{releaseAsset();board.releaseLive&&board.releaseLive();await probe.close();}
  };
  const intersects=(a,b)=>!a.hidden&&!b.hidden&&a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom;
  let states=0;
  try{
    await page.goto("http://local.test/#measure");await ready(".readiness-hero");
    // History checks first: Chromium caps history.length at 50 entries.
    await historyPlusZero();await focusHandler();await replaceMount();
    for(const language of ["en","de"]){
      await page.evaluate(language=>{localStorage["rtk-language"]=language;location.hash="measure";},language);await page.reload();await ready(".readiness-hero");
      for(const theme of ["light","dark","high-contrast"]){
        await page.evaluate(theme=>RtkI18n.setTheme(theme),theme);
        for(const width of [320,360,390,480,1280]){
          await page.setViewportSize({width,height:width===1280?900:844});
          for(const [route,selector] of roots){
            await go(route,selector);const label=`${route}-${language}-${theme}-${width}`;
            assertLayout(await layoutAudit(page),label);
            assert.deepStrictEqual(await auditTargets(page),[],label+" targets");
            assert.deepStrictEqual(await auditContrast(page,"#app-main *,.app-header *,.mobile-nav *,.app-sidebar *,#shell-bottom *"),[],label+" contrast");
            assert.deepStrictEqual(await auditFocus(page,5),[],label+" focus");
            const chrome=await page.evaluate(()=>{const app=document.querySelector("#app"),nav=document.querySelector(innerWidth>=900?"#desktop-nav":"#mobile-nav"),header=document.querySelector(".app-header"),title=document.querySelector("#view-title"),end=document.querySelector("#header-end"),a=title.getBoundingClientRect(),b=end.getBoundingClientRect();return{root:app.dataset.shellRoot,nav:nav.checkVisibility(),links:nav.querySelectorAll("a").length,current:nav.querySelectorAll('[aria-current="page"]').length,kicker:document.querySelector("#view-kicker").checkVisibility(),logout:[...document.querySelectorAll("#sign-out,[data-shell-signout]")].filter(node=>node.checkVisibility()).length,pill:document.querySelector("#live-state").checkVisibility(),pillHeight:document.querySelector("#live-state").getBoundingClientRect().height,extra:document.querySelector("#header-extra").children.length,headerFits:header.scrollWidth<=header.clientWidth,overlap:a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom};});
            assert.deepStrictEqual({...chrome,logout:undefined,pill:undefined,pillHeight:undefined,extra:undefined},{root:"true",nav:true,links:3,current:1,kicker:false,logout:undefined,pill:undefined,pillHeight:undefined,extra:undefined,headerFits:true,overlap:false},label+JSON.stringify(chrome));
            // #110: the pill is on every page; exactly one visible sign-out: the sidebar foot from 900 px, else only the Device bridge row.
            assert.equal(chrome.logout,width>=900||route==="device"?1:0,label+" sign-out");assert(chrome.pill&&chrome.pillHeight>=47.5,label+" pill");assert(chrome.extra<=1,label+" one action");
            if(typeof audits.auditDisabledReason==="function")assert.deepStrictEqual(await audits.auditDisabledReason(page),[],label+" disabled reasons");
            if(typeof audits.auditMinFontSize==="function")assert.deepStrictEqual(await audits.auditMinFontSize(page,{scope:CHROME_SCOPE.replace("#shell-bottom *,","")}),[],label+" chrome font size");
            const cue=await page.evaluate(()=>{const nav=document.querySelector(innerWidth>=900?"#desktop-nav":"#mobile-nav"),link=nav.querySelector('[aria-current="page"]'),icon=link.querySelector(".nav-icon"),style=getComputedStyle(icon);return{filled:style.backgroundColor===style.color,indicator:innerWidth>=900?getComputedStyle(link).borderInlineStartWidth:getComputedStyle(link,"::before").height};});assert(cue.filled&&cue.indicator==="3px",label+" active navigation uses shape and line");
            if(route==="measure"){await page.evaluate(()=>scrollTo(0,0));const actual=await geometry();assert(!intersects(actual.hero,actual.footer),label+" readiness/footer overlap "+JSON.stringify(actual));if(width===320||width===1280)fs.writeFileSync(path.join(artifacts,label+"-rects.json"),JSON.stringify(actual,null,2));}
            if(width===320||width===1280){await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(artifacts,label+".png")});}states++;
          }
        }
      }
    }
    console.log("shell: root matrix "+states);
    for(const width of [390,1280]){await page.setViewportSize({width,height:width===1280?900:844});for(const [route,selector,area] of extraRoots){await go(route,selector);const state=await page.evaluate(()=>{const nav=document.querySelector(innerWidth>=900?"#desktop-nav":"#mobile-nav");return{root:document.querySelector("#app").dataset.shellRoot,back:document.querySelector("#view-back").checkVisibility(),current:[...nav.querySelectorAll('[aria-current="page"]')].map(link=>link.dataset.route),links:nav.querySelectorAll("a").length};});assert.deepStrictEqual(state,{root:"true",back:false,current:[area],links:3},route+" "+width);if(route==="measure/why")assert.deepStrictEqual(await page.evaluate(selector=>({open:Boolean(document.querySelector(selector+"[open]")),dialogs:document.querySelectorAll("dialog[open]").length}),WHY),{open:true,dialogs:0},route+" opens Why in place "+width);}}
    await go("measure",".readiness-hero");await page.evaluate(()=>document.body.style.filter="grayscale(1)");await page.screenshot({path:path.join(artifacts,"navigation-grayscale.png")});await page.evaluate(()=>document.body.style.removeProperty("filter"));
    await page.setViewportSize({width:320,height:844});
    const subroutes=[["measure/setup",".field-setup-layout","/#measure"],["projects/p1",".map-workspace","/#projects"],["device/connections/edit",".configuration-layout","/#device/connections"],["device/diagnostics",".diagnostics-summary","/#device"],["measure/setup/rules",".field-setup-layout","/#measure"],["device/connections/edit/ntrip",".configuration-layout","/#device/connections"],["device/diagnostics/rtcm",".diag-rtcm-state","/#device"],["projects/p1/stakeout","#project-stakeout .stakeout-page","/#projects"]];
    for(const [route,selector,parent] of subroutes){await go(route,selector);assert.equal(await page.locator("#view-back").getAttribute("href"),parent);assert(await page.locator("#view-back").isVisible());
      // S1 fix wave B5 (canvas): phones keep the bottom navigation on sub-pages, its area marked current, actions above it.
      assert.deepStrictEqual(await page.evaluate(()=>{const nav=document.querySelector("#mobile-nav"),bar=document.querySelector("#shell-bottom"),n=nav.getBoundingClientRect(),b=bar.getBoundingClientRect();return{nav:nav.checkVisibility(),current:nav.querySelectorAll('[aria-current="page"]').length,above:bar.hidden||getComputedStyle(bar).position!=="fixed"||b.bottom<=n.top+.5};}),{nav:true,current:1,above:true},route+" bottom navigation");assert(!await page.locator("#sign-out").isVisible());assertLayout(await layoutAudit(page),route);
      // Finding 6 (R-47): the rendered Back destination is the declared parent, also where a legacy mount sets its own header.
      assert.equal(await page.locator("#view-back").getAttribute("href"),await page.evaluate(()=>window.__shellTest.routeParent(window.__shellTest.currentRoute()).href),route+" declared parent");
      const back=await page.locator("#view-back").evaluate(node=>{const r=node.getBoundingClientRect();return{width:r.width,height:r.height,label:node.getAttribute("aria-label")};});assert(back.width>=47.5&&back.height>=47.5&&["en","de"].some(language=>back.label.startsWith(DICT()[language]["shell.back_to"].split("{context}")[0])),route+" back "+JSON.stringify(back));}
    await headerChecks();await signOutConsent();await focusOrder();await layoutBreakpoints();await landscape();await pillLine();await pillCorrections();await pillGeometry();await connectionBanner();await titleWrap();await bridgeTitles();await pageNames();await transportFailures();await diagnosticsLabels();await shortSubpages();await focusDuringMeasureMount();
    await go("device",'.device-page[data-ready="true"]');assert.deepStrictEqual(await page.evaluate(()=>[[...document.querySelectorAll(".device-page > section[data-section]")].map(node=>node.dataset.section),document.querySelectorAll(".device-page > .kit-jump").length,document.querySelectorAll('.device-page a[href="/#device/status"]').length]),[["status","connections","access","display","maintenance"],1,0],"#118: five sections and a jump bar instead of the Info entry");assert.equal(await page.locator("#desktop-context-nav,.context-nav").count(),0,"no context navigation");
    // #112 B2: Why is the open disclosure of the measure page; it survives rerenders and a reload and writes no history entry.
    await go("measure",".readiness-hero");await page.evaluate(()=>window.__sheetPushes=[]);const whyEntries=await page.evaluate(()=>history.length);await page.locator("#live-state").click();await ready(WHY_OPEN);
    assert.equal(await page.evaluate(()=>location.hash),"#measure/why");assert(await page.evaluate(()=>window.__shellTest.onMeasureScreen()),"Why keeps Measure capture ownership");await page.evaluate(()=>window.__shellTest.setCaptureRun({}));assert(await page.locator(".field-actions > button").first().isDisabled(),"the bar locks during capture while Why is open");await page.evaluate(()=>{window.__shellTest.setCaptureRun(null);window.__shellTest.refreshCaptureBar();});assert.equal(await page.evaluate(()=>window.__sheetPushes.filter(state=>state&&state.rtkSheet).length),0,"Why owns no sheet entry");
    const count=await page.evaluate(()=>window.__sheetPushes.length);await page.evaluate(()=>window.__shellTest.shell.navigate("measure/why"));assert.deepStrictEqual(await page.evaluate(selector=>[window.__sheetPushes.length,Boolean(document.querySelector(selector+"[open]"))],WHY),[count,true],"a second navigate keeps it open");
    await page.reload();await ready(WHY_OPEN);assert.deepStrictEqual(await page.evaluate(()=>[window.__sheetPushes.length,history.length,document.querySelectorAll("dialog[open]").length]),[0,whyEntries,0],"reload opens Why again without an entry");
    await page.locator(WHY+">summary").click();await page.waitForSelector(WHY_OPEN,{state:"detached"});await go("measure",".readiness-hero");
    // Stable global capture plus background host: polling must not steal Undo/Dismiss focus.
    await page.evaluate(()=>{const t=window.__shellTest;t.showFeedback({key:"capture",kind:"ok",text:"Point saved",actions:[{label:"Undo",run:()=>{window.__undoCalled=true;}}]});t.showFeedback({key:"maintenance",kind:"running",text:"Saving backup"});});
    await page.waitForSelector('#shell-capture [data-key="capture"]');await page.evaluate(()=>{scrollTo(0,0);return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));});
    // Crowd the completed UI by one real capture-action height beyond fixed clearance.
    const captureViewport=page.viewportSize();await page.evaluate(()=>document.fonts.ready);
    const crowdedViewport=await page.evaluate(()=>{
      const hero=document.querySelector('.readiness-hero').getBoundingClientRect(),footer=document.querySelector('#shell-bottom'),r=footer.getBoundingClientRect(),action=document.querySelector('#shell-capture button:not([data-feedback-dismiss])').getBoundingClientRect(),bottom=Number.parseFloat(getComputedStyle(footer).bottom);
      return{width:innerWidth,height:Math.floor(hero.bottom+scrollY+r.height+bottom-action.height),heroBottom:hero.bottom+scrollY,footerHeight:r.height,bottomInset:bottom,actionHeight:action.height,fonts:[...document.fonts].map(f=>({family:f.family,weight:f.weight,status:f.status}))};
    });
    fs.writeFileSync(path.join(artifacts,'crowding-input.json'),JSON.stringify({before:await geometry(),crowdedViewport},null,2));
    assert(crowdedViewport.height>0&&crowdedViewport.height<captureViewport.height,'completed UI produces a shorter crowded viewport');
    await page.setViewportSize({width:crowdedViewport.width,height:crowdedViewport.height});
    await page.evaluate(()=>{scrollTo(0,0);window.__shellTest.renderFeedback();return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));});
    const captureGeometry=await geometry();fs.writeFileSync(path.join(artifacts,"capture-and-background-rects.json"),JSON.stringify(captureGeometry,null,2));assert(!intersects(captureGeometry.hero,captureGeometry.footer),"simultaneous capture/readiness overlap "+JSON.stringify(captureGeometry));assert.equal(captureGeometry.mode,"flow","crowded viewport uses stable flow fallback");await page.screenshot({path:path.join(artifacts,"capture-and-background.png"),fullPage:true});assert.equal(await page.locator('#feedback-dock [data-key="maintenance"]').count(),1);
    await page.locator("#shell-bottom").scrollIntoViewIfNeeded();await page.locator("#shell-bottom").screenshot({path:path.join(artifacts,"capture-actions.png")});
    const stableMode=await page.locator("#shell-bottom").getAttribute("data-placement");await page.evaluate(()=>{scrollBy(0,-100);window.__shellTest.renderFeedback();});assert.equal(await page.locator("#shell-bottom").getAttribute("data-placement"),stableMode,"scroll does not toggle placement");
    const undo=page.locator("#shell-capture button").first();await undo.focus();assert(await undo.evaluate(node=>{const r=node.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}),"capture action reachable in flow");await page.evaluate(()=>{window.__undoNode=document.activeElement;for(let i=0;i<4;i++)window.__shellTest.renderFeedback();});
    assert(await page.evaluate(()=>document.activeElement===window.__undoNode&&window.__undoNode.isConnected));await undo.click();assert(await page.evaluate(()=>window.__undoCalled));
    await page.locator('#shell-capture [data-feedback-dismiss]').focus();await page.evaluate(()=>{window.__dismissNode=document.activeElement;window.__shellTest.renderFeedback();});assert(await page.evaluate(()=>document.activeElement===window.__dismissNode));
    await page.locator('#shell-capture [data-feedback-dismiss]').click();await page.evaluate(()=>window.__shellTest.dismissFeedback("maintenance"));await page.setViewportSize(captureViewport);
    // Immutable upserts with a shared millisecond still replace callbacks/reasons; unchanged polls keep focus.
    await page.evaluate(()=>RtkI18n.setLanguage("en"));await ready(".readiness-hero");
    await page.evaluate(()=>{const now=Date.now;Date.now=()=>123;try{const t=window.__shellTest;t.showFeedback({key:"same-clock",kind:"info",text:"Object point saved",reasons:["Old reason"],actions:[{label:"Use",run:()=>{window.__sameCallback="old";}}]});t.showFeedback({key:"same-clock",kind:"info",text:"Object point saved",reasons:["New reason"],actions:[{label:"Use",run:()=>{window.__sameCallback="new";}}]});}finally{Date.now=now;}});
    assert.equal(await page.locator('#feedback-dock [data-key="same-clock"] .feedback-reasons').innerText(),"New reason","same-clock upsert refreshes reasons");await page.locator('#feedback-dock [data-key="same-clock"] button').first().click();assert.equal(await page.evaluate(()=>window.__sameCallback),"new","same-clock upsert refreshes callback");
    await page.evaluate(()=>RtkI18n.setLanguage("de"));await ready(".readiness-hero");assert.equal(await page.locator('#feedback-dock [data-key="same-clock"] .feedback-text').innerText(),require(path.join(process.cwd(),"i18n.js")).v2de["Object point saved"],"language change refreshes retained feedback");await page.evaluate(()=>window.__shellTest.dismissFeedback("same-clock"));
    // Action adapters retain DOM identity and route abort removes only owned actions/context.
    await go("measure/stakeout/so-3a4739b9%2F2%2F1",".field-lead .stakeout-guide");assert.equal(await page.locator("#shell-bottom").getAttribute("data-context"),"stakeout");
    for(const theme of ["light","dark","high-contrast"]){await page.evaluate(theme=>RtkI18n.setTheme(theme),theme);assert.deepStrictEqual(await auditContrast(page,"#shell-bottom *"),[],"stakeout action contrast "+theme);await page.locator("#shell-bottom").screenshot({path:path.join(artifacts,"stakeout-actions-"+theme+".png")});}
    await go("measure",".readiness-hero");assert.equal(await page.locator("#shell-bottom").getAttribute("data-context"),null);
    for(const layout of ["equal","wide-end","sides"]){await page.evaluate(layout=>{const t=window.__shellTest;const nodes=Array.from({length:layout==="sides"?3:2},(_,i)=>{const b=document.createElement("button");b.className="btn";b.textContent="Action "+i;return b;});t.shell.setActionBar(nodes,layout);},layout);assert.deepStrictEqual(await auditTargets(page),[],layout);if(typeof audits.auditMinFontSize==="function")assert.deepStrictEqual(await audits.auditMinFontSize(page,{scope:"#shell-bottom *"}),[],layout+" font size");await page.screenshot({path:path.join(artifacts,"actions-"+layout+".png")});}
    await page.evaluate(()=>window.__oldShellSignal=window.__shellTest.signal());await go("projects",".project-list");assert.equal(await page.locator("#shell-action-bar button").count(),0);
    assert(await page.evaluate(()=>window.__shellTest.shell.setActionBar(document.createElement("button"),"single",window.__oldShellSignal)===null),"stale route cannot write actions");assert.equal(await page.locator("#shell-action-bar button").count(),0);
    for(const size of [{width:640,height:320},{width:844,height:390}]){await page.setViewportSize(size);await go("measure",".readiness-hero");assertLayout(await layoutAudit(page),"landscape");assert.equal(await page.locator("#shell-bottom").evaluate(n=>getComputedStyle(n).position),"static");}
    // Only project details retain their mounted name; root and explicit custom header semantics remain owned by the shell.
    const projectNames=mock.tracking.projects.map(project=>project.name);
    try{
      for(const language of ["en","de"])for(const width of [320,1280])for(const name of ["A & B","Project with a long readable name / ".repeat(5)]){
        mock.tracking.projects[0].name=name;await page.setViewportSize({width,height:900});await page.evaluate(language=>{localStorage["rtk-language"]=language;location.hash="projects/p1";},language);await page.reload();await ready(".map-workspace");await page.waitForFunction(name=>document.querySelector("#view-title").textContent===name,name);assertLayout(await layoutAudit(page),"project title "+language+" "+width);assert.equal(await page.locator("#view-back").getAttribute("href"),"/#projects");assert(await page.locator("#live-state").isVisible());
      }
      mock.tracking.projects[0].name="Project A";mock.tracking.projects[1].name="Project B";
      await page.goto("http://local.test/#measure");await ready(".readiness-hero");const held=mock.holdNext((path,method,url)=>path==="/api/tracking"&&method==="GET"&&!url.searchParams.has("view"));await page.evaluate(()=>window.__shellTest.shell.navigate("projects/p1"));await Promise.race([held.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("project A did not reach the tracking hold")),5000))]);await page.evaluate(()=>{window.__oldProjectRoute=window.__shellTest.currentRoute();window.__oldProjectSignal=window.__shellTest.signal();});await go("projects/p2",".map-workspace");held.release();await page.waitForFunction(()=>document.querySelector("#view-title").textContent==="Project B");await page.evaluate(()=>window.__shellTest.shell.finishRoute(window.__oldProjectRoute,window.__oldProjectSignal));assert.equal(await page.locator("#view-title").innerText(),"Project B","stale project A cannot finish over B");await page.evaluate(()=>{const t=window.__shellTest;t.shell.setHeader({kind:"sub",title:"Explicit project header",context:"Projects",back:{href:"/#projects",title:"Projects"},end:"status",signal:t.signal()});t.shell.finishRoute(t.currentRoute(),t.signal());});assert.equal(await page.locator("#view-title").innerText(),"Explicit project header","explicit custom header remains authoritative");
      // #113 B1: the field's stakeout entry is the field page's stakeout mode (its title belongs to the field frame, #112).
      await page.evaluate(()=>window.__shellTest.shell.navigate("measure/stakeout"));await ready(".field-lead .stakeout-guide");
    }finally{mock.tracking.projects.forEach((project,index)=>{project.name=projectNames[index];});}
    assert.deepStrictEqual(errors,[]);fs.writeFileSync(path.join(artifacts,"result.json"),JSON.stringify({states,subroutes:subroutes.length,errors},null,2));
  }catch(error){await page.screenshot({path:path.join(artifacts,"failure.png"),fullPage:true});fs.writeFileSync(path.join(artifacts,"failure.html"),await page.content());throw error;}finally{await browser.close();}
  console.log("shell=ok");
}
// Reference registration is intentionally deferred to the integrated #53 screen capture gate.
module.exports={visualStates:[],main};
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
