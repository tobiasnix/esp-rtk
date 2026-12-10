// SPDX-License-Identifier: AGPL-3.0-only
// Plan #120 unit A (RecorderSession): the session's recorder owner as it ships. Loads src/15-store-api.js (the W0 write
// boundary) and src/86-diagnostics.js unchanged into one vm context - only the log and RTCM panes stand in as empty panes -
// with a manual clock, a network where every request is delivered, answered or lost one by one, a device model after
// field_diagnostics.py (also a full event queue and a serial per status snapshot) and a kit/shell stand-in (the old page ends,
// then the new one mounts; also overlapping pages; every DOM assignment counts as a mutation, also with the same value).
// The tr stand-in returns the key: states are recognised by key, never by English text. Taken over from the executed
// prototype of the plan (reports/plan-120/r4/probes: harness.js, probes.js, fuzz.js).
// Runs (1) the named sequences - the LIMIT ones only as output - and (2) 300 seeded walks of 80 steps (seed 1) with the
// invariants I1-I13 after every step and I7 at the end on the existing page. Ends with "diag-recorder-walk=ok".
//   node tests/diag_recorder_walk.js [--only <text>] [--mutant <name in MUTANTS>] [--runs N] [--steps N] [--seed N] [--show N]
//   (--mutant breaks one rule again in memory; the named sequences or the walks must then fail)
'use strict';
// A2: automatic reads run only with a fresh idle gate; the sequence "poll · pauses ..." and the gate events of the walks run.
const GATED=true;
const vm=require('vm'),fs=require('fs'),path=require('path'),crypto=require('crypto');
const REPO=path.resolve(__dirname,'..'),W0_FILE=path.join(REPO,'src/15-store-api.js'),PAGE_FILE=path.join(REPO,'src/86-diagnostics.js'),W0_TEXT=fs.readFileSync(W0_FILE,'utf8');
const args=process.argv.slice(2),arg=(name,fallback=null)=>{const i=args.indexOf('--'+name);return i<0?fallback:args[i+1];},flag=name=>args.includes('--'+name);
const ONLY=arg('only'),MUTANT=arg('mutant'),RUNS=Number(arg('runs',300)),STEPS=Number(arg('steps',80)),SEED=Number(arg('seed',1)),SHOW=Number(arg('show',1)),LATE=false,THROUGH=false,OLD=false;
const FD='/api/field-diagnostics';

// ======== harness ========
const drain=async(turns=3)=>{for(let i=0;i<turns;i++)await new Promise(resolve=>setImmediate(resolve));};
function w0Identity(){const text=W0_TEXT;return{file:W0_FILE,sha256:crypto.createHash('sha256').update(text).digest('hex'),hasNotEmitted:text.includes('notEmitted:true')};}

function createWorld(options={}){
  const device=options.device||createDevice(),world={device,options,violations:[],log:[],notices:[],handoffs:[],dialogs:[],pages:[],intents:[],gen:-1,documentLeft:null,lateWrites:[],mountErrors:[],mutations:0,uncertainSince:null,ownerSerial:null};
  // ---- clock ----
  const clock=world.clock={now:1000,timers:new Map(),seq:0};
  const setT=(fn,ms,every)=>{const id=++clock.seq;clock.timers.set(id,{id,at:clock.now+Math.max(0,ms||0),fn,every:every?Math.max(1,ms||0):0});return id;};
  world.advance=async ms=>{const end=clock.now+ms;for(;;){let next=null;for(const t of clock.timers.values())if(t.at<=end&&(!next||t.at<next.at||t.at===next.at&&t.id<next.id))next=t;if(!next)break;clock.now=Math.max(clock.now,next.at);if(next.every)next.at+=next.every;else clock.timers.delete(next.id);try{next.fn();}catch(error){world.violations.push('timer threw: '+error.message);}await drain(1);}clock.now=end;await drain();};
  // ---- network ----
  const net=world.net={requests:[],serial:0};
  const fdPath='/api/field-diagnostics';
  const open=req=>req.state==='pending'||req.state==='processed';
  net.pending=filter=>net.requests.filter(req=>open(req)&&!req.clientDone&&(!filter||filter(req)));
  net.count=(method,pathname)=>net.requests.filter(req=>req.method===method&&req.path===pathname).length;
  net.find=(method,pathname)=>net.pending(req=>req.method===method&&req.path===pathname)[0];
  function fakeResponse(answer){const body=answer.body,text=typeof body==='string'?body:JSON.stringify(body);return{status:answer.status,ok:answer.status>=200&&answer.status<300,body:true,json:async()=>JSON.parse(text),text:async()=>text,blob:async()=>new Blob([text],{type:answer.type||'application/json'}),arrayBuffer:async()=>new TextEncoder().encode(text).buffer};}
  function fetchStub(pathname,init={}){
    const req={id:++net.serial,method:(init.method||'GET').toUpperCase(),path:String(pathname).split('?')[0],query:String(pathname).split('?')[1]||'',body:init.body,headers:init.headers||{},state:'pending',clientDone:false,answer:null,at:clock.now,gen:world.gen};
    // Flight rules observed at the moment a request leaves the browser.
    // The export of a page that already ended counts as over: its request is aborted in the same abort dispatch.
    const flying=(method,p)=>net.pending(r=>r.method===method&&r.path===p&&(p!==fdPath+'/export'||!world.pages[r.gen].controller.signal.aborted)).length;
    if(req.path===fdPath&&req.method==='GET'){if(!world.pageAlive())world.violations.push('I6 recorder GET issued without a living diagnostics page');if(flying('GET',fdPath))world.violations.push('I1 two recorder GETs in flight');if(flying('POST',fdPath))world.violations.push('I1 recorder GET issued while a recorder POST is in flight');if(flying('GET',fdPath+'/export'))world.violations.push('I1 recorder GET issued while the export is in flight');}
    if(req.path===fdPath&&req.method==='POST'){if(flying('POST',fdPath))world.violations.push('I1 two recorder POSTs in flight');if(flying('GET',fdPath+'/export'))world.violations.push('I1 recorder POST issued while the export is in flight');const action=(()=>{try{return JSON.parse(req.body).action;}catch(_){return'?';}})();req.action=action;const intent=world.intents.filter(item=>!item.consumed&&item.action===action&&!world.pages[item.gen].controller.signal.aborted).pop();if(!intent)world.violations.push('I3 recorder POST '+action+' without an accepted tap on a living page');else intent.consumed=true;}
    if(req.path===fdPath+'/export'&&flying('POST',fdPath))world.violations.push('I1 export issued while a recorder POST is in flight');
    if(req.path==='/gnss'&&req.method==='POST'&&!(world.lastSend&&world.lastSend.kitAlive()))world.violations.push('I3 console POST emitted after its pane ended');
    net.requests.push(req);world.log.push(`  -> ${req.method} ${req.path}${req.action?' '+req.action:''} #${req.id}`);
    return new Promise((resolve,reject)=>{req.resolve=resolve;req.reject=reject;const signal=init.signal;
      if(signal){const abort=()=>{if(req.clientDone)return;req.clientDone=true;req.clientAborted=true;uncertain(req);world.log.push(`  xx aborted by the client: ${req.method} ${req.path} #${req.id}`);const error=new Error('The operation was aborted.');error.name='AbortError';reject(error);};if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});}
      if(world.auto&&world.auto(req))queueMicrotask(()=>{if(open(req)&&!req.clientDone){net.deliver(req);net.answer(req);}});});
  }
  // The device receives and executes the request (its answer is computed now), the answer travels separately.
  net.deliver=req=>{if(req.state!=='pending')return false;req.answer=device.handle(req);req.state='processed';world.log.push(`  .. device executed ${req.method} ${req.path}${req.action?' '+req.action:''} #${req.id} -> ${req.answer.status}`);return true;};
  // An emitted recorder write that ends without a 2xx answer leaves the outcome uncertain until a read issued later is answered.
  const uncertain=req=>{if(req.method==='POST'&&req.path===fdPath)world.uncertainSince=net.serial;};
  net.answer=req=>{if(req.state==='pending')net.deliver(req);if(req.clientDone)return false;req.clientDone=true;req.state='answered';if(req.answer.status>=300)uncertain(req);else if(req.method==='GET'&&(req.path===fdPath||req.path==='/status')&&world.uncertainSince!==null&&req.id>world.uncertainSince)world.uncertainSince=null;world.log.push(`  <- ${req.answer.status} ${req.method} ${req.path} #${req.id}`);req.resolve(fakeResponse(req.answer));return true;};
  // The answer (or the request itself) is lost: the browser reports a network error.
  net.lose=req=>{if(req.clientDone)return false;req.clientDone=true;req.lost=true;uncertain(req);world.log.push(`  <- network error ${req.method} ${req.path} #${req.id} (device ${req.state==='processed'?'had executed it':'never saw it'})`);req.reject(new TypeError('Failed to fetch'));return true;};
  // ---- DOM / kit stand-in ----
  const pageOf=gen=>world.pages[gen],dead=node=>node.gen>=0&&pageOf(node.gen)&&pageOf(node.gen).controller.signal.aborted;
  // Every write counts as a DOM mutation, as a MutationObserver sees it: setting hidden, class, text or an attribute records
  // a mutation even when the value is the same; only code that compares first leaves the DOM untouched.
  let nodeSerial=0;const wrote=(node,what)=>{world.mutations++;if(world.traceMutations)world.traceMutations.push(what);if(dead(node))world.lateWrites.push(`page #${node.gen} (ended) written: ${what}`);};
  class FakeNode{
    constructor(tag,attrs={},children=[]){this.tag=tag;this.serial=++nodeSerial;this.gen=world.gen;this.attrs={};this.kids=[];this._text='';this._class='';this._hidden=false;this._disabled=false;this.listeners={};this.isConnected=true;this.style={};this.dataset={};this.classList={add:()=>{},toggle:()=>{},contains:()=>false};
      for(const [key,value] of Object.entries(attrs||{})){if(key==='text'||key==='textRaw')this._text=String(value??'');else if(key==='class')this._class=value;else if(key==='hidden')this._hidden=Boolean(value);else if(key==='id')this.id=value;else if(/^on/.test(key))this.listeners[key.slice(2)]=value;else this.attrs[key]=value;}
      this.kids=children.flat(Infinity).filter(item=>item!=null);}
    get textContent(){return this._text;}set textContent(value){wrote(this,'text');this._text=String(value);}
    get className(){return this._class;}set className(value){wrote(this,'class');this._class=value;}
    get hidden(){return this._hidden;}set hidden(value){wrote(this,'hidden');this._hidden=Boolean(value);}
    get disabled(){return this._disabled;}set disabled(value){wrote(this,'disabled');this._disabled=Boolean(value);}
    get children(){return this.kids;}
    append(...nodes){wrote(this,'append');this.kids.push(...nodes.flat(Infinity).filter(item=>item!=null));}
    remove(){}focus(){}click(){if(dead(this))world.lateWrites.push(`page #${this.gen} (ended) handed over a file`);world.handoffs.push({name:this.attrs.download,gen:this.gen});}
    setAttribute(name,value){wrote(this,'attr '+name);this.attrs[name]=String(value);}getAttribute(name){return name in this.attrs?this.attrs[name]:null;}removeAttribute(name){if(name in this.attrs){wrote(this,'attr -'+name);delete this.attrs[name];}}hasAttribute(name){return name in this.attrs;}
    addEventListener(){}removeEventListener(){}querySelector(){return null;}querySelectorAll(){return[];}getBoundingClientRect(){return{top:0,bottom:0};}
  }
  const h=(tag,attrs,...children)=>new FakeNode(tag,attrs,children);
  const replace=(host,...nodes)=>{wrote(host,'replace');host.kids=nodes.flat(Infinity).filter(item=>item!=null);};
  const signature=model=>JSON.stringify(model,(key,value)=>key==='signal'||typeof value==='function'?undefined:value instanceof FakeNode?{$node:value.serial}:value);
  const component=(node,model)=>{node.model=Object.assign({},model);const owner=model.signal;let painted=signature(node.model);node.kitAlive=()=>!(owner&&owner.aborted);node.update=next=>{node.model=Object.assign({},node.model,next);if(!node.kitAlive())return false;const now=signature(node.model);if(now===painted)return false;painted=now;wrote(node,'kit update');return true;};return node;};
  const button=(kind,model={})=>{const node=component(h('button'),Object.assign({kind},model));node.isButton=true;node.activate=()=>{if(!node.kitAlive())return'dead';if(node.model.disabled)return'disabled';return node.model.onActivate?node.model.onActivate({currentTarget:node}):undefined;};return node;};
  const ui={button,
    card:model=>{const node=component(h('section'),model||{});node.kids=[model&&model.content||[]].flat(Infinity).filter(item=>item!=null);return node;},
    disclosure:model=>{const node=component(h('details'),model);node.kids=[model.content||[]].flat(Infinity).filter(item=>item!=null);node.toggle=value=>{if(node.kitAlive()&&model.onToggle)model.onToggle(value);};return node;},
    field:model=>{const node=component(h('label'),model);node.input={value:model.value||'',disabled:false};return node;},
    listRow:model=>{const node=button('row',model);return node;},
    callout:(kind,content,model={})=>component(h('aside'),Object.assign({kind,content},model)),
    stateMark:state=>component(h('span'),{state}),metric:(label,value)=>component(h('div'),{label,value}),
    tabs:model=>{const node=component(h('div'),model);node.gen=world.gen;node.select=async id=>{if(!node.kitAlive()||node.model.value===id)return false;if(node.model.beforeChange&&node.model.beforeChange(id)!==true)return false;node.model.value=id;if(node.model.onChange)node.model.onChange(id);return true;};world.tabs=node;return node;},
    confirm:model=>{let done;const result=new Promise(resolve=>{done=resolve;}),dialog={model,gen:world.gen,open:true,settle:value=>{if(!dialog.open)return;dialog.open=false;done(value);}};world.dialogs.push(dialog);if(model.signal){const close=()=>{if(world.options.confirmIgnoresAbort)return;queueMicrotask(()=>dialog.settle(false));};if(model.signal.aborted)close();else model.signal.addEventListener('abort',close,{once:true});}return{result};}};
  // ---- shell stand-in ----
  const main=h('main');main.gen=-1;
  const liveBindings=new Set(),shell=world.shell={route:{view:'diagnostics',path:'device/diagnostics/field',params:{focus:'field'}},active:null,hidden:false,online:true};
  // renderRoute: abort the previous controller, create the next one, mount synchronously up to the mount's first await.
  shell.render=()=>{if(world.documentLeft)return;if(shell.endEarlier)shell.endEarlier();if(shell.active)shell.active.abort();shell.active=new AbortController();const controller=shell.active;world.gen=world.pages.length;world.pages.push({controller,route:shell.route.path,diag:shell.route.view==='diagnostics'});world.log.push(`  == page #${world.gen} mounts ${shell.route.path}`);if(shell.route.view!=='diagnostics'){replace(main,h('p',{text:'another page'}));return;}const page=world.pages[world.gen];context.mountDiagnostics(shell.route,controller.signal).catch(error=>{page.failed=true;if(!controller.signal.aborted&&error.name!=='AbortError')world.mountErrors.push({gen:world.pages.indexOf(page),message:error.message});});};
  shell.end=()=>{shell.endEarlier();if(shell.active&&!shell.active.signal.aborted){world.log.push(`  == page #${world.gen} ends`);shell.active.abort();}};
  // Not what renderRoute does today (it aborts first): a new page instance mounts while the earlier one still lives, and the
  // earlier one ends later (at the latest with the next ordinary page end). The owner must not depend on the shell's order.
  // Nodes the earlier page creates during the overlap are booked on the newer page; the walks therefore start an overlap only
  // from a completely mounted page.
  shell.earlier=[];shell.overlap=focus=>{const earlier=shell.active&&!shell.active.signal.aborted?{controller:shell.active,gen:world.gen}:null;shell.active=null;const keep=shell.earlier;shell.earlier=[];shell.go(focus||'field');shell.earlier=keep;if(earlier)shell.earlier.push(earlier);};
  shell.endEarlier=()=>{for(const page of shell.earlier.splice(0)){world.log.push(`  == earlier page #${page.gen} ends`);page.controller.abort();}};
  shell.go=focus=>{shell.route={view:'diagnostics',path:'device/diagnostics/'+focus,params:{focus}};shell.render();};
  shell.leave=()=>{shell.route={view:'device-info',path:'device/status',params:{}};shell.render();};
  shell.hide=()=>{shell.hidden=true;shell.end();};shell.show=()=>{shell.hidden=false;shell.render();};
  shell.offline=()=>{shell.online=false;shell.end();};shell.goOnline=()=>{shell.online=true;shell.render();};
  world.pageAlive=()=>Boolean(shell.active)&&!shell.active.signal.aborted&&world.pages[world.gen].diag;
  // Any diagnostics page instance alive, including an overlapped earlier one.
  world.anyPageAlive=()=>world.pages.some(page=>page.diag&&!page.controller.signal.aborted);
  // ---- live state and gate ----
  world.link='live';
  world.live=packet=>{const store=run('store');store.set({live:Object.assign({system:{boot_id:device.boot}},packet)});for(const fn of [...liveBindings])fn(store.state.live);};
  // ---- notices ----
  // A notice raised inside a tap belongs to the tapping page; any later one to the page that started the last write.
  const notice=(kind,text)=>{const g=world.tapping!=null?world.tapping:world.writeGen,owner=g==null?null:pageOf(g),late=Boolean(owner)&&owner.controller.signal.aborted;world.notices.push({kind,text:String(text&&text.message||text),at:clock.now,initiatingPage:g,afterItsPageEnded:late});world.log.push(`  !! notice ${kind}: ${String(text&&text.message||text)}${late?'  (AFTER its page ended)':''}`);};
  // ---- context ----
  const sandbox={console,AbortController,AbortSignal,DOMException,Blob,File,TextEncoder,URL:{createObjectURL:()=>{if(world.options.objectUrlThrows)throw new Error('object url refused');return'blob:synthetic';},revokeObjectURL:()=>{}},queueMicrotask,encodeURIComponent,
    setTimeout:(fn,ms)=>setT(fn,ms,false),clearTimeout:id=>clock.timers.delete(id),setInterval:(fn,ms)=>setT(fn,ms,true),clearInterval:id=>clock.timers.delete(id),performance:{now:()=>clock.now},
    fetch:fetchStub,location:{hash:'#device/diagnostics/field',pathname:'/ui-v2',search:'',replace:target=>{world.documentLeft=target;world.log.push('  == the document leaves: '+target);if(shell.active)shell.active.abort();}},
    navigator:{onLine:true},isSecureContext:false,addEventListener:()=>{},removeEventListener:()=>{},document:{get hidden(){return shell.hidden;},body:h('body')},main,h,replace,ui,shell:{replaceRoute:(next,signal)=>{if(signal.aborted)return null;shell.route=Object.assign({},shell.route,{path:next});return shell.route;}},
    tr:key=>key,localText:value=>value,trText:key=>key,
    restartHoldActive:()=>false,modal:async()=>false,observeCapacity:()=>{},
    liveView:()=>({link:world.link,never:false}),livePollIntervalMs:()=>5000,currentRoute:()=>shell.route,measurementRequestActive:false,
    bindLive:(signal,fn)=>{if(signal.aborted)return;liveBindings.add(fn);signal.addEventListener('abort',()=>liveBindings.delete(fn),{once:true});},
    showSuccess:text=>{if(/marker/i.test(String(text))&&device.lastMark==='dropped')world.violations.push('I13 "saved" announced for a marker the device dropped');notice('ok',text);},showError:error=>notice('critical',error),showWarning:text=>notice('warn',text),setConnection:()=>{},
    skeleton:label=>h('p',{text:label}),notice:(text,kind)=>h('p',{text,class:'notice '+kind}),iconButton:(label,fn,kind)=>{const node=h('button',{text:label});node.isIcon=true;node.label=label;node.activate=()=>fn({currentTarget:node});return node;},
    dataRow:(label,value)=>h('p',{text:label+': '+value}),capacityText:(text,params)=>String(text),quantity:(count,one,many)=>count+' '+(count===1?one:many),duration:value=>String(value),deviceState:value=>value==null?'—':'device.'+value,fmt:(value,digits)=>Number(value).toFixed(digits||0),RtkI18n:{formatTime:()=>'00:00:00',formatDateTime:()=>'x'}};
  sandbox.Date=class extends Date{static now(){return clock.now;}};
  const context=world.context=vm.createContext(sandbox);
  const run=(code,name)=>vm.runInContext(code,context,{filename:name});
  run(W0_TEXT,W0_FILE);
  let source=fs.readFileSync(PAGE_FILE,'utf8');
  for(const [from,to] of options.mutate||[]){if(source.split(from).length!==2)throw new Error('mutation anchor not found exactly once: '+from);source=source.replace(from,to);}
  run(source,PAGE_FILE);
  // The page instance helper it uses (R-228: the instance ends with its route and with pagehide), taken from its own file.
  run(/^function stakeoutInstance\(.*$/m.exec(fs.readFileSync(path.join(path.dirname(PAGE_FILE),'95-stakeout.js'),'utf8'))[0],'95-stakeout.js');
  // The log and RTCM panes are not under test; they stand in as panes that read nothing.
  run('diagLogPane=async(host,signal)=>{replace(host,h("p",{text:"log pane"}));};diagRtcmPane=async(host,signal)=>{replace(host,h("p",{text:"rtcm pane"}));};','stubs');
  world.run=run;
  // Watch the owner through the page's own handle (r4: join(); r3: the page-level model).
  run('{const join=diagRecorderSession.join;diagRecorderSession.join=signal=>globalThis.__handle=join(signal);}');world.handle=()=>context.__handle||null;
  // ---- reading the page ----
  const walk=(node,visit)=>{if(!node)return;visit(node);for(const kid of node.kids||[])walk(kid,visit);if(node.model&&node.model.items)for(const item of node.model.items)walk(item.panel,visit);};
  world.control=label=>{let found=null;walk(main,node=>{if(found)return;if(node.isButton&&node.model.label===label)found=node;else if(node.isIcon&&node.label===label)found=node;});return found;};
  world.stateText=()=>{let found=null;walk(main,node=>{if(!found&&node.id==='field-diagnostics-state')found=node;});return found?found.textContent:null;};
  world.tabMark=()=>{const item=world.tabs&&world.tabs.kitAlive()&&world.tabs.model.items.find(row=>row.id==='field');return item?item.mark:null;};
  const on=node=>Boolean(node)&&node.kitAlive()&&!node.model.disabled;
  const exportOn=node=>Boolean(node)&&(node.isButton?on(node):node.getAttribute('aria-disabled')==='false');
  world.offers=()=>{if(!world.pageAlive())return{page:'none'};const marker=world.control('Add marker');if(!marker)return{page:'alive',pane:world.stateText()===null?'not painted':'?',mark:world.tabMark()};const start=world.control('Start field diagnostics'),stop=world.control('Stop field diagnostics'),retry=world.control('diag.log_retry'),main=start||stop;
    return{page:'alive',start:on(start),stop:on(stop),mark:on(marker),delete:on(world.control('ui.field_delete')),export:exportOn(world.control('Download field log')),retry:Boolean(retry)&&!retry.hidden,reason:main.model.disabled?main.model.reason:'',state:world.stateText(),tabMark:world.tabMark()};};
  world.offersText=()=>{const o=world.offers();if(o.page==='none')return'no diagnostics page alive';if(o.start===undefined)return`field pane ${o.pane}; tab mark ${o.mark}`;const list=['start','stop','mark','delete','export'].filter(key=>o[key]);return`offers [${list.join(', ')||'nothing'}]${o.retry?' + "Try again"':''}; state "${o.state}"${o.reason&&!list.length?'; reason "'+o.reason+'"':''}; tab mark ${o.tabMark}`;};
  // A tap as the user makes it: on a live, enabled control only; an accepted recorder tap may emit exactly one POST.
  world.tap=async name=>{const labels={start:'Start field diagnostics',stop:'Stop field diagnostics',mark:'Add marker',delete:'ui.field_delete',export:'Download field log',retry:'diag.log_retry'},node=world.pageAlive()?world.control(labels[name]):null;if(!node){world.log.push(`  tap ${name}: no such control`);return'absent';}
    // A modal dialog of the living page blocks the page behind it.
    if(world.dialogs.some(d=>d.open&&!pageOf(d.gen).controller.signal.aborted)){world.log.push(`  tap ${name}: blocked by the open dialog`);return'blocked';}
    const enabled=name==='export'?exportOn(node):name==='retry'?!node.hidden:on(node);if(['start','stop','mark'].includes(name)&&enabled){world.intents.push({action:name,consumed:false,gen:world.gen});world.writeGen=world.gen;}
    const serial=net.serial;let result;world.tapping=world.gen;try{result=node.activate();}finally{world.tapping=null;}await drain();for(const req of net.requests)if(req.id>serial&&req.path==='/api/session')req.forRecorder=true;world.log.push(`  tap ${name}: ${enabled?'accepted':node.isButton?(result==='dead'?'dead control':'disabled'):'refused by the pane'}`);return enabled?'accepted':'refused';};
  world.send=async()=>{const node=world.pageAlive()?world.control('Send'):null;if(!node)return'absent';if(node.kitAlive()&&!node.model.disabled)world.lastSend=node;node.activate();await drain();return'tapped';};
  world.dialog=()=>world.dialogs.filter(d=>d.open).slice(-1)[0]||null;
  world.confirm=async value=>{const dialog=world.dialog();if(!dialog)return false;const isDelete=Boolean(dialog.model.danger);if(isDelete&&value&&!pageOf(dialog.gen).controller.signal.aborted){world.intents.push({action:'delete',consumed:false,gen:dialog.gen});world.writeGen=dialog.gen;}const serial=net.serial;dialog.settle(value);await drain();for(const req of net.requests)if(req.id>serial&&req.path==='/api/session')req.forRecorder=true;return true;};
  // ---- invariants that must hold after every step (single document, nobody else changes the device) ----
  world.check=where=>{const o=world.offers(),bad=text=>world.violations.push(`${text} @ ${where}`),flying=net.pending(r=>r.method==='POST'&&r.path===fdPath);
    if(o.page==='alive'&&o.start!==undefined){const any=o.start||o.stop||o.mark||o.delete||o.export;
      if(any&&flying.length)bad('I3 an action is offered while an emitted recorder POST is unanswered');
      if(any&&net.pending(r=>r.path==='/api/session'&&r.forRecorder).length)bad('I3 an action is offered while a tapped write waits for its token');
      if(!world.options.foreign){if(o.start&&device.state.enabled)bad('I2 Start offered while the device is recording');if((o.stop||o.mark)&&!device.state.enabled)bad('I2 Stop/Marker offered while the device is stopped');if(o.delete&&(device.state.enabled||!device.state.segments))bad('I2 Delete offered without deletable recordings');if(o.export&&device.state.enabled)bad('I2 Export offered while the device is recording');}}
    if(world.options.invariants!=='r4'){const handle=world.handle(),any=o.page==='alive'&&o.start!==undefined&&(o.start||o.stop||o.mark||o.delete||o.export);
      // I8 freshness: the owner never goes back to an older device snapshot (every status answer carries the device's serial).
      const serial=handle&&handle.status&&handle.status.serial;if(serial!=null){if(world.ownerSerial!==null&&serial<world.ownerSerial)bad(`I8 the owner went back to an older device snapshot (${world.ownerSerial} -> ${serial})`);world.ownerSerial=serial;}
      // I9 unknown outcome, judged from the network alone: after an emitted write without a 2xx answer nothing is offered
      // until a read that was issued afterwards has been answered.
      if(any&&world.uncertainSince!==null)bad('I9 an action is offered after an uncertain write, before any later read was answered');
      // I10 export, judged from the page alone: while the export request of a living page is in flight or its confirmation is open.
      const exporting=net.pending(r=>r.path===fdPath+'/export'&&pageOf(r.gen)&&!pageOf(r.gen).controller.signal.aborted).length||world.dialogs.some(d=>d.open&&!d.model.danger&&/^field-diagnostics/.test(String((d.model.consequences||[])[0]))&&!pageOf(d.gen).controller.signal.aborted);
      if(any&&exporting)bad('I10 an action is offered while the export or its confirmation is open');
      // I11 the owner's own state: nothing is offered unless the slot is empty and the knowledge current (S0).
      if(any&&handle&&(handle.busy||handle.known!=='current'))bad(`I11 an action is offered in ${handle.busy==='export'?'S2':handle.busy?'S1':'S3'}`);
      // I12 nothing strands: a read never waits while the slot is empty and no recorder GET is in flight.
      if(handle&&handle.reading===true&&!handle.busy&&world.pageAlive()&&!net.pending(r=>r.method==='GET'&&r.path===fdPath).length)bad('I12 a read waits although the slot is empty and no recorder GET is in flight');}
    for(const n of world.notices)if(n.afterItsPageEnded&&!n.reported){n.reported=true;bad('I4 notice published after its page ended: '+n.text);}
    while(world.lateWrites.length)bad('I5 '+world.lateWrites.shift());};
  return world;
}

// The firmware's recorder rules that matter to the page (field_diagnostics.py start/stop/delete_recordings, web.py handler).
function createDevice(){
  const device={boot:'boot-1',sessionOk:true,token:0,serial:0,queueFull:false,lastMark:null,state:{enabled:false,segments:2,stored_bytes:300000,limit_bytes:4194304,samples_this_boot:7,dropped_events:0,dropped_nmea:0,dropped_rtcm_bytes:0,error:null},effects:[],failDelete:false,fault:0,deleting:false,exportReaders:0};
  const status=()=>Object.assign({boot:device.boot,serial:++device.serial},device.state),json=(status,body,type)=>({status,body,type});
  device.status=status;
  device.handle=req=>{
    if(!device.sessionOk)return json(401,{error:'admin_session_required'});
    if(req.path==='/api/session')return json(200,{csrf_token:'synthetic-'+(++device.token)});
    if(req.path==='/status')return json(200,{system:{uptime_sec:10},board:{},stats:{},fix:{},rtcm:{},log_counts:{total:3,error:1,warn:1},field_diagnostics:status()});
    if(req.path==='/gnss')return json(200,req.method==='POST'?'synthetic accepted':'synthetic replies','text/plain');
    if(req.path==='/api/field-diagnostics/export'){if(device.state.enabled||device.deleting)return json(409,{error:'diagnostics_busy'});return json(200,'{"synthetic":true}\n','application/x-ndjson');}
    if(req.path==='/api/field-diagnostics'){if(req.method==='GET')return json(200,status());let action;try{action=JSON.parse(req.body).action;}catch(_){return json(409,{error:'diagnostics_refused'});}
      if(device.fault){const code=device.fault;device.fault=0;device.effects.push('refused '+action+' ('+code+', nothing changed)');return json(code,{error:code===403?'csrf_rejected':'diagnostics_storage_error'});}
      if(device.deleting)return json(409,{error:'diagnostics_busy'});
      if(action==='start'){if(device.state.enabled){device.effects.push('start (no-op: already recording)');return json(200,status());}device.state.enabled=true;device.state.error=null;device.effects.push('start');return json(200,status());}
      if(action==='stop'){device.effects.push(device.state.enabled?'stop':'stop (no-op: already stopped)');device.state.enabled=false;return json(200,status());}
      // A full event queue: event() counts the drop and returns; the handler still answers 200 with error null (field_diagnostics.py event()).
      if(action==='mark'){if(!device.state.enabled)return json(409,{error:'diagnostics_refused'});if(device.queueFull){device.state.dropped_events++;device.lastMark='dropped';device.effects.push('marker DROPPED (queue full, answered 200)');}else{device.lastMark='written';device.effects.push('marker');}return json(200,status());}
      if(action==='delete'){if(device.state.enabled)return json(409,{error:'diagnostics_busy'});if(device.failDelete){device.state.segments=1;device.state.stored_bytes=100000;device.state.error='delete_failed';device.effects.push('delete (incomplete)');return json(503,{error:'diagnostics_storage_error'});}const freed=device.state.stored_bytes;device.state.segments=0;device.state.stored_bytes=0;device.state.error=null;device.effects.push('delete');return json(200,Object.assign(status(),{freed_bytes:freed}));}
      return json(409,{error:'diagnostics_refused'});}
    return json(404,{error:'not_found'});};
  // A restart: RAM sessions are gone (access.py), the persisted recorder state (.state, segments) stays, the boot id changes.
  device.restart=()=>{device.boot='boot-'+(Number(device.boot.split('-')[1])+1);device.sessionOk=false;device.state.samples_this_boot=0;device.state.error=null;};
  return device;
}

// One rule broken again per entry (anchor text, replacement); each must be caught by a named probe or by the walks.
const MUTANTS={
  // N11 as r3 wrote it: the signal wrapped in an object in the sixth position.
  wrap:[['api.write("/gnss","POST",command.input.value,"text/plain",15000,signal)','api.write("/gnss","POST",command.input.value,"text/plain",15000,{signal})']],
  // N12: notices no longer bound to the page instance that started the action.
  notice:[['if(!signal.aborted){if(error){if(sent)showError(error);}','if(true){if(error){if(sent)showError(error);}']],
  // Join keeps the knowledge of the earlier page instance.
  join:[['page=signal;known="unknown";drop();','page=signal;drop();']],
  // The export slot is not released when its page ends.
  export:[['if(held&&write===held)write=null;held=null;if(page===signal)drop();paint();pump();','if(page===signal)drop();paint();pump();']],
  // r3 coalescing: the newest owner and kind always replace the queued ones.
  coalesce:[['if(!auto||queued.auto)queued.owner=owner;queued.auto=queued.auto&&auto;','queued.owner=owner;queued.auto=auto;']],
  // Review r4, N16: the three deliberate faults of the reviewer (V9, V10, V12) and the second place an old read could win.
  s3offer:[['may(action){return mine()&&!write&&known==="current"&&(','may(action){return mine()&&!write&&(']],
  s2offer:[['may(action){return mine()&&!write&&known==="current"&&(','may(action){return mine()&&(!write||write.action==="export")&&known==="current"&&(']],
  staleread:[['if(mine===epoch&&!write&&live(job.owner)&&','if(!write&&live(job.owner)&&']],
  staleoffer:[['if(next&&mine()&&from===epoch&&!write)','if(next&&mine()&&!write)']],
  // N15: the export slot of an ended page is released without waking whoever survives.
  strand:[['if(page===signal)drop();paint();pump();},{once:true});','if(page===signal)drop();},{once:true});']],
  // r5: a replaced page that still lives may read again (its answer can then be overtaken by the newer page's older /status answer).
  staleread2:[['read(owner,auto=false){return mine()?read(owner||signal,auto):Promise.resolve();},','read(owner,auto=false){return read(owner||signal,auto);},']],
  // N14: visibility written on every paint.
  hidden:[['hide=(node,value)=>{if(node.hidden!==value)node.hidden=value;}','hide=(node,value)=>{node.hidden=value;}']],
  // N18: an answered marker always counts as saved.
  saved:[['if((next.dropped_events||0)!==dropped)showWarning(','if(false)showWarning(']],
  // N12 for warnings only: the "marker not confirmed" warning no longer bound to the page instance that tapped.
  warnowner:[['if(!signal.aborted){if(error){if(sent)showError(error);}','if(!signal.aborted||!error&&action==="mark"&&!next.error&&(next.dropped_events||0)!==dropped){if(error){if(sent)showError(error);}']],
};

// ======== named sequences ========
const sequences=(()=>{
let failed=0,current='',limitFailed=0;
const say=text=>console.log(text),check=(ok,text)=>{console.log(`   ${ok?'ok  ':'FAIL'} ${text}`);if(!ok)failed++;};
function setup(options={}){const w=createWorld(Object.assign({mutate:MUTANT?MUTANTS[MUTANT]:null},options));w.holds=[];w.auto=req=>!w.holds.some(rule=>rule(req));w.hold=(method,path)=>{const rule=req=>req.method===method&&req.path===path;w.holds.push(rule);return()=>{w.holds=w.holds.filter(item=>item!==rule);};};return w;}
const owner=w=>{const handle=w.context.__handle;if(!handle)return'owner: not created';const slot=handle.busy||null,state=slot==='export'?'S2':slot?'S1':handle.known!=='current'?'S3':'S0';return`owner ${state} (slot ${slot||'empty'}, knowledge ${handle.known}, last status ${handle.status&&handle.status.enabled?'running':'stopped'})`;};
const snap=(w,label)=>{w.check(label);say(` [${label}] POST ${w.net.count('POST',FD)} · GET ${w.net.count('GET',FD)} · device ${w.device.state.enabled?'recording':'stopped'}/${w.device.state.segments} seg, executed [${w.device.effects.join(', ')}] · ${owner(w)} · page ${w.offersText()}`);};
const openPage=async(w,focus='field')=>{w.live({});w.shell.go(focus);await drain();};
const act=async(w,action)=>{if(action==='delete'){await w.tap('delete');return w.confirm(true);}return w.tap(action);};
const done=w=>{check(w.violations.length===0,`no invariant violated${w.violations.length?': '+[...new Set(w.violations)].join(' | '):''}`);check(w.mountErrors.length===0,'no mount error');};
const probes=[];const probe=(name,fn)=>probes.push([name,fn]);

// ---------- N10: an emitted write is held, the page ends, a new page reads a current state ----------
for(const action of ['start','stop','mark','delete'])for(const exit of ['navigation','hide/show'])for(const order of ['page read answers first','write answers first'])probe(`n10 ${action} · ${exit} · ${order}`,async()=>{
  const w=setup();if(action==='stop'||action==='mark')w.device.state.enabled=true;await openPage(w);
  w.hold('POST',FD);await act(w,action);const post=w.net.find('POST',FD);snap(w,'tapped, POST emitted and held (the device has not executed it yet)');
  const holdStatus=w.hold('GET','/status');
  if(exit==='navigation'){w.shell.leave();await drain();w.shell.go('field');}else{w.shell.hide();await drain();w.shell.show();}await drain();
  const status=w.net.find('GET','/status');w.net.deliver(status);snap(w,'page ended, a new page instance joined; its /status snapshot is taken before the write is executed');
  if(order==='page read answers first'){w.net.answer(status);await drain();snap(w,'the new page has its read');await act(w,action);snap(w,'second tap on the new page');w.net.answer(post);await drain();}
  else{w.net.answer(post);await drain();snap(w,'write answered');w.net.answer(status);await drain();}
  holdStatus();snap(w,'settled');await act(w,action==='mark'?'start':action);await drain();snap(w,'same action tapped once more after everything settled');
  const expected={start:'start',stop:'stop',mark:'marker',delete:'delete'}[action];
  check(w.net.count('POST',FD)===1,`exactly one POST ${action} (found ${w.net.count('POST',FD)})`);check(w.device.effects.join()===expected,`the device executed [${expected}] once (executed [${w.device.effects.join(', ')}])`);
  const o=w.offers();check(action==='start'?o.stop&&!o.start:action==='stop'?o.start&&!o.stop:action==='mark'?o.stop&&o.mark:!o.delete&&o.start,'the page offers what the device state allows');done(w);});

// ---------- a tab switch ends the pane, not the page ----------
probe('tab switch · marker in flight while the tab is left; later a lost Stop whose read-back outlives a tab switch',async()=>{
  const w=setup();w.device.state.enabled=true;await openPage(w);w.hold('POST',FD);await w.tap('mark');await w.tabs.select('log');await drain();snap(w,'marker emitted, tab Protokoll selected');
  w.net.answer(w.net.find('POST',FD));await drain();check(w.notices.filter(n=>n.kind==='ok').length===1,'the page lives: its success notice appears');check(w.tabMark()==='ok','tab mark: running');
  await w.tabs.select('field');await drain();const releaseGet=w.hold('GET',FD);await w.tap('stop');const post=w.net.find('POST',FD);w.net.deliver(post);w.net.lose(post);await drain();snap(w,'Stop executed, answer lost; read-back in flight');
  const readBack=w.net.find('GET',FD);await w.tabs.select('log');await drain();check(Boolean(readBack)&&!readBack.clientDone,'the read-back is owned by the page: the tab switch does not abort it');check(w.tabMark()==='na','tab mark: unknown');
  releaseGet();w.net.answer(readBack);await drain();snap(w,'read-back answered while the tab Protokoll is shown');check(w.tabMark()==='off','tab mark follows: stopped');check(w.net.count('POST',FD)===2&&w.device.effects.join()==='marker,stop','two taps, two POSTs, two effects');done(w);});

// ---------- joining during S1 (token wait), both orders ----------
probe('join S1 · token held, page ends, new page joins, token released (write never emitted)',async()=>{
  const w=setup();await openPage(w);const release=w.hold('GET','/api/session');await w.tap('start');snap(w,'Start tapped, token request held');
  w.shell.hide();await drain();w.shell.show();await drain();snap(w,'hidden and shown: new page instance joined');await w.tap('start');snap(w,'Start tapped on the new page');
  release();w.net.answer(w.net.find('GET','/api/session'));await drain();snap(w,'token released');
  check(w.net.count('POST',FD)===0,'zero POSTs: the first tap died with its page (W0 notEmitted), the second was refused');check(w.offers().start===true,'Start is offered again after the new page read the state');
  await w.tap('start');await drain();snap(w,'Start tapped now');check(w.net.count('POST',FD)===1&&w.device.effects.join()==='start','one POST, one start');done(w);});
probe('join S1 · token released first, then the page ends (write emitted)',async()=>{
  const w=setup();await openPage(w);const release=w.hold('GET','/api/session');w.hold('POST',FD);await w.tap('start');release();w.net.answer(w.net.find('GET','/api/session'));await drain();snap(w,'token arrived, POST emitted and held');
  w.shell.leave();await drain();w.shell.go('field');await drain();snap(w,'left and returned');await w.tap('start');check(w.net.count('POST',FD)===1,'still one POST after a tap on the new page');
  w.net.answer(w.net.find('POST',FD));await drain();snap(w,'write answered');check(w.offers().stop===true&&w.offers().start===false,'running, Stop offered');done(w);});

probe('join · the knowledge of the earlier page instance is not trusted (write never emitted, state changed elsewhere meanwhile)',async()=>{
  const w=setup({foreign:true});await openPage(w);const release=w.hold('GET','/api/session');await w.tap('start');w.shell.leave();await drain();snap(w,'Start tapped (token held), page left');
  w.device.state.enabled=true;say(' meanwhile another client started the recorder');w.hold('GET',FD);w.shell.go('field');await drain();snap(w,'new page joined; its /status answer arrived while the slot was still held');
  release();w.net.answer(w.net.find('GET','/api/session'));await drain();snap(w,'token released: the old write is refused before emission; the opening read of the new page is in flight');
  const o=w.offers();check(!o.start&&!o.delete&&!o.export,'nothing is offered from the earlier page\'s knowledge ("stopped")');check(w.net.count('POST',FD)===0,'zero POSTs');
  w.net.answer(w.net.find('GET',FD));await drain();snap(w,'opening read answered');check(w.offers().stop===true,'running, Stop offered');});

probe('join · the /status answer of the new page is older than the write answer and must not win (nothing else reads: tab Protokoll)',async()=>{
  const w=setup();await openPage(w);w.hold('POST',FD);await w.tap('start');const post=w.net.find('POST',FD);w.hold('GET','/status');w.shell.leave();await drain();w.shell.go('log');await drain();
  const status=w.net.find('GET','/status');w.net.deliver(status);say(' the new page (tab Protokoll) asked /status; the device answered "stopped" before it executed the Start');w.net.answer(post);await drain();w.net.answer(status);await drain();snap(w,'write answered "running", then the older /status answer arrived');
  check(w.tabMark()==='ok','the tab mark shows running: the older /status answer was not accepted');check(w.handle().status.enabled===true&&w.handle().known==='current','owner: running, current');done(w);});

// ---------- joining during S2 (export) ----------
probe('join S2 · export in flight, page ends, new page joins',async()=>{
  const w=setup();await openPage(w);w.hold('GET',FD+'/export');await w.tap('export');snap(w,'export tapped, download in flight');
  check(w.offers().start===false&&w.offers().delete===false,'no recorder action during the export');const gets=w.net.count('GET',FD);await w.advance(7000);check(w.net.count('GET',FD)===gets,'no recorder GET while the export runs (two poll ticks passed)');
  w.shell.leave();await drain();snap(w,'page ended');check(w.net.find('GET',FD+'/export')===undefined,'the export request was aborted with its page');
  w.shell.go('field');await drain();snap(w,'new page joined');check(w.offers().start===true,'the new page is not held by the old export: Start offered after its read');check(w.handoffs.length===0,'nothing was handed over');done(w);});
probe('join S2 · confirmation open and never closing, page ends, new page joins',async()=>{
  const w=setup({confirmIgnoresAbort:true});await openPage(w);await w.tap('export');await drain();snap(w,'export answered, confirmation open');check(Boolean(w.dialog()),'confirmation dialog is open');check(w.offers().start===false,'no recorder action while the confirmation is open');
  w.shell.hide();await drain();w.shell.show();await drain();snap(w,'hidden and shown while the dialog of the old page never settles');check(w.offers().start===true,'the export slot ended with its page: Start offered');
  await w.tap('start');await drain();check(w.net.count('POST',FD)===1,'Start goes out');w.dialogs[0].settle(true);await drain();snap(w,'the old dialog settles late with "confirmed"');check(w.handoffs.length===0,'no file is handed over by the ended page');check(w.offers().stop===true,'the late dialog did not disturb the state');done(w);});
probe('re-enter the tab during S2 (same page): the pane paints at once, cancel stays reachable',async()=>{
  const w=setup();await openPage(w);w.hold('GET',FD+'/export');await w.tap('export');const gets=w.net.count('GET',FD);await w.tabs.select('log');await drain();await w.tabs.select('field');await drain();snap(w,'tab left and re-entered during the export');
  check(w.offers().start===false&&w.stateText()!==null,'the pane is painted, nothing offered');check(w.net.count('GET',FD)===gets,'no recorder GET during the export');const cancel=w.control('Cancel');check(Boolean(cancel)&&cancel.hidden===false,'Cancel of the transfer is visible');
  cancel.activate();await drain();snap(w,'export cancelled');check(w.net.count('GET',FD)===gets+1,'the waiting opening read ran after the export ended');check(w.offers().start===true,'Start offered again');done(w);});

// ---------- joining during S3 ----------
probe('join S3 · lost Start answer, read-back fails, page ends, new page joins',async()=>{
  const w=setup();await openPage(w);w.hold('POST',FD);const releaseGet=w.hold('GET',FD);await w.tap('start');const post=w.net.find('POST',FD);w.net.deliver(post);w.net.lose(post);await drain();snap(w,'the device executed Start, the answer was lost');
  check(w.offers().start===false&&w.offers().stop===false,'nothing offered');check(w.net.pending(r=>r.method==='GET'&&r.path===FD).length===1,'one read-back GET in flight');w.net.lose(w.net.find('GET',FD));await drain();snap(w,'read-back failed too');check(w.offers().retry===true&&w.offers().tabMark==='na','"diag.log_retry" visible, tab mark unknown');
  releaseGet();const holdStatus=w.hold('GET','/status');w.shell.leave();await drain();w.shell.go('field');await drain();snap(w,'left and returned; /status of the new page held');check(w.offers().start===undefined||w.offers().start===false,'nothing offered before a read');
  holdStatus();w.net.answer(w.net.find('GET','/status'));await drain();snap(w,'/status answered');check(w.offers().stop===true&&w.offers().start===false,'the read ends the unknown state: running, Stop offered');check(w.net.count('POST',FD)===1,'one POST in total');done(w);});

// ---------- lost Start ----------
probe('lost Start · answer lost (network error), read-back succeeds',async()=>{
  const w=setup();await openPage(w);w.hold('POST',FD);const releaseGet=w.hold('GET',FD);await w.tap('start');const post=w.net.find('POST',FD);w.net.deliver(post);w.net.lose(post);await drain();snap(w,'answer lost');
  await w.tap('start');check(w.net.count('POST',FD)===1,'a second tap sends nothing');releaseGet();w.net.answer(w.net.find('GET',FD));await drain();snap(w,'read-back answered');check(w.offers().stop===true&&!w.offers().start,'running, Stop offered');check(w.notices.filter(n=>n.kind==='critical').length===1,'one error notice (the page lived)');done(w);});
probe('lost Start · no answer within 15 s (timeout), the device never saw it',async()=>{
  const w=setup();await openPage(w);w.hold('POST',FD);await w.tap('start');snap(w,'POST in flight');await w.advance(15000);snap(w,'15 s later');check(w.net.count('POST',FD)===1,'one POST');check(w.offers().start===true,'after the read-back: stopped, Start offered again (the device never executed it)');done(w);});

// ---------- failed Delete plus failed read ----------
probe('failed Delete (503) plus failed read-back, then "diag.log_retry"',async()=>{
  const w=setup();w.device.failDelete=true;await openPage(w);const releaseGet=w.hold('GET',FD);await act(w,'delete');snap(w,'Delete answered 503');w.net.lose(w.net.find('GET',FD));await drain();snap(w,'read-back failed');
  const o=w.offers();check(!o.start&&!o.delete&&!o.export&&o.retry&&o.tabMark==='na','unknown: no action, no export, "diag.log_retry", tab mark unknown');await w.tap('export');check(w.net.count('GET',FD+'/export')===0,'export tap sends nothing');await w.tap('delete');check(w.dialog()===null,'Delete opens no dialog');
  releaseGet();await w.tap('retry');await drain();snap(w,'"diag.log_retry" read the state');check(w.offers().delete===true&&/storage error/.test(w.offers().state),'storage error shown, Delete offered for the remaining segment');check(w.net.count('POST',FD)===1,'one POST');done(w);});

// ---------- both orders: older read against the write answer (r2 N1) ----------
for(const action of ['start','stop'])for(const order of ['old read first','write first'])probe(`pair · held read vs ${action} answer · ${order}`,async()=>{
  const w=setup();if(action==='stop')w.device.state.enabled=true;await openPage(w);w.hold('GET',FD);w.hold('POST',FD);await w.advance(3000);const oldRead=w.net.find('GET',FD);w.net.deliver(oldRead);check(Boolean(oldRead),'automatic read in flight (snapshot taken)');
  const gets=w.net.count('GET',FD);w.context.__handle.read();await drain();await w.tap(action);const post=w.net.find('POST',FD);snap(w,'a second read request waits behind the held one, '+action+' emitted');
  if(order==='old read first'){w.net.answer(oldRead);await drain();snap(w,'old read answered');w.net.answer(post);await drain();}else{w.net.answer(post);await drain();snap(w,'write answered');w.net.answer(oldRead);await drain();}
  snap(w,'both answered');const o=w.offers();check(action==='start'?o.stop&&!o.start:o.start&&!o.stop,'the write answer stands, the older read changed nothing');check(w.net.count('GET',FD)===gets,'the waiting read request was dropped at the start of the write: no further GET');check(w.net.count('POST',FD)===1,'one POST');done(w);});

// ---------- N11: console, delayed token ----------
for(const exit of ['pane ends (tab switch)','page ends (navigation)','control: nobody leaves'])probe(`n11 console · token held · ${exit}`,async()=>{
  const w=setup();await openPage(w,'console');const send=w.control('Send');check(Boolean(send),'console is open (old address), Send is there');const release=w.hold('GET','/api/session');await w.send();snap(w,'Send tapped, token request held');
  if(exit.startsWith('pane')){await w.tabs.select('log');await drain();}else if(exit.startsWith('page')){w.shell.leave();await drain();}
  release();w.net.answer(w.net.find('GET','/api/session'));await drain();const posts=w.net.count('POST','/gnss');say(` [token released] POST /gnss emitted: ${posts}`);
  check(posts===(exit.startsWith('control')?1:0),exit.startsWith('control')?'control: with a living pane the command is sent once':'zero POST /gnss after the owner ended');done(w);});

// ---------- N12: no notice after the page ended ----------
for(const [action,outcome] of [['mark','success'],['delete','success'],['mark','answer lost'],['start','answer lost']])for(const exit of ['navigation, not returning','hide/show (new page alive at the answer)','control: page stays'])probe(`n12 ${action} ${outcome} · ${exit}`,async()=>{
  const w=setup();if(action==='mark')w.device.state.enabled=true;await openPage(w);w.hold('POST',FD);await act(w,action);const post=w.net.find('POST',FD);w.net.deliver(post);
  if(exit.startsWith('navigation')){w.shell.leave();await drain();}else if(exit.startsWith('hide')){w.shell.hide();await drain();w.shell.show();await drain();}
  if(outcome==='success')w.net.answer(post);else w.net.lose(post);await drain();snap(w,`${outcome} after: ${exit}`);
  const count=w.notices.filter(n=>n.kind!=='warn').length;say(` notices published: ${count}${count?' ('+w.notices.map(n=>n.kind+': '+n.text).join('; ')+')':''}`);
  if(exit.startsWith('control'))check(count===1,'control: the living page publishes its one notice');else check(count===0,'no success and no error notice after the page ended');
  if(exit.startsWith('navigation')){w.shell.go('field');await drain();snap(w,'returned later');}
  const o=w.offers();check(action==='mark'?o.stop===true:action==='delete'?o.delete===false&&o.start===true:o.stop===true,'the session owner was updated: the page shows the device state');done(w);});

// The same exits for the one warning a write can publish: a marker the device answered as dropped (event queue full).
for(const exit of ['navigation, not returning','hide/show (new page alive at the answer)','control: page stays'])probe(`n12 mark answered as dropped (warning) · ${exit}`,async()=>{
  const w=setup({foreign:true});w.device.state.enabled=true;await openPage(w);w.device.queueFull=true;w.hold('POST',FD);await act(w,'mark');const post=w.net.find('POST',FD);w.net.deliver(post);
  if(exit.startsWith('navigation')){w.shell.leave();await drain();}else if(exit.startsWith('hide')){w.shell.hide();await drain();w.shell.show();await drain();}
  w.net.answer(post);await drain();snap(w,`dropped marker answered after: ${exit}`);
  const warnings=w.notices.filter(n=>n.kind==='warn');say(` warnings published: ${warnings.length}${warnings.length?' ('+warnings.map(n=>n.text).join('; ')+')':''}`);
  if(exit.startsWith('control'))check(warnings.length===1&&/diag\.marker_unconfirmed/.test(warnings[0].text),'control: the living page warns once');else check(warnings.length===0,'no warning after the page ended');done(w);});

// ---------- coalescing keeps a one-off read against an automatic one ----------
probe('coalesce · "diag.log_retry" queued, then an automatic read joins, then the gate closes',async()=>{
  const w=setup();await openPage(w);w.hold('POST',FD);w.hold('GET',FD);await w.tap('start');const post=w.net.find('POST',FD);w.net.deliver(post);w.net.lose(post);await drain();snap(w,'S3, read-back GET held');
  await w.tap('retry');await drain();const handle=w.context.__handle,run=new AbortController();handle.read(run.signal,true);await drain();say(' an automatic read joined the queued one-off read');
  w.live({active_line:{state:'recording'}});run.abort();await drain();w.net.lose(w.net.find('GET',FD));await drain();snap(w,'gate closed (run ended), first GET failed');
  const second=w.net.find('GET',FD);check(Boolean(second),'the queued one-off read still runs although the automatic run ended');if(second){w.net.answer(second);await drain();}snap(w,'answered');check(w.offers().stop===true,'the one-off read is accepted with the gate closed (R-130 Q4): running');done(w);});

// ---------- polling pause, one read at a time (N13) ----------
probe('poll · pauses for recording, unknown and lost link; one-off reads stay allowed',async()=>{
  const w=setup();await openPage(w);let before=w.net.count('GET',FD);await w.advance(9000);check(w.net.count('GET',FD)===before+3,'gate idle: three reads in 9 s');
  for(const [name,enter] of [['survey recording',()=>w.live({active_line:{state:'recording'}})],['measurement running',()=>w.live({measurement_progress:{active:true}})],['live link lost without a packet',()=>{w.link='lost';}]]){enter();before=w.net.count('GET',FD);await w.advance(30000);check(w.net.count('GET',FD)===before,`${name}: zero automatic reads in 30 s`);w.link='live';w.live({});await w.advance(3000);}
  w.live({active_line:{state:'recording'}});before=w.net.count('GET',FD);await w.tabs.select('log');await drain();await w.tabs.select('field');await drain();check(w.net.count('GET',FD)===before+1,'opening the tab during a recording reads once');await w.advance(30000);check(w.net.count('GET',FD)===before+1,'and only once');done(w);});
probe('poll · a tick during a held read starts no second GET; the old snapshot shows until the next tick (N13)',async()=>{
  const w=setup({foreign:true});await openPage(w);const release=w.hold('GET',FD),first=w.net.count('GET',FD);await w.advance(3000);const held=w.net.find('GET',FD);w.net.deliver(held);w.device.state.enabled=true;await w.advance(3000);
  check(w.net.count('GET',FD)===first+1,'one GET after two ticks');release();w.net.answer(held);await drain();snap(w,'held read released');check(/stopped/.test(w.offers().state),'old snapshot: stopped');check(w.net.count('GET',FD)===first+1,'the release starts no GET by itself');
  await w.advance(3000);snap(w,'next tick');check(/running/.test(w.offers().state)&&w.net.count('GET',FD)===first+2,'next tick reads: running');done(w);});

// ---------- delete confirmation is re-checked ----------
probe('delete · state changes while the confirmation is open',async()=>{
  const w=setup();await openPage(w);await w.tap('delete');check(Boolean(w.dialog()),'confirmation open');w.device.state.enabled=true;await w.advance(3000);snap(w,'a poll shows the recorder running meanwhile');await w.confirm(true);check(w.net.count('POST',FD)===0,'confirming sends nothing');done(w);});
probe('delete · page ends while the confirmation is open',async()=>{
  const w=setup({confirmIgnoresAbort:true});await openPage(w);await w.tap('delete');w.shell.leave();await drain();w.shell.go('field');await drain();w.dialogs[0].settle(true);await drain();snap(w,'old dialog confirmed after its page ended');check(w.net.count('POST',FD)===0,'nothing sent');done(w);});

// ---------- offline ----------
probe('offline during an emitted Stop, online later',async()=>{
  const w=setup();w.device.state.enabled=true;await openPage(w);w.hold('POST',FD);await w.tap('stop');const post=w.net.find('POST',FD);w.net.deliver(post);w.shell.offline();await drain();w.net.lose(post);await drain();snap(w,'offline: page ended, answer lost');
  check(w.notices.filter(n=>n.kind==='critical').length===0,'no notice');check(w.net.pending(r=>r.path===FD).length===0,'no read-back without a page');w.shell.goOnline();await drain();snap(w,'online: new page');check(w.offers().start===true&&w.net.count('POST',FD)===1,'stopped is shown, one POST');done(w);});

// ---------- review r4: N14, N15, N18 ----------
for(const state of ['stopped','running','stopped with a storage error','unknown after a failed read-back'])probe(`n14 identical polls leave the DOM untouched · ${state}`,async()=>{
  const w=setup();if(state==='running')w.device.state.enabled=true;if(state.includes('storage'))w.device.state.error='delete_failed';await openPage(w);
  if(state.startsWith('unknown')){w.hold('POST',FD);const releaseGet=w.hold('GET',FD);await w.tap('start');w.net.lose(w.net.find('POST',FD));await drain();w.net.lose(w.net.find('GET',FD));await drain();releaseGet();w.auto=req=>req.path!==FD;}
  await w.advance(3000);for(const req of w.net.pending())w.net.lose(req);await drain();snap(w,'settled view');const reads=w.net.count('GET',FD);w.traceMutations=[];const before=w.mutations;await w.advance(3000);for(const req of w.net.pending())w.net.lose(req);await drain();await w.advance(3000);for(const req of w.net.pending())w.net.lose(req);await drain();await w.advance(3000);for(const req of w.net.pending())w.net.lose(req);await drain();
  say(` three more polls (${w.net.count('GET',FD)-reads} GET): DOM mutations ${w.mutations-before}${w.traceMutations.length?' ('+w.traceMutations.join(', ')+')':''}`);check(w.net.count('GET',FD)-reads===3,'three polls ran');check(w.mutations===before,'zero DOM mutations from three polls with an unchanged answer');done(w);});
probe('n15 overlapping pages · a new page joins during the export, then the earlier page ends',async()=>{
  const w=setup();await openPage(w);w.hold('GET',FD+'/export');await w.tap('export');snap(w,'export in flight on page 1');w.shell.overlap('field');await drain();snap(w,'page 2 mounted while page 1 still lives; its opening read waits behind the export');
  check(w.offers().start===false&&w.handle().reading===true,'page 2 offers nothing, its read waits');w.shell.endEarlier();await drain();snap(w,'page 1 ended');
  check(w.handle().busy===null,'the export slot is free');check(w.offers().start===true&&w.handle().reading===false,'the waiting read ran at once: Start offered, nothing waits');const gets=w.net.count('GET',FD);await w.advance(3000);check(w.net.count('GET',FD)===gets+1,'polling goes on');done(w);});
probe('n15 overlapping pages · confirmation open on the earlier page, cancelled there; then the earlier page ends',async()=>{
  const w=setup();await openPage(w);await w.tap('export');await drain();check(Boolean(w.dialog()),'confirmation open on page 1');w.shell.overlap('field');await drain();snap(w,'page 2 mounted during the confirmation');check(w.offers().start===false,'page 2 offers nothing');
  w.dialogs[0].settle(false);await drain();snap(w,'confirmation cancelled');check(w.offers().start===true&&w.handle().reading===false,'page 2 recovered');w.shell.endEarlier();await drain();await w.advance(3000);snap(w,'page 1 ended, one poll later');check(w.offers().start===true,'still fine');check(w.handoffs.length===0,'nothing handed over');done(w);});
probe('n15 overlapping pages · the earlier page ends while its confirmation is open',async()=>{
  const w=setup({confirmIgnoresAbort:true});await openPage(w);await w.tap('export');await drain();w.shell.overlap('field');await drain();w.shell.endEarlier();await drain();snap(w,'page 1 ended with its confirmation open');check(w.offers().start===true&&w.handle().reading===false,'page 2 recovered at once');done(w);});
probe('overlapping pages · the earlier page polls after the newer one joined; the newer page\'s older /status answer must not win',async()=>{
  const w=setup({foreign:true});await openPage(w);const releaseStatus=w.hold('GET','/status');w.shell.overlap('field');await drain();const status=w.net.find('GET','/status');w.net.deliver(status);snap(w,'page 2 joined while page 1 lives; its /status snapshot ("stopped") is taken and held');
  w.device.state.enabled=true;say(' the recorder is started from elsewhere');const gets=w.net.count('GET',FD);await w.advance(3000);snap(w,'3 s later: the poll timer of page 1 fired');check(w.net.count('GET',FD)===gets,'the replaced page does not read any more');
  releaseStatus();w.net.answer(status);await drain();snap(w,'/status of page 2 answered, its opening read followed');check(w.offers().stop===true&&w.handle().status.enabled===true,'page 2 shows the newest state: running');w.shell.endEarlier();await drain();done(w);});
probe('n18 marker answered 200 while the device dropped it (event queue full)',async()=>{
  const w=setup({foreign:true});w.device.state.enabled=true;await openPage(w);w.device.queueFull=true;await w.tap('mark');await drain();snap(w,'marker answered');
  say(` notices: ${w.notices.map(n=>n.kind+': '+n.text).join('; ')||'none'}`);check(w.device.effects.join()==='marker DROPPED (queue full, answered 200)','the device answered 200 and wrote no marker');check(w.notices.filter(n=>n.kind==='ok').length===0,'no "saved" notice');check(w.notices.filter(n=>n.kind==='warn'&&/diag\.marker_unconfirmed/.test(n.text)&&/: 1$/.test(n.text)).length===1,'one warning: marker not confirmed, dropped entries 1');
  w.device.queueFull=false;await w.tap('mark');await drain();check(w.notices.filter(n=>n.kind==='ok').length===1,'control: with room in the queue the next marker is announced as saved');
  w.device.state.dropped_events+=2;await w.tap('mark');await drain();say(` a marker that WAS written, after other entries were dropped since the last read: ${w.notices.slice(-1)[0].kind}: ${w.notices.slice(-1)[0].text}`);check(w.notices.slice(-1)[0].kind==='warn','the page cannot tell and says "not confirmed" (never a false "saved")');
  await w.advance(3000);w.device.state.dropped_events=0;w.device.queueFull=true;await w.tap('mark');await drain();say(` counters reset elsewhere (deleted and restarted from another client), then a dropped marker: ${w.notices.slice(-1)[0].kind}: ${w.notices.slice(-1)[0].text}`);check(w.notices.slice(-1)[0].kind==='warn','any difference to the last known counter means "not confirmed"');done(w);});

// ---------- limits, shown as they are ----------
probe('LIMIT device restart · Start executed, answer lost by the restart; the document ends with the session',async()=>{
  const device=createDevice(),w=setup({device});await openPage(w);w.hold('POST',FD);await w.tap('start');const post=w.net.find('POST',FD);w.net.deliver(post);device.restart();w.net.lose(post);await drain();snap(w,'restart: answer lost, read-back answered 401');
  check(Boolean(w.documentLeft),'the 401 sends the document to the sign-in page: '+w.documentLeft);check(w.offers().page==='none','no page offers anything');
  device.sessionOk=true;const next=setup({device});const holdStatus=next.hold('GET','/status');await openPage(next);snap(next,'new document after sign-in, before its first read');check(next.offers().start===undefined,'nothing painted, nothing offered');holdStatus();next.net.answer(next.net.find('GET','/status'));await drain();snap(next,'first read');check(next.offers().stop===true,'the persisted state is shown: recording resumed after the restart');done(next);});
probe('LIMIT two browser tabs · each has its own owner',async()=>{
  const device=createDevice(),a=setup({device,foreign:true}),b=setup({device,foreign:true});await openPage(a);await openPage(b);a.hold('POST',FD);await a.tap('start');snap(a,'tab A: Start emitted, not yet executed');snap(b,'tab B');await b.tap('start');await drain();snap(b,'tab B tapped Start too');a.net.answer(a.net.find('POST',FD));await drain();snap(a,'tab A answered');
  say(` device executed: [${device.effects.join(', ')}] - two POSTs reached the device; the firmware's start is idempotent`);check(device.effects.length===2,'two POSTs (limit, stated in the plan)');check(device.state.enabled===true,'the device records once');
  await b.tap('stop');await drain();snap(a,'tab B stopped; tab A before its next read');say(' tab A still shows "running" until its next accepted read (3 s poll with an idle gate, or opening the tab)');await a.advance(3000);snap(a,'tab A after its poll');check(a.offers().start===true,'tab A follows after the poll');
  device.state.enabled=true;await a.advance(3000);await b.advance(3000);await a.tap('mark');await b.tap('mark');await drain();say(` markers written: ${device.effects.filter(e=>e==='marker').length} (one per tab and tap)`);});
probe('LIMIT late execution · a timed-out Start reaches the device after the read-back',async()=>{
  const w=setup({foreign:true});await openPage(w);w.hold('POST',FD);await w.tap('start');const post=w.net.find('POST',FD);await w.advance(15000);snap(w,'timeout, read-back says stopped');check(w.offers().start===true,'Start is offered again');
  w.net.deliver(post);snap(w,'the device executes the old request now');say(' until the next accepted read the page offers Start although the device records; a second Start is a no-op on the device');await w.advance(3000);snap(w,'after the next poll');check(w.offers().stop===true,'the poll corrects the page');});

probe('LIMIT late execution reaches a NEWER recording · old Stop times out, Stop and Start succeed, then the old Stop executes (N19)',async()=>{
  const w=setup({foreign:true});w.device.state.enabled=true;await openPage(w);const release=w.hold('POST',FD);await w.tap('stop');const oldStop=w.net.find('POST',FD);await w.advance(15000);snap(w,'old Stop gave up after 15 s; the read-back says running');check(w.offers().stop===true,'Stop is offered again');
  release();await w.tap('stop');await drain();snap(w,'second Stop answered');await w.tap('start');await drain();snap(w,'Start answered: a NEW recording runs');check(w.device.state.enabled===true,'the device records');
  w.net.deliver(oldStop);snap(w,'the device now executes the old Stop');say(' the new recording is stopped by a request the user gave up on; the page shows "running" until its next accepted read');check(w.device.state.enabled===false&&w.offers().stop===true,'device stopped, page still offers Stop');
  await w.advance(3000);snap(w,'after the next poll');check(w.offers().start===true,'the poll shows the truth: stopped (nothing tells the user why)');check(w.device.effects.join()==='stop,start,stop','executed: stop, start, stop');});
probe('LIMIT device restart · another request gets the 401 while the write is still in flight: the page leaves from S1 (N20)',async()=>{
  const device=createDevice(),w=setup({device});await openPage(w);w.hold('POST',FD);await w.tap('start');w.net.deliver(w.net.find('POST',FD));device.restart();snap(w,'Start executed, device restarted, the answer never comes');
  w.run('api.json("/api/session").catch(()=>{})');await drain();snap(w,'a different request (here the session probe; in the app the live poll) is answered 401');check(Boolean(w.documentLeft),'the document leaves for sign-in');check(w.handle().busy==='start','the owner was still in S1: "unknown" was never shown');});

return async function namedSequences(){
  let ran=0;for(const [name,fn] of probes){if(ONLY&&!name.includes(ONLY))continue;if(!GATED&&name.startsWith('poll · pauses'))continue;ran++;const before=failed;say(`=== ${name}`);try{await fn();}catch(error){failed++;say('   FAIL threw: '+(error&&error.stack||error));}
    // The LIMIT sequences show a limit the plan names; they are output, not a gate.
    if(name.startsWith('LIMIT ')){limitFailed+=failed-before;failed=before;say('   => shown (limit)\n');continue;}say(`   => ${failed===before?'PASS':'FAIL'}\n`);}
  say(`${ran} named sequences, ${failed} failed checks (LIMIT output: ${limitFailed} differing checks)`);return failed;};
})();

// ======== seeded walks ========
const rng=seed=>()=>{seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};

async function walk(seed){
  const random=rng(seed),pick=list=>list[Math.floor(random()*list.length)],chance=p=>random()<p;
  const w=createWorld({mutate:MUTANT?MUTANTS[MUTANT]:null,confirmIgnoresAbort:chance(0.3),foreign:LATE,invariants:OLD?'r4':'r5'});
  if(chance(0.5))w.device.state.enabled=true;if(chance(0.2))w.device.state.segments=0;if(chance(0.15))w.device.failDelete=true;
  const trace=[],step=async(name,fn)=>{trace.push(name);w.log.push('* '+name);await fn();await drain();w.check(name);const handle=w.context.__handle;if(handle&&handle.busy==='export'&&!w.anyPageAlive())w.violations.push('I6 export slot held without a living page @ '+name);};
  // Network temper of this walk: how many requests answer at once; the others wait for the walk to deliver, answer or lose them.
  const calm=pick([0,0.5,0.8,0.95]),churn=pick([0.3,1,1]);w.auto=()=>random()<calm;w.live({});await step('open the page',async()=>w.shell.go('field'));
  for(let i=0;i<STEPS&&(THROUGH||!w.violations.length);i++){
    const events=[],alive=w.pageAlive(),pending=w.net.pending(),undelivered=pending.filter(r=>r.state==='pending');
    if(alive)for(const action of ['start','stop','mark','delete','export','retry'])events.push([4,'tap '+action,()=>w.tap(action)]);
    if(alive&&w.control('Send'))events.push([3,'tap console Send',()=>w.send()]);
    if(w.dialog())for(const value of [true,false])events.push([6,'confirm '+value,()=>w.confirm(value)]);
    for(const req of pending){const label=`${req.method} ${req.path}${req.action?' '+req.action:''} #${req.id}`;events.push([8,'answer '+label,async()=>{w.net.answer(req);}]);if(req.state==='pending')events.push([3,'device executes '+label,async()=>{w.net.deliver(req);}]);events.push([2,'lose '+label,async()=>{w.net.lose(req);}]);}
    if(LATE)for(const req of w.net.requests.filter(r=>r.state==='pending'&&r.clientDone&&r.method==='POST'&&!r.clientAborted))events.push([4,'LATE device executes given-up POST #'+req.id,async()=>{w.net.deliver(req);}]);
    for(const ms of [1000,3000,8000,15000])events.push([ms===3000?5:2,'clock +'+ms,()=>w.advance(ms)]);
    const s=w.shell,onDiag=s.route.view==='diagnostics';
    if(!s.hidden){events.push([onDiag?2*churn:8,onDiag?'re-render the same route':'navigate back to the field tab',async()=>s.go('field')]);if(onDiag)events.push([3*churn,'navigate away',async()=>s.leave()]);events.push([churn,'open the old console address',async()=>s.go('console')]);events.push([3*churn,'hide',async()=>s.hide()]);}else events.push([9,'show',async()=>s.show()]);
    if(s.online)events.push([churn,'offline',async()=>s.offline()]);else events.push([6,'online',async()=>s.goOnline()]);
    // Overlap (not the shell's order today): a new page mounts while the earlier one still lives; the earlier one ends later.
    if(!OLD){if(!s.hidden&&onDiag&&alive&&!s.earlier.length&&w.tabs&&w.tabs.gen===w.gen&&w.tabs.kitAlive())events.push([0.6,'a new page mounts while the earlier one still lives',async()=>s.overlap('field')]);if(s.earlier.length)events.push([5,'the earlier page ends',async()=>s.endEarlier()]);
      events.push([0.7,w.device.queueFull?'device event queue has room again':'device event queue is full (markers are dropped, answered 200)',async()=>{w.device.queueFull=!w.device.queueFull;}]);}
    if(alive&&w.tabs&&w.tabs.kitAlive())for(const id of ['log','field'])events.push([2,'tab '+id,()=>w.tabs.select(id)]);
    if(!w.device.fault)events.push([1,'device will refuse the next write (403 or 503, nothing changes)',async()=>{w.device.fault=pick([403,503]);}]);
    events.push([2,'live: idle',async()=>{w.link='live';w.live({});}]);if(GATED)events.push([1,'live: line recording',async()=>{w.link='live';w.live({active_line:{state:'recording'}});}],[1,'live link lost (no packet)',async()=>{w.link='lost';}]);
    let total=0;for(const event of events)total+=event[0];let at=random()*total,chosen=events[0];for(const event of events){at-=event[0];if(at<0){chosen=event;break;}}
    await step(chosen[1],chosen[2]);
  }
  const during=w.violations.slice();let end=[];
  if(!during.length){
    // Settle: everything answers, the page is shown on the field tab with an idle gate; nothing may stay stuck.
    // Recovery is judged on the page that is there: no re-render unless no diagnostics page lives (r4 re-rendered always, which hid N15).
    // A page whose mount failed is rendered again, as renderRoute's retry and its "diag.log_retry" do.
    w.shell.endEarlier();w.auto=()=>true;w.device.failDelete=false;w.device.fault=0;w.device.queueFull=false;for(let round=0;round<3;round++){for(const req of w.net.pending())w.net.answer(req);await drain();for(const dialog of w.dialogs)dialog.settle(false);await drain();}w.link='live';w.live({});
    if(OLD||!w.pageAlive()||w.pages[w.gen].failed||w.shell.hidden||!w.shell.online){w.shell.hidden=false;w.shell.online=true;w.shell.go('field');}else if(w.tabs&&w.tabs.kitAlive())await w.tabs.select('field');await drain();await w.advance(40000);w.check('settled');
    const handle=w.context.__handle,o=w.offers(),d=w.device.state;
    if(handle.busy)end.push('I7 the slot is still held: '+handle.busy);if(handle.known!=='current')end.push('I7 knowledge still unknown after 40 s with an idle gate');
    if(o.start===undefined)end.push('I7 the field pane is not painted');else if(o.start!==!d.enabled||o.stop!==Boolean(d.enabled)||o.mark!==Boolean(d.enabled)||o.delete!==(!d.enabled&&d.segments>0)||o.export!==!d.enabled)end.push(`I7 offers do not match the device (${d.enabled?'recording':'stopped'}/${d.segments} segments): ${w.offersText()}`);
    end.push(...w.violations);
  }
  return{seed,trace,during,end,world:w,posts:w.net.count('POST',FD),gets:w.net.count('GET',FD),pages:w.pages.length,effects:w.device.effects.filter(e=>!/refused|no-op/.test(e)).length,duplicates:w.device.effects.filter(e=>/no-op/.test(e)).length};
}

async function seededWalks(){
  const kinds=new Map(),examples=[];let bad=0,posts=0,gets=0,pages=0,steps=0,effects=0,duplicates=0,duplicateWalks=0;
  for(let i=0;i<RUNS;i++){const run=await walk(SEED+i),found=[...run.during,...run.end];posts+=run.posts;gets+=run.gets;pages+=run.pages;steps+=run.trace.length;effects+=run.effects;duplicates+=run.duplicates;if(run.duplicates)duplicateWalks++;
    if(found.length){bad++;const kind=found[0].split(' @ ')[0].replace(/#\d+/g,'#n').replace(/\(.*$/,'').trim();kinds.set(kind,(kinds.get(kind)||0)+1);if(examples.length<SHOW&&!examples.some(e=>e.kind===kind))examples.push({kind,run,found});}}
  console.log(`walked ${steps} steps, ${pages} page instances, ${posts} recorder POSTs, ${gets} recorder GETs, ${effects} actions executed by the device`);
  console.log(`duplicate Start/Stop that reached the device (a second one while it was already in that state): ${duplicates} in ${duplicateWalks} walks`);
  console.log(`walks with a violated invariant: ${bad} of ${RUNS}`);
  for(const [kind,count] of [...kinds].sort((a,b)=>b[1]-a[1]))console.log(`  ${String(count).padStart(5)} x ${kind}`);
  for(const example of examples){console.log(`\n--- example (seed ${example.run.seed}): ${example.found[0]}`);console.log(example.run.world.log.slice(-45).join('\n'));}
  return bad;}

(async()=>{if(MUTANT&&!MUTANTS[MUTANT])throw new Error('unknown mutant '+MUTANT);const id=w0Identity();console.log(`W0 write function: ${id.file}\n  sha256 ${id.sha256}, carries notEmitted: ${id.hasNotEmitted}${MUTANT?'\nmutant "'+MUTANT+'"':''}\n`);
  const failedChecks=await sequences(),badWalks=ONLY?0:await seededWalks();
  if(failedChecks||badWalks){console.log(`diag-recorder-walk=FAIL (${failedChecks} failed checks, ${badWalks} walks with a violated invariant)`);process.exit(1);}
  console.log('diag-recorder-walk=ok');})().catch(error=>{console.error(error);process.exit(1);});
