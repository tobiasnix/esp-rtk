// SPDX-License-Identifier: AGPL-3.0-only

const store={state:{live:null,tracking:null,status:null,route:null},listeners:new Set(),set(patch){Object.assign(this.state,patch);if(patch.live&&patch.live.capacity)observeCapacity(patch.live);this.listeners.forEach(fn=>fn(this.state))},subscribe(fn){this.listeners.add(fn);return()=>this.listeners.delete(fn);}};
const projectMapState=new Map();
// Large flash-backed maps and WLAN connection setup share this bounded deadline.
const PROJECT_READ_TIMEOUT=20000;
const LIVE_WIRE_GATE_KEYS=["required_fix","min_satellites","max_hdop","max_correction_age_sec","max_horizontal_spread_m","max_gst_horizontal_sigma_m","max_gst_vertical_sigma_m","quality_window_samples"];
const LIVE_WIRE_REASONS=["no_position","rtk_fixed_required","required_fix_not_met","too_few_satellites","hdop_too_high","altitude_required","corrections_too_old","not_all_samples_rtk_fixed","horizontal_spread_too_high","gst_required","not_all_samples_have_gst","gst_horizontal_error_too_high","gst_vertical_error_too_high"];
function liveWireReason(code){if(!Number.isInteger(code)||code<0||code>255)throw new Error("live_reason_invalid");return code===0?null:LIVE_WIRE_REASONS[code-1]||"unknown_reason";}
function decodeLiveSnapshot(packet){
  if(!packet||typeof packet!=="object"||Array.isArray(packet))throw new Error("live_snapshot_invalid");
  if(packet.schema_version!==1&&packet.schema_version!==2&&packet.schema_version!==undefined)throw new Error("live_snapshot_unsupported");
  const fix=packet.current_fix;
  if(fix!=null&&(typeof fix!=="object"||Array.isArray(fix)||Object.keys(fix).length===0))throw new Error("live_fix_invalid");
  if(packet.schema_version===2&&(!fix||!Number.isSafeInteger(fix.fix_seq)||fix.fix_seq<0||!Number.isSafeInteger(fix.fix_rev)||fix.fix_rev<0||typeof fix.stale!=="boolean"||!Object.prototype.hasOwnProperty.call(fix,"fix_age_ms")||fix.fix_age_ms!==null&&(!Number.isFinite(fix.fix_age_ms)||fix.fix_age_ms<0)||!fix.stale&&fix.fix_age_ms===null))throw new Error("live_freshness_invalid");
  if(packet.network&&packet.network.ntrip_trial&&Object.prototype.hasOwnProperty.call(packet.network.ntrip_trial,"s")){
    const trial=packet.network.ntrip_trial;packet=Object.assign({},packet,{network:Object.assign({},packet.network,{ntrip_trial:{state:trial.s,remaining_sec:trial.r,previous_label:trial.p,reason:trial.e}})});
  }
  if(packet.schema_version!==2)return packet;
  const live=Object.assign({},packet,{schema_version:1,live_wire_version:2}),quality=packet.current_quality;
  if(!quality||!Array.isArray(quality.limits)||quality.limits.length!==LIVE_WIRE_GATE_KEYS.length)throw new Error("live_limits_invalid");
  const limits={};LIVE_WIRE_GATE_KEYS.forEach((key,index)=>{limits[key==="required_fix"?"fix_quality":key]=quality.limits[index];});
  const reasons=list=>{if(!Array.isArray(list))throw new Error("live_reasons_invalid");return list.map(liveWireReason).filter(reason=>reason!==null);};
  live.current_quality=Object.assign({},quality,{limits,reasons:reasons(quality.reasons)});
  if(!Array.isArray(packet.gate_deviations))throw new Error("live_deviations_invalid");
  live.gate_deviations=packet.gate_deviations.map(row=>{if(!Array.isArray(row)||row.length!==2||!Number.isInteger(row[0])||row[0]<0||row[0]>=LIVE_WIRE_GATE_KEYS.length)throw new Error("live_deviation_invalid");const key=LIVE_WIRE_GATE_KEYS[row[0]];return{key,value:limits[key==="required_fix"?"fix_quality":key],default:row[1]};});
  if(!packet.measurement_progress)throw new Error("live_progress_invalid");
  live.measurement_progress=Object.assign({},packet.measurement_progress,{waiting_reasons:reasons(packet.measurement_progress.waiting_reasons)});
  if(packet.active_project){
    const project=live.active_project=Object.assign({},packet.active_project),preview=project.frames;
    if(!preview||!Array.isArray(preview.preview)||!Number.isInteger(preview.total)||preview.total<preview.preview.length)throw new Error("live_frame_preview_invalid");
    const frames=Object.create(null),duplicates=new Set(),rows=preview.preview.map(row=>{if(!Array.isArray(row)||row.length!==2||typeof row[0]!=="string"||!Number.isInteger(row[1])||row[1]<0)throw new Error("live_frame_row_invalid");if(Object.prototype.hasOwnProperty.call(frames,row[0])){delete frames[row[0]];duplicates.add(row[0]);}else if(!duplicates.has(row[0]))frames[row[0]]=row[1];return row.slice();});
    project.frames=frames;
    project.frames_preview={rows,total:preview.total,partial:preview.total>rows.length,display_only:true};
    if(project.frame_assignment){const value=project.frame_assignment;project.frame_assignment={reference_frame:value.f,reference_frame_epoch:value.e,assigned_at:value.t,assigned_at_utc:value.u,count:value.n,token:value.k};}
  }
  if(packet.undo_candidate){
    const candidate=live.undo_candidate=Object.assign({},packet.undo_candidate);
    if(candidate.quality){candidate.quality=Object.assign({},candidate.quality);for(const key of ["f","h","v","n","r","a"])if(!Object.prototype.hasOwnProperty.call(candidate.quality,key))candidate.quality[key]=null;}
  }
  return live;
}
let csrfToken=null,requestSerial=0;
// Leaving the document (sign-in redirect, sign-out, reload; #24): a closing sheet's own history.back() still in flight would
// abort the navigation when its traversal lands. leaveDocument starts go() once every such step has landed (each one settles
// at the latest after 1 s, src/20-navigation.js), at once without one; from then on no sheet takes a history step.
// Unsaved configuration is asked about first, in the app (the browser's leave prompt could cancel a navigation the page
// already counts as started): cancel changes nothing, and for LEAVE_QUESTION_PAUSE_MS later calls do nothing (no question,
// no navigation) unless userAction (the user's own write got the 401); then the next 401 asks again. Confirm releases the
// guard, then leaves. Calls while the question is open join it.
const LEAVE_QUESTION_PAUSE_MS=30000;
let leavingDocument=false,leaveQuestion=null,leavePause=null;const pendingSheetSteps=new Set();
function leaveDocument(go,userAction){if(leaveQuestion)return leaveQuestion;const field=typeof fieldSetupDirtyGuard==="function"&&fieldSetupDirtyGuard();if(!leavingDocument&&field){if(leavePause&&!userAction)return Promise.resolve();leavePause=null;leaveQuestion=field.ask(true).then(accepted=>{leaveQuestion=null;if(!field.alive())return;if(!accepted){field.claim=null;const pause=leavePause={};setTimeout(()=>{if(leavePause===pause)leavePause=null;},LEAVE_QUESTION_PAUSE_MS);return;}field.discard();field.claim=null;return leaveDocument(go);});return leaveQuestion;}if(!leavingDocument&&main.querySelector('.configuration-layout[data-dirty="true"]')){if(leavePause&&!userAction)return Promise.resolve();leavePause=null;leaveQuestion=modal({title:"Discard unsaved changes?",description:tr("ui.sign_in_unsaved","The session has ended. Signing in again discards the Wi-Fi and NTRIP values on this page that have not been saved."),submit:tr("ui.sign_in_again","Sign in again"),danger:true}).then(accepted=>{leaveQuestion=null;if(!accepted){const pause=leavePause={};setTimeout(()=>{if(leavePause===pause)leavePause=null;},LEAVE_QUESTION_PAUSE_MS);return;}releaseDirtyGuard();return leaveDocument(go);});return leaveQuestion;}leavingDocument=true;const steps=[...pendingSheetSteps];if(!steps.length){go();return Promise.resolve();}return Promise.all(steps).then(()=>go());}
// userAction: the 401 answered the user's own write (or its CSRF token fetch), not a poll; it may ask during the pause.
function signInRedirect(userAction){const target="/?return="+encodeURIComponent("/"+location.hash);leaveDocument(()=>location.replace(target),userAction);}
function requestAbortError(timedOut){const error=new Error(timedOut?"Request timed out. Please try again.":"Request cancelled");error.name=timedOut?"TimeoutError":"AbortError";return error;}
const api={
  async request(path,options={}){
    const controller=new AbortController(),external=options.signal;let timer=null,timedOut=false;
    const cleanup=()=>{if(timer!==null)clearTimeout(timer);timer=null;if(external)external.removeEventListener("abort",cancel);};
    const cancel=()=>{controller.abort();cleanup();};
    if(external){if(external.aborted)throw requestAbortError(false);external.addEventListener("abort",cancel,{once:true});}
    if(options.timeout!==null)timer=setTimeout(()=>{timedOut=true;controller.abort();cleanup();},options.timeout||8000);
    try{
      const response=await fetch(path,Object.assign({},options,{signal:controller.signal}));
      // Keep the deadline and navigation signal connected until the body ends.
      for(const method of ["json","text","blob","arrayBuffer"]){if(options.keepBodySignal&&typeof response[method]!=="function")continue;const read=response[method].bind(response);response[method]=async()=>{try{return await read();}catch(error){if(controller.signal.aborted)throw requestAbortError(timedOut);throw error;}finally{cleanup();}};}
      // 401 during a guided restart (#23c): the session ends with every restart, so the hold keeps the page; no abort, the catch would turn the error into an AbortError.
      if(response.status===401){if(restartHoldActive()){cleanup();const error=new Error("Session lost during restart");error.name="SessionLostError";error.status=401;throw error;}cleanup();controller.abort();signInRedirect(Boolean(options.userAction||options.method&&options.method!=="GET"));throw new Error("Session expired");}
      // 403: the session lives, its CSRF token or the origin was refused. Drop the token so the next write fetches a fresh one; no abort, the catch would turn the refusal into a silent AbortError. The status is part of the error contract shared with #21c.
      if(response.status===403){cleanup();csrfToken=null;const error=new Error(tr("ui.action_refused_reload","Action refused. Reload the page and try again."));error.name="ForbiddenError";error.status=403;throw error;}
      // status/code/reasons let callers tell a refusal from a lost connection (#23c, #21c); path names the refused field (stakeout E22).
      if(!response.ok){let message=await response.text(),payload=null;try{payload=JSON.parse(message);message=payload.message||payload.error||message;}catch(_){}const error=new Error(message||`HTTP ${response.status}`);error.status=response.status;error.code=payload&&typeof payload.error==="string"?payload.error:undefined;error.reasons=payload&&Array.isArray(payload.reasons)?payload.reasons.filter(reason=>typeof reason==="string"):undefined;error.path=payload&&typeof payload.path==="string"?payload.path:undefined;if(payload&&payload.measurement_refusal&&typeof payload.measurement_refusal==="object"&&!Array.isArray(payload.measurement_refusal))error.measurement_refusal=payload.measurement_refusal;throw error;}
      if(!response.body&&!options.keepBodySignal)cleanup();
      return response;
    }catch(error){cleanup();if(controller.signal.aborted)throw requestAbortError(timedOut);throw error;}
  },
  async json(path,options){return(await this.request(path,options)).json();},async text(path,options){return(await this.request(path,options)).text();},
  async csrf(){if(csrfToken)return csrfToken;csrfToken=(await this.json("/api/session",{userAction:true})).csrf_token;return csrfToken;},
  // W0: signal is the owner (page instance or operation). Once it ended before the write is emitted (also while the token is
  // fetched or the body is built), nothing is sent and the write rejects with an AbortError marked notEmitted:true
  // (certainly not sent); an emitted write is never aborted by it, and its abort or timeout never carries the mark
  // (outcome unknown). The absence of the mark does not prove emission: a failed token fetch with a live owner carries none.
  async write(path,method,payload,contentType="application/json",timeout=15000,signal){const owned=()=>{if(signal?.aborted)throw Object.assign(requestAbortError(false),{notEmitted:true});};owned();let token;try{token=await this.csrf();}finally{owned();}const options={method,headers:{"Content-Type":contentType,"X-CSRF-Token":token},body:contentType==="application/json"&&typeof payload!=="string"?JSON.stringify(payload):payload,timeout};owned();return this.request(path,options);},
  async post(path,payload,options){return(await this.write(path,"POST",payload,void 0,void 0,options?.signal)).json();},async put(path,payload,options){return(await this.write(path,"PUT",payload,void 0,void 0,options?.signal)).json();}
};
const apiJsonBase=api.json.bind(api);let compactLiveRequest=null;
api.json=(path,options={})=>{
  if(path!=="/api/ui/live")return apiJsonBase(path,options);
  if(compactLiveRequest&&compactLiveRequest.signal===options.signal&&compactLiveRequest.timeout===options.timeout)return compactLiveRequest.promise;
  const entry={signal:options.signal,timeout:options.timeout};
  entry.promise=apiJsonBase(path,options).then(decodeLiveSnapshot).finally(()=>{if(compactLiveRequest===entry)compactLiveRequest=null;});
  compactLiveRequest=entry;return entry.promise;
};
// Optional data: JSON or null; an abort is never turned into substitute data (E27).
async function optionalJson(path,signal){try{return await api.json(path,{signal});}catch(error){if(signal&&signal.aborted||error&&error.name==="AbortError")throw error;return null;}}
