// SPDX-License-Identifier: AGPL-3.0-only
// Storage owner (plan #116 unit E0): the probe harness of the plan (reports/plan-116/r5/probes/harness.js) on the
// repository tree, with the plan's named E0 sequences as scenarios. Three parts, synthetic data only, no network, no device:
//   Device  a model of the firmware behaviour the owner depends on (web.py _handle_tracking_attempt and
//           _dispatch_tracking_request, tracking/guards.py, tracking/reactivation.py progress);
//   Doc     one browser document: a vm context that runs the REAL declarations of src/40, 45, 60, 70, 78, 82 and 95 on the
//           REAL transport src/15-store-api.js (W0), with a virtual clock, a fetch that hands every request to the net
//           (in transit -> at the device -> answered / lost), page instances, dialogs, a file input and the store;
//   checks  the invariants of the plan (section "Invarianten"), evaluated from what the harness delivered itself - never
//           from the owner's own bookkeeping. Every request, dialog and notice is attributed to the user step (flow) that
//           caused it through AsyncLocalStorage.
// The device page's restart runs the PRODUCTION requestRestart (src/82-restart-panel.js) with plan #119 unit VK's
// "not sent" branch patched in unless World({vk:false}) or the tree has it already; World({vk:false}) on a tree that has
// it takes the branch out again.
//   node tests/storage_owner_probe.js --only A1,A1b [--mutant <name>] [--trace]   -> one JSON line per scenario
'use strict';
const fs=require('fs'),vm=require('vm'),path=require('path'),crypto=require('crypto'),{AsyncLocalStorage}=require('async_hooks');
const ROOT=path.join(__dirname,'..'),TREES=ROOT,TAG='';
const als=new AsyncLocalStorage();require('events').setMaxListeners(200);   // open sheets of one page each hold a listener
const drain=async(n=40)=>{for(let i=0;i<n;i++)await new Promise(resolve=>setImmediate(resolve));};
const escape=text=>text.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
const has=(text,prefix)=>new RegExp('^'+escape(prefix),'m').test(text);
function decl(text,prefix){const match=new RegExp('^'+escape(prefix),'m').exec(text);if(!match)throw new Error('declaration missing: '+prefix);const start=match.index,lineEnd=text.indexOf('\n',start);if(text.slice(start,lineEnd).endsWith('{'))return text.slice(start,text.indexOf('\n}\n',start)+3);return text.slice(start,lineEnd+1);}
const MAINTENANCE=['archive_project','reactivate_archive','verify_archive','delete_archive','compact','restore'];
const KIND_ACTION={compact:'compact',restore:'restore',verify:'verify_archive',archive:'archive_project',capacity:'archive_project',reactivate:'reactivate_archive',delete_archive:'delete_archive'};

// ---------------------------------------------------------------------------------------------------------------- Device
class Device{
  constructor(world,{rc21=true}={}){
    this.world=world;this.rc21=rc21;this.bootN=1;this.loaded=true;this.startup='ready';this.session=true;this.recording=false;this.installPending=false;this.staleSummaries=false;this.fault=null;
    this.maintenance=null;this.auto=false;this.op={operation:null,state:'idle',processed:0,total:0,error:null};this.ids=0;this.effects=[];this.restarts=[];
    this.projects=[{id:'project-a',name:'Synthetic A',feature_count:12,point_count:12,line_count:1},{id:'project-b',name:'Synthetic B',feature_count:3,point_count:3,line_count:0}];
    this.archives=[{id:'archive-x',project_id:'project-x',name:'Synthetic X',point_count:7,line_count:1},{id:'archive-y',project_id:'project-y',name:'Synthetic Y',point_count:2,line_count:0}];this.active='project-a';
  }
  get bootId(){return'boot-'+this.bootN;}
  maintenanceActive(){return Boolean(this.maintenance)||this.auto;}                       // tracker.maintenance_active()
  note(text){this.effects.push(text);this.world.log('  device: '+text);}
  // liveCounts (R-244): the live data carry the active project's point and line counts, as the firmware's packet does.
  liveDelta(){const p=this.projects.find(x=>x.id===this.active);return{active_project:p?Object.assign({id:p.id,name:p.name},this.liveCounts?{point_count:p.point_count,line_count:p.line_count}:{}):null,active_line:this.recording?{id:'line-1',state:'recording'}:null};}
  live(){return Object.assign(this.liveDelta(),{system:{boot_id:this.bootId},tracking_startup:{state:this.startup},measurement_defaults:{reference_frame:'SYNTH89',antenna_height_m:2}});}
  catalog(){return{projects:this.projects.map(p=>Object.assign({},p)),archives:this.archives.map(a=>Object.assign({},a)),active_project_id:this.active,active_line:this.recording?{id:'line-1',state:'recording'}:null,device_time:this.world.now/1000};}
  // A request reaches the device. Either an answer is ready at once (req.response) or a maintenance was admitted (req.exec).
  receive(req){
    if(req.stage!=='transit')return;req.stage='device';req.boot=this.bootN;
    const respond=(status,json)=>{req.response={status,json};},refuse=(status,code,message)=>respond(status,{error:code,message:message||code});
    const url=new URL(req.path,'http://device.invalid'),p=url.pathname,q=url.searchParams;
    if(!this.session)return refuse(401,'unauthorized','Session required');
    if(p==='/api/session')return respond(200,{csrf_token:'synthetic-token'});
    if(p==='/api/ui/live')return respond(200,this.live());if(p==='/api/access')return respond(200,{hostname:'synthetic.invalid'});
    if(p==='/api/reboot'||p==='/api/config/restore'||p==='/api/config/apply'){this.restarts.push({path:p,maintenance:this.maintenance?this.maintenance.action:this.auto?'checkpoint':null,own:Boolean(this.maintenance&&this.maintenance.req&&this.maintenance.req.doc===req.doc),ownerAtEmission:req.ownerAtEmission,
      // which came first at the browser: the restart request or the storage write it met; and was that write still the browser's (not given up, not retired)?
      storageWriteLater:Boolean(this.maintenance&&this.maintenance.req&&this.maintenance.req.id>req.id),storageWriteLate:Boolean(this.maintenance&&this.maintenance.req&&(this.maintenance.req.late||this.maintenance.req.flow&&this.maintenance.req.flow.runEnded)),flow:req.flow});this.note(`${p} accepted${this.maintenanceActive()?' WHILE MAINTENANCE RUNS ('+(this.maintenance?this.maintenance.action:'checkpoint')+')':''}`);
      // I12, per walk (r5): a restart accepted during a maintenance this document started and still owns is a violation,
      // unless it is the admission window (the storage write had been given up or retired; limit 1, counted).
      // R-181 b (R-299): the connections page's Apply asks the owner in requestRestart like reboot and restore, so it is I12 too.
      {const r=this.restarts[this.restarts.length-1];if(r.own){if(r.ownerAtEmission==='idle'&&!r.storageWriteLater&&r.storageWriteLate)this.world.limits.push('restart accepted in the admission window');else this.world.violate('I12',`the device accepted ${p} during the own ${r.maintenance} (owner at the restart's emission: ${r.ownerAtEmission}; the storage write ${r.storageWriteLater?'came after':'came before'} the restart request)`);}}
      this.restart({apply:false});req.dead=false;respond(202,p==='/api/reboot'?{restarting:true}:p==='/api/config/apply'?{applying:true}:{restarting:true,restored:true});return;}
    if(p==='/api/tracking/line'){
      if(this.maintenanceActive())return refuse(503,'storage_busy','Storage maintenance in progress. Please wait.');
      if(!this.loaded)return refuse(503,'survey_loading','Survey storage is loading or unavailable. Please wait.');
      // iter_line_detail: _project(project_id or active), _line(line_id or active line) - from RAM, 404 when either is missing.
      const project=this.projects.find(x=>x.id===(q.get('project_id')||this.active)),line=project&&project.id===this.active&&this.recording&&(q.get('line_id')||'line-1')==='line-1';
      if(!line)return refuse(404,'line_not_found','Line not found.');
      return respond(200,{id:'line-1',vertices:Array.from({length:Math.max(1,Math.min(Number(q.get('limit')||25),50))},(_,i)=>({number:i+1,coordinate:[0,0,0]}))});
    }
    if(p==='/api/tracking'&&req.method==='GET'){
      if(!this.loaded)return refuse(503,'survey_loading','Survey storage is loading or unavailable. Please wait.');
      if(q.get('view')==='progress')return respond(200,{storage_operation:Object.assign({},this.op),storage_boot_id:this.bootId});
      if(this.maintenanceActive()&&this.staleSummaries)return refuse(503,'storage_busy','Storage maintenance in progress. Please wait.');
      return respond(200,this.catalog());
    }
    if(req.method==='POST'&&(p==='/api/tracking'||p==='/api/tracking/import')){
      let body={};if(p==='/api/tracking'){try{body=JSON.parse(req.body);}catch(_){return refuse(400,'invalid_tracking_request','Bad JSON');}}
      const action=p==='/api/tracking/import'?'restore':body.action,maintenance=MAINTENANCE.includes(action);
      if(this.maintenanceActive())return refuse(409,'storage_busy','Storage maintenance in progress. Please wait.');
      if(maintenance&&this.recording)return refuse(409,'recording_active','Finish the active measurement before storage maintenance.');
      if(this.installPending)return refuse(409,'restore_install_pending','A survey restore is published but not installed.');
      if(!this.loaded)return refuse(503,'survey_loading','Survey storage is loading or unavailable. Please wait.');
      if(this.fault){const f=this.fault;this.fault=null;return refuse(f.status,f.code,'Synthetic refusal, nothing changed');}
      if(maintenance){
        const archive=this.archives.find(a=>a.id===body.archive_id),project=this.projects.find(x=>x.id===body.project_id);
        if(['reactivate_archive','verify_archive','delete_archive'].includes(action)&&!archive)return refuse(404,'archive_not_found','Archive not found');
        if(action==='archive_project'&&!project)return refuse(404,'project_not_found','Project not found.');
        this.admit({action,req,archive,project,requestId:body.request_id||null});req.exec=true;return;
      }
      if(action==='create_project'){const project={id:'project-n'+(++this.ids),name:String(body.name||''),feature_count:0,point_count:0,line_count:0};this.projects.push(project);this.note(`create_project → ${project.id}`);return respond(200,{id:project.id,tracking_live:this.liveDelta()});}
      if(action==='select_project'){if(!this.projects.some(x=>x.id===body.project_id))return refuse(400,'invalid_tracking_request','Project not found.');if(this.recording&&body.project_id!==this.active)return refuse(400,'invalid_tracking_request','Pause or finish the active line before changing project.');this.active=body.project_id;this.note(`select_project → ${this.active}`);return respond(200,{active_project_id:this.active,tracking_live:this.liveDelta()});}
      return refuse(400,'invalid_tracking_request','Unknown action');
    }
    return refuse(404,'not_found');
  }
  // _MaintenanceGuard.__aenter__: storage_busy and the progress are set synchronously on admission.
  admit(m){
    this.maintenance=m;Object.assign(this.op,{operation:m.action,state:'running',error:null});
    if(m.action==='reactivate_archive')Object.assign(this.op,{archive_id:m.archive.id,state:'verifying',processed:0,total:0,error:null,result:null,request_id:m.requestId});
    this.note(`admits ${m.action}${m.req?'':' (another session)'}${m.archive?' '+m.archive.id:''}${m.project?' '+m.project.id:''}`);
  }
  step(){const m=this.maintenance;if(!m||m.action!=='reactivate_archive')return;const o=this.op;if(o.state==='verifying')Object.assign(o,{state:'writing',total:7});else if(o.state==='writing'&&o.processed<7)o.processed+=3;else if(o.state==='writing')o.state='committing';else if(o.state==='committing')o.state='cleanup';}
  apply(m,{cleanupPending=false}={}){
    if(m.action==='archive_project'){this.projects=this.projects.filter(x=>x!==m.project);this.archives.push({id:'archive-n'+(++this.ids),project_id:m.project.id,name:m.project.name,point_count:m.project.point_count,line_count:m.project.line_count});if(this.active===m.project.id)this.active=this.projects.length?this.projects[0].id:null;return{archived:true};}
    if(m.action==='delete_archive'){this.archives=this.archives.filter(a=>a!==m.archive);return{deleted:true,stakeout_cleanup:'done'};}
    if(m.action==='reactivate_archive'){if(!this.projects.some(x=>x.id===m.archive.project_id))this.projects.push({id:m.archive.project_id,name:m.archive.name,feature_count:m.archive.point_count,point_count:m.archive.point_count,line_count:m.archive.line_count});if(!cleanupPending)this.archives=this.archives.filter(a=>a!==m.archive);return cleanupPending?{id:m.archive.project_id,cleanup_pending:true}:{id:m.archive.project_id};}
    if(m.action==='verify_archive')return{valid:true};
    if(m.action==='restore'){this.projects=[{id:'project-r'+(++this.ids),name:'Synthetic restored',feature_count:5,point_count:5,line_count:0}];this.active=this.projects[0].id;return{projects:1,features:5};}
    return{ok:true};
  }
  // The maintenance ends: its effect, the final progress state (rc21 C2: compact, verify and delete end "idle"), the answer.
  complete({fail=false,cleanupPending=false}={}){
    const m=this.maintenance;if(!m)return;this.maintenance=null;const o=this.op;
    if(fail){if(m.action==='reactivate_archive')Object.assign(o,{state:'failed',error:'Synthetic verification error'});else if(this.rc21&&['compact','verify_archive','delete_archive'].includes(m.action))o.state='idle';this.note(`${m.action} FAILED, nothing published`);if(m.req&&!m.req.dead)m.req.response={status:400,json:{error:'invalid_tracking_request',message:'Synthetic verification error'}};return;}
    const result=this.apply(m,{cleanupPending});
    if(m.action==='reactivate_archive')Object.assign(o,{state:result.cleanup_pending?'cleanup_pending':'complete',processed:o.processed,total:o.processed,result});
    else if(m.action==='restore'||m.action==='archive_project')o.state='complete';else if(this.rc21)o.state='idle';
    this.note(`${m.action} COMPLETED${m.req?'':' (another session)'}`);if(m.req&&!m.req.dead)m.req.response={status:200,json:Object.assign({},result,{tracking_live:this.liveDelta()})};
  }
  // Power cycle or reset: RAM progress is gone, every open connection is dead, the survey loads. apply decides whether a
  // maintenance cut in its publication window is completed by the next start (#146) or dropped.
  restart({apply=false}={}){
    const m=this.maintenance;this.maintenance=null;this.auto=false;if(m&&apply&&m.action!=='compact'&&m.action!=='verify_archive'){this.apply(m);this.note(`restart: the start completes the cut ${m.action}`);}else if(m)this.note(`restart: the cut ${m.action} is dropped`);
    this.bootN++;this.op={operation:null,state:'idle',processed:0,total:0,error:null};this.loaded=false;this.startup='loading';this.note('RESTART → '+this.bootId+', survey loading');
    for(const req of this.world.requests)if(!req.clientSettled&&(req.stage==='transit'||req.stage==='device')){req.dead=true;req.response=null;req.exec=false;}
  }
  finishLoading(error=false){if(this.loaded)return;if(error){this.startup='error';this.note('start-up ERROR: survey storage unavailable');}else{this.loaded=true;this.startup='ready';this.note('survey loaded');}}
  // Another browser session or the device itself.
  foreign(action,target){if(this.maintenanceActive()||!this.loaded||this.recording)return false;const archive=this.archives.find(a=>a.id===target),project=this.projects.find(x=>x.id===target);if(['reactivate_archive','verify_archive','delete_archive'].includes(action)&&!archive||action==='archive_project'&&!project)return false;this.admit({action,archive,project,requestId:action==='reactivate_archive'?'request-foreign-'+(++this.ids):null});return true;}
  checkpoint(on){if(on){if(this.maintenanceActive()||!this.loaded)return false;this.auto=true;this.note('automatic checkpoint starts (tracking_checkpoint, no progress entry)');}else if(this.auto){this.auto=false;this.note('automatic checkpoint ends');}return true;}
}

// ---------------------------------------------------------------------------------------------------------------- Target
class Target{
  constructor(){this.map=new Map();}
  addEventListener(type,fn,options){const o=typeof options==='object'&&options||{};if(o.signal&&o.signal.aborted)return;if(!this.map.has(type))this.map.set(type,[]);const list=this.map.get(type);if(list.some(e=>e.fn===fn))return;const entry={fn,once:Boolean(o.once)};list.push(entry);if(o.signal)o.signal.addEventListener('abort',()=>{const i=list.indexOf(entry);if(i>=0)list.splice(i,1);},{once:true});}
  removeEventListener(type,fn){const list=this.map.get(type)||[],i=list.findIndex(e=>e.fn===fn);if(i>=0)list.splice(i,1);}
  dispatch(type,event={}){const list=this.map.get(type)||[];for(const entry of [...list]){if(!list.includes(entry))continue;if(entry.once)list.splice(list.indexOf(entry),1);entry.fn(Object.assign({type},event));}}
  count(type){return type?(this.map.get(type)||[]).length:[...this.map.values()].reduce((n,l)=>n+l.length,0);}
}

// ------------------------------------------------------------------------------------------------------------------ World
// One device, one clock, one net, and the documents that talk to the device one after the other (a reload makes a new one).
class World{
  constructor({tree=TAG+'U0',mutate=null,rc21=true,late=false,modalIgnoresAbort=false,l6=false,vk=true,auto=true,current=false}={}){
    this.current=current;this.tree=tree;this.mutate=mutate;this.late=late;this.modalIgnoresAbort=modalIgnoresAbort;this.l6=l6;this.vk=vk;this.auto=auto===true?null:auto;this.now=1_000_000;this.lines=[];this.requests=[];this.violations=[];this.limits=[];this.reqId=0;this.flowId=0;
    this.holds=[];if(auto===true)this.auto=req=>!this.holds.some(hold=>hold(req));
    this.device=new Device(this,{rc21});this.doc=null;this.docs=[];this.open();
  }
  log(text){this.lines.push(`[t+${((this.now-1_000_000)/1000).toFixed(2)}s] ${text}`);}
  violate(rule,text){const entry=`${rule} ${text}`;this.violations.push(entry);this.log('!! VIOLATION '+entry);}
  open(){if(this.doc)this.doc.end();const doc=new Doc(this);this.docs.push(doc);this.doc=doc;return doc;}
  // ---- net: transit → device → answered | lost. In the default model a request the browser gave up on while it was still
  // in transit never reaches the device; late=true lets it arrive (the admission window, plan section "Grenzen").
  pending(filter=()=>true){return this.requests.filter(r=>!r.clientSettled&&r.doc.alive&&filter(r));}
  hold(filter){this.holds.push(filter);return()=>{this.holds=this.holds.filter(h=>h!==filter);};}
  async release(req,custom){if(!req)return false;if(!custom)this.deliver(req);return this.answer(req,custom);}
  deliver(req){if(req.stage!=='transit'||req.dead)return false;this.log(`  net: device receives #${req.id} ${req.label}`);this.device.receive(req);return true;}
  deliverLate(req){if(!(req.stage==='dropped'&&req.method==='POST'&&!req.dead))return false;req.stage='transit';req.late=true;this.log(`  net: LATE - device receives #${req.id} ${req.label} after the browser gave it up`);this.device.receive(req);const m=this.device.maintenance;if(req.exec)this.limits.push(`admitted after give-up: ${req.label}`);return true;}
  async answer(req,custom){
    if(req.clientSettled||!req.doc.alive)return false;const response=custom||req.response;if(!response)return false;
    const doc=req.doc,flow=req.flow,retired=Boolean(flow&&flow.storage&&flow.write===req&&flow.runEnded),before=retired?[doc.api.store.state.live,doc.feedback.length,JSON.stringify(doc.api.storageOperation())]:null;
    // r5 (finding 25): the answer of a create run that is retired when it arrives (a newer run confirmed, an accepted change
    // of the active project since its sheet was confirmed, its page or its document ended) must not change the store.
    // R-181 (finding 28): the answer of a select whose choice has ended when it arrives (page or document ended, a newer
    // choice of any sender, for "New project" also a newer run or an accepted change of the active project) changes neither
    // the store nor the presentation: no notice outside the run's own key, no render, no navigation.
    const retiredChoice=Boolean(flow&&req.action==='select_project'&&(flow.page.signal.aborted||flow.pagehidden||doc.lastChoice&&doc.lastChoice!==flow.id||flow.kind==='create'&&(doc.lastCreateSubmit!==flow.id||doc.activeChanges!==flow.changesAtSubmit))),choiceBefore=retiredChoice?[doc.api.store.state.live,doc.api.store.state.tracking,doc.feedback.length,doc.navigations.length,this.lines.filter(l=>/renderRoute\(\)/.test(l)).length]:null;
    const retiredCreate=Boolean(flow&&flow.kind==='create'&&req.action==='create_project'&&(doc.lastCreateSubmit!==flow.id||doc.activeChanges!==flow.changesAtSubmit||flow.page.signal.aborted||flow.pagehidden)),createBefore=retiredCreate?[doc.api.store.state.live,doc.api.store.state.tracking,JSON.stringify(doc.api.storageOperation())]:null;
    req.clientSettled=true;req.clientResult=response.status>=200&&response.status<300?{kind:'ok'}:{kind:'status',status:response.status,code:response.json&&response.json.error};this.log(`  net: answer #${req.id} ${req.label} → ${response.status}${response.json&&response.json.error?' '+response.json.error:''}`);
    doc.noteAnswer(req,response);
    const body=response.body==='open'?new ReadableStream({start(){}}):JSON.stringify(response.json??{});req.settle.resolve(new Response(body,{status:response.status,headers:{'Content-Type':'application/json'}}));await drain();
    if(choiceBefore){this.lateChoices=(this.lateChoices||0)+1;if(doc.api.store.state.live!==choiceBefore[0]||doc.api.store.state.tracking!==choiceBefore[1])this.violate('I8',`the answer of an ended choice changed the store (#${req.id} ${req.label}, flow ${flow.id} ${flow.kind})`);const shown=doc.feedback.slice(choiceBefore[2]).filter(f=>f.flow===flow&&f.kind!=='dismissed'&&!(flow.kind==='create'&&String(f.key).startsWith('project-create:')));if(shown.length)this.violate('I8',`the answer of an ended choice was presented: “${shown[0].text}” (flow ${flow.id} ${flow.kind})`);if(doc.navigations.length!==choiceBefore[3]||this.lines.filter(l=>/renderRoute\(\)/.test(l)).length!==choiceBefore[4])this.violate('I8',`the answer of an ended choice rendered or navigated (flow ${flow.id} ${flow.kind})`);}
    if(createBefore){this.lateCreates=(this.lateCreates||0)+1;if(doc.api.store.state.live!==createBefore[0]||doc.api.store.state.tracking!==createBefore[1])this.violate('I8',`the answer of a retired create run changed the store (#${req.id} ${req.label})`);if(JSON.stringify(doc.api.storageOperation())!==createBefore[2])this.violate('I8',`the answer of a retired create run changed the owner (#${req.id})`);}
    if(before){this.lateAnswers=(this.lateAnswers||0)+1;const after=[doc.api.store.state.live,doc.feedback.length,JSON.stringify(doc.api.storageOperation())];if(after[0]!==before[0])this.violate('I8',`the late answer of a retired run changed the store (#${req.id} ${req.label})`);if(after[1]!==before[1])this.violate('I8',`the late answer of a retired run produced a notice (#${req.id} ${req.label}): ${doc.feedback[doc.feedback.length-1].text}`);if(after[2]!==before[2])this.violate('I8',`the late answer of a retired run changed the owner (#${req.id})`);}
    return true;
  }
  async lose(req){if(req.clientSettled||!req.doc.alive)return false;req.clientSettled=true;req.clientResult={kind:'network'};if(req.stage==='transit')req.stage='dropped';this.log(`  net: #${req.id} ${req.label} lost (network error at the browser)`);req.doc.noteAnswer(req,null);req.settle.reject(new TypeError('Failed to fetch'));await drain();return true;}
  // Everything that can answer does: requests in transit reach the device, ready answers reach the browser.
  async settle(filter=()=>true){for(let turn=0;turn<12;turn++){let moved=false;for(const req of this.pending().filter(filter)){if(req.stage==='transit'&&this.deliver(req))moved=true;if(req.response&&await this.answer(req))moved=true;}await drain();if(!moved)break;}}
  async advance(ms){await this.doc.advance(ms);}
  // fn must not return a promise of the page (it may wait for the net); harness actions (release, advance, …) may be returned.
  async step(name,fn){this.log('* '+name);await fn();await drain();if(this.auto||this.down)await this.autoNet();this.check(name);}
  // down: no new connection gets through - every request the browser sends from now on fails at once and never reaches the
  // device. A request that was already open keeps its connection (a long POST outlives a spell of refused connections).
  get down(){return this._down;}
  set down(value){this._down=Boolean(value);if(value)this.downSince=this.reqId;}
  async autoNet(){for(let turn=0;turn<8;turn++){const cut=r=>this.down&&r.id>this.downSince,ready=this.pending().filter(r=>cut(r)||this.auto&&this.auto(r));let moved=false;for(const req of ready){if(cut(req)){if(await this.lose(req))moved=true;continue;}if(req.stage==='transit'&&this.deliver(req))moved=true;if(req.response&&await this.answer(req))moved=true;}await drain();if(!moved)break;}}
  check(where){this.doc.check(where);}
}

// -------------------------------------------------------------------------------------------------------------------- Doc
const SUCCESS_CLAIMS=[[/⟦ui\.optimize_done⟧/,'compact'],[/⟦ui\.restore_done(_plain)?⟧/,'restore'],[/⟦ui\.archive_deleted⟧/,'delete_archive'],[/⟦ui\.reactivation_cleanup_pending⟧/,'reactivate_archive'],[/” reactivated$/,'reactivate_archive'],[/” archived$/,'archive_project'],[/” verified$/,'verify_archive'],[/⟦projects\.created_active⟧/,'select_project'],[/⟦projects\.created⟧(?!.*⟦projects\.active⟧)/,'create_project']];
class Doc{
  constructor(world){
    this.world=world;this.alive=true;this.timers=[];this.timerId=0;this.feedback=[];this.modals=[];this.inputs=[];this.flows=[];this.transitions=[];this.win=new Target();this.dom=new Target();this.hidden=false;this.routePath='projects';this.navigations=[];
    this.lineInFlight=0;this.lineLast=-Infinity;this.lineCount=0;this.observed=false;this.mustBlock=null;this.activeChanges=0;this.current=null;this.pagehid=false;this.routeNext=false;this.routeFailed=false;this.currentNotes=0;this.lastCreateSubmit=0;this.lastChoice=0;this.watch=null;this.transport={timers:0};
    this.build();
  }
  end(){this.alive=false;this.timers=[];this.world.log('document ended');}
  note(text){this.world.log(text);}
  setTimeout(fn,ms=0,...args){const id=++this.timerId,store=als.getStore();this.timers.push({id,at:this.world.now+Math.max(0,Number(ms)||0),run:()=>als.run(store,()=>fn(...args))});return id;}
  clearTimeout(id){this.timers=this.timers.filter(t=>t.id!==id);}
  async advance(ms){const w=this.world,target=w.now+ms;for(;;){await drain();if(w.auto||w.down)await w.autoNet();if(!this.alive)break;const due=this.timers.filter(t=>t.at<=target).sort((a,b)=>a.at-b.at||a.id-b.id)[0];if(!due)break;this.timers=this.timers.filter(t=>t!==due);w.now=Math.max(w.now,due.at);due.run();}w.now=target;await drain();if(w.auto||w.down)await w.autoNet();}
  fetch(url,options={}){
    const w=this.world,method=options.method||'GET',body=options.body,flow=als.getStore()||null;let action=null;if(typeof body==='string'){try{action=JSON.parse(body).action||null;}catch(_){}}else if(body&&body.kind==='file')action='restore';
    const req={routeRead:Boolean(this.routeNext&&(this.routeNext=false,true)),page:this.api.page().signal,id:++w.reqId,doc:this,method,path:url,body,action,flow,stage:'transit',clientSettled:false,at:w.now,label:`${method} ${url}${action?' '+action:''}`};w.requests.push(req);w.log(`${method} ${url}${action?' '+action:''}  (#${req.id}${flow?', flow '+flow.id+' '+flow.kind:''})`);
    this.emitted(req);
    // C2/C3 (R-244): Current's only reads are its route's - only for a living Current, never two at once (Reload waits).
    if(req.routeRead){if(!this.currentAlive())w.violate('C2','Current read the list after it ended');if(w.requests.some(r=>r!==req&&r.routeRead&&r.doc===this&&!r.clientSettled))w.violate('C3','two Current list reads in flight');}
    return new Promise((resolve,reject)=>{req.settle={resolve,reject};const signal=options.signal,abort=()=>{if(req.clientSettled)return;req.clientSettled=true;req.clientResult={kind:'abort'};if(req.stage==='transit')req.stage='dropped';w.log(`  net: browser gave up #${req.id} ${req.label}`);this.noteAnswer(req,null);reject(new DOMException('The operation was aborted.','AbortError'));};if(signal){if(signal.aborted)return abort();signal.addEventListener('abort',abort,{once:true});}});
  }
  // ---- checks at the moment a request leaves the browser
  emitted(req){
    const w=this.world,flow=req.flow,owner=this.api.storageOperation?this.api.storageOperation():null;
    if(req.path.startsWith('/api/tracking/line')){this.lineCount++;if(this.lineInFlight>0)w.violate('I4',`a second observation request while one is in flight (#${req.id})`);if(w.now-this.lineLast<5000)w.violate('I4',`observation requests ${w.now-this.lineLast} ms apart (#${req.id})`);this.lineInFlight++;this.lineLast=w.now;req.observation=true;if(!/[?&]line_id=[^&]+/.test(req.path)||!/[?&]project_id=[^&]+/.test(req.path))w.violate('I4',`the observation names no line that cannot exist: ${req.path}`);return;}
    if(req.method==='GET')return;
    if(owner)req.ownerAtEmission=owner.state;
    const storage=req.path==='/api/tracking/import'||MAINTENANCE.includes(req.action);
    if(storage||req.action==='create_project'||req.action==='select_project'){
      if(!flow){w.violate('I1',`a write without a user step: ${req.label}`);return;}
      if(flow.page.signal.aborted)w.violate('I1',`${req.label} emitted after its page ended (flow ${flow.id} ${flow.kind})`);
      // r5 (finding 23): the document's end counts for every write of a user step, not only for storage writes.
      if(flow.pagehidden)w.violate('I1',`${req.label} emitted after pagehide (flow ${flow.id} ${flow.kind})`);
    }
    // r5 (finding 26): one owner of the project choice - a select of a choice that a newer choice superseded never goes out.
    if(req.action==='select_project'&&this.lastChoice&&flow.id!==this.lastChoice)w.violate('I6',`select_project emitted for a choice superseded by a newer one (flow ${flow.id} ${flow.kind}, newest choice flow ${this.lastChoice})`);
    if(storage){
      if(!flow.storage)w.violate('I1',`${req.label} emitted outside a storage flow`);
      if(!(owner.state==='running'&&owner.phase==='sent'&&owner.serial===flow.serial))w.violate('I1',`${req.label} emitted for a run that is not the current sent run (owner ${this.owner()}, flow serial ${flow.serial})`);
      const other=this.flows.find(f=>f!==flow&&f.storage&&f.write&&!f.write.clientSettled&&!f.runEnded);if(other)w.violate('I3',`${req.label} emitted while the storage write of flow ${other.id} ${other.kind} is in flight`);
      if(flow.write)w.violate('I3',`a second storage write in one run: ${req.label}`);flow.write=req;if(KIND_ACTION[flow.kind]!==(req.action))w.violate('I1',`${req.label} does not belong to a ${flow.kind} flow`);
    }
    if(req.action==='create_project')flow.createWrite=req;
    if(req.action==='select_project'&&flow.kind==='create'){flow.selectWrite=req;if(this.activeChanges!==flow.changesAtSubmit)w.violate('I6',`select_project emitted after an accepted change of the active project (flow ${flow.id}: ${this.activeChanges-flow.changesAtSubmit} change(s) since the sheet was confirmed)`);if(flow.id!==this.lastCreateSubmit)w.violate('I6',`select_project emitted for an older create run (flow ${flow.id}, newest ${this.lastCreateSubmit})`);}
  }
  // ---- bookkeeping when an answer (or its loss) reaches the browser
  noteAnswer(req,response){
    const flow=req.flow;if(flow&&req.path==='/api/session'&&!(response&&response.status===200))flow.tokenFailed=true;
    // The route's list read of Current (C5): an answer decides the failure state; an abort leaves it when the page or the
    // document ended, otherwise it is the read's own deadline (a failure).
    if(req.routeRead){const k=req.clientResult.kind;if(k!=='abort')this.routeFailed=k!=='ok';else if(!req.page.aborted&&!this.pagehid)this.routeFailed=true;}
    if(req.observation){this.lineInFlight--;if(response){const code=response.json&&response.json.error,startupError=((this.api.store.state.live||{}).tracking_startup||{}).state==='error';
      if(response.status===503&&code==='storage_busy'){this.observed=true;this.mustBlock='maintenance was last observed running';}
      else if(response.status===404||response.status===200||code==='survey_loading'&&startupError){this.observed=true;this.mustBlock=null;}}return;}
    if(response&&response.status===200&&response.json&&response.json.storage_operation&&flow&&flow.requestId){const o=response.json.storage_operation;if(o.operation==='reactivate_archive'&&o.request_id===flow.requestId){if(['complete','cleanup_pending'].includes(o.state)&&o.result)flow.ownProgress='complete';else if(o.state==='failed')flow.ownProgress='failed';if(flow.ownProgress)this.mustBlock=null;}}
    if(flow&&response&&response.status>=200&&response.status<300&&req.action)flow.ok.add(req.action);
    if(flow&&flow.storage&&flow.write===req&&!flow.runEnded){const r=req.clientResult;if(r.kind==='network'||r.kind==='abort'||r.kind==='status'&&(r.status===409&&r.code==='storage_busy'||[500,502,504].includes(r.status)||r.status===507&&r.code!=='storage_reserve'&&req.action!=='delete_archive'||r.status===401))this.mustBlock=r.kind==='status'&&r.status===409?'the own attempt was answered 409 storage_busy':'the own write ended without an answer that settles it';}
  }
  expected(flow){
    const w=flow.write,r=w&&w.clientResult,out=new Set();
    if(flow.ownProgress==='complete')out.add('succeeded');if(flow.ownProgress==='failed')out.add('refused');
    // Nothing was emitted. W0 marks that only when the owner's signal ended; a token request that failed with a living owner
    // carries no mark (src/15-store-api.js), so such a run may end "unknown" - it then keeps the lock until an observation.
    if(!w){out.add('cancelled');out.add('not_sent');if(flow.tokenFailed)out.add('unknown');return out;}
    if(!r||r.kind==='network'||r.kind==='abort'){out.add('unknown');return out;}
    if(r.kind==='ok'){out.add('succeeded');return out;}
    if(r.status===409&&r.code==='storage_busy')out.add('busy');else if([500,502,504,401].includes(r.status)||r.status===507&&r.code!=='storage_reserve'&&w.action!=='delete_archive')out.add('unknown');else out.add('refused');
    return out;
  }
  owner(){const a=this.api;if(!a.storageOperation)return'(no owner)';const s=a.storageOperation();return s.state+(s.phase?'/'+s.phase:'')+(s.reason?'/'+s.reason:'')+(s.kind?' kind='+s.kind:'')+(s.last?' last='+s.last.kind+':'+s.last.outcome:'');}
  // ---- checks after every step
  check(where){
    const w=this.world;if(!this.alive||!this.api.storageOperation)return;const s=this.api.storageOperation();
    if(s.state==='running'&&s.phase==='asking'){const flow=this.flows.find(f=>f.serial===s.serial);if(flow&&(flow.page.signal.aborted||flow.pagehidden))w.violate('I7',`the owner is still asking after its page ended (flow ${flow.id} ${flow.kind}) @ ${where}`);}
    const live=this.flows.filter(f=>f.storage&&f.write&&!f.write.clientSettled&&!f.runEnded);
    if(live.length>1)w.violate('I3',`${live.length} storage writes in flight @ ${where}`);
    for(const flow of this.flows)if(flow.storage&&flow.write&&!flow.write.clientSettled&&flow.kind!=='reactivate'&&s.state==='idle')w.violate('I5',`idle while the own ${flow.write.label} is in flight @ ${where}`);
    for(const flow of this.flows)if(flow.kind==='reactivate'&&flow.write&&!flow.write.clientSettled&&s.state==='idle'&&!flow.limitNoted){flow.limitNoted=true;w.limits.push('lock released by an observation while the own reactivation POST is still open');}
    if(s.state==='idle'){if(!this.observed)w.violate('I5',`idle before anything was observed in this document @ ${where}`);if(this.mustBlock)w.violate('I5',`idle although ${this.mustBlock} @ ${where}`);}
    if(this.lineInFlight>1)w.violate('I4',`${this.lineInFlight} observation requests in flight @ ${where}`);
    // C5 (R-244): a living Current that has painted - from its first paint on - shows the note exactly while its list
    // contradicts the live data (active project, or its point/line counts when live carries them) or the newest settled
    // list read of its route failed (until a later one answered).
    const c=this.current;if(w.current&&c&&this.currentAlive()&&c.paints){const want=this.currentDoubt(c);
      if(want&&!c.doubt)w.violate('C5',`Current shows its list unmarked although ${want} @ ${where}`);
      if(!want&&c.doubt)w.violate('C5',`Current keeps the note although its list agrees with the live data and no read failed @ ${where}`);}
  }
  build(){
    const world=this.world,doc=this,tree=ROOT,read=name=>fs.readFileSync(path.join(tree,'src',name),'utf8');
    const src15=read('15-store-api.js'),src40=read('40-tracking-actions.js'),src45=read('45-capacity.js'),src60=read('60-projects.js'),src70=read('70-project-detail.js');
    this.w0={file:path.join(tree,'src/15-store-api.js'),sha256:crypto.createHash('sha256').update(src15).digest('hex')};
    const pick=(text,names)=>names.filter(n=>has(text,n)).map(n=>decl(text,n)).join('');
    const VDate=class extends Date{constructor(...a){if(a.length)super(...a);else super(world.now);}static now(){return world.now;}};
    const input=()=>{const node=new Target();node.files=[];node.flow=als.getStore()||null;node.remove=()=>{node.isConnected=false;node.open=false;};node.click=()=>{const flow=node.flow;if(flow&&(flow.page.signal.aborted||flow.pagehidden))world.violate('I9','a file picker opened for an ended page');world.log('file picker opened');doc.inputs.push(node);node.open=true;};return node;};
    const sandbox={console,JSON,Math,Object,Array,Promise,Error,TypeError,Set,Map,Number,String,Boolean,Symbol,RegExp,encodeURIComponent,Response,ReadableStream,TextEncoder,AbortController,AbortSignal,DOMException,Event:class{constructor(type){this.type=type;}},Date:VDate,
      setTimeout:(...a)=>doc.setTimeout(...a),clearTimeout:id=>doc.clearTimeout(id),queueMicrotask,setInterval:()=>0,clearInterval:()=>{},
      fetch:(url,options)=>doc.fetch(url,options),addEventListener:(...a)=>doc.win.addEventListener(...a),removeEventListener:(...a)=>doc.win.removeEventListener(...a),
      document:{get hidden(){return doc.hidden;},addEventListener:(...a)=>doc.dom.addEventListener(...a),removeEventListener:(...a)=>doc.dom.removeEventListener(...a),querySelector:()=>null,activeElement:null,body:{append(node){node.isConnected=true;}},documentElement:{style:{removeProperty(){},setProperty(){},getPropertyValue:()=>''}}},
      location:{get hash(){return'#'+doc.routePath;},set hash(value){doc.navigations.push(String(value));world.log('location.hash = '+value);doc.leaveCurrent();},replace:url=>{doc.navigations.push('replace '+url);world.log('location.replace '+url);doc.leaveCurrent();}},history:{state:null},navigator:{onLine:true},
      __doc:doc,__input:input,__flow:()=>als.getStore()||null};
    sandbox.globalThis=sandbox;
    const stubs=`
const fill=(text,values)=>String(text).replace(/\\{(\\w+)\\}/g,(_,k)=>values&&values[k]!=null?values[k]:"");
const tr=(key,fallback,values)=>"⟦"+key+"⟧"+fill(fallback==null?"":fallback,values);const trText=tr;const localText=value=>value;const capacityText=(m,v)=>fill(m,v);const capacityNumber=v=>String(v);const libraryCount=(c,one,many)=>c+" "+(c===1?one:many);
const observeCapacity=()=>{};
let pollTimer=0;const liveSource={stop(){}},overlay={querySelector:()=>null};function startPolling(){}function signInRedirect(){__doc.note("signInRedirect()");}
function restartStorage(){return null;}function writeRestartMarker(){return true;}function clearRestartMarker(){}function markerAttempt(a){return a;}function newApplyId(){return"apply-"+(++requestIds);}const main={querySelector:()=>null};const releaseDirtyGuard=()=>{};
const MEASURE_ROUTE="measure",FEEDBACK_SUCCESS_MS=4000,FEEDBACK_NOTICE_MS=8000;let statusRefs=null;
function showFeedback(value){__doc.showFeedback(value,__flow());}
function dismissFeedback(key){__doc.dismissFeedback(key);}
function showError(error){showFeedback({key:"action",kind:"critical",text:error&&error.message||String(error)});}
function showSuccess(text){showFeedback({key:"action",kind:"ok",text});}
function showWarning(text){showFeedback({key:"action",kind:"warn",text});}
function rejectionInfo(error){return{text:error&&error.message||String(error)};}
function reportLegacySkipped(result){return result;}
function isNdjsonBackup(source){return String(source).startsWith('{"record"');}
function parseSurveyBackup(source){return JSON.parse(source);}
function forgetTrackingCache(id){__doc.note("forgetTrackingCache("+(id===undefined?"":id)+")");if(__doc.onForget)__doc.onForget();}
function renderRoute(){__doc.note("renderRoute()");__doc.rendered();}
// As mountProjects hands them to swrMount: the route's list read (libraryLoad) and its acceptance (libraryFresh).
function __mountRead(){const page=activeController.signal;__doc.routeNext=true;(typeof libraryLoad==="function"?libraryLoad(page):api.json("/api/tracking",{signal:page,timeout:20000})).then(t=>{if(!page.aborted){(typeof libraryFresh==="function"?libraryFresh:trackingFresh)(t);renderLibrary(t,null);}},()=>{});}
function cachePut(route){__doc.note("cachePut("+route.path+")");}
function setConnection(){}function invalidateLive(){}function updateGlobalStatus(){}function updateStatus(){}
let requestIds=0;function newRequestId(){const id="request-"+(++requestIds),flow=__flow();if(flow)flow.requestId=id;return id;}
function formatClock(s){return Math.floor(s/60)+":"+String(s%60).padStart(2,"0");}
function h(tag,attrs){return __input();}
let activeController=new AbortController();
function currentRoute(){return{path:__doc.routePath};}
function routeHash(name,params){return name+"/"+(params&&params.id);}
function fmt(v){return String(v);}
async function swrMount(route){__doc.note("swrMount "+route.path);}const renderLibrary=tracking=>__doc.currentRender(tracking),renderArchive=()=>{},trackingSignature=()=>"";
function modal(options){return __doc.modal(options,__flow());}
const ui={sheet(options){const entry=__doc.sheet(options,__flow());return entry;},confirm(options){return __doc.sheet(options,__flow());},switchRow(options){const node={options,update(patch){Object.assign(node.options,patch);}};return node;}};
// Stand-in for the device page of lane L6 (plan #118 E3, Task 3.4): the three checks of the owner - before the sheet,
// after its confirmation and synchronously first in the send function (refusing with notEmitted:true) - around the
// PRODUCTION requestRestart of the staged tree (src/82-restart-panel.js; plan #119 VK patched in unless World({vk:false})).
// The restart POST goes out on its own signal. After "accepted"/"uncertain" the watch (startRestartWatch) is stood in by
// __doc.watchRestart: the hold ends when a live packet shows a new boot id or after RESTART_TIMING.backDeadlineMs.
async function l6Destructive(path,title){const page=activeController.signal;let blocked=storageOperationBlocked();if(blocked)return __doc.l6("refused before the sheet: "+blocked);const ok=await modal({signal:page,title});if(!ok||page.aborted)return __doc.l6("cancelled");blocked=storageOperationBlocked();if(blocked)return __doc.l6("refused after the confirmation: "+blocked);
  const own=new AbortController(),answer=await requestRestart(path==="/api/reboot"?"reboot":"restore",id=>{const text=storageOperationBlocked();if(text){__doc.l6("refused in the send function: "+text);return Promise.reject(Object.assign(new Error(text),{name:"AbortError",notEmitted:true}));}return api.post(path,{apply_id:id},{signal:own.signal});},{signal:page});
  if(answer.state==="accepted"||answer.state==="uncertain"){__doc.watchRestart(answer.marker);return __doc.l6("sent ("+answer.state+")");}
  return __doc.l6(answer.state==="not_sent"?"not sent":"refused "+(answer.failure&&answer.failure.status));}
// The connections page's Apply (src/80-configuration.js applyStagedChanges): its dialog, then requestRestart("apply",…)
// with no check of its own - requestRestart asks the storage owner right before the hold (R-181 b, R-299).
async function l7Apply(){const page=activeController.signal,ok=await modal({signal:page,title:"Apply now"});if(!ok||page.aborted)return __doc.l6("apply cancelled");const answer=await requestRestart("apply",id=>api.post("/api/config/apply",{apply_id:id,revision:1}),{signal:page});if(answer.state==="accepted"||answer.state==="uncertain"){__doc.watchRestart(answer.marker);return __doc.l6("apply sent ("+answer.state+")");}return __doc.l6("apply "+answer.state+(answer.reason?": "+answer.reason:""));}
function l6Subscribe(signal){storageOperationSubscribe(now=>{__doc.l6Line=now.state==="idle"?"":storageOperationBlocked();},signal);}
`;
    const names40=['let refreshFrameNotice=','function applyTrackingMutation(','async function trackingAction(','let reactivationRun=','function reactivationProgressText(','async function monitorReactivation(','function runReactivation('];
    const names60=['const projectSearch=','function trackingWriteUncertain(','function storageOutcome(','const STORAGE_KINDS=','let storageRun=','function storageOperation(','function storageOperationSet(','function storageOperationSubscribe(','function storageOperationBlocked(','function storageOperationBegin(','function storageOperationSent(','function storageOperationEnd(','function storageOperationReconcile(','function storageOperationSettled(','const storageObserved=','function pageLife(','let libraryFailed=','function libraryDoubt(','function libraryLoad(','function libraryFresh(','function libraryFollowsOwner(','const storageEnded=','async function maintenanceAction(','function restoreSummaryText(','function pickSurveyFile(','async function restoreSurvey(','async function compactSurvey(','async function verifyArchive(','function trackingFresh(','async function reconcileTrackingWrite(','let projectCreateSerial=','const projectActiveEpoch=','async function createProject(','async function mountProjects(','async function mountArchive('];
    const names70=['function returnToProjects(','async function archiveProject(','async function reactivateArchive(','async function deleteArchive(','async function activateProject('];
    names60.splice(names60.indexOf('async function createProject('),0,'let projectChoiceRun=','function projectChoice(','async function selectProject(');
    const src78=read('78-guided-apply.js'),src82=read('82-restart-panel.js');
    let src82picked=pick(src82,['let restartWatchState=','function newRestartWatchState(','function restartHoldActive(','function beginRestartHold(','function endRestartHold(','function finishRestartWatch(','async function requestRestart(']);
    // plan #119 unit VK (Task K.1): the first statement of the catch after send() (skipped when the tree has it already).
    // Since VK is in the tree (integration/ux acf5ca7), World({vk:false}) takes that statement out again, so the -noVK
    // scenarios keep running requestRestart as it was before VK.
    const VK_STMT='if(error&&error.notEmitted===true){clearRestartMarker(storage);endRestartHold();if(restartWatchState&&!restartWatchState.token)restartWatchState=null;return{state:"not_sent",failure:null,payload:null,marker:null};}';
    const VK_FROM='  catch(error){\n    failure=Object.assign(apiFailure(error)',VK_TO='  catch(error){'+VK_STMT+'\n    failure=Object.assign(apiFailure(error)';
    const treeVK=src82picked.includes('error.notEmitted===true');
    this.vk=world.vk&&!treeVK;if(this.vk){if(!src82picked.includes(VK_FROM))throw new Error('VK anchor missing in requestRestart');src82picked=src82picked.replace(VK_FROM,VK_TO);}
    if(!world.vk&&treeVK){if(src82picked.split(VK_STMT).length!==2)throw new Error('VK statement not found once in requestRestart');src82picked=src82picked.replace(VK_STMT,'');}
    let source=[stubs,src15,pick(src40,names40),pick(src45,['async function chooseCapacityProject(']),pick(src60,names60),pick(src70,names70),pick(src78,['function apiFailure(','const RESTART_TIMING=','const RESTART_ANSWER_FLAGS=','function plainObject(','function restartAnswerAccepted(','function stringItems(','function restoreScope(']),src82picked].join('\n');
    for(const [from,to] of world.mutate||[]){if(!source.includes(from))throw new Error('mutant anchor missing: '+from.slice(0,80));source=source.replace(from,to);}
    const exported=['trackingAction','runReactivation','storageOperation','storageOperationBlocked','storageOperationBegin','storageOperationSent','storageOperationEnd','storageOperationReconcile','storageOperationSubscribe','maintenanceAction','restoreSurvey','compactSurvey','verifyArchive','archiveProject','reactivateArchive','deleteArchive','chooseCapacityProject','createProject','trackingWriteUncertain','storageOutcome','trackingFresh','l6Destructive','l6Subscribe','applyTrackingMutation','activateProject','projectChoice','selectProject','l7Apply','requestRestart','restartHoldActive','endRestartHold','mountProjects','mountArchive','projectActiveEpoch','libraryFollowsOwner','libraryDoubt'];
    source+=`\nglobalThis.__api={${exported.map(n=>`${n}:typeof ${n}==="function"?${n}:undefined`).join(',')},store,api,
      page:()=>activeController,navigate:()=>{activeController.abort();activeController=new AbortController();},
      setLeaving:v=>{leavingDocument=v;},dropToken:()=>{csrfToken=null;},hasToken:()=>Boolean(csrfToken),reactivationRun:()=>reactivationRun,searchQuery:()=>projectSearch[0],backDeadline:()=>RESTART_TIMING.backDeadlineMs,mountRead:()=>__mountRead(),setView:v=>{projectLibraryView=v;}};`;
    // Strict, as app.js runs ("use strict" in its wrapper): an undeclared assignment throws here as it does in the browser.
    this.context=vm.createContext(sandbox);vm.runInContext('"use strict";'+source,this.context,{filename:'storage-owner.js'});this.api=sandbox.__api;
    // The harness's own view of "an accepted change of the active project": the store's two sources and the boot id.
    const store=this.api.store,set=store.set.bind(store),view=()=>{const s=store.state;return[s.live?(s.live.active_project||{}).id??null:undefined,s.tracking?s.tracking.active_project_id??null:undefined,s.live&&s.live.system?s.live.system.boot_id:undefined];};
    store.set=patch=>{const before=view();set(patch);const after=view();if(before.some((value,i)=>value!==undefined&&after[i]!==undefined&&value!==after[i])){doc.activeChanges++;world.log(`  store: accepted change of the active project or boot ${JSON.stringify(before)} → ${JSON.stringify(after)}`);}};
    store.set({live:world.device.live(),tracking:world.device.catalog()});
    // The owner as any subscriber sees it; the end of every run is compared with what the browser really received.
    if(this.api.storageOperationSubscribe)this.api.storageOperationSubscribe((now,previous)=>{
      const t=now.state+(now.phase?'/'+now.phase:'')+(now.reason?'/'+now.reason:'');if(this.transitions[this.transitions.length-1]!==t)this.transitions.push(t);world.log('  owner: '+this.ownerText(now));
      if(previous&&previous.state==='running'&&!(now.state==='running'&&now.serial===previous.serial)){const flow=this.flows.find(f=>f.serial===previous.serial);if(flow&&!flow.runEnded){flow.runEnded=true;flow.outcome=now.last&&now.serial===previous.serial?now.last.outcome:'?';if(flow.write&&!flow.write.clientSettled&&flow.write.stage==='transit')flow.write.stage='dropped';const expected=this.expected(flow);if(!expected.has(flow.outcome))world.violate(flow.outcome==='succeeded'?'I2':'I11',`run of flow ${flow.id} ${flow.kind} ended "${flow.outcome}", but the browser received ${flow.write?JSON.stringify(flow.write.clientResult||'no answer'):'no emitted write'}${flow.ownProgress?' and own progress '+flow.ownProgress:''} (allowed: ${[...expected].join(', ')})`);}}
    });
    if(world.l6)this.api.l6Subscribe(null);
    this.mountCurrent(false);
  }
  // ---- the Current model (R-244): Current is shown while the route is "projects" and the document visible. Each mount is
  // one library instance (libraryFollowsOwner on its page), its first paint from the list the store holds (the route
  // cache's entry) and the route's own list read (as swrMount does); a renderRoute() - also Reload - mounts Current anew,
  // a navigation away ends it. Current reads nothing else.
  mountCurrent(read=true){
    if(!this.world.current||this.routePath!=='projects'||this.hidden||!this.api.libraryFollowsOwner)return;const page=this.api.page(),end=new AbortController(),doc=this;
    if(this.current)this.current.end.abort();page.signal.addEventListener('abort',()=>end.abort(),{once:true});
    this.pagehid=false;const view=this.current={archive:false,cards:new Map(),signal:page.signal,tracking:this.api.store.state.tracking||{},end,paints:0,doubt:false,marks:0,mark(v){if(v&&!this.doubt)doc.currentNotes++;this.doubt=Boolean(v);this.marks++;}};
    this.world.log('  Current: mounted');this.api.setView(view);this.api.libraryFollowsOwner(view,end.signal);this.currentRender(view.tracking);if(read)this.api.mountRead();
  }
  currentAlive(){const c=this.current;return Boolean(c&&!c.end.signal.aborted&&!this.pagehid);}
  // One paint of Current, as renderProjectLibrary does it: the list, then the comparison with the live data.
  currentRender(tracking){const c=this.current;if(c&&!c.end.signal.aborted){c.tracking=tracking;c.paints++;if(this.api.libraryDoubt)this.api.libraryDoubt(c);this.world.log('  Current: shows active '+tracking.active_project_id+(c.doubt?' (not confirmed)':''));}}
  // renderRoute() ends the page instance (the router aborts its controller) and mounts the route anew.
  rendered(){if(this.world.current&&this.routePath==='projects'&&this.currentAlive()){this.api.navigate();this.mountCurrent();}}
  leaveCurrent(){if(this.current&&!this.current.end.signal.aborted){this.current.end.abort();this.world.log('  Current: left');}}
  // What the note must say for this list now (C5), or '' when it must be hidden.
  currentDoubt(c){if(this.routeFailed)return'the last list read failed';const live=this.api.store.state.live;if(!live)return'';const a=live.active_project||{},t=c.tracking,p=(t.projects||[]).find(x=>x.id===a.id)||{};
    if((a.id??null)!==(t.active_project_id??null))return`it shows active ${t.active_project_id}, the live data ${a.id}`;
    if(a.point_count!=null&&(a.point_count!==p.point_count||a.line_count!==p.line_count))return`it shows ${p.point_count}/${p.line_count} for ${a.id}, the live data ${a.point_count}/${a.line_count}`;return'';}
  ownerText(s){return s.state+(s.phase?'/'+s.phase:'')+(s.reason?'/'+s.reason:'')+(s.kind?' kind='+s.kind:'')+(s.last?' last='+s.last.kind+':'+s.last.outcome:'');}
  showFeedback(value,flow){
    this.feedback.push(Object.assign({at:this.world.now,flow},value));this.world.log(`notice ${value.key}/${value.kind}: ${value.text}`);
    for(const [pattern,action] of SUCCESS_CLAIMS)if(pattern.test(String(value.text))&&value.kind!=='critical'&&!(flow&&flow.ok.has(action)||flow&&action==='reactivate_archive'&&flow.ownProgress==='complete'))this.world.violate('I2',`success of ${action} claimed without the own answer: “${value.text}” (flow ${flow?flow.id+' '+flow.kind:'none'})`);
  }
  dismissFeedback(key){this.world.log('notice dismissed: '+key);this.feedback.push({at:this.world.now,key,kind:'dismissed',text:''});}
  l6(result){this.world.log('device page: '+result);this.l6Results=(this.l6Results||[]).concat(result);return result;}
  modal(options,flow){
    const doc=this,world=this.world;return new Promise(resolve=>{const signal=options.signal;if(signal&&signal.aborted){resolve(null);return;}
      if(flow&&(flow.page.signal.aborted||flow.pagehidden))world.violate('I9',`a dialog opened for an ended page: ${options.title} (flow ${flow.id} ${flow.kind})`);
      const entry={options,flow,open:true,title:options.title,kind:'modal'};doc.modals.push(entry);world.log('dialog opened: '+options.title);
      const closed=new AbortController();
      entry.answer=value=>{if(!entry.open)return false;entry.open=false;closed.abort();world.log(`dialog closed: ${options.title} → ${JSON.stringify(value)}`);if(value&&signal&&signal.aborted&&!world.modalIgnoresAbort)value=null;resolve(value);return true;};
      // The real modal closes with its signal; a kit sheet that would not is the worst case (modalIgnoresAbort).
      if(signal&&!world.modalIgnoresAbort)signal.addEventListener('abort',()=>entry.answer(null),{once:true,signal:closed.signal});});
  }
  sheet(options,flow){
    const doc=this,world=this.world;let resolve;const result=new Promise(r=>{resolve=r;}),entry={options,flow,open:true,title:options.title,kind:'sheet',result,update(patch){if(patch)Object.assign(options,patch);}};doc.modals.push(entry);world.log('sheet opened: '+options.title);
    const closed=new AbortController();
    entry.answer=value=>{if(!entry.open)return false;entry.open=false;closed.abort();world.log(`sheet closed: ${options.title} → ${JSON.stringify(value)}`);
      // The moment a choice of the project begins, as the user makes it: the new-project sheet confirmed with "activate now"
      // on (the switch is never toggled here: on unless disabled), the stakeout view's activation confirmed.
      // A new-project sheet confirmed after its page or its document ended starts no run (r5: the run is bound to both
      // from its tap), so it is no submit and no choice.
      if(value&&flow&&flow.kind==='create'&&!flow.page.signal.aborted&&!flow.pagehidden){flow.changesAtSubmit=doc.activeChanges;doc.lastCreateSubmit=flow.id;const toggle=(options.content||[]).find(c=>c&&c.options&&'checked' in c.options);if(toggle&&toggle.options.checked&&!toggle.options.disabled)doc.lastChoice=flow.id;}
      // The stakeout view's choice begins with its confirmed sheet: a sheet confirmed after a return from the back-forward
      // cache is a new user act, so an earlier pagehide no longer counts for this flow (the new-project run is stricter: it
      // is bound to the document from its tap).
      if(value&&flow&&flow.kind==='stakeout'&&/stakeout\.activate⟧/.test(String(options.title))){doc.lastChoice=flow.id;if(flow.pagehidden){flow.pagehidden=false;world.log('  (the stakeout choice begins now: an earlier pagehide no longer counts)');}}
      resolve(value);return true;};
    if(options.signal)options.signal.addEventListener('abort',()=>entry.answer(null),{once:true,signal:closed.signal});return entry;
  }
  // ---- the user and the shell
  tap(kind,fn){const w=this.world,flow={id:++w.flowId,kind,page:this.api.page(),ok:new Set(),storage:kind in KIND_ACTION},before=this.api.storageOperation?this.api.storageOperation().serial:0;this.flows.push(flow);if(kind==='activate')this.lastChoice=flow.id;
    flow.promise=als.run(flow,()=>{try{return Promise.resolve(fn()).then(value=>{flow.result=value;},error=>{flow.threw=error;w.log(`  flow ${flow.id} ${kind} threw: ${error&&error.message}`);});}catch(error){flow.threw=error;w.log(`  flow ${flow.id} ${kind} threw synchronously: ${error&&error.message}`);return Promise.resolve();}});
    if(flow.storage){const s=this.api.storageOperation();if(s.state==='running'&&s.serial>before)flow.serial=s.serial;}return flow;}
  navigate(routePath){this.world.log('navigate → '+(routePath||this.routePath));this.api.navigate();if(routePath)this.routePath=routePath;this.mountCurrent();}
  hide(){this.world.log('document hidden (the shell ends the page instance)');this.hidden=true;this.dom.dispatch('visibilitychange');this.api.navigate();}
  show(){this.world.log('document visible again (the shell renders the route anew)');this.hidden=false;this.dom.dispatch('visibilitychange');this.api.navigate();this.mountCurrent();}
  pagehide(){this.world.log('pagehide');for(const flow of this.flows)flow.pagehidden=true;this.pagehid=true;this.win.dispatch('pagehide');}
  dialog(title){return this.modals.filter(m=>m.open&&(!title||m.title===title)).pop();}
  picker(){return this.inputs.filter(i=>i.open).pop();}
  pickFile(file){const input=this.picker();if(!input)return false;input.open=false;input.files=[file];input.dispatch('change');return true;}
  cancelPicker(){const input=this.picker();if(!input)return false;input.open=false;input.dispatch('cancel');return true;}
  live(){this.api.store.set({live:Object.assign({},this.api.store.state.live||{},this.world.device.live())});if(this.watch&&this.watch.bootId!==this.world.device.bootId){this.watch=null;this.world.log('restart watch: the device is back (new boot id) - the hold ends');this.api.endRestartHold();}}
  // startRestartWatch stood in: the hold of the guided restart lasts until the restart is seen or the watch's deadline ends it.
  watchRestart(marker){const watch=this.watch={bootId:marker&&marker.boot_id};this.setTimeout(()=>{if(this.watch===watch){this.watch=null;this.world.log('restart watch: deadline - the hold ends');this.api.endRestartHold();}},this.api.backDeadline());}
  get restartHold(){return Boolean(this.api.restartHoldActive&&this.api.restartHoldActive());}
  catalog(){this.api.trackingFresh(this.world.device.catalog());}
  last(key='maintenance'){const list=this.feedback.filter(f=>f.key===key);return list.length?list[list.length-1]:null;}
  writes(){return this.world.requests.filter(r=>r.doc===this&&r.method!=='GET');}
}
const file=(name,text)=>({kind:'file',name,text:async()=>text});

// ------------------------------------------------------------------------------------------------------------- scenarios
// The plan's named sequences (probes.js) that belong to unit E0, unchanged; each registers itself and runs on demand.
const SCENARIOS=new Map();let MUTATION=null;
const mutation=()=>MUTATION;
function probe(id,title,options,body){SCENARIOS.set(id,{id,title,options,body});}
const X={id:'archive-x',project_id:'project-x',name:'Synthetic X',point_count:7,line_count:1},Y={id:'archive-y',project_id:'project-y',name:'Synthetic Y',point_count:2,line_count:0},PA={id:'project-a',name:'Synthetic run A',feature_count:12},PB={id:'project-b',name:'Synthetic run B',feature_count:3};
const state=w=>w.doc.api.storageOperation(),own=w=>w.doc.owner();
const posts=(w,action)=>w.requests.filter(r=>r.method==='POST'&&(!action||r.action===action)).length;
const catalogReads=w=>w.requests.filter(r=>r.method==='GET'&&r.path==='/api/tracking').length;
const progressReads=w=>w.requests.filter(r=>r.method==='GET'&&r.path.includes('view=progress')).length;
const lineReads=w=>w.requests.filter(r=>r.observation).length;
const shown=(w,key='maintenance')=>{const f=w.doc.last(key);return f?(f.kind==='dismissed'?'(notice dismissed)':f.kind+': '+f.text):'(nothing)';};
const told=w=>{const f=w.doc.feedback[w.doc.feedback.length-1];return f?f.kind+': '+f.text:'(nothing)';};
const claims=w=>w.doc.feedback.filter(f=>f.kind==='ok'&&/(reactivated|archived|verified)$|ui\.optimize_done|ui\.restore_done|ui\.archive_deleted/.test(f.text));
const brief=w=>{const writes=w.requests.filter(r=>r.method!=='GET').map(r=>`${r.action||r.path}${r.clientResult?'→'+(r.clientResult.kind==='status'?r.clientResult.status+(r.clientResult.code?' '+r.clientResult.code:''):r.clientResult.kind):' (open)'}`),last=w.doc.feedback.filter(f=>f.kind!=='dismissed').pop();return`writes [${writes.join(', ')||'none'}]; owner ${own(w)}; page: ${last?last.kind+' “'+last.text+'”':'nothing'}`;};
const ready=async w=>{await w.step('first observation after the document loaded',()=>{w.doc.api.storageOperationReconcile();});};
const find=(w,test)=>w.pending(typeof test==='string'?r=>r.action===test||r.path===test:test)[0];
const tapStep=(w,kind,label,fn)=>w.step(label,()=>{w.lastFlow=w.doc.tap(kind,fn);});
const confirm=(w,value=true,title)=>w.step(`answer the dialog${title?' “'+title+'”':''} with ${JSON.stringify(value)}`,()=>{const dialog=w.doc.dialog(title);if(!dialog)throw new Error('no dialog open'+(title?': '+title:''));dialog.answer(value);});
// ============================================================================================ r3 review, finding 13
probe('A1','capacity flow: the page ends while the list read is held; 60 s later',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');
  await tapStep(w,'capacity','tap “Manage projects” (capacity)',()=>d.api.chooseCapacityProject());
  t.ok('owned from the first step: running/asking kind=archive',state(w).state==='running'&&state(w).phase==='asking'&&state(w).kind==='archive',own(w));
  await w.step('navigate to the device page',()=>d.navigate('device'));
  t.ok('the asking run ended at once with its page',state(w).state==='idle'&&state(w).last.outcome==='cancelled',own(w));
  t.ok('the held list read was given up with it',w.pending(r=>r.path==='/api/tracking').length===0);
  await w.step('60 s pass',()=>w.advance(60000));
  t.ok('idle after 60 s; no dialog, no write',state(w).state==='idle'&&!d.dialog()&&posts(w)===0,own(w));
});
probe('A1b','capacity flow: the old chooser is confirmed after navigation (a dialog that ignores its signal)',{modalIgnoresAbort:true},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'capacity','tap “Manage projects” (capacity)',()=>d.api.chooseCapacityProject());
  const chooser=d.dialog('Choose project to archive');t.ok('the chooser is open and the run is asking',chooser&&state(w).phase==='asking',own(w));
  await w.step('navigate to the device page',()=>d.navigate('device'));
  t.ok('the owner is idle at once',state(w).state==='idle',own(w));
  await w.step('confirm the OLD chooser',()=>{chooser.answer({project_id:'project-a'});});
  await w.step('5 s pass',()=>w.advance(5000));
  t.ok('no archive_project POST',posts(w,'archive_project')===0);t.ok('no navigation to the measuring page',d.navigations.length===0,d.navigations.join(','));t.ok('no further dialog; owner idle',!d.dialog()&&state(w).state==='idle',own(w));
  t.ok('nothing was archived on the device',w.device.projects.some(p=>p.id==='project-a'));
});
probe('A2','capacity flow: pagehide while the list read is held; nothing opens afterwards',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');
  await tapStep(w,'capacity','tap “Manage projects” (capacity)',()=>d.api.chooseCapacityProject());
  await w.step('pagehide',()=>d.pagehide());
  t.ok('the asking run ended with the document',state(w).state==='idle'&&state(w).last.outcome==='cancelled',own(w));
  await w.step('10 s pass (page restored from the back-forward cache)',()=>w.advance(10000));
  t.ok('no dialog opened after pagehide, no write',!d.dialog()&&posts(w)===0);
});
probe('A2b','capacity flow without a candidate: the run has ended before the hint; the hint only on a living page',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.device.projects.forEach(p=>{p.feature_count=0;});
  await tapStep(w,'capacity','tap “Manage projects” (capacity)',()=>d.api.chooseCapacityProject());
  t.ok('the hint is shown and the owner is already idle (cancelled)',d.dialog('Manage projects')&&state(w).state==='idle'&&state(w).last.outcome==='cancelled',own(w));
  await w.step('navigate away',()=>d.navigate('device'));
  t.ok('the hint closed with its page',!d.dialog());t.ok('no write',posts(w)===0);
});
probe('A3','a confirmation stays unanswered and the document is hidden for good (pagehide)',{modalIgnoresAbort:true},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'compact','tap “Optimize storage”',()=>d.api.compactSurvey());const dialog=d.dialog();
  await w.step('pagehide',()=>d.pagehide());
  t.ok('not left in running/asking with an ended token',state(w).state==='idle'&&state(w).last.outcome==='cancelled',own(w));
  await w.step('the page returns from the back-forward cache and the old confirmation is accepted',()=>{dialog.answer(true);});
  await w.step('5 s pass',()=>w.advance(5000));
  t.ok('nothing is sent for the ended run',posts(w)===0);
  await tapStep(w,'compact','a new tap works',()=>d.api.compactSurvey());t.ok('a new run is asking',state(w).phase==='asking',own(w));
});
// ============================================================================================ r3 review, finding 14
probe('A4','reactivation: the own POST is refused (409 recording_active) while the project is already in the catalogue',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='reactivate_archive');
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('meanwhile: the project appears in the catalogue by other means and a recording starts',()=>{w.device.projects.push({id:'project-x',name:'Synthetic X',feature_count:7,point_count:7,line_count:1});w.device.recording=true;});
  await w.step('two progress rounds',()=>w.advance(1600));
  await w.step('the own POST reaches the device and is answered',()=>w.release(find(w,'reactivate_archive')));
  await w.step('5 s pass',()=>w.advance(5000));
  t.ok('ended refused, not succeeded',state(w).state==='idle'&&state(w).last.outcome==='refused',own(w));
  t.ok('the monitor read no catalogue',catalogReads(w)===0);t.ok('the page shows the firmware’s refusal',/Finish the active measurement/.test(shown(w)),shown(w));t.ok('no success is claimed',claims(w).length===0);
});
probe('A10','reactivation: a device restart is seen while the POST still waits for its token; then pagehide',{},async(w,t)=>{
  await ready(w);const d=w.doc;d.api.dropToken();w.hold(r=>r.path==='/api/session');
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('the device restarts; its next start lists the project',()=>{w.device.projects.push({id:'project-x',name:'Synthetic X',feature_count:7,point_count:7,line_count:1});w.device.restart();w.device.finishLoading();});
  await w.step('3 s pass',()=>w.advance(3000));
  t.ok('still running/sent: nothing is concluded before the token is there',state(w).state==='running'&&state(w).phase==='sent',own(w));
  await w.step('pagehide',()=>d.pagehide());
  await w.step('the token request is answered',()=>w.release(find(w,'/api/session')));
  await w.step('5 s pass',()=>w.advance(5000));
  t.ok('zero POSTs',posts(w)===0);t.ok('ended not_sent, never succeeded',state(w).state==='idle'&&state(w).last.outcome==='not_sent',own(w));t.ok('no success is claimed',claims(w).length===0);t.ok('no catalogue read',catalogReads(w)===0);
});
probe('A10b','reactivation: the session ended (401 on the token request)',{},async(w,t)=>{
  await ready(w);const d=w.doc;d.api.dropToken();
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));
  await w.step('the session ends on the device',()=>{w.device.session=false;});await confirm(w);
  await w.step('5 s pass',()=>w.advance(5000));
  t.ok('zero POSTs',posts(w)===0);t.ok('ended not_sent (the token request failed before anything was sent)',state(w).last&&state(w).last.outcome==='not_sent',own(w));
  t.ok('the transport leaves for the sign-in page',d.navigations.some(n=>n.startsWith('replace /?return=')),d.navigations.join(','));
});
// ============================================================================================ r3 review, finding 18
probe('A6','reactivation: the own progress stays “writing” and the POST stays open',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('the device verifies, then writes - and stops moving',()=>{w.device.step();w.device.step();});
  await w.step('120 s pass',()=>w.advance(120000));
  t.ok('after 120 s still the own run with its progress (it is alive: no verdict yet)',state(w).state==='running'&&/3\/7/.test(shown(w)),own(w)+' · '+shown(w));
  const before=progressReads(w);await w.step('another 500 s pass (800 rounds without movement are reached)',()=>w.advance(500000));
  t.ok('not running for ever: outcome unknown, and the lock is kept',state(w).state==='unknown',own(w));t.ok('the device still reports maintenance: “last observed running”',state(w).reason==='busy',own(w));
  t.ok('blocked with the running reason',/storage_running/.test(d.api.storageOperationBlocked()||''));t.note(`${progressReads(w)-before+ (before)} progress reads in total until the verdict`);
  await w.step('the device finishes after all; its late answer arrives',()=>{w.device.complete();});
  await w.step('10 s pass',()=>w.advance(10000));
  t.ok('released by an observation, outcome stays “unknown” (never succeeded)',state(w).state==='idle'&&state(w).last.outcome==='unknown',own(w));
  t.ok('one catalogue read, and the page words what it shows',catalogReads(w)===1&&/ui\.reactivation_already_active/.test(shown(w)),shown(w));t.ok('no “reactivated” is claimed',claims(w).length===0);
});
probe('A7','reactivation: another session reactivates the same archive (it stays “writing” for 120 s)',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await w.step('another session starts reactivating X',()=>{w.device.foreign('reactivate_archive','archive-x');w.device.step();w.device.step();});
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);await w.step('1 s pass',()=>w.advance(1000));
  t.ok('the own attempt is answered 409 storage_busy: unknown/busy within one round, nothing is followed',state(w).state==='unknown'&&state(w).reason==='busy'&&state(w).last.outcome==='busy',own(w));
  const reads=progressReads(w);await w.step('120 s pass',()=>w.advance(120000));
  t.ok('no progress polling of the other session’s run',progressReads(w)===reads,`${progressReads(w)-reads} progress reads in 120 s`);t.ok('the lock is kept while the device reports maintenance',state(w).state==='unknown'&&state(w).reason==='busy');
  t.ok('one observation per 5 s at most',lineReads(w)<=25,`${lineReads(w)} observations in 120 s`);
  await w.step('the other session’s run completes',()=>{w.device.complete();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('released by the observation; the own attempt stays “busy”, no success',state(w).state==='idle'&&state(w).last.outcome==='busy'&&claims(w).length===0,own(w));t.ok('the page still shows what the firmware answered to the own attempt, nothing else',/critical: Storage maintenance in progress/.test(shown(w)),shown(w));
});
probe('A9','reactivation: 24 failed progress reads (the POST was admitted, then the link broke)',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('the link breaks',()=>{w.down=true;});
  await w.step('25 s pass',()=>w.advance(25000));
  t.ok('the monitor ended “unknown” and the owner keeps the lock',state(w).state==='unknown'&&state(w).reason==='lost',own(w));t.ok('no catalogue read yet (nothing can be read)',catalogReads(w)===0);
  await w.step('the link is back; the device is still working',()=>{w.down=false;});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('the observation sees the maintenance: reason busy',state(w).reason==='busy',own(w));
  await w.step('the device completes; the answer of the POST arrives after the monitor gave up',()=>{w.device.complete();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('the late answer was delivered and changed nothing (I8)',w.lateAnswers===1&&state(w).last.outcome==='unknown',`${w.lateAnswers||0} late answer(s)`);
  t.ok('then exactly one catalogue read (the path the table promises)',catalogReads(w)===1,String(catalogReads(w)));t.ok('observation wording, outcome unknown',/ui\.reactivation_already_active/.test(shown(w))&&state(w).last.outcome==='unknown',shown(w));
});
probe('J1','reactivation: the device does not answer at all for 300 s',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  const release=w.hold(()=>true);await w.step('from now on nothing is answered',()=>{});
  await w.step('300 s pass',()=>w.advance(300000));
  t.ok('unknown the whole time, never idle, never succeeded',state(w).state==='unknown'&&!d.transitions.slice(d.transitions.indexOf('running/sent')).includes('idle'),d.transitions.join(' → '));
  t.ok('observations: one at a time, 5 s apart (each ran into its 5 s deadline)',lineReads(w)>=40&&lineReads(w)<=60,`${lineReads(w)} observations`);
  await w.step('the device answers again and completes',()=>{release();for(const r of w.pending())w.lose(r);w.device.complete();});
  await w.step('12 s pass',()=>w.advance(12000));
  t.ok('released by an observation, then one catalogue read',state(w).state==='idle'&&catalogReads(w)===1,own(w));
});
// ============================================================================================ r3 review, finding 15
probe('B1','the device page’s subscriber asks storageOperationBlocked() on every change while the device is busy',{l6:true},async(w,t)=>{
  await ready(w);const d=w.doc;
  await w.step('another session optimizes the storage',()=>{w.device.foreign('compact');});
  await tapStep(w,'compact','tap “Optimize storage”',()=>d.api.compactSurvey());await confirm(w);
  t.ok('409 storage_busy → unknown/busy',state(w).state==='unknown'&&state(w).reason==='busy',own(w));
  const at=lineReads(w);await w.step('50 presentation reads and 50 “check now” calls in the same instant',()=>{for(let i=0;i<50;i++){d.api.storageOperationBlocked();d.api.storageOperationReconcile();}});
  t.ok('none of them sent a request',lineReads(w)===at,`${lineReads(w)-at} extra`);
  await w.step('30 s pass (every observation is answered 503 storage_busy and notifies the subscriber)',()=>w.advance(30000));
  const starts=w.requests.filter(r=>r.observation).map(r=>r.at),gaps=starts.slice(1).map((v,i)=>v-starts[i]);
  t.ok('at most 7 observations in 30 s, never closer than 5 s',lineReads(w)-at<=7&&gaps.every(g=>g>=5000),`${lineReads(w)-at} in 30 s, smallest gap ${Math.min(...gaps)} ms`);
  t.ok('the subscriber shows the running reason',/storage_running/.test(d.l6Line||''),d.l6Line);
});
// ============================================================================================ r3 review, finding 17
probe('D1','the answer of a retired reactivation arrives after a newer state was accepted',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='reactivate_archive');
  await tapStep(w,'reactivate','tap “Reactivate” X (run A)',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('25 s pass: no own progress, the monitor gives up',()=>w.advance(25000));const postA=w.requests.find(r=>r.action==='reactivate_archive');
  await w.step('6 s pass',()=>w.advance(6000));t.ok('run A ended unknown and was released by an observation',state(w).state==='idle'&&state(w).last.outcome==='unknown',own(w));
  await w.step('newer state: another project becomes active (live data)',()=>{w.device.active='project-b';d.live();});
  const live=d.api.store.state.live,count=d.feedback.length;
  await w.step('A’s POST is answered late, with the old active project in tracking_live',()=>w.answer(postA,{status:200,json:{id:'project-x',tracking_live:{active_project:{id:'project-a',name:'Synthetic run A'}}}}));
  t.ok('the store still holds the newer active project',d.api.store.state.live===live&&live.active_project.id==='project-b',JSON.stringify(d.api.store.state.live.active_project));
  t.ok('no notice, owner unchanged',d.feedback.length===count&&state(w).state==='idle'&&state(w).last.outcome==='unknown',own(w));
});
// ============================================================================================ r3 review, finding 19
probe('F1','what the page shows for another session’s result, and for an observed result with a kept archive',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await w.step('another session reactivates X',()=>{w.device.foreign('reactivate_archive','archive-x');});
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);await w.step('1 s pass',()=>w.advance(1000));
  t.ok('own attempt: busy; the page shows the firmware’s refusal (no result of its own)',state(w).last.outcome==='busy'&&/critical: Storage maintenance in progress/.test(shown(w)),shown(w));
  await w.step('the other session’s run ends with cleanup pending',()=>{w.device.complete({cleanupPending:true});});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('released; nothing is claimed for the own attempt (neither “reactivated” nor a cleanup notice)',state(w).state==='idle'&&claims(w).length===0&&/critical: Storage maintenance in progress/.test(shown(w)),shown(w));
  // The own run of Y: answer lost, the device restarts and completes the installation, the archive stays listed.
  await tapStep(w,'reactivate','tap “Reactivate” Y',()=>d.api.reactivateArchive(Y));await confirm(w);await w.step('1 s pass',()=>w.advance(1000));
  await w.step('the own POST’s connection breaks; the device restarts; its start completes the installation and keeps the archive',()=>{const m=w.device.maintenance;w.device.apply(m,{cleanupPending:true});w.device.restart();return w.lose(w.requests.find(r=>r.action==='reactivate_archive'&&!r.clientSettled));});
  await w.step('30 s pass (the survey is loading; the progress cannot be read)',()=>w.advance(30000));
  t.ok('24 rounds without an own answer: unknown, and still unknown while the survey loads',state(w).state==='unknown'&&catalogReads(w)===0,own(w));
  await w.step('the survey is loaded',()=>{w.device.finishLoading();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('observed result through the common formatter: “already active, its archive has been kept”',/ui\.reactivation_already_retained/.test(shown(w)),shown(w));t.ok('outcome unknown, never succeeded; no “reactivated”',state(w).last.outcome==='unknown'&&claims(w).length===0,own(w));
});
// ============================================================================================ r3 review, finding 20
probe('I1','what the observation costs on a recording device',{},async(w,t)=>{
  const d=w.doc;w.device.recording=true;await ready(w);
  const observation=w.requests.find(r=>r.observation),body=JSON.stringify(observation.response.json);
  t.ok('the observation names a project and a line that cannot exist and limits the answer',/project_id=0/.test(observation.path)&&/line_id=0/.test(observation.path)&&/limit=1/.test(observation.path),observation.path);
  t.ok('answered 404 line_not_found from RAM, a short JSON error',observation.response.status===404&&body.length<120,`${observation.response.status}, ${body.length} bytes`);
  const ask=path=>{const req={stage:'transit',method:'GET',path};w.device.receive(req);return req.response;};
  const old=ask('/api/tracking/line');t.ok('for comparison, the read r3 used (no line named): the device returns the ACTIVE recording with 25 vertices',old.status===200&&old.json.vertices.length===25,`${old.status}, ${JSON.stringify(old.json).length} bytes`);
  w.device.checkpoint(true);const during=ask(observation.path);
  t.ok('during the automatic checkpoint: 503 storage_busy - while storage_operation.state is “idle” (the checkpoint guard writes no progress)',during.status===503&&during.json.error==='storage_busy'&&w.device.op.state==='idle',`${during.status} ${during.json.error}; storage_operation.state=${w.device.op.state}`);
  w.device.checkpoint(false);w.device.loaded=false;const loading=ask(observation.path);t.ok('while the survey loads: 503 survey_loading',loading.status===503&&loading.json.error==='survey_loading');
});
probe('I2','transport cleanup of the observation: nothing stays armed',{},async(w,t)=>{
  const d=w.doc;w.hold(r=>r.observation);
  await w.step('first observation',()=>{d.api.storageOperationReconcile();});
  await w.step('answered 200 with a body (cannot happen with this firmware; the worst case for the transport)',()=>w.answer(find(w,r=>r.observation),{status:200,json:{id:'line-0',vertices:[{number:1}]}}));
  t.ok('idle, and no timer is left',state(w).state==='idle'&&d.timers.length===0,`${d.timers.length} timer(s)`);
  await tapStep(w,'compact','make the owner unknown again: “Optimize”, answer lost',()=>d.api.compactSurvey());await confirm(w);
  await w.step('the POST’s connection breaks',()=>w.lose(w.requests.find(r=>r.action==='compact')));
  t.ok('unknown/lost; the last observation started 0 s ago, so the next one waits: none in flight, one timer (the owner’s)',state(w).state==='unknown'&&w.pending(r=>r.observation).length===0&&d.timers.length===1,`${own(w)}; ${d.timers.length} timer(s)`);
  await w.step('5 s pass',()=>w.advance(5000));t.ok('exactly one observation in flight, one timer (its deadline)',w.pending(r=>r.observation).length===1&&d.timers.length===1,`${d.timers.length} timer(s)`);
  await w.step('its 5 s deadline passes unanswered',()=>w.advance(5000));
  t.ok('given up by the browser, the next one started: again one in flight and one timer',w.pending(r=>r.observation).length===1&&d.timers.length===1&&lineReads(w)===3,`${w.pending(r=>r.observation).length} in flight, ${d.timers.length} timer(s), ${lineReads(w)} observations`);
  await w.step('the device has finished meanwhile; the observation is answered 404',()=>{w.device.complete();return w.release(find(w,r=>r.observation));});await w.step('the list read after it',()=>w.settle());
  t.ok('idle, and no timer is left',state(w).state==='idle'&&d.timers.length===0,`${d.timers.length} timer(s)`);
});
// ============================================================================================ r3 review, finding 21
probe('H1','the field-frame unit is the baseline: trackingAction is not E0’s, and verify sends nothing after pagehide',{},async(w,t)=>{
  const src40=fs.readFileSync(path.join(ROOT,'src/40-tracking-actions.js'),'utf8');
  t.ok('trackingAction is the field-frame unit’s (signature with signal; byte identity is its pin in tests/test_ui_protected_pins.py)',/^async function trackingAction\(action,values,timeout,signal\)/m.test(src40));
  await ready(w);const d=w.doc;d.api.dropToken();w.hold(r=>r.path==='/api/session');let result=null;
  await tapStep(w,'verify','tap “Verify” X',()=>d.api.verifyArchive(X,{onResult:value=>{result=value;}}));
  await w.step('pagehide while the token is fetched',()=>d.pagehide());await w.step('the token arrives',()=>w.release(find(w,'/api/session')));
  t.ok('no verify_archive POST',posts(w)===0);t.ok('ended not_sent → idle',state(w).state==='idle'&&state(w).last.outcome==='not_sent',own(w));
});
// ============================================================================================ r3 review, finding 22
probe('G1','NAMED LIMIT: an observation releases the lock before the device admits a still-open request',{late:true},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='reactivate_archive');
  await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);
  await w.step('31 s pass: the POST is still on its way, the monitor gives up, an observation sees no maintenance',()=>w.advance(31000));
  t.ok('the owner is idle (outcome unknown), the POST is still open',state(w).state==='idle'&&state(w).last.outcome==='unknown'&&w.pending(r=>r.action==='reactivate_archive').length===1,own(w));
  await w.step('only now the device admits the request',()=>{w.deliverLate(w.requests.find(r=>r.action==='reactivate_archive'));});
  t.ok('maintenance runs on the device; the owner cannot know',w.device.maintenanceActive()&&state(w).state==='idle');
  await tapStep(w,'restart','the device page: “Restart device”',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');
  t.ok('all three checks of the device page returned null and the restart went out',(d.l6Results||[]).some(r=>r.startsWith('sent')),(d.l6Results||[]).join(','));
  t.ok('the firmware accepted the restart during the maintenance (it does not refuse: #151)',w.device.restarts.length===1&&w.device.restarts[0].maintenance==='reactivate_archive',JSON.stringify(w.device.restarts.map(r=>r.maintenance)));
  t.note('This is the limit the plan names (section “Grenzen”): no client check can close it; only the firmware can (#151).');
});
// ============================================================================================ this revision's own
probe('K2','the device’s own checkpoint: “maintenance is running” where storage_operation.state says idle',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await w.step('the device starts its automatic checkpoint',()=>{w.device.checkpoint(true);});
  await tapStep(w,'compact','tap “Optimize storage”',()=>d.api.compactSurvey());await confirm(w);
  t.ok('409 storage_busy → unknown/busy',state(w).state==='unknown'&&state(w).reason==='busy',own(w));
  await w.step('12 s pass',()=>w.advance(12000));
  t.ok('still blocked: the observation is refused 503 while storage_operation.state is “idle”',state(w).state==='unknown'&&w.device.op.state==='idle',`owner ${own(w)}; storage_operation.state=${w.device.op.state}`);
  await w.step('the checkpoint ends',()=>{w.device.checkpoint(false);});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('released',state(w).state==='idle',own(w));
});
probe('K3','after a device restart: nothing is concluded while the survey loads; a start-up error releases',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'archive','“Archive” project A',()=>d.api.archiveProject(PA));await confirm(w);
  await w.step('the device restarts in the middle; the start completes the archive',()=>{w.device.restart({apply:true});return w.lose(w.requests.find(r=>r.action==='archive_project'));});
  await w.step('20 s pass, the survey is loading',()=>w.advance(20000));
  t.ok('unknown/lost while loading; no catalogue read yet',state(w).state==='unknown'&&catalogReads(w)===0,own(w));
  await w.step('the survey is loaded',()=>{w.device.finishLoading();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('released, one catalogue read, observation wording',state(w).state==='idle'&&catalogReads(w)===1&&/projects\.applied/.test(shown(w)),shown(w));t.ok('outcome unknown; “archived” is not claimed',state(w).last.outcome==='unknown'&&claims(w).length===0);
  // second half: the survey never loads
  await tapStep(w,'compact','“Optimize”',()=>d.api.compactSurvey());await confirm(w);
  await w.step('the device restarts and ends in a start-up error',()=>{w.device.restart();w.device.finishLoading(true);return w.lose(w.requests.find(r=>r.action==='compact'&&!r.clientSettled));});
  await w.step('12 s pass; the live data still says “loading”',()=>w.advance(12000));t.ok('still unknown',state(w).state==='unknown',own(w));
  await w.step('the live data reports the start-up error',()=>{d.live();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('released (no maintenance can run; the restart on the device page is possible again)',state(w).state==='idle'&&d.api.storageOperationBlocked()===null,own(w));t.ok('the list could not be read: the page says so',/projects\.check_failed/.test(shown(w)),shown(w));
});

// ============================================================================================ r2 review, N1: every entry
{const ENTRIES=[['restore',d=>d.api.restoreSurvey()],['compact',d=>d.api.compactSurvey()],['verify',(d,sink)=>d.api.verifyArchive(Y,{onResult:value=>{sink.text=value.text;}})],['archive',d=>d.api.archiveProject(PB)],['reactivate',d=>d.api.reactivateArchive(Y)],['delete_archive',d=>d.api.deleteArchive(Y)],['capacity',d=>d.api.chooseCapacityProject()]];
const HOLDERS=[
  ['asking (confirmation open)',async w=>{await tapStep(w,'compact','holder: “Optimize”',()=>w.doc.api.compactSurvey());}],
  ['asking (file picker open)',async w=>{await tapStep(w,'restore','holder: “Restore backup”',()=>w.doc.api.restoreSurvey());}],
  ['asking (capacity list read held)',async w=>{w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');await tapStep(w,'capacity','holder: capacity',()=>w.doc.api.chooseCapacityProject());}],
  ['sent (POST at the device)',async w=>{w.hold(r=>r.action==='delete_archive');await tapStep(w,'delete_archive','holder: “Delete archive” X',()=>w.doc.api.deleteArchive(X));await confirm(w,{confirm:'Synthetic X'});}],
  ['sent, after leaving the page',async w=>{w.hold(r=>r.action==='compact');await tapStep(w,'compact','holder: “Optimize”',()=>w.doc.api.compactSurvey());await confirm(w);await w.step('leave the page',()=>w.doc.navigate('device'));}],
  ['sent (reactivation monitor)',async w=>{await tapStep(w,'reactivate','holder: “Reactivate” X',()=>w.doc.api.reactivateArchive(X));await confirm(w);}],
  ['unknown/lost',async w=>{await tapStep(w,'compact','holder: “Optimize”',()=>w.doc.api.compactSurvey());await confirm(w);w.hold(r=>r.observation);await w.step('answer lost',()=>w.lose(w.requests.find(r=>r.action==='compact')));}],
  ['unknown/busy',async w=>{w.device.foreign('compact');await tapStep(w,'compact','holder: “Optimize”',()=>w.doc.api.compactSurvey());await confirm(w);}],
  ['unknown/reload',null]];
probe('N1',`every entry is refused while a run exists: ${HOLDERS.length} holders × ${ENTRIES.length} entries`,{},async(w0,t)=>{
  let combos=0;const rows=[],details=[];
  for(const [holder,setup] of HOLDERS){const cells=[];for(const [entry,start] of ENTRIES){combos++;
    const w=new World({tree:TAG+'U0',mutate:mutation(TAG+'U0')}),d=w.doc;
    if(setup){await ready(w);await setup(w);}else{w.hold(r=>r.observation);await w.step('document loaded; the first observation is held',()=>{d.api.storageOperationReconcile();});}
    const before={owner:own(w),posts:posts(w),dialogs:d.modals.length,pickers:d.inputs.length,catalog:catalogReads(w)},sink={};
    await w.step(`second entry: ${entry}`,()=>{d.tap(entry==='verify'?'verify':entry,()=>start(d,sink));});const said=(d.feedback[d.feedback.length-1]||{}).text;await w.step('1 s',()=>w.advance(1000));
    const reason=entry==='verify'?sink.text:said,expected=/unknown\/(lost|reload)/.test(before.owner)?/projects\.storage_unknown/:/projects\.storage_running/;
    const okRow=posts(w)===before.posts&&d.modals.length===before.dialogs&&d.inputs.length===before.pickers&&catalogReads(w)===before.catalog&&expected.test(reason||'')&&own(w)===before.owner&&!w.violations.length;
    cells.push(okRow?'ok':'FAIL');details.push(`${holder} × ${entry}: ${brief(w)}; told: ${reason}`);if(!okRow)t.ok(`${holder} × ${entry}`,false,`posts ${posts(w)-before.posts}, dialogs ${d.modals.length-before.dialogs}, pickers ${d.inputs.length-before.pickers}, reason ${reason}, owner ${before.owner} → ${own(w)}; ${w.violations.join(';')}`);}
    rows.push(`${holder.padEnd(34)} ${cells.join(' ')}`);}
  t.note(`columns: ${ENTRIES.map(e=>e[0]).join(' ')}`);for(const row of rows)t.note(row);for(const line of details)t.note(line);
  t.ok(`${combos} combinations: no POST, no dialog, no file picker, no list read, the reason is shown, the holder is unchanged`,rows.every(r=>!/FAIL/.test(r)));
  // the review's own example: archive deletion during a compaction
  await ready(w0);w0.hold(r=>r.action==='compact');await tapStep(w0,'compact','“Optimize” (held at the device)',()=>w0.doc.api.compactSurvey());await confirm(w0);
  await tapStep(w0,'delete_archive','“Delete archive” X during the compaction',()=>w0.doc.api.deleteArchive(X));
  t.ok('archive deletion during a compaction: refused before its confirmation, one POST in total; the holder’s running notice stays',posts(w0)===1&&!w0.doc.dialog()&&/storage_running/.test(told(w0))&&/running: .*ui\.optimizing_storage/.test(shown(w0)),told(w0)+' · '+shown(w0));
});}
// ============================================================================================ r2 review, N2: the monitor
{const CASES=[
  ['M1','own run: writing → complete, POST answered at the end',async(w,d)=>{await w.step('the device works',()=>{w.device.step();w.device.step();});await w.step('3 s',()=>w.advance(3000));await w.step('complete',()=>{w.device.complete();});},{outcome:'succeeded',shows:/reactivated$/,catalog:0}],
  ['M2','own run completes at once',async(w,d)=>{await w.step('complete',()=>{w.device.complete();});},{outcome:'succeeded',shows:/reactivated$/,catalog:0}],
  ['M2c','own run ends with cleanup pending',async(w,d)=>{await w.step('complete, cleanup pending',()=>{w.device.complete({cleanupPending:true});});},{outcome:'succeeded',shows:/ui\.reactivation_cleanup_pending/,catalog:0}],
  ['M3','own run fails (answer: 400)',async(w,d)=>{await w.step('fail',()=>{w.device.complete({fail:true});});},{outcome:'refused',shows:/critical: Synthetic verification error/,catalog:0}],
  ['M3p','own run fails; the answer is lost, the progress carries the own request_id',async(w,d)=>{await w.step('the POST’s connection breaks',()=>w.lose(w.requests.find(r=>r.action==='reactivate_archive')));await w.step('fail',()=>{w.device.complete({fail:true});});await w.step('2 s',()=>w.advance(2000));},{outcome:'refused',shows:/critical: Synthetic verification error/,catalog:0}],
  ['M1p','own run completes; the answer is lost, the progress carries the own request_id',async(w,d)=>{await w.step('the POST’s connection breaks',()=>w.lose(w.requests.find(r=>r.action==='reactivate_archive')));await w.step('complete',()=>{w.device.complete();});await w.step('2 s',()=>w.advance(2000));},{outcome:'succeeded',shows:/reactivated$/,catalog:0}],
  ['M4','409 storage_busy; another session reactivates THIS archive and completes',async(w,d)=>{await w.step('20 s',()=>w.advance(20000));await w.step('the other run completes',()=>{w.device.complete();});await w.step('6 s',()=>w.advance(6000));},{before:w=>{w.device.foreign('reactivate_archive','archive-x');},outcome:'busy',shows:/critical: Storage maintenance in progress/,catalog:0,noClaim:true}],
  ['M5','409 storage_busy; another archive is reactivated; the project is already listed',async(w,d)=>{await w.step('6 s',()=>w.advance(6000));},{before:w=>{w.device.projects.push({id:'project-x',name:'Synthetic X',feature_count:7});w.device.foreign('reactivate_archive','archive-y');},outcome:'busy',shows:/critical: Storage maintenance in progress/,catalog:0,noClaim:true,open:true}],
  ['M6','409 storage_busy from the automatic checkpoint; stale progress “compact/running” (rc20); project listed',async(w,d)=>{await w.step('12 s',()=>w.advance(12000));await w.step('the checkpoint ends',()=>{w.device.checkpoint(false);});await w.step('6 s',()=>w.advance(6000));},{before:w=>{Object.assign(w.device.op,{operation:'compact',state:'running'});w.device.projects.push({id:'project-x',name:'Synthetic X',feature_count:7});w.device.checkpoint(true);},outcome:'busy',shows:/critical: Storage maintenance in progress/,catalog:0,noClaim:true}],
  ['M7','POST stays on its way, no own progress ever; stale “compact/running”',async(w,d)=>{await w.step('31 s',()=>w.advance(31000));},{before:w=>{Object.assign(w.device.op,{operation:'compact',state:'running'});w.hold(r=>r.action==='reactivate_archive');},outcome:'unknown',shows:/projects\.not_applied/,catalog:1,noClaim:true}],
  ['M7b','as M7, and the project is already listed',async(w,d)=>{await w.step('31 s',()=>w.advance(31000));},{before:w=>{w.device.projects.push({id:'project-x',name:'Synthetic X',feature_count:7});w.hold(r=>r.action==='reactivate_archive');},outcome:'unknown',shows:/ui\.reactivation_already_retained/,catalog:1,noClaim:true}],
  ['M8','stale progress “reactivate_archive/running” of this archive; POST 409 recording_active',async(w,d)=>{await w.step('3 s',()=>w.advance(3000));},{before:w=>{Object.assign(w.device.op,{operation:'reactivate_archive',archive_id:'archive-x',state:'running',request_id:'request-old'});w.device.recording=true;},outcome:'refused',shows:/critical: Finish the active measurement/,catalog:0}],
  ['M9','POST lost; the device restarts and its start completes the installation',async(w,d)=>{await w.step('connection breaks, restart',()=>{w.device.restart({apply:true});return w.lose(w.requests.find(r=>r.action==='reactivate_archive'));});await w.step('8 s (loading)',()=>w.advance(8000));await w.step('loaded',()=>{w.device.finishLoading();});await w.step('6 s',()=>w.advance(6000));},{outcome:'unknown',shows:/ui\.reactivation_already_active/,catalog:1,noClaim:true}],
  ['M9n','as M9, but the start drops the installation',async(w,d)=>{await w.step('connection breaks, restart',()=>{w.device.restart({apply:false});return w.lose(w.requests.find(r=>r.action==='reactivate_archive'));});await w.step('loaded',()=>{w.device.finishLoading();});await w.step('31 s',()=>w.advance(31000));},{outcome:'unknown',shows:/projects\.not_applied/,catalog:1,noClaim:true}],
  ['L1','POST lost; nothing reachable for 150 s; afterwards the project is not listed',async(w,d)=>{await w.step('link down, the POST’s connection breaks',()=>{w.down=true;return w.lose(w.requests.find(r=>r.action==='reactivate_archive'));});await w.step('140 s',()=>w.advance(140000));const mid=own(w);await w.step('link back',()=>{w.down=false;w.device.complete({fail:true});});await w.step('12 s',()=>w.advance(12000));return mid;},{outcome:'unknown',shows:/projects\.not_applied/,catalog:1,noClaim:true,mid:/unknown\/lost/}],
  ['D1','pagehide during the baseline read',async(w,d)=>{await w.step('2 s',()=>w.advance(2000));},{before:w=>{w.hold(r=>r.path.includes('view=progress'));},during:async(w,d)=>{await w.step('pagehide',()=>d.pagehide());},outcome:'not_sent',posts:0,catalog:0}],
  ['D2','pagehide while the CSRF token is fetched',async(w,d)=>{await w.step('the token arrives',()=>w.release(find(w,'/api/session')));await w.step('2 s',()=>w.advance(2000));},{before:w=>{w.doc.api.dropToken();w.hold(r=>r.path==='/api/session');},during:async(w,d)=>{await w.step('pagehide',()=>d.pagehide());},outcome:'not_sent',posts:0,catalog:0}],
  ['D4','pagehide after the POST was sent; the own run completes',async(w,d)=>{await w.step('pagehide',()=>d.pagehide());await w.step('complete',()=>{w.device.complete();});},{outcome:'succeeded',shows:/reactivated$/,catalog:0}]];
probe('N2','the reactivation monitor, row by row (table “Monitor” of the plan)',{},async(w0,t)=>{
  for(const [name,title,run,x] of CASES){const w=new World({tree:TAG+'U0',mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);if(x.before)x.before(w);
    await tapStep(w,'reactivate','tap “Reactivate” X',()=>d.api.reactivateArchive(X));await confirm(w);if(x.during)await x.during(w,d);await w.step('1 s',()=>w.advance(1000));const mid=await run(w,d);await w.step('1 s',()=>w.advance(1000));
    const s=state(w),last=s.last||{},good=last.outcome===x.outcome&&(x.open?s.state==='unknown':s.state==='idle')&&(!x.shows||x.shows.test(shown(w)))&&catalogReads(w)===x.catalog&&(x.posts===undefined||posts(w)===x.posts)&&(!x.noClaim||claims(w).length===0)&&(!x.mid||x.mid.test(mid))&&!w.violations.length;
    t.note(`${name.padEnd(4)} ${title} → owner ${own(w)}; ${posts(w)} POST, ${progressReads(w)} progress, ${catalogReads(w)} catalogue, ${lineReads(w)} observation(s); page: ${shown(w)}`);
    t.ok(`${name}: outcome ${x.outcome}${x.noClaim?', no success claimed':''}`,good,good?'':`owner ${own(w)}; page ${shown(w)}; catalogue ${catalogReads(w)}; ${w.violations.join(';')}`);}
});}
// ============================================================================================ r2 review, N3: busy
probe('N3','409 storage_busy keeps the lock until an observation; a deadline; the late answer',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.device.foreign('compact');
  await tapStep(w,'compact','“Optimize” while another session optimizes',()=>d.api.compactSurvey());await confirm(w);
  await w.step('12 s pass',()=>w.advance(12000));
  t.ok('A: blocked for 12 s with the running reason (restart on the device page stays refused)',state(w).state==='unknown'&&/storage_running/.test(d.api.storageOperationBlocked()||''),own(w));
  await w.step('the other run ends',()=>{w.device.complete();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('A: released only by the observation',state(w).state==='idle'&&d.api.storageOperationBlocked()===null,own(w));
  // C: the 300 s deadline of a maintenance write, then the device's late completion
  await tapStep(w,'compact','“Optimize” (the device takes longer than the 300 s deadline)',()=>d.api.compactSurvey());await confirm(w);
  await w.step('301 s pass',()=>w.advance(301000));
  t.ok('C: deadline → unknown, and the observation says “running”',state(w).state==='unknown'&&state(w).reason==='busy',own(w));
  await w.step('the device completes after all',()=>{w.device.complete();});await w.step('6 s pass',()=>w.advance(6000));
  t.ok('C: released; “ended without confirming” (no success)',state(w).state==='idle'&&/projects\.storage_ended/.test(shown(w))&&claims(w).length===0,shown(w));
});
probe('N3B','NAMED LIMIT (N3-B): the observation comes before the device admits the open request; the lock returns with the next attempt',{late:true},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='compact');
  await tapStep(w,'compact','“Optimize”',()=>d.api.compactSurvey());await confirm(w);
  await w.step('the browser loses the connection of the POST (it is still on its way to the device)',()=>w.lose(w.requests.find(r=>r.action==='compact')));
  await w.step('6 s pass',()=>w.advance(6000));t.ok('unknown, then released by an observation that saw no maintenance',state(w).state==='idle'&&state(w).last.outcome==='unknown',own(w));
  await w.step('only now the device admits the compaction',()=>{w.deliverLate(w.requests.find(r=>r.action==='compact'));});
  await tapStep(w,'verify','the next own attempt: “Verify” X',()=>d.api.verifyArchive(X,{onResult:()=>{}}));
  t.ok('answered 409 storage_busy: the lock is back',state(w).state==='unknown'&&state(w).reason==='busy',own(w));
});
// ============================================================================================ r2 review, N4: the picker
probe('N4','the file picker has one settlement',{},async(w0,t)=>{
  const CASES=[['cancel event',async(w,d)=>{
    await w.step('cancel',()=>{d.cancelPicker();});
    t.ok('native dismissal gives the user a next step',d.feedback.some(item=>/projects\.restore_picker_dismissed/.test(item.text)));
  },'cancelled'],
    ['app cancellation when no picker event arrives',async(w,d)=>{
      await w.step('focus returns',()=>{d.win.dispatch('focus');});
      await w.step('12 s',()=>w.advance(12000));
      t.ok('focus alone keeps the picker and its explicit cancel action',state(w).phase==='asking'&&d.picker().isConnected);
      const notice=d.feedback.find(item=>item.key==='restore-file');
      await w.step('cancel in the app',()=>notice.actions[0].run());
    },'cancelled'],
    ['navigation',async(w,d)=>{await w.step('navigate',()=>d.navigate('device'));},'cancelled'],
    ['pagehide',async(w,d)=>{await w.step('pagehide',()=>d.pagehide());},'cancelled'],
    ['Android file after the old focus deadline',async(w,d)=>{await w.step('focus',()=>{d.win.dispatch('focus');});await w.step('12 s',()=>w.advance(12000));await w.step('file',()=>{d.pickFile(file('synthetic.ndjson','{"record":"header"}'));});},'asking'],
    ['file before focus',async(w,d)=>{await w.step('file',()=>{d.pickFile(file('synthetic.ndjson','{"record":"header"}'));});await w.step('focus',()=>{d.win.dispatch('focus');});await w.step('2 s',()=>w.advance(2000));},'asking'],
    ['leaving while the file is read',async(w,d)=>{let done;const text=new Promise(r=>{done=r;});await w.step('file',()=>{d.pickFile({kind:'file',name:'synthetic.ndjson',text:()=>text});});await w.step('navigate',()=>d.navigate('device'));await w.step('file read ends',()=>{done('{"record":"header"}');});},'cancelled']];
  for(const [name,run,end] of CASES){const w=new World({tree:TAG+'U0',mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);
    await tapStep(w,'restore','“Restore backup”',()=>d.api.restoreSurvey());const input=d.inputs[0];t.ok(`${name}: attached and owned from the picker`,state(w).phase==='asking'&&input.isConnected);await run(w,d);
    const s=state(w),good=(end==='asking'?s.phase==='asking'&&Boolean(d.dialog('Restore survey backup')):s.state==='idle'&&s.last.outcome==='cancelled'&&!d.dialog())&&!input.isConnected&&input.count()===0&&d.win.count('focus')===0&&d.timers.length===0&&posts(w)===0&&!w.violations.length;
    t.note(`${name}: ${brief(w)}`);
    t.ok(`${name}: ${end==='asking'?'the confirmation follows':'cancelled → idle'}; 0 listeners, 0 timers`,good,`${own(w)}; listeners ${input.count()}+${d.win.count('focus')}; timers ${d.timers.length}; ${w.violations.join(';')}`);
    if(end!=='asking'){input.files=[file('late.ndjson','{"record":"header"}')];input.dispatch('change');await drain();t.ok(`${name}: a late file event starts nothing`,state(w).state==='idle'&&!d.dialog()&&posts(w)===0);}
    else{await confirm(w,true,'Restore survey backup');await w.step('the device restores',()=>{w.device.complete();});t.ok(`${name}: one import POST, succeeded`,posts(w)===1&&state(w).last.outcome==='succeeded'&&/ui\.restore_done/.test(shown(w)),shown(w));}}
});
// ============================================================================================ r2 review, N5: after "unknown"
probe('N5','after an unconfirmed run: the observation, then one list read, worded as an observation',{},async(w,t)=>{
  await ready(w);const d=w.doc;
  await tapStep(w,'archive','“Archive” project A (no library page is shown)',()=>d.api.archiveProject(PA));await confirm(w);
  await w.step('the answer is lost',()=>w.lose(w.requests.find(r=>r.action==='archive_project')));
  t.ok('“not confirmed, checking” at once',state(w).state==='unknown'&&/projects\.storage_unknown/.test(shown(w)),shown(w));
  await w.step('11 s pass (two observations are refused 503)',()=>w.advance(11000));t.ok('reason busy, no list read yet',state(w).reason==='busy'&&catalogReads(w)===0,own(w));
  await w.step('the device completes',()=>{w.device.complete();});await w.step('6 s',()=>w.advance(6000));
  t.ok('archive: the list shows the change - said as an observation, not as “archived”',/projects\.applied/.test(shown(w))&&claims(w).length===0&&state(w).last.outcome==='unknown',shown(w));
  // not applied
  await tapStep(w,'delete_archive','“Delete archive” X',()=>d.api.deleteArchive(X));await confirm(w,{confirm:'Synthetic X'});
  await w.step('the answer is lost and the deletion fails on the device',()=>{w.device.complete({fail:true});return w.lose(w.requests.find(r=>r.action==='delete_archive'));});await w.step('6 s',()=>w.advance(6000));
  t.ok('delete: the list does not show the change',/projects\.not_applied/.test(shown(w)),shown(w));
  // restore lost: cached data is dropped
  await tapStep(w,'restore','“Restore backup”',()=>d.api.restoreSurvey());await w.step('file',()=>{d.pickFile(file('synthetic.json','{"kind":"survey_backup","projects":[]}'));});await confirm(w,true,'Restore survey backup');
  const forgets=w.lines.filter(l=>/forgetTrackingCache/.test(l)).length;
  await w.step('the answer is lost; the device completes',()=>{w.device.complete();return w.lose(w.requests.find(r=>r.action==='restore'&&!r.clientSettled));});await w.step('6 s',()=>w.advance(6000));
  t.ok('restore: cache dropped, “ended without confirming its result”',w.lines.filter(l=>/forgetTrackingCache/.test(l)).length>forgets&&/projects\.storage_ended/.test(shown(w)),shown(w));
  // an older list read after a newer run began
  await tapStep(w,'compact','“Optimize” (run A)',()=>d.api.compactSurvey());await confirm(w);w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');
  await w.step('A’s answer is lost; the device completes',()=>{w.device.complete();return w.lose(w.requests.find(r=>r.action==='compact'&&!r.clientSettled));});await w.step('6 s',()=>w.advance(6000));
  t.ok('A released; its list read is held',state(w).state==='idle'&&w.pending(r=>r.path==='/api/tracking').length===1,own(w));
  w.hold(r=>r.action==='verify_archive');await tapStep(w,'verify','“Verify” Y (run B) begins',()=>d.api.verifyArchive(Y,{onResult:()=>{}}));const count=d.feedback.length;
  await w.step('A’s list read arrives',()=>w.release(find(w,r=>r.path==='/api/tracking'&&r.method==='GET')));
  t.ok('A’s read shows nothing over the newer run',d.feedback.length===count&&state(w).kind==='verify',shown(w));
  await w.step('B reaches the device and completes',()=>{w.holds.length=0;w.deliver(find(w,'verify_archive'));w.device.complete();return w.settle();});
  // failed observations and a hidden document
  await tapStep(w,'compact','“Optimize” (run C)',()=>d.api.compactSurvey());await confirm(w);
  await w.step('C’s answer is lost; the link is down',()=>{w.down=true;w.device.complete();return w.lose(w.requests.find(r=>r.action==='compact'&&!r.clientSettled));});
  await w.step('16 s pass',()=>w.advance(16000));t.ok('unknown/lost while nothing can be observed',state(w).state==='unknown'&&state(w).reason==='lost',own(w));
  const reads=lineReads(w);await w.step('the document is hidden; link back',()=>{d.hide();w.down=false;});await w.step('30 s pass',()=>w.advance(30000));
  t.ok('no observation while the document is hidden',lineReads(w)===reads&&state(w).state==='unknown',`${lineReads(w)-reads} observation(s)`);
  await w.step('visible again',()=>d.show());await w.step('1 s',()=>w.advance(1000));
  t.ok('one observation on return, released',lineReads(w)===reads+1&&state(w).state==='idle',own(w));
});
// ============================================================================================ r2 review, N7: verify
probe('N7','verify hands its error to the owner unfiltered',{},async(w0,t)=>{
  const CASES=[['pagehide while the token is fetched',async(w,d)=>{d.api.dropToken();w.hold(r=>r.path==='/api/session');},async(w,d)=>{await w.step('pagehide',()=>d.pagehide());await w.step('token',()=>w.release(find(w,'/api/session')));},s=>s.state==='idle'&&s.last.outcome==='not_sent',0],
    ['session ended (401 on the token request)',async(w,d)=>{d.api.dropToken();w.device.session=false;},null,s=>s.state==='unknown'&&s.reason==='lost',0],
    ['409 recording_active',async(w,d)=>{w.device.recording=true;},null,s=>s.state==='idle'&&s.last.outcome==='refused',1],
    ['409 storage_busy',async(w,d)=>{w.device.foreign('compact');},null,s=>s.state==='unknown'&&s.reason==='busy',1],
    ['the archive file is missing (404 archive_not_found)',async(w,d)=>{w.device.archives=w.device.archives.filter(a=>a.id!=='archive-x');},null,s=>s.state==='idle'&&s.last.outcome==='refused',1],
    ['the answer is lost',async(w,d)=>{w.hold(r=>r.action==='verify_archive'||r.observation);},async(w,d)=>{await w.step('lost',()=>w.lose(w.requests.find(r=>r.action==='verify_archive')));},s=>s.state==='unknown'&&s.reason==='lost',1]];
  for(const [name,before,after,expect,count] of CASES){const w=new World({tree:TAG+'U0',mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);await before(w,d);let seen=null;
    await tapStep(w,'verify','“Verify” X',()=>d.api.verifyArchive(X,{onResult:value=>{seen=value;}}));if(after)await after(w,d);await w.step('1 s',()=>w.advance(1000));
    t.note(`${name}: ${brief(w)}`);
    t.ok(`${name}: owner ${own(w)}; ${posts(w,'verify_archive')} POST; the row shows ${seen?seen.state+' “'+seen.text+'”':'nothing'}`,expect(state(w))&&posts(w,'verify_archive')===count&&!w.violations.length,w.violations.join(';'));}
  const w=new World({tree:TAG+'U0',mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);w.hold(r=>r.action==='verify_archive');const sheet=new AbortController();let painted=0;
  await tapStep(w,'verify','“Verify” X from a sheet',()=>d.api.verifyArchive(X,{signal:sheet.signal,onResult:()=>{painted++;}}));
  await w.step('the sheet closes before the answer',()=>{sheet.abort();});await w.step('the device answers',()=>{w.deliver(find(w,'verify_archive'));w.device.complete();return w.settle();});
  t.ok('sheet closed before the answer: the run still ends (succeeded), nothing is painted',state(w).state==='idle'&&state(w).last.outcome==='succeeded'&&painted===0,own(w));
});
// ============================================================================================ the contract's cases
probe('CONTRACT','the contract’s cases: leave and re-enter, answer before/after leaving, reload, older results, the restart check',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='compact');
  await tapStep(w,'compact','“Optimize” (held at the device)',()=>d.api.compactSurvey());
  t.ok('restart check while asking: refused',d.api.storageOperationBlocked()!==null);await confirm(w);
  await w.step('the POST reaches the device',()=>{w.deliver(find(w,'compact'));});
  await w.step('leave the page',()=>d.navigate('device'));t.ok('leaving neither cancels nor orphans a sent run',state(w).state==='running'&&state(w).phase==='sent'&&d.api.storageOperationBlocked()!==null,own(w));
  await w.step('re-enter',()=>d.navigate('projects'));t.ok('the page shown later sees the same run',state(w).state==='running'&&state(w).kind==='compact');
  const renders=w.lines.filter(l=>/renderRoute/.test(l)).length;await w.step('the answer arrives after leaving',()=>{w.device.complete();return w.settle();});
  t.ok('succeeded; the ended page instance is not re-rendered',state(w).last.outcome==='succeeded'&&w.lines.filter(l=>/renderRoute/.test(l)).length===renders,own(w));
  // older token
  const begun=d.api.storageOperationBegin('verify','archive-x');d.api.storageOperationSent(begun.token);d.api.storageOperationEnd(begun.token,'succeeded');const newer=d.api.storageOperationBegin('compact',null);
  t.ok('an older token changes nothing: Sent and End are refused',d.api.storageOperationSent(begun.token)===false&&d.api.storageOperationEnd(begun.token,'refused')===false&&state(w).serial===newer.token.serial&&state(w).phase==='asking');
  d.api.storageOperationEnd(newer.token,'cancelled');
  // reload during a run
  w.hold(r=>r.action==='delete_archive');await tapStep(w,'delete_archive','“Delete archive” X (held at the device)',()=>d.api.deleteArchive(X));await confirm(w,{confirm:'Synthetic X'});await w.step('it reaches the device',()=>{w.deliver(find(w,'delete_archive'));});
  await w.step('RELOAD',()=>{w.open();});const d2=w.doc;
  t.ok('the new document starts unknown/reload and refuses every entry and the restart',state(w).state==='unknown'&&state(w).reason==='reload'&&/storage_unknown/.test(d2.api.storageOperationBlocked()||''),own(w));
  await w.step('1 s',()=>w.advance(1000));t.ok('the observation finds the maintenance: busy',state(w).reason==='busy',own(w));
  await tapStep(w,'compact','“Optimize” in the new document',()=>d2.api.compactSurvey());t.ok('refused with the running reason, no dialog',!d2.dialog()&&/storage_running/.test(told(w)),told(w));
  await w.step('the device completes',()=>{w.device.complete();});await w.step('6 s',()=>w.advance(6000));
  t.ok('released by the observation',state(w).state==='idle'&&d2.api.storageOperationBlocked()===null,own(w));
});
probe('TABLE','the classification table (trackingWriteUncertain and storageOutcome), row by row',{},async(w,t)=>{
  const a=w.doc.api,E=(props,name)=>Object.assign(name?new w.doc.context.TypeError('x'):new w.doc.context.Error('x'),props),rows=[
    ['network error',E({},true),{journal:true,maint:true,del:true,owner:'unknown'}],['TimeoutError',Object.assign(E({}),{name:'TimeoutError'}),{journal:true,maint:true,del:true,owner:'unknown'}],
    ['500',E({status:500}),{journal:true,maint:true,del:true,owner:'unknown'}],['W0 notEmitted',Object.assign(E({notEmitted:true}),{name:'AbortError'}),{journal:false,maint:false,del:false,owner:'not_sent'}],
    ['unmarked AbortError (401)',Object.assign(E({}),{name:'AbortError'}),{journal:true,maint:true,del:true,owner:'unknown'}],['409 storage_busy',E({status:409,code:'storage_busy'}),{journal:false,maint:false,del:false,owner:'busy'}],
    ['507 storage_reserve',E({status:507,code:'storage_reserve'}),{journal:false,maint:false,del:false,owner:'refused'}],['507 tracking_storage_failed',E({status:507,code:'tracking_storage_failed'}),{journal:true,maint:true,del:false,owner:null}],
    ['409 recording_active',E({status:409,code:'recording_active'}),{journal:false,maint:false,del:false,owner:'refused'}],['503 survey_loading',E({status:503,code:'survey_loading'}),{journal:false,maint:false,del:false,owner:'refused'}],
    ['local refusal (plain Error, no status)',E({}),{journal:false,maint:false,del:false,owner:'refused'}],['reactivationFailed',E({reactivationFailed:true}),{owner:'refused'}],['reactivationUnknown',E({reactivationUnknown:true}),{owner:'unknown'}]];
  for(const [name,error,x] of rows){const got={journal:a.trackingWriteUncertain('create_project',error),maint:a.trackingWriteUncertain('compact',error),del:a.trackingWriteUncertain('delete_archive',error),owner:a.storageOutcome('compact',error)};
    const good=['journal','maint','del'].every(k=>x[k]===undefined||x[k]===got[k])&&(x.owner===null?a.storageOutcome('compact',error)==='unknown'&&a.storageOutcome('delete_archive',error)==='refused':got.owner===x.owner);
    t.ok(`${name}: uncertain journal/maintenance/delete_archive = ${got.journal}/${got.maint}/${got.del}; owner outcome ${x.owner===null?'unknown (delete_archive: refused)':got.owner}`,good);}
  t.ok('there is no error that ends a run “succeeded”',rows.every(r=>a.storageOutcome('compact',r[1])!=='succeeded'));
});

// ============================================================================================ r4 review (findings 23-26), r5
const sessionOf=kind=>r=>r.path==='/api/session'&&r.flow&&r.flow.kind===kind;
// finding 24: the guided restart's hold and the storage entries, with the PRODUCTION requestRestart (VK on and off)
for(const vk of [true,false]){
probe(`U24-full-token${vk?'':'-noVK'}`,`r4 review 24: Restart confirmed, its POST waits for its token (hold active); the retained capacity notice is tapped${vk?'':' (requestRestart without unit VK)'}`,{vk},async(w,t)=>{
  await ready(w);const d=w.doc;d.api.dropToken();w.hold(sessionOf('restart'));
  await tapStep(w,'restart','the device page: “Restart device”',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');await w.step('the live and access reads answer',()=>w.advance(10));
  t.ok('the hold is active; the restart POST waits for its token',d.restartHold&&posts(w,null)===0&&w.pending(sessionOf('restart')).length===1,own(w));
  await tapStep(w,'capacity','tap “Manage projects” on the retained capacity notice',()=>d.api.chooseCapacityProject());
  const chooser=d.dialog('Choose project to archive');if(chooser)await confirm(w,{project_id:'project-b'},'Choose project to archive');await w.step('1 s',()=>w.advance(1000));
  t.ok('no storage run begins during the hold: no chooser, no archive_project, the reason is shown',!chooser&&posts(w,'archive_project')===0&&/restart_pending/.test(told(w)),`${told(w)}; device maintenance: ${w.device.maintenance?w.device.maintenance.action:'none'}`);
  w.holds.length=0;await w.step('the restart’s token arrives; the restart goes out',()=>w.release(w.pending(sessionOf('restart'))[0]));await w.step('1 s',()=>w.advance(1000));
  t.ok('the device accepted the restart, with no own maintenance running',w.device.restarts.length===1&&!w.device.restarts[0].own,JSON.stringify(w.device.restarts.map(r=>({maintenance:r.maintenance,own:r.own}))));
  await w.step('the device is back (live packet)',()=>{w.device.finishLoading();d.live();});t.ok('the hold has ended',!d.restartHold);
  t.note(brief(w));
});
probe(`U24-full-transit${vk?'':'-noVK'}`,`r4 review 24: the restart POST is already on its way (hold active); the retained capacity notice is tapped${vk?'':' (requestRestart without unit VK)'}`,{vk},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.path==='/api/reboot');
  await tapStep(w,'restart','the device page: “Restart device”',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');await w.step('the live and access reads and the token answer',()=>w.advance(10));
  t.ok('the hold is active; the restart POST is in transit',d.restartHold&&w.pending(r=>r.path==='/api/reboot').length===1,own(w));
  await tapStep(w,'capacity','tap “Manage projects” on the retained capacity notice',()=>d.api.chooseCapacityProject());
  const chooser=d.dialog('Choose project to archive');if(chooser)await confirm(w,{project_id:'project-b'},'Choose project to archive');await w.step('1 s',()=>w.advance(1000));
  t.ok('no storage run begins during the hold: no chooser, no archive_project, the reason is shown',!chooser&&posts(w,'archive_project')===0&&/restart_pending/.test(told(w)),`${told(w)}; device maintenance: ${w.device.maintenance?w.device.maintenance.action:'none'}`);
  w.holds.length=0;await w.step('the restart reaches the device and is answered',()=>w.release(w.pending(r=>r.path==='/api/reboot')[0]));await w.step('1 s',()=>w.advance(1000));
  t.ok('the device accepted the restart, with no own maintenance running',w.device.restarts.length===1&&!w.device.restarts[0].own,JSON.stringify(w.device.restarts.map(r=>({maintenance:r.maintenance,own:r.own}))));
  t.note(brief(w));
});
}
// finding 24, the other side: the owner's checks still let the restart out (no blanket check in storageOperationBlocked),
// and a storage run that is sent refuses the restart in requestRestart before its hold (R-181 b: not sent, no hold).
probe('U24-send','r4 review 24: storageOperationBlocked() inside send after the hold began: idle → the restart goes; a sent storage run → refused, nothing sent',{},async(w0,t)=>{
  {const w=new World({mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);await tapStep(w,'restart','“Restart device”, owner idle',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');await w.step('1 s',()=>w.advance(1000));
    t.ok('idle: the restart is sent and accepted (the hold does not refuse its own restart)',w.device.restarts.length===1&&(d.l6Results||[]).some(r=>r.startsWith('sent')),(d.l6Results||[]).join(','));t.ok('idle: no invariant violated',!w.violations.length,w.violations.join(' ; '));}
  {const w=new World({mutate:mutation(TAG+'U0')}),d=w.doc;await ready(w);w.hold(r=>r.action==='compact'||r.path==='/api/ui/live'&&r.flow&&r.flow.kind==='restart');
    await tapStep(w,'restart','“Restart device”, owner idle; its live read is held',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');
    await tapStep(w,'compact','“Optimize” while the restart reads live (no hold yet)',()=>d.api.compactSurvey());await confirm(w,true,'Optimize recording storage');await w.step('the compact reaches the device',()=>{w.deliver(find(w,'compact'));});
    t.ok('the storage run is sent; the restart has not begun its hold',state(w).phase==='sent'&&!d.restartHold,own(w));
    await w.step('the restart’s live read arrives',()=>w.release(w.pending(r=>r.path==='/api/ui/live')[0]));await w.step('1 s',()=>w.advance(1000));
    t.ok('refused before sending (R-181 b: requestRestart asks the owner before the hold): no restart POST, “not sent”, no hold',posts(w,null)===1&&!w.requests.some(r=>r.path==='/api/reboot')&&(d.l6Results||[]).includes('not sent')&&!d.restartHold,(d.l6Results||[]).join(','));
    w.holds.length=0;w.device.complete();await w.step('settle',()=>w.settle());t.ok('sent storage run: no invariant violated',!w.violations.length,w.violations.join(' ; '));}
});
// R-181 b (R-299): the connections page's Apply asks the storage owner in requestRestart, after its last await and right
// before the hold - like the device page's restart and restore, an own restart during an own storage run is I12.
const results=w=>(w.doc.l6Results||[]).join(','),applyPosts=w=>w.requests.filter(r=>r.path==='/api/config/apply').length,isApplyLive=r=>r.path==='/api/ui/live'&&r.flow&&r.flow.kind==='apply';
const archiveSent=async(w,t,label)=>{const d=w.doc;await tapStep(w,'archive','“Archive” project B',()=>d.api.archiveProject(PB));await confirm(w,true,'Archive project');await w.step('the archiving reaches the device and runs',()=>{w.deliver(find(w,'archive_project'));});
  t.ok(label,state(w).phase==='sent'&&w.device.maintenance&&w.device.maintenance.action==='archive_project',own(w));};
const applyRefused=(w,t,reason)=>{const d=w.doc;t.ok(`refused before sending: no apply POST, no restart, “not sent” with the owner’s ${reason}, no hold`,applyPosts(w)===0&&!w.device.restarts.length&&(d.l6Results||[]).some(r=>new RegExp('^apply not_sent: .*'+reason).test(r))&&!d.restartHold,results(w));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));};
probe('U29','R-181 b: “Apply” on the connections page while an own archiving is sent',{},async(w,t)=>{
  await ready(w);const d=w.doc;await archiveSent(w,t,'the own run is sent, the device maintains');const before=JSON.stringify(state(w));
  await tapStep(w,'apply','the connections page: “Apply”',()=>d.api.l7Apply());await confirm(w,true,'Apply now');await w.step('1 s',()=>w.advance(1000));
  applyRefused(w,t,'storage_running');t.ok('the owner is unchanged',JSON.stringify(state(w))===before,own(w));
});
probe('U29-DIALOG','R-181 b: an own archiving begins and is sent while Apply’s dialog is open',{},async(w,t)=>{
  await ready(w);const d=w.doc;await tapStep(w,'apply','the connections page: “Apply”; its dialog stays open',()=>d.api.l7Apply());
  await archiveSent(w,t,'the own run is sent while Apply’s dialog is open');t.ok('Apply’s dialog is still open',Boolean(d.dialog('Apply now')));
  await confirm(w,true,'Apply now');await w.step('1 s',()=>w.advance(1000));applyRefused(w,t,'storage_running');
});
probe('U29-READ','R-181 b: Apply confirmed, its live read held; an own archiving is sent; then the live read arrives',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(isApplyLive);
  await tapStep(w,'apply','the connections page: “Apply”',()=>d.api.l7Apply());await confirm(w,true,'Apply now');await w.step('10 ms',()=>w.advance(10));
  t.ok('Apply reads live (held); no hold yet',w.pending(isApplyLive).length===1&&!d.restartHold,own(w));
  await archiveSent(w,t,'the own run is sent while Apply reads live');
  w.holds.length=0;await w.step('Apply’s live read arrives',()=>w.release(w.pending(isApplyLive)[0]));await w.step('1 s',()=>w.advance(1000));
  applyRefused(w,t,'storage_running');
});
probe('U29-UNKNOWN','R-181 b: a fresh document whose observation fails: Apply is refused as unknown after one probe; observed idle, Apply again is sent',{},async(w,t)=>{
  const d=w.doc,probes=()=>w.requests.filter(r=>r.observation);w.hold(r=>r.observation);
  t.ok('a new document starts unknown/reload',state(w).state==='unknown'&&state(w).reason==='reload',own(w));
  await tapStep(w,'apply','the connections page: “Apply”',()=>d.api.l7Apply());await confirm(w,true,'Apply now');await w.step('10 ms',()=>w.advance(10));
  t.ok('the warm-up asks the device once, beside the live read',probes().length===1,`${probes().length} observations`);
  await w.step('the observation is answered 500',()=>w.release(probes()[0],{status:500,json:{error:'synthetic',message:'synthetic'}}));await w.step('1 s',()=>w.advance(1000));
  applyRefused(w,t,'storage_unknown');t.ok('exactly one observation',probes().length===1,`${probes().length} observations`);
  w.holds.length=0;await w.step('5 s: the next observation is answered (404)',()=>w.advance(5000));t.ok('observed idle',state(w).state==='idle',own(w));
  await tapStep(w,'apply','“Apply again”',()=>d.api.l7Apply());await confirm(w,true,'Apply now');await w.step('1 s',()=>w.advance(1000));
  t.ok('Apply again is sent and accepted',applyPosts(w)===1&&w.device.restarts.length===1&&(d.l6Results||[]).some(r=>/^apply sent/.test(r)),results(w));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('U29-IDLE','R-181 b: “Apply” with the owner idle is sent',{},async(w,t)=>{
  await ready(w);const d=w.doc;await tapStep(w,'apply','the connections page: “Apply”',()=>d.api.l7Apply());await confirm(w,true,'Apply now');await w.step('1 s',()=>w.advance(1000));
  t.ok('sent and accepted, no own maintenance running',applyPosts(w)===1&&w.device.restarts.length===1&&!w.device.restarts[0].own&&(d.l6Results||[]).some(r=>/^apply sent/.test(r)),results(w));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});


// ======================================================================= the owner alone (plan Task 0.1, no entry used)
const KINDS=['compact','restore','verify','archive','reactivate','delete_archive'];
const listeners=signal=>require('events').getEventListeners(signal,'abort').length;
const direct=(w,label,fn)=>w.step(label,fn);
probe('O-RELOAD','reload: unknown/reload until one observation decides (404 idle, 503 storage_busy busy, survey_loading and failures change nothing)',{},async(w,t)=>{
  const d=w.doc;t.ok('a new document starts unknown/reload',state(w).state==='unknown'&&state(w).reason==='reload',own(w));
  let a,b;w.hold(r=>r.observation);await direct(w,'two calls in the same instant',()=>{a=d.api.storageOperationReconcile();b=d.api.storageOperationReconcile();});
  const sent=w.requests.filter(r=>r.observation);t.ok('they share one request, exactly the observation of a line that cannot exist',sent.length===1&&a===b&&sent[0].method==='GET'&&sent[0].path==='/api/tracking/line?project_id=0&line_id=0&limit=1',sent.map(r=>r.label).join(', '));
  w.holds.length=0;await direct(w,'the device answers',()=>w.release(sent[0]));t.ok('404 line_not_found → idle',state(w).state==='idle'&&sent[0].clientResult.status===404,own(w));
  const fresh=async(label,prepare,expect)=>{const v=new World({mutate:MUTATION}),e=v.doc;prepare(v,e);await v.step('observe',()=>{e.api.storageOperationReconcile();});await v.step('6 s',()=>v.advance(5999));const s=e.api.storageOperation();t.ok(label,expect(s,v),e.owner()+' · '+v.requests.filter(r=>r.observation).map(r=>r.clientResult&&(r.clientResult.status||r.clientResult.kind)).join(','));if(v.violations.length)t.ok(label+': no invariant violated',false,v.violations.join(' ; '));};
  await fresh('503 storage_busy → unknown/busy',v=>{v.device.foreign('compact');},s=>s.state==='unknown'&&s.reason==='busy');
  await fresh('503 survey_loading → unchanged (unknown/reload)',v=>{v.device.restart();},s=>s.state==='unknown'&&s.reason==='reload');
  await fresh('503 survey_loading with a start-up error in the live data → idle',(v,e)=>{v.device.restart();v.device.finishLoading(true);e.live();},s=>s.state==='idle');
  await fresh('network error → unchanged',v=>{v.down=true;},s=>s.state==='unknown'&&s.reason==='reload');
  await fresh('no answer within the 5 s deadline → unchanged',v=>{v.hold(r=>r.observation);},(s,v)=>s.state==='unknown'&&s.reason==='reload'&&v.requests.find(r=>r.observation).clientResult.kind==='abort');
});
probe('O-SPACING','the observation is single and spaced whoever asks; none while hidden',{l6:true},async(w,t)=>{
  const d=w.doc;await direct(w,'another session optimizes the storage',()=>{w.device.foreign('compact');});await ready(w);
  t.ok('busy observed',state(w).state==='unknown'&&state(w).reason==='busy',own(w));
  const at=lineReads(w);await direct(w,'50 × storageOperationBlocked() and 50 × storageOperationReconcile() in the same instant',()=>{for(let i=0;i<50;i++){d.api.storageOperationBlocked();d.api.storageOperationReconcile();}});
  t.ok('no extra request',lineReads(w)===at,`${lineReads(w)-at} extra`);
  await direct(w,'30 s of 503 storage_busy; the device page subscriber asks storageOperationBlocked() on every change',()=>w.advance(30000));
  const starts=w.requests.filter(r=>r.observation).map(r=>r.at),gaps=starts.slice(1).map((v,i)=>v-starts[i]);
  t.ok('at most 7 observations in 30 s, never closer than 5 000 ms',lineReads(w)-at<=7&&gaps.every(g=>g>=5000),`${lineReads(w)-at} in 30 s, smallest gap ${Math.min(...gaps)} ms`);
  t.ok('the subscriber shows the running reason',/storage_running/.test(d.l6Line||''),d.l6Line);
  await direct(w,'the document is hidden',()=>d.hide());const hidden=lineReads(w);await direct(w,'30 s hidden',()=>w.advance(30000));
  t.ok('no observation while hidden',lineReads(w)===hidden,`${lineReads(w)-hidden} while hidden`);
  await direct(w,'visible again',()=>d.show());t.ok('exactly one observation after visibilitychange',lineReads(w)===hidden+1,`${lineReads(w)-hidden}`);
  await direct(w,'the device finishes',()=>{w.device.complete();});await direct(w,'6 s',()=>w.advance(6000));t.ok('released',state(w).state==='idle',own(w));
});
probe('O-ARMED','the observation leaves nothing armed (200 with a body, 404, deadline)',{},async(w,t)=>{
  const d=w.doc;w.hold(r=>r.observation);await direct(w,'first observation',()=>{d.api.storageOperationReconcile();});
  await direct(w,'answered 200 with a body',()=>w.answer(find(w,r=>r.observation),{status:200,json:{id:'line-0',vertices:[{number:1}]}}));
  t.ok('idle, no timer left',state(w).state==='idle'&&d.timers.length===0,`${d.timers.length} timer(s)`);
  let token;await direct(w,'a run ends without its answer',()=>{token=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(token);d.api.storageOperationEnd(token,'unknown');});
  t.ok('unknown/lost; the next observation waits for its spacing: none in flight, one timer (the owner’s)',state(w).state==='unknown'&&state(w).reason==='lost'&&w.pending(r=>r.observation).length===0&&d.timers.length===1,`${own(w)}; ${d.timers.length} timer(s)`);
  await direct(w,'5 s',()=>w.advance(5000));t.ok('one observation in flight, one timer (its deadline)',w.pending(r=>r.observation).length===1&&d.timers.length===1,`${d.timers.length} timer(s)`);
  await direct(w,'its deadline passes',()=>w.advance(5000));t.ok('given up, the next one started: one in flight, one timer',w.pending(r=>r.observation).length===1&&d.timers.length===1&&lineReads(w)===3,`${d.timers.length} timer(s), ${lineReads(w)} observations`);
  await direct(w,'answered 404',()=>w.release(find(w,r=>r.observation)));t.ok('idle, no timer left',state(w).state==='idle'&&d.timers.length===0,`${d.timers.length} timer(s)`);
});
probe('O-PAIRS','a second begin is refused for every pair of kinds, while asking, sent and unknown (reload, lost, busy)',{},async(w,t)=>{
  const d=w.doc;w.hold(r=>r.observation);let refusals=0,wrong=[];
  const tryAll=(label,pattern)=>{const before=JSON.stringify(state(w));for(const kind of KINDS){const r=d.api.storageOperationBegin(kind,'subject');if(r.refused&&!r.token&&pattern.test(r.refused)&&JSON.stringify(state(w))===before)refusals++;else wrong.push(`${label}/${kind}: ${JSON.stringify(r.refused||'token')}`);}};
  await direct(w,'unknown/reload',()=>tryAll('reload',/projects\.storage_unknown/));
  w.holds.length=0;await ready(w);w.hold(r=>r.observation);
  for(const holder of KINDS)for(const phase of ['asking','sent']){await direct(w,`${holder} ${phase}`,()=>{const token=d.api.storageOperationBegin(holder,'h').token;if(phase==='sent')d.api.storageOperationSent(token);tryAll(`${holder}/${phase}`,/projects\.storage_running/);d.api.storageOperationEnd(token,'succeeded');});}
  for(const [reason,outcome,pattern] of [['lost','unknown',/projects\.storage_unknown/],['busy','busy',/projects\.storage_running/]]){await direct(w,'unknown/'+reason,()=>{const token=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(token);d.api.storageOperationEnd(token,outcome);tryAll(reason,pattern);});w.holds.length=0;await direct(w,'observed free',()=>w.advance(6000));w.hold(r=>r.observation);}
  t.ok('every begin refused with the dictionary reason and the holder unchanged (6 × 12 + 6 × 3)',refusals===90&&!wrong.length,`${refusals} refusals; wrong: ${wrong.slice(0,4).join(' | ')}`);
  t.ok('nothing was written',posts(w,null)===0);
});
probe('O-END','how a run ends: succeeded / refused / not_sent / cancelled / busy / unknown',{},async(w,t)=>{
  const d=w.doc;await ready(w);w.hold(r=>r.observation);
  for(const outcome of ['succeeded','refused','not_sent']){await direct(w,outcome,()=>{const token=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(token);const ended=d.api.storageOperationEnd(token,outcome),s=state(w);t.ok(`${outcome} → idle with last.outcome ${outcome}, signal ended`,ended&&s.state==='idle'&&s.last.outcome===outcome&&token.signal.aborted,own(w));});}
  await direct(w,'cancelled while asking',()=>{const token=d.api.storageOperationBegin('verify','a').token;const ended=d.api.storageOperationEnd(token,'cancelled');t.ok('cancelled in asking → idle',ended&&state(w).state==='idle'&&state(w).last.outcome==='cancelled'&&token.signal.aborted,own(w));});
  await direct(w,'cancelled after sending',()=>{const token=d.api.storageOperationBegin('verify','a').token;d.api.storageOperationSent(token);const ended=d.api.storageOperationEnd(token,'cancelled');t.ok('cancelled in sent → false, still running/sent, signal alive',!ended&&state(w).state==='running'&&state(w).phase==='sent'&&!token.signal.aborted,own(w));d.api.storageOperationEnd(token,'busy');t.ok('busy → unknown/busy, signal ended',state(w).state==='unknown'&&state(w).reason==='busy'&&token.signal.aborted&&state(w).last.outcome==='busy',own(w));});
  w.holds.length=0;await direct(w,'observed free',()=>w.advance(6000));t.ok('after busy, an observation frees it without a list read',state(w).state==='idle'&&catalogReads(w)===0,own(w));
  await direct(w,'unknown with a check',()=>{const token=d.api.storageOperationBegin('archive','project-b').token;d.api.storageOperationSent(token);d.api.storageOperationEnd(token,'unknown',()=>({kind:'warn',text:'synthetic check'}));t.ok('unknown → unknown/lost, signal ended',state(w).state==='unknown'&&state(w).reason==='lost'&&token.signal.aborted&&state(w).last.outcome==='unknown',own(w));});
  await direct(w,'6 s',()=>w.advance(6000));await direct(w,'settle',()=>w.settle());t.ok('the check is kept: after the observation one list read and its finding',state(w).state==='idle'&&state(w).last.outcome==='unknown'&&catalogReads(w)===1&&shown(w)==='warn: synthetic check',`${own(w)} · ${shown(w)}`);
});
probe('O-PAGE','an asking run ends with its page and with pagehide; a sent run only loses its signal',{},async(w,t)=>{
  const d=w.doc;await ready(w);
  const begin=()=>{const page=d.api.page().signal,token=d.api.storageOperationBegin('compact',null).token;return{page,token};};
  const clean=(label,page)=>t.ok(label+': no listener left on the page and the window',listeners(page)===0&&d.win.count('pagehide')===0,`${listeners(page)} page, ${d.win.count('pagehide')} window`);
  await direct(w,'asking, the page ends',()=>{const {page,token}=begin();d.navigate();t.ok('asking + page ends → idle/cancelled at once, signal ended',state(w).state==='idle'&&state(w).last.outcome==='cancelled'&&token.signal.aborted,own(w));clean('page',page);});
  await direct(w,'asking, pagehide',()=>{const {page,token}=begin();d.pagehide();t.ok('asking + pagehide → idle/cancelled, signal ended',state(w).state==='idle'&&state(w).last.outcome==='cancelled'&&token.signal.aborted,own(w));clean('pagehide',page);});
  await direct(w,'sent, the page ends',()=>{const {page,token}=begin();d.api.storageOperationSent(token);d.navigate();t.ok('sent + page ends → still running/sent, signal ended',state(w).state==='running'&&state(w).phase==='sent'&&token.signal.aborted,own(w));d.api.storageOperationEnd(token,'not_sent');clean('sent/page',page);});
  await direct(w,'sent, pagehide',()=>{const {page,token}=begin();d.api.storageOperationSent(token);d.pagehide();t.ok('sent + pagehide → still running/sent, signal ended',state(w).state==='running'&&state(w).phase==='sent'&&token.signal.aborted,own(w));d.api.storageOperationEnd(token,'succeeded');clean('sent/pagehide',page);});
  await direct(w,'begin on a page that has already ended',()=>{const page=d.api.page();page.abort();const r=d.api.storageOperationBegin('compact',null);t.ok('begin on an ended page → cancelled in the same step',r.token&&r.token.signal.aborted&&state(w).state==='idle'&&state(w).last.outcome==='cancelled',own(w));clean('ended page',page.signal);d.navigate();});
});
probe('O-OLDER','an older token changes nothing',{},async(w,t)=>{
  const d=w.doc;await ready(w);
  await direct(w,'A ends, B begins, A’s token is used again',()=>{const a=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(a);d.api.storageOperationEnd(a,'succeeded');const b=d.api.storageOperationBegin('verify','x').token,before=JSON.stringify(state(w));
    t.ok('Sent(old) and End(old) → false, the newer run unchanged',d.api.storageOperationSent(a)===false&&d.api.storageOperationEnd(a,'unknown')===false&&d.api.storageOperationEnd(a,'cancelled')===false&&JSON.stringify(state(w))===before&&!b.signal.aborted,own(w));d.api.storageOperationEnd(b,'cancelled');});
});
for(const vk of [true,false])probe(`O-HOLD${vk?'':'-noVK'}`,'no storage run begins during the restart hold (its POST waits for its token, then is in transit); after the hold, it does',{vk},async(w,t)=>{
  await ready(w);const d=w.doc;d.api.dropToken();w.hold(sessionOf('restart'));w.hold(r=>r.path==='/api/reboot');
  const tryAll=label=>{const before=JSON.stringify(state(w)),results=KINDS.map(kind=>d.api.storageOperationBegin(kind,'s'));t.ok(label+': every kind refused with projects.restart_pending, owner unchanged, nothing sent',results.every(r=>r.refused&&/projects\.restart_pending/.test(r.refused))&&JSON.stringify(state(w))===before&&posts(w,'compact')+posts(w,'archive_project')===0,results.map(r=>r.refused||'token').join(' | '));};
  await tapStep(w,'restart','the device page: “Restart device”',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');await direct(w,'the live and access reads answer',()=>w.advance(10));
  t.ok('the hold is active; the restart POST waits for its token',d.restartHold&&w.pending(sessionOf('restart')).length===1,own(w));tryAll('token wait');
  await direct(w,'the token arrives; the restart POST is in transit',()=>w.release(w.pending(sessionOf('restart'))[0]));await direct(w,'10 ms',()=>w.advance(10));
  t.ok('the hold is active; the restart POST is in transit',d.restartHold&&w.pending(r=>r.path==='/api/reboot').length===1,own(w));tryAll('in transit');
  await direct(w,'the hold ends',()=>{d.api.endRestartHold();});const after=d.api.storageOperationBegin('compact',null);t.ok('after the hold: a token',Boolean(after.token)&&state(w).state==='running',own(w));d.api.storageOperationEnd(after.token,'cancelled');
});
probe('O-SEND','the restart asks storageOperationBlocked() before its hold: idle → the restart goes; a sent storage run → refused, not sent',{},async(w0,t)=>{
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await direct(w,'the hold is active and the owner idle',()=>{});
    await tapStep(w,'restart','“Restart device”, owner idle',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');await direct(w,'1 s',()=>w.advance(1000));
    t.ok('idle: storageOperationBlocked() is null during the hold and the restart is sent',w.device.restarts.length===1&&(d.l6Results||[]).some(r=>r.startsWith('sent')),(d.l6Results||[]).join(','));t.ok('idle: no invariant violated',!w.violations.length,w.violations.join(' ; '));}
  for(const vk of [true,false]){const w=new World({mutate:MUTATION,vk}),d=w.doc;await ready(w);w.hold(r=>r.path==='/api/ui/live'&&r.flow&&r.flow.kind==='restart');let token;
    await tapStep(w,'restart','“Restart device”, owner idle; its live read is held',()=>d.api.l6Destructive('/api/reboot','Restart device'));await confirm(w,true,'Restart device');
    await direct(w,'a storage run begins and is sent while the restart reads live (no hold yet)',()=>{token=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(token);});
    t.ok('the storage run is sent; no hold yet',state(w).phase==='sent'&&!d.restartHold,own(w));
    await direct(w,'the restart’s live read arrives',()=>w.release(w.pending(r=>r.path==='/api/ui/live')[0]));await direct(w,'1 s',()=>w.advance(1000));
    // R-181 b: requestRestart asks the owner before the hold, so the send function is never called (with and without VK).
    t.ok('requestRestart refuses before the send function: no restart POST, “not sent”, no hold',!w.requests.some(r=>r.path==='/api/reboot')&&!(d.l6Results||[]).some(r=>/refused in the send function/.test(r))&&(d.l6Results||[]).includes('not sent')&&!d.restartHold,(d.l6Results||[]).join(','));
    d.api.storageOperationEnd(token,'succeeded');t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));}
});
probe('O-SETTLED','after an unknown run: one list read and its finding; never over a newer run; read failure; no read without a check',{},async(w0,t)=>{
  const end=(d,outcome,check)=>{const token=d.api.storageOperationBegin('archive','project-b').token;d.api.storageOperationSent(token);d.api.storageOperationEnd(token,outcome,check);};
  const check=()=>({kind:'warn',text:'synthetic check'});
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);const forgets=()=>w.lines.filter(l=>/forgetTrackingCache\(\)/.test(l)).length,f0=forgets();
    await direct(w,'unknown with a check',()=>end(d,'unknown',check));await direct(w,'6 s',()=>w.advance(6000));await direct(w,'settle',()=>w.settle());
    t.ok('observation 404 → cache forgotten, exactly one GET /api/tracking, the check shown',state(w).state==='idle'&&forgets()>f0&&catalogReads(w)===1&&shown(w)==='warn: synthetic check',`${forgets()-f0} forget, ${catalogReads(w)} reads, ${shown(w)}`);}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');
    await direct(w,'unknown with a check',()=>end(d,'unknown',check));await direct(w,'6 s',()=>w.advance(6000));
    t.ok('the list read is held',w.pending(r=>r.path==='/api/tracking').length===1);let newer;await direct(w,'a newer run begins',()=>{newer=d.api.storageOperationBegin('compact',null).token;});
    w.holds.length=0;await direct(w,'the older list read arrives',()=>w.settle());t.ok('no notice of the older run',!d.feedback.some(f=>f.text==='synthetic check'),shown(w));d.api.storageOperationEnd(newer,'cancelled');}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');
    await direct(w,'unknown with a check',()=>end(d,'unknown',check));await direct(w,'6 s',()=>w.advance(6000));
    await direct(w,'the list read fails',()=>w.answer(find(w,r=>r.path==='/api/tracking'),{status:500,json:{error:'synthetic',message:'synthetic'}}));t.ok('read failure → projects.check_failed',/projects\.check_failed/.test(shown(w)),shown(w));}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);t.ok('reload: no list read',catalogReads(w)===0);
    await direct(w,'busy',()=>end(d,'busy',check));await direct(w,'6 s',()=>w.advance(6000));t.ok('busy: released without a list read',state(w).state==='idle'&&catalogReads(w)===0,own(w));}
});
probe('O-BUSY','busy keeps the lock until an observation answers 404 (also for the automatic checkpoint)',{},async(w0,t)=>{
  for(const source of ['another session','the automatic checkpoint']){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);
    await direct(w,source+' maintains',()=>{if(source==='another session')w.device.foreign('compact');else w.device.checkpoint(true);});
    await direct(w,'the own attempt was answered 409 storage_busy',()=>{const token=d.api.storageOperationBegin('compact',null).token;d.api.storageOperationSent(token);d.api.storageOperationEnd(token,'busy');});
    const blocked=[];for(let i=0;i<12;i++){await direct(w,'1 s',()=>w.advance(1000));blocked.push(d.api.storageOperationBlocked());}
    t.ok(`${source}: 12 s of 503 → storageOperationBlocked() names the running reason throughout`,blocked.every(b=>/projects\.storage_running/.test(b||''))&&w.device.op.state===(source==='another session'?'running':'idle'),`${blocked.filter(b=>!b).length} free; storage_operation.state ${w.device.op.state}`);
    await direct(w,'the maintenance ends',()=>{if(source==='another session')w.device.complete();else w.device.checkpoint(false);});await direct(w,'6 s',()=>w.advance(6000));
    t.ok(`${source}: null only after the observation answered 404`,d.api.storageOperationBlocked()===null&&state(w).last.outcome==='busy',own(w));t.ok(`${source}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});

// ================================================ restore, optimize and verify are owned from their first step (Task 0.2)
const NDJSON=()=>file('synthetic.ndjson','{"record":"header"}'),JSONBACKUP=()=>file('synthetic.json','{"projects":[]}');
const restoreWith=async(w,source)=>{await tapStep(w,'restore','“Restore backup”',()=>w.doc.api.restoreSurvey());await w.step('pick a file',()=>{w.doc.pickFile(source);});await confirm(w,true,'Restore survey backup');};
const compactRun=async w=>{await tapStep(w,'compact','“Optimize”',()=>w.doc.api.compactSurvey());await confirm(w,true,'Optimize recording storage');};
probe('E-ASK','every wait before sending takes the token signal: an open confirmation closes with its page',{},async(w,t)=>{
  const d=w.doc;await ready(w);
  await tapStep(w,'compact','“Optimize”',()=>d.api.compactSurvey());await w.step('the page ends',()=>d.navigate('device'));
  t.ok('optimize: the confirmation closed, idle/cancelled, nothing sent',!d.dialog()&&state(w).state==='idle'&&state(w).last.outcome==='cancelled'&&posts(w)===0,own(w));
  await tapStep(w,'restore','“Restore backup”',()=>d.api.restoreSurvey());await w.step('pick a file',()=>{d.pickFile(NDJSON());});
  t.ok('restore: the confirmation is open',Boolean(d.dialog('Restore survey backup'))&&state(w).phase==='asking',own(w));await w.step('pagehide',()=>d.pagehide());
  t.ok('restore: the confirmation closed, idle/cancelled, nothing sent',!d.dialog()&&state(w).state==='idle'&&state(w).last.outcome==='cancelled'&&posts(w)===0,own(w));
});
probe('E-RC','restore and optimize run through the owner: one at a time, own answer only, unknown, busy, not sent',{},async(w0,t)=>{
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);
    await tapStep(w,'compact','holder: “Optimize” (confirmation open)',()=>d.api.compactSurvey());
    await tapStep(w,'restore','second entry: “Restore backup”',()=>d.api.restoreSurvey());
    const refusal=d.feedback[d.feedback.length-1];t.ok('confirmation open: restore refused (no picker, no second dialog), its reason a notice of its own that expires',d.inputs.length===0&&d.modals.length===1&&refusal&&refusal.key!=='maintenance'&&refusal.kind==='warn'&&refusal.ttl>0&&/projects\.storage_running/.test(refusal.text),JSON.stringify(refusal));
    w.hold(r=>r.action==='compact');await confirm(w,true,'Optimize recording storage');
    await tapStep(w,'compact','second entry: “Optimize” while the first is sent',()=>d.api.compactSurvey());
    t.ok('sent: the second optimize is refused, no dialog; the holder’s running notice stays',d.modals.length===1&&shown(w).startsWith('running: ')&&/projects\.storage_running/.test(told(w)),`${shown(w)} · ${told(w)}`);
    w.holds.length=0;await w.step('the POST reaches the device',()=>w.settle());await w.step('the device completes',()=>{w.device.complete();});await w.step('settle',()=>w.settle());
    t.ok('own answer: succeeded, “optimized”',state(w).state==='idle'&&state(w).last.outcome==='succeeded'&&/ui\.optimize_done/.test(shown(w))&&posts(w,'compact')===1,shown(w));}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);
    await tapStep(w,'restore','holder: “Restore backup” (picker open)',()=>d.api.restoreSurvey());await tapStep(w,'compact','second entry: “Optimize”',()=>d.api.compactSurvey());
    t.ok('picker open: optimize refused, no dialog',!d.dialog()&&d.inputs.length===1&&/projects\.storage_running/.test(told(w)),told(w));
    await w.step('pick an NDJSON file',()=>{d.pickFile(NDJSON());});await confirm(w,true,'Restore survey backup');await w.step('the device completes',()=>{w.device.complete();});await w.step('settle',()=>w.settle());
    t.ok('NDJSON: one import, succeeded',w.requests.filter(r=>r.path==='/api/tracking/import').length===1&&state(w).last.outcome==='succeeded'&&/ui\.restore_done/.test(shown(w)),shown(w));
    await restoreWith(w,JSONBACKUP());await w.step('the device completes',()=>{w.device.complete();});await w.step('settle',()=>w.settle());
    t.ok('JSON backup: one restore action, succeeded',posts(w,'restore')===2&&state(w).last.outcome==='succeeded',own(w));}
  for(const [label,run] of [['optimize',compactRun],['restore',w=>restoreWith(w,NDJSON())]]){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);
    await run(w);const write=w.requests.find(r=>r.method==='POST');await w.step('the answer is lost',()=>w.lose(write));
    t.ok(`${label}: lost answer → unknown/lost, “not confirmed, checking”`,state(w).state==='unknown'&&state(w).reason==='lost'&&/^warn: ⟦projects\.storage_unknown⟧/.test(shown(w)),`${own(w)} · ${shown(w)}`);
    w.device.complete();const forgets=w.lines.filter(l=>/forgetTrackingCache\(\)/.test(l)).length;await w.step('6 s',()=>w.advance(6000));
    t.ok(`${label}: observation 404 → idle, cache forgotten, “ended without confirming”`,state(w).state==='idle'&&state(w).last.outcome==='unknown'&&w.lines.filter(l=>/forgetTrackingCache\(\)/.test(l)).length>forgets&&/projects\.storage_ended/.test(shown(w))&&claims(w).length===0,shown(w));}
  for(const [label,run] of [['optimize',compactRun],['restore',w=>restoreWith(w,NDJSON())]]){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.device.foreign('compact');await run(w);
    t.ok(`${label}: 409 storage_busy → unknown/busy, the dock shows the firmware’s text`,state(w).state==='unknown'&&state(w).reason==='busy'&&shown(w)==='critical: Storage maintenance in progress. Please wait.',`${own(w)} · ${shown(w)}`);}
  for(const [label,run,end] of [['optimize, pagehide',compactRun,d=>d.pagehide()],['optimize, page ends',compactRun,d=>d.navigate('device')],['restore NDJSON, pagehide',w=>restoreWith(w,NDJSON()),d=>d.pagehide()],['restore JSON, page ends',w=>restoreWith(w,JSONBACKUP()),d=>d.navigate('device')]]){
    const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);d.api.dropToken();w.hold(r=>r.path==='/api/session');await run(w);
    t.ok(`${label}: sent, waiting for its token`,state(w).phase==='sent'&&w.pending(r=>r.path==='/api/session').length===1,own(w));
    await w.step('the document or page ends',()=>end(d));w.holds.length=0;await w.step('the token arrives',()=>w.release(find(w,'/api/session')));await w.step('1 s',()=>w.advance(1000));
    t.ok(`${label}: no POST, not_sent → idle`,posts(w)===0&&state(w).state==='idle'&&state(w).last.outcome==='not_sent',own(w));}
});
probe('E-MOUNT','mounting the library or the archive observes once; a second mount within 5 s adds none',{},async(w,t)=>{
  const d=w.doc;w.device.foreign('compact');
  await w.step('mount the library after a reload',()=>{d.api.mountProjects({path:'projects'},d.api.page().signal);});
  t.ok('one observation, busy',lineReads(w)===1&&state(w).reason==='busy',own(w));
  await w.step('1 s',()=>w.advance(1000));await w.step('mount the archive',()=>{d.api.mountArchive({path:'archive'},d.api.page().signal);});await w.step('mount the library again',()=>{d.api.mountProjects({path:'projects'},d.api.page().signal);});
  t.ok('no further observation within 5 s',lineReads(w)===1,`${lineReads(w)} observations`);
  w.device.complete();await w.step('5 s',()=>w.advance(5000));t.ok('the owner’s own next observation frees it',state(w).state==='idle'&&lineReads(w)===2,own(w));
  await w.step('mount again when idle',()=>{d.api.mountProjects({path:'projects'},d.api.page().signal);});t.ok('idle: no observation',lineReads(w)===2);
});
// Task 0.4: the capacity flow is the asking phase of one archive run; archive and archive deletion end on the own answer only.
const capacityTap=w=>tapStep(w,'capacity','tap “Manage projects” (capacity)',()=>w.doc.api.chooseCapacityProject());
probe('C-CHOOSE','capacity flow: a choice archives once; the measuring page opens only for a living page',{},async(w0,t)=>{
  for(const leave of [false,true]){const w=new World({mutate:MUTATION}),d=w.doc,label=leave?'page left before the answer':'page alive';await ready(w);
    await capacityTap(w);t.ok(`${label}: one list read, the chooser offers project B (A is active with points: both are offered by size)`,catalogReads(w)===1&&Boolean(d.dialog('Choose project to archive')),own(w));
    await confirm(w,{project_id:'project-b'},'Choose project to archive');t.ok(`${label}: sent, kind archive`,state(w).phase==='sent'&&state(w).kind==='archive',own(w));
    if(leave)await w.step('navigate to the device page',()=>d.navigate('device'));
    await w.step('the device completes',()=>{w.device.complete();});await w.step('settle',()=>w.settle());
    t.ok(`${label}: exactly one archive_project, succeeded, “archived”`,posts(w,'archive_project')===1&&state(w).last.outcome==='succeeded'&&/archived$/.test(told(w)),`${brief(w)} · ${told(w)}`);
    t.ok(`${label}: ${leave?'no navigation':'navigation to the measuring page'}`,leave?d.navigations.length===0:d.navigations.join(',')==='measure',d.navigations.join(','));
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('C-RELOAD','capacity flow after a reload: the first tap is refused until an observation; then the chooser',{},async(w,t)=>{
  const d=w.doc;w.hold(r=>r.observation);await w.step('document loaded; the first observation is held',()=>{d.api.storageOperationReconcile();});
  await capacityTap(w);await w.step('1 s',()=>w.advance(1000));
  t.ok('refused with “not confirmed”: no list read, no dialog',/projects\.storage_unknown/.test(told(w))&&catalogReads(w)===0&&!d.dialog(),told(w));
  w.holds.length=0;await w.step('the observation is answered (404: nothing runs)',()=>w.release(find(w,r=>r.observation)));
  t.ok('idle after the observation',state(w).state==='idle',own(w));
  await capacityTap(w);t.ok('now the chooser opens',Boolean(d.dialog('Choose project to archive'))&&state(w).phase==='asking',own(w));
});
probe('E-AD','archive and archive deletion: lost answers end in an observation, refusals and 409 go to the caller',{},async(w0,t)=>{
  const ARCHIVE=['archive',d=>d.api.archiveProject(PB),w=>confirm(w,true,'Archive project')],DELETE=['delete_archive',d=>d.api.deleteArchive(X),w=>confirm(w,{confirm:'Synthetic X'})];
  // lost answers: applied (the device received and finished) or not applied (it never arrived)
  for(const [kind,start,answer] of [ARCHIVE,DELETE])for(const arrived of [true,false]){const w=new World({mutate:MUTATION}),d=w.doc,label=`${kind}, ${arrived?'applied':'never arrived'}`;await ready(w);
    if(!arrived)w.hold(r=>r.action===(kind==='archive'?'archive_project':'delete_archive'));
    await tapStep(w,kind,kind,()=>start(d));await answer(w);const write=w.requests.find(r=>r.method==='POST');
    await w.step('the answer is lost',()=>w.lose(write));t.ok(`${label}: unknown/lost`,state(w).state==='unknown'&&state(w).reason==='lost',own(w));
    w.holds.length=0;w.device.complete();await w.step('6 s',()=>w.advance(6000));await w.step('settle',()=>w.settle());
    t.ok(`${label}: idle, outcome unknown, the observation “${arrived?'applied':'not applied'}”, never a success claim`,state(w).state==='idle'&&state(w).last.outcome==='unknown'&&new RegExp(arrived?'projects\\.applied':'projects\\.not_applied').test(shown(w))&&claims(w).length===0,`${own(w)} · ${shown(w)}`);
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
  // refusals: the error goes to the caller (archive raises; archive deletion shows it), owner as the answer says
  for(const [[kind,start,answer],setup,outcome,code] of [[ARCHIVE,w=>{w.device.fault={status:400,code:'invalid_tracking_request'};},'refused',400],[ARCHIVE,w=>{w.device.foreign('compact');},'busy',409],
    [DELETE,w=>{w.device.fault={status:507,code:'tracking_storage_failed'};},'refused',507],[DELETE,w=>{w.device.foreign('compact');},'busy',409]]){
    const w=new World({mutate:MUTATION}),d=w.doc,label=`${kind} ${code}`;await ready(w);setup(w);
    await tapStep(w,kind,kind,()=>start(d));await answer(w);await w.step('1 s',()=>w.advance(1000));
    const flow=d.flows[d.flows.length-1],error=kind==='archive'?flow.threw:null,shownError=kind==='archive'?error&&error.status===code:/^critical: /.test(told(w));
    t.ok(`${label}: ${outcome}, the error reaches the caller${kind==='archive'?' (raised)':' (shown)'}, no success claim`,state(w).last&&state(w).last.outcome===outcome&&shownError&&claims(w).length===0,`${own(w)} · ${told(w)} · ${error&&error.status}`);
    if(outcome==='busy')t.ok(`${label}: the lock stays (unknown/busy)`,state(w).state==='unknown'&&state(w).reason==='busy',own(w));
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});

// ========================================================================== project choice (plan #116 unit E3a, R-181)
// Every select_project of the document goes out through selectProject(id,projectChoice(signal)): the plan's probes U26
// and U28 (reports/plan-116/r5/probes/probes.js) for the project page's activateProject (the stakeout view's
// activateForStakeout retired with #113 B1). The "New project" sender and its dependent select come with unit E3 (Task 3.1).
const CHOICE_SENDERS=[['the project page’s activation','activate',(d,p)=>d.api.activateProject(p,d.api.page().signal)]];
const startChoice=async(w,kind,name,run,project)=>{await tapStep(w,kind,`${name}: tap “Activate” for ${project.id}`,()=>run(w.doc,project));const flow=w.lastFlow;if(kind==='stakeout')await confirm(w,true,'⟦stakeout.activate⟧');return flow;};
const newerChoice=async(w,d)=>{await tapStep(w,'activate','“Activate” project A on the page shown now (the newer choice)',()=>d.api.activateProject(PA,d.api.page().signal));const flow=w.lastFlow;await w.step('1 s',()=>w.advance(1000));return flow;};
const selectsFor=(w,id)=>w.requests.filter(r=>r.action==='select_project'&&JSON.parse(r.body).project_id===id).length;
const firstSession=r=>r.path==='/api/session'&&r.flow&&r.flow.id===1,firstSelect=r=>r.action==='select_project'&&r.flow&&r.flow.id===1;
const shownFor=(d,flow)=>d.feedback.filter(f=>f.flow===flow&&f.kind!=='dismissed');
probe('U26','E3a (U26): an activation waits for its token, its page ends, a newer choice activates A, the old token arrives',{},async(w0,t)=>{
  for(const [name,kind,run] of CHOICE_SENDERS)for(const [how,end] of [['its page is left',d=>d.navigate('projects')],['pagehide',d=>d.pagehide()]]){
    const w=new World({mutate:MUTATION}),d=w.doc,label=`${name}; ${how}`;await ready(w);d.api.dropToken();w.hold(firstSession);
    const old=await startChoice(w,kind,label,run,PB);
    t.ok(`${label}: the activation waits for its token`,posts(w)===0&&w.pending(firstSession).length===1,brief(w));
    await w.step(how,()=>end(d));await newerChoice(w,d);
    t.ok(`${label}: the newer choice is sent; A is active`,selectsFor(w,PA.id)===1&&w.device.active===PA.id,brief(w));
    w.holds.length=0;await w.step('the old activation’s token arrives',()=>w.release(w.pending(firstSession)[0]));await w.step('1 s',()=>w.advance(1000));
    t.ok(`${label}: the old select is not emitted, the newer choice stands, nothing shown for the old one`,selectsFor(w,PB.id)===0&&w.device.active===PA.id&&!shownFor(d,old).length,`${brief(w)} · ${shownFor(d,old).map(f=>f.text).join(' | ')}`);
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U26-PAGEHIDE','E3a (U26, pagehide alone): an activation waits for its token, pagehide, the token arrives',{},async(w0,t)=>{
  for(const [name,kind,run] of CHOICE_SENDERS){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);d.api.dropToken();w.hold(firstSession);
    const old=await startChoice(w,kind,name,run,PB);await w.step('pagehide',()=>d.pagehide());
    w.holds.length=0;await w.step('the token arrives',()=>w.release(w.pending(firstSession)[0]));await w.step('1 s',()=>w.advance(1000));
    t.ok(`${name}, pagehide alone: no select, nothing shown, project A stays active`,posts(w,'select_project')===0&&w.device.active===PA.id&&!shownFor(d,old).length,`${brief(w)} · ${shownFor(d,old).map(f=>f.text).join(' | ')}`);
    t.ok(`${name}, pagehide alone: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U26-SUPERSEDE','E3a (U26): a newer choice on the same page supersedes an older one not yet sent, whichever sender',{},async(w0,t)=>{
  for(const [name,kind,run] of CHOICE_SENDERS){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);d.api.dropToken();w.hold(firstSession);
    const old=await startChoice(w,kind,`older: ${name}`,run,PB);await newerChoice(w,d);
    w.holds.length=0;await w.step('the older token arrives',()=>w.release(w.pending(firstSession)[0]));await w.step('1 s',()=>w.advance(1000));
    const selects=w.requests.filter(r=>r.action==='select_project').map(r=>JSON.parse(r.body).project_id);
    t.ok(`older ${name}: one select (A), A active, nothing shown for the older`,selects.join(',')===PA.id&&w.device.active===PA.id&&!shownFor(d,old).length,`${selects.join(',')} ${brief(w)} · ${shownFor(d,old).map(f=>f.text).join(' | ')}`);
    t.ok(`older ${name}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U26-LISTENERS','E3a: the listeners of a choice go with it; only the newest choice keeps one until its page ends',{},async(w,t)=>{
  await ready(w);const d=w.doc,page=d.api.page().signal,windowBase=d.win.count('pagehide'),pageBase=listeners(page),count=()=>[d.win.count('pagehide')-windowBase,listeners(page)-pageBase];
  await tapStep(w,'activate','“Activate” project B',()=>d.api.activateProject(PB,page));await w.step('1 s',()=>w.advance(1000));
  t.ok('one answered choice: one pagehide listener, one listener on its page',count().join()==='1,1',count().join());
  await tapStep(w,'activate','“Activate” project A on the same page',()=>d.api.activateProject(PA,page));await w.step('1 s',()=>w.advance(1000));
  t.ok('a newer choice: still one of each (the older ones went with the older choice)',count().join()==='1,1',count().join());
  await w.step('leave the page',()=>d.navigate('projects'));
  t.ok('the page ended: no listener of a choice is left on the window',d.win.count('pagehide')===windowBase,String(d.win.count('pagehide')-windowBase));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('U28','E3a (U28, R-181 finding 28): the answer or the error of an ended choice arrives after a newer choice',{},async(w0,t)=>{
  for(const [name,kind,run] of CHOICE_SENDERS){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.hold(firstSelect);
    const old=await startChoice(w,kind,name,run,PB);
    await w.step('its select reaches the device; the answer is held',()=>{w.deliver(w.pending(firstSelect)[0]);});
    await w.step('leave the page',()=>d.navigate('projects'));await newerChoice(w,d);
    t.ok(`${name}: the newer choice (A) stands on the device and in the store`,w.device.active===PA.id&&d.api.store.state.live.active_project.id===PA.id,brief(w));
    const notices=d.feedback.length,navs=d.navigations.length,renders=w.lines.filter(l=>/renderRoute\(\)/.test(l)).length;
    w.holds.length=0;await w.step('the old answer arrives',()=>w.release(w.requests.find(firstSelect)));await w.step('1 s',()=>w.advance(1000));
    const extra=d.feedback.slice(notices).filter(f=>f.kind!=='dismissed');
    t.ok(`${name}: the old answer is not adopted (the store still names A), nothing shown, no render or navigation`,d.api.store.state.live.active_project.id===PA.id&&!extra.length&&d.navigations.length===navs&&w.lines.filter(l=>/renderRoute\(\)/.test(l)).length===renders,`${JSON.stringify(d.api.store.state.live.active_project)} ${extra.map(f=>f.text).join(' | ')} ${d.navigations.slice(navs).join(',')}`);
    t.ok(`${name}: the old choice showed nothing at all`,!shownFor(d,old).length,shownFor(d,old).map(f=>f.text).join(' | '));
    t.ok(`${name}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
  // the refusal of a choice that a newer choice on the same page superseded after it was sent ends quietly
  for(const [name,kind,run] of CHOICE_SENDERS){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.hold(firstSelect);
    const old=await startChoice(w,kind,`refused: ${name}`,run,PB);w.device.fault={status:400,code:'invalid_tracking_request'};
    await w.step('its select reaches the device and is refused; the answer is held',()=>{w.deliver(w.pending(firstSelect)[0]);});await newerChoice(w,d);
    w.holds.length=0;await w.step('the old refusal arrives',()=>w.release(w.requests.find(firstSelect)));await w.step('1 s',()=>w.advance(1000));
    t.ok(`refused ${name}: A active, the superseded choice shows nothing`,w.device.active===PA.id&&!shownFor(d,old).length,shownFor(d,old).map(f=>f.text).join(' | '));
    t.ok(`refused ${name}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});

// ============================================================================================ "New project" (plan #116 unit E3)
// createProject on the repository tree: the r2 cases of Task 3.1 and the plan's probes C5, N6, U23-create, U23-select, U25,
// U26 (the new-project sender), U28 (an older new-project run), R1-3 and K1 (reports/plan-116/r5/probes/probes.js).
const pagehides=d=>d.win.count('pagehide');
const declarationOf=(file,prefix)=>decl(fs.readFileSync(path.join(ROOT,'src',file),'utf8'),prefix);
const createNote=d=>d.feedback.filter(f=>/^project-create:/.test(String(f.key))).pop();
const noteText=note=>note?note.kind+': '+note.text:'(nothing)';
const newSheet=d=>d.dialog('New project');
const activateToggle=sheet=>(sheet.options.content||[]).find(c=>c&&c.options&&'checked' in c.options);
const createTap=(w,label='tap “New project”')=>tapStep(w,'create',label,()=>w.doc.api.createProject());
const submitNew=(w,name='Synthetic new',{activate=true}={})=>w.step(`confirm the sheet: “${name}”, “activate now” ${activate?'on':'off'}`,()=>{const sheet=newSheet(w.doc);if(!sheet)throw new Error('no new-project sheet open');
  if(!activate){const toggle=activateToggle(sheet);toggle.options.checked=false;toggle.options.onChange(false);}sheet.answer({name});});
// The dependent select waits for its CSRF token: the token is dropped when the create's answer forgets the cache.
const holdSelectToken=(w,d)=>{d.onForget=()=>{d.onForget=null;d.api.dropToken();w.hold(r=>r.path==='/api/session'&&r.flow&&r.flow.kind==='create');};};
const createStart=async(w,{name='Synthetic new',hold=true}={})=>{const d=w.doc;await createTap(w);if(hold)holdSelectToken(w,d);await submitNew(w,name);return d;};
const madeNamed=(w,name)=>w.device.projects.find(p=>p.name===name);
const writes=w=>w.requests.filter(r=>r.method==='POST').map(r=>r.action);
probe('E3-ACTIVATE','E3 (r2): “New project” with “activate now”: create, then select, then the project page',{},async(w,t)=>{
  const d=w.doc;await ready(w);await createTap(w);const sheet=newSheet(d),toggle=sheet&&activateToggle(sheet);
  t.ok('one sheet with the switch on, the active project named in its sub line',Boolean(toggle)&&toggle.options.checked===true&&!toggle.options.disabled&&/projects\.create_keeps⟧Synthetic A/.test(String(toggle.options.sub)),toggle&&JSON.stringify(toggle.options.sub));
  t.ok('the submit says “Create and activate”',/projects\.create_submit_active/.test(String(sheet.options.submit)),String(sheet.options.submit));
  await submitNew(w);await w.step('1 s',()=>w.advance(1000));const made=madeNamed(w,'Synthetic new'),note=createNote(d);
  t.ok('create before select, one each, for the new id',writes(w).join()==='create_project,select_project'&&selectsFor(w,made.id)===1,writes(w).join());
  t.ok('the device and the store name the new project active',w.device.active===made.id&&d.api.store.state.live.active_project.id===made.id);
  t.ok('“created and activated” after the select’s own answer; the project page once',note.kind==='ok'&&/projects\.created_active/.test(note.text)&&d.navigations.join()==='project/'+made.id,`${noteText(note)} ${d.navigations.join()}`);
  t.ok('no listener of the run or of its choice is left on the window',pagehides(d)===0,String(pagehides(d)));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('E3-SWITCH-OFF','E3 (r2): “activate now” switched off: only the create, then the project page',{},async(w,t)=>{
  const d=w.doc;await ready(w);await createTap(w);const sheet=newSheet(d);await submitNew(w,'Synthetic new',{activate:false});await w.step('1 s',()=>w.advance(1000));
  const made=madeNamed(w,'Synthetic new'),note=createNote(d);
  t.ok('the submit followed the switch: “Create project”',String(sheet.options.submit)==='Create project',String(sheet.options.submit));
  t.ok('one create, no select; project A stays active',writes(w).join()==='create_project'&&w.device.active===PA.id,writes(w).join());
  t.ok('“created”, the project page once',note.kind==='ok'&&/projects\.created⟧/.test(note.text)&&!/created_active/.test(note.text)&&d.navigations.join()==='project/'+made.id,`${noteText(note)} ${d.navigations.join()}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('E3-OPEN-LINE','E3 (r2): an open line: the switch is off and locked with its reason; only the create',{},async(w,t)=>{
  const d=w.doc;w.device.recording=true;d.catalog();await ready(w);await createTap(w);const toggle=activateToggle(newSheet(d));
  t.ok('the switch is off, locked, and says why',toggle.options.checked===false&&toggle.options.disabled===true&&/projects\.create_line_open/.test(String(toggle.options.reason)),JSON.stringify(toggle.options));
  await w.step('confirm the sheet as it is',()=>{newSheet(d).answer({name:'Synthetic new'});});await w.step('1 s',()=>w.advance(1000));
  t.ok('one create, no select',writes(w).join()==='create_project'&&/projects\.created⟧/.test(createNote(d).text),`${writes(w).join()} ${noteText(createNote(d))}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('E3-SELECT-REFUSED','E3 (r2): the select is refused: created, not activated, with the firmware’s reason; the project page',{},async(w,t)=>{
  const d=w.doc;await ready(w);w.hold(r=>r.action==='select_project');await createStart(w,{hold:false});
  await w.step('the select is refused (400)',()=>w.release(find(w,'select_project'),{status:400,json:{error:'invalid_tracking_request',message:'Synthetic refusal'}}));await w.step('1 s',()=>w.advance(1000));
  const made=madeNamed(w,'Synthetic new'),note=createNote(d);
  t.ok('“created but not activated: <reason>”; project A stays active; the project page once',note.kind==='warn'&&/projects\.create_not_active.*Synthetic refusal/.test(note.text)&&w.device.active===PA.id&&d.navigations.join()==='project/'+made.id,`${noteText(note)} ${d.navigations.join()}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('E3-CREATE-REFUSED','E3 (r2): the create is refused (503, 507 storage_reserve, 400): the firmware’s text, no read, no select, no navigation',{},async(w0,t)=>{
  for(const fault of [{status:503,code:'survey_loading'},{status:507,code:'storage_reserve'},{status:400,code:'invalid_tracking_request'}]){
    const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);const reads=catalogReads(w);w.device.fault=fault;await createStart(w,{hold:false});await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
    t.ok(`${fault.status} ${fault.code}: critical with the firmware’s text; one create, no select, no list read, no navigation`,note.kind==='critical'&&/Synthetic refusal/.test(note.text)&&writes(w).join()==='create_project'&&catalogReads(w)===reads&&!d.navigations.length,`${noteText(note)} ${writes(w).join()} reads ${catalogReads(w)-reads}`);
    t.ok(`${fault.status} ${fault.code}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('E3-LEAVE','E3 (r2): leaving before the submit sends nothing; a sheet confirmed after pagehide sends nothing',{},async(w0,t)=>{
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await createTap(w);await w.step('leave the page',()=>d.navigate('device'));
    t.ok('leaving closes the sheet; nothing is sent or shown',!newSheet(d)&&!writes(w).length&&!createNote(d)&&pagehides(d)===0,`${writes(w).join()} ${pagehides(d)}`);}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await createTap(w);const entry=newSheet(d);await w.step('pagehide',()=>d.pagehide());await w.step('the sheet is confirmed (back from the back-forward cache)',()=>{entry.answer({name:'Synthetic new'});});await w.step('1 s',()=>w.advance(1000));
    t.ok('a sheet confirmed after pagehide sends nothing, shows nothing, leaves no listener',!writes(w).length&&!createNote(d)&&pagehides(d)===0,`${writes(w).join()} ${pagehides(d)}`);
    t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));}
});
probe('EPOCH','E3: projectActiveEpoch keeps its three sources apart',{},async(w,t)=>{
  const d=w.doc,epoch=()=>d.api.projectActiveEpoch(),store=d.api.store,e0=epoch(),live=()=>store.state.live,tracking=()=>store.state.tracking;
  d.live();d.catalog();t.ok('a live packet and a list read with the same active project keep it',epoch()===e0,epoch());
  d.api.applyTrackingMutation({id:'project-n9',tracking_live:w.device.liveDelta()});t.ok('the own create answer (its tracking_live) keeps it',epoch()===e0,epoch());
  store.set({tracking:Object.assign({},tracking(),{active_project_id:PB.id})});const byCatalogue=epoch();t.ok('the catalogue alone changes it (live data still name A)',byCatalogue!==e0,byCatalogue);
  store.set({tracking:Object.assign({},tracking(),{active_project_id:PA.id})});t.ok('back to A in both: the old value',epoch()===e0);
  store.set({live:Object.assign({},live(),{active_project:{id:PB.id,name:PB.name}})});const byLive=epoch();t.ok('the live data alone change it (catalogue still names A)',byLive!==e0&&byLive!==byCatalogue,byLive);
  store.set({live:Object.assign({},live(),{active_project:{id:PA.id,name:PA.name}})});
  store.set({live:Object.assign({},live(),{system:{boot_id:'boot-9'}})});t.ok('a new boot id alone changes it',epoch()!==e0&&epoch()!==byLive&&epoch()!==byCatalogue,epoch());
  const src=declarationOf('60-projects.js','const projectActiveEpoch=');t.ok('three separate values, never “live ?? catalogue”',!/active_project\|\|\{\}\)\.id\?\?\(tracking/.test(src)&&/tracking\.active_project_id/.test(src)&&/boot_id/.test(src),src);
});
// Fix round 1 (review P2-4): pagehide alone ends the flow - the sheet closes, the flow's promise settles, nothing is sent.
probe('E3-PAGEHIDE-SHEET','E3 (fix 1, P2-4): pagehide while the sheet is open closes it and settles the flow; nothing is sent',{},async(w,t)=>{
  const d=w.doc;await ready(w);await createTap(w);const flow=w.lastFlow;let settled=false;flow.promise.then(()=>{settled=true;});
  t.ok('the sheet is open',Boolean(newSheet(d)));
  await w.step('pagehide',()=>d.pagehide());await w.step('1 s',()=>w.advance(1000));
  t.ok('pagehide closes the sheet and settles the flow (the opener is free again)',!newSheet(d)&&settled,`sheet ${Boolean(newSheet(d))} settled ${settled}`);
  t.ok('nothing sent or shown; no listener left on the window',!writes(w).length&&!createNote(d)&&pagehides(d)===0,`${writes(w).join()} ${noteText(createNote(d))} ${pagehides(d)}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
// Fix round 1 (review P2-3): the switch's explanation that the current project is no longer active follows the switch.
probe('E3-SWITCH-TEXT','E3 (fix 1, P2-3): “no longer active” only while “activate now” is on; never with an open line',{},async(w0,t)=>{
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await createTap(w);const toggle=activateToggle(newSheet(d)),keeps=()=>/projects\.create_keeps⟧Synthetic A/.test(String(toggle.options.sub));
    t.ok('on: the sub line names the project that stops being active',keeps(),String(toggle.options.sub));
    await w.step('switch off',()=>{toggle.options.checked=false;toggle.options.onChange(false);});
    t.ok('off: no “no longer active”',!toggle.options.sub,String(toggle.options.sub));
    await w.step('switch on again',()=>{toggle.options.checked=true;toggle.options.onChange(true);});
    t.ok('on again: the sub line is back',keeps(),String(toggle.options.sub));}
  {const w=new World({mutate:MUTATION}),d=w.doc;w.device.recording=true;d.catalog();await ready(w);await createTap(w);const toggle=activateToggle(newSheet(d));
    t.ok('an open line forces the switch off: no “no longer active”',toggle.options.checked===false&&!toggle.options.sub,String(toggle.options.sub));}
});
// The five changes that end the dependent select, while its token is awaited and after it was emitted (C5, N6).
const SELECT_TRIGGERS={
  'C5':['the catalogue alone names another active project (live data still the old one)',(w,d)=>{w.device.active=PB.id;d.catalog();}],
  'N6-LIVE':['the live data alone name another active project (catalogue still the old one)',(w,d)=>{w.device.active=PB.id;d.live();}],
  'N6-BOOT':['the device restarted (a new boot id in the live data)',(w,d)=>{w.device.bootN++;d.live();}],
  'N6-PAGE':['the page ends',(w,d)=>{d.navigate('device');}],
  'N6-NEWER':['a newer create run is confirmed',async(w,d)=>{d.tap('create',()=>d.api.createProject());await drain();newSheet(d).answer({name:'Synthetic newer'});await drain();}]};
for(const [id,[name,trigger]] of Object.entries(SELECT_TRIGGERS))probe(id,`E3 (${id}): create then select: ${name} - while the select awaits its token, and after it was emitted`,{},async(w0,t)=>{
  for(const order of ['during','after']){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await createStart(w);const key=createNote(d).key;
    t.ok(`${order}: created; the select waits for its token`,writes(w).join()==='create_project'&&w.pending(r=>r.path==='/api/session').length===1,writes(w).join());
    const first=madeNamed(w,'Synthetic new');
    if(order==='during'){await w.step(name,()=>trigger(w,d));w.holds.length=0;await w.step('the token arrives',()=>Promise.all(w.pending(r=>r.path==='/api/session').map(r=>w.release(r))));await w.step('1 s',()=>w.advance(1000));
      t.ok(`while the token is awaited: no select for the run; “created, not activated because something changed”`,selectsFor(w,first.id)===0&&/projects\.created_not_selected/.test(shown(w,key)),shown(w,key));}
    else{w.holds.length=0;await w.step('the token arrives; the select is emitted',()=>w.release(find(w,'/api/session')));const before=selectsFor(w,first.id);await w.step(name+' (afterwards)',()=>trigger(w,d));await w.step('1 s',()=>w.advance(1000));
      t.ok('after the emission: the select stands (the boundary is the emission)',before===1&&selectsFor(w,first.id)===1,`${before} ${shown(w,key)}`);}
    t.note(`${order}: ${brief(w)}`);t.ok(`${order}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('N6-CREATE','E3 (N6): the create carries its page: the page ends while the create awaits its token',{},async(w,t)=>{
  const d=w.doc;await ready(w);d.api.dropToken();w.hold(sessionOf('create'));await createTap(w);await submitNew(w);
  await w.step('the page ends while the create waits for its token',()=>d.navigate('device'));w.holds.length=0;await w.step('the token arrives',()=>w.release(find(w,'/api/session')));await w.step('1 s',()=>w.advance(1000));
  t.ok('no POST after its page ended; the running notice is removed',!writes(w).length&&createNote(d).kind==='dismissed',`${writes(w).join()} ${noteText(createNote(d))}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('U23-create','E3 (U23-create): the create waits for its token, pagehide, then the token (both orders)',{},async(w0,t)=>{
  for(const order of ['pagehide, then the token','the token, then pagehide']){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);d.api.dropToken();w.hold(sessionOf('create'));
    await createTap(w);await submitNew(w);t.ok(`${order}: the create waits for its token`,!writes(w).length&&w.pending(sessionOf('create')).length===1);
    if(order.startsWith('pagehide')){await w.step('pagehide',()=>d.pagehide());w.holds.length=0;await w.step('the token arrives',()=>w.release(find(w,'/api/session')));await w.step('1 s',()=>w.advance(1000));
      t.ok(`${order}: no create and no select after pagehide; the running notice is removed`,!writes(w).length&&createNote(d).kind==='dismissed',brief(w));}
    else{w.holds.length=0;w.hold(r=>r.action==='create_project');await w.step('the token arrives; the create is emitted (its answer held)',()=>w.release(find(w,'/api/session')));await w.step('pagehide',()=>d.pagehide());
      w.holds.length=0;await w.step('the create’s answer arrives',()=>w.release(find(w,'create_project')));await w.step('1 s',()=>w.advance(1000));
      t.ok(`${order}: exactly one create (the boundary is the emission), no select after pagehide; “created, not activated”`,writes(w).join()==='create_project'&&/projects\.created_not_selected/.test(createNote(d).text),brief(w));}
    t.ok(`${order}: no listener of the run is left on the window`,pagehides(d)===0,String(pagehides(d)));
    t.ok(`${order}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U23-select','E3 (U23-select): the dependent select waits for its token, pagehide, then the token (both orders)',{},async(w0,t)=>{
  for(const order of ['pagehide, then the token','the token, then pagehide']){const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);await createStart(w);const key=createNote(d).key;
    t.ok(`${order}: created; the select waits for its token`,writes(w).join()==='create_project'&&w.pending(r=>r.path==='/api/session').length===1);
    if(order.startsWith('pagehide')){await w.step('pagehide',()=>d.pagehide());w.holds.length=0;await w.step('the token arrives',()=>w.release(find(w,'/api/session')));await w.step('1 s',()=>w.advance(1000));
      t.ok(`${order}: no select; “created, not activated”`,writes(w).join()==='create_project'&&/projects\.created_not_selected/.test(shown(w,key)),shown(w,key));}
    else{w.holds.length=0;await w.step('the token arrives; the select is emitted',()=>w.release(find(w,'/api/session')));await w.step('pagehide',()=>d.pagehide());await w.step('1 s',()=>w.advance(1000));
      t.ok(`${order}: exactly one select, answered`,writes(w).join()==='create_project,select_project'&&/projects\.created_active/.test(shown(w,key)),shown(w,key));}
    t.ok(`${order}: no listener of the run or of the choice is left on the window`,pagehides(d)===0,String(pagehides(d)));
    t.ok(`${order}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U25','E3 (U25): A’s create answer is held; B creates and activates; C starts; A’s answer arrives',{},async(w,t)=>{
  const d=w.doc,isA=r=>r.action==='create_project'&&/Synthetic run A/.test(String(r.body));await ready(w);w.hold(isA);
  await createTap(w,'run A: tap “New project”');await submitNew(w,'Synthetic run A');await w.step('A reaches the device; its answer is held',()=>{w.deliver(find(w,isA));});
  await createTap(w,'run B: tap “New project”');await submitNew(w,'Synthetic run B');await w.step('1 s',()=>w.advance(1000));
  const b=madeNamed(w,'Synthetic run B');t.ok('B is created and active on the device and in the store',Boolean(b)&&w.device.active===b.id&&d.api.store.state.live.active_project.id===b.id);
  await createTap(w,'run C: tap “New project”');holdSelectToken(w,d);await submitNew(w,'Synthetic run C');await w.step('1 s',()=>w.advance(1000));
  t.ok('C is created; its select waits',writes(w).filter(a=>a==='select_project').length===1&&w.pending(r=>r.path==='/api/session').length===1,writes(w).join());
  const live=d.api.store.state.live;await w.step('A’s held answer arrives (its tracking_live is older)',()=>w.answer(w.requests.find(isA)));
  t.ok('A’s old live data are not adopted: the store still names B',d.api.store.state.live===live&&d.api.store.state.live.active_project.id===b.id,JSON.stringify(d.api.store.state.live.active_project));
  w.holds.length=0;await w.step('C’s token arrives',()=>w.release(find(w,'/api/session')));await w.step('1 s',()=>w.advance(1000));
  const c=madeNamed(w,'Synthetic run C'),a=madeNamed(w,'Synthetic run A'),cNote=d.last('project-create:3'),aNote=d.last('project-create:1');
  t.ok('C’s select is emitted and C is active: “created and activated”',w.device.active===c.id&&/projects\.created_active/.test(cNote.text),noteText(cNote));
  t.ok('A’s own result is kept under its own key (created, not activated); no select for A',/projects\.created_not_selected/.test(aNote.text)&&selectsFor(w,a.id)===0,noteText(aNote));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('U26-NEW','E3 (U26): an activation waits for its token; “New project” with “activate now” supersedes it',{},async(w0,t)=>{
  for(const [name,kind,run] of CHOICE_SENDERS)for(const [how,end] of [['on the same page',null],['its page is left',d=>d.navigate('projects')],['pagehide',d=>d.pagehide()]]){
    const w=new World({mutate:MUTATION}),d=w.doc,label=`${name}; ${how}`;await ready(w);d.api.dropToken();w.hold(firstSession);
    const old=await startChoice(w,kind,label,run,PB);t.ok(`${label}: the activation waits for its token`,!writes(w).length&&w.pending(firstSession).length===1);
    if(end)await w.step(how,()=>end(d));await createTap(w,'“New project” (create and activate)');await submitNew(w);await w.step('1 s',()=>w.advance(1000));
    const made=madeNamed(w,'Synthetic new');t.ok(`${label}: the new project is created and active`,Boolean(made)&&w.device.active===made.id,brief(w));
    w.holds.length=0;await w.step('the old activation’s token arrives',()=>w.release(w.pending(firstSession)[0]));await w.step('1 s',()=>w.advance(1000));
    t.ok(`${label}: the old select is not emitted; the newer choice stands; nothing shown for the old one`,selectsFor(w,PB.id)===0&&w.device.active===made.id&&!shownFor(d,old).length,`${brief(w)} · ${shownFor(d,old).map(f=>f.text).join(' | ')}`);
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('U28-CREATE','E3 (U28): the select answer of an older “New project” run arrives after a newer choice; an old answer while a newer create awaits its select',{},async(w0,t)=>{
  {const w=new World({mutate:MUTATION}),d=w.doc,old=r=>r.action==='select_project'&&r.flow&&r.flow.id===1;await ready(w);w.hold(old);
    await createTap(w,'an older “New project” run');await submitNew(w,'Synthetic one');await w.step('its select reaches the device; the answer is held',()=>{w.deliver(w.pending(old)[0]);});
    await w.step('leave the page',()=>d.navigate('projects'));await newerChoice(w,d);
    t.ok('the newer choice (A) stands on the device and in the store',w.device.active===PA.id&&d.api.store.state.live.active_project.id===PA.id,brief(w));
    const notices=d.feedback.length,navs=d.navigations.length,renders=w.lines.filter(l=>/renderRoute\(\)/.test(l)).length;w.holds.length=0;await w.step('the old answer arrives',()=>w.release(w.requests.find(old)));await w.step('1 s',()=>w.advance(1000));
    const extra=d.feedback.slice(notices).filter(f=>f.kind!=='dismissed'&&!String(f.key).startsWith('project-create:'));
    t.ok('the old answer is not adopted (the store still names A); nothing shown outside its own key; no render or navigation',d.api.store.state.live.active_project.id===PA.id&&!extra.length&&d.navigations.length===navs&&w.lines.filter(l=>/renderRoute\(\)/.test(l)).length===renders,`${JSON.stringify(d.api.store.state.live.active_project)} ${extra.map(f=>f.text).join(' | ')} ${d.navigations.slice(navs).join(',')}`);
    t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));}
  {const w=new World({mutate:MUTATION}),d=w.doc;await ready(w);w.hold(firstSelect);
    await tapStep(w,'activate','“Activate” project B (its select held on its way)',()=>d.api.activateProject(PB,d.api.page().signal));await w.step('leave the page',()=>d.navigate('projects'));
    await createTap(w,'“New project” (create and activate)');holdSelectToken(w,d);await submitNew(w,'Synthetic newer');await w.step('1 s',()=>w.advance(1000));
    t.ok('the newer create is created; its select waits for its token',writes(w).filter(a=>a==='create_project').length===1&&w.pending(r=>r.path==='/api/session').length===1,brief(w));
    await w.step('only now the old select reaches the device and is answered',()=>w.release(w.requests.find(firstSelect)));
    w.holds.length=0;await w.step('the newer select’s token arrives',()=>w.release(w.pending(r=>r.path==='/api/session')[0]));await w.step('1 s',()=>w.advance(1000));
    const made=madeNamed(w,'Synthetic newer'),note=createNote(d);
    t.ok('the newer create’s select is sent and answered: created and activated, the newer project active',w.device.active===made.id&&/projects\.created_active/.test(note&&note.text),noteText(note));
    t.ok('cancel case: no invariant violated',!w.violations.length,w.violations.join(' ; '));}
});
probe('R1-3','E3 (R1-3): create A, leave the page, create and select B, then A’s late answer',{},async(w,t)=>{
  const d=w.doc,isA=r=>r.action==='create_project'&&/Synthetic one/.test(String(r.body));await ready(w);w.hold(isA);
  await createTap(w,'run A: tap “New project”');await submitNew(w,'Synthetic one');await w.step('A reaches the device; its answer is held',()=>{w.deliver(find(w,isA));});
  await w.step('leave the page',()=>d.navigate('projects'));await createTap(w,'run B on the new page');await submitNew(w,'Synthetic two');await w.step('1 s',()=>w.advance(1000));
  const b=madeNamed(w,'Synthetic two');t.ok('B is created and active',Boolean(b)&&w.device.active===b.id);
  await w.step('A’s answer arrives late',()=>w.answer(w.requests.find(isA)));await w.step('1 s',()=>w.advance(1000));
  const selects=w.requests.filter(r=>r.action==='select_project').map(r=>JSON.parse(r.body).project_id);
  t.ok('no select for A; B stays the active project',selects.join()===b.id&&w.device.active===b.id,selects.join());
  const a=d.last('project-create:1'),bNote=d.last('project-create:2');
  t.ok('A is reported under its own key (created, not activated); B’s notice is untouched',/projects\.created_not_selected/.test(a.text)&&/projects\.created_active/.test(bNote.text),`${noteText(a)} / ${noteText(bNote)}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('K1','E3 (K1): a create while a reactivation runs is refused locally: a refusal, never “not confirmed”',{},async(w,t)=>{
  await ready(w);const d=w.doc;await tapStep(w,'reactivate','“Reactivate” X (the device works)',()=>d.api.reactivateArchive(X));await confirm(w);const reads=catalogReads(w);
  await createTap(w);await submitNew(w);await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
  t.ok('no create, no list read; the page shows the refusal',!writes(w).includes('create_project')&&catalogReads(w)===reads&&note.kind==='critical'&&/ui\.reactivation_busy/.test(note.text),noteText(note));
  t.ok('classification: a plain local Error is not uncertain; a network error is',d.api.trackingWriteUncertain('create_project',new d.context.Error('local'))===false&&d.api.trackingWriteUncertain('create_project',new d.context.TypeError('Failed to fetch'))===true);
});
// Task 3.2: a lost create answer is never resent and never guessed; a lost select answer is read back as an observation.
const lostCreate=async(w,name='Synthetic new',{reach=true}={})=>{const d=w.doc;w.hold(r=>r.action==='create_project');await createTap(w);await submitNew(w,name);
  await w.step(reach?'the create reaches the device; its answer is lost':'the create is lost on its way',()=>{if(reach)w.deliver(find(w,'create_project'));return w.lose(w.requests.find(r=>r.action==='create_project'));});w.holds.length=0;return d;};
const renders=w=>w.lines.filter(l=>/renderRoute\(\)/.test(l)).length;
probe('LOST-CREATE','E3 (Task 3.2): a lost create: one fresh read, the candidates counted, the list filtered by the name, never a select',{},async(w,t)=>{
  await ready(w);const reads=catalogReads(w),before=renders(w),d=await lostCreate(w);
  t.ok('right away: “no answer yet; checking …”',/projects\.unconfirmed/.test(d.feedback.filter(f=>/^project-create:/.test(String(f.key))&&f.kind==='warn')[0].text));
  await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
  t.ok('one fresh list read; “not confirmed … new projects with this name: 1”',catalogReads(w)===reads+1&&note.kind==='warn'&&/projects\.create_candidates.*: 1\./.test(note.text),noteText(note));
  t.ok('never resent, never a select; nothing activated',writes(w).join()==='create_project'&&w.device.active===PA.id,writes(w).join());
  t.ok('the list is filtered by the name for an explicit choice (rendered once); no navigation',d.api.searchQuery()==='Synthetic new'&&renders(w)===before+1&&!d.navigations.length,`“${d.api.searchQuery()}” renders ${renders(w)-before}`);
  t.ok('R-240: Current mounts with the fresh catalogue (no skeleton while it revalidates)',w.lines.some(l=>/cachePut\(projects\)/.test(l)));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('R1-2','E3 (R1-2): a lost create beside an older project of that name and an unrelated new one; the read before the device executed it',{late:true},async(w,t)=>{
  const d=w.doc;w.device.projects.push({id:'project-old',name:'Synthetic new',feature_count:1,point_count:1,line_count:0});d.catalog();await ready(w);
  w.hold(r=>r.action==='create_project');await createTap(w);await submitNew(w);
  await w.step('the create reaches the device; another session adds an unrelated project; the answer is lost',()=>{w.deliver(find(w,'create_project'));w.device.projects.push({id:'project-other',name:'Synthetic other',feature_count:0,point_count:0,line_count:0});return w.lose(w.requests.find(r=>r.action==='create_project'));});
  w.holds.length=0;await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
  t.ok('candidates are counted by name among the NEW ids only: 1; nothing selected or activated',/projects\.create_candidates.*: 1\./.test(note.text)&&!writes(w).includes('select_project')&&w.device.active===PA.id,noteText(note));
  const w2=new World({late:true,mutate:MUTATION}),d2=w2.doc;await ready(w2);w2.hold(r=>r.action==='create_project');await createTap(w2);await submitNew(w2);
  await w2.step('the browser loses the create while it is still on its way',()=>w2.lose(w2.requests.find(r=>r.action==='create_project')));w2.holds.length=0;await w2.step('1 s',()=>w2.advance(1000));
  const early=createNote(d2);await w2.step('only now the device executes the create',()=>{w2.deliverLate(w2.requests.find(r=>r.action==='create_project'));});await w2.step('5 s',()=>w2.advance(5000));
  t.ok('the read came first: “… new projects with this name: 0” - what the read showed; never a select, never a resend',/projects\.create_candidates.*: 0\./.test(early.text)&&w2.requests.filter(r=>r.method==='POST').length===1&&!w2.violations.length,noteText(early));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('LOST-CREATE-BASE','E3 (Task 3.2): a lost create counted against the list the page knew (an older base, a duplicate name created elsewhere)',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.device.projects.push({id:'project-elsewhere',name:'Synthetic new',feature_count:0,point_count:0,line_count:0});
  await lostCreate(w);await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
  t.ok('the page’s base did not know the other one: both count as new, worded as a count - nothing chosen for the user',/projects\.create_candidates.*: 2\./.test(note.text)&&!writes(w).includes('select_project')&&d.api.searchQuery()==='Synthetic new',noteText(note));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('LOST-CREATE-RESTART','E3 (Task 3.2): the device restarts after it received the create; the read finds the survey loading',{},async(w,t)=>{
  await ready(w);const d=w.doc,before=renders(w);w.hold(r=>r.action==='create_project');await createTap(w);await submitNew(w);
  await w.step('the create reaches the device; the device restarts (its connection dies)',()=>{w.deliver(find(w,'create_project'));w.device.restart({apply:true});return w.lose(w.requests.find(r=>r.action==='create_project'));});
  w.holds.length=0;await w.step('1 s',()=>w.advance(1000));const note=createNote(d);
  t.ok('“no answer yet” plus “the device could not be asked”; no select, no filter, no render',/projects\.unconfirmed/.test(note.text)&&/projects\.check_failed/.test(note.text)&&!writes(w).includes('select_project')&&d.api.searchQuery()===''&&renders(w)===before,noteText(note));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
probe('N6-OLDER-RECOVERY','E3 (N6): the recovery read of an older run arrives after a newer run began: it neither filters nor renders',{},async(w,t)=>{
  await ready(w);const d=w.doc;w.hold(r=>r.action==='create_project'||r.method==='GET'&&r.path==='/api/tracking');await createTap(w,'run 1');await submitNew(w,'Synthetic one');
  await w.step('run 1’s answer is lost; its recovery read is held',()=>{w.deliver(find(w,'create_project'));return w.lose(w.requests.find(r=>r.action==='create_project'));});
  w.holds.length=0;w.hold(r=>r.method==='GET'&&r.path==='/api/tracking');await createTap(w,'run 2');await submitNew(w,'Synthetic two');await w.step('1 s',()=>w.advance(1000));
  const before=renders(w);await w.step('run 1’s recovery read arrives',()=>w.release(find(w,r=>r.path==='/api/tracking'&&r.method==='GET')));await w.step('1 s',()=>w.advance(1000));
  t.ok('the older run neither filters the list nor renders; its count stays under its own key',d.api.searchQuery()===''&&renders(w)===before&&/projects\.create_candidates/.test(d.last('project-create:1').text),`query “${d.api.searchQuery()}” ${noteText(d.last('project-create:1'))}`);
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
// R-243 (fix round 1 of R-240, review P2-1): the recovery of a retired run seeds nothing. Its candidates read is held; an
// accepted change of the active project or of the boot retires the run (or a newer choice supersedes its choice), then the read answers: no cached catalogue, no
// filter, no render. The other order (the read answers first, then the change) keeps the recovery as before.
probe('LOST-CREATE-RETIRED','R-243: a lost create whose run retires while its candidates read is held seeds nothing; the other order as before',{},async(w0,t)=>{
  const causes=[['active project',st=>st.set({live:Object.assign({},st.state.live,{active_project:{id:PB.id,name:PB.name}})})],['boot',st=>st.set({live:Object.assign({},st.state.live,{system:Object.assign({},st.state.live.system,{boot_id:'boot-9'})})})],['newer choice',(st,d)=>{d.api.projectChoice(new d.context.AbortController().signal);}]];
  for(const [order,[cause,change]] of [['retired first',causes[0]],['retired first',causes[1]],['retired first',causes[2]],['answer first',causes[0]]]){
    const w=new World({mutate:MUTATION}),label=`${order} (${cause})`;await ready(w);const before=renders(w);
    w.hold(r=>r.action==='create_project'||r.method==='GET'&&r.path==='/api/tracking');await createTap(w);await submitNew(w,'Synthetic new');const d=w.doc;
    await w.step('the create reaches the device; its answer is lost; the candidates read is held',()=>{w.deliver(find(w,'create_project'));return w.lose(w.requests.find(r=>r.action==='create_project'));});
    w.holds.length=0;const read=()=>w.release(find(w,r=>r.path==='/api/tracking'&&r.method==='GET'));
    if(order==='answer first'){await w.step('the candidates read answers',read);await w.step('an accepted '+cause+' change',()=>change(d.api.store,d));}
    else{await w.step('an accepted '+cause+' change retires the run',()=>change(d.api.store,d));await w.step('the candidates read answers',read);}
    await w.step('1 s',()=>w.advance(1000));const seeded=w.lines.some(l=>/cachePut\(projects\)/.test(l));
    if(order==='answer first')t.ok(`${label}: Current is seeded, filtered and rendered once`,seeded&&d.api.searchQuery()==='Synthetic new'&&renders(w)===before+1,`cache ${seeded} query “${d.api.searchQuery()}” renders ${renders(w)-before}`);
    else t.ok(`${label}: no cached catalogue, no filter, no render`,!seeded&&d.api.searchQuery()===''&&renders(w)===before,`cache ${seeded} query “${d.api.searchQuery()}” renders ${renders(w)-before}`);
    t.ok(`${label}: never resent, never a select`,writes(w).join()==='create_project',writes(w).join());
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});
probe('LOST-SELECT','E3 (Task 3.2): a lost select: one select, never resent; the page words what the list read shows, never “activated”',{},async(w0,t)=>{
  for(const applied of [true,false]){const w=new World({mutate:MUTATION}),d=w.doc,label=applied?'applied':'not applied';await ready(w);w.hold(r=>r.action==='select_project');await createTap(w);await submitNew(w);
    await w.step(applied?'the select reaches the device; its answer is lost':'the select is lost on its way',()=>{if(applied)w.deliver(find(w,'select_project'));return w.lose(w.requests.find(r=>r.action==='select_project'));});
    w.holds.length=0;await w.step('1 s',()=>w.advance(1000));const note=createNote(d),made=madeNamed(w,'Synthetic new');
    t.ok(`${label}: one select, never resent`,writes(w).join()==='create_project,select_project',writes(w).join());
    t.ok(`${label}: ${applied?'“created · Active” (what the list shows), not “created and activated”':'“created; it is not active”'}`,applied?note.kind==='ok'&&/projects\.created⟧.*projects\.active⟧/.test(note.text)&&!/created_active/.test(note.text):note.kind==='warn'&&/projects\.created_inactive/.test(note.text),noteText(note));
    t.ok(`${label}: the project page once`,d.navigations.join()==='project/'+made.id,d.navigations.join());
    t.ok(`${label}: no invariant violated`,!w.violations.length,w.violations.join(' ; '));}
});

// Fix round 1 (review P2-2): the select's choice ends after its emission (another session's activation is accepted); the
// select's own answer never comes back - the run's "Creating project …" notice does not stay "running".
probe('RETIRED-SELECT','E3 (fix 1, P2-2): a retired select error settles or removes the running notice',{},async(w,t)=>{
  const d=w.doc;await ready(w);w.hold(r=>r.action==='select_project');await createTap(w);await submitNew(w);
  await w.step('the select reaches the device; its answer is held',()=>{w.deliver(find(w,'select_project'));});
  await w.step('another session activates project B; a live packet shows it',()=>{w.device.active=PB.id;d.live();});
  w.holds.length=0;await w.step('the select’s answer is lost',()=>w.lose(w.requests.find(r=>r.action==='select_project')));await w.step('10 min',()=>w.advance(600000));
  const note=createNote(d);
  t.ok('the run’s notice is not left “running”',note&&note.kind!=='running',noteText(note));
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});
// Fix round 1 (review P2-1): a lost create started from the Archive tab: Current with the name filter, not Archive.
probe('LOST-CREATE-ARCHIVE','E3 (fix 1, P2-1): a lost create started from Archive goes to Current with the name filter',{},async(w,t)=>{
  await ready(w);const d=w.doc;d.routePath='archive';const before=renders(w);await lostCreate(w);await w.step('1 s',()=>w.advance(1000));
  t.ok('the name filter of Current is set and the app goes to Current (no render of Archive)',d.api.searchQuery()==='Synthetic new'&&d.navigations.join()==='replace /#projects'&&renders(w)===before,`“${d.api.searchQuery()}” ${d.navigations.join()} renders ${renders(w)-before}`);
  t.ok('never resent, never a select',writes(w).join()==='create_project',writes(w).join());
  t.ok('no invariant violated',!w.violations.length,w.violations.join(' ; '));
});

// ============================================================================================ #116 E4 fix round 4 (R-244)
// Current reads nothing on its own. At every paint (the first one too) and with every live packet it compares its list
// with the live data - active project and its point/line counts, exactly - and shows "not confirmed" + Reload on a
// mismatch or while its route's last list read failed. Reload = one mount through the route cache, never beside a
// running read, never after Current or the document ended. The invariants C2/C3/C5 run in every step.
const routeReads=w=>w.requests.filter(r=>r.routeRead).length;
const noted=w=>Boolean(w.doc.current&&w.doc.current.doubt);
const C=(w,t,label)=>t.ok(label+': no Current invariant violated',!w.violations.length,w.violations.join(' ; '));
const reload=w=>w.step('Current: “Reload”',()=>w.doc.current.reload());
const packets=(w,n,ms)=>w.step(n+' live packets over '+ms/60000+' min',async()=>{for(let i=0;i<n;i++){w.doc.live();await w.advance(ms/n);}});
// The device's catalogue lags behind its live data: every list read shows this snapshot until the returned function ends it.
const staleCatalog=(w,patch)=>{const real=Device.prototype.catalog.bind(w.device);w.device.catalog=()=>Object.assign(real(),patch(real()));return()=>{delete w.device.catalog;};};
const currentWorld=async()=>{const w=new World({mutate:MUTATION,current:true});w.device.liveCounts=true;await ready(w);return w;};
probe('CUR-FIRST-PAINT','R-244: Current mounts with A/12 against live B/90 (or A/90): the note from the first paint on, no read of its own; Reload reads once and the confirming read clears it',{current:true},async(w0,t)=>{
  for(const order of ['another active project','other counts']){const w=await currentWorld(),d=w.doc;
    t.ok(order+': list and live data agree: no note',!noted(w)&&d.current.paints===1,`note ${noted(w)}, paints ${d.current.paints}`);
    await w.step('leave Current',()=>d.navigate('device'));
    await w.step(order==='another active project'?'another session activates B and records in it; a live packet shows B/90':'another session records in A; a live packet shows A/90',()=>{
      if(order==='another active project')w.device.active=PB.id;w.device.projects.find(p=>p.id===w.device.active).point_count=90;d.live();});
    const fix=staleCatalog(w,()=>({projects:[{id:'project-a',name:'Synthetic A',feature_count:12,point_count:12,line_count:1},{id:'project-b',name:'Synthetic B',feature_count:3,point_count:3,line_count:0}],active_project_id:PA.id}));
    const unhold=w.hold(r=>r.routeRead),reads=routeReads(w);await w.step('back to Current: its first paint is the cached A/12 list; its route read is held',()=>d.navigate('projects'));
    t.ok(order+': the first paint shows the note; one route read',noted(w)&&d.current.paints===1&&routeReads(w)===reads+1,`note ${noted(w)}, paints ${d.current.paints}, ${routeReads(w)-reads} reads`);
    unhold();await w.step('the route read answers with the lagging list',()=>w.release(find(w,r=>r.routeRead)));
    await packets(w,10,3600000);
    t.ok(order+': an hour of live packets reads nothing; the note stays',routeReads(w)===reads+1&&noted(w),`${routeReads(w)-reads} reads, note ${noted(w)}`);
    fix();await reload(w);await w.step('1 s',()=>w.advance(1000));
    t.ok(order+': Reload reads once; the confirming read clears the note',routeReads(w)===reads+2&&!noted(w),`${routeReads(w)-reads} reads, note ${noted(w)}`);C(w,t,order);}
});
probe('CUR-READ-FAILED','R-244: a failed route read shows the note at once and keeps it (also on a cached render); Reload during a running read sends nothing; an accepted read clears it',{current:true},async(w0,t)=>{
  const w=await currentWorld(),d=w.doc;let unhold=w.hold(r=>r.routeRead);const reads=routeReads(w);
  await w.step('Current mounts anew; its route read is held',()=>d.navigate('projects'));await w.step('the route read fails (network)',()=>w.lose(find(w,r=>r.routeRead)));
  t.ok('the note at once',noted(w),String(noted(w)));
  await w.step('an hour without anything',()=>w.advance(3600000));t.ok('silence reads nothing; the note stays',routeReads(w)===reads+1&&noted(w),`${routeReads(w)-reads} reads, note ${noted(w)}`);
  await reload(w);t.ok('Reload: one route read (held)',routeReads(w)===reads+2,String(routeReads(w)-reads));
  await reload(w);await reload(w);t.ok('Reload while that read runs sends nothing',routeReads(w)===reads+2,String(routeReads(w)-reads));
  t.ok('the cached render of the new mount keeps the note',noted(w),String(noted(w)));
  unhold();await w.step('the read answers',()=>w.release(find(w,r=>r.routeRead)));t.ok('the accepted read clears the note',!noted(w),String(noted(w)));
  unhold=w.hold(r=>r.routeRead);await w.step('leave Current and come back; the route read is held',()=>{d.navigate('device');d.navigate('projects');});
  await w.step('the route read is refused (503)',()=>w.release(find(w,r=>r.routeRead),{status:503,json:{error:'survey_loading'}}));t.ok('a refused read shows the note',noted(w),String(noted(w)));
  await w.step('leave Current and come back; the route read is held',()=>{d.navigate('device');d.navigate('projects');});
  t.ok('the first (cached) paint of the new Current keeps the note',noted(w)&&d.current.paints===1,`note ${noted(w)}, paints ${d.current.paints}`);
  unhold();await w.step('the read answers',()=>w.release(find(w,r=>r.routeRead)));t.ok('cleared by the accepted read',!noted(w),String(noted(w)));C(w,t,'failed');
});
probe('CUR-ENDED','R-244: after pagehide or after Current ended: no read, no paint - also for a running route read and for Reload',{current:true},async(w0,t)=>{
  for(const end of ['pagehide','navigation']){const w=await currentWorld(),d=w.doc;const unhold=w.hold(r=>r.routeRead);
    await w.step('Current mounts anew; its route read is held',()=>d.navigate('projects'));const view=d.current,reads=routeReads(w),marks=view.marks,paints=view.paints,mounts=renders(w);
    await w.step(end==='pagehide'?'pagehide':'navigate to the device page',()=>end==='pagehide'?d.pagehide():d.navigate('device'));unhold();
    await w.step('another session activates B; live packets',async()=>{w.device.active=PB.id;d.live();await w.advance(1000);d.live();});
    await w.step('Reload on the ended Current',()=>view.reload());await w.step('1 min',()=>w.advance(60000));
    t.ok(end+': no read, no paint, no note, no mount',routeReads(w)===reads&&view.marks===marks&&view.paints===paints&&!view.doubt&&renders(w)===mounts,`${routeReads(w)-reads} reads, ${view.marks-marks} marks, ${view.paints-paints} paints, ${renders(w)-mounts} mounts`);
    t.ok(end+': the held route read was given up, not answered',w.requests.filter(r=>r.routeRead).every(r=>r.clientSettled),'');C(w,t,end);}
});
probe('CUR-E3','R-244: “New project” + activate while Current shows the note and its route read runs: 1 create, 1 select, never cancelled',{current:true},async(w0,t)=>{
  const w=await currentWorld(),d=w.doc;const unhold=w.hold(r=>r.routeRead);
  await w.step('another session activates B; a live packet shows it',()=>{w.device.active=PB.id;d.live();});
  await w.step('Current mounts anew; its route read is held',()=>d.navigate('projects'));t.ok('the note shows',noted(w),String(noted(w)));
  await createTap(w);await submitNew(w,'Synthetic new');unhold();await w.step('the route read answers',()=>w.release(find(w,r=>r.routeRead)));await w.step('1 s',()=>w.advance(1000));
  const made=w.device.projects.find(p=>p.name==='Synthetic new');
  t.ok('one create, one select; the new project is active',writes(w).join()==='create_project,select_project'&&made&&w.device.active===made.id,`${writes(w).join()} active ${w.device.active}`);
  t.ok('the select was answered, not cancelled',w.requests.filter(r=>r.action==='select_project').every(r=>r.clientResult&&r.clientResult.kind==='ok'),JSON.stringify(w.requests.filter(r=>r.action==='select_project').map(r=>r.clientResult)));C(w,t,'E3');
});
async function runScenario(id,{trace=false}={}){
  const s=SCENARIOS.get(id);if(!s)throw new Error('no scenario '+id);
  const w=new World(Object.assign({},s.options,{mutate:MUTATION})),checks=[],notes=[],allowed=[];
  const t={ok(label,condition,detail){checks.push([Boolean(condition),label,detail===undefined?null:String(detail)]);},note(text){notes.push(text);},allow(pattern){allowed.push(pattern);}};
  try{await s.body(w,t);}catch(error){checks.push([false,'the scenario ran through',String(error&&error.stack||error).split('\n').slice(0,3).join(' | ')]);}
  await drain();
  const d=w.doc,violations=w.violations.filter(v=>!allowed.some(p=>p.test(v))),ok=!violations.length&&checks.every(c=>c[0]);
  return{id,title:s.title,ok,checks,violations,limits:[...new Set(w.limits)],notes,
    writes:w.requests.filter(r=>r.method!=='GET').map(r=>r.label+(r.clientResult?' -> '+(r.clientResult.kind==='status'?r.clientResult.status+' '+(r.clientResult.code||''):r.clientResult.kind):' (open)')),
    reads:{observations:lineReads(w),progress:progressReads(w),catalogue:catalogReads(w)},owner:d.owner(),transitions:w.docs.map(x=>x.transitions),
    notices:d.feedback.map(f=>({key:f.key,kind:f.kind,text:f.text})),trace:trace||!ok&&!MUTATION?w.lines:undefined};
}

module.exports={World,Device,Doc,drain,file,TREES,TAG,MAINTENANCE,KIND_ACTION,SCENARIOS,runScenario,setMutation:edits=>{MUTATION=edits;}};

if(require.main===module)(async()=>{
  const args=process.argv.slice(2),arg=name=>{const i=args.indexOf('--'+name);return i<0?null:args[i+1];};
  const only=arg('only'),mutant=arg('mutant'),trace=args.includes('--trace');
  if(mutant){const {MUTANTS}=require('./storage_owner_mutants');if(!MUTANTS[mutant])throw new Error('no mutant '+mutant);MUTATION=MUTANTS[mutant].edits;}
  for(const id of only?only.split(','):[...SCENARIOS.keys()])process.stdout.write(JSON.stringify(await runScenario(id,{trace}))+'\n');
})().catch(error=>{console.error(error);process.exit(2);});
