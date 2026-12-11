// SPDX-License-Identifier: AGPL-3.0-only
const tr=(key,fallback,values)=>{const i18n=globalThis.RtkI18n,translated=i18n?i18n.t(key,values):key;return translated===key?fallback??key:translated;};
// tr() for textContent and attributes (#91): RtkI18n.t escapes values for HTML, so the template is filled here with the raw values.
const trText=(key,fallback,values)=>tr(key,fallback).replace(/\{(\w+)\}/g,(match,name)=>Object.prototype.hasOwnProperty.call(values,name)?String(values[name]):match);
// Z1d: the build drops the English fallbacks, so a missing i18n.js shows keys; say why in the persistent shell slot.
if(!globalThis.RtkI18n){const n=$("i18n-missing");if(n)n.hidden=false;}
const V2_DE=globalThis.RtkI18n&&RtkI18n.v2de||{};
function localText(value){const source=value==null?"":String(value),i18n=globalThis.RtkI18n;return i18n&&(i18n.local?i18n.local(source):i18n.getLanguage()==="de"&&V2_DE[source])||source;}
const text=value=>document.createTextNode(localText(value));
// User data (names, notes, SSIDs, log lines) is shown verbatim: never run it through the dictionary.
const raw=value=>document.createTextNode(value==null?"":String(value));
function h(tag,attrs,...children){const node=document.createElement(tag);Object.entries(attrs||{}).forEach(([key,value])=>{if(value==null||(value===false&&!key.startsWith("aria-")))return;if(key==="class")node.className=value;else if(key==="text")node.textContent=localText(value);else if(key==="textRaw")node.textContent=value==null?"":String(value);else if(key.startsWith("on"))node.addEventListener(key.slice(2),value);else if(key in node&&key!=="form")node[key]=value;else node.setAttribute(key,value===true&&!key.startsWith("aria-")?"":String(value));});children.flat(Infinity).forEach(child=>node.append(child instanceof Node?child:text(child)));return node;}
const replace=(target,...children)=>target.replaceChildren(...children.flat(Infinity));
// Measurement numbers follow the language (decimal mark); one formatter per language and digit count.
const fmt=((cache)=>(value,digits=2)=>{if(value==null)return"—";const i18n=globalThis.RtkI18n,locale=i18n&&i18n.locale?i18n.locale():i18n&&i18n.getLanguage()==="de"?"de-DE":"en-US",key=locale+digits;return(cache[key]||(cache[key]=new Intl.NumberFormat(locale,{minimumFractionDigits:digits,maximumFractionDigits:digits,useGrouping:false}))).format(Number(value));})({});
// D9: relative age of a live value only (lists and details show absolute dates); invalid input -> "".
const formatAge=ms=>{if(!(Number.isFinite(ms)&&ms>=0))return"";const s=Math.floor(ms/1000),i=s<60?0:s<3600?1:2;return trText(["format.age_s","format.age_min","format.age_h"][i],["{n} s ago","{n} min ago","{n} h ago"][i],{n:Math.floor(s/[1,60,3600][i])});};
// D12 note of a held live value (contract R-7 with the kit): pure, never empty.
function heldValueAge(ageMs,{pendingGst=false}={}){return pendingGst?tr("format.held_gst","previous · waiting for GST"):trText("format.held","previous · {age}",{age:formatAge(ageMs)||formatAge(0)});}
// Device time (seconds since 2000-01-01 UTC) as the short local date; unsynchronised (<= 0) -> "—".
function deviceDateText(sec2000){if(!(Number.isFinite(sec2000)&&sec2000>0))return"—";const date=new Date((sec2000+946684800)*1e3);return globalThis.RtkI18n?RtkI18n.formatDate(date):[date.getFullYear(),date.getMonth()+1,date.getDate()].map(n=>String(n).padStart(2,"0")).join("-");}
// Decimal mark for an exact, preformatted number text (e8Text, mmText, gate limits); never for versions, IPs or dates.
// Empty, NaN or Infinity texts show the placeholder.
const decimalText=text=>{const value=text==null?"":String(text);return!value||/NaN|Infinity/.test(value)?"—":globalThis.RtkI18n&&RtkI18n.getLanguage()!=="en"?value.replace(/(\d)\.(?=\d)/g,"$1,"):value;};
function e8Text(value){const negative=value<0,digits=String(Math.abs(value)).padStart(9,"0");return`${negative?"-":""}${digits.slice(0,-8)}.${digits.slice(-8)}`;}
function coordText(e8,degrees){return Number.isSafeInteger(e8)?e8Text(e8):Number(degrees).toFixed(7);}
function coordToDeg(c){return[c[0]/1e8,c[1]/1e8,c[2]/1000];}
function mmText(mm){if(mm==null)return null;const negative=mm<0,abs=Math.abs(mm),metres=Math.floor(abs/1000);return`${negative?"-":""}${metres}.${String(abs%1000).padStart(3,"0")} m`;}
function recordedUtc(source){const text=source&&typeof source.recorded_at_utc==="string"&&source.recorded_at_utc?source.recorded_at_utc:null,unsynced=!!source&&source.clock_unsynced===true;return text==null&&!unsynced?null:{label:tr("ui.recorded_utc","Recorded (UTC)"),text,unsynced,warning:unsynced?tr("ui.clock_unsynced","Clock was not synchronised when this point was recorded"):null};}
function heightRows(point){const measurement=(point&&point.measurement)||{},coordinate=(point&&point.coordinate)||[],msl=coordinate.length>2&&coordinate[2]!=null?coordinate[2]:null,antenna=measurement.antenna_height_mm==null?null:measurement.antenna_height_mm,ground=msl==null||antenna==null?null:msl-antenna;return{rows:[{label:tr("ui.height_msl","Height (MSL, phase centre)"),value:mmText(msl)},{label:tr("ui.height_ellipsoid","Ellipsoid height"),value:mmText(measurement.alt_ellipsoid_mm)},{label:tr("ui.geoid_separation","Geoid separation"),value:mmText(measurement.geoid_sep_mm)},{label:tr("ui.antenna_height","Antenna height above the ground point"),value:mmText(antenna)},{label:tr("ui.ground_height","Ground height (MSL)"),value:mmText(ground)}],hint:antenna===0?tr("ui.antenna_height_zero","Antenna height configured as 0; the ground height equals the phase-centre height."):antenna==null?tr("ui.antenna_height_missing","No antenna height was recorded with this point (older firmware); no ground height."):null};}
function fixLonLat(fix){if(fix&&Number.isSafeInteger(fix.lat_e8)&&Number.isSafeInteger(fix.lon_e8))return[fix.lon_e8/1e8,fix.lat_e8/1e8];return fix&&Number.isFinite(fix.lat)&&Number.isFinite(fix.lon)?[fix.lon,fix.lat]:null;}
const fixLabel=fix=>({0:"NO FIX",1:"GPS FIX",2:"DGPS",4:"RTK FIXED",5:"RTK FLOAT"})[Number((fix||{}).qual)]||String((fix||{}).fix_status_text||"NO FIX").replaceAll("_"," ");
// RTCM ages only shade the display (warn from 5 s); red follows rtcm.stale, i.e. the device setting ntrip_max_epoch_age_sec, and the fallback mirrors its default.
// STORAGE_RESERVE_RATIO mirrors tracking.MIN_FLASH_RESERVE_PERCENT; the control tolerances are a repeatability tolerance of a control point, not a gate value.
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
// Deprecated (D9): lists use deviceDateText; removed with #116.
// The measurement method is a device value (#24-UI); drop the old browser-local copy once.
try{localStorage.removeItem("rtk-samples");}catch(_){}
const sampleLabel=count=>count==="quality"?localText("Until quality is OK"):count===1?tr("ui.sample_single","Instant measurement"):tr("ui.sample_avg","Average {count} samples",{count});
let keepAwake=localStorage.getItem("rtk-keep-awake")==="true",wakeLock=null,wakeRequest=null;
async function syncWakeLock(){
  if(wakeRequest)return wakeRequest;
  const wanted=()=>globalThis.isSecureContext&&navigator.wakeLock&&keepAwake&&!document.hidden,release=async lock=>{try{await lock.release();}catch(_){}};
  const task=(async()=>{if(wakeLock&&!wanted()){const old=wakeLock;wakeLock=null;await release(old);}while(wanted()&&!wakeLock){let next;try{next=await navigator.wakeLock.request("screen");}catch(_){break;}if(!wanted()){await release(next);continue;}wakeLock=next;next.addEventListener("release",()=>{if(wakeLock===next)wakeLock=null;});}})();
  wakeRequest=task;try{await task;}finally{if(wakeRequest===task)wakeRequest=null;}
}
