// SPDX-License-Identifier: AGPL-3.0-only
// A public WMS in EPSG:4326 shares mapSvg's exact linear-latitude projector.
// Raster siblings never alter map-world's fill-box or its transform origin.
const IMAGERY_STORAGE="rtk-imagery-devices",IMAGERY_DEVICES=8,IMAGERY_SIZE=1024,IMAGERY_WAIT=8000,IMAGERY_DEBOUNCE=250;
const DEFAULT_IMAGERY={url:"https://tiles.maps.eox.at/map",layer:"s2cloudless",name:"EOX Sentinel-2 cloudless 2016 · 10 m",credit:"EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)",site:"https://eox.at",license:"https://creativecommons.org/licenses/by/4.0/"};
function imageryPublicUrl(value){try{const url=new URL(value);if(url.protocol!=="https:"||url.username||url.password||url.hash||url.hostname===location.hostname||url.hostname==="localhost"||url.hostname.endsWith(".local"))return null;for(const key of url.searchParams.keys())if(/key|token|auth|secret|password|signature|^sig$/i.test(key))return null;return url;}catch(_){return null;}}
function imageryConfigProblem(config){if(!config||typeof config!=="object"||typeof config.url!=="string"||config.url.length>1024||!imageryPublicUrl(config.url))return tr("ui.imagery_url_error","Use a public HTTPS service URL without passwords, keys or tokens.");if(typeof config.layer!=="string"||!(/^[a-zA-Z0-9_.:-]{1,128}$/).test(config.layer))return tr("ui.imagery_layer_error","Enter one image layer name supplied by the service.");for(const [key,limit]of[["name",120],["credit",500],["site",512],["license",512]])if(typeof config[key]!=="string"||!config[key].trim()||config[key].length>limit)return tr("ui.imagery_credit_error","Enter a source name, attribution, source website and licence link.");if(!imageryPublicUrl(config.site)||!imageryPublicUrl(config.license))return tr("ui.imagery_credit_error","Enter a source name, attribution, source website and licence link.");return null;}
function imageryConfigCopy(config){return Object.fromEntries(Object.keys(DEFAULT_IMAGERY).map(key=>[key,config[key]]));}
function imageryPreferences(){try{const rows=JSON.parse(localStorage.getItem(IMAGERY_STORAGE)||"[]");return Array.isArray(rows)?rows.filter(row=>row&&typeof row.id==="string"&&row.id.length>0&&row.id.length<=128&&typeof row.enabled==="boolean"&&!imageryConfigProblem(row.config)).slice(0,IMAGERY_DEVICES).map(row=>({id:row.id,enabled:row.enabled,config:imageryConfigCopy(row.config)})):[];}catch(_){return[];}}
function saveImageryPreference(id,config,enabled){if(typeof id!=="string"||!id||id.length>128||imageryConfigProblem(config))return;const rows=imageryPreferences().filter(row=>row.id!==id);rows.unshift({id,enabled:Boolean(enabled),config:imageryConfigCopy(config)});try{localStorage.setItem(IMAGERY_STORAGE,JSON.stringify(rows.slice(0,IMAGERY_DEVICES)));}catch(_){}}
// At most two dateline pieces; outside finite geographic bounds no image is requested.
function imageryPieces(box,width,height){if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)||box[2]<=box[0]||box[2]-box[0]>360||box[3]<=box[1])return[];const south=Math.max(-90,box[1]),north=Math.min(90,box[3]);if(north<=south)return[];const parts=[];let left=box[0];for(let i=0;i<2&&left<box[2]-1e-10;i++){const world=Math.floor((left+180)/360),right=Math.min(box[2],180+world*360);if(right<=left)return[];parts.push({box:[left,south,right,north],request:[left-world*360,south,right-world*360,north],width:Math.max(1,Math.min(IMAGERY_SIZE,Math.ceil(width*(right-left)/(box[2]-box[0])))),height:Math.max(1,Math.min(IMAGERY_SIZE,Math.ceil(height)))});left=right;}return parts;}
function imageryWmsUrl(config,piece){const url=new URL(config.url);for(const key of [...url.searchParams.keys()])if(["service","version","request","layers","styles","srs","crs","bbox","width","height","format"].includes(key.toLowerCase()))url.searchParams.delete(key);for(const [key,value]of Object.entries({SERVICE:"WMS",VERSION:"1.1.1",REQUEST:"GetMap",LAYERS:config.layer,STYLES:"",SRS:"EPSG:4326",BBOX:piece.request.map(value=>value.toFixed(10)).join(","),WIDTH:piece.width,HEIGHT:piece.height,FORMAT:"image/jpeg"}))url.searchParams.set(key,value);return url.href;}
function imageryContains(outer,inner){return outer&&inner&&inner[0]>=outer[0]&&inner[1]>=outer[1]&&inner[2]<=outer[2]&&inner[3]<=outer[3];}
function imageryViewport(svg){if(!svg||!svg.isConnected||!svg.unproject||!svg.mapWorld)return null;const rect=svg.getBoundingClientRect(),screen=svg.mapWorld.getScreenCTM();if(!rect.width||!rect.height||!screen)return null;const inverse=screen.inverse(),corners=[[rect.left,rect.top],[rect.right,rect.bottom]].map(c=>{const point=new DOMPoint(c[0],c[1]).matrixTransform(inverse);return svg.unproject([point.x,point.y]).map(value=>value/1e8);}),box=[Math.min(corners[0][0],corners[1][0]),Math.min(corners[0][1],corners[1][1]),Math.max(corners[0][0],corners[1][0]),Math.max(corners[0][1],corners[1][1])];return{box,width:Math.min(IMAGERY_SIZE,Math.ceil(rect.width)),height:Math.min(IMAGERY_SIZE,Math.ceil(rect.height))};}
function imageryOutline(svg,enabled){svg.classList.toggle("imagery-on",enabled);if(!enabled){svg.querySelectorAll(".imagery-outline").forEach(node=>node.remove());return;}svg.querySelectorAll(".map-stroke,.stakeout-shape,.project-target-corners,.map-scale,.stakeout-aim,.stakeout-track").forEach(node=>{if(node.previousElementSibling?.classList.contains("imagery-outline"))return;const outline=node.cloneNode(false);outline.setAttribute("class","imagery-outline");outline.style.strokeWidth=(parseFloat(getComputedStyle(node).strokeWidth)||2)+6+"px";node.before(outline);});}
function imageryExternalLink(label,url){return h("a",{href:url,target:"_blank",rel:"noopener noreferrer",referrerPolicy:"no-referrer",textRaw:label});}
function imageryCredit(config){const fragments=String(config.credit).split(/(https:\/\/[^\s]+)/g);return[h("b",{textRaw:config.name}),text(" · "),...fragments.map(value=>value.startsWith("https://")&&imageryPublicUrl(value)?imageryExternalLink(value,value):raw(value)),text(" · "),imageryExternalLink(tr("ui.imagery_source","Source"),config.site),text(" · "),imageryExternalLink(tr("ui.imagery_licence","Licence"),config.license)];}

function createMapImagery(signal,changed){
  const state={enabled:false,phase:"off",deviceEpoch:0,config:{...DEFAULT_IMAGERY}},credit=h("div",{class:"imagery-attribution",hidden:true}),group=document.createElementNS("http://www.w3.org/2000/svg","g");
  group.setAttribute("class","imagery-raster");group.setAttribute("aria-hidden","true");
  let svg=null,deviceId=null,intent=null,identityEpoch=0,bootId=projectTargetBootKnown?store.state.live?.system?.boot_id??null:null,disposed=false,timer=null,version=0,loaded=[],pending=[],loadedBox=null,loadedResolution=Infinity,pendingBox=null,failed=false,lastRequest=0;
  const emit=()=>{credit.hidden=!state.enabled;replace(credit,...imageryCredit(state.config));if(!signal.aborted&&!disposed)changed();};
  const phase=value=>{if(state.phase!==value){state.phase=value;emit();}};
  const discard=entry=>{clearTimeout(entry.timer);entry.img.onload=entry.img.onerror=null;entry.img.removeAttribute("src");entry.node.remove();};
  function cancelPending(){version++;pending.forEach(discard);pending=[];pendingBox=null;}
  function clear(){clearTimeout(timer);timer=null;cancelPending();loaded.forEach(discard);loaded=[];loadedBox=null;group.remove();if(svg)imageryOutline(svg,false);}
  function sync(){
    if(!svg?.mapWorld||!svg.isConnected||!state.enabled)return;
    if(group.parentNode!==svg)svg.insertBefore(group,svg.firstChild);
    const root=svg.getScreenCTM(),world=svg.mapWorld.getScreenCTM();if(!root||!world)return;
    const matrix=root.inverse().multiply(world);group.setAttribute("transform",`matrix(${matrix.a} ${matrix.b} ${matrix.c} ${matrix.d} ${matrix.e} ${matrix.f})`);
    for(const entry of loaded.concat(pending)){const box=entry.piece.box,nw=svg.project([box[0]*1e8,box[3]*1e8]),se=svg.project([box[2]*1e8,box[1]*1e8]);entry.node.setAttribute("x",nw[0]);entry.node.setAttribute("y",nw[1]);entry.node.setAttribute("width",se[0]-nw[0]);entry.node.setAttribute("height",se[1]-nw[1]);}
    imageryOutline(svg,true);
  }
  function unavailable(){cancelPending();failed=true;phase("error");}
  function request(){
    timer=null;if(disposed||signal.aborted||!state.enabled||!deviceId||failed)return;
    const view=imageryViewport(svg);if(!view){cancelPending();phase("unplaced");return;}
    const resolution=Math.max((view.box[2]-view.box[0])/view.width,(view.box[3]-view.box[1])/view.height);
    if(loaded.length&&imageryContains(loadedBox,view.box)&&resolution>=loadedResolution/1.8){phase("ready");return;}
    if(pending.length&&imageryContains(pendingBox,view.box))return;
    const dx=(view.box[2]-view.box[0])*.125,dy=(view.box[3]-view.box[1])*.125,box=[view.box[0]-dx,view.box[1]-dy,view.box[2]+dx,view.box[3]+dy],pieces=imageryPieces(box,view.width*1.25,view.height*1.25);
    if(!pieces.length){clear();phase("unplaced");return;}
    const wait=500-(performance.now()-lastRequest);if(wait>0){timer=setTimeout(request,wait);return;}
    cancelPending();lastRequest=performance.now();const own=version;pendingBox=box;phase("loading");
    for(const piece of pieces){
      const node=document.createElementNS("http://www.w3.org/2000/svg","foreignObject"),img=h("img",{alt:"",crossOrigin:"anonymous",referrerPolicy:"no-referrer",decoding:"async",draggable:false});
      node.setAttribute("class","imagery-piece");node.setAttribute("data-imagery-bbox",piece.box.join(","));node.style.visibility="hidden";node.append(img);group.append(node);
      const entry={node,img,piece,ready:false,timer:null};pending.push(entry);
      img.onload=()=>{if(disposed||own!==version||!state.enabled)return;clearTimeout(entry.timer);entry.ready=true;if(pending.every(item=>item.ready)){loaded.forEach(discard);loaded=pending;pending=[];loadedBox=pendingBox;pendingBox=null;loadedResolution=resolution;loaded.forEach(item=>{item.node.style.visibility="visible";item.img.onload=item.img.onerror=null;});sync();phase("ready");update();}};
      img.onerror=()=>{if(own===version&&!disposed)unavailable();};entry.timer=setTimeout(()=>{if(own===version&&!disposed)unavailable();},IMAGERY_WAIT);
    }
    sync();pending.forEach(entry=>{entry.img.src=imageryWmsUrl(state.config,entry.piece);});
  }
  function update(){if(disposed||signal.aborted||!state.enabled)return;sync();if(timer===null)timer=setTimeout(request,IMAGERY_DEBOUNCE);}
  const resizeObserver=new ResizeObserver(update);
  async function identify(){const epoch=identityEpoch,id=await loadProjectTargetIdentity(signal,bootId);if(disposed||signal.aborted||epoch!==identityEpoch)return null;deviceId=id;return id;}
  const manager={state,credit,
    attach(next){if(svg!==next){resizeObserver.disconnect();if(svg)imageryOutline(svg,false);svg=next?.mapWorld?next:null;if(svg)resizeObserver.observe(svg);if(svg&&state.enabled)svg.insertBefore(group,svg.firstChild);else{clear();if(state.enabled)phase("unplaced");}}update();},
    update,
    start(){if(!imageryPreferences().length)return;identify().then(id=>{if(!id||intent!==null||disposed||signal.aborted)return;const saved=imageryPreferences().find(row=>row.id===id);if(!saved)return;state.config={...saved.config};state.enabled=saved.enabled;failed=false;emit();update();},()=>{});},
    toggle(){intent=!state.enabled;state.enabled=intent;failed=false;if(!state.enabled){clear();phase("off");emit();if(deviceId)saveImageryPreference(deviceId,state.config,false);return;}phase("loading");emit();identify().then(id=>{if(!id||disposed||signal.aborted)return;saveImageryPreference(id,state.config,state.enabled);if(state.enabled)update();},()=>{if(state.enabled)unavailable();});},
    configure(config){const error=imageryConfigProblem(config);if(error)return error;clear();state.config={...config};state.enabled=false;state.phase="off";intent=false;failed=false;emit();identify().then(id=>{if(id&&!disposed)saveImageryPreference(id,state.config,false);},()=>{});return null;},
    retry(){failed=false;cancelPending();if(state.enabled)update();},
    checkBoot(next){if(!next||next===bootId)return;if(bootId===null){bootId=next;projectTargetBootKnown=true;if(projectTargetIdentity&&projectTargetIdentity.bootId===null)projectTargetIdentity.bootId=next;return;}bootId=next;manager.resetDevice();},
    resetDevice(force=false){if(force){bootId=null;resetProjectTargetConnection();}identityEpoch++;clear();deviceId=null;intent=null;state.enabled=false;state.phase="off";state.config={...DEFAULT_IMAGERY};state.deviceEpoch++;failed=false;if(projectTargetIdentity?.bootId!==bootId)projectTargetIdentity=null;emit();manager.start();},
    dispose(){disposed=true;identityEpoch++;resizeObserver.disconnect();clear();state.enabled=false;credit.hidden=true;}
  };
  signal.addEventListener("abort",()=>manager.dispose(),{once:true});return manager;
}
function mapImageryControls(manager){
  const toggle=h("button",{type:"button",class:"btn secondary","data-imagery-toggle":"","aria-pressed":"false",text:tr("ui.imagery_toggle","Satellite background")}),status=h("p",{class:"muted imagery-status",role:"status"}),retry=h("button",{type:"button",class:"btn secondary",text:tr("ui.imagery_retry","Retry background"),hidden:true}),error=h("p",{class:"notice",role:"alert",hidden:true}),fields={};let dirty=false,deviceEpoch=manager.state.deviceEpoch;
  const labels={url:tr("ui.imagery_url","Imagery service URL"),layer:tr("ui.imagery_layer","Image layer name"),name:tr("ui.imagery_name","Source name and date"),credit:tr("ui.imagery_credit","Attribution"),site:tr("ui.imagery_website","Source website"),license:tr("ui.imagery_licence_link","Licence link")};
  const form=h("form",{class:"imagery-form"},h("p",{class:"muted",text:tr("ui.imagery_service_help","Use an open WMS service supporting latitude/longitude (EPSG:4326, version 1.1.1). No API keys or passwords.")}),...Object.entries(labels).map(([key,label])=>{const input=h("textarea",{name:key,rows:key==="credit"?3:2,value:manager.state.config[key],required:true,maxLength:key==="url"?1024:key==="layer"?128:key==="name"?120:512});fields[key]=input;return h("label",{class:"field"},h("span",{text:label}),input);}),error,h("button",{type:"submit",class:"btn secondary",text:tr("ui.imagery_save","Save source (background stays off)")}));
  form.addEventListener("input",()=>{dirty=true;});
  form.addEventListener("submit",event=>{event.preventDefault();const config=Object.fromEntries(Object.entries(fields).map(([key,input])=>[key,input.value.trim()])),problem=manager.configure(config);if(!problem)dirty=false;error.hidden=!problem;error.classList.toggle("critical",Boolean(problem));error.textContent=problem||"";});
  toggle.addEventListener("click",()=>manager.toggle());retry.addEventListener("click",()=>manager.retry());
  const section=h("section",{class:"imagery-controls"},h("p",{class:"muted",text:tr("ui.imagery_privacy","When enabled, the imagery provider receives the viewed area. Your phone needs Internet. Images are context, not a survey reference.")}),toggle,status,retry,h("details",{class:"imagery-config"},h("summary",{text:tr("ui.imagery_configure","Configure imagery source")}),form));
  section.update=()=>{const state=manager.state;if(deviceEpoch!==state.deviceEpoch){deviceEpoch=state.deviceEpoch;dirty=false;error.hidden=true;error.classList.remove("critical");}toggle.setAttribute("aria-pressed",String(state.enabled));retry.hidden=!state.enabled||state.phase!=="error";status.textContent=state.phase==="off"?tr("ui.imagery_off","Background off. No imagery is requested."):state.phase==="loading"?tr("ui.imagery_loading","Loading background; the map is ready to use."):state.phase==="error"?tr("ui.imagery_failed","Background unavailable. The map still works. Check the phone's Internet connection, then retry."):state.phase==="unplaced"?tr("ui.imagery_unplaced","Background waits for a visible map within geographic bounds."):trText("ui.imagery_ready","External imagery: {source}",{source:state.config.name});status.classList.toggle("warn",state.phase==="error");if(!dirty)Object.entries(fields).forEach(([key,input])=>{input.value=state.config[key];});};section.update();return section;
}
