// SPDX-License-Identifier: AGPL-3.0-only
// A language render owns one focus handoff: a live source radio, the accepted router
// replacement, then that exact successor's completed mount. No timer guesses at readiness.
let displayLanguageFocusCancel=null;
async function displayLanguageRender(){
  if(displayLanguageFocusCancel)displayLanguageFocusCancel();
  const source=document.activeElement,original=activeController,entry=fieldSetupEntry();
  if(currentRoute().view!=="device"||!original||original.signal.aborted||!source||!main.contains(source)||!source.matches('[data-card="language"] [role="radio"]'))return renderRoute();
  const listeners=new AbortController(),options={capture:true,signal:listeners.signal};let owner=original,valid=true;
  const sameEntry=()=>currentRoute().view==="device"&&location.href===entry.href&&fieldSetupAt(entry);
  const cancel=()=>{valid=false;owner.signal.removeEventListener("abort",cancel);listeners.abort();if(displayLanguageFocusCancel===cancel)displayLanguageFocusCancel=null;};
  displayLanguageFocusCancel=cancel;owner.signal.addEventListener("abort",cancel,{once:true});
  document.addEventListener("focusin",event=>{if(event.target!==source)cancel();},options);
  // Explicit blur cancels while the source lives; replacement itself may blur the retired node.
  document.addEventListener("focusout",event=>{if(event.target===source&&!original.signal.aborted)cancel();},options);
  for(const type of ["pointerdown","keydown","click"])document.addEventListener(type,cancel,options);
  for(const type of ["hashchange","popstate","pagehide","offline"])addEventListener(type,cancel,options);
  document.addEventListener("visibilitychange",cancel,options);
  if(globalThis.navigation)globalThis.navigation.addEventListener("navigate",cancel,options);
  try{
    await renderRoute(0,(previous,next)=>{
      if(!valid||previous!==owner||previous.signal.aborted||!sameEntry()||!source.isConnected||document.activeElement!==source){cancel();return;}
      // Only the accepted invocation may exchange the source's abort for its successor.
      owner.signal.removeEventListener("abort",cancel);owner=next;owner.signal.addEventListener("abort",cancel,{once:true});
    });
    if(valid&&owner!==original&&activeController===owner&&!owner.signal.aborted&&sameEntry()&&!source.isConnected&&document.activeElement===document.body){
      const selected=main.querySelector('[data-card="language"] [aria-checked="true"]');
      cancel();if(selected){selected.focus({preventScroll:true});selected.scrollIntoView({block:"nearest"});}
    }
  }finally{cancel();}
}
// Four options on one line (S15): the short names stand for Automatic and High contrast.
function themeLabel(name){return name==="light"?tr("ui.theme_light","Light"):name==="dark"?tr("ui.theme_dark","Dark"):name==="high-contrast"?tr("display.theme_contrast","Contrast"):tr("display.theme_auto","Auto");}
function themeControl(signal){const group=ui.segmented({label:tr("ui.theme_title","Appearance"),options:RtkI18n.themes.map(value=>({value,label:themeLabel(value)})),value:RtkI18n.getTheme(),signal,onChange:value=>RtkI18n.setTheme(value)});group.classList.add("theme-choice");document.addEventListener("rtk-theme-change",()=>group.update({value:RtkI18n.getTheme()}),{signal});return group;}
function displayLanguages(label,signal){
  const options=[{value:"de",label:"Deutsch",lang:"de"},{value:"en",label:"English",lang:"en"},{value:"pl",label:"Polski",lang:"pl"}];
  const group=ui.segmented({label,options,value:RtkI18n.getLanguage(),signal,onChange:async value=>{
    await RtkI18n.setLanguage(value);
    if(!signal.aborted)group.update({value:RtkI18n.getLanguage()});
  }});
  return h("div",{},group,h("small",{class:"muted","data-language-note":"",role:"status",hidden:true}));
}
// Display (S15): two rows in one container, one sentence for the browser scope and the wake lock; needs no request.
function fillDisplaySection(section,signal){const supported=globalThis.isSecureContext&&navigator.wakeLock,row=(key,label,control)=>h("div",{class:"display-row","data-card":key},h("span",{textRaw:label}),control),language=tr("display.language","Language");section.body.classList.add("settings-layout");replace(section.body,ui.card({content:[row("language",language,displayLanguages(language,signal)),row("display",tr("ui.theme_title","Appearance"),themeControl(signal)),supported?ui.switchRow({label:tr("display.awake","Keep screen awake"),sub:tr("display.preference","Browser preference; the operating system may release the screen lock."),checked:keepAwake,signal,onChange:async value=>{keepAwake=value;localStorage.setItem("rtk-keep-awake",String(value));await syncWakeLock();}}):[],h("div",{class:"muted display-note",textRaw:(supported?tr("display.scope","These settings apply to this browser only."):globalThis.isSecureContext?tr("display.scope_unsupported","These settings apply to this browser only; it cannot keep the screen awake."):tr("display.scope_http","These settings apply to this browser only; keeping the screen awake needs HTTPS, and this device serves HTTP."))+" "+tr("display.method_hint","Method and rules: Field → Field setup.")})]}));if(supported)syncWakeLock();}
