// SPDX-License-Identifier: AGPL-3.0-only


const FRAME_RELOAD_MS=10000;
// A frame run belongs to the page instance (#139): one per project, shown as progress, ended visibly with the instance.
const frameRuns=new Map();let frameBlockRepaint=null,frameBlockUpdate=null,frameMissingHandler=null,frameTicker=0;
// Pure: the stored assignment date only from a plausible device timestamp (UTC years 2024-2099, as tracking/common.py).
function frameAssignmentDate(assignment){const at=assignment&&assignment.assigned_at,year=Number.isSafeInteger(at)&&at>0?new Date((at+946684800)*1e3).getUTCFullYear():0;return year>=2024&&year<=2099?deviceDateText(at):null;}
// Pure: the last observation of this project's line outranks the cached progress; "loaded" names a state that is not live.
function frameRecording(project,obs,fresh){return obs?obs.recording?fresh?"live":"loaded":false:project&&project.progress==="recording"?"loaded":false;}
// Pure: the block state (busy, assigned, unknown, mixed, none) and the reason each action is locked, if any. A recording
// locks assign and change, not undo (the firmware allows it); a stale undo is refused by the device through its token.
function frameAssignmentState(project,{run=null,recording=false,online=true}={}){const p=project||{},frames=p.frames||{},assignment=p.frame_assignment&&typeof p.frame_assignment==="object"?p.frame_assignment:null,unknown=Number.isSafeInteger(frames.unknown)&&frames.unknown>0?frames.unknown:0,others=Object.keys(frames).filter(key=>key!=="unknown"&&!(assignment&&key===assignment.reference_frame)),lock=online===false?tr("shell.pill_lost","disconnected"):recording==="live"?tr("frame.recording","Available once no line of this project records."):recording==="loaded"?tr("frame.recording_loaded","Last read: a line was recording. Reopen the page to check again."):null,kind=run?"busy":assignment?"assigned":unknown?"unknown":p.mixed_frames?"mixed":"none",free=kind!=="busy";return{kind,phase:run?run.phase:null,runKind:run?run.kind:null,count:run?run.count:null,unknown,tally:others.length&&(kind==="mixed"||unknown||assignment)?frameTallyText(frames):null,assignment,date:assignment?frameAssignmentDate(assignment):null,assign:kind==="unknown"?{reason:lock}:null,change:free&&assignment?{reason:lock}:null,revoke:free&&assignment?{reason:online===false?tr("shell.pill_lost","disconnected"):null}:null};}
// Pure: the preview's stored assignment with no new point and the same trimmed frame and epoch is the same assignment.
function frameSameAssignment(values,preview){const current=preview&&preview.assignment,text=value=>String(value==null?"":value).trim();return Boolean(current)&&preview.new_unknown===0&&text(values.reference_frame)===text(current.reference_frame)&&text(values.reference_frame_epoch)===text(current.reference_frame_epoch);}
// Pure: no answer or a server failure (not 503, which refuses before writing) neither proves nor disproves the write.
function frameWriteUncertain(error){const status=error&&error.status;return!Number.isInteger(status)||status>=500&&status!==503;}
// The run's owner: the live route controller of this project's page, visible and online, the document staying.
function frameOnPage(id){const route=currentRoute();return route.view==="project"&&route.params.id===id;}
function frameRunOwned(run){return frameRuns.get(run.projectId)===run&&!run.ended&&run.controller===activeController&&!run.controller.signal.aborted&&!leavingDocument&&!document.hidden&&navigator.onLine!==false&&frameOnPage(run.projectId);}
// One run per project; the end of its page instance (abort, or hiding even with the export sheet open) ends it visibly.
function frameRunStart(project,kind="assign"){const controller=activeController,counts=Object.values(project.frames||{});if(frameRuns.has(project.id)||!controller||controller.signal.aborted)return null;const run={projectId:project.id,name:project.name||project.id,kind,phase:kind==="revoke"?"confirm":"check",started:performance.now(),count:counts.length&&counts.every(Number.isSafeInteger)?counts.reduce((a,b)=>a+b,0):null,controller,sheet:new AbortController(),ended:false,confirmed:false,settling:false,deferred:null};run.end=()=>frameRunEnd(run,tr("frame.ended","Frame check ended. Check again."));run.hide=()=>{if(document.hidden)run.end();};controller.signal.addEventListener("abort",run.end);document.addEventListener("visibilitychange",run.hide);frameRuns.set(project.id,run);if(!frameTicker)frameTicker=setInterval(frameRunTick,1000);frameRepaint();return run;}
function frameRunPhase(run,phase){if(frameRuns.get(run.projectId)!==run||run.ended)return false;run.phase=phase;frameRepaint();return true;}
// Before the confirmation only: closes the run's sheet, notes the end once in the dock (no ttl, it must outlast hiding).
function frameRunEnd(run,note){if(run.ended||run.confirmed)return;run.ended=true;run.sheet.abort();if(note)showFeedback({key:"frame:"+run.projectId,kind:"info",text:run.name+": "+note});if(!run.settling)frameRunRelease(run);}
// The project is gone: end the run, close its sheet and drop the deferred re-render of a page that no longer exists.
function frameRunEndProject(projectId,note){const run=frameRuns.get(projectId);if(!run||run.confirmed)return;frameRunDrop(run);frameRunEnd(run,note);}
// A deferred re-render that is discarded, not run, tells its page (dropped), so the page does not go on waiting for it.
function frameRunDrop(run){const dropped=run.deferred&&run.dropped;run.deferred=null;if(dropped)dropped();}
// Idempotent; runs the deferred re-render once if the instance still owns the page, after an Export sheet has settled
// its result, its history step and its chosen action.
function frameRunRelease(run){if(frameRuns.get(run.projectId)!==run)return;frameRuns.delete(run.projectId);run.controller.signal.removeEventListener("abort",run.end);document.removeEventListener("visibilitychange",run.hide);if(!frameRuns.size){clearInterval(frameTicker);frameTicker=0;}frameRepaint();const again=run.deferred,sheet=projectSheetOwner,fire=()=>{if(run.controller===activeController&&!run.controller.signal.aborted&&!document.hidden&&frameOnPage(run.projectId))again();};run.deferred=null;if(!again)return;if(sheet)sheet.result.then(fire,fire);else fire();}
function frameRunDefer(projectId,signal,fn,dropped){const run=frameRuns.get(projectId);if(!run||run.ended||run.controller.signal!==signal)return false;run.deferred=fn;run.dropped=dropped;return true;}
function frameRunTick(){for(const node of main.querySelectorAll("[data-frame-elapsed]")){const run=frameRuns.get(node.getAttribute("data-frame-elapsed"));if(run)node.textContent=frameElapsedText(run);}}
function frameElapsedText(run){return trText("ui.loading_elapsed","… {seconds} s",{seconds:Math.floor((performance.now()-run.started)/1000)});}
function frameRepaint(){if(frameBlockRepaint)frameBlockRepaint();}
function frameMissingHandlerSet(signal,fn){frameMissingHandler={signal,fn};signal.addEventListener("abort",()=>{if(frameMissingHandler&&frameMissingHandler.signal===signal)frameMissingHandler=null;});}
function frameAssignmentLabel(assignment){return assignment.reference_frame_epoch?capacityText("{frame}, epoch {epoch}",{frame:assignment.reference_frame,epoch:assignment.reference_frame_epoch}):assignment.reference_frame;}
function frameAssignmentPreviewText(preview){const parts=(preview.lines||[]).slice(0,5).map(line=>(line.name||line.id)+": "+line.count);if(preview.more_lines>0)parts.push(capacityText("{count} more lines",{count:preview.more_lines}));if(preview.points>0)parts.push(capacityText("object points: {count}",{count:preview.points}));const sentences=[capacityText("{count} RTK points of this project have no recorded reference frame ({parts}).",{count:preview.total,parts:parts.join(", ")})];if(preview.other_unknown>0)sentences.push(capacityText("{count} points without an RTK solution keep the frame “unknown”.",{count:preview.other_unknown}));sentences.push(localText("Points with a recorded frame keep it. Coordinates are not transformed; the frame you enter is your statement about the correction service used then."),tr("frame.rtk_note","RTK points: line and object points with RTK FIXED or FLOAT."));return sentences.join(" ");}
// The preview is authoritative; defaults only prefill an explicitly confirmed statement.
function frameAssignmentCounts(preview){const p=preview||{},count=key=>Number.isSafeInteger(p[key])&&p[key]>=0?p[key]:null;return{affected:count("total"),unknown:count("other_unknown"),recorded:count("recorded_frame_count")};}
function frameAssignmentValues(preview,project,setup){const current=(preview||{}).assignment,source=current||(setup&&setup.values)||{},text=key=>typeof source[key]==="string"?source[key]:"";return{reference_frame:text("reference_frame"),reference_frame_epoch:text("reference_frame_epoch")};}
function frameAssignmentScope(preview){const counts=frameAssignmentCounts(preview),rows=[["affected",tr("frame.count_affected","RTK points without a recorded frame")],["unknown",tr("frame.count_unknown","Other points stay unknown")],["recorded",tr("frame.count_recorded","Recorded frames stay unchanged")]];return ui.card({content:[ui.sectionLabel(tr("frame.scope","Assignment scope")),...rows.map(([key,label])=>h("div",{class:"frame-scope-row","data-frame-count":key},h("span",{textRaw:label}),h("b",{textRaw:counts[key]===null?"—":capacityNumber(counts[key])})))]});}
// Read-only preview without the global live merge of trackingAction: a discarded check never reaches a newer page.
async function frameReadPreview(projectId){if(reactivationRun)throw new Error(tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data."));const result=await(await api.write("/api/tracking","POST",{action:"frame_assignment_preview",project_id:projectId},"application/json",120000)).json();delete result.tracking_live;delete result.tracking_performance;return result;}
// The one confirmation boundary: the sheet's own submit event, checked synchronously after the modal accepted it.
function frameLatchConfirm(run,form,node){form.addEventListener("submit",()=>{if(node.returnValue!=="submit"||run.confirmed||run.ended)return;if(frameRunOwned(run)){run.confirmed=true;frameRunPhase(run,"save");}else frameRunEnd(run,tr("frame.ended","Frame check ended. Check again."));});}
function frameNotSent(run,error){showFeedback({key:"frame:"+run.projectId,kind:"critical",text:run.name+": "+(error?localText(rejectionInfo(error).text):reactivationRun?tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data."):tr("ui.action_refused_reload","Action refused. Reload the page and try again."))});frameRunRelease(run);}
// A settled write names its project and the run ends. True when this project's page is shown.
function frameReported(run,error,text){if(error)showFeedback({key:"frame:"+run.projectId,kind:"critical",text:run.name+": "+localText(rejectionInfo(error).text)});else showSuccess(run.name+": "+text);run.deferred=null;frameRunRelease(run);return frameOnPage(run.projectId);}
function openFrameSheet(run,preview,project,setup){
  const current=preview.assignment,initial=frameAssignmentValues(preview,project,setup),same=h("p",{id:"frame-same-reason",class:"frame-same-reason",hidden:true,text:tr("frame.same","This is the current assignment. Change frame or epoch to save.")});
  const intro=current?[frameBlockText(trText("frame.change_current","Currently assigned: {frame} for {count} RTK points.",{count:capacityNumber(current.count)}),frameAssignmentLabel(current)),preview.new_unknown>0?frameBlockText(trText("frame.change_new","Includes {count} RTK points recorded since then.",{count:capacityNumber(preview.new_unknown)})):null]:[];
  return ui.sheet({signal:run.sheet.signal,className:"frame-assignment-sheet",title:current?tr("frame.change","Change assignment"):tr("ui.frame_assign_title","Assign a reference frame to RTK points without one"),description:frameAssignmentPreviewText(preview),content:current?[...intro,frameAssignmentScope(preview),same]:frameAssignmentScope(preview),fields:[
    {name:"reference_frame",label:tr("ui.reference_frame","Reference frame of the correction service"),required:true,maxLength:40,value:initial.reference_frame,placeholder:"ETRS89"},
    {name:"reference_frame_epoch",label:tr("ui.reference_frame_epoch","Frame epoch (optional)"),maxLength:16,value:initial.reference_frame_epoch,placeholder:"2010.0"}
  ],submit:tr("frame.assign_count","Assign frame to {count} points",{count:capacityNumber(preview.total)}),onCreate:(node,refs)=>{frameLatchConfirm(run,refs.form,node);const sync=()=>{const fields=refs.form.elements,locked=frameSameAssignment({reference_frame:fields.reference_frame.value,reference_frame_epoch:fields.reference_frame_epoch.value},preview);same.hidden=!locked;refs.save.disabled=locked;if(locked)refs.save.setAttribute("aria-describedby",same.id);else refs.save.removeAttribute("aria-describedby");};if(current){refs.form.addEventListener("input",sync);sync();}}});
}
// Check, defaults, sheet; nothing is written before the tap. After it the latched intent is sent and always reported.
async function assignReferenceFrame(project){
  const run=frameRunStart(project);if(!run)return;
  let preview,setup=null;run.settling=true;
  try{preview=await frameReadPreview(run.projectId);}catch(error){run.settling=false;if(!run.ended)showFeedback({key:"frame:"+run.projectId,kind:"critical",text:run.name+": "+localText(rejectionInfo(error).text)});frameRunRelease(run);return;}
  run.settling=false;if(!frameRunOwned(run))return frameRunRelease(run);
  if(!preview.total){frameRunRelease(run);showError(new Error(run.name+": "+localText("This project has no RTK points without a reference frame.")));return;}
  run.count=preview.total;
  if(!preview.assignment){frameRunPhase(run,"defaults");try{setup=await api.json("/api/field-setup",{signal:run.sheet.signal,timeout:8000});}catch(error){setup=null;}}
  if(!frameRunOwned(run))return frameRunRelease(run);
  frameRunPhase(run,"confirm");
  const values=await openFrameSheet(run,preview,project,setup).result;
  if(!values||!run.confirmed){frameRunEnd(run,null);return frameRunRelease(run);}
  try{await api.csrf();}catch(error){return frameNotSent(run,error);}
  if(!csrfToken||reactivationRun)return frameNotSent(run,null);
  let failure=null;try{await trackingAction("assign_reference_frame",{project_id:run.projectId,reference_frame:values.reference_frame,reference_frame_epoch:values.reference_frame_epoch,expected_count:preview.total,scope_token:preview.scope_token},120000);}catch(error){failure=error;}
  if(failure&&frameWriteUncertain(failure))return frameReadStored(run);
  const here=frameReported(run,failure,capacityText("Reference frame assigned to {count} points",{count:preview.total}));forgetTrackingCache(project.id);if(here)renderRoute();
}
// Uncertain write: neither success nor failure. Forget the cache variants first, read the stored state once and hand it
// only to the page instance that latched the confirmation; the block's one ordering decision covers store and "missing".
// A page re-render deferred onto the run is discarded, not run (frameRunDrop), after the answer was offered: the page
// that is told so can compare what it shows with the newest answer its instance took.
async function frameReadStored(run){
  const id=run.projectId,key="frame:"+id,owner=run.controller,block=frameBlockUpdate&&frameBlockUpdate.signal===owner.signal?frameBlockUpdate:null,seq=block?block.begin():0;
  frameRunPhase(run,"read");forgetTrackingCache(id);
  showFeedback({key,kind:"warn",text:run.name+": "+tr("frame.uncertain","No confirmation from the device – reading the stored state.")});
  let fresh=null;try{fresh=await api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT});dismissFeedback(key);}catch(error){showFeedback({key,kind:"critical",text:run.name+": "+localText(rejectionInfo(error).text)});}
  const found=fresh&&block&&owner===activeController?block.take(fresh,seq):false;
  frameRunDrop(run);frameRunRelease(run);
  if(found===false)return;store.set({tracking:fresh});if(!found&&frameMissingHandler&&frameMissingHandler.signal===owner.signal)frameMissingHandler.fn();
}
async function revokeReferenceFrame(shown){
  const project=Object.assign({},shown);if(!project.frame_assignment)return;const run=frameRunStart(project,"revoke");if(!run)return;
  const dialog=ui.confirm({signal:run.sheet.signal,title:tr("ui.frame_revoke_title","Undo the frame assignment"),description:capacityText("{count} points go back to the frame “unknown”. Recorded frames and coordinates do not change.",{count:project.frame_assignment.count}),confirmLabel:tr("ui.frame_revoke_action","Undo assignment"),danger:true,onCreate:(node,refs)=>frameLatchConfirm(run,refs.form,node)});
  if(!await dialog.result||!run.confirmed){frameRunEnd(run,null);return frameRunRelease(run);}
  try{await api.csrf();}catch(error){return frameNotSent(run,error);}
  if(!csrfToken||reactivationRun)return frameNotSent(run,null);
  let failure=null;try{await trackingAction("revoke_reference_frame",{project_id:project.id,assignment_token:project.frame_assignment.token},120000);}catch(error){failure=error;}
  if(failure&&frameWriteUncertain(failure))return frameReadStored(run);
  const here=frameReported(run,failure,localText("Frame assignment undone"));forgetTrackingCache(project.id);if(here)renderRoute();
}
// Pure: a new copy with the frame fields and progress of an authoritative read; a missing assignment key means none.
function frameProjectMerge(project,fresh){const next=Object.assign({},project);for(const key of ["frames","mixed_frames","unknown_frames","progress"])if(key in fresh)next[key]=fresh[key];next.frame_assignment=fresh.frame_assignment||null;return next;}
// One line of the block; the frame label is the user's own statement: shown verbatim and exempt from the locale audit.
function frameBlockText(text,label){const [before,after]=text.split("{frame}");return h("p",{},before,label==null?[]:h("span",{"data-locale-exempt":"",textRaw:label}),after||"");}
function frameAssignmentBlock(project,s,signal){
  if(s.kind==="none")return [];
  const run=frameRuns.get(project.id),parts=[],actions=[],action=(label,gate,onActivate)=>{const button=ui.button("secondary",{label,signal,disabled:Boolean(gate.reason),reason:gate.reason||"",onActivate});actions.push(button);return button;},mix=()=>frameBlockText(trText("ui.frame_mix_warning","This project contains points in more than one reference frame: {frames}",{frames:s.tally})),note=()=>frameBlockText(tr("frame.check_note","A check reads every point; large projects take a minute or longer."));
  if(s.kind==="busy"){const count=s.count===null?"—":capacityNumber(s.count),label=s.runKind==="revoke"?tr("ui.frame_revoke_title","Undo the frame assignment"):{check:trText("frame.checking","Checking {count} points",{count}),save:trText("frame.saving","Saving the frame for {count} points",{count}),read:tr("frame.uncertain","No confirmation from the device – reading the stored state.")}[s.phase]||tr("frame.preparing","Preparing the assignment");parts.push(ui.progress({label,indeterminate:true}),h("span",{"data-frame-elapsed":project.id,textRaw:frameElapsedText(run)}));if(s.runKind!=="revoke"&&(s.phase==="check"||s.phase==="save"))parts.push(note());}
  else if(s.kind==="assigned"){parts.push(frameBlockText(trText("frame.assigned","{frame} assigned afterwards to {count} RTK points · {date}",{count:capacityNumber(s.assignment.count),date:s.date||tr("frame.date_unknown","assignment date unknown")}),frameAssignmentLabel(s.assignment)));if(s.unknown)parts.push(frameBlockText(trText("frame.still_unknown","{count} points still have the frame “unknown”.",{count:capacityNumber(s.unknown)})),note());if(s.tally)parts.push(mix());action(tr("frame.change","Change assignment"),s.change,()=>{assignReferenceFrame(project);}).setAttribute("data-action","change-frame");action(tr("ui.frame_revoke_action","Undo assignment"),s.revoke,()=>{revokeReferenceFrame(project);}).setAttribute("data-action","revoke-frame");}
  else if(s.kind==="unknown"){parts.push(s.tally?mix():frameBlockText(trText("frame.unknown_points","{count} points with the frame “unknown”",{count:capacityNumber(s.unknown)})));action(tr("ui.frame_assign_action","Assign reference frame"),s.assign,()=>{assignReferenceFrame(project);}).setAttribute("data-action","assign-frame");}
  else parts.push(mix(),frameBlockText(tr("frame.mixed_nothing","Each point keeps its frame; nothing to assign.")));
  return h("section",{class:"frame-block","data-frame-block":s.kind},ui.stateMark(s.kind==="busy"?"busy":s.kind==="assigned"&&!s.unknown&&!s.tally?"ok":"warn"),h("div",{class:"frame-block-body"},parts,actions.length?h("div",{class:"frame-block-actions"},actions):[]));
}
// The block of one page instance: repaints on a visible change only; the last observation of this project's line decides
// the recording lock while it is fresh, a local timer re-evaluates it when it ages; no extra tracking read for it.
function frameBlockMount(project,signal){
  const known=frameBlockUpdate;if(known&&known.signal===signal&&known.projectId===project.id)return known;
  const node=h("div",{class:"frame-notice-slot"});let shown=project,obs=null,seen=null,boot=null,reads=0,taken=-1,signature=null,last=-Infinity,busy=false,again=false,timer=0,expiry=0;
  const limit=()=>LIVE_DELAYED_MS+Math.max(0,livePollIntervalMs(currentRoute().path)-2000),fresh=()=>Boolean(obs)&&performance.now()-obs.at<limit(),paint=()=>{if(signal.aborted)return;const state=frameAssignmentState(shown,{run:frameRuns.get(shown.id)||null,recording:frameRecording(shown,obs,fresh()),online:navigator.onLine});const next=JSON.stringify(state);if(next!==signature){signature=next;replace(node,frameAssignmentBlock(shown,state,signal));}};
  // Only reads of this page instance change what the page and the block show, each counted at its start (begin): the
  // page's own read (route metadata, revalidation), the reload below, the stored-state read. A read that started before
  // the last taken one is dropped whole (false), with its "missing"; tracking is the newest answer taken, which the
  // page's cache and rebuild use. A taken read replaces an aged recording observation, unless it confirms it: then the
  // observation stays (aged) and a held reload keeps waiting for the end of the recording.
  const begin=()=>++reads,take=(answer,seq)=>{if(signal.aborted||seq<taken)return false;taken=seq;mount.tracking=answer;const found=(answer.projects||[]).find(item=>item.id===shown.id)||null;if(found)shown=frameProjectMerge(shown,found);if(!fresh()&&!(found&&obs&&obs.recording&&shown.progress==="recording"))obs=null;if(found)paint();return found;};
  // The reload is checked when its request would start: while this project's line is observed recording it is held
  // (again), whether it was throttled, queued behind a running read or new; the read at the end of the recording is it.
  const load=async()=>{if(signal.aborted)return;if(busy||obs&&obs.recording){again=true;return;}const wait=last+FRAME_RELOAD_MS-performance.now();if(wait>0){if(!timer)timer=setTimeout(()=>{timer=0;load();},wait);return;}busy=true;again=false;last=performance.now();const seq=begin();try{if(take(await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT}),seq)===null)frameRunEndProject(shown.id,localText("Project not found"));}catch(error){}finally{busy=false;}if(again)load();};
  // A live packet is only a trigger: a strictly rising revision, or a new boot identity (which forgets the revision),
  // reads once; an equal one refreshes only the recording observation; a lower one changes nothing. While this
  // project's line records, a rising revision reads nothing; the end of the recording reads once (R-105).
  // Limits (accepted, documented in the changelog fragment): nothing reads on a timer, so what the block shows stays until
  // the next trigger or until the page is opened again, however long; a reload that finds the project gone ends a
  // running check but leaves the page in place.
  const sync=(live,at=performance.now())=>{if(signal.aborted||!live)return;const revision=Number(live.revision),active=live.active_project,id=live.system&&live.system.boot_id,mine=active&&active.id===shown.id,now=Boolean(mine&&live.active_line&&live.active_line.state==="recording"),was=Boolean(obs&&obs.recording);let read=false;if(id!=null){read=boot!=null&&id!==boot;if(read)seen=null;boot=id;}if(Number.isFinite(revision)){if(seen!==null&&revision<seen)return;read=read||seen!==null&&revision>seen&&!now;seen=revision;}if(mine||was){obs={recording:now,at};clearTimeout(expiry);expiry=setTimeout(paint,obs.at+limit()-performance.now()+1);paint();}if(read||(was||again)&&!now)load();};
  const view=liveView(livePollIntervalMs(currentRoute().path)),mount={node,sync,begin,take,signal,projectId:shown.id};
  if(view.link==="live")sync(store.state.live,performance.now()-view.age);paint();
  frameBlockRepaint=paint;frameBlockUpdate=mount;refreshFrameNotice=sync;
  signal.addEventListener("abort",()=>{clearTimeout(timer);clearTimeout(expiry);if(frameBlockRepaint===paint)frameBlockRepaint=null;if(frameBlockUpdate===mount)frameBlockUpdate=null;if(refreshFrameNotice===sync)refreshFrameNotice=null;});
  return mount;
}
