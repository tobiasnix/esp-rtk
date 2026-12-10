// SPDX-License-Identifier: AGPL-3.0-only
// A tab-local view of recorded coordinates received with the existing live data.
// It neither requests project geometry nor treats the rover's moving fix as a measurement.
const SESSION_MAP_LIMIT=128,SESSION_CONTEXT_LIMIT=8;
function sessionSurveyBuffer(){
  let scope=null,boot=null,epoch=null,revision=null,entries=[],lastFix=null,lastLive=null,activeLine=null,pointCount=null,lineCount=null,retired=[];
  const valid=c=>Array.isArray(c)&&c.length===3&&c.every(Number.isSafeInteger)&&Math.abs(c[0])<=180e8&&Math.abs(c[1])<=90e8;
  return {
    observe(live){
      if(!live||live===lastLive)return;
      lastLive=live;
      const project=live.active_project,candidate=live.undo_candidate,line=live.active_line;
      const epochNow=candidate?.inventory_epoch||epoch,bootNow=live.system?.boot_id||null;
      const context=JSON.stringify([bootNow,epochNow]);
      if(retired.includes(context))return;
      // A late packet must not switch back to its old project. A restored
      // inventory or a reboot may legitimately restart revision numbering.
      if(scope!==null&&boot===bootNow&&epoch===epochNow&&Number.isSafeInteger(revision)&&Number.isSafeInteger(live.revision)&&live.revision<revision)return;
      if(scope!==null&&(boot!==bootNow||epoch!==epochNow)){
        retired.push(JSON.stringify([boot,epoch]));
        if(retired.length>SESSION_CONTEXT_LIMIT)retired.shift();
      }
      const next=JSON.stringify([bootNow,project?.id||null,epochNow]);
      if(scope!==next){scope=next;entries=[];lastFix=null;revision=null;pointCount=null;lineCount=null;}
      boot=bootNow;epoch=epochNow;activeLine=line?.id||null;
      const fix=fixLonLat(live.current_fix);
      if(fix&&fix.every(Number.isFinite)&&Math.abs(fix[0])<=180&&Math.abs(fix[1])<=90)lastFix=Object.assign({},live.current_fix);
      if(!project){entries=[];return;}
      const known=candidate&&Number.isSafeInteger(candidate.record_order);
      // Finished vertices are history, not undo candidates: finishing a line
      // can reveal an older asset without deleting any of those vertices.
      if(known)entries=entries.filter(e=>e.order<=candidate.record_order||e.kind==="vertex"&&e.line!==line?.id);
      else if(!candidate&&!project.line_count&&!project.point_count)entries=[];
      // Aggregate decreases cannot identify a deleted older feature. Drop
      // potentially affected history without requesting a project refresh.
      if(pointCount!==null&&project.point_count<pointCount)entries=entries.filter(e=>e.kind!=="asset"||e.order===candidate?.record_order);
      if(lineCount!==null&&project.line_count<lineCount)entries=entries.filter(e=>e.kind!=="vertex"||e.line===line?.id);
      pointCount=project.point_count;lineCount=project.line_count;
      revision=live.revision;
      if(line)entries=entries.filter(e=>e.kind!=="vertex"||e.line!==line.id||e.index<=line.vertex_count);
      if(known&&valid(candidate.coordinate)&&!entries.some(e=>e.order===candidate.record_order)){
        entries.push({order:candidate.record_order,kind:candidate.kind,line:candidate.line_id,index:candidate.index,
          coordinate:candidate.coordinate.slice(),label:String(candidate.label||"").slice(0,160)});
        if(entries.length>SESSION_MAP_LIMIT)entries=entries.slice(-SESSION_MAP_LIMIT);
      }
    },
    view(){return {entries:entries.slice(),fix:lastFix,activeLine};},
    resetConnection(){
      scope=boot=epoch=revision=lastFix=activeLine=pointCount=lineCount=null;entries=[];retired=[];
      // Keep lastLive: route patches must not seed the newly connected receiver
      // from the same old store snapshot before fresh device data arrives.
    }
  };
}
const sessionSurvey=sessionSurveyBuffer();
store.subscribe(state=>sessionSurvey.observe(state.live));
// The field map column (#112 A5): always open, live data only; it never reads project geometry (#92).
function sessionMapCard(){
  return h("section",{class:"tool-card session-map","data-field-map":"session"},
    h("h2",{},h("span",{text:tr("field.map","Location")}),h("small",{class:"session-map-count"})),
    h("p",{class:"session-map-state"}),h("div",{class:"session-map-canvas"}),
    h("div",{class:"session-map-tools"}));
}
function renderSessionMap(live,now){
  const card=statusRefs&&statusRefs.sessionMap;if(!card||!live)return;
  const data=sessionSurvey.view(),count=card.querySelector(".session-map-count"),state=card.querySelector(".session-map-state"),age=liveView(livePollIntervalMs(MEASURE_ROUTE),now),stale=age.link!=="live"||!live.current_fix||fixIsStale(live.current_fix);
  const countText=quantity(data.entries.length,"point","points");if(count.textContent!==countText)count.textContent=countText;
  if(card.dataset.stale!==String(stale))card.dataset.stale=String(stale);
  const stateText=stale?tr("ui.session_map_stale","Position outdated – waiting for fresh device data"):tr("ui.session_map_current","Current receiver position");if(state.textContent!==stateText)state.textContent=stateText;
  const signature=JSON.stringify([data.entries,data.fix&&fixLonLat(data.fix),stale,data.activeLine]);
  if(card.dataset.signature===signature)return;
  card.dataset.signature=signature;
  const active=data.activeLine,vertices=data.entries.filter(e=>e.kind==="vertex"&&e.line===active),lines=[];
  let previous=null,part=null;
  vertices.forEach(e=>{if(previous&&e.index===previous.index+1){if(!part){part={id:"session-"+previous.order,name:tr("ui.session_map_line","Current line"),coordinates:[previous.coordinate],vertex_count:0};lines.push(part);}part.coordinates.push(e.coordinate);part.vertex_count=part.coordinates.length;}else part=null;previous=e;});
  const points=data.entries.filter(e=>e.kind!=="vertex").map(e=>({id:"session-"+e.order,name:e.label,type:"other",coordinate:e.coordinate})),extent=data.entries.map(e=>e.coordinate.slice(0,2));
  const here=fixLonLat(data.fix);if(here)extent.push(here.map(v=>Math.round(v*1e8)));
  const svg=mapSvg({lines,points},data.fix,{extent,layers:(world,project)=>{
    data.entries.filter(e=>e.kind==="vertex").forEach(e=>{const pos=project(e.coordinate),dot=document.createElementNS("http://www.w3.org/2000/svg","circle");dot.setAttribute("cx",pos[0]);dot.setAttribute("cy",pos[1]);dot.setAttribute("r",5);dot.setAttribute("class","session-map-vertex");world.append(dot);});
  }}),canvas=card.querySelector(".session-map-canvas"),tools=card.querySelector(".session-map-tools");
  replace(canvas,svg);replace(tools);
  if(!svg.mapWorld){replace(canvas,h("p",{class:"muted",text:tr("ui.session_map_empty","Waiting for a position or a recorded point") }));return;}
  svg.setAttribute("aria-label",tr("ui.session_map_accessible","Session map with received recorded points and receiver position"));
  svg.querySelectorAll('[role="button"]').forEach(node=>{node.removeAttribute("role");node.removeAttribute("tabindex");});
  svg.setStale(stale);
  const view=card.mapView||(card.mapView={zoom:1,panX:0,panY:0}),apply=()=>{svg.mapWorld.style.transform=`translate(${view.panX}px,${view.panY}px) scale(${view.zoom})`;svg.scaleText.textContent=fmt(svg.scaleMetres/view.zoom,view.zoom===1?0:1)+" m";};
  bindMapGestures(svg,view,apply);
  tools.append(iconButton(tr("ui.session_map_fit","Fit overview"),()=>{view.zoom=1;view.panX=view.panY=0;apply();},"secondary"));apply();
}

function mountSessionMap(host,signal){
  const card=sessionMapCard();statusRefs.sessionMap=card;host.append(card);
  const refresh=live=>renderSessionMap(live),tick=()=>renderSessionMap(store.state.live);
  bindLive(signal,refresh);liveDialogChecks.add(tick);
  signal.addEventListener("abort",()=>liveDialogChecks.delete(tick),{once:true});
  if(store.state.live)renderSessionMap(store.state.live);
}
