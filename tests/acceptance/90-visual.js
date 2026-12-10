// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const {chromium}=require("playwright");
const {createMockBoard}=require("./lib/mock-board");
const audits=require("./lib/audits"),visual=require("./lib/visual");
const root=process.cwd();

async function selfChecks(browser,artifacts) {
  await require("./lib/visual-focus-geometry").selfChecks(browser,artifacts);
  await require("./lib/visual-modal-overlap").selfChecks(browser,artifacts);
  await require("./lib/visual-state-cue-checks").selfChecks(browser,artifacts);
  await require("./lib/visual-state-cue-paint-checks").selfChecks(browser,artifacts);
  await require("./lib/visual-native-models").selfChecks(browser,artifacts);
  await require("./lib/visual-native-positive-checks").selfChecks(browser,artifacts);
  await require("./lib/visual-native-positive-checks").mechanismChecks(browser,artifacts);
  const page=await browser.newPage({viewport:{width:390,height:900}});
  try{
    const png=async(width,height,pixels)=>Buffer.from(await page.evaluate(({width,height,pixels})=>{
      const canvas=document.createElement("canvas");canvas.width=width;canvas.height=height;const ctx=canvas.getContext("2d");ctx.fillStyle="white";ctx.fillRect(0,0,width,height);ctx.fillStyle="black";for(const [x,y] of pixels)ctx.fillRect(x,y,1,1);return canvas.toDataURL("image/png").split(",")[1];
    },{width,height,pixels}),"base64");
    const blank=await png(200,200,[]),single=await png(200,200,[[1,1]]);
    assert.equal((await visual.comparePng(page,blank,blank)).failed,false);
    assert.equal((await visual.comparePng(page,blank,single)).failed,false);
    const scattered=await png(200,200,Array.from({length:41},(_,i)=>[(i%20)*3,Math.floor(i/20)*3]));
    const fraction=await visual.comparePng(page,blank,scattered);assert(fraction.failed&&fraction.fraction>.001&&fraction.maxBlock===1);
    assert.equal((await visual.comparePng(page,blank,await png(200,200,Array.from({length:40},(_,i)=>[(i%20)*3,Math.floor(i/20)*3])))).failed,false,"exactly 0.1% passes");
    const large=await png(1000,1000,[]),block=await visual.comparePng(page,large,await png(1000,1000,Array.from({length:24},(_,i)=>[i,0])));
    assert(block.failed&&block.maxBlock===24&&block.fraction<.001);
    assert.equal((await visual.comparePng(page,large,await png(1000,1000,Array.from({length:23},(_,i)=>[i,0])))).failed,false);
    assert((await visual.comparePng(page,blank,large)).dimensions);
    fs.writeFileSync(path.join(artifacts,"selfcheck-connected-diff.png"),Buffer.from(block.diff.split(",")[1],"base64"));
    const structure={landmarks:{main:[{x:0,y:1,width:390,height:80}]},roles:[]};
    assert.deepStrictEqual(visual.structureDiff(structure,{...structure,landmarks:{main:[{x:1,y:0,width:391,height:81}]}}),[]);
    assert(visual.structureDiff(structure,{...structure,landmarks:{main:[{x:0,y:1,width:390,height:84}]}}).length);
    assert(visual.structureDiff({color:"black"},{color:"white"}).length);
    assert.throws(()=>visual.assertCueDifferences([{roles:[{id:"mark",state:"ok",cue:"Same"}]},{roles:[{id:"mark",state:"bad",cue:"Same"}]}]));
    await page.setContent('<style>body{margin:0;background:white}#opacity{width:200px;height:80px;background:black;opacity:.5;color:white;font:16px sans-serif}.oracle-ink{display:block;width:8px;height:8px;background:currentColor}</style><div id="opacity"><span>White text</span><i class="oracle-ink"></i></div>');
    const rendered=await page.screenshot();
    const oracle=await page.evaluate(async data=>{
      const img=new Image();img.src="data:image/png;base64,"+data;await img.decode();const c=document.createElement("canvas");c.width=img.width;c.height=img.height;const ctx=c.getContext("2d");ctx.drawImage(img,0,0);
      const pixel=(x,y)=>[...ctx.getImageData(x,y,1,1).data].slice(0,3),lum=rgb=>rgb.map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
      const ink=pixel(2,22),surface=pixel(150,60);return {ink,surface,ratio:(lum(ink)+.05)/(lum(surface)+.05)};
    },rendered.toString("base64"));
    assert.deepStrictEqual(oracle.ink,[255,255,255]);assert(oracle.surface.every(v=>Math.abs(v-128)<=2),JSON.stringify(oracle));assert(oracle.ratio<4.5);
    fs.writeFileSync(path.join(artifacts,"selfcheck-group-opacity.png"),rendered);
    const opacityFindings=await audits.auditContrast(page,"#opacity *");
    fs.writeFileSync(path.join(artifacts,"selfcheck-group-opacity.json"),JSON.stringify({renderedPixelOracle:oracle,auditFindings:opacityFindings},null,2)+"\n");assert(opacityFindings.length,"rendered white text on translucent black fails 4.5:1");assert(Math.abs(opacityFindings[0][2]-oracle.ratio)<.15,"audit agrees with rendered-pixel oracle");
    await page.locator("#opacity").evaluate(el=>el.style.background="linear-gradient(90deg,black,transparent)");
    await page.locator("span").evaluate(el=>el.style.opacity=".5");assert((await audits.auditContrast(page,"#opacity *")).length,"nested opacity and transparent gradient are composed");
    for(const [name,css,shouldFail] of [
      ["mixed supported/unsupported stop","background:linear-gradient(90deg,white,oklch(0.5 0 0));color:black",true],
      ["continuous gradient interior","background:linear-gradient(90deg,black,white);color:#767676",true],
      ["hard-stop hatch","background:repeating-linear-gradient(90deg,black 0 4px,white 4px 8px);color:#767676",false],
    ]){
      await page.setContent('<style>body{background:white}#sample{width:300px;height:100px;font:16px sans-serif;'+css+'}</style><div id="sample"><span>Text</span></div>');
      assert.equal((await audits.auditContrast(page,"#sample *")).length>0,shouldFail,name);
    }
    await page.setContent('<style>body{background:white}#sample{position:relative;background:white;color:black}#sample::before{content:"";position:absolute;inset:0;background:linear-gradient(black,black)}#sample span{position:relative}</style><div id="sample"><span>Black text</span></div>');
    assert((await audits.auditContrast(page,"#sample *")).length,"overlapping pseudo gradient cannot silently pass");
    await page.setContent('<style>body{margin:0;background:white}#sample{position:relative;width:300px;height:100px;background:white;color:black;font:16px sans-serif}#sample::before{content:"";position:absolute;left:250px;top:0;width:50px;height:100px;margin-left:-250px;background:linear-gradient(black,black)}#sample span{position:relative;display:inline-block;width:50px}</style><div id="sample"><span>Text</span></div>');
    assert((await audits.auditContrast(page,"#sample *")).length,"negative pseudo margin cannot be pruned as disjoint");
    await page.setContent('<style>body{margin:0;background:white}#owner{position:relative;width:300px;height:100px}#sample{margin-left:200px;width:50px;background:white;color:black}#sample::before{content:"";position:absolute;left:200px;top:0;width:50px;height:100px;background:linear-gradient(black,black)}#sample span{position:relative}</style><div id="owner"><div id="sample"><span>Text</span></div></div>');
    assert((await audits.auditContrast(page,"#sample *")).length,"pseudo containing block is an ancestor rather than its static owner");
    await page.setContent('<style>body{margin:0;background:white}#sample{position:relative;width:300px;height:100px;background:white;color:black}#sample::before{content:"";position:absolute;left:250px;top:0;width:50px;height:100px;margin:0;background:linear-gradient(black,black)}#sample span{display:inline-block;width:50px}</style><div id="sample"><span>Text</span></div>');
    assert.deepStrictEqual(await audits.auditContrast(page,"#sample *"),[],"actual-owner pseudo with plain coordinates and zero margins is provably disjoint");
    await page.setContent('<style>body{background:white;color:black}#sample::before{content:"✓ ";color:black}</style><div id="sample">Named glyph cue</div>');assert.deepStrictEqual(await audits.auditContrast(page,"#sample"),[],"flow glyph pseudo is not an unresolved overlay");
    await page.addStyleTag({content:'#sample{position:relative}#sample::before{position:absolute;left:0;top:0}'});assert.deepStrictEqual(await audits.auditContrast(page,"#sample"),[],"positioned glyph without background paint is not an unresolved overlay");
    await page.setContent('<style>body{background:white}button{color:white;background:black;width:100px;height:48px;outline:2px solid black;outline-offset:2px}</style><button>Action</button>');
    await page.keyboard.press("Tab");assert.deepStrictEqual(await audits.auditNonText(page,":focus-visible"),[],"positive-offset ring adjoins white gap and surrounding white surface");
    await page.locator("button").evaluate(el=>el.style.outlineOffset="0px");assert((await audits.auditNonText(page,":focus-visible")).length,"touching black ring fails against black button fill");
    for(const [name,owner,rule,expected] of [
      ["inset native-style indicator","relative","top:0;height:3px;background:black",false],
      ["paint covering the outside ring","relative","top:-5px;height:3px;background:white",true],
      ["transformed indicator","relative","top:0;height:3px;background:white;transform:translateY(-5px)",true],
      ["negative pseudo margin","relative","top:0;height:3px;background:white;margin-top:-5px",true],
      ["ancestor containing block","static","top:-5px;height:3px;background:white",true],
      ["unproven overflow clipping","relative","top:0;height:3px;background:black;overflow:hidden",true],
    ]){
      await page.setContent('<style>body{margin:30px;background:white}#owner{position:relative}a{position:'+owner+';display:block;width:150px;height:60px;background:white;color:black}a:focus-visible{outline:3px solid black;outline-offset:2px}a::before{content:"";position:absolute;left:8px;right:8px;'+rule+'}</style><div id="owner"><a href="#">Focused control</a></div>');
      await page.keyboard.press("Tab");assert.equal((await audits.auditNonText(page,":focus-visible")).length>0,expected,name);
      if(name==="inset native-style indicator"){
        await page.locator("#owner").evaluate(el=>el.style.overflow="hidden");
        assert((await audits.auditNonText(page,":focus-visible")).length,"ancestor overflow remains conservative");
      }
    }
    await page.setContent('<style>body{background:white;color:black}button{width:48px;height:48px;background:white;color:black}input{width:100px;height:48px;border:2px solid black}</style><main id="app-main"><button disabled aria-describedby="reason">Go</button><p id="reason">Waiting for fix</p><div data-state="stale">? Last fix</div><input aria-label="Field"></main>');
    assert.deepStrictEqual(await audits.auditContrast(page),[]);
    // The native input surface leaves own/reason glyph comparison unresolved.
    assert.deepStrictEqual(await audits.auditStateCues(page),[["button.","disabled control has no visible reason"]]);
    assert.deepStrictEqual(await audits.auditNonText(page),[]);
    await page.locator("button").evaluate(el=>{el.style.color="#aaa";});assert((await audits.auditContrast(page)).length,"disabled text is audited");
    await page.locator("button").evaluate(el=>{el.style.color="#444";el.style.opacity=".6";});assert((await audits.auditContrast(page)).length,"opacity is audited");
    await page.locator("button").evaluate(el=>{el.style.opacity="1";el.style.color="black";el.style.background="repeating-linear-gradient(45deg,white 0 4px,black 4px 8px)";});assert((await audits.auditContrast(page)).length,"worst hatch stop is audited");
    await page.locator("button").evaluate(el=>{el.removeAttribute("aria-describedby");el.style.width="44px";});assert((await audits.auditStateCues(page)).length);assert((await audits.auditTargets(page)).length);
    await page.locator("input").evaluate(el=>el.style.borderColor="#eee");assert((await audits.auditNonText(page)).length);
    await page.setContent('<div data-state-mark style="background:black;color:white">✓</div>');assert.deepStrictEqual(await audits.auditNonText(page),[],"filled state marker contrasts with surrounding surface");
    await page.locator("[data-state-mark]").evaluate(el=>el.style.background="#eee");assert((await audits.auditNonText(page)).length);
    await page.setContent('<div data-state="stale">Last fix</div>');
    await page.locator("[data-state]").evaluate(el=>el.textContent="");assert((await audits.auditStateCues(page)).some(row=>row[1].includes("state")));
    await page.setContent('<main><div class="readiness-hero" style="width:200px;height:100px">Ready</div><div style="position:fixed;left:10px;top:10px;width:40px;height:40px">Cover</div></main>');assert((await audits.auditOverlap(page)).length);
  }finally{await page.close();}
  // Full capture pipeline, with a real periodic request and a startup timer.
  const capture=await browser.newPage({viewport:{width:390,height:900}});let polls=0;
  try{
    await visual.installDeterminism(capture);
    await capture.route("http://visual.test/**",route=>{
      if(new URL(route.request().url()).pathname==="/__visual-determinism.css")return route.fulfill({contentType:"text/css",body:require("./lib/visual-provisional").CSS});
      if(new URL(route.request().url()).pathname==="/poll"){polls++;return route.fulfill({body:"{}"});}
      return route.fulfill({contentType:"text/html",body:'<main id="app-main"><time></time><span id="ready"></span></main><script>document.querySelector("time").textContent=Date.now();setTimeout(()=>document.querySelector("#ready").textContent="Ready",20);setInterval(()=>fetch("/poll"),40);</script>'});
    });
    await capture.goto("http://visual.test/");await capture.waitForFunction(()=>document.querySelector("#ready").textContent==="Ready");
    await capture.waitForRequest("**/poll");await visual.freezeCapture(capture);
    const before=polls,time=await capture.evaluate(()=>Date.now()),first=await capture.screenshot();
    await new Promise(resolve=>setTimeout(resolve,160));
    const second=await capture.screenshot();assert.equal(polls,before,"polling remains frozen");assert.equal(await capture.evaluate(()=>Date.now()),time);assert.equal(time,visual.FIXED_TIME.getTime());assert(first.equals(second),"unchanged repeated PNGs are byte-identical");
    const one=await visual.structureSnapshot(capture,["main"],{}),two=await visual.structureSnapshot(capture,["main"],{});assert.deepStrictEqual(visual.structureDiff(one,two),[]);
    await assert.rejects(visual.structureSnapshot(capture,[".missing"],{}),/Missing visible landmark/);
    let delayedDone=false;
    await capture.route("http://visual.test/delayed",async route=>{await new Promise(resolve=>setTimeout(resolve,180));delayedDone=true;await route.fulfill({body:"Settled response"});});
    await capture.evaluate(()=>{fetch("/delayed").then(response=>response.text()).then(text=>document.querySelector("#ready").textContent=text);});
    assert.equal(delayedDone,false,"delayed request is in flight at freeze entry");
    await visual.freezeCapture(capture);assert(delayedDone,"freeze drains the in-flight response");
    assert.equal(await capture.locator("#ready").textContent(),"Settled response");
    const settled=await capture.screenshot();await new Promise(resolve=>setTimeout(resolve,220));assert(settled.equals(await capture.screenshot()),"late completion cannot mutate the settled capture");
    fs.writeFileSync(path.join(artifacts,"selfcheck-repeat.png"),first);
  }finally{await capture.close();}
  assert.equal(visual.matrix("full").length,30);assert.equal(visual.matrix("ci").length,2);assert.equal(visual.matrix("full").filter(v=>visual.wantsPng(v,"ci")).length,2);
  console.log("visual-selfchecks=ok");
}

async function main(options={}){
  const policy=require("./lib/visual-provisional"),started=Date.now();
  const mode=options.mode||process.env.RTK_VISUAL_MODE||"final",profile=options.profile||process.env.RTK_VISUAL_PROFILE||"ci";
  assert(["final","provisional","foundation"].includes(mode),"unknown visual mode");
  const pendingStates=options.synthetic?false:visual.collectsPending(mode);
  const registered=options.states||(mode==="foundation"?[]:visual.collectStates(undefined,{pending:pendingStates}));
  const states=visual.statesFor(mode,registered,options);
  const references=options.references||path.join(root,"tests/visual"),mechanismChecks=options.mechanismChecks!==false;
  const update=process.env.RTK_VISUAL_UPDATE==="1",reason=(process.env.RTK_VISUAL_REASON||"").trim();
  assert(mode!=="provisional"||!update,"provisional mode rejects reference updates");
  assert(!update||reason,"Reference updates require --visual-reason with an explicit reviewable justification");
  const manifest=policy.loadManifest(mode,options,process.env,root);
  if(mode==="final")policy.validateCoverage(states,manifest);
  if(mode==="provisional")assert(states.length,"provisional descriptor inventory is empty");
  if(mode==="foundation"&&update)assert(options.synthetic===true&&path.relative(root,path.resolve(references)).startsWith(".."),"foundation cannot update repository references");
  const artifacts=path.resolve(process.env.RTK_VISUAL_ARTIFACT_DIR||"/tmp/esp-rtk-visual-artifacts");
  if(mode==="provisional"){
    const relative=path.relative(root,artifacts);
    assert(relative.startsWith("..")||path.isAbsolute(relative)||relative.startsWith(".superpowers"+path.sep),"provisional artifacts require a private directory outside the repository or under .superpowers");
  }
  fs.mkdirSync(artifacts,{recursive:true});
  const variants=visual.matrix(profile),failures=[],pending=[],records=[],cueGroups=new Map();let browser;
  const report={schema:1,mode,profile,referenceEligible:false,expected:{states:states.length,json:states.length*variants.length,png:states.length*variants.length,grayscale:states.length},pins:mode==="foundation"?{}:policy.environmentPins(root,states,manifest),records,failures};
  const pixels=states.some(state=>visual.comparesPixels(state));
  try{
    browser=await chromium.launch({headless:true});report.chromium=browser.version();
    if(mechanismChecks){await selfChecks(browser,artifacts);await require("./lib/visual-held-checks").selfChecks(browser);await require("./lib/visual-synthetic").matrixSelfChecks(main,{fullProfile:mode==="foundation"});}
    const csp=mode==="foundation"?null:policy.productionCsp(root);
    for(const state of states)for(const variant of variants){
      const caseStarted=Date.now(),{width,theme,language}=variant,key=`${state.name}@${width}-${theme}-${language}`,label=state.suite+"/"+key;
      const dir=path.join(artifacts,state.suite),baseline=path.join(references,state.suite,key),actual=path.join(dir,key);
      fs.mkdirSync(dir,{recursive:true});
      const record={label,variant,referenceEligible:false};records.push(record);
      const context=await require("./lib/visual-native-certificate").createContext(browser,{viewport:{width,height:900},deviceScaleFactor:1,locale:language==="de"?"de-DE":"en-US",timezoneId:"UTC",serviceWorkers:"block"},state.name);
      const page=await context.newPage(),errors=[],consoleErrors=[];let control={};
      page.setDefaultTimeout(5000);page.setDefaultNavigationTimeout(10000);
      page.on("pageerror",error=>errors.push(error.message));page.on("console",message=>{if(message.type()==="error")consoleErrors.push(message.text());});
      const html=fs.readFileSync(state.document==="login"?process.env.RTK_LOGIN_HTML:process.env.RTK_APP_HTML,"utf8"),mock=createMockBoard({html});
      try{
        control=await state.fixture(mock,variant)||{};
        const proof=state.assertState||control.assertState;
        assert(mode==="foundation"||typeof proof==="function","semantic assertState is required");
        const prove=async()=>{if(control.assertProducerFrozen)await control.assertProducerFrozen(page,variant,control);if(proof)await proof(page,variant,control);};
        await require("./lib/visual-native-certificate").prepare(page,state,control,html);
        await visual.installDeterminism(page,variant);
        if(state.init)await state.init(page,variant,control);if(control.init)await control.init(page,variant,control);
        const origin=state.origin||"http://local.test";
        await policy.routeLocal(page,mock,{origin,csp:csp||"",errors});
        await page.goto(origin+"/#"+state.route.replace(/^#/,""));
        if(state.document==="login")await page.waitForSelector("#v2-login-form");
        else{
          await page.waitForSelector("#app-main");
          if(state.allowBusy)assert(control.heldRequests?.length,"scoped busy readiness requires an owned held request");
          else await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")!=="true");
        }
        if(state.prepare)await state.prepare(page,variant,control);
        if(typeof state.ready==="function")await state.ready(page,variant,control);else if(state.ready)await page.waitForSelector(state.ready);
        if(control.freezeProducer)await control.freezeProducer(page,variant,control);
        await prove();await visual.freezeCapture(page,control);await prove();
        await require("./lib/visual-native-certificate").seal(page);
        record.nativeBoundaryCertificate=require("./lib/visual-native-certificate").evidence(page);
        const focusCount=await page.evaluate(()=>[...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,summary,[tabindex="0"]')].filter(node=>!node.disabled&&node.checkVisibility()).length);
        const auditStarted=Date.now();
        const findings={};record.auditTimings={};
        for(const [name,run] of [["targets",()=>audits.auditTargets(page)],["contrast",()=>audits.auditContrast(page,"body *")],["focus",()=>audits.auditFocus(page,focusCount,{nonText:true})],["nonText",()=>audits.auditNonText(page)],["stateCues",()=>audits.auditStateCues(page)],["overlap",()=>audits.auditOverlap(page)]]){
          const before=Date.now();findings[name]=await run();record.auditTimings[name]=Date.now()-before;
        }
        record.auditMs=Date.now()-auditStarted;
        await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0);});
        await prove();visual.assertCaptureBoundary(page,control);
        record.header=await policy.headerEvidence(page);findings.header=record.header.findings;
        const snapshot=await visual.structureSnapshot(page,state.landmarks,findings);
        const group=`${state.suite}/${state.route}/${width}/${theme}/${language}`;if(!cueGroups.has(group))cueGroups.set(group,[]);cueGroups.get(group).push(snapshot);
        const actualJson=Buffer.from(JSON.stringify(snapshot,null,2)+"\n");
        fs.writeFileSync(actual+".json",actualJson);
        const png=await page.screenshot({path:actual+".png",fullPage:true,animations:"disabled"});
        await prove();visual.assertCaptureBoundary(page,control);
        let grayscale;
        if(width===390&&theme==="light"&&language==="de"){
          await page.evaluate(()=>document.documentElement.setAttribute("data-visual-grayscale",""));
          grayscale=await page.screenshot({path:actual+"-grayscale.png",fullPage:true});
          await page.evaluate(()=>document.documentElement.removeAttribute("data-visual-grayscale"));
          await prove();visual.assertCaptureBoundary(page,control);
        }
        record.fonts=await page.evaluate(()=>({deviceScale:devicePixelRatio,secureContext:isSecureContext,faces:[...document.fonts].map(font=>({family:font.family,status:font.status})),stacks:[...new Set([...document.querySelectorAll("body *")].filter(el=>el.checkVisibility()).map(el=>getComputedStyle(el).fontFamily))],requests:performance.getEntriesByType("resource").filter(entry=>/\.(woff2?|ttf|otf)(\?|$)/.test(entry.name)).map(entry=>entry.name)}));
        const violations=await page.evaluate(()=>window.__visualCsp);record.consoleErrors=consoleErrors;
        const problems=[];
        for(const [audit,found] of Object.entries(findings))if(found.length)problems.push(audit+": "+JSON.stringify(found));
        if(errors.length)problems.push("page errors: "+JSON.stringify(errors));if(violations.length)problems.push("CSP: "+JSON.stringify(violations));
        problems.push(...await visual.compareCase({state,variant,mode,update,env:process.env,baseline,actualJson,png,grayscale,pending,
          comparePng:(expected,body)=>visual.comparePng(page,expected,body),
          writeDiff:(suffix,diff)=>fs.writeFileSync(actual+suffix+"-diff.png",diff)}));
        if(problems.length)throw new Error(problems.join(" | "));
        record.status="passed";
      }catch(error){record.status="failed";record.error=error.message;failures.push(label+": "+error.message);await page.screenshot({path:actual+"-failure.png",fullPage:true,timeout:3000}).catch(()=>{});}
      finally{
        try{await visual.cleanupCapture(page,control,async()=>{const cleanup=state.cleanup||control.cleanup;if(cleanup)await cleanup(page,variant,control);});}catch(error){record.cleanupError=error.message;failures.push(label+" cleanup: "+error.message);}
        await context.close();record.wallMs=Date.now()-caseStarted;
      }
    }
    for(const snapshots of cueGroups.values())try{visual.assertCueDifferences(snapshots);}catch(error){failures.push(error.message);}
  }catch(error){failures.push("visual runner: "+error.stack);}
  finally{if(browser)try{await browser.close();}catch(error){failures.push("browser close: "+error.message);}}
  if(update){
    const {publishReferences,writeUpdateReport}=require("./lib/visual-references"),updateReport={...report,reason,pixels,files:[],registeredStates:states.map(state=>state.suite+"/"+state.name)};
    const reportFile=path.join(artifacts,"update-report.json");
    if(!failures.length)publishReferences(pending,reportFile,updateReport);else writeUpdateReport(reportFile,{...updateReport,status:"validation-failed"});
  }
  report.wallMs=Date.now()-started;const times=records.map(item=>item.wallMs).sort((a,b)=>a-b);report.p95Ms=times[Math.max(0,Math.ceil(times.length*.95)-1)]||0;
  fs.writeFileSync(path.join(artifacts,"visual-report.json"),JSON.stringify(report,null,2)+"\n");
  assert.deepStrictEqual(failures,[],"Visual regression failures");
  console.log(`visual-${mode}: states=${states.length}; profile=${profile}; variants=${states.length*variants.length}; referenceEligible=false`);
  console.log(mode==="final"?"visual=ok":`visual-${mode}=ok`);
}

if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={main,selfChecks};
