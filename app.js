// SPDX-License-Identifier: AGPL-3.0-only
(()=>{"use strict";
const $=id=>document.getElementById(id),main=$("app-main"),overlay=$("overlay-root");
const signInTarget=hash=>/^#[a-z][a-z0-9/_-]{0,63}$/.test(hash)?hash:"#measure";
function signInHash(hash,search){
if(hash&&signInTarget(hash)===hash)return hash;
const back=new URLSearchParams(search||"").get("return")||"";
return signInTarget(back.startsWith("/#")?back.slice(1):"");
}
if(document.body.dataset.page==="app-v2-login"){
const target=signInHash(location.hash,location.search);
const form=$("v2-login-form"),input=$("v2-device-code"),state=$("v2-login-state"),show=$("v2-show-code");
const submit=form.querySelector("button[type=submit]");
const message=(key,fallback,values)=>{
const name="login."+key, translated=globalThis.RtkI18n?.t(name,values);
if(translated&&translated!==name)return translated;
for(const [field,value] of Object.entries(values||{}))fallback=fallback.replace("{"+field+"}",String(value));
return fallback;
};
let currentNotice=null;
const paintNotice=()=>{if(currentNotice)state.textContent=message(...currentNotice);};
const notice=(kind,key,fallback,values)=>{
state.className=kind;
currentNotice=[key,fallback,values];
paintNotice();
};
if(globalThis.RtkI18n){
form.querySelector(".login-switches").hidden=false;
document.addEventListener("rtk-language-change",paintNotice);
}
show.addEventListener("click",()=>{
const reveal=input.type==="password";
const key=reveal?"hide":"show";
input.type=reveal?"text":"password";
show.dataset.i18n="login."+key;
show.textContent=message(key,reveal?"Hide":"Show");
show.setAttribute("aria-pressed",String(reveal));
});
submit.setAttribute("aria-describedby",state.id);
let request=null,blockedUntil=0,ticker=0,ended=false;
const paintLock=()=>{
const seconds=Math.ceil(Math.max(0,blockedUntil-performance.now())/1000);
submit.disabled=Boolean(request)||seconds>0;
if(seconds){
notice("notice warn","locked","Too many attempts. Estimated wait: {seconds} s.",{seconds});
return;
}
clearInterval(ticker);
ticker=0;
if(blockedUntil){
blockedUntil=0;
notice("muted","retry","You can try signing in again.");
}
};
const signIn=async code=>{
if(ended||request||performance.now()<blockedUntil)return;
if(!code.trim()){
input.setAttribute("aria-invalid","true");
notice("notice critical","required","Enter the device code from the receiver label.");
input.focus();
return;
}
input.removeAttribute("aria-invalid");
const controller=new AbortController();
request=controller;
submit.disabled=true;
notice("muted","checking","Checking device code …");
const timeout=setTimeout(()=>controller.abort(),12000);
try{
const response=await fetch("/api/session",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({device_code:code,next:"/"}),signal:controller.signal});
if(ended)return;
if(response.status===429){
blockedUntil=performance.now()+60000;
paintLock();
ticker=setInterval(paintLock,1000);
return;
}
if(response.status===401){
input.setAttribute("aria-invalid","true");
notice("notice critical","wrong","The device code was not accepted.");
input.focus();
return;
}
if(!response.ok){
notice("notice critical","http","Sign-in refused (HTTP {status}). Try again.",{status:response.status});
return;
}
await response.json();
if(ended)return;
ended=true;
input.value="";
location.replace("/?signed_in=1"+target);
}catch(_){
if(!ended)notice("notice critical","network","No complete answer from the device. Check the connection and try again.");
}finally{
clearTimeout(timeout);
request=null;
if(!ended)paintLock();
}
};
form.addEventListener("submit",event=>{event.preventDefault();signIn(input.value);});
input.addEventListener("input",()=>input.removeAttribute("aria-invalid"));
addEventListener("pagehide",()=>{ended=true;if(request)request.abort();clearInterval(ticker);input.value="";},{once:true});
try{
const marker=JSON.parse(sessionStorage.getItem("rtk-restart-watch"));
if(marker&&marker.phase==="back"&&["apply","restore","reboot"].includes(marker.kind)&&Number.isFinite(marker.started_ms)&&Date.now()-marker.started_ms>=0&&Date.now()-marker.started_ms<600000){
notice("muted","resume","Sign in to continue checking the restart.");
}
}catch(_){}
const code=new URLSearchParams(location.hash.slice(1)).get("code");
if(code){
history.replaceState(null,"",location.pathname);
signIn(code);
}else{
paintLock();
}
return;
}
const tr=(key,fallback,values)=>{const i18n=globalThis.RtkI18n,translated=i18n?i18n.t(key,values):key;return translated===key?fallback??key:translated;};
const trText=(key,fallback,values)=>tr(key,fallback).replace(/\{(\w+)\}/g,(match,name)=>Object.prototype.hasOwnProperty.call(values,name)?String(values[name]):match);
if(!globalThis.RtkI18n){const n=$("i18n-missing");if(n)n.hidden=false;}
const V2_DE=globalThis.RtkI18n&&RtkI18n.v2de||{};
function localText(value){const source=value==null?"":String(value),i18n=globalThis.RtkI18n;return i18n&&(i18n.local?i18n.local(source):i18n.getLanguage()==="de"&&V2_DE[source])||source;}
const text=value=>document.createTextNode(localText(value));
const raw=value=>document.createTextNode(value==null?"":String(value));
function h(tag,attrs,...children){const node=document.createElement(tag);Object.entries(attrs||{}).forEach(([key,value])=>{if(value==null||(value===false&&!key.startsWith("aria-")))return;if(key==="class")node.className=value;else if(key==="text")node.textContent=localText(value);else if(key==="textRaw")node.textContent=value==null?"":String(value);else if(key.startsWith("on"))node.addEventListener(key.slice(2),value);else if(key in node&&key!=="form")node[key]=value;else node.setAttribute(key,value===true&&!key.startsWith("aria-")?"":String(value));});children.flat(Infinity).forEach(child=>node.append(child instanceof Node?child:text(child)));return node;}
const replace=(target,...children)=>target.replaceChildren(...children.flat(Infinity));
const fmt=((cache)=>(value,digits=2)=>{if(value==null)return"—";const i18n=globalThis.RtkI18n,locale=i18n&&i18n.locale?i18n.locale():i18n&&i18n.getLanguage()==="de"?"de-DE":"en-US",key=locale+digits;return(cache[key]||(cache[key]=new Intl.NumberFormat(locale,{minimumFractionDigits:digits,maximumFractionDigits:digits,useGrouping:false}))).format(Number(value));})({});
const formatAge=ms=>{if(!(Number.isFinite(ms)&&ms>=0))return"";const s=Math.floor(ms/1000),i=s<60?0:s<3600?1:2;return trText(["format.age_s","format.age_min","format.age_h"][i],["{n} s ago","{n} min ago","{n} h ago"][i],{n:Math.floor(s/[1,60,3600][i])});};
function heldValueAge(ageMs,{pendingGst=false}={}){return pendingGst?tr("format.held_gst"):trText("format.held",null,{age:formatAge(ageMs)||formatAge(0)});}
function deviceDateText(sec2000){if(!(Number.isFinite(sec2000)&&sec2000>0))return"—";const date=new Date((sec2000+946684800)*1e3);return globalThis.RtkI18n?RtkI18n.formatDate(date):[date.getFullYear(),date.getMonth()+1,date.getDate()].map(n=>String(n).padStart(2,"0")).join("-");}
const decimalText=text=>{const value=text==null?"":String(text);return!value||/NaN|Infinity/.test(value)?"—":globalThis.RtkI18n&&RtkI18n.getLanguage()!=="en"?value.replace(/(\d)\.(?=\d)/g,"$1,"):value;};
function e8Text(value){const negative=value<0,digits=String(Math.abs(value)).padStart(9,"0");return`${negative?"-":""}${digits.slice(0,-8)}.${digits.slice(-8)}`;}
function coordText(e8,degrees){return Number.isSafeInteger(e8)?e8Text(e8):Number(degrees).toFixed(7);}
function coordToDeg(c){return[c[0]/1e8,c[1]/1e8,c[2]/1000];}
function mmText(mm){if(mm==null)return null;const negative=mm<0,abs=Math.abs(mm),metres=Math.floor(abs/1000);return`${negative?"-":""}${metres}.${String(abs%1000).padStart(3,"0")} m`;}
function recordedUtc(source){const text=source&&typeof source.recorded_at_utc==="string"&&source.recorded_at_utc?source.recorded_at_utc:null,unsynced=!!source&&source.clock_unsynced===true;return text==null&&!unsynced?null:{label:tr("ui.recorded_utc"),text,unsynced,warning:unsynced?tr("ui.clock_unsynced"):null};}
function heightRows(point){const measurement=(point&&point.measurement)||{},coordinate=(point&&point.coordinate)||[],msl=coordinate.length>2&&coordinate[2]!=null?coordinate[2]:null,antenna=measurement.antenna_height_mm==null?null:measurement.antenna_height_mm,ground=msl==null||antenna==null?null:msl-antenna;return{rows:[{label:tr("ui.height_msl"),value:mmText(msl)},{label:tr("ui.height_ellipsoid"),value:mmText(measurement.alt_ellipsoid_mm)},{label:tr("ui.geoid_separation"),value:mmText(measurement.geoid_sep_mm)},{label:tr("ui.antenna_height"),value:mmText(antenna)},{label:tr("ui.ground_height"),value:mmText(ground)}],hint:antenna===0?tr("ui.antenna_height_zero"):antenna==null?tr("ui.antenna_height_missing"):null};}
function fixLonLat(fix){if(fix&&Number.isSafeInteger(fix.lat_e8)&&Number.isSafeInteger(fix.lon_e8))return[fix.lon_e8/1e8,fix.lat_e8/1e8];return fix&&Number.isFinite(fix.lat)&&Number.isFinite(fix.lon)?[fix.lon,fix.lat]:null;}
const fixLabel=fix=>({0:"NO FIX",1:"GPS FIX",2:"DGPS",4:"RTK FIXED",5:"RTK FLOAT"})[Number((fix||{}).qual)]||String((fix||{}).fix_status_text||"NO FIX").replaceAll("_"," ");
const RTCM_EPOCH_WARN_SEC=5,RTCM_EPOCH_STALE_FALLBACK_SEC=15,RTCM_ARRIVAL_LIVE_SEC=5,STORAGE_RESERVE_RATIO=.2,CONTROL_TOLERANCE_H_M=.05,CONTROL_TOLERANCE_V_M=.1;
function routeStartupLabel(live){
const line=live&&live.active_line,startup=live&&live.route_startup;
if(!line||line.recording_mode!=="route"||line.state!=="recording"||!startup||startup.ready)return "";
if(startup.reason==="waiting_clock")return localText("Waiting for GNSS time");
if(startup.reason==="waiting_position")return localText("Waiting for usable position");
return `${localText("Stabilizing position")} ${startup.stable_sec||0}/${startup.required_sec||10} s`;
}
const duration=value=>{let seconds=Math.max(0,Math.floor(Number(value)||0)),hours=Math.floor(seconds/3600);seconds%=3600;const minutes=Math.floor(seconds/60);return hours?`${hours} h ${minutes} min`:`${minutes} min ${seconds%60} s`;};
const formatClock=value=>{const seconds=Math.max(0,Math.floor(Number(value)||0)),minutes=Math.floor(seconds/60);return`${String(minutes).padStart(2,"0")}:${String(seconds%60).padStart(2,"0")}`;};
const quantity=(count,one,many)=>`${count} ${globalThis.RtkI18n&&RtkI18n.quantityWord?RtkI18n.quantityWord(count,one,many):localText(Number(count)===1?one:many)}`;
try{localStorage.removeItem("rtk-samples");}catch(_){}
const sampleLabel=count=>count==="quality"?localText("Until quality is OK"):count===1?tr("ui.sample_single"):tr("ui.sample_avg",null,{count});
let keepAwake=localStorage.getItem("rtk-keep-awake")==="true",wakeLock=null,wakeRequest=null;
async function syncWakeLock(){
if(wakeRequest)return wakeRequest;
const wanted=()=>globalThis.isSecureContext&&navigator.wakeLock&&keepAwake&&!document.hidden,release=async lock=>{try{await lock.release();}catch(_){}};
const task=(async()=>{if(wakeLock&&!wanted()){const old=wakeLock;wakeLock=null;await release(old);}while(wanted()&&!wakeLock){let next;try{next=await navigator.wakeLock.request("screen");}catch(_){break;}if(!wanted()){await release(next);continue;}wakeLock=next;next.addEventListener("release",()=>{if(wakeLock===next)wakeLock=null;});}})();
wakeRequest=task;try{await task;}finally{if(wakeRequest===task)wakeRequest=null;}
}

const store={state:{live:null,tracking:null,status:null,route:null},listeners:new Set(),set(patch){Object.assign(this.state,patch);if(patch.live&&patch.live.capacity)observeCapacity(patch.live);this.listeners.forEach(fn=>fn(this.state))},subscribe(fn){this.listeners.add(fn);return()=>this.listeners.delete(fn);}};
const projectMapState=new Map();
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
const LEAVE_QUESTION_PAUSE_MS=30000;
let leavingDocument=false,leaveQuestion=null,leavePause=null;const pendingSheetSteps=new Set();
function leaveDocument(go,userAction){if(leaveQuestion)return leaveQuestion;const field=typeof fieldSetupDirtyGuard==="function"&&fieldSetupDirtyGuard();if(!leavingDocument&&field){if(leavePause&&!userAction)return Promise.resolve();leavePause=null;leaveQuestion=field.ask(true).then(accepted=>{leaveQuestion=null;if(!field.alive())return;if(!accepted){field.claim=null;const pause=leavePause={};setTimeout(()=>{if(leavePause===pause)leavePause=null;},LEAVE_QUESTION_PAUSE_MS);return;}field.discard();field.claim=null;return leaveDocument(go);});return leaveQuestion;}if(!leavingDocument&&main.querySelector('.configuration-layout[data-dirty="true"]')){if(leavePause&&!userAction)return Promise.resolve();leavePause=null;leaveQuestion=modal({title:"Discard unsaved changes?",description:tr("ui.sign_in_unsaved"),submit:tr("ui.sign_in_again"),danger:true}).then(accepted=>{leaveQuestion=null;if(!accepted){const pause=leavePause={};setTimeout(()=>{if(leavePause===pause)leavePause=null;},LEAVE_QUESTION_PAUSE_MS);return;}releaseDirtyGuard();return leaveDocument(go);});return leaveQuestion;}leavingDocument=true;const steps=[...pendingSheetSteps];if(!steps.length){go();return Promise.resolve();}return Promise.all(steps).then(()=>go());}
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
for(const method of ["json","text","blob","arrayBuffer"]){if(options.keepBodySignal&&typeof response[method]!=="function")continue;const read=response[method].bind(response);response[method]=async()=>{try{return await read();}catch(error){if(controller.signal.aborted)throw requestAbortError(timedOut);throw error;}finally{cleanup();}};}
if(response.status===401){if(restartHoldActive()){cleanup();const error=new Error("Session lost during restart");error.name="SessionLostError";error.status=401;throw error;}cleanup();controller.abort();signInRedirect(Boolean(options.userAction||options.method&&options.method!=="GET"));throw new Error("Session expired");}
if(response.status===403){cleanup();csrfToken=null;const error=new Error(tr("ui.action_refused_reload"));error.name="ForbiddenError";error.status=403;throw error;}
if(!response.ok){let message=await response.text(),payload=null;try{payload=JSON.parse(message);message=payload.message||payload.error||message;}catch(_){}const error=new Error(message||`HTTP ${response.status}`);error.status=response.status;error.code=payload&&typeof payload.error==="string"?payload.error:undefined;error.reasons=payload&&Array.isArray(payload.reasons)?payload.reasons.filter(reason=>typeof reason==="string"):undefined;error.path=payload&&typeof payload.path==="string"?payload.path:undefined;if(payload&&payload.measurement_refusal&&typeof payload.measurement_refusal==="object"&&!Array.isArray(payload.measurement_refusal))error.measurement_refusal=payload.measurement_refusal;throw error;}
if(!response.body&&!options.keepBodySignal)cleanup();
return response;
}catch(error){cleanup();if(controller.signal.aborted)throw requestAbortError(timedOut);throw error;}
},
async json(path,options){return(await this.request(path,options)).json();},async text(path,options){return(await this.request(path,options)).text();},
async csrf(){if(csrfToken)return csrfToken;csrfToken=(await this.json("/api/session",{userAction:true})).csrf_token;return csrfToken;},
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
async function optionalJson(path,signal){try{return await api.json(path,{signal});}catch(error){if(signal&&signal.aborted||error&&error.name==="AbortError")throw error;return null;}}
const ROUTE_CACHE_LIMIT=6;
const CACHED_VIEWS=new Set(["projects","archive","project"]);
const routeCache=new Map();
function cacheKey(route){return route.view==="project"?routeHash("project",{id:route.params.id}):route.path;}
function cacheGet(route){const key=route&&cacheKey(route);if(!route||!CACHED_VIEWS.has(route.view)||!routeCache.has(key))return null;const entry=routeCache.get(key);routeCache.delete(key);routeCache.set(key,entry);return entry;}
function cachePut(route,data){if(!route||!CACHED_VIEWS.has(route.view))return null;const key=cacheKey(route),entry={data,savedAt:Date.now()};routeCache.delete(key);routeCache.set(key,entry);while(routeCache.size>ROUTE_CACHE_LIMIT)routeCache.delete(routeCache.keys().next().value);return entry;}
function cacheForget(path){routeCache.delete(path);}
function forgetTrackingCache(projectId){cacheForget("projects");cacheForget("archive");if(projectId!==undefined){cacheForget(routeHash("project",{id:projectId}));return;}for(const path of [...routeCache.keys()])if(path.startsWith("projects/"))cacheForget(path);}
function staleStampText(savedAt,state){const time=new Date(savedAt).toLocaleTimeString(globalThis.RtkI18n&&RtkI18n.getLanguage()==="de"?"de-DE":globalThis.RtkI18n&&RtkI18n.getLanguage()==="pl"?"pl-PL":"en-GB",{hour:"2-digit",minute:"2-digit",second:"2-digit"});return tr("ui.cached_as_of",null,{time})+" · "+(state==="failed"?tr("ui.cached_failed"):tr("ui.cached_refreshing"));}
function staleStamp(savedAt){const retry=iconButton("Try again",()=>renderRoute(),"secondary");retry.hidden=true;const stamp=h("p",{class:"stale-stamp","data-stamp":"refreshing",role:"status"},h("span",{class:"stale-stamp-text",textRaw:staleStampText(savedAt,"refreshing")}),retry);stamp.dataset.savedAt=String(savedAt);return stamp;}
function setStampState(stamp,state){if(!stamp)return;stamp.setAttribute("data-stamp",state);stamp.querySelector(".stale-stamp-text").textContent=staleStampText(Number(stamp.dataset.savedAt),state);stamp.querySelector("button").hidden=state!=="failed";}
async function swrMount(route,signal,spec){const entry=cacheGet(route),stamp=entry?staleStamp(entry.savedAt):null;if(entry)spec.render(entry.data,stamp);else replace(main,skeleton(spec.label));let data;try{data=await spec.load(signal);}catch(error){if(signal.aborted||error.name==="AbortError")return null;if(!entry)throw error;setStampState(stamp,"failed");return null;}if(signal.aborted)return null;cachePut(route,data);if(spec.fresh)spec.fresh(data);if(!entry){spec.render(data,null);return data;}if(!spec.signature||spec.signature(data)!==spec.signature(entry.data))spec.render(data,stamp);setStampState(stamp,"fresh");return data;}
const MEASURE_ROUTE="measure";
const ROUTES=[{view:"measure",path:"measure",area:"measure",focus:["why"],root:true,layout:"field"},{view:"measure-stakeout",path:"measure/stakeout",area:"measure",rest:true,root:true,layout:"field"},{view:"field-setup",path:"measure/setup",area:"measure",parent:"measure",focus:["method","rules","frame","correction"],layout:"wide"},{view:"projects",path:"projects",area:"projects",root:true},{view:"archive",path:"archive",area:"projects",root:true},{view:"project",path:"projects/:id",area:"projects",parent:"projects",focus:["lines","points","stakeout","import"],layout:"wide"},{view:"device",path:"device",area:"device",focus:["status","connections","access","display","maintenance","changes"],root:true},{view:"connections-edit",path:"device/connections/edit",area:"device",parent:"connections",focus:["wifi","ntrip","fallback"]},{view:"diagnostics",path:"device/diagnostics",area:"device",parent:"device",focus:["log","rtcm","field","console"],layout:"wide"}];
const BRIDGES=[].map(([page,focus,view,parent,params,title])=>({page,focus,view,parent,params,title}));
function bridgeRow(page,focus){return BRIDGES.find(row=>row.page===page&&(row.focus===(focus||"")))||null;}
const AREAS={measure:{title:()=>tr("shell.nav_field"),icon:"circle"},projects:{title:()=>tr("app.projects"),icon:"diamond"},device:{title:()=>tr("app.device"),icon:"square"}};
const ROUTE_META={measure:()=>[tr("shell.nav_field")],"measure-stakeout":()=>[tr("shell.nav_field")],"field-setup":()=>[tr("ui.route_field_setup")],projects:()=>[tr("app.projects")],archive:()=>[tr("app.projects")],project:()=>[tr("shell.project")],device:()=>[tr("app.device")],"connections-edit":()=>[tr("shell.connections_edit")],diagnostics:()=>[tr("ui.route_diagnostics")]};
Object.assign(ROUTE_META,{connections:()=>[tr("ui.route_connections")]});
function routeTitle(view){return ROUTE_META[view]()[0];}
function resolveRoute(hash){const raw=String(hash||"").replace(/^#/,"").split("?")[0].replace(/^\/+|\/+$/g,"");const decode=part=>{try{return decodeURIComponent(part);}catch(error){return part;}};const parts=raw.split("/").filter(Boolean);let found=null,prefix=null;for(const route of ROUTES){const pattern=route.path.split("/"),params={};if(parts.length<pattern.length||!pattern.every((segment,index)=>segment===":id"?Boolean(params.id=decode(parts[index])):segment===parts[index]))continue;const extra=parts.slice(pattern.length);if(route.rest&&extra.length<2){if(extra.length)params.rest=extra.map(decode);}else if(extra.length===1&&(route.focus||[]).includes(extra[0]))params.focus=extra[0];else if(extra.length){if(!prefix||pattern.length>prefix.length)prefix={route,params,length:pattern.length};continue;}found={route,params};break;}found=found||prefix||{route:ROUTES[0],params:{}};const page=found.route.view,params=found.params,row=bridgeRow(page,params.focus),path=routeHash(page,params);if(row)for(const [key,value] of Object.entries(row.params||{}))if(value===null)delete params[key];else params[key]=value;return{view:row?row.view:page,page,path,root:found.route.area,params};}
function routeHash(view,params){const p=params||{},enc=part=>encodeURIComponent(String(part==null?"":part)),route=ROUTES.find(item=>item.view===view);if(!route){const row=BRIDGES.find(item=>item.view===view);return row?routeHash(row.page,{id:p.id,focus:row.focus||undefined}):MEASURE_ROUTE;}const parts=route.path.split("/").map(segment=>segment===":id"?enc(p.id):segment);if(route.rest&&Array.isArray(p.rest))parts.push(...p.rest.map(enc));else if(p.focus&&(route.focus||[]).includes(p.focus))parts.push(p.focus);return parts.join("/");}
function routeBridge(route){return route.view===route.page?null:BRIDGES.find(row=>row.page===route.page&&row.view===route.view)||null;}
function routeIsRoot(route){return!routeParent(route);}
function routeParent(route){const p=route.params||{},row=routeBridge(route),parent=row?row.parent:(ROUTES.find(item=>item.view===route.page)||{}).parent;if(route.page==="connections-edit")return{href:"/#device/connections",title:routeTitle("connections")};return parent?{href:"/#"+routeHash(parent,{id:p.id}),title:routeTitle(parent)}:null;}
const currentRoute=()=>resolveRoute(location.hash);
function canonicalizeRoute(){const route=currentRoute();if(location.hash.slice(1)!==route.path)history.replaceState(history.state,"",location.pathname+location.search+"#"+route.path);return route;}
function viewFallback(route){return VIEW_MOUNTS[route.view]?null:MEASURE_ROUTE;}
function navigation(){const link=(href,key,icon,title)=>h("a",{href:"/#"+href,"data-route":key},h("span",{class:"nav-icon nav-icon-"+icon,"aria-hidden":"true"}),h("span",{textRaw:title()}));return Object.entries(AREAS).map(([key,area])=>link(key,key,area.icon,area.title));}
replace($("desktop-nav"),navigation());replace($("mobile-nav"),navigation());
function headerSignOut(){const button=$("sign-out"),label=tr("ui.sign_out"),caption=button.querySelector(".header-action-label");if(caption)caption.textContent=label;button.setAttribute("aria-label",label);button.title=label;button.onclick=event=>runButtonAction(button,shellSignOut,event);}
let signOutRun=null;
function shellSignOut(event){const control=event&&event.target&&event.target.closest&&event.target.closest("button");return signOutRun||(signOutRun=shellSignOutRun(control).finally(()=>{signOutRun=null;}));}
async function shellSignOutRun(control){const owner=typeof fieldSetupDirtyGuard==="function"&&fieldSetupDirtyGuard(),locked=[main,$("shell-bottom"),document.querySelector(".app-header"),$("mobile-nav"),document.querySelector(".app-sidebar")];if(owner){if(owner.question||owner.pending||owner.moving||owner.claim==="document")return;const accepted=await ui.confirm({title:tr("shell.sign_out_unsaved"),description:owner.description,confirmLabel:tr("shell.sign_out_discard"),cancelLabel:tr("shell.sign_out_stay"),danger:true,signal:owner.signal}).result;if(!accepted||!owner.alive())return;owner.departing=true;}const why=$("shell-lock");locked.forEach(node=>node.inert=true);$("app").setAttribute("aria-busy","true");why.textContent=tr("shell.signing_out");try{return await logout();}finally{if(!leavingDocument){if(owner)owner.departing=false;locked.forEach(node=>node.inert=false);$("app").setAttribute("aria-busy","false");why.textContent="";setTimeout(()=>control&&control.isConnected&&control.focus(),0);}}}
let closingSheetFromHistory=false,ignoredSheetPops=[],sheetNavigation=null,reapplyingSheetNavigation=false;
function pushSheetEntry(){history.replaceState(Object.assign({},history.state,{rtkSheetBase:true}),"",location.href);history.pushState({rtkSheet:true},"",location.href);}
function bindSheetHistory(dialog,reuse=false){let settle;const step=dialog.sheetHistory=new Promise(resolve=>{settle=resolve;});if(!reuse)pushSheetEntry();dialog.addEventListener("close",()=>{if(!closingSheetFromHistory&&!leavingDocument&&history.state&&history.state.rtkSheet){pendingSheetSteps.add(step);step.then(()=>pendingSheetSteps.delete(step));ignoredSheetPops.push(settle);setTimeout(settle,1000);history.back();}else settle();closingSheetFromHistory=false;},{once:true});}
function navigateAfterSheet(dialog,hash,signal){const from=location.hash;return Promise.resolve(dialog.sheetHistory).then(()=>{if(!leavingDocument&&!(signal&&signal.aborted)&&location.hash===from)location.hash=hash;});}
function onSheetPopstate(){if(reapplyingSheetNavigation)return;const state=history.state||{},tagged=Boolean(state.rtkSheet||state.rtkSheetBase),dialog=[...overlay.querySelectorAll("dialog[open]")].pop();if(tagged&&ignoredSheetPops.length){ignoredSheetPops.shift()();if(ignoredSheetPops.length)return;if(leavingDocument){sheetNavigation=null;return;}if(sheetNavigation!==null){const target=sheetNavigation;sheetNavigation=null;if(location.hash!==target){reapplyingSheetNavigation=true;try{location.hash=target;}finally{reapplyingSheetNavigation=false;}}return;}if(dialog&&!state.rtkSheet)pushSheetEntry();return;}if(!tagged){if(ignoredSheetPops.length)sheetNavigation=location.hash;if(dialog){closingSheetFromHistory=true;dialog.close("cancel");}return;}if(!dialog)return;if(dialog.closeGuard){pushSheetEntry();requestSheetClose(dialog);return;}closingSheetFromHistory=true;dialog.close("cancel");}
async function requestSheetClose(dialog){if(!dialog.closeGuard){dialog.close();return true;}let allowed=true;try{allowed=(await dialog.closeGuard())===true;}catch(_){allowed=true;}if(allowed&&dialog.open)dialog.close();return allowed;}
new MutationObserver(records=>records.forEach(record=>record.addedNodes.forEach(node=>{if(node instanceof HTMLDialogElement&&!node.dataset.historyBound){node.dataset.historyBound="true";bindSheetHistory(node,node.dataset.historyReuse==="true");}}))).observe(overlay,{childList:true});
addEventListener("popstate",onSheetPopstate);

let staleSinceSeq=null,freshnessUptime=null,liveAt=null,liveFixSeen=null,liveSince=null;
function fixIsUsable(fix){return Boolean(fix&&!fix.stale&&(staleSinceSeq==null||fix.fix_seq>staleSinceSeq));}
function fixIsStale(fix){return Boolean(fix)&&!fixIsUsable(fix);}
function measurementApproved(live){return Boolean((live&&live.current_quality||{}).accepted)&&fixIsUsable(live&&live.current_fix);}
function startLineVerdict(live,mode){if(measurementApproved(live))return null;return mode==="route"?{blocked:false,text:tr("ui.route_without_approval")}:{blocked:true,text:tr("ui.start_line_survey_blocked")};}
function staleText(fix){const seconds=fix.fix_age_ms==null?"—":Math.round(fix.fix_age_ms/1000);return tr("ui.fix_stale",null,{seconds}).replace("{seconds}",seconds);}
function ingestFreshness(live){if(!live)return false;const fix=live.current_fix,system=live.system||{},uptime=system.uptime_sec==null?NaN:Number(system.uptime_sec);if(Number.isFinite(uptime)){if(freshnessUptime!=null&&uptime<freshnessUptime-10){staleSinceSeq=null;freshnessUptime=uptime;}else freshnessUptime=freshnessUptime==null?uptime:Math.max(freshnessUptime,uptime);}if(fix){if(!Number.isFinite(fix.fix_seq))staleSinceSeq=null;else if(fix.stale)staleSinceSeq=staleSinceSeq==null?fix.fix_seq:Math.max(staleSinceSeq,fix.fix_seq);}live.fix_usable=fixIsUsable(fix);return live.fix_usable;}
const LIVE_DELAYED_MS=3000,LIVE_LOST_MS=10000,FIX_AGE_SHOWN_MS=3000;
function noteLiveAnswer(live,now){const fix=live&&live.current_fix;if(!fix||typeof fix!=="object"||fix===liveFixSeen)return false;liveFixSeen=fix;liveAt=now??performance.now();return true;}
function noteLiveAttempt(now,restart){if(liveSince==null||(restart&&liveAt==null))liveSince=now??performance.now();}
function liveAgeMs(now){return liveAt==null?null:Math.max(0,(now??performance.now())-liveAt);}
function liveLinkState(ageMs,intervalMs){if(ageMs==null)return"connecting";const slack=Math.max(0,(intervalMs||2000)-2000);return ageMs<LIVE_DELAYED_MS+slack?"live":ageMs<LIVE_LOST_MS+slack?"delayed":"lost";}
function liveView(intervalMs,now){const t=now??performance.now(),age=liveAgeMs(t);if(age!=null)return{age,link:liveLinkState(age,intervalMs),never:false};return{age:null,link:liveSince!=null&&liveLinkState(t-liveSince,intervalMs)==="lost"?"lost":"connecting",never:true};}
function gateDeviationText(items){return(Array.isArray(items)?items:[]).map(item=>`${item.key} ${item.value} ${item.key==="required_fix"||String(item.key).startsWith("max_")?">":"<"} ${item.default}`).join(" · ");}
function gateLimitFormat(value,minimum){const number=Number(value);return Number.isFinite(number)?number.toFixed(Math.max(minimum,(String(number).split(".")[1]||"").length)):null;}
function gateLimitsLine(limits){if(!limits||typeof limits!=="object")return"";const fix=limits.fix_quality||limits.required_fix,part=(prefix,value,suffix,minimum)=>{const text=gateLimitFormat(value,minimum);return value==null||text==null?null:`${prefix}${text}${suffix}`;};return[fix?String(fix).replaceAll("_"," "):null,part("≥",limits.min_satellites," sat",0),part("HDOP ≤",limits.max_hdop,"",0),part("age ≤",limits.max_correction_age_sec," s",0),part("H ≤",limits.max_gst_horizontal_sigma_m," m",2),part("V ≤",limits.max_gst_vertical_sigma_m," m",2),part("spread ≤",limits.max_horizontal_spread_m," m",2),part("window ",limits.quality_window_samples,"",0)].filter(Boolean).join(" · ");}
function gateBadge(){return h("div",{class:"gate-softened",role:"status",hidden:true});}
function renderGateBadge(node,items){const list=Array.isArray(items)?items:[],signature=JSON.stringify(list);if(node.dataset.signature===signature)return;node.dataset.signature=signature;node.hidden=!list.length;node.title=gateDeviationText(list);replace(node,list.length?[h("b",{text:tr("ui.gate_softened")}),...list.map(item=>h("span",{class:"gate-entry",text:gateDeviationText([item])}))]:[]);}
function accuracyValue(value){return Number.isFinite(value)&&value>0?value:null;}
function previousAccuracy(fix,elapsedMs=liveAgeMs()||0){const previous=fix&&fix.previous_receiver_accuracy;return fix&&!fixIsStale(fix)&&fix.qual>0&&!fix.receiver_accuracy&&previous&&typeof fix.utc==="string"&&typeof previous.utc==="string"&&previous.utc!==fix.utc&&Number.isFinite(previous.age_ms)&&previous.age_ms>=0&&Number.isFinite(elapsedMs)&&elapsedMs>=0&&previous.age_ms+elapsedMs<2000&&accuracyValue(previous.horizontal_sigma_m)!=null&&accuracyValue(previous.altitude_sigma_m)!=null?previous:null;}
const ACCURACY_PREVIOUS_LATE_MS=1500;
function previousAccuracyExplicit(fix,elapsedMs=liveAgeMs()||0){const previous=previousAccuracy(fix,elapsedMs);return previous&&(fix.pending_gst!==true||previous.age_ms+elapsedMs>=ACCURACY_PREVIOUS_LATE_MS)?previous:null;}
function currentAccuracy(fix){const accuracy=fix&&fix.receiver_accuracy;return accuracy&&(!accuracy.utc||accuracy.utc===fix.utc)?accuracy:null;}
function displayAccuracy(fix){return currentAccuracy(fix)||previousAccuracy(fix)||{};}
function agePreviousAccuracy(live,elapsedMs){const fix=live?.current_fix,previous=fix?.previous_receiver_accuracy;if(!previous)return live;return {...live,current_fix:{...fix,previous_receiver_accuracy:{...previous,age_ms:Number.isFinite(previous.age_ms)&&Number.isFinite(elapsedMs)&&elapsedMs>=0?previous.age_ms+elapsedMs:2000}}};}
function storageBlocked(live){const capacity=(live&&live.capacity)||{},board=(live&&live.board)||{};return capacity.writable===false||Boolean(board.fs_total_bytes>0&&board.fs_free_bytes/board.fs_total_bytes<STORAGE_RESERVE_RATIO);}
function requiredFixName(limits){return(limits&&(limits.fix_quality||limits.required_fix)||"RTK_FIXED").replaceAll("_"," ");}
function measurementPhaseText(phase,limits){if(phase==="waiting_fix")return tr("ui.phase_waiting_fix",null,{fix:requiredFixName(limits)});if(phase==="collecting")return localText("Collecting valid samples");if(phase==="checking_spread")return localText("Checking measurement spread");return null;}
function guardStaleSubmit(dialog,form,save,extra){const info=h("p",{class:"muted fix-guard",role:"status",hidden:true}),actions=form.querySelector(".sheet-actions"),check=()=>{const link=liveView(livePollIntervalMs(MEASURE_ROUTE)).link;if(link==="lost"){save.disabled=true;info.hidden=false;const text=liveLostText(null).action;if(info.textContent!==text)info.textContent=text;return false;}const live=store.state.live||{};ingestFreshness(live);const fix=live.current_fix;if(!fixIsUsable(fix)){save.disabled=true;info.hidden=false;const stale=fix?staleText(fix):tr("ui.no_current_position");if(info.textContent!==stale)info.textContent=stale;return false;}const verdict=extra?extra(live,form):null,next=verdict&&verdict.text||"";save.disabled=Boolean(verdict&&verdict.blocked);if(info.textContent!==next)info.textContent=next;info.hidden=!info.textContent;return !save.disabled;},stop=store.subscribe(check);liveDialogChecks.add(check);form.addEventListener("change",check);dialog.addEventListener("close",stop,{once:true});dialog.addEventListener("close",()=>liveDialogChecks.delete(check),{once:true});if(actions)actions.before(info);else form.append(info);check();return check;}
const liveDialogChecks=new Set();

const FIX_STALE_AFTER_MS=3000;
const liveHold=new Map();
let holdEpoch=null;
function liveHoldClean(key,value){const number=item=>typeof item==="number"&&Number.isFinite(item);if(key!=="pos"&&key!=="capacity")return number(value)&&value>=0&&value<={h:1e4,v:1e4,corr:Infinity,sats:255,hdop:99.9,stakeDistance:Infinity}[key]?value:undefined;if(Object.prototype.toString.call(value)!=="[object Object]")return;const copy=Object.fromEntries(Object.entries(value));return Object.entries(copy).every(([name,item])=>key==="pos"?item==null||number(item)&&!(Math.abs(item)>{lat:90,lon:180,lat_e8:9e9,lon_e8:18e9}[name]):item===null||typeof item==="boolean"||name==="level"&&typeof item==="string"||number(item)&&item>=0)&&(key!=="pos"||fixLonLat(copy))?copy:undefined;}
function liveHoldReset(){liveHold.clear();holdEpoch=null;}
function holdValue(key,value,{seq=null,boot=null,scope=null,now=performance.now(),observedAt=now}={}){let entry=liveHold.get(key);if(entry&&(boot!=null&&entry.boot!=null&&boot!==entry.boot||scope!==entry.scope))entry=liveHold.delete(key)&&null;const clean=liveHoldClean(key,value),order=Number.isFinite(seq)?seq:null,held=clean===undefined||!Number.isFinite(observedAt)||entry&&order!=null&&entry.seq!=null&&order<entry.seq;if(!held)liveHold.set(key,entry={value:clean,seq:order??entry?.seq??null,at:Math.max(entry?.at??-Infinity,observedAt),boot,scope});return entry?{value:entry.value,ageMs:Math.max(0,now-entry.at),origin:held?"held":"current"}:{value:null,ageMs:null,origin:"unknown"};}
function liveAccuracyNow(fix,elapsedMs=liveAgeMs()||0,options){const age=fix?.fix_age_ms;if(!fixIsUsable(fix)||!(fix.qual>0)||!(Number.isFinite(age)&&age>=0&&age+elapsedMs<FIX_STALE_AFTER_MS))return null;const current=currentAccuracy(fix),estimate=current||!previousAccuracyExplicit(fix,elapsedMs)&&previousAccuracy(fix,elapsedMs),own=fix.accuracy_age_ms;return estimate?{h:accuracyValue(estimate.horizontal_sigma_m),v:accuracyValue(estimate.altitude_sigma_m),ageMs:!current?estimate.age_ms+elapsedMs:options?.source==="live"?0:Number.isFinite(own)&&own>=0?own+elapsedMs:null}:null;}
function fixFreshness(prev,live,now,elapsed){const fix=live?.current_fix||{},boot=live?.system?.boot_id??null,seq=Number.isFinite(fix.fix_seq)?fix.fix_seq:null,age=fix.fix_age_ms,valid=Number.isFinite(age)&&age>=0,rebooted=boot!=null&&prev?.boot!=null&&boot!==prev.boot,older=!rebooted&&seq<prev?.seq,epoch=!prev||rebooted||seq!=null&&(prev.seq==null||seq>prev.seq)?{seq,boot,at:now-elapsed-age}:{...prev};if(!valid)epoch.at=-Infinity;return{epoch,ageMs:Math.max(now-epoch.at,valid?age+elapsed:Infinity),current:!older&&valid&&age+elapsed<FIX_STALE_AFTER_MS&&now-epoch.at<FIX_STALE_AFTER_MS};}
function holdLiveMetrics(live,now=performance.now(),lost=false,options){const fix=live?.current_fix||{},boot=live?.system?.boot_id??null,seq=Number.isFinite(fix.fix_seq)?fix.fix_seq:null,elapsed=liveAgeMs(now)??0,out={},fresh=fixFreshness(holdEpoch,live,now,elapsed);holdEpoch=fresh.epoch;const usable=!lost&&fresh.current&&fixIsUsable(fix)&&fix.qual>0,accuracy=usable?liveAccuracyNow(fix,elapsed,options):null,put=(key,value,observedAt=holdEpoch.at)=>holdValue(key,usable?value:null,{seq,boot,now,observedAt});for(const key of["h","v"]){const ms=accuracy?.ageMs,entry=ms===null?{value:liveHoldClean(key,accuracy[key])??null,ageMs:null,origin:"unknown"}:put(key,accuracy?.[key],ms?now-ms:undefined);out[key]=entry.origin==="current"&&ms>=ACCURACY_PREVIOUS_LATE_MS?{...entry,origin:"held"}:entry;}for(const [key,field] of[["corr","correction_age_sec"],["sats","sats"]])out[key]=put(key,fix[field]);out.capacity=holdValue("capacity",!lost&&live?.capacity,{boot,now,observedAt:now-elapsed,scope:live?.active_project?.id??null});return out;}
function liveMetricModel(entry,quality,{pendingGst=false}={}){const origin=entry?.origin,held=origin==="held";return{held,note:held?heldValueAge(entry.ageMs,{pendingGst}):"",state:held?"stale":origin==="current"?quality??"na":"na"};}
let activeController=null,pollTimer=0,pollBusy=false,connectionState={label:"Connecting",state:"warn"};
let pillEpoch=null,liveFailure=null,pillSeen=null;
const LINK_SYMBOL={live:"●",delayed:"◐",held:"◐",connecting:"◌",lost:"○",error:"○"};
function livePollIntervalMs(path){if(/^measure\/stakeout(\/|$)/.test(path))return 0;if(path==="measure/why")return 2000;return path===MEASURE_ROUTE||/^projects\//.test(path)?2000:5000;}
function pillFresh(live,view){return fixFreshness(pillEpoch,live,performance.now(),view.age??0);}
function pillState(view,live){return liveFailure?"error":view.never||view.link==="lost"?view.link:!live||!pillFresh(live,view).current||fixIsStale(live.current_fix)?"held":"live";}
function fixHistoryReset(){liveHoldReset();pillEpoch=null;}
addEventListener("offline",()=>{liveFailure="Offline — waiting";});
function setConnection(label,state){connectionState={label,state:state||"warn"};if(state==="error"){capacityEstimate.reset();updateGlobalStatus(store.state.live);if(currentRoute().path===MEASURE_ROUTE&&store.state.live)updateCapacityPanel(store.state.live);}}
function pillGate(live,link,stale){const verdict=live&&live.current_quality;if(!live||stale||(link!=="live"&&link!=="delayed")||!verdict||typeof verdict!=="object")return"unknown";return verdict.accepted===true&&!gateRows(live).some(row=>row.state==="fail")?"ready":"blocked";}
function sidebarIdentity(live){const system=live&&live.system||{};if(system.display_name)$("sidebar-name").textContent=system.display_name;if(system.version)$("sidebar-version").textContent="V"+system.version+" · "+location.hostname;}
store.subscribe(state=>sidebarIdentity(state.live));
const bannerText=host=>{if(host.firstChild)host.firstChild.textContent=tr("shell.conn_lost");};
function connectionBanner(lost){const host=$("shell-connection");if(host.hidden===!lost)return;host.removeAttribute("role");host.replaceChildren(...lost?[h("b")]:[]);bannerText(host);host.hidden=!lost;}
document.addEventListener("rtk-language-change",()=>bannerText($("shell-connection")));
function updateGlobalStatus(live){ingestFreshness(live);noteLiveAnswer(live);if(live)pillEpoch=fixFreshness(pillEpoch,live,performance.now(),liveAgeMs()??0).epoch;if(live&&live.current_fix&&live.current_fix!==pillSeen){pillSeen=live.current_fix;liveFailure=null;}
const target=$("live-state"),label=target.querySelector("b"),symbol=target.querySelector("span"),detail=target.querySelector("small"),
word=target.querySelector(".pill-word"),value=target.querySelector(".pill-value"),more=target.querySelector(".pill-more"),
view=liveView(livePollIntervalMs(currentRoute().path)),link=view.link,state=pillState(view,live),fix=live&&live.current_fix||{},stale=fixIsStale(live&&live.current_fix),cause=correctionsCause(live),
quality=({4:"ok",5:"warn"})[fix.qual],tone=!quality?"bad":fix.correction_age_sec==null?"na":quality;
connectionBanner(state==="error"||state==="lost");
word.textContent=more.textContent="";detail.hidden=false;
const applyLink=pill=>{target.className="live-state "+pill.cls;target.dataset.link=pill.state;symbol.textContent=pill.symbol;};
const say=parts=>{const title=parts.filter(Boolean).join(" · ");if(target.title!==title){target.title=title;target.setAttribute("aria-label",title+". "+localText("Open status"));}};
if(state==="error"||state==="lost"){
applyLink({state,cls:"error",symbol:LINK_SYMBOL[state]});label.textContent=tr("shell.pill_lost");value.textContent=formatAge(view.age);
say([label.textContent,value.textContent,liveFailure?localText(liveFailure):tr("ui.link_lost")]);return;
}
if(state==="held"){
applyLink({state,cls:"na",symbol:LINK_SYMBOL.held});label.textContent=stale?tr("ui.fix_stale_short"):fixLabel(fix);value.textContent=formatAge(live&&pillFresh(live,view).ageMs)||"—";
say([label.textContent,trText("format.held",null,{age:value.textContent}),tr("ui.link_delayed")]);return;
}
if(state==="connecting"){applyLink({state,cls:"warn",symbol:LINK_SYMBOL.connecting});label.textContent=tr("ui.link_connecting");value.textContent="";detail.hidden=true;say([label.textContent]);return;}
const line=live&&live.active_line,
recording=line&&line.state==="recording",paused=line&&line.state==="paused",progress=live&&live.measurement_progress||{},
accuracy=displayAccuracy(fix),corrections=fix.correction_age_sec,age=live&&live.rtcm&&(live.rtcm.epoch_age_sec!=null?live.rtcm.epoch_age_sec:live.rtcm.last_msg_age_sec),
horizontal=accuracy.horizontal_sigma_m,accuracyText=horizontal==null?"H —":`H ${fmt(horizontal,Number(horizontal)<1?3:1)} m`,
startupText=routeStartupLabel(live),activity=progress.active?`● ${formatClock(progress.elapsed_sec)} · ${localText("Measuring")}`:
recording?(startupText||`● ${formatClock(line.recording_sec)} · ${localText("Recording")}`):paused?localText("Recording paused"):"",
receiverDetail=[age!=null&&age>RTCM_EPOCH_WARN_SEC?tr("ui.link_latency",null,{seconds:fmt(age,1)}):null,accuracyText].filter(Boolean).join(" · "),
storage=live&&live.tracking_startup&&live.tracking_startup.state!=="ready"?[cause&&cause.short,localText(live.tracking_startup.state==="error"?"Survey storage unavailable":"Loading survey storage")]:[];
applyLink({state,cls:tone,symbol:recording||progress.active?tr("shell.pill_rec"):LINK_SYMBOL.live});
label.textContent=fixLabel(fix);
const blocked=!storage.length&&pillGate(live,link,stale)==="blocked",diagnostics=live&&live.field_diagnostics;
word.textContent=tr("shell.pill_corrections")+" ";value.textContent=corrections==null?"—":decimalText(fmt(corrections,1))+" s";
if(fix.sats!=null)more.textContent=" · "+trText("shell.pill_sats",null,{count:fix.sats});
say([label.textContent,word.textContent+value.textContent+more.textContent,...storage,tr("ui.link_live"),blocked?tr("ui.pill_measurement_blocked"):null,cause&&cause.text,diagnostics&&diagnostics.enabled?localText(diagnostics.error?"DIAG error · ":"DIAG on · ").slice(0,-3):null,activity,line&&line.name,receiverDetail,
progress.active?`${progress.collected||0} ${localText("valid samples")}`:""]);
}
setInterval(()=>{if(!document.hidden&&/lost|error|held/.test($("live-state").dataset.link))updateGlobalStatus(store.state.live);},1000);
function setHeader(route){shell.beginRoute(route,activeController&&activeController.signal);}
function shellSignOutBridge(){const button=h("button",{type:"button",class:"btn secondary","data-shell-signout":"","data-bridge":"#118",textRaw:tr("ui.sign_out")});button.addEventListener("click",event=>runButtonAction(button,shellSignOut,event));return button;}
function actionContext(route){return route&&route.page==="measure-stakeout"?"stakeout":null;}
function shellWriteRoute(next,current,signal){if(next.path!==current.path)history.replaceState(history.state,"",location.pathname+location.search+"#"+next.path);store.set({route:next});shell.adopt(next,signal);if(next.page!==current.page||livePollIntervalMs(next.path)!==livePollIntervalMs(current.path))startPolling();}
function shellReplaceRoute(path,signal,owner){if(!signal||signal!==owner||signal.aborted||history.state&&history.state.rtkSheet)return null;const current=currentRoute(),next=resolveRoute(path);if(main.getAttribute("aria-busy")==="true"||next.page!==current.page||next.view!==current.view||next.params.id!==current.params.id||String(next.params.rest)!==String(current.params.rest)){shellNavigate(path,null);return null;}shellWriteRoute(next,current,signal);return next;}
async function shellReplaceMount(path,signal,owner,beforeWrite){const stale=()=>!signal||signal!==owner()||signal.aborted||history.state&&history.state.rtkSheet||main.getAttribute("aria-busy")==="true"||main.querySelector('.configuration-layout[data-dirty="true"]');if(stale())return null;const current=currentRoute(),next=resolveRoute(path),mount=VIEW_MOUNTS[next.view];if(typeof mount!=="function"||mount!==VIEW_MOUNTS[current.view]||next.params.id!==current.params.id||typeof fieldSetupBeforeRoute==="function"&&!await fieldSetupBeforeRoute()||stale()||currentRoute().path!==current.path||beforeWrite&&beforeWrite()!==true)return null;shellWriteRoute(next,current,signal);return next;}
function shellNavigate(path,handler){const target=String(path).replace(/^#/,""),current=currentRoute(),next=resolveRoute(target);if(handler&&next.page===current.page&&!(history.state&&history.state.rtkSheet)){shellWriteRoute(next,current,handler.signal);try{handler.fn(next);}catch(error){showError(error);}return;}if(target===current.path){if(current.view==="why"&&!overlay.querySelector("dialog.why-sheet[open]")){const reuse=Boolean(history.state&&history.state.rtkSheet);openWhyNot();const dialog=overlay.querySelector("dialog.why-sheet[open]");if(dialog&&reuse)dialog.dataset.historyReuse="true";}return;}const link=h("a",{href:"/#"+target,hidden:true});document.body.append(link);link.click();link.remove();}
const shell=(()=>{
const app=$("app"),header=document.querySelector(".app-header"),back=$("view-back"),context=$("view-kicker"),titleAction=$("view-title-action"),extra=$("header-extra"),bottom=$("shell-bottom"),bar=$("shell-action-bar"),capture=$("shell-capture"),flow=$("feedback-dock");
let owner=null,route=null,customHeader=false,explicitActions=false,legacyDock=null;
const feedbackHosts=new WeakMap();
let focusHandler=null,shownPath=null;
const updateSize=()=>{
const held=typeof restartHoldActive==="function"&&restartHoldActive();
const hasActions=bar.children.length>0,hasCapture=!capture.hidden&&capture.children.length>0;
if(bottom.hidden!==Boolean(held||!hasActions&&!hasCapture))bottom.hidden=Boolean(held||!hasActions&&!hasCapture);
bar.hidden=!hasActions;
document.documentElement.style.setProperty("--shell-nav-space",getComputedStyle(app).getPropertyValue("--shell-nav-space"));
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
const applyHeader=options=>{
const sub=options.kind==="sub";
header.dataset.kind=sub?"sub":"root";$("view-title").textContent=options.title||"";
context.hidden=!sub||!options.context;context.textContent=sub&&options.context?options.context+" /":"";
replace(titleAction,...(options.titleAction?[options.titleAction]:[]));titleAction.hidden=!options.titleAction;
back.hidden=!sub||!options.back;
if(options.back){back.href=options.back.href||options.back;back.setAttribute("aria-label",tr("shell.back_to",null,{context:options.back.title||options.context||""}));}
replace(extra,...(options.action?[options.action]:[]));updateSize();
};
const applyRouteChrome=item=>{
const root=routeIsRoot(item),current=item.root,page=ROUTES.find(entry=>entry.view===item.page)||{};
app.dataset.shellRoot=String(root);if(page.layout)document.documentElement.dataset.layout=page.layout;else document.documentElement.removeAttribute("data-layout");
document.querySelectorAll("[data-route]").forEach(link=>{if(link.dataset.route===current)link.setAttribute("aria-current","page");else link.removeAttribute("aria-current");});
};
const applyRouteHeader=item=>{
const row=routeBridge(item),parent=routeParent(item),root=routeIsRoot(item);
applyHeader({kind:root?"root":"sub",title:routeTitle(row&&row.title==="page"?item.page:item.view),context:parent?parent.title:AREAS[item.root].title(),back:parent,action:item.view==="device"?h("a",{class:"header-link",href:"/#device/diagnostics"},h("span",{class:"header-action-label",textRaw:ROUTE_META.diagnostics()[0]}),h("span",{"aria-hidden":"true",textRaw:"›"})):null});
applyRouteChrome(item);
const label=tr("shell.primary_nav");$("mobile-nav").setAttribute("aria-label",label);$("desktop-nav").setAttribute("aria-label",label);
document.querySelector(".skip-link").textContent=tr("shell.skip_content");
bar.setAttribute("aria-label",tr("shell.actions"));capture.setAttribute("aria-label",tr("shell.capture"));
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
const name=$("view-title"),product=document.title;new MutationObserver(()=>{document.title=(name.textContent?name.textContent+" · ":"")+product;}).observe(name,{childList:true,characterData:true,subtree:true});
addEventListener("resize",updateSize);
new MutationObserver(adoptLegacy).observe(main,{childList:true,subtree:true});
new MutationObserver(updateSize).observe(capture,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
if(typeof ResizeObserver!=="undefined"){const resize=new ResizeObserver(updateSize);resize.observe(bottom);resize.observe(header);}
return {
beginRoute(item,signal){owner=signal;route=item;customHeader=false;explicitActions=false;focusHandler=null;clearActions();applyRouteHeader(item);if(signal)signal.addEventListener("abort",()=>{if(owner===signal){owner=null;focusHandler=null;clearActions();}},{once:true});},
finishRoute(item,signal){if(owner!==signal||signal&&signal.aborted)return;if(!customHeader){const projectTitle=item.view==="project"?$("view-title").textContent:null;applyRouteHeader(item);if(projectTitle)$("view-title").textContent=projectTitle;}adoptLegacy();const active=document.activeElement;if(shownPath!==null&&shownPath!==item.path&&!(active&&active!==document.body&&active.isConnected)&&!overlay.querySelector("dialog[open]")&&!(typeof statusRefs!=="undefined"&&statusRefs&&statusRefs.activation))main.focus({preventScroll:true});shownPath=item.path;},
setHeader(options){if(options.signal&&options.signal!==owner||owner&&owner.aborted)return false;customHeader=true;applyHeader(options);return true;},
setActionBar(nodes,layout="equal",signal=owner){if(signal&&signal!==owner||signal&&signal.aborted)return null;explicitActions=true;legacyDock=null;replace(bar,...(nodes==null?[]:Array.isArray(nodes)?nodes:[nodes]));bar.dataset.layout=layout;if(actionContext(route))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");updateSize();return bar;},
captureSlot:()=>capture,
flowNotices:()=>flow,
renderFeedback(items,now){const measure=onMeasureScreen();renderHost(capture,measure?feedbackVisible(items.filter(item=>item.key==="capture"),"capture",now):[],"capture");renderHost(flow,feedbackVisible(measure?items.filter(item=>item.key!=="capture"&&!item.quietOnMeasure):items,"dock",now),"dock");flow.setAttribute("aria-label",tr("ui.feedback_region"));updateSize();},
navigate(path){return shellNavigate(path,focusHandler);},
replaceRoute(path,signal=owner){return shellReplaceRoute(path,signal,owner);},
onFocus(fn,signal=owner){if(!signal||signal!==owner||signal.aborted)return false;focusHandler={fn,signal};return true;},
replaceMount(path,signal=owner,{beforeWrite}={}){return shellReplaceMount(path,signal,()=>owner,beforeWrite);},
adopt(item,signal){if(!signal||signal!==owner||signal.aborted)return false;route=item;applyRouteChrome(item);if(actionContext(item))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");return true;}
};
})();
const LOADING_TEXT_DELAY_MS=1000;
function loadingElapsedSeconds(startedAt,now){return now-startedAt<LOADING_TEXT_DELAY_MS?null:Math.floor((now-startedAt)/1000);}
function cancelLoading(controller){if(!(controller===activeController&&!controller.signal.aborted))return;controller.abort();const message=notice(tr("ui.loading_cancelled"),"warn");message.setAttribute("data-notice","load-cancelled");replace(main,message,iconButton("Try again",()=>renderRoute(),"primary"));main.setAttribute("aria-busy","false");}
function skeleton(label){const controller=activeController,startedAt=performance.now(),cancel=h("button",{type:"button",class:"btn secondary","data-loading-cancel":"",hidden:true,text:tr("ui.loading_cancel")}),elapsed=h("span",{class:"skeleton-elapsed"}),status=h("div",{class:"skeleton-status",hidden:true},h("span",{class:"skeleton-label",text:localText(label)}),elapsed,cancel),node=h("div",{class:"screen-skeleton","aria-label":localText(label)},h("span"),h("span"),h("span"),status);if(controller)cancel.addEventListener("click",()=>cancelLoading(controller));const timer=setInterval(()=>{if(!node.isConnected||controller&&controller.signal.aborted){clearInterval(timer);return;}const seconds=loadingElapsedSeconds(startedAt,performance.now());if(seconds===null)return;elapsed.textContent=tr("ui.loading_elapsed",null,{seconds});status.hidden=false;cancel.hidden=!(node.parentNode===main);},LOADING_TEXT_DELAY_MS);return node;}
function notice(message,kind="info"){return h("div",{class:"notice "+kind,role:kind==="critical"?"alert":"status",text:message});}
function frameTallyText(frames){return Object.entries(frames||{}).sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:a[0]>b[0]?1:0)).map(([frame,count])=>`${frame==="unknown"?tr("ui.frame_unknown_key"):frame} ${count}`).join(" · ");}
function frameNoticeInfo(project){if(!project)return null;if(project.mixed_frames)return{kind:"mix",text:tr("ui.frame_mix_warning").split("{frames}").join(frameTallyText(project.frames))};if(project.unknown_frames)return{kind:"unknown",text:tr("ui.frame_unknown_warning")};return null;}
function frameMixHint(requiredFix){return requiredFix==="DGPS"?tr("ui.frame_mix_hint"):"";}
function runButtonAction(button,handler,event){if(button.disabled)return;const owned=()=>typeof button.kitAlive!=="function"||button.kitAlive();let result;try{result=handler(event);}catch(error){if(owned())showError(error);return;}if(result&&typeof result.then==="function"){button.disabled=true;button.classList.add("busy");button.setAttribute("aria-busy","true");Promise.resolve(result).catch(error=>{if(owned())showError(error);}).finally(()=>{if(button.isConnected&&owned()){button.disabled=false;button.classList.remove("busy");button.removeAttribute("aria-busy");if(button.kitRefresh)button.kitRefresh();}});}}
function iconButton(label,handler,kind="secondary"){if(label==="Restart device")label=tr("ui.device_restart");const button=h("button",{type:"button",class:"btn "+kind,text:label});button.addEventListener("click",event=>runButtonAction(button,handler,event));return button;}
function fieldHelp(field,input){if(typeof field.help!=="function")return field.help?h("small",{text:field.help}):[];const note=h("small",{"data-hint":field.helpKey||field.name}),sync=()=>{const value=field.help(input.value);note.textContent=value||"";note.hidden=!value;};sync();input.addEventListener("change",sync);input.addEventListener("input",sync);return note;}
async function modal({title,description,fields=[],submit="Save",danger=false,requiresFix=false,submitGuard=null,content=[],onCreate=null,signal=null,cancelLabel=null}){return new Promise(resolve=>{const opener=document.activeElement,dialog=h("dialog",{class:"action-sheet","aria-labelledby":"sheet-title"}),form=h("form",{method:"dialog",class:"sheet-form"}),heading=h("h2",{id:"sheet-title",text:title});form.append(h("div",{class:"sheet-grip","aria-hidden":"true"}),heading);if(description)form.append(h("p",{class:"muted",text:description}));fields.forEach(field=>{let input;if(field.type==="select"){input=h("select",{name:field.name,required:field.required});field.options.forEach(option=>input.append(h("option",{value:option.value,textRaw:option.label,selected:option.value===field.value})));}else input=h(field.multiline?"textarea":"input",{name:field.name,type:field.type||"text",value:field.value||"",required:field.required,placeholder:field.placeholder&&localText(field.placeholder),maxLength:field.maxLength,inputMode:field.inputMode,min:field.min,max:field.max,step:field.step});if(field.validate)input.addEventListener("input",()=>input.setCustomValidity(field.validate(input.value)?"":localText(field.validationMessage||"Invalid value")));form.append(h("label",{class:"field"},h("span",{text:field.label}),input,fieldHelp(field,input)));});const cancel=iconButton(cancelLabel||tr("action.cancel"),()=>dialog.close("cancel")),save=submit===null?null:iconButton(submit,()=>{},danger?"danger":"primary");if(save)save.type="submit";form.append(...[content].flat().filter(item=>item!=null),h("div",{class:"sheet-actions"},cancel,...(save?[save]:[])));const fixGuard=requiresFix&&save&&!(signal&&signal.aborted)?guardStaleSubmit(dialog,form,save,submitGuard):null;const abort=()=>dialog.close("cancel");form.addEventListener("submit",event=>{event.preventDefault();if(signal&&signal.aborted||!save||save.disabled)return;if(fixGuard&&!fixGuard())return;for(const field of fields){const input=form.elements[field.name];if(field.validate)input.setCustomValidity(field.validate(input.value)?"":localText(field.validationMessage||"Invalid value"));}if(!form.reportValidity())return;const values={};fields.forEach(field=>values[field.name]=form.elements[field.name].value.trim());dialog.returnValue="submit";dialog.close();Promise.resolve(dialog.sheetHistory).then(()=>resolve(values));});dialog.addEventListener("close",()=>{if(dialog.returnValue!=="submit")Promise.resolve(dialog.sheetHistory).then(()=>resolve(null));dialog.remove();if(signal)signal.removeEventListener("abort",abort);if(!(signal&&signal.aborted)&&opener&&opener.isConnected)opener.focus();});dialog.append(form);if(onCreate)onCreate(dialog,{form,cancel,save,heading,guard:fixGuard});if(signal&&signal.aborted){dialog.dispatchEvent(new Event("close"));return;}if(signal)signal.addEventListener("abort",abort,{once:true});overlay.append(dialog);dialog.showModal();const first=form.querySelector("input,select,textarea");if(first)first.focus();else (save||cancel).focus();});}
function sectionTarget(selector){const section=main.querySelector(selector);if(!section||!activeController)return null;return{section,signal:activeController.signal};}
async function refreshSection(target,fill){if(!target||target.signal.aborted||!target.section.isConnected)return;return fill(target.section,target.signal);}
const ui=(()=>{
let sequence=0;const reasonOwners=new WeakMap(),identities=new WeakMap(),key=node=>{if(!identities.has(node))identities.set(node,++sequence);return identities.get(node);},label=(name,fallback)=>trText("kit."+name,fallback,{});
const reasonVisible=target=>{if(target.hidden)return false;if(!target.isConnected)return true;if(!target.getClientRects().length||getComputedStyle(target).visibility!=="visible")return false;for(let node=target;node;node=node.parentElement)if(node.hidden||Number(getComputedStyle(node).opacity)===0)return false;return true;};
const invalid=code=>Object.assign(Error(tr("kit.invalid")),{code});
const signature=value=>JSON.stringify(value,(name,item)=>name==="signal"||/^on[A-Z]/.test(name)||name==="present"||name==="submitGuard"||typeof item==="function"||item instanceof AbortSignal?undefined:item instanceof Node?{$node:key(item)}:item&&!Array.isArray(item)&&typeof item==="object"?Object.fromEntries(Object.entries(item).sort(([a],[b])=>a.localeCompare(b))):item);
const put=(node,value)=>{const next=String(value??"");if(node.textContent!==next)node.textContent=next;},show=(node,value)=>{put(node,value);node.hidden=!value;},attr=(node,name,value)=>{if(value==null||value===false){if(node.hasAttribute(name))node.removeAttribute(name);}else if(node.getAttribute(name)!==String(value))node.setAttribute(name,String(value));};
const children=(node,items)=>{const list=[items].flat(Infinity).filter(item=>item!=null);if(list.length!==node.childNodes.length||list.some((item,i)=>item!==node.childNodes[i]))replace(node,...list);};
function component(node,initial,paint,view=model=>model){const owner=initial.signal;let model={},previous,revision=0,dead=false;node.kitModel=()=>model;node.kitAlive=()=>!dead&&!(owner&&owner.aborted);node.dispose=()=>{dead=true;};node.update=next=>{model=Object.assign({},model,typeof next==="string"?{state:next}:next);if(!node.kitAlive())return false;const nextSignature=signature([globalThis.RtkI18n&&RtkI18n.getLanguage(),view(model)]);if(previous===nextSignature)return false;paint(model);previous=nextSignature;node.dataset.signature=String(++revision);return true;};node.update(initial);return node;}
const own=(parent,...nodes)=>{for(const node of nodes){const alive=node.kitAlive;node.kitAlive=()=>parent.kitAlive()&&alive();}return parent;};
const activate=(node,event,name="onActivate")=>{const model=node.kitModel();if(node.kitAlive()&&!model.disabled&&model[name])return model[name](event);};
const paths={ok:"M5 12l4 4L19 6",fail:"M6 6l12 12M18 6L6 18",warn:"M12 3L22 21H2ZM12 9v5M12 17v1",off:"M12 2a10 10 0 1 0 .1 0",stale:"M12 2a10 10 0 1 0 .1 0M9 8a3 3 0 1 1 4 3v3M13 17v1",na:"M12 2a10 10 0 1 0 .1 0M7 12h10",busy:"M5 12h.1M12 12h.1M19 12h.1"};
function stateMark(state,options={}){const node=h("span",{class:"kit-mark","data-state-mark":""});return component(node,{state,...options},model=>{if(!paths[model.state]||![22,24,26].includes(model.size||24))throw invalid("state-mark");attr(node,"data-state",model.state);node.style.width=node.style.height=(model.size||24)+"px";const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("role","img");svg.setAttribute("aria-label",label("state."+model.state,model.state));svg.setAttribute("data-state-cue","");const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",paths[model.state]);if(model.state==="na"){path.setAttribute("fill","currentColor");const cut=document.createElementNS(svg.namespaceURI,"path");cut.setAttribute("d","M7 12h10");cut.setAttribute("class","kit-cut");svg.append(cut);}svg.prepend(path);children(node,svg);});}
function button(kind="secondary",options={}){const node=iconButton("",event=>{const result=activate(node,event);if(result&&typeof result.then==="function"){put(reason,label("state.busy","Working"));reason.hidden=false;busyMark.hidden=false;attr(node,"data-state","busy");attr(node,"aria-describedby",reason.id);}return result;},kind),title=h("span"),sub=h("small"),reason=h("small",{id:"kit-reason-"+(++sequence),class:"kit-reason"});const busyMark=stateMark("busy");const refresh=()=>{if(!node.kitAlive())return;const model=node.kitModel(),busy=node.classList.contains("busy"),external=model.disabled&&model.reasonNode,why=model.disabled?model.reason:busy?label("state.busy","Working"):"";if(model.reasonNode!=null){const target=model.reasonNode,owner=options.signal,bound=reasonOwners.get(target);if(!(target instanceof Element)||!target.id||!(owner instanceof AbortSignal)||model.signal!==owner||bound&&(bound.owner!==owner||bound.id!==target.id))throw invalid("external-reason-owner");if(external&&(!(target.isConnected?target.innerText:target.textContent).trim()||!reasonVisible(target)||node.isConnected&&node.ownerDocument.getElementById(target.id)!==target))throw invalid("external-reason-hidden");reasonOwners.set(target,{owner,id:target.id});}busyMark.toggleAttribute("hidden",!busy);attr(node,"data-state",busy?"busy":model.disabled?"disabled":"ready");if(model.disabled&&!why&&!external)throw invalid("disabled-action");const disabled=!!(model.disabled||busy);if(node.disabled!==disabled)node.disabled=disabled;put(reason,external?"":why);reason.toggleAttribute("hidden",!!external||!why);attr(node,"aria-describedby",external?external.id:why?reason.id:null);};component(node,{kind,...options},model=>{node.className="btn kit-button "+model.kind+(model.className?" "+model.className:"")+(node.classList.contains("busy")?" busy":"");attr(node,"data-size",model.size||48);if(model.content)children(node,[busyMark,model.content,reason]);else{children(node,[busyMark,title,sub,reason]);put(title,model.label);put(sub,model.subtitle);sub.hidden=!model.subtitle||!!model.disabled;}if(model.present)model.present(model,node);refresh();});const update=node.update;node.update=next=>{const changed=update(next);if(node.kitAlive()&&node.kitModel().reasonNode!=null)refresh();return changed;};node.kitRefresh=refresh;return node;}
const rovingKey=(event,length,index)=>{const step={ArrowLeft:-1,ArrowUp:-1,ArrowRight:1,ArrowDown:1}[event.key];return event.key==="Home"?0:event.key==="End"?length-1:step?(index+step+length)%length:null;},guardedChange=async(node,next,event,apply,current)=>{const hook=node.kitModel().beforeChange;if(hook&&node.kitPending)return false;const ticket=node.kitTicket=(node.kitTicket||0)+1;if(!hook){apply();return true;}node.kitPending=true;let approved=false;try{approved=await hook(next,event)===true;}catch(error){if(node.kitAlive())showError(error);}node.kitPending=false;if(!approved||ticket!==node.kitTicket||!node.kitAlive()||!current())return false;apply();return true;};
function badge(kind,text){const mark=h("span",{role:"img","data-state-cue":""}),body=h("span"),node=h("span",{class:"kit-badge"},mark,body);return component(node,{kind,text},m=>{if(!["neutral","warn","critical","info"].includes(m.kind))throw invalid("badge-kind");attr(node,"data-state",m.kind);put(mark,({neutral:"·",warn:"!",critical:"×",info:"i"})[m.kind]);attr(mark,"aria-label",m.kind==="warn"?label("state.warn","Warning"):m.kind==="info"?tr("shell.info"):label(m.kind,m.kind));put(body,m.text);});}
function card(options={}){const node=h("section",{class:"kit-card"});return component(node,options,m=>{attr(node,"data-list",m.list?"":null);if(m.content!==undefined)children(node,m.content);});}
function sectionLabel(value){const node=h("h2",{class:"kit-section-label"});return component(node,{text:value},m=>put(node,m.text));}
function metric(label,value,options={}){const live=!!options.live,title=h("span"),number=h("b",{class:"num"}),mark=stateMark("na"),note=h("small",{class:"kit-metric-note"}),box=h("div",{},mark,number),node=h("div",{class:"kit-metric"},title,box);return component(node,{label,value,...options},m=>{if(m.held){if(m.state!=="stale")throw invalid("held-state");if(!String(m.value??"").trim())throw invalid("held-value");if(!String(m.note??"").trim())throw invalid("held-note");if(!live)throw invalid("held-live");}put(title,m.label);put(number,m.value??"—");mark.hidden=!m.state;if(m.state)mark.update({state:m.state});attr(node,"data-held",m.held?"":null);put(note,m.note);children(node,live||m.note?[title,box,note]:[title,box]);});}
function heroTile(options={}){const mark=stateMark("na"),title=h("b"),detail=h("span"),node=h("section",{class:"kit-hero"},mark,h("div",{},title,detail));return component(node,{state:"neutral",...options},m=>{if(!["ok","critical","neutral","stale"].includes(m.state))throw invalid("hero-state");attr(node,"data-state",m.state);mark.update({state:({critical:"fail",neutral:"na"})[m.state]||m.state});put(title,m.title);put(detail,m.detail);});}
function listRow(options){const title=h("b"),sub=h("small"),mark=stateMark("na",{size:22}),value=h("b",{class:"num"}),flag=stateMark("na",{size:22}),word=h("span"),status=h("span",{class:"kit-row-status"},flag,word),decoration=h("span",{"aria-hidden":"true",textRaw:"›"}),body=h("span",{class:"kit-row-body"},title,sub),main=h(options.href?"a":"button",{class:options.menu?"kit-list-row kit-list-row-main":"kit-list-row",type:options.href?null:"button"},body),menu=options.menu?h("button",{type:"button",class:"kit-list-row-menu","aria-haspopup":"dialog",textRaw:"…"}):null,node=menu?h("div",{class:"kit-list-row","data-menu":""},main,menu):main,why=h("small",{id:"kit-row-reason-"+(++sequence),class:"kit-reason"});node.primary=main;node.menuButton=menu;main.addEventListener("click",event=>{if(!node.kitAlive()||node.kitModel().disabled){event.preventDefault();return;}return activate(node,event);});if(menu)menu.addEventListener("click",event=>{const m=node.kitModel();if(node.kitAlive()&&m.menu&&m.menu.onActivate)m.menu.onActivate(event);});return component(node,options,m=>{if(!!m.menu!==!!menu)throw invalid("list-menu-kind");if(m.status&&!m.status.text)throw invalid("list-status");put(title,m.title);show(sub,m.sub);decoration.hidden=m.chevron===false;attr(main,"href",m.href);attr(main,"aria-disabled",String(!!m.disabled));if(main.tagName==="BUTTON")main.disabled=!!m.disabled;if(m.disabled&&!m.reason)throw invalid("disabled-row");show(why,m.reason);attr(main,"aria-describedby",m.reason?why.id:null);if(m.mark)mark.update({state:m.mark});put(value,m.value);if(m.status){flag.update({state:m.status.kind});put(word,m.status.text);attr(status,"data-state",m.status.kind);}if(menu)attr(menu,"aria-label",m.menu.label||tr("kit.more"));children(body,[title,sub,m.badge]);children(main,[m.mark?mark:null,body,m.value!=null?value:null,m.status?status:null,decoration,why]);});}
function segmented(options){const node=h("div",{class:"kit-segmented",role:"radiogroup"}),rows=new Map();component(node,options,m=>{attr(node,"aria-label",m.label||label("options"));attr(node,"data-columns",m.columns===2?"2":null);const items=m.options.map(option=>{let item=rows.get(option.value);if(!item){const mark=stateMark("ok"),title=h("span"),count=h("span",{class:"kit-count"}),reason=h("small",{id:"kit-option-"+(++sequence)}),button=h("button",{type:"button",role:"radio"},mark,title,count,reason);button.addEventListener("click",event=>{if(!node.kitAlive()||button.disabled||node.kitModel().value===option.value)return;guardedChange(node,option.value,event,()=>{node.update({value:option.value});const current=node.kitModel();if(current.onChange)current.onChange(option.value,event);},()=>node.kitModel().options.some(o=>o.value===option.value&&!o.disabled));});mark.setAttribute("aria-hidden","true");item={button,mark,title,count,reason};rows.set(option.value,item);}const selected=option.value===m.value,tab=m.options.find(o=>o.value===m.value&&!o.disabled)||m.options.find(o=>!o.disabled);attr(item.button,"aria-checked",String(selected));attr(item.button,"lang",option.lang||null);item.button.tabIndex=tab&&tab.value===option.value?0:-1;item.button.disabled=!!option.disabled;if(option.disabled&&!option.reason)throw invalid("disabled-segment");put(item.title,option.label);show(item.count,option.count);show(item.reason,option.reason);attr(item.button,"aria-describedby",option.reason?item.reason.id:null);item.mark.style.visibility=selected?"visible":"hidden";return item.button;});children(node,items);});node.addEventListener("keydown",event=>{if(!node.kitAlive())return;const list=node.kitModel().options.filter(item=>!item.disabled),index=list.findIndex(item=>rows.get(item.value).button===document.activeElement),next=list.length?rovingKey(event,list.length,index):null;if(next==null)return;event.preventDefault();const target=rows.get(list[next].value).button;target.focus();target.click();});return node;}
function switchRow(options){const title=h("b"),sub=h("small"),word=h("span"),mark=stateMark("ok"),knob=h("span",{class:"kit-switch-knob","aria-hidden":"true"},mark),body=h("span",{},title,sub),node=button("secondary",{...options,className:"kit-switch",content:[body,word,knob],onActivate:event=>{const current=node.kitModel(),checked=!current.checked;node.update({checked});if(current.onChange)current.onChange(checked,event);},present:(m,target)=>{attr(target,"role","switch");attr(target,"aria-checked",String(!!m.checked));put(title,m.label);show(sub,m.sub);put(word,label(m.checked?"on":"state.off",m.checked?"On":"Off"));mark.style.visibility=m.checked?"visible":"hidden";}});return node;}
function field(options){const title=h("span"),changed=h("b"),note=h("small",{id:"kit-field-"+(++sequence)}),input=h(options.options?"select":options.multiline?"textarea":"input",{class:"kit-input"}),node=h("label",{class:"kit-field"},h("span",{},title,changed),input,note);let previousValue,previousReset;node.input=input;for(const event of ["input","change"])input.addEventListener(event,e=>activate(node,e,event==="input"?"onInput":"onChange"));return component(node,options,m=>{put(title,m.label);put(changed,m.changed?" · "+label("changed","changed"):"");if(m.secret&&m.stored&&String(m.value??""))throw invalid("stored-secret-value");if(input.tagName==="INPUT")input.type=m.secret?"password":m.type||"text";if(m.options){const existing=[...input.options];if(existing.length!==m.options.length||existing.some((o,i)=>o.value!==m.options[i].value||o.textContent!==m.options[i].label))replace(input,...m.options.map(o=>h("option",{value:o.value,textRaw:o.label})));}const value=String(m.value??"");if(value!==previousValue||m.reset!==previousReset){input.value=value;previousValue=value;previousReset=m.reset;}input.disabled=!!m.disabled;input.required=!!m.required;if(m.disabled&&!m.reason)throw invalid("disabled-field");const word=m.stored?label("stored","stored"):"",inside=Boolean(word&&m.secret),help=[inside?"":word,m.help,m.reason].filter(Boolean).join(" · ");put(note,help);note.hidden=!help;attr(input,"aria-describedby",help?note.id:null);for(const name of ["name","placeholder","min","max","step","inputMode","maxLength","pattern","autocomplete"])attr(input,name,name==="placeholder"&&inside?word:m[name]);});}
function callout(kind,content,options={}){const symbol=h("span",{role:"img","data-state-cue":""}),body=h("div"),action=button("secondary",{label:"",signal:options.signal,onActivate:event=>{const m=node.kitModel();if(node.kitAlive()&&m.action&&m.action.onActivate)return m.action.onActivate(event);}}),close=button("text",{label:tr("ui.why_close"),signal:options.signal,onActivate:event=>activate(node,event,"onDismiss")}),node=h("aside",{class:"kit-callout"},symbol,body,action,close);return own(component(node,{kind,content,...options},m=>{if(!["info","warn"].includes(m.kind))throw invalid("callout-kind");attr(node,"data-state",m.kind);put(symbol,m.kind==="warn"?"!":"i");attr(symbol,"aria-label",m.kind==="warn"?label("state.warn","Warning"):tr("shell.info"));children(body,typeof m.content==="string"?raw(m.content):m.content);action.hidden=!m.action;if(m.action)action.update({...m.action,onActivate:action.kitModel().onActivate,signal:m.signal});close.hidden=!m.onDismiss;close.update({label:tr("ui.why_close")});},m=>[m,!!m.onDismiss]),action,close);}
function actionBar(layout,...buttons){const node=h("div",{class:"kit-actions"});return component(node,{layout,buttons},m=>{if(!["1:1","1:2","56/1fr/56"].includes(m.layout))throw invalid("action-layout");attr(node,"data-layout",m.layout);for(const item of m.buttons)if(item.update)item.update({size:54});children(node,m.buttons);});}
function captureStrip(options){const mark=stateMark("ok"),title=h("b"),detail=h("span"),action=button("secondary",{label:"",signal:options.signal,onActivate:event=>{const m=node.kitModel();if(node.kitAlive()&&m.action&&m.action.onActivate)return m.action.onActivate(event);}}),node=h("section",{class:"kit-capture"},mark,h("div",{},title,detail),action);return own(component(node,options,m=>{attr(node,"data-state",m.state);mark.update({state:m.state});put(title,m.title);put(detail,m.detail);action.hidden=!m.action;if(m.action)action.update({...m.action,onActivate:action.kitModel().onActivate,signal:m.signal});}),action);}
function sheet(options){let dialog;const description=h("p"),consequences=h("ul"),reason=h("p",{id:"kit-sheet-reason-"+(++sequence),class:"kit-reason"}),content=h("div",{class:"kit-sheet-content"},description,consequences),result=modal({...options,description:null,content:[content,reason],cancelLabel:options.cancelLabel||(options.submit===null?tr("ui.why_close"):tr("action.cancel")),submitGuard:(live,form)=>{const m=dialog?dialog.kitModel():options;return m.disabled?{blocked:true,text:m.reason}:m.submitGuard?m.submitGuard(live,form):null;},onCreate:(node,refs)=>{dialog=node;refs.heading.id="kit-dialog-"+(++sequence);attr(node,"aria-labelledby",refs.heading.id);const guard=refs.form.querySelector(".fix-guard");if(guard)guard.id="kit-guard-"+(++sequence);component(node,{...options},m=>{node.className="action-sheet kit-sheet"+(m.className?" "+m.className:"")+(m.danger?" kit-destructive":"");attr(node,"data-history-reuse",m.historyReuse?"true":null);put(refs.heading,m.title);refs.form.querySelector(".sheet-grip").hidden=m.grip===false;put(description,m.description);description.hidden=!m.description;const entries=m.consequences||[];if(consequences.dataset.content!==JSON.stringify(entries)){replace(consequences,...entries.map(value=>h("li",{textRaw:value})));consequences.dataset.content=JSON.stringify(entries);}consequences.hidden=!entries.length;put(reason,m.reason);reason.hidden=!m.reason;put(refs.cancel,m.cancelLabel||(m.submit===null?tr("ui.why_close"):tr("action.cancel")));if(refs.save){put(refs.save,localText(m.confirmLabel||m.submit||"Save"));refs.save.classList.toggle("danger",!!m.danger);refs.save.classList.toggle("primary",!m.danger);if(m.disabled&&!m.reason)throw invalid("disabled-confirmation");const locked=refs.guard?!refs.guard():false;refs.save.disabled=!!(m.disabled||locked);attr(refs.save,"aria-describedby",[m.reason?reason.id:"",guard?guard.id:""].filter(Boolean).join(" ")||null);}if(m.content!==undefined)children(content,[description,consequences,m.content]);const actions=refs.form.querySelector(".sheet-actions");if(!refs.save)actions.classList.add("single");children(actions,[refs.cancel,refs.save,...(m.actions||[])]);});const dispose=node.dispose;node.dispose=()=>{dispose();if(node.open)node.close("cancel");};if(options.onCreate&&node.kitAlive())options.onCreate(node,refs);}});dialog.result=result;return dialog;}
function confirm(options){const dialog=sheet({...options,submit:options.confirmLabel});dialog.result=dialog.result.then(value=>value!==null);return dialog;}
function stepList(steps){const list=h("ol"),live=h("span",{class:"visually-hidden","aria-live":"polite"}),node=h("div",{class:"kit-steps"},list,live),rows=new Map();let active;return component(node,{steps},m=>{const cause=m.steps.findIndex(step=>step.state==="fail"),nextActive=m.activeId===undefined?m.steps.find(step=>step.state==="active"):m.steps.find((step,index)=>(step.id??index)===m.activeId);children(list,m.steps.map((step,index)=>{const id=step.id??index;let row=rows.get(id);if(!row){row={node:h("li"),mark:stateMark("off"),title:h("b"),detail:h("span"),cause:h("small")};row.node.append(row.mark,h("div",{},row.title,row.detail,row.cause));rows.set(id,row);}attr(row.node,"data-state",step.state);attr(row.node,"aria-current",step===nextActive?"step":null);row.mark.update({state:step.markState||({done:"ok",active:"busy",pending:"off",fail:"fail"})[step.state]});put(row.title,step.title);put(row.detail,step.detail);put(row.cause,index===cause?label("cause"):"");row.cause.hidden=index!==cause;return row.node;}));const id=nextActive&&(nextActive.id??m.steps.indexOf(nextActive));if(id!==active){active=id;put(live,nextActive?nextActive.title:"");}});}
function progress(options){const title=h("span"),value=h("b"),fill=h("span",{class:"kit-progress-value"}),bar=h("div",{class:"kit-progress-track",role:"progressbar","aria-valuemin":"0","aria-valuemax":"100"},fill),node=h("div",{class:"kit-progress"},h("div",{},title,value),bar);return component(node,options,m=>{const number=Math.max(0,Math.min(100,m.value||0)),shown=m.indeterminate?label("state.busy","Working"):Math.round(number)+" %";put(title,m.label);put(value,shown);attr(bar,"aria-label",m.label);attr(bar,"aria-valuenow",m.indeterminate?null:number);attr(bar,"aria-valuetext",shown);attr(node,"data-indeterminate",m.indeterminate?"true":null);fill.style.width=(m.indeterminate?100:number)+"%";attr(node,"data-variant",m.variant||"default");});}
function sampleStrip(samples){const node=h("ol",{class:"kit-samples"}),rows=new Map();return component(node,{samples},m=>children(node,m.samples.map((sample,index)=>{const id=sample.id??index;let row=rows.get(id);if(!row){row={node:h("li"),mark:stateMark("off"),number:h("b"),value:h("span"),status:h("span")};row.node.append(row.mark,row.number,row.value,row.status);rows.set(id,row);}attr(row.node,"data-state",sample.state);row.mark.update({state:sample.state});put(row.number,sample.number??index+1);put(row.value,sample.value);put(row.status,sample.status||label("state."+sample.state,sample.state));return row.node;})));}
function tabs(options){const node=h("div",{class:"kit-tabs",role:"tablist"}),rows=new Map();component(node,options,m=>{if(!m.label)throw invalid("tabs-label");const ids=m.items.map(item=>item.id);if(new Set(ids).size!==ids.length)throw invalid("tabs-id");if(!ids.includes(m.value))throw invalid("tabs-value");attr(node,"aria-label",m.label);children(node,m.items.map(item=>{let row=rows.get(item.id);if(!row){const title=h("span"),count=h("span",{class:"kit-count"}),mark=stateMark("na",{size:22}),tab=h(item.href?"a":"button",{class:"kit-tab",role:"tab",id:"kit-tab-"+(++sequence),type:item.href?null:"button"},title,count,mark);row={tab,title,count,mark};tab.addEventListener("click",event=>{event.preventDefault();if(!node.kitAlive()||node.kitModel().value===item.id)return;guardedChange(node,item.id,event,()=>{node.update({value:item.id});const live=node.kitModel();if(live.onChange)live.onChange(item.id,event);if(row.item.href)location.replace(row.item.href);},()=>node.kitModel().items.some(x=>x.id===item.id&&!x.disabled));});if(item.href)tab.addEventListener("keydown",event=>{if(event.key===" "){event.preventDefault();tab.click();}});rows.set(item.id,row);}row.item=item;attr(row.tab,"href",item.href);const selected=item.id===m.value,panel=item.panel;put(row.title,item.label);show(row.count,item.count);row.mark.hidden=!item.mark;if(item.mark)row.mark.update({state:item.mark});attr(row.tab,"aria-selected",String(selected));attr(row.tab,"tabindex",selected?"0":"-1");if(panel){if(!panel.id)panel.id="kit-panel-"+(++sequence);attr(row.tab,"aria-controls",panel.id);attr(panel,"role","tabpanel");attr(panel,"aria-labelledby",row.tab.id);if(!panel.hasAttribute("tabindex"))attr(panel,"tabindex","0");if(panel.hidden===selected)panel.hidden=!selected;}else attr(row.tab,"aria-controls",null);return row.tab;}));});node.addEventListener("keydown",event=>{if(!node.kitAlive())return;const list=[...node.children],next=rovingKey(event,list.length,list.indexOf(document.activeElement));if(next==null)return;event.preventDefault();list[next].focus();});node.tabFor=id=>rows.get(id).tab;return node;}
function disclosure(options){const mark=stateMark("na",{size:22}),title=h("b"),sub=h("small"),slot=h("span"),summary=h("summary",{},mark,h("span",{},title,sub),slot,h("span",{class:"kit-chevron","aria-hidden":"true",textRaw:"›"})),body=h("div",{class:"kit-disclosure-body"}),node=h("details",{class:"kit-disclosure"},summary,body);node.summary=summary;node.body=body;let told=!!options.open;node.addEventListener("toggle",()=>{if(!node.kitAlive()||node.open===told)return;told=node.open;node.update({open:told});const live=node.kitModel();if(live.onToggle)live.onToggle(told);});const made=component(node,options,m=>{if(!m.title)throw invalid("disclosure-title");put(title,m.title);show(sub,m.sub);mark.hidden=!m.mark;if(m.mark)mark.update({state:m.mark});children(slot,m.badge);slot.hidden=!m.badge;if(node.open!==!!m.open)node.open=!!m.open;children(body,m.content);}),base=node.update;node.update=next=>base("open" in next?(told=!!next.open,next):{...next,open:node.open});return made;}
function jumpBar(options){const node=h("nav",{class:"kit-jump"}),rows=new Map(),root=document.documentElement,style=getComputedStyle(node);let timer,frame;const line=()=>style.flexDirection==="row"?(parseFloat(style.top)||0)+node.offsetHeight+8:parseFloat(getComputedStyle(root).scrollPaddingTop)||0,sync=()=>{frame=0;if(timer||!node.kitAlive()||!node.isConnected)return;const m=node.kitModel(),top=line()+2,last=root.scrollHeight>innerHeight+2&&innerHeight+scrollY>=root.scrollHeight-2;let id=m.items[0].id;for(const item of m.items)if(last||item.target.getBoundingClientRect().top<=top)id=item.id;if(id!==m.value){node.update({value:id});if(m.onCurrent)m.onCurrent(id);}},plan=()=>{frame=frame||requestAnimationFrame(sync);},off=()=>{removeEventListener("scroll",plan);removeEventListener("resize",plan);clearTimeout(timer);cancelAnimationFrame(frame);options.signal&&options.signal.removeEventListener("abort",off);};component(node,options,m=>{attr(node,"aria-label",m.label);children(node,m.items.map(item=>{if(!(item.target instanceof Element))throw invalid("jump-target");let row=rows.get(item.id);if(!row){row=h("button",{type:"button","data-jump":item.id});row.addEventListener("click",event=>{if(!node.kitAlive())return;const target=row.target,live=node.kitModel();node.update({value:item.id});clearTimeout(timer);timer=setTimeout(()=>{timer=0;plan();},750);scrollTo({top:target.getBoundingClientRect().top+scrollY-line(),behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth"});if(!target.hasAttribute("tabindex"))target.tabIndex=-1;target.focus({preventScroll:true});if(live.onJump)live.onJump(item.id,event);});rows.set(item.id,row);}row.target=item.target;put(row,item.label);attr(row,"data-label",item.label);attr(row,"aria-current",item.id===m.value?"location":null);return row;}));});if(node.kitAlive()){addEventListener("scroll",plan,{passive:true});addEventListener("resize",plan);if(options.signal)options.signal.addEventListener("abort",off,{once:true});}const dispose=node.dispose;node.dispose=()=>{dispose();off();};return node;}
function dropZone(options){const id=++sequence,title=h("b"),hint=h("small",{id:"kit-drop-hint-"+id}),target=h("button",{type:"button",class:"kit-drop-target"},h("span",{"aria-hidden":"true",textRaw:"+"}),title,hint),input=h("input",{type:"file",hidden:true}),mark=stateMark("na",{size:22}),name=h("span",{"data-locale-exempt":"true"}),detail=h("span"),result=h("p",{class:"kit-drop-result",id:"kit-drop-result-"+id,role:"status"},mark,name,detail),why=h("small",{id:"kit-drop-reason-"+id,class:"kit-reason"}),node=h("div",{class:"kit-drop"},target,input,result,why),take=async(file,event)=>{const m=node.kitModel();if(file&&node.kitAlive()&&!m.disabled&&m.onFile)try{await m.onFile(file,event);}catch(error){if(node.kitAlive())node.update({file:{name:file.name,detail:rejectionInfo(error).text,state:"fail"}});}};node.input=input;target.addEventListener("click",()=>{if(node.kitAlive()&&!node.kitModel().disabled)input.click();});input.addEventListener("change",event=>{const file=input.files[0];input.value="";take(file,event);});node.addEventListener("dragover",event=>{event.preventDefault();if(!node.kitModel().disabled)attr(node,"data-drag","");});node.addEventListener("dragleave",()=>attr(node,"data-drag",null));node.addEventListener("drop",event=>{event.preventDefault();attr(node,"data-drag",null);take(event.dataTransfer.files[0],event);});return component(node,options,m=>{if(m.disabled&&!m.reason)throw invalid("disabled-drop");if(m.file&&!m.file.detail)throw invalid("drop-file");put(title,m.label);show(hint,m.hint);attr(input,"accept",m.accept);target.disabled=!!m.disabled;mark.hidden=!m.file;if(m.file)mark.update({state:m.file.state});put(name,m.file&&m.file.name);put(detail,m.file&&m.file.detail);put(why,m.disabled?m.reason:"");why.hidden=!m.disabled;attr(target,"aria-describedby",[m.hint&&hint.id,result.id,m.disabled&&why.id].filter(Boolean).join(" "));});}
return {stateMark,button,badge,card,sectionLabel,metric,heroTile,listRow,segmented,switchRow,field,callout,actionBar,captureStrip,sheet,confirm,stepList,progress,sampleStrip,tabs,disclosure,jumpBar,dropZone};
})();
let refreshFrameNotice=null;
function applyTrackingMutation(result){const delta=result&&result.tracking_live;if(!delta)return result;invalidateLive();delete result.tracking_live;const live=Object.assign({},store.state.live||{},delta);store.set({live});updateGlobalStatus(live);if(refreshFrameNotice)refreshFrameNotice(live);if(currentRoute().path===MEASURE_ROUTE&&statusRefs)updateStatus(live);return result;}
async function trackingAction(action,values,timeout,signal){if(reactivationRun&&action!=="reactivate_archive")throw new Error(tr("ui.reactivation_busy"));if(timeout===undefined&&action==="reactivate_archive")timeout=null;if(timeout===undefined&&["archive_project","verify_archive","delete_archive","compact","restore"].includes(action))timeout=300000;const payload=Object.assign({action},values||{}),result=timeout===undefined?await api.post("/api/tracking",payload,{signal}):await(await api.write("/api/tracking","POST",payload,"application/json",timeout,signal)).json();if(signal&&signal.aborted&&result)delete result.tracking_live;return applyTrackingMutation(result);}
let reactivationRun=null,reactivationArchiveId=null;
function reactivationProgressText(progress,started){const phase=progress&&progress.state||"verifying",labels={verifying:tr("ui.reactivation_verifying"),writing:tr("ui.reactivation_writing"),committing:tr("ui.reactivation_committing"),cleanup:tr("ui.reactivation_cleanup")},count=progress&&progress.total?` · ${progress.processed||0}/${progress.total}`:"";return `${labels[phase]||tr("ui.reactivation_running")}${count} · ${formatClock(Math.floor((Date.now()-started)/1000))}`;}
async function monitorReactivation(item,signal){
let settled=false,result=null,failure=null,quiet=0,still=0,seen="";const started=Date.now(),requestId=newRequestId(),progressUrl="/api/tracking?view=progress";
const answered=()=>{if(failure&&(failure.status||failure.notEmitted))throw failure;return settled&&!failure;};
showFeedback({key:"maintenance",kind:"running",text:reactivationProgressText(null,started)});
const [baseline]=await Promise.all([api.json(progressUrl,{timeout:2500,signal}),api.csrf()]).catch(error=>{throw Object.assign(error,{notEmitted:true});}),bootId=baseline.storage_boot_id;
api.write("/api/tracking","POST",{action:"reactivate_archive",archive_id:item.id,request_id:requestId},"application/json",null,signal).then(response=>response.json()).then(value=>{result=value;settled=true;},error=>{failure=error;settled=true;});
for(;;){
if(answered())return applyTrackingMutation(result);
let own=false,restarted=false;
try{
const snapshot=await api.json(progressUrl,{timeout:2500}),progress=snapshot.storage_operation||{};own=progress.operation==="reactivate_archive"&&progress.request_id===requestId;restarted=Boolean(bootId)&&snapshot.storage_boot_id!==bootId;
if(own&&["complete","cleanup_pending"].includes(progress.state)&&progress.result)return progress.result;
if(own&&progress.state==="failed")throw Object.assign(new Error(progress.error||tr("ui.reactivation_retry")),{reactivationFailed:true});
if(own){const stamp=progress.state+progress.processed;if(stamp!==seen){seen=stamp;still=0;}quiet=0;showFeedback({key:"maintenance",kind:"running",text:reactivationProgressText(progress,started)});}
}catch(error){if(error.reactivationFailed)throw error;showFeedback({key:"maintenance",kind:"running",text:tr("ui.reactivation_reconnecting")});}
if(answered())return applyTrackingMutation(result);
if(restarted||(own?++still>=800:++quiet>=24))throw Object.assign(new Error(tr("projects.storage_unknown")),{reactivationUnknown:true});
await new Promise(resolve=>setTimeout(resolve,750));
}
}
function runReactivation(item,signal){if(reactivationRun){if(item.id===reactivationArchiveId)return reactivationRun;throw new Error(tr("ui.reactivation_busy"));}reactivationArchiveId=item.id;reactivationRun=monitorReactivation(item,signal).finally(()=>{reactivationRun=null;reactivationArchiveId=null;});return reactivationRun;}
let measurementRequestActive=false;
const measuringText=(key,values={})=>trText("measuring."+key,"—",values);
const measuringNumber=value=>typeof value==="number"&&Number.isFinite(value)&&value>=0?value:null;
const measuringCount=value=>Number.isSafeInteger(value)&&value>=0?value:null;
function measurementTimeText(progress){const p=progress||{},elapsed=measuringNumber(p.elapsed_sec),limit=measuringNumber(p.limit_sec),base=measuringText("elapsed",{time:elapsed===null?"—":formatClock(elapsed)});return p.mode==="fixed"&&measuringCount(p.total)>1&&limit!==null&&limit>0?base+" · "+measuringText("remaining",{remaining:elapsed===null?"—":Math.ceil(Math.max(0,limit-elapsed)),limit:fmt(limit,limit%1?1:0)}):base;}
function measurementRows(progress,limits){
const p=progress||{},count=measuringCount(p.collected),total=measuringCount(p.total),window=measuringCount((limits||{}).quality_window_samples),input=Array.isArray(p.samples)&&p.samples.length<=30?p.samples:[],shape=!input.length?"empty":input.every(Array.isArray)?"compact":input.every(row=>row&&typeof row==="object"&&!Array.isArray(row))?"full":"unknown",rows=[];
input.forEach((row,index)=>{const compact=shape==="compact",valid=compact?row.length===4&&row[2]===1&&row[3]===0:shape==="full",qual=valid?(compact?row[1]:row.qual):null,known=[0,1,2,4,5].includes(qual),number=count===null?null:Math.max(1,count-input.length+index+1),h=valid&&!compact?measuringNumber(row.h_sigma_m):null,v=valid&&!compact?measuringNumber(row.v_sigma_m):null;
rows.push({id:"sample-"+index,number:number??"—",state:valid&&known?qual===4?"ok":qual===0?"fail":"warn":"na",value:measuringText("sample",{h:h===null?"—":fmt(h,3),v:v===null?"—":fmt(v,3)}),status:known?fixLabel({qual}):"—"});});
const open=p.mode==="fixed"?total:p.mode==="quality"?window:null,occupied=Math.max(count??0,rows.length);if(open!==null&&open<=30&&count!==null){for(let number=occupied+1;number<=open&&rows.length<30;number++)rows.push({id:"sample-"+rows.length,number,state:p.active&&number===occupied+1?"busy":"na",value:measuringText("sample",{h:"—",v:"—"}),status:p.active&&number===occupied+1?measuringText(p.phase==="waiting_fix"?"waiting":"running"):"—"});}
return{rows,shape,count,total,window:window&&window<=30?window:null};
}
function measurementOwnRefusal(error,requestId){const p=error&&error.measurement_refusal;if(!p||error.status!==400||error.code!=="invalid_tracking_request"||Array.isArray(p)||typeof requestId!=="string"||!requestId||p.request_id!==requestId||p.cause!=="timeout"||measuringCount(p.limit_sec)===null||p.limit_sec<15||p.limit_sec>120||measuringCount(p.collected)===null||measuringCount(p.total)===null||p.total<2||p.total>30||p.collected>=p.total||!Array.isArray(p.last_rejected_reasons)||p.last_rejected_reasons.length>13||p.last_rejected_reasons.some(code=>typeof code!=="string"||!code||code.length>64))return null;return{title:measuringText("own_timeout",{limit:fmt(p.limit_sec,0),count:p.collected,total:p.total}),detail:measuringText("own_last_reject",{reason:measurementReasonLabels(p.last_rejected_reasons).join(" · ")||measuringText("unknown_reason")})};}
function measurementReason(error){const e=error||{},reasons=measurementReasonLabels(Array.isArray(e.reasons)?e.reasons:[]);if(/^Not enough valid GNSS samples were received(?:[:.])/.test(e.message||""))return{title:measuringText("timeout"),detail:reasons.join(" · ")||measuringText("not_enough")};if(/^GNSS position is stale \(no GGA for \d+ s\)\./.test(e.message||""))return{title:fieldError(e),detail:""};if(e.code==="storage_reserve")return{title:localText("Device storage reserve reached"),detail:measuringText("storage")};const limit=/^(Tracking point|Line) limit reached\.$/.exec(typeof e.message==="string"?e.message:"");if(limit)return{title:measuringText(limit[1]==="Line"?"line_limit":"point_limit"),detail:measuringText("manage")};return{title:measuringText("refused"),detail:reasons.join(" · ")||measuringText("unknown_reason")};}
function measurementReasonLabels(codes){return codes.map(code=>{const key="quality."+code,value=RtkI18n.t(key);return value===key?measuringText("unknown_reason"):value;});}
function measurementLastReject(progress){const p=progress||{};if(Array.isArray(p.last_rejected_reasons))return measurementReasonLabels(p.last_rejected_reasons.filter(code=>typeof code==="string")).join(" · ")||"—";const code=p.last_reject_reason;return code===0?"—":Number.isInteger(code)&&code>0&&code<=LIVE_WIRE_REASONS.length?measurementReasonLabels([LIVE_WIRE_REASONS[code-1]])[0]:measuringText("unknown_reason");}
function measurementProgressView({signal,compact=false,cancel}){
const node=ui.card(),source=h("small",{class:"measuring-source",textRaw:measuringText("device")}),counter=ui.metric("", "—"),hint=h("p",{class:"measuring-hint",textRaw:measuringText("hint")}),phase=h("p",{class:"measurement-state"}),time=h("p",{class:"measuring-time"}),progress=ui.progress({label:measuringText("progress"),indeterminate:true}),rules=h("p",{class:"measuring-rules"}),cause=h("p",{class:"measurement-cause",hidden:true}),samples=ui.sampleStrip([]),means=h("div",{class:"measurement-means"},ui.metric(localText("Horizontal mean"),"—"),ui.metric(localText("Vertical mean"),"—"),ui.metric(localText("Elevation mean"),"—")),notice=h("p",{class:"measuring-note",hidden:true}),rejected=h("p",{class:"measuring-rejected"}),lastReject=h("p",{class:"measuring-last-reject"}),waiting=h("p",{class:"measuring-waiting",hidden:true}),failure=h("div",{class:"measuring-failure",hidden:true},ui.stateMark("fail"),h("div",{},h("b"),h("p")));
node.classList.add("measuring-view");node.classList.toggle("measuring-compact",compact);if(compact){phase.classList.add("resume-summary");notice.classList.add("resume-hint");}samples.classList.add("measuring-samples");node.append(source,counter,hint,phase,time,progress,rules,cause,rejected,waiting,lastReject,means,samples,notice,failure);if(compact)node.append(cancel);
const put=(target,value)=>{const text=String(value??"");if(target.textContent!==text)target.textContent=text;};let dead=false,ended=false;
const update=(live,options={})=>{if(dead||signal.aborted||ended)return;const l=live||{},p=l.measurement_progress||{},limits=(l.current_quality||{}).limits||{},model=measurementRows(p,limits),count=model.count===null?"—":model.count,total=model.total===null?"—":model.total;
node.classList.toggle("measuring-quality",p.mode==="quality");counter.update({label:measuringText(p.mode==="quality"?"quality_label":"count_label"),value:p.mode==="quality"?measuringText("quality_count",{count,window:model.window??"—"}):count+" / "+total});put(phase,(p.phase!=="waiting_fix"||limits.fix_quality||limits.required_fix?measurementPhaseText(p.phase,limits):null)||measuringText("phase_"+p.phase));if(phase.textContent==="—")put(phase,measuringText("starting"));put(time,measurementTimeText(p));progress.update({label:measuringText("progress"),indeterminate:p.mode!=="fixed"||model.count===null||!model.total,value:model.total?Math.min(100,100*model.count/model.total):0});
const fix=typeof(limits.fix_quality||limits.required_fix)==="string"?String(limits.fix_quality||limits.required_fix).replaceAll("_"," "):"—",spread=measuringNumber(limits.max_horizontal_spread_m);put(rules,measuringText("rules",{fix,spread:spread===null?"—":fmt(spread,3)}));const currentCause=correctionsCause(l);put(cause,currentCause?currentCause.text:"");cause.toggleAttribute("hidden",!currentCause);samples.update({samples:model.rows});put(rejected,(measuringCount(p.rejected_samples)??"—")+" "+localText("discarded"));put(lastReject,measuringText("last_reject",{reason:measurementLastReject(p)}));const reasons=measurementReasonLabels(Array.isArray(p.waiting_reasons)?p.waiting_reasons.filter(code=>typeof code==="string"):[]);put(waiting,reasons.join(" · "));waiting.toggleAttribute("hidden",!waiting.textContent);
[p.mean_h_sigma_m,p.mean_v_sigma_m,p.mean_alt_m].forEach((value,index)=>means.children[index].update({value:typeof value!=="number"||!Number.isFinite(value)||index<2&&value<0?"—":fmt(value,3)+" m"}));put(notice,options.hint||options.stale?options.hint||measuringText("unavailable"):"");notice.toggleAttribute("hidden",!notice.textContent);
};
return{node,update,pending(value){if(!dead){put(phase,value?localText("Cancelling measurement …"):measuringText("cancel_sent"));}},fail(error,requestId){if(dead)return;ended=true;put(source,measuringText("last_report"));const reason=measurementOwnRefusal(error,requestId)||measurementReason(error);put(failure.querySelector("b"),reason.title);put(failure.querySelector("p"),reason.detail);failure.hidden=false;node.prepend(failure);cancel.update({disabled:true,reason:measuringText("ended")});},dispose(){if(dead)return;dead=true;for(const child of [node,counter,progress,samples,...means.children,cancel])child.dispose?.();}};
}
async function measuredAction(action,values,fence){
const samples=measurementSamples(store.state.live),qualityMode=samples==="quality",controller=activeController,signal=controller.signal,origin=captureRun,project=((store.state.live||{}).active_project||{}).id,boot=((store.state.live||{}).system||{}).boot_id,path=currentRoute().path;let stopped=false,read=null,timer=0,serial=0,terminal=false,view,dialog,lastReport={};
const context=()=>!leavingDocument&&!signal.aborted&&activeController===controller&&currentRoute().path===path&&((store.state.live||{}).active_project||{}).id===project&&((store.state.live||{}).system||{}).boot_id===boot&&!restartHoldActive(),owned=()=>context()&&captureRun===origin&&origin&&origin.requestId===values.request_id,available=()=>owned()&&!document.hidden&&navigator.onLine!==false&&dialog.open;
const cancel=ui.button("secondary",{label:localText("Cancel measurement"),signal,onActivate:async event=>{if(!available()||stopped)return;event.currentTarget.disabled=true;view.pending(true);try{await trackingAction("cancel_measurement");}catch(_){}finally{if(!stopped&&dialog.open&&context())view.pending(false);}}});cancel.setAttribute("data-measurement-cancel","");
view=measurementProgressView({signal,cancel});const title=action==="add_asset"?tr("measure.point"):action==="add_vertex"?measuringText("line_point"):localText("Start line"),requested=measuringText("requested",{project:((store.state.live||{}).active_project||{}).name||"—"})+(action==="add_asset"&&values.name?" · "+values.name:"");
dialog=ui.sheet({className:"measurement-sheet measuring-sheet",title,description:requested,submit:null,signal,content:view.node,actions:[cancel]});
const stop=()=>{stopped=true;++serial;clearTimeout(timer);timer=0;read?.abort();read=null;};
const close=()=>{stop();signal.removeEventListener("abort",stop);view.dispose();unsubscribe();document.removeEventListener("visibilitychange",resume);removeEventListener("offline",resume);removeEventListener("online",resume);};
const update=async()=>{if(stopped||read||!available())return;const turn=++serial,request=read=new AbortController();try{const snapshot=await api.json("/api/tracking?view=progress",{timeout:2500,signal:request.signal});if(turn===serial&&!stopped&&available()){lastReport=snapshot;view.update(snapshot);}}catch(error){if(error.name!=="AbortError"&&turn===serial&&!stopped&&available())view.update(lastReport, {stale:true});}finally{if(read===request)read=null;if(!stopped&&available())timer=setTimeout(update,650);}};
const resume=()=>{clearTimeout(timer);timer=0;if(!available()){++serial;read?.abort();}else if(!read)update();};
const unsubscribe=store.subscribe(()=>{if(!context()){stop();dialog.close();}});
dialog.addEventListener("close",close,{once:true});document.addEventListener("visibilitychange",resume);addEventListener("offline",resume);addEventListener("online",resume);signal.addEventListener("abort",stop,{once:true});measurementRequestActive=true;update();
try{const result=await trackingAction(action,Object.assign({},values,{samples}),qualityMode?null:125000,fence);return result;}catch(error){if(measurementCancelled(error))return null;terminal=context()&&dialog.open&&captureFailure(error)==="refused"&&error.message!=="Session expired"&&error.status!==401;if(terminal){const focused=dialog.contains(document.activeElement),cancelFocused=document.activeElement===cancel;view.fail(error,owned()?values.request_id:null);if(focused){dialog.querySelector(".kit-sheet-content").scrollTop=0;if(cancelFocused)dialog.querySelector(".sheet-actions button").focus({preventScroll:true});}}throw error;}finally{measurementRequestActive=false;stop();if(!terminal){dialog.close();dialog.remove();await dialog.sheetHistory;}}
}

class CapacityEstimate {
constructor(){this.reset();}
reset(){this.samples=[];this.lineId=null;this.lastChange=0;this.used=null;this.limit=null;}
observe(live,now=Date.now()){
const line=live.active_line,capacity=live.capacity;
if(!capacity||!line||line.state!=="recording"||!(line.auto_distance_m>0)||capacity.writable===false||
(live.tracking_startup&&live.tracking_startup.state!=="ready")) {this.reset();return;}
const count=Number(line.vertex_count),last=this.samples[this.samples.length-1];
if(!Number.isFinite(count)){this.reset();return;}
if(this.lineId!==line.id||this.limit!==capacity.limit||capacity.used<this.used||
(last&&(count<last.count||now<last.at||now-last.at>15000||now-this.lastChange>15000)))this.reset();
const previous=this.samples[this.samples.length-1];
if(!previous||count>previous.count)this.lastChange=now;
this.lineId=line.id;this.used=capacity.used;this.limit=capacity.limit;
if(!previous||now>previous.at)this.samples.push({at:now,count});
while(this.samples.length>1&&this.samples[0].at<now-120000)this.samples.shift();
}
seconds(remaining,now=Date.now()){
const first=this.samples[0],last=this.samples[this.samples.length-1];
if(!first||!last||now-this.lastChange>15000||now-last.at>15000||
last.at-first.at<60000||last.count-first.count<10||remaining<=0)return null;
return remaining*(last.at-first.at)/(last.count-first.count)/1000;
}
}
const capacityEstimate=new CapacityEstimate();
let capacityWarningLevel=0;
const capacityNumber=value=>Number(value).toLocaleString(globalThis.RtkI18n&&RtkI18n.locale?RtkI18n.locale():globalThis.RtkI18n&&RtkI18n.getLanguage()==="de"?"de-DE":"en-US");
function capacityText(message,values={}){return localText(message).replace(/\{(\w+)\}/g,(_,key)=>values[key]??"");}
function capacityLevel(capacity){
if(!capacity||!Number.isFinite(capacity.used)||!(capacity.limit>0))return -1;
const ratio=capacity.used/capacity.limit;
return ratio>=1?4:ratio>=.98?3:ratio>=.9?2:ratio>=.8?1:0;
}
function capacityMessage(capacity){
const level=capacityLevel(capacity),remaining=Math.max(0,capacity.limit-capacity.used);
return level===4?localText("Point limit reached"):level===3?
capacityText("Only {count} points available",{count:capacityNumber(remaining)}):
level===2?localText("Archive a project soon"):level===1?localText("Recording capacity is running low"):"";
}
function observeCapacity(live){
capacityEstimate.observe(live);
if(live.tracking_startup&&live.tracking_startup.state!=="ready")return;
const level=capacityLevel(live.capacity);
if(level<0)return;
if(level>capacityWarningLevel){
showFeedback({key:"capacity",kind:level>=3?"critical":"warn",text:capacityMessage(live.capacity),
actions:[{label:localText("Manage projects"),run:()=>{dismissFeedback("capacity");return chooseCapacityProject();}}],
ttl:level>=3?null:FEEDBACK_NOTICE_MS,quietOnMeasure:level<3});
}else if(level<capacityWarningLevel)dismissFeedback("capacity");
capacityWarningLevel=level;
}
function capacityRow(){
return h("div",{class:"capacity-row","data-field-capacity":""},
h("h2",{text:"Recording capacity"}),h("b",{class:"capacity-count",text:"—"}),
h("progress",{class:"capacity-meter",max:1,value:0,"aria-label":localText("Point limit usage")}),
h("strong",{class:"capacity-remaining",text:"—"}),
h("small",{class:"capacity-estimate",text:"Remaining time cannot currently be estimated"}),
h("p",{class:"capacity-message",role:"status"}),
iconButton("Manage projects",chooseCapacityProject,"secondary"),h("a",{href:"/#projects",textRaw:tr("field.cap_export")}));
}
function updateCapacityPanel(live){
const panel=statusRefs&&statusRefs.capacity;if(!panel)return;
const capacity=live.capacity||{},level=capacityLevel(capacity),line=live.active_line,
unavailable=level<0||connectionState.state==="error"||Boolean(live.tracking_startup&&live.tracking_startup.state!=="ready"),
remaining=unavailable?null:Math.max(0,capacity.limit-capacity.used),full=!unavailable&&level===4,
storageLow=!unavailable&&storageBlocked(live);
panel.className="capacity-row"+(!unavailable&&level>=3?" critical":!unavailable&&level>0?" warn":"");
panel.querySelector(".capacity-count").textContent=unavailable?"—":
`${capacityNumber(capacity.used)} / ${capacityNumber(capacity.limit)} ${localText("points")} · ${Math.floor(capacity.used*100/capacity.limit)} %`;
const meter=panel.querySelector("progress");meter.hidden=unavailable;meter.max=capacity.limit||1;meter.value=capacity.used||0;
panel.querySelector(".capacity-remaining").textContent=unavailable?localText("Recording capacity unavailable"):
capacityText("{count} points available",{count:capacityNumber(remaining)});
const seconds=unavailable||storageLow?null:capacityEstimate.seconds(remaining);
panel.querySelector(".capacity-estimate").textContent=seconds===null?localText("Remaining time cannot currently be estimated"):
capacityText("About {minutes} min until the point limit at the current recording rate",{minutes:capacityNumber(Math.max(1,Math.round(seconds/60)))});
panel.querySelector(".capacity-estimate").hidden=full||!line;
const message=panel.querySelector(".capacity-message");
const messageText=unavailable?"":full?localText(line?"Your recorded points are saved. Archive another project to continue this line.":"Archive a project before recording more points."):
storageLow?localText("Device storage reserve reached. Export and manage stored data before continuing."):
line&&line.state==="paused"&&line.pause_reason==="capacity_limit"?localText("Capacity is available again. Resume the recording when ready."):capacityMessage(capacity);
if(message.textContent!==messageText)message.textContent=messageText;
message.hidden=!messageText;
statusRefs.capacityBox.update({sub:unavailable?"—":(messageText?messageText+" · ":"")+`${Math.floor(capacity.used*100/capacity.limit)} % · ${capacityNumber(capacity.used)} / ${capacityNumber(capacity.limit)}`,mark:unavailable||!level?null:level>2?"fail":"warn"});
const manage=panel.querySelector("button");manage.textContent=localText(full?"Choose project to archive":"Manage projects");manage.disabled=unavailable||manage.getAttribute("aria-busy")==="true";
}
async function chooseCapacityProject({exclude}={}){
const life=pageLife(activeController&&activeController.signal),page=life.signal;let none=null;try{
await archiveProject(null,true,async signal=>{
const tracking=await api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT,signal}),projects=tracking.projects.filter(project=>!(exclude&&[exclude,tracking.active_project_id].includes(project.id))&&!(tracking.active_line&&project.id===tracking.active_project_id)&&project.feature_count>0)
.sort((a,b)=>b.feature_count-a.feature_count);
if(!projects.length){none=tracking;return null;}
const values=await modal({signal,title:"Choose project to archive",description:"Archiving preserves a verified copy on the device and frees its points from the active limit. Download an additional backup from the project page.",
fields:[{name:"project_id",label:"Project",type:"select",value:projects[0].id,options:projects.map(project=>({value:project.id,
label:capacityText("{name} · free {count} points",{name:project.name,count:capacityNumber(project.feature_count)})}))}],submit:"Archive project"});
return values&&projects.find(project=>project.id===values.project_id);
});
forgetTrackingCache();
if(none&&!page.aborted&&await modal({signal:page,title:"Manage projects",description:none.active_line?"No other project can be archived. Back up this project, finish its active line, then archive it and start a new project.":"There are no projects with recorded points to archive.",submit:"Open projects"}))location.hash="projects";
}finally{life.abort();}
}
const CAPACITY_CONFIRM_BELOW_M=1000;
function capacityReachEstimate(capacity,distance,line){const c=capacity||{},rest=Math.max(0,c.remaining??(c.limit-c.used)),d=Number(distance);if(!Number.isFinite(rest))return null;if(line&&line.vertex_count>=10&&line.length_m>0)return rest*line.length_m/line.vertex_count;return d>0?rest*d:null;}
function capacityReachText(m){return"≈ "+(m>=1000?fmt(m/1000,1)+" km":fmt(Math.round(m/10)*10,0)+" m");}
function capacityStartHint(live,value){const c=(live||{}).capacity||{},reach=capacityReachEstimate(c,value,null);return reach==null?capacityText("{count} points available",{count:capacityNumber(c.remaining)}):tr("field.cap_start_hint",null,{points:capacityNumber(c.remaining),reach:capacityReachText(reach),d:fmt(Number(value),2)});}
let capacityAudio=null;
function capacityAudioPrime(){try{const Context=globalThis.AudioContext||globalThis.webkitAudioContext;if(!capacityAudio&&Context)capacityAudio=new Context();if(capacityAudio)capacityAudio.resume().catch(()=>{});}catch(_){capacityAudio=null;}}
let capacityLineSeen,capacityReachShown=null,capacityHeroDue=null,capacityFirst=true;
function capacityAlarmTransition(prev,line){return!!(prev&&line&&prev.id===line.id&&prev.state==="recording"&&line.state==="paused"&&line.pause_reason==="capacity_limit");}
function capacityAlarm(){if(document.hidden)return;try{navigator.vibrate&&navigator.vibrate([200,100,200]);}catch(_){}try{const a=capacityAudio;if(a&&a.state==="running"){const o=a.createOscillator(),g=a.createGain(),at=a.currentTime;o.frequency.value=880;g.gain.setValueAtTime(.2,at);g.gain.exponentialRampToValueAtTime(.001,at+.2);o.connect(g).connect(a.destination);o.start(at);o.stop(at+.2);}}catch(_){}}
function capacityBanner(live){const host=$("shell-capacity");if(!host)return;const line=live.active_line,on=!!line&&line.state==="paused"&&line.pause_reason==="capacity_limit",c=live.capacity||{};host.hidden=!on;if(!on)return;if(!host.firstChild)host.append(h("b",{"data-part":"state"}),h("p",{"data-part":"cause"}),ui.button("primary",{label:"",onActivate:()=>chooseCapacityProject({exclude:((store.state.live||{}).active_project||{}).id})}));const put=(node,text)=>{if(node.textContent!==text)node.textContent=text;};host.children[2].update({label:localText("Choose project to archive")});put(host.children[0],tr("field.cap_paused_state"));put(host.children[1],tr("field.cap_paused_cause",null,{used:capacityNumber(c.used),limit:capacityNumber(c.limit)}));}
function capacityReachWarning(live){const c=live.capacity||{},line=live.active_line,on=!!line&&line.state==="recording"&&(c.level==="warning"||c.level==="critical");if(!on){if(capacityReachShown)dismissFeedback("capacity-reach");capacityReachShown=null;return;}const reach=capacityReachEstimate(c,line.auto_distance_m,line),old=capacityReachShown;if(old&&old.id===line.id&&old.level===c.level&&(reach==null)===(old.reach==null)&&(reach==null||Math.abs(reach-old.reach)<.1*old.reach))return;capacityReachShown={id:line.id,level:c.level,reach};showFeedback({key:"capacity-reach",kind:"warn",text:reach==null?capacityText("Only {count} points available",{count:capacityNumber(c.remaining)}):tr("field.cap_warn_reach",null,{percent:Math.floor(c.used*100/c.limit),reach:capacityReachText(reach)}),actions:[{label:localText("Manage projects"),run:()=>chooseCapacityProject({exclude:((store.state.live||{}).active_project||{}).id})}],quietOnMeasure:false});}
function observeCapacityLine(state){const live=state.live||{},line=live.active_line||null,prev=capacityLineSeen;capacityLineSeen=line&&{id:line.id,state:line.state};capacityBanner(live);if(capacityAlarmTransition(prev,line)){capacityHeroDue=line.id;capacityAlarm();}else if(line?.state!=="paused")capacityHeroDue=null;else if(capacityFirst&&state.live)capacityHeroDue=line.id;if(state.live)capacityFirst=false;capacityReachWarning(live);}
store.subscribe(observeCapacityLine);
const FIELD_MODES=new Map();
let fieldSlots=null,fieldSwitchToken=0,fieldPending=null,fieldSwitchedAt=null;
function registerFieldMode(provider){FIELD_MODES.set(provider.id,provider);}
function fieldMode(){return fieldSlots&&fieldSlots.root.dataset.fieldMode||null;}
function fieldLive(){return store.state.live||{};}
function fieldLineId(){const line=fieldLive().active_line;return line?line.id:null;}
function fieldFence(check){return{get aborted(){return!check();}};}
function fieldCaptureBusy(live){return!!(captureRun||measurementRequestActive||((live||{}).measurement_progress||{}).active||feedbackItems.some(item=>item.key==="capture"&&item.kind==="running"));}
function fieldModeLocked(live){const busy=(FIELD_MODES.get(fieldMode())||{}).busy,reason=fieldCaptureBusy(live)?localText("Measurement running"):busy&&busy()||(overlay.querySelector("dialog[open]")?tr("kit.state.busy"):transportLost()&&fieldMode()!=="stakeout"?tr("ui.link_lost"):null);return reason&&measureText("locked",{reason});}
function fieldAwaitingFreshLive(){return fieldSwitchedAt!==null&&!(liveAt>fieldSwitchedAt);}
function fieldReplaceMode(path,routeSignal,beforeWrite){return shell.replaceMount(path,routeSignal,{beforeWrite});}
async function fieldBeforeMode(next){
const token=++fieldSwitchToken,slots=fieldSlots,live=fieldLive(),lineId=fieldLineId(),projectId=(live.active_project||{}).id,state=()=>(fieldLive().active_line||{}).state,alive=()=>token===fieldSwitchToken&&!!slots&&fieldSlots===slots&&!slots.signal.aborted,same=()=>fieldLineId()===lineId&&(fieldLive().active_project||{}).id===projectId,owned=()=>alive()&&fieldModeLocked(fieldLive())===null&&same(),ok=()=>owned()&&(next!=="stakeout"||state()!=="recording");fieldPending=null;
if(!owned()||typeof fieldSetupBeforeRoute==="function"&&!await fieldSetupBeforeRoute()||!owned())return false;
if(next==="stakeout"&&state()==="recording"){if(await ui.confirm({title:tr("field.mode_stakeout"),description:tr("field.pause_for_stakeout"),confirmLabel:localText("Pause"),signal:slots.signal}).result!==true||!owned())return false;
if(state()==="recording")try{if(!await fieldPause(fieldFence(()=>owned()&&state()==="recording"&&!reactivationRun),()=>!alive()||!same()||state()!=="recording")){if(alive()&&same())showError(new Error(tr("field.pause_wait")));return false;}}catch(error){if(!error.notEmitted){if(owned())showError(error);pollLive(true);}return false;}}
if(!ok())return false;fieldPending={ok};return true;
}
const FIELD_PAUSE_WAIT_MS=6000;
async function fieldPause(fence,done){await api.post("/api/tracking",{action:"pause"},{signal:fence});const wait=new AbortController();return done()||new Promise(resolve=>{const end=ok=>{wait.abort();clearTimeout(timer);resolve(ok);},timer=setTimeout(end,FIELD_PAUSE_WAIT_MS,false);bindLive(wait.signal,()=>{if(done())end(true);});pollLive(true);});}
async function switchFieldMode(id){
const slots=fieldSlots,pending=fieldPending,provider=FIELD_MODES.get(id),path=id==="stakeout"?"measure/stakeout":"measure";fieldPending=null;if(!slots||!pending||!pending.ok())return false;if(!provider){shell.navigate(path);return false;}
++requestSerial;const route=await fieldReplaceMode(path,slots.signal,pending.ok);if(!route||!pending.ok())return false;
shell.setActionBar(null,undefined,slots.signal);const fresh=provider.liveDemand==="ui";fieldSwitchedAt=fresh?performance.now():null;fieldMountMode(provider,route,slots);if(fresh)pollLive(true);return true;
}
function fieldMountMode(provider,route,slots){const routeSignal=slots.signal;if(slots.child)slots.child.abort();const child=slots.child=new AbortController();routeSignal.addEventListener("abort",()=>child.abort(),{once:true,signal:child.signal});slots.entries=(slots.entries||0)+1;slots.root.dataset.fieldMode=provider.id;replace(slots.lead);replace(slots.map);replace(slots.context);fieldSyncModeSwitch();return provider.mount({lead:slots.lead,map:slots.map,context:slots.context,actions:(nodes,layout)=>child.signal.aborted?null:shell.setActionBar(nodes,layout,routeSignal),signal:child.signal,routeSignal,route,details:slots.details});}
function fieldOpenTargetCount(overview){if(!overview||!Array.isArray(overview.sets))return null;let open=0;for(const set of overview.sets){if(!set||set.state!=="ok")continue;const done=set.progress||{},left=Number(set.targets)-Number(done.confirmed||0)-Number(done.skipped||0);if(!Number.isFinite(left))return null;open+=Math.max(0,left);}return open;}
function fieldStakeoutAvailable(project){const reason=!project?tr("field.mode_no_project"):project.failed?tr("field.mode_count_failed"):project.openTargets===null?localText("Checking …"):project.openTargets===0&&!(project.pointCount>0)?tr("field.mode_no_targets"):fieldModeLocked(fieldLive());return{ok:!reason,reason:reason||null,count:project&&project.openTargets?tr("field.mode_open",null,{n:capacityNumber(project.openTargets)}):null};}
async function loadFieldProjectContext(project,signal){const slots=fieldSlots,key=project?project.id+"|"+slots.entries+"|"+project.point_count:"";if(!slots||slots.projectKey===key)return slots&&slots.project;slots.projectKey=key;const own=slots.project=project?{id:project.id,name:project.name,pointCount:project.point_count,openTargets:slots.project&&slots.project.id===project.id?slots.project.openTargets:null}:null;fieldSyncModeSwitch();if(own)try{const overview=await api.json("/api/stakeout?project_id="+encodeURIComponent(own.id),{signal,timeout:PROJECT_READ_TIMEOUT});if(slots.project===own&&!signal.aborted){own.openTargets=fieldOpenTargetCount(overview);slots.failed=0;fieldSyncModeSwitch();}}catch{if(slots.project===own&&!signal.aborted){if(++slots.failed<3)slots.projectKey=null;else{own.failed=true;fieldSyncModeSwitch();}}}return own;}
function fieldSyncModeSwitch(){const slots=fieldSlots;if(!slots||!slots.modeSwitch)return;const mode=fieldMode(),locked=fieldModeLocked(fieldLive()),stake=fieldStakeoutAvailable(slots.project),away=mode!=="measure"&&!!locked,off=mode!=="stakeout"&&!stake.ok;slots.modeSwitch.update({value:mode,options:[{value:"measure",label:tr("field.mode_measure"),disabled:away,reason:away?locked:null},{value:"stakeout",label:tr("field.mode_stakeout"),disabled:off,reason:off?stake.reason:null,count:stake.count}]});}
async function mountField(route,signal,details=true){
const modebar=h("div",{class:"field-modebar"}),lead=h("div",{class:"field-lead","data-field-slot":"lead"}),map=h("div",{class:"field-map","data-field-slot":"map"}),context=h("aside",{class:"field-side","data-field-slot":"context"}),id=route.page==="measure-stakeout"&&FIELD_MODES.has("stakeout")?"stakeout":"measure",root=h("section",{class:"field-layout","data-field-mode":id},modebar,lead,map,context),slots=fieldSlots={root,modebar,lead,map,context,signal,details,failed:0};
signal.addEventListener("abort",()=>{if(fieldSlots===slots){fieldSlots=null;fieldPending=null;fieldSwitchedAt=null;}},{once:true});
slots.modeSwitch=ui.segmented({label:tr("field.mode"),options:[],value:id,beforeChange:next=>fieldBeforeMode(next),onChange:next=>switchFieldMode(next).then(done=>{if(!done&&fieldSlots===slots)slots.modeSwitch.update({value:fieldMode()});return done;}),signal});modebar.append(slots.modeSwitch);
replace(main,root);const sync=live=>{const lost=transportLost();if(slots.lost&&!lost)slots.projectKey=null;slots.lost=lost;fieldHeader(live);if(slots.painted)loadFieldProjectContext((live||{}).active_project||null,signal);fieldSyncModeSwitch();},refresh=()=>{if(!document.hidden){slots.projectKey=null;slots.failed=0;sync(fieldLive());}};fieldHeader(store.state.live);bindLive(signal,sync);document.addEventListener("visibilitychange",refresh,{signal});addEventListener("online",refresh,{signal});await fieldMountMode(FIELD_MODES.get(id),route,slots);
if(!signal.aborted){slots.painted=true;sync(store.state.live);}
}
function fieldHeader(live){const slots=fieldSlots;if(!slots)return;const project=(live||{}).active_project,title=project?project.name:localText("No project selected");if(!slots.chip){slots.chip=ui.button("text",{label:"⇄",signal:slots.signal,onActivate:()=>openFieldProjectSheet(slots.signal)});slots.chip.setAttribute("aria-label",tr("ui.switch_project"));slots.setup=h("a",{class:"header-link field-setup-link",href:"/#measure/setup","aria-label":tr("ui.field_setup")},h("span",{class:"header-action-label",textRaw:tr("ui.field_setup")}),h("span",{class:"field-setup-icon","aria-hidden":"true",textRaw:"⚙"}));}if(slots.title!==title&&shell.setHeader({kind:"root",title,titleAction:slots.chip,action:slots.setup,signal:slots.signal}))slots.title=title;}
async function openFieldProjectSheet(signal){
const tracking=await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT});if(signal.aborted)return;const active=tracking.active_project_id,lock=fieldLive().active_line&&tr("field.project_switch_line");
const rows=(tracking.projects||[]).slice().sort((a,b)=>(b.id===active)-(a.id===active)).map(project=>{const own=project.id===active,locked=!own&&lock;return ui.listRow({title:project.name,status:own?{kind:"ok",text:tr("projects.active")}:null,disabled:!!locked,reason:locked||null,href:own||locked?null:"/#"+routeHash("project",{id:project.id}),signal});});
return ui.sheet({title:tr("ui.switch_project"),submit:null,signal,content:[...rows,ui.listRow({title:tr("app.projects")+" ›",href:"/#projects",signal})]});
}

const GATE_ROW_IDS=["fix","corrections","accuracy","satellites","gst","position"];
const GATE_REASON_ROW={rtk_fixed_required:"fix",required_fix_not_met:"fix",not_all_samples_rtk_fixed:"fix",corrections_too_old:"corrections",gst_horizontal_error_too_high:"accuracy",gst_vertical_error_too_high:"accuracy",horizontal_spread_too_high:"accuracy",too_few_satellites:"satellites",hdop_too_high:"satellites",gst_required:"gst",not_all_samples_have_gst:"gst",no_position:"position",altitude_required:"position"};
function correctionLinkState(rtcm){const epoch=rtcm&&rtcm.epoch_age_sec;return epoch==null?"warn":typeof rtcm.stale==="boolean"?(rtcm.stale?"fail":epoch<RTCM_EPOCH_WARN_SEC?"ok":"warn"):epoch<RTCM_EPOCH_WARN_SEC?"ok":epoch<RTCM_EPOCH_STALE_FALLBACK_SEC?"warn":"fail";}
function gstStateText(accuracy){const a=accuracy||{},state=a.state;return state==="receiving"?tr("ui.gst_state_receiving"):state==="requested"?tr("ui.gst_state_requested",null,{attempt:Number(a.attempts)||0}):state==="waiting"?tr("ui.gst_state_waiting"):state==="uart_error"?tr("ui.gst_state_uart_error"):"—";}
function gateReasonText(code,live){const l=live||{},fix=l.current_fix||{},quality=l.current_quality,limits=quality&&typeof quality==="object"&&quality.limits||{},accuracy=displayAccuracy(fix),gst=l.gnss_accuracy,state=gst&&gst.state,shownLimit=value=>value==null?"—":value;switch(code){case"no_position":return tr("gate.no_position");case"rtk_fixed_required":return tr("gate.rtk_fixed_required",null,{fix:fixLabel(fix)});case"required_fix_not_met":return tr("gate.required_fix_not_met",null,{fix:fixLabel(fix),required:requiredFixName(limits)});case"not_all_samples_rtk_fixed":return tr("gate.not_all_samples_rtk_fixed");case"too_few_satellites":return tr("gate.too_few_satellites",null,{count:fix.sats||0,limit:shownLimit(limits.min_satellites)});case"hdop_too_high":return tr("gate.hdop_too_high",null,{value:fmt(fix.hdop,2),limit:fmt(limits.max_hdop,2)});case"altitude_required":return tr("gate.altitude_required");case"corrections_too_old":return tr("gate.corrections_too_old",null,{age:fmt(fix.correction_age_sec,1),limit:fmt(limits.max_correction_age_sec,1)});case"horizontal_spread_too_high":return tr("gate.horizontal_spread_too_high");case"gst_required":return state==="requested"?tr("gate.gst_required",null,{attempt:Number(gst.attempts)||0}):state==="uart_error"?tr("gate.gst_required_uart_error"):state==="waiting"?tr("gate.gst_required_waiting"):tr("gate.gst_required_receiving");case"not_all_samples_have_gst":return tr("gate.not_all_samples_have_gst");case"gst_horizontal_error_too_high":return tr("gate.gst_horizontal_error_too_high",null,{value:fmt(accuracy.horizontal_sigma_m,3),limit:fmt(limits.max_gst_horizontal_sigma_m,3)});case"gst_vertical_error_too_high":return tr("gate.gst_vertical_error_too_high",null,{value:fmt(accuracy.altitude_sigma_m,3),limit:fmt(limits.max_gst_vertical_sigma_m,3)});default:return tr("gate.unknown",null,{code});}}
function gateRows(live){const l=live||{},fix=l.current_fix||{},quality=l.current_quality,verdict=quality&&typeof quality==="object"?quality:null,limits=verdict&&verdict.limits&&typeof verdict.limits==="object"?verdict.limits:{},accuracy=displayAccuracy(fix),late=previousAccuracyExplicit(fix),complete=!late&&accuracyValue(accuracy.horizontal_sigma_m)!=null&&accuracyValue(accuracy.altitude_sigma_m)!=null,available={horizontal:complete,vertical:complete},rtcm=l.rtcm||{},gst=l.gnss_accuracy&&typeof l.gnss_accuracy==="object"?l.gnss_accuracy:null,stale=fixIsStale(l.current_fix),codes=(verdict&&Array.isArray(verdict.reasons)?verdict.reasons:[]).filter((code,index,all)=>typeof code==="string"&&all.indexOf(code)===index),known=codes.filter(code=>Object.prototype.hasOwnProperty.call(GATE_REASON_ROW,code)),unknown=codes.filter(code=>!known.includes(code)),labels={fix:tr("ui.gate_row_fix"),corrections:tr("ui.gate_row_corrections"),accuracy:tr("ui.gate_row_accuracy"),satellites:tr("ui.gate_row_satellites"),gst:tr("ui.gate_row_gst"),position:tr("ui.gate_row_position"),other:tr("ui.gate_row_other")},maxText=(value,digits,suffix)=>value==null?"":` (${tr("ui.gate_max",null,{value:fmt(value,digits)+suffix})})`,minText=value=>value==null?"":` (${tr("ui.gate_min",null,{value})})`,age=fix.correction_age_sec,details={fix:`${fixLabel(fix)} · ${tr("ui.gate_fix_required",null,{fix:requiredFixName(limits)})}`,corrections:(age==null?tr("ui.corrections_age_unknown"):tr("ui.corrections_age",null,{seconds:fmt(age,1)}))+maxText(limits.max_correction_age_sec,1," s"),accuracy:(late?tr("measure.accuracy_previous")+" · ":"")+`H ${fmt(accuracyValue(accuracy.horizontal_sigma_m),3)} m${maxText(limits.max_gst_horizontal_sigma_m,3,"")} · V ${fmt(accuracyValue(accuracy.altitude_sigma_m),3)} m${maxText(limits.max_gst_vertical_sigma_m,3,"")}`,satellites:`${quantity(fix.sats||0,"satellite","satellites")}${minText(limits.min_satellites)} · HDOP ${fmt(fix.hdop,2)}${maxText(limits.max_hdop,2,"")}`},linkDiagnostic=(cause=>cause?{kind:"link",state:cause.state==="off"?"warn":cause.state,text:cause.text}:{kind:"link",state:correctionLinkState(rtcm),text:`${tr("ui.correction_link")}: ${rtcm.epoch_age_sec==null?tr("ui.no_epoch_yet"):tr("ui.link_latency",null,{seconds:fmt(rtcm.epoch_age_sec,1)})+" · "+tr("ui.arrival_age_short",null,{seconds:fmt(rtcm.arrival_age_sec,1)})}`})(correctionsCause(l)),rows=GATE_ROW_IDS.map(id=>{const mine=known.filter(code=>GATE_REASON_ROW[code]===id),gstNamedByReason=!stale&&mine.includes("gst_required"),state=stale||mine.length?"fail":id==="corrections"&&age==null||["accuracy","gst"].includes(id)&&(!available.horizontal||!available.vertical)?"unknown":"ok",reasonTexts=stale?(id==="position"?[staleText(l.current_fix)]:[]):mine.map(code=>gateReasonText(code,l)),detail=id==="gst"?(state==="ok"?tr("ui.gate_gst_present"):""):id==="position"?(state==="ok"?tr("ui.gate_position_ok"):""):details[id],diagnostic=id==="corrections"?linkDiagnostic:id==="gst"&&gst&&!gstNamedByReason?{kind:"gst",state:gst.state==="receiving"?"ok":gst.state==="uart_error"?"fail":"warn",text:`${tr("ui.gst_output")}: ${gstStateText(gst)}`}:null;return{id,label:labels[id],state,reasons:mine,detail,reasonTexts,diagnostic,...(id==="accuracy"?{available}:{} )};}),otherTexts=stale?[]:unknown.map(code=>gateReasonText(code,l)).concat(codes.length?[]:verdict===null?[tr("gate.no_verdict")]:verdict.accepted!==true?[tr("gate.no_reason")]:[]);if(otherTexts.length)rows.push({id:"other",label:labels.other,state:"fail",reasons:unknown,detail:"",reasonTexts:otherTexts,diagnostic:null});return rows;}
function gateHeadline(live){const l=live||{};if(fixIsStale(l.current_fix))return null;const rows=gateRows(l);if(!rows.some(row=>row.state==="fail"))return null;const quality=l.current_quality,list=quality&&Array.isArray(quality.reasons)?quality.reasons.filter(code=>typeof code==="string"):[];return list.length?gateReasonText(list[0],l):(rows.find(row=>row.id==="other")||{reasonTexts:[]}).reasonTexts[0]||null;}
function metricStates(rows,stale){const row=id=>(rows||[]).find(item=>item.id===id),axisOf={gst_horizontal_error_too_high:"horizontal",horizontal_spread_too_high:"horizontal",gst_vertical_error_too_high:"vertical"},axis=own=>{const accuracy=row("accuracy");if(!accuracy)return"unknown";if(!stale&&accuracy.available&&accuracy.available[own]!==true)return"unknown";if(accuracy.state!=="fail"||stale)return accuracy.state;const specific=(accuracy.reasons||[]).filter(code=>axisOf[code]);return!specific.length||specific.some(code=>axisOf[code]===own)?"fail":"ok";},state=id=>(row(id)||{state:"unknown"}).state;return{horizontal:axis("horizontal"),vertical:axis("vertical"),satellites:state("satellites"),corrections:state("corrections")};}
function freshnessText(ageMs,fixAgeMs){if(ageMs==null)return"";const age=tr("ui.freshness_age",null,{seconds:Math.floor(ageMs/1000)});return fixAgeMs!=null&&fixAgeMs>=FIX_AGE_SHOWN_MS?age+" · "+tr("ui.freshness_fix_age",null,{seconds:fmt(fixAgeMs/1000,1)}):age;}
function liveLostText(ageMs){const action=tr("ui.live_lost_action"),hint=tr("ui.live_lost_hint");if(ageMs==null)return{title:tr("ui.live_never_title"),hint:tr("ui.live_never_hint"),action};return{title:tr("ui.live_lost_title",null,{seconds:Math.floor(ageMs/1000)}),hint,action};}
function heroAnnouncementKey(className){const tokens=String(className||"").split(/\s+/);return tokens.includes("stale-critical")?"lost":tokens.includes("stale")?"stale":tokens.includes("blocked")?"blocked":tokens.includes("ready")?"ready":null;}
function announcementDecision(lastKey,key){if(key==null)return{speak:false,key:lastKey};if(key===lastKey)return{speak:false,key};if(lastKey==null)return{speak:key==="lost",key};if(key==="connected")return{speak:lastKey==="lost",key};if(lastKey==="connected")return{speak:key==="lost",key};return{speak:true,key};}
function announcementQuiet(now,quietFrom,answerAt){return quietFrom!=null&&now<quietFrom+LIVE_LOST_MS&&(now<quietFrom+LIVE_DELAYED_MS||!(answerAt!=null&&answerAt>quietFrom));}
let announcedKey=null,announcedRoute=null,announceQuietFrom=null;
function flushAnnouncement(key,text,now){const t=now??performance.now(),path=currentRoute().path;if(path!==announcedRoute){announcedRoute=path;if(key!=null)announcedKey=key;return false;}if(announcementQuiet(t,announceQuietFrom,liveAt)){if(key!=null&&key!=="lost")announcedKey=key;return false;}const decision=announcementDecision(announcedKey,key);announcedKey=decision.key;const region=$("rtk-announcer");if(decision.speak&&region)region.textContent=text;return decision.speak;}
function quietAnnouncements(now){announceQuietFrom=now??performance.now();}
function capturedPointSpec(text,candidate){return{kind:"ok",text:candidate?text+" · "+candidate.label:text,...(candidate?{record:Object.freeze({...undoIdentity(candidate),label:candidate.label,quality:candidate.quality&&Object.freeze({...candidate.quality})})}:{}),ttl:FEEDBACK_UNDO_MS,actions:candidate?[{label:tr("ui.undo_point"),run:()=>undoCaptured(candidate),write:true}]:[]};}
async function undoCaptured(candidate){if(captureLocked())return;if(!candidate||!captureUndoTarget(candidate,store.state.live||{}))return undoLast();return captureAction("undo",tr("ui.capture_undoing"),()=>trackingAction("undo",{expect:undoIdentity(candidate)}),()=>({kind:"ok",text:capacityText("{label} removed",{label:candidate.label}),ttl:FEEDBACK_SUCCESS_MS}));}
const HELP_ROUTES={corrections:"device/connections/edit",wifi:"device/connections/edit",diagnostics:"device/diagnostics"};
function wifiErrorText(code){return code?localText(({access_point_not_found:"Hotspot not found",authentication_failed:"Wi-Fi authentication failed",association_failed:"Wi-Fi association failed",connection_timeout:"Wi-Fi connection timed out",connection_lost:"Wi-Fi connection lost"})[code]||code):"";}
function ntripErrorText(code){if(code==null||code==="")return"";return["timeout","network_error","unexpected_error","stale_backlog","idle_timeout","eof","retries_exhausted","protocol_error","caster_error","auth_error","mount_error"].includes(code)?tr("ntrip_error."+code,String(code).replaceAll("_"," ")):String(code);}
function correctionsCause(live){const n=live&&live.network;if(!n||typeof n!=="object")return null;const state=n.ntrip_state,config=n.ntrip_config,code=n.last_ntrip_error_code,error=code?ntripErrorText(code):tr("ui.cause_unknown_error"),check={label:tr("ui.cause_action_check_ntrip"),routeKey:"corrections"},make=(id,level,short,text,action)=>({id,state:level,short,text,action});if(code==="retries_exhausted"&&["backoff","auth_error","mount_error"].includes(state))return make("parked","fail",tr("ui.cause_parked_short"),tr("ui.cause_parked_text"),check);if(state==="disabled"){if(config==="switched_off")return make("switched_off","off",tr("ui.cause_off_short"),tr("ui.cause_off_text"),{label:tr("ui.cause_action_open_ntrip"),routeKey:"corrections"});if(config==="incomplete")return make("incomplete","warn",tr("ui.cause_incomplete_short"),tr("ui.cause_incomplete_text"),{label:tr("ui.cause_action_setup"),routeKey:"corrections"});return make("unavailable","warn",tr("ui.cause_unavailable_short"),tr("ui.corrections_unavailable"),{label:tr("ui.cause_action_diagnostics"),routeKey:"diagnostics"});}if(state==="waiting_wifi"){const wifi=wifiErrorText(n.last_wifi_error);return make("waiting_wifi","warn",tr("ui.cause_waiting_wifi_short"),tr("ui.cause_waiting_wifi_text")+(wifi?" · "+wifi:""),{label:tr("ui.cause_action_wifi"),routeKey:"wifi"});}if(state==="auth_error")return make("auth_error","fail",tr("ui.cause_auth_short"),tr("ui.cause_auth_text"),check);if(state==="mount_error")return make("mount_error","fail",tr("ui.cause_mount_short"),tr("ui.cause_mount_text"),check);if(state==="backoff")return make("connection_error","fail",tr("ui.cause_failed_short"),tr("ui.cause_failed_text",null,{error}),check);if(state==="connecting"&&code)return make("connection_error","warn",tr("ui.cause_reconnecting_short"),tr("ui.cause_reconnecting_text",null,{error}),check);return null;}
const measureText=(key,values)=>RtkI18n.t("measure."+key,values);
const measurePut=(node,value)=>{const next=String(value??"");if(node.textContent!==next)node.textContent=next;};
const measureChildren=(node,children)=>{if(node.childNodes.length!==children.length||children.some((child,i)=>node.childNodes[i]!==child))replace(node,...children);};
function measureRow(label){return h("div",{class:"context-row"},h("span",{textRaw:label}),h("b",{textRaw:"—"}));}
function gateRowNode(item){const mark=ui.stateMark("na"),diagnosticMark=ui.stateMark("na",{size:22}),node=h("div",{class:"condition","data-gate":item.id}),body=h("div"),label=h("b"),detail=h("small",{class:"condition-detail"}),reason=h("small",{class:"condition-reason"}),diagnostic=h("small",{class:"condition-diagnostic"},diagnosticMark,h("span"));body.append(label,detail,reason,diagnostic);node.append(mark,body);node.gateRefs={mark,label,detail,reason,diagnostic,diagnosticMark};return node;}
let statusRefs=null,statusDetailsUpdatedAt=0,measureLastFix=null,measureLastAt=null;
function mountStatus(slots){
const signal=slots.routeSignal,hero=ui.card(),label=ui.sectionLabel(localText("MEASUREMENT GATE")),freshness=h("small",{class:"field-age"}),judgment=ui.heroTile({state:"neutral",title:localText("Checking …")}),title=judgment.querySelector("b"),subtitle=h("strong",{class:"field-reason"}),form=h("div",{class:"field-state-form","data-state-form":"",hidden:true},h("b",{"data-part":"state"}),h("span",{"data-part":"cause"})),raw=rawExport(),progress=h("div",{class:"field-progress"}),activity=h("p",{class:"hero-activity"}),metrics=[ui.metric("H 1σ (m)","—",{live:true}),ui.metric("V 1σ (m)","—",{live:true}),ui.metric(tr("ui.gate_row_corrections")+" (s)","—",{live:true})];
const why=whyDisclosure({signal:slots.signal});hero.classList.add("readiness-hero","blocked");hero.dataset.card="readiness";hero.dataset.slot="readiness";title.setAttribute("role","heading");title.setAttribute("aria-level","2");judgment.classList.add("hero-state");hero.append(h("div",{class:"field-hero-head"},label,freshness),judgment,subtitle,activity,form,raw,progress,h("div",{class:"metric-grid"},metrics),why.node);
const setup=ui.listRow({title:tr("ui.field_setup"),href:"/#measure/setup",signal}),reminders=h("div",{class:"field-reminders"}),last=ui.card(),lastTitle=h("b"),lastDetail=h("p"),lastQuality=h("p"),lastUndo=ui.button("secondary",{label:tr("ui.undo_point"),signal,onActivate:()=>{const c=(store.state.live||{}).undo_candidate;if(c&&!lastUndoLocked(store.state.live||{}))undoCaptured(c);}});lastUndo.dataset.feedbackWrite="";last.classList.add("status-last");last.dataset.fieldLast="";last.append(ui.sectionLabel(measureText("last")),h("div",{class:"field-last-row"},h("div",{},lastTitle,lastDetail,lastQuality),lastUndo));
const checks=h("div",{class:"condition-list"}),gate=gateBadge(),position=measureRow(localText("Position")),quality=ui.disclosure({title:tr("field.conditions"),signal,content:[gate,checks,position]}),capacity=capacityRow(),storage=measureRow(localText("Free device storage")),capacityBox=ui.disclosure({title:tr("field.capacity"),signal,content:capacity}),lineContext=h("p",{class:"measure-line-context"});quality.classList.add("conditions");position.dataset.fieldPosition="";capacity.append(storage);for(const box of [quality,capacityBox])box.update({open:globalThis.innerWidth>=900});
const diagnostics=h("details",{class:"tool-card status-diagnostics"},h("summary",{text:localText("Receiver details")}),h("div",{class:"status-detail-rows"}));
setup.classList.add("field-setup-summary");
capacity.querySelector(".capacity-remaining").id="measure-capacity-reason";capacity.querySelector("button").setAttribute("aria-describedby","measure-capacity-reason");
const actions=ui.actionBar("1:1");actions.classList.add("field-actions","measure-actions");replace(slots.lead,hero,last);replace(slots.context,setup,reminders,lineContext,quality,capacityBox,diagnostics);slots.actions(actions,"single");
const refs={signal,why,hero,judgment,title,subtitle,activity,freshness,form,raw,progress,metrics,metricTiles:metrics,checks,quality,capacityBox,gateBadge:gate,setup,reminders,position,last,lastTitle,lastDetail,lastQuality,lastUndo,storage:storage.querySelector("b"),lineContext,capacity,diagnostics:diagnostics.querySelector(".status-detail-rows"),actions,bar:actions,capture:shell.captureSlot(),actionButtons:new Map(),checkNodes:new Map()};
signal.addEventListener("abort",()=>clearTimeout(refs.accuracyTimer),{once:true});refs.syncActions=()=>{if(statusRefs===refs&&!signal.aborted){const l=store.state.live||{};renderActionBar(refs.bar,fieldActionModel(l));renderLastRecord(l);}};refs.mode=slots.signal;measureModeExitOn(refs,slots.signal);statusRefs=refs;
}
function measureOwned(refs){return!!refs&&statusRefs===refs&&!refs.mode.aborted&&!leavingDocument;}
function measureModeExitOn(refs,mode){mode.addEventListener("abort",()=>{for(const button of refs.actionButtons.values())button.dispose();clearTimeout(refs.accuracyTimer);if(statusRefs===refs)statusRefs=null;},{once:true});}
const measureFieldProvider={id:"measure",liveDemand:"ui",async mount(ctx){mountStatus(ctx);const why=statusRefs.why;shell.onFocus(route=>{if(route.params.focus==="why")why.setOpen(true,true);},ctx.routeSignal);if(ctx.route&&ctx.route.params.focus==="why")why.setOpen(true);mountSessionMap(ctx.map,ctx.signal);bindLive(ctx.signal,measureLiveBinding);if(store.state.live)updateStatus(store.state.live);await Promise.all([pollLive(true),ctx.details&&refreshStatusDetails(ctx.signal)]);}};
registerFieldMode(measureFieldProvider);
async function refreshStatusDetails(signal){const refs=statusRefs,gone=()=>statusRefs!==refs||signal&&signal.aborted;try{const status=await api.json("/status",{signal}),fix=status.fix||{},stats=status.stats||{},streak=status.quality_streak||{},history=stats.fix_quality_seconds||{},total=Object.values(history).reduce((sum,value)=>sum+Number(value||0),0),rows=[dataRow("Fix age",status.fix_age_sec==null?null:`${fmt(status.fix_age_sec,1)} s`),dataRow("RTK FIXED for",streak.since_rtk_fixed_sec==null?null:duration(streak.since_rtk_fixed_sec)),dataRow("Reference station",fix.station_id),dataRow("Last NTRIP error",stats.last_ntrip_error&&stats.last_ntrip_error!=="N/A"?stats.last_ntrip_error:null)];if(total)rows.push(h("div",{class:"quality-history"},...Object.entries(history).sort((a,b)=>b[1]-a[1]).map(([quality,seconds])=>h("div",{class:"quality-history-row"},h("span",{text:({0:"NO FIX",1:"GPS FIX",2:"DGPS",4:"RTK FIXED",5:"RTK FLOAT"})[quality]||quality}),h("progress",{max:total,value:seconds}),h("b",{text:`${duration(seconds)} · ${Math.round(seconds/total*100)} %`})))));if(gone())return;replace(refs.diagnostics,...rows.filter(row=>row.querySelector("b")?row.querySelector("b").textContent!=="—":true));statusDetailsUpdatedAt=Date.now();}catch(error){if(!gone()&&error.name!=="AbortError")replace(refs.diagnostics,notice("Receiver details could not be loaded.","warn"));}}
function renderMeasureHelp(live){const refs=statusRefs,cause=correctionsCause(live),id=cause?cause.id:"";if(cause&&refs.causeId!==undefined&&refs.causeId!==id)$("rtk-feedback-live").textContent=cause.text;refs.causeId=id;}
function placeFeedbackSlots(live){if(!statusRefs)return;renderFeedback();renderMeasureHelp(live);}
function renderStatusCore(live,now){
const refs=statusRefs,l=live||{},fix=l.current_fix||{},line=l.active_line,view=liveView(livePollIntervalMs(MEASURE_ROUTE),now),lost=view.link==="lost",rows=gateRows(l),accepted=!rows.some(row=>row.state==="fail"),stale=fixIsStale(l.current_fix),startup=l.tracking_startup&&l.tracking_startup.state!=="ready",unavailable=capacityLevel(l.capacity)<0||connectionState.state==="error"||startup,full=!unavailable&&capacityLevel(l.capacity)===4,low=!unavailable&&storageBlocked(l),current=fieldFixCurrent(l),ready=accepted&&current&&!lost&&!startup&&!full&&!low;
const estimate=capacityEstimate.seconds(l.capacity&&l.capacity.remaining),capSig=JSON.stringify([l.capacity,line&&[line.id,line.state,line.pause_reason,line.vertex_count,line.auto_distance_m],startup,storageBlocked(l),connectionState.state,estimate==null?null:Math.max(1,Math.round(estimate/60))]);if(refs.capacitySig!==capSig){updateCapacityPanel(l);refs.capacitySig=capSig;}
refs.lost=lost;refs.current=current;for(const [name,on] of Object.entries({ready,blocked:!ready&&!lost,stale:stale&&!lost,"stale-critical":lost,recording:line&&line.state==="recording",paused:line&&line.state==="paused"}))refs.hero.classList.toggle(name,!!on);
let title=localText(ready?"Ready to measure":"Measurement blocked"),reason=accepted?"":gateHeadline(l)||localText("Wait for all field conditions.");
if(stale){title=tr("ui.no_current_position");reason=fix.stale?staleText(fix):tr("ui.fix_stale_short");}else if(!current&&!lost){title=tr("ui.fix_stale_short");reason="";}
if(full||low){title=localText(full?line&&line.state==="paused"?"Recording paused — point limit reached":"Point limit reached":"Device storage reserve reached");reason=full?l.active_project?"":localText("Archive a project before recording more points."):localText("Export or optimize survey data before recording more points.");}
if(startup){title=localText(l.tracking_startup.state==="error"?"Survey storage unavailable":"Loading survey storage");reason=localText("Measurement actions unlock when survey storage is ready.");}
if(lost){const text=liveLostText(view.age);title=measureText("no_data");reason=text.title;}
refs.capacityHero=full&&!startup&&!lost;
refs.judgment.update({state:lost||stale||!current?"stale":ready?"ok":"critical",title,detail:""});measurePut(refs.subtitle,reason);refs.subtitle.toggleAttribute("hidden",!reason);
const activity=line?`${localText(line.state==="paused"?"Recording paused":"Recording")} · ${quantity(line.vertex_count,"line point","line points")} · ${fmt(line.length_m,1)} m`:"";measurePut(refs.activity,activity);refs.activity.toggleAttribute("hidden",!activity||lost);measurePut(refs.lineContext,line?line.name:"");refs.lineContext.toggleAttribute("hidden",!line);
const previous=previousAccuracy(fix),late=previousAccuracyExplicit(fix),source=currentAccuracy(fix)?"current":previous?"previous":"none",elapsed=previous?previous.age_ms+(liveAgeMs()||0):0;clearTimeout(refs.accuracyTimer);if(previous)refs.accuracyTimer=setTimeout(()=>{if(statusRefs===refs&&!refs.signal.aborted){updateStatus(store.state.live);liveDialogChecks.forEach(check=>check());}},Math.max(1,(late?2000:ACCURACY_PREVIOUS_LATE_MS)-elapsed));
renderHeldMetrics(l,now,rows,stale,lost);
const shown=lost?rows.filter(row=>row.id!=="other"):rows,nodes=shown.map(item=>{let node=refs.checkNodes.get(item.id);if(!node){node=gateRowNode(item);refs.checkNodes.set(item.id,node);}const r=node.gateRefs,state=lost?"unknown":item.id==="corrections"&&l.link&&l.link.corrections==="off"&&item.state!=="fail"?"off":item.state,mark=lost?"stale":state==="unknown"?"na":state,diagnostic=item.diagnostic,detail=lost?!store.state.live?tr("ui.why_no_data"):heldValueAge(view.age)+" · "+[item.detail,...item.reasonTexts].filter(Boolean).join(" · "):state==="off"?tr("ui.cause_off_text"):item.detail;
const name="condition "+(state==="ok"?"pass":state);if(node.className!==name)node.className=name;if(item.id==="accuracy"&&node.dataset.accuracySource!==source)node.dataset.accuracySource=source;r.mark.update({state:mark});measurePut(r.label,item.label);measurePut(r.detail,detail);measurePut(r.reason,lost?"":item.reasonTexts.join(" · "));r.reason.toggleAttribute("hidden",lost||!item.reasonTexts.length);r.diagnostic.toggleAttribute("hidden",lost||!diagnostic);if(diagnostic&&!lost){r.diagnosticMark.update({state:diagnostic.state});measurePut(r.diagnostic.querySelector("span:last-child"),diagnostic.text);}return node;});measureChildren(refs.checks,nodes);refs.quality.update({sub:lost?tr("ui.why_no_data"):tr("field.conditions_sub",null,{met:nodes.filter(node=>node.className==="condition pass").length,total:nodes.length})});renderGateBadge(refs.gateBadge,l.gate_deviations);
measurePut(refs.position.querySelector("b"),fix.lat==null?"—":(lost?heldValueAge(view.age)+" · ":"")+`${decimalText(coordText(fix.lat_e8,fix.lat))} / ${decimalText(coordText(fix.lon_e8,fix.lon))} · ${fmt(fix.alt,3)} m`);measurePut(refs.storage,l.board&&l.board.fs_total_bytes?(lost?heldValueAge(view.age)+" · ":"")+`${fmt(l.board.fs_free_bytes/1048576,1)} / ${fmt(l.board.fs_total_bytes/1048576,1)} MiB`:"—");
if(l.current_fix&&l.current_fix!==measureLastFix){measureLastFix=l.current_fix;measureLastAt=Date.now()-(view.age||0);}measurePut(refs.freshness,lost?measureLastAt==null?tr("ui.why_no_data"):measureText("last_time",{time:RtkI18n.formatTime(new Date(measureLastAt))}):LINK_SYMBOL[view.link]+" "+freshnessText(view.age,stale?null:fix.fix_age_ms));
if(!lost&&!startup){const route=routeStartupLabel(l);if(route&&!(l.measurement_progress||{}).active)measurePut(refs.title,route);renderReceiverLive(refs.diagnostics,l);}
const model=fieldActionModel(l);renderStatusForm(refs,l);renderActionBar(refs.bar,model);renderMeasurementResume(refs.actions,model.resume);renderFieldSummary(l);renderLastRecord(l);renderMeasureHelp(l);refs.why.update();
}
function updateStatus(live,now){if(!statusRefs||statusRefs.signal.aborted)return;renderStatusCore(live,now);placeFeedbackSlots(live);}
function renderActionBar(bar,model){
const refs=statusRefs,l=store.state.live||{},startup=l.tracking_startup&&l.tracking_startup.state!=="ready",lost=transportLost(),refreshing=fieldAwaitingFreshLive(),locked=captureLocked(),running=feedbackItems.find(item=>item.key==="capture"&&item.kind==="running"),hold=lost?tr("ui.link_lost"):refreshing?tr("field.mode_refreshing"):measurementCancelPending?localText("Cancelling measurement …"):locked?running?localText(running.text):tr("kit.state.busy"):startup?localText("Loading survey storage"):"";
const items=model.buttons.slice();if(!l.active_line&&items[0]&&items[0].id==="start-line")items.unshift(items.splice(1,1)[0]);for(const [id,button]of refs.actionButtons)if(!items.some(item=>item.id===id)){button.dispose();refs.actionButtons.delete(id);}const captions={"object-point":measureText("point"),"add-vertex":measureText("line_point"),"finish-line":measureText("finish")},buttons=items.map(item=>{let button=refs.actionButtons.get(item.id);if(!button){button=ui.button(item.id==="object-point"?"primary":item.id==="start-line"?"secondary":item.kind.split(" ")[0],{className:item.kind.includes("ghost")?"ghost":"",label:item.label,signal:refs.signal,onActivate:event=>measureActivate(item.id,event)});button.dataset.action=item.id;refs.actionButtons.set(item.id,button);}const off=item.disabled||locked||lost||refreshing||!!startup;button.update({label:captions[item.id]||item.label,subtitle:off?null:item.subtitle||(item.id==="start-line"&&!measurementApproved(l)?measureText("route_only"):null),disabled:off,reason:off?(hold?measureText("locked",{reason:hold}):item.reason||measureText("locked",{reason:model.reason||localText("Measurement running")})):""});if((captions[item.id]&&item.id!=="object-point"||item.id==="choose-project")&&button.getAttribute("aria-label")!==item.label)button.setAttribute("aria-label",item.label);if(item.id==="choose-project"&&!off)button.setAttribute("aria-describedby",button.querySelector("small").id="choose-project-hint");return button;});const resume=bar.querySelector(":scope>.measurement-resume"),focused=resume&&resume.contains(document.activeElement)?document.activeElement:null;bar.update({buttons,layout:"1:1"});if(resume&&!resume.isConnected){if(model.resume)bar.prepend(resume);if(focused)(model.resume?focused:bar.querySelector("button:not([disabled])"))?.focus({preventScroll:true});}bar.toggleAttribute("hidden",!!startup);fieldSyncModeSwitch();
}
function gatePrimaryRow(live){const l=live||{},rows=gateRows(l).filter(row=>row.state==="fail"),reasons=(l.current_quality||{}).reasons,first=Array.isArray(reasons)?reasons.find(code=>typeof code==="string"):null,own=first&&(GATE_REASON_ROW[first]||"other");return rows.find(row=>row.id===own)||rows[0];}
function fieldActionModel(live){const l=live||{},model=measureActionModel(l),gate=gatePrimaryRow(l),busy=(l.measurement_progress||{}).active,why=busy?localText("Measurement running"):(l.capacity||{}).level==="full"?tr("field.capacity"):storageBlocked(l)?localText("Free device storage"):l.active_line&&l.active_line.state==="paused"?localText("Recording paused"):gate?gate.label:"",formProject=!l.active_project&&((l.tracking_startup||{}).state||"ready")==="ready",buttons=model.buttons.filter(item=>item.id!=="undo-last"&&!(formProject&&item.id==="choose-project")).map(item=>Object.assign({},item,{reason:item.disabled?measureText("locked",{reason:why||localText("Measurement running")}):""},item.id==="choose-project"?{subtitle:model.reason}:{}));return{key:model.key,buttons,reason:why,resume:model.resume};}
function renderHeldMetrics(l,now,rows,stale,lost){const fix=l.current_fix||{},held=holdLiveMetrics(l,now,lost,{source:"live"}),pendingGst=fix.pending_gst===true,states=metricStates(rows,stale),gate=key=>({unknown:"na"})[states[key]]||states[key];[["h","horizontal","H 1σ (m)",3],["v","vertical","V 1σ (m)",3],["corr","corrections",tr("ui.gate_row_corrections")+" (s)",1]].forEach(([key,name,label,digits],i)=>{const entry=held[key];statusRefs.metrics[i].update({label,value:entry.value==null?null:fmt(entry.value,digits),...liveMetricModel(entry,gate(name),{pendingGst:i<2&&pendingGst})});});}
function fieldFixCurrent(live){return pillFresh(live,liveView(livePollIntervalMs(currentRoute().path))).current;}
function startupCause(code){return code==="survey_recovery_failed"?tr("measure.startup_recovery_failed"):code==="restore_commit_unreadable"?tr("measure.startup_restore_unreadable"):code==="restore_install_failed"?tr("measure.startup_restore_install"):code?tr("measure.startup_unknown")+" ("+code+")":tr("measure.startup_safe_mode");}
function rawExport(){const link=(search,label)=>h("a",{class:"btn secondary",href:"/api/tracking/raw"+search,download:"",textRaw:label});return h("div",{class:"raw-export",hidden:true},h("p",{textRaw:tr("measure.raw_private")}),h("div",{class:"inline-actions"},link("",tr("measure.raw_export")),link("?archives=1",tr("measure.raw_export_archives"))),h("p",{textRaw:tr("measure.raw_retry")}));}
function rawExportShow(node,live){const error=((live||{}).tracking_startup||{}).state==="error";if(node.hidden===error)node.hidden=!error;}
function renderStatusForm(refs,l){const startup=l.tracking_startup||{},c=l.capacity||{},form=startup.state==="error"?[localText("Survey storage unavailable"),startupCause(startup.code)]:startup.state&&startup.state!=="ready"?null:!l.active_project?[localText("No project selected"),tr("field.no_project_cause"),tr("ui.switch_project"),()=>shell.navigate("projects")]:c.level==="full"?[tr("field.cap_reached",null,{used:capacityNumber(c.used),limit:capacityNumber(c.limit)}),tr("field.cap_reached_cause"),localText("Choose project to archive"),()=>chooseCapacityProject({exclude:((store.state.live||{}).active_project||{}).id})]:null,node=refs.form;if(refs.raw)rawExportShow(refs.raw,l);if(node.hidden!==!form)node.hidden=!form;if(!form)return;measurePut(node.children[0],form[0]);measurePut(node.children[1],form[1]);if(!refs.formAction){refs.formAction=ui.button("primary",{label:"",signal:refs.signal,onActivate:()=>refs.formRun&&refs.formRun()});node.append(refs.formAction);}refs.formRun=form[3]||null;refs.formAction.update({label:form[2]||""});refs.formAction.toggleAttribute("hidden",!form[3]);}
function renderFieldSummary(live){const refs=statusRefs,rows=fieldSummaryRows(live),height=(live.measurement_defaults||{}).antenna_height_m,antenna=Number.isFinite(height)?fmt(height,3)+" m":"—",reminder=frameReminderInfo(live,frameReminderDismissed()),differs=frameSuggestionFor(live,null),signature=JSON.stringify([rows.method,antenna,rows.frame,!!reminder,reminder&&reminder.suggested,frameSuggestionKey(differs&&differs.kind==="differs"?differs:null,false)]);refs.setup.update({title:`${rows.method} · ${tr("ui.antenna_height_short")} ${antenna} · ${rows.frame}`,sub:tr("ui.setup_summary_edit")+" · "+tr("ui.new_measurements_only")});if(refs.summarySig===signature)return;refs.summarySig=signature;const back=()=>{renderFieldSummary(store.state.live||{});refs.setup.focus();};measureChildren(refs.reminders,[...(reminder?[ui.callout("warn",[h("p",{text:reminder.text}),...(reminder.suggested?[h("p",{textRaw:capacityText("The correction service reports {frame}.",{frame:reminder.suggested})})]:[])],{signal:refs.signal,action:{label:tr("ui.frame_reminder_open"),onActivate:()=>shell.navigate(reminder.route)},onDismiss:()=>{dismissFrameReminder();back();}})]:[]),...frameDiffersNotice(differs,back)]);}
function applyLiveFreshness(live,now){const refs=statusRefs;if(!refs||refs.signal.aborted)return;const l=live||{},view=liveView(livePollIntervalMs(MEASURE_ROUTE),now),lost=view.link==="lost";if(lost!==refs.lost||fieldFixCurrent(l)!==refs.current){updateStatus(l,now);return;}if(lost)measurePut(refs.subtitle,liveLostText(view.age).title);else measurePut(refs.freshness,LINK_SYMBOL[view.link]+" "+freshnessText(view.age,fixIsStale(l.current_fix)?null:(l.current_fix||{}).fix_age_ms));renderHeldMetrics(l,now,gateRows(l),fixIsStale(l.current_fix),lost);refs.syncActions();}
function measureStoredQuality(candidate){const q=candidate&&candidate.quality||{},keys=["fix_quality","h_sigma_m","v_sigma_m","samples","rtk_fixed_samples","accepted"],short=["f","h","v","n","r","a"],mask=q.x==null?0:Number.isSafeInteger(q.x)&&q.x>=0&&q.x<=63?q.x:63,full=Object.prototype.hasOwnProperty.call(q,"accepted"),values=keys.map((key,i)=>{const value=full?q[key]:mask&(1<<i)?null:q[short[i]];return i===5?typeof value==="boolean"?value:null:typeof value==="number"&&Number.isFinite(value)&&value>=0&&(i<3||Number.isInteger(value))?value:null;});return{f:values[0],h:values[1],v:values[2],n:values[3],r:values[4],accepted:values[5]};}
function measureQualityText(candidate){const q=measureStoredQuality(candidate);return `H ${fmt(q.h,3)} m · V ${fmt(q.v,3)} m · ${q.accepted===null?measureText("quality_unknown"):measureText(q.accepted?"quality_ok":"quality_no")} · ${q.r??"—"}/${q.n??"—"} RTK FIXED`;}
function lastUndoLocked(l){return captureLocked()||!!(l.measurement_progress||{}).active;}
function renderLastRecord(live){const refs=statusRefs,candidate=live.undo_candidate;refs.last.toggleAttribute("hidden",!candidate);if(!candidate)return;measurePut(refs.lastTitle,candidate.label);measurePut(refs.lastDetail,candidate.kind==="asset"?localText("Object point"):measureText("line_point"));measurePut(refs.lastQuality,measureQualityText(candidate));const locked=lastUndoLocked(live);refs.lastUndo.update({disabled:locked,reason:locked?measureText("locked",{reason:transportLost()?tr("ui.link_lost"):localText("Measurement running")}):""});}

function measureActionModel(live){const l=live||{},line=l.active_line,project=l.active_project,progress=l.measurement_progress||{},accepted=!gateRows(l).some(row=>row.state==="fail"),paused=Boolean(line&&line.state==="paused"),capacityFull=(l.capacity||{}).level==="full",storageLow=storageBlocked(l),blocked=!accepted||storageLow||capacityFull,capacityMessage=localText(capacityFull?"Point limit reached. Archive another project to continue this line.":"Device storage reserve reached. Export and manage stored data before continuing."),storageMessage=localText("Export or optimize survey data before recording more points."),gateMessage=localText("Measurement actions unlock when all field conditions pass."),button=(id,label,kind,disabled)=>({id,label:localText(label),kind,disabled:Boolean(disabled)});let buttons,reason=null,resume=null;if(!project){buttons=[button("choose-project","Choose project","primary",false)];reason=tr("ui.no_project_hint");}else if(!line){const start=button("start-line","Start line","primary",!fixIsUsable(l.current_fix)||capacityFull||storageLow);buttons=[start,button("object-point","Object point","secondary",blocked)];if(project.line_count||project.point_count)buttons.push(button("undo-last","Undo last point","danger ghost",false));if(blocked)reason=capacityFull?capacityMessage:storageLow?storageMessage:gateMessage;if(!start.disabled&&!measurementApproved(l)&&!progress.active)reason=tr("ui.start_line_route_hint");}else{buttons=[button("add-vertex","Add line point","primary",blocked||paused),button("object-point","Object point","secondary",blocked||paused),button("line-state",paused?"Resume":"Pause","secondary",paused&&(capacityFull||storageLow)),button("finish-line","Finish line","danger",false),button("undo-last","Undo last point","danger ghost",false)];if(blocked||paused)reason=capacityFull?capacityMessage:storageLow?storageMessage:paused&&line.pause_reason==="capacity_limit"?capacityMessage:paused?localText("Resume the line before recording another point."):gateMessage;}if(progress.active){buttons.forEach(item=>{if(!item.kind.split(" ").includes("danger"))item.disabled=true;});const elapsed=measuringNumber(progress.elapsed_sec);resume={hint:elapsed>=60?localText("The measurement has taken more than one minute. Check the antenna view and correction stream."):elapsed>=30?localText("The measurement is still waiting for stable values."):null};}return{key:JSON.stringify([buttons.map(item=>[item.id,item.label,item.kind]),line&&line.id||null]),buttons,reason,resume};}
const MEASURE_ACTIONS={"choose-project":()=>{location.hash="projects";},"start-line":()=>startLine(),"object-point":()=>addAsset(),"undo-last":()=>undoLast(),"add-vertex":()=>addVertex(),"line-state":()=>{const line=(store.state.live||{}).active_line;return lineState(line&&line.state==="paused"?"resume":"pause");},"finish-line":()=>finishLine(store.state.live.active_line)};
const measureCaptureOrigins=new WeakMap();
function measureCaptureObserved(origin,item){if(!origin||!item)return;measureCaptureOrigins.set(item,origin);const activation=statusRefs&&statusRefs.activation;if(!activation)return;if(!activation.origin&&origin.kind===activation.kind&&origin.projectId===activation.project)activation.origin=origin;if(activation.origin===origin&&item.kind!=="running")activation.item=item;}
async function measureActivate(id,event){
const refs=statusRefs,live=store.state.live||{},project=(live.active_project||{}).id||null,boot=(live.system||{}).boot_id,path=currentRoute().path,button=event.currentTarget,previous=feedbackItems.find(item=>item.key==="capture"),kind=({"start-line":"start_line","object-point":"add_asset","add-vertex":"add_vertex","finish-line":"finish","undo-last":"undo","line-state":(live.active_line||{}).state==="paused"?"resume":"pause"})[id];
if(!kind)return MEASURE_ACTIONS[id](event);
const activation=refs.activation={project,kind,origin:null,item:null,invalid:false},valid=()=>!leavingDocument&&!refs.signal.aborted&&statusRefs===refs&&activeController&&activeController.signal===refs.signal&&currentRoute().path===path&&((store.state.live||{}).active_project||{}).id===project&&((store.state.live||{}).system||{}).boot_id===boot&&!document.hidden&&navigator.onLine!==false&&!restartHoldActive(),invalidate=()=>{if(!valid())activation.invalid=true;},unsubscribe=store.subscribe(invalidate);
document.addEventListener("visibilitychange",invalidate);addEventListener("offline",invalidate);
try{await MEASURE_ACTIONS[id](event);await Promise.all([...pendingSheetSteps]);if(!valid()||activation.invalid||!activation.origin||!activation.item||activation.item===previous)return;await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const node=[...refs.capture.children].find(node=>node.captureItem===activation.item),focus=document.activeElement,nav=$("mobile-nav"),limit=getComputedStyle(nav).display==="none"?innerHeight:nav.getBoundingClientRect().top;
if(!valid()||activation.invalid||refs.activation!==activation||feedbackItems.find(item=>item.key==="capture")!==activation.item||measureCaptureOrigins.get(activation.item)!==activation.origin||!node||!node.isConnected||overlay.querySelector("dialog[open]")||focus!==document.body&&focus!==button||$("shell-bottom").dataset.placement!=="flow")return;
const rect=node.getBoundingClientRect();if(rect.top<document.querySelector(".app-header").getBoundingClientRect().bottom||rect.bottom>limit)node.scrollIntoView({block:"nearest",behavior:"auto"});
}finally{unsubscribe();document.removeEventListener("visibilitychange",invalidate);removeEventListener("offline",invalidate);if(refs.activation===activation)delete refs.activation;}
}
let measurementCancelPending=false;
function renderMeasurementResume(bar,resume){
let block=bar.querySelector(":scope > .measurement-resume");const live=store.state.live||{},owner=statusRefs,identity=JSON.stringify([(live.active_project||{}).id,(live.system||{}).boot_id]);
if(block&&(resume===null||block.resumeIdentity!==identity)){const focused=block.contains(document.activeElement);block.resumeView.dispose();block.remove();block=null;if(focused&&resume===null)bar.querySelector("button:not([disabled])")?.focus();}
if(resume===null)return;
if(!block){const cancel=ui.button("danger",{label:localText("Cancel measurement"),signal:owner.signal,onActivate:async event=>{const button=event.currentTarget;if(measurementCancelPending||statusRefs!==owner||owner.signal.aborted||!block.isConnected||block.resumeIdentity!==JSON.stringify([((store.state.live||{}).active_project||{}).id,((store.state.live||{}).system||{}).boot_id])||!((store.state.live||{}).measurement_progress||{}).active)return;measurementCancelPending=true;button.disabled=true;try{await trackingAction("cancel_measurement");}catch(error){showError(error);}finally{measurementCancelPending=false;}}});cancel.setAttribute("data-measurement-cancel","");const view=measurementProgressView({signal:owner.signal,compact:true,cancel});block=view.node;block.classList.add("measurement-resume");block.resumeIdentity=identity;block.resumeView=view;block.resumeCancel=cancel;block.prepend(h("b",{class:"resume-title",text:"Measurement running"}));bar.prepend(block);}
const lost=transportLost();block.resumeView.update(live,{hint:resume.hint,stale:lost});block.resumeCancel.update({disabled:measurementCancelPending||lost,reason:measurementCancelPending?localText("Cancelling measurement …"):lost?liveLostText(liveView(livePollIntervalMs(MEASURE_ROUTE)).age).action:""});
}
function renderReceiverLive(box,live){const rtcm=live.rtcm||{},network=live.network||{},fix=live.current_fix||{},wifiError=network.last_wifi_error,wifiMessage=wifiErrorText(wifiError),rows=[["Correction stream",`${rtcm.mount||"—"} · ${(rtcm.msm||[]).join(" / ")||"—"}`],["Correction age",fix.correction_age_sec!=null?`${fmt(fix.correction_age_sec,1)} s`:null],["Link latency",rtcm.epoch_age_sec==null?null:`${fmt(rtcm.epoch_age_sec,1)} s`],[tr("ui.gst_output"),gstStateText(live.gnss_accuracy)+(fix.pending_gst&&(previousAccuracyExplicit(fix)||!previousAccuracy(fix))?" · "+tr("ui.gst_pending"):"")],["Wi-Fi",wifiError?localText(wifiMessage):network.access_state||"—"]],warning=wifiError?localText("Wi-Fi error: ")+localText(wifiMessage):null,signature=JSON.stringify([rows,warning]);let target=box.querySelector(".receiver-live");if(!target){target=h("div",{class:"receiver-live"});box.prepend(target);}if(target.dataset.signature===signature)return;target.dataset.signature=signature;replace(target,rows.map(([label,value])=>dataRow(label,value)),warning?h("div",{class:"notice warn",text:warning}):[]);}
function measureLiveBinding(live){updateStatus(live);const details=statusRefs&&statusRefs.diagnostics&&statusRefs.diagnostics.closest("details");if(details&&details.open&&Date.now()-statusDetailsUpdatedAt>=30000)refreshStatusDetails(statusRefs.mode);}
function frameDiffersNotice(info,rerender){if(!info||info.kind!=="differs")return [];const dismiss=()=>{dismissFrameSuggestion({reference_frame:info.frame,reference_frame_epoch:info.epoch});rerender();};return [h("div",{class:"notice warn","data-notice":"frame-differs"},h("p",{textRaw:frameDiffersText(info)}),h("div",{class:"inline-actions"},h("a",{class:"btn secondary",href:"/#"+routeHash("field-setup",{focus:"frame"}),text:tr("ui.frame_reminder_open")}),iconButton(tr("ui.frame_suggestion_dismiss"),dismiss,"secondary")))];}

function tickFreshness(now){if(document.hidden)return;const t=now??performance.now(),path=currentRoute().path,live=store.state.live,view=liveView(livePollIntervalMs(path),t);if(live){if($("live-state").dataset.link!==pillState(view,live))updateGlobalStatus(live);}if(onMeasureScreen()){if(live&&(view.link==="lost")!==Boolean(statusRefs.lost))updateStatus(live);else applyLiveFreshness(live,t);}liveDialogChecks.forEach(check=>check());const status=onMeasureScreen()&&statusRefs,lost=liveFailure||view.link==="lost",key=lost?"lost":status?(live||statusRefs.lost?heroAnnouncementKey(statusRefs.hero.className):null):live?"connected":null,text=status&&(statusRefs.lost||!lost)?statusRefs.title.textContent+". "+statusRefs.subtitle.textContent:lost?liveLostText(view.age).title:tr("ui.live_restored");const line=(live||{}).active_line,due=key==="blocked"&&capacityHeroDue;if(due)capacityHeroDue=null;if(due&&line?.id===due&&line.pause_reason==="capacity_limit"&&statusRefs.capacityHero&&feedbackItems.some(item=>item.key==="capacity"))announcedKey=key;else flushAnnouncement(key,text,t);}
async function startLine(){
capacityAudioPrime();const refs=statusRefs,project=((store.state.live||{}).active_project||{}).id;if(!refs)return;const preferred=localStorage.getItem("rtk-recording-mode")||"survey";
const life=pageLife(refs.mode),run=life.signal,doc=pageLife();try{
const values=await ui.sheet({signal:run,title:localText("Start a new line"),fields:[
{name:"name",label:"Line name",required:true,placeholder:"e.g. Water line 01",maxLength:80},
{name:"recording_mode",label:"Recording mode",type:"select",value:preferred,
options:[{value:"survey",label:localText("Survey — accepted precision points only")},
{value:"route",label:localText("Route — preserve every valid position")}]},
{name:"auto_distance_m",label:"Automatic point distance (m)",type:"number",value:"1",
required:true,inputMode:"decimal",min:"0",max:"100",step:"0.01",
validate:value=>Number(value)===0||(Number(value)>=.2&&Number(value)<=100),
validationMessage:"Enter 0 or a distance between 0.2 and 100 metres.",
help:value=>capacityStartHint(store.state.live,value)},
{name:"material",label:"Material",value:"PE",maxLength:40},
{name:"diameter_mm",label:"Diameter (mm)",type:"number",value:"32",
inputMode:"decimal",min:"0.1",max:"10000",step:"0.1"},
{name:"burial_depth_m",label:"Burial depth (m)",type:"number",
inputMode:"decimal",min:"0",max:"100",step:"0.01"}],submit:"Start recording",requiresFix:true,
submitGuard:(live,form)=>startLineVerdict(live,form.elements.recording_mode.value)}).result;
if(!values)return;
localStorage.setItem("rtk-recording-mode",values.recording_mode);
const payload={name:values.name,recording_mode:values.recording_mode,
auto_distance_m:Number(values.auto_distance_m),properties:{material:values.material,
diameter_mm:values.diameter_mm?Number(values.diameter_mm):null,
burial_depth_m:values.burial_depth_m?Number(values.burial_depth_m):null}};
const same=()=>!run.aborted&&measureOwned(refs)&&!(store.state.live||{}).active_line&&((store.state.live||{}).active_project||{}).id===project,reach=capacityReachEstimate((store.state.live||{}).capacity,payload.auto_distance_m,null);
if(!same())return;
if(reach!=null&&reach<CAPACITY_CONFIRM_BELOW_M){let archive=false;const offer=ui.button("text",{label:tr("field.cap_offer_archive"),signal:run,onActivate:()=>{archive=true;question.close();}}),question=ui.sheet({signal:run,title:tr("field.cap_confirm_title",null,{reach:capacityReachText(reach)}),submit:tr("field.cap_confirm_start"),content:[offer]}),go=await question.result;if(archive){if(same())chooseCapacityProject({exclude:project});return;}if(!go)return;}
if(!same()||captureLocked())return;
await captureAction("start_line",tr("ui.capture_starting_line"),requestId=>{const body=Object.assign({},payload,{request_id:requestId});const fence=fieldFence(same);return values.recording_mode==="route"?trackingAction("start_line",body,undefined,fence):measuredAction("start_line",body,fence);},()=>doc.signal.aborted?null:{kind:"ok",text:"Line recording started",ttl:FEEDBACK_SUCCESS_MS},run,doc.signal);
}finally{life.abort();doc.abort();}
}
async function addVertex(){await captureAction("add_vertex",tr("ui.capture_saving_vertex"),requestId=>measuredAction("add_vertex",{request_id:requestId}),(result,requestId)=>capturedPointSpec(localText("Line point saved"),ownCandidate(store.state.live||{},requestId)));}
async function lineState(action){const paused=action==="pause";await captureAction(action,paused?tr("ui.capture_pausing"):tr("ui.capture_resuming"),()=>trackingAction(action),()=>({kind:"ok",text:paused?tr("ui.line_paused"):tr("ui.line_resumed"),ttl:FEEDBACK_SUCCESS_MS}));}
async function finishLine(line){const accepted=await ui.sheet({title:localText("Finish line"),description:capacityText("{name} · {points} · {length} m. Recording cannot be resumed after finishing.",{name:line.name,points:quantity(line.vertex_count,"line point","line points"),length:fmt(line.length_m,1)}),submit:"Finish line",danger:true}).result;if(!accepted)return;await captureAction("finish",tr("ui.capture_finishing"),()=>trackingAction("finish"),()=>({kind:"ok",text:"Line finished",ttl:FEEDBACK_SUCCESS_MS}));}
async function undoLast(){const live=store.state.live||{};if((live.measurement_progress||{}).active){showError(new Error("Wait for the current measurement to finish or cancel it first."));return;}if(captureLocked())return;let candidate=live.undo_candidate;if(!candidate){try{candidate=(await fetchLiveOnce()).undo_candidate;}catch(error){showError(error);return;}}if(!candidate){showFeedback({key:"capture",kind:"info",text:tr("ui.undo_nothing"),ttl:FEEDBACK_SUCCESS_MS});return;}const description=capacityText(candidate.kind==="asset"?"Remove object point “{label}”?":"Remove line point “{label}”?",{label:candidate.label}),accepted=await ui.sheet({title:localText("Undo last point"),description,submit:"Undo last point",danger:true}).result;if(!accepted)return;await captureAction("undo",tr("ui.capture_undoing"),()=>trackingAction("undo",{expect:undoIdentity(candidate)}),()=>({kind:"ok",text:capacityText("{label} removed",{label:candidate.label}),ttl:FEEDBACK_SUCCESS_MS}));}
async function addAsset(){
const types=["tap","valve","hydrant","branch","transition","control","tree","repair","line_start","line_end","other"],owner=new AbortController(),typeInput=h("input",{type:"hidden",name:"object_type",value:"tap"}),chips=ui.segmented({label:localText("Type"),value:"tap",options:types.map(value=>({value,label:tr("asset."+value,value)})),signal:owner.signal,onChange:value=>{typeInput.value=value;}}),name=h("input",{name:"name",maxLength:80,placeholder:localText("Optional")}),hint=h("small",{text:"Optional"}),note=h("textarea",{name:"note",maxLength:500}),association=h("input",{type:"checkbox",name:"link_to_active_line",checked:true});let nameTimer=0,sequence=0;chips.classList.add("chip-grid");
name.addEventListener("input",()=>{clearTimeout(nameTimer);const value=name.value.trim(),current=++sequence;if(!value){hint.textContent=localText("Optional");return;}hint.textContent=localText("Checking …");nameTimer=setTimeout(async()=>{try{const result=await api.json("/api/tracking?view=name_check&kind=point&name="+encodeURIComponent(value),{signal:owner.signal});if(current===sequence)hint.textContent=result.available?localText("Available"):capacityText("Already used: {name}",{name:result.existing||value});}catch(_){if(!owner.signal.aborted)hint.textContent="";}},300);});
const dialog=ui.sheet({className:"asset-sheet",title:localText("Set object point"),submit:"Save point",requiresFix:true,signal:owner.signal,content:[h("label",{class:"field"},h("span",{text:"Type"}),typeInput,chips),h("label",{class:"field"},h("span",{text:"Name"}),name,hint),h("details",{class:"sheet-more"},h("summary",{text:"More"}),h("label",{class:"field"},h("span",{text:"Note"}),note),h("label",{class:"check-field"},association,h("span",{text:"Associate with active line"})))]});dialog.addEventListener("close",()=>{clearTimeout(nameTimer);owner.abort();},{once:true});if(await dialog.result===null)return;const values={object_type:typeInput.value,name:name.value.trim(),note:note.value.trim(),link_to_active_line:association.checked};await captureAction("add_asset",tr("ui.capture_saving_asset"),requestId=>measuredAction("add_asset",Object.assign({},values,{request_id:requestId})),(result,requestId)=>capturedPointSpec(localText("Object point saved"),ownCandidate(store.state.live||{},requestId)));
}
const whyText=(key,values)=>trText("ui.why_"+key,key,values);
const WHY_STEPS=Object.freeze(["app","receiver","wifi","caster","corrections","accuracy"]);
const WHY_ROW_STEP=Object.freeze({fix:"accuracy",corrections:"corrections",accuracy:"accuracy",satellites:"receiver",gst:"accuracy",position:"receiver",other:"accuracy"});
function whyNotSteps(live,view,status=null){
const l=live||{},v=view||{link:"connecting",age:null},fix=l.current_fix||{},net=l.network||{},setup=net.net_mode==="AP_SETUP",recovery=net.net_mode==="AP_RECOVERY",hotspot=setup||recovery,access=net.access_state,wifiPending=["CONNECTING","RECOVERY","SETUP"].includes(access),link=l.link||{},rtcm=l.rtcm||{},dark=!live||v.link==="lost",stale=!dark&&fixIsStale(l.current_fix),stats=!dark&&status&&status.stats||{},quality=l.current_quality&&typeof l.current_quality==="object"?l.current_quality:null,limits=quality&&quality.limits||{},accuracy=displayAccuracy(fix),previous=previousAccuracy(fix),late=previousAccuracyExplicit(fix),cause=dark?null:correctionsCause(l),noData=whyText("no_data"),join=items=>items.filter(value=>typeof value==="string"&&value!=="").join(" · "),num=(value,key)=>Number.isFinite(value)&&value>=0?tr(key,"{seconds} s",{seconds:fmt(value,1),attempt:value}):null,unknown=id=>[id,"unknown",noData],wifiAction={label:tr("ui.cause_action_wifi"),routeKey:"wifi"},seconds=ms=>ms==null?"—":Math.round(ms/1000);
const rows=[
["app",dark?"fail":v.link==="live"?"ok":"warn",dark?liveLostText(v.age).title:v.link==="connecting"?whyText("connecting"):freshnessText(v.age,null)],
dark?unknown("receiver"):["receiver",link.receiver==="silent"||stale?"fail":link.receiver==="unknown"?"warn":"ok",link.receiver==="silent"?whyText("uart_silent",{seconds:seconds(link.uart_silence_ms)}):stale?whyText("no_gga",{seconds:seconds(fix.fix_age_ms)}):link.receiver==="unknown"?whyText("receiver_unknown"):fixLabel(fix)],
dark||!l.network?unknown("wifi"):["wifi",setup?"off":access==="ONLINE"&&!recovery?"ok":wifiPending?"warn":"unknown",setup?whyText("wifi_setup"):recovery?wifiErrorText(net.last_wifi_error)||tr("why.recovery"):access==="ONLINE"?whyText("wifi_online"):access==="SETUP"?whyText("wifi_setup"):wifiErrorText(net.last_wifi_error)||whyText("wifi_connecting"),wifiPending?wifiAction:null],
dark||!l.network?unknown("caster"):cause?["caster",cause.state,cause.text,cause.action]:["caster",net.ntrip_state==="streaming"?"ok":"unknown",net.ntrip_state==="streaming"?whyText("caster_ok"):whyText("caster_connecting")],
dark||stale||!l.network?unknown("corrections"):["corrections",link.corrections==="off"||cause&&cause.id==="switched_off"?"off":cause?"unknown":link.corrections==="stale"?"warn":fix.correction_age_sec==null?"unknown":"ok",cause?whyText("corrections_none"):link.corrections==="stale"?whyText("corrections_late",{seconds:fmt(rtcm.epoch_age_sec,1)}):fix.correction_age_sec==null?whyText("corrections_age_unknown"):""],
dark||stale?unknown("accuracy"):["accuracy",late||fix.pending_gst&&!previous||(l.gnss_accuracy||{}).state!=="receiving"?"warn":"ok",late?tr("measure.accuracy_previous"):fix.pending_gst&&!previous?tr("ui.gst_pending"):(l.gnss_accuracy||{}).state!=="receiving"?tr("ui.gst_output")+": "+gstStateText(l.gnss_accuracy):""]
];
const details=["",join([num(fix.fix_age_ms==null?null:fix.fix_age_ms/1000,"ui.freshness_fix_age"),fix.sats==null?null:quantity(fix.sats,"satellite","satellites")]),hotspot?"":join([stats.wifi_ssid_active,Number.isFinite((l.board||{}).wifi_rssi)?l.board.wifi_rssi+" dBm":null]),join([rtcm.mount,net.last_ntrip_error_code?ntripErrorText(net.last_ntrip_error_code):null,net.last_ntrip_error_code&&stats.last_ntrip_error!=="N/A"?stats.last_ntrip_error:null,net.last_ntrip_error_code&&stats.ntrip_backoff_sec>0?num(stats.ntrip_backoff_sec,"why.retry"):null,num(net.ntrip_error_age_sec,"why.error_age"),num(net.ntrip_attempt,"why.attempt")]),join([num(fix.correction_age_sec,"why.gga_age"),Number.isFinite(limits.max_correction_age_sec)?tr("ui.gate_max",null,{value:fmt(limits.max_correction_age_sec,1)+" s"}):null,num(rtcm.epoch_age_sec,"why.epoch_age")]),l.current_fix?`${fixLabel(fix)} · H ${fmt(accuracyValue(accuracy.horizontal_sigma_m),3)} m · V ${fmt(accuracyValue(accuracy.altitude_sigma_m),3)} m`:""];
const failures=dark||stale?[]:gateRows(l).filter(row=>row.state==="fail");
return rows.map(([id,state,text,action],index)=>{const mine=failures.filter(row=>WHY_ROW_STEP[row.id]===id);if(mine.length){state=state==="fail"||mine.some(row=>row.id!=="other")||quality?"fail":"warn";text=join([mine.flatMap(row=>row.reasonTexts).join(" · "),text]);}const detail=details[index];return{id,state,text,action:action||null,detail:dark?(live&&detail?trText("why.last",null,{value:detail}):""):detail};});
}
function whyNotCause(steps){return steps.findIndex(step=>step.state==="fail");}
function whyDisclosure({signal}){
const list=ui.stepList([]),causeText=h("p"),hint=h("p"),cause=ui.card({content:causeText}),go=route=>{if(!signal.aborted)shell.navigate(route);},button=(label,route)=>ui.button("secondary",{label,signal,onActivate:()=>go(typeof route==="function"?route():route)}),connections=button(tr("field.why_connections"),HELP_ROUTES.corrections),log=button(tr("ui.log"),"device/diagnostics/log"),diagnostics=button(tr("ui.cause_action_diagnostics"),()=>correctionsCause(store.state.live)?"device/diagnostics/rtcm":HELP_ROUTES.diagnostics);
cause.classList.add("why-cause");
let status=null,timer=0,request=null,open=false,last=-Infinity,gone=false;
const allowed=()=>open&&!signal.aborted&&!leavingDocument&&!document.hidden&&navigator.onLine!==false&&!restartHoldActive()&&liveView(livePollIntervalMs(MEASURE_ROUTE)).link!=="lost";
const pause=()=>{clearTimeout(timer);timer=0;request?.abort();request=null;status=null;};
const box=ui.disclosure({title:tr("shell.why"),signal,content:[list,cause,hint,connections,log,diagnostics],onToggle:value=>{open=value;render();}});
const render=()=>{
if(signal.aborted||leavingDocument)return;if(!allowed())pause();
const live=store.state.live,steps=whyNotSteps(live,liveView(livePollIntervalMs(MEASURE_ROUTE)),status),primary=WHY_ROW_STEP[gatePrimaryRow(live)?.id],item=steps.find(step=>step.state==="fail"&&step.id===primary)||steps[whyNotCause(steps)],ready=!item&&measurementApproved(live);
list.update({steps:steps.map(step=>({id:step.id,state:step.state==="fail"?"fail":step.state==="ok"?"done":"pending",markState:step.state==="unknown"?"na":step.state,title:tr("ui.why_step_"+step.id,step.id),detail:(step.state==="unknown"?"? ":"")+[step.text,step.detail].filter(Boolean).join(" · ")})),activeId:item&&item.id});
const text=item?item.text+(item.detail?" · "+item.detail:""):"";if(causeText.textContent!==text)causeText.textContent=text;cause.toggleAttribute("hidden",!item);if(open&&!document.hidden&&!gone){const wait=whyWaitHint(item&&item.id!=="app"&&fieldFixCurrent(live)?live:null);if(hint.textContent!==wait.text)hint.textContent=wait.text;hint.toggleAttribute("hidden",!item||wait.kind==="none");}diagnostics.toggleAttribute("hidden",!steps.some(step=>step.action&&step.action.routeKey==="diagnostics"));
const count=status&&status.log_counts&&status.log_counts.error;log.update({label:Number.isInteger(count)&&count>=0?tr("why.log_count",null,{count}):tr("ui.log")});
box.update({title:ready?tr("why.summary_ready",null,{count:steps.filter(step=>step.state!=="unknown").length}):tr("shell.why"),sub:item?tr("kit.cause")+": "+tr("ui.why_step_"+item.id,item.id):""});
if(allowed()&&!request&&!timer)refresh();
};
const refresh=async()=>{
timer=0;if(!allowed()||request)return;const wait=last+5000-performance.now();if(wait>0){timer=setTimeout(refresh,wait);return;}
const read=request=new AbortController();last=performance.now();
try{const data=await api.json("/status",{signal:read.signal,timeout:5000});if(request===read&&allowed()){status=data;render();}}
catch(error){if(request===read&&error.name!=="AbortError")status=null;}
finally{if(request===read){request=null;if(allowed())timer=setTimeout(refresh,5000);}}
};
liveDialogChecks.add(render);signal.addEventListener("abort",()=>{pause();liveDialogChecks.delete(render);},{once:true});for(const name of ["online","offline"])addEventListener(name,render,{signal});document.addEventListener("visibilitychange",render,{signal});addEventListener("pagehide",()=>{gone=true;},{signal});addEventListener("pageshow",()=>{gone=false;},{signal});
return{node:box,update:render,setOpen(value,focus){open=value;box.update({open:value});render();if(focus)box.summary.focus({preventScroll:true});},isOpen:()=>open};
}
const WAIT_BACKLOG_FACTOR=2,WAIT_RETRY_ONLY=["not_all_samples_rtk_fixed","not_all_samples_have_gst","horizontal_spread_too_high"];
function whyWaitHint(live){const l=live||{},fail=gatePrimaryRow(l),none={kind:"none",text:""};if(!fail||fixIsStale(l.current_fix)||!l.current_quality||!l.active_project||fieldActionModel(l).reason!==fail.label)return none;const cause=correctionsCause(l),age=(l.current_fix||{}).correction_age_sec,rows=gateRows(l).filter(row=>row.state==="fail"),gst=(l.gnss_accuracy||{}).state;return cause||rows.some(row=>row.id==="corrections")&&age>WAIT_BACKLOG_FACTOR*(l.current_quality.limits||{}).max_correction_age_sec?{kind:"rarely",text:cause?cause.short:tr("why.wait_rarely",null,{age:fmt(age,0)})}:rows.every(row=>row.id!=="other"&&row.reasons.every(code=>!WAIT_RETRY_ONLY.includes(code)&&(code!=="gst_required"||gst!=="uart_error")))&&["ok","stale"].includes((l.link||{}).corrections)?{kind:"helps",text:tr("why.wait_helps",null,{condition:fail.label})}:none;}
const SESSION_MAP_LIMIT=128,SESSION_CONTEXT_LIMIT=8;
function sessionSurveyBuffer(){
let scope=null,boot=null,epoch=null,revision=null,entries=[],lastFix=null,lastLive=null,activeLine=null,pointCount=null,lineCount=null,retired=[];
const valid=c=>Array.isArray(c)&&c.length===3&&c.every(Number.isSafeInteger)&&Math.abs(c[0])<=180e8&&Math.abs(c[1])<=90e8;
return {
observe(live){
if(!live||live===lastLive)return;
lastLive=live;
const project=live.active_project,candidate=live.undo_candidate,line=live.active_line;
const epochNow=candidate?.inventory_epoch||epoch,bootNow=live.system?.boot_id||null;
const context=JSON.stringify([bootNow,epochNow]);
if(retired.includes(context))return;
if(scope!==null&&boot===bootNow&&epoch===epochNow&&Number.isSafeInteger(revision)&&Number.isSafeInteger(live.revision)&&live.revision<revision)return;
if(scope!==null&&(boot!==bootNow||epoch!==epochNow)){
retired.push(JSON.stringify([boot,epoch]));
if(retired.length>SESSION_CONTEXT_LIMIT)retired.shift();
}
const next=JSON.stringify([bootNow,project?.id||null,epochNow]);
if(scope!==next){scope=next;entries=[];lastFix=null;revision=null;pointCount=null;lineCount=null;}
boot=bootNow;epoch=epochNow;activeLine=line?.id||null;
const fix=fixLonLat(live.current_fix);
if(fix&&fix.every(Number.isFinite)&&Math.abs(fix[0])<=180&&Math.abs(fix[1])<=90)lastFix=Object.assign({},live.current_fix);
if(!project){entries=[];return;}
const known=candidate&&Number.isSafeInteger(candidate.record_order);
if(known)entries=entries.filter(e=>e.order<=candidate.record_order||e.kind==="vertex"&&e.line!==line?.id);
else if(!candidate&&!project.line_count&&!project.point_count)entries=[];
if(pointCount!==null&&project.point_count<pointCount)entries=entries.filter(e=>e.kind!=="asset"||e.order===candidate?.record_order);
if(lineCount!==null&&project.line_count<lineCount)entries=entries.filter(e=>e.kind!=="vertex"||e.line===line?.id);
pointCount=project.point_count;lineCount=project.line_count;
revision=live.revision;
if(line)entries=entries.filter(e=>e.kind!=="vertex"||e.line!==line.id||e.index<=line.vertex_count);
if(known&&valid(candidate.coordinate)&&!entries.some(e=>e.order===candidate.record_order)){
entries.push({order:candidate.record_order,kind:candidate.kind,line:candidate.line_id,index:candidate.index,
coordinate:candidate.coordinate.slice(),label:String(candidate.label||"").slice(0,160)});
if(entries.length>SESSION_MAP_LIMIT)entries=entries.slice(-SESSION_MAP_LIMIT);
}
},
view(){return {entries:entries.slice(),fix:lastFix,activeLine};},
resetConnection(){
scope=boot=epoch=revision=lastFix=activeLine=pointCount=lineCount=null;entries=[];retired=[];
}
};
}
const sessionSurvey=sessionSurveyBuffer();
store.subscribe(state=>sessionSurvey.observe(state.live));
function sessionMapCard(){
return h("section",{class:"tool-card session-map","data-field-map":"session"},
h("h2",{},h("span",{text:tr("field.map")}),h("small",{class:"session-map-count"})),
h("p",{class:"session-map-state"}),h("div",{class:"session-map-canvas"}),
h("div",{class:"session-map-tools"}));
}
function renderSessionMap(live,now){
const card=statusRefs&&statusRefs.sessionMap;if(!card||!live)return;
const data=sessionSurvey.view(),count=card.querySelector(".session-map-count"),state=card.querySelector(".session-map-state"),age=liveView(livePollIntervalMs(MEASURE_ROUTE),now),stale=age.link!=="live"||!live.current_fix||fixIsStale(live.current_fix);
const countText=quantity(data.entries.length,"point","points");if(count.textContent!==countText)count.textContent=countText;
if(card.dataset.stale!==String(stale))card.dataset.stale=String(stale);
const stateText=stale?tr("ui.session_map_stale"):tr("ui.session_map_current");if(state.textContent!==stateText)state.textContent=stateText;
const signature=JSON.stringify([data.entries,data.fix&&fixLonLat(data.fix),stale,data.activeLine]);
if(card.dataset.signature===signature)return;
card.dataset.signature=signature;
const active=data.activeLine,vertices=data.entries.filter(e=>e.kind==="vertex"&&e.line===active),lines=[];
let previous=null,part=null;
vertices.forEach(e=>{if(previous&&e.index===previous.index+1){if(!part){part={id:"session-"+previous.order,name:tr("ui.session_map_line"),coordinates:[previous.coordinate],vertex_count:0};lines.push(part);}part.coordinates.push(e.coordinate);part.vertex_count=part.coordinates.length;}else part=null;previous=e;});
const points=data.entries.filter(e=>e.kind!=="vertex").map(e=>({id:"session-"+e.order,name:e.label,type:"other",coordinate:e.coordinate})),extent=data.entries.map(e=>e.coordinate.slice(0,2));
const here=fixLonLat(data.fix);if(here)extent.push(here.map(v=>Math.round(v*1e8)));
const svg=mapSvg({lines,points},data.fix,{extent,layers:(world,project)=>{
data.entries.filter(e=>e.kind==="vertex").forEach(e=>{const pos=project(e.coordinate),dot=document.createElementNS("http://www.w3.org/2000/svg","circle");dot.setAttribute("cx",pos[0]);dot.setAttribute("cy",pos[1]);dot.setAttribute("r",5);dot.setAttribute("class","session-map-vertex");world.append(dot);});
}}),canvas=card.querySelector(".session-map-canvas"),tools=card.querySelector(".session-map-tools");
replace(canvas,svg);replace(tools);
if(!svg.mapWorld){replace(canvas,h("p",{class:"muted",text:tr("ui.session_map_empty") }));return;}
svg.setAttribute("aria-label",tr("ui.session_map_accessible"));
svg.querySelectorAll('[role="button"]').forEach(node=>{node.removeAttribute("role");node.removeAttribute("tabindex");});
svg.setStale(stale);
const view=card.mapView||(card.mapView={zoom:1,panX:0,panY:0}),apply=()=>{svg.mapWorld.style.transform=`translate(${view.panX}px,${view.panY}px) scale(${view.zoom})`;svg.scaleText.textContent=fmt(svg.scaleMetres/view.zoom,view.zoom===1?0:1)+" m";};
bindMapGestures(svg,view,apply);
tools.append(iconButton(tr("ui.session_map_fit"),()=>{view.zoom=1;view.panX=view.panY=0;apply();},"secondary"));apply();
}

function mountSessionMap(host,signal){
const card=sessionMapCard();statusRefs.sessionMap=card;host.append(card);
const refresh=live=>renderSessionMap(live),tick=()=>renderSessionMap(store.state.live);
bindLive(signal,refresh);liveDialogChecks.add(tick);
signal.addEventListener("abort",()=>liveDialogChecks.delete(tick),{once:true});
if(store.state.live)renderSessionMap(store.state.live);
}
function fieldError(error){const info=rejectionInfo(error);return [info.text,info.reasons.join(" · ")].filter(Boolean).join(" ");}
function showError(error){const info=rejectionInfo(error);showFeedback({key:"action",kind:"critical",text:info.text,reasons:info.reasons});}
function showSuccess(message){showFeedback({key:"action",kind:"ok",text:message,ttl:FEEDBACK_SUCCESS_MS});}
function showWarning(message,key){showFeedback({key:key||message,kind:"warn",text:message});}
function legacySkippedText(result){const count=Number(result&&result.legacy_values_skipped)||0;if(count<=0)return null;return count===1?tr("ui.legacy_value_skipped"):tr("ui.legacy_values_skipped",null,{count});}
function reportLegacySkipped(result){const message=legacySkippedText(result);if(message)showWarning(message,"legacy");return result;}
const FEEDBACK_RANK=Object.freeze({critical:4,warn:3,running:2,ok:1,info:1}),FEEDBACK_LIMIT=Object.freeze({capture:2,dock:3}),FEEDBACK_SUCCESS_MS=4000,FEEDBACK_UNDO_MS=6000,FEEDBACK_NOTICE_MS=10000;
let feedbackItems=[],feedbackTimer=0,feedbackRoutePath=null;
function feedbackUpsert(items,spec,now){const key=spec.key||spec.text;return [...items.filter(item=>item.key!==key),{key,kind:spec.kind||"info",text:spec.text,reasons:spec.reasons||[],actions:spec.actions||[],quietOnMeasure:Boolean(spec.quietOnMeasure),...(spec.record?{record:spec.record}:{}),at:now,expires:spec.ttl?now+spec.ttl:null}];}
function feedbackVisible(items,slot,now){const active=items.filter(item=>!(item.expires!=null&&item.expires<=now)&&!(slot==="capture"&&item.quietOnMeasure)),own=active.find(item=>item.key==="capture"),maintenance=active.find(item=>item.key==="maintenance"&&item.kind==="running"),reserved=[own,maintenance].filter(Boolean),rest=active.map((item,index)=>({item,index})).filter(entry=>!reserved.includes(entry.item)).sort((a,b)=>(FEEDBACK_RANK[b.item.kind]||0)-(FEEDBACK_RANK[a.item.kind]||0)||b.item.at-a.item.at||b.index-a.index).map(entry=>entry.item);return [...reserved,...rest.slice(0,FEEDBACK_LIMIT[slot]-reserved.length)];}
function feedbackNextExpiry(items,now){const next=items.map(item=>item.expires).filter(value=>value!=null&&value>now);return next.length?Math.min(...next):null;}
function onMeasureScreen(){return ["measure","why"].includes(currentRoute().view)&&Boolean(statusRefs&&statusRefs.actions&&statusRefs.actions.isConnected&&statusRefs.capture&&statusRefs.capture.isConnected);}
function feedbackNode(item){if(item.key==="capture"&&onMeasureScreen())return measureCaptureNode(item);const actions=item.actions.map(action=>{const button=iconButton(action.label,action.run,action.kind||"secondary");if(action.write)button.setAttribute("data-feedback-write","");return button;});if(item.kind!=="running"){const dismiss=iconButton(tr("ui.feedback_dismiss"),()=>dismissFeedback(item.key),"ghost");dismiss.setAttribute("data-feedback-dismiss","");actions.push(dismiss);}const body=[h("p",{class:"feedback-text"},text(item.text))];if(item.reasons.length)body.push(h("ul",{class:"feedback-reasons"},item.reasons.map(reason=>h("li",{},text(reason)))));if(actions.length)body.push(h("div",{class:"feedback-actions"},actions));return h("div",{class:"feedback-item "+item.kind,"data-key":item.key,"aria-busy":item.kind==="running"?"true":null},h("span",{class:"feedback-symbol","aria-hidden":"true",textRaw:({ok:"✓",warn:"!",critical:"×",running:"…",info:"i"})[item.kind]||"i"}),h("div",{class:"feedback-body"},body));}
function renderFeedback(now=Date.now()){feedbackItems=feedbackItems.filter(item=>item.expires==null||item.expires>now);shell.renderFeedback(feedbackItems,now);clearTimeout(feedbackTimer);const next=feedbackNextExpiry(feedbackItems,now);feedbackTimer=next==null?0:setTimeout(()=>renderFeedback(),next-now);applyCaptureLock();renderCaptureCountdown(now);}
function feedbackStoreWatch(state){const path=state.route&&state.route.path;if(path===feedbackRoutePath)return;feedbackRoutePath=path;renderFeedback();}
const feedbackStoreSubscription=store.subscribe(feedbackStoreWatch);
function showFeedback(spec,origin){const key=spec.key||spec.text,live=$("rtk-feedback-live");feedbackItems=feedbackUpsert(feedbackItems,spec,Date.now());if(typeof measureCaptureObserved==="function")measureCaptureObserved(origin,feedbackItems.find(item=>item.key===key));if(live)live.textContent=[spec.text,...(spec.reasons||[])].map(localText).join(". ");renderFeedback();return key;}
function dismissFeedback(key){feedbackItems=feedbackItems.filter(item=>item.key!==key);renderFeedback();}
function rejectionInfo(error){const message=error&&error.message||String(error);let text=message,codes=[];if(error&&Array.isArray(error.reasons)){codes=error.reasons;text=localText("Measurement could not be completed.");}else{const match=message.match(/(?:Measurement quality rejected|Not enough valid GNSS samples were received):\s*([^.]*)/),stale=!match&&message.match(/^GNSS position is stale \(no GGA for (\d+) s\)\./);if(match){codes=match[1].split(/,\s*/).filter(Boolean);text=localText("Measurement could not be completed.");}else if(stale)text=tr("ui.measurement_stopped_stale",null,{seconds:Number(stale[1])});}return{text,codes,reasons:codes.map(code=>tr("quality."+code,code.replaceAll("_"," ")))};}
const CAPTURE_TAGGED=Object.freeze(["add_vertex","add_asset","start_line"]),CAPTURE_VERIFY_MS=45000,CAPTURE_VERIFY_STEP_MS=2000;
let captureRun=null;
function captureStrip(){return h("div",{class:"capture-strip",hidden:true});}
function newRequestId(){return "r"+Date.now().toString(36)+Math.random().toString(36).slice(2,8);}
function transportLost(now){return liveView(livePollIntervalMs(currentRoute().path),now).link==="lost";}
function captureLocked(){return Boolean(captureRun)||transportLost();}
function applyCaptureLock(){const locked=captureLocked(),strip=statusRefs&&statusRefs.capture,dock=$("feedback-dock");if(locked&&onMeasureScreen())statusRefs.actions.querySelectorAll(transportLost()?"button:not([data-feedback-dismiss])":"button:not([data-feedback-dismiss]):not([data-measurement-cancel])").forEach(button=>{if(!button.disabled)button.disabled=true;});if(strip)strip.querySelectorAll("button:not([data-feedback-dismiss])").forEach(button=>{if(button.disabled!==locked)button.disabled=locked;});if(dock)dock.querySelectorAll("button[data-feedback-write]").forEach(button=>{if(button.disabled!==locked)button.disabled=locked;});if(onMeasureScreen()&&statusRefs.syncActions)statusRefs.syncActions();}
const captureLockTick=liveDialogChecks.add(applyCaptureLock);
function refreshCaptureBar(){if(onMeasureScreen()&&store.state.live)updateStatus(store.state.live);}
function undoIdentity(candidate){return candidate&&typeof candidate==="object"?{inventory_epoch:candidate.inventory_epoch,kind:candidate.kind,feature_id:candidate.feature_id,index:candidate.index,record_order:candidate.record_order}:null;}
function ownCandidate(live,requestId){const candidate=live&&live.undo_candidate;return requestId&&candidate&&candidate.request_id===requestId?candidate:null;}
function captureFailure(error){const e=error||{},status=e.status;if(e.notEmitted===true)return"not_sent";if(e.name==="ForbiddenError"||e.message==="Session expired")return"refused";if(Number.isInteger(status)&&status>=400&&status<=499)return"refused";if(status===503&&e.code==="survey_loading")return"refused";if(status===507&&e.code==="storage_reserve")return"refused";if(status===507&&e.code==="tracking_storage_failed")return"unclear";return"unknown";}
function measurementCancelled(error){return Boolean(error)&&error.message==="Measurement cancelled."&&(error.code==null||error.code==="invalid_tracking_request");}
async function fetchLiveOnce(timeout){return apiJsonBase("/api/ui/live",{timeout:timeout||5000});}
async function verifyCapture(requestId){const deadline=performance.now()+CAPTURE_VERIFY_MS;for(;;){let remaining=deadline-performance.now();if(remaining<1)return{state:"unclear"};let live=null;try{live=await fetchLiveOnce(Math.min(5000,remaining));}catch(_){live=null;}const candidate=live&&ownCandidate(live,requestId);if(candidate)return{state:"saved",candidate,live};if(live&&!(live.measurement_progress||{}).active)return{state:"unclear"};remaining=deadline-performance.now();if(remaining<1)return{state:"unclear"};await new Promise(resolve=>setTimeout(resolve,Math.min(CAPTURE_VERIFY_STEP_MS,remaining)));}}
const TRACKING_LIVE_KEYS=Object.freeze(["revision","device_time","capacity","persistence","active_project","active_line","undo_candidate"]);
function adoptCheckedLive(live){const current=store.state.live||{};if(!live||Number(current.revision)>Number(live.revision))return;applyTrackingMutation({tracking_live:Object.fromEntries(TRACKING_LIVE_KEYS.filter(key=>key in live).map(key=>[key,live[key]]))});}
function unclearSpec(projectId){return{kind:"warn",text:tr("ui.capture_unclear"),actions:projectId?[{label:tr("ui.capture_open_project"),run:()=>{location.hash="projects/"+encodeURIComponent(projectId);}}]:[]};}
async function undoChangedSpec(){let candidate=null;try{candidate=(await fetchLiveOnce()).undo_candidate;}catch(_){}return{kind:"warn",text:tr("ui.undo_changed"),reasons:candidate&&candidate.label?[candidate.label]:[]};}
async function captureAction(kind,running,run,success,owner,doc){if(captureLocked())return null;const requestId=CAPTURE_TAGGED.includes(kind)?newRequestId():null;captureRun={kind,requestId,projectId:((store.state.live||{}).active_project||{}).id||null};const origin=captureRun;const projectId=captureRun.projectId;applyCaptureLock();showFeedback({key:"capture",kind:"running",text:running},origin);try{const result=await run(requestId);if(result===null){showFeedback({key:"capture",kind:"info",text:tr("ui.capture_cancelled"),ttl:FEEDBACK_SUCCESS_MS},origin);return null;}const spec=success(result,requestId);if(spec)showFeedback(Object.assign({key:"capture"},spec),origin);else dismissFeedback("capture");return result;}catch(error){const failure=doc?.aborted?"not_sent":captureFailure(error);if(failure==="not_sent"){dismissFeedback("capture");return null;}if(failure==="unknown"&&requestId){showFeedback({key:"capture",kind:"running",text:tr("ui.capture_checking")},origin);const check=await verifyCapture(requestId);if(doc?.aborted){dismissFeedback("capture");return null;}if(check.state==="saved"&&!owner?.aborted)adoptCheckedLive(check.live);showFeedback(Object.assign({key:"capture"},check.state==="saved"?capturedPointSpec(tr("ui.capture_confirmed"),check.candidate):unclearSpec(projectId)),origin);}else if(failure!=="refused")showFeedback(Object.assign({key:"capture"},unclearSpec(projectId)),origin);else if(error.status===409&&error.code==="undo_candidate_changed")showFeedback(Object.assign({key:"capture"},await undoChangedSpec()),origin);else{const info=rejectionInfo(error);showFeedback({key:"capture",kind:"critical",text:info.text,reasons:info.reasons},origin);}return null;}finally{captureRun=null;refreshCaptureBar();applyCaptureLock();}}
function captureUndoTarget(candidate,live){const own=undoIdentity(candidate),current=undoIdentity(live&&live.undo_candidate);return Boolean(own&&current)&&JSON.stringify(own)===JSON.stringify(current)&&!((live&&live.measurement_progress)||{}).active;}
function isNdjsonBackup(source){try{const first=JSON.parse(String(source||"").split(/\r?\n/,1)[0]);return!!first&&first.record==="header"&&first.kind==="survey_backup"&&[4,5].includes(first.schema_version);}catch(_){return false;}}
function legacyVerticesText(count){count=Number(count)||0;if(count<=0)return null;return count===1?tr("ui.legacy_vertex"):tr("ui.legacy_vertices",null,{count});}
function positionText(coordinate,legacy){if(!Array.isArray(coordinate)||coordinate.length<2)return null;const degrees=coordToDeg(coordinate),lat=legacy?Number(degrees[1]).toFixed(7):e8Text(coordinate[1]),lon=legacy?Number(degrees[0]).toFixed(7):e8Text(coordinate[0]);return coordinate[2]==null?`${lat} / ${lon}`:`${lat} / ${lon} · ${degrees[2].toFixed(3)} m`;}

function measureCaptureNode(item){const record=item.record,quality=record&&measureStoredQuality(record),node=ui.captureStrip({state:item.kind==="ok"&&quality&&quality.accepted===false?"warn":({ok:"ok",warn:"warn",critical:"fail",running:"busy",info:"na"})[item.kind],title:record?trText("measure.saved",null,{label:record.label}):localText(item.text),detail:record?measureQualityText(record):item.reasons.map(localText).join(" · ")});node.classList.add("feedback-item",item.kind);node.dataset.key=item.key;node.setAttribute("aria-busy",String(item.kind==="running"));node.captureItem=item;node.captureExtras=item.actions.slice(1).map(action=>{const button=ui.button(action.kind||"secondary",{label:action.label,onActivate:action.run});if(action.write)button.setAttribute("data-feedback-write","");node.append(button);return{button,action};});if(item.actions[0]&&item.actions[0].write)node.querySelector("button").setAttribute("data-feedback-write","");if(item.kind!=="running"){const dismiss=ui.button("text",{label:tr("ui.feedback_dismiss"),onActivate:()=>dismissFeedback(item.key)});dismiss.setAttribute("data-feedback-dismiss","");node.append(dismiss);}return node;}
function renderCaptureCountdown(now=Date.now()){for(const node of shell.captureSlot().children){const item=node.captureItem;if(!item)continue;const action=item.actions[0],locked=captureLocked(),reason=transportLost()?liveLostText(liveView(livePollIntervalMs(MEASURE_ROUTE)).age).action:tr("kit.state.busy");if(action)node.update({action:{label:item.record&&item.expires!=null?tr("measure.undo",null,{seconds:Math.max(0,Math.ceil((item.expires-now)/1000))}):action.label,onActivate:action.run,disabled:locked,reason:locked?reason:""}});for(const extra of node.captureExtras)extra.button.update({disabled:locked,reason:locked?reason:""});}}
const captureDisplayTick=liveDialogChecks.add(()=>renderCaptureCountdown());

const projectSearch=["",""];let projectLibraryView=null;
function libraryText(node,value){const next=String(value??"");if(node.textContent!==next)node.textContent=next;}
const libraryCount=(count,one,many)=>quantity(Number.isFinite(count)&&count>=0?count:"—",one,many);
function projectCard(project,tracking){
const signal=activeController.signal,active=h("span",{class:"state-tag active-project"},ui.stateMark("ok",{size:22}),text(tr("projects.active"))),warning=h("small",{class:"project-frame-warning","data-notice":"frames"},ui.stateMark("warn",{size:22}),h("span")),quality=h("small",{class:"project-frame-warning","data-notice":"quality"},ui.stateMark("warn",{size:22}),h("span",{text:tr("projects.quality_rejected")})),annotations=h("span",{class:"project-annotations"},active,warning,quality);
let current={project,tracking};const open=()=>openProjectMenu(current.project,current.tracking,signal).catch(error=>showError(error)),label=name=>trText("ui.project_menu",null,{name});
const node=ui.listRow({title:project.name,href:"/#"+routeHash("project",{id:project.id}),badge:annotations,signal,menu:{label:label(project.name),onActivate:open}});
node.classList.add("project-card-wrap");node.primary.classList.add("project-card");node.menuButton.classList.add("project-menu");node.menuButton.dataset.projectMenu=project.id;
node.context=(next,catalog)=>{current={project:next,tracking:catalog};};
node.updateProject=(next,catalog)=>{
node.context(next,catalog);const selected=next.id===catalog.active_project_id,info=frameNoticeInfo(next),rejected=next.last_quality_accepted===false;
node.update({title:next.name,sub:projectRowSub(next),badge:annotations,menu:{label:label(next.name),onActivate:open}});
if(active.hidden===selected)active.hidden=!selected;if(quality.hidden===rejected)quality.hidden=!rejected;node.primary.classList.toggle("active",selected);
if(warning.hidden===Boolean(info))warning.hidden=!info;
if(info){if(warning.dataset.kind!==info.kind)warning.dataset.kind=info.kind;libraryText(warning.lastChild,info.kind==="mix"?tr("projects.mixed_frames"):tr("projects.unknown_frame"));if(warning.getAttribute("aria-label")!==info.text)warning.setAttribute("aria-label",info.text);}
};
node.updateProject(project,tracking);return node;
}
function projectRowSub(project){return(project.line_count===0&&project.point_count===0?tr("projects.empty"):libraryCount(project.line_count,"line","lines")+" · "+libraryCount(project.point_count,"object point","object points"))+" · "+deviceDateText(project.updated_at||project.created_at);}
function projectOrder(tracking){const projects=tracking.projects||[],active=projects.filter(item=>item.id===tracking.active_project_id);return[...active,...projects.filter(item=>!active.includes(item))];}
function openProjectMenu(project,tracking,signal){return openProjectSheet(project,tracking,"project",signal,document.activeElement);}
function parseSurveyBackup(source){source=String(source||"").trim();if(!source)throw new Error("The backup file is empty.");try{const value=JSON.parse(source);if(value&&value.kind==="survey_backup"&&Array.isArray(value.projects))return value;}catch(_){}const payload={kind:"survey_backup",schema_version:5,profiles:[],projects:[],active_project_id:null,active_line_id:null,auto_distance_m:1},projects=new Map(),lines=new Map();let header=false,footer=false,count=0;source.split(/\r?\n/).forEach((raw,index)=>{if(!raw.trim())return;let value;try{value=JSON.parse(raw);}catch(_){throw new Error(capacityText("Invalid backup record on line {line}.",{line:index+1}));}if(++count>10202)throw new Error("The backup contains too many records.");if(value.record==="header"){if(header||value.kind!=="survey_backup"||![2,3,4,5].includes(value.schema_version))throw new Error("The survey backup header is invalid.");header=true;payload.schema_version=value.schema_version;payload.profiles=value.profiles||[];}else if(value.record==="project"){const project=Object.assign({},value.project||{},{lines:[],points:[]});if(!header||!project.id||projects.has(project.id))throw new Error("A project record is invalid.");payload.projects.push(project);projects.set(project.id,project);}else if(value.record==="line"){const project=projects.get(value.project_id),line=Object.assign({},value.line||{},{coordinates:[],measurements:[]});if(!project||!line.id||lines.has(line.id))throw new Error("A line record is invalid.");project.lines.push(line);lines.set(line.id,line);}else if(value.record==="vertex"){const line=lines.get(value.line_id);if(!line)throw new Error("A vertex precedes its line.");line.coordinates.push(value.coordinate);line.measurements.push(value.measurement);}else if(value.record==="asset"){const project=projects.get(value.project_id);if(!project)throw new Error("An object point precedes its project.");project.points.push(value.point);}else if(value.record==="footer"){if(footer)throw new Error("The backup has more than one footer.");footer=true;payload.active_project_id=value.active_project_id||null;payload.active_line_id=value.active_line_id||null;payload.auto_distance_m=value.auto_distance_m==null?1:value.auto_distance_m;}else if(value.record!=="integrity")throw new Error("The backup contains an unknown record.");});if(!header||!footer)throw new Error("The survey backup is incomplete.");return payload;}
function trackingWriteUncertain(action,error){const e=error||{},status=e.status;if(e.notEmitted===true||status===undefined&&e.name==="Error")return false;if(!Number.isInteger(status))return true;if(status===507)return e.code!=="storage_reserve"&&action!=="delete_archive";return[500,502,504].includes(status);}
function storageOutcome(action,error){const e=error||{};return e.notEmitted===true?"not_sent":e.status===409&&e.code==="storage_busy"?"busy":e.reactivationUnknown||!e.reactivationFailed&&trackingWriteUncertain(action,e)?"unknown":"refused";}
let storageRun={state:"unknown",reason:"reload",serial:0},storageSerial=0,storageProbe=null,storageProbeAt=-5000,storageTimer=0;const storageListeners=new Set();
function storageOperation(){const r=storageRun;return Object.freeze({state:r.state,kind:r.kind||null,subject:r.subject??null,phase:r.phase||null,startedAt:r.startedAt||null,reason:r.reason||null,serial:r.serial,last:r.last||null});}
function storageOperationSet(next){const previous=storageOperation();storageRun=next;const now=storageOperation();for(const listener of [...storageListeners]){try{listener(now,previous);}catch(error){console.error(error);}}}
function storageOperationSubscribe(listener,signal){if(signal&&signal.aborted)return;storageListeners.add(listener);if(signal)signal.addEventListener("abort",()=>storageListeners.delete(listener),{once:true});listener(storageOperation(),null);}
function storageOperationBlocked(){const r=storageRun;if(r.state==="idle")return null;storageOperationReconcile();return r.state==="unknown"&&r.reason!=="busy"?tr("projects.storage_unknown"):tr("projects.storage_running");}
function storageOperationBegin(kind,subject){const refused=restartHoldActive()?tr("projects.restart_pending"):storageOperationBlocked();if(refused)return{refused};const controller=new AbortController(),signal=controller.signal,token={serial:++storageSerial,kind,subject,controller,signal},page=activeController&&activeController.signal,stop=()=>storageOperationEnd(token,"cancelled")||controller.abort();storageOperationSet({state:"running",kind,subject,phase:"asking",startedAt:Date.now(),serial:token.serial,token});addEventListener("pagehide",stop,{signal});if(page){if(page.aborted)stop();else page.addEventListener("abort",stop,{signal});}return{token};}
function storageOperationSent(token){if(storageRun.token!==token||storageRun.phase!=="asking"||token.signal.aborted)return false;storageOperationSet({...storageRun,phase:"sent"});return true;}
function storageOperationEnd(token,outcome,check){const r=storageRun;if(r.token!==token||outcome==="cancelled"&&r.phase!=="asking")return false;const last={kind:token.kind,subject:token.subject,outcome},open=outcome==="unknown"||outcome==="busy";storageOperationSet(open?{state:"unknown",kind:token.kind,subject:token.subject,startedAt:r.startedAt,reason:outcome==="busy"?"busy":"lost",serial:token.serial,check:outcome==="unknown"&&check||null,last}:{state:"idle",serial:token.serial,last});token.controller.abort();storageOperationReconcile();return true;}
function storageOperationReconcile(){if(storageRun.state!=="unknown"||storageProbe||storageTimer)return storageProbe||Promise.resolve();if(document.hidden){document.addEventListener("visibilitychange",storageOperationReconcile,{once:true});return Promise.resolve();}const wait=storageProbeAt+5000-Date.now();if(wait>0){storageTimer=setTimeout(()=>{storageTimer=0;storageOperationReconcile();},wait);return Promise.resolve();}storageProbeAt=Date.now();return storageProbe=api.json("/api/tracking/line?project_id=0&line_id=0&limit=1",{timeout:5000}).then(()=>false,error=>error.code==="storage_busy"||(error.status===404||error.code==="survey_loading"&&((store.state.live||{}).tracking_startup||{}).state==="error"?false:null)).then(busy=>{storageProbe=null;const r=storageRun;if(busy===false){storageOperationSet({state:"idle",serial:r.serial,last:r.last||null});storageOperationSettled(r);}else{if(busy&&r.reason!=="busy")storageOperationSet({...r,reason:"busy"});storageOperationReconcile();}});}
function storageOperationSettled(run){forgetTrackingCache();const current=()=>storageSerial===run.serial;if(run.check)api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT}).then(fresh=>{if(current())showFeedback(Object.assign({key:"maintenance"},run.check(fresh)));},()=>{if(current())showFeedback({key:"maintenance",kind:"warn",text:tr("projects.check_failed")});});}
const storageEnded=()=>({kind:"warn",text:tr("projects.storage_ended")});
const storageObserved=(name,shown)=>({kind:shown?"ok":"warn",text:shown?trText("projects.applied",null,{name}):trText("projects.not_applied",null,{name})});
function pageLife(view){const life=new AbortController(),stop=()=>life.abort(),options={signal:life.signal};addEventListener("pagehide",stop,options);if(view){if(view.aborted)stop();else view.addEventListener("abort",stop,options);}return life;}
async function reconcileTrackingWrite(key,pending,decide){showFeedback({key,kind:"warn",text:pending});let fresh;try{fresh=await api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT});}catch(_){showFeedback({key,kind:"warn",text:pending+" "+tr("projects.check_failed")});return null;}forgetTrackingCache();const outcome=decide(fresh);showFeedback({key,...outcome,ttl:outcome.kind==="ok"?FEEDBACK_SUCCESS_MS:undefined});return fresh;}
async function maintenanceAction(kind,subject,run){const dock=(level,text,ttl)=>run.quiet||showFeedback({key:"maintenance",kind:level,text,ttl}),begun=storageOperationBegin(kind,subject);if(begun.refused){run.quiet||showFeedback({kind:"warn",text:begun.refused,ttl:FEEDBACK_NOTICE_MS});return{outcome:"blocked",text:begun.refused};}const token=begun.token;let value=null,result,error,outcome="succeeded";try{value=await run.ask(token.signal);}catch(failure){if(storageOperationEnd(token,"cancelled"))throw failure;}if(!value||!storageOperationSent(token)){storageOperationEnd(token,"cancelled");return{outcome:"cancelled"};}if(run.running)dock("running",run.running);try{result=await run.send(token.signal,value);}catch(failure){error=failure;outcome=storageOutcome(run.action,error);}storageOperationEnd(token,outcome,run.check);if(!error){const shown=run.done&&run.done(result);if(shown)dock(shown.kind,shown.text,shown.ttl);return{outcome,result};}const known=outcome!=="unknown",text=known?rejectionInfo(error).text:tr("projects.storage_unknown");if(run.raise&&known)throw error;dock(known?"critical":"warn",text);return{outcome,error,text};}
function restoreSummaryText(result){const r=result||{},projects=Array.isArray(r.projects)?r.projects.length:Number(r.projects),points=r.features!=null&&Number.isFinite(Number(r.features))?Number(r.features):Array.isArray(r.projects)?r.projects.reduce((sum,project)=>sum+(Number(project&&project.feature_count)||0),0):null;return Number.isFinite(projects)&&r.projects!=null&&points!==null?tr("ui.restore_done",null,{projects,points}):tr("ui.restore_done_plain");}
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
showWarning(tr("projects.restore_picker_dismissed"),key);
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
text:tr("projects.restore_choose_file"),
actions:[{label:tr("action.cancel"),run:cancel}]});
try{input.click();}catch(error){finish();reject(error);}
});
}
async function restoreSurvey(){
const view=activeController&&activeController.signal;
try{
const run=await maintenanceAction("restore",null,{action:"restore",running:tr("ui.restoring_survey"),check:storageEnded,
ask:async signal=>{const file=await pickSurveyFile(signal);if(!file)return null;const source=await file.text(),ndjson=isNdjsonBackup(source);if(signal.aborted)return null;const backup=ndjson?null:parseSurveyBackup(source);return await modal({title:"Restore survey backup",description:"All projects will be replaced. This cannot be undone.",submit:"Restore backup",danger:true,signal})&&{file,backup};},
send:async(signal,{file,backup})=>{if(backup)return trackingAction("restore",{backup},undefined,signal);const result=await(await api.write("/api/tracking/import","POST",file,"application/x-ndjson",300000,signal)).json();applyTrackingMutation(result);return result;},
done:result=>({kind:"ok",text:restoreSummaryText(result),ttl:FEEDBACK_NOTICE_MS})});
if(run.outcome==="succeeded"){forgetTrackingCache();if(!(view&&view.aborted))renderRoute();reportLegacySkipped(run.result);}
}catch(error){if(!(view&&view.aborted))showError(error);}
}

async function compactSurvey(){const view=activeController&&activeController.signal,run=await maintenanceAction("compact",null,{action:"compact",running:tr("ui.optimizing_storage"),check:storageEnded,ask:signal=>modal({signal,title:"Optimize recording storage",description:"Rewrite the recording journal without changing survey data?",submit:"Optimize"}),send:signal=>trackingAction("compact",{},undefined,signal),done:()=>({kind:"ok",text:tr("ui.optimize_done"),ttl:FEEDBACK_SUCCESS_MS})});if(run.outcome!=="succeeded")return;forgetTrackingCache();if(!(view&&view.aborted))renderRoute();}
function archiveMeta(item){return[libraryCount(item.point_count,"point","points"),libraryCount(item.line_count,"line","lines"),deviceDateText(item.archived_at),Number.isFinite(item.size_bytes)&&item.size_bytes>=0?exportSizeText(item.size_bytes):"—"].join(" · ");}
function archiveCard(item,signal){
let current=item,catalog={};
const open=()=>openArchiveSheet(current,signal).catch(error=>showError(error)),menu=name=>({label:trText("ui.project_menu",null,{name}),onActivate:open});
const reactivate=ui.button("secondary",{label:localText("Reactivate"),subtitle:tr("projects.reactivate_time"),signal,onActivate:()=>{reactivateArchive(current).catch(error=>showError(error));}});
const row=ui.listRow({title:item.name,signal,onActivate:open,menu:menu(item.name)}),node=h("div",{class:"archive-card"},row,reactivate);
reactivate.dataset.archiveAction="reactivate";
node.syncRun=run=>{const blocked=run.state==="idle"?null:storageOperationBlocked(),own=run.state==="running"&&run.subject===current.id;
row.update({status:own?{kind:"busy",text:run.kind==="delete_archive"?tr("projects.deleting"):run.kind==="verify"?tr("projects.checking"):tr("projects.reactivating")}:(catalog.projects||[]).some(project=>project.id===current.project_id)?{kind:"warn",text:tr("projects.archive_project_active")}:null});
reactivate.update({disabled:Boolean(blocked),reason:blocked});};
node.updateArchive=(next,tracking)=>{current=next;catalog=tracking||{};node.dataset.archiveId=next.id;node.setAttribute("aria-label",next.name);row.update({title:next.name,sub:archiveMeta(next),badge:stakeoutArchiveMark(next)||null,menu:menu(next.name)});node.syncRun(storageOperation());};
node.updateArchive(item);return node;
}
let archiveSheetOwner=null;
async function openArchiveSheet(item,signal){
if(signal.aborted||leavingDocument||archiveSheetOwner)return;
const life=pageLife(signal),live=life.signal,sheet=new AbortController(),blocked=storageOperationBlocked();let chosen=null,dialog;
try{
const pick=run=>()=>{if(dialog.open&&!live.aborted){chosen=run;dialog.close("action");}},tag=(name,button)=>{button.dataset.archiveAction=name;return button;};
const mark=ui.stateMark("na",{signal:sheet.signal}),message=h("span"),result=h("p",{class:"archive-result",role:"status",hidden:true},mark,message);
const show=(state,text)=>{if(sheet.signal.aborted)return;mark.update({state});libraryText(message,text);result.hidden=false;};
const reactivate=tag("reactivate",ui.button("primary",{label:localText("Reactivate"),subtitle:tr("projects.reactivate_note"),disabled:Boolean(blocked),reason:blocked,signal:live,onActivate:pick(()=>reactivateArchive(item))}));
const download=h("a",{class:"btn secondary","data-archive-action":"download",href:"/api/tracking/export?format=archive&archive_id="+encodeURIComponent(item.id),text:localText("Download")});
const verify=tag("verify",ui.button("secondary",{label:localText("Verify"),subtitle:tr("projects.verify_note"),signal:live,onActivate:()=>{show("busy",tr("projects.checking"));return verifyArchive(item,{signal:sheet.signal,onResult:outcome=>show(outcome.state,outcome.text.includes("archive_missing")?tr("projects.archive_missing"):outcome.text)});}}));
const remove=tag("delete",ui.button("danger",{label:localText("Delete"),disabled:Boolean(blocked),reason:blocked,signal:live,onActivate:pick(()=>deleteArchive(item))}));
dialog=ui.sheet({title:item.name,description:archiveMeta(item),submit:null,signal:live,className:"archive-sheet",content:[reactivate,download,verify,result,remove],onCreate:node=>node.addEventListener("close",()=>sheet.abort(),{once:true})});
archiveSheetOwner=dialog;
try{await dialog.result;}finally{if(archiveSheetOwner===dialog)archiveSheetOwner=null;}
if(chosen&&!live.aborted&&!leavingDocument&&currentRoute().path==="archive")return chosen();
}finally{life.abort();}
}
async function verifyArchive(item,{signal,onResult}={}){const unavailable=tr("projects.check_unavailable"),run=await maintenanceAction("verify",item.id,{action:"verify_archive",quiet:true,check:()=>({kind:"warn",text:unavailable}),ask:()=>true,send:owner=>trackingAction("verify_archive",{archive_id:item.id},undefined,owner)}),result=run.result||{},valid=result.valid===true,outcome=run.outcome==="succeeded"?{state:valid?"ok":result.valid===false?"fail":"warn",text:valid?capacityText("Archive “{name}” verified",{name:item.name}):(result.valid===false?tr("projects.invalid_archive"):unavailable)+(result.error?": "+result.error:"")}:{state:"warn",text:unavailable+": "+run.text};if(signal&&signal.aborted||run.outcome==="cancelled")return;if(onResult)onResult(outcome);else if(valid)showSuccess(outcome.text);else showError(new Error(outcome.text));}
function trackingSignature(tracking){const t=tracking||{};return JSON.stringify([t.active_project_id??null,Boolean(t.active_line),t.storage_bytes==null?null:fmt(t.storage_bytes/1024,1),(t.projects||[]).map(p=>[p.id,p.name,p.line_count,p.point_count,p.feature_count??null,p.progress??null,p.last_quality_accepted??null,p.updated_at||p.created_at||null,Boolean(p.mixed_frames),Boolean(p.unknown_frames),p.mixed_frames?p.frames||null:null]),(t.archives||[]).map(a=>[a.id,a.project_id??null,a.name,a.point_count,a.line_count,a.schema_version,a.archived_at??null,a.size_bytes??null,a.sha256??null,a.stakeout_data===true])]);}
function trackingFresh(tracking){store.set({tracking});setConnection("Projects updated","ok");}
function cachedProjectMetadata(route){const entry=cacheGet({view:"projects",path:"projects"}),tracking=entry&&entry.data,project=(tracking&&tracking.projects||[]).find(item=>item.id===route.params.id);return project&&typeof project.name==="string"&&[project.line_count,project.point_count].every(value=>Number.isFinite(value)&&value>=0)?{tracking,savedAt:entry.savedAt}:null;}
function firstStartRows(live,link){const l=live||{},fix=l.current_fix,fresh=link==="live",rtcm=l.rtcm||{},height=(l.measurement_defaults||{}).antenna_height_m,set=Number.isFinite(height);return[fresh?[fix&&[4,5].includes(Number(fix.qual))?"ok":"warn",trText("projects.first_receiver",null,{fix:fixLabel(fix)})]:link==="held"?["stale",tr("projects.first_held")]:["na",tr("projects.first_no_link")],fresh&&!rtcm.stale&&Number.isFinite(rtcm.epoch_age_sec)?["ok",trText("projects.first_corrections",null,{age:fmt(rtcm.epoch_age_sec,1)})]:["warn",tr("projects.first_no_corrections")],set&&height>0?["ok",trText("projects.first_antenna",null,{height:fmt(height,3)+" m"}),true]:["warn",trText("projects.first_antenna_check",null,{height:set?fmt(height,3)+" m":"—"}),true]];}
function projectsFirstStart(signal){
const checks=h("ul",{class:"projects-first-checks"}),setup=h("a",{class:"text-link",href:"/#measure/setup",text:tr("projects.first_setup")});
const node=h("section",{class:"projects-first-start"},h("div",{class:"projects-first-form","data-state-form":""},h("b",{"data-part":"state",text:tr("projects.first_title")}),h("p",{"data-part":"cause",text:tr("projects.first_cause")}),ui.button("primary",{label:tr("projects.first_create"),onActivate:createProject,signal})),checks,h("p",{},h("span",{text:tr("projects.first_other")+" "}),ui.button("text",{label:tr("projects.first_restore"),onActivate:restoreSurvey,signal})));
let shown="";const paint=(live,link)=>{const rows=firstStartRows(live,link),key=JSON.stringify(rows);if(key===shown)return;shown=key;replace(checks,rows.map(([mark,label,more])=>h("li",{},ui.stateMark(mark,{size:22}),h("span",{textRaw:label}),more?setup:null)));};
const end=new AbortController(),own=end.signal,stop=()=>end.abort();signal.addEventListener("abort",stop,{once:true,signal:own});addEventListener("pagehide",stop,{signal:own});
node.update=live=>{if(!own.aborted&&!document.hidden&&!node.hidden)paint(live,pillState(liveView(livePollIntervalMs(currentRoute().path)),live));};
const off=store.subscribe(next=>node.update(next.live)),tick=setInterval(()=>node.update(store.state.live),1000);
own.addEventListener("abort",()=>{if(!node.hidden)paint(store.state.live,"lost");off();clearInterval(tick);},{once:true});
return node;
}
function libraryBackupBridge(tracking,signal){const journalValue=h("b"),node=h("details",{class:"tool-card data-management"},h("summary",{text:tr("ui.data_management_title")}),h("p",{class:"muted",text:tr("ui.data_management_scope")}),h("a",{class:"text-link",href:"/#device/maintenance",text:tr("ui.route_maintenance")}),h("div",{class:"data-row"},h("span",{text:"Recording journal"}),journalValue),h("div",{class:"inline-actions"},h("a",{class:"btn secondary",href:"/api/tracking/export?format=backup",text:tr("ui.survey_backup_download")}),ui.button("secondary",{label:localText("Restore backup"),onActivate:restoreSurvey,signal}),ui.button("secondary",{label:localText("Optimize storage"),onActivate:compactSurvey,signal})));node.journalValue=journalValue;return node;}
let libraryFailed=0,libraryReading=null;
function libraryDoubt(view){const live=store.state.live,a=live&&live.active_project||{},t=view.tracking,p=(t.projects||[]).find(x=>x.id==a.id)||{};view.mark(libraryFailed||live&&(a.id!=t.active_project_id||a.point_count!=null&&a.point_count+" "+a.line_count!=p.point_count+" "+p.line_count));}
function libraryLoad(signal){const life=pageLife(signal);libraryReading=signal;return api.json("/api/tracking",{signal:life.signal,timeout:PROJECT_READ_TIMEOUT}).catch(error=>{if(!life.signal.aborted){libraryFailed=1;if(projectLibraryView?.signal===signal)libraryDoubt(projectLibraryView);}throw error;}).finally(()=>{life.abort();if(libraryReading===signal)libraryReading=null;});}
function libraryFresh(tracking){libraryFailed=0;trackingFresh(tracking);}
function libraryFollowsOwner(view,signal){const life=pageLife(signal).signal;if(!view.archive){view.reload=()=>{if(!life.aborted&&!libraryReading)renderRoute();};life.addEventListener("abort",store.subscribe(()=>{if(!life.aborted)libraryDoubt(view);}),{once:true});return;}view.createdAt=Date.now();storageOperationSubscribe((now,previous)=>{view.cards.forEach(card=>card.syncRun?.(now));if(previous&&now.state==="idle"&&(previous.state==="unknown"||previous.state==="running"&&previous.startedAt<view.createdAt)&&!life.aborted){forgetTrackingCache();renderRoute();}},life);}
function renderProjectLibrary(tracking,stamp,archive){
const signal=activeController.signal;
let view=projectLibraryView;
if(!view||view.signal!==signal||view.archive!==archive){
const list=h("div",{class:archive?"archive-library":"project-list"}),first=archive?null:projectsFirstStart(signal),emptyText=h("p"),reset=ui.button("secondary",{label:tr("projects.reset_search"),signal,onActivate:()=>{projectSearch[+archive]="";view.search.update({value:"",reset:++view.reset});view.filter();view.search.input.focus();}}),empty=ui.card({content:[emptyText,reset]}),stampSlot=h("div");
const tabs=ui.tabs({label:tr("app.projects"),value:archive?"archive":"current",signal,items:[{id:"current",label:tr("projects.tab_current"),href:"/#projects"},{id:"archive",label:tr("projects.tab_archive"),href:"/#archive"}]});
const searchLabel=archive?tr("projects.search_archive"):tr("projects.search"),search=ui.field({label:searchLabel,placeholder:searchLabel,type:"search",maxLength:80,value:projectSearch[+archive],signal,onInput:event=>{projectSearch[+archive]=event.target.value;view.filter();}});
const create=ui.button("primary",{label:localText("New project"),onActivate:createProject,signal}),head=h("div",{class:"project-library-head"},tabs,search),bridge=archive?null:libraryBackupBridge(tracking,signal),doubt=archive?null:h("p",{class:"inline-actions library-doubt",role:"status",hidden:true},h("span",{"aria-hidden":"true",text:"⚠"}),h("span",{text:tr("projects.list_unconfirmed")}),ui.button("secondary",{label:tr("projects.reload"),signal,onActivate:()=>view.reload()}));
tabs.classList.add("project-library-tabs");search.classList.add("project-search");search.firstChild.classList.add("visually-hidden");empty.classList.add("project-library-empty");
replace(main,head,stampSlot,doubt||[],first||[],list,empty,archive?h("p",{class:"muted library-help",text:tr("projects.archive_note")}):bridge);
view=projectLibraryView={signal,archive,tabs,search,create,head,first,list,empty,emptyText,resetButton:reset,reset:0,cards:new Map(),stampSlot,journalValue:bridge&&bridge.journalValue,tracking,signature:null,mark:v=>{if(doubt.hidden!==!v)doubt.hidden=!v;}};
view.filter=()=>{const wanted=projectSearch[+archive].toLowerCase(),items=(archive?view.tracking.archives:view.tracking.projects)||[];let visible=0;for(const item of items){const card=view.cards.get(item.id),show=item.name.toLowerCase().includes(wanted);if(card&&card.hidden===show)card.hidden=!show;if(show)visible++;}const total=items.length,missing=!visible&&(archive||total>0);if(view.empty.hidden!==!missing)view.empty.hidden=!missing;libraryText(view.emptyText,total?tr("projects.no_matches"):tr("ui.archive_empty"));if(view.resetButton.hidden!==!total)view.resetButton.hidden=!total;};
signal.addEventListener("abort",()=>{if(projectLibraryView===view)projectLibraryView=null;},{once:true});
libraryFollowsOwner(view,signal);
}
view.tracking=tracking;if(!archive)libraryDoubt(view);
if(stamp&&view.stampSlot.firstChild!==stamp)replace(view.stampSlot,stamp);
if(!archive)for(const item of tracking.projects||[])view.cards.get(item.id)?.context(item,tracking);
const signature=trackingSignature(tracking)+String(globalThis.RtkI18n&&RtkI18n.getLanguage());if(view.signature===signature)return;view.signature=signature;
const projects=tracking.projects||[],archives=tracking.archives||[];
if(view.journalValue)libraryText(view.journalValue,tracking.storage_bytes==null?"—":fmt(tracking.storage_bytes/1024,1)+" KB");
view.tabs.update({items:[{id:"current",label:tr("projects.tab_current"),count:String(projects.length),href:"/#projects"},{id:"archive",label:tr("projects.tab_archive"),count:String(archives.length),href:"/#archive"}]});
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
async function mountProjects(route,signal){storageOperationReconcile();if(route.path.startsWith("projects/")){const entry=cacheGet(route),validated=takeValidatedProjectView(route,entry);if(entry)return mountProjectDetail(entry.data.tracking,signal,{map:entry.data.map,savedAt:entry.savedAt,bootId:entry.data.bootId,validated:Boolean(validated),mapConfirmed:Boolean(validated&&validated.mapConfirmed)});const metadata=cachedProjectMetadata(route);if(metadata){metadata.read=api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT}).then(tracking=>({tracking}),error=>({error}));return mountProjectDetail(metadata.tracking,signal,null,metadata);}replace(main,skeleton("Loading projects"));const tracking=await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT});if(signal.aborted)return;store.set({tracking});return mountProjectDetail(tracking,signal);}await swrMount(route,signal,{label:"Loading projects",load:libraryLoad,render:renderLibrary,fresh:libraryFresh});}
function renderArchive(tracking,stamp){renderProjectLibrary(tracking,stamp,true);}
async function mountArchive(route,signal){storageOperationReconcile();await swrMount(route,signal,{label:"Loading projects",load:s=>api.json("/api/tracking",{signal:s,timeout:PROJECT_READ_TIMEOUT}),render:renderArchive,signature:trackingSignature,fresh:trackingFresh});}
let projectChoiceRun=null;
function projectChoice(signal){projectChoiceRun?.abort();const run=projectChoiceRun=new AbortController(),stop=()=>run.abort(),options={signal:run.signal};signal.addEventListener("abort",stop,options);addEventListener("pagehide",stop,options);return run.signal;}
async function selectProject(id,choice){if(reactivationRun)throw new Error(tr("ui.reactivation_busy"));let result;try{result=await api.post("/api/tracking",{action:"select_project",project_id:id},{signal:choice});}catch(error){error.retired=choice.aborted&&!error.notEmitted;throw error;}if(choice.aborted){delete result.tracking_live;result.retired=true;}return applyTrackingMutation(result);}
let projectCreateSerial=0,projectCreateRun=null;
const projectActiveEpoch=()=>{const s=store.state,live=s.live,tracking=s.tracking;return JSON.stringify([live?(live.active_project||{}).id??null:0,tracking?tracking.active_project_id??null:0,live?(live.system||{}).boot_id??null:0]);};
async function createProject(){
const controller=activeController,signal=controller.signal,path=currentRoute().path,tracking=store.state.tracking||{},live=store.state.live||{},defaults=live.measurement_defaults||{},open=Boolean(tracking.active_line),current=(tracking.projects||[]).find(item=>item.id===tracking.active_project_id),life=new AbortController(),end=()=>life.abort(),bound={signal:life.signal};
signal.addEventListener("abort",end,bound);addEventListener("pagehide",end,bound);
let activate=!open,dialog,run;try{
const submitText=()=>activate?tr("projects.create_submit_active"):localText("Create project");
const keeps=()=>activate&&current?trText("projects.create_keeps",null,{name:current.name}):null;
const toggle=ui.switchRow({label:tr("projects.create_activate"),sub:keeps(),checked:activate,disabled:open,reason:open?tr("projects.create_line_open"):null,signal:life.signal,onChange:value=>{activate=value;toggle.update({sub:keeps()});dialog.update({submit:submitText()});}});
const frame=typeof defaults.reference_frame==="string"?h("p",{class:"muted project-create-frame",textRaw:trText("projects.create_frame",null,{frame:defaults.reference_frame||tr("ui.frame_unknown_key"),height:Number.isFinite(defaults.antenna_height_m)?fmt(defaults.antenna_height_m,3)+" m":"—"})}):null;
dialog=ui.sheet({title:localText("New project"),fields:[{name:"name",label:localText("Name"),required:true,maxLength:80}],content:[frame,toggle],submit:submitText(),className:"project-create-sheet",signal:life.signal});
const values=await dialog.result;if(!values||life.signal.aborted)return;
run=new AbortController();const serial=++projectCreateSerial,name=values.name,key="project-create:"+serial,before=new Set(((store.state.tracking||{}).projects||[]).map(item=>item.id)),epoch=projectActiveEpoch(),choice=activate&&projectChoice(run.signal);
if(projectCreateRun)projectCreateRun.abort();projectCreateRun=run;
const off=store.subscribe(()=>{if(projectActiveEpoch()!==epoch)run.abort();});life.signal.addEventListener("abort",()=>run.abort(),{signal:run.signal});run.signal.addEventListener("abort",off,{once:true});
const owned=()=>serial===projectCreateSerial&&!leavingDocument&&controller===activeController&&!life.signal.aborted&&currentRoute().path===path,note=(kind,text,ttl)=>showFeedback({key,kind,text,ttl}),created=()=>trText("projects.created",null,{name}),unconfirmed=trText("projects.unconfirmed",null,{name});
note("running",trText("projects.creating",null,{name}));
let made;
try{if(reactivationRun)throw new Error(tr("ui.reactivation_busy"));made=await api.post("/api/tracking",{action:"create_project",name,activate:false},bound);if(run.signal.aborted)delete made.tracking_live;applyTrackingMutation(made);}catch(error){
if(error.notEmitted===true)return dismissFeedback(key);
if(!trackingWriteUncertain("create_project",error))return note("critical",rejectionInfo(error).text);
const fresh=await reconcileTrackingWrite(key,unconfirmed,fresh=>({kind:"warn",text:trText("projects.create_candidates",null,{name,count:(fresh.projects||[]).filter(item=>item.name===name&&!before.has(item.id)).length})}));
if(fresh&&owned()&&!run.signal.aborted&&!choice?.aborted){projectSearch[0]=name;cachePut({view:"projects",path:"projects"},fresh);if(path==="archive")location.replace("/#projects");else renderRoute();}
return;
}
forgetTrackingCache();const id=made.id||made.active_project_id,go=()=>{if(owned())location.hash=routeHash("project",{id});};
if(!activate){note("ok",created(),FEEDBACK_SUCCESS_MS);return go();}
if(!owned())run.abort();
try{const answer=await selectProject(id,choice);forgetTrackingCache();note("ok",trText("projects.created_active",null,{name}),FEEDBACK_SUCCESS_MS);if(answer.retired)return;}catch(error){if(error.retired)return dismissFeedback(key);
if(error.notEmitted===true)note("warn",trText("projects.created_not_selected",null,{name}));
else if(trackingWriteUncertain("select_project",error))await reconcileTrackingWrite(key,unconfirmed,fresh=>fresh.active_project_id===id?{kind:"ok",text:created()+" · "+tr("projects.active")}:{kind:"warn",text:trText("projects.created_inactive",null,{name})});
else note("warn",trText("projects.create_not_active",null,{name,reason:rejectionInfo(error).text}));
}
go();
}finally{life.abort();if(run&&projectCreateRun===run)projectCreateRun=null;}
}
const POINT_SHAPES={valve:"diamond",control:"triangle",hydrant:"circle",tree:"hexagon",line_start:"square-open",line_end:"square-open"};
function pointShapePath(shape,x,y){const ring=list=>"M"+list.map(c=>`${+(x+c[0]).toFixed(2)} ${+(y+c[1]).toFixed(2)}`).join(" L")+" Z",polygons={diamond:[[0,-8],[8,0],[0,8],[-8,0]],triangle:[[0,-8],[8,8],[-8,8]],hexagon:[[0,-8],[6.93,-4],[6.93,4],[0,8],[-6.93,4],[-6.93,-4]],circle:Array.from({length:16},(_,i)=>[Math.sin(i*Math.PI/8)*8,-Math.cos(i*Math.PI/8)*8]),square:[[-8,-8],[8,-8],[8,8],[-8,8]]};return shape==="square-open"?ring(polygons.square)+" "+ring([[-4,-4],[4,-4],[4,4],[-4,4]]):ring(polygons[shape]||polygons.square);}
function mapSvg(map,fix,options={}){const lines=map.lines||[],points=map.points||[],raw=[];lines.forEach(line=>(line.coordinates||[]).forEach(c=>raw.push(coordToDeg(c))));points.forEach(point=>point.coordinate&&raw.push(coordToDeg(point.coordinate)));(options.extent||[]).forEach(c=>raw.push([c[0]/1e8,c[1]/1e8]));if(!raw.length)return h("div",{class:"map-empty",text:"No surveyed geometry yet."});const width=700,height=700,pad=96,meanLat=raw.reduce((sum,c)=>sum+Number(c[1]),0)/raw.length,cos=Math.max(.2,Math.cos(meanLat*Math.PI/180)),world=c=>[Number(c[0])*cos,Number(c[1])],worlds=raw.map(world);let minX=Math.min(...worlds.map(c=>c[0])),maxX=Math.max(...worlds.map(c=>c[0])),minY=Math.min(...worlds.map(c=>c[1])),maxY=Math.max(...worlds.map(c=>c[1]));let span=Math.max(maxX-minX,maxY-minY,.00002);const target=options.centerPosition?fixLonLat(fix):null;if(target){const center=world(target);minX=center[0]-span/2;maxX=center[0]+span/2;minY=center[1]-span/2;maxY=center[1]+span/2;}else{const cx=(minX+maxX)/2,cy=(minY+maxY)/2;minX=cx-span/2;maxX=cx+span/2;minY=cy-span/2;maxY=cy+span/2;}const xy=c=>{const value=world(c);return[pad+(value[0]-minX)/(maxX-minX)*(width-pad*2),height-pad-(value[1]-minY)/(maxY-minY)*(height-pad*2)]},ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg"),worldGroup=document.createElementNS(ns,"g"),grid=document.createElementNS(ns,"path");svg.setAttribute("class","survey-map");svg.setAttribute("viewBox",`0 0 ${width} ${height}`);svg.setAttribute("role","img");svg.setAttribute("aria-label",localText("Survey map with surveyed lines, object points and receiver position"));grid.setAttribute("d",Array.from({length:15},(_,i)=>`M ${i*50} 0V700 M0 ${i*50}H700`).join(" "));grid.setAttribute("class","map-grid");worldGroup.setAttribute("class","map-world");worldGroup.append(grid);svg.append(worldGroup);svg.mapWorld=worldGroup;const node=(name,attributes)=>{const element=document.createElementNS(ns,name);Object.keys(attributes).forEach(key=>element.setAttribute(key,attributes[key]));return element;};lines.forEach(line=>{const pointsAttr=(line.coordinates||[]).map(c=>xy(coordToDeg(c)).join(",")).join(" "),group=node("g",{class:"map-line"+(line.id===options.selectedLine?" selected":""),tabindex:"0",role:"button","aria-label":`${line.name}, ${quantity(line.vertex_count||0,"line point","line points")}`});group.append(node("polyline",{points:pointsAttr,class:"map-hit"}),node("polyline",{points:pointsAttr,class:"map-stroke"}));group.addEventListener("click",()=>options.onLine&&options.onLine(line));group.addEventListener("keydown",event=>{if((event.key==="Enter"||event.key===" ")&&options.onLine){event.preventDefault();options.onLine(line);}});worldGroup.append(group);});const pointPositions=new Map();points.forEach(point=>{const degrees=coordToDeg(point.coordinate),base=xy(degrees),key=degrees.slice(0,2).map(value=>Number(value).toFixed(8)).join(","),index=pointPositions.get(key)||0,angle=index*Math.PI*.75,radius=index?14+Math.floor(index/4)*10:0,pos=[base[0]+Math.cos(angle)*radius,base[1]+Math.sin(angle)*radius];pointPositions.set(key,index+1);const group=node("g",{class:"map-point type-"+point.type+" shape-"+(POINT_SHAPES[point.type]||"square")+(point.id===options.selectedPoint?" selected":""),tabindex:"0",role:"button","aria-label":`${tr("asset."+point.type,point.type)}: ${point.name||localText("Unnamed point")}`});group.append(node("path",{class:"map-hit",d:`M${pos[0]} ${pos[1]}h.01`}),node("path",{class:"map-shape",d:pointShapePath(POINT_SHAPES[point.type]||"square",pos[0],pos[1])}));group.addEventListener("click",()=>options.onPoint&&options.onPoint(point));group.addEventListener("keydown",event=>{if((event.key==="Enter"||event.key===" ")&&options.onPoint)options.onPoint(point);});worldGroup.append(group);});svg.project=c=>xy([c[0]/1e8,c[1]/1e8]);svg.unproject=c=>[((c[0]-pad)/(width-pad*2)*(maxX-minX)+minX)/cos*1e8,((height-pad-c[1])/(height-pad*2)*(maxY-minY)+minY)*1e8];if(options.layers)options.layers(worldGroup,svg.project);const dot=document.createElementNS(ns,"circle");dot.setAttribute("r",9);dot.setAttribute("class","map-position");worldGroup.append(dot);svg.setStale=stale=>dot.classList.toggle("stale",Boolean(stale));svg.updatePosition=current=>{svg.setStale(fixIsStale(current));const here=fixLonLat(current);if(!here){dot.classList.add("hidden");return;}const pos=xy(here),inside=pos[0]>=0&&pos[0]<=width&&pos[1]>=0&&pos[1]<=height;dot.classList.toggle("hidden",!inside&&!options.unclipped);dot.setAttribute("cx",pos[0]);dot.setAttribute("cy",pos[1]);};svg.updatePosition(fix);const metres=span*111320,scale=Math.max(1,Math.pow(10,Math.floor(Math.log10(metres/4)))),scalePx=scale/(span*111320)*(width-pad*2),scaleLine=document.createElementNS(ns,"path"),scaleText=document.createElementNS(ns,"text"),north=document.createElementNS(ns,"text");scaleLine.setAttribute("d",`M${pad} ${height-24}h${scalePx}`);scaleLine.setAttribute("class","map-scale");scaleText.setAttribute("x",pad);scaleText.setAttribute("y",height-31);scaleText.setAttribute("class","map-label");scaleText.textContent=`${scale} m`;north.setAttribute("x",width-42);north.setAttribute("y",42);north.setAttribute("class","map-north");north.textContent="N ↑";svg.append(scaleLine,scaleText,north);svg.scaleMetres=scale;svg.scaleText=scaleText;return svg;}
function mergeMapDelta(map,delta){if(!delta||!delta.delta)return delta||map;for(const change of delta.changes||[]){if(change.op==="vertex"){const line=(map.lines||[]).find(item=>item.id===change.line_id);if(line){line.coordinates=(line.coordinates||[]).concat([change.coordinate]);line.vertex_count=Number(line.vertex_count||0)+1;}}else if(change.op==="asset"){map.points=(map.points||[]).filter(item=>item.id!==change.point.id).concat([change.point]);}else if(change.op==="remove"){if(change.feature_kind==="asset")map.points=(map.points||[]).filter(item=>item.id!==change.feature_id);else{const line=(map.lines||[]).find(item=>item.id===change.line_id);if(line&&line.coordinates.length){line.coordinates.pop();line.vertex_count=Math.max(0,Number(line.vertex_count||0)-1);}}}else if(change.op==="line"){const index=(map.lines||[]).findIndex(item=>item.id===change.line.id);if(index<0)map.lines.push(Object.assign({coordinates:[]},change.line));else Object.assign(map.lines[index],change.line);}}if(delta.profiles)map.profiles=Object.assign(map.profiles||{},delta.profiles);map.revision=delta.revision;return map;}
function bindMapGestures(svg,state,onChange){const pointers=new Map(),zoomTo=next=>{state.zoom=Math.max(.5,Math.min(4,Math.round(next*10)/10));onChange("zoom");},distance=()=>{const values=[...pointers.values()];return values.length<2?0:Math.hypot(values[0][0]-values[1][0],values[0][1]-values[1][1]);};let drag=null,pinch=null;svg.addEventListener("pointerdown",event=>{if(event.target.closest(".map-line,.map-point,.stakeout-target"))return;pointers.set(event.pointerId,[event.clientX,event.clientY]);svg.setPointerCapture(event.pointerId);if(pointers.size===1)drag=[event.clientX-state.panX,event.clientY-state.panY];else{pinch=[distance(),state.zoom];drag=null;}});svg.addEventListener("pointermove",event=>{if(!pointers.has(event.pointerId))return;pointers.set(event.pointerId,[event.clientX,event.clientY]);if(pinch&&pointers.size>1){if(pinch[0])zoomTo(pinch[1]*distance()/pinch[0]);return;}if(drag){state.panX=event.clientX-drag[0];state.panY=event.clientY-drag[1];onChange("pan");}});const release=event=>{pointers.delete(event.pointerId);pinch=null;drag=null;};svg.addEventListener("pointerup",release);svg.addEventListener("pointercancel",release);svg.addEventListener("wheel",event=>{event.preventDefault();zoomTo(state.zoom+(event.deltaY<0?.2:-.2));},{passive:false});}
function mapRefreshKind(map,live,bootId){const number=value=>value==null||value===""?NaN:Number(value),have=number(map&&map.revision),now=number(live&&live.revision),boot=live&&live.system?live.system.boot_id:null;if(!Number.isFinite(have))return"full";if(bootId&&boot&&bootId!==boot)return"full";if(!Number.isFinite(now))return"none";return now<have?"full":now>have?"delta":"none";}

const PROJECT_TARGET_PREFERENCE="rtk-project-target-devices",PROJECT_TARGET_DEVICE_LIMIT=8;
function projectTargetDevices(){try{const value=JSON.parse(localStorage.getItem(PROJECT_TARGET_PREFERENCE)||"[]");return Array.isArray(value)?[...new Set(value.filter(id=>typeof id==="string"&&id.length>0&&id.length<=128))].slice(0,PROJECT_TARGET_DEVICE_LIMIT):[];}catch(_){return[];}}
function saveProjectTargetPreference(deviceId,enabled){if(typeof deviceId!=="string"||!deviceId||deviceId.length>128)return;const ids=projectTargetDevices().filter(id=>id!==deviceId);if(enabled)ids.unshift(deviceId);try{localStorage.setItem(PROJECT_TARGET_PREFERENCE,JSON.stringify(ids.slice(0,PROJECT_TARGET_DEVICE_LIMIT)));}catch(_){}}
let projectTargetIdentity=null,projectTargetBootKnown=true;
function resetProjectTargetConnection(){projectTargetIdentity=null;projectTargetBootKnown=false;stakeoutSetCache.clear();}
async function loadProjectTargetIdentity(signal,bootId){
if(projectTargetIdentity&&projectTargetIdentity.bootId===bootId&&(projectTargetIdentity.deviceId||!projectTargetIdentity.signal.aborted))return projectTargetIdentity.promise;
const entry={bootId,signal};
entry.promise=api.json("/api/access",{signal,timeout:4000}).then(access=>{
const id=access&&access.device_id;
if(typeof id!=="string"||!id||id.length>128)throw new Error(tr("ui.map_targets_identity_error"));
entry.deviceId=id;
return id;
});
projectTargetIdentity=entry;
entry.promise.catch(()=>{if(projectTargetIdentity===entry)projectTargetIdentity=null;});
return entry.promise;
}
function projectTargetMapLayers(sets,progress,selectedTid,onTarget){return(world,project)=>{const layer=stakeoutSvgNode("g",{class:"project-target-layer"});for(const set of sets){const own=stakeoutSvgNode("g",{class:"project-target-set","data-set-id":set.set_id});stakeoutMapLayers(set,tid=>progress.status(tid),selectedTid)(own,project);own.querySelectorAll(".stakeout-aim,.stakeout-track").forEach(node=>node.remove());const targets=new Map(set.targets.map(target=>[target.tid,target]));own.querySelectorAll(".stakeout-target").forEach(node=>{const target=targets.get(node.dataset.tid);node.setAttribute("role","button");node.setAttribute("tabindex","0");node.append(stakeoutSvgNode("path",{class:"project-target-corners",d:"M-12 -5V-12H-5 M5 -12H12V-5 M12 5V12H5 M-5 12H-12V5"}),stakeoutSvgNode("path",{class:"map-hit",d:"M0 0h.01"}));const title=stakeoutSvgNode("title",{});title.textContent=node.getAttribute("aria-label");node.append(title);node.addEventListener("click",()=>onTarget(target));node.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();onTarget(target);document.querySelector('.project-target-layer .stakeout-target[data-tid="'+target.tid+'"]')?.focus();}});});layer.append(own);}const survey=world.querySelector(".map-line,.map-point,.map-position");if(survey)world.insertBefore(layer,survey);else world.append(layer);};}

function createProjectTargetLayer(projectId,signal,changed){
const state={enabled:false,phase:"off",sets:[],orders:null,progress:null,selected:null,error:null,partial:false};
let bootId=projectTargetBootKnown?store.state.live?.system?.boot_id??null:null,identityEpoch=0,deviceId=null,intent=null,generation=0,pending=null,reader=null;
const emit=()=>{if(!signal.aborted)changed();};
const stop=()=>{generation++;if(reader)reader.abort();};
signal.addEventListener("abort",stop,{once:true});
async function identify(){const askedEpoch=identityEpoch,id=await loadProjectTargetIdentity(signal,bootId);if(signal.aborted||askedEpoch!==identityEpoch)return null;deviceId=id;return id;}
function load(){
stop();const own=generation,previous=pending;
state.phase="loading";state.error=null;state.partial=false;emit();
pending=Promise.resolve(previous).catch(()=>{}).then(async()=>{
if(signal.aborted||!state.enabled||own!==generation)return;
const id=deviceId||await identify();
if(signal.aborted||own!==generation)return;
saveProjectTargetPreference(id,state.enabled);
reader=new AbortController();const cancel=()=>reader.abort();signal.addEventListener("abort",cancel,{once:true});
try{
const overview=await loadStakeoutOverview(projectId,reader.signal);
if(!overview||reader.signal.aborted||own!==generation)return;
const docs=[];let failed=false;
for(const summary of overview.sets||[]){
if(reader.signal.aborted||own!==generation)return;
if(summary.state!=="ok"){failed=true;continue;}
try{const doc=await loadStakeoutSet(projectId,summary,reader.signal);if(reader.signal.aborted||own!==generation)return;docs.push(doc);}
catch(error){if(reader.signal.aborted||own!==generation)return;failed=true;}
}
state.sets=docs;state.orders=overview.session&&overview.session.orders||null;state.progress=stakeoutProgress(overview);state.partial=failed;
if(state.selected&&!docs.some(doc=>doc.targets.some(target=>target.tid===state.selected.tid)))state.selected=null;
state.phase=docs.some(doc=>(doc.targets||[]).length||(doc.parts||[]).length)?"ready":"empty";
}finally{signal.removeEventListener("abort",cancel);}
}).catch(error=>{if(!signal.aborted&&own===generation){state.phase="error";state.error=error.message||String(error);}}).finally(()=>{if(own===generation){pending=null;reader=null;emit();}});
}
const apiLayer={state,
start(){if(!projectTargetDevices().length)return;identify().then(id=>{if(!id||signal.aborted||intent!==null)return;state.enabled=projectTargetDevices().includes(id);if(state.enabled)load();},()=>{});},
toggle(){intent=!state.enabled;state.enabled=intent;state.selected=null;if(deviceId)saveProjectTargetPreference(deviceId,state.enabled);if(state.enabled)load();else{stop();state.phase="off";state.sets=[];state.orders=null;state.progress=null;emit();if(!deviceId&&projectTargetIdentity)projectTargetIdentity.promise.then(id=>{if(!signal.aborted&&intent===false)saveProjectTargetPreference(id,false);},()=>{});}},
refresh(){if(state.enabled)load();},
dispose(){intent=false;state.enabled=false;stop();state.sets=[];state.orders=null;state.progress=null;state.selected=null;},
select(target){state.selected=target;emit();},
checkBoot(next){if(!next||next===bootId)return;if(bootId===null){bootId=next;projectTargetBootKnown=true;if(projectTargetIdentity&&projectTargetIdentity.bootId===null)projectTargetIdentity.bootId=next;return;}bootId=next;identityEpoch++;stop();projectTargetIdentity=null;stakeoutSetCache.clear();deviceId=null;intent=null;state.enabled=false;state.phase="off";state.sets=[];state.orders=null;state.progress=null;state.selected=null;emit();apiLayer.start();},
options(){return state.enabled&&state.progress?{extent:state.sets.flatMap(set=>stakeoutMapExtent(set,null)),layers:projectTargetMapLayers(state.sets,state.progress,state.selected&&state.selected.tid||stakeoutNextTarget(stakeoutSequence(state.sets,state.orders),null,tid=>state.progress.status(tid)),target=>apiLayer.select(target))}:{};}
};
return apiLayer;
}
function projectTargetControls(layer,projectId){
const toggle=h("button",{type:"button",class:"btn secondary","data-map-target-toggle":"","aria-pressed":"false",text:tr("ui.map_targets")}),status=h("p",{class:"muted project-target-status",role:"status"}),refresh=h("button",{type:"button",class:"btn secondary",text:tr("ui.map_targets_refresh")}),detail=h("div",{class:"project-target-detail"}),section=h("section",{class:"project-target-controls"},toggle,status,refresh,detail);
toggle.addEventListener("click",()=>layer.toggle());refresh.addEventListener("click",()=>layer.refresh());
section.update=()=>{
const state=layer.state;toggle.setAttribute("aria-pressed",String(state.enabled));
refresh.hidden=!state.enabled;refresh.disabled=state.phase==="loading";
status.classList.toggle("warn",state.phase==="error"||state.partial);
status.textContent=!state.enabled?tr("ui.map_targets_off"):state.phase==="loading"?tr("ui.map_targets_loading"):state.phase==="error"?tr("ui.map_targets_error")+" "+state.error:state.partial?tr("ui.map_targets_partial"):state.phase==="empty"?tr("ui.map_targets_empty"):tr("ui.map_targets_loaded");
const target=state.enabled&&state.selected,mark=target&&stakeoutStatusMark(state.progress.status(target.tid));
replace(detail,target?h("article",{class:"project-target-card"},h("h3",{textRaw:target.name}),h("p",{"data-target-status":state.progress.status(target.tid)},h("span",{"aria-hidden":"true",textRaw:mark.symbol}),text(" "+mark.text)),h("a",{class:"btn secondary",href:"/#"+stakeoutGuidePath(target.tid),text:tr("ui.map_target_open")})):[]);
};
section.update();return section;
}
const IMAGERY_STORAGE="rtk-imagery-devices",IMAGERY_DEVICES=8,IMAGERY_SIZE=1024,IMAGERY_WAIT=8000,IMAGERY_DEBOUNCE=250;
const DEFAULT_IMAGERY={url:"https://tiles.maps.eox.at/map",layer:"s2cloudless",name:"EOX Sentinel-2 cloudless 2016 · 10 m",credit:"EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)",site:"https://eox.at",license:"https://creativecommons.org/licenses/by/4.0/"};
function imageryPublicUrl(value){try{const url=new URL(value);if(url.protocol!=="https:"||url.username||url.password||url.hash||url.hostname===location.hostname||url.hostname==="localhost"||url.hostname.endsWith(".local"))return null;for(const key of url.searchParams.keys())if(/key|token|auth|secret|password|signature|^sig$/i.test(key))return null;return url;}catch(_){return null;}}
function imageryConfigProblem(config){if(!config||typeof config!=="object"||typeof config.url!=="string"||config.url.length>1024||!imageryPublicUrl(config.url))return tr("ui.imagery_url_error");if(typeof config.layer!=="string"||!(/^[a-zA-Z0-9_.:-]{1,128}$/).test(config.layer))return tr("ui.imagery_layer_error");for(const [key,limit]of[["name",120],["credit",500],["site",512],["license",512]])if(typeof config[key]!=="string"||!config[key].trim()||config[key].length>limit)return tr("ui.imagery_credit_error");if(!imageryPublicUrl(config.site)||!imageryPublicUrl(config.license))return tr("ui.imagery_credit_error");return null;}
function imageryConfigCopy(config){return Object.fromEntries(Object.keys(DEFAULT_IMAGERY).map(key=>[key,config[key]]));}
function imageryPreferences(){try{const rows=JSON.parse(localStorage.getItem(IMAGERY_STORAGE)||"[]");return Array.isArray(rows)?rows.filter(row=>row&&typeof row.id==="string"&&row.id.length>0&&row.id.length<=128&&typeof row.enabled==="boolean"&&!imageryConfigProblem(row.config)).slice(0,IMAGERY_DEVICES).map(row=>({id:row.id,enabled:row.enabled,config:imageryConfigCopy(row.config)})):[];}catch(_){return[];}}
function saveImageryPreference(id,config,enabled){if(typeof id!=="string"||!id||id.length>128||imageryConfigProblem(config))return;const rows=imageryPreferences().filter(row=>row.id!==id);rows.unshift({id,enabled:Boolean(enabled),config:imageryConfigCopy(config)});try{localStorage.setItem(IMAGERY_STORAGE,JSON.stringify(rows.slice(0,IMAGERY_DEVICES)));}catch(_){}}
function imageryPieces(box,width,height){if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)||box[2]<=box[0]||box[2]-box[0]>360||box[3]<=box[1])return[];const south=Math.max(-90,box[1]),north=Math.min(90,box[3]);if(north<=south)return[];const parts=[];let left=box[0];for(let i=0;i<2&&left<box[2]-1e-10;i++){const world=Math.floor((left+180)/360),right=Math.min(box[2],180+world*360);if(right<=left)return[];parts.push({box:[left,south,right,north],request:[left-world*360,south,right-world*360,north],width:Math.max(1,Math.min(IMAGERY_SIZE,Math.ceil(width*(right-left)/(box[2]-box[0])))),height:Math.max(1,Math.min(IMAGERY_SIZE,Math.ceil(height)))});left=right;}return parts;}
function imageryWmsUrl(config,piece){const url=new URL(config.url);for(const key of [...url.searchParams.keys()])if(["service","version","request","layers","styles","srs","crs","bbox","width","height","format"].includes(key.toLowerCase()))url.searchParams.delete(key);for(const [key,value]of Object.entries({SERVICE:"WMS",VERSION:"1.1.1",REQUEST:"GetMap",LAYERS:config.layer,STYLES:"",SRS:"EPSG:4326",BBOX:piece.request.map(value=>value.toFixed(10)).join(","),WIDTH:piece.width,HEIGHT:piece.height,FORMAT:"image/jpeg"}))url.searchParams.set(key,value);return url.href;}
function imageryContains(outer,inner){return outer&&inner&&inner[0]>=outer[0]&&inner[1]>=outer[1]&&inner[2]<=outer[2]&&inner[3]<=outer[3];}
function imageryViewport(svg){if(!svg||!svg.isConnected||!svg.unproject||!svg.mapWorld)return null;const rect=svg.getBoundingClientRect(),screen=svg.mapWorld.getScreenCTM();if(!rect.width||!rect.height||!screen)return null;const inverse=screen.inverse(),corners=[[rect.left,rect.top],[rect.right,rect.bottom]].map(c=>{const point=new DOMPoint(c[0],c[1]).matrixTransform(inverse);return svg.unproject([point.x,point.y]).map(value=>value/1e8);}),box=[Math.min(corners[0][0],corners[1][0]),Math.min(corners[0][1],corners[1][1]),Math.max(corners[0][0],corners[1][0]),Math.max(corners[0][1],corners[1][1])];return{box,width:Math.min(IMAGERY_SIZE,Math.ceil(rect.width)),height:Math.min(IMAGERY_SIZE,Math.ceil(rect.height))};}
function imageryOutline(svg,enabled){svg.classList.toggle("imagery-on",enabled);if(!enabled){svg.querySelectorAll(".imagery-outline").forEach(node=>node.remove());return;}svg.querySelectorAll(".map-stroke,.stakeout-shape,.project-target-corners,.map-scale,.stakeout-aim,.stakeout-track").forEach(node=>{if(node.previousElementSibling?.classList.contains("imagery-outline"))return;const outline=node.cloneNode(false);outline.setAttribute("class","imagery-outline");outline.style.strokeWidth=(parseFloat(getComputedStyle(node).strokeWidth)||2)+6+"px";node.before(outline);});}
function imageryExternalLink(label,url){return h("a",{href:url,target:"_blank",rel:"noopener noreferrer",referrerPolicy:"no-referrer",textRaw:label});}
function imageryCredit(config){const fragments=String(config.credit).split(/(https:\/\/[^\s]+)/g);return[h("b",{textRaw:config.name}),text(" · "),...fragments.map(value=>value.startsWith("https://")&&imageryPublicUrl(value)?imageryExternalLink(value,value):raw(value)),text(" · "),imageryExternalLink(tr("ui.imagery_source"),config.site),text(" · "),imageryExternalLink(tr("ui.imagery_licence"),config.license)];}

function createMapImagery(signal,changed){
const state={enabled:false,phase:"off",deviceEpoch:0,config:{...DEFAULT_IMAGERY}},credit=h("div",{class:"imagery-attribution",hidden:true}),group=document.createElementNS("http://www.w3.org/2000/svg","g");
group.setAttribute("class","imagery-raster");group.setAttribute("aria-hidden","true");
let svg=null,deviceId=null,intent=null,identityEpoch=0,bootId=projectTargetBootKnown?store.state.live?.system?.boot_id??null:null,disposed=false,timer=null,version=0,loaded=[],pending=[],loadedBox=null,loadedResolution=Infinity,pendingBox=null,failed=false,lastRequest=0;
const emit=()=>{credit.hidden=!state.enabled;replace(credit,...imageryCredit(state.config));if(!signal.aborted&&!disposed)changed();};
const phase=value=>{if(state.phase!==value){state.phase=value;emit();}};
const discard=entry=>{clearTimeout(entry.timer);entry.img.onload=entry.img.onerror=null;entry.img.removeAttribute("src");entry.node.remove();};
function cancelPending(){version++;pending.forEach(discard);pending=[];pendingBox=null;}
function clear(){clearTimeout(timer);timer=null;cancelPending();loaded.forEach(discard);loaded=[];loadedBox=null;group.remove();if(svg)imageryOutline(svg,false);}
function sync(){
if(!svg?.mapWorld||!svg.isConnected||!state.enabled)return;
if(group.parentNode!==svg)svg.insertBefore(group,svg.firstChild);
const root=svg.getScreenCTM(),world=svg.mapWorld.getScreenCTM();if(!root||!world)return;
const matrix=root.inverse().multiply(world);group.setAttribute("transform",`matrix(${matrix.a} ${matrix.b} ${matrix.c} ${matrix.d} ${matrix.e} ${matrix.f})`);
for(const entry of loaded.concat(pending)){const box=entry.piece.box,nw=svg.project([box[0]*1e8,box[3]*1e8]),se=svg.project([box[2]*1e8,box[1]*1e8]);entry.node.setAttribute("x",nw[0]);entry.node.setAttribute("y",nw[1]);entry.node.setAttribute("width",se[0]-nw[0]);entry.node.setAttribute("height",se[1]-nw[1]);}
imageryOutline(svg,true);
}
function unavailable(){cancelPending();failed=true;phase("error");}
function request(){
timer=null;if(disposed||signal.aborted||!state.enabled||!deviceId||failed)return;
const view=imageryViewport(svg);if(!view){cancelPending();phase("unplaced");return;}
const resolution=Math.max((view.box[2]-view.box[0])/view.width,(view.box[3]-view.box[1])/view.height);
if(loaded.length&&imageryContains(loadedBox,view.box)&&resolution>=loadedResolution/1.8){phase("ready");return;}
if(pending.length&&imageryContains(pendingBox,view.box))return;
const dx=(view.box[2]-view.box[0])*.125,dy=(view.box[3]-view.box[1])*.125,box=[view.box[0]-dx,view.box[1]-dy,view.box[2]+dx,view.box[3]+dy],pieces=imageryPieces(box,view.width*1.25,view.height*1.25);
if(!pieces.length){clear();phase("unplaced");return;}
const wait=500-(performance.now()-lastRequest);if(wait>0){timer=setTimeout(request,wait);return;}
cancelPending();lastRequest=performance.now();const own=version;pendingBox=box;phase("loading");
for(const piece of pieces){
const node=document.createElementNS("http://www.w3.org/2000/svg","foreignObject"),img=h("img",{alt:"",crossOrigin:"anonymous",referrerPolicy:"no-referrer",decoding:"async",draggable:false});
node.setAttribute("class","imagery-piece");node.setAttribute("data-imagery-bbox",piece.box.join(","));node.style.visibility="hidden";node.append(img);group.append(node);
const entry={node,img,piece,ready:false,timer:null};pending.push(entry);
img.onload=()=>{if(disposed||own!==version||!state.enabled)return;clearTimeout(entry.timer);entry.ready=true;if(pending.every(item=>item.ready)){loaded.forEach(discard);loaded=pending;pending=[];loadedBox=pendingBox;pendingBox=null;loadedResolution=resolution;loaded.forEach(item=>{item.node.style.visibility="visible";item.img.onload=item.img.onerror=null;});sync();phase("ready");update();}};
img.onerror=()=>{if(own===version&&!disposed)unavailable();};entry.timer=setTimeout(()=>{if(own===version&&!disposed)unavailable();},IMAGERY_WAIT);
}
sync();pending.forEach(entry=>{entry.img.src=imageryWmsUrl(state.config,entry.piece);});
}
function update(){if(disposed||signal.aborted||!state.enabled)return;sync();if(timer===null)timer=setTimeout(request,IMAGERY_DEBOUNCE);}
const resizeObserver=new ResizeObserver(update);
async function identify(){const epoch=identityEpoch,id=await loadProjectTargetIdentity(signal,bootId);if(disposed||signal.aborted||epoch!==identityEpoch)return null;deviceId=id;return id;}
const manager={state,credit,
attach(next){if(svg!==next){resizeObserver.disconnect();if(svg)imageryOutline(svg,false);svg=next?.mapWorld?next:null;if(svg)resizeObserver.observe(svg);if(svg&&state.enabled)svg.insertBefore(group,svg.firstChild);else{clear();if(state.enabled)phase("unplaced");}}update();},
update,
start(){if(!imageryPreferences().length)return;identify().then(id=>{if(!id||intent!==null||disposed||signal.aborted)return;const saved=imageryPreferences().find(row=>row.id===id);if(!saved)return;state.config={...saved.config};state.enabled=saved.enabled;failed=false;emit();update();},()=>{});},
toggle(){intent=!state.enabled;state.enabled=intent;failed=false;if(!state.enabled){clear();phase("off");emit();if(deviceId)saveImageryPreference(deviceId,state.config,false);return;}phase("loading");emit();identify().then(id=>{if(!id||disposed||signal.aborted)return;saveImageryPreference(id,state.config,state.enabled);if(state.enabled)update();},()=>{if(state.enabled)unavailable();});},
configure(config){const error=imageryConfigProblem(config);if(error)return error;clear();state.config={...config};state.enabled=false;state.phase="off";intent=false;failed=false;emit();identify().then(id=>{if(id&&!disposed)saveImageryPreference(id,state.config,false);},()=>{});return null;},
retry(){failed=false;cancelPending();if(state.enabled)update();},
checkBoot(next){if(!next||next===bootId)return;if(bootId===null){bootId=next;projectTargetBootKnown=true;if(projectTargetIdentity&&projectTargetIdentity.bootId===null)projectTargetIdentity.bootId=next;return;}bootId=next;manager.resetDevice();},
resetDevice(force=false){if(force){bootId=null;resetProjectTargetConnection();}identityEpoch++;clear();deviceId=null;intent=null;state.enabled=false;state.phase="off";state.config={...DEFAULT_IMAGERY};state.deviceEpoch++;failed=false;if(projectTargetIdentity?.bootId!==bootId)projectTargetIdentity=null;emit();manager.start();},
dispose(){disposed=true;identityEpoch++;resizeObserver.disconnect();clear();state.enabled=false;credit.hidden=true;}
};
signal.addEventListener("abort",()=>manager.dispose(),{once:true});return manager;
}
function mapImageryControls(manager){
const toggle=h("button",{type:"button",class:"btn secondary","data-imagery-toggle":"","aria-pressed":"false",text:tr("ui.imagery_toggle")}),status=h("p",{class:"muted imagery-status",role:"status"}),retry=h("button",{type:"button",class:"btn secondary",text:tr("ui.imagery_retry"),hidden:true}),error=h("p",{class:"notice",role:"alert",hidden:true}),fields={};let dirty=false,deviceEpoch=manager.state.deviceEpoch;
const labels={url:tr("ui.imagery_url"),layer:tr("ui.imagery_layer"),name:tr("ui.imagery_name"),credit:tr("ui.imagery_credit"),site:tr("ui.imagery_website"),license:tr("ui.imagery_licence_link")};
const form=h("form",{class:"imagery-form"},h("p",{class:"muted",text:tr("ui.imagery_service_help")}),...Object.entries(labels).map(([key,label])=>{const input=h("textarea",{name:key,rows:key==="credit"?3:2,value:manager.state.config[key],required:true,maxLength:key==="url"?1024:key==="layer"?128:key==="name"?120:512});fields[key]=input;return h("label",{class:"field"},h("span",{text:label}),input);}),error,h("button",{type:"submit",class:"btn secondary",text:tr("ui.imagery_save")}));
form.addEventListener("input",()=>{dirty=true;});
form.addEventListener("submit",event=>{event.preventDefault();const config=Object.fromEntries(Object.entries(fields).map(([key,input])=>[key,input.value.trim()])),problem=manager.configure(config);if(!problem)dirty=false;error.hidden=!problem;error.classList.toggle("critical",Boolean(problem));error.textContent=problem||"";});
toggle.addEventListener("click",()=>manager.toggle());retry.addEventListener("click",()=>manager.retry());
const section=h("section",{class:"imagery-controls"},h("p",{class:"muted",text:tr("ui.imagery_privacy")}),toggle,status,retry,h("details",{class:"imagery-config"},h("summary",{text:tr("ui.imagery_configure")}),form));
section.update=()=>{const state=manager.state;if(deviceEpoch!==state.deviceEpoch){deviceEpoch=state.deviceEpoch;dirty=false;error.hidden=true;error.classList.remove("critical");}toggle.setAttribute("aria-pressed",String(state.enabled));retry.hidden=!state.enabled||state.phase!=="error";status.textContent=state.phase==="off"?tr("ui.imagery_off"):state.phase==="loading"?tr("ui.imagery_loading"):state.phase==="error"?tr("ui.imagery_failed"):state.phase==="unplaced"?tr("ui.imagery_unplaced"):trText("ui.imagery_ready",null,{source:state.config.name});status.classList.toggle("warn",state.phase==="error");if(!dirty)Object.entries(fields).forEach(([key,input])=>{input.value=state.config[key];});};section.update();return section;
}
function exportUtf8State(){return{remaining:0,min:128,max:191,valid:true};}
function exportUtf8Scan(state,bytes){for(const byte of bytes){if(!state.valid)break;if(state.remaining){if(byte<state.min||byte>state.max){state.valid=false;break;}state.remaining--;state.min=128;state.max=191;}else if(byte<128)continue;else if(byte>=194&&byte<=223)state.remaining=1;else if(byte>=224&&byte<=239){state.remaining=2;state.min=byte===224?160:128;state.max=byte===237?159:191;}else if(byte>=240&&byte<=244){state.remaining=3;state.min=byte===240?144:128;state.max=byte===244?143:191;}else state.valid=false;}return state.valid;}
function exportJsonRecord(){
const meta=Object.create(null),seen=new Set(),known=["record","kind","schema_version","profiles","algorithm","content_sha256","records","active_project_id","active_line_id","auto_distance_m"];
let frames=new Uint8Array(16),depth=0,rootKey=null;
const frame=()=>depth?(frames[(depth-1)>>1]>>(((depth-1)&1)*4))&15:0;
const setFrame=code=>{const index=(depth-1)>>1,shift=((depth-1)&1)*4;frames[index]=(frames[index]&~(15<<shift))|(code<<shift);};
const pushFrame=object=>{if(depth>=16777216){valid=false;return;}if((depth>>1)>=frames.length){const next=new Uint8Array(frames.length*2);next.set(frames);frames=next;}depth++;setFrame(object?8:0);};
let valid=true,started=false,done=false,mode="",raw="",capture=false,keyString=false,escaped=false,unicode=0,literal="",literalAt=0,numberState="";
const whitespace=byte=>byte===32||byte===9||byte===13;
const valueAllowed=()=>!depth?!started:frame()&8?(frame()&7)===3:[0,1].includes(frame()&7);
const store=(type,value)=>{
if(depth!==1||!known.includes(rootKey))return;
if(seen.has(rootKey)){valid=false;return;}seen.add(rootKey);
meta[rootKey]={type,value};
};
const accepted=(type,value)=>{if(!depth){done=true;return;}const code=frame();if(code&8)store(type,value);setFrame((code&8)|4);};
const selected=()=>depth===1&&["record","kind","schema_version","algorithm","content_sha256","records","auto_distance_m"].includes(rootKey);
const finishNumber=()=>{if(!["zero","integer","fraction","exponent-digits"].includes(numberState)){valid=false;return;}accepted("number",capture?Number(raw):undefined);mode="";raw="";};
const numberByte=byte=>{
const digit=byte>=48&&byte<=57,nonzero=byte>=49&&byte<=57;
if(numberState==="sign"){if(!digit)return false;numberState=byte===48?"zero":"integer";}
else if(numberState==="zero"){if(byte===46)numberState="dot";else if(byte===69||byte===101)numberState="exponent";else return false;}
else if(numberState==="integer"){if(digit){}else if(byte===46)numberState="dot";else if(byte===69||byte===101)numberState="exponent";else return false;}
else if(numberState==="dot"){if(!digit)return false;numberState="fraction";}
else if(numberState==="fraction"){if(digit){}else if(byte===69||byte===101)numberState="exponent";else return false;}
else if(numberState==="exponent"){if(byte===43||byte===45)numberState="exponent-sign";else if(digit)numberState="exponent-digits";else return false;}
else if(numberState==="exponent-sign"){if(!digit)return false;numberState="exponent-digits";}
else if(numberState==="exponent-digits"){if(!digit)return false;}
else if(nonzero)numberState="integer";else return false;
if(capture){raw+=String.fromCharCode(byte);if(raw.length>32)valid=false;}return true;
};
function feed(byte){
if(!valid)return;
if(mode==="string"){
if(capture){raw+=String.fromCharCode(byte);if(raw.length>(keyString?128:512)){if(keyString){capture=false;raw="";}else valid=false;}}
if(unicode){if(!/[0-9a-f]/i.test(String.fromCharCode(byte)))valid=false;unicode--;return;}
if(escaped){escaped=false;if(byte===117)unicode=4;else if(![34,92,47,98,102,110,114,116].includes(byte))valid=false;return;}
if(byte===92){escaped=true;return;}
if(byte<32){valid=false;return;}
if(byte!==34)return;
let value;try{if(capture)value=JSON.parse(raw);}catch(_){valid=false;return;}
mode="";raw="";
if(keyString){if(depth===1)rootKey=value;setFrame(10);}else accepted("string",value);
return;
}
if(mode==="literal"){
if(byte!==literal.charCodeAt(literalAt++)){valid=false;return;}
if(literalAt===literal.length){mode="";accepted(literal==="null"?"null":"boolean",undefined);}return;
}
if(mode==="number"){
if(whitespace(byte)||[44,93,125].includes(byte)){finishNumber();if(!valid)return;}
else{if(!numberByte(byte))valid=false;return;}
}
if(whitespace(byte))return;
if(done){valid=false;return;}
const code=frame(),isKey=Boolean(depth&&(code&8)&&[0,1].includes(code&7));
if(byte===34){
if(!isKey&&!valueAllowed()){valid=false;return;}
mode="string";keyString=isKey;capture=isKey?depth===1:selected();raw=capture?'"':"";escaped=false;unicode=0;return;
}
if(byte===58){if(!depth||code!==10)valid=false;else setFrame(11);return;}
if(byte===44){if(!depth||(code&7)!==4)valid=false;else setFrame((code&8)|1);return;}
if(byte===125||byte===93){
if(!depth||Boolean(code&8)!==(byte===125)||![0,4].includes(code&7)){valid=false;return;}
depth--;accepted(code&8?"object":"array",undefined);return;
}
if(!valueAllowed()){valid=false;return;}
if(byte===123||byte===91){
if(!started&&byte!==123){valid=false;return;}
started=true;pushFrame(byte===123);return;
}
if(!depth){valid=false;return;}
capture=selected();raw="";
if(byte===45||byte>=48&&byte<=57){mode="number";numberState=byte===45?"sign":byte===48?"zero":"integer";if(capture)raw=String.fromCharCode(byte);return;}
if([116,102,110].includes(byte)){mode="literal";literal=byte===116?"true":byte===102?"false":"null";literalAt=1;return;}
valid=false;
}
return{feed,finish(){if(mode==="number")finishNumber();return valid&&started&&done&&!mode&&!depth?meta:null;}};
}
function projectCsvHeader(){return "id,type,name,longitude,latitude,altitude_msl_m,altitude_ellipsoid_m,geoid_separation_m,antenna_height_m,ground_height_msl_m,height_reference,line_id,chainage_m,lateral_offset_m,side,fix_status,satellites,hdop,correction_age_sec,samples,rtk_fixed_samples,horizontal_max_deviation_m,vertical_max_deviation_m,gst_samples,gst_horizontal_sigma_mean_m,gst_horizontal_sigma_max_m,gst_vertical_sigma_mean_m,gst_vertical_sigma_max_m,station_id,ntrip_mount,reference_frame,reference_frame_epoch,reference_frame_source,gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note";}
function exportCsvValidator(){
const utf8=exportUtf8State(),expected=projectCsvHeader(),columns=expected.split(",").length;
let valid=true,header="",headerDone=false,phase=0,cells=1,started=false,cr=false;
const endRow=()=>{if(phase===2||cells!==columns)valid=false;phase=0;cells=1;started=false;};
return{scan(bytes){
if(!exportUtf8Scan(utf8,bytes))valid=false;
for(const byte of bytes){
if(!valid)break;
if(!headerDone){if(byte===10){if(header.endsWith("\r"))header=header.slice(0,-1);valid=header===expected;header="";headerDone=true;}else{header+=String.fromCharCode(byte);if(header.length>expected.length+1)valid=false;}continue;}
if(cr){cr=false;if(byte!==10){valid=false;break;}endRow();continue;}
started=true;
if(phase===2){if(byte===34)phase=3;continue;}
if(phase===3&&byte===34){phase=2;continue;}
if(byte===44){cells++;phase=0;continue;}
if(byte===13){cr=true;continue;}
if(byte===10){endRow();continue;}
if(phase===3){valid=false;break;}
if(byte===34){if(phase!==0){valid=false;break;}phase=2;}else phase=1;
}
},complete(){return valid&&utf8.valid&&!utf8.remaining&&headerDone&&!started&&!cr&&phase===0;}};
}
function exportArchiveValidator(){
const utf8=exportUtf8State();let row=exportJsonRecord(),valid=true,bytesInRow=0,records=0,footer=false,integrity=false;
const value=(meta,key,type)=>meta[key]&&meta[key].type===type?meta[key].value:undefined;
const accept=meta=>{
if(!meta||integrity){valid=false;return;}
const kind=value(meta,"record","string");
if(records===0){if(kind!=="header"||value(meta,"kind","string")!=="survey_backup"||value(meta,"schema_version","number")!==5||meta.profiles?.type!=="array")valid=false;}
else if(kind==="integrity"){
if(!footer||value(meta,"algorithm","string")!=="sha256"||!/^[0-9a-f]{64}$/.test(value(meta,"content_sha256","string")||"")||!Number.isSafeInteger(value(meta,"records","number"))||value(meta,"records","number")!==records)valid=false;
integrity=true;return;
}else if(footer||!["project","line","vertex","asset","footer"].includes(kind)){valid=false;return;}
if(kind==="footer"){
if(!["string","null"].includes(meta.active_project_id?.type)||!["string","null"].includes(meta.active_line_id?.type)||!Number.isFinite(value(meta,"auto_distance_m","number")))valid=false;
footer=true;
}
records++;if(!Number.isSafeInteger(records))valid=false;
};
return{scan(bytes){if(!exportUtf8Scan(utf8,bytes))valid=false;for(const byte of bytes){if(!valid)break;if(byte===10){if(!bytesInRow){valid=false;break;}accept(row.finish());row=exportJsonRecord();bytesInRow=0;}else{row.feed(byte);bytesInRow++;}}},complete(){return valid&&utf8.valid&&!utf8.remaining&&bytesInRow===0&&footer&&integrity;}};
}
function projectExportFormats(project){const base=`/api/tracking/export?project_id=${encodeURIComponent(project.id)}`,row=(format,text,type,extension,apiFormat=format)=>{const [label,...rest]=text.split(" – ");return{format,label,description:rest.join(" – "),type,extension,href:`${base}&format=${apiFormat}`};};return[row("geojson",tr("ui.export_geojson"),"application/geo+json","geojson"),row("csv",tr("ui.export_csv"),"text/csv","csv"),row("archive",tr("ui.export_archive"),"application/x-ndjson","ndjson","backup")];}
function exportResponseLength(response,spec){if(response.status!==200||response.headers.get("Content-Type")?.split(";",1)[0].trim().toLowerCase()!==spec.type)return false;const length=response.headers.get("Content-Length");return length===null?null:/^\d+$/.test(length)&&Number.isSafeInteger(Number(length))?Number(length):false;}
function exportValidator(format){if(format==="csv")return exportCsvValidator();if(format==="archive")return exportArchiveValidator();const state=jsonEnvelopeStart(),utf8=exportUtf8State();return{scan(bytes){exportUtf8Scan(utf8,bytes);jsonEnvelopeScan(state,bytes);},complete(){return utf8.valid&&!utf8.remaining&&jsonEnvelopeComplete(state);}};}
const EXPORT_STALL_MS=30000,EXPORT_TICK_MS=1000;
function exportElapsedText(ms){const total=Number.isFinite(ms)&&ms>0?Math.floor(ms/1000):0,hours=Math.floor(total/3600),minutes=Math.floor(total%3600/60),seconds=String(total%60).padStart(2,"0");return hours?`${hours}:${String(minutes).padStart(2,"0")}:${seconds}`:`${minutes}:${seconds}`;}
function exportSizeText(bytes){const size=Number.isFinite(bytes)&&bytes>0?bytes:0;return size<100000?`${fmt(size/1000,0)} kB`:`${fmt(size/1e6,1)} MB`;}
function jsonEnvelopeStart(){return{depth:0,inString:false,escape:false,opened:false,closed:false,invalid:false};}
function jsonEnvelopeScan(state,bytes){for(let i=0;i<bytes.length&&!state.invalid;i++){const byte=bytes[i];if(state.inString){if(state.escape)state.escape=false;else if(byte===92)state.escape=true;else if(byte===34)state.inString=false;continue;}const space=byte===32||byte===9||byte===10||byte===13;if(state.closed){if(!space)state.invalid=true;continue;}if(space)continue;if(byte===123||byte===91){state.opened=true;state.depth+=1;}else if(!state.opened)state.invalid=true;else if(byte===125||byte===93){state.depth-=1;if(state.depth<0)state.invalid=true;else if(state.depth===0)state.closed=true;}else if(byte===34)state.inString=true;}return state;}
function jsonEnvelopeComplete(state){return state.closed&&!state.invalid&&!state.inString&&state.depth===0;}
function exportFailure(error,reason){if(reason==="user")return{kind:"cancelled",text:""};if(reason==="route")return{kind:"route",text:""};if(reason==="stall")return{kind:"stalled",text:""};if(error&&error.message==="Session expired")return{kind:"session",text:""};if(Number.isInteger(error&&error.status))return{kind:"refused",text:localText(error.message)};return{kind:"lost",text:""};}
function exportShareOutcome(error){return!error?"shared":error.name==="AbortError"?"share_cancelled":"share_unavailable";}
function exportPhaseText(outcome,info){const values=info||{},texts={preparing:()=>tr("ui.export_flow_preparing"),transferring:()=>tr("ui.export_flow_transferring"),ready:()=>tr("ui.export_flow_ready"),shared:()=>tr("ui.export_flow_shared"),share_cancelled:()=>tr("ui.export_flow_share_cancelled"),share_unavailable:()=>tr("ui.export_flow_share_unavailable"),downloaded:()=>tr("ui.export_flow_downloaded"),cancelled:()=>tr("ui.export_flow_cancelled"),stalled:()=>tr("ui.export_flow_stalled"),lost:()=>tr("ui.export_flow_lost"),refused:()=>tr("ui.export_flow_refused"),incomplete:()=>tr("ui.export_flow_incomplete")};return Object.keys(texts).includes(outcome)?texts[outcome]().replace(/\{(size|message|seconds)\}/g,(_,name)=>values[name]??""):"";}
function exportMetaText(elapsedMs,bytes,done){const values={elapsed:exportElapsedText(elapsedMs),size:exportSizeText(bytes)};return done?tr("ui.export_flow_meta_done",null,values):bytes===null?tr("export.elapsed",null,values):tr("ui.export_flow_meta",null,values);}
function exportBusy(phase){return phase==="preparing"||phase==="transferring";}
function exportUnhanded(phase,handed){return phase==="ready"&&!handed;}
function exportCloseQuestion(signal,kind="running"){const ready=kind==="ready",text=ready?{title:tr("ui.export_flow_close_ready_title"),text:tr("ui.export_flow_close_ready_text"),stay:tr("ui.export_flow_close_ready_keep"),confirm:tr("ui.export_flow_close_ready_confirm")}:{title:tr("ui.export_flow_close_title"),text:tr("ui.export_flow_close_text"),stay:tr("ui.export_flow_close_stay"),confirm:tr("ui.export_flow_close_confirm")};const opener=document.activeElement,dialog=h("dialog",{class:"action-sheet export-close-question","aria-labelledby":"export-close-title","data-question":kind}),stay=iconButton(text.stay,()=>dialog.close("stay"),"secondary"),cancelExport=iconButton(text.confirm,()=>dialog.close("confirm"),"danger"),onAbort=()=>dialog.close("ended");const answer=new Promise(resolve=>dialog.addEventListener("close",()=>{const value=dialog.returnValue==="confirm",restore=dialog.returnValue!=="ended";signal.removeEventListener("abort",onAbort);dialog.remove();Promise.resolve(dialog.sheetHistory).then(()=>{resolve(value);setTimeout(()=>{if(restore&&opener&&opener.isConnected&&!opener.disabled)opener.focus();},0);});},{once:true}));signal.addEventListener("abort",onAbort,{once:true});dialog.append(h("div",{class:"sheet-form"},h("div",{class:"sheet-grip","aria-hidden":"true"}),h("h2",{id:"export-close-title",text:text.title}),h("p",{class:"muted",text:text.text}),h("div",{class:"sheet-actions"},stay,cancelExport)));overlay.append(dialog);dialog.showModal();stay.focus();return{dialog,answer};}
function exportGeojsonControl(project,{signal,getFormat=()=>"geojson",onBusy=()=>{}}){
let phase="idle",run=null,running=null,file=null,url=null,pending=null,handed=false,closeConfirmed=false,disposed=false,disposerBound=false;
const OUTCOME_KIND={preparing:"running",transferring:"running",ready:"ok",shared:"ok",downloaded:"ok",share_cancelled:"warn",share_unavailable:"warn",cancelled:"warn",stalled:"critical",lost:"critical",refused:"critical",incomplete:"critical"};
const stateMark=ui.stateMark("na",{signal}),caption=h("span",{class:"export-flow-caption"}),phaseText=h("p",{class:"export-flow-phase",role:"status","aria-live":"polite"},stateMark,caption),meta=h("p",{class:"export-flow-meta"}),name=h("p",{class:"export-flow-name",hidden:true}),actions=h("div",{class:"export-flow-actions"}),status=h("div",{class:"export-flow-status",hidden:true},phaseText,meta,name,actions);
const start=ui.button("secondary",{label:tr("export.start"),signal,onActivate:()=>running||(running=begin().finally(()=>{running=null;}))}),node=h("div",{class:"export-flow",role:"group","data-export":getFormat(),"aria-label":tr("export.transfer"),"data-phase":"idle","data-outcome":""},start,status);
stateMark.hidden=true;start.dataset.exportAction="start";
const button=(name,label,handler,kind,attrs)=>{const item=ui.button(kind,{label,signal,onActivate:handler});item.dataset.exportAction=name;for(const [key,value]of Object.entries(attrs||{}))item.setAttribute(key,value);return item;};
const focusStart=()=>setTimeout(()=>{if(start.isConnected&&!start.disabled&&!disposed)start.focus();},0);
const show=(outcome,values)=>{const message=outcome?exportPhaseText(outcome,values):"",kind=OUTCOME_KIND[outcome];node.dataset.outcome=outcome||"";if(caption.textContent!==message)caption.textContent=message;stateMark.hidden=!kind;if(kind){status.dataset.kind=kind;stateMark.update({state:kind==="running"?"busy":kind==="critical"?"fail":kind});}else delete status.dataset.kind;};
const enter=(next,items)=>{phase=next;node.dataset.phase=next;status.hidden=next==="idle";if(items)replace(actions,items);if(!exportBusy(next))start.update({label:next==="idle"?tr("export.start"):tr("ui.export_flow_retry")});};
const release=()=>{if(url)URL.revokeObjectURL(url);url=null;file=null;handed=false;name.hidden=true;name.textContent="";};
const dispose=()=>{disposed=true;release();guardExportSheetClose(signal,null);if(pending)pending.dialog.close("ended");};
const askClose=()=>{const kind=exportBusy(phase)?"running":exportUnhanded(phase,handed)?"ready":null;if(!kind)return true;if(!pending){const question=exportCloseQuestion(signal,kind);pending={dialog:question.dialog,answer:question.answer.then(answer=>{pending=null;if(answer)closeConfirmed=true;return answer===true;})};}return pending.answer;};
const shareFile=async()=>{const shared=file;let error=null;try{await navigator.share({files:[shared],title:project.name});}catch(caught){error=caught||{};}if(disposed||file!==shared)return;const outcome=exportShareOutcome(error);if(outcome==="shared")handed=true;show(outcome,{size:exportSizeText(shared.size)});};
const download=()=>{if(!file)return;if(!url)url=URL.createObjectURL(file);const link=h("a",{href:url,download:file.name,hidden:true});node.append(link);link.click();link.remove();handed=true;show("downloaded",{size:exportSizeText(file.size)});};
const discard=()=>{release();enter("idle",[]);show("");meta.textContent="";start.focus();};
const readyActions=()=>{let canShare=false;try{canShare=Boolean(navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}));}catch(_){canShare=false;}return[canShare?button("share",tr("ui.export_share"),shareFile,"primary",{"data-export":node.dataset.fileFormat+"-share"}):[],button("download",tr("ui.export_download"),download,"secondary",{"data-export":node.dataset.fileFormat+"-download"}),button("discard",tr("ui.export_flow_discard"),discard,"secondary")];};
const end=reason=>{if(run&&!run.reason){run.reason=reason;run.controller.abort();}};
async function begin(){
if(run||disposed||signal.aborted)return;
release();
if(!disposerBound){disposerBound=true;signal.addEventListener("abort",dispose,{once:true});}
const spec=projectExportFormats(project).find(item=>item.format===getFormat());if(!spec)throw new TypeError(tr("export.invalid_format"));
const filename=`${project.name}.${spec.extension}`,controller=new AbortController(),current=run={controller,reason:null},startedAt=performance.now(),chunks=[],validator=exportValidator(spec.format);
let received=0,lastData=startedAt,reader=null,outcome=null,failure=null,streamed=false;
const checkAbort=()=>{if(controller.signal.aborted)throw new DOMException("Aborted","AbortError");},receive=bytes=>{checkAbort();chunks.push(bytes);received+=bytes.byteLength;validator.scan(bytes);lastData=performance.now();};
const forward=()=>end("route"),onVisibility=()=>{if(document.visibilityState==="visible")lastData=performance.now();};
const timer=setInterval(()=>{meta.textContent=exportMetaText(performance.now()-startedAt,streamed?received:null,false);if((phase==="preparing"||streamed)&&document.visibilityState==="visible"&&performance.now()-lastData>=EXPORT_STALL_MS)end("stall");},EXPORT_TICK_MS);
signal.addEventListener("abort",forward,{once:true});document.addEventListener("visibilitychange",onVisibility);
onBusy(true);enter("preparing",[button("cancel",tr("ui.export_flow_cancel"),()=>end("user"),"secondary")]);show("preparing");meta.textContent=exportMetaText(0,null,false);
try{
const response=await api.request(spec.href,{signal:controller.signal,timeout:null,keepBodySignal:true});checkAbort();
const length=exportResponseLength(response,spec);
if(length===false){outcome="incomplete";controller.abort();throw new TypeError();}
streamed=typeof response.body?.getReader==="function";lastData=performance.now();enter("transferring");show("transferring");
if(streamed){reader=response.body.getReader();for(;;){const {done,value}=await reader.read();checkAbort();if(done)break;receive(value);}reader.releaseLock();reader=null;}
else{
const bytes=await new Promise((resolve,reject)=>{
let settle=(ok,value)=>{controller.signal.removeEventListener("abort",abort);settle=null;if(ok)resolve(value);else reject(value);};
const abort=()=>{if(settle)settle(false,new DOMException("Aborted","AbortError"));};
controller.signal.addEventListener("abort",abort,{once:true});
const body=Promise.resolve().then(()=>{checkAbort();return typeof response.arrayBuffer==="function"?response.arrayBuffer():typeof response.blob==="function"?response.blob().then(blob=>blob.arrayBuffer()):Promise.reject(new TypeError());});
body.then(value=>{if(settle)settle(true,value);},error=>{if(settle)settle(false,error);});
if(controller.signal.aborted)abort();
});
receive(new Uint8Array(bytes));
}
checkAbort();
if((length===null||length===received)&&validator.complete()){file=new File(chunks,filename,{type:spec.type});node.dataset.fileFormat=spec.format;name.textContent=filename;name.hidden=false;outcome="ready";}else outcome="incomplete";
}catch(error){
if(reader)try{await reader.cancel();}catch(_){}
if(reader)try{reader.releaseLock();}catch(_){}
reader=null;failure=exportFailure(error,current.reason);
}finally{
chunks.length=0;clearInterval(timer);document.removeEventListener("visibilitychange",onVisibility);signal.removeEventListener("abort",forward);run=null;onBusy(false);
}
if(pending)pending.dialog.close("ended");
if(disposed||signal.aborted||failure&&failure.kind==="route"){release();phase="cancelled";if(!closeConfirmed&&failure?.kind==="route")showWarning(exportPhaseText("cancelled"),"export");return;}
meta.textContent=exportMetaText(performance.now()-startedAt,received,true);
if(outcome==="ready"){const items=readyActions().flat();enter("ready",items);show("ready",{size:exportSizeText(file.size)});items[0].focus();return;}
const kind=outcome||failure.kind;enter(kind==="cancelled"?"cancelled":"failed",[]);show(kind,{size:exportSizeText(received),message:failure&&failure.text,seconds:Math.round(EXPORT_STALL_MS/1000)});focusStart();
}
guardExportSheetClose(signal,askClose);
node.setFormat=()=>{if(!run)node.dataset.export=getFormat();};
return node;
}
const EXPORT_SHEET_GUARDS=new WeakMap();
let projectSheetOwner=null;
function exportSheetOpen(){return Boolean(overlay.querySelector("dialog.export-sheet[open]"));}
function guardExportSheetClose(sheetSignal,guard){if(guard===null)EXPORT_SHEET_GUARDS.delete(sheetSignal);else EXPORT_SHEET_GUARDS.set(sheetSignal,guard);}
async function openProjectSheet(project,tracking,section,signal,opener=document.activeElement){
const from=location.hash;
if(signal.aborted||leavingDocument)return;
while(projectSheetOwner){
const existing=projectSheetOwner;
if(existing.signal===signal&&existing.id===project.id){if(existing.dialog.open)existing.select(section);return existing.result;}
if(existing.dialog.open){
const allowed=await requestSheetClose(existing.dialog);
if(signal.aborted||leavingDocument||location.hash!==from||!allowed)return;
if(projectSheetOwner!==existing)continue;
}
await existing.result;if(signal.aborted||leavingDocument||location.hash!==from)return;
}
const sheetController=new AbortController(),sheetSignal=sheetController.signal,formats=projectExportFormats(project),locked=projectActionLock(project,tracking||{}),known=Number.isFinite(project.feature_count)&&project.feature_count>=0;
let busy=false,format="geojson",chosen=null,dialog,owner;
const description=h("p",{class:"muted"}),busyText=tr("export.busy"),recordingText=tr("ui.project_menu_locked");
const mutations=[
{key:"rename",label:localText("Rename"),run:()=>renameProject(project)},
{key:"archive",label:localText("Archive"),run:()=>archiveProject(project),blocked:locked,subtitle:known?tr("export.capacity",null,{count:capacityNumber(project.feature_count)}):tr("export.capacity_unknown")},
{key:"delete",label:tr("ui.project_delete"),run:()=>deleteProject(project),blocked:locked}
].map(item=>{const button=ui.button(item.key==="delete"?"danger":"secondary",{label:item.label,subtitle:item.subtitle,signal:sheetSignal,disabled:item.blocked,reason:item.blocked?recordingText:null,onActivate:async()=>{if(busy||signal.aborted||item.blocked)return;const allowed=await dialog.closeGuard();if(allowed===true&&dialog.open&&!signal.aborted&&!sheetSignal.aborted){chosen=item.run;dialog.close("action");}}});button.dataset.projectAction=item.key;return{...item,button};});
const select=value=>{if(value==="project"&&!busy)(mutations.find(item=>!item.button.disabled)||mutations[0]).button.focus();};
const formatOptions=()=>formats.map(item=>({value:item.format,label:item.label,disabled:busy,reason:busy?tr("export.running"):null})),selector=ui.segmented({label:tr("export.format"),value:format,options:formatOptions(),signal:sheetSignal,onChange:value=>{format=value;description.textContent=formats.find(item=>item.format===value).description;control.setFormat();}});
selector.querySelectorAll("button").forEach((button,index)=>{button.dataset.exportFormat=formats[index].format;});
const control=exportGeojsonControl(project,{signal:sheetSignal,getFormat:()=>format,onBusy:value=>{
busy=value;if(signal.aborted||sheetSignal.aborted)return;
selector.update({options:formatOptions()});
mutations.forEach(item=>item.button.update({disabled:busy||item.blocked,reason:busy?busyText:item.blocked?recordingText:null}));
}});
description.textContent=formats[0].description;
const fact=(label,value)=>h("div",{class:"export-fact"},h("dt",{textRaw:label}),h("dd",{class:"num",textRaw:value})),frames=frameTallyText(project.frames);
const scope=quantity(project.line_count,"line","lines")+" · "+quantity(project.point_count,"object point","object points")+" · "+(known?trText("export.points",null,{count:capacityNumber(project.feature_count)}):"—");
const exportPanel=h("section",{class:"project-export-panel","data-project-panel":"export"},selector,description,h("dl",{class:"export-facts"},fact(tr("export.scope"),scope),frames?fact(tr("export.frame"),frames):[]),h("p",{class:"muted",text:tr("export.duration")}),control,h("p",{class:"muted export-share-hint",text:tr("ui.export_share_hint")}));
const projectPanel=h("section",{class:"project-actions-panel","data-project-panel":"project"},ui.sectionLabel(tr("export.more")),h("div",{class:"project-menu-actions"},mutations[0].button,mutations[1].button),h("section",{class:"project-menu-danger"},mutations[2].button));
dialog=ui.sheet({title:trText("export.title",null,{name:project.name}),submit:null,signal:sheetSignal,className:"project-sheet export-sheet project-menu-sheet",content:[exportPanel,projectPanel],onCreate:(node,refs)=>{
node.closeGuard=()=>{const guard=EXPORT_SHEET_GUARDS.get(sheetSignal);return guard?guard():true;};
refs.cancel.addEventListener("click",event=>{event.preventDefault();event.stopImmediatePropagation();requestSheetClose(node);},true);
node.addEventListener("cancel",event=>{event.preventDefault();requestSheetClose(node);});
node.addEventListener("close",()=>{signal.removeEventListener("abort",abort);sheetController.abort();},{once:true});
}});
const abort=()=>{if(dialog.open)dialog.close("cancel");};signal.addEventListener("abort",abort,{once:true});
select(section);
const result=dialog.result.then(()=>{if(chosen&&!signal.aborted&&!leavingDocument&&location.hash===from)return chosen();}).finally(()=>{if(projectSheetOwner===owner)projectSheetOwner=null;if(!signal.aborted&&!leavingDocument&&location.hash===from&&opener?.isConnected&&!opener.disabled&&document.activeElement!==opener)opener.focus();});
owner=projectSheetOwner={dialog,signal,id:project.id,select,result};return result;
}
function openProjectExport(project,signal,opener=document.activeElement){return openProjectSheet(project,store.state.tracking,"export",signal,opener);}
function projectViewSignature(project,tracking){const t=tracking||{},frames=project.frames||{};return JSON.stringify([project.name,project.line_count,project.point_count,project.updated_at,(t.projects||[]).find(item=>item.id===t.active_project_id)?.name,t.active_project_id===project.id,Boolean(t.active_line),t.control_checks||[],Object.prototype.hasOwnProperty.call(frames,"unknown"),frames.unknown,project.mixed_frames?frames:null,Boolean(project.mixed_frames),Boolean(project.unknown_frames),project.frame_assignment||null]);}
let validatedProjectView=null;
function takeValidatedProjectView(route,entry){const taken=validatedProjectView;validatedProjectView=null;return taken&&route&&taken.path===route.path&&taken.entry===entry?taken:null;}
let projectFocusFresh=true;addEventListener("hashchange",()=>{projectFocusFresh=true;});
function projectTabFor(route,saved,fresh){const tabs=["lines","points","stakeout"],focus=route.params.focus==="import"?"stakeout":route.params.focus,tab=saved&&saved.tab;return fresh&&tabs.includes(focus)?focus:tabs.includes(tab)?tab:"lines";}
function projectStakeoutPanel(panel,project,tracking,signal){if(typeof mountProjectTargets==="function")mountProjectTargets(panel,project,tracking,signal);}
async function mountProjectDetail(tracking,signal,cached,metadata){
const route=currentRoute();
const id=route.params.id||"",lineCtx={signal,query:`&project_id=${encodeURIComponent(id)}`};
const project=tracking.projects.find(item=>item.id===id);
const showMissing=()=>{frameRunEndProject(route.params.id,localText("Project not found"));if(lineCtx.lineSheet)lineCtx.lineSheet.reader.abort();projectChrome(null,null,signal);replace(main,h("div",{class:"empty-state"},h("h2",{text:"Project not found"}),h("p",{text:"It may have been deleted or restored from another backup."}),h("a",{class:"btn primary",href:"/#projects",text:"Back to projects"})));setConnection("Project not found","error");};
frameMissingHandlerSet(signal,showMissing);
if(!project){showMissing();return;}
projectChrome(project,tracking,signal);
const frame=frameBlockMount(project,signal),order=frame.begin();
const metadataStamp=metadata?staleStamp(metadata.savedAt):null;
let map=cached?cached.map:null,mapBoot=cached?cached.bootId??null:store.state.live?.system?.boot_id??null,mapStopped=false,mapTimer=null,mapBusy=false;
if(!cached){
const reading=new AbortController(),stop=()=>reading.abort();signal.addEventListener("abort",stop,{once:true});
replace(main,h("div",{class:"project-workspace","data-project-map-loading":""},h("div",{class:"map-canvas project-map-pending"},projectMapStatus("loading",project,stop,signal)),h("section",{class:"map-panel project-info"},projectHeader(project,tracking,signal),metadataStamp,frame.node)));
try{map=await api.json(`/api/tracking/map?limit=500&project_id=${encodeURIComponent(project.id)}`,{signal:reading.signal,timeout:PROJECT_READ_TIMEOUT});}
catch(caught){const cancelled=reading.signal.aborted,error=cancelled?null:caught;if(signal.aborted||caught.name==="AbortError"&&!cancelled)throw caught;renderProjectWithoutMap(project,tracking,signal,error,metadataStamp);if(metadata)metadata.read.then(result=>{if(signal.aborted)return;if(result.error){setStampState(metadataStamp,"failed");return;}frame.take(result.tracking,order);const fresh=frame.tracking,found=(fresh.projects||[]).find(item=>item.id===project.id);store.set({tracking:fresh});if(!found){forgetTrackingCache(project.id);showMissing();return;}renderProjectWithoutMap(found,fresh,signal,error);});return;}
if(signal.aborted)return;
cachePut(route,{tracking:frame.tracking||tracking,map,bootId:mapBoot});if(!metadata)setConnection("Map updated","ok");
}
const live={};
let selectedLine=null,selectedPoint=null,centerPosition=false;const pointDetail=h("div",{class:"point-detail","aria-live":"polite"}),markLine=lineCtx.mark=line=>{selectedLine=line.id;selectedPoint=null;selectTab("lines");lineList.querySelectorAll(".line-row").forEach(item=>item.classList.toggle("selected",item.dataset.lineId===selectedLine));redrawGraphic(live.current_fix);},showLine=line=>openLineSheet(line,lineCtx);lineCtx.back=(id,fromMap)=>(fromMap&&main.querySelectorAll(".map-line")[(map.lines||[]).findIndex(item=>item.id===id)]||[...lineList.children].find(item=>item.dataset.lineId===id)||tabs.tabFor("lines")).focus();
const lineList=h("div",{class:"line-list"}),drawLineList=()=>replace(lineList,...(map.lines||[]).map(line=>
h("button",{type:"button",class:"line-row"+(line.id===selectedLine?" selected":""),"data-line-id":line.id,onclick:()=>showLine(line)},
h("span",{},h("b",{textRaw:line.name}),h("small",{text:`${line.vertex_count==null?"—":quantity(line.vertex_count,"point","points")} · ${fmt(line.length_m,1)} m`})),
h("span",{class:"state-tag",textRaw:lineStateText(line.state)}),h("span",{"aria-hidden":"true",textRaw:"›"}))));drawLineList();
const controls=h("div",{class:"control-list"},...(tracking.control_checks||[]).map(item=>{const complete=Number(item.measurements)>=2,horizontal=Number(item.horizontal_delta_m||0),vertical=Number(item.vertical_delta_m||0);return dataRow(capacityText("Control · {name}",{name:item.name}),complete?controlCheckText(item):localText("Second measurement missing"),complete&&horizontal<=CONTROL_TOLERANCE_H_M&&Math.abs(vertical)<=CONTROL_TOLERANCE_V_M?"ok":"warn");}));
const pointTypes=[...new Set((map.points||[]).map(point=>point.type))],pointFilter=h("select",{"aria-label":localText("Filter object points")},h("option",{value:"",text:"All object points"}),...pointTypes.map(type=>h("option",{value:type,text:tr("asset."+type,type)}))),pointList=h("div",{class:"point-list"});
const drawPointList=()=>{const wanted=pointFilter.value;replace(pointList,...(map.points||[]).filter(point=>!wanted||point.type===wanted).map(point=>h("button",{type:"button",class:"point-row"+(point.id===selectedPoint?" selected":""),onclick:()=>showPoint(point)},h("span",{class:"point-symbol type-"+point.type+" shape-"+(POINT_SHAPES[point.type]||"square"),"aria-hidden":"true"}),h("span",{},h("b",{textRaw:point.name||localText("Unnamed point")}),h("small",{text:tr("asset."+point.type,point.type)})))));};
const showPoint=point=>{selectedPoint=point.id;selectedLine=null;selectTab("points");const measurement=point.measurement||{},accuracy=measurement.receiver_accuracy||point.receiver_accuracy||{},observation=measurement.accuracy_observation||{},quality=measurement.quality||{},horizontal=accuracy.horizontal_sigma_mean_m==null?(accuracy.horizontal_sigma_m==null?accuracy.semi_major_sigma_m:accuracy.horizontal_sigma_m):accuracy.horizontal_sigma_mean_m,vertical=accuracy.vertical_sigma_mean_m==null?(accuracy.vertical_sigma_max_m==null?accuracy.altitude_sigma_m:accuracy.vertical_sigma_max_m):accuracy.vertical_sigma_mean_m,samples=observation.samples==null?accuracy.samples:observation.samples,durationSec=observation.duration_sec,legacy=measurement.precision==="legacy_float32",position=decimalText(positionText(point.coordinate,legacy)),heights=heightRows(point),recorded=recordedUtc(measurement),reasons=(quality.reasons||[]).map(reason=>tr("quality."+reason,reason.replaceAll("_"," "))),profiles=map.profiles||{},profileLimits=measurement.profile_id?profiles[measurement.profile_id]:null,limitsLine=gateLimitsLine(profileLimits),profileRow=measurement.profile_id?dataRow(tr("ui.gate_profile"),[String(measurement.profile_id).replace(/^profile-/,"").slice(0,8),limitsLine&&decimalText(limitsLine)].filter(Boolean).join(" · "),"gate-profile"):[],badge=h("span",{class:"quality-badge "+(quality.accepted===false?"critical":"ok"),text:quality.accepted===false?"Quality rejected":"Quality accepted"});replace(pointDetail,h("section",{class:"point-card"},h("div",{class:"point-detail-title"},h("h3",{textRaw:point.name||localText("Unnamed point")}),badge),dataRow("Type",tr("asset."+point.type,point.type)),point.note?dataRow("Note",point.note):[],dataRow("Position",position),legacy?h("span",{class:"quality-badge warn precision-badge",text:tr("ui.precision_legacy")}):[],heights.rows.map(row=>dataRow(row.label,decimalText(row.value),"height-row")),heights.hint?h("p",{class:"muted height-hint",role:"status",text:heights.hint}):[],recorded?[dataRow(recorded.label,recorded.text,"recorded-row"+(recorded.unsynced?" warn":"")),recorded.unsynced?h("span",{class:"quality-badge warn clock-badge",role:"status","data-notice":"clock-unsynced",text:recorded.warning}):[]]:[],h("div",{class:"point-quality-grid"},dataRow("Horizontal 1σ",horizontal==null?null:`${fmt(horizontal,3)} m`),dataRow("Vertical 1σ",vertical==null?null:`${fmt(vertical,3)} m`),dataRow("Fix",fixLabel({qual:measurement.fix_quality,fix_status_text:measurement.fix_status})),dataRow("Satellites",measurement.satellites),dataRow("HDOP",measurement.hdop==null?null:fmt(measurement.hdop,2)),dataRow("Correction age",measurement.correction_age_sec==null?null:`${fmt(measurement.correction_age_sec,1)} s`),dataRow("Samples",samples),dataRow("Measurement duration",durationSec==null?null:`${fmt(durationSec,1)} s`),dataRow("Reference station",measurement.station_id),dataRow("GST source",accuracy.source)),profileRow,reasons.length?notice(reasons.join(" · "),"critical"):[],point.chainage_m==null?[]:dataRow("Chainage",`${fmt(point.chainage_m,2)} m`)));drawPointList();redrawGraphic(live.current_fix);};pointFilter.value=(projectMapState.get(project.id)||{}).pointFilter||"";pointFilter.addEventListener("change",()=>{projectMapState.set(project.id,Object.assign({},projectMapState.get(project.id),{pointFilter:pointFilter.value}));drawPointList();});drawPointList();
const targetLayer=createProjectTargetLayer(project.id,signal,()=>{targetControls.update();targetLegend.hidden=!targetLayer.state.enabled;redrawGraphic(live.current_fix);}),targetControls=projectTargetControls(targetLayer,project.id),targetLegend=h("span",{class:"project-target-legend",hidden:true},h("i",{class:"legend-target"}),text(tr("ui.map_targets_plan")),...STAKEOUT_STATUSES.map(status=>{const mark=stakeoutStatusMark(status);return h("span",{"data-plan-status":status},h("span",{"aria-hidden":"true",textRaw:mark.symbol}),text(mark.text));}));
const imagery=createMapImagery(signal,()=>imageryControls.update()),imageryControls=mapImageryControls(imagery);
const mapOptions=()=>Object.assign({selectedLine,selectedPoint,centerPosition,onLine:showLine,onPoint:showPoint},targetLayer.options());
const projectCounts=h("p",{class:"muted project-counts"}),linePanel=h("section",{id:"project-lines"},lineList),pointPanel=h("section",{id:"project-points"},pointFilter,pointList,pointDetail),stakeoutPanel=h("section",{id:"project-stakeout"});
const saveTab=tab=>projectMapState.set(project.id,Object.assign({},projectMapState.get(project.id),{tab})),tabItems=counts=>[{id:"lines",label:tr("project.tab_lines"),count:capacityNumber(counts.line_count),panel:linePanel},{id:"points",label:tr("project.tab_points"),count:capacityNumber(counts.point_count),panel:pointPanel},{id:"stakeout",label:tr("stakeout.entry"),panel:stakeoutPanel}];
const tabs=ui.tabs({label:tr("project.features"),items:tabItems(project),value:projectTabFor(route,projectMapState.get(project.id),projectFocusFresh),onChange:saveTab,signal}),selectTab=tab=>{tabs.update({value:tab});saveTab(tab);};projectFocusFresh=false;
tabs.classList.add("project-tabs");for(const tab of ["lines","points","stakeout"])tabs.tabFor(tab).dataset.projectTab=tab;saveTab(tabs.kitModel().value);projectStakeoutPanel(stakeoutPanel,project,tracking,signal);
const drawCounts=()=>{const counts=map.truncated?project:{line_count:(map.lines||[]).length,point_count:(map.points||[]).length};projectCounts.textContent=projectMetadata(Object.assign({},project,counts));tabs.update({items:tabItems(counts)});};drawCounts();
const frameSlot=frame.node,syncFrameNotice=frame.sync,frameFocus=frameSlot.contains(document.activeElement)&&document.activeElement;
const panel=h("section",{class:"map-panel project-info"},projectHeader(project,tracking,signal,projectCounts),frameSlot,
tabs,linePanel,pointPanel,stakeoutPanel,controls);
const legend=h("div",{class:"map-legend"},h("span",{},h("i",{class:"legend-line"}),text("Survey line")),h("span",{},h("i",{class:"legend-point"}),text("Object point")),h("span",{},h("i",{class:"legend-position"}),text("Receiver")),...pointTypes.map(type=>h("span",{},h("i",{class:"point-symbol type-"+type+" shape-"+(POINT_SHAPES[type]||"square")}),text(tr("asset."+type,type))))),canvas=h("div",{class:"map-canvas"}),stamp=cached?staleStamp(cached.savedAt):metadataStamp;
const persisted=projectMapState.get(project.id)||{},view={zoom:persisted.zoom||1,panX:persisted.panX||0,panY:persisted.panY||0};let mapGraphic=null,minus=null,plus=null,menuOpen=Boolean(persisted.menuOpen);const layers=Object.assign({line:true,point:true,position:true},persisted.layers||{});
legend.append(targetLegend);
const saveMapState=()=>projectMapState.set(project.id,Object.assign({},projectMapState.get(project.id),view,{layers:Object.assign({},layers),menuOpen}));
const applyTransform=()=>{const {zoom,panX,panY}=view;if(!mapGraphic||!mapGraphic.mapWorld){saveMapState();return;}mapGraphic.mapWorld.style.transform=`translate(${panX}px,${panY}px) scale(${zoom})`;mapGraphic.querySelectorAll(".map-point,.map-position").forEach(marker=>marker.style.transform=`scale(${1/zoom})`);mapGraphic.querySelectorAll(".project-target-layer .stakeout-target").forEach(marker=>marker.setAttribute("transform",`translate(${marker.dataset.x} ${marker.dataset.y}) scale(${1/zoom})`));mapGraphic.querySelectorAll(".map-line").forEach(node=>node.toggleAttribute("hidden",!layers.line));mapGraphic.querySelectorAll(".map-point").forEach(node=>node.toggleAttribute("hidden",!layers.point));mapGraphic.querySelectorAll(".map-position").forEach(node=>node.toggleAttribute("hidden",!layers.position));if(mapGraphic.scaleText)mapGraphic.scaleText.textContent=`${Number((mapGraphic.scaleMetres/zoom).toPrecision(2))} m`;if(minus)minus.update({disabled:zoom<=.5,reason:zoom<=.5?"50 %":null});if(plus)plus.update({disabled:zoom>=4,reason:zoom>=4?"400 %":null});saveMapState();imagery.attach(mapGraphic);};
const changeZoom=next=>{view.zoom=Math.max(.5,Math.min(4,Math.round(next*10)/10));applyTransform();};
const layerButton=(label,key)=>{const button=ui.button("secondary",{label:localText(label),signal,onActivate:()=>{layers[key]=!layers[key];button.setAttribute("aria-pressed",String(layers[key]));applyTransform();}});button.setAttribute("aria-pressed",String(layers[key]));return button;};
const mapButton=(symbol,label,action)=>{const button=ui.button("secondary",{label:symbol,signal,onActivate:action});if(symbol==="⛶"){const icon=document.createElementNS("http://www.w3.org/2000/svg","svg"),path=document.createElementNS(icon.namespaceURI,"path");icon.setAttribute("viewBox","0 0 24 24");icon.setAttribute("aria-hidden","true");path.setAttribute("d","M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5");icon.append(path);button.update({content:icon});}button.setAttribute("aria-label",localText(label));button.title=localText(label);return button;};
const drawMap=fix=>{mapGraphic=mapSvg(map,fix,mapOptions());minus=mapButton("−",tr("project.zoom_out"),()=>changeZoom(view.zoom-.5));plus=mapButton("+",tr("project.zoom_in"),()=>changeZoom(view.zoom+.5));
const menu=h("details",{class:"map-menu"},h("summary",{text:tr("project.layers")}),h("div",{class:"map-layers"},layerButton("Lines","line"),layerButton("Points","point"),layerButton("Receiver","position")),targetControls,imageryControls);menu.open=menuOpen;menu.addEventListener("toggle",()=>{menuOpen=menu.open;saveMapState();});
const tools=h("div",{class:"map-tools"},plus,minus,mapButton("◎","Center position",()=>{centerPosition=true;redrawGraphic(live.current_fix);}),mapButton("⛶","Fit project",()=>{centerPosition=false;view.zoom=1;view.panX=view.panY=0;redrawGraphic(live.current_fix);}));
const note=map.truncated?h("p",{class:"project-map-note",role:"status",text:tr("project.map_simplified")}):[];
replace(canvas,mapGraphic,tools,menu,stamp||[],note,legend,imagery.credit);if(mapGraphic.tagName==="svg"){bindMapGestures(mapGraphic,view,applyTransform);applyTransform();}};
const redrawGraphic=fix=>{const graphic=mapSvg(map,fix,mapOptions());mapGraphic.replaceWith(graphic);mapGraphic=graphic;if(graphic.tagName==="svg")bindMapGestures(graphic,view,applyTransform);applyTransform();};
drawMap(live.current_fix);
replace(main,h("div",{class:"map-workspace project-workspace"},canvas,panel));if(frameFocus)frameFocus.focus();const savedSelection=projectMapState.get(project.id)||{};if(savedSelection.selectionLabel)setTimeout(()=>{if(signal.aborted||currentRoute().path!==route.path)return;const target=[...main.querySelectorAll(".map-line,.map-point")].find(node=>node.getAttribute("aria-label")===savedSelection.selectionLabel);if(target&&target.matches(".map-line")){const line=(map.lines||[])[[...main.querySelectorAll(".map-line")].indexOf(target)];if(line)markLine(line);}else if(target)target.dispatchEvent(new MouseEvent("click",{bubbles:true}));},0);main.addEventListener("click",event=>{const feature=event.target.closest&&event.target.closest(".map-line,.map-point");if(feature){const state=projectMapState.get(project.id)||{};state.selectionLabel=feature.getAttribute("aria-label");projectMapState.set(project.id,state);}},{signal});
let mapConfirmed=!cached||Boolean(cached.mapConfirmed),trackingConfirmed=!metadata&&(!cached||Boolean(cached.validated)),rerender=null;
const confirmStamp=()=>{if(!stamp||!mapConfirmed||!trackingConfirmed||stamp.dataset.stamp==="fresh")return;setStampState(stamp,"fresh");if(metadata)stamp.remove();setConnection("Map updated","ok");},failStamp=()=>{if(stamp&&stamp.dataset.stamp==="refreshing")setStampState(stamp,"failed");};
confirmStamp();
const clearSelection=()=>{selectedLine=selectedPoint=null;if(lineCtx.lineSheet)lineCtx.lineSheet.reader.abort();replace(pointDetail);const state=projectMapState.get(project.id);if(state)delete state.selectionLabel;};
const refreshMap=async()=>{
if(mapStopped||signal.aborted)return;
if(document.hidden||mapBusy)return;mapBusy=true;
try{
if(measurementRequestActive)return;
const next=await api.json("/api/ui/live",{signal,timeout:4000});if(mapStopped||signal.aborted)return;
live.current_fix=next.current_fix;live.current_quality=next.current_quality;
acceptLive(next);targetLayer.checkBoot(next.system?.boot_id);imagery.checkBoot(next.system?.boot_id);syncFrameNotice(next);
if(mapBoot===null)mapBoot=next.system?.boot_id??null;
const kind=mapRefreshKind(map,next,mapBoot);
if(kind!=="none"){
const answer=await api.json(`/api/tracking/map?limit=500&project_id=${encodeURIComponent(project.id)}${kind==="delta"?`&since_revision=${Number(map.revision)||0}`:""}`,{signal,timeout:PROJECT_READ_TIMEOUT});
if(mapStopped||signal.aborted)return;
const full=!(answer&&answer.delta);map=mergeMapDelta(map,answer);
if(full){forgetTrackingCache();clearSelection();drawMap(next.current_fix);drawLineList();drawPointList();drawCounts();mapBoot=next.system?.boot_id??mapBoot;}
else{redrawGraphic(next.current_fix);drawLineList();drawPointList();drawCounts();}
}else if(mapGraphic&&mapGraphic.updatePosition){if(centerPosition)mapGraphic.setStale(fixIsStale(next.current_fix));else mapGraphic.updatePosition(next.current_fix);}
cachePut(route,{tracking:frame.tracking||tracking,map,bootId:mapBoot});mapConfirmed=true;confirmStamp();
}catch(error){if(!mapStopped&&!signal.aborted){live.current_fix=null;live.current_quality=null;if(mapGraphic&&mapGraphic.updatePosition)mapGraphic.updatePosition(null);setConnection("Map update failed","error");failStamp();}}
finally{mapBusy=false;if(rerender&&!mapStopped&&!signal.aborted){const confirmed=rerender;rerender=null;confirmed();}if(!mapStopped&&!signal.aborted&&!document.hidden)mapTimer=setTimeout(refreshMap,2000);}
};
targetLayer.start();imagery.start();
mapTimer=setTimeout(refreshMap,0);signal.addEventListener("abort",()=>clearTimeout(mapTimer),{once:true});
document.addEventListener("visibilitychange",()=>{if(document.hidden||mapStopped||signal.aborted||mapBusy)return;clearTimeout(mapTimer);mapTimer=setTimeout(refreshMap,0);},{signal});
const dropped=()=>{if(signal.aborted)return;const now=frame.tracking,found=(now.projects||[]).find(item=>item.id===project.id);if(found&&projectViewSignature(found,now)===projectViewSignature(project,tracking)){trackingConfirmed=true;confirmStamp();}else failStamp();};
if(metadata||cached&&!cached.validated)(metadata?metadata.read.then(result=>{if(result.error)throw result.error;return result.tracking;}):api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT})).then(answer=>{if(signal.aborted)return;frame.take(answer,order);const fresh=frame.tracking,found=(fresh.projects||[]).find(item=>item.id===project.id);if(!found){forgetTrackingCache(project.id);mapStopped=true;targetLayer.dispose();imagery.dispose();clearTimeout(mapTimer);showMissing();return;}store.set({tracking:fresh});if(projectViewSignature(found,fresh)!==projectViewSignature(project,tracking)){const again=()=>{validatedProjectView={path:route.path,entry:cachePut(route,{tracking:frame.tracking,map,bootId:mapBoot}),mapConfirmed};renderRoute();};rerender=()=>{if(!frameRunDefer(project.id,signal,again,dropped))again();};if(!mapBusy){const confirmed=rerender;rerender=null;confirmed();}return;}trackingConfirmed=true;confirmStamp();},error=>{if(!signal.aborted&&error.name!=="AbortError")failStamp();});
}
function lineSheetFacts(result){const r=result||{},start=r.created_at,end=r.finished_at,minutes=Number.isSafeInteger(start)&&start>0&&Number.isSafeInteger(end)&&end>=start?Math.floor((end-start)/60):null;return[{label:localText("Recorded vertices"),value:capacityNumber(r.vertex_count||0)},{label:tr("project.line_length"),value:r.length_m==null?"—":fmt(r.length_m,1)+" m"},...(minutes==null?[]:[{label:tr("project.line_duration"),value:`${Math.floor(minutes/60)} h ${String(minutes%60).padStart(2,"0")} min`}]),{label:localText("Accepted quality"),value:`${r.quality_accepted_count||0} / ${r.quality_total_count||0}`}];}
function lineStateText(state){return state==="recording"?tr("measuring.running"):state==="paused"?tr("project.line_paused"):state==="finished"?tr("project.line_finished"):"—";}
function openLineSheet(line,ctx){
if(ctx.signal.aborted)return;if(ctx.lineSheet)ctx.lineSheet.reader.abort();
const sheet={reader:pageLife(ctx.signal),result:null},signal=sheet.reader.signal,own=()=>ctx.lineSheet===sheet&&!signal.aborted,fromMap=document.activeElement?.matches(".map-line");
const body=h("div",{class:"project-line-body","aria-live":"polite"},ui.progress({label:tr("state.loading"),indeterminate:true,signal})),points=h("div"),say=r=>`${deviceDateText(r.created_at)} · ${lineStateText(r.state)}`,path=`/api/tracking/line?line_id=${encodeURIComponent(line.id)}${ctx.query}`;
const drawPoints=()=>{const lineResult=sheet.result,rows=(lineResult.vertices||[]).map(vertex=>{const accuracy=vertex.receiver_accuracy||{},horizontal=accuracy.horizontal_sigma_max_m==null?(accuracy.horizontal_sigma_m==null?accuracy.semi_major_sigma_m:accuracy.horizontal_sigma_m):accuracy.horizontal_sigma_max_m,vertical=accuracy.vertical_sigma_max_m==null?accuracy.altitude_sigma_m:accuracy.vertical_sigma_max_m,step=vertex.vertical_step_m,recordedVertex=recordedUtc(vertex);return h("div",{class:"vertex-row"+(Math.abs(Number(step||0))>.5?" warn":"")},h("b",{text:`V-${vertex.number}`}),h("span",{text:vertex.fix_status||'—'}),h("span",{text:`HDOP ${vertex.hdop==null?'—':vertex.hdop}`}),h("span",{text:`H/V ${fmt(horizontal,3)} / ${fmt(vertical,3)} m`}),recordedVertex?h("small",{class:"vertex-time",text:`${recordedVertex.label}: ${recordedVertex.text==null?"—":recordedVertex.text}`},recordedVertex.unsynced?h("span",{class:"quality-badge warn clock-badge",title:recordedVertex.warning,text:tr("ui.clock_unsynced_short")}):[]):[],h("small",{text:`${vertex.satellites||0} sat · ${localText("Source")} ${vertex.source||'—'} · RTCM ${vertex.correction_age_sec==null?'—':fmt(vertex.correction_age_sec,1)+' s'}${vertex.segment_length_m==null?'':` · +${fmt(vertex.segment_length_m,2)} m`}${step==null?'':` · ΔV ${Number(step)>=0?'+':''}${fmt(step,3)} m`}`},vertex.precision==="legacy_float32"?h("span",{class:"quality-badge warn precision-badge",text:tr("ui.precision_legacy_short"),title:tr("ui.precision_legacy")}):[]));}),more=lineResult.has_more_vertices?iconButton("Load more line points",async()=>{try{const next=await api.json(`${path}&offset=${lineResult.vertices.length}`,{signal});if(!own())return;lineResult.vertices.push(...(next.vertices||[]));lineResult.has_more_vertices=next.has_more_vertices;drawPoints();}catch(error){if(own())replace(points,notice(error.message,"critical"));}},"secondary"):[];replace(points,h("div",{class:"vertex-list"},...rows),more);};
ctx.lineSheet=sheet;ctx.mark(line);
const dialog=ui.sheet({signal,className:"project-line-sheet",title:line.name,description:say(line),submit:null,content:body,actions:[ui.button("secondary",{label:tr("project.line_show"),signal,onActivate:()=>dialog.close()})],onCreate:node=>node.addEventListener("close",()=>{if(!signal.aborted)ctx.back(line.id,fromMap);sheet.reader.abort();if(ctx.lineSheet===sheet)ctx.lineSheet=null;},{once:true})});
api.json(path,{signal}).then(lineResult=>{if(!own())return;sheet.result=lineResult;dialog.update({description:say(lineResult)});drawPoints();replace(body,ui.card({content:lineSheetFacts(lineResult).map(fact=>dataRow(fact.label,fact.value))}),...(lineResult.warnings||[]).map(value=>notice(tr("survey."+value,value.replaceAll('_',' ')),"warn")),Number(lineResult.legacy_vertex_count)>0?notice(legacyVerticesText(lineResult.legacy_vertex_count),"warn"):[],ui.disclosure({title:tr("project.line_points"),open:false,signal,content:points}));},error=>{if(own())replace(body,notice(error.message,"critical"));});
}
function projectMetadata(project){return `${quantity(project.line_count,"line","lines")} · ${quantity(project.point_count,"object point","object points")} · ${tr("project.updated",null,{date:deviceDateText(project.updated_at)})}`;}
function projectActiveName(tracking){return(tracking.projects||[]).find(item=>item.id===tracking.active_project_id)?.name||(tracking.active_project_id?tr("project.active_unknown"):tr("project.no_active"));}
function projectHeader(project,tracking,signal,counts){return h("header",{class:"project-header"},counts||h("p",{class:"muted project-counts",textRaw:projectMetadata(project)}),h("div",{class:"project-activation"},project.id===tracking.active_project_id?[notice("Active project for field recording","ok"),h("a",{class:"btn secondary",href:"/#measure",text:tr("ui.go_measure")})]:h("p",{textRaw:trText("project.inactive",null,{name:projectActiveName(tracking)})})));}
function projectExportAction(project,tracking,signal,button){const model={onActivate:()=>{openProjectSheet(project,tracking,"export",signal).then(null,showError);}};if(button)button.update(model);else{button=ui.button("secondary",Object.assign({label:tr("project.export"),className:"header-action-wide",signal},model));button.dataset.action="project-export";}return button;}
let projectChromeOwner=null;
function projectChrome(project,tracking,signal){
let own=projectChromeOwner;if(!own||own.signal!==signal)own=projectChromeOwner={signal};
const parent=routeParent(currentRoute()),title=project?project.name:routeTitle("project"),model={onActivate:()=>activateProject(project,signal)};
if(project){own.exportButton=projectExportAction(project,tracking,signal,own.exportButton);if(own.activate)own.activate.update(model);else own.activate=ui.button("primary",Object.assign({label:localText("Activate for measurement"),signal},model));}
const action=project?own.exportButton:null,bar=project&&project.id!==tracking.active_project_id?own.activate:null;
if(own.action!==action)shell.setHeader({kind:"sub",title,context:parent.title,back:parent,action,signal});else if(own.title!==title&&!signal.aborted)$("view-title").textContent=title;
if(own.bar!==bar)shell.setActionBar(bar,"single",signal);
Object.assign(own,{title,action,bar});
}
function projectMapStatus(kind,project,detail,signal){
const loading=kind==="loading",started=performance.now(),elapsed=h("span",{"data-map-elapsed":""}),count=Number.isFinite(project.feature_count)&&project.feature_count>=0?capacityNumber(project.feature_count):"—";
const cause=h("p",{"data-part":"cause"},loading?[trText("project.map_loading_cause",null,{count})," ",elapsed]:kind==="failed"?[tr("ui.project_map_unavailable"),h("small",{text:detail.message||String(detail)})]:tr("ui.loading_cancelled"));
const action=ui.button("secondary",{label:loading?tr("ui.loading_cancel"):localText("Try again"),signal,onActivate:loading?detail:()=>renderRoute()}),node=h("section",{class:"project-map-status","data-state-form":"","data-project-map-status":kind},h("b",{"data-part":"state",textRaw:loading?localText("Loading project map"):tr("project.map_missing")}),cause,action);
if(loading){action.dataset.action="map-cancel";const timer=setInterval(()=>{const seconds=loadingElapsedSeconds(started,performance.now());if(!node.isConnected||signal.aborted)clearInterval(timer);else if(seconds!==null)elapsed.textContent=tr("ui.loading_elapsed",null,{seconds});},LOADING_TEXT_DELAY_MS);}
else if(kind==="failed")cause.setAttribute("data-notice","map-unavailable");
return node;
}
function renderProjectWithoutMap(project,tracking,signal,error,stamp){
const status=projectMapStatus(error?"failed":"cancelled",project,error,signal),slot=frameBlockMount(project,signal).node,active=document.activeElement,held=active&&active.closest("[data-project-map-status]"),kept=slot.contains(active);
projectChrome(project,tracking,signal);
const own=projectChromeOwner,live=tracking.active_project_id===project.id;
if(!own.targets||own.live!==live){if(own.work)own.work.abort();const work=new AbortController();signal.addEventListener("abort",()=>{work.abort();own.targets=own.work=null;},{once:true,signal:work.signal});Object.assign(own,{work,live,targets:h("section",{id:"project-stakeout","aria-label":tr("stakeout.entry")})});projectStakeoutPanel(own.targets,project,tracking,work.signal);}
replace(main,h("div",{class:"project-workspace","data-project-fallback":""},h("div",{class:"map-canvas project-map-pending"},status),h("section",{class:"map-panel project-info"},projectHeader(project,tracking,signal),stamp,slot,own.targets)));if(held)status.querySelector("button").focus();else if(kept)active.focus();if(error)setConnection("Map update failed","error");
}
async function activateProject(project,signal){const controller=activeController,path=currentRoute().path,owned=()=>!leavingDocument&&controller&&controller===activeController&&controller.signal===signal&&!signal.aborted&&currentRoute().path===path;if(!owned())return;try{const answer=await selectProject(project.id,projectChoice(signal));forgetTrackingCache();if(answer.retired)return;showSuccess("Project activated for measurement");if(owned())renderRoute();}catch(error){if(owned()&&!error.notEmitted&&!error.retired)showError(error);}}
function projectActionLock(project,tracking){return Boolean(tracking.active_line&&project.id===tracking.active_project_id);}
function returnToProjects(life){if(life&&life.aborted)return;if(currentRoute().path==="projects")renderRoute();else location.hash="projects";}
async function renameProject(project){const life=pageLife(activeController&&activeController.signal),live=life.signal;let values;try{values=await modal({signal:live,title:"Rename project",fields:[{name:"name",label:"Project name",value:project.name,required:true,maxLength:80}],submit:"Rename"});if(!values||live.aborted)return;await trackingAction("rename_project",{project_id:project.id,name:values.name},undefined,live);forgetTrackingCache(project.id);returnToProjects(live);}catch(error){if(error.notEmitted)return;if(!trackingWriteUncertain("rename_project",error))return showError(error);await reconcileTrackingWrite("project:"+project.id,trText("projects.unconfirmed",null,{name:project.name}),fresh=>{const shown=(fresh.projects||[]).some(item=>item.id===project.id&&item.name===values.name);return storageObserved(shown?values.name:project.name,shown);});returnToProjects(live);}finally{life.abort();}}
async function deleteProject(project){const life=pageLife(activeController&&activeController.signal),live=life.signal;try{const values=await modal({signal:live,title:"Delete project",description:trText("export.delete_text",null,{name:project.name,points:Number.isFinite(project.feature_count)?capacityNumber(project.feature_count):"—"}),fields:[{name:"confirm",label:"Project name",required:true,validate:value=>value===project.name,validationMessage:"The project name does not match."}],submit:"Delete project",danger:true});if(!values||live.aborted)return;setConnection("Deleting project …","warn");await trackingAction("delete_project",{project_id:project.id},undefined,live);forgetTrackingCache(project.id);returnToProjects(live);showSuccess(capacityText("Project “{name}” deleted",{name:project.name}));}catch(error){if(error.notEmitted)return;if(!trackingWriteUncertain("delete_project",error)){setConnection("Project was not deleted","error");return showError(error);}await reconcileTrackingWrite("project:"+project.id,trText("projects.unconfirmed",null,{name:project.name}),fresh=>storageObserved(project.name,!(fresh.projects||[]).some(item=>item.id===project.id)));returnToProjects(live);}finally{life.abort();}}
async function archiveProject(project,returnToStatus=false,pick){
const life=pageLife(activeController&&activeController.signal);try{
const run=await maintenanceAction("archive",project&&project.id,{action:"archive_project",raise:true,get running(){return trText("export.archiving",null,{name:project.name});},
ask:async signal=>pick?project=await pick(signal):await modal({signal,title:"Archive project",description:capacityText("Create and verify an archive of “{name}”, then free {count} points? An existing pause remains in place; recording never resumes automatically.",{name:project.name,count:Number.isFinite(project.feature_count)&&project.feature_count>=0?capacityNumber(project.feature_count):"—"}),submit:"Archive project"})&&project,
send:signal=>trackingAction("archive_project",{project_id:project.id},undefined,signal),
done:()=>({kind:"ok",text:capacityText("Project “{name}” archived",{name:project.name}),ttl:FEEDBACK_SUCCESS_MS}),
check:fresh=>storageObserved(project.name,(fresh.archives||[]).some(item=>item.project_id===project.id)&&!(fresh.projects||[]).some(item=>item.id===project.id))}).catch(error=>{dismissFeedback("maintenance");throw error;});
if(run.outcome!=="succeeded")return;
forgetTrackingCache(project.id);
if(!returnToStatus)returnToProjects(life.signal);else if(!life.signal.aborted)location.hash=MEASURE_ROUTE;
}finally{life.abort();}
}
async function reactivateArchive(item){const life=pageLife(activeController&&activeController.signal),shown=result=>({kind:result.cleanup_pending?"warn":"ok",text:result.cleanup_pending?tr("ui.reactivation_cleanup_pending"):result.archive_retained?tr("ui.reactivation_already_retained"):result.already_active?tr("ui.reactivation_already_active"):capacityText("Project “{name}” reactivated",{name:item.name}),ttl:result.cleanup_pending?FEEDBACK_NOTICE_MS:FEEDBACK_SUCCESS_MS});try{const run=await maintenanceAction("reactivate",item.id,{action:"reactivate_archive",ask:signal=>modal({title:"Reactivate project",signal,description:trText("projects.reactivate_text",null,{name:item.name,points:libraryCount(item.point_count,"point","points")}),submit:"Reactivate"}),send:signal=>runReactivation(item,signal),done:shown,check:fresh=>(fresh.projects||[]).some(project=>project.id===item.project_id)?shown({already_active:true,archive_retained:(fresh.archives||[]).some(archive=>archive.id===item.id)}):storageObserved(item.name,false)});if(run.outcome!=="succeeded")return;const result=run.result;reportLegacySkipped(result);forgetTrackingCache(item.project_id);if(!life.signal.aborted)renderRoute();}finally{life.abort();}}
async function deleteArchive(item){const life=pageLife(activeController&&activeController.signal),deleted=trText("ui.archive_deleted",null,{name:item.name});try{const run=await maintenanceAction("delete_archive",item.id,{action:"delete_archive",running:trText("projects.archive_deleting",null,{name:item.name}),ask:signal=>modal({signal,title:tr("ui.archive_delete_title"),description:trText("projects.archive_delete_text",null,{name:item.name,points:libraryCount(item.point_count,"point","points"),lines:libraryCount(item.line_count,"line","lines")}),fields:[{name:"confirm",label:"Project name",required:true,validate:value=>value===item.name,validationMessage:"The project name does not match."}],submit:tr("ui.archive_delete_submit"),danger:true}),send:signal=>trackingAction("delete_archive",{archive_id:item.id},undefined,signal),done:result=>result&&result.stakeout_cleanup==="pending"?{kind:"warn",text:deleted+" "+tr("projects.sets_pending"),ttl:FEEDBACK_NOTICE_MS}:{kind:"ok",text:deleted,ttl:FEEDBACK_SUCCESS_MS},check:fresh=>storageObserved(item.name,!(fresh.archives||[]).some(entry=>entry.id===item.id))});if(run.outcome!=="succeeded")return;forgetTrackingCache(item.project_id);if(!life.signal.aborted)renderRoute();}finally{life.abort();}}


const FRAME_RELOAD_MS=10000;
const frameRuns=new Map();let frameBlockRepaint=null,frameBlockUpdate=null,frameMissingHandler=null,frameTicker=0;
function frameAssignmentDate(assignment){const at=assignment&&assignment.assigned_at,year=Number.isSafeInteger(at)&&at>0?new Date((at+946684800)*1e3).getUTCFullYear():0;return year>=2024&&year<=2099?deviceDateText(at):null;}
function frameRecording(project,obs,fresh){return obs?obs.recording?fresh?"live":"loaded":false:project&&project.progress==="recording"?"loaded":false;}
function frameAssignmentState(project,{run=null,recording=false,online=true}={}){const p=project||{},frames=p.frames||{},assignment=p.frame_assignment&&typeof p.frame_assignment==="object"?p.frame_assignment:null,unknown=Number.isSafeInteger(frames.unknown)&&frames.unknown>0?frames.unknown:0,others=Object.keys(frames).filter(key=>key!=="unknown"&&!(assignment&&key===assignment.reference_frame)),lock=online===false?tr("shell.pill_lost"):recording==="live"?tr("frame.recording"):recording==="loaded"?tr("frame.recording_loaded"):null,kind=run?"busy":assignment?"assigned":unknown?"unknown":p.mixed_frames?"mixed":"none",free=kind!=="busy";return{kind,phase:run?run.phase:null,runKind:run?run.kind:null,count:run?run.count:null,unknown,tally:others.length&&(kind==="mixed"||unknown||assignment)?frameTallyText(frames):null,assignment,date:assignment?frameAssignmentDate(assignment):null,assign:kind==="unknown"?{reason:lock}:null,change:free&&assignment?{reason:lock}:null,revoke:free&&assignment?{reason:online===false?tr("shell.pill_lost"):null}:null};}
function frameSameAssignment(values,preview){const current=preview&&preview.assignment,text=value=>String(value==null?"":value).trim();return Boolean(current)&&preview.new_unknown===0&&text(values.reference_frame)===text(current.reference_frame)&&text(values.reference_frame_epoch)===text(current.reference_frame_epoch);}
function frameWriteUncertain(error){const status=error&&error.status;return!Number.isInteger(status)||status>=500&&status!==503;}
function frameOnPage(id){const route=currentRoute();return route.view==="project"&&route.params.id===id;}
function frameRunOwned(run){return frameRuns.get(run.projectId)===run&&!run.ended&&run.controller===activeController&&!run.controller.signal.aborted&&!leavingDocument&&!document.hidden&&navigator.onLine!==false&&frameOnPage(run.projectId);}
function frameRunStart(project,kind="assign"){const controller=activeController,counts=Object.values(project.frames||{});if(frameRuns.has(project.id)||!controller||controller.signal.aborted)return null;const run={projectId:project.id,name:project.name||project.id,kind,phase:kind==="revoke"?"confirm":"check",started:performance.now(),count:counts.length&&counts.every(Number.isSafeInteger)?counts.reduce((a,b)=>a+b,0):null,controller,sheet:new AbortController(),ended:false,confirmed:false,settling:false,deferred:null};run.end=()=>frameRunEnd(run,tr("frame.ended"));run.hide=()=>{if(document.hidden)run.end();};controller.signal.addEventListener("abort",run.end);document.addEventListener("visibilitychange",run.hide);frameRuns.set(project.id,run);if(!frameTicker)frameTicker=setInterval(frameRunTick,1000);frameRepaint();return run;}
function frameRunPhase(run,phase){if(frameRuns.get(run.projectId)!==run||run.ended)return false;run.phase=phase;frameRepaint();return true;}
function frameRunEnd(run,note){if(run.ended||run.confirmed)return;run.ended=true;run.sheet.abort();if(note)showFeedback({key:"frame:"+run.projectId,kind:"info",text:run.name+": "+note});if(!run.settling)frameRunRelease(run);}
function frameRunEndProject(projectId,note){const run=frameRuns.get(projectId);if(!run||run.confirmed)return;frameRunDrop(run);frameRunEnd(run,note);}
function frameRunDrop(run){const dropped=run.deferred&&run.dropped;run.deferred=null;if(dropped)dropped();}
function frameRunRelease(run){if(frameRuns.get(run.projectId)!==run)return;frameRuns.delete(run.projectId);run.controller.signal.removeEventListener("abort",run.end);document.removeEventListener("visibilitychange",run.hide);if(!frameRuns.size){clearInterval(frameTicker);frameTicker=0;}frameRepaint();const again=run.deferred,sheet=projectSheetOwner,fire=()=>{if(run.controller===activeController&&!run.controller.signal.aborted&&!document.hidden&&frameOnPage(run.projectId))again();};run.deferred=null;if(!again)return;if(sheet)sheet.result.then(fire,fire);else fire();}
function frameRunDefer(projectId,signal,fn,dropped){const run=frameRuns.get(projectId);if(!run||run.ended||run.controller.signal!==signal)return false;run.deferred=fn;run.dropped=dropped;return true;}
function frameRunTick(){for(const node of main.querySelectorAll("[data-frame-elapsed]")){const run=frameRuns.get(node.getAttribute("data-frame-elapsed"));if(run)node.textContent=frameElapsedText(run);}}
function frameElapsedText(run){return trText("ui.loading_elapsed",null,{seconds:Math.floor((performance.now()-run.started)/1000)});}
function frameRepaint(){if(frameBlockRepaint)frameBlockRepaint();}
function frameMissingHandlerSet(signal,fn){frameMissingHandler={signal,fn};signal.addEventListener("abort",()=>{if(frameMissingHandler&&frameMissingHandler.signal===signal)frameMissingHandler=null;});}
function frameAssignmentLabel(assignment){return assignment.reference_frame_epoch?capacityText("{frame}, epoch {epoch}",{frame:assignment.reference_frame,epoch:assignment.reference_frame_epoch}):assignment.reference_frame;}
function frameAssignmentPreviewText(preview){const parts=(preview.lines||[]).slice(0,5).map(line=>(line.name||line.id)+": "+line.count);if(preview.more_lines>0)parts.push(capacityText("{count} more lines",{count:preview.more_lines}));if(preview.points>0)parts.push(capacityText("object points: {count}",{count:preview.points}));const sentences=[capacityText("{count} RTK points of this project have no recorded reference frame ({parts}).",{count:preview.total,parts:parts.join(", ")})];if(preview.other_unknown>0)sentences.push(capacityText("{count} points without an RTK solution keep the frame “unknown”.",{count:preview.other_unknown}));sentences.push(localText("Points with a recorded frame keep it. Coordinates are not transformed; the frame you enter is your statement about the correction service used then."),tr("frame.rtk_note"));return sentences.join(" ");}
function frameAssignmentCounts(preview){const p=preview||{},count=key=>Number.isSafeInteger(p[key])&&p[key]>=0?p[key]:null;return{affected:count("total"),unknown:count("other_unknown"),recorded:count("recorded_frame_count")};}
function frameAssignmentValues(preview,project,setup){const current=(preview||{}).assignment,source=current||(setup&&setup.values)||{},text=key=>typeof source[key]==="string"?source[key]:"";return{reference_frame:text("reference_frame"),reference_frame_epoch:text("reference_frame_epoch")};}
function frameAssignmentScope(preview){const counts=frameAssignmentCounts(preview),rows=[["affected",tr("frame.count_affected")],["unknown",tr("frame.count_unknown")],["recorded",tr("frame.count_recorded")]];return ui.card({content:[ui.sectionLabel(tr("frame.scope")),...rows.map(([key,label])=>h("div",{class:"frame-scope-row","data-frame-count":key},h("span",{textRaw:label}),h("b",{textRaw:counts[key]===null?"—":capacityNumber(counts[key])})))]});}
async function frameReadPreview(projectId){if(reactivationRun)throw new Error(tr("ui.reactivation_busy"));const result=await(await api.write("/api/tracking","POST",{action:"frame_assignment_preview",project_id:projectId},"application/json",120000)).json();delete result.tracking_live;delete result.tracking_performance;return result;}
function frameLatchConfirm(run,form,node){form.addEventListener("submit",()=>{if(node.returnValue!=="submit"||run.confirmed||run.ended)return;if(frameRunOwned(run)){run.confirmed=true;frameRunPhase(run,"save");}else frameRunEnd(run,tr("frame.ended"));});}
function frameNotSent(run,error){showFeedback({key:"frame:"+run.projectId,kind:"critical",text:run.name+": "+(error?localText(rejectionInfo(error).text):reactivationRun?tr("ui.reactivation_busy"):tr("ui.action_refused_reload"))});frameRunRelease(run);}
function frameReported(run,error,text){if(error)showFeedback({key:"frame:"+run.projectId,kind:"critical",text:run.name+": "+localText(rejectionInfo(error).text)});else showSuccess(run.name+": "+text);run.deferred=null;frameRunRelease(run);return frameOnPage(run.projectId);}
function openFrameSheet(run,preview,project,setup){
const current=preview.assignment,initial=frameAssignmentValues(preview,project,setup),same=h("p",{id:"frame-same-reason",class:"frame-same-reason",hidden:true,text:tr("frame.same")});
const intro=current?[frameBlockText(trText("frame.change_current",null,{count:capacityNumber(current.count)}),frameAssignmentLabel(current)),preview.new_unknown>0?frameBlockText(trText("frame.change_new",null,{count:capacityNumber(preview.new_unknown)})):null]:[];
return ui.sheet({signal:run.sheet.signal,className:"frame-assignment-sheet",title:current?tr("frame.change"):tr("ui.frame_assign_title"),description:frameAssignmentPreviewText(preview),content:current?[...intro,frameAssignmentScope(preview),same]:frameAssignmentScope(preview),fields:[
{name:"reference_frame",label:tr("ui.reference_frame"),required:true,maxLength:40,value:initial.reference_frame,placeholder:"ETRS89"},
{name:"reference_frame_epoch",label:tr("ui.reference_frame_epoch"),maxLength:16,value:initial.reference_frame_epoch,placeholder:"2010.0"}
],submit:tr("frame.assign_count",null,{count:capacityNumber(preview.total)}),onCreate:(node,refs)=>{frameLatchConfirm(run,refs.form,node);const sync=()=>{const fields=refs.form.elements,locked=frameSameAssignment({reference_frame:fields.reference_frame.value,reference_frame_epoch:fields.reference_frame_epoch.value},preview);same.hidden=!locked;refs.save.disabled=locked;if(locked)refs.save.setAttribute("aria-describedby",same.id);else refs.save.removeAttribute("aria-describedby");};if(current){refs.form.addEventListener("input",sync);sync();}}});
}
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
async function frameReadStored(run){
const id=run.projectId,key="frame:"+id,owner=run.controller,block=frameBlockUpdate&&frameBlockUpdate.signal===owner.signal?frameBlockUpdate:null,seq=block?block.begin():0;
frameRunPhase(run,"read");forgetTrackingCache(id);
showFeedback({key,kind:"warn",text:run.name+": "+tr("frame.uncertain")});
let fresh=null;try{fresh=await api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT});dismissFeedback(key);}catch(error){showFeedback({key,kind:"critical",text:run.name+": "+localText(rejectionInfo(error).text)});}
const found=fresh&&block&&owner===activeController?block.take(fresh,seq):false;
frameRunDrop(run);frameRunRelease(run);
if(found===false)return;store.set({tracking:fresh});if(!found&&frameMissingHandler&&frameMissingHandler.signal===owner.signal)frameMissingHandler.fn();
}
async function revokeReferenceFrame(shown){
const project=Object.assign({},shown);if(!project.frame_assignment)return;const run=frameRunStart(project,"revoke");if(!run)return;
const dialog=ui.confirm({signal:run.sheet.signal,title:tr("ui.frame_revoke_title"),description:capacityText("{count} points go back to the frame “unknown”. Recorded frames and coordinates do not change.",{count:project.frame_assignment.count}),confirmLabel:tr("ui.frame_revoke_action"),danger:true,onCreate:(node,refs)=>frameLatchConfirm(run,refs.form,node)});
if(!await dialog.result||!run.confirmed){frameRunEnd(run,null);return frameRunRelease(run);}
try{await api.csrf();}catch(error){return frameNotSent(run,error);}
if(!csrfToken||reactivationRun)return frameNotSent(run,null);
let failure=null;try{await trackingAction("revoke_reference_frame",{project_id:project.id,assignment_token:project.frame_assignment.token},120000);}catch(error){failure=error;}
if(failure&&frameWriteUncertain(failure))return frameReadStored(run);
const here=frameReported(run,failure,localText("Frame assignment undone"));forgetTrackingCache(project.id);if(here)renderRoute();
}
function frameProjectMerge(project,fresh){const next=Object.assign({},project);for(const key of ["frames","mixed_frames","unknown_frames","progress"])if(key in fresh)next[key]=fresh[key];next.frame_assignment=fresh.frame_assignment||null;return next;}
function frameBlockText(text,label){const [before,after]=text.split("{frame}");return h("p",{},before,label==null?[]:h("span",{"data-locale-exempt":"",textRaw:label}),after||"");}
function frameAssignmentBlock(project,s,signal){
if(s.kind==="none")return [];
const run=frameRuns.get(project.id),parts=[],actions=[],action=(label,gate,onActivate)=>{const button=ui.button("secondary",{label,signal,disabled:Boolean(gate.reason),reason:gate.reason||"",onActivate});actions.push(button);return button;},mix=()=>frameBlockText(trText("ui.frame_mix_warning",null,{frames:s.tally})),note=()=>frameBlockText(tr("frame.check_note"));
if(s.kind==="busy"){const count=s.count===null?"—":capacityNumber(s.count),label=s.runKind==="revoke"?tr("ui.frame_revoke_title"):{check:trText("frame.checking",null,{count}),save:trText("frame.saving",null,{count}),read:tr("frame.uncertain")}[s.phase]||tr("frame.preparing");parts.push(ui.progress({label,indeterminate:true}),h("span",{"data-frame-elapsed":project.id,textRaw:frameElapsedText(run)}));if(s.runKind!=="revoke"&&(s.phase==="check"||s.phase==="save"))parts.push(note());}
else if(s.kind==="assigned"){parts.push(frameBlockText(trText("frame.assigned",null,{count:capacityNumber(s.assignment.count),date:s.date||tr("frame.date_unknown")}),frameAssignmentLabel(s.assignment)));if(s.unknown)parts.push(frameBlockText(trText("frame.still_unknown",null,{count:capacityNumber(s.unknown)})),note());if(s.tally)parts.push(mix());action(tr("frame.change"),s.change,()=>{assignReferenceFrame(project);}).setAttribute("data-action","change-frame");action(tr("ui.frame_revoke_action"),s.revoke,()=>{revokeReferenceFrame(project);}).setAttribute("data-action","revoke-frame");}
else if(s.kind==="unknown"){parts.push(s.tally?mix():frameBlockText(trText("frame.unknown_points",null,{count:capacityNumber(s.unknown)})));action(tr("ui.frame_assign_action"),s.assign,()=>{assignReferenceFrame(project);}).setAttribute("data-action","assign-frame");}
else parts.push(mix(),frameBlockText(tr("frame.mixed_nothing")));
return h("section",{class:"frame-block","data-frame-block":s.kind},ui.stateMark(s.kind==="busy"?"busy":s.kind==="assigned"&&!s.unknown&&!s.tally?"ok":"warn"),h("div",{class:"frame-block-body"},parts,actions.length?h("div",{class:"frame-block-actions"},actions):[]));
}
function frameBlockMount(project,signal){
const known=frameBlockUpdate;if(known&&known.signal===signal&&known.projectId===project.id)return known;
const node=h("div",{class:"frame-notice-slot"});let shown=project,obs=null,seen=null,boot=null,reads=0,taken=-1,signature=null,last=-Infinity,busy=false,again=false,timer=0,expiry=0;
const limit=()=>LIVE_DELAYED_MS+Math.max(0,livePollIntervalMs(currentRoute().path)-2000),fresh=()=>Boolean(obs)&&performance.now()-obs.at<limit(),paint=()=>{if(signal.aborted)return;const state=frameAssignmentState(shown,{run:frameRuns.get(shown.id)||null,recording:frameRecording(shown,obs,fresh()),online:navigator.onLine});const next=JSON.stringify(state);if(next!==signature){signature=next;replace(node,frameAssignmentBlock(shown,state,signal));}};
const begin=()=>++reads,take=(answer,seq)=>{if(signal.aborted||seq<taken)return false;taken=seq;mount.tracking=answer;const found=(answer.projects||[]).find(item=>item.id===shown.id)||null;if(found)shown=frameProjectMerge(shown,found);if(!fresh()&&!(found&&obs&&obs.recording&&shown.progress==="recording"))obs=null;if(found)paint();return found;};
const load=async()=>{if(signal.aborted)return;if(busy||obs&&obs.recording){again=true;return;}const wait=last+FRAME_RELOAD_MS-performance.now();if(wait>0){if(!timer)timer=setTimeout(()=>{timer=0;load();},wait);return;}busy=true;again=false;last=performance.now();const seq=begin();try{if(take(await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT}),seq)===null)frameRunEndProject(shown.id,localText("Project not found"));}catch(error){}finally{busy=false;}if(again)load();};
const sync=(live,at=performance.now())=>{if(signal.aborted||!live)return;const revision=Number(live.revision),active=live.active_project,id=live.system&&live.system.boot_id,mine=active&&active.id===shown.id,now=Boolean(mine&&live.active_line&&live.active_line.state==="recording"),was=Boolean(obs&&obs.recording);let read=false;if(id!=null){read=boot!=null&&id!==boot;if(read)seen=null;boot=id;}if(Number.isFinite(revision)){if(seen!==null&&revision<seen)return;read=read||seen!==null&&revision>seen&&!now;seen=revision;}if(mine||was){obs={recording:now,at};clearTimeout(expiry);expiry=setTimeout(paint,obs.at+limit()-performance.now()+1);paint();}if(read||(was||again)&&!now)load();};
const view=liveView(livePollIntervalMs(currentRoute().path)),mount={node,sync,begin,take,signal,projectId:shown.id};
if(view.link==="live")sync(store.state.live,performance.now()-view.age);paint();
frameBlockRepaint=paint;frameBlockUpdate=mount;refreshFrameNotice=sync;
signal.addEventListener("abort",()=>{clearTimeout(timer);clearTimeout(expiry);if(frameBlockRepaint===paint)frameBlockRepaint=null;if(frameBlockUpdate===mount)frameBlockUpdate=null;if(refreshFrameNotice===sync)refreshFrameNotice=null;});
return mount;
}
const dataRow=(label,value,kind="")=>h("div",{class:"data-row "+kind},h("span",{text:label}),h("b",{textRaw:value==null?"—":value}));
const deviceText=(key,args)=>tr("device."+key,key,args);
const deviceState=value=>value==null?"—":tr("device."+value,ntripErrorText(value));
const deviceValue=value=>value==null?"—":String(value);
function deviceWatch(signal,paint){bindLive(signal,paint);liveDialogChecks.add(paint);signal.addEventListener("abort",()=>liveDialogChecks.delete(paint),{once:true});paint();}
function deviceLast(value){return deviceText("last",{value});}
const DEVICE_SECTIONS=["status","connections","access","display","maintenance"];
const deviceSectionTitle=id=>id==="status"?tr("app.status"):id==="connections"?tr("ui.route_connections"):id==="access"?tr("device.section_access"):id==="display"?tr("device.section_display"):tr("ui.route_maintenance");
const deviceJumpLabel=id=>id==="access"?tr("device.jump_access"):id==="display"?tr("device.jump_display"):deviceSectionTitle(id);
function deviceSection(id){const node=h("section",{class:"device-section","data-section":id,"aria-labelledby":"device-section-"+id},h("h2",{class:"kit-section-label",id:"device-section-"+id,textRaw:deviceSectionTitle(id)}));node.body=h("div",{class:"device-section-body"});node.append(node.body);return node;}
function deviceScrollTo(page,id){const section=page.sections[id],active=document.activeElement;page.jump.update({value:id});section.scrollIntoView({block:"start"});if(displayLanguageFocusCancel||active!==main&&active!==document.body)return;if(!section.hasAttribute("tabindex"))section.tabIndex=-1;section.focus({preventScroll:true});}
async function mountDevice(route,routeSignal){
if(routeSignal.aborted)return;
const work=new AbortController(),signal=work.signal,end=()=>work.abort();routeSignal.addEventListener("abort",end,{once:true});addEventListener("pagehide",end,{once:true,signal});
signal.addEventListener("abort",()=>{page.scrubs.forEach(scrub=>scrub());page.scrubs.clear();deviceLabelForget(page);},{once:true});
const sections=Object.fromEntries(DEVICE_SECTIONS.map(id=>[id,deviceSection(id)])),focus=route.params.focus,page={signal,sections,ready:false,pending:null,scrubs:new Set(),labelEpoch:0},root=h("div",{class:"device-overview device-page"});
const write=id=>shell.replaceRoute("device/"+id,routeSignal);
page.jump=ui.jumpBar({label:tr("device.jump_label"),items:DEVICE_SECTIONS.map(id=>({id,label:deviceJumpLabel(id),target:sections[id]})),value:sections[focus]?focus:"status",signal,onJump:id=>{page.pending=id;if(page.ready)write(id);}});
root.ownerSignal=routeSignal;root.append(page.jump,...Object.values(sections));replace(main,root);
fillAccessSection(sections.access,page);fillMaintenanceSection(sections.maintenance,signal);
if(globalThis.RtkI18n)fillDisplaySection(sections.display,signal);
replace(sections.status.body,skeleton("Loading device"));
const reveal=()=>{if(focus==="changes"&&page.changelog)page.changelog.reveal();},read=async()=>{const [status,config]=await Promise.all([api.json("/status",{signal}),optionalJson("/api/config",signal)]);if(signal.aborted||!root.isConnected)return false;page.status=status;page.config=config;fillStatusSection(sections.status,page);fillConnectionsSection(sections.connections,page);return true;};
try{if(!await read())return;}catch(error){if(signal.aborted||error.name==="AbortError"||!root.isConnected)return;replace(sections.status.body,blockNotice("status-unavailable",tr("device.status_unavailable"),async()=>{if(await read()&&focus==="changes"){if(!page.pending)deviceScrollTo(page,"status");reveal();}}));}
const target=page.pending||(focus==="changes"?"status":focus);if(sections[target])deviceScrollTo(page,target);reveal();
page.ready=true;root.dataset.ready="true";if(page.pending)setTimeout(()=>{if(!signal.aborted&&root.isConnected)write(page.pending);},0);
}
function deviceSafeMode(status,signal){
const system=status.system||{},reset=(status.stats||{}).storage_reset;if(!system.safe_mode&&!reset)return[];
return h("div",{class:"notice warn device-state","data-state-form":""},h("b",{"data-part":"state",textRaw:system.safe_mode?tr("device.safe_mode"):tr("device.storage_reset")}),h("span",{"data-part":"cause",textRaw:!reset?tr("device.safe_mode_boots",null,{n:deviceValue(system.boot_count)}):reset.errno===28?tr("device.storage_reset_full",null,{op:deviceValue(reset.op)}):tr("device.storage_reset_error",null,{op:deviceValue(reset.op),errno:deviceValue(reset.errno)})}),ui.listRow({title:tr("device.open_log"),href:"/#device/diagnostics/log",signal}));
}
function fillStatusSection(section,page){
const status=page.status,s=status.system||{},signal=page.signal,errors=status.log_counts?.error>0?String(status.log_counts.error):"";
const gnss=dataRow("GNSS",null),uptime=dataRow(tr("device.uptime_ip"),null),storage=dataRow(tr("device.storage_row"),null),put=(row,text)=>{if(row.lastChild.textContent!==text)row.lastChild.textContent=text;};
replace(section.body,deviceSafeMode(status,signal),ui.card({content:[dataRow("Firmware",deviceValue(s.version)),page.changelog=changelogDisclosure(page),dataRow(tr("device.receiver"),[s.display_name,"Quectel LC29H"].filter(Boolean).join(" · ")),gnss,uptime,storage,ui.listRow({title:tr("ui.route_log"),sub:errors?tr("device.log_errors",null,{n:errors}):tr("device.log_clean"),badge:errors?ui.badge("critical",errors):null,href:"/#device/diagnostics",signal})]}));
deviceWatch(signal,()=>{const live=store.state.live||{},fix=live.current_fix||status.fix,board=live.board||status.board||{},stale=liveView(livePollIntervalMs(currentRoute().path)).link!=="live",last=value=>stale?deviceLast(value):value,up=(live.system||{}).uptime_sec??s.uptime_sec,mb=bytes=>bytes==null?"—":fmt(bytes/1048576,1);
put(gnss,(stale||fixIsStale(fix)?deviceLast:deviceValue)(tr("device.gnss_value",null,{fix:fixLabel(fix),sats:deviceValue((fix||{}).sats),state:deviceState((live.gnss_accuracy||{}).state)})));
put(uptime,last(up==null?"—":duration(up))+" · "+deviceValue(s.ip));
put(storage,last(tr("device.storage_value",null,{free:mb(board.fs_free_bytes),total:mb(board.fs_total_bytes),percent:deviceValue((live.capacity||{}).percent)}))+(board.fs_total_bytes&&board.fs_free_bytes!=null&&board.fs_free_bytes/board.fs_total_bytes<STORAGE_RESERVE_RATIO?" · "+tr("stakeout.error.storage_reserve"):""));
});
}
async function deviceAccessWrite(page,slot,path,body,title,consequence,success,onDone){if(page.signal.aborted||slot.dataset.pending)return;slot.dataset.pending="true";const controls=[...slot.querySelectorAll("button")].map(node=>[node,node.disabled]),owned=()=>!page.signal.aborted&&slot.isConnected;controls.forEach(([node])=>node.disabled=true);try{if(consequence&&!await ui.confirm({title,consequences:[consequence],confirmLabel:title,danger:true,signal:page.signal}).result||!owned())return;let value;try{value=await(path==="/api/tcp-auth"?api.put:api.post).call(api,path,body,{signal:page.signal});}catch(error){if(error&&error.notEmitted)return;const failure=apiFailure(error);showFeedback({key:"device-access",kind:failure.definitive?"critical":"warn",text:failure.definitive?maintRefusalText(failure):tr("device.write_unknown")});if(!failure.definitive)deviceLabelForget(page);if(owned())await fillStreamDetails(slot,page);return;}showFeedback({key:"device-access",kind:"ok",text:success,ttl:FEEDBACK_SUCCESS_MS});if(!page.signal.aborted&&onDone)onDone(value);if(owned())await fillStreamDetails(slot,page);}finally{delete slot.dataset.pending;controls.forEach(([node,disabled])=>{node.disabled=disabled;});}}
function rotateStreamKey(page,slot){return deviceAccessWrite(page,slot,"/api/stream-token/rotate",{},tr("ui.rotate_stream_key"),localText("All TCP and BLE clients will be disconnected. The old key stops working immediately."),tr("ui.stream_key_rotated"),value=>deviceLabelRotated(page,value&&value.stream_token));}
function setTcpAuthentication(page,slot,required){return deviceAccessWrite(page,slot,"/api/tcp-auth",{required},localText("Disable TCP authentication?"),required?null:localText("Every client on the local network will receive the NMEA stream without a key. Use this only on a trusted isolated network."),localText(required?"TCP authentication enabled":"TCP authentication disabled"));}
let qrPromise=null;function ensureQr(){if(globalThis.QRCode)return Promise.resolve();if(qrPromise)return qrPromise;qrPromise=new Promise((resolve,reject)=>{const script=h("script",{src:"/qr.js?v="+encodeURIComponent(document.body.dataset.assetVersion||"")});script.addEventListener("load",resolve);script.addEventListener("error",()=>{qrPromise=null;script.remove();reject(new Error("QR code module could not be loaded."));});document.head.append(script);});return qrPromise;}
function wifiQrSsid(payload){if(typeof payload!=="string"||!payload.startsWith("WIFI:"))return "";const fields=[];let field="";for(let i=5;i<payload.length;i++){const c=payload[i];if(c==="\\"&&i+1<payload.length)field+=payload[++i];else if(c===";"){fields.push(field);field="";}else field+=c;}fields.push(field);const ssid=fields.find(item=>item.startsWith("S:"));return ssid?ssid.slice(2):"";}
function qrGraphic(value,label){const container=h("div",{class:"qr-graphic",role:"img","aria-label":localText(label)});if(!globalThis.QRCode)return container;const qr=new QRCode(0,QRErrorCorrectLevel.M);qr.addData(value);qr.make();const count=qr.getModuleCount(),ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg"),path=document.createElementNS(ns,"path"),background=document.createElementNS(ns,"rect"),commands=[];svg.setAttribute("viewBox",`0 0 ${count+8} ${count+8}`);background.setAttribute("width","100%");background.setAttribute("height","100%");background.setAttribute("class","qr-bg");for(let y=0;y<count;y++)for(let x=0;x<count;x++)if(qr.isDark(y,x))commands.push(`M${x+4} ${y+4}h1v1h-1z`);path.setAttribute("d",commands.join(""));path.setAttribute("class","qr-modules");svg.append(background,path);container.append(svg);return container;}
function maintRefusalText(failure){const code=(failure||{}).code;return code==="storage_busy"?tr("maint.refused_busy"):code==="survey_loading"?tr("maint.refused_loading"):code==="recording_active"?tr("maint.refused_recording"):code==="restore_install_pending"?tr("maint.refused_pending"):code==="invalid_backup"?tr("maint.refused_invalid"):tr("maint.refused_other",null,{status:deviceValue((failure||{}).status)});}
let settingsGateDeviations=[];
function refreshGateDeviations(deviations){if(!Array.isArray(deviations))return;settingsGateDeviations=deviations;const node=main.querySelector(".setting-card .gate-softened");if(node)renderGateBadge(node,deviations);if(store.state.live)store.state.live.gate_deviations=deviations;}
function controlCheckText(item){const horizontal=Number(item.horizontal_delta_m||0),vertical=Number(item.vertical_delta_m||0),reference=item.vertical_reference==="ground"?tr("ui.vertical_ground"):item.vertical_reference==="phase_centre"?tr("ui.vertical_phase_centre"):"";return `${item.measurements}× · ΔH ${fmt(horizontal,3)} m · ΔV ${vertical>=0?'+':''}${fmt(vertical,3)} m${reference?` (${reference})`:""}`;}
async function logout(){const form=main.querySelector('.configuration-layout[data-dirty="true"]');if(form){const accepted=await modal({title:"Discard unsaved changes?",description:"The Wi-Fi and NTRIP values on this page have not been saved.",submit:"Discard changes",danger:true});if(!accepted)return;releaseDirtyGuard();}await api.request("/api/session",{method:"DELETE",headers:{"X-CSRF-Token":await api.csrf()}});leaveDocument(()=>location.replace("/"));}

const setupText=(key,fallback,params={})=>trText("setup."+key,fallback,params);
function setupMethodLabel(value,windowSamples){return value==="quality"?trText("setup.quality",null,{count:Number(windowSamples)||5}):sampleLabel(value);}
function setupCard(title,content,kind){const card=ui.card({content:[ui.sectionLabel(title),...content]});card.classList.add("setup-card");if(kind)card.setAttribute("data-card",kind);return card;}
function setupRuleRows(values){const v=values||{},number=(value,digits,unit="")=>{const result=value==null?null:gateLimitFormat(value,digits);return result==null?"—":(RtkI18n.getLanguage()!=="en"?result.replace(".",","):result)+unit;};return [[tr("setup.rule_fix"),v.required_fix==null?"—":localText(({RTK_FIXED:"RTK FIXED",RTK_FLOAT:"RTK FLOAT or better",DGPS:"DGPS or better"})[v.required_fix]||String(v.required_fix))],[tr("setup.rule_window"),number(v.quality_window_samples,0)],["H ≤",number(v.max_gst_horizontal_sigma_m,2," m")],[localText("Satellites ≥"),number(v.min_satellites,0)],["V ≤",number(v.max_gst_vertical_sigma_m,2," m")],["HDOP ≤",number(v.max_hdop,1)],[localText("Correction age ≤"),number(v.max_correction_age_sec,0," s")],[localText("Horizontal spread ≤"),number(v.max_horizontal_spread_m,2," m")]];}
function fieldSetupValues(section){return Object.fromEntries([...section.querySelectorAll("input[name]")].map(input=>[input.name,input.value.trim()]));}
function fieldSetupDirty(section){return !!(section&&section.isConnected&&section.setupBaseline&&JSON.stringify(fieldSetupValues(section))!==JSON.stringify(section.setupBaseline));}
function fieldSetupBaseline(section,names){const current=fieldSetupValues(section);if(names)names.forEach(name=>{section.setupBaseline[name]=current[name];});else section.setupBaseline=current;syncSaveLock(section);}
let fieldSetupOwner=null,fieldSetupDraft=null,setupHistoryPosition=null,setupHistoryHash=null;const setupHistoryEpoch=Date.now().toString(36)+Math.random().toString(36).slice(2);
function fieldSetupTrackEntry(){const state=history.state||{},token=state.rtkSetupRoute;if(state.rtkSheet)return;if(token&&token.epoch===setupHistoryEpoch&&Number.isSafeInteger(token.index))setupHistoryPosition=token.index;else{if(setupHistoryPosition!=null&&setupHistoryHash===location.hash)return;setupHistoryPosition=setupHistoryPosition==null?0:setupHistoryPosition+1;history.replaceState(Object.assign({},state,{rtkSetupRoute:{epoch:setupHistoryEpoch,index:setupHistoryPosition}}),"",location.href);}setupHistoryHash=location.hash;}
function fieldSetupEntry(){const state=history.state||{},token=state.rtkSetupRoute,entry=globalThis.navigation&&globalThis.navigation.currentEntry;return{href:location.href,token:!state.rtkSheet&&token&&token.epoch===setupHistoryEpoch?token:null,key:entry&&entry.key,index:entry&&entry.index};}
function fieldSetupAt(entry){const current=fieldSetupEntry();return entry.key&&current.key?entry.key===current.key:!!(entry.token&&current.token&&entry.token.epoch===current.token.epoch&&entry.token.index===current.token.index);}
function fieldSetupInternal(route){return route&&["field-setup","measurement-rules"].includes(route.view);}
function fieldSetupCapture(owner){if(!owner||!owner.alive())return;const section=owner.section;if(section&&section.isConnected&&section.setupEditor===owner){owner.draft.values=Object.fromEntries([...section.querySelectorAll("input[name]")].map(input=>[input.name,input.value]));owner.draft.baseline=Object.assign({},section.setupBaseline);}fieldSetupReconcileWrite(owner);}
function fieldSetupReconcileWrite(owner){const saved=owner.confirmedWrite;if(!saved||saved.revision!==owner.writeRevision)return;for(const name of saved.fields)if(saved.values[name]!=null){const value=String(saved.values[name]);if(owner.draft.values[name]===saved.sent[name])owner.draft.values[name]=value;owner.draft.baseline[name]=value;}}
function fieldSetupEditorDirty(owner){return !!(owner&&Object.keys(owner.draft.baseline).some(name=>String(owner.draft.values[name]??"").trim()!==owner.draft.baseline[name]));}
function fieldSetupChangedCount(owner){return owner?Object.keys(owner.draft.baseline).filter(name=>String(owner.draft.values[name]??"").trim()!==owner.draft.baseline[name]).length:0;}
function fieldSetupDiscard(owner){if(!owner.alive())return;owner.draft.values=Object.assign({},owner.draft.baseline);const section=owner.section;if(section&&section.isConnected&&section.setupEditor===owner){for(const input of section.querySelectorAll("input[name]"))input.value=owner.draft.values[input.name]??"";setupValidate(section);syncSaveLock(section);}}
function fieldSetupClose(owner){if(fieldSetupOwner!==owner)return;fieldSetupOwner=null;fieldSetupDraft=null;owner.controller.abort();}
function fieldSetupFocusAllowed(signal,owner){return !signal.aborted&&(!owner||owner.alive()&&!owner.pending&&!owner.question&&!owner.claim&&!owner.departing);}
function fieldSetupDirtyGuard(){const owner=fieldSetupOwner;if(!owner||!owner.alive()||owner.departing)return null;fieldSetupCapture(owner);if(!fieldSetupEditorDirty(owner))return null;owner.description=setupText("unsaved","The antenna height, reference frame and epoch on this page have not been saved.");owner.sessionDescription=setupText("session_unsaved","The session has ended. Signing in again discards the antenna height, reference frame and epoch on this page that have not been saved.");return owner;}
function fieldSetupNavigationError(){return new Error(setupText("navigation_error","Unable to return to field setup. Your unsaved values are still on this page."));}
async function fieldSetupDrain(owner){await Promise.all([...pendingSheetSteps]);return owner.alive();}
function fieldSetupStep(owner,direction){return new Promise((resolve,reject)=>{let timer;const landed=()=>{clearTimeout(timer);setTimeout(()=>owner.alive()?resolve(fieldSetupEntry()):resolve(null),0);};addEventListener("popstate",landed,{once:true});timer=setTimeout(()=>{removeEventListener("popstate",landed);reject(fieldSetupNavigationError());},1500);history.go(direction);});}
function fieldSetupMove(owner,entry){if(owner.moving)return owner.moving.then(()=>fieldSetupMove(owner,entry));owner.moving=(async()=>{if(!await fieldSetupDrain(owner))return false;const limit=history.length;let steps=0,direction=0;while(owner.alive()&&!fieldSetupAt(entry)){if(++steps>limit)throw fieldSetupNavigationError();const current=fieldSetupEntry();if(entry.key&&current.key){direction=entry.index-current.index;if(!direction)throw fieldSetupNavigationError();}else if(entry.token&&current.token)direction=Math.sign(entry.token.index-current.token.index);else if(!current.token&&!direction)direction=-1;if(!direction)throw fieldSetupNavigationError();await fieldSetupStep(owner,direction);if(!await fieldSetupDrain(owner))return false;}return owner.alive();})().finally(()=>{owner.moving=null;});return owner.moving;}
async function fieldSetupTarget(owner,target){if(!target.entry||target.entry.key||target.entry.token)return target;const limit=history.length;let tail=0;while(owner.alive()&&!fieldSetupEntry().token){if(++tail>limit)throw fieldSetupNavigationError();await fieldSetupStep(owner,-1);if(!await fieldSetupDrain(owner))return null;}return{entry:fieldSetupEntry(),tail};}
function fieldSetupQuestion(owner,session=false){if(fieldSetupOwner===owner)fieldSetupDirtyGuard();if(session)owner.claim="document";const options={description:session?owner.sessionDescription:owner.description,confirmLabel:session?tr("ui.sign_in_again"):localText("Discard changes")};if(owner.question){if(session&&owner.dialog)owner.dialog.update(options);return owner.question;}owner.dialog=ui.confirm({historyReuse:true,signal:owner.signal,title:localText("Discard unsaved changes?"),...options,danger:true});owner.question=owner.dialog.result.finally(()=>{owner.question=null;owner.dialog=null;});return owner.question;}
async function fieldSetupDocumentQuestion(owner){owner.claim="document";if(owner.question&&owner.dialog&&owner.dialog.open)return fieldSetupQuestion(owner,true);if(owner.question)await owner.question;if(!await fieldSetupMove(owner,owner.entry))return false;if(!owner.alive())return false;return fieldSetupQuestion(owner,true);}
function fieldSetupLeave(owner,target){if(owner.pending)return owner.pending;owner.pending=(async()=>{if(!await fieldSetupDrain(owner))return false;const destination=await fieldSetupTarget(owner,target);if(!destination||!owner.alive())return false;if(!await fieldSetupMove(owner,owner.entry)||owner.claim==="document")return false;const accepted=await fieldSetupQuestion(owner);if(!owner.alive()||leavingDocument||owner.claim==="document")return false;if(!accepted){await fieldSetupMove(owner,owner.entry);return false;}if(!await fieldSetupDrain(owner)||owner.claim==="document")return false;owner.departing=true;owner.discard();if(destination.entry){if(!await fieldSetupMove(owner,destination.entry))return false;for(let count=0;count<(destination.tail||0)&&owner.alive();count++)await fieldSetupStep(owner,1);if(!owner.alive()||owner.claim==="document")return false;owner.allowLeave=true;renderRoute();}else{owner.allowLeave=true;location.href=destination.href;}return false;})().catch(error=>{if(owner.alive())showError(error);return false;}).finally(()=>{owner.pending=null;});return owner.pending;}
async function fieldSetupBeforeRoute(){fieldSetupTrackEntry();const owner=fieldSetupOwner,next=currentRoute();if(!owner||!owner.alive())return true;if(owner.allowLeave){fieldSetupClose(owner);return true;}if(owner.pending||owner.moving||owner.claim==="document")return false;fieldSetupCapture(owner);if(fieldSetupInternal(next)){owner.path=next.path;owner.entry=fieldSetupEntry();return true;}if(!fieldSetupEditorDirty(owner)){fieldSetupClose(owner);return true;}return fieldSetupLeave(owner,{entry:fieldSetupEntry()});}
function fieldSetupLink(href){const owner=fieldSetupDirtyGuard(),next=resolveRoute(new URL(href,location.href).hash);if(!owner||fieldSetupInternal(next))return false;fieldSetupLeave(owner,{href:new URL(href,location.href).href});return true;}
function fieldSetupReadStart(owner){return owner?{owner,serial:++owner.readSerial,revision:owner.writeRevision,pending:owner.pendingWrite}:{owner:null};}
function fieldSetupReadCurrent(read,signal){return !signal.aborted&&read.owner===fieldSetupOwner&&(!read.owner||read.owner.alive()&&!read.owner.departing&&read.serial===read.owner.readSerial);}
function fieldSetupWriteStart(section,fields){const owner=section.setupEditor;if(!owner||!owner.alive())return null;fieldSetupCapture(owner);let done;const pending=new Promise(resolve=>{done=resolve;}),ticket={owner,section,fields,values:Object.assign({},owner.draft.values),revision:++owner.writeRevision,pending,done};owner.pendingWrite=pending;return ticket;}
function fieldSetupWriteEnd(ticket,saved){if(!ticket)return;const owner=ticket.owner;if(owner.alive()&&!owner.departing&&ticket.revision===owner.writeRevision&&saved&&saved.values){owner.confirmedWrite={revision:ticket.revision,fields:ticket.fields,sent:ticket.values,values:saved.values};fieldSetupCapture(owner);}if(owner.pendingWrite===ticket.pending)owner.pendingWrite=null;ticket.done();}
function fieldSetupOwn(section,route,signal,read){fieldSetupTrackEntry();let owner=fieldSetupOwner;if(read&&read.owner!==owner)return null;if(owner&&owner.alive())fieldSetupCapture(owner);if(!owner||!owner.alive()){const controller=new AbortController(),draft={values:fieldSetupValues(section),baseline:Object.assign({},section.setupBaseline)};owner={controller,signal:controller.signal,draft,readSerial:0,writeRevision:0,pendingWrite:null,path:route.path||currentRoute().path,entry:fieldSetupEntry(),alive:()=>fieldSetupOwner===owner&&!controller.signal.aborted,discard:()=>fieldSetupDiscard(owner),ask:()=>fieldSetupDocumentQuestion(owner)};fieldSetupOwner=owner;fieldSetupDraft=draft;}else if(read&&read.serial===owner.readSerial&&read.revision===owner.writeRevision&&!read.pending&&!owner.pendingWrite&&!fieldSetupEditorDirty(owner)){owner.draft.values=fieldSetupValues(section);owner.draft.baseline=Object.assign({},section.setupBaseline);}owner.confirmedWrite=null;owner.section=section;owner.presentationSignal=signal;section.setupEditor=owner;for(const input of section.querySelectorAll("input[name]"))if(Object.prototype.hasOwnProperty.call(owner.draft.values,input.name))input.value=owner.draft.values[input.name];section.setupBaseline=Object.assign({},owner.draft.baseline);setupValidate(section);syncSaveLock(section);return owner;}
function setupValidation(values,language){const raw=String(values.antenna_height_m??"").trim(),height=language==="de"||language==="pl"?raw.replace(",","."):raw,errors={};if(raw!==""&&(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(height)||!Number.isFinite(Number(height))||Number(height)<0||Number(height)>3))errors.antenna_height_m=tr("setup.height_error");for(const [name,max]of [["reference_frame",40],["reference_frame_epoch",16]]){const value=String(values[name]??"");if(value.length>max||/[\x00-\x1f\x7f-\x9f]/.test(value))errors[name]=trText("setup.text_error",null,{count:max});}return{errors,height:raw===""?null:height};}
function setupValidate(section,focus=false){const result=setupValidation(fieldSetupValues(section),RtkI18n.getLanguage());for(const [name,field]of section.setupFields){const message=result.errors[name]||"",input=field.input,error=section.querySelector('[data-error="'+name+'"]');error.textContent=message;error.hidden=!message;input.setAttribute("aria-invalid",String(!!message));const help=field.querySelector("small");input.setAttribute("aria-describedby",[help&&!help.hidden?help.id:"",message?error.id:""].filter(Boolean).join(" "));}if(focus&&Object.keys(result.errors).length)section.setupFields.get(Object.keys(result.errors)[0]).input.focus();return result;}
const MEASUREMENT_METHODS=[1,5,10,"quality"];
function measurementSamples(live){const defaults=live&&live.measurement_defaults,value=defaults&&typeof defaults==="object"?defaults.samples:undefined;return MEASUREMENT_METHODS.includes(value)?value:5;}
function liveMethod(live){return live&&live.measurement_defaults&&typeof live.measurement_defaults==="object"?measurementSamples(live):null;}
function adoptMeasurementSamples(samples){invalidateLive();const live=store.state.live;if(!live||typeof live!=="object"||!live.measurement_defaults||typeof live.measurement_defaults!=="object")return;store.set({live:Object.assign({},live,{measurement_defaults:Object.assign({},live.measurement_defaults,{samples})})});}
let setupRouteOwner=null;function setupCommandSignal(){let owner=setupRouteOwner;if(!owner||owner.signal.aborted){owner=setupRouteOwner=new AbortController();owner.signal.addEventListener("abort",store.subscribe(state=>{if(state.route&&!fieldSetupInternal(state.route))owner.abort();}));}return owner.signal;}
let methodWrite=null;
function setupMethodOptions(windowSamples,locked){return MEASUREMENT_METHODS.map(value=>({value,label:setupMethodLabel(value,windowSamples),disabled:locked,reason:locked?tr("setup.saving_method"):""}));}
function syncMethodAttributes(choice){choice.querySelectorAll("button").forEach((button,index)=>{button.dataset.method=String(MEASUREMENT_METHODS[index]);button.setAttribute("aria-pressed",button.getAttribute("aria-checked"));});}
function syncMethodLock(card,locked){const choice=card.querySelector(".measurement-choice");if(!choice)return;choice.update({options:setupMethodOptions(choice.setupWindow,locked)});syncMethodAttributes(choice);}
function methodFocusReturn(card,signal){const target=document.activeElement;if(!target||!card.contains(target))return()=>{};let owned=true;const cleanup=()=>{document.removeEventListener("focusin",focus);document.removeEventListener("pointerdown",cancel,true);signal.removeEventListener("abort",cancel);},cancel=()=>{owned=false;cleanup();},focus=event=>{if(event.target!==target&&event.target!==document.body)cancel();};document.addEventListener("focusin",focus);document.addEventListener("pointerdown",cancel,true);signal.addEventListener("abort",cancel,{once:true});return restore=>{cleanup();if(owned&&restore&&!signal.aborted&&card.isConnected&&target.isConnected&&document.activeElement===document.body)target.focus({preventScroll:true});owned=false;};}
async function saveMeasurementSamples(value){if(methodWrite)return methodWrite;const target=sectionTarget('[data-card="method"]');if(!target||target.signal.aborted)return null;const card=target.section,gone=()=>target.signal.aborted||!card.isConnected,returnFocus=methodFocusReturn(card,target.signal),lock=locked=>syncMethodLock(card,locked);methodWrite=(async()=>{gateTouch();lock(true);let saved=null,failure=null;try{saved=await api.put("/api/measurement-gate",{samples:value},{signal:setupCommandSignal()});}catch(error){failure=error;}methodWrite=null;gateTouch(1);if(!gone())lock(false);returnFocus(!gone());if(failure){if(!failure.notEmitted)showError(failure);return null;}adoptMeasurementSamples((saved||{}).samples);showSuccess(tr("ui.method_saved"));return saved;})();return methodWrite;}
function methodCard(samples,windowSamples,signal){let choice;choice=ui.segmented({label:tr("ui.method_title"),value:samples,columns:2,options:setupMethodOptions(windowSamples,Boolean(methodWrite)),signal,onChange:value=>{choice.update({value:liveMethod(store.state.live)});syncMethodAttributes(choice);saveMeasurementSamples(value);}});choice.classList.add("measurement-choice");choice.setupWindow=windowSamples;syncMethodAttributes(choice);const card=setupCard(tr("ui.method_title"),[choice,h("p",{class:"muted",textRaw:tr("setup.method_now")}),ui.disclosure({title:tr("setup.quality_how"),signal,content:h("p",{class:"muted","data-hint":"method-quality",text:methodQualityHint(windowSamples)})})],"method");if(methodWrite){const settled=()=>{if(!(signal&&signal.aborted)&&card.isConnected)syncMethodChoice(card,liveMethod(store.state.live));};methodWrite.then(settled,settled);}return card;}
function methodQualityHint(windowSamples){return tr("ui.method_quality_help",null,{count:Number(windowSamples)||5});}
function syncMethodChoice(card,samples){const choice=card.querySelector(".measurement-choice");if(!choice)return;choice.update({value:samples,options:setupMethodOptions(choice.setupWindow,Boolean(methodWrite))});syncMethodAttributes(choice);}
function gateCard(gate,signal){const values=(gate&&gate.values)||{},deviations=gate&&Array.isArray(gate.deviations)?gate.deviations:[],badge=ui.badge(deviations.length?"warn":"neutral",(deviations.length===1?trText("setup.deviation",null,{count:1}):trText("setup.deviations",null,{count:deviations.length})));badge.title=gateDeviationText(deviations);settingsGateDeviations=deviations;const content=[badge,h("dl",{class:"setup-rules"},setupRuleRows(values).map(([label,value])=>[h("dt",{textRaw:label}),h("dd",{textRaw:value})]))],hint=frameMixHint(values.required_fix),edit=ui.button("secondary",{label:tr("setup.rules_edit"),signal,onActivate:editMeasurementGate});if(hint)content.push(h("p",{class:"muted","data-hint":"frame-mix",text:hint}));edit.dataset.action="edit-rules";content.push(h("div",{class:"inline-actions"},edit,h("div",{class:"setup-reset"},ui.button("secondary",{label:tr("ui.rules_reset"),signal,onActivate:resetMeasurementGate}))));const card=setupCard(tr("ui.rules_title"),content,"gate");gateCardLock(card);return card;}
async function fillGateCard(section,signal){return gateRead(signal,()=>section.isConnected,gate=>{section.replaceWith(gateCard(gate,signal));const card=main.querySelector('[data-card="method"]'),windowSamples=((gate&&gate.values)||{}).quality_window_samples;if(card){const hint=card.querySelector('[data-hint="method-quality"]');if(hint)hint.textContent=methodQualityHint(windowSamples);const choice=card.querySelector(".measurement-choice");if(choice){choice.setupWindow=windowSamples;syncMethodChoice(card,liveMethod(store.state.live));}}},error=>showError(error));}
let gateRun=null,gateRefresh=0,gateMount=null;function gateRead(signal,open,take,fail){const serial=++gateRefresh,valid=()=>serial===gateRefresh&&!signal.aborted&&open();return api.json("/api/measurement-gate",{signal}).then(gate=>{if(valid())take(gate,valid);},error=>{if(valid())fail(error,valid);});}function mountGateRead(signal){let answer=null,wake=()=>{};const keep=key=>(value,valid)=>{answer={[key]:value,valid};wake();},issue=()=>{if(!signal.aborted)gateRead(signal,()=>gateMount===issue,keep("gate"),keep("error"));};gateMount=issue;issue();return async()=>{while(!signal.aborted&&!(answer&&answer.valid()))await new Promise(resolve=>{wake=resolve;signal.addEventListener("abort",resolve,{once:true});});return answer;};}function gateMountError(answer,resume){let valid;return Object.create(answer.error,{name:{get(){if(valid==null){valid=answer.valid();answer.valid=()=>false;resume();}return valid?answer.error.name:"AbortError";}}});}function gateTouch(end){gateRefresh++;if(end)return gateMount&&!main.querySelector('[data-card="gate"]')?gateMount():refreshSection(sectionTarget('[data-card="gate"]'),fillGateCard);}
function gateRunStart(signal){const run={end:async()=>{const read=gateTouch(1);if(!signal.aborted)await read;if(gateRun===run)gateRun=null;syncGateLock();}};gateRun=run;gateTouch();syncGateLock();return run;}
function syncGateLock(card=main.querySelector('[data-card="gate"]')){if(card)for(const button of card.querySelectorAll("button"))button.update({disabled:Boolean(gateRun),reason:gateRun?tr("setup.rules_busy"):""});}
function gateCardLock(card){if(gateRun)syncGateLock(card);}
function rulesCloseGuard(node,fields,signal){const initial=fields.map(field=>field.input.value);let pending=null;node.closeGuard=()=>{if(fields.every((field,index)=>field.input.value===initial[index]))return true;if(!pending)pending=ui.confirm({signal,title:tr("setup.rules_discard"),confirmLabel:localText("Discard changes"),cancelLabel:tr("shell.sign_out_stay"),danger:true}).result.then(answer=>{pending=null;return answer===true;});return pending;};}
function fieldSetupCard(setup,signal,failure){if(!setup){const name=failure&&failure.name;return setupCard(tr("ui.field_setup"),[h("div",{class:"field-state-form","data-state-form":""},h("b",{"data-part":"state",text:tr("setup.load_failed")}),h("p",{"data-part":"cause",text:failure&&failure.status?trText("setup.cause_http",null,{status:failure.status}):name==="TypeError"||name==="TimeoutError"?tr("setup.cause_network"):name==="SyntaxError"?tr("setup.cause_unreadable"):tr("setup.cause_unknown")}),ui.button("secondary",{label:localText("Try again"),signal,onActivate:()=>renderRoute()}))],"field-setup");}const values=setup.values||{},fields=new Map(),content=[],definitions=[{name:"antenna_height_m",id:"field-setup-antenna-height",label:tr("ui.antenna_height")+" (m)",inputMode:"decimal",help:tr("setup.height_short"),more:tr("ui.antenna_height_help")+" "+tr("setup.height_empty")},{name:"reference_frame",id:"field-setup-reference-frame",label:tr("ui.reference_frame"),maxLength:40,placeholder:tr("setup.not_set"),help:tr("setup.frame_short"),more:tr("setup.frame_help")+" "+tr("ui.field_setup_points_keep")},{name:"reference_frame_epoch",id:"field-setup-reference-frame-epoch",label:tr("ui.reference_frame_epoch"),maxLength:16,placeholder:"2010.0",hint:"frame-epoch",help:tr("setup.epoch_short"),more:tr("ui.frame_epoch_help") }],slot=h("div",{"data-slot":"frame-suggestion"});let section;for(const definition of definitions){const field=ui.field({...definition,signal,type:"text",autocomplete:"off",value:values[definition.name]??"",onInput:()=>{setupValidate(section);syncSaveLock(section);}});field.input.id=definition.id;const error=h("p",{class:"setup-field-error",id:definition.id+"-error","data-error":definition.name,hidden:true});fields.set(definition.name,field);if(definition.name==="reference_frame")content.push(slot);content.push(h("div",{class:"setup-field"},field,setupHelp(definition)),error);}section=setupCard(tr("ui.field_setup"),content,"field-setup");section.setupFields=fields;section.setupBaseline=fieldSetupValues(section);section.setupSave=ui.button("primary",{label:tr("setup.save"),signal,onActivate:()=>{saveFieldSetup();}});section.setupSave.dataset.action="save-field-setup";if(setup.suggestion)syncFrameSlot(slot,frameSuggestionFor(null,setup),false);return section;}
function setupHelp(d){return h("details",{class:"setup-help"},h("summary",{"aria-label":trText("setup.help_more",null,{field:d.label}),textRaw:"?"}),h("p",{class:"muted","data-hint":d.hint,textRaw:d.more}));}
async function saveFieldSetup(){const target=sectionTarget('[data-card="field-setup"]');if(!target||target.signal.aborted||fieldSetupWriting(target.section)||!fieldSetupDirty(target.section))return;const section=target.section,gone=()=>target.signal.aborted||!section.isConnected,result=setupValidate(section,true);if(Object.keys(result.errors).length)return;const write=fieldSetupWriteStart(section,Object.keys(section.setupBaseline));let saved=null;fieldSetupSaving=section;syncFieldSetupLock(section);const inputs=Array.from(section.querySelectorAll("input[name]")),body=fieldSetupValues(section);if(result.height==null)delete body.antenna_height_m;else body.antenna_height_m=result.height;try{saved=await api.put("/api/field-setup",body,{signal:write&&write.owner.signal});if(!gone()){const values=(saved&&saved.values)||{};inputs.forEach(input=>{if(values[input.name]!=null)input.value=String(values[input.name]);});fieldSetupBaseline(section);adoptFrameValues(saved);}showSuccess(tr("ui.field_setup_saved"));}catch(error){if(!error.notEmitted)showError(error);}finally{fieldSetupWriteEnd(write,saved);if(fieldSetupSaving===section)fieldSetupSaving=null;if(!gone())syncFieldSetupLock(section);}}
async function mountFieldSetup(route,signal){const editor=fieldSetupOwner;let read=fieldSetupReadStart(editor),answer,setup,setupRead,failure;replace(main,skeleton("Loading settings"));const rules=mountGateRead(signal),load=()=>setupRead=api.json("/api/field-setup",{signal}).catch(error=>{if(signal.aborted||error&&error.name==="AbortError")throw error;failure=error;return null;}),ready=async()=>{for(;;){[answer,setup]=await Promise.all([rules(),setupRead]);if(!fieldSetupReadCurrent(read,signal))return;if(editor&&(read.pending||editor.pendingWrite||read.revision!==editor.writeRevision)){await(editor.pendingWrite||read.pending);if(!fieldSetupReadCurrent(read,signal))return;read=fieldSetupReadStart(editor);load();}else if(answer.valid()){if(answer.error)throw gateMountError(answer,()=>ready().catch(error=>{if(error.name!=="AbortError")renderRoute();}));return draw();}}},draw=()=>{gateMount=null;const gate=answer.gate,method=methodCard(liveMethod(store.state.live),(gate.values||{}).quality_window_samples,signal),focus=route.params&&route.params.focus,setupCard=fieldSetupCard(setup,signal,failure);replace(main,h("div",{class:"field-setup-layout"},h("p",{class:"field-setup-intro",textRaw:tr("setup.intro")}),h("div",{class:"setup-column"},method,gateCard(gate,signal)),h("div",{class:"setup-column"},setupCard)));if(setupCard.setupSave){fieldSetupChrome(setupCard,signal);fieldSetupOwn(setupCard,route,signal,read);setupCard.querySelectorAll("input").forEach(input=>input.addEventListener("input",()=>{if(!signal.aborted)syncSaveLock(setupCard);}));}const frameSlot=setupCard.querySelector('[data-slot="frame-suggestion"]'),syncFrame=state=>{if(frameSlot)syncFrameSlot(frameSlot,frameSuggestionFor(state.live,setup),fieldSetupWriting(setupCard));};syncFrame(store.state);const unsubscribe=store.subscribe(state=>{if(signal.aborted)return;syncMethodChoice(method,liveMethod(state.live));syncFrame(state);});signal.addEventListener("abort",unsubscribe,{once:true});const card=focus&&main.querySelector({method:'[data-card="method"]',rules:'[data-card="gate"]',frame:'[data-card="field-setup"]',correction:'[data-slot="correction"]'}[focus]),field=focus==="frame"?main.querySelector("#field-setup-reference-frame"):focus==="method"?method.querySelector('[aria-checked="true"]')||method.querySelector("button"):focus==="rules"?card&&card.querySelector('[data-action="edit-rules"]'):card;if(fieldSetupFocusAllowed(signal,editor)){if(card)card.scrollIntoView({block:"start"});if(field)field.focus({preventScroll:true});}setConnection("Settings ready","ok");};load();await ready();}
function setupRuleField(field,signal){let node;const help=value=>typeof field.help==="function"?field.help(value):field.help?localText(field.help):"";node=ui.field({...field,label:localText(field.label),help:help(field.value),signal,onChange:()=>node.update({value:node.input.value,help:help(node.input.value)})});if(field.helpKey)node.querySelector("small").dataset.hint=field.helpKey;return node;}
async function editMeasurementGate(){const target=sectionTarget('[data-card="gate"]');if(!target||target.signal.aborted||gateRun)return;const signal=target.signal,owner=setupCommandSignal(),run=gateRunStart(signal);let own=signal;try{const gate=await api.json("/api/measurement-gate",{signal});if(signal.aborted)return;const v=gate.values,fields=[{name:"required_fix",label:"Required fix",type:"select",value:v.required_fix,options:[{value:"RTK_FIXED",label:localText("RTK FIXED")},{value:"RTK_FLOAT",label:localText("RTK FLOAT or better")},{value:"DGPS",label:localText("DGPS or better")}],help:frameMixHint,helpKey:"frame-mix"},{name:"quality_window_samples",label:"Quality OK sample window",type:"number",value:String(v.quality_window_samples||5),required:true,min:"3",max:"30",step:"1",help:"Default: 5 consecutive accepted samples."},{name:"min_satellites",label:"Minimum satellites",type:"number",value:String(v.min_satellites),required:true,min:"4",max:"60",step:"1"},{name:"max_hdop",label:"Maximum HDOP",type:"number",value:String(v.max_hdop),required:true,min:"0.1",max:"20",step:"0.1"},{name:"max_correction_age_sec",label:"Maximum correction age (s)",type:"number",value:String(v.max_correction_age_sec),required:true,min:"0.1",max:"120",step:"0.1"},{name:"max_gst_horizontal_sigma_m",label:"Maximum horizontal 1σ (m)",type:"number",value:String(v.max_gst_horizontal_sigma_m),required:true,min:"0.001",max:"10",step:"0.001"},{name:"max_gst_vertical_sigma_m",label:"Maximum vertical 1σ (m)",type:"number",value:String(v.max_gst_vertical_sigma_m),required:true,min:"0.001",max:"20",step:"0.001"},{name:"max_horizontal_spread_m",label:"Maximum horizontal spread (m)",type:"number",value:String(v.max_horizontal_spread_m),required:true,min:"0.001",max:"10",step:"0.001"}],nativeFields=fields.map(field=>setupRuleField(field,signal)),result=await ui.sheet({signal,title:localText("Configure measurement acceptance"),description:localText("These limits apply immediately to status, line points and object points. Restore defaults at any time from Settings."),content:nativeFields,submit:localText("Save acceptance rules"),onCreate:(node,refs)=>{rulesCloseGuard(node,nativeFields,signal);refs.cancel.addEventListener("click",event=>{event.preventDefault();event.stopImmediatePropagation();requestSheetClose(node);},true);node.addEventListener("cancel",event=>{event.preventDefault();requestSheetClose(node);});}}).result,values=result&&Object.fromEntries(nativeFields.map(field=>[field.input.name,field.input.value.trim()]));if(!values||(own=owner).aborted)return;Object.keys(values).filter(key=>key!=="required_fix").forEach(key=>values[key]=Number(values[key]));const saved=await api.put("/api/measurement-gate",values,{signal:owner});if(owner.aborted)return;refreshGateDeviations(saved&&saved.deviations);showSuccess("Measurement acceptance rules saved");}catch(error){if(!own.aborted&&!error.notEmitted)showError(error);}finally{await run.end();}}
async function resetMeasurementGate(){const target=sectionTarget('[data-card="gate"]');if(!target||target.signal.aborted||gateRun)return;const signal=target.signal,owner=setupCommandSignal(),run=gateRunStart(signal);try{const accepted=await ui.confirm({signal,title:localText("Reset acceptance rules?"),description:localText("Restore the factory defaults: Quality OK uses 5 samples; RTK FIXED, 10 satellites, HDOP 1.5, correction age 5 s, H 0.05 m, V 0.10 m and spread 0.05 m.")+" "+tr("ui.rules_reset_keeps_method"),confirmLabel:localText("Restore defaults"),danger:true}).result;if(owner.aborted||!accepted)return;const token=await api.csrf();if(owner.aborted)return;const restored=await(await api.request("/api/measurement-gate",{method:"DELETE",headers:{"X-CSRF-Token":token}})).json().catch(()=>null);if(owner.aborted)return;refreshGateDeviations(restored&&restored.deviations);showSuccess("Default acceptance rules restored");}catch(error){if(!owner.aborted)showError(error);}finally{await run.end();}}
let frameSuggestionHidden=null;
function frameSuggestionSignature(s){return s.reference_frame+"|"+(s.reference_frame_epoch||"");}
function frameSuggestionDismissed(s){const signature=frameSuggestionSignature(s);if(frameSuggestionHidden===signature)return true;try{return sessionStorage.getItem("rtk-frame-suggestion")===signature;}catch(_){return false;}}
function dismissFrameSuggestion(s){const signature=frameSuggestionSignature(s);frameSuggestionHidden=signature;try{sessionStorage.setItem("rtk-frame-suggestion",signature);}catch(_){}}
function frameSuggestionCurrent(live,setup){const defaults=live&&live.measurement_defaults,source=defaults&&typeof defaults==="object"&&Object.prototype.hasOwnProperty.call(defaults,"reference_frame")?defaults:(setup&&setup.values)||{};return{frame:String(source.reference_frame??"").trim(),epoch:String(source.reference_frame_epoch??"").trim()};}
function frameSuggestionInfo(s,current,dismissed){if(!s||typeof s!=="object"||!["new","differs","matches"].includes(s.state)||typeof s.reference_frame!=="string"||!s.reference_frame.trim())return null;if(dismissed&&s.state!=="matches")return null;const known=current||{};return{kind:s.state,frame:s.reference_frame,epoch:typeof s.reference_frame_epoch==="string"?s.reference_frame_epoch:"",anchor:s.anchor==="plate_fixed"||s.anchor==="global"?s.anchor:null,current:known.frame||"",currentEpoch:known.epoch||""};}
function frameSuggestionFor(live,setup){const source=live&&typeof live==="object"&&Object.prototype.hasOwnProperty.call(live,"frame_suggestion")?live.frame_suggestion:setup&&setup.suggestion,dismissed=Boolean(source&&typeof source==="object"&&frameSuggestionDismissed(source));return frameSuggestionInfo(source,frameSuggestionCurrent(live,setup),dismissed);}
function frameSuggestionKey(info,pending){return info?JSON.stringify([info.kind,info.frame,info.epoch,info.anchor,info.current,info.currentEpoch,Boolean(pending)]):"none";}
let frameAdoptPending=null;
let fieldSetupSaving=null;
function fieldSetupWriting(section){return frameAdoptPending===section||fieldSetupSaving===section;}
function syncSaveLock(section){const save=section.setupSave||section.querySelector('[data-action="save-field-setup"]');if(!save)return;const busy=fieldSetupWriting(section),reason=busy?tr("setup.saving"):"";for(const button of [save,section.setupDiscard])if(button){button.update({disabled:busy,reason});if(busy)button.setAttribute("aria-busy","true");else button.removeAttribute("aria-busy");}section.querySelectorAll("input").forEach(input=>{input.disabled=busy;});if(section.setupFields)for(const [name,field]of section.setupFields)field.update({changed:!!(section.setupBaseline&&section.setupBaseline[name]!==field.input.value.trim())});if(section.setupEditor)fieldSetupCapture(section.setupEditor);syncSaveBar(section);}
function syncSaveBar(section){const owner=section.setupEditor,signal=section.setupSignal;if(!owner||!owner.alive()||owner.section!==section||!section.isConnected||!signal||signal.aborted)return;const count=fieldSetupChangedCount(owner),shown=count>0||fieldSetupSaving===section;section.setupSave.update({subtitle:count===1?trText("setup.change",null,{count}):trText("setup.changes",null,{count})});if(section.setupBarShown===shown)return;const focused=section.setupBarShown&&(section.setupBar.contains(document.activeElement)||document.activeElement===document.body);if(!shell.setActionBar(shown?section.setupBar:[],"single",signal))return;section.setupBarShown=shown;section.setupCorrection();if(focused)section.setupSaved.focus({preventScroll:true});}
function correctionStatus(live,view){const n=live&&live.network,cause=correctionsCause(live),state=n&&n.ntrip_state,known=!n||typeof n!=="object"||view.never?null:cause?{state:cause.state,text:cause.short}:state==="streaming"?{state:"ok",text:tr("setup.correction_ok")}:state==="connecting"?{state:"busy",text:tr("setup.correction_connecting")}:null;return!known?{state:"na",text:tr("setup.correction_unknown")}:view.link!=="live"||navigator.onLine===false?{state:"stale",text:trText("setup.correction_held",null,{state:known.text})}:known;}
function fieldSetupDiffers(base,live){const d=live&&live.measurement_defaults,text=value=>String(value??"").trim(),height=value=>text(value)===""?null:Number(text(value).replace(",","."));return d&&typeof d==="object"&&"reference_frame"in d?"antenna_height_m"in d&&height(d.antenna_height_m)!==height(base.antenna_height_m)||text(d.reference_frame)!==text(base.reference_frame)||text(d.reference_frame_epoch)!==text(base.reference_frame_epoch):null;}
function fieldSetupChrome(section,signal){section.setupDiscard=ui.button("secondary",{label:localText("Discard changes"),signal,onActivate:()=>{const owner=section.setupEditor;if(owner&&owner.alive()&&!fieldSetupWriting(section))owner.discard();}});section.setupDiscard.dataset.action="discard-field-setup";section.setupBar=ui.actionBar("1:2",section.setupDiscard,section.setupSave);section.setupSignal=signal;let own,deadline;const row=ui.listRow({title:tr("setup.correction_title"),sub:tr("shell.connections_edit"),href:"/#device/connections/edit/ntrip"}),mark=ui.stateMark("ok"),word=h("span",{}),saved=h("p",{class:"setup-status","data-slot":"saved",role:"status",tabindex:"-1"},mark,word),paint=view=>{clearTimeout(deadline);const live=store.state.live,interval=livePollIntervalMs(currentRoute().path),seen=view||liveView(interval),status=correctionStatus(live,seen),differs=fieldSetupDiffers(section.setupBaseline,live)===true,text=differs?tr("setup.saved_differs"):tr("setup.saved_line");row.update({status:{kind:status.state,text:status.text}});mark.update(differs?"warn":"ok");if(word.textContent!==text)word.textContent=text;saved.hidden=!!section.setupBarShown;if(seen.link==="live"&&seen.age!=null)deadline=setTimeout(section.setupCorrection,LIVE_DELAYED_MS+Math.max(0,interval-2000)-seen.age);},attach=()=>{const life=new AbortController(),end=()=>life.abort();own=life.signal;signal.addEventListener("abort",end,{signal:own});addEventListener("pagehide",end,{signal:own});deviceWatch(own,section.setupCorrection);own.addEventListener("abort",()=>{clearTimeout(deadline);if(section.isConnected)paint({link:"lost",never:liveView(0).never});},{once:true});};row.dataset.slot="correction";section.setupSaved=saved;section.setupCorrection=()=>{if(!own.aborted)paint();};section.append(saved,row);attach();addEventListener("pageshow",event=>{if(event.persisted&&own.aborted)attach();},{signal});}
function syncFieldSetupLock(section){const slot=section.querySelector('[data-slot="frame-suggestion"]');if(slot)syncFrameSlot(slot,slot.frameInfo||null,fieldSetupWriting(section));syncSaveLock(section);}
function frameEpochText(epoch){return epoch?capacityText("epoch {epoch}",{epoch}):tr("ui.frame_epoch_none");}
function frameServiceName(info){const anchor=info.anchor==="plate_fixed"?tr("ui.frame_anchor_plate_fixed"):info.anchor==="global"?tr("ui.frame_anchor_global"):"";return anchor?info.frame+" ("+anchor+")":info.frame;}
function frameDiffersText(info){return capacityText("The correction service reports {frame} ({epoch}), the field setup says {current} ({current_epoch}). New RTK points are saved with the field setup value.",{frame:frameServiceName(info),epoch:frameEpochText(info.epoch),current:info.current||tr("ui.frame_not_set"),current_epoch:frameEpochText(info.currentEpoch)});}
function frameSuggestionBox(info,pending){if(!info)return [];if(info.kind==="matches")return h("p",{class:"muted","data-hint":"frame-confirmed",text:tr("ui.frame_suggestion_matches")});const frame=frameServiceName(info),sentence=info.kind==="new"?(info.epoch?capacityText("{frame}, epoch {epoch} – use it for new measurements?",{frame,epoch:info.epoch}):capacityText("{frame} – use it for new measurements?",{frame})):frameDiffersText(info),adopt=iconButton(tr("ui.frame_suggestion_adopt"),()=>adoptFrameSuggestion(info),"secondary"),dismiss=iconButton(tr("ui.frame_suggestion_dismiss"),()=>{dismissFrameSuggestion({reference_frame:info.frame,reference_frame_epoch:info.epoch});const slot=main.querySelector('[data-slot="frame-suggestion"]');if(slot)syncFrameSlot(slot,null,false);},"secondary");adopt.setAttribute("data-action","adopt-frame");dismiss.setAttribute("data-action","dismiss-frame");if(pending){adopt.disabled=true;dismiss.disabled=true;}return h("div",{class:"notice"+(info.kind==="differs"?" warn":""),"data-notice":"frame-suggestion",role:"status"},h("p",{},h("strong",{text:tr("ui.frame_suggestion_title")})),h("p",{textRaw:sentence}),h("div",{class:"inline-actions"},adopt,dismiss));}
function syncFrameSlot(slot,info,pending){const key=frameSuggestionKey(info,pending);if(slot.dataset.key===key)return;slot.dataset.key=key;slot.frameInfo=info;replace(slot,frameSuggestionBox(info,pending));}
function adoptFrameValues(saved){invalidateLive();const live=store.state.live,values=(saved&&saved.values)||{};if(!live||typeof live!=="object"||!live.measurement_defaults||typeof live.measurement_defaults!=="object")return;store.set({live:Object.assign({},live,{measurement_defaults:Object.assign({},live.measurement_defaults,{reference_frame:values.reference_frame??"",reference_frame_epoch:values.reference_frame_epoch??""},values.antenna_height_m!=null&&{antenna_height_m:values.antenna_height_m}),frame_suggestion:(saved&&saved.suggestion)||null})});}
async function adoptFrameSuggestion(info){const target=sectionTarget('[data-card="field-setup"]');if(!target||target.signal.aborted||fieldSetupWriting(target.section))return;const section=target.section,slot=()=>section.querySelector('[data-slot="frame-suggestion"]'),gone=()=>target.signal.aborted||!section.isConnected,write=fieldSetupWriteStart(section,["reference_frame","reference_frame_epoch"]);frameAdoptPending=section;const locked=slot();if(locked)syncFrameSlot(locked,info,true);syncSaveLock(section);let saved=null,failure=null;try{saved=await api.put("/api/field-setup",{reference_frame:info.frame,reference_frame_epoch:info.epoch},{signal:write&&write.owner.signal});}catch(error){failure=error;}finally{fieldSetupWriteEnd(write,saved);if(frameAdoptPending===section)frameAdoptPending=null;if(!gone())syncSaveLock(section);}if(gone())return;const box=slot();if(failure){if(box)syncFrameSlot(box,box.frameInfo,false);if(!failure.notEmitted)showError(failure);return;}const values=(saved&&saved.values)||{};["reference_frame","reference_frame_epoch"].forEach(name=>{const input=section.querySelector('input[name="'+name+'"]');if(input&&values[name]!=null)input.value=String(values[name]);});if(section.setupBaseline)fieldSetupBaseline(section,["reference_frame","reference_frame_epoch"]);if(box)syncFrameSlot(box,frameSuggestionFor(null,saved),false);adoptFrameValues(saved);showSuccess(tr("ui.frame_suggestion_saved"));}
let frameReminderHidden=false;
function frameReminderDismissed(){if(frameReminderHidden)return true;try{return sessionStorage.getItem("rtk-frame-reminder")==="dismissed";}catch(_){return false;}}
function dismissFrameReminder(){frameReminderHidden=true;try{sessionStorage.setItem("rtk-frame-reminder","dismissed");}catch(_){}}
function frameReminderInfo(live,dismissed){const defaults=live&&live.measurement_defaults,fix=live&&live.current_fix;if(dismissed||!defaults||typeof defaults!=="object"||!Object.prototype.hasOwnProperty.call(defaults,"reference_frame"))return null;if(String(defaults.reference_frame??"").trim()||!fixIsUsable(fix)||(fix.qual!==4&&fix.qual!==5))return null;const reported=live.frame_suggestion;return{text:tr("ui.frame_reminder"),route:routeHash("field-setup",{focus:"frame"}),suggested:reported&&typeof reported==="object"&&reported.state==="new"&&typeof reported.reference_frame==="string"&&reported.reference_frame.trim()?reported.reference_frame:null};}
function fieldSummaryRows(live){const defaults=live&&live.measurement_defaults,dash="—",shown=Boolean(frameReminderInfo(live,frameReminderDismissed()));let method=dash,antenna=dash,frame=dash;if(defaults&&typeof defaults==="object"){const height=defaults.antenna_height_m,name=String(defaults.reference_frame??"").trim(),epoch=String(defaults.reference_frame_epoch??"").trim();method=sampleLabel(measurementSamples(live));antenna=height==null||height===""||!Number.isFinite(Number(height))?dash:fmt(height,2)+" m";if(Object.prototype.hasOwnProperty.call(defaults,"reference_frame"))frame=!name?tr("ui.frame_not_set"):epoch?capacityText("{frame}, epoch {epoch}",{frame:name,epoch}):name;}return{method,antenna,frame,signature:JSON.stringify([method,antenna,frame,shown])};}
function blockNotice(name,message,retry){return h("div",{class:"notice warn","data-notice":name,role:"status"},h("p",{text:message}),iconButton("Try again",()=>Promise.resolve(retry()).catch(error=>{if(error.name!=="AbortError")throw error;}),"secondary"));}
function fillConnectionsSection(section,page){
const status=page.status,config=page.config,signal=page.signal,edit=ui.listRow({title:routeTitle("connections-edit"),href:"/#device/connections/edit",signal});
if(!config){replace(section.body,blockNotice("config-unavailable",tr("device.config_unavailable"),async()=>{const value=await optionalJson("/api/config",signal);if(signal.aborted||!section.isConnected||!value||page.config)return;page.config=value;fillConnectionsSection(section,page);}),edit);return;}
const w=status.wifi||{},stats=status.stats||{},board=status.board||{},loaded=value=>tr("device.at_load",null,{value}),endpoint=prefix=>config[prefix+"host"]?`${config[prefix+"mount"]||"—"} @ ${config[prefix+"host"]}:${deviceValue(config[prefix+"port"])}`:"",ssids=[...new Set([config.wifi_ssid,...(config.wifi_networks||[]).map(item=>item.ssid)])].filter(Boolean),row=(title,focus,sub)=>ui.listRow({title,sub,status:{kind:"na",text:deviceText("unknown")},href:"/#device/connections/edit/"+focus,signal});
const facts=[stats.wifi_ssid_active,w.role==="primary"?deviceText("primary"):w.role==="fallback"?deviceText("fallback"):"",board.wifi_rssi==null?"":board.wifi_rssi+" dBm"].filter(Boolean).join(" · "),alternate=endpoint("ntrip_fallback_"),hotspot=stats.ap_ip&&stats.ap_ip!=="N/A";
const wifi=row("WLAN","wifi",facts&&loaded(facts)),missing=h("p",{class:"muted"}),ntrip=row("NTRIP","ntrip"),details=h("p",{class:"device-trial"}),fallback=row(deviceText("alternative"),"fallback",alternate);
fallback.update({status:!alternate?{kind:"off",text:deviceText("not_configured")}:stats.ntrip_state==="streaming"&&stats.ntrip_endpoint==="fallback"?{kind:"ok",text:loaded(deviceText("active"))}:{kind:"off",text:loaded(tr("device.standby"))}});
missing.textContent=Array.isArray(w.unseen)&&w.unseen.length?loaded(deviceText("unseen",{names:w.unseen.map(key=>ssids[Number(key.slice(8))-1]||deviceText("unknown")).join(", "),minutes:w.scan_age_sec==null?"—":fmt(w.scan_age_sec/60,1)})):"";missing.hidden=!missing.textContent;
replace(section.body,ui.card({content:[wifi,missing,ntrip,details,fallback,dataRow("Hotspot",loaded(hotspot?tr("device.hotspot_on",null,{ip:stats.ap_ip,n:deviceValue(board.ap_clients)}):deviceState("disabled"))),ui.listRow({title:deviceText("rtcm_help"),href:"/#device/diagnostics/rtcm",signal}),edit]}));
deviceWatch(signal,()=>{const live=store.state.live||{},network=live.network||{},stale=liveView(livePollIntervalMs(currentRoute().path)).link!=="live",word=key=>network[key]!=null?[network[key],stale?deviceLast:deviceValue]:[stats[key],stats[key]?loaded:deviceValue],[access,accessMark]=word("access_state"),[state,stateMark]=word("ntrip_state"),trial=network.ntrip_trial,busy=access==="CONNECTING"||access==="APPLYING";
wifi.update({status:{kind:stale?"stale":access==="ONLINE"?"ok":busy?"busy":access?"warn":"na",text:accessMark(access==="ONLINE"?tr("ui.guided_step_connected"):busy?deviceText("connecting"):access==="SETUP"?tr("device.wifi_setup"):access==="RECOVERY"?tr("device.wifi_recovery"):deviceText("unknown"))}});
ntrip.update({status:{kind:stale?"stale":state==="streaming"?"ok":state==="disabled"?"off":state?"warn":"na",text:stateMark(state?deviceState(state):deviceText("unknown"))},sub:(stale?deviceLast:deviceValue)(`${endpoint("ntrip_")||deviceText("not_configured")} · ${deviceText("epoch_age")}: ${deviceValue((live.rtcm||{}).epoch_age_sec)} s`)});
let text=[trial?deviceText("trial",{state:deviceText(trial.state),seconds:deviceValue(trial.remaining_sec)}):"",trial?.reason?deviceState(trial.reason):"",network.ntrip_attempt==null?"":deviceText("attempt",{n:network.ntrip_attempt}),network.last_ntrip_error_code?`${ntripErrorText(network.last_ntrip_error_code)} · ${deviceValue(network.ntrip_error_age_sec)} s`:""].filter(Boolean).join(" · ");if(stale&&text)text=deviceLast(text);if(details.textContent!==text)details.textContent=text;if(details.hidden!==!text)details.hidden=!text;
});
}
const SECRET_MASK="••••••••";
function fillAccessSection(section,page){
const signal=page.signal,code=h("code",{class:"device-secret",textRaw:SECRET_MASK}),pin=h("code",{class:"device-secret",textRaw:SECRET_MASK}),hint=h("p",{role:"status"}),slot=h("div",{class:"stream-details"}),group=h("div",{class:"connection-group","data-group":"access"});let turn=0;
const hide=()=>{turn++;code.textContent=pin.textContent=SECRET_MASK;hint.textContent="";reveal.update({label:tr("ui.show")});};
const reveal=ui.button("secondary",{label:tr("ui.show"),signal,onActivate:async()=>{if(code.textContent!==SECRET_MASK)return hide();const mine=++turn;hint.textContent=tr("state.loading");let label;try{label=await deviceLabel(page);}catch(error){if(!signal.aborted&&mine===turn)hint.textContent=tr("ui.label_unavailable");return;}if(signal.aborted||mine!==turn)return;code.textContent=label.device_code||"—";pin.textContent=label.ble_pin||"—";hint.textContent="";reveal.update({label:tr("ui.hide")});}});
page.scrubs.add(()=>{hide();if(slot.key)slot.key.textContent=SECRET_MASK;group.remove();replace(slot);replace(group);});
replace(group,ui.card({content:[h("div",{class:"data-row"},h("span",{text:"Device code"}),code),dataRow(tr("device.address"),location.host),h("div",{class:"data-row"},h("span",{text:"BLE pairing PIN"}),pin),reveal,hint,ui.listRow({title:tr("device.label_sheet"),onActivate:()=>openLabelSheet(page),signal})]}),ui.disclosure({title:tr("device.streams"),content:slot,signal,onToggle:open=>{if(open)fillStreamDetails(slot,page);}}));
replace(section.body,group,ui.callout("warn",deviceText("http_notice"),{signal}),shellSignOutBridge());
}
async function fillStreamDetails(slot,page){
const signal=page.signal,seq=slot.loadSeq=(slot.loadSeq||0)+1,current=()=>!signal.aborted&&slot.isConnected&&slot.loadSeq===seq;if(slot.key)slot.key.textContent=SECRET_MASK;replace(slot,skeleton("Loading access information"));let access,status;
try{[access,status]=await Promise.all([api.json("/api/access",{signal}),optionalJson("/status",signal)]);status=status||{};}catch(error){if(current()&&error.name!=="AbortError")replace(slot,blockNotice("access-unavailable",tr("ui.access_unavailable"),()=>fillStreamDetails(slot,page)));return;}
if(!current())return;
const tcp=access.nmea_tcp||{},ble=access.ble_nus||{},portal=access.portal||{},required=tcp.authentication_required,key=slot.key=h("code",{class:"stream-key",tabIndex:0,textRaw:SECRET_MASK}),hint=slot.hint=h("p",{role:"status"});
const revealKey=ui.button("secondary",{label:deviceText("reveal"),signal,onActivate:async()=>{let label;try{label=await deviceLabel(page);}catch(error){if(current())hint.textContent=tr("ui.label_unavailable");return;}if(!current())return;const token=label.stream_token||"";key.textContent=token||"—";hint.textContent=deviceText("manual_copy");if(token&&navigator.clipboard){try{await navigator.clipboard.writeText(token);const now=slot.hint;if(!signal.aborted&&now.isConnected)now.textContent=page.label&&page.label.stream_token===token?localText("Stream key copied"):tr("device.key_changed");}catch(_){/* Manual copying remains visible. */}}}});
replace(slot,dataRow("NMEA over TCP",`${access.hostname||location.hostname}:${deviceValue(tcp.canonical_port)}`),dataRow("TCP",status.nmea_tcp?.clients),ui.switchRow({label:deviceText("auth_required"),checked:required===true,disabled:typeof required!=="boolean",reason:typeof required!=="boolean"?deviceText("unknown"):"",onChange:(value,event)=>{event.currentTarget.update({checked:required});setTcpAuthentication(page,slot,value);},signal}),dataRow("Stream key",null),key,revealKey,hint,ui.button("danger",{label:tr("ui.rotate_stream_key"),onActivate:()=>rotateStreamKey(page,slot),signal}),dataRow("Bluetooth LE",ble.name),dataRow("BLE service UUID",ble.service_uuid),dataRow("BLE TX / Notify",ble.tx_uuid),dataRow("BLE RX / Write",ble.rx_uuid),dataRow("Bluetooth",status.ble?.clients),dataRow(deviceText("transport_failures"),`${deviceValue(status.stats?.ble_auth_failures)} / ${deviceValue(status.stats?.nmea_tcp_auth_failures)}`),dataRow(deviceText("portal_failures"),portal.auth_failures),portal.blocked>0?ui.callout("warn",deviceText("portal_blocked"),{signal}):[]);
}
function deviceLabel(page){if(page.signal.aborted)return Promise.reject(requestAbortError(false));if(page.label)return Promise.resolve(page.label);if(!page.labelRead){const epoch=page.labelEpoch;page.labelRead=api.json("/api/label",{signal:page.signal}).then(label=>{if(epoch!==page.labelEpoch)return deviceLabel(page);page.label=page.rotated?{...label,stream_token:page.rotated}:label;return page.label;},error=>{if(epoch===page.labelEpoch)page.labelRead=null;throw error;});}return page.labelRead;}
function deviceLabelRotated(page,token){if(page.signal.aborted)return;if(typeof token!=="string"||!token)return deviceLabelForget(page);page.rotated=token;if(page.label)page.label={...page.label,stream_token:token};}
function deviceLabelForget(page){page.labelEpoch++;page.label=page.labelRead=page.rotated=null;}
async function openLabelSheet(page){
if(page.signal.aborted)return;const signal=page.signal,body=h("div",{class:"label-print"},h("p",{role:"status",textRaw:tr("state.loading")})),again=()=>{sheet.close();return openLabelSheet(page);};
const print=ui.button("primary",{label:tr("device.print"),disabled:true,reason:tr("state.loading"),signal,onActivate:()=>window.print()}),sheet=ui.sheet({title:tr("nav.label"),submit:null,content:body,actions:[print],className:"label-sheet",signal}),scrub=()=>replace(body),alive=()=>!signal.aborted&&sheet.isConnected&&sheet.open;
page.scrubs.add(scrub);sheet.result.then(()=>{page.scrubs.delete(scrub);scrub();});
let label,stop;try{label=await deviceLabel(page);if(!alive())return;await Promise.race([ensureQr(),sheet.result,new Promise(resolve=>signal.addEventListener("abort",stop=resolve,{once:true}))]);}catch(error){if(!alive())return;replace(body,label?blockNotice("qr-unavailable",tr("ui.qr_unavailable"),again):blockNotice("label-unavailable",tr("ui.label_unavailable"),again));return;}finally{signal.removeEventListener("abort",stop);}
if(!alive())return;const ssid=wifiQrSsid(label.wifi_qr);
replace(body,h("div",{class:"label-grid"},h("article",{class:"label-card"},ui.sectionLabel(localText("Direct web portal")),qrGraphic(`${location.origin}/#code=${encodeURIComponent(label.device_code||"")}`,"Portal QR code")),h("article",{class:"label-card"},ui.sectionLabel(localText("Device hotspot")),ssid?qrGraphic(label.wifi_qr,"Wi-Fi QR code"):notice(tr("ui.hotspot_unconfigured"),"warn"),h("p",{textRaw:ssid}))),dataRow(tr("device.address"),label.hostname||location.host),dataRow("BLE pairing PIN",label.ble_pin),h("p",{class:"muted",textRaw:tr("device.label_privacy")}));
print.update({disabled:!ssid,reason:ssid?"":tr("ui.hotspot_unconfigured")});
}
const CONFIG_FORM_POLICY={wifi_ssid:"verified_reboot",wifi_pass:"verified_reboot",wifi_networks:"verified_reboot",ntrip_enabled:"task_restart",ntrip_host:"task_restart",ntrip_port:"task_restart",ntrip_mount:"task_restart",ntrip_user:"task_restart",ntrip_pass:"task_restart",ntrip_fallback_host:"task_restart",ntrip_fallback_port:"task_restart",ntrip_fallback_mount:"task_restart",ntrip_fallback_user:"task_restart",ntrip_fallback_pass:"task_restart"};
const CONFIG_SECRET_FIELDS=["wifi_pass","ntrip_pass","ntrip_fallback_pass"];
const CONFIG_PORT_FIELDS=["ntrip_port","ntrip_fallback_port"];
const CONFIG_PRIMARY_CASTER_FIELDS=["ntrip_enabled","ntrip_host","ntrip_port","ntrip_mount","ntrip_user","ntrip_pass"];
const RESTART_MARKER_FIELDS=["wifi_ssid","ntrip_host","ntrip_mount","ntrip_fallback_host","ntrip_fallback_mount"];
const CONFIG_FIELD_LABELS={wifi_ssid:"Wi-Fi name (SSID)",wifi_pass:"Wi-Fi password",wifi_networks:"Fallback networks",ntrip_enabled:"NTRIP client",ntrip_host:"Caster host",ntrip_port:"Caster port",ntrip_mount:"Mountpoint",ntrip_user:"Caster user name",ntrip_pass:"Caster password",ntrip_fallback_host:"Fallback caster host",ntrip_fallback_port:"Fallback caster port",ntrip_fallback_mount:"Fallback mountpoint",ntrip_fallback_user:"Fallback caster user name",ntrip_fallback_pass:"Fallback caster password"};
function parseNetworkLines(text,saved){
const known=new Map((saved||[]).map(item=>[item.ssid,item]));
return String(text||"").split(/\r?\n/).map(line=>{
line=line.trim();if(!line)return null;const split=line.indexOf(":");
if(split>=0)return{ssid:line.slice(0,split).trim(),password:line.slice(split+1)};
const existing=known.get(line);
return{ssid:line,password_set:Boolean(existing&&existing.password_set)};
}).filter(Boolean);
}
function maskedNetworkText(networks){return(networks||[]).map(item=>item.ssid).join("\n");}
function sameNetworks(next,saved){
saved=saved||[];if(next.length!==saved.length)return false;
return next.every((item,index)=>typeof item.password!=="string"&&item.ssid===saved[index].ssid&&Boolean(item.password_set)===Boolean(saved[index].password_set));
}
function configFlag(value){return value===true||value==="1";}
function configChanges(values,baseline){
const changes={};
for(const key of Object.keys(CONFIG_FORM_POLICY)){
const value=values[key];if(value===undefined)continue;
if(CONFIG_SECRET_FIELDS.includes(key)){if(value!=="")changes[key]=value;}
else if(key==="wifi_networks"){const next=Array.isArray(value)?value:parseNetworkLines(value,baseline.wifi_networks);if(!sameNetworks(next,baseline.wifi_networks))changes[key]=next;}
else if(key==="ntrip_enabled"){if(configFlag(value)!==Boolean(baseline[key]))changes[key]=configFlag(value);}
else if(CONFIG_PORT_FIELDS.includes(key)){if(Number(value)!==Number(baseline[key]))changes[key]=Number(value);}
else if(String(value)!==String(baseline[key]??""))changes[key]=String(value);
}
return{changes,keys:Object.keys(changes).sort()};
}
function savedBaseline(baseline,changes){
const next=JSON.parse(JSON.stringify(baseline));
for(const key of Object.keys(changes)){
if(CONFIG_SECRET_FIELDS.includes(key)){delete next[key];next[key+"_set"]=true;}
else if(key==="wifi_networks")next[key]=changes[key].map(item=>({ssid:item.ssid,password_set:typeof item.password==="string"?item.password!=="":Boolean(item.password_set)}));
else next[key]=changes[key];
}
return next;
}
function configEffects(keys,staging){
const waiting=staging&&Array.isArray(staging.keys)?staging.keys.filter(key=>typeof key==="string"):[];
const wifi=keys.filter(key=>CONFIG_FORM_POLICY[key]==="verified_reboot").sort(),caster=keys.filter(key=>CONFIG_FORM_POLICY[key]==="task_restart").sort();
const unknown=keys.some(key=>!CONFIG_FORM_POLICY[key]);
return{restart:wifi.length>0||unknown||waiting.length>0||Boolean(staging&&staging.restart_required),reload:caster.length>0,wifi,caster,earlier:waiting.filter(key=>!keys.includes(key)).sort()};
}
function configRequired(values,baseline){
const keys=configChanges(values,baseline).keys,required=[...CONFIG_PORT_FIELDS];
if(baseline.wifi_ssid||keys.some(key=>key.startsWith("wifi_")))required.push("wifi_ssid");
const enabled=values.ntrip_enabled===undefined?Boolean(baseline.ntrip_enabled):configFlag(values.ntrip_enabled);
if(enabled&&(baseline.ntrip_host||keys.some(key=>CONFIG_PRIMARY_CASTER_FIELDS.includes(key))))required.push("ntrip_host","ntrip_mount");
return required.sort();
}
function configErrorField(code,message){
if(code==="invalid_wifi_networks")return"wifi_networks";
const named=code==="invalid_configuration"&&typeof message==="string"?/^The configuration is invalid: ([a-z0-9_]+)/.exec(message):null;
return named&&CONFIG_FORM_POLICY[named[1]]?named[1]:null;
}
function apiFailure(error){
const failure=error||{},status=Number.isInteger(failure.status)?failure.status:0,definitive=status>=400;
return{status,code:typeof failure.code==="string"?failure.code:null,reasons:Array.isArray(failure.reasons)?failure.reasons.filter(reason=>typeof reason==="string"):null,definitive,uncertain:!definitive};
}
const CONFIG_ROUTE="device/connections/edit",FIELD_SETUP_ROUTE="measure/setup",RESTART_MARKER_KEY="rtk-restart-watch";
const RESTART_TIMING={probeMs:2000,probeTimeoutMs:3000,requestTimeoutMs:3000,backNoticeMs:1500,backDeadlineMs:90000,notRestartedMs:20000,resultDeadlineMs:90000,settleDeadlineMs:60000,ntripObserveMs:30000,ntripSettleMs:2000,markerMaxAgeMs:600000};
const RESTART_MARKER_KEYS=["kind","route","started_ms","phase","apply_id","boot_id","uncertain","target_ssid","host","attempt","sections","kept","result","outcome"];
const RESTART_ANSWER_FLAGS={apply:"applying",restore:"restored",reboot:"restarting"};
function plainObject(value){return Object.prototype.toString.call(value)==="[object Object]";}
function stringItems(value){return Array.isArray(value)?value.filter(item=>typeof item==="string"):[];}
function newApplyId(random){return Array.from((random||(n=>crypto.getRandomValues(new Uint8Array(n))))(8),byte=>byte.toString(16).padStart(2,"0")).join("");}
function restartAnswerAccepted(kind,payload){return Object.prototype.hasOwnProperty.call(RESTART_ANSWER_FLAGS,kind)&&plainObject(payload)&&payload[RESTART_ANSWER_FLAGS[kind]]===true;}
function restoreScope(payload){const answer=plainObject(payload)?payload:{};return{sections:stringItems(answer.sections),kept:stringItems(answer.kept)};}
const CONFIG_FAILURE_CAUSES={access_point_not_found:"ui.guided_cause_access_point_not_found",authentication_failed:"ui.guided_cause_authentication_failed",association_failed:"ui.guided_cause_association_failed",connection_timeout:"ui.guided_cause_connection_timeout",connection_lost:"ui.guided_cause_connection_lost",apply_interrupted:"ui.guided_cause_apply_interrupted",setup_mode:"ui.guided_cause_setup_mode",storage_error:"ui.guided_cause_storage_error"};
function failureCause(code){const cause=Object.prototype.hasOwnProperty.call(CONFIG_FAILURE_CAUSES,code)?CONFIG_FAILURE_CAUSES[code]:null;return cause?tr(cause):tr("ui.guided_cause_unknown",null,{code:String(code??"?")});}
function restartStepLabel(step){return step==="wifi"?tr("ui.guided_step_wifi"):step==="storage"?tr("ui.guided_step_storage"):step==="ntrip"?"NTRIP":"HTTP";}
function ntripStep(live){
const network=live&&live.network||{},state=network.ntrip_state,config=network.ntrip_config;
const parked=["backoff","auth_error","mount_error"].includes(state)&&network.last_ntrip_error_code==="retries_exhausted";
const step=(next,detail)=>({state:next,detail,parked});
if(state==="streaming")return step("ok",tr("ui.guided_step_streaming"));
if(state==="auth_error")return step("fail",tr("ui.guided_step_credentials_rejected"));
if(state==="mount_error")return step("fail",tr("ui.guided_step_mount_not_found"));
if(parked)return step("fail",tr("ui.guided_step_retry_limit"));
if(state==="disabled"&&config==="switched_off")return step("off",tr("ui.guided_step_switched_off"));
if(state==="disabled"&&config==="incomplete")return step("off",tr("ui.guided_step_not_set_up"));
if(state==="disabled")return step("wait",tr("ui.guided_step_not_started"));
if(state==="waiting_wifi")return step("wait",tr("ui.guided_step_waiting_wifi"));
if(state==="connecting")return step("wait",tr("ui.guided_step_connecting"));
if(state==="backoff")return step("wait",tr("ui.guided_step_retrying"));
return step("wait",tr("ui.guided_step_waiting"));
}
function restartSteps(live,httpBack){
const http={step:"http",state:httpBack?"ok":"wait",detail:httpBack?tr("ui.guided_step_reachable"):tr("ui.guided_step_unreachable"),value:null};
if(!httpBack){const detail=tr("ui.guided_step_waiting_device");return[http,...["wifi","ntrip","storage"].map(step=>({step,state:"wait",detail,value:null}))];}
const network=live&&live.network||{},access=network.access_state??null,startup=live&&live.tracking_startup?live.tracking_startup.state??null:null;
const wifi=access==="ONLINE"?["ok",tr("ui.guided_step_connected")]:access==="SETUP"?["off",tr("ui.guided_step_hotspot_only")]:access==="RECOVERY"?["fail",tr("ui.guided_step_no_wifi")]:access==="CONNECTING"||access==="APPLYING"?["wait",tr("ui.guided_step_connecting")]:["wait",tr("ui.guided_step_waiting")];
const storage=startup==="ready"?["ok",tr("ui.guided_step_ready")]:startup==="error"?["fail",tr("ui.guided_step_error")]:["wait",tr("ui.guided_step_loading")];
return[http,{step:"wifi",state:wifi[0],detail:wifi[1],value:access},Object.assign({step:"ntrip",value:network.ntrip_state??null},ntripStep(live)),{step:"storage",state:storage[0],detail:storage[1],value:startup}];
}
function stepsSettled(steps){return Array.isArray(steps)&&steps.length>0&&steps.every(item=>item&&item.state!=="wait");}
function bootChanged(marker,live){const id=live&&live.system?live.system.boot_id:undefined;return typeof id==="string"?id!==marker.boot_id:null;}
function configResultTime(result,live,liveAtMs){const system=live&&plainObject(live.system)?live.system:{},then=result&&result.uptime_sec,now=system.uptime_sec;if(typeof system.boot_id!=="string"||!result||result.boot_id!==system.boot_id||!Number.isFinite(then)||!Number.isFinite(now)||now<then||!Number.isFinite(liveAtMs)||liveAtMs<=0)return null;return new Date(liveAtMs-(now-then)*1000);}
function restartPanelRows(steps,phase,hasOutcome){const before=!hasOutcome&&!["verifying","settling","final"].includes(phase),rows=before?[steps[0],{step:"signin",state:"wait",detail:phase==="back"?tr("restart.signin_detail"):tr("restart.signin_ahead")}]:steps.slice();return{before,rows,active:rows.find(item=>item.state==="wait"&&(item.step!=="signin"||phase==="back"))};}
function ntripDockView({rows,trial,begun,closed,busy,retryHidden}){const running=trial?.state==="running",reverted=trial?.state==="reverted",active=rows.some(row=>row.state==="active"),shown=Boolean(begun||running||reverted&&!closed||!retryHidden);return{shown,endpoint:running?trial.previous_label||"—":null,edit:Boolean(begun&&!busy&&rows.some(row=>row.state==="fail")),close:Boolean(!busy&&(begun?!active||!retryHidden:reverted&&!closed)),covered:Boolean(shown&&active&&busy)};}
function judgeConfigResult(marker,result){
const status=plainObject(result)?result.status:null;
if(status!=="connected"&&status!=="failed")return{state:"none"};
const details=plainObject(result.details)?result.details:{};
const own=Boolean(marker)&&typeof marker.apply_id==="string"&&typeof result.apply_id==="string"&&result.apply_id===marker.apply_id;
const facts=status==="connected"?{ssid:typeof details.ssid==="string"?details.ssid:""}:{code:typeof details.code==="string"?details.code:null,restored:stringItems(details.restored)};
return Object.assign(own?{state:status}:{state:"observed",reported:status},facts);
}
function restoredNote(restored){const labels=stringItems(restored).map(key=>localText(CONFIG_FIELD_LABELS[key]||key));return labels.length?tr("ui.guided_marked_set_back")+" "+labels.join(", "):null;}
function reportedSettingsNote(config){
if(!plainObject(config))return null;
const wifi=config.wifi_ssid?capacityText("Wi-Fi ‘{ssid}’",{ssid:String(config.wifi_ssid)}):tr("ui.guided_wifi_not_set");
const caster=config.ntrip_host?capacityText("caster {host}:{port}/{mount}",{host:String(config.ntrip_host),port:String(config.ntrip_port??""),mount:String(config.ntrip_mount??"")}):tr("ui.guided_no_caster");
return tr("ui.guided_reported_settings")+" "+[wifi,caster,config.ntrip_enabled?tr("ui.guided_ntrip_on"):tr("ui.guided_ntrip_off")].join(" · ");
}
function configFileNote(live){return live&&Array.isArray(live.config_warnings)&&live.config_warnings.some(item=>item&&item.key==="config_file")?tr("ui.guided_config_file_unread"):null;}
function wifiConnectionNote(live){
const access=live&&live.network?live.network.access_state:undefined;
if(access==="ONLINE")return tr("ui.guided_wifi_now_connected");
if(access==="CONNECTING"||access==="APPLYING")return tr("ui.guided_wifi_now_connecting");
if(access==="SETUP")return tr("ui.guided_wifi_now_setup");
if(access==="RECOVERY")return tr("ui.guided_wifi_now_recovery");
return tr("ui.guided_wifi_now_unknown");
}
function stepNotes(steps,settleTimedOut){
const notes=[];
for(const item of Array.isArray(steps)?steps:[]){
if(item.step==="ntrip"&&item.value==="auth_error")notes.push(tr("ui.guided_note_ntrip_credentials"));
if(item.step==="ntrip"&&item.value==="mount_error")notes.push(tr("ui.guided_note_ntrip_mount"));
if(item.step==="ntrip"&&item.parked)notes.push(tr("ui.guided_note_ntrip_parked"));
if(item.step==="storage"&&item.state==="fail")notes.push(tr("ui.guided_note_storage_error"));
if(settleTimedOut&&item.state==="wait")notes.push(capacityText("{step} still waiting after 60 s – state: {state}.",{step:restartStepLabel(item.step),state:item.value==null?localText("unknown"):String(item.value)}));
}
return notes;
}
function restartWarningText(live){
const parts=[],line=live&&live.active_line;
if(live&&live.measurement_progress&&live.measurement_progress.active)parts.push(tr("ui.guided_warn_measurement"));
if(line&&line.state==="recording")parts.push(capacityText("Line ‘{name}’ is recording. The restart interrupts the recording; points already saved are kept.",{name:line.name==null?"":String(line.name)}));
return parts.join(" ");
}
function restartOutcome(marker,obs,nowMs){
const seen=obs||{},reboot=marker.kind==="reboot",phase=marker.phase;
if(phase==="final")return{phase:"final",outcome:marker.outcome||null};
if(phase==="settling"){
const done=nowMs-seen.settledFromMs>=RESTART_TIMING.settleDeadlineMs||stepsSettled(seen.steps);
if(reboot)return done?{phase:"final",outcome:{state:marker.uncertain?"restart_observed":"done"}}:{phase:"settling",outcome:null};
return{phase:done?"final":"settling",outcome:marker.result||null};
}
if(phase==="verifying"){
if(nowMs-seen.resumedMs>=RESTART_TIMING.resultDeadlineMs)return{phase:"final",outcome:{state:"open"}};
const changed=bootChanged(marker,seen.live);
if(changed===false)return{phase:"restarting",outcome:null};
if(reboot)return{phase:changed?"settling":"verifying",outcome:null};
const judged=judgeConfigResult(marker,seen.result);
return judged.state==="none"?{phase:"verifying",outcome:null}:{phase:"settling",outcome:judged};
}
if(nowMs-marker.started_ms>=RESTART_TIMING.backDeadlineMs)return{phase:"final",outcome:{state:"timeout"}};
if(seen.probe==="authenticated"){
const changed=bootChanged(marker,seen.live);
if(changed===true)return{phase:reboot?"settling":"verifying",outcome:null};
if(changed===false&&nowMs-seen.sameBootSinceMs>=RESTART_TIMING.notRestartedMs)return{phase:"final",outcome:{state:"not_restarted",uncertain:Boolean(marker.uncertain)}};
}
return{phase:"restarting",outcome:null};
}
function restartOutcomeView(outcome,marker,context){
const seen=context||{},own=marker||{},facts=plainObject(outcome)?outcome:{},state=typeof outcome==="string"?outcome:facts.state;
const host=typeof own.host==="string"?own.host:"",restore=own.kind==="restore";
const view=(kind,text,notes,actions)=>({kind,text,notes:notes.filter(Boolean),actions});
const reported=()=>facts.reported==="connected"?capacityText("connected to ‘{ssid}’",{ssid:facts.ssid||""}):capacityText("not applied: {cause}",{cause:failureCause(facts.code)});
const settings=()=>{const note=reportedSettingsNote(seen.config);return note?[note,configFileNote(seen.live)]:[];};
const steps=()=>stepNotes(seen.steps,seen.settleTimedOut);
const ssid=facts.ssid||own.target_ssid||"";
if(state==="connected"&&restore)return view(state,capacityText("Backup restored: connected to ‘{ssid}’.",{ssid}),[
JSON.stringify(stringItems(own.sections))==='["connections"]'?tr("ui.guided_restore_older_backup"):null,
stringItems(own.kept).includes("wifi")?tr("ui.guided_restore_kept_wifi"):null,...steps()],["field_setup","close"]);
if(state==="connected")return view(state,host?capacityText("Applied: connected to ‘{ssid}’. Portal: http://{host}/",{ssid,host}):capacityText("Applied: connected to ‘{ssid}’.",{ssid}),[...settings(),...steps()],["field_setup","close"]);
if(state==="failed"){
const cause=failureCause(facts.code),caster=!restore&&stringItems(own.attempt&&own.attempt.keys).some(key=>CONFIG_FORM_POLICY[key]==="task_restart");
const text=restore?capacityText("Backup restored without its Wi-Fi settings: {cause}. The device returns to the previous Wi-Fi settings; the other settings from the backup apply.",{cause}):capacityText("Not applied: {cause}. The device returns to the previous Wi-Fi settings.",{cause});
return view(state,text,[restoredNote(facts.restored),...settings(),wifiConnectionNote(seen.live),caster?tr("ui.guided_caster_kept"):null],["edit","close"]);
}
if(state==="observed")return view(state,capacityText("The device reports: {reported}. This result does not belong to this request for certain.",{reported:reported()}),[...settings(),wifiConnectionNote(seen.live)],["edit","close"]);
if(state==="historic_boot")return view(state,capacityText("Configuration result since the last device start: {reported}.",{reported:reported()}),[],["edit","close"]);
if(state==="historic_unknown")return view(state,capacityText("Last recorded configuration result (time unknown): {reported}.",{reported:reported()}),[],["edit","close"]);
if(state==="timeout"){
const text=own.target_ssid?capacityText("No answer after 90 s – connect the phone to ‘{ssid}’ and reload the page.",{ssid:String(own.target_ssid)}):tr("ui.guided_timeout_device_network");
return view(state,text,[host?capacityText("Portal: http://{host}/",{host}):null],host?["open_portal","close"]:["close"]);
}
if(state==="not_restarted")return view(state,facts.uncertain||own.uncertain?tr("ui.guided_outcome_not_restarted_uncertain"):tr("ui.guided_outcome_not_restarted"),[],own.kind==="apply"?["retry_apply","close"]:["close"]);
if(state==="done")return view(state,tr("ui.guided_outcome_done"),steps(),["close"]);
if(state==="restart_observed")return view(state,tr("ui.guided_outcome_restart_observed"),steps(),["close"]);
if(state==="open")return view(state,tr("restart.open"),[],["close"]);
const phase=seen.phase||own.phase||"restarting";
if(phase==="resuming")return view(phase,tr("ui.guided_phase_resuming"),[],[]);
if(phase==="back")return view(phase,tr("ui.guided_phase_back"),[],[]);
if(phase==="verifying")return view(phase,own.kind==="reboot"?tr("ui.guided_phase_verifying_reboot"):tr("ui.guided_phase_verifying"),[],[]);
if(phase==="settling")return view(phase,tr("ui.guided_phase_settling"),[],[]);
return view(phase,tr("ui.guided_phase_restarting"),[],[]);
}
function clearRestartMarker(storage){try{storage.removeItem(RESTART_MARKER_KEY);}catch(_){}}
function readRestartMarker(storage,nowMs){
let marker=null;
try{const text=storage.getItem(RESTART_MARKER_KEY);if(text==null)return null;marker=JSON.parse(text);}catch(_){marker=null;}
if(plainObject(marker)&&marker.v===1&&Number.isFinite(marker.started_ms)&&nowMs-marker.started_ms<=RESTART_TIMING.markerMaxAgeMs)return marker;
clearRestartMarker(storage);return null;
}
function markerAttempt(attempt){
const source=plainObject(attempt)?attempt:{},kept={keys:stringItems(source.keys)};
for(const key of RESTART_MARKER_FIELDS)if(typeof source[key]==="string")kept[key]=source[key];
return kept;
}
function writeRestartMarker(storage,marker){
const source=marker||{},kept={v:1};
for(const key of RESTART_MARKER_KEYS)if(source[key]!==undefined)kept[key]=source[key];
if(kept.attempt!==undefined&&kept.attempt!==null)kept.attempt=markerAttempt(source.attempt);
try{storage.setItem(RESTART_MARKER_KEY,JSON.stringify(kept));return true;}catch(_){return false;}
}
function restartAttempt(changes){const source=plainObject(changes)?changes:{};return markerAttempt(Object.assign({},source,{keys:Object.keys(source).sort()}));}
async function watchRestart(marker,deps){
const t=Object.assign({},RESTART_TIMING,deps.timing),seen={steps:restartSteps(null,false),sameBootSinceMs:null,settleTimedOut:false};
const ask=async source=>{try{const value=await source();return plainObject(value)?value:null;}catch(_){return null;}};
const probe=async()=>{try{return await deps.probe();}catch(_){return"unreachable";}};
let now=deps.now();
const show=outcome=>deps.render({phase:marker.phase,outcome:outcome||null,steps:seen.steps,live:seen.live||null,settleTimedOut:seen.settleTimedOut});
const enter=phase=>{
marker.phase=phase;
if(phase==="verifying")seen.resumedMs=now;
if(phase==="settling")seen.settledFromMs=now;
if(phase==="restarting"){seen.sameBootSinceMs=null;seen.steps=restartSteps(null,false);}
deps.save(marker);
};
const finish=outcome=>{
seen.settleTimedOut=marker.phase==="settling"&&!stepsSettled(seen.steps);
marker.phase="final";marker.outcome=outcome;deps.save(marker);show(outcome);return outcome;
};
if(!deps.alive())return null;
if(marker.phase==="final")return marker.outcome||null;
if(marker.phase==="requested"){marker.uncertain=true;marker.phase="restarting";}
if(marker.phase==="back")marker.phase="verifying";
if(marker.phase==="verifying")seen.resumedMs=now;
if(marker.phase==="settling")seen.settledFromMs=now;
show(marker.phase==="settling"?marker.result:null);
for(;;){
if(marker.phase==="restarting"){
const answer=await probe();now=deps.now();if(!deps.alive())return null;
seen.probe=answer;seen.live=null;seen.steps=restartSteps(null,answer!=="unreachable");
if(answer==="authenticated"){seen.live=await ask(deps.live);now=deps.now();if(!deps.alive())return null;}
if(bootChanged(marker,seen.live)===false){if(seen.sameBootSinceMs===null)seen.sameBootSinceMs=now;}
else seen.sameBootSinceMs=null;
const next=restartOutcome(marker,seen,now);
if(next.phase==="final")return finish(next.outcome);
if(answer==="signed_out"){
enter("back");seen.steps=restartSteps(null,true);show();
await deps.sleep(t.backNoticeMs);now=deps.now();if(!deps.alive())return null;
deps.reload();return{state:"back"};
}
if(next.phase!=="restarting"){enter(next.phase);if(next.phase==="settling"){seen.steps=restartSteps(seen.live,true);show();}continue;}
show();
await deps.sleep(t.probeMs);now=deps.now();if(!deps.alive())return null;
continue;
}
if(marker.phase==="verifying"){
seen.live=await ask(deps.live);now=deps.now();if(!deps.alive())return null;
seen.steps=restartSteps(seen.live,seen.live!==null);seen.result=null;
let next=restartOutcome(marker,seen,now);
if(next.phase==="final")return finish(next.outcome);
if(next.phase==="restarting"){enter("restarting");show();continue;}
if(next.phase==="verifying"&&marker.kind!=="reboot"){
seen.result=await ask(deps.result);now=deps.now();if(!deps.alive())return null;
if(!seen.live&&seen.result)seen.steps=restartSteps(null,true);
next=restartOutcome(marker,seen,now);
if(next.phase==="final")return finish(next.outcome);
}
if(next.phase==="settling"){if(next.outcome)marker.result=next.outcome;enter("settling");show(marker.result);continue;}
show();
await deps.sleep(t.probeMs);now=deps.now();if(!deps.alive())return null;
continue;
}
const next=restartOutcome(marker,seen,now);
if(next.phase==="final")return finish(next.outcome);
await deps.sleep(t.probeMs);now=deps.now();if(!deps.alive())return null;
const live=await ask(deps.live);now=deps.now();if(!deps.alive())return null;
seen.live=live;seen.steps=restartSteps(live,live!==null);
if(restartOutcome(marker,seen,now).phase!=="final")show(marker.result);
}
}
const ntripText=(key,values)=>tr("ntrip."+key,undefined,values);
function configField(form,name,label,type="text",help="",options){
const base=form.configBaseline,secret=CONFIG_SECRET_FIELDS.includes(name),value=secret?"":name==="wifi_networks"?maskedNetworkText(base.wifi_networks):name==="ntrip_enabled"?base[name]?"1":"0":base[name]??"";
const field=ui.field({...CONFIG_FIELD_ATTRS[name],name,label:localText(label),type,secret,stored:secret&&Boolean(base[name+"_set"]),value,help:localText(help),multiline:name==="wifi_networks",options,placeholder:name==="wifi_networks"?ntripText("networks_placeholder"):"",signal:form.uiSignal});
for(const[key,value]of Object.entries(CONFIG_FIELD_ATTRS[name]||{}))field.input.setAttribute(key,value===true?"":String(value));
form.configFields.push(field);return field;
}
function updateConfigField(field,patch){const fold=patch.changed&&!field.kitModel().changed&&field.closest("details");field.update(patch);if(fold)fold.open=true;const error=field.querySelector(".field-error");if(error)field.input.setAttribute("aria-describedby",[field.input.getAttribute("aria-describedby"),error.id].filter(Boolean).join(" "));}
function ownConfiguration(form,signal){
const owner=new AbortController();let parent=signal;
const stop=()=>{if(owner.signal.aborted)return;parent.removeEventListener("abort",stop);if(form.configDispose)form.configDispose();for(const field of form.configFields||[])field.update({value:"",stored:false});for(const control of form.querySelectorAll("input,textarea,select"))control.value="";owner.abort();};
form.configSignal=signal;form.uiSignal=owner.signal;
form.configAlive=()=>!owner.signal.aborted&&form.isConnected;
form.configParentIs=signal=>parent===signal&&!owner.signal.aborted;
form.transferRouteOwner=(old,next)=>{if(!form.configAlive()||parent!==old||next.aborted)return false;next.addEventListener("abort",stop,{once:true});parent.removeEventListener("abort",stop);parent=next;form.configSignal=next;return true;};
parent.addEventListener("abort",stop,{once:true});addEventListener("pagehide",stop,{once:true,signal:owner.signal});if(parent.aborted)stop();
}
let pendingConfigEdit=null;
const CONFIG_OFF={autocapitalize:"off",spellcheck:"false"};
const CONFIG_FIELD_ATTRS=Object.freeze(Object.fromEntries(Object.entries({wifi_ssid:{maxLength:32,...CONFIG_OFF},wifi_pass:{maxLength:63,minLength:8},ntrip_host:{maxLength:64,...CONFIG_OFF},ntrip_port:{inputMode:"numeric",min:1,max:65535},ntrip_mount:{maxLength:64,pattern:"[^\\/]*",...CONFIG_OFF},ntrip_user:{maxLength:64,...CONFIG_OFF},ntrip_fallback_host:{maxLength:64,...CONFIG_OFF},ntrip_fallback_port:{inputMode:"numeric",min:1,max:65535},ntrip_fallback_mount:{maxLength:64,pattern:"[^\\/]*",...CONFIG_OFF},ntrip_fallback_user:{maxLength:64,...CONFIG_OFF}}).map(([name,attrs])=>[name,Object.freeze(attrs)])));
function configStaging(config){
const staging=config&&plainObject(config.staging)?config.staging:{};
return{revision:typeof staging.revision==="string"?staging.revision:null,keys:stringItems(staging.keys),restart_required:staging.restart_required===true};
}
function configLabels(keys){return keys.map(key=>localText(CONFIG_FIELD_LABELS[key]||key)).join(", ");}
function configFormValues(form){
const values={};
for(const name of Object.keys(CONFIG_FORM_POLICY))if(form.elements[name])values[name]=form.elements[name].value;
return values;
}
function syncConfigForm(form){
const base=form.configBaseline,values=configFormValues(form),keys=configChanges(values,base).keys,changed=keys.length>0,required=configRequired(values,base);
for(const name of Object.keys(CONFIG_FORM_POLICY))if(form.elements[name]&&form.elements[name].tagName!=="SELECT")form.elements[name].required=required.includes(name);
for(const field of form.configFields||[]){const name=field.input.name;updateConfigField(field,{changed:keys.includes(name),required:required.includes(name),stored:CONFIG_SECRET_FIELDS.includes(name)&&Boolean(base[name+"_set"])});}
form.dataset.dirty=String(changed);
const marker=form.querySelector(".unsaved-marker");if(marker)marker.hidden=!changed;
}
function clearFieldError(form,name){
const control=name&&form.elements[name],note=name&&form.querySelector("#"+name+"-error");
if(control){control.removeAttribute("aria-invalid");control.removeAttribute("aria-describedby");}
if(note)note.remove();
}
function showFieldError(form,name,message){
const control=form.elements[name];if(!control)return;
clearFieldError(form,name);const fold=control.closest("details");if(fold)fold.open=true;
const reason=String(message||"").replace(/^The configuration is invalid: /,"");
control.setAttribute("aria-invalid","true");control.setAttribute("aria-describedby",name+"-error");
(control.closest("label")||control.parentNode).append(h("small",{class:"field-error",id:name+"-error",textRaw:capacityText("Not accepted by the device: {reason}",{reason})}));
}
function syncStagedNote(form){
const old=form.querySelector(".config-staged");if(old)old.remove();
const staging=configStaging(form.configBaseline);if(!staging.keys.length)return;
form.prepend(h("section",{class:"config-staged",role:"region","aria-label":tr("ui.guided_staged_title"),"data-revision":staging.revision},
h("p",{textRaw:tr("ui.guided_staged_waiting",null,{labels:configLabels(staging.keys)})}),
h("div",{class:"inline-actions"},iconButton(tr("ui.guided_apply_now"),()=>retryApply(null),"primary"))));
if(form.configBusy)form.querySelector(".config-staged button").disabled=true;
}
function configNotice(form,kind,message){const state=form.querySelector("p.notice[role=status]");if(state){state.className=kind?"notice "+kind:"notice";state.textContent=message;}}
function configFollowup(form,items){const box=form.querySelector(".config-followup");if(box)replace(box,items);}
function configApplyBody(id,revision){return typeof revision==="string"?{apply_id:id,staging_revision:revision}:{apply_id:id};}
function configLaterText(form){return configStaging(form.configBaseline).keys.length?tr("ui.guided_kept_memory"):tr("ui.guided_saved_later");}
async function stagedApplyChoice(form,keys,changed){
const signal=form.configSignal;
const old=form.querySelector("section.config-apply");if(old)old.remove();
let live=store.state.live;
try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,cache:"no-store",signal});}catch(_){}
if(!form.isConnected||signal&&signal.aborted)return false;
const warning=restartWarningText(live),labels=configLabels(keys);
return new Promise(resolve=>{
const stop=()=>done(false),done=value=>{if(signal)signal.removeEventListener("abort",stop);block.remove();resolve(value);};
const block=h("section",{class:"config-apply",role:"region","aria-label":tr("ui.guided_apply_title"),"data-changed":String(changed),tabindex:"-1"},
h("p",{textRaw:changed?tr("ui.guided_staging_changed_meanwhile",null,{labels})
:tr("ui.guided_apply_staged",null,{labels})}),
warning?h("p",{class:"notice warn",textRaw:warning}):[],
h("div",{class:"inline-actions"},iconButton(tr("ui.guided_apply_all"),()=>done(true),"primary"),
iconButton(tr("ui.guided_later"),()=>done(false),"secondary")));
const state=form.querySelector("p.notice[role=status]");
if(state)state.before(block);else form.append(block);
if(signal)signal.addEventListener("abort",stop,{once:true});
block.scrollIntoView({block:"nearest"});block.focus({preventScroll:true});
});
}
function configApplyRefused(form,answer,attempt){
const failure=answer.failure||{};
if(failure.status===401)return;
if(failure.status===409&&failure.code==="nothing_to_apply"){configNotice(form,"ok",tr("ui.guided_already_in_effect"));configFollowup(form,[]);return;}
const message=answer.state==="not_sent"?answer.reason||tr("ui.guided_not_sent"):localText(failure.message||"");
configNotice(form,answer.state==="not_sent"&&!answer.reason?"critical":"warn",[message,configLaterText(form)].filter(Boolean).join(" "));
configFollowup(form,[iconButton(tr("ui.guided_action_retry"),()=>retryApply(attempt),"primary")]);
}
async function applyStagedChanges(form,config,{attempt=null,changed=false}={}){
for(;;){
if(!form.isConnected)return null;
if(plainObject(config)){if(config.staging===undefined)delete form.configBaseline.staging;else form.configBaseline.staging=config.staging;syncStagedNote(form);}
const staging=configStaging(config);
configFollowup(form,[]);
if(!staging.keys.length&&!staging.restart_required){
configNotice(form,"warn",tr("ui.guided_nothing_left"));
configFollowup(form,[iconButton(tr("ui.guided_action_edit"),()=>{pendingConfigEdit={values:attempt,code:null};renderRoute();},"secondary")]);
return null;
}
if(!await stagedApplyChoice(form,staging.keys,changed)){if(form.isConnected)configNotice(form,"warn",configLaterText(form));return null;}
if(!form.isConnected)return null;
const target=attempt&&typeof attempt.wifi_ssid==="string"?attempt.wifi_ssid:null;
const answer=await requestRestart("apply",id=>api.post("/api/config/apply",configApplyBody(id,staging.revision)),{attempt,target_ssid:target,signal:form.configSignal});
if(answer.state==="accepted"||answer.state==="uncertain"){
configNotice(form,"ok",tr("ui.guided_restart_started"));
startRestartWatch("apply",answer.marker);return answer;
}
if(answer.state==="refused"&&answer.failure.status===409&&answer.failure.code==="staging_changed"){
try{config=await api.json("/api/config",{timeout:RESTART_TIMING.requestTimeoutMs});changed=true;continue;}catch(_){}
}
configApplyRefused(form,answer,attempt);return answer;
}
}
async function applyAfterSave(form,changes,summary){
const attempt=restartAttempt(changes),base=form.configBaseline;
const target=typeof changes.wifi_ssid==="string"?changes.wifi_ssid:typeof base.wifi_ssid==="string"&&base.wifi_ssid?base.wifi_ssid:null;
const answer=await requestRestart("apply",id=>api.post("/api/config/apply",configApplyBody(id,summary.staging_revision)),{attempt,target_ssid:target,signal:form.configSignal});
const started=answer.state==="accepted"||answer.state==="uncertain";
await commitSavedForm(form,changes,{fresh:false,later:!started});
if(started){
configNotice(form,"ok",tr("ui.guided_restart_started"));
startRestartWatch("apply",answer.marker);return;
}
noteSavedStaging(form,summary);
if(answer.state==="refused"&&answer.failure.status===409&&answer.failure.code==="staging_changed"){
let config=null;
try{config=await api.json("/api/config",{timeout:RESTART_TIMING.requestTimeoutMs});}catch(_){}
if(config){applyStagedChanges(form,config,{attempt,changed:true});return;}
}
configApplyRefused(form,answer,attempt);
}
let lastChangeClosed=false;
async function lastChangeNotice(form,signal){
if(lastChangeClosed||restartWatchState||readRestartMarker(restartStorage(),Date.now()))return;
const timeout=RESTART_TIMING.requestTimeoutMs;
let result=null,live=null,arrivedAt=0;
try{[result,live]=await Promise.all([api.json("/api/config-result",{signal,timeout}),api.json("/api/ui/live",{signal,timeout}).then(value=>{arrivedAt=Date.now();return value;})]);}catch(_){return;}
const region=form.querySelector(':scope>[data-notice-region="last-change"]');
if(!form.isConnected||!region||restartWatchState||lastChangeClosed)return;
const judged=judgeConfigResult(null,result);if(judged.state!=="observed")return;
const current=live&&plainObject(live.system)?live.system.boot_id:undefined;
const state=result.boot_id==null?"historic_unknown":typeof current==="string"&&result.boot_id===current?"historic_boot":null;
if(!state)return;
const view=restartOutcomeView(Object.assign({},judged,{state}),null,{}),at=configResultTime(result,live,arrivedAt);
const line=ui.callout(judged.reported==="connected"?"info":"warn",(at?RtkI18n.formatTime(at)+" · ":"")+view.text,{signal:form.uiSignal,onDismiss:()=>{lastChangeClosed=true;line.remove();}});
line.classList.add("config-last-change");line.dataset.notice="last-change";replace(region,line);
}
async function commitSavedForm(form,changes,{fresh=true,later=false}={}){
let base=savedBaseline(form.configBaseline,changes);
if(fresh&&!later){try{base=await api.json("/api/config");}catch(_){}}
const keepNtrip=form.preserveNtrip?.();if(keepNtrip)for(const key of Object.keys(base))if(key.startsWith("ntrip_"))base[key]=form.configBaseline[key];
form.configBaseline=base;
for(const name of CONFIG_SECRET_FIELDS)if(form.elements[name]&&(!keepNtrip||name==="wifi_pass"))form.elements[name].value="";
if(form.elements.wifi_networks)form.elements.wifi_networks.value=maskedNetworkText(base.wifi_networks);
syncConfigForm(form);
}
function noteSavedStaging(form,summary){
form.configBaseline.staging={revision:typeof summary.staging_revision==="string"?summary.staging_revision:null,keys:stringItems(summary.staged),restart_required:summary.restart_required===true};
syncStagedNote(form);
}
function ntripEvidence(tx,live){
const net=live&&live.network||{},load=net.ntrip_config_loads,limit=536870911,age=net.msm_age_sec;
if(!tx||typeof tx.applied!=="boolean"||!tx.boot||live?.system?.boot_id!==tx.boot||!Number.isInteger(tx.fence)||tx.fence<0||tx.fence>=limit||!Number.isInteger(load)||load>=limit||load<tx.fence||tx.applied&&load===tx.fence)return{state:"unknown"};
const trial=net.ntrip_trial;
if(tx.applies){if(!trial||!["running","confirmed","reverted"].includes(trial.state))return{state:"unknown"};if(trial.state==="reverted")return{state:"reverted",load,reason:trial.reason,previous:trial.previous_label};if(trial.state!=="confirmed")return{state:trial.remaining_sec===0?"reverting":"running",load};}
return Number.isInteger(age)&&age>=0&&age<=limit?{state:"confirmed",load}:{state:"waiting",load};
}
function ntripRevision(value,boot){const match=typeof value==="string"&&/^([0-9a-f]{8}):(0|[1-9]\d{0,8})$/.exec(value);return match&&match[1]===boot&&Number(match[2])<536870911?value:null;}
function ntripAuthority(live){const net=live?.network||{},trial=net.ntrip_trial,age=net.msm_age_sec;return JSON.stringify([live?.system?.boot_id,net.ntrip_config_loads,trial?.state,trial?.previous_label,trial?.reason,Number.isInteger(age)&&age>=0&&age<=536870911]);}
function ntripReadbackCurrent(observed,live,latest,boot){const currentBoot=latest?.system?.boot_id,readBoot=live?.system?.boot_id,load=latest?.network?.ntrip_config_loads,readLoad=live?.network?.ntrip_config_loads;if(currentBoot&&currentBoot!==boot&&readBoot===boot||currentBoot===readBoot&&Number.isInteger(load)&&Number.isInteger(readLoad)&&load>readLoad)return false;return latest===observed||ntripAuthority(latest)===ntripAuthority(live);}
function ntripConfigMatches(expected,actual){return Boolean(actual)&&Object.keys(CONFIG_FORM_POLICY).filter(key=>key.startsWith("ntrip_")).every(key=>CONFIG_SECRET_FIELDS.includes(key)?Boolean(expected[key+"_set"])===Boolean(actual[key+"_set"]):expected[key]===actual[key]);}
function ntripSteps(live,phase,detail,applies){
const connection=ntripStep(live),done=typeof applies==="boolean"&&!['idle','checking','rejected'].includes(phase),failed=phase==="reverted"||phase==="no_data",confirmed=phase==="confirmed",disabled=phase==="disabled";
return[{id:"validate",title:ntripText("validate"),state:phase==="rejected"?"fail":phase==="checking"?"active":done?"done":"pending",detail:phase==="rejected"?detail:""},
{id:"apply",title:ntripText("apply"),state:done?"done":"pending",detail:done?ntripText(applies?"rollback_set":"applied"):""},
{id:"connect",title:ntripText("connect"),state:disabled?"done":done&&connection.state==="fail"?"fail":done&&connection.state==="ok"?"done":done?"active":"pending",markState:disabled?"off":undefined,detail:done?[(live?.network?.ntrip_state==="streaming"?ntripText("connected"):connection.detail),ntripText("elapsed_unknown")].join(" · "):""},
{id:"corrections",title:ntripText("corrections"),state:failed?"fail":confirmed||disabled?"done":done?"active":"pending",markState:disabled?"off":undefined,detail:done?detail:""}];
}
function restoreNtripSteps(marker,context){
const live=context.live,net=live?.network||{},trial=net.ntrip_trial,known=context.outcome?.state==="connected"&&context.config&&bootChanged(marker,live)===true;
const phase=!known?"idle":context.config.ntrip_enabled===false?"disabled":trial?.state==="reverted"?"reverted":Number.isInteger(net.msm_age_sec)&&net.msm_age_sec>=0&&net.msm_age_sec<=536870911?"confirmed":"waiting";
const detail=!known?ntripText("unknown"):phase==="disabled"?ntripText("disabled"):phase==="reverted"?ntripText("reverted",{endpoint:trial.previous_label||"—",reason:ntripErrorText(trial.reason)}):phase==="confirmed"?ntripText("observed_proof"):trial?.state==="running"?ntripText(trial.remaining_sec===0?"reverting":"remaining",{seconds:trial.remaining_sec??"—"}):ntripText("waiting_epoch");
return ntripSteps(live,phase,detail,known?Boolean(trial):undefined);
}
function attachNtripProgress(form){
const steps=ui.stepList([]),message=h("p",{role:"status"}),details=h("p"),retry=ui.button("secondary",{label:ntripText("check_effective"),signal:form.uiSignal,onActivate:()=>verify(true)}),panel=ui.card({content:[ui.sectionLabel(ntripText("progress")),steps,details,message,retry]});panel.classList.add("ntrip-progress");
let tx=null,serial=0,reading=false,observedRunning=false,observedTerminal=null;
const endpoint=base=>["ntrip_","ntrip_fallback_"].filter(prefix=>base?.[prefix+"host"]).map(prefix=>`${base[prefix+"mount"]||"—"} @ ${base[prefix+"host"]}:${base[prefix+"port"]}`).join(" · ")||"—";
const blocked=()=>Boolean(reading||!(tx?.readback&&tx.readback===store.state.live)&&(tx?.applies&&!tx.readback&&tx.boot===store.state.live?.system?.boot_id&&!['confirmed','reverted','rejected'].includes(tx.phase)||store.state.live?.network?.ntrip_trial?.state==="running"));
const set=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
const commit=(actual,clear)=>{form.configBaseline=actual;if(clear){for(const key of CONFIG_SECRET_FIELDS)form.elements[key].value="";form.elements.wifi_networks.value=maskedNetworkText(actual.wifi_networks);}syncConfigForm(form);syncStagedNote(form);};
async function verify(explicit=false){
if(reading||!tx||!form.configAlive())return;const token=serial,current=tx,signal=form.configSignal,observed=store.state.live,evidence=ntripEvidence(current,observed),key=JSON.stringify([evidence.state,evidence.load]);
if(!explicit&&current.checked===key)return;current.checked=key;reading=true;paint();
try{const before=await api.json("/api/ui/live",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
const actual=await api.json("/api/config",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
const live=await api.json("/api/ui/live",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
if(!ntripReadbackCurrent(observed,live,store.state.live,current.boot)){current.phase="unknown";return;}
const sameBoot=before?.system?.boot_id&&before.system.boot_id===live?.system?.boot_id,load=before?.network?.ntrip_config_loads,nextLoad=live?.network?.ntrip_config_loads;
const stable=sameBoot&&Number.isInteger(load)&&load>=0&&load<536870911&&load===nextLoad;
const inactive=![before,live].some(value=>value?.network?.ntrip_trial?.state==="running"),proof=stable?ntripEvidence(current,live):{state:"unknown"},same=ntripConfigMatches(current.target,actual),bound=current.revision&&current.revision===ntripRevision(actual?.ntrip_revision,current.boot);
if(!same||!bound||Number.isInteger(load)&&Number.isInteger(nextLoad)&&load!==nextLoad)current.conflicted=true;
if(stable||explicit&&sameBoot&&inactive&&load===nextLoad&&(load==null||load===536870911)){commit(actual,false);if(inactive){current.readback=observed||{};}}
if(same&&!current.conflicted&&(proof.state==="confirmed"||current.applies===false&&current.target.ntrip_enabled===false&&proof.state!=="unknown")){current.phase=current.target.ntrip_enabled===false?"disabled":"confirmed";commit(actual,form.configEditSerial===current.edit);}
else if(proof.state==="reverted"&&current.applies){current.phase="reverted";current.reason=proof.reason;current.effective=endpoint(actual);}
else current.phase=current.conflicted||!same||proof.state==="unknown"||proof.state==="confirmed"?"unknown":"waiting";
}catch(error){if(form.configAlive()&&token===serial&&!signal.aborted)current.phase="unknown";}
finally{reading=false;if(form.configAlive()&&token===serial){paint();form.refreshLock?.();}}
}
function paint(){
if(!form.configAlive())return;const live=store.state.live||{},network=live.network||{},trial=network.ntrip_trial,fresh=liveView(livePollIntervalMs(currentRoute().path)).link==="live";
if(!tx&&fresh&&trial?.state==="running")observedRunning=true;
if(!tx&&observedRunning&&fresh&&['confirmed','reverted'].includes(trial?.state)&&observedTerminal!==trial.state){observedTerminal=trial.state;const token=serial,signal=form.configSignal;api.json("/api/config",{signal,cache:"no-store"}).then(actual=>{if(form.configAlive()&&token===serial&&!signal.aborted){commit(actual,false);paint();}},()=>{});}
if(tx?.restart&&live.system?.boot_id&&live.system.boot_id!==tx.boot)tx.phase="unknown";
if(tx?.phase==="waiting"&&fresh&&["confirmed","reverted"].includes(trial?.state)&&ntripEvidence(tx,live).state==="unknown")tx.phase="unknown";
const phase=tx?.phase||(trial?.state==="reverted"?"reverted":trial?.state==="confirmed"&&Number.isInteger(network.msm_age_sec)&&network.msm_age_sec>=0&&network.msm_age_sec<=536870911?"confirmed":trial?"waiting":"idle"),proof=tx&&ntripEvidence(tx,live),remaining=trial?.remaining_sec,waiting=tx&&!['confirmed','reverted','disabled','rejected','checking'].includes(phase);
let detail=(!tx||tx.applies)&&trial?.state==="running"?ntripText(remaining===0?"reverting":"remaining",{seconds:remaining??"—"}):ntripText("waiting_epoch")+(tx?.applies===false?" "+ntripText("preview_no_trial"):"");
if(!fresh)detail=deviceLast(detail);
if(phase==="confirmed")detail=ntripText(tx?"confirmed":"observed_proof");else if(phase==="reverted")detail=ntripText("reverted",{endpoint:tx?.effective||trial?.previous_label||"—",reason:ntripErrorText(tx?.reason||trial?.reason)});else if(phase==="disabled")detail=ntripText("disabled");else if(phase==="unknown")detail=ntripText("unknown");else if(phase==="rejected")detail=tx.reason;
else if(waiting&&fresh&&tx.applies===false&&performance.now()-tx.started>=60000)detail=ntripText("no_data",{reason:network.last_ntrip_error_code?ntripErrorText(network.last_ntrip_error_code):ntripText("unknown")});
const shown=waiting&&fresh&&tx.applies===false&&performance.now()-tx.started>=60000?"no_data":phase==='idle'&&trial?'waiting':phase,rows=ntripSteps(fresh?live:null,shown,detail,tx?tx.applies:trial?true:undefined);if(!fresh)for(const row of rows.slice(2))row.markState="stale";
steps.update({steps:rows,activeId:rows.find(row=>row.state==="active")?.id});set(details,ntripText("configured",{endpoint:endpoint(form.configBaseline)}));set(message,tx?["confirmed","reverted","disabled","unknown"].includes(phase)?detail:"":trial?(fresh?value=>value:deviceLast)(ntripText("observed",{state:deviceText(trial.state)})):ntripText("before"));const hidden=!(tx&&phase==="unknown");if(retry.hidden!==hidden)retry.hidden=hidden;retry.update({disabled:reading,reason:reading?ntripText("busy"):""});
if(waiting&&fresh&&['confirmed','reverted'].includes(proof.state))verify();form.refreshLock?.();
}
form.preserveNtrip=()=>Boolean(tx&&!["confirmed","reverted","disabled","rejected"].includes(tx.phase));
form.configDispose=()=>{serial++;tx=null;};deviceWatch(form.uiSignal,paint);
return{panel,paint,blocked,begin(changes){serial++;const revision=form.configBaseline.staging?.revision||"",boot=/^([0-9a-f]{8})-\d+$/.exec(revision);tx={phase:"checking",target:savedBaseline(form.configBaseline,changes),boot:boot?.[1]||store.state.live?.system?.boot_id,edit:form.configEditSerial,started:performance.now()};paint();},async accepted(summary,restart=false){if(!tx)return;tx.restart=restart;tx.applies=summary?.trial?.applies;tx.fence=summary?.trial?.load_before;tx.revision=ntripRevision(summary?.trial?.revision,tx.boot);tx.applied=Array.isArray(summary?.applied)?summary.applied.some(key=>typeof key==="string"&&key.startsWith("ntrip_")):null;tx.phase=tx.revision&&typeof tx.applies==="boolean"&&Number.isInteger(tx.fence)&&tx.fence>=0&&tx.fence<536870911?"waiting":"unknown";if(!restart&&!tx.applies&&tx.phase!=="unknown")await verify(true);paint();},rejected(error){if(!tx)return;tx.phase=apiFailure(error).definitive?"rejected":"unknown";tx.reason=localText(error.message||String(error));paint();}};
}
function ntripDock(form,inner,bar){
const steps=inner.panel.children[1],retry=inner.panel.children[4],note=h("p",{class:"config-dock-note",hidden:true}),trialOf=()=>store.state.live?.network?.ntrip_trial;let begun=false,closedAt=null,refused="",seenRun=false;
const seen=()=>{const live=store.state.live;return JSON.stringify([live?.system?.boot_id,live?.network?.ntrip_config_loads,trialOf()?.state]);};
const edit=ui.button("secondary",{label:tr("ui.guided_action_edit"),signal:form.uiSignal,onActivate:()=>{if(!form.configAlive())return;const input=(form.configFields.find(item=>item.kitModel().changed)||{}).input||form.elements.ntrip_host;input.closest("details")?.update({open:true});input.focus();}});
const close=ui.button("secondary",{label:tr("ui.guided_action_close"),signal:form.uiSignal,onActivate:()=>{begun=false;closedAt=seen();sync();}});
const actions=h("div",{class:"inline-actions"},edit,close),node=h("div",{class:"config-dock"},inner.panel,bar),set=(item,key,value)=>{if(item[key]!==value)item[key]=value;};
inner.panel.append(note,actions);
function sync(){
if(!form.configAlive())return;const trial=trialOf(),view=ntripDockView({rows:steps.kitModel().steps,trial,begun,closed:closedAt===seen(),busy:Boolean(form.configBusy||inner.blocked()),retryHidden:retry.hidden});
set(inner.panel,"hidden",!view.shown);set(note,"textContent",view.endpoint?ntripText("dock_fallback",{endpoint:view.endpoint}):"");set(note,"hidden",!view.endpoint);
set(edit,"hidden",!view.edit);set(close,"hidden",!view.close);set(actions,"hidden",!view.edit&&!view.close);set(bar,"hidden",view.covered);
if(refused){if(trial?.state==="running")seenRun=true;else if(seenRun){if(form.querySelector("p.notice[role=status]")?.textContent===refused)configNotice(form,"","");refused="";}}
}
deviceWatch(form.uiSignal,sync);
return{...inner,node,paint(){inner.paint();sync();},begin(changes){begun=true;closedAt=null;refused="";inner.begin(changes);queueMicrotask(sync);},async accepted(summary,restart){await inner.accepted(summary,restart);sync();},rejected(error){refused=apiFailure(error).code==="ntrip_trial_pending"?localText(error.message||""):"";seenRun=false;inner.rejected(error);queueMicrotask(sync);}};
}
async function mountConfiguration(signal){
replace(main,skeleton("Loading configuration"));
const config=await api.json("/api/config",{signal});if(signal.aborted)return;
const form=h("form",{class:"configuration-layout","data-dirty":"false"});
form.configBaseline=config;ownConfiguration(form,signal);
form.configFields=[];form.configEditSerial=0;
const field=(name,label,type,help,options)=>configField(form,name,label,type,help,options);
const card=(label,...content)=>{const node=ui.card({content:[ui.sectionLabel(ntripText(label)),...content]});node.classList.add("config-section");return node;};
const scan=ui.button("secondary",{label:localText("Scan networks"),signal:form.uiSignal,onActivate:async()=>{
if(form.configBusy)return;const owner=form.configSignal;lock(true);say("",localText("Scanning for Wi-Fi networks …"));
try{let result=await api.json("/api/wifi-scan",{signal:owner});
for(let attempt=0;result.status==="pending"&&attempt<16;attempt++){await new Promise(resolve=>setTimeout(resolve,750));if(owner.aborted||!form.configAlive())return;result=await api.json("/api/wifi-scan",{signal:owner});}
if(owner.aborted||!form.configAlive())return;
if(result.status==="pending")throw Error(ntripText("scan_pending"));
if(result.status!=="ready")throw Error(ntripText("unknown"));
const options=(result.networks||[]).map(network=>({value:network.ssid,label:`${network.ssid} · ${network.rssi} dBm`}));
if(!options.length)throw Error(localText("No Wi-Fi networks were found."));
const selected=await ui.sheet({title:localText("Visible Wi-Fi networks"),fields:[{name:"ssid",label:localText("Network"),type:"select",options}],submit:localText("Use network"),signal:form.uiSignal}).result;
if(!form.configAlive()||owner.aborted)return;
if(selected){form.elements.wifi_ssid.value=selected.ssid;clearFieldError(form,"wifi_ssid");closeReview();syncConfigForm(form);}
say("ok",localText(selected?"Network selected. Save to apply it.":"Wi-Fi scan complete."));
}catch(error){if(form.configAlive()&&!owner.aborted)say("critical",localText(error.message));}finally{if(form.configAlive())lock(false);}
}});
const networks=field("wifi_networks","Fallback networks","text",ntripText("networks_help")),more=iconButton("?",()=>{if(!form.configAlive())return;const open=more.getAttribute("aria-expanded")!=="true";more.setAttribute("aria-expanded",String(open));updateConfigField(networks,{help:ntripText("networks_help")+(open?" "+tr("ui.network_format_help"):"")});},"text");
more.setAttribute("aria-expanded","false");more.setAttribute("aria-label",ntripText("networks_more"));more.setAttribute("aria-describedby",networks.querySelector("small").id);
const wifi=card("section_wifi",field("wifi_ssid","SSID"),scan,field("wifi_pass","Password","password"),h("div",{class:"config-help"},networks,more));
const caster=prefix=>["host","port","mount","user","pass"].map((key,index)=>field(prefix+key,["Host","Port","Mountpoint","Username","Password"][index],key==="port"?"number":key==="pass"?"password":"text"));
const fallbackView=base=>base.ntrip_fallback_host?{sub:`${base.ntrip_fallback_mount||"—"} @ ${base.ntrip_fallback_host}:${base.ntrip_fallback_port}`,mark:undefined}:{sub:ntripText("fallback_empty"),mark:"off"};
const enabled=field("ntrip_enabled","NTRIP client","text","",[{value:"1",label:localText("Enabled")},{value:"0",label:localText("Disabled")}]),primary=caster("ntrip_");
const fallback=ui.disclosure({title:ntripText("fallback"),...fallbackView(config),open:false,content:caster("ntrip_fallback_"),signal:form.uiSignal});
const ntrip=card("section_caster",enabled,...primary,fallback);
const fields=h("fieldset",{class:"config-fields"},
h("legend",{class:"visually-hidden",textRaw:tr("ui.guided_fields_legend")}),wifi,ntrip);
const marker=h("p",{class:"unsaved-marker",hidden:true,textRaw:tr("ui.guided_unsaved")});
const review=h("section",{class:"config-review",role:"region","aria-label":tr("ui.guided_review_title"),tabindex:"-1",hidden:true});
const state=h("p",{class:"notice",role:"status",
text:"Changes are validated before the receiver restarts."});
const checkButton=ui.button("primary",{label:ntripText("save_connect"),signal:form.uiSignal,onActivate:()=>form.requestSubmit()});
const discard=ui.button("secondary",{label:ntripText("discard"),signal:form.uiSignal,onActivate:async()=>{
if(form.configBusy)return;if(form.dataset.dirty==="true"&&!await ui.confirm({title:ntripText("discard_title"),description:ntripText("discard_detail"),confirmLabel:ntripText("discard"),danger:true,signal:form.uiSignal}).result)return;
if(!form.configAlive())return;closeReview();for(const field of form.configFields){const name=field.input.name,base=form.configBaseline;field.update({value:CONFIG_SECRET_FIELDS.includes(name)?"":name==="wifi_networks"?maskedNetworkText(base.wifi_networks):name==="ntrip_enabled"?base[name]?"1":"0":base[name]??"",reset:(field.kitModel().reset||0)+1});clearFieldError(form,name);}syncConfigForm(form);
}}),bar=ui.actionBar("1:2",discard,checkButton);
const path=currentRoute().path,installShell=()=>{shell.setActionBar(progress.node,"single",form.configSignal);};
form.restoreShell=()=>{if(!form.configAlive()||!form.configParentIs(activeController&&activeController.signal)||currentRoute().path!==path||restartHoldActive())return;setHeader(currentRoute());installShell();};
const followup=h("div",{class:"inline-actions config-followup"});
const foot=h("p",{class:"config-foot"});
const progress=ntripDock(form,attachNtripProgress(form),bar);form.append(fields,marker,review,state,followup,foot);
let reviewSerial=0,locked=false;
const say=(kind,message)=>{state.className=kind?"notice "+kind:"notice";state.textContent=message;};
const closeReview=()=>{reviewSerial+=1;review.hidden=true;review.replaceChildren();};
const lock=on=>{if(form.uiSignal.aborted)return;locked=on;form.configBusy=on;const trial=progress.blocked(),disabled=on||restartHoldActive()||trial,reason=disabled?ntripText(trial?store.state.live?.network?.ntrip_trial?.state==="running"?"trial_busy":"unknown":"busy"):"";fields.disabled=disabled;for(const field of form.configFields)updateConfigField(field,{disabled,reason});for(const button of [checkButton,discard,scan])button.update({disabled,reason});form.querySelectorAll(".config-review button,.config-staged button,.config-followup button").forEach(item=>{item.disabled=disabled;});};form.setLocked=lock;form.refreshLock=()=>lock(locked);
form.addEventListener("input",event=>{if(locked||progress.blocked())return;form.configEditSerial++;clearFieldError(form,event.target&&event.target.name);closeReview();syncConfigForm(form);});
const openReview=async()=>{
if(progress.blocked()||!form.configAlive())return;const serial=++reviewSerial,{changes,keys}=configChanges(configFormValues(form),form.configBaseline);
configFollowup(form,[]);
if(!keys.length){closeReview();say("",tr("ui.guided_no_changes"));return;}
const effects=configEffects(keys,configStaging(form.configBaseline));
let warning="";
if(effects.restart){let live=store.state.live;try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,signal:form.configSignal});}catch(_){}warning=restartWarningText(live);}
if(serial!==reviewSerial||!form.configAlive())return;
const group=(effect,heading,list)=>h("div",{class:"config-effect","data-effect":effect},h("p",{textRaw:heading}),list.length?h("ul",{},...list.map(key=>h("li",{textRaw:localText(CONFIG_FIELD_LABELS[key]||key)}))):[]);
const actions=h("div",{class:"inline-actions"});
if(effects.restart)actions.append(iconButton(tr("ui.guided_save_restart"),()=>saveChanges(changes,"restart"),"primary"),iconButton(tr("ui.guided_save_later"),()=>saveChanges(changes,"later"),"secondary"));
else actions.append(iconButton(tr("ui.guided_save"),()=>saveChanges(changes,"plain"),"primary"));
actions.append(iconButton(tr("ui.guided_back_to_editing"),()=>{closeReview();const control=form.elements[keys[0]];if(control)control.focus();},"secondary"));
review.dataset.restart=String(effects.restart);
replace(review,h("h2",{textRaw:tr("ui.guided_review_title")}),
effects.restart?group("restart",effects.wifi.length?tr("ui.guided_review_restart_wifi"):tr("ui.guided_review_restart_staged"),effects.wifi):[],
effects.caster.length?group("now",ntripText(effects.restart?"preview_restart":"preview_now")+" "+ntripText(changes.ntrip_enabled===false||!form.configBaseline.ntrip_enabled||!form.configBaseline.ntrip_host?"preview_no_trial":"preview_trial",{endpoint:form.configBaseline.ntrip_mount||"—"}),effects.caster):[],
effects.earlier.length?h("p",{textRaw:tr("ui.guided_review_earlier",null,{labels:configLabels(effects.earlier)})}):[],
warning?h("p",{class:"notice warn",textRaw:warning}):[],actions);
review.hidden=false;review.scrollIntoView({block:"nearest"});review.focus({preventScroll:true});
};
const saveFailed=async error=>{
const failure=apiFailure(error);
if(failure.status===409&&failure.code==="staging_changed"){
try{const fresh=await api.json("/api/config",{signal:form.configSignal});if(!form.configAlive())return;if(fresh.staging===undefined)delete form.configBaseline.staging;else form.configBaseline.staging=fresh.staging;syncStagedNote(form);}catch(_){}
say("warn",tr("ui.guided_staging_changed"));
await openReview();return;
}
closeReview();
if(!failure.definitive){say("critical",tr("ui.guided_uncertain"));return;}
const named=failure.status===400?configErrorField(failure.code,error.message):null;
if(named&&form.elements[named]){showFieldError(form,named,error.message);say("critical",tr("ui.guided_field_rejected"));form.elements[named].focus();}
else say("critical",localText(error.message));
};
const saved=async(summary,changes,choice)=>{
closeReview();if(configEffects(Object.keys(changes),null).reload)await progress.accepted(summary,summary?.restart_required!==false);if(!form.configAlive())return;
if(summary&&summary.restart_required===false){
if(configEffects(Object.keys(changes),null).reload){say("",ntripText("checking_effective"));}
else{await commitSavedForm(form,changes);say("ok",localText("Configuration saved and in effect; no restart needed."));}
if(summary&&typeof summary.staging_revision==="string")noteSavedStaging(form,summary);
return;
}
if(choice==="restart"){await applyAfterSave(form,changes,summary||{});return;}
await commitSavedForm(form,changes,{fresh:false,later:true});
noteSavedStaging(form,summary||{});
if(choice==="plain"&&summary&&summary.restart_required===true&&await confirmRestart({title:"Restart needed",
description:"The device must restart for these settings to take effect.",submit:"Restart now"})){await applyAfterSave(form,changes,summary);return;}
const kept=Boolean(summary&&Array.isArray(summary.staged)&&summary.staged.length);
say(kept?"warn":"ok",kept?tr("ui.guided_kept_memory"):tr("ui.guided_saved_later"));
};
const saveChanges=async(changes,choice)=>{
if(locked||progress.blocked()||!form.configAlive())return;const staging=configStaging(form.configBaseline);
if(configEffects(Object.keys(changes),null).reload)progress.begin(changes);lock(true);say("",tr("ui.guided_saving"));configFollowup(form,[]);
let summary;
try{summary=await api.put(staging.revision===null?"/api/config":"/api/config?staging_revision="+encodeURIComponent(staging.revision),changes,{signal:form.uiSignal});}
catch(error){if(!form.configAlive())return;progress.rejected(error);lock(false);await saveFailed(error);return;}
if(!form.configAlive())return;
try{await saved(summary,changes,choice);}
finally{const watch=restartWatchState&&restartWatchState.promise;if(watch)watch.then(()=>lock(false),()=>lock(false));else lock(false);}
};
form.addEventListener("submit",event=>{event.preventDefault();if(!locked&&!restartHoldActive()&&form.configAlive())openReview();},{signal:form.uiSignal});
deviceWatch(form.uiSignal,()=>{const text=ntripText(/^AP_/.test(store.state.live?.network?.net_mode||"")?"hotspot_ap":"hotspot");if(foot.textContent!==text)foot.textContent=text;fallback.update(fallbackView(form.configBaseline));});
form.addEventListener("invalid",event=>{if(fallback.contains(event.target))fallback.update({open:true});},{capture:true,signal:form.uiSignal});
const edit=pendingConfigEdit;pendingConfigEdit=null;
const values=edit&&plainObject(edit.values)?edit.values:{};
for(const name of RESTART_MARKER_FIELDS)if(typeof values[name]==="string"&&form.elements[name])form.elements[name].value=values[name];
syncConfigForm(form);syncStagedNote(form);
const focus=currentRoute().params.focus;
if(focus==="fallback"||form.configFields.some(item=>item.kitModel().changed&&fallback.contains(item)))fallback.update({open:true});
form.prepend(h("div",{class:"config-last-change-region",role:"status","data-notice-region":"last-change"}));
replace(main,form);installShell();progress.paint();
setConnection("Configuration loaded","ok");
if(edit){const target=form.elements[edit.code==="authentication_failed"?"wifi_pass":"wifi_ssid"];if(target)target.focus();}
else{lastChangeNotice(form,signal);const target=form.elements[focus==="fallback"?"ntrip_fallback_host":focus==="ntrip"?"ntrip_host":""];if(target)target.focus({preventScroll:true});}
}

let restartWatchState=null;
function restartActionLabel(action){return action==="edit"?tr("ui.guided_action_edit"):action==="field_setup"?tr("ui.guided_action_field_setup"):action==="retry_apply"?tr("ui.guided_action_retry"):tr("ui.guided_action_close");}
function restartStorage(){try{return sessionStorage;}catch(_){return null;}}
function newRestartWatchState(){return{token:null,phase:null,hold:false,renderBlocked:false,controller:new AbortController(),promise:null,ticker:0};}
function restartHoldActive(){return Boolean(restartWatchState&&restartWatchState.hold);}
function beginRestartHold(){
if(!restartWatchState)restartWatchState=newRestartWatchState();
restartWatchState.hold=true;++requestSerial;clearInterval(pollTimer);liveSource.stop();
if(activeController){const next=new AbortController(),form=main.querySelector("form.configuration-layout");if(form&&form.transferRouteOwner)form.transferRouteOwner(activeController.signal,next.signal);activeController.abort();activeController=next;}
}
function endRestartHold(){
const state=restartWatchState;if(!state||!state.hold)return;
const blocked=state.renderBlocked;state.hold=false;state.renderBlocked=false;
const form=main.querySelector("form.configuration-layout");if(blocked||form&&form.configParentIs&&!form.configParentIs(activeController&&activeController.signal))renderRoute();else{if(form&&form.restoreShell)form.restoreShell();startPolling();}
}
function restartHoldPlaceholder(){return h("section",{class:"restart-hold notice",role:"status"},h("p",{textRaw:tr("ui.guided_hold_placeholder")}));}
function releaseDirtyGuard(){main.querySelectorAll(".configuration-layout").forEach(form=>{form.dataset.dirty="false";});}
function finishRestartWatch(){
const state=restartWatchState;
if(state){state.token=null;if(state.controller)state.controller.abort();clearInterval(state.ticker);if(state.hold)endRestartHold();}
clearRestartMarker(restartStorage());
const node=overlay.querySelector("section.restart-watch");if(node)node.remove();
document.documentElement.style.removeProperty("--restart-watch-space");
restartWatchState=null;
}
function reloadForSignIn(){
if(leavingDocument)return;
leaveDocument(()=>{
try{const url=new URL(location.href);if(url.searchParams.has("signed_in")){url.searchParams.delete("signed_in");history.replaceState(null,"",url.pathname+url.search+url.hash);}}catch(_){}
location.reload();
});
}
async function probeSession(timeoutMs,signal){
const controller=new AbortController(),stop=()=>controller.abort(),timer=setTimeout(stop,timeoutMs);
if(signal){if(signal.aborted){clearTimeout(timer);return"unreachable";}signal.addEventListener("abort",stop,{once:true});}
try{
const response=await fetch("/api/session",{cache:"no-store",credentials:"same-origin",signal:controller.signal});
if(response.status===401)return"signed_out";
if(response.status!==200)return"reachable";
let body;try{body=await response.json();}catch(_){return"reachable";}
return body&&body.authenticated===true?"authenticated":"reachable";
}catch(_){return"unreachable";}
finally{clearTimeout(timer);if(signal)signal.removeEventListener("abort",stop);}
}
async function confirmRestart({title,description,submit,signal,warningProjector}){
if(signal){let live=null;try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,cache:"no-store",signal});}catch(_){}if(signal.aborted)return false;const warning=(warningProjector||restartWarningText)(live);return ui.confirm({title:localText(title),consequences:[localText(description),...(warning?[warning]:[])],confirmLabel:warning?tr("ui.guided_restart_anyway"):localText(submit),danger:true,signal,onCreate:(_,controls)=>queueMicrotask(()=>{if(controls.cancel.isConnected&&!signal.aborted)controls.cancel.focus();})}).result;}
let live=store.state.live;
try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,cache:"no-store"});}catch(_){}
const warning=restartWarningText(live),text=localText(description);
return Boolean(await modal({title,description:warning?text+" "+warning:text,submit:warning?tr("ui.guided_restart_anyway"):submit,danger:true}));
}
function restartSinceText(marker){return capacityText("since {n} s",{n:String(Math.max(0,Math.floor((Date.now()-Number(marker.started_ms))/1000)))});}
function showRoute(path){if(currentRoute().path===path)renderRoute();else location.hash=path;}
async function revealFieldSetup(){
for(let tries=0;tries<100;tries++){
const card=main.querySelector('[data-card="field-setup"]');
if(card){card.scrollIntoView({block:"start"});return;}
await new Promise(resolve=>setTimeout(resolve,100));
}
}
function restartAction(action,marker,context){
const outcome=plainObject(context.outcome)?context.outcome:{};
finishRestartWatch();
if(action==="edit"){pendingConfigEdit={values:plainObject(marker.attempt)?marker.attempt:null,code:typeof outcome.code==="string"?outcome.code:null};showRoute(CONFIG_ROUTE);}
else if(action==="field_setup"){showRoute(FIELD_SETUP_ROUTE);revealFieldSetup();}
else if(action==="retry_apply")return retryApply(plainObject(marker.attempt)?marker.attempt:null);
}
function renderRestartPanel(view,marker,context={}){
let node=overlay.querySelector("section.restart-watch");
if(!node){
node=h("section",{class:"restart-watch",role:"region","aria-label":tr("ui.guided_panel_title")},h("h2",{textRaw:tr("ui.guided_panel_title")}),h("p",{class:"restart-since"}),h("p",{class:"restart-result",role:"status"}),h("ul",{class:"restart-notes"}),h("div",{class:"inline-actions restart-actions"}));
node.progress=ui.stepList([]);node.progress.classList.add("restart-progress");node.children[0].after(node.progress);node.actions=new Map();overlay.append(node);
}
const outcome=plainObject(context.outcome)?context.outcome:null,steps=Array.isArray(context.steps)&&context.steps.length?context.steps:outcome?[]:restartSteps(null,false),phase=context.phase||marker.phase||"restarting",signin=phase==="back";
const {before,rows,active}=restartPanelRows(steps,phase,Boolean(outcome));
const projected=rows.map(item=>({id:item.step,title:item.step==="signin"?tr("restart.signin"):restartStepLabel(item.step),detail:item.detail||"",state:item.state==="fail"?"fail":item.state==="wait"?item===active?"active":"pending":"done",markState:item.state==="off"?"off":undefined}));if(marker.kind==="restore"){const index=projected.findIndex(row=>row.id==="ntrip");if(index>=0)projected.splice(index,1,...restoreNtripSteps(marker,context).map(row=>({...row,id:"restore-"+row.id})));}
node.progress.update({steps:projected,activeId:signin?"signin":projected.find(row=>row.state==="active")?.id});if(node.progress.hidden!==!rows.length)node.progress.hidden=!rows.length;
if(node.dataset.phase!==phase)node.dataset.phase=phase;
if(outcome&&typeof outcome.state==="string"){if(node.dataset.outcome!==outcome.state)node.dataset.outcome=outcome.state;}else delete node.dataset.outcome;
const since=node.querySelector(".restart-since"),time=restartSinceText(marker);if(since.textContent!==time)since.textContent=time;
const result=node.querySelector(".restart-result");if(result.textContent!==view.text)result.textContent=view.text;
const notes=node.querySelector(".restart-notes"),noteKey=JSON.stringify(view.notes);if(notes.noteKey!==noteKey){notes.noteKey=noteKey;replace(notes,view.notes.map(note=>h("li",{textRaw:note})));notes.hidden=!view.notes.length;}
const signal=restartWatchState&&restartWatchState.controller.signal,actions=view.actions.map(action=>{let button=node.actions.get(action);const label=action==="open_portal"?tr("ui.guided_action_portal"):restartActionLabel(action);if(!button){button=action==="open_portal"?h("a",{class:"btn secondary"}):ui.button(action==="close"?"secondary":"primary",{label,signal});node.actions.set(action,button);}if(action==="open_portal"){if(button.textContent!==label)button.textContent=label;const href="http://"+(typeof marker.host==="string"?marker.host:"")+"/#"+CONFIG_ROUTE;if(button.getAttribute("href")!==href)button.setAttribute("href",href);}else button.update({label,onActivate:()=>restartAction(action,marker,context)});return button;});
if(before){const label=tr("restart.signin");let button=node.actions.get("signin");if(!button){button=ui.button("primary",{label,signal});node.actions.set("signin",button);}button.update({label,disabled:!signin,reason:signin?"":tr("restart.signin_wait"),onActivate:()=>{releaseDirtyGuard();reloadForSignIn();}});actions.unshift(button);}
const box=node.querySelector(".restart-actions");if(actions.length!==box.children.length||actions.some((node,index)=>node!==box.children[index]))replace(box,actions);
const height=node.offsetHeight+"px";if(document.documentElement.style.getPropertyValue("--restart-watch-space")!==height)document.documentElement.style.setProperty("--restart-watch-space",height);
}
async function requestRestart(kind,send,extra={}){
const timeout=RESTART_TIMING.requestTimeoutMs,options=plainObject(extra)?extra:{},fresh={timeout,cache:"no-store",signal:options.signal};
const [live,access]=await Promise.all([api.json("/api/ui/live",fresh).catch(()=>null),api.json("/api/access",fresh).catch(()=>null),storageOperationReconcile().catch(()=>null)]);
const bootId=live&&plainObject(live.system)&&typeof live.system.boot_id==="string"?live.system.boot_id:null;
if(!bootId||options.signal&&options.signal.aborted)return{state:"not_sent",failure:null,payload:null,marker:null};
const busy=storageOperationBlocked();if(busy)return{state:"not_sent",failure:null,payload:null,marker:null,reason:busy};
finishRestartWatch();
const storage=restartStorage(),marker={kind,route:currentRoute().path,started_ms:Date.now(),phase:"requested",apply_id:newApplyId(),boot_id:bootId,uncertain:false,
host:access&&typeof access.hostname==="string"&&access.hostname?access.hostname:null,target_ssid:typeof options.target_ssid==="string"&&options.target_ssid?options.target_ssid:null,
attempt:plainObject(options.attempt)?markerAttempt(options.attempt):null};
writeRestartMarker(storage,marker);
beginRestartHold();
let payload=null,failure=null;
try{payload=await send(marker.apply_id);}
catch(error){
if(error&&error.notEmitted===true){clearRestartMarker(storage);endRestartHold();if(restartWatchState&&!restartWatchState.token)restartWatchState=null;return{state:"not_sent",failure:null,payload:null,marker:null};}
failure=Object.assign(apiFailure(error),{message:error&&typeof error.message==="string"?error.message:""});
if(failure.definitive){
clearRestartMarker(storage);endRestartHold();
if(restartWatchState&&!restartWatchState.token)restartWatchState=null;
if(failure.status===401){if(kind==="apply")releaseDirtyGuard();signInRedirect(true);}
return{state:"refused",failure,payload:null,marker:null};
}
}
marker.phase="restarting";
const accepted=!failure&&restartAnswerAccepted(kind,payload);
if(accepted&&kind==="restore")Object.assign(marker,restoreScope(payload));
if(!accepted)marker.uncertain=true;
writeRestartMarker(storage,marker);
return{state:accepted?"accepted":"uncertain",failure,payload,marker};
}
function startRestartWatch(kind,marker){
if(restartWatchState&&restartWatchState.promise)return restartWatchState.promise;
if(!restartWatchState)restartWatchState=newRestartWatchState();
const state=restartWatchState,token={},controller=state.controller,storage=restartStorage(),timeout=RESTART_TIMING.requestTimeoutMs;
const context={phase:null,steps:null,outcome:null,live:null,config:null,settleTimedOut:false};
state.token=token;state.controller=controller;marker.kind=kind;
if(!["verifying","settling","back","final"].includes(marker.phase))marker.phase="restarting";
state.phase=context.phase=marker.phase;
const alive=()=>restartWatchState===state&&state.token===token;
const paint=()=>{if(alive())renderRestartPanel(restartOutcomeView(context.outcome,marker,context),marker,context);};
let configAsked=false;
const deps={now:()=>Date.now(),sleep:ms=>new Promise(resolve=>setTimeout(resolve,ms)),alive,
probe:()=>probeSession(RESTART_TIMING.probeTimeoutMs,controller.signal),
live:()=>api.json("/api/ui/live",{timeout,signal:controller.signal,cache:"no-store"}),
result:()=>api.json("/api/config-result",{timeout,signal:controller.signal,cache:"no-store"}),
save:next=>{if(!alive())return;state.phase=next.phase;writeRestartMarker(storage,next);if(next.phase!=="restarting"&&next.phase!=="back")endRestartHold();},
reload:()=>{releaseDirtyGuard();reloadForSignIn();},
render:view=>{
if(!alive())return;
Object.assign(context,{phase:view.phase,steps:view.steps,outcome:view.outcome,settleTimedOut:view.settleTimedOut});
context.live=view.live||null;
paint();
if(!configAsked&&view.outcome&&["connected","failed","observed"].includes(view.outcome.state)){
configAsked=true;
api.json("/api/config",{timeout,signal:controller.signal,cache:"no-store"}).then(config=>{context.config=config;paint();},()=>{});
}
}};
paint();
state.ticker=setInterval(()=>{
if(!alive()||marker.phase==="final"){clearInterval(state.ticker);return;}
const node=overlay.querySelector("section.restart-watch"),since=node&&node.querySelector(".restart-since");
if(since)since.textContent=restartSinceText(marker);
},1000);
state.promise=watchRestart(marker,deps);
return state.promise;
}
async function configFormOnPage(){
const find=()=>main.querySelector("form.configuration-layout");
if(!find())showRoute(CONFIG_ROUTE);
for(let tries=0;tries<100&&!find();tries++)await new Promise(resolve=>setTimeout(resolve,100));
return find();
}
async function retryApply(attempt){
const existing=main.querySelector("form.configuration-layout");if(restartHoldActive()||existing&&existing.configBusy)return null;
finishRestartWatch();
const form=await configFormOnPage();if(!form||form.configBusy||!form.isConnected)return null;
form.configBusy=true;if(form.setLocked)form.setLocked(true);configNotice(form,"info",tr("restart.applying"));
try{let config;try{config=await api.json("/api/config",{timeout:RESTART_TIMING.requestTimeoutMs,signal:form.configSignal});}catch(error){if(form.isConnected&&error.name!=="AbortError")configNotice(form,"critical",localText(error.message||String(error)));return null;}
if(!form.isConnected||form.configSignal&&form.configSignal.aborted)return null;
return await applyStagedChanges(form,config,{attempt});
}finally{const release=()=>{if(!restartHoldActive()&&form.isConnected){form.configBusy=false;if(form.setLocked)form.setLocked(false);}},watch=restartWatchState&&restartWatchState.promise;if(watch)watch.then(release,release);else release();}
}
function resumeRestartWatch(){
const storage=restartStorage(),marker=readRestartMarker(storage,Date.now());
if(!marker)return;
if(!Object.prototype.hasOwnProperty.call(RESTART_ANSWER_FLAGS,marker.kind)){clearRestartMarker(storage);return;}
if(marker.phase==="final"){
restartWatchState=newRestartWatchState();restartWatchState.token={};restartWatchState.phase="final";
const context={phase:"final",outcome:plainObject(marker.outcome)?marker.outcome:null};
renderRestartPanel(restartOutcomeView(context.outcome,marker,context),marker,context);
return;
}
if(marker.phase==="requested"||marker.phase==="restarting"){
if(marker.phase==="requested")marker.uncertain=true;
beginRestartHold();
const state=restartWatchState,context={phase:"resuming"};
state.phase="resuming";
renderRestartPanel(restartOutcomeView(null,marker,context),marker,context);
(async()=>{
let live=null;
try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,cache:"no-store"});}catch(_){}
if(restartWatchState!==state)return;
if(bootChanged(marker,live)===true){marker.phase=marker.kind==="reboot"?"settling":"verifying";endRestartHold();}
else marker.phase="restarting";
writeRestartMarker(storage,marker);
startRestartWatch(marker.kind,marker);
})();
return;
}
if(marker.phase==="back")marker.phase="verifying";
if(marker.phase==="verifying"||marker.phase==="settling")startRestartWatch(marker.kind,marker);
else clearRestartMarker(storage);
}
let displayLanguageFocusCancel=null;
async function displayLanguageRender(){
if(displayLanguageFocusCancel)displayLanguageFocusCancel();
const source=document.activeElement,original=activeController,entry=fieldSetupEntry();
if(currentRoute().view!=="device"||!original||original.signal.aborted||!source||!main.contains(source)||!source.matches('[data-card="language"] [role="radio"]'))return renderRoute();
const listeners=new AbortController(),options={capture:true,signal:listeners.signal};let owner=original,valid=true;
const sameEntry=()=>currentRoute().view==="device"&&location.href===entry.href&&fieldSetupAt(entry);
const cancel=()=>{valid=false;owner.signal.removeEventListener("abort",cancel);listeners.abort();if(displayLanguageFocusCancel===cancel)displayLanguageFocusCancel=null;};
displayLanguageFocusCancel=cancel;owner.signal.addEventListener("abort",cancel,{once:true});
document.addEventListener("focusin",event=>{if(event.target!==source)cancel();},options);
document.addEventListener("focusout",event=>{if(event.target===source&&!original.signal.aborted)cancel();},options);
for(const type of ["pointerdown","keydown","click"])document.addEventListener(type,cancel,options);
for(const type of ["hashchange","popstate","pagehide","offline"])addEventListener(type,cancel,options);
document.addEventListener("visibilitychange",cancel,options);
if(globalThis.navigation)globalThis.navigation.addEventListener("navigate",cancel,options);
try{
await renderRoute(0,(previous,next)=>{
if(!valid||previous!==owner||previous.signal.aborted||!sameEntry()||!source.isConnected||document.activeElement!==source){cancel();return;}
owner.signal.removeEventListener("abort",cancel);owner=next;owner.signal.addEventListener("abort",cancel,{once:true});
});
if(valid&&owner!==original&&activeController===owner&&!owner.signal.aborted&&sameEntry()&&!source.isConnected&&document.activeElement===document.body){
const selected=main.querySelector('[data-card="language"] [aria-checked="true"]');
cancel();if(selected){selected.focus({preventScroll:true});selected.scrollIntoView({block:"nearest"});}
}
}finally{cancel();}
}
function themeLabel(name){return name==="light"?tr("ui.theme_light"):name==="dark"?tr("ui.theme_dark"):name==="high-contrast"?tr("display.theme_contrast"):tr("display.theme_auto");}
function themeControl(signal){const group=ui.segmented({label:tr("ui.theme_title"),options:RtkI18n.themes.map(value=>({value,label:themeLabel(value)})),value:RtkI18n.getTheme(),signal,onChange:value=>RtkI18n.setTheme(value)});group.classList.add("theme-choice");document.addEventListener("rtk-theme-change",()=>group.update({value:RtkI18n.getTheme()}),{signal});return group;}
function displayLanguages(label,signal){
const options=[{value:"de",label:"Deutsch",lang:"de"},{value:"en",label:"English",lang:"en"},{value:"pl",label:"Polski",lang:"pl"}];
const group=ui.segmented({label,options,value:RtkI18n.getLanguage(),signal,onChange:async value=>{
await RtkI18n.setLanguage(value);
if(!signal.aborted)group.update({value:RtkI18n.getLanguage()});
}});
return h("div",{},group,h("small",{class:"muted","data-language-note":"",role:"status",hidden:true}));
}
function fillDisplaySection(section,signal){const supported=globalThis.isSecureContext&&navigator.wakeLock,row=(key,label,control)=>h("div",{class:"display-row","data-card":key},h("span",{textRaw:label}),control),language=tr("display.language");section.body.classList.add("settings-layout");replace(section.body,ui.card({content:[row("language",language,displayLanguages(language,signal)),row("display",tr("ui.theme_title"),themeControl(signal)),supported?ui.switchRow({label:tr("display.awake"),sub:tr("display.preference"),checked:keepAwake,signal,onChange:async value=>{keepAwake=value;localStorage.setItem("rtk-keep-awake",String(value));await syncWakeLock();}}):[],h("div",{class:"muted display-note",textRaw:(supported?tr("display.scope"):globalThis.isSecureContext?tr("display.scope_unsupported"):tr("display.scope_http"))+" "+tr("display.method_hint")})]}));if(supported)syncWakeLock();}
function restoreRefusedText(answer){
if(answer.state==="not_sent")return answer.reason||tr("ui.guided_not_sent");
const failure=answer.failure||{};
if(failure.status===409)return tr("ui.guided_restore_busy");
if(failure.status===413)return tr("ui.guided_restore_too_large");
if(failure.status===500&&failure.code==="stage_failed")return tr("ui.guided_restore_stage_failed");
return maintRefusalText(failure);
}
const MAINTENANCE_SCOPE=["connections","credentials","measurement","field_setup","stakeout"];
const maintenanceText=key=>key==="measurement"?[tr("ui.rules_title"),tr("ui.method_title")].join(" · "):key==="field_setup"?[tr("ui.route_field_setup"),tr("ui.antenna_height_short"),tr("ui.frame_short"),tr("ui.reference_frame_epoch")].join(" · "):tr("maint."+key,key);
function maintenanceOperation(){const node=main.querySelector(".maintenance-layout");if(!node||node.ownerSignal.aborted)return null;const parent=node.ownerSignal,controller=new AbortController(),op={node,page:currentRoute().page,signal:controller.signal,started:false,left:false};const stop=()=>{controller.abort();if(!op.started)op.done();},leave=()=>{op.left=true;stop();};op.done=()=>{parent.removeEventListener("abort",stop);removeEventListener("pagehide",leave);};op.send=send=>id=>{op.successor=activeController;return send(id);};parent.addEventListener("abort",stop,{once:true});addEventListener("pagehide",leave,{once:true});return op;}
function maintenanceCurrent(op){return !op.left&&op.node.isConnected&&currentRoute().page===op.page;}
function showRestoreNotice(message,section=main.querySelector(".config-backup")){if(!section||!section.isConnected)return;const old=section.querySelector('[data-notice="restore"]');if(old)old.remove();const node=notice(message,"warn");node.dataset.notice="restore";section.append(node);}
async function maintenanceFailure(op,message,selector=".config-backup"){
if(op.signal.aborted){let next;const held=op.successor;if(!op.left&&held&&activeController===held&&!held.signal.aborted&&currentRoute().page===op.page)await renderRoute(0,(previous,successor)=>{if(previous===held)next=successor;});if(op.left)return;const root=main.querySelector(".device-page");if(!next||activeController!==next||next.signal.aborted||!root||root.ownerSignal!==next.signal||root.dataset.ready!=="true"){showFeedback({key:"maintenance-refusal",kind:"critical",text:message});return;}}
else if(!maintenanceCurrent(op))return;
showRestoreNotice(message,main.querySelector(selector));
}
function maintenanceWarning(live){if(!plainObject(live)||!("active_line" in live)||!("measurement_progress" in live))return maintenanceText("activity_unknown");const warnings=[];if(live.measurement_progress&&live.measurement_progress.active)warnings.push(tr("ui.guided_warn_measurement"));if(live.active_line&&live.active_line.state==="recording")warnings.push(maintenanceText("line_warning"));return warnings.join(" ");}
async function maintenanceBackup(){const op=maintenanceOperation();if(!op)return;op.started=true;try{const response=await api.request("/api/config/backup",{signal:op.signal,userAction:true}),blob=await response.blob();if(op.signal.aborted)return;let value;try{value=JSON.parse(await blob.text());}catch(_){throw new Error(tr("diag.invalid_file"));}if(op.signal.aborted)return;if(!plainObject(value)||value.kind!=="esp-rtk-config-backup"||!plainObject(value.config))throw new Error(tr("diag.invalid_file"));await diagFile(new File([blob],"esp-rtk-config-backup.json",{type:"application/json"}),op.signal);}catch(error){if(!op.signal.aborted)throw error;}finally{op.done();}}
function fillMaintenanceSection(section,signal){const backup=ui.card({content:[h("h2",{textRaw:tr("ui.maintenance_backup_title")}),...MAINTENANCE_SCOPE.map(key=>h("p",{"data-backup-section":key,textRaw:maintenanceText(key)})),ui.callout("warn",maintenanceText("private"),{signal}),h("p",{textRaw:maintenanceText("excluded")}),ui.listRow({title:tr("app.projects"),href:"/#projects",signal}),h("div",{class:"inline-actions"},ui.button("secondary",{label:maintenanceText("backup"),signal,onActivate:maintenanceBackup}),ui.button("secondary",{label:tr("ui.guided_backup_restore"),signal,onActivate:restoreConfiguration}))]}),restart=ui.card({content:[h("h2",{textRaw:tr("ui.maintenance_restart_title")}),h("p",{textRaw:maintenanceText("restart_scope")}),h("p",{textRaw:maintenanceText("restart_reason")}),ui.button("danger",{label:tr("ui.device_restart"),signal,onActivate:rebootDevice})]});backup.classList.add("config-backup");backup.dataset.card="config-backup";restart.dataset.card="restart";section.body.classList.add("maintenance-layout");section.body.ownerSignal=signal;const raw=rawExport();replace(section.body,backup,restart,raw);deviceWatch(signal,()=>rawExportShow(raw,store.state.live));}
async function rebootDevice(){const op=maintenanceOperation();if(!op)return;op.started=true;try{const accepted=await confirmRestart({title:tr("ui.device_restart"),description:maintenanceText("restart_scope"),submit:tr("ui.device_restart"),signal:op.signal,warningProjector:maintenanceWarning});if(!accepted||op.signal.aborted)return;const answer=await requestRestart("reboot",op.send(id=>api.post("/api/reboot",{apply_id:id})),{signal:op.signal});if(answer.state==="accepted"||answer.state==="uncertain"){releaseDirtyGuard();startRestartWatch("reboot",answer.marker);return;}await maintenanceFailure(op,answer.state==="not_sent"?answer.reason||tr("ui.guided_not_sent"):maintRefusalText(answer.failure),'[data-card="restart"]');}finally{op.done();}}
let restoreInFlight=false;
async function restoreConfiguration(){const op=maintenanceOperation();if(!op)return;const input=h("input",{type:"file",accept:"application/json,.json"});input.addEventListener("cancel",op.done,{once:true});input.addEventListener("change",async()=>{if(!input.files[0]||restoreInFlight||op.signal.aborted){op.done();return;}op.started=true;restoreInFlight=true;try{const text=await input.files[0].text();if(op.signal.aborted)return;const accepted=await confirmRestart({title:localText("Restore configuration"),description:tr("maint.restore_scope"),submit:localText("Restore and restart"),signal:op.signal,warningProjector:maintenanceWarning});if(!accepted||op.signal.aborted)return;const old=op.node.querySelector('[data-notice="restore"]');if(old)old.remove();const answer=await requestRestart("restore",op.send(id=>api.post("/api/config/restore?apply_id="+id,text)),{target_ssid:null,attempt:null,signal:op.signal});if(answer.state==="accepted"||answer.state==="uncertain"){releaseDirtyGuard();startRestartWatch("restore",answer.marker);}else await maintenanceFailure(op,restoreRefusedText(answer));}catch(error){if(!op.signal.aborted)maintenanceFailure(op,localText(error.message));}finally{restoreInFlight=false;op.done();}},{once:true});input.click();}
const LOG_RING_LIMIT=1000,LOG_POLL_MS=5000;
function diagOmitted(entries,payload){const cursor=String(payload.cursor||"").split(":"),first=entries.length?entries[0].seq:Number(cursor[1])===0?0:null;if(!/^\d+:\d+$/.test(String(payload.cursor))||!cursor.every(value=>Number.isSafeInteger(Number(value)))||Number(cursor[0])!==payload.generation||!Number.isSafeInteger(first)||first<0||entries.some((item,index)=>item.seq!==first+index)||Number(cursor[1])!==first+entries.length)return null;return first;}
function appendLogEntries(entries,incoming,limit){for(const item of incoming)entries.push(item);const dropped=Math.max(0,entries.length-limit);if(dropped)entries.splice(0,dropped);return dropped;}
function logStartText(item){const match=!item.level&&/^(?:\[[\d. ]+\]\s+)?----- (Start: .*)$/.exec(String(item.message||""));return match?match[1]:null;}
function logTime(item,full){const utc=item.utc,date=new Date((utc+946684800)*1e3);return Number.isSafeInteger(utc)&&utc>0?!full&&date.toDateString()===new Date().toDateString()?RtkI18n.formatTime(date):RtkI18n.formatDateTime(date):item.elapsed_sec==null?"":`+${fmt(item.elapsed_sec,1)} s`;}
async function diagLogPane(host,signal,ctx){
replace(host,diagLoading());
let payload=await api.json("/api/log?limit=200",{signal}),entries=[],cursor=payload.cursor,level="",query="",live=true,filtered=[],logBusy=false,again=false;appendLogEntries(entries,payload.entries||[],LOG_RING_LIMIT);if(signal.aborted)return;let status=ctx.status,run=null;
const list=h("div",{class:"log-console",role:"log","aria-live":"polite"}),count=h("b",{class:"diag-log-count"}),older=h("p",{class:"muted diag-older"}),scrollState=h("span",{class:"muted diag-scroll"});
const scroll=()=>{const value=!live?tr("diag.live_off"):list.scrollHeight-list.scrollTop-list.clientHeight<=24?tr("diag.live"):tr("diag.holding");if(scrollState.textContent!==value)scrollState.textContent=value;};list.addEventListener("scroll",scroll,{signal});
const matches=item=>{const needle=query.toLowerCase();return(!level||item.level===level)&&(!needle||`${item.source} ${item.message}`.toLowerCase().includes(needle));};
const logNode=item=>{const start=logStartText(item),value=String(item.level||"").toUpperCase(),node=h("div",{class:"log-entry "+(start?"log-start":value.toLowerCase())},h("span",{textRaw:logTime(item)}),start?h("b",{textRaw:tr("diag.log_start")}):h("b",{},h("span",{"aria-hidden":"true"},ui.stateMark(value==="ERROR"?"fail":value==="WARN"?"warn":"na",{size:22})),h("span",{textRaw:[item.level,item.source].filter(Boolean).join(" ")})),h("code",{textRaw:start||item.message}));node.logItem=item;return node;};
const updateCount=()=>{const omitted=diagOmitted(entries,payload);older.textContent=omitted==null?tr("diag.older_unknown"):tr("diag.older",null,{count:omitted});count.textContent=`${filtered.length} / ${quantity(entries.length,"entry","entries")}`;};
const draw=()=>{filtered=entries.filter(matches);updateCount();replace(list,...filtered.map(logNode));list.scrollTop=list.scrollHeight;scroll();};
const append=incoming=>{if(!incoming.length)return;const box=list.getBoundingClientRect(),atBottom=list.scrollHeight-list.scrollTop-list.clientHeight<=24;let anchor=null,offset=0;if(!atBottom){anchor=[...list.children].find(node=>node.getBoundingClientRect().bottom>box.top)||null;if(anchor)offset=anchor.getBoundingClientRect().top-box.top;}
const dropped=appendLogEntries(entries,incoming,LOG_RING_LIMIT);if(dropped){const ring=new Set(entries);while(list.firstChild&&!ring.has(list.firstChild.logItem))list.firstChild.remove();}
const kept=incoming.slice(incoming.length-Math.min(incoming.length,entries.length)).filter(matches);if(kept.length){const fragment=document.createDocumentFragment();kept.forEach(item=>fragment.append(logNode(item)));list.append(fragment);}
filtered=entries.filter(matches);updateCount();
if(atBottom)list.scrollTop=list.scrollHeight;else if(anchor){if(!anchor.isConnected){anchor=list.firstElementChild;offset=0;}if(anchor)list.scrollTop+=anchor.getBoundingClientRect().top-box.top-offset;}};
const failure=ui.callout("warn",tr("diag.log_failed"),{signal,action:{label:tr("diag.log_retry"),onActivate:()=>refresh(true)}}),failureRegion=h("div",{role:"status"},failure);failure.hidden=true;
const stopRun=()=>{if(run){run.abort();run=null;}},startRun=()=>{if(!run)run=new AbortController();return run;};
const refresh=async(manual=false)=>{if(signal.aborted)return;if(logBusy){if(manual)again=true;return;}const owner=manual?signal:(run&&run.signal);if(!owner)return;logBusy=true;try{const next=await api.json("/api/log?limit=200&cursor="+encodeURIComponent(cursor),{signal:owner});if(owner.aborted||signal.aborted||!manual&&diagGateNow()!=="idle")return;if(next.generation!==payload.generation){entries=[];appendLogEntries(entries,next.entries||[],LOG_RING_LIMIT);payload=next;cursor=next.cursor;draw();}else{payload=next;cursor=next.cursor;append(next.entries||[]);}if(manual){const snapshot=await api.json("/status",{signal});if(signal.aborted)return;status=snapshot;ctx.status=snapshot;ctx.readAt=Date.now();ctx.repaint();paintChips();}failure.hidden=true;setConnection("Log updated","ok");}catch(error){if(owner.aborted||signal.aborted)return;failure.hidden=false;setConnection("Log update failed","error");}finally{logBusy=false;if(again){again=false;refresh(true);}}};
const chips=h("div",{class:"filter-chips"});const chipModels=[["","All","total"],["ERROR","Error","error"],["WARN","Warn","warn"],["INFO","Info"],["DEBUG","Debug"]];chipModels.forEach(([value,label])=>chips.append(ui.button("secondary",{label:localText(label),signal,onActivate:event=>{level=value;chips.querySelectorAll("button").forEach(button=>button.setAttribute("aria-pressed",String(button===event.currentTarget)));draw();}})));function paintChips(){[...chips.children].forEach((node,index)=>{const [value,label,key]=chipModels[index],n=key&&(status||{}).log_counts?.[key];const text=localText(label)+(key?" "+(Number.isSafeInteger(n)&&n>=0?n:"—"):"");node.update({label:text,...(value==="ERROR"||value==="WARN"?{content:h("span",{},h("span",{"aria-hidden":"true"},ui.stateMark(value==="ERROR"?"fail":"warn")),h("span",{textRaw:text}))}:{})});node.setAttribute("aria-pressed",String(value===level));});}paintChips();
const search=h("input",{class:"search-input",type:"search",placeholder:localText("Search log — e.g. WIFI"),"aria-label":localText("Search log"),oninput:event=>{query=event.currentTarget.value;draw();}});
const share=async()=>{if(signal.aborted)return;const source=filtered.map(item=>`[${logTime(item,1)}] ${item.level||""} ${item.source||""} ${item.message}`).join("\n");await diagFile(new File([source],"rtk-log-filtered.txt",{type:"text/plain"}),signal,true);};
const liveSub=()=>{const gate=diagGateNow();return!live?null:gate!=="idle"?diagPauseText(gate):tr("diag.live_sub");},paintSub=()=>{if(signal.aborted||document.hidden)return;const sub=liveSub();if(liveSwitch.kitModel().sub!==sub)liveSwitch.update({sub});};
const liveSwitch=ui.switchRow({label:tr("diag.live"),sub:liveSub(),checked:true,signal,onChange:checked=>{live=checked;if(!live)stopRun();paintSub();scroll();}});
replace(host,h("div",{class:"log-layout"},h("div",{class:"log-tools"},chips,search),h("div",{class:"log-head"},count,liveSwitch),failureRegion,list,h("footer",{class:"log-actions"},scrollState,older,ui.button("secondary",{label:localText("Load now"),signal,onActivate:()=>refresh(true)}),ui.button("secondary",{label:diagCanShare(new File([],"rtk-log-filtered.txt",{type:"text/plain"}))?localText("Share filtered"):tr("diag.download_filtered"),signal,onActivate:share}))));draw();
diagGateWatch(signal,gate=>{if(gate!=="idle")stopRun();paintSub();});const timer=setInterval(()=>{if(!live||document.hidden||diagGateNow()!=="idle"){stopRun();paintSub();return;}startRun();refresh();},LOG_POLL_MS);signal.addEventListener("abort",()=>{clearInterval(timer);stopRun();failure.hidden=true;failureRegion.remove();},{once:true});setConnection("Log updated","ok");
}
const DIAG_SUPPORT_TIMEOUT_MS=20000,DIAG_FIELD_TIMEOUT_MS=900000,DIAG_FIELD_POLL_MS=3000;
function diagTab(route){const focus=((route||{}).params||{}).focus;return focus==="rtcm"?"rtcm":focus==="field"||focus==="console"?"field":"log";}
function diagLiveGate(live,view){if(measurementRequestActive)return"recording";if(!live||!view||view.never||view.link!=="live")return"unknown";return live.active_line&&live.active_line.state==="recording"||live.measurement_progress&&live.measurement_progress.active?"recording":"idle";}
function diagGateNow(){return diagLiveGate(store.state.live,liveView(livePollIntervalMs(currentRoute().path)));}
function diagPauseText(gate){return gate==="recording"?tr("diag.live_paused"):tr("diag.live_unknown");}
async function diagPost(path,body,signal){return api.post(path,body,{signal});}
function diagCanShare(file){return Boolean(isSecureContext&&navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}));}
async function diagFile(file,signal,share=false){if(signal.aborted)return false;const sharing=share&&diagCanShare(file);if(!await ui.confirm({title:localText(sharing?"Share filtered":"Download"),consequences:[file.name+" · "+file.size+" B"],confirmLabel:localText(sharing?"Share filtered":"Download"),signal}).result||signal.aborted)return false;try{if(sharing)await navigator.share({files:[file]});else{const url=URL.createObjectURL(file),link=h("a",{href:url,download:file.name});document.body.append(link);link.click();link.remove();const timer=setTimeout(()=>{URL.revokeObjectURL(url);signal.removeEventListener("abort",release);},1000);function release(){clearTimeout(timer);URL.revokeObjectURL(url);}signal.addEventListener("abort",release,{once:true});}return true;}catch(error){if(error.name!=="AbortError"&&!signal.aborted)throw error;return false;}}
async function diagDownload(kind,signal){const field=kind==="field",[path,name,type]=field?["/api/field-diagnostics/export","field-diagnostics.ndjson","application/x-ndjson"]:["/api/diagnostics?download=1","esp-rtk-diagnostics.json","application/json"],response=await api.request(path,{signal,userAction:true,timeout:field?DIAG_FIELD_TIMEOUT_MS:DIAG_SUPPORT_TIMEOUT_MS}),blob=await response.blob();if(signal.aborted)return null;if(type==="application/json")JSON.parse(await blob.text());if(signal.aborted)return null;if(blob.type.split(";")[0]!==type)throw new Error(tr("diag.invalid_file"));return new File([blob],name,{type});}
function diagTransferCause(error){return error.name==="AbortError"?tr("diag.transfer_cancelled"):error.name==="TimeoutError"?tr("diag.transfer_timeout"):error.status===409||error.status===503?tr("diag.transfer_device_busy"):error.message||String(error);}
function diagTransfer(kind,signal,title,lock){
let run=null;const state=h("b",{"data-part":"state"}),cause=h("span",{"data-part":"cause"}),retry=ui.button("secondary",{label:tr("diag.log_retry"),signal,onActivate:()=>start()}),cancel=ui.button("text",{label:localText("Cancel"),signal,onActivate:()=>{if(run)run.abort();}}),node=h("div",{class:"diag-transfer",role:"status","data-state-form":""},state,cause,retry,cancel),views=new Set();
const paint=(mode,text)=>{node.hidden=mode==="idle";retry.hidden=mode!=="fail";cancel.hidden=mode!=="busy";state.textContent=mode==="fail"?tr("diag.transfer_failed",null,{name:title}):title;cause.textContent=text||"";views.forEach(fn=>fn());};paint("idle");
async function start(){if(run||signal.aborted||lock&&!lock.begin())return;const controller=run=new AbortController(),stop=()=>controller.abort(),began=performance.now(),tick=()=>paint("busy",tr("diag.transfer_running",null,{seconds:Math.floor((performance.now()-began)/1000)})),timer=setInterval(tick,1000);signal.addEventListener("abort",stop,{once:true});tick();
try{const file=await diagDownload(kind,controller.signal);clearInterval(timer);if(!file||run!==controller||controller.signal.aborted)return;paint("idle");await diagFile(file,controller.signal);}catch(error){if(run===controller&&!signal.aborted)paint("fail",diagTransferCause(error));}finally{clearInterval(timer);signal.removeEventListener("abort",stop);if(run===controller){run=null;if(lock)lock.end();views.forEach(fn=>fn());}}}
return{node,start,busy:()=>Boolean(run),view:fn=>views.add(fn)};
}
function diagRecorder(){
let status={},known="unknown",write=null,epoch=0,inflight=false,queued=null,page=null;
const views=new Set(),live=owner=>page&&!page.aborted&&!(owner&&owner.aborted),paint=()=>views.forEach(fn=>fn());
function drop(){const job=queued;queued=null;if(job)job.waiters.forEach(fn=>fn());}
function pump(){if(inflight||!queued||write)return;const job=queued,mine=epoch;queued=null;if(!live(job.owner))return job.waiters.forEach(fn=>fn());inflight=true;api.json("/api/field-diagnostics",{signal:job.owner}).then(next=>{if(mine===epoch&&!write&&live(job.owner)&&(!job.auto||diagGateNow()==="idle")){status=next;known="current";paint();}},()=>{}).finally(()=>{inflight=false;job.waiters.forEach(fn=>fn());pump();});}
function read(owner,auto){return new Promise(resolve=>{if(!live(owner))return resolve();if(queued){if(!auto||queued.auto)queued.owner=owner;queued.auto=queued.auto&&auto;queued.waiters.push(resolve);}else queued={owner,auto,waiters:[resolve]};pump();});}
function join(signal){
let held=null;const from=++epoch,mine=()=>page===signal&&!signal.aborted;page=signal;known="unknown";drop();
signal.addEventListener("abort",()=>{if(held&&write===held)write=null;held=null;if(page===signal)drop();paint();pump();},{once:true});
const handle={get status(){return status;},get known(){return known;},get busy(){return write&&write.action;},get reading(){return inflight||!!queued;},
view(fn,owner){const run=()=>{if(mine()&&!owner.aborted)fn();};views.add(run);owner.addEventListener("abort",()=>views.delete(run),{once:true});run();},
offer(next){if(next&&mine()&&from===epoch&&!write){status=next;known="current";paint();}},
read(owner,auto=false){return mine()?read(owner||signal,auto):Promise.resolve();},
may(action){return mine()&&!write&&known==="current"&&(action==="start"?!status.enabled:action==="delete"?!status.enabled&&status.segments>0:Boolean(status.enabled));},
async write(action,label){if(!handle.may(action))return;const dropped=status.dropped_events||0;write={action};epoch++;drop();paint();let next,error;
try{next=await diagPost("/api/field-diagnostics",action==="mark"?{action,label}:{action},signal);}catch(failure){error=failure;}
const sent=!error||error.notEmitted!==true;write=null;if(!error){epoch++;status=next;known="current";}else if(sent){epoch++;known="unknown";}
if(!signal.aborted){if(error){if(sent)showError(error);}else if(action==="mark"&&!next.error){if((next.dropped_events||0)!==dropped)showWarning(tr("diag.marker_unconfirmed")+" · "+localText("Dropped entries")+": "+next.dropped_events);else showSuccess("Field marker saved");}else if(action==="delete")showSuccess(tr("ui.field_delete_done",null,{size:fmt((next.freed_bytes||0)/1048576,2)}));}
if(error&&sent&&live())read(page,false);paint();pump();},
lock:{begin(){if(!mine()||write||known!=="current"||status.enabled||diagGateNow()!=="idle")return false;write=held={action:"export"};paint();return true;},end(){if(held&&write===held){write=null;paint();pump();}held=null;}}};
return handle;
}
return{join};
}
const diagRecorderSession=diagRecorder();
function diagGateWatch(signal,fn){let last=diagGateNow();const check=()=>{const gate=diagGateNow();if(gate!==last){last=gate;fn(gate);}},timer=setInterval(check,1000);bindLive(signal,check);signal.addEventListener("abort",()=>clearInterval(timer),{once:true});}
function diagMetrics(status,readAt){const system=status.system||{},board=status.board||{},stats=status.stats||{},fix=status.fix||{},rtcm=status.rtcm||{},healthy=!system.safe_mode&&!stats.task_restarts&&!stats.queue_overflows,totalRam=(board.ram_free_bytes==null||board.ram_alloc_bytes==null)?null:board.ram_free_bytes+board.ram_alloc_bytes;return[...[["System",healthy?"Ready":"Attention",system.safe_mode?"Safe mode":capacityText("{count} task restarts",{count:stats.task_restarts||0})],["GNSS",fix.fix_status_text||"NO FIX",quantity(fix.sats||0,"satellite","satellites")],[tr("diag.link_age"),deviceState(/^(disabled|waiting_wifi|connecting|streaming|backoff|auth_error|mount_error)$/.test(stats.ntrip_state)?stats.ntrip_state:null),(()=>{const age=rtcm.epoch_age_sec!=null?rtcm.epoch_age_sec:rtcm.last_msg_age_sec;return age==null?"—":`${fmt(age,1)} s${rtcm.stale?` · ${localText("stale")}`:""}`;})()],["Memory",`${fmt((board.ram_free_bytes||0)/1048576,1)} MB`,totalRam==null?localText("free RAM"):`${localText("of")} ${fmt(totalRam/1048576,1)} MB`]].map(item=>h("article",{class:"metric device-metric"},h("span",{text:item[0]}),h("b",{text:item[1]}),h("small",{text:item[2]}))),h("p",{class:"muted diag-snapshot",textRaw:tr("diag.snapshot_at",null,{time:RtkI18n.formatTime(new Date(readAt))})})];}
function diagFacts(status){const system=status.system||{},board=status.board||{},stats=status.stats||{},row=(label,value,format=value=>value)=>value==null?[]:dataRow(label,format(value));const node=ui.disclosure({title:tr("diag.expert"),content:[dataRow(tr("diag.loads"),stats.ntrip_config_loads),dataRow("Firmware",system.version),dataRow("Uptime",duration(system.uptime_sec)),dataRow("Start",system.reset_cause||"—"),dataRow("Network mode",stats.net_mode),row("CPU clock",board.cpu_hz,value=>`${fmt(value/1000000,0)} MHz`),row("Flash",board.flash_bytes,value=>`${fmt(value/1048576,1)} MB`),row("IDF heap free",board.idf_heap_free_bytes,value=>`${fmt(value/1048576,1)} MB`),row("IDF largest block",board.idf_heap_largest_block_bytes,value=>`${fmt(value/1024,0)} KB`),row("Chip temperature",board.mcu_temp_c,value=>`${fmt(value,1)} °C`),row("Wi-Fi channel",board.wifi_channel),row("Wi-Fi transmit power",board.wifi_txpower_dbm,value=>`${fmt(value,1)} dBm`),row("Hotspot clients",board.ap_clients),dataRow("Wi-Fi reconnects",stats.wifi_reconnects||0),dataRow("NTRIP retries",stats.ntrip_retries||0),dataRow("Queue overflows",stats.queue_overflows||0),dataRow("HTTP errors",stats.http_errors||0),dataRow("Task restarts",stats.task_restarts||0),dataRow("Failed boots",system.boot_count||0),...((status.recent_errors||[]).length?[notice((status.recent_errors||[]).slice(-3).map(item=>`${item.source||"SYS"}: ${item.error||item}`).join(" · "),"warn")]:[])]});node.classList.add("diagnostic-facts");return node;}
function diagSource(signal,cached){
let busy=false;const output=h("div",{class:"diag-source-result",role:"status"}),selector=ui.field({label:tr("shell.ntrip"),options:[{value:"primary",label:localText("Primary caster")},{value:"fallback",label:tr("diag.fallback")}],value:"primary",signal}),button=ui.button("secondary",{label:tr("diag.lookup"),signal,onActivate:async()=>{if(busy)return;busy=true;selector.update({disabled:true,reason:tr("kit.state.busy")});try{const result=await diagPost("/api/ntrip/sourcetable",{endpoint:selector.input.value},signal);if(!signal.aborted)paint(result);}catch(error){if(!signal.aborted)paint({state:"unknown",error:error.status===403?"forbidden":error.code||"lookup_failed",endpoint:selector.input.value});}finally{busy=false;if(!signal.aborted)selector.update({disabled:false});}}});
function paint(result){replace(output);if(!result)return;const valid=result.source==="ntrip_str.misc"&&result.frame===null&&["primary","fallback"].includes(result.endpoint),note=valid&&!result.redacted&&result.state==="available"&&typeof result.note==="string"?result.note:null;output.append(h("p",{textRaw:valid?tr("diag.source_snapshot",null,{endpoint:result.endpoint,snapshot:tr("diag.snapshot"),age:!Number.isFinite(result.age_sec)||result.age_sec<0?"—":fmt(result.age_sec,0)+" s"}):tr("ui.why_state_unknown")}),h("p",{textRaw:note||tr("diag.no_note")}));if(result.redacted||result.truncated)output.append(h("p",{textRaw:tr("diag.note_limits")}));if(result.error)output.append(h("p",{textRaw:tr("diag.lookup_failed")+" ("+(["forbidden","sourcetable_busy","endpoint_unavailable","configuration_changed","timeout","table_limit","header_limit","record_limit","incomplete_response","invalid_response","provider_refused","invalid_framing","invalid_content","invalid_chunk","incomplete_table","invalid_text","invalid_record","ambiguous_mount","lookup_failed"].includes(result.error)?result.error:"unknown")+")"}));}
paint(cached);return[ui.callout("info",tr("diag.unverified"),{signal}),selector,button,output];
}
const RTCM_NAMES={1005:"Station coordinates",1006:"Station coordinates and height",1008:"Antenna description",1013:"System parameters",1033:"Receiver description",1230:"GLONASS code bias"},RTCM_CONSTELLATIONS={107:"GPS",108:"GLONASS",109:"Galileo",110:"SBAS",111:"QZSS",112:"BeiDou"},RTCM_ROWS_MAX=32;
function rtcmRows(messages,families){const rows=Object.entries(messages||{}).map(([type,count])=>({type:Number(type),count:Number(count)||0})).filter(row=>Number.isInteger(row.type)),seen=new Set(rows.map(row=>row.type));for(const family of new Set((families||[]).map(value=>Number(String(value).replace("MSM",""))).filter(value=>value>=1&&value<=7)))for(const group of [107,108,109,112]){const type=group*10+family;if(!seen.has(type)){seen.add(type);rows.push({type,count:0,absent:true});}}return rows.sort((a,b)=>a.type-b.type);}
function rtcmNtripState(status,live){const next=live?.network?.ntrip_state,step=live?.system?.uptime_sec-status.system?.uptime_sec;return liveView(livePollIntervalMs(currentRoute().path)).link==="live"&&(step>0||step===0&&next==="disabled")&&next||status.stats?.ntrip_state;}
function rtcmState(rtcm,ntripState){const age=rtcm.arrival_age_sec!=null?rtcm.arrival_age_sec:rtcm.last_msg_age_sec,off=ntripState==="disabled"||ntripState==="off",stale=!off&&Boolean(rtcm.stale),flow=!off&&!stale&&Number.isFinite(age)&&age>=0&&age<=RTCM_ARRIVAL_LIVE_SEC;return{state:flow?"ok":off?"off":stale?"stale":"na",text:off?localText("Disabled"):stale?tr("ui.corrections_stale",null,{seconds:fmt(rtcm.epoch_age_sec,1)}):flow?tr("diag.flow"):age==null?(ntripState?tr("diag.no_data"):tr("ui.why_state_unknown")):localText("Stream interrupted"),age,flow};}
async function diagRtcmPane(host,signal,ctx){
replace(host,diagLoading());const rtcm=await api.json("/rtcm",{signal});if(signal.aborted)return;
const stats=ctx.status.stats||{},view=rtcmState(rtcm,rtcmNtripState(ctx.status,store.state.live)),families=rtcm.msm||[],rows=rtcmRows(rtcm.messages,families),shown=rows.slice(0,RTCM_ROWS_MAX),total=rows.reduce((sum,row)=>sum+row.count,0),documented=families.some(value=>["MSM4","MSM5","MSM7"].includes(value)),frame=rows.some(row=>[1300,1301,1302].includes(row.type)&&row.count>0);
const line=h("p",{class:"diag-rtcm-state",role:"status"},ui.stateMark(view.state),h("b",{textRaw:view.text}),h("span",{textRaw:[view.age!=null?tr("diag.last_message",null,{seconds:fmt(view.age,1)}):null,families.join("/")||null].filter(Boolean).join(" · ")}),h("small",{textRaw:tr("diag.snapshot_at",null,{time:RtkI18n.formatTime(new Date())})}));
const figures=h("div",{class:"diag-rtcm-figures"},ui.metric(tr("ui.arrival_age"),rtcm.arrival_age_sec==null?"—":`${fmt(rtcm.arrival_age_sec,1)} s`),ui.metric(tr("ui.epoch_age"),rtcm.epoch_age_sec==null?"—":`${fmt(rtcm.epoch_age_sec,1)} s`,{note:rtcm.epoch_source||null}),ui.metric(tr("diag.messages_total"),fmt(total,0)),ui.metric(localText("Received"),rtcm.bytes_total==null?"—":`${fmt(rtcm.bytes_total/1048576,1)} MB`,{note:`${localText("GGA sent")}: ${stats.ntrip_gga_sent||0}`}));
const table=h("div",{class:"diag-rtcm-scroll",tabindex:"0",role:"region","aria-labelledby":host.getAttribute("aria-labelledby")},h("table",{class:"diag-rtcm-table"},h("thead",{},h("tr",{},...[tr("diag.type"),tr("diag.content"),tr("diag.share"),tr("diag.count")].map(text=>h("th",{scope:"col",textRaw:text})))),h("tbody",{},...shown.map(row=>{const family=row.type>=1071&&row.type<=1127?`MSM${row.type%10}`:"",meaning=RTCM_NAMES[row.type]||(family?`${RTCM_CONSTELLATIONS[Math.floor(row.type/10)]||localText("Satellite")} ${localText("observations")}`:localText("RTCM message"));return h("tr",{class:row.absent?"diag-rtcm-absent":null},h("th",{scope:"row",textRaw:String(row.type)}),h("td",{text:[family,meaning].filter(Boolean).join(" · ")}),h("td",{},h("progress",{max:Math.max(total,1),value:row.count,"aria-label":tr("diag.share")})),h("td",{textRaw:row.absent?tr("diag.not_observed"):fmt(row.count,0)}));}))));
const hint=ui.disclosure({title:tr("diag.provider"),sub:frame?tr("diag.frame_present"):tr("diag.frame_missing"),content:[frame?[]:ui.listRow({title:tr("diag.open_frame"),href:"/#measure/setup/frame",signal}),...diagSource(signal,rtcm.sourcetable)],signal});
const details=ui.disclosure({title:localText("Technical stream details"),content:[dataRow(tr("diag.configured_host"),rtcm.host),dataRow(tr("diag.configured_mount"),rtcm.mount),dataRow("Reference station",(ctx.status.fix||{}).station_id),dataRow("Last NTRIP error",stats.last_ntrip_error&&stats.last_ntrip_error!=="N/A"?stats.last_ntrip_error:null),dataRow("NTRIP",`${fmt((stats.ntrip_bytes||0)/1024,0)} KB`)],signal});
replace(host,line,figures,table,rows.length>shown.length?h("p",{class:"muted",textRaw:tr("diag.more_types",null,{count:fmt(rows.length-shown.length,0)})}):[],families.length?h("p",{class:"muted",text:documented?"The received MSM family is documented for the Quectel LC29H.":"The received family differs from the documented MSM4/MSM5/MSM7 families. Corrections may still work; verify RTK FIXED stability."}):[],hint,details);setConnection(view.flow?"Corrections live":view.state==="stale"?"Corrections stale":"Corrections interrupted",view.flow?"ok":"error");
}
function diagLoading(){return h("p",{class:"muted diag-loading",role:"status",textRaw:tr("diag.loading")});}
function diagConsole(signal,open){
let mounted=false,busy=false;const body=h("div",{class:"diag-console"}),node=ui.disclosure({title:tr("diag.console"),sub:"$PQTM/$PAIR",open,content:body,signal,onToggle:value=>{if(value)mount();}});
async function mount(){if(mounted||signal.aborted)return;mounted=true;replace(body,diagLoading());let responses;try{responses=await api.text("/gnss",{signal});}catch(error){mounted=false;if(!signal.aborted)replace(body,notice(localText(error.message),"warn"));return;}if(signal.aborted)return;const output=h("pre",{class:"module-console",textRaw:responses}),command=ui.field({label:localText("GNSS command"),value:"$PQTMVERNO*58",signal}),result=h("p",{class:"muted",role:"status"});
const send=ui.button("secondary",{label:localText("Send"),signal,onActivate:async()=>{if(busy)return;busy=true;command.update({disabled:true,reason:tr("kit.state.busy")});try{const answer=await(await api.write("/gnss","POST",command.input.value,"text/plain",15000,signal)).text();if(signal.aborted)return;result.textContent=answer;await new Promise(resolve=>{const timer=setTimeout(done,1200);function done(){clearTimeout(timer);signal.removeEventListener("abort",done);resolve();}signal.addEventListener("abort",done,{once:true});if(signal.aborted)done();});if(signal.aborted)return;const next=await api.text("/gnss",{signal});if(!signal.aborted)output.textContent=next;}catch(error){if(!signal.aborted)result.textContent=localText(error.message);}finally{busy=false;if(!signal.aborted)command.update({disabled:false});}}});
replace(body,h("p",{class:"muted",text:"Only valid $PQTM and $PAIR commands with a checksum are accepted. The field application continues running."}),command,send,result,output);}
if(open)mount();return node;
}
async function diagFieldPane(host,signal,ctx,flags){
const recorder=ctx.recorder,transfer=ctx.transfers.field;let run=null;const first=recorder.read(signal);if(!recorder.busy){replace(host,diagLoading());await first;if(signal.aborted)return;}
const state=h("p",{id:"field-diagnostics-state",role:"status"}),storage=h("p",{class:"muted"}),paused=h("p",{class:"muted diag-paused"}),full=h("p",{class:"notice warn",hidden:true,textRaw:tr("diag.nearly_full")}),
toggle=ui.button("primary",{label:localText("Start field diagnostics"),signal,onActivate:()=>{recorder.write(recorder.status.enabled?"stop":"start");}}),
marker=h("select",{"aria-label":localText("Field marker")},...["marker","stationary","walking","hotspot_off","hotspot_on","power_off"].map((value,index)=>h("option",{value,text:["Marker","Stationary","Walking","Hotspot off","Hotspot on","Power off"][index]}))),
mark=ui.button("secondary",{label:localText("Add marker"),signal,onActivate:()=>{recorder.write("mark",marker.value);}}),
remove=ui.button("danger",{label:tr("ui.field_delete"),signal,onActivate:()=>{deleteRecordings();}}),
reread=ui.button("secondary",{label:tr("diag.log_retry"),signal,onActivate:()=>{recorder.read(signal);}}),
download=ui.button("secondary",{label:localText("Download field log"),signal,onActivate:()=>{transfer.start();}}),
menu=h("div",{class:"inline-actions",id:"diag-field-menu",hidden:true},download,remove),
more=ui.button("secondary",{label:tr("diag.more"),content:[h("span",{"aria-hidden":"true",textRaw:"⋯"}),h("span",{class:"visually-hidden",textRaw:tr("diag.more")})],signal,onActivate:()=>{const open=menu.hidden;menu.hidden=!open;more.setAttribute("aria-expanded",String(open));}}),
card=ui.card({content:[state,storage,paused,reread,full,h("div",{class:"inline-actions"},toggle,more),menu,transfer.node,h("div",{class:"inline-actions"},marker,mark),
ui.disclosure({title:tr("diag.recorder_info"),content:[h("p",{class:"muted",text:"Records fix, accuracy, satellite signals and connection events on the receiver, including without Wi-Fi. Resumes after a restart until stopped."}),h("p",{class:"muted",text:"Oldest entries are overwritten when the bounded log fills. Pending entries can be lost on power interruption. Stop and download soon after the test."})],signal})]});card.classList.add("field-diagnostics-card");more.setAttribute("aria-expanded","false");more.setAttribute("aria-controls",menu.id);
const put=(node,value)=>{if(node.textContent!==value)node.textContent=value;},hide=(node,value)=>{if(node.hidden!==value)node.hidden=value;};
function show(){const status=recorder.status,unknown=recorder.known!=="current",busy=Boolean(recorder.busy)||unknown,gate=diagGateNow();
const kind="notice "+(unknown||status.error?"critical":status.enabled?"ok":"info");if(state.className!==kind)state.className=kind;
const recording=unknown?tr("diag.recorder_unknown"):localText(status.enabled?"Field diagnostics running":"Field diagnostics stopped");put(state,(status.error&&!unknown?localText("Field diagnostics: storage error")+" · ":"")+recording);hide(reread,!unknown||Boolean(recorder.busy));
const pause=gate==="idle"?"":diagPauseText(gate);put(paused,pause);hide(paused,!pause);hide(full,unknown||!!status.enabled||!(status.limit_bytes>0&&status.stored_bytes>=status.limit_bytes*0.9));
put(storage,`${fmt((status.stored_bytes||0)/1048576,2)} / ${fmt((status.limit_bytes||0)/1048576,0)} MB · ${status.samples_this_boot||0} ${localText("samples since restart")} · ${localText("Dropped entries")}: ${status.dropped_events||0}/${status.dropped_nmea||0}/${status.dropped_rtcm_bytes||0}`);
const reason=recorder.busy==="export"?tr("diag.export_running"):recorder.busy?tr("kit.state.busy"):recording;toggle.update({label:localText(status.enabled?"Stop field diagnostics":"Start field diagnostics"),disabled:!recorder.may(status.enabled?"stop":"start"),reason});
mark.update({disabled:!recorder.may("mark"),reason:busy?reason:tr("diag.marker_after_start")});const off=!recorder.may("mark");if(marker.disabled!==off)marker.disabled=off;if(off!==marker.hasAttribute("aria-describedby")){if(off)marker.setAttribute("aria-describedby",state.id);else marker.removeAttribute("aria-describedby");}
remove.update({disabled:!recorder.may("delete"),reason:!busy&&!status.segments?tr("diag.no_recordings"):reason});download.update({disabled:busy||!!status.enabled||gate!=="idle",reason:gate!=="idle"?diagPauseText(gate):reason});}
async function deleteRecordings(){const status=recorder.status;if(!recorder.may("delete"))return;const accepted=await ui.confirm({title:tr("ui.field_delete_title"),consequences:[tr("ui.field_delete_confirm",null,{size:fmt((status.stored_bytes||0)/1048576,2),count:status.segments})],confirmLabel:tr("ui.field_delete"),danger:true,signal,onCreate:(_,controls)=>queueMicrotask(()=>{if(controls.cancel.isConnected&&!signal.aborted)controls.cancel.focus();})}).result;if(!accepted||signal.aborted||!recorder.may("delete"))return;recorder.write("delete");}
const stopRun=()=>{if(run){run.abort();run=null;}};
replace(host,h("div",{class:"diag-recorder"},card,diagConsole(signal,flags.console)));recorder.view(show,signal);diagGateWatch(signal,gate=>{if(gate!=="idle")stopRun();show();});
const timer=setInterval(()=>{if(document.hidden||diagGateNow()!=="idle"){stopRun();return;}if(!run)run=new AbortController();if(!recorder.busy&&!recorder.reading)recorder.read(run.signal,true);},DIAG_FIELD_POLL_MS);signal.addEventListener("abort",()=>{clearInterval(timer);stopRun();},{once:true});
}
async function mountDiagnostics(route,page){
const signal=stakeoutInstance(page,()=>renderRoute());replace(main,skeleton("Loading diagnostics"));const recorder=diagRecorderSession.join(signal),status=await api.json("/status",{signal});if(signal.aborted)return;recorder.offer(status.field_diagnostics);
const panels={log:h("section",{class:"diag-panel"}),rtcm:h("section",{class:"diag-panel"}),field:h("section",{class:"diag-panel"})},mounts={log:diagLogPane,rtcm:diagRtcmPane,field:diagFieldPane},metrics=h("div",{class:"device-metrics diagnostics-summary"}),facts=h("div",{class:"diag-facts"}),ctx={status,readAt:Date.now(),page:signal,recorder,transfers:{support:diagTransfer("support",signal,tr("diag.support_title")),field:diagTransfer("field",signal,localText("Download field log"),recorder.lock)},repaint:()=>{replace(metrics,...diagMetrics(ctx.status,ctx.readAt));replace(facts,diagFacts(ctx.status));if(tabs)tabs.update({items:items()});}};let pane=null,tabs=null,consoleOnce=(route.params||{}).focus==="console";
const items=()=>{const r=recorder.status,counts=ctx.status.log_counts||{};return[{id:"log",label:localText("Log"),count:Number.isSafeInteger(counts.total)?String(counts.total):undefined,panel:panels.log},{id:"rtcm",label:"RTCM",panel:panels.rtcm},{id:"field",label:localText("Field diagnostics"),mark:recorder.known!=="current"?"na":r.error?"fail":r.enabled?"ok":"off",panel:panels.field}];};
tabs=ui.tabs({label:tr("ui.route_diagnostics"),items:items(),value:diagTab(route),signal,beforeChange:id=>shell.replaceRoute("device/diagnostics/"+id,page)!==null,onChange:id=>open(id)});recorder.view(()=>tabs.update({items:items()}),signal);
function open(id){if(signal.aborted||pane&&pane.id===id)return;if(pane)pane.controller.abort();const controller=new AbortController(),stop=()=>controller.abort(),host=panels[id];signal.addEventListener("abort",stop,{once:true});controller.signal.addEventListener("abort",()=>{signal.removeEventListener("abort",stop);if(!signal.aborted)replace(host);},{once:true});pane={id,controller};const flags=Object.freeze({console:id==="field"&&consoleOnce});if(id==="field")consoleOnce=false;mounts[id](host,controller.signal,ctx,flags).catch(error=>{if(controller.signal.aborted||!pane||pane.controller!==controller)return;replace(host,h("div",{class:"diag-failed","data-state-form":""},h("b",{"data-part":"state",textRaw:tr("diag.tab_failed")}),h("span",{"data-part":"cause",textRaw:error.message||String(error)}),ui.button("secondary",{label:tr("diag.log_retry"),signal:controller.signal,onActivate:()=>{if(pane&&pane.controller===controller){pane=null;open(id);}}})));});}
const support=ctx.transfers.support,row=ui.listRow({title:tr("diag.support_title"),sub:tr("diag.support"),onActivate:()=>support.start(),signal});support.view(()=>{const busy=support.busy();row.update({disabled:busy,reason:busy?tr("kit.state.busy"):null});});ctx.repaint();
replace(main,h("div",{class:"diag-layout"},metrics,tabs,panels.log,panels.rtcm,panels.field,h("footer",{class:"diag-footer"},row,support.node,facts)));open(diagTab(route));setConnection("Diagnostics updated","ok");
}
const CHANGELOG_LIMITS={input:65536,releases:64,sections:32,blocks:2000,chars:4000,title:200};
function changelogBlocks(source){
const text=String(source),L=CHANGELOG_LIMITS,releases=[],intro=[];let release=null,section=null,block=null,drop=false,count=0,truncated=text.length>L.input;
const cut=(value,size)=>{if(value.length>size)truncated=true;return value.slice(0,size);},
push=kind=>line=>{if(count>=L.blocks){truncated=true;block=null;return;}block={kind,text:cut(line,L.chars)};(section||release||{blocks:intro}).blocks.push(block);count++;},
item=push("item"),para=push("text");
for(const raw of text.slice(0,L.input).replace(/\r\n?/g,"\n").split("\n")){const line=raw.trimEnd();let match;
if((match=/^## V(\d+\.\d+\.\d+) – (\d{4}-\d{2}-\d{2})$/.exec(line))){if(releases.length>=L.releases){truncated=true;break;}releases.push(release={version:match[1],date:match[2],blocks:[],sections:[]});section=block=null;drop=false;continue;}
if(!release&&/^# /.test(line)){block=null;continue;}
if(release&&(match=/^### (.+)$/.exec(line))){block=null;drop=release.sections.length>=L.sections;if(drop){truncated=true;continue;}release.sections.push(section={title:cut(match[1],L.title),blocks:[]});continue;}
if(!line.trim()){block=null;continue;}
if(drop){truncated=true;continue;}
if((match=/^- (.*)$/.exec(line)))item(match[1]);
else if(block&&(block.kind==="text"||/^  \S/.test(line))){const room=L.chars-block.text.length-1,more=line.trim();if(room<more.length)truncated=true;if(room>0)block.text+=" "+more.slice(0,room);}
else para(line.trim());
}
if(!releases.length)throw new Error("public_changelog_invalid");
return {intro,releases,truncated};
}
function changelogInline(value){
const parts=[],pattern=/\x60([^\x60]+)\x60|\*\*([^*]+)\*\*|\[([^\]]+)\]\([^)]*\)/g,put=part=>parts.push(document.createTextNode(part));let at=0,match;
while((match=pattern.exec(value))){if(match.index>at)put(value.slice(at,match.index));if(match[3]!=null)put(match[3]);else parts.push(h(match[1]!=null?"code":"strong",{textRaw:match[1]??match[2]}));at=pattern.lastIndex;}
if(at<value.length)put(value.slice(at));return parts;
}
function changelogBlockNodes(blocks){const nodes=[];let list=null;for(const block of blocks)if(block.kind==="item"){if(!list)nodes.push(list=h("ul"));list.append(h("li",{},...changelogInline(block.text)));}else{list=null;nodes.push(h("p",{},...changelogInline(block.text)));}return nodes;}
function changelogRelease(release,open,signal){
const date=new Date(release.date+"T12:00:00Z");
return ui.disclosure({title:tr("changelog.published",null,{version:release.version,date:globalThis.RtkI18n?RtkI18n.formatDate(date):release.date}),open,signal,content:[...changelogBlockNodes(release.blocks),...release.sections.map(section=>ui.disclosure({title:section.title,sub:tr("changelog.points",null,{n:String(section.blocks.filter(block=>block.kind==="item").length)}),signal,content:changelogBlockNodes(section.blocks)}))]});
}
function changelogDisclosure(page){
const signal=page.signal,version=(page.status.system||{}).version||"",slot=h("div",{class:"changelog-notes"}),ended=()=>signal.aborted||!slot.isConnected;let loading=null;
const load=()=>ended()?null:loading||(loading=(async()=>{replace(slot,h("p",{role:"status",textRaw:tr("changelog.loading")}));
try{const parsed=changelogBlocks(await api.text("/changelog.txt?v="+encodeURIComponent(document.body.dataset.assetVersion||""),{signal}));if(ended())return;
replace(slot,...(parsed.truncated?[notice(tr("changelog.truncated"),"warn")]:[]),...(/-rc\d*\b/i.test(version)?[ui.callout("info",tr("changelog.candidate_short",null,{version}),{signal})]:[]),...parsed.releases.map((release,index)=>changelogRelease(release,index===0,signal)));}
catch(error){loading=null;if(ended())return;replace(slot,blockNotice("changelog-unavailable",tr("changelog.unavailable"),load));}})());
const node=ui.disclosure({title:tr("changelog.title"),content:slot,signal,onToggle:open=>{if(open)load();}});node.dataset.changelog="";node.reveal=()=>{node.update({open:true});load();};return node;
}

const liveBindings=new Set();
function bindLive(signal,fn){if(signal.aborted)return;liveBindings.add(fn);signal.addEventListener("abort",()=>liveBindings.delete(fn),{once:true});}
function renderLiveBindings(live){for(const fn of [...liveBindings])fn(live);}
function acceptLive(packet){const live=decodeLiveSnapshot(packet);connectionState={label:"Connected",state:"ok"};store.set({live});updateGlobalStatus(live);renderLiveBindings(live);}
function livePollStillCurrent(live,atStart){
const current=store.state.live;if(!current||current===atStart)return true;
const now=current.system||{},incoming=live.system||{};
if(now.boot_id&&incoming.boot_id!==now.boot_id)return false;
if(Number.isFinite(current.revision)&&Number.isFinite(live.revision)&&live.revision<current.revision)return false;
for(const key of ["uptime_sec"]){if(Number.isFinite(now[key])&&Number.isFinite(incoming[key])&&incoming[key]<now[key])return false;}
const fix=current.current_fix||{},next=live.current_fix||{};
if(Number.isFinite(fix.fix_seq)&&Number.isFinite(next.fix_seq)){if(next.fix_seq<fix.fix_seq)return false;if(next.fix_seq===fix.fix_seq&&Number.isFinite(fix.fix_rev)&&Number.isFinite(next.fix_rev)&&next.fix_rev<fix.fix_rev)return false;}
return true;
}
async function pollLive(force=false){if(restartHoldActive())return;if(document.hidden||navigator.onLine===false||pollBusy||measurementRequestActive&&!force)return;pollBusy=true;const serial=++requestSerial,signal=activeController&&activeController.signal,atStart=store.state.live,startedAt=performance.now();try{const live=await api.json("/api/ui/live",{timeout:5000,signal});if(serial!==requestSerial||signal&&signal.aborted||!livePollStillCurrent(live,atStart))return;acceptLive(agePreviousAccuracy(live,performance.now()-startedAt));}catch(error){if(serial===requestSerial&&error.name!=="AbortError"&&navigator.onLine)setConnection("Device unreachable","error");}finally{pollBusy=false;}}
function startPolling(){if(restartHoldActive())return;clearInterval(pollTimer);const route=currentRoute(),delay=route.view==="project"?0:livePollIntervalMs(route.path);if(!delay)liveSource.stop();else if(!liveSource.start())pollTimer=setInterval(()=>liveSource.reason()==="budget"?pollLive(true):pollLive(),delay);if(store.state.live)updateGlobalStatus(store.state.live);}
async function renderRoute(retry=0,beforeReplace=null){if(typeof fieldSetupBeforeRoute==="function"&&!await fieldSetupBeforeRoute())return;let nextController;if(beforeReplace){nextController=new AbortController();try{beforeReplace(activeController,nextController);}catch{/* Optional focus handoff cannot block route replacement. */}}if(activeController)activeController.abort();activeController=nextController||new AbortController();if(restartHoldActive()){restartWatchState.renderBlocked=true;store.set({route:currentRoute()});setHeader(currentRoute());replace(main,restartHoldPlaceholder());return;}const controller=activeController;let route=canonicalizeRoute();const fallback=viewFallback(route);if(fallback!==null){history.replaceState(history.state,"",location.pathname+location.search+"#"+fallback);route=currentRoute();}const mount=VIEW_MOUNTS[route.view],changed=!store.state.route||store.state.route.path!==route.path;store.set({route});setHeader(route);if(changed)scrollTo(0,0);startPolling();if(!store.state.live&&route.view!=="measure"&&route.view!=="project")pollLive(true);main.setAttribute("aria-busy","true");try{await mount(route,controller.signal);}catch(error){if(!controller.signal.aborted&&activeController===controller&&error.name!=="AbortError"){if(retry<2&&currentRoute().path===route.path){await new Promise(resolve=>setTimeout(resolve,750*(retry+1)));if(activeController!==controller||controller.signal.aborted)return;return renderRoute(retry+1);}replace(main,notice(error.message||String(error),"critical"),iconButton("Try again",()=>renderRoute(),"primary"));setConnection("Device unreachable","error");}}finally{if(activeController===controller){shell.finishRoute(route,controller.signal);main.setAttribute("aria-busy","false");}}}
const VIEW_MOUNTS={measure:(route,signal)=>mountField(route,signal),projects:(route,signal)=>mountProjects(route,signal),project:(route,signal)=>mountProjects(route,signal),archive:(route,signal)=>mountArchive(route,signal),"field-setup":(route,signal)=>mountFieldSetup(route,signal),device:(route,signal)=>mountDevice(route,signal),diagnostics:(route,signal)=>mountDiagnostics(route,signal)};

Object.assign(VIEW_MOUNTS,{"connections-edit":(route,signal)=>mountConfiguration(signal)});
const LIVE_STREAM_URL="/api/events",LIVE_STREAM_WATCHDOG_MS=22000,LIVE_STREAM_ERROR_WINDOW_MS=10000,LIVE_STREAM_RETRY_MS=30000,LIVE_STREAM_YIELD_MS=300000;
function createFixSource(options){
let source=null,generation=0,state="off",retryAt=0,errors=[],watchdog=0,retryTimer=0,fallbackReason=null;
const close=()=>{if(source)source.close();source=null;++generation;clearTimeout(watchdog);};
const stop=()=>{close();state="off";};
const fallback=(wait,reason="error")=>{close();state="poll";fallbackReason=reason;retryAt=performance.now()+wait;clearTimeout(retryTimer);retryTimer=setTimeout(()=>{retryAt=0;if(options.wanted())options.restart();},wait);options.restart();const poll=options.poll||pollLive;if(reason==="budget")poll(true);else poll();};
const arm=()=>{clearTimeout(watchdog);watchdog=setTimeout(()=>fallback(LIVE_STREAM_RETRY_MS),LIVE_STREAM_WATCHDOG_MS);};
const connect=()=>{
const Source=options.EventSource||globalThis.EventSource;if(!Source)return false;
let instance;try{instance=new Source(options.url);}catch(_){return false;}
const own=++generation,on=(name,fn)=>instance.addEventListener(name,event=>{if(own!==generation)return;if(restartHoldActive())return stop();fn(event);});
source=instance;state="stream";errors=[];fallbackReason=null;arm();
on("live",event=>{arm();let live;try{live=decodeLiveSnapshot(JSON.parse(event.data));}catch(_){return fallback(LIVE_STREAM_RETRY_MS,"format");}++requestSerial;options.accept(live);});
on("heartbeat",arm);
on("bye",event=>{let reason=null;try{reason=JSON.parse(event.data).reason;}catch(_){}fallback(reason==="budget"||reason==="evicted"||reason==="disabled"?LIVE_STREAM_YIELD_MS:LIVE_STREAM_RETRY_MS,reason);});
on("error",()=>{if(instance.readyState===2)return fallback(LIVE_STREAM_RETRY_MS);const now=performance.now();errors=errors.filter(at=>now-at<LIVE_STREAM_ERROR_WINDOW_MS);errors.push(now);if(errors.length>=2)fallback(LIVE_STREAM_RETRY_MS);});
return true;
};
return{start(){if(source)return true;if(options.url===null||!options.wanted()||retryAt&&performance.now()<retryAt||!connect()){state="poll";return false;}return true;},stop,renew(){if(state!=="stream")return;close();if(!connect())fallback(LIVE_STREAM_RETRY_MS);},mode:()=>state,reason:()=>fallbackReason};
}
const liveSource=createFixSource({url:LIVE_STREAM_URL,restart:()=>startPolling(),accept:live=>{if(!measurementRequestActive)acceptLive(live);},wanted:()=>!document.hidden&&navigator.onLine!==false});
function invalidateLive(){++requestSerial;liveSource.renew();}
function stakeoutOffsets(roverLat,roverLon,lat,lon){const phi=(roverLat+lat)/2e8*(Math.PI/180),m=111132.954-559.822*Math.cos(2*phi)+1.175*Math.cos(4*phi),p=111412.84*Math.cos(phi)-93.5*Math.cos(3*phi)+.118*Math.cos(5*phi);let dlon=lon-roverLon;if(dlon>18e9)dlon-=36e9;else if(dlon<-18e9)dlon+=36e9;return [(lat-roverLat)*m/1e8,dlon*p/1e8];}
function stakeoutDistance(roverLat,roverLon,lat,lon){const offset=stakeoutOffsets(roverLat,roverLon,lat,lon);return Math.sqrt(offset[0]*offset[0]+offset[1]*offset[1]);}
const STAKEOUT_FINE_ENTER_M=5,STAKEOUT_FINE_LEAVE_M=6,STAKEOUT_FINE_SPAN_M=3;
function stakeoutViewMode(previous,distM){return Number.isFinite(distM)&&(previous==="fine"?distM<=STAKEOUT_FINE_LEAVE_M:distM<STAKEOUT_FINE_ENTER_M)?"fine":"search";}
function stakeoutFineOffset(dn,de,body){
const x=-(body?body.right:de),y=body?body.forward:dn,edge=Math.max(Math.abs(x),Math.abs(y));
if(edge<=STAKEOUT_FINE_SPAN_M)return {x,y,direction:null};
const factor=STAKEOUT_FINE_SPAN_M/edge;
return {x:x*factor,y:y*factor,direction:Math.atan2(x,-y)*180/Math.PI};
}
function stakeoutWorldTransform(state,followPoint){const z=state.zoom||1;if(followPoint)return {x:350-z*followPoint[0],y:350-z*followPoint[1],z};return {x:(state.panX||0)+350*(1-z),y:(state.panY||0)+350*(1-z),z};}
const STAKEOUT_MARK_SHAPES={open:"ring",confirmed:"disc",skipped:"diamond",unknown:"dashed-ring"};
function stakeoutMapMarks(set,statusOf,currentTid){return ((set&&set.targets)||[]).map(target=>{const status=stakeoutNormalStatus(statusOf(target.tid));return {tid:target.tid,status,shape:STAKEOUT_MARK_SHAPES[status],current:target.tid===currentTid,label:target.name+": "+stakeoutStatusMark(status).text};});}
function stakeoutSvgNode(name,attributes){const element=document.createElementNS("http://www.w3.org/2000/svg",name);Object.keys(attributes).forEach(key=>element.setAttribute(key,attributes[key]));return element;}
function stakeoutFineGrid(){
const node=stakeoutSvgNode,svg=node("svg",{class:"stakeout-fine",viewBox:"-3.42 -3.42 6.84 6.84",role:"img","aria-label":tr("stakeout.guide.fine_grid")});
const target=node("circle",{class:"fine-tolerance"}),rover=node("circle",{class:"fine-rover",r:".15"}),edge=node("path",{class:"fine-edge",d:"M0 -.33L-.12 -.18H.12Z"});
const grid="M-3 -3v6M-3 -3h6M-2 -3v6M-3 -2h6M-1 -3v6M-3 -1h6M1 -3v6M-3 1h6M2 -3v6M-3 2h6M3 -3v6M-3 3h6";
svg.append(node("path",{class:"fine-grid",d:grid}),node("path",{class:"fine-axis",d:"M0 -3v6M-3 0h6"}),target,rover,edge);
svg.update=({dn_m,de_m},tolerance,body)=>{
const offset=Number.isFinite(dn_m)&&Number.isFinite(de_m)?stakeoutFineOffset(dn_m,de_m,body):null;
target.setAttribute("r",String(Math.min(3,Math.max(.06,tolerance||.06))));
rover.toggleAttribute("hidden",!offset);
edge.toggleAttribute("hidden",offset?.direction==null);
if(!offset)return;
const {x,y,direction}=offset,position=`translate(${x} ${y})`;
rover.setAttribute("transform",position);
if(direction!==null)edge.setAttribute("transform",position+" rotate("+direction+")");
};
return svg;
}
function stakeoutMarkShape(shape){return shape==="diamond"?stakeoutSvgNode("path",{class:"stakeout-shape",d:"M0 -8 L8 0 L0 8 L-8 0 Z"}):stakeoutSvgNode("circle",{class:"stakeout-shape",r:"7"});}
function stakeoutMapLayers(set,statusOf,currentTid){return (world,project)=>{((set&&set.parts)||[]).filter(part=>part.kind==="line"&&part.coords_e8&&part.coords_e8.length>=2).forEach(part=>{const group=stakeoutSvgNode("g",{class:"stakeout-part","data-part-id":part.part_id});group.append(stakeoutSvgNode("polyline",{points:part.coords_e8.map(c=>project(c).join(",")).join(" ")}));world.append(group);});const byTid=new Map(((set&&set.targets)||[]).map(target=>[target.tid,target]));stakeoutMapMarks(set,statusOf,currentTid).forEach(mark=>{const target=byTid.get(mark.tid),at=project([target.lon_e8,target.lat_e8]),group=stakeoutSvgNode("g",{class:"stakeout-target","data-tid":mark.tid,"data-x":String(at[0]),"data-y":String(at[1]),role:"img",transform:"translate("+at[0]+" "+at[1]+")"});stakeoutApplyMark(group,mark);world.append(group);});world.append(stakeoutSvgNode("polyline",{class:"stakeout-aim",points:""}),stakeoutSvgNode("polyline",{class:"stakeout-track",points:""}));};}
function stakeoutApplyMark(group,mark){group.setAttribute("data-status",mark.status);group.setAttribute("data-shape",mark.shape);group.setAttribute("aria-label",mark.label);group.classList.toggle("current",Boolean(mark.current));replace(group,stakeoutMarkShape(mark.shape));}
function stakeoutRefreshMarks(svg,set,statusOf,currentTid){for(const mark of stakeoutMapMarks(set,statusOf,currentTid)){const group=svg.querySelector('.stakeout-target[data-tid="'+mark.tid+'"]');if(group&&(group.dataset.status!==mark.status||group.classList.contains("current")!==mark.current))stakeoutApplyMark(group,mark);}}
function stakeoutScaleText(metres,zoom){return Number((metres/zoom).toPrecision(2))+" m";}
function stakeoutMapExtent(set,target){const list=[];((set&&set.targets)||[]).forEach(item=>list.push([item.lon_e8,item.lat_e8]));((set&&set.parts)||[]).forEach(part=>(part.coords_e8||[]).forEach(c=>list.push([c[0],c[1]])));if(target&&Number.isInteger(target.lat_e8))list.push([target.lon_e8,target.lat_e8]);return list;}
function stakeoutStateText(guidance){const g=guidance||{},window=g.window||{},states={no_target:["—",tr("stakeout.state_no_target")],no_position:["○",tr("stakeout.state_no_position")],far:["⚠",tr("stakeout.state_far")],coarse:["→",tr("stakeout.state_coarse")],fine:["◎",tr("stakeout.state_fine")],settling:["◔",tr("stakeout.state_settling",null,{have:window.have==null?"—":window.have,need:window.need==null?"—":window.need})],ready:["✓",tr("stakeout.state_ready")]},state=states[g.state]||["?",tr("stakeout.state_unknown")];return {state:states[g.state]?g.state:"unknown",symbol:state[0],text:state[1]};}
function stakeoutReasonText(code){return tr("stakeout.guide.reason."+code,tr("stakeout.reason."+code,""))||tr("stakeout.reason_unknown");}
function stakeoutReasonTexts(guidance,gate,live){const own=((guidance&&guidance.reasons)||[]).filter(code=>typeof code==="string"),gated=((gate&&gate.reasons)||[]).filter(code=>typeof code==="string"&&code!=="fix_stale"),texts=own.map(stakeoutReasonText).concat(gated.map(code=>code==="corrections_missing"?stakeoutReasonText(code):gateReasonText(code,live)));return [...new Set(texts)].slice(0,3);}
function stakeoutNumberText(value,digits){return Number.isFinite(value)?fmt(value,digits):"—";}
function stakeoutCalmText(code){return code==="stakeout_busy"?tr("stakeout.calm.stakeout_busy"):tr("stakeout.calm.stakeout_write_uncertain");}
function stakeoutBodyFrame(guidance,motion,usable){
const g=guidance||{},m=motion||{};
if(!usable||m.valid!==true||!Number.isFinite(m.speed_mps)||m.speed_mps<.5||!Number.isFinite(m.course_deg)||m.course_deg<0||m.course_deg>=360||!Number.isFinite(g.dn_m)||!Number.isFinite(g.de_m))return null;
const c=m.course_deg*Math.PI/180;
return {forward:g.dn_m*Math.cos(c)+g.de_m*Math.sin(c),right:-g.dn_m*Math.sin(c)+g.de_m*Math.cos(c),angle:Number.isFinite(g.bearing_deg)?((g.bearing_deg-m.course_deg)%360+360)%360:null};
}
function stakeoutStoredResult(answer,body){
if(!answer||answer.persisted!==true||body.action!=="confirm"||answer.status!=="confirmed"||answer.mode!==body.mode||answer.tid!==body.tid||answer.gen!==body.expect_gen)return null;
const empty=body.mode==="manual"&&body.record_position===false,a=answer.actual;
if(empty){if(answer.point_id!==null||a!==null||answer.quality!==null||[answer.dist_m,answer.dn_m,answer.de_m].some(value=>value!==null))return null;}
else if(typeof answer.point_id!=="string"||!a||!Number.isSafeInteger(a.lat_e8)||!Number.isSafeInteger(a.lon_e8))return null;
return answer;
}
function stakeoutGuideDistance(guidance){
const g=guidance||{},d=g.dist_m;
return g.state==="far"?tr("stakeout.state_far"):!Number.isFinite(d)?"—":d>10000?fmt(d/1000,0)+" km":fmt(d,d<10?2:1)+" m";
}
function stakeoutPositionFresh(frame,now,tid){
const packet=frame?.packet,elapsed=frame?.receivedAt==null?null:now-frame.receivedAt,age=packet?.fix_age_ms;
return !!frame&&!frame.rejected&&frame.usable&&packet?.target?.tid===tid&&packet.stale===false&&Number.isFinite(age)&&age>=0&&Number.isFinite(elapsed)&&elapsed>=0&&age+elapsed<FIX_STALE_AFTER_MS;
}
function stakeoutLiveMetric(label){return ui.metric(label,"—",{live:true});}
function stakeoutResultContent(r,tolerance,undo){const q=r.quality||{},value=n=>stakeoutNumberText(n,3),inside=Number.isFinite(r.dist_m)&&Number.isFinite(tolerance)?r.dist_m<=tolerance:null;return [ui.sectionLabel(tr("stakeout.saved")),ui.metric(tr("stakeout.guide.deviation"),r.point_id?value(r.dist_m)+" m":"—"),h("p",{text:inside==null?tr("stakeout.guide.no_position_saved"):(inside?tr("stakeout.guide.inside"):tr("stakeout.guide.outside"))+" · "+value(tolerance)+" m"}),ui.metric(tr("stakeout.guide.samples"),q.samples??"—"),ui.metric(tr("stakeout.quality_fix"),q.fix_quality??"—"),undo];}
function stakeoutModeView(mode){
const ctx=mode.ctx,signal=mode.signal,slots=mode.slots,put=(node,value)=>{const text=String(value??"");if(node.textContent!==text)node.textContent=text;},hide=(node,value)=>{if(node.hasAttribute("hidden")!==value)node.toggleAttribute("hidden",value);},statusOf=id=>stakeoutStatusOf(ctx.progress,ctx.frame()&&ctx.frame().packet,id);
let run=null,set=null,target=null,svg=null,mapState=null,paint=null,viewMode="search",mapKey=null,lostFor=null,shownResult=null,actual=null,nextLock,shownBar,track=[],lastSeq,aim,path;
const prev=ui.button("text",{label:"‹",signal,onActivate:()=>step(-1)}),following=ui.button("text",{label:"›",signal,onActivate:()=>step(1)}),ordinal=h("b",{class:"guide-ordinal"}),name=h("h2",{class:"guide-name"}),more=ui.button("text",{label:"…",signal,onActivate:()=>openMore()}),
distance=stakeoutLiveMetric(tr("stakeout.guide.distance")),arrow=stakeoutSvgNode("svg",{class:"guide-arrow",viewBox:"-40 -40 80 80",role:"img"}),arrowPath=stakeoutSvgNode("path",{d:"M0 30V-28M-15 -12L0 -28L15 -12"}),deltas=h("p",{class:"guide-deltas"}),
stateLine=h("p",{class:"guide-state",role:"status"}),reason=h("p",{class:"guide-reason"}),notice=h("div",{class:"guide-status"}),hint=h("div",{class:"guide-status","data-part":"hint"}),numbers=h("div",{class:"guide-numbers"},distance,arrow,deltas),resultCard=ui.card(),
sources=h("div",{class:"inline-actions",hidden:true},stakeoutCopyPointsControl(ctx,"primary"),h("a",{class:"btn secondary",href:"/#"+routeHash("project",{id:ctx.project.id,focus:"stakeout"}),text:tr("stakeout.common.points_list")})),
lead=h("section",{class:"stakeout-guide","data-mode":"search"},h("div",{class:"guide-head"},prev,ordinal,following,name,more),hint,notice,sources,numbers,stateLine,reason,resultCard),mapBox=h("div",{class:"guide-map"}),fine=stakeoutFineGrid(),imagery=createMapImagery(signal,()=>imageryControls.update()),imageryControls=mapImageryControls(imagery),follow=ui.button("secondary",{label:"◎",signal,onActivate:()=>{if(!mapState)return;mapState.follow=!mapState.follow;if(mapState.follow)mapState.panX=mapState.panY=0;applyMap();}}),nextList=h("div",{class:"stakeout-next-list"}),toleranceLine=h("p",{class:"guide-window"}),fix=stakeoutLiveMetric(tr("stakeout.quality_fix")),sigma=stakeoutLiveMetric(tr("stakeout.quality_sigma")),correction=stakeoutLiveMetric(tr("stakeout.quality_correction")),
context=[ui.sectionLabel(tr("stakeout.guide.next_targets")),nextList,toleranceLine,ui.disclosure({title:tr("field.conditions"),content:[fix,sigma,correction],signal}),ui.disclosure({title:tr("ui.imagery_toggle"),content:imageryControls,signal})],
record=ui.button("primary",{label:tr("stakeout.guide.record"),signal,disabled:true,reason:tr("stakeout.state_stale"),onActivate:()=>stakeoutRunCommand(ctx,run,"confirm")}),skip=ui.button("secondary",{label:tr("stakeout.action.skip"),signal,onActivate:()=>{const own=run;stakeoutRunCommand(ctx,own,"skip").then(result=>after(own,result));}}),
repeat=ui.button("secondary",{label:tr("stakeout.guide.repeat"),signal,onActivate:()=>stakeoutRunCommand(ctx,run,"reopen")}),onward=ui.button("primary",{label:tr("stakeout.next_target"),signal,onActivate:()=>{const id=nextTid();if(id)stakeoutShowTarget(mode,id);}}),
undo=ui.button("secondary",{label:tr("stakeout.guide.undo"),signal,onActivate:()=>stakeoutRunUndo(ctx,run)}),bar=ui.actionBar("1:2",skip,record),doneBar=ui.actionBar("1:2",repeat,onward);
arrow.append(arrowPath);distance.classList.add("stakeout-distance");resultCard.classList.add("guide-result");hide(resultCard,true);record.dataset.action="confirm";skip.dataset.action="skip";repeat.dataset.action="repeat";onward.dataset.action="next";undo.dataset.action="undo";more.setAttribute("aria-label",tr("stakeout.guide.more"));prev.setAttribute("aria-label",tr("stakeout.guide.previous"));following.setAttribute("aria-label",tr("stakeout.guide.following"));
follow.dataset.tool="follow";follow.setAttribute("aria-label",localText("Center position"));
replace(slots.lead,lead);replace(mapBox,fine);replace(slots.map,mapBox,h("div",{class:"guide-tools"},follow),imagery.credit);imagery.start();replace(slots.context,context);slots.actions(bar,"single");
const index=()=>(ctx.sequence||[]).findIndex(row=>row.tid===(run&&run.tid)),nextTid=()=>run&&!stakeoutNextReason(ctx)?stakeoutNextTarget(ctx.sequence,run.tid,statusOf):null,
step=offset=>{const list=ctx.sequence||[],row=list[index()+offset];if(row&&!(run&&run.busy))stakeoutShowTarget(mode,row.tid);},
after=(own,result)=>{if(result&&result.outcome==="saved"&&own===run&&!own.signal.aborted&&!signal.aborted){const id=nextTid();if(id)stakeoutShowTarget(mode,id);}},
buildMap=()=>{const mapKey="stakeout:"+ctx.project.id;mapState=projectMapState.get(mapKey)||{zoom:1,panX:0,panY:0,follow:true};projectMapState.set(mapKey,mapState);svg=mapSvg({lines:[],points:[]},store.state.live&&store.state.live.current_fix,{extent:stakeoutMapExtent(set,target),layers:stakeoutMapLayers(set,statusOf,target.tid),unclipped:true});svg.classList.add("stakeout-map");bindMapGestures(svg,mapState,kind=>{if(signal.aborted)return;if(kind==="pan")mapState.follow=false;applyMap();});replace(mapBox,svg,fine);paint=null;track=[];aim=svg.querySelector(".stakeout-aim");path=svg.querySelector(".stakeout-track");},
roverWorld=()=>{const fix=store.state.live&&store.state.live.current_fix;return fix&&Number.isInteger(fix.lat_e8)&&svg.project?svg.project([fix.lon_e8,fix.lat_e8]):null;},
openMore=()=>{if(!run||run.busy||signal.aborted)return;const own=run,gen=ctx.progress.gen(own.tid),status=statusOf(own.tid),description=[ctx.project.name,target.name,own.tid,set&&stakeoutSourceName(set),stakeoutFrameText(set||{})].filter(Boolean).join(" · "),same=()=>!own.signal.aborted&&!own.busy&&ctx.progress.gen(own.tid)===gen&&statusOf(own.tid)===status,fresh=stakeoutPositionFresh(ctx.frame(),performance.now(),own.tid),
found=async()=>{const values=await ui.sheet({title:tr("stakeout.action.found"),description:description+"\n"+tr("stakeout.found_hint"),fields:[{name:"note",label:tr("stakeout.note"),maxLength:500}],submit:tr("stakeout.action.found"),signal:own.signal}).result;if(values&&same())stakeoutRunCommand(ctx,own,"found",String(values.note||"").trim()||null);},
unmeasured=async()=>{if(await ui.confirm({title:tr("stakeout.guide.unmeasured"),consequences:[description,tr("stakeout.guide.no_position_saved")],confirmLabel:tr("stakeout.guide.unmeasured"),signal:own.signal}).result&&same())stakeoutRunCommand(ctx,own,"unmeasured");};
ui.sheet({title:tr("stakeout.guide.more"),description,submit:null,signal:own.signal,content:[ui.listRow({title:tr("stakeout.action.found"),disabled:!fresh,reason:fresh?null:tr("stakeout.state_stale"),signal:own.signal,onActivate:found}),ui.listRow({title:tr("stakeout.guide.unmeasured"),signal:own.signal,onActivate:unmeasured})]});},
showResult=()=>{const r=run&&run.result;if(r===shownResult)return;shownResult=r;if(actual){actual.remove();actual=null;}hide(resultCard,!r);hide(numbers,!!r);if(!r)return;resultCard.update({content:stakeoutResultContent(r,Number.isFinite(r.tolerance_m)?r.tolerance_m:ctx.overview.settings&&ctx.overview.settings.tolerance_m,undo)});
if(svg&&r.actual&&svg.project){const at=svg.project([r.actual.lon_e8,r.actual.lat_e8]);actual=stakeoutSvgNode("circle",{class:"stakeout-actual",r:"5",cx:String(at[0]),cy:String(at[1])});svg.mapWorld.append(actual);}},
applyMap=()=>{if(signal.aborted||!svg||!svg.mapWorld)return;const t=stakeoutWorldTransform(mapState,mapState.follow?roverWorld():null),key=[t.x,t.y,t.z,mapState.follow].join("|");if(key===paint)return;paint=key;svg.mapWorld.style.transform="translate("+t.x+"px,"+t.y+"px) scale("+t.z+")";svg.querySelectorAll(".stakeout-target").forEach(mark=>mark.setAttribute("transform","translate("+mark.dataset.x+" "+mark.dataset.y+") scale("+1/t.z+")"));svg.querySelectorAll(".map-position").forEach(dot=>dot.style.transform="scale("+1/t.z+")");if(svg.scaleText)put(svg.scaleText,stakeoutScaleText(svg.scaleMetres,t.z));follow.setAttribute("aria-pressed",String(!!mapState.follow));imagery.attach(svg);};
const view={
target(own,note){run=own;lostFor=null;shownResult=shownBar=undefined;const row=(ctx.sequence||[]).find(item=>item.tid===own.tid),setId=stakeoutSetIdOf(own.tid),doc=(ctx.sets||[]).find(item=>item.set_id===setId),found=doc&&doc.targets.find(item=>item.tid===own.tid);target=found||{tid:own.tid,name:row?row.name:own.tid,lat_e8:row&&row.lat_e8,lon_e8:row&&row.lon_e8};const key=setId+"|"+own.tid;if(doc&&key!==mapKey){set=doc;mapKey=key;actual=null;buildMap();}else if(!doc&&svg){svg.remove();svg=null;set=null;mapKey=null;actual=null;}put(name,target.name);for(const node of [prev,ordinal,following,more,numbers])hide(node,false);hide(sources,true);replace(notice);replace(hint,note?h("p",{class:"notice warn",role:"status",textRaw:note}):[]);view.update("target");},
selected(own,outcome){if(own!==run||own.signal.aborted)return;lostFor=null;const refusal=own.refusal,parts=[];if(outcome==="refused"&&refusal){parts.push(h("p",{class:"notice critical",role:"alert",textRaw:stakeoutActionErrorText(refusal)}));}if(refusal&&refusal.code==="project_not_active")parts.push(h("a",{class:"btn secondary",href:"/#"+routeHash("project",{id:ctx.project.id}),text:tr("stakeout.guide.to_project")}));else if(refusal||outcome==="calm"){const again=ui.button("secondary",{label:tr("stakeout.reselect"),signal:own.signal,onActivate:()=>{if(!own.busy)stakeoutRunSelect(ctx,own,true).then(next=>view.selected(own,next));}});again.dataset.action="reselect";parts.push(again);}replace(notice,parts);view.update("selected");},
notice(text){replace(hint,h("p",{class:"notice warn",role:"status",textRaw:text}));},
done(why){put(name,why||tr("stakeout.all_done"));for(const node of [prev,ordinal,following,more,numbers])hide(node,true);hide(sources,!!why);slots.actions(null);},
update(cause,at){if(signal.aborted||!run||!lead.isConnected)return;const now=at??performance.now(),wait=stakeoutBusyText(run),frame=ctx.frame(),packet=frame&&frame.packet,own=packet&&packet.target&&packet.target.tid===run.tid,stale=ctx.frame()==null||stakeoutFrameStale(frame,now)||!stakeoutPositionFresh(frame,now,run.tid),g=own?packet.guidance:null,usable=own&&!stale,i=index(),total=(ctx.sequence||[]).length,tolerance=Number.isFinite(g&&g.tolerance_m)?g.tolerance_m:ctx.overview.settings&&ctx.overview.settings.tolerance_m;
put(ordinal,(i<0?"—":i+1)+"/"+(total||"—"));prev.update({disabled:i<=0||!!run.busy,reason:i<=0?tr("stakeout.guide.first"):run.busy?wait:null});following.update({disabled:i<0||i>=total-1||!!run.busy,reason:i>=total-1?tr("stakeout.guide.last"):run.busy?wait:null});
const held=holdValue("stakeDistance",usable&&Number.isFinite(g.dist_m)?g.dist_m:null,{seq:packet&&packet.fix_seq,scope:run.tid,observedAt:frame&&frame.receivedAt,now});const status=statusOf(run.tid);viewMode=stakeoutViewMode(viewMode,usable&&!run.result&&status==="open"?g.dist_m:null);
if(lead.dataset.mode!==viewMode)lead.dataset.mode=mapBox.dataset.mode=viewMode;
const shown=held.value==null?null:viewMode==="fine"?fmt(held.value*100,0)+" cm":stakeoutGuideDistance({dist_m:held.value,state:g&&g.state});distance.update({...liveMetricModel(held,null),value:shown});
const body=stakeoutBodyFrame(g,packet&&packet.motion,usable),fresh=usable?g:null,angle=body?body.angle:fresh&&Number.isFinite(fresh.bearing_deg)?fresh.bearing_deg:null;hide(arrow,angle==null);if(angle!=null)arrowPath.setAttribute("transform","rotate("+Math.round(angle)+")");put(deltas,body&&viewMode==="fine"?tr("stakeout.guide.forward")+" "+stakeoutNumberText(body.forward,2)+" m · "+tr("stakeout.guide.right")+" "+stakeoutNumberText(body.right,2)+" m":"ΔN "+stakeoutNumberText(fresh&&fresh.dn_m,3)+" m · ΔE "+stakeoutNumberText(fresh&&fresh.de_m,3)+" m");
const line=frame&&frame.rejected||stale&&own?{state:"stale",symbol:"?",text:tr("stakeout.state_stale")}:stakeoutStateText(g||{state:"no_target"}),texts=usable?stakeoutReasonTexts(g,packet.gate,store.state.live):[],calm=ctx.calmCode();if(stateLine.dataset.state!==line.state)stateLine.dataset.state=line.state;put(stateLine,line.symbol+" "+line.text);put(reason,calm?stakeoutCalmText(calm):texts[0]||"");
const lost=run.selected&&!run.refusal&&!!frame&&frame.receivedAt>run.selectedAt&&!frame.rejected&&!own;if(lost&&lostFor!==run){const owner=lostFor=run;let asking=false;const again=ui.button("secondary",{label:tr("stakeout.reselect"),signal:owner.signal,onActivate:()=>{if(asking||owner!==run||owner.busy)return;asking=true;stakeoutRunSelect(ctx,owner,true).then(next=>{asking=false;view.selected(owner,next);});}});again.dataset.action="reselect";replace(notice,[h("p",{class:"notice warn","data-notice":"target-lost",role:"status",text:tr("stakeout.target_lost")}),again]);}else if(!lost&&lostFor===run){lostFor=null;replace(notice);}
if(viewMode==="fine")fine.update(fresh,tolerance,body);
const ready=stakeoutRunReady(ctx,run,now),mark=stakeoutStatusMark(status).text,lock=run.busy?wait:stakeoutProgressFailed(ctx.overview)?tr("stakeout.progress_failed"):stakeoutLatched(ctx)?stakeoutCalmText(calm):null,why=lock||(!run.selected?tr("stakeout.guide.selecting"):status!=="open"?mark:calm?stakeoutCalmText(calm):!own&&run.selected&&frame?tr("stakeout.target_lost"):stale?tr("stakeout.state_stale"):texts[0]||line.text);record.update({label:run.busy==="confirm"?tr("stakeout.saving"):tr("stakeout.guide.record"),subtitle:ready?tr("stakeout.guide.ready_sub",null,{count:g&&g.window&&g.window.need||"—"}):null,disabled:!ready,reason:ready?null:why});skip.update({disabled:!!lock||!run.selected||status!=="open",reason:lock||(status!=="open"?mark:!run.selected?why:null)});more.update({disabled:!!lock||status!=="open",reason:lock||(status!=="open"?mark:null)});
showResult();const finished=!!run.result||status==="confirmed"||status==="skipped";if(finished!==shownBar){shownBar=finished;slots.actions(finished?doneBar:bar,"single");}if(finished){const id=nextTid(),row=(ctx.sequence||[]).find(item=>item.tid===id),fixNow=store.state.live&&store.state.live.current_fix,dist=usable&&row&&fixNow&&Number.isInteger(fixNow.lat_e8)?stakeoutDistance(fixNow.lat_e8,fixNow.lon_e8,row.lat_e8,row.lon_e8):null;onward.update({label:id?tr("stakeout.guide.continue",null,{name:row.name,distance:stakeoutDistanceText(dist)}):tr("stakeout.all_done_short"),disabled:!id||!!run.busy,reason:id?run.busy?wait:null:stakeoutNextReason(ctx)||tr("stakeout.all_done_short")});repeat.update({disabled:!!lock||status==="open",reason:lock||(status==="open"?mark:null)});undo.update({disabled:!!lock||run.undoBlocked,reason:run.undoBlocked?tr("stakeout.guide.undo_not_last"):lock});}
put(toleranceLine,tr("stakeout.guide.capture_tolerance",null,{tolerance:stakeoutNumberText(tolerance,2)}));
const upcoming=[];for(let k=1,list=ctx.sequence||[];k<list.length&&upcoming.length<3;k++){const row=list[(Math.max(i,0)+k)%list.length];if(statusOf(row.tid)==="open")upcoming.push(row);}const key=upcoming.map(row=>row.tid).join(),locked=run.busy?wait:null;if(nextList.dataset.key!==key){nextList.dataset.key=key;nextLock=undefined;replace(nextList,upcoming.map(row=>ui.listRow({title:row.name,signal,onActivate:()=>{if(!(run&&run.busy))stakeoutShowTarget(mode,row.tid);}})));}if(nextLock!==locked){nextLock=locked;for(const row of nextList.children)row.update({disabled:!!locked,reason:locked});}
const metrics=holdLiveMetrics(store.state.live,now,transportLost(),{source:"stakeout"}),position=packet&&packet.position;fix.update({...liveMetricModel(metrics.sats,null),value:position&&typeof position.fix_status_text==="string"?position.fix_status_text.replace(/_/g," ")+(Number.isInteger(position.sats)?" · "+position.sats:""):null});sigma.update({...liveMetricModel(metrics.h,null),value:metrics.h&&metrics.h.value!=null?"H "+stakeoutNumberText(metrics.h.value,3)+" m":null});correction.update({...liveMetricModel(metrics.corr,null),value:packet?packet.gate.reasons.includes("corrections_missing")?stakeoutReasonText("corrections_missing"):stakeoutNumberText(position&&position.correction_age_sec,1)+" s":null});
if(svg){if(cause==="packet"&&frame&&frame.usable&&packet.fix_seq!==lastSeq){lastSeq=packet.fix_seq;svg.updatePosition(store.state.live&&store.state.live.current_fix);const here=roverWorld();if(here){track.push(here);if(track.length>STAKEOUT_TRACK)track.shift();}}svg.setStale(stale);if(cause!=="tick")stakeoutRefreshMarks(svg,set,statusOf,run.tid);
const here=roverWorld(),goal=svg.project&&Number.isInteger(target.lat_e8)?svg.project([target.lon_e8,target.lat_e8]):null;if(aim)aim.setAttribute("points",usable&&here&&goal?here+" "+goal:"");if(path)path.setAttribute("points",track.join(" "));}if(cause==="packet"&&frame&&frame.restarted)imagery.resetDevice(true);applyMap();}
};
return view;
}
const STAKEOUT_IMPORT={maxFileBytes:4194304,maxFeatures:5000,maxParts:5000,maxPositions:100000,maxTargets:500,maxProps:8,maxPropKey:40,maxPropValue:80,maxName:80,maxFilename:120,maxSkipped:50,altMinM:-20000,altMaxM:100000,overlapM:.02,overlapCellM:.05,overlapMaxTargets:20000,overlapWork:1000000,longLine:100,farM:50000,budgets:[2000,1000,500,250]};
const STAKEOUT_SPACE=/^[\t\n\x0b\x0c\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\t\n\x0b\x0c\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g;
function stakeoutProjection(code){ const bounds=code===3763?[-9.56,36.95,-6.19,42.16]:[[-16.1,34.93,-11.99,72.44],[-12,34.91,-6,74.13],[-6,35.26,.01,80.49],[0,37,6.01,82.45],[6,36.53,12.01,84.01],[12,34.79,18.01,84.01],[18,34.76,24.01,84.01],[24,41.24,30.01,84.01],[30,42.56,36.01,84.01],[36,72.99,38.01,79.07],[42,37,48,41.65]][code-25828]; if(!bounds)return null; const f=1/298.257222101,n=f/(2-f),e=Math.sqrt(f*(2-f)),rad=Math.PI/180,A=6378137/(1+n)*(1+n*n/4+n**4/64+n**6/256),series=rows=>rows.map((row,i)=>row.reduce((s,v,j)=>s+v*n**(i+j+1),0)),beta=series([[-1/2,2/3,-37/96,1/360,81/512,-96199/604800],[-1/48,-1/15,437/1440,-46/105,1118711/3870720],[-17/480,37/840,209/4480,-5569/90720],[-4397/161280,11/504,830251/7257600],[-4583/161280,108847/3991680],[-20648693/638668800]]),pt=code===3763,xi0=pt?.68986735069182925:0,scale=A*(pt?1:.9996),lon0=pt?-8.133108333333334:(code-25800)*6-183; return {code,bounds,inverse(E,N){ if(!Number.isFinite(E)||!Number.isFinite(N)||Math.abs(E)>2e7||Math.abs(N)>2e7)return null; const eta=(E-(pt?0:500000))/scale,xi=N/scale+xi0; let x=xi,y=eta;beta.forEach((b,i)=>{const j=2*(i+1);x+=b*Math.sin(j*xi)*Math.cosh(j*eta);y+=b*Math.cos(j*xi)*Math.sinh(j*eta);}); const lon=lon0+Math.atan2(Math.sinh(y),Math.cos(x))/rad,psi=Math.asinh(Math.sin(x)/Math.hypot(Math.sinh(y),Math.cos(x))); let lat=Math.atan(Math.sinh(psi));for(let i=0;i<8;i++)lat=Math.atan(Math.sinh(psi+e*Math.atanh(e*Math.sin(lat))));lat/=rad; const eps=1e-10;if(!Number.isFinite(lon)||!Number.isFinite(lat)||lon<bounds[0]-eps||lon>bounds[2]+eps||lat<bounds[1]-eps||lat>bounds[3]+eps)return null; return [lon,lat]; }}; }
const STAKEOUT_CRS84=["urn:ogc:def:crs:OGC:1.3:CRS84","urn:ogc:def:crs:OGC::CRS84","EPSG:4326","urn:ogc:def:crs:EPSG::4326"];
const STAKEOUT_GEOMETRIES=["Point","MultiPoint","LineString","MultiLineString","Polygon","MultiPolygon","GeometryCollection"];
const STAKEOUT_NAME_KEYS=["name","Name","NAME","title","label","id"];
function e8FromDegrees(value){return typeof value==="number"&&Number.isFinite(value)?Math.round(value*1e8):null;}
function mmFromMetres(value){return typeof value==="number"&&Number.isFinite(value)?Math.round(value*1000):null;}
function stakeoutText(value,max){let text=String(value==null?"":value).replace(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g,"\ufffd").replace(/[\u0000-\u001f\u007f]/g," ").replace(STAKEOUT_SPACE,"");const points=Array.from(text);if(points.length>max)text=points.slice(0,max).join("").replace(STAKEOUT_SPACE,"");return text;}
function stakeoutJoinName(base,suffix){const room=Math.max(0,STAKEOUT_IMPORT.maxName-Array.from(suffix).length),head=Array.from(stakeoutText(base,Infinity)).slice(0,room).join("");return stakeoutText(head+suffix,STAKEOUT_IMPORT.maxName);}
function stakeoutProps(properties,nameKey){const props=Object.create(null),trimmed=[],note=key=>{if(!trimmed.includes(key))trimmed.push(key);};let count=0;Object.entries(properties&&typeof properties==="object"&&!Array.isArray(properties)?properties:{}).forEach(([key,value])=>{if(key===nameKey)return;const name=stakeoutText(key,STAKEOUT_IMPORT.maxPropKey);if(!name||Object.prototype.hasOwnProperty.call(props,name)||count>=STAKEOUT_IMPORT.maxProps||value!==null&&typeof value==="object"){note(key);return;}if(Array.from(stakeoutText(key,Infinity)).length>STAKEOUT_IMPORT.maxPropKey)note(key);let text=null;if(value!==null){const raw=typeof value==="string"?value:String(value);text=stakeoutText(raw,STAKEOUT_IMPORT.maxPropValue);if(text!==stakeoutText(raw,Infinity))note(key);}props[name]=text;count++;});return {props,trimmed};}
function stakeoutFeatureName(feature,props){for(const key of STAKEOUT_NAME_KEYS){const value=props[key];if(typeof value==="string"||typeof value==="number"&&Number.isFinite(value)){const name=stakeoutText(String(value),STAKEOUT_IMPORT.maxName);if(name)return {name,key};}}const id=feature.id;if(typeof id==="string"||typeof id==="number"&&Number.isFinite(id)){const name=stakeoutText(String(id),STAKEOUT_IMPORT.maxName);if(name)return {name,key:null};}return {name:"",key:null};}
function stakeoutDefaultName(kind,featureIndex){return kind==="line"?tr("stakeout.default_line",null,{n:featureIndex+1}):tr("stakeout.default_point",null,{n:featureIndex+1});}
function stakeoutBlockError(code,path){const error=new Error(code);error.stakeoutBlock={code,path};return error;}
function stakeoutPosition(value,path,seen){if(++seen.count>STAKEOUT_IMPORT.maxPositions)throw stakeoutBlockError("import_work_limit",path);if(!Array.isArray(value)||value.length<2)throw stakeoutBlockError("invalid_position",path);const used=Math.min(value.length,3);for(let k=0;k<used;k++)if(typeof value[k]!=="number"||!Number.isFinite(value[k]))throw stakeoutBlockError("invalid_position",path+"["+k+"]");const xy=seen.projection?seen.projection.inverse(value[0],value[1]):value;if(!xy)throw stakeoutBlockError("coordinate_out_of_range",path);if(xy[0]<-180||xy[0]>180)throw stakeoutBlockError("coordinate_out_of_range",path+"[0]");if(xy[1]<-90||xy[1]>90)throw stakeoutBlockError("coordinate_out_of_range",path+"[1]");if(used===3&&(value[2]<STAKEOUT_IMPORT.altMinM||value[2]>STAKEOUT_IMPORT.altMaxM))throw stakeoutBlockError("coordinate_out_of_range",path+"[2]");if(value.length>3)seen.extra=true;return [e8FromDegrees(xy[0]),e8FromDegrees(xy[1]),used===3?mmFromMetres(value[2]):null];}
function stakeoutLineHints(positions,part){const hints=[],same=(a,b)=>a[0]===b[0]&&a[1]===b[1];let zero=0;for(let i=1;i<positions.length;i++)if(same(positions[i-1],positions[i]))zero++;if(positions.length>=3&&same(positions[0],positions[positions.length-1]))hints.push({code:"closed_line",part});if(zero)hints.push({code:"zero_segments",part,count:zero});if(positions.length>STAKEOUT_IMPORT.longLine)hints.push({code:"long_line",part,count:positions.length});return hints;}
function stakeoutFeature(out,feature,index,path,work){return(function*(){const skip=(type,reason)=>out.skipped.push({feature_index:index,type,reason});if(!feature||typeof feature!=="object"||Array.isArray(feature))return skip(null,"unsupported_geometry");const geometry=feature.geometry;if(geometry==null)return skip(null,"null_geometry");const type=geometry&&typeof geometry.type==="string"?stakeoutText(geometry.type,40)||null:null;if(typeof geometry!=="object"||!STAKEOUT_GEOMETRIES.slice(0,6).includes(geometry.type))return skip(type,"unsupported_geometry");const props=feature.properties&&typeof feature.properties==="object"&&!Array.isArray(feature.properties)?feature.properties:{},named=stakeoutFeatureName(feature,props),polygon=type.includes("Polygon"),kind=type.includes("Line")||polygon?"line":"point",name=named.name||stakeoutDefaultName(kind,index),cleaned=stakeoutProps(props,named.key),coords=geometry.coordinates,at=path+"coordinates",parts=[],hints=[];work.extra=false;const read=function*(value,where){if(!Array.isArray(value))throw stakeoutBlockError("invalid_position",where);if(work.count+value.length>STAKEOUT_IMPORT.maxPositions)throw stakeoutBlockError("import_work_limit",where);const positions=[];for(let i=0;i<value.length;i++){positions.push(stakeoutPosition(value[i],where+"["+i+"]",work));if(work.count%256===0)yield;}return positions;},add=(partKind,partName,geometryIndex,positions,ring=false)=>{if(out.parts.length+parts.length>=STAKEOUT_IMPORT.maxParts)throw stakeoutBlockError("import_work_limit",at);const part=out.parts.length+parts.length;if(partKind==="line")hints.push(...stakeoutLineHints(positions,part));parts.push({kind:partKind,name:partName,feature_index:index,geometry_index:geometryIndex,positions,props:cleaned.props,ring});};if(type==="Point"){if(Array.isArray(coords)&&!coords.length)return skip(type,"empty_coordinates");add("point",name,0,[stakeoutPosition(coords,at,work)]);}else if(type==="MultiPoint"||type==="LineString"){const positions=yield*read(coords,at);if(positions.length<(kind==="line"?2:1))return skip(type,"empty_coordinates");add(kind==="line"?"line":"multipoint",name,0,positions);}else{if(!Array.isArray(coords))throw stakeoutBlockError("invalid_position",at);const groups=type==="MultiPolygon"?coords:[coords];let ordinal=0,short=false;for(let g=0;g<groups.length;g++){const group=groups[g],base=type==="MultiPolygon"?at+"["+g+"]":at;if(!Array.isArray(group)||polygon&&!group.length)throw stakeoutBlockError("invalid_ring",base);for(let j=0;j<group.length;j++){if(out.parts.length+parts.length>=STAKEOUT_IMPORT.maxParts)throw stakeoutBlockError("import_work_limit",base);const raw=group[j],where=base+"["+j+"]";if(polygon&&(!Array.isArray(raw)||raw.length<4||!Array.isArray(raw[0])||!Array.isArray(raw[raw.length-1])||raw[0].length!==raw[raw.length-1].length||raw[0].some((v,i)=>v!==raw[raw.length-1][i])))throw stakeoutBlockError("invalid_ring",where);const positions=yield*read(raw,where);if(positions.length<2)short=true;else{const component=polygon?ordinal++:j;add("line",stakeoutJoinName(name," ("+(component+1)+")"),component,positions,polygon?j+1:0);}yield;}}if(short||!parts.length)skip(type,"empty_coordinates");}out.parts.push(...parts);out.hints.push(...hints);if(work.extra)out.hints.push({code:"extra_position_elements",feature_index:index});cleaned.trimmed.forEach(key=>out.hints.push({code:"props_trimmed",feature_index:index,key}));})();}
function stakeoutFrameMetadata(frame,epoch,projected){const fields=[frame,epoch].map((value,i)=>{const path=i?"reference_frame_epoch":"reference_frame";if(value==null)return null;if(typeof value!=="string"||Array.from(value).length>(i?16:40)||/[\x00-\x1f\x7f]/.test(value))throw stakeoutBlockError("invalid_frame",path);return value.replace(STAKEOUT_SPACE,"")||null;});if(fields[0]&&/^(unknown|mixed)$/i.test(fields[0])||fields[1]&&!fields[0]&&!projected||projected&&fields[0]&&fields[0].toUpperCase()!=="ETRS89")throw stakeoutBlockError("invalid_frame","reference_frame");return {reference_frame:projected?"ETRS89":fields[0],reference_frame_epoch:fields[1]};}
function stakeoutImportFrame(data,projected){let rows=[data];if(data.kind==="stakeout_export"&&data.schema===1){if(!Array.isArray(data.stakeout_sets)||data.stakeout_sets.length>4)throw stakeoutBlockError("invalid_frame","stakeout_sets");rows=data.stakeout_sets.concat((data.features||[]).map(f=>f&&f.properties));if("reference_frame" in data||"reference_frame_epoch" in data)rows.push(data);}let frame;for(const row of rows){if(!row||typeof row!=="object")throw stakeoutBlockError("invalid_frame","reference_frame");const next=stakeoutFrameMetadata(row.reference_frame,row.reference_frame_epoch,projected);if(frame&&JSON.stringify(frame)!==JSON.stringify(next))throw stakeoutBlockError("invalid_frame","reference_frame");frame=next;}return frame||stakeoutFrameMetadata(null,null,projected);}
function stakeoutNormalization(text,file){return(function*(){const out={blocked:null,source:{filename:stakeoutText(file&&file.name,STAKEOUT_IMPORT.maxFilename),bytes:Number(file&&file.size)||0,features:0},parts:[],skipped:[],hints:[]},block=(code,path)=>{out.blocked={code,path};out.parts=[];out.skipped=[];out.hints=[];return out;};if(out.source.bytes>STAKEOUT_IMPORT.maxFileBytes)return block("file_too_large","");let data;try{data=JSON.parse(String(text).replace(/^\ufeff/,""));}catch(_){return block("invalid_json","");}try{if(!data||typeof data!=="object"||Array.isArray(data))return block("not_geojson","");const crs=data.crs,crsName=crs&&crs.properties&&crs.properties.name,match=typeof crsName==="string"&&/^(?:EPSG:|urn:ogc:def:crs:EPSG::)([0-9]+)$/.exec(crsName),projection=match?stakeoutProjection(Number(match[1])):null;if(crs!=null&&!STAKEOUT_CRS84.includes(crsName)&&!projection)return block("crs_not_wgs84","crs");out.source.crs=projection?"EPSG:"+projection.code:crsName||"CRS84";out.projected=Boolean(projection);let features,prefix;if(data.type==="FeatureCollection"){if(!Array.isArray(data.features))return block("not_geojson","features");features=data.features;prefix=index=>"features["+index+"].geometry.";}else if(data.type==="Feature"){features=[data];prefix=()=>"geometry.";}else if(STAKEOUT_GEOMETRIES.includes(data.type)){features=[{type:"Feature",properties:{},geometry:data}];prefix=()=>"";}else return block("not_geojson","type");if(features.length>STAKEOUT_IMPORT.maxFeatures)return block("too_many_features","features");out.source.features=features.length;Object.assign(out,stakeoutImportFrame(data,projection));const work={count:0,projection};for(let index=0;index<features.length;index++){yield*stakeoutFeature(out,features[index],index,prefix(index),work);if(index%16===0)yield;}return out;}catch(error){return error&&error.stakeoutBlock?block(error.stakeoutBlock.code,error.stakeoutBlock.path):block("not_geojson","");}})();}
function stakeoutPartSize(part){return part.positions.length-(part.ring?1:0);}
function normalizeGeoJson(text,file){const work=stakeoutNormalization(text,file);let step;do{step=work.next();}while(!step.done);return step.value;}
function stakeoutDefaultSelection(preview){const selection=new Set(),total=preview.parts.reduce((sum,part)=>sum+stakeoutPartSize(part),0);preview.parts.forEach((part,p)=>{if(total<=STAKEOUT_IMPORT.maxTargets||part.kind!=="line")part.positions.slice(0,stakeoutPartSize(part)).forEach((_,c)=>selection.add(p+":"+c));});return selection;}
function stakeoutEverySelection(count,every,from,to){const first=Math.max(0,Math.floor(from)),last=Math.min(count-1,Math.floor(to)),step=Math.max(1,Math.floor(every)),indices=[];for(let i=first;i<=last;i+=step)indices.push(i);if(last>=first&&indices[indices.length-1]!==last)indices.push(last);return indices;}
function stakeoutTargetName(part,coord){return part.kind==="point"?part.name:part.kind==="multipoint"?stakeoutJoinName(part.name," / "+(coord+1)):stakeoutJoinName(part.name," / P"+String(coord+1).padStart(3,"0"));}
function stakeoutSelectedTargets(preview,selection){const targets=[];preview.parts.forEach((part,p)=>part.positions.forEach((position,c)=>{if(c<stakeoutPartSize(part)&&selection.has(p+":"+c))targets.push({part:p,coord:c,name:stakeoutTargetName(part,c),lat_e8:position[1],lon_e8:position[0]});}));return targets;}
const STAKEOUT_GRID_NEIGHBOURS=[[0,0,0]].concat([-1,0,1].flatMap(x=>[-1,0,1].flatMap(y=>[-1,0,1].map(z=>[x,y,z]))).filter(([x,y,z])=>x>0||x===0&&(y>0||y===0&&z>0)));
function stakeoutOverlapPairs(targets){const cell=STAKEOUT_IMPORT.overlapCellM,radius=6371000,rad=Math.PI/180/1e8,cells=new Map(),pairs=[];let work=0;targets.forEach((target,index)=>{const lat=target.lat_e8*rad,lon=target.lon_e8*rad,x=Math.floor(radius*Math.cos(lat)*Math.cos(lon)/cell),y=Math.floor(radius*Math.cos(lat)*Math.sin(lon)/cell),z=Math.floor(radius*Math.sin(lat)/cell),key=x+","+y+","+z;let entry=cells.get(key);if(!entry){entry={x,y,z,parts:new Map()};cells.set(key,entry);}let list=entry.parts.get(target.part);if(!list){list=[];entry.parts.set(target.part,list);}if(!list.some(other=>other.lat_e8===target.lat_e8&&other.lon_e8===target.lon_e8))list.push({...target,index});});const compare=(a,b)=>{if(++work>STAKEOUT_IMPORT.overlapWork||pairs.length>=20)return false;const distance=stakeoutDistance(a.lat_e8,a.lon_e8,b.lat_e8,b.lon_e8);if(distance<STAKEOUT_IMPORT.overlapM){const [first,second]=a.index<b.index?[a,b]:[b,a];pairs.push({code:"overlap",a:{part:first.part,coord:first.coord,name:first.name},b:{part:second.part,coord:second.coord,name:second.name},distance_m:distance,order:[first.index,second.index]});}return true;},groups=(one,two,same)=>{for(const [part,list] of one.parts)for(const [other,others] of two.parts){if(part===other||same&&part>other)continue;for(const a of list)for(const b of others)if(!compare(a,b))return false;}return true;};outer:for(const entry of cells.values()){for(const [dx,dy,dz] of STAKEOUT_GRID_NEIGHBOURS){const self=!dx&&!dy&&!dz,next=self?entry:cells.get((entry.x+dx)+","+(entry.y+dy)+","+(entry.z+dz));if(next&&!groups(entry,next,self))break outer;}}return pairs.sort((a,b)=>a.order[0]-b.order[0]||a.order[1]-b.order[1]).map(({order,...pair})=>pair);}
function stakeoutImportHints(preview,selection,rover){const targets=stakeoutSelectedTargets(preview,selection),hints=[];if(!targets.length)return hints;if(targets.length<=STAKEOUT_IMPORT.overlapMaxTargets)hints.push(...stakeoutOverlapPairs(targets));let minLat=Infinity,minLon=Infinity,maxLat=-Infinity,maxLon=-Infinity;for(const t of targets){minLat=Math.min(minLat,t.lat_e8);maxLat=Math.max(maxLat,t.lat_e8);minLon=Math.min(minLon,t.lon_e8);maxLon=Math.max(maxLon,t.lon_e8);}const span=stakeoutOffsets(minLat,minLon,maxLat,maxLon);hints.push({code:"extent",north_m:Math.abs(span[0]),east_m:Math.abs(span[1])});if(Array.isArray(rover)&&Number.isInteger(rover[0])&&Number.isInteger(rover[1])){let nearest=Infinity,farthest=-Infinity,allFar=true,swapped=true;for(const t of targets){const d=stakeoutDistance(rover[0],rover[1],t.lat_e8,t.lon_e8);nearest=Math.min(nearest,d);farthest=Math.max(farthest,d);if(d<=STAKEOUT_IMPORT.farM)allFar=false;if(swapped&&!(Math.abs(t.lon_e8)<=9e9&&stakeoutDistance(rover[0],rover[1],t.lon_e8,t.lat_e8)<STAKEOUT_IMPORT.farM))swapped=false;}hints.push({code:"rover_range",nearest_m:nearest,farthest_m:farthest});if(allFar&&swapped)hints.push({code:"axis_swap"});}return hints;}
function thinBudget(lengths,budget,minima=lengths.map(n=>Math.min(n,2))){const total=lengths.reduce((sum,n)=>sum+n,0);if(total<=budget)return lengths.slice();const base=minima.reduce((s,n)=>s+n,0),limit=Math.max(budget,base),rest=limit-base,weights=lengths.map((n,i)=>Math.max(0,n-minima[i])),weight=weights.reduce((sum,w)=>sum+w,0);if(!rest||!weight)return minima.slice();const shares=weights.map(w=>Math.floor(rest*w/weight)),order=weights.map((w,i)=>[(rest*w)%weight,i]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]);let left=rest-shares.reduce((sum,s)=>sum+s,0);for(let k=0;left>0&&k<order.length;k++,left--)shares[order[k][1]]++;return lengths.map((n,i)=>Math.min(n,minima[i]+shares[i]));}
function thinCoordIndices(count,keep){const k=Math.min(count,Math.max(2,keep)),indices=[];if(k>=count){for(let i=0;i<count;i++)indices.push(i);return indices;}for(let i=0;i<k;i++)indices.push(Math.floor((2*i*(count-1)+(k-1))/(2*(k-1))));return indices;}
function buildImportPackage(preview,selection,projectId,budget){const used=[];preview.parts.forEach((part,p)=>{const coords=part.positions.map((_,c)=>c).filter(c=>c<stakeoutPartSize(part)&&selection.has(p+":"+c));if(coords.length)used.push({part,coords});});const keep=thinBudget(used.filter(u=>u.part.kind==="line").map(u=>u.part.positions.length),budget,used.filter(u=>u.part.kind==="line").map(u=>u.part.ring?4:2));let line=0;const parts=used.map(({part})=>{const total=part.positions.length;let coords=[];if(part.kind==="line")coords=thinCoordIndices(total,keep[line++]).map(i=>part.positions[i].slice());return {kind:part.kind,name:part.name,feature_index:part.feature_index,geometry_index:part.geometry_index,coords_total:total,coords_thinned:part.kind==="line"&&coords.length<total,coords_e8:coords};}),targets=[];used.forEach(({part,coords},index)=>coords.forEach(c=>{const position=part.positions[c];targets.push({part_index:index,coord_index:c,name:stakeoutTargetName(part,c),lat_e8:position[1],lon_e8:position[0],alt_import:position[2],props:{...part.props}});}));const skipped=preview.skipped.slice(0,STAKEOUT_IMPORT.maxSkipped).map(s=>({feature_index:s.feature_index,type:s.type,reason:s.reason}));return {schema:1,...(preview.reference_frame?{reference_frame:preview.reference_frame,reference_frame_epoch:preview.reference_frame_epoch}:{}),project_id:projectId,source:{filename:preview.source.filename,bytes:preview.source.bytes,features:preview.source.features,skipped,skipped_total:preview.skipped.length},parts,targets};}
function fitImportPackage(preview,selection,projectId,limitBytes){let bytes=0;for(const budget of STAKEOUT_IMPORT.budgets){const pkg=buildImportPackage(preview,selection,projectId,budget);bytes=new TextEncoder().encode(JSON.stringify(pkg)).length;if(bytes<=limitBytes)return {package:pkg,bytes,budget};}return {error:"import_too_large",bytes};}
function stakeoutBlockText(blocked){const code=blocked&&blocked.code,texts={invalid_ring:tr("stakeout.import_ring_error"),import_work_limit:tr("stakeout.import_work_limit"),invalid_frame:tr("stakeout.import_frame_error"),file_too_large:tr("stakeout.block_file_too_large"),invalid_json:tr("stakeout.block_invalid_json"),not_geojson:tr("stakeout.block_not_geojson"),too_many_features:tr("stakeout.block_too_many_features"),invalid_position:tr("stakeout.block_invalid_position"),crs_not_wgs84:tr("import.crs_not_wgs84"),coordinate_out_of_range:tr("import.coordinate_out_of_range")};return texts[code]||texts.not_geojson;}
function stakeoutSkipText(reason){return reason==="null_geometry"?tr("stakeout.skip_null_geometry"):reason==="empty_coordinates"?tr("stakeout.skip_empty_coordinates"):tr("stakeout.skip_unsupported_geometry");}
function stakeoutKindText(kind){return kind==="line"?tr("stakeout.import_kind_line"):kind==="multipoint"?tr("stakeout.import_kind_multipoint"):tr("stakeout.import_kind_point");}
function stakeoutFeatureText(index){return tr("stakeout.import_feature",null,{n:index+1});}
function stakeoutHintItem(preview,hint){const part=Number.isInteger(hint.part)?preview.parts[hint.part]:null,item=h("li",{"data-hint":hint.code}),textOf={extra_position_elements:()=>tr("stakeout.hint_extra_position_elements"),props_trimmed:()=>tr("stakeout.hint_props_trimmed"),closed_line:()=>tr("stakeout.hint_closed_line"),zero_segments:()=>tr("stakeout.hint_zero_segments",null,{count:hint.count}),long_line:()=>tr("stakeout.hint_long_line",null,{count:hint.count}),overlap:()=>tr("stakeout.hint_overlap"),extent:()=>tr("stakeout.hint_extent",null,{north:fmt(hint.north_m,1),east:fmt(hint.east_m,1)}),rover_range:()=>tr("stakeout.hint_rover_range",null,{nearest:fmt(hint.nearest_m,1),farthest:fmt(hint.farthest_m,1)}),axis_swap:()=>tr("stakeout.hint_axis_swap")};item.append(h("span",{class:"stakeout-symbol","aria-hidden":"true",text:hint.code==="axis_swap"||hint.code==="overlap"?"⚠":"i"}),h("span",{text:(textOf[hint.code]||(()=>hint.code))()}));if(part)item.append(" ",h("b",{textRaw:part.name}));if(Number.isInteger(hint.feature_index))item.append(" ",h("span",{class:"muted",text:stakeoutFeatureText(hint.feature_index)}));if(hint.key!=null)item.append(" ",h("code",{textRaw:hint.key}));if(hint.code==="overlap")item.append(" ",h("b",{textRaw:hint.a.name})," – ",h("b",{textRaw:hint.b.name}),h("span",{class:"muted",textRaw:" ("+fmt(hint.distance_m,3)+" m)"}));return item;}
function stakeoutImportPart(state,part,index,update){const selected=state.selection,alive=()=>selected===state.selection&&!state.signal?.aborted,count=stakeoutPartSize(part),keys=Array.from({length:count},(_,c)=>index+":"+c),toggle=h("input",{type:"checkbox","data-part-toggle":String(index)}),body=h("div",{class:"import-part-body"},h("label",{class:"import-check"},toggle,h("span",{text:tr("stakeout.import_use_part")}))),details=h("details",{class:"import-part","data-part":String(index),open:count<=20},h("summary",{},h("b",{class:"import-part-name",textRaw:part.name}),h("span",{class:"muted",text:" · "+(part.ring?part.ring===1?tr("stakeout.import_ring"):tr("stakeout.import_hole"):stakeoutKindText(part.kind))+" · "+tr("stakeout.import_part_count",null,{count})})),body);let boxes=[],page=0;const coords=h("div",{class:"import-coords"}),draw=()=>{if(!alive())return;boxes=[];if(details.open&&part.kind==="line")for(let c=page;c<Math.min(page+100,count);c++){const box=h("input",{type:"checkbox","data-coord":String(c)});box.addEventListener("change",()=>{if(!alive())return;if(box.checked)selected.add(keys[c]);else selected.delete(keys[c]);update();});boxes.push([box,c]);}replace(coords,boxes.map(([box,c])=>h("label",{class:"import-check"},box,h("span",{textRaw:"P"+String(c+1).padStart(3,"0")}))));details.sync();};if(part.kind==="line"&&count>=STAKEOUT_IMPORT.longLine){const input=(key,value)=>h("label",{class:"field"},h("span",{text:tr("stakeout.import_"+key,key)}),h("input",{type:"number",min:"1",max:String(count),value:String(value),["data-"+key]:"",inputMode:"numeric"})),every=input("every",10),from=input("from",1),to=input("to",count),value=node=>Number(node.querySelector("input").value)||1,apply=h("button",{type:"button",class:"btn secondary","data-action":"every",text:tr("stakeout.import_apply")});apply.addEventListener("click",()=>{if(!alive())return;keys.forEach(key=>selected.delete(key));stakeoutEverySelection(count,value(every),value(from)-1,value(to)-1).forEach(c=>selected.add(keys[c]));update();});const pageInput=input("from",1);pageInput.querySelector("input").setAttribute("data-page","");pageInput.querySelector("input").addEventListener("change",()=>{if(!alive())return;page=Math.min(count-1,Math.max(0,Math.floor(value(pageInput))-1));draw();});body.append(h("div",{class:"import-every"},every,from,to,apply),h("p",{text:tr("stakeout.import_page")}),pageInput);}body.append(coords);toggle.addEventListener("change",()=>{if(!alive())return;keys.forEach(key=>{if(toggle.checked)selected.add(key);else selected.delete(key);});update();});details.sync=()=>{if(!alive())return;const chosen=keys.reduce((n,key)=>n+Number(selected.has(key)),0);toggle.checked=chosen===count;toggle.indeterminate=chosen>0&&chosen<count;boxes.forEach(([box,c])=>{box.checked=selected.has(keys[c]);});details.querySelectorAll("input,button").forEach(node=>{node.disabled=Boolean(state.sending);if(state.sending&&state.reason)node.setAttribute("aria-describedby",state.reason);else node.removeAttribute("aria-describedby");});};details.addEventListener("toggle",draw);draw();return details;}
function stakeoutImportPreview(ctx,state,update){const selected=state.selection,ownedUpdate=()=>{if(selected===state.selection&&!ctx.signal.aborted)update();},preview=state.preview,source=preview.source,section=h("section",{class:"import-preview"});section.append(h("p",{class:"import-head"},h("b",{textRaw:source.filename}),h("span",{class:"muted",text:" · "+tr("stakeout.import_head",null,{kb:fmt(source.bytes/1000,1),features:source.features})})));if(preview.blocked){const block=h("div",{id:"stakeout-import-block",class:"notice critical","data-import-block":preview.blocked.code,role:"alert"},h("span",{class:"stakeout-symbol","aria-hidden":"true",text:"⛔"}),h("span",{text:stakeoutBlockText(preview.blocked)}));if(preview.blocked.path)block.append(" ",h("code",{textRaw:preview.blocked.path}));section.append(block);return section;}section.append(h("p",{"data-import-crs":"",textRaw:source.crs+" → "+(preview.reference_frame||tr("ui.frame_unknown_key"))}));const setup=preview.projected||preview.reference_frame||preview.reference_frame_epoch?{}:frameSuggestionCurrent(store.state.live,state.setup);state.frameFields=[ui.field({label:tr("ui.frame_short"),help:tr("stakeout.import_height"),value:preview.reference_frame||setup.frame||"",onInput:ownedUpdate,signal:ctx.signal}),ui.field({label:tr("ui.reference_frame_epoch"),value:preview.reference_frame_epoch||setup.frame&&setup.epoch||"",onInput:ownedUpdate,signal:ctx.signal})];state.frameFields[0].input.readOnly=preview.projected;section.append(...state.frameFields);state.partNodes=preview.parts.map((part,index)=>stakeoutImportPart(state,part,index,ownedUpdate));section.append(h("div",{class:"import-parts"},state.partNodes));if(preview.skipped.length)section.append(h("h3",{text:tr("stakeout.import_skipped_title")}),h("ul",{class:"import-skipped"},preview.skipped.map(skip=>h("li",{"data-skip":skip.reason},h("span",{text:stakeoutFeatureText(skip.feature_index)}),skip.type?h("span",{textRaw:" ("+skip.type+")"}):[],h("span",{text:": "+stakeoutSkipText(skip.reason)})))));state.hintList=h("ul",{class:"import-hints"});section.append(h("h3",{text:tr("stakeout.import_hints_title")}),state.hintList);return section;}
function stakeoutRover(ctx){const frame=ctx.frame&&ctx.frame();return frame&&frame.usable&&frame.packet.position?[frame.packet.position.lat_e8,frame.packet.position.lon_e8]:null;}
function stakeoutImportRun(parent){const controller=new AbortController(),run={signal:controller.signal,end:()=>controller.abort(),token:0,preview:null,selection:new Set(),sending:false,setup:null,failure:null};if(parent.aborted)controller.abort();else parent.addEventListener("abort",()=>controller.abort(),{once:true,signal:controller.signal});return run;}
async function stakeoutImportChoose(run,file,setupRead,yieldStep){if(run.sending||run.signal.aborted)return "ended";const token=++run.token,alive=()=>!run.signal.aborted&&token===run.token;run.preview=null;run.selection=new Set();let text="";if(file&&file.size<=STAKEOUT_IMPORT.maxFileBytes){try{text=await file.text();}catch(_){text="";}}if(!alive())return "ended";if(setupRead){await setupRead;if(!alive())return "ended";}const work=stakeoutNormalization(text,file);let step;do{step=work.next();if(!step.done)await(yieldStep?yieldStep():new Promise(resolve=>setTimeout(resolve,0)));if(!alive()){work.return();return "ended";}}while(!step.done);run.preview=step.value;run.selection=run.preview.blocked?new Set():stakeoutDefaultSelection(run.preview);return run.preview.blocked?"blocked":"ready";}
function stakeoutImportBlock(run,overview,frameError){const count=run.selection.size;return run.sending?tr("ui.saving"):!overview?tr("stakeout.loading"):frameError?tr("stakeout.import_frame_error"):(overview.sets||[]).length>=((overview.limits&&overview.limits.sets)||4)?tr("stakeout.import_blocked_sets"):!run.preview?tr("stakeout.import_blocked_file"):run.preview.blocked?stakeoutBlockText(run.preview.blocked):count===0?tr("stakeout.import_blocked_none"):count>STAKEOUT_IMPORT.maxTargets?tr("stakeout.import_blocked_many"):null;}
async function stakeoutImportSend(ctx,run){if(run.sending||run.signal.aborted||!run.preview||run.preview.blocked)return "ended";const limit=(ctx.overview&&ctx.overview.limits&&ctx.overview.limits.import_bytes)||131072,fit=fitImportPackage(run.preview,run.selection,ctx.project.id,limit);if(fit.error){run.failure={code:"import_too_large",bytes:fit.bytes,limit};return "too_large";}run.sending=true;run.failure=null;try{await(await api.write("/api/stakeout/import","POST",fit.package,"application/json",60000,run.signal)).json();}catch(error){if(run.signal.aborted)return "ended";run.sending=false;if(error.notEmitted)return "ended";run.failure=error;if(error.code==="import_committed_response_failed")try{await ctx.refreshOverview();}catch(_){}return run.signal.aborted?"ended":"failed";}if(run.signal.aborted)return "ended";run.sending=false;showSuccess(tr("stakeout.import_done"));run.end();try{await ctx.refreshOverview();}catch(_){}return "imported";}
function openStakeoutImport(ctx){
if(ctx.signal.aborted)return null;if(ctx.importSheet?.open)return ctx.importSheet;const run=stakeoutImportRun(ctx.signal),defaults=store.state.live&&store.state.live.measurement_defaults,setupRead=defaults&&typeof defaults==="object"?null:api.json("/api/field-setup",{signal:run.signal}).then(body=>{if(!run.signal.aborted)run.setup=body;},()=>{}),state={signal:run.signal,get selection(){return run.selection;},get sending(){return run.sending;},partNodes:[],frameFields:[],hintList:null,setup:null};
const previewSlot=h("div",{"data-part":"preview"}),failure=h("p",{class:"notice critical","data-import-error":"",role:"alert",hidden:true}),
zone=ui.dropZone({label:tr("stakeout.import_file"),accept:".geojson,.json,application/geo+json,application/json",signal:run.signal,onFile:async file=>{if(run.sending||run.signal.aborted)return;failure.hidden=true;replace(previewSlot);state.partNodes=[];state.frameFields=[];state.hintList=null;const choice=stakeoutImportChoose(run,file,setupRead);update();zone.update({file:{name:file.name,detail:tr("stakeout.import_checking"),state:"busy"}});const outcome=await choice;if(outcome==="ended")return;state.setup=run.setup;state.preview=run.preview;zone.update({file:{name:file.name,detail:run.preview.blocked?stakeoutBlockText(run.preview.blocked):tr("stakeout.import_checked",null,{count:run.preview.parts.reduce((n,part)=>n+stakeoutPartSize(part),0),parts:run.preview.parts.length}),state:run.preview.blocked?"fail":"ok"}});replace(previewSlot,stakeoutImportPreview({signal:run.signal},state,update));update();}}),
submit=ui.button("primary",{label:tr("stakeout.import_submit_plain"),signal:run.signal,disabled:true,reason:tr("stakeout.import_blocked_file"),onActivate:()=>{failure.hidden=true;const sending=stakeoutImportSend(ctx,run);update();sending.then(()=>{if(run.signal.aborted)return;if(run.failure){failure.textContent=run.failure.code==="import_too_large"?trText("stakeout.import_too_large",null,{bytes:run.failure.bytes,limit:run.failure.limit}):stakeoutErrorText(run.failure);failure.hidden=false;}update();});}}),
dialog=ui.sheet({title:tr("stakeout.import_title"),content:[zone,previewSlot,failure],actions:[submit],submit:null,signal:run.signal,className:"stakeout-import-sheet",onCreate:node=>{const close=node.close.bind(node);node.close=value=>{if(!run.sending||run.signal.aborted)close(value);};node.closeGuard=()=>!run.sending;node.addEventListener("cancel",event=>{if(run.sending)event.preventDefault();});node.addEventListener("close",()=>{run.end();if(ctx.importSheet===node)ctx.importSheet=null;},{once:true});}});
const update=()=>{if(run.signal.aborted)return;let frameError=false;if(run.preview&&!run.preview.blocked&&state.frameFields.length)try{Object.assign(run.preview,stakeoutFrameMetadata(...state.frameFields.map(field=>field.input.value),run.preview.projected));}catch(_){frameError=true;}const crs=previewSlot.querySelector("[data-import-crs]");if(crs)crs.textContent=run.preview.source.crs+" → "+(frameError?"—":run.preview.reference_frame||tr("ui.frame_unknown_key"));state.frameFields.forEach(field=>field.update({disabled:run.sending,reason:run.sending?tr("ui.saving"):null}));const block=stakeoutImportBlock(run,ctx.overview,frameError);submit.update({label:block?tr("stakeout.import_submit_plain"):tr("stakeout.import_submit",null,{count:run.selection.size}),disabled:!!block,reason:block});zone.update({disabled:run.sending,reason:run.sending?tr("ui.saving"):null});state.partNodes.forEach(node=>node.sync());if(state.hintList&&run.preview)replace(state.hintList,run.preview.hints.concat(stakeoutImportHints(run.preview,run.selection,stakeoutRover(ctx))).map(hint=>stakeoutHintItem(run.preview,hint)));};
ctx.importSheet=dialog;submit.dataset.action="submit";state.reason=zone.querySelector(".kit-reason")?.id;run.signal.addEventListener("abort",ctx.onOverview(update),{once:true});update();return dialog;
}
const STAKEOUT_POLL_MS=1000,STAKEOUT_POLL_TIMEOUT_MS=3000,STAKEOUT_FRAME_STALE_MS=4000,STAKEOUT_TICK_MS=250,STAKEOUT_TRACK=20;
const STAKEOUT_MAX_PART=500,STAKEOUT_MAX_SEQ=1000000;
const STAKEOUT_TID=/^(so-[0-9a-f]{8})\/([1-9]\d{0,2})\/([1-9]\d{0,6})$/;
const STAKEOUT_STATUSES=["open","confirmed","skipped","unknown"];
const STAKEOUT_CALM_CODES=["stakeout_busy","stakeout_write_uncertain"];
const STAKEOUT_IMPORT_CODES=["unsupported_geometry","crs_not_wgs84","coordinate_out_of_range","too_many_targets","already_imported","storage_reserve"];
function stakeoutSetIdOf(tid){const match=typeof tid==="string"&&STAKEOUT_TID.exec(tid);return match&&Number(match[2])<=STAKEOUT_MAX_PART&&Number(match[3])<=STAKEOUT_MAX_SEQ?match[1]:null;}
function stakeoutProgress(overview){return stakeoutProgressView(overview);}
function stakeoutConfirmedCount(progress,setId){const counts=progress&&progress.counts(setId);return counts&&Number.isInteger(counts.confirmed)?counts.confirmed:null;}
function stakeoutCounts(value){const keys=["confirmed","skipped","verified","manual"];return value&&typeof value==="object"&&keys.every(key=>Number.isInteger(value[key])&&value[key]>=0)?{confirmed:value.confirmed,skipped:value.skipped,verified:value.verified,manual:value.manual}:null;}
function stakeoutProgressFromOverview(overview){const o=overview||{},sets=Array.isArray(o.sets)?o.sets:[],withProgress=Boolean(o.progress&&typeof o.progress==="object"),known=new Map(sets.map(set=>[set.set_id,set]));return {status:()=>withProgress?"unknown":"open",mode:()=>null,gen:()=>withProgress?null:0,counts:setId=>{const set=known.get(setId);if(!set)return null;return withProgress?stakeoutCounts(set.progress):{confirmed:0,skipped:0,verified:0,manual:0};}};}
function stakeoutNormalStatus(status){return STAKEOUT_STATUSES.includes(status)?status:"unknown";}
function stakeoutStatusOf(progress,packet,tid){const target=packet&&packet.target;if(target&&typeof target==="object"&&target.tid===tid)return stakeoutNormalStatus(target.status);return stakeoutNormalStatus(progress?progress.status(tid):"unknown");}
function stakeoutSequence(sets,orders){const sequence=[];(sets||[]).forEach(set=>{if(!set||!Array.isArray(set.parts)||!Array.isArray(set.targets))return;const reversed=new Set((orders&&orders[set.set_id])||[]);set.parts.forEach((part,index)=>{const own=set.targets.filter(target=>target.part_id===part.part_id);if(reversed.has(index+1))own.reverse();own.forEach(target=>sequence.push({tid:target.tid,set_id:set.set_id,part_id:target.part_id,name:target.name,lat_e8:target.lat_e8,lon_e8:target.lon_e8,sub:["code","type","description"].map(key=>target.props&&target.props[key]).filter(value=>value!=null&&String(value).trim()).join(" · ")||(set.source?.filename==="/project-points"?stakeoutSourceName(set):part.name),reference_frame:set.reference_frame,reference_frame_epoch:set.reference_frame_epoch}));});});return sequence;}
function stakeoutNextTarget(sequence,currentTid,statusOf){const list=sequence||[],at=list.findIndex(item=>item.tid===currentTid),order=at<0?list:list.slice(at+1).concat(list.slice(0,at));const next=order.find(item=>statusOf(item.tid)==="open");return next?next.tid:null;}
function stakeoutCalmCode(error){return error&&error.status===503&&STAKEOUT_CALM_CODES.includes(error.code)?error.code:null;}
function stakeoutPacketCalm(packet){const reasons=packet&&packet.guidance&&packet.guidance.reasons;return Array.isArray(reasons)&&reasons.includes("write_uncertain")?"stakeout_write_uncertain":null;}
function stakeoutErrorText(error){const code=error&&error.code,path=error&&typeof error.path==="string"?error.path:null;let text=code&&STAKEOUT_IMPORT_CODES.includes(code)?tr("import."+code,""):"";if(!text&&code)text=tr("stakeout.error."+code,"");if(!text)text=error&&error.message?String(error.message):tr("state.failed");return path?text+" ("+path+")":text;}
function stakeoutPacketProblem(packet){const object=value=>value!==null&&typeof value==="object"&&!Array.isArray(value),count=value=>Number.isSafeInteger(value)&&value>=0;if(!object(packet))return "not_object";if(packet.schema!==1)return "schema";if(!count(packet.fix_seq)||!count(packet.fix_rev))return "sequence";if(typeof packet.stale!=="boolean")return "stale";if(!(packet.fix_age_ms===null||typeof packet.fix_age_ms==="number"&&Number.isFinite(packet.fix_age_ms)))return "fix_age";if(!(packet.position===null||object(packet.position)&&Number.isInteger(packet.position.lat_e8)&&Number.isInteger(packet.position.lon_e8)))return "position";if(!object(packet.gate)||typeof packet.gate.accepted!=="boolean"||!Array.isArray(packet.gate.reasons))return "gate";if(!object(packet.guidance)||typeof packet.guidance.state!=="string"||!Array.isArray(packet.guidance.reasons))return "guidance";if(!(packet.target===null||object(packet.target)&&typeof packet.target.tid==="string"))return "target";return null;}
function stakeoutFrame(prev,packet,receivedAt){const p=prev||{},seq=packet.fix_seq;let latch=p.staleSinceSeq==null?null:p.staleSinceSeq,restarted=false;if(p.lastSeq!=null&&seq<p.lastSeq){restarted=true;latch=null;}else if(p.lastSeq!=null&&p.receivedAt!=null&&receivedAt-p.receivedAt>STAKEOUT_FRAME_STALE_MS)latch=latch==null?p.lastSeq:Math.max(latch,p.lastSeq);if(packet.stale||packet.guidance.state==="no_position")latch=latch==null?seq:Math.max(latch,seq);return {packet,receivedAt,staleSinceSeq:latch,lastSeq:seq,usable:!packet.stale&&packet.position!==null&&(latch==null||seq>latch),restarted,rejected:null,rejectedCount:p.rejectedCount||0};}
function stakeoutRejectFrame(prev,code){const p=prev||{packet:null,receivedAt:null,staleSinceSeq:null,lastSeq:null,restarted:false,rejectedCount:0};return {...p,usable:false,restarted:false,rejected:code,rejectedCount:(p.rejectedCount||0)+1};}
function stakeoutFrameStale(frame,now){return !frame||!frame.usable||frame.receivedAt==null||now-frame.receivedAt>STAKEOUT_FRAME_STALE_MS;}
function stakeoutLiveDelta(previous,packet,restarted){const prev=previous||{},position=packet.position,base={fix_seq:packet.fix_seq,fix_rev:packet.fix_rev,fix_age_ms:packet.fix_age_ms,stale:packet.stale},corrections=packet.corrections&&typeof packet.corrections==="object"?packet.corrections:{};const current_fix=position?{lat_e8:position.lat_e8,lon_e8:position.lon_e8,alt_mm:position.alt_mm,qual:position.qual,fix_status_text:position.fix_status_text,sats:position.sats,hdop:position.hdop,correction_age_sec:position.correction_age_sec,receiver_accuracy:{horizontal_sigma_m:position.gst_h_sigma_m,altitude_sigma_m:position.gst_v_sigma_m},...(Number.isSafeInteger(position.accuracy_age_ms)?{accuracy_age_ms:position.accuracy_age_ms}:{}),...base}:{qual:0,fix_status_text:"NO_FIX",...base};const delta={current_fix,current_quality:{accepted:packet.gate.accepted,reasons:packet.gate.reasons.filter(reason=>reason!=="fix_stale"&&reason!=="corrections_missing"),limits:prev.current_quality&&prev.current_quality.limits},rtcm:{...(prev.rtcm||{}),epoch_age_sec:corrections.rtcm_age_sec==null?null:corrections.rtcm_age_sec},network:{...(prev.network||{}),ntrip_state:corrections.ntrip_state}};if(restarted){const system={...(prev.system||{})};delete system.uptime_sec;delta.system=system;}return delta;}
function resetFixLatchAfterRestart(){staleSinceSeq=null;freshnessUptime=null;}
function acceptStakeoutPacket(packet,receivedAt,restarted){connectionState={label:"Connected",state:"ok"};if(restarted){resetFixLatchAfterRestart();fixHistoryReset();liveHoldReset();}const live={...(store.state.live||{}),...stakeoutLiveDelta(store.state.live,packet,restarted)};invalidateLive();store.set({live});updateGlobalStatus(live);return live;}
function acceptStakeoutCalm(code){connectionState={label:"Connected",state:"ok"};if(store.state.live)updateGlobalStatus(store.state.live);return code;}
function ingestStakeoutPacket(state,packet,receivedAt,local){const problem=stakeoutPacketProblem(packet);if(problem)return stakeoutRejectFrame(state,problem);const frame=stakeoutFrame(state,packet,receivedAt);if(!local)acceptStakeoutPacket(packet,receivedAt,frame.restarted);return frame;}
function createStakeoutPoll(options){const o=options,fetchPacket=o.fetch||(signal=>api.json("/api/stakeout/live",{signal,timeout:STAKEOUT_POLL_TIMEOUT_MS})),now=o.now||(()=>performance.now()),setTimer=o.setTimer||((fn,ms)=>setTimeout(fn,ms)),clearTimer=o.clearTimer||(id=>clearTimeout(id));let timer=null,busy=false,stopped=true,generation=0;const live=()=>!stopped&&!o.signal.aborted,schedule=()=>{if(live()&&timer===null&&!busy)timer=setTimer(tick,o.every||STAKEOUT_POLL_MS);},tick=()=>{timer=null;if(!live()||busy)return;if(typeof document!=="undefined"&&document.hidden||restartHoldActive()||o.paused&&o.paused())return schedule();busy=true;const own=generation;let request;try{request=Promise.resolve(fetchPacket(o.signal));}catch(error){request=Promise.reject(error);}request.then(packet=>{if(own===generation&&live())o.accept(packet,now());},error=>{if(own!==generation||!live())return;const code=stakeoutCalmCode(error);if(code)o.calm(code,now());else if(!error||error.name!=="AbortError")o.fail(error);}).finally(()=>{busy=false;schedule();});},stop=()=>{stopped=true;generation++;if(timer!==null)clearTimer(timer);timer=null;};o.signal.addEventListener("abort",stop,{once:true});return {start(){if(!stopped||o.signal.aborted)return;stopped=false;generation++;tick();},stop,running:()=>live()};}
function createStakeoutTicker(signal,tick,options){const o=options||{},every=o.setInterval||((fn,ms)=>setInterval(fn,ms)),clear=o.clearInterval||(id=>clearInterval(id)),now=o.now||(()=>performance.now());let id=null;const stop=()=>{if(id!==null)clear(id);id=null;};if(signal.aborted)return {stop};id=every(()=>{if(signal.aborted)return stop();if(typeof document!=="undefined"&&document.hidden)return;tick(now());},STAKEOUT_TICK_MS);signal.addEventListener("abort",stop,{once:true});return {stop};}
const stakeoutSetCache=new Map();
async function loadStakeoutOverview(projectId,signal){let overview;try{overview=await api.json("/api/stakeout?project_id="+encodeURIComponent(projectId),{signal,timeout:PROJECT_READ_TIMEOUT});}catch(error){if(signal&&signal.aborted)return null;throw error;}if(signal&&signal.aborted)return null;overview.stakeout_progress=await loadStakeoutProgress(projectId,signal);return overview;}
function forgetStakeoutSets(projectId,setId){const prefix=projectId+"\n";for(const key of [...stakeoutSetCache.keys()])if(setId==null?!key.startsWith(prefix):key===prefix+setId)stakeoutSetCache.delete(key);}
async function loadStakeoutSet(projectId,summary,signal){if(!summary||summary.state!=="ok"){const error=new Error(tr("stakeout.error.set_damaged"));error.code="set_damaged";error.status=409;throw error;}forgetStakeoutSets(projectId);const key=projectId+"\n"+summary.set_id,hit=stakeoutSetCache.get(key);if(hit&&hit.imported_at===summary.imported_at)return hit.promise;const entry={imported_at:summary.imported_at,promise:api.json("/api/stakeout?project_id="+encodeURIComponent(projectId)+"&set_id="+encodeURIComponent(summary.set_id),{signal,timeout:PROJECT_READ_TIMEOUT})};stakeoutSetCache.set(key,entry);entry.promise.catch(()=>{if(stakeoutSetCache.get(key)===entry)stakeoutSetCache.delete(key);});return entry.promise;}
async function stakeoutAction(payload,signal){return api.post("/api/stakeout",payload,{signal});}
function stakeoutSetCounts(sequence,progress,setIds,total){const statuses=sequence?sequence.map(item=>progress.status(item.tid)):null,count=value=>statuses.filter(status=>status===value).length,targets=total===undefined?(sequence?sequence.length:null):total,counts=(setIds||[]).map(id=>progress.counts(id)),known=counts.length&&counts.every(Boolean),sum=key=>counts.reduce((n,item)=>n+item[key],0);if(known){const confirmed=sum("confirmed"),skipped=sum("skipped"),open=total!==undefined?(targets==null?null:Math.max(0,targets-confirmed-skipped)):(statuses?count("open"):null);return {targets,open,confirmed,skipped,verified:sum("verified"),manual:sum("manual"),unknown:targets==null||open==null?null:Math.max(0,targets-open-confirmed-skipped)};}if(statuses&&statuses.length===targets&&!statuses.includes("unknown")){const modes=sequence.filter(item=>progress.status(item.tid)==="confirmed").map(item=>progress.mode(item.tid)),knownModes=modes.every(mode=>mode==="verified"||mode==="manual");return {targets,open:count("open"),confirmed:count("confirmed"),skipped:count("skipped"),verified:knownModes?modes.filter(mode=>mode==="verified").length:null,manual:knownModes?modes.filter(mode=>mode==="manual").length:null,unknown:0};}return {targets,open:total===undefined&&statuses?count("open"):null,confirmed:null,skipped:null,verified:null,manual:null,unknown:targets==null?null:targets-(statuses?statuses.length-count("unknown"):0)};}
function stakeoutSettingsError(values){const tolerance=Number(values&&values.tolerance_m),fine=Number(values&&values.fine_radius_m),blank=value=>value===""||value==null||typeof value==="string"&&!value.trim();if(blank(values&&values.tolerance_m)||!Number.isFinite(tolerance)||tolerance<.02||tolerance>5)return tr("stakeout.settings_tolerance_range","");if(blank(values&&values.fine_radius_m)||!Number.isFinite(fine)||fine<1||fine>50)return tr("stakeout.settings_fine_range","");if(!(tolerance<fine))return tr("stakeout.settings_pair","");return null;}
function stakeoutCalmNotice(code){const node=h("div",{class:"notice warn stakeout-calm-notice","data-notice":"stakeout-calm","data-code":code,role:"status"},h("span",{class:"stakeout-symbol","aria-hidden":"true",text:"⏸"}),h("span",{text:code==="stakeout_busy"?tr("stakeout.calm.stakeout_busy"):tr("stakeout.calm.stakeout_write_uncertain")}));return node;}
function createStakeoutContext(route,signal,project,tracking,sub){const subscribers=new Set(),refreshers=new Set(),calm={live:null,overview:null};let frame=null,pending=null,queued=null;const page=h("div",{class:"stakeout-page","data-view":sub.kind}),calmSlot=h("div",{class:"stakeout-calm-slot"});page.append(calmSlot);const ctx={route,signal,project,tracking,sub,page,overview:null,progress:stakeoutProgress(null),active:tracking.active_project_id===project.id,sets:null,sequence:null,setsState:"loading",frame:()=>frame,subscribe(fn){subscribers.add(fn);return()=>subscribers.delete(fn);},onOverview(fn){refreshers.add(fn);return()=>refreshers.delete(fn);},notify(reason,now){if(signal.aborted)return;const at=now==null?performance.now():now;for(const fn of [...subscribers])fn(frame,at,reason);},calmCode:()=>Object.values(calm).includes(STAKEOUT_CALM_CODES[1])?STAKEOUT_CALM_CODES[1]:calm.live||calm.overview||calm.select,calm(code,source){const before=ctx.calmCode();calm[source||"live"]=STAKEOUT_CALM_CODES.includes(code)?code:null;const shown=ctx.calmCode();if(shown===before)return;if(signal.aborted)return;replace(calmSlot,shown?stakeoutCalmNotice(shown):[]);ctx.notify("calm");},setOverview(overview){ctx.setsState="loading";ctx.overview=overview;ctx.progress=stakeoutProgress(overview);ctx.calm(overview&&overview.progress&&overview.progress.write_uncertain===true?"stakeout_write_uncertain":null,"overview");},refreshOverview(){if(pending){if(!queued){const again=()=>{queued=null;return ctx.refreshOverview();};queued=pending.then(again,again);}return queued;}pending=(async()=>{try{const next=await loadStakeoutOverview(project.id,signal);if(!next||signal.aborted)return false;ctx.setOverview(next);for(const fn of [...refreshers])await fn();ctx.notify("progress");return true;}catch(error){if(signal.aborted)return false;const code=stakeoutCalmCode(error);if(code){ctx.calm(code,"overview");return false;}throw error;}finally{pending=null;}})();return pending;},accept(packet,receivedAt,local){frame=ingestStakeoutPacket(frame,packet,receivedAt,local);if(!frame.rejected)ctx.calm(stakeoutPacketCalm(packet),"live");ctx.notify("packet",receivedAt);},calmAnswer(code,receivedAt){acceptStakeoutCalm(code);ctx.calm(code,"live");ctx.notify("calm",receivedAt);}};return ctx;}
async function loadStakeoutSets(ctx){if(ctx.signal.aborted)return null;const own=ctx.setLoad=(ctx.setLoad||0)+1,docs=[],summaries=(ctx.overview&&ctx.overview.sets)||[];ctx.setsState="loading";ctx.notify("sets");for(const summary of summaries){if(summary.state!=="ok")continue;try{const doc=await loadStakeoutSet(ctx.project.id,summary,ctx.signal);if(ctx.signal.aborted||own!==ctx.setLoad)return null;docs.push(doc);}catch(error){if(ctx.signal.aborted||own!==ctx.setLoad)return null;}}if(ctx.signal.aborted||own!==ctx.setLoad)return null;ctx.sets=docs;ctx.setsState=docs.length===summaries.length?"ready":"partial";stakeoutArrange(ctx);ctx.notify("sets");return docs;}
function stakeoutSettingsLine(settings){const s=settings||{};return tr("stakeout.settings_line","",{tolerance:s.tolerance_m==null?"—":fmt(s.tolerance_m,2),fine:s.fine_radius_m==null?"—":fmt(s.fine_radius_m,1)});}
const stakeoutOrders=new Map();
function stakeoutArrange(ctx,sort){const base=stakeoutSequence(ctx.sets,ctx.overview&&ctx.overview.session&&ctx.overview.session.orders),id=ctx.project.id;for(const key of stakeoutOrders.keys())if(key!==id)stakeoutOrders.delete(key);const state=stakeoutOrders.get(id)||{mode:"import",ids:[]};const frame=ctx.frame(),position=frame&&!stakeoutFrameStale(frame,performance.now())&&frame.packet.position;if(sort&&(ctx.setsState&&ctx.setsState!=="ready"||sort==="distance"&&!position))return ctx.sequence||base;if(sort)state.mode=sort;if(sort==="distance")base.sort((a,b)=>stakeoutDistance(position.lat_e8,position.lon_e8,a.lat_e8,a.lon_e8)-stakeoutDistance(position.lat_e8,position.lon_e8,b.lat_e8,b.lon_e8));else if(state.mode==="distance"){const rank=new Map(state.ids.map((tid,i)=>[tid,i]));base.sort((a,b)=>(rank.get(a.tid)??Infinity)-(rank.get(b.tid)??Infinity));}if(!ctx.setsState||ctx.setsState==="ready"){state.ids=base.map(row=>row.tid);stakeoutOrders.set(id,state);}ctx.sequence=base;return base;}
function stakeoutNextReason(ctx){return ctx.setsState==="loading"?tr("stakeout.list.loading_order",""):ctx.setsState==="partial"?tr("stakeout.list.unavailable_order",""):stakeoutProgressFailed(ctx.overview)?tr("stakeout.progress_failed",""):null;}
function stakeoutFrameText(set){return set.reference_frame?[set.reference_frame,set.reference_frame_epoch].filter(Boolean).join(" · "):tr("stakeout.list.frame_unknown","");}
async function openStakeoutSettings(ctx){const signal=ctx.signal;let initial;try{initial=await api.json("/api/stakeout/settings",{signal});}catch(error){if(!signal.aborted)showError(error);return;}if(signal.aborted)return;let busy=false,reset=0;const fields=[ui.field({label:tr("stakeout.settings_tolerance",""),name:"tolerance_m",type:"number",inputMode:"decimal",min:.02,max:5,step:.01,value:initial.values.tolerance_m,signal}),ui.field({label:tr("stakeout.settings_fine",""),name:"fine_radius_m",type:"number",inputMode:"decimal",min:1,max:50,step:.1,value:initial.values.fine_radius_m,signal})],error=h("p",{class:"notice critical",role:"alert","data-sheet-error":"",hidden:true}),defaults=ui.button("secondary",{label:tr("stakeout.list.defaults",""),signal,onActivate:()=>{fields.forEach(field=>field.update({value:initial.defaults[field.input.name],reset:++reset}));}}),save=ui.button("primary",{label:tr("stakeout.settings_save",""),signal,onActivate:async()=>{if(busy)return;const values=Object.fromEntries(fields.map(field=>[field.input.name,Number(field.input.value)])),problem=stakeoutSettingsError(values);if(problem){error.textContent=problem;error.hidden=false;return;}busy=true;dialog.querySelector(".sheet-actions button").disabled=true;error.hidden=true;defaults.update({disabled:true,reason:tr("stakeout.saving","")});fields.forEach(field=>field.update({disabled:true,reason:tr("stakeout.saving","")}));try{const answer=await api.put("/api/stakeout/settings",values,{signal});if(!signal.aborted){ctx.overview.settings=answer.values;ctx.notify("settings");busy=false;requestSheetClose(dialog);}}catch(failure){if(!signal.aborted){error.textContent=stakeoutErrorText(failure);error.hidden=false;}}finally{busy=false;if(!signal.aborted){dialog.querySelector(".sheet-actions button").disabled=false;defaults.update({disabled:false,reason:null});fields.forEach(field=>field.update({disabled:false,reason:null}));}}}}),dialog=ui.sheet({title:tr("stakeout.settings_title",""),description:tr("stakeout.list.settings_hint",""),content:[...fields,defaults,error],actions:[save],submit:null,signal,className:"stakeout-settings",onCreate:node=>{node.closeGuard=()=>!busy;node.addEventListener("cancel",event=>{if(busy)event.preventDefault();});}});save.dataset.action="save-settings";return dialog;}
function stakeoutStatusMark(status){const value=stakeoutNormalStatus(status);return {symbol:({open:"○",confirmed:"●",skipped:"◇",unknown:"?"})[value],text:tr("stakeout.status."+value,"")};}
function stakeoutTargetRows(sequence,statusOf,roverFrame,now){const rover=roverFrame&&!stakeoutFrameStale(roverFrame,now==null?performance.now():now)&&roverFrame.packet&&roverFrame.packet.position;return (sequence||[]).map(item=>{const status=stakeoutNormalStatus(statusOf(item.tid));return {...item,status,mark:stakeoutStatusMark(status),distance:rover?stakeoutDistance(rover.lat_e8,rover.lon_e8,item.lat_e8,item.lon_e8):null};});}
function stakeoutDistanceText(distance){return distance==null?"—":fmt(distance,distance<10?2:1)+" m";}
const STAKEOUT_LIST_POLL_MS=2000;
function stakeoutInstance(owner,remount){const work=new AbortController(),signal=work.signal,end=()=>work.abort(),restore=event=>{if(event.persisted&&signal.aborted&&!owner.aborted){removeEventListener("pageshow",restore);remount();}};if(owner.aborted){end();return signal;}owner.addEventListener("abort",end,{once:true,signal});addEventListener("pagehide",end,{once:true,signal});addEventListener("pageshow",restore,{signal:owner});return signal;}
function stakeoutExpiry(signal,refresh){let id=null;const clear=()=>{if(id!==null)clearTimeout(id);id=null;};signal.addEventListener("abort",clear,{once:true});return frame=>{clear();const now=performance.now();if(signal.aborted||stakeoutFrameStale(frame,now))return;id=setTimeout(()=>{id=null;if(!signal.aborted)refresh();},frame.receivedAt+STAKEOUT_FRAME_STALE_MS+1-now);};}
function stakeoutGuidePath(tid){return routeHash("measure-stakeout",{rest:tid?[tid]:[]});}
function stakeoutRowStatus(status){return {kind:status==="confirmed"?"ok":status==="skipped"?"off":status==="open"?"na":"warn",text:stakeoutStatusMark(status).text||status};}
function stakeoutRowValue(ctx,row){if(row.status!=="confirmed")return stakeoutDistanceText(row.distance);const deviation=ctx.progress.deviation&&ctx.progress.deviation(row.tid);return ctx.progress.mode(row.tid)==="manual"?tr("stakeout.list.manual"):"Δ "+stakeoutDistanceText(deviation&&deviation.dist_m);}
function stakeoutFrameBanner(ctx){const missing=(ctx.overview.sets||[]).filter(set=>!set.reference_frame).length;return missing?ui.callout("warn",tr("stakeout.list.frame_banner",null,{count:missing}),{signal:ctx.signal}):[];}
function stakeoutLeadReason(ctx,active,tid){return !active?tr("stakeout.list.lead_inactive"):stakeoutNextReason(ctx)||(tid?null:tr("stakeout.all_done"));}
function stakeoutSourceName(set){return set.source?.filename==="/project-points"?tr("stakeout.common.points_source"):set.source?.filename||set.set_id;}
function stakeoutCopyPointsControl(ctx,variant){
const {signal,project}=ctx;
if(!(project.point_count>0))return [];
const result=h("p",{role:"status",hidden:true}),say=text=>{result.hidden=!text;result.textContent=text;},
copy=ui.button(variant,{label:tr("stakeout.common.points_use"),signal,onActivate:async()=>{
if(ctx.copyPointsBusy||signal.aborted)return;
ctx.copyPointsBusy=true;say("");fieldSyncModeSwitch();
try{
const answer=await(await api.write("/api/stakeout","POST",{action:"use_project_points",project_id:project.id},"application/json",60000,signal)).json();
if(signal.aborted)return;
if(answer.targets>0){
showSuccess(answer.remaining?trText("stakeout.common.points_more",null,{count:answer.targets,remaining:answer.remaining}):trText("stakeout.common.points_done",null,{count:answer.targets}));
}else say(tr("stakeout.common.points_none"));
if(!await ctx.refreshOverview()&&!signal.aborted)say(tr("stakeout.common.points_refresh"));
}catch(error){
if(signal.aborted||error.notEmitted)return;
if(error.code==="import_committed_response_failed")try{if(await ctx.refreshOverview())return;}catch(_){}
if(!signal.aborted)say(error.status?stakeoutErrorText(error):tr("stakeout.common.points_retry"));
}finally{ctx.copyPointsBusy=false;if(!signal.aborted)fieldSyncModeSwitch();}
}});
copy.dataset.action="use-project-points";
return h("div",{},copy,result);
}
async function mountProjectTargets(host,project,tracking,page){
const signal=stakeoutInstance(page,()=>mountProjectTargets(host,project,tracking,page)),ctx=createStakeoutContext(null,signal,project,tracking,{kind:"targets"}),rows=new Map(),cards=new Map(),active=tracking.active_project_id===project.id,next=h("p",{class:"targets-next"}),bar=ui.progress({label:"—",value:0}),banner=h("div"),recovery=h("div");let tid=null,failed=null,framed=null;
const own=active?"primary":"secondary",lead=ui.button(own,{label:tr("stakeout.list.lead"),signal,disabled:true,reason:tr("stakeout.list.loading_order"),onActivate:()=>{if(tid&&!signal.aborted&&!stakeoutLeadReason(ctx,active,tid))shell.navigate(stakeoutGuidePath(tid));}}),
sort=ui.segmented({label:tr("stakeout.list.sort"),options:[],value:"import",signal,onChange:value=>{stakeoutArrange(ctx,value);refresh();}}),
tolerance=ui.button("text",{label:stakeoutSettingsLine(null),signal,disabled:true,reason:tr("stakeout.loading"),onActivate:()=>openStakeoutSettings(ctx)}),
list=h("div",{class:"stakeout-list","data-target-list":""}),sets=h("div",{class:"stakeout-sets","data-part":"sets"}),
empty=h("section",{class:"empty-state targets-empty",hidden:true},h("p",{text:tr("stakeout.no_sets")}),h("div",{class:"inline-actions"},stakeoutCopyPointsControl(ctx,own),ui.button(project.point_count>0?"secondary":own,{label:tr("stakeout.list.import_targets"),signal,onActivate:()=>openStakeoutImport(ctx)}))),
filled=h("div",{class:"targets-filled"},h("div",{class:"targets-head"},bar,next,lead),banner,recovery,h("div",{class:"targets-controls"},sort,tolerance),stakeoutCopyPointsControl(ctx,"secondary"),list,ui.sectionLabel(tr("stakeout.list.sets")),sets,h("div",{class:"inline-actions"},stakeoutExportEntry(project.id,signal),ui.button("secondary",{label:tr("stakeout.list.import_more"),signal,onActivate:()=>openStakeoutImport(ctx)})));
lead.dataset.action="guide";ctx.page.append(empty,filled);replace(host,ctx.page);
const refresh=(frame,now)=>{if(signal.aborted||!ctx.overview)return;const summaries=ctx.overview.sets||[],has=summaries.length>0,orderReason=stakeoutNextReason(ctx),fresh=!stakeoutFrameStale(ctx.frame(),now??performance.now()),mode=stakeoutOrders.get(project.id)?.mode||"import",sequence=ctx.sequence||[],statusOf=id=>stakeoutStatusOf(ctx.progress,ctx.frame()&&ctx.frame().packet,id),liveRows=stakeoutTargetRows(sequence,statusOf,ctx.frame(),now),total=summaries.every(set=>Number.isInteger(set.targets))?summaries.reduce((sum,set)=>sum+set.targets,0):null,totals=stakeoutSetCounts(ctx.sequence,ctx.progress,summaries.map(set=>set.set_id),total);
if(empty.hidden!==has)empty.hidden=has;if(filled.hidden!==!has)filled.hidden=!has;
const missing=stakeoutProgressFailed(ctx.overview);if(failed!==missing){failed=missing;replace(recovery,stakeoutOverviewProgressNotice(ctx));}
const frames=summaries.map(set=>!!set.reference_frame).join();if(framed!==frames){framed=frames;replace(banner,stakeoutFrameBanner(ctx));}
const done=(totals.confirmed??0)+(totals.skipped??0);bar.update({label:tr("stakeout.list.confirmed_count",null,{done:totals.confirmed==null?"—":done,total:totals.targets??"—"}),value:totals.targets?Math.round(done/totals.targets*100):0});
tid=orderReason?null:stakeoutNextTarget(sequence,null,statusOf);const target=liveRows.find(item=>item.tid===tid);next.textContent=target?trText("stakeout.list.next",null,{name:target.name,distance:stakeoutDistanceText(target.distance)}):"";const reason=stakeoutLeadReason(ctx,active,tid);lead.update({disabled:!!reason,reason});
tolerance.update({label:stakeoutSettingsLine(ctx.overview.settings),disabled:false,reason:null});
sort.update({value:mode,options:[{value:"import",label:tr("stakeout.list.import_order"),disabled:!!orderReason,reason:orderReason},{value:"distance",label:tr("stakeout.list.distance_order"),disabled:!!orderReason||!fresh,reason:orderReason||(!fresh?tr("stakeout.list.needs_position"):null)}]});
const alive=new Set(liveRows.map(row=>row.tid));for(const [id,node] of rows)if(!alive.has(id)){node.dispose();node.remove();rows.delete(id);}
liveRows.forEach((row,index)=>{const model={title:row.name,sub:row.sub||null,status:stakeoutRowStatus(row.status),value:stakeoutRowValue(ctx,row),signal};let node=rows.get(row.tid);if(!node){node=ui.listRow(active?{...model,href:"/#"+stakeoutGuidePath(row.tid)}:model);node.dataset.tid=row.tid;rows.set(row.tid,node);}else node.update(model);if(node.dataset.status!==row.status)node.dataset.status=row.status;if(list.children[index]!==node)list.insertBefore(node,list.children[index]||null);});expire(ctx.frame());},expire=stakeoutExpiry(signal,()=>refresh());
const reload=async()=>{await loadStakeoutSets(ctx);if(signal.aborted)return;const seen=new Set();for(const summary of ctx.overview.sets||[]){seen.add(summary.set_id);const doc=(ctx.sets||[]).find(set=>set.set_id===summary.set_id),key=JSON.stringify([summary,ctx.progress.counts(summary.set_id),ctx.overview.session&&ctx.overview.session.orders,!!doc]);let card=cards.get(summary.set_id);if(!card||card.key!==key){const node=stakeoutSetRow(ctx,summary,doc,reload);if(card)card.node.replaceWith(node);else sets.append(node);card={node,key};cards.set(summary.set_id,card);}}for(const [id,card] of cards)if(!seen.has(id)){card.node.remove();cards.delete(id);}refresh();};
const begin=async()=>{if(currentRoute().params.focus==="import"){history.replaceState(history.state,"",location.pathname+location.search+"#"+routeHash("project",{id:project.id,focus:"stakeout"}));openStakeoutImport(ctx);}stakeoutWatchProgress(ctx);ctx.subscribe(refresh);const first=ctx.onOverview(()=>{first();refresh();});ctx.onOverview(reload);
createStakeoutPoll({signal,every:STAKEOUT_LIST_POLL_MS,paused:()=>host.hidden||!host.isConnected,accept:(packet,at)=>ctx.accept(packet,at,1),calm:(code,at)=>ctx.calmAnswer(code,at),fail:()=>{}}).start();
let error=null;try{if(await ctx.refreshOverview()||signal.aborted)return;}catch(caught){if(signal.aborted)return;error=caught;}
replace(recovery,ui.callout("warn",error?stakeoutErrorText(error):tr("stakeout.calm_hint"),{signal,action:{label:tr("stakeout.retry_overview"),onActivate:()=>ctx.refreshOverview()}}));};
let begun=false;const shown=()=>{if(host.hidden||document.hidden||signal.aborted)return;if(begun)return ctx.refreshOverview().catch(()=>{});begun=true;return begin();},watch=new MutationObserver(shown);watch.observe(host,{attributes:true,attributeFilter:["hidden"]});document.addEventListener("visibilitychange",shown,{signal});signal.addEventListener("abort",()=>watch.disconnect(),{once:true});return shown();
}
function stakeoutSetRow(ctx,summary,doc,reload){
const signal=ctx.signal,confirmed=stakeoutConfirmedCount(ctx.progress,summary.set_id),error=h("p",{class:"notice critical","data-set-error":"",role:"alert",hidden:true}),fail=failure=>{error.textContent=stakeoutErrorText(failure);error.hidden=false;},content=[h("div",{class:"inline-actions"},...["geojson","csv"].map(format=>h("a",{class:"btn secondary",href:stakeoutExportHref(ctx.project.id,format,summary.set_id),download:"",textRaw:format==="csv"?"CSV":"GeoJSON"})),ui.button("danger",{label:tr("stakeout.delete"),signal,disabled:confirmed==null,reason:confirmed==null?tr("stakeout.delete_blocked_unknown"):null,onActivate:()=>deleteStakeoutSet(ctx,summary,fail)})),error];
if(doc)doc.parts.forEach((part,index)=>{const toggle=ui.switchRow({label:part.name,sub:tr("stakeout.reverse"),checked:((ctx.overview.session&&ctx.overview.session.orders||{})[doc.set_id]||[]).includes(index+1),signal,onChange:async reversed=>{try{await stakeoutAction({action:"set_order",part_id:part.part_id,reversed,project_id:ctx.project.id},signal);}catch(failure){if(signal.aborted||failure.notEmitted)return;toggle.update({checked:!reversed});fail(failure);}if(!signal.aborted)await ctx.refreshOverview();}});toggle.dataset.partId=part.part_id;content.push(toggle);});else if(summary.state==="ok")content.push(ui.button("secondary",{label:tr("stakeout.retry_set"),signal,onActivate:reload}));
const node=ui.disclosure({title:stakeoutSourceName(summary),sub:[tr("stakeout.set_targets",null,{count:summary.targets??"—"}),stakeoutFrameText(summary)].join(" · "),mark:summary.state==="ok"?null:"warn",content,signal});node.dataset.setId=summary.set_id;return node;
}
async function deleteStakeoutSet(ctx,summary,fail){const confirmed=stakeoutConfirmedCount(ctx.progress,summary.set_id);if(confirmed==null)return;const signal=ctx.signal,accepted=await ui.confirm({title:tr("stakeout.delete_title"),consequences:[stakeoutSourceName(summary),tr("stakeout.list.delete_count",null,{targets:summary.targets??"—",confirmed})],confirmLabel:tr("stakeout.delete"),danger:true,signal}).result;if(!accepted||signal.aborted)return;try{await stakeoutAction({action:"delete_set",set_id:summary.set_id,expected_confirmed:confirmed,project_id:ctx.project.id},signal);}catch(error){if(signal.aborted||error.notEmitted)return;if(error.code==="confirmed_changed")try{await ctx.refreshOverview();}catch(_){}if(!signal.aborted)fail(error);return;}if(signal.aborted)return;forgetStakeoutSets(ctx.project.id,summary.set_id);showSuccess(tr("stakeout.delete_done"));try{await ctx.refreshOverview();}catch(error){if(!signal.aborted)showError(error);}}
function stakeoutTargetRun(parent,tid){const controller=new AbortController(),run={tid,signal:controller.signal,end:()=>controller.abort(),busy:null,selected:false,selectedAt:null,refusal:null,result:null,undoBlocked:false};if(parent.aborted)controller.abort();else parent.addEventListener("abort",()=>controller.abort(),{once:true,signal:controller.signal});return run;}
async function stakeoutRunSelect(ctx,run,again){if(run.signal.aborted)return "ended";const session=ctx.overview&&ctx.overview.session;if(!again&&session&&session.target&&session.target.tid===run.tid){run.selected=true;run.selectedAt=performance.now();return "selected";}run.refusal=null;stakeoutRunBusy(ctx,run,"select");try{await stakeoutAction({action:"select_target",tid:run.tid,project_id:ctx.project.id},run.signal);}catch(error){if(run.signal.aborted||error.notEmitted)return "ended";if(error.code==="project_changed"&&!again){try{await ctx.refreshOverview();}catch(_){}if(run.signal.aborted)return "ended";return stakeoutRunSelect(ctx,run,true);}const calm=stakeoutCalmCode(error);if(calm)ctx.calm(calm,"select");else run.refusal=error;stakeoutRunBusy(ctx,run,null);return calm?"calm":"refused";}if(run.signal.aborted)return "ended";ctx.calm(null,"select");if(ctx.overview&&ctx.overview.session)ctx.overview.session.target={tid:run.tid};run.selected=true;run.selectedAt=performance.now();stakeoutRunBusy(ctx,run,null);return "selected";}
function stakeoutBusyText(run){return run.busy==="select"?tr("stakeout.guide.selecting"):tr("stakeout.saving");}
function stakeoutRunBusy(ctx,run,value){run.busy=value;ctx.notify("busy");fieldSyncModeSwitch();}
function stakeoutRunReady(ctx,run,now){const frame=ctx.frame(),packet=frame&&frame.packet;return !run.signal.aborted&&run.selected&&!run.busy&&!run.result&&stakeoutPositionFresh(frame,now,run.tid)&&packet.guidance.state==="ready"&&stakeoutStatusOf(ctx.progress,packet,run.tid)==="open"&&Number.isInteger(ctx.progress.gen(run.tid))&&!stakeoutLatched(ctx);}
function stakeoutLatched(ctx){return ctx.calmCode()==="stakeout_write_uncertain";}
function stakeoutRunMessage(run,result){if(run.signal.aborted||!result)return;const o=result.outcome;if(o==="saved")showSuccess(tr("stakeout.saved"));else if(o==="changed")showFeedback({key:"action",kind:"warn",text:tr("stakeout.changed")});else if(o==="refused")showFeedback({key:"action",kind:"critical",text:stakeoutActionErrorText(result.error)});else if(o==="unconfirmed")showFeedback({key:"action",kind:"warn",text:tr("stakeout.unconfirmed")});}
async function stakeoutRunCommand(ctx,run,action,note,options){
if(run.busy||run.signal.aborted)return null;const gen=ctx.progress.gen(run.tid),now=performance.now(),open=stakeoutStatusOf(ctx.progress,ctx.frame()&&ctx.frame().packet,run.tid)==="open";if(!Number.isInteger(gen)||stakeoutLatched(ctx)||(action==="reopen"?open:!open)||action==="confirm"&&!stakeoutRunReady(ctx,run,now)||action==="found"&&!stakeoutPositionFresh(ctx.frame(),now,run.tid))return null;const body={action:action==="found"||action==="unmeasured"?"confirm":action,project_id:ctx.project.id,tid:run.tid,cmd:stakeoutCommandId(),expect_gen:gen};if(action==="confirm")body.mode="verified";if(action==="found"){body.mode="manual";if(note)body.note=note;}if(action==="unmeasured"){body.mode="manual";body.record_position=false;}
stakeoutRunBusy(ctx,run,action);const result=await stakeoutCommand(body,{signal:run.signal,sleep:options&&options.sleep});if(run.signal.aborted)return result;stakeoutRunBusy(ctx,run,null);
if(result.outcome==="saved"){const saved=body.action==="confirm"?stakeoutStoredResult(result.answer,body):null;if(saved){run.result={...saved,cmd:body.cmd};run.undoBlocked=false;}else if(body.action==="reopen")run.result=null;}
stakeoutRunMessage(run,result);ctx.notify("command");if(result.outcome!=="not_sent")try{await ctx.refreshOverview();}catch(error){if(!run.signal.aborted)showError(error);}return result;
}
async function stakeoutUndoPoint(expect,signal){if(reactivationRun)throw Object.assign(new Error(tr("ui.reactivation_busy")),{status:409,code:"reactivation_busy"});const result=await api.post("/api/tracking",{action:"undo",expect},{signal});return signal.aborted?null:applyTrackingMutation(result);}
async function stakeoutRunUndo(ctx,run){
const result=run.result;if(!result||run.busy||run.signal.aborted||run.undoBlocked||stakeoutLatched(ctx))return null;stakeoutRunBusy(ctx,run,"undo");let outcome;try{if(result.point_id){const live=await fetchLiveOnce();if(run.signal.aborted||run.result!==result)outcome="ended";else{const candidate=live&&live.undo_candidate;if(!candidate||candidate.kind!=="asset"||candidate.feature_id!==result.point_id){run.undoBlocked=true;outcome="not_last";}else{await stakeoutUndoPoint(undoIdentity(candidate),run.signal);outcome=run.signal.aborted?"ended":"undone";}}}else{const done=await stakeoutCommand({action:"reopen",project_id:ctx.project.id,tid:run.tid,cmd:stakeoutCommandId(),expect_gen:result.gen},{signal:run.signal});outcome=done.outcome==="saved"?"undone":done.outcome;if(outcome!=="undone")stakeoutRunMessage(run,done);}}catch(error){outcome=run.signal.aborted?"ended":error.notEmitted?"not_sent":error.status==null?"unconfirmed":"refused";if(!run.signal.aborted&&outcome!=="not_sent")stakeoutRunMessage(run,{outcome,error});}finally{if(!run.signal.aborted)stakeoutRunBusy(ctx,run,null);}
if(run.signal.aborted)return "ended";if(outcome==="undone"){if(run.result===result)run.result=null;showSuccess(tr("stakeout.guide.undone"));}ctx.notify("command");if(outcome!=="not_sent"&&outcome!=="not_last")try{await ctx.refreshOverview();}catch(_){}return outcome;
}
let stakeoutModeNow=null;
const stakeoutFieldProvider={id:"stakeout",liveDemand:"stakeout",available:(live,project)=>fieldStakeoutAvailable(project),busy:()=>stakeoutModeNow?.ctx?.copyPointsBusy?tr("ui.saving"):stakeoutModeNow?.run?.busy?stakeoutBusyText(stakeoutModeNow.run):null,mount:mountStakeoutMode};
registerFieldMode(stakeoutFieldProvider);VIEW_MOUNTS["measure-stakeout"]=VIEW_MOUNTS.measure;
async function mountStakeoutMode(slots){
const signal=stakeoutInstance(slots.signal,()=>mountStakeoutMode({...slots,route:currentRoute()})),mode={slots,signal,run:null,view:null,ctx:null};stakeoutModeNow=mode;signal.addEventListener("abort",()=>{if(stakeoutModeNow===mode)stakeoutModeNow=null;fieldSyncModeSwitch();},{once:true});replace(slots.lead,skeleton(tr("stakeout.loading")));
let tracking;try{tracking=await api.json("/api/tracking",{signal,timeout:PROJECT_READ_TIMEOUT});}catch(error){if(!signal.aborted)stakeoutModeProblem(mode,stakeoutErrorText(error));return;}if(signal.aborted)return;
const project=(tracking.projects||[]).find(item=>item.id===tracking.active_project_id);if(!project)return stakeoutModeProblem(mode,tr("field.mode_no_project"));
forgetStakeoutSets(project.id);const ctx=mode.ctx=createStakeoutContext(slots.route,signal,project,tracking,{kind:"mode"});stakeoutWatchProgress(ctx);
const poll=createStakeoutPoll({signal,accept:(packet,at)=>ctx.accept(packet,at),calm:(code,at)=>ctx.calmAnswer(code,at),fail:error=>{if(!signal.aborted&&(!error||error.name!=="AbortError"))setConnection(navigator.onLine?"Device unreachable":"Offline — waiting","error");}});createStakeoutTicker(signal,now=>ctx.notify("tick",now));poll.start();
const load=async()=>{replace(slots.lead,skeleton(tr("stakeout.loading")));let failure=null;try{if(!await ctx.refreshOverview())failure=stakeoutCalmText(ctx.calmCode());}catch(error){failure=stakeoutErrorText(error);}if(signal.aborted)return;if(failure)return stakeoutModeProblem(mode,failure,load);await loadStakeoutSets(ctx);if(signal.aborted)return;
mode.view=stakeoutModeView(mode);ctx.subscribe((frame,now,reason)=>mode.view.update(reason,now));ctx.onOverview(()=>loadStakeoutSets(ctx));
const wanted=(slots.route.params.rest||[])[0],statusOf=tid=>stakeoutStatusOf(ctx.progress,ctx.frame()&&ctx.frame().packet,tid),own=!wanted||(ctx.sequence||[]).some(row=>row.tid===wanted),note=own?null:tr("stakeout.guide.foreign_target"),
choose=()=>{if(mode.run||signal.aborted)return;const session=ctx.overview.session&&ctx.overview.session.target&&ctx.overview.session.target.tid,tid=wanted&&own?wanted:session&&statusOf(session)==="open"?session:stakeoutNextTarget(ctx.sequence,null,statusOf);if(tid)return stakeoutShowTarget(mode,tid,note);if(note)mode.view.notice(note);mode.view.done(stakeoutNextReason(ctx));};
ctx.subscribe((frame,now,reason)=>{if(reason==="progress")choose();});choose();};load();
}
async function stakeoutShowTarget(mode,tid,note){if(mode.signal.aborted)return null;if(mode.run)mode.run.end();const run=mode.run=stakeoutTargetRun(mode.signal,tid);fieldSyncModeSwitch();mode.view.target(run,note);shell.replaceMount(stakeoutGuidePath(tid),mode.slots.routeSignal,{beforeWrite:()=>!run.signal.aborted});const outcome=await stakeoutRunSelect(mode.ctx,run);if(!run.signal.aborted)mode.view.selected(run,outcome);return run;}
function stakeoutModeProblem(mode,text,retry){if(mode.signal.aborted)return;const again=retry?ui.button("secondary",{label:tr("stakeout.retry_overview"),signal:mode.signal,onActivate:retry}):[];if(retry)again.dataset.action="retry-overview";replace(mode.slots.lead,h("section",{class:"empty-state","data-problem":""},h("p",{textRaw:text}),again,h("a",{class:"btn secondary",href:"/#projects",text:tr("app.projects")})));mode.slots.actions(null);}
const STAKEOUT_COMMAND_ATTEMPTS=3,STAKEOUT_RETRY_PAUSE_MS=1000;
function stakeoutCommandId(){return Array.from(crypto.getRandomValues(new Uint8Array(8)),byte=>byte.toString(16).padStart(2,"0")).join("");}
function stakeoutCommandRetryable(error){if(!error)return false;if(error.name==="TimeoutError")return true;if(error.status==null)return error.name!=="AbortError"&&error.message!=="Session expired";return error.status===409&&error.code==="storage_busy"||error.status===503&&error.code==="stakeout_busy";}
async function stakeoutCommand(payload,options){const o=options||{},signal=o.signal,request=o.request||(body=>stakeoutAction(body,signal)),attempts=o.attempts||STAKEOUT_COMMAND_ATTEMPTS,sleep=o.sleep||(ms=>new Promise(resolve=>setTimeout(resolve,ms))),left=()=>Boolean(signal&&signal.aborted);let error=null;for(let attempt=1;attempt<=attempts;attempt++){if(attempt>1){await sleep(STAKEOUT_RETRY_PAUSE_MS);if(left())return {outcome:"unconfirmed",error,left:true};}try{const answer=await request(payload);return {outcome:answer&&answer.persisted===true?"saved":"refused",answer,left:left()};}catch(failure){if(failure&&failure.notEmitted)return attempt===1?{outcome:"not_sent",error:failure,left:left()}:{outcome:"unconfirmed",error,left:left()};error=failure;if(failure&&failure.status===409&&failure.code==="target_changed")return {outcome:"changed",error,left:left()};if(!stakeoutCommandRetryable(failure))return {outcome:"refused",error,left:left()};if(left())return {outcome:"unconfirmed",error,left:true};}}return {outcome:"unconfirmed",error,left:left()};}
async function loadStakeoutProgress(projectId,signal){try{const list=await api.json("/api/stakeout/progress?project_id="+encodeURIComponent(projectId),{signal,timeout:PROJECT_READ_TIMEOUT});return list&&typeof list==="object"&&Array.isArray(list.states)&&list.project_id===projectId?list:null;}catch(error){return null;}}
function stakeoutProgressView(overview){const o=overview||{},base=stakeoutProgressFromOverview(o),list=o.stakeout_progress;if(!(o.progress&&typeof o.progress==="object"))return base;if(!list||!Array.isArray(list.states))return {status:()=>"unknown",mode:()=>null,gen:()=>null,counts:base.counts};const rows=new Map(),floors=list.floors&&typeof list.floors==="object"?list.floors:{},counts=list.counts&&typeof list.counts==="object"?list.counts:{},generation=value=>Number.isSafeInteger(value)&&value>=0;list.states.forEach(row=>{if(Array.isArray(row)&&typeof row[0]==="string")rows.set(row[0],row);});const status=tid=>{const row=rows.get(tid);if(row)return generation(row[2])?stakeoutNormalStatus(row[1]):"unknown";return stakeoutSetIdOf(tid)?"open":"unknown";};return {status,mode:tid=>{const row=rows.get(tid);return row&&status(tid)==="confirmed"&&(row[3]==="verified"||row[3]==="manual")?row[3]:null;},gen:tid=>{if(status(tid)==="unknown")return null;const row=rows.get(tid),floor=floors[stakeoutSetIdOf(tid)];return row?row[2]:generation(floor)?floor:0;},deviation:tid=>{const row=rows.get(tid);return row&&status(tid)==="confirmed"&&row[4]!=null&&row.length>=8&&row.slice(5,8).every(Number.isFinite)?{dist_m:row[5],dn_m:row[6],de_m:row[7]}:null;},counts:setId=>stakeoutCounts(counts[setId])||base.counts(setId)};}
const STAKEOUT_PROGRESS_RETRY_MS=10000;
function stakeoutProgressFailed(overview){return Boolean(overview&&overview.progress&&typeof overview.progress==="object"&&!(overview.stakeout_progress&&Array.isArray(overview.stakeout_progress.states)));}
function stakeoutProgressNotice(reload){const button=h("button",{type:"button",class:"btn secondary","data-action":"reload-progress",text:tr("stakeout.retry_overview")});button.addEventListener("click",async()=>{if(button.disabled)return;button.disabled=true;try{await reload();}catch(error){}finally{button.disabled=false;}});return h("div",{class:"notice warn","data-notice":"stakeout-progress",role:"status"},h("p",{text:tr("stakeout.progress_failed")}),button);}
function stakeoutOverviewProgressNotice(ctx){return stakeoutProgressFailed(ctx.overview)?stakeoutProgressNotice(()=>ctx.refreshOverview()):[];}
function stakeoutWatchProgress(ctx,options){const o=options||{},hidden=o.hidden||(()=>typeof document!=="undefined"&&Boolean(document.hidden));let last=null,busy=false;return ctx.subscribe((frame,now,reason)=>{if(reason!=="packet"||busy||ctx.signal.aborted||!frame||frame.rejected||!stakeoutProgressFailed(ctx.overview)||hidden())return;if(last!==null&&now-last<STAKEOUT_PROGRESS_RETRY_MS)return;last=now;busy=true;let run;try{run=Promise.resolve(ctx.refreshOverview());}catch(error){run=Promise.resolve();}run.catch(()=>{}).finally(()=>{busy=false;});});}
function stakeoutActionErrorText(error){const code=error&&error.code,own=code?tr("stakeout.error."+code,""):"",reasons=error&&Array.isArray(error.reasons)?error.reasons.map(reason=>tr("stakeout.reason."+reason,"")).filter(Boolean).slice(0,3):[];return [own||stakeoutErrorText(error)].concat(reasons).join(" · ");}
function stakeoutExportHref(projectId,format,setId){return "/api/stakeout/export?project_id="+encodeURIComponent(projectId)+"&format="+format+(setId?"&set_id="+encodeURIComponent(setId):"");}
function stakeoutExportEntry(projectId,signal){const button=ui.button("secondary",{label:tr("stakeout.export",""),signal,onActivate:()=>openStakeoutExport(projectId,signal)});button.dataset.action="stakeout-export";return button;}
function openStakeoutExport(projectId,signal){return ui.sheet({title:tr("stakeout.export"),description:tr("stakeout.export_hint",""),submit:null,signal,className:"stakeout-export-sheet",content:["geojson","csv"].map(format=>h("a",{class:"btn secondary",href:stakeoutExportHref(projectId,format),download:"","data-export":format,text:tr("stakeout.export_"+format,format)}))});}
function stakeoutArchiveMark(item){return item&&item.stakeout_data===true?h("small",{class:"archive-stakeout"},h("span",{class:"stakeout-symbol","aria-hidden":"true",textRaw:"◎"}),h("span",{text:" "+tr("archive.stakeout_data")})):null;}
fieldSetupTrackEntry();addEventListener("popstate",fieldSetupTrackEntry,{capture:true});addEventListener("hashchange",fieldSetupTrackEntry,{capture:true});
addEventListener("hashchange",()=>renderRoute());addEventListener("offline",()=>{++requestSerial;clearInterval(pollTimer);liveSource.stop();if(activeController)activeController.abort();setConnection("Offline — waiting","error");});addEventListener("online",()=>{sessionSurvey.resetConnection();resetProjectTargetConnection();setConnection("Connection restored","warn");renderRoute();});
document.addEventListener("visibilitychange",()=>{
syncWakeLock();
const operation=storageOperation();
const keepRoute=exportSheetOpen()||operation.kind==="restore"&&operation.phase==="asking";
if(document.hidden){
clearInterval(pollTimer);
liveSource.stop();
if(activeController&&!keepRoute)activeController.abort();
}else{
startPolling();
if(!keepRoute)renderRoute();
}
});
document.addEventListener("rtk-language-change",()=>{replace($("desktop-nav"),navigation());replace($("mobile-nav"),navigation());headerSignOut();displayLanguageRender();});
$("live-state").addEventListener("click",()=>shell.navigate("measure/why"));
main.addEventListener("click",event=>{if(event.target.closest&&event.target.closest(".map-point,.point-row"))setTimeout(()=>main.querySelector(".point-card")?.scrollIntoView({behavior:"smooth",block:"nearest"}),0);});
document.addEventListener("click",event=>{const link=event.target.closest&&event.target.closest('a[href^="/#"]');if(link&&typeof fieldSetupLink==="function"&&fieldSetupLink(link.href))event.preventDefault();});
document.addEventListener("click",async event=>{const link=event.target.closest&&event.target.closest('a[href^="/#"]'),form=main.querySelector('.configuration-layout[data-dirty="true"]');if(!link||!form)return;event.preventDefault();const accepted=await modal({title:"Discard unsaved changes?",description:"The Wi-Fi and NTRIP values on this page have not been saved.",submit:"Discard changes",danger:true});if(accepted){form.dataset.dirty="false";location.href=link.href;}});addEventListener("beforeunload",event=>{if(main.querySelector('.configuration-layout[data-dirty="true"]')||typeof fieldSetupDirtyGuard==="function"&&fieldSetupDirtyGuard()){event.preventDefault();event.returnValue="";}});
headerSignOut();canonicalizeRoute();resumeRestartWatch();renderRoute();$("app").setAttribute("aria-busy","false");
noteLiveAttempt();setInterval(()=>tickFreshness(),1000);document.addEventListener("visibilitychange",()=>{if(!document.hidden){noteLiveAttempt(undefined,true);quietAnnouncements();}});
})();
