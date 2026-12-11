// SPDX-License-Identifier: AGPL-3.0-only
const fs = require("fs"), assert = require("assert");
const {FONT_PATHS,rawFont}=require("./font-assets");

// Each suite owns an isolated mock. Setters retain the legacy mutable fixture behavior.
function createMockBoard({root = process.cwd(), html} = {}) {
const status = {
  system: {
    display_name: "RTK-TEST",
    version: "VTEST",
    uptime_sec: 120,
    reset_cause: "HARD",
    ip: "192.0.2.1",
  },
  board: {
    fs_total_bytes: 1000000,
    fs_free_bytes: 600000,
    ram_free_bytes: 7000000,
    wifi_rssi: -55,
    mcu_temp_c: 42,
    cpu_hz: 240000000,
  },
  stats: {
    wifi_ssid_active: "Field",
    ble_auth_failures: 1,
    tcp_auth_failures: 1,
    nmea_tcp_auth_failures: 2,
    ntrip_gga_sent: 3,
    ntrip_bytes: 4096,
  },
  fix: { qual: 1, fix_status_text: "GPS_FIX", sats: 12 },
  ble: { clients: 1 },
  nmea_tcp: { clients: 2, port: 10110 },
  rtcm: { msm: ["MSM5"], mount: "TEST", last_msg_age_sec: 0.2, arrival_age_sec: 0.2, epoch_age_sec: 1.1,
    epoch_source: "GPS", stale: false },
  log_entries: 4,
};
const tracking = {
  device_time: 2000000,
  active_project_id: "p1",
  capacity: {used:31,limit:5000,remaining:4969,percent:1,level:"ok",writable:true},
  projects: [
    {
      id: "p1",
      name: "Project",
      line_count: 1,
      point_count: 1,
      created_at: 900,
      updated_at: 990,
    },
    { id: "p2", name: "Archive", line_count: 0, point_count: 0, created_at: 800, updated_at: 850 },
  ],
  active_project_lines: [
    {
      id: "l1",
      name: "Line",
      state: "finished",
      vertex_count: 30,
      length_m: 12.3,
    },
  ],
  control_checks: [{ name: "C1", measurements: 2, horizontal_delta_m: 0.01 }],
  active_line: null,
  current_quality: {
    accepted: false,
    limits: {
      fix_quality: "RTK_FIXED",
      max_gst_horizontal_sigma_m: 0.05,
      max_gst_vertical_sigma_m: 0.1,
      min_satellites: 10,
      max_hdop: 1.5,
      max_correction_age_sec: 5,
      max_horizontal_spread_m: 0.03,
    },
  },
};
const live = {
  schema_version: 1,
  current_fix: {
    qual: 1,
    fix_status_text: "GPS_FIX",
    sats: 12,
    hdop: 0.8,
    lat: 50,
    lon: 8,
    alt: 100,
    receiver_accuracy: { horizontal_sigma_m: 0.2, altitude_sigma_m: 0.3 },
  },
  current_quality: tracking.current_quality,
  quality_streak: { gate_streak_sec: 20 },
  measurement_progress: { active: false, collected: 0, total: 5 },
  rtcm: { mount: "TEST", last_msg_age_sec: 0.2, arrival_age_sec: 0.2, epoch_age_sec: 1.1, epoch_source: "GPS", stale: false },
  board: status.board,
  capacity: tracking.capacity,
  active_project: { id: "p1", name: "Project", line_count: 1, point_count: 1 },
  active_line: null,
  system: { boot_id: "a1b2c3d4" },
};
const profileLimits = { fix_quality: "RTK_FIXED", min_satellites: 10, max_hdop: 1.5, max_correction_age_sec: 5,
  max_gst_horizontal_sigma_m: 0.05, max_gst_vertical_sigma_m: 0.1, max_horizontal_spread_m: 0.05,
  quality_window_samples: 5 };
const softenedGate = [
  { key: "required_fix", value: "DGPS", default: "RTK_FIXED" },
  { key: "max_hdop", value: 2, default: 1.5 },
  { key: "max_gst_horizontal_sigma_m", value: 2, default: 0.05 },
  { key: "quality_window_samples", value: 3, default: 5 }];
// The device answers a gate change with the deviations it now has; the fixture mirrors that.
const setGateDeviations = list => { live.gate_deviations = list; status.gate_deviations = list; };
const fieldStatus={enabled:false,error:null,samples_this_boot:0,segments:0,stored_bytes:0,limit_bytes:4194304};
const fieldMarkers=[];
// Delete scenarios (#93): bodies of every delete POST; fieldDeleteMode null | "busy" | "partial"; the holds delay the delete POST / the next GET answer.
const fieldDeleteBodies=[];
let fieldDeleteMode=null,fieldDeleteHold=null,fieldGetHold=null;
const makeHold=()=>{const hold={};hold.promise=new Promise(resolve=>{hold.release=resolve;});hold.arrived=new Promise(resolve=>{hold.arrive=resolve;});return hold;};
// failFieldPost: true answers the field diagnostics POST with 500 "storage busy", a string answers with that message.
let failFieldPost=false;
// Test access (#21c, --feedback-only only): inserted before the closing })(); of the served app.js copy, never in src/*.js or app.js.
const FEEDBACK_HOOK='window.__rtkFeedbackTest={store,showFeedback:typeof showFeedback==="function"?showFeedback:null,showError,dismissFeedback:typeof dismissFeedback==="function"?dismissFeedback:null,capturedPointSpec:typeof capturedPointSpec==="function"?capturedPointSpec:null,undoCaptured:typeof undoCaptured==="function"?undoCaptured:null};\n';
// Live stream (#27 B4): /api/events is refused like the firmware of an older release (404, the page polls) unless
// streamMock.frame is set. Then the page's own EventSource gets that live frame after streamMock.delay and a response that
// ends (retry: 60000 keeps the reconnect out of the test). requests holds the arrival time of every /api/events request.
const streamMock={frame:null,delay:1500,requests:[]};
// Stakeout (WP3, --stakeout-only): /api/stakeout* is answered by stakeoutMock. The set documents are what the device
// stores for the sample package (stakeout.validate_import on the host), the live packet is tests/fixtures/stakeout_live_packet.json.
// The packet names no target until a select_target (like the device). liveQueue holds answers for the next live requests ({packet} or {status, body}); liveHold() keeps every live request open
// until the returned release(); liveRequests lists each live request ({at, open} with the number open at its start).
// overviewAnswers / actionAnswers[action] / settingsAnswers / importAnswers are queues of {status, body, delay} answers
// (a status 200 or no status answers normally after the delay). wp4a adds the WP4 A progress fields of the overview
// (sets[i].progress from entry.progress, null leaves it out); progress answers GET /api/stakeout/progress (404 in WP3).
// STAKEOUT_MOCK_ACTIONS answers POST /api/stakeout per action like the device.
// WP4 B (--stakeout-actions-only): progressLive answers GET /api/stakeout/progress from targets ({tid: {status, gen, mode,
// point_id}}) and floors ({set_id: n}) like the device (E18), and confirm/skip/reopen follow the decision table E20; an answer
// {abort:true} drops the connection, with lost:true after the device acted (a lost answer). exports lists the export requests
// that pass the page route (a download of an a[download] does not). progressFail "busy" answers the progress list with
// 503 stakeout_busy, "abort" drops its connection (the overview itself still answers).
const STAKEOUT_SET_DOC=(()=>{
  const script="import sys,json,asyncio;sys.path[:0]=['tests','.'];import support,stakeout\n"+
    "pkg=json.load(open('tests/fixtures/stakeout_sample_package.json'));pkg['project_id']='p1'\n"+
    "doc=asyncio.run(stakeout.validate_import(pkg));doc['imported_at']=845000000;print(json.dumps(doc))";
  try{const out=require("child_process").execFileSync("python3",["-c",script],{cwd:root,encoding:"utf8",stdio:["ignore","pipe","ignore"]});return JSON.parse(out.trim().split("\n").pop());}
  catch(error){return null;}
})();
const STAKEOUT_PACKET=JSON.parse(fs.readFileSync(root+"/tests/fixtures/stakeout_live_packet.json","utf8"));
const stakeoutMock={on:false};
function stakeoutReset(){
  Object.assign(stakeoutMock,{on:true,sets:{p1:[structuredClone(STAKEOUT_SET_DOC)],p2:[structuredClone(STAKEOUT_SET_DOC)]},extraSummaries:{},
    // seq only grows across resets of one page (a device never lowers fix_seq without a restart; R-58 ages the fix epoch).
    packet:{...structuredClone(STAKEOUT_PACKET),target:null},seq:Math.max(100,stakeoutMock.seq||0),autoSeq:true,liveQueue:[],hold:null,liveRequests:[],liveOpen:0,liveMaxOpen:0,liveFail:false,
    overviewAnswers:[],overviewRequests:[],setRequests:[],setDelay:0,actionAnswers:{},settingsAnswers:[],importAnswers:[],posts:[],settingsPuts:[],imports:[],
    settings:{tolerance_m:0.1,fine_radius_m:5},selected:null,orders:{},wp4a:false,writeUncertain:false,activeTid:null,progress:null,progressEntry:{},
    progressLive:false,progressFail:null,targets:{},floors:{},points:0,exports:[]});
}
const stakeoutLiveHold=()=>{let release;const promise=new Promise(resolve=>{release=resolve;});stakeoutMock.hold={promise,release:()=>{stakeoutMock.hold=null;release();}};return stakeoutMock.hold;};
const stakeoutSummary=(projectId,doc)=>{const summary={set_id:doc.set_id,state:"ok",imported_at:doc.imported_at,
  reference_frame:doc.reference_frame??null,reference_frame_epoch:doc.reference_frame_epoch??null,
  source:{filename:doc.source.filename,bytes:doc.source.bytes,features:doc.source.features,skipped_total:doc.source.skipped_total},
  parts:doc.parts.length,targets:doc.targets.length,coords:doc.parts.reduce((sum,part)=>sum+part.coords_e8.length,0)};
  if(stakeoutMock.wp4a){const entry=stakeoutMock.progressLive?stakeoutProgressBody(projectId).counts[doc.set_id]:stakeoutMock.progressEntry[doc.set_id];if(entry!==null)summary.progress=entry||{confirmed:0,verified:0,manual:0,skipped:0};}
  return summary;};
function stakeoutOverviewBody(projectId){
  const m=stakeoutMock,sets=(m.sets[projectId]||[]).map(doc=>stakeoutSummary(projectId,doc)).concat(m.extraSummaries[projectId]||[]);
  const body={schema:1,project_id:projectId,sets,totals:{sets:sets.length,targets:sets.reduce((sum,set)=>sum+(set.targets||0),0),orphaned:0},
    limits:{sets:4,targets_per_set:500,coords_per_set:2000,import_bytes:131072,set_file_bytes:393216},load_ms:3,load_block_ms:1,settings:m.settings,
    session:{target:projectId===tracking.active_project_id?m.selected:null,orders:projectId===tracking.active_project_id?m.orders:{},on_fix_us_max:100,fixes_seen:5}};
  if(m.wp4a)body.progress={active_tid:m.activeTid,damaged_lines:0,write_uncertain:Boolean(m.writeUncertain)};
  return body;
}
const stakeoutFindTarget=tid=>{for(const docs of Object.values(stakeoutMock.sets))for(const doc of docs){const target=doc.targets.find(item=>item.tid===tid);if(target)return{tid:target.tid,set_id:doc.set_id,part_id:target.part_id,seq:target.seq,name:target.name,lat_e8:target.lat_e8,lon_e8:target.lon_e8,alt_import:target.alt_import};}return null;};
const stakeoutTargetState=tid=>stakeoutMock.targets[tid]||{status:"open",gen:stakeoutMock.floors[tid.split("/")[0]]||0,mode:null,point_id:null};
function stakeoutProgressBody(projectId){
  const m=stakeoutMock,floors={},counts={},states=[];
  for(const doc of m.sets[projectId]||[]){floors[doc.set_id]=m.floors[doc.set_id]||0;counts[doc.set_id]={confirmed:0,verified:0,manual:0,skipped:0};}
  for(const [tid,state] of Object.entries(m.targets)){const count=counts[tid.split("/")[0]];if(!count)continue;states.push([tid,state.status,state.gen,state.mode,state.point_id,...(state.deviation||[null,null,null])]);
    if(state.status==="confirmed"){count.confirmed++;count[state.mode]++;}else if(state.status==="skipped")count.skipped++;}
  return{schema:1,project_id:projectId,active_tid:m.activeTid,write_uncertain:Boolean(m.writeUncertain),orders:m.orders,floors,counts,states};
}
// E20 in the mock: one decision per action and state; the selected target's live status follows the change.
function stakeoutDecide(post){
  const m=stakeoutMock,tid=post.tid,state=stakeoutTargetState(tid),g=state.gen,answer=(next,repeated)=>{m.targets[tid]=next;if(m.packet.target&&m.packet.target.tid===tid)m.packet.target={...m.packet.target,status:next.status};
    return{body:{persisted:true,repeated,tid,gen:next.gen,status:next.status,mode:next.mode,point_id:next.point_id,dn_m:null,de_m:null,dist_m:null,tolerance_m:null}};};
  const refuse=(code,status)=>({status:status||409,body:{error:code,message:"Refused: "+code,status:state.status,mode:state.mode,gen:g}});
  if(!stakeoutFindTarget(tid))return{status:404,body:{error:"target_not_found",message:"No such target."}};
  if(post.action==="reopen"){if(g>post.expect_gen&&state.status==="open")return answer(state,true);if(g!==post.expect_gen)return refuse("target_changed");if(state.status==="open")return refuse("target_open");
    return answer({status:"open",gen:g+1,mode:null,point_id:null},false);}
  if(post.expect_gen!==g)return refuse("target_changed");
  if(post.action==="skip"){if(state.status==="skipped")return answer(state,true);if(state.status==="confirmed")return refuse("target_not_open");return answer({status:"skipped",gen:g,mode:null,point_id:null},false);}
  if(state.status==="confirmed"&&state.mode===post.mode)return answer(state,true);
  if(state.status!=="open")return refuse("target_not_open");
  m.points++;return answer({status:"confirmed",gen:g,mode:post.mode,point_id:"stakeout-"+m.points},false);
}
const STAKEOUT_MOCK_ACTIONS={
  confirm:stakeoutDecide,skip:stakeoutDecide,reopen:stakeoutDecide,
  use_project_points(post){
    const m=stakeoutMock,project=post.project_id,sets=m.sets[project]||[],set_id="so-00000001",part_id=set_id+"/1";
    if(sets.some(set=>set.set_id===set_id))return{body:{project_id:project,targets:0,remaining:0}};
    const first=STAKEOUT_SET_DOC.targets[0],source={filename:"/project-points",bytes:0,features:1,skipped_total:0};
    sets.push({...structuredClone(STAKEOUT_SET_DOC),project_id:project,set_id,source,
      parts:[{kind:"multipoint",part_id,name:"Measured points",coords_e8:[],coords_total:1}],
      targets:[{...first,part_id,seq:1,tid:part_id+"/1",name:"Synthetic measured point"}]});
    m.sets[project]=sets;
    return{body:{project_id:project,set_id,targets:1,remaining:0}};},
  select_target(post){const m=stakeoutMock;if(post.tid===null){m.selected=null;m.packet.target=null;return{body:{selected:null,changed:true,remembered:true}};}
    const target=stakeoutFindTarget(post.tid);if(!target)return{status:404,body:{error:"target_not_found",message:"No such target."}};
    const changed=!m.selected||m.selected.tid!==target.tid;m.selected=target;m.packet.target={tid:target.tid,lat_e8:target.lat_e8,lon_e8:target.lon_e8,status:"open"};
    return{body:{selected:target,changed,remembered:true}};},
  set_order(post){const m=stakeoutMock,[set_id,part]=[post.part_id.split("/")[0],Number(post.part_id.split("/")[1])],list=new Set(m.orders[set_id]||[]);
    if(post.reversed)list.add(part);else list.delete(part);m.orders[set_id]=[...list].sort((a,b)=>a-b);if(!m.orders[set_id].length)delete m.orders[set_id];
    return{body:{part_id:post.part_id,reversed:post.reversed,remembered:true}};},
  delete_set(post){const m=stakeoutMock,project=post.project_id||tracking.active_project_id;m.sets[project]=(m.sets[project]||[]).filter(doc=>doc.set_id!==post.set_id);
    return{body:{deleted:post.set_id,cleanup:"done"}};},
};
async function stakeoutAnswer(route,queue,normal){
  const answer=queue&&queue.length?queue.shift():null;
  if(answer&&answer.delay)await new Promise(resolve=>setTimeout(resolve,answer.delay));
  if(answer&&answer.abort){if(answer.lost)normal();return route.abort("connectionfailed").catch(()=>{});}
  const json=(value,status)=>route.fulfill({status:status||200,contentType:"application/json",body:JSON.stringify(value)}).catch(()=>{});
  if(answer&&answer.raw!==undefined)return route.fulfill({status:answer.status||200,contentType:"application/json",body:answer.raw}).catch(()=>{});
  if(answer&&answer.status&&answer.status!==200)return json(answer.body,answer.status);
  const result=normal();return json(result.body,result.status);
}
async function stakeoutFixture(route,url,path,method){
  const m=stakeoutMock,body=method==="GET"?null:route.request().postDataJSON();
  if(path==="/api/stakeout/live"){
    const entry={at:Date.now(),open:++m.liveOpen};m.liveRequests.push(entry);m.liveMaxOpen=Math.max(m.liveMaxOpen,m.liveOpen);
    try{
      if(m.hold)await m.hold.promise;
      if(m.liveFail){await route.abort("connectionfailed").catch(()=>{});return;}
      const next=m.liveQueue.length?m.liveQueue.shift():null;
      if(next&&next.raw!==undefined){await route.fulfill({status:200,contentType:"application/json",body:next.raw}).catch(()=>{});return;}
      if(next&&next.status){await route.fulfill({status:next.status,contentType:"application/json",body:JSON.stringify(next.body)}).catch(()=>{});return;}
      let packet=next&&next.packet?next.packet:m.packet;
      if(!(next&&next.packet)&&m.autoSeq)packet={...packet,fix_seq:deviceSeq()};
      await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(packet)}).catch(()=>{});
    }finally{m.liveOpen--;}
    return;
  }
  if(path==="/api/stakeout/progress"&&m.progressLive&&m.progressFail==="abort")return route.abort("connectionfailed").catch(()=>{});
  if(path==="/api/stakeout/progress"&&m.progressLive&&m.progressFail)return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({error:"stakeout_busy",message:"Busy."})}).catch(()=>{});
  if(path==="/api/stakeout/progress"&&m.progressLive)return route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(stakeoutProgressBody(url.searchParams.get("project_id")))}).catch(()=>{});
  if(path==="/api/stakeout/export"){const query=Object.fromEntries(url.searchParams);m.exports.push(query);
    return route.fulfill({status:200,contentType:query.format==="csv"?"text/csv":"application/geo+json",headers:{"Content-Disposition":'attachment; filename="stakeout-'+query.project_id+"."+(query.format||"geojson")+'"'},
      body:query.format==="csv"?"tid,set_id\n":JSON.stringify({type:"FeatureCollection",kind:"stakeout_export",schema:1,project_id:query.project_id,features:[]})}).catch(()=>{});}
  if(path==="/api/stakeout/progress")return route.fulfill({status:m.progress?200:404,contentType:"application/json",body:JSON.stringify(m.progress||{error:"not_found",message:"No such stakeout endpoint."})}).catch(()=>{});
  if(path==="/api/stakeout/settings"&&method==="GET")return route.fulfill({contentType:"application/json",body:JSON.stringify({values:m.settings,defaults:{tolerance_m:0.1,fine_radius_m:5}})});
  if(path==="/api/stakeout/settings"&&method==="PUT"){m.settingsPuts.push(body);
    return stakeoutAnswer(route,m.settingsAnswers,()=>{Object.assign(m.settings,body);return{body:{values:m.settings,defaults:{tolerance_m:0.1,fine_radius_m:5}}};});}
  if(path==="/api/stakeout/import"&&method==="POST"){m.imports.push(body);
    return stakeoutAnswer(route,m.importAnswers,()=>({body:{set_id:"so-00000001",project_id:body.project_id,parts:body.parts.length,targets:body.targets.length,coords:0,skipped:body.source.skipped,skipped_total:body.source.skipped_total,bytes:1000,timing_ms:{}}}));}
  if(path==="/api/stakeout"&&method==="POST"){m.posts.push(body);
    return stakeoutAnswer(route,m.actionAnswers[body.action],()=>{const handler=STAKEOUT_MOCK_ACTIONS[body.action];return handler?handler(body):{status:400,body:{error:"unknown_action",message:"Unknown stakeout action."}};});}
  if(path==="/api/stakeout"&&method==="GET"){
    const projectId=url.searchParams.get("project_id")||tracking.active_project_id,setId=url.searchParams.get("set_id");
    if(setId){m.setRequests.push(setId);if(m.setDelay)await new Promise(resolve=>setTimeout(resolve,m.setDelay));
      const doc=(m.sets[projectId]||[]).find(item=>item.set_id===setId);
      return route.fulfill({status:doc?200:404,contentType:"application/json",body:JSON.stringify(doc||{error:"set_not_found",message:"No such set."})}).catch(()=>{});}
    m.overviewRequests.push(Date.now());
    return stakeoutAnswer(route,m.overviewAnswers,()=>({body:stakeoutOverviewBody(projectId)}));
  }
  return route.fulfill({status:404,contentType:"application/json",body:JSON.stringify({error:"not_found",message:"No such stakeout endpoint."})}).catch(()=>{});
}
let wifiScanCalls = 0, applyCalls = 0, failNextStatus = false, failLive = false, failProgress = false, finishMeasurement = null;
// Hanging live answers (#21b): blockLive() holds every /api/ui/live request until releaseLive(); lastLiveServedAt is the
// reference point of all timing assertions (the last answer the page really received), never the moment of blocking.
let holdLive=null,releaseLive=()=>{},lastLiveServedAt=0;
const blockLive=()=>{holdLive=new Promise(resolve=>{releaseLive=()=>{holdLive=null;resolve();};});};
// blockPolls() holds only the page's ordinary /api/ui/live polls (never verifyCapture's checks) until releasePolls().
let holdPolls=null,releasePolls=()=>{};
const blockPolls=()=>{holdPolls=new Promise(resolve=>{releasePolls=()=>{holdPolls=null;resolve();};});};
// Mutation answers carry only the live_status() keys (tracking.py:4478-4484), never current_fix/current_quality; trackingPosts counts every POST /api/tracking.
const LIVE_STATUS_KEYS=["revision","device_time","capacity","persistence","active_project","active_line","undo_candidate"];
let partialMutations=false,trackingPosts=0;
// mutateProjects (--router-cache-only): rename_project and delete_project change the project list like the device.
let mutateProjects=false;
// Capture fixture (#21c Task 4, active once captureState is set): actionAnswers answers the next POST of an action once
// ({delay,status,body,apply,abort,cancelable,tag}); the server's undo candidates form a stack checked like Tracker.undo_last
// (five fields, 409 for expect:null); liveAnswers patch the next /api/ui/live answers ({hang}, {status}, {delay}, {reboot}).
// checkAnswers go only to the page's own result checks (verifyCapture, marked by the harness's fetch wrapper).
let actionAnswers={},liveAnswers=[],checkAnswers=[],captureState=null,pendingCapture=null,signInPageDelay=0;
const trackingPostLog=[];
const serverUndoCandidate=()=>captureState&&captureState.stack.length?captureState.stack[captureState.stack.length-1]:null;
const syncCandidate=()=>{live.undo_candidate=serverUndoCandidate();};
const pushCandidate=candidate=>{captureState.stack.push(Object.assign({inventory_epoch:captureState.epoch,request_id:null},candidate));syncCandidate();return serverUndoCandidate();};
const projectRow=()=>tracking.projects.find(item=>item.id===(live.active_project||{}).id)||{};
// A point of a second browser: only the server state changes, the page learns it with its next poll.
const addForeignPoint=name=>{const order=++captureState.order;live.active_project.point_count+=1;projectRow().point_count=live.active_project.point_count;
  return pushCandidate({kind:"asset",feature_id:"f"+order,line_id:null,label:name,index:null,record_order:order,request_id:"other"});};
// A restore of the same inventory: same ids, indices and record orders, a new epoch, no request tags.
const replaceInventory=epoch=>{captureState.epoch=epoch;captureState.stack.forEach(item=>{item.inventory_epoch=epoch;item.request_id=null;});syncCandidate();};
const UNDO_FIELDS=["inventory_epoch","kind","feature_id","index","record_order"];
// #112 M2 (#126): the device's own capacity pause of the running line (recording -> paused/capacity_limit, the point store full).
const capacityTransition=()=>{const line=live.active_line;if(line){line.state="paused";line.pause_reason="capacity_limit";}
  live.capacity={...live.capacity,used:live.capacity.limit,remaining:0,percent:100,level:"full"};tracking.capacity=live.capacity;};
function applyCapture(post,tag){
  const action=post.action,line=live.active_line,requestId=tag===false?null:typeof tag==="string"?tag:post.request_id||null;
  if(action==="add_vertex"){line.vertex_count=(line.vertex_count||0)+1;const order=++captureState.order;
    return pushCandidate({kind:"vertex",feature_id:line.id,line_id:line.id,label:`${line.name} · V-${line.vertex_count}`,index:line.vertex_count,record_order:order,request_id:requestId});}
  if(action==="add_asset"){const order=++captureState.order,id="a"+order;live.active_project.point_count+=1;projectRow().point_count=live.active_project.point_count;
    pushCandidate({kind:"asset",feature_id:id,line_id:null,label:post.name||"Object point",index:null,record_order:order,request_id:requestId});return{id,name:post.name||null};}
  if(action==="start_line"){const order=++captureState.order;live.active_line={id:"ls"+order,name:post.name,state:"recording",recording_mode:post.recording_mode,vertex_count:0,length_m:0,recording_sec:0};
    live.active_project.line_count+=1;return{id:live.active_line.id,name:post.name,state:"recording",recording_mode:post.recording_mode};}
  if(action==="pause"||action==="resume"){line.state=action==="pause"?"paused":"recording";return{};}
  if(action==="finish"){captureState.stack=captureState.stack.filter(item=>item.line_id!==line.id);live.active_line=null;syncCandidate();return{};}
  if(action==="undo"){const top=serverUndoCandidate();
    if(post.expect===null||("expect" in post&&top&&UNDO_FIELDS.some(key=>top[key]!==post.expect[key])))return{status:409,body:{error:"undo_candidate_changed",message:"The last recorded point changed. Nothing was removed."}};
    if(!top)return{status:400,body:{error:"invalid_tracking_request",message:"No recorded point can be undone."}};
    captureState.stack.pop();if(top.kind==="asset"){live.active_project.point_count-=1;projectRow().point_count=live.active_project.point_count;}else if(line&&line.id===top.line_id)line.vertex_count-=1;syncCandidate();return{};}
  return{};
}
async function captureAnswer(route,post){
  const action=post.action,answer=actionAnswers[action]||{};delete actionAnswers[action];
  if(action==="cancel_measurement"){if(pendingCapture)pendingCapture();if(answer.abort)return route.abort("connectionreset");return route.fulfill({contentType:"application/json",body:"{}"});}
  let cancelled=false;
  // hold: a promise the test resolves to let the answer through (a response held back for as long as the test wants).
  if(answer.hold)await answer.hold;
  if(answer.delay)await new Promise(resolve=>{const timer=setTimeout(resolve,answer.delay);if(answer.cancelable)pendingCapture=()=>{cancelled=true;clearTimeout(timer);resolve();};});
  pendingCapture=null;
  if(cancelled)return route.fulfill({status:400,contentType:"application/json",body:JSON.stringify({error:"invalid_tracking_request",message:"Measurement cancelled."})});
  const apply=answer.apply??!(answer.abort||answer.status>=400);
  let result={};
  if(apply){result=applyCapture(post,answer.tag);if(answer.afterApply)answer.afterApply();if(result.status)return route.fulfill({status:result.status,contentType:"application/json",body:JSON.stringify(result.body)});}
  if(answer.abort)return route.abort("connectionreset");
  if(answer.status)return route.fulfill({status:answer.status,contentType:"application/json",body:JSON.stringify(answer.body||{})});
  if(answer.body)return route.fulfill({contentType:"application/json",body:JSON.stringify(answer.body)});
  const full=servedLive(),body=Object.assign({},result,post.request_id?{request_id:post.request_id}:{},{tracking_live:Object.fromEntries(LIVE_STATUS_KEYS.filter(key=>key in full).map(key=>[key,full[key]]))});
  return route.fulfill({contentType:"application/json",body:JSON.stringify(body)});
}
let projectDelay=0,mapDelay=0,accessDelay=0,mapRequests=0,rtcmOverride={};
// mapFail (--router-cache-only, #29b Task 7): /api/tracking/map answers 503; mapAbort (--project-loading-only, #91): its
// connection fails. archiveMock: archive_project moves the project into
// tracking.archives and reactivate_archive moves it back (projects keeps the removed entries); delete_archive removes the entry.
let mapFail=false,mapAbort=false;
const archiveMock={on:false,projects:{},deleteAnswer:null};
// #24-UI Task 7: GET /api/tracking (without a view) can be held until released or answered with an error.
let trackingHold=null,trackingFail=null;
// onTrackingRead (--router-cache-only, review #29b): called on every GET /api/tracking without a view before its answer, like
// a device that records between two reads.
let onTrackingRead=null;
const holdTracking=()=>{let release;const promise=new Promise(resolve=>{release=resolve;});trackingHold={promise,release};return trackingHold;};
// Height chain: one point is on the initial map load, a second arrives through the map delta.
let mapRevision=1;
// Map model (--router-cache-only, #29b Task 6): while mapModel.on, /api/tracking/map serves mapModel.maps[project] in full or
// the changes above since_revision (like Tracker.iter_map_data), /api/ui/live carries mapModel.revision, and a restore with
// mapModel.restore replaces the geometry of the same project ids and sets the revision back. mapFullOnDelta answers a request
// with since_revision in full (an exhausted change window). mapRequests counts full map requests, mapDeltaRequests the others.
const mapModel={on:false,revision:50,maps:{},changes:[],restore:null};
let mapFullOnDelta=false,mapDeltaRequests=0;
const mapModelFull=id=>({project_id:id,revision:mapModel.revision,truncated:false,profiles:{"profile-1a2b3c4d":profileLimits},
  ...structuredClone(mapModel.maps[id]||{lines:[],points:[]})});
const mapModelChange=(id,change)=>{mapModel.revision+=1;mapModel.changes.push({revision:mapModel.revision,project_id:id,...change});};
const mapModelAddPoint=(id,point)=>{mapModel.maps[id].points.push(point);mapModelChange(id,{op:"asset",point:structuredClone(point)});};
const mapModelAddVertex=(id,lineId,coordinate)=>{const line=mapModel.maps[id].lines.find(item=>item.id===lineId);line.coordinates.push(coordinate);
  line.vertex_count=line.coordinates.length;mapModelChange(id,{op:"vertex",line_id:lineId,coordinate});};
let mapLineName = "Line", lineWarnings = [];
let gateRequiredFix = "RTK_FIXED";
const fieldSetup={antenna_height_m:2,reference_frame:"",reference_frame_epoch:""};
const fieldSetupDefaults={antenna_height_m:1.8,reference_frame:"",reference_frame_epoch:""};
let fieldSetupPuts=[];
// Field setup (#24-UI Task 2): the device method of the gate mock, a log of every request, the number of answered
// /api/ui/live polls and held answers. holdNext(test) holds the next request that test() accepts after its body is
// computed (the answer keeps the state of its arrival) until release(); arrived resolves with that body.
let gateSamples=5,liveAnswered=0,gateWindow=5;
// liveVary (--router-cache-only): every answered /api/ui/live carries other satellites, sigma, correction age and streak
// values (never a different verdict), like a moving receiver; liveAnswered counts the answers.
let liveVary=false;
// epochTicks: the receiver delivers a new epoch with every answered /api/ui/live (fix_seq grows unless the fix is stale), so the
// local fix expiry (#112 B1, R-89 Q-C) sees a running receiver; off, a pinned fix_seq models a frozen one.
let epochTicks=false,epochSeq=0;
const requestLog=[],requestHolds=[];
// holdNext(test, status): with a status the held request is answered with that HTTP error instead of its body.
const holdNext=(test,status)=>{const entry={test,status};entry.arrived=new Promise(resolve=>{entry.arrive=resolve;});entry.released=new Promise(resolve=>{entry.release=resolve;});requestHolds.push(entry);return entry;};
// Extra object points of project p1's map (WP4 B --stakeout-actions-only: a stakeout point in the point list).
let extraMapPoints=[];
const deltaPoint={ id: "a3", type: "valve", name: "Valve 3", note: "Via delta", coordinate: [800080000, 5000080000, 120000], chainage_m: 4.5,
  measurement: { precision: "e8", profile_id: "profile-1a2b3c4d", fix_quality: 4, fix_status: "RTK_FIXED", satellites: 17, hdop: .9,
    geoid_sep_mm: 47100, alt_ellipsoid_mm: 167100, antenna_height_mm: 1800, quality: { accepted: true, reasons: [] },
    recorded_at: 12, recorded_at_utc: "2000-01-01T00:00:12Z", clock_unsynced: true } };
let labelWifiQr="WIFI:T:WPA;S:RTK-1A2B-SETUP;P:PASS\\;WORD;;";
// Connections (#24-UI Task 4): failNext[path] answers the next request of that path (also /qr.js) with that HTTP status;
// the TCP authentication and the stream key follow PUT /api/tcp-auth and POST /api/stream-token/rotate like the device.
const failNext={};
let tcpAuthRequired=true,streamToken="TOKEN",streamRotations=0;
let projectTargetDeviceId="dev-1";

// Frame assignment fixtures (--frame-assignment-only, #39): the three POST /api/tracking actions, an optional 409,
// live answers that carry the assignment, and a second project p2 as the active one. Inert unless frameMock.on.
const FRAME_NAME="ETRS89 (example)",FRAME_TOKEN="0123456789abcdef",FRAME_ASSIGNMENT_TOKEN="fedcba9876543210";
const frameMock={on:false,conflictNext:false,posts:[],trackingGets:0,otherActive:false,previewTotal:3397,scopeToken:FRAME_TOKEN};
const framePreview=()=>({total:frameMock.previewTotal,new_unknown:frameMock.previewTotal,vertices:frameMock.previewTotal-1,points:1,
  lines:[{id:"l1",name:mapLineName,count:frameMock.previewTotal-1}],more_lines:0,other_unknown:134,assignment:null,scope_token:frameMock.scopeToken});
const frameSummary=(count,body)=>({reference_frame:body.reference_frame,reference_frame_epoch:body.reference_frame_epoch||"",count,
  assigned_at:2000100,assigned_at_utc:"2026-10-27T10:00:00Z",token:FRAME_ASSIGNMENT_TOKEN});
// Sets the p1 entry of /api/tracking: undefined removes the key, null states "none" explicitly.
function frameSetProject(assignment){
  const project=tracking.projects[0];
  if(assignment)Object.assign(project,{frames:{[assignment.reference_frame]:assignment.count,unknown:134},mixed_frames:true,unknown_frames:false,frame_assignment:assignment});
  else{Object.assign(project,{frames:{unknown:3531},mixed_frames:false,unknown_frames:true});if(assignment===null)project.frame_assignment=null;else delete project.frame_assignment;}
}
// What the live feed of the active project p1 says about the assignment (without touching /api/tracking).
function frameSetLive(assignment){if(live.active_project&&live.active_project.id==="p1")live.active_project.frame_assignment=assignment;}
function frameReset(){
  frameSetProject(undefined);
  Object.assign(frameMock,{conflictNext:false,posts:[],trackingGets:0,otherActive:false,previewTotal:3397,scopeToken:FRAME_TOKEN});
  tracking.active_project_id="p1";
  live.active_project={id:"p1",name:"Project",line_count:1,point_count:1,frame_assignment:null};
}
function frameSetOtherActive(){
  frameMock.otherActive=true;
  tracking.active_project_id="p2";
  live.active_project={id:"p2",name:"Archive",line_count:0,point_count:0,frame_assignment:null};
}
async function frameTrackingPost(route){
  const body=route.request().postDataJSON(),json=(value,status=200)=>route.fulfill({status,contentType:"application/json",body:JSON.stringify(value)});
  frameMock.posts.push(body);
  if(body.action==="frame_assignment_preview")return json(framePreview());
  if(body.action==="assign_reference_frame"){
    if(frameMock.conflictNext||body.scope_token!==frameMock.scopeToken){
      frameMock.conflictNext=false;frameMock.previewTotal=3398;frameMock.scopeToken="abcdef0123456789";
      return json({error:"frame_scope_changed",message:"The points of this project changed during the check; review the assignment again."},409);
    }
    const summary=frameSummary(body.expected_count,body);
    frameSetProject(summary);frameSetLive(summary);
    return json({project_id:body.project_id,frame_assignment:summary,tracking_live:frameServedLive()});
  }
  assert.strictEqual(body.action,"revoke_reference_frame","frame mock: unexpected action");
  frameSetProject(undefined);frameSetLive(null);
  return json({project_id:body.project_id,frame_assignment:null,tracking_live:frameServedLive()});
}
// Like the live feed: the tally of the active project comes from the project list, the assignment from live.
function frameServedLive(){
  const listed=tracking.projects.find(item=>item.id===live.active_project.id)||{};
  return{...servedLive(),active_project:{frames:listed.frames,mixed_frames:listed.mixed_frames,unknown_frames:listed.unknown_frames,...live.active_project}};
}
// Field flow fixtures (--field-flow-only, #24-UI Task 11): one device model every browser context shares. The measurement
// method, the antenna height and the reference frame live in flow.defaults; the PUTs of the gate and of the field setup write
// into it and /api/ui/live serves it. Inert unless flow.on.
const flow={on:false,defaults:{samples:5,antenna_height_m:0,reference_frame:"",reference_frame_epoch:""},service:undefined,putDelay:0};
function flowPublish(){
  live.measurement_defaults={...flow.defaults};gateSamples=flow.defaults.samples;
  Object.assign(fieldSetup,{antenna_height_m:flow.defaults.antenna_height_m,reference_frame:flow.defaults.reference_frame,reference_frame_epoch:flow.defaults.reference_frame_epoch});
  if(flow.service!==undefined)live.frame_suggestion=flowSuggestion();
}
// Frame suggestions (--frame-suggestion-only, #38b): flow.service is the 1300 announcement of the correction service
// ({frame, epoch, anchor}); null = no 1300, undefined = the suggestion keys are not served at all. flowSuggestion applies
// the rule of RtcmCounter.frame_suggestion (E8) to the device values: new without a frame, matches on an exactly equal frame
// and an empty or equal epoch, differs otherwise (also when only the epoch differs); no case folding.
// flow.putDelay holds a field setup PUT before the device applies it.
function flowSuggestion(){
  const service=flow.service;
  if(!service)return null;
  const frame=String(flow.defaults.reference_frame||"").trim(),epoch=String(flow.defaults.reference_frame_epoch||"").trim();
  const state=!frame?"new":frame===service.frame&&(!service.epoch||service.epoch===epoch)?"matches":"differs";
  return{reference_frame:service.frame,reference_frame_epoch:service.epoch||"",anchor:service.anchor||null,state};
}
function flowWrite(path,method,route){
  if(method!=="PUT")return;
  const put=route.request().postDataJSON();
  if(path==="/api/measurement-gate"&&put&&"samples" in put)flow.defaults.samples=put.samples;
  if(path==="/api/field-setup"&&put){
    if("antenna_height_m" in put)flow.defaults.antenna_height_m=Number(put.antenna_height_m);
    for(const key of ["reference_frame","reference_frame_epoch"])if(key in put)flow.defaults[key]=String(put[key]);
  }
  flowPublish();
}
// Activating a project sets it as the active one like the device; the answer carries the live_status() keys.
function flowSelectProject(route){
  const project=tracking.projects.find(item=>item.id===route.request().postDataJSON().project_id);
  tracking.active_project_id=project.id;
  live.active_project={id:project.id,name:project.name,line_count:project.line_count,point_count:project.point_count};
  live.revision=(live.revision||1)+1;
  const full=servedLive();
  return route.fulfill({contentType:"application/json",body:JSON.stringify({tracking_live:Object.fromEntries(LIVE_STATUS_KEYS.filter(key=>key in full).map(key=>[key,full[key]]))})});
}
// Mobile layout fixtures (--mobile-layout-only): widths, a long name without a break opportunity, three archives.


const LONG_UNBROKEN="Unbroken_name_without_any_spaces_0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJ";
const mobileArchives=[
  {id:"ar1",project_id:"x1",name:"Old",point_count:3,line_count:1,schema_version:5,size_bytes:1200,archived_at:100},
  {id:"ar2",project_id:"x2",name:"North ring utility corridor section south-west extension stage 7b",point_count:12345,line_count:678,schema_version:4,size_bytes:99999,archived_at:200},
  {id:"ar3",project_id:"x3",name:LONG_UNBROKEN,point_count:0,line_count:0,schema_version:5,size_bytes:10,archived_at:300}];
// Large project p3: 40 lines and 120 object points (map preview simplified), first line and point with the long name.
const largeMap={revision:1,truncated:true,profiles:{"profile-1a2b3c4d":profileLimits},
  lines:Array.from({length:40},(_,i)=>{const x=800000000+(i%8)*20000,y=5000000000+Math.floor(i/8)*20000;
    return{id:"lb"+i,name:i===0?LONG_UNBROKEN:"Line "+i,state:"finished",vertex_count:3,length_m:4.2,
      coordinates:[[x,y,100000],[x+10000,y+5000,100100],[x+20000,y+10000,100200]]};}),
  points:Array.from({length:120},(_,i)=>({id:"pb"+i,type:["valve","hydrant","manhole","marker"][i%4],name:i===0?LONG_UNBROKEN:"Point "+i,
    note:"Large project point",coordinate:[800000000+(i%12)*15000,5000000000+Math.floor(i/12)*15000,100000],chainage_m:i+.5,measurement:deltaPoint.measurement}))};
const largeProject={id:"p3",name:LONG_UNBROKEN,line_count:40,point_count:120,created_at:700,updated_at:710,
  frames:{"ETRS89 (synthetic)":100,"WGS84/ITRF":20},mixed_frames:true,unknown_frames:false};
// /api/log fixture: the log keeps its own history so the browser tests can compare the ring with the DOM.
let logSerial=0,logInitial=1,logBurst=0,logDelay=0,logGeneration=0,failLog=false,logInFlight=0,logMaxInFlight=0,logRequests=0,logSeenGeneration=0,logAll=[],logLevels=false,vertexStep=null;
const logEntry=n=>({elapsed_sec:n,level:"INFO",source:"SYS",message:"entry "+n});
async function logFixture(route,hasCursor){
  logInFlight+=1;logRequests+=1;logMaxInFlight=Math.max(logMaxInFlight,logInFlight);
  try{
    if(logDelay)await new Promise(resolve=>setTimeout(resolve,logDelay));
    if(failLog)return await route.abort("connectionfailed").catch(()=>{});
    if(logSeenGeneration!==logGeneration){logSeenGeneration=logGeneration;logAll=[];}
    let entries;
    if(!hasCursor&&logInitial===1){entries=[{elapsed_sec:1,level:"INFO",source:"SYS",message:"ready"}];if(logLevels)entries.push({elapsed_sec:2,level:"WARN",source:"WIFI",message:"weak signal"},{elapsed_sec:3,level:"ERROR",source:"NTRIP",message:"connection lost"});if(!logAll.length)logAll.push(...entries);}
    else if(!hasCursor){while(logAll.length<logInitial)logAll.push(logEntry(logAll.length));entries=logAll.slice(-logInitial);}
    else{entries=[];for(let i=0;i<logBurst;i++){const item=logEntry(logAll.length);logAll.push(item);entries.push(item);}}
    logSerial=logAll.length;
    // A page change may cancel the request before the late answer is written.
    await route.fulfill({contentType:"application/json",body:JSON.stringify({entries,cursor:"0:"+logSerial,generation:logGeneration})}).catch(()=>{});
  }finally{logInFlight-=1;}
}
// Verdict fixture: every answer that carries current_quality gets reasons that fit its accepted flag, so the
// checklist (which judges only the server reasons) and the flag never disagree by accident.
// fixtureReasons mirrors the live part of tracking.quality_check; setVerdict() names reasons explicitly,
// rawVerdict lets a test serve a deliberately contradicting accepted flag.
let verdictReasons=null,rawVerdict=false;
function fixtureReasons(fix,limits){
  const f=fix||{},reasons=[],qual=Number(f.qual||0),required=limits.fix_quality||"RTK_FIXED",
    allowed=({RTK_FIXED:[4],RTK_FLOAT:[4,5],DGPS:[2,4,5]})[required]||[4];
  if(f.lat==null||f.lon==null)reasons.push("no_position");
  if(!allowed.includes(qual))reasons.push(required==="RTK_FIXED"?"rtk_fixed_required":"required_fix_not_met");
  if(Number(f.sats||0)<limits.min_satellites)reasons.push("too_few_satellites");
  if(f.hdop==null||Number(f.hdop)>limits.max_hdop)reasons.push("hdop_too_high");
  if(f.alt==null)reasons.push("altitude_required");
  if(f.correction_age_sec!=null&&Number(f.correction_age_sec)>limits.max_correction_age_sec)reasons.push("corrections_too_old");
  const receiver=f.receiver_accuracy;
  if(!receiver)reasons.push("gst_required");
  else{
    if(Number(receiver.horizontal_sigma_m)>limits.max_gst_horizontal_sigma_m)reasons.push("gst_horizontal_error_too_high");
    if(Number(receiver.altitude_sigma_m)>limits.max_gst_vertical_sigma_m)reasons.push("gst_vertical_error_too_high");
  }
  return reasons;
}
const setVerdict=reasons=>{verdictReasons=reasons;};
const clearVerdict=()=>{verdictReasons=null;rawVerdict=false;};
function servedQuality(){
  if(live.current_quality==null)return live.current_quality;
  const quality=live.current_quality,reasons=verdictReasons||(quality.accepted?[]:fixtureReasons(live.current_fix,quality.limits));
  if(quality.accepted===false&&!verdictReasons&&!reasons.length)throw new Error("fixture verdict without a reason");
  return {...quality,reasons,accepted:rawVerdict?quality.accepted:reasons.length===0};
}
// Like the device (R-40), every served fix carries its own age and a sequence. A fixture that models freshness itself
// (fix_age_ms given) is served as it is; any other fix is a current epoch on every answer: age 0 and a sequence that grows
// past the fixture's own (R-58: the app ages the fix epoch, not the arrival of an answer).
// One device fix sequence for polls, tracking answers and stakeout packets (the stakeout mock's seq), as on the device.
const deviceSeq=(min=0)=>stakeoutMock.seq=Math.max((stakeoutMock.seq||0)+1,min);
const servedFix=fix=>!fix||typeof fix!=="object"?fix:Number.isFinite(fix.fix_age_ms)?{...fix,fix_seq:Number.isFinite(fix.fix_seq)?fix.fix_seq:deviceSeq()}:{...fix,fix_age_ms:0,fix_seq:deviceSeq(Number.isFinite(fix.fix_seq)?fix.fix_seq:0)};
const servedLive=()=>({...live,current_fix:servedFix(live.current_fix),current_quality:servedQuality(),gnss_accuracy:live.gnss_accuracy||{state:"receiving",attempts:0}});
async function fixture(route) {
  const url = new URL(route.request().url()),
    path = url.pathname,
    method = route.request().method();
  requestLog.push({path,method,search:url.search,body:method==="GET"?null:route.request().postData()});
  if(FONT_PATHS.includes(path))return rawFont(route,{root});
  if(stakeoutMock.on&&path.startsWith("/api/stakeout"))return stakeoutFixture(route,url,path,method);
  if (path === "/api/events") {
    streamMock.requests.push(Date.now());
    if (!streamMock.frame) return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ error: "not_found", message: "Not found" }) });
    await new Promise(resolve => setTimeout(resolve, streamMock.delay));
    return route.fulfill({ status: 200, contentType: "text/event-stream", headers: { "Cache-Control": "no-store" },
      body: "retry: 60000\n:ok\n\nevent: live\ndata: " + JSON.stringify(streamMock.frame) + "\n\n" }).catch(() => {});
  }
  if (failNext[path]) {
    const code = failNext[path];
    delete failNext[path];
    return route.fulfill({ status: code, contentType: "application/json", body: JSON.stringify({ error: "unavailable", message: "Temporarily unavailable" }) });
  }
  // signInPageDelay (--feedback-only): a slow sign-in page like the device's keeps the redirect pending for that long.
  if (path === "/") {
    if (signInPageDelay && url.searchParams.has("return")) await new Promise(resolve => setTimeout(resolve, signInPageDelay));
    return route.fulfill({ contentType: "text/html", body: html });
  }
  // A small page without app code: the known predecessor of a first visit (--navigation-only).
  if (path === "/__history-start")
    return route.fulfill({ contentType: "text/html", body: "<!doctype html><title>history start</title><p>history start</p>" });
  if (["/app.js", "/app.css", "/i18n.js", "/i18n-pl.json", "/qr.js"].includes(path)) {
    // An asset can be held like an API answer (the QR module while the page changes).
    const heldAsset = requestHolds.find(entry => entry.test(path, method, url));
    if (heldAsset) { requestHolds.splice(requestHolds.indexOf(heldAsset), 1); heldAsset.arrive(null); await heldAsset.released; }
    const source = fs.readFileSync(root + path, "utf8");
    let served = source;
    if(path==="/app.js"){served=source.replace(/\}\)\(\);\n$/,'window.__rtkFieldSetupTest={editMeasurementGate,resetMeasurementGate,guard:fieldSetupDirtyGuard};\n})();\n');}
    if (path === "/app.js" && process.argv.includes("--feedback-only")) { served = source.replace(/\}\)\(\);\n$/, FEEDBACK_HOOK + "})();\n"); assert.notStrictEqual(served, source, "app.js must end with })(); for the feedback test access"); }
    if(path==="/app.js"&&process.argv.includes("--session-map-only")){
      served=source.replace(/\}\)\(\);\n$/,'window.__sessionMapTest={feed:acceptLive,buffer:sessionSurvey,store};\n})();\n');
      assert.notStrictEqual(served,source,"session map test access inserted");
    }
    return route.fulfill({
      contentType: path.endsWith(".js") ? "application/javascript" : path.endsWith(".json") ? "application/json" : "text/css",
      body: served,
    });
  }
  if(path==="/api/field-diagnostics"){
    if(method==="POST"){
      assert.strictEqual(route.request().headers()["x-csrf-token"],"csrf");
      if(failFieldPost)return route.fulfill({status:500,contentType:"application/json",body:JSON.stringify({message:typeof failFieldPost==="string"?failFieldPost:"storage busy"})});
      const value=route.request().postDataJSON();
      if(value.action==="delete"){
        fieldDeleteBodies.push(route.request().postData());
        if(fieldDeleteHold){const hold=fieldDeleteHold;fieldDeleteHold=null;hold.arrive();await hold.promise;}
        if(fieldDeleteMode==="busy")return route.fulfill({status:409,contentType:"application/json",body:JSON.stringify({error:"diagnostics_busy",message:"Stop field diagnostics and wait for any download or deletion to finish."})});
        if(fieldDeleteMode==="partial"){
          Object.assign(fieldStatus,{segments:1,stored_bytes:131072,error:"delete_failed"});live.field_diagnostics=fieldStatus;
          return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({error:"diagnostics_storage_error",message:"Some field diagnostics recordings could not be deleted.",status:fieldStatus,freed_bytes:262144})});
        }
        const freed=fieldStatus.stored_bytes;
        Object.assign(fieldStatus,{segments:0,stored_bytes:0,error:null});live.field_diagnostics=fieldStatus;
        return route.fulfill({contentType:"application/json",body:JSON.stringify(Object.assign({},fieldStatus,{freed_bytes:freed,delete_ms:40,loop_lag_max_ms:12}))});
      }
      if(value.action==="start")fieldStatus.enabled=true;
      if(value.action==="stop")fieldStatus.enabled=false;
      if(value.action==="mark")fieldMarkers.push(value.label);
      live.field_diagnostics=fieldStatus;
    }else if(fieldGetHold){
      // The answer is the state at request time; it arrives after the hold is released (a late poll).
      const hold=fieldGetHold,snapshot=JSON.stringify(fieldStatus);fieldGetHold=null;hold.arrive();await hold.promise;
      return route.fulfill({contentType:"application/json",body:snapshot});
    }
    return route.fulfill({contentType:"application/json",body:JSON.stringify(fieldStatus)});
  }
  if(path==="/api/tracking"&&method==="GET"&&projectDelay)await new Promise(resolve=>setTimeout(resolve,projectDelay));
  if(path==="/api/tracking"&&method==="GET"&&!url.searchParams.has("view")){
    if(onTrackingRead)onTrackingRead();
    if(trackingHold)await trackingHold.promise;
    if(trackingFail)return route.fulfill({status:trackingFail.status,contentType:"application/json",body:JSON.stringify(trackingFail.body)});
  }
  if(path==="/api/access"&&method==="GET"&&accessDelay)await new Promise(resolve=>setTimeout(resolve,accessDelay));
  if(path==="/api/tracking/map"){if(url.searchParams.has("since_revision"))mapDeltaRequests++;else mapRequests++;if(mapDelay)await new Promise(resolve=>setTimeout(resolve,mapDelay));}
  if(path==="/api/tracking/map"&&mapFail)return route.fulfill({status:503,contentType:"application/json",body:JSON.stringify({error:"storage_busy",message:"Storage maintenance in progress. Please wait."})});
  if(path==="/api/tracking/map"&&mapAbort)return route.abort("failed").catch(()=>{});
  if (path === "/api/log") return logFixture(route, url.searchParams.has("cursor"));
  let body = {};
  if (path === "/api/tracking" && method === "POST") { trackingPosts++; trackingPostLog.push(route.request().postDataJSON()); }
  if (mutateProjects && path === "/api/tracking" && method === "POST") {
    const post = route.request().postDataJSON();
    if (post.action === "rename_project") tracking.projects.forEach(item => { if (item.id === post.project_id) item.name = post.name; });
    if (post.action === "delete_project") tracking.projects = tracking.projects.filter(item => item.id !== post.project_id);
  }
  if (frameMock.on && path === "/api/tracking" && method === "GET" && !url.searchParams.has("view")) frameMock.trackingGets++;
  if (frameMock.on && path === "/api/tracking" && method === "POST") return frameTrackingPost(route);
  if (flow.on && flow.putDelay && path === "/api/field-setup" && method === "PUT") await new Promise(resolve => setTimeout(resolve, flow.putDelay));
  if (mapModel.on && mapModel.restore && path === "/api/tracking" && method === "POST" && route.request().postDataJSON().action === "restore") {
    mapModel.maps = structuredClone(mapModel.restore); mapModel.restore = null; mapModel.revision = 5; mapModel.changes = [];
    const projects = Object.entries(mapModel.maps).map(([id, map]) => ({ id, feature_count: map.points.length }));
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ projects, legacy_values_skipped: 0 }) });
  }
  if (archiveMock.on && path === "/api/tracking" && method === "POST") {
    const post = route.request().postDataJSON();
    if (post.action === "archive_project") {
      const project = tracking.projects.find(item => item.id === post.project_id);
      archiveMock.projects["arc-" + project.id] = project;
      tracking.projects = tracking.projects.filter(item => item !== project);
      tracking.archives = [...tracking.archives, { id: "arc-" + project.id, project_id: project.id, name: project.name, point_count: project.point_count,
        line_count: project.line_count, schema_version: 5, size_bytes: 900, archived_at: 400 }];
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ tracking_live: servedLive() }) });
    }
    if (post.action === "delete_archive") {
      // deleteAnswer: a one-time replacement of the answer (status and body); the archive stays then.
      if (archiveMock.deleteAnswer) {
        const answer = archiveMock.deleteAnswer;
        archiveMock.deleteAnswer = null;
        return route.fulfill({ status: answer.status, contentType: "application/json", body: JSON.stringify(answer.body) });
      }
      tracking.archives = tracking.archives.filter(item => item.id !== post.archive_id);
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ archive_id: post.archive_id, freed_bytes: 900,
        stakeout_cleanup: "done", tracking_live: servedLive() }) });
    }
    if (post.action === "reactivate_archive") {
      tracking.projects = [...tracking.projects, archiveMock.projects[post.archive_id]];
      tracking.archives = tracking.archives.filter(item => item.id !== post.archive_id);
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ tracking_live: servedLive() }) });
    }
  }
  if (flow.on) flowWrite(path, method, route);
  if (flow.on && path === "/api/tracking" && method === "POST" && route.request().postDataJSON().action === "select_project") return flowSelectProject(route);
  if (frameMock.on && frameMock.otherActive && path === "/api/ui/live") live.revision = (live.revision || 1) + 1;
  if (captureState && path === "/api/tracking" && method === "POST") return captureAnswer(route, route.request().postDataJSON());
  if (path === "/api/ui/live" && failLive) return route.abort("connectionfailed");
  if(path==="/api/ui/live"&&holdLive){await holdLive;return route.abort("timedout").catch(()=>{});}
  let livePatch=null;
  const checkRequest=path==="/api/ui/live"&&route.request().headers()["x-rtk-check"]==="1";
  if(path==="/api/ui/live"&&holdPolls&&!checkRequest){await holdPolls;return route.abort("timedout").catch(()=>{});}
  if(path==="/api/ui/live"&&(checkRequest&&checkAnswers.length||liveAnswers.length)){
    const entry=checkRequest&&checkAnswers.length?checkAnswers.shift():liveAnswers.shift();
    if(entry.next)liveAnswers=entry.next.slice();
    if(entry.reboot&&captureState)captureState.stack.forEach(item=>{item.request_id=null;});
    if(entry.hang)return new Promise(()=>{});
    if(entry.delay)await new Promise(resolve=>setTimeout(resolve,entry.delay));
    if(entry.status)return route.fulfill({status:entry.status,contentType:"application/json",body:"{}"});
    livePatch=Object.fromEntries(Object.entries(entry).filter(([key])=>!["reboot","delay","next"].includes(key)));
  }
  if (path === "/api/ui/live") {
    // Like the server, live carries the frame tally of the active project (the same numbers /api/tracking lists).
    const listed = live.active_project && tracking.projects.find(item => item.id === live.active_project.id) || {};
    body = { ...servedLive(), active_project: live.active_project && { frames: listed.frames, mixed_frames: listed.mixed_frames, unknown_frames: listed.unknown_frames, ...live.active_project } };
    if (mapModel.on) body.revision = mapModel.revision;
    if (livePatch) Object.assign(body, livePatch);
    if (epochTicks && body.current_fix && !body.current_fix.stale) {
      epochSeq = Math.max(epochSeq + 1, Number(body.current_fix.fix_seq) || 0);
      body.current_fix = { ...body.current_fix, fix_seq: epochSeq };
    }
    if (liveVary) {
      const n = liveAnswered;
      body.current_fix = { ...body.current_fix, sats: 12 + n % 3, correction_age_sec: 1 + (n % 4) / 10,
        receiver_accuracy: { horizontal_sigma_m: 0.01 + (n % 5) / 1000, altitude_sigma_m: 0.02 } };
      body.quality_streak = { gate_streak_sec: 20 + n };
    }
    lastLiveServedAt=Date.now();
  }
  else if (path === "/status" && failNextStatus) {
    failNextStatus = false;
    return route.fulfill({ status: 503, contentType: "application/json", body: '{"message":"temporary"}' });
  }
  else if (path === "/status") body = status;
  else if (path === "/api/tracking/map" && mapModel.on) {
    const id = url.searchParams.get("project_id"), since = url.searchParams.get("since_revision");
    body = since === null || mapFullOnDelta ? mapModelFull(id) : { project_id: id, revision: mapModel.revision, delta: true, profiles: {},
      changes: mapModel.changes.filter(change => change.revision > Number(since) && change.project_id === id).map(({ revision, project_id, ...change }) => change) };
  }
  else if (path === "/api/tracking/map" && url.searchParams.has("since_revision"))
    body = { delta: true, revision: mapRevision, changes: mapRevision > 1 ? [{ op: "asset", point: deltaPoint }] : [] };
  else if (path === "/api/tracking/map" && url.searchParams.get("project_id") === "p3") body = largeMap;
  else if (path === "/api/tracking/map")
    body = url.searchParams.get("project_id") === "p2" ? { lines: [], points: [], truncated: false, revision: 1 } : {
      revision: 1,
      lines: [
        {
          id: "l1",
          name: mapLineName,
          coordinates: [
            [800000000, 5000000000, 100000],
            [800100000, 5000100000, 101000],
          ],
        },
      ],
      profiles: { "profile-1a2b3c4d": profileLimits },
      points: [{ id: "a1", type: "valve", name: "Valve 1", note: "North side", coordinate: [800000000, 5000000000, 100000], chainage_m: 2.5,
        receiver_accuracy: { horizontal_sigma_m: 0.012, altitude_sigma_m: .024 },
        measurement: { precision: "e8", profile_id: "profile-1a2b3c4d", fix_quality: 4, fix_status: "RTK_FIXED", satellites: 18,
          hdop: .7, correction_age_sec: .8, station_id: "0054",
          geoid_sep_mm: 47100, alt_ellipsoid_mm: 147100, antenna_height_mm: 1800,
          recorded_at: 841057764, recorded_at_utc: "2026-08-26T11:09:24Z", clock_unsynced: false,
          receiver_accuracy: { source: "NMEA_GST", horizontal_sigma_mean_m: .012,
            vertical_sigma_mean_m: .024, samples: 5, expected_samples: 5 },
          accuracy_observation: { samples: 5, duration_sec: 4.2 },
          quality: { accepted: true, reasons: [] } } },
      { id: "a2", type: "valve", name: "Valve 2", note: "Converted", coordinate: [800050000, 5000050000, 100500], chainage_m: 3.5,
        measurement: { precision: "legacy_float32", profile_id: "profile-deadbeef", fix_quality: 4, fix_status: "RTK_FIXED", satellites: 16,
          hdop: .8, quality: { accepted: true, reasons: [] } } }, ...(mapRevision > 1 ? [deltaPoint] : []), ...extraMapPoints],
    };
  else if (path === "/api/tracking/line" && (url.searchParams.get("line_id") || "").startsWith("lb")) {
    const line = largeMap.lines.find(item => item.id === url.searchParams.get("line_id")) || largeMap.lines[0];
    body = { id: line.id, name: line.name, vertex_count: 3, legacy_vertex_count: 0, quality_accepted_count: 3, quality_total_count: 3, warnings: [],
      vertices: [1, 2, 3].map(number => ({ number, precision: "e8", fix_status: "RTK_FIXED", satellites: 18, hdop: 0.7, correction_age_sec: 1, segment_length_m: 1,
        recorded_at: 841057764, recorded_at_utc: "2026-08-26T11:09:24Z", clock_unsynced: false, receiver_accuracy: { horizontal_sigma_m: 0.01, altitude_sigma_m: 0.02 } })),
      has_more_vertices: false };
  } else if (path === "/api/tracking/line") {
    const offset = Number(url.searchParams.get("offset") || 0);
    body = {
      id: "l1",
      name: mapLineName,
      vertex_count: 30,
      legacy_vertex_count: 1,
      quality_accepted_count: 30,
      quality_total_count: 30,
      warnings: lineWarnings,
      vertices: [
        {
          number: offset + 1,
          precision: offset === 0 ? "e8" : "legacy_float32",
          fix_status: "RTK_FIXED",
          satellites: 18,
          hdop: 0.7,
          correction_age_sec: 1,
          segment_length_m: 1,
          recorded_at: offset === 0 ? 841057764 : 12,
          recorded_at_utc: offset === 0 ? "2026-08-26T11:09:24Z" : "2000-01-01T00:00:12Z",
          clock_unsynced: offset !== 0,
          ...(vertexStep != null && offset === 0 ? { vertical_step_m: vertexStep } : {}),
          receiver_accuracy: {
            horizontal_sigma_m: 0.01,
            altitude_sigma_m: 0.02,
          },
        },
      ],
      has_more_vertices: offset === 0,
    };
  } else if (path === "/api/tracking" && method === "POST" && route.request().postDataJSON().action === "archive_project") {
    const id=route.request().postDataJSON().project_id;
    assert.notStrictEqual(id,tracking.active_line&&tracking.active_project_id);
    const project=tracking.projects.find(item=>item.id===id);
    tracking.projects=tracking.projects.filter(item=>item.id!==id);
    live.capacity={...live.capacity,used:live.capacity.used-project.feature_count,
      remaining:live.capacity.remaining+project.feature_count,level:"ok"};
    tracking.capacity=live.capacity;
    body={tracking_live:servedLive()};
  } else if (path === "/api/tracking" && method === "POST" && route.request().postDataJSON().action === "select_project") {
    // Activating sets the active project like the server; the answer is the tracking state.
    tracking.active_project_id = route.request().postDataJSON().project_id;
    body = { ...tracking };
  } else if (path === "/api/tracking" && method === "POST" && route.request().postDataJSON().action === "add_vertex") {
    await new Promise(resolve => { finishMeasurement = resolve; });
    body = { tracking_live: servedLive() };
  } else if (partialMutations && path === "/api/tracking" && method === "POST") {
    live.revision = (live.revision || 1) + 1;
    const full = servedLive();
    body = { ok: true, tracking_live: Object.fromEntries(LIVE_STATUS_KEYS.filter(key => key in full).map(key => [key, full[key]])) };
  } else if (path === "/api/tracking" && url.searchParams.get("view") === "progress") {
    if (failProgress) return route.abort("connectionfailed");
    body = { current_fix: live.current_fix, current_quality: servedQuality(),
      measurement_progress: live.measurement_progress, ...(live.network ? { network: live.network } : {}) };
  } else if (path === "/api/tracking" && url.searchParams.get("view") === "name_check") {
    const name = url.searchParams.get("name");
    body = { available: name !== "Valve 1", existing: name === "Valve 1" ? "Valve 1" : null };
  } else if (path === "/api/tracking") body = { ...tracking, current_quality: { ...servedQuality(), limits: tracking.current_quality.limits } };
  else if (path === "/api/session") body = { csrf_token: "csrf" };
  else if (path === "/api/config" && method === "PUT") {
    const put = route.request().postDataJSON();
    // Only a Wi-Fi change still needs the staged apply; caster edits are live (#23b).
    body = { pending: false, restart_required: put.wifi_ssid !== "Field", applied: true, staged: false };
  } else if (path === "/api/config")
    body = {
      wifi_ssid: "Field",
      wifi_pass_set: true,
      wifi_networks: [{ ssid: "Fallback", password_set: true }],
      ntrip_host: "caster",
      ntrip_port: 2101,
      ntrip_fallback_port: 2101,
      ntrip_mount: "MOUNT",
      ntrip_user: "user",
      ntrip_pass_set: true,
      staging: { revision: "c0ffee01-0", keys: [], restart_required: false },
    };
  else if (path === "/api/config-result") body = { schema_version: 2, status: "none", details: {}, uptime_sec: 0, boot_id: null, apply_id: null };
  else if (path === "/api/measurement-gate") {
    // Like the device: a PUT with gate fields changes the limits, its optional samples the device method (live follows).
    const put = method === "PUT" ? route.request().postDataJSON() : null;
    if (put && Object.keys(put).some(key => key !== "samples")) setGateDeviations([{ key: "max_hdop", value: 2, default: 1.5 }]);
    if (put && "samples" in put) { gateSamples = put.samples; if (live.measurement_defaults) live.measurement_defaults = { ...live.measurement_defaults, samples: put.samples }; }
    if (method === "DELETE") setGateDeviations([]);
    // The sample window follows a PUT and returns to its factory value with DELETE.
    if (put && "quality_window_samples" in put) gateWindow = Number(put.quality_window_samples);
    if (method === "DELETE") gateWindow = 5;
    body = {
    deviations: status.gate_deviations || [],
    values: { required_fix: gateRequiredFix, quality_window_samples: gateWindow, min_satellites: 10, max_hdop: 1.5,
      max_correction_age_sec: 5, max_horizontal_spread_m: .05,
      max_gst_horizontal_sigma_m: .05, max_gst_vertical_sigma_m: .1 },
    defaults: { required_fix: "RTK_FIXED", quality_window_samples: 5, min_satellites: 10, max_hdop: 1.5,
      max_correction_age_sec: 5, max_horizontal_spread_m: .05,
      max_gst_horizontal_sigma_m: .05, max_gst_vertical_sigma_m: .1 },
    samples: gateSamples, samples_default: 5,
    };
  }
  else if (path === "/api/field-setup") {
    if (method === "PUT") {
      assert.strictEqual(route.request().headers()["x-csrf-token"], "csrf");
      const put = route.request().postDataJSON();
      fieldSetupPuts.push(put);
      Object.assign(fieldSetup, put);
      if ("antenna_height_m" in put) fieldSetup.antenna_height_m = Number(put.antenna_height_m);
    }
    body = { values: fieldSetup, defaults: fieldSetupDefaults };
    if (flow.on && flow.service !== undefined) body.suggestion = flowSuggestion();
  }
  else if (path === "/api/tcp-auth") {
    if (method === "PUT") tcpAuthRequired = route.request().postDataJSON().required !== false;
    body = { required: tcpAuthRequired, default: true };
  }
  else if (path === "/api/stream-token/rotate") { streamRotations += 1; streamToken = "TOKEN-" + streamRotations; body = { ok: true }; }
  else if (path === "/api/config/apply") { applyCalls += 1; body = { accepted: true }; }
  else if (path === "/api/wifi-scan") {
    wifiScanCalls += 1;
    body = wifiScanCalls === 1 ? { status: "pending" } : {
      status: "ready", networks: [{ ssid: "Visible", rssi: -48 }],
    };
  }
  else if (path === "/api/access")
    body = {
      device_id: projectTargetDeviceId,
      hostname: "rtk.local",
      nmea_tcp: {
        canonical_port: 10110,
        legacy_ports: [2947],
        authentication_required: tcpAuthRequired,
        authentication: "AUTH token",
      },
      ble_nus: {
        name: "RTK",
        service_uuid: "service",
        rx_uuid: "rx",
        tx_uuid: "tx",
        mitm_protection: "passkey",
      },
    };
  else if (path === "/api/label")
    body = {
      schema_version: 1,
      display_name: "RTK-TEST",
      device_id: "dev-1",
      device_code: "CODE",
      stream_token: streamToken,
      ble_pin: "123456",
      hostname: "rtk-test.local",
      wifi_qr: labelWifiQr,
      portal_qr: "http://rtk-test.local/setup#code=CODE",
    };
  else if (path === "/rtcm")
    body = {
      last_msg_age_sec: 1,
      arrival_age_sec: 1,
      epoch_age_sec: 1.1,
      epoch_source: "GPS",
      stale: false,
      mount: "MOUNT",
      msm: ["MSM5"],
      messages: { 1075: 2 },
      ...rtcmOverride,
    };
  else if (path === "/api/diagnostics") body = { healthy: true };
  else if (path === "/gnss")
    return route.fulfill({ contentType: "text/plain", body: "receiver ready" });
  else if (path === "/errors")
    return route.fulfill({
      contentType: "text/plain",
      body: "[1] INFO SYS ready",
    });
  else if (path.includes("/export") || path.includes("/backup"))
    return route.fulfill({ contentType: "application/json", body: "{}" });
  const payload = JSON.stringify(body), held = requestHolds.find(entry => entry.test(path, method, url));
  if (held) {
    requestHolds.splice(requestHolds.indexOf(held), 1);
    held.arrive(JSON.parse(payload));
    await held.released;
    if (path === "/api/ui/live") liveAnswered += 1;
    // The page may have cancelled the request meanwhile.
    if (held.status) return route.fulfill({ status: held.status, contentType: "application/json", body: JSON.stringify({ error: "busy", message: "Device busy" }) }).catch(() => {});
    return route.fulfill({ contentType: "application/json", body: payload }).catch(() => {});
  }
  if (path === "/api/ui/live") liveAnswered += 1;
  return route.fulfill({
    contentType: "application/json",
    body: payload,
  });
}
// Connections (#24-UI Task 4, label mode): one page with the configuration form and the device access group. Every block
// fails on its own with a local retry; access actions next to an unsaved form never reload it; a late answer never touches
// the next view but is still reported in the feedback dock (late-action ruling). Checks read the page and the requests.

return {
  status,
  tracking,
  live,
  profileLimits,
  softenedGate,
  setGateDeviations,
  fieldStatus,
  fieldMarkers,
  fieldDeleteBodies,
  makeHold,
  FEEDBACK_HOOK,
  streamMock,
  STAKEOUT_SET_DOC,
  STAKEOUT_PACKET,
  stakeoutMock,
  stakeoutReset,
  stakeoutLiveHold,
  stakeoutSummary,
  stakeoutOverviewBody,
  stakeoutFindTarget,
  stakeoutTargetState,
  stakeoutProgressBody,
  stakeoutDecide,
  STAKEOUT_MOCK_ACTIONS,
  stakeoutAnswer,
  stakeoutFixture,
  blockLive,
  blockPolls,
  LIVE_STATUS_KEYS,
  trackingPostLog,
  serverUndoCandidate,
  syncCandidate,
  pushCandidate,
  projectRow,
  addForeignPoint,
  replaceInventory,
  UNDO_FIELDS,
  applyCapture,
  capacityTransition,
  captureAnswer,
  archiveMock,
  holdTracking,
  mapModel,
  mapModelFull,
  mapModelChange,
  mapModelAddPoint,
  mapModelAddVertex,
  fieldSetup,
  fieldSetupDefaults,
  requestLog,
  requestHolds,
  holdNext,
  deltaPoint,
  failNext,
  FRAME_NAME,
  FRAME_TOKEN,
  FRAME_ASSIGNMENT_TOKEN,
  frameMock,
  framePreview,
  frameSummary,
  frameSetProject,
  frameSetLive,
  frameReset,
  frameSetOtherActive,
  frameTrackingPost,
  frameServedLive,
  flow,
  flowPublish,
  flowSuggestion,
  flowWrite,
  flowSelectProject,
  LONG_UNBROKEN,
  mobileArchives,
  largeMap,
  largeProject,
  logEntry,
  logFixture,
  fixtureReasons,
  setVerdict,
  clearVerdict,
  servedQuality,
  servedLive,
  fixture,
  get fieldDeleteMode(){return fieldDeleteMode;},
  set fieldDeleteMode(value){fieldDeleteMode=value;},
  get fieldDeleteHold(){return fieldDeleteHold;},
  set fieldDeleteHold(value){fieldDeleteHold=value;},
  get fieldGetHold(){return fieldGetHold;},
  set fieldGetHold(value){fieldGetHold=value;},
  get failFieldPost(){return failFieldPost;},
  set failFieldPost(value){failFieldPost=value;},
  get wifiScanCalls(){return wifiScanCalls;},
  set wifiScanCalls(value){wifiScanCalls=value;},
  get applyCalls(){return applyCalls;},
  set applyCalls(value){applyCalls=value;},
  get failNextStatus(){return failNextStatus;},
  set failNextStatus(value){failNextStatus=value;},
  get failLive(){return failLive;},
  set failLive(value){failLive=value;},
  get failProgress(){return failProgress;},
  set failProgress(value){failProgress=value;},
  get finishMeasurement(){return finishMeasurement;},
  set finishMeasurement(value){finishMeasurement=value;},
  get holdLive(){return holdLive;},
  set holdLive(value){holdLive=value;},
  get releaseLive(){return releaseLive;},
  set releaseLive(value){releaseLive=value;},
  get lastLiveServedAt(){return lastLiveServedAt;},
  set lastLiveServedAt(value){lastLiveServedAt=value;},
  get holdPolls(){return holdPolls;},
  set holdPolls(value){holdPolls=value;},
  get releasePolls(){return releasePolls;},
  set releasePolls(value){releasePolls=value;},
  get partialMutations(){return partialMutations;},
  set partialMutations(value){partialMutations=value;},
  get trackingPosts(){return trackingPosts;},
  set trackingPosts(value){trackingPosts=value;},
  get mutateProjects(){return mutateProjects;},
  set mutateProjects(value){mutateProjects=value;},
  get actionAnswers(){return actionAnswers;},
  set actionAnswers(value){actionAnswers=value;},
  get liveAnswers(){return liveAnswers;},
  set liveAnswers(value){liveAnswers=value;},
  get checkAnswers(){return checkAnswers;},
  set checkAnswers(value){checkAnswers=value;},
  get captureState(){return captureState;},
  set captureState(value){captureState=value;},
  get pendingCapture(){return pendingCapture;},
  set pendingCapture(value){pendingCapture=value;},
  get signInPageDelay(){return signInPageDelay;},
  set signInPageDelay(value){signInPageDelay=value;},
  get projectDelay(){return projectDelay;},
  set projectDelay(value){projectDelay=value;},
  get mapDelay(){return mapDelay;},
  set mapDelay(value){mapDelay=value;},
  get accessDelay(){return accessDelay;},
  set accessDelay(value){accessDelay=value;},
  get mapRequests(){return mapRequests;},
  set mapRequests(value){mapRequests=value;},
  get rtcmOverride(){return rtcmOverride;},
  set rtcmOverride(value){rtcmOverride=value;},
  get mapFail(){return mapFail;},
  set mapFail(value){mapFail=value;},
  get mapAbort(){return mapAbort;},
  set mapAbort(value){mapAbort=value;},
  get trackingHold(){return trackingHold;},
  set trackingHold(value){trackingHold=value;},
  get trackingFail(){return trackingFail;},
  set trackingFail(value){trackingFail=value;},
  get onTrackingRead(){return onTrackingRead;},
  set onTrackingRead(value){onTrackingRead=value;},
  get mapRevision(){return mapRevision;},
  set mapRevision(value){mapRevision=value;},
  get mapFullOnDelta(){return mapFullOnDelta;},
  set mapFullOnDelta(value){mapFullOnDelta=value;},
  get mapDeltaRequests(){return mapDeltaRequests;},
  set mapDeltaRequests(value){mapDeltaRequests=value;},
  get mapLineName(){return mapLineName;},
  set mapLineName(value){mapLineName=value;},
  get lineWarnings(){return lineWarnings;},
  set lineWarnings(value){lineWarnings=value;},
  get gateRequiredFix(){return gateRequiredFix;},
  set gateRequiredFix(value){gateRequiredFix=value;},
  get fieldSetupPuts(){return fieldSetupPuts;},
  set fieldSetupPuts(value){fieldSetupPuts=value;},
  get gateSamples(){return gateSamples;},
  set gateSamples(value){gateSamples=value;},
  get liveAnswered(){return liveAnswered;},
  set liveAnswered(value){liveAnswered=value;},
  get gateWindow(){return gateWindow;},
  set gateWindow(value){gateWindow=value;},
  get liveVary(){return liveVary;},
  get epochTicks(){return epochTicks;},
  set epochTicks(value){epochTicks=value;},
  set liveVary(value){liveVary=value;},
  get extraMapPoints(){return extraMapPoints;},
  set extraMapPoints(value){extraMapPoints=value;},
  get labelWifiQr(){return labelWifiQr;},
  set labelWifiQr(value){labelWifiQr=value;},
  get tcpAuthRequired(){return tcpAuthRequired;},
  set tcpAuthRequired(value){tcpAuthRequired=value;},
  get streamToken(){return streamToken;},
  set streamToken(value){streamToken=value;},
  get streamRotations(){return streamRotations;},
  set streamRotations(value){streamRotations=value;},
  get projectTargetDeviceId(){return projectTargetDeviceId;},
  set projectTargetDeviceId(value){projectTargetDeviceId=value;},
  get logSerial(){return logSerial;},
  set logSerial(value){logSerial=value;},
  get logInitial(){return logInitial;},
  set logInitial(value){logInitial=value;},
  get logBurst(){return logBurst;},
  set logBurst(value){logBurst=value;},
  get logDelay(){return logDelay;},
  set logDelay(value){logDelay=value;},
  get logGeneration(){return logGeneration;},
  set logGeneration(value){logGeneration=value;},
  get failLog(){return failLog;},
  set failLog(value){failLog=value;},
  get logInFlight(){return logInFlight;},
  set logInFlight(value){logInFlight=value;},
  get logMaxInFlight(){return logMaxInFlight;},
  set logMaxInFlight(value){logMaxInFlight=value;},
  get logRequests(){return logRequests;},
  set logRequests(value){logRequests=value;},
  get logSeenGeneration(){return logSeenGeneration;},
  set logSeenGeneration(value){logSeenGeneration=value;},
  get logAll(){return logAll;},
  set logAll(value){logAll=value;},
  get logLevels(){return logLevels;},
  set logLevels(value){logLevels=value;},
  get vertexStep(){return vertexStep;},
  set vertexStep(value){vertexStep=value;},
  get verdictReasons(){return verdictReasons;},
  set verdictReasons(value){verdictReasons=value;},
  get rawVerdict(){return rawVerdict;},
  set rawVerdict(value){rawVerdict=value;}
};
}

// fieldLargeProject (#112 L1a, suite "field"): the active project holds 4 stakeout sets of 500 targets and a 2 000-vertex
// line; the field frame may read only the stakeout overview of it, never sets, the progress list or map data.
function fieldLargeProject(board){
  board.stakeoutReset();const base=board.STAKEOUT_SET_DOC;
  board.stakeoutMock.sets.p1=Array.from({length:4},(_,n)=>({...structuredClone(base),set_id:"so-field"+n,
    targets:Array.from({length:500},(_,i)=>({...base.targets[0],tid:"so-field"+n+"/1/"+i,seq:i,name:"T"+i}))}));
  board.tracking.active_project_lines=[{id:"lf",name:"Synthetic long line",state:"finished",vertex_count:2000,length_m:2000}];
  return board;
}

module.exports = {createMockBoard, fieldLargeProject};
