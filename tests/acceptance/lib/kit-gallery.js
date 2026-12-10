// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./mock-board");
const pendingNames=["kit.catalogue","kit.sheet","kit.confirm","kit.sheet-blocked"];
function galleryFixture(mock,html,{fontsMissing=false}={}){
  const template=fs.readFileSync(path.join(process.cwd(),"tests/acceptance/fixtures/kit-gallery.html"),"utf8"),translations=JSON.stringify(JSON.parse(fs.readFileSync(path.join(process.cwd(),"tests/fixtures/m3_kit_gallery.json"),"utf8"))).replace(/</g,"\\u003c"),original=mock.fixture;
  return route=>{
    const url=new URL(route.request().url());
    if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:html.replace("</body>",'<script type="application/json" id="kit-gallery-dictionary">'+translations+"</script>"+template+"</body>")});
    if(url.pathname==="/app.js"){
      const source=fs.readFileSync(path.join(process.cwd(),"app.js"),"utf8"),anchor='addEventListener("hashchange",()=>renderRoute());';
      assert.equal(source.split(anchor).length,2,"gallery pre-99 bootstrap anchor is unique");
      const hook='window.__kit={ui,h,modal,shell,store,liveDialogChecks,iconButton,dismissFeedback,feedback:()=>feedbackItems.slice(),setLive:live=>{noteLiveAttempt();noteLiveAnswer(live);store.set({live});}};return;';
      return route.fulfill({contentType:"application/javascript",body:source.replace(anchor,hook+anchor)});
    }
    if(url.pathname.startsWith("/fonts/")){
      const file=path.join(process.cwd(),"fonts",path.basename(url.pathname));
      if(!fontsMissing&&/^[a-zA-Z0-9._-]+\.woff2$/.test(path.basename(url.pathname))&&fs.existsSync(file))return route.fulfill({contentType:"font/woff2",body:fs.readFileSync(file)});
      return route.fulfill({status:404,body:""});
    }
    return original(route);
  };
}
function createGalleryMock(html,options){const mock=createMockBoard({html});mock.fixture=galleryFixture(mock,html,options);return mock;}
function renderGallery(){
  const translations=JSON.parse(document.querySelector("#kit-gallery-dictionary").textContent),{ui,h,shell}=window.__kit,t=en=>RtkI18n.getLanguage()==="de"?translations[en]||en:en,root=document.querySelector("#kit-template").content.cloneNode(true).firstElementChild;
  document.querySelector("#app-main").replaceChildren(root);document.querySelector("#app-main").setAttribute("aria-busy","false");document.querySelector("#app").setAttribute("aria-busy","false");
  const owner=new AbortController();shell.beginRoute({view:"measure",path:"measure",root:"measure",params:{}},owner.signal);
  shell.setHeader({kind:"root",title:t("Components"),end:null,signal:owner.signal});
  root.querySelector("#kit-title").textContent=t("Component gallery");root.querySelector("#kit-reference-phase").textContent=t("4 visual states pending font decision and Integrator reference approval");
  const grid=root.querySelector(".kit-gallery-grid"),refs={owner,t},group=(name,title,...nodes)=>{const card=ui.card();card.dataset.demo=name;card.append(ui.sectionLabel(title),...nodes);grid.append(card);return card;},row=(...nodes)=>h("div",{class:"gallery-row"},...nodes),reason=t("Waiting for receiver data"),states=["ok","fail","warn","off","stale","na","busy"];
  group("marks",t("State marks"),...states.map(state=>row(...[22,24,26].map(size=>ui.stateMark(state,{size})),h("span",{textRaw:RtkI18n.t("kit.state."+state)}))));
  refs.badge=ui.badge("neutral",t("Profile differs"));group("badges",t("Badges"),row(refs.badge,...["warn","critical","info"].map(kind=>ui.badge(kind,t("Profile differs")))));
  refs.metric=ui.metric(t("Horizontal accuracy"),t("0.012 m"));refs.heldMetric=ui.metric(t("Horizontal accuracy"),t("0.012 m"),{live:true,held:true,state:"stale",note:t("previous · 12 s ago")});group("metric",t("Metrics"),refs.metric,refs.heldMetric,ui.metric(t("Last position"),"12 s",{state:"stale"}),ui.metric(t("Height"),null,{state:"na"}));
  group("hero",t("Hero tiles"),...["ok","critical","neutral","stale"].map(state=>ui.heroTile({state,title:t("Measurement status"),detail:RtkI18n.t("kit.state."+({critical:"fail",neutral:"na"}[state]||state))})));
  refs.list=ui.listRow({title:t("Example project"),sub:t("A long descriptive list row"),onActivate:()=>{},badge:ui.badge("info","12")});refs.listLog={main:0,menu:0};
  refs.menuRow=ui.listRow({title:t("Example project"),sub:t("A long descriptive list row"),menu:{onActivate:()=>{refs.listLog.menu++;}},onActivate:()=>{refs.listLog.main++;},signal:owner.signal});
  refs.targetRow=ui.listRow({title:t("Target 12"),sub:t("Point on the north edge"),mark:"off",value:t("119.9 m"),status:{text:t("Open · next"),kind:"off"},chevron:false,onActivate:()=>{},signal:owner.signal});
  refs.blockedRow=ui.listRow({title:t("Archived project"),disabled:true,reason,menu:{label:t("Actions for archived project"),onActivate:()=>{refs.listLog.menu++;}},onActivate:()=>{},signal:owner.signal});
  refs.listGroup=ui.card({list:true,content:[refs.menuRow,refs.targetRow,refs.blockedRow]});
  group("list",t("List rows"),refs.list,ui.listRow({title:t("Project link"),sub:"/#projects",href:"/#projects"}),refs.listGroup);
  refs.segmented=ui.segmented({label:t("Method"),value:"a",options:[{value:"a",label:t("Survey")},{value:"b",label:t("Route")},{value:"c",label:t("Unavailable"),disabled:true,reason}],onChange:()=>{}});refs.modeSwitch=ui.segmented({label:t("Mode"),value:"measure",options:[{value:"measure",label:t("Measure")},{value:"stake",label:t("Stakeout"),count:t("11 open")}],onChange:()=>{}});refs.methodGrid=ui.segmented({label:t("Method"),columns:2,value:"a",options:[{value:"a",label:t("Survey")},{value:"b",label:t("Route")},{value:"c",label:t("Average"),count:t("window 5")},{value:"d",label:t("Single point")}],onChange:()=>{}});group("segmented",t("Segments"),refs.segmented,refs.modeSwitch,refs.methodGrid);
  refs.switch=ui.switchRow({label:t("Keep screen awake"),sub:t("This browser only"),checked:false,onChange:()=>{}});group("switch",t("Switch rows"),refs.switch,ui.switchRow({label:t("Keep screen awake"),checked:true}),ui.switchRow({label:t("Keep screen awake"),checked:false,disabled:true,reason}));
  refs.field=ui.field({label:t("Name"),value:"Example",name:"example"});group("fields",t("Fields"),refs.field,ui.field({label:t("Changed field"),value:"Draft",changed:true}),refs.secret=ui.field({label:t("Password"),secret:true,stored:true}),ui.field({label:t("Disabled field"),disabled:true,reason,value:"—"}),ui.field({label:t("Choice"),value:"a",options:[{value:"a",label:t("Example")},{value:"b",label:t("Alternative")}]}),ui.field({label:t("Notes"),multiline:true,value:t("Example notes")}));
  refs.callout=ui.callout("info",t("New measurements use this setting."),{action:{label:t("Details"),onActivate:()=>{}},onDismiss:()=>{}});group("callout",t("Callouts"),refs.callout,ui.callout("warn",reason));
  refs.button=ui.button("primary",{label:t("Save"),onActivate:()=>{}});refs.button.dataset.galleryAction="test";refs.busy=ui.button("primary",{label:t("Saving"),onActivate:()=>new Promise(resolve=>refs.completeBusy=resolve)});group("buttons",t("Buttons"),refs.busy,row(refs.button,ui.button("secondary",{label:t("Secondary"),size:52}),ui.button("danger",{label:t("Delete"),size:54}),ui.button("text",{label:t("Details")})),ui.button("primary",{label:t("Record line"),subtitle:t("route only"),size:54}),refs.reasonButton=ui.button("primary",{label:t("Save"),subtitle:t("route only"),disabled:true,reason}));
  refs.progressButton=ui.button("primary",{label:t("Measuring"),subtitle:t("running · 3/5"),onActivate:()=>{}});
  group("actions",t("Action layouts"),...['1:1','1:2','56/1fr/56'].map(layout=>ui.actionBar(layout,...(layout==='56/1fr/56'?["‹",t("Capture"),"›"]:[t("Cancel"),t("Capture")]).map(label=>ui.button("secondary",{label})))),ui.actionBar("1:2",ui.button("secondary",{label:t("Cancel")}),refs.progressButton));
  refs.capture=ui.captureStrip({state:"ok",title:t("Point saved"),detail:t("0.012 m"),action:{label:t("Undo · 6 s"),onActivate:()=>{}}});group("capture",t("Capture strip"),refs.capture,ui.captureStrip({state:"fail",title:t("Point rejected"),detail:reason}));
  refs.steps=ui.stepList([{id:"a",state:"done",title:t("Internet")},{id:"b",state:"active",title:t("Connect"),detail:reason},{id:"c",state:"pending",title:t("Receive corrections")},{id:"d",state:"fail",title:t("Measurement approval"),detail:reason}]);group("steps",t("Step list"),refs.steps);
  refs.progress=ui.progress({label:t("Measurement"),value:40});group("progress",t("Progress"),refs.progress,ui.progress({label:t("Waiting"),indeterminate:true}),ui.progress({label:t("Capacity"),value:60,variant:"capacity"}));
  refs.samples=ui.sampleStrip([{id:"a",state:"ok",number:1,value:t("0.012 m"),status:"FIX"},{id:"b",state:"fail",number:2,value:t("0.2 m"),status:"FLOAT"},{id:"c",state:"busy",number:3,status:t("running")}]);group("samples",t("Samples"),refs.samples);
  refs.tabsPanels=[t("Lines panel"),t("Points panel"),t("Stakeout panel")].map(text=>h("p",{text}));
  refs.tabs=ui.tabs({label:t("Project sections"),value:"a",items:[{id:"a",label:t("Lines"),count:"3",panel:refs.tabsPanels[0]},{id:"b",label:t("Points"),count:"12",mark:"warn",panel:refs.tabsPanels[1]},{id:"c",label:t("Stakeout"),panel:refs.tabsPanels[2]}],onChange:id=>refs.tabsChanged&&refs.tabsChanged(id),beforeChange:id=>refs.tabsGate?refs.tabsGate(id):true,signal:owner.signal});
  refs.linkTabs=ui.tabs({label:t("Project views"),value:"a",items:[{id:"a",label:t("Projects"),href:"/#kit-tabs/a"},{id:"b",label:t("Archive"),href:"/#kit-tabs/b"}],signal:owner.signal});group("tabs",t("Tabs"),refs.tabs,...refs.tabsPanels,refs.linkTabs);
  refs.disclosure=ui.disclosure({title:t("Why not?"),sub:t("2 conditions open"),badge:ui.badge("warn",t("2 open")),content:h("p",{text:t("Each open condition is listed with its cause.")}),signal:owner.signal});
  refs.disclosureOpen=ui.disclosure({title:t("Conditions"),sub:t("Measurement approval"),mark:"fail",open:true,content:[ui.stepList([{id:"a",state:"done",title:t("Internet")},{id:"d",state:"fail",title:t("Measurement approval"),detail:reason}]),ui.button("secondary",{label:t("Details"),onActivate:()=>{}})],signal:owner.signal});
  group("disclosure",t("Disclosures"),refs.disclosure,refs.disclosureOpen);
  refs.jumpLog=[];refs.jumpField=ui.field({label:t("Name"),value:"Example",name:"jump-draft"});
  const jumpItems=[["a",t("Connection")],["b",t("Display")],["c",t("Receiver")],["d",t("Storage")],["e",t("Updates")]];
  refs.jumpSections=jumpItems.map(([id,label])=>h("section",{id:"kit-jump-"+id,class:"gallery-jump-section"},h("h3",{text:label}),h("p",{text:t("Section body text.")}),id==="b"?refs.jumpField:null));
  refs.jump=ui.jumpBar({label:t("Sections"),value:"a",items:jumpItems.map(([id,label],index)=>({id,label,target:refs.jumpSections[index]})),onJump:id=>refs.jumpLog.push("j:"+id),onCurrent:id=>refs.jumpLog.push("c:"+id),signal:owner.signal});
  group("jump",t("Jump bar"),h("div",{class:"gallery-jump"},refs.jump,h("div",{class:"gallery-jump-body"},...refs.jumpSections)));
  refs.gateHero=ui.heroTile({state:"critical",title:t("Not ready"),detail:t("2 open")});
  refs.gateMetrics=[[t("Horizontal"),t("0.012 m")],[t("Vertical"),t("0.021 m")],[t("Age"),t("2 s")]].map(([name,value])=>ui.metric(name,value,{live:true,state:"fail"}));
  refs.gateSteps=ui.stepList([]);
  refs.gateDisclosure=ui.disclosure({title:t("Why not?"),sub:t("2 open"),mark:"fail",open:true,content:refs.gateSteps,signal:owner.signal});
  refs.setGate=state=>{
    const ready=state==="ready",held=state==="held",names=[t("Internet"),t("Corrections"),t("Accuracy"),t("Freshness"),t("Approval"),t("Storage")];
    refs.gateHero.update({state:ready?"ok":held?"stale":"critical",title:ready?t("Ready"):held?t("Holding"):t("Not ready"),detail:ready?t("All met"):held?t("Last value"):t("2 open")});
    refs.gateMetrics.forEach((metric,index)=>metric.update(index===0&&held?{held:true,state:"stale",note:t("previous · waiting for GST")}:{held:false,note:null,state:ready?"ok":held?"stale":"fail"}));
    refs.gateSteps.update({steps:names.map((title,index)=>({id:index,title,state:ready||index<2?"done":index===2?"fail":"pending"}))});
    refs.gateDisclosure.update({title:ready?t("All 6 met"):t("Why not?"),sub:ready?t("6 of 6"):t("2 open"),mark:ready?"ok":"fail"});
  };refs.setGate("blocked");
  group("gate",t("Gate card"),ui.card({content:[refs.gateHero,h("div",{class:"gallery-gate-metrics"},...refs.gateMetrics),refs.gateDisclosure]}));
  refs.dropLog=[];
  refs.drop=ui.dropZone({label:t("Choose a file"),hint:t("GeoJSON or CSV"),accept:".geojson,.json,.csv",onFile:file=>refs.dropLog.push(file.name),signal:owner.signal});
  refs.dropBlocked=ui.dropZone({label:t("Choose a file"),hint:t("GeoJSON or CSV"),accept:".geojson",disabled:true,reason:t("Open a project first"),onFile:file=>refs.dropLog.push("blocked:"+file.name),signal:owner.signal});
  group("drop",t("Drop zone"),refs.drop,refs.dropBlocked);
  refs.busy.click();
  refs.openSheet=()=>ui.sheet({title:t("Example sheet"),description:t("Actual native dialog"),submit:null,fields:[{name:"name",label:t("Name"),value:t("Example")}],signal:owner.signal,content:ui.metric(t("Accuracy"),t("0.012 m"))});
  refs.openConfirm=()=>ui.confirm({title:t("Delete example?"),consequences:[t("Recorded example data is removed."),t("This action cannot be undone.")],confirmLabel:t("Delete"),danger:true,signal:owner.signal});
  refs.openBlocked=()=>ui.sheet({title:t("Waiting"),submit:t("Save"),disabled:true,reason,signal:owner.signal});
  group("sheets",t("Native sheets and confirmation"),ui.button("secondary",{label:t("Open sheet"),onActivate:refs.openSheet}),ui.button("danger",{label:t("Open confirmation"),onActivate:refs.openConfirm}));
  window.__gallery=refs;
}
function openGalleryState(name){const g=window.__gallery;g.dialog=name==="kit.confirm"?g.openConfirm():name==="kit.sheet-blocked"?g.openBlocked():g.openSheet();}
function visualCandidate(name){return {name,route:"measure",landmarks:name==="kit.catalogue"?["#kit-gallery","#app-main"]:["#kit-gallery","dialog[open]","dialog[open] .sheet-actions"],fixture:mock=>{const html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8");mock.fixture=galleryFixture(mock,html);},prepare:async page=>{await page.evaluate(renderGallery);if(name!=="kit.catalogue")await page.evaluate(openGalleryState,name);},ready:name==="kit.catalogue"?"#kit-gallery":"dialog[open]"};}
module.exports={createGalleryMock,renderGallery,openGalleryState,pendingVisualStates:pendingNames.map(visualCandidate)};
