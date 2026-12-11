// SPDX-License-Identifier: AGPL-3.0-only

// Capacity estimates use confirmed points, never the configured point distance.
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
    // Levels 1-2 stay quiet on the measuring screen, where the full panel carries the message; from level 3 the entry stays until closed.
    showFeedback({key:"capacity",kind:level>=3?"critical":"warn",text:capacityMessage(live.capacity),
      actions:[{label:localText("Manage projects"),run:()=>{dismissFeedback("capacity");return chooseCapacityProject();}}],
      ttl:level>=3?null:FEEDBACK_NOTICE_MS,quietOnMeasure:level<3});
  }else if(level<capacityWarningLevel)dismissFeedback("capacity");
  capacityWarningLevel=level;
}
// Capacity row (#112 A6): the content of the context column's capacity disclosure; the Projects link leads to the export.
function capacityRow(){
  return h("div",{class:"capacity-row","data-field-capacity":""},
    h("h2",{text:"Recording capacity"}),h("b",{class:"capacity-count",text:"—"}),
    h("progress",{class:"capacity-meter",max:1,value:0,"aria-label":localText("Point limit usage")}),
    h("strong",{class:"capacity-remaining",text:"—"}),
    h("small",{class:"capacity-estimate",text:"Remaining time cannot currently be estimated"}),
    h("p",{class:"capacity-message",role:"status"}),
    iconButton("Manage projects",chooseCapacityProject,"secondary"),h("a",{href:"/#projects",textRaw:tr("field.cap_export","Export survey data")}));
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
  // R-148 finding 7: the closed disclosure (phones) carries the warning itself, not only the numbers.
  statusRefs.capacityBox.update({sub:unavailable?"—":(messageText?messageText+" · ":"")+`${Math.floor(capacity.used*100/capacity.limit)} % · ${capacityNumber(capacity.used)} / ${capacityNumber(capacity.limit)}`,mark:unavailable||!level?null:level>2?"fail":"warn"});
  const manage=panel.querySelector("button");manage.textContent=localText(full?"Choose project to archive":"Manage projects");manage.disabled=unavailable||manage.getAttribute("aria-busy")==="true";
}
// The list read and the chooser take the run's signal: the page's end or the document's end ends the run at once, closes
// the chooser and sends nothing. Without a candidate the run has ended before the hint is shown, on a living page only:
// the hint lives with the page and the document (pageLife, R-264), a bfcache return does not reopen it.
// With `exclude` (every offer of the field page, #112 B6) the shown project and the list's active project are never offered:
// the list read is newer than the page. A project that becomes active after the read is a named limit (E0 owns the write).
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
// Line reach (#126): an estimate, never a promise - the coming point spacing and other consumers are unknown.
function capacityReachEstimate(capacity,distance,line){const c=capacity||{},rest=Math.max(0,c.remaining??(c.limit-c.used)),d=Number(distance);if(!Number.isFinite(rest))return null;if(line&&line.vertex_count>=10&&line.length_m>0)return rest*line.length_m/line.vertex_count;return d>0?rest*d:null;}
function capacityReachText(m){return"≈ "+(m>=1000?fmt(m/1000,1)+" km":fmt(Math.round(m/10)*10,0)+" m");}
function capacityStartHint(live,value){const c=(live||{}).capacity||{},reach=capacityReachEstimate(c,value,null);return reach==null?capacityText("{count} points available",{count:capacityNumber(c.remaining)}):tr("field.cap_start_hint","Free: {points} points · {reach} at {d} m",{points:capacityNumber(c.remaining),reach:capacityReachText(reach),d:fmt(Number(value),2)});}
// Audio for the capacity alarm (M2) may only start inside the user's gesture: the first statement of startLine.
let capacityAudio=null;
function capacityAudioPrime(){try{const Context=globalThis.AudioContext||globalThis.webkitAudioContext;if(!capacityAudio&&Context)capacityAudio=new Context();if(capacityAudio)capacityAudio.resume().catch(()=>{});}catch(_){capacityAudio=null;}}
// Capacity pause (#126 M2): the banner follows the current state on every page; vibration and tone only at the observed change of
// ONE line from recording to the capacity pause (never at first sight, never after a reload). The announcement stays the
// feedback model's (observeCapacity); the banner has no live role. Every refresh sets the action's label in place (a language
// switch reaches it; node and focus stay, R-264).
// capacityHeroDue (R-264): the id of the line whose transition was observed; the hero's next "blocked" announcement of that
// line's capacity pause is consumed once (tickFreshness); a frame without a paused line drops it. The page's first live snapshot
// (capacityFirst) with a line already paused sets it too: the dock's fresh notice says it, the hero's lost → blocked is the
// duplicate (R-267); no alarm at first sight.
let capacityLineSeen,capacityReachShown=null,capacityHeroDue=null,capacityFirst=true;
function capacityAlarmTransition(prev,line){return!!(prev&&line&&prev.id===line.id&&prev.state==="recording"&&line.state==="paused"&&line.pause_reason==="capacity_limit");}
function capacityAlarm(){if(document.hidden)return;try{navigator.vibrate&&navigator.vibrate([200,100,200]);}catch(_){}try{const a=capacityAudio;if(a&&a.state==="running"){const o=a.createOscillator(),g=a.createGain(),at=a.currentTime;o.frequency.value=880;g.gain.setValueAtTime(.2,at);g.gain.exponentialRampToValueAtTime(.001,at+.2);o.connect(g).connect(a.destination);o.start(at);o.stop(at+.2);}}catch(_){}}
function capacityBanner(live){const host=$("shell-capacity");if(!host)return;const line=live.active_line,on=!!line&&line.state==="paused"&&line.pause_reason==="capacity_limit",c=live.capacity||{};host.hidden=!on;if(!on)return;if(!host.firstChild)host.append(h("b",{"data-part":"state"}),h("p",{"data-part":"cause"}),ui.button("primary",{label:"",onActivate:()=>chooseCapacityProject({exclude:((store.state.live||{}).active_project||{}).id})}));const put=(node,text)=>{if(node.textContent!==text)node.textContent=text;};host.children[2].update({label:localText("Choose project to archive")});put(host.children[0],tr("field.cap_paused_state","Line paused – capacity reached"));put(host.children[1],tr("field.cap_paused_cause","Nothing is being recorded · {used} / {limit}",{used:capacityNumber(c.used),limit:capacityNumber(c.limit)}));}
function capacityReachWarning(live){const c=live.capacity||{},line=live.active_line,on=!!line&&line.state==="recording"&&(c.level==="warning"||c.level==="critical");if(!on){if(capacityReachShown)dismissFeedback("capacity-reach");capacityReachShown=null;return;}const reach=capacityReachEstimate(c,line.auto_distance_m,line),old=capacityReachShown;if(old&&old.id===line.id&&old.level===c.level&&(reach==null)===(old.reach==null)&&(reach==null||Math.abs(reach-old.reach)<.1*old.reach))return;capacityReachShown={id:line.id,level:c.level,reach};showFeedback({key:"capacity-reach",kind:"warn",text:reach==null?capacityText("Only {count} points available",{count:capacityNumber(c.remaining)}):tr("field.cap_warn_reach","Capacity {percent} % – the line stops in {reach}",{percent:Math.floor(c.used*100/c.limit),reach:capacityReachText(reach)}),actions:[{label:localText("Manage projects"),run:()=>chooseCapacityProject({exclude:((store.state.live||{}).active_project||{}).id})}],quietOnMeasure:false});}
function observeCapacityLine(state){const live=state.live||{},line=live.active_line||null,prev=capacityLineSeen;capacityLineSeen=line&&{id:line.id,state:line.state};capacityBanner(live);if(capacityAlarmTransition(prev,line)){capacityHeroDue=line.id;capacityAlarm();}else if(line?.state!=="paused")capacityHeroDue=null;else if(capacityFirst&&state.live)capacityHeroDue=line.id;if(state.live)capacityFirst=false;capacityReachWarning(live);}
store.subscribe(observeCapacityLine);
