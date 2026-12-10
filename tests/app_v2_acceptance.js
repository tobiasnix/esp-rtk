// SPDX-License-Identifier: AGPL-3.0-only
const { chromium } = require("playwright");
const fs = require("fs"),
  assert = require("assert"),
  root = process.cwd();
const html = fs.readFileSync(process.env.RTK_APP_HTML || "/tmp/app-v2-local.html", "utf8");
const {createMockBoard} = require("./acceptance/lib/mock-board");
const {MOBILE_WIDTHS, LANDSCAPE, CONTRAST_SCOPE, auditTargets, auditContrast, auditFocus, layoutAudit, assertLayout} = require("./acceptance/lib/audits");
const mockBoard = createMockBoard({root, html});
const hasDeviceChanges=fs.existsSync(root+"/src/87-changelog.js");
const {status, tracking, live, profileLimits, softenedGate, setGateDeviations, fieldStatus, fieldMarkers, fieldDeleteBodies, makeHold, FEEDBACK_HOOK, streamMock, STAKEOUT_SET_DOC, STAKEOUT_PACKET, stakeoutMock, stakeoutReset, stakeoutLiveHold, stakeoutSummary, stakeoutOverviewBody, stakeoutFindTarget, stakeoutTargetState, stakeoutProgressBody, stakeoutDecide, STAKEOUT_MOCK_ACTIONS, stakeoutAnswer, stakeoutFixture, blockLive, blockPolls, LIVE_STATUS_KEYS, trackingPostLog, serverUndoCandidate, syncCandidate, pushCandidate, projectRow, addForeignPoint, replaceInventory, UNDO_FIELDS, applyCapture, captureAnswer, archiveMock, holdTracking, mapModel, mapModelFull, mapModelChange, mapModelAddPoint, mapModelAddVertex, fieldSetup, fieldSetupDefaults, requestLog, requestHolds, holdNext, deltaPoint, failNext, FRAME_NAME, FRAME_TOKEN, FRAME_ASSIGNMENT_TOKEN, frameMock, framePreview, frameSummary, frameSetProject, frameSetLive, frameReset, frameSetOtherActive, frameTrackingPost, frameServedLive, flow, flowPublish, flowSuggestion, flowWrite, flowSelectProject, LONG_UNBROKEN, mobileArchives, largeMap, largeProject, logEntry, logFixture, fixtureReasons, setVerdict, clearVerdict, servedQuality, servedLive, fixture} = mockBoard;

// #118 E2 (R-191, as 497c7fc): a closed sheet removes its history entry with history.back() from its close event, a task
// after the dialog closed; wait until that back has landed, or a reload or navigation right after lands in it and Chromium drops it.
async function closeSheet(page){await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));}
// #118 E2: in the access section the stream key and the transport details are in the folded data streams; the QR codes
// are on the label sheet opened from there (only when the selector asks for them).
async function openAccessDetails(page,selector){await page.waitForSelector('.device-page[data-ready="true"]');await page.locator('[data-section="access"] details.kit-disclosure > summary').click();await page.waitForSelector(".stream-details .stream-key");
 // The chevron turns for 0.15 s; mid-turn its box is wider than at rest, so layout audits wait for the end of the turn.
 await page.waitForFunction(()=>!document.querySelector('[data-section="access"] details.kit-disclosure').getAnimations({subtree:true}).length);
 if(/label-grid|qr-graphic/.test(selector))await page.locator('[data-section="access"]').getByRole("button",{name:await page.evaluate(()=>RtkI18n.t("device.label_sheet"))}).click();await page.waitForSelector(selector);}
async function testConnections(page){
 const logged=(since,path,method="GET")=>requestLog.slice(since).filter(entry=>entry.path===path&&entry.method===method);
 const settled=()=>page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
 const reloadAt=async(hash,selector)=>{await discardFieldDraft(page);await page.evaluate(hash=>location.hash=hash,hash);await page.reload();await page.waitForSelector(selector);await settled();};
 const switcher=page.locator('[data-group="access"] [role="switch"]'),READY='.device-page[data-ready="true"]',KEY=".stream-details .stream-key";
 let since=requestLog.length;
 // #118 E2: the data streams (stream key, TCP, BLE) read when they are opened; `since` starts at that tap. The QR codes are on the label sheet.
 const tapStreams=async selector=>{await page.waitForSelector(READY);since=requestLog.length;await page.locator('[data-section="access"] details.kit-disclosure > summary').click();await page.waitForSelector(selector);};
 const labelSheet=async selector=>{await page.locator('[data-section="access"]').getByRole("button",{name:await page.evaluate(()=>RtkI18n.t("device.label_sheet"))}).click();await page.waitForSelector(selector);};
 const openAccess=async selector=>{await go(page,"device/access",READY);await tapStreams(selector);},reloadAccess=async selector=>{await reloadAt("device/access",READY);await tapStreams(selector);};
 const revealKey=async()=>{await page.getByRole("button",{name:"Reveal stream key"}).click();await page.waitForFunction(()=>document.querySelector(".stream-details .stream-key").textContent!=="••••••••");};
 await go(page,"projects",".project-list");since=requestLog.length;
 await go(page,"device/access",READY);
 assert.equal(logged(since,"/api/access").length,0,"nothing of the access details is read on entry");assert.equal(logged(since,"/api/label").length,0);assert.equal(logged(since,"/qr.js").length,0);
 await tapStreams(KEY);
 assert.equal(logged(since,"/api/access").length,1);assert.equal(logged(since,"/api/label").length,0,"the label is read only on request");assert.equal(logged(since,"/api/config").length,0);
 await labelSheet(".label-sheet .qr-graphic svg");await page.waitForFunction(()=>document.querySelectorAll(".label-sheet .qr-graphic svg").length===2);assert.equal(logged(since,"/api/label").length,1);await closeSheet(page);
 assert.equal(await page.locator(".configuration-layout").count(),0);
 await go(page,"device/connections/edit",".configuration-layout");assert.equal(await page.evaluate(()=>location.hash),"#device/connections/edit");
 await page.locator('[name="wifi_ssid"]').fill("Edited");await page.locator("#view-back").click();await page.waitForSelector("dialog[open]");await page.locator('dialog button[type="button"]').click();
 await page.waitForFunction(()=>!document.querySelector("dialog[open]"));assert.equal(await page.locator('[name="wifi_ssid"]').inputValue(),"Edited");
 await page.locator("#view-back").click();await page.locator('dialog button[type="submit"]').click();await page.waitForSelector('[data-section="connections"] a[href="/#device/connections/edit/ntrip"]');
 assert.equal(await page.evaluate(()=>location.hash),"#device/connections","discard follows the canonical Connections parent");
 // #118: the parent of the editor is the connections section of the device page itself.
 assert.equal(await page.locator(".device-overview").count(),1);assert.equal(await page.locator("#view-back").isVisible(),false);
 await openAccess(KEY);since=requestLog.length;
 await switcher.click();await page.waitForSelector("dialog[open]");await page.locator('dialog button[type="submit"]').click();
 await page.waitForFunction(()=>document.querySelector('[data-group="access"] [role="switch"]')?.getAttribute("aria-checked")==="false");assert.equal(logged(since,"/api/tcp-auth","PUT").length,1);
 since=requestLog.length;await page.getByRole("button",{name:"Rotate stream key",exact:true}).click();await page.locator('dialog button[type="submit"]').click();
 await page.waitForFunction(()=>!document.querySelector(".stream-details[data-pending]")&&document.querySelector(".stream-details .stream-key"));assert.equal(logged(since,"/api/stream-token/rotate","POST").length,1);assert.equal(logged(since,"/api/config").length,0);
 mockBoard.tcpAuthRequired=true;
 await page.addInitScript(()=>{window.__clipboard=[];Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async value=>window.__clipboard.push(value)}});});
 failNext["/qr.js"]=404;await reloadAccess(KEY);
 await revealKey();assert.deepEqual(await page.evaluate(()=>window.__clipboard),[mockBoard.streamToken]);assert.equal(await page.locator(".stream-key").innerText(),mockBoard.streamToken);
 await labelSheet('.label-sheet [data-notice="qr-unavailable"]');await page.locator('.label-sheet [data-notice="qr-unavailable"] button').click();await page.waitForSelector(".label-sheet .label-grid");assert.equal(logged(since,"/api/label").length,1,"one label read for key and sheet");assert.equal(logged(since,"/qr.js").length,2);await closeSheet(page);
 failNext["/api/label"]=500;await reloadAccess(KEY);assert.equal(await switcher.count(),1);await page.getByRole("button",{name:"Reveal stream key"}).click();await page.waitForFunction(text=>document.querySelector(".stream-details [role=status]").textContent===text,await page.evaluate(()=>RtkI18n.t("ui.label_unavailable")));await revealKey();
 failNext["/api/access"]=503;await reloadAt("device/access",READY);await tapStreams('[data-notice="access-unavailable"]');await page.locator('[data-notice="access-unavailable"] button').click();await page.waitForSelector(KEY);assert.equal(logged(since,"/api/access").length,2);assert.equal(logged(since,"/api/config").length,0);
 for(const failure of [null,500]){
   mockBoard.tcpAuthRequired=true;await reloadAccess(KEY);const held=holdNext((path,method)=>path==="/api/tcp-auth"&&method==="PUT",failure||undefined);
   await switcher.click();await page.locator('dialog button[type="submit"]').click();await held.arrived;await go(page,"measure/setup",".field-setup-layout");await page.locator("#field-setup-antenna-height").fill("1.5");
   const released=requestLog.length;held.release();await page.waitForTimeout(300);assert.equal(logged(released,"/api/access").length,0);assert.equal(await page.locator("#field-setup-antenna-height").inputValue(),"1.5");assert.equal(await page.locator(KEY).count(),0);
 }
 mockBoard.tcpAuthRequired=true;
 await reloadAt("projects",".project-list");const qrHold=holdNext(path=>path==="/qr.js");await page.evaluate(()=>location.hash="device/access");await page.waitForSelector(READY);await page.locator('[data-section="access"]').getByRole("button",{name:await page.evaluate(()=>RtkI18n.t("device.label_sheet"))}).click();await qrHold.arrived;await go(page,"projects",".project-list");qrHold.release();await page.waitForTimeout(100);assert.equal(await page.locator(".label-grid,dialog.label-sheet").count(),0);
 await page.setViewportSize({width:320,height:800});await go(page,"device/connections","a[href$='connections/edit/ntrip']");assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.setViewportSize({width:360,height:900});
}
// Field setup (#24-UI Task 2, app mode, at the end of the run): Measure → Field setup with the device-wide method.
// Every check reads the page (aria-pressed, sheet text) and the requests; the encapsulated store is never read.
async function testFieldSetup(page){
  const en=require(root+"/i18n.js").dictionaries.en;
  const label={1:en["ui.sample_single"],5:en["ui.sample_avg"].replace("{count}","5"),10:en["ui.sample_avg"].replace("{count}","10"),quality:"Until quality is OK"};
  const choice=value=>page.locator('.measurement-choice [data-method="'+value+'"]');
  const pressed=()=>page.locator('.measurement-choice button[aria-pressed="true"]').allInnerTexts();
  const waitPressed=(value,timeout=8000)=>page.waitForFunction(value=>{const on=[...document.querySelectorAll('.measurement-choice button[aria-checked="true"]')];return on.length===1&&on[0].dataset.method===String(value);},value,{timeout});
  const disabled=()=>page.locator(".measurement-choice button").evaluateAll(nodes=>nodes.map(node=>node.disabled));
  const logged=(since,path,method,search)=>requestLog.slice(since).filter(entry=>entry.path===path&&entry.method===method&&(search===undefined||entry.search===search));
  const gatePuts=since=>logged(since,"/api/measurement-gate","PUT").map(entry=>JSON.parse(entry.body));
  const liveArrivals=since=>logged(since,"/api/ui/live","GET").length;
  const progressArrivals=since=>logged(since,"/api/tracking","GET","?view=progress").length;
  const assetPosts=since=>logged(since,"/api/tracking","POST").map(entry=>JSON.parse(entry.body)).filter(post=>post.action==="add_asset");
  const waitFor=async(check,message,timeout=8000)=>{const end=Date.now()+timeout;while(!check()){if(Date.now()>end)assert.fail(message);await page.waitForTimeout(50);}};
  const answeredLive=async(count=1)=>{const start=mockBoard.liveAnswered;await waitFor(()=>mockBoard.liveAnswered>=start+count,`${count} answered live poll(s)`);};
  const markGateCard=()=>page.evaluate(()=>{document.querySelector('[data-card="gate"]').dataset.old="1";});
  // Tab Measure while its live answer is held (or every poll is blocked): the field setup summary already shows the
  // confirmed method, so it comes from the page's own state, not from a later poll (r2-7).
  const de=require(root+"/i18n.js").dictionaries.de;
  const summaryShowsTen=async(language,pollsBlocked)=>{
    const answered=mockBoard.liveAnswered,held=pollsBlocked?null:holdNext(path=>path==="/api/ui/live");
    if(language==="de")await page.evaluate(()=>RtkI18n.setLanguage("de"));
    await clickRoot(page,"measure");
    await page.waitForSelector(".field-setup-summary");
    if(held)await held.arrived;
    assert.strictEqual(await page.locator('.field-setup-summary').count(),1,`${language}: method row in the Measure summary`);
    const expected=language==="de"?de["ui.sample_avg"].replace("{count}","10"):label[10];
    assert.strictEqual((await page.locator('.field-setup-summary b').innerText()).split(" · ")[0],expected,`${language}: Measure summary before any live answer`);
    assert.strictEqual(mockBoard.liveAnswered,answered,"no live answer reached the page");
    if(held)held.release();
    if(language==="de")await page.evaluate(()=>RtkI18n.setLanguage("en"));
  };
  const gateRedrawn=()=>page.waitForSelector('[data-card="gate"]:not([data-old])');
  const defaults=samples=>({antenna_height_m:2,reference_frame:"",reference_frame_epoch:"",samples});
  const saved={fix:live.current_fix,accepted:live.current_quality.accepted,progress:live.measurement_progress,line:live.active_line,defaults:live.measurement_defaults};
  await page.setViewportSize({width:360,height:900});
  await page.evaluate(()=>RtkI18n.setLanguage("en"));
  live.current_fix=Object.assign({},live.current_fix,{qual:4,fix_status_text:"RTK_FIXED",correction_age_sec:1.2});
  live.current_quality.accepted=true;
  live.active_line=null;
  live.measurement_progress={active:false,collected:0,total:5};
  // One object point from Measure; the POST answer is held until release(), progress is served once the sheet is open.
  const startAsset=async(name,progress)=>{
    await go(page,"measure",".readiness-hero");
    await page.waitForFunction(()=>[...document.querySelectorAll(".field-actions > button")].some(node=>node.dataset.action==="object-point"&&!node.disabled),null,{timeout:8000});
    const post=holdNext((path,method)=>path==="/api/tracking"&&method==="POST");
    await page.locator('.field-actions [data-action="object-point"]').click();
    await page.locator('dialog.asset-sheet input[name="name"]').fill(name);
    await page.locator("dialog.asset-sheet").getByRole("button",{name:"Save point"}).click();
    // Open: the closing asset sheet's history.back() no longer closes the new sheet (#24-UI Task 8, R2).
    await page.waitForSelector(".measurement-sheet[open]");
    live.measurement_progress=progress;
    await post.arrived;
    return post;
  };
  const finishAsset=async post=>{live.measurement_progress={active:false,collected:0,total:5};post.release();await page.waitForSelector(".measurement-sheet",{state:"detached"});};

  console.log("field-setup: live without measurement_defaults");
  delete live.measurement_defaults;mockBoard.gateSamples=10;
  await page.evaluate(()=>{location.hash="measure";});
  await page.reload();
  await page.waitForSelector(".readiness-hero");
  await go(page,"measure/setup","#app-main > *");
  assert.strictEqual(await page.locator(".field-setup-layout").count(),1,"#measure/setup shows the field setup page");
  await answeredLive();
  assert.deepStrictEqual(await pressed(),[],"no device method in live: nothing pressed (the gate GET says 10)");
  live.measurement_defaults=defaults(10);
  await waitPressed(10);

  console.log("field-setup: focus and the display page");
  await go(page,"measure/setup/frame",".field-setup-layout");
  await page.waitForFunction(()=>document.activeElement&&document.activeElement.id==="field-setup-reference-frame");
  await go(page,"device/display",".settings-layout");
  assert.strictEqual(await page.evaluate(()=>location.hash),"#device/display");
  assert.strictEqual(await page.locator('.settings-layout :is([data-card="method"], [data-card="gate"], [data-card="field-setup"])').count(),0);

  console.log("field-setup: one PUT, double click, success without a further poll");
  live.measurement_defaults=defaults(5);mockBoard.gateSamples=5;
  await go(page,"measure/setup",".field-setup-layout");
  await waitPressed(5);
  let since=requestLog.length;
  const put=holdNext((path,method)=>path==="/api/measurement-gate"&&method==="PUT");
  blockPolls();
  const answeredAtClick=mockBoard.liveAnswered;
  await choice(10).click();
  await put.arrived;
  assert.deepStrictEqual(await disabled(),[true,true,true,true],"buttons locked during the PUT");
  await choice(1).click({force:true});
  await choice(10).click({force:true});
  await page.waitForTimeout(300);
  assert.deepStrictEqual(gatePuts(since),[{samples:10}],"exactly one PUT with the new method");
  put.release();
  await waitPressed(10,1000);
  assert.deepStrictEqual(await disabled(),[false,false,false,false]);
  assert.strictEqual(mockBoard.liveAnswered,answeredAtClick,"the selection follows the PUT answer, not a poll");
  await summaryShowsTen("en",true);
  await go(page,"measure/setup",".field-setup-layout");
  mockBoard.releasePolls();
  await answeredLive();
  assert.deepStrictEqual(await pressed(),[label[10]],"live with samples 10 keeps the selection");
  live.measurement_defaults=defaults("quality");
  await waitPressed("quality");

  console.log("field-setup: a delayed old live answer");
  live.measurement_defaults=defaults(5);
  await waitPressed(5);
  const oldLive=holdNext(path=>path==="/api/ui/live");
  assert.strictEqual((await oldLive.arrived).measurement_defaults.samples,5);
  await choice(10).click();
  await waitPressed(10,1000);
  oldLive.release();
  await page.waitForTimeout(300);
  assert.deepStrictEqual(await pressed(),[label[10]],"the old live answer does not reset the selection");
  await answeredLive();
  assert.deepStrictEqual(await pressed(),[label[10]]);
  await summaryShowsTen("de",false);
  since=requestLog.length;
  let asset=await startAsset("Method 10",{active:true,mode:"fixed",phase:"collecting",total:10,collected:1,elapsed_sec:1,rejected_samples:0});
  await page.waitForFunction(()=>document.querySelector("dialog.measuring-sheet .kit-metric b").textContent==="1 / 10");
  assert.strictEqual(assetPosts(since)[0].samples,10);
  await finishAsset(asset);

  console.log("field-setup: an old gate GET after the method PUT");
  live.measurement_defaults=defaults(5);mockBoard.gateSamples=5;
  await go(page,"measure/setup",".field-setup-layout");
  await waitPressed(5);
  const oldGate=holdNext((path,method)=>path==="/api/measurement-gate"&&method==="GET");
  await markGateCard();
  await invokeFieldRules(page,"resetMeasurementGate");
  await page.locator("dialog[open]").getByRole("button",{name:"Restore defaults"}).click();
  assert.strictEqual((await oldGate.arrived).samples,5);
  await choice(10).click();
  await waitPressed(10,1000);
  oldGate.release();
  await gateRedrawn();
  await page.waitForTimeout(300);
  assert.deepStrictEqual(await pressed(),[label[10]],"the old gate GET does not reset the selection");
  await summaryShowsTen("en",false);
  since=requestLog.length;
  asset=await startAsset("Method 10 after rules",{active:false,collected:0,total:10});
  assert.strictEqual(assetPosts(since)[0].samples,10);
  await finishAsset(asset);

  console.log("field-setup: a method change while a measurement sheet is open");
  live.measurement_defaults=defaults(5);mockBoard.gateSamples=5;
  await go(page,"measure",".readiness-hero");
  await answeredLive(2);
  since=requestLog.length;
  asset=await startAsset("Open sheet",{active:true,mode:"fixed",phase:"collecting",total:5,collected:2,elapsed_sec:2,rejected_samples:0});
  assert.strictEqual(assetPosts(since)[0].samples,5);
  live.measurement_defaults=defaults("quality");
  await page.waitForTimeout(300);
  const sheetSince=requestLog.length;
  await waitFor(()=>progressArrivals(sheetSince)>=2,"two progress polls while the sheet is open");
  await page.waitForFunction(()=>document.querySelector("dialog.measuring-sheet .kit-metric b").textContent==="2 / 5");
  assert.strictEqual(liveArrivals(sheetSince),0,"no live poll while the measurement sheet is open");
  await finishAsset(asset);
  await answeredLive(2);
  since=requestLog.length;
  asset=await startAsset("Quality",{active:true,mode:"quality",phase:"collecting",collected:1,elapsed_sec:1,rejected_samples:0});
  assert.strictEqual(assetPosts(since)[0].samples,"quality");
  await page.waitForFunction(()=>document.querySelector("dialog.measuring-sheet .kit-metric b").textContent.includes("valid · window"));
  assert(!/ of \d/.test(await page.locator("dialog.measuring-sheet .kit-metric b").first().innerText()),"quality mode shows no \"of N\"");
  await finishAsset(asset);

  console.log("field-setup: rules actions keep unsaved field setup input");
  await go(page,"measure/setup",".field-setup-layout");
  const antenna=page.locator('[data-card="field-setup"] input[name="antenna_height_m"]');
  await antenna.fill("1.5");
  since=requestLog.length;
  await markGateCard();
  await invokeFieldRules(page,"resetMeasurementGate");
  await page.locator("dialog[open]").getByRole("button",{name:"Restore defaults"}).click();
  await gateRedrawn();
  assert.strictEqual(logged(since,"/api/measurement-gate","DELETE").length,1);
  assert.strictEqual(await antenna.inputValue(),"1.5");
  assert.strictEqual(logged(since,"/api/field-setup","GET").length,0,"no field setup reload after the reset");
  await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
  await markGateCard();
  await invokeFieldRules(page,"editMeasurementGate");
  await page.waitForSelector("dialog[open]");
  await page.getByRole("button",{name:"Save acceptance rules"}).click();
  await gateRedrawn();
  assert.strictEqual(await antenna.inputValue(),"1.5");
  assert.strictEqual(logged(since,"/api/field-setup","GET").length,0,"no field setup reload after saving the rules");
  await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));

  console.log("field-setup: the method hint follows the rules' sample window");
  const qualityHint=count=>en["ui.method_quality_help"].replaceAll("{count}",String(count));
  const hintText=()=>page.evaluate(()=>document.querySelector('[data-card="method"] [data-hint="method-quality"]').textContent);
  const waitHint=(count,why)=>page.waitForFunction(text=>document.querySelector('[data-card="method"] [data-hint="method-quality"]').textContent===text,qualityHint(count),{timeout:3000})
    .catch(async()=>assert.fail(`${why}: expected the hint with ${count}, got "${await hintText()}"`));
  const frameInput=page.locator('[data-card="field-setup"] input[name="reference_frame"]');
  await frameInput.fill("ETRS89 unsaved");
  assert.strictEqual(await hintText(),qualityHint(5),"the hint starts with the window of the mount");
  await markGateCard();
  await invokeFieldRules(page,"editMeasurementGate");
  await page.waitForSelector("dialog[open]");
  await page.locator('dialog[open] input[name="quality_window_samples"]').fill("10");
  await page.getByRole("button",{name:"Save acceptance rules"}).click();
  await gateRedrawn();
  await waitHint(10,"window 5 -> 10");
  assert.strictEqual(await antenna.inputValue(),"1.5","the unsaved antenna height stays after the window change");
  assert.strictEqual(await frameInput.inputValue(),"ETRS89 unsaved","the unsaved frame stays after the window change");
  await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
  await markGateCard();
  await invokeFieldRules(page,"resetMeasurementGate");
  await page.locator("dialog[open]").getByRole("button",{name:"Restore defaults"}).click();
  await gateRedrawn();
  await waitHint(5,"factory values");
  assert.strictEqual(await antenna.inputValue(),"1.5","the unsaved antenna height stays after the reset");
  assert.strictEqual(await frameInput.inputValue(),"ETRS89 unsaved","the unsaved frame stays after the reset");
  assert.strictEqual(logged(since,"/api/field-setup","GET").length,0,"no field setup reload for the hint");
  await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));

  console.log("field-setup: a late rules reset after navigation");
  await go(page,"measure/setup",".field-setup-layout");
  const lateDelete=holdNext((path,method)=>path==="/api/measurement-gate"&&method==="DELETE");
  await invokeFieldRules(page,"resetMeasurementGate");
  await page.locator("dialog[open]").getByRole("button",{name:"Restore defaults"}).click();
  await lateDelete.arrived;
  await page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
  since=requestLog.length;
  await go(page,"device/connections/edit","form.configuration-layout");
  await page.locator('input[name="wifi_ssid"]').fill("Edited");
  await page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
  const released=requestLog.length;
  lateDelete.release();
  await page.waitForTimeout(800);
  assert.strictEqual(await page.locator('input[name="wifi_ssid"]').inputValue(),"Edited");
  assert.strictEqual(await page.locator("form.configuration-layout").getAttribute("data-dirty"),"true");
  assert.strictEqual(logged(since,"/api/config","GET").length,1,"the form loaded once");
  assert.strictEqual(logged(released,"/api/measurement-gate","GET").length,0,"no rules reload for a page that is gone");
  assert.strictEqual(await page.locator("#feedback-dock .feedback-item").count(),0,"no message from the late action");
  assert.strictEqual(await page.locator("dialog[open]").count(),0,"no dirty dialog");

  console.log("field-setup: navigation while the field setup loads");
  await go(page,"projects",".project-list");
  const lateSetup=holdNext((path,method)=>path==="/api/field-setup"&&method==="GET");
  await page.evaluate(()=>{location.hash="measure/setup";});
  await lateSetup.arrived;
  await clickRoot(page,"projects");
  await page.waitForSelector(".project-list");
  lateSetup.release();
  await page.waitForTimeout(500);
  assert.strictEqual(await page.locator(".field-setup-layout").count(),0);
  assert(await page.locator(".project-list").isVisible());
  assert.strictEqual(await page.locator("#feedback-dock .feedback-item.critical").count(),0,"no error message");

  live.current_fix=saved.fix;live.current_quality.accepted=saved.accepted;live.measurement_progress=saved.progress;live.active_line=saved.line;
  if(saved.defaults===undefined)delete live.measurement_defaults;else live.measurement_defaults=saved.defaults;
  mockBoard.gateSamples=5;mockBoard.gateWindow=5;
  console.log("field-setup-browser=ok");
}
// Project actions share the #66 sheet in every geometry state: Export is the header action (#117), the project actions
// are the sheet's second section until #116 builds "More".
const PROJECT_EXPORT='#header-extra [data-action="project-export"]';
async function projectExport(page){await page.locator(PROJECT_EXPORT).click();await page.waitForSelector('.project-sheet [data-project-panel="export"]:visible');}
// Plan #116 E2 Task 2.1: one sheet with both panels – no section click, the More panel is visible with the sheet.
async function openProjectActions(page){await projectExport(page);await page.waitForSelector('.project-sheet [data-project-panel="project"]:visible');}
async function projectMutation(page,action){await openProjectActions(page);await page.locator('.project-sheet [data-project-action="'+action+'"]').click();}
async function closeProjectOptions(page){await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});}
// Project view (#24-UI Task 8): opening never activates, activating is its own step, the project actions carry one export
// entry and deleting stands apart. The export sheet closes by button, Escape and Back without leaving a history entry behind.
async function testProjectView(page,browser){
  const i18n=require(root+"/i18n.js"),dictionaries=i18n.dictionaries,v2de=i18n.v2de;
  const text=(lang,key)=>dictionaries[lang][key],literal=(lang,english)=>lang==="de"?v2de[english]:english;
  const posts=since=>requestLog.slice(since).filter(entry=>entry.path==="/api/tracking"&&entry.method==="POST").map(entry=>JSON.parse(entry.body));
  const sheet=page.locator("dialog.export-sheet[open]");
  const sheetGone=()=>page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
  const hash=()=>page.evaluate(()=>location.hash);
  const errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  const savedActive=tracking.active_project_id;
  // A fresh pair of entries (library, project) so history.length counts from a known place.
  const openProject=async id=>{await go(page,"projects",".project-list");await go(page,"projects/"+id,".map-panel");assert.strictEqual(await page.locator(".project-action-bar").count(),0,"project view: no action bar in the page");assert.strictEqual(await page.locator(PROJECT_EXPORT).count(),1,"project view: one header export");};
  const openExport=async lang=>{await projectExport(page);await sheet.waitFor();};
  const closeButton=lang=>sheet.getByRole("button",{name:text(lang,"ui.why_close"),exact:true});
  for(const lang of["en","de"]){
    await setLanguage(page,lang);
    for(const width of[320,1280]){
      const label=`${lang} ${width}`;
      tracking.active_project_id="p1";
      await page.setViewportSize({width,height:width===1280?900:780});
      console.log(`project view: ${label}`);
      await go(page,"measure","#view-title-action button");
      const projectRow=await page.locator("#view-title").innerText();
      // Opening an inactive project sends nothing; the hint says so.
      let since=requestLog.length;
      await openProject("p2");
      assert.strictEqual(posts(since).filter(post=>post.action==="select_project").length,0,label+": opening does not activate");
      const activation=page.locator(".project-activation");
      assert.strictEqual((await activation.locator("p").innerText()).trim(),text(lang,"project.inactive").replace("{name}",tracking.projects.find(p=>p.id===tracking.active_project_id).name),label+": hint under the activation");
      // The way back is the navigation: Measure still shows the active project.
      await clickRoot(page,"measure");
      await page.waitForSelector("#view-title-action button");
      assert.strictEqual(await page.locator("#view-title").innerText(),projectRow,label+": Measure keeps the active project");
      await openProject("p2");
      since=requestLog.length;
      assert.strictEqual(await activation.locator("button").count(),0,label+": the activation row holds no button");
      await page.locator("#shell-action-bar").getByRole("button",{name:literal(lang,"Activate for measurement"),exact:true}).click();
      await page.waitForSelector(".project-activation .notice.ok");
      assert.deepStrictEqual(posts(since).filter(post=>post.action==="select_project").map(post=>post.project_id),["p2"],label+": one activation");
      assert.strictEqual(await hash(),"#projects/p2",label+": activating stays in the project");
      const toMeasure=page.locator('.project-activation a.btn.secondary[href="/#measure"]');
      assert.strictEqual((await toMeasure.innerText()).trim(),text(lang,"ui.go_measure"),label+": link to Measure");
      assert.strictEqual((await page.locator(".project-activation .notice.ok").innerText()).trim(),literal(lang,"Active project for field recording"));
      assert.strictEqual(await page.locator("#shell-action-bar .btn").count(),0,label+": the active project has no primary action");
      assertLayout(await layoutAudit(page),label+": project view");
      await openProjectActions(page);
      assert.deepStrictEqual(await sheet.locator('[data-project-panel="project"] [data-project-action]').evaluateAll(nodes=>nodes.map(node=>node.dataset.projectAction)),["rename","archive","delete"],label+": project actions");
      const spacing=await page.evaluate(()=>{const last=document.querySelector('[data-project-action="archive"]').getBoundingClientRect(),button=document.querySelector('[data-project-action="delete"]'),rect=button.getBoundingClientRect();return{gap:rect.top-last.bottom,width:rect.width,height:rect.height};});
      assert(spacing.gap>=24,`${label}: delete is ${spacing.gap}px below archive`);assert(spacing.width>=48&&spacing.height>=48,label+": delete target");
      await sheet.locator('[data-project-action="delete"]').click();
      await page.waitForSelector("dialog.action-sheet[open] input[name=confirm]");
      assert.strictEqual((await page.locator("dialog[open] h2").innerText()).trim(),literal(lang,"Delete project"),label+": delete asks as before");
      await page.locator("dialog[open]").getByRole("button",{name:text(lang,"action.cancel"),exact:true}).click();
      await sheetGone();
      // The export sheet: three formats, GeoJSON through the export flow (#46), CSV and archive as direct download links,
      // no sideways overflow at 320 px.
      await openExport(lang);
      assert.strictEqual((await sheet.locator("h2:not(.kit-section-label)").innerText()).trim(),text(lang,"export.title").replace("{name}",tracking.projects.find(p=>p.id==="p2").name),label+": export names its project");
      assert.strictEqual((await sheet.locator(".export-share-hint").innerText()).trim(),text(lang,"ui.export_share_hint"));
      assert.deepStrictEqual(await sheet.locator("[data-export-format]").evaluateAll(nodes=>nodes.map(node=>node.dataset.exportFormat)),["geojson","csv","archive"],label+": formats");
      assert.strictEqual(await sheet.locator(".export-flow [data-export-action=start]").count(),1,label+": one explicit export start");
      assert.strictEqual(await sheet.locator(".export-flow").getAttribute("data-phase"),"idle",label+": the flow is idle");
      assert.strictEqual(await sheet.locator('a[href*="format="]').count(),0,label+": files start through the shared transfer owner");
      assert.strictEqual(await sheet.locator('[data-export-action="share"]').count(),0,label+": no share before an export");
      const targets=await sheet.locator("button:visible").evaluateAll(nodes=>nodes.map(node=>{const r=node.getBoundingClientRect();return[r.width,r.height];}));
      assert(targets.every(([w,hgt])=>w>=48&&hgt>=48),`${label}: export targets ${JSON.stringify(targets)}`);
      await assertSheetLayout(page,label+": export sheet");
      await closeButton(lang).click();
      await sheetGone();
      // Without a hook every way closes at once; the sheet entry is gone and one more Back leaves the project. A fresh page
      // (own context, same language and fixture) keeps history.length below Chromium's cap of 50 entries.
      const fresh=await browser.newPage({viewport:{width,height:width===1280?900:780}});
      try{
        await fresh.addInitScript(value=>localStorage.setItem("rtk-language",value),lang);
        await fresh.route("http://local.test/**",fixture);
        await fresh.goto("http://local.test/");
        await fresh.waitForSelector(".readiness-hero");
        const freshSheet=fresh.locator("dialog.export-sheet[open]");
        for(const way of["button","escape","back"]){
          await go(fresh,"projects",".project-list");
          await go(fresh,"projects/p1",PROJECT_EXPORT);
          const before=await fresh.evaluate(()=>history.length);
          await projectExport(fresh);
          await freshSheet.waitFor();
          if(way==="button")await freshSheet.getByRole("button",{name:text(lang,"ui.why_close"),exact:true}).click();
          else if(way==="escape")await fresh.keyboard.press("Escape");
          else await fresh.goBack();
          await fresh.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
          assert.strictEqual(await fresh.evaluate(()=>location.hash),"#projects/p1",`${label} ${way}: still in the project`);
          assert(before<49,`${label} ${way}: short history (${before})`);
          assert.strictEqual(await fresh.evaluate(()=>history.length),before+1,`${label} ${way}: one sheet entry, used up`);
          await fresh.goBack();
          await fresh.waitForFunction(()=>location.hash==="#projects");
          await fresh.waitForSelector(".project-list");
        }
      }finally{await fresh.close();}
    }
  }
  await setLanguage(page,"en");
  await page.setViewportSize({width:360,height:800});
  // Leaving the view closes the sheet without asking.
  await openProject("p1");
  await openExport("en");
  await page.evaluate(()=>{location.hash="device";});
  await page.waitForSelector(".device-overview");
  assert.strictEqual(await page.locator("dialog[open]").count(),0,"navigation closes the export sheet");
  // A navigation right after the sheet's own history.back() (before its popstate) is not undone.
  await openProject("p1");
  await openExport("en");
  await page.evaluate(()=>document.querySelector("dialog.export-sheet").addEventListener("close",()=>{location.hash="device";}));
  await closeButton("en").click();
  await page.waitForSelector(".device-overview");
  await page.waitForTimeout(500);
  assert.strictEqual(await hash(),"#device","the navigation in the back window stays");
  assert.strictEqual(await page.locator(".device-overview").count(),1,"the device overview stays");
  await page.goBack();
  await page.waitForFunction(()=>location.hash==="#projects/p1");
  // Existing sheets close by Back as before: the rename sheet sends nothing.
  await page.waitForSelector(PROJECT_EXPORT);
  let since=requestLog.length;
  await projectMutation(page,"rename");
  await page.waitForSelector("dialog[open] input[name=name]");
  await page.goBack();
  await sheetGone();
  assert.strictEqual(await hash(),"#projects/p1","Back closes the rename sheet in place");
  assert.strictEqual(posts(since).length,0,"a closed rename sheet sends nothing");
  // Sharing and downloading the GeoJSON file are cases of the export flow (#46, suite export).
  // A stakeout import link opens the import sheet above the project's stakeout tab (#113 A2) without an error.
  await page.evaluate(()=>{location.hash="projects/p1/import";});
  await page.waitForSelector("dialog.stakeout-import-sheet[open] .kit-drop");
  assert.strictEqual(await hash(),"#projects/p1/stakeout","the import link becomes the stakeout tab");
  assert.strictEqual(await page.locator("#app-main .notice.critical:visible").count(),0,"stakeout page without an error");
  await page.keyboard.press("Escape");await page.waitForSelector("dialog.stakeout-import-sheet[open]",{state:"detached"});
  assert.deepStrictEqual(errors,[],"no page errors");
  tracking.active_project_id=savedActive;
}
// Sheet history (#24-UI Task 8, R2 #21c): a sheet opened while the closed one's history.back() is on its way stays open,
// and a modal resolves only after its own back, so the navigation it starts is never undone.
async function testSheetHistory(page){
  const saved={fix:live.current_fix,accepted:live.current_quality.accepted,line:live.active_line,progress:live.measurement_progress};
  await page.setViewportSize({width:360,height:900});
  await page.evaluate(()=>RtkI18n.setLanguage("en"));
  live.current_fix=Object.assign({},live.current_fix,{qual:4,fix_status_text:"RTK_FIXED",correction_age_sec:1.2});
  live.current_quality.accepted=true;live.active_line=null;live.measurement_progress={active:false,collected:0,total:5};
  console.log("sheet history: object point -> measure sheet stays open");
  await go(page,"measure",".readiness-hero");
  await page.waitForFunction(()=>[...document.querySelectorAll(".field-actions > button")].some(node=>node.dataset.action==="object-point"&&!node.disabled),null,{timeout:8000});
  const post=holdNext((path,method)=>path==="/api/tracking"&&method==="POST");
  await page.locator('.field-actions [data-action="object-point"]').click();
  await page.locator('dialog.asset-sheet input[name="name"]').fill("History 1");
  await page.locator("dialog.asset-sheet").getByRole("button",{name:"Save point"}).click();
  await page.waitForSelector(".measurement-sheet",{state:"attached"});
  live.measurement_progress={active:true,collected:1,total:5};
  await post.arrived;
  await page.waitForTimeout(500);
  assert.strictEqual(await page.locator(".measurement-sheet[open]").count(),1,"object point -> measure sheet stays open");
  assert.strictEqual(await page.evaluate(()=>Boolean(history.state&&history.state.rtkSheet)),true,"the measure sheet owns a history entry");
  live.measurement_progress={active:false,collected:0,total:5};
  post.release();
  await page.waitForSelector(".measurement-sheet",{state:"detached"});
  await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet));
  assert.strictEqual(await page.evaluate(()=>location.hash),"#measure","the measurement ends on Measure");
  console.log("sheet history: a navigation right after a sheet's own history.back() stays");
  await page.locator('.field-actions [data-action="object-point"]').click();
  await page.waitForSelector("dialog.asset-sheet[open]");
  await page.evaluate(()=>document.querySelector("dialog.asset-sheet").addEventListener("close",()=>{location.hash="projects";}));
  await page.locator("dialog.asset-sheet").getByRole("button",{name:"Cancel"}).click();
  await page.waitForTimeout(800);
  assert.strictEqual(await page.evaluate(()=>location.hash),"#projects","the navigation in the back window stays");
  await page.waitForSelector(".project-list");
  await page.goBack();
  await page.waitForFunction(()=>location.hash==="#measure");
  console.log("sheet history: a modal's navigation is not undone");
  await go(page,"device/connections/edit","form.configuration-layout");
  await page.locator('input[name="wifi_ssid"]').fill("Unsaved network");
  await page.waitForFunction(()=>document.querySelector("form.configuration-layout").dataset.dirty==="true");
  await page.locator("#view-back").click();
  await page.waitForSelector("dialog[open]");
  await page.getByRole("button",{name:"Discard changes"}).click();
  await page.waitForTimeout(800);
  assert.strictEqual(await page.evaluate(()=>location.hash),"#device/connections","the guarded canonical parent navigation stays");
  await page.waitForSelector('[data-section="connections"] a[href="/#device/connections/edit/ntrip"]');
  // The modal resolved after its own back: Back returns to the form page itself, not to a left-over sheet entry.
  await page.goBack();
  await page.waitForFunction(()=>location.hash==="#device/connections/edit");
  await page.waitForSelector("form.configuration-layout");
  assert.strictEqual(await page.evaluate(()=>Boolean(history.state&&history.state.rtkSheet)),false,"no sheet entry left behind the modal");
  Object.assign(live,{current_fix:saved.fix,active_line:saved.line,measurement_progress:saved.progress});live.current_quality.accepted=saved.accepted;
}
// #112 A6 (mapping in acceptance/lib/field-fixture.js): the conditions disclosure of the field context column is closed below
// 900 px; these suites read its rows like the former always open card, so the harness opens it once per mount. The closed
// phone state itself is checked by the suite "field" (field.context-13px).
const openFieldConditions=page=>page.context().addInitScript(()=>{new MutationObserver(()=>{for(const node of document.querySelectorAll("[data-field-slot=context] details.conditions:not([data-harness-open])")){node.dataset.harnessOpen="";node.open=true;}}).observe(document,{childList:true,subtree:true});});
async function testCapacity(page){
  console.log("capacity: initial display");
  // #112 A6: the capacity is a disclosure of the context column, closed below 900 px (the former compact panel).
  const panel=page.locator("[data-field-capacity]"),capacityBox=page.locator("[data-field-slot=context] details.kit-disclosure").filter({has:panel}),summary=capacityBox.locator("summary");
  await page.setViewportSize({width:360,height:900});
  await page.waitForFunction(()=>document.querySelector(".capacity-count").textContent.includes("5,000"));
  assert.strictEqual(await capacityBox.evaluate(node=>node.open),false,"idle capacity disclosure is closed on the phone");
  assert((await summary.innerText()).includes("31 / 5,000"),"the subtitle names the count");
  assert(!(await summary.innerText()).includes("points available"),"the closed disclosure hides the remaining count");
  assert(await summary.isVisible());
  assert((await summary.boundingBox()).height<=120,"capacity summary height "+(await summary.boundingBox()).height);
  // The capacity follows the checklist (secondary information): it is reached by scrolling and must then
  // clear both the phone navigation and the action bar.
  await summary.scrollIntoViewIfNeeded();
  const box=await summary.boundingBox(),nav=await page.locator(".mobile-nav").boundingBox(),bar=await page.locator(".field-actions").boundingBox();
  const clear=(a,b)=>a.y+a.height<=b.y+0.5||b.y+b.height<=a.y+0.5||a.x+a.width<=b.x||b.x+b.width<=a.x;
  assert(clear(box,nav),"capacity must not sit under the phone navigation");
  assert(clear(box,bar),"capacity must not sit under the action bar");
  await summary.click();await page.waitForFunction(()=>document.querySelector("[data-field-capacity]").closest("details").open);
  console.log("capacity: warning thresholds");
  const capacityEntry=page.locator('.feedback-item[data-key="capacity"]');
  for(const [used,level] of [[4000,"notice"],[4500,"warning"],[4900,"critical"],[5000,"full"]]){
    live.capacity={used,limit:5000,remaining:5000-used,level,writable:true};
    await page.waitForFunction(value=>document.querySelector(".capacity-count").textContent.startsWith(value),used.toLocaleString("en-US"));
    if(used<4900){
      // Levels 1-2 are quiet on the measuring screen: the full panel carries the message, no entry appears.
      await page.waitForFunction(()=>!document.querySelector("[data-field-capacity] .capacity-message").hidden);
      await page.waitForTimeout(600);
      assert.strictEqual(await capacityEntry.count(),0,"a quiet threshold must not add a message on the measuring screen");
      assert((await panel.textContent()).includes(used===4000?"Recording capacity is running low":"Archive a project soon"));
    }else{
      await page.waitForSelector('#feedback-dock .feedback-item.critical[data-key="capacity"]');
      assert.strictEqual(await page.locator('#shell-capture .feedback-item[data-key="capacity"]').count(),0,"capacity notices use the flow host");
      assert.strictEqual(await capacityEntry.count(),1);
      await capacityEntry.locator("[data-feedback-dismiss]").click();
      assert.strictEqual(await capacityEntry.count(),0,"dismissing removes the entry");
    }
    await page.waitForTimeout(2200);
    assert.strictEqual(await capacityEntry.count(),0,"same threshold must not notify repeatedly");
  }
  console.log("capacity: archive workflow");
  live.active_line={id:"capacity-line",name:"Paused trip",state:"paused",pause_reason:"capacity_limit",vertex_count:2000,length_m:2000,auto_distance_m:1};
  tracking.active_line={...live.active_line};tracking.active_project_id="p1";
  tracking.projects[0].feature_count=3500;tracking.projects[1].feature_count=1500;
  tracking.capacity=live.capacity;
  await page.waitForFunction(()=>document.querySelector(".hero-state b").textContent.includes("Recording paused"));
  // #112 B1: a locked button carries its reason inside, so it is found by its action and its label is checked.
  const resume=page.locator('.field-actions [data-action="line-state"]');
  assert.strictEqual(await resume.locator(":scope>span:not(.kit-mark)").innerText(),"Resume");
  assert(await resume.isDisabled());
  const lockedPrefix=require(root+"/i18n.js").dictionaries.en["measure.locked"].split("{reason}")[0],resumeWhy=await resume.locator(".kit-reason").innerText();
  assert(resumeWhy.startsWith(lockedPrefix)&&resumeWhy.length>lockedPrefix.length,"the locked Resume names its reason: "+resumeWhy);
  assert((await panel.textContent()).includes("Your recorded points are saved"));
  await go(page,"projects/p1",".map-workspace");
  await openProjectActions(page);assert(await page.locator('.project-sheet [data-project-action="archive"]').isDisabled());
  assert(await page.locator('.project-sheet [data-project-action="delete"]').isDisabled());await closeProjectOptions(page);
  await go(page,"projects/p2",".map-workspace");
  await openProjectActions(page);assert(await page.locator('.project-sheet [data-project-action="archive"]').isEnabled());
  assert(await page.locator('.project-sheet [data-project-action="delete"]').isEnabled());await closeProjectOptions(page);
  await go(page,"measure",".readiness-hero");await page.evaluate(()=>{document.querySelector("[data-field-capacity]").closest("details").open=true;});
  // #112 B6: the hero's state form offers the same choice; this case keeps the capacity row's button.
  await page.locator("[data-field-capacity]").getByRole("button",{name:"Choose project to archive",exact:true}).click();
  await page.waitForSelector("dialog[open] select");
  assert.strictEqual(await page.locator('select[name="project_id"] option').count(),1);
  assert((await page.locator('select[name="project_id"]').innerText()).includes("1,500"));
  await page.getByRole("button",{name:"Archive project",exact:true}).click();
  await page.waitForFunction(()=>document.querySelector(".capacity-count").textContent.startsWith("3,500"));
  assert.strictEqual(live.active_line.state,"paused");
  assert.strictEqual(live.active_line.id,"capacity-line");
  assert(await resume.isEnabled());
  assert((await panel.textContent()).includes("Capacity is available again"));
  live.capacity={...live.capacity,writable:false};
  await page.waitForFunction(()=>document.querySelector(".hero-state b").textContent.includes("storage reserve"));
  assert(await resume.isDisabled());
  live.capacity={...live.capacity,writable:true};
  mockBoard.failLive=true;
  await page.waitForFunction(()=>document.querySelector(".capacity-remaining").textContent.includes("unavailable"));
  assert.strictEqual(await page.locator(".capacity-count").innerText(),"—");
  mockBoard.failLive=false;
  await page.waitForFunction(()=>document.querySelector(".capacity-count").textContent.startsWith("3,500"));
  await page.evaluate(()=>RtkI18n.setLanguage("de"));
  await page.waitForFunction(()=>document.querySelector("[data-field-capacity] h2").textContent===RtkI18n.v2de["Recording capacity"]);
  assert((await panel.textContent()).includes("3.500 / 5.000"));
  assert((await panel.textContent()).includes("1.500"));
  for(const width of [320,360,1280]){
    await page.setViewportSize({width,height:900});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`capacity overflow at ${width}`);
  }
  await page.setViewportSize({width:360,height:900});
  await page.screenshot({path:"/tmp/capacity-status-phone.png",fullPage:true});
}
// Effective NTRIP cause (#30, --feedback-only): header pill, card on the measuring screen, checklist row and measurement sheet.
async function testCorrectionsCause(page){
  const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en,deDict=i18n.dictionaries.de,v2de=i18n.v2de;
  const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(300);};
  const saved={fix:structuredClone(live.current_fix),accepted:live.current_quality.accepted,line:live.active_line,network:live.network,
    progress:structuredClone(live.measurement_progress),undo:live.undo_candidate,project:structuredClone(live.active_project)};
  const net=(state,config,code,extra)=>({ntrip_state:state,ntrip_config:config,last_ntrip_error_code:code,access_state:"connected",...extra});
  const ERROR=en["ntrip_error.timeout"];
  const CASES=[
    {key:"parked",id:"parked",mark:"×",short:"NTRIP stopped",action:"Check NTRIP settings",hash:"#device/connections/edit",network:net("backoff","ready","retries_exhausted"),
      text:"NTRIP stopped after repeated failures – it starts again when the caster settings change, the device restarts or Wi-Fi reconnects"},
    {key:"off",id:"switched_off",mark:"⊘",short:"NTRIP off",action:"Open NTRIP settings",hash:"#device/connections/edit",network:net("disabled","switched_off",null),
      text:"NTRIP switched off – no correction data via NTRIP"},
    {key:"incomplete",id:"incomplete",mark:"!",short:"NTRIP not set up",action:"Set up NTRIP",hash:"#device/connections/edit",network:net("disabled","incomplete",null),
      text:"NTRIP is on, but no caster with host and mountpoint is configured"},
    {key:"unavailable",id:"unavailable",mark:"!",short:"NTRIP inactive",action:"Open diagnostics",hash:"#device/diagnostics",network:net("disabled",null,null),
      text:en["ui.corrections_unavailable"],deText:deDict["ui.corrections_unavailable"]},
    {key:"waiting_wifi",id:"waiting_wifi",mark:"!",short:"NTRIP waits for Wi-Fi",action:"Check Wi-Fi",hash:"#device/connections/edit",network:net("waiting_wifi","ready",null),
      text:"Waiting for Wi-Fi before connecting to the caster"},
    {key:"auth",id:"auth_error",mark:"×",short:"NTRIP login refused",action:"Check NTRIP settings",hash:"#device/connections/edit",network:net("auth_error","ready","auth_error"),
      text:"The caster refuses the NTRIP user or password"},
    {key:"mount",id:"mount_error",mark:"×",short:"NTRIP mountpoint missing",action:"Check NTRIP settings",hash:"#device/connections/edit",network:net("mount_error","ready","mount_error"),
      text:"The caster does not offer this mountpoint"},
    {key:"failed",id:"connection_error",mark:"×",short:"NTRIP error",action:"Check NTRIP settings",hash:"#device/connections/edit",network:net("backoff","ready","timeout"),
      text:"Caster connection failed ("+ERROR+") – the device retries automatically"},
    {key:"reconnecting",id:"connection_error",mark:"!",short:"NTRIP reconnecting",action:"Check NTRIP settings",hash:"#device/connections/edit",network:net("connecting","ready","timeout"),
      text:"Connecting to the caster again after: "+ERROR}];
  const NONE=[["connecting without a code",net("connecting","ready",null)],["streaming",net("streaming","ready",null)],["streaming with an old code",net("streaming","ready","timeout")]];
  const ACTION_KEY={"Check NTRIP settings":"check_ntrip","Open NTRIP settings":"open_ntrip","Set up NTRIP":"setup","Open diagnostics":"diagnostics","Check Wi-Fi":"wifi"};
  const LINE={id:"l7",name:"Field route",state:"recording",recording_mode:"route",vertex_count:12,length_m:8.5,recording_sec:30};
  const clickBar=name=>clickMeasureAction(page,name);
  const view=()=>page.evaluate(()=>{const row=document.querySelector('[data-gate="corrections"]'),diag=row.querySelector('.condition-diagnostic'),pill=document.querySelector('#live-state'),start=document.querySelector('[data-action="start-line"]');return{text:diag.querySelector('span:last-child').textContent,mark:diag.querySelector('.kit-mark').dataset.state,markLabel:diag.querySelector('svg').getAttribute('aria-label'),small:pill.querySelector('.pill-value').textContent,title:pill.title,aria:pill.getAttribute('aria-label'),hero:document.querySelector('.readiness-hero').className,diag:diag.querySelector('span:last-child').textContent,start:start&&{text:start.innerText,disabled:start.disabled},quality:!!row.closest('.conditions')};});
  const expected=(c,lang)=>lang==="en"?{short:c.short,text:c.text,action:c.action}:{short:deDict["ui.cause_"+c.key+"_short"],
    text:c.deText||deDict["ui.cause_"+c.key+"_text"].replace("{error}",deDict["ntrip_error.timeout"]),action:deDict["ui.cause_action_"+ACTION_KEY[c.action]]};
  const check=async(c,lang)=>{
    live.network=c.network;live.link={...(live.link||{}),corrections:c.id==="switched_off"?"off":"ok"};await nextPoll();
    const want=expected(c,lang),got=await view();
    assert(got.quality,`${c.key} ${lang}: cause remains in the quality diagnostic`);
    assert.strictEqual(got.text,want.text,`${c.key} ${lang}: text`);
    assert.strictEqual(got.mark,c.mark==="×"?"fail":"warn",`${c.key} ${lang}: native state mark`);
    assert(got.markLabel,`${c.key} ${lang}: native symbol has localized state words`);
    // #110 (R-10 Q2): the visible line is fix + correction age; link word and cause live in title and accessible name.
    assert(/( s|—)$/.test(got.small)&&!got.small.includes(want.short),`${c.key} ${lang}: visible pill line "${got.small}"`);
    assert(got.aria.includes(lang==="en"?"Live":deDict["ui.link_live"]),`${c.key} ${lang}: link word in the pill name "${got.aria}"`);
    assert(got.title.includes(want.text)&&got.aria.includes(want.text),`${c.key} ${lang}: pill title and label carry the text`);
    assert.strictEqual(got.diag,want.text,`${c.key} ${lang}: checklist row`);
    assert(/\bready\b/.test(got.hero),`${c.key} ${lang}: the gate stays open ("${got.hero}")`);
    assert(got.start&&!got.start.disabled,`${c.key} ${lang}: the start action stays usable`);
    assert(got.quality,`${c.key} ${lang}: cause is owned by the quality card`);
  };
  try{
    await page.setViewportSize({width:360,height:800});
    await page.evaluate(()=>{localStorage.setItem("rtk-language","en");location.hash="status";});
    await page.reload();await page.waitForSelector(".readiness-hero");
    live.current_fix=Object.assign({},saved.fix,{qual:4,fix_status_text:"RTK_FIXED",stale:false,fix_seq:(saved.fix.fix_seq||0)+50});
    live.current_quality.accepted=true;setVerdict([]);live.active_line=null;
    live.measurement_progress={active:false,collected:0,total:5};delete live.tracking_startup;
    console.log("feedback: cause matrix #30");
    live.network=net("streaming","ready",null);await nextPoll();
    let idle=await view();
    assert(!idle.text.includes("NTRIP"),"streaming: no cause diagnostic");
    assert(!/NTRIP/.test(idle.aria),"streaming: no cause in the pill name "+idle.aria);
    assert.strictEqual((await view()).start.text,"Start line");
    for(const c of CASES)await check(c,"en");
    for(const [name,network] of NONE){live.network=network;await nextPoll();idle=await view();
      assert(!idle.text.includes("NTRIP"),name+": no cause diagnostic");
      assert(!/NTRIP/.test(idle.aria),name+": no cause in the pill name "+idle.aria);assert(/\bready\b/.test(idle.hero));}
    // A Wi-Fi error is a separate part of the waiting text.
    live.network=net("waiting_wifi","ready",null,{last_wifi_error:"access_point_not_found"});await nextPoll();
    assert.strictEqual((await view()).text,CASES[4].text+" · Hotspot not found");
    console.log("feedback: cause actions #30");
    for(const c of [CASES[1],CASES[3],CASES[4],CASES[0]]){
      await go(page,"measure",".readiness-hero");
      live.network=c.network;live.link={...(live.link||{}),corrections:c.id==="switched_off"?"off":"ok"};await nextPoll();
      // #112 B2: every cause, switched off included, goes through the gate card's "Why not?" disclosure; a corrections cause
      // opens the RTCM tab of the diagnostics (R-120 Q9).
      const why=".readiness-hero details.kit-disclosure",target=c.hash==="#device/diagnostics"?"#device/diagnostics/rtcm":c.hash;
      await page.locator(why+">summary").click();await page.waitForSelector(why+"[open]");assert.strictEqual(await page.locator("dialog[open]").count(),0,c.key+": Why opens in place");
      await page.locator(why).getByRole("button",{name:c.hash==="#device/diagnostics"?"Open diagnostics":en["field.why_connections"],exact:true}).click();
      await page.waitForFunction(hash=>location.hash===hash,target);
    }
    await go(page,"measure",".readiness-hero");
    console.log("feedback: cause while recording and paused #30");
    for(const state of ["recording","paused"]){
      live.active_line=Object.assign({},LINE,{state});live.network=CASES[0].network;await nextPoll();
      const got=await view();
      assert.strictEqual(got.text,CASES[0].text,state+": actual stopped cause visible");
      assert(got.aria.includes("NTRIP stopped"),state+": cause in the pill name "+got.aria);
    }
    live.active_line=null;
    console.log("feedback: cause in the measurement sheet #30");
    live.active_line=Object.assign({},LINE);live.network=CASES[1].network;mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};mockBoard.actionAnswers={};
    await nextPoll();
    mockBoard.actionAnswers.add_vertex={delay:12000,cancelable:true};
    await clickBar("Add line point");
    await page.locator(".measurement-sheet[open]").waitFor();
    await page.waitForFunction(()=>document.querySelector(".measurement-cause")&&!document.querySelector(".measurement-cause").hidden,null,{timeout:1500});
    await page.waitForTimeout(400);
    const liveBefore=await page.evaluate(()=>window.__liveFetches.length);
    const cause=()=>page.evaluate(()=>{const node=document.querySelector(".measurement-cause");return{hidden:node.hidden,text:node.textContent,afterState:node.compareDocumentPosition(document.querySelector("dialog.measuring-sheet .measurement-state"))===Node.DOCUMENT_POSITION_PRECEDING};});
    assert.deepStrictEqual(await cause(),{hidden:false,text:CASES[1].text,afterState:true},"sheet: switched off");
    for(const [name,network,text] of [["reactivated",net("connecting","ready",null),""],["login refused",CASES[5].network,CASES[5].text],["parked",CASES[0].network,CASES[0].text]]){
      live.network=network;const started=Date.now();
      await page.waitForFunction(text=>{const node=document.querySelector(".measurement-cause");return node.textContent===text&&node.hidden===!text;},text,{timeout:1500})
        .catch(async()=>assert.fail(`sheet ${name}: expected "${text}", got ${JSON.stringify(await cause())}`));
      assert(Date.now()-started<1500,`sheet ${name}: follows within one progress interval`);
      await page.waitForTimeout(500);
    }
    assert.strictEqual(await page.evaluate(()=>window.__liveFetches.length),liveBefore,"no /api/ui/live request while the measurement runs");
    await page.locator(".measurement-sheet").getByRole("button",{name:"Cancel measurement"}).click();
    await page.waitForFunction(()=>!document.querySelector(".measurement-sheet"),null,{timeout:4000});
    mockBoard.captureState=null;mockBoard.actionAnswers={};live.active_line=null;
    await page.evaluate(()=>{for(const button of document.querySelectorAll(".capture-strip [data-feedback-dismiss]"))button.click();});
    console.log("feedback: cause reactivation #30");
    await go(page,"measure",".readiness-hero");
    live.network=net("streaming","ready",null);await nextPoll();
    await page.evaluate(()=>{window.__causeLive=[];const node=document.getElementById("rtk-feedback-live");
      new MutationObserver(()=>window.__causeLive.push(node.textContent)).observe(node,{childList:true,characterData:true,subtree:true});});
    live.network=CASES[1].network;await nextPoll();await nextPoll();
    assert.deepStrictEqual(await page.evaluate(()=>window.__causeLive),[CASES[1].text],"the new cause is announced once, polls repeat nothing");
    live.network=net("connecting","ready",null);await nextPoll();
    idle=await view();
    assert(!idle.text.includes("NTRIP"),"reactivated: cause diagnostic gone");assert(!/NTRIP/.test(idle.aria),"reactivated: cause gone from the pill name "+idle.aria);
    live.network=net("streaming","ready",null);await nextPoll();
    assert.deepStrictEqual(await page.evaluate(()=>window.__causeLive),[CASES[1].text],"no announcement for a cause that went away");
    console.log("feedback: cause widths #30");
    for(const lang of ["en","de"]){
      live.network=CASES[0].network;
      await page.evaluate(value=>{localStorage["rtk-language"]=value;location.hash="status";},lang);
      await page.reload();await page.waitForSelector(".conditions",{state:"attached"});
      for(const width of [320,360,390,480,1280]){
        await page.setViewportSize({width,height:800});await page.waitForTimeout(150);
        const m=await page.evaluate(()=>{const card=document.querySelector(".conditions"),button=document.querySelector("#live-state"),bar=document.querySelector(".field-actions").getBoundingClientRect(),
          label=document.querySelector("#live-state b"),range=document.createRange();range.selectNodeContents(label);
          // The text bounds of the fix label against the pill's content edge (padding excluded) and the label's own overflow.
          const word=range.getBoundingClientRect(),box=card.getBoundingClientRect(),b=button.getBoundingClientRect(),inner=b.right-parseFloat(getComputedStyle(button).paddingRight)-parseFloat(getComputedStyle(button).borderRightWidth);
          return{overflow:document.documentElement.scrollWidth>innerWidth,cardOverflow:card.scrollWidth>card.clientWidth+1,right:box.right,innerWidth,buttonHeight:b.height,buttonRight:b.right,
            barTop:bar.top,barBottom:bar.bottom,innerHeight,wordWidth:word.width,wordRight:word.right,smallRight:inner,labelOverflow:label.scrollWidth>label.clientWidth};});
        const label=`${lang} ${width}`;
        assert(!m.overflow,label+": no horizontal page overflow");assert(!m.cardOverflow,label+": card content fits");
        assert(m.right<=m.innerWidth+0.5&&m.buttonRight<=m.innerWidth+0.5,label+": card and action inside the viewport");
        assert(m.buttonHeight>=47.5,label+": action height "+m.buttonHeight);
        assert(m.barTop>=0&&m.barBottom<=m.innerHeight+0.5,label+": action bar inside the viewport");
        assert(m.wordWidth>0&&m.wordRight<=m.smallRight+0.5&&!m.labelOverflow,label+": the fix label of the pill is not clipped (#110: the link word moved to title and aria-label) "+JSON.stringify(m));
        if(process.env.RTK_SHOT_DIR&&(width===320||width===1280))await page.screenshot({path:`${process.env.RTK_SHOT_DIR}/cause-${lang}-${width}.png`});
      }
      if(lang==="de")for(const c of CASES)await check(c,"de");
    }
  }finally{
    mockBoard.captureState=null;mockBoard.actionAnswers={};live.network=saved.network;if(saved.network===undefined)delete live.network;
    live.current_fix=saved.fix;live.current_quality.accepted=saved.accepted;clearVerdict();live.active_line=saved.line;live.measurement_progress=saved.progress;
    live.active_project=saved.project;if(saved.undo===undefined)delete live.undo_candidate;else live.undo_candidate=saved.undo;
    await page.setViewportSize({width:360,height:800});
    await page.evaluate(()=>{localStorage.setItem("rtk-language","en");location.hash="status";});
    await page.reload();await page.waitForSelector(".readiness-hero");
  }
}
// Why-not sheet (#21c Task 8, --feedback-only): step by step from the app link to the accuracy, cause marker, live updates, widths.
async function testWhyNot(page){
  const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en,deDict=i18n.dictionaries.de;
  const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(300);};
  const saved={fix:structuredClone(live.current_fix),quality:live.current_quality,accepted:live.current_quality.accepted,line:live.active_line,network:live.network,
    progress:structuredClone(live.measurement_progress),project:structuredClone(live.active_project),gst:live.gnss_accuracy,undo:live.undo_candidate};
  const net=(state,config,code)=>({ntrip_state:state,ntrip_config:config,last_ntrip_error_code:code,access_state:"ONLINE"});
  const shiftClock=ms=>page.evaluate(value=>{window.__rtkClockShift+=value;},ms);
  const setGate=(reasons,network)=>{
    live.current_fix=Object.assign({},saved.fix,{qual:1,fix_status_text:"GPS_FIX",stale:false,correction_age_sec:1.2,fix_seq:(live.current_fix.fix_seq||0)+50});
    live.current_quality=saved.quality;live.current_quality.accepted=reasons.length===0;setVerdict(reasons);
    live.gnss_accuracy={state:"receiving",attempts:0};live.network=network;
  };
  // #112 B2: "Why not?" is one disclosure on the gate card (W); the pill opens the same disclosure in place. The hero has no
  // button outside W's body, the bar has no Why button.
  const W=".readiness-hero details.kit-disclosure";
  const pill=()=>page.locator("#live-state");
  const whyEntry=async label=>{
    assert.strictEqual(await pill().count(),1,label+": one pill");assert(await pill().isVisible(),label+": the pill is visible");
    assert.strictEqual(await page.locator(".readiness-hero").count(),1,label+": the hero is there");
    assert.strictEqual(await page.locator(W).count(),1,label+": one Why disclosure on the gate card");
    assert(await page.locator(W+">summary").isVisible(),label+": its summary is visible");
    assert.strictEqual(await page.locator(".readiness-hero button").evaluateAll(nodes=>nodes.filter(node=>!node.closest(".kit-disclosure-body")).length),0,label+": no other button in the hero");
    const bar=await page.evaluate(()=>{const node=document.querySelector(".field-actions");return node&&[...node.querySelectorAll("button")].map(item=>item.textContent);});
    assert(bar&&bar.length>0,label+": the bar has its actions "+JSON.stringify(bar));
    assert(!bar.some(text=>text===en["shell.why"]||text===deDict["shell.why"]),label+": no Why button in the bar "+JSON.stringify(bar));
  };
  const sheet=page.locator(W);
  const steps=()=>page.evaluate(()=>[...document.querySelectorAll(".readiness-hero details.kit-disclosure .kit-steps li")].map((item,index)=>{const mark=item.querySelector(".kit-mark"),state=mark.dataset.state;return{step:["app","receiver","wifi","caster","corrections","accuracy"][index],state:state==="na"?"unknown":state,current:item.getAttribute("aria-current"),cause:!!item.querySelector("small:not([hidden])"),text:item.textContent,mark:state,markLabel:mark.querySelector("svg").getAttribute("aria-label")};}));
  const causeOf=async()=>(await steps()).filter(item=>item.current==="step").map(item=>item.step);
  const waitCause=(step,why)=>page.waitForFunction(step=>{const node=document.querySelector('.readiness-hero details.kit-disclosure .kit-steps li[aria-current="step"]');return node&&[...node.parentElement.children].indexOf(node)===["app","receiver","wifi","caster","corrections","accuracy"].indexOf(step);},step,{timeout:2500})
    .catch(async()=>assert.fail(`${why}: expected the cause at ${step}, got ${JSON.stringify(await steps())}`));
  const open=async()=>{await page.locator(W+">summary").click();await page.waitForSelector(W+"[open]");};
  const close=async()=>{await page.locator(W+">summary").click();await page.waitForSelector(W+"[open]",{state:"detached"});};
  try{
    await page.setViewportSize({width:360,height:800});
    await setLanguage(page,"en");
    live.active_line=null;live.measurement_progress={active:false,collected:0,total:5};delete live.tracking_startup;
    console.log("feedback: why-not disclosure #21c");
    // Projects before Measure, so the history check after the disclosure's jump has a known predecessor.
    await go(page,"projects",".project-list");
    await go(page,"measure",".readiness-hero");
    // Switched off NTRIP behind a rejected gate: the cause is the caster, the accuracy step fails as well.
    setGate(["rtk_fixed_required"],net("disabled","switched_off",null));await nextPoll();
    await whyEntry("blocked gate");
    await open();
    let list=await steps();
    assert.deepStrictEqual(list.map(item=>item.step),["app","receiver","wifi","caster","corrections","accuracy"],"six steps in order");
    assert.deepStrictEqual(list.map(item=>item.state),["ok","ok","ok","off","off","fail"],"states "+JSON.stringify(list));
    assert.deepStrictEqual(await causeOf(),["accuracy"],"only the first red step is the cause; off is neutral");
    assert(!list[3].cause&&list[5].cause,"only the first failing step carries Cause");
    assert.deepStrictEqual(list.map(item=>item.mark),["ok","ok","ok","off","off","fail"],"Kit marks");
    assert(list.every(item=>item.markLabel&&item.markLabel.length),"every SVG state cue is named");
    assert(list[3].text.includes(en["ui.cause_off_text"]),"caster text: "+list[3].text);
    assert(list[5].text.includes("RTK FIXED"),"accuracy text names the fix reason: "+list[5].text);
    assert.strictEqual(await sheet.getByRole("button",{name:en["field.why_connections"],exact:true}).count(),1,"connections destination remains available");
    assert.deepStrictEqual(await page.locator(W+">summary").evaluate(node=>[node.querySelector("b").textContent,node.querySelector("small").textContent]),[en["shell.why"],en["kit.cause"]+": "+en["ui.why_step_accuracy"]],"the summary names the cause's step, not its reason");
    assert.strictEqual(await page.locator("dialog[open]").count(),0,"no sheet");
    await sheet.getByRole("button",{name:en["field.why_connections"],exact:true}).click();
    await page.waitForFunction(()=>location.hash==="#device/connections/edit"&&!document.querySelector(".readiness-hero"),null,{timeout:3000});
    // The disclosure writes no history entry: Back returns to Measure (closed), a second Back to the page before it.
    await page.waitForSelector('form.configuration-layout');
    assert.strictEqual(await page.evaluate(()=>Boolean(history.state&&history.state.rtkSheet)),false,"the jump lands on an untagged entry");
    await page.goBack();await page.waitForFunction(()=>location.hash==="#measure");await page.waitForSelector(".readiness-hero");
    assert.strictEqual(await page.locator(W+"[open]").count(),0,"Back returns to Measure with Why closed");
    await page.goBack({timeout:5000}).catch(()=>null);
    await page.waitForFunction(()=>location.hash==="#projects",null,{timeout:3000})
      .catch(async()=>assert.fail("the second Back after the jump stays on "+await page.evaluate(()=>location.hash)+" (Why left a history entry)"));
    await page.waitForSelector(".project-list");
    // A live gate change moves the cause while the disclosure is open (every packet, no extra poll).
    await go(page,"measure",".readiness-hero");
    setGate(["hdop_too_high"],net("streaming","ready",null));await nextPoll();
    await whyEntry("hdop");
    await open();
    await waitCause("receiver","hdop");
    const reason=await page.locator('.condition[data-gate="satellites"] .condition-reason').first().textContent();
    list=await steps();
    assert(reason.length>0&&list[1].text.includes(reason),`receiver step carries the gate reason "${reason}": ${list[1].text}`);
    assert.deepStrictEqual(list.map(item=>item.state),["ok","fail","ok","ok","ok","ok"],"hdop states");
    assert.strictEqual(await sheet.getByRole("button",{name:en["field.why_connections"],exact:true}).count(),1,"explicit connection action does not disappear when cause moves");
    setGate(["corrections_too_old"],net("streaming","ready",null));
    await waitCause("corrections","corrections too old");
    setGate(["rtk_fixed_required"],net("streaming","ready",null));
    await waitCause("accuracy","fix");
    setGate([],net("streaming","ready",null));
    await page.waitForFunction(()=>[...document.querySelectorAll(".readiness-hero details.kit-disclosure .kit-steps li")].every(item=>item.querySelector(".kit-mark").dataset.state==="ok"),null,{timeout:2500})
      .catch(async()=>assert.fail("all steps ok with an open gate: "+JSON.stringify(await steps())));
    assert.deepStrictEqual(await causeOf(),[],"no cause when everything is fine");
    // #21d: without a correction age the corrections step is unknown, never the cause.
    live.current_fix=Object.assign({},live.current_fix,{correction_age_sec:null,fix_seq:(live.current_fix.fix_seq||0)+1});
    await page.waitForFunction(()=>document.querySelectorAll('.readiness-hero details.kit-disclosure .kit-steps li')[4].querySelector('.kit-mark').dataset.state==="na",null,{timeout:2500})
      .catch(async()=>assert.fail("unknown correction age: "+JSON.stringify(await steps())));
    assert.deepStrictEqual((await steps()).map(item=>item.state),["ok","ok","ok","ok","unknown","ok"],"unknown correction age states");
    assert.deepStrictEqual(await causeOf(),[],"an unknown correction age is no cause");
    live.current_fix=Object.assign({},live.current_fix,{correction_age_sec:1.2,fix_seq:(live.current_fix.fix_seq||0)+1});
    await close();
    // The disclosure follows the transport: lost within the ticker second, ok again with the first fresh answer.
    setGate(["hdop_too_high"],net("streaming","ready",null));await nextPoll();
    await whyEntry("hdop");
    await open();
    await waitCause("receiver","before the loss");
    const last=holdNext(path=>path==="/api/ui/live");await last.arrived;blockLive();const delivery=page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);last.release();await (await delivery).finished();await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    try{
      await shiftClock(11000);
      await waitCause("app","loss");
      list=await steps();
      assert.deepStrictEqual(list.map(item=>item.state),["fail","unknown","unknown","unknown","unknown","unknown"],"lost states "+JSON.stringify(list));
      assert(list[0].text.includes(en["ui.live_lost_title"].replace(" for {seconds} s","")),"app text: "+list[0].text);
      assert(list.slice(1).every(item=>item.text.includes(en["ui.why_no_data"])),"no data text");
      assert.deepStrictEqual(list.slice(1).map(item=>item.mark),["na","na","na","na","na"],"unknown native marks plus explicit question text");
    }finally{mockBoard.releaseLive();}
    await waitCause("receiver","after the loss");
    list=await steps();
    assert.strictEqual(list[0].state,"ok","app step ok again");
    await close();
    // A missing device verdict is a waiting state and the cause (r2-8).
    setGate([],net("streaming","ready",null));live.current_quality=null;await nextPoll();
    await whyEntry("missing verdict");
    await open();
    await page.waitForFunction(()=>document.querySelectorAll(".readiness-hero details.kit-disclosure .kit-steps li")[5].querySelector(".kit-mark").dataset.state==="warn");assert.deepStrictEqual(await causeOf(),[],"missing verdict remains waiting, never a fabricated red cause");
    list=await steps();
    assert.strictEqual(list[5].state,"warn");
    assert(list[5].text.includes(en["gate.no_verdict"]),"waiting text: "+list[5].text);
    await close();
    // Gate open: the same disclosure says all conditions are met; the page offers no Why button of its own.
    setGate([],net("streaming","ready",null));await nextPoll();
    await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("ready"),null,{timeout:2500});
    await whyEntry("open gate");
    assert.strictEqual(await page.locator(W+">summary b").textContent(),en["why.summary_ready"].replace("{count}","6"),"open gate: all conditions met");
    // The pill opens the same disclosure in place: no history entry, no dialog.
    const entries=await page.evaluate(()=>history.length);await pill().click();await page.waitForSelector(W+"[open]");
    assert.deepStrictEqual(await page.evaluate(()=>[location.hash,history.length,document.querySelectorAll("dialog[open]").length]),["#measure/why",entries,0],"the pill opens Why in place");
    await close();
    // German and the widths: no overflow, the content scrolls with the page on a short screen, the summary closes it.
    console.log("feedback: why-not disclosure widths #21c");
    setGate(["hdop_too_high","rtk_fixed_required"],net("disabled","switched_off",null));
    for(const lang of ["en","de"]){
      await setLanguage(page,lang);await nextPoll();
      const dict=lang==="en"?en:deDict;
      await whyEntry(lang+": switched-off corrections");
      for(const [width,height] of [[320,400],[360,800],[1280,800]]){
        await page.setViewportSize({width,height});await page.waitForTimeout(150);
        await open();
        const label=`${lang} ${width}x${height}`;
        assert.strictEqual(await page.locator(W+">summary b").textContent(),dict["shell.why"],label+": title");
        const m=await page.evaluate(()=>{const dialog=document.querySelector(".readiness-hero details.kit-disclosure"),box=dialog.getBoundingClientRect(),
          wide=[...dialog.querySelectorAll(".kit-steps li")].filter(item=>item.scrollWidth>item.clientWidth+1).length,
          buttons=[...dialog.querySelectorAll("button")].filter(node=>node.checkVisibility()).map(node=>node.getBoundingClientRect()).map(rect=>({h:rect.height,r:rect.right}));
          return{pageOverflow:document.documentElement.scrollWidth>innerWidth,dialogOverflow:dialog.scrollWidth>dialog.clientWidth+1,wide,left:box.left,right:box.right,bottom:box.bottom,top:box.top,innerWidth,innerHeight,
            buttons};});
        assert(!m.pageOverflow,label+": no horizontal page overflow");
        assert(!m.dialogOverflow&&m.wide===0,label+": the steps fit the disclosure");
        assert(m.left>=-0.5&&m.right<=m.innerWidth+0.5,label+": the disclosure is inside the viewport width "+JSON.stringify(m));
        assert(m.buttons.every(rect=>rect.h>=47.5),label+": targets are at least 48 px "+JSON.stringify(m.buttons));
        if(height===400)await require("./acceptance/lib/why-scroll").assertWhyScroll(page,label);
        if(process.env.RTK_SHOT_DIR&&(width===320||width===1280))await page.screenshot({path:`${process.env.RTK_SHOT_DIR}/why-${lang}-${width}.png`});
        await close();
      }
    }
  }finally{
    mockBoard.releaseLive();clearVerdict();
    live.current_quality=saved.quality;live.current_quality.accepted=saved.accepted;live.current_fix=saved.fix;live.gnss_accuracy=saved.gst;if(saved.gst===undefined)delete live.gnss_accuracy;
    live.network=saved.network;if(saved.network===undefined)delete live.network;live.active_line=saved.line;live.measurement_progress=saved.progress;live.active_project=saved.project;
    if(saved.undo===undefined)delete live.undo_candidate;else live.undo_candidate=saved.undo;
    await page.setViewportSize({width:360,height:800});
    await page.evaluate(()=>{localStorage.setItem("rtk-language","en");location.hash="status";});
    await page.reload();await page.waitForSelector(".readiness-hero");
  }
}
// Connected journey (#21c Task 9, --feedback-only): reliable measuring from a blocked gate to the result of a capture, EN/DE at 360 and 1280 px.
async function testJourney(page){
  const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en,deDict=i18n.dictionaries.de,v2de=i18n.v2de;
  const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(300);};
  const saved={fix:structuredClone(live.current_fix),quality:live.current_quality,accepted:live.current_quality.accepted,line:live.active_line,network:live.network,gst:live.gnss_accuracy,
    progress:structuredClone(live.measurement_progress),project:structuredClone(live.active_project),undo:live.undo_candidate,capacity:structuredClone(live.capacity),
    projects:structuredClone(tracking.projects),startup:live.tracking_startup};
  const shotDir=process.env.RTK_SHOT_DIR;if(shotDir)fs.mkdirSync(shotDir,{recursive:true});
  const shiftClock=ms=>page.evaluate(value=>{window.__rtkClockShift+=value;},ms);
  const net=(state,config,code)=>({ntrip_state:state,ntrip_config:config,last_ntrip_error_code:code,access_state:"ONLINE"});
  const setGate=(reasons,network,qual)=>{
    live.current_fix=Object.assign({},saved.fix,{qual,fix_status_text:qual===4?"RTK_FIXED":"GPS_FIX",stale:false,fix_seq:(live.current_fix.fix_seq||0)+50});
    live.current_quality=saved.quality;live.current_quality.accepted=reasons.length===0;setVerdict(reasons);
    live.gnss_accuracy={state:"receiving",attempts:0};live.network=network;
  };
  const setCapacity=used=>{live.capacity={used,limit:5000,remaining:5000-used,percent:Math.floor(used*100/5000),writable:true,
    level:used>=5000?"full":used>=4900?"critical":used>=4500?"warning":used>=4000?"notice":"ok"};};
  const resetCapture=()=>{mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};trackingPostLog.length=0;
    live.measurement_progress={active:false,collected:0,total:5};delete live.tracking_startup;live.active_line=null;
    live.active_project={id:"p1",name:"Project",line_count:1,point_count:31};projectRow().point_count=31;syncCandidate();};
  const STRIP="#shell-capture";
  // Announcement records: both regions are observed for the whole case; a step reads and resets them.
  const record=()=>page.evaluate(()=>{window.__jAnn=[];window.__jLive=[];const watch=(id,list)=>{const node=document.getElementById(id);
    new MutationObserver(()=>{if(node.textContent)window[list].push(node.textContent);}).observe(node,{childList:true,characterData:true,subtree:true});};
    watch("rtk-announcer","__jAnn");watch("rtk-feedback-live","__jLive");});
  const reset=()=>page.evaluate(()=>{window.__jAnn=[];window.__jLive=[];});
  const heard=()=>page.evaluate(()=>({hero:window.__jAnn.slice(),live:window.__jLive.slice()}));
  const waitHero=(cls,timeout=2500)=>page.waitForFunction(value=>document.querySelector(".readiness-hero").classList.contains(value),cls,{timeout});
  const item=()=>page.evaluate(selector=>__captureDOM.read(document.querySelector(selector+' .feedback-item[data-key="capture"]')),STRIP);
  const waitItem=(kind,text,label)=>page.waitForFunction(([selector,kind,text])=>{const node=document.querySelector(selector+' .feedback-item[data-key="capture"]');
    return Boolean(node)&&node.classList.contains(kind)&&__captureDOM.read(node).text===__captureDOM.expected(text);},[STRIP,kind,text],{timeout:8000})
    .catch(async()=>assert.fail(`${label}: capture entry ${kind} "${text}" expected, got ${JSON.stringify(await item())}`));
  const clickBar=name=>clickMeasureAction(page,name);
  const clickStrip=name=>page.evaluate(([selector,name])=>{const button=[...document.querySelectorAll(selector+" button")].find(node=>__captureDOM.label(node)===name);if(!button)throw new Error("strip button "+name+" missing");button.click();},[STRIP,name]);
  const settleFrames=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  // (6) Nothing covers the hero or the project row, the action bar stays in the view and above the navigation, the dock is empty on the measuring screen.
  const uncovered=async label=>{
    await page.evaluate(()=>scrollTo({top:0,behavior:"instant"}));await settleFrames();
    if(!uncovered.absenceChecked){
      // R-214: a measurement page without its action bar is a paint problem, not a pass.
      uncovered.absenceChecked=true;
      await page.evaluate(()=>{const bar=document.querySelector(".field-actions");window.__barPlace=[bar,bar.parentNode,bar.nextSibling];bar.remove();});
      const absent=await paintProblems(page,".readiness-hero");
      await page.evaluate(()=>{const [bar,parent,next]=window.__barPlace;parent.insertBefore(bar,next);delete window.__barPlace;});
      assert.deepStrictEqual(absent,["missing .field-actions on the measurement page"],`${label}: a missing bar fails`);
    }
    for(const selector of [".readiness-hero","#view-title"])assert.deepStrictEqual(await paintProblems(page,selector),[],`${label}: ${selector}`);
    if(await page.locator('#shell-bottom[data-placement="flow"]').count())await page.locator("#shell-bottom").evaluate(node=>node.scrollIntoView({block:"end",behavior:"instant"}));
    const bar=await page.evaluate(()=>{const r=document.querySelector(".field-actions").getBoundingClientRect(),nav=document.querySelector(".mobile-nav"),
      navTop=getComputedStyle(nav).display!=="none"?nav.getBoundingClientRect().top:innerHeight;return{top:r.top,bottom:r.bottom,navTop,innerHeight,left:r.left,right:r.right,innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,
        dock:document.querySelectorAll("#feedback-dock .feedback-item").length};});
    assert(bar.top>=0&&bar.bottom<=bar.innerHeight+0.5&&bar.bottom<=bar.navTop+0.5,`${label}: action bar in the view and above the navigation ${JSON.stringify(bar)}`);
    assert(bar.left>=0&&bar.right<=bar.innerWidth+0.5&&!bar.overflow,`${label}: no horizontal overflow ${JSON.stringify(bar)}`);
    assert.strictEqual(bar.dock,0,`${label}: the dock stays empty on the measuring screen`);
  };
  const heroNote=async(label,max)=>{const got=await heard();assert(got.hero.length<=max,`${label}: at most ${max} hero announcement(s), got ${JSON.stringify(got.hero)}`);return got;};
  // Per message exactly one text in the feedback region (the region is reset before the triggering action).
  const liveOnce=async(text,label)=>{const got=await heard();assert.strictEqual(got.live.filter(value=>value===text||value.startsWith(text+". ")).length,1,`${label}: "${text}" announced once, got ${JSON.stringify(got.live)}`);};
  const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
  try{
    for(const lang of ["en","de"])for(const size of [{width:360,height:800},{width:1280,height:800}]){
      const label=`${lang} ${size.width}`,dict=lang==="de"?deDict:en,vt=text=>lang==="de"?v2de[text]:text;
      console.log("feedback: journey "+label);
      // Mobile warning situation: 82 % of the capacity is used (quiet on the measuring screen).
      setCapacity(4100);resetCapture();setGate(["rtk_fixed_required"],net("disabled","switched_off",null),1);
      await page.setViewportSize(size);
      await setLanguage(page,lang);
      await page.waitForSelector('.field-actions [data-action="object-point"][disabled] .kit-reason:not([hidden])');
      await record();
      // 1. Device reachable, gate blocked: server reason in the hero, the locked button names the same cause, help card with cause, pill token, nothing above hero or project row.
      await waitHero("blocked");
      assert.strictEqual(await page.locator(".field-reason").innerText(),fill(dict["gate.rtk_fixed_required"],{fix:"GPS FIX"}),`${label}: the hero names the server reason`);
      const card=await page.evaluate(()=>{const c=document.querySelector('[data-gate="corrections"] .condition-diagnostic');return{text:c.querySelector("span:last-child").textContent,locked:document.querySelector('.field-actions [data-action="object-point"] .kit-reason').textContent,pill:document.querySelector("#live-state").getAttribute("aria-label")};});
      assert.strictEqual(card.text,dict["ui.cause_off_text"],`${label}: card cause`);
      assert.strictEqual(card.locked,fill(dict["measure.locked"],{reason:dict["ui.gate_row_fix"]}),`${label}: the locked point button names the hero's cause`);
      // #110 (R-10 Q2): the cause lives in the pill's accessible name, not in the visible line.
      assert(card.pill.includes(dict["ui.cause_off_text"]),`${label}: pill names the cause ${card.pill}`);
      assert.strictEqual(await page.locator(".capture-strip .feedback-item").count(),0,`${label}: no entry in the strip`);
      assert.strictEqual(await page.locator('.feedback-item[data-key="capacity"]').count(),0,`${label}: capacity warning is quiet on the measuring screen`);
      await uncovered(label+" 1 blocked");
      if(shotDir)await page.screenshot({path:`${shotDir}/journey-${lang}-${size.width}-1-blocked.png`});
      await page.waitForTimeout(2500);await reset();await page.waitForTimeout(1500);
      await heroNote(label+" 1 settled",0);
      // 2. Ready: the card hides, exactly one hero announcement.
      await reset();
      setGate([],net("streaming","ready",null),4);
      await nextPoll();await waitHero("ready");
      await page.waitForFunction(()=>{const button=document.querySelector('.field-actions [data-action="object-point"]');return button&&!button.disabled&&button.querySelector(".kit-reason").hidden;},null,{timeout:2500});
      await page.waitForTimeout(2500);
      assert.strictEqual((await heroNote(label+" 2 ready",1)).hero.length,1,`${label}: exactly one hero announcement for the new state`);
      await uncovered(label+" 2 ready");
      // 3. Connection lost: stale-critical, actions locked, strip empty.
      await reset();
      blockLive();
      try{
        await shiftClock(11000);
        await waitHero("stale-critical");
        const bar=await page.evaluate(()=>[...document.querySelectorAll(".field-actions button")].map(b=>b.disabled));
        assert(bar.length>0&&bar.every(Boolean),`${label}: every action is disabled ${JSON.stringify(bar)}`);
        assert.strictEqual(await page.locator(".capture-strip .feedback-item").count(),0,`${label}: strip stays empty`);
        await uncovered(label+" 3 lost");
        await page.waitForTimeout(1500);
        await heroNote(label+" 3 lost",1);
      }finally{mockBoard.releaseLive();}
      // 4. Recovery: ready again within a tick.
      await reset();
      await waitHero("ready",2500);
      await page.waitForFunction(()=>[...document.querySelectorAll(".field-actions > button")].some(b=>!b.disabled),null,{timeout:2500});
      await page.waitForTimeout(2000);
      await heroNote(label+" 4 recovered",1);
      await uncovered(label+" 4 recovered");
      // 5. Capture and result.
      const assetFlow=async()=>{await clickBar(vt("Object point"));await page.locator("dialog.asset-sheet").waitFor();
        await page.locator('dialog.asset-sheet input[name="name"]').fill("Valve 21c");
        await page.locator("dialog.asset-sheet").getByRole("button",{name:vt("Save point")}).click();};
      const savedText=vt("Object point saved")+" · Valve 21c",undoLabel=dict["ui.undo_point"],undoOf=entry=>entry&&entry.actions.find(action=>action.text===undoLabel);
      await reset();
      mockBoard.actionAnswers.add_asset={delay:1500};
      await assetFlow();
      await waitItem("running",dict["ui.capture_saving_asset"],label+" 5a");
      // The measurement sheet stays open over the page while the point is saved (#24-UI Task 8, R2: the closing asset
      // sheet's history.back() no longer closes it); the page is checked again once the result is in.
      assert.strictEqual(await page.locator("dialog.measurement-sheet[open]").count(),1,label+" 5a running: measurement sheet open");
      await waitItem("ok",savedText,label+" 5a");
      await page.waitForSelector("dialog.measurement-sheet",{state:"detached"});
      assert(undoOf(await item())&&!undoOf(await item()).disabled,`${label}: Undo offered`);
      await liveOnce(savedText,label+" 5a");
      await uncovered(label+" 5a saved");
      // Undo within 6 s: one POST with expect.
      const target=serverUndoCandidate().label;
      trackingPostLog.length=0;await reset();
      await clickStrip(undoLabel);
      const removedText=fill(vt("{label} removed"),{label:target});
      await waitItem("ok",removedText,label+" 5b");
      await page.waitForTimeout(400);
      assert.deepStrictEqual(trackingPostLog.map(post=>post.action),["undo"],`${label}: exactly one undo POST`);
      assert(trackingPostLog[0].expect&&trackingPostLog[0].expect.feature_id,`${label}: the undo carries the expected point ${JSON.stringify(trackingPostLog[0])}`);
      await liveOnce(removedText,label+" 5b");
      await uncovered(label+" 5b removed");
      // Refusal with reasons: critical, stays.
      await reset();
      mockBoard.actionAnswers.add_asset={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["gst_required"]}};
      await assetFlow();
      await waitItem("critical",vt("Measurement could not be completed."),label+" 5c");
      assert.deepStrictEqual((await item()).detail,dict["quality.gst_required"],`${label}: refusal reasons`);
      const refusal=page.locator("dialog.measurement-sheet[open]");
      assert(await refusal.locator(".measuring-failure").isVisible(),label+": terminal refusal stays in its sheet");
      assert((await refusal.locator(".measuring-failure").innerText()).includes(dict["quality.gst_required"]),label+": sheet retains the refusal reason");
      await refusal.getByRole("button",{name:dict["ui.why_close"],exact:true}).click();
      await refusal.waitFor({state:"detached"});
      await uncovered(label+" 5c refused");
      await page.waitForTimeout(2500);
      assert.strictEqual((await item()).kind,"critical",`${label}: the refusal stays`);
      await liveOnce(vt("Measurement could not be completed."),label+" 5c");
      // Lost answer, mutation applied: checking, then confirmed with Undo.
      await reset();
      mockBoard.actionAnswers.add_asset={apply:true,abort:true};
      mockBoard.checkAnswers=[{delay:1500}];
      await assetFlow();
      await waitItem("running",dict["ui.capture_checking"],label+" 5d");
      await uncovered(label+" 5d checking");
      await waitItem("ok",dict["ui.capture_confirmed"]+" · Valve 21c",label+" 5d");
      assert(undoOf(await item())&&!undoOf(await item()).disabled,`${label}: confirmed result offers Undo`);
      await liveOnce(dict["ui.capture_confirmed"]+" · Valve 21c",label+" 5d");
      await uncovered(label+" 5d confirmed");
      // Lost answer, nothing stored, a foreign point: unclear, no Undo.
      await reset();
      mockBoard.actionAnswers.add_asset={apply:false,abort:true,delay:800};
      await assetFlow();
      addForeignPoint("B1");
      await waitItem("warn",dict["ui.capture_unclear"],label+" 5e");
      assert(!undoOf(await item()),`${label}: no Undo for an unclear result`);
      await liveOnce(dict["ui.capture_unclear"],label+" 5e");
      await uncovered(label+" 5e unclear");
      if(shotDir)await page.screenshot({path:`${shotDir}/journey-${lang}-${size.width}-5-unclear.png`});
      // 7. Over the whole journey the hero never spoke twice for one state change (checked per step above); the dock stayed empty.
      await page.evaluate(()=>{for(const button of document.querySelectorAll(".capture-strip [data-feedback-dismiss]"))button.click();});
    }
  }finally{
    mockBoard.releaseLive();mockBoard.releasePolls();mockBoard.captureState=null;mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];
    live.network=saved.network;if(saved.network===undefined)delete live.network;live.gnss_accuracy=saved.gst;if(saved.gst===undefined)delete live.gnss_accuracy;
    live.current_fix=saved.fix;live.current_quality=saved.quality;live.current_quality.accepted=saved.accepted;clearVerdict();live.active_line=saved.line;live.measurement_progress=saved.progress;
    live.active_project=saved.project;live.capacity=saved.capacity;tracking.projects=saved.projects;
    if(saved.undo===undefined)delete live.undo_candidate;else live.undo_candidate=saved.undo;
    if(saved.startup===undefined)delete live.tracking_startup;else live.tracking_startup=saved.startup;
    await page.setViewportSize({width:360,height:800});
    await setLanguage(page,"en");
  }
}
// Storage reserve: gate, status row, capacity panel and device summary share one 20 % rule (#17).
async function testStorageReserve(page){
  const board=status.board,original=board.fs_free_bytes;
  await page.evaluate(()=>{localStorage.setItem("rtk-language","en");});
  try{
    for(const [free,low] of [[150000,true],[250000,false],[600000,false]]){
      board.fs_free_bytes=free;
      await page.reload();
      await page.waitForSelector(".readiness-hero");
      await page.waitForFunction(()=>document.querySelector("[data-field-capacity] .context-row")?.querySelector("b").textContent!=="—");
      assert((await page.locator("[data-field-capacity] .context-row").textContent()).includes((free/1048576).toFixed(1)),`status shows free storage at ${free}`);
      const reserve=await page.locator("[data-field-capacity] .capacity-message").textContent();
      assert.strictEqual(reserve.includes("Device storage reserve reached"),low,`status storage reserve at ${free}`);
      if(low){
        assert.strictEqual(await page.locator(".hero-state b").innerText(),"Device storage reserve reached",`storage reserve judgment at ${free}`);
        assert.strictEqual(await page.locator(".hero-state").getAttribute("data-state"),"critical",`storage reserve state at ${free}`);
      }
      await go(page,"device",'.device-page[data-ready="true"]');
      // #118: the storage row says the reserve in words (no state by colour alone).
      const storage=page.locator('[data-section="status"] .data-row').filter({hasText:"MB free"});
      await page.waitForFunction(()=>!/Last: /.test(document.querySelector('[data-section="status"]').innerText));
      assert.strictEqual((await storage.innerText()).includes(require(root+"/i18n.js").dictionaries.en["stakeout.error.storage_reserve"]),low,`device storage reserve at ${free}`);
      assert((await storage.innerText()).includes((free/1048576).toFixed(1)),`device shows free storage at ${free}`);
      await page.evaluate(()=>{location.hash="status";});
    }
  }finally{board.fs_free_bytes=original;}
}
// Accessibility audits (#17); Tasks 6 and 8 reuse them. SVG content is out of scope here.
// Visible HTML targets below 48 px: [selector, text, width, height].

// WCAG contrast of visible text against the first opaque ancestor background (opacity folded in).


// The sign-in page (ui.sign_in_page('Rover <7>')) in its own page, served from disk with a rejecting /api/session.
async function openLoginPage(browser,{lang="en",theme=null,scheme="light",viewport={width:390,height:800}}={}){
  const loginHtml=require("child_process").execFileSync("python3",["-c","import ui,sys;sys.stdout.write(ui.sign_in_page('Rover <7>'))"],{cwd:root,encoding:"utf8"});
  const login=await browser.newPage({viewport}),errors=[];
  login.on("pageerror",error=>errors.push(error.message));
  await login.addInitScript(([language,name])=>{localStorage.setItem("rtk-language",language);if(name)localStorage.setItem("rtk-theme",name);},[lang,theme]);
  await login.emulateMedia({colorScheme:scheme});
  await login.route("http://login.test/**",route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==="/")return route.fulfill({contentType:"text/html",body:loginHtml});
    if(path==="/api/session")return route.fulfill({status:401,contentType:"text/plain",body:"Sign-in failed"});
    if(["/app.js","/i18n.js","/app.css"].includes(path))return route.fulfill({contentType:path.endsWith(".js")?"application/javascript":"text/css",body:fs.readFileSync(root+path,"utf8")});
    return route.fulfill({status:404,body:""});
  });
  await login.goto("http://login.test/");
  await login.waitForSelector("#v2-login-form");
  return {login,errors};
}
// Elements that show no outline of at least 2 px after Tab, for `count` presses from the page top.

// Map hit areas (#17): screen geometry of every point (shape centre) and every line (hit polyline in screen pixels).
async function mapGeometry(page){
  return page.evaluate(()=>{
    const view=document.querySelector("svg.survey-map").getBoundingClientRect();
    const points=[...document.querySelectorAll(".map-point")].map(node=>{const rect=node.querySelector(".map-shape").getBoundingClientRect();return {label:node.getAttribute("aria-label"),x:rect.x+rect.width/2,y:rect.y+rect.height/2};});
    const lines=[...document.querySelectorAll(".map-line")].map(node=>{
      const poly=node.querySelector("polyline.map-hit"),matrix=poly.getScreenCTM(),vertices=[];
      for(let index=0;index<poly.points.numberOfItems;index++){const item=poly.points.getItem(index),mapped=new DOMPoint(item.x,item.y).matrixTransform(matrix);vertices.push([mapped.x,mapped.y]);}
      return {label:node.getAttribute("aria-label"),vertices};
    });
    // The retained Stakeout action deliberately overlays the map; hit tests sample the exposed geometry.
    const overlays=[...document.querySelectorAll(".map-canvas>.map-stakeout")].filter(node=>node.checkVisibility()).map(node=>{const rect=node.getBoundingClientRect();return{x:rect.x,y:rect.y,width:rect.width,height:rect.height};});
    return {points,lines,overlays,view:{x:view.x,y:view.y,width:view.width,height:view.height},viewport:{width:innerWidth,height:innerHeight}};
  });
}
// Topmost map target (point or line aria-label) at a screen position; "other" for anything else, null outside the page.
const mapTargetAt=(page,x,y)=>page.evaluate(([px,py])=>{
  const element=document.elementFromPoint(px,py);
  if(!element)return null;
  const target=element.closest(".map-point,.map-line");
  return target?target.getAttribute("aria-label"):(element.closest(".map-position")?"position":"other:"+element.tagName+"."+element.className.toString());
},[x,y]);
// Every visible point hits itself in the centre and ±20 px away from the other points; every line hits itself
// on and ±20 px beside a stretch that is 48 px away from every point.
async function auditMapHits(page,context){
  const geometry=await mapGeometry(page),margin=4,inside=(x,y)=>x>=geometry.view.x+margin&&y>=geometry.view.y+margin&&x<=geometry.view.x+geometry.view.width-margin&&y<=geometry.view.y+geometry.view.height-margin&&x>=0&&y>=0&&x<=geometry.viewport.width&&y<=geometry.viewport.height&&geometry.overlays.every(rect=>x<rect.x-margin||x>rect.x+rect.width+margin||y<rect.y-margin||y>rect.y+rect.height+margin);
  const visible=geometry.points.filter(point=>inside(point.x,point.y));
  assert(visible.length>=1,`${context}: no map point visible`);
  for(const point of visible){
    const others=geometry.points.filter(other=>other!==point),probes=[[0,0],[20,0],[-20,0],[0,20],[0,-20]].filter(([dx,dy])=>(dx===0&&dy===0)||others.every(other=>Math.hypot(point.x+dx-other.x,point.y+dy-other.y)>=48));
    for(const [dx,dy] of probes){
      if(!inside(point.x+dx,point.y+dy))continue;
      assert.strictEqual(await mapTargetAt(page,point.x+dx,point.y+dy),point.label,`${context}: point "${point.label}" probe ${dx},${dy}`);
    }
  }
  for(const line of geometry.lines){
    let site=null;
    for(let index=0;index+1<line.vertices.length&&!site;index++){
      const [x1,y1]=line.vertices[index],[x2,y2]=line.vertices[index+1],length=Math.hypot(x2-x1,y2-y1),nx=-(y2-y1)/length,ny=(x2-x1)/length;
      for(let step=0;step<=length&&!site;step+=4){
        const x=x1+(x2-x1)*step/length,y=y1+(y2-y1)*step/length,spots=[[x,y],[x+nx*20,y+ny*20],[x-nx*20,y-ny*20]];
        if(spots.every(([sx,sy])=>inside(sx,sy)&&geometry.points.every(point=>Math.hypot(sx-point.x,sy-point.y)>=48)))site=spots;
      }
    }
    assert(site,`${context}: no probe site on line "${line.label}"`);
    for(const [sx,sy] of site)assert.strictEqual(await mapTargetAt(page,sx,sy),line.label,`${context}: line "${line.label}" at ${Math.round(sx)},${Math.round(sy)}`);
  }
  return geometry;
}
const intersects=(a,b)=>a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
// Nothing paints over an element (#45): the corners and the middle of its visible part, clipped by the phone navigation and the
// action bar, hit the element or one of its descendants. Returns the problems; an empty list means free.
const paintProblems=(page,selector)=>page.evaluate(selector=>{
  const node=document.querySelector(selector);
  if(!node||!node.checkVisibility())return["missing "+selector];
  // R-214: the measurement page (its readiness hero) always has its action bar; elsewhere the bar is optional.
  const nav=document.querySelector(".mobile-nav"),bar=document.querySelector(".field-actions"),r=node.getBoundingClientRect();
  if(!bar&&document.querySelector(".readiness-hero"))return["missing .field-actions on the measurement page"];
  const navTop=nav&&nav!==node&&getComputedStyle(nav).display!=="none"?nav.getBoundingClientRect().top:innerHeight;
  const barTop=bar&&bar.getBoundingClientRect().top>r.top?bar.getBoundingClientRect().top:innerHeight;
  const x0=Math.max(r.left,0),x1=Math.min(r.right,innerWidth),y0=Math.max(r.top,0),y1=Math.min(r.bottom,navTop,barTop);
  if(x1<=x0||y1<=y0)return["not in view "+selector];
  const inset=Math.min(12,(x1-x0)/4,(y1-y0)/4),problems=[];
  for(const [fx,fy] of [[0,0],[1,0],[0,1],[1,1],[.5,.5]]){
    const x=fx===.5?(x0+x1)/2:fx?x1-inset:x0+inset,y=fy===.5?(y0+y1)/2:fy?y1-inset:y0+inset,hit=document.elementFromPoint(x,y);
    if(!hit||!node.contains(hit))problems.push(selector+" at "+Math.round(x)+","+Math.round(y)+" is covered by "+(hit?hit.tagName.toLowerCase()+"."+hit.className:"nothing"));
  }
  return problems;
},selector);
// Shell sign-out (#110): the pill is on every page and keeps its whole word; exactly one visible sign-out: the sidebar
// foot from 900 x 500, below only the bridge row at the end of #device; 48 px target; header and page without overflow.
async function assertShellSignOut(page,label){
  const found=await page.evaluate(()=>{
    const header=document.querySelector(".app-header"),pill=document.querySelector("#live-state"),word=pill.querySelector("b"),
      visible=[...document.querySelectorAll("#sign-out,[data-shell-signout]")].filter(node=>node.checkVisibility()),b=pill.getBoundingClientRect(),
      h=document.querySelector("#view-title").getBoundingClientRect(),overlaps=(a,c)=>a.left<c.right-.5&&c.left<a.right-.5&&a.top<c.bottom-.5&&c.top<a.bottom-.5,
      wide=innerWidth>=900&&innerHeight>=500,device=Boolean(document.querySelector(".device-page"));
    return{signOut:visible.map(node=>node.id||"bridge"),expected:wide?["sign-out"]:device?["bridge"]:[],targets:visible.map(node=>{const r=node.getBoundingClientRect();return Math.min(r.width,r.height);}),
      pill:pill.checkVisibility(),pillHeight:b.height,left:b.left,right:b.right,viewport:innerWidth,headerFits:header.scrollWidth<=header.clientWidth,
      pageFits:document.documentElement.scrollWidth<=innerWidth,wordFits:word.scrollWidth<=word.clientWidth,word:word.textContent.trim(),titleOverlap:overlaps(b,h)};});
  assert.deepStrictEqual(found.signOut,found.expected,`one visible sign-out ${label}`);
  assert(found.targets.every(size=>size>=47.5),`sign-out target ${label}: ${found.targets}`);
  assert(found.pill&&found.pillHeight>=47.5,`status pill ${label}`);
  assert(found.left>=0&&found.right<=found.viewport+.5,`pill inside viewport ${label}`);
  assert(found.headerFits&&found.pageFits&&!found.titleOverlap,`header fits ${label}: ${JSON.stringify(found)}`);
  assert(found.word.length>0&&found.wordFits,`live pill keeps its word ${label}: ${JSON.stringify(found)}`);
}
// The visible sign-out control: the sidebar button from 900 x 500, else the Device bridge row.
async function signOutControl(page){
  const sidebar=page.locator("#sign-out");
  return await sidebar.isVisible()?sidebar:page.locator("[data-shell-signout]");
}
async function clickMeasureAction(page,name){
  const labels={"Object point":"object-point","Measure point":"object-point","Start line":"start-line","Add line point":"add-vertex","Pause":"line-state","Resume":"line-state","Finish line":"finish-line","Undo last point":"undo-last","Choose project":"choose-project"},dictionary=require(root+"/i18n.js"),id=Object.keys(labels).find(label=>name===label||name===dictionary.v2de[label]);
  const action=id?labels[id]:name===dictionary.dictionaries.de["measure.point"]?"object-point":null;
  // #112 B3: Undo moved from the bar to the last point card.
  const button=action==="undo-last"?page.locator("[data-field-last] button[data-feedback-write]"):action?page.locator('.field-actions [data-action="'+action+'"]'):page.locator(".field-actions").getByRole("button",{name,exact:true});
  await button.scrollIntoViewIfNeeded();
  // A physical attempt on a disabled action must not wait until the lock is released.
  await button.click({force:await button.isDisabled()});
}

async function clickRoot(page,area){
  const nav=page.locator(page.viewportSize().width>=900?"#desktop-nav":"#mobile-nav");
  while(!await nav.isVisible()){
    const previous=await page.evaluate(()=>({hash:location.hash,parent:document.querySelector("#view-back").getAttribute("href")}));
    await page.locator("#view-back").click();
    await page.waitForFunction(previous=>location.hash!==previous.hash&&(!document.querySelector("#mobile-nav").hidden||document.querySelector("#view-back").getAttribute("href")!==previous.parent),previous);
  }
  await nav.locator('a[data-route="'+area+'"]').click();
}
async function discardFieldDraft(page){await page.evaluate(()=>window.__rtkFieldSetupTest?.guard()?.discard());}
async function invokeFieldRules(page,name){await page.evaluate(name=>{const fn=window.__rtkFieldSetupTest?.[name];if(typeof fn!=="function")throw Error("missing field rule action");fn();},name);}
async function go(page, hash, selector) {
  await discardFieldDraft(page);
  await page.evaluate((value) => (location.hash = value), hash);
  await page.waitForSelector(selector);
  await page.waitForFunction(
    () =>
      document.querySelector("#app-main").getAttribute("aria-busy") === "false",
  );
}
async function setLanguage(page,lang){
  await discardFieldDraft(page);
  await page.evaluate(value=>{localStorage["rtk-language"]=value;location.hash="measure";},lang);
  await page.reload();
  await page.waitForSelector(".readiness-hero");
}
// Layout audit of #app-main. Allowed: the pannable map world (.map-world, svg content) and the children of the
// legend and of the log filter chips (both scroll sideways on purpose) the decorative ring of the readiness hero (its own scroll width only; the content inside stays checked) and the visually hidden text (clipped to 1 px on purpose).
// Everything else, panels and overflow:hidden boxes included, is checked.


// The action sheet sits in the overlay, outside #app-main: nothing of it may leave the viewport or scroll sideways.
async function assertSheetLayout(page,label){
  const found=await page.evaluate(()=>{
    const dialog=document.querySelector("dialog[open]"),out=[];
    if(!dialog)return{missing:true};
    const name=el=>el.tagName.toLowerCase()+[...el.classList].map(c=>"."+c).join("");
    for(const el of[dialog,...dialog.querySelectorAll("*")]){
      const rect=el.getBoundingClientRect();
      if(rect.width>0&&(rect.left<-1||rect.right>innerWidth+1))out.push("outside "+name(el));
      if(el.clientWidth>0&&el.scrollWidth>el.clientWidth+1)out.push("spill "+name(el)+" "+el.clientWidth+"/"+el.scrollWidth);
    }
    return{missing:false,out,scrollWidth:document.documentElement.scrollWidth,width:innerWidth};
  });
  assert(!found.missing,label+": no open dialog");
  assert(found.scrollWidth<=found.width+1&&!found.out.length,`${label}: ${JSON.stringify(found)}`);
}
// Plan #116 E4 (S08-1/3/5): one kit row per archive (title = name, meta with the point and line counts, no "schema"); below
// 900 px the row is the one control (it opens the sheet with all actions), from 900 px Reactivate and "…" sit beside it.
async function assertArchiveCards(page,label){
  const cards=await page.evaluate(()=>{
    const box=el=>{const r=el.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,bottom:r.bottom,right:r.right};},shown=el=>Boolean(el&&el.getClientRects().length);
    return[...document.querySelectorAll(".archive-library .archive-card")].map(card=>{
      const row=card.querySelector(".kit-list-row"),b=row.querySelector("b"),small=row.querySelector("small");
      return{label:card.getAttribute("aria-label"),box:box(card),name:b.innerText,meta:small.innerText,rows:card.querySelectorAll(".kit-list-row-main").length,
        bFits:b.scrollWidth<=b.clientWidth+1,smallFits:small.scrollWidth<=small.clientWidth+1,innerWidth,
        controls:[card.querySelector(".kit-list-row-main"),card.querySelector('[data-archive-action="reactivate"]'),card.querySelector(".kit-list-row-menu")].filter(shown).map(box)};
    });
  });
  assert.strictEqual(cards.length,mobileArchives.length,`${label}: archive rows`);
  cards.forEach((card,i)=>{
    const item=mobileArchives[i],where=`${label}: archive ${item.id}`;
    assert.strictEqual(card.label,item.name,where+" aria-label");
    assert.strictEqual(card.name,item.name,where+" name");
    assert.strictEqual(card.rows,1,where+" one row");
    const parts=card.meta.split(" · ");
    assert(parts.length===4&&parts[0].startsWith(String(item.point_count)+" ")&&parts[1].startsWith(String(item.line_count)+" ")&&!/schema/i.test(card.meta),`${where} details "${card.meta}"`);
    assert(card.box.x>=0&&card.box.right<=card.innerWidth,where+" row inside the viewport");
    assert(card.bFits&&card.smallFits,where+" name and details fit");
    assert.strictEqual(card.controls.length,card.innerWidth>=900?3:1,where+" controls");
    card.controls.forEach((a,k)=>{
      assert(a.width>=48&&a.height>=48,`${where} control ${k} size ${a.width}x${a.height}`);
      assert(a.x>=card.box.x-0.5&&a.right<=card.box.right+0.5,`${where} control ${k} inside its row`);
      for(let j=k+1;j<card.controls.length;j++)assert(!intersects(a,card.controls[j]),`${where} controls ${k}/${j} overlap`);
    });
  });
}
// #24-UI Task 7, plan #116 E1: the library links to the archive view through its tab (label and count of the kit tab).
async function assertLibraryEntry(page,ui,lang,label,count=mobileArchives.length){
  const entry=page.locator(".project-library-tabs a[role=tab]:last-child");
  assert.strictEqual(await entry.count(),1,`${label}: one archive entry`);
  assert.strictEqual(await entry.locator("span:first-child").innerText(),ui.dictionaries[lang]["projects.tab_archive"],`${label}: archive entry label`);
  assert.strictEqual(await entry.locator(".kit-count").innerText(),String(count),`${label}: archive entry count`);
  assert.strictEqual(await entry.getAttribute("href"),"/#archive",`${label}: archive entry target`);
  assert((await entry.boundingBox()).height>=47.5,`${label}: archive entry is a touch target`);
}
// #24-UI Task 7: the library labels the survey data backup; the actions are real touch targets (the bridge; #118 removes it).
async function assertLibraryDataManagement(page,ui,v2de,lang,label){
  await page.evaluate(()=>{document.querySelector("details.data-management").open=true;});
  const found=await page.evaluate(()=>{
    const d=document.querySelector("details.data-management"),box=el=>{const r=el.getBoundingClientRect();return{h:r.height,left:r.left,right:r.right};};
    return{summary:d.querySelector("summary").textContent.trim(),scope:d.querySelector("p").textContent.trim(),link:{href:d.querySelector("a.text-link").getAttribute("href"),...box(d.querySelector("a.text-link"))},
      actions:[...d.querySelectorAll(".inline-actions>*")].map(el=>({text:el.textContent.trim(),href:el.getAttribute("href"),...box(el)})),viewport:innerWidth,
      exports:document.querySelectorAll(".export-card,a[href*='format=geojson'],a[href*='format=csv']").length};});
  const texts=ui.dictionaries[lang],translate=text=>lang==="de"?v2de[text]:text;
  assert.strictEqual(found.summary,texts["ui.data_management_title"],`${label}: data management title`);
  assert.strictEqual(found.scope,texts["ui.data_management_scope"],`${label}: data management scope names Device and Maintenance`);
  assert.strictEqual(found.link.href,"/#device/maintenance",`${label}: link to Maintenance`);
  assert(found.link.h>=47.5,`${label}: Maintenance link is a touch target`);
  assert.deepStrictEqual(found.actions.map(item=>item.text),[texts["ui.survey_backup_download"],translate("Restore backup"),translate("Optimize storage")],`${label}: three actions`);
  assert.strictEqual(found.actions[0].href,"/api/tracking/export?format=backup",`${label}: backup download href`);
  for(const action of found.actions){
    assert(action.h>=47.5,`${label}: action "${action.text}" height ${action.h}`);
    assert(action.left>=0&&action.right<=found.viewport+.5,`${label}: action "${action.text}" inside the viewport`);
  }
  assert.strictEqual(found.exports,0,`${label}: no second export place in the library`);
  assertLayout(await layoutAudit(page),`${label}: library with data management open`);
  await page.evaluate(()=>{document.querySelector("details.data-management").open=false;});
}
// Library -> archive entry -> archive view (navigation state, cards, back link) -> browser back.
async function assertArchiveRoute(page,ui,lang,size,label){
  await page.locator(".project-library-tabs a:last-child").click();
  await page.waitForSelector(".archive-library .archive-card");
  await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
  assert.strictEqual(await page.evaluate(()=>location.hash),"#archive",`${label}: entry opens #archive`);
  const projectsCurrent=await page.evaluate(()=>[...document.querySelectorAll('[data-route="projects"]')].filter(el=>el.getAttribute("aria-current")==="page").length);
  assert(projectsCurrent>=1,`${label}: Projects stays the current area`);
  assert.strictEqual(await page.evaluate(()=>[...document.querySelectorAll('[data-route]')].filter(el=>el.getAttribute("aria-current")==="page").map(el=>el.dataset.route).filter((route,index,all)=>all.indexOf(route)===index).join()),"projects",`${label}: only Projects is current`);
  // #110: no context navigation; the archive is a root of the Projects area under the area title.
  assert.strictEqual(await page.locator("#desktop-context-nav").count(),0,`${label}: no context navigation`);
  assert.strictEqual(await page.locator("#view-title").innerText(),ui.dictionaries[lang]["app.projects"],`${label}: archive title`);
  assertLayout(await layoutAudit(page),`${label}: archive view`);
  await assertArchiveCards(page,`${label}: archive view`);
  const back=page.locator(".project-library-tabs a:first-child");
  assert.strictEqual(await back.count(),1,`${label}: one way back`);
  assert((await back.boundingBox()).height>=47.5,`${label}: back link is a touch target`);
  await back.click();
  await page.waitForSelector(".project-list");
  assert.strictEqual(await page.evaluate(()=>location.hash),"#projects",`${label}: the back link returns to #projects`);
  // Plan #116 E1 (R-S07-02): link tabs replace the entry, so Back leaves the projects area for the route before #projects.
  await go(page,"device",'.device-page[data-ready="true"]');await go(page,"projects",".project-list");
  await page.locator(".project-library-tabs a:last-child").click();
  await page.waitForSelector(".archive-library .archive-card");
  await page.goBack();
  await page.waitForSelector('.device-page[data-ready="true"]');
  assert.strictEqual(await page.evaluate(()=>location.hash),"#device",`${label}: Back leaves the projects area`);
}
// Parses the map world transform "translate(Xpx, Ypx) scale(Z)".
const mapTransform=async page=>{
  const text=await page.locator(".map-canvas .map-world").evaluate(node=>node.style.transform),
    match=/^translate\((-?[\d.]+)px, (-?[\d.]+)px\) scale\(([\d.]+)\)$/.exec(text);
  assert(match,"map world transform: "+text);
  return{text,x:Number(match[1]),y:Number(match[2]),scale:Number(match[3])};
};
// The tool row keeps four buttons; the layers live in the "Layers" menu (#117 unit 3: no zoom display, no full screen, no count).
async function assertMapMenu(page,label,{measure=false}={}){
  await page.waitForSelector(".map-tools");
  assert.strictEqual(await page.locator(".map-tools > .btn").count(),4,label+": direct tool buttons");
  assert.strictEqual(await page.locator(".map-canvas > output.map-zoom,.map-zoom").count(),0,label+": no zoom display");
  assert.strictEqual(await page.locator(".map-canvas > details.map-menu").count(),1,label+": one menu");
  assert.strictEqual(await page.locator(".map-menu .map-layers .btn").count(),3,label+": layer switches in the menu");
  assert.strictEqual(await page.locator(".map-menu > .btn").count(),0,label+": no full screen in the menu");
  assert.strictEqual(await page.locator(".map-tools > .map-layers").count(),0,label+": no layer switches beside the buttons");
  const order=await page.locator(".map-tools > *").evaluateAll(nodes=>nodes.map(node=>node.matches(".btn")?"button":node.tagName.toLowerCase()+(node.className?"."+node.className.split(" ")[0]:"")));
  assert.deepStrictEqual(order,["button","button","button","button"],label+": tool order");
  assert.deepStrictEqual(await page.locator(".map-tools > .btn").evaluateAll(nodes=>nodes.slice(0,2).map(node=>node.querySelector("span:not(.kit-mark)").textContent)),["+","−"],label+": zoom edge buttons");
  assert.strictEqual(await page.locator(".map-menu-state").count(),0,label+": no layer count");
  const found=await page.evaluate(()=>{
    const box=el=>{const r=el.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
    return{innerWidth,controls:[...document.querySelectorAll(".map-tools > .btn,.map-canvas > .map-menu > summary")].map(node=>({name:node.className||node.tagName,...box(node)})),
      tools:box(document.querySelector(".map-tools")),canvas:box(document.querySelector(".map-canvas"))};
  });
  assert.strictEqual(found.controls.length,5,label+": five visible controls");
  for(const c of found.controls){
    assert(c.width>=48&&c.height>=48,`${label}: ${c.name} ${c.width}x${c.height}`);
    assert(c.x>=0&&c.right<=found.innerWidth,label+": "+c.name+" inside the viewport");
  }
  return found.canvas.height;
}
async function assertProjectView(page,id,label){
  await go(page,"projects/"+id,".map-workspace");
  await page.waitForSelector(".map-canvas > .survey-map,.map-canvas > .map-empty");
  assertLayout(await layoutAudit(page),label);
  const found=await page.evaluate(()=>{
    const box=el=>{const r=el.getBoundingClientRect();return{x:r.x,right:r.right,width:r.width,height:r.height};},panel=document.querySelector(".map-panel");
    return{innerWidth,panel:{scrollWidth:panel.scrollWidth,clientWidth:panel.clientWidth},
      actions:[...document.querySelectorAll("#header-extra .btn,#shell-action-bar .btn,.project-activation a")].map(box),tools:[...document.querySelectorAll(".map-tools .btn")].map(box)};
  });
  assert(found.panel.scrollWidth<=found.panel.clientWidth+1,`${label}: panel scrolls sideways ${JSON.stringify(found.panel)}`);
  assert(found.actions.length>0,label+": project actions");
  for(const a of found.actions){
    assert(a.width>=48&&a.height>=48,`${label}: action ${a.width}x${a.height}`);
    assert(a.x>=0&&a.right<=found.innerWidth,label+": action inside the viewport");
  }
  for(const t of found.tools)assert(t.x>=0&&t.right<=found.innerWidth,label+": map tool inside the viewport");
}
// Opens the first line and the first object point of the project and checks the layout with each detail open.
async function assertDetailsOpen(page,expectedLineName,expectedLineId,label){
  await page.locator('[data-project-tab="lines"]').click();
  const row=page.locator(".line-row").first();
  if(expectedLineId)assert.strictEqual(await row.getAttribute("data-line-id"),expectedLineId,label+": first line row");
  await row.click();
  await page.waitForSelector("dialog.project-line-sheet[open] .kit-card");
  assert.strictEqual(await page.locator("dialog.project-line-sheet[open] h2").innerText(),expectedLineName,label+": line sheet name");
  assertLayout(await layoutAudit(page),label+" line sheet");
  await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
  await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").first().click();
  await page.waitForSelector(".point-card");
  assertLayout(await layoutAudit(page),label+" point detail");
}
// Zoom, then drag the map from a free point: the moved map must stay inside its canvas and the page width must not change.
async function assertMapPanStaysInside(page,label){
  await page.locator(".map-tools button").nth(3).click();
  assert.strictEqual((await mapTransform(page)).text,"translate(0px, 0px) scale(1)",label+": fit project resets the view");
  await page.locator(".map-tools button").nth(0).click();
  await page.locator(".map-tools button").nth(0).click();
  const zoomed=await mapTransform(page);
  assert(zoomed.text.includes("scale(2)"),`${label}: zoom ${zoomed.text}`);
  // Hit-test the rendered zoom: the inline transform changes before its CSS transition finishes.
  await page.locator(".map-canvas .map-world").evaluate(node=>Promise.all(node.getAnimations().map(animation=>animation.finished)));
  await page.locator(".map-canvas").scrollIntoViewIfNeeded();
  const spot=await page.evaluate(()=>{
    const svg=document.querySelector(".map-canvas svg"),r=svg.getBoundingClientRect();
    const clear=(x,y)=>{if(x<0||y<0||x>=innerWidth||y>=innerHeight)return false;const hit=document.elementFromPoint(x,y);return hit&&svg.contains(hit)&&!hit.closest(".map-line,.map-point,.stakeout-target,.map-position,.map-tools,.map-legend");};
    for(let y=r.top+20;y<Math.min(r.bottom-20,innerHeight);y+=12)for(let x=r.right-20;x>r.left+20;x-=12){
      const centre=[Math.round(x),Math.round(y)];
      if([[0,0],[4,0],[-4,0],[0,4],[0,-4]].every(([dx,dy])=>clear(centre[0]+dx,centre[1]+dy)))return centre;
    }
    return null;
  });
  assert(spot,label+": no free map point in the viewport");
  const canvasBox=()=>page.locator(".map-canvas").evaluate(node=>{const r=node.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};});
  const before=await canvasBox();
  await page.mouse.move(spot[0],spot[1]);
  await page.mouse.down();
  await page.mouse.move(spot[0]-120,spot[1],{steps:6});
  await page.mouse.up();
  const moved=await mapTransform(page);
  assert(Math.abs(moved.x-(zoomed.x-120))<=2,`${label}: dragged ${zoomed.text} -> ${moved.text}`);
  assertLayout(await layoutAudit(page),label+" after pan");
  const after=await canvasBox();
  assert.deepStrictEqual(after,before,label+": canvas rectangle unchanged by the pan");
  assert(after.x>=0&&after.right<=await page.evaluate(()=>innerWidth),label+": canvas inside the viewport");
  const inside=await page.evaluate(()=>{
    const canvas=document.querySelector(".map-canvas").getBoundingClientRect(),svg=document.querySelector(".map-canvas svg").getBoundingClientRect();
    return svg.left>=canvas.left-1&&svg.right<=canvas.right+1&&svg.top>=canvas.top-1&&svg.bottom<=canvas.bottom+1;
  });
  assert(inside,label+": map graphic inside its canvas");
  const outside=await page.evaluate(()=>{
    const canvas=document.querySelector(".map-canvas").getBoundingClientRect();
    if(canvas.bottom+10>=innerHeight)scrollBy(0,canvas.bottom+11-innerHeight);
    const now=document.querySelector(".map-canvas").getBoundingClientRect(),hit=document.elementFromPoint(now.left+now.width/2,now.bottom+10);
    return hit?!!hit.closest(".map-world"):false;
  });
  assert(!outside,label+": the panned map paints over the panel below");
}
// #91 E1: every project card sits in its tile next to exactly one ⋯ menu button: a full touch target inside the tile and the
// viewport, beside the card without overlapping it, the card keeping all but 64 px of the tile; the empty-project delete is gone.
// menuLabel: the "ui.project_menu" template of the page's language; each button's aria-label names its project.
async function assertProjectCardMenus(page,label,menuLabel){
  const found=await page.evaluate(()=>{
    const box=el=>{if(!el)return null;const r=el.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,bottom:r.bottom,right:r.right};};
    return{innerWidth,cards:document.querySelectorAll(".project-list .project-card").length,
      danger:document.querySelectorAll(".project-card-wrap>.btn.danger").length,
      emptyDelete:[...document.querySelectorAll("#app-main button")].filter(node=>node.textContent.trim()==="Delete empty project").length,
      wraps:[...document.querySelectorAll(".project-list>.project-card-wrap")].map(wrap=>({name:wrap.querySelector(".project-card b").textContent,
        menus:wrap.querySelectorAll("[data-project-menu]").length,cards:wrap.querySelectorAll(".project-card").length,
        aria:wrap.querySelector("[data-project-menu]")?.getAttribute("aria-label"),
        wrap:box(wrap),card:box(wrap.querySelector(".project-card")),menu:box(wrap.querySelector("[data-project-menu]"))}))};
  });
  assert(found.wraps.length>0,label+": project tiles");
  assert.strictEqual(found.wraps.length,found.cards,label+": every project card in a tile");
  assert.strictEqual(found.danger+found.emptyDelete,0,label+": no empty-project delete button");
  for(const tile of found.wraps){
    const where=`${label}: ${tile.name}`,{wrap,card,menu}=tile;
    assert.deepStrictEqual([tile.menus,tile.cards],[1,1],where+": one card and one menu button");
    assert(menu.width>=47.5&&menu.height>=47.5,`${where}: menu ${menu.width}x${menu.height}`);
    assert(menu.x>=wrap.x-.5&&menu.right<=wrap.right+.5&&menu.y>=wrap.y-.5&&menu.bottom<=wrap.bottom+.5,where+": menu inside its tile");
    for(const part of[card,menu])assert(part.x>=0&&part.right<=found.innerWidth+.5,where+": inside the viewport");
    assert(!intersects(card,menu),where+": card and menu overlap");
    assert(card.width>=wrap.width-64,`${where}: card ${card.width} of ${wrap.width}`);
    if(menuLabel)assert.strictEqual(tile.aria,menuLabel.replace("{name}",tile.name),where+": menu label");
  }
}
// Negative test: a name clipped by overflow:hidden must make the detector fail, whatever the page state.
async function assertDetectorCatchesClipping(page,containerSelector,label){
  await page.evaluate(([selector,text])=>{
    const probe=document.createElement("div"),inner=document.createElement("b");
    probe.className="layout-probe";probe.style.cssText="overflow:hidden;width:60px";
    inner.className="layout-probe";inner.style.whiteSpace="nowrap";inner.textContent=text;
    probe.append(inner);document.querySelector(selector).append(probe);
  },[containerSelector,LONG_UNBROKEN]);
  const audit=await layoutAudit(page);
  assert(audit.clipped.includes("b.layout-probe in div.layout-probe"),`${label}: clipped ${JSON.stringify(audit.clipped)}`);
  assert(audit.spill.some(entry=>entry.startsWith("div.layout-probe ")),`${label}: spill ${JSON.stringify(audit.spill)}`);
  assert.throws(()=>assertLayout(audit,label),/layout-probe/,`${label}: assertLayout must throw`);
  await page.evaluate(()=>document.querySelectorAll(".layout-probe").forEach(node=>node.remove()));
  const clean=await layoutAudit(page);
  for(const list of[clean.outside,clean.clipped,clean.spill])assert(!list.some(entry=>entry.includes("layout-probe")),`${label}: probe left behind`);
}
// Stakeout WP4 part B (--stakeout-actions-only): the action bar in WP3's dock against stakeoutMock with the live progress list.
async function testStakeoutActions(page,browser){
  assert(STAKEOUT_SET_DOC&&STAKEOUT_SET_DOC.set_id==="so-3a4739b9","the sample set document comes from stakeout.validate_import");
  const errors=[];page.on("pageerror",error=>errors.push(error.message));
  // #113 B1 (Q14): the actions are the bar of the stakeout mode on the field page (Record | Skip; "…" holds Found on site).
  const T=require(root+"/i18n.js").dictionaries,m=stakeoutMock,SET="so-3a4739b9",P2="so-3a4739b9/2/1",P2_PATH="measure/stakeout/so-3a4739b9%2F2%2F1";
  const go=hash=>page.evaluate(value=>{location.hash=value;},hash);
  const posts=action=>m.posts.filter(post=>post.action===action);
  const progressGets=()=>requestLog.filter(entry=>entry.path==="/api/stakeout/progress").length;
  const reset=()=>{stakeoutReset();Object.assign(m,{wp4a:true,progressLive:true});tracking.active_project_id="p1";};
  const clearDock=()=>page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
  const dockShows=(kind,text,timeout)=>page.waitForFunction(([k,t])=>[...document.querySelectorAll("#feedback-dock .feedback-item."+k+" .feedback-text")].some(node=>node.textContent===t),[kind,text],{timeout:timeout||10000});
  const button=action=>page.locator('#shell-action-bar [data-action="'+action+'"]');
  const buttons=()=>page.evaluate(()=>[...document.querySelectorAll("#shell-action-bar button[data-action]")].map(node=>[node.dataset.action,node.disabled,node.querySelector("span:not(.kit-mark)")?.textContent||node.textContent]));
  const enabled=action=>page.waitForSelector('#shell-action-bar [data-action="'+action+'"]:not([disabled])');
  const openTarget=async(path=P2_PATH)=>{await go("projects");await page.waitForSelector(".project-list");await go(path);await page.waitForSelector(".field-lead .stakeout-guide .guide-name");};
  const openReady=async()=>{await openTarget();await enabled("confirm");};
  for(const lang of ["en","de"]){
    const D=T[lang],label="stakeout actions "+lang;
    reset();await setLanguage(page,lang);
    // The stakeout entry sits right below the project map (user request 30.10.): order map, project-tools, lists. At 360 x 640 the
    // map alone (min-height 460 px) ends at about 571 px and the mobile navigation covers the rest, so the button cannot be in view
    // without scrolling; it is the first thing below the map, and one short scroll shows it uncovered.
    // (j) uses the same visit: the map of p1 carries a stakeout point.
    mockBoard.extraMapPoints=[{id:"s1",type:"stakeout",name:"Point 2",note:"",coordinate:[999999943,5100000027,412345],chainage_m:null,
      measurement:{precision:"e8",fix_quality:4,fix_status:"RTK_FIXED",satellites:20,hdop:.6,quality:{accepted:true,reasons:[]},source:"stakeout_verified"}}];
    await page.setViewportSize({width:360,height:640});await go("projects/p1");
    await page.waitForSelector(".map-canvas .survey-map");
    await page.locator('[data-project-tab="stakeout"]').click();
    // #113 A1: the tab holds the target list; its lead is a full touch target.
    const entry=page.locator('#project-stakeout [data-action="guide"]');await entry.waitFor();
    assert.strictEqual(await page.locator('#project-stakeout [data-bridge]').count(),0,label+": no bridge row");
    await entry.scrollIntoViewIfNeeded();const box=await entry.boundingBox();assert(box.width>=48&&box.height>=48,label+": stakeout lead target");
    const overlay=page.locator(".map-canvas .map-stakeout");assert.strictEqual(await overlay.count(),0,label+": no stakeout entry on the map");
    const pointsBefore=await page.locator(".map-point").count();mockBoard.mapRevision=2;live.revision=2;
    await page.waitForFunction(n=>document.querySelectorAll(".map-point").length>n,pointsBefore,{timeout:8000});assert.strictEqual(await overlay.count(),0,label+": no map entry after a delta");
    mockBoard.mapRevision=1;live.revision=1;await page.waitForFunction(n=>document.querySelectorAll(".map-point").length===n,pointsBefore,{timeout:8000});assert.strictEqual(await overlay.count(),0,label+": no map entry after a full redraw");
    assertLayout(await layoutAudit(page),label+": project map and action bar");
    await page.setViewportSize({width:390,height:844});
    // (j) the project view names a stakeout point by its type text.
    await page.waitForFunction(text=>[...document.querySelectorAll("#app-main .point-row")].some(row=>row.textContent.includes(text)),D["asset.stakeout"]);
    mockBoard.extraMapPoints=[];
    // (a) Record: "Saving…" while the device answers, "Saved" only after the 200; expect_gen comes from the progress list.
    m.floors[SET]=2;m.targets[P2]={status:"open",gen:3,mode:null,point_id:null};
    await openReady();
    m.actionAnswers.confirm=[{delay:1500}];await clearDock();
    await button("confirm").click();
    await page.waitForTimeout(400);
    const saving=await buttons();
    assert(saving.every(row=>row[1]),label+": every button locked while saving "+JSON.stringify(saving));
    assert.strictEqual(saving.find(row=>row[0]==="confirm")[2],D["stakeout.saving"],label+": saving text");
    assert.strictEqual(await page.locator("#feedback-dock .feedback-item.ok").count(),0,label+": no success before the answer");
    await dockShows("ok",D["stakeout.saved"]);
    assert.deepStrictEqual(posts("confirm").map(post=>[post.tid,post.expect_gen,post.mode,/^[0-9a-f]{16}$/.test(post.cmd)]),[[P2,3,"verified",true]],label+": one confirm with expect_gen 3");
    assert.strictEqual(m.targets[P2].status,"confirmed",label+": confirmed on the device");
    // (b) two lost connections (the first after the device saved) and then the repeat: saved, three equal bodies.
    reset();await openReady();await clearDock();
    m.actionAnswers.confirm=[{abort:true,lost:true},{abort:true}];
    await button("confirm").click();
    await dockShows("ok",D["stakeout.saved"]);
    assert.strictEqual(posts("confirm").length,3,label+": three requests");
    assert.strictEqual(new Set(posts("confirm").map(post=>JSON.stringify(post))).size,1,label+": the same body each time");
    assert.strictEqual(m.points,1,label+": one stakeout point");
    // (c) no answer at all: "Not confirmed – check the list" and the list loaded again.
    reset();await openReady();await clearDock();
    m.actionAnswers.confirm=[{abort:true},{abort:true},{abort:true}];
    const listsBefore=progressGets();
    await button("confirm").click();
    await dockShows("warn",D["stakeout.unconfirmed"]);
    assert.strictEqual(posts("confirm").length,3,label+": three attempts");
    for(let i=0;i<30&&progressGets()<=listsBefore;i++)await page.waitForTimeout(100);
    assert(progressGets()>listsBefore,label+": the progress list is loaded again");
    // (i) layout with a dock message: 5 widths, the bar's buttons 48 px, inside the viewport, no message over them.
    for(const width of [320,360,390,480,1280]){
      await page.setViewportSize({width,height:width>=1280?900:640});await page.waitForTimeout(300);
      const view=await page.evaluate(()=>{const r=el=>{const b=el.getBoundingClientRect();return{top:b.top,bottom:b.bottom,left:b.left,right:b.right,width:b.width,height:b.height};},bar=document.querySelector("#shell-action-bar");
        return{bar:r(bar),buttons:[...bar.querySelectorAll("button[data-action]")].filter(b=>b.checkVisibility()).map(b=>[b.dataset.action,r(b)]),items:[...document.querySelectorAll("#feedback-dock .feedback-item")].map(r),
          width:innerWidth,height:innerHeight,scroll:document.documentElement.scrollWidth};});
      const at=label+" "+width+" px";
      assert(view.scroll<=view.width+1,at+": no horizontal scroll");
      assert.deepStrictEqual(view.buttons.map(row=>row[0]),["skip","confirm"],at+": Skip | Record");
      for(const [action,b] of view.buttons){assert(b.width>=47.5&&b.height>=47.5,at+": "+action+" 48 px "+JSON.stringify(b));assert(b.left>=-1&&b.right<=view.width+1&&b.top>=-1&&b.bottom<=view.height+1,at+": "+action+" in the viewport "+JSON.stringify(b));}
      assert(view.items.length,at+": the dock message is there");
      assert(view.items.every(b=>b.bottom<=view.bar.top||b.top>=view.bar.bottom||b.right<=view.bar.left||b.left>=view.bar.right),at+": no message over the actions "+JSON.stringify(view));
      assertLayout(await layoutAudit(page),at);
    }
    await page.setViewportSize({width:390,height:844});
    // (d) 409 target_changed: a dock message and the list loaded again.
    reset();await openReady();await clearDock();
    m.actionAnswers.confirm=[{status:409,body:{error:"target_changed",message:"changed",status:"open",mode:null,gen:5}}];
    const listsChanged=progressGets();
    await button("confirm").click();
    await dockShows("warn",D["stakeout.changed"]);
    for(let i=0;i<30&&progressGets()<=listsChanged;i++)await page.waitForTimeout(100);
    assert(progressGets()>listsChanged,label+": list loaded again after target_changed");
    assert.strictEqual(posts("confirm").length,1,label+": no repeat after target_changed");
    // (e) settling or an old frame: Record locked, no request.
    reset();await openReady();
    m.packet={...m.packet,guidance:{...STAKEOUT_PACKET.guidance,state:"settling"}};
    await page.waitForSelector('#shell-action-bar [data-action="confirm"][disabled]');
    m.packet={...m.packet,guidance:{...STAKEOUT_PACKET.guidance}};await enabled("confirm");
    const hold=stakeoutLiveHold();
    await page.waitForSelector('#shell-action-bar [data-action="confirm"][disabled]',{timeout:6000});
    await button("confirm").click({force:true}).catch(()=>{});await page.waitForTimeout(300);
    assert.strictEqual(posts("confirm").length,0,label+": no confirm request with an old frame");
    hold.release();await enabled("confirm");
    // (f) "…" → found on site with a note: mode manual, the note in the body.
    await clearDock();await page.locator('.stakeout-guide button[aria-label="'+D["stakeout.guide.more"]+'"]').click();
    await page.locator("dialog[open] .kit-list-row",{hasText:D["stakeout.action.found"]}).click();
    const sheet=page.locator('dialog[open]:has(input[name="note"])');await sheet.waitFor();
    assert.strictEqual(await sheet.locator('input[name="note"]').getAttribute("maxlength"),"500",label+": note up to 500");
    await sheet.locator('input[name="note"]').fill("By the fence");
    await sheet.locator('button[type="submit"]').click();
    await dockShows("ok",D["stakeout.saved"]);
    assert.deepStrictEqual(posts("confirm").map(post=>[post.mode,post.note,post.expect_gen]),[["manual","By the fence",0]],label+": found on site body");
    // (g) Skip: the project tab's list shows the status.
    reset();await openReady();await clearDock();
    await button("skip").click();await dockShows("ok",D["stakeout.saved"]);
    assert.deepStrictEqual(posts("skip").map(post=>[post.tid,post.expect_gen]),[[P2,0]],label+": one skip");
    await go("projects/p1/stakeout");
    await page.waitForFunction(([tid,text])=>{const row=document.querySelector('#project-stakeout [data-target-list] [data-tid="'+tid+'"]');return row&&row.textContent.includes(text);},[P2,D["stakeout.status.skipped"]]);
    // (h) leaving during a slow answer: the ended mode reports nothing and changes nothing on the next page, no further request.
    reset();await openReady();await clearDock();m.actionAnswers.skip=[{delay:2500}];
    await button("skip").click();await page.waitForTimeout(200);
    await go("projects");await page.waitForSelector(".project-list");
    await page.evaluate(()=>{document.querySelector("#app-main").dataset.testMark="kept";});
    await page.waitForTimeout(3500);
    assert.strictEqual(posts("skip").length,1,label+": no further request after leaving");
    assert.strictEqual(await page.locator("#feedback-dock .feedback-item.ok").count(),0,label+": no success of an ended mode");
    assert.strictEqual(await page.evaluate(()=>document.querySelector("#app-main").dataset.testMark),"kept",label+": the next page stays");
    // (l) 503 stakeout_write_uncertain: its text, exactly one request; the live reason locks the bar and is shown.
    reset();await openReady();await clearDock();
    m.actionAnswers.skip=[{status:503,body:{error:"stakeout_write_uncertain",message:"A stakeout change may not be stored; restart the device."}}];
    await button("skip").click();
    await dockShows("critical",D["stakeout.error.stakeout_write_uncertain"]);await page.waitForTimeout(2500);
    assert.strictEqual(posts("skip").length,1,label+": write_uncertain is never repeated");
    m.packet={...m.packet,guidance:{...STAKEOUT_PACKET.guidance,reasons:["write_uncertain"]}};
    // One reason line: the device's latch (calm text) or the packet's reason, whichever the mode holds.
    await page.waitForFunction(texts=>texts.some(text=>document.querySelector(".stakeout-guide .guide-reason").textContent===text),[D["stakeout.reason.write_uncertain"],D["stakeout.calm.stakeout_write_uncertain"]]);
    // Review F7: the latch locks every action of the bar and the "…" sheet's entry.
    await page.waitForFunction(more=>{const list=[...document.querySelectorAll("#shell-action-bar button[data-action]"),document.querySelector('.stakeout-guide button[aria-label="'+more+'"]')];return list.length===3&&list.every(node=>node&&node.disabled);},D["stakeout.guide.more"]);
    // (m) Codex review P2: a progress list that fails leaves a notice with "Load again" on the project's stakeout tab.
    reset();m.progressFail="abort";
    await go("projects");await page.waitForSelector(".project-list");await go("projects/p1/stakeout");
    await page.waitForSelector('#project-stakeout [data-notice="stakeout-progress"] [data-action="reload-progress"]');
    assert((await page.textContent('#project-stakeout [data-notice="stakeout-progress"]')).includes(D["stakeout.progress_failed"]),label+": progress notice text");
    const heldOverview=stakeoutLiveHold();m.progressFail=null;
    await page.click('#project-stakeout [data-action="reload-progress"]');
    await page.waitForSelector('#project-stakeout [data-notice="stakeout-progress"]',{state:"detached"});
    heldOverview.release();
    // B3 (plan change B-5): one project-wide export entry in the overview, a sheet with GeoJSON and CSV, no set_id.
    reset();m.sets.p1.push({...structuredClone(STAKEOUT_SET_DOC),set_id:"so-0000abcd"});
    await page.setViewportSize({width:320,height:640});
    await go("projects");await page.waitForFunction(()=>!document.querySelector(".stakeout-page"));await go("projects/p1/stakeout");
    await page.waitForSelector('#project-stakeout [data-set-id="so-0000abcd"]');
    assert.strictEqual(await page.locator('#project-stakeout [data-action="stakeout-export"]').count(),1,label+": one export entry");
    assert.strictEqual(await page.locator('[data-set-id] [data-action*="export"], [data-set-id] a[href*="export"]').count(),2*(await page.locator("#project-stakeout [data-set-id]").count()),label+": two exports per set");
    const exportButton=page.locator('[data-action="stakeout-export"]');
    assert.strictEqual((await exportButton.textContent()).trim(),D["stakeout.export"],label+": export label");
    const exportBox=await exportButton.boundingBox();assert(exportBox.height>=47.5&&exportBox.width>=47.5,label+": export button 48 px");
    assertLayout(await layoutAudit(page),label+": overview with export 320");
    await exportButton.click();
    const exportSheet=page.locator("dialog.stakeout-export-sheet[open]");await exportSheet.waitFor();
    assert.deepStrictEqual(await exportSheet.locator("a[download]").evaluateAll(list=>list.map(a=>[a.dataset.export,a.getAttribute("href")])),
      [["geojson","/api/stakeout/export?project_id=p1&format=geojson"],["csv","/api/stakeout/export?project_id=p1&format=csv"]],label+": both formats for the project");
    assert((await exportSheet.textContent()).includes(D["stakeout.export_hint"]),label+": state at export start");
    await assertSheetLayout(page,label+": export sheet 320");
    for(const format of ["geojson","csv"]){
      // Downloads of an a[download] bypass page.route, so the URL of the download is the check (no set_id).
      const download=page.waitForEvent("download");
      await exportSheet.locator('a[data-export="'+format+'"]').click();
      const file=await download;
      assert(file.url().endsWith("/api/stakeout/export?project_id=p1&format="+format),label+": "+format+" download "+file.url());
    }
    await page.keyboard.press("Escape");await page.waitForSelector("dialog.stakeout-export-sheet",{state:"detached"});
    // B3 (S8): the archive card marks an archive with stakeout data only from its metadata.
    const savedArchives=tracking.archives;
    tracking.archives=[{id:"ar1",project_id:"x1",name:"With stakeout",point_count:3,line_count:1,schema_version:5,size_bytes:1200,archived_at:100,stakeout_data:true},
      {id:"ar2",project_id:"x2",name:"Without",point_count:2,line_count:0,schema_version:5,size_bytes:900,archived_at:200}];
    await go("projects");await page.waitForSelector(".project-list");await go("archive");await page.waitForSelector(".archive-card");
    await page.waitForFunction(()=>document.querySelectorAll(".archive-card").length===2);
    assert.deepStrictEqual(await page.locator(".archive-card .archive-stakeout").evaluateAll(list=>list.map(node=>[node.closest(".archive-card").getAttribute("aria-label"),node.textContent.trim()])),
      [["With stakeout","◎ "+D["archive.stakeout_data"]]],label+": one archive mark");
    assertLayout(await layoutAudit(page),label+": archive 320");
    tracking.archives=savedArchives;
    await page.setViewportSize({width:390,height:844});
  }
  assert.deepStrictEqual(errors,[],"no page errors");
}
// Stakeout WP3 (--stakeout-only): the project's stakeout pages against stakeoutMock, in English and German.
async function testStakeout(page,browser){
  assert(STAKEOUT_SET_DOC&&STAKEOUT_SET_DOC.set_id==="so-3a4739b9","the sample set document comes from stakeout.validate_import");
  const errors=[];page.on("pageerror",error=>errors.push(error.message));
  const T=require(root+"/i18n.js").dictionaries,m=stakeoutMock,fill=(text,values)=>text.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
  const number=(lang,value,digits)=>new Intl.NumberFormat(lang==="de"?"de-DE":"en-US",{minimumFractionDigits:digits,maximumFractionDigits:digits,useGrouping:false}).format(value);
  const setLanguage=lang=>page.evaluate(value=>RtkI18n.setLanguage(value),lang);
  const go=hash=>page.evaluate(value=>{location.hash=value;},hash);
  const since=list=>{const start=list.length;return()=>list.slice(start);};
  const requests=(path,from)=>requestLog.slice(from).filter(entry=>entry.path===path);
  const dockErrors=()=>page.locator(".feedback-dock .feedback-item.critical").count();
  const pill=()=>page.evaluate(()=>document.getElementById("live-state").dataset.link);
  const mark=selector=>page.evaluate(value=>{const node=document.querySelector(value);node.dataset.testMark="kept";},selector);
  const marked=selector=>page.evaluate(value=>{const node=document.querySelector(value);return Boolean(node&&node.dataset.testMark==="kept");},selector);
  // Touch targets inside the page (and an open sheet); a text link only needs the height.
  const smallTargets=()=>page.evaluate(()=>{const found=[];for(const el of document.querySelectorAll("#app-main button,#app-main a,#app-main summary,#app-main input[type=checkbox],#app-main input[type=file],#shell-action-bar button,#shell-capture button,dialog[open] button,dialog[open] input")){
    if(el.closest("svg"))continue;const rect=el.getBoundingClientRect();if(!rect.width||!rect.height||!el.checkVisibility())continue;
    const link=el.matches("a.text-link");if(rect.height<47.5||!link&&rect.width<47.5)found.push([el.tagName.toLowerCase()+"."+[...el.classList].join("."),(el.textContent||"").trim().slice(0,30),Math.round(rect.width),Math.round(rect.height)]);}return found;});
  const liveGaps=list=>{let worst=0;for(let i=1;i<list.length;i++)worst=Math.max(worst,list[i].at-list[i-1].at);return worst;};
  // #113 A1: the overview and the target list are the project's stakeout tab (mountProjectTargets).
  const TAB="#project-stakeout",ROW=TAB+" [data-target-list] [data-tid]",row=tid=>TAB+' [data-target-list] [data-tid="'+tid+'"]';
  const settingsButton=TAB+" .targets-controls > .kit-button",importButton=TAB+" .targets-filled > .inline-actions > .kit-button:last-child",progressBar=TAB+" .kit-progress";
  const openSet=async id=>{const card=page.locator(TAB+' [data-set-id="'+id+'"]');if(!await card.evaluate(node=>node.open))await card.locator("summary").click();return card;};
  const deleteSet=async id=>{await (await openSet(id)).locator(".danger").click();};
  // A fresh tab mount: leave the route first, so the next hash mounts the page again.
  const openOverview=async(id="p1")=>{await go("projects");await page.waitForFunction(()=>!document.querySelector(".stakeout-page"));await go("projects/"+id+"/stakeout");await page.waitForSelector(TAB+' [data-set-id], '+TAB+' [data-notice="stakeout-calm"], '+TAB+' .targets-empty:not([hidden])');};
  stakeoutReset();
  for(const lang of ["en","de"]){
    const D=T[lang],label="stakeout "+lang;
    stakeoutReset();tracking.active_project_id="p1";await setLanguage(lang);
    // (a) the project's third tab is the target list (#113 A1); the page keeps the project's title.
    await go("projects/p1");
    await page.locator('[data-project-tab="stakeout"]').click();
    await page.waitForSelector(TAB+" [data-set-id]");
    assert.strictEqual(await page.textContent("#view-title"),tracking.projects.find(project=>project.id==="p1").name,label+": the title is the project");
    assert.strictEqual(await page.getAttribute('#mobile-nav [data-route="projects"]',"aria-current"),"page",label+": Projects is current");
    const row=page.locator(TAB+' [data-set-id="so-3a4739b9"]');
    assert((await row.textContent()).includes("stakeout_sample.geojson"),label+": file name");
    assert((await row.textContent()).includes(fill(D["stakeout.set_targets"],{count:12})),label+": 12 targets");
    await page.waitForFunction(([selector,text])=>document.querySelector(selector).textContent.startsWith(text),[progressBar,fill(D["stakeout.list.confirmed_count"],{done:0,total:12})]);
    // (k) one project-wide export entry (WP4 B3, plan change B-5); two exports per set inside its disclosure.
    assert.strictEqual(await page.locator(TAB+' [data-action="stakeout-export"]').count(),1,label+": one project-wide export entry");
    assert.strictEqual(await page.locator('[data-set-id] [data-action*="export"], [data-set-id] a[href*="export"]').count(),2*(await page.locator(TAB+" [data-set-id]").count()),label+": two exports per set");
    // (b) an inactive project: the lead says why and the rows are no links; the tab activates nothing (the project page does).
    const posts=since(trackingPostLog);
    await openOverview("p2");
    await page.waitForFunction(text=>{const lead=document.querySelector('#project-stakeout [data-action="guide"]');return lead&&lead.disabled&&document.querySelector("#project-stakeout .targets-head").textContent.includes(text);},D["stakeout.list.lead_inactive"]);
    assert.strictEqual(posts().filter(post=>post.action==="select_project").length,0,label+": no select_project from the tab");
    assert.strictEqual(await page.locator(TAB+" [data-target-list] a[href]").count(),0,label+": rows are no links in an inactive project");
    tracking.active_project_id="p1";
    // (c) the settings sheet stays open and locked while the device answers, and shows a refusal inside.
    await openOverview("p1");
    await page.click(settingsButton);
    const sheet=page.locator("dialog.stakeout-settings[open]");
    await sheet.waitFor();
    await sheet.locator('input[name="tolerance_m"]').fill("0.05");
    await sheet.locator('input[name="fine_radius_m"]').fill("5");
    m.settingsAnswers.push({delay:2000,status:400,body:{error:"invalid_stakeout_settings",message:"refused"}});
    await sheet.locator('[data-action="save-settings"]').click();
    await page.waitForTimeout(300);
    assert(await sheet.locator('input[name="tolerance_m"]').isDisabled(),label+": fields locked during the PUT");
    assert(await sheet.locator('[data-action="save-settings"]').isDisabled(),label+": save locked during the PUT");
    await page.keyboard.press("Escape");
    await page.evaluate(()=>history.back());
    await page.waitForTimeout(400);
    assert.strictEqual(await sheet.count(),1,label+": Escape and Back do not close the sheet during the PUT");
    await page.waitForFunction(()=>{const node=document.querySelector("dialog.stakeout-settings [data-sheet-error]");return node&&!node.hidden;});
    assert.strictEqual(await sheet.locator("[data-sheet-error]").textContent(),D["stakeout.error.invalid_stakeout_settings"],label+": refusal inside the sheet");
    assert.strictEqual(await sheet.locator('input[name="tolerance_m"]').inputValue(),"0.05",label+": values kept");
    assert(!(await sheet.locator('input[name="tolerance_m"]').isDisabled()),label+": unlocked after the refusal");
    await sheet.locator('[data-action="save-settings"]').click();
    await page.waitForSelector("dialog.stakeout-settings",{state:"detached"});
    assert.deepStrictEqual(m.settingsPuts,[{tolerance_m:0.05,fine_radius_m:5},{tolerance_m:0.05,fine_radius_m:5}],label+": the PUT bodies");
    assert((await page.textContent(settingsButton)).includes(fill(D["stakeout.settings_line"],{tolerance:number(lang,0.05,2),fine:number(lang,5,1)})),label+": the line shows the answer");
    // (d) removing a set sends the confirmed count the device must still have.
    m.actionAnswers.delete_set=[{status:409,body:{error:"storage_busy",message:"busy"}}];
    await deleteSet("so-3a4739b9");
    await page.locator("dialog[open] button.danger").click();
    await page.waitForFunction(()=>{const node=document.querySelector('[data-set-id="so-3a4739b9"] [data-set-error]');return node&&!node.hidden;});
    assert.strictEqual(await page.textContent('[data-set-id="so-3a4739b9"] [data-set-error]'),D["stakeout.error.storage_busy"],label+": busy refusal at the set");
    assert.deepStrictEqual(m.posts.pop(),{action:"delete_set",set_id:"so-3a4739b9",expected_confirmed:0,project_id:"p1"},label+": delete_set body");
    // With WP4 A: the count from sets[i].progress; without it the button is locked.
    m.wp4a=true;m.progressEntry["so-3a4739b9"]={confirmed:2,verified:1,manual:1,skipped:0};
    await openOverview("p1");
    m.actionAnswers.delete_set=[{status:409,body:{error:"storage_busy",message:"busy"}}];
    await deleteSet("so-3a4739b9");
    await page.locator("dialog[open] button.danger").click();
    await page.waitForFunction(()=>{const node=document.querySelector('[data-set-id="so-3a4739b9"] [data-set-error]');return node&&!node.hidden;});
    assert.strictEqual(m.posts.pop().expected_confirmed,2,label+": WP4 A count");
    m.progressEntry["so-3a4739b9"]=null;
    await openOverview("p1");
    assert(await (await openSet("so-3a4739b9")).locator(".danger").isDisabled(),label+": removal locked while the progress is unknown");
    assert.strictEqual(await page.textContent('[data-set-id="so-3a4739b9"] button.danger .kit-reason'),D["stakeout.delete_blocked_unknown"],label+": the reason");
    m.wp4a=false;m.progressEntry={};
    await openOverview("p1");
    const setsBefore=m.setRequests.length;
    await deleteSet("so-3a4739b9");
    await page.locator("dialog[open] button.danger").click();
    await page.waitForSelector('[data-set-id="so-3a4739b9"]',{state:"detached"});
    assert.strictEqual(m.setRequests.length,setsBefore,label+": no set download after the removal");
    m.sets.p1=[structuredClone(STAKEOUT_SET_DOC)];
    // (e) four sets lock the import with a reason (#113 A2: in the import sheet above the tab).
    m.extraSummaries.p1=[1,2,3].map(n=>({set_id:"so-0000000"+n,state:"damaged"}));
    // A closed sheet takes its own entry back (asynchronously; it stays a forward entry), so (f) counts from before the sheet
    // and waits until the sheet's history has settled.
    await openOverview("p1");const length=await page.evaluate(()=>history.length);
    await page.click(importButton);await page.waitForSelector("dialog.stakeout-import-sheet[open] .kit-drop");
    await page.waitForFunction(text=>document.querySelector("dialog.stakeout-import-sheet[open]").textContent.includes(text),D["stakeout.import_blocked_sets"]);
    await page.keyboard.press("Escape");await page.waitForSelector("dialog.stakeout-import-sheet[open]",{state:"detached"});
    await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet));
    m.extraSummaries={};
    // (f) an unknown sub-path becomes the overview without a new history entry.
    // #110: an unknown stakeout sub-path falls back to its project (prefix fallback of the route model).
    await go("projects/p1/stakeout/bogus");
    await page.waitForFunction(()=>location.hash==="#projects/p1");
    await page.waitForSelector(".map-workspace");
    assert.strictEqual(await page.evaluate(()=>history.length),length+1,label+": the bogus hash itself is the only new entry");
  }
  await setLanguage("en");
  // (g) device load (#113 A1, R-195): the tab reads /api/stakeout/live every 2 s and the project page /api/ui/live every
  // 2 s (#117 refreshMap), never two live requests at once; the pill stays Live; a 503 shows, the next packet heals.
  stakeoutReset();await openOverview("p1");
  const from=requestLog.length,liveFrom=m.liveRequests.length;
  await page.waitForTimeout(10000);
  const liveCount=m.liveRequests.length-liveFrom,uiLive=requests("/api/ui/live",from).length;
  assert(liveCount>=4&&liveCount<=6,"stakeout: 4 to 6 stakeout live requests in 10 s, got "+liveCount);
  assert(uiLive>=4&&uiLive<=6&&liveCount+uiLive<=12,"stakeout: 4 to 6 page live requests in 10 s, got "+uiLive);
  assert.strictEqual(requests("/api/tracking/map",from).length,0,"stakeout: no map poll");
  assert.strictEqual(m.liveMaxOpen,1,"stakeout: never two live requests at once");
  await page.waitForTimeout(2000);
  assert.strictEqual(await pill(),"live","stakeout: the header pill is Live after 12 s");
  // R-63: one failed live answer changes nothing at once; only frame age (held from 3 s, disconnected from 10 s) does.
  m.liveQueue.push({status:503,body:{error:"unavailable",message:"Temporarily unavailable"}});
  for(let i=0;i<4;i++){await page.waitForTimeout(500);assert.notStrictEqual(await pill(),"error","stakeout: one failed answer never disconnects");}
  await page.waitForFunction(()=>document.getElementById("live-state").dataset.link==="live");
  // (h) layouts and touch targets.
  for(const width of [320,360,390,480,1280]){
    await page.setViewportSize({width,height:800});await page.waitForTimeout(200);
    assertLayout(await layoutAudit(page),"stakeout tab "+width);
    assert.deepStrictEqual(await smallTargets(),[],"stakeout tab "+width+": touch targets");
  }
  await page.setViewportSize({width:320,height:640});
  await page.click(settingsButton);await page.waitForSelector("dialog.stakeout-settings[open]");
  await assertSheetLayout(page,"stakeout settings 320");
  await page.keyboard.press("Escape");await page.waitForSelector("dialog.stakeout-settings",{state:"detached"});
  await page.setViewportSize({width:360,height:900});
  for(const lang of ["en","de"]){
    const D=T[lang],label="stakeout calm "+lang;
    await setLanguage(lang);
    // (i) a calm first overview: one notice, no error, no automatic retry; the tap loads again (the tab's callout).
    await go("projects");await page.waitForFunction(()=>!document.querySelector(".stakeout-page"));await page.waitForTimeout(500);
    stakeoutReset();m.overviewAnswers.push({status:503,body:{error:"stakeout_busy",message:"busy"}});
    const overviewFrom=m.overviewRequests.length;
    await go("projects/p1/stakeout");
    await page.waitForSelector('[data-notice="stakeout-calm"][data-code="stakeout_busy"]');
    assert.strictEqual(await page.locator('[data-notice="stakeout-calm"]').count(),1,label+": one calm notice");
    assert((await page.textContent('[data-notice="stakeout-calm"]')).includes(D["stakeout.calm.stakeout_busy"]),label+": calm text");
    const liveStart=m.liveRequests.length;
    await page.waitForTimeout(5000);
    assert.strictEqual(m.overviewRequests.length-overviewFrom,1,label+": no automatic retry");
    const calmLive=m.liveRequests.length-liveStart;
    assert(calmLive>=2&&calmLive<=3,label+": the live poll keeps its pace (2 s), got "+calmLive);
    assert.strictEqual(await dockErrors(),0,label+": no error in the dock");
    await page.click(TAB+" .kit-callout button");
    await page.waitForSelector(TAB+" [data-set-id]");
    assert.strictEqual(m.overviewRequests.length-overviewFrom,2,label+": one more overview per tap");
    assert.strictEqual(await page.locator('[data-notice="stakeout-calm"]').count(),0,label+": the notice is gone");
    // (j) a calm refresh (the tab's return reads the overview again) keeps the page; a calm live answer never turns the
    // pill into an error.
    await openOverview("p1");
    await mark(TAB+' [data-part="sets"]');
    m.overviewAnswers.push({status:503,body:{error:"stakeout_write_uncertain",message:"locked"}});
    await page.locator('[data-project-tab="lines"]').click();await page.locator('[data-project-tab="stakeout"]').click();
    await page.waitForSelector(TAB+' [data-notice="stakeout-calm"][data-code="stakeout_write_uncertain"]');
    assert(await marked(TAB+' [data-part="sets"]'),label+": the set list stays");
    assert((await page.textContent('[data-notice="stakeout-calm"]')).includes(D["stakeout.calm.stakeout_write_uncertain"]),label+": write latch text");
    assert.strictEqual(await dockErrors(),0,label+": no dock error on a calm refresh");
    for(let i=0;i<4;i++)m.liveQueue.push({status:503,body:{error:"stakeout_write_uncertain",message:"locked"}});
    for(let i=0;i<6;i++){await page.waitForTimeout(500);assert.notStrictEqual(await pill(),"error",label+": the pill never shows unreachable");}
    assert.strictEqual(await page.locator('[data-notice="stakeout-calm"]').count(),1,label+": still one notice");
    m.actionAnswers.delete_set=[{status:503,body:{error:"stakeout_write_uncertain",message:"locked"}}];
    await deleteSet("so-3a4739b9");
    await page.locator("dialog[open] button.danger").click();
    await page.waitForFunction(()=>{const node=document.querySelector('[data-set-id="so-3a4739b9"] [data-set-error]');return node&&!node.hidden;});
    assert.strictEqual(await page.textContent('[data-set-id="so-3a4739b9"] [data-set-error]'),D["stakeout.error.stakeout_write_uncertain"],label+": the latch at the set");
    assert.strictEqual(await page.locator('[data-set-id="so-3a4739b9"]').count(),1,label+": the set stays");
    tracking.active_project_id="p1";
    // (j, ruling 29.10.) the device reports the latch in 200 answers: the packet reason and the overview flag.
    stakeoutReset();m.wp4a=true;m.writeUncertain=true;
    await openOverview("p1");
    await page.waitForSelector('[data-notice="stakeout-calm"][data-code="stakeout_write_uncertain"]');
    m.writeUncertain=false;m.packet.guidance={...m.packet.guidance,reasons:["write_uncertain"]};
    await page.waitForTimeout(2500);
    assert.strictEqual(await page.locator('[data-notice="stakeout-calm"][data-code="stakeout_write_uncertain"]').count(),1,label+": the packet reason keeps the notice");
    assert.strictEqual(await pill(),"live",label+": the pill stays Live with the latch");
    m.packet.guidance={...m.packet.guidance,reasons:[]};
  }
  // Task 5: the import sheet above the stakeout tab (#113 A2), in English and German.
  const golden=JSON.parse(fs.readFileSync(root+"/tests/fixtures/stakeout_sample_package.json","utf8"));
  const SHEET_OPEN="dialog.stakeout-import-sheet[open]",fileInput=SHEET_OPEN+" input[type=file]",submitButton=SHEET_OPEN+' [data-action="submit"]';
  const openImport=async()=>{await openOverview("p1");await page.click(importButton);await page.waitForSelector(fileInput,{state:"attached"});};
  // A closed sheet takes its history entry back asynchronously; the next navigation waits for it (no entry left behind).
  const sheetGone=async()=>{await page.waitForSelector(SHEET_OPEN,{state:"detached",timeout:8000});await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet));},closeImport=async()=>{await page.keyboard.press("Escape");await sheetGone();};
  const submitLabel=()=>page.locator(submitButton).evaluate(node=>node.kitModel().label);
  const pick=(name,text)=>page.setInputFiles(fileInput,text===undefined?root+"/tests/fixtures/"+name:{name,mimeType:"application/geo+json",buffer:Buffer.from(text)});
  const importError=()=>page.waitForFunction(()=>{const node=document.querySelector("dialog.stakeout-import-sheet[open] [data-import-error]");return node&&!node.hidden;});
  const pointCollection=coordinates=>JSON.stringify({type:"FeatureCollection",features:[{type:"Feature",properties:{name:"P"},geometry:{type:"Point",coordinates}}]});
  for(const lang of ["en","de"]){
    const D=T[lang],label="stakeout import "+lang;
    stakeoutReset();tracking.active_project_id="p1";await setLanguage(lang);
    // (a) sample file: preview, the selection and the request body of the language's package.
    await openImport();
    assert.strictEqual(await page.evaluate(()=>location.hash),"#projects/p1/stakeout",label+": the sheet lies above the tab");
    await pick("stakeout_sample.geojson");
    await page.waitForSelector(".import-preview .import-part");
    const names=await page.$$eval(".import-part .import-part-name",nodes=>nodes.map(node=>node.textContent));
    assert.deepStrictEqual(names,["Line A",fill(D["stakeout.default_point"],{n:2}),"Manhole","Route B (1)","Route B (2)","Area (1)"],label+": parts");
    assert.strictEqual(await page.locator('.import-part[data-part="0"] input[data-coord]:checked').count(),4,label+": Line A all four vertices chosen");
    assert.strictEqual(await page.locator('.import-part[data-part="5"] input[data-coord]:checked').count(),3,label+": polygon selects each distinct ring vertex once");
    assert.strictEqual(await page.locator(".import-skipped li").count(),0,label+": polygon ring is supported");
    assert((await page.textContent(SHEET_OPEN+" .kit-drop-result")).includes(fill(D["stakeout.import_checked"],{count:15,parts:6})),label+": count in the zone");
    assert.strictEqual(await submitLabel(),fill(D["stakeout.import_submit"],{count:15}),label+": submit label");
    await page.click(submitButton);await sheetGone();
    assert.strictEqual(await page.evaluate(()=>location.hash),"#projects/p1/stakeout",label+": back on the tab");
    const expected=structuredClone(golden);expected.project_id="p1";
    expected.source.skipped=[];expected.source.skipped_total=0;
    // Explicit #99 ring expectation from feature 4 of the unchanged synthetic file.
    // The package retains the closing coordinate for line geometry, but creates only three targets.
    expected.parts.push({kind:"line",name:"Area (1)",feature_index:4,geometry_index:0,coords_total:4,coords_thinned:false,
      coords_e8:[[1000000000,5100000000,null],[1000100000,5100000000,null],[1000100000,5100100000,null],[1000000000,5100000000,null]]});
    expected.targets.push(
      {part_index:5,coord_index:0,name:"Area (1) / P001",lat_e8:5100000000,lon_e8:1000000000,alt_import:null,props:{}},
      {part_index:5,coord_index:1,name:"Area (1) / P002",lat_e8:5100000000,lon_e8:1000100000,alt_import:null,props:{}},
      {part_index:5,coord_index:2,name:"Area (1) / P003",lat_e8:5100100000,lon_e8:1000100000,alt_import:null,props:{}});
    for(const item of expected.parts.concat(expected.targets))if(item.name==="Point 2")item.name=fill(D["stakeout.default_point"],{n:2});
    assert.deepStrictEqual(m.imports[0],expected,label+": the request body is the package of this language");
    // (b) the mixed file: every skip and hint, the overlap with both names, the every-n help.
    await openImport();
    await pick("stakeout_mixed.geojson");
    await page.waitForSelector(".import-preview .import-part");
    assert.strictEqual(await page.locator(".import-skipped li").count(),4,label+": four skipped features");
    const unsupported=await page.textContent(".import-skipped");
    assert(unsupported.includes("GeometryCollection")&&unsupported.includes(D["stakeout.skip_unsupported_geometry"]),label+": unsupported geometry remains explained");
    for(const code of ["closed_line","zero_segments","extra_position_elements","props_trimmed","long_line","overlap","extent"])
      assert(await page.locator('.import-hints [data-hint="'+code+'"]').count()>=1,label+": hint "+code);
    const overlap=await page.textContent('.import-hints [data-hint="overlap"]');
    assert(overlap.includes("Overlap A")&&overlap.includes("Overlap B"),label+": both names of the overlap");
    assert.strictEqual(await submitLabel(),fill(D["stakeout.import_submit"],{count:141}),label+": all 141 chosen");
    const track=page.locator('.import-part[data-part="11"]');
    await track.locator("summary").click();
    await track.locator("[data-every]").fill("7");
    await track.locator('[data-action="every"]').click();
    assert.strictEqual(await submitLabel(),fill(D["stakeout.import_submit"],{count:141-120+18}),label+": every 7th of the 120");
    // (c) blocking files never send; a device refusal names its path.
    const posts=m.imports.length;
    await pick("broken.geojson",'{"type":"FeatureCollection","features":[');
    await page.waitForSelector('[data-import-block="invalid_json"]');
    assert(await page.locator(submitButton).isDisabled(),label+": broken file blocks");
    await pick("mercator.geojson",JSON.stringify({type:"FeatureCollection",crs:{type:"name",properties:{name:"urn:ogc:def:crs:EPSG::3857"}},features:[]}));
    await page.waitForSelector('[data-import-block="crs_not_wgs84"]');
    assert((await page.textContent('[data-import-block="crs_not_wgs84"]')).includes(D["import.crs_not_wgs84"]),label+": CRS text");
    await pick("high.geojson",pointCollection([10,51,150000]));
    await page.waitForSelector('[data-import-block="coordinate_out_of_range"]');
    assert((await page.textContent('[data-import-block="coordinate_out_of_range"]')).includes("features[0].geometry.coordinates[2]"),label+": height path");
    assert.strictEqual(m.imports.length,posts,label+": no POST for blocked files");
    await pick("stakeout_sample.geojson");
    await page.waitForSelector(".import-preview .import-part");
    m.importAnswers.push({status:400,body:{error:"coordinate_out_of_range",message:"Out of range",path:"targets[3].lat_e8"}});
    await page.click(submitButton);
    await importError();
    const refusal=await page.textContent(SHEET_OPEN+" [data-import-error]");
    assert(refusal.includes(D["import.coordinate_out_of_range"])&&refusal.includes("targets[3].lat_e8"),label+": the device path "+refusal);
    // (d) a recording line and an import already done: the refusal is named in the sheet (pausing lives with the mode switch
    // of the field, #113 A2), nothing pauses here, the same import can be sent again.
    const pauses=trackingPostLog.length;
    m.importAnswers.push({status:409,body:{error:"recording_active",message:"Recording"}});
    await page.click(submitButton);
    await importError();
    assert(!(await page.locator(submitButton).isDisabled()),label+": send again possible");
    m.importAnswers.push({status:409,body:{error:"already_imported",message:"Imported",set_id:"so-3a4739b9"}});
    await page.click(submitButton);
    await importError();
    assert.deepStrictEqual(trackingPostLog.slice(pauses).map(post=>post.action),[],label+": the sheet never pauses");
    await closeImport();
    // (e, review finding 2) a slow import keeps the sheet (no close), the button, the checkboxes and the zone locked; one
    // import only; its own answer closes the sheet and reports once on the tab.
    await openImport();await pick("stakeout_sample.geojson");await page.waitForSelector(".import-preview .import-part");
    const sent=m.imports.length;m.importAnswers.push({delay:2500});
    await page.click(submitButton);
    await page.waitForTimeout(300);
    await page.evaluate(()=>document.querySelector('dialog.stakeout-import-sheet[open] .import-part[data-part="0"] input[data-coord="1"]').click());
    assert(await page.locator(submitButton).isDisabled(),label+": the button stays locked after a checkbox change");
    assert(await page.locator(SHEET_OPEN+" .kit-drop-target").isDisabled(),label+": no new file during the import");
    assert(await page.locator('.import-part[data-part="0"] input[data-coord="1"]').isDisabled(),label+": the selection is locked during the import");
    await page.keyboard.press("Escape");await page.waitForTimeout(100);assert.strictEqual(await page.locator(SHEET_OPEN).count(),1,label+": the sheet stays while sending");
    await page.evaluate(()=>document.querySelector('dialog.stakeout-import-sheet[open] [data-action="submit"]').click());
    await sheetGone();await page.waitForSelector(".feedback-dock .feedback-item.ok",{timeout:8000});
    assert.strictEqual(await page.evaluate(()=>location.hash),"#projects/p1/stakeout",label+": the success stays on the tab");
    assert.strictEqual(m.imports.length-sent,1,label+": one import only");
    // (f) narrow layout with a long part name.
    await page.setViewportSize({width:320,height:700});
    await openImport();
    await pick("long.geojson",JSON.stringify({type:"FeatureCollection",features:[{type:"Feature",properties:{name:"W".repeat(80)},geometry:{type:"LineString",coordinates:[[10,51],[10.0001,51]]}}]}));
    await page.waitForSelector(".import-preview .import-part");
    assertLayout(await layoutAudit(page),label+": import 320");
    assert.deepStrictEqual(await smallTargets(),[],label+": import 320 touch targets");
    await closeImport();
    await page.setViewportSize({width:360,height:900});
  }
  // Task 6: the target list in walking order.
  const openList=async(id="p1")=>{await openOverview(id);await page.waitForSelector(ROW);};
  const rowStatus=tid=>page.getAttribute(row(tid),"data-status");
  const roverAtReference=()=>{m.packet={...m.packet,position:{...m.packet.position,lat_e8:5100000000,lon_e8:1000000000}};};
  for(const lang of ["en","de"]){
    const D=T[lang],label="stakeout list "+lang;
    stakeoutReset();tracking.active_project_id="p1";await setLanguage(lang);roverAtReference();
    // (a) twelve rows in file order, all open, the distance of Point 2 from the rover; "—" without a usable frame.
    await openList();
    const tids=await page.$$eval(ROW,rows=>rows.map(row=>row.dataset.tid));
    assert.deepStrictEqual(tids,STAKEOUT_SET_DOC.targets.map(target=>target.tid),label+": file order");
    const open=await page.$$eval(ROW,rows=>rows.map(row=>row.dataset.status));
    assert.deepStrictEqual([...new Set(open)],["open"],label+": every target open without WP4");
    assert((await page.textContent(row("so-3a4739b9/1/1"))).includes(D["stakeout.status.open"]),label+": status text");
    await page.waitForFunction(([selector,text])=>{const node=document.querySelector(selector);return node&&node.textContent.includes(text);},[row("so-3a4739b9/2/1"),number(lang,0.05,2)+" m"]);
    assert.strictEqual(await page.getAttribute(row("so-3a4739b9/2/1"),"href"),"/#measure/stakeout/so-3a4739b9%2F2%2F1",label+": row link to the guide");
    m.packet={...m.packet,stale:true};
    await page.waitForFunction(selector=>document.querySelector(selector).textContent.includes("—"),row("so-3a4739b9/2/1"));
    m.packet={...m.packet,stale:false};
    // (b) reversing Line A: one set_order, the rows turn round, the switch is pressed.
    await (await openSet("so-3a4739b9")).locator('[data-part-id="so-3a4739b9/1"]').click();
    await page.waitForFunction(()=>document.querySelector('#project-stakeout [data-part-id="so-3a4739b9/1"]').getAttribute("aria-checked")==="true");
    const post=m.posts.pop();
    assert.deepStrictEqual({action:post.action,part_id:post.part_id,reversed:post.reversed},{action:"set_order",part_id:"so-3a4739b9/1",reversed:true},label+": set_order");
    await page.waitForFunction(()=>document.querySelector('#project-stakeout [data-target-list] [data-tid^="so-3a4739b9/1/"]').dataset.tid==="so-3a4739b9/1/4");
    const lineA=await page.$$eval('#project-stakeout [data-target-list] [data-tid^="so-3a4739b9/1/"]',rows=>rows.map(row=>row.dataset.tid));
    assert.deepStrictEqual(lineA,["so-3a4739b9/1/4","so-3a4739b9/1/3","so-3a4739b9/1/2","so-3a4739b9/1/1"],label+": P004 to P001");
    m.actionAnswers.set_order=[{status:409,body:{error:"project_not_active",message:"Not active"}}];
    await (await openSet("so-3a4739b9")).locator('[data-part-id="so-3a4739b9/4"]').click();
    await page.waitForSelector(TAB+' [data-set-id="so-3a4739b9"] [data-set-error]:not([hidden])');
    assert.strictEqual(await page.getAttribute(TAB+' [data-part-id="so-3a4739b9/4"]',"aria-checked"),"false",label+": order unchanged on a refusal");
    // (c) a slow set download and leaving: no list on the next page.
    stakeoutReset();m.setDelay=2500;
    await go("projects/p1/stakeout/targets");
    await page.waitForSelector(TAB+" .stakeout-page");
    await go("projects");await page.waitForFunction(()=>!document.querySelector(".stakeout-page"));
    await go("projects/p1/stakeout");
    await page.waitForSelector(TAB+" .stakeout-page");
    await page.waitForTimeout(3000);
    assert.strictEqual(await page.locator(ROW).count(),12,label+": the current tab owns the unified list after the old request is aborted");
    m.setDelay=0;
    // (d) the packet's status of the selected target wins over the model.
    stakeoutReset();
    await openList();
    m.packet={...m.packet,target:{tid:"so-3a4739b9/2/1",lat_e8:5100000027,lon_e8:999999943,status:"confirmed"}};
    await page.waitForFunction(selector=>document.querySelector(selector).dataset.status==="confirmed",row("so-3a4739b9/2/1"));
    assert((await page.textContent(row("so-3a4739b9/2/1"))).includes(D["stakeout.status.confirmed"]),label+": confirmed mark");
    assert.strictEqual(await rowStatus("so-3a4739b9/1/1"),"open",label+": the others stay");
    // (e) narrow layout.
    await page.setViewportSize({width:320,height:700});await page.waitForTimeout(200);
    assertLayout(await layoutAudit(page),label+": list 320");
    assert.deepStrictEqual(await smallTargets(),[],label+": list 320 touch targets");
    await page.setViewportSize({width:360,height:900});
    // (f) WP4 A without the list: every row unknown, no next open target; later a packet marks one row unknown.
    stakeoutReset();m.wp4a=true;
    await openList();
    const statuses=await page.$$eval(ROW,rows=>rows.map(row=>row.dataset.status));
    assert.deepStrictEqual([...new Set(statuses)],["unknown"],label+": all unknown with WP4 A");
    assert((await page.textContent(row("so-3a4739b9/1/1"))).includes(D["stakeout.status.unknown"]),label+": unknown mark");
    await openOverview("p1");
    await page.waitForFunction(selector=>document.querySelector(selector).textContent.length>0,progressBar);
    await page.waitForTimeout(500);
    assert(await page.locator(TAB+' [data-action="guide"]').isDisabled(),label+": no next open target while unknown");
    stakeoutReset();
    m.packet={...m.packet,target:{tid:"so-3a4739b9/2/1",lat_e8:5100000027,lon_e8:999999943,status:"unknown"}};
    await openList();
    await page.waitForFunction(selector=>document.querySelector(selector).dataset.status==="unknown",row("so-3a4739b9/2/1"));
    const others=await page.$$eval(ROW,rows=>rows.filter(row=>row.dataset.status==="unknown").map(row=>row.dataset.tid));
    assert.deepStrictEqual(others,["so-3a4739b9/2/1"],label+": only Point 2 unknown");
  }
  // Task 8 (#113 B1, Q14): the guidance is the stakeout mode of the field page; its view, owner rules, result card and
  // context column are covered by 93-stakeout-guide (browser) and test_ui_stakeout_guide (host). Kept here: the bookmark
  // of a target selects that target, and a target of a thinned line beyond 2000 (Task 2 package) can be chosen and guided.
  const openTarget=async tid=>{await go("projects");await page.waitForSelector(".project-list");await go("measure/stakeout/"+encodeURIComponent(tid));await page.waitForSelector(".field-lead .stakeout-guide .guide-name");};
  const selects=()=>m.posts.filter(post=>post.action==="select_target");
  const waitSelects=async count=>{for(let i=0;i<50&&selects().length<count;i++)await page.waitForTimeout(100);};
  const named=name=>page.waitForFunction(text=>document.querySelector(".stakeout-guide .guide-name").textContent===text,name);
  for(const lang of ["en","de"]){
    const label="stakeout guide "+lang;
    stakeoutReset();tracking.active_project_id="p1";await setLanguage(lang);
    await openTarget("so-3a4739b9/2/1");await waitSelects(1);await named("Point 2");
    assert.deepStrictEqual(selects().map(post=>post.tid),["so-3a4739b9/2/1"],label+": one select_target of the bookmarked target");
    stakeoutReset();
    const thinned=structuredClone(STAKEOUT_SET_DOC);thinned.set_id="so-0000abcd";thinned.targets=[{...thinned.targets[4],tid:"so-0000abcd/1/3000",part_id:"so-0000abcd/1",seq:3000,coord_index:2999,name:"Recorded / P3000"}];
    thinned.parts=[{...thinned.parts[0],part_id:"so-0000abcd/1",coords_total:3000,coords_thinned:true}];
    m.sets.p1.push(thinned);
    await openTarget("so-0000abcd/1/3000");await waitSelects(1);await named("Recorded / P3000");
    assert.deepStrictEqual(selects().map(post=>post.tid),["so-0000abcd/1/3000"],label+": select_target of the thinned endpoint");
  }
  // (h) layout matrix: every stakeout page and the sheet at five widths in both languages.
  for(const lang of ["en","de"]){
    await setLanguage(lang);
    for(const width of [320,360,390,480,1280]){
      const label="stakeout layout "+lang+" "+width;
      await page.setViewportSize({width,height:width===1280?900:760});
      stakeoutReset();
      const audit=async name=>{await page.waitForTimeout(250);assertLayout(await layoutAudit(page),label+" "+name);assert.deepStrictEqual(await smallTargets(),[],label+" "+name+": touch targets");};
      await openOverview("p1");await audit("overview");
      await page.click(settingsButton);await page.waitForSelector("dialog.stakeout-settings[open]");
      await assertSheetLayout(page,label+" settings");await page.keyboard.press("Escape");await page.waitForSelector("dialog.stakeout-settings",{state:"detached"});
      await openImport();await pick("stakeout_sample.geojson");await page.waitForSelector(".import-preview .import-part");await audit("import");await closeImport();
      await openList();await audit("list");
      await openTarget("so-3a4739b9/2/1");await audit("guide");
    }
  }
  await page.setViewportSize({width:360,height:900});
  await setLanguage("en");
  stakeoutReset();tracking.active_project_id="p1";
  assert.deepStrictEqual(errors,[],"stakeout: page errors");
}


// #96: local synthetic images stand in for the public service; no Internet needed.
async function testImagery(page){
  const errors=[];page.on("pageerror",error=>errors.push(error.message));
  const I=require(root+"/i18n.js").dictionaries,network={mode:"ok",calls:[],releases:[]};
  const pixels=Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><path fill="#19384e" d="M0 0h256v256H0z"/><path fill="#e7edc5" d="M0 0h128v128H0z"/><path fill="#53812c" d="M128 128h128v128H128z"/></svg>');
  await page.context().addCookies([{name:"provider_private",value:"must-not-be-sent",url:"https://tiles.maps.eox.at"}]);
  await page.route("https://**/*",async route=>{
    const request=route.request();network.calls.push({url:request.url(),headers:request.headers()});
    const mode=network.mode;if(mode==="hold")await new Promise(resolve=>network.releases.push(resolve));
    if(mode==="fail")return route.abort("internetdisconnected").catch(()=>{});
    return route.fulfill({status:200,contentType:"image/svg+xml",headers:{"Access-Control-Allow-Origin":request.headers().origin||"*","Cache-Control":"no-store"},body:pixels}).catch(()=>{});
  });
  const toggle=()=>page.locator('[data-imagery-toggle]'),ready=()=>page.waitForFunction(()=>[...document.querySelectorAll('.imagery-piece img')].some(img=>img.complete&&img.naturalWidth&&getComputedStyle(img.parentElement).visibility==="visible"));
  const drift=()=>page.evaluate(()=>{
    const svg=document.querySelector('.survey-map'),world=svg.mapWorld.getScreenCTM();let worst=0;
    for(const node of document.querySelectorAll('.imagery-piece')){if(getComputedStyle(node).visibility!=="visible")continue;
      const box=node.dataset.imageryBbox.split(',').map(Number),rect=node.querySelector('img').getBoundingClientRect();
      for(const [x,y]of[[.1,.2],[.5,.5],[.85,.8]]){const lon=box[0]+x*(box[2]-box[0]),lat=box[3]-y*(box[3]-box[1]),point=svg.project([lon*1e8,lat*1e8]),screen=new DOMPoint(...point).matrixTransform(world);
        worst=Math.max(worst,Math.abs(screen.x-(rect.left+x*rect.width)),Math.abs(screen.y-(rect.top+y*rect.height)));}}
    return worst;
  });
  await page.evaluate(()=>localStorage.removeItem("rtk-imagery-devices"));
  await go(page,"projects/p1",".map-panel");await page.locator('.map-menu > summary').click();await page.waitForTimeout(600);
  assert.strictEqual(await toggle().getAttribute("aria-pressed"),"false");assert.strictEqual(network.calls.length,0,"default off sends no external request");
  const originalBox=await page.locator('.map-world').evaluate(node=>{const b=node.getBBox();return[b.x,b.y,b.width,b.height];}),maps=mockBoard.mapRequests,metadata=requestLog.filter(row=>row.path==="/api/tracking"&&row.method==="GET").length;
  await toggle().click();await ready();
  assert(network.calls.length>0&&network.calls.length<=2,"at most two initial image pieces");
  assert.strictEqual(mockBoard.mapRequests,maps,"background does not reload measured map");
  assert.strictEqual(requestLog.filter(row=>row.path==="/api/tracking"&&row.method==="GET").length,metadata,"background does not reread metadata");
  assert((await page.locator('.imagery-attribution').innerText()).includes("2016 · 10 m"));
  assert.strictEqual(await page.locator('.imagery-attribution a[href="https://creativecommons.org/licenses/by/4.0/"]').count(),1);
  assert.strictEqual(await page.locator('.imagery-attribution a[href="https://cloudless.eox.at"]').count(),1);
  for(const call of network.calls){assert(!call.headers.referer&&!call.headers.cookie&&!call.headers.authorization,"no referrer or credentials to provider");const query=new URL(call.url).searchParams;assert.strictEqual(query.get("VERSION"),"1.1.1");assert.strictEqual(query.get("SRS"),"EPSG:4326");assert(Number(query.get("WIDTH"))<=1024&&Number(query.get("HEIGHT"))<=1024);}
  assert.deepStrictEqual(await page.locator('.map-world').evaluate(node=>{const b=node.getBBox();return[b.x,b.y,b.width,b.height];}),originalBox,"raster does not change fill-box transform origin");
  assert(await drift()<.1,"initial imagery and vectors share exact projector");
  const beforeZoom=network.calls.length;
  await page.locator('.map-tools').getByRole('button',{name:'Zoom in',exact:true}).click();
  await page.waitForTimeout(700);assert(await drift()<.1,"zoom preserves subpixel alignment");
  assert.strictEqual(network.calls.length,beforeZoom,"small zoom reuses loaded image");
  const mapBox=await page.locator('.survey-map').boundingBox();
  await page.mouse.move(mapBox.x+30,mapBox.y+mapBox.height*.6);await page.mouse.down();await page.mouse.move(mapBox.x+105,mapBox.y+mapBox.height*.65,{steps:5});await page.mouse.up();
  await page.waitForTimeout(800);await ready();assert(await drift()<.1,"pan preserves subpixel alignment");
  await page.locator('.map-tools').getByRole('button',{name:'Center position',exact:true}).click();await page.waitForTimeout(700);await ready();assert(await drift()<.1,"centre/redraw preserve alignment");
  const beforeSelection=network.calls.length;
  await page.locator('[data-project-tab="points"]').click();await page.locator('.point-row').first().click();await page.waitForSelector('.point-card');await page.waitForTimeout(500);
  assert.strictEqual(network.calls.length,beforeSelection,"graphic replacement does not duplicate image requests");assert(await drift()<.1);
  const stable=network.calls.length;await page.waitForTimeout(1200);assert.strictEqual(network.calls.length,stable,"no request loop on an unchanged view");
  const viewport=page.viewportSize();for(const width of[1280,320,viewport.width]){await page.setViewportSize({width,height:viewport.height});await page.waitForTimeout(800);await ready();assert(await drift()<.1,'responsive resize preserves imagery alignment at '+width);assertLayout(await layoutAudit(page),'imagery responsive layout '+width);}
  for(const theme of["light","dark","high-contrast","auto"]){await page.emulateMedia({colorScheme:theme==="auto"?"dark":"light"});await page.evaluate(value=>RtkI18n.setTheme(value),theme);
    assert.deepStrictEqual(await auditContrast(page,'.imagery-controls,.imagery-controls *,.imagery-attribution,.imagery-attribution *'),[],theme+": background controls/credit contrast");
    assertLayout(await layoutAudit(page),theme+": imagery layout");
    assert(await page.locator('.imagery-outline').count(),theme+": measured/plan vectors have opaque casing over imagery");}
  await toggle().click();network.mode="fail";await toggle().click();
  await page.waitForFunction(text=>document.querySelector('.imagery-status')?.textContent===text,I.en["ui.imagery_failed"]);
  assert(await page.locator('.imagery-attribution').isVisible(),"attribution remains visible on failure");
  await openProjectActions(page);assert(await page.locator('[data-project-action="rename"]').isEnabled());await closeProjectOptions(page);
  const failures=network.calls.length;await page.locator('.map-tools').getByRole('button',{name:'Zoom in',exact:true}).click();await page.waitForTimeout(1200);
  assert.strictEqual(network.calls.length,failures,"offline errors do not retry on every redraw");
  network.mode="ok";await page.getByRole('button',{name:I.en["ui.imagery_retry"],exact:true}).click();await ready();
  await toggle().click();network.mode="hold";const held=network.calls.length;await toggle().click();
  await page.waitForFunction(()=>document.querySelector('.imagery-piece')!==null);await page.waitForTimeout(200);
  assert(network.calls.length>held);await toggle().click();network.releases.splice(0).forEach(release=>release());network.mode="ok";await page.waitForTimeout(400);
  assert.strictEqual(await page.locator('.imagery-piece').count(),0,"late image cannot revive a disabled background");
  assert.strictEqual(await toggle().getAttribute("aria-pressed"),"false");
  // Source changes stay off; only public, keyless HTTPS source metadata is stored.
  await page.locator('.imagery-config summary').click();const form=page.locator('.imagery-form');
  await form.locator('[name="name"]').fill('Unsaved synthetic source draft');await toggle().click();await ready();
  assert.strictEqual(await form.locator('[name="name"]').inputValue(),'Unsaved synthetic source draft','background phase changes preserve unsaved source edits');await toggle().click();
  await form.locator('[name="url"]').fill('https://name:password@imagery.example.invalid/wms');await form.locator('button[type="submit"]').click();
  assert(await form.locator('[role="alert"]').isVisible(),"credential URL is refused locally");
  const config={url:'https://imagery.example.invalid/wms',layer:'synthetic_ortho',name:'Synthetic & <open> "ortho"',credit:'Project',site:'https://example.invalid/source',license:'https://creativecommons.org/publicdomain/zero/1.0/'};
  for(const [key,value]of Object.entries(config))await form.locator('[name="'+key+'"]').fill(value);
  const beforeSave=network.calls.length;await form.locator('button[type="submit"]').click();await page.waitForTimeout(400);assert.strictEqual(network.calls.length,beforeSave,"saving a source never enables it");
  await toggle().click();await ready();assert(new URL(network.calls.at(-1).url).hostname==="imagery.example.invalid");
  assert.strictEqual(await page.locator('.imagery-status').textContent(),I.en['ui.imagery_ready'].replace('{source}',config.name),'source name shown verbatim, not HTML-escaped text');
  const prefs=await page.evaluate(()=>JSON.parse(localStorage.getItem('rtk-imagery-devices')));assert.deepStrictEqual(Object.keys(prefs[0].config).sort(),Object.keys(config).sort());assert.strictEqual(prefs[0].id,'dev-1');
  const identityBefore=requestLog.filter(row=>row.path==='/api/access').length;
  await page.reload();await page.waitForSelector('.map-panel');await ready();
  assert.strictEqual(requestLog.filter(row=>row.path==='/api/access').length,identityBefore+1,'saved enabled background resolves device identity once on cold reload');
  await page.evaluate(()=>RtkI18n.setLanguage('de'));await page.waitForFunction(label=>document.querySelector('[data-imagery-toggle]')?.textContent===label,I.de['ui.imagery_toggle']);await ready();
  assert.strictEqual(await page.locator('.imagery-form [name="url"]').inputValue(),config.url,'German route keeps this device source');
  assert((await page.locator('.imagery-attribution').textContent()).includes(config.credit),'provider attribution remains verbatim in German');
  assert.strictEqual(await page.locator('.imagery-status').textContent(),I.de['ui.imagery_ready'].replace('{source}',config.name),'German source name remains verbatim');
  for(const theme of['light','dark','high-contrast','auto']){await page.evaluate(value=>RtkI18n.setTheme(value),theme);assert.deepStrictEqual(await auditContrast(page,'.imagery-controls,.imagery-controls *,.imagery-attribution,.imagery-attribution *'),[],theme+': German imagery contrast');assertLayout(await layoutAudit(page),theme+': German imagery layout');}
  await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.waitForFunction(label=>document.querySelector('[data-imagery-toggle]')?.textContent===label,I.en['ui.imagery_toggle']);await ready();
  // Dateline and pole clips use bounded requests and the same exact projector.
  mapModel.on=true;mapModel.maps.p2={lines:[],points:[{id:'synthetic-edge',type:'valve',name:'Synthetic edge',coordinate:[17999999900,1000000000,0],measurement:{}}]};
  const edgeStart=network.calls.length;
  await go(page,'projects/p2','.map-panel');await ready();
  assert.strictEqual(await page.locator('.imagery-piece').count(),2,'dateline view has exactly two image pieces');
  assert(await drift()<.1,'dateline pieces remain aligned');
  for(const call of network.calls.slice(edgeStart)){const box=new URL(call.url).searchParams.get('BBOX').split(',').map(Number);assert(box[0]>=-180&&box[2]<=180&&box[1]>=-90&&box[3]<=90);}
  mapModel.maps.p2.points[0].coordinate=[1000000000,8999999900,0];mapModel.revision++;mockBoard.mapFullOnDelta=true;
  await page.waitForFunction(()=>document.querySelector('.survey-map')?.project([1000000000,8999999900])[0]>0&&document.querySelector('.map-point')?.getAttribute('aria-label')?.includes('Synthetic edge'));
  await page.waitForTimeout(2300);await ready();assert(await drift()<.1,'pole crop remains aligned after map replacement');
  for(const call of network.calls.slice(edgeStart)){const box=new URL(call.url).searchParams.get('BBOX').split(',').map(Number);assert(box[0]>=-180&&box[2]<=180&&box[1]>=-90&&box[3]<=90);}
  const beforeInvalid=network.calls.length;
  mapModel.maps.p2={lines:[{id:'synthetic-world',name:'Synthetic world',coordinates:[[-17900000000,0,0],[17900000000,0,0]]}],points:[]};mapModel.revision++;
  await page.waitForFunction(text=>document.querySelector('.imagery-status')?.textContent===text,I.en['ui.imagery_unplaced']);
  assert.strictEqual(await page.locator('.imagery-piece').count(),0,'invalid expanded world extent removes stale rasters');
  assert.strictEqual(network.calls.length,beforeInvalid,'no unbounded world request');mapModel.on=false;mockBoard.mapFullOnDelta=false;
  // #113 B1 review F10: the stakeout mode's map keeps the shared background manager (attribution, follow, zoom alignment).
  stakeoutReset();Object.assign(stakeoutMock,{wp4a:true,progressLive:true});stakeoutMock.packet.guidance={...stakeoutMock.packet.guidance,state:'coarse',dist_m:23.4,dn_m:16.8,de_m:-16.2};
  await go(page,'measure/stakeout/so-3a4739b9%2F2%2F1','.field-map .stakeout-map');await ready();
  assert(await page.locator('.field-map .imagery-attribution').isVisible(),"the stakeout map shows the background's attribution");
  assert.strictEqual(await page.locator('.field-side [data-imagery-toggle]').count(),1,"the background controls of the mode");assert(await drift()<.1,"follow uses exactly the same CTM");
  await page.locator('[data-tool="follow"]').click();await page.waitForTimeout(700);await ready();assert(await drift()<.1,"leaving follow stays aligned");
  await page.locator('.field-map .stakeout-map').hover();await page.mouse.wheel(0,-240);await page.waitForTimeout(700);await ready();assert(await drift()<.1,"stakeout zoom stays aligned");
  // A receiver switch on the same origin cannot inherit the previous image consent.
  mockBoard.projectTargetDeviceId='imagery-device-2';live.system.boot_id='imagery-boot-2';const switched=network.calls.length;
  await page.evaluate(()=>window.dispatchEvent(new Event('online')));await page.waitForSelector('.stakeout-guide');await page.waitForTimeout(900);
  assert.strictEqual(await toggle().getAttribute('aria-pressed'),'false');assert.strictEqual(network.calls.length,switched,"new receiver has no external image request before consent");
  assert.strictEqual(await page.locator('.imagery-form [name="url"]').inputValue(),'https://tiles.maps.eox.at/map','a new receiver does not inherit another receiver source settings');
  assert.deepStrictEqual(errors,[]);
}

// #95: normal project maps opt into the existing plan-set/status readers.
async function testProjectTargets(page){
  const errors=[];page.on("pageerror",error=>errors.push(error.message));
  const I=require(root+"/i18n.js").dictionaries,toggle=page.locator('[data-map-target-toggle]');
  const count=(since,path)=>requestLog.slice(since).filter(row=>row.method==="GET"&&row.path===path).length;
  const planCalls=since=>requestLog.slice(since).filter(row=>row.path.startsWith("/api/stakeout"));
  const open=async id=>{await go(page,"projects/"+id,".map-panel");await page.waitForSelector('[data-map-target-toggle]',{state:"attached"});if(!await page.locator(".map-menu").evaluate(node=>node.open))await page.locator(".map-menu > summary").click();};
  const ready=()=>page.waitForFunction(()=>document.querySelectorAll('.project-target-layer .stakeout-target').length===24);
  stakeoutReset();const m=stakeoutMock;
  m.wp4a=true;m.progressLive=true;
  const first=m.sets.p1[0],second=JSON.parse(JSON.stringify(first).replaceAll(first.set_id,"so-00000002"));
  second.imported_at++;second.source.filename="Second synthetic set.json";second.targets.forEach(target=>target.name="Plan B "+target.name);
  m.sets.p1=[first,second];m.sets.p2=[];
  m.targets[first.targets[0].tid]={status:"confirmed",gen:1,mode:"manual",point_id:null};
  m.targets[first.targets[1].tid]={status:"skipped",gen:1,mode:null,point_id:null};
  m.targets[first.targets[2].tid]={status:"unknown",gen:1,mode:null,point_id:null};
  await page.evaluate(()=>localStorage.removeItem("rtk-project-target-devices"));
  let since=requestLog.length;
  await open("p1");await page.waitForTimeout(2200);
  assert.strictEqual(await toggle.getAttribute("aria-pressed"),"false","targets default off");
  assert.strictEqual(planCalls(since).length,0,"off makes no stakeout requests");
  assert.strictEqual(count(since,"/api/access"),0,"no identity request with no saved preference");
  const mapsBefore=mockBoard.mapRequests,trackingBefore=count(since,"/api/tracking");
  await toggle.click();await ready();
  assert.strictEqual(count(since,"/api/access"),1,"one nonsecret identity lookup");
  assert.strictEqual(m.overviewRequests.length,1);assert.deepStrictEqual(m.setRequests,[first.set_id,second.set_id]);
  assert.strictEqual(count(since,"/api/stakeout/progress"),1,"WP4 statuses use the existing progress reader");
  assert.strictEqual(mockBoard.mapRequests,mapsBefore,"enabling targets does not reload the survey map");
  assert.strictEqual(count(since,"/api/tracking"),trackingBefore,"enabling targets does not reread project metadata");
  assert.deepStrictEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem("rtk-project-target-devices"))),["dev-1"]);
  const measured=await page.locator('.map-point').count();
  assert.strictEqual(measured,2,"plan targets never enter the measured-point list");
  assert.strictEqual(await page.locator('.map-point text').count(),0,"measured point symbols have no legacy letters");
  assert.strictEqual(await page.locator('.project-target-layer .stakeout-part').count(),6,"all line parts of both mixed sets");
  for(const status of["open","confirmed","skipped","unknown"]){
    const marker=page.locator('.project-target-layer .stakeout-target[data-status="'+status+'"]').first();
    assert(await marker.count(),"status shape exists: "+status);
    assert((await marker.getAttribute("aria-label")).includes(I.en["stakeout.status."+status]),"status text accompanies its shape");
    assert.strictEqual(await marker.locator('.project-target-corners').count(),1,"every status has the plan-only corner symbol");
  }
  const target=page.locator('.project-target-layer .stakeout-target').first();
  await target.focus();await page.keyboard.press("Enter");
  await page.waitForSelector('.project-target-card');
  assert.strictEqual(await page.evaluate(()=>document.activeElement?.dataset.tid),first.targets[0].tid,"keyboard selection retains focus after redraw");
  assert.strictEqual(await page.locator('.project-target-card h3').innerText(),first.targets[0].name);
  assert((await page.locator('.project-target-card [data-target-status]').innerText()).includes(I.en["stakeout.status.confirmed"]));
  assert.strictEqual(await page.locator('.project-target-card a').getAttribute("href"),"/#measure/stakeout/"+encodeURIComponent(first.targets[0].tid));
  // A measured point still opens the ordinary quality details.
  await page.locator('[data-project-tab="points"]').click();await page.locator('.point-row').first().click();await page.waitForSelector('.point-detail .point-card');
  assert.strictEqual(await page.locator('.point-detail .point-quality-grid').count(),1);
  const styles=await target.evaluate(node=>{const set=node.closest('.project-target-set'),line=set.querySelector('.stakeout-part polyline');return{dash:getComputedStyle(line).strokeDasharray,plan:getComputedStyle(node.querySelector('.stakeout-shape')).stroke,survey:getComputedStyle(document.querySelector('.map-stroke')).stroke};});
  assert.notStrictEqual(styles.dash,"none","plan lines are dashed");assert.notStrictEqual(styles.plan,styles.survey,"plan and survey strokes differ");
  for(const lang of["en","de"]){
    await setLanguage(page,lang);await open("p1");await ready();
    assert.strictEqual((await toggle.innerText()).trim(),I[lang]["ui.map_targets"]);
    for(const theme of["light","dark","high-contrast","auto"]){
      await page.emulateMedia({colorScheme:theme==="auto"?"dark":"light"});
      await page.evaluate(value=>RtkI18n.setTheme(value),theme);
      assert.deepStrictEqual(await auditContrast(page,".project-target-controls,.project-target-controls *,.project-target-legend *"),[],`${lang}/${theme}: target text contrast`);
      assertLayout(await layoutAudit(page),`${lang}/${theme}: target layer layout`);
      const visible=await page.locator('.project-target-layer .stakeout-target').first().evaluate(node=>({stroke:getComputedStyle(node.querySelector('.stakeout-shape')).stroke,bg:getComputedStyle(document.querySelector('.map-canvas')).backgroundColor}));
      assert.notStrictEqual(visible.stroke,visible.bg,`${lang}/${theme}: target symbol remains visible`);
    }
  }
  await setLanguage(page,"en");await open("p1");await ready();
  m.progressFail="busy";
  await page.getByRole("button",{name:I.en["ui.map_targets_refresh"],exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.project-target-layer [data-status="unknown"]').length===24);
  assert.strictEqual(await page.locator('.project-target-layer [data-status="open"]').count(),0,"failed progress never invents open targets");
  m.progressFail=null;m.extraSummaries.p1=[{set_id:"so-deadbeef",state:"damaged",targets:3}];
  await page.getByRole("button",{name:I.en["ui.map_targets_refresh"],exact:true}).click();
  await page.waitForFunction(text=>document.querySelector('.project-target-status')?.textContent===text,I.en["ui.map_targets_partial"]);
  assert.strictEqual(await page.locator('.project-target-layer .stakeout-target').count(),24,"a damaged set does not hide the other sets");
  assert(!m.setRequests.includes("so-deadbeef"),"damaged sets are never requested as valid geometry");
  m.extraSummaries.p1=[];
  // Off/on keeps the bounded WP3 immutable-set cache; only overview/status refresh.
  const beforeSets=m.setRequests.length;await toggle.click();since=requestLog.length;
  await page.waitForTimeout(2200);assert.strictEqual(planCalls(since).length,0,"off stops all target work");
  assert.strictEqual(await page.locator('.project-target-layer').count(),0);
  await toggle.click();await ready();assert.strictEqual(m.setRequests.length,beforeSets,"off/on reuses WP3 set files");
  const accessCount=requestLog.filter(row=>row.path==="/api/access").length;
  await open("p2");await page.waitForFunction(text=>document.querySelector('.project-target-status')?.textContent===text,I.en["ui.map_targets_empty"]);
  assert.strictEqual(await page.locator('.project-target-layer .stakeout-target').count(),0);
  assert.strictEqual(requestLog.filter(row=>row.path==="/api/access").length,accessCount,"identity is reused across projects within a boot");
  // An empty survey still renders its plan geometry without manufacturing measurements.
  m.sets.p2=[first,second];await page.getByRole("button",{name:I.en["ui.map_targets_refresh"],exact:true}).click();await ready();
  assert.strictEqual(await page.locator('.map-point,.map-line').count(),0);
  assert.strictEqual(await page.locator('.survey-map').count(),1);
  // The existing backend bounds are four sets, each 500 targets/2000 vertices.
  // Exercise that population in the browser without retaining another cache.
  m.sets.p2=Array.from({length:4},(_,setIndex)=>{
    const setId="so-"+(100+setIndex).toString(16).padStart(8,"0"),partId=setId+"/1";
    return{...first,set_id:setId,imported_at:900000000+setIndex,
      source:{...first.source,filename:"Synthetic maximum "+setIndex+".json"},
      parts:[{part_id:partId,kind:"line",name:"Synthetic planned line",coords_e8:Array.from({length:2000},(_,i)=>[1000000000+i*100,4000000000+setIndex*100000,null])}],
      targets:Array.from({length:500},(_,i)=>({tid:partId+"/"+(i+1),part_id:partId,seq:i+1,name:"Synthetic plan "+setIndex+"-"+i,lon_e8:1000000000+i*400,lat_e8:4000000000+setIndex*100000}))};
  });
  const maximumStarted=Date.now();
  await page.getByRole("button",{name:I.en["ui.map_targets_refresh"],exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('.project-target-layer .stakeout-target').length===2000);
  console.log("project-targets: synthetic maximum loaded in "+(Date.now()-maximumStarted)+" ms");
  assert.strictEqual(await page.locator('.project-target-layer .stakeout-part').count(),4);
  // Restore the small case for reload and cross-device checks.
  m.sets.p2=[first,second];
  // Reload restores the same receiver; a different receiver on the same origin stays off.
  const reloadStarted=requestLog.length;
  await page.reload();await ready();
  assert.strictEqual(count(reloadStarted,"/api/access"),1,"cold reload identifies the receiver once");
  assert.strictEqual(requestLog.slice(reloadStarted).filter(row=>row.path==="/api/stakeout"&&!new URLSearchParams(row.search).has("set_id")).length,1,"first live boot discovery does not restart target loading");
  mockBoard.projectTargetDeviceId="dev-2";live.system.boot_id="target-device-2";
  since=requestLog.length;await page.evaluate(()=>window.dispatchEvent(new Event("online")));await page.waitForSelector('[data-map-target-toggle]',{state:"attached"});await page.waitForTimeout(2300);
  assert.strictEqual(await toggle.getAttribute("aria-pressed"),"false","another device does not inherit the opt-in");
  assert.strictEqual(planCalls(since).length,0,"another device makes no target request before its own opt-in");
  assert.deepStrictEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem("rtk-project-target-devices"))),["dev-1"]);
  assert.deepStrictEqual(errors,[]);
}

(async () => {
  const browser = await chromium.launch({ headless: true }),
    page = await browser.newPage({
      viewport: { width: 360, height: 900 },
      acceptDownloads: true,
    });
  await page.context().addInitScript(require("./acceptance/lib/capture-dom").installCaptureDOM);
  await openFieldConditions(page);
  page.setDefaultTimeout(20000);
  page.on("pageerror",error=>console.error("Browser error:",error));
  // #21b helpers: the page clock is shiftable, announcements and live regions are counted by observers.
  const shiftClock=ms=>page.evaluate(value=>{window.__rtkClockShift+=value;},ms);
  const recordAnnouncements=()=>page.evaluate(()=>{window.__announced=[];const node=document.getElementById("rtk-announcer");new MutationObserver(()=>window.__announced.push(node.textContent)).observe(node,{childList:true,characterData:true,subtree:true});});
  const recordLiveRegions=()=>page.evaluate(()=>{window.__liveRegionEvents=[];const live='[role="status"],[role="alert"],[aria-live]',outside=node=>!(node.closest&&node.closest("#rtk-announcer"));new MutationObserver(records=>{for(const record of records){for(const added of record.addedNodes){if(added.nodeType!==1)continue;const hits=[...(added.matches(live)?[added]:[]),...added.querySelectorAll(live)].filter(outside);hits.forEach(hit=>window.__liveRegionEvents.push("added:"+(hit.className||hit.tagName)));}const target=record.target.nodeType===1?record.target:record.target.parentElement;const region=target&&target.closest&&target.closest(live);if(region&&outside(region)&&record.type!=="attributes"&&!record.addedNodes.length)window.__liveRegionEvents.push("changed:"+(region.className||region.tagName));}}).observe(document.body,{childList:true,characterData:true,subtree:true});});
  const watchHeroCritical=()=>page.evaluate(()=>{window.__heroCritical=0;const hero=document.querySelector(".readiness-hero");new MutationObserver(()=>{if(hero.classList.contains("stale-critical"))window.__heroCritical++;}).observe(hero,{attributes:true,attributeFilter:["class"]});});
  // At least two ticker seconds after a stable hero, then 1.5 s without any announcement; counting starts only afterwards.
  const settleAnnouncements=async()=>{await page.waitForTimeout(2500);await recordAnnouncements();await page.waitForTimeout(1500);assert.deepStrictEqual(await page.evaluate(()=>window.__announced),[],"announcer baseline must be quiet");};
  // #112 B1: the local fix expiry (R-89 Q-C) closes the hero after 3 s without a new fix epoch and announces it ("Position
  // outdated."); announced() leaves that one out, the measure section asserts it where it happens (announcedAll).
  const announcedAll=()=>page.evaluate(()=>window.__announced);
  const announced=()=>page.evaluate(()=>{const texts=["en","de"].map(lang=>RtkI18n.dictionaries[lang]["ui.fix_stale_short"]+". ");return window.__announced.filter(text=>!texts.includes(text));});
  const heroClass=name=>page.waitForFunction(value=>document.querySelector(".readiness-hero").classList.contains(value),name);
  // Shiftable monotonic clock (#21b): the page measures data age with performance.now().
  await page.addInitScript(() => {
    window.__rtkClockShift = 0;
    const original = performance.now.bind(performance);
    performance.now = () => original() + window.__rtkClockShift;
  });
  // Progress poll answers (#21b): the wall-clock moment of every successful view=progress response.
  await page.addInitScript(() => {
    window.__progressAnswers = [];
    const original = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await original(...args);
      const target = typeof args[0] === "string" ? args[0] : args[0].url;
      if (response.ok && /view=progress/.test(target)) window.__progressAnswers.push(Date.now());
      return response;
    };
  });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "wakeLock", {
      value: {
        request: async () => ({
          release: async () => {},
          addEventListener: () => {},
        }),
      },
    });
  });
  // Result checks (#21c, --feedback-only): every /api/ui/live fetch is logged; the ones from verifyCapture or fetchLiveOnce are
  // marked by their call stack, and verifyCapture's carry a header so the fixture can answer them from checkAnswers.
  if(process.argv.includes("--feedback-only"))await page.addInitScript(()=>{
    window.__liveFetches=[];const original=window.fetch.bind(window);
    window.fetch=(input,init)=>{const target=typeof input==="string"?input:input.url;
      if(new URL(target,location.href).pathname==="/api/ui/live"){Error.stackTraceLimit=50;const stack=new Error().stack||"",check=/verifyCapture/.test(stack);
        window.__liveFetches.push({at:Date.now(),check,once:/fetchLiveOnce/.test(stack)});
        if(check)init=Object.assign({},init,{headers:Object.assign({},init&&init.headers,{"x-rtk-check":"1"})});}
      return original(input,init);};
  });
  // Test EventSource (--live-stream-only, #27 B4): window.__rtkStream.instances lists every stream the page opened, push(name,data,
  // instance) delivers an event (also to a closed instance: a buffered event of an old generation), fail(readyState,instance)
  // raises an error event. sessionStorage "rtk-stream-mode" = "real" leaves the page's own EventSource in place.
  // sessionStorage "rtk-start" = "hidden" or "offline" loads the page as a hidden background tab or offline (step j).
  if(process.argv.includes("--live-stream-only"))await page.addInitScript(()=>{
    let start=null;try{start=sessionStorage.getItem("rtk-start");}catch(_){}
    if(start==="hidden"){Object.defineProperty(document,"hidden",{configurable:true,get:()=>true});Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"hidden"});}
    if(start==="offline")Object.defineProperty(navigator,"onLine",{configurable:true,get:()=>false});
    const Real=window.EventSource;
    const real=()=>{try{return sessionStorage.getItem("rtk-stream-mode")==="real";}catch(_){return false;}};
    const stream=window.__rtkStream={instances:[],
      latest(){return this.instances[this.instances.length-1];},
      emit(instance,name,event){for(const fn of instance.listeners[name]||[])fn(event);},
      push(name,data,instance){const target=instance||this.latest();this.emit(target,name,{data:typeof data==="string"?data:JSON.stringify(data)});},
      fail(readyState,instance){const target=instance||this.latest();target.readyState=readyState;this.emit(target,"error",{});}};
    class Fake{
      constructor(url){this.url=url;this.readyState=1;this.listeners={};stream.instances.push(this);}
      addEventListener(name,fn){(this.listeners[name]=this.listeners[name]||[]).push(fn);}
      close(){this.readyState=2;}
    }
    window.EventSource=function(url){return real()?new Real(url):new Fake(url);};
  });
  // Layout shifts (#29b E13): window.__cls sums every layout-shift entry without recent input.
  // Loading views (#29b Task 5): window.__skeletonSeen turns true once a page shows that it loads anew instead of from the
  // cache: a .screen-skeleton, or the project page's map loading view (#117 unit 2); the tests reset it.
  if(process.argv.includes("--router-cache-only"))await page.addInitScript(()=>{
    window.__cls=0;window.__skeletonSeen=false;const loadingView=".screen-skeleton,[data-project-map-loading]";
    new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)
      if(node.nodeType===1&&(node.matches(loadingView)||node.querySelector(loadingView)))window.__skeletonSeen=true;}).observe(document,{childList:true,subtree:true});
    new PerformanceObserver(list=>{for(const entry of list.getEntries())if(!entry.hadRecentInput)window.__cls+=entry.value;}).observe({type:"layout-shift",buffered:true});
  });
  // GeoJSON export flow (#46, --export-only): while window.__exportManual is true, the export request of the app is answered by
  // hand. __exportRequests lists every call ({url,aborted}), __exportRespond({status,body}) sends the headers (a JSON body for
  // status other than 200), __exportFeed(text) and __exportFeedPad(count) add body bytes, __exportFinish("close"|"error") ends
  // the stream; an abort before the headers rejects fetch with AbortError, an abort after them errors the stream. __shareMode
  // ("resolve"|"abort"|"notallowed"|null) steers navigator.share/canShare (calls in __shareCalls/__canShareCalls). __objectUrls
  // counts createObjectURL/revokeObjectURL. __abortListeners is the number of abort listeners the export component and its
  // close question hold on the signals (functions named dispose, forward, onAbort; a once listener of an aborted signal has
  // fired and counts no more): the run signals of api.request carry listeners of their own that are not the component's.
  // __closeQuestions counts the close questions that were inserted.
  if(process.argv.includes("--export-only"))await page.addInitScript(()=>{
    window.__exportManual=false;window.__exportRequests=[];window.__shareMode=null;window.__shareCalls=[];window.__canShareCalls=[];
    window.__objectUrls={created:0,revoked:0};window.__closeQuestions=0;
    let current=null;
    const original=window.fetch.bind(window),encoder=new TextEncoder();
    window.fetch=(input,init)=>{
      const target=typeof input==="string"?input:input.url;
      if(!window.__exportManual||!target.includes("/api/tracking/export")||!target.includes("format=geojson"))return original(input,init);
      const entry={url:target,aborted:false},signal=init&&init.signal;
      window.__exportRequests.push(entry);
      return new Promise((resolve,reject)=>{
        const state=current={entry,resolve,reject,controller:null,responded:false,finished:false};
        const onSignal=()=>{entry.aborted=true;
          if(!state.responded){state.responded=true;reject(new DOMException("The operation was aborted.","AbortError"));}
          else if(state.controller&&!state.finished){state.finished=true;try{state.controller.error(new DOMException("The operation was aborted.","AbortError"));}catch(_){}}};
        if(signal){if(signal.aborted)onSignal();else signal.addEventListener("abort",onSignal,{once:true});}
      });
    };
    window.__exportRespond=({status=200,body}={})=>{
      if(!current||current.responded)throw new Error("no export request waits for headers");
      current.responded=true;
      if(status!==200){current.finished=true;current.resolve(new Response(JSON.stringify(body),{status,headers:{"content-type":"application/json"}}));return;}
      const state=current;
      state.resolve(new Response(new ReadableStream({start(controller){state.controller=controller;},cancel(){state.finished=true;}}),{status:200,headers:{"content-type":"application/geo+json"}}));
    };
    window.__exportFeed=text=>{current.controller.enqueue(encoder.encode(text));};
    window.__exportFeedPad=count=>{current.controller.enqueue(new Uint8Array(count).fill(120));};
    window.__exportFinish=kind=>{current.finished=true;if(kind==="error")current.controller.error(new TypeError("network error"));else current.controller.close();};
    Object.defineProperty(navigator,"canShare",{configurable:true,value:data=>{window.__canShareCalls.push(((data&&data.files)||[]).map(file=>file.name));return window.__shareMode!==null&&Boolean(data&&data.files&&data.files.length===1&&/\.geojson$/.test(data.files[0].name));}});
    Object.defineProperty(navigator,"share",{configurable:true,value:async data=>{
      window.__shareCalls.push({title:data.title,files:data.files.map(file=>({name:file.name,size:file.size,type:file.type}))});
      if(window.__shareMode==="abort")throw new DOMException("Share canceled","AbortError");
      if(window.__shareMode==="notallowed")throw new DOMException("Not allowed","NotAllowedError");
    }});
    const create=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL);
    URL.createObjectURL=object=>{window.__objectUrls.created++;return create(object);};
    URL.revokeObjectURL=address=>{window.__objectUrls.revoked++;return revoke(address);};
    const watched=new Set(["dispose","forward","onAbort"]),held=new Map(),add=EventTarget.prototype.addEventListener,remove=EventTarget.prototype.removeEventListener;
    EventTarget.prototype.addEventListener=function(type,listener,options){
      if(type==="abort"&&this instanceof AbortSignal&&typeof listener==="function"&&watched.has(listener.name)){
        if(!held.has(this))held.set(this,new Map());held.get(this).set(listener,Boolean(options&&typeof options==="object"&&options.once));}
      return add.call(this,type,listener,options);};
    EventTarget.prototype.removeEventListener=function(type,listener,options){
      if(type==="abort"&&held.has(this))held.get(this).delete(listener);
      return remove.call(this,type,listener,options);};
    Object.defineProperty(window,"__abortListeners",{get:()=>{let count=0;for(const [signal,listeners] of held)for(const once of listeners.values())if(!(once&&signal.aborted))count++;return count;}});
    new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)
      if(node.nodeType===1&&node.matches("dialog.export-close-question"))window.__closeQuestions++;}).observe(document,{childList:true,subtree:true});
  });
  // Stakeout (--stakeout-only, WP3 Task 9): window.__stakeoutLive counts the live requests the page has open (max, count),
  // window.__setHidden(true|false) hides or shows the page like a background tab (document.hidden plus visibilitychange).
  if(process.argv.includes("--stakeout-only"))await page.addInitScript(()=>{
    window.__stakeoutLive={open:0,max:0,count:0};
    const original=window.fetch.bind(window);
    window.fetch=(input,init)=>{const target=typeof input==="string"?input:input.url;if(!/\/api\/stakeout\/live/.test(target))return original(input,init);
      const stats=window.__stakeoutLive;stats.open++;stats.count++;stats.max=Math.max(stats.max,stats.open);return original(input,init).finally(()=>{stats.open--;});};
    let hidden=false;
    Object.defineProperty(document,"hidden",{configurable:true,get:()=>hidden});
    Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>hidden?"hidden":"visible"});
    window.__setHidden=value=>{hidden=value;document.dispatchEvent(new Event("visibilitychange"));};
  });
  await page.route("http://local.test/**", fixture);
  await page.goto("http://local.test/");
  await page.waitForSelector(".readiness-hero");
  if(process.argv.includes("--imagery-only")){
    await testImagery(page);
    await browser.close();console.log("imagery-browser=ok");return;
  }
  if(process.argv.includes("--session-map-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const base=structuredClone(live);base.current_fix={...base.current_fix,lon_e8:800000000,lat_e8:5000000000,fix_seq:1,stale:false};
    const feed=async(n,extra={})=>{
      const payload={...base,revision:n,
        active_line:{id:"session-line",name:"Session line",state:"recording",vertex_count:n,length_m:n},
        undo_candidate:{kind:"vertex",line_id:"session-line",index:n,record_order:n,inventory_epoch:"session-epoch",coordinate:[800000000+n*100,5000000000+n*100,100000],label:"V-"+n},...extra};
      Object.assign(live,structuredClone(payload));
      await page.evaluate(value=>__sessionMapTest.feed(value),payload);
    };
    const olderAsset={kind:"asset",feature_id:"older-asset",record_order:0,inventory_epoch:"session-epoch",coordinate:[800000000,5000000000,100000],label:"Earlier object point"};
    await feed(0,{undo_candidate:olderAsset});await feed(1);await feed(2);await feed(4);
    const card=page.locator(".session-map");
    assert.strictEqual(await card.getAttribute("data-field-map"),"session","#112 A5: the map column holds the session map, always open");
    const initial=requestLog.length;
    await page.waitForSelector(".session-map svg");
    assert.strictEqual(await card.locator(".map-line").count(),1,"missing vertex is not joined");
    assert.strictEqual(await card.locator(".session-map-vertex").count(),3);
    assert.strictEqual(await card.locator(".map-north").textContent(),"N ↑");
    assert.match(await card.locator(".map-label").textContent(),/m$/);
    for(const width of [320,360,390,430]){
      await page.setViewportSize({width,height:780});
      for(const lang of ["en","de"]){
        await page.evaluate(value=>RtkI18n.setLanguage(value),lang);
        await page.waitForSelector(".session-map svg");
        const bounds=await page.evaluate(()=>({overflow:document.documentElement.scrollWidth>innerWidth,hero:document.querySelector(".readiness-hero").getBoundingClientRect().bottom,footer:document.querySelector(".mobile-nav").getBoundingClientRect().top}));
        assert.strictEqual(bounds.overflow,false,`${width}/${lang}: no horizontal overflow`);
        // The overview follows the gate; opening it cannot move the gate down.
        await page.evaluate(()=>scrollTo(0,0));
        const gate=await page.locator(".readiness-hero").boundingBox();assert(gate.y+gate.height<720,`${width}/${lang}: gate visible without scrolling`);
      }
    }
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
    await feed(5,{current_fix:{...base.current_fix,stale:true,fix_age_ms:7000}});
    assert.strictEqual(await card.getAttribute("data-stale"),"true");
    assert.strictEqual(await card.locator(".map-position.stale").count(),1);
    assert.match(await card.locator(".session-map-state").innerText(),/outdated/);
    await feed(6,{undo_candidate:{kind:"asset",feature_id:"a",record_order:6,inventory_epoch:"session-epoch",coordinate:[800000300,5000000500,100000],label:"<script>inert</script>"},current_fix:{...base.current_fix,fix_seq:2}});
    assert.strictEqual(await card.locator(".map-point").count(),2);
    const before=await card.locator(".map-world").getAttribute("style");
    await card.locator("svg").hover();await page.mouse.wheel(0,-200);
    assert.notStrictEqual(await card.locator(".map-world").getAttribute("style"),before,"shared map gestures zoom");
    await card.getByRole("button",{name:"Fit overview"}).click();
    assert.match(await card.locator(".map-world").getAttribute("style"),/scale\(1\)/);
    await feed(7,{undo_candidate:{kind:"vertex",line_id:"session-line",index:5,record_order:5,inventory_epoch:"session-epoch",coordinate:[800000500,5000000500,100000],label:"V-5"}});
    await feed(8,{active_line:null,undo_candidate:olderAsset});
    assert.strictEqual(await card.locator(".session-map-vertex").count(),4,"finishing retains received vertices when an older asset becomes undoable");
    assert.strictEqual(await card.locator(".map-line").count(),0,"finished line is no longer the current line");
    const previous=await page.evaluate(()=>structuredClone(__sessionMapTest.store.state.live));
    await page.evaluate(()=>__sessionMapTest.feed({...__sessionMapTest.store.state.live,revision:9,active_project:{id:"other",line_count:0,point_count:0},active_line:null,undo_candidate:null}));
    assert.strictEqual(await card.locator(".session-map-vertex,.map-point").count(),0,"project switch clears captures");
    await page.evaluate(value=>__sessionMapTest.feed(value),previous);
    assert.strictEqual(await card.locator(".session-map-vertex,.map-point").count(),0,"late old-project packet cannot restore discarded captures");
    const steady=requestLog.length;await page.waitForTimeout(4200);
    const periodic=requestLog.slice(steady);
    assert(periodic.filter(r=>r.path==="/api/ui/live").length<=3,"existing poll cadence remains bounded");
    assert(periodic.every(r=>r.path==="/api/ui/live"||r.path==="/api/events"),"no new periodic endpoint");
    // Last capture metadata is owned by Measure, once per candidate or language remount.
    // Nine language remounts, four subsequent capture identities, and one in-flight initial read
    // bound this exact existing GET; the overview may not introduce any other survey request.
    const metadata=r=>r.method==="GET"&&r.path==="/api/tracking"&&r.search==="?view=progress";
    // #112 A3: the field frame reads the stakeout overview of the project once per mode entry for the open target count.
    const survey=requestLog.slice(initial).filter(r=>r.path.startsWith("/api/tracking")||r.path.startsWith("/api/stakeout")&&!(r.path==="/api/stakeout"&&/^\?project_id=[^&]+$/.test(r.search)));
    assert(survey.every(metadata),"no overview-specific data request");
    assert(survey.length<=14,"metadata reads bounded by capture identities and language remounts");
    // Retired inventory/boot packets are ignored until an actual reconnection.
    await feed(10,{active_line:null,undo_candidate:{...olderAsset,record_order:10}});
    const receiverA=structuredClone(live);
    await feed(1,{active_line:null,undo_candidate:{...olderAsset,record_order:1,inventory_epoch:"restored-epoch"}});
    const restored=structuredClone(live);
    await page.evaluate(value=>__sessionMapTest.feed(value),receiverA);
    assert.strictEqual(await page.evaluate(()=>__sessionMapTest.buffer.view().entries[0].order),1,"late pre-restore epoch is rejected");
    await feed(1,{system:{...base.system,boot_id:"session-boot-b"},active_line:null,undo_candidate:{...olderAsset,record_order:1,inventory_epoch:"receiver-b-epoch",coordinate:[800000099,5000000999,100000]}});
    const receiverB=structuredClone(live);
    await page.evaluate(value=>__sessionMapTest.feed(value),restored);
    assert.deepStrictEqual(await page.evaluate(()=>__sessionMapTest.buffer.view().entries[0].coordinate),receiverB.undo_candidate.coordinate,"late old boot cannot replace receiver B");
    const reconnect=async packet=>{Object.assign(live,structuredClone(packet));
      assert.strictEqual(await page.evaluate(()=>{dispatchEvent(new Event('online'));return __sessionMapTest.buffer.view().entries.length;}),0,"online clears old snapshots before fresh data");
      await page.waitForFunction(order=>__sessionMapTest.buffer.view().entries[0]?.order===order,packet.undo_candidate.record_order);
    };
    await reconnect(receiverA);await reconnect(receiverB);await reconnect(receiverA);
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("session-map-browser=ok");return;
  }
  if(process.argv.includes("--project-map-hits-only")){
    for(const width of [320,360,390,480,1280]){await page.setViewportSize({width,height:900});await go(page,"projects/p1",".map-workspace");await page.getByRole("button",{name:"Fit project",exact:true}).click();await page.locator(".map-canvas").scrollIntoViewIfNeeded();await auditMapHits(page,"project map "+width);}
    await browser.close();console.log("project-map-hits=ok");return;
  }
  if(process.argv.includes("--project-detail-only")){
    await testProjectView(page,browser);
    await browser.close();console.log("project-detail-regression=ok");return;
  }
  if(process.argv.includes("--project-targets-only")){
    await testProjectTargets(page);
    await browser.close();console.log("project-targets-browser=ok");return;
  }
  if(process.argv.includes("--stakeout-only")){
    await testStakeout(page,browser);
    await browser.close();console.log("stakeout-browser=ok");return;
  }
  if(process.argv.includes("--stakeout-actions-only")){
    await testStakeoutActions(page,browser);
    await browser.close();console.log("stakeout-actions-browser=ok");return;
  }
  if(process.argv.includes("--navigation-only")){
    // #24-UI: routes, old links, history, two-tap reach, layout matrix, sign-in entries and context navigation.
    const base="http://local.test",errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    const i18nModule=require(root+"/i18n.js");
    const loginHtml=require("child_process").execFileSync("python3",["-c","import ui,sys;sys.stdout.write(ui.sign_in_page('Rover <7>'))"],{cwd:root,encoding:"utf8"});
    tracking.archives=mobileArchives;
    const busyDone=p=>p.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
    const hashOf=p=>p.evaluate(()=>location.hash);
    const arrivalOf=target=>base+"/#"+target,landsOn=target=>target;
    await setLanguage(page,"en");
    await page.setViewportSize({width:390,height:844});
    // 2. Inside the app: Back walks the views in reverse order; a sheet takes Back for itself.
    console.log("navigation: history");
    const noFault=async label=>{
      assert.strictEqual(await page.locator("#app-main .notice.critical").count(),0,`${label}: no error panel`);
      assert.strictEqual(await page.locator(".feedback-item.critical").count(),0,`${label}: no error message`);
    };
    await page.setViewportSize({width:390,height:844});
    await page.goto(base+"/#measure");
    await page.waitForSelector(".readiness-hero");
    await clickRoot(page,"projects");
    await page.waitForSelector(".project-list");
    await page.locator(".project-card").first().click();
    await page.waitForSelector(".map-workspace");
    const projectHash=await hashOf(page);
    assert.strictEqual(projectHash,"#projects/p1","project opened");
    await page.locator("#view-back").click();
    await page.waitForSelector(".project-list");
    await page.locator('#mobile-nav a[data-route="device"]').click();
    await page.waitForSelector(".device-overview");
    // #118: a section jump writes its hash in place, so Back leaves the device page at once.
    await page.waitForSelector('.device-page[data-ready="true"]');
    await page.locator('.kit-jump [data-jump="connections"]').click();
    await page.waitForFunction(()=>location.hash==="#device/connections");
    assert.strictEqual(await page.locator('[data-section="connections"] a[href="/#device/connections/edit/ntrip"]').count(),1,"connections shown");
    for(const [expected,node] of [["#projects",".project-list"],["#projects/p1",".map-workspace"],["#projects",".project-list"]]){
      await page.goBack();
      await page.waitForSelector(node);
      await busyDone(page);
      assert.strictEqual(await hashOf(page),expected,`Back to ${expected}`);
      await noFault(`Back to ${expected}`);
    }
    await page.goForward();
    await page.waitForFunction(()=>location.hash==="#projects/p1");
    await page.waitForSelector(".map-workspace");
    await page.locator(PROJECT_EXPORT).click();
    await page.waitForSelector("dialog[open]");
    await page.goBack();
    await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
    assert.strictEqual(await hashOf(page),"#projects/p1","Back closes only the sheet");
    assert.strictEqual(await page.locator(".map-workspace").count(),1,"the project view stays");
    await noFault("sheet Back");
    console.log("navigation: history ok");

    // 3. At most two taps (EN/DE, 360/1280), only real clicks on visible navigation elements.
    console.log("navigation: reach");
    const structure={};
    const REACH=[
      ["field setup","measure",'#app-main a[href="/#measure/setup"]','[data-card="method"]',"#measure/setup"],
      ["connections","device",'.kit-jump [data-jump="connections"]','[data-section="connections"] a[href="/#device/connections/edit/ntrip"]',"#device/connections"],
      ["diagnostics","device",'#app-main .device-overview a[href="/#device/diagnostics"]',".diagnostics-summary","#device/diagnostics"],
      ["configuration backup","device",'.kit-jump [data-jump="maintenance"]','[data-card="config-backup"] .inline-actions >button:first-child',"#device/maintenance"],
      ["operation and display","device",'.kit-jump [data-jump="display"]','[data-card="language"]',"#device/display"],
      ["archive","projects",'#app-main .project-library-tabs a:last-child',".archive-library .archive-card","#archive"]];
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      for(const width of[360,1280]){
        await page.setViewportSize({width,height:width>=900?900:780});
        const tab=area=>page.locator(`${width>=900?"#desktop-nav":"#mobile-nav"} a[data-route="${area}"]`);
        for(const [what,area,link,arrival,hash] of REACH){
          const label=`${what} ${lang} ${width}`;
          await go(page,"measure",".readiness-hero");
          let taps=0;
          const tap=async locator=>{
            const target=locator.first();
            await target.waitFor({state:"visible"}).catch(()=>assert.fail(`${label}: tap ${taps+1} is not visible`));
            await target.click();taps++;
            await busyDone(page);
          };
          await tap(tab(area));
          if(what==="field setup"){
            // The Measure tab is the screen already shown: the link is the first real step.
            assert.strictEqual(await hashOf(page),"#measure",`${label}: tab`);
          }
          await tap(page.locator(link));
          await page.waitForSelector(arrival);
          assert(await page.locator(arrival).first().isVisible()||what==="QR code","arrival visible "+label);
          assert.strictEqual(await hashOf(page),hash,`${label}: route`);
          assert(taps<=2,`${label}: ${taps} taps`);
        }
        // QR codes have a scoped access page reached from the access section.
        await go(page,"device",".device-overview");
        await page.locator('.kit-jump [data-jump="access"]').click();
        await openAccessDetails(page,".label-grid svg");
        assert.strictEqual(await hashOf(page),"#device/access",`QR access ${lang} ${width}`);
      }
    }
    console.log("navigation: reach ok");

    // 4. Layout matrix.
    console.log("navigation: layout matrix");
    const PAGES=[["measure",".readiness-hero"],["measure/setup",".field-setup-layout"],["projects",".project-list"],
      ["archive",".archive-library .archive-card"],["projects/p1",".map-workspace"],["device",".device-overview"],
      ["device/connections",'a[href="/#device/connections/edit/ntrip"]'],["device/access",'[data-section="access"] [data-group="access"]'],["device/display",".settings-layout"],
      ["device/diagnostics",".diagnostics-summary"],["device/diagnostics/rtcm",".diag-rtcm-state"],
      ["device/diagnostics/log",".log-console"],["device/diagnostics/console",".module-console"],["device/maintenance",".maintenance-layout"]];
    const targetAudit=p=>p.evaluate(()=>{
      const found=[],describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
      for(const scope of document.querySelectorAll("#app-main, .app-header, #shell-bottom")){
        for(const el of scope.querySelectorAll("button,a.btn,[role=button],summary")){
          if(el.closest("svg")||el.matches("a.text-link")||!el.checkVisibility())continue;
          const rect=el.getBoundingClientRect();
          if(!rect.width||!rect.height)continue;
          if(rect.width<47.5||rect.height<47.5)found.push([describe(el),(el.textContent||el.getAttribute("aria-label")||"").trim().slice(0,30),Math.round(rect.width*10)/10,Math.round(rect.height*10)/10]);
        }
      }
      return found;
    });
    const headerAudit=async label=>{
      await assertShellSignOut(page,label);
      const found=await page.evaluate(()=>{
        const title=document.querySelector("#view-title"),pill=document.querySelector("#live-state"),t=title.getBoundingClientRect(),p=pill.getBoundingClientRect();
        return{titleText:title.textContent.trim(),titleVisible:t.width>0&&t.height>0&&title.checkVisibility(),pillVisible:p.width>0&&pill.checkVisibility(),device:location.hash==="#device",
          overlap:t.left<p.right-.5&&p.left<t.right-.5&&t.top<p.bottom-.5&&p.top<t.bottom-.5};
      });
      assert(found.titleText.length&&found.titleVisible&&(found.pillVisible||found.device)&&!found.overlap,`header title and live pill ${label}: ${JSON.stringify(found)}`);
    };
    // The stale stamp's retry exists only on a cached render; whether the route cache still holds a page (the storage owner's
    // first unknown -> idle after the language reload may forget it) is timing, not language, so it is not counted.
    const countsOf=p=>p.evaluate(()=>({main:document.querySelectorAll("#app-main :is(a, button, summary):not(.stale-stamp *)").length,
      tabs:document.querySelectorAll("#mobile-nav a, #desktop-nav a").length}));
    // The target audit must see a small button before its empty verdicts mean anything.
    await page.setViewportSize({width:360,height:780});
    await go(page,"measure",".readiness-hero");
    await page.evaluate(()=>{const style=document.createElement("style");style.id="shrink-probe";style.textContent=".field-actions button{height:20px!important;min-height:0!important}";document.head.append(style);});
    assert((await targetAudit(page)).length>0,"the target audit reports a 20 px button");
    await page.evaluate(()=>document.getElementById("shrink-probe").remove());
    assert.deepStrictEqual(await targetAudit(page),[],"the probe leaves nothing behind");
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      structure[lang]={};
      for(const width of MOBILE_WIDTHS.concat([1280])){
        await page.setViewportSize({width,height:width>=900?900:780});
        for(const [hash,selector] of PAGES){
          const label=`${hash} ${lang} ${width}`;
          await go(page,hash,selector);
          if(hash==="device/connections")await page.waitForSelector('a[href="/#device/connections/edit/ntrip"]');
          if(hash==="device/access")await openAccessDetails(page,".label-grid svg");
          assertLayout(await layoutAudit(page),label);
          assert.deepStrictEqual(await targetAudit(page),[],`touch targets ${label}`);
          await headerAudit(label);
          if(width===360||width===1280)structure[lang][`${hash} ${width}`]=await countsOf(page);
        }
        if(width===320){
          // At 320px the reason remains readable; a crowded legacy screen puts actions in flow.
          await go(page,"measure",".readiness-hero");
          live.current_quality.accepted=false;setVerdict(["rtk_fixed_required"]);
          await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("blocked"));
          const sight=await page.evaluate(()=>{
            const inView=el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>0&&r.top>=0&&r.bottom<=innerHeight&&el.checkVisibility();};
            const action=document.querySelector(".field-actions button.primary")||document.querySelector(".field-actions > button");
            const reason=document.querySelector(".field-reason");
            return{action:Boolean(action)&&inView(action),reason:Boolean(reason)&&inView(reason)&&reason.textContent.trim().length>0,
              fail:document.querySelectorAll(".condition.fail").length,flow:document.getElementById("shell-bottom").dataset.placement==="flow"};
          });
          assert(sight.reason&&sight.fail>=1,`Measure at 320 closed-gate reason (${lang}): ${JSON.stringify(sight)}`);
          if(sight.flow){const action=page.locator(".field-actions > button").first();await action.scrollIntoViewIfNeeded();assert(await action.evaluate(node=>{const r=node.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;}),"flow action reachable");}else assert(sight.action,"fitting fixed action remains in view");
          assertLayout(await layoutAudit(page),`measure blocked ${lang} 320`);
          live.current_quality.accepted=true;setVerdict([]);
          await page.waitForFunction(()=>!document.querySelector(".readiness-hero").classList.contains("blocked"));
        }
      }
    }
    assert.deepStrictEqual(structure.de,structure.en,"German and English have the same navigation entries and links per page");
    console.log("navigation: layout matrix ok");

    // 5. Sign-in entries: the session lives in the mock, a lost session sends the page to the sign-in with ?return=.
    console.log("navigation: sign-in entries");
    const entry=async(width,start)=>{
      const context=await browser.newContext({viewport:{width,height:800}});
      const seen={codes:[],on:false,expire:false,errors:[]};
      const fresh=await context.newPage();
      fresh.on("pageerror",error=>seen.errors.push(error.message));
      await fresh.route(base+"/**",route=>{
        const url=new URL(route.request().url());
        if(url.pathname==="/"&&!seen.on)return route.fulfill({contentType:"text/html",body:loginHtml});
        if(url.pathname==="/api/session"&&route.request().method()==="POST"){
          seen.codes.push(route.request().postDataJSON().device_code);seen.on=true;seen.expire=false;
          return route.fulfill({contentType:"application/json",body:"{}"});
        }
        if(seen.expire&&url.pathname.startsWith("/api/")){seen.on=false;return route.fulfill({status:401,contentType:"application/json",body:"{}"});}
        return fixture(route);
      });
      await fresh.goto(base+start);
      return{context,fresh,seen};
    };
    const signedIn=url=>new URL(url).search==="?signed_in=1";
    for(const width of[360,1280]){
      // The captive entry /#device/connections/edit: sign-in, then the form in the Internet group under the canonical hash.
      let session=await entry(width,"/#device/connections/edit");
      await session.fresh.locator("#v2-device-code").fill("CODE1");
      await session.fresh.locator("button[type=submit]").click();
      await session.fresh.waitForURL(signedIn);
      await session.fresh.waitForSelector('form.configuration-layout');
      assert.strictEqual(await hashOf(session.fresh),"#device/connections/edit",`captive entry ${width}: canonical hash`);
      assert.deepStrictEqual(session.seen.codes,["CODE1"],`captive entry ${width}: one sign-in`);
      assert.deepStrictEqual(session.seen.errors,[],`captive entry ${width}: page errors`);
      await session.context.close();
      // The QR code #code=CODE signs in by itself and lands on Measure.
      session=await entry(width,"/#code=QRCODE");
      await session.fresh.waitForURL(signedIn);
      await session.fresh.waitForSelector(".readiness-hero");
      assert.strictEqual(await hashOf(session.fresh),"#measure",`QR entry ${width}: Measure`);
      assert.deepStrictEqual(session.seen.codes,["QRCODE"],`QR entry ${width}: the code is sent once`);
      assert(!session.fresh.url().includes("code="),`QR entry ${width}: the code left the address`);
      assert.deepStrictEqual(session.seen.errors,[],`QR entry ${width}: page errors`);
      await session.context.close();
      // A lost session on a project page: sign-in with ?return=, then the same project again (E16).
      session=await entry(width,"/#code=FIRST");
      await session.fresh.waitForURL(signedIn);
      await session.fresh.waitForSelector(".readiness-hero");
      await session.fresh.evaluate(()=>{location.hash="projects/p1";});
      await session.fresh.waitForSelector(".map-workspace");
      session.seen.expire=true;
      await session.fresh.waitForURL(url=>new URL(url).searchParams.has("return"));
      assert.strictEqual(new URL(session.fresh.url()).searchParams.get("return"),"/#projects/p1",`401 ${width}: return target`);
      await session.fresh.locator("#v2-device-code").fill("AGAIN");
      await session.fresh.locator("button[type=submit]").click();
      await session.fresh.waitForURL(signedIn);
      await session.fresh.waitForSelector(".map-workspace");
      assert.strictEqual(await hashOf(session.fresh),"#projects/p1",`401 ${width}: back on the project`);
      assert.deepStrictEqual(session.seen.codes,["FIRST","AGAIN"],`401 ${width}: sign-ins`);
      assert.deepStrictEqual(session.seen.errors,[],`401 ${width}: page errors`);
      await session.context.close();
    }
    console.log("navigation: sign-in entries ok");

    // 6. #110/#112 A3: three areas, no context navigation; the current entry follows the area (stakeout is a mode of Field).
    console.log("navigation: areas");
    await setLanguage(page,"en");
    await page.setViewportSize({width:1280,height:900});
    const AREA_OF=[["measure","measure"],["measure/setup","measure"],["projects","projects"],["projects/p1","projects"],["archive","projects"],
      ["device","device"],["device/display","device"],["device/diagnostics/log","device"]];
    const selectors=Object.fromEntries(PAGES);
    for(const [hash,area] of AREA_OF){
      await go(page,hash,selectors[hash]);
      const nav=await page.evaluate(()=>({context:document.querySelectorAll("#desktop-context-nav,.context-nav").length,
        routes:[...document.querySelectorAll("#desktop-nav a")].map(link=>link.dataset.route),
        current:[...document.querySelectorAll("#desktop-nav a[aria-current='page']")].map(link=>link.dataset.route)}));
      assert.deepStrictEqual(nav,{context:0,routes:["measure","projects","device"],current:[area]},`${hash}: areas`);
    }
    console.log("navigation: areas ok");
    assert.deepStrictEqual(errors,[],"page errors");
    await browser.close();
    console.log("navigation-browser=ok");return;
  }
  if(process.argv.includes("--field-flow-only")){
    // #24-UI Task 11 / #38a: set up and measure, two browsers, the frame reminder, a running measurement and returning.
    const base="http://local.test",errors=[],shotDir=process.env.RTK_SHOT_DIR;
    page.on("pageerror",error=>errors.push(error.message));
    const i18nModule=require(root+"/i18n.js"),dictionaries=i18nModule.dictionaries,v2de=i18nModule.v2de;
    const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
    const baseFix=structuredClone(live.current_fix),baseQuality=live.current_quality,baseProgress=()=>({active:false,collected:0,total:5});
    const readyNetwork={ntrip_state:"streaming",ntrip_config:"ready",last_ntrip_error_code:null,access_state:"ONLINE"};
    let fixSeq=100;
    const setFix=(qual,text)=>{live.current_fix={...baseFix,qual,fix_status_text:text,stale:false,correction_age_sec:1,fix_seq:++fixSeq};};
    const setReady=()=>{setFix(4,"RTK_FIXED");baseQuality.accepted=true;setVerdict([]);live.gnss_accuracy={state:"receiving",attempts:0};live.network={...readyNetwork};};
    tracking.projects[1].name="Second project";
    const resetWorld=()=>{
      flow.defaults={samples:5,antenna_height_m:0,reference_frame:"",reference_frame_epoch:""};flowPublish();
      Object.assign(tracking.projects[0],{point_count:1,frames:{unknown:1},unknown_frames:true,mixed_frames:false});
      tracking.projects[1].point_count=0;tracking.active_project_id="p1";
      live.active_project={id:"p1",name:"Project",line_count:1,point_count:1};live.active_line=null;live.measurement_progress=baseProgress();
      mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];syncCandidate();delete live.tracking_startup;
      setReady();
    };
    flow.on=true;
    const busyDone=p=>p.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
    const hashOf=p=>p.evaluate(()=>location.hash);
    const posts=(since,action)=>trackingPostLog.slice(since).filter(post=>!action||post.action===action);
    const requests=(since,path,method)=>requestLog.slice(since).filter(entry=>entry.path===path&&entry.method===method);
    const waitFor=async(check,message,timeout=8000)=>{const end=Date.now()+timeout;while(!check()){if(Date.now()>end)assert.fail(message);await page.waitForTimeout(50);}};
    const shiftClock=ms=>page.evaluate(value=>{window.__rtkClockShift+=value;},ms);
    // A second browser: its own context (own storage, own session), the same device model.
    const openBrowser=async(language,size,hash)=>{
      const context=await browser.newContext({viewport:size}),tab=await context.newPage();
      tab.setDefaultTimeout(20000);tab.on("pageerror",error=>errors.push(error.message));
      await context.addInitScript(value=>{try{localStorage.setItem("rtk-language",value);}catch(_){}},language);
      await context.route("http://local.test/**",fixture);
      await tab.goto(base+"/#"+hash);await tab.waitForSelector(hash==="measure"?".field-setup-summary":"#app-main > *");await busyDone(tab);
      return{context,tab};
    };
    const method=p=>({innerText:async()=>(await p.locator(".field-setup-summary b").innerText()).split(" · ")[0]}),frameRow=p=>({innerText:async()=>(await p.locator(".field-setup-summary b").innerText()).split(" · ").slice(2).join(" · ")});
    const REMINDER='.field-reminders .kit-callout';
    const configs=[["en",360],["de",360],["en",1280]];

    for(const [language,width] of configs){
      const size={width,height:width===1280?800:780},label=`${language} ${width}`,dict=dictionaries[language],vt=text=>language==="de"?v2de[text]:text,
        formatNumber=text=>language==="de"?text.replace(".",","):text;
      const begin=async hash=>{
        resetWorld();
        await page.setViewportSize(size);
        await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});
        await setLanguage(page,language);
        await page.waitForSelector(".field-setup-summary");
        if(hash&&hash!=="measure")await go(page,hash,"#app-main > *");
        await busyDone(page);
      };
      const STRIP="#shell-capture";
      await page.context().addInitScript(require("./acceptance/lib/capture-dom").installCaptureDOM);
      await openFieldConditions(page);
      const stripItem=()=>page.evaluate(selector=>__captureDOM.read(document.querySelector(selector+' .feedback-item[data-key="capture"]')),STRIP);
      const waitStrip=(kind,text,step)=>page.waitForFunction(([selector,kind,text])=>{const node=document.querySelector(selector+' .feedback-item[data-key="capture"]');
        return Boolean(node)&&node.classList.contains(kind)&&__captureDOM.read(node).text===__captureDOM.expected(text);},[STRIP,kind,text],{timeout:8000})
        .catch(async()=>assert.fail(`${label} ${step}: strip ${kind} "${text}" expected, got ${JSON.stringify(await stripItem())}`));
      const clickBar=name=>clickMeasureAction(page,name);
      const clickStrip=name=>page.evaluate(([selector,name])=>{const button=[...document.querySelectorAll(selector+" button")].find(node=>__captureDOM.label(node)===name);if(!button)throw new Error("strip button "+name+" missing");button.click();},[STRIP,name]);
      const startObjectPoint=async name=>{
        await clickBar(vt("Object point"));await page.locator("dialog.asset-sheet").waitFor();
        await page.locator('dialog.asset-sheet input[name="name"]').fill(name);
        await page.locator("dialog.asset-sheet").getByRole("button",{name:vt("Save point")}).click();
      };
      const openProjectPoint=async id=>{
        await go(page,"projects/"+id,".map-panel");
        await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").filter({hasText:"Valve 1"}).first().click();
        await page.waitForSelector(".point-card");
        return page.locator(".point-card").innerText();
      };
      const summary=p=>p.locator(".field-setup-summary").innerText();
      const projectRowText=p=>p.locator("#view-title").innerText();

      // A. Set up and start measuring.
      console.log(`field-flow: A set up and start ${label}`);
      await begin("projects");
      let since=trackingPostLog.length;
      await page.waitForSelector(".project-list");
      await page.locator(".project-card").filter({hasText:"Second project"}).click();
      await page.waitForFunction(()=>location.hash==="#projects/p2");await page.waitForSelector(".project-activation");await busyDone(page);
      assert.strictEqual(posts(since).length,0,`${label} A: opening a project sends nothing`);
      assert.strictEqual(await page.locator(".project-activation > p").innerText(),fill(dict["project.inactive"],{name:tracking.projects.find(project=>project.id===tracking.active_project_id).name}),`${label} A: opening does not activate`);
      await clickRoot(page,"measure");
      await page.waitForSelector("#view-title-action button");await busyDone(page);
      assert((await page.locator("#view-title").innerText())==="Project",`${label} A: Measure still shows p1`);
      await clickRoot(page,"projects");
      await page.waitForSelector(".project-list");
      await page.locator(".project-card").filter({hasText:"Second project"}).click();
      await page.waitForSelector(".project-activation");await busyDone(page);
      await page.getByRole("button",{name:vt("Activate for measurement"),exact:true}).click();
      await waitFor(()=>posts(since,"select_project").length===1,`${label} A: one select_project`);
      assert.deepStrictEqual(posts(since,"select_project").map(post=>post.project_id),["p2"],`${label} A: p2 activated`);
      await clickRoot(page,"measure");
      await page.waitForFunction(()=>document.querySelector("#view-title")&&document.querySelector("#view-title").textContent==="Second project");
      assert.strictEqual(posts(since).length,1,`${label} A: only the activation was sent`);
      // The method, the frame and the antenna height are saved on the field setup page.
      await page.locator(".field-setup-summary").click();
      await page.waitForFunction(()=>location.hash==="#measure/setup");await page.waitForSelector(".measurement-choice");await busyDone(page);
      const gateSince=requestLog.length;
      await page.locator('.measurement-choice [data-method="10"]').click();
      await page.waitForFunction(()=>document.querySelector('.measurement-choice [data-method="10"]').getAttribute("aria-checked")==="true");
      assert.deepStrictEqual(requests(gateSince,"/api/measurement-gate","PUT").map(entry=>JSON.parse(entry.body)),[{samples:10}],`${label} A: method body`);
      await page.locator("#field-setup-reference-frame").fill("ETRS89 (example)");
      await page.locator("#field-setup-antenna-height").fill("1.85");
      await page.locator('[data-action="save-field-setup"]').click();
      await waitFor(()=>requests(gateSince,"/api/field-setup","PUT").length===1,`${label} A: field setup saved`);
      assert.deepStrictEqual(JSON.parse(requests(gateSince,"/api/field-setup","PUT")[0].body),{antenna_height_m:"1.85",reference_frame:"ETRS89 (example)",reference_frame_epoch:""},`${label} A: field setup body`);
      assert.deepStrictEqual(flow.defaults,{samples:10,antenna_height_m:1.85,reference_frame:"ETRS89 (example)",reference_frame_epoch:""},`${label} A: the device model`);
      await clickRoot(page,"measure");
      await page.waitForSelector(".field-setup-summary");
      await page.waitForFunction(text=>document.querySelector('.field-setup-summary b').textContent.split(" · ").slice(2).join(" · ")===text,"ETRS89 (example)");
      assert.strictEqual(await method(page).innerText(),fill(dict["ui.sample_avg"],{count:"10"}),`${label} A: summary method`);
      assert((await page.locator('.field-setup-summary b').innerText()).includes(formatNumber("1.850")+" m"),`${label} A: summary antenna height`);
      assert((await page.locator(".field-setup-summary").innerText()).includes(dict["ui.new_measurements_only"]),`${label} A: for new measurements`);
      assert.strictEqual(await page.locator(REMINDER).count(),0,`${label} A: a set frame needs no reminder`);
      // A measurement with ten samples: the sheet counts to 10, the request carries samples:10, the strip offers Undo.
      await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("ready"));
      since=trackingPostLog.length;
      mockBoard.actionAnswers.add_asset={delay:2500,afterApply:()=>{live.measurement_progress=baseProgress();}};
      live.measurement_progress={active:true,collected:10,total:10,mode:"fixed",elapsed_sec:7};
      await startObjectPoint("Valve 24");
      await page.waitForSelector("dialog.measurement-sheet[open]");
      await page.waitForFunction(()=>document.querySelector("dialog.measurement-sheet .kit-metric b").textContent==="10 / 10");
      assert.strictEqual(await page.locator("dialog.measurement-sheet [role=progressbar]").getAttribute("aria-valuenow"),"100",`${label} A: progress bar reflects actual10 of10`);
      const savedText=vt("Object point saved")+" · Valve 24",undoLabel=dict["ui.undo_point"];
      await waitStrip("ok",savedText,"A saved");
      assert.deepStrictEqual(posts(since,"add_asset").map(post=>post.samples),[10],`${label} A: the request carries samples:10`);
      assert((await stripItem()).actions.some(action=>action.text===undoLabel),`${label} A: Undo offered`);
      // The page still holds the progress of the finished measurement until its live poll resumes; Undo then targets the new point directly.
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(300);
      assert.strictEqual(live.active_project.point_count,1,`${label} A: one point in p2`);
      const target=serverUndoCandidate().label;
      await clickStrip(undoLabel);
      await waitStrip("ok",fill(vt("{label} removed"),{label:target}),"A undone");
      assert.deepStrictEqual(posts(since).map(post=>post.action),["add_asset","undo"],`${label} A: add and undo`);
      assert.strictEqual(live.active_project.point_count,0,`${label} A: point count back`);
      // The connection drops for 12 s: loss, locked approval; afterwards the summary and the project row are the same.
      const summaryBefore=await summary(page),rowBefore=await projectRowText(page);
      blockLive();
      try{
        await shiftClock(12000);
        await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("stale-critical"));
        const bar=await page.evaluate(()=>[...document.querySelectorAll(".field-actions > button")].map(button=>button.disabled));
        assert(bar.length>0&&bar.every(Boolean),`${label} A: every action is locked while the link is lost ${JSON.stringify(bar)}`);
        assert.strictEqual(await summary(page),summaryBefore,`${label} A: summary unchanged during the loss`);
      }finally{mockBoard.releaseLive();}
      setFix(4,"RTK_FIXED");
      const released=Date.now();
      await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("ready")&&[...document.querySelectorAll(".field-actions > button")].some(button=>!button.disabled),null,{timeout:8000});
      assert(mockBoard.lastLiveServedAt>=released,`${label} A: approval comes from a fresh answer`);
      assert.strictEqual(await summary(page),summaryBefore,`${label} A: summary unchanged after the loss`);
      assert.strictEqual(await projectRowText(page),rowBefore,`${label} A: project row unchanged after the loss`);

      // B. Two browser contexts share one device.
      console.log(`field-flow: B two browsers ${label}`);
      await begin("measure");
      since=trackingPostLog.length;
      const cardBefore=await openProjectPoint("p1");
      await go(page,"measure",".field-setup-summary");
      const second=await openBrowser(language,size,"measure"),other=second.tab;
      try{
        assert.strictEqual(await method(other).innerText(),fill(dict["ui.sample_avg"],{count:"5"}),`${label} B: context 2 starts with 5 samples`);
        await go(page,"measure/setup",".measurement-choice");
        await page.locator('.measurement-choice [data-method="quality"]').click();
        await page.waitForFunction(()=>document.querySelector('.measurement-choice [data-method="quality"]').getAttribute("aria-checked")==="true");
        await waitFor(()=>flow.defaults.samples==="quality",`${label} B: the device took the method`);
        const saved=Date.now();
        await other.waitForFunction(text=>document.querySelector('.field-setup-summary b').textContent.split(" · ")[0]===text,vt("Until quality is OK"),{timeout:3000});
        assert(Date.now()-saved<=3200,`${label} B: context 2 follows within one poll`);
        await go(other,"measure/setup",".measurement-choice");
        assert.strictEqual(await other.locator('.measurement-choice [data-method="quality"]').getAttribute("aria-checked"),"true",`${label} B: context 2 setup shows the method`);
        assert.strictEqual(await other.locator('.measurement-choice [data-method="5"]').getAttribute("aria-checked"),"false");
        await go(page,"measure",".field-setup-summary");
        await page.waitForFunction(text=>document.querySelector('.field-setup-summary b').textContent.split(" · ")[0]===text,vt("Until quality is OK"));
        await other.locator("#field-setup-reference-frame").fill("ETRS89 (second)");
        await other.locator('[data-action="save-field-setup"]').click();
        await waitFor(()=>flow.defaults.reference_frame==="ETRS89 (second)",`${label} B: the device took the frame`);
        await page.waitForFunction(text=>document.querySelector('.field-setup-summary b').textContent.split(" · ").slice(2).join(" · ")===text,"ETRS89 (second)",{timeout:3500});
        assert.deepStrictEqual(posts(since),[],`${label} B: no tracking action was sent`);
        assert.strictEqual(requestLog.slice(0).filter(entry=>entry.path==="/api/tracking"&&entry.method==="POST").length,trackingPostLog.length,`${label} B: the request log agrees`);
        assert.strictEqual(await openProjectPoint("p1"),cardBefore,`${label} B: the saved point keeps its own values`);
        assert.deepStrictEqual(tracking.projects[0].frames,{unknown:1},`${label} B: the project keeps its frame tally`);
      }finally{await second.context.close();}

      // C. Reminder #38a.
      console.log(`field-flow: C frame reminder ${label}`);
      await begin("measure");
      since=trackingPostLog.length;
      const frameTally=structuredClone(tracking.projects[0].frames);
      await page.waitForSelector(REMINDER);
      assert.strictEqual(await page.locator(REMINDER).isVisible(),true,`${label} C: reminder with an RTK fix and an empty frame`);
      assert(await page.locator(REMINDER).innerText().then(text=>text.includes(dict["ui.frame_reminder"])),`${label} C: reminder text`);
      await page.locator(REMINDER).getByRole("button",{name:dict["ui.why_close"],exact:true}).click();
      await page.waitForSelector(REMINDER,{state:"detached"});
      await clickRoot(page,"projects");await page.waitForSelector(".project-list");
      await clickRoot(page,"measure");await page.waitForSelector(".field-setup-summary");await page.waitForTimeout(2300);
      assert.strictEqual(await page.locator(REMINDER).count(),0,`${label} C: hidden after navigation`);
      await page.reload();await page.waitForSelector(".field-setup-summary");await page.waitForTimeout(2300);
      assert.strictEqual(await page.locator(REMINDER).count(),0,`${label} C: hidden after a reload`);
      const fresh=await openBrowser(language,size,"measure"),newer=fresh.tab;
      try{
        await newer.waitForSelector(REMINDER);
        // A browser that did not hide the reminder follows the device: back to the visible state in the first one.
        await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});
        await page.reload();await page.waitForSelector(REMINDER);
        await newer.locator(REMINDER).getByRole("button",{name:dict["ui.frame_reminder_open"],exact:true}).click();
        await newer.waitForFunction(()=>location.hash==="#measure/setup/frame");
        await newer.waitForFunction(()=>document.activeElement&&document.activeElement.id==="field-setup-reference-frame");
        await newer.locator("#field-setup-reference-frame").fill("ETRS89 (example)");
        await newer.locator('[data-action="save-field-setup"]').click();
        await waitFor(()=>flow.defaults.reference_frame==="ETRS89 (example)",`${label} C: the device took the frame`);
        await page.waitForSelector(REMINDER,{state:"detached",timeout:4000});
        assert.strictEqual(await frameRow(page).innerText(),"ETRS89 (example)",`${label} C: first browser shows the frame`);
        await go(newer,"measure",".field-setup-summary");await newer.waitForTimeout(2300);
        assert.strictEqual(await newer.locator(REMINDER).count(),0,`${label} C: gone in the second context as well`);
      }finally{await fresh.context.close();}
      // The reminder follows the fix: RTK FLOAT shows it, a plain GPS fix does not.
      flow.defaults.reference_frame="";flowPublish();setFix(5,"RTK_FLOAT");
      await page.waitForSelector(REMINDER,{timeout:4000});
      setFix(1,"GPS_FIX");
      await page.waitForSelector(REMINDER,{state:"detached",timeout:4000});
      assert.deepStrictEqual(posts(since),[],`${label} C: no tracking action`);
      assert.deepStrictEqual(tracking.projects[0].frames,frameTally,`${label} C: the project points are unchanged`);

      // D. A running measurement survives navigation.
      console.log(`field-flow: D running measurement ${label}`);
      await begin("measure");
      since=trackingPostLog.length;
      let letThrough;
      const held=new Promise(resolve=>{letThrough=resolve;});
      mockBoard.actionAnswers.add_asset={hold:held,afterApply:()=>{live.measurement_progress=baseProgress();}};
      live.measurement_progress={active:true,collected:3,total:5,mode:"fixed",elapsed_sec:3};
      await startObjectPoint("Valve 25");
      await page.waitForSelector("dialog.measurement-sheet[open]");
      await waitFor(()=>posts(since,"add_asset").length===1,`${label} D: the measurement started`);
      await page.goBack();
      await page.waitForSelector("dialog.measurement-sheet[open]",{state:"detached"});
      assert.strictEqual(await hashOf(page),"#measure",`${label} D: Back only closed the sheet`);
      await clickRoot(page,"projects");await page.waitForSelector(".project-list");
      await clickRoot(page,"measure");await page.waitForSelector(".measurement-resume");
      assert.strictEqual(await page.locator(".measurement-resume .resume-title").innerText(),vt("Measurement running"),`${label} D: running notice`);
      assert.strictEqual(await page.locator(".measurement-resume button[data-measurement-cancel]").innerText(),vt("Cancel measurement"),`${label} D: cancel offered`);
      const locked=await page.evaluate(()=>[...document.querySelectorAll(".field-actions button:not(.danger):not([data-feedback-dismiss])")].map(button=>button.disabled));
      assert(locked.length>0&&locked.every(Boolean),`${label} D: the other actions are locked ${JSON.stringify(locked)}`);
      letThrough();
      await waitStrip("ok",vt("Object point saved")+" · Valve 25","D saved");
      assert.strictEqual(posts(since,"add_asset").length,1,`${label} D: one measurement only`);
      await page.waitForFunction(()=>!document.querySelector(".measurement-resume"));
      assert.strictEqual(posts(since,"add_asset").length,1,`${label} D: still one measurement`);

      // E. Maintenance while a measurement runs, and the way back after a restart.
      console.log(`field-flow: E maintenance and returning ${label}`);
      await begin("measure");
      since=requestLog.length;
      const trackingSince=trackingPostLog.length;
      live.measurement_progress={active:true,collected:2,total:5,mode:"fixed",elapsed_sec:2};
      await clickRoot(page,"device");
      await page.waitForFunction(()=>location.hash==="#device");await busyDone(page);
      await page.waitForSelector('[data-card="restart"]');await busyDone(page);
      await page.getByRole("button",{name:vt("Restart device"),exact:true}).click();
      await page.waitForSelector("dialog[open]");
      const dialogText=await page.locator("dialog[open]").innerText();
      assert(dialogText.includes(dict["ui.guided_warn_measurement"]),`${label} E: the warning names the running measurement`);
      assert(await page.locator("dialog[open]").getByRole("button",{name:dict["ui.guided_restart_anyway"],exact:true}).isVisible(),`${label} E: Restart anyway`);
      await page.locator("dialog[open]").getByRole("button",{name:vt("Cancel"),exact:true}).click();
      await page.waitForSelector("dialog[open]",{state:"detached"});
      await page.waitForTimeout(500);
      assert.strictEqual(requests(since,"/api/reboot","POST").length,0,`${label} E: no restart was requested`);
      assert.deepStrictEqual(posts(trackingSince),[],`${label} E: the measurement was not touched`);
      assert.strictEqual(live.measurement_progress.active,true,`${label} E: the measurement runs on`);
      live.measurement_progress=baseProgress();
      // A restart marker from the old configuration route: the alias is replaced before the watcher resumes.
      await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});
      await page.evaluate(([key,marker])=>sessionStorage.setItem(key,JSON.stringify(marker)),["rtk-restart-watch",{v:1,kind:"apply",route:"device/connections/edit",phase:"back",started_ms:Date.now(),apply_id:"0123456789abcdef",boot_id:"a1b2c3d4",host:"rtk-test.local",target_ssid:"NewNet",attempt:{keys:["wifi_ssid"],wifi_ssid:"NewNet"}}]);
      await page.goto("about:blank");
      await page.goto(base+"/#device/connections/edit");
      await page.waitForSelector("section.restart-watch");
      await page.waitForSelector('form.configuration-layout');
      assert.strictEqual(await hashOf(page),"#device/connections/edit",`${label} E: the form opens under the canonical route`);
      assert.strictEqual(await page.locator('form.configuration-layout input[name="wifi_ssid"]').count(),1,`${label} E: the Wi-Fi field is in the form`);
      await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});

      // F. The two backups name their scope.
      console.log(`field-flow: F backup scopes ${label}`);
      await begin("device/maintenance");
      await page.waitForSelector('[data-card="config-backup"]');
      const backup=await page.locator('[data-card="config-backup"]').innerText();
      assert.deepStrictEqual(await page.locator('[data-card="config-backup"] [data-backup-section]').allInnerTexts(),[dict["maint.connections"],dict["maint.credentials"],[dict["ui.rules_title"],dict["ui.method_title"]].join(" · "),[dict["ui.route_field_setup"],dict["ui.antenna_height_short"],dict["ui.frame_short"],dict["ui.reference_frame_epoch"]].join(" · "),dict["maint.stakeout"]],`${label} F: the device backup names every included section`);
      assert(backup.includes(dict["maint.excluded"]),`${label} F: it points to the projects for survey data`);
      assert.strictEqual(await page.locator('[data-card="config-backup"] a[href="/#projects"]').count(),1,`${label} F: link to the projects`);
      await go(page,"projects",".data-management");
      await page.locator(".data-management summary").click();
      const management=await page.locator(".data-management").innerText();
      assert(management.includes(dict["ui.data_management_scope"]),`${label} F: data management names all projects and the device backup`);
      assert.strictEqual(await page.locator('.data-management a[href="/#device/maintenance"]').count(),1,`${label} F: link to the maintenance`);
      assert.strictEqual(await page.locator(".dialog-open, dialog[open]").count(),0);
    }

    // Screenshots for the documentation (English), only with RTK_SHOT_DIR.
    if(shotDir){
      console.log("field-flow: screenshots");
      fs.mkdirSync(shotDir,{recursive:true});
      const shoot=async(name,size,hash,selector,prepare,settled)=>{
        resetWorld();
        await page.setViewportSize(size);
        await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});
        await setLanguage(page,"en");
        if(prepare)await prepare();
        await go(page,hash,selector);
        if(settled)await page.waitForFunction(settled,null,{timeout:8000});
        await page.waitForTimeout(600);
        await page.screenshot({path:`${shotDir}/${name}`});
      };
      for(const [suffix,size] of [["phone",{width:360,height:780}],["desktop",{width:1280,height:800}]]){
        await shoot(`status-${suffix}.png`,size,"measure",".readiness-hero.ready",async()=>{live.active_line={id:"ls1",name:"Water line",state:"recording",recording_mode:"survey",vertex_count:12,length_m:34.5,recording_sec:90};},()=>!document.querySelector(".field-actions").innerText.includes("Start line"));
        await shoot(`project-map-${suffix}.png`,size,"projects/p1",".map-panel");
        await page.waitForSelector(".map-world, .map-workspace");
        await shoot(`configuration-${suffix}.png`,size,"device/connections/edit",'form.configuration-layout');
        resetWorld();
        await page.setViewportSize(size);
        await setLanguage(page,"en");
        let letThrough;
        const held=new Promise(resolve=>{letThrough=resolve;});
        mockBoard.actionAnswers.add_asset={hold:held,afterApply:()=>{live.measurement_progress=baseProgress();}};
        live.measurement_progress={active:true,collected:3,total:5,mode:"fixed",elapsed_sec:3};
        await page.evaluate(()=>{[...document.querySelectorAll(".field-actions > button")].find(node=>node.dataset.action==="object-point").click();});
        await page.locator("dialog.asset-sheet").waitFor();
        await page.locator('dialog.asset-sheet input[name="name"]').fill("Valve 26");
        await page.locator("dialog.asset-sheet").getByRole("button",{name:"Save point"}).click();
        await page.waitForSelector("dialog.measurement-sheet[open]");
        await page.waitForFunction(()=>document.querySelector("dialog.measurement-sheet .kit-metric b").textContent.endsWith(" / 5"));
        await page.screenshot({path:`${shotDir}/measure-dialog-${suffix}.png`});
        letThrough();
        await page.waitForSelector("dialog.measurement-sheet",{state:"detached"});
      }
    }
    assert.deepStrictEqual(errors,[],"page errors");
    await browser.close();
    console.log("field-flow-browser=ok");return;
  }
  if(process.argv.includes("--frame-suggestion-only")){
    // #38b Task 7: the frame the correction service reports (RTCM 1300), in both languages from 320 to 1280 px:
    // A adopt it, B dismiss it, C a differing frame or epoch, D no 1300. The device model is flow (see flowSuggestion).
    const base="http://local.test",errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    const i18nModule=require(root+"/i18n.js"),dictionaries=i18nModule.dictionaries,v2de=i18nModule.v2de;
    const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
    const baseFix=structuredClone(live.current_fix),baseQuality=live.current_quality,baseProgress=()=>({active:false,collected:0,total:5});
    const readyNetwork={ntrip_state:"streaming",ntrip_config:"ready",last_ntrip_error_code:null,access_state:"ONLINE"};
    let fixSeq=100;
    const setFix=(qual,text)=>{live.current_fix={...baseFix,qual,fix_status_text:text,stale:false,correction_age_sec:1,fix_seq:++fixSeq};};
    const setReady=()=>{setFix(4,"RTK_FIXED");baseQuality.accepted=true;setVerdict([]);live.gnss_accuracy={state:"receiving",attempts:0};live.network={...readyNetwork};};
    // The device before each case: the field setup and the announcement of the correction service.
    const resetWorld=(frame,epoch,service)=>{
      flow.putDelay=0;flow.service=service;
      flow.defaults={samples:5,antenna_height_m:0,reference_frame:frame,reference_frame_epoch:epoch};flowPublish();
      Object.assign(tracking.projects[0],{point_count:1,frames:{unknown:1},unknown_frames:true,mixed_frames:false});
      tracking.projects[1].point_count=0;tracking.active_project_id="p1";
      live.active_project={id:"p1",name:"Project",line_count:1,point_count:1};live.active_line=null;live.measurement_progress=baseProgress();
      mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];syncCandidate();delete live.tracking_startup;
      setReady();
    };
    flow.on=true;
    const requests=(since,path,method)=>requestLog.slice(since).filter(entry=>entry.path===path&&entry.method===method);
    const waitFor=async(check,message,timeout=8000)=>{const end=Date.now()+timeout;while(!check()){if(Date.now()>end)assert.fail(message);await page.waitForTimeout(50);}};
    const openBrowser=async(language,size,hash)=>{
      const context=await browser.newContext({viewport:size}),tab=await context.newPage();
      tab.setDefaultTimeout(20000);tab.on("pageerror",error=>errors.push(error.message));
      await context.addInitScript(value=>{try{localStorage.setItem("rtk-language",value);}catch(_){}},language);
      await context.route("http://local.test/**",fixture);
      await tab.goto(base+"/#"+hash);await tab.waitForSelector(".field-setup-layout");
      await tab.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
      return{context,tab};
    };
    const REMINDER='.field-reminders .kit-callout',DIFFERS='.field-reminders [data-notice="frame-differs"]',BOX='[data-card="field-setup"] [data-notice="frame-suggestion"]',
      CONFIRMED='[data-card="field-setup"] [data-slot="frame-suggestion"] [data-hint="frame-confirmed"]',ADOPT=BOX+' [data-action="adopt-frame"]',DISMISS=BOX+' [data-action="dismiss-frame"]',
      FRAME_INPUT="#field-setup-reference-frame",EPOCH_INPUT="#field-setup-reference-frame-epoch",ANTENNA_INPUT="#field-setup-antenna-height";
    const SIZES=[[320,780],[360,780],[390,844],[480,900],[1280,800]];
    // Every control of the notices is at least 48 x 48 px and the page does not scroll sideways.
    const assertNoticeFits=async(p,selector,label)=>{
      const found=await p.evaluate(selector=>[...document.querySelectorAll(selector+" button, "+selector+" a.btn")].map(node=>{const box=node.getBoundingClientRect();return{text:node.textContent,width:box.width,height:box.height};}),selector);
      assert(found.length>0,`${label}: controls of ${selector}`);
      for(const item of found)assert(item.width>=48&&item.height>=48,`${label}: ${JSON.stringify(item)} is at least 48 x 48`);
      assertLayout(await layoutAudit(p),label);
    };

    for(const language of["en","de"]){
      const dict=dictionaries[language],vt=text=>language==="de"?v2de[text]:text;
      const epochText=epoch=>epoch?fill(vt("epoch {epoch}"),{epoch}):dict["ui.frame_epoch_none"];
      const differsText=(frame,epoch,current,currentEpoch)=>fill(vt("The correction service reports {frame} ({epoch}), the field setup says {current} ({current_epoch}). New RTK points are saved with the field setup value."),
        {frame,epoch:epochText(epoch),current:current||dict["ui.frame_not_set"],current_epoch:epochText(currentEpoch)});
      const newText=(frame,epoch)=>epoch?fill(vt("{frame}, epoch {epoch} – use it for new measurements?"),{frame,epoch}):fill(vt("{frame} – use it for new measurements?"),{frame});
      for(const [width,height] of SIZES){
        const size={width,height},label=`${language} ${width}`;
        const begin=async(hash,frame,epoch,service)=>{
          resetWorld(frame,epoch,service);
          await page.setViewportSize(size);
          await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}});
          await setLanguage(page,language);
          await page.waitForSelector(".field-setup-summary");
          if(hash!=="measure")await go(page,hash,".field-setup-layout");
          await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
        };
        const boxText=p=>p.locator(BOX).innerText();

        // A. Adopt the reported frame: only the click writes, and it writes exactly what was shown.
        console.log(`frame-suggestion: A adopt ${label}`);
        await begin("measure","","",{frame:"ETRS89",epoch:"2010.0",anchor:null});
        let since=requestLog.length;
        await page.waitForSelector(REMINDER);
        assert(await page.locator(REMINDER).innerText().then(text=>text.includes(fill(vt("The correction service reports {frame}."),{frame:"ETRS89"}))),`${label} A: the reminder names the reported frame`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} A: no PUT before a click (Measure)`);
        await go(page,"measure/setup",".field-setup-layout");
        await page.waitForSelector(BOX);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} A: no PUT before a click (Field setup)`);
        assert.strictEqual(await page.locator(BOX+" p").nth(1).innerText(),newText("ETRS89","2010.0"),`${label} A: the question`);
        assert.strictEqual(await page.locator(BOX+" strong").innerText(),dict["ui.frame_suggestion_title"],`${label} A: the title`);
        assert.strictEqual(await page.locator(ADOPT).innerText(),dict["ui.frame_suggestion_adopt"],`${label} A: adopt button`);
        assert.strictEqual(await page.locator(DISMISS).innerText(),dict["ui.frame_suggestion_dismiss"],`${label} A: dismiss button`);
        const places=await page.evaluate(([box,input])=>({box:document.querySelector(box).getBoundingClientRect().bottom,input:document.querySelector(input).getBoundingClientRect().top}),[BOX,FRAME_INPUT]);
        assert(places.box<=places.input,`${label} A: the box sits above the frame field ${JSON.stringify(places)}`);
        await assertNoticeFits(page,BOX,`${label} A box`);
        await page.locator(ANTENNA_INPUT).fill("1.23");
        await page.locator(ADOPT).click();
        await waitFor(()=>requests(since,"/api/field-setup","PUT").length===1,`${label} A: one PUT`);
        assert.deepStrictEqual(JSON.parse(requests(since,"/api/field-setup","PUT")[0].body),{reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},`${label} A: exactly the shown values`);
        await page.waitForSelector(CONFIRMED);
        assert.strictEqual(await page.locator(CONFIRMED).innerText(),dict["ui.frame_suggestion_matches"],`${label} A: confirmed`);
        assert.strictEqual(await page.locator(FRAME_INPUT).inputValue(),"ETRS89",`${label} A: frame field filled`);
        assert.strictEqual(await page.locator(EPOCH_INPUT).inputValue(),"2010.0",`${label} A: epoch field filled`);
        assert.strictEqual(await page.locator(ANTENNA_INPUT).inputValue(),"1.23",`${label} A: the unsaved antenna height stays`);
        assert.strictEqual(flow.defaults.antenna_height_m,0,`${label} A: the antenna height was not saved`);
        assert.strictEqual(await page.locator(BOX).count(),0,`${label} A: the question is gone`);
        await go(page,"measure",".field-setup-summary");
        await page.waitForFunction(()=>!document.querySelector('.field-reminders .kit-callout'));
        await page.waitForTimeout(2300);
        assert.strictEqual(await page.locator(REMINDER).count(),0,`${label} A: no reminder after adopting`);
        assert.strictEqual(await page.locator(DIFFERS).count(),0,`${label} A: no warning after adopting`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,1,`${label} A: still one PUT`);
        if(width===390){
          // A slow PUT: a new suggestion arrives meanwhile, a second click sends nothing, nothing unseen is saved.
          console.log(`frame-suggestion: A slow PUT ${label}`);
          await begin("measure/setup","","",{frame:"ETRS89",epoch:"2010.0",anchor:null});
          since=requestLog.length;
          await page.waitForSelector(BOX);
          flow.putDelay=8000;
          await page.evaluate(selector=>{const button=document.querySelector(selector);button.click();button.click();},ADOPT);
          await page.waitForFunction(selector=>{const button=document.querySelector(selector);return Boolean(button)&&button.disabled;},ADOPT);
          // A clean adoption shows no save bar (T2.1); the dirty editor below exercises the Save/Adopt exclusion.
          const SAVE='[data-action="save-field-setup"]';
          assert.strictEqual(await page.locator(SAVE).count(),0,`${label} A: no save bar while the clean adoption runs`);
          flow.service={frame:"ETRS89",epoch:"2020.0",anchor:null};flowPublish();
          await page.waitForFunction(selector=>{const box=document.querySelector(selector);return Boolean(box)&&box.textContent.includes("2020.0");},BOX,{timeout:7000});
          assert.strictEqual(await page.locator(ADOPT).isDisabled(),true,`${label} A: the new suggestion arrives while the PUT runs and cannot be adopted yet`);
          assert.strictEqual(await page.locator(SAVE).count(),0,`${label} A: still no save bar while the new suggestion arrives`);
          await page.evaluate(selector=>{const button=document.querySelector(selector);if(button)button.click();},ADOPT);
          await page.waitForTimeout(300);
          assert.strictEqual(requests(since,"/api/field-setup","PUT").length,1,`${label} A: a double click and a click on the new suggestion send one PUT`);
          await waitFor(()=>flow.defaults.reference_frame==="ETRS89",`${label} A: the delayed PUT arrived`,9000);
          assert.deepStrictEqual(JSON.parse(requests(since,"/api/field-setup","PUT")[0].body),{reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},`${label} A: the delayed PUT carries the shown values`);
          assert.strictEqual(flow.defaults.reference_frame_epoch,"2010.0",`${label} A: the unseen epoch was not saved`);
          await page.waitForFunction(selector=>{const box=document.querySelector(selector);return Boolean(box)&&box.textContent.includes("2020.0")&&!box.querySelector("button").disabled;},BOX,{timeout:9000});
          assert.strictEqual(requests(since,"/api/field-setup","PUT").length,1,`${label} A: the new suggestion waits for its own click`);
          assert.strictEqual(await page.locator(SAVE).count(),0,`${label} A: no save bar when the adopted fields are the saved values`);
          assert.strictEqual(await page.locator("#field-setup-reference-frame").inputValue(),"ETRS89",`${label} A: the frame input shows the adopted frame`);
          assert.strictEqual(await page.locator("#field-setup-reference-frame-epoch").inputValue(),"2010.0",`${label} A: the epoch input shows the adopted epoch`);
          flow.putDelay=0;
          // R-258 (P3-5): a changed editor shows Save next to the suggestion; one write lock holds in both orders.
          console.log(`frame-suggestion: A dirty overlap ${label}`);
          await begin("measure/setup","","",{frame:"ETRS89",epoch:"2010.0",anchor:null});
          since=requestLog.length;
          await page.waitForSelector(BOX);
          await page.locator("#field-setup-antenna-height").fill("1.5");
          await page.waitForSelector(SAVE);
          const both=(first,second)=>page.evaluate(([first,second])=>{document.querySelector(first).click();document.querySelector(second).click();},[first,second]);
          const locked=()=>page.evaluate(([save,adopt])=>[document.querySelector(save).disabled,document.querySelector(adopt).disabled],[SAVE,ADOPT]);
          flow.putDelay=8000;
          await both(ADOPT,SAVE);
          await page.waitForTimeout(300);
          assert.deepStrictEqual(await locked(),[true,true],`${label} A: Adopt locks Save`);
          assert.strictEqual(requests(since,"/api/field-setup","PUT").length,1,`${label} A: Adopt then Save sends one PUT`);
          assert.deepStrictEqual(JSON.parse(requests(since,"/api/field-setup","PUT")[0].body),{reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},`${label} A: the one PUT is the adoption`);
          await waitFor(()=>flow.defaults.reference_frame==="ETRS89",`${label} A: the delayed adoption arrived`,9000);
          await page.waitForFunction(selector=>{const button=document.querySelector(selector);return Boolean(button)&&!button.disabled;},SAVE,{timeout:9000});
          assert.strictEqual(flow.defaults.antenna_height_m,0,`${label} A: the change of the editor was not saved with the adoption`);
          flow.service={frame:"ETRS89",epoch:"2020.0",anchor:null};flowPublish();
          await page.waitForFunction(selector=>{const box=document.querySelector(selector);return Boolean(box)&&box.textContent.includes("2020.0")&&!box.querySelector("button").disabled;},BOX,{timeout:9000});
          since=requestLog.length;
          await both(SAVE,ADOPT);
          await page.waitForTimeout(300);
          assert.deepStrictEqual(await locked(),[true,true],`${label} A: Save locks Adopt`);
          assert.strictEqual(requests(since,"/api/field-setup","PUT").length,1,`${label} A: Save then Adopt sends one PUT`);
          assert.strictEqual(JSON.parse(requests(since,"/api/field-setup","PUT")[0].body).reference_frame_epoch,"2010.0",`${label} A: the one PUT is the Save of the shown values`);
          await waitFor(()=>flow.defaults.antenna_height_m===1.5,`${label} A: the delayed Save arrived`,9000);
          assert.strictEqual(flow.defaults.reference_frame_epoch,"2010.0",`${label} A: the unseen epoch was not saved`);
          flow.putDelay=0;
        }

        // B. Dismiss: held for this tab session and exactly this suggestion.
        console.log(`frame-suggestion: B dismiss ${label}`);
        await begin("measure/setup","","",{frame:"ETRS89",epoch:"2010.0",anchor:null});
        since=requestLog.length;
        await page.waitForSelector(BOX);
        await page.locator(DISMISS).click();
        await page.waitForSelector(BOX,{state:"detached"});
        await go(page,"measure",".field-setup-summary");await go(page,"measure/setup",".field-setup-layout");await page.waitForTimeout(2300);
        assert.strictEqual(await page.locator(BOX).count(),0,`${label} B: hidden after navigation`);
        await page.reload();await page.waitForSelector(".field-setup-layout");await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");await page.waitForTimeout(2300);
        assert.strictEqual(await page.locator(BOX).count(),0,`${label} B: hidden after a reload in the same tab`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} B: dismissing writes nothing`);
        assert.strictEqual(flow.defaults.reference_frame,"",`${label} B: the field setup is unchanged`);
        const fresh=await openBrowser(language,size,"measure/setup");
        try{
          await fresh.tab.waitForSelector(BOX);
          assert.strictEqual(await boxText(fresh.tab).then(text=>text.includes(newText("ETRS89","2010.0"))),true,`${label} B: a new browser context sees it`);
        }finally{await fresh.context.close();}
        flow.service={frame:"ETRS89/DREF91",epoch:"",anchor:null};flowPublish();
        await page.waitForSelector(BOX,{timeout:8000});
        assert.strictEqual(await page.locator(BOX+" p").nth(1).innerText(),newText("ETRS89/DREF91",""),`${label} B: a changed suggestion is shown again`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} B: still nothing written`);

        // C. A differing frame, then only a differing epoch, then a change from another browser.
        console.log(`frame-suggestion: C differs ${label}`);
        await begin("measure","ITRF2014","",{frame:"ETRS89",epoch:"",anchor:null});
        since=requestLog.length;
        await page.waitForSelector(DIFFERS);
        assert.strictEqual(await page.locator(DIFFERS+" p").innerText(),differsText("ETRS89","","ITRF2014",""),`${label} C: Measure warns with both frames`);
        assert.strictEqual(await page.locator(REMINDER).count(),0,`${label} C: the frame is set, no reminder`);
        await assertNoticeFits(page,DIFFERS,`${label} C measure`);
        await go(page,"measure/setup",".field-setup-layout");
        await page.waitForSelector(BOX);
        assert.strictEqual(await page.locator(BOX+" p").nth(1).innerText(),differsText("ETRS89","","ITRF2014",""),`${label} C: Field setup warns with both frames`);
        assert.strictEqual(await page.locator(BOX).evaluate(node=>node.classList.contains("warn")),true,`${label} C: warning style`);
        await assertNoticeFits(page,BOX,`${label} C box`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} C: a warning writes nothing`);
        // Only the epoch differs.
        await begin("measure","ETRS89","2010.0",{frame:"ETRS89",epoch:"2020.0",anchor:null});
        since=requestLog.length;
        await page.waitForSelector(DIFFERS);
        assert.strictEqual(await page.locator(DIFFERS+" p").innerText(),differsText("ETRS89","2020.0","ETRS89","2010.0"),`${label} C: Measure shows both epochs`);
        await go(page,"measure/setup",".field-setup-layout");
        await page.waitForSelector(BOX);
        assert.strictEqual(await page.locator(BOX+" p").nth(1).innerText(),differsText("ETRS89","2020.0","ETRS89","2010.0"),`${label} C: Field setup shows both epochs`);
        await page.locator(ADOPT).click();
        await waitFor(()=>requests(since,"/api/field-setup","PUT").length===1,`${label} C: one PUT`);
        assert.deepStrictEqual(JSON.parse(requests(since,"/api/field-setup","PUT")[0].body),{reference_frame:"ETRS89",reference_frame_epoch:"2020.0"},`${label} C: exactly the reported epoch`);
        await page.waitForSelector(CONFIRMED);
        assert.strictEqual(await page.locator(EPOCH_INPUT).inputValue(),"2020.0",`${label} C: epoch field filled`);
        // Another browser changes the field setup while this page shows a suggestion: the box follows without a reload.
        await begin("measure/setup","","",{frame:"ETRS89",epoch:"2010.0",anchor:null});
        since=requestLog.length;
        await page.waitForSelector(BOX);
        await page.locator(FRAME_INPUT).fill("typed");
        flow.defaults.reference_frame="ITRF2020";flow.defaults.reference_frame_epoch="";flowPublish();
        await page.waitForFunction(selector=>{const box=document.querySelector(selector);return Boolean(box)&&box.textContent.includes("ITRF2020");},BOX,{timeout:8000});
        assert.strictEqual(await page.locator(BOX+" p").nth(1).innerText(),differsText("ETRS89","2010.0","ITRF2020",""),`${label} C: the box follows the foreign change`);
        assert.strictEqual(await page.locator(FRAME_INPUT).inputValue(),"typed",`${label} C: the typed input is not overwritten`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} C: nothing written`);

        // D. No 1300: no box, no warning, the #38a reminder as before.
        console.log(`frame-suggestion: D no 1300 ${label}`);
        await begin("measure","","",null);
        since=requestLog.length;
        await page.waitForSelector(REMINDER);
        assert.strictEqual(await page.locator(REMINDER+" p").count(),1,`${label} D: the reminder keeps its single sentence`);
        assert.strictEqual(await page.locator(REMINDER+" p").innerText(),dict["ui.frame_reminder"],`${label} D: reminder text`);
        assert.strictEqual(await page.locator(DIFFERS).count(),0,`${label} D: no warning on Measure`);
        await go(page,"measure/setup",".field-setup-layout");await page.waitForTimeout(2300);
        assert.strictEqual(await page.locator('[data-notice="frame-suggestion"]').count(),0,`${label} D: no box`);
        await begin("measure","ITRF2014","",null);
        await page.waitForTimeout(2300);
        assert.strictEqual(await page.locator('[data-notice="frame-differs"], [data-notice="frame-reminder"]').count(),0,`${label} D: nothing with a set frame`);
        assert.strictEqual(requests(since,"/api/field-setup","PUT").length,0,`${label} D: nothing written`);
      }
    }
    assert.deepStrictEqual(errors,[],"page errors");
    await browser.close();
    console.log("frame-suggestion-browser=ok");return;
  }
  if(process.argv.includes("--export-only")){
    // #46: the GeoJSON export flow in the export sheet of a project, driven by a hand-steered export request (see the init script):
    // a delayed start, a slow stream, share and download, cancel, an incomplete or lost stream, a refusal, a stall, a hidden page,
    // leaving the view, the keyboard, live regions, closing the sheet during a run (the close question), layout and cleanup.
    const base="http://local.test",errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    const i18nModule=require(root+"/i18n.js"),dictionaries=i18nModule.dictionaries;
    const dict=lang=>dictionaries[lang];
    const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
    const sizeText=(lang,bytes)=>{const digits=bytes<100000?0:1,value=bytes<100000?bytes/1000:bytes/1e6;
      return new Intl.NumberFormat(lang==="de"?"de-DE":"en-US",{minimumFractionDigits:digits,maximumFractionDigits:digits}).format(value)+(bytes<100000?" kB":" MB");};
    // The test document: four parts (the three-part runs join the last two), about 2 kB each, complete only as a whole.
    const feature=(name,x)=>`{"type":"Feature","geometry":{"type":"Point","coordinates":[${x},50.2]},"properties":{"name":"${name}","note":"${"n".repeat(1900)}"}}`;
    const P=[`{"type":"FeatureCollection","features":[${feature("A",8.1)},`,`${feature("B",8.2)},`,`${feature("C",8.3)},`,`${feature("D",8.4)}]}`];
    const DOC=P.join(""),DOC_BYTES=Buffer.byteLength(DOC);
    const THREE=[P[0],P[1],P[2]+P[3]];
    const sheet=page.locator("dialog.export-sheet[open]"),flow=page.locator("dialog.export-sheet .export-flow");
    const startButton=page.locator('dialog.export-sheet [data-export-action="start"]');
    const QUESTION="dialog.export-close-question",question=page.locator(QUESTION+"[open]");
    const respond=options=>page.evaluate(value=>window.__exportRespond(value),options||{});
    const feed=text=>page.evaluate(value=>window.__exportFeed(value),text);
    const finish=kind=>page.evaluate(value=>window.__exportFinish(value),kind);
    const requests=()=>page.evaluate(()=>window.__exportRequests.map(entry=>({...entry})));
    const waitRequests=count=>page.waitForFunction(value=>window.__exportRequests.length>=value,count);
    const phaseNow=()=>page.evaluate(()=>{const node=document.querySelector(".export-flow");return node?node.dataset.phase:null;});
    const waitPhase=(phase,timeout=5000)=>page.waitForFunction(value=>{const node=document.querySelector(".export-flow");return Boolean(node)&&node.dataset.phase===value;},phase,{timeout});
    const phaseText=()=>page.evaluate(()=>document.querySelector(".export-flow-phase").textContent.trim());
    const metaText=()=>page.evaluate(()=>document.querySelector(".export-flow-meta").textContent.trim());
    const outcomeNow=()=>page.evaluate(()=>document.querySelector(".export-flow").dataset.outcome);
    const waitText=(text,timeout=5000)=>page.waitForFunction(value=>document.querySelector(".export-flow-phase").textContent.trim()===value,text,{timeout});
    const active=()=>page.evaluate(()=>{const node=document.activeElement;return node&&node!==document.body?`${node.tagName}|${node.dataset.exportAction||""}|${node.textContent.trim().slice(0,40)}`:"body";});
    const dockTexts=()=>page.evaluate(()=>[...document.querySelectorAll("#feedback-dock .feedback-item")].map(node=>node.textContent.trim()));
    const toastCount=()=>page.locator(".toast, .feedback-item.critical").count();
    const hashNow=()=>page.evaluate(()=>location.hash);
    // The hash and whether the history is on the sheet's entry (a stacked dialog tags the entry below with rtkSheetBase, which stays).
    const sheetState=()=>page.evaluate(()=>JSON.stringify([location.hash,Boolean(history.state&&history.state.rtkSheet)]));
    const sheetGone=()=>page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
    const closeQuestions=()=>page.evaluate(()=>window.__closeQuestions);
    const abortListeners=()=>page.evaluate(()=>window.__abortListeners);
    const openSheet=async lang=>{await projectExport(page);await sheet.waitFor();};
    // A fresh sheet on the project of the fixture; counters reset; export requests are steered by hand from now on.
    // clean: reload first, so the dock holds nothing of earlier scenarios (a message with the same key replaces the old one).
    const open=async (lang,clean=false)=>{
      if(clean)await setLanguage(page,lang);
      await go(page,"projects",".project-list");
      await go(page,"projects/p1",PROJECT_EXPORT);
      await page.evaluate(()=>{window.__exportManual=true;window.__exportRequests.length=0;window.__shareMode=null;window.__shareCalls.length=0;window.__canShareCalls.length=0;window.__closeQuestions=0;});
      await openSheet(lang);
      assert.strictEqual(await phaseNow(),"idle","a fresh sheet shows the idle flow");
    };
    const startRun=async count=>{await startButton.click();await waitRequests(count);};
    const toTransferring=async count=>{await startRun(count);await respond();await feed(P[0]);await waitPhase("transferring");};
    const complete=async()=>{await feed(P[1]);await feed(P[2]+P[3]);await finish("close");await waitPhase("ready");};
    const closeWays={
      button:lang=>sheet.getByRole("button",{name:dict(lang)["ui.why_close"],exact:true}).click(),
      escape:()=>page.keyboard.press("Escape"),
      back:()=>page.goBack(),
    };
    const downloadFile=async(selector="dialog.export-sheet [data-export=geojson-download]")=>{
      const [download]=await Promise.all([page.waitForEvent("download"),page.locator(selector).click()]);
      assert(download.suggestedFilename().endsWith(".geojson"),"the file name ends on .geojson: "+download.suggestedFilename());
      assert.strictEqual(fs.readFileSync(await download.path(),"utf8"),DOC,"the download holds the whole document");
    };
    // Live regions of the export area (Codex K8): the shared recordLiveRegions misses text node changes, so this one walks to the
    // nearest live region of every record itself.
    const recordExportPhaseTexts=()=>page.evaluate(()=>{
      window.__exportPhaseTexts=[];window.__exportMetaLive=0;
      const area=document.querySelector("dialog.export-sheet .export-flow"),live='[role="status"],[aria-live]';
      new MutationObserver(records=>{for(const record of records){
        const element=record.target.nodeType===1?record.target:record.target.parentElement,region=element&&element.closest(live);
        if(!region||!area.contains(region))continue;
        if(region.closest(".export-flow-meta")){window.__exportMetaLive++;continue;}
        const text=region.textContent,list=window.__exportPhaseTexts;
        if(text!==list[list.length-1])list.push(text);}}).observe(area,{childList:true,characterData:true,subtree:true});
    });
    // A real hide or show: document.hidden and visibilityState change and visibilitychange fires, as when the screen goes off or the tab is switched.
    const showPage=visible=>page.evaluate(value=>{
      Object.defineProperty(document,"hidden",{configurable:true,get:()=>value!=="visible"});
      Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>value});
      document.dispatchEvent(new Event("visibilitychange"));
    },visible?"visible":"hidden");
    const noPercent=async label=>assert(!/%/.test(await flow.innerText()),label+": no percentage anywhere in the flow");
    const stamp=text=>text.match(/(\d+):(\d\d)(?::(\d\d))?/);
    const seconds=text=>{const m=stamp(text);return m[3]?(+m[1])*3600+(+m[2])*60+(+m[3]):(+m[1])*60+(+m[2]);};

    // a b c n: delayed start, slow stream, success and download, live regions; German and English once each.
    const scenarioABC=async lang=>{
      const d=dict(lang),label=`abc ${lang}`;
      console.log("export: a b c n "+lang);
      await setLanguage(page,lang);await page.setViewportSize({width:360,height:800});
      await open(lang);
      await recordExportPhaseTexts();
      // a: no headers yet.
      await startButton.click();
      await waitPhase("preparing",300);
      assert.strictEqual(await phaseText(),d["ui.export_flow_preparing"],label+" a: preparing text");
      assert(new RegExp("^"+fill(d["export.elapsed"],{elapsed:"0:0\\d"})+"$").test(await metaText()),label+" a: meta "+await metaText());
      await noPercent(label+" a");
      await waitRequests(1);
      // b: headers and the first part.
      await respond();await feed(THREE[0]);
      await waitPhase("transferring");
      assert.strictEqual(await phaseText(),d["ui.export_flow_transferring"],label+" b: transferring text");
      await page.waitForFunction(expected=>document.querySelector(".export-flow-meta").textContent.includes(expected),Math.round(Buffer.byteLength(THREE[0])/1000)+" kB",{timeout:3000});
      const metaA=await metaText();
      await page.waitForTimeout(1200);
      const metaB=await metaText();
      await page.waitForTimeout(1200);
      const metaC=await metaText();
      assert(seconds(metaB)>seconds(metaA)&&seconds(metaC)>seconds(metaB),`${label} b: the elapsed time keeps counting (${metaA} | ${metaB} | ${metaC})`);
      await noPercent(label+" b");
      assert.strictEqual(await startButton.isDisabled(),true,label+" b: start is disabled during the run");
      assert.strictEqual(await startButton.getAttribute("aria-busy"),"true",label+" b: start is busy");
      await page.evaluate(()=>{const button=document.querySelector('[data-export-action="start"]');for(let i=0;i<3;i++){button.click();button.dispatchEvent(new MouseEvent("click",{bubbles:true}));}});
      await page.waitForTimeout(150);
      assert.strictEqual((await requests()).length,1,label+" b: three more clicks start no second request");
      // c: the rest, then the checked result.
      await feed(THREE[1]);await feed(THREE[2]);await finish("close");
      await waitPhase("ready");
      const readyText=fill(d["ui.export_flow_ready"],{size:sizeText(lang,DOC_BYTES)});
      assert.strictEqual(await phaseText(),readyText,label+" c: ready text with the size");
      assert.strictEqual(await outcomeNow(),"ready");
      assert.deepStrictEqual(await page.evaluate(()=>window.__exportPhaseTexts),[d["ui.export_flow_preparing"],d["ui.export_flow_transferring"],readyText],label+" n: the live region announced exactly three phase texts");
      assert.strictEqual(await page.evaluate(()=>window.__exportMetaLive),0,label+" n: the meta line is no live region");
      assert.strictEqual(await page.locator(".export-flow-meta[role], .export-flow-meta[aria-live]").count(),0,label+" n: meta carries no live attribute");
      assert(/^(Dauer|Took) /.test(await metaText()),label+" c: final meta line "+await metaText());
      assert.strictEqual(await requests().then(list=>list[0].aborted),false,label+" c: a finished transfer is not aborted");
      const buttons=await page.locator("dialog.export-sheet .export-flow-actions button").evaluateAll(nodes=>nodes.map(node=>[node.dataset.exportAction,node.textContent.trim()]));
      assert.deepStrictEqual(buttons,[["download",d["ui.export_download"]],["discard",d["ui.export_flow_discard"]]],label+" c: ready actions (no share without canShare)");
      assert.strictEqual(await active(),`BUTTON|download|${d["ui.export_download"]}`,label+" c: focus on the first ready action");
      if(lang==="en")assert.strictEqual(d["ui.export_download"],"Download file",label+" c: download wording");
      assert.strictEqual(await startButton.textContent(),d["ui.export_flow_retry"],label+" c: start offers a new export");
      const [download]=await Promise.all([page.waitForEvent("download"),page.locator("[data-export=geojson-download]").click()]);
      assert(download.suggestedFilename().endsWith(".geojson"),label+" c: file name");
      assert.strictEqual(fs.readFileSync(await download.path(),"utf8"),DOC,label+" c: file content equals the document");
      assert.strictEqual(await phaseText(),d["ui.export_flow_downloaded"],label+" c: downloaded text");
      // The wording says the file was handed over and leaves the saving to the browser (exact text of the dictionary, above).
      if(lang==="en")assert(!/\bfile (was |has been |is )?saved|saved successfully/i.test(await phaseText()),label+" c: no claim that the file was saved");
    };
    await scenarioABC("de");
    await scenarioABC("en");

    // 4.8 MB: the size the meta line and the result show.
    {
      console.log("export: size");
      const head='{"type":"FeatureCollection","pad":"',tail='","features":[]}',padding=4800000-head.length-tail.length;
      for(const lang of["de","en"]){
        await setLanguage(page,lang);await open(lang);
        await startRun(1);await respond();await feed(head);
        await page.evaluate(count=>window.__exportFeedPad(count),padding);
        await page.waitForFunction(()=>/\bMB\b/.test(document.querySelector(".export-flow-meta").textContent),null,{timeout:4000});
        const meta=await metaText();
        assert(meta.includes(lang==="de"?"4,8 MB":"4.8 MB"),`size ${lang}: meta shows 4.8 MB (${meta})`);
        await feed(tail);await finish("close");await waitPhase("ready");
        assert(await phaseText().then(text=>text.includes(lang==="de"?"4,8 MB":"4.8 MB")),`size ${lang}: result shows the size`);
      }
    }

    // d: share outcomes.
    {
      const lang="de",d=dict(lang);
      console.log("export: d share");
      await setLanguage(page,lang);await open(lang);
      await page.evaluate(()=>{window.__shareMode="resolve";});
      await startRun(1);await respond();await feed(P[0]);await complete();
      const share=page.locator("[data-export=geojson-share]");
      assert.strictEqual((await share.textContent()).trim(),d["ui.export_share"],"d: share wording");
      assert.strictEqual(await active(),`BUTTON|share|${d["ui.export_share"]}`,"d: focus on the share action when it exists");
      const asked=await page.evaluate(()=>window.__canShareCalls);
      assert.strictEqual(asked.length>=1&&asked.every(names=>names.length===1&&names[0].endsWith(".geojson")),true,"d: canShare asked with exactly the .geojson file "+JSON.stringify(asked));
      await share.click();
      await waitText(d["ui.export_flow_shared"]);
      const calls=await page.evaluate(()=>window.__shareCalls);
      assert.strictEqual(calls.length,1);assert(calls[0].files.length===1&&calls[0].files[0].name.endsWith(".geojson")&&calls[0].files[0].size===DOC_BYTES,"d: the real file was shared "+JSON.stringify(calls));
      await page.evaluate(()=>{window.__shareMode="abort";});
      await share.click();await waitText(d["ui.export_flow_share_cancelled"]);
      assert.strictEqual(await page.locator("[data-export=geojson-download]").count(),1,"d: download stays after a cancelled share");
      await page.evaluate(()=>{window.__shareMode="notallowed";});
      await share.click();await waitText(d["ui.export_flow_share_unavailable"]);
      assert.strictEqual(await page.locator("[data-export=geojson-download]").count(),1,"d: download stays after a refused share");
      // canShare false: no share button.
      await open(lang);
      await startRun(1);await respond();await feed(P[0]);await complete();
      assert.strictEqual(await page.locator("[data-export=geojson-share]").count(),0,"d: no share button without canShare");
      assert.strictEqual(await page.locator("[data-export=geojson-download]").count(),1);
      // English wording.
      await setLanguage(page,"en");await open("en");await page.evaluate(()=>{window.__shareMode="resolve";});
      await startRun(1);await respond();await feed(P[0]);await complete();
      assert.strictEqual((await page.locator("[data-export=geojson-share]").textContent()).trim(),"Share file","d: English share wording");
    }

    // e cancel, f incomplete, g lost, h refused.
    {
      const lang="de",d=dict(lang);
      await setLanguage(page,lang);
      console.log("export: e cancel");
      await open(lang);
      await toTransferring(1);
      await page.locator('[data-export-action="cancel"]').click();
      await waitText(d["ui.export_flow_cancelled"]);
      assert.strictEqual((await requests())[0].aborted,true,"e: the request was aborted");
      assert.strictEqual(await phaseNow(),"cancelled");
      assert.strictEqual(await page.locator("[data-export=geojson-download], [data-export=geojson-share]").count(),0,"e: no ready actions");
      assert.strictEqual(await startButton.isDisabled(),false,"e: start is free");
      assert.strictEqual((await startButton.textContent()).trim(),d["ui.export_flow_retry"]);
      await page.waitForFunction(()=>document.activeElement&&document.activeElement.dataset.exportAction==="start");
      await startRun(2);
      assert.strictEqual((await requests()).length,2,"e: a new start makes a second request");
      await waitPhase("preparing");
      console.log("export: f g h");
      await open(lang);
      await startRun(1);await respond();await feed(P[0]);await finish("close");
      await waitText(d["ui.export_flow_incomplete"]);
      assert.strictEqual(await page.locator("[data-export=geojson-download], [data-export=geojson-share]").count(),0,"f: nothing offered");
      assert.strictEqual(await startButton.isDisabled(),false,"f: start is free");
      await open(lang);
      await startRun(1);await respond();await feed(P[0]);await finish("error");
      await waitText(d["ui.export_flow_lost"]);
      assert.strictEqual(await startButton.isDisabled(),false,"g: start is free");
      assert.strictEqual(await page.locator("[data-export=geojson-download]").count(),0);
      await open(lang,true);
      const dockBefore=(await dockTexts()).length;
      await startRun(1);
      await respond({status:503,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}});
      await page.waitForFunction(()=>document.querySelector(".export-flow").dataset.outcome==="refused");
      assert((await phaseText()).startsWith("Export fehlgeschlagen:"),"h: refusal text "+await phaseText());
      assert.strictEqual((await dockTexts()).length,dockBefore,"h: no dock entry");
      assert.strictEqual(await toastCount(),0,"h: no error toast");
      assert.strictEqual(await startButton.isDisabled(),false,"h: start is free");
    }

    // i stalled, j alive, j2 real deadline, k hidden.
    {
      const lang="de",d=dict(lang);
      console.log("export: i stalled");
      await open(lang);
      await toTransferring(1);
      await shiftClock(31000);
      await waitText(fill(d["ui.export_flow_stalled"],{seconds:30}),1500);
      assert.strictEqual((await requests())[0].aborted,true,"i: request aborted");
      console.log("export: j alive");
      await open(lang);
      await startRun(1);await respond();
      for(const part of P){await shiftClock(25000);await feed(part);await page.waitForTimeout(150);assert.notStrictEqual(await outcomeNow(),"stalled","j: no stall while data arrives");}
      await finish("close");await waitPhase("ready");
      assert(seconds(await metaText())>=75,"j: the meta line shows at least 1:15 "+await metaText());
      console.log("export: j2 real deadline");
      await open(lang);
      const startedAt=Date.now();
      await startRun(1);await respond();
      for(const part of P){await feed(part);await page.waitForTimeout(3000);}
      await finish("close");await waitPhase("ready");
      assert(Date.now()-startedAt>9000,"j2: the run lasted longer than the 8 s API deadline");
      assert.strictEqual((await requests())[0].aborted,false,"j2: nothing aborted the request");
      console.log("export: k hidden");
      // E12 and device check 46.4: the page is hidden with the real event and nothing arrives meanwhile. The silence is no stall, the
      // app must neither abort the route (which would close the sheet and the export) nor render it again, and on return the stall
      // reference is reset to now (without the component's reset the next tick would find 40 s of silence).
      await open(lang);
      await toTransferring(1);
      const dockBeforeK=await dockTexts();
      await showPage(false);await shiftClock(40000);
      await page.waitForTimeout(2500);
      assert.strictEqual(await phaseNow(),"transferring","k: a hidden page does not stall");
      assert.strictEqual((await requests())[0].aborted,false,"k: hiding the page does not abort the export");
      assert(await page.locator("dialog.export-sheet").count(),"k: the sheet stays open while hidden");
      await showPage(true);
      await page.waitForTimeout(2500);
      assert.strictEqual(await phaseNow(),"transferring","k: returning to the foreground does not stall");
      assert.strictEqual((await requests())[0].aborted,false,"k: showing the page does not abort the export");
      assert(await page.locator("dialog.export-sheet").count(),"k: the sheet stays open after the return");
      // The project view's own map loop stopped while the page was hidden (its timer fired then); it resumes on return, once, at the normal pace.
      {
        const before=mockBoard.liveAnswered;
        const t0=Date.now();while(mockBoard.liveAnswered===before&&Date.now()-t0<3000)await page.waitForTimeout(50);
        assert(mockBoard.liveAnswered>before,"k: the map loop asks for the live state again after the return with the sheet open");
        const mark=mockBoard.liveAnswered;await page.waitForTimeout(6000);
        const rate=mockBoard.liveAnswered-mark;
        assert(rate>=2&&rate<=4,`k: the resumed map loop keeps its 2 s cadence without a second loop (${rate} answers in 6 s)`);
      }
      await feed(P[1]);await feed(P[2]+P[3]);await finish("close");await waitPhase("ready");
      await downloadFile();
      await page.keyboard.press("Escape");await sheetGone();
      {const afterClose=mockBoard.liveAnswered;await page.waitForTimeout(4500);assert(mockBoard.liveAnswered-afterClose>=1,"k: the map loop keeps polling after the sheet closed");}
      assert.deepStrictEqual((await dockTexts()).filter(text=>!dockBeforeK.includes(text)),[],"k: hide and show leave no dock entry");
      await page.evaluate(()=>{delete document.hidden;delete document.visibilityState;});
    }

    // l route, m keyboard.
    {
      const lang="de",d=dict(lang);
      console.log("export: l route");
      await open(lang,true);
      await toTransferring(1);
      const dockBefore=await dockTexts();
      await page.evaluate(()=>{location.hash="projects";});
      await page.waitForSelector("dialog.export-sheet",{state:"detached"});
      await page.waitForFunction(()=>window.__exportRequests[0].aborted);
      assert.strictEqual(await closeQuestions(),0,"l: no close question when the view is left");
      await sheetGone();
      // Late-action ruling (#24): the view is gone, so the result goes to the dock, once; nothing is shown as an error.
      const dockAfter=await dockTexts();
      assert.deepStrictEqual(dockAfter.filter(text=>!dockBefore.includes(text)).map(text=>text.includes(d["ui.export_flow_cancelled"])),[true],"l: one dock entry, the cancelled export "+JSON.stringify(dockAfter));
      assert.strictEqual(await toastCount(),0,"l: no critical entry");
      console.log("export: m keyboard");
      await open(lang);
      let tabs=0;
      while(!(await active()).startsWith("BUTTON|start|")&&tabs++<12)await page.keyboard.press("Tab");
      assert((await active()).startsWith("BUTTON|start|"),"m: Tab reaches the start button");
      await page.keyboard.press("Enter");
      await waitRequests(1);
      await respond();await feed(P[0]);await complete();
      assert.strictEqual(await active(),`BUTTON|download|${d["ui.export_download"]}`);
      const [download]=await Promise.all([page.waitForEvent("download"),page.keyboard.press("Enter")]);
      assert.strictEqual(fs.readFileSync(await download.path(),"utf8"),DOC,"m: Enter on the download starts it");
    }

    // o: closing the sheet during a run asks first.
    {
      const lang="de",d=dict(lang);
      const checkQuestion=async(label,lang2)=>{
        const t=dict(lang2);
        await question.waitFor();
        assert.strictEqual((await question.locator("h2").innerText()).trim(),t["ui.export_flow_close_title"],label+": title");
        assert.deepStrictEqual(await question.locator(".sheet-actions .btn").allInnerTexts(),[t["ui.export_flow_close_stay"],t["ui.export_flow_close_confirm"]],label+": buttons");
        assert.strictEqual(await page.evaluate(()=>document.activeElement.textContent.trim()),t["ui.export_flow_close_stay"],label+": focus on Keep exporting");
        assert.strictEqual(await sheet.count(),1,label+": the export sheet stays open");
        assert.strictEqual((await requests())[0].aborted,false,label+": not aborted");
        assert.strictEqual(await closeQuestions(),1,label+": exactly one question");
      };
      assert.strictEqual(d["ui.export_flow_close_stay"],"Bleiben");assert.strictEqual(d["ui.export_flow_close_confirm"],"Abbrechen");
      assert.strictEqual(dict("en")["ui.export_flow_close_stay"],"Keep exporting");assert.strictEqual(dict("en")["ui.export_flow_close_confirm"],"Cancel export");
      // (1) Keep exporting: nine combinations of the way to close and the way to answer, plus the button in preparing.
      for(const state of["transferring","preparing"])for(const way of Object.keys(closeWays))for(const answer of["stay","escape","back"]){
        if(state==="preparing"&&!(way==="button"&&answer==="stay"))continue;
        const label=`o stay ${state} ${way}/${answer}`;
        console.log("export: "+label);
        await open(lang);
        if(state==="transferring")await toTransferring(1);else{await startRun(1);await waitPhase("preparing");}
        const before=await sheetState(),focusBefore=await active();
        await closeWays[way](lang);
        await checkQuestion(label,lang);
        if(answer==="stay")await question.getByRole("button",{name:d["ui.export_flow_close_stay"],exact:true}).click();
        else if(answer==="escape")await page.keyboard.press("Escape");
        else await page.goBack();
        await page.waitForSelector(QUESTION,{state:"detached"});
        await page.waitForFunction(value=>JSON.stringify([location.hash,Boolean(history.state&&history.state.rtkSheet)])===value,before,{timeout:3000});
        assert.strictEqual(await sheet.count(),1,label+": sheet open after Keep exporting");
        const expected=way==="button"?`BUTTON||${d["ui.why_close"]}`:focusBefore;
        await page.waitForFunction(value=>{const node=document.activeElement,now=node&&node!==document.body?`${node.tagName}|${node.dataset.exportAction||""}|${node.textContent.trim().slice(0,40)}`:"body";return now===value;},expected,{timeout:3000});
        if(state==="preparing"){await respond();await feed(P[0]);await waitPhase("transferring");}
        assert.strictEqual(await phaseNow(),"transferring",label+": the run goes on");
        await complete();
        assert.strictEqual((await requests()).length,1,label+": still one request");
        assert.strictEqual((await requests())[0].aborted,false);
      }
      // (2) Cancel export: the sheet closes, the request ends, nothing is reported, the project stays.
      for(const way of Object.keys(closeWays)){
        const label=`o cancel ${way}`;
        console.log("export: "+label);
        await open(lang,true);
        await toTransferring(1);
        const dockBefore=await dockTexts();
        await closeWays[way](lang);
        await checkQuestion(label,lang);
        await question.getByRole("button",{name:d["ui.export_flow_close_confirm"],exact:true}).click();
        await sheetGone();
        await page.waitForFunction(()=>window.__exportRequests[0].aborted===true);
        assert.deepStrictEqual(await dockTexts(),dockBefore,label+": no dock entry");
        assert.strictEqual(await toastCount(),0,label+": no toast");
        assert.strictEqual(await hashNow(),"#projects/p1",label+": still on the project");
        await openSheet(lang);
        assert.strictEqual(await phaseNow(),"idle",label+": reopened sheet starts idle");
        await startRun(2);
        assert.strictEqual((await requests()).length,2,label+": a second start makes a new request");
      }
      // o3: the view changes under the question.
      console.log("export: o3 route under the question");
      await open(lang,true);
      await toTransferring(1);
      let dockBefore=await dockTexts();
      await closeWays.button(lang);
      await checkQuestion("o3",lang);
      await page.evaluate(()=>{location.hash="projects";});
      await page.waitForFunction(()=>window.__exportRequests[0].aborted===true);
      await page.waitForFunction(()=>!document.querySelector("#overlay-root dialog[open]")&&!document.querySelector("#overlay-root dialog"));
      await sheetGone();
      assert.strictEqual(await closeQuestions(),1,"o3: no second question");
      assert.deepStrictEqual((await dockTexts()).filter(text=>!dockBefore.includes(text)).map(text=>text.includes(d["ui.export_flow_cancelled"])),[true],"o3: the cancelled export is reported once, in the dock");
      assert.strictEqual(await toastCount(),0,"o3: no error entry");
      // o4: the run ends under the question.
      console.log("export: o4 run ends under the question");
      await open(lang);
      await toTransferring(1);
      await closeWays.button(lang);
      await checkQuestion("o4",lang);
      await complete();
      await page.waitForSelector(QUESTION,{state:"detached"});
      assert.strictEqual(await sheet.count(),1,"o4: the sheet stays open");
      assert.strictEqual(await phaseNow(),"ready");
      assert.strictEqual(await phaseText(),fill(d["ui.export_flow_ready"],{size:sizeText(lang,DOC_BYTES)}),"o4: the result is visible");
      assert.strictEqual((await requests())[0].aborted,false,"o4: not aborted");
      await downloadFile();
      // English wording of the question, once.
      await setLanguage(page,"en");await open("en");
      await toTransferring(1);
      await closeWays.button("en");
      await checkQuestion("o en","en");
      await question.getByRole("button",{name:"Keep exporting",exact:true}).click();
      await page.waitForSelector(QUESTION,{state:"detached"});
      await complete();
    }

    // o2: no question when nothing runs and no file waits.
    {
      const lang="de",d=dict(lang);
      await setLanguage(page,lang);
      const reach={
        idle:async()=>{},
        downloaded:async()=>{await startRun(1);await respond();await feed(P[0]);await complete();await downloadFile();},
        shared:async()=>{await page.evaluate(()=>{window.__shareMode="resolve";});await startRun(1);await respond();await feed(P[0]);await complete();
          await page.locator("dialog.export-sheet [data-export=geojson-share]").click();await waitText(d["ui.export_flow_shared"]);},
        cancelled:async()=>{await toTransferring(1);await page.locator('[data-export-action="cancel"]').click();await waitPhase("cancelled");},
        incomplete:async()=>{await startRun(1);await respond();await feed(P[0]);await finish("close");await waitPhase("failed");},
        lost:async()=>{await startRun(1);await respond();await feed(P[0]);await finish("error");await waitPhase("failed");},
      };
      for(const [state,drive] of Object.entries(reach))for(const way of Object.keys(closeWays)){
        console.log(`export: o2 ${state} ${way}`);
        await open(lang);
        await drive();
        const length=await page.evaluate(()=>history.length);
        await closeWays[way](lang);
        await sheetGone();
        assert.strictEqual(await closeQuestions(),0,`o2 ${state} ${way}: no question`);
        assert.strictEqual(await hashNow(),"#projects/p1",`o2 ${state} ${way}: still on the project`);
        assert.strictEqual(await page.evaluate(()=>history.length),length,`o2 ${state} ${way}: the history stands as without a hook`);
      }
    }

    // o5: a ready file that was not handed over asks first (ruling Q4); Keep file leaves sheet, file and history as they were.
    {
      const lang="de",d=dict(lang);
      await setLanguage(page,lang);
      const toReady=async(count=1)=>{await startRun(count);await respond();await feed(P[0]);await complete();};
      const keepButton=t=>question.getByRole("button",{name:t["ui.export_flow_close_ready_keep"],exact:true});
      const discardButton=t=>question.getByRole("button",{name:t["ui.export_flow_close_ready_confirm"],exact:true});
      const urlsReleased=async label=>{const urls=await page.evaluate(()=>window.__objectUrls);assert.strictEqual(urls.created,urls.revoked,label+": every object URL released "+JSON.stringify(urls));};
      const checkReadyQuestion=async(label,lang2,count)=>{
        const t=dict(lang2);
        await question.waitFor();
        assert.strictEqual(await question.getAttribute("data-question"),"ready",label+": the question for a ready file");
        assert.strictEqual((await question.locator("h2").textContent()).trim(),t["ui.export_flow_close_ready_title"],label+": title");
        assert.strictEqual((await question.locator("p").textContent()).trim(),t["ui.export_flow_close_ready_text"],label+": text");
        assert.deepStrictEqual(await question.locator(".sheet-actions .btn").allInnerTexts(),[t["ui.export_flow_close_ready_keep"],t["ui.export_flow_close_ready_confirm"]],label+": buttons");
        assert.strictEqual(await page.evaluate(()=>document.activeElement.textContent.trim()),t["ui.export_flow_close_ready_keep"],label+": focus on Keep file");
        assert.strictEqual(await sheet.count(),1,label+": the export sheet stays open");
        assert.strictEqual(await closeQuestions(),count,label+": question count");
      };
      const kept=async(label,before)=>{
        await page.waitForSelector(QUESTION,{state:"detached"});
        await page.waitForFunction(value=>JSON.stringify([location.hash,Boolean(history.state&&history.state.rtkSheet)])===value,before,{timeout:3000});
        assert.strictEqual(await sheet.count(),1,label+": sheet open after Keep file");
        assert.strictEqual(await phaseNow(),"ready",label+": the file stays ready");
        assert.strictEqual(await page.locator("dialog.export-sheet [data-export=geojson-download]").count(),1,label+": download still offered");
        assert.strictEqual(await sheetState(),before,label+": history as before");
      };
      // Every way to close: Keep file, then the same way again and Discard file.
      for(const way of Object.keys(closeWays)){
        const label=`o5 ${way}`;
        console.log("export: "+label);
        await open(lang);
        await toReady();
        const before=await sheetState(),dockBefore=await dockTexts();
        await closeWays[way](lang);
        await checkReadyQuestion(label+" first",lang,1);
        await keepButton(d).click();
        await kept(label,before);
        await closeWays[way](lang);
        await checkReadyQuestion(label+" second",lang,2);
        await discardButton(d).click();
        await sheetGone();
        assert.strictEqual(await hashNow(),"#projects/p1",label+": still on the project");
        assert.strictEqual(await closeQuestions(),2,label+": two questions");
        await urlsReleased(label);
        assert.deepStrictEqual((await dockTexts()).filter(text=>!dockBefore.includes(text)),[],label+": no dock entry");
        await openSheet(lang);
        assert.strictEqual(await phaseNow(),"idle",label+": reopened sheet starts idle");
      }
      // Escape and Back on the question answer Keep file.
      for(const answer of["escape","back"]){
        const label=`o5 answer ${answer}`;
        console.log("export: "+label);
        await open(lang);
        await toReady();
        const before=await sheetState();
        await closeWays.button(lang);
        await checkReadyQuestion(label,lang,1);
        if(answer==="escape")await page.keyboard.press("Escape");else await page.goBack();
        await kept(label,before);
      }
      // A cancelled or refused share is no hand-over.
      for(const [mode,outcome] of[["abort","ui.export_flow_share_cancelled"],["notallowed","ui.export_flow_share_unavailable"]]){
        const label=`o5 share ${mode}`;
        console.log("export: "+label);
        await open(lang);
        await page.evaluate(value=>{window.__shareMode=value;},mode);
        await toReady();
        await page.locator("dialog.export-sheet [data-export=geojson-share]").click();await waitText(d[outcome]);
        const before=await sheetState();
        await closeWays.button(lang);
        await checkReadyQuestion(label,lang,1);
        await keepButton(d).click();
        await kept(label,before);
      }
      // Export again after a download: the new file is not handed over.
      {
        const label="o5 export again";
        console.log("export: "+label);
        await open(lang);
        await toReady();
        await downloadFile();
        await toReady(2);
        await closeWays.button(lang);
        await checkReadyQuestion(label,lang,1);
        await discardButton(d).click();
        await sheetGone();
        await urlsReleased(label);
      }
      // Leaving the view from ready never asks (E13): the file goes quietly.
      {
        const label="o5 route";
        console.log("export: "+label);
        await open(lang,true);
        await toReady();
        const dockBefore=await dockTexts();
        await page.evaluate(()=>{location.hash="projects";});
        await page.waitForSelector("dialog.export-sheet",{state:"detached"});
        await sheetGone();
        assert.strictEqual(await closeQuestions(),0,label+": no question");
        assert.deepStrictEqual((await dockTexts()).filter(text=>!dockBefore.includes(text)),[],label+": no dock entry");
        await urlsReleased(label);
      }
      // English wording, once.
      {
        const label="o5 en";
        console.log("export: "+label);
        await setLanguage(page,"en");await open("en");
        await toReady();
        const before=await sheetState();
        await closeWays.button("en");
        await checkReadyQuestion(label,"en",1);
        assert.strictEqual((await question.locator("h2").textContent()).trim(),"Discard the file?",label+": title");
        assert.deepStrictEqual(await question.locator(".sheet-actions .btn").allInnerTexts(),["Keep file","Discard file"],label+": buttons");
        await question.getByRole("button",{name:"Keep file",exact:true}).click();
        await kept(label,before);
      }
    }

    // q: three runs in one sheet, then leave; objects and listeners are released.
    {
      const lang="de",d=dict(lang);
      console.log("export: q repeat and leave");
      await setLanguage(page,lang);
      await page.evaluate(()=>{window.__exportManual=true;});
      await go(page,"projects",".project-list");
      await go(page,"projects/p1",PROJECT_EXPORT);
      await page.evaluate(()=>{window.__exportManual=true;window.__exportRequests.length=0;});
      const listenersBefore=await abortListeners();
      await openSheet(lang);
      assert.strictEqual(await abortListeners(),listenersBefore,"q: opening the sheet adds no listener of the component");
      await startRun(1);await respond();await feed(P[0]);
      await waitPhase("transferring");
      assert.strictEqual(await abortListeners(),listenersBefore+2,"q: during a run the disposer and the forwarding are registered");
      await complete();
      assert.strictEqual(await abortListeners(),listenersBefore+1,"q: after run 1 only the disposer is left");
      await downloadFile();
      await startButton.click();await waitRequests(2);await respond();await feed(P[0]);await complete();
      assert.strictEqual(await abortListeners(),listenersBefore+1,"q: after run 2");
      await downloadFile();
      await page.locator('[data-export-action="discard"]').click();
      await waitPhase("idle");
      await startButton.click();await waitRequests(3);await respond();await feed(P[0]);await complete();
      assert.strictEqual(await abortListeners(),listenersBefore+1,"q: after run 3");
      await downloadFile();
      // A question opened and answered with Keep exporting leaves no listener either.
      await startButton.click();await waitRequests(4);await respond();await feed(P[0]);await waitPhase("transferring");
      await closeWays.button(lang);await question.waitFor();
      assert.strictEqual(await abortListeners(),listenersBefore+3,"q: the open question holds one more listener");
      await question.getByRole("button",{name:d["ui.export_flow_close_stay"],exact:true}).click();
      await page.waitForSelector(QUESTION,{state:"detached"});
      assert.strictEqual(await abortListeners(),listenersBefore+2,"q: the answered question holds none");
      await complete();
      assert.strictEqual(await abortListeners(),listenersBefore+1,"q: after run 4");
      // The file of run 4 was not handed over: closing asks (ruling Q4); Discard file closes the sheet.
      await closeWays.button(lang);await question.waitFor();
      assert.strictEqual(await question.getAttribute("data-question"),"ready","q: the question for the unhanded file");
      assert.strictEqual(await abortListeners(),listenersBefore+2,"q: the open ready question holds one more listener");
      await question.getByRole("button",{name:d["ui.export_flow_close_ready_confirm"],exact:true}).click();
      await sheetGone();
      assert.strictEqual(await closeQuestions(),2,"q: the question during run 4 and the one for the unhanded file");
      assert.strictEqual(await abortListeners(),listenersBefore,"q: closing the sheet releases the disposer");
      let urls=await page.evaluate(()=>window.__objectUrls);
      assert.deepStrictEqual(urls,{created:3,revoked:3},"q: every file object URL was released (3 downloads)");
      // Leave from ready by navigation.
      await openSheet(lang);
      await startRun(5);await respond();await feed(P[0]);await complete();
      await downloadFile();
      urls=await page.evaluate(()=>window.__objectUrls);
      assert.strictEqual(urls.created-urls.revoked,1,"q: one live URL in ready");
      await page.evaluate(()=>{location.hash="projects";});
      await page.waitForSelector("dialog.export-sheet",{state:"detached"});
      urls=await page.evaluate(()=>window.__objectUrls);
      assert.strictEqual(urls.created,urls.revoked,"q: navigation releases the URL");
      assert.strictEqual(await abortListeners(),listenersBefore,"q: navigation leaves no listener");
    }

    // p: layout in both languages from 320 to 1280 px, in transferring, ready and with the question.
    for(const lang of["de","en"]){
      await setLanguage(page,lang);
      for(const width of[320,360,390,480,1280]){
        const label=`p ${lang} ${width}`;
        console.log("export: "+label);
        await page.setViewportSize({width,height:width===1280?900:780});
        await open(lang);
        const audit=async (what,selector)=>{
          const found=await page.evaluate(selector=>{
            const frame=document.querySelector("dialog.export-sheet").getBoundingClientRect(),problems=[];
            const inView=rect=>rect.left>=-1&&rect.right<=innerWidth+1&&rect.top>=-1&&rect.bottom<=innerHeight+1;
            for(const node of document.querySelectorAll(selector)){node.scrollIntoView({block:"nearest"});const rect=node.getBoundingClientRect();
              if(rect.width<48||rect.height<48)problems.push(`${node.textContent.trim()} ${Math.round(rect.width)}x${Math.round(rect.height)}`);
              if(!inView(rect))problems.push(`${node.textContent.trim()} outside the viewport`);
              if(selector.startsWith(".export-flow")&&(rect.top<frame.top-1||rect.bottom>frame.bottom+1))problems.push(`${node.textContent.trim()} outside the sheet`);}
            const phase=document.querySelector(".export-flow-phase");
            return{problems,scroll:document.documentElement.scrollWidth<=innerWidth,phase:!phase||phase.scrollWidth<=phase.clientWidth+1,count:document.querySelectorAll(selector).length};
          },selector);
          assert(found.count>0,`${label} ${what}: buttons found`);
          assert(found.scroll,`${label} ${what}: no sideways page scroll`);
          assert(found.phase,`${label} ${what}: the phase text is not cut off`);
          assert.deepStrictEqual(found.problems,[],`${label} ${what}: buttons`);
        };
        await toTransferring(1);
        await audit("transferring",".export-flow .btn");
        await assertSheetLayout(page,label+" transferring");
        await closeWays.button(lang);await question.waitFor();
        const spill=()=>page.evaluate(()=>{const dialog=document.querySelector("dialog.export-close-question");return[...dialog.querySelectorAll("*")].filter(node=>node.clientWidth>0&&node.scrollWidth>node.clientWidth+1).map(node=>node.tagName);});
        await audit("question","dialog.export-close-question .btn");
        assert.deepStrictEqual(await spill(),[],label+" question: nothing spills sideways");
        await question.getByRole("button",{name:dict(lang)["ui.export_flow_close_stay"],exact:true}).click();
        await page.waitForSelector(QUESTION,{state:"detached"});
        await complete();
        await audit("ready",".export-flow .btn");
        await assertSheetLayout(page,label+" ready");
        await closeWays.button(lang);await question.waitFor();
        assert.strictEqual(await question.getAttribute("data-question"),"ready",label+": the ready question");
        await audit("ready question","dialog.export-close-question .btn");
        assert.deepStrictEqual(await spill(),[],label+" ready question: nothing spills sideways");
        await question.getByRole("button",{name:dict(lang)["ui.export_flow_close_ready_keep"],exact:true}).click();
        await page.waitForSelector(QUESTION,{state:"detached"});
      }
    }
    await page.setViewportSize({width:360,height:800});
    assert.deepStrictEqual(errors,[],"page errors");
    await browser.close();
    console.log("export-browser=ok");return;
  }
  if(process.argv.includes("--mobile-layout-only")){
    const i18nModule=require(root+"/i18n.js"),de=i18nModule.v2de,shots=process.env.RTK_SCREENSHOT_DIR;
    if(shots)fs.mkdirSync(shots,{recursive:true});
    const sizes=[...MOBILE_WIDTHS.map(width=>({width,height:780})),...LANDSCAPE,{width:1280,height:900}];
    const sizeLabel=size=>`${size.width}x${size.height}`;
    // The detector must fail on clipped content before its verdicts mean anything.
    await page.setViewportSize({width:320,height:780});
    // Plan #116 E1: the library's toolbar became the head with tabs and search.
    await go(page,"projects",".project-library-head");
    await assertDetectorCatchesClipping(page,".project-library-head","detector projects 320");
    for(const size of[{width:320,height:780},{width:1280,height:900}]){
      await page.setViewportSize(size);
      await go(page,"projects/p1",".map-panel");
      await assertDetectorCatchesClipping(page,".map-panel","detector panel "+sizeLabel(size));
    }
    // #43/#91: a long project name keeps a readable card next to its menu button.
    tracking.projects[1].name="Empty project with a fairly long name for wrapping checks";
    // #43: archived projects are cards with the information above their own actions.
    tracking.archives=mobileArchives;
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      for(const size of sizes){
        const label=`${lang} ${sizeLabel(size)}`;
        await page.setViewportSize(size);
        await go(page,"projects",".project-list");
        await page.waitForSelector(".project-library-tabs a:last-child");
        assertLayout(await layoutAudit(page),"projects "+label);
        assert.strictEqual(await page.locator(".archive-library").count(),0,"projects "+label+": the archive cards live on #archive");
        await assertLibraryEntry(page,i18nModule,lang,"projects "+label);
        await assertLibraryDataManagement(page,i18nModule,de,lang,"projects "+label);
        await assertProjectCardMenus(page,"project menus "+label,i18nModule.dictionaries[lang]["ui.project_menu"]);
        await assertArchiveRoute(page,i18nModule,lang,size,"archives "+label);
        await go(page,"archive",".archive-library");
        // The download lives in the archive sheet (plan #116 E4).
        if(lang==="de"){await page.locator(".archive-card").first().locator(".kit-list-row-main").click();assert.strictEqual(await page.locator('dialog.archive-sheet[open] a[data-archive-action="download"]').innerText(),de["Download"],"archives "+label+" download text");
          await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});}
        if(shots&&size.width===320&&size.height===780)await page.locator(".archive-library").screenshot({path:`${shots}/archive-${lang}-320.png`});
      }
    }
    // #24-UI E10: the header sign-out button fits next to title and pill at every size and in both languages.
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      for(const size of sizes){
        await page.setViewportSize(size);
        await go(page,"device/display",".settings-layout");
        await assertShellSignOut(page,`display ${lang} ${sizeLabel(size)}`);
        await go(page,"projects",".project-list");
        await assertShellSignOut(page,`projects ${lang} ${sizeLabel(size)}`);
      }
    }
    // High contrast: 2 px frames must not push the 320 px layout over the edge.
    await page.evaluate(()=>{localStorage.setItem("rtk-theme","high-contrast");location.hash="status";});
    await page.reload();
    await page.waitForSelector(".readiness-hero");
    await page.setViewportSize({width:320,height:780});
    await go(page,"projects",".project-list");
    await page.waitForSelector(".project-library-tabs a:last-child");
    assertLayout(await layoutAudit(page),"projects high contrast de 320");
    // Plan #116 E1: the selected tab is told by aria-selected (kit tab), the archive entry by its label and count.
    assert.strictEqual(await page.locator(".project-library-tabs a:first-child").getAttribute("aria-selected"),"true","high contrast: Current is the selected tab");
    await assertLibraryEntry(page,i18nModule,"de","archive entry high contrast de 320");
    await go(page,"archive",".archive-library");
    assertLayout(await layoutAudit(page),"archive high contrast de 320");
    await assertArchiveCards(page,"archives high contrast de 320");
    assert.notStrictEqual(await page.locator(".archive-card .kit-list-row").first().evaluate(row=>getComputedStyle(row).borderTopStyle),"none","archive row high-contrast frame");
    await page.evaluate(()=>localStorage.removeItem("rtk-theme"));
    // #64: the zero-count Archive tab remains visible and its own view explains the empty state.
    tracking.archives=[];
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      for(const size of[{width:320,height:780},{width:1280,height:900}]){
        await page.setViewportSize(size);
        await go(page,"projects",".project-list");
        await assertLibraryEntry(page,i18nModule,lang,`no archives ${lang} ${sizeLabel(size)}: explicit zero-count tab`,0);
        await go(page,"archive",".project-library-empty");
        assert.strictEqual(await page.locator("#app-main .project-library-empty p").innerText(),i18nModule.dictionaries[lang]["ui.archive_empty"],`no archives ${lang} ${sizeLabel(size)}: empty state`);
        assert.strictEqual(await page.locator(".archive-library .archive-card").count(),0);
        assert.strictEqual(await page.locator(".project-library-tabs a:first-child").count(),1,`no archives ${lang} ${sizeLabel(size)}: way back`);
        assertLayout(await layoutAudit(page),`no archives ${lang} ${sizeLabel(size)}`);
      }
    }
    tracking.archives=mobileArchives;
    // #44: project view without sideways overflow, long names wrap (lines, points, the project itself).
    tracking.projects.push(largeProject);
    tracking.projects[0].name=LONG_UNBROKEN;
    mockBoard.mapLineName=LONG_UNBROKEN;
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      for(const size of sizes){
        const label=`${lang} ${sizeLabel(size)}`;
        await page.setViewportSize(size);
        await go(page,"projects",".project-list");
        assertLayout(await layoutAudit(page),"projects with long names "+label);
        for(const id of["p1","p2","p3"])await assertProjectView(page,id,`project ${id} ${label}`);
        await go(page,"projects/p1",".map-workspace");
        await assertMapMenu(page,`map menu ${label}`);
        // #117 unit 2: below 900 px the project map is 260 px high (legend and image credit below it).
        if(size.width<900){const mapHeight=await page.locator(".map-canvas > .survey-map").evaluate(node=>node.getBoundingClientRect().height);assert(Math.abs(mapHeight-260)<=1,`map height ${label}: ${mapHeight} px`);}
        if(shots&&size.width===320&&size.height===780){
          await go(page,"projects/p3",".map-workspace");
          await page.screenshot({path:`${shots}/project-p3-${lang}-320.png`,fullPage:true});
        }
        await go(page,"projects/p1",".map-workspace");
        await assertDetailsOpen(page,LONG_UNBROKEN,null,`project p1 ${label}`);
        await go(page,"projects/p3",".map-workspace");
        await assertDetailsOpen(page,LONG_UNBROKEN,"lb0",`project p3 ${label}`);
        if(size.width===320||size.width===640||size.width===844){
          await go(page,"projects/p1",".map-workspace");
          await assertMapPanStaysInside(page,`map p1 ${label}`);
        }
      }
    }
    await browser.close();
    console.log("mobile-layout-browser=ok");return;
  }
  if(process.argv.includes("--frame-assignment-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const i18n=require(root+"/i18n.js"),dictionaries=i18n.dictionaries,v2de=i18n.v2de;
    frameMock.on=true;
    const sizes=[...MOBILE_WIDTHS,1280].map(width=>({width,height:width===1280?900:780}));
    // #139 (unit 1 of #117): the project page shows one frame block; the library keeps the frame notice.
    const block=page.locator(".frame-notice-slot [data-frame-block]"),notice=page.locator('[data-notice="frames"]:visible'),row=page.locator('[data-frame-block="assigned"]'),assignButton=page.locator('[data-action="assign-frame"]'),
      sheet=page.locator("dialog[open]"),failure=page.locator(".feedback-dock .feedback-item.critical");
    const box=async locator=>locator.evaluate(node=>{const r=node.getBoundingClientRect();return{width:r.width,height:r.height};});
    const assertTouchSize=async(locator,label)=>{const size=await box(locator);assert(size.width>=48&&size.height>=48,`${label}: ${size.width}x${size.height}`);};
    const openSheet=async()=>{await assignButton.click();await sheet.waitFor();};
    const submitSheet=()=>page.locator("dialog[open] button[type=submit]").click();
    const expectKind=async(kind,label)=>{await page.waitForSelector(`.frame-notice-slot [data-frame-block="${kind}"]`);assert.strictEqual(await block.count(),1,label+": one frame block");};
    const expectNotice=async(kind,label)=>{await page.waitForSelector(`[data-notice="frames"][data-kind="${kind}"]`);assert.strictEqual(await notice.count(),1,label+": one frame notice");};
    const expectNoRow=async label=>{await row.waitFor({state:"detached"});assert.strictEqual(await row.count(),0,label+": no assignment row");};
    const revokeViaButton=async(label)=>{
      const before=frameMock.posts.length;
      await page.locator('[data-action="revoke-frame"]').click();await sheet.waitFor();
      await submitSheet();await page.waitForSelector("dialog[open]",{state:"detached"});
      // The dialog closes before the request leaves: wait for the POST itself.
      for(let waited=0;frameMock.posts.length===before&&waited<5000;waited+=50)await page.waitForTimeout(50);
      assert.deepStrictEqual(frameMock.posts.slice(before),[{action:"revoke_reference_frame",project_id:"p1",assignment_token:FRAME_ASSIGNMENT_TOKEN}],label+": revoke body");
    };
    for(const lang of["en","de"]){
      const dictionary=dictionaries[lang],number=value=>value.toLocaleString(lang==="de"?"de-DE":"en-US"),unknownText=dictionary["frame.unknown_points"].replace("{count}",number(3531)),
        translate=text=>lang==="de"&&v2de[text]?v2de[text]:text;
      assert(dictionary["frame.unknown_points"],lang+": frame.unknown_points exists");
      await setLanguage(page,lang);
      for(const size of sizes){
        const label=`${lang} ${size.width}`;
        frameReset();
        await page.setViewportSize(size);
        // 1. The unknown-frame notice with the assign button. The live feed carries a revision from the start (as the device's
        // does), so the block has a baseline before step 6 raises it.
        live.revision=live.revision||1;
        await go(page,"projects/p1",".map-workspace");
        await expectKind("unknown",label+" step 1");
        assert.strictEqual((await block.locator("p").innerText()).trim(),unknownText,label+": block text");
        assert.strictEqual(/\d/.test(await assignButton.innerText()),false,label+": no number on the assign button before a check");
        await assertTouchSize(assignButton,label+" assign button");
        assertLayout(await layoutAudit(page),label+" step 1");
        // 2. The dialog: pre-checked description, required frame, exact request body.
        await openSheet();
        const description=await page.locator("dialog[open] .kit-sheet-content > p").innerText();
        for(const part of["3397","134",mockBoard.mapLineName])assert(description.includes(part),`${label}: description lacks ${part}: ${description}`);
        await assertSheetLayout(page,label+" step 2 dialog");
        await page.locator("dialog[open] input[name=reference_frame]").fill("");
        await submitSheet();
        assert.strictEqual(await sheet.count(),1,label+": a missing frame keeps the dialog open");
        assert(await page.locator("dialog[open] input[name=reference_frame]").evaluate(input=>input.validity.valueMissing),label+": the frame is required");
        assert.strictEqual(frameMock.posts.filter(body=>body.action==="assign_reference_frame").length,0,label+": nothing assigned yet");
        await page.locator("dialog[open] input[name=reference_frame]").fill(FRAME_NAME);
        await submitSheet();
        await page.waitForSelector("dialog[open]",{state:"detached"});
        // 3. The assigned block (the dialog closes before the request leaves, so the body is read once the block is there).
        await expectKind("assigned",label+" step 3");
        assert.deepStrictEqual(frameMock.posts.filter(body=>body.action==="assign_reference_frame"),
          [{action:"assign_reference_frame",project_id:"p1",reference_frame:FRAME_NAME,reference_frame_epoch:"",expected_count:3397,scope_token:FRAME_TOKEN}],label+": assign body");
        const rowText=await row.innerText();
        assert(rowText.includes(FRAME_NAME)&&rowText.includes(number(3397))&&rowText.includes(dictionary["frame.still_unknown"].replace("{count}",number(134))),`${label}: block "${rowText}"`);
        assert.strictEqual(await assignButton.count(),0,label+": the stored assignment is never offered again");
        await assertTouchSize(page.locator('[data-action="revoke-frame"]'),label+" revoke button");
        await assertTouchSize(page.locator('[data-action="change-frame"]'),label+" change button");
        assertLayout(await layoutAudit(page),label+" step 3");
        // 4. Undo: confirmed, exact body, unknown again and no row.
        await revokeViaButton(label+" step 4");
        await expectKind("unknown",label+" step 4");
        await expectNoRow(label+" step 4");
        assertLayout(await layoutAudit(page),label+" step 4");
        // 5. A 409 leaves the project as it was, shows the message in the chosen language and the next preview is the new one.
        frameMock.conflictNext=true;
        await openSheet();
        await page.locator("dialog[open] input[name=reference_frame]").fill(FRAME_NAME);
        await submitSheet();
        await failure.waitFor();
        // Since #21c an action failure is a critical entry of the feedback dock, not a toast.
        assert.strictEqual(await failure.locator(".feedback-text").innerText(),"Project: "+translate("The points of this project changed during the check; review the assignment again."),label+": conflict message names the project (#139)");
        assert.strictEqual(await sheet.count(),0,label+": dialog closed after the conflict");
        await expectKind("unknown",label+" step 5");
        assert.strictEqual(await row.count(),0,label+": the conflict changed nothing");
        await failure.locator("[data-feedback-dismiss]").click();
        await openSheet();
        assert((await page.locator("dialog[open] .kit-sheet-content > p").innerText()).includes("3398"),label+": reopened dialog shows the new preview");
        await page.locator("dialog[open] .sheet-actions .btn").first().click();
        await page.waitForSelector("dialog[open]",{state:"detached"});
        // 6. Another client (B6): an assignment made elsewhere, a smaller count, then none. Since R-104 a rising live revision
        // only triggers a throttled read of /api/tracking; the block shows what that read says.
        const changed=assignment=>{frameSetProject(assignment);frameSetLive(assignment);live.revision=(live.revision||1)+1;};
        const external=count=>changed(frameSummary(count,{reference_frame:FRAME_NAME,reference_frame_epoch:""}));
        external(3397);
        await row.waitFor();
        assert((await row.innerText()).includes(number(3397)),label+": live assignment shows without a reload");
        external(3396);
        await page.waitForFunction(([now,before])=>{const node=document.querySelector('[data-frame-block="assigned"]');return node&&node.innerText.includes(now)&&!node.innerText.includes(before);},[number(3396),number(3397)]);
        changed(null);
        await expectNoRow(label+" step 6");
        await expectKind("unknown",label+" step 6");
        assertLayout(await layoutAudit(page),label+" step 6");
        // 7. The library shows the notice without a button.
        await go(page,"projects",".project-list");
        await expectNotice("unknown",label+" step 7");
        assert.strictEqual(await assignButton.count(),0,label+": no assign button in the library");
        assert.strictEqual(await row.count(),0,label+": no assignment row in the library");
        assertLayout(await layoutAudit(page),label+" step 7");
      }
    }
    // 8. The shown project p1 is not the active one: the summary is fetched through /api/tracking, throttled to one fetch per 10 s.
    // Real waiting: the throttle and the observation window are wall-clock; page.clock would not move the page's own timers coherently here.
    await setLanguage(page,"en");
    await page.setViewportSize({width:390,height:780});
    frameReset();frameSetOtherActive();
    await go(page,"projects/p1",".map-workspace");
    await expectKind("unknown","other-active step 8");
    assert.strictEqual(await row.count(),0,"other-active: no row yet");
    const started=Date.now(),elapsed=()=>Date.now()-started,WITHIN_MS=12000;
    frameMock.trackingGets=0;
    frameSetProject(frameSummary(3397,{reference_frame:FRAME_NAME,reference_frame_epoch:""}));
    await row.waitFor({timeout:WITHIN_MS});
    assert((await row.innerText()).includes("3,397"),"other-active: block shows the count");
    assert(elapsed()<=WITHIN_MS,"other-active: row appeared within 12 s, took "+elapsed());
    assert.strictEqual(await page.locator('[data-action="change-frame"]').count(),1,"other-active: the change action is shown for the displayed project");
    frameSetProject(null);
    await row.waitFor({state:"detached",timeout:WITHIN_MS+2000});
    await expectKind("unknown","other-active step 8 after null");
    assertLayout(await layoutAudit(page),"other-active");
    await page.waitForTimeout(Math.max(0,30000-elapsed()));
    assert(frameMock.trackingGets>=1&&frameMock.trackingGets<=4,"other-active: /api/tracking fetches in 30 s: "+frameMock.trackingGets);
    frameSetProject(frameSummary(3397,{reference_frame:FRAME_NAME,reference_frame_epoch:""}));
    await row.waitFor({timeout:WITHIN_MS+2000});
    await revokeViaButton("other-active");
    await expectKind("unknown","other-active after revoke");
    await expectNoRow("other-active after revoke");
    assert.deepStrictEqual(errors,[]);
    await browser.close();
    console.log("frame-assignment-browser=ok");return;
  }
  if(process.argv.includes("--status-gate-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const dictionaries=require(root+"/i18n.js").dictionaries,en=dictionaries.en,de=dictionaries.de;
    const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
    const snapshot=structuredClone(live),savedLimits=live.current_quality.limits;
    const baseFix={qual:1,fix_status_text:"GPS_FIX",sats:7,hdop:2.25,lat:50,lon:8,alt:100,correction_age_sec:12,fix_seq:3,stale:false,
      receiver_accuracy:{horizontal_sigma_m:0.0512,altitude_sigma_m:0.0834}};
    const baseRtcm={mount:"TEST",last_msg_age_sec:0.2,arrival_age_sec:0.2,epoch_age_sec:1,epoch_source:"GPS",stale:false};
    const gateLimits={fix_quality:"RTK_FIXED",min_satellites:10,max_hdop:1.5,max_correction_age_sec:5,max_gst_horizontal_sigma_m:0.035,
      max_gst_vertical_sigma_m:0.04,max_horizontal_spread_m:0.03};
    const rowOf={rtk_fixed_required:"fix",required_fix_not_met:"fix",not_all_samples_rtk_fixed:"fix",corrections_too_old:"corrections",
      gst_horizontal_error_too_high:"accuracy",gst_vertical_error_too_high:"accuracy",horizontal_spread_too_high:"accuracy",
      too_few_satellites:"satellites",hdop_too_high:"satellites",gst_required:"gst",not_all_samples_have_gst:"gst",
      no_position:"position",altitude_required:"position"};
    const params={rtk_fixed_required:{fix:"GPS FIX"},required_fix_not_met:{fix:"GPS FIX",required:"RTK FIXED"},too_few_satellites:{count:"7",limit:"10"},
      hdop_too_high:{value:"2.25",limit:"1.50"},corrections_too_old:{age:"12.0",limit:"5.0"},gst_required:{attempt:"3"},
      gst_horizontal_error_too_high:{value:"0.051",limit:"0.035"},gst_vertical_error_too_high:{value:"0.083",limit:"0.040"}};
    const expectedText=code=>fill(en["gate."+code],params[code]||{});
    const setGate=(reasons,fixPatch={},extra={})=>{
      live.current_fix={...baseFix,...fixPatch};live.current_quality.accepted=reasons.length===0;setVerdict(reasons);
      Object.assign(live,{gnss_accuracy:{state:"requested",attempts:3},rtcm:{...baseRtcm},network:{ntrip_state:"streaming"}},extra);
    };
    const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));await page.waitForTimeout(300);};
    const subtitle=()=>page.locator(".field-reason").innerText();
    const waitSubtitle=text=>page.waitForFunction(expected=>document.querySelector(".field-reason").textContent===expected,text);
    const waitHero=cls=>page.waitForFunction(expected=>document.querySelector(".readiness-hero").classList.contains(expected),cls);
    const heroHas=cls=>page.locator(".readiness-hero").evaluate((node,expected)=>node.classList.contains(expected),cls);
    const failing=()=>page.locator(".condition.fail").evaluateAll(nodes=>nodes.map(node=>node.dataset.gate));
    const gate=id=>page.locator(`.condition[data-gate="${id}"]`);
    // Worst case measured for the German hero: 373 px (320 px wide, recording, longest action sentence). The bound is
    // specific to Chromium and its fonts: a regression guard against unnoticed growth, not a compactness goal.
    // #21b: with the data age line (margin-bottom:0 on .field-age) the worst case measures about 393 px (320 px, recording, DE), within the E17 cap of 400 px.
    const HERO_HEIGHT_BOUND=400;
    try{
      await page.evaluate(()=>{localStorage.setItem("rtk-language","en");});
      live.current_quality.limits=gateLimits;live.active_line=null;
      setGate([]);
      await page.reload();
      await page.waitForSelector(".condition-list .condition",{state:"attached"});
      // 1. Every server code: hero blocked, exactly one red row (E2), subtitle = row reason = the action sentence.
      for(const code of Object.keys(rowOf)){
        setGate([code]);
        await waitSubtitle(expectedText(code));
        assert(await heroHas("blocked"),`${code}: hero blocked`);
        assert.deepStrictEqual(await failing(),[rowOf[code]],`${code}: one red row`);
        assert.strictEqual(await page.locator(".condition.fail .condition-reason").textContent(),expectedText(code),`${code}: row reason`);
        assert.strictEqual(await page.locator(".condition-list > .condition").count(),6,`${code}: six rows`);
      }
      // 2. No reasons: hero ready, six green rows, no collapsed group.
      setGate([]);
      await waitHero("ready");
      assert.strictEqual(await page.locator(".condition.pass").count(),6);
      assert.strictEqual(await page.locator(".condition.fail").count(),0);
      assert.strictEqual(await page.locator("details.passed-conditions").count(),0);
      // 3. Two reasons: the hero names the first one; a requested GST names the attempt and carries no diagnostic.
      setGate(["hdop_too_high","gst_required"]);
      await waitSubtitle(expectedText("hdop_too_high"));
      assert.deepStrictEqual(await failing(),["satellites","gst"]);
      assert.strictEqual(await gate("gst").locator(".condition-reason").textContent(),"Receiver sends no accuracy estimate (GST). Device is requesting it (attempt 3).");
      assert.strictEqual(await gate("gst").locator(".condition-diagnostic").isHidden(),true);
      // 4. A dead link or a missing caster is a diagnostic only: the gate stays open.
      setGate([],{},{rtcm:{...baseRtcm,epoch_age_sec:60,stale:true}});
      await page.waitForFunction(()=>document.querySelector('.condition[data-gate="corrections"] .condition-diagnostic .kit-mark[data-state="fail"]'));
      assert(await heroHas("ready"));
      assert.strictEqual(await gate("corrections").getAttribute("class"),"condition pass");
      assert.strictEqual(await page.locator(".condition.fail").count(),0);
      // Native state marks expose the localized state as the SVG image name.
      assert.strictEqual(await gate("corrections").locator('.condition-diagnostic svg').getAttribute("aria-label"),en["kit.state.fail"]);
      setGate([],{},{network:{ntrip_state:"disabled"}});
      await page.waitForFunction(text=>document.querySelector('.condition[data-gate="corrections"] .condition-diagnostic').textContent.includes(text),en["ui.corrections_unavailable"]);
      assert.strictEqual(await page.locator(".condition-list > .condition").count(),6);
      assert.strictEqual(await gate("corrections").locator(".condition-diagnostic").isVisible(),true);
      assert(await heroHas("ready"));
      // 5. A code from a newer firmware: seventh row, hero blocked, no script error.
      setGate(["future_code"]);
      await waitSubtitle(fill(en["gate.unknown"],{code:"future_code"}));
      assert.strictEqual(await page.locator(".condition-list > .condition").count(),7);
      const other=page.locator(".condition-list > .condition").last();
      assert.strictEqual(await other.getAttribute("data-gate"),"other");
      assert((await other.getAttribute("class")).endsWith("fail"));
      assert((await other.innerText()).includes("future_code"));
      assert(await heroHas("blocked"));
      // 6. GST cycle between polls (GGA before GST): the checklist keeps its DOM, a real change renders.
      const own={horizontal_sigma_m:0.031,altitude_sigma_m:0.047};
      const withOwn=()=>setGate([],{receiver_accuracy:own,pending_gst:false});
      const pendingOnly=()=>setGate([],{utc:"120001.00",receiver_accuracy:undefined,pending_gst:true,previous_receiver_accuracy:{...own,utc:"120000.00",age_ms:100}});
      withOwn();
      await page.waitForFunction(()=>document.querySelector('.condition[data-gate="accuracy"]').textContent.includes("H 0.031 m"));
      await page.evaluate(()=>{window.gstConditions=[...document.querySelectorAll(".condition-list>.condition")];window.listChanges=0;new MutationObserver(records=>{window.listChanges+=records.length;}).observe(document.querySelector(".condition-list"),{childList:true,subtree:true,characterData:true});});
      await page.locator("details.status-diagnostics").evaluate(node=>{node.open=true;});
      for(let cycle=0;cycle<3;cycle++){
        pendingOnly();
        await page.waitForFunction(text=>document.querySelector(".status-detail-rows").textContent.includes(text),en["ui.gst_pending"]);
        withOwn();
        await page.waitForFunction(text=>!document.querySelector(".status-detail-rows").textContent.includes(text),en["ui.gst_pending"]);
      }
      assert(await page.evaluate(()=>window.gstConditions.every((node,i)=>node===document.querySelectorAll(".condition-list>.condition")[i])),"the pending GST cycle reuses every checklist row");
      assert((await gate("accuracy").innerText()).includes("H 0.031 m"));
      await page.evaluate(()=>window.listChanges=0);
      setGate([],{receiver_accuracy:{horizontal_sigma_m:0.033,altitude_sigma_m:0.047}});
      await page.waitForFunction(()=>document.querySelector('.condition[data-gate="accuracy"]').textContent.includes("H 0.033 m"));
      assert(await page.evaluate(()=>window.listChanges)>0,"a real value change renders");
      // 6a. Language switch without reload and without a value change.
      withOwn();await nextPoll();
      await page.evaluate(()=>RtkI18n.setLanguage("de"));
      await page.waitForFunction(text=>document.querySelector('.condition[data-gate="corrections"] b').textContent===text,de["ui.gate_row_corrections"]);
      assert.deepStrictEqual(await page.locator(".condition > div > b").allInnerTexts(),
        ["fix","corrections","accuracy","satellites","gst","position"].map(id=>de["ui.gate_row_"+id]));
      assert((await gate("accuracy").innerText()).includes("H 0,031 m"),"values are unchanged, only formatted for German");
      assert.strictEqual(await gate("corrections").locator(".condition-diagnostic svg").getAttribute("aria-label"),de["kit.state.ok"]);
      await page.evaluate(()=>RtkI18n.setLanguage("en"));
      await page.waitForFunction(text=>document.querySelector('.condition[data-gate="corrections"] b').textContent===text,en["ui.gate_row_corrections"]);
      // 6b. Contradicting verdict (accepted:true with a reason): the rows decide for hero, hint and actions.
      mockBoard.rawVerdict=true;setGate(["hdop_too_high"]);live.current_quality.accepted=true;
      await waitHero("blocked");
      assert.strictEqual(await subtitle(),expectedText("hdop_too_high"));
      assert.strictEqual(await page.locator('[data-action="object-point"]').isDisabled(),true);
      // "Start line" is not asserted: the route-only rule keeps it enabled with a usable fix, and the Start-line hint still
      // follows the raw accepted flag (E4 residual of a contradicting verdict).
      clearVerdict();
      // Recording activity remains visible beside the unchanged readiness verdict.
      for(const state of ["recording","paused"]){
        live.active_line={id:"l2",name:"Field route",state,recording_mode:"route",recording_sec:125,vertex_count:12,length_m:5};
        setGate([]);await waitHero("ready");await page.waitForFunction(state=>document.querySelector(".hero-activity").textContent.includes(state==="paused"?"Recording paused":"Recording"),state);
        assert.strictEqual(await page.locator(".hero-state b").innerText(),"Ready to measure");
        assert.strictEqual(await page.locator(".hero-activity").isVisible(),true);
        assert((await page.locator(".hero-activity").innerText()).includes(state==="paused"?"Recording paused":"Recording"));
        assert.strictEqual(await page.locator(".measure-line-context").innerText(),"Field route");
        setGate(["corrections_too_old"]);await waitSubtitle(expectedText("corrections_too_old"));
        assert.strictEqual(await page.locator(".hero-state b").innerText(),"Measurement blocked");
        assert.strictEqual(await page.locator(".hero-activity").isVisible(),true);
        setGate([]);await waitHero("ready");assert.strictEqual(await page.locator(".hero-activity").isVisible(),true);
      }
      live.active_line=null;
      // 7. Never collapsed: three red reasons leave all six rows as direct, visible children.
      setGate(["rtk_fixed_required","hdop_too_high","gst_required"]);
      await waitSubtitle(expectedText("rtk_fixed_required"));
      const rows=page.locator(".condition-list > .condition");
      assert.strictEqual(await rows.count(),6);
      for(let index=0;index<6;index++)assert.strictEqual(await rows.nth(index).isVisible(),true,`row ${index} visible`);
      assert.strictEqual(await page.locator("details.passed-conditions").count(),0);
      // 8. Widths and languages: six readable rows, no clipped text, no horizontal scroll.
      setGate(["corrections_too_old","gst_required"]);
      for(const language of ["en","de"]){
        await page.evaluate(value=>localStorage.setItem("rtk-language",value),language);
        for(const width of [320,360,390,480,1280]){
          await page.setViewportSize({width,height:900});
          await page.reload();
          const expected=language==="de"?fill(de["gate.corrections_too_old"],{age:"12,0",limit:"5,0"}):expectedText("corrections_too_old");
          await waitSubtitle(expected);
          const list=page.locator(".condition-list > .condition");
          assert.strictEqual(await list.count(),6,`${language} ${width}: six rows`);
          for(let index=0;index<6;index++)assert.strictEqual(await list.nth(index).isVisible(),true,`${language} ${width}: row ${index} visible`);
          assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${language} ${width}: horizontal scroll`);
          assert.deepStrictEqual(await page.locator(".condition span:not(.visually-hidden)").evaluateAll(nodes=>nodes.filter(node=>node.scrollWidth>node.clientWidth).length),0,`${language} ${width}: clipped row text`);
        }
      }
      // 9. Measure screen order (reading order from the DOM everywhere, geometry per layout), actions always reachable.
      // The last point card shows only with a recorded point: it is part of the chains only while it is visible.
      const order=[".readiness-hero",".status-last",".field-setup-summary",".conditions","[data-field-position]","[data-field-capacity]",".status-diagnostics",".field-actions"];
      const shellOrder=[".app-header","#feedback-dock","#app-main","#shell-capture","#shell-action-bar","#mobile-nav"];
      const lineFacts={id:"l2",name:"Field route",state:"recording",recording_mode:"route",recording_sec:125,vertex_count:12,length_m:5,
        last_point:{label:"Field route · V-12",age_sec:4,h_sigma_m:0.012}};
      const rect=selector=>page.locator(selector).first().evaluate(node=>{const box=node.getBoundingClientRect();return {x:box.x,y:box.y,top:box.top+scrollY,width:box.width,height:box.height,bottom:box.bottom};});
      const overlaps=(a,b)=>a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
      const barInView=async(context,mobile)=>{
        if(await page.locator('#shell-bottom[data-placement="flow"]').count())await page.locator("#shell-bottom").evaluate(node=>node.scrollIntoView({block:"end",behavior:"instant"}));
        const bar=await rect(".field-actions");
        assert(bar.y>=0&&bar.y+bar.height<=await page.evaluate(()=>innerHeight),`${context}: action bar outside the viewport (${bar.y}..${bar.y+bar.height})`);
        if(mobile)assert(!overlaps(bar,await rect(".mobile-nav")),`${context}: action bar under the navigation`);
      };
      for(const language of ["en","de"]){
        await page.evaluate(value=>localStorage.setItem("rtk-language",value),language);
        for(const withLine of [true,false]){
          live.active_line=withLine?lineFacts:null;live.undo_candidate=withLine?{kind:"vertex",feature_id:"l2",line_id:"l2",index:12,record_order:12,inventory_epoch:"a1b2c3d4",label:"Field route · V-12",quality:{f:4,h:.012,v:.023,n:5,r:5,a:true}}:null;
          setGate(["hdop_too_high"]);
          for(const width of [320,360,390,480,1280]){
            const context=`${language} ${width} ${withLine?"line":"no line"}`,mobile=width<900;
            await page.setViewportSize({width,height:800});
            await page.reload();
            await page.waitForSelector("#view-title-action button");
            await waitSubtitle(language==="de"?fill(de["gate.hdop_too_high"],{value:"2,25",limit:"1,50"}):expectedText("hdop_too_high"));
            assert.strictEqual(await page.evaluate(selectors=>{const nodes=selectors.map(selector=>document.querySelector(selector));
              return nodes.every((node,index)=>node&&(!index||(nodes[index-1].compareDocumentPosition(node)&Node.DOCUMENT_POSITION_FOLLOWING)>0));},order),true,`${context}: content then actions DOM reading order`);
            assert.strictEqual(await page.evaluate(selectors=>{const nodes=selectors.map(selector=>document.querySelector(selector));return nodes.every((node,index)=>node&&(!index||(nodes[index-1].compareDocumentPosition(node)&Node.DOCUMENT_POSITION_FOLLOWING)>0));},shellOrder),true,`${context}: header, notices, content, capture, actions, navigation order`);
            assert.strictEqual(await page.locator(".field-actions button").count(),withLine?4:2,`${context}: actions`);
            assert((await page.locator("#view-title").innerText())===live.active_project.name,`${context}: project name`);
            const boxes={};for(const selector of order)boxes[selector]=await rect(selector);
            assert.strictEqual(boxes[".status-last"].height>0,withLine,`${context}: last point card only with a recorded point`);
            const shown=order.filter(selector=>boxes[selector].height>0);
            if(mobile){
              const chain=shown.filter(selector=>selector!==".field-actions");
              for(let index=1;index<chain.length;index++)assert(boxes[chain[index-1]].top<boxes[chain[index]].top,`${context}: ${chain[index-1]} must start above ${chain[index]}`);
            }else{
              // The sticky bar may cover the lower cards at scroll 0 (as on phones); scrolled down it sits below them.
              const hero=boxes[".readiness-hero"],quality=boxes[".conditions"];
              assert(hero.x+hero.width<=quality.x+.5,`${context}: quality beside readiness`);
              for(const selector of ["[data-field-position]","[data-field-capacity]",".status-diagnostics"])assert(boxes[selector].top>=quality.top,`${context}: secondary content remains below the quality start`);
            }
            await page.evaluate(()=>scrollTo(0,0));
            assert(!overlaps(await rect(".readiness-hero"),await rect("#shell-bottom")),`${context}: footer does not cover readiness at scroll0`);
            await barInView(`${context} reachable from scroll0`,mobile);
            await page.evaluate(()=>scrollTo(0,document.body.scrollHeight));
            await barInView(`${context} scrolled down`,mobile);
            if(!mobile){const bar=await rect(".field-actions"),above=await rect(shown.includes(".status-last")?".status-last":".field-setup-summary");
              assert(bar.y>=above.bottom-0.5,`${context}: scrolled down the bar sits below the cards (${bar.y} < ${above.bottom})`);}
            await page.evaluate(()=>scrollTo(0,0));
            assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${context}: horizontal scroll`);
            if(language==="en"&&withLine)await page.screenshot({path:`/tmp/esp-rtk-21a-measure-${width}.png`,fullPage:true});
          }
        }
      }
      // Long project name without spaces at 320 px (#112 A4: the name is the header title): no horizontal scroll, the switch stays whole.
      const savedName=live.active_project.name;
      live.active_project.name="W".repeat(80);live.active_line=null;
      for(const language of ["en","de"]){
        await page.evaluate(value=>localStorage.setItem("rtk-language",value),language);
        await page.setViewportSize({width:320,height:800});
        await page.reload();
        await page.waitForFunction(name=>document.querySelector("#view-title").textContent.includes(name),"W".repeat(80));
        const button=await rect("#view-title-action button");
        assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${language}: long name scrolls horizontally`);
        assert(button.x>=0&&button.x+button.width<=320&&button.width>=48&&button.height>=48,`${language}: switch target`);
        assert.strictEqual(await page.locator("#view-title-action button").getAttribute("aria-label"),language==="de"?de["ui.switch_project"]:en["ui.switch_project"]);
      }
      live.active_project.name=savedName;
      // Switching and choosing a project: the switch opens the project sheet; its last row leads to Projects.
      await page.evaluate(()=>localStorage.setItem("rtk-language","de"));
      await page.reload();
      await page.getByRole("button",{name:de["ui.switch_project"],exact:true}).click();
      await page.waitForSelector('dialog[open] a.kit-list-row[href="/#projects"]');
      await page.locator('dialog[open] a.kit-list-row[href="/#projects"]').click();
      await page.waitForFunction(()=>location.hash==="#projects");
      await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
      await go(page,"measure",".readiness-hero");
      const savedProject=live.active_project;live.active_project=null;
      await page.reload();
      await page.waitForFunction(()=>document.querySelector("#view-title").textContent==="No project selected");
      assert.strictEqual(await page.locator("#view-title-action button").getAttribute("aria-label"),en["ui.switch_project"],"switch remains accessible without a project");
      await page.locator("#view-title-action button").click();
      await page.waitForSelector("dialog[open] .kit-list-row");await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      await go(page,"measure",".readiness-hero");
      // R-264: with survey storage ready the state form's "Switch project" is the one project action (the bar has no "Choose
      // project"; it keeps that button only while survey storage is not ready), through live updates, EN and DE.
      const oneProjectAction=async(language,label)=>{
        assert.strictEqual(await page.locator('.field-actions [data-action="choose-project"]').count(),0,label+": no second action in the bar");
        assert.strictEqual(await page.locator("[data-state-form]").getByRole("button",{name:{en,de}[language]["ui.switch_project"],exact:true}).count(),1,label+": the form's action");
      };
      await oneProjectAction("en","en");
      await page.waitForTimeout(2500);
      await oneProjectAction("en","en after live updates");
      await setLanguage(page,"de");
      await oneProjectAction("de","de");
      await page.waitForTimeout(2500);
      await oneProjectAction("de","de after live updates");
      await setLanguage(page,"en");
      live.active_project=savedProject;
      // A full point limit explains itself at the action.
      live.active_line=lineFacts;setGate([]);const savedLevel=live.capacity.level;
      try{
        live.capacity.level="full";
        await page.reload();
        // #112 B1: the locked line point button carries the reason (no footnote below the bar any more).
        const limitReason=page.locator('.field-actions [data-action="add-vertex"][disabled] .kit-reason');
        await limitReason.waitFor({state:"visible"});
        assert.strictEqual(await limitReason.innerText(),fill(en["measure.locked"],{reason:en["field.capacity"]}));
      }finally{live.capacity.level=savedLevel;live.active_line=null;}
      const savedCapacityForLoss=live.capacity;
      // 11. Data age and connection loss (#21b): widths x languages with a shifted clock, then the overlay over startup and the point limit.
      try{
        live.active_line=null;setGate([]);
        // The connectivity word must stay inside the visible part of the pill detail (F1), also without a recording and with a delayed or lost link.
        const assertPillWord=async(context,link,word)=>{
          // #110 (R-10 Q2): the link word lives in title and aria-label; the visible label (fix, or "disconnected") is never clipped.
          const pill=await page.evaluate(()=>{const node=document.querySelector("#live-state"),label=node.querySelector("b");return{title:node.title,label:label.textContent,link:node.dataset.link,wordRight:label.getBoundingClientRect().right,smallRight:node.getBoundingClientRect().right,wordWidth:label.getBoundingClientRect().width};});
          assert.strictEqual(pill.link,link,`${context}: pill link state`);
          assert(link==="lost"?pill.label===(context.startsWith("de")?de:en)["shell.pill_lost"]:pill.title.includes(word),`${context}: pill "${pill.label}" / "${pill.title}" names "${word}"`);
          assert(pill.wordWidth>0&&pill.wordRight<=pill.smallRight+0.5,`${context}: ${link} label "${pill.label}" is clipped (${pill.wordRight} > ${pill.smallRight})`);
        };
        for(const language of ["en","de"]){
          const dict=language==="de"?de:en,lostPrefix=dict["ui.live_lost_title"].split("{seconds}")[0],tapWord=language==="de"?require(root+"/i18n.js").v2de["Tap for status"]:"Tap for status";
          await page.evaluate(value=>localStorage.setItem("rtk-language",value),language);
          for(const width of [320,360,390,480,1280]){
            const context=`${language} ${width}`;
            await page.setViewportSize({width,height:900});
            await page.reload();
            await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("ready"));
            blockLive();
            try{
              await shiftClock(4000);
              // S1 fix wave A3 (D12): from 3 s without a frame the pill holds its values ("held", link word Delayed in the title).
              await page.waitForFunction(()=>{const node=document.querySelector("#live-state[data-link=held]");return node&&!node.hidden;},null,{timeout:1500});
              // #112 B1 (R-89 Q-C): from 3 s without a new position the hero leaves "ready" locally; the buttons stay as the device said.
              assert(!(await heroHas("ready")),`${context}: delayed data closes the hero's readiness at the local fix expiry`);
              assert.strictEqual(await page.locator('.field-actions [data-action="object-point"]').isDisabled(),false,`${context}: delayed data keeps the point action usable`);
              await assertPillWord(context,"held",dict["ui.link_delayed"]);
              await shiftClock(8000);
              await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:1500});
              assert.strictEqual(await page.locator(".hero-state b").innerText(),dict["measure.no_data"],`${context}: lost title`);
              assert((await page.locator(".field-reason").innerText()).startsWith(lostPrefix),`${context}: actual lost age`);
              const reasonSelector='.field-actions [data-action="object-point"][disabled] .kit-reason',reason=page.locator(reasonSelector);
              assert.strictEqual(await reason.innerText(),fill(dict["measure.locked"],{reason:dict["ui.link_lost"]}),`${context}: reason`);
              for(const selector of [".hero-state b",reasonSelector,"#live-state b"])
                assert.strictEqual(await page.locator(selector).evaluate(node=>node.scrollWidth<=node.clientWidth),true,`${context}: ${selector} is clipped`);
              assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${context}: horizontal scroll`);
              const buttons=page.locator(".field-actions button");
              assert(await buttons.count()>0,`${context}: actions present`);
              for(let index=0;index<await buttons.count();index++){
                assert.strictEqual(await buttons.nth(index).isDisabled(),true,`${context}: action ${index} disabled`);
                assert.strictEqual(await buttons.nth(index).isVisible(),true,`${context}: action ${index} visible`);
              }
              const pill=await page.locator("#live-state b").innerText();
              assert.strictEqual(pill,dict["shell.pill_lost"],`${context}: pill label "${pill}" (${tapWord} moved to title)`);
              await assertPillWord(context,"lost",dict["ui.link_lost"]);
              assert((await rect(".readiness-hero")).height<=HERO_HEIGHT_BOUND,`${context}: lost hero height`);
            }finally{mockBoard.releaseLive();}
            await waitHero("ready");
            assert.strictEqual(await page.locator(".conditions").evaluate(node=>node.classList.contains("stale-critical")),false,`${context}: checklist colour returns`);
          }
        }
        // The loss overlay covers the storage and point-limit titles, and the recovery brings them back.
        await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
        await page.setViewportSize({width:360,height:900});
        const title=()=>page.locator(".hero-state b").innerText();
        const overlay=async(expected,context)=>{
          await page.waitForFunction(text=>document.querySelector(".hero-state b").textContent===text,expected);
          blockLive();
          try{
            await shiftClock(12000);
            await page.waitForFunction(()=>document.querySelector(".hero-state b").textContent==="No status data",null,{timeout:3000});
          }finally{mockBoard.releaseLive();}
          await page.waitForFunction(text=>document.querySelector(".hero-state b").textContent===text,expected);
          assert.strictEqual(await title(),expected,`${context}: title restored`);
        };
        try{
          live.tracking_startup={state:"loading"};
          await page.reload();
          await overlay("Loading survey storage","startup");
        }finally{delete live.tracking_startup;}
        try{
          live.capacity={...savedCapacityForLoss,used:savedCapacityForLoss.limit,remaining:0,percent:100,level:"full"};live.active_line=lineFacts;
          await page.reload();
          await overlay("Point limit reached","point limit");
        }finally{live.capacity=savedCapacityForLoss;live.active_line=null;}
      }finally{
        mockBoard.releaseLive();setGate([]);
        await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
        await page.setViewportSize({width:360,height:800});
        await page.reload();
        await page.waitForSelector(".condition-list .condition",{state:"attached"});
      }
      // The hero keeps its card size for the longest German action sentence of every reason code (full sentence plus
      // the recording facts line), at the two narrowest phone widths.
      await page.evaluate(()=>localStorage.setItem("rtk-language","de"));
      await page.reload();
      let tallest=0;
      for(const width of [320,360]){
        await page.setViewportSize({width,height:800});
        for(const withLine of [false,true]){
          live.active_line=withLine?lineFacts:null;live.undo_candidate=withLine?{kind:"vertex",feature_id:"l2",line_id:"l2",index:12,record_order:12,inventory_epoch:"a1b2c3d4",label:"Field route · V-12",quality:{f:4,h:.012,v:.023,n:5,r:5,a:true}}:null;
          for(const code of Object.keys(rowOf)){
            setGate([code]);
            await waitSubtitle(fill(de["gate."+code],Object.fromEntries(Object.entries(params[code]||{}).map(([key,value])=>[key,value.replace(".",",")]))));
            const height=(await rect(".readiness-hero")).height;
            tallest=Math.max(tallest,height);
            assert(height<=HERO_HEIGHT_BOUND,`${code} at ${width}px${withLine?" while recording":""}: hero is ${height}px high`);
          }
        }
      }
      // 10. #38a reminder: an RTK fix with an empty reference frame shows a notice inside the field setup summary; it
      // hides for the tab session (navigation and reload keep it hidden, a new browsing context shows it again).
      const reminder='.field-reminders .kit-callout';
      const rtkFix={qual:4,fix_status_text:"RTK_FIXED",correction_age_sec:1,fix_seq:20};
      const deviceDefaults={samples:5,antenna_height_m:1.8,reference_frame:"",reference_frame_epoch:""};
      try{
        live.measurement_defaults={...deviceDefaults};
        for(const [language,width] of [["en",360],["de",360],["en",1280]]){
          const context=`reminder ${language} ${width}`,words=language==="de"?de:en;
          setGate([],rtkFix);
          await page.setViewportSize({width,height:800});
          await page.evaluate(value=>{try{sessionStorage.clear();}catch(_){}localStorage.setItem("rtk-language",value);location.hash="measure";},language);
          await page.reload();
          await page.waitForSelector(".field-setup-summary");
          await nextPoll();
          assert.strictEqual(await page.locator(reminder).count(),1,`${context}: reminder inside the field setup summary`);
          assert.strictEqual(await page.locator(reminder).isVisible(),true,`${context}: reminder visible`);
          assert((await page.locator(reminder).innerText()).includes(words["ui.frame_reminder"]),`${context}: reminder text`);
          const summary=await page.locator(".field-setup-summary").innerText();
          assert(summary.includes(words["ui.frame_not_set"])&&summary.includes(fill(words["ui.sample_avg"],{count:"5"}))&&summary.includes(language==="de"?"1,800 m":"1.800 m"),`${context}: compact method/frame/antenna`);
          assert.strictEqual(await page.locator('.field-setup-summary').getAttribute("href"),"/#measure/setup");
          const hide=page.locator(reminder).getByRole("button",{name:words["ui.why_close"],exact:true}),open=page.locator(reminder).getByRole("button",{name:words["ui.frame_reminder_open"],exact:true});
          for(const target of [hide,open]){const box=await target.boundingBox();assert(box.width>=48&&box.height>=48,`${context}: target ${box.width}x${box.height}`);}
          const hero=(await rect(".readiness-hero")).height;
          assert(hero<=HERO_HEIGHT_BOUND,`${context}: hero is ${hero}px high`);
          assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${context}: horizontal scroll`);
          await page.locator(".field-setup-summary").screenshot({path:`/tmp/esp-rtk-24ui-reminder-${language}-${width}.png`});
          await hide.click();
          await page.waitForSelector(reminder,{state:"detached"});
          assert.strictEqual(await page.evaluate(()=>document.activeElement&&document.activeElement.getAttribute("href")),"/#measure/setup",`${context}: focus moves to the edit link`);
          await go(page,"projects",".project-list");
          await go(page,"measure",".field-setup-summary");
          await nextPoll();
          assert.strictEqual(await page.locator(reminder).count(),0,`${context}: hidden after navigation`);
          await page.reload();
          await page.waitForSelector(".field-setup-summary");
          await nextPoll();
          assert.strictEqual(await page.locator(reminder).count(),0,`${context}: hidden after a reload`);
        }
        // A new browsing context is a new session: the reminder is back, its link opens the frame input.
        const tab=await browser.newPage({viewport:{width:360,height:800}});
        try{
          await tab.addInitScript(()=>localStorage.setItem("rtk-language","en"));
          await tab.route("http://local.test/**",fixture);
          await tab.goto("http://local.test/#measure");
          await tab.waitForSelector(reminder);
          await tab.locator(reminder).getByRole("button",{name:en["ui.frame_reminder_open"],exact:true}).click();
          await tab.waitForFunction(()=>location.hash==="#measure/setup/frame");
          await tab.waitForFunction(()=>document.activeElement&&document.activeElement.id==="field-setup-reference-frame");
        }finally{await tab.close();}
        // A set frame or a fix without RTK: no reminder.
        await page.evaluate(()=>{try{sessionStorage.clear();}catch(_){}localStorage.setItem("rtk-language","en");});
        await page.reload();
        await page.waitForSelector(reminder);
        live.measurement_defaults={...deviceDefaults,reference_frame:"ETRS89",reference_frame_epoch:"2016.0"};
        await page.waitForSelector(reminder,{state:"detached"});
        assert((await page.locator(".field-setup-summary").innerText()).includes("ETRS89, epoch 2016.0"));
        live.measurement_defaults={...deviceDefaults};
        await page.waitForSelector(reminder);
        setGate([],{qual:1,fix_status_text:"GPS_FIX",fix_seq:21});
        await page.waitForSelector(reminder,{state:"detached"});
        await nextPoll();
        assert.strictEqual(await page.locator(reminder).count(),0,"GPS fix: no reminder");
      }finally{delete live.measurement_defaults;setGate([]);}
      // Canonical Why is reachable at 320px (#112 B2): the gate card's disclosure and the header pill open the same disclosure.
      for(const language of ["en","de"]){
        setGate(["hdop_too_high"],{},{network:{ntrip_state:"backoff",last_ntrip_error_code:"retries_exhausted",ntrip_config:"complete"}});
        await page.setViewportSize({width:320,height:800});await page.evaluate(value=>{localStorage.setItem("rtk-language",value);location.hash="measure";},language);await page.reload();await page.waitForSelector(".readiness-hero");
        const why=".readiness-hero details.kit-disclosure";
        assert.strictEqual(await page.locator(".readiness-hero button").evaluateAll(nodes=>nodes.filter(node=>!node.closest(".kit-disclosure-body")).length),0,language+": no button in the hero besides Why's own");
        for(const selector of [why+">summary","#live-state"]){await page.locator(selector).click();await page.waitForSelector(why+"[open]");assert.strictEqual(await page.locator("dialog[open]").count(),0,language+" "+selector+": Why opens in place");const box=await page.locator(why).evaluate(node=>{const r=node.getBoundingClientRect();return{left:r.left,right:r.right,width:innerWidth};});assert(box.left>=-0.5&&box.right<=box.width+0.5,language+" "+selector+": Why fits 320 px "+JSON.stringify(box));await page.locator(why+">summary").click();await page.waitForSelector(why+"[open]",{state:"detached"});await page.evaluate(()=>location.hash="measure");await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");}
      }
      // 12. Pill and gate (#110 R-10 Q2, provisional; was #21d): the dot keeps meaning the data link, the label is the fix
      // quality without gate word or gate colour; the gate is named in title and aria-label only.
      const dgpsFix={qual:2,fix_status_text:"DGPS",receiver_accuracy:{horizontal_sigma_m:5.7,altitude_sigma_m:9.1},fix_seq:30};
      const readyFix={qual:4,fix_status_text:"RTK_FIXED",sats:20,hdop:0.6,correction_age_sec:1.2,fix_seq:31,
        receiver_accuracy:{horizontal_sigma_m:0.012,altitude_sigma_m:0.02}};
      const pillState=()=>page.evaluate(()=>{const pill=document.querySelector("#live-state"),label=pill.querySelector("b"),small=pill.querySelector("small");
        return{cls:pill.className,link:pill.dataset.link,gate:label.dataset.gate,label:label.textContent,detail:small.textContent,aria:pill.getAttribute("aria-label"),
          title:pill.title,labelColor:getComputedStyle(label).color,critical:(()=>{const probe=document.createElement("i");probe.style.color="var(--critical)";pill.append(probe);const color=getComputedStyle(probe).color;probe.remove();return color;})(),
          labelClipped:label.scrollWidth>label.clientWidth,pillRight:pill.getBoundingClientRect().right,linkWordRight:pill.querySelector(".pill-value").getBoundingClientRect().right,smallRight:small.getBoundingClientRect().right};});
      const waitPillGate=value=>page.waitForFunction(([expected,words])=>{const node=document.querySelector("#live-state"),aria=node.getAttribute("aria-label")||"",named=words.some(word=>aria.includes(word));return expected==="blocked"?named:!named&&(expected!=="ready"||document.querySelector(".readiness-hero.ready"));},[value,[en["ui.pill_measurement_blocked"],de["ui.pill_measurement_blocked"]]]);
      live.active_line=null;
      try{
        for(const language of ["en","de"]){
          const dict=language==="de"?de:en;
          await page.evaluate(value=>{localStorage.setItem("rtk-language",value);localStorage.removeItem("rtk-theme");location.hash="measure";},language);
          for(const width of [320,360,390,1280]){
            const context=`pill ${language} ${width}`;
            await page.setViewportSize({width,height:800});
            setGate(["rtk_fixed_required"],dgpsFix);
            await page.reload();
            await waitPillGate("blocked");await waitHero("blocked");
            let pill=await pillState();
            // S1 fix wave A4: the dot follows the fix quality (DGPS critical), never the gate.
            assert(pill.cls.split(" ").includes("bad"),`${context}: a DGPS fix shows the critical dot (${pill.cls})`);
            assert.strictEqual(pill.link,"live",`${context}: data-link`);
            assert.strictEqual(pill.label,"DGPS",`${context}: label`);
            assert(pill.title.includes(dict["ui.link_live"])&&!pill.detail.includes(dict["ui.pill_measurement_blocked"]),`${context}: link word in the title, no gate word in sight "${pill.detail}"`);
            assert(pill.title.includes(language==="de"?"H 5,7 m":"H 5.7 m"),`${context}: accuracy in the title "${pill.title}"`);
            assert(pill.aria.includes(dict["ui.pill_measurement_blocked"]),`${context}: aria-label "${pill.aria}"`);
            assert(pill.title.includes(dict["ui.pill_measurement_blocked"]),`${context}: title "${pill.title}"`);
            assert.notStrictEqual(pill.labelColor,pill.critical,`${context}: no gate colour on the label`);
            assert.strictEqual(pill.labelClipped,false,`${context}: label clipped`);
            assert(pill.pillRight<=width+0.5,`${context}: pill outside the viewport`);
            assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,`${context}: horizontal scroll`);
            if(language==="en"&&width===360)await page.locator(".app-header").screenshot({path:"/tmp/esp-rtk-21d-pill-blocked-360.png"});
            setGate([],readyFix);
            await waitPillGate("ready");await waitHero("ready");
            pill=await pillState();
            assert(pill.cls.split(" ").includes("ok"),`${context}: ready dot`);
            assert.strictEqual(pill.label,"RTK FIXED",`${context}: ready label`);
            assert(!pill.detail.includes(dict["ui.pill_measurement_blocked"]),`${context}: no blocked word when ready "${pill.detail}"`);
            assert(!pill.aria.includes(dict["ui.pill_measurement_blocked"]),`${context}: no blocked aria when ready`);
            assert.notStrictEqual(pill.labelColor,pill.critical,`${context}: ready label is not critical`);
          }
        }
        await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
        await page.setViewportSize({width:360,height:800});
        // While recording the activity text stays; the blocked state is still named for assistive technology.
        live.active_line={id:"l2",name:"Field route",state:"recording",recording_mode:"route",recording_sec:125,vertex_count:12,length_m:5};
        setGate(["rtk_fixed_required"],dgpsFix);
        await page.reload();
        await waitPillGate("blocked");
        let pill=await pillState();
        assert(pill.title.includes("Recording"),`recording: activity text "${pill.title}"`);
        assert(!pill.detail.includes(en["ui.pill_measurement_blocked"]),`recording: no blocked word "${pill.detail}"`);
        assert(pill.aria.includes(en["ui.pill_measurement_blocked"]),"recording: aria names the blocked gate");
        live.active_line=null;
        // Startup and a stale position: the gate is unknown, the label is muted, nothing claims blocked or ready.
        try{
          live.tracking_startup={state:"loading"};setGate(["rtk_fixed_required"],dgpsFix);
          await page.reload();
          await waitPillGate("unknown");
          pill=await pillState();
          assert(!pill.aria.includes(en["ui.pill_measurement_blocked"]),"startup: no blocked claim");
        }finally{delete live.tracking_startup;}
        setGate([],{...readyFix,stale:true,fix_age_ms:9000,fix_seq:32});
        await page.reload();
        await waitPillGate("unknown");
        // Contrast of the blocked label in every explicit theme.
        for(const theme of ["light","dark","high-contrast"]){
          await page.evaluate(value=>localStorage.setItem("rtk-theme",value),theme);
          setGate(["rtk_fixed_required"],{...dgpsFix,fix_seq:40});
          await page.reload();
          await page.waitForSelector(`html[data-theme="${theme}"]`);
          await waitPillGate("blocked");
          pill=await pillState();
          // High contrast draws text and the critical token in the same ink, so only the other themes can tell them apart.
          if(theme!=="high-contrast")assert.notStrictEqual(pill.labelColor,pill.critical,`${theme}: no gate colour on the label`);
          assert.deepStrictEqual(await auditContrast(page,"#live-state, #live-state *"),[],`${theme}: pill contrast`);
          if(theme==="dark")await page.locator(".app-header").screenshot({path:"/tmp/esp-rtk-21d-pill-blocked-dark-360.png"});
        }
      }finally{
        await page.evaluate(()=>localStorage.removeItem("rtk-theme"));
        live.active_line=null;delete live.tracking_startup;
      }
      // 13. #21d checklist: an unknown correction age is unknown (neither passed nor failed); only the device reason fails the row.
      try{
        await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
        await page.setViewportSize({width:360,height:800});
        const correctionsClass=()=>gate("corrections").getAttribute("class");
        const waitCorrections=value=>page.waitForFunction(expected=>{const node=document.querySelector('.condition[data-gate="corrections"]');return node&&node.className===expected;},value);
        setGate([],{...readyFix,correction_age_sec:null,fix_seq:50});
        await page.reload();
        await waitCorrections("condition unknown");await waitHero("ready");
        assert.strictEqual(await gate("corrections").locator(":scope>.kit-mark").getAttribute("data-state"),"na","unknown mark");
        assert((await gate("corrections").innerText()).includes("corrections age unknown (max. 5.0 s)"),"detail unchanged");
        assert.strictEqual(await page.locator(".condition.pass").count(),5,"five passed rows");
        assert.strictEqual(await page.locator(".condition.fail").count(),0,"no failed row");
        assert.strictEqual(await page.locator(".readiness-hero .kit-metric b").nth(2).innerText(),"—","age tile");
        assert.strictEqual(await page.locator('[data-action="object-point"]').isDisabled(),false,"an unknown age blocks nothing");
        assert(!(await page.locator("#live-state").getAttribute("aria-label")).includes(en["ui.pill_measurement_blocked"]),"pill follows the verdict");
        await page.locator(".conditions").screenshot({path:"/tmp/esp-rtk-21d-corrections-unknown-360.png"});
        const markColors=await page.evaluate(()=>{const probe=color=>{const node=document.createElement("i");node.style.color=color;document.body.append(node);const value=getComputedStyle(node).color;node.remove();return value;};
          return{unknown:getComputedStyle(document.querySelector('.condition[data-gate="corrections"]>.kit-mark')).color,neutral:probe("var(--neutral-strong)"),ok:probe("var(--ok)"),critical:probe("var(--critical)")};});
        assert.strictEqual(markColors.unknown,markColors.neutral,"unknown mark uses the neutral token");
        assert.notStrictEqual(markColors.unknown,markColors.ok,"unknown row is not the pass colour");
        assert.notStrictEqual(markColors.unknown,markColors.critical,"unknown row is not the fail colour");
        for(const theme of ["light","dark","high-contrast"]){
          await page.evaluate(value=>localStorage.setItem("rtk-theme",value),theme);
          await page.reload();
          await page.waitForSelector(`html[data-theme="${theme}"]`);
          await waitCorrections("condition unknown");
          assert.deepStrictEqual(await auditContrast(page,".conditions *"),[],`${theme}: checklist contrast with an unknown row`);
        }
        await page.evaluate(()=>localStorage.removeItem("rtk-theme"));
        setGate([],{...readyFix,correction_age_sec:1.2,fix_seq:51});
        await waitCorrections("condition pass");
        assert.strictEqual(await gate("corrections").locator(":scope>.kit-mark").getAttribute("data-state"),"ok");
        setGate(["corrections_too_old"],{...readyFix,correction_age_sec:null,fix_seq:52});
        await waitCorrections("condition fail");await waitHero("blocked");
        assert.deepStrictEqual(await failing(),["corrections"],"the device reason fails the row");
      }finally{await page.evaluate(()=>localStorage.removeItem("rtk-theme"));}
      // Three native metrics consume the same axis-specific checklist states; satellites remain in their row.
      const tileStates=()=>page.evaluate(()=>[...document.querySelectorAll('.readiness-hero .kit-metric .kit-mark')].map(n=>n.dataset.state));
      const waitTiles=expected=>page.waitForFunction(expected=>JSON.stringify([...document.querySelectorAll('.readiness-hero .kit-metric .kit-mark')].map(n=>n.dataset.state))===JSON.stringify(expected),expected,{timeout:8000})
        .catch(async()=>assert.fail(`tiles ${JSON.stringify(expected)} expected, got ${JSON.stringify(await tileStates())}`));
      const fieldFix={qual:2,fix_status_text:"DGPS",sats:40,hdop:.6,correction_age_sec:null,fix_seq:60,receiver_accuracy:{horizontal_sigma_m:5.7,altitude_sigma_m:9.1}};
      setGate(["rtk_fixed_required","gst_horizontal_error_too_high","gst_vertical_error_too_high"],fieldFix);await page.reload();await waitHero("blocked");await waitTiles(["fail","fail","na"]);
      assert.deepStrictEqual(await page.locator('.readiness-hero .kit-metric b').allInnerTexts(),["5.700","9.100","—"]);assert((await gate("satellites").innerText()).includes("40 satellites"));assert.deepStrictEqual(await failing(),["fix","accuracy"]);
      for(const theme of ["light","dark","high-contrast"]){await page.evaluate(theme=>RtkI18n.setTheme(theme),theme);assert.deepStrictEqual(await auditContrast(page,".readiness-hero *"),[],theme+" native metric contrast");}
      for(const [codes,patch,expected]of [
        [["gst_horizontal_error_too_high"],{fix_seq:61},["fail","ok","ok"]],
        [["gst_vertical_error_too_high"],{fix_seq:62},["ok","fail","ok"]],
        [["too_few_satellites"],{fix_seq:63,sats:7},["ok","ok","ok"]],
        [["corrections_too_old"],{fix_seq:64,correction_age_sec:12},["ok","ok","fail"]],
        [[],{fix_seq:65},["ok","ok","ok"]],
        // #111 H3 / #112 B1: a missing correction age keeps the last value grey with its age (held), never a pass.
        [[],{fix_seq:66,correction_age_sec:null},["ok","ok","stale"]],
        // A stale fix holds every tile grey with its age (#111 H3); the checklist rows below still fail (asserted after the loop).
        [[],{fix_seq:67,stale:true,fix_age_ms:9000},["stale","stale","stale"]],
        [["gst_horizontal_error_too_high"],{fix_seq:68},["fail","ok","ok"]],
        [["gst_horizontal_error_too_high"],{fix_seq:69,stale:true,fix_age_ms:9000},["stale","stale","stale"]]]){setGate(codes,{...readyFix,...patch});await waitTiles(expected).catch(error=>{throw new Error(JSON.stringify([codes,patch])+": "+error.message);});}
      assert.strictEqual(await page.locator('.condition.fail').count(),6,"stale wins over a single-axis reason");

      setGate([]);
      live.active_line=null;
      console.log(`status-gate tallest German hero: ${tallest}px`);
      assert.deepStrictEqual(errors,[],"page errors");
    }finally{
      clearVerdict();live.current_quality.limits=savedLimits;Object.assign(live,snapshot);
    }
    await browser.close();console.log("status-gate-browser=ok");return;
  }

  if(process.argv.includes("--capacity-only")){
    await testCapacity(page);
    await browser.close();
    console.log("capacity-browser-acceptance=ok");return;
  }

  if(process.argv.includes("--theme-only")){
    // #29c: choice of automatic, light, dark and high contrast under Operation & display (390 px start, English, nothing stored).
    // The shared main page came from browser.newPage() and has a context of its own that cannot open a second tab,
    // so this suite works in a context of its own (shared localStorage between its tabs, empty at the start).
    const context=await browser.newContext({viewport:{width:390,height:800}}),page=await context.newPage(),errors=[];
    await page.context().addInitScript(require("./acceptance/lib/capture-dom").installCaptureDOM);
    await openFieldConditions(page);
  page.setDefaultTimeout(20000);
    page.on("pageerror",error=>errors.push(error.message));
    const wakeLockStub=()=>{Object.defineProperty(navigator,"wakeLock",{value:{request:async()=>({release:async()=>{},addEventListener:()=>{}})}});};
    await page.addInitScript(wakeLockStub);
    await page.route("http://local.test/**",fixture);
    await page.goto("http://local.test/");
    await page.waitForSelector(".readiness-hero");
    const de=require(root+"/i18n.js").dictionaries.de;
    // Every request except the regular live poll (GET /api/ui/live, startPolling keeps running).
    let requestCount=0;
    page.on("request",request=>{if(!(request.method()==="GET"&&new URL(request.url()).pathname==="/api/ui/live"))requestCount++;});
    const nonLiveRequests=()=>requestCount;
    const surface=target=>target.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue("--surface").trim());
    const metas=target=>target.evaluate(()=>[...document.querySelectorAll('meta[name="theme-color"]')].map(meta=>[meta.getAttribute("media"),meta.getAttribute("content")]));
    const themeChoices=["auto","light","dark","high-contrast"];
    const pressed=target=>target.evaluate(choices=>[...document.querySelectorAll(".theme-choice [role=radio]")].flatMap((button,index)=>button.getAttribute("aria-checked")==="true"?[choices[index]]:[]),themeChoices);
    const labels=target=>target.evaluate(()=>[...document.querySelectorAll(".theme-choice button")].map(button=>button.textContent.trim()));
    const choose=(target,name)=>target.locator(".theme-choice [role=radio]").nth(themeChoices.indexOf(name)).click();
    const themeAttribute=target=>target.evaluate(()=>document.documentElement.getAttribute("data-theme"));
    await page.setViewportSize({width:390,height:800});
    await page.evaluate(()=>{localStorage.clear();localStorage.setItem("rtk-language","en");});
    await page.reload();
    await page.waitForSelector(".readiness-hero");
    // 1. The choice: four buttons in this order, automatic pressed, no attribute.
    await go(page,"device/display","#app-main");
    await page.waitForSelector(".theme-choice",{timeout:5000}).catch(()=>assert.fail("theme choice on device/display"));
    assert.deepStrictEqual(await labels(page),["Auto","Light","Dark","Contrast"]);
    assert.deepStrictEqual(await pressed(page),["auto"]);
    assert.strictEqual(await themeAttribute(page),null);
    assert.strictEqual(await page.locator(".theme-choice").getAttribute("role"),"radiogroup");
    assert.strictEqual(await page.locator(".theme-choice").getAttribute("aria-label"),"Appearance");
    // 2. A choice neither rebuilds the page nor asks the device for anything.
    await page.evaluate(()=>{
      window.__card=document.querySelector('[data-card="display"]');window.__mainChild=document.querySelector("#app-main").firstElementChild;
      window.__hash=location.hash;window.__busy=[];
      new MutationObserver(records=>records.forEach(record=>window.__busy.push(record.target.getAttribute("aria-busy")))).observe(document.querySelector("#app-main"),{attributes:true,attributeFilter:["aria-busy"]});
    });
    requestCount=0;
    await choose(page,"dark");
    await page.waitForSelector('html[data-theme="dark"]');
    assert.deepStrictEqual(await pressed(page),["dark"]);
    assert.strictEqual(await page.evaluate(()=>localStorage.getItem("rtk-theme")),"dark");
    assert.deepStrictEqual((await metas(page)).map(entry=>entry[1]),["#18212c","#18212c"]);
    await page.waitForTimeout(500);
    const kept=await page.evaluate(()=>({card:document.querySelector('[data-card="display"]')===window.__card,child:document.querySelector("#app-main").firstElementChild===window.__mainChild,
      focus:[...document.querySelectorAll(".theme-choice [role=radio]")].indexOf(document.activeElement),hash:location.hash===window.__hash,busy:window.__busy}));
    assert.strictEqual(kept.card,true,"the display card is the same node");
    assert.strictEqual(kept.child,true,"the page content is the same node");
    assert.strictEqual(kept.focus,2,"focus stays on the pressed button");
    assert.strictEqual(kept.hash,true,"the hash is unchanged");
    assert(!kept.busy.includes("true"),`no renderRoute (aria-busy ${JSON.stringify(kept.busy)})`);
    assert.strictEqual(nonLiveRequests(),0,"a choice sends no request besides the live poll");
    // 3. Persistence.
    await page.reload();
    await page.waitForSelector(".theme-choice");
    assert.strictEqual(await themeAttribute(page),"dark");
    assert.deepStrictEqual(await pressed(page),["dark"]);
    // 4. The listener goes away with the route: the detached button is not touched any more.
    await page.evaluate(()=>{window.__oldDark=document.querySelectorAll(".theme-choice [role=radio]")[2];});
    await go(page,"device",".device-overview");
    await page.evaluate(()=>RtkI18n.setTheme("light"));
    assert.strictEqual(await themeAttribute(page),"light");
    assert.deepStrictEqual(await page.evaluate(()=>[window.__oldDark.isConnected,window.__oldDark.getAttribute("aria-checked")]),[false,"true"],"a detached button keeps its state");
    // 5. System dark: light stays light, automatic follows the system, also while the page is open.
    await go(page,"device/display",".theme-choice");
    await page.emulateMedia({colorScheme:"dark"});
    await choose(page,"light");
    await page.waitForSelector('html[data-theme="light"]');
    assert.strictEqual(await surface(page),"#ffffff");
    assert.deepStrictEqual((await metas(page)).map(entry=>entry[1]),["#ffffff","#ffffff"]);
    await choose(page,"auto");
    await page.waitForFunction(()=>!document.documentElement.hasAttribute("data-theme"));
    assert.strictEqual(await surface(page),"#18212c");
    assert.deepStrictEqual(await metas(page),[["(prefers-color-scheme: light)","#ffffff"],["(prefers-color-scheme: dark)","#18212c"]]);
    await page.emulateMedia({colorScheme:"light"});
    assert.strictEqual(await surface(page),"#ffffff");
    // 6. A second tab of the same browser follows a choice through the storage event, without reloading.
    const second=await context.newPage(),secondErrors=[];
    try{
      second.on("pageerror",error=>secondErrors.push(error.message));
      await second.addInitScript(wakeLockStub);
      await second.route("http://local.test/**",fixture);
      await second.goto("http://local.test/#device/display");
      await second.waitForSelector(".theme-choice");
      await second.waitForSelector('#app-main[aria-busy="false"]');
      await second.evaluate(()=>{window.__marker=1;});
      await choose(page,"dark");
      await second.waitForSelector('html[data-theme="dark"]');
      assert.deepStrictEqual(await pressed(second),["dark"]);
      assert.strictEqual(await second.evaluate(()=>window.__marker),1,"the second tab was not reloaded");
      assert.deepStrictEqual(secondErrors,[]);
    }finally{await second.close();}
    // 7. The device overview shows the choice; the language switch translates buttons and short line, each on its own page.
    await go(page,"device/display",".theme-choice");
    await choose(page,"high-contrast");
    await page.waitForSelector('html[data-theme="high-contrast"]');
    await go(page,"device",".device-overview");
    // #118: the display section of the device page shows the chosen language and theme.
    assert.deepStrictEqual(await page.locator('.device-overview [data-section="display"] [aria-checked="true"]').allInnerTexts(),["English",require(root+"/i18n.js").dictionaries.en["display.theme_contrast"]]);
    await setLanguage(page,"de");
    await go(page,"device/display",".theme-choice");
    assert.deepStrictEqual(await labels(page),[de["display.theme_auto"],de["ui.theme_light"],de["ui.theme_dark"],de["display.theme_contrast"]]);
    assert.deepStrictEqual(await pressed(page),["high-contrast"]);
    await go(page,"device",".device-overview");
    assert.deepStrictEqual(await page.locator('.device-overview [data-section="display"] [aria-checked="true"]').allInnerTexts(),["Deutsch",de["display.theme_contrast"]]);
    await setLanguage(page,"en");
    // 8. Layout, tap targets and contrast for every width, language and explicit theme.
    for(const lang of ["en","de"]){
      await setLanguage(page,lang);
      for(const width of [320,360,390,480,1280]){
        await page.setViewportSize({width,height:width===1280?900:800});
        for(const theme of ["light","dark","high-contrast"]){
          await page.evaluate(value=>RtkI18n.setTheme(value),theme);
          await go(page,"device/display",".theme-choice");
          const label=`${lang} ${width}px ${theme}`;
          assertLayout(await layoutAudit(page),label);
          const sizes=await page.evaluate(()=>[...document.querySelectorAll(".theme-choice button")].map(button=>{const rect=button.getBoundingClientRect();return [rect.width,rect.height];}));
          assert.strictEqual(sizes.length,4,label);
          assert(sizes.every(size=>size[0]>=47.5&&size[1]>=47.5),`${label}: theme buttons ${JSON.stringify(sizes)}`);
          // The desktop sidebar links (1280 px) are 31 px high by design; the phone widths hold every target to 48 px.
          if(width<1280)assert.deepStrictEqual(await auditTargets(page),[],`tap targets (${label})`);
          assert.deepStrictEqual(await auditContrast(page),[],`contrast (${label})`);
        }
      }
    }
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("theme-browser=ok");return;
  }
  if(process.argv.includes("--a11y-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const routes=["status","measure/setup","projects","projects/p1","device","device/diagnostics/rtcm","device/access","device/diagnostics/log","device/display","device/connections/edit","device/diagnostics","device/diagnostics/console","device/maintenance"];
    const settle=async route=>{await go(page,route,"#app-main");if(route==="device/access")await openAccessDetails(page,".label-grid");await page.waitForTimeout(250);};
    const reloadStatus=async()=>{await page.evaluate(()=>{location.hash="status";});await page.reload();await page.waitForSelector(".readiness-hero");};
    const openGate=()=>{live.current_fix=Object.assign({},live.current_fix,{qual:4,fix_status_text:"RTK_FIXED",correction_age_sec:1.2});live.current_quality.accepted=true;};
    const savedCapacity=live.capacity;
    await page.evaluate(()=>{localStorage.setItem("rtk-language","en");localStorage.removeItem("rtk-theme");});
    openGate();
    // The warning and error log rows and a warning vertex row must exist so the contrast audit measures them.
    mockBoard.logLevels=true;mockBoard.vertexStep=0.8;
    // 1. Tap targets on every route at three phone widths, plus the two action dialogs.
    for(const width of [320,360,480]){
      await page.setViewportSize({width,height:800});
      await reloadStatus();
      for(const route of routes){
        await settle(route);
        assert.deepStrictEqual(await auditTargets(page),[],`tap targets on ${route} at ${width}px`);
      }
      await settle("status");
      for(const name of ["Start line","Object point"]){
        await page.locator('.field-actions [data-action="'+(name==="Start line"?"start-line":"object-point")+'"]').click();
        await page.waitForSelector("dialog.action-sheet[open]");
        assert.deepStrictEqual(await auditTargets(page),[],`tap targets in the ${name} dialog at ${width}px`);
        await page.keyboard.press("Escape");
        await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
      }
    }
    // 2. Contrast in the light, high-contrast, automatic dark and explicit dark themes at 360 px.
    await page.setViewportSize({width:360,height:800});
    for(const theme of ["standard","high-contrast","auto-dark","dark"]){
      await page.evaluate(value=>{if(value==="standard"||value==="auto-dark")localStorage.removeItem("rtk-theme");else localStorage.setItem("rtk-theme",value);},theme);
      await page.emulateMedia({colorScheme:theme==="auto-dark"?"dark":"light"});
      await reloadStatus();
      assert.strictEqual(await page.evaluate(()=>getComputedStyle(document.documentElement).colorScheme),theme==="auto-dark"||theme==="dark"?"dark":"light",`color-scheme (${theme})`);
      for(const route of routes){
        await settle(route);
        if(route==="projects/p1"){await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").click();await page.locator("dialog.project-line-sheet[open] details.kit-disclosure > summary").click();await page.waitForSelector("dialog.project-line-sheet[open] .vertex-row.warn");}
        const found=await auditContrast(page),checked=await page.evaluate(()=>window.__contrastChecked);
        assert.deepStrictEqual(found,[],`contrast on ${route} (${theme})`);
        if(route==="device/diagnostics/log"){
          for(const selector of [".log-entry.warn",".log-entry.error"])assert(await page.locator(selector).count()>0,`${selector} present in the contrast audit (${theme})`);
          const consoleBackground={standard:"rgb(238, 240, 242)","high-contrast":"rgb(255, 255, 255)","auto-dark":"rgb(13, 19, 27)",dark:"rgb(13, 19, 27)"}[theme];
          assert.strictEqual(await page.locator(".log-console").evaluate(el=>getComputedStyle(el).backgroundColor),consoleBackground,`log console background (${theme})`);
        }
        if(route==="projects/p1")assert(await page.locator(".vertex-row.warn").count()>0,`.vertex-row.warn present in the contrast audit (${theme})`);
        if(process.env.RTK_AUDIT_REPORT)console.log("contrast-checked",theme,route,checked);
      }
      // 7. The soft warning tone exists in both themes.
      assert.notStrictEqual(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue("--warn-soft").trim()),"",`--warn-soft in ${theme}`);
    }
    // 2a. An explicit light choice wins over a dark system; the legacy value "default" means automatic.
    await page.emulateMedia({colorScheme:"dark"});
    await page.evaluate(()=>localStorage.setItem("rtk-theme","light"));
    await reloadStatus();
    assert.strictEqual(await page.evaluate(()=>document.documentElement.getAttribute("data-theme")),"light","stored light sets data-theme");
    assert.strictEqual(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue("--surface").trim()),"#ffffff","light --surface under a dark system");
    assert.deepStrictEqual(await auditContrast(page),[],"contrast with light chosen under a dark system");
    await page.evaluate(()=>localStorage.setItem("rtk-theme","default"));
    await reloadStatus();
    assert.strictEqual(await page.evaluate(()=>document.documentElement.getAttribute("data-theme")),null,"stored default is automatic: no data-theme");
    await page.evaluate(()=>localStorage.removeItem("rtk-theme"));
    await page.emulateMedia({colorScheme:"light"});
    // Sign-in uses the same surface token as the rest of the app.
    const signInColors={light:"rgb(255, 255, 255)","high-contrast":"rgb(255, 255, 255)",
      "auto-dark":"rgb(24, 33, 44)",dark:"rgb(24, 33, 44)","light-on-dark-system":"rgb(255, 255, 255)"};
    const signInMeta={dark:"#18212c","light-on-dark-system":"#ffffff"};
    for(const [name,options] of [["light",{theme:null,scheme:"light"}],["high-contrast",{theme:"high-contrast",scheme:"light"}],["auto-dark",{theme:null,scheme:"dark"}],["dark",{theme:"dark",scheme:"light"}],["light-on-dark-system",{theme:"light",scheme:"dark"}]]){
      for(const viewport of [{width:390,height:800},{width:1280,height:900}]){
        const {login,errors:loginErrors}=await openLoginPage(browser,Object.assign({viewport},options));
        const label=`sign-in page (${name}, ${viewport.width}px)`;
        try{
          assert.strictEqual(await login.locator(".v2-login").evaluate(el=>getComputedStyle(el).backgroundColor),signInColors[name],label);
          if(signInMeta[name])assert.deepStrictEqual(await login.evaluate(()=>[...document.querySelectorAll('meta[name="theme-color"]')].map(meta=>meta.getAttribute("content"))),[signInMeta[name],signInMeta[name]],label);
          assert.deepStrictEqual(await auditContrast(login,".v2-login *"),[],`${label}: contrast`);
          assert((await login.evaluate(()=>window.__contrastChecked))>=8,`${label}: audit measured the page`);
          await login.locator("#v2-device-code").fill("WRONG");
          await login.locator("button[type=submit]").click();
          await login.waitForFunction(expected=>{const el=document.querySelector("#v2-login-state.notice.critical");return el&&el.textContent===expected;},require(root+"/i18n.js").dictionaries.en["login.wrong"]);
          assert.deepStrictEqual(await auditContrast(login,".v2-login *"),[],`${label}: contrast in the error state`);
          assert.deepStrictEqual(loginErrors,[],`${label}: page errors`);
        }finally{await login.close();}
      }
    }
    // 3. Visible keyboard focus.
    await reloadStatus();
    for(const route of ["status","device/display","measure/setup"]){
      await settle(route);
      assert.deepStrictEqual(await auditFocus(page,30),[],`focus indicator on ${route}`);
    }
    // 4. Nothing hides behind the sticky action bar or the mobile navigation.
    await page.setViewportSize({width:360,height:740});
    live.active_line={id:"test",name:"Route",state:"recording",recording_mode:"route",recording_sec:12};
    await reloadStatus();await page.waitForSelector(".field-actions button");
    const box=selector=>page.locator(selector).first().boundingBox();
    // At scroll 0 the bar itself must already clear the navigation (sticky cannot lift a bar that opens its container).
    await page.evaluate(()=>window.scrollTo(0,0));
    const bar=await box(".field-actions"),nav=await box(".mobile-nav");
    assert(bar.y+bar.height<=nav.y,`action bar at scroll 0 ends at ${bar.y+bar.height}, navigation starts at ${nav.y}`);
    await page.evaluate(()=>window.scrollTo(0,300));
    const scrolled=await box(".field-actions");
    assert(scrolled.y+scrolled.height<=nav.y,"action bar sticks under the navigation while scrolling");
    assert(await page.evaluate(()=>parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom))>=190,"status page reserves the action bar height");
    const buttons=page.locator(".field-actions button");
    for(let index=0;index<await buttons.count();index++){
      await buttons.nth(index).evaluate(node=>node.scrollIntoView({block:"nearest"}));
      assert(!intersects(await buttons.nth(index).boundingBox(),await box(".mobile-nav")),`action button ${index} under the navigation`);
    }
    const rows=page.locator(".condition,.context-row");
    for(let index=0;index<await rows.count();index++){
      const row=rows.nth(index);
      if(!await row.isVisible())continue;
      await row.evaluate(node=>node.scrollIntoView({block:"nearest"}));
      const rect=await row.boundingBox();
      assert(!intersects(rect,await box(".mobile-nav")),`status row ${index} under the navigation`);
      assert(!intersects(rect,await box(".field-actions")),`status row ${index} under the action bar`);
    }
    // The reserve is limited to pages that have an action bar.
    await settle("projects");
    assert(await page.evaluate(()=>parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom))<100,"routes without an action bar reserve no bar height");
    await settle("status");
    // 5. The capacity message (#45) occupies its M3 flow slot below the header. It remains
    // reachable by scrolling without covering content or navigation; Measure keeps it quiet.
    await settle("projects");
    await page.evaluate(()=>window.scrollTo(0,0));
    live.capacity={used:4000,limit:5000,remaining:1000,level:"notice",writable:true};
    const capacityDockEntry='#feedback-dock .feedback-item[data-key="capacity"]';
    await page.waitForSelector(capacityDockEntry);
    const firstBlock=await page.evaluate(()=>{const block=document.querySelector("#app-main").firstElementChild,r=block.getBoundingClientRect(),bar=document.querySelector(".app-header").getBoundingClientRect();
      const hit=(x,y)=>{const node=document.elementFromPoint(x,y);return Boolean(node&&block.contains(node));};
      return{top:r.top,headerBottom:bar.bottom,center:hit(r.left+r.width/2,r.top+Math.min(r.height,40)/2),topLeft:hit(r.left+2,r.top+2)};});
    assert(firstBlock.top>=firstBlock.headerBottom-0.5,"first content block starts below the header "+JSON.stringify(firstBlock));
    assert(firstBlock.center&&firstBlock.topLeft,"first content block stays uncovered at scroll 0 "+JSON.stringify(firstBlock));
    await page.locator(capacityDockEntry).evaluate(node=>node.scrollIntoView({block:"center"}));
    const entryBox=await box(capacityDockEntry),viewport=page.viewportSize();
    assert(entryBox.x>=0&&entryBox.y>=0&&entryBox.x+entryBox.width<=viewport.width&&entryBox.y+entryBox.height<=viewport.height,"capacity entry leaves the viewport "+JSON.stringify(entryBox));
    assert(!intersects(entryBox,await box(".mobile-nav")),"capacity entry meets the navigation");
    assert(!intersects(entryBox,await box(".app-header")),"capacity entry meets the header");
    await settle("status");
    assert.strictEqual(await page.locator('.feedback-item[data-key="capacity"]').count(),0,"no capacity entry on the measuring screen");
    live.capacity=savedCapacity;
    await page.waitForFunction(()=>document.querySelector("[data-field-capacity] .capacity-message").hidden);
    // 6. The disabled state carries a dashed border (and its visible reason), not only a colour; the stripe pattern is gone since #109.
    live.active_line=null;live.current_quality.accepted=false;
    await reloadStatus();
    await page.waitForFunction(()=>document.querySelector(".field-actions button:disabled"));
    const disabled=await page.locator(".field-actions button:disabled").first().evaluate(node=>{const style=getComputedStyle(node);return [style.backgroundImage,style.borderTopStyle];});
    assert.strictEqual(disabled[0],"none",`disabled kit button has no stripe pattern: ${disabled[0]}`);
    assert.strictEqual(disabled[1],"dashed");
    // 8. Map tools (#24-UI, #117 unit 3): four direct buttons, the layers in a menu, nothing floating over the map.
    await page.setViewportSize({width:320,height:800});
    await settle("projects/p1");
    await page.waitForSelector(".map-tools");
    await assertMapMenu(page,"a11y 320");
    assert.notStrictEqual(await page.locator(".map-layers").evaluate(node=>getComputedStyle(node).position),"absolute");
    for(const menuOpen of[false,true]){
      if(menuOpen)await page.locator(".map-menu > summary").click();
      const toolControls=page.locator(menuOpen?".map-tools .btn:visible,.map-menu .btn:visible,.map-menu summary:visible":".map-tools > .btn,.map-menu > summary"),placed=[];
      assert(await page.locator(".map-tools").evaluate(node=>node.scrollWidth<=node.clientWidth),"tool row scrolls sideways");
      for(let index=0;index<await toolControls.count();index++){
        const rect=await toolControls.nth(index).boundingBox();
        assert(rect.x>=0&&rect.x+rect.width<=320,`map tool ${index} leaves the viewport (menu open ${menuOpen})`);
        for(const other of placed)assert(!intersects(rect,other),`map tool ${index} overlaps another tool (menu open ${menuOpen})`);
        placed.push(rect);
        assert(rect.width>=47.5&&rect.height>=47.5,`map tool ${index} has a 48 px target (menu open ${menuOpen})`);
      }
    }
    await page.locator(".map-menu > summary").click();
    // 9. Map hit areas: 48 px per point and line, point before line before receiver, shapes, working layer switches.
    for(const width of [320,360,480]){
      await page.setViewportSize({width,height:800});
      await reloadStatus();await settle("projects/p1");
      await page.waitForSelector(".map-point");
      assert.strictEqual(await page.locator(".map-point").count(),2);
      assert.strictEqual(await page.locator(".map-line").count(),1);
      assert.strictEqual((await auditMapHits(page,`map ${width}px zoom 1`)).points.length,2);
      // Overlap: line end, receiver symbol and point a1 share one place; the point wins, the receiver is never hit.
      const a1=(await mapGeometry(page)).points.find(point=>point.label.endsWith(": Valve 1"));
      assert.strictEqual(await mapTargetAt(page,a1.x,a1.y),a1.label,`point a1 on top of line end and receiver at ${width}px`);
      assert.notStrictEqual(await page.evaluate(([x,y])=>{const element=document.elementFromPoint(x,y);return element&&element.closest(".map-position")?"position":"map";},[a1.x,a1.y]),"position");
      assert.strictEqual(await page.locator(".point-card").count(),0);
      await page.mouse.click(a1.x,a1.y);
      await page.waitForSelector(".point-card");
      assert.strictEqual(await page.locator("dialog.project-line-sheet").count(),0,"a click on the overlap opens the point, not the line sheet");
      // Legend: one symbol per present type, with its shape.
      assert.strictEqual(await page.locator(".map-legend .point-symbol.type-valve.shape-diamond").count(),1);
      // Layer switches hide and show their layer.
      await page.locator(".map-menu > summary").click();
      for(const [name,selector] of [["Points",".map-point"],["Lines",".map-line"],["Receiver",".map-position"]]){
        const button=page.locator(".map-layers .btn",{hasText:name}).first();
        await button.click();
        assert.deepStrictEqual(await page.locator(selector).evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).display)).then(values=>[...new Set(values)]),["none"],`${name} hidden`);
        await button.click();
        assert((await page.locator(selector).evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).display))).every(value=>value!=="none"),`${name} shown again`);
      }
      await page.locator(".map-menu > summary").click();
      // Zoom in twice: hit areas stay 48 px on screen.
      await page.locator(".map-tools .btn",{hasText:"+"}).first().click();
      await page.locator(".map-tools .btn",{hasText:"+"}).first().click();
      await page.waitForTimeout(400);
      await auditMapHits(page,`map ${width}px zoom 2`);
    }
    // Keyboard focus on a map point is drawn on the shape in the focus colour.
    await page.setViewportSize({width:360,height:800});
    await reloadStatus();await settle("projects/p1");await page.waitForSelector(".map-point");
    await page.evaluate(()=>{window.scrollTo(0,0);document.activeElement&&document.activeElement.blur();});
    let focused=false;
    for(let index=0;index<80&&!focused;index++){
      await page.keyboard.press("Tab");
      focused=await page.evaluate(()=>document.activeElement&&document.activeElement.classList.contains("map-point"));
    }
    assert(focused,"Tab reaches a map point");
    const focusStroke=await page.evaluate(()=>{const probe=document.createElement("i");probe.style.color="var(--focus)";document.body.append(probe);const want=getComputedStyle(probe).color;probe.remove();return [getComputedStyle(document.activeElement.querySelector(".map-shape")).stroke,want];});
    assert.strictEqual(focusStroke[0],focusStroke[1],"focused map point strokes its shape in the focus colour");
    // 10. Sign-out in the header (#24-UI E10): a clean page asks nothing; unsaved configuration asks first and cancelling sends nothing.
    await page.setViewportSize({width:320,height:800});
    await reloadStatus();
    for(const width of [320,360,390,480,1280]){
      await page.setViewportSize({width,height:800});
      await settle("device/display");
      await assertShellSignOut(page,`a11y ${width}`);
    }
    await page.setViewportSize({width:360,height:800});
    const deletes=since=>requestLog.slice(since).filter(entry=>entry.path==="/api/session"&&entry.method==="DELETE").length;
    await settle("device/connections/edit");
    await page.waitForSelector("form.configuration-layout");
    await page.locator('input[name="wifi_ssid"]').fill("Unsaved network");
    await page.waitForFunction(()=>document.querySelector("form.configuration-layout").dataset.dirty==="true");
    let signOutSince=requestLog.length;
    await page.locator("#view-back").click();
    await page.waitForSelector("dialog[open]");
    assert.strictEqual(await page.locator("dialog[open] h2, dialog[open] [id=sheet-title]").first().innerText(),"Discard unsaved changes?");
    await page.getByRole("button",{name:"Cancel"}).click();
    await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
    assert.strictEqual(deletes(signOutSince),0,"cancelling the sign-out sends no DELETE");
    assert.strictEqual(await page.locator('input[name="wifi_ssid"]').inputValue(),"Unsaved network","cancelling keeps the unsaved input");
    assert.strictEqual(await page.evaluate(()=>location.hash),"#device/connections/edit");
    assert.strictEqual(await page.locator("#view-back").getAttribute("href"),"/#device/connections","Back from the edit page leads to Connections");
    await page.locator("#view-back").click();
    await page.waitForSelector("dialog[open]");
    await page.getByRole("button",{name:"Discard changes"}).click();
    // #110 finding 6: the edit page's declared and rendered parent is Connections.
    await page.waitForFunction(()=>location.hash==="#device/connections");
    await page.waitForSelector('.device-page[data-ready="true"]');
    assert.strictEqual(deletes(signOutSince),0,"discarding returns to Device without signing out");
    await (await signOutControl(page)).click();
    // The mock serves the app again at "/" (the device shows the login); the reloaded app lands on Measure.
    await page.waitForFunction(()=>location.hash==="#measure"&&document.querySelector(".readiness-hero"));
    assert.strictEqual(deletes(signOutSince),1,"accepting signs out once");
    await page.locator("#sign-out").waitFor({state:"attached"});
    await settle("device");
    signOutSince=requestLog.length;
    await (await signOutControl(page)).click();
    await page.waitForFunction(()=>location.hash==="#measure"&&document.querySelector(".readiness-hero"));
    assert.strictEqual(deletes(signOutSince),1,"a clean page signs out without a question");
    assert.strictEqual(await page.locator("dialog[open]").count(),0);
    // A failed sign-out (network error, CSRF refusal) shows the error once, stays on the page and leaves no unhandled rejection.
    await page.locator("#sign-out").waitFor({state:"attached"});
    await settle("device");
    await page.evaluate(()=>{window.__rtkRejections=[];addEventListener("unhandledrejection",event=>window.__rtkRejections.push(String(event.reason&&event.reason.message||event.reason)));});
    let sessionFailure="network";
    const failSession=route=>{
      if(route.request().method()!=="DELETE")return route.fallback();
      requestLog.push({path:"/api/session",method:"DELETE",body:""});
      return sessionFailure==="network"?route.abort("failed"):route.fulfill({status:403,contentType:"application/json",body:JSON.stringify({error:"csrf"})});
    };
    await page.route("http://local.test/api/session",failSession);
    try{
      const refused=require(root+"/i18n.js").dictionaries.en["ui.action_refused_reload"];
      for(const [failure,text] of [["network",null],["csrf",refused]]){
        sessionFailure=failure;signOutSince=requestLog.length;
        await (await signOutControl(page)).click();
        await page.waitForFunction(()=>document.querySelector(".feedback-item.critical"),null,{timeout:3000})
          .catch(()=>assert.fail(`sign-out ${failure}: no visible error`));
        assert.strictEqual(deletes(signOutSince),1,`sign-out ${failure}: one DELETE`);
        // S1 fix wave B4: the pending sign-out shows its own running line; read the refusal once the sign-out has settled.
        await page.waitForFunction(()=>![...document.querySelectorAll("#sign-out,[data-shell-signout]")].some(node=>node.disabled)&&!document.querySelector("#shell-lock").textContent,null,{timeout:3000});
        if(text)assert((await page.locator(".feedback-item.critical").first().innerText()).includes(text),`sign-out ${failure}: the refusal text`);
        assert.strictEqual(await page.evaluate(()=>location.hash),"#device",`sign-out ${failure}: the page stays`);
        assert.deepStrictEqual(await page.evaluate(()=>window.__rtkRejections),[],`sign-out ${failure}: no unhandled rejection`);
        await page.evaluate(()=>document.querySelectorAll(".feedback-item.critical").forEach(node=>node.remove()));
      }
    }finally{await page.unroute("http://local.test/api/session",failSession);}
    // 11. A lost session over unsaved configuration (#24, Codex P2): the app asks before the sign-in redirect, so the
    // browser's leave prompt cannot cancel a redirect the page already counts as started. Cancel keeps the page usable.
    const enText=require(root+"/i18n.js").dictionaries.en;
    let expireLive=0;
    const unloadPrompts=[],onDialog=dialog=>{unloadPrompts.push(dialog.type());dialog.dismiss().catch(()=>{});};
    const expireOnce=route=>{if(expireLive<=0)return route.fallback();expireLive-=1;
      return route.fulfill({status:401,contentType:"application/json",body:JSON.stringify({error:"admin_session_required",message:"Sign in again."})});};
    const question=async label=>{await page.waitForSelector("dialog[open]",{timeout:10000}).catch(()=>assert.fail(label+": no question before the sign-in redirect, prompts "+JSON.stringify(unloadPrompts)));
      assert.strictEqual(await page.locator("dialog[open] #sheet-title").innerText(),"Discard unsaved changes?",label+": title");
      assert.strictEqual(await page.locator("dialog[open] p.muted").first().innerText(),enText["ui.sign_in_unsaved"],label+": text");};
    page.on("dialog",onDialog);
    await page.route("http://local.test/api/ui/live",expireOnce);
    try{
      await settle("device/connections/edit");
      await page.waitForSelector("form.configuration-layout");
      await page.locator('input[name="wifi_ssid"]').fill("Unsaved network");
      await page.waitForFunction(()=>document.querySelector("form.configuration-layout").dataset.dirty==="true");
      expireLive=1;
      await question("cancel");
      await page.locator("dialog[open]").getByRole("button",{name:"Cancel"}).click();
      await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      await page.waitForTimeout(500);
      assert.deepStrictEqual(unloadPrompts,[],"cancel: no browser leave prompt");
      assert(!new URL(page.url()).searchParams.has("return"),"cancel: no sign-in redirect "+page.url());
      assert.strictEqual(await page.evaluate(()=>location.hash),"#device/connections/edit","cancel: the page stays");
      assert.strictEqual(await page.locator('input[name="wifi_ssid"]').inputValue(),"Unsaved network","cancel: the unsaved input stays");
      assert.strictEqual(await page.locator("form.configuration-layout").getAttribute("data-dirty"),"true","cancel: the form stays guarded");
      assert.strictEqual(await page.evaluate(()=>Boolean(history.state&&history.state.rtkSheet)),false,"cancel: the question left no sheet entry");
      // The next poll that answers 401 right after Cancel does not ask again (30 s pause) and does not leave.
      expireLive=1;
      for(let index=0;index<100&&expireLive>0;index++)await page.waitForTimeout(100);
      assert.strictEqual(expireLive,0,"cancel: a second poll was answered with 401");
      await page.waitForTimeout(500);
      assert.strictEqual(await page.locator("dialog[open]").count(),0,"cancel: a 401 poll in the pause asks nothing");
      assert(!new URL(page.url()).searchParams.has("return"),"cancel: a 401 poll in the pause does not leave");
      assert.strictEqual(await page.locator("form.configuration-layout").getAttribute("data-dirty"),"true","cancel: still guarded after the second 401");
      // The page stays usable: a sheet closed with its button takes its entry back, and Back closes an open sheet.
      await page.locator("#view-back").click();
      await page.waitForSelector("dialog[open]");
      await page.locator("dialog[open]").getByRole("button",{name:"Cancel"}).click();
      await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet),null,{timeout:3000}).catch(()=>assert.fail("cancel: a closed sheet left its history entry"));
      await page.locator("#view-back").click();
      await page.waitForSelector("dialog[open]");
      await page.goBack();
      await page.waitForFunction(()=>!document.querySelector("dialog[open]"),null,{timeout:3000}).catch(()=>assert.fail("cancel: Back does not close the sheet"));
      assert.strictEqual(await page.evaluate(()=>location.hash),"#device/connections/edit","cancel: Back closed only the sheet");
      await page.locator("#view-back").click();
      await page.waitForSelector("dialog[open]");
      await page.locator("dialog[open]").getByRole("button",{name:"Cancel"}).click();
      await page.waitForFunction(()=>!document.querySelector("dialog[open]"));
      assert.strictEqual(await page.evaluate(()=>location.hash),"#device/connections/edit","cancel: the link guard still asks");
      // Confirm, still in the pause: the user's explicit configuration save gets a 401 and asks at once;
      // confirm releases the guard for this navigation, the redirect reaches the sign-in page with the return target.
      let expireAuth=1;
      const expireAuthOnce=route=>{if(route.request().method()!=="PUT"||expireAuth<=0)return route.fallback();expireAuth-=1;
        return route.fulfill({status:401,contentType:"application/json",body:JSON.stringify({error:"admin_session_required",message:"Sign in again."})});};
      await page.route("http://local.test/api/config**",expireAuthOnce);
      await page.locator('input[name="wifi_pass"]').fill("synthetic-unsaved-password");
      assert(await page.locator("form.configuration-layout").evaluate(form=>form.checkValidity()),"the explicit write satisfies native field validation");
      await page.getByRole("button",{name:enText["ntrip.save_connect"],exact:true}).click();
      await page.getByRole("button",{name:enText["ui.guided_save_later"],exact:true}).click();
      await page.waitForFunction(()=>{const title=document.querySelector("dialog[open] #sheet-title");return title&&title.textContent==="Discard unsaved changes?";},null,{timeout:10000})
        .catch(()=>assert.fail("confirm: the user's write in the pause does not ask"));
      assert.strictEqual(expireAuth,0,"confirm: the write was answered with 401");
      await question("confirm");
      await page.locator("dialog[open]").getByRole("button",{name:enText["ui.sign_in_again"]}).click();
      await page.waitForURL(url=>new URL(url).searchParams.has("return"),{timeout:10000});
      assert.strictEqual(new URL(page.url()).searchParams.get("return"),"/#device/connections/edit","confirm: return target");
      await page.waitForSelector(".readiness-hero");
      assert.deepStrictEqual(unloadPrompts,[],"confirm: no browser leave prompt");
    }finally{page.off("dialog",onDialog);await page.unroute("http://local.test/api/ui/live",expireOnce);await page.unroute("http://local.test/api/config**").catch(()=>{});}
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("a11y-browser=ok");return;
  }
  if(process.argv.includes("--i18n-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const dictionaries=require(root+"/i18n.js"),de=dictionaries.v2de;
    // User data that equals a dictionary entry stays verbatim in German; the literals around it stay German.
    tracking.projects.push({id:"p3",name:"Log",line_count:0,point_count:0,created_at:700,updated_at:700});
    mockBoard.mapLineName="Cancel";
    mockBoard.lineWarnings=["line_has_no_horizontal_length"];
    await page.evaluate(()=>localStorage.setItem("rtk-language","de"));
    await page.reload();
    await page.waitForSelector(".readiness-hero");
    await go(page,"projects",".project-list");
    assert.deepStrictEqual(await page.locator(".project-card b").allInnerTexts(),["Project","Archive","Log"]);
    assert.strictEqual(await page.locator(".project-card b",{hasText:/^Log$/}).count(),1,"project list shows the name Log verbatim");
    await go(page,"projects/p1",".map-workspace");
    assert.deepStrictEqual(await page.locator(".line-row b").allInnerTexts(),["Cancel"],"line list shows the name Cancel verbatim");
    await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").first().click();
    await page.waitForSelector("dialog.project-line-sheet[open] .notice");
    assert.strictEqual(await page.locator("dialog.project-line-sheet[open] h2").innerText(),"Cancel");
    assert.strictEqual(await page.locator("dialog.project-line-sheet[open] .notice").first().innerText(),dictionaries.dictionaries.de["survey.line_has_no_horizontal_length"],"line warning is translated");
    await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
    for(const [route,literals,ready="#app-main > *"] of [["status",["Satellites"]],["device/access",["NMEA over TCP","Device code","BLE pairing PIN","Stream key","Rotate stream key"],".stream-details .stream-key"],["device/diagnostics/console",["Send"]]]){
      await go(page,route,"#app-main > *");
      if(route==="device/access")await openAccessDetails(page,ready);
      await page.waitForSelector(ready,{state:"attached"});
      const text=await page.locator("#app-main").evaluate(node=>node.textContent);
      for(const literal of literals)assert(text.includes(de[literal]),`${route}: ${literal} stays German`);
    }
    await go(page,"device/diagnostics/log",".search-input");
    assert.strictEqual(await page.locator(".search-input").getAttribute("aria-label"),de["Search log"]);
    // #24-UI Task 6: Maintenance and the expert pages of Diagnostics are German too.
    await go(page,"device/maintenance",".maintenance-layout");
    const maintenanceText=await page.locator(".maintenance-layout").innerText(),deDict=dictionaries.dictionaries.de;
    for(const key of ["ui.maintenance_backup_title","maint.connections","maint.credentials","ui.rules_title","ui.method_title","ui.route_field_setup","ui.antenna_height_short","ui.frame_short","ui.reference_frame_epoch","maint.stakeout","maint.private","maint.excluded","maint.backup","ui.guided_backup_restore","ui.maintenance_restart_title","maint.restart_scope","maint.restart_reason","ui.device_restart"])
      assert(maintenanceText.includes(deDict[key]),`maintenance: ${key} is German`);
    await go(page,"device/diagnostics/field",".field-diagnostics-card");
    assert.deepStrictEqual(await page.locator("[role=tab]").evaluateAll(tabs=>tabs.map(tab=>tab.firstElementChild.textContent)),[de["Log"],"RTCM",de["Field diagnostics"]],"diagnostic tabs are labelled in German; RTCM remains its technical abbreviation");
    assert((await page.locator(".diagnostic-facts summary").innerText()).includes(deDict["diag.expert"]),"diagnostic expert details are labelled in German");
    await go(page,"device/diagnostics/console",".module-console");
    // #24-UI: the old settings link lands on the display page; switching the language there changes the header button and the three areas.
    await go(page,"device/display",".settings-layout");
    assert.strictEqual(await page.evaluate(()=>location.hash),"#device/display");
    const deText=dictionaries.dictionaries.de,enText=dictionaries.dictionaries.en;
    const headerState=()=>page.evaluate(()=>{const button=document.querySelector("#sign-out");return{aria:button.getAttribute("aria-label"),title:button.title,label:button.querySelector(".header-action-label").textContent,nav:[...document.querySelectorAll("#mobile-nav a")].map(link=>link.querySelector("span:last-child").textContent).join(" · ")};});
    assert.deepStrictEqual(await headerState(),{aria:deText["ui.sign_out"],title:deText["ui.sign_out"],label:deText["ui.sign_out"],nav:[deText["shell.nav_field"],deText["app.projects"],deText["app.device"]].join(" · ")},"German header button and areas");
    assert.notStrictEqual(deText["ui.sign_out"],enText["ui.sign_out"],"the sign-out label is translated");
    await page.locator('[data-card="language"] [role="radio"]').filter({hasText:/^English$/}).click();
    await page.waitForFunction(()=>document.querySelector("#sign-out").getAttribute("aria-label")==="Sign out");
    assert.deepStrictEqual(await headerState(),{aria:enText["ui.sign_out"],title:"Sign out",label:"Sign out",nav:[enText["shell.nav_field"],enText["app.projects"],enText["app.device"]].join(" · ")},"English header button and areas");
    assert.strictEqual(await page.locator('.settings-layout [data-card="session"]').count(),0,"the session card is gone");
    assert.strictEqual(await page.locator(".settings-layout .display-note").innerText(),enText["display.scope_http"]+" "+enText["display.method_hint"]);
    assert.strictEqual(await page.locator(".settings-layout .kit-callout").count(),0,"one sentence instead of callouts");
    await page.locator('[data-card="language"] [role="radio"]').filter({hasText:/^Deutsch$/}).click();
    await page.waitForFunction(()=>document.querySelector("#sign-out").getAttribute("aria-label")==="Abmelden");
    assert.strictEqual(await page.locator(".settings-layout .display-note").innerText(),deText["display.scope_http"]+" "+deText["display.method_hint"]);
    // Part 2: remaining literals, attributes, plural, composed prose and templates that carry user data.
    const german=dictionaries.dictionaries,
      fill=(template,values)=>template.replace(/\{(\w+)\}/g,(_,key)=>values[key]);
    const settleRoute=async route=>{await go(page,route,"#app-main > *");await page.waitForTimeout(300);};
    const openStatus=async(selector=".field-actions button:not([disabled])")=>{await page.evaluate(()=>{location.hash="status";});await page.reload();await page.waitForSelector(selector);};
    // Phrase scan: no English phrase of the dictionaries may remain on a German screen.
    const never=new Set(["+ corrections","conditions already met"]),phrases=new Set();
    const longestFixed=value=>String(value).split(/\{\w*\}/).sort((a,b)=>b.length-a.length)[0].trim();
    const consider=(english,translated)=>{const fixed=longestFixed(english);if(fixed.split(/\s+/).length>=2&&fixed.length>=8&&translated&&translated!==english&&!translated.includes(fixed)&&!never.has(fixed))phrases.add(fixed);};
    Object.entries(de).forEach(([key,value])=>consider(key,value));
    Object.entries(german.en).forEach(([key,value])=>consider(value,german.de[key]));
    assert(phrases.size>150,"phrase candidates were collected");
    const screenText=()=>page.evaluate(()=>{const roots=[document.querySelector("#app-main"),document.querySelector("#live-state"),...document.querySelectorAll("dialog[open]")].filter(Boolean);return roots.map(root=>[root,...root.querySelectorAll("[placeholder],[aria-label],[title]")].map(node=>[node===root?root.textContent:"",node.getAttribute("placeholder"),node.getAttribute("aria-label"),node.getAttribute("title")].filter(Boolean).join("\n")).join("\n")).join("\n");});
    const scan=async context=>{const text=await screenText();assert.deepStrictEqual([...phrases].filter(phrase=>text.includes(phrase)),[],`${context}: English phrases on a German screen`);};
    // The checklist is always six open rows, labelled in German; the hero names the first server reason.
    live.current_quality.accepted=false;live.current_fix=Object.assign({},live.current_fix,{qual:1,fix_status_text:"GPS_FIX"});live.rtcm=Object.assign({},live.rtcm,{epoch_age_sec:null});
    await openStatus(".readiness-hero");await page.waitForSelector(".condition",{state:"attached"});
    assert.strictEqual(await page.locator(".condition").count(),6);
    assert.strictEqual(await page.locator("details.passed-conditions").count(),0);
    assert.strictEqual(await page.locator('.condition[data-gate="corrections"] b').textContent(),german.de["ui.gate_row_corrections"]);
    const firstReason=fixtureReasons(live.current_fix,live.current_quality.limits)[0];
    assert.strictEqual(await page.locator(".field-reason").innerText(),german.de["gate."+firstReason].replace("{fix}","GPS FIX"),"hero subtitle names the first server reason in German");
    live.current_quality.accepted=true;live.current_fix=Object.assign({},live.current_fix,{qual:4,fix_status_text:"RTK_FIXED",correction_age_sec:1.2});
    await openStatus();
    await scan("status");
    for(const name of ["Start line","Object point"]){
      await clickMeasureAction(page,name==="Object point"?german.de["measure.point"]:de[name]);
      await page.waitForSelector("dialog.action-sheet[open]");
      await scan(`${name} dialog`);
      if(name==="Start line")assert.strictEqual(await page.locator('dialog.action-sheet input[name="name"]').getAttribute("placeholder"),de["e.g. Water line 01"],"modal placeholder");
      await page.keyboard.press("Escape");
      await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
    }
    for(const route of ["measure/setup","projects","projects/p1","device","device/diagnostics/rtcm","device/access","device/diagnostics/log","device/display","device/connections/edit","device/diagnostics","device/diagnostics/console","device/maintenance"]){
      await settleRoute(route);
      if(route==="device/access")await openAccessDetails(page,".label-grid");
      if(route==="projects/p1"){await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").first().click();await page.waitForSelector(".point-card");}
      await scan(route);
    }
    // Attributes: each one is the German text of its literal.
    await settleRoute("device/diagnostics/console");
    assert.strictEqual(await page.getByLabel(de["GNSS command"],{exact:true}).count(),1,"console command input keeps its translated accessible label");
    for(const [route,selector,attribute,key] of [["projects/p1",".map-panel select","aria-label","Filter object points"],["projects/p1","svg.survey-map","aria-label","Survey map with surveyed lines, object points and receiver position"],["device/diagnostics/log",".search-input","placeholder","Search log — e.g. WIFI"]]){
      await settleRoute(route);
      assert.strictEqual(await page.locator(selector).first().getAttribute(attribute),de[key],`${route} ${selector} ${attribute}`);
    }
    // #119: the connections page takes its placeholders from the dictionary (kit word for a stored secret).
    await settleRoute("device/connections/edit");
    assert.deepStrictEqual([await page.locator('input[name="wifi_pass"]').getAttribute("placeholder"),await page.locator('textarea[name="wifi_networks"]').getAttribute("placeholder")],[german.de["kit.stored"],german.de["ntrip.networks_placeholder"]],"connections placeholders");
    await settleRoute("measure/setup");
    assert.strictEqual(await page.locator(".measurement-choice").getAttribute("aria-label"),german.de["ui.method_title"],"method choice label");
    await settleRoute("device/access");await openAccessDetails(page,".qr-graphic svg");
    assert.deepStrictEqual(await page.locator(".qr-graphic").evaluateAll(nodes=>nodes.map(node=>node.getAttribute("aria-label"))),[de["Portal QR code"],de["Wi-Fi QR code"]],"QR code labels");
    assert((await page.locator(".label-sheet").textContent()).includes(de["Direct web portal"]),"label sheet in German");await closeSheet(page);
    // Line end: the template carries the raw line name, a translated count and the number.
    live.active_line={id:"l9",name:"Cancel",vertex_count:3,length_m:2.5,state:"recording",recording_sec:12};
    await openStatus();
    await page.locator('.field-actions [data-action="finish-line"]').click();
    await page.waitForSelector("dialog.action-sheet[open]");
    assert.strictEqual(await page.locator("dialog.action-sheet .kit-sheet-content>p").innerText(),fill(de["{name} · {points} · {length} m. Recording cannot be resumed after finishing."],{name:"Cancel",points:`3 ${de["line points"]}`,length:"2,5"}),"line end description");
    await scan("Finish line dialog");
    await page.keyboard.press("Escape");
    await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
    // Undo (#112 B3): the last point card names the kind of point, keeps the label and carries its own Undo (immediate, no
    // dialog; the dialog of the stale fallback is covered by the feedback suite).
    live.active_line=null;
    for(const [candidate,kind] of [[{kind:"asset",label:"Valve 1"},de["Object point"]],[{kind:"vertex",label:"V-3"},german.de["measure.line_point"]]]){
      live.undo_candidate=candidate;
      await openStatus();
      const card=page.locator("[data-field-last]");
      await card.waitFor({state:"visible"});
      assert.strictEqual(await card.locator(".field-last-row b").first().innerText(),candidate.label,"last point label");
      assert.strictEqual(await card.locator(".field-last-row p").first().innerText(),kind,"last point kind in German");
      assert.strictEqual(await card.locator("button[data-feedback-write]").innerText(),german.de["ui.undo_point"],"card Undo in German");
      await scan("Last point card "+candidate.kind);
    }
    delete live.undo_candidate;
    // Name check in the object point dialog.
    await page.locator('.field-actions [data-action="object-point"]').click();
    await page.waitForSelector("dialog.asset-sheet[open]");
    const nameInput=page.locator('dialog.asset-sheet input[name="name"]'),nameHint=page.locator('dialog.asset-sheet input[name="name"] + small');
    assert.strictEqual(await nameInput.getAttribute("placeholder"),de["Optional"]);
    assert.strictEqual(await nameHint.innerText(),de["Optional"]);
    await nameInput.fill("Valve 1");
    await page.waitForFunction(text=>document.querySelector('dialog.asset-sheet input[name="name"] + small').textContent===text,fill(de["Already used: {name}"],{name:"Valve 1"}));
    await nameInput.fill("Neu 7");
    await page.waitForFunction(text=>document.querySelector('dialog.asset-sheet input[name="name"] + small').textContent===text,de["Available"]);
    await nameInput.fill("");
    assert.strictEqual(await nameHint.innerText(),de["Optional"]);
    await page.keyboard.press("Escape");
    await page.waitForFunction(()=>!document.querySelector("dialog.asset-sheet"));
    // Control row on the project detail names the control point verbatim.
    await settleRoute("projects/p1");
    assert.strictEqual(await page.locator(".control-list .data-row span").first().innerText(),fill(de["Control · {name}"],{name:"C1"}),"control row");
    // Toasts that carry a project name come from a translated template.
    await settleRoute("projects");
    await page.locator('[data-project-menu="p3"]').click();
    await page.locator('dialog.project-menu-sheet[open] [data-project-action="delete"]').click();
    await page.waitForSelector("dialog.action-sheet[open]:not(.project-menu-sheet)");
    await scan("Delete project dialog");
    await page.locator('dialog.action-sheet input[name="confirm"]').fill("Log");
    await page.locator("dialog.action-sheet").getByRole("button",{name:de["Delete project"]}).click();
    await page.waitForSelector(".feedback-item .feedback-text");
    assert.strictEqual(await page.locator(".feedback-item .feedback-text").first().innerText(),fill(de["Project “{name}” deleted"],{name:"Log"}),"delete message");
    // Numbers follow the language: a decimal mark of the form "1.5 m" must not survive in the measurement areas,
    // while the exact coordinates and the position line keep their locale independent form.
    live.active_line=null;
    await openStatus();
    await page.waitForFunction(()=>document.querySelector(".readiness-hero .kit-metric b")?.textContent==="0,200");
    const numberScan=async context=>{
      const leaks=await page.evaluate(()=>[...document.querySelectorAll(".readiness-hero, .conditions, #live-state, [data-field-capacity], .measurement-sheet")]
        .flatMap(root=>[root,...root.querySelectorAll("*")].filter(node=>!node.closest(".gate-softened")&&!node.closest("[data-field-position]")&&node.childElementCount===0).map(node=>node.textContent))
        .filter(value=>/\d\.\d+\s?(m|s)\b/.test(value)));
      assert.deepStrictEqual(leaks,[],`${context}: English decimal mark in a measurement area`);
    };
    await numberScan("status");
    assert.strictEqual(await page.locator(".readiness-hero .kit-metric b").first().innerText(),"0,200","native horizontal value uses the German decimal comma");
    assert.strictEqual(await page.locator(".readiness-hero .kit-metric>span").first().innerText(),"H 1σ (m)","native metric retains the metre unit in its label");
    assert.deepStrictEqual(await page.locator(".readiness-hero .kit-metric b").evaluateAll(nodes=>nodes.map(node=>node.textContent).filter(value=>/\d\.\d/.test(value))),[],"all native metric numbers use German decimal marks");
    // #112 B1 (plan b, R-9 Q7): fixedText is gone; the altitude of the position line follows the language (fmt).
    assert(/\b100,000 m\b/.test(await page.locator("[data-field-position]").textContent()),"position line shows the altitude as 100,000 m");
    await settleRoute("device/diagnostics/rtcm");
    await numberScan("device/diagnostics/rtcm");
    await settleRoute("projects/p1");
    await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").first().click();
    await page.waitForSelector(".point-card");
    const pointText=await page.locator(".point-card").innerText();
    // #117 unit 2 (hand-over from #111): every digit stays, with the German decimal mark on a German page.
    assert(pointText.includes("50,00000000")&&pointText.includes("8,00000000")&&!/\d\.\d{3,}/.test(pointText),"point detail keeps the exact coordinates, with the German decimal mark: "+pointText);
    // Part 3: a rejected device code on the German login page shows the German error and unlocks the form again.
    const {login,errors:loginErrors}=await openLoginPage(browser,{lang:"de"});
    await login.locator("#v2-device-code").fill("WRONG");
    await login.locator("button[type=submit]").click();
    await login.waitForFunction(text=>document.querySelector("#v2-login-state.notice.critical")?.textContent===text,german.de["login.wrong"]);
    assert.strictEqual(await login.locator("button[type=submit]").isDisabled(),false,"submit unlocks after a rejected code");
    assert.deepStrictEqual(loginErrors,[]);
    await login.close();
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("i18n-browser=ok");return;
  }
  if(process.argv.includes("--label-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const version=/ASSET_VERSION\s*=\s*"([^"]+)"/.exec(fs.readFileSync(root+"/assets.py","utf8"))[1];
    assert.notStrictEqual(version,"15.1.0");
    const hotspot=()=>page.locator(".label-card").filter({has:page.locator("h2",{hasText:"Device hotspot"})});
    // #118 E2 (R-119 Q11): the old label link lands in the access section; the label with its QR codes is a sheet opened from there.
    const labelSheet=async()=>{await page.waitForSelector('.device-page[data-ready="true"]');await page.locator('[data-section="access"]').getByRole("button",{name:await page.evaluate(()=>RtkI18n.t("device.label_sheet"))}).click();await page.waitForSelector(".label-sheet .label-grid");};
    await go(page,"device/access",'.device-page[data-ready="true"]');await labelSheet();
    assert.strictEqual(await page.evaluate(()=>location.hash),"#device/access");
    assert.strictEqual(await page.locator('dialog.label-sheet[open] .label-grid').count(),1,"QR codes in the label sheet");
    const card=hotspot();
    assert((await card.innerText()).includes("RTK-1A2B-SETUP"),"hotspot card shows the SSID from wifi_qr");
    assert.strictEqual(await card.locator(".qr-graphic svg").count(),1,"hotspot QR is drawn");
    assert.strictEqual(await page.locator("dialog.label-sheet .sheet-actions button").filter({hasText:await page.evaluate(()=>RtkI18n.t("device.print"))}).isDisabled(),false,"print with both QR codes");
    const text=await page.locator('.label-sheet').innerText();
    assert(!text.includes("CODE"),"the device code is not shown as text on the label");
    assert(!text.includes("PASS")&&!text.includes("WORD"),"password never appears as text");
    assert(!(await page.locator("#app-main").textContent()).includes("WORD"),"password never appears on the page");
    assert.strictEqual(await page.locator(`script[src="/qr.js?v=${version}"]`).count(),1);
    // Close first: a reload on the sheet's own history entry keeps its rtkSheet tag, and the canonical hash adds no clean entry.
    await closeSheet(page);
    mockBoard.labelWifiQr="WIFI:T:WPA;S:;P:;;";
    await page.reload();
    await go(page,"device/access",'.device-page[data-ready="true"]');await labelSheet();
    const empty=hotspot();
    assert.strictEqual(await empty.locator(".qr-graphic svg").count(),0,"no QR from an empty SSID");
    assert.strictEqual(await empty.locator(".notice.warn").count(),1);
    assert.strictEqual(await page.locator(".label-grid .qr-graphic svg").count(),1,"portal QR only");
    // Print waits for both QR codes (S40 §3.1): without the hotspot QR it stays disabled and says why.
    const print=page.locator("dialog.label-sheet .sheet-actions button").filter({hasText:await page.evaluate(()=>RtkI18n.t("device.print"))});
    assert.strictEqual(await print.isDisabled(),true,"print stays disabled without the hotspot QR");
    assert((await print.innerText()).includes(await page.evaluate(()=>RtkI18n.t("ui.hotspot_unconfigured"))),"the missing hotspot is the visible reason");
    mockBoard.labelWifiQr="WIFI:T:WPA;S:RTK-1A2B-SETUP;P:PASS\\;WORD;;";
    await closeSheet(page);await page.waitForFunction(()=>!document.querySelector("dialog.label-sheet"));
    await testConnections(page);
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("label-browser=ok");return;
  }
  if(process.argv.includes("--log-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    // #71 retained-log counts are part of /status; this INFO-only fixture reports its actual retained rows.
    await page.route("http://local.test/status",route=>route.fulfill({contentType:"application/json",body:JSON.stringify({...status,log_counts:{total:mockBoard.logAll.length,error:0,warn:0}})}));
    // The header badge is the only place a connection state shows: record every text it had and every error form.
    await page.evaluate(()=>{
      window.__badge=[];window.__liveErrors=0;
      const badge=document.querySelector("#live-state");
      new MutationObserver(()=>{window.__badge.push(badge.textContent);if(badge.classList.contains("error"))window.__liveErrors+=1;}).observe(badge,{attributes:true,childList:true,subtree:true,characterData:true});
    });
    const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const idle=async()=>{while(mockBoard.logInFlight>0)await page.waitForTimeout(20);};
    // One manual refresh: the click, the answer from the fixture and a short pause for the DOM update.
    const refreshOnce=async()=>{
      const before=mockBoard.logRequests;
      await page.getByRole("button",{name:"Load now"}).click();
      while(mockBoard.logRequests===before)await page.waitForTimeout(20);
      await idle();
      await page.waitForTimeout(150);
      await settle();
    };
    const setAuto=async on=>{
      const button=page.locator(".log-head [role=switch]");
      if((await button.getAttribute("aria-checked"))!==String(on))await button.click();
    };
    const gap=()=>page.evaluate(()=>{const box=document.querySelector(".log-console");return box.scrollHeight-box.scrollTop-box.clientHeight;});
    const entryCount=()=>page.locator(".log-entry").count();
    const domMessages=()=>page.evaluate(()=>[...document.querySelectorAll(".log-entry code")].map(node=>node.textContent));
    const ringMessages=()=>mockBoard.logAll.slice(-1000).map(item=>item.message);
    // First entry whose bottom edge lies below the top of the console, with its offset to the console.
    const topEntry=()=>page.evaluate(()=>{
      const box=document.querySelector(".log-console").getBoundingClientRect();
      const node=[...document.querySelectorAll(".log-entry")].find(item=>item.getBoundingClientRect().bottom>box.top);
      return{text:node.querySelector("code").textContent,top:node.getBoundingClientRect().top-box.top};
    });
    const scrollTo=async (fraction,pixels)=>{
      await page.evaluate(([f,px])=>{const box=document.querySelector(".log-console");box.scrollTop=px!=null?px:(box.scrollHeight-box.clientHeight)*f;},[fraction,pixels]);
      await settle();
    };
    const logDownloads=[];page.on("download",download=>logDownloads.push(download));
    const exportLines=async()=>{
      const before=logDownloads.length;
      await page.getByRole("button",{name:"Download filtered",exact:true}).click();
      const dialog=page.getByRole("dialog");await dialog.waitFor();
      assert((await dialog.innerText()).includes("rtk-log-filtered.txt"),"confirmation names the actual filtered file");
      assert.strictEqual(logDownloads.length,before,"no file downloads before confirmation");
      const [download]=await Promise.all([page.waitForEvent("download"),dialog.getByRole("button",{name:"Download",exact:true}).click()]);
      await dialog.waitFor({state:"detached"});
      assert.strictEqual(logDownloads.length,before+1,"one download per confirmation");
      return fs.readFileSync(await download.path(),"utf8").split("\n").filter(line=>line.length>0);
    };
    const counterText=()=>page.locator(".diag-log-count").innerText();
    const assertRing=async context=>{
      const ring=ringMessages();
      assert.deepStrictEqual(await domMessages(),ring,`${context}: displayed entries equal the ring`);
      assert(ring.length<=1000,`${context}: ring bounded`);
      assert((await counterText()).startsWith(`${ring.length} / `),`${context}: counter ${await counterText()}`);
    };
    mockBoard.logAll=[];mockBoard.logInitial=200;
    await go(page,"device/diagnostics/log",".log-console");
    await setAuto(false);

    // 1. Stay at the bottom while new entries arrive.
    await scrollTo(1);
    assert(await gap()<=2,"starts at the bottom");
    const bottomBefore=await page.evaluate(()=>document.querySelector(".log-console").scrollTop);
    mockBoard.logBurst=3;
    await refreshOnce();await refreshOnce();
    assert(await gap()<=2,"still at the bottom");
    assert((await page.evaluate(()=>document.querySelector(".log-console").scrollTop))>bottomBefore,"scrolled further down");
    assert.strictEqual((await domMessages()).at(-1),"entry "+(mockBoard.logAll.length-1),"last node is the newest entry");

    // 2. Existing nodes survive an append.
    await scrollTo(0.5);
    await page.evaluate(()=>{
      const box=document.querySelector(".log-console").getBoundingClientRect();
      [...document.querySelectorAll(".log-entry")].find(item=>item.getBoundingClientRect().bottom>box.top).dataset.probe="1";
    });
    const before2=await entryCount();
    await refreshOnce();
    assert.strictEqual(await page.evaluate(()=>document.querySelector('[data-probe="1"]').isConnected),true,"marked node is the same object");
    assert.strictEqual(await entryCount(),before2+3,"three nodes appended");

    // 3. The reading position holds over three refreshes.
    await scrollTo(0,100);
    const held=await topEntry();
    await refreshOnce();await refreshOnce();await refreshOnce();
    const heldAfter=await topEntry();
    assert.strictEqual(heldAfter.text,held.text,"same entry on top");
    assert(Math.abs(heldAfter.top-held.top)<=2,`position held (${held.top} -> ${heldAfter.top})`);

    // 4. Overflow with the anchor staying in the ring: entries above the viewport fall out.
    mockBoard.logBurst=900-mockBoard.logAll.length;
    await refreshOnce();
    assert.strictEqual(await entryCount(),900,"ring filled to 900");
    await scrollTo(0.6);
    const anchor=await topEntry(),anchorIndex=ringMessages().indexOf(anchor.text);
    assert(anchorIndex>=60,`anchor ${anchor.text} sits deep enough in the ring (${anchorIndex})`);
    await page.evaluate(()=>{
      const box=document.querySelector(".log-console").getBoundingClientRect();
      [...document.querySelectorAll(".log-entry")].find(item=>item.getBoundingClientRect().bottom>box.top).dataset.probe="2";
    });
    mockBoard.logBurst=150;
    await refreshOnce();
    await settle();
    const anchorAfter=await topEntry();
    assert.strictEqual(anchorAfter.text,anchor.text,"anchor entry stays on top after the overflow");
    assert(Math.abs(anchorAfter.top-anchor.top)<=2,`anchor position held (${anchor.top} -> ${anchorAfter.top})`);
    assert.strictEqual(await page.evaluate(()=>document.querySelector('[data-probe="2"]').isConnected),true,"anchor node is the same object");
    assert.strictEqual(await entryCount(),1000,"1000 nodes");
    assert((await counterText()).startsWith("1000 / "),"counter shows 1000");
    await assertRing("overflow");

    // 4b. The anchor itself is evicted: the first remaining entry takes its place.
    await scrollTo(0,60);
    mockBoard.logBurst=300;
    await refreshOnce();
    await settle();
    const evicted=await page.evaluate(()=>{
      const box=document.querySelector(".log-console").getBoundingClientRect(),first=document.querySelector(".log-entry");
      return{text:first.querySelector("code").textContent,top:first.getBoundingClientRect().top-box.top};
    });
    assert.strictEqual(evicted.text,ringMessages()[0],"first node is the oldest ring entry");
    assert(Math.abs(evicted.top)<=2,`first remaining entry at the top of the console (${evicted.top})`);
    assert(await gap()>100,"evicted anchor does not jump to the bottom");
    await assertRing("evicted anchor");

    // 5. Export equals the current ring.
    const lines=await exportLines();
    assert.strictEqual(lines.length,1000,"export has one line per ring entry");
    assert(lines[0].endsWith(ringMessages()[0])&&lines.at(-1).endsWith(ringMessages().at(-1)),"export spans oldest to newest");

    // 4c. One answer with more than 1000 entries: only entries that stay in the ring get nodes.
    await page.evaluate(()=>{
      window.__added=0;
      new MutationObserver(records=>records.forEach(record=>record.addedNodes.forEach(node=>{if(node.classList&&node.classList.contains("log-entry"))window.__added+=1;}))).observe(document.querySelector(".log-console"),{childList:true});
    });
    mockBoard.logBurst=1500;
    await refreshOnce();
    assert.strictEqual(await page.evaluate(()=>window.__added),1000,"1500 new entries create only 1000 nodes");
    await assertRing("big batch");
    const bigLines=await exportLines();
    assert.deepStrictEqual(bigLines.map(line=>line.replace(/^.*SYS /,"")),ringMessages(),"export equals ring after a big batch");

    // 6. A filter hides new entries and the export follows the filter.
    await page.getByRole("button",{name:/^Error \d+$/}).click();
    assert.strictEqual(await entryCount(),0,"no ERROR entries");
    mockBoard.logBurst=5;
    await refreshOnce();
    assert.strictEqual(await entryCount(),0,"new INFO entries get no nodes under the ERROR filter");
    assert((await counterText()).startsWith("0 / "),"counter under filter");
    assert.deepStrictEqual(await exportLines(),[],"export is filtered");
    await page.getByRole("button",{name:/^All \d+$/}).click();
    await assertRing("filter reset");

    // 7. The timer and "Load now" share one request in flight.
    await setAuto(true);
    mockBoard.logBurst=0;mockBoard.logDelay=3000;mockBoard.logMaxInFlight=0;
    const requestsBefore=mockBoard.logRequests;
    await page.waitForTimeout(500);
    await page.getByRole("button",{name:"Load now"}).click();
    await page.waitForTimeout(3000);
    await page.getByRole("button",{name:"Load now"}).click();
    await page.waitForTimeout(3500);
    assert.strictEqual(mockBoard.logMaxInFlight,1,"never two log requests at once");
    assert(mockBoard.logRequests-requestsBefore>=2,"requests continue after the first answer");
    mockBoard.logDelay=0;
    await setAuto(false);
    await idle();

    // 8. A late answer after navigating away changes nothing, not even the connection state.
    mockBoard.logDelay=3000;
    await page.evaluate(()=>{window.__badge.length=0;window.__liveErrors=0;});
    await page.getByRole("button",{name:"Load now"}).click();
    await go(page,"device",".device-overview");
    await page.waitForTimeout(4500);
    const lateState=await page.evaluate(()=>({badge:window.__badge.filter(text=>/Log update/.test(text)),liveErrors:window.__liveErrors,entries:document.querySelectorAll(".log-entry").length}));
    assert.deepStrictEqual(lateState.badge,[],"no log connection state after navigation");
    assert.strictEqual(lateState.liveErrors,0,"badge never showed an error");
    assert.strictEqual(lateState.entries,0,"no log entries on the device page");
    mockBoard.logDelay=0;
    await idle();

    // 9. A failed log read is page content, not the device link (S1 fix wave A2): the pill stays connected; the next tick recovers.
    await go(page,"device/diagnostics/log",".log-console");
    // The device page of step 8 polls no live frame, and "Load now" during a read now queues one more (R-228), so the last frame
    // can already be old here: count from the first live frame this page receives.
    await page.waitForResponse(response=>new URL(response.url()).pathname==="/api/ui/live",{timeout:8000});await settle();
    await page.evaluate(()=>{window.__badge.length=0;window.__liveErrors=0;});
    const failedReads=mockBoard.logRequests;mockBoard.failLog=true;
    for(const until=Date.now()+8000;mockBoard.logRequests<=failedReads&&Date.now()<until;)await page.waitForTimeout(50);
    assert(mockBoard.logRequests>failedReads,"a log read failed");await settle();
    assert.deepStrictEqual(await page.evaluate(()=>[window.__liveErrors,window.__badge.filter(text=>/Log update failed/.test(text)).length]),[0,0],"a failed log read never disconnects the pill");
    // R-58 item 3: the page itself says the log is not current, once (a status region), with a retry; recovery removes it.
    const logD=require(root+"/i18n.js").dictionaries.en,failure=page.locator('.log-layout [role="status"] .kit-callout');
    await failure.waitFor({state:"visible",timeout:3000});
    assert.strictEqual((await failure.innerText()).includes(logD["diag.log_failed"]),true,"the failed refresh is named on the page");
    // R-63 item 5: at least two more automatic failures happened, still one notice.
    const failedAgain=mockBoard.logRequests;for(const until=Date.now()+12000;mockBoard.logRequests<=failedAgain+1&&Date.now()<until;)await page.waitForTimeout(50);
    assert(mockBoard.logRequests>=failedAgain+2,"two more automatic reads failed: "+(mockBoard.logRequests-failedAgain));
    assert.strictEqual(await page.locator('.log-layout [role="status"] .kit-callout').count(),1,"repeated failures keep one notice");
    // Automatic refresh paused: only the retry can read the log again and clear the notice.
    await setAuto(false);await idle();
    const countFailed=await entryCount(),paused=mockBoard.logRequests;
    // A complete 5-s poll tick (LOG_POLL_MS) passes while paused, wherever the timer stood (this suite runs on the real clock).
    await page.waitForTimeout(5600);assert.strictEqual(mockBoard.logRequests,paused,"no automatic read while paused");
    assert.strictEqual(await failure.isVisible(),true,"the notice stays without a successful read");
    mockBoard.failLog=false;mockBoard.logBurst=2;
    await failure.getByRole("button",{name:logD["diag.log_retry"],exact:true}).click();
    await page.waitForFunction(count=>document.querySelectorAll(".log-entry").length>=count+2,countFailed,{timeout:8000});
    mockBoard.logBurst=0;
    assert.strictEqual(mockBoard.logRequests,paused+1,"the retry made the one read");
    assert.strictEqual(await entryCount(),countFailed+2,"two entries appended after the retry");
    assert.strictEqual(await failure.isVisible(),false,"the retry's recovery clears the notice");
    // R-63 item 4: leaving the page disposes the notice explicitly (hidden), not only by replacing the page.
    mockBoard.failLog=true;await setAuto(true);await failure.waitFor({state:"visible",timeout:6000});
    const notice=await failure.elementHandle();mockBoard.failLog=false;
    await go(page,"device",".device-overview");
    assert.strictEqual(await notice.evaluate(node=>node.hidden),true,"route disposal hides the notice");
    await go(page,"device/diagnostics/log",".log-console");
    await page.waitForFunction(()=>!document.querySelector("#live-state").classList.contains("error"),null,{timeout:8000});
    await setAuto(false);
    await idle();

    // 10. A new generation replaces the list and scrolls to the end.
    await scrollTo(0,0);
    mockBoard.logGeneration=1;mockBoard.logBurst=4;
    await refreshOnce();
    mockBoard.logBurst=0;
    assert.deepStrictEqual(await domMessages(),["entry 0","entry 1","entry 2","entry 3"],"only the new generation is shown");
    assert(await gap()<=2,"scrolled to the end");
    assert.deepStrictEqual((await exportLines()).map(line=>line.replace(/^.*SYS /,"")),["entry 0","entry 1","entry 2","entry 3"],"export equals the new generation");

    assert.strictEqual(mockBoard.logMaxInFlight,1,"never two log requests at once (whole run)");
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("log-browser=ok");return;
  }
  if(process.argv.includes("--router-cache-only")){
    // #29b Task 3: the Measure screen updates in place on every poll. Buttons keep their nodes and the focus, the layout
    // does not shift, and capture (#21c), connection loss (#21b) and a measurement started elsewhere lock and free the
    // same buttons. Every step counts answered /api/ui/live responses (poll only; no live stream on this branch).
    const errors=[],failures=[];page.on("pageerror",error=>errors.push(error.message));
    const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en;
    const H30="The measurement is still waiting for stable values.";
    const H60="The measurement has taken more than one minute. Check the antenna view and correction stream.";
    for(const text of [H30,H60])assert(text in i18n.v2de,"hint text comes from the localText source: "+text);
    const waitFor=async(check,message,timeout=15000)=>{const end=Date.now()+timeout;while(!check()){if(Date.now()>end)assert.fail(message);await page.waitForTimeout(50);}};
    // n answered polls (one every 2 s on Measure), then a short pause so the page has rendered the last one.
    const answered=async(count,label)=>{const start=mockBoard.liveAnswered;await waitFor(()=>mockBoard.liveAnswered>=start+count,`${label}: ${count} answered live poll(s)`,5000+count*3000);await page.waitForTimeout(300);};
    const saved={fix:structuredClone(live.current_fix),accepted:live.current_quality.accepted,line:live.active_line,project:structuredClone(live.active_project),
      progress:structuredClone(live.measurement_progress),streak:structuredClone(live.quality_streak)};
    const BAR=".field-actions > button";
    const markBar=selector=>page.evaluate(selector=>{const list=[...document.querySelectorAll(selector)];list.forEach((node,index)=>{node.__probe=index;});window.__marked=list;return list.length;},selector);
    const marks=selector=>page.evaluate(selector=>({kept:window.__marked.every(node=>node.isConnected),same:window.__marked.length===document.querySelectorAll(selector).length,
      count:window.__marked.length,focus:document.activeElement?document.activeElement.__probe??null:null}),selector);
    const assertMarked=async(selector,label)=>{const state=await marks(selector);assert(state.count>0&&state.kept&&state.same,`${label}: the marked buttons are still the page's buttons ${JSON.stringify(state)}`);return state;};
    const barState=()=>page.evaluate(()=>[...document.querySelectorAll(".field-actions button,#shell-capture button")].map(button=>({text:button.textContent,disabled:button.disabled,
      cancel:button.hasAttribute("data-measurement-cancel"),dismiss:button.hasAttribute("data-feedback-dismiss"),danger:button.classList.contains("danger"),top:button.parentElement.classList.contains("field-actions")})));
    const focusedAction=selector=>page.locator(selector).evaluate(node=>node===document.activeElement);
    // Keyboard focus: Tab from the top of the page until the named button of the action bar has the focus.
    const tabTo=async(selector,label)=>{await page.evaluate(()=>{document.activeElement&&document.activeElement.blur();scrollTo(0,0);});
      for(let step=0;step<80;step+=1){if(await focusedAction(selector))return;await page.keyboard.press("Tab");}assert.fail(`${label}: ${selector} not reachable with Tab`);};
    const ready=()=>page.waitForFunction(()=>[...document.querySelectorAll(".field-actions > button")].some(node=>node.dataset.action==="add-vertex"&&!node.disabled),null,{timeout:15000});
    const step=async(name,run)=>{console.log("router-cache: "+name);try{await run();}catch(error){failures.push(`${name}: ${error.message}`);console.log(`router-cache: FAILED ${name}: ${error.message}`);}};
    try{
      live.current_fix=Object.assign({},saved.fix,{qual:4,fix_status_text:"RTK_FIXED",stale:false,fix_seq:1});
      live.current_quality.accepted=true;clearVerdict();
      live.active_project={id:"p1",name:"Project",line_count:1,point_count:1};
      live.active_line={id:"l7",name:"Line R",state:"recording",recording_mode:"survey",vertex_count:3,length_m:4.2,recording_sec:30};
      live.measurement_progress={active:false,collected:0,total:5};
      mockBoard.liveVary=true;
      await page.setViewportSize({width:360,height:800});
      await setLanguage(page,"en");
      await ready();
      await step("(a) identity and focus over 10 polls, 360 EN",async()=>{
        await markBar(".field-actions button");
        await tabTo('.field-actions>[data-action="object-point"]',"(a)");
        const focus=await page.evaluate(()=>document.activeElement.__probe);
        await answered(10,"(a)");
        const state=await assertMarked(".field-actions button","(a)");
        assert.strictEqual(state.focus,focus,"(a) the focus stays on Object point");
      });
      for(const [lang,width] of [["en",360],["de",360],["en",1280]])await step(`(b) layout shift over 10 polls, ${width} ${lang.toUpperCase()}`,async()=>{
        await page.setViewportSize({width,height:800});
        await setLanguage(page,lang);
        // #112 B3: four bar actions while recording (Undo moved to the last point card).
        await page.waitForFunction(()=>document.querySelectorAll(".field-actions > button").length===4);
        await page.waitForTimeout(2000);
        await page.evaluate(()=>{window.__cls=0;});
        await answered(10,"(b)");
        const cls=await page.evaluate(()=>window.__cls);
        console.log(`router-cache: CLS ${width} ${lang} = ${cls.toFixed(5)}`);
        assert(cls<0.01,`(b) ${width} ${lang}: layout shift ${cls} must stay below 0.01`);
      });
      await page.setViewportSize({width:360,height:800});
      await setLanguage(page,"en");
      await ready();
      await step("(c) a running capture locks the bar, the answer frees the same buttons",async()=>{
        mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};mockBoard.actionAnswers={add_asset:{delay:6000}};
        await markBar(BAR);
        await page.evaluate(()=>[...document.querySelectorAll(".field-actions > button")].find(node=>node.dataset.action==="object-point").click());
        await page.locator("dialog.asset-sheet").waitFor();
        await page.locator("dialog.asset-sheet").getByRole("button",{name:"Save point"}).click();
        // Live polls pause while the own measurement runs; the progress poll answers instead.
        const progressCount=()=>page.evaluate(()=>window.__progressAnswers.length);
        const start=await progressCount();
        for(let n=1;n<=3;n+=1){
          await page.waitForFunction(count=>window.__progressAnswers.length>=count,start+n,{timeout:15000});
          const open=(await barState()).filter(button=>!button.cancel&&!button.dismiss&&!button.disabled);
          assert.deepStrictEqual(open,[],`(c) progress answer ${n}: every button but cancel and dismiss is locked`);
        }
        await page.waitForSelector('#shell-capture .feedback-item.ok',{timeout:15000});
        await answered(1,"(c) after the answer");
        const top=(await barState()).filter(button=>button.top);
        assert(top.length>0&&top.every(button=>!button.disabled),`(c) free again after one answered poll ${JSON.stringify(top)}`);
        await assertMarked(BAR,"(c)");
      });
      mockBoard.captureState=null;mockBoard.actionAnswers={};
      await step("(d) a lost connection locks the bar, the next answer frees the same buttons",async()=>{
        await ready();
        await markBar(BAR);
        blockLive();
        try{
          await page.evaluate(value=>{window.__rtkClockShift+=value;},12000);
          await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:15000});
          const top=(await barState()).filter(button=>button.top);
          assert(top.length>0&&top.every(button=>button.disabled),`(d) every action is locked while the link is lost ${JSON.stringify(top)}`);
          // #112 B1: every locked button names the loss itself.
          const lostReasons=await page.evaluate(()=>[...document.querySelectorAll(".field-actions > button")].map(button=>{const reason=button.querySelector(".kit-reason");return reason&&!reason.hidden?reason.textContent:null;}));
          assert(lostReasons.length>0&&lostReasons.every(text=>text===en["measure.locked"].replace("{reason}",en["ui.link_lost"])),"(d) the loss reason is shown "+JSON.stringify(lostReasons));
        }finally{mockBoard.releaseLive();}
        await answered(1,"(d) after the release");
        await page.waitForFunction(()=>!document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:5000});
        const top=(await barState()).filter(button=>button.top);
        assert(top.every(button=>!button.disabled),`(d) free again after one answered poll ${JSON.stringify(top)}`);
        const freeReasons=await page.evaluate(()=>[...document.querySelectorAll(".field-actions > button")].map(button=>{const reason=button.querySelector(".kit-reason");return Boolean(reason)&&reason.hidden;}));
        assert(freeReasons.length>0&&freeReasons.every(Boolean),"(d) the loss reason is gone "+JSON.stringify(freeReasons));
        await assertMarked(BAR,"(d)");
      });
      await step("(e) a measurement started elsewhere comes and goes in place",async()=>{
        await ready();
        await markBar(BAR);
        const progress=elapsed=>({active:true,phase:"collecting",mode:"fixed",collected:2,total:5,elapsed_sec:elapsed,rejected_samples:0});
        const resume=()=>page.evaluate(()=>{const block=document.querySelector(".field-actions .measurement-resume");if(!block)return null;
          const cancel=block.querySelector("[data-measurement-cancel]"),candidate=block.querySelector(".resume-hint"),hint=candidate&&!candidate.hidden&&candidate.textContent?candidate:null;
          return{same:Boolean(window.__cancel)&&cancel===window.__cancel,hint:hint?hint.textContent:null,focused:document.activeElement===cancel&&Boolean(cancel)};});
        const lockedActions=async label=>{const top=(await barState()).filter(button=>button.top);
          assert(top.length===4&&top.every(button=>button.disabled===!button.danger),`${label}: actions locked, danger actions free ${JSON.stringify(top)}`);};
        live.measurement_progress=progress(3);
        await answered(1,"(e) started");
        assert(await page.evaluate(()=>{window.__cancel=document.querySelector(".field-actions .measurement-resume [data-measurement-cancel]");return Boolean(window.__cancel);}),"(e) the resume block appears after one answer");
        assert.strictEqual((await resume()).hint,null,"(e) no hint at 3 s");
        await lockedActions("(e) 3 s");
        await tabTo('.field-actions [data-measurement-cancel]',"(e)");
        live.measurement_progress=progress(31);
        await answered(1,"(e) 31 s");
        let state=await resume();
        assert(state&&state.same,"(e) 31 s: the same resume block");
        assert.strictEqual(state.hint,H30,"(e) 31 s: the 30 s hint");
        assert(state.focused,"(e) 31 s: the cancel button keeps the focus");
        await lockedActions("(e) 31 s");
        live.measurement_progress=progress(61);
        for(let n=1;n<=3;n+=1){
          await answered(1,`(e) 61 s answer ${n}`);
          state=await resume();
          assert(state&&state.same,`(e) 61 s answer ${n}: the same resume block`);
          assert.strictEqual(state.hint,H60,`(e) 61 s answer ${n}: the 60 s hint`);
          assert(state.focused,`(e) 61 s answer ${n}: the cancel button keeps the focus`);
        }
        await lockedActions("(e) 61 s");
        live.measurement_progress={active:false,collected:0,total:5};
        await answered(1,"(e) finished");
        assert.strictEqual(await resume(),null,"(e) the resume block is gone after one answer");
        const top=(await barState()).filter(button=>button.top);
        assert(top.every(button=>!button.disabled),`(e) actions free ${JSON.stringify(top)}`);
        assert(await page.evaluate(()=>document.activeElement===document.querySelector(".field-actions > button:not([disabled])")),"(e) the focus moves to the first free action");
        await answered(3,"(e) settled");
        await assertMarked(BAR,"(e) after 10 answered polls");
      });
      await step("(f) the cancel button comes back after a lost connection and after a failed cancel",async()=>{
        // Review #29b (2): the cancel button keeps its node; its lock follows the link and its own pending request.
        await ready();
        const CANCEL=".field-actions .measurement-resume [data-measurement-cancel]";
        const cancelState=()=>page.evaluate(selector=>{const node=document.querySelector(selector);return node?{disabled:node.disabled,same:node===window.__cancelF}:null;},CANCEL);
        try{
          live.measurement_progress={active:true,phase:"collecting",mode:"fixed",collected:2,total:5,elapsed_sec:5,rejected_samples:0};
          await answered(1,"(f) started");
          assert(await page.evaluate(selector=>{window.__cancelF=document.querySelector(selector);return Boolean(window.__cancelF);},CANCEL),"(f) the resume block is there");
          assert.deepStrictEqual(await cancelState(),{disabled:false,same:true},"(f) cancel is usable with fresh data");
          blockLive();
          try{
            await page.evaluate(value=>{window.__rtkClockShift+=value;},12000);
            await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:15000});
            assert.deepStrictEqual(await cancelState(),{disabled:true,same:true},"(f) cancel is locked while the link is lost");
          }finally{mockBoard.releaseLive();}
          await answered(1,"(f) after the release");
          await page.waitForFunction(()=>!document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:5000});
          assert.deepStrictEqual(await cancelState(),{disabled:false,same:true},"(f) cancel is usable again with fresh data");
          const post=holdNext((path,method)=>path==="/api/tracking"&&method==="POST",500);
          await page.locator(CANCEL).click();
          await post.arrived;
          await answered(1,"(f) during the cancel request");
          assert.deepStrictEqual(await cancelState(),{disabled:true,same:true},"(f) cancel stays locked while its request is pending");
          post.release();
          await page.waitForSelector(".feedback-item.critical",{timeout:5000});
          const error=await page.locator(".feedback-item.critical").first().innerText();
          assert(error.includes("Device busy"),`(f) the failed cancel shows its error: ${error}`);
          await answered(1,"(f) after the failed cancel");
          assert.deepStrictEqual(await cancelState(),{disabled:false,same:true},"(f) cancel is usable again after the failure");
        }finally{
          live.measurement_progress={active:false,collected:0,total:5};
          await page.evaluate(()=>document.querySelectorAll(".feedback-item.critical [data-feedback-dismiss]").forEach(button=>button.click()));
          await answered(1,"(f) finished");
        }
      });
      // #29b Task 5: the library and the archive reopen at once from the last load, marked with its time until the
      // network confirms them; Measure never shows a skeleton, uncached pages still do; own mutations forget the cache.
      const savedTracking={projects:structuredClone(tracking.projects),archives:tracking.archives};
      try{
        mockBoard.liveVary=false;mockBoard.projectDelay=0;
        tracking.archives=structuredClone(mobileArchives.slice(0,2));
        const asOf=lang=>String(i18n.dictionaries[lang]["ui.cached_as_of"]).split("{time}")[0];
        const skeletonSeen=()=>page.evaluate(()=>window.__skeletonSeen);
        // Navigates in the page and measures until selector is there; the skeleton flag starts false.
        const shownWithin=(hash,selector)=>page.evaluate(async([hash,selector])=>{window.__skeletonSeen=false;const start=performance.now();location.hash=hash;
          while(!document.querySelector(selector)){if(performance.now()-start>5000)return null;await new Promise(resolve=>setTimeout(resolve,5));}return performance.now()-start;},[hash,selector]);
        const stampState=()=>page.evaluate(()=>{const stamp=document.querySelector("#app-main .stale-stamp");if(!stamp)return null;const button=stamp.querySelector("button"),box=button&&button.getBoundingClientRect(),
          text=stamp.querySelector(".stale-stamp-text");return{state:stamp.dataset.stamp,text:(text||stamp).textContent,visibility:getComputedStyle(stamp).visibility,probe:stamp.__probe??null,
          button:button?button.textContent:null,buttonVisible:Boolean(button&&!button.hidden&&button.getClientRects().length),buttonWidth:box?box.width:0,buttonHeight:box?box.height:0};});
        const FRESH='#app-main .stale-stamp[data-stamp="fresh"]';
        const views=[["projects",".project-list",".project-card b",()=>{tracking.projects[1].name="Archiv2";},"Archiv2"],
          ["archive",".archive-library",".archive-card .kit-list-row b",()=>{tracking.archives[0].name="New";},"New"]];
        for(const [hash,selector,names,change,changedName] of views)for(const changed of [false,true])
          await step(`(a) #${hash} reopens from the cache, ${changed?"changed":"same"} data`,async()=>{
            mockBoard.projectDelay=0;
            await go(page,hash,selector);
            await go(page,"measure",".readiness-hero");
            mockBoard.projectDelay=4000;
            const within=await shownWithin(hash,selector);
            assert(within!==null&&within<300,`(a) ${hash}: the cached page within 300 ms (${within} ms)`);
            assert.strictEqual(await skeletonSeen(),false,`(a) ${hash}: no skeleton`);
            await page.evaluate(selector=>{const stamp=document.querySelector("#app-main .stale-stamp");if(stamp)stamp.__probe="stamp";
              const list=document.querySelector(selector);list.__probe="list";window.__listTop=list.getBoundingClientRect().top;},selector);
            let state=await stampState();
            assert(state&&state.state==="refreshing"&&state.visibility==="visible",`(a) ${hash}: the stamp says refreshing ${JSON.stringify(state)}`);
            assert(asOf("en").length>0&&state.text.startsWith(asOf("en")),`(a) ${hash}: the stamp names the time ${JSON.stringify(state)}`);
            if(changed)change();
            await page.waitForSelector(FRESH,{state:"attached",timeout:10000});
            mockBoard.projectDelay=0;
            state=await stampState();
            assert.strictEqual(state.probe,"stamp",`(a) ${hash}: the same stamp node`);
            assert.strictEqual(state.visibility,"hidden",`(a) ${hash}: the fresh stamp is invisible and keeps its place`);
            const after=await page.evaluate(selector=>{const list=document.querySelector(selector);return{probe:list.__probe??null,shift:Math.abs(list.getBoundingClientRect().top-window.__listTop)};},selector);
            assert(after.shift<=0.5,`(a) ${hash}: the list keeps its place (${after.shift} px)`);
            if(changed){
              const shown=await page.$$eval(names,nodes=>nodes.map(node=>node.textContent));
              assert(shown.includes(changedName),`(a) ${hash}: the new name is shown ${JSON.stringify(shown)}`);
            }else assert.strictEqual(after.probe,"list",`(a) ${hash}: same data keeps the list node`);
            await go(page,"measure",".readiness-hero");
          });
        await step("(a) the German stamp",async()=>{
          await setLanguage(page,"de");
          try{
            await go(page,"projects",".project-list");
            await go(page,"measure",".readiness-hero");
            mockBoard.projectDelay=4000;
            await shownWithin("projects",".project-list");
            const state=await stampState();
            assert(state&&asOf("de").length>0&&state.text.startsWith(asOf("de")),`(a) DE: ${JSON.stringify(state)}`);
            await page.waitForSelector(FRESH,{state:"attached",timeout:10000});
          }finally{mockBoard.projectDelay=0;await setLanguage(page,"en");}
        });
        await step("(a3) a cached library whose live telemetry changed keeps its nodes and the focus",async()=>{
          // Review #29b (3): /api/tracking also carries the fix, the streak, the measurement progress and the active line's
          // timing; they change on every read, the library does not show them.
          const keys=["current_fix","quality_streak","measurement_progress","storage_operation","revision","active_line"],saved=Object.fromEntries(keys.map(key=>[key,tracking[key]]));
          let reads=0;
          tracking.active_line={id:"l1",name:"Line",state:"recording",recording_sec:0,vertex_count:0,length_m:0};
          mockBoard.onTrackingRead=()=>{reads+=1;Object.assign(tracking,{current_fix:{qual:4,sats:10+reads,fix_age_ms:100*reads},quality_streak:{gate_streak_sec:reads},
            measurement_progress:{active:false,collected:reads,total:5},storage_operation:{kind:"none",checked_at:reads},revision:100+reads});
            Object.assign(tracking.active_line,{recording_sec:reads*7,vertex_count:reads,length_m:reads*1.5});};
          try{
            mockBoard.projectDelay=0;
            await go(page,"projects",".project-list");
            await go(page,"measure",".readiness-hero");
            mockBoard.projectDelay=3000;
            await shownWithin("projects",".project-list");
            await page.locator("details.data-management > summary").click();
            await page.locator("details.data-management").getByRole("button",{name:"Optimize storage",exact:true}).focus();
            await page.evaluate(()=>{document.querySelector(".project-list").__probe="list";document.querySelector("details.data-management").__probe="management";});
            await page.waitForSelector(FRESH,{state:"attached",timeout:10000});
            mockBoard.projectDelay=0;
            const after=await page.evaluate(()=>{const details=document.querySelector("details.data-management"),node=document.activeElement;
              return{list:document.querySelector(".project-list").__probe??null,management:details.__probe??null,open:details.open,focus:node?node.textContent:null,inside:details.contains(node)};});
            assert.deepStrictEqual(after,{list:"list",management:"management",open:true,focus:"Optimize storage",inside:true},"(a3) same nodes, backup management open, focus kept");
            assert.strictEqual((await stampState()).visibility,"hidden","(a3) the stamp turned fresh");
            assert(reads>=2,`(a3) the cached and the fresh read differ in telemetry (${reads} reads)`);
          }finally{
            mockBoard.onTrackingRead=null;mockBoard.projectDelay=0;
            for(const key of keys){if(saved[key]===undefined)delete tracking[key];else tracking[key]=saved[key];}
            await go(page,"measure",".readiness-hero");
          }
        });
        await step("(a2) Measure returns without a skeleton",async()=>{
          await go(page,"projects",".project-list");
          const within=await shownWithin("measure",".field-actions");
          assert(within!==null&&within<300,`(a2) Measure within 300 ms (${within} ms)`);
          assert.strictEqual(await skeletonSeen(),false,"(a2) no skeleton on Measure");
          assert.strictEqual(await page.locator("#app-main .stale-stamp").count(),0,"(a2) no stamp on Measure");
        });
        for(const [hash,selector] of [["device",".device-overview"],["device/diagnostics",".diagnostics-summary"]])
          await step(`(b) #${hash} is not cached and shows its skeleton again`,async()=>{
            await go(page,hash,selector);
            await go(page,"measure",".readiness-hero");
            await page.evaluate(()=>{window.__skeletonSeen=false;});
            await go(page,hash,selector);
            assert.strictEqual(await skeletonSeen(),true,`(b) ${hash}: the skeleton shows`);
            assert.strictEqual(await page.locator("#app-main .stale-stamp").count(),0,`(b) ${hash}: no stamp`);
            await go(page,"measure",".readiness-hero");
          });
        // #118 E2: what the access section showed (opened data streams, a shown code) is not kept for a return either.
        await step("(b-access) the opened data streams and a shown code are gone after a return",async()=>{
          await go(page,"device/access",'.device-page[data-ready="true"]');
          await page.locator('[data-section="access"] details.kit-disclosure > summary').click();await page.waitForSelector(".stream-details .stream-key");
          await page.locator('[data-section="access"]').getByRole("button",{name:await page.evaluate(()=>RtkI18n.t("ui.show")),exact:true}).click();
          await page.waitForFunction(()=>document.querySelector('[data-group="access"]').innerText.includes("123456"));
          await go(page,"measure",".readiness-hero");const since=requestLog.length;
          await go(page,"device/access",'.device-page[data-ready="true"]');
          assert.deepStrictEqual(await page.evaluate(()=>[document.querySelectorAll(".stream-details .stream-key").length,document.querySelectorAll('[data-section="access"] details[open]').length,document.querySelector("#app-main").innerText.includes("123456")]),[0,0,false],"(b-access) nothing of the access details comes back");
          assert.strictEqual(requestLog.slice(since).filter(entry=>entry.path==="/api/access"||entry.path==="/api/label").length,0,"(b-access) nothing of the access details is read on the return");
          await go(page,"measure",".readiness-hero");
        });
        await step("(c) an own rename or delete never shows the old project",async()=>{
          mockBoard.mutateProjects=true;
          const watchCards=()=>page.evaluate(()=>{window.__cardNames=[];if(window.__cardObserver)window.__cardObserver.disconnect();
            const seen=()=>document.querySelectorAll("#app-main .project-card b").forEach(node=>window.__cardNames.push(node.textContent));
            window.__cardObserver=new MutationObserver(seen);window.__cardObserver.observe(document.querySelector("#app-main"),{childList:true,subtree:true,characterData:true});});
          const cardNames=()=>page.evaluate(()=>{window.__cardObserver.disconnect();return window.__cardNames;});
          const oldName=tracking.projects[0].name;
          await go(page,"projects",".project-list");
          await go(page,"projects/p1",".map-workspace");
          await projectMutation(page,"rename");
          await page.waitForSelector("dialog.action-sheet[open]");
          await page.locator('dialog.action-sheet input[name="name"]').fill("Renamed");
          await watchCards();
          await page.locator("dialog.action-sheet").getByRole("button",{name:"Rename",exact:true}).click();
          await page.waitForFunction(()=>location.hash==="#projects");
          await page.waitForSelector(".project-card b >> text=Renamed");
          let seen=await cardNames();
          assert(!seen.includes(oldName),`(c) the old name never shows after the rename ${JSON.stringify(seen)}`);
          const deleted=tracking.projects[1].name;
          await go(page,"projects/p2",".map-workspace");
          await projectMutation(page,"delete");
          await page.waitForSelector("dialog.action-sheet[open]");
          await page.locator('dialog.action-sheet input[name="confirm"]').fill(deleted);
          await watchCards();
          await page.locator("dialog.action-sheet").getByRole("button",{name:"Delete project",exact:true}).click();
          await page.waitForFunction(()=>location.hash==="#projects");
          await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false"&&document.querySelector(".project-list"));
          seen=await cardNames();
          assert(seen.length>0&&!seen.includes(deleted),`(c) the deleted project never shows ${JSON.stringify(seen)}`);
          mockBoard.mutateProjects=false;
          await go(page,"measure",".readiness-hero");
        });
        await step("(d) a failed update keeps the cached library with a retry",async()=>{
          await go(page,"projects",".project-list");
          await go(page,"measure",".readiness-hero");
          mockBoard.trackingFail={status:503,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}};
          try{
            await page.evaluate(()=>{location.hash="projects";});
            await page.waitForSelector('#app-main .stale-stamp[data-stamp="failed"]',{timeout:10000});
            const state=await stampState();
            assert(state.text.endsWith(en["ui.cached_failed"]),`(d) the stamp says the update failed ${JSON.stringify(state)}`);
            assert(state.button==="Try again"&&state.buttonVisible&&state.buttonWidth>=47.5&&state.buttonHeight>=47.5,`(d) a 48 px retry ${JSON.stringify(state)}`);
            assert.strictEqual(await page.locator(".project-list").count(),1,"(d) the list stays");
            assert.strictEqual(await page.locator("#app-main .notice.critical").count(),0,"(d) no error page");
          }finally{mockBoard.trackingFail=null;}
          await page.locator("#app-main .stale-stamp").getByRole("button",{name:"Try again",exact:true}).click();
          await page.waitForSelector(FRESH,{state:"attached",timeout:10000});
          await go(page,"measure",".readiness-hero");
        });
        await step("(e) leaving during the update changes nothing on the next page",async()=>{
          await go(page,"projects",".project-list");
          await go(page,"measure",".readiness-hero");
          mockBoard.projectDelay=3000;
          await page.evaluate(()=>{location.hash="projects";});
          await page.waitForSelector(".project-list");
          await go(page,"device",".device-overview");
          await page.evaluate(()=>{document.querySelector(".device-overview").__probe="device";});
          await page.waitForTimeout(3500);
          mockBoard.projectDelay=0;
          assert.strictEqual(await page.locator(".project-list").count(),0,"(e) no library on the device page");
          assert.strictEqual(await page.evaluate(()=>document.querySelector(".device-overview")?.__probe??null),"device","(e) the device page is unchanged");
          assert.strictEqual(await page.locator('.stale-stamp[data-stamp="failed"]').count(),0,"(e) no failed stamp");
          await go(page,"measure",".readiness-hero");
        });
        // #29b Task 6: the project map reopens from the cache with its tools, layers and selection, takes new points without
        // rebuilding its tools, ends when the project is gone and reloads in full when the device history breaks (full answer
        // to a delta request, a lower revision, a new boot, an own restore). The map model serves revisions like the device.
        const accepted={precision:"e8",fix_quality:4,fix_status:"RTK_FIXED",quality:{accepted:true,reasons:[]}};
        const mapPoint=(id,name,offset,extra)=>({id,type:"valve",name,coordinate:[800000000+offset,5000000000+offset,100000],measurement:{...accepted},...extra});
        const MAP_OLD={p1:{lines:[{id:"l1",name:"Line",state:"finished",vertex_count:2,length_m:15.7,coordinates:[[800000000,5000000000,100000],[800100000,5000100000,101000]]}],
          points:[mapPoint("c1","Cache A",0,{measurement:structuredClone(deltaPoint.measurement)}),mapPoint("c2","Cache B",50000)]},
          p2:{lines:[],points:[mapPoint("d1","Second A",20000)]}};
        const mapReset=()=>{Object.assign(mapModel,{on:true,revision:50,maps:structuredClone(MAP_OLD),changes:[],restore:null});mockBoard.mapFullOnDelta=false;mockBoard.mapDelay=0;mockBoard.projectDelay=0;
          tracking.projects=[{id:"p1",name:"Project",line_count:1,point_count:2,created_at:900,updated_at:990},{id:"p2",name:"Archive",line_count:0,point_count:1,created_at:800,updated_at:850}];};
        const savedBoot=live.system.boot_id;
        const mapCounts=()=>({full:mockBoard.mapRequests,delta:mockBoard.mapDeltaRequests});
        const lastMapSearch=()=>requestLog.filter(entry=>entry.path==="/api/tracking/map").pop().search;
        const mapNames=()=>page.$$eval("#app-main .map-point",nodes=>nodes.map(node=>node.getAttribute("aria-label").split(": ").slice(1).join(": ")).sort());
        const listNames=()=>page.$$eval("#app-main .point-list .point-row b",nodes=>nodes.map(node=>node.textContent).sort());
        const namesAre=(names,label)=>page.waitForFunction(names=>JSON.stringify([...document.querySelectorAll("#app-main .map-point")].map(node=>node.getAttribute("aria-label").split(": ").slice(1).join(": ")).sort())===JSON.stringify(names),
          [...names].sort(),{timeout:10000}).catch(async()=>assert.fail(`${label}: map points ${JSON.stringify(await mapNames())} expected ${JSON.stringify([...names].sort())}`));
        const mapStamp=()=>page.evaluate(()=>{const stamp=document.querySelector("#app-main .map-canvas .stale-stamp");return stamp?{state:stamp.dataset.stamp,text:stamp.querySelector(".stale-stamp-text").textContent}:null;});
        const MAP_FRESH='#app-main .map-canvas .stale-stamp[data-stamp="fresh"]';
        const mapFresh=label=>page.waitForSelector(MAP_FRESH,{state:"attached",timeout:10000}).catch(async()=>assert.fail(`${label}: the stamp turns fresh ${JSON.stringify(await mapStamp())}`));
        // Opens a project page from Measure and waits until its map shows the named points and one more poll has answered.
        const openMap=async(hash,names)=>{await go(page,"measure",".readiness-hero");await go(page,hash,".map-workspace");if(names)await namesAre(names,hash);await answered(1,hash);};
        // A reload empties the route cache; it starts on Measure.
        const reload=async()=>{await page.evaluate(()=>{location.hash="measure";});await page.reload();await page.waitForSelector(".readiness-hero");};
        try{
          mapReset();
          await reload();
          await step("(a) the project map reopens from the cache with zoom, layers and selection",async()=>{
            await openMap("projects/p1",["Cache A","Cache B"]);
            await page.locator(".map-tools").getByRole("button",{name:"Zoom in",exact:true}).click();
            await page.waitForFunction(()=>document.querySelector(".map-world").style.transform.endsWith("scale(1.5)"));
            await page.locator(".map-menu > summary").click();
            await page.locator(".map-layers").getByRole("button",{name:"Points",exact:true}).click();
            await page.waitForFunction(()=>document.querySelectorAll(".map-layers .btn[aria-pressed='true']").length===2);
            await page.locator(".map-line").first().dispatchEvent("click");
            await page.waitForSelector(".line-row.selected");
            await page.waitForSelector("dialog.project-line-sheet[open] .kit-card");
            await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
            await go(page,"measure",".readiness-hero");
            const before=mapCounts(),trackingAsked=requestLog.length,liveBefore=mockBoard.liveAnswered;
            mockBoard.projectDelay=4000;
            const within=await shownWithin("projects/p1",".map-workspace");
            assert(within!==null&&within<300,`(a) the cached map within 300 ms (${within} ms)`);
            assert.strictEqual(await skeletonSeen(),false,"(a) no skeleton");
            let stamp=await mapStamp();
            assert(stamp&&stamp.state==="refreshing"&&stamp.text.startsWith(asOf("en")),`(a) the stamp names the time of the last load ${JSON.stringify(stamp)}`);
            assert.strictEqual((await mapTransform(page)).scale,1.5,"(a) the zoom stays");
            assert.deepStrictEqual(await page.locator(".map-layers .btn").evaluateAll(nodes=>nodes.map(node=>node.getAttribute("aria-pressed"))),["true","false","true"],"(a) the layers stay");
            await page.waitForSelector(".line-row.selected",{timeout:5000});
            assert.strictEqual(await page.locator("#app-main .map-line.selected").count(),1,"(a) the line stays selected on the map");
            assert.strictEqual(await page.locator("dialog[open]").count(),0,"(a) the restored selection opens no sheet");
            await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row",{hasText:"Cache A"}).click();
            const profile=await page.locator(".point-detail .gate-profile").innerText();
            assert(profile.includes("1a2b3c4d")&&profile.includes("sat"),`(a) the gate profile comes with its limits from the cached map: ${profile}`);
            // The stamp needs the first map round and the tracking answer; the tracking answer is held for 4 s.
            await waitFor(()=>mockBoard.liveAnswered>liveBefore,"(a) one answered live poll",5000);
            await page.waitForTimeout(800);
            stamp=await mapStamp();
            assert.strictEqual(stamp.state,"refreshing","(a) a live answer alone does not confirm the cached map");
            const overlap=await page.evaluate(()=>{const box=node=>node.getBoundingClientRect(),hit=(a,b)=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom,
              stamp=box(document.querySelector(".map-canvas .stale-stamp"));return{menu:hit(stamp,box(document.querySelector(".map-menu > summary"))),tools:hit(stamp,box(document.querySelector(".map-tools"))),width:stamp.width};});
            assert(overlap.width>0&&!overlap.menu&&!overlap.tools,`(a) the stamp overlaps neither the menu nor the tools ${JSON.stringify(overlap)}`);
            await mapFresh("(a)");
            mockBoard.projectDelay=0;
            assert(requestLog.slice(trackingAsked).some(entry=>entry.path==="/api/tracking"&&entry.method==="GET"&&!entry.search),"(a) the tracking state was read");
            assert.deepStrictEqual(mapCounts(),before,"(a) no map read for an unchanged revision");
            // Back to the defaults for the next steps: zoom 100 %, every layer on.
            await page.locator(".map-tools").getByRole("button",{name:"Fit project",exact:true}).click();
            await page.locator(".map-layers").getByRole("button",{name:"Points",exact:true}).click();
            await page.waitForFunction(()=>document.querySelectorAll(".map-layers .btn[aria-pressed='true']").length===3&&document.querySelector(".map-world").style.transform.endsWith("scale(1)"));
          });
          await step("(b) a delta adds points in place, on the page and on return",async()=>{
            await openMap("projects/p1",["Cache A","Cache B"]);
            await page.waitForSelector(".line-row.selected");
            await page.evaluate(()=>{document.querySelector(".map-tools").__probe="tools";document.querySelector("details.map-menu").__probe="menu";});
            const zoom=(await mapTransform(page)).scale,before=mapCounts(),since=mapModel.revision;
            mapModelAddPoint("p1",mapPoint("c3","Cache C",80000));
            mapModelAddVertex("p1","l1",[800150000,5000150000,101500]);
            await namesAre(["Cache A","Cache B","Cache C"],"(b) on the page");
            await page.waitForTimeout(500);
            assert.deepStrictEqual(mapCounts(),{full:before.full,delta:before.delta+1},"(b) exactly one delta request");
            assert(lastMapSearch().includes(`since_revision=${since}`),`(b) the delta asks since ${since}: ${lastMapSearch()}`);
            assert.deepStrictEqual(await listNames(),["Cache A","Cache B","Cache C"],"(b) the point list has the new point");
            const panel=await page.evaluate(()=>({summary:(tab=>[tab.firstElementChild.textContent,tab.querySelector(".kit-count").textContent])(document.querySelector('[data-project-tab="points"]')),
              counts:document.querySelector(".project-counts").textContent,vertices:document.querySelector(".map-line .map-stroke").getAttribute("points").trim().split(" ").length,
              tools:document.querySelector(".map-tools").__probe??null,menu:document.querySelector("details.map-menu").__probe??null,
              selected:document.querySelectorAll(".line-row.selected").length,sheets:document.querySelectorAll("dialog[open]").length,zoom:Number(/scale\(([\d.]+)\)/.exec(document.querySelector(".map-world").style.transform)[1])}));
            assert.deepStrictEqual(panel.summary,["Object points","3"],`(b) the tab counts the new point ${JSON.stringify(panel)}`);
            assert(panel.counts.includes("3 object points"),`(b) the project counts follow ${JSON.stringify(panel)}`);
            assert.strictEqual(panel.vertices,3,"(b) the line has the new line point");
            assert.deepStrictEqual([panel.tools,panel.menu,panel.selected,panel.sheets,panel.zoom],["tools","menu",1,0,zoom],"(b) tools, menu, selection and zoom stay, no sheet opens");
            await go(page,"measure",".readiness-hero");
            const away=mapCounts();
            mapModelAddPoint("p1",mapPoint("c4","Cache D",90000));
            await shownWithin("projects/p1",".map-workspace");
            assert.strictEqual(await skeletonSeen(),false,"(b) no skeleton on return");
            await namesAre(["Cache A","Cache B","Cache C","Cache D"],"(b) on return");
            await mapFresh("(b)");
            await answered(1,"(b) settled");
            assert.deepStrictEqual(mapCounts(),{full:away.full,delta:away.delta+1},"(b) on return exactly one delta request, no full read");
          });
          await step("(b2) recording between two tracking reads renders the confirmed view once, without a revalidation loop",async()=>{
            // Review #29b (1): p1 is active with mixed frames whose counts grow on every tracking read; on return a delta is
            // still pending when the read answers. One read, one re-render after the map round, no aborted map request.
            const p1=tracking.projects.find(item=>item.id==="p1"),savedActive=structuredClone(live.active_project);
            Object.assign(p1,{frames:{ETRS89:40,unknown:2},mixed_frames:true,unknown_frames:false});
            tracking.active_project_id="p1";live.active_project={id:"p1",name:"Project",line_count:1,point_count:2};
            const failed=[],onFailed=request=>{if(request.url().includes("/api/tracking/map"))failed.push(new URL(request.url()).search);};
            try{
              await openMap("projects/p1");
              await mapFresh("(b2) before");
              await go(page,"measure",".readiness-hero");
              const names=[...mapModel.maps.p1.points.map(point=>point.name),"Cache R"];
              mapModelAddPoint("p1",mapPoint("c9","Cache R",97000));
              mockBoard.onTrackingRead=()=>{p1.frames.ETRS89+=1;};
              mockBoard.mapDelay=2500;mockBoard.projectDelay=800;
              page.on("requestfailed",onFailed);
              const mark=requestLog.length;
              await shownWithin("projects/p1",".map-workspace");
              await namesAre(names,"(b2) the delta catches up");
              await mapFresh("(b2)");
              await page.evaluate(()=>{document.querySelector(".map-workspace").__probe="confirmed";});
              mockBoard.mapDelay=0;mockBoard.projectDelay=0;
              await answered(3,"(b2) settled");
              const reads=requestLog.slice(mark).filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET"&&!entry.search).length;
              // One revalidation read of the page; since R-104 (#139) the frame block of the first (then replaced) view may add
              // one throttled read of its own, triggered by the revision the recorded point raised; it re-renders nothing.
              assert(reads>=1&&reads<=2,"(b2) one revalidation read (plus at most one frame-block read) after the return: "+reads);
              assert.strictEqual(await page.evaluate(()=>document.querySelector(".map-workspace").__probe??null),"confirmed","(b2) no further re-render");
              assert.deepStrictEqual(failed,[],"(b2) no map request was aborted");
              assert.strictEqual((await mapStamp()).state,"fresh","(b2) the confirmed view is fresh");
              // The confirmed view shows the tally of the newest read taken (#139 fix round 4). Since R-105 the recording line
              // keeps the frame block from reading, so that is the revalidation; a frame-block read taken before the rebuild
              // would be the newer one, and the rebuild would show its tally.
              const frames=await page.locator('#app-main [data-frame-block]').innerText();
              assert(frames.includes("ETRS89 "+(40+reads)),`(b2) the tally of the newest of ${reads} read(s) is shown: ${frames}`);
            }finally{
              page.off("requestfailed",onFailed);mockBoard.onTrackingRead=null;mockBoard.mapDelay=0;mockBoard.projectDelay=0;live.active_project=savedActive;
              delete p1.frames;delete p1.mixed_frames;delete p1.unknown_frames;
            }
          });
          await step("(c) a project removed elsewhere ends the cached map",async()=>{
            await go(page,"measure",".readiness-hero");
            const removed=tracking.projects.find(item=>item.id==="p1");
            tracking.projects=tracking.projects.filter(item=>item!==removed);
            try{
              mockBoard.projectDelay=1500;
              await shownWithin("projects/p1",".map-workspace");
              const stamp=await mapStamp();
              assert(stamp&&stamp.state==="refreshing","(c) the cached map shows first, with its stamp");
              await page.waitForSelector("#app-main .empty-state h2",{timeout:10000});
              mockBoard.projectDelay=0;
              assert.strictEqual(await page.locator("#app-main .empty-state h2").innerText(),"Project not found");
              assert.strictEqual(await page.locator("#app-main .map-position").count(),0,"(c) no position from the cache");
              const mark=requestLog.length;
              await page.waitForTimeout(5000);
              const later=requestLog.slice(mark).filter(entry=>entry.path==="/api/ui/live"||entry.path==="/api/tracking/map").map(entry=>entry.path);
              assert.deepStrictEqual(later,[],"(c) the map poll has ended");
              const full=mockBoard.mapRequests;
              await go(page,"measure",".readiness-hero");
              await page.evaluate(()=>{window.__skeletonSeen=false;});
              await go(page,"projects/p1","#app-main .empty-state h2");
              assert.strictEqual(await skeletonSeen(),true,"(c) the entry is gone: the skeleton shows");
              assert.strictEqual(await page.locator("#app-main .empty-state h2").innerText(),"Project not found");
              assert.strictEqual(mockBoard.mapRequests,full,"(c) no map read for a missing project");
            }finally{mockBoard.projectDelay=0;tracking.projects=[removed,...tracking.projects];}
          });
          await step("(d) a hidden browser tab returns to the cached map",async()=>{
            await openMap("projects/p1");
            mockBoard.projectDelay=1500;
            try{
              await page.evaluate(()=>{window.__skeletonSeen=false;Object.defineProperty(document,"hidden",{configurable:true,get:()=>true});document.dispatchEvent(new Event("visibilitychange"));});
              await page.waitForTimeout(300);
              await page.evaluate(()=>{Object.defineProperty(document,"hidden",{configurable:true,get:()=>false});document.dispatchEvent(new Event("visibilitychange"));});
              await page.waitForSelector('#app-main .map-canvas .stale-stamp[data-stamp="refreshing"]',{state:"attached",timeout:3000});
              assert.strictEqual(await skeletonSeen(),false,"(d) no skeleton after the tab returns");
              await mapFresh("(d)");
            }finally{mockBoard.projectDelay=0;await page.evaluate(()=>{delete document.hidden;});}
          });
          await step("(e) the cache never reports a live state",async()=>{
            await go(page,"measure",".readiness-hero");
            blockLive();
            try{
              await page.waitForFunction(()=>!document.querySelector("#live-state").classList.contains("ok"),null,{timeout:15000});
              await page.evaluate(()=>{window.__pillOk=false;const pill=document.querySelector("#live-state");
                window.__pillObserver=new MutationObserver(()=>{if(pill.classList.contains("ok"))window.__pillOk=true;});window.__pillObserver.observe(pill,{attributes:true,attributeFilter:["class"]});});
              await shownWithin("projects/p1",".map-workspace");
              await page.waitForTimeout(2000);
              assert.strictEqual(await page.evaluate(()=>window.__pillOk||document.querySelector("#live-state").classList.contains("ok")),false,"(e) the pill is not live from the cache");
            }finally{mockBoard.releaseLive();await page.evaluate(()=>{if(window.__pillObserver)window.__pillObserver.disconnect();});}
            await answered(1,"(e) a live answer after the release");
          });
          await step("(f) a full answer to a delta request replaces the map and forgets every project page",async()=>{
            mapReset();
            await reload();
            await openMap("projects/p2",["Second A"]);
            await openMap("projects/p1",["Cache A","Cache B"]);
            await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row",{hasText:"Cache A"}).click();
            await page.waitForSelector(".point-row.selected");
            const before=mapCounts();
            mapModel.maps.p1.points=mapModel.maps.p1.points.filter(point=>point.name!=="Cache B").concat([mapPoint("c9","Window New",70000)]);
            mapModel.revision+=1;
            mockBoard.mapFullOnDelta=true;
            try{await namesAre(["Cache A","Window New"],"(f) the new geometry");}finally{mockBoard.mapFullOnDelta=false;}
            await page.waitForTimeout(300);
            assert.deepStrictEqual(mapCounts(),{full:before.full,delta:before.delta+1},"(f) exactly one request with since_revision");
            assert.deepStrictEqual(await listNames(),["Cache A","Window New"],"(f) the point list has exactly the new geometry");
            const selection=await page.evaluate(()=>({rows:document.querySelectorAll(".point-row.selected,.line-row.selected").length,
              features:document.querySelectorAll(".map-point.selected,.map-line.selected").length,card:document.querySelectorAll(".point-detail .point-card,dialog.project-line-sheet[open]").length}));
            assert.deepStrictEqual(selection,{rows:0,features:0,card:0},"(f) the selection is cleared");
            await go(page,"measure",".readiness-hero");
            await page.evaluate(()=>{window.__skeletonSeen=false;});
            await go(page,"projects/p2",".map-workspace");
            assert.strictEqual(await skeletonSeen(),true,"(f) the other project page was forgotten");
          });
          await step("(g) a lower revision or a new boot reloads the cached map in full",async()=>{
            mapReset();
            await reload();
            await openMap("projects/p1",["Cache A","Cache B"]);
            await go(page,"measure",".readiness-hero");
            mapModel.revision=10;mapModel.changes=[];
            mapModel.maps.p1.points=[mapPoint("c1","Restored A",0),mapPoint("c2","Restored B",30000)];
            let before=mapCounts();
            mockBoard.mapDelay=1500;
            await shownWithin("projects/p1",".map-workspace");
            assert.deepStrictEqual(await mapNames(),["Cache A","Cache B"],"(g) the old map shows first");
            assert.strictEqual((await mapStamp()||{}).state,"refreshing","(g) with its stamp");
            await namesAre(["Restored A","Restored B"],"(g) after the full read");
            mockBoard.mapDelay=0;
            await mapFresh("(g)");
            await answered(1,"(g) settled");
            assert.deepStrictEqual(mapCounts(),{full:before.full+1,delta:before.delta},"(g) exactly one full read");
            assert(!lastMapSearch().includes("since_revision"),`(g) the read is full: ${lastMapSearch()}`);
            await go(page,"measure",".readiness-hero");
            live.system.boot_id="b2c3d4e5";
            try{
              mapModel.maps.p1.points[0].name="Rebooted A";
              before=mapCounts();
              await shownWithin("projects/p1",".map-workspace");
              await namesAre(["Rebooted A","Restored B"],"(g) after the new boot");
              await mapFresh("(g) new boot");
              await answered(1,"(g) new boot settled");
              assert.deepStrictEqual(mapCounts(),{full:before.full+1,delta:before.delta},"(g) a new boot: exactly one full read");
            }finally{live.system.boot_id=savedBoot;}
          });
          await step("(h) an own restore forgets the cached maps of the same project ids",async()=>{
            mapReset();
            await reload();
            await openMap("projects/p1",["Cache A","Cache B"]);
            await openMap("projects/p2",["Second A"]);
            mapModel.restore={p1:{lines:[],points:[mapPoint("c1","Backup A",0),mapPoint("c2","Backup B",40000)]},p2:{lines:[],points:[mapPoint("d1","Backup Second",10000)]}};
            await go(page,"projects",".project-list");
            await page.evaluate(()=>{document.querySelector("details.data-management").open=true;});
            const backup={name:"backup.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({kind:"survey_backup",schema_version:5,
              projects:[{id:"p1",name:"Project",lines:[],points:[]},{id:"p2",name:"Archive",lines:[],points:[]}]}))};
            const [chooser]=await Promise.all([page.waitForEvent("filechooser"),page.locator("details.data-management").getByRole("button",{name:"Restore backup",exact:true}).click()]);
            await chooser.setFiles(backup);
            await page.locator("dialog.action-sheet").getByRole("button",{name:"Restore backup",exact:true}).waitFor();
            await page.evaluate(()=>{window.__mapPointNames=[];new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes){if(node.nodeType!==1)continue;
              for(const point of [...(node.matches(".map-point")?[node]:[]),...node.querySelectorAll(".map-point")])window.__mapPointNames.push(point.getAttribute("aria-label"));}}).observe(document,{childList:true,subtree:true});});
            await page.locator("dialog.action-sheet").getByRole("button",{name:"Restore backup",exact:true}).click();
            await waitFor(()=>mapModel.restore===null,"(h) the restore reached the device",10000);
            await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false"&&document.querySelector(".project-list"));
            const before=mapCounts();
            for(const [hash,names] of [["projects/p1",["Backup A","Backup B"]],["projects/p2",["Backup Second"]]]){
              await page.evaluate(()=>{window.__skeletonSeen=false;});
              await go(page,hash,".map-workspace");
              assert.strictEqual(await skeletonSeen(),true,`(h) ${hash} opens with the skeleton`);
              await namesAre(names,`(h) ${hash}`);
            }
            assert.deepStrictEqual(mapCounts(),{full:before.full+2,delta:before.delta},"(h) one full read per project");
            const seen=await page.evaluate(()=>window.__mapPointNames);
            assert(seen.length>0&&!seen.some(label=>["Cache A","Cache B","Second A"].some(name=>label.endsWith(": "+name))),`(h) no point of the old geometry after the restore ${JSON.stringify(seen)}`);
          });
          await step("(i) a frame assignment and its undo show the project without a cached render",async()=>{
            mapReset();
            // #139: a line of this project that records locks the assignment; this step needs no recording line.
            const recordingLine=live.active_line;live.active_line=null;
            frameMock.on=true;frameReset();
            try{
              await reload();
              await openMap("projects/p1",["Cache A","Cache B"]);
              await page.locator('[data-action="assign-frame"]').click();
              await page.locator("dialog[open] input[name=reference_frame]").fill(FRAME_NAME);
              const watch=()=>page.evaluate(()=>{window.__skeletonSeen=false;window.__stampSeen=false;new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)
                if(node.nodeType===1&&(node.matches(".stale-stamp")||node.querySelector(".stale-stamp")))window.__stampSeen=true;}).observe(document,{childList:true,subtree:true});});
              await watch();
              await page.locator("dialog[open] button[type=submit]").click();
              await page.waitForSelector('[data-frame-block="assigned"]',{timeout:10000});
              await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
              assert.deepStrictEqual(await page.evaluate(()=>({skeleton:window.__skeletonSeen,stamp:window.__stampSeen})),{skeleton:true,stamp:false},"(i) the assignment shows without a cached render");
              assert((await page.locator('[data-frame-block="assigned"]').innerText()).includes(FRAME_NAME),"(i) the assigned block");
              await page.locator('[data-action="revoke-frame"]').click();
              await page.locator("dialog[open] button[type=submit]").waitFor();
              await watch();
              await page.locator("dialog[open] button[type=submit]").click();
              await page.waitForSelector('[data-frame-block="unknown"]',{timeout:10000});
              await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
              assert.deepStrictEqual(await page.evaluate(()=>({skeleton:window.__skeletonSeen,stamp:window.__stampSeen})),{skeleton:true,stamp:false},"(i) the undo shows without a cached render");
            }finally{frameMock.on=false;frameReset();live.active_line=recordingLine;}
          });
          // #29b Task 7: acceptance of the whole feature. A stale-latched fix never reads as live from the cache, a 12.4 s delta
          // keeps the cached map and its stamp, the map does not shift, every stamp and loading state fits every width and
          // language, and the project round trip never shows an old project. Poll only; the live stream belongs to #27 B.
          const STALE_LATCH_FIX=()=>Object.assign({},saved.fix,{qual:4,fix_status_text:"RTK_FIXED",stale:false,fix_seq:20});
          const noMapPosition=()=>page.evaluate(()=>{const node=document.querySelector(".map-position");return !node||node.classList.contains("hidden")||node.classList.contains("stale")||node.hasAttribute("hidden")||getComputedStyle(node).display==="none";});
          const clearDock=()=>page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
          const overlapOnMap=()=>page.evaluate(()=>{const box=node=>node.getBoundingClientRect(),hit=(a,b)=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom,
            stamp=box(document.querySelector(".map-canvas .stale-stamp")),menu=document.querySelector(".map-menu > summary"),tools=document.querySelector(".map-tools");
            return{menu:hit(stamp,box(menu)),tools:hit(stamp,box(tools)),width:stamp.width};});
          await step("(j) a cached map after a stale-latched fix never reads as live",async()=>{
            mapReset();
            live.current_fix=STALE_LATCH_FIX();live.current_quality.accepted=true;clearVerdict();
            try{
              await reload();
              await openMap("projects/p1",["Cache A","Cache B"]);
              // #117 unit 3: no map chip; the map's position marker reads as fresh.
              await page.waitForFunction(()=>{const node=document.querySelector(".map-position");return Boolean(node)&&!node.classList.contains("stale");},null,{timeout:10000});
              // The same fix_seq now arrives stale: wait for the answered poll that carries it, then for the page to show it.
              live.current_fix=Object.assign({},live.current_fix,{stale:true,fix_age_ms:4200});live.current_quality.accepted=false;
              await page.waitForResponse(async response=>{if(!response.url().includes("/api/ui/live"))return false;
                try{const body=await response.json();return Boolean(body.current_fix&&body.current_fix.stale===true);}catch(error){return false;}},{timeout:15000});
              await page.waitForFunction(()=>{const node=document.querySelector(".map-position");return (!node||node.classList.contains("hidden")||node.classList.contains("stale")||node.hasAttribute("hidden"))&&!document.querySelector("#live-state").classList.contains("ok");},null,{timeout:10000});
              // The pill's data-link names the data link only (it stays live while the answers arrive); the stale position turns its class to error.
              assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"),"held","(j) the stale position holds the pill (R-58)");
              assert.strictEqual(await noMapPosition(),true,"(j) the stale position is not shown as live");
              // Then the link and the project reads fail, and the map comes back from the cache.
              mockBoard.failLive=true;mockBoard.mapFail=true;mockBoard.trackingFail={status:503,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}};
              await clearDock();
              await go(page,"measure",".readiness-hero");
              const within=await shownWithin("projects/p1",".map-workspace");
              assert(within!==null&&within<300,`(j) the cached map within 300 ms (${within} ms)`);
              assert.strictEqual(await skeletonSeen(),false,"(j) no skeleton");
              const first=await mapStamp();
              assert(first&&first.text.startsWith(asOf("en")),`(j) the stamp names the time of the last load ${JSON.stringify(first)}`);
              await page.waitForSelector('#app-main .map-canvas .stale-stamp[data-stamp="failed"]',{timeout:10000});
              const failed=await mapStamp();
              assert(failed.text.includes(en["ui.cached_failed"]),`(j) the stamp says the update failed ${JSON.stringify(failed)}`);
              await page.waitForTimeout(1500);
              const state=await page.evaluate(()=>({pillOk:document.querySelector("#live-state").classList.contains("ok"),
                feedbackOk:document.querySelectorAll("#feedback-dock .feedback-item.ok").length}));
              assert.strictEqual(await noMapPosition(),true,"(j) no position from the cache");
              assert.strictEqual(state.pillOk,false,"(j) the connection pill is not ok");
              assert.strictEqual(state.feedbackOk,0,"(j) no success message");
            }finally{
              mockBoard.failLive=false;mockBoard.mapFail=false;mockBoard.trackingFail=null;live.current_fix=Object.assign({},STALE_LATCH_FIX(),{fix_seq:21});live.current_quality.accepted=true;
            }
            await go(page,"measure",".readiness-hero");
          });
          await step("(k) a 12.4 s map update with a cached map keeps the map and its stamp",async()=>{
            mapReset();
            await reload();
            await openMap("projects/p1",["Cache A","Cache B"]);
            await go(page,"measure",".readiness-hero");
            mapModelAddPoint("p1",mapPoint("c5","Slow New",95000));
            const before=mapCounts();
            mockBoard.mapDelay=12400;
            const start=Date.now();
            try{
              const within=await shownWithin("projects/p1",".map-workspace");
              assert(within!==null&&within<300,`(k) the cached map within 300 ms (${within} ms)`);
              assert.strictEqual(await skeletonSeen(),false,"(k) no skeleton");
              for(const at of [6000,12000]){
                await page.waitForTimeout(Math.max(0,start+at-Date.now()));
                const stamp=await mapStamp();
                assert(stamp&&stamp.state==="refreshing",`(k) the stamp still says refreshing after ${at/1000} s ${JSON.stringify(stamp)}`);
                assert.strictEqual(await page.locator("#app-main .notice.critical, #feedback-dock .feedback-item.critical, #app-main .skeleton-status").count(),0,`(k) no error and no skeleton after ${at/1000} s`);
                assert.deepStrictEqual(await mapNames(),["Cache A","Cache B"],`(k) the cached map stays after ${at/1000} s`);
              }
              await namesAre(["Cache A","Cache B","Slow New"],"(k) after the delta answer");
              await mapFresh("(k)");
              const took=Date.now()-start;
              console.log(`router-cache: 12.4 s case: the stamp turned fresh ${took} ms after the cached map appeared`);
              assert.deepStrictEqual(await listNames(),["Cache A","Cache B","Slow New"],"(k) the point list has the new point");
              assert.deepStrictEqual(mapCounts(),{full:before.full,delta:before.delta+1},"(k) one delta request, no full read");
            }finally{mockBoard.mapDelay=0;}
          });
          await step("(l) the map does not shift over 10 answered map polls with a delta, 360 EN",async()=>{
            mapReset();
            await page.setViewportSize({width:360,height:800});
            await reload();
            await openMap("projects/p1",["Cache A","Cache B"]);
            await page.evaluate(()=>{window.__cls=0;});
            const polls=mockBoard.liveAnswered,before=mapCounts();
            await answered(3,"(l) before the delta");
            mapModelAddPoint("p1",mapPoint("c6","Shift Probe",85000));
            await answered(7,"(l) after the delta");
            assert(mockBoard.liveAnswered-polls>=10,"(l) at least 10 answered polls");
            assert.strictEqual(mapCounts().delta,before.delta+1,"(l) the run included one delta");
            await namesAre(["Cache A","Cache B","Shift Probe"],"(l)");
            const cls=await page.evaluate(()=>window.__cls);
            console.log(`router-cache: CLS map 360 en = ${cls.toFixed(5)}`);
            assert(cls<0.01,`(l) layout shift ${cls} must stay below 0.01`);
          });
          // Layout matrix: loading status, refreshing and failed stamps on library, archive and map, every width, both languages.
          const MATRIX_WIDTHS=[320,360,390,480,1280];
          const FAILURE_503={status:503,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}};
          for(const lang of ["en","de"]){
            const texts=i18n.dictionaries[lang];
            await step(`(m) ${lang.toUpperCase()}: loading status and cancel button at every width`,async()=>{
              mapReset();
              await page.setViewportSize({width:360,height:800});
              await setLanguage(page,lang);
              mockBoard.projectDelay=7000;
              try{
                await page.evaluate(()=>{location.hash="projects";});
                await page.waitForSelector(".skeleton-status:not([hidden])",{timeout:5000});
                for(const width of MATRIX_WIDTHS){
                  await page.setViewportSize({width,height:800});
                  await page.waitForTimeout(150);
                  assertLayout(await layoutAudit(page),`(m) loading status ${lang} ${width}`);
                  const cancel=await page.locator("[data-loading-cancel]").boundingBox();
                  assert(cancel&&cancel.width>=47.5&&cancel.height>=47.5,`(m) ${lang} ${width}: the cancel button is at least 48 x 48 ${JSON.stringify(cancel)}`);
                  assert.strictEqual(await page.locator("[data-loading-cancel]").innerText(),texts["ui.loading_cancel"],`(m) ${lang}: the cancel text`);
                }
              }finally{mockBoard.projectDelay=0;}
              await page.waitForSelector(".project-list",{timeout:15000});
              await go(page,"archive",".archive-library");
              await go(page,"projects/p1",".map-workspace");
              await go(page,"measure",".readiness-hero");
            });
            for(const width of MATRIX_WIDTHS)await step(`(m) ${lang.toUpperCase()} ${width}: refreshing and failed stamps on library, archive and map`,async()=>{
              await page.setViewportSize({width,height:800});
              for(const [hash,selector] of [["projects",".project-list"],["archive",".archive-library"],["projects/p1",".map-workspace"]]){
                const label=`(m) ${lang} ${width} #${hash}`;
                await go(page,"measure",".readiness-hero");
                mockBoard.trackingFail=null;mockBoard.projectDelay=3500;
                try{
                  const within=await shownWithin(hash,selector);
                  assert(within!==null&&within<300,`${label}: the cached page within 300 ms (${within} ms)`);
                  const refreshing=await stampState();
                  assert(refreshing&&refreshing.state==="refreshing"&&refreshing.visibility==="visible"&&refreshing.text.startsWith(asOf(lang)),`${label}: refreshing stamp ${JSON.stringify(refreshing)}`);
                  assertLayout(await layoutAudit(page),`${label} refreshing`);
                  if(hash==="projects/p1"){const overlap=await overlapOnMap();assert(overlap.width>0&&!overlap.menu&&!overlap.tools,`${label} refreshing: the stamp overlaps the menu or the tools ${JSON.stringify(overlap)}`);}
                }finally{mockBoard.projectDelay=0;}
                await go(page,"measure",".readiness-hero");
                mockBoard.trackingFail=FAILURE_503;
                try{
                  await shownWithin(hash,selector);
                  await page.waitForSelector('#app-main .stale-stamp[data-stamp="failed"]',{timeout:10000});
                  const failed=await stampState();
                  assert(failed.text.includes(texts["ui.cached_failed"])&&failed.buttonVisible,`${label}: failed stamp ${JSON.stringify(failed)}`);
                  assert(failed.buttonWidth>=47.5&&failed.buttonHeight>=47.5,`${label}: Try again is at least 48 x 48 ${JSON.stringify(failed)}`);
                  assertLayout(await layoutAudit(page),`${label} failed`);
                  if(hash==="projects/p1"){const overlap=await overlapOnMap();assert(overlap.width>0&&!overlap.menu&&!overlap.tools,`${label} failed: the stamp overlaps the menu or the tools ${JSON.stringify(overlap)}`);}
                }finally{mockBoard.trackingFail=null;}
              }
              await go(page,"measure",".readiness-hero");
            });
          }
          await step("(n) a language change with a stamp keeps the cached library",async()=>{
            mapReset();
            await page.setViewportSize({width:390,height:800});
            await setLanguage(page,"en");
            await go(page,"projects",".project-list");
            await go(page,"measure",".readiness-hero");
            mockBoard.projectDelay=5000;
            try{
              await shownWithin("projects",".project-list");
              const english=await stampState();
              assert(english&&english.state==="refreshing"&&english.text.startsWith(asOf("en")),`(n) EN stamp ${JSON.stringify(english)}`);
              await page.evaluate(()=>{window.__skeletonSeen=false;RtkI18n.setLanguage("de");});
              await page.waitForFunction(prefix=>{const text=document.querySelector("#app-main .stale-stamp .stale-stamp-text");return Boolean(text&&text.textContent.startsWith(prefix));},asOf("de"),{timeout:3000});
              assert.strictEqual(await skeletonSeen(),false,"(n) no skeleton after the language change");
              const german=await stampState();
              assert(german.state==="refreshing"&&german.text.includes(i18n.dictionaries.de["ui.cached_refreshing"]),`(n) DE stamp ${JSON.stringify(german)}`);
              assert.strictEqual(await page.locator(".project-list .project-card").count(),2,"(n) the library comes from the cache");
            }finally{mockBoard.projectDelay=0;await setLanguage(page,"en");}
          });
          await step("(o) the whole round trip: open, reopen, delta, export entry, archive, reactivate, open again",async()=>{
            mapReset();
            archiveMock.on=true;archiveMock.projects={};
            const projectNames=()=>page.$$eval("#app-main .project-card b",nodes=>nodes.map(node=>node.textContent));
            const archiveNames=()=>page.$$eval("#app-main .archive-card .kit-list-row b",nodes=>nodes.map(node=>node.textContent));
            try{
              await page.setViewportSize({width:390,height:800});
              await reload();
              // The archive view is cached before p1 leaves it, so a forgotten entry would show the old list.
              await go(page,"archive",".archive-library");
              assert(!(await archiveNames()).includes("Project"),"(o) p1 is not archived yet");
              await go(page,"projects",".project-list");
              const full0=mockBoard.mapRequests;
              await go(page,"projects/p1",".map-workspace");
              await namesAre(["Cache A","Cache B"],"(o) first open");
              assert.strictEqual(mockBoard.mapRequests,full0+1,"(o) the first open reads the whole map");
              await go(page,"projects",".project-list");
              mockBoard.projectDelay=1500;
              const within=await shownWithin("projects/p1",".map-workspace");
              assert(within!==null&&within<300&&(await skeletonSeen())===false,`(o) the second open comes from the cache (${within} ms)`);
              assert.strictEqual((await mapStamp()||{}).state,"refreshing","(o) with its stamp");
              await mapFresh("(o) second open");
              mockBoard.projectDelay=0;
              assert.strictEqual(mockBoard.mapRequests,full0+1,"(o) the second open reads no whole map");
              mapModelAddPoint("p1",mapPoint("c7","Round trip point",65000));
              await namesAre(["Cache A","Cache B","Round trip point"],"(o) the delta");
              assert.deepStrictEqual(await listNames(),["Cache A","Cache B","Round trip point"],"(o) the list has the new point");
              await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row",{hasText:"Round trip point"}).click();
              await page.waitForSelector(".point-detail .point-card, .point-detail .gate-profile, .point-row.selected",{timeout:5000});
              assert.strictEqual(await page.locator(".point-row.selected").count(),1,"(o) the point detail is open");
              // The export entry opens its three formats and closes without an export.
              await projectExport(page);
              await page.locator("dialog.export-sheet[open]").waitFor();
              const formats=await page.$$eval("dialog.export-sheet [data-export-format]",nodes=>nodes.map(node=>node.getClientRects().length>0));
              assert.deepStrictEqual(formats,[true,true,true],"(o) three export formats are visible");
              await page.locator("dialog.export-sheet").getByRole("button",{name:en["ui.why_close"],exact:true}).click();
              await page.waitForSelector("dialog.export-sheet",{state:"detached",timeout:5000});
              // Archive the project: both overviews forget it.
              await projectMutation(page,"archive");
              await page.locator("dialog.action-sheet").getByRole("button",{name:"Archive project",exact:true}).click();
              await page.waitForSelector(".project-list",{timeout:10000});
              await page.waitForFunction(()=>location.hash==="#projects"&&document.querySelector("#app-main").getAttribute("aria-busy")==="false");
              assert(!(await projectNames()).includes("Project"),`(o) the library no longer lists the archived project ${JSON.stringify(await projectNames())}`);
              await page.evaluate(()=>{window.__skeletonSeen=false;});
              await go(page,"archive",".archive-library");
              assert.strictEqual(await skeletonSeen(),true,"(o) the archive was forgotten and loads again");
              assert((await archiveNames()).includes("Project"),`(o) the archive lists the project ${JSON.stringify(await archiveNames())}`);
              // Reactivate it: library and map load again, in full.
              await page.locator('.archive-card[aria-label="Project"] .kit-list-row-main').click();
              await page.locator('dialog.archive-sheet[open] [data-archive-action="reactivate"]').click();
              await page.locator("dialog.action-sheet[open]").getByRole("button",{name:"Reactivate",exact:true}).click();
              await page.waitForSelector('.archive-card[aria-label="Project"]',{state:"detached",timeout:10000});
              await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
              await page.evaluate(()=>{window.__skeletonSeen=false;});
              await go(page,"projects",".project-list");
              assert.strictEqual(await skeletonSeen(),true,"(o) the library loads again after the reactivation");
              assert((await projectNames()).includes("Project"),`(o) the library lists the reactivated project ${JSON.stringify(await projectNames())}`);
              const full1=mockBoard.mapRequests;
              await page.evaluate(()=>{window.__skeletonSeen=false;});
              await go(page,"projects/p1",".map-workspace");
              assert.strictEqual(await skeletonSeen(),true,"(o) the reactivated project opens with the skeleton");
              await namesAre(["Cache A","Cache B","Round trip point"],"(o) the reactivated geometry");
              assert.strictEqual(mockBoard.mapRequests,full1+1,"(o) one whole map read");
              assert.strictEqual(await page.locator("#app-main .stale-stamp").count(),0,"(o) no stamp with an old time");
            }finally{archiveMock.on=false;archiveMock.projects={};}
          });
          await go(page,"measure",".readiness-hero");
        }finally{
          Object.assign(mapModel,{on:false,maps:{},changes:[],restore:null});mockBoard.mapFullOnDelta=false;mockBoard.mapDelay=0;live.system.boot_id=savedBoot;
        }
      }finally{
        mockBoard.mutateProjects=false;mockBoard.projectDelay=0;mockBoard.trackingFail=null;mockBoard.mapDelay=0;mockBoard.mapFail=false;archiveMock.on=false;
        tracking.projects=savedTracking.projects;tracking.archives=savedTracking.archives;
      }
      assert.deepStrictEqual(errors,[]);
    }finally{
      mockBoard.liveVary=false;mockBoard.captureState=null;mockBoard.actionAnswers={};
      live.current_fix=saved.fix;live.current_quality.accepted=saved.accepted;live.active_line=saved.line;live.active_project=saved.project;
      live.measurement_progress=saved.progress;live.quality_streak=saved.streak;
    }
    assert.deepStrictEqual(failures,[],"router-cache failures");
    await browser.close();console.log("router-cache-browser=ok");return;
  }
  if(process.argv.includes("--live-stream-only")){
    // #27 B4: the field app takes its live state from the event stream and falls back to polling. Two kinds of streams: the
    // page's own EventSource against a route.fulfill answer (spike, old firmware) and a test EventSource that the harness
    // drives (window.__rtkStream, see the init script). Timings are real: the client's watchdog and data age run on the page clock.
    const errors=[],failures=[];page.on("pageerror",error=>errors.push(error.message));
    const i18n=require(root+"/i18n.js"),dictionaries={en:i18n.dictionaries.en,de:i18n.dictionaries.de};
    const sleep=ms=>page.waitForTimeout(ms);
    const waitFor=async(check,message,timeout=8000)=>{const end=Date.now()+timeout;while(!check()){if(Date.now()>end)assert.fail(message);await sleep(50);}};
    const link=()=>page.locator("#live-state").getAttribute("data-link");
    const liveRequests=since=>requestLog.slice(since).filter(entry=>entry.path==="/api/ui/live").length;
    const eventRequests=since=>requestLog.slice(since).filter(entry=>entry.path==="/api/events").length;
    const instances=()=>page.evaluate(()=>window.__rtkStream.instances.map(instance=>instance.readyState));
    // One live frame from the fixture's current state, with patches; each push parses to a new current_fix object (new data).
    const frame=(patch={})=>JSON.stringify({...servedLive(),...patch});
    const push=(name,data,index)=>page.evaluate(([name,data,index])=>window.__rtkStream.push(name,data,index===undefined?undefined:window.__rtkStream.instances[index]),[name,data,index]);
    const pushLive=(patch,index)=>push("live",frame(patch),index);
    const projectText=()=>page.locator("#view-title").innerText();
    const projectNamed=(name,timeout=3000)=>page.waitForFunction(name=>document.querySelector("#view-title")?.textContent===name,name,{timeout});
    const step=async(name,run)=>{console.log("live-stream: "+name);try{await run();}catch(error){failures.push(`${name}: ${error.message}`);console.log(`live-stream: FAILED ${name}: ${error.message}`);}};
    // A fresh page load on the hash, the first poll answered (mountMeasure polls once), the stream (test or real) opened.
    const load=async(hash,{lang="en",mode="fake",selector=".readiness-hero"}={})=>{
      const answered=mockBoard.liveAnswered;
      await page.evaluate(([lang,mode,hash])=>{localStorage["rtk-language"]=lang;sessionStorage.setItem("rtk-stream-mode",mode);location.hash=hash;},[lang,mode,hash]);
      await page.reload();
      await page.waitForSelector(selector);
      await waitFor(()=>mockBoard.liveAnswered>answered,"the first poll is answered");
      await sleep(200);
    };
    const saved={fix:live.current_fix,accepted:live.current_quality.accepted,progress:live.measurement_progress,line:live.active_line,project:live.active_project,defaults:live.measurement_defaults};
    try{
      live.current_fix=Object.assign({},saved.fix,{qual:4,fix_status_text:"RTK_FIXED",stale:false,fix_seq:1});
      live.current_quality.accepted=true;clearVerdict();
      await page.setViewportSize({width:390,height:844});

      await step("(a) spike: the page's own EventSource takes a frame from a route.fulfill answer",async()=>{
        streamMock.frame=JSON.parse(frame({active_project:{...live.active_project,name:"Stream Project"}}));
        const before=streamMock.requests.length;
        try{
          await load("measure",{mode:"real"});
          await projectNamed("Project",1000);
          await projectNamed("Stream Project",5000);
        }finally{streamMock.frame=null;}
        assert.strictEqual(streamMock.requests.length-before,1,"one stream request");
        assert.strictEqual((await instances()).length,0,"the test EventSource is not used in real mode");
      });

      for(const [lang,seconds] of [["en",20],["de",20]])await step(`(b) no polls while the stream delivers, ${lang.toUpperCase()} 390`,async()=>{
        await load("measure",{lang});
        const since=requestLog.length,word=dictionaries[lang]["ui.link_live"];
        for(let second=0;second<seconds;second+=1){await pushLive();await sleep(1000);}
        assert.strictEqual(liveRequests(since),0,"no /api/ui/live request after the first render");
        assert.strictEqual(await link(),"live","pill link");
        assert((await page.locator("#live-state").getAttribute("title")).includes(word),`pill word ${word} (#110: in the title)`);
        assert.deepStrictEqual(await instances(),[1],"one stream, never reopened");
        assert.strictEqual(eventRequests(since),0,"no network stream request in test mode");
      });

      await step("(c) data age: silence turns the link lost after 10 s and the stream falls back to 2-s polls after 22 s",async()=>{
        await load("measure");
        const since=requestLog.length;
        await pushLive();
        const silent=Date.now();
        await sleep(5000);
        assert.strictEqual(await link(),"held","held after 5 s (S1 fix wave A3: from 3 s without a frame)");
        // The ticker redraws the pill once a second, so the state may show up to a second after the 10-s threshold.
        await page.waitForFunction(()=>document.querySelector("#live-state").dataset.link==="lost",null,{timeout:Math.max(500,silent+11500-Date.now())});
        assert(Date.now()-silent>=9500,"not lost before 10 s of silence");
        await sleep(Math.max(0,silent+20000-Date.now()));
        assert.strictEqual(liveRequests(since),0,"no poll while the stream is still waited for");
        await waitFor(()=>liveRequests(since)>=1,"the fallback polls at once",5000);
        const fallbackAt=Date.now()-silent;
        assert(fallbackAt>=21000&&fallbackAt<=26000,"fallback after about 22 s, got "+fallbackAt);
        const polls=liveRequests(since);
        await sleep(4600);
        assert(liveRequests(since)-polls>=2,`polls every 2 s after the fallback (${liveRequests(since)-polls} in 4.6 s)`);
        assert.deepStrictEqual(await instances(),[2],"the stream is closed");
        assert.strictEqual(await link(),"live","fresh poll answers turn the link live again");
      });

      await step("(d) heartbeats alone keep the stream but not the data age",async()=>{
        await load("measure");
        const since=requestLog.length,start=Date.now();
        for(let beat=0;beat<5;beat+=1){await push("heartbeat",{t:beat});await sleep(Math.max(0,start+(beat+1)*5000-Date.now()));
          if(beat===2)assert.strictEqual(await link(),"lost","lost after 15 s with heartbeats only");}
        assert.strictEqual(liveRequests(since),0,"no poll while heartbeats arrive");
        assert.deepStrictEqual(await instances(),[1],"the stream stays open");
      });

      await step("(e) bye session closes the stream and leads to the sign-in",async()=>{
        await load("measure");
        const since=requestLog.length;
        mockBoard.liveAnswers=[{status:401}];
        await push("bye",{reason:"session"});
        await page.waitForURL(url=>url.search.startsWith("?return="),{timeout:5000});
        const signIn=requestLog.findIndex((entry,index)=>index>=since&&entry.path==="/"&&entry.search.startsWith("?return="));
        assert(signIn>=0,"the sign-in page was asked for");
        assert.strictEqual(requestLog.slice(since,signIn).filter(entry=>entry.path==="/api/ui/live").length,1,"one poll after the bye, answered 401");
        mockBoard.liveAnswers=[];
      });

      await step("(f) an older firmware refuses the stream: polling, one new attempt per 30 s",async()=>{
        const before=streamMock.requests.length;
        await load("measure",{mode:"real"});
        const since=requestLog.length,start=Date.now();
        await waitFor(()=>liveRequests(since)>=2,"polls run like before the stream",7000);
        assert.strictEqual(streamMock.requests.length-before,1,"one /api/events request so far");
        await sleep(Math.max(0,start+25000-Date.now()));
        assert.strictEqual(streamMock.requests.length-before,1,"still one request after 25 s");
        await waitFor(()=>streamMock.requests.length-before>=2,"the second attempt",12000);
        const gap=streamMock.requests[before+1]-streamMock.requests[before];
        assert(gap>=29000&&gap<=32000,"the attempts are 30 s apart, got "+gap);
        await sleep(1500);
        assert.strictEqual(streamMock.requests.length-before,2,"exactly two requests");
        assert(liveRequests(since)>=10,"polling continued");
      });

      await step("(g) a hidden tab closes the stream, a visible one opens a new one",async()=>{
        await load("measure");
        const setHidden=hidden=>page.evaluate(hidden=>{Object.defineProperty(document,"hidden",{configurable:true,get:()=>hidden});document.dispatchEvent(new Event("visibilitychange"));},hidden);
        assert.deepStrictEqual(await instances(),[1]);
        try{
          await setHidden(true);
          assert.deepStrictEqual(await instances(),[2],"closed while hidden");
          await setHidden(false);
          await sleep(300);
          assert.deepStrictEqual(await instances(),[2,1],"one new stream when visible again");
        }finally{await page.evaluate(()=>{delete document.hidden;});}
      });

      await step("(h) an own change renews the stream and the old generation changes nothing",async()=>{
        const defaults=samples=>({antenna_height_m:2,reference_frame:"",reference_frame_epoch:"",samples});
        live.measurement_defaults=defaults(5);mockBoard.gateSamples=5;
        await load("measure/setup",{selector:".field-setup-layout"});
        const pressed=()=>page.locator('.measurement-choice button[aria-pressed="true"]').getAttribute("data-method");
        const waitPressed=(method,timeout=3000)=>page.waitForFunction(method=>document.querySelector('.measurement-choice button[aria-pressed="true"]')?.dataset.method===method,method,{timeout});
        await pushLive();
        await waitPressed("5");
        assert.deepStrictEqual(await instances(),[1]);
        await page.locator('.measurement-choice button[data-method="10"]').click();
        await waitPressed("10",2000);
        assert.deepStrictEqual(await instances(),[2,1],"the old generation is closed, a new one is open");
        await pushLive({measurement_defaults:defaults(5)},0);
        await sleep(500);
        assert.strictEqual(await pressed(),"10","a frame of the old generation changes nothing");
        await pushLive({measurement_defaults:defaults(1)},1);
        await waitPressed("1");
      });

      await step("(i) a measurement keeps its own progress poll, the stream waits",async()=>{
        await load("measure");
        mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];trackingPostLog.length=0;
        live.active_project={id:"p1",name:"Project",line_count:1,point_count:31};projectRow().point_count=31;
        live.active_line={id:"l7",name:"Field route",state:"recording",recording_mode:"route",vertex_count:12,length_m:8.5,recording_sec:30};
        syncCandidate();
        live.measurement_progress={active:false,collected:0,total:5};
        await pushLive();
        // Positive control: outside a measurement a frame is taken.
        await pushLive({active_project:{...live.active_project,name:"Stream Project"}});
        await projectNamed("Stream Project");
        await pushLive();
        await projectNamed("Project");
        mockBoard.actionAnswers.add_vertex={delay:5000};
        await page.evaluate(()=>{const button=[...document.querySelectorAll(".field-actions > button")].find(node=>node.dataset.action==="add-vertex");if(!button)throw new Error("Add line point missing");button.click();});
        await page.locator(".measurement-sheet[open]").waitFor();
        live.measurement_progress={active:true,mode:"fixed",phase:"collecting",collected:3,total:5,elapsed_sec:2,rejected_samples:0};
        const progressBefore=await page.evaluate(()=>window.__progressAnswers.length),since=requestLog.length;
        for(let step=0;step<20;step+=1){await pushLive({active_project:{...live.active_project,name:"Stream Project"}});await sleep(200);}
        const answers=(await page.evaluate(()=>window.__progressAnswers.length))-progressBefore;
        assert(answers>=5,`progress answers keep their 650-ms rhythm (${answers} in 4 s)`);
        await page.waitForFunction(()=>document.querySelector("dialog.measuring-sheet .kit-metric b")?.textContent==="3 / 5");
        assert(!(await projectText()).startsWith("Stream Project"),"frames change nothing during the measurement");
        assert.deepStrictEqual(await instances(),[1],"no fallback, no new stream during the measurement");
        assert.strictEqual(liveRequests(since),0,"no live poll during the measurement");
        live.measurement_progress={active:false,collected:0,total:5};
        await page.locator(".measurement-sheet").waitFor({state:"detached",timeout:8000});
        await sleep(300);
        assert.deepStrictEqual(await instances(),[2,1],"the confirmed answer renewed the stream once");
        await pushLive({active_project:{...live.active_project,name:"Stream Project"}});
        await projectNamed("Stream Project");
      });

      // Codex review finding 2: a page that loads in a hidden background tab or offline opens no stream (it would hold one
      // of the device's three); the visible or online transition opens exactly one.
      for(const start of ["hidden","offline"])await step(`(j) a tab that loads ${start} opens no stream until it is ${start==="hidden"?"visible":"online"}`,async()=>{
        try{
          await page.evaluate(start=>{localStorage["rtk-language"]="en";sessionStorage.setItem("rtk-stream-mode","fake");sessionStorage.setItem("rtk-start",start);location.hash="measure";},start);
          await page.reload();
          await page.waitForSelector(".readiness-hero");
          assert.strictEqual(await page.evaluate(start=>start==="hidden"?document.hidden:!navigator.onLine,start),true,`the page starts ${start}`);
          await sleep(1500);
          assert.deepStrictEqual(await instances(),[],"no stream at the load");
          await page.evaluate(start=>{
            sessionStorage.removeItem("rtk-start");
            if(start==="hidden"){Object.defineProperty(document,"hidden",{configurable:true,get:()=>false});Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"visible"});document.dispatchEvent(new Event("visibilitychange"));}
            else{Object.defineProperty(navigator,"onLine",{configurable:true,get:()=>true});dispatchEvent(new Event("online"));}
          },start);
          await sleep(500);
          assert.deepStrictEqual(await instances(),[1],"exactly one stream afterwards");
        }finally{await page.evaluate(()=>{sessionStorage.removeItem("rtk-start");delete document.hidden;delete document.visibilityState;delete navigator.onLine;});}
      });
    }finally{
      streamMock.frame=null;mockBoard.captureState=null;mockBoard.actionAnswers={};mockBoard.liveAnswers=[];
      live.current_fix=saved.fix;live.current_quality.accepted=saved.accepted;live.measurement_progress=saved.progress;live.active_line=saved.line;live.active_project=saved.project;
      if(saved.defaults===undefined)delete live.measurement_defaults;else live.measurement_defaults=saved.defaults;
    }
    assert.deepStrictEqual(errors,[],"page errors");
    assert.deepStrictEqual(failures,[],"live-stream failures");
    await browser.close();console.log("live-stream-browser=ok");return;
  }
  if(process.argv.includes("--start-line-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const en=require(root+"/i18n.js").dictionaries.en;
    const saved={fix:structuredClone(live.current_fix),accepted:live.current_quality.accepted,line:live.active_line,project:live.active_project},savedProgress=structuredClone(live.measurement_progress);
    const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));await page.waitForTimeout(300);};
    const action=name=>page.locator('.field-actions [data-action="'+({"Start line":"start-line","Object point":"object-point","Choose project":"choose-project"})[name]+'"]');
    const guard=()=>page.locator("dialog.action-sheet .fix-guard");
    const submit=()=>page.locator("dialog.action-sheet").getByRole("button",{name:"Start recording"});
    try{
      await page.evaluate(()=>{localStorage.setItem("rtk-language","en");localStorage.removeItem("rtk-recording-mode");});
      live.current_quality.accepted=false;
      live.current_fix=Object.assign({},saved.fix,{qual:1,stale:false,fix_seq:1});
      live.active_line=null;
      await page.reload();
      await page.waitForFunction(()=>[...document.querySelectorAll(".field-actions button")].some(node=>node.dataset.action==="start-line"&&!node.disabled));
      assert.strictEqual(await action("Start line").isDisabled(),false,"Start line stays available for route recording");
      assert.strictEqual(await action("Object point").isDisabled(),true);
      // #112 B1: the locked point button names its reason itself (no footnote below the bar).
      const lockedPrefix=en["measure.locked"].split("{reason}")[0];
      const pointLocked=async()=>{const reason=action("Object point").locator(".kit-reason");assert.strictEqual(await reason.isVisible(),true,"the point reason is visible");
        const text=await reason.innerText();assert(text.startsWith(lockedPrefix)&&text.length>lockedPrefix.length,"the locked point names a reason: "+text);};
      await pointLocked();
      assert.strictEqual(await action("Start line").locator("small").first().innerText(),en["measure.route_only"]);
      // A running measurement removes the route hint instead of leaving it standing.
      live.measurement_progress=Object.assign({},savedProgress,{active:true,elapsed_sec:3,collected:1,total:5});
      await nextPoll();
      await page.waitForFunction(()=>document.querySelector(".measurement-resume"));
      assert.strictEqual(await action("Start line").locator("small").first().isHidden(),true,"route hint must not stand while a measurement runs");
      live.measurement_progress=Object.assign({},savedProgress);
      await nextPoll();
      await page.waitForFunction(()=>!document.querySelector(".measurement-resume"));
      await pointLocked();
      assert.strictEqual(await action("Start line").locator("small").first().innerText(),en["measure.route_only"]);
      await action("Start line").click();
      await submit().waitFor();
      await page.locator('dialog.action-sheet input[name="name"]').fill("Line A");
      await page.locator('dialog.action-sheet select[name="recording_mode"]').selectOption("survey");
      assert.strictEqual(await submit().isDisabled(),true,"survey submit locks while the gate is closed");
      assert.strictEqual(await guard().isVisible(),true);
      assert.strictEqual(await guard().innerText(),en["ui.start_line_survey_blocked"]);
      await page.locator('dialog.action-sheet select[name="recording_mode"]').selectOption("route");
      assert.strictEqual(await submit().isDisabled(),false,"route submit stays available");
      assert.strictEqual(await guard().innerText(),en["ui.route_without_approval"]);
      // The gate opens while the dialog is open: the survey mode follows the live state.
      live.current_quality.accepted=true;
      await nextPoll();
      await page.locator('dialog.action-sheet select[name="recording_mode"]').selectOption("survey");
      assert.strictEqual(await submit().isDisabled(),false,"survey submit unlocks with the gate");
      assert.strictEqual(await guard().isHidden(),true);
      // A stale position takes precedence over the gate verdict.
      live.current_fix=Object.assign({},live.current_fix,{stale:true,fix_age_ms:4200,fix_seq:2});
      await page.waitForFunction(()=>document.querySelector("dialog.action-sheet .fix-guard").textContent.includes("4 s"));
      assert.strictEqual(await submit().isDisabled(),true);
      assert(!(await guard().isHidden()));
      await page.keyboard.press("Escape");
      await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
      // Without a project the status page explains the next step.
      live.current_quality.accepted=false;
      live.current_fix=Object.assign({},saved.fix,{qual:1,stale:false,fix_seq:3});
      live.active_project=null;
      await page.reload();
      // R-264: the state form names the cause and carries the one project action; the bar has no "Choose project".
      await page.waitForFunction(()=>{const form=document.querySelector("[data-state-form]");return form&&!form.hidden&&form.querySelector("button:not([hidden])");});
      assert.strictEqual(await page.locator("[data-state-form] [data-part=cause]").innerText(),en["field.no_project_cause"]);
      assert.strictEqual(await page.locator('.field-actions [data-action="choose-project"]').count(),0);
      assert.deepStrictEqual(errors,[]);
    }finally{
      live.current_fix=saved.fix;live.current_quality.accepted=saved.accepted;live.active_line=saved.line;live.active_project=saved.project;live.measurement_progress=savedProgress;
    }
    await browser.close();console.log("start-line-browser=ok");return;
  }
  if(process.argv.includes("--project-loading-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const i18nTexts=require(root+"/i18n.js"),texts={en:i18nTexts.dictionaries.en,de:i18nTexts.dictionaries.de};
    // The loading status of the current skeleton: hidden or not, its label and elapsed text, and the cancel button's visibility and size.
    const loadingStatus=()=>page.evaluate(()=>{const status=document.querySelector(".skeleton-status"),cancel=document.querySelector("[data-loading-cancel]");if(!status)return null;const box=cancel&&cancel.getBoundingClientRect();return{hidden:status.hidden||getComputedStyle(status).display==="none",label:status.querySelector(".skeleton-label").textContent,elapsed:status.querySelector(".skeleton-elapsed").textContent,cancelVisible:Boolean(cancel&&!cancel.hidden&&box.width>0),cancelWidth:box?box.width:0,cancelHeight:box?box.height:0,visibleCancels:[...document.querySelectorAll("[data-loading-cancel]")].filter(node=>node.getClientRects().length>0).length};});
    // #117 unit 2: the project map loads behind its own state form (state, cause, one action), not a skeleton.
    const mapStatus=()=>page.evaluate(()=>{const form=document.querySelector("[data-project-map-status]"),cancel=form&&form.querySelector('[data-action="map-cancel"]');if(!form)return null;const box=cancel&&cancel.getBoundingClientRect();return{kind:form.dataset.projectMapStatus,state:form.querySelector('[data-part="state"]').textContent,elapsed:(form.querySelector("[data-map-elapsed]")||{textContent:""}).textContent,cancelVisible:Boolean(cancel&&box.width>0),cancelWidth:box?box.width:0,cancelHeight:box?box.height:0};});
    const observeLoading=async(lang,overviewLabel)=>{
      const mapLabel=lang==="de"?i18nTexts.v2de["Loading project map"]:"Loading project map";
      await page.evaluate(()=>{location.hash="projects/p1";});
      await page.waitForTimeout(500);
      let state=await loadingStatus();
      assert(state&&state.hidden,`${lang}: no loading status before one second`);
      await page.waitForTimeout(700);
      state=await loadingStatus();
      assert(state&&!state.hidden,`${lang}: the loading status shows after one second`);
      assert.strictEqual(state.label,overviewLabel,`${lang}: the current read names what loads`);
      assert(/1 s$/.test(state.elapsed),`${lang}: elapsed text ${state.elapsed}`);
      assert(state.cancelVisible&&state.cancelWidth>=47.5&&state.cancelHeight>=47.5,`${lang}: whole pages offer a 48 px cancel button ${JSON.stringify(state)}`);
      await page.waitForSelector('[data-project-map-status="loading"]',{timeout:15000});
      await page.waitForFunction(()=>/2 s$/.test((document.querySelector("[data-map-elapsed]")||{textContent:""}).textContent),null,{timeout:15000});
      state=await mapStatus();
      assert.strictEqual(state.state,mapLabel,`${lang}: the map names its own loading`);
      assert(state.cancelVisible&&state.cancelWidth>=47.5&&state.cancelHeight>=47.5,`${lang}: the map load offers a 48 px cancel button`);
      assert.strictEqual(await page.locator(".screen-skeleton").count(),0,`${lang}: the page skeleton is gone once the project is known`);
    };
    await page.setViewportSize({width:360,height:800});
    // #92: a known catalog supplies real metadata and actions immediately;
    // map and metadata revalidation proceed independently, once each.
    await go(page,"projects",".project-list");
    const knownProject=tracking.projects.find(item=>item.id==="p1"),knownName=knownProject.name;
    let metadataReads=0;mockBoard.onTrackingRead=()=>{metadataReads++;};
    const knownHold=holdTracking();mockBoard.mapDelay=1500;
    const knownMapRequests=mockBoard.mapRequests,knownMapAsked=page.waitForRequest(request=>request.url().includes("/api/tracking/map"));
    await page.evaluate(()=>{location.hash="projects/p1";});
    await knownMapAsked;
    await page.waitForSelector('[data-project-map-loading]',{timeout:1000});await page.waitForSelector(PROJECT_EXPORT,{timeout:1000});
    assert.strictEqual(await page.locator("#view-title").innerText(),knownName);
    assert((await page.locator('[data-project-map-loading]').innerText()).includes(`${knownProject.line_count} line`),"cached metadata keeps its actual line count");
    await openProjectActions(page);assert(await page.locator('[data-project-action="rename"]').isVisible());await closeProjectOptions(page);
    await page.waitForSelector(".map-workspace");
    assert.strictEqual(await page.locator('.stale-stamp').getAttribute("data-stamp"),"refreshing","the map can finish while metadata revalidation is held");
    knownProject.name=knownName+" refreshed";knownHold.release();mockBoard.trackingHold=null;
    await page.waitForFunction(name=>document.getElementById("view-title").textContent===name,knownProject.name);
    assert.strictEqual(metadataReads,1,"one catalog revalidation, without a second metadata request");
    assert.strictEqual(mockBoard.mapRequests,knownMapRequests+1,"metadata refresh reuses the loaded map");
    mockBoard.onTrackingRead=null;knownProject.name=knownName;mockBoard.mapDelay=0;
    // Failed metadata revalidation also leaves the independently loaded map
    // and the known actions usable, with an explicit stale failure state.
    await go(page,"measure",".readiness-hero");await page.reload();await page.waitForSelector(".readiness-hero");
    await go(page,"projects",".project-list");
    mockBoard.trackingFail={status:503,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}};
    await page.evaluate(()=>{location.hash="projects/p1";});
    await page.waitForSelector('.map-workspace .stale-stamp[data-stamp="failed"]');
    await openProjectActions(page);assert(await page.locator('[data-project-action="rename"]').isVisible(),"metadata failure keeps project actions");await closeProjectOptions(page);
    assert.strictEqual(await page.locator('.map-line').count(),1,"metadata failure keeps independently loaded geometry");
    mockBoard.trackingFail=null;
    await go(page,"measure",".readiness-hero");await page.reload();await page.waitForSelector(".readiness-hero");
    mockBoard.failLive=true;mockBoard.projectDelay=8500;mockBoard.mapDelay=8500;
    const coldMapRequests=mockBoard.mapRequests;
    await observeLoading("en","Loading projects");
    await page.waitForSelector(".map-workspace");
    assert.strictEqual(await page.locator(".skeleton-status,[data-project-map-status]").count(),0,"the loading status is gone with the map");
    assert.strictEqual(mockBoard.mapRequests,coldMapRequests+1,"slow project reads must complete without restarting");
    await page.waitForFunction(()=>document.querySelector(".map-position").classList.contains("hidden"));
    assert.strictEqual(await page.locator(".map-line").count(),1);
    assert.strictEqual(await page.locator(".map-point").count(),2);
    assert(await page.locator(".map-position").evaluate(node=>node.classList.contains("hidden")));
    await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").click();
    await page.waitForSelector("dialog.project-line-sheet[open] .kit-card");
    await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
    // The live answer returns: the position comes back (#117 unit 3: fix and link are the header pill's, the map has no chip).
    mockBoard.failLive=false;live.current_quality.accepted=true;live.current_fix.qual=4;
    await page.waitForFunction(()=>!document.querySelector(".map-position").classList.contains("hidden"));
    // Leaving during the map read (#29b: a reload empties the route cache, so the map is read again).
    await page.evaluate(()=>{location.hash="measure";});await page.reload();await page.waitForSelector(".readiness-hero");
    mockBoard.projectDelay=0;mockBoard.mapDelay=1000;
    await go(page,"projects",".project-list");
    const pending=page.waitForRequest(request=>request.url().includes("/api/tracking/map"));
    await page.evaluate(()=>location.hash="projects/p1");await pending;
    await go(page,"device",".device-overview");
    await page.waitForTimeout(1300);
    assert.strictEqual(await page.locator(".map-workspace").count(),0,"cancelled map must not replace the new page");
    assert.strictEqual(await page.locator(".device-overview").count(),1);
    // #24-UI Task 7 (E27): leave the archive view while /api/tracking is held; the late answer shows nothing and no message.
    tracking.archives=mobileArchives;
    const held=holdTracking(),archiveAsked=page.waitForRequest(request=>new URL(request.url()).pathname==="/api/tracking");
    await page.evaluate(()=>{location.hash="archive";});await archiveAsked;
    await page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
    await clickRoot(page,"measure");
    await page.waitForSelector(".readiness-hero");
    held.release();mockBoard.trackingHold=null;
    await page.waitForTimeout(600);
    assert.strictEqual(await page.locator(".archive-library").count(),0,"a late archive answer must not replace the new page");
    assert.strictEqual(await page.locator("#app-main .empty-state, #app-main .text-link[href='/#projects']").count(),0);
    assert(await page.locator(".readiness-hero").isVisible(),"Measure stays visible");
    assert.strictEqual(await page.locator("#feedback-dock .feedback-item").count(),0,"no message from the abandoned archive view");
    assert.strictEqual(await page.evaluate(()=>location.hash),"#measure");
    // The survey is not available yet (503 survey_loading) or storage is busy: a local error with a retry, never a blank page or a toast only.
    // Without a cached page (#29b: a reload empties the route cache; the cached case is in --router-cache-only).
    await page.reload();await page.waitForSelector(".readiness-hero");
    for(const [hash,ready,code] of[["archive",".archive-library .archive-card","survey_loading"],["projects",".project-list","storage_busy"]]){
      mockBoard.trackingFail={status:503,body:{error:code,message:code==="survey_loading"?"The survey is still loading; try again.":"Storage maintenance in progress. Please wait."}};
      await page.evaluate(value=>{location.hash=value;},hash);
      await page.waitForSelector("#app-main .notice.critical",{timeout:8000});
      assert((await page.locator("#app-main .notice.critical").innerText()).length>0,`${hash}: the error is named`);
      assert.strictEqual(await page.locator("#app-main").getByRole("button",{name:"Try again",exact:true}).count(),1,`${hash}: one retry button`);
      assert.strictEqual(await page.locator(ready).count(),0,`${hash}: no stale content next to the error`);
      assert.strictEqual(await page.locator("#feedback-dock .feedback-item.critical").count(),0,`${hash}: the error is local, not a toast`);
      mockBoard.trackingFail=null;
      await page.locator("#app-main").getByRole("button",{name:"Try again",exact:true}).click();
      await page.waitForSelector(ready);
      assert.strictEqual(await page.locator("#app-main .notice.critical").count(),0,`${hash}: the error is gone after the retry`);
      await go(page,"measure",".readiness-hero");
    }
    // #91 E5: a project map that cannot load (503, a lost connection) leaves the project view without the map, with the
    // project's actions and one map read (no router retry); Try again loads the map. Cold: a reload empties the route cache.
    const fallbackProject=tracking.projects.find(item=>item.id==="p1"),fallbackName=fallbackProject.name;
    const fallback=page.locator("#app-main [data-project-fallback]");
    mockBoard.mutateProjects=true;
    try{
      for(const [label,fail,reason] of[["503",()=>{mockBoard.mapFail=true;},"Storage maintenance in progress. Please wait."],["abort",()=>{mockBoard.mapAbort=true;},null]]){
        await page.reload();await page.waitForSelector(".readiness-hero");
        fail();
        const asked=mockBoard.mapRequests;
        await page.evaluate(()=>{location.hash="projects/p1";});
        await fallback.waitFor({timeout:8000});
        assert.strictEqual(await fallback.locator("[data-project-map-status]").getAttribute("data-project-map-status"),"failed",`${label}: the map state says failed`);
        assert((await page.locator('#app-main [data-part="cause"][data-notice="map-unavailable"]').innerText()).startsWith(texts.en["ui.project_map_unavailable"]),`${label}: the cause says what still works`);
        if(reason)assert((await fallback.innerText()).includes(reason),`${label}: the error is named`);
        assert(await fallback.getByRole("button",{name:"Try again",exact:true}).isVisible());await openProjectActions(page);for(const action of ["rename","archive","delete"])assert(await page.locator('[data-project-action="'+action+'"]').isVisible(),`${label}: ${action} is offered`);await closeProjectOptions(page);
        assert.strictEqual(await page.locator(".map-workspace").count(),0,`${label}: no map`);
        assert.strictEqual(await page.locator("#app-main .notice.critical").count(),0,`${label}: not the router's error page`);
        assert.strictEqual(await page.evaluate(()=>document.getElementById("view-title").textContent),fallbackName,`${label}: the title names the project`);
        assertLayout(await layoutAudit(page),`${label}: the view without the map at 360 px`);
        // Longer than the router's first retry pause (750 ms): still one map read.
        await page.waitForTimeout(2000);
        assert.strictEqual(mockBoard.mapRequests,asked+1,`${label}: one map read, no retry`);
        assert.strictEqual(await page.locator("#feedback-dock .feedback-item.critical").count(),0,`${label}: no toast`);
        // An action from the view without the map: rename, then the library shows the new name.
        const renamed=`${fallbackName} ${label}`;
        await projectMutation(page,"rename");
        const form=page.locator("dialog.action-sheet[open]");
        await form.locator('input[name="name"]').fill(renamed);
        await form.getByRole("button",{name:"Rename",exact:true}).click();
        await page.locator(".project-card b",{hasText:new RegExp(`^${renamed}$`)}).waitFor({timeout:10000});
        assert.strictEqual(await page.evaluate(()=>location.hash),"#projects",`${label}: the rename returns to the library`);
        // Back to the project while the map still fails, then Try again with the map back.
        await page.evaluate(()=>{location.hash="projects/p1";});
        await fallback.waitFor({timeout:8000});
        mockBoard.mapFail=false;mockBoard.mapAbort=false;
        await fallback.getByRole("button",{name:"Try again",exact:true}).click();
        await page.waitForSelector(".map-workspace");
        assert.strictEqual(await fallback.count(),0,`${label}: the map replaces the view without it`);
        fallbackProject.name=fallbackName;
        await go(page,"measure",".readiness-hero");
      }
    }finally{mockBoard.mapFail=false;mockBoard.mapAbort=false;mockBoard.mutateProjects=false;fallbackProject.name=fallbackName;}
    // Cancelling the map read (#117 unit 2): the request ends and only the map is unloaded; metadata, header export and the
    // page stay, nothing is shown as loaded, the connection pill keeps its state, a retry loads.
    await page.reload();await page.waitForSelector(".readiness-hero");
    mockBoard.projectDelay=0;mockBoard.mapDelay=8500;
    const liveClass=await page.locator("#live-state").getAttribute("class");
    const mapFailed=page.waitForEvent("requestfailed",{predicate:request=>request.url().includes("/api/tracking/map"),timeout:10000});
    await page.evaluate(()=>{location.hash="projects/p1";});
    await page.waitForSelector('[data-project-map-status="loading"] [data-action="map-cancel"]',{timeout:5000});
    await page.waitForTimeout(1000);
    await page.getByRole("button",{name:"Cancel loading",exact:true}).click();
    await mapFailed;
    await page.waitForSelector('[data-project-map-status="cancelled"]');
    assert.strictEqual(await page.locator('[data-project-map-status] [data-part="cause"]').innerText(),texts.en["ui.loading_cancelled"]);
    assert.strictEqual(await page.locator('[data-notice="load-cancelled"]').count(),0,"not the whole-page cancel: the page stays");
    assert.strictEqual(await page.locator("#app-main").getByRole("button",{name:"Try again",exact:true}).count(),1);
    assert.strictEqual(await page.locator(".map-workspace").count(),0,"no map after cancelling");
    assert.strictEqual(await page.locator(PROJECT_EXPORT+",#app-main .project-counts,#app-main .project-activation").count(),3,"metadata and the header export stay");
    assert.strictEqual(await page.evaluate(()=>location.hash),"#projects/p1","cancelling stays on the project");
    assert.strictEqual(await page.locator(".skeleton-status").count(),0,"the skeleton is gone");
    assert.strictEqual(await page.locator("#feedback-dock .feedback-item.ok").count(),0,"cancelling reports no success");
    assert.strictEqual(await page.locator("#live-state").getAttribute("class"),liveClass,"cancelling leaves the connection pill alone");
    await page.waitForTimeout(500);
    assert.strictEqual(await page.locator('[data-project-map-status="cancelled"]').count(),1,"the cancelled state stays");
    mockBoard.mapDelay=0;
    await page.locator("#app-main").getByRole("button",{name:"Try again",exact:true}).click();
    await page.waitForSelector(".map-workspace");
    assert.strictEqual(await page.locator("[data-project-map-status]").count(),0);
    // A cold 12.4 s map read (Review V15.10.3) counts up and finishes without an error or a restart (cold: the reload empties
    // the route cache, which holds the map from the retry above).
    await page.evaluate(()=>{location.hash="measure";});await page.reload();await page.waitForSelector(".readiness-hero");
    await go(page,"projects",".project-list");
    mockBoard.mapDelay=12400;
    const mapAsked=mockBoard.mapRequests;
    const slowMapRequest=page.waitForRequest(request=>request.url().includes("/api/tracking/map"));
    await page.evaluate(()=>{location.hash="projects/p1";});
    await slowMapRequest;
    const actionsStarted=Date.now();
    await page.waitForSelector('[data-project-map-loading]',{timeout:1000});await page.waitForSelector(PROJECT_EXPORT,{timeout:1000});
    assert(Date.now()-actionsStarted<1000,"project actions appear within one second of the map request");
    assert.strictEqual(await page.locator("#view-title").innerText(),fallbackName,"the project name is available during the map read");
    await openProjectActions(page);for(const action of ["rename","archive","delete"])assert(await page.locator('[data-project-action="'+action+'"]').isVisible(),`${action} is available during the map read`);await closeProjectOptions(page);
    await page.waitForFunction(()=>/12 s$/.test((document.querySelector("[data-map-elapsed]")||{textContent:""}).textContent),null,{timeout:20000});
    assert.strictEqual(await page.locator("#app-main .notice.critical").count(),0,"a slow read is no error");
    await page.waitForSelector(".map-workspace",{timeout:10000});
    assert.strictEqual(mockBoard.mapRequests,mapAsked+1,"the slow read is not restarted");
    mockBoard.mapDelay=0;
    // Access loading is scoped; it does not start the configuration editor.
    mockBoard.accessDelay=6000;await page.evaluate(()=>location.hash="device/access");await page.waitForSelector('.device-page[data-ready="true"]');await page.locator('[data-section="access"] details.kit-disclosure > summary').click();
    await page.waitForSelector('.stream-details .skeleton-status');await page.waitForTimeout(1500);
    assert.strictEqual(await page.locator(".configuration-layout").count(),0);
    await page.waitForSelector(".stream-details .stream-key",{timeout:10000});mockBoard.accessDelay=0;
    // The same wording in German.
    await setLanguage(page,"de");
    mockBoard.projectDelay=1500;mockBoard.mapDelay=3500;
    await observeLoading("de",require(root+"/i18n.js").v2de["Loading projects"]);
    await page.waitForSelector(".map-workspace");
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("project-loading=ok (8.5s overview + 8.5s map, independent live failure/recovery, details, navigation cancellation)");return;
  }
  if(process.argv.includes("--project-actions-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en,de=i18n.dictionaries.de;
    const saved={projects:structuredClone(tracking.projects),archives:tracking.archives};
    const mapAsked=[];page.on("request",request=>{if(new URL(request.url()).pathname==="/api/tracking/map")mapAsked.push(request.url());});
    mockBoard.mutateProjects=true;archiveMock.on=true;archiveMock.projects={};archiveMock.deleteAnswer=null;
    tracking.archives=structuredClone(mobileArchives);
    const deletes=()=>trackingPostLog.filter(post=>post.action==="delete_archive");
    const cardNames=()=>page.$$eval(".archive-library .archive-card",nodes=>nodes.map(node=>node.getAttribute("aria-label")));
    const dockText=kind=>page.locator(`#feedback-dock .feedback-item.${kind} .feedback-text`).innerText();
    const fill=(sheet,text)=>sheet.locator('input[name="confirm"]').fill(text);
    // Plan #116 E4: Delete lives in the archive sheet (the row opens it at every width); its question names points and lines.
    const deleteFrom=async name=>{await page.locator(`.archive-card[aria-label="${name}"] .kit-list-row-main`).click();await page.locator('dialog.archive-sheet[open] [data-archive-action="delete"]').click();};
    const counted=(lang,item)=>{const word=(count,one,many)=>count+" "+(lang==="de"?i18n.v2de[count===1?one:many]:count===1?one:many);
      return i18n.dictionaries[lang]["projects.archive_delete_text"].replace("{name}",item.name).replace("{points}",word(item.point_count,"point","points")).replace("{lines}",word(item.line_count,"line","lines"));};
    // #91 Task 3 fixtures: three large projects; a map read would fail late (mapFail, mapDelay) and show up in mapAsked.
    // A name with "&" and "'" (fix wave): the ⋯ label of menu (a) names it as typed, not HTML-escaped.
    const large=[["p-large-rename","Large route A"],["p-large-archive","Large route B"],["p-large-delete","Large route C"],["p-amp","Tom's field & track"]]
      .map(([id,name],i)=>({id,name,line_count:2,point_count:3528,feature_count:3530,created_at:600+i,updated_at:610+i}));
    tracking.projects=[...tracking.projects,...structuredClone(large)];
    mockBoard.mapFail=true;mockBoard.mapDelay=30000;
    const menuSheet=page.locator("dialog.project-menu-sheet[open]");
    const openMenu=async id=>{await page.locator(`[data-project-menu="${id}"]`).click();await menuSheet.waitFor();};
    const form=page.locator("dialog.action-sheet[open]:not(.project-menu-sheet)");
    const noDialog=()=>page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet),null,{timeout:5000});
    const posts=since=>trackingPostLog.slice(since).map(post=>[post.action,post.project_id]);
    try{
      // Menu (a): every card has one ⋯ at 360/390/1280 in English and at 390 in German; a full touch target beside the card.
      for(const [lang,sizes] of[["en",[360,390,1280]],["de",[390]]]){
        await setLanguage(page,lang);
        for(const width of sizes){
          const label=`menu (a) ${lang} ${width}`;
          await page.setViewportSize({width,height:width>1000?900:780});
          await go(page,"projects",".project-list .project-card-wrap");
          await assertProjectCardMenus(page,label,i18n.dictionaries[lang]["ui.project_menu"]);
          assert.strictEqual(await page.locator(".project-list .project-card-wrap").count(),tracking.projects.length,label+": one tile per project");
          assertLayout(await layoutAudit(page),label);
        }
      }
      // Menu (b): each operation on its own at 390 EN, from the list: one POST, no map read.
      await setLanguage(page,"en");
      await page.setViewportSize({width:390,height:780});
      await go(page,"projects",".project-list .project-card-wrap");
      let m0=mapAsked.length,p0=trackingPostLog.length;
      await openMenu("p-large-rename");
      assert.strictEqual(await menuSheet.locator("h2:not(.kit-section-label)").innerText(),en["export.title"].replace("{name}","Large route A"),"(b) rename: the sheet names the project");
      assert.deepStrictEqual(await menuSheet.locator("[data-project-action]").evaluateAll(nodes=>nodes.map(node=>node.dataset.projectAction)),["rename","archive","delete"],"(b) the actions");
      assert.strictEqual(await menuSheet.locator('.project-menu-danger [data-project-action="delete"]').count(),1,"(b) delete in its own section");
      await assertSheetLayout(page,"(b) menu sheet");
      await menuSheet.locator('[data-project-action="rename"]').click();
      await form.locator('input[name="name"]').waitFor();
      await form.locator('input[name="name"]').fill("Large route A2");
      await form.getByRole("button",{name:"Rename",exact:true}).click();
      await page.locator(".project-card b",{hasText:/^Large route A2$/}).waitFor({timeout:10000});
      assert.strictEqual(await page.evaluate(()=>location.hash),"#projects","(b) rename: the list stays");
      assert.deepStrictEqual(trackingPostLog.slice(p0).map(post=>[post.action,post.project_id,post.name]),[["rename_project","p-large-rename","Large route A2"]],"(b) rename: one POST");
      assert.strictEqual(mapAsked.length,m0,"(b) rename: no map read");
      m0=mapAsked.length;p0=trackingPostLog.length;
      const archiveEntry=async()=>page.locator(".project-library-tabs a:last-child .kit-count").innerText();
      assert.strictEqual(await archiveEntry(),String(tracking.archives.length),"(b) archive count before");
      const archivesBefore=tracking.archives.length;
      await openMenu("p-large-archive");
      await menuSheet.locator('[data-project-action="archive"]').click();
      await form.waitFor();
      await form.getByRole("button",{name:"Archive project",exact:true}).click();
      await page.waitForSelector('[data-project-menu="p-large-archive"]',{state:"detached",timeout:10000});
      await page.waitForFunction(text=>document.querySelector(".project-library-tabs a:last-child .kit-count")?.textContent===text,String(archivesBefore+1));
      assert.deepStrictEqual(posts(p0),[["archive_project","p-large-archive"]],"(b) archive: one POST");
      assert.strictEqual(mapAsked.length,m0,"(b) archive: no map read");
      assert.strictEqual(await page.evaluate(()=>location.hash),"#projects","(b) archive: the list stays");
      // Plan #116 E2 Task 2.3: the archiving success stands in the dock under the storage owner's key.
      await page.waitForFunction(()=>document.querySelector('#feedback-dock .feedback-item.ok[data-key="maintenance"] .feedback-text')?.textContent==="Project “Large route B” archived",null,{timeout:5000});
      m0=mapAsked.length;p0=trackingPostLog.length;
      await openMenu("p-large-delete");
      await menuSheet.locator('[data-project-action="delete"]').click();
      await form.waitFor();
      await fill(form,"Wrong");
      await form.getByRole("button",{name:en["ui.project_delete"],exact:true}).click();
      await page.waitForTimeout(300);
      assert.strictEqual(await form.count(),1,"(b) delete: a wrong name keeps the form open");
      assert.deepStrictEqual(posts(p0),[],"(b) delete: a wrong name sends nothing");
      await fill(form,"Large route C");
      await form.getByRole("button",{name:en["ui.project_delete"],exact:true}).click();
      await page.waitForSelector('[data-project-menu="p-large-delete"]',{state:"detached",timeout:10000});
      await page.waitForSelector("#feedback-dock .feedback-item.ok");
      assert.strictEqual(await page.locator('#feedback-dock .feedback-item.ok[data-key="action"] .feedback-text').innerText(),"Project “Large route C” deleted","(b) delete: the message names the project");
      assert.deepStrictEqual(posts(p0),[["delete_project","p-large-delete"]],"(b) delete: one POST");
      assert.strictEqual(mapAsked.length,m0,"(b) delete: no map read");
      await page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
      m0=mapAsked.length;p0=trackingPostLog.length;
      await openMenu("p-large-rename");
      const exportSheet=page.locator("dialog.export-sheet[open]");
      await exportSheet.waitFor();
      assert.strictEqual(await exportSheet.locator("[data-export-format]").count(),3,"(b) export: three formats");
      await exportSheet.getByRole("button",{name:en["ui.why_close"],exact:true}).click();
      await noDialog();
      await page.waitForFunction(()=>document.activeElement?.matches('[data-project-menu="p-large-rename"]'),null,{timeout:5000}).catch(()=>assert.fail("(b) export: the focus is back on ⋯"));
      assert.deepStrictEqual(posts(p0),[],"(b) export: no POST");
      assert.strictEqual(mapAsked.length,m0,"(b) export: no map read");
      // Menu (c): the active line locks archive and delete of its project, with the reasons and a visible hint.
      tracking.active_project_id="p1";tracking.active_line={id:"l1",name:"Line",state:"recording",vertex_count:3};
      try{
        // A fresh document: the library reads the locked state without a cached render first.
        await setLanguage(page,"en");
        await go(page,"projects",".project-list .project-card-wrap");
        await openMenu("p1");
        const state=()=>menuSheet.locator("[data-project-action]").evaluateAll(nodes=>nodes.map(node=>[node.dataset.projectAction,node.disabled,node.querySelector(".kit-reason")?.textContent||""]));
        assert.deepStrictEqual(await state(),[["rename",false,""],["archive",true,en["ui.project_menu_locked"]],["delete",true,en["ui.project_menu_locked"]]],"(c) locked actions of the active project");
        const hint=menuSheet.locator('[data-project-action="archive"] .kit-reason');
        assert.strictEqual(await hint.isVisible(),true,"(c) the hint is visible");
        assert.strictEqual(await hint.innerText(),en["ui.project_menu_locked"],"(c) the hint text");
        await page.keyboard.press("Escape");
        await noDialog();
        await page.waitForFunction(()=>document.activeElement?.matches('[data-project-menu="p1"]'),null,{timeout:5000}).catch(()=>assert.fail("(c) closed unused: the focus is back on ⋯"));
        await openMenu("p2");
        assert.deepStrictEqual((await state()).map(row=>row[1]),[false,false,false],"(c) another project: all actions");
        assert.strictEqual(await menuSheet.locator('[data-project-action="archive"] .kit-reason:visible').count(),0,"(c) another project: no hint");
        await page.keyboard.press("Escape");
        await noDialog();
      }finally{tracking.active_line=null;}
      // Menu (d): Back closes the menu and stays on #projects; a cancelled rename leaves no extra entry; a route change closes it.
      await go(page,"measure",".readiness-hero");
      await go(page,"projects",".project-list .project-card-wrap");
      p0=trackingPostLog.length;
      await openMenu("p2");
      await page.goBack();
      await noDialog();
      assert.strictEqual(await page.evaluate(()=>location.hash),"#projects","(d) Back closes only the menu");
      await openMenu("p2");
      await menuSheet.locator('[data-project-action="rename"]').click();
      await form.waitFor();
      await form.getByRole("button",{name:en["action.cancel"],exact:true}).click();
      await noDialog();
      await page.goBack();
      await page.waitForFunction(()=>location.hash==="#measure",null,{timeout:5000}).catch(async()=>assert.fail("(d) one Back after the menu and the rename leaves #projects, at "+await page.evaluate(()=>location.hash)));
      await go(page,"projects",".project-list .project-card-wrap");
      await openMenu("p2");
      await page.evaluate(()=>{location.hash="device";});
      await page.waitForFunction(()=>location.hash==="#device"&&!document.querySelector("dialog[open]"),null,{timeout:5000});
      await page.waitForTimeout(300);
      assert.strictEqual(await page.locator("dialog[open]").count(),0,"(d) the route change closed the menu, no dialog");
      assert.deepStrictEqual(posts(p0),[],"(d) no POST");
      assert.deepStrictEqual(mapAsked,[],"menu: no /api/tracking/map request");
      // The archive scenarios start from the fixture's archives and projects.
      tracking.projects=structuredClone(saved.projects);tracking.archives=structuredClone(mobileArchives);archiveMock.projects={};
      mockBoard.mapFail=false;mockBoard.mapDelay=0;
      // (a) 390x780 EN: four actions, the name confirmation, exactly one POST, the card is gone.
      await setLanguage(page,"en");
      await page.setViewportSize({width:390,height:780});
      await go(page,"archive",".archive-library .archive-card");
      assert.strictEqual(await page.locator(".archive-card").count(),mobileArchives.length,"(a) three archives");
      await assertArchiveCards(page,"(a) archive cards");
      await page.locator('.archive-card[aria-label="Old"] .kit-list-row-main').click();
      const labels=await page.$$eval("dialog.archive-sheet[open] [data-archive-action]",nodes=>nodes.map(el=>el.innerText.split("\n")[0]));
      assert.deepStrictEqual(labels,["Reactivate","Download","Verify","Delete"],"(a) action labels in the sheet");
      assert.strictEqual(await page.locator("dialog.archive-sheet[open] [data-archive-action]").last().evaluate(node=>node.matches("button.btn.danger")),true,"(a) Delete is the last, danger button");
      await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});
      const since=trackingPostLog.length;
      await deleteFrom("Old");
      const sheet=page.locator("dialog.action-sheet[open]");
      await sheet.waitFor();
      assert.strictEqual(await sheet.locator("h2").innerText(),en["ui.archive_delete_title"],"(a) the sheet title");
      const text=await sheet.locator("p.muted").innerText();
      assert.strictEqual(text,counted("en",mobileArchives[0]),"(a) the sheet text names the archive, its points and lines");
      assert(text.includes("Download the archive first if you still need it."),"(a) the download-first hint");
      await fill(sheet,"Wrong");
      await sheet.getByRole("button",{name:en["ui.archive_delete_submit"],exact:true}).click();
      await page.waitForTimeout(300);
      assert.strictEqual(await page.locator("dialog.action-sheet[open]").count(),1,"(a) a wrong name keeps the form open");
      assert.strictEqual(deletes().length,0,"(a) a wrong name sends nothing");
      await fill(sheet,"Old");
      await sheet.getByRole("button",{name:en["ui.archive_delete_submit"],exact:true}).click();
      await page.waitForSelector('.archive-card[aria-label="Old"]',{state:"detached",timeout:10000});
      await page.waitForSelector("#feedback-dock .feedback-item.ok");
      assert.deepStrictEqual(trackingPostLog.slice(since).filter(post=>post.action==="delete_archive"),[{action:"delete_archive",archive_id:"ar1"}],"(a) exactly one delete POST");
      assert.strictEqual(await page.locator(".archive-card").count(),mobileArchives.length-1,"(a) one card less");
      assert.strictEqual(await dockText("ok"),en["ui.archive_deleted"].replace("{name}","Old"),"(a) the success message names the archive");
      assert.strictEqual(await page.evaluate(()=>location.hash),"#archive","(a) the view stays on the archive list");
      assert.deepStrictEqual(await cardNames(),[mobileArchives[1].name,mobileArchives[2].name],"(a) the other archives remain");
      // (b) A refusal shows its message and keeps the card.
      await page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
      archiveMock.deleteAnswer={status:409,body:{error:"recording_active",message:"Finish the active measurement before storage maintenance."}};
      const refusedSince=deletes().length;
      await deleteFrom(mobileArchives[1].name);
      const refusal=page.locator("dialog.action-sheet[open]");
      await refusal.waitFor();
      await fill(refusal,mobileArchives[1].name);
      await refusal.getByRole("button",{name:en["ui.archive_delete_submit"],exact:true}).click();
      await page.waitForSelector("#feedback-dock .feedback-item.critical");
      assert((await dockText("critical")).includes("Finish the active measurement before storage maintenance."),"(b) the refusal message is shown");
      assert.strictEqual(deletes().length,refusedSince+1,"(b) one more POST");
      assert.strictEqual(await page.locator(".archive-card").count(),mobileArchives.length-1,"(b) the card stays");
      assert.strictEqual(archiveMock.deleteAnswer,null,"(b) the override was used once");
      // (b2) A name with "&" and "'": the dialog shows it as typed, typing it confirms, the message names it as typed.
      await page.evaluate(()=>document.querySelectorAll("#feedback-dock .feedback-item").forEach(node=>node.remove()));
      const ampName="Tom's field & track";
      tracking.archives.push({id:"ar-amp",project_id:"x-amp",name:ampName,point_count:2,line_count:1,schema_version:5,size_bytes:800,archived_at:400});
      await go(page,"projects",".project-list");
      await go(page,"archive",`.archive-card[aria-label="${ampName}"]`);
      const ampSince=deletes().length;
      await deleteFrom(ampName);
      const ampSheet=page.locator("dialog.action-sheet[open]");
      await ampSheet.waitFor();
      assert.strictEqual(await ampSheet.locator("p.muted").innerText(),counted("en",{name:ampName,point_count:2,line_count:1}),"(b2) the dialog names the archive as typed");
      await fill(ampSheet,ampName);
      await ampSheet.getByRole("button",{name:en["ui.archive_delete_submit"],exact:true}).click();
      await page.waitForSelector(`.archive-card[aria-label="${ampName}"]`,{state:"detached",timeout:10000});
      await page.waitForSelector("#feedback-dock .feedback-item.ok");
      assert.deepStrictEqual(deletes().slice(ampSince),[{action:"delete_archive",archive_id:"ar-amp"}],"(b2) the typed name confirms: one delete POST");
      assert.strictEqual(await dockText("ok"),en["ui.archive_deleted"].replace("{name}",ampName),"(b2) the message names the archive as typed");
      assert.strictEqual(await page.locator(".archive-card").count(),mobileArchives.length-1,"(b2) the other cards stay");
      // (c) 360x780 and 1280x900 in German: dictionary texts, no overflow with the open dialog, the library count follows.
      await setLanguage(page,"de");
      for(const size of[{width:360,height:780},{width:1280,height:900}]){
        const label=`(c) de ${size.width}x${size.height}`;
        await page.setViewportSize(size);
        await go(page,"archive",".archive-library .archive-card");
        const first=page.locator(".archive-card").first(),name=await first.getAttribute("aria-label");
        await first.locator(".kit-list-row-main").click();
        assert.strictEqual((await page.locator("dialog.archive-sheet[open] [data-archive-action]").last().innerText()).split("\n")[0],i18n.v2de["Delete"],label+": button text");
        await page.locator('dialog.archive-sheet[open] [data-archive-action="delete"]').click();
        const dialog=page.locator("dialog.action-sheet[open]");
        await dialog.waitFor();
        assert.strictEqual(await dialog.locator("h2").innerText(),de["ui.archive_delete_title"],label+": title");
        assert.strictEqual(await dialog.locator("p.muted").innerText(),counted("de",tracking.archives.find(item=>item.name===name)),label+": text");
        assert.strictEqual(await dialog.getByRole("button",{name:de["ui.archive_delete_submit"],exact:true}).count(),1,label+": submit text");
        assertLayout(await layoutAudit(page),label+": page behind the dialog");
        await assertSheetLayout(page,label+": dialog");
        await dialog.getByRole("button",{name:de["action.cancel"],exact:true}).click();
        await page.waitForSelector("dialog.action-sheet",{state:"detached",timeout:5000});
      }
      const remaining=(await cardNames()).length;
      await go(page,"projects",".project-list");
      assert.strictEqual(await page.locator(".project-library-tabs a:last-child .kit-count").innerText(),String(remaining),"(c) the library shows the new archive count");
      // (d) No map was asked for anywhere in the suite.
      assert.deepStrictEqual(mapAsked,[],"(d) no /api/tracking/map request");
      assert.deepStrictEqual(errors,[]);
    }finally{
      mockBoard.mutateProjects=false;archiveMock.on=false;archiveMock.projects={};archiveMock.deleteAnswer=null;mockBoard.mapFail=false;mockBoard.mapDelay=0;
      tracking.projects=saved.projects;tracking.archives=saved.archives;tracking.active_line=null;
    }
    await browser.close();console.log("project-actions-browser=ok");return;
  }
  if(process.argv.includes("--feedback-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const i18n=require(root+"/i18n.js"),en=i18n.dictionaries.en,deDict=i18n.dictionaries.de,v2de=i18n.v2de;
    // Test access (r3-5): only this served copy of app.js carries window.__rtkFeedbackTest; a missing name is a product failure.
    const hook=(name,...args)=>page.evaluate(([name,args])=>{const fn=window.__rtkFeedbackTest[name];if(typeof fn!=="function")throw new Error("product function "+name+" missing");return fn(...args);},[name,args]);
    const hookStoreSet=patch=>page.evaluate(value=>window.__rtkFeedbackTest.store.set(value),patch);
    const hookError=message=>page.evaluate(m=>window.__rtkFeedbackTest.showError(new Error(m)),message);
    assert.strictEqual(await page.evaluate(()=>typeof window.__rtkFeedbackTest),"object","harness: feedback test access missing");
    assert.strictEqual(typeof hookStoreSet,"function");
    // German dictionary text of an exact length (the long failure of the flow and dock checks).
    const germanText=length=>Object.values(deDict).filter(value=>typeof value==="string"&&!value.includes("{")).join(" ").slice(0,length-1)+".";
    const LONG_DE=germanText(240);
    assert.strictEqual(LONG_DE.length,240);
    const dockItems=()=>page.evaluate(()=>[...document.querySelectorAll("#feedback-dock .feedback-item")].map(item=>({key:item.dataset.key,kind:[...item.classList].find(name=>name!=="feedback-item"),text:item.querySelector(".feedback-text").textContent})));
    // An expired entry is gone; a loaded host may run the expiry timer late, so allow 2 s beyond the waited time.
    const expired=(selector,message)=>page.waitForFunction(selector=>!document.querySelector(selector),selector,{timeout:2000}).catch(()=>assert.fail(message));
    const dismissKey=key=>page.evaluate(key=>document.querySelector('#feedback-dock .feedback-item[data-key="'+key+'"] [data-feedback-dismiss]').click(),key);
    const dismissAll=async()=>{await page.evaluate(()=>{for(const button of document.querySelectorAll("#feedback-dock [data-feedback-dismiss]"))button.click();});await page.waitForFunction(()=>!document.querySelector("#feedback-dock .feedback-item"));};

    console.log("feedback: dock");
    await page.setViewportSize({width:360,height:800});
    assert.strictEqual(await page.locator("#feedback-dock").count(),1,"#feedback-dock missing");
    // (1) A success from a real action: shown in the dock, gone after 4.5 s.
    await go(page,"measure/setup",".field-setup-layout");
    await page.locator('[name="antenna_height_m"]').fill("1.85");
    await page.locator('[data-action="save-field-setup"]').click();
    await page.waitForSelector(".feedback-dock .feedback-item.ok .feedback-text");
    assert.strictEqual(await page.locator(".feedback-dock .feedback-item.ok .feedback-text").innerText(),"Field setup saved");
    await page.waitForTimeout(4500);
    await expired(".feedback-dock .feedback-item.ok","success must expire after 4 s");
    // (2) A warning stays until it is dismissed, also with the keyboard.
    fieldStatus.enabled=true;live.field_diagnostics=fieldStatus;
    await go(page,"device/diagnostics/field",".field-diagnostics-card");
    // #120 D (R-130 Q3): the field log no longer warns (it is disabled with its reason); the warning comes from the test hook,
    // in the shape showWarning(text) gives it.
    // Fixed fixture text per language. The German one is built from German dictionary values (source text stays English); it is
    // no v2de entry, so localText() shows it verbatim.
    const warnTexts={en:"Synthetic warning that stays until dismissed.",de:germanText(48)};
    assert(warnTexts.de.length===48&&!(warnTexts.de in v2de)&&warnTexts.de!==warnTexts.en,"German warning fixture text");
    const card=page.locator(".field-diagnostics-card"),warnText=warnTexts.en,warn=()=>hook("showFeedback",{key:warnText,kind:"warn",text:warnText});
    await warn();
    await page.waitForSelector(".feedback-dock .feedback-item.warn");
    await page.waitForTimeout(11500);
    assert.deepStrictEqual(await dockItems(),[{key:warnText,kind:"warn",text:warnText}],"warning stays > 11 s");
    await page.locator(".feedback-dock .feedback-item.warn [data-feedback-dismiss]").focus();
    await page.keyboard.press("Enter");
    await page.waitForFunction(()=>!document.querySelector(".feedback-dock .feedback-item.warn"));
    // (3) POST failures: the server message, a 240 character German message verbatim; with a warning, the failure is on top.
    mockBoard.failFieldPost=true;
    await card.getByRole("button",{name:"Add marker",exact:true}).click();
    await page.waitForSelector(".feedback-dock .feedback-item.critical");
    assert((await page.locator(".feedback-dock .feedback-item.critical .feedback-text").innerText()).includes("storage busy"));
    mockBoard.failFieldPost=LONG_DE;
    await card.getByRole("button",{name:"Add marker",exact:true}).click();
    await page.waitForFunction(text=>{const node=document.querySelector(".feedback-dock .feedback-item.critical .feedback-text");return node&&node.textContent===text;},LONG_DE);
    mockBoard.failFieldPost=false;
    await warn();
    await page.waitForFunction(()=>document.querySelectorAll(".feedback-dock .feedback-item").length===2);
    assert.deepStrictEqual((await dockItems()).map(item=>item.kind),["critical","warn"],"failure above the warning");
    const boxes=await page.evaluate(()=>[...document.querySelectorAll(".feedback-dock .feedback-item")].map(node=>{const r=node.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height};}));
    assert(!intersects(boxes[0],boxes[1]),"dock entries overlap: "+JSON.stringify(boxes));
    // (4) The same warning three times is one entry.
    for(let index=0;index<3;index++)await warn();
    assert.strictEqual((await dockItems()).filter(item=>item.kind==="warn").length,1,"one entry per warning");
    // (5) Entries carry no live role; the one polite region holds the latest text.
    assert.strictEqual(await page.evaluate(()=>document.querySelectorAll("#feedback-dock [role],#feedback-dock [aria-live]").length),0);
    assert.strictEqual(await page.locator("#rtk-feedback-live").textContent(),warnText);
    await dismissAll();
    fieldStatus.enabled=false;live.field_diagnostics=fieldStatus;

    console.log("feedback: flow");
    // In-flow dock (r2-5): it covers nothing, and showing, growing, shrinking or hiding it moves nothing above it.
    const flowGeometry=()=>page.evaluate(()=>{
      const box=node=>{const r=node.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,top:r.top,bottom:r.bottom};};
      const meet=(a,b)=>a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
      const dock=document.getElementById("feedback-dock"),main=document.getElementById("app-main"),header=document.querySelector(".app-header"),nav=document.querySelector(".mobile-nav");
      const navShown=getComputedStyle(nav).display!=="none",d=box(dock),overlaps=[],covers=[];
      for(const el of main.querySelectorAll("*")){if(!el.checkVisibility())continue;const r=box(el);if(r.width>0&&r.height>0&&meet(d,r))overlaps.push(el.tagName.toLowerCase()+"."+el.className);}
      // The sticky header and the fixed navigation must stay painted wherever the dock meets them.
      for(const bar of[header,navShown?nav:null]){if(!bar)continue;const b=box(bar);if(!meet(d,b))continue;
        const x0=Math.max(d.x,b.x),x1=Math.min(d.x+d.width,b.x+b.width),y0=Math.max(d.top,b.top,0),y1=Math.min(d.bottom,b.bottom,innerHeight);
        for(const fx of[.1,.5,.9])for(const fy of[.1,.5,.9]){if(y1<=y0)continue;const hit=document.elementFromPoint(x0+(x1-x0)*fx,y0+(y1-y0)*fy);if(hit&&dock.contains(hit))covers.push(bar.className);}}
      return{dock:d,overlaps,covers,navTop:navShown?box(nav).top:innerHeight,headerBottom:box(header).bottom,navShown,scrollWidth:document.documentElement.scrollWidth,innerWidth,hidden:dock.hidden,position:getComputedStyle(dock).position,nextIsDock:dock.compareDocumentPosition(main)&Node.DOCUMENT_POSITION_FOLLOWING?true:false,mainPadding:getComputedStyle(main).paddingBottom};
    });
    const anchorState=()=>page.evaluate(()=>{const action=window.__flowAnchor,r=action.getBoundingClientRect(),dock=document.getElementById("feedback-dock"),d=dock.getBoundingClientRect();
      const meet=(a,b)=>a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
      return{scrollY,top:r.top,left:r.left,bottom:r.bottom,width:r.width,focused:document.activeElement===action,overlap:!dock.hidden&&meet(r,d)};});
    const sizes=[{width:320,height:480},{width:360,height:560},...[320,360,390,480,1280].map(width=>({width,height:800}))];
    // Eight more empty projects make the projects page scroll at every size, so an action can sit near the bottom bar.
    const savedProjects=tracking.projects.slice();
    tracking.projects.push(...Array.from({length:8},(_,index)=>({id:"pf"+index,name:"Flow "+index,line_count:0,point_count:0,created_at:600+index,updated_at:600+index})));
    for(const lang of["en","de"]){
      await setLanguage(page,lang);
      const okText=(lang==="de"?deDict:en)["ui.field_setup_saved"],warning=warnTexts[lang];
      assert(typeof warning==="string"&&warning.length>0,lang+": warning fixture text");
      for(const size of sizes)for(const [hash,selector] of[["projects",".project-list"],["device",".device-overview"]]){
        const label=`${lang} ${size.width}x${size.height} ${hash}`;
        await page.setViewportSize(size);
        await go(page,hash,selector);
        await page.evaluate(()=>window.scrollTo(0,0));
        const initial=await flowGeometry();
        // (a) a static block right behind <main>
        assert.strictEqual(initial.position,"static",label+": dock position");
        assert.strictEqual(initial.nextIsDock,true,label+": dock precedes #app-main below header");
        assert.strictEqual(initial.hidden,true,label+": empty dock hidden");
        // (b) three entries at the top, the middle and the end of the page
        await hook("showFeedback",{key:"f-crit",kind:"critical",text:LONG_DE});
        await hook("showFeedback",{key:"f-warn",kind:"warn",text:warning});
        // The warning renders and is announced with its full fixture text before anything is measured.
        assert.strictEqual(await page.locator("#rtk-feedback-live").textContent(),warning,label+": warning announced");
        await hook("showFeedback",{key:"f-ok",kind:"ok",text:okText,ttl:30000});
        assert.strictEqual((await dockItems()).find(item=>item.key==="f-warn").text,warning,label+": warning rendered");
        for(const where of["top","middle","end"]){
          await page.evaluate(where=>{const max=document.documentElement.scrollHeight-innerHeight;scrollTo(0,where==="top"?0:where==="middle"?max/2:document.documentElement.scrollHeight);},where);
          const geometry=await flowGeometry();
          assert.deepStrictEqual(geometry.overlaps,[],`${label} ${where}: dock overlaps content`);
          assert.deepStrictEqual(geometry.covers,[],`${label} ${where}: dock covers header or navigation`);
          assert(geometry.scrollWidth<=geometry.innerWidth,`${label} ${where}: horizontal overflow`);
          if(where==="end"){
            if(geometry.navShown)assert(geometry.dock.bottom<=geometry.navTop+0.5,`${label}: dock ends above the navigation (${geometry.dock.bottom} > ${geometry.navTop})`);
            const last=await page.evaluate(()=>{const buttons=document.querySelectorAll("#feedback-dock [data-feedback-dismiss]"),button=buttons[buttons.length-1];button.focus();const r=button.getBoundingClientRect();return{top:r.top,bottom:r.bottom};});
            const after=await flowGeometry();
            assert(last.top>=after.headerBottom-0.5&&last.bottom<=after.navTop+0.5,`${label}: last Dismiss visible ${JSON.stringify(last)} header ${after.headerBottom} nav ${after.navTop}`);
          }
        }
        await dismissAll();
        // (c) no jump: an action near the bottom keeps scroll position, rectangle and focus.
        await page.evaluate(()=>window.scrollTo(0,0));
        const placed=await page.evaluate(()=>{
          const main=document.getElementById("app-main"),nav=document.querySelector(".mobile-nav"),limit=getComputedStyle(nav).display!=="none"&&getComputedStyle(nav).position==="fixed"?nav.getBoundingClientRect().top:innerHeight;
          const maxScroll=document.documentElement.scrollHeight-innerHeight,visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
          // The last visible primary action that can be scrolled to 16 px above the bottom bar, else the last such button,
          // else the last such link button (on short pages the buttons sit too high to reach the bottom bar), else the last
          // area link of the device overview (#24-UI: its restart button moved to Maintenance). A page that
          // cannot scroll that far (1280 x 800 device) keeps its last action as low as it gets.
          const reachable=el=>{const target=scrollY+el.getBoundingClientRect().bottom-(limit-16);return target>=0&&target<=maxScroll;};
          const pick=(list,test)=>list.filter(el=>visible(el)&&test(el)).pop(),groups=["button.primary","button","a.btn",".device-overview a"].map(selector=>[...main.querySelectorAll(selector)]);
          let action=null;for(const group of groups)action=action||pick(group,reachable);
          const clamped=!action;for(const group of groups)action=action||pick(group,()=>true);
          if(!action)return null;
          window.__flowAnchor=action;
          scrollTo(0,Math.max(0,Math.min(maxScroll,scrollY+action.getBoundingClientRect().bottom-(limit-16))));
          action.focus();
          return{gap:limit-action.getBoundingClientRect().bottom,clamped,text:action.textContent.trim()};
        });
        assert(placed,label+": no visible action");
        if(placed.clamped)console.log(`feedback: ${label} cannot scroll its last action to the bottom bar (gap ${Math.round(placed.gap)} px)`);
        assert(placed.clamped?placed.gap>=0:placed.gap>=8&&placed.gap<=24,`${label}: action gap ${JSON.stringify(placed)}`);
        const before=await anchorState();
        assert.strictEqual(before.focused,true,label+": action focused");
        const steps=[
          ["success",()=>hook("showFeedback",{key:"f-ok",kind:"ok",text:okText,ttl:4000})],
          ["warning",()=>hook("showFeedback",{key:"f-warn",kind:"warn",text:warning})],
          ["failure",()=>hook("showFeedback",{key:"f-crit",kind:"critical",text:LONG_DE})],
          ["expiry",async()=>{await page.waitForTimeout(4500);await expired('#feedback-dock .feedback-item[data-key="f-ok"]',label+": success expired");}],
          ["dismiss",()=>dismissKey("f-warn")]];
        for(const [name,step] of steps){
          await step();
          const now=await anchorState();
          for(const key of["left","width"])assert(Math.abs(now[key]-before[key])<1,`${label} ${name}: action ${key} ${before[key]} -> ${now[key]}`);
          const flow=await flowGeometry();assert.deepStrictEqual(flow.overlaps,[],`${label} ${name}: in-flow content remains separate`);
          assert.strictEqual(now.focused,true,`${label} ${name}: focus kept`);
          assert.strictEqual(now.overlap,false,`${label} ${name}: action meets the dock`);
        }
        // (d) all closed: hidden again, #app-main keeps its own bottom padding; (e) no sideways overflow.
        await dismissAll();
        const closed=await flowGeometry();
        assert.strictEqual(closed.hidden,true,label+": dock hidden after closing");
        assert.strictEqual(closed.mainPadding,initial.mainPadding,label+": #app-main padding restored");
        assert(closed.scrollWidth<=closed.innerWidth,label+": horizontal overflow");
      }
    }

    tracking.projects=savedProjects;

    console.log("feedback: lifecycle");
    // One entry follows the page changes, also while every live poll hangs (Codex 5).
    await setLanguage(page,"en");
    await page.setViewportSize({width:360,height:800});
    await go(page,"projects",".project-list");
    await hookError("Project storage failed.");
    blockLive();
    try{
      for(let round=0;round<3;round++)for(const [hash,selector] of[["device",".device-overview"],["projects",".project-list"]]){
        await go(page,hash,selector);
        assert.strictEqual(await page.evaluate(()=>[...document.querySelectorAll('.feedback-item[data-key="action"]')].filter(node=>node.checkVisibility()).length),1,`lifecycle round ${round} ${hash}`);
      }
    }finally{mockBoard.releaseLive();}
    await dismissAll();

    console.log("feedback: capture");
    // Capture strip (#21c Task 4): 360 x 800 EN, project active, gate open; the fixture tags each applied point with the POST's request_id.
    const capSaved={fix:structuredClone(live.current_fix),accepted:live.current_quality.accepted,project:structuredClone(live.active_project),line:live.active_line,
      undo:live.undo_candidate,capacity:structuredClone(live.capacity),progress:structuredClone(live.measurement_progress),projects:structuredClone(tracking.projects),startup:live.tracking_startup};
    const shotDir=process.env.RTK_SHOT_DIR;if(shotDir)fs.mkdirSync(shotDir,{recursive:true});
    const shot=async name=>{if(shotDir)await page.screenshot({path:`${shotDir}/capture-${name}.png`});};
    const nextPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(300);};
    const STRIP="#shell-capture";
    const captureItem=()=>page.evaluate(selector=>__captureDOM.read(document.querySelector(selector+' .feedback-item[data-key="capture"]')),STRIP);
    const waitCapture=(kind,text,timeout=8000)=>page.waitForFunction(([selector,kind,text])=>{const item=document.querySelector(selector+' .feedback-item[data-key="capture"]');
      return Boolean(item)&&item.classList.contains(kind)&&(text==null||__captureDOM.read(item).text===__captureDOM.expected(text));},[STRIP,kind,text],{timeout}).catch(async()=>assert.fail(`capture entry ${kind} "${text}" expected, got ${JSON.stringify(await captureItem())}`));
    const undoOf=item=>item&&item.actions.find(action=>action.text==="Undo");
    const barButtons=()=>page.evaluate(()=>[...document.querySelectorAll(".field-actions button,#shell-capture button")].map(button=>({text:__captureDOM.label(button),disabled:button.disabled,dismiss:button.hasAttribute("data-feedback-dismiss"),strip:Boolean(button.closest(".capture-strip"))})));
    const assertBarLocked=async label=>{const list=await barButtons();assert(list.some(button=>!button.strip),label+": bar has actions");for(const button of list)assert.strictEqual(button.disabled,!button.dismiss,`${label}: ${button.text} ${button.dismiss?"usable":"locked"}`);};
    const waitBarFree=(label,timeout=6000)=>page.waitForFunction(()=>{const own=[...document.querySelectorAll(".field-actions > button")];return own.length>0&&own.some(button=>!button.disabled)&&!document.querySelector(".capture-strip .feedback-item.running");},null,{timeout}).catch(()=>assert.fail(label+": bar must be free again"));
    // A retained native action can exist while its whole owner is hidden for startup.
    const waitRestoredCapture=expected=>page.waitForFunction(({candidate,keys})=>{
      const live=window.__rtkFeedbackTest.store.state.live,action=document.querySelector('.field-actions>[data-action="object-point"]'),last=document.querySelector('.status-last'),visible=node=>Boolean(node&&!node.hidden&&node.getClientRects().length&&getComputedStyle(node).visibility!=="hidden");
      if(!live||live.tracking_startup&&live.tracking_startup.state!=="ready"||document.querySelector('#live-state')?.dataset.link!=="live"||!visible(action)||action.disabled)return false;
      const current=live.undo_candidate,same=candidate===null?current===null:current&&keys.every(key=>current[key]===candidate[key]);
      return Boolean(same&&(candidate===null||visible(last)));
    },{candidate:expected,keys:[...UNDO_FIELDS,"label"]},{timeout:10000});
    const clickBar=name=>clickMeasureAction(page,name);
    const clickStrip=name=>page.evaluate(([selector,name])=>{const button=[...document.querySelectorAll(selector+" button")].find(node=>__captureDOM.label(node)===name);if(!button)throw new Error("strip button "+name+" missing");button.click();},[STRIP,name]);
    const posts=()=>trackingPostLog.map(post=>post.action);
    const clearPosts=()=>{trackingPostLog.length=0;};
    const lastPost=action=>[...trackingPostLog].reverse().find(post=>post.action===action);
    const waitPost=async action=>{for(let index=0;index<60&&!lastPost(action);index++)await page.waitForTimeout(50);assert(lastPost(action),action+" POST expected");return lastPost(action);};
    const sheet=page.locator("dialog.action-sheet");
    const dialogText=async()=>{await sheet.waitFor();return sheet.locator(".kit-sheet-content>p").first().innerText();};
    const noDialog=async label=>{await page.waitForTimeout(300);assert.strictEqual(await page.locator("dialog.action-sheet").count(),0,label+": no dialog");};
    const liveFetches=()=>page.evaluate(()=>window.__liveFetches.slice());
    const recordFeedbackLive=()=>page.evaluate(()=>{window.__feedbackLive=[];const node=document.getElementById("rtk-feedback-live");if(window.__feedbackLiveObserver)window.__feedbackLiveObserver.disconnect();
      window.__feedbackLiveObserver=new MutationObserver(()=>{const list=window.__feedbackLive,text=node.textContent;if(list[list.length-1]!==text)list.push(text);});window.__feedbackLiveObserver.observe(node,{childList:true,characterData:true,subtree:true});});
    const feedbackLive=()=>page.evaluate(()=>window.__feedbackLive.slice());
    const hookCapturedPoint=candidate=>page.evaluate(c=>{const t=window.__rtkFeedbackTest;for(const n of ["showFeedback","capturedPointSpec"])if(typeof t[n]!=="function")throw new Error("product function "+n+" missing");t.showFeedback(Object.assign({key:"capture"},t.capturedPointSpec("Object point saved",c)));},candidate);
    // #112 B3: the card's Undo is immediate (the shown candidate is the cached one); the dialog of undoLast is reached through
    // a strip entry whose candidate is no longer the cached one (the fallback of undoCaptured).
    const STALE_UNDO={kind:"asset",feature_id:"a-stale",line_id:null,label:"Stale point",index:null,record_order:1,inventory_epoch:"a1b2c3d4"};
    const clickCard=async label=>{const card=page.locator("[data-field-last]");await card.waitFor({state:"visible"});
      if(label!=null)await page.waitForFunction(text=>document.querySelector("[data-field-last] .field-last-row b").textContent===text,label,{timeout:3000});
      await page.locator("[data-field-last] button[data-feedback-write]").click();};
    const staleEntry=async()=>{await hookCapturedPoint(STALE_UNDO);await waitCapture("ok","Object point saved · Stale point");};
    const staleUndo=async()=>{await staleEntry();await clickStrip("Undo");};
    const clearStrip=()=>page.evaluate(()=>{for(const button of document.querySelectorAll(".capture-strip [data-feedback-dismiss],#feedback-dock [data-feedback-dismiss]"))button.click();});
    const LINE={id:"l7",name:"Field route",state:"recording",recording_mode:"route",vertex_count:12,length_m:8.5,recording_sec:30};
    // #61 keeps a terminal refusal visible until the user closes its measurement sheet.
    const closeRefusal=async()=>{
      const refusal=page.locator("dialog.measurement-sheet[open]");
      if(await refusal.count()){
        assert(await refusal.locator(".measuring-failure").isVisible(),"only dismiss a completed refusal");
        await refusal.getByRole("button",{name:"Close",exact:true}).click();
        await refusal.waitFor({state:"detached"});
      }
    };
    const resetCapture=async({line=false,points=31}={})=>{
      await closeRefusal();
      mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];
      mockBoard.captureState={epoch:"a1b2c3d4",stack:[],order:40};
      live.measurement_progress={active:false,collected:0,total:5};delete live.tracking_startup;
      live.active_project={id:"p1",name:"Project",line_count:1,point_count:points};projectRow().point_count=points;
      live.active_line=line?Object.assign({},LINE):null;
      if(line)pushCandidate({kind:"vertex",feature_id:"l7",line_id:"l7",label:"Field route · V-12",index:12,record_order:++mockBoard.captureState.order});
      syncCandidate();
      await clearStrip();
      await nextPoll();
      await page.waitForFunction(()=>!document.querySelector(".capture-strip .feedback-item"),null,{timeout:3000}).catch(()=>assert.fail("strip must be empty after the reset"));
      clearPosts();
    };
    const openAsset=async name=>{await clickBar("Object point");await page.locator("dialog.asset-sheet").waitFor();await page.locator('dialog.asset-sheet input[name="name"]').fill(name);};
    // #61 opens a stable measurement sheet after the asset form's history step settles.
    const saveAsset=()=>page.locator("dialog.asset-sheet").getByRole("button",{name:"Save point"}).click();
    const addAssetFlow=async(name="Valve 21c")=>{await openAsset(name);await saveAsset();};
    // Both kinds cancel through the real measurement action; every resulting request is asserted below.
    const cancelMeasurement=async kind=>{assert(["vertex","asset"].includes(kind));await page.locator(".measurement-sheet[open]").waitFor();await page.waitForTimeout(1000);
      await page.locator(".measurement-sheet").getByRole("button",{name:"Cancel measurement"}).click();};
    const assertNoUndo=async label=>{const item=await captureItem();assert(!undoOf(item),label+": no Undo "+JSON.stringify(item));};
    try{
      await setLanguage(page,"en");
      await page.setViewportSize({width:360,height:800});
      live.current_fix=Object.assign({},capSaved.fix,{qual:4,fix_status_text:"RTK_FIXED",stale:false,fix_seq:(capSaved.fix.fix_seq||0)+50});
      live.current_quality.accepted=true;setVerdict([]);
      await resetCapture();
      await page.waitForFunction(selector=>Boolean(document.querySelector(selector)),STRIP,{timeout:4000}).catch(()=>assert.fail("capture strip missing"));
      assert.strictEqual(await page.evaluate(selector=>document.querySelector(selector).nextElementSibling===document.getElementById("shell-action-bar"),STRIP),true,"stable capture host precedes actions");

      console.log("feedback: capture U-07 start line");
      mockBoard.actionAnswers.start_line={delay:1500};
      await clickBar("Start line");
      await sheet.getByRole("button",{name:"Start recording"}).waitFor();
      await page.locator('dialog.action-sheet input[name="name"]').fill("Field route");
      await page.locator('dialog.action-sheet select[name="recording_mode"]').selectOption("route");
      const servedBefore=mockBoard.lastLiveServedAt;
      await sheet.getByRole("button",{name:"Start recording"}).click();
      await waitCapture("running","Starting line …",1400);
      await assertBarLocked("start line running");
      if(mockBoard.lastLiveServedAt!==servedBefore)console.log("feedback: a poll was answered before the running state was checked");
      await shot("start-running");
      assert.match((await waitPost("start_line")).request_id||"",/^r[a-z0-9]{6,20}$/,"start_line carries a request_id");
      await waitCapture("ok","Line recording started");
      await waitBarFree("start line done");
      await resetCapture();
      mockBoard.actionAnswers.start_line={status:400,body:{error:"invalid_tracking_request",message:"Select a project first."}};
      await clickBar("Start line");
      await page.locator('dialog.action-sheet input[name="name"]').fill("Field route");
      await page.locator('dialog.action-sheet select[name="recording_mode"]').selectOption("route");
      await sheet.getByRole("button",{name:"Start recording"}).click();
      await waitCapture("critical","Select a project first.");
      await shot("start-refused");
      await page.waitForTimeout(7200);
      assert.strictEqual((await captureItem()).kind,"critical","a refusal stays > 7 s");

      console.log("feedback: capture U-07 line point");
      await resetCapture({line:true});
      mockBoard.actionAnswers.add_vertex={delay:1500};
      await clickBar("Add line point");
      await page.locator(".measurement-sheet[open]").waitFor();
      await waitCapture("running","Saving line point …",1400);
      assert.strictEqual(await page.locator(".measurement-sheet[open]").count(),1,"measurement dialog in front of the running strip");
      assert.match((await waitPost("add_vertex")).request_id||"",/^r[a-z0-9]{6,20}$/);
      await waitCapture("ok","Line point saved · Field route · V-13");
      assert(undoOf(await captureItem()),"line point success offers Undo");
      await shot("vertex-ok");
      await resetCapture({line:true});
      mockBoard.actionAnswers.add_vertex={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["rtk_fixed_required","too_few_satellites"]}};
      await clickBar("Add line point");
      await waitCapture("critical","Measurement could not be completed.");
      assert.deepStrictEqual((await captureItem()).detail,[en["quality.rtk_fixed_required"],en["quality.too_few_satellites"]].join(" · "));
      await shot("vertex-refused");

      console.log("feedback: capture U-07 object point");
      await resetCapture();
      mockBoard.actionAnswers.add_asset={delay:1500};
      await addAssetFlow();
      await waitCapture("running","Saving object point …",1400);
      assert.match((await waitPost("add_asset")).request_id||"",/^r[a-z0-9]{6,20}$/);
      await waitCapture("ok","Object point saved · Valve 21c");
      assert(undoOf(await captureItem()),"object point success offers Undo");
      await resetCapture();
      mockBoard.actionAnswers.add_asset={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["gst_required"]}};
      await addAssetFlow();
      await waitCapture("critical","Measurement could not be completed.");
      assert.deepStrictEqual((await captureItem()).detail,en["quality.gst_required"]);

      console.log("feedback: capture U-07 pause, resume, finish, undo");
      await resetCapture({line:true});
      for(const [action,button,running,done] of [["pause","Pause","Pausing line …","Line paused"],["resume","Resume","Resuming line …","Line resumed"],["finish","Finish line","Finishing line …","Line finished"]]){
        mockBoard.actionAnswers[action]={delay:1500};
        await clickBar(button);
        if(action==="finish")await sheet.getByRole("button",{name:"Finish line"}).click();
        await waitCapture("running",running,1400);
        await assertBarLocked(action+" running");
        assert.strictEqual("request_id" in await waitPost(action),false,action+" carries no request_id");
        await waitCapture("ok",done);
        await waitBarFree(action+" done");
      }
      for(const [action,button] of [["pause","Pause"],["resume","Resume"],["finish","Finish line"]]){
        await resetCapture({line:true});
        if(action==="resume"){live.active_line.state="paused";await nextPoll();}
        mockBoard.actionAnswers[action]={status:400,body:{error:"invalid_tracking_request",message:"No line is currently recording."}};
        await clickBar(button);
        if(action==="finish")await sheet.getByRole("button",{name:"Finish line"}).click();
        await waitCapture("critical","No line is currently recording.");
      }
      // The card's Undo removes the shown point at once, with its exact identity.
      await resetCapture({line:true});
      mockBoard.actionAnswers.undo={delay:1500};
      await clickCard("Field route · V-12");
      await waitCapture("running","Removing last point …",1400);
      await noDialog("card Undo");
      await waitCapture("ok","Field route · V-12 removed");
      assert.deepStrictEqual(lastPost("undo").expect,{inventory_epoch:"a1b2c3d4",kind:"vertex",feature_id:"l7",index:12,record_order:41});
      await resetCapture({line:true});
      mockBoard.actionAnswers.undo={status:400,body:{error:"invalid_tracking_request",message:"No recorded point can be undone."}};
      await clickCard("Field route · V-12");
      await waitCapture("critical","No recorded point can be undone.");
      // The confirmation dialog of the fallback still names the cached point and sends its identity.
      await resetCapture({line:true});
      await staleUndo();
      assert.strictEqual(await dialogText(),"Remove line point “Field route · V-12”?");
      mockBoard.actionAnswers.undo={delay:1500};
      await sheet.getByRole("button",{name:"Undo last point"}).click();
      await waitCapture("running","Removing last point …",1400);
      await waitCapture("ok","Field route · V-12 removed");
      assert.deepStrictEqual(lastPost("undo").expect,{inventory_epoch:"a1b2c3d4",kind:"vertex",feature_id:"l7",index:12,record_order:41});

      console.log("feedback: capture cancel");
      for(const kind of ["vertex","asset"]){
        const action=kind==="vertex"?"add_vertex":"add_asset",okText=kind==="vertex"?"Line point saved · Field route · V-13":"Object point saved · Valve 21c";
        const start=async()=>{if(kind==="vertex")await clickBar("Add line point");else await addAssetFlow();};
        const count=()=>kind==="vertex"?live.active_line.vertex_count:live.active_project.point_count;
        // (1) confirmed cancel
        await resetCapture({line:kind==="vertex"});
        let before=count();
        mockBoard.actionAnswers[action]={delay:3000,cancelable:true};
        await start();await cancelMeasurement(kind);
        await waitCapture("info","Measurement cancelled");
        await assertNoUndo(kind+" cancelled");
        assert.strictEqual(count(),before,kind+": nothing stored");
        assert.deepStrictEqual(posts(),[action,"cancel_measurement"]);
        await page.waitForTimeout(4500);
        await expired(STRIP+' .feedback-item[data-key="capture"]',kind+": cancel notice expires");
        // (2) success despite the request to cancel
        await resetCapture({line:kind==="vertex"});
        before=count();
        mockBoard.actionAnswers[action]={delay:3000,cancelable:false,apply:true};
        await start();await cancelMeasurement(kind);
        await waitCapture("ok",okText);
        assert(undoOf(await captureItem()),kind+": success after a cancel request offers Undo");
        assert.strictEqual(count(),before+1,kind+": stored");
        // (3) cancel request, answer lost
        for(const apply of [true,false]){
          await resetCapture({line:kind==="vertex"});
          mockBoard.actionAnswers[action]={delay:3000,cancelable:false,apply,abort:true};
          mockBoard.checkAnswers=[{delay:1200}];
          await start();await cancelMeasurement(kind);
          await waitCapture("running","Result unknown – checking the device …");
          if(apply){await waitCapture("ok","Saved – confirmed by the device · "+okText.split(" · ").slice(1).join(" · "));assert(undoOf(await captureItem()));}
          else{await waitCapture("warn","Result unclear – check the project");await assertNoUndo(kind+" lost, not applied");}
        }
        // (4) the answer to the cancel request decides nothing
        await resetCapture({line:kind==="vertex"});
        mockBoard.actionAnswers.cancel_measurement={abort:true};
        mockBoard.actionAnswers[action]={delay:3000,apply:true};
        await start();await cancelMeasurement(kind);
        await waitCapture("ok",okText);
      }
      // (5) the sheet closed with Escape, the page left and opened again: the bar's Cancel measurement stays usable
      // with fresh data while the own capture still runs; the rest of the bar stays locked.
      await resetCapture({line:true});
      const vertexCount5=live.active_line.vertex_count;
      mockBoard.actionAnswers.add_vertex={delay:12000,cancelable:true};
      await clickBar("Add line point");
      await page.locator(".measurement-sheet[open]").waitFor();
      live.measurement_progress={active:true,mode:"fixed",phase:"collecting",collected:1,total:5,elapsed_sec:2,rejected_samples:0};
      await page.keyboard.press("Escape");
      await page.waitForFunction(()=>!document.querySelector(".measurement-sheet[open]"));
      await page.waitForTimeout(300);
      await go(page,"projects",".project-list");
      await go(page,"measure",".readiness-hero");
      const resumeCancel=page.locator(".field-actions .measurement-resume button",{hasText:"Cancel measurement"});
      try{
        await resumeCancel.waitFor();
        await waitCapture("running","Saving line point …");
        // The lock runs every second: two ticks after the bar was drawn.
        await page.waitForTimeout(2200);
        assert.strictEqual(await resumeCancel.isDisabled(),false,"Cancel measurement usable while the own capture runs");
        assert.strictEqual(await page.locator('.field-actions [data-action="add-vertex"]').isDisabled(),true,"Add line point stays locked");
        clearPosts();
        await resumeCancel.click();
        await waitCapture("info","Measurement cancelled");
        assert.deepStrictEqual(posts(),["cancel_measurement"]);
        assert.strictEqual(live.active_line.vertex_count,vertexCount5,"nothing stored after the cancel");
      }finally{live.measurement_progress={active:false,collected:0,total:5};}
      await resetCapture({line:true});
      mockBoard.actionAnswers.pause={body:{}};
      await clickBar("Pause");
      await waitCapture("ok","Line paused");

      console.log("feedback: capture double click and a foreign message");
      await resetCapture({line:true});
      mockBoard.actionAnswers.pause={delay:1500};
      await page.evaluate(async()=>{const button=[...document.querySelectorAll(".field-actions > button")].find(node=>node.textContent==="Pause");button.click();await new Promise(resolve=>setTimeout(resolve,50));const again=[...document.querySelectorAll(".field-actions > button")].find(node=>node.textContent==="Pause");if(again)again.click();});
      await waitCapture("running","Pausing line …",1400);
      await hookError("Other");
      await page.waitForSelector('#feedback-dock .feedback-item[data-key="action"]');
      await assertBarLocked("foreign message during the run");
      assert.strictEqual((await captureItem()).kind,"running","running stays visible");
      await waitCapture("ok","Line paused");
      await waitBarFree("after the double click");
      assert.deepStrictEqual(posts(),["pause"],"exactly one pause POST");

      console.log("feedback: capture undo");
      const vertexSuccess=async()=>{const label="Field route · V-"+(live.active_line.vertex_count+1);await clickBar("Add line point");await waitCapture("ok","Line point saved · "+label);return label;};
      // (1) quick undo without a dialog, with the server-checked identity
      await resetCapture({line:true});
      let label=await vertexSuccess();
      clearPosts();
      await clickStrip("Undo");
      await waitCapture("ok",label+" removed");
      assert.deepStrictEqual(trackingPostLog,[{action:"undo",expect:{inventory_epoch:"a1b2c3d4",kind:"vertex",feature_id:"l7",index:13,record_order:42}}]);
      assert.strictEqual(await page.locator("dialog.action-sheet").count(),0,"quick undo opens no dialog");
      // (2) Undo is gone after 6.5 s
      await resetCapture({line:true});
      await vertexSuccess();
      await page.waitForTimeout(6500);
      await page.waitForFunction(selector=>![...document.querySelectorAll(selector+" button")].some(node=>__captureDOM.label(node)==="Undo"),STRIP,{timeout:2000}).catch(()=>assert.fail("Undo must expire after 6 s"));
      // (3) server changed, browser cache unchanged: 409, nothing removed, the current candidate named
      await resetCapture({line:true});
      label=await vertexSuccess();
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));
      live.active_line.vertex_count+=1;
      pushCandidate({kind:"vertex",feature_id:"l7",line_id:"l7",label:"Field route · V-14",index:14,record_order:++mockBoard.captureState.order});
      const vertexBefore=live.active_line.vertex_count;
      clearPosts();
      await clickStrip("Undo");
      await waitCapture("warn","The last point changed – nothing was removed.");
      assert.deepStrictEqual((await captureItem()).detail,"Field route · V-14");
      assert.deepStrictEqual(posts(),["undo"]);
      assert.strictEqual(lastPost("undo").expect.index,13);
      assert.strictEqual(live.active_line.vertex_count,vertexBefore,"nothing removed");
      await noDialog("409");
      // (4) browser cache already changed: the dialog names the current candidate; cancel sends nothing
      await resetCapture({line:true});
      await vertexSuccess();
      live.active_line.vertex_count+=1;
      pushCandidate({kind:"vertex",feature_id:"l7",line_id:"l7",label:"Field route · V-14",index:14,record_order:++mockBoard.captureState.order});
      await nextPoll();
      clearPosts();
      await clickStrip("Undo");
      assert.strictEqual(await dialogText(),"Remove line point “Field route · V-14”?");
      assert.strictEqual(await sheet.locator("h2").innerText(),"Undo last point");
      await sheet.getByRole("button",{name:"Cancel"}).click();
      await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
      assert.deepStrictEqual(posts(),[]);
      // (5) a success whose candidate carries another request id offers no Undo
      await resetCapture({line:true});
      mockBoard.actionAnswers.add_vertex={apply:true,tag:"other"};
      await clickBar("Add line point");
      await waitCapture("ok","Line point saved");
      await assertNoUndo("foreign tag");
      // (6) r2-1: no candidate in the cache, a second browser adds one; the dialog names exactly it
      await resetCapture();
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));
      const fetchesBefore=(await liveFetches()).length;
      await staleEntry();
      assert.strictEqual(await page.locator("[data-field-last]").isHidden(),true,"(6) no card without a cached candidate");
      addForeignPoint("B1");
      // The strip entry stays for its ttl; its candidate is not the cached one, so undoCaptured falls back to undoLast.
      await clickStrip("Undo");
      assert.strictEqual(await dialogText(),"Remove object point “B1”?");
      const undoFetches=(await liveFetches()).slice(fetchesBefore);
      assert.strictEqual(undoFetches.filter(item=>item.once).length,1,"one fetchLiveOnce request: "+JSON.stringify(undoFetches));
      await sheet.getByRole("button",{name:"Cancel"}).click();
      await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
      assert.deepStrictEqual(posts(),[]);
      const b1=serverUndoCandidate();
      // With the next answer the card shows B1; its Undo sends exactly that identity, without a dialog.
      await nextPoll();
      await clickCard("B1");
      await waitCapture("ok","B1 removed");
      await noDialog("card Undo of B1");
      assert.deepStrictEqual(trackingPostLog,[{action:"undo",expect:{inventory_epoch:b1.inventory_epoch,kind:"asset",feature_id:b1.feature_id,index:null,record_order:b1.record_order}}]);
      // (7) no candidate anywhere: no card; the fallback gives a notice, no dialog, no POST
      await resetCapture();
      assert.strictEqual(await page.locator("[data-field-last]").isHidden(),true,"(7) no card without a candidate");
      await staleUndo();
      await waitCapture("info","Nothing to undo – no recorded point found");
      await noDialog("nothing to undo");
      assert.deepStrictEqual(posts(),[]);
      // (8) a point arrives while the dialog is open: 409, nothing removed, the new candidate named
      await resetCapture();
      addForeignPoint("X");
      await nextPoll();
      await staleUndo();
      assert.strictEqual(await dialogText(),"Remove object point “X”?");
      addForeignPoint("Y");
      const pointsBefore=live.active_project.point_count;
      await sheet.getByRole("button",{name:"Undo last point"}).click();
      await waitCapture("warn","The last point changed – nothing was removed.");
      assert.deepStrictEqual((await captureItem()).detail,"Y");
      assert.strictEqual(lastPost("undo").expect.feature_id,"f41");
      assert.strictEqual(live.active_project.point_count,pointsBefore);
      // (9) r3-1: the inventory was replaced (same ids, indices and orders, new epoch)
      await resetCapture();
      await addAssetFlow();
      await waitCapture("ok","Object point saved · Valve 21c");
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));
      replaceInventory("0badf00d");
      const assetsBefore=live.active_project.point_count;
      clearPosts();
      await clickStrip("Undo");
      await waitCapture("warn","The last point changed – nothing was removed.");
      assert.deepStrictEqual((await captureItem()).detail,"Valve 21c");
      assert.deepStrictEqual(posts(),["undo"]);
      assert.strictEqual(lastPost("undo").expect.inventory_epoch,"a1b2c3d4");
      assert.strictEqual(live.active_project.point_count,assetsBefore);
      await nextPoll();
      await clickCard("Valve 21c");
      await waitCapture("ok","Valve 21c removed");
      assert.strictEqual(lastPost("undo").expect.inventory_epoch,"0badf00d");
      assert.strictEqual(live.active_project.point_count,assetsBefore-1);

      console.log("feedback: capture unknown outcome");
      const checks=async()=>(await liveFetches()).filter(item=>item.check).length;
      // (a) lost answer after the mutation: checking, locked, then confirmed by the own request id
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:true,abort:true};
      mockBoard.checkAnswers=[{delay:1500}];
      await addAssetFlow();
      await waitCapture("running","Result unknown – checking the device …");
      await assertBarLocked("checking");
      await clickBar("Object point");
      await page.waitForTimeout(200);
      assert.strictEqual(await page.locator("dialog.asset-sheet").count(),0,"a second Object point opens nothing while checking");
      await waitCapture("ok","Saved – confirmed by the device · Valve 21c");
      assert(undoOf(await captureItem()));
      await waitBarFree("confirmed");
      assert.deepStrictEqual(posts(),["add_asset"]);
      // (a2) Codex P2: the check confirms B while no ordinary poll has answered since A; the store takes the checked
      // snapshot, so B's Undo is the quick one with B's identity (never a dialog for A and a 409).
      await resetCapture();
      await addAssetFlow("A1");
      await waitCapture("ok","Object point saved · A1");
      await nextPoll();
      blockPolls();
      try{
        // A poll answered just before the block may still land; after this pause none does until the release.
        await page.waitForTimeout(400);
        assert.strictEqual(await page.evaluate(()=>window.__rtkFeedbackTest.store.state.live.undo_candidate.label),"A1");
        mockBoard.actionAnswers.add_asset={apply:true,abort:true};
        await addAssetFlow();
        await waitCapture("ok","Saved – confirmed by the device · Valve 21c");
        const confirmedB=serverUndoCandidate();
        assert.strictEqual(await page.evaluate(()=>window.__rtkFeedbackTest.store.state.live.undo_candidate.label),"Valve 21c","the store holds the confirmed candidate");
        clearPosts();
        await clickStrip("Undo");
        await waitCapture("ok","Valve 21c removed");
        assert.strictEqual(await page.locator("dialog.action-sheet").count(),0,"quick undo opens no dialog");
        assert.deepStrictEqual(trackingPostLog,[{action:"undo",expect:{inventory_epoch:confirmedB.inventory_epoch,kind:"asset",feature_id:confirmedB.feature_id,index:null,record_order:confirmedB.record_order}}]);
        assert.strictEqual(serverUndoCandidate().label,"A1","A1 stays");
      }finally{mockBoard.releasePolls();}
      // (b) foreign +1, own not stored: unclear with Open project, never Undo
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:false,abort:true,delay:800};
      await addAssetFlow();
      addForeignPoint("B1");
      await waitCapture("warn","Result unclear – check the project");
      await assertNoUndo("foreign +1");
      assert.deepStrictEqual((await captureItem()).actions.map(action=>action.text),["Open project","Dismiss"]);
      await waitBarFree("unclear");
      await clickStrip("Open project");
      await page.waitForFunction(()=>location.hash==="#projects/p1");
      await go(page,"measure",".readiness-hero");
      // (c) own and foreign: still unclear
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:true,abort:true,afterApply:()=>addForeignPoint("B1")};
      await addAssetFlow();
      await waitCapture("warn","Result unclear – check the project");
      await assertNoUndo("own plus foreign");
      // (d) an old or merged store snapshot never counts
      for(const apply of [false,true]){
        await resetCapture();
        mockBoard.actionAnswers.add_asset={apply,abort:true};
        mockBoard.checkAnswers=[{delay:1500}];
        await addAssetFlow();
        await waitCapture("running","Result unknown – checking the device …");
        const requestId=lastPost("add_asset").request_id,cached=await page.evaluate(()=>window.__rtkFeedbackTest.store.state.live);
        await hookStoreSet({live:Object.assign({},cached,{undo_candidate:apply?Object.assign({},cached.undo_candidate||{},{request_id:null,label:"Merged"}):
          {kind:"asset",feature_id:"a99",line_id:null,label:"Valve 21c",index:null,record_order:99,request_id:requestId,inventory_epoch:"a1b2c3d4"}})});
        if(apply)await waitCapture("ok","Saved – confirmed by the device · Valve 21c");
        else await waitCapture("warn","Result unclear – check the project");
      }
      // (e) project change in between: unclear, Open project leads to the original project
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:true,abort:true};
      mockBoard.checkAnswers=[{active_project:{id:"p2",name:"Archive",line_count:0,point_count:0},undo_candidate:null}];
      await addAssetFlow();
      await waitCapture("warn","Result unclear – check the project");
      await clickStrip("Open project");
      await page.waitForFunction(()=>location.hash==="#projects/p1");
      await go(page,"measure",".readiness-hero");
      // (f) 507 tracking_storage_failed: unclear at once, announced once
      await resetCapture();
      await recordFeedbackLive();
      const checksBefore=await checks();
      mockBoard.actionAnswers.add_asset={status:507,body:{error:"tracking_storage_failed",message:"Could not store tracking data."}};
      await addAssetFlow();
      await waitCapture("warn","Result unclear – check the project");
      assert.deepStrictEqual(await feedbackLive(),["Saving object point …","Result unclear – check the project"]);
      assert.strictEqual(await checks(),checksBefore,"507 starts no check");
      // (g) deadline: the device keeps measuring; 46 s later the check ends unclear
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:false,abort:true};
      mockBoard.checkAnswers=Array.from({length:40},()=>({measurement_progress:{active:true}}));
      await addAssetFlow();
      await waitCapture("running","Result unknown – checking the device …");
      await shiftClock(46000);
      await waitCapture("warn","Result unclear – check the project",4000);
      mockBoard.checkAnswers=[];
      await waitBarFree("after the deadline",8000);
      // (g2) a check fetch hangs right before the deadline: it is aborted, the check ends unclear, no further fetch
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:false,abort:true};
      mockBoard.checkAnswers=[{measurement_progress:{active:true}},{hang:true}];
      // Playwright may report one aborted request twice: count each request once.
      const failed=new Set();const onFailed=request=>{if(request.url().endsWith("/api/ui/live")&&request.headers()["x-rtk-check"]==="1")failed.add(request.url()+"@"+request.timing().startTime);};
      page.on("requestfailed",onFailed);
      try{
        const checksAtStart=await checks();
        const firstAnswer=page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.request().headers()["x-rtk-check"]==="1");
        await addAssetFlow();
        await firstAnswer;
        const answeredAt=Date.now(),firstCheck=await checks(),checkStart=(await liveFetches()).filter(item=>item.check)[checksAtStart].at;
        assert.strictEqual(firstCheck,checksAtStart+1,"one check fetch answered");
        // The 2 s pause was scheduled before this shift (the page's timers run in real time): the shift leaves about
        // 400 ms of the 45 s for the next, hanging fetch.
        const shiftedAt=Date.now();
        await shiftClock(42600-(answeredAt-checkStart));
        await waitCapture("warn","Result unclear – check the project",2500);
        assert(Date.now()-shiftedAt<=2500+300,"unclear within 2.5 s after the shift");
        await page.waitForTimeout(300);
        assert.strictEqual(failed.size,1,"the hanging check fetch was aborted: "+JSON.stringify([...failed]));
        const afterChecks=await checks();
        assert.strictEqual(afterChecks,firstCheck+1,"two check fetches: "+JSON.stringify({shiftedAt,answeredAt,checkStart,checks:(await liveFetches()).filter(item=>item.check).slice(checksAtStart)}));
        await page.waitForTimeout(2500);
        assert.strictEqual(await checks(),afterChecks,"no further check fetch");
        await waitBarFree("after the hanging fetch",8000);
      }finally{page.off("requestfailed",onFailed);}
      // (j) 500 after the mutation with a tag: confirmed, never a refusal
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:true,status:500,body:{error:"internal_error",message:"The device encountered an internal error."}};
      await addAssetFlow();
      await waitCapture("ok","Saved – confirmed by the device · Valve 21c");
      assert(undoOf(await captureItem()));
      assert.strictEqual(await page.locator(STRIP+" .feedback-item.critical").count(),0);
      assert.deepStrictEqual(posts(),["add_asset"]);
      // (k) 500 after the mutation without a tag: unclear, the next poll shows the stored point
      await resetCapture();
      mockBoard.actionAnswers.add_asset={apply:true,tag:false,status:500,body:{error:"internal_error",message:"The device encountered an internal error."}};
      await addAssetFlow();
      await waitCapture("warn","Result unclear – check the project");
      await assertNoUndo("500 without tag");
      await nextPoll();
      assert.strictEqual(await page.evaluate(()=>__rtkFeedbackTest.store.state.live.active_project.point_count),32,"checked store shows the actual persisted point count");
      assert((await page.locator(".status-last").innerText()).includes("Valve 21c"),"the actual stored candidate is visible");
      // (l) 503 device_busy: checked, then unclear, never a refusal
      await resetCapture();
      await recordFeedbackLive();
      mockBoard.actionAnswers.add_asset={apply:false,status:503,body:{error:"device_busy",message:"Not enough memory on the device; try again."}};
      await addAssetFlow();
      await waitCapture("warn","Result unclear – check the project");
      assert((await feedbackLive()).includes("Result unknown – checking the device …"),"device_busy is checked");
      assert.strictEqual(await page.locator(STRIP+" .feedback-item.critical").count(),0);
      // (m) 503 survey_loading: answered before any mutation, a refusal without a check
      await resetCapture();
      await recordFeedbackLive();
      mockBoard.actionAnswers.add_asset={status:503,body:{error:"survey_loading",message:"Survey storage is loading or unavailable. Please wait."}};
      await addAssetFlow();
      await waitCapture("critical","Survey storage is loading or unavailable. Please wait.");
      assert(!(await feedbackLive()).includes("Result unknown – checking the device …"),"survey_loading starts no check");
      // (n) pause with 500: no request id, unclear at once
      await resetCapture({line:true});
      const pauseChecks=await checks();
      mockBoard.actionAnswers.pause={status:500,body:{error:"internal_error",message:"The device encountered an internal error."}};
      await clickBar("Pause");
      await waitCapture("warn","Result unclear – check the project");
      assert.strictEqual(await checks(),pauseChecks,"no check without a request id");
      assert.strictEqual(await page.locator(STRIP+" .feedback-item.critical").count(),0);
      // (i) dismissing the unclear notice only removes it
      assert.strictEqual(await page.locator(".feedback-item.running").count(),0);
      await waitBarFree("before dismiss");
      await clickStrip("Dismiss");
      await page.waitForFunction(selector=>!document.querySelector(selector+' .feedback-item[data-key="capture"]'),STRIP);
      assert.strictEqual(await page.locator(".feedback-item.running").count(),0);
      await waitBarFree("after dismiss");
      // (h) restart with a new sign-in: the new document knows nothing of the old request
      await resetCapture();
      // After 800 ms the asset sheet's history step has landed; the measurement sheet closes with the lost answer, and its
      // own history.back() is still in flight when the check answers 401 (the redirect must wait for it, #24).
      mockBoard.actionAnswers.add_asset={apply:true,abort:true,delay:800};
      const loading={tracking_startup:{state:"loading"},undo_candidate:null};
      mockBoard.checkAnswers=[{status:401,reboot:true,next:Array(8).fill(loading)}];
      await addAssetFlow();
      await page.waitForURL(/\?return=/);
      await page.waitForSelector(".readiness-hero");
      await page.waitForFunction(()=>window.__rtkFeedbackTest.store.state.live?.tracking_startup?.state==="loading",null,{timeout:10000});
      const loadingBoundary=await page.evaluate(()=>{const live=window.__rtkFeedbackTest.store.state.live,action=document.querySelector('.field-actions>[data-action="object-point"]');return{retained:Boolean(action),visible:Boolean(action&&action.getClientRects().length),candidate:live.undo_candidate,pointCount:live.active_project.point_count};});
      assert.deepStrictEqual(loadingBoundary,{retained:true,visible:false,candidate:null,pointCount:32},"delayed startup retains an unusable action before the actual stored candidate arrives");
      let restored=false;const restoredCapture=waitRestoredCapture(serverUndoCandidate()).then(()=>{restored=true;});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.strictEqual(restored,false,"retained hidden action cannot satisfy post-sign-in readiness");
      console.log("feedback: post-sign-in readiness blocks the retained hidden startup action");
      // Release only the synthetic loading responses after proving the wait rejects that boundary.
      mockBoard.liveAnswers=[];
      await restoredCapture;
      await nextPoll();
      assert.strictEqual(await page.locator('.feedback-item[data-key="capture"]').count(),0,"no capture entry in the new document");
      assert.strictEqual(await page.locator("#shell-capture [data-feedback-write]").count(),0,"no quick Undo in the new document; permanent Undo still confirms");
      assert.deepStrictEqual(posts(),["add_asset"],"no POST from the new document");
      assert.strictEqual(await page.evaluate(()=>__rtkFeedbackTest.store.state.live.active_project.point_count),32,"reloaded store retains the persisted count");
      assert((await page.locator(".status-last").innerText()).includes("Valve 21c"),"the actual stored point remains visible after sign-in");
      assert.strictEqual(serverUndoCandidate().request_id,null,"RAM tags empty after the restart");
      // (h2, h3) The sign-in redirect is not lost to a closing sheet's history step (#24): the redirect starts while the
      // sheets' own history.back() calls are still in flight. h2: the answer is lost at once and the check answers 401;
      // h3: the request itself answers 401, so the redirect starts before the measurement sheet closes. The sign-in page
      // answers after 300 ms like a busy device, so a traversal landing meanwhile would abort the redirect every time.
      const signInLands=async(label,answer,check)=>{
        await resetCapture();
        mockBoard.actionAnswers.add_asset=answer;
        mockBoard.checkAnswers=check?[check]:[];
        const aborted=[],onFailed=request=>{if(request.isNavigationRequest())aborted.push(request.url()+" "+(request.failure()||{}).errorText);};
        page.on("requestfailed",onFailed);
        try{
          await page.evaluate(()=>{window.__beforeSignIn=true;});
          const loaded=page.waitForEvent("load",{timeout:10000});
          mockBoard.signInPageDelay=300;
          await addAssetFlow();
          await loaded.catch(()=>assert.fail(label+": the sign-in redirect did not load: "+JSON.stringify(aborted)));
        }finally{page.off("requestfailed",onFailed);mockBoard.signInPageDelay=0;}
        assert.deepStrictEqual(aborted,[],label+": no aborted navigation");
        assert.strictEqual(await page.evaluate(()=>window.__beforeSignIn),undefined,label+": a new document");
        assert(new URL(page.url()).searchParams.get("return").startsWith("/#"),label+": sign-in return target "+page.url());
        await page.waitForSelector(".readiness-hero");
        await waitRestoredCapture(serverUndoCandidate());
        assert.strictEqual(await page.locator("dialog[open]").count(),0,label+": no sheet open in the new document");
      };
      await signInLands("h2 lost answer at once",{apply:true,abort:true},{status:401,reboot:true,next:[loading,loading]});
      await signInLands("h3 401 on the request",{status:401,body:{error:"admin_session_required",message:"Sign in again."}},null);
      assert.deepStrictEqual(posts(),["add_asset"],"h3: one POST");

      console.log("feedback: capture focus");
      await resetCapture({line:true});
      await vertexSuccess();
      await recordFeedbackLive();
      await page.evaluate(selector=>{const button=[...document.querySelectorAll(selector+" button")].find(node=>__captureDOM.label(node)==="Undo");window.__focusTarget=button;button.focus();},STRIP);
      await page.waitForTimeout(4500);
      assert.strictEqual(await page.evaluate(()=>document.activeElement.isSameNode(window.__focusTarget)),true,"Undo keeps the focus over two polls");
      assert.deepStrictEqual(await feedbackLive(),[],"no second announcement");
      await resetCapture({line:true});
      mockBoard.actionAnswers.add_vertex={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["gst_required"]}};
      await clickBar("Add line point");
      await waitCapture("critical","Measurement could not be completed.");
      await closeRefusal(); // The underlying strip becomes focusable after the modal is dismissed.
      await recordFeedbackLive();
      await page.evaluate(selector=>{const button=document.querySelector(selector+' .feedback-item[data-key="capture"] [data-feedback-dismiss]');window.__focusTarget=button;button.focus();},STRIP);
      await page.waitForTimeout(4500);
      assert.strictEqual(await page.evaluate(()=>document.activeElement.isSameNode(window.__focusTarget)),true,"Dismiss keeps the focus over two polls");
      assert.deepStrictEqual(await feedbackLive(),[]);

      console.log("feedback: capture loss");
      const refusalCandidate={kind:"asset",feature_id:"a77",line_id:null,label:"Valve 21c",index:null,record_order:77,request_id:"r-x",inventory_epoch:"a1b2c3d4"};
      blockLive();
      try{
        await shiftClock(11000);
        await page.waitForFunction(()=>document.querySelector(".readiness-hero").classList.contains("stale-critical"),null,{timeout:2500});
        for(const button of await barButtons())assert.strictEqual(button.disabled,!button.dismiss,`loss: ${button.text}`);
        await clickStrip("Dismiss");
        await page.waitForFunction(selector=>!document.querySelector(selector+' .feedback-item[data-key="capture"]'),STRIP);
        await hookCapturedPoint(refusalCandidate);
        const undo=undoOf(await captureItem());
        assert(undo&&undo.disabled===true,"a new Undo is locked at once: "+JSON.stringify(undo));
      }finally{mockBoard.releaseLive();}
      // Dock (r2-7): the lock follows the transport on every page.
      await resetCapture({line:true});
      await vertexSuccess();
      await page.evaluate(()=>{location.hash="projects";});
      await page.waitForSelector("#feedback-dock .feedback-item[data-key=\"capture\"] button[data-feedback-write]");
      assert.strictEqual(await page.locator("#feedback-dock button[data-feedback-write]").isDisabled(),false,"dock Undo usable");
      // The 6 s Undo runs on real time (Date.now), the loss on the shifted clock; a long-lived entry keeps the lock check off that race.
      await page.evaluate(c=>{const t=window.__rtkFeedbackTest;t.showFeedback(Object.assign({key:"capture"},t.capturedPointSpec("Line point saved",c),{ttl:30000}));},refusalCandidate);
      assert.strictEqual(await page.locator("#feedback-dock button[data-feedback-write]").isDisabled(),false,"long-lived dock Undo usable");
      // The mutation answer renewed the data age too; a poll answered after it makes lastLiveServedAt the page's reference again.
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.ok());
      blockLive();
      try{
        // The projects page polls every 5 s: the loss shows after 13 s without an answer.
        const waitMore=Math.max(0,2100-(Date.now()-mockBoard.lastLiveServedAt));
        if(waitMore)await page.waitForTimeout(waitMore);
        await shiftClock(11000);
        await page.waitForFunction(()=>{const b=document.querySelector("#feedback-dock button[data-feedback-write]");return b&&b.disabled;},null,{timeout:1500}).catch(async()=>assert.fail("dock Undo must lock with the loss "+JSON.stringify(await page.evaluate(()=>({hash:location.hash,link:(document.getElementById("live-state")||{dataset:{}}).dataset.link,pill:(document.getElementById("live-state")||{}).textContent,dock:[...document.querySelectorAll("#feedback-dock .feedback-item")].map(item=>[item.dataset.key,item.textContent,[...item.querySelectorAll("button")].map(b=>[b.textContent,b.disabled,b.hasAttribute("data-feedback-write")])])})).catch(e=>String(e)))+" sinceServed="+(Date.now()-mockBoard.lastLiveServedAt)));
        assert.strictEqual(await page.locator('#feedback-dock .feedback-item[data-key="capture"] [data-feedback-dismiss]').isDisabled(),false,"dock Dismiss usable");
        const postsBefore=posts().length;
        await hook("undoCaptured",serverUndoCandidate());
        await page.waitForTimeout(300);
        assert.strictEqual(posts().length,postsBefore,"a direct call sends nothing while the data is lost");
      }finally{mockBoard.releaseLive();}
      await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);
      await page.waitForTimeout(1200);
      await page.waitForFunction(()=>{const b=document.querySelector("#feedback-dock button[data-feedback-write]");return b&&!b.disabled;},null,{timeout:2500}).catch(()=>assert.fail("dock Undo usable again"));
      await page.evaluate(c=>{const t=window.__rtkFeedbackTest;t.showFeedback(Object.assign({key:"capture"},t.capturedPointSpec("Object point saved",c),{ttl:30000}));},refusalCandidate);
      assert.strictEqual(await page.locator("#feedback-dock button[data-feedback-write]").isDisabled(),false,"a fresh dock Undo is usable with fresh data");
      await clearStrip();
      await go(page,"measure",".readiness-hero");

      console.log("feedback: capture first button");
      await resetCapture();
      live.current_fix=Object.assign({},live.current_fix,{qual:5,fix_status_text:"RTK_FLOAT",fix_seq:live.current_fix.fix_seq+1});
      live.current_quality.accepted=false;setVerdict(["rtk_fixed_required"]);
      await nextPoll();
      await hookError("Other");
      await hookCapturedPoint(refusalCandidate);
      await nextPoll();await nextPoll();
      const firstButton=await page.evaluate(()=>{const bar=document.querySelector(".field-actions"),button=bar.querySelector('[data-action="start-line"]'),reason=bar.querySelector('[data-action="object-point"][disabled] .kit-reason:not([hidden])'),strip=document.getElementById("shell-capture");return{text:__captureDOM.label(button),disabled:button.disabled,routeOnly:button.querySelector("small").textContent===RtkI18n.t("measure.route_only"),reason:reason&&reason.textContent,stripLast:strip.nextElementSibling.contains(bar)};});
      assert.deepStrictEqual(firstButton,{text:"Start line",disabled:false,routeOnly:true,reason:en["measure.locked"].replace("{reason}",en["ui.gate_row_fix"]),stripLast:true});
      assert.strictEqual(undoOf(await captureItem()).disabled,false,"Undo untouched by the wrapper");
      await page.evaluate(selector=>document.querySelector('#feedback-dock .feedback-item[data-key="action"] [data-feedback-dismiss]').click(),STRIP);
      await page.waitForFunction(selector=>!document.querySelector('#feedback-dock .feedback-item[data-key="action"]'),STRIP);
      await clickBar("Start line");
      await sheet.getByRole("button",{name:"Start recording"}).waitFor();
      await page.keyboard.press("Escape");
      await page.waitForFunction(()=>!document.querySelector("dialog.action-sheet"));
      await hookError("Other");
      await page.evaluate(selector=>{window.__stripNode=document.querySelector(selector);},STRIP);
      live.tracking_startup={state:"loading"};
      await nextPoll();
      const loadingBar=await page.evaluate(()=>{const bar=document.querySelector(".field-actions"),muted=document.querySelector(".readiness-hero .field-reason:not([hidden])");return{muted:muted&&muted.textContent,same:document.getElementById("shell-capture")===window.__stripNode,last:window.__stripNode.nextElementSibling.contains(bar)};});
      assert.deepStrictEqual(loadingBar,{muted:"Measurement actions unlock when survey storage is ready.",same:true,last:true});
      delete live.tracking_startup;
      await nextPoll();
      assert(await page.evaluate(()=>[...document.querySelectorAll(".field-actions > button")].some(node=>node.dataset.action==="start-line"&&!node.disabled)),"normal bar again");
      live.measurement_progress={active:true,mode:"fixed",elapsed_sec:3,collected:1,total:5};
      await nextPoll();
      assert.strictEqual(await page.evaluate(selector=>document.querySelector("#feedback-dock [data-feedback-dismiss]").disabled,STRIP),false,"Dismiss usable during a measurement");
      live.measurement_progress={active:false,collected:0,total:5};
      live.current_quality.accepted=true;setVerdict([]);
      await nextPoll();

      console.log("feedback: capture lifecycle");
      await resetCapture();
      mockBoard.actionAnswers.add_asset={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["gst_required"]}};
      await addAssetFlow();
      await waitCapture("critical","Measurement could not be completed.");
      blockLive();
      try{
        for(let round=0;round<3;round++){
          for(const [hash,selector] of [["projects",".project-list"],["device",".device-overview"],["status",".readiness-hero"]]){
            await go(page,hash,selector);
            const state=await page.evaluate(()=>({strip:document.querySelectorAll(".capture-strip .feedback-item").length,dock:document.querySelectorAll("#feedback-dock .feedback-item").length,
              dockHidden:document.getElementById("feedback-dock").hidden,stripInMain:document.querySelectorAll("#app-main .capture-strip").length}));
            if(hash==="status")assert.deepStrictEqual([state.strip,state.dockHidden],[1,true],`lifecycle ${round} status: `+JSON.stringify(state));
            else assert.deepStrictEqual([state.dock,state.stripInMain],[1,0],`lifecycle ${round} ${hash}: `+JSON.stringify(state));
          }
        }
      }finally{mockBoard.releaseLive();}

      console.log("feedback: capture widths");
      const countBefore=await page.evaluate(()=>[...document.querySelectorAll(".field-actions button")].filter(button=>!button.closest(".capture-strip")).length);
      for(const lang of ["en","de"]){
        await setLanguage(page,lang);
        const dict=lang==="de"?deDict:en;
        for(const size of [...[320,360,390,480,1280].map(width=>({width,height:800})),{width:320,height:480}]){
          const label=`${lang} ${size.width}x${size.height}`;
          await page.setViewportSize(size);
          await page.evaluate(()=>scrollTo(0,0));
          // Below 560 px the empty #21a bar alone covers the hero title at scroll 0 (134 px at 320 x 480), so the strip must add nothing while empty.
          const shortView=size.height<560;
          if(shortView){
            await page.waitForFunction(selector=>!document.querySelector(selector+" .feedback-item"),STRIP);
            const empty=await page.evaluate(selector=>{const strip=document.querySelector(selector),bar=strip.parentNode,withStrip=bar.getBoundingClientRect().height,display=strip.style.display;
              strip.style.display="none";const without=bar.getBoundingClientRect().height;strip.style.display=display;return{withStrip,without};},STRIP);
            assert(Math.abs(empty.withStrip-empty.without)<=0.5,label+": the empty strip leaves the #21a bar height unchanged "+JSON.stringify(empty));
          }
          await hookCapturedPoint(refusalCandidate);
          await hook("showFeedback",{key:"action",kind:"critical",text:"Measurement could not be completed.",reasons:[dict["quality.rtk_fixed_required"],dict["quality.too_few_satellites"]]});
          // A third entry: the strip keeps its cap of two.
          if(shortView){
            const warning=warnTexts[lang];
            assert(typeof warning==="string"&&warning.length>0,label+": warning fixture text");
            await hook("showFeedback",{key:"f-warn",kind:"warn",text:warning});
            assert.strictEqual(await page.locator("#rtk-feedback-live").textContent(),warning,label+": warning announced");
            assert.strictEqual(await page.evaluate(()=>{const node=document.querySelector('[data-key="f-warn"] .feedback-text');return node&&node.textContent;}),warning,label+": warning rendered");
          }
          const geometry=await page.evaluate(selector=>{const strip=document.querySelector(selector),bar=strip.parentNode,nav=document.querySelector(".mobile-nav"),hero=document.querySelector(".readiness-hero"),title=hero.querySelector(".hero-state b");
            const box=node=>{const r=node.getBoundingClientRect();return{top:r.top,bottom:r.bottom,left:r.left,right:r.right,height:r.height};};
            scrollTo(0,0);const heroBox=box(title),hit=document.elementFromPoint((heroBox.left+heroBox.right)/2,(heroBox.top+heroBox.bottom)/2),heroFree=Boolean(hit&&hero.contains(hit));
            // Scrolled into view: the hero title right below the sticky header.
            const header=document.querySelector(".app-header");scrollBy(0,box(title).top-box(header).bottom);
            const shown=box(title),shownHit=document.elementFromPoint((shown.left+shown.right)/2,(shown.top+shown.bottom)/2),heroShown={title:shown,headerBottom:box(header).bottom,barTop:box(bar).top,hit:Boolean(shownHit&&hero.contains(shownHit))};
            bar.scrollIntoView({block:"end"});
            return{strip:box(strip),bar:box(bar),nav:getComputedStyle(nav).display!=="none"?box(nav):null,innerHeight,innerWidth,scrollWidth:document.documentElement.scrollWidth,heroFree,heroShown,items:strip.querySelectorAll(".feedback-item").length};},STRIP);
          await shot("widths-"+label.replace(/\s/g,"-"));
          assert.strictEqual(geometry.items,1,label+": capture owns its dedicated slot");
          assert(geometry.strip.top>=geometry.bar.top-0.5&&geometry.strip.bottom<=geometry.bar.bottom+0.5,label+": strip inside the bar "+JSON.stringify(geometry));
          assert(geometry.strip.top>=-0.5&&geometry.strip.bottom<=geometry.innerHeight+0.5,label+": strip in the viewport "+JSON.stringify(geometry));
          assert(geometry.strip.height<=0.3*geometry.innerHeight+0.5,label+": strip height "+geometry.strip.height);
          if(geometry.nav&&size.width<900)assert(geometry.bar.bottom<=geometry.nav.top+0.5,label+": bar above the navigation "+JSON.stringify(geometry));
          if(!shortView)assert.strictEqual(geometry.heroFree,true,label+": hero not covered at scroll 0");
          else{
            const shown=geometry.heroShown;
            assert(shown.hit&&shown.title.top>=shown.headerBottom-0.5&&shown.title.bottom<=shown.barTop+0.5,label+": hero title fully visible above the action bar once scrolled into view "+JSON.stringify(shown));
            assert(geometry.items<=2,label+": at most two strip entries");
            await hook("dismissFeedback","f-warn");
          }
          assert(geometry.scrollWidth<=geometry.innerWidth,label+": horizontal overflow");
          await clearStrip();
        }
      }
      await setLanguage(page,"en");
      await page.setViewportSize({width:360,height:800});
      await page.waitForFunction(()=>!document.querySelector(".capture-strip .feedback-item"));
      assert.strictEqual(await page.evaluate(()=>[...document.querySelectorAll(".field-actions button")].filter(button=>!button.closest(".capture-strip")).length),countBefore,"bar buttons back to their count");

      console.log("feedback: capacity #45");
      // Issue reproduction (82 % of the limit, measurement store ready) and the guaranteed place for a capture under a critical limit.
      const setCapacity=used=>{live.capacity={used,limit:5000,remaining:5000-used,percent:Math.floor(used*100/5000),writable:true,
        level:used>=5000?"full":used>=4900?"critical":used>=4500?"warning":used>=4000?"notice":"ok"};};
      const CAP_ENTRY='.feedback-item[data-key="capacity"]',CAP_DOCK="#feedback-dock "+CAP_ENTRY;
      const capFree=async(selector,label)=>assert.deepStrictEqual(await paintProblems(page,selector),[],label+": "+selector);
      const capGeometry=async(label)=>{
        // The notice is under the header in document flow and can be read without covering content.
        await page.locator(CAP_DOCK).evaluate(node=>node.scrollIntoView({block:"start",behavior:"instant"}));
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        const end=await page.evaluate(selector=>{const r=document.querySelector(selector).getBoundingClientRect(),nav=document.querySelector(".mobile-nav"),
          navShown=getComputedStyle(nav).display!=="none";return{top:r.top,bottom:r.bottom,left:r.left,right:r.right,headerBottom:document.querySelector(".app-header").getBoundingClientRect().bottom,
            navTop:navShown?nav.getBoundingClientRect().top:innerHeight,innerWidth,scrollWidth:document.documentElement.scrollWidth,scrollY,scrollHeight:document.documentElement.scrollHeight,innerHeight,margin:getComputedStyle(document.querySelector("#feedback-dock")).marginBottom};},CAP_DOCK);
        assert(end.top>=end.headerBottom-0.5&&end.bottom<=end.navTop+0.5&&end.left>=0&&end.right<=end.innerWidth+0.5,label+": entry fully visible "+JSON.stringify(end));
        assert(end.scrollWidth<=end.innerWidth,label+": horizontal overflow");
        await capFree(CAP_DOCK,label+" at the end");
        if(end.navTop<await page.evaluate(()=>innerHeight))await capFree(".mobile-nav",label);
        // Every primary action stays free of the dock when it is focused. Since #116 E1 (plan 2026-11-13-ux-116-projects.md
        // Task 1.1: "#header-extra button.primary" named "New project") the project list's primary action is the shell's
        // header action, outside #app-main, so the header slot is probed as well (R-221).
        const actions=await page.evaluate(()=>[...document.querySelectorAll("#app-main button.primary,#app-main a.primary,#header-extra button.primary,#header-extra a.primary")].filter(node=>node.checkVisibility()&&!node.disabled).map((node,index)=>{node.dataset.capProbe=String(index);return index;}));
        for(const index of actions){
          const state=await page.evaluate(index=>{const node=document.querySelector('[data-cap-probe="'+index+'"]');node.focus();const r=node.getBoundingClientRect(),d=document.querySelector("#feedback-dock").getBoundingClientRect();
            const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return{overlap:r.left<d.right&&d.left<r.right&&r.top<d.bottom&&d.top<r.bottom,painted:Boolean(hit&&node.contains(hit)),inView:r.top>=0&&r.bottom<=innerHeight};},index);
          assert.deepStrictEqual(state,{overlap:false,painted:true,inView:true},`${label}: primary action ${index} focused`);
        }
        await page.evaluate(()=>new Promise(resolve=>{for(const node of document.querySelectorAll("[data-cap-probe]"))delete node.dataset.capProbe;scrollTo({top:0,behavior:"instant"});requestAnimationFrame(()=>requestAnimationFrame(resolve));}));
        await capFree("#app-main > :first-child",label+" at the top");
        return actions.length;
      };
      const capRepro=async(lang,size)=>{
        const label=`${lang} ${size.width}x${size.height}`,vt=text=>lang==="de"?v2de[text]:text;
        setCapacity(31);delete live.tracking_startup;
        await setLanguage(page,lang);await page.setViewportSize(size);
        setCapacity(4100);
        await page.reload();await page.waitForSelector(".readiness-hero");
        // (1) the measuring screen: no entry, the hero and the project stay free, the panel carries the message.
        await page.waitForFunction(()=>!document.querySelector("[data-field-capacity] .capacity-message").hidden);
        assert.strictEqual(await page.locator(CAP_ENTRY).count(),0,label+": no capacity entry on the measuring screen");
        assert((await page.locator("[data-field-capacity]").textContent()).includes(vt("Recording capacity is running low")),label+": panel message");
        await page.evaluate(()=>scrollTo(0,0));
        for(const selector of [".readiness-hero","#view-title"])await capFree(selector,label+" measuring");
        // (2) straight to the projects page, then the device page: the entry sits in the dock, covering nothing.
        let primaries=0;
        for(const [hash,selector] of [["projects",".project-list"],["device",".device-overview"]]){
          await go(page,hash,selector);
          await page.waitForSelector(CAP_DOCK);
          assert.strictEqual(await page.locator(CAP_DOCK).count(),1,`${label} ${hash}: one capacity entry`);
          const probed=await capGeometry(`${label} ${hash}`);
          // The project list always has its header action "New project" (E1); it must be among the probed actions.
          if(hash==="projects")assert(probed>=1,`${label} projects: the header action New project was probed`);
          primaries+=probed;
        }
        return primaries;
      };
      try{
        await capRepro("en",{width:390,height:844});
        // A further poll, one entry; keyboard dismissal; the automatic removal after the notice time (a fresh page: the entry lives 10 s).
        setCapacity(31);await nextPoll();setCapacity(4100);
        await page.evaluate(()=>{location.hash="projects";});await page.reload();await page.waitForSelector(".project-list");
        await page.waitForSelector(CAP_DOCK);
        // Off the measuring screen a poll takes 5 s and the notice lives 10 s: one more poll, still one entry.
        await nextPoll();
        assert.strictEqual(await page.locator(CAP_DOCK).count(),1,"one entry after a further poll");
        await page.locator(CAP_DOCK+" [data-feedback-dismiss]").focus();
        await page.keyboard.press("Enter");
        await page.waitForFunction(selector=>!document.querySelector(selector),CAP_DOCK);
        await page.reload();await page.waitForSelector(".project-list");await page.waitForSelector(CAP_DOCK);
        await page.waitForTimeout(10500);
        await expired(CAP_DOCK,"the capacity notice must leave after about 10 s");
        // (4) a critical limit and a long failure from the real field diagnostics, 320 px: both visible, the failure first, nothing overlaps.
        setCapacity(31);await nextPoll();
        await page.setViewportSize({width:320,height:640});
        await go(page,"device/diagnostics/field",".field-diagnostics-card");
        setCapacity(4900);await nextPoll();
        await page.waitForSelector(CAP_DOCK);
        // A critical limit has no notice time: three polls (15 s here), still exactly one entry.
        for(let index=0;index<3;index++){await nextPoll();assert.strictEqual(await page.locator(CAP_DOCK).count(),1,`one critical entry after poll ${index+1}`);}
        assert.strictEqual(fieldStatus.enabled,false);
        mockBoard.failFieldPost=LONG_DE;
        await page.locator(".field-diagnostics-card").getByRole("button",{name:"Start field diagnostics",exact:true}).click();
        await page.waitForFunction(text=>{const node=document.querySelector('#feedback-dock .feedback-item[data-key="action"] .feedback-text');return node&&node.textContent===text;},LONG_DE);
        mockBoard.failFieldPost=false;
        const pair=await page.evaluate(()=>{const items=[...document.querySelectorAll("#feedback-dock .feedback-item")].map(node=>{const r=node.getBoundingClientRect();return{key:node.dataset.key,kind:["critical","warn","running","ok","info"].find(name=>node.classList.contains(name)),x:r.x,y:r.y,width:r.width,height:r.height,shown:node.checkVisibility()};});
          return{items,scrollWidth:document.documentElement.scrollWidth,innerWidth};});
        assert.deepStrictEqual(pair.items.map(item=>[item.key,item.kind,item.shown]),[["action","critical",true],["capacity","critical",true]],"failure before the capacity message: "+JSON.stringify(pair));
        assert(!intersects(pair.items[0],pair.items[1]),"dock entries overlap "+JSON.stringify(pair.items));
        assert(pair.scrollWidth<=pair.innerWidth,"horizontal overflow at 320 px");
        await dismissAll();setCapacity(31);await nextPoll();
        // (5) the matrix.
        let primaryTotal=0;
        for(const lang of ["en","de"])for(const width of [320,360,390,480,1280])primaryTotal+=await capRepro(lang,{width,height:800});
        assert(primaryTotal>0,"the matrix must have focused at least one primary action");
        await setLanguage(page,"en");
      }finally{setCapacity(31);delete live.tracking_startup;await dismissAll().catch(()=>null);mockBoard.failFieldPost=false;}

      console.log("feedback: capacity #45 capture keeps its place");
      for(const [lang,size] of [["en",{width:360,height:800}],["de",{width:320,height:480}]]){
        const label=`${lang} ${size.width}x${size.height}`,vt=text=>lang==="de"?v2de[text]:text,dict=lang==="de"?deDict:en;
        const savedText=vt("Object point saved")+" · Valve 21c",savingText=dict["ui.capture_saving_asset"],undoLabel=dict["ui.undo_point"];
        const stripKeys=()=>page.evaluate(()=>[...document.querySelectorAll("#shell-capture .feedback-item,#feedback-dock .feedback-item")].map(node=>node.dataset.key+"."+["critical","warn","running","ok","info"].find(name=>node.classList.contains(name))));
        const waitKeys=async(expected,why)=>{await page.waitForFunction(expected=>JSON.stringify([...document.querySelectorAll("#shell-capture .feedback-item,#feedback-dock .feedback-item")].map(node=>node.dataset.key+"."+["critical","warn","running","ok","info"].find(name=>node.classList.contains(name))))===JSON.stringify(expected),expected,{timeout:8000})
          .catch(async()=>assert.fail(`${label}: ${why}: expected ${JSON.stringify(expected)} got ${JSON.stringify(await stripKeys())}`));};
        await setLanguage(page,lang);await page.setViewportSize(size);
        await resetCapture();
        setCapacity(4900);
        await nextPoll();
        await page.waitForSelector('#feedback-dock .feedback-item.critical[data-key="capacity"]');
        await hookError("Other failure");
        await waitKeys(["action.critical","capacity.critical"],"two critical entries, newest first");
        const saveObjectPoint=async()=>{
          mockBoard.actionAnswers.add_asset={delay:1500};
          await clickBar(vt("Object point"));await page.locator("dialog.asset-sheet").waitFor();
          await page.locator('dialog.asset-sheet input[name="name"]').fill("Valve 21c");
          await page.locator("dialog.asset-sheet").getByRole("button",{name:vt("Save point")}).click();
        };
        const limitText=vt("Only {count} points available").replace("{count}","100");
        const capacityPanelCritical=async()=>{
          const panel=page.locator("[data-field-capacity]");
          assert(await panel.evaluate(node=>node.classList.contains("critical")&&!node.querySelector(".capacity-message").hidden),label+": panel shows the critical limit");
          assert((await panel.textContent()).includes(limitText),label+": panel text "+(await panel.textContent()));
        };
        // Round 1: the saved point shows with Undo, then the entries return after the undo time.
        await saveObjectPoint();
        await waitKeys(["action.critical","capacity.critical","capture.running"],"saving comes first, two entries");
        assert.strictEqual((await captureItem()).text,savingText,label+": running text");
        await capacityPanelCritical();
        await waitCapture("ok",savedText);
        await page.waitForFunction(()=>!document.querySelector('[data-action="object-point"]').classList.contains("busy"),null,{timeout:8000});
        const saved=await page.evaluate(()=>{const item=document.querySelector('.capture-strip .feedback-item[data-key="capture"]'),first=document.querySelector(".capture-strip .feedback-item")===item,r=item.getBoundingClientRect(),
          nav=document.querySelector(".mobile-nav"),navTop=getComputedStyle(nav).display!=="none"?nav.getBoundingClientRect().top:innerHeight;
          return{first,top:r.top,bottom:r.bottom,innerHeight,navTop,undo:[...item.querySelectorAll("button")].filter(b=>!b.disabled).map(b=>__captureDOM.label(b))};});
        assert(saved.first&&saved.undo.includes(undoLabel),label+": saved result first with an active Undo "+JSON.stringify(saved));
        assert(saved.top>=0&&saved.bottom<=saved.innerHeight&&saved.bottom<=saved.navTop+0.5,label+": saved result fully visible "+JSON.stringify(saved));
        await page.waitForTimeout(6500);
        await waitKeys(["action.critical","capacity.critical"],"entries back after the undo time");
        // Round 2: Undo within the time sends one checked POST.
        clearPosts();
        await saveObjectPoint();
        await waitCapture("ok",savedText);
        await clickStrip(undoLabel);
        await waitPost("undo");
        await page.waitForTimeout(400);
        assert.strictEqual(posts().filter(action=>action==="undo").length,1,label+": exactly one undo POST");
        assert(lastPost("undo").expect&&lastPost("undo").expect.feature_id,label+": the undo carries the expected point "+JSON.stringify(lastPost("undo")));
        await capacityPanelCritical();
        // Counter-probe: a refusal of the capture comes before the failure.
        await page.waitForTimeout(500);
        mockBoard.actionAnswers.add_asset={status:400,body:{error:"invalid_tracking_request",message:"Changed text.",reasons:["gst_required"]}};
        await clickBar(vt("Object point"));await page.locator("dialog.asset-sheet").waitFor();
        await page.locator('dialog.asset-sheet input[name="name"]').fill("Valve 21c");
        await page.locator("dialog.asset-sheet").getByRole("button",{name:vt("Save point")}).click();
        await waitCapture("critical",vt("Measurement could not be completed."));
        const refusedKeys=await stripKeys();
        assert.strictEqual(refusedKeys[refusedKeys.length-1],"capture.critical",label+": the refusal comes first "+JSON.stringify(refusedKeys));
        assert.strictEqual(refusedKeys.length,3,label+": two entries "+JSON.stringify(refusedKeys));
        assert(refusedKeys.includes("action.critical"),label+": the failure keeps the second place "+JSON.stringify(refusedKeys));
        await clearStrip();
        setCapacity(31);await nextPoll();
      }
      await setLanguage(page,"en");
      await page.setViewportSize({width:360,height:800});
    }finally{
      mockBoard.captureState=null;mockBoard.actionAnswers={};mockBoard.liveAnswers=[];mockBoard.checkAnswers=[];mockBoard.failFieldPost=false;mockBoard.releaseLive();mockBoard.releasePolls();live.capacity=capSaved.capacity;
      live.current_fix=capSaved.fix;live.current_quality.accepted=capSaved.accepted;clearVerdict();live.active_project=capSaved.project;live.active_line=capSaved.line;
      if(capSaved.undo===undefined)delete live.undo_candidate;else live.undo_candidate=capSaved.undo;
      live.measurement_progress=capSaved.progress;tracking.projects=capSaved.projects;if(capSaved.startup===undefined)delete live.tracking_startup;else live.tracking_startup=capSaved.startup;
    }
    console.log("feedback: projects");
    // Restore and optimize (#21c Task 6): running, result and failure in the dock under the key "maintenance"; the pill stays live.
    await page.setViewportSize({width:360,height:800});
    await setLanguage(page,"en");
    const maintAnswers={restore:null,import:null,compact:null,calls:[]};
    // Answers one POST of the maintenance actions ({delay,status,body}); everything else falls through to the fixture.
    const maintRoute=async route=>{
      const url=new URL(route.request().url()),post=route.request().method()==="POST";
      const action=post&&url.pathname==="/api/tracking/import"?"import":post&&url.pathname==="/api/tracking"?route.request().postDataJSON().action:null;
      const answer=action&&maintAnswers[action];
      if(!answer)return route.fallback();
      maintAnswers[action]=null;maintAnswers.calls.push(action);
      if(answer.delay)await new Promise(resolve=>setTimeout(resolve,answer.delay));
      return route.fulfill({status:answer.status||200,contentType:"application/json",body:JSON.stringify(answer.body)});
    };
    await page.route("http://local.test/**",maintRoute);
    try{
      const waitMaint=(kind,text)=>page.waitForFunction(([kind,text])=>{const item=document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]');return Boolean(item)&&item.classList.contains(kind)&&__captureDOM.read(item).text===__captureDOM.expected(text);},[kind,text],{timeout:5000});
      const link=()=>page.evaluate(()=>document.querySelector("#live-state").dataset.link);
      const label=text=>page.evaluate(()=>localStorage["rtk-language"]).then(language=>language==="de"&&v2de[text]||text);
      const openManagement=async()=>{await go(page,"projects",".project-list");await page.evaluate(()=>{document.querySelector("details.data-management").open=true;});};
      const sheetButton=async name=>page.locator("dialog.action-sheet").getByRole("button",{name:await label(name),exact:true});
      const managementButton=async name=>page.locator("details.data-management").getByRole("button",{name:await label(name),exact:true});
      // The projects route polls every 5 s and the pill turns "delayed" after 3 s; start each action right after an answer, so "live" is a product statement.
      const freshPoll=async()=>{await page.waitForResponse(response=>response.url().endsWith("/api/ui/live")&&response.status()===200);await page.waitForTimeout(200);};
      const confirm=async name=>{const button=await sheetButton(name);await button.waitFor();await freshPoll();await button.click();};
      const startPicker=async()=>{const [chooser]=await Promise.all([page.waitForEvent("filechooser"),(await managementButton("Restore backup")).click()]);return chooser;};
      const pickBackup=async(file,afterFocus=false)=>{
        const chooser=await startPicker();
        if(afterFocus){
          await page.evaluate(()=>{
            let hidden=true;
            Object.defineProperty(document,"hidden",{configurable:true,get:()=>hidden});
            document.dispatchEvent(new Event("visibilitychange"));
            hidden=false;
            document.dispatchEvent(new Event("visibilitychange"));
            window.dispatchEvent(new Event("focus"));
            delete document.hidden;
          });
          await page.waitForTimeout(1700);
          assert(await chooser.element().evaluate(input=>input.isConnected),"the file input stays attached when the native picker hides the page");
        }
        await chooser.setFiles(file);
        await confirm("Restore backup");
      };
      const ndjson={name:"backup.ndjson",mimeType:"application/x-ndjson",buffer:Buffer.from(JSON.stringify({record:"header",kind:"survey_backup",schema_version:5,profiles:[]})+"\n")};
      const jsonBackup={name:"backup.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({kind:"survey_backup",schema_version:5,projects:[{id:"b1",name:"B1",lines:[],points:[]}]}))};

      // (1) NDJSON restore: running while the device works, then the summary and the legacy warning.
      await openManagement();
      const pickerNotice=page.locator('#feedback-dock .feedback-item[data-key="restore-file"]');
      const cancelled=await startPicker();
      await pickerNotice.getByRole("button",{name:"Cancel",exact:true}).click();
      await pickerNotice.waitFor({state:"detached"});
      assert.strictEqual(await cancelled.element().evaluate(input=>input.isConnected),false);
      assert.deepStrictEqual(maintAnswers.calls,[],"cancelling file selection sends nothing");
      maintAnswers.import={delay:1500,body:{projects:2,features:31,legacy_values_skipped:2}};
      await pickBackup(ndjson,true);
      await waitMaint("running","Restoring survey data …");
      assert.strictEqual(await link(),"live","the pill stays live while restoring");
      await waitMaint("ok","Survey backup restored: 2 projects, 31 points");
      assert.strictEqual(await link(),"live");
      await page.waitForSelector('#feedback-dock .feedback-item.warn[data-key="legacy"]');
      assert.deepStrictEqual(maintAnswers.calls,["import"]);
      await dismissAll();
      // (2) JSON restore: the project count and the sum of the project points.
      await openManagement();
      maintAnswers.restore={body:{projects:[{id:"b1",feature_count:20},{id:"b2",feature_count:11}],legacy_values_skipped:0}};
      await pickBackup(jsonBackup);
      await waitMaint("ok","Survey backup restored: 2 projects, 31 points");
      assert.strictEqual(await page.locator('#feedback-dock .feedback-item[data-key="legacy"]').count(),0,"no legacy warning without skipped values");
      assert.deepStrictEqual(maintAnswers.calls,["import","restore"]);
      await dismissAll();
      // (3) Failure: 400 invalid_backup, critical with the server text.
      await openManagement();
      maintAnswers.import={status:400,body:{error:"invalid_backup",message:"Backup upload is incomplete."}};
      await pickBackup(ndjson);
      await waitMaint("critical","Backup upload is incomplete.");
      assert.strictEqual(await link(),"live");
      assert.strictEqual(await page.locator('#feedback-dock .feedback-item[data-key="legacy"]').count(),0);
      await dismissAll();
      // (4) Optimize: running, then success that expires after 4 s.
      await openManagement();
      maintAnswers.compact={delay:1500,body:{ok:true}};
      await (await managementButton("Optimize storage")).click();
      await confirm("Optimize");
      await waitMaint("running","Optimizing recording storage …");
      assert.strictEqual(await link(),"live");
      await waitMaint("ok","Recording storage optimized");
      await page.waitForSelector(".project-list");
      await page.waitForTimeout(4500);
      await expired('#feedback-dock .feedback-item[data-key="maintenance"]',"the optimize success must expire after 4 s");
      // (5) Optimize failure: the server text, critical.
      await openManagement();
      maintAnswers.compact={status:400,body:{error:"invalid_tracking_request",message:"Wait for the current measurement to finish."}};
      await (await managementButton("Optimize storage")).click();
      await confirm("Optimize");
      await waitMaint("critical","Wait for the current measurement to finish.");
      assert.strictEqual(await link(),"live");
      await dismissAll();
      // (6) German texts of the running and result messages.
      await setLanguage(page,"de");
      await openManagement();
      maintAnswers.import={delay:1000,body:{projects:2,features:31,legacy_values_skipped:0}};
      await pickBackup(ndjson);
      await waitMaint("running",deDict["ui.restoring_survey"]);
      await waitMaint("ok",deDict["ui.restore_done"].replace("{projects}","2").replace("{points}","31"));
      await dismissAll();
    }finally{
      await page.unroute("http://local.test/**",maintRoute).catch(()=>null);
      await setLanguage(page,"en");
    }
    await testCorrectionsCause(page);
    await testWhyNot(page);
    await testJourney(page);
    assert.deepStrictEqual(errors,[]);
    await browser.close();console.log("feedback-browser=ok (dock, in-flow layout 320-1280 px EN/DE, lifecycle, capture strip U-07, cancel, undo, unknown outcome, focus, loss, widths, corrections cause #30, why-not sheet, connected journey)");return;
  }
  if(process.argv.includes("--field-diagnostics-only")){
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    const i18nAll=require(root + "/i18n.js"),de=i18nAll.v2de,deDict=i18nAll.dictionaries.de,enDict=i18nAll.dictionaries.en;
    await page.evaluate(()=>localStorage.setItem("rtk-language","de"));
    await page.reload();
    await go(page,"device/diagnostics/field",".field-diagnostics-card");
    // #120 D: one toggle; the field log and delete live in the "⋯" menu (kit buttons, disabled with their reason).
    const card=page.locator(".field-diagnostics-card"),download=card.getByRole("button",{name:new RegExp("^"+de["Download field log"])});
    const openMenu=async()=>{const more=card.getByRole("button",{name:new RegExp("^("+deDict["diag.more"]+"|"+enDict["diag.more"]+")$")});if(await more.getAttribute("aria-expanded")!=="true")await more.click();};
    const recorderDownloads=[];page.on("download",file=>recorderDownloads.push(file));
    for(const width of [320,360,390,1280]){
      await page.setViewportSize({width,height:900});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`diagnostics overflow ${width}`);
    }
    // #120 D (P3-2): the OPEN "⋯" menu at every width, 320 px included, with its longest disabled reason in EN and DE. A Start whose
    // answer and read-back are lost leaves the state unknown; both menu actions then carry that reason.
    const lostField=route=>route.abort("connectionreset");
    for(const lang of["en","de"]){
      const dict=lang==="de"?deDict:enDict,vt=text=>lang==="de"?de[text]:text,reason=dict["diag.recorder_unknown"];
      const candidates=[reason,dict["diag.live_unknown"],dict["diag.live_paused"],dict["diag.export_running"],dict["diag.no_recordings"],dict["kit.state.busy"],vt("Field diagnostics running"),vt("Field diagnostics stopped")];
      assert(candidates.every(text=>typeof text==="string"&&text.length>0),lang+": menu reason texts");
      assert.strictEqual(Math.max(...candidates.map(text=>text.length)),reason.length,lang+": the unknown state is the longest menu reason");
      await page.evaluate(value=>localStorage.setItem("rtk-language",value),lang);
      await page.setViewportSize({width:360,height:900});
      await page.reload();await page.waitForSelector(".field-diagnostics-card .inline-actions");
      await card.getByRole("button",{name:vt("Start field diagnostics"),exact:true}).waitFor();
      await page.route("http://local.test/api/field-diagnostics",lostField);
      try{
        await card.getByRole("button",{name:vt("Start field diagnostics"),exact:true}).click();
        await page.waitForFunction(text=>document.getElementById("field-diagnostics-state")?.textContent===text,reason);
        await openMenu();
        for(const width of [320,360,390,1280]){
          const label=`${lang} ${width}: open menu`;
          await page.setViewportSize({width,height:900});
          const menu=await page.evaluate(()=>{const node=document.getElementById("diag-field-menu"),more=document.querySelector('.field-diagnostics-card [aria-controls="diag-field-menu"]');
            const box=el=>{const r=el.getBoundingClientRect();return{left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};};
            return{hidden:node.hidden,expanded:more.getAttribute("aria-expanded"),more:box(more),menu:box(node),menuScroll:node.scrollWidth,menuClient:node.clientWidth,scrollWidth:document.documentElement.scrollWidth,innerWidth,
              buttons:[...node.querySelectorAll("button")].map(button=>{const reason=button.querySelector(".kit-reason");return{disabled:button.disabled,box:box(button),scroll:button.scrollWidth,client:button.clientWidth,
                reason:reason&&{text:reason.textContent,visible:reason.checkVisibility({opacityProperty:true,visibilityProperty:true}),box:box(reason),scroll:reason.scrollWidth,client:reason.clientWidth}};})};});
          const detail=JSON.stringify(menu);
          assert.strictEqual(menu.hidden,false,label+" shown");
          assert.strictEqual(menu.expanded,"true",label+" expanded");
          assert(menu.scrollWidth<=menu.innerWidth,label+": page overflow "+detail);
          assert(menu.menuScroll<=menu.menuClient+0.5&&menu.menu.left>=-0.5&&menu.menu.right<=menu.innerWidth+0.5,label+": menu overflow "+detail);
          assert(menu.more.width>=48&&menu.more.height>=48,label+": \u22ef target "+detail);
          assert.strictEqual(menu.buttons.length,2,label+": two actions");
          for(const button of menu.buttons){
            assert.strictEqual(button.disabled,true,label+": action disabled "+detail);
            assert(button.box.width>=48&&button.box.height>=48,label+": action target "+detail);
            assert(button.box.left>=-0.5&&button.box.right<=menu.innerWidth+0.5&&button.scroll<=button.client+0.5,label+": action overflow "+detail);
            assert(button.reason&&button.reason.text===reason&&button.reason.visible,label+": visible reason "+detail);
            assert(button.reason.box.width>0&&button.reason.box.height>0&&button.reason.scroll<=button.reason.client+0.5,label+": reason clipped "+detail);
            assert(button.reason.box.left>=button.box.left-0.5&&button.reason.box.right<=button.box.right+0.5&&button.reason.box.top>=button.box.top-0.5&&button.reason.box.bottom<=button.box.bottom+0.5,label+": reason inside its action "+detail);
          }
        }
      }finally{await page.unroute("http://local.test/api/field-diagnostics",lostField);}
    }
    await page.evaluate(()=>{localStorage.setItem("rtk-language","de");document.querySelectorAll("[data-feedback-dismiss]").forEach(node=>node.click());});
    await page.setViewportSize({width:360,height:900});
    await page.reload();await page.waitForSelector(".field-diagnostics-card .inline-actions");
    await card.getByRole("button",{name:"Felddiagnose starten",exact:true}).click();
    await page.waitForFunction(()=>document.querySelector("#live-state").title.includes("DIAG an"));
    await page.waitForFunction(([start,stop])=>{const buttons=[...document.querySelectorAll(".field-diagnostics-card button")];const find=name=>buttons.find(b=>b.textContent.includes(name));return !find(start)&&find(stop)&&find(stop).disabled===false;},[de["Start field diagnostics"],de["Stop field diagnostics"]]);
    assert.strictEqual(await card.locator("button.primary").count(),1,"one toggle");
    const removeButton=card.locator("button.danger");
    assert.strictEqual(await removeButton.locator(":scope > span:not(.kit-mark)").innerText(),deDict["ui.field_delete"],"delete label is translated independently of its disabled reason");
    assert(await removeButton.isDisabled(),"delete is disabled while diagnostics run or nothing is stored");
    const runningExports=requestLog.filter(row=>row.path==="/api/field-diagnostics/export").length;
    await openMenu();
    assert(await download.isDisabled(),"the field log is disabled while the recorder runs");
    assert.strictEqual(await download.locator(".kit-reason").innerText(),de["Field diagnostics running"],"its reason is the running state");
    await download.dispatchEvent("click");
    assert.strictEqual(requestLog.filter(row=>row.path==="/api/field-diagnostics/export").length,runningExports,"running recorder sends no export request");
    assert.deepStrictEqual(recorderDownloads,[],"running recorder creates no download");
    assert.strictEqual(await page.getByRole("dialog").count(),0,"running recorder opens no file confirmation");
    assert.strictEqual(new URL(page.url()).hash,"#device/diagnostics/field");
    assert.strictEqual(await page.locator(".feedback-item.warn").count(),0,"a reason, not a warning");
    await card.locator("select").selectOption("stationary");
    await card.getByRole("button",{name:"Markierung setzen",exact:true}).click();
    await page.waitForSelector(".feedback-item.ok");
    await page.locator(".feedback-item.ok .feedback-text",{hasText:de["Field marker saved"]}).waitFor();
    assert.deepStrictEqual(fieldMarkers,["stationary"]);
    mockBoard.failFieldPost=true;
    await card.getByRole("button",{name:"Markierung setzen",exact:true}).click();
    await page.waitForSelector(".feedback-item.critical");
    assert((await page.locator(".feedback-item.critical .feedback-text").first().innerText()).includes("storage busy"));
    mockBoard.failFieldPost=false;
    live.active_line={id:"test",name:"Route",state:"recording",recording_mode:"route",recording_sec:12};
    live.current_fix.qual=5;live.current_fix.fix_status_text="RTK_FLOAT";
    await page.reload();await page.waitForSelector(".field-diagnostics-card");
    await page.waitForFunction(()=>document.querySelector("#live-state b").textContent==="RTK FLOAT");
    assert(await page.locator("#live-state b").evaluate(node=>node.scrollWidth<=node.clientWidth));
    assert((await page.locator("#live-state").getAttribute("title")).includes("DIAG an"));
    fieldStatus.error="storage_reserve";
    // #120 A2: the field log is offered only with a fresh live state without a recording line (R-127); the line ends here.
    live.active_line=null;
    await page.reload();await page.waitForSelector(".field-diagnostics-card .critical");
    assert((await card.innerText()).includes("Speicherfehler"));
    fieldStatus.error=null;
    await card.getByRole("button",{name:"Felddiagnose stoppen",exact:true}).click();
    await page.waitForFunction(()=>!document.querySelector("#live-state").title.includes("DIAG an"));
    await page.waitForFunction(name=>{const button=[...document.querySelectorAll(".field-diagnostics-card button")].find(node=>node.textContent.includes(name));return Boolean(button)&&!button.disabled;},de["Download field log"]);
    // Delete recordings (#93): states, cancel, held POST, late poll, 409, 503 retry, DE/EN.
    const dialog=page.locator("dialog.action-sheet");
    const armRecordings=async()=>{fieldStatus.segments=3;fieldStatus.stored_bytes=393216;fieldStatus.error=null;await page.reload();await page.waitForSelector(".field-diagnostics-card");await page.locator(".field-diagnostics-card .inline-actions").first().waitFor();await openMenu();};
    const clearFeedback=async()=>{await page.evaluate(()=>document.querySelectorAll("[data-feedback-dismiss]").forEach(node=>node.click()));await page.waitForFunction(()=>!document.querySelector(".feedback-item"));};
    const openAndConfirm=async(button,label)=>{await button.click();await dialog.waitFor();await dialog.getByRole("button",{name:label,exact:true}).click();await dialog.waitFor({state:"detached"});};
    const buttonDisabled=async name=>card.locator("button").evaluateAll((buttons,label)=>buttons.find(node=>(node.querySelector(":scope > span:not(.kit-mark)")?.textContent||node.textContent)===label)?.disabled,name);
    const waitDisabled=(name,disabled)=>page.waitForFunction(([label,expected])=>{const button=[...document.querySelectorAll(".field-diagnostics-card button")].find(node=>(node.querySelector(":scope > span:not(.kit-mark)")?.textContent||node.textContent)===label);return Boolean(button)&&button.disabled===expected;},[name,disabled]);
    await clearFeedback();
    // 1. states
    assert.strictEqual(fieldStatus.segments,0);
    assert(await removeButton.isDisabled(),"no segments: delete is disabled");
    await armRecordings();
    assert(!(await removeButton.isDisabled()),"stored segments: delete is enabled");
    assert((await removeButton.getAttribute("class")).includes("danger"));
    // 2. cancel
    await removeButton.click();
    await dialog.waitFor();
    const askText=await dialog.innerText();
    assert(askText.includes("3")&&/0[,.]38/.test(askText)&&askText.includes(deDict["ui.field_delete_confirm"].split("{count}")[1].trim()),askText);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"delete dialog overflow");
    await dialog.getByRole("button",{name:deDict["action.cancel"],exact:true}).click();
    await dialog.waitFor({state:"detached"});
    assert.strictEqual(fieldDeleteBodies.length,0,"cancel must not send a request");
    // 3. held POST: controls locked, exactly one request
    const postHold=mockBoard.fieldDeleteHold=makeHold();
    await openAndConfirm(removeButton,deDict["ui.field_delete"]);
    await postHold.arrived;
    assert(await removeButton.isDisabled(),"delete is locked while the POST runs");
    assert(await buttonDisabled(de["Start field diagnostics"]),"start is locked while the POST runs");
    await removeButton.dispatchEvent("click");
    await page.waitForTimeout(300);
    assert.strictEqual(await dialog.count(),0,"a second click must not open another dialog");
    // The export would answer 409 while the deletion runs: the link is inert, no navigation, no request.
    const exportRequests=[];const onRequest=request=>{if(request.url().includes("/api/field-diagnostics/export"))exportRequests.push(request.url());};
    page.on("request",onRequest);
    const hashBefore=new URL(page.url()).hash;
    assert(await download.isDisabled(),"the field log is disabled while the POST runs");
    assert.strictEqual(await download.locator(".kit-reason").innerText(),deDict["kit.state.busy"],"its reason is the running action");
    await clearFeedback();
    await download.dispatchEvent("click");
    await page.waitForTimeout(300);
    page.off("request",onRequest);
    assert.deepStrictEqual(exportRequests,[],"no export request while the deletion runs");
    assert.strictEqual(new URL(page.url()).hash,hashBefore,"download click must not navigate");
    assert.strictEqual(await page.locator(".field-diagnostics-card").count(),1,"portal must still be shown");
    postHold.release();
    await page.locator(".feedback-item.ok .feedback-text",{hasText:deDict["ui.field_delete_done"].split("{size}")[0].trim()}).waitFor();
    assert(/0[,.]38/.test(await page.locator(".feedback-item.ok .feedback-text").first().innerText()));
    assert.strictEqual(fieldDeleteBodies.length,1);
    assert.deepStrictEqual(JSON.parse(fieldDeleteBodies[0]),{action:"delete"});
    await waitDisabled(deDict["ui.field_delete"],true);
    await clearFeedback();
    // 4. a late GET answer must not overwrite the delete result
    await armRecordings();
    const getHold=mockBoard.fieldGetHold=makeHold();
    await Promise.race([getHold.arrived,new Promise((_,reject)=>setTimeout(()=>reject(new Error("no poll within 3.5 s")),3500))]);
    await openAndConfirm(removeButton,deDict["ui.field_delete"]);
    await page.locator(".feedback-item.ok .feedback-text",{hasText:deDict["ui.field_delete_done"].split("{size}")[0].trim()}).waitFor();
    getHold.release();
    await page.waitForTimeout(300);
    assert(/0[,.]00 \/ 4 MB/.test(await card.innerText()),"late poll overwrote the delete result: "+await card.innerText());
    assert(await removeButton.isDisabled(),"late poll re-enabled delete");
    await page.waitForTimeout(3500);
    assert(/0[,.]00 \/ 4 MB/.test(await card.innerText())&&await removeButton.isDisabled(),"regular poll showed stale recordings");
    await clearFeedback();
    // 5. 409
    await armRecordings();mockBoard.fieldDeleteMode="busy";
    await openAndConfirm(removeButton,deDict["ui.field_delete"]);
    await page.locator(".feedback-item.critical .feedback-text",{hasText:de["Stop field diagnostics and wait for any download or deletion to finish."]}).waitFor();
    assert.strictEqual(fieldStatus.segments,3);
    await waitDisabled(deDict["ui.field_delete"],false);
    mockBoard.fieldDeleteMode=null;await clearFeedback();
    // 6. 503 -> GET -> retry
    await armRecordings();mockBoard.fieldDeleteMode="partial";
    const before=fieldDeleteBodies.length;
    await openAndConfirm(removeButton,deDict["ui.field_delete"]);
    await page.locator(".feedback-item.critical .feedback-text",{hasText:de["Some field diagnostics recordings could not be deleted."]}).waitFor();
    await page.waitForFunction(text=>document.querySelector(".field-diagnostics-card").innerText.includes(text),de["Field diagnostics: storage error"]);
    assert(/0[,.]13 \/ 4 MB/.test(await card.innerText()),await card.innerText());
    await waitDisabled(deDict["ui.field_delete"],false);
    mockBoard.fieldDeleteMode=null;await clearFeedback();
    await openAndConfirm(removeButton,deDict["ui.field_delete"]);
    await page.locator(".feedback-item.ok .feedback-text",{hasText:deDict["ui.field_delete_done"].split("{size}")[0].trim()}).waitFor();
    await waitDisabled(deDict["ui.field_delete"],true);
    assert(!(await card.innerText()).includes(de["Field diagnostics: storage error"]),"storage error must be gone");
    assert.strictEqual(fieldDeleteBodies.length,before+2);
    await clearFeedback();
    // 7. English at desktop width
    await page.evaluate(()=>localStorage.setItem("rtk-language","en"));
    await page.setViewportSize({width:1280,height:900});
    await armRecordings();
    const removeEn=card.locator("button.danger");
    assert.strictEqual(await removeEn.locator(":scope > span:not(.kit-mark)").innerText(),enDict["ui.field_delete"]);
    assert(!(await removeEn.isDisabled()));
    await removeEn.click();
    await dialog.waitFor();
    assert((await dialog.innerText()).includes("Download the field log first if you still need it."));
    await dialog.getByRole("button",{name:enDict["ui.field_delete"],exact:true}).click();
    await page.locator(".feedback-item.ok .feedback-text",{hasText:"MB freed"}).waitFor();
    assert.deepStrictEqual(errors,[]);
    await page.screenshot({path:process.env.RTK_DEVICE_SCREENSHOT||"/tmp/esp-rtk-device-ports-field-diagnostics.png",fullPage:true});
    await browser.close();console.log("field-diagnostics-browser=ok (start/stop/marker, CSRF, storage error, recording fix, delete (states, cancel, held POST, late poll, 409, 503 retry, DE/EN), 320/360/390/1280px)");return;
  }
  live.active_line = { id: "l2", name: "Cold start", state: "recording", recording_mode: "route",
    recording_sec: 0, vertex_count: 0, length_m: 0 };
  for (const [state,label] of [["loading","Loading survey storage"],["error","Survey storage unavailable"]]) {
    live.tracking_startup={state};
    await page.reload();
    // S1 fix wave A5: the storage startup is part of the pill's name and title; the visible line keeps fix and correction age.
    await page.waitForFunction(expected=>document.querySelector("#live-state").title.includes(expected),label);
    assert((await page.locator("#live-state").getAttribute("title")).includes("Live"));
    assert.strictEqual(await page.locator(".hero-state b").innerText(),label);
    assert.strictEqual(await page.locator(".field-actions button:visible").count(),0);
  }
  delete live.tracking_startup;
  live.active_line = { id: "l2", name: "Cold start", state: "recording", recording_mode: "route",
    recording_sec: 0, vertex_count: 0, length_m: 0 };
  for (const [reason, label] of [["waiting_clock", "Waiting for GNSS time"],
    ["waiting_position", "Waiting for usable position"], ["settling", "Stabilizing position 4/10 s"]]) {
    live.route_startup = { ready: false, reason, stable_sec: 4, required_sec: 10 };
    await page.reload();
    // #110: the visible pill keeps fix and correction age; the activity and the link word live in the title.
    await page.waitForFunction(expected => document.querySelector("#live-state").title.includes(expected), label);
    assert((await page.locator("#live-state").getAttribute("title")).includes("Live"));
    assert.strictEqual(await page.locator("#live-state b").innerText(), "GPS FIX");
    assert.strictEqual(await page.locator(".hero-state b").innerText(), label);
  }
  live.route_startup.ready = true;
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#live-state").title.includes("Recording"));
  live.active_line = null;
  delete live.route_startup;
  const initialLive = structuredClone(live);
  // Stale receiver position: grey, measuring locked, unlocked only by a larger fix_seq.
  {
    const savedFix = structuredClone(live.current_fix), savedAccepted = live.current_quality.accepted;
    let uptime = 500;
    const setFix = (stale, seq, ageMs, reboot) => {
      uptime = reboot ? 4 : uptime + 2;
      live.system = { boot_count: 0, uptime_sec: uptime };
      live.current_fix = Object.assign({}, savedFix, { qual: 4, fix_status_text: "RTK_FIXED", stale,
        fix_age_ms: ageMs, fix_seq: seq });
      live.current_quality.accepted = !stale;
    };
    const disabled = () => page.evaluate(() => ["start-line", "object-point"].map(action => {
      const button = document.querySelector('.field-actions [data-action="'+action+'"]');
      return button ? button.disabled : null;
    }));
    const heroStale = () => page.evaluate(() => document.querySelector(".readiness-hero").classList.contains("stale"));
    const nextPoll = async () => { await page.waitForResponse(response => response.url().endsWith("/api/ui/live")); await page.waitForTimeout(300); };
    setFix(false, 8, 120);
    await page.reload();
    await page.waitForFunction(() => [...document.querySelectorAll(".field-actions button")].some(node => node.dataset.action === "start-line" && !node.disabled));
    setFix(true, 9, 4200);
    await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("stale"));
    assert.deepStrictEqual(await disabled(), [true, true]);
    assert.strictEqual(await page.locator(".hero-state b").innerText(), "No current position");
    assert((await page.locator(".field-reason").innerText()).includes("4 s"));
    assert((await page.locator('.condition[data-gate="position"]').textContent()).includes("4 s"),"position condition retains the stale age");
    assert.strictEqual(await page.locator(".hero-state").getAttribute("data-state"),"stale","native position judgment signals stale values");
    assert.strictEqual(await page.locator("#live-state b").innerText(), "Position outdated");
    // R-58: a stale fix is held (neutral, with its age), never shown as current.
    assert.strictEqual(await page.locator("#live-state").getAttribute("class"), "live-state na");
    assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"), "held");
    assert((await page.locator('.condition[data-gate="position"]').textContent()).includes("4 s"));
    assert.strictEqual(await page.locator(".condition.fail").count(), 6);
    await go(page, "projects/p1", ".map-workspace");
    await page.waitForFunction(() => document.querySelector(".map-position").classList.contains("stale"));
    await go(page, "measure", ".readiness-hero");
    setFix(false, 9, 100);
    await nextPoll();
    assert.strictEqual(await heroStale(), true, "same fix_seq must stay stale");
    assert.deepStrictEqual(await disabled(), [true, true]);
    await go(page, "projects/p1", ".map-workspace");
    await nextPoll();
    assert.strictEqual(await page.locator(".map-workspace .map-position").evaluate(node => node.classList.contains("stale") || node.classList.contains("hidden")), true,
      "the map position must not read as live while the latch holds");
    await go(page, "measure", ".readiness-hero");
    setFix(false, 10, 100);
    await page.waitForFunction(() => !document.querySelector(".readiness-hero").classList.contains("stale"));
    assert.deepStrictEqual(await disabled(), [false, false]);
    // Open measurement dialogs follow the freshness while they are open.
    for (const [opener, dialogSelector, submitName] of [["Object point", "dialog.asset-sheet", "Save point"],
        ["Start line", "dialog.action-sheet", "Start recording"]]) {
      await page.locator('.field-actions [data-action="'+(opener==="Object point"?"object-point":"start-line")+'"]').click();
      const submit = page.locator(dialogSelector).getByRole("button", { name: submitName });
      await submit.waitFor();
      if (opener === "Start line") await page.locator(dialogSelector + ' input[name="name"]').fill("Line A");
      assert.strictEqual(await submit.isDisabled(), false);
      setFix(true, 11, 4200);
      await page.waitForFunction(selector => document.querySelector(selector + " .fix-guard") && !document.querySelector(selector + " .fix-guard").hidden, dialogSelector);
      assert.strictEqual(await submit.isDisabled(), true, opener + " submit must lock on a stale position");
      assert((await page.locator(dialogSelector + " .fix-guard").innerText()).includes("4 s"));
      setFix(false, 12, 100);
      await page.waitForFunction(selector => document.querySelector(selector + " .fix-guard").hidden, dialogSelector);
      assert.strictEqual(await submit.isDisabled(), false);
      await page.keyboard.press("Escape");
      await page.waitForFunction(selector => !document.querySelector(selector), dialogSelector);
    }
    setFix(true, 10000, 5000);
    await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("stale"));
    // A delayed response with a lower fix_seq (and a slightly older uptime) must not unlock.
    setFix(false, 3, 100);
    live.system.uptime_sec = uptime - 1;
    await nextPoll();
    assert.strictEqual(await heroStale(), true, "a reordered lower fix_seq must stay stale");
    assert.deepStrictEqual(await disabled(), [true, true]);
    // A reboot (uptime drops) restarts fix_seq and unlocks.
    setFix(false, 3, 100, true);
    await page.waitForFunction(() => !document.querySelector(".readiness-hero").classList.contains("stale"));
    assert.deepStrictEqual(await disabled(), [false, false]);
    // Data age and connection loss (#21b): measured from the last answer the page really received.
    {
      const { en, de } = require(root + "/i18n.js").dictionaries;
      const lostStart = /^No status data\. No status data from the device for 1\d s$/;
      const startLineEnabled = () => page.waitForFunction(() => [...document.querySelectorAll(".field-actions button")].some(node => node.dataset.action === "start-line" && !node.disabled));
      const okLive = response => response.url().endsWith("/api/ui/live") && response.ok();
      const heroHas = (name, timeout) => page.waitForFunction(value => document.querySelector(".readiness-hero").classList.contains(value), name, { timeout });
      const setTabHidden = hidden => page.evaluate(value => {
        if (value) Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
        else delete document.hidden;
        document.dispatchEvent(new Event("visibilitychange"));
      }, hidden);
      const freshness = page.locator(".field-age");
      // #112 B1: a running receiver (a new fix_seq per answer); a pinned one would close the hero after 3 s (R-89 Q-C).
      mockBoard.epochTicks = true;
      try {
        setFix(false, 20, 100);
        await page.reload();
        await page.waitForSelector(".readiness-hero");
        await startLineEnabled();
        // 1. Fresh data: ready hero with the age line.
        assert(await page.locator(".readiness-hero").evaluate(node => node.classList.contains("ready")), "hero must be ready");
        await freshness.waitFor({ state: "visible" });
        assert(/^● Updated [0-2] s ago$/.test(await freshness.innerText()), "fresh age line: " + await freshness.innerText());
        await settleAnnouncements();
        // 2. Hanging answers for 12 s (issue acceptance).
        await page.waitForResponse(okLive);
        blockLive();
        const served = mockBoard.lastLiveServedAt;
        await page.waitForFunction(() => document.querySelector(".field-age")?.textContent.startsWith("◐ "));
        let since = Date.now() - served;
        assert(since >= 2850 && since <= 4500, `age marking ${since} ms after the last answer`);
        // #112 B1 (R-89 Q-C): from 3 s without a new fix epoch only the hero leaves "ready"; the buttons stay as the device says.
        await page.waitForFunction(text => !document.querySelector(".readiness-hero").classList.contains("ready") && document.querySelector(".hero-state b").textContent === text, en["ui.fix_stale_short"], { timeout: 2000 });
        assert.strictEqual(await page.locator(".field-actions button", { hasText: "Start line" }).isDisabled(), false);
        assert((await freshness.innerText()).startsWith("◐ "), "delayed symbol: " + await freshness.innerText());
        await heroHas("stale-critical", 14000);
        since = Date.now() - served;
        assert(since >= 9850 && since <= 11500, `stale-critical ${since} ms after the last answer`);
        await page.waitForTimeout(Math.max(0, served + 12000 - Date.now()));
        const lostClasses = await page.locator(".readiness-hero").evaluate(node => node.className);
        assert(!/\b(ready|blocked|stale)\b/.test(lostClasses.replace("stale-critical", "")), "lost hero classes: " + lostClasses);
        assert(/^No status data from the device for 1\d s$/.test(await page.locator(".field-reason").innerText()));
        assert.strictEqual(await page.locator(".hero-state b").innerText(),en["measure.no_data"]);
        const lockedActions = await page.locator(".field-actions button").evaluateAll(nodes => nodes.map(node => node.disabled));
        assert(lockedActions.length >= 2 && lockedActions.every(Boolean), "every action is locked: " + JSON.stringify(lockedActions));
        // #112 B1: every locked button names the loss (no footnote).
        assert.deepStrictEqual([...new Set(await page.locator(".field-actions button .kit-reason:not([hidden])").allInnerTexts())], [en["measure.locked"].replace("{reason}", en["ui.link_lost"])]);
        assert.strictEqual(await freshness.isVisible(), true, "the last-update timestamp remains visible while data is lost");
        const lastUpdateTexts=await page.evaluate(([template,at])=>[-1000,0,1000].map(offset=>template.replace("{time}",RtkI18n.formatTime(new Date(at+offset)))),[en["measure.last_time"],served]);
        assert(lastUpdateTexts.includes(await freshness.innerText()),"last update is the last received answer, within one clock-display second: "+await freshness.innerText());
        const frozenLastUpdate=await freshness.innerText();await page.waitForTimeout(1100);
        assert.strictEqual(await freshness.innerText(),frozenLastUpdate,"lost updates retain the received timestamp rather than inventing a new reception");
        assert.deepStrictEqual(await page.locator(".conditions .condition>.kit-mark").evaluateAll(nodes=>nodes.map(node=>node.dataset.state)),Array(6).fill("stale"),"all six native condition cues show stale data");
        assert.deepStrictEqual(await page.locator(".conditions .condition-detail").evaluateAll((nodes,prefix)=>nodes.map(node=>node.textContent.startsWith(prefix)),en["format.held"].split("{age}")[0]),Array(6).fill(true),"all six condition values explicitly say held with their age");
        assert((await page.locator("#live-state").getAttribute("class")).endsWith("error"));
        assert.strictEqual((await announcedAll())[0], en["ui.fix_stale_short"] + ". ", "the local fix expiry is announced before the loss");
        let said = await announced();
        assert.strictEqual(said.length, 1, "one loss announcement: " + JSON.stringify(said));
        assert(lostStart.test(said[0]), said[0]);
        // 3. Recovery within one ticker second: the device answers with its next fix epoch (R-58: a repeated epoch stays held).
        setFix(false, 21, 100);
        mockBoard.releaseLive();
        await page.waitForResponse(okLive);
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"), null, { timeout: 1000 });
        await startLineEnabled();
        assert(/^● Updated [01] s ago$/.test(await freshness.innerText()), "recovered age line: " + await freshness.innerText());
        assert.strictEqual(await page.locator('.conditions .condition>.kit-mark[data-state="stale"]').count(),0,"all condition cues recover from stale");
        assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"), "live");
        await page.waitForTimeout(1500);
        said = await announced();
        assert.strictEqual(said.length, 2, "loss and recovery announced once each: " + JSON.stringify(said));
        assert(said[1].startsWith("Ready to measure. "), said[1]);
        // 4. Repeated poll errors below 10 s never lock anything and never announce.
        await watchHeroCritical();
        mockBoard.failLive = true;
        await page.waitForTimeout(6000);
        // R-63: below the lost threshold the pill holds its values (age shown); disconnected only from 10 s without a frame.
        assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"), "held");
        assert((await page.locator("#live-state").getAttribute("title")).includes("Delayed"));
        assert(await page.evaluate(() => Boolean(document.querySelector(".field-age")?.textContent.startsWith("◐ "))), "age line is marked during the poll errors");
        assert.strictEqual(await page.locator(".field-actions button", { hasText: "Start line" }).isDisabled(), false);
        mockBoard.failLive = false;
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready") && !document.querySelector(".field-age")?.textContent.startsWith("◐ "));
        assert.strictEqual(await page.evaluate(() => window.__heroCritical), 0, "poll errors under 10 s must never grey the hero");
        assert.strictEqual((await announced()).length, 2);
        // 5. Returning to the tab from ready after minutes: no announcement.
        await setTabHidden(true);
        await shiftClock(60000);
        await setTabHidden(false);
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"), null, { timeout: 3000 });
        await page.waitForTimeout(4000);
        assert.strictEqual((await announced()).length, 2, "tab return from ready is silent");
        // 6. Drain the sole pre-block response before jumping the page clock. A response
        // already serialized by the fixture may otherwise arrive after +12 s and correctly
        // reset connection-arrival age, leaving less than the original 10 s ticker window.
        const lastBeforeLoss=holdNext(path=>path==="/api/ui/live");
        await lastBeforeLoss.arrived;
        blockLive();
        const lastDelivery=page.waitForResponse(okLive);
        lastBeforeLoss.release();
        await (await lastDelivery).finished();
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        await shiftClock(12000);
        await heroHas("stale-critical", 10000);
        await page.waitForTimeout(300);
        said = await announced();
        assert.strictEqual(said.length, 3, "third announcement is the loss: " + JSON.stringify(said));
        assert(lostStart.test(said[2]), said[2]);
        await setTabHidden(true);
        mockBoard.releaseLive();
        await shiftClock(60000);
        await setTabHidden(false);
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"), null, { timeout: 3000 });
        await page.waitForTimeout(4500);
        assert.strictEqual((await announced()).length, 3, "tab return after a loss is silent");
        // 7. Navigation without a new answer: neither a restored nor a repeated loss announcement.
        blockLive();
        await shiftClock(11000);
        await heroHas("stale-critical", 10000);
        await page.waitForTimeout(300);
        said = await announced();
        assert.strictEqual(said.length, 4, "fourth announcement is the loss: " + JSON.stringify(said));
        assert(lostStart.test(said[3]), said[3]);
        // The device pages count the loss from 13 s (5 s poll); start beyond it so the first tick there is deterministic.
        await shiftClock(3000);
        await page.evaluate(() => { location.hash = "device"; });
        await page.waitForTimeout(2500);
        assert.strictEqual((await announced()).length, 4, "no announcement on the device page");
        await page.evaluate(() => { location.hash = "status"; });
        await page.waitForTimeout(2500);
        assert.strictEqual((await announced()).length, 4, "no announcement after navigating back");
        mockBoard.releaseLive();
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"));
        await page.waitForTimeout(1500);
        said = await announced();
        assert.strictEqual(said.length, 5, "recovery is announced once: " + JSON.stringify(said));
        assert(said[4].startsWith("Ready to measure. "), said[4]);
        // 8. German without new data: title and reason follow the language, seconds keep counting.
        blockLive();
        await shiftClock(12000);
        await heroHas("stale-critical", 10000);
        await page.evaluate(() => RtkI18n.setLanguage("de"));
        await page.waitForFunction(prefix => document.querySelector(".field-reason").textContent.startsWith(prefix), de["ui.live_lost_title"].split("{seconds}")[0], { timeout: 2000 });
        assert.deepStrictEqual([...new Set(await page.locator(".field-actions button .kit-reason:not([hidden])").allInnerTexts())], [de["measure.locked"].replace("{reason}", de["ui.link_lost"])]);
        mockBoard.releaseLive();
        await page.evaluate(() => RtkI18n.setLanguage("en"));
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"));
        // 9. A device that never answers: lost state without values after 10 s.
        blockLive();
        await page.reload();
        await page.waitForSelector(".readiness-hero");
        await page.waitForTimeout(1500);
        await recordAnnouncements();
        await shiftClock(11000);
        await heroHas("stale-critical", 10000);
        assert.strictEqual(await page.locator(".hero-state b").innerText(), en["measure.no_data"]);
        assert.strictEqual(await page.locator(".field-reason").innerText(), en["ui.live_never_title"]);
        assert.deepStrictEqual(await page.locator(".readiness-hero .kit-metric b").allInnerTexts(), ["—", "—", "—"]);
        assert.strictEqual(await freshness.innerText(),en["ui.why_no_data"],"no invented age without data");
        assert(!(await page.locator("#live-state b").innerText()).includes("FIX"), "the pill must not invent a fix");
        await page.waitForTimeout(1500);
        said = await announced();
        assert.strictEqual(said.length, 1, "one announcement for the silent device: " + JSON.stringify(said));
        assert(said[0].startsWith(en["measure.no_data"])&&said[0].includes(en["ui.live_never_title"]), said[0]);
        mockBoard.releaseLive();
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"));
        assert.deepStrictEqual(await page.locator(".readiness-hero .kit-metric b").allInnerTexts(),["0.200","0.300","—"],"received horizontal/vertical values return; missing correction age stays unknown");
        assert.strictEqual(await page.locator(".readiness-hero .kit-metric").nth(2).locator(".kit-mark").getAttribute("data-state"),"na","unknown correction age is never presented as measured");
        await page.reload();
        await page.waitForSelector(".readiness-hero");
        await startLineEnabled();
        // 10. Unchanged states do not create live regions again (Wi-Fi error, running measurement from another session).
        const savedNetwork = structuredClone(live.network), savedProgress = live.measurement_progress;
        try {
          live.network = Object.assign({}, live.network, { last_wifi_error: "connection_lost" });
          live.measurement_progress = { active: true, mode: "fixed", elapsed_sec: 8, collected: 2, total: 5 };
          await page.evaluate(() => { document.querySelector(".status-diagnostics").open = true; });
          await page.waitForSelector(".measurement-resume");
          await page.waitForTimeout(2500);
          await recordLiveRegions();
          await page.waitForTimeout(6500);
          assert.deepStrictEqual(await page.evaluate(() => window.__liveRegionEvents), [], "unchanged data must not recreate live regions");
          assert.strictEqual(await page.locator(".measurement-resume").getAttribute("role"), null);
        } finally {
          live.network = savedNetwork;
          if (savedProgress === undefined) delete live.measurement_progress; else live.measurement_progress = savedProgress;
          await page.reload();
          await page.waitForSelector(".readiness-hero");
        }
        // 11. Task 4: open measuring dialogs lock with the loss, send nothing and keep their input (360 px EN, project active, no line, gate open).
        const lockedAfter = (dialog, name) => page.waitForFunction(([selector, label]) => [...document.querySelectorAll(selector + " button")].some(node => node.textContent === label && node.disabled), [dialog, name], { timeout: 1500 });
        const unlockedAfter = (dialog, name) => page.waitForFunction(([selector, label]) => [...document.querySelectorAll(selector + " button")].some(node => node.textContent === label && !node.disabled), [dialog, name], { timeout: 4000 });
        const closeDialog = async selector => { await page.locator(selector).getByRole("button", { name: "Cancel", exact: true }).click(); await page.waitForFunction(value => !document.querySelector(value), selector); };
        await startLineEnabled();
        const lineDialog = "dialog.action-sheet", lineSubmit = page.locator(lineDialog).getByRole("button", { name: "Start recording" }), lineName = page.locator(lineDialog + ' input[name="name"]');
        const openLineDialog = async () => { await page.locator(".field-actions button", { hasText: "Start line" }).first().click(); await lineSubmit.waitFor(); await lineName.fill("Dialog line 21b"); assert.strictEqual(await lineSubmit.isDisabled(), false, "line dialog starts submittable"); };
        // 11a. Line dialog open at the loss; Enter on the disabled submit sends nothing; fresh data release it with the name kept.
        const postsBefore = mockBoard.trackingPosts;
        await openLineDialog();
        blockLive();
        try {
          await shiftClock(11000);
          await lockedAfter(lineDialog, "Start recording");
          assert.strictEqual(await page.locator(lineDialog + " .fix-guard").isVisible(), true, "guard visible");
          assert.strictEqual(await page.locator(lineDialog + " .fix-guard").innerText(), en["ui.live_lost_action"]);
          await lineName.press("Enter");
          await page.waitForTimeout(300);
          assert.strictEqual(await page.locator(lineDialog).count(), 1, "dialog stays open");
          assert.strictEqual(mockBoard.trackingPosts, postsBefore, "nothing is sent while the data is lost");
        } finally { mockBoard.releaseLive(); }
        await unlockedAfter(lineDialog, "Start recording");
        assert.strictEqual(await page.locator(lineDialog + " .fix-guard").isHidden(), true, "guard hidden again");
        assert.strictEqual(await lineName.inputValue(), "Dialog line 21b", "input survives the lock");
        await closeDialog(lineDialog);
        // 11b. The check right before submitting: shift the clock and submit in one synchronous step, so no ticker second can run in between.
        await openLineDialog();
        blockLive();
        try {
          const enabledAtSubmit = await page.evaluate(() => {
            const dialog = document.querySelector("dialog.action-sheet"), button = [...dialog.querySelectorAll("button")].find(node => node.textContent === "Start recording"), before = !button.disabled;
            window.__rtkClockShift += 11000;
            dialog.querySelector("form").requestSubmit();
            return before;
          });
          assert.strictEqual(enabledAtSubmit, true, "the submit was still enabled when it was triggered");
          await page.waitForTimeout(100);
          assert.strictEqual(mockBoard.trackingPosts, postsBefore, "the pre-submit check blocks the request");
          assert.strictEqual(await page.locator(lineDialog).count(), 1, "dialog stays open after the blocked submit");
          await lockedAfter(lineDialog, "Start recording");
        } finally { mockBoard.releaseLive(); }
        await unlockedAfter(lineDialog, "Start recording");
        await closeDialog(lineDialog);
        // 11c. Object point dialog.
        const assetDialog = "dialog.asset-sheet", saveButton = page.locator(assetDialog).getByRole("button", { name: "Save point" }), valve = page.locator(assetDialog+' [role="radio"]').filter({has:page.locator("span").filter({hasText:/^Valve$/})});
        await page.locator('.field-actions [data-action="object-point"]').click();
        await saveButton.waitFor();
        await page.locator(assetDialog + ' input[name="name"]').fill("Valve 21b");
        await valve.click();
        assert.strictEqual(await valve.getAttribute("aria-checked"), "true");
        blockLive();
        try {
          await shiftClock(11000);
          await lockedAfter(assetDialog, "Save point");
          assert.strictEqual(await page.locator(assetDialog + " .fix-guard").innerText(), en["ui.live_lost_action"]);
          await page.evaluate(() => document.querySelector("dialog.asset-sheet form").requestSubmit());
          await page.waitForTimeout(300);
          assert.strictEqual(mockBoard.trackingPosts, postsBefore, "object point sends nothing while the data is lost");
          assert.strictEqual(await page.locator(assetDialog).count(), 1);
        } finally { mockBoard.releaseLive(); }
        await unlockedAfter(assetDialog, "Save point");
        assert.strictEqual(await page.locator(assetDialog + ' input[name="name"]').inputValue(), "Valve 21b");
        assert.strictEqual(await valve.getAttribute("aria-checked"), "true", "the chosen type survives the lock");
        await closeDialog(assetDialog);
        // 11d. A mutation with the real partial shape renews metadata but neither the data age nor the lock.
        const savedRevision = live.revision;
        mockBoard.partialMutations = true;
        // Undo needs a concrete candidate (#21c); the poll before the loss carries it.
        live.undo_candidate = { kind: "asset", feature_id: "a1", line_id: null, label: "Valve 1", index: null, record_order: 1, request_id: null, inventory_epoch: "a1b2c3d4" };
        try {
          await page.waitForResponse(okLive);
          blockLive();
          const served = mockBoard.lastLiveServedAt;
          await shiftClock(Math.max(0, 8500 - (Date.now() - served)));
          await page.waitForFunction(() => /^\u25d0 Updated [89] s ago$/.test((document.querySelector(".field-age") || {}).textContent || ""), null, { timeout: 1500 });
          const revisionBefore = live.revision;
          // #112 B3: Undo sits beside the last point (no bar button, no question; the device checks the identity).
          const mutationAnswer = page.waitForResponse(response => response.url().endsWith("/api/tracking") && response.request().method() === "POST");
          await page.locator("[data-field-last] button[data-feedback-write]").click();
          await mutationAnswer;
          assert.notStrictEqual(live.revision, revisionBefore, "the mock answered the mutation with a new revision");
          await page.waitForTimeout(500);
          const afterMutation = await freshness.innerText();
          assert(/^\u25d0 Updated (8|9|10) s ago$/.test(afterMutation), "the mutation must not reset the age: " + afterMutation);
          await shiftClock(3000);
          await heroHas("stale-critical", 1500);
          assert.strictEqual(await page.locator(".field-actions button", { hasText: "Start line" }).first().isDisabled(), true, "lock stays after a mutation");
        } finally { mockBoard.partialMutations = false; mockBoard.releaseLive(); live.revision = savedRevision; if (savedRevision === undefined) delete live.revision; delete live.undo_candidate; }
        await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("ready"));
      } finally {
        mockBoard.epochTicks = false;
        mockBoard.failLive = false;
        mockBoard.releaseLive();
        await page.evaluate(() => { delete document.hidden; }).catch(() => {});
      }
    }
    live.current_fix = savedFix;
    live.current_quality.accepted = savedAccepted;
    delete live.system;
    await page.reload();
    await page.waitForSelector(".readiness-hero");
  }
  // A softened gate shows its entries in the conditions header; a response without deviations clears it.
  {
    const badge = page.locator(".conditions .gate-softened");
    assert.strictEqual(await badge.isVisible(), false, "no badge while the gate is at its defaults");
    setGateDeviations(softenedGate);
    await page.waitForFunction(() => !document.querySelector(".conditions .gate-softened").hidden);
    assert.strictEqual(await badge.locator(".gate-entry").count(), 4);
    const badgeText = (await badge.innerText()).replace("GATE SOFTENED", "Gate softened");
    for (const entry of ["Gate softened", "required_fix DGPS > RTK_FIXED", "max_hdop 2 > 1.5", "quality_window_samples 3 < 5"])
      assert(badgeText.includes(entry), `hero badge misses ${entry}: ${badgeText}`);
    setGateDeviations([]);
    await page.waitForFunction(() => document.querySelector(".conditions .gate-softened").hidden);
    // A fix whose GST is still pending shows the accuracy the device held its verdict on,
    // in the checklist rows and in the hero metric tiles.
    const nextPoll = async () => { await page.waitForResponse(response => response.url().endsWith("/api/ui/live")); await page.waitForTimeout(300); };
    const heroSigmas = () => page.locator(".readiness-hero .metric-grid .kit-metric b").evaluateAll(nodes => nodes.slice(0, 2).map(node => node.textContent));
    const savedFix = structuredClone(live.current_fix);
    live.current_fix.receiver_accuracy = { horizontal_sigma_m: 0.31, altitude_sigma_m: 0.47 };
    await page.waitForFunction(() => document.querySelector(".condition-list").innerText.includes("H 0.310 m"));
    live.current_fix = Object.assign({}, savedFix, { receiver_accuracy: undefined, pending_gst: true,
      utc:"120001.00",previous_receiver_accuracy: { utc:"120000.00",age_ms:100,horizontal_sigma_m: 0.29, altitude_sigma_m: 0.43 } });
    await page.waitForFunction(() => document.querySelector(".condition-list").innerText.includes("H 0.290 m"));
    await nextPoll();
    const pendingText = await page.locator(".condition-list").textContent();
    assert(pendingText.includes("H 0.290 m") && pendingText.includes("V 0.430 m"), `pending GST lost the held accuracy rows: ${pendingText}`);
    assert.deepStrictEqual(await heroSigmas(), ["0.290", "0.430"], "hero tiles must show the held accuracy");
    live.current_fix = Object.assign({}, savedFix, { receiver_accuracy: undefined,
      held_receiver_accuracy: { horizontal_sigma_m: 0.29, altitude_sigma_m: 0.43 } });
    await page.waitForFunction(() => !document.querySelector(".condition-list").innerText.includes("H 0.290 m"));
    // #112 B1: the hero tiles follow the hold register (D12): without a current accuracy they keep the last one grey
    // with its age, never as current.
    const bare = await page.locator(".readiness-hero .metric-grid .kit-metric").evaluateAll(nodes => nodes.slice(0, 2).map(node => [node.querySelector(".kit-mark").dataset.state, Boolean((node.querySelector(".kit-metric-note") || {}).textContent)]));
    assert.deepStrictEqual(bare, [["stale", true], ["stale", true]], "a bare fix that is not pending shows no current accuracy");
    live.current_fix = savedFix;
    await nextPoll();
    // Correction link: the corrections row follows GGA field 13, the link row follows the
    // decoded RTCM epoch, and a 60 s old epoch stream with fresh bytes is red on the link only.
    const savedRtcm = structuredClone(live.rtcm);
    const corrections = page.locator('.condition[data-gate="corrections"]');
    const linkLine = corrections.locator('.condition-diagnostic');
    const heroClass = () => page.locator(".readiness-hero").getAttribute("class");
    const savedAccepted = live.current_quality.accepted;
    live.current_fix = Object.assign({}, savedFix, { qual: 4, fix_status_text: "RTK_FIXED", correction_age_sec: 1.2 });
    live.rtcm = Object.assign({}, savedRtcm, { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 7, stale: false });
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("Link latency 7.0 s \u00b7 arrival 0.2 s"));
    const heroBefore = await heroClass();
    assert.strictEqual(await linkLine.locator(".kit-mark").getAttribute("data-state"), "warn", "7 s epoch age must warn");
    assert.strictEqual(await linkLine.locator(".kit-mark svg").getAttribute("aria-label"), "Warning");
    assert((await corrections.textContent()).includes("corrections 1.2 s old"));
    assert.strictEqual(await corrections.getAttribute("class"), "condition pass");
    assert.strictEqual((await page.locator(".readiness-hero .kit-metric b").nth(2).innerText()), "1.2", "hero tile shows GGA field 13");
    assert((await page.locator(".status-detail-rows").textContent()).includes("Link latency"));
    live.rtcm = Object.assign({}, savedRtcm, { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 15, stale: true });
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("Link latency 15.0 s"));
    assert.strictEqual(await linkLine.locator(".kit-mark").getAttribute("data-state"), "fail", "15 s epoch age must be red");
    assert.strictEqual(await linkLine.locator(".kit-mark svg").getAttribute("aria-label"), "Failed");
    live.rtcm = Object.assign({}, savedRtcm, { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 60, stale: true });
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("Link latency 60.0 s"));
    assert.strictEqual(await linkLine.locator(".kit-mark").getAttribute("data-state"), "fail");
    // The diagnostic never changes the gate: the row stays green and the hero keeps its state.
    assert.strictEqual(await corrections.getAttribute("class"), "condition pass", "corrections row follows the server verdict, not the epoch age");
    assert.strictEqual(await heroClass(), heroBefore, "a red link diagnostic must not move the hero");
    try {
      live.current_fix = Object.assign({}, savedFix, { qual: 4, fix_status_text: "RTK_FIXED", correction_age_sec: 6.5 });
      live.current_quality.accepted = false;
      setVerdict(["corrections_too_old"]);
      await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("corrections 6.5 s old"));
      assert((await corrections.getAttribute("class")).endsWith("fail"));
    } finally {
      clearVerdict();
      live.current_quality.accepted = savedAccepted;
    }
    live.current_fix = Object.assign({}, savedFix, { qual: 4, fix_status_text: "RTK_FIXED", correction_age_sec: 1.2 });
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("corrections 1.2 s old"));
    status.stats.ntrip_substate = "stale";
    mockBoard.rtcmOverride = { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 60, stale: true };
    await go(page, "device/diagnostics/rtcm", ".diag-rtcm-state");
    assert.strictEqual(await page.locator(".diag-rtcm-state b").innerText(), "Corrections stale: epochs 60.0 s old");
    assert.strictEqual(await page.locator(".diag-rtcm-state .kit-mark").getAttribute("data-state"), "stale");
    const rtcmText = await page.locator(".diag-rtcm-figures").innerText();
    assert(rtcmText.includes("Arrival age") && rtcmText.includes("Epoch age") && /60\.0 s\s+GPS/.test(rtcmText), rtcmText);
    status.stats.ntrip_substate = null;      // disconnected: the device cleared the substate
    mockBoard.rtcmOverride = { arrival_age_sec: 9, last_msg_age_sec: 9, epoch_age_sec: 69, stale: true };
    await go(page, "device", ".device-overview");
    await go(page, "device/diagnostics/rtcm", ".diag-rtcm-state");
    assert.strictEqual(await page.locator(".diag-rtcm-state b").innerText(), "Corrections stale: epochs 69.0 s old", "the RTCM producer flag remains authoritative after the NTRIP substate clears");
    mockBoard.rtcmOverride = { arrival_age_sec: 9, last_msg_age_sec: 9, epoch_age_sec: 69, stale: false };
    await go(page, "device", ".device-overview");
    await go(page, "device/diagnostics/rtcm", ".diag-rtcm-state");
    assert.strictEqual(await page.locator(".diag-rtcm-state b").innerText(), "Stream interrupted", "old byte arrival without an epoch-stale verdict is interrupted");
    mockBoard.rtcmOverride = {};
    await go(page, "device", ".device-overview");
    await go(page, "device/diagnostics/rtcm", ".diag-rtcm-state");
    assert.strictEqual(await page.locator(".diag-rtcm-state b").innerText(), "Stream is flowing");
    mockBoard.rtcmOverride = { arrival_age_sec: 9, last_msg_age_sec: 9, epoch_age_sec: null, stale: false };
    await go(page, "device", ".device-overview");
    await go(page, "device/diagnostics/rtcm", ".diag-rtcm-state");
    assert.strictEqual(await page.locator(".diag-rtcm-state b").innerText(), "Stream interrupted");
    mockBoard.rtcmOverride = {};
    await go(page, "measure", ".readiness-hero");
    await page.evaluate(() => RtkI18n.setLanguage("de"));
    live.rtcm = Object.assign({}, savedRtcm, { arrival_age_sec: 0.4, last_msg_age_sec: 0.4, epoch_age_sec: 7, stale: false });
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("Link-Latenz 7,0 s \u00b7 Ankunft 0,4 s"));
    assert((await page.locator(".condition-list").textContent()).includes("Korrekturen 1,2 s alt"));
    await page.evaluate(() => RtkI18n.setLanguage("en"));
    live.rtcm = savedRtcm;
    await page.waitForFunction(() => document.querySelector(".condition-list").textContent.includes("Link latency 1.1 s"));
    live.current_fix = savedFix;
    await nextPoll();
  }
  live.active_line = { id: "l2", name: "Field route with a long name", state: "recording",
    recording_sec: 125, vertex_count: 12, length_m: 5 };
  for (const width of [320, 360, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [qual, label] of [[4, "RTK FIXED"], [5, "RTK FLOAT"], [2, "DGPS"], [1, "GPS FIX"], [0, "NO FIX"]]) {
      live.current_fix.qual = qual;
      live.current_fix.correction_age_sec = 1.2;  // a known age (R-58: an unknown one is neutral, covered by test_ui_shell)
      live.current_quality.accepted = qual === 4;
      await page.reload();
      await page.waitForFunction(expected => document.querySelector("#live-state b").textContent === expected, label);
      const badge = page.locator("#live-state");
      assert((await badge.getAttribute("title")).includes("02:05"), "#110: the recording time lives in the pill title");
      assert((await badge.getAttribute("aria-label")).includes(label));
      // The gate never colours the pill; the fix quality does (S1 fix wave A4): fixed ok, float warn, DGPS/single/none bad.
      assert.strictEqual(await badge.getAttribute("class"), "live-state " + ({ 4: "ok", 5: "warn" }[qual] || "bad"));
      assert.strictEqual(await badge.getAttribute("data-link"), "live");
      // #149: a recording line shows the dictionary's REC mark in the live pill instead of the dot.
      assert.strictEqual(await badge.locator("span").first().innerText(), await page.evaluate(() => RtkI18n.t("shell.pill_rec")));
      assert(await badge.locator("b").evaluate(node => node.scrollWidth <= node.clientWidth), `${label} clips at ${width}px`);
      // Fix detail remains explicit while the native judgment conveys readiness separately.
      assert((await page.locator('.condition[data-gate="fix"] .condition-detail').textContent()).includes(label));
      assert.strictEqual(await page.locator(".hero-state").getAttribute("data-state"),qual===4?"ok":"critical");
      assert.strictEqual(await page.locator(".hero-activity").isVisible(),true);
      assert((await page.locator(".hero-activity").innerText()).includes("12 line points"));
      assert((await page.locator(".hero-activity").innerText()).includes("5.0 m"));
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
  }
  delete live.current_fix.correction_age_sec;
  live.current_fix.qual = 5;
  live.active_line.state = "paused";
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#live-state").title.includes("Recording paused"));
  assert((await page.locator("#live-state").getAttribute("title")).includes("Live"));
  assert.strictEqual(await page.locator("#live-state b").innerText(), "RTK FLOAT");
  live.measurement_progress = { active: true, elapsed_sec: 42, collected: 2, total: 5 };
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#live-state").title.includes("Measuring"));
  assert.strictEqual(await page.locator("#live-state b").innerText(), "RTK FLOAT");
  for (let outage = 0; outage < 3; outage++) {
    mockBoard.failLive = true;
    await page.evaluate(() => dispatchEvent(new Event("offline")));
    // #110: the label reads "disconnected"; the cause (offline) stays in the title.
    await page.waitForFunction(() => document.querySelector("#live-state b").textContent === "disconnected" && document.querySelector("#live-state").title.includes("Offline"));
    assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"), "error");
    assert.strictEqual(await page.locator("#live-state span").first().innerText(), "\u25cb");
    assert(!(await page.locator("#live-state").getAttribute("aria-label")).includes("RTK FLOAT"));
    assert(!(await page.locator("#live-state").getAttribute("title")).includes("Measuring"));
    mockBoard.failLive = false;
    await page.evaluate(() => dispatchEvent(new Event("online")));
    await page.waitForFunction(() => document.querySelector("#live-state b").textContent === "RTK FLOAT");
    assert.strictEqual(await page.locator("#live-state").getAttribute("data-link"), "live");
  }
  // The announcer is the only live region for state changes; the pill is not one.
  assert.strictEqual(await page.locator("#rtk-announcer").count(), 1);
  assert.strictEqual(await page.locator("#rtk-announcer").innerText(), "");
  assert.strictEqual(await page.locator("#live-state").getAttribute("aria-live"), null);
  live.active_line.state = "recording";
  live.current_fix.qual = 4;
  live.current_quality.accepted = true;
  live.measurement_progress.active = false;
  await page.reload();
  await page.getByRole("button", { name: "Add line point", exact: true }).click();
  await page.waitForSelector(".measurement-sheet[open]");
  live.current_fix.qual = 1;
  live.current_quality.accepted = false;
  live.measurement_progress = { active: true, mode: "fixed", phase:"collecting", elapsed_sec: 8, limit_sec:20, collected: 2, total: 5, rejected_samples:0 };
  await page.waitForFunction(() => document.querySelector("dialog.measuring-sheet .measuring-time").textContent.includes("12 s left"));
  assert.strictEqual(await page.locator("#live-state b").innerText(),"RTK FIXED","unscoped progress GET does not adopt the changed receiver fix");
  mockBoard.failProgress = true;
  await page.waitForFunction(() => document.querySelector("dialog.measuring-sheet .measuring-note").textContent.includes("Progress unavailable"));
  mockBoard.failProgress = false;
  await page.waitForFunction(() => document.querySelector("dialog.measuring-sheet .measuring-note").hidden);
  // The inherited canonical transport pauses adoption during an owned command. Local progress must not conceal its real age.
  await page.evaluate(() => { window.__rtkClockShift += 11000; });
  await page.waitForFunction(() => document.querySelector(".readiness-hero").classList.contains("stale-critical"), null, { timeout: 3000 });
  await page.waitForTimeout(800);
  assert(await page.locator(".readiness-hero").evaluate(node=>node.classList.contains("stale-critical")),"successful progress report never renews global freshness");
  assert(await page.locator("dialog.measuring-sheet .measuring-note").evaluate(node=>node.hidden),"a successful device-progress read is available even when the separate receiver snapshot ages");
  live.current_fix.qual = 5;
  live.measurement_progress.active = false;
  assert(mockBoard.finishMeasurement, "measurement request must be in flight");
  mockBoard.finishMeasurement();
  await page.waitForSelector(".measurement-sheet", { state: "detached" });
  await page.waitForFunction(() => document.querySelector("#live-state b").textContent === "RTK FLOAT");
  await page.waitForFunction(() => !document.querySelector(".readiness-hero").classList.contains("stale-critical"));
  await page.setViewportSize({ width: 360, height: 900 });
  await page.evaluate(() => { localStorage.setItem("rtk-language", "de"); });
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#live-state b").textContent === "RTK FLOAT");
  assert((await page.locator("#live-state").getAttribute("title")).includes(require(root + "/i18n.js").v2de["Recording"]));
  assert(await page.locator("#live-state b").evaluate(node => node.scrollWidth <= node.clientWidth));
  // Native judgment uses the active critical background and contrasting hero text roles.
  assert.strictEqual(await page.locator(".readiness-hero .hero-state").getAttribute("data-state"),"critical");
  assert.strictEqual(await page.locator(".readiness-hero .hero-state>.kit-mark").getAttribute("data-state"),"fail");
  assert(await page.locator(".readiness-hero .hero-state").evaluate(node => {const probe=document.createElement("i");probe.style.color="var(--hero-tile-text)";probe.style.backgroundColor="var(--hero-state-critical)";node.append(probe);const actual=getComputedStyle(node),expected=getComputedStyle(probe),matches=actual.color===expected.color&&actual.backgroundColor===expected.backgroundColor;probe.remove();return matches;}));
  await page.screenshot({ path: "/tmp/esp-rtk-recording-fix.png" });
  await testStorageReserve(page);
  if (process.argv.includes("--status-only")) {
    await browser.close();
    console.log("app-status-acceptance=ok (fix transitions, pause, measurement progress, three reconnects, 320/360/1280px)");
    return;
  }
  Object.assign(live, initialLive);
  await page.evaluate(() => { localStorage.setItem("rtk-language", "en"); });
  await page.setViewportSize({ width: 360, height: 900 });
  await page.reload();
  await page.waitForFunction(() => document.querySelector("#live-state b").textContent === "GPS FIX");
  assert.strictEqual(await page.locator("#view-back").isVisible(), false);
  assert.strictEqual(await page.locator('#mobile-nav [data-route="measure"]').getAttribute("aria-current"), "page");
  assert.strictEqual(
    await page.locator("[data-field-capacity] .context-row b").textContent(),
    "0.6 / 1.0 MiB",
  );
  assert(await page.locator('.field-actions [data-action="object-point"]').isDisabled());
  await go(page, "projects", ".project-list");
  assert(!(await page.locator(".project-list").innerText()).includes("1970"));
  assert.strictEqual(await page.locator(".active-project:visible").count(),1,"one active project mark");
  assert.strictEqual(await page.locator(".active-project:visible").textContent(),require(root+"/i18n.js").dictionaries.en["projects.active"]);
  await go(page, "projects/p1", ".map-workspace");
  assert.strictEqual(
    await page.locator(".survey-map").evaluate(node => node.namespaceURI),
    "http://www.w3.org/2000/svg",
  );
  assert((await page.locator(".map-line").evaluate(node => node.getBBox().width)) > 0);
  assert.strictEqual(await page.locator(".map-point").count(), 2);
  const northBefore = await page.locator(".map-north").boundingBox();
  const scaleBefore = await page.locator(".map-label").textContent();
  await page.getByRole("button", { name: "Zoom out", exact: true }).click();
  assert((await page.locator(".map-world").getAttribute("style")).includes("scale(0.5)"));
  assert.strictEqual(await page.locator(".survey-map").getAttribute("style"), null);
  assert.deepStrictEqual(await page.locator(".map-north").boundingBox(), northBefore);
  assert.notStrictEqual(await page.locator(".map-label").textContent(), scaleBefore);
  assert.strictEqual(await page.locator(".map-layers .btn").count(), 3);
  assert(await page.locator(".map-point").first().isVisible());
  assert((await page.locator(".map-point").first().boundingBox()).width >= 7);
  await page.getByRole("button", { name: "Fit project" }).click();
  // #24-UI Task 9, #117 unit 3: the tool row is four buttons; layer state and zoom survive a visit to the library.
  await assertMapMenu(page, "app map menu");
  const layersOff = () => page.locator(".map-menu .map-layers .btn[aria-pressed='false']").allTextContents();
  assert.strictEqual(await page.locator(".map-menu").evaluate(node => node.open), false, "menu starts folded");
  assert.deepStrictEqual(await layersOff(), []);
  await page.locator(".map-menu > summary").click();
  await page.locator(".map-layers .btn", { hasText: "Points" }).click();
  assert.deepStrictEqual(await layersOff(), ["Points"], "one layer off");
  await page.locator(".map-menu > summary").click();
  await page.locator(".map-tools > .btn", { hasText: "+" }).click();
  assert.strictEqual((await mapTransform(page)).scale, 1.5);
  await go(page, "projects", ".project-list");
  await go(page, "projects/p1", ".map-workspace");
  await page.waitForSelector(".map-tools");
  assert.strictEqual((await mapTransform(page)).scale, 1.5, "zoom kept");
  assert.deepStrictEqual(await layersOff(), ["Points"], "layers kept");
  assert.strictEqual(await page.locator(".map-menu").evaluate(node => node.open), false, "folded menu stays folded");
  await page.locator(".map-menu > summary").click();
  await go(page, "projects", ".project-list");
  await go(page, "projects/p1", ".map-workspace");
  await page.waitForSelector(".map-tools");
  assert.strictEqual(await page.locator(".map-menu").evaluate(node => node.open), true, "open menu stays open");
  assert.deepStrictEqual(await layersOff(), ["Points"]);
  await page.locator(".map-layers .btn", { hasText: "Points" }).click();
  assert.deepStrictEqual(await layersOff(), []);
  await page.locator(".map-menu > summary").click();
  await page.getByRole("button", { name: "Fit project" }).click();
  assert.strictEqual((await mapTransform(page)).scale, 1);
  assert.strictEqual(await page.locator('#mobile-nav [data-route="projects"]').getAttribute("aria-current"), "page");
  assert.strictEqual(await page.locator('#mobile-nav [data-route="projects"]').getAttribute("aria-current"), "page");
  await page.locator('[data-project-tab="lines"]').click();await page.locator(".line-row").click();
  await page.locator("dialog.project-line-sheet[open] details.kit-disclosure > summary").click();
  await page.waitForSelector("dialog.project-line-sheet[open] .vertex-row");
  await page.getByRole("button", { name: "Load more line points" }).click();
  await page.waitForFunction(
    () => document.querySelectorAll(".vertex-row").length === 2,
  );
  const lineDetail = await page.locator("dialog.project-line-sheet[open]").innerText();
  assert(lineDetail.includes("One line point recorded before V15.9 is quantised"), `line detail misses the legacy notice: ${lineDetail}`);
  assert.strictEqual(await page.locator(".vertex-row .precision-badge").count(), 1, "only the legacy vertex row carries the badge");
  // Line detail: the UTC text verbatim per vertex, the compact marker only on the unsynchronised one, never the raw seconds.
  const timeEn = require(root + "/i18n.js").dictionaries.en, timeDe = require(root + "/i18n.js").dictionaries.de;
  const vertexTimes = await page.locator(".vertex-row .vertex-time").allInnerTexts();
  assert(vertexTimes[0].includes(timeEn["ui.recorded_utc"] + ": 2026-08-26T11:09:24Z") && !vertexTimes[0].includes(timeEn["ui.clock_unsynced_short"]), `synced vertex time: ${vertexTimes[0]}`);
  assert(vertexTimes[1].includes(timeEn["ui.recorded_utc"] + ": 2000-01-01T00:00:12Z") && vertexTimes[1].includes(timeEn["ui.clock_unsynced_short"]), `unsynced vertex time: ${vertexTimes[1]}`);
  assert.strictEqual(await page.locator(".vertex-row .clock-badge").count(), 1);
  assert.strictEqual(await page.locator(".vertex-row .clock-badge").getAttribute("title"), timeEn["ui.clock_unsynced"]);
  assert(!(await page.locator("dialog.project-line-sheet[open]").innerText()).includes("841057764"), "raw seconds must not be shown");
  await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-line-sheet",{state:"detached"});
  await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").first().click();
  const pointDetail = await page.locator(".point-detail").innerText();
  for (const value of ["North side", "QUALITY ACCEPTED", "Horizontal 1σ", "0.012 m",
    "Vertical 1σ", "0.024 m", "RTK FIXED", "18", "0.70", "0.8 s", "5", "4.2 s", "0054", "NMEA_GST"])
    assert(pointDetail.includes(value), `object-point detail misses ${value}: ${pointDetail}`);
  assert(pointDetail.includes("50.00000000 / 8.00000000 · 100.000 m"), `exact point lacks e8 coordinates: ${pointDetail}`);
  assert(!pointDetail.includes("Legacy point"), "an exact point must not carry the legacy badge");
  assert(pointDetail.includes("Gate profile") && pointDetail.includes("1a2b3c4d") &&
    pointDetail.includes("RTK FIXED · ≥10 sat · HDOP ≤1.5 · age ≤5 s · H ≤0.05 m · V ≤0.10 m · spread ≤0.05 m · window 5"),
    `point detail misses the gate profile with its limits: ${pointDetail}`);
  for (const value of ["Height (MSL, phase centre)", "100.000 m", "Ellipsoid height", "147.100 m", "Geoid separation", "47.100 m",
    "Antenna height above the ground point", "1.800 m", "Ground height (MSL)", "98.200 m"])
    assert(pointDetail.includes(value), `height chain misses ${value}: ${pointDetail}`);
  assert(!pointDetail.includes("no ground height") && !pointDetail.includes("configured as 0"), "an exact point with an antenna height has no hint");
  // Time base: synchronised point shows the UTC text verbatim and no warning; the raw seconds never appear.
  assert(pointDetail.includes(timeEn["ui.recorded_utc"]) && pointDetail.includes("2026-08-26T11:09:24Z"), `UTC time missing: ${pointDetail}`);
  assert.strictEqual(await page.locator(".point-detail .recorded-row b").innerText(), "2026-08-26T11:09:24Z");
  assert.strictEqual(await page.locator('.point-detail [data-notice="clock-unsynced"]').count(), 0);
  assert(!pointDetail.includes("841057764"), "raw seconds must not be shown");
  await page.locator('[data-project-tab="points"]').click();await page.locator(".point-row").nth(1).click();
  const legacyDetail = await page.locator(".point-detail").innerText();
  assert(legacyDetail.includes("50.0005000 / 8.0005000 · 100.500 m"), `legacy point lacks degree text: ${legacyDetail}`);
  assert(legacyDetail.toLowerCase().includes("legacy point: position grid about 0.4 m"), `legacy badge missing: ${legacyDetail}`);
  assert(legacyDetail.includes("Gate profile") && legacyDetail.includes("deadbeef") && !legacyDetail.includes("sat"),
    `a profile missing from the table must show its id without limits: ${legacyDetail}`);
  assert(legacyDetail.includes("No antenna height was recorded with this point (older firmware); no ground height."),
    `a point without antenna height shows the missing hint: ${legacyDetail}`);
  assert.strictEqual(await page.locator(".point-detail .data-row", { hasText: "Ground height (MSL)" }).locator("b").innerText(), "\u2014");
  assert.strictEqual(await page.locator(".point-detail .data-row", { hasText: "Ellipsoid height" }).locator("b").innerText(), "\u2014");
  assert(!legacyDetail.includes(timeEn["ui.recorded_utc"]) && await page.locator(".point-detail .recorded-row").count() === 0, "a point without time fields shows no time row");
  // A point added through the map delta renders the same chain.
  assert.strictEqual(await page.locator(".map-point").count(), 2);
  mockBoard.mapRevision = 2;
  live.revision = 2;
  await page.waitForFunction(() => document.querySelectorAll(".map-point").length === 3, null, { timeout: 8000 });
  await page.locator('.map-point[aria-label$=": Valve 3"]').dispatchEvent("click");
  const deltaDetail = await page.locator(".point-detail").innerText();
  for (const value of ["Via delta", "120.000 m", "167.100 m", "47.100 m", "1.800 m", "118.200 m"])
    assert(deltaDetail.includes(value), `delta point detail misses ${value}: ${deltaDetail}`);
  // An unsynchronised point shows its (year 2000) UTC text plus the warning, not the raw seconds.
  assert.strictEqual(await page.locator(".point-detail .recorded-row b").innerText(), "2000-01-01T00:00:12Z");
  assert.strictEqual(await page.locator('.point-detail [data-notice="clock-unsynced"]').innerText(), timeEn["ui.clock_unsynced"]);
  // German labels (a full reload returns the delta point with the full map).
  await page.evaluate(() => RtkI18n.setLanguage("de"));
  await page.reload();
  await page.waitForSelector(".map-point");
  await page.locator(".map-point").nth(2).dispatchEvent("click");
  assert((await page.locator(".point-detail .recorded-row").innerText()).includes(timeDe["ui.recorded_utc"]));
  assert.strictEqual(await page.locator(".point-detail .recorded-row b").innerText(), "2000-01-01T00:00:12Z");
  assert.strictEqual(await page.locator('.point-detail [data-notice="clock-unsynced"]').innerText(), timeDe["ui.clock_unsynced"]);
  await page.locator(".map-point").nth(0).dispatchEvent("click");
  assert.strictEqual(await page.locator('.point-detail [data-notice="clock-unsynced"]').count(), 0);
  await page.evaluate(() => RtkI18n.setLanguage("en"));
  await page.reload();
  await page.waitForSelector(".map-point");
  mockBoard.mapRevision = 1;
  live.revision = 1;
  await go(page, "projects/p2", ".map-workspace");
  assert(await page.locator(".map-empty").isVisible());
  assert(await page.getByRole("button", { name: "Activate for measurement" }).isVisible());
  await go(page, "device", ".device-overview");
  // #118: one page with five sections; the status section links the log.
  await page.waitForSelector('.device-page[data-ready="true"]');
  assert.deepStrictEqual(await page.locator(".device-page > section[data-section]").evaluateAll(nodes => nodes.map(node => node.dataset.section)),
    ["status", "connections", "access", "display", "maintenance"]);
  assert.strictEqual(await page.locator('[data-section="status"] a[href="/#device/diagnostics"]').count(),1);
  assert.deepStrictEqual(await page.locator("#app-main button", { hasText: "Restart device" }).evaluateAll(nodes => nodes.map(node => node.closest("[data-section]").dataset.section)), ["maintenance"], "restarting lives in the maintenance section");
  const maintenanceEn = require(root + "/i18n.js").dictionaries.en;
  // #120: Diagnostics is one page with three tabs (the console inside the field diagnostics); Maintenance carries backup and restart.
  await go(page, "device/diagnostics", ".diagnostics-summary");
  assert.deepStrictEqual(await page.locator("[role=tab]").evaluateAll(tabs => tabs.map(tab => tab.firstElementChild.textContent)), ["Log", "RTCM", "Field diagnostics"]);
  assert.strictEqual(await page.locator(".diag-nav").count(), 0);
  assert.strictEqual(await page.locator('a[href="/#device/access"], a[href="/#device/access"]').count(), 0, "no label link on Diagnostics");
  await go(page, "device/maintenance", ".maintenance-layout");
  assert.deepStrictEqual(await page.locator(".maintenance-layout [data-card]").evaluateAll(cards => cards.map(card => card.getAttribute("data-card"))), ["config-backup", "restart"]);
  assert.deepStrictEqual(await page.locator('[data-backup-section]').evaluateAll(nodes=>nodes.map(node=>[node.dataset.backupSection,node.innerText])),[
    ["connections",maintenanceEn["maint.connections"]],["credentials",maintenanceEn["maint.credentials"]],
    ["measurement",maintenanceEn["ui.rules_title"]+" · "+maintenanceEn["ui.method_title"]],
    ["field_setup",["ui.route_field_setup","ui.antenna_height_short","ui.frame_short","ui.reference_frame_epoch"].map(key=>maintenanceEn[key]).join(" · ")],
    ["stakeout",maintenanceEn["maint.stakeout"]]],"the backup names every actual section including measurement rules");
  assert.strictEqual(await page.locator('[data-card="config-backup"] .inline-actions >button:first-child').count(), 1);
  assert.deepStrictEqual(await page.locator('[data-card="restart"] .btn').allInnerTexts(), ["Restart device"]);
  // Old links open the right tab: the log, and the console once open inside the field diagnostics; no restart, no links.
  await go(page, "device/diagnostics/log", ".log-console");
  assert.strictEqual(await page.evaluate(() => location.hash), "#device/diagnostics/log");
  await go(page, "device/diagnostics/console", ".module-console");
  assert.strictEqual(await page.evaluate(() => location.hash), "#device/diagnostics/console");
  assert.match(await page.locator("[role=tab][aria-selected=true]").innerText(), /^Field diagnostics/);
  assert((await page.locator(".diag-console").innerText()).includes("Only valid $PQTM and $PAIR commands with a checksum are accepted."),"the console explains the accepted command format");
  assert.strictEqual(await page.locator("#app-main button", { hasText: "Restart device" }).count(), 0, "the console has no restart button");
  assert.strictEqual(await page.locator('.diag-recorder a').count(), 0, "the console has no cross links");
  await go(page, "device/diagnostics/field", ".field-diagnostics-card");
  assert.strictEqual(await page.locator(".module-console").count(), 0, "the console is closed by default");
  await go(page, "device/diagnostics", ".diagnostic-facts");
  await page.locator(".diagnostic-facts > summary").click();
  assert((await page.locator(".diagnostic-facts").innerText()).includes("HARD"));
  assert((await page.locator("#live-state").innerText()).includes("GPS FIX"));
  assert((await page.locator("#live-state").getAttribute("title")).includes("H 0.200 m"), "#110: accuracy in the pill title");
  // The header pill names the link latency (epoch age, falling back to the arrival age) above 5 s; this fixture's gate is
  // blocked (GPS FIX), so the blocked word follows the link word (#21d).
  await go(page, "device/diagnostics", ".diagnostics-summary");
  const pillRtcm = live.rtcm;
  live.rtcm = Object.assign({}, pillRtcm, { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 9 });
  await page.waitForFunction(() => document.querySelector("#live-state").title.includes("Link latency 9.0 s"));
  { const pillTitle = (await page.locator("#live-state").getAttribute("title")); assert(["Live", "measurement blocked", "Link latency 9.0 s"].every(part => pillTitle.includes(part)), pillTitle); }
  const liveLabelBox = await page.locator("#live-state > span:last-child").boundingBox();
  assert(liveLabelBox && liveLabelBox.width > 60, "global receiver label must not collapse to the dot width");
  live.rtcm = pillRtcm;
  await page.waitForFunction(() => !document.querySelector("#live-state").title.includes("Link latency"));
  // Every rejected sign-in counts: BLE 1 + TCP total 2 (the key-only subset tcp_auth_failures is 1).
  // The connected clients card of Connections → Device access is the visible place.
  await go(page, "device/access", '.device-page[data-ready="true"]');await openAccessDetails(page, "[data-group='access'] .kit-card");
  const connectedClients = await page.locator(".data-row", { hasText: "BLE / TCP authentication failures" }).innerText();
  assert(/1 \/ 2/.test(connectedClients), connectedClients);
  // A transient /status failure on the overview is retried by the router (the display page itself needs no device request).
  mockBoard.failNextStatus = true;
  await go(page, "device", ".device-overview");
  assert.strictEqual(mockBoard.failNextStatus, false, "the overview asked for /status once and was refused");
  await go(page, "device/display", ".settings-layout");
  assert.strictEqual(await page.locator('[data-card="language"] [role="radio"]').filter({hasText:"English"}).getAttribute("aria-checked"), "true");
  // #24-UI: method, measurement rules and field setup moved to Measure → Field setup.
  assert.strictEqual(await page.locator('.settings-layout :is([data-card="method"], [data-card="measurement"], [data-card="gate"], [data-card="field-setup"])').count(), 0);
  await go(page, "measure/setup", ".field-setup-layout");
  assert.strictEqual(await page.locator(".measurement-choice button").count(), 4);
  assert.strictEqual(await page.locator('[data-card="gate"] .kit-badge').innerText(), "·\n0 deviations");
  await invokeFieldRules(page,"editMeasurementGate");
  await page.waitForSelector("dialog[open]");
  await page.locator('input[name="max_hdop"]').fill("2.0");
  const gatePut = page.waitForRequest(request => request.url().endsWith("/api/measurement-gate") && request.method() === "PUT");
  await page.getByRole("button", { name: "Save acceptance rules" }).click();
  const gatePayload = (await gatePut).postDataJSON();
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  assert.strictEqual(gatePayload.max_hdop, 2);
  // The save response carries the deviation list: the settings card shows the badge with it.
  await page.waitForFunction(() => { const node = document.querySelector('[data-card="gate"] .kit-badge'); return node && node.textContent.includes("1 deviation"); });
  assert.strictEqual(await page.locator('[data-card="gate"] .kit-badge').innerText(), "!\n1 deviation");
  assert((await page.locator('[data-card="gate"] .kit-badge').getAttribute("title")).includes("max_hdop 2 > 1.5"));
  setGateDeviations(softenedGate);
  await page.reload();
  await page.waitForSelector(".field-setup-layout");
  assert.strictEqual(await page.locator('[data-card="gate"] .kit-badge').innerText(), "!\n4 deviations");
  assert((await page.locator('[data-card="gate"] .kit-badge').getAttribute("title")).includes("required_fix DGPS > RTK_FIXED"));
  await invokeFieldRules(page,"resetMeasurementGate");
  await page.getByRole("button", { name: "Restore defaults" }).last().click();
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  await page.waitForFunction(() => { const node = document.querySelector('[data-card="gate"] .kit-badge'); return node && node.textContent.includes("0 deviations"); });
  assert.strictEqual(await page.locator('[data-card="gate"] .kit-badge').innerText(), "·\n0 deviations");
  // The field setup page addresses its cards by stable selectors; each kicker lands on its own card.
  const kickerOf = card => page.locator(`[data-card="${card}"] .kit-section-label`).innerText();
  const setupEn = require(root + "/i18n.js").dictionaries.en;
  assert.strictEqual(await kickerOf("method"), setupEn["ui.method_title"].toUpperCase());
  assert.strictEqual(await kickerOf("gate"), setupEn["ui.rules_title"].toUpperCase());
  assert.strictEqual(await kickerOf("field-setup"), "FIELD SETUP");
  assert.strictEqual(await page.locator('[data-card="gate"] a').count(), 0);
  assert.strictEqual(await page.locator('[data-card="gate"] [data-action="edit-rules"]').count(), 1);
  assert.strictEqual(await page.locator('[data-card="method"] .measurement-gate-actions').count(), 0);
  assert.strictEqual(await page.locator('[data-card="field-setup"] .measurement-gate-actions').count(), 0);
  assert.strictEqual(await page.locator('[data-card="field-setup"] input[name="antenna_height_m"]').inputValue(), "2");
  // The long help sits in a closed details behind "?" (#115 T2.3): in the card, not on screen.
  assert((await page.locator('[data-card="field-setup"]').textContent()).includes("the raw receiver heights are never changed"));
  assert(!(await page.locator('[data-card="field-setup"]').innerText()).includes("the raw receiver heights are never changed"));
  const frameInput = page.locator('[data-card="field-setup"] input[name="reference_frame"]'), epochInput = page.locator('[data-card="field-setup"] input[name="reference_frame_epoch"]');
  assert.strictEqual(await frameInput.inputValue(), "");
  assert.strictEqual(await frameInput.getAttribute("placeholder"), "Not set");
  assert.strictEqual(await frameInput.getAttribute("maxlength"), "40");
  assert.strictEqual(await epochInput.getAttribute("placeholder"), "2010.0");
  assert.strictEqual(await epochInput.getAttribute("maxlength"), "16");
  const fieldCardText = await page.locator('[data-card="field-setup"]').innerText();
  assert(fieldCardText.includes("Reference frame of the correction service") && fieldCardText.includes("Frame epoch (optional)")
    && fieldCardText.includes("Leave empty if unknown"), "English frame labels and hint");
  // #115 T2.2: the old configuration link is gone; the correction row leads to the NTRIP connection.
  assert.strictEqual(await page.locator('[data-card="field-setup"] a[href="/#device/connections/edit"]').count(), 0);
  assert.strictEqual(await page.locator('[data-card="field-setup"] [data-slot="correction"][href="/#device/connections/edit/ntrip"]').count(), 1);
  await frameInput.fill("ETRS89 (ReNEP)");
  await epochInput.fill("2010.0");
  await page.locator('[data-card="field-setup"] input[name="antenna_height_m"]').fill("1.8");
  const fieldPut = page.waitForRequest(request => request.url().endsWith("/api/field-setup") && request.method() === "PUT");
  await page.locator('[data-action="save-field-setup"]').click();
  const fieldBody = (await fieldPut).postDataJSON();
  assert.strictEqual(fieldBody.antenna_height_m, "1.8");
  assert.strictEqual(fieldBody.reference_frame, "ETRS89 (ReNEP)");
  assert.strictEqual(fieldBody.reference_frame_epoch, "2010.0");
  await page.waitForFunction(() => [...document.querySelectorAll(".feedback-text")].some(node => node.textContent.includes("Field setup saved")));
  assert.strictEqual(fieldSetup.antenna_height_m, 1.8);
  assert.strictEqual(await page.locator('[data-card="field-setup"] input[name="antenna_height_m"]').inputValue(), "1.8");
  assert.strictEqual(await frameInput.inputValue(), "ETRS89 (ReNEP)");
  assert.strictEqual(await epochInput.inputValue(), "2010.0");
  // An empty antenna field must not block saving the frame: the key is omitted from the PUT body.
  await page.locator('[data-card="field-setup"] input[name="antenna_height_m"]').fill("");
  await frameInput.fill("ETRS89 (DREF91)");
  const frameOnlyPut = page.waitForRequest(request => request.url().endsWith("/api/field-setup") && request.method() === "PUT");
  await page.locator('[data-action="save-field-setup"]').click();
  const frameOnlyBody = (await frameOnlyPut).postDataJSON();
  assert(!("antenna_height_m" in frameOnlyBody), "empty antenna field is omitted from the PUT body");
  assert.strictEqual(frameOnlyBody.reference_frame, "ETRS89 (DREF91)");
  await page.waitForFunction(() => fetch("/api/field-setup").then(r => r.json()).then(d => d.values.reference_frame === "ETRS89 (DREF91)"));
  assert.strictEqual(fieldSetup.reference_frame, "ETRS89 (DREF91)");
  assert.strictEqual(fieldSetup.antenna_height_m, 1.8);
  // Reference-frame warnings: overview and project header read the frame fields of /api/tracking.
  const frameEn = require(root + "/i18n.js").dictionaries.en, frameDe = require(root + "/i18n.js").dictionaries.de;
  const mixText = (dictionary, tally) => dictionary["ui.frame_mix_warning"].replace("{frames}", tally);
  const mixedTally = "ETRS89 (synthetic) 2 \u00b7 WGS84/ITRF 1";
  const frameFields = (project, frames, mixed, unknown) => Object.assign(project, { frames, mixed_frames: mixed, unknown_frames: unknown });
  frameFields(tracking.projects[0], { "ETRS89 (synthetic)": 2, "WGS84/ITRF": 1 }, true, false);
  frameFields(tracking.projects[1], { unknown: 3 }, false, true);
  await go(page, "projects", ".project-list");
  const overviewNotices = page.locator('.project-list [data-notice="frames"]:visible');
  assert.strictEqual(await overviewNotices.count(), 2);
  assert.strictEqual(await overviewNotices.nth(0).textContent(), frameEn["projects.mixed_frames"]);
  assert.strictEqual(await overviewNotices.nth(0).getAttribute("aria-label"), mixText(frameEn, mixedTally));
  assert.strictEqual(await overviewNotices.nth(0).getAttribute("data-kind"), "mix");
  assert.strictEqual(await overviewNotices.nth(1).textContent(), frameEn["projects.unknown_frame"]);
  assert.strictEqual(await overviewNotices.nth(1).getAttribute("aria-label"), frameEn["ui.frame_unknown_warning"]);
  assert.strictEqual(await overviewNotices.nth(1).getAttribute("data-kind"), "unknown");
  assert(mixText(frameEn, mixedTally).includes("ETRS89 (synthetic) 2 \u00b7 WGS84/ITRF 1"));
  await go(page, "projects/p1", ".map-workspace");
  // #139 (unit 1 of #117): the project page shows one frame block (mixed, unknown or none), never the library notice.
  const frameBlock = page.locator('.map-panel [data-frame-block]'), blockLines = async () => (await frameBlock.locator("p").allInnerTexts()).map(text => text.trim());
  assert.strictEqual(await frameBlock.count(), 1);
  assert.strictEqual(await frameBlock.getAttribute("data-frame-block"), "mixed");
  assert.deepStrictEqual(await blockLines(), [mixText(frameEn, mixedTally), frameEn["frame.mixed_nothing"]]);
  assert.strictEqual(await page.locator('.map-panel [data-notice="frames"]').count(), 0);
  await go(page, "projects/p2", ".map-workspace");
  assert.strictEqual(await frameBlock.getAttribute("data-frame-block"), "unknown");
  assert.deepStrictEqual(await blockLines(), [frameEn["frame.unknown_points"].replace("{count}", "3")]);
  await page.evaluate(() => RtkI18n.setLanguage("de"));
  await page.reload();
  await page.waitForSelector(".map-workspace");
  assert.deepStrictEqual(await blockLines(), [frameDe["frame.unknown_points"].replace("{count}", "3")]);
  await go(page, "projects/p1", ".map-workspace");
  assert.deepStrictEqual(await blockLines(), [mixText(frameDe, mixedTally), frameDe["frame.mixed_nothing"]]);
  await page.evaluate(() => RtkI18n.setLanguage("en"));
  // A single known frame produces no warning.
  frameFields(tracking.projects[0], { "ETRS89 (synthetic)": 3 }, false, false);
  frameFields(tracking.projects[1], {}, false, false);
  await go(page, "projects", ".project-list");
  assert.strictEqual(await page.locator('[data-notice="frames"]:visible').count(), 0);
  await go(page, "projects/p1", ".map-workspace");
  assert.strictEqual(await page.locator('[data-notice="frames"]:visible').count(), 0);
  assert.strictEqual(await frameBlock.count(), 0);
  // The project page follows the device while points are recorded: warning appears, changes, disappears. Since R-104 a rising
  // live revision triggers a throttled read (at most one per 10 s) and the block shows what /api/tracking says.
  live.revision = live.revision || 1; await page.waitForTimeout(2500);
  const deviceFrames = (frames, mixed) => { frameFields(tracking.projects[0], frames, mixed, false); Object.assign(live.active_project, { frames, mixed_frames: mixed, unknown_frames: false }); live.revision = (live.revision || 1) + 1; };
  deviceFrames({ "ETRS89 (synthetic)": 2, "WGS84/ITRF": 1 }, true);
  await page.waitForFunction(() => document.querySelectorAll('.map-panel [data-frame-block]').length === 1, null, { timeout: 15000 });
  assert.deepStrictEqual(await blockLines(), [mixText(frameEn, mixedTally), frameEn["frame.mixed_nothing"]]);
  assert.strictEqual(await frameBlock.getAttribute("data-frame-block"), "mixed");
  deviceFrames({ "ETRS89 (synthetic)": 3, "WGS84/ITRF": 1, unknown: 2 }, true);
  await page.waitForFunction(() => /unknown 2/.test(document.querySelector('.map-panel [data-frame-block]')?.textContent), null, { timeout: 15000 });
  assert.strictEqual(await frameBlock.getAttribute("data-frame-block"), "unknown");
  deviceFrames({ "ETRS89 (synthetic)": 4 }, false);
  await page.waitForFunction(() => document.querySelectorAll('.map-panel [data-frame-block]').length === 0, null, { timeout: 15000 });
  // Another project's live fields never show on this page.
  live.active_project.id = "other"; live.active_project.mixed_frames = true; live.active_project.frames = { A: 1, B: 1 };
  await page.waitForTimeout(2600);
  assert.strictEqual(await frameBlock.count(), 0);
  live.active_project.id = "p1"; delete live.active_project.frames; delete live.active_project.mixed_frames; delete live.active_project.unknown_frames;
  delete tracking.projects[0].frames; delete tracking.projects[0].mixed_frames; delete tracking.projects[0].unknown_frames;
  delete tracking.projects[1].frames; delete tracking.projects[1].mixed_frames; delete tracking.projects[1].unknown_frames;
  // DGPS mixing hint: the gate dialog shows it only while the select reads DGPS; the rules card follows the stored gate.
  await go(page, "measure/setup", ".field-setup-layout");
  assert.strictEqual(await page.locator('[data-card="gate"] [data-hint="frame-mix"]').count(), 0);
  await invokeFieldRules(page,"editMeasurementGate");
  await page.waitForSelector("dialog[open]");
  const dialogHint = page.locator('dialog [data-hint="frame-mix"]');
  assert.strictEqual(await dialogHint.count(), 1);
  assert.strictEqual(await dialogHint.isVisible(), false);
  await page.locator('dialog select[name="required_fix"]').selectOption("DGPS");
  assert.strictEqual(await dialogHint.isVisible(), true);
  assert.strictEqual(await dialogHint.innerText(), frameEn["ui.frame_mix_hint"]);
  await page.locator('dialog select[name="required_fix"]').selectOption("RTK_FLOAT");
  assert.strictEqual(await dialogHint.isVisible(), false);
  await page.locator('dialog select[name="required_fix"]').selectOption("DGPS");
  assert.strictEqual(await dialogHint.isVisible(), true);
  await page.getByRole("button", { name: "Cancel" }).click();
  // #115: Cancel on a changed rule sheet asks once before it discards the selection.
  await page.waitForFunction(() => document.querySelectorAll("dialog[open]").length === 2);
  await page.locator("dialog[open]").last().getByRole("button", { name: "Discard changes" }).click();
  // The closed sheet pops its history entry with history.back(), which lands asynchronously: wait for it, or the hash written next is undone.
  await page.waitForFunction(() => !document.querySelector("dialog[open]") && !(history.state && history.state.rtkSheet));
  tracking.current_quality.limits.fix_quality = "DGPS";
  mockBoard.gateRequiredFix = "DGPS";
  await go(page, "device", ".device-overview");
  await go(page, "measure/setup", ".field-setup-layout");
  assert.strictEqual(await page.locator('[data-card="gate"] [data-hint="frame-mix"]').innerText(), frameEn["ui.frame_mix_hint"]);
  // /api/tracking judges like /api/ui/live (one verdict, E13) and only takes the stored limits from the tracking side.
  const served = await page.evaluate(async () => {
    const [trackingAnswer, liveAnswer] = await Promise.all([fetch("/api/tracking"), fetch("/api/ui/live")].map(request => request.then(response => response.json())));
    return { tracking: trackingAnswer.current_quality, live: liveAnswer.current_quality };
  });
  assert.strictEqual(served.tracking.accepted, served.live.accepted);
  assert.deepStrictEqual(served.tracking.reasons, served.live.reasons);
  assert.strictEqual(served.tracking.limits.fix_quality, "DGPS");
  // A stored gate that already reads DGPS shows the hint the moment the dialog opens.
  mockBoard.gateRequiredFix = "DGPS";
  await invokeFieldRules(page,"editMeasurementGate");
  await page.waitForSelector("dialog[open]");
  assert.strictEqual(await page.locator('dialog select[name="required_fix"]').inputValue(), "DGPS");
  assert.strictEqual(await dialogHint.isVisible(), true);
  assert.strictEqual(await dialogHint.innerText(), frameEn["ui.frame_mix_hint"]);
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.waitForFunction(() => !document.querySelector("dialog[open]"));
  mockBoard.gateRequiredFix = "RTK_FIXED";
  tracking.current_quality.limits.fix_quality = "RTK_FIXED";
  await go(page, "device/display", ".settings-layout");
  const contrast = page.locator('.theme-choice [role="radio"]').nth(3);
  assert.strictEqual(await contrast.getAttribute("aria-checked"), "false");
  await contrast.click();
  await page.waitForSelector('html[data-theme="high-contrast"]');
  assert.strictEqual(await contrast.getAttribute("aria-checked"), "true");
  assert.strictEqual(await page.getByRole("switch", { name: /Keep screen awake/ }).count(),0,"HTTP does not offer a screen lock");
  assert.strictEqual(await page.locator('[data-section="display"] .display-note').innerText(),require(root + "/i18n.js").dictionaries.en["display.scope_http"]+" "+require(root + "/i18n.js").dictionaries.en["display.method_hint"],"HTTP explains the unavailable screen lock");
  await go(page, "device/connections/edit", ".configuration-layout");
  await page.getByRole("button", { name: "Scan networks" }).click();
  await page.waitForSelector("dialog[open]");
  await page.getByRole("button", { name: "Use network" }).click();
  // The scan sheet resolves once its history entry is gone (#24-UI Task 8), a few milliseconds after the click.
  await page.waitForFunction(() => document.querySelector('input[name="wifi_ssid"]').value === "Visible");
  assert.strictEqual(await page.locator('input[name="wifi_ssid"]').inputValue(), "Visible");
  // The save, apply and "connection restored" steps and the #23b live-save notice moved to tests/guided_apply_acceptance.js (#23c).
  assert.strictEqual(await page.locator("form.configuration-layout").getAttribute("data-dirty"), "true");
  assert.strictEqual(await page.locator(".unsaved-marker").isVisible(), true);
  assert.strictEqual(mockBoard.applyCalls, 0);
  await go(page, "device/diagnostics/log", ".log-console");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download filtered", exact: true }).click();
  await page.locator("dialog[open]").getByRole("button", { name: "Download", exact: true }).click();
  assert.strictEqual((await download).suggestedFilename(), "rtk-log-filtered.txt");
  await go(page, "device/display", ".settings-layout");
  await page.locator('[data-card="language"] [role="radio"]').filter({hasText:"Deutsch"}).click();
  await page.waitForSelector(".settings-layout");
  assert.strictEqual(await page.locator('[data-card="language"] [role="radio"]').filter({hasText:"Deutsch"}).getAttribute("aria-checked"), "true");
  assert.strictEqual(await page.locator('.theme-choice [role="radio"]').nth(3).locator("span").nth(1).innerText(), require(root + "/i18n.js").dictionaries.de["display.theme_contrast"]);
  assert.strictEqual(await page.locator('.theme-choice [role="radio"]').nth(3).getAttribute("aria-checked"), "true");
  await go(page, "measure/setup", ".field-setup-layout");
  const setupDe = require(root + "/i18n.js").dictionaries.de;
  assert.strictEqual(await page.locator('[data-card="method"] .kit-section-label').innerText(), setupDe["ui.method_title"].toUpperCase());
  assert.strictEqual(await page.locator('[data-card="gate"] .kit-section-label').innerText(), setupDe["ui.rules_title"].toUpperCase());
  assert.strictEqual(await page.locator('[data-card="field-setup"] .kit-section-label').innerText(), "FELDEINRICHTUNG");
  assert((await page.locator('[data-card="field-setup"]').innerText()).includes("Antennenh\u00f6he"));
  const fieldCardDe = await page.locator('[data-card="field-setup"]').innerText();
  const deDictionary = require(root + "/i18n.js").dictionaries.de;
  for (const key of ["ui.reference_frame", "ui.reference_frame_epoch", "setup.frame_short"])
    assert(fieldCardDe.includes(deDictionary[key]) && deDictionary[key] !== key, `German text for ${key}`);
  // The long help sits in a closed details behind "?" (#115 T2.3): it is in the card, not on screen.
  assert((await page.locator('[data-card="field-setup"]').textContent()).includes(deDictionary["setup.frame_help"]) && !fieldCardDe.includes(deDictionary["setup.frame_help"]), "German long frame help behind the question mark");
  await go(page, "measure", ".readiness-hero");
  const compactHero = await page.locator(".readiness-hero").boundingBox();
  // The blocked hero now carries the full German action sentence (up to three lines at 360 px):
  // it stays a compact card, at most a third of the 900 px viewport. The data age line (#21b) adds about 20 px:
  // measured 296.6 px with the age line (was below 290), rounded up to 300 px.
  console.log(`compact German hero: ${compactHero.height}px`);
  assert(compactHero.height < 300, `status hero is ${compactHero.height}px high`);
  assert.strictEqual(await page.locator(".readiness-hero .kit-metric").count(), 3);
  assert((await page.locator(".readiness-hero").innerText()).includes("Messung gesperrt"));
  await go(page, "device", ".device-overview");
  const areasDe = require(root + "/i18n.js").dictionaries.de;
  await page.waitForSelector('.device-page[data-ready="true"]');
  assert.deepStrictEqual(await page.locator(".device-page > section > h2").allInnerTexts(),
    ["app.status", "ui.route_connections", "device.section_access", "device.section_display", "ui.route_maintenance"].map(key => areasDe[key].toUpperCase()));
  assert((await page.locator(".device-overview").innerText()).includes("Quectel LC29H"));
  await go(page, "device/access", '.device-page[data-ready="true"]');await openAccessDetails(page, "[data-group='access'] .kit-card");
  assert((await page.locator("#app-main").innerText()).includes("BLE"));
  assert.strictEqual(await page.locator("[data-group='access'] [role='switch']").getAttribute("aria-checked"), "true");
  await page.locator("[data-group='access'] [role='switch']").click();
  await page.waitForSelector("dialog[open]");
  const accessRefresh = page.waitForResponse(response => response.url().endsWith("/api/access") && response.request().method() === "GET");
  const tcpPut = page.waitForRequest(request => request.url().endsWith("/api/tcp-auth") && request.method() === "PUT");
  await page.locator('dialog button[type="submit"]').click();
  assert.strictEqual((await tcpPut).postDataJSON().required, false);
  await accessRefresh;
  await page.waitForFunction(() => document.querySelector("#app-main").getAttribute("aria-busy") === "false");
  await go(page, "device/diagnostics/log", ".log-console");
  assert.match(await page.locator("[role=tab][aria-selected=true]").innerText(), /^Protokoll/);
  await page.locator("#live-state").click();
  // #112 B2: from another page the pill goes to the measure page with Why open in place (no sheet).
  await page.waitForSelector(".readiness-hero details.kit-disclosure[open]");
  assert.strictEqual(await page.evaluate(() => location.hash), "#measure/why");
  assert.strictEqual(await page.locator("dialog[open]").count(), 0, "Why opens no sheet");
  assert(!await page.locator("#view-back").isVisible(),"Why is a focus of the Field root (#110)");await page.evaluate(()=>{location.hash="measure";});await page.waitForFunction(()=>location.hash==="#measure"&&document.querySelector("#app-main").getAttribute("aria-busy")==="false"&&document.querySelector(".app-header").dataset.kind==="root");
  const compact = await page.evaluate(() => ({ header: document.querySelector(".app-header").getBoundingClientRect().height, footer: document.querySelector(".mobile-nav").getBoundingClientRect().height, status: document.querySelector("#live-state").getBoundingClientRect().height }));
  assert(compact.header <= 65 && compact.footer <= 61 && compact.status >= 48,JSON.stringify(compact));
  // The connectivity word stays fully visible at 320 px even with the longest detail; the detail may be clipped (#21b).
  await page.setViewportSize({ width: 320, height: 780 });
  const wordLive = { rtcm: live.rtcm, line: live.active_line };
  live.rtcm = Object.assign({}, live.rtcm, { arrival_age_sec: 0.2, last_msg_age_sec: 0.2, epoch_age_sec: 9 });
  live.active_line = { id: "l3", name: "Pill line", state: "recording", recording_mode: "route", recording_sec: 125, vertex_count: 2, length_m: 5 };
  for (const language of ["en", "de"]) {
    await page.evaluate(code => RtkI18n.setLanguage(code), language);
    const dictionary = require(root + "/i18n.js").dictionaries[language];
    // An active recording replaces the receiver detail in the subtitle; the full detail then lives in title and aria-label.
    // #110 (R-10 Q2): the visible line is fix + correction age; link word and full detail live in title and aria-label.
    await page.waitForFunction(prefix => document.querySelector("#live-state").title.includes(prefix), dictionary["ui.link_latency"].split("{")[0]);
    const pill = await page.evaluate(() => {
      const label = document.querySelector("#live-state b"), node = document.querySelector("#live-state");
      return { word: node.title.split(" · ").find(part => part === "Live"), wordRight: label.getBoundingClientRect().right, smallRight: node.getBoundingClientRect().right,
        title: node.title, label: node.getAttribute("aria-label") };
    });
    assert.strictEqual(pill.word, dictionary["ui.link_live"], `${language}: pill word`);
    assert(pill.wordRight <= pill.smallRight + 0.5, `${language}: fix label clipped at 320 px (${pill.wordRight} > ${pill.smallRight})`);
    const latencyPrefix = dictionary["ui.link_latency"].split("{")[0];
    assert(pill.title.includes(pill.word) && pill.title.includes(latencyPrefix), `${language}: title carries the full detail: ${pill.title}`);
    assert(pill.label.includes(pill.word) && pill.label.includes(latencyPrefix), `${language}: aria-label carries the full detail: ${pill.label}`);
  }
  await page.evaluate(() => RtkI18n.setLanguage("en"));
  live.rtcm = wordLive.rtcm;
  live.active_line = wordLive.line;
  await page.setViewportSize({ width: 1280, height: 900 });
  for (const [hash, selector] of [
    ["status", ".readiness-hero"],
    ["projects", ".project-list"],
    ["projects/p1", ".map-workspace"],
    ["device", ".device-overview"],
    ["device/display", ".settings-layout"],
    ["measure/setup", ".field-setup-layout"],
  ]) {
    await go(page, hash, selector);
    assert.strictEqual(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      true,
      `${hash} overflows at desktop width`,
    );
  }
  await testFieldSetup(page);
  await testProjectView(page,browser);
  await testSheetHistory(page);
  await browser.close();
  console.log("app-v2-local-acceptance=ok");
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
