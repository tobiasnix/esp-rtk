// SPDX-License-Identifier: AGPL-3.0-only
// #63 records route entry metadata without changing existing sheet or configuration behavior.
fieldSetupTrackEntry();addEventListener("popstate",fieldSetupTrackEntry,{capture:true});addEventListener("hashchange",fieldSetupTrackEntry,{capture:true});
addEventListener("hashchange",()=>renderRoute());addEventListener("offline",()=>{++requestSerial;clearInterval(pollTimer);liveSource.stop();if(activeController)activeController.abort();setConnection("Offline — waiting","error");});addEventListener("online",()=>{sessionSurvey.resetConnection();resetProjectTargetConnection();setConnection("Connection restored","warn");renderRoute();});
document.addEventListener("visibilitychange",()=>{
  syncWakeLock();
  const operation=storageOperation();
  // Android's file picker can hide the browser. Keep the restore's owner through file reading and confirmation.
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
