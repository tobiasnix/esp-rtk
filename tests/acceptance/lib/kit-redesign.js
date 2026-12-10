// SPDX-License-Identifier: AGPL-3.0-only
// Behaviour checks for the redesign kit extensions (#109), run against the real gallery.
const assert=require("assert"),audits=require("./audits");

async function segmentedChecks(page){
  const shape=await page.evaluate(()=>{
    const g=window.__gallery,t=g.t,counts=[...document.querySelectorAll('[data-demo="segmented"] [role=radio] .kit-count')].map(node=>node.innerText).filter(Boolean),
      grid=g.methodGrid,columns=getComputedStyle(grid).gridTemplateColumns.split(" ").length,
      heights=[...grid.querySelectorAll("[role=radio]")].map(node=>node.getBoundingClientRect().height),
      named=g.modeSwitch.querySelectorAll("[role=radio]")[1].innerText.includes(t("11 open"));
    return {counts,columns,minHeight:Math.min(...heights),named,marker:grid.getAttribute("data-columns")};
  });
  assert.equal(shape.counts[0],await page.evaluate(()=>window.__gallery.t("11 open")),"count rendered inside the radio");
  assert(shape.named,"count is part of the radio's name");
  assert.equal(shape.columns,2,"columns:2 gives two grid columns");
  assert.equal(shape.marker,"2");
  assert(shape.minHeight>=47.5,"grid targets stay at least 48 px high");
  const guard=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,0)),owner=new AbortController();
    let questions=0,answer=null,calls=0;
    const seg=ui.segmented({label:"Guard",value:"measure",signal:owner.signal,options:[{value:"measure",label:"A"},{value:"stake",label:"B"}],
      beforeChange:()=>new Promise(resolve=>{questions++;answer=resolve;}),onChange:()=>calls++});
    document.querySelector("#kit-gallery").append(seg);
    const [first,second]=seg.querySelectorAll("[role=radio]"),checked=()=>first.getAttribute("aria-checked")==="true"?"measure":"stake";
    second.click();second.click();await settle();
    const pendingIgnored=questions===1;
    answer(false);await settle();
    const refused=checked(),refusedCalls=calls;
    second.click();await settle();answer(true);await settle();
    const accepted=checked(),acceptedCalls=calls,openQuestions=questions;
    first.click();await settle();owner.abort();answer(true);await settle();
    const afterAbort=checked(),callsAfterAbort=calls;
    let thrown="";const failing=ui.segmented({label:"Throws",value:"measure",options:[{value:"measure",label:"A"},{value:"stake",label:"B"}],beforeChange:()=>{throw Error("refused by owner");}});
    document.querySelector("#kit-gallery").append(failing);failing.querySelectorAll("[role=radio]")[1].click();await settle();thrown=failing.querySelectorAll("[role=radio]")[0].getAttribute("aria-checked");
    seg.remove();failing.remove();
    return {refused,calls:refusedCalls,pendingIgnored,accepted,acceptedCalls,openQuestions,afterAbort,callsAfterAbort,thrown};
  });
  assert.deepStrictEqual(guard,{refused:"measure",calls:0,pendingIgnored:true,accepted:"stake",acceptedCalls:1,openQuestions:2,afterAbort:"stake",callsAfterAbort:1,thrown:"true"});
  // an approval that arrives after the option was disabled or removed is dropped without an unhandled rejection
  const stale=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,20)),rejections=[],listen=event=>rejections.push(event.reason&&event.reason.code||"rejected");addEventListener("unhandledrejection",listen);
    let answer=null,calls=0;const options=[{value:"a",label:"A"},{value:"b",label:"B"}];
    const seg=ui.segmented({label:"Stale",value:"a",options,beforeChange:()=>new Promise(resolve=>{answer=resolve;}),onChange:()=>calls++});document.querySelector("#kit-gallery").append(seg);
    seg.querySelectorAll("[role=radio]")[1].click();await settle();seg.update({options:[options[0],{value:"b",label:"B",disabled:true,reason:"Locked"}]});answer(true);await settle();
    const disabled=seg.querySelectorAll("[role=radio]")[0].getAttribute("aria-checked");
    seg.querySelectorAll("[role=radio]")[0].click();seg.update({options:[options[0]]});await settle();
    const result={disabled,calls,rejections:rejections.slice()};removeEventListener("unhandledrejection",listen);seg.remove();return result;
  });
  assert.deepStrictEqual(stale,{disabled:"true",calls:0,rejections:[]});
  // a newer selection invalidates every older pending approval
  const newer=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,20)),changes=[];let answer=null;
    const seg=ui.segmented({label:"Newer",value:"a",options:[{value:"a",label:"A"},{value:"b",label:"B"},{value:"c",label:"C"}],beforeChange:()=>new Promise(resolve=>{answer=resolve;}),onChange:value=>changes.push(value)});document.querySelector("#kit-gallery").append(seg);
    seg.querySelectorAll("[role=radio]")[1].click();await settle();seg.update({beforeChange:null});seg.querySelectorAll("[role=radio]")[2].click();await settle();answer(true);await settle();
    const result={changes,value:seg.kitModel().value};seg.remove();return result;
  });
  assert.deepStrictEqual(newer,{changes:["c"],value:"c"});
}

async function tabsChecks(page){
  const aria=await page.evaluate(()=>{
    const node=window.__gallery.tabs,tabs=[...node.querySelectorAll("[role=tab]")],panels=tabs.map(tab=>document.getElementById(tab.getAttribute("aria-controls")));
    return {tablist:node.getAttribute("role")==="tablist"?1:0,tabs:tabs.length,selected:tabs.map(tab=>tab.getAttribute("aria-selected")),tabindex:tabs.map(tab=>tab.getAttribute("tabindex")),
      controls:panels.every(Boolean),labelled:panels.every((panel,index)=>panel.getAttribute("role")==="tabpanel"&&panel.getAttribute("aria-labelledby")===tabs[index].id),hiddenPanels:panels.filter(panel=>panel.hidden).length,
      count:tabs[0].querySelector(".kit-count").innerText,mark:!!tabs[1].querySelector('.kit-mark[data-state="warn"]')};
  });
  assert.deepStrictEqual(aria,{tablist:1,tabs:3,selected:["true","false","false"],tabindex:["0","-1","-1"],controls:true,labelled:true,hiddenPanels:2,count:"3",mark:true});
  // manual activation: arrows move focus only; Enter and Space activate; Home/End jump
  const tabs=page.locator('[data-demo="tabs"] [role=tablist]').first().locator("[role=tab]");
  await page.evaluate(()=>{const g=window.__gallery;g.tabsLog=[];g.tabsChanged=id=>g.tabsLog.push(id);});
  await tabs.nth(0).focus();await page.keyboard.press("ArrowRight");
  const afterArrow=await page.evaluate(()=>({selected:window.__gallery.tabs.kitModel().value,focused:document.activeElement===window.__gallery.tabs.tabFor("b")}));
  await page.keyboard.press("Enter");await page.waitForFunction(()=>window.__gallery.tabs.kitModel().value==="b");
  await page.keyboard.press("End");const afterEnd=await page.evaluate(()=>({selected:window.__gallery.tabs.kitModel().value,focused:document.activeElement===window.__gallery.tabs.tabFor("c")}));
  await page.keyboard.press("Home");await page.keyboard.press("Space");await page.waitForFunction(()=>window.__gallery.tabs.kitModel().value==="a");
  assert.deepStrictEqual({afterArrow,afterEnd,log:await page.evaluate(()=>window.__gallery.tabsLog)},{afterArrow:{selected:"a",focused:true},afterEnd:{selected:"b",focused:true},log:["b","a"]});
  // change guard: refusal keeps the selection, one open question, late approval after abort does nothing
  const guard=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,0)),owner=new AbortController();let questions=0,answer=null,changes=0;
    const node=ui.tabs({label:"Guard",value:"a",signal:owner.signal,items:[{id:"a",label:"A"},{id:"b",label:"B"},{id:"c",label:"C"}],beforeChange:()=>new Promise(resolve=>{questions++;answer=resolve;}),onChange:()=>changes++});
    document.querySelector("#kit-gallery").append(node);
    node.tabFor("b").click();node.tabFor("c").click();await settle();const asked=questions;answer(false);await settle();
    const refused=node.kitModel().value;node.tabFor("b").click();await settle();answer(true);await settle();const accepted=node.kitModel().value;
    node.tabFor("c").click();await settle();owner.abort();answer(true);await settle();const late=node.kitModel().value,calls=changes;node.remove();
    return {asked,refused,accepted,late,calls};
  });
  assert.deepStrictEqual(guard,{asked:1,refused:"a",accepted:"b",late:"b",calls:1});
  const stale=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,20)),rejections=[],listen=event=>rejections.push(event.reason&&event.reason.code||"rejected");addEventListener("unhandledrejection",listen);
    let answer=null,calls=0;const items=[{id:"a",label:"A"},{id:"b",label:"B"}];
    const node=ui.tabs({label:"Stale",value:"a",items,beforeChange:()=>new Promise(resolve=>{answer=resolve;}),onChange:()=>calls++});document.querySelector("#kit-gallery").append(node);
    node.tabFor("b").click();await settle();node.update({items:[items[0]]});answer(true);await settle();
    const result={value:node.kitModel().value,calls,rejections:rejections.slice()};removeEventListener("unhandledrejection",listen);node.remove();return result;
  });
  assert.deepStrictEqual(stale,{value:"a",calls:0,rejections:[]});
  const supersede=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,20)),changes=[];let answer=null;
    const items=[{id:"a",label:"A"},{id:"b",label:"B"},{id:"c",label:"C"}],node=ui.tabs({label:"Newer",value:"a",items,beforeChange:()=>new Promise(resolve=>{answer=resolve;}),onChange:id=>changes.push(id)});document.querySelector("#kit-gallery").append(node);
    node.tabFor("b").click();await settle();node.update({beforeChange:null});node.tabFor("c").click();await settle();answer(true);await settle();
    const newer={changes:changes.slice(),value:node.kitModel().value};
    node.update({value:"a",beforeChange:()=>new Promise(resolve=>{answer=resolve;})});changes.length=0;
    node.tabFor("b").click();await settle();node.update({items:[items[0],{...items[1],disabled:true},items[2]]});answer(true);await settle();
    const disabled={changes:changes.slice(),value:node.kitModel().value};node.remove();return {newer,disabled};
  });
  assert.deepStrictEqual(supersede,{newer:{changes:["c"],value:"c"},disabled:{changes:[],value:"a"}});
  // link tabs: +0 history entries, the hash is replaced once; a selected link tab neither navigates nor scrolls
  const links=await page.evaluate(async()=>{
    const g=window.__gallery,settle=()=>new Promise(resolve=>setTimeout(resolve,50)),original=history.pushState;let pushes=0,changes=0;
    history.pushState=function(...args){pushes++;return original.apply(this,args);};
    const swallow=event=>event.stopImmediatePropagation();addEventListener("hashchange",swallow,{capture:true});
    const before=history.length,hash=location.hash,selected=g.linkTabs.tabFor("a"),other=g.linkTabs.tabFor("b");
    g.linkTabs.update({onChange:()=>changes++});
    const click=new MouseEvent("click",{bubbles:true,cancelable:true}),space=new KeyboardEvent("keydown",{key:" ",bubbles:true,cancelable:true});
    selected.dispatchEvent(click);selected.dispatchEvent(space);await settle();
    const selectedLink={prevented:click.defaultPrevented&&space.defaultPrevented,hash:location.hash,onChangeCalls:changes};
    other.click();await settle();
    const result={selectedLink,hrefDelta:history.length-before,pushes,hash:location.hash,selected:g.linkTabs.kitModel().value};
    removeEventListener("hashchange",swallow,{capture:true});history.pushState=original;history.replaceState(history.state,"",location.pathname+location.search+hash);g.linkTabs.update({value:"a"});
    return result;
  });
  assert.deepStrictEqual(links,{selectedLink:{prevented:true,hash:"",onChangeCalls:0},hrefDelta:0,pushes:0,hash:"#kit-tabs/b",selected:"b"});
  const moved=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,50)),swallow=event=>event.stopImmediatePropagation(),hash=location.hash;addEventListener("hashchange",swallow,{capture:true});
    const node=ui.tabs({label:"Moved",value:"a",items:[{id:"a",label:"A",href:"/#kit-tabs/a"},{id:"b",label:"B",href:"/#kit-tabs/old"}]});document.querySelector("#kit-gallery").append(node);
    node.update({items:[{id:"a",label:"A",href:"/#kit-tabs/a"},{id:"b",label:"B",href:"/#kit-tabs/new"}]});
    const attribute=node.tabFor("b").getAttribute("href");node.tabFor("b").click();await settle();
    const result={attribute,hash:location.hash};removeEventListener("hashchange",swallow,{capture:true});history.replaceState(history.state,"",location.pathname+location.search+hash);node.remove();return result;
  });
  assert.deepStrictEqual(moved,{attribute:"/#kit-tabs/new",hash:"#kit-tabs/new"},"a replaced item refreshes its URL");
  // selected cue is not colour only; targets stay at least 48 px even for one-character labels
  const cue=await page.evaluate(()=>{
    const {ui}=window.__kit,node=ui.tabs({label:"Cue",value:"a",items:[{id:"a",label:"A"},{id:"b",label:"B"}]});document.querySelector("#kit-gallery").append(node);
    const read=tab=>{const style=getComputedStyle(tab),rect=tab.getBoundingClientRect();return {underline:parseFloat(style.borderBottomWidth),weight:Number(style.fontWeight),width:rect.width,height:rect.height};};
    const result={selected:read(node.tabFor("a")),other:read(node.tabFor("b"))};node.remove();return result;
  });
  assert(cue.selected.underline>=2&&cue.selected.weight>=600,"selected tab shows underline and weight");
  assert(cue.other.underline<2&&cue.other.weight<600,"unselected tab shows only the hairline");
  assert(cue.selected.width>=47.5&&cue.other.width>=47.5&&cue.selected.height>=47.5,"one-character tabs keep 48 px targets");
  // overflow: eight tabs at 320 px scroll inside the tablist; other overflow containers are still reported
  await page.setViewportSize({width:320,height:900});
  const overflow=await page.evaluate(()=>{
    const {ui}=window.__kit,node=ui.tabs({label:"Many",value:"t0",items:Array.from({length:8},(_,index)=>({id:"t"+index,label:"Section "+index,count:String(index)}))});
    document.querySelector("#kit-gallery").append(node);window.__manyTabs=node;
    return {scrolls:node.scrollWidth>node.clientWidth,page:document.documentElement.scrollWidth};
  });
  assert.deepStrictEqual(overflow,{scrolls:true,page:320});
  audits.assertLayout(await audits.layoutAudit(page),"eight tabs at 320 px");
  await page.evaluate(()=>{window.__manyTabs.remove();const bad=document.createElement("div");bad.id="kit-negative-overflow";bad.style.width="100px";bad.style.overflowX="auto";const wide=document.createElement("span");wide.style.display="block";wide.style.width="300px";wide.textContent="x";bad.append(wide);document.querySelector("#kit-gallery").append(bad);});
  const negative=await audits.layoutAudit(page);await page.evaluate(()=>document.querySelector("#kit-negative-overflow").remove());await page.setViewportSize({width:390,height:900});
  assert.equal(negative.spill.length,1,"overflow outside kit scroll containers is still reported");
}

async function disclosureChecks(page){
  await page.evaluate(()=>{const g=window.__gallery;g.toggles=[];g.disclosure.update({onToggle:open=>g.toggles.push(open)});});
  const native=await page.evaluate(()=>{const node=window.__gallery.disclosure;return {details:node instanceof HTMLDetailsElement,summaryHeight:node.summary.getBoundingClientRect().height>=47.5,marker:getComputedStyle(node.summary).listStyleType==="none"||getComputedStyle(node.summary).display==="flex",chevronHidden:node.summary.querySelector(".kit-chevron").getAttribute("aria-hidden")==="true"};});
  assert.deepStrictEqual(native,{details:true,summaryHeight:true,marker:true,chevronHidden:true});
  const summary=page.locator('[data-demo="disclosure"] summary').first();
  await summary.focus();await page.keyboard.press("Enter");await page.waitForFunction(()=>window.__gallery.toggles.length===1);
  await page.keyboard.press("Space");await page.waitForFunction(()=>window.__gallery.toggles.length===2);
  assert.deepStrictEqual(await page.evaluate(()=>window.__gallery.toggles),[true,false],"onToggle once per toggle");
  const history=await page.evaluate(async()=>{
    const g=window.__gallery,before=history.length,original=history.pushState;let pushes=0,hashes=0;history.pushState=function(...args){pushes++;return original.apply(this,args);};
    const count=()=>hashes++;addEventListener("hashchange",count);g.disclosure.summary.click();await new Promise(resolve=>setTimeout(resolve,30));g.disclosure.summary.click();await new Promise(resolve=>setTimeout(resolve,30));
    removeEventListener("hashchange",count);history.pushState=original;return {delta:history.length-before,hashchanges:hashes,pushes};
  });
  assert.deepStrictEqual(history,{delta:0,hashchanges:0,pushes:0});
  // live updates keep a user-opened disclosure open, keep focus and touch no content
  const live=await page.evaluate(async()=>{
    const g=window.__gallery,node=g.disclosure;node.summary.click();await new Promise(resolve=>setTimeout(resolve,30));node.summary.focus();
    let records=0;const observer=new MutationObserver(list=>records+=list.length);observer.observe(node.body,{subtree:true,attributes:true,childList:true,characterData:true});
    for(let index=0;index<10;index++){node.update({sub:"Live "+index});await new Promise(resolve=>setTimeout(resolve,0));}
    observer.disconnect();return {open:node.open,focusKept:document.activeElement===node.summary,bodyMutations:records};
  });
  assert.deepStrictEqual(live,{open:true,focusKept:true,bodyMutations:0});
  // a live update in the same task as the click must neither undo it nor swallow its notification
  const race=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,calls=[],node=ui.disclosure({title:"Race",content:h("p",{text:"x"}),onToggle:open=>calls.push(open)});document.querySelector("#kit-gallery").append(node);
    node.summary.click();node.update({sub:"live"});await new Promise(resolve=>setTimeout(resolve,50));
    const opened={open:node.open,calls:calls.slice()};node.summary.click();node.update({sub:"again"});await new Promise(resolve=>setTimeout(resolve,50));
    const result={opened,closed:{open:node.open,calls:calls.slice()}};node.remove();return result;
  });
  assert.deepStrictEqual(race,{opened:{open:true,calls:[true]},closed:{open:false,calls:[true,false]}});
  const control=await page.evaluate(async()=>{
    const {ui}=window.__kit,g=window.__gallery,node=g.disclosure,settle=()=>new Promise(resolve=>setTimeout(resolve,30));
    const before=g.toggles.length;node.update({open:false});await settle();const closed=!node.open,programmatic=g.toggles.length-before;
    const owner=new AbortController(),calls=[],owned=ui.disclosure({title:"Owned",content:document.createElement("p"),onToggle:open=>calls.push(open),signal:owner.signal});
    document.querySelector("#kit-gallery").append(owned);owner.abort();owned.summary.click();await settle();const afterAbort=calls.length;owned.remove();
    let missing="";try{ui.disclosure({sub:"x"});}catch(error){missing=error.code;}
    node.update({sub:window.__gallery.t("2 conditions open")});
    return {closed,programmaticCalls:programmatic,afterAbort,missing};
  });
  assert.deepStrictEqual(control,{closed:true,programmaticCalls:0,afterAbort:0,missing:"disclosure-title"});
  const cue=await page.evaluate(()=>{const node=window.__gallery.disclosureOpen;return {open:node.open,mark:node.summary.querySelector('.kit-mark[data-state="fail"]')!==null,body:node.body.querySelectorAll("li").length,focusTarget:node.body.querySelector("button")!==null};});
  assert.deepStrictEqual(cue,{open:true,mark:true,body:2,focusTarget:true});
}


async function jumpBarChecks(page){
  const shape=await page.evaluate(()=>{const bar=window.__gallery.jump,buttons=[...bar.querySelectorAll("button")],rects=buttons.map(button=>button.getBoundingClientRect());
    return {anchors:bar.querySelectorAll("a").length,buttons:buttons.length,current:bar.querySelectorAll("[aria-current]").length,minHeight:rects.every(rect=>rect.height>=47.5),minWidth:rects.every(rect=>rect.width>=47.5),nav:bar.tagName};});
  assert.deepStrictEqual(shape,{anchors:0,buttons:5,current:1,minHeight:true,minWidth:true,nav:"NAV"});
  // a jump aligns the section under the header (and the horizontal bar), moves focus, writes no history
  for(const [width,height] of [[390,900],[1280,900],[360,900],[844,390]]){
    await page.setViewportSize({width,height});
    await page.evaluate(()=>scrollTo(0,0));await page.waitForFunction(()=>window.__gallery.jump.kitModel().value==="a");
    await page.evaluate(()=>{const g=window.__gallery;g.jumpLog.length=0;g.jumpHistory={before:history.length,pushes:0,original:history.pushState};history.pushState=function(...args){g.jumpHistory.pushes++;return g.jumpHistory.original.apply(this,args);};});
    await page.locator('[data-demo="jump"] [data-jump="c"]').click();
    await page.evaluate(()=>new Promise(resolve=>{let last=-1,stable=0;const step=()=>{stable=scrollY===last?stable+1:0;last=scrollY;stable>=5?resolve():requestAnimationFrame(step);};step();}));
    const jump=await page.evaluate(()=>{
      const g=window.__gallery;history.pushState=g.jumpHistory.original;
      // whatever stays stuck over the content: a sticky or fixed header and the horizontal bar
      const header=document.querySelector(".app-header"),stuck=node=>["sticky","fixed"].includes(getComputedStyle(node).position),bar=g.jump,top=document.getElementById("kit-jump-c").getBoundingClientRect().top;
      const covered=Math.max(0,stuck(header)?header.getBoundingClientRect().bottom:0,getComputedStyle(bar).flexDirection==="row"?bar.getBoundingClientRect().bottom:0);
      return {focused:document.activeElement.id,calls:g.jumpLog.slice(),historyDelta:history.length-g.jumpHistory.before,pushes:g.jumpHistory.pushes,current:g.jump.kitModel().value,visible:top>=covered-1,close:top<=covered+40,top,covered};
    });
    assert.deepStrictEqual({...jump,top:undefined,covered:undefined},{focused:"kit-jump-c",calls:["j:c"],historyDelta:0,pushes:0,current:"c",visible:true,close:true,top:undefined,covered:undefined},`jump at ${width}x${height}: ${jump.top} vs ${jump.covered}`);
  }
  await page.setViewportSize({width:390,height:900});
  // wheel scrolling moves aria-current and calls onCurrent; a programmatic jump shows no intermediate section
  const observe=await page.evaluate(async()=>{
    const g=window.__gallery,seen=[];scrollTo(0,0);await new Promise(resolve=>setTimeout(resolve,100));g.jump.update({value:"a"});g.jumpLog.length=0;
    const observer=new MutationObserver(()=>{const current=g.jump.querySelector("[aria-current]");seen.push(current&&current.dataset.jump);});observer.observe(g.jump,{subtree:true,attributes:true,attributeFilter:["aria-current"]});
    g.jump.querySelector('[data-jump="e"]').click();await new Promise(resolve=>setTimeout(resolve,1200));observer.disconnect();
    return {seen:[...new Set(seen)],calls:g.jumpLog.slice(),current:g.jump.kitModel().value};
  });
  assert.deepStrictEqual(observe,{seen:["e"],calls:["j:e"],current:"e"},"programmatic jump does not flicker");
  await page.evaluate(()=>{const g=window.__gallery;scrollTo(0,0);g.jumpLog.length=0;});await page.waitForFunction(()=>window.__gallery.jump.kitModel().value==="a");
  const delta=await page.evaluate(()=>{const target=document.getElementById("kit-jump-d").getBoundingClientRect().top+scrollY;return Math.round(target-scrollY-40);});
  await page.mouse.move(100,400);await page.mouse.wheel(0,delta);
  await page.waitForFunction(()=>window.__gallery.jump.kitModel().value==="d");
  assert.deepStrictEqual(await page.evaluate(()=>({calls:window.__gallery.jumpLog.filter(item=>item.startsWith("c:")).slice(-1),aria:window.__gallery.jump.querySelector("[aria-current]").dataset.jump})),{calls:["c:d"],aria:"d"});
  // a bar built detached and mounted later tracks scrolling; resize recomputes the line; an aborted owner is silent
  await page.evaluate(()=>{
    const {ui,h}=window.__kit,host=h("div"),owner=new AbortController(),log=[];window.__life={host,owner,log};
    const sections=["s1","s2","s3","s4"].map(id=>h("section",{id:"life-"+id},h("p",{text:id})));sections.forEach(section=>{section.style.minHeight="800px";});
    const bar=ui.jumpBar({label:"Life",value:"s1",items:sections.map((section,index)=>({id:"s"+(index+1),label:"S"+(index+1),target:section})),onCurrent:id=>log.push(id),signal:owner.signal});
    window.__life.bar=bar;host.append(...sections);document.querySelector("#kit-gallery").append(host);host.prepend(bar);
    scrollTo(0,sections[1].getBoundingClientRect().top+scrollY-10);
  });
  await page.waitForFunction(()=>window.__life.bar.kitModel().value==="s2");
  await page.setViewportSize({width:1280,height:900});
  const afterResize=await page.evaluate(async()=>{
    const life=window.__life,section=document.getElementById("life-s3");scrollTo(0,section.getBoundingClientRect().top+scrollY-parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)-1);
    await new Promise(resolve=>setTimeout(resolve,150));return life.bar.kitModel().value;
  });
  assert.equal(afterResize,"s3");
  const silent=await page.evaluate(async()=>{
    const life=window.__life;life.owner.abort();const before=life.log.length;scrollTo(0,document.getElementById("life-s1").getBoundingClientRect().top+scrollY);await new Promise(resolve=>setTimeout(resolve,150));
    const result={afterAbortCalls:life.log.length-before,current:life.bar.kitModel().value};life.host.remove();scrollTo(0,0);delete window.__life;return result;
  });
  assert.deepStrictEqual(silent,{afterAbortCalls:0,current:"s3"});
  await page.setViewportSize({width:390,height:900});
  // a jump keeps user input and asks nothing
  const keep=await page.evaluate(async()=>{
    const g=window.__gallery,input=g.jumpField.input;input.value="unsaved";input.dispatchEvent(new Event("input",{bubbles:true}));
    g.jump.querySelector('[data-jump="e"]').click();await new Promise(resolve=>setTimeout(resolve,100));g.jump.querySelector('[data-jump="b"]').click();await new Promise(resolve=>setTimeout(resolve,100));
    return {value:input.value,dialogs:document.querySelectorAll("dialog[open]").length};
  });
  assert.deepStrictEqual(keep,{value:"unsaved",dialogs:0});
  // narrow screens scroll the bar horizontally, wide screens stack it
  const layout=await page.evaluate(()=>{const bar=window.__gallery.jump;return {direction:getComputedStyle(bar).flexDirection,sticky:getComputedStyle(bar).position};});
  assert.deepStrictEqual(layout,{direction:"row",sticky:"sticky"});
  await jumpLifecycleChecks(page);
}

async function jumpLifecycleChecks(page){
  const cleanup=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,log=[],add=window.addEventListener,remove=window.removeEventListener;
    const live=()=>log.filter(item=>item==="add").length-log.filter(item=>item==="remove").length;
    window.addEventListener=function(type,...rest){if(type==="scroll"||type==="resize")log.push("add");return add.call(this,type,...rest);};
    window.removeEventListener=function(type,...rest){if(type==="scroll"||type==="resize")log.push("remove");return remove.call(this,type,...rest);};
    try{
      const target=h("section");document.querySelector("#kit-gallery").append(target);const items=[{id:"a",label:"A",target}];
      let code="";try{ui.jumpBar({label:"x",value:"a",items:[{id:"a",label:"A",target:null}]});}catch(error){code=error.code;}
      const afterInvalid=live(),dead=new AbortController();dead.abort();ui.jumpBar({label:"x",value:"a",items,signal:dead.signal});const afterAborted=live();
      const signal=new AbortController().signal,counts={add:0,remove:0},addSignal=signal.addEventListener.bind(signal),removeSignal=signal.removeEventListener.bind(signal);
      signal.addEventListener=(type,...rest)=>{if(type==="abort")counts.add++;return addSignal(type,...rest);};signal.removeEventListener=(type,...rest)=>{if(type==="abort")counts.remove++;return removeSignal(type,...rest);};
      const bar=ui.jumpBar({label:"x",value:"a",items,signal}),registered=live();bar.dispose();target.remove();
      return {code,afterInvalid,afterAborted,registered,released:live(),abortCallbacks:[counts.add,counts.remove]};
    }finally{window.addEventListener=add;window.removeEventListener=remove;}
  });
  assert.deepStrictEqual(cleanup,{code:"jump-target",afterInvalid:0,afterAborted:0,registered:2,released:0,abortCallbacks:[1,1]});
  // scroll work is coalesced into one frame and stops with the owner
  const frames=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))),owner=new AbortController(),host=h("div"),section=h("section");let reads=0;
    const rect=section.getBoundingClientRect.bind(section);section.getBoundingClientRect=()=>{reads++;return rect();};host.append(section);document.querySelector("#kit-gallery").append(host);
    const bar=ui.jumpBar({label:"x",value:"a",items:[{id:"a",label:"A",target:section}],signal:owner.signal});host.prepend(bar);
    for(let index=0;index<20;index++)window.dispatchEvent(new Event("scroll"));await frame();const burst=reads;
    owner.abort();for(let index=0;index<5;index++)window.dispatchEvent(new Event("scroll"));await frame();
    const result={burst,afterAbort:reads-burst};host.remove();return result;
  });
  assert.deepStrictEqual(frames,{burst:1,afterAbort:0});
  // a frame that never fires before the post-jump timer must still be cancelled by dispose, and no timer may survive
  const late=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,pending=new Map(),raf=window.requestAnimationFrame,caf=window.cancelAnimationFrame,ours=()=>[...pending.values()].filter(callback=>callback.name==="sync").length;let next=1;
    window.requestAnimationFrame=callback=>{pending.set(next,callback);return next++;};window.cancelAnimationFrame=id=>pending.delete(id);
    try{
      window.dispatchEvent(new Event("scroll"));const base=ours(),first=h("section"),second=h("section"),host=h("div");host.append(first,second);document.querySelector("#kit-gallery").append(host);
      const bar=ui.jumpBar({label:"x",value:"b",items:[{id:"a",label:"A",target:first},{id:"b",label:"B",target:second}]});host.prepend(bar);
      window.dispatchEvent(new Event("scroll"));bar.querySelector("button").click();await new Promise(resolve=>setTimeout(resolve,900));
      const waiting=ours()-base;
      bar.dispose();const cancelled=ours()-base;window.dispatchEvent(new Event("scroll"));await new Promise(resolve=>setTimeout(resolve,900));
      const after=ours()-base;host.remove();return {waiting,cancelled,after};
    }finally{window.requestAnimationFrame=raf;window.cancelAnimationFrame=caf;}
  });
  assert.deepStrictEqual(late,{waiting:1,cancelled:0,after:0},"frames of other owners are the baseline");
  // a page that fits the viewport has no last section to reach
  await page.setViewportSize({width:1280,height:900});
  const fits=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,gallery=document.querySelector("#kit-gallery"),owner=new AbortController(),host=h("div"),settle=()=>new Promise(resolve=>setTimeout(resolve,150));
    gallery.style.display="none";const sections=["a","b","c"].map(id=>h("section",{id:"fit-"+id},h("p",{text:id})));host.append(...sections);document.querySelector("#app-main").append(host);
    const bar=ui.jumpBar({label:"x",value:"a",items:sections.map((section,index)=>({id:"abc"[index],label:"abc"[index],target:section})),signal:owner.signal});host.prepend(bar);scrollTo(0,0);
    const range=document.documentElement.scrollHeight-innerHeight;window.dispatchEvent(new Event("resize"));await settle();
    bar.querySelector('[data-jump="a"]').click();await new Promise(resolve=>setTimeout(resolve,900));
    const result={range:range<=2,current:bar.kitModel().value};owner.abort();host.remove();gallery.style.display="";return result;
  });
  assert.deepStrictEqual(fits,{range:true,current:"a"});
  await page.setViewportSize({width:390,height:900});
}

async function listRowChecks(page){
  const shape=await page.evaluate(()=>{
    const g=window.__gallery,row=g.menuRow,main=row.primary,menu=row.menuButton,a=main.getBoundingClientRect(),b=menu.getBoundingClientRect();
    return {targets:[a,b].filter(rect=>rect.width>=47.5&&rect.height>=47.5).length,nested:main.contains(menu)||menu.contains(main),overlap:a.right>b.left+0.5&&a.left<b.right-0.5&&a.bottom>b.top+0.5&&a.top<b.bottom-0.5?["overlap"]:[],
      label:menu.getAttribute("aria-label"),haspopup:menu.getAttribute("aria-haspopup"),text:menu.textContent};
  });
  assert.deepStrictEqual(shape,{targets:2,nested:false,overlap:[],label:await page.evaluate(()=>RtkI18n.t("kit.more")),haspopup:"dialog",text:"…"});
  const clicks=await page.evaluate(()=>{const g=window.__gallery;g.listLog.main=g.listLog.menu=0;g.menuRow.menuButton.click();const fromMenu=g.listLog.main;g.menuRow.primary.click();return {main:g.listLog.main,menu:g.listLog.menu,mainFromMenu:fromMenu};});
  assert.deepStrictEqual(clicks,{main:1,menu:1,mainFromMenu:0});
  const disabled=await page.evaluate(async()=>{
    const {ui}=window.__kit,g=window.__gallery,row=g.blockedRow,before=g.listLog.menu;row.menuButton.click();
    const reason=row.primary.querySelector(".kit-reason"),owner=new AbortController();let calls=0;
    const owned=ui.listRow({title:"Owned",menu:{onActivate:()=>calls++},onActivate:()=>calls++,signal:owner.signal});document.querySelector("#kit-gallery").append(owned);owner.abort();owned.primary.click();owned.menuButton.click();owned.remove();
    return {mainDisabled:row.primary.getAttribute("aria-disabled")==="true"&&row.primary.disabled,reasonVisible:!reason.hidden&&reason.innerText.trim().length>0&&row.primary.getAttribute("aria-describedby")===reason.id,menuWorks:g.listLog.menu===before+1,afterAbort:calls,menuLabel:row.menuButton.getAttribute("aria-label")};
  });
  assert.deepStrictEqual({...disabled,menuLabel:undefined},{mainDisabled:true,reasonVisible:true,menuWorks:true,afterAbort:0,menuLabel:undefined});
  assert(disabled.menuLabel&&disabled.menuLabel!==await page.evaluate(()=>RtkI18n.t("kit.more")),"an explicit menu label replaces the default");
  const status=await page.evaluate(()=>{
    const g=window.__gallery,row=g.targetRow,state=row.querySelector(".kit-row-status"),value=row.querySelector(".num"),mono=getComputedStyle(document.documentElement).getPropertyValue("--mono").split(",")[0].replace(/["']/g,"").trim();
    return {text:state.innerText.trim(),state:state.dataset.state,mark:!!state.querySelector(".kit-mark"),value:value.innerText,mono:getComputedStyle(value).fontFamily.includes(mono),leadingMark:row.querySelector(":scope>.kit-mark")!==null,chevron:[...row.children].some(node=>node.getAttribute("aria-hidden")==="true"&&!node.hidden&&node.textContent==="›")};
  });
  assert.deepStrictEqual(status,{text:await page.evaluate(()=>window.__gallery.t("Open · next")),state:"off",mark:true,value:await page.evaluate(()=>window.__gallery.t("119.9 m")),mono:true,leadingMark:true,chevron:false});
  const group=await page.evaluate(()=>{
    const g=window.__gallery,rows=[...g.listGroup.children].map(node=>getComputedStyle(node));
    return {first:rows[0].borderTopWidth,second:rows[1].borderTopWidth,third:rows[2].borderTopWidth,side:rows[1].borderLeftWidth,list:g.listGroup.hasAttribute("data-list")};
  });
  assert.deepStrictEqual(group,{first:"0px",second:"1px",third:"1px",side:"0px",list:true});
  // keyboard: Tab reaches the main target and then the menu; the focus ring stays inside the card
  const focusRing=async()=>page.evaluate(()=>{const el=document.activeElement,style=getComputedStyle(el),rect=el.getBoundingClientRect(),card=window.__gallery.listGroup.getBoundingClientRect(),extent=parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset);
    return {which:el.classList.contains("kit-list-row-menu")?"menu":el.classList.contains("kit-list-row-main")?"main":"other",inside:rect.left-extent>=card.left-0.5&&rect.right+extent<=card.right+0.5&&rect.top-extent>=card.top-0.5&&rect.bottom+extent<=card.bottom+0.5};});
  await page.keyboard.press("Shift");await page.evaluate(()=>window.__gallery.menuRow.primary.focus());const main=await focusRing();await page.keyboard.press("Tab");const menu=await focusRing();
  assert.deepStrictEqual({order:[main.which,menu.which],outlineInside:[main.inside,menu.inside]},{order:["main","menu"],outlineInside:[true,true]});
  const kind=await page.evaluate(()=>{const {ui}=window.__kit,row=ui.listRow({title:"Plain",onActivate:()=>{}});let code="";try{row.update({menu:{onActivate:()=>{}}});}catch(error){code=error.code;}let status="";try{ui.listRow({title:"S",status:{kind:"ok"}});}catch(error){status=error.code;}return {code,status};});
  assert.deepStrictEqual(kind,{code:"list-menu-kind",status:"list-status"});
}

async function buttonReasonChecks(page){
  const paint=await page.evaluate(()=>{
    const g=window.__gallery,node=g.reasonButton,style=getComputedStyle(node),sub=node.querySelector("small:not(.kit-reason)"),reason=node.querySelector(".kit-reason");
    return {backgroundImage:style.backgroundImage,borderStyle:style.borderStyle,reasonVisible:!reason.hidden&&reason.getBoundingClientRect().height>0,subtitleHidden:sub.hidden||sub.getBoundingClientRect().height===0,reasonPx:parseFloat(getComputedStyle(reason).fontSize),
      described:document.getElementById(node.getAttribute("aria-describedby")).innerText,expected:g.t("Waiting for receiver data")};
  });
  assert.deepStrictEqual({...paint,described:paint.described===paint.expected,expected:undefined},{backgroundImage:"none",borderStyle:"dashed",reasonVisible:true,subtitleHidden:true,reasonPx:13,described:true,expected:undefined});
  const restore=await page.evaluate(async()=>{
    const g=window.__gallery,node=g.reasonButton,sub=node.querySelector("small:not(.kit-reason)");let records=0;const observer=new MutationObserver(list=>records+=list.length);observer.observe(node,{childList:true});
    node.update({disabled:false});await Promise.resolve();const visible=!sub.hidden&&sub.getBoundingClientRect().height>0;node.update({disabled:true});await Promise.resolve();observer.disconnect();
    return {visible,childListMutations:records,hiddenAgain:sub.hidden};
  });
  assert.deepStrictEqual(restore,{visible:true,childListMutations:0,hiddenAgain:true});
  const progress=await page.evaluate(async()=>{
    const g=window.__gallery,node=g.progressButton,sub=node.querySelector("small:not(.kit-reason)");let records=0,shift=0;
    const observer=new MutationObserver(list=>records+=list.length),layout=new PerformanceObserver(list=>list.getEntries().forEach(entry=>shift+=entry.value));observer.observe(node,{childList:true});layout.observe({type:"layout-shift"});
    node.update({subtitle:g.t("running · 4/5")});await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));observer.disconnect();layout.disconnect();
    return {subtitle:sub.innerText,visible:!sub.hidden,px:parseFloat(getComputedStyle(sub).fontSize),childListMutations:records,cls:shift<0.01};
  });
  assert.deepStrictEqual(progress,{subtitle:await page.evaluate(()=>window.__gallery.t("running · 4/5")),visible:true,px:13,childListMutations:0,cls:true});
  // #119: the stored word is the input's placeholder; the note below is hidden and not referenced.
  const stored=await page.evaluate(()=>{const input=window.__gallery.secret.input,id=input.getAttribute("aria-describedby"),note=input.closest(".kit-field").querySelector("small");return {type:input.type,value:input.value,placeholder:input.placeholder,note:!note.hidden||id!==null};});
  assert.deepStrictEqual(stored,{type:"password",value:"",placeholder:await page.evaluate(()=>RtkI18n.t("kit.stored")),note:false});
}

async function heldMetricChecks(page){
  const held=await page.evaluate(()=>{
    const node=window.__gallery.heldMetric,mark=node.querySelector(".kit-mark"),value=node.querySelector("b");
    return {value:value.innerText,note:node.querySelector(".kit-metric-note").innerText,mark:mark.dataset.state,dash:value.innerText.includes("—"),expectedValue:window.__gallery.t("0.012 m"),expectedNote:window.__gallery.t("previous · 12 s ago")};
  });
  assert.deepStrictEqual({...held,expectedValue:undefined,expectedNote:undefined},{value:held.expectedValue,note:held.expectedNote,mark:"stale",dash:false,expectedValue:undefined,expectedNote:undefined});
  const codes=await page.evaluate(()=>{
    const {ui}=window.__kit,code=options=>{try{ui.metric("L",Object.hasOwn(options,"value")?options.value:"1",options);return "";}catch(error){return error.code;}};
    return [code({live:true,held:true,state:"ok",note:"n"}),code({live:true,held:true,state:"stale",note:"n",value:null}),code({live:true,held:true,state:"stale"}),code({held:true,state:"stale",note:"n"}),code({live:true,held:true,state:"stale",note:"n",value:"  "}),code({live:true,held:true,state:"stale",note:"   "}),code({live:true,held:true,state:"stale",note:"n",value:0})];
  });
  assert.deepStrictEqual(codes,["held-state","held-value","held-note","held-live","held-value","held-note",""]);
  // fresh and held metrics keep one box, in both languages' longest note, in a three-column card at 320 px
  await page.setViewportSize({width:320,height:900});await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,300)));
  const geometry=await page.evaluate(async()=>{
    const g=window.__gallery,node=g.gateMetrics[0],frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));let shift=0;
    const observer=new PerformanceObserver(list=>list.getEntries().forEach(entry=>shift+=entry.value));observer.observe({type:"layout-shift"});
    g.setGate("blocked");await frame();const base=node.getBoundingClientRect().height,heights=[];
    for(let index=0;index<10;index++){node.update(index%2?{held:false,note:null,state:"fail"}:{held:true,state:"stale",note:index%4?g.t("previous · waiting for GST"):"previous · waiting for GST"});await frame();heights.push(node.getBoundingClientRect().height);}
    observer.disconnect();node.update({held:false,note:null,state:"fail"});
    return {heightDelta:Math.max(...heights.map(height=>Math.abs(height-base))),cls:shift,width:innerWidth,columns:getComputedStyle(node.parentElement).gridTemplateColumns.split(" ").length};
  });
  assert(geometry.heightDelta===0&&geometry.cls<0.01&&geometry.width===320&&geometry.columns===3,JSON.stringify(geometry));
  await page.setViewportSize({width:390,height:900});
}

async function gateCompositionChecks(page){
  await page.setViewportSize({width:320,height:900});await page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,300)));
  const gate=await page.evaluate(async()=>{
    const g=window.__gallery,frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))),box=node=>{const rect=node.getBoundingClientRect();return [rect.x,rect.y,rect.width,rect.height];};
    const snap=()=>({hero:box(g.gateHero),metrics:g.gateMetrics.map(box),summary:box(g.gateDisclosure.summary),title:g.gateDisclosure.summary.querySelector("b").innerText});
    let shift=0;const observer=new PerformanceObserver(list=>list.getEntries().forEach(entry=>shift+=entry.value));observer.observe({type:"layout-shift"});
    const frames={};for(const state of ["blocked","ready","held","blocked"]){g.setGate(state);await frame();frames[state]=snap();}
    observer.disconnect();
    const same=(a,b)=>JSON.stringify([a.hero,a.metrics,a.summary]).length&&[...a.hero,...a.metrics.flat(),...a.summary].every((value,index)=>Math.abs(value-[...b.hero,...b.metrics.flat(),...b.summary][index])<=0.5);
    const cause=[...g.gateSteps.querySelectorAll("li")].map(item=>item.querySelector("small").innerText);
    return {stableRects:same(frames.blocked,frames.ready)&&same(frames.blocked,frames.held),open:g.gateDisclosure.open,cls:shift<0.01,titles:[frames.blocked.title,frames.ready.title],cause:cause.filter(Boolean).length,causeAt:cause.findIndex(Boolean)};
  });
  assert.deepStrictEqual(gate,{stableRects:true,open:true,cls:true,titles:[await page.evaluate(()=>window.__gallery.t("Why not?")),await page.evaluate(()=>window.__gallery.t("All 6 met"))],cause:1,causeAt:2});
  await page.setViewportSize({width:390,height:900});
}

// targets keep 48 px in both axes even when a one-character label lets the flex item shrink to content
async function inlineFloorChecks(page){
  const sizes=await page.evaluate(()=>{
    const {ui,h}=window.__kit,row=h("div");row.style.display="flex";row.style.alignItems="flex-start";
    const disclosure=ui.disclosure({title:"A",content:h("p",{text:"x"})}),zone=ui.dropZone({label:"A"}),read=node=>{const rect=node.getBoundingClientRect();return [rect.width>=47.5,rect.height>=47.5];};
    row.append(disclosure,zone);document.querySelector("#kit-gallery").append(row);
    const result={summary:read(disclosure.summary),target:read(zone.querySelector(".kit-drop-target"))};row.remove();return result;
  });
  assert.deepStrictEqual(sizes,{summary:[true,true],target:[true,true]});
}

async function dropZoneChecks(page){
  const zone=page.locator('[data-demo="drop"] .kit-drop').first(),input=zone.locator("input[type=file]");
  await page.evaluate(()=>{window.__gallery.dropLog.length=0;});
  await input.setInputFiles({name:"targets.geojson",mimeType:"application/geo+json",buffer:Buffer.from("{}")});
  assert.deepStrictEqual(await page.evaluate(()=>({calls:window.__gallery.dropLog.slice(),reset:window.__gallery.drop.input.value===""})),{calls:["targets.geojson"],reset:true});
  const drop=await page.evaluate(()=>{
    const g=window.__gallery,node=g.drop,data=new DataTransfer();data.items.add(new File(["{}"],"dropped.geojson"));g.dropLog.length=0;
    node.dispatchEvent(new DragEvent("dragover",{dataTransfer:data,bubbles:true,cancelable:true}));const cue=node.hasAttribute("data-drag");
    node.dispatchEvent(new DragEvent("dragleave",{bubbles:true}));const cleared=!node.hasAttribute("data-drag");
    node.dispatchEvent(new DragEvent("dragover",{dataTransfer:data,bubbles:true,cancelable:true}));node.dispatchEvent(new DragEvent("drop",{dataTransfer:data,bubbles:true,cancelable:true}));
    return {calls:g.dropLog.slice(),dragCue:cue,cleared:cleared&&!node.hasAttribute("data-drag")};
  });
  assert.deepStrictEqual(drop,{calls:["dropped.geojson"],dragCue:true,cleared:true});
  const shown=await page.evaluate(()=>{
    const g=window.__gallery,node=g.drop;node.update({file:{name:"survey 1.2 final.geojson",detail:g.t("Unsupported content"),state:"fail"}});
    const result=node.querySelector(".kit-drop-result");
    return {name:result.querySelector("[data-locale-exempt]").textContent,detail:result.innerText.includes(g.t("Unsupported content")),mark:result.querySelector(".kit-mark").dataset.state,role:result.getAttribute("role"),
      described:node.querySelector(".kit-drop-target").getAttribute("aria-describedby").split(" ").includes(result.id)};
  });
  assert.deepStrictEqual(shown,{name:"survey 1.2 final.geojson",detail:true,mark:"fail",role:"status",described:true});
  const blocked=await page.evaluate(async()=>{
    const {ui}=window.__kit,g=window.__gallery,node=g.dropBlocked,data=new DataTransfer();data.items.add(new File(["{}"],"x.geojson"));g.dropLog.length=0;
    node.querySelector(".kit-drop-target").click();node.input.dispatchEvent(new Event("change"));node.dispatchEvent(new DragEvent("dragover",{dataTransfer:data,bubbles:true,cancelable:true}));const cue=node.hasAttribute("data-drag");node.dispatchEvent(new DragEvent("drop",{dataTransfer:data,bubbles:true,cancelable:true}));
    const reason=node.querySelector(".kit-reason"),target=node.querySelector(".kit-drop-target"),owner=new AbortController(),calls=[],owned=ui.dropZone({label:"Owned",onFile:file=>calls.push(file.name),signal:owner.signal});
    document.querySelector("#kit-gallery").append(owned);owner.abort();const abortData=new DataTransfer();abortData.items.add(new File(["{}"],"late.geojson"));owned.dispatchEvent(new DragEvent("drop",{dataTransfer:abortData,bubbles:true,cancelable:true}));owned.remove();
    let code="",fileCode="";try{ui.dropZone({label:"L",disabled:true});}catch(error){code=error.code;}try{ui.dropZone({label:"L",file:{name:"a",state:"ok"}});}catch(error){fileCode=error.code;}
    return {calls:g.dropLog.length,cue,reasonVisible:!reason.hidden&&reason.innerText.length>0,described:target.getAttribute("aria-describedby").split(" ").includes(reason.id),disabled:target.disabled,afterAbort:calls.length,code,fileCode};
  });
  assert.deepStrictEqual(blocked,{calls:0,cue:false,reasonVisible:true,described:true,disabled:true,afterAbort:0,code:"disabled-drop",fileCode:"drop-file"});
  // a throwing or rejecting handler is owned by the zone: the input is reset, the failure is shown, nothing escapes
  const failures=await page.evaluate(async()=>{
    const {ui}=window.__kit,settle=()=>new Promise(resolve=>setTimeout(resolve,30)),rejections=[],listen=event=>rejections.push("rejected");addEventListener("unhandledrejection",listen);
    const run=async(handler)=>{
      const owner=new AbortController(),node=ui.dropZone({label:"Failing",onFile:handler,signal:owner.signal});document.querySelector("#kit-gallery").append(node);
      const data=new DataTransfer();data.items.add(new File(["{}"],"bad.geojson"));node.input.files=data.files;node.input.dispatchEvent(new Event("change"));await settle();
      const status=node.querySelector(".kit-drop-result"),result={reset:node.input.value==="",fail:status.querySelector(".kit-mark")&&status.querySelector(".kit-mark").dataset.state,detail:status.innerText.trim().length>"bad.geojson".length,name:status.innerText.includes("bad.geojson")};
      owner.abort();node.remove();return result;
    };
    const thrown=await run(()=>{throw Error("Unsupported");}),rejected=await run(()=>Promise.reject(Error("Unsupported")));
    await settle();removeEventListener("unhandledrejection",listen);return {thrown,rejected,rejections};
  });
  const failed={reset:true,fail:"fail",detail:true,name:true};
  assert.deepStrictEqual(failures,{thrown:failed,rejected:failed,rejections:[]});
  const size=await page.evaluate(()=>{const rect=window.__gallery.drop.querySelector(".kit-drop-target").getBoundingClientRect();return {target:rect.height>=47.5,zone:rect.height>=96};});
  assert.deepStrictEqual(size,{target:true,zone:true});
  // keyboard: Enter opens the file chooser; a validation failure keeps focus and is announced through the same status
  await page.evaluate(()=>{const g=window.__gallery;g.drop.update({file:null});g.dropLog.length=0;});
  await page.keyboard.press("Shift");await page.locator('[data-demo="drop"] .kit-drop-target').first().focus();
  // Playwright enables file chooser interception asynchronously; under load the first Enter can precede it, so retry the key.
  let picked=null;for(let attempt=0;attempt<4&&!picked;attempt++){const waiting=page.waitForEvent("filechooser",{timeout:2500}).catch(()=>null);await page.keyboard.press("Enter");picked=await waiting;}
  assert(picked,"Enter on the drop target opens the file chooser");
  picked.setFiles({name:"survey 1.2 final.geojson",mimeType:"application/geo+json",buffer:Buffer.from("{}")});
  await page.waitForFunction(()=>window.__gallery.dropLog.length===1);
  const announce=await page.evaluate(()=>{
    const g=window.__gallery,node=g.drop,result=node.querySelector(".kit-drop-result"),id=result.id,target=node.querySelector(".kit-drop-target");
    node.update({file:{name:g.dropLog[0],detail:g.t("Unsupported content"),state:"fail"}});
    const description=target.getAttribute("aria-describedby").split(" ").map(item=>document.getElementById(item).innerText).join(" ");
    return {role:result.getAttribute("role"),idStable:result.id===id&&node.querySelector(".kit-drop-result")===result,described:description.includes("survey 1.2 final.geojson")&&description.includes(g.t("Unsupported content")),focusKept:document.activeElement===target};
  });
  assert.deepStrictEqual(announce,{role:"status",idStable:true,described:true,focusKept:true});
  await page.evaluate(()=>window.__gallery.drop.update({file:null}));
}

const el=(tag,attrs={},style={},text="",...kids)=>({tag,attrs,style,text,kids});
async function mount(page,tree){
  await page.evaluate(tree=>{
    const make=({tag,attrs,style,text,kids})=>{const node=document.createElement(tag);for(const [name,value] of Object.entries(attrs))node.setAttribute(name,value);for(const [name,value] of Object.entries(style))node.style[name]=value;if(text)node.append(text);node.append(...kids.map(make));return node;};
    const root=make(tree);root.id="audit-probe";document.querySelector("#kit-gallery").append(root);
  },tree);
}
const unmount=page=>page.evaluate(()=>document.querySelector("#audit-probe")&&document.querySelector("#audit-probe").remove());
async function probe(page,tree,run){await mount(page,tree);try{return await run();}finally{await unmount(page);}}

// Every redesign audit has a negative probe with exactly the expected findings and a positive probe without.
async function auditSelfTests(page){
  const wrap=(...kids)=>el("div",{},{},"",...kids),primary=label=>el("button",{class:"btn primary",type:"button"},{},label);
  const single=(tree,scope="#audit-probe")=>probe(page,tree,()=>audits.auditSinglePrimary(page,scope));
  assert.equal((await single(wrap(primary("A"),primary("B")))).length,1,"two primaries");
  assert.deepStrictEqual(await single(wrap(primary("A"))),[],"one primary");
  assert.equal((await single(wrap(el("dialog",{open:""},{},"",primary("A"),primary("B"))))).length,1,"two primaries in one dialog");
  assert.deepStrictEqual(await single(wrap(el("dialog",{open:""},{},"",primary("A")),primary("B"))),[],"one primary per dialog scope");
  const font=(tree,options)=>probe(page,tree,()=>audits.auditMinFontSize(page,{scope:"#audit-probe *",...options}));
  assert.equal((await font(wrap(el("span",{},{fontSize:"12px"},"Small")))).length,1,"12 px secondary text");
  assert.deepStrictEqual(await font(wrap(el("div",{},{fontSize:"13px"},"",el("span",{},{fontSize:"13px"},"Small")))),[],"13 px secondary text");
  assert.deepStrictEqual(await font(wrap(el("h2",{class:"kit-section-label"},{fontSize:"12px"},"Label"),el("span",{class:"kit-badge"},{fontSize:"12px"},"Badge"))),[],"canvas exception");
  assert.equal((await font(wrap(el("p",{},{fontSize:"13px"},"Prose")))).length,1,"13 px body text");
  const form=(weight,extra=[])=>wrap(el("div",{"data-state-form":""},{},"",el("span",{"data-part":"state"},{fontWeight:weight},"Blocked"),el("span",{"data-part":"cause"},{},"No corrections"),el("button",{type:"button"},{},"Fix"),...extra));
  const stateForm=tree=>probe(page,tree,()=>audits.auditStateForm(page,"#audit-probe [data-state-form]"));
  assert.equal((await stateForm(form("400"))).length,1,"state word not semibold");
  assert.deepStrictEqual(await stateForm(form("600")),[],"complete state form");
  assert.equal((await stateForm(form("600",[el("button",{type:"button"},{},"Other")]))).length,1,"two actions");
  const bad=["prefix1.5 mSuffix",".5 m","Wert 1.5.","0.5 m","10:30 PM"],good=["09.11.2026","V17.0.0","V17.0.0-rc8","0,5 m"];
  const locale=(language,tree)=>probe(page,tree,()=>audits.auditLocaleText(page,language,"#audit-probe *"));
  const lines=[...bad,...good].map(text=>el("p",{},{},text)),exempt=el("div",{"data-locale-exempt":""},{},"",el("span",{},{},"survey 1.2 final.geojson"));
  assert.deepStrictEqual((await locale("de",wrap(...lines,exempt))).map(item=>item[1]),bad,"German decimal and clock probes");
  assert.deepStrictEqual(await locale("en",wrap(...lines,exempt)),[],"English is not inspected");
  const reasoned=tree=>probe(page,tree,()=>audits.auditDisabledReason(page,"#audit-probe *"));
  assert.equal((await reasoned(wrap(el("button",{disabled:"",type:"button"},{},"Save")))).length,1,"disabled without reason");
  assert.equal((await reasoned(wrap(el("button",{disabled:"",type:"button","aria-describedby":"why"},{},"Save"),el("span",{id:"why",hidden:""},{},"Because")))).length,1,"hidden reason");
  assert.deepStrictEqual(await reasoned(wrap(el("button",{disabled:"",type:"button","aria-describedby":"why"},{},"Save"),el("span",{id:"why"},{},"Because"))),[],"visible reason");
  assert.equal((await reasoned(wrap(el("button",{disabled:"",type:"button","aria-describedby":"why"},{},"Save"),el("span",{id:"why"},{opacity:"0"},"Because")))).length,1,"transparent reason");
  assert.equal((await reasoned(wrap(el("button",{disabled:"",type:"button","aria-describedby":"why"},{},"Save"),el("div",{},{opacity:"0"},"",el("span",{id:"why"},{},"Because"))))).length,1,"reason under a transparent ancestor");
  // shell action owners are inside the default scope; an empty scope cannot pass a mandatory audit
  await mount(page,el("div",{class:"shell-bottom"},{position:"static"},"",el("button",{disabled:"",type:"button"},{},"Record")));
  const footer=await audits.auditDisabledReason(page);await unmount(page);
  assert.equal(footer.length,1,"disabled footer action without a reason");
  await assert.rejects(audits.auditDisabledReason(page,"#no-such-owner *"),/matched nothing/);
  await assert.rejects(audits.auditMinFontSize(page,{scope:"#no-such-owner *"}),/matched nothing/);
  // text is judged across inline boundaries and inherits the nearest prose floor
  assert.equal((await font(wrap(el("p",{},{fontSize:"14px"},"",el("span",{},{fontSize:"13px"},"Wrapped"))))).length,1,"13 px span inside body text");
  assert.deepStrictEqual(await font(wrap(el("p",{},{fontSize:"14px"},"",el("span",{},{fontSize:"14px"},"Wrapped")))),[],"14 px span inside body text");
  const spans=wrap(el("p",{},{},"",el("span",{},{},"0."),el("span",{},{},"5 m")),el("p",{},{},"",el("span",{},{},"10:30 A"),el("span",{},{},"M")),el("div",{},{},"",el("p",{},{},"0."),el("p",{},{},"5 m")));
  assert.deepStrictEqual((await locale("de",spans)).map(item=>item[1]),["0.5 m","10:30 AM"],"decimal and clock split across inline children of a block without direct text");
  assert.equal((await font(wrap(el("div",{},{fontSize:"14px"},"",el("span",{},{fontSize:"13px"},"Body in a span"))))).length,1,"13 px span inside a 14 px block");
  assert.deepStrictEqual(await font(wrap(el("small",{},{display:"block",fontSize:"13px"},"",el("span",{},{fontSize:"13px"},"Secondary")))),[],"13 px span inside block secondary text");
  const split=wrap(el("p",{},{},"0.",el("span",{},{},"5 m")),el("p",{},{},"File ",el("span",{"data-locale-exempt":""},{},"a 1.5 b")),el("p",{},{},"1,5 ",el("span",{},{},"m")));
  assert.deepStrictEqual((await locale("de",split)).map(item=>item[1]),["0.5 m"],"decimal split by an inline element");
  // scroll-container exceptions need real scrolling overflow and never hide inner clipping
  const layout=async tree=>probe(page,tree,()=>audits.layoutAudit(page));
  const wide=el("span",{},{display:"block",width:"400px",flexShrink:"0"},"x");
  assert((await layout(wrap(el("nav",{class:"kit-jump"},{overflow:"visible",width:"100px"},"",wide)))).outside.length>=1,"kit-jump without scrolling overflow");
  assert((await layout(wrap(el("div",{class:"kit-tabs"},{overflowX:"auto",width:"100px"},"",el("div",{},{width:"60px",overflow:"hidden"},"",el("span",{},{display:"block",width:"200px",flexShrink:"0"},"x")))))).spill.length>=1,"clipping inside a scroll container item");
  const idle=await layout(wrap(el("div",{class:"kit-tabs"},{overflowX:"auto",width:"100px"},"",el("span",{},{position:"fixed",left:"0",top:"0",width:"600px"},"x"))));
  assert(idle.outside.length>=1,"a scroll container without a scroll range hides nothing");
  const scrolling=await layout(wrap(el("div",{class:"kit-tabs"},{overflowX:"auto",width:"100px"},"",el("span",{},{display:"block",width:"400px",flexShrink:"0"},"x"))));
  assert.deepStrictEqual([scrolling.outside,scrolling.clipped,scrolling.spill],[[],[],[]],"a real scroll container is exempt");
}

async function sheetPlacementChecks(page){
  const open=async()=>{await page.evaluate(()=>{const {ui,h}=window.__kit,g=window.__gallery;g.placed=ui.sheet({title:"Placement",submit:"Save",content:h("p",{text:"Body"}),signal:g.owner.signal});});await page.waitForSelector("dialog[open]");};
  const measure=async()=>page.evaluate(()=>{const dialog=document.querySelector("dialog[open]"),rect=dialog.getBoundingClientRect(),submit=dialog.querySelector("button[type=submit]");
    submit.scrollIntoView({block:"nearest"});const after=submit.getBoundingClientRect(),inner=dialog.getBoundingClientRect();
    return {bottomGap:innerHeight-rect.bottom,topGap:rect.top,width:rect.width,expected:Math.min(document.documentElement.clientWidth-24,520,document.documentElement.clientWidth-6-2*parseFloat(getComputedStyle(dialog).fontSize)),submitVisible:after.top>=inner.top-1&&after.bottom<=inner.bottom+1&&after.top>=0&&after.bottom<=innerHeight};});
  const close=async()=>{await page.evaluate(async()=>{const g=window.__gallery;g.placed.close("cancel");await g.placed.result;});await page.waitForFunction(()=>!document.querySelector("dialog[open]"));};
  const place={};
  for(const [name,width,height] of [["mobile",390,844],["desktop",1280,900],["landscape",915,412]]){
    await page.setViewportSize({width,height});await open();place[name]=await measure();await close();
  }
  await page.setViewportSize({width:390,height:900});
  assert.deepStrictEqual({mobile:{docked:Math.abs(place.mobile.bottomGap)<=1,width:Math.abs(place.mobile.width-place.mobile.expected)<=1},
    desktop:{centred:Math.abs(place.desktop.topGap-place.desktop.bottomGap)<=2&&place.desktop.bottomGap>0,width:place.desktop.width<=520},landscape:{submitVisible:place.landscape.submitVisible}},
    {mobile:{docked:true,width:true},desktop:{centred:true,width:true},landscape:{submitVisible:true}},JSON.stringify(place));
  const history=await page.evaluate(async()=>{
    const {ui,h}=window.__kit,g=window.__gallery,settle=()=>new Promise(resolve=>setTimeout(resolve,120)),pushes=[],original=history.pushState,href=location.href;
    history.pushState=function(state,...rest){pushes.push(state);return original.call(this,state,...rest);};
    const panel=h("p",{text:"Panel"}),tabs=ui.tabs({label:"Inner",value:"a",items:[{id:"a",label:"A",panel},{id:"b",label:"B"}]}),disclosure=ui.disclosure({title:"More",content:h("p",{text:"Inner"})});
    const lower=ui.sheet({title:"Lower",submit:null,content:[tabs,panel,disclosure],signal:g.owner.signal});await settle();
    const sheetPushes=()=>pushes.filter(state=>state&&state.rtkSheet).length,afterOpen=sheetPushes();
    tabs.tabFor("b").click();disclosure.summary.click();await settle();const innerPushes=sheetPushes()-afterOpen;
    const upper=ui.sheet({title:"Upper",submit:null,signal:g.owner.signal});await settle();const nested=sheetPushes();
    history.back();await settle();const topOnly=!upper.open&&lower.open,upperResult=await Promise.race([upper.result,settle().then(()=>"pending")]);
    history.back();await settle();const closed=!lower.open,lowerResult=await Promise.race([lower.result,settle().then(()=>"pending")]);
    history.pushState=original;const state=history.state||{};
    return {afterOpen,innerPushes,nested,topOnly,upperResult,closed,lowerResult,base:!!state.rtkSheetBase&&!state.rtkSheet,sameHref:location.href===href};
  });
  assert.deepStrictEqual(history,{afterOpen:1,innerPushes:0,nested:2,topOnly:true,upperResult:null,closed:true,lowerResult:null,base:true,sameHref:true});
}

module.exports={inlineFloorChecks,auditSelfTests,sheetPlacementChecks,dropZoneChecks,segmentedChecks,tabsChecks,disclosureChecks,jumpBarChecks,listRowChecks,buttonReasonChecks,heldMetricChecks,gateCompositionChecks};
