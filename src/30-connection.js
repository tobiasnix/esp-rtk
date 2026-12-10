// SPDX-License-Identifier: AGPL-3.0-only
let activeController=null,pollTimer=0,pollBusy=false,connectionState={label:"Connecting",state:"warn"};
let pillEpoch=null,liveFailure=null,pillSeen=null;
const LINK_SYMBOL={live:"●",delayed:"◐",held:"◐",connecting:"◌",lost:"○",error:"○"};
function livePollIntervalMs(path){if(/^measure\/stakeout(\/|$)/.test(path))return 0;if(path==="measure/why")return 2000;return path===MEASURE_ROUTE||/^projects\//.test(path)?2000:5000;}
// Pill link state (S1 A2, R-63): only the age of the last accepted live frame (held from 3 s, disconnected from the lost
// threshold) and the browser's offline event (liveFailure, the one immediate signal, cleared by the next accepted frame);
// no page result through setConnection sets or clears it.
// Held (S1 A3, R-58, R-63): a stale fix or values the registry's freshness decision (fixFreshness) calls not current; pillEpoch
// keeps the pill's epoch, so repaints, repeated and reordered objects never rejuvenate it, and no held value is read.
function pillFresh(live,view){return fixFreshness(pillEpoch,live,performance.now(),view.age??0);}
function pillState(view,live){return liveFailure?"error":view.never||view.link==="lost"?view.link:!live||!pillFresh(live,view).current||fixIsStale(live.current_fix)?"held":"live";}
// A restart without boot_id (stakeout: frame.restarted) resets the pill's and the registry's fix history together.
function fixHistoryReset(){liveHoldReset();pillEpoch=null;}
addEventListener("offline",()=>{liveFailure="Offline — waiting";});
function setConnection(label,state){connectionState={label,state:state||"warn"};if(state==="error"){capacityEstimate.reset();updateGlobalStatus(store.state.live);if(currentRoute().path===MEASURE_ROUTE&&store.state.live)updateCapacityPanel(store.state.live);}}
// Measurement gate on the pill label (#21d): the device verdict as the hero reads it (a failing gate row blocks too);
// unknown without a verdict, with a stale fix or without fresh data. The link dot never reads it.
function pillGate(live,link,stale){const verdict=live&&live.current_quality;if(!live||stale||(link!=="live"&&link!=="delayed")||!verdict||typeof verdict!=="object")return"unknown";return verdict.accepted===true&&!gateRows(live).some(row=>row.state==="fail")?"ready":"blocked";}
// Sidebar foot (#110 F2-7): device name and "V<version> · <host>" from the last snapshot that carries them (stream frames omit them);
// a store subscription, so the pinned live path and the status pill stay untouched.
function sidebarIdentity(live){const system=live&&live.system||{};if(system.display_name)$("sidebar-name").textContent=system.display_name;if(system.version)$("sidebar-version").textContent="V"+system.version+" · "+location.hostname;}
store.subscribe(state=>sidebarIdentity(state.live));
// #114 S41-Z: the banner shows the pill's own lost link (no second derivation) as plain text (R-297: no control, polling
// reconnects on its own, so nothing can send or answer late after the document ended). It is written only when it appears
// or hides and is no live region (fix 4: the slot's role=status, ui.py:35, is dropped): tickFreshness alone announces the
// loss, once (rtk-announcer).
// The field card names the loss itself and must not move (field.held-values): the field routes (layout "field" in ROUTES:
// measure, its stakeout mode and sub-routes) hide the banner in CSS from the route, before the page mounts (fix 3).
// A language change relabels the shown banner in place (fix 5): the node stays, nothing is announced.
const bannerText=host=>{if(host.firstChild)host.firstChild.textContent=tr("shell.conn_lost","Connection to the device lost");};
function connectionBanner(lost){const host=$("shell-connection");if(host.hidden===!lost)return;host.removeAttribute("role");host.replaceChildren(...lost?[h("b")]:[]);bannerText(host);host.hidden=!lost;}
document.addEventListener("rtk-language-change",()=>bannerText($("shell-connection")));
function updateGlobalStatus(live){ingestFreshness(live);noteLiveAnswer(live);if(live)pillEpoch=fixFreshness(pillEpoch,live,performance.now(),liveAgeMs()??0).epoch;if(live&&live.current_fix&&live.current_fix!==pillSeen){pillSeen=live.current_fix;liveFailure=null;}
  const target=$("live-state"),label=target.querySelector("b"),symbol=target.querySelector("span"),detail=target.querySelector("small"),
    word=target.querySelector(".pill-word"),value=target.querySelector(".pill-value"),more=target.querySelector(".pill-more"),
    view=liveView(livePollIntervalMs(currentRoute().path)),link=view.link,state=pillState(view,live),fix=live&&live.current_fix||{},stale=fixIsStale(live&&live.current_fix),cause=correctionsCause(live),
    // Connected, the dot takes the fix quality (S1 A4, canvas): fixed ok, float warning, DGPS/single/none critical ("bad");
    // an unknown correction age is neutral (R-58); "error" stays the lost connection (shown grey).
    quality=({4:"ok",5:"warn"})[fix.qual],tone=!quality?"bad":fix.correction_age_sec==null?"na":quality;
  // Visible DOM text (S1 A5): fix word over the value below 360 px, one line from 360 px, the word "Corrections" and the
  // satellites (.pill-word, .pill-more) from 900 px; the gate stays in the accessible name only (R-10 Q2, provisional).
  connectionBanner(state==="error"||state==="lost");
  word.textContent=more.textContent="";detail.hidden=false;
  // Class, symbol and data-link come from the data link and the fix only, never from the measurement gate; held, disconnected
  // and unknown values are neutral, and the glyph and word carry the link state without colour.
  const applyLink=pill=>{target.className="live-state "+pill.cls;target.dataset.link=pill.state;symbol.textContent=pill.symbol;};
  // One accessible name: what the pill shows, the link word, the purpose once; the title is the same text without the purpose.
  // An unchanged name is not written again (no announcement churn).
  const say=parts=>{const title=parts.filter(Boolean).join(" · ");if(target.title!==title){target.title=title;target.setAttribute("aria-label",title+". "+localText("Open status"));}};
  // A connection error or a lost link outranks the startup snapshot (#110 R-47): a held value never looks live.
  if(state==="error"||state==="lost"){
    applyLink({state,cls:"error",symbol:LINK_SYMBOL[state]});label.textContent=tr("shell.pill_lost","disconnected");value.textContent=formatAge(view.age);
    say([label.textContent,value.textContent,liveFailure?localText(liveFailure):tr("ui.link_lost","No data")]);return;
  }
  // Held (D12): fix word, correction age and satellites are no longer current; neutral, with the age of the fix epoch ("—" unknown).
  if(state==="held"){
    applyLink({state,cls:"na",symbol:LINK_SYMBOL.held});label.textContent=stale?tr("ui.fix_stale_short","Position outdated"):fixLabel(fix);value.textContent=formatAge(live&&pillFresh(live,view).ageMs)||"—";
    say([label.textContent,trText("format.held","previous · {age}",{age:value.textContent}),tr("ui.link_delayed","Delayed")]);return;
  }
  if(state==="connecting"){applyLink({state,cls:"warn",symbol:LINK_SYMBOL.connecting});label.textContent=tr("ui.link_connecting","Connecting");value.textContent="";detail.hidden=true;say([label.textContent]);return;}
  const line=live&&live.active_line,
    recording=line&&line.state==="recording",paused=line&&line.state==="paused",progress=live&&live.measurement_progress||{},
    accuracy=displayAccuracy(fix),corrections=fix.correction_age_sec,age=live&&live.rtcm&&(live.rtcm.epoch_age_sec!=null?live.rtcm.epoch_age_sec:live.rtcm.last_msg_age_sec),
    horizontal=accuracy.horizontal_sigma_m,accuracyText=horizontal==null?"H —":`H ${fmt(horizontal,Number(horizontal)<1?3:1)} m`,
    startupText=routeStartupLabel(live),activity=progress.active?`● ${formatClock(progress.elapsed_sec)} · ${localText("Measuring")}`:
      recording?(startupText||`● ${formatClock(line.recording_sec)} · ${localText("Recording")}`):paused?localText("Recording paused"):"",
    receiverDetail=[age!=null&&age>RTCM_EPOCH_WARN_SEC?tr("ui.link_latency","Link latency {seconds} s",{seconds:fmt(age,1)}):null,accuracyText].filter(Boolean).join(" · "),
    // Survey storage startup: its cause and state are part of the name (the Measure hero shows them; the line stays short);
    // the gate is unknown meanwhile, so the name claims no blocked measurement.
    storage=live&&live.tracking_startup&&live.tracking_startup.state!=="ready"?[cause&&cause.short,localText(live.tracking_startup.state==="error"?"Survey storage unavailable":"Loading survey storage")]:[];
  // Keep the fix in the first, unclipped status line throughout every activity.
  applyLink({state,cls:tone,symbol:recording||progress.active?tr("shell.pill_rec","REC"):LINK_SYMBOL.live});
  label.textContent=fixLabel(fix);
  const blocked=!storage.length&&pillGate(live,link,stale)==="blocked",diagnostics=live&&live.field_diagnostics;
  word.textContent=tr("shell.pill_corrections","Corrections")+" ";value.textContent=corrections==null?"—":decimalText(fmt(corrections,1))+" s";
  if(fix.sats!=null)more.textContent=" · "+trText("shell.pill_sats","{count} sat",{count:fix.sats});
  say([label.textContent,word.textContent+value.textContent+more.textContent,...storage,tr("ui.link_live","Live"),blocked?tr("ui.pill_measurement_blocked","measurement blocked"):null,cause&&cause.text,diagnostics&&diagnostics.enabled?localText(diagnostics.error?"DIAG error · ":"DIAG on · ").slice(0,-3):null,activity,line&&line.name,receiverDetail,
    progress.active?`${progress.collected||0} ${localText("valid samples")}`:""]);
}
// While held or disconnected the pill age counts up once a second (#110 S41-1); hidden documents skip the tick.
setInterval(()=>{if(!document.hidden&&/lost|error|held/.test($("live-state").dataset.link))updateGlobalStatus(store.state.live);},1000);
