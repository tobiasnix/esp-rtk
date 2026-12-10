// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const audits=require("./lib/audits"),{createGalleryMock,renderGallery,openGalleryState,pendingVisualStates:gallerySeeds}=require("./lib/kit-gallery");
const {lifecycleChecks}=require("./lib/kit-lifecycle");
const {externalReasonChecks}=require("./lib/kit-external-reason");
const redesign=require("./lib/kit-redesign");
const visualStates=[],pendingVisualStates=require("./lib/visual-measure-gallery").states(gallerySeeds);
const visual=require("./lib/visual");
async function inspect(page,label){
  audits.assertLayout(await audits.layoutAudit(page),label);
  const findings={},language=await page.evaluate(()=>RtkI18n.getLanguage());
  for(const [name,run] of Object.entries({targets:audits.auditTargets,contrast:page=>audits.auditContrast(page,"body *"),nonText:audits.auditNonText,stateCues:audits.auditStateCueText,overlap:audits.auditOverlap,jumpPlacement:audits.auditJumpPlacement,minFont:page=>audits.auditMinFontSize(page,{scope:"#kit-gallery *,dialog[open] *"}),disabledReason:page=>audits.auditDisabledReason(page,"#kit-gallery *,dialog[open] *"),locale:page=>audits.auditLocaleText(page,language,"#kit-gallery *,dialog[open] *")})){findings[name]=await run(page);assert.deepStrictEqual(findings[name],[],label+" "+name);}
  return findings;
}
async function behavior(page){
  await externalReasonChecks(page);
  await redesign.segmentedChecks(page);
  await redesign.tabsChecks(page);
  await redesign.disclosureChecks(page);
  await redesign.jumpBarChecks(page);
  // S1 fix wave C2: the keyboard focus ring of tabs and jump-bar buttons stays inside their scroller's clip box.
  for(const width of [390,1280]){
    await page.setViewportSize({width,height:900});
    // R-58 item 7: also the last item, which the scroller scrolls to its far edge when focused.
    for(const [scroller,item] of [["tabs","[role=tab]"],["jump","button"],["tabs","[role=tab]:last-of-type"],["jump","button:last-of-type"]]){
      await page.evaluate(([scroller,item])=>{const node=window.__gallery[scroller];node.scrollIntoView({block:"center"});node.scrollLeft=0;node.querySelector(item).focus();},[scroller,item]);
      await page.keyboard.press("Shift");
      const ring=await page.evaluate(([scroller,item])=>{const box=window.__gallery[scroller],node=document.activeElement,style=getComputedStyle(node),grow=(Number.parseFloat(style.outlineWidth)||0)+(Number.parseFloat(style.outlineOffset)||0),r=node.getBoundingClientRect(),b=box.getBoundingClientRect(),clip=getComputedStyle(box).overflowX!=="visible";
        const outer={left:r.left-grow,right:r.right+grow,top:r.top-grow,bottom:r.bottom+grow},inner={left:b.left+box.clientLeft,top:b.top+box.clientTop,right:b.left+box.clientLeft+box.clientWidth,bottom:b.top+box.clientTop+box.clientHeight};
        return{visible:node.matches(":focus-visible"),style:style.outlineStyle,inside:!clip||outer.left>=inner.left-.5&&outer.right<=inner.right+.5&&outer.top>=inner.top-.5&&outer.bottom<=inner.bottom+.5,outer,inner};},[scroller,item]);
      assert(ring.visible&&ring.style!=="none"&&ring.inside,"focus ring inside the "+scroller+" scroller at "+width+" "+JSON.stringify(ring));
    }
  }
  // S1 fix wave C4: in forced colours the current page, the active jump item and the progress fill keep a visible system-colour cue.
  await page.emulateMedia({forcedColors:"active"});
  const forced=await page.evaluate(()=>{document.activeElement.blur();const g=window.__gallery,cue=node=>{if(!node)return"missing";const style=getComputedStyle(node);return style.outlineStyle!=="none"&&Number.parseFloat(style.outlineWidth)>0?"outline":"none";},nav=[...document.querySelectorAll('.primary-nav [aria-current="page"],.mobile-nav [aria-current="page"]')].find(node=>node.checkVisibility()),fill=g.progress.querySelector(".kit-progress-value"),track=g.progress.querySelector(".kit-progress-track");
    return{nav:nav?cue(nav):"none-current",jump:cue(g.jump.querySelector('[aria-current="location"]'))+"/"+cue(g.jump.querySelector('button:not([aria-current])')),fill:getComputedStyle(fill).backgroundColor!==getComputedStyle(track).backgroundColor};});
  await page.emulateMedia({forcedColors:"none"});
  assert.deepStrictEqual(forced,{nav:"outline",jump:"outline/none",fill:true},"forced colours "+JSON.stringify(forced));
  // S1 fix wave C3: the jump bar sticks to the top below 500 px height, where the shell header flows (same boundary as the shell).
  for(const [height,top] of [[499,"0px"],[450,"0px"],[500,null]]){await page.setViewportSize({width:390,height});const got=await page.evaluate(()=>getComputedStyle(window.__gallery.jump).top);if(top)assert.equal(got,top,"jump bar top at "+height);else assert.notEqual(got,"0px","jump bar under the header at "+height);}
  await page.setViewportSize({width:390,height:900});
  await redesign.listRowChecks(page);
  await redesign.buttonReasonChecks(page);
  await redesign.heldMetricChecks(page);
  await redesign.gateCompositionChecks(page);
  await redesign.dropZoneChecks(page);
  await redesign.inlineFloorChecks(page);
  await redesign.auditSelfTests(page);
  await redesign.sheetPlacementChecks(page);
  const identity=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,g=window.__gallery,results=[];
    Object.assign(g,{mark:document.querySelector('[data-demo="marks"] .kit-mark'),card:document.querySelector('[data-demo="marks"]'),sectionLabel:document.querySelector('[data-demo="marks"] h2'),hero:document.querySelector('.kit-hero'),actionBar:document.querySelector('.kit-actions')});
    for(const [name,node] of Object.entries(g).filter(([,value])=>value instanceof Element&&typeof value.update==="function")){
      const before=[...node.querySelectorAll("*")];let records=0;const observer=new MutationObserver(list=>records+=list.length);observer.observe(node,{subtree:true,attributes:true,childList:true,characterData:true});
      node.update({...node.kitModel()});node.update({...node.kitModel()});await Promise.resolve();observer.disconnect();results.push({name,records,same:before.every((value,index)=>value===[...node.querySelectorAll("*")][index])});
    }
    let called="";g.button.update({onActivate:()=>called="old"});g.button.update({onActivate:()=>called="new"});g.button.click();
    const calloutCue=g.callout.innerText;g.callout.update({kind:"warn"});const cueChanged=g.callout.innerText!==calloutCue;
    let nested="";const spec={label:"Use",onActivate:()=>nested="old"};g.capture.update({action:spec});g.capture.update({action:{...spec,onActivate:()=>nested="new"}});g.capture.querySelector("button").click();
    let secretRejected=false;try{ui.field({label:"Secret",secret:true,stored:true,value:0});}catch(_error){secretRejected=true;}
    const controller=new AbortController(),dead=ui.button("secondary",{label:"Owned",signal:controller.signal,onActivate:()=>called="stale"});document.querySelector("#kit-gallery").append(dead);controller.abort();dead.click();const before=dead.textContent;dead.update({label:"Late",signal:new AbortController().signal,onActivate:()=>called="stale"});dead.click();const blocked=dead.textContent===before;dead.remove();
    const field=g.field,input=field.input;input.focus();input.value="unsaved";input.setSelectionRange(2,3);field.update({label:"Draft name",changed:true});
    return {results,called,nested,blocked,secretRejected,cueChanged,inputKept:field.input===input&&input.value==="unsaved"&&input.selectionStart===2&&document.activeElement===input};
  });
  // #119 Task 1.2: a stored secret carries the kit word as its placeholder; the note below holds only help and reason.
  const storedInside=await page.evaluate(()=>{
    const {ui}=window.__kit,host=document.querySelector("#kit-gallery"),note=field=>{const id=field.input.getAttribute("aria-describedby"),el=id&&document.getElementById(id);return el&&!el.hidden?el.innerText:null;};
    const a=ui.field({label:"Secret",secret:true,stored:true,placeholder:"x"}),b=ui.field({label:"Secret",secret:true,stored:true,reason:"Locked"}),c=ui.field({label:"Secret",secret:true,stored:true,help:"Help"}),d=ui.field({label:"Plain",stored:true,placeholder:"y"}),e=ui.field({label:"Secret",secret:true,stored:true});
    host.append(a,b,c,d,e);const out={word:RtkI18n.t("kit.stored"),a:[a.input.placeholder,note(a)],b:[b.input.placeholder,note(b)],c:[c.input.placeholder,note(c)],d:[d.input.placeholder,note(d)]};
    a.update({stored:false});e.update({stored:false});out.off=[a.input.placeholder,e.input.placeholder];
    out.thrown=false;try{ui.field({label:"Secret",secret:true,stored:true,value:"x"});}catch(_error){out.thrown=true;}
    const rgb=value=>value.match(/[\d.]+/g).map(Number),lum=([r,g,b])=>{const f=v=>{v/=255;return v<=0.03928?v/12.92:((v+0.055)/1.055)**2.4;};return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b);};
    const background=node=>{for(;node;node=node.parentElement){const value=rgb(getComputedStyle(node).backgroundColor);if(value.length<4||value[3]>0)return value;}return [255,255,255];};
    const field=ui.field({label:"Secret",secret:true,stored:true}),theme=RtkI18n.getTheme();host.append(field);out.contrast={};
    for(const name of ["light","dark","high-contrast"]){RtkI18n.setTheme(name);const fg=lum(rgb(getComputedStyle(field.input,"::placeholder").color)),bg=lum(background(field.input));out.contrast[name]=(Math.max(fg,bg)+0.05)/(Math.min(fg,bg)+0.05);}
    RtkI18n.setTheme(theme);for(const node of [a,b,c,d,e,field])node.remove();return out;
  });
  assert.deepStrictEqual([storedInside.a,storedInside.b,storedInside.c,storedInside.d,storedInside.off,storedInside.thrown],
    [[storedInside.word,null],[storedInside.word,"Locked"],[storedInside.word,"Help"],["y",storedInside.word],["x",""],true],"stored secret inside the field");
  for(const [name,ratio] of Object.entries(storedInside.contrast))assert(ratio>=4.5,"stored placeholder contrast "+name+" "+ratio.toFixed(2));
  assert(identity.results.length>=30);for(const result of identity.results)assert(result.records===0&&result.same,"unchanged identity "+JSON.stringify(result));assert.equal(identity.called,"new");assert.equal(identity.nested,"new");assert(identity.blocked&&identity.inputKept&&identity.secretRejected&&identity.cueChanged);
  const radios=page.locator('[data-demo="segmented"] [role=radio]');await radios.first().focus();await page.keyboard.press("ArrowRight");assert.equal(await radios.nth(1).getAttribute("aria-checked"),"true");await page.keyboard.press("ArrowRight");assert.equal(await radios.first().getAttribute("aria-checked"),"true");await page.keyboard.press("End");assert(await radios.nth(1).evaluate(node=>node===document.activeElement));
  // S1 fix wave C1: the check mark is decorative; a checked option is named by its label only.
  const checked=page.locator('[data-demo="segmented"] [role=radio][aria-checked=true]').first(),checkedLabel=await checked.evaluate(node=>[...node.children].filter(child=>!child.matches(".kit-mark")).map(child=>child.textContent).filter(Boolean).join(" ").trim());
  assert(await page.locator('[data-demo="segmented"]').getByRole("radio",{name:checkedLabel,exact:true,checked:true}).count()>=1,"checked radio named by its label only: "+checkedLabel);
  assert.equal(await checked.locator(".kit-mark").getAttribute("aria-hidden"),"true","decorative check mark");
  const switcher=page.locator('[data-demo="switch"] [role=switch]').first();await switcher.focus();await page.keyboard.press("Space");assert.equal(await switcher.getAttribute("aria-checked"),"true");
  await page.evaluate(()=>{const g=window.__gallery;g.resolveBusy=null;g.button.update({onActivate:()=>new Promise(resolve=>g.resolveBusy=resolve)});g.button.click();g.button.update({disabled:true,reason:"Still blocked"});});assert(await page.locator('[data-gallery-action="test"]').isDisabled());
  await page.evaluate(async()=>{window.__gallery.resolveBusy();await new Promise(resolve=>setTimeout(resolve,0));});assert(await page.locator('[data-gallery-action="test"]').isDisabled(),"post-settle preserves explicit disabled state");
  const modal=await page.evaluate(()=>{const {ui,h}=window.__kit,g=window.__gallery;g.opener=g.field.input;g.opener.focus();g.dialog=ui.sheet({title:"Native sheet",submit:null,className:"why-sheet",historyReuse:false,content:h("p",{textRaw:"Sheet body"}),onCreate:(dialog,refs)=>{window.__preconnect=!dialog.isConnected;}});return {native:g.dialog instanceof HTMLDialogElement,preconnect:window.__preconnect,history:g.dialog.dataset.historyBound};});assert(modal.native&&modal.preconnect);
  await page.waitForSelector("dialog.why-sheet[open]");await page.keyboard.press("Escape");await page.waitForFunction(()=>!document.querySelector("dialog[open]"));assert(await page.evaluate(()=>document.activeElement===window.__gallery.opener));
  await page.evaluate(()=>{const g=window.__gallery;g.dialog=g.openConfirm();});await page.waitForSelector("dialog.kit-destructive[open]");assert(await page.locator("dialog li").count()>=2);await page.evaluate(()=>window.__gallery.dialog.update({confirmLabel:"Confirm deletion"}));assert.equal(await page.locator("dialog button[type=submit]").innerText(),"Confirm deletion");await page.locator("dialog button[type=submit]").click();assert.equal(await page.evaluate(()=>window.__gallery.dialog.result),true);
  await page.evaluate(()=>{const {ui}=window.__kit,g=window.__gallery;g.sheetOwner=new AbortController();g.dialog=ui.sheet({title:"Owned sheet",submit:null,signal:g.sheetOwner.signal});g.background=document.querySelectorAll('[data-demo="fields"] input')[1];g.sheetOwner.abort();g.background.focus();});await page.waitForFunction(()=>!document.querySelector("dialog[open]"));assert(await page.evaluate(()=>document.activeElement===window.__gallery.background),"aborted sheet does not steal background focus");
  await page.evaluate(()=>{const k=window.__kit,g=window.__gallery;g.live={current_fix:{qual:4,stale:false,fix_seq:1},current_quality:{accepted:true},system:{uptime_sec:120}};k.setLive(g.live);g.dialog=k.ui.sheet({title:"Freshness guard",submit:"Save",requiresFix:true,signal:g.owner.signal});});
  await page.waitForSelector("dialog[open]");assert(!await page.locator("dialog button[type=submit]").isDisabled());
  await page.evaluate(()=>{const g=window.__gallery;window.__kit.setLive({...g.live,current_fix:{qual:4,stale:true,fix_seq:2,fix_age_ms:15000}});});assert(await page.locator("dialog button[type=submit]").isDisabled());assert((await page.locator("dialog button[type=submit]").getAttribute("aria-describedby")).includes("kit-guard-"));await inspect(page,"stale modal guard");
  await page.evaluate(()=>{const g=window.__gallery;window.__kit.setLive({...g.live,current_fix:{qual:4,stale:false,fix_seq:3}});});assert(!await page.locator("dialog button[type=submit]").isDisabled());await page.evaluate(async()=>{const g=window.__gallery;g.dialog.close("cancel");await g.dialog.result;});
  const chain=await page.evaluate(async()=>{const g=window.__gallery,steps=[{id:"warn",state:"pending",markState:"warn",title:"Warning"},{id:"cause",state:"fail",title:"First failure"},{id:"later",state:"fail",title:"Second failure"}];g.steps.update({steps,activeId:"cause"});const current=g.steps.querySelector('[aria-current="step"]'),mark=g.steps.querySelector('.kit-mark[data-state="warn"]');let records=0;const live=g.steps.querySelector('[aria-live]'),observer=new MutationObserver(list=>records+=list.length);observer.observe(live,{subtree:true,childList:true,characterData:true});g.steps.update({steps:steps.map(step=>({...step,detail:"Updated detail"})),activeId:"cause"});await Promise.resolve();observer.disconnect();return {current:current.dataset.state,cause:current.innerText.includes(RtkI18n.t("kit.cause")),causes:[...g.steps.querySelectorAll("li small")].filter(node=>!node.hidden).length,mark:!!mark,records};});assert.deepStrictEqual(chain,{current:"fail",cause:true,causes:1,mark:true,records:0});
  const mark=page.locator('[data-demo="marks"] .kit-mark').first(),beforeFont=await mark.screenshot();
  const missingFont=page.waitForResponse(response=>response.url().endsWith("/fonts/kit-missing.woff2"));await page.addStyleTag({content:'@font-face{font-family:KitMissing;src:url(/fonts/kit-missing.woff2)}#kit-font-probe{font-family:KitMissing}'});await page.evaluate(()=>{const probe=document.createElement("p");probe.id="kit-font-probe";probe.textContent="Font fallback";document.body.append(probe);});assert.equal((await missingFont).status(),404);await page.evaluate(()=>document.fonts.ready);assert(beforeFont.equals(await mark.screenshot()),"stateMark pixels remain identical when font requests404");await page.evaluate(()=>document.querySelector("#kit-font-probe").remove());
  const reusable=await page.evaluate(async()=>{const {ui,h}=window.__kit,g=window.__gallery;history.pushState({rtkSheet:true},"",location.href);const original=history.pushState;let pushes=0;history.pushState=function(...args){pushes++;return original.apply(this,args);};let action=0;const control=ui.button("danger",{label:"Cancel measurement",onActivate:()=>action++}),progress=ui.progress({label:"Running",value:20}),dialog=ui.sheet({title:"Running",submit:null,content:progress,actions:[control],className:"why-sheet",historyReuse:true,signal:g.owner.signal});await Promise.resolve();control.focus();dialog.update({title:"Still running"});progress.update({value:30});const kept=control.isConnected&&document.activeElement===control;control.click();dialog.dispose();await dialog.result;history.pushState=original;return {pushes,kept,action,closed:!dialog.open,progressKept:progress.querySelector('[aria-valuenow="30"]')!==null};});assert.deepStrictEqual(reusable,{pushes:0,kept:true,action:1,closed:true,progressKept:true});
  await page.evaluate(()=>{window.__kitShifts=[];window.__kitShiftObserver=new PerformanceObserver(list=>window.__kitShifts.push(...list.getEntries().map(entry=>entry.value)));window.__kitShiftObserver.observe({type:"layout-shift"});});
  await page.locator('[data-demo="metric"]').scrollIntoViewIfNeeded();await page.evaluate(async()=>{const g=window.__gallery,dec=text=>RtkI18n.getLanguage()==="de"?text.replace(".",","):text;for(let i=0;i<10;i++){g.metric.update({value:dec("0.0"+String(10+i)+" m")});g.progress.update({value:40+i});g.samples.update({samples:[{id:"a",state:i%2?"warn":"ok",value:dec("0.012 m"),status:"FIX"},{id:"b",state:"fail",value:dec("0.200 m"),status:"FLOAT"},{id:"c",state:"busy",status:"running"}]});await new Promise(requestAnimationFrame);}await new Promise(requestAnimationFrame);});const shift=await page.evaluate(()=>{window.__kitShiftObserver.disconnect();return window.__kitShifts.reduce((a,b)=>a+b,0);});assert(shift<.01,"10 real live updates CLS="+shift);
  await page.evaluate(()=>{const {ui}=window.__kit;window.__negative=ui.button("secondary",{label:"Broken"});window.__negative.style.minHeight="44px";window.__negative.style.height="44px";document.querySelector("#app-main").prepend(window.__negative);});assert((await audits.auditTargets(page)).length);await page.evaluate(()=>window.__negative.remove());
}
async function main(){
  const {chromium}=require("playwright"),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),artifactRoot=process.env.RTK_KIT_ARTIFACT_DIR||"/tmp/esp-rtk-kit-artifacts";fs.mkdirSync(artifactRoot,{recursive:true});const artifacts=fs.mkdtempSync(path.join(artifactRoot,"matrix-"));
  const browser=await chromium.launch({headless:true});let checked=0;
  try{
    for(const language of ["de","en"])for(const theme of ["light","dark","high-contrast"]){
      const mock=createGalleryMock(html),page=await browser.newPage({viewport:{width:390,height:900},locale:language==="de"?"de-DE":"en-US",reducedMotion:"reduce"}),errors=[];page.on("pageerror",error=>errors.push(error.message));
      try{
        await page.addInitScript(([language,theme])=>{localStorage.setItem("rtk-language",language);localStorage.setItem("rtk-theme",theme);},[language,theme]);await page.route("http://local.test/**",mock.fixture);await page.goto("http://local.test/");await page.evaluate(renderGallery);await page.evaluate(()=>document.fonts.ready);
        assert.deepStrictEqual(await page.evaluate(()=>Object.keys(window.__kit.ui).sort()),["stateMark","badge","card","tabs","disclosure","jumpBar","dropZone","sectionLabel","metric","heroTile","listRow","segmented","switchRow","field","callout","button","actionBar","captureStrip","sheet","confirm","stepList","progress","sampleStrip"].sort());
        const progressPaint=await page.locator('.kit-progress:not([data-indeterminate]) .kit-progress-value').evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).backgroundImage));assert(progressPaint.every(image=>theme==="high-contrast"?image.includes("repeating-linear-gradient"):image==="none"),"progress paint follows semantic theme roles");
        assert.equal(await page.locator("[data-demo]").count(),21,"every component family has a real gallery group");
        for(const width of [320,360,390,480,1280]){await page.setViewportSize({width,height:900});const label=`${width}-${theme}-${language}`;const checks=await inspect(page,label);fs.writeFileSync(path.join(artifacts,label+".json"),JSON.stringify(await visual.structureSnapshot(page,["#kit-gallery"],checks,{roles:await audits.stateCueTextRoles(page)}),null,2));assert.deepStrictEqual(await audits.auditFocus(page,5,{nonText:true}),[],label+" focus");await page.evaluate(()=>{document.activeElement?.blur();scrollTo(0,0);});await page.screenshot({path:path.join(artifacts,label+".png"),fullPage:true,animations:"disabled"});
          for(const state of pendingVisualStates.slice(1)){await page.evaluate(openGalleryState,state.name);await page.waitForSelector("dialog[open]");const checks=await inspect(page,label+" "+state.name);fs.writeFileSync(path.join(artifacts,state.name+"-"+label+".json"),JSON.stringify(await visual.structureSnapshot(page,["dialog[open]"],checks,{roles:await audits.stateCueTextRoles(page)}),null,2));const unchanged=await page.evaluate(async()=>{const node=window.__gallery.dialog;let count=0;const observer=new MutationObserver(list=>count+=list.length);observer.observe(node,{attributes:true,subtree:true,childList:true,characterData:true});node.update({...node.kitModel()});await Promise.resolve();observer.disconnect();return count;});assert.equal(unchanged,0,"unchanged native modal update");assert.deepStrictEqual(await audits.auditFocus(page,3,{nonText:true}),[],label+" dialog focus");await page.screenshot({path:path.join(artifacts,state.name+"-"+label+".png")});await page.evaluate(async()=>{const g=window.__gallery;g.dialog.close("cancel");await g.dialog.result;});}checked++;}
        if(language==="de"&&theme==="light"){fs.writeFileSync(path.join(artifacts,"lifecycle.json"),JSON.stringify(await lifecycleChecks(page),null,2));await behavior(page);}
        await page.evaluate(renderGallery);
        await page.addStyleTag({content:"#kit-gallery{filter:grayscale(1)}"});await page.screenshot({path:path.join(artifacts,theme+"-"+language+"-grayscale.png"),fullPage:true});assert.deepStrictEqual(errors,[]);
      }catch(error){await page.screenshot({path:path.join(artifacts,"failure.png"),fullPage:true});fs.writeFileSync(path.join(artifacts,"failure.html"),await page.content());throw error;}finally{await page.close();}
    }
  }finally{await browser.close();}
  assert.equal(checked,30);
  const expected=[];
  for(const language of ["de","en"])for(const theme of ["light","dark","high-contrast"]){
    expected.push(theme+"-"+language+"-grayscale.png");
    for(const width of [320,360,390,480,1280])for(const name of ["",...pendingVisualStates.slice(1).map(state=>state.name+"-")])for(const suffix of ["png","json"])expected.push(name+`${width}-${theme}-${language}.`+suffix);
  }
  assert.equal(expected.filter(name=>name.endsWith(".png")).length,126);assert.equal(expected.filter(name=>name.endsWith(".json")).length,120);
  for(const file of expected)assert(fs.statSync(path.join(artifacts,file)).size>0,"missing actual gallery artifact "+file);
  const report=JSON.stringify({run:path.basename(artifacts),matrix:checked,openedModalVariants:checked*3,artifactFiles:expected,pendingVisualReferences:pendingVisualStates.map(item=>item.name),referencePhase:"PENDING font decision and Integrator approval; not accepted references"},null,2);
  fs.writeFileSync(path.join(artifacts,"result.json"),report);fs.writeFileSync(path.join(artifactRoot,"result.json"),report);
  console.log("NOTICE: pending visual references="+pendingVisualStates.length+" ("+pendingVisualStates.map(item=>item.name).join(",")+"); font decision and Integrator approval required");
  console.log("kit-matrix="+checked+"; pending-visual-count="+pendingVisualStates.length+"; pending="+pendingVisualStates.map(item=>item.name).join(","));console.log("kit=ok");
}
module.exports={visualStates,pendingVisualStates,main};
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
