// SPDX-License-Identifier: AGPL-3.0-only
// #112 B2: "Why not?" is a disclosure on the gate card (no sheet, no route view, no history entry). /status is read only while
// it is open, one read at a time and at least 5 s apart; closing, hiding, going offline, a restart hold, a lost link or the end
// of the page stops the read. Selector moves (old -> new): dialog.why-sheet -> .readiness-hero details.kit-disclosure (W),
// .sheet-actions buttons -> the buttons of W's body, Escape -> a click on W's summary.
const assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./lib/mock-board"),audits=require("./lib/audits"),visual=require("./lib/visual");
const {names,scenario,appBody,withWhyFixture}=require("./lib/why-fixture");
const modeInferencePattern=new RegExp(require("../fixtures/m3_why_text_checks.json").mode_inference,"i");
const visualStates=[];
const pendingVisualStates=require('./lib/visual-measure-why').states();
const W=".readiness-hero details.kit-disclosure",OPEN=W+"[open]";
const close=async page=>{if(await page.locator(OPEN).count()){await page.locator(W+">summary").click();await page.waitForSelector(OPEN,{state:"detached"});}};
async function inspect(page,label){
  const findings={contrast:await audits.auditContrast(page,W+" *"),nonText:await audits.auditNonText(page,W+" *"),targets:await audits.auditTargets(page)};
  for(const [name,result] of Object.entries(findings))assert.deepStrictEqual(result,[],label+" "+name);
  const bounds=await page.locator(W).evaluate(node=>({width:node.scrollWidth,client:node.clientWidth,rect:node.getBoundingClientRect().toJSON(),viewport:innerWidth,rows:node.querySelectorAll(".kit-steps li").length,dialogs:document.querySelectorAll("dialog[open]").length}));
  assert.equal(bounds.rows,6,label+" six steps");assert(bounds.width<=bounds.client+1,label+" no horizontal overflow");assert(bounds.rect.left>=0&&bounds.rect.right<=bounds.viewport,label+" disclosure in viewport");assert.equal(bounds.dialogs,0,label+" no sheet");
  return findings;
}
async function behavior(page,mock){
  await page.addInitScript(()=>{let hidden=false,online=true;Object.defineProperty(document,"hidden",{configurable:true,get:()=>hidden});Object.defineProperty(navigator,"onLine",{configurable:true,get:()=>online});window.__whyHidden=value=>{hidden=value;document.dispatchEvent(new Event("visibilitychange"));};window.__whyOnline=value=>{online=value;dispatchEvent(new Event(value?"online":"offline"));};});
  const saved={live:structuredClone(mock.live),status:structuredClone(mock.status)},errors=[];page.on("pageerror",error=>errors.push(error.message));
  const script=route=>route.fulfill({contentType:"application/javascript",body:appBody(mock)});await page.route("**/app.js*",script);
  const wait=async(check,message,timeout=4000)=>{const end=Date.now()+timeout;while(!check()){assert(Date.now()<end,message);await page.waitForTimeout(20);}};
  let count=0,active=0,max=0,hold=false,held=[],aborted=0;
  const statusRoute=async route=>{count++;active++;max=Math.max(max,active);try{if(hold){await new Promise(resolve=>held.push({route,resolve}));}if(route.request().failure()){aborted++;return;}await route.fulfill({contentType:"application/json",body:JSON.stringify(mock.status)});}catch(_){aborted++;}finally{active--;}};
  await page.route("**/status",statusRoute);
  const ready=()=>page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
  try{
    scenario(mock,"network-error");await page.goto("http://local.test/#measure/why");await page.waitForSelector(OPEN);
    // The page reads its receiver details once per mount (refreshStatusDetails); Why adds one read of its own.
    await wait(()=>count===2,"the details read and one Why read on opening");await wait(()=>active===0,"opening reads settled");max=0;
    await page.waitForFunction(selector=>document.querySelector(selector).innerText.includes("ECONNRESET"),W);
    assert((await page.locator(W).innerText()).includes("Field <&> Wi-Fi"),"SSID remains literal text");
    assert.equal(await page.locator(W+" script").count(),0,"service text never becomes markup");
    assert.equal(await page.locator("dialog[open]").count(),0,"no sheet");
    const history=await page.evaluate(()=>history.length);await page.reload();await page.waitForSelector(OPEN);assert.equal(await page.evaluate(()=>window.history.length),history,"reload opens it again without a history entry");
    await wait(()=>active===0,"the reads after the reload settled");max=0;
    const since=count;await page.waitForTimeout(5200);assert.equal(count,since+1,"one periodic read after 5 s");assert.equal(max,1,"status reads never overlap");
    await page.evaluate(selector=>{window.__whyRows=[...document.querySelectorAll(selector+" .kit-steps li")];window.__whyAction=document.querySelector(selector+" .kit-disclosure-body button");window.__whyAction.focus();},W);
    for(let index=0;index<3;index++)await page.evaluate(packet=>__whyTest.feed(packet),scenario(mock,"network-error"));
    assert.equal(await page.evaluate(selector=>window.__whyRows.every((row,i)=>row===document.querySelectorAll(selector+" .kit-steps li")[i])&&document.activeElement===window.__whyAction&&document.querySelector(selector).open,W),true,"live updates keep the rows, the focus and the open state");
    await page.evaluate(()=>__whyTest.freeze(true));
    for(const state of ["float","clear","switched-off","unknown"]){
      scenario(mock,state);if(state==="unknown")mock.live.current_fix.correction_age_sec=null;await page.evaluate(packet=>__whyTest.feed(packet),mock.servedLive());
      const mutations=await page.evaluate(async selector=>{const node=document.querySelector(selector);let count=0;const observer=new MutationObserver(records=>count+=records.length);observer.observe(node,{attributes:true,subtree:true,childList:true,characterData:true});__whyTest.render();__whyTest.render();await Promise.resolve();observer.disconnect();return count;},W);assert.equal(mutations,0,state+" unchanged visible model makes zero DOM mutations");
    }
    await page.evaluate(packet=>__whyTest.feed(packet),scenario(mock,"network-error"));
    // The frozen clock would also hold Why's 5 s spacing: let the clock run until the next read is held, then freeze again.
    await page.evaluate(()=>__whyTest.freeze(false));hold=true;
    await wait(()=>held.length===1,"periodic same-content status response held",6500);
    // Live packets also update the visible freshness text. Isolate the status response from that producer.
    const drainFrame=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    mock.blockPolls();
    try{
      await drainFrame();
      await page.evaluate(selector=>{
        __whyTest.freeze(true);__whyTest.render();window.__whyRecords=[];
        window.__whyObserver=new MutationObserver(records=>{for(const record of records)__whyRecords.push([record.type,record.attributeName]);});
        __whyObserver.observe(document.querySelector(selector),{attributes:true,subtree:true,childList:true,characterData:true});
      },W);
      const reply=page.waitForResponse(response=>new URL(response.url()).pathname==="/status");
      for(const item of held.splice(0))item.resolve();hold=false;
      await (await reply).finished();await drainFrame();
      assert.deepStrictEqual(await page.evaluate(()=>{__whyObserver.disconnect();return __whyRecords;}),[],"late owned same-content status response makes zero DOM mutations");
    }finally{
      mock.releasePolls();
      await page.evaluate(()=>__whyTest.freeze(false));
    }
    const last=mock.holdNext(path=>path==="/api/ui/live");await last.arrived;mock.blockLive();const delivery=page.waitForResponse(response=>new URL(response.url()).pathname==="/api/ui/live");last.release();await (await delivery).finished();await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    await page.evaluate(()=>__whyTest.ageLost());await page.waitForFunction(selector=>document.querySelector(selector+" .kit-steps li").dataset.state==="fail",W);
    const lost=await page.locator(W).innerText();assert(!lost.includes("ECONNRESET"),"lost data ignores status-only errno");assert(!lost.includes("Field <&> Wi-Fi"),"lost data ignores status-only SSID");assert(lost.includes("Last known")||lost.includes("Zuletzt"),"lost live facts explicitly last known");const lostCount=count;await page.waitForTimeout(5200);assert.equal(count,lostCount,"lost connection pauses status reads");
    mock.releaseLive();await page.evaluate(packet=>__whyTest.feed(packet),scenario(mock,"network-error"));await wait(()=>count===lostCount+1,"fresh live resumes details read");await wait(()=>active===0,"resumed read settled");
    await close(page);const closed=count;await page.waitForTimeout(5200);assert.equal(count,closed,"closing stops the reads");assert.equal(await page.evaluate(selector=>document.activeElement===document.querySelector(selector+">summary"),W),true,"focus stays on the summary");
    // Closing aborts a running read; the end of the page aborts it as well, and its late answer reopens nothing.
    hold=true;await page.waitForTimeout(5200);await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);await wait(()=>held.length===1,"held status read started");
    let before=aborted;await close(page);await page.waitForTimeout(300);for(const item of held.splice(0))item.resolve();await wait(()=>active===0,"held request drained after close");assert(aborted>before,"closing aborts the pending status request");
    await page.waitForTimeout(5200);await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);await wait(()=>held.length===1,"second held status read started");
    before=aborted;await page.evaluate(()=>location.hash="projects");await page.waitForSelector(".project-list");await page.waitForTimeout(300);for(const item of held.splice(0))item.resolve();await wait(()=>active===0,"held request drained after leaving");hold=false;
    assert(aborted>before,"leaving the page aborts the pending status request");assert.equal(await page.locator(".readiness-hero").count(),0,"the late result paints nothing");assert.equal(await page.evaluate(()=>location.hash),"#projects","the late result navigates nowhere");
    await page.evaluate(()=>location.hash="measure");await page.waitForSelector(".readiness-hero");await ready();
    for(const kind of ["hidden","offline"]){
      await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);await wait(()=>active===0,"initial detail settled before "+kind);await page.waitForTimeout(5200);await wait(()=>active===0,"periodic detail settled before "+kind);
      await page.evaluate(kind=>kind==="hidden"?__whyHidden(true):__whyOnline(false),kind);const paused=count;await page.waitForTimeout(5200);assert.equal(count,paused,kind+" stops requests");assert.equal(await page.locator(OPEN).count(),1,kind+" leaves the disclosure open");
      await page.evaluate(kind=>kind==="hidden"?__whyHidden(false):__whyOnline(true),kind);await wait(()=>count===paused+1,kind+" resumes exactly one read");await wait(()=>active===0,kind+" resumed read settled");await close(page);
    }
    await page.waitForTimeout(5200);await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);await wait(()=>active===0,"initial detail settled before hold");
    await page.evaluate(()=>__whyTest.hold(true));const heldCount=count;await page.waitForTimeout(5200);assert.equal(count,heldCount,"restart hold stops details");await page.evaluate(()=>__whyTest.hold(false));await wait(()=>count===heldCount+1,"hold release resumes one read");
    const reachable=await page.evaluate(()=>{document.getElementById("live-state").focus();return document.activeElement.id==="live-state"&&!document.querySelector("dialog[open]");});assert(reachable,"no modal: the header stays reachable");await close(page);
    // why.pill-opens-inline: the pill opens the disclosure in place (same lead node, no history entry, no dialog); a second click keeps it open and focuses its summary.
    await page.evaluate(()=>location.hash="measure");await page.waitForFunction(()=>location.hash==="#measure");await ready();await page.evaluate(()=>{window.__whyLead=document.querySelector(".readiness-hero");});
    const length=await page.evaluate(()=>window.history.length);await page.locator("#live-state").click();await page.waitForSelector(OPEN);
    assert.deepStrictEqual(await page.evaluate(selector=>({hash:location.hash,same:document.querySelector(".readiness-hero")===window.__whyLead,dialogs:document.querySelectorAll("dialog[open]").length,length:history.length,focus:document.activeElement===document.querySelector(selector+">summary")}),W),{hash:"#measure/why",same:true,dialogs:0,length,focus:true},"the pill opens the disclosure in place");
    await page.locator(W+" .kit-disclosure-body button").first().focus();await page.locator("#live-state").click();
    assert.deepStrictEqual(await page.evaluate(selector=>({open:document.querySelector(selector).open,same:document.querySelector(".readiness-hero")===window.__whyLead,length:history.length,focus:document.activeElement===document.querySelector(selector+">summary")}),W),{open:true,same:true,length,focus:true},"a second click keeps it open and focuses the summary");
    // why.ready-same-place: blocked and ready share one summary at one place.
    await close(page);await page.evaluate(()=>__whyTest.freeze(true));await page.evaluate(packet=>__whyTest.feed(packet),scenario(mock,"float"));
    // The hero's reason line above leaves when the gate opens, so the place is measured from the metric grid right before W.
    const place=node=>{const why=node.closest("details"),grid=why.previousElementSibling;return{top:node.getBoundingClientRect().top-grid.getBoundingClientRect().bottom,after:grid.classList.contains("metric-grid"),last:why===why.parentElement.lastElementChild};};
    await page.evaluate(`window.__whyPlace=${place.toString()}`);
    const blocked=await page.locator(W+">summary").evaluate(node=>({...window.__whyPlace(node),text:node.innerText,node:(window.__whySummary=node,true)}));
    assert(blocked.text.includes(await page.evaluate(()=>RtkI18n.t("shell.why"))),"blocked: Why not? "+blocked.text);
    await page.evaluate(packet=>__whyTest.feed(packet),scenario(mock,"clear"));
    const readyState=await page.locator(W+">summary").evaluate(node=>({...window.__whyPlace(node),text:node.innerText,same:node===window.__whySummary}));
    assert.deepStrictEqual([blocked.after,blocked.last],[true,true],"blocked: W is the last part of the card, after the metrics");
    assert.deepStrictEqual([readyState.same,readyState.after,readyState.last,Math.abs(readyState.top-blocked.top)<=1,readyState.text.includes(await page.evaluate(()=>RtkI18n.t("why.summary_ready",{count:6})))],[true,true,true,true,true],"ready: the same summary at the same place "+JSON.stringify([blocked,readyState]));
    await page.evaluate(()=>__whyTest.freeze(false));
    // why.wait-hint (#128 M3): under the cause card the open disclosure says whether waiting helps (34 s of corrections at a
    // 5 s limit: the age only, no backlog claim (R-272); 6 s: waiting usually helps, with the row's label).
    await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);
    for(const [age,literal] of [[34,"Corrections 34 s old"],[6,"Waiting usually helps · Corrections"]]){
      scenario(mock,"clear");mock.live.current_fix.correction_age_sec=age;mock.setVerdict(["corrections_too_old"]);await page.evaluate(packet=>__whyTest.feed(packet),mock.servedLive());
      const want=await page.evaluate(age=>age>10?RtkI18n.t("why.wait_rarely",{age:String(age)}):RtkI18n.t("why.wait_helps",{condition:RtkI18n.t("ui.gate_row_corrections")}),age);assert.equal(want,literal,"why.wait-hint dictionary text "+age+" s");
      await page.waitForFunction(([selector,want])=>{const node=document.querySelector(selector+" .why-cause + p");return node&&node.textContent===want;},[W,want]);
      assert.deepStrictEqual(await page.locator(W+" .why-cause + p").evaluate(node=>({hidden:node.hidden,visible:node.getClientRects().length>0,cause:!node.previousElementSibling.hidden})),{hidden:false,visible:true,cause:true},"why.wait-hint shown under the cause card "+age+" s");
    }
    scenario(mock,"clear");await page.evaluate(packet=>__whyTest.feed(packet),mock.servedLive());await page.waitForFunction(selector=>{const node=document.querySelector(selector+" .why-cause + p");return node&&node.hidden;},W);await close(page);
    // Keep the distinct diagnostics jump (its corrections cause opens the RTCM tab, R-120 Q9) as well as the Log jump.
    scenario(mock,"incomplete");mock.live.network.ntrip_config=null;await page.evaluate(packet=>__whyTest.feed(packet),mock.servedLive());await page.waitForTimeout(5200);await page.evaluate(()=>__whyTest.open());await page.waitForSelector(OPEN);
    const diagnostic=page.locator(W).getByRole("button",{name:"Open diagnostics",exact:true});assert(await diagnostic.isVisible(),"distinct legacy diagnostic action is reachable even without a red cause");await diagnostic.click();await page.waitForFunction(()=>location.hash==="#device/diagnostics/rtcm");await page.waitForSelector(".readiness-hero",{state:"detached"});
    await page.evaluate(()=>location.hash="measure/why");await page.waitForSelector(OPEN);await page.waitForFunction(selector=>document.querySelector(selector).innerText.includes("Log (3 errors)"),W);await page.locator(W).getByRole("button",{name:"Log (3 errors)",exact:true}).click();await page.waitForFunction(()=>location.hash==="#device/diagnostics/log");
    assert.deepStrictEqual(errors,[],"Why page errors");
  }finally{mock.releaseLive();hold=false;for(const item of held)item.resolve();await page.unroute("**/status",statusRoute);await page.unroute("**/app.js*",script);Object.assign(mock.live,saved.live);Object.assign(mock.status,saved.status);mock.clearVerdict();}
}
async function main(){
  const {chromium}=require("playwright"),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),browser=await chromium.launch({headless:true}),artifacts=process.env.RTK_SHOT_DIR||path.join("/tmp","esp-rtk-62-why-"+Date.now());fs.mkdirSync(artifacts,{recursive:true});let checked=0;
  try{
    const owned=withWhyFixture(createMockBoard({html})),page=await browser.newPage();await page.route("http://local.test/**",owned.fixture);await behavior(page,owned);await page.close();
    await require('./lib/why-focus').focusRegression(browser,html,artifacts);
    for(const {width,theme,language} of visual.matrix()){
      const mock=withWhyFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width,height:900},reducedMotion:"reduce"}),errors=[];page.on("pageerror",error=>errors.push(error.message));scenario(mock,"float");
      try{
        await page.addInitScript(([theme,language])=>{localStorage.setItem("rtk-theme",theme);localStorage.setItem("rtk-language",language);},[theme,language]);await page.route("http://local.test/**",mock.fixture);await page.goto("http://local.test/#measure/why");await page.waitForSelector(OPEN);await page.waitForFunction(selector=>document.querySelector(selector).innerText.includes(RtkI18n.t("why.log_count",{count:3})),W);mock.blockLive();
        for(const name of names)for(const with57 of [true,false]){
          const packet=scenario(mock,name,with57);await page.evaluate(packet=>__whyTest.feed(packet),packet);if(name==="no-data")await page.evaluate(()=>__whyTest.ageLost());
          const label=`${name}-${with57?57:0}-${width}-${theme}-${language}`,findings=await inspect(page,label);
          const details=await page.locator(W).innerText();assert(!/undefined|NaN|\{seconds\}|\{value\}|\{step\}|\{count\}/.test(details),label+" truthful formatted details");if(name.startsWith("recovery-")||name==="hotspot")assert(!modeInferencePattern.test(details),label+" mode does not infer configuration or retry policy");if(["network-error","auth-error","mount-error"].includes(name)){assert(details.includes("ECONNRESET <&>"),label+" actual errno detail");assert.equal(details.includes(language==="de"?"Versuch 3":"Attempt 3"),with57,label+" optional producer attempt");}
          fs.writeFileSync(path.join(artifacts,label+".json"),JSON.stringify({name,width,theme,language,with57,findings,text:details},null,2));
          if(with57&&["float","network-error","no-data","recovery-configured","recovery-rollback","recovery-unavailable"].includes(name)){await page.locator(W).evaluate(node=>node.scrollIntoView({block:"start"}));await page.screenshot({path:path.join(artifacts,label+".png")});if(width===320&&language==="de"){await page.addStyleTag({content:"html{filter:grayscale(1)}"});await page.screenshot({path:path.join(artifacts,label+"-gray.png")});await page.locator("style").last().evaluate(node=>node.remove());}}
          checked++;
        }
        assert.deepStrictEqual(await audits.auditFocus(page,8,{nonText:true}),[],"Why focus "+width+theme+language);assert.deepStrictEqual(errors,[],"Why page errors");
      }finally{mock.releaseLive();await page.close();}
    }
  }finally{await browser.close();}
  fs.writeFileSync(path.join(artifacts,"summary.json"),JSON.stringify({checked,pendingVisualReferences:pendingVisualStates.map(state=>state.name)},null,2));console.log("why-matrix="+checked+"; pending-visual-count="+pendingVisualStates.length);console.log("why=ok");
}
module.exports={visualStates,pendingVisualStates,behavior,inspect,main};
if(require.main===module)main().catch(error=>{console.error(error);process.exit(1);});
