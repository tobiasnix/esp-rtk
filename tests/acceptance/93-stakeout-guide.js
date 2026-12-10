// SPDX-License-Identifier: AGPL-3.0-only
const {chromium}=require("playwright"),assert=require("assert"),fs=require("fs");
const {createMockBoard}=require("./lib/mock-board"),audits=require("./lib/audits");
const HOOK='globalThis.guideTest={get ctx(){return stakeoutModeNow&&stakeoutModeNow.ctx;},get view(){return stakeoutModeNow&&stakeoutModeNow.view;},get tid(){return stakeoutModeNow&&stakeoutModeNow.run&&stakeoutModeNow.run.tid;},get guide(){return stakeoutModeNow&&stakeoutModeNow.view;},ready:()=>{const m=stakeoutModeNow;return !!(m&&m.run&&stakeoutRunReady(m.ctx,m.run,performance.now()));},owner:()=>{const m=stakeoutModeNow,frame=m&&m.ctx&&m.ctx.frame(),target=frame&&frame.packet&&frame.packet.target;return m&&m.run&&target&&target.tid===m.run.tid?{projectId:m.ctx.project.id,tid:m.run.tid}:null;},mapStates:projectMapState,render:renderRoute,busy:()=>!!(stakeoutModeNow&&stakeoutModeNow.run&&stakeoutModeNow.run.busy)};';
function fixture(mock){const original=mock.fixture;return async route=>{const url=new URL(route.request().url());assert.equal(url.origin,"http://local.test");if(url.pathname==="/app.js"){const source=fs.readFileSync("app.js","utf8"),anchor='addEventListener("hashchange",()=>renderRoute());';assert.equal(source.split(anchor).length,2,"one hook anchor");return route.fulfill({contentType:"application/javascript",body:source.replace(anchor,HOOK+anchor)});}return original(route);};}

async function checkFineView(browser){
  const context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage();
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});
  mock.stakeoutReset();mock.stakeoutMock.wp4a=true;mock.stakeoutMock.progressLive=true;
  try{
    await page.route("http://local.test/**",fixture(mock));
    await page.goto("http://local.test/#measure/stakeout/so-3a4739b9%2F2%2F1");
    await page.waitForFunction(()=>globalThis.guideTest?.owner()&&document.querySelector(".stakeout-map"));
    for(const theme of ["light","high-contrast"]){
      await page.evaluate(theme=>RtkI18n.setTheme(theme),theme);
      const rows=await page.evaluate(()=>{
        const ctx=guideTest.ctx;
        return [6.01,5,4.99,5.5,6,6.01].map(distance=>{
          const packet=structuredClone(ctx.frame().packet);
          packet.fix_seq+=1;
          packet.fix_age_ms=0;
          packet.stale=false;
          packet.motion={valid:true,speed_mps:1,course_deg:0};
          packet.guidance={...packet.guidance,dist_m:distance,dn_m:distance,de_m:0,bearing_deg:0,state:"coarse"};
          ctx.accept(packet,performance.now());
          const guide=document.querySelector(".stakeout-guide"),fine=document.querySelector(".stakeout-fine"),map=document.querySelector(".stakeout-map");
          return {mode:guide.dataset.mode,grid:fine.checkVisibility(),map:map.checkVisibility(),
            number:guide.querySelector(".stakeout-distance b").textContent,deltas:guide.querySelector(".guide-deltas").textContent,
            edge:fine.querySelector(".fine-edge").checkVisibility(),lines:fine.querySelector(".fine-grid").getAttribute("d")};
        });
      });
      assert.deepStrictEqual(rows.map(row=>row.mode),["search","search","fine","fine","fine","search"],theme);
      for(const row of rows){assert.equal(row.grid,row.mode==="fine");assert.equal(row.map,row.mode==="search");}
      assert.equal(rows[2].number,"499 cm");assert.match(rows[2].lines,/M-1 -3v6M-3 -1h6M1 -3v6M-3 1h6/);assert(rows[2].edge);
      assert(rows[3].deltas.includes("Forward 5.50 m")&&rows[3].deltas.includes("Right 0.00 m"),JSON.stringify(rows[3]));
      await page.evaluate(()=>{
        const ctx=guideTest.ctx,packet=structuredClone(ctx.frame().packet);
        packet.fix_seq+=1;packet.fix_age_ms=0;packet.stale=false;
        packet.guidance={...packet.guidance,dist_m:.05,dn_m:.03,de_m:.04};
        ctx.accept(packet,performance.now());
      });
      assert.deepStrictEqual(await audits.auditContrast(page,".guide-numbers *"),[],theme+" number contrast");
      const surfaces=await page.evaluate(()=>[".guide-numbers",".stakeout-guide",".stakeout-fine"].map(selector=>getComputedStyle(document.querySelector(selector)).backgroundColor));
      if(theme==="light")assert(surfaces[0]!==surfaces[1]&&surfaces[1]===surfaces[2],"only the number panel uses a dark surface");
    }
  }finally{await context.close();}
}

async function checkMeasuredPointSwitch(browser,chooseMode,waitMode){
  const context=await browser.newContext({viewport:{width:390,height:844},locale:"de-DE"}),page=await context.newPage(),errors=[];
  const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});
  mock.stakeoutReset();const device=mock.stakeoutMock;
  device.sets.p1=[];device.wp4a=true;device.progressLive=true;
  // The device saves the targets but the browser never sees its first answer.
  device.actionAnswers.use_project_points=[{abort:true,lost:true}];
  try{
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",route=>mock.fixture(route));
    await page.goto("http://local.test/#measure");
    await page.evaluate(()=>RtkI18n.setLanguage("de"));
    const word=key=>page.evaluate(key=>RtkI18n.t(key),key);
    await chooseMode(page,await word("field.mode_stakeout"));
    await waitMode(page,"stakeout");
    const adoptLabel=await word("stakeout.common.points_use"),adopt=page.getByRole("button",{name:adoptLabel,exact:true});
    await adopt.click();
    await page.getByText(await word("stakeout.common.points_retry"),{exact:true}).waitFor();
    await adopt.click();
    await page.getByRole("heading",{name:"Synthetic measured point"}).waitFor();
    await page.waitForURL(/#measure\/stakeout\/so-00000001%2F1%2F1/);
    assert.deepStrictEqual(device.posts.filter(post=>post.action==="use_project_points"),Array.from({length:2},()=>({action:"use_project_points",project_id:"p1"})));
    assert.equal(device.sets.p1.length,1);
    assert.equal(device.imports.length,0);
    await page.goto("http://local.test/#projects/p1/stakeout");
    await page.locator("#project-stakeout [data-tid]").getByText("Synthetic measured point").waitFor();
    assert.equal(await page.locator("#project-stakeout [data-tid]").count(),1);
    // The project tab can also start the copy itself, without switching modes.
    device.sets.p1=[];device.selected=null;
    await page.reload();
    await page.locator("#project-stakeout .targets-empty").getByRole("button",{name:adoptLabel,exact:true}).click();
    await page.locator("#project-stakeout [data-tid]").getByText("Synthetic measured point").waitFor();
    assert.equal(device.sets.p1.length,1);
    assert.equal(device.imports.length,0);
    assert.deepStrictEqual(errors,[]);
  }finally{await context.close();}
}

// #113 B1.2: stakeout is a mode of the field page. Measure -> Stake out switches in place (no history entry, the head
// stays), the bar goes through shell.setActionBar (no old .stakeout-actions dock), and at 390x844 it is visible without
// scrolling. The old target page and its owner faults retire with B1 (host tests: test_ui_stakeout_guide RunAutomaton/ModeView).
async function main(){
 const {chooseMode,waitMode}=require("./lib/field-fixture"),browser=await chromium.launch(),context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage(),errors=[];
 try{const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});mock.stakeoutReset();mock.stakeoutMock.wp4a=true;mock.stakeoutMock.progressLive=true;
  page.on("pageerror",error=>errors.push(error.message));await page.route("http://local.test/**",route=>mock.fixture(route));
  await page.goto("http://local.test/#measure");await page.waitForFunction(()=>document.querySelector("#app-main")?.getAttribute("aria-busy")==="false");
  {const length=await page.evaluate(()=>history.length);
   await chooseMode(page,"Stake out");await waitMode(page,"stakeout");await page.waitForSelector(".field-lead .stakeout-guide");
   await page.waitForSelector("#shell-action-bar [data-action=confirm]",{timeout:5000}).catch(async error=>{throw new Error(error.message+" lead="+await page.locator(".field-lead").innerText()+" bar="+await page.evaluate(()=>(document.querySelector("#shell-action-bar")||{}).outerHTML));});assert.equal(await page.locator("#shell-action-bar [data-action=skip]").count(),1,"Skip in the bar");
   assert.equal(await page.evaluate(()=>history.length),length,"in place: no history entry");assert(/^#measure\/stakeout/.test(await page.evaluate(()=>location.hash)),"the mode route");
   assert.equal(await page.locator(".stakeout-actions").count(),0,"no old dock");assert.equal(await page.locator(".field-modebar").count(),1,"the head stays");
   const bar=await page.locator("#shell-action-bar").boundingBox();assert(bar&&bar.y+bar.height<=844&&await page.evaluate(()=>scrollY)===0,"390x844: the bar without scrolling");
   // B1.3: Record → the result card of the own answer with its Undo, the marker on the map, Repeat | Continue in the bar.
   await page.waitForSelector("#shell-action-bar [data-action=confirm]:not([disabled])",{timeout:8000});
   // The device's own confirm answer with its stored position (the mock's generic answer carries none, so it makes no card).
   {const t=mock.stakeoutMock.selected;mock.stakeoutMock.actionAnswers.confirm=[{raw:JSON.stringify({persisted:true,repeated:false,tid:t.tid,gen:0,status:"confirmed",mode:"verified",point_id:"pt1",actual:{lat_e8:t.lat_e8+3,lon_e8:t.lon_e8-2,alt_mm:null},quality:{fix_quality:"RTK_FIXED",samples:5,spread_max_m:0.004},dist_m:0.012,dn_m:0.01,de_m:-0.007,tolerance_m:0.1})}];}await page.locator("#shell-action-bar [data-action=confirm]").click();
   await page.waitForSelector(".field-lead .guide-result:not([hidden]) [data-action=undo]",{timeout:8000});assert.equal(await page.locator(".field-map .stakeout-actual").count(),1,"the result marker");
   assert.equal(await page.locator("#shell-action-bar [data-action=repeat]").count(),1,"Repeat in the bar");assert.equal(await page.locator("#shell-action-bar [data-action=next]").count(),1,"Continue in the bar");
   // B1.4: at 1280 px the lead, the map and the context column (next open targets, tolerance, conditions) stand side by side.
   await page.setViewportSize({width:1280,height:800});await page.waitForSelector(".field-side .stakeout-next-list .kit-list-row");
   const [lead,map,side]=await Promise.all([".field-lead",".field-map",".field-side"].map(selector=>page.locator(selector).boundingBox()));
   assert(lead.x+lead.width<=map.x+1&&map.x+map.width<=side.x+1,"three columns: "+JSON.stringify([lead,map,side]));assert.equal(await page.locator(".field-side details.kit-disclosure").count(),2,"the conditions and the satellite background");assert.equal(await page.locator(".field-side [data-imagery-toggle]").count(),1);
   assert.deepStrictEqual(errors,[]);
  }
  await checkFineView(browser);
  await checkMeasuredPointSwitch(browser,chooseMode,waitMode);
  console.log("stakeout-guide=ok mode=in-place bar=setActionBar result=card context=three-columns fine=grid measured-points=no-file");
 }finally{await browser.close();}
}
if(require.main===module)main().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
const pendingVisualStates=['no_target','no_position','far','coarse','fine','settling','ready','stale'].map(state=>({name:'stakeout.guide-'+state.replaceAll('_','-'),route:'measure/stakeout/so-3a4739b9%2F2%2F1',landmarks:['.stakeout-guide','.app-header','#shell-action-bar'],fixture:mock=>{mock.stakeoutReset();mock.stakeoutMock.wp4a=true;mock.stakeoutMock.progressLive=true;mock.fixture=fixture(mock);},ready:'.stakeout-guide',prepare:async page=>{await page.waitForFunction(()=>guideTest.ctx?.setsState==='ready'&&guideTest.ctx.frame()?.packet);await page.evaluate(state=>{const ctx=guideTest.ctx,packet=structuredClone(ctx.frame().packet);packet.target={tid:guideTest.tid,status:'open'};packet.fix_seq+=1;packet.stale=state==='stale'||state==='no_position';if(state==='no_position')packet.position=null;if(state==='no_target')packet.target=null;packet.guidance={...packet.guidance,state:state==='stale'?'fine':state,dist_m:state==='far'?null:state==='coarse'?12:.02,dn_m:.012,de_m:.016,bearing_deg:53.1,window:{have:state==='settling'?2:5,need:5},reasons:state==='settling'?['gst_pending']:[]};ctx.accept(packet,performance.now());},state);}}));
require("./lib/visual-other-stakeout").guide(pendingVisualStates);
// #113 B1.3: the result card of the own answer with its Undo (state 19); Record answered with the device's stored position.
{const ready=pendingVisualStates.find(state=>state.name==="stakeout.guide-ready");pendingVisualStates.push({name:'stakeout.guide-result',route:ready.route,landmarks:ready.landmarks,ready:'.stakeout-guide',fixture:mock=>{mock.stakeoutReset();mock.stakeoutMock.wp4a=true;mock.stakeoutMock.progressLive=true;mock.stakeoutMock.actionAnswers.confirm=[{raw:JSON.stringify({persisted:true,repeated:false,tid:"so-3a4739b9/2/1",gen:0,status:"confirmed",mode:"verified",point_id:"pt1",actual:{lat_e8:5100000030,lon_e8:999999941,alt_mm:null},quality:{fix_quality:"RTK_FIXED",samples:5,spread_max_m:0.004},dist_m:0.012,dn_m:0.01,de_m:-0.007,tolerance_m:0.1})}];mock.fixture=fixture(mock);},prepare:async page=>{await page.waitForSelector("#shell-action-bar [data-action=confirm]:not([disabled])");await page.locator("#shell-action-bar [data-action=confirm]").click();await page.waitForSelector(".guide-result:not([hidden]) [data-action=undo]");}});}
module.exports={main,fixture,...require("./lib/visual").splitVisualStates(pendingVisualStates,["stakeout.guide-coarse","stakeout.guide-fine"])};
