// SPDX-License-Identifier: AGPL-3.0-only

// Live arrival (#29b E9): every new snapshot lands in acceptLive once; views bind with their route signal and leave on its abort.
// startPolling (#27 B1): routes with a poll interval take the live stream (src/91-live-stream.js) and poll only without it.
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
// One mount per view.
const VIEW_MOUNTS={measure:(route,signal)=>mountField(route,signal),projects:(route,signal)=>mountProjects(route,signal),project:(route,signal)=>mountProjects(route,signal),archive:(route,signal)=>mountArchive(route,signal),"field-setup":(route,signal)=>mountFieldSetup(route,signal),device:(route,signal)=>mountDevice(route,signal),diagnostics:(route,signal)=>mountDiagnostics(route,signal)};

// Functional bridges until their registered screen owners replace these mounts.
Object.assign(VIEW_MOUNTS,{"connections-edit":(route,signal)=>mountConfiguration(signal)});
