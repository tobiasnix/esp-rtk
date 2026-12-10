// SPDX-License-Identifier: AGPL-3.0-only
"use strict";
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const root=path.resolve(__dirname,".."),fixture=JSON.parse(fs.readFileSync(process.env.RTK_LIVE_WIRE_FIXTURE||path.join(__dirname,"fixtures/m3_live_wire_v2.json"),"utf8"));
const clone=value=>JSON.parse(JSON.stringify(value));
function harness(){
  let now=0,nextTimer=1;const timers=new Map(),streams=[],accepted=[],connections=[];
  class Source{
    constructor(url){this.url=url;this.readyState=1;this.handlers={};this.closed=false;streams.push(this);}
    addEventListener(name,fn){this.handlers[name]=fn;}
    close(){this.closed=true;this.readyState=2;}
    emit(name,value){if(this.handlers[name])this.handlers[name]({data:JSON.stringify(value)});}
  }
  const context=vm.createContext({console,Set,Map,AbortController,Number,JSON,Object,Array,Error,
    document:{hidden:false},navigator:{onLine:true},performance:{now:()=>now},EventSource:Source,
    setTimeout:(fn,wait)=>{const id=nextTimer++;timers.set(id,{fn,at:now+wait,interval:0});return id;},
    clearTimeout:id=>timers.delete(id),
    setInterval:(fn,wait)=>{const id=nextTimer++;timers.set(id,{fn,at:now+wait,interval:wait});return id;},
    clearInterval:id=>timers.delete(id),
    observeCapacity:()=>{},updateGlobalStatus:()=>{},setConnection:(...args)=>connections.push(args),
    tr:(_key,fallback)=>fallback,currentRoute:()=>({view:"measure",path:"status"}),livePollIntervalMs:()=>1000,
    accepted});
  vm.runInContext("let pollBusy=false,pollTimer=0,measurementRequestActive=false,hold=false,connectionState=null;let activeController=new AbortController();function restartHoldActive(){return hold;}function mountDeviceInfo(){}function mountDeviceChanges(){}",context);
  for(const file of ["15-store-api.js","25-fix-gate.js","90-live-router.js","91-live-stream.js"])vm.runInContext(fs.readFileSync(path.join(root,"src",file),"utf8"),context,{filename:file});
  vm.runInContext("updateGlobalStatus=live=>{ingestFreshness(live);noteLiveAnswer(live);};",context);
  vm.runInContext("store.subscribe(state=>{if(state.live)accepted.push(state.live);});",context);
  const run=code=>vm.runInContext(code,context),settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
  const advance=async amount=>{const end=now+amount;let turns=0;while(true){const due=[...timers].filter(([,timer])=>timer.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!due)break;if(++turns>1000)throw new Error("unexpected timer loop");const[id,timer]=due;now=timer.at;if(timer.interval)timer.at+=timer.interval;else timers.delete(id);timer.fn();await settle();}now=end;await settle();};
  return{run,context,streams,accepted,connections,settle,advance};
}
async function main(){
  {
    const h=harness();h.context.input=clone(fixture.wire);const before=JSON.stringify(h.context.input);
    const result=h.run("decodeLiveSnapshot(input)");
    assert.equal(result.schema_version,1);assert.equal(result.live_wire_version,2);
    assert.deepEqual(JSON.parse(JSON.stringify(result.current_quality)),fixture.http.current_quality);
    assert.equal(result.active_project.id,fixture.http.active_project.id);
    assert.equal(result.undo_candidate.inventory_epoch,fixture.http.undo_candidate.inventory_epoch);
    assert.deepEqual(JSON.parse(JSON.stringify(result.undo_candidate.quality)),fixture.http.undo_candidate.quality);
    assert.equal(result.active_project.frames_preview.display_only,true);
    assert.equal(result.active_project.frames.unknown,fixture.http.active_project.frames.unknown);
    assert.equal(result.current_fix.fix_seq,fixture.http.current_fix.fix_seq);
    assert.equal(result.current_fix.fix_age_ms,fixture.http.current_fix.fix_age_ms);
    assert.equal(result.system.boot_id,fixture.http.system.boot_id);
    assert.equal(result.current_fix.raw,undefined);assert.equal(result.rtcm.messages,null);
    assert.equal(JSON.stringify(h.context.input),before);
    h.context.http=clone(fixture.http);const originalHttp=JSON.stringify(h.context.http);
    const decodedHttp=h.run("decodeLiveSnapshot(http)");
    assert.equal(decodedHttp.network.ntrip_trial.state,fixture.http.network.ntrip_trial.s);
    assert.equal(JSON.stringify(h.context.http),originalHttp,"HTTP compact trial decoded without mutating input");
    h.context.http.network.ntrip_trial=null;assert.equal(h.run("decodeLiveSnapshot(http)===http"),true);
    assert.throws(()=>h.run("decodeLiveSnapshot({schema_version:3})"),/live_snapshot_unsupported/);
  }
  {
    const h=harness(),wire=clone(fixture.wire);wire.current_quality.accepted=false;wire.current_quality.reasons=[4,255];wire.current_quality.limits[1]=12;wire.gate_deviations=[[1,10]];
    wire.measurement_progress.waiting_reasons=[13];wire.active_project.id="i".repeat(4096);
    wire.active_project.frames={preview:[["unknown",3],["Frame…",5]],total:12};
    wire.active_project.frame_assignment={f:"Frame…",e:"2024",t:100,u:true,n:5,k:"0123456789abcdef"};
    wire.undo_candidate.quality={f:4,h:0,v:null,n:1,r:1,x:32};
    wire.network.ntrip_trial={s:"reverted",r:0,p:"Previous",e:"no_valid_epoch"};
    h.context.input=wire;const result=h.run("decodeLiveSnapshot(input)");
    assert.equal(result.current_quality.accepted,false);
    assert.deepEqual(Array.from(result.current_quality.reasons),["too_few_satellites","unknown_reason"]);
    assert.deepEqual(JSON.parse(JSON.stringify(result.gate_deviations)),[{key:"min_satellites",value:12,default:10}]);
    assert.equal(result.measurement_progress.waiting_reasons[0],"gst_vertical_error_too_high");
    assert.equal(result.active_project.id,wire.active_project.id);assert.equal(result.active_project.frames_preview.partial,true);
    assert.equal(result.active_project.frame_assignment.token,wire.active_project.frame_assignment.k);
    assert.equal(result.undo_candidate.quality.a,null);assert.equal(result.undo_candidate.quality.h,0);assert.equal(result.undo_candidate.quality.x,32);
    assert.deepEqual(JSON.parse(JSON.stringify(result.network.ntrip_trial)),{state:"reverted",remaining_sec:0,previous_label:"Previous",reason:"no_valid_epoch"});
    wire.current_quality.reasons=["4"];assert.throws(()=>h.run("decodeLiveSnapshot(input)"),/live_reason_invalid/);
    wire.current_quality.reasons=[];wire.gate_deviations=[[99,1]];assert.throws(()=>h.run("decodeLiveSnapshot(input)"),/live_deviation_invalid/);
  }
  {
    const h=harness();h.context.input=clone(fixture.wire);h.context.input.active_project.frames={preview:[["Same…",1],["Same…",9]],total:2};
    const result=h.run("decodeLiveSnapshot(input)");assert.equal(Object.keys(result.active_project.frames).length,0);assert.equal(result.active_project.frames_preview.rows.length,2);
  }
  {
    const h=harness(),raw=clone(fixture.http);raw.network.ntrip_trial={s:"running",r:45,p:"Previous",e:null};
    h.context.fetch=async()=>({status:200,ok:true,body:true,json:async()=>raw,text:async()=>JSON.stringify(raw),blob:async()=>null,arrayBuffer:async()=>new ArrayBuffer(0)});
    const result=await h.run("api.json('/api/ui/live')");
    assert.deepEqual(JSON.parse(JSON.stringify(result.network.ntrip_trial)),{state:"running",remaining_sec:45,previous_label:"Previous",reason:null});
    assert.equal(raw.network.ntrip_trial.s,"running");assert.equal(raw.network.ntrip_trial.state,undefined);
  }
  {
    const h=harness();h.context.full=clone(fixture.http);
    h.run("let calls=0;api.json=async()=>{calls++;return full;};measurementRequestActive=true;startPolling();");
    assert.equal(h.streams.length,1);h.streams[0].emit("bye",{reason:"budget"});await h.settle();
    assert.equal(h.streams[0].closed,true);assert.equal(h.run("calls"),1);assert.equal(h.run("liveSource.reason()"),"budget");
    assert.equal(h.accepted.length,1);await h.advance(2000);assert.equal(h.run("calls"),3);assert.equal(h.streams.length,1);
    h.run("document.hidden=true;");await h.advance(297999);assert.equal(h.streams.length,1);assert.equal(h.run("calls"),3);
    h.run("document.hidden=false;startPolling();");assert.equal(h.streams.length,1);
    await h.advance(1);assert.equal(h.streams.length,2);assert.equal(h.run("liveSource.reason()"),null);
  }
  {
    const h=harness();h.run("let calls=0;api.json=async()=>{calls++;return {};};measurementRequestActive=true;startPolling();");
    h.streams[0].emit("bye",{reason:"session"});await h.settle();assert.equal(h.run("calls"),0);
    await h.advance(1000);assert.equal(h.run("calls"),0);
  }
  {
    const h=harness();h.context.full=clone(fixture.http);
    h.run("let calls=0,release=null;api.json=()=>{calls++;return new Promise(resolve=>{release=resolve;});};measurementRequestActive=true;startPolling();");
    h.streams[0].emit("bye",{reason:"budget"});await h.advance(4000);assert.equal(h.run("calls"),1);
    h.run("release(full)");await h.settle();assert.equal(h.accepted.length,1);
    await h.advance(1000);assert.equal(h.run("calls"),2);
  }
  for(const boundary of ["new-boot","new-frame","new-revision","own-write","abort"]){
    const h=harness();h.context.old=clone(fixture.http);h.context.old.system={boot_id:"old",uptime_sec:10};h.context.old.current_fix={fix_seq:1,fix_rev:1};
    h.context.fresh=clone(fixture.http);h.context.fresh.system={boot_id:boundary==="new-boot"?"new":"old",uptime_sec:11};h.context.fresh.current_fix={fix_seq:2,fix_rev:1};
    if(boundary==="new-revision"){h.context.old.revision=1;h.context.fresh.revision=2;h.context.fresh.system.uptime_sec=10;h.context.fresh.current_fix={fix_seq:1,fix_rev:1};}
    h.run("let release=null;api.json=()=>new Promise(resolve=>{release=resolve;});store.state.live=old;const pending=pollLive(true);");
    if(boundary==="own-write")h.run("++requestSerial;");
    if(boundary==="abort")h.run("activeController.abort();");
    h.run("acceptLive(fresh);const acceptedFresh=store.state.live;release(old);");await h.settle();
    assert.equal(h.run("store.state.live===acceptedFresh"),true,boundary);assert.equal(h.accepted.length,1,boundary);
    assert.equal(h.accepted[0].system.boot_id,h.context.fresh.system.boot_id,boundary);
    assert.equal(h.accepted[0].current_fix.fix_seq,h.context.fresh.current_fix.fix_seq,boundary);
  }
  {
    const h=harness();h.context.old=clone(fixture.http);h.context.old.system={boot_id:"same",uptime_sec:10};h.context.old.current_fix={fix_seq:10,fix_rev:9};
    h.context.next=clone(fixture.http);h.context.next.system={boot_id:"same",uptime_sec:11};h.context.next.current_fix={fix_seq:11,fix_rev:1};
    h.run("store.state.live=old;const atStart=null;");assert.equal(h.run("livePollStillCurrent(next,atStart)"),true);
  }
  {
    const h=harness();h.context.full=clone(fixture.http);h.run("let calls=0;api.json=async()=>{calls++;return full;};startPolling();");
    h.streams[0].emit("heartbeat",{t:1});assert.equal(h.accepted.length,0);
    h.streams[0].emit("bye",{reason:"budget"});await h.settle();
    const count=h.accepted.length;h.streams[0].emit("live",fixture.wire);assert.equal(h.accepted.length,count);
    h.run("navigator.onLine=false;");await h.advance(300000);assert.equal(h.streams.length,1);
    h.run("hold=true;navigator.onLine=true;startPolling();");assert.equal(h.streams.length,1);
  }
  for(const version of [1,2]){
    const h=harness();h.context.seed=clone(fixture.http);h.context.seed.current_fix.stale=true;
    h.run("api.json=async()=>{throw new Error('synthetic unavailable HTTP');};acceptLive(seed);startPolling();");await h.advance(5000);
    const before=h.run("liveAgeMs()");const malformed=clone(version===2?fixture.wire:fixture.http);malformed.current_fix={};
    h.streams[0].emit("live",malformed);await h.settle();
    assert.equal(h.accepted.length,1);assert.equal(h.run("liveAgeMs()"),before);assert.equal(h.run("measurementApproved(store.state.live)"),false);assert.equal(h.run("liveSource.reason()"),"format");
  }
  for(const field of ["fix_seq","fix_rev","fix_age_ms","stale"]){
    const h=harness();h.context.input=clone(fixture.wire);delete h.context.input.current_fix[field];
    assert.throws(()=>h.run("decodeLiveSnapshot(input)"),/live_freshness_invalid/,field);
  }
  console.log("live-wire=ok");
}
main().catch(error=>{console.error(error);process.exitCode=1;});
