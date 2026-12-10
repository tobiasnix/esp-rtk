// SPDX-License-Identifier: AGPL-3.0-only
// #105: real rendered Measure DOM with controlled synthetic GGA/GST snapshots.
const {chromium}=require("playwright"),fs=require("fs"),assert=require("assert");
const root=process.cwd(),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8");
const board=require("./acceptance/lib/mock-board").createMockBoard({root,html});
const {live}=board,dictionaries=require(root+"/i18n.js").dictionaries;
const ACCURACY_FAIL=["rtk_fixed_required","gst_horizontal_error_too_high","gst_vertical_error_too_high"],ACCURACY_OK=["rtk_fixed_required"];
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  await require('./acceptance/lib/gst-expiry').expiryRegression(browser,html);
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.addInitScript(()=>{
   localStorage.setItem("rtk-language","en");
   // Speed only the ordinary two-second poll; freshness uses real elapsed time.
   const original=setInterval;window.setInterval=(fn,ms,...args)=>original(fn,ms===2000?250:ms,...args);
  });
  await page.route("http://local.test/**",board.fixture);
  // heldReasons is the device verdict: while this epoch's GST is pending and the GGA
  // verdict differs only by GST-derived reasons, the device holds the verdict of the
  // previous GST frame (pending_gst), so both frame shapes of one epoch carry the same
  // reasons. An "unheld" GGA frame (a new non-GST failure) carries gst_required and no
  // pending_gst. pinnedAge fixes the previous estimate's age (each GGA frame of a cycle
  // is ~900 ms after the old GST); otherwise it is the real age at the moment the device
  // computes the answer, as the firmware does.
  let seq=10,sats=24,mode="own",epoch="120000.00",previousEpoch="115959.00",previousAt=Date.now()-900,pinnedAge=null,heldReasons=ACCURACY_FAIL,own=[10.123,15.456],previous=own;
  const base={...live.current_fix,qual:1,fix_status_text:"GPS_FIX",hdop:.6,correction_age_sec:.5,stale:false};
  await page.route("http://local.test/api/ui/live",route=>{
   live.current_fix={...base,sats,utc:epoch,fix_seq:seq,fix_rev:mode==="own"?1:0,fix_age_ms:0};
   if(mode==="own")live.current_fix.receiver_accuracy={utc:epoch,horizontal_sigma_m:own[0],altitude_sigma_m:own[1]};
   if(mode==="previous"||mode==="unheld"){
    delete live.current_fix.receiver_accuracy;if(mode==="previous")live.current_fix.pending_gst=true;
    const entry={utc:previousEpoch,horizontal_sigma_m:previous[0],altitude_sigma_m:previous[1]},age=pinnedAge;
    Object.defineProperty(entry,"age_ms",{enumerable:true,get:()=>age??Date.now()-previousAt});
    live.current_fix.previous_receiver_accuracy=entry;
   }
   if(mode==="missing")delete live.current_fix.receiver_accuracy;
   if(mode==="partial")live.current_fix.receiver_accuracy={utc:epoch,horizontal_sigma_m:10.123,altitude_sigma_m:null};
   // An unheld frame needs a new non-GST failure (here HDOP over its 1.5 limit): the device holds every frame that only lacks its GST.
   if(mode==="unheld")live.current_fix.hdop=3.2;
   board.setVerdict(mode==="own"||mode==="previous"?heldReasons:mode==="unheld"?["rtk_fixed_required","hdop_too_high","gst_required"]:["rtk_fixed_required","gst_required"]);
   live.gnss_accuracy={state:"receiving",attempts:1};
   return route.fulfill({contentType:"application/json",body:JSON.stringify(board.servedLive())});
  });
  await page.goto("http://local.test/#measure");
  const numbers=()=>page.locator(".readiness-hero .kit-metric b").allTextContents();
  const check=page.locator('.condition[data-gate="accuracy"]');
  // Every served frame carries its own satellite count, so a test waits for exactly that frame.
  const shown=count=>page.waitForFunction(count=>document.querySelector('.condition[data-gate="satellites"] .condition-detail')?.textContent.startsWith(count+" "),count);
  // The state cues and the text shape of the accuracy box; digits are masked because only numbers may change.
  const signature=()=>page.evaluate(()=>{
   const row=document.querySelector('.condition[data-gate="accuracy"]'),gst=document.querySelector('.condition[data-gate="gst"]'),mask=text=>text.replace(/\d/g,"#");
   return {source:row.dataset.accuracySource,shape:{className:row.className,mark:row.querySelector(":scope>.kit-mark").dataset.state,
    detail:mask(row.querySelector(".condition-detail").textContent),reason:mask(row.querySelector(".condition-reason").textContent),
    gstClass:gst.className,gstMark:gst.querySelector(":scope>.kit-mark").dataset.state,gstDetail:gst.querySelector(".condition-detail").textContent,
    labels:[...document.querySelectorAll(".readiness-hero .kit-metric>span")].map(node=>node.textContent),
    metricMarks:[...document.querySelectorAll(".readiness-hero .kit-metric .kit-mark")].map(node=>node.dataset.state)}};
  });
  const text=values=>values.map(value=>value.toFixed(3));
  // #112 B1: the hero tiles follow the hold register (D12): a value that is not current stays grey ("stale") with its note
  // (format.held_gst while the device holds the frame), never a "previous" label suffix and never "ok".
  const tiles=()=>page.evaluate(()=>[...document.querySelectorAll(".readiness-hero .kit-metric")].map(n=>({value:n.querySelector("b").textContent,mark:n.querySelector(".kit-mark").dataset.state,note:(n.querySelector(".kit-metric-note")||{}).textContent||""})));
  // Receiver details names "this epoch pending" only with the explicit previous view, never in a young hold.
  await page.locator(".status-diagnostics>summary").click();
  const pendingSuffix=()=>page.evaluate(text=>document.querySelector(".status-diagnostics .receiver-live").textContent.includes(text),dictionaries.en["ui.gst_pending"]);
  await page.waitForFunction(()=>document.querySelector('.condition[data-gate="accuracy"]')?.textContent.includes("10.123"));
  await page.evaluate(()=>{window.gstNodes=[document.querySelector(".readiness-hero"),document.querySelector(".conditions"),...document.querySelectorAll(".condition-list>.condition")];window.gstSnapshots=[];new MutationObserver(()=>window.gstSnapshots.push([...document.querySelectorAll(".readiness-hero .kit-metric b")].slice(0,2).map(node=>node.textContent))).observe(document.querySelector(".readiness-hero .metric-grid"),{subtree:true,childList:true,characterData:true});});
  // GGA then GST of the same epoch, twice per second on the device: a young previous
  // estimate renders exactly like the current one, with the accuracy row failing on
  // the held verdict and with it passing. Only digits may differ between frames.
  const frames=[];
  for(const reasons of [ACCURACY_FAIL,ACCURACY_OK]){
   heldReasons=reasons;sats++;await shown(sats);
   let last=await signature();
   for(let cycle=0;cycle<3;cycle++){
    previous=own;own=[own[0]+.111,own[1]+.111];previousEpoch=epoch;epoch="1201"+String(frames.length/2).padStart(2,"0")+".00";seq++;
    mode="previous";pinnedAge=900;sats++;await shown(sats);
    const old=await signature();
    assert.deepStrictEqual((await numbers()).slice(0,2),text(previous),"previous frame keeps the previous numbers");
    assert.deepStrictEqual(old.shape,last.shape,`${reasons.length} reasons cycle ${cycle}: GGA frame keeps the state cues and text shape`);
    assert.deepStrictEqual([last.source,old.source],["current","previous"],"the provenance stays testable");
    assert(await page.locator('[data-action="object-point"]').isDisabled());
    assert.equal(await pendingSuffix(),false,`${reasons.length} reasons cycle ${cycle}: a young hold names no pending epoch in Receiver details`);
    mode="own";sats++;await shown(sats);
    const next=await signature();
    assert.deepStrictEqual((await numbers()).slice(0,2),text(own));
    assert.deepStrictEqual(next.shape,old.shape,`${reasons.length} reasons cycle ${cycle}: GST frame keeps the state cues and text shape`);
    assert.equal(next.source,"current");
    frames.push(old,next);last=next;
   }
   assert.deepStrictEqual(last.shape.className,reasons===ACCURACY_FAIL?"condition fail":"condition pass");
  }
  pinnedAge=null;
  assert(await page.evaluate(()=>{const current=[document.querySelector(".readiness-hero"),document.querySelector(".conditions"),...document.querySelectorAll(".condition-list>.condition")];return window.gstNodes.every((node,i)=>node===current[i]);}),"cards and all condition nodes survive cycles");
  assert(await page.evaluate(()=>window.gstSnapshots.every(values=>values.every(value=>value!=="—"))),"normal GGA→GST cycles never clear a number");
  // A GGA frame the device does not hold (a new non-GST failure) keeps the explicit previous
  // presentation and never shows a pass for H/V, even though its reasons name no accuracy failure.
  heldReasons=ACCURACY_FAIL;mode="own";sats++;await shown(sats);
  for(let cycle=0;cycle<2;cycle++){
   previous=own;previousEpoch=epoch;epoch="12002"+cycle+".00";seq++;
   mode="unheld";pinnedAge=900;sats++;await shown(sats);
   const unheld=await signature();
   assert.equal(unheld.source,"previous");
   assert.deepStrictEqual([unheld.shape.className,unheld.shape.mark,...unheld.shape.metricMarks.slice(0,2)],["condition unknown","na","stale","stale"],"an unheld previous estimate is never a pass");
   assert(unheld.shape.detail.startsWith(dictionaries.en["measure.accuracy_previous"]),"an unheld previous estimate is named previous");
   // R-210 (3): the complete tile labels; the former suffix " · previous" is gone (D12).
   assert.deepStrictEqual(unheld.shape.labels.slice(0,2),["H 1σ (m)","V 1σ (m)"],"no tile label suffix");
   assert((await tiles()).slice(0,2).every(tile=>tile.note),"an unheld previous estimate is held with its note");
   assert.equal(unheld.shape.gstClass,"condition fail");
   mode="own";sats++;await shown(sats);
   assert.equal((await signature()).shape.className,"condition fail");
  }
  // A genuinely late GST (from 1500 ms) is explicit: prefix, neutral state and
  // labelled tiles, while ordinary numeric changes keep the metric grid's geometry.
  // Every held frame is 1600 ms after the old GST, so the late state persists across frames.
  const before=await page.locator(".metric-grid").boundingBox();
  heldReasons=ACCURACY_OK;mode="previous";pinnedAge=1600;previous=own;previousEpoch=epoch;epoch="120010.00";seq++;
  const late=await (await page.waitForFunction(text=>{const row=document.querySelector('.condition[data-gate="accuracy"]');if(!row.textContent.includes(text))return null;
   return {height:document.querySelector(".metric-grid").getBoundingClientRect().height,mark:row.querySelector(":scope>.kit-mark").dataset.state,source:row.dataset.accuracySource,
    label:document.querySelector(".readiness-hero .kit-metric>span").textContent,metricMarks:[...document.querySelectorAll(".readiness-hero .kit-metric .kit-mark")].slice(0,2).map(node=>node.dataset.state)};},dictionaries.en["measure.accuracy_previous"])).jsonValue();
  assert(Math.abs(late.height-before.height)<1,"previous labels keep the metric grid height");
  assert.deepStrictEqual([late.mark,late.source,...late.metricMarks],["na","previous","stale","stale"],"a late previous estimate is neutral, never a pass");
  assert.strictEqual(late.label,"H 1σ (m)","no tile label suffix");
  assert.deepStrictEqual((await tiles()).slice(0,2).map(tile=>tile.note),[dictionaries.en["format.held_gst"],dictionaries.en["format.held_gst"]],"a late previous estimate names the pending GST on the tiles");
  await page.waitForFunction(text=>document.querySelector(".status-diagnostics .receiver-live").textContent.includes(text),dictionaries.en["ui.gst_pending"]);
  assert(await pendingSuffix(),"a late held frame names the pending epoch in Receiver details");
  // With no new answer, client elapsed time alone must expire the old estimate. The
  // device again computes the real age from here on.
  pinnedAge=null;previousAt=Date.now()-1600;sats++;await shown(sats);
  const hold=board.holdNext(path=>path==="/api/ui/live");
  // The dedicated route above is deliberately switched off so the held ordinary
  // fixture answer goes through the normal response path.
  await page.unroute("http://local.test/api/ui/live");
  await hold.arrived;
  await page.waitForFunction(()=>[...document.querySelectorAll(".readiness-hero .kit-metric")].slice(0,2).every(node=>node.querySelector(".kit-mark").dataset.state==="stale"));
  const expired=(await tiles()).slice(0,2);
  assert.equal(await page.locator('.readiness-hero .kit-metric .kit-mark[data-state="ok"]').count(),1);
  mode="missing";delete live.current_fix.previous_receiver_accuracy;delete live.current_fix.receiver_accuracy;delete live.current_fix.pending_gst;board.setVerdict(["rtk_fixed_required","gst_required"]);
  const lateAnswer=page.waitForResponse(response=>response.url().endsWith("/api/ui/live"));hold.release();await lateAnswer;await page.waitForTimeout(100);
  assert.deepStrictEqual((await tiles()).slice(0,2).map(tile=>[tile.value,tile.mark]),expired.map(tile=>[tile.value,"stale"]),"a delayed old HTTP frame cannot rejuvenate previous values");
  await page.waitForFunction(()=>document.querySelector('.condition[data-gate="gst"]').classList.contains("fail"));
  assert(await page.locator('[data-action="object-point"]').isDisabled());
  // A partial estimate retains only its actual axis, with no green missing V.
  // A new epoch (the device counts fix_seq per epoch; the local expiry holds a repeated one, R-89 Q-C).
  live.current_fix.receiver_accuracy={utc:epoch,horizontal_sigma_m:10.123,altitude_sigma_m:null};live.current_fix.fix_seq=seq+=100;
  await page.waitForFunction(()=>document.querySelector(".readiness-hero .kit-metric b").textContent==="10.123");
  const partial=(await tiles()).slice(0,2);
  assert.deepStrictEqual(partial[0],{value:"10.123",mark:"na",note:""},"the actual axis is shown, unjudged");
  assert(partial[1].mark!=="ok"&&(partial[1].value==="—"||partial[1].mark==="stale"&&partial[1].note),"no green missing V "+JSON.stringify(partial[1]));
  for(const language of ["de","en"]){
   await page.evaluate(language=>RtkI18n.setLanguage(language),language);
   await page.waitForFunction(text=>document.querySelector('.condition[data-gate="accuracy"] b').textContent===text,dictionaries[language]["ui.gate_row_accuracy"]);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  assert.deepStrictEqual(errors,[]);
  console.log("gst-display-browser=ok");
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
