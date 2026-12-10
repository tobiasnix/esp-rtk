// SPDX-License-Identifier: AGPL-3.0-only
// Streaming validation retains grammar state and fixed archive metadata, never a second survey tree.
function exportUtf8State(){return{remaining:0,min:128,max:191,valid:true};}
function exportUtf8Scan(state,bytes){for(const byte of bytes){if(!state.valid)break;if(state.remaining){if(byte<state.min||byte>state.max){state.valid=false;break;}state.remaining--;state.min=128;state.max=191;}else if(byte<128)continue;else if(byte>=194&&byte<=223)state.remaining=1;else if(byte>=224&&byte<=239){state.remaining=2;state.min=byte===224?160:128;state.max=byte===237?159:191;}else if(byte>=240&&byte<=244){state.remaining=3;state.min=byte===240?144:128;state.max=byte===244?143:191;}else state.valid=false;}return state.valid;}
function exportJsonRecord(){
  const meta=Object.create(null),seen=new Set(),known=["record","kind","schema_version","profiles","algorithm","content_sha256","records","active_project_id","active_line_id","auto_distance_m"];
  let frames=new Uint8Array(16),depth=0,rootKey=null;
  // Four bits per ancestor; the32MiB accepted-backup limit permits at most16Mi containers.
  const frame=()=>depth?(frames[(depth-1)>>1]>>(((depth-1)&1)*4))&15:0;
  const setFrame=code=>{const index=(depth-1)>>1,shift=((depth-1)&1)*4;frames[index]=(frames[index]&~(15<<shift))|(code<<shift);};
  const pushFrame=object=>{if(depth>=16777216){valid=false;return;}if((depth>>1)>=frames.length){const next=new Uint8Array(frames.length*2);next.set(frames);frames=next;}depth++;setFrame(object?8:0);};
  let valid=true,started=false,done=false,mode="",raw="",capture=false,keyString=false,escaped=false,unicode=0,literal="",literalAt=0,numberState="";
  const whitespace=byte=>byte===32||byte===9||byte===13;
  const valueAllowed=()=>!depth?!started:frame()&8?(frame()&7)===3:[0,1].includes(frame()&7);
  const store=(type,value)=>{
    if(depth!==1||!known.includes(rootKey))return;
    if(seen.has(rootKey)){valid=false;return;}seen.add(rootKey);
    meta[rootKey]={type,value};
  };
  const accepted=(type,value)=>{if(!depth){done=true;return;}const code=frame();if(code&8)store(type,value);setFrame((code&8)|4);};
  const selected=()=>depth===1&&["record","kind","schema_version","algorithm","content_sha256","records","auto_distance_m"].includes(rootKey);
  const finishNumber=()=>{if(!["zero","integer","fraction","exponent-digits"].includes(numberState)){valid=false;return;}accepted("number",capture?Number(raw):undefined);mode="";raw="";};
  const numberByte=byte=>{
    const digit=byte>=48&&byte<=57,nonzero=byte>=49&&byte<=57;
    if(numberState==="sign"){if(!digit)return false;numberState=byte===48?"zero":"integer";}
    else if(numberState==="zero"){if(byte===46)numberState="dot";else if(byte===69||byte===101)numberState="exponent";else return false;}
    else if(numberState==="integer"){if(digit){}else if(byte===46)numberState="dot";else if(byte===69||byte===101)numberState="exponent";else return false;}
    else if(numberState==="dot"){if(!digit)return false;numberState="fraction";}
    else if(numberState==="fraction"){if(digit){}else if(byte===69||byte===101)numberState="exponent";else return false;}
    else if(numberState==="exponent"){if(byte===43||byte===45)numberState="exponent-sign";else if(digit)numberState="exponent-digits";else return false;}
    else if(numberState==="exponent-sign"){if(!digit)return false;numberState="exponent-digits";}
    else if(numberState==="exponent-digits"){if(!digit)return false;}
    else if(nonzero)numberState="integer";else return false;
    if(capture){raw+=String.fromCharCode(byte);if(raw.length>32)valid=false;}return true;
  };
  function feed(byte){
    if(!valid)return;
    if(mode==="string"){
      if(capture){raw+=String.fromCharCode(byte);if(raw.length>(keyString?128:512)){if(keyString){capture=false;raw="";}else valid=false;}}
      if(unicode){if(!/[0-9a-f]/i.test(String.fromCharCode(byte)))valid=false;unicode--;return;}
      if(escaped){escaped=false;if(byte===117)unicode=4;else if(![34,92,47,98,102,110,114,116].includes(byte))valid=false;return;}
      if(byte===92){escaped=true;return;}
      if(byte<32){valid=false;return;}
      if(byte!==34)return;
      let value;try{if(capture)value=JSON.parse(raw);}catch(_){valid=false;return;}
      mode="";raw="";
      if(keyString){if(depth===1)rootKey=value;setFrame(10);}else accepted("string",value);
      return;
    }
    if(mode==="literal"){
      if(byte!==literal.charCodeAt(literalAt++)){valid=false;return;}
      if(literalAt===literal.length){mode="";accepted(literal==="null"?"null":"boolean",undefined);}return;
    }
    if(mode==="number"){
      if(whitespace(byte)||[44,93,125].includes(byte)){finishNumber();if(!valid)return;}
      else{if(!numberByte(byte))valid=false;return;}
    }
    if(whitespace(byte))return;
    if(done){valid=false;return;}
    const code=frame(),isKey=Boolean(depth&&(code&8)&&[0,1].includes(code&7));
    if(byte===34){
      if(!isKey&&!valueAllowed()){valid=false;return;}
      mode="string";keyString=isKey;capture=isKey?depth===1:selected();raw=capture?'"':"";escaped=false;unicode=0;return;
    }
    if(byte===58){if(!depth||code!==10)valid=false;else setFrame(11);return;}
    if(byte===44){if(!depth||(code&7)!==4)valid=false;else setFrame((code&8)|1);return;}
    if(byte===125||byte===93){
      if(!depth||Boolean(code&8)!==(byte===125)||![0,4].includes(code&7)){valid=false;return;}
      depth--;accepted(code&8?"object":"array",undefined);return;
    }
    if(!valueAllowed()){valid=false;return;}
    if(byte===123||byte===91){
      if(!started&&byte!==123){valid=false;return;}
      started=true;pushFrame(byte===123);return;
    }
    if(!depth){valid=false;return;}
    capture=selected();raw="";
    if(byte===45||byte>=48&&byte<=57){mode="number";numberState=byte===45?"sign":byte===48?"zero":"integer";if(capture)raw=String.fromCharCode(byte);return;}
    if([116,102,110].includes(byte)){mode="literal";literal=byte===116?"true":byte===102?"false":"null";literalAt=1;return;}
    valid=false;
  }
  return{feed,finish(){if(mode==="number")finishNumber();return valid&&started&&done&&!mode&&!depth?meta:null;}};
}
function projectCsvHeader(){return "id,type,name,longitude,latitude,altitude_msl_m,altitude_ellipsoid_m,geoid_separation_m,antenna_height_m,ground_height_msl_m,height_reference,line_id,chainage_m,lateral_offset_m,side,fix_status,satellites,hdop,correction_age_sec,samples,rtk_fixed_samples,horizontal_max_deviation_m,vertical_max_deviation_m,gst_samples,gst_horizontal_sigma_mean_m,gst_horizontal_sigma_max_m,gst_vertical_sigma_mean_m,gst_vertical_sigma_max_m,station_id,ntrip_mount,reference_frame,reference_frame_epoch,reference_frame_source,gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note";}
function exportCsvValidator(){
  const utf8=exportUtf8State(),expected=projectCsvHeader(),columns=expected.split(",").length;
  let valid=true,header="",headerDone=false,phase=0,cells=1,started=false,cr=false;
  const endRow=()=>{if(phase===2||cells!==columns)valid=false;phase=0;cells=1;started=false;};
  return{scan(bytes){
    if(!exportUtf8Scan(utf8,bytes))valid=false;
    for(const byte of bytes){
      if(!valid)break;
      if(!headerDone){if(byte===10){if(header.endsWith("\r"))header=header.slice(0,-1);valid=header===expected;header="";headerDone=true;}else{header+=String.fromCharCode(byte);if(header.length>expected.length+1)valid=false;}continue;}
      if(cr){cr=false;if(byte!==10){valid=false;break;}endRow();continue;}
      started=true;
      if(phase===2){if(byte===34)phase=3;continue;}
      if(phase===3&&byte===34){phase=2;continue;}
      if(byte===44){cells++;phase=0;continue;}
      if(byte===13){cr=true;continue;}
      if(byte===10){endRow();continue;}
      if(phase===3){valid=false;break;}
      if(byte===34){if(phase!==0){valid=false;break;}phase=2;}else phase=1;
    }
  },complete(){return valid&&utf8.valid&&!utf8.remaining&&headerDone&&!started&&!cr&&phase===0;}};
}
function exportArchiveValidator(){
  const utf8=exportUtf8State();let row=exportJsonRecord(),valid=true,bytesInRow=0,records=0,footer=false,integrity=false;
  const value=(meta,key,type)=>meta[key]&&meta[key].type===type?meta[key].value:undefined;
  const accept=meta=>{
    if(!meta||integrity){valid=false;return;}
    const kind=value(meta,"record","string");
    if(records===0){if(kind!=="header"||value(meta,"kind","string")!=="survey_backup"||value(meta,"schema_version","number")!==5||meta.profiles?.type!=="array")valid=false;}
    else if(kind==="integrity"){
      if(!footer||value(meta,"algorithm","string")!=="sha256"||!/^[0-9a-f]{64}$/.test(value(meta,"content_sha256","string")||"")||!Number.isSafeInteger(value(meta,"records","number"))||value(meta,"records","number")!==records)valid=false;
      integrity=true;return;
    }else if(footer||!["project","line","vertex","asset","footer"].includes(kind)){valid=false;return;}
    if(kind==="footer"){
      if(!["string","null"].includes(meta.active_project_id?.type)||!["string","null"].includes(meta.active_line_id?.type)||!Number.isFinite(value(meta,"auto_distance_m","number")))valid=false;
      footer=true;
    }
    records++;if(!Number.isSafeInteger(records))valid=false;
  };
  return{scan(bytes){if(!exportUtf8Scan(utf8,bytes))valid=false;for(const byte of bytes){if(!valid)break;if(byte===10){if(!bytesInRow){valid=false;break;}accept(row.finish());row=exportJsonRecord();bytesInRow=0;}else{row.feed(byte);bytesInRow++;}}},complete(){return valid&&utf8.valid&&!utf8.remaining&&bytesInRow===0&&footer&&integrity;}};
}
// All formats use the same transfer owner. The API's "backup" is the restorable project archive.
function projectExportFormats(project){const base=`/api/tracking/export?project_id=${encodeURIComponent(project.id)}`,row=(format,text,type,extension,apiFormat=format)=>{const [label,...rest]=text.split(" – ");return{format,label,description:rest.join(" – "),type,extension,href:`${base}&format=${apiFormat}`};};return[row("geojson",tr("ui.export_geojson","GeoJSON – lines and object points"),"application/geo+json","geojson"),row("csv",tr("ui.export_csv","Point CSV – object points"),"text/csv","csv"),row("archive",tr("ui.export_archive","Project archive – can be restored"),"application/x-ndjson","ndjson","backup")];}
function exportResponseLength(response,spec){if(response.status!==200||response.headers.get("Content-Type")?.split(";",1)[0].trim().toLowerCase()!==spec.type)return false;const length=response.headers.get("Content-Length");return length===null?null:/^\d+$/.test(length)&&Number.isSafeInteger(Number(length))?Number(length):false;}
function exportValidator(format){if(format==="csv")return exportCsvValidator();if(format==="archive")return exportArchiveValidator();const state=jsonEnvelopeStart(),utf8=exportUtf8State();return{scan(bytes){exportUtf8Scan(utf8,bytes);jsonEnvelopeScan(state,bytes);},complete(){return utf8.valid&&!utf8.remaining&&jsonEnvelopeComplete(state);}};}
// M2 #46: the visible GeoJSON export of the export sheet: pure helpers (time, size, completeness, outcome texts), the component and its close question.
const EXPORT_STALL_MS=30000,EXPORT_TICK_MS=1000;
function exportElapsedText(ms){const total=Number.isFinite(ms)&&ms>0?Math.floor(ms/1000):0,hours=Math.floor(total/3600),minutes=Math.floor(total%3600/60),seconds=String(total%60).padStart(2,"0");return hours?`${hours}:${String(minutes).padStart(2,"0")}:${seconds}`:`${minutes}:${seconds}`;}
function exportSizeText(bytes){const size=Number.isFinite(bytes)&&bytes>0?bytes:0;return size<100000?`${fmt(size/1000,0)} kB`:`${fmt(size/1e6,1)} MB`;}
function jsonEnvelopeStart(){return{depth:0,inString:false,escape:false,opened:false,closed:false,invalid:false};}
// Bracket and string state only (E9): a document counts as complete when its outermost { or [ has closed and nothing but white space follows.
function jsonEnvelopeScan(state,bytes){for(let i=0;i<bytes.length&&!state.invalid;i++){const byte=bytes[i];if(state.inString){if(state.escape)state.escape=false;else if(byte===92)state.escape=true;else if(byte===34)state.inString=false;continue;}const space=byte===32||byte===9||byte===10||byte===13;if(state.closed){if(!space)state.invalid=true;continue;}if(space)continue;if(byte===123||byte===91){state.opened=true;state.depth+=1;}else if(!state.opened)state.invalid=true;else if(byte===125||byte===93){state.depth-=1;if(state.depth<0)state.invalid=true;else if(state.depth===0)state.closed=true;}else if(byte===34)state.inString=true;}return state;}
function jsonEnvelopeComplete(state){return state.closed&&!state.invalid&&!state.inString&&state.depth===0;}
function exportFailure(error,reason){if(reason==="user")return{kind:"cancelled",text:""};if(reason==="route")return{kind:"route",text:""};if(reason==="stall")return{kind:"stalled",text:""};if(error&&error.message==="Session expired")return{kind:"session",text:""};if(Number.isInteger(error&&error.status))return{kind:"refused",text:localText(error.message)};return{kind:"lost",text:""};}
function exportShareOutcome(error){return!error?"shared":error.name==="AbortError"?"share_cancelled":"share_unavailable";}
// The device message is filled in after tr() because tr() escapes values for HTML and this text is shown as plain text.
function exportPhaseText(outcome,info){const values=info||{},texts={preparing:()=>tr("ui.export_flow_preparing","The device is preparing the export …"),transferring:()=>tr("ui.export_flow_transferring","The device is sending the export …"),ready:()=>tr("ui.export_flow_ready","Export received completely ({size}). Share or download the file."),shared:()=>tr("ui.export_flow_shared","File handed to the share dialog."),share_cancelled:()=>tr("ui.export_flow_share_cancelled","Sharing cancelled. The file is still ready."),share_unavailable:()=>tr("ui.export_flow_share_unavailable","Sharing is not possible here. Download the file instead."),downloaded:()=>tr("ui.export_flow_downloaded","File handed to the browser. The browser shows where and whether it was saved."),cancelled:()=>tr("ui.export_flow_cancelled","Export cancelled. No file was created."),stalled:()=>tr("ui.export_flow_stalled","No data from the device for {seconds} s. Check the connection and try again."),lost:()=>tr("ui.export_flow_lost","The connection to the device was interrupted. Try again."),refused:()=>tr("ui.export_flow_refused","Export failed: {message}"),incomplete:()=>tr("ui.export_flow_incomplete","The export ended early and is incomplete. No file was offered. Try again.")};return Object.keys(texts).includes(outcome)?texts[outcome]().replace(/\{(size|message|seconds)\}/g,(_,name)=>values[name]??""):"";}
function exportMetaText(elapsedMs,bytes,done){const values={elapsed:exportElapsedText(elapsedMs),size:exportSizeText(bytes)};return done?tr("ui.export_flow_meta_done","Took {elapsed} · {size}",values):bytes===null?tr("export.elapsed","{elapsed} elapsed",values):tr("ui.export_flow_meta","{elapsed} elapsed · {size} received",values);}
function exportBusy(phase){return phase==="preparing"||phase==="transferring";}
function exportUnhanded(phase,handed){return phase==="ready"&&!handed;}
// The question before closing the export sheet (E22, ruling Q4): kind "running" during a run (Keep exporting or Cancel export),
// kind "ready" for a finished file that was neither shared nor downloaded (Keep file or Discard file); only the second button answers true.
// The sheet history binds it like every overlay dialog, so Back and Escape close it as the first button. The answer comes once its history entry is gone.
// Focus returns to the opener after the answer, so the sheet's Close button is no longer busy; the component's own close ("ended") leaves focus alone.
function exportCloseQuestion(signal,kind="running"){const ready=kind==="ready",text=ready?{title:tr("ui.export_flow_close_ready_title","Discard the file?"),text:tr("ui.export_flow_close_ready_text","The export is complete but the file has not been shared or downloaded yet. If you close this sheet, it is discarded."),stay:tr("ui.export_flow_close_ready_keep","Keep file"),confirm:tr("ui.export_flow_close_ready_confirm","Discard file")}:{title:tr("ui.export_flow_close_title","Cancel export?"),text:tr("ui.export_flow_close_text","The export is still running. If you close this sheet, it is cancelled and no file is created."),stay:tr("ui.export_flow_close_stay","Keep exporting"),confirm:tr("ui.export_flow_close_confirm","Cancel export")};const opener=document.activeElement,dialog=h("dialog",{class:"action-sheet export-close-question","aria-labelledby":"export-close-title","data-question":kind}),stay=iconButton(text.stay,()=>dialog.close("stay"),"secondary"),cancelExport=iconButton(text.confirm,()=>dialog.close("confirm"),"danger"),onAbort=()=>dialog.close("ended");const answer=new Promise(resolve=>dialog.addEventListener("close",()=>{const value=dialog.returnValue==="confirm",restore=dialog.returnValue!=="ended";signal.removeEventListener("abort",onAbort);dialog.remove();Promise.resolve(dialog.sheetHistory).then(()=>{resolve(value);setTimeout(()=>{if(restore&&opener&&opener.isConnected&&!opener.disabled)opener.focus();},0);});},{once:true}));signal.addEventListener("abort",onAbort,{once:true});dialog.append(h("div",{class:"sheet-form"},h("div",{class:"sheet-grip","aria-hidden":"true"}),h("h2",{id:"export-close-title",text:text.title}),h("p",{class:"muted",text:text.text}),h("div",{class:"sheet-actions"},stay,cancelExport)));overlay.append(dialog);dialog.showModal();stay.focus();return{dialog,answer};}
// The GeoJSON row of the export sheet (E8-E14, E20): its lifetime is the sheet signal, which ends when the sheet closes or the
// view is left. A run reads the body itself (no overall deadline, only EXPORT_STALL_MS without data while the page is visible)
// and offers the file only after the bracket check; share and download are a second tap. Leaving the view during a run
// cancels it without asking; the result then goes to the dock only (late-action ruling #24), the confirmed close stays quiet.
// A ready file that was not shared or downloaded asks before it is discarded (ruling Q4); handed belongs to the current file.
function exportGeojsonControl(project,{signal,getFormat=()=>"geojson",onBusy=()=>{}}){
  let phase="idle",run=null,running=null,file=null,url=null,pending=null,handed=false,closeConfirmed=false,disposed=false,disposerBound=false;
  const OUTCOME_KIND={preparing:"running",transferring:"running",ready:"ok",shared:"ok",downloaded:"ok",share_cancelled:"warn",share_unavailable:"warn",cancelled:"warn",stalled:"critical",lost:"critical",refused:"critical",incomplete:"critical"};
  const stateMark=ui.stateMark("na",{signal}),caption=h("span",{class:"export-flow-caption"}),phaseText=h("p",{class:"export-flow-phase",role:"status","aria-live":"polite"},stateMark,caption),meta=h("p",{class:"export-flow-meta"}),name=h("p",{class:"export-flow-name",hidden:true}),actions=h("div",{class:"export-flow-actions"}),status=h("div",{class:"export-flow-status",hidden:true},phaseText,meta,name,actions);
  const start=ui.button("secondary",{label:tr("export.start","Export selected format"),signal,onActivate:()=>running||(running=begin().finally(()=>{running=null;}))}),node=h("div",{class:"export-flow",role:"group","data-export":getFormat(),"aria-label":tr("export.transfer","Project export"),"data-phase":"idle","data-outcome":""},start,status);
  // The start button stays busy for the whole run (its promise); a click that still arrives joins the run.
  stateMark.hidden=true;start.dataset.exportAction="start";
  const button=(name,label,handler,kind,attrs)=>{const item=ui.button(kind,{label,signal,onActivate:handler});item.dataset.exportAction=name;for(const [key,value]of Object.entries(attrs||{}))item.setAttribute(key,value);return item;};
  // Focus waits for the start button: runButtonAction frees it only after the run's promise has settled.
  const focusStart=()=>setTimeout(()=>{if(start.isConnected&&!start.disabled&&!disposed)start.focus();},0);
  const show=(outcome,values)=>{const message=outcome?exportPhaseText(outcome,values):"",kind=OUTCOME_KIND[outcome];node.dataset.outcome=outcome||"";if(caption.textContent!==message)caption.textContent=message;stateMark.hidden=!kind;if(kind){status.dataset.kind=kind;stateMark.update({state:kind==="running"?"busy":kind==="critical"?"fail":kind});}else delete status.dataset.kind;};
  const enter=(next,items)=>{phase=next;node.dataset.phase=next;status.hidden=next==="idle";if(items)replace(actions,items);if(!exportBusy(next))start.update({label:next==="idle"?tr("export.start","Export selected format"):tr("ui.export_flow_retry","Export again")});};
  const release=()=>{if(url)URL.revokeObjectURL(url);url=null;file=null;handed=false;name.hidden=true;name.textContent="";};
  const dispose=()=>{disposed=true;release();guardExportSheetClose(signal,null);if(pending)pending.dialog.close("ended");};
  // closeConfirmed is also set when "file discarded" is confirmed; harmless: it is read only by a run's route failure, and a confirmed close disposes the component.
  const askClose=()=>{const kind=exportBusy(phase)?"running":exportUnhanded(phase,handed)?"ready":null;if(!kind)return true;if(!pending){const question=exportCloseQuestion(signal,kind);pending={dialog:question.dialog,answer:question.answer.then(answer=>{pending=null;if(answer)closeConfirmed=true;return answer===true;})};}return pending.answer;};
  // The share sheet answers late: its result counts only for the file it was given, while that file is still the current one.
  const shareFile=async()=>{const shared=file;let error=null;try{await navigator.share({files:[shared],title:project.name});}catch(caught){error=caught||{};}if(disposed||file!==shared)return;const outcome=exportShareOutcome(error);if(outcome==="shared")handed=true;show(outcome,{size:exportSizeText(shared.size)});};
  const download=()=>{if(!file)return;if(!url)url=URL.createObjectURL(file);const link=h("a",{href:url,download:file.name,hidden:true});node.append(link);link.click();link.remove();handed=true;show("downloaded",{size:exportSizeText(file.size)});};
  const discard=()=>{release();enter("idle",[]);show("");meta.textContent="";start.focus();};
  const readyActions=()=>{let canShare=false;try{canShare=Boolean(navigator.share&&navigator.canShare&&navigator.canShare({files:[file]}));}catch(_){canShare=false;}return[canShare?button("share",tr("ui.export_share","Share file"),shareFile,"primary",{"data-export":node.dataset.fileFormat+"-share"}):[],button("download",tr("ui.export_download","Download file"),download,"secondary",{"data-export":node.dataset.fileFormat+"-download"}),button("discard",tr("ui.export_flow_discard","Discard file"),discard,"secondary")];};
  const end=reason=>{if(run&&!run.reason){run.reason=reason;run.controller.abort();}};
  async function begin(){
    if(run||disposed||signal.aborted)return;
    release();
    if(!disposerBound){disposerBound=true;signal.addEventListener("abort",dispose,{once:true});}
    const spec=projectExportFormats(project).find(item=>item.format===getFormat());if(!spec)throw new TypeError(tr("export.invalid_format","Choose a valid export format."));
    const filename=`${project.name}.${spec.extension}`,controller=new AbortController(),current=run={controller,reason:null},startedAt=performance.now(),chunks=[],validator=exportValidator(spec.format);
    let received=0,lastData=startedAt,reader=null,outcome=null,failure=null,streamed=false;
    const checkAbort=()=>{if(controller.signal.aborted)throw new DOMException("Aborted","AbortError");},receive=bytes=>{checkAbort();chunks.push(bytes);received+=bytes.byteLength;validator.scan(bytes);lastData=performance.now();};
    const forward=()=>end("route"),onVisibility=()=>{if(document.visibilityState==="visible")lastData=performance.now();};
    const timer=setInterval(()=>{meta.textContent=exportMetaText(performance.now()-startedAt,streamed?received:null,false);if((phase==="preparing"||streamed)&&document.visibilityState==="visible"&&performance.now()-lastData>=EXPORT_STALL_MS)end("stall");},EXPORT_TICK_MS);
    signal.addEventListener("abort",forward,{once:true});document.addEventListener("visibilitychange",onVisibility);
    onBusy(true);enter("preparing",[button("cancel",tr("ui.export_flow_cancel","Cancel export"),()=>end("user"),"secondary")]);show("preparing");meta.textContent=exportMetaText(0,null,false);
    try{
      const response=await api.request(spec.href,{signal:controller.signal,timeout:null,keepBodySignal:true});checkAbort();
      const length=exportResponseLength(response,spec);
      if(length===false){outcome="incomplete";controller.abort();throw new TypeError();}
      streamed=typeof response.body?.getReader==="function";lastData=performance.now();enter("transferring");show("transferring");
      if(streamed){reader=response.body.getReader();for(;;){const {done,value}=await reader.read();checkAbort();if(done)break;receive(value);}reader.releaseLock();reader=null;}
      else{
        // Some opaque body implementations ignore abort. Settle this run on Cancel, detach its listener,
        // and release the settlement callbacks; observe late fulfillment/rejection without scanning or painting it.
        const bytes=await new Promise((resolve,reject)=>{
          let settle=(ok,value)=>{controller.signal.removeEventListener("abort",abort);settle=null;if(ok)resolve(value);else reject(value);};
          const abort=()=>{if(settle)settle(false,new DOMException("Aborted","AbortError"));};
          controller.signal.addEventListener("abort",abort,{once:true});
          const body=Promise.resolve().then(()=>{checkAbort();return typeof response.arrayBuffer==="function"?response.arrayBuffer():typeof response.blob==="function"?response.blob().then(blob=>blob.arrayBuffer()):Promise.reject(new TypeError());});
          body.then(value=>{if(settle)settle(true,value);},error=>{if(settle)settle(false,error);});
          if(controller.signal.aborted)abort();
        });
        receive(new Uint8Array(bytes));
      }
      checkAbort();
      if((length===null||length===received)&&validator.complete()){file=new File(chunks,filename,{type:spec.type});node.dataset.fileFormat=spec.format;name.textContent=filename;name.hidden=false;outcome="ready";}else outcome="incomplete";
    }catch(error){
      if(reader)try{await reader.cancel();}catch(_){}
      if(reader)try{reader.releaseLock();}catch(_){}
      reader=null;failure=exportFailure(error,current.reason);
    }finally{
      // Transfer end: the run's own controller (the API binding) is dropped, the forwarding from the sheet signal, the tick and
      // the visibility listener go. A finished transfer is not aborted.
      chunks.length=0;clearInterval(timer);document.removeEventListener("visibilitychange",onVisibility);signal.removeEventListener("abort",forward);run=null;onBusy(false);
    }
    if(pending)pending.dialog.close("ended");
    // The sheet is gone: nothing is rendered any more.
    if(disposed||signal.aborted||failure&&failure.kind==="route"){release();phase="cancelled";if(!closeConfirmed&&failure?.kind==="route")showWarning(exportPhaseText("cancelled"),"export");return;}
    meta.textContent=exportMetaText(performance.now()-startedAt,received,true);
    if(outcome==="ready"){const items=readyActions().flat();enter("ready",items);show("ready",{size:exportSizeText(file.size)});items[0].focus();return;}
    const kind=outcome||failure.kind;enter(kind==="cancelled"?"cancelled":"failed",[]);show(kind,{size:exportSizeText(received),message:failure&&failure.text,seconds:Math.round(EXPORT_STALL_MS/1000)});focusStart();
  }
  guardExportSheetClose(signal,askClose);
  node.setFormat=()=>{if(!run)node.dataset.export=getFormat();};
  return node;
}
// One native sheet is shared by the library menu and detail-page export entry.
const EXPORT_SHEET_GUARDS=new WeakMap();
let projectSheetOwner=null;
function exportSheetOpen(){return Boolean(overlay.querySelector("dialog.export-sheet[open]"));}
function guardExportSheetClose(sheetSignal,guard){if(guard===null)EXPORT_SHEET_GUARDS.delete(sheetSignal);else EXPORT_SHEET_GUARDS.set(sheetSignal,guard);}
async function openProjectSheet(project,tracking,section,signal,opener=document.activeElement){
  const from=location.hash;
  if(signal.aborted||leavingDocument)return;
  // A closed native dialog still owns its history step until result settles. Every waiter
  // rechecks ownership after each await: another launch may have acquired the sheet meanwhile.
  while(projectSheetOwner){
    const existing=projectSheetOwner;
    if(existing.signal===signal&&existing.id===project.id){if(existing.dialog.open)existing.select(section);return existing.result;}
    if(existing.dialog.open){
      const allowed=await requestSheetClose(existing.dialog);
      if(signal.aborted||leavingDocument||location.hash!==from||!allowed)return;
      if(projectSheetOwner!==existing)continue;
    }
    await existing.result;if(signal.aborted||leavingDocument||location.hash!==from)return;
  }
  const sheetController=new AbortController(),sheetSignal=sheetController.signal,formats=projectExportFormats(project),locked=projectActionLock(project,tracking||{}),known=Number.isFinite(project.feature_count)&&project.feature_count>=0;
  let busy=false,format="geojson",chosen=null,dialog,owner;
  const description=h("p",{class:"muted"}),busyText=tr("export.busy","An export is running. Cancel it before changing format or project actions."),recordingText=tr("ui.project_menu_locked","Archive and delete are available once the active line is finished.");
  const mutations=[
    {key:"rename",label:localText("Rename"),run:()=>renameProject(project)},
    {key:"archive",label:localText("Archive"),run:()=>archiveProject(project),blocked:locked,subtitle:known?tr("export.capacity","Frees {count} recorded points",{count:capacityNumber(project.feature_count)}):tr("export.capacity_unknown","Recorded point count is unavailable")},
    {key:"delete",label:tr("ui.project_delete","Delete project"),run:()=>deleteProject(project),blocked:locked}
  ].map(item=>{const button=ui.button(item.key==="delete"?"danger":"secondary",{label:item.label,subtitle:item.subtitle,signal:sheetSignal,disabled:item.blocked,reason:item.blocked?recordingText:null,onActivate:async()=>{if(busy||signal.aborted||item.blocked)return;const allowed=await dialog.closeGuard();if(allowed===true&&dialog.open&&!signal.aborted&&!sheetSignal.aborted){chosen=item.run;dialog.close("action");}}});button.dataset.projectAction=item.key;return{...item,button};});
  // One sheet for both entries (plan #116 E2): the row's "…" ("project") puts the focus on the first free action of More.
  const select=value=>{if(value==="project"&&!busy)(mutations.find(item=>!item.button.disabled)||mutations[0]).button.focus();};
  const formatOptions=()=>formats.map(item=>({value:item.format,label:item.label,disabled:busy,reason:busy?tr("export.running","Export running"):null})),selector=ui.segmented({label:tr("export.format","File format"),value:format,options:formatOptions(),signal:sheetSignal,onChange:value=>{format=value;description.textContent=formats.find(item=>item.format===value).description;control.setFormat();}});
  selector.querySelectorAll("button").forEach((button,index)=>{button.dataset.exportFormat=formats[index].format;});
  const control=exportGeojsonControl(project,{signal:sheetSignal,getFormat:()=>format,onBusy:value=>{
    busy=value;if(signal.aborted||sheetSignal.aborted)return;
    selector.update({options:formatOptions()});
    mutations.forEach(item=>item.button.update({disabled:busy||item.blocked,reason:busy?busyText:item.blocked?recordingText:null}));
  }});
  description.textContent=formats[0].description;
  const fact=(label,value)=>h("div",{class:"export-fact"},h("dt",{textRaw:label}),h("dd",{class:"num",textRaw:value})),frames=frameTallyText(project.frames);
  const scope=quantity(project.line_count,"line","lines")+" · "+quantity(project.point_count,"object point","object points")+" · "+(known?trText("export.points","{count} points",{count:capacityNumber(project.feature_count)}):"—");
  const exportPanel=h("section",{class:"project-export-panel","data-project-panel":"export"},selector,description,h("dl",{class:"export-facts"},fact(tr("export.scope","Scope"),scope),frames?fact(tr("export.frame","Reference frame"),frames):[]),h("p",{class:"muted",text:tr("export.duration","Large exports can take several minutes. Keep this page and the device available.")}),control,h("p",{class:"muted export-share-hint",text:tr("ui.export_share_hint","Share hands the file to another app; Download saves it through the browser.")}));
  const projectPanel=h("section",{class:"project-actions-panel","data-project-panel":"project"},ui.sectionLabel(tr("export.more","More")),h("div",{class:"project-menu-actions"},mutations[0].button,mutations[1].button),h("section",{class:"project-menu-danger"},mutations[2].button));
  dialog=ui.sheet({title:trText("export.title","Export · {name}",{name:project.name}),submit:null,signal:sheetSignal,className:"project-sheet export-sheet project-menu-sheet",content:[exportPanel,projectPanel],onCreate:(node,refs)=>{
    node.closeGuard=()=>{const guard=EXPORT_SHEET_GUARDS.get(sheetSignal);return guard?guard():true;};
    // The Kit's standard Cancel closes directly; export uses its existing asynchronous close question.
    refs.cancel.addEventListener("click",event=>{event.preventDefault();event.stopImmediatePropagation();requestSheetClose(node);},true);
    node.addEventListener("cancel",event=>{event.preventDefault();requestSheetClose(node);});
    node.addEventListener("close",()=>{signal.removeEventListener("abort",abort);sheetController.abort();},{once:true});
  }});
  const abort=()=>{if(dialog.open)dialog.close("cancel");};signal.addEventListener("abort",abort,{once:true});
  select(section);
  const result=dialog.result.then(()=>{if(chosen&&!signal.aborted&&!leavingDocument&&location.hash===from)return chosen();}).finally(()=>{if(projectSheetOwner===owner)projectSheetOwner=null;if(!signal.aborted&&!leavingDocument&&location.hash===from&&opener?.isConnected&&!opener.disabled&&document.activeElement!==opener)opener.focus();});
  owner=projectSheetOwner={dialog,signal,id:project.id,select,result};return result;
}
function openProjectExport(project,signal,opener=document.activeElement){return openProjectSheet(project,store.state.tracking,"export",signal,opener);}
