// SPDX-License-Identifier: AGPL-3.0-only

// Fix freshness: a stale position stays locked until a larger fix_seq arrives. Delayed or reordered
// responses never clear or lower the latch; only a device reboot (the live uptime drops by more than a
// reordering could explain, 10 s) restarts fix_seq and resets it. boot_count is zeroed after boot and unusable.
let staleSinceSeq=null,freshnessUptime=null,liveAt=null,liveFixSeen=null,liveSince=null;
function fixIsUsable(fix){return Boolean(fix&&!fix.stale&&(staleSinceSeq==null||fix.fix_seq>staleSinceSeq));}
function fixIsStale(fix){return Boolean(fix)&&!fixIsUsable(fix);}
// Measurement approval = the gate accepts the epoch and the position is fresh. Survey lines need it, route recording does not.
function measurementApproved(live){return Boolean((live&&live.current_quality||{}).accepted)&&fixIsUsable(live&&live.current_fix);}
function startLineVerdict(live,mode){if(measurementApproved(live))return null;return mode==="route"?{blocked:false,text:tr("ui.route_without_approval","Route recording is possible without measurement approval.")}:{blocked:true,text:tr("ui.start_line_survey_blocked","Survey lines need measurement approval. Choose Route to record without it.")};}
function staleText(fix){const seconds=fix.fix_age_ms==null?"—":Math.round(fix.fix_age_ms/1000);return tr("ui.fix_stale","Position outdated for {seconds} s",{seconds}).replace("{seconds}",seconds);}
function ingestFreshness(live){if(!live)return false;const fix=live.current_fix,system=live.system||{},uptime=system.uptime_sec==null?NaN:Number(system.uptime_sec);if(Number.isFinite(uptime)){if(freshnessUptime!=null&&uptime<freshnessUptime-10){staleSinceSeq=null;freshnessUptime=uptime;}else freshnessUptime=freshnessUptime==null?uptime:Math.max(freshnessUptime,uptime);}if(fix){if(!Number.isFinite(fix.fix_seq))staleSinceSeq=null;else if(fix.stale)staleSinceSeq=staleSinceSeq==null?fix.fix_seq:Math.max(staleSinceSeq,fix.fix_seq);}live.fix_usable=fixIsUsable(fix);return live.fix_usable;}
const LIVE_DELAYED_MS=3000,LIVE_LOST_MS=10000,FIX_AGE_SHOWN_MS=3000;
// Data age: only an answer with its own, new current_fix object counts as fresh device data (a tracking mutation merges the cached fix reference and stays a sign of life only). Monotonic clock, so phone clock jumps cannot distort it.
function noteLiveAnswer(live,now){const fix=live&&live.current_fix;if(!fix||typeof fix!=="object"||fix===liveFixSeen)return false;liveFixSeen=fix;liveAt=now??performance.now();return true;}
// Start of the first connection attempt; a restart (tab visible again) only counts while no data ever arrived.
function noteLiveAttempt(now,restart){if(liveSince==null||(restart&&liveAt==null))liveSince=now??performance.now();}
function liveAgeMs(now){return liveAt==null?null:Math.max(0,(now??performance.now())-liveAt);}
// Thresholds are written for the 2 s poll; slower polls shift both by the extra interval.
function liveLinkState(ageMs,intervalMs){if(ageMs==null)return"connecting";const slack=Math.max(0,(intervalMs||2000)-2000);return ageMs<LIVE_DELAYED_MS+slack?"live":ageMs<LIVE_LOST_MS+slack?"delayed":"lost";}
function liveView(intervalMs,now){const t=now??performance.now(),age=liveAgeMs(t);if(age!=null)return{age,link:liveLinkState(age,intervalMs),never:false};return{age:null,link:liveSince!=null&&liveLinkState(t-liveSince,intervalMs)==="lost"?"lost":"connecting",never:true};}
// Gate consistency (#9): looser-than-default limits as a badge, and the limits a point was measured under.
function gateDeviationText(items){return(Array.isArray(items)?items:[]).map(item=>`${item.key} ${item.value} ${item.key==="required_fix"||String(item.key).startsWith("max_")?">":"<"} ${item.default}`).join(" · ");}
function gateLimitFormat(value,minimum){const number=Number(value);return Number.isFinite(number)?number.toFixed(Math.max(minimum,(String(number).split(".")[1]||"").length)):null;}
function gateLimitsLine(limits){if(!limits||typeof limits!=="object")return"";const fix=limits.fix_quality||limits.required_fix,part=(prefix,value,suffix,minimum)=>{const text=gateLimitFormat(value,minimum);return value==null||text==null?null:`${prefix}${text}${suffix}`;};return[fix?String(fix).replaceAll("_"," "):null,part("≥",limits.min_satellites," sat",0),part("HDOP ≤",limits.max_hdop,"",0),part("age ≤",limits.max_correction_age_sec," s",0),part("H ≤",limits.max_gst_horizontal_sigma_m," m",2),part("V ≤",limits.max_gst_vertical_sigma_m," m",2),part("spread ≤",limits.max_horizontal_spread_m," m",2),part("window ",limits.quality_window_samples,"",0)].filter(Boolean).join(" · ");}
function gateBadge(){return h("div",{class:"gate-softened",role:"status",hidden:true});}
function renderGateBadge(node,items){const list=Array.isArray(items)?items:[],signature=JSON.stringify(list);if(node.dataset.signature===signature)return;node.dataset.signature=signature;node.hidden=!list.length;node.title=gateDeviationText(list);replace(node,list.length?[h("b",{text:tr("ui.gate_softened","Gate softened")}),...list.map(item=>h("span",{class:"gate-entry",text:gateDeviationText([item])}))]:[]);}
// Display continuity is independent of the gate hold. Previous values carry their own
// epoch and age; device silence counts against the same strict two-second deadline.
function accuracyValue(value){return Number.isFinite(value)&&value>0?value:null;}
function previousAccuracy(fix,elapsedMs=liveAgeMs()||0){const previous=fix&&fix.previous_receiver_accuracy;return fix&&!fixIsStale(fix)&&fix.qual>0&&!fix.receiver_accuracy&&previous&&typeof fix.utc==="string"&&typeof previous.utc==="string"&&previous.utc!==fix.utc&&Number.isFinite(previous.age_ms)&&previous.age_ms>=0&&Number.isFinite(elapsedMs)&&elapsedMs>=0&&previous.age_ms+elapsedMs<2000&&accuracyValue(previous.horizontal_sigma_m)!=null&&accuracyValue(previous.altitude_sigma_m)!=null?previous:null;}
// GST normally follows its GGA within the second. While the device holds its verdict for that gap (pending_gst),
// a previous estimate younger than ACCURACY_PREVIOUS_LATE_MS renders exactly like a current one. Without the hold
// or from then on (GST late) it is shown explicitly as previous.
const ACCURACY_PREVIOUS_LATE_MS=1500;
function previousAccuracyExplicit(fix,elapsedMs=liveAgeMs()||0){const previous=previousAccuracy(fix,elapsedMs);return previous&&(fix.pending_gst!==true||previous.age_ms+elapsedMs>=ACCURACY_PREVIOUS_LATE_MS)?previous:null;}
function currentAccuracy(fix){const accuracy=fix&&fix.receiver_accuracy;return accuracy&&(!accuracy.utc||accuracy.utc===fix.utc)?accuracy:null;}
function displayAccuracy(fix){return currentAccuracy(fix)||previousAccuracy(fix)||{};}
function agePreviousAccuracy(live,elapsedMs){const fix=live?.current_fix,previous=fix?.previous_receiver_accuracy;if(!previous)return live;return {...live,current_fix:{...fix,previous_receiver_accuracy:{...previous,age_ms:Number.isFinite(previous.age_ms)&&Number.isFinite(elapsedMs)&&elapsedMs>=0?previous.age_ms+elapsedMs:2000}}};}
// The device refuses writes below its flash reserve; capacity.writable is authoritative once tracking runs, the free share covers the time before.
function storageBlocked(live){const capacity=(live&&live.capacity)||{},board=(live&&live.board)||{};return capacity.writable===false||Boolean(board.fs_total_bytes>0&&board.fs_free_bytes/board.fs_total_bytes<STORAGE_RESERVE_RATIO);}
function requiredFixName(limits){return(limits&&(limits.fix_quality||limits.required_fix)||"RTK_FIXED").replaceAll("_"," ");}
function measurementPhaseText(phase,limits){if(phase==="waiting_fix")return tr("ui.phase_waiting_fix","Waiting for {fix} and valid GST",{fix:requiredFixName(limits)});if(phase==="collecting")return localText("Collecting valid samples");if(phase==="checking_spread")return localText("Checking measurement spread");return null;}
// A dialog that ends in a measurement must not stay submittable once the position goes stale: the submit is
// disabled while the dialog is open, and the returned check runs again right before submitting. Lost device data (no fresh
// answer for 10 s) locks it first, whatever the last known position says; fresh data release it with the input kept.
function guardStaleSubmit(dialog,form,save,extra){const info=h("p",{class:"muted fix-guard",role:"status",hidden:true}),actions=form.querySelector(".sheet-actions"),check=()=>{const link=liveView(livePollIntervalMs(MEASURE_ROUTE)).link;if(link==="lost"){save.disabled=true;info.hidden=false;const text=liveLostText(null).action;if(info.textContent!==text)info.textContent=text;return false;}const live=store.state.live||{};ingestFreshness(live);const fix=live.current_fix;if(!fixIsUsable(fix)){save.disabled=true;info.hidden=false;const stale=fix?staleText(fix):tr("ui.no_current_position","No current position");if(info.textContent!==stale)info.textContent=stale;return false;}const verdict=extra?extra(live,form):null,next=verdict&&verdict.text||"";save.disabled=Boolean(verdict&&verdict.blocked);if(info.textContent!==next)info.textContent=next;info.hidden=!info.textContent;return !save.disabled;},stop=store.subscribe(check);liveDialogChecks.add(check);form.addEventListener("change",check);dialog.addEventListener("close",stop,{once:true});dialog.addEventListener("close",()=>liveDialogChecks.delete(check),{once:true});if(actions)actions.before(info);else form.append(info);check();return check;}
// Open measurement dialogs register their lock check here; the ticker runs it every second.
const liveDialogChecks=new Set();

// D12 held live values (#111, decision I). Display only: approval, gate, header pill and the write path never read
// this registry (tests/test_format.py). A held value keeps its last value and its age, never ok or green; at is the
// observation time of a value (monotonic ms), never the time it was rendered. seq only orders, boot or scope reset.
// FIX_STALE_AFTER_MS mirrors the device setting fix_stale_after_ms (cfg.py).
const FIX_STALE_AFTER_MS=3000;
const liveHold=new Map();
let holdEpoch=null;
// R-38/R-40, strict by type. The keys are pos, capacity and the scalars of the bound table (plan cut 1: no separate
// key list); any other key is never stored. A scalar is a finite number >= 0 within its domain bound (h and v 10 000 m,
// sats 255, HDOP 99.9, corr and stakeDistance unbounded). Objects: live data comes from JSON.parse, so getters, Proxies
// and inherited members cannot occur on the wire; an object is read once from its own enumerable members into a fresh
// copy, and only that copy is checked and stored. pos: every member null or a finite number, |lat| <= 90, |lon| <= 180
// (e8 alike), a usable position (fixLonLat). capacity: every member null, a boolean, the level text or a finite
// number >= 0. Returns the clean value, undefined when invalid.
function liveHoldClean(key,value){const number=item=>typeof item==="number"&&Number.isFinite(item);if(key!=="pos"&&key!=="capacity")return number(value)&&value>=0&&value<={h:1e4,v:1e4,corr:Infinity,sats:255,hdop:99.9,stakeDistance:Infinity}[key]?value:undefined;if(Object.prototype.toString.call(value)!=="[object Object]")return;const copy=Object.fromEntries(Object.entries(value));return Object.entries(copy).every(([name,item])=>key==="pos"?item==null||number(item)&&!(Math.abs(item)>{lat:90,lon:180,lat_e8:9e9,lon_e8:18e9}[name]):item===null||typeof item==="boolean"||name==="level"&&typeof item==="string"||number(item)&&item>=0)&&(key!=="pos"||fixLonLat(copy))?copy:undefined;}
// A restart without boot_id (stakeout: frame.restarted) calls this; the live path resets through boot_id.
function liveHoldReset(){liveHold.clear();holdEpoch=null;}
// origin: "current" (observed now), "held" (last value with its age) or "unknown" (no value known). Only a value that
// liveHoldClean accepts, observed at a finite time, counts (its clean copy is stored); anything else, or a reordered answer (a smaller numeric
// seq; other seqs never order), holds. A new boot or another scope drops the entry first.
function holdValue(key,value,{seq=null,boot=null,scope=null,now=performance.now(),observedAt=now}={}){let entry=liveHold.get(key);if(entry&&(boot!=null&&entry.boot!=null&&boot!==entry.boot||scope!==entry.scope))entry=liveHold.delete(key)&&null;const clean=liveHoldClean(key,value),order=Number.isFinite(seq)?seq:null,held=clean===undefined||!Number.isFinite(observedAt)||entry&&order!=null&&entry.seq!=null&&order<entry.seq;if(!held)liveHold.set(key,entry={value:clean,seq:order??entry?.seq??null,at:Math.max(entry?.at??-Infinity,observedAt),boot,scope});return entry?{value:entry.value,ageMs:Math.max(0,now-entry.at),origin:held?"held":"current"}:{value:null,ageMs:null,origin:"unknown"};}
// Accuracy of a usable, fresh fix (valid fix_age_ms) as #105 renders it: the current GST or a young previous one (pending_gst, < 1500 ms);
// ageMs includes elapsedMs. Provenance is explicit (R-34, R-38): only source "live" (/api/ui/live poll and SSE, whose
// wire may drop utc) carries its own epoch's GST; any other or no source (stakeout) knows the age only from a finite
// accuracy_age_ms >= 0 (#122), without it ageMs is null (origin unknown). From ACCURACY_PREVIOUS_LATE_MS on
// holdLiveMetrics holds the estimate.
function liveAccuracyNow(fix,elapsedMs=liveAgeMs()||0,options){const age=fix?.fix_age_ms;if(!fixIsUsable(fix)||!(fix.qual>0)||!(Number.isFinite(age)&&age>=0&&age+elapsedMs<FIX_STALE_AFTER_MS))return null;const current=currentAccuracy(fix),estimate=current||!previousAccuracyExplicit(fix,elapsedMs)&&previousAccuracy(fix,elapsedMs),own=fix.accuracy_age_ms;return estimate?{h:accuracyValue(estimate.horizontal_sigma_m),v:accuracyValue(estimate.altitude_sigma_m),ageMs:!current?estimate.age_ms+elapsedMs:options?.source==="live"?0:Number.isFinite(own)&&own>=0?own+elapsedMs:null}:null;}
// The held view of a live snapshot: h, v, corr, sats and capacity (plan cut 2: HDOP and position are not held here).
// The UI-live caller (/api/ui/live poll and SSE) passes {source:"live"}, the stakeout consumer {source:"stakeout"};
// missing, null or other options mean unknown provenance. A frame counts only when its own fix_age_ms (always on the
// wire, R-40) is valid and younger than FIX_STALE_AFTER_MS and its fix_seq is a number not older than the epoch's; an
// older or seq-less frame after a numbered one never seeds or refreshes any metric. Reads only, live stays unchanged.
// The epoch time moves only with a larger numeric fix_seq or another boot, so repaints, GST enrichment and replayed or
// reordered answers never rejuvenate; values count as current only while that epoch is younger than
// FIX_STALE_AFTER_MS. An invalid fix_age_ms makes the epoch stale for every metric until a larger fix_seq.
// The D12 freshness decision (R-58, R-63), one pure function for the registry and the header pill: from the previous epoch,
// a live snapshot, now and the snapshot's receipt age (monotonic ms) the next epoch, the age of the fix and whether its
// values are current. The epoch moves only with a larger numeric fix_seq or another boot and was observed at now minus the
// receipt age minus fix_age_ms; an invalid fix_age_ms leaves it unobserved (-Infinity) until a larger fix_seq. A smaller
// fix_seq on the same boot (older), an invalid age or an epoch from FIX_STALE_AFTER_MS old is never current.
function fixFreshness(prev,live,now,elapsed){const fix=live?.current_fix||{},boot=live?.system?.boot_id??null,seq=Number.isFinite(fix.fix_seq)?fix.fix_seq:null,age=fix.fix_age_ms,valid=Number.isFinite(age)&&age>=0,rebooted=boot!=null&&prev?.boot!=null&&boot!==prev.boot,older=!rebooted&&seq<prev?.seq,epoch=!prev||rebooted||seq!=null&&(prev.seq==null||seq>prev.seq)?{seq,boot,at:now-elapsed-age}:{...prev};if(!valid)epoch.at=-Infinity;return{epoch,ageMs:Math.max(now-epoch.at,valid?age+elapsed:Infinity),current:!older&&valid&&age+elapsed<FIX_STALE_AFTER_MS&&now-epoch.at<FIX_STALE_AFTER_MS};}
function holdLiveMetrics(live,now=performance.now(),lost=false,options){const fix=live?.current_fix||{},boot=live?.system?.boot_id??null,seq=Number.isFinite(fix.fix_seq)?fix.fix_seq:null,elapsed=liveAgeMs(now)??0,out={},fresh=fixFreshness(holdEpoch,live,now,elapsed);holdEpoch=fresh.epoch;const usable=!lost&&fresh.current&&fixIsUsable(fix)&&fix.qual>0,accuracy=usable?liveAccuracyNow(fix,elapsed,options):null,put=(key,value,observedAt=holdEpoch.at)=>holdValue(key,usable?value:null,{seq,boot,now,observedAt});for(const key of["h","v"]){const ms=accuracy?.ageMs,entry=ms===null?{value:liveHoldClean(key,accuracy[key])??null,ageMs:null,origin:"unknown"}:put(key,accuracy?.[key],ms?now-ms:undefined);out[key]=entry.origin==="current"&&ms>=ACCURACY_PREVIOUS_LATE_MS?{...entry,origin:"held"}:entry;}for(const [key,field] of[["corr","correction_age_sec"],["sats","sats"]])out[key]=put(key,fix[field]);out.capacity=holdValue("capacity",!lost&&live?.capacity,{boot,now,observedAt:now-elapsed,scope:live?.active_project?.id??null});return out;}
// The only way from a held entry to the kit metric fields (R-23): "ok" only for a current value, held -> grey with its age.
function liveMetricModel(entry,quality,{pendingGst=false}={}){const origin=entry?.origin,held=origin==="held";return{held,note:held?heldValueAge(entry.ageMs,{pendingGst}):"",state:held?"stale":origin==="current"?quality??"na":"na"};}
