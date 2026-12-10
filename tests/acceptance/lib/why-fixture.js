// SPDX-License-Identifier: AGPL-3.0-only
const fs=require("fs");
const HOOK=`
let whyFixedTime=null;const whyRealNow=performance.now.bind(performance);performance.now=()=>whyFixedTime??whyRealNow();
globalThis.__whyTest={freeze:value=>{whyFixedTime=value?whyRealNow():null;},open:()=>statusRefs&&statusRefs.why.setOpen(true),feed:acceptLive,live:()=>store.state.live,ageLost:()=>{liveAt=performance.now()-12000;tickFreshness();},
render:()=>{for(const fn of liveDialogChecks)fn();},sheetOwner:()=>activeController,
abortSame:()=>activeController.abort(),hold:value=>{restartWatchState=value?{...newRestartWatchState(),hold:true}:null;tickFreshness();}};
`;
const names=["float","network-error","auth-error","mount-error","switched-off","incomplete","late-corrections","silent-receiver","hotspot","recovery-configured","recovery-rollback","recovery-unavailable","no-data"];
function scenario(mock,name,with57=true){
  const live=mock.live;
  live.current_fix={qual:4,fix_status_text:"RTK_FIXED",sats:18,hdop:.7,lat:50,lon:8,alt:100,fix_seq:(live.current_fix.fix_seq||0)+1,fix_rev:0,fix_age_ms:800,stale:false,correction_age_sec:1.2,receiver_accuracy:{horizontal_sigma_m:.012,altitude_sigma_m:.021}};
  live.link={receiver:"ok",uart_silence_ms:80,corrections:"ok"};live.network={net_mode:"STA",access_state:"ONLINE",ntrip_state:"streaming",ntrip_config:"complete"};
  live.rtcm={mount:"FIELD",epoch_age_sec:.7,arrival_age_sec:.2,stale:false};live.gnss_accuracy={state:"receiving",attempts:2};live.board={...live.board,wifi_rssi:-61};
  live.current_quality={...live.current_quality,accepted:true};mock.setVerdict([]);
  mock.status.stats={...mock.status.stats,wifi_ssid_active:"Field <&> Wi-Fi",last_ntrip_error:"ECONNRESET <&>",ntrip_backoff_sec:8};mock.status.log_counts={error:3,warn:2,total:8};
  if(name==="float"){live.current_fix.qual=5;live.current_fix.fix_status_text="RTK_FLOAT";mock.setVerdict(["rtk_fixed_required"]);}
  if(["network-error","auth-error","mount-error"].includes(name)){
    const state={"network-error":"backoff","auth-error":"auth_error","mount-error":"mount_error"}[name],code={"network-error":"network_error","auth-error":"auth_error","mount-error":"mount_error"}[name];
    Object.assign(live.network,{ntrip_state:state,last_ntrip_error_code:code});mock.status.stats.last_ntrip_error="ECONNRESET <&>";mock.status.stats.ntrip_backoff_sec=8;
    if(with57)Object.assign(live.network,{ntrip_error_age_sec:4,ntrip_attempt:3});
  }
  if(name==="switched-off"||name==="incomplete"){Object.assign(live.network,{ntrip_state:"disabled",ntrip_config:name==="switched-off"?"switched_off":"incomplete"});live.link.corrections="off";}
  if(name==="late-corrections"){live.link.corrections="stale";live.rtcm.stale=true;live.rtcm.epoch_age_sec=7;}
  if(name==="silent-receiver"){live.link.receiver="silent";live.link.uart_silence_ms=12000;}
  if(name==="hotspot")Object.assign(live.network,{net_mode:"AP_SETUP",access_state:"SETUP",ntrip_state:"waiting_wifi"});
  // net.WifiMachine emits AP_RECOVERY after failed configured STA and while rollback is blocked.
  // The wire has no configured/rollback proof, so identical modes must not manufacture either claim.
  if(name.startsWith("recovery-")){Object.assign(live.network,{net_mode:"AP_RECOVERY",access_state:name==="recovery-unavailable"?null:"RECOVERY",ntrip_state:"waiting_wifi",last_wifi_error:name==="recovery-configured"?"authentication_failed":null});mock.status.stats.wifi_ssid_active="";}

  return structuredClone(mock.servedLive());
}
function appBody(mock){
  let body=fs.readFileSync("app.js","utf8");
  const extra=HOOK+(process.argv.includes("--feedback-only")?mock.FEEDBACK_HOOK:"");
  body=body.replace(/\}\)\(\);\n$/,extra+"})();\n");return body;
}
function withWhyFixture(mock){
  const original=mock.fixture;
  mock.fixture=async route=>new URL(route.request().url()).pathname==="/app.js"?route.fulfill({contentType:"application/javascript",body:appBody(mock)}):original(route);
  return mock;
}
module.exports={names,scenario,appBody,withWhyFixture};
