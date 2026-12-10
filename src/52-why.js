// SPDX-License-Identifier: AGPL-3.0-only
const whyText=(key,values)=>trText("ui.why_"+key,key,values);
const WHY_STEPS=Object.freeze(["app","receiver","wifi","caster","corrections","accuracy"]);
const WHY_ROW_STEP=Object.freeze({fix:"accuracy",corrections:"corrections",accuracy:"accuracy",satellites:"receiver",gst:"accuracy",position:"receiver",other:"accuracy"});
function whyNotSteps(live,view,status=null){
  const l=live||{},v=view||{link:"connecting",age:null},fix=l.current_fix||{},net=l.network||{},setup=net.net_mode==="AP_SETUP",recovery=net.net_mode==="AP_RECOVERY",hotspot=setup||recovery,access=net.access_state,wifiPending=["CONNECTING","RECOVERY","SETUP"].includes(access),link=l.link||{},rtcm=l.rtcm||{},dark=!live||v.link==="lost",stale=!dark&&fixIsStale(l.current_fix),stats=!dark&&status&&status.stats||{},quality=l.current_quality&&typeof l.current_quality==="object"?l.current_quality:null,limits=quality&&quality.limits||{},accuracy=displayAccuracy(fix),previous=previousAccuracy(fix),late=previousAccuracyExplicit(fix),cause=dark?null:correctionsCause(l),noData=whyText("no_data"),join=items=>items.filter(value=>typeof value==="string"&&value!=="").join(" · "),num=(value,key)=>Number.isFinite(value)&&value>=0?tr(key,"{seconds} s",{seconds:fmt(value,1),attempt:value}):null,unknown=id=>[id,"unknown",noData],wifiAction={label:tr("ui.cause_action_wifi","Check Wi-Fi"),routeKey:"wifi"},seconds=ms=>ms==null?"—":Math.round(ms/1000);
  const rows=[
    ["app",dark?"fail":v.link==="live"?"ok":"warn",dark?liveLostText(v.age).title:v.link==="connecting"?whyText("connecting"):freshnessText(v.age,null)],
    dark?unknown("receiver"):["receiver",link.receiver==="silent"||stale?"fail":link.receiver==="unknown"?"warn":"ok",link.receiver==="silent"?whyText("uart_silent",{seconds:seconds(link.uart_silence_ms)}):stale?whyText("no_gga",{seconds:seconds(fix.fix_age_ms)}):link.receiver==="unknown"?whyText("receiver_unknown"):fixLabel(fix)],
    dark||!l.network?unknown("wifi"):["wifi",setup?"off":access==="ONLINE"&&!recovery?"ok":wifiPending?"warn":"unknown",setup?whyText("wifi_setup"):recovery?wifiErrorText(net.last_wifi_error)||tr("why.recovery","Wi-Fi recovery mode"):access==="ONLINE"?whyText("wifi_online"):access==="SETUP"?whyText("wifi_setup"):wifiErrorText(net.last_wifi_error)||whyText("wifi_connecting"),wifiPending?wifiAction:null],
    dark||!l.network?unknown("caster"):cause?["caster",cause.state,cause.text,cause.action]:["caster",net.ntrip_state==="streaming"?"ok":"unknown",net.ntrip_state==="streaming"?whyText("caster_ok"):whyText("caster_connecting")],
    dark||stale||!l.network?unknown("corrections"):["corrections",link.corrections==="off"||cause&&cause.id==="switched_off"?"off":cause?"unknown":link.corrections==="stale"?"warn":fix.correction_age_sec==null?"unknown":"ok",cause?whyText("corrections_none"):link.corrections==="stale"?whyText("corrections_late",{seconds:fmt(rtcm.epoch_age_sec,1)}):fix.correction_age_sec==null?whyText("corrections_age_unknown"):""],
    dark||stale?unknown("accuracy"):["accuracy",late||fix.pending_gst&&!previous||(l.gnss_accuracy||{}).state!=="receiving"?"warn":"ok",late?tr("measure.accuracy_previous","Previous epoch · waiting for GST"):fix.pending_gst&&!previous?tr("ui.gst_pending","this epoch pending (≤ 2 s)"):(l.gnss_accuracy||{}).state!=="receiving"?tr("ui.gst_output","GST output")+": "+gstStateText(l.gnss_accuracy):""]
  ];
  const details=["",join([num(fix.fix_age_ms==null?null:fix.fix_age_ms/1000,"ui.freshness_fix_age"),fix.sats==null?null:quantity(fix.sats,"satellite","satellites")]),hotspot?"":join([stats.wifi_ssid_active,Number.isFinite((l.board||{}).wifi_rssi)?l.board.wifi_rssi+" dBm":null]),join([rtcm.mount,net.last_ntrip_error_code?ntripErrorText(net.last_ntrip_error_code):null,net.last_ntrip_error_code&&stats.last_ntrip_error!=="N/A"?stats.last_ntrip_error:null,net.last_ntrip_error_code&&stats.ntrip_backoff_sec>0?num(stats.ntrip_backoff_sec,"why.retry"):null,num(net.ntrip_error_age_sec,"why.error_age"),num(net.ntrip_attempt,"why.attempt")]),join([num(fix.correction_age_sec,"why.gga_age"),Number.isFinite(limits.max_correction_age_sec)?tr("ui.gate_max","max. {value}",{value:fmt(limits.max_correction_age_sec,1)+" s"}):null,num(rtcm.epoch_age_sec,"why.epoch_age")]),l.current_fix?`${fixLabel(fix)} · H ${fmt(accuracyValue(accuracy.horizontal_sigma_m),3)} m · V ${fmt(accuracyValue(accuracy.altitude_sigma_m),3)} m`:""];
  const failures=dark||stale?[]:gateRows(l).filter(row=>row.state==="fail");
  return rows.map(([id,state,text,action],index)=>{const mine=failures.filter(row=>WHY_ROW_STEP[row.id]===id);if(mine.length){state=state==="fail"||mine.some(row=>row.id!=="other")||quality?"fail":"warn";text=join([mine.flatMap(row=>row.reasonTexts).join(" · "),text]);}const detail=details[index];return{id,state,text,action:action||null,detail:dark?(live&&detail?trText("why.last","Last known: {value}",{value:detail}):""):detail};});
}
function whyNotCause(steps){return steps.findIndex(step=>step.state==="fail");}
// "Why not?" on the gate card (#112 B2): the steps and the cause of the former sheet. The summary names the primary cause
// of hero and button (gatePrimaryRow) and claims "all met" only with an accepted device verdict (R-227). /status is read
// only while the disclosure is open and the page may ask, one read at a time and at least 5 s apart; an answer that is not
// the current read changes nothing. Under the cause card it says whether waiting helps (whyWaitHint, #128 M3); a lost link
// (the app step is the cause) and data the hero no longer calls current (fieldFixCurrent, R-272) forecast nothing. The
// hint is painted only while the disclosure is open, the document visible and not left (pagehide until pageshow); the
// closed row's summary keeps its own update.
function whyDisclosure({signal}){
  const list=ui.stepList([]),causeText=h("p"),hint=h("p"),cause=ui.card({content:causeText}),go=route=>{if(!signal.aborted)shell.navigate(route);},button=(label,route)=>ui.button("secondary",{label,signal,onActivate:()=>go(typeof route==="function"?route():route)}),connections=button(tr("field.why_connections","Check connections ›"),HELP_ROUTES.corrections),log=button(tr("ui.log","Log"),"device/diagnostics/log"),diagnostics=button(tr("ui.cause_action_diagnostics","Open diagnostics"),()=>correctionsCause(store.state.live)?"device/diagnostics/rtcm":HELP_ROUTES.diagnostics);
  cause.classList.add("why-cause");
  let status=null,timer=0,request=null,open=false,last=-Infinity,gone=false;
  const allowed=()=>open&&!signal.aborted&&!leavingDocument&&!document.hidden&&navigator.onLine!==false&&!restartHoldActive()&&liveView(livePollIntervalMs(MEASURE_ROUTE)).link!=="lost";
  const pause=()=>{clearTimeout(timer);timer=0;request?.abort();request=null;status=null;};
  const box=ui.disclosure({title:tr("shell.why","Why not?"),signal,content:[list,cause,hint,connections,log,diagnostics],onToggle:value=>{open=value;render();}});
  const render=()=>{
    if(signal.aborted||leavingDocument)return;if(!allowed())pause();
    const live=store.state.live,steps=whyNotSteps(live,liveView(livePollIntervalMs(MEASURE_ROUTE)),status),primary=WHY_ROW_STEP[gatePrimaryRow(live)?.id],item=steps.find(step=>step.state==="fail"&&step.id===primary)||steps[whyNotCause(steps)],ready=!item&&measurementApproved(live);
    list.update({steps:steps.map(step=>({id:step.id,state:step.state==="fail"?"fail":step.state==="ok"?"done":"pending",markState:step.state==="unknown"?"na":step.state,title:tr("ui.why_step_"+step.id,step.id),detail:(step.state==="unknown"?"? ":"")+[step.text,step.detail].filter(Boolean).join(" · ")})),activeId:item&&item.id});
    const text=item?item.text+(item.detail?" · "+item.detail:""):"";if(causeText.textContent!==text)causeText.textContent=text;cause.toggleAttribute("hidden",!item);if(open&&!document.hidden&&!gone){const wait=whyWaitHint(item&&item.id!=="app"&&fieldFixCurrent(live)?live:null);if(hint.textContent!==wait.text)hint.textContent=wait.text;hint.toggleAttribute("hidden",!item||wait.kind==="none");}diagnostics.toggleAttribute("hidden",!steps.some(step=>step.action&&step.action.routeKey==="diagnostics"));
    const count=status&&status.log_counts&&status.log_counts.error;log.update({label:Number.isInteger(count)&&count>=0?tr("why.log_count","Log ({count} errors)",{count}):tr("ui.log","Log")});
    box.update({title:ready?tr("why.summary_ready","All {count} conditions met",{count:steps.filter(step=>step.state!=="unknown").length}):tr("shell.why","Why not?"),sub:item?tr("kit.cause","Cause")+": "+tr("ui.why_step_"+item.id,item.id):""});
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
// Will waiting help (#128 M3)? Pure, from the snapshot alone. "rarely": NTRIP names a cause (shown as itself) or the
// failing corrections are older than twice their limit (shown with the age only: GGA field 13 names no backlog). "helps"
// only when every failing row can be cured by waiting: no unnamed condition, no retry-only reason (WAIT_RETRY_ONLY: the
// device judged the collected samples, a new measurement is needed), no GST reason after the receiver's request failed, and
// corrections streaming (link ok or stale). Its label is the primary row of hero, button and summary, never the hero's full
// reason. Nothing at all while capture needs a user action anyway (no project, or the action model's own lock: capacity,
// storage, a paused line, a running measurement – R-272). Otherwise "none": no claim.
function whyWaitHint(live){const l=live||{},fail=gatePrimaryRow(l),none={kind:"none",text:""};if(!fail||fixIsStale(l.current_fix)||!l.current_quality||!l.active_project||fieldActionModel(l).reason!==fail.label)return none;const cause=correctionsCause(l),age=(l.current_fix||{}).correction_age_sec,rows=gateRows(l).filter(row=>row.state==="fail"),gst=(l.gnss_accuracy||{}).state;return cause||rows.some(row=>row.id==="corrections")&&age>WAIT_BACKLOG_FACTOR*(l.current_quality.limits||{}).max_correction_age_sec?{kind:"rarely",text:cause?cause.short:tr("why.wait_rarely","Corrections {age} s old",{age:fmt(age,0)})}:rows.every(row=>row.id!=="other"&&row.reasons.every(code=>!WAIT_RETRY_ONLY.includes(code)&&(code!=="gst_required"||gst!=="uart_error")))&&["ok","stale"].includes((l.link||{}).corrections)?{kind:"helps",text:tr("why.wait_helps","Waiting usually helps · {condition}",{condition:fail.label})}:none;}
