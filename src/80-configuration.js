// SPDX-License-Identifier: AGPL-3.0-only
const ntripText=(key,values)=>tr("ntrip."+key,undefined,values);
function configField(form,name,label,type="text",help="",options){
  const base=form.configBaseline,secret=CONFIG_SECRET_FIELDS.includes(name),value=secret?"":name==="wifi_networks"?maskedNetworkText(base.wifi_networks):name==="ntrip_enabled"?base[name]?"1":"0":base[name]??"";
  const field=ui.field({...CONFIG_FIELD_ATTRS[name],name,label:localText(label),type,secret,stored:secret&&Boolean(base[name+"_set"]),value,help:localText(help),multiline:name==="wifi_networks",options,placeholder:name==="wifi_networks"?ntripText("networks_placeholder"):"",signal:form.uiSignal});
  for(const[key,value]of Object.entries(CONFIG_FIELD_ATTRS[name]||{}))field.input.setAttribute(key,value===true?"":String(value));
  form.configFields.push(field);return field;
}
// A field that becomes changed inside a closed fold opens it (a read-back can leave retained edits there, G4).
function updateConfigField(field,patch){const fold=patch.changed&&!field.kitModel().changed&&field.closest("details");field.update(patch);if(fold)fold.open=true;const error=field.querySelector(".field-error");if(error)field.input.setAttribute("aria-describedby",[field.input.getAttribute("aria-describedby"),error.id].filter(Boolean).join(" "));}
// Kit owns one immutable local signal. Only an internal restart hold transfers its route parent.
function ownConfiguration(form,signal){
  const owner=new AbortController();let parent=signal;
  const stop=()=>{if(owner.signal.aborted)return;parent.removeEventListener("abort",stop);if(form.configDispose)form.configDispose();for(const field of form.configFields||[])field.update({value:"",stored:false});for(const control of form.querySelectorAll("input,textarea,select"))control.value="";owner.abort();};
  form.configSignal=signal;form.uiSignal=owner.signal;
  form.configAlive=()=>!owner.signal.aborted&&form.isConnected;
  form.configParentIs=signal=>parent===signal&&!owner.signal.aborted;
  form.transferRouteOwner=(old,next)=>{if(!form.configAlive()||parent!==old||next.aborted)return false;next.addEventListener("abort",stop,{once:true});parent.removeEventListener("abort",stop);parent=next;form.configSignal=next;return true;};
  parent.addEventListener("abort",stop,{once:true});addEventListener("pagehide",stop,{once:true,signal:owner.signal});if(parent.aborted)stop();
}
// V15.7.1 retains the complete NTRIP controls in the current UI. The API already
// supports these values; keeping this renderer separate also makes the secret
// retention and numeric conversions explicit.
// Guided apply (#23c): the form sends only changed values, shows their effect before saving and keeps a saved baseline
// (form.configBaseline) from which the dirty state is the difference. pendingConfigEdit is filled by "Edit again".
let pendingConfigEdit=null;
const CONFIG_OFF={autocapitalize:"off",spellcheck:"false"};
// The limits mirror cfg_validation.validate_settings; "[^\/]*" is the slash rule in a form valid for the v flag of the pattern attribute.
const CONFIG_FIELD_ATTRS=Object.freeze(Object.fromEntries(Object.entries({wifi_ssid:{maxLength:32,...CONFIG_OFF},wifi_pass:{maxLength:63,minLength:8},ntrip_host:{maxLength:64,...CONFIG_OFF},ntrip_port:{inputMode:"numeric",min:1,max:65535},ntrip_mount:{maxLength:64,pattern:"[^\\/]*",...CONFIG_OFF},ntrip_user:{maxLength:64,...CONFIG_OFF},ntrip_fallback_host:{maxLength:64,...CONFIG_OFF},ntrip_fallback_port:{inputMode:"numeric",min:1,max:65535},ntrip_fallback_mount:{maxLength:64,pattern:"[^\\/]*",...CONFIG_OFF},ntrip_fallback_user:{maxLength:64,...CONFIG_OFF}}).map(([name,attrs])=>[name,Object.freeze(attrs)])));
// The staging block of GET /api/config; every missing or mistyped part falls back, so an older firmware needs no revision.
function configStaging(config){
  const staging=config&&plainObject(config.staging)?config.staging:{};
  return{revision:typeof staging.revision==="string"?staging.revision:null,keys:stringItems(staging.keys),restart_required:staging.restart_required===true};
}
function configLabels(keys){return keys.map(key=>localText(CONFIG_FIELD_LABELS[key]||key)).join(", ");}
// Read the controls directly: FormData skips the disabled ones while a request runs.
function configFormValues(form){
  const values={};
  for(const name of Object.keys(CONFIG_FORM_POLICY))if(form.elements[name])values[name]=form.elements[name].value;
  return values;
}
// Required fields, dirty state and marker follow the difference to the saved baseline.
function syncConfigForm(form){
  const base=form.configBaseline,values=configFormValues(form),keys=configChanges(values,base).keys,changed=keys.length>0,required=configRequired(values,base);
  for(const name of Object.keys(CONFIG_FORM_POLICY))if(form.elements[name]&&form.elements[name].tagName!=="SELECT")form.elements[name].required=required.includes(name);
  for(const field of form.configFields||[]){const name=field.input.name;updateConfigField(field,{changed:keys.includes(name),required:required.includes(name),stored:CONFIG_SECRET_FIELDS.includes(name)&&Boolean(base[name+"_set"])});}
  form.dataset.dirty=String(changed);
  const marker=form.querySelector(".unsaved-marker");if(marker)marker.hidden=!changed;
}
function clearFieldError(form,name){
  const control=name&&form.elements[name],note=name&&form.querySelector("#"+name+"-error");
  if(control){control.removeAttribute("aria-invalid");control.removeAttribute("aria-describedby");}
  if(note)note.remove();
}
function showFieldError(form,name,message){
  const control=form.elements[name];if(!control)return;
  clearFieldError(form,name);const fold=control.closest("details");if(fold)fold.open=true;
  const reason=String(message||"").replace(/^The configuration is invalid: /,"");
  control.setAttribute("aria-invalid","true");control.setAttribute("aria-describedby",name+"-error");
  (control.closest("label")||control.parentNode).append(h("small",{class:"field-error",id:name+"-error",textRaw:capacityText("Not accepted by the device: {reason}",{reason})}));
}
// Earlier staged changes (values never shown); rebuilt whenever the baseline's staging changes.
function syncStagedNote(form){
  const old=form.querySelector(".config-staged");if(old)old.remove();
  const staging=configStaging(form.configBaseline);if(!staging.keys.length)return;
  form.prepend(h("section",{class:"config-staged",role:"region","aria-label":tr("ui.guided_staged_title","Changes waiting in the device memory"),"data-revision":staging.revision},
    h("p",{textRaw:tr("ui.guided_staged_waiting","Waiting in the device memory from an earlier save (values not shown): {labels}. ‘Apply now’ restarts the device with them; a restart without ‘Apply’ drops them.",{labels:configLabels(staging.keys)})}),
    h("div",{class:"inline-actions"},iconButton(tr("ui.guided_apply_now","Apply now"),()=>retryApply(null),"primary"))));
  if(form.configBusy)form.querySelector(".config-staged button").disabled=true;
}
// The status line and the follow-up actions under it, also for the restart watch (retryApply).
function configNotice(form,kind,message){const state=form.querySelector("p.notice[role=status]");if(state){state.className=kind?"notice "+kind:"notice";state.textContent=message;}}
function configFollowup(form,items){const box=form.querySelector(".config-followup");if(box)replace(box,items);}
function configApplyBody(id,revision){return typeof revision==="string"?{apply_id:id,staging_revision:revision}:{apply_id:id};}
function configLaterText(form){return configStaging(form.configBaseline).keys.length?tr("ui.guided_kept_memory","Kept in the device memory only. A restart before ‘Apply’ drops these changes."):tr("ui.guided_saved_later","Saved. The settings take effect after the next restart.");}
// The confirmation of the staged changes as read from the device (keys only, E19); resolves true for "Apply all and restart".
async function stagedApplyChoice(form,keys,changed){
  const signal=form.configSignal;
  const old=form.querySelector("section.config-apply");if(old)old.remove();
  let live=store.state.live;
  try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,cache:"no-store",signal});}catch(_){}
  if(!form.isConnected||signal&&signal.aborted)return false;
  const warning=restartWarningText(live),labels=configLabels(keys);
  return new Promise(resolve=>{
    const stop=()=>done(false),done=value=>{if(signal)signal.removeEventListener("abort",stop);block.remove();resolve(value);};
    const block=h("section",{class:"config-apply",role:"region","aria-label":tr("ui.guided_apply_title","Apply the waiting changes"),"data-changed":String(changed),tabindex:"-1"},
      h("p",{textRaw:changed?tr("ui.guided_staging_changed_meanwhile","The changes waiting in the device memory changed in the meantime (values not shown): {labels}",{labels})
        :tr("ui.guided_apply_staged","Apply the changes waiting in the device memory and restart (values not shown): {labels}",{labels})}),
      warning?h("p",{class:"notice warn",textRaw:warning}):[],
      h("div",{class:"inline-actions"},iconButton(tr("ui.guided_apply_all","Apply all and restart"),()=>done(true),"primary"),
        iconButton(tr("ui.guided_later","Later"),()=>done(false),"secondary")));
    const state=form.querySelector("p.notice[role=status]");
    if(state)state.before(block);else form.append(block);
    if(signal)signal.addEventListener("abort",stop,{once:true});
    block.scrollIntoView({block:"nearest"});block.focus({preventScroll:true});
  });
}
// A refused or unsent apply: the values stay staged (the PUT succeeded), so the form is saved; message, then "Apply again".
function configApplyRefused(form,answer,attempt){
  const failure=answer.failure||{};
  if(failure.status===401)return;
  if(failure.status===409&&failure.code==="nothing_to_apply"){configNotice(form,"ok",tr("ui.guided_already_in_effect","Already in effect."));configFollowup(form,[]);return;}
  const message=answer.state==="not_sent"?answer.reason||tr("ui.guided_not_sent","No answer from the device; nothing was sent. Try again."):localText(failure.message||"");
  configNotice(form,answer.state==="not_sent"&&!answer.reason?"critical":"warn",[message,configLaterText(form)].filter(Boolean).join(" "));
  configFollowup(form,[iconButton(tr("ui.guided_action_retry","Apply again"),()=>retryApply(attempt),"primary")]);
}
// "Apply now"/"Apply again" (E19): confirm the read staging, apply it with the read revision; a changed staging is read again.
async function applyStagedChanges(form,config,{attempt=null,changed=false}={}){
  for(;;){
    if(!form.isConnected)return null;
    if(plainObject(config)){if(config.staging===undefined)delete form.configBaseline.staging;else form.configBaseline.staging=config.staging;syncStagedNote(form);}
    const staging=configStaging(config);
    configFollowup(form,[]);
    if(!staging.keys.length&&!staging.restart_required){
      configNotice(form,"warn",tr("ui.guided_nothing_left","Nothing left to apply; a restart dropped the staged change. Edit again."));
      configFollowup(form,[iconButton(tr("ui.guided_action_edit","Edit again"),()=>{pendingConfigEdit={values:attempt,code:null};renderRoute();},"secondary")]);
      return null;
    }
    if(!await stagedApplyChoice(form,staging.keys,changed)){if(form.isConnected)configNotice(form,"warn",configLaterText(form));return null;}
    if(!form.isConnected)return null;
    const target=attempt&&typeof attempt.wifi_ssid==="string"?attempt.wifi_ssid:null;
    const answer=await requestRestart("apply",id=>api.post("/api/config/apply",configApplyBody(id,staging.revision)),{attempt,target_ssid:target,signal:form.configSignal});
    if(answer.state==="accepted"||answer.state==="uncertain"){
      configNotice(form,"ok",tr("ui.guided_restart_started","Saved. The device restarts now – the panel shows each step."));
      startRestartWatch("apply",answer.marker);return answer;
    }
    if(answer.state==="refused"&&answer.failure.status===409&&answer.failure.code==="staging_changed"){
      try{config=await api.json("/api/config",{timeout:RESTART_TIMING.requestTimeoutMs});changed=true;continue;}catch(_){}
    }
    configApplyRefused(form,answer,attempt);return answer;
  }
}
// After a PUT that staged changes: the apply with the PUT revision (E5 (d)-(f), E18). The form is saved in every case.
async function applyAfterSave(form,changes,summary){
  const attempt=restartAttempt(changes),base=form.configBaseline;
  const target=typeof changes.wifi_ssid==="string"?changes.wifi_ssid:typeof base.wifi_ssid==="string"&&base.wifi_ssid?base.wifi_ssid:null;
  const answer=await requestRestart("apply",id=>api.post("/api/config/apply",configApplyBody(id,summary.staging_revision)),{attempt,target_ssid:target,signal:form.configSignal});
  const started=answer.state==="accepted"||answer.state==="uncertain";
  await commitSavedForm(form,changes,{fresh:false,later:!started});
  if(started){
    configNotice(form,"ok",tr("ui.guided_restart_started","Saved. The device restarts now – the panel shows each step."));
    startRestartWatch("apply",answer.marker);return;
  }
  noteSavedStaging(form,summary);
  if(answer.state==="refused"&&answer.failure.status===409&&answer.failure.code==="staging_changed"){
    let config=null;
    try{config=await api.json("/api/config",{timeout:RESTART_TIMING.requestTimeoutMs});}catch(_){}
    if(config){applyStagedChanges(form,config,{attempt,changed:true});return;}
  }
  configApplyRefused(form,answer,attempt);
}
// E9: without an active watch a final result of this device start (or of unknown time) is shown neutrally, never as a verdict.
// A read that answers once a watch began shows nothing; a line shown before a watch began stays during it (today's behaviour).
let lastChangeClosed=false;
async function lastChangeNotice(form,signal){
  if(lastChangeClosed||restartWatchState||readRestartMarker(restartStorage(),Date.now()))return;
  const timeout=RESTART_TIMING.requestTimeoutMs;
  // The live answer of this call proves "since the last device start" and dates the result; without it no line.
  let result=null,live=null,arrivedAt=0;
  try{[result,live]=await Promise.all([api.json("/api/config-result",{signal,timeout}),api.json("/api/ui/live",{signal,timeout}).then(value=>{arrivedAt=Date.now();return value;})]);}catch(_){return;}
  const region=form.querySelector(':scope>[data-notice-region="last-change"]');
  if(!form.isConnected||!region||restartWatchState||lastChangeClosed)return;
  const judged=judgeConfigResult(null,result);if(judged.state!=="observed")return;
  const current=live&&plainObject(live.system)?live.system.boot_id:undefined;
  const state=result.boot_id==null?"historic_unknown":typeof current==="string"&&result.boot_id===current?"historic_boot":null;
  if(!state)return;
  const view=restartOutcomeView(Object.assign({},judged,{state}),null,{}),at=configResultTime(result,live,arrivedAt);
  const line=ui.callout(judged.reported==="connected"?"info":"warn",(at?RtkI18n.formatTime(at)+" · ":"")+view.text,{signal:form.uiSignal,onDismiss:()=>{lastChangeClosed=true;line.remove();}});
  // The line arrives after the page into the status region primed at mount, so the result is announced.
  line.classList.add("config-last-change");line.dataset.notice="last-change";replace(region,line);
}
// After a save the form shows the saved state: sent secrets are cleared, the network list is masked, dirty is the diff.
// fresh reads GET /api/config; a save that stages changes (later) or a failing read uses the computed baseline.
async function commitSavedForm(form,changes,{fresh=true,later=false}={}){
  let base=savedBaseline(form.configBaseline,changes);
  if(fresh&&!later){try{base=await api.json("/api/config");}catch(_){}}
  const keepNtrip=form.preserveNtrip?.();if(keepNtrip)for(const key of Object.keys(base))if(key.startsWith("ntrip_"))base[key]=form.configBaseline[key];
  form.configBaseline=base;
  for(const name of CONFIG_SECRET_FIELDS)if(form.elements[name]&&(!keepNtrip||name==="wifi_pass"))form.elements[name].value="";
  if(form.elements.wifi_networks)form.elements.wifi_networks.value=maskedNetworkText(base.wifi_networks);
  syncConfigForm(form);
}
function noteSavedStaging(form,summary){
  form.configBaseline.staging={revision:typeof summary.staging_revision==="string"?summary.staging_revision:null,keys:stringItems(summary.staged),restart_required:summary.restart_required===true};
  syncStagedNote(form);
}
// A counter is an ordering fence only. Complete proof and readback are separate authorities.
function ntripEvidence(tx,live){
  const net=live&&live.network||{},load=net.ntrip_config_loads,limit=536870911,age=net.msm_age_sec;
  if(!tx||typeof tx.applied!=="boolean"||!tx.boot||live?.system?.boot_id!==tx.boot||!Number.isInteger(tx.fence)||tx.fence<0||tx.fence>=limit||!Number.isInteger(load)||load>=limit||load<tx.fence||tx.applied&&load===tx.fence)return{state:"unknown"};
  const trial=net.ntrip_trial;
  if(tx.applies){if(!trial||!["running","confirmed","reverted"].includes(trial.state))return{state:"unknown"};if(trial.state==="reverted")return{state:"reverted",load,reason:trial.reason,previous:trial.previous_label};if(trial.state!=="confirmed")return{state:trial.remaining_sec===0?"reverting":"running",load};}
  return Number.isInteger(age)&&age>=0&&age<=limit?{state:"confirmed",load}:{state:"waiting",load};
}
// Config identity binds hidden credentials; it never substitutes for a completed load or MSM proof.
function ntripRevision(value,boot){const match=typeof value==="string"&&/^([0-9a-f]{8}):(0|[1-9]\d{0,8})$/.exec(value);return match&&match[1]===boot&&Number(match[2])<536870911?value:null;}
// Ignore ordinary telemetry and age advancement; these fields identify competing live authority.
function ntripAuthority(live){const net=live?.network||{},trial=net.ntrip_trial,age=net.msm_age_sec;return JSON.stringify([live?.system?.boot_id,net.ntrip_config_loads,trial?.state,trial?.previous_label,trial?.reason,Number.isInteger(age)&&age>=0&&age<=536870911]);}
function ntripReadbackCurrent(observed,live,latest,boot){const currentBoot=latest?.system?.boot_id,readBoot=live?.system?.boot_id,load=latest?.network?.ntrip_config_loads,readLoad=live?.network?.ntrip_config_loads;if(currentBoot&&currentBoot!==boot&&readBoot===boot||currentBoot===readBoot&&Number.isInteger(load)&&Number.isInteger(readLoad)&&load>readLoad)return false;return latest===observed||ntripAuthority(latest)===ntripAuthority(live);}
function ntripConfigMatches(expected,actual){return Boolean(actual)&&Object.keys(CONFIG_FORM_POLICY).filter(key=>key.startsWith("ntrip_")).every(key=>CONFIG_SECRET_FIELDS.includes(key)?Boolean(expected[key+"_set"])===Boolean(actual[key+"_set"]):expected[key]===actual[key]);}
function ntripSteps(live,phase,detail,applies){
  const connection=ntripStep(live),done=typeof applies==="boolean"&&!['idle','checking','rejected'].includes(phase),failed=phase==="reverted"||phase==="no_data",confirmed=phase==="confirmed",disabled=phase==="disabled";
  return[{id:"validate",title:ntripText("validate"),state:phase==="rejected"?"fail":phase==="checking"?"active":done?"done":"pending",detail:phase==="rejected"?detail:""},
    {id:"apply",title:ntripText("apply"),state:done?"done":"pending",detail:done?ntripText(applies?"rollback_set":"applied"):""},
    {id:"connect",title:ntripText("connect"),state:disabled?"done":done&&connection.state==="fail"?"fail":done&&connection.state==="ok"?"done":done?"active":"pending",markState:disabled?"off":undefined,detail:done?[(live?.network?.ntrip_state==="streaming"?ntripText("connected"):connection.detail),ntripText("elapsed_unknown")].join(" · "):""},
    {id:"corrections",title:ntripText("corrections"),state:failed?"fail":confirmed||disabled?"done":done?"active":"pending",markState:disabled?"off":undefined,detail:done?detail:""}];
}
// Restore shares the projection, but only this restart's fresh context can advance it.
function restoreNtripSteps(marker,context){
  const live=context.live,net=live?.network||{},trial=net.ntrip_trial,known=context.outcome?.state==="connected"&&context.config&&bootChanged(marker,live)===true;
  const phase=!known?"idle":context.config.ntrip_enabled===false?"disabled":trial?.state==="reverted"?"reverted":Number.isInteger(net.msm_age_sec)&&net.msm_age_sec>=0&&net.msm_age_sec<=536870911?"confirmed":"waiting";
  const detail=!known?ntripText("unknown"):phase==="disabled"?ntripText("disabled"):phase==="reverted"?ntripText("reverted",{endpoint:trial.previous_label||"—",reason:ntripErrorText(trial.reason)}):phase==="confirmed"?ntripText("observed_proof"):trial?.state==="running"?ntripText(trial.remaining_sec===0?"reverting":"remaining",{seconds:trial.remaining_sec??"—"}):ntripText("waiting_epoch");
  return ntripSteps(live,phase,detail,known?Boolean(trial):undefined);
}
function attachNtripProgress(form){
  const steps=ui.stepList([]),message=h("p",{role:"status"}),details=h("p"),retry=ui.button("secondary",{label:ntripText("check_effective"),signal:form.uiSignal,onActivate:()=>verify(true)}),panel=ui.card({content:[ui.sectionLabel(ntripText("progress")),steps,details,message,retry]});panel.classList.add("ntrip-progress");
  let tx=null,serial=0,reading=false,observedRunning=false,observedTerminal=null;
  const endpoint=base=>["ntrip_","ntrip_fallback_"].filter(prefix=>base?.[prefix+"host"]).map(prefix=>`${base[prefix+"mount"]||"—"} @ ${base[prefix+"host"]}:${base[prefix+"port"]}`).join(" · ")||"—";
  const blocked=()=>Boolean(reading||!(tx?.readback&&tx.readback===store.state.live)&&(tx?.applies&&!tx.readback&&tx.boot===store.state.live?.system?.boot_id&&!['confirmed','reverted','rejected'].includes(tx.phase)||store.state.live?.network?.ntrip_trial?.state==="running"));
  const set=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const commit=(actual,clear)=>{form.configBaseline=actual;if(clear){for(const key of CONFIG_SECRET_FIELDS)form.elements[key].value="";form.elements.wifi_networks.value=maskedNetworkText(actual.wifi_networks);}syncConfigForm(form);syncStagedNote(form);};
  async function verify(explicit=false){
    if(reading||!tx||!form.configAlive())return;const token=serial,current=tx,signal=form.configSignal,observed=store.state.live,evidence=ntripEvidence(current,observed),key=JSON.stringify([evidence.state,evidence.load]);
    if(!explicit&&current.checked===key)return;current.checked=key;reading=true;paint();
    try{const before=await api.json("/api/ui/live",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
      const actual=await api.json("/api/config",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
      const live=await api.json("/api/ui/live",{signal,cache:"no-store"});if(!form.configAlive()||token!==serial||signal.aborted)return;
      if(!ntripReadbackCurrent(observed,live,store.state.live,current.boot)){current.phase="unknown";return;}
      const sameBoot=before?.system?.boot_id&&before.system.boot_id===live?.system?.boot_id,load=before?.network?.ntrip_config_loads,nextLoad=live?.network?.ntrip_config_loads;
      const stable=sameBoot&&Number.isInteger(load)&&load>=0&&load<536870911&&load===nextLoad;
      const inactive=![before,live].some(value=>value?.network?.ntrip_trial?.state==="running"),proof=stable?ntripEvidence(current,live):{state:"unknown"},same=ntripConfigMatches(current.target,actual),bound=current.revision&&current.revision===ntripRevision(actual?.ntrip_revision,current.boot);
      // Read-back settings govern editing; correction proof is a separate decision.
      if(!same||!bound||Number.isInteger(load)&&Number.isInteger(nextLoad)&&load!==nextLoad)current.conflicted=true;
      if(stable||explicit&&sameBoot&&inactive&&load===nextLoad&&(load==null||load===536870911)){commit(actual,false);if(inactive){current.readback=observed||{};}}
      if(same&&!current.conflicted&&(proof.state==="confirmed"||current.applies===false&&current.target.ntrip_enabled===false&&proof.state!=="unknown")){current.phase=current.target.ntrip_enabled===false?"disabled":"confirmed";commit(actual,form.configEditSerial===current.edit);}
      else if(proof.state==="reverted"&&current.applies){current.phase="reverted";current.reason=proof.reason;current.effective=endpoint(actual);}
      else current.phase=current.conflicted||!same||proof.state==="unknown"||proof.state==="confirmed"?"unknown":"waiting";
    }catch(error){if(form.configAlive()&&token===serial&&!signal.aborted)current.phase="unknown";}
    finally{reading=false;if(form.configAlive()&&token===serial){paint();form.refreshLock?.();}}
  }
  function paint(){
    if(!form.configAlive())return;const live=store.state.live||{},network=live.network||{},trial=network.ntrip_trial,fresh=liveView(livePollIntervalMs(currentRoute().path)).link==="live";
    if(!tx&&fresh&&trial?.state==="running")observedRunning=true;
    if(!tx&&observedRunning&&fresh&&['confirmed','reverted'].includes(trial?.state)&&observedTerminal!==trial.state){observedTerminal=trial.state;const token=serial,signal=form.configSignal;api.json("/api/config",{signal,cache:"no-store"}).then(actual=>{if(form.configAlive()&&token===serial&&!signal.aborted){commit(actual,false);paint();}},()=>{});}
    if(tx?.restart&&live.system?.boot_id&&live.system.boot_id!==tx.boot)tx.phase="unknown";
    if(tx?.phase==="waiting"&&fresh&&["confirmed","reverted"].includes(trial?.state)&&ntripEvidence(tx,live).state==="unknown")tx.phase="unknown";
    const phase=tx?.phase||(trial?.state==="reverted"?"reverted":trial?.state==="confirmed"&&Number.isInteger(network.msm_age_sec)&&network.msm_age_sec>=0&&network.msm_age_sec<=536870911?"confirmed":trial?"waiting":"idle"),proof=tx&&ntripEvidence(tx,live),remaining=trial?.remaining_sec,waiting=tx&&!['confirmed','reverted','disabled','rejected','checking'].includes(phase);
    let detail=(!tx||tx.applies)&&trial?.state==="running"?ntripText(remaining===0?"reverting":"remaining",{seconds:remaining??"—"}):ntripText("waiting_epoch")+(tx?.applies===false?" "+ntripText("preview_no_trial"):"");
    if(!fresh)detail=deviceLast(detail);
    if(phase==="confirmed")detail=ntripText(tx?"confirmed":"observed_proof");else if(phase==="reverted")detail=ntripText("reverted",{endpoint:tx?.effective||trial?.previous_label||"—",reason:ntripErrorText(tx?.reason||trial?.reason)});else if(phase==="disabled")detail=ntripText("disabled");else if(phase==="unknown")detail=ntripText("unknown");else if(phase==="rejected")detail=tx.reason;
    else if(waiting&&fresh&&tx.applies===false&&performance.now()-tx.started>=60000)detail=ntripText("no_data",{reason:network.last_ntrip_error_code?ntripErrorText(network.last_ntrip_error_code):ntripText("unknown")});
    const shown=waiting&&fresh&&tx.applies===false&&performance.now()-tx.started>=60000?"no_data":phase==='idle'&&trial?'waiting':phase,rows=ntripSteps(fresh?live:null,shown,detail,tx?tx.applies:trial?true:undefined);if(!fresh)for(const row of rows.slice(2))row.markState="stale";
    steps.update({steps:rows,activeId:rows.find(row=>row.state==="active")?.id});set(details,ntripText("configured",{endpoint:endpoint(form.configBaseline)}));set(message,tx?["confirmed","reverted","disabled","unknown"].includes(phase)?detail:"":trial?(fresh?value=>value:deviceLast)(ntripText("observed",{state:deviceText(trial.state)})):ntripText("before"));const hidden=!(tx&&phase==="unknown");if(retry.hidden!==hidden)retry.hidden=hidden;retry.update({disabled:reading,reason:reading?ntripText("busy"):""});
    if(waiting&&fresh&&['confirmed','reverted'].includes(proof.state))verify();form.refreshLock?.();
  }
  form.preserveNtrip=()=>Boolean(tx&&!["confirmed","reverted","disabled","rejected"].includes(tx.phase));
  form.configDispose=()=>{serial++;tx=null;};deviceWatch(form.uiSignal,paint);
  return{panel,paint,blocked,begin(changes){serial++;const revision=form.configBaseline.staging?.revision||"",boot=/^([0-9a-f]{8})-\d+$/.exec(revision);tx={phase:"checking",target:savedBaseline(form.configBaseline,changes),boot:boot?.[1]||store.state.live?.system?.boot_id,edit:form.configEditSerial,started:performance.now()};paint();},async accepted(summary,restart=false){if(!tx)return;tx.restart=restart;tx.applies=summary?.trial?.applies;tx.fence=summary?.trial?.load_before;tx.revision=ntripRevision(summary?.trial?.revision,tx.boot);tx.applied=Array.isArray(summary?.applied)?summary.applied.some(key=>typeof key==="string"&&key.startsWith("ntrip_")):null;tx.phase=tx.revision&&typeof tx.applies==="boolean"&&Number.isInteger(tx.fence)&&tx.fence>=0&&tx.fence<536870911?"waiting":"unknown";if(!restart&&!tx.applies&&tx.phase!=="unknown")await verify(true);paint();},rejected(error){if(!tx)return;tx.phase=apiFailure(error).definitive?"rejected":"unknown";tx.reason=localText(error.message||String(error));paint();}};
}
// #119 V2: the caster steps move into the action bar from the save on. Reads the rows, the check button, the locks and the
// raw live trial; writes no step and sends nothing. A close holds only for the live state it was tapped in (seen()).
function ntripDock(form,inner,bar){
  const steps=inner.panel.children[1],retry=inner.panel.children[4],note=h("p",{class:"config-dock-note",hidden:true}),trialOf=()=>store.state.live?.network?.ntrip_trial;let begun=false,closedAt=null,refused="",seenRun=false;
  const seen=()=>{const live=store.state.live;return JSON.stringify([live?.system?.boot_id,live?.network?.ntrip_config_loads,trialOf()?.state]);};
  // Edit again: the first changed field (its fold opens), else the primary host.
  const edit=ui.button("secondary",{label:tr("ui.guided_action_edit","Edit again"),signal:form.uiSignal,onActivate:()=>{if(!form.configAlive())return;const input=(form.configFields.find(item=>item.kitModel().changed)||{}).input||form.elements.ntrip_host;input.closest("details")?.update({open:true});input.focus();}});
  const close=ui.button("secondary",{label:tr("ui.guided_action_close","Close"),signal:form.uiSignal,onActivate:()=>{begun=false;closedAt=seen();sync();}});
  const actions=h("div",{class:"inline-actions"},edit,close),node=h("div",{class:"config-dock"},inner.panel,bar),set=(item,key,value)=>{if(item[key]!==value)item[key]=value;};
  inner.panel.append(note,actions);
  function sync(){
    if(!form.configAlive())return;const trial=trialOf(),view=ntripDockView({rows:steps.kitModel().steps,trial,begun,closed:closedAt===seen(),busy:Boolean(form.configBusy||inner.blocked()),retryHidden:retry.hidden});
    set(inner.panel,"hidden",!view.shown);set(note,"textContent",view.endpoint?ntripText("dock_fallback",{endpoint:view.endpoint}):"");set(note,"hidden",!view.endpoint);
    set(edit,"hidden",!view.edit);set(close,"hidden",!view.close);set(actions,"hidden",!view.edit&&!view.close);set(bar,"hidden",view.covered);
    // 409 ntrip_trial_pending (R-177 F2): the remembered refusal leaves the status line once a seen running trial has ended.
    if(refused){if(trial?.state==="running")seenRun=true;else if(seenRun){if(form.querySelector("p.notice[role=status]")?.textContent===refused)configNotice(form,"","");refused="";}}
  }
  deviceWatch(form.uiSignal,sync);
  // begin and rejected run before the form's lock changes; the dock follows in the same task.
  return{...inner,node,paint(){inner.paint();sync();},begin(changes){begun=true;closedAt=null;refused="";inner.begin(changes);queueMicrotask(sync);},async accepted(summary,restart){await inner.accepted(summary,restart);sync();},rejected(error){refused=apiFailure(error).code==="ntrip_trial_pending"?localText(error.message||""):"";seenRun=false;inner.rejected(error);queueMicrotask(sync);}};
}
async function mountConfiguration(signal){
  replace(main,skeleton("Loading configuration"));
  const config=await api.json("/api/config",{signal});if(signal.aborted)return;
  const form=h("form",{class:"configuration-layout","data-dirty":"false"});
  form.configBaseline=config;ownConfiguration(form,signal);
  form.configFields=[];form.configEditSerial=0;
  const field=(name,label,type,help,options)=>configField(form,name,label,type,help,options);
  const card=(label,...content)=>{const node=ui.card({content:[ui.sectionLabel(ntripText(label)),...content]});node.classList.add("config-section");return node;};
  const scan=ui.button("secondary",{label:localText("Scan networks"),signal:form.uiSignal,onActivate:async()=>{
    if(form.configBusy)return;const owner=form.configSignal;lock(true);say("",localText("Scanning for Wi-Fi networks …"));
    try{let result=await api.json("/api/wifi-scan",{signal:owner});
      for(let attempt=0;result.status==="pending"&&attempt<16;attempt++){await new Promise(resolve=>setTimeout(resolve,750));if(owner.aborted||!form.configAlive())return;result=await api.json("/api/wifi-scan",{signal:owner});}
      if(owner.aborted||!form.configAlive())return;
      if(result.status==="pending")throw Error(ntripText("scan_pending"));
      if(result.status!=="ready")throw Error(ntripText("unknown"));
      const options=(result.networks||[]).map(network=>({value:network.ssid,label:`${network.ssid} · ${network.rssi} dBm`}));
      if(!options.length)throw Error(localText("No Wi-Fi networks were found."));
      const selected=await ui.sheet({title:localText("Visible Wi-Fi networks"),fields:[{name:"ssid",label:localText("Network"),type:"select",options}],submit:localText("Use network"),signal:form.uiSignal}).result;
      if(!form.configAlive()||owner.aborted)return;
      if(selected){form.elements.wifi_ssid.value=selected.ssid;clearFieldError(form,"wifi_ssid");closeReview();syncConfigForm(form);}
      say("ok",localText(selected?"Network selected. Save to apply it.":"Wi-Fi scan complete."));
    }catch(error){if(form.configAlive()&&!owner.aborted)say("critical",localText(error.message));}finally{if(form.configAlive())lock(false);}
  }});
  // One help line under the further networks; "?" adds the format (aria-expanded) and takes it back while the form's owner lives.
  const networks=field("wifi_networks","Fallback networks","text",ntripText("networks_help")),more=iconButton("?",()=>{if(!form.configAlive())return;const open=more.getAttribute("aria-expanded")!=="true";more.setAttribute("aria-expanded",String(open));updateConfigField(networks,{help:ntripText("networks_help")+(open?" "+tr("ui.network_format_help","Format: Name:Password. If only the name is provided, the saved password is retained."):"")});},"text");
  // "?" is described by the note it extends; while the form is locked that note also carries the lock reason.
  more.setAttribute("aria-expanded","false");more.setAttribute("aria-label",ntripText("networks_more"));more.setAttribute("aria-describedby",networks.querySelector("small").id);
  const wifi=card("section_wifi",field("wifi_ssid","SSID"),scan,field("wifi_pass","Password","password"),h("div",{class:"config-help"},networks,more));
  // The five fields of one caster endpoint; the fallback caster is a fold whose subtitle states what is set up.
  const caster=prefix=>["host","port","mount","user","pass"].map((key,index)=>field(prefix+key,["Host","Port","Mountpoint","Username","Password"][index],key==="port"?"number":key==="pass"?"password":"text"));
  const fallbackView=base=>base.ntrip_fallback_host?{sub:`${base.ntrip_fallback_mount||"—"} @ ${base.ntrip_fallback_host}:${base.ntrip_fallback_port}`,mark:undefined}:{sub:ntripText("fallback_empty"),mark:"off"};
  const enabled=field("ntrip_enabled","NTRIP client","text","",[{value:"1",label:localText("Enabled")},{value:"0",label:localText("Disabled")}]),primary=caster("ntrip_");
  const fallback=ui.disclosure({title:ntripText("fallback"),...fallbackView(config),open:false,content:caster("ntrip_fallback_"),signal:form.uiSignal});
  const ntrip=card("section_caster",enabled,...primary,fallback);
  const fields=h("fieldset",{class:"config-fields"},
    h("legend",{class:"visually-hidden",textRaw:tr("ui.guided_fields_legend","Configuration settings")}),wifi,ntrip);
  const marker=h("p",{class:"unsaved-marker",hidden:true,textRaw:tr("ui.guided_unsaved","Unsaved changes")});
  const review=h("section",{class:"config-review",role:"region","aria-label":tr("ui.guided_review_title","Review before saving"),tabindex:"-1",hidden:true});
  const state=h("p",{class:"notice",role:"status",
    text:"Changes are validated before the receiver restarts."});
  const checkButton=ui.button("primary",{label:ntripText("save_connect"),signal:form.uiSignal,onActivate:()=>form.requestSubmit()});
  const discard=ui.button("secondary",{label:ntripText("discard"),signal:form.uiSignal,onActivate:async()=>{
    if(form.configBusy)return;if(form.dataset.dirty==="true"&&!await ui.confirm({title:ntripText("discard_title"),description:ntripText("discard_detail"),confirmLabel:ntripText("discard"),danger:true,signal:form.uiSignal}).result)return;
    if(!form.configAlive())return;closeReview();for(const field of form.configFields){const name=field.input.name,base=form.configBaseline;field.update({value:CONFIG_SECRET_FIELDS.includes(name)?"":name==="wifi_networks"?maskedNetworkText(base.wifi_networks):name==="ntrip_enabled"?base[name]?"1":"0":base[name]??"",reset:(field.kitModel().reset||0)+1});clearFieldError(form,name);}syncConfigForm(form);
  }}),bar=ui.actionBar("1:2",discard,checkButton);
  // The route header (Edit connections, #119) holds for every focus; the form installs only its action bar.
  const path=currentRoute().path,installShell=()=>{shell.setActionBar(progress.node,"single",form.configSignal);};
  form.restoreShell=()=>{if(!form.configAlive()||!form.configParentIs(activeController&&activeController.signal)||currentRoute().path!==path||restartHoldActive())return;setHeader(currentRoute());installShell();};
  const followup=h("div",{class:"inline-actions config-followup"});
  const foot=h("p",{class:"config-foot"});
  const progress=ntripDock(form,attachNtripProgress(form),bar);form.append(fields,marker,review,state,followup,foot);
  let reviewSerial=0,locked=false;
  const say=(kind,message)=>{state.className=kind?"notice "+kind:"notice";state.textContent=message;};
  const closeReview=()=>{reviewSerial+=1;review.hidden=true;review.replaceChildren();};
  const lock=on=>{if(form.uiSignal.aborted)return;locked=on;form.configBusy=on;const trial=progress.blocked(),disabled=on||restartHoldActive()||trial,reason=disabled?ntripText(trial?store.state.live?.network?.ntrip_trial?.state==="running"?"trial_busy":"unknown":"busy"):"";fields.disabled=disabled;for(const field of form.configFields)updateConfigField(field,{disabled,reason});for(const button of [checkButton,discard,scan])button.update({disabled,reason});form.querySelectorAll(".config-review button,.config-staged button,.config-followup button").forEach(item=>{item.disabled=disabled;});};form.setLocked=lock;form.refreshLock=()=>lock(locked);
  // Every input clears its own field error, closes the review and recomputes required fields and the dirty state.
  form.addEventListener("input",event=>{if(locked||progress.blocked())return;form.configEditSerial++;clearFieldError(form,event.target&&event.target.name);closeReview();syncConfigForm(form);});
  // The review states what each group of changes does before anything is sent.
  const openReview=async()=>{
    if(progress.blocked()||!form.configAlive())return;const serial=++reviewSerial,{changes,keys}=configChanges(configFormValues(form),form.configBaseline);
    configFollowup(form,[]);
    if(!keys.length){closeReview();say("",tr("ui.guided_no_changes","No changes to save."));return;}
    const effects=configEffects(keys,configStaging(form.configBaseline));
    let warning="";
    if(effects.restart){let live=store.state.live;try{live=await api.json("/api/ui/live",{timeout:RESTART_TIMING.requestTimeoutMs,signal:form.configSignal});}catch(_){}warning=restartWarningText(live);}
    if(serial!==reviewSerial||!form.configAlive())return;
    const group=(effect,heading,list)=>h("div",{class:"config-effect","data-effect":effect},h("p",{textRaw:heading}),list.length?h("ul",{},...list.map(key=>h("li",{textRaw:localText(CONFIG_FIELD_LABELS[key]||key)}))):[]);
    const actions=h("div",{class:"inline-actions"});
    if(effects.restart)actions.append(iconButton(tr("ui.guided_save_restart","Save and restart"),()=>saveChanges(changes,"restart"),"primary"),iconButton(tr("ui.guided_save_later","Save without restart"),()=>saveChanges(changes,"later"),"secondary"));
    else actions.append(iconButton(tr("ui.guided_save","Save"),()=>saveChanges(changes,"plain"),"primary"));
    actions.append(iconButton(tr("ui.guided_back_to_editing","Back to editing"),()=>{closeReview();const control=form.elements[keys[0]];if(control)control.focus();},"secondary"));
    review.dataset.restart=String(effects.restart);
    replace(review,h("h2",{textRaw:tr("ui.guided_review_title","Review before saving")}),
      effects.restart?group("restart",effects.wifi.length?tr("ui.guided_review_restart_wifi","The device restarts. The new Wi-Fi settings stay only if it holds the connection for 10 s; otherwise it returns to the previous ones."):tr("ui.guided_review_restart_staged","The device restarts to apply the changes waiting in its memory."),effects.wifi):[],
      effects.caster.length?group("now",ntripText(effects.restart?"preview_restart":"preview_now")+" "+ntripText(changes.ntrip_enabled===false||!form.configBaseline.ntrip_enabled||!form.configBaseline.ntrip_host?"preview_no_trial":"preview_trial",{endpoint:form.configBaseline.ntrip_mount||"—"}),effects.caster):[],
      effects.earlier.length?h("p",{textRaw:tr("ui.guided_review_earlier","Also applied with this restart (values not shown): {labels}",{labels:configLabels(effects.earlier)})}):[],
      warning?h("p",{class:"notice warn",textRaw:warning}):[],actions);
    review.hidden=false;review.scrollIntoView({block:"nearest"});review.focus({preventScroll:true});
  };
  const saveFailed=async error=>{
    const failure=apiFailure(error);
    if(failure.status===409&&failure.code==="staging_changed"){
      try{const fresh=await api.json("/api/config",{signal:form.configSignal});if(!form.configAlive())return;if(fresh.staging===undefined)delete form.configBaseline.staging;else form.configBaseline.staging=fresh.staging;syncStagedNote(form);}catch(_){}
      say("warn",tr("ui.guided_staging_changed","The changes waiting in the device memory changed. Check them again."));
      await openReview();return;
    }
    closeReview();
    if(!failure.definitive){say("critical",tr("ui.guided_uncertain","No answer from the device. Reload the page and check whether the change was saved."));return;}
    const named=failure.status===400?configErrorField(failure.code,error.message):null;
    if(named&&form.elements[named]){showFieldError(form,named,error.message);say("critical",tr("ui.guided_field_rejected","Not saved: the device did not accept a value. See the marked field."));form.elements[named].focus();}
    else say("critical",localText(error.message));
  };
  const saved=async(summary,changes,choice)=>{
    closeReview();if(configEffects(Object.keys(changes),null).reload)await progress.accepted(summary,summary?.restart_required!==false);if(!form.configAlive())return;
    // Strict comparison: a reply without the field keeps the staged-apply flow.
    if(summary&&summary.restart_required===false){
      if(configEffects(Object.keys(changes),null).reload){say("",ntripText("checking_effective"));}
      else{await commitSavedForm(form,changes);say("ok",localText("Configuration saved and in effect; no restart needed."));}
      if(summary&&typeof summary.staging_revision==="string")noteSavedStaging(form,summary);
      return;
    }
    if(choice==="restart"){await applyAfterSave(form,changes,summary||{});return;}
    await commitSavedForm(form,changes,{fresh:false,later:true});
    noteSavedStaging(form,summary||{});
    // A restart after "Save" was not predicted (safe mode, a failed hand-over): the shared restart confirmation asks (E1).
    if(choice==="plain"&&summary&&summary.restart_required===true&&await confirmRestart({title:"Restart needed",
      description:"The device must restart for these settings to take effect.",submit:"Restart now"})){await applyAfterSave(form,changes,summary);return;}
    const kept=Boolean(summary&&Array.isArray(summary.staged)&&summary.staged.length);
    say(kept?"warn":"ok",kept?tr("ui.guided_kept_memory","Kept in the device memory only. A restart before ‘Apply’ drops these changes."):tr("ui.guided_saved_later","Saved. The settings take effect after the next restart."));
  };
  const saveChanges=async(changes,choice)=>{
    if(locked||progress.blocked()||!form.configAlive())return;const staging=configStaging(form.configBaseline);
    if(configEffects(Object.keys(changes),null).reload)progress.begin(changes);lock(true);say("",tr("ui.guided_saving","Saving …"));configFollowup(form,[]);
    let summary;
    try{summary=await api.put(staging.revision===null?"/api/config":"/api/config?staging_revision="+encodeURIComponent(staging.revision),changes,{signal:form.uiSignal});}
    catch(error){if(!form.configAlive())return;progress.rejected(error);lock(false);await saveFailed(error);return;}
    if(!form.configAlive())return;
    // A started restart watch keeps the form locked until it ends: its reload releases the dirty guard and would drop a new edit.
    try{await saved(summary,changes,choice);}
    finally{const watch=restartWatchState&&restartWatchState.promise;if(watch)watch.then(()=>lock(false),()=>lock(false));else lock(false);}
  };
  form.addEventListener("submit",event=>{event.preventDefault();if(!locked&&!restartHoldActive()&&form.configAlive())openReview();},{signal:form.uiSignal});
  // The hotspot footer follows the live network mode (AP_SETUP/AP_RECOVERY: the page runs over the device's own hotspot).
  deviceWatch(form.uiSignal,()=>{const text=ntripText(/^AP_/.test(store.state.live?.network?.net_mode||"")?"hotspot_ap":"hotspot");if(foot.textContent!==text)foot.textContent=text;fallback.update(fallbackView(form.configBaseline));});
  // An invalid folded field opens its fold; requestSubmit() could not report a field that is not focusable.
  form.addEventListener("invalid",event=>{if(fallback.contains(event.target))fallback.update({open:true});},{capture:true,signal:form.uiSignal});
  // "Edit again" (E16): only the values the marker may keep; passwords come from nowhere, the dirty state is the diff.
  const edit=pendingConfigEdit;pendingConfigEdit=null;
  const values=edit&&plainObject(edit.values)?edit.values:{};
  for(const name of RESTART_MARKER_FIELDS)if(typeof values[name]==="string"&&form.elements[name])form.elements[name].value=values[name];
  syncConfigForm(form);syncStagedNote(form);
  const focus=currentRoute().params.focus;
  if(focus==="fallback"||form.configFields.some(item=>item.kitModel().changed&&fallback.contains(item)))fallback.update({open:true});
  // F3: the last-change region is empty and in the page from mount on; lastChangeNotice only fills it.
  form.prepend(h("div",{class:"config-last-change-region",role:"status","data-notice-region":"last-change"}));
  replace(main,form);installShell();progress.paint();
  setConnection("Configuration loaded","ok");
  if(edit){const target=form.elements[edit.code==="authentication_failed"?"wifi_pass":"wifi_ssid"];if(target)target.focus();}
  else{lastChangeNotice(form,signal);const target=form.elements[focus==="fallback"?"ntrip_fallback_host":focus==="ntrip"?"ntrip_host":""];if(target)target.focus({preventScroll:true});}
}
