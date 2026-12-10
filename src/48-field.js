// SPDX-License-Identifier: AGPL-3.0-only
// Field frame (#112 L1a): the one mount of the measure page. Three places in artboard order (mode bar, lead, map, context);
// the content comes from a mode provider. Top-level bindings here never read later files at load (48 loads before 50/52/53).
// FieldModeProvider = {id:"measure"|"stakeout", liveDemand:"ui"|"stakeout", available(live,project)->{ok,reason,count},
//   mount({lead,map,context,actions,signal,routeSignal,route})->void|Promise}
// signal: the mode child signal, aborted on every mode change and on the route abort; providers bind live, timers, kit nodes
// and fetches to it. routeSignal: the route owner signal for every shell call and identity check.
// actions(nodes,layout) = signal.aborted ? null : shell.setActionBar(nodes,layout,routeSignal). The frame computes the
// stakeout availability from the project (A3) while no stakeout provider is registered (bridge until #113).
// A switch is serialised by fieldSwitchToken; ownership, locks and the line are checked after every await and once more
// right before the route is written (beforeWrite of shell.replaceMount); the child and the mode are committed only on success.
// A lost measure link locks leaving measure only: stakeout turns the ui live demand off, so that age never blocks the way back.
// The one write (the pause of the switch) goes through the W0 write boundary with a fence: an owner signal whose aborted getter
// re-checks switch token, page, project, line and the capture locks right before emission; a refused write carries notEmitted,
// any other failure leaves the outcome unknown and is reconciled from the device (pollLive). The page selects no project (R-164).
const FIELD_MODES=new Map();
let fieldSlots=null,fieldSwitchToken=0,fieldPending=null,fieldSwitchedAt=null;
function registerFieldMode(provider){FIELD_MODES.set(provider.id,provider);}
function fieldMode(){return fieldSlots&&fieldSlots.root.dataset.fieldMode||null;}
function fieldLive(){return store.state.live||{};}
function fieldLineId(){const line=fieldLive().active_line;return line?line.id:null;}
function fieldFence(check){return{get aborted(){return!check();}};}
function fieldCaptureBusy(live){return!!(captureRun||measurementRequestActive||((live||{}).measurement_progress||{}).active||feedbackItems.some(item=>item.key==="capture"&&item.kind==="running"));}
function fieldModeLocked(live){const busy=(FIELD_MODES.get(fieldMode())||{}).busy,reason=fieldCaptureBusy(live)?localText("Measurement running"):busy&&busy()||(overlay.querySelector("dialog[open]")?tr("kit.state.busy","Working"):transportLost()&&fieldMode()!=="stakeout"?tr("ui.link_lost","No connection"):null);return reason&&measureText("locked",{reason});}
function fieldAwaitingFreshLive(){return fieldSwitchedAt!==null&&!(liveAt>fieldSwitchedAt);}
function fieldReplaceMode(path,routeSignal,beforeWrite){return shell.replaceMount(path,routeSignal,{beforeWrite});}
async function fieldBeforeMode(next){
  const token=++fieldSwitchToken,slots=fieldSlots,live=fieldLive(),lineId=fieldLineId(),projectId=(live.active_project||{}).id,state=()=>(fieldLive().active_line||{}).state,alive=()=>token===fieldSwitchToken&&!!slots&&fieldSlots===slots&&!slots.signal.aborted,same=()=>fieldLineId()===lineId&&(fieldLive().active_project||{}).id===projectId,owned=()=>alive()&&fieldModeLocked(fieldLive())===null&&same(),ok=()=>owned()&&(next!=="stakeout"||state()!=="recording");fieldPending=null;
  if(!owned()||typeof fieldSetupBeforeRoute==="function"&&!await fieldSetupBeforeRoute()||!owned())return false;
  if(next==="stakeout"&&state()==="recording"){if(await ui.confirm({title:tr("field.mode_stakeout","Stake out"),description:tr("field.pause_for_stakeout","The running line is paused."),confirmLabel:localText("Pause"),signal:slots.signal}).result!==true||!owned())return false;
    if(state()==="recording")try{if(!await fieldPause(fieldFence(()=>owned()&&state()==="recording"&&!reactivationRun),()=>!alive()||!same()||state()!=="recording")){if(alive()&&same())showError(new Error(tr("field.pause_wait","Pause sent, but the device has not confirmed it yet – Measure stays open.")));return false;}}catch(error){if(!error.notEmitted){if(owned())showError(error);pollLive(true);}return false;}}
  if(!ok())return false;fieldPending={ok};return true;
}
// The pause of the switch (R-164): its answer adopts no line state and no revision is compared; the switch follows device data
// only. After the answer it waits until done() (a snapshot without the recording line, or the owner ended), at most
// FIELD_PAUSE_WAIT_MS with a status read; false = not confirmed, Measure stays with a message. A lost or aged link neither
// ends the wait nor hides that message (only leaving the page does). The wait belongs to the paused line in its project
// (same(): line id and project id as the store holds them): once either is gone, it ends silently.
const FIELD_PAUSE_WAIT_MS=6000;
async function fieldPause(fence,done){await api.post("/api/tracking",{action:"pause"},{signal:fence});const wait=new AbortController();return done()||new Promise(resolve=>{const end=ok=>{wait.abort();clearTimeout(timer);resolve(ok);},timer=setTimeout(end,FIELD_PAUSE_WAIT_MS,false);bindLive(wait.signal,()=>{if(done())end(true);});pollLive(true);});}
async function switchFieldMode(id){
  const slots=fieldSlots,pending=fieldPending,provider=FIELD_MODES.get(id),path=id==="stakeout"?"measure/stakeout":"measure";fieldPending=null;if(!slots||!pending||!pending.ok())return false;if(!provider){shell.navigate(path);return false;}
  ++requestSerial;const route=await fieldReplaceMode(path,slots.signal,pending.ok);if(!route||!pending.ok())return false;
  shell.setActionBar(null,undefined,slots.signal);const fresh=provider.liveDemand==="ui";fieldSwitchedAt=fresh?performance.now():null;fieldMountMode(provider,route,slots);if(fresh)pollLive(true);return true;
}
function fieldMountMode(provider,route,slots){const routeSignal=slots.signal;if(slots.child)slots.child.abort();const child=slots.child=new AbortController();routeSignal.addEventListener("abort",()=>child.abort(),{once:true,signal:child.signal});slots.entries=(slots.entries||0)+1;slots.root.dataset.fieldMode=provider.id;replace(slots.lead);replace(slots.map);replace(slots.context);fieldSyncModeSwitch();return provider.mount({lead:slots.lead,map:slots.map,context:slots.context,actions:(nodes,layout)=>child.signal.aborted?null:shell.setActionBar(nodes,layout,routeSignal),signal:child.signal,routeSignal,route,details:slots.details});}
// Open targets (R-S13-02, A3): from the stakeout overview of the project, never its sets, progress list or map data.
function fieldOpenTargetCount(overview){if(!overview||!Array.isArray(overview.sets))return null;let open=0;for(const set of overview.sets){if(!set||set.state!=="ok")continue;const done=set.progress||{},left=Number(set.targets)-Number(done.confirmed||0)-Number(done.skipped||0);if(!Number.isFinite(left))return null;open+=Math.max(0,left);}return open;}
function fieldStakeoutAvailable(project){const reason=!project?tr("field.mode_no_project","No project – choose one first"):project.failed?tr("field.mode_count_failed","Open targets could not be read"):project.openTargets===null?localText("Checking …"):project.openTargets===0&&!(project.pointCount>0)?tr("field.mode_no_targets","No targets – import them in the project"):fieldModeLocked(fieldLive());return{ok:!reason,reason:reason||null,count:project&&project.openTargets?tr("field.mode_open","{n} open",{n:capacityNumber(project.openTargets)}):null};}
// One overview read per project and mode entry, after the first paint (not per live revision: a recording line raises it with
// every vertex) and per stored point (a stakeout result is one), again when the page becomes visible or the link returns; a failed read is retried with the next two snapshots,
// then the switch names the failure. The last count stays while the same project rereads.
async function loadFieldProjectContext(project,signal){const slots=fieldSlots,key=project?project.id+"|"+slots.entries+"|"+project.point_count:"";if(!slots||slots.projectKey===key)return slots&&slots.project;slots.projectKey=key;const own=slots.project=project?{id:project.id,name:project.name,pointCount:project.point_count,openTargets:slots.project&&slots.project.id===project.id?slots.project.openTargets:null}:null;fieldSyncModeSwitch();if(own)try{const overview=await api.json("/api/stakeout?project_id="+encodeURIComponent(own.id),{signal,timeout:PROJECT_READ_TIMEOUT});if(slots.project===own&&!signal.aborted){own.openTargets=fieldOpenTargetCount(overview);slots.failed=0;fieldSyncModeSwitch();}}catch{if(slots.project===own&&!signal.aborted){if(++slots.failed<3)slots.projectKey=null;else{own.failed=true;fieldSyncModeSwitch();}}}return own;}
function fieldSyncModeSwitch(){const slots=fieldSlots;if(!slots||!slots.modeSwitch)return;const mode=fieldMode(),locked=fieldModeLocked(fieldLive()),stake=fieldStakeoutAvailable(slots.project),away=mode!=="measure"&&!!locked,off=mode!=="stakeout"&&!stake.ok;slots.modeSwitch.update({value:mode,options:[{value:"measure",label:tr("field.mode_measure","Measure"),disabled:away,reason:away?locked:null},{value:"stakeout",label:tr("field.mode_stakeout","Stake out"),disabled:off,reason:off?stake.reason:null,count:stake.count}]});}
async function mountField(route,signal,details=true){
  const modebar=h("div",{class:"field-modebar"}),lead=h("div",{class:"field-lead","data-field-slot":"lead"}),map=h("div",{class:"field-map","data-field-slot":"map"}),context=h("aside",{class:"field-side","data-field-slot":"context"}),id=route.page==="measure-stakeout"&&FIELD_MODES.has("stakeout")?"stakeout":"measure",root=h("section",{class:"field-layout","data-field-mode":id},modebar,lead,map,context),slots=fieldSlots={root,modebar,lead,map,context,signal,details,failed:0};
  signal.addEventListener("abort",()=>{if(fieldSlots===slots){fieldSlots=null;fieldPending=null;fieldSwitchedAt=null;}},{once:true});
  slots.modeSwitch=ui.segmented({label:tr("field.mode","Mode"),options:[],value:id,beforeChange:next=>fieldBeforeMode(next),onChange:next=>switchFieldMode(next).then(done=>{if(!done&&fieldSlots===slots)slots.modeSwitch.update({value:fieldMode()});return done;}),signal});modebar.append(slots.modeSwitch);
  replace(main,root);const sync=live=>{const lost=transportLost();if(slots.lost&&!lost)slots.projectKey=null;slots.lost=lost;fieldHeader(live);if(slots.painted)loadFieldProjectContext((live||{}).active_project||null,signal);fieldSyncModeSwitch();},refresh=()=>{if(!document.hidden){slots.projectKey=null;slots.failed=0;sync(fieldLive());}};fieldHeader(store.state.live);bindLive(signal,sync);document.addEventListener("visibilitychange",refresh,{signal});addEventListener("online",refresh,{signal});await fieldMountMode(FIELD_MODES.get(id),route,slots);
  if(!signal.aborted){slots.painted=true;sync(store.state.live);}
}
// Header (A4, R-S03-01): the project as title, the project switch as its title action and field setup as the one action.
function fieldHeader(live){const slots=fieldSlots;if(!slots)return;const project=(live||{}).active_project,title=project?project.name:localText("No project selected");if(!slots.chip){slots.chip=ui.button("text",{label:"⇄",signal:slots.signal,onActivate:()=>openFieldProjectSheet(slots.signal)});slots.chip.setAttribute("aria-label",tr("ui.switch_project","Switch project"));slots.setup=h("a",{class:"header-link field-setup-link",href:"/#measure/setup","aria-label":tr("ui.field_setup","Field setup")},h("span",{class:"header-action-label",textRaw:tr("ui.field_setup","Field setup")}),h("span",{class:"field-setup-icon","aria-hidden":"true",textRaw:"⚙"}));}if(slots.title!==title&&shell.setHeader({kind:"root",title,titleAction:slots.chip,action:slots.setup,signal:slots.signal}))slots.title=title;}
// Project switch (R-164, deviation from plan A4): the sheet writes nothing. A row of another project links to its page, where
// the reviewed activation control lives; while any line exists (also paused) foreign rows are disabled with the reason.
// The inline selection returns with the one selection owner of #116.
async function openFieldProjectSheet(signal){
  const tracking=await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT});if(signal.aborted)return;const active=tracking.active_project_id,lock=fieldLive().active_line&&tr("field.project_switch_line","Finish the line first");
  const rows=(tracking.projects||[]).slice().sort((a,b)=>(b.id===active)-(a.id===active)).map(project=>{const own=project.id===active,locked=!own&&lock;return ui.listRow({title:project.name,status:own?{kind:"ok",text:tr("projects.active","Active")}:null,disabled:!!locked,reason:locked||null,href:own||locked?null:"/#"+routeHash("project",{id:project.id}),signal});});
  return ui.sheet({title:tr("ui.switch_project","Switch project"),submit:null,signal,content:[...rows,ui.listRow({title:tr("app.projects","Projects")+" ›",href:"/#projects",signal})]});
}
