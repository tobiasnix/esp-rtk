// SPDX-License-Identifier: AGPL-3.0-only
function setHeader(route){shell.beginRoute(route,activeController&&activeController.signal);}
// Mobile sign-out (#110 F2-6): one row at the end of the Device page until #118 moves it to Device > Access; hidden while the sidebar shows.
function shellSignOutBridge(){const button=h("button",{type:"button",class:"btn secondary","data-shell-signout":"","data-bridge":"#118",textRaw:tr("ui.sign_out","Sign out")});button.addEventListener("click",event=>runButtonAction(button,shellSignOut,event));return button;}
// Action bar context (#110 F2-13): follows the mount view, so legacy stakeout mounts keep their bar styling under any route.
function actionContext(route){return route&&route.page==="measure-stakeout"?"stakeout":null;}
// In-place route writes (#110 Task 6): replaceState only, the store and the shell (adopt) follow; polling restarts only when the
// page or its poll interval changes. Tabs, sections and focus never add a history entry and never remount.
function shellWriteRoute(next,current,signal){if(next.path!==current.path)history.replaceState(history.state,"",location.pathname+location.search+"#"+next.path);store.set({route:next});shell.adopt(next,signal);if(next.page!==current.page||livePollIntervalMs(next.path)!==livePollIntervalMs(current.path))startPolling();}
// In place only for a focus, section or tab change of the same entry (same page, mount view, id and rest: a different rest
// is another sub-screen of the mount) once its mount has finished; any other replacement goes through the guarded router (dirty guards, remount).
function shellReplaceRoute(path,signal,owner){if(!signal||signal!==owner||signal.aborted||history.state&&history.state.rtkSheet)return null;const current=currentRoute(),next=resolveRoute(path);if(main.getAttribute("aria-busy")==="true"||next.page!==current.page||next.view!==current.view||next.params.id!==current.params.id||String(next.params.rest)!==String(current.params.rest)){shellNavigate(path,null);return null;}shellWriteRoute(next,current,signal);return next;}
// Two pages of one mount (#112 A0): in place behind the same fences (also no dirty configuration form, whose guard only
// watches links), the dirty guard, then the current owner again and beforeWrite; never navigates itself.
async function shellReplaceMount(path,signal,owner,beforeWrite){const stale=()=>!signal||signal!==owner()||signal.aborted||history.state&&history.state.rtkSheet||main.getAttribute("aria-busy")==="true"||main.querySelector('.configuration-layout[data-dirty="true"]');if(stale())return null;const current=currentRoute(),next=resolveRoute(path),mount=VIEW_MOUNTS[next.view];if(typeof mount!=="function"||mount!==VIEW_MOUNTS[current.view]||next.params.id!==current.params.id||typeof fieldSetupBeforeRoute==="function"&&!await fieldSetupBeforeRoute()||stale()||currentRoute().path!==current.path||beforeWrite&&beforeWrite()!==true)return null;shellWriteRoute(next,current,signal);return next;}
// navigate: a focus handler of the current owner takes a path on the same page (also an identical one) in place; else an
// identical path reopens the Why bridge sheet, and any other path is a link click (the dirty guards of 99-boot apply).
function shellNavigate(path,handler){const target=String(path).replace(/^#/,""),current=currentRoute(),next=resolveRoute(target);if(handler&&next.page===current.page&&!(history.state&&history.state.rtkSheet)){shellWriteRoute(next,current,handler.signal);try{handler.fn(next);}catch(error){showError(error);}return;}if(target===current.path){if(current.view==="why"&&!overlay.querySelector("dialog.why-sheet[open]")){const reuse=Boolean(history.state&&history.state.rtkSheet);openWhyNot();const dialog=overlay.querySelector("dialog.why-sheet[open]");if(dialog&&reuse)dialog.dataset.historyReuse="true";}return;}const link=h("a",{href:"/#"+target,hidden:true});document.body.append(link);link.click();link.remove();}
const shell=(()=>{
  const app=$("app"),header=document.querySelector(".app-header"),back=$("view-back"),context=$("view-kicker"),titleAction=$("view-title-action"),extra=$("header-extra"),bottom=$("shell-bottom"),bar=$("shell-action-bar"),capture=$("shell-capture"),flow=$("feedback-dock");
  let owner=null,route=null,customHeader=false,explicitActions=false,legacyDock=null;
  const feedbackHosts=new WeakMap();
  // focusHandler: the current route owner's focus handler; shownPath: the last finished route (focus rule, never the first).
  let focusHandler=null,shownPath=null;
  const updateSize=()=>{
    const held=typeof restartHoldActive==="function"&&restartHoldActive();
    const hasActions=bar.children.length>0,hasCapture=!capture.hidden&&capture.children.length>0;
    if(bottom.hidden!==Boolean(held||!hasActions&&!hasCapture))bottom.hidden=Boolean(held||!hasActions&&!hasCapture);
    bar.hidden=!hasActions;
    document.documentElement.style.setProperty("--shell-nav-space",getComputedStyle(app).getPropertyValue("--shell-nav-space"));
    // Document coordinates keep scrolling out of the mode decision; hysteresis avoids boundary oscillation.
    const chrome=getComputedStyle(bottom),hero=main.querySelector('[data-slot="readiness"],.readiness-hero'),number=value=>Number.parseFloat(value)||0;
    const naturalHeight=bar.getBoundingClientRect().height+capture.getBoundingClientRect().height+(hasActions&&hasCapture?number(chrome.rowGap):0)+number(chrome.paddingTop)+number(chrome.paddingBottom)+number(chrome.borderTopWidth)+number(chrome.borderBottomWidth);
    const navSpace=number(getComputedStyle(app).getPropertyValue("--shell-nav-space")),fixedHeight=Math.min(naturalHeight,Math.max(0,innerHeight-header.getBoundingClientRect().height-navSpace-24));
    const fixedTop=innerHeight-number(chrome.bottom)-fixedHeight,heroBottom=hero?hero.getBoundingClientRect().bottom+scrollY:0;
    const needsFlow=!bottom.hidden&&hero&&heroBottom+8>fixedTop+(bottom.dataset.placement==="flow"?-8:2);
    if(needsFlow){if(bottom.dataset.placement!=="flow")bottom.dataset.placement="flow";}else bottom.removeAttribute("data-placement");
    const size=bottom.hidden||needsFlow?0:Math.ceil(bottom.getBoundingClientRect().height);
    document.documentElement.style.setProperty("--shell-actions-space",size+"px");
    document.documentElement.style.setProperty("--shell-header-space",Math.ceil(header.getBoundingClientRect().height)+"px");
  };
  const clearActions=()=>{legacyDock=null;bar.replaceChildren();bar.removeAttribute("data-layout");bottom.removeAttribute("data-context");updateSize();};
  // One header model (#110): title (always visible) + optional title action, the full pill on every page and one action.
  const applyHeader=options=>{
    const sub=options.kind==="sub";
    header.dataset.kind=sub?"sub":"root";$("view-title").textContent=options.title||"";
    context.hidden=!sub||!options.context;context.textContent=sub&&options.context?options.context+" /":"";
    replace(titleAction,...(options.titleAction?[options.titleAction]:[]));titleAction.hidden=!options.titleAction;
    back.hidden=!sub||!options.back;
    if(options.back){back.href=options.back.href||options.back;back.setAttribute("aria-label",tr("shell.back_to","Back to {context}",{context:options.back.title||options.context||""}));}
    replace(extra,...(options.action?[options.action]:[]));updateSize();
  };
  // Route chrome without the header: current navigation entry, root flag, page layout. The phone bottom navigation stays on
  // sub-pages too (S1 B5, canvas), with the action bar above it.
  const applyRouteChrome=item=>{
    const root=routeIsRoot(item),current=item.root,page=ROUTES.find(entry=>entry.view===item.page)||{};
    app.dataset.shellRoot=String(root);if(page.layout)document.documentElement.dataset.layout=page.layout;else document.documentElement.removeAttribute("data-layout");
    document.querySelectorAll("[data-route]").forEach(link=>{if(link.dataset.route===current)link.setAttribute("aria-current","page");else link.removeAttribute("aria-current");});
  };
  const applyRouteHeader=item=>{
    const row=routeBridge(item),parent=routeParent(item),root=routeIsRoot(item);
    applyHeader({kind:root?"root":"sub",title:routeTitle(row&&row.title==="page"?item.page:item.view),context:parent?parent.title:AREAS[item.root].title(),back:parent,action:item.view==="device"?h("a",{class:"header-link",href:"/#device/diagnostics"},h("span",{class:"header-action-label",textRaw:ROUTE_META.diagnostics()[0]}),h("span",{"aria-hidden":"true",textRaw:"›"})):null});
    applyRouteChrome(item);
    const label=tr("shell.primary_nav","Primary navigation");$("mobile-nav").setAttribute("aria-label",label);$("desktop-nav").setAttribute("aria-label",label);
    document.querySelector(".skip-link").textContent=tr("shell.skip_content","Skip to content");
    bar.setAttribute("aria-label",tr("shell.actions","Page actions"));capture.setAttribute("aria-label",tr("shell.capture","Capture result"));
  };
  const adoptLegacy=()=>{
    if(!owner||owner.aborted||explicitActions)return;
    const dock=main.querySelector(".field-actions,.stakeout-actions");
    if(dock&&dock!==legacyDock){legacyDock=dock;replace(bar,dock);bar.dataset.layout="legacy";if(dock.classList.contains("stakeout-actions"))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");}
    updateSize();
  };
  const renderHost=(host,items,slot)=>{
    const language=globalThis.RtkI18n?RtkI18n.getLanguage():"en",previous=feedbackHosts.get(host);
    if(!previous||previous.language!==language||previous.slot!==slot||previous.items.length!==items.length||items.some((item,index)=>item!==previous.items[index])){
      replace(host,...items.map(feedbackNode));feedbackHosts.set(host,{language,slot,items:items.slice()});
    }
    if(host.hidden!==!items.length)host.hidden=!items.length;
  };
  // Page name (S1 B3): main is labelled by #view-title and the document title follows every title write, so history entries carry names.
  const name=$("view-title"),product=document.title;new MutationObserver(()=>{document.title=(name.textContent?name.textContent+" · ":"")+product;}).observe(name,{childList:true,characterData:true,subtree:true});
  addEventListener("resize",updateSize);
  new MutationObserver(adoptLegacy).observe(main,{childList:true,subtree:true});
  new MutationObserver(updateSize).observe(capture,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
  if(typeof ResizeObserver!=="undefined"){const resize=new ResizeObserver(updateSize);resize.observe(bottom);resize.observe(header);}
  return {
    beginRoute(item,signal){owner=signal;route=item;customHeader=false;explicitActions=false;focusHandler=null;clearActions();applyRouteHeader(item);if(signal)signal.addEventListener("abort",()=>{if(owner===signal){owner=null;focusHandler=null;clearActions();}},{once:true});},
    // Focus after a route change (#110 F2-12), for the owner only: a focus the mount set inside main or a still connected
    // chrome element (navigation, back, pill) keeps it; otherwise main takes it. Never on the first render or a re-render, with
    // a dialog open, or while a Measure activation is in flight (statusRefs.activation: the protected reveal needs body focus).
    finishRoute(item,signal){if(owner!==signal||signal&&signal.aborted)return;if(!customHeader){const projectTitle=item.view==="project"?$("view-title").textContent:null;applyRouteHeader(item);if(projectTitle)$("view-title").textContent=projectTitle;}adoptLegacy();const active=document.activeElement;if(shownPath!==null&&shownPath!==item.path&&!(active&&active!==document.body&&active.isConnected)&&!overlay.querySelector("dialog[open]")&&!(typeof statusRefs!=="undefined"&&statusRefs&&statusRefs.activation))main.focus({preventScroll:true});shownPath=item.path;},
    setHeader(options){if(options.signal&&options.signal!==owner||owner&&owner.aborted)return false;customHeader=true;applyHeader(options);return true;},
    setActionBar(nodes,layout="equal",signal=owner){if(signal&&signal!==owner||signal&&signal.aborted)return null;explicitActions=true;legacyDock=null;replace(bar,...(nodes==null?[]:Array.isArray(nodes)?nodes:[nodes]));bar.dataset.layout=layout;if(actionContext(route))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");updateSize();return bar;},
    captureSlot:()=>capture,
    flowNotices:()=>flow,
    renderFeedback(items,now){const measure=onMeasureScreen();renderHost(capture,measure?feedbackVisible(items.filter(item=>item.key==="capture"),"capture",now):[],"capture");renderHost(flow,feedbackVisible(measure?items.filter(item=>item.key!=="capture"&&!item.quietOnMeasure):items,"dock",now),"dock");flow.setAttribute("aria-label",tr("ui.feedback_region","Messages"));updateSize();},
    navigate(path){return shellNavigate(path,focusHandler);},
    replaceRoute(path,signal=owner){return shellReplaceRoute(path,signal,owner);},
    // One focus handler per route owner; a second registration replaces the first, a new route or an abort ends it.
    onFocus(fn,signal=owner){if(!signal||signal!==owner||signal.aborted)return false;focusHandler={fn,signal};return true;},
    replaceMount(path,signal=owner,{beforeWrite}={}){return shellReplaceMount(path,signal,()=>owner,beforeWrite);},
    // The owner's in-place write: route, chrome and action context follow; header and focus stay.
    adopt(item,signal){if(!signal||signal!==owner||signal.aborted)return false;route=item;applyRouteChrome(item);if(actionContext(item))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");return true;}
  };
})();
const LOADING_TEXT_DELAY_MS=1000;
function loadingElapsedSeconds(startedAt,now){return now-startedAt<LOADING_TEXT_DELAY_MS?null:Math.floor((now-startedAt)/1000);}
// Cancel of a whole-page load (E10): only the current route's controller; nothing is changed, so the page offers a retry and no connection state is touched.
function cancelLoading(controller){if(!(controller===activeController&&!controller.signal.aborted))return;controller.abort();const message=notice(tr("ui.loading_cancelled","Loading cancelled. Nothing was changed."),"warn");message.setAttribute("data-notice","load-cancelled");replace(main,message,iconButton("Try again",()=>renderRoute(),"primary"));main.setAttribute("aria-busy","false");}
// Skeleton with a status after LOADING_TEXT_DELAY_MS: what loads and the elapsed seconds; a cancel button only when the skeleton is the whole page (a direct child of main), never inside a section.
function skeleton(label){const controller=activeController,startedAt=performance.now(),cancel=h("button",{type:"button",class:"btn secondary","data-loading-cancel":"",hidden:true,text:tr("ui.loading_cancel","Cancel loading")}),elapsed=h("span",{class:"skeleton-elapsed"}),status=h("div",{class:"skeleton-status",hidden:true},h("span",{class:"skeleton-label",text:localText(label)}),elapsed,cancel),node=h("div",{class:"screen-skeleton","aria-label":localText(label)},h("span"),h("span"),h("span"),status);if(controller)cancel.addEventListener("click",()=>cancelLoading(controller));const timer=setInterval(()=>{if(!node.isConnected||controller&&controller.signal.aborted){clearInterval(timer);return;}const seconds=loadingElapsedSeconds(startedAt,performance.now());if(seconds===null)return;elapsed.textContent=tr("ui.loading_elapsed","… {seconds} s",{seconds});status.hidden=false;cancel.hidden=!(node.parentNode===main);},LOADING_TEXT_DELAY_MS);return node;}
function notice(message,kind="info"){return h("div",{class:"notice "+kind,role:kind==="critical"?"alert":"status",text:message});}
function frameTallyText(frames){return Object.entries(frames||{}).sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:a[0]>b[0]?1:0)).map(([frame,count])=>`${frame==="unknown"?tr("ui.frame_unknown_key","unknown"):frame} ${count}`).join(" · ");}
function frameNoticeInfo(project){if(!project)return null;if(project.mixed_frames)return{kind:"mix",text:tr("ui.frame_mix_warning","This project contains points in more than one reference frame: {frames}").split("{frames}").join(frameTallyText(project.frames))};if(project.unknown_frames)return{kind:"unknown",text:tr("ui.frame_unknown_warning","The reference frame of this project's RTK points is unknown. The field setup applies to new measurements only; assign a frame to the existing points in the project.")};return null;}
function frameMixHint(requiredFix){return requiredFix==="DGPS"?tr("ui.frame_mix_hint","DGPS fixes are in WGS84/ITRF, RTK fixes in the correction service's frame (about 0.7 to 0.9 m apart in Europe). Accepting DGPS mixes frames within a project."):"";}
// One click of an action button: a throw or a rejection goes to showError; a running promise keeps the button busy and disabled.
function runButtonAction(button,handler,event){if(button.disabled)return;const owned=()=>typeof button.kitAlive!=="function"||button.kitAlive();let result;try{result=handler(event);}catch(error){if(owned())showError(error);return;}if(result&&typeof result.then==="function"){button.disabled=true;button.classList.add("busy");button.setAttribute("aria-busy","true");Promise.resolve(result).catch(error=>{if(owned())showError(error);}).finally(()=>{if(button.isConnected&&owned()){button.disabled=false;button.classList.remove("busy");button.removeAttribute("aria-busy");if(button.kitRefresh)button.kitRefresh();}});}}
function iconButton(label,handler,kind="secondary"){if(label==="Restart device")label=tr("ui.device_restart","Restart device");const button=h("button",{type:"button",class:"btn "+kind,text:label});button.addEventListener("click",event=>runButtonAction(button,handler,event));return button;}
function fieldHelp(field,input){if(typeof field.help!=="function")return field.help?h("small",{text:field.help}):[];const note=h("small",{"data-hint":field.helpKey||field.name}),sync=()=>{const value=field.help(input.value);note.textContent=value||"";note.hidden=!value;};sync();input.addEventListener("change",sync);input.addEventListener("input",sync);return note;}
// Resolves only after the closed sheet's history entry is gone (dialog.sheetHistory), so the caller may navigate at once.
async function modal({title,description,fields=[],submit="Save",danger=false,requiresFix=false,submitGuard=null,content=[],onCreate=null,signal=null,cancelLabel=null}){return new Promise(resolve=>{const opener=document.activeElement,dialog=h("dialog",{class:"action-sheet","aria-labelledby":"sheet-title"}),form=h("form",{method:"dialog",class:"sheet-form"}),heading=h("h2",{id:"sheet-title",text:title});form.append(h("div",{class:"sheet-grip","aria-hidden":"true"}),heading);if(description)form.append(h("p",{class:"muted",text:description}));fields.forEach(field=>{let input;if(field.type==="select"){input=h("select",{name:field.name,required:field.required});field.options.forEach(option=>input.append(h("option",{value:option.value,textRaw:option.label,selected:option.value===field.value})));}else input=h(field.multiline?"textarea":"input",{name:field.name,type:field.type||"text",value:field.value||"",required:field.required,placeholder:field.placeholder&&localText(field.placeholder),maxLength:field.maxLength,inputMode:field.inputMode,min:field.min,max:field.max,step:field.step});if(field.validate)input.addEventListener("input",()=>input.setCustomValidity(field.validate(input.value)?"":localText(field.validationMessage||"Invalid value")));form.append(h("label",{class:"field"},h("span",{text:field.label}),input,fieldHelp(field,input)));});const cancel=iconButton(cancelLabel||tr("action.cancel","Cancel"),()=>dialog.close("cancel")),save=submit===null?null:iconButton(submit,()=>{},danger?"danger":"primary");if(save)save.type="submit";form.append(...[content].flat().filter(item=>item!=null),h("div",{class:"sheet-actions"},cancel,...(save?[save]:[])));const fixGuard=requiresFix&&save&&!(signal&&signal.aborted)?guardStaleSubmit(dialog,form,save,submitGuard):null;const abort=()=>dialog.close("cancel");form.addEventListener("submit",event=>{event.preventDefault();if(signal&&signal.aborted||!save||save.disabled)return;if(fixGuard&&!fixGuard())return;for(const field of fields){const input=form.elements[field.name];if(field.validate)input.setCustomValidity(field.validate(input.value)?"":localText(field.validationMessage||"Invalid value"));}if(!form.reportValidity())return;const values={};fields.forEach(field=>values[field.name]=form.elements[field.name].value.trim());dialog.returnValue="submit";dialog.close();Promise.resolve(dialog.sheetHistory).then(()=>resolve(values));});dialog.addEventListener("close",()=>{if(dialog.returnValue!=="submit")Promise.resolve(dialog.sheetHistory).then(()=>resolve(null));dialog.remove();if(signal)signal.removeEventListener("abort",abort);if(!(signal&&signal.aborted)&&opener&&opener.isConnected)opener.focus();});dialog.append(form);if(onCreate)onCreate(dialog,{form,cancel,save,heading,guard:fixGuard});if(signal&&signal.aborted){dialog.dispatchEvent(new Event("close"));return;}if(signal)signal.addEventListener("abort",abort,{once:true});overlay.append(dialog);dialog.showModal();const first=form.querySelector("input,select,textarea");if(first)first.focus();else (save||cancel).focus();});}
// Partial refresh bound to a section and to the view that showed it (E26): taken before the first await of an action;
// a section of a view that is gone ends silently, without renderRoute().
function sectionTarget(selector){const section=main.querySelector(selector);if(!section||!activeController)return null;return{section,signal:activeController.signal};}
async function refreshSection(target,fill){if(!target||target.signal.aborted||!target.section.isConnected)return;return fill(target.section,target.signal);}
