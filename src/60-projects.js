// SPDX-License-Identifier: AGPL-3.0-only

// The search query of each tab (Current, Archive) survives the views of a document.
const projectSearch=["",""];let projectLibraryView=null;
function libraryText(node,value){const next=String(value??"");if(node.textContent!==next)node.textContent=next;}
const libraryCount=(count,one,many)=>quantity(Number.isFinite(count)&&count>=0?count:"—",one,many);
// One kit row per project (S07-4, plan #116 E1): the row opens the project, its "…" opens the project's action sheet. The
// badge carries today's annotations (active tag, frame notice with data-notice="frames") and the rejected-quality notice.
function projectCard(project,tracking){
  const signal=activeController.signal,active=h("span",{class:"state-tag active-project"},ui.stateMark("ok",{size:22}),text(tr("projects.active","Active"))),warning=h("small",{class:"project-frame-warning","data-notice":"frames"},ui.stateMark("warn",{size:22}),h("span")),quality=h("small",{class:"project-frame-warning","data-notice":"quality"},ui.stateMark("warn",{size:22}),h("span",{text:tr("projects.quality_rejected","Last quality rejected")})),annotations=h("span",{class:"project-annotations"},active,warning,quality);
  let current={project,tracking};const open=()=>openProjectMenu(current.project,current.tracking,signal).catch(error=>showError(error)),label=name=>trText("ui.project_menu","Actions for {name}",{name});
  const node=ui.listRow({title:project.name,href:"/#"+routeHash("project",{id:project.id}),badge:annotations,signal,menu:{label:label(project.name),onActivate:open}});
  node.classList.add("project-card-wrap");node.primary.classList.add("project-card");node.menuButton.classList.add("project-menu");node.menuButton.dataset.projectMenu=project.id;
  // The menu's project and catalog come from every fresh read (finding 15), also when the list signature does not change.
  node.context=(next,catalog)=>{current={project:next,tracking:catalog};};
  node.updateProject=(next,catalog)=>{
    node.context(next,catalog);const selected=next.id===catalog.active_project_id,info=frameNoticeInfo(next),rejected=next.last_quality_accepted===false;
    node.update({title:next.name,sub:projectRowSub(next),badge:annotations,menu:{label:label(next.name),onActivate:open}});
    if(active.hidden===selected)active.hidden=!selected;if(quality.hidden===rejected)quality.hidden=!rejected;node.primary.classList.toggle("active",selected);
    if(warning.hidden===Boolean(info))warning.hidden=!info;
    if(info){if(warning.dataset.kind!==info.kind)warning.dataset.kind=info.kind;libraryText(warning.lastChild,info.kind==="mix"?tr("projects.mixed_frames","Multiple reference frames"):tr("projects.unknown_frame","Reference frame not recorded"));if(warning.getAttribute("aria-label")!==info.text)warning.setAttribute("aria-label",info.text);}
  };
  node.updateProject(project,tracking);return node;
}
// The row's sub line: counts (or "Empty") and the short device date (D9); no progress, quality or relative time.
function projectRowSub(project){return(project.line_count===0&&project.point_count===0?tr("projects.empty","Empty"):libraryCount(project.line_count,"line","lines")+" · "+libraryCount(project.point_count,"object point","object points"))+" · "+deviceDateText(project.updated_at||project.created_at);}
// The active project first (S07-6), then the catalog order.
function projectOrder(tracking){const projects=tracking.projects||[],active=projects.filter(item=>item.id===tracking.active_project_id);return[...active,...projects.filter(item=>!active.includes(item))];}
// The card's action sheet (#91 E2/E3) reuses the project view's actions. A chosen action runs once the sheet's own history step
// settled, and only while the view (signal) and the hash that opened the sheet are still current: the actions take the route's
// controller when called, so after a route change they would act for the new view. A route change closes the sheet unused.
// The promise ends without a call when the sheet closes unused, otherwise after the action; the focus goes back to the opener
// once the history step settled (unused: ⋯ is no longer busy then). The export sheet returns the focus to the opener itself.
function openProjectMenu(project,tracking,signal){return openProjectSheet(project,tracking,"project",signal,document.activeElement);}
function parseSurveyBackup(source){source=String(source||"").trim();if(!source)throw new Error("The backup file is empty.");try{const value=JSON.parse(source);if(value&&value.kind==="survey_backup"&&Array.isArray(value.projects))return value;}catch(_){}const payload={kind:"survey_backup",schema_version:5,profiles:[],projects:[],active_project_id:null,active_line_id:null,auto_distance_m:1},projects=new Map(),lines=new Map();let header=false,footer=false,count=0;source.split(/\r?\n/).forEach((raw,index)=>{if(!raw.trim())return;let value;try{value=JSON.parse(raw);}catch(_){throw new Error(capacityText("Invalid backup record on line {line}.",{line:index+1}));}if(++count>10202)throw new Error("The backup contains too many records.");if(value.record==="header"){if(header||value.kind!=="survey_backup"||![2,3,4,5].includes(value.schema_version))throw new Error("The survey backup header is invalid.");header=true;payload.schema_version=value.schema_version;payload.profiles=value.profiles||[];}else if(value.record==="project"){const project=Object.assign({},value.project||{},{lines:[],points:[]});if(!header||!project.id||projects.has(project.id))throw new Error("A project record is invalid.");payload.projects.push(project);projects.set(project.id,project);}else if(value.record==="line"){const project=projects.get(value.project_id),line=Object.assign({},value.line||{},{coordinates:[],measurements:[]});if(!project||!line.id||lines.has(line.id))throw new Error("A line record is invalid.");project.lines.push(line);lines.set(line.id,line);}else if(value.record==="vertex"){const line=lines.get(value.line_id);if(!line)throw new Error("A vertex precedes its line.");line.coordinates.push(value.coordinate);line.measurements.push(value.measurement);}else if(value.record==="asset"){const project=projects.get(value.project_id);if(!project)throw new Error("An object point precedes its project.");project.points.push(value.point);}else if(value.record==="footer"){if(footer)throw new Error("The backup has more than one footer.");footer=true;payload.active_project_id=value.active_project_id||null;payload.active_line_id=value.active_line_id||null;payload.auto_distance_m=value.auto_distance_m==null?1:value.auto_distance_m;}else if(value.record!=="integrity")throw new Error("The backup contains an unknown record.");});if(!header||!footer)throw new Error("The survey backup is incomplete.");return payload;}
// May the device have applied a tracking write whose answer is missing or unclear? (Classification by action and code.)
// Never sent: W0's mark, and the local refusal of trackingAction while a reactivation runs (a plain Error without a status;
// every transport failure has another name, every device answer a status). 507 tracking_storage_failed follows an applied
// journal event for journal actions (tests/test_http.py test_tracker_failures_are_read_from_the_survey_in_ram); for
// delete_archive it means "not published" (web.py _delete_archive). A 401 reaches callers as an unmarked AbortError: uncertain.
function trackingWriteUncertain(action,error){const e=error||{},status=e.status;if(e.notEmitted===true||status===undefined&&e.name==="Error")return false;if(!Number.isInteger(status))return true;if(status===507)return e.code!=="storage_reserve"&&action!=="delete_archive";return[500,502,504].includes(status);}
// The end of an owned run that did not get its own success answer (R-152): never sent / the device is busy with another
// storage maintenance (409 storage_busy) / outcome unknown / refused by the firmware. There is no way to "succeeded" here.
function storageOutcome(action,error){const e=error||{};return e.notEmitted===true?"not_sent":e.status===409&&e.code==="storage_busy"?"busy":e.reactivationUnknown||!e.reactivationFailed&&trackingWriteUncertain(action,e)?"unknown":"refused";}
// One owner for the storage operations the app starts (plan #116 unit E0; R-126, R-152).
// idle | running (asking → sent) | unknown (reload: nothing observed yet; lost: the own answer is missing; busy: maintenance
// was last observed running). Only an observation ends "unknown"; only the own answer ends a run as succeeded.
let storageRun={state:"unknown",reason:"reload",serial:0},storageSerial=0,storageProbe=null,storageProbeAt=-5000,storageTimer=0;const storageListeners=new Set();
function storageOperation(){const r=storageRun;return Object.freeze({state:r.state,kind:r.kind||null,subject:r.subject??null,phase:r.phase||null,startedAt:r.startedAt||null,reason:r.reason||null,serial:r.serial,last:r.last||null});}
function storageOperationSet(next){const previous=storageOperation();storageRun=next;const now=storageOperation();for(const listener of [...storageListeners]){try{listener(now,previous);}catch(error){console.error(error);}}}
function storageOperationSubscribe(listener,signal){if(signal&&signal.aborted)return;storageListeners.add(listener);if(signal)signal.addEventListener("abort",()=>storageListeners.delete(listener),{once:true});listener(storageOperation(),null);}
// The one check for every entry that must not overlap (the six kinds; every restart asks it in requestRestart before its hold):
// null or the reason. Asking is free: storageOperationReconcile alone decides whether and when the device is asked.
function storageOperationBlocked(){const r=storageRun;if(r.state==="idle")return null;storageOperationReconcile();return r.state==="unknown"&&r.reason!=="busy"?tr("projects.storage_unknown","The device has not confirmed its storage state yet. Checking …"):tr("projects.storage_running","A storage operation is running on the device. Wait until it has finished.");}
// Taken at the first user step. The token's signal ends with the run, with the page instance that started it and with the
// document: while asking, either ends the run at once (cancelled); after that it only keeps a write that was not emitted
// yet from being sent (W0 notEmitted). An emitted write is never touched.
// r5 (finding 24; R-181 finding 30: worded as a pending restart ATTEMPT - the POST may not have been sent yet): no run
// begins while the guided restart holds the page (restartHoldActive, src/82-restart-panel.js):
// the hold begins before the restart request waits for its token and lasts until the restart has been seen or refused,
// so neither order (storage first, restart second) can overlap. The check sits here, at the entry, and not in
// storageOperationBlocked(): requestRestart asks that right before its hold begins.
function storageOperationBegin(kind,subject){const refused=restartHoldActive()?tr("projects.restart_pending","A restart attempt is pending."):storageOperationBlocked();if(refused)return{refused};const controller=new AbortController(),signal=controller.signal,token={serial:++storageSerial,kind,subject,controller,signal},page=activeController&&activeController.signal,stop=()=>storageOperationEnd(token,"cancelled")||controller.abort();storageOperationSet({state:"running",kind,subject,phase:"asking",startedAt:Date.now(),serial:token.serial,token});addEventListener("pagehide",stop,{signal});if(page){if(page.aborted)stop();else page.addEventListener("abort",stop,{signal});}return{token};}
function storageOperationSent(token){if(storageRun.token!==token||storageRun.phase!=="asking"||token.signal.aborted)return false;storageOperationSet({...storageRun,phase:"sent"});return true;}
// Only the current run ends, and "cancelled" only while it is asking. "busy" and "unknown" keep the lock until an
// observation; "unknown" keeps the kind's check (what a fresh read shows afterwards, worded as an observation).
function storageOperationEnd(token,outcome,check){const r=storageRun;if(r.token!==token||outcome==="cancelled"&&r.phase!=="asking")return false;const last={kind:token.kind,subject:token.subject,outcome},open=outcome==="unknown"||outcome==="busy";storageOperationSet(open?{state:"unknown",kind:token.kind,subject:token.subject,startedAt:r.startedAt,reason:outcome==="busy"?"busy":"lost",serial:token.serial,check:outcome==="unknown"&&check||null,last}:{state:"idle",serial:token.serial,last});token.controller.abort();storageOperationReconcile();return true;}
// The one observation of "maintenance is running", and the only place that asks: at most one request in flight, starts at
// least 5 s apart whoever calls, none while the document is hidden. A read of a line that cannot exist is refused with
// 503 storage_busy while tracker.maintenance_active() (web.py _handle_tracking_attempt: every maintenance guard and the
// automatic checkpoint) and answered 404 line_not_found from RAM otherwise (tracking/summary.py iter_line_detail; the only
// 404 of this path); both
// bodies are a short JSON error. While the survey loads (503 survey_loading) nothing is concluded unless the device reports
// a start-up error. "No maintenance" is an observation of this moment, not the end of a particular request (R-140, R-152).
function storageOperationReconcile(){if(storageRun.state!=="unknown"||storageProbe||storageTimer)return storageProbe||Promise.resolve();if(document.hidden){document.addEventListener("visibilitychange",storageOperationReconcile,{once:true});return Promise.resolve();}const wait=storageProbeAt+5000-Date.now();if(wait>0){storageTimer=setTimeout(()=>{storageTimer=0;storageOperationReconcile();},wait);return Promise.resolve();}storageProbeAt=Date.now();return storageProbe=api.json("/api/tracking/line?project_id=0&line_id=0&limit=1",{timeout:5000}).then(()=>false,error=>error.code==="storage_busy"||(error.status===404||error.code==="survey_loading"&&((store.state.live||{}).tracking_startup||{}).state==="error"?false:null)).then(busy=>{storageProbe=null;const r=storageRun;if(busy===false){storageOperationSet({state:"idle",serial:r.serial,last:r.last||null});storageOperationSettled(r);}else{if(busy&&r.reason!=="busy")storageOperationSet({...r,reason:"busy"});storageOperationReconcile();}});}
// After the lock was released by an observation: cached survey data may have changed. A run whose own answer is missing
// reads the list once and reports what it shows, unless a newer run began.
function storageOperationSettled(run){forgetTrackingCache();const current=()=>storageSerial===run.serial;if(run.check)api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT}).then(fresh=>{if(current())showFeedback(Object.assign({key:"maintenance"},run.check(fresh)));},()=>{if(current())showFeedback({key:"maintenance",kind:"warn",text:tr("projects.check_failed","The device could not be asked; check the list later.")});});}
const storageEnded=()=>({kind:"warn",text:tr("projects.storage_ended","The device has ended the storage operation without confirming its result. Check the list.")});
// What a list read after an unconfirmed run shows, as an observation: never the success of that attempt (R-152).
const storageObserved=(name,shown)=>({kind:shown?"ok":"warn",text:shown?trText("projects.applied","“{name}”: the list read afterwards shows the change.",{name}):trText("projects.not_applied","“{name}”: the list read afterwards does not show the change.",{name})});
// A project action's page life (plan #116 E2, R-213 finding 4): its signal ends with the page instance and with pagehide;
// the caller ends it in finally, which removes both listeners.
function pageLife(view){const life=new AbortController(),stop=()=>life.abort(),options={signal:life.signal};addEventListener("pagehide",stop,options);if(view){if(view.aborted)stop();else view.addEventListener("abort",stop,options);}return life;}
// After a write without a clear answer: "not confirmed" at once, then one read owned by the action (it also runs after the page
// ended; no store write). decide(fresh) words what that read shows ({kind,text}), never a success of the write.
async function reconcileTrackingWrite(key,pending,decide){showFeedback({key,kind:"warn",text:pending});let fresh;try{fresh=await api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT});}catch(_){showFeedback({key,kind:"warn",text:pending+" "+tr("projects.check_failed","The device could not be asked; check the list later.")});return null;}forgetTrackingCache();const outcome=decide(fresh);showFeedback({key,...outcome,ttl:outcome.kind==="ok"?FEEDBACK_SUCCESS_MS:undefined});return fresh;}
// One owned run (#21c key "maintenance"): begin → ask (every wait takes the token's signal) → sent → send → end. Succeeded
// only when send returned the run's own answer; every other end comes from storageOutcome. A refused entry shows its
// reason as a notice of its own that expires, so the holder's notice stays. quiet leaves the presentation to the caller,
// raise rethrows what the firmware or W0 said (callers that showed errors themselves).
async function maintenanceAction(kind,subject,run){const dock=(level,text,ttl)=>run.quiet||showFeedback({key:"maintenance",kind:level,text,ttl}),begun=storageOperationBegin(kind,subject);if(begun.refused){run.quiet||showFeedback({kind:"warn",text:begun.refused,ttl:FEEDBACK_NOTICE_MS});return{outcome:"blocked",text:begun.refused};}const token=begun.token;let value=null,result,error,outcome="succeeded";try{value=await run.ask(token.signal);}catch(failure){if(storageOperationEnd(token,"cancelled"))throw failure;}if(!value||!storageOperationSent(token)){storageOperationEnd(token,"cancelled");return{outcome:"cancelled"};}if(run.running)dock("running",run.running);try{result=await run.send(token.signal,value);}catch(failure){error=failure;outcome=storageOutcome(run.action,error);}storageOperationEnd(token,outcome,run.check);if(!error){const shown=run.done&&run.done(result);if(shown)dock(shown.kind,shown.text,shown.ttl);return{outcome,result};}const known=outcome!=="unknown",text=known?rejectionInfo(error).text:tr("projects.storage_unknown","The device has not confirmed its storage state yet. Checking …");if(run.raise&&known)throw error;dock(known?"critical":"warn",text);return{outcome,error,text};}
function restoreSummaryText(result){const r=result||{},projects=Array.isArray(r.projects)?r.projects.length:Number(r.projects),points=r.features!=null&&Number.isFinite(Number(r.features))?Number(r.features):Array.isArray(r.projects)?r.projects.reduce((sum,project)=>sum+(Number(project&&project.feature_count)||0),0):null;return Number.isFinite(projects)&&r.projects!=null&&points!==null?tr("ui.restore_done","Survey backup restored: {projects} projects, {points} points",{projects,points}):tr("ui.restore_done_plain","Survey backup restored");}
// Android can return focus before its document provider delivers the file.
// Keep the input attached until selection, explicit cancellation or the end of the run.
function pickSurveyFile(signal){
  if(signal.aborted)return Promise.resolve(null);
  return new Promise((resolve,reject)=>{
    const input=h("input",{type:"file",hidden:true,accept:".ndjson,.json,application/x-ndjson,application/json,application/octet-stream"});
    const stop=new AbortController(),options={signal:stop.signal},key="restore-file";
    const finish=()=>{
      stop.abort();
      input.remove();
      dismissFeedback(key);
    };
    const settle=file=>{
      if(stop.signal.aborted)return;
      finish();
      resolve(file||null);
    };
    const cancel=()=>settle(null);
    const dismissed=()=>{
      cancel();
      showWarning(tr("projects.restore_picker_dismissed","File selection closed. Choose the survey backup again to continue."),key);
    };
    input.addEventListener("change",()=>{
      const file=input.files[0];
      if(file)settle(file);
      else dismissed();
    },options);
    input.addEventListener("cancel",dismissed,options);
    signal.addEventListener("abort",cancel,options);
    document.body.append(input);
    showFeedback({key,kind:"running",
      text:tr("projects.restore_choose_file","Choose the survey backup in the file picker."),
      actions:[{label:tr("action.cancel","Cancel"),run:cancel}]});
    try{input.click();}catch(error){finish();reject(error);}
  });
}
// Owned from the file picker; the promise ends with the whole flow.
async function restoreSurvey(){
  const view=activeController&&activeController.signal;
  try{
    const run=await maintenanceAction("restore",null,{action:"restore",running:tr("ui.restoring_survey","Restoring survey data …"),check:storageEnded,
      ask:async signal=>{const file=await pickSurveyFile(signal);if(!file)return null;const source=await file.text(),ndjson=isNdjsonBackup(source);if(signal.aborted)return null;const backup=ndjson?null:parseSurveyBackup(source);return await modal({title:"Restore survey backup",description:"All projects will be replaced. This cannot be undone.",submit:"Restore backup",danger:true,signal})&&{file,backup};},
      send:async(signal,{file,backup})=>{if(backup)return trackingAction("restore",{backup},undefined,signal);const result=await(await api.write("/api/tracking/import","POST",file,"application/x-ndjson",300000,signal)).json();applyTrackingMutation(result);return result;},
      done:result=>({kind:"ok",text:restoreSummaryText(result),ttl:FEEDBACK_NOTICE_MS})});
    if(run.outcome==="succeeded"){forgetTrackingCache();if(!(view&&view.aborted))renderRoute();reportLegacySkipped(run.result);}
  }catch(error){if(!(view&&view.aborted))showError(error);}
}

async function compactSurvey(){const view=activeController&&activeController.signal,run=await maintenanceAction("compact",null,{action:"compact",running:tr("ui.optimizing_storage","Optimizing recording storage …"),check:storageEnded,ask:signal=>modal({signal,title:"Optimize recording storage",description:"Rewrite the recording journal without changing survey data?",submit:"Optimize"}),send:signal=>trackingAction("compact",{},undefined,signal),done:()=>({kind:"ok",text:tr("ui.optimize_done","Recording storage optimized"),ttl:FEEDBACK_SUCCESS_MS})});if(run.outcome!=="succeeded")return;forgetTrackingCache();if(!(view&&view.aborted))renderRoute();}
// S08-3 (plan #116 E4): points · lines · date · size, always in this order; no "schema".
function archiveMeta(item){return[libraryCount(item.point_count,"point","points"),libraryCount(item.line_count,"line","lines"),deviceDateText(item.archived_at),Number.isFinite(item.size_bytes)&&item.size_bytes>=0?exportSizeText(item.size_bytes):"—"].join(" · ");}
// S08-1/5: one kit row with its "…" and "Reactivate" beside it (from 900 px); on a phone both hide and the row opens the sheet
// with all actions. The button is not busy for minutes: syncRun mirrors the storage owner (only its state and its blocked
// reason, never the dock): the row of the archive the run works on names it, an archive whose project is already in
// Current says so (cleanup pending, archive retained), Reactivate is locked with the owner's reason.
function archiveCard(item,signal){
  let current=item,catalog={};
  const open=()=>openArchiveSheet(current,signal).catch(error=>showError(error)),menu=name=>({label:trText("ui.project_menu","Actions for {name}",{name}),onActivate:open});
  const reactivate=ui.button("secondary",{label:localText("Reactivate"),subtitle:tr("projects.reactivate_time","takes minutes"),signal,onActivate:()=>{reactivateArchive(current).catch(error=>showError(error));}});
  const row=ui.listRow({title:item.name,signal,onActivate:open,menu:menu(item.name)}),node=h("div",{class:"archive-card"},row,reactivate);
  reactivate.dataset.archiveAction="reactivate";
  node.syncRun=run=>{const blocked=run.state==="idle"?null:storageOperationBlocked(),own=run.state==="running"&&run.subject===current.id;
    row.update({status:own?{kind:"busy",text:run.kind==="delete_archive"?tr("projects.deleting","Deleting …"):run.kind==="verify"?tr("projects.checking","Checking archive …"):tr("projects.reactivating","Reactivating …")}:(catalog.projects||[]).some(project=>project.id===current.project_id)?{kind:"warn",text:tr("projects.archive_project_active","Project is already in Current")}:null});
    reactivate.update({disabled:Boolean(blocked),reason:blocked});};
  node.updateArchive=(next,tracking)=>{current=next;catalog=tracking||{};node.dataset.archiveId=next.id;node.setAttribute("aria-label",next.name);row.update({title:next.name,sub:archiveMeta(next),badge:stakeoutArchiveMark(next)||null,menu:menu(next.name)});node.syncRun(storageOperation());};
  node.updateArchive(item);return node;
}
let archiveSheetOwner=null;
// The archive sheet (S08-5): Reactivate · Download · Verify (the storage owner runs it) · its result · Delete. The sheet lives
// with its page and the document (pageLife, W19); a chosen action runs once the sheet's history step settled and only while
// both live and the archive route is current. A verify result paints only into the open sheet (W20).
async function openArchiveSheet(item,signal){
  if(signal.aborted||leavingDocument||archiveSheetOwner)return;
  const life=pageLife(signal),live=life.signal,sheet=new AbortController(),blocked=storageOperationBlocked();let chosen=null,dialog;
  try{
  const pick=run=>()=>{if(dialog.open&&!live.aborted){chosen=run;dialog.close("action");}},tag=(name,button)=>{button.dataset.archiveAction=name;return button;};
  const mark=ui.stateMark("na",{signal:sheet.signal}),message=h("span"),result=h("p",{class:"archive-result",role:"status",hidden:true},mark,message);
  const show=(state,text)=>{if(sheet.signal.aborted)return;mark.update({state});libraryText(message,text);result.hidden=false;};
  const reactivate=tag("reactivate",ui.button("primary",{label:localText("Reactivate"),subtitle:tr("projects.reactivate_note","Takes several minutes; the device accepts no survey changes meanwhile."),disabled:Boolean(blocked),reason:blocked,signal:live,onActivate:pick(()=>reactivateArchive(item))}));
  const download=h("a",{class:"btn secondary","data-archive-action":"download",href:"/api/tracking/export?format=archive&archive_id="+encodeURIComponent(item.id),text:localText("Download")});
  const verify=tag("verify",ui.button("secondary",{label:localText("Verify"),subtitle:tr("projects.verify_note","reads only"),signal:live,onActivate:()=>{show("busy",tr("projects.checking","Checking archive …"));return verifyArchive(item,{signal:sheet.signal,onResult:outcome=>show(outcome.state,outcome.text.includes("archive_missing")?tr("projects.archive_missing","The archive file is missing on the device. Delete this entry to clear it."):outcome.text)});}}));
  const remove=tag("delete",ui.button("danger",{label:localText("Delete"),disabled:Boolean(blocked),reason:blocked,signal:live,onActivate:pick(()=>deleteArchive(item))}));
  dialog=ui.sheet({title:item.name,description:archiveMeta(item),submit:null,signal:live,className:"archive-sheet",content:[reactivate,download,verify,result,remove],onCreate:node=>node.addEventListener("close",()=>sheet.abort(),{once:true})});
  archiveSheetOwner=dialog;
  try{await dialog.result;}finally{if(archiveSheetOwner===dialog)archiveSheetOwner=null;}
  if(chosen&&!live.aborted&&!leavingDocument&&currentRoute().path==="archive")return chosen();
  }finally{life.abort();}
}
// Owned by the storage owner; the owner's end never depends on the card or sheet (signal only limits the presentation).
async function verifyArchive(item,{signal,onResult}={}){const unavailable=tr("projects.check_unavailable","Archive could not be checked"),run=await maintenanceAction("verify",item.id,{action:"verify_archive",quiet:true,check:()=>({kind:"warn",text:unavailable}),ask:()=>true,send:owner=>trackingAction("verify_archive",{archive_id:item.id},undefined,owner)}),result=run.result||{},valid=result.valid===true,outcome=run.outcome==="succeeded"?{state:valid?"ok":result.valid===false?"fail":"warn",text:valid?capacityText("Archive “{name}” verified",{name:item.name}):(result.valid===false?tr("projects.invalid_archive","Invalid archive"):unavailable)+(result.error?": "+result.error:"")}:{state:"warn",text:unavailable+": "+run.text};if(signal&&signal.aborted||run.outcome==="cancelled")return;if(onResult)onResult(outcome);else if(valid)showSuccess(outcome.text);else showError(new Error(outcome.text));}
// The library, the archive and a project page (Ruling D1: before its skeleton and read) reopen from the route cache (#29b E2/E3/E5):
// a cached render sets neither the store nor the connection; fresh data does.
// Pure (review #29b): only what renderLibrary, projectCard, the library tabs and archiveCard show; /api/tracking also carries the
// fix, the streak, the measurement progress and the active line's timing, which change on every read and are not shown here.
// The device clock only ages the "Updated …" texts and is left out as before; the journal size counts as shown (0.1 KB).
function trackingSignature(tracking){const t=tracking||{};return JSON.stringify([t.active_project_id??null,Boolean(t.active_line),t.storage_bytes==null?null:fmt(t.storage_bytes/1024,1),(t.projects||[]).map(p=>[p.id,p.name,p.line_count,p.point_count,p.feature_count??null,p.progress??null,p.last_quality_accepted??null,p.updated_at||p.created_at||null,Boolean(p.mixed_frames),Boolean(p.unknown_frames),p.mixed_frames?p.frames||null:null]),(t.archives||[]).map(a=>[a.id,a.project_id??null,a.name,a.point_count,a.line_count,a.schema_version,a.archived_at??null,a.size_bytes??null,a.sha256??null,a.stakeout_data===true])]);}
function trackingFresh(tracking){store.set({tracking});setConnection("Projects updated","ok");}
// Reuse the bounded route cache's catalog; own mutations already invalidate it.
// Incomplete metadata must not turn an unknown count into a displayed zero.
function cachedProjectMetadata(route){const entry=cacheGet({view:"projects",path:"projects"}),tracking=entry&&entry.data,project=(tracking&&tracking.projects||[]).find(item=>item.id===route.params.id);return project&&typeof project.name==="string"&&[project.line_count,project.point_count].every(value=>Number.isFinite(value)&&value>=0)?{tracking,savedAt:entry.savedAt}:null;}
// The first start's checklist (S41-3), pure: link is the pill's decision (pillState, R-63), never the packet's own age, so
// "held" (old packet or stale fix) is never ok. The third row carries the field setup link.
function firstStartRows(live,link){const l=live||{},fix=l.current_fix,fresh=link==="live",rtcm=l.rtcm||{},height=(l.measurement_defaults||{}).antenna_height_m,set=Number.isFinite(height);return[fresh?[fix&&[4,5].includes(Number(fix.qual))?"ok":"warn",trText("projects.first_receiver","Receiver connected · {fix}",{fix:fixLabel(fix)})]:link==="held"?["stale",tr("projects.first_held","Last values are old")]:["na",tr("projects.first_no_link","No current data from the device")],fresh&&!rtcm.stale&&Number.isFinite(rtcm.epoch_age_sec)?["ok",trText("projects.first_corrections","Corrections · {age} s",{age:fmt(rtcm.epoch_age_sec,1)})]:["warn",tr("projects.first_no_corrections","No current corrections")],set&&height>0?["ok",trText("projects.first_antenna","Antenna height {height}",{height:fmt(height,3)+" m"}),true]:["warn",trText("projects.first_antenna_check","Antenna height {height} – check",{height:set?fmt(height,3)+" m":"—"}),true]];}
// S41-3: the first start without a project - one state, one cause, one action; the checklist sits outside the state form
// with its own signs of life (the store and a one-second tick), so silence greys it like the pill. The page's end
// (navigation, Offline, sign-out) or the document's (pagehide) paints "no current data" first and then unsubscribes (N8);
// updates while the document is hidden are rejected.
function projectsFirstStart(signal){
  const checks=h("ul",{class:"projects-first-checks"}),setup=h("a",{class:"text-link",href:"/#measure/setup",text:tr("projects.first_setup","Field setup ›")});
  const node=h("section",{class:"projects-first-start"},h("div",{class:"projects-first-form","data-state-form":""},h("b",{"data-part":"state",text:tr("projects.first_title","No project yet")}),h("p",{"data-part":"cause",text:tr("projects.first_cause","Every measurement belongs to a project. Create the first one; you can activate it for measurement right away.")}),ui.button("primary",{label:tr("projects.first_create","Create the first project"),onActivate:createProject,signal})),checks,h("p",{},h("span",{text:tr("projects.first_other","Archive from another device?")+" "}),ui.button("text",{label:tr("projects.first_restore","Restore a survey data backup"),onActivate:restoreSurvey,signal})));
  let shown="";const paint=(live,link)=>{const rows=firstStartRows(live,link),key=JSON.stringify(rows);if(key===shown)return;shown=key;replace(checks,rows.map(([mark,label,more])=>h("li",{},ui.stateMark(mark,{size:22}),h("span",{textRaw:label}),more?setup:null)));};
  const end=new AbortController(),own=end.signal,stop=()=>end.abort();signal.addEventListener("abort",stop,{once:true,signal:own});addEventListener("pagehide",stop,{signal:own});
  node.update=live=>{if(!own.aborted&&!document.hidden&&!node.hidden)paint(live,pillState(liveView(livePollIntervalMs(currentRoute().path)),live));};
  const off=store.subscribe(next=>node.update(next.live)),tick=setInterval(()=>node.update(store.state.live),1000);
  own.addEventListener("abort",()=>{if(!node.hidden)paint(store.state.live,"lost");off();clearInterval(tick);},{once:true});
  return node;
}
// Bridge until #118 shows the survey backup under Device › Maintenance (S07-7): today's node, unchanged; the journal value
// is node.journalValue. #118 deletes this function and its one call in renderProjectLibrary.
function libraryBackupBridge(tracking,signal){const journalValue=h("b"),node=h("details",{class:"tool-card data-management"},h("summary",{text:tr("ui.data_management_title","Survey data backup & data management")}),h("p",{class:"muted",text:tr("ui.data_management_scope","Backs up and restores all projects with their points. The device configuration (Wi-Fi, NTRIP, measurement settings) is backed up separately under Device → Maintenance.")}),h("a",{class:"text-link",href:"/#device/maintenance",text:tr("ui.route_maintenance","Maintenance")}),h("div",{class:"data-row"},h("span",{text:"Recording journal"}),journalValue),h("div",{class:"inline-actions"},h("a",{class:"btn secondary",href:"/api/tracking/export?format=backup",text:tr("ui.survey_backup_download","Download survey data backup")}),ui.button("secondary",{label:localText("Restore backup"),onActivate:restoreSurvey,signal}),ui.button("secondary",{label:localText("Optimize storage"),onActivate:compactSurvey,signal})));node.journalValue=journalValue;return node;}
// W30 (plan #116 E4): each library instance follows the storage owner. Every change reaches its rows (syncRun); an end
// this instance did not cause - out of "unknown", or of a run that began before it - reads the list once. A run it began
// itself rebuilds through its own action (no second read). No tick and no polling; the subscription ends with the
// instance and with the document (pageLife: pagehide). Archive only: Current reads nothing on its own (R-244, below).
// Current compares every paint (the first one too) and every live packet with the live data - the active project and its
// point/line counts, exactly - and shows "not confirmed" (view.mark) on a mismatch or while its route's last list read
// failed (libraryFailed: only an accepted fresh read clears it, a cached render keeps it). Reload is one mount through the
// route cache (SWR), never beside a running route read (libraryReading), never after the instance or the document ended.
let libraryFailed=0,libraryReading=null;
function libraryDoubt(view){const live=store.state.live,a=live&&live.active_project||{},t=view.tracking,p=(t.projects||[]).find(x=>x.id==a.id)||{};view.mark(libraryFailed||live&&(a.id!=t.active_project_id||a.point_count!=null&&a.point_count+" "+a.line_count!=p.point_count+" "+p.line_count));}
function libraryLoad(signal){const life=pageLife(signal);libraryReading=signal;return api.json("/api/tracking",{signal:life.signal,timeout:PROJECT_READ_TIMEOUT}).catch(error=>{if(!life.signal.aborted){libraryFailed=1;if(projectLibraryView?.signal===signal)libraryDoubt(projectLibraryView);}throw error;}).finally(()=>{life.abort();if(libraryReading===signal)libraryReading=null;});}
function libraryFresh(tracking){libraryFailed=0;trackingFresh(tracking);}
function libraryFollowsOwner(view,signal){const life=pageLife(signal).signal;if(!view.archive){view.reload=()=>{if(!life.aborted&&!libraryReading)renderRoute();};life.addEventListener("abort",store.subscribe(()=>{if(!life.aborted)libraryDoubt(view);}),{once:true});return;}view.createdAt=Date.now();storageOperationSubscribe((now,previous)=>{view.cards.forEach(card=>card.syncRun?.(now));if(previous&&now.state==="idle"&&(previous.state==="unknown"||previous.state==="running"&&previous.startedAt<view.createdAt)&&!life.aborted){forgetTrackingCache();renderRoute();}},life);}
// S07 (plan #116 E1): the shell's one heading with "New project" as the header action, Current/Archive as link tabs (they
// replace the entry, so Back leaves the area) and the search beside them; each tab keeps its own query.
function renderProjectLibrary(tracking,stamp,archive){
  const signal=activeController.signal;
  let view=projectLibraryView;
  if(!view||view.signal!==signal||view.archive!==archive){
    const list=h("div",{class:archive?"archive-library":"project-list"}),first=archive?null:projectsFirstStart(signal),emptyText=h("p"),reset=ui.button("secondary",{label:tr("projects.reset_search","Reset search"),signal,onActivate:()=>{projectSearch[+archive]="";view.search.update({value:"",reset:++view.reset});view.filter();view.search.input.focus();}}),empty=ui.card({content:[emptyText,reset]}),stampSlot=h("div");
    const tabs=ui.tabs({label:tr("app.projects","Projects"),value:archive?"archive":"current",signal,items:[{id:"current",label:tr("projects.tab_current","Current"),href:"/#projects"},{id:"archive",label:tr("projects.tab_archive","Archive"),href:"/#archive"}]});
    const searchLabel=archive?tr("projects.search_archive","Find an archive"):tr("projects.search","Find a project"),search=ui.field({label:searchLabel,placeholder:searchLabel,type:"search",maxLength:80,value:projectSearch[+archive],signal,onInput:event=>{projectSearch[+archive]=event.target.value;view.filter();}});
    const create=ui.button("primary",{label:localText("New project"),onActivate:createProject,signal}),head=h("div",{class:"project-library-head"},tabs,search),bridge=archive?null:libraryBackupBridge(tracking,signal),doubt=archive?null:h("p",{class:"inline-actions library-doubt",role:"status",hidden:true},h("span",{"aria-hidden":"true",text:"⚠"}),h("span",{text:tr("projects.list_unconfirmed","List not confirmed by the device.")}),ui.button("secondary",{label:tr("projects.reload","Reload"),signal,onActivate:()=>view.reload()}));
    tabs.classList.add("project-library-tabs");search.classList.add("project-search");search.firstChild.classList.add("visually-hidden");empty.classList.add("project-library-empty");
    replace(main,head,stampSlot,doubt||[],first||[],list,empty,archive?h("p",{class:"muted library-help",text:tr("projects.archive_note","Archives do not count toward point capacity but use device storage; Reactivate brings a project back to Current.")}):bridge);
    view=projectLibraryView={signal,archive,tabs,search,create,head,first,list,empty,emptyText,resetButton:reset,reset:0,cards:new Map(),stampSlot,journalValue:bridge&&bridge.journalValue,tracking,signature:null,mark:v=>{if(doubt.hidden!==!v)doubt.hidden=!v;}};
    view.filter=()=>{const wanted=projectSearch[+archive].toLowerCase(),items=(archive?view.tracking.archives:view.tracking.projects)||[];let visible=0;for(const item of items){const card=view.cards.get(item.id),show=item.name.toLowerCase().includes(wanted);if(card&&card.hidden===show)card.hidden=!show;if(show)visible++;}const total=items.length,missing=!visible&&(archive||total>0);if(view.empty.hidden!==!missing)view.empty.hidden=!missing;libraryText(view.emptyText,total?tr("projects.no_matches","No matching projects."):tr("ui.archive_empty","No archived projects."));if(view.resetButton.hidden!==!total)view.resetButton.hidden=!total;};
    signal.addEventListener("abort",()=>{if(projectLibraryView===view)projectLibraryView=null;},{once:true});
    libraryFollowsOwner(view,signal);
  }
  view.tracking=tracking;if(!archive)libraryDoubt(view);
  if(stamp&&view.stampSlot.firstChild!==stamp)replace(view.stampSlot,stamp);
  if(!archive)for(const item of tracking.projects||[])view.cards.get(item.id)?.context(item,tracking);
  const signature=trackingSignature(tracking)+String(globalThis.RtkI18n&&RtkI18n.getLanguage());if(view.signature===signature)return;view.signature=signature;
  const projects=tracking.projects||[],archives=tracking.archives||[];
  if(view.journalValue)libraryText(view.journalValue,tracking.storage_bytes==null?"—":fmt(tracking.storage_bytes/1024,1)+" KB");
  view.tabs.update({items:[{id:"current",label:tr("projects.tab_current","Current"),count:String(projects.length),href:"/#projects"},{id:"archive",label:tr("projects.tab_archive","Archive"),count:String(archives.length),href:"/#archive"}]});
  // The first start (no projects) has its own one action, so the header has none; without archives the tabs go too.
  const fresh=!archive&&!projects.length;
  shell.setHeader({kind:"root",title:routeTitle("projects"),context:AREAS.projects.title(),back:null,action:fresh?null:view.create,signal});
  if(view.first){if(view.first.hidden===fresh)view.first.hidden=!fresh;if(fresh)view.first.update(store.state.live);}
  view.head.hidden=fresh&&!archives.length;view.search.hidden=fresh;
  const items=archive?archives:projectOrder(tracking),kept=new Set(),nodes=items.map(item=>{kept.add(item.id);let card=view.cards.get(item.id);if(!card){card=archive?archiveCard(item,signal):projectCard(item,tracking);view.cards.set(item.id,card);}if(archive)card.updateArchive(item,tracking);else card.updateProject(item,tracking);return card;});
  for(const [id,card] of view.cards)if(!kept.has(id)){card.remove();view.cards.delete(id);}
  const focused=document.activeElement;let next=view.list.firstElementChild;
  for(const node of nodes){if(node===next)next=next.nextElementSibling;else view.list.insertBefore(node,next);}
  if(focused!==document.activeElement&&document.activeElement===document.body&&focused.isConnected&&view.list.contains(focused)&&!signal.aborted)focused.focus({preventScroll:true});
  view.filter();
}
function renderLibrary(tracking,stamp){renderProjectLibrary(tracking,stamp,false);}
// The library gets every revalidation (no swrMount signature): renderProjectLibrary refreshes each row's menu context and
// compares the signature itself before it rebuilds anything (plan #116 E2, finding 15).
async function mountProjects(route,signal){storageOperationReconcile();if(route.path.startsWith("projects/")){const entry=cacheGet(route),validated=takeValidatedProjectView(route,entry);if(entry)return mountProjectDetail(entry.data.tracking,signal,{map:entry.data.map,savedAt:entry.savedAt,bootId:entry.data.bootId,validated:Boolean(validated),mapConfirmed:Boolean(validated&&validated.mapConfirmed)});const metadata=cachedProjectMetadata(route);if(metadata){metadata.read=api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT}).then(tracking=>({tracking}),error=>({error}));return mountProjectDetail(metadata.tracking,signal,null,metadata);}replace(main,skeleton("Loading projects"));const tracking=await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT});if(signal.aborted)return;store.set({tracking});return mountProjectDetail(tracking,signal);}await swrMount(route,signal,{label:"Loading projects",load:libraryLoad,render:renderLibrary,fresh:libraryFresh});}
function renderArchive(tracking,stamp){renderProjectLibrary(tracking,stamp,true);}
async function mountArchive(route,signal){storageOperationReconcile();await swrMount(route,signal,{label:"Loading projects",load:s=>api.json("/api/tracking",{signal:s,timeout:PROJECT_READ_TIMEOUT}),render:renderArchive,signature:trackingSignature,fresh:trackingFresh});}
// The one owner of the project choice in this document (plan #116 E3a). Every select_project goes out on the signal it
// returns (W0: nothing is emitted once it ended). It ends with the caller's signal (page instance or run), with the
// document (pagehide) and when a newer choice begins - from any sender. Every sender calls it right after checking that
// its own signal lives, so a retired run never begins a choice. The listeners go with the choice (signal option).
let projectChoiceRun=null;
function projectChoice(signal){projectChoiceRun?.abort();const run=projectChoiceRun=new AbortController(),stop=()=>run.abort(),options={signal:run.signal};signal.addEventListener("abort",stop,options);addEventListener("pagehide",stop,options);return run.signal;}
// The one send of select_project (R-181, finding 28): the local refusal of trackingAction first, then W0 on the choice's
// signal (notEmitted unchanged). W0 never cancels an emitted write, so its answer can arrive after the choice ended: its
// live data is dropped BEFORE applyTrackingMutation adopts it, and the result (or the error) says retired:true, so the
// caller shows, renders and navigates nothing.
async function selectProject(id,choice){if(reactivationRun)throw new Error(tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data."));let result;try{result=await api.post("/api/tracking",{action:"select_project",project_id:id},{signal:choice});}catch(error){error.retired=choice.aborted&&!error.notEmitted;throw error;}if(choice.aborted){delete result.tracking_live;result.retired=true;}return applyTrackingMutation(result);}
// S32-1 (plan #116 E3): name, the field setup's frame line and "activate now" in one sheet. The create request opts out
// of firmware auto-activation. Every wait takes a signal that ends with the page instance AND the document (life: page + pagehide):
// the sheet, the create and the run. The run owns the dependent select_project, which goes out on the one choice owner,
// claimed when the sheet is confirmed with "activate now" (projectChoice bound to the run): a newer create run, an accepted
// change of the active project (the epoch's store subscription, also while the CSRF token is awaited), the page's or the
// document's end, or a newer choice of any sender ends it, and W0 then sends nothing. The create answer of a run that is
// retired by then is older than what the store holds: its live data are dropped BEFORE they are adopted (finding 25); the
// create's own result still counts. Only the select's own answer says "activated". A lost create answer is never resent and
// never inferred: the freshly read candidates are shown for an explicit choice. Current mounts with that fresh catalogue
// (R-240): the list with the name filter stays on screen while it revalidates, no skeleton after the notice; a retired
// run or a superseded choice seeds and renders nothing (R-243).
let projectCreateSerial=0,projectCreateRun=null;
// One value per source as the store accepted it - live data, catalogue, boot id; never merged (R-152 decision 5), so a
// fresh catalogue is not masked by older live data and the other way round.
const projectActiveEpoch=()=>{const s=store.state,live=s.live,tracking=s.tracking;return JSON.stringify([live?(live.active_project||{}).id??null:0,tracking?tracking.active_project_id??null:0,live?(live.system||{}).boot_id??null:0]);};
async function createProject(){
  const controller=activeController,signal=controller.signal,path=currentRoute().path,tracking=store.state.tracking||{},live=store.state.live||{},defaults=live.measurement_defaults||{},open=Boolean(tracking.active_line),current=(tracking.projects||[]).find(item=>item.id===tracking.active_project_id),life=new AbortController(),end=()=>life.abort(),bound={signal:life.signal};
  signal.addEventListener("abort",end,bound);addEventListener("pagehide",end,bound);
  let activate=!open,dialog,run;try{
  const submitText=()=>activate?tr("projects.create_submit_active","Create and activate"):localText("Create project");
  // "no longer active" only while the switch would activate the new project (off: create only, the current one stays active).
  const keeps=()=>activate&&current?trText("projects.create_keeps","{name} stays, but is no longer active.",{name:current.name}):null;
  const toggle=ui.switchRow({label:tr("projects.create_activate","Activate for measurement now"),sub:keeps(),checked:activate,disabled:open,reason:open?tr("projects.create_line_open","Finish the open line first."):null,signal:life.signal,onChange:value=>{activate=value;toggle.update({sub:keeps()});dialog.update({submit:submitText()});}});
  const frame=typeof defaults.reference_frame==="string"?h("p",{class:"muted project-create-frame",textRaw:trText("projects.create_frame","New points: {frame} (field setup) · antenna {height}",{frame:defaults.reference_frame||tr("ui.frame_unknown_key","unknown"),height:Number.isFinite(defaults.antenna_height_m)?fmt(defaults.antenna_height_m,3)+" m":"—"})}):null;
  dialog=ui.sheet({title:localText("New project"),fields:[{name:"name",label:localText("Name"),required:true,maxLength:80}],content:[frame,toggle],submit:submitText(),className:"project-create-sheet",signal:life.signal});
  const values=await dialog.result;if(!values||life.signal.aborted)return;
  run=new AbortController();const serial=++projectCreateSerial,name=values.name,key="project-create:"+serial,before=new Set(((store.state.tracking||{}).projects||[]).map(item=>item.id)),epoch=projectActiveEpoch(),choice=activate&&projectChoice(run.signal);
  if(projectCreateRun)projectCreateRun.abort();projectCreateRun=run;
  const off=store.subscribe(()=>{if(projectActiveEpoch()!==epoch)run.abort();});life.signal.addEventListener("abort",()=>run.abort(),{signal:run.signal});run.signal.addEventListener("abort",off,{once:true});
  const owned=()=>serial===projectCreateSerial&&!leavingDocument&&controller===activeController&&!life.signal.aborted&&currentRoute().path===path,note=(kind,text,ttl)=>showFeedback({key,kind,text,ttl}),created=()=>trText("projects.created","Project “{name}” created",{name}),unconfirmed=trText("projects.unconfirmed","No answer about “{name}” yet; checking …",{name});
    note("running",trText("projects.creating","Creating project “{name}” …",{name}));
    let made;
    try{if(reactivationRun)throw new Error(tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data."));made=await api.post("/api/tracking",{action:"create_project",name,activate:false},bound);if(run.signal.aborted)delete made.tracking_live;applyTrackingMutation(made);}catch(error){
      if(error.notEmitted===true)return dismissFeedback(key);
      if(!trackingWriteUncertain("create_project",error))return note("critical",rejectionInfo(error).text);
      const fresh=await reconcileTrackingWrite(key,unconfirmed,fresh=>({kind:"warn",text:trText("projects.create_candidates","Not confirmed whether “{name}” was created; new projects with this name: {count}.",{name,count:(fresh.projects||[]).filter(item=>item.name===name&&!before.has(item.id)).length})}));
      if(fresh&&owned()&&!run.signal.aborted&&!choice?.aborted){projectSearch[0]=name;cachePut({view:"projects",path:"projects"},fresh);if(path==="archive")location.replace("/#projects");else renderRoute();}
      return;
    }
    forgetTrackingCache();const id=made.id||made.active_project_id,go=()=>{if(owned())location.hash=routeHash("project",{id});};
    if(!activate){note("ok",created(),FEEDBACK_SUCCESS_MS);return go();}
    if(!owned())run.abort();
    try{const answer=await selectProject(id,choice);forgetTrackingCache();note("ok",trText("projects.created_active","Project “{name}” created and activated",{name}),FEEDBACK_SUCCESS_MS);if(answer.retired)return;}catch(error){if(error.retired)return dismissFeedback(key);
      if(error.notEmitted===true)note("warn",trText("projects.created_not_selected","Project “{name}” created; not activated, because something changed meanwhile.",{name}));
      // A lost select answer: what the list read afterwards shows, as an observation - never "activated".
      else if(trackingWriteUncertain("select_project",error))await reconcileTrackingWrite(key,unconfirmed,fresh=>fresh.active_project_id===id?{kind:"ok",text:created()+" · "+tr("projects.active","Active")}:{kind:"warn",text:trText("projects.created_inactive","Project “{name}” created; it is not active.",{name})});
      else note("warn",trText("projects.create_not_active","Project “{name}” was created but not activated: {reason}",{name,reason:rejectionInfo(error).text}));
    }
    go();
  }finally{life.abort();if(run&&projectCreateRun===run)projectCreateRun=null;}
}
