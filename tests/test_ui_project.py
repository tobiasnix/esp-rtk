# SPDX-License-Identifier: AGPL-3.0-only
"""Project presentation reads actual preview scope and fences explicit writes."""
import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

from frame_assignment_fixtures import FrameFixture, digests
from ui_fixtures import NODE

ROOT = Path(__file__).resolve().parents[1]


def frame_function(name):
    source = (ROOT/'src/72-frame-assignment.js').read_text()
    found = re.search(r'^(?:async )?function '+re.escape(name)+r'\(', source, re.M)
    if found is None:
        raise AssertionError('src/72-frame-assignment.js declares no function '+name)
    start = found.start()
    following = re.search(r'^(?:async )?function \w+\(', source[start+1:], re.M)
    return source[start:start+1+following.start()] if following else source[start:]


def declaration(name, prefix):
    """One top-level declaration of src/<name>: its line, or up to the closing brace at column 0."""
    source = (ROOT/'src'/name).read_text()
    lines = [line for line in source.split('\n') if line.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError('%s must declare %s exactly once' % (name, prefix))
    if not lines[0].endswith('{'):
        return lines[0]
    start = source.index('\n'+prefix)+1
    end = re.compile(r'\n\};?\n').search(source, start)
    return source[start:end.end()]


# The real app helpers the frame flow runs through (store API, tracking action, modal, kit sheet, route cache, notices).
HARNESS_SOURCES = (
    ('10-core.js', ('const tr=', 'const trText=', 'const V2_DE=', 'function localText(', 'const text=', 'const raw=',
                    'function h(', 'const replace=', 'function deviceDateText(', 'const quantity=')),
    ('15-store-api.js', ('const PROJECT_READ_TIMEOUT=', 'let csrfToken=', 'let leavingDocument=',
                         'function requestAbortError(', 'const api={')),
    ('17-route-cache.js', ('const ROUTE_CACHE_LIMIT=', 'const CACHED_VIEWS=', 'const routeCache=', 'function cacheKey(', 'function cacheGet(',
                           'function cachePut(', 'function cacheForget(', 'function forgetTrackingCache(')),
    ('20-navigation.js', ('const MEASURE_ROUTE=', 'const ROUTES=', 'const BRIDGES=', 'function bridgeRow(', 'function resolveRoute(', 'function routeHash(',
                          'const currentRoute=', 'let closingSheetFromHistory=', 'function pushSheetEntry(',
                          'function bindSheetHistory(', 'async function requestSheetClose(')),
    ('25-fix-gate.js', ('const LIVE_DELAYED_MS=', 'function liveLinkState(')),
    ('30-connection.js', ('function livePollIntervalMs(',)),
    ('35-components.js', ('function frameTallyText(', 'function runButtonAction(', 'function iconButton(',
                          'function fieldHelp(', 'async function modal(')),
    ('40-tracking-actions.js', ('let refreshFrameNotice=', 'function applyTrackingMutation(',
                                'async function trackingAction(', 'let reactivationRun=')),
    ('45-capacity.js', ('const capacityNumber=', 'function capacityText(')),
    ('55-notices.js', ('function showError(', 'function showSuccess(', 'function rejectionInfo(')),
    # The storage owner of plan #116 E0: the page's archive action runs through it (started idle in harness_sources()).
    ('60-projects.js', ('function trackingWriteUncertain(', 'function storageOutcome(', 'let storageRun=',
                        'function storageOperation(', 'function storageOperationSet(', 'function storageOperationSubscribe(',
                        'function storageOperationBlocked(', 'function storageOperationBegin(', 'function storageOperationSent(',
                        'function storageOperationEnd(', 'function storageOperationReconcile(',
                        'function storageOperationSettled(', 'const storageObserved=', 'async function maintenanceAction(')),
    ('68-export-flow.js', ('function projectExportFormats(', 'const EXPORT_SHEET_GUARDS=', 'let projectSheetOwner=',
                           'function exportSheetOpen(', 'function guardExportSheetClose(',
                           'async function openProjectSheet(')),
    ('70-project-detail.js', ('function projectActionLock(',)),
)


def harness_sources():
    parts = [declaration(name, prefix) for name, prefixes in HARNESS_SOURCES for prefix in prefixes]
    kit = (ROOT/'src/36-ui-kit.js').read_text()
    parts.append(kit[kit.index('const ui=(()=>{'):])
    parts.append((ROOT/'src/72-frame-assignment.js').read_text())
    # The device was observed idle before the page opened (no maintenance runs; the library mount asks no further).
    parts.append('storageRun={state:"idle",serial:0};')
    return '\n'.join(parts)


# A fake DOM, clock, router and device; every timer runs on the fake clock, promises settle for real.
FRAME_HARNESS = r'''
const assert=require("assert");
globalThis.RtkI18n=require(process.cwd()+"/i18n.js");
let clock=1000,timerSeq=0;const timers=[];
const setTimeout=(fn,ms=0)=>{const t={id:++timerSeq,fn,at:clock+Math.max(0,Number(ms)||0),live:true};timers.push(t);return t.id;};
const clearTimeout=id=>{const t=timers.find(x=>x.id===id);if(t)t.live=false;};
const setInterval=(fn,ms)=>{const t={id:++timerSeq,fn,at:clock+ms,every:ms,live:true};timers.push(t);return t.id;};
const clearInterval=clearTimeout;
const performance={now:()=>clock};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
async function settle(rounds=12){for(let i=0;i<rounds;i++)await flush();}
async function advance(ms){const end=clock+ms;for(;;){const due=timers.filter(t=>t.live&&t.at<=end).sort((a,b)=>a.at-b.at||a.id-b.id)[0];if(!due)break;clock=due.at;if(due.every)due.at+=due.every;else due.live=false;due.fn();await settle(4);}clock=end;await settle();}
const liveTimers=()=>timers.filter(t=>t.live).length;
class Node{}
const camel=name=>name.replace(/-([a-z])/g,(_,c)=>c.toUpperCase()),kebab=name=>name.replace(/[A-Z]/g,c=>"-"+c.toLowerCase());
class El extends Node{
 constructor(tag){super();this.tagName=String(tag).toUpperCase();this.localName=String(tag).toLowerCase();this.attrs={};this.childNodes=[];this.parentNode=null;this.listeners={};this.own="";this.hidden=false;this.disabled=false;this.id="";this.name="";this.value="";this.type="";this.required=false;this.placeholder="";this.maxLength=-1;this.method="";this.open=false;this.returnValue="";this.style={};this.className="";this.tabIndex=0;
  const self=this;this.dataset=new Proxy({},{get:(_,k)=>typeof k==="string"?self.getAttribute("data-"+kebab(k))??undefined:undefined,set:(_,k,v)=>{self.setAttribute("data-"+kebab(k),v);return true;},deleteProperty:(_,k)=>{self.removeAttribute("data-"+kebab(k));return true;}});
  this.classList={contains:n=>this.className.split(/\s+/).includes(n),add:(...n)=>{this.className=[...new Set([...this.className.split(/\s+/).filter(Boolean),...n])].join(" ");},remove:(...n)=>{this.className=this.className.split(/\s+/).filter(x=>x&&!n.includes(x)).join(" ");},toggle:(n,on)=>{const want=on===undefined?!this.classList.contains(n):Boolean(on);if(want)this.classList.add(n);else this.classList.remove(n);return want;}};}
 get children(){return this.childNodes.filter(c=>c instanceof El);}
 get firstChild(){return this.childNodes[0]||null;}
 get parentElement(){return this.parentNode instanceof El?this.parentNode:null;}
 get isConnected(){let n=this;while(n.parentNode)n=n.parentNode;return n===documentRoot;}
 get textContent(){return this.own+this.childNodes.map(c=>c.textContent).join("");}
 set textContent(v){this.own=String(v);this.detach();}
 get innerText(){return this.textContent;}
 detach(){this.childNodes.forEach(c=>{blurWithin(c);c.parentNode=null;});this.childNodes=[];}
 contains(n){for(;n;n=n.parentNode)if(n===this)return true;return false;}
 setAttribute(n,v){this.attrs[n]=String(v);if(n==="id")this.id=String(v);if(n==="class")this.className=String(v);}
 getAttribute(n){if(n==="class")return this.className||null;if(n==="id")return this.id||null;return Object.prototype.hasOwnProperty.call(this.attrs,n)?this.attrs[n]:null;}
 hasAttribute(n){return this.getAttribute(n)!==null;}
 removeAttribute(n){delete this.attrs[n];}
 toggleAttribute(n,on){const want=on===undefined?!this.hasAttribute(n):Boolean(on);if(want)this.setAttribute(n,"");else this.removeAttribute(n);return want;}
 adopt(c){if(typeof c==="string")c=document.createTextNode(c);if(c.parentNode)c.parentNode.removeChild(c);c.parentNode=this;return c;}
 removeChild(c){blurWithin(c);this.childNodes=this.childNodes.filter(x=>x!==c);c.parentNode=null;return c;}
 append(...cs){for(const c of cs)this.childNodes.push(this.adopt(c));}
 prepend(...cs){this.childNodes.unshift(...cs.map(c=>this.adopt(c)));}
 replaceChildren(...cs){this.own="";this.detach();this.append(...cs);}
 replaceWith(...cs){const p=this.parentNode;if(!p)return;const i=p.childNodes.indexOf(this);const adopted=cs.map(c=>p.adopt(c));blurWithin(this);p.childNodes.splice(p.childNodes.indexOf(this),1,...adopted);this.parentNode=null;void i;}
 remove(){if(this.parentNode)this.parentNode.removeChild(this);}
 addEventListener(t,fn,o={}){if(o&&o.signal){if(o.signal.aborted)return;o.signal.addEventListener("abort",()=>this.removeEventListener(t,fn),{once:true});}(this.listeners[t]=this.listeners[t]||[]).push({fn,once:Boolean(o&&o.once)});}
 removeEventListener(t,fn){this.listeners[t]=(this.listeners[t]||[]).filter(l=>l.fn!==fn);}
 dispatchEvent(e){e.target=e.target||this;const ls=(this.listeners[e.type]||[]).slice();for(const l of ls){if(l.once)this.removeEventListener(e.type,l.fn);l.fn.call(this,e);}return!e.defaultPrevented;}
 matches(sel){return sel.split(",").some(part=>{const s=part.trim(),m=/^([a-z0-9]*)((?:[.#][\w-]+|\[[^\]]+\])*)$/i.exec(s);if(!m)throw Error("unsupported selector "+s);if(m[1]&&this.localName!==m[1].toLowerCase())return false;for(const piece of m[2].match(/[.#][\w-]+|\[[^\]]+\]/g)||[]){if(piece[0]===".")if(!this.classList.contains(piece.slice(1)))return false;if(piece[0]==="#")if(this.id!==piece.slice(1))return false;if(piece[0]==="["){const a=/^\[([\w-]+)(?:="?([^"\]]*)"?)?\]$/.exec(piece);const v=a[1]==="open"?(this.open?"":null):this.getAttribute(a[1]);if(v===null)return false;if(a[2]!==undefined&&v!==a[2])return false;}}return true;});}
 querySelectorAll(sel){const out=[],walk=n=>{for(const c of n.children){if(c.matches(sel))out.push(c);walk(c);}};walk(this);return out;}
 querySelector(sel){return this.querySelectorAll(sel)[0]||null;}
 closest(sel){for(let n=this;n instanceof El;n=n.parentNode)if(n.matches(sel))return n;return null;}
 focus(){if(this.isConnected)focused=this;}
 click(){if(this.disabled)return;const e={type:"click",target:this,preventDefault(){},stopPropagation(){}};this.dispatchEvent(e);if(this.type==="submit"){const form=this.closest("form");if(form)form.requestSubmit();}}
 getClientRects(){return this.hidden?[]:[{}];}
 showModal(){this.open=true;}
 close(v){if(!this.open)return;this.open=false;if(v!==undefined)this.returnValue=v;this.dispatchEvent({type:"close"});}
 get elements(){const byName={};this.querySelectorAll("input,select,textarea").forEach(i=>{byName[i.name]=i;});return byName;}
 reportValidity(){return true;}
 requestSubmit(){const e={type:"submit",target:this,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;}};this.dispatchEvent(e);}
 setCustomValidity(){}
}
class TextNode extends Node{constructor(v){super();this.data=String(v);this.parentNode=null;}get textContent(){return this.data;}}
// As in a browser: an element that leaves the document (also when it is put back at once) loses the focus.
let focused=null;const docListeners={},blurWithin=node=>{for(let n=focused;n;n=n.parentNode)if(n===node){focused=null;return;}};
const document={hidden:false,get activeElement(){return focused;},createElement:tag=>new El(tag),createElementNS:(ns,tag)=>new El(tag),createTextNode:v=>new TextNode(v),getElementById:id=>documentRoot.querySelector("#"+id),
 addEventListener(t,fn){(docListeners[t]=docListeners[t]||[]).push(fn);},removeEventListener(t,fn){docListeners[t]=(docListeners[t]||[]).filter(x=>x!==fn);}};
const getComputedStyle=()=>({visibility:"visible",opacity:"1"});
const documentRoot=new El("html"),main=new El("main"),overlay=new El("div");documentRoot.append(main,overlay);
const overlayAppend=overlay.append.bind(overlay);overlay.append=(...nodes)=>{overlayAppend(...nodes);nodes.forEach(n=>{if(n.localName==="dialog")bindSheetHistory(n,n.dataset.historyReuse==="true");});};
const setHidden=hidden=>{document.hidden=hidden;(docListeners.visibilitychange||[]).slice().forEach(fn=>fn({type:"visibilitychange"}));};
const docListenerCount=type=>(docListeners[type]||[]).length;
const navigator={onLine:true};
const location={hash:"#projects/p1",pathname:"/ui-v2",search:"",href:"/ui-v2#projects/p1"};
let historyHold=false;const heldBacks=[],historyStack=[];
const history={state:null,pushState(s){historyStack.push(this.state);this.state=s;},replaceState(s){this.state=s;},back(){this.state=historyStack.pop()||null;const land=()=>{const s=ignoredSheetPops.shift();if(s)s();};if(historyHold)heldBacks.push(land);else Promise.resolve().then(land);}};
const releaseBacks=()=>heldBacks.splice(0).forEach(fn=>fn());
let activeController=new AbortController(),renders=0,repaints=0,globalStatus=0,frameNoticeCalls=0;
const renderRoute=()=>{renders++;if(activeController)activeController.abort();activeController=new AbortController();};
const store={state:{live:null,tracking:null},set(patch){Object.assign(this.state,patch);}};
const invalidateLive=()=>{},updateGlobalStatus=()=>{globalStatus++;},statusRefs=null,restartHoldActive=()=>false,signInRedirect=()=>{},guardStaleSubmit=()=>null;
const fieldSetupDirtyGuard=null;
let liveAge=null;const liveView=intervalMs=>liveAge===null?{age:null,link:"connecting",never:true}:{age:liveAge,link:liveLinkState(liveAge,intervalMs),never:false};
const feedback=new Map(),feedbackLog=[];
const FEEDBACK_SUCCESS_MS=4000;
const showFeedback=spec=>{const item=Object.assign({},spec);feedback.set(spec.key||spec.text,item);feedbackLog.push(item);return spec.key;},dismissFeedback=key=>{feedback.delete(key);};
const notes=key=>feedbackLog.filter(item=>item.key===key);
const requests=[];let device=null;
const respond=(status,payload)=>({ok:status>=200&&status<300,status,body:null,json:async()=>JSON.parse(JSON.stringify(payload)),text:async()=>JSON.stringify(payload),blob:async()=>null,arrayBuffer:async()=>null});
const fetch=(path,options={})=>{const entry={path,method:options.method||"GET",body:options.body?JSON.parse(options.body):null,options};requests.push(entry);return new Promise((resolve,reject)=>{const signal=options.signal;entry.resolve=resolve;entry.reject=reject;if(signal)signal.addEventListener("abort",()=>reject(Object.assign(new Error("aborted"),{name:"AbortError"})),{once:true});const answer=device?device(entry):undefined;if(answer!==undefined)Promise.resolve(answer).then(a=>a instanceof Error?reject(a):resolve(a));});};
const posts=action=>requests.filter(r=>r.method==="POST"&&r.body&&r.body.action===action);
const gets=path=>requests.filter(r=>r.method==="GET"&&r.path===path);
const go=hash=>{location.hash="#"+hash;renderRoute();};
// Window listeners of the modules under test; navigate() is a hash navigation as the browser delivers it.
const windowListeners={},addEventListener=(type,fn)=>{(windowListeners[type]=windowListeners[type]||[]).push(fn);};
const navigate=hash=>{location.hash="#"+hash;(windowListeners.hashchange||[]).slice().forEach(fn=>fn({type:"hashchange"}));renderRoute();};
// The Export sheet's own format control and its project actions are out of scope: a node and recorders.
const chosenRuns=[],exportGeojsonControl=()=>Object.assign(h("div",{}),{setFormat(){}}),renameProject=project=>{chosenRuns.push(["rename",project.id]);return Promise.resolve();},deleteProject=project=>{chosenRuns.push(["delete",project.id]);};
// A recorder by default; a test of the real action assigns the page's own implementation (realArchiveProject).
let archiveProject=project=>{chosenRuns.push(["archive",project.id]);};
'''


def run_frame_harness(case, body, extra=''):
    script = FRAME_HARNESS + harness_sources() + '\n' + extra + '\n(async()=>{\n' + body + \
        '\n})().catch(error=>{console.error(error&&error.stack||String(error));process.exitCode=1;});\n'
    # On stdin: with the real project page the script is longer than one command-line argument may be.
    result = subprocess.run([NODE, '-'], input=script, cwd=ROOT, capture_output=True, text=True, timeout=60)
    case.assertEqual(result.returncode, 0, result.stderr[-4000:])
    return result.stdout


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectFramePresentation(FrameFixture, unittest.TestCase):
    def run_node(self, names, body):
        program = "const assert=require('assert');\n"+'\n'.join(frame_function(name) for name in names)+'\n'+body
        result = subprocess.run([NODE, '-e', program], cwd=ROOT, capture_output=True,
                                text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_three_scope_counts_come_from_actual_read_only_producer(self):
        project = self.legacy_project()
        before = digests(self.tmp)
        preview = self.preview(project)
        self.assertIn("assignment", preview)
        self.assertIsNone(preview["assignment"])
        self.run_node(['frameAssignmentCounts'],
                      'assert.deepStrictEqual(frameAssignmentCounts('+json.dumps(preview)+'),'
                      '{affected:6,unknown:1,recorded:2});')
        self.assertEqual(digests(self.tmp), before)

    def test_missing_or_malformed_counts_stay_unknown_instead_of_zero(self):
        self.run_node(['frameAssignmentCounts'], '''
assert.deepStrictEqual(frameAssignmentCounts({}),{affected:null,unknown:null,recorded:null});
for(const bad of [true,false,"6",-1,1.5,NaN,Infinity,null,undefined])
 assert.deepStrictEqual(frameAssignmentCounts({total:bad,other_unknown:bad,recorded_frame_count:bad}),{affected:null,unknown:null,recorded:null});
assert.deepStrictEqual(frameAssignmentCounts({total:0,other_unknown:0,recorded_frame_count:0}),{affected:0,unknown:0,recorded:0});
''')

    def test_existing_assignment_precedes_defaults_and_prefill_never_mutates_inputs(self):
        self.run_node(['frameAssignmentValues'], '''
const setup={values:{reference_frame:"Synthetic default",reference_frame_epoch:"2010.0"}},preview={assignment:{reference_frame:"Recorded statement",reference_frame_epoch:"2020.0"}},project={frame_assignment:{reference_frame:"Older statement"}};
const before=JSON.stringify([setup,preview,project]);
assert.deepStrictEqual(frameAssignmentValues(preview,project,setup),{reference_frame:"Recorded statement",reference_frame_epoch:"2020.0"});
assert.deepStrictEqual(frameAssignmentValues({assignment:null},project,setup),{reference_frame:"Synthetic default",reference_frame_epoch:"2010.0"});
assert.deepStrictEqual(frameAssignmentValues({},project,setup),{reference_frame:"Synthetic default",reference_frame_epoch:"2010.0"});
assert.deepStrictEqual(frameAssignmentValues({assignment:null},project,null),{reference_frame:"",reference_frame_epoch:""});
assert.deepStrictEqual(frameAssignmentValues({assignment:null},project,{defaults:setup.values}),{reference_frame:"",reference_frame_epoch:""});
assert.deepStrictEqual(frameAssignmentValues({}, {},setup),{reference_frame:"Synthetic default",reference_frame_epoch:"2010.0"});
assert.deepStrictEqual(frameAssignmentValues({}, {},null),{reference_frame:"",reference_frame_epoch:""});
assert.deepStrictEqual(frameAssignmentValues({}, {},{values:{reference_frame:12,reference_frame_epoch:true}}),{reference_frame:"",reference_frame_epoch:""});
assert.equal(JSON.stringify([setup,preview,project]),before);
''')


FRAME_PROJECTS = r'''
const p1={id:"p1",name:"Synthetic frame project",frames:{unknown:4},unknown_frames:true},p2={id:"p2",name:"Survey <&> \"field\"",frames:{unknown:2},unknown_frames:true};
const ended=name=>name+": "+tr("frame.ended","Frame check ended. Check again.");
const fresh=()=>{location.hash="#projects/p1";activeController=new AbortController();document.hidden=false;navigator.onLine=true;leavingDocument=false;frameRuns.clear();feedbackLog.length=0;feedback.clear();};
frameBlockRepaint=()=>{repaints++;};
const exportSheet=()=>{const node=h("dialog",{class:"action-sheet export-sheet"});overlay.append(node);node.showModal();return node;};
'''


@unittest.skipUnless(NODE, 'Node unavailable')
class FrameRunOwnership(unittest.TestCase):
    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + body)

    def test_one_run_per_project_and_owner_checked_release(self):
        self.run_js(r'''
const A=frameRunStart(p1);assert.ok(A);assert.equal(A.phase,"check");assert.equal(A.name,"Synthetic frame project");
assert.equal(frameRunStart(p1),null);assert.equal(frameRunStart(p1,"revoke"),null);
const B=frameRunStart(p2);assert.ok(B);assert.notEqual(A,B);
frameRunRelease({projectId:"p1"});assert.equal(frameRuns.get("p1"),A);
let rebuilt=0;assert.equal(frameRunDefer("p1",activeController.signal,()=>rebuilt++),true);
frameRunRelease(A);assert.equal(frameRuns.has("p1"),false);assert.equal(rebuilt,1);const after=repaints;
frameRunRelease(A);assert.equal(rebuilt,1);assert.equal(repaints,after);assert.equal(frameRuns.get("p2"),B);
const R=frameRunStart(p1,"revoke");assert.equal(R.phase,"confirm");assert.equal(R.kind,"revoke");
''')

    def test_page_instance_end_ends_the_run_visibly_before_save(self):
        self.run_js(r'''
for(const phase of ["check","defaults","confirm"]){
 fresh();const run=frameRunStart(p1);assert.equal(frameRunPhase(run,phase),true);activeController.abort();
 assert.equal(run.ended,true,phase);assert.equal(run.sheet.signal.aborted,true,phase);assert.equal(frameRuns.has("p1"),false,phase);
 const own=notes("frame:p1");assert.equal(own.length,1,phase);assert.equal(own[0].text,ended("Synthetic frame project"));assert.equal(own[0].ttl,undefined);
 activeController.abort();setHidden(true);setHidden(false);assert.equal(notes("frame:p1").length,1,phase);
}
fresh();const run=frameRunStart(p1);run.confirmed=true;frameRunPhase(run,"save");activeController.abort();
assert.equal(run.ended,false);assert.equal(run.sheet.signal.aborted,false);assert.equal(notes("frame:p1").length,0);assert.equal(frameRuns.get("p1"),run);
''')

    def test_ownership_fails_for_every_instance_end(self):
        self.run_js(r'''
const cases={
 replaced:()=>{go("device/display");go("projects/p1");},
 aborted:()=>activeController.abort(),
 hidden:()=>{document.hidden=true;},
 offline:()=>{navigator.onLine=false;},
 otherRoute:()=>{location.hash="#device/display";},
 otherProject:()=>{location.hash="#projects/p2";},
 // #113 A1: the stakeout tab is the same page; leaving it for the old stakeout pages ends the page controller (renderRoute).
 focusStakeout:()=>{location.hash="#projects/p1/import";activeController.abort();},
 leaving:()=>{leavingDocument=true;},
 ended:run=>{run.ended=true;},
};
for(const [name,end] of Object.entries(cases)){fresh();const run=frameRunStart(p1);assert.equal(frameRunOwned(run),true,name);end(run);assert.equal(frameRunOwned(run),false,name);}
fresh();location.hash="#projects/p1/points";assert.equal(frameRunOwned(frameRunStart(p1)),true);
fresh();const tabRun=frameRunStart(p1);location.hash="#projects/p1/stakeout";assert.equal(frameRunOwned(tabRun),true,"the stakeout tab keeps the page");
''')

    def test_settling_run_stays_until_its_request_ends(self):
        self.run_js(r'''
const run=frameRunStart(p1);run.settling=true;activeController.abort();
assert.equal(run.ended,true);assert.equal(frameRuns.get("p1"),run);
activeController=new AbortController();assert.equal(frameRunStart(p1),null);
run.settling=false;frameRunRelease(run);assert.equal(frameRuns.has("p1"),false);
assert.equal(notes("frame:p1").length,1);assert.ok(frameRunStart(p1));
''')

    def test_revalidation_rerender_is_deferred_until_the_run_is_released(self):
        self.run_js(r'''
let calls=0;const run=frameRunStart(p1);
assert.equal(frameRunDefer("p1",activeController.signal,()=>calls++),true);assert.equal(calls,0);
assert.equal(frameRunDefer("p1",new AbortController().signal,()=>calls++),false);
assert.equal(frameRunDefer("p2",activeController.signal,()=>calls++),false);
frameRunRelease(run);assert.equal(calls,1);
fresh();const next=frameRunStart(p1);assert.equal(frameRunDefer("p1",activeController.signal,()=>calls++),true);
renderRoute();assert.equal(next.ended,true);assert.equal(frameRuns.has("p1"),false);assert.equal(calls,1);
''')

    def test_missing_project_ends_the_run_and_closes_its_sheet(self):
        self.run_js(r'''
const run=frameRunStart(p1);frameRunPhase(run,"confirm");let calls=0;
const dialog=ui.sheet({signal:run.sheet.signal,title:"Synthetic",submit:"Go"});await settle();
assert.equal(overlay.querySelectorAll("dialog[open]").length,1);
assert.equal(frameRunDefer("p1",activeController.signal,()=>calls++),true);
frameRunEndProject("p1","Project not found");await settle();
assert.equal(run.sheet.signal.aborted,true);assert.equal(overlay.querySelectorAll("dialog[open]").length,0);assert.equal(await dialog.result,null);
assert.deepEqual(notes("frame:p1").map(item=>item.text),["Synthetic frame project: Project not found"]);
assert.equal(calls,0);assert.equal(frameRuns.has("p1"),false);
fresh();const saving=frameRunStart(p1);saving.confirmed=true;frameRunPhase(saving,"save");frameRunEndProject("p1","Project not found");
assert.equal(saving.ended,false);assert.equal(notes("frame:p1").length,0);
''')
        detail = (ROOT/'src/70-project-detail.js').read_text()
        self.assertTrue('const showMissing=()=>{frameRunEndProject(route.params.id,localText("Project not found"));' in detail)
        self.assertTrue('frameMissingHandlerSet(signal,showMissing);' in detail)
        # Every path to "project not found" runs through showMissing: the first read, the metadata after a map
        # failure (70:31) and the revalidation (70:112).
        self.assertTrue('if(!project){showMissing();return;}' in detail)
        # Both answers of the page's own read pass the block's read order first (fix round 4, R-106).
        offered = 'order);const fresh=frame.tracking,found=(fresh.projects||[]).find(item=>item.id===project.id);'
        self.assertTrue('frame.take(result.tracking,'+offered+'store.set({tracking:fresh});if(!found){forgetTrackingCache(project.id);showMissing();return;}renderProjectWithoutMap(found' in detail)
        self.assertTrue('if(signal.aborted)return;frame.take(answer,'+offered+'if(!found){' in detail)
        self.assertTrue('clearTimeout(mapTimer);showMissing();return;}store.set({tracking:fresh})' in detail)
        self.assertEqual(detail.count('showMissing()'), 3)

    def test_deferred_rebuild_waits_for_the_export_sheet(self):
        # Fix round 1, finding 3: the real Export sheet runs its chosen action after its result and history settled;
        # the deferred rebuild waits for all of it, then checks the owner (controller, visibility, route) again.
        self.run_js(r'''
for(const end of ["settled","replaced","route"]){
 fresh();chosenRuns.length=0;let rebuilt=0;const run=frameRunStart(p1);run.settling=true;
 assert.equal(frameRunDefer("p1",activeController.signal,()=>{rebuilt++;renderRoute();}),true,end);
 const sheet=openProjectSheet(Object.assign({},p1,{feature_count:3}),{active_line:null},"project",activeController.signal);await settle();
 assert.equal(exportSheetOpen(),true,end);
 setHidden(true);assert.equal(activeController.signal.aborted,false);assert.equal(run.ended,true,end);setHidden(false);
 run.settling=false;frameRunRelease(run);assert.equal(rebuilt,0,end);
 historyHold=true;overlay.querySelector("[data-project-action=rename]").click();await settle();
 assert.equal(exportSheetOpen(),false,end);assert.equal(rebuilt,0,end+": no rebuild before Export settled");
 if(end==="replaced")renderRoute();if(end==="route")location.hash="#device/display";
 historyHold=false;releaseBacks();await sheet;await settle();
 assert.deepEqual(chosenRuns,end==="settled"?[["rename","p1"]]:[],end+": the chosen action");assert.equal(rebuilt,end==="settled"?1:0,end+": rebuild");
}
fresh();let rebuilt=0;const run=frameRunStart(p1);run.settling=true;frameRunDefer("p1",activeController.signal,()=>rebuilt++);
const sheet=openProjectSheet(p1,{active_line:null},"export",activeController.signal);await settle();setHidden(true);run.settling=false;frameRunRelease(run);
overlay.querySelector("dialog.export-sheet").close("cancel");await sheet;await settle();assert.equal(rebuilt,0,"hidden at settlement");setHidden(false);
''')

    def test_hiding_ends_the_run_even_with_the_export_sheet_open(self):
        self.run_js(r'''
const sheet=exportSheet();const run=frameRunStart(p1);
setHidden(true);assert.equal(activeController.signal.aborted,false);
assert.equal(run.ended,true);assert.deepEqual(notes("frame:p1").map(item=>item.text),[ended("Synthetic frame project")]);
setHidden(false);assert.equal(frameRunOwned(run),false);assert.equal(frameRuns.has("p1"),false);
assert.equal(docListenerCount("visibilitychange"),0);
fresh();const saving=frameRunStart(p1);saving.confirmed=true;frameRunPhase(saving,"save");setHidden(true);
assert.equal(saving.ended,false);assert.equal(notes("frame:p1").length,0);assert.equal(frameRuns.get("p1"),saving);
sheet.close("cancel");
''')

    def test_ticker_writes_elapsed_seconds_per_project(self):
        self.run_js(r'''
const one=h("span",{"data-frame-elapsed":"p1"}),two=h("span",{"data-frame-elapsed":"p2"});main.append(one,two);
const A=frameRunStart(p1);await advance(2000);const B=frameRunStart(p2);await advance(3000);
assert.equal(one.textContent,trText("ui.loading_elapsed","… {seconds} s",{seconds:5}));
assert.equal(two.textContent,trText("ui.loading_elapsed","… {seconds} s",{seconds:3}));
frameRunRelease(A);frameRunRelease(B);one.textContent="";two.textContent="";await advance(5000);
assert.equal(one.textContent,"");assert.equal(two.textContent,"");assert.equal(frameTicker,0);assert.equal(liveTimers(),0);
''')

    def test_forget_tracking_cache_drops_every_focus_entry_of_the_project(self):
        # #113 A1.3: a project page is one cache entry whatever its focus; forgetTrackingCache alone drops it.
        self.run_js(r'''
for(const path of ["projects/p1","projects/p1/points","projects/p10"])cachePut(resolveRoute(path),{});
assert.deepEqual([...routeCache.keys()].sort(),["projects/p1","projects/p10"]);
forgetTrackingCache("p1");assert.deepEqual([...routeCache.keys()],["projects/p10"]);
''')


# A stateful synthetic device: every stored write changes the scope and assignment tokens (tracking/frames.py:339),
# so a 409 comes from the token comparison (:452), never from a scripted answer. Every answer carries tracking_live.
FRAME_DEVICE = r'''
const dev={version:0,assignment:null,rtk:21,other:4,recorded:5,revision:10,previewRevision:null,hold:new Set(),held:[],tokens:0,setupHold:false,sessionHold:false,sessionFails:false,trackingHold:false,trackingFails:false,missing:false,dropAnswer:null,onTrackingRead:null};
const scope=()=>"scope-"+dev.version,stored=()=>dev.assignment&&{reference_frame:dev.assignment.reference_frame,reference_frame_epoch:dev.assignment.reference_frame_epoch,assigned_at:846720000,count:dev.assignment.count,token:"assign-"+dev.version};
const live=()=>({revision:dev.revision});
const commit=body=>{
 if(body.action==="assign_reference_frame"){if(body.scope_token!==scope())return respond(409,{error:"frame_scope_changed",message:"The points of this project changed during the check; review the assignment again."});dev.version++;dev.assignment={reference_frame:body.reference_frame,reference_frame_epoch:body.reference_frame_epoch,count:body.expected_count};return respond(200,{ok:true,tracking_live:live()});}
 if(body.action==="revoke_reference_frame"){const now=stored();if(!now||body.assignment_token!==now.token)return respond(409,{error:"frame_assignment_changed",message:"The frame assignment of this project changed meanwhile; check it again."});dev.version++;dev.assignment=null;return respond(200,{ok:true,tracking_live:live()});}
 throw Error("unexpected "+body.action);};
const previewAnswer=body=>respond(200,{project_id:body.project_id,total:dev.rtk,other_unknown:dev.other,recorded_frame_count:dev.recorded,new_unknown:dev.assignment?dev.rtk-dev.assignment.count:dev.rtk,lines:[{id:"l1",name:"Line A",count:20}],more_lines:0,points:1,scope_token:scope(),assignment:stored(),tracking_live:{revision:dev.previewRevision??dev.revision}});
const deviceProject=()=>({id:"p1",name:"Synthetic frame project",frames:dev.assignment?{"Recorded-Frame":5,[dev.assignment.reference_frame]:dev.assignment.count,unknown:dev.other}:{"Recorded-Frame":5,unknown:dev.rtk+dev.other},mixed_frames:true,unknown_frames:!dev.assignment,frame_assignment:stored()});
device=entry=>{const body=entry.body;
 if(entry.path==="/api/session")return dev.sessionHold?undefined:dev.sessionFails?new TypeError("Failed to fetch"):respond(200,{csrf_token:"csrf-"+(++dev.tokens)});
 if(entry.path==="/api/field-setup")return dev.setupHold?undefined:respond(200,{values:{reference_frame:"Synthetic default",reference_frame_epoch:""}});
 if(entry.path==="/api/tracking"&&entry.method==="GET"){if(dev.onTrackingRead)dev.onTrackingRead();return dev.trackingHold?undefined:dev.trackingFails?new TypeError("Failed to fetch"):respond(200,{revision:dev.revision,projects:dev.missing?[]:[deviceProject()]});}
 if(dev.hold.has(body.action)){dev.held.push(entry);return undefined;}
 if(body.action==="frame_assignment_preview")return previewAnswer(body);
 if(dev.dropAnswer===body.action){commit(body);return new TypeError("Failed to fetch");}
 return commit(body);};
const releaseHeld=action=>{const entry=dev.held.find(item=>item.body.action===action);dev.held.splice(dev.held.indexOf(entry),1);entry.resolve(action==="frame_assignment_preview"?previewAnswer(entry.body):commit(entry.body));};
const lateCommit=action=>{const entry=dev.held.find(item=>item.body.action===action);dev.held.splice(dev.held.indexOf(entry),1);commit(entry.body);};
const sheetNow=()=>overlay.querySelector("dialog[open]");
const sheets=()=>overlay.querySelectorAll("dialog").length;
const submit=async values=>{const form=sheetNow().querySelector("form");for(const [key,value] of Object.entries(values||{})){form.elements[key].value=value;form.dispatchEvent({type:"input"});}form.requestSubmit();await settle();};
const cancel=async()=>{sheetNow().close("cancel");await settle();};
const assignNow=async()=>{assignReferenceFrame(deviceProject());await settle();};
const assignedProject=()=>{dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};return deviceProject();};
const writes=()=>posts("assign_reference_frame").length+posts("revoke_reference_frame").length;
const frameNotes=()=>feedbackLog.filter(item=>item.key==="frame:p1");
const NAME="Synthetic frame project";
'''


@unittest.skipUnless(NODE, 'Node unavailable')
class FrameFlow(unittest.TestCase):
    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + body)

    def test_nothing_is_sent_without_the_confirmation_tap(self):
        self.run_js(r'''
await assignNow();assert.equal(sheets(),1);assert.equal(gets("/api/field-setup").length,1);await cancel();
assert.equal(writes(),0);assert.equal(frameRuns.size,0);assert.equal(frameNotes().length,0);
await assignNow();await submit({reference_frame:"Synthetic-Frame",reference_frame_epoch:"2020.0"});
assert.deepEqual(posts("assign_reference_frame").map(entry=>entry.body),[{action:"assign_reference_frame",project_id:"p1",reference_frame:"Synthetic-Frame",reference_frame_epoch:"2020.0",expected_count:21,scope_token:"scope-0"}]);
assert.equal(posts("assign_reference_frame")[0].options.timeout,120000);
assert.equal(feedback.get("action").text,NAME+": "+capacityText("Reference frame assigned to {count} points",{count:21}));
assert.equal(renders,1);assert.equal(frameRuns.size,0);
''')

    def test_instance_end_in_every_phase_sends_nothing_and_notes_once(self):
        self.run_js(r'''
for(const phase of ["check","defaults","confirm"]){
 fresh();dev.hold.clear();dev.held.length=0;dev.setupHold=false;const before=sheets();
 if(phase==="check")dev.hold.add("frame_assignment_preview");if(phase==="defaults")dev.setupHold=true;
 await assignNow();assert.equal(frameRuns.get("p1").phase,phase,phase);
 go("device/display");go("projects/p1");await settle();
 if(phase==="check")releaseHeld("frame_assignment_preview");
 await settle();assert.equal(writes(),0,phase);assert.equal(overlay.querySelectorAll("dialog[open]").length,0,phase);
 assert.equal(sheets(),phase==="confirm"?before:before,phase);
 assert.deepEqual(frameNotes().map(item=>item.text),[ended(NAME)],phase);assert.equal(frameRuns.size,0,phase);
}
''')

    def test_confirmation_is_latched_at_the_submit_event(self):
        self.run_js(r'''
// (a) the instance ends before the tap: nothing is sent, one note.
for(const end of [()=>go("device/display"),()=>renderRoute(),()=>setHidden(true)]){
 fresh();await assignNow();end();await settle();setHidden(false);
 assert.equal(sheetNow(),null);assert.equal(writes(),0);assert.equal(frameNotes().length,1);}
// (b) after the tap the latched intent is sent and reported, whatever happens while history and token settle.
const ends=[()=>{activeController=new AbortController();},()=>go("device/display"),()=>renderRoute()];
for(const [index,end] of ends.entries())for(const wait of ["history","session"]){
 fresh();dev.version=0;dev.assignment=null;const sent=writes();await assignNow();
 if(wait==="history")historyHold=true;else{csrfToken=null;dev.sessionHold=true;}
 await submit();end();await settle();
 if(wait==="history"){assert.equal(writes(),sent,"held history");historyHold=false;releaseBacks();}
 else{const session=requests.filter(entry=>entry.path==="/api/session").pop();assert.equal(writes(),sent);dev.sessionHold=false;session.resolve(respond(200,{csrf_token:"csrf-late"}));}
 await settle();assert.equal(writes(),sent+1,wait+index);assert.equal(feedback.get("action").text,NAME+": "+capacityText("Reference frame assigned to {count} points",{count:21}));
 assert.equal(frameNotes().filter(item=>item.text===ended(NAME)).length,0,wait+index);assert.equal(frameRuns.size,0);}
// (c) a tap on a run whose controller was replaced in the same turn sends nothing.
fresh();dev.version=0;dev.assignment=null;const sent=writes();await assignNow();activeController=new AbortController();await submit();
assert.equal(writes(),sent);assert.deepEqual(frameNotes().map(item=>item.text),[ended(NAME)]);assert.equal(frameRuns.size,0);
''')

    def test_token_cache_race_takes_the_not_sent_path(self):
        self.run_js(r'''
const realCsrf=api.csrf;
const race=effect=>{api.csrf=async function(){const token=await realCsrf.call(this);effect();return token;};};
for(const [label,effect,text] of [["token",()=>{csrfToken=null;},tr("ui.action_refused_reload","Action refused. Reload the page and try again.")],["reactivation",()=>{reactivationRun={};},tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data.")]])
 for(const kind of ["assign","revoke"]){
  fresh();api.csrf=realCsrf;reactivationRun=null;await realCsrf.call(api);const sessions=requests.filter(entry=>entry.path==="/api/session").length,reads=gets("/api/tracking").length;
  if(kind==="assign"){dev.version=0;dev.assignment=null;await assignNow();}else{revokeReferenceFrame(assignedProject());await settle();}
  race(effect);await submit();api.csrf=realCsrf;
  assert.equal(requests.filter(entry=>entry.path==="/api/session").length,sessions,label+kind);assert.equal(writes(),0,label+kind);
  assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": "+text]],label+kind);
  assert.equal(gets("/api/tracking").length,reads,label+kind);assert.equal(frameRuns.size,0,label+kind);}
''')

    def test_token_failure_before_the_post_is_reported_as_not_sent(self):
        self.run_js(r'''
await assignNow();csrfToken=null;dev.sessionFails=true;await submit();
assert.equal(writes(),0);assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": Failed to fetch"]]);
assert.equal(feedbackLog.some(item=>item.text.includes(tr("frame.uncertain","No confirmation from the device – reading the stored state."))),false);
assert.equal(gets("/api/tracking").length,0);assert.equal(frameRuns.size,0);
''')

    def test_preview_tracking_live_never_reaches_the_store(self):
        self.run_js(r'''
let notices=0;dev.hold.add("frame_assignment_preview");await assignNow();
go("device/display");go("projects/p1");store.set({live:{revision:20}});refreshFrameNotice=()=>notices++;
releaseHeld("frame_assignment_preview");await settle();
assert.equal(store.state.live.revision,20);assert.equal(notices,0);assert.equal(globalStatus,0);assert.equal(sheets(),0);
dev.hold.clear();fresh();await assignNow();assert.equal(sheets(),1);assert.equal(store.state.live.revision,20);assert.equal(notices,0);assert.equal(globalStatus,0);
assert.ok(posts("frame_assignment_preview").every(entry=>entry.options.timeout===120000));await cancel();
fresh();reactivationRun={};const count=requests.length;await assignNow();reactivationRun=null;
assert.equal(requests.length,count);assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": "+tr("ui.reactivation_busy","Reactivation is still running. Wait until it finishes before changing survey data.")]]);
''')

    def test_confirmed_write_outcome_is_reported_after_leaving(self):
        self.run_js(r'''
dev.hold.add("assign_reference_frame");await assignNow();await submit();go("device/display");const after=renders;
releaseHeld("assign_reference_frame");await settle();
assert.deepEqual(feedbackLog.filter(item=>item.kind==="ok").map(item=>item.text),[NAME+": "+capacityText("Reference frame assigned to {count} points",{count:21})]);assert.equal(renders,after);
fresh();dev.hold.clear();dev.version=5;dev.assignment=null;await assignNow();dev.version=6;await submit();go("device/display");await settle();
assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": The points of this project changed during the check; review the assignment again."]]);
fresh();dev.hold.clear();dev.assignment=null;await assignNow();const before=renders;await submit();
assert.equal(renders,before+1);assert.equal(frameRuns.size,0);
''')

    def test_timeout_then_late_commit_invalidates_the_next_attempt(self):
        self.run_js(r'''
const uncertain=NAME+": "+tr("frame.uncertain","No confirmation from the device – reading the stored state.");
for(const order of ["after","before"]){
 fresh();dev.version=0;dev.assignment=null;dev.hold.clear();dev.held.length=0;const sent=posts("assign_reference_frame").length,reads=gets("/api/tracking").length;
 dev.hold.add("assign_reference_frame");await assignNow();await submit({reference_frame:"Synthetic-Frame"});
 await advance(119000);assert.equal(frameNotes().length,0);await advance(1000);
 assert.equal(feedbackLog.filter(item=>item.kind==="ok"||item.kind==="critical").length,0,order);
 assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["warn",uncertain]],order);assert.equal(frameNotes()[0].ttl,undefined);
 assert.equal(gets("/api/tracking").length,reads+1,order);assert.equal(frameRuns.size,0,order);assert.equal(feedback.has("frame:p1"),false);
 dev.hold.clear();feedbackLog.length=0;
 if(order==="before")lateCommit("assign_reference_frame");
 await assignNow();
 if(order==="after"){lateCommit("assign_reference_frame");await submit({reference_frame:"Synthetic-Frame"});
  assert.equal(posts("assign_reference_frame").length,sent+2);await advance(10000);assert.equal(posts("assign_reference_frame").length,sent+2);
  assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": The points of this project changed during the check; review the assignment again."]]);}
 else{const dialog=sheetNow();assert.equal(dialog.querySelector("h2").textContent,tr("frame.change","Change assignment"));
  const save=dialog.querySelector("button[type=submit]")||dialog.querySelectorAll("button").find(button=>button.type==="submit");
  assert.equal(save.disabled,true);assert.equal(dialog.querySelector("#frame-same-reason").hidden,false);
  await submit();assert.equal(posts("assign_reference_frame").length,sent+1);await cancel();assert.equal(frameRuns.size,0);}
}
''')

    def test_competing_client_commit_is_reported_not_retried(self):
        self.run_js(r'''
await assignNow();commit({action:"assign_reference_frame",scope_token:scope(),reference_frame:"Other client",reference_frame_epoch:"",expected_count:21});
await submit();await advance(30000);assert.equal(posts("assign_reference_frame").length,1);
assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": The points of this project changed during the check; review the assignment again."]]);
''')

    def test_failure_messages_name_the_project_in_the_chosen_language(self):
        # The dock translates a whole text only: the device message is translated before the name is put in front.
        self.run_js(r'''
RtkI18n.setLanguage("de");const message="The points of this project changed during the check; review the assignment again.";
assert.ok(V2_DE[message]);await assignNow();dev.version+=1;await submit();
assert.deepEqual(frameNotes().map(item=>item.text),[NAME+": "+V2_DE[message]]);
fresh();dev.hold.clear();assignedProject();dev.dropAnswer="revoke_reference_frame";dev.trackingFails=true;revokeReferenceFrame(deviceProject());await settle();await submit();
assert.equal(feedback.get("frame:p1").text,NAME+": "+localText("Failed to fetch"));
''')

    def test_lost_revoke_answer_reads_the_stored_state(self):
        self.run_js(r'''
for(const lost of ["timeout","dropped"]){
 fresh();const shown=assignedProject(),reads=gets("/api/tracking").length,sent=posts("revoke_reference_frame").length;
 for(const path of ["projects/p1","projects/p1/points"])cachePut(resolveRoute(path),{});
 if(lost==="timeout")dev.hold.add("revoke_reference_frame");else dev.dropAnswer="revoke_reference_frame";
 revokeReferenceFrame(shown);await settle();await submit();
 if(lost==="timeout"){assert.equal(posts("revoke_reference_frame").pop().options.timeout,120000);await advance(15000);assert.equal(frameNotes().length,0);await advance(105000);}
 assert.equal(feedbackLog.filter(item=>item.kind==="ok"||item.kind==="critical").length,0,lost);
 assert.deepEqual(frameNotes().map(item=>item.kind),["warn"],lost);assert.equal(gets("/api/tracking").length,reads+1,lost);
 assert.equal(routeCache.has("projects/p1")||routeCache.has("projects/p1/points"),false,lost);assert.equal(frameRuns.size,0,lost);
 dev.hold.clear();dev.dropAnswer=null;if(lost==="timeout")lateCommit("revoke_reference_frame");
 feedbackLog.length=0;dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};dev.version=2;
 revokeReferenceFrame(shown);await settle();await submit();
 assert.equal(posts("revoke_reference_frame").length,sent+2,lost);
 assert.deepEqual(frameNotes().map(item=>[item.kind,item.text]),[["critical",NAME+": The frame assignment of this project changed meanwhile; check it again."]],lost);}
''')

    def test_revoke_body_names_the_assignment_by_token_only(self):
        self.run_js(r'''
const shown=assignedProject();revokeReferenceFrame(shown);await settle();await submit();
assert.deepEqual(posts("revoke_reference_frame").map(entry=>entry.body),[{action:"revoke_reference_frame",project_id:"p1",assignment_token:"assign-1"}]);
assert.equal(feedback.get("action").text,NAME+": "+localText("Frame assignment undone"));assert.equal(dev.assignment,null);
''')

    def test_revoke_runs_in_the_project_lifecycle(self):
        self.run_js(r'''
const shown=assignedProject();revokeReferenceFrame(shown);await settle();assert.equal(sheets(),1);assert.equal(frameRuns.get("p1").kind,"revoke");
const previews=posts("frame_assignment_preview").length;assignReferenceFrame(shown);revokeReferenceFrame(shown);await settle();
assert.equal(posts("frame_assignment_preview").length,previews);assert.equal(sheets(),1);
let rebuilt=0;assert.equal(frameRunDefer("p1",activeController.signal,()=>rebuilt++),true);await cancel();assert.equal(rebuilt,1);assert.equal(frameRuns.size,0);
revokeReferenceFrame(shown);await settle();go("device/display");await settle();
assert.equal(sheetNow(),null);assert.deepEqual(frameNotes().map(item=>item.text),[ended(NAME)]);assert.equal(writes(),0);
fresh();revokeReferenceFrame(shown);await settle();await submit();assert.equal(writes(),1);assert.equal(frameRuns.size,0);
fresh();assignedProject();dev.dropAnswer="revoke_reference_frame";revokeReferenceFrame(deviceProject());await settle();await submit();assert.equal(frameRuns.size,0);
''')

    def test_stored_state_read_updates_the_block_without_another_read(self):
        # Fix round 1, finding 2: one ordering decision for store, frame fields, progress and "missing", at the real block.
        self.run_js(r'''
let missing=0;
const own=project=>{const frame=mount(project||deviceProject());frameMissingHandlerSet(activeController.signal,()=>missing++);return frame;};
const storedGet=()=>requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop();
const older=()=>({projects:[Object.assign(deviceProject(),{frames:{"Recorded-Frame":5,"Synthetic-Frame":21,unknown:4},unknown_frames:true,frame_assignment:{reference_frame:"Synthetic-Frame",reference_frame_epoch:"",assigned_at:846720000,count:21,token:"assign-1"}})]});
const uncertainWrite=async()=>{dev.dropAnswer="assign_reference_frame";await assignNow();await submit({reference_frame:"Synthetic-Frame"});};
// (a) the read reaches the mounted block once, without another read and without a re-render.
let frame=own();await uncertainWrite();
assert.equal(gets("/api/tracking").length,1);assert.equal(renders,0);assert.equal(kindOf(frame.node),"assigned");assert.equal(feedback.has("frame:p1"),false);
assert.equal(store.state.tracking.projects[0].frame_assignment.reference_frame,"Synthetic-Frame");
dev.trackingFails=true;await advance(60000);assert.equal(gets("/api/tracking").length,1);dev.trackingFails=false;
// (b) two overlapping reads, both arrival orders: the stored-state read A starts first, a reload B (rising revision)
// second; whichever arrives, the later-started B decides, and A arriving after B is dropped, with the store.
const pending=since=>requests.slice(since).filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET");
const answer=(entry,body)=>entry.resolve(respond(200,body));
for(const order of ["B-then-A","A-then-B"]){
 fresh();store.set({tracking:null});dev.version=0;dev.assignment=null;frame=own();frame.sync(livePacket(40));dev.trackingHold=true;const since=requests.length;await uncertainWrite();
 frame.sync(livePacket(41));await settle();const [readA,readB]=pending(since);assert.ok(readA&&readB,order);
 const current={projects:[deviceProject()]};current.projects[0].frame_assignment=null;current.projects[0].frames={"Recorded-Frame":5,unknown:25};
 if(order==="B-then-A"){answer(readB,current);await settle();const storeAfterB=store.state.tracking;answer(readA,older());await settle();assert.equal(store.state.tracking,storeAfterB,order+": A arriving later is dropped with the store");}
 else{answer(readA,older());await settle();answer(readB,current);await settle();}
 dev.trackingHold=false;assert.equal(frameRuns.size,0,order);assert.equal(kindOf(frame.node),"unknown",order);assert.equal(actionOf(frame.node,"revoke-frame"),null,order);}
// (c) the earlier read's "missing" arriving after the later read is dropped too; arriving first it is delivered once.
for(const order of ["B-then-A","A-then-B"]){
 fresh();store.set({tracking:null});dev.version=0;dev.assignment=null;frame=own();missing=0;frame.sync(livePacket(50));dev.trackingHold=true;const since=requests.length;await uncertainWrite();
 frame.sync(livePacket(51));await settle();const [readA,readB]=pending(since);
 if(order==="B-then-A"){answer(readB,{projects:[deviceProject()]});await settle();answer(readA,{projects:[]});await settle();assert.equal(missing,0,order);}
 else{answer(readA,{projects:[]});await settle();assert.equal(missing,1,order);answer(readB,{projects:[deviceProject()]});await settle();assert.equal(missing,1,order);}
 dev.trackingHold=false;}
// (d) leaving and coming back during the read: the old read reaches neither the new block nor a newer store state.
fresh();dev.version=0;dev.assignment=null;own();missing=0;dev.trackingHold=true;await uncertainWrite();
go("device/display");go("projects/p1");const next=own(unknownProject()),newer={projects:[]};store.set({tracking:newer});
storedGet().resolve(respond(200,older()));await settle();dev.trackingHold=false;
assert.equal(kindOf(next.node),"unknown");assert.equal(store.state.tracking,newer);assert.equal(frameNotes().filter(item=>item.text===ended(NAME)).length,0);assert.equal(missing,0);assert.equal(frameRuns.size,0);
// (e) the project is gone in the read: this instance's showMissing once, from the same state, no other read, no re-render.
fresh();dev.version=0;dev.assignment=null;own();missing=0;const reads=gets("/api/tracking").length,rendered=renders;dev.onTrackingRead=()=>{dev.missing=true;};
await uncertainWrite();
assert.equal(missing,1);assert.equal(gets("/api/tracking").length,reads+1);assert.equal(renders,rendered);
''')

    def test_failed_stored_state_read_is_reported(self):
        # Fix round 1, finding 5: a revalidation queued while the read runs is discarded with the failed read.
        self.run_js(r'''
const frame=mount(deviceProject());let rebuilt=0;dev.dropAnswer="assign_reference_frame";dev.trackingHold=true;await assignNow();await submit({reference_frame:"Synthetic-Frame"});
frameRunDefer("p1",activeController.signal,()=>{rebuilt++;renderRoute();});
requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop().reject(new TypeError("Failed to fetch"));await settle();
assert.deepEqual(frameNotes().map(item=>item.kind),["warn","critical"]);assert.equal(feedback.get("frame:p1").text,NAME+": Failed to fetch");
assert.equal(feedbackLog.some(item=>item.kind==="ok"),false);assert.equal(renders,0);assert.equal(rebuilt,0);assert.equal(kindOf(frame.node),"unknown");assert.equal(frameRuns.size,0);
''')

    def test_rebuilds_and_repeated_events_during_a_run(self):
        self.run_js(r'''
dev.hold.add("frame_assignment_preview");await assignNow();renderRoute();await settle();assert.deepEqual(frameNotes().map(item=>item.text),[ended(NAME)]);
releaseHeld("frame_assignment_preview");await settle();assert.equal(sheets(),0);dev.hold.clear();
fresh();dev.setupHold=true;await assignNow();assert.equal(frameRuns.get("p1").phase,"defaults");renderRoute();await settle();assert.equal(frameNotes().length,1);dev.setupHold=false;
let rebuilt=0;fresh();dev.setupHold=true;await assignNow();assert.equal(frameRunDefer("p1",activeController.signal,()=>rebuilt++),true);
requests.filter(entry=>entry.path==="/api/field-setup").pop().resolve(respond(200,{values:{}}));dev.setupHold=false;await settle();
assert.equal(sheets(),1);assert.equal(frameRunDefer("p1",activeController.signal,()=>rebuilt++),true);await settle();assert.ok(sheetNow());assert.equal(rebuilt,0);
const run=frameRuns.get("p1");await cancel();frameRunRelease(run);assert.equal(rebuilt,1);
fresh();dev.hold.add("frame_assignment_preview");await assignNow();assert.equal(frameRunDefer("p1",activeController.signal,()=>rebuilt++),true);
frameRunEndProject("p1",localText("Project not found"));releaseHeld("frame_assignment_preview");await settle();
assert.equal(rebuilt,1);assert.deepEqual(frameNotes().map(item=>item.text),[NAME+": Project not found"]);assert.equal(sheetNow(),null);
''')

    def test_defaults_are_read_only_without_a_preview_assignment(self):
        self.run_js(r'''
assignReferenceFrame(assignedProject());await settle();assert.equal(gets("/api/field-setup").length,0);await cancel();
dev.version=0;dev.assignment=null;await assignNow();assert.equal(gets("/api/field-setup").length,1);await cancel();
''')

    def test_double_start_sends_one_preview(self):
        self.run_js(r'''
dev.hold.add("frame_assignment_preview");assignReferenceFrame(deviceProject());assignReferenceFrame(deviceProject());
assignReferenceFrame(Object.assign({},p2,{frames:{unknown:2}}));await settle();
assert.deepEqual(posts("frame_assignment_preview").map(entry=>entry.body.project_id),["p1","p2"]);
''')

    def test_project_gone_during_check_ends_without_sheet(self):
        self.run_js(r'''
dev.hold.add("frame_assignment_preview");await assignNow();frameRunEndProject("p1",localText("Project not found"));
assert.equal(frameRuns.has("p1"),true);releaseHeld("frame_assignment_preview");await settle();
assert.equal(sheets(),0);assert.equal(writes(),0);assert.equal(frameRuns.size,0);assert.equal(frameNotes().length,1);
''')

    def test_frame_write_forgets_all_cache_variants(self):
        self.run_js(r'''
const variants=()=>["projects/p1","projects/p1/points"].filter(path=>routeCache.has(path));
const fill=()=>{for(const path of ["projects/p1","projects/p1/points","projects/p10"])cachePut(resolveRoute(path),{});};
for(const kind of ["assign","revoke"])for(const outcome of ["success","refused","uncertain"]){
 fresh();fill();dev.dropAnswer=null;dev.trackingFails=false;let atRead=null;dev.onTrackingRead=()=>{atRead=variants();};
 const shown=kind==="assign"?(dev.version=0,dev.assignment=null,deviceProject()):assignedProject();
 if(kind==="assign")assignReferenceFrame(shown);else revokeReferenceFrame(shown);await settle();
 if(outcome==="refused")dev.version+=1;if(outcome==="uncertain"){dev.dropAnswer=kind+(kind==="assign"?"_reference_frame":"_reference_frame");dev.trackingFails=true;}
 const before=renders;await submit({});
 assert.deepEqual(variants(),[],kind+outcome);assert.equal(routeCache.has("projects/p10"),true);
 if(outcome==="uncertain"){assert.deepEqual(atRead,[],kind+outcome);assert.equal(renders,before,kind+outcome);}
 assert.equal(frameRuns.size,0,kind+outcome);}
// A revalidation queued while the stored-state read runs is discarded after a successful read too (finding 5).
for(const kind of ["assign","revoke"]){
 fresh();fill();dev.trackingFails=false;dev.onTrackingRead=null;let rebuilt=0;mount(deviceProject());
 const shown=kind==="assign"?(dev.version=0,dev.assignment=null,deviceProject()):assignedProject();
 if(kind==="assign")assignReferenceFrame(shown);else revokeReferenceFrame(shown);await settle();
 dev.dropAnswer=kind+"_reference_frame";dev.trackingHold=true;const before=renders;await submit({});
 frameRunDefer("p1",activeController.signal,()=>{rebuilt++;renderRoute();});
 requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop().resolve(respond(200,{projects:[deviceProject()]}));await settle();dev.trackingHold=false;
 assert.equal(rebuilt,0,kind+" queued revalidation");assert.equal(renders,before,kind);assert.deepEqual(variants(),[],kind);assert.equal(frameRuns.size,0,kind);}
''')


# The wording table of the plan (unit 1), English verbatim; German only as the digest of its 18 values in table order.
FRAME_WORDING_EN = (
    ("frame.unknown_points", "{count} points with the frame “unknown”"),
    ("frame.assigned", "{frame} assigned afterwards to {count} RTK points · {date}"),
    ("frame.date_unknown", "assignment date unknown"),
    ("frame.still_unknown", "{count} points still have the frame “unknown”."),
    ("frame.check_note", "A check reads every point; large projects take a minute or longer."),
    ("frame.mixed_nothing", "Each point keeps its frame; nothing to assign."),
    ("frame.rtk_note", "RTK points: line and object points with RTK FIXED or FLOAT."),
    ("frame.change", "Change assignment"),
    ("frame.change_current", "Currently assigned: {frame} for {count} RTK points."),
    ("frame.change_new", "Includes {count} RTK points recorded since then."),
    ("frame.same", "This is the current assignment. Change frame or epoch to save."),
    ("frame.checking", "Checking {count} points"),
    ("frame.preparing", "Preparing the assignment"),
    ("frame.saving", "Saving the frame for {count} points"),
    ("frame.uncertain", "No confirmation from the device – reading the stored state."),
    ("frame.recording", "Available once no line of this project records."),
    ("frame.recording_loaded", "Last read: a line was recording. Reopen the page to check again."),
    ("frame.ended", "Frame check ended. Check again."),
)
FRAME_WORDING_DE_SHA256 = '9085f5acfb0bccdee229d3536275e06c34f74f38c0a99702941ebd18ccb2218e'

FRAME_BLOCK = r'''
const blockOf=slot=>slot.querySelector("[data-frame-block]"),kindOf=slot=>blockOf(slot)?blockOf(slot).getAttribute("data-frame-block"):"none";
const actionOf=(slot,name)=>slot.querySelector("[data-action="+name+"]");
const reasonOf=(slot,name)=>{const model=actionOf(slot,name).kitModel();return model.disabled?model.reason:null;};
const linesOf=slot=>blockOf(slot)?blockOf(slot).querySelectorAll("p").map(node=>node.textContent):[];
const unknownProject=extra=>Object.assign({id:"p1",name:NAME,frames:{unknown:25},unknown_frames:true,progress:"paused"},extra||{});
const assignment=count=>({reference_frame:"Synthetic-Frame",reference_frame_epoch:"",assigned_at:846720000,count,token:"assign-"+count});
const livePacket=(revision,extra)=>Object.assign({revision,active_project:null,active_line:null},extra||{});
const activeP1=(revision,state,fields)=>livePacket(revision,{active_project:Object.assign({id:"p1",name:NAME,frames:{unknown:25},mixed_frames:false,unknown_frames:true,frame_assignment:null},fields||{}),active_line:state?{state}:null});
const mount=project=>{const frame=frameBlockMount(project,activeController.signal);main.append(frame.node);return frame;};
// A read of this page instance that starts and answers now, with the one project.
const readNow=(frame,found)=>frame.take({projects:[found]},frame.begin());
'''


@unittest.skipUnless(NODE, 'Node unavailable')
class FrameTexts(unittest.TestCase):
    def test_block_texts_are_independent_of_the_dictionary(self):
        dictionaries = json.loads(subprocess.run(
            [NODE, '-e', "console.log(JSON.stringify(require('./i18n.js').dictionaries))"], cwd=ROOT,
            capture_output=True, text=True, check=True).stdout)
        for key, english in FRAME_WORDING_EN:
            self.assertEqual(dictionaries['en'].get(key), english, key)
        german = '\n'.join(dictionaries['de'].get(key, '') for key, _ in FRAME_WORDING_EN)
        self.assertEqual(hashlib.sha256(german.encode('utf-8')).hexdigest(), FRAME_WORDING_DE_SHA256)
        self.assertNotIn('frame.unknown_count', dictionaries['en'])
        out = json.loads(run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + r'''
const out={};
for(const language of ["en","de"]){RtkI18n.setLanguage(language);fresh();main.replaceChildren();
 const own=project=>{fresh();return mount(project).node;},unknown=own(unknownProject()),assigned=own(unknownProject({frames:{"Synthetic-Frame":3397,unknown:4},unknown_frames:true,frame_assignment:assignment(3397)})),mixed=own(unknownProject({frames:{A:2,B:3},mixed_frames:true,unknown_frames:false})),undated=own(unknownProject({frames:{"Synthetic-Frame":2},unknown_frames:false,frame_assignment:Object.assign(assignment(2),{assigned_at:12})}));
 out[language]={unknown:linesOf(unknown),button:actionOf(unknown,"assign-frame").textContent,assigned:linesOf(assigned),actions:["assign-frame","change-frame","revoke-frame"].map(name=>Boolean(actionOf(assigned,name))),mixed:linesOf(mixed),mixedActions:mixed.querySelectorAll("button").length,undated:linesOf(undated),
  preview:frameAssignmentPreviewText({total:21,other_unknown:4,lines:[{id:"l1",name:"Line A",count:20}],points:1,assignment:{reference_frame:"Old",count:21},new_unknown:0}),rtk:tr("frame.rtk_note","")};}
console.log(JSON.stringify(out));
'''))
        en, de = out['en'], out['de']
        self.assertEqual(en['unknown'], ['25 points with the frame “unknown”'])
        self.assertEqual(en['assigned'][:3], ['Synthetic-Frame assigned afterwards to 3,397 RTK points · 2026-10-31',
                                              '4 points still have the frame “unknown”.',
                                              'A check reads every point; large projects take a minute or longer.'])
        self.assertEqual(en['actions'], [False, True, True])
        self.assertEqual(en['mixed'][-1], 'Each point keeps its frame; nothing to assign.')
        self.assertEqual(en['mixedActions'], 0)
        self.assertEqual(en['undated'][0], 'Synthetic-Frame assigned afterwards to 2 RTK points · assignment date unknown')
        for language in (en, de):
            self.assertIsNone(re.search(r'\d', language['button']), language['button'])
            self.assertTrue(language['preview'].endswith(language['rtk']), language['preview'])
            self.assertNotIn('Old', language['preview'])
        # German digit grouping in the rendered line, texts from the dictionary only.
        self.assertIn('3.397', de['assigned'][0])
        self.assertNotIn('3,397', de['assigned'][0])
        self.assertEqual(de['assigned'][0], dictionaries['de']['frame.assigned'].replace('{frame}', 'Synthetic-Frame')
                         .replace('{count}', '3.397').replace('{date}', '31.10.2026'))
        self.assertEqual(de['unknown'], [dictionaries['de']['frame.unknown_points'].replace('{count}', '25')])


@unittest.skipUnless(NODE, 'Node unavailable')
class FrameBlockSync(unittest.TestCase):
    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + body)

    def test_live_packets_only_trigger_a_read(self):
        # Fix round 2 (R-104): nothing of a live packet reaches the shown assignment; a strictly rising revision
        # triggers one throttled read, and the read decides (successor of ledger H24).
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,stale={frames:{"Synthetic-Frame":25},unknown_frames:false,frame_assignment:assignment(25)};
const frame=mount(unknownProject()),slot=frame.node;
frame.sync(activeP1(10,null,stale));await settle();assert.equal(kindOf(slot),"unknown","a live packet never sets the assignment");assert.equal(reads(),0,"the first packet only sets the baseline");
dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};
frame.sync(activeP1(11,null,{frame_assignment:null}));await settle();assert.equal(reads(),1);assert.equal(kindOf(slot),"assigned","the read decides");
const shown=blockOf(slot);frame.sync(activeP1(11,null,{frame_assignment:null}));await advance(20000);assert.equal(reads(),1,"an equal revision reads nothing");
frame.sync(activeP1(12,null,{frame_assignment:null}));await settle();assert.equal(reads(),2);assert.equal(blockOf(slot),shown,"same state, no replace");
frame.sync(livePacket(13,{active_project:{id:"p2",frames:{X:1}}}));await advance(20000);assert.equal(reads(),3,"the revision is the device's, whichever project is active");
// A fresh live state of another project at mount still paints the block.
store.set({live:livePacket(30,{active_project:{id:"p2",frames:{X:1}}})});liveAge=500;fresh();assert.equal(kindOf(mount(unknownProject()).node),"unknown");store.set({live:null});liveAge=null;
// A read answer without the assignment key states none (ledger H25).
fresh();const read=mount(unknownProject({frames:{"Synthetic-Frame":25},frame_assignment:assignment(25)}));readNow(read,{id:"p1",frames:{unknown:25}});assert.equal(kindOf(read.node),"unknown");
''')

    def test_equal_or_lower_revisions_change_nothing_and_read_nothing(self):
        # Fix round 2 (review r2 findings 1 and new P2): 100 -> 99 -> 99 never brings back a stale assignment or its
        # undo action, and descending revisions cause no read at all.
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,stale={frames:{"Synthetic-Frame":25},unknown_frames:false,frame_assignment:assignment(25)};
const frame=mount(unknownProject()),slot=frame.node;
frame.sync(activeP1(100,null,{frame_assignment:null}));frame.sync(activeP1(99,null,stale));await advance(20);frame.sync(activeP1(99,null,stale));await advance(20000);
assert.equal(kindOf(slot),"unknown");assert.equal(actionOf(slot,"revoke-frame"),null);assert.equal(reads(),0);
for(let revision=98;revision>92;revision--){frame.sync(activeP1(revision,null,stale));await advance(10000);}
assert.equal(reads(),0,"six descending revisions in 60 s: no read");assert.equal(kindOf(slot),"unknown");
''')

    def test_a_recording_line_reads_nothing_until_it_ends(self):
        # Fix round 3 (R-105): while this project's line records, rising revisions read nothing; the end of the
        # recording reads once; afterwards a rising revision reads once again (throttled).
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,frame=mount(unknownProject()),slot=frame.node;
frame.sync(activeP1(10,"recording"));for(let revision=11;revision<=14;revision++){await advance(10000);frame.sync(activeP1(revision,"recording"));}await settle();
assert.equal(reads(),0,"four rising revisions while recording: no read");assert.equal(reasonOf(slot,"assign-frame"),tr("frame.recording",""));
dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};
frame.sync(activeP1(14,"paused"));await settle();assert.equal(reads(),1,"the end of the recording reads once, even at an equal revision");assert.equal(kindOf(slot),"assigned");
frame.sync(activeP1(14,"paused"));await advance(20000);assert.equal(reads(),1);
frame.sync(activeP1(15,"paused"));await settle();assert.equal(reads(),2,"outside a recording a rising revision reads once");
frame.sync(activeP1(16,"recording"));await advance(20000);frame.sync(livePacket(17,{active_project:{id:"p2"}}));await settle();assert.equal(reads(),3,"another active project ends the observed recording: one read");
frame.sync(livePacket(18,{active_project:{id:"p2"}}));await settle();assert.equal(reads(),3,"then the throttle holds the next rise");await advance(10000);assert.equal(reads(),4);
''')

    def test_a_reload_queued_before_a_recording_waits_for_its_end(self):
        # Fix round 4 (R-106 (2)): a throttled timer or a pending "again" queued before the recording starts no read
        # while the recording is observed; the one read at its end covers it.
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,record=async(from,seconds)=>{for(let i=0;i<seconds;i++){frame.sync(activeP1(from+i,"recording"));await advance(1000);}};
// (a) a throttled timer: a read, then a rise inside the throttle window, then the recording starts.
let frame=mount(unknownProject());frame.sync(activeP1(10,null));frame.sync(activeP1(11,null));await settle();assert.equal(reads(),1);
await advance(2000);frame.sync(activeP1(12,null));await settle();assert.equal(reads(),1,"queued behind the throttle");
await record(13,20);assert.equal(reads(),1,"(a) the queued reload reads nothing while the line records");
frame.sync(activeP1(33,"paused"));await settle();assert.equal(reads(),2,"(a) exactly one read at the end");await advance(30000);assert.equal(reads(),2,"(a) and no second one for the held reload");
// (b) a pending "again": a rise while a read is in flight, the recording starts, then the read answers.
fresh();frame=mount(unknownProject());const base=reads();dev.trackingHold=true;frame.sync(activeP1(10,null));frame.sync(activeP1(11,null));await settle();assert.equal(reads(),base+1);
frame.sync(activeP1(12,null));await settle();frame.sync(activeP1(13,"recording"));
requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop().resolve(respond(200,{projects:[deviceProject()]}));dev.trackingHold=false;await settle();
await record(14,20);assert.equal(reads(),base+1,"(b) the pending reload reads nothing while the line records");
frame.sync(activeP1(34,"paused"));await advance(FRAME_RELOAD_MS);assert.equal(reads(),base+2,"(b) exactly one read at the end");await advance(30000);assert.equal(reads(),base+2);
// (c) another project becoming active ends the observed recording: the held reload is that one read.
fresh();frame=mount(unknownProject());const start=reads();frame.sync(activeP1(10,null));frame.sync(activeP1(11,null));await settle();await advance(2000);frame.sync(activeP1(12,null));
await record(13,12);assert.equal(reads(),start+1);frame.sync(livePacket(25,{active_project:{id:"p2"}}));await settle();assert.equal(reads(),start+2);await advance(30000);assert.equal(reads(),start+2);
// (d) the held reload survives a read of the page that replaces the aged observation: the next packet that does not
// record starts it, even at an equal revision.
fresh();frame=mount(unknownProject());const held=reads();frame.sync(activeP1(10,null));frame.sync(activeP1(11,null));await settle();await advance(2000);frame.sync(activeP1(12,null));
frame.sync(activeP1(13,"recording"));await advance(LIVE_DELAYED_MS+20000);assert.equal(reads(),held+1,"(d) held while the last observation says recording");
readNow(frame,unknownProject({progress:"recording"}));frame.sync(activeP1(13,"recording"));await advance(1000);assert.equal(reads(),held+1,"(d) still recording");
readNow(frame,unknownProject({progress:"paused"}));await advance(LIVE_DELAYED_MS+1);readNow(frame,unknownProject({progress:"paused"}));
frame.sync(activeP1(13,"paused"));await settle();assert.equal(reads(),held+2,"(d) exactly one read for the held reload");await advance(30000);assert.equal(reads(),held+2);
// (e) a new boot identity while the line records is held like every other reload: one read at the end.
fresh();frame=mount(unknownProject());const boot=reads(),booted=(revision,id,state)=>Object.assign(activeP1(revision,state),{system:{boot_id:id}});
frame.sync(booted(10,"boot-a","recording"));frame.sync(booted(3,"boot-b","recording"));await advance(20000);assert.equal(reads(),boot,"(e) no read while the line records");
frame.sync(booted(4,"boot-b","paused"));await settle();assert.equal(reads(),boot+1,"(e) one read at the end");await advance(30000);assert.equal(reads(),boot+1);
''')

    def test_a_read_confirming_the_recording_keeps_the_queued_reload_held(self):
        # Fix round 5 (review r4): a reload is queued behind a running read, the recording starts, the observation ages
        # and the running read answers "recording". The read confirms the observation, so the evidence stays and the
        # queued reload waits: zero reads during the recording, exactly one at its end.
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,recording=tr("frame.recording_loaded",""),last=()=>requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop();
const frame=mount(unknownProject()),slot=frame.node;dev.trackingHold=true;
frame.sync(activeP1(10,null));frame.sync(activeP1(11,null));await settle();assert.equal(reads(),1,"a read runs");
frame.sync(activeP1(12,null));await settle();assert.equal(reads(),1,"a reload is queued behind it");
frame.sync(activeP1(13,"recording"));await advance(5000);
last().resolve(respond(200,{projects:[unknownProject({progress:"recording"})]}));await settle();
assert.equal(reasonOf(slot,"assign-frame"),recording,"the block reports the recording");
await advance(30000);assert.equal(reads(),1,"no read while the confirmed recording lasts");assert.equal(reasonOf(slot,"assign-frame"),recording);
frame.sync(activeP1(13,"paused"));await settle();assert.equal(reads(),2,"exactly one read at the end");
last().resolve(respond(200,{projects:[unknownProject({progress:"paused"})]}));await settle();await advance(30000);assert.equal(reads(),2);assert.equal(reasonOf(slot,"assign-frame"),null);
// A read that contradicts the aged observation replaces it, as before: the queued reload then runs behind the throttle.
fresh();const other=mount(unknownProject()),base=reads();other.sync(activeP1(10,null));other.sync(activeP1(11,null));await settle();other.sync(activeP1(12,null));
other.sync(activeP1(13,"recording"));await advance(5000);last().resolve(respond(200,{projects:[unknownProject({progress:"paused"})]}));await settle();
assert.equal(reasonOf(other.node,"assign-frame"),null,"aged: the read decides");await advance(FRAME_RELOAD_MS);assert.equal(reads(),base+2);
''')

    def test_a_new_boot_identity_reads_once(self):
        # Fix round 2 (R-104 rule 3): a reset is recognised only by a new boot identity: forget the highest revision
        # seen and read once; the restarted revisions then count from there.
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length,boot=(revision,id)=>livePacket(revision,{system:{boot_id:id}});
const frame=mount(unknownProject()),slot=frame.node;frame.sync(boot(100,"boot-a"));await settle();assert.equal(reads(),0);
dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};
frame.sync(boot(100,"boot-b"));await settle();assert.equal(reads(),1,"a new boot reads once, even at an equal revision");assert.equal(kindOf(slot),"assigned");
frame.sync(boot(100,"boot-b"));await advance(20000);assert.equal(reads(),1);
dev.version=2;dev.assignment=null;frame.sync(boot(3,"boot-c"));await settle();assert.equal(reads(),2,"a reset to a low revision after a reboot reads once");assert.equal(kindOf(slot),"unknown");
frame.sync(boot(2,"boot-c"));await advance(20000);assert.equal(reads(),2,"lower than the new baseline: nothing");
frame.sync(boot(4,"boot-c"));await settle();assert.equal(reads(),3,"rising from the new baseline reads");
''')

    def test_inactive_project_reloads_on_revision_rise_throttled(self):
        self.run_js(r'''
const reads=()=>gets("/api/tracking").length;dev.rtk=21;dev.other=4;
const frame=mount(unknownProject()),slot=frame.node;
frame.sync(livePacket(10));await settle();assert.equal(reads(),0);
dev.version=1;dev.assignment={reference_frame:"Synthetic-Frame",reference_frame_epoch:"",count:21};
frame.sync(livePacket(11));await settle();assert.equal(reads(),1);assert.equal(kindOf(slot),"assigned");
frame.sync(livePacket(11));await settle();assert.equal(reads(),1);
await advance(2000);dev.assignment=null;frame.sync(livePacket(12));await settle();assert.equal(reads(),1);
await advance(8000);assert.equal(reads(),2);assert.equal(kindOf(slot),"unknown");
await advance(20000);dev.trackingHold=true;frame.sync(livePacket(13));await settle();frame.sync(livePacket(14));frame.sync(livePacket(15));await settle();assert.equal(reads(),3);
dev.trackingHold=false;requests.filter(entry=>entry.path==="/api/tracking"&&entry.method==="GET").pop().resolve(respond(200,{projects:[deviceProject()]}));await settle();assert.equal(reads(),3);
await advance(10000);assert.equal(reads(),4);
await advance(10000);frame.sync(activeP1(16,null));await settle();assert.equal(reads(),5,"the shown project's own packet is a trigger too (R-104)");
// The project is gone in the answer: a running check ends with a note.
await advance(20000);const run=frameRunStart(unknownProject());run.settling=true;dev.missing=true;frame.sync(livePacket(17));await settle();
assert.equal(reads(),6);assert.equal(run.ended,true);assert.deepEqual(frameNotes().map(item=>item.text),[NAME+": Project not found"]);dev.missing=false;run.settling=false;frameRunRelease(run);
frame.sync(livePacket(18));await settle();activeController.abort();await advance(60000);frame.sync(livePacket(19));await settle();assert.equal(liveTimers(),0);
''')

    def test_block_is_kept_across_loading_full_and_fallback_views(self):
        # Fix round 1, finding 4: the views of one page instance share one block; a later mount from the original
        # snapshot neither replaces a reconciled state nor drops the recording observation.
        self.run_js(r'''
const first=frameBlockMount(unknownProject({progress:"paused"}),activeController.signal);
readNow(first,unknownProject({frames:{"Synthetic-Frame":25},unknown_frames:false,frame_assignment:assignment(25),progress:"paused"}));
first.sync(activeP1(10,"recording",{frames:{"Synthetic-Frame":25},unknown_frames:false,frame_assignment:assignment(25)}));
const again=frameBlockMount(unknownProject({progress:"paused"}),activeController.signal);
assert.equal(again.node,first.node);assert.equal(kindOf(again.node),"assigned");assert.equal(reasonOf(again.node,"change-frame"),tr("frame.recording",""));
fresh();const other=frameBlockMount(unknownProject(),activeController.signal);assert.notEqual(other.node,first.node);assert.equal(kindOf(other.node),"unknown");
''')
        detail = (ROOT/'src/70-project-detail.js').read_text()
        # The metadata answer after a map failure goes to the instance's block before the fallback view mounts it.
        between = detail[detail.index('renderProjectWithoutMap(project,tracking,signal,error,metadataStamp);'):
                         detail.index('renderProjectWithoutMap(found,fresh,signal,error);')]
        self.assertTrue('frame.take(result.tracking,order);const fresh=frame.tracking,' in between)

    def test_progress_survives_slot_replacement(self):
        self.run_js(r'''
const frame=mount(unknownProject()),slot=frame.node;assert.equal(kindOf(slot),"unknown");
const run=frameRunStart(unknownProject());assert.equal(kindOf(slot),"busy");assert.equal(slot.querySelectorAll("button").length,0);
await advance(3000);const before=slot.querySelector("[data-frame-elapsed=p1]").textContent;assert.ok(before.includes("3"),before);
readNow(frame,unknownProject({frames:{unknown:30}}));assert.equal(kindOf(slot),"busy");
const elapsed=slot.querySelector("[data-frame-elapsed=p1]");assert.ok(elapsed);assert.equal(elapsed.textContent,before);
await advance(2000);assert.ok(elapsed.textContent.includes("5"),elapsed.textContent);assert.equal(slot.querySelectorAll("button").length,0);
assert.ok(linesOf(slot).includes(tr("frame.check_note","")));
frameRunRelease(run);assert.equal(kindOf(slot),"unknown");
''')

    def test_recording_lock_without_live_names_the_page_load_state(self):
        self.run_js(r'''
const loaded=tr("frame.recording_loaded",""),recording=tr("frame.recording","");
const frame=mount(unknownProject({progress:"recording"})),slot=frame.node;
assert.equal(reasonOf(slot,"assign-frame"),loaded);await advance(FRAME_RELOAD_MS+30000);assert.equal(gets("/api/tracking").length,0);
assert.equal(reasonOf(slot,"assign-frame"),loaded);
readNow(frame,unknownProject({progress:"paused"}));assert.equal(reasonOf(slot,"assign-frame"),null);
fresh();const again=mount(unknownProject({progress:"recording"})).node;assert.equal(reasonOf(again,"assign-frame"),loaded);
fresh();const fed=frameBlockMount(unknownProject({progress:"recording"}),activeController.signal);fed.sync(activeP1(10,"paused"));assert.equal(reasonOf(fed.node,"assign-frame"),null);
fed.sync(activeP1(11,"recording"));assert.equal(reasonOf(fed.node,"assign-frame"),recording);
fresh();const assigned=frameBlockMount(unknownProject({frames:{"Synthetic-Frame":25},frame_assignment:assignment(25),progress:"recording"}),activeController.signal).node;
assert.equal(reasonOf(assigned,"change-frame"),loaded);assert.equal(reasonOf(assigned,"revoke-frame"),null);
assert.equal(gets("/api/tracking").length,0,"a rise into a recording reads nothing (R-105); the lock itself never reads");
''')

    def test_recording_freshness_follows_delivery_and_local_expiry(self):
        self.run_js(r'''
const loaded=tr("frame.recording_loaded",""),recording=tr("frame.recording",""),reads=()=>gets("/api/tracking").length;
// (a) a fresh live state of the same project already in the store frees the lock at mount, without a request.
store.set({live:activeP1(10,"paused")});liveAge=500;let frame=mount(unknownProject({progress:"recording"}));
assert.equal(reasonOf(frame.node,"assign-frame"),null);assert.equal(reads(),0);
// (b) a fresh "recording" locks; without another packet the local timer re-evaluates it as "loaded"; lost stays "loaded".
store.set({live:null});liveAge=null;fresh();frame=mount(unknownProject());refreshFrameNotice(activeP1(11,"recording"));
assert.equal(reasonOf(frame.node,"assign-frame"),recording);await advance(LIVE_DELAYED_MS+1);
assert.equal(reasonOf(frame.node,"assign-frame"),loaded);await advance(20000);assert.equal(reasonOf(frame.node,"assign-frame"),loaded);assert.equal(reads(),0);
// (c) a fresh observation decides over a read's progress; a read replaces it only once it has aged; lower packets change nothing.
fresh();frame=mount(unknownProject({progress:"recording"}));frame.sync(activeP1(20,"paused"));assert.equal(reasonOf(frame.node,"assign-frame"),null);
readNow(frame,unknownProject({progress:"recording"}));assert.equal(reasonOf(frame.node,"assign-frame"),null,"fresh observation");
frame.sync(activeP1(19,"recording"));assert.equal(reasonOf(frame.node,"assign-frame"),null,"a lower revision changes nothing");
await advance(LIVE_DELAYED_MS+1);readNow(frame,unknownProject({progress:"recording"}));assert.equal(reasonOf(frame.node,"assign-frame"),loaded,"aged: the read decides");
assert.equal(reads(),0);let triggered=0;
// (d)/(e) loading and fallback pages: only the mount, the mutation delivery (refreshFrameNotice) and the local timer.
for(const [cache,first,afterExpiry] of [["paused","recording",loaded],["recording","paused",null]]){
 fresh();store.set({live:activeP1(30,first)});liveAge=500;frame=mount(unknownProject({progress:cache}));
 assert.equal(reasonOf(frame.node,"assign-frame"),first==="recording"?recording:null,cache);
 const pending=liveTimers();assert.ok(pending>0,"expiry timer planned for "+first);
 await advance(LIVE_DELAYED_MS+1);assert.equal(reasonOf(frame.node,"assign-frame"),afterExpiry,cache+" after expiry");
 refreshFrameNotice(activeP1(31,first==="recording"?"paused":"recording"));if(first==="recording")triggered++;assert.equal(reasonOf(frame.node,"assign-frame"),first==="recording"?null:recording,cache+" delivered");
 await advance(LIVE_DELAYED_MS+1);assert.equal(reasonOf(frame.node,"assign-frame"),first==="recording"?null:loaded,cache+" expired again");}
await advance(20000);store.set({live:null});liveAge=null;assert.equal(reads(),triggered,"only the end of a recording read here, never the recording expiry");
''')


# The real project page (mountProjects, mountProjectDetail, the view without a map) on stubs for the map and the header.
FRAME_PAGE = r"""
const connections=[],setConnection=(text,kind)=>{connections.push([text,kind]);},notice=(message,kind)=>h("p",{class:"notice "+kind,textRaw:message});
// The shell as the page sees it: a header or an action bar is taken only from the signal that owns the route (35:93-94);
// every route begin clears both (35:88).
const viewTitle=h("h1",{id:"view-title"}),chrome={get title(){return viewTitle.textContent;},set title(value){viewTitle.textContent=value;},action:null,back:null,bar:[],layout:null,headers:0,bars:0},headerExtra=new El("div"),actionBar=new El("div");documentRoot.append(viewTitle,headerExtra,actionBar);
const $=id=>document.getElementById(id);
const chromeBegin=()=>{Object.assign(chrome,{title:"Project",action:null,back:null,bar:[],layout:null});headerExtra.replaceChildren();actionBar.replaceChildren();};
const shell={setHeader(options){if(options.signal&&options.signal!==activeController.signal||activeController.signal.aborted)return false;chrome.headers++;Object.assign(chrome,{title:options.title,action:options.action||null,back:options.back||null,context:options.context});replace(headerExtra,...(options.action?[options.action]:[]));return true;},
 setActionBar(nodes,layout,signal){if(signal&&signal!==activeController.signal||signal&&signal.aborted)return null;chrome.bars++;chrome.bar=nodes==null?[]:[nodes].flat();chrome.layout=layout;replace(actionBar,...chrome.bar);return chrome;}};
const routeParent=()=>({href:"/#projects",title:"Projects"}),routeTitle=()=>"Project";
const projectMapState=new Map(),POINT_SHAPES={},STAKEOUT_STATUSES=[],projectMetadata=()=>"",acceptLive=()=>{},fixIsUsable=()=>false,mapRefreshKind=()=>page.refresh||"none",measurementRequestActive=false;
const createProjectTargetLayer=()=>({state:{enabled:false},options:()=>({}),start(){},dispose(){},checkBoot(){}}),projectTargetControls=()=>Object.assign(h("div"),{update(){}});
const createMapImagery=()=>({credit:h("p"),attach(){},start(){},dispose(){},checkBoot(){}}),mapImageryControls=()=>Object.assign(h("div"),{update(){}}),mapSvg=()=>h("div");
El.prototype.after=function(node){const list=this.parentNode.childNodes;list.splice(list.indexOf(this)+1,0,this.parentNode.adopt(node));};
// The device holds every live poll and every tracking read; the map answers, fails or waits.
const page={map:"ok"},frameDevice=device;dev.trackingHold=true;
device=entry=>entry.path==="/api/ui/live"?undefined:entry.path.includes("since_revision=")?respond(200,page.refresh==="delta"?{delta:true,revision:2,changes:[]}:{lines:[],points:[],revision:2}):entry.path.startsWith("/api/tracking/map")?(page.map==="ok"?respond(200,{lines:[],points:[]}):page.map==="hold"?undefined:Object.assign(new Error("Synthetic map failure"),{status:503})):frameDevice(entry);
const mapReads=()=>requests.filter(entry=>entry.path.startsWith("/api/tracking/map"));
const refusal=()=>respond(409,{error:"recording_active",message:"Synthetic refusal"});
const pageDevice=device;device=entry=>entry.body&&entry.body.action==="select_project"?(page.selectHold?undefined:respond(200,{ok:true})):entry.body&&entry.body.action==="archive_project"?(page.archiveHold?undefined:refusal()):pageDevice(entry);
const reads=()=>gets("/api/tracking"),answer=(entry,body)=>entry.resolve(respond(200,body));
const assigned=()=>({projects:[unknownProject({line_count:1,point_count:2,frames:{"Synthetic-Frame":25},unknown_frames:false,frame_assignment:assignment(25)})]}),unassigned=()=>({projects:[unknownProject({line_count:1,point_count:2})]}),gone=()=>({projects:[]});
const open=async()=>{chromeBegin();const mounted=mountProjects(currentRoute(),activeController.signal);await settle();return mounted;};
const start=()=>{fresh();main.replaceChildren();routeCache.clear();store.set({live:null,tracking:null});page.map="ok";};
// A page from the route cache: its revalidation is read A.
const cachedPage=async()=>{start();cachePut(currentRoute(),{tracking:unassigned(),map:{lines:[],points:[]},bootId:null});await open();return reads().at(-1);};
// A page from the library's metadata whose map read fails: the metadata read is read A, answered into the view without a map.
const fallbackPage=async()=>{start();page.map="fail";cachePut({view:"projects",path:"projects"},unassigned());await open();assert.ok(main.querySelector("[data-project-fallback]"));return reads().at(-1);};
// A later-started read B of the same page instance: the block's reload after a rising revision.
const laterRead=async()=>{refreshFrameNotice(livePacket(100));refreshFrameNotice(livePacket(101));await settle();return reads().at(-1);};
const stampState=()=>{const stamp=main.querySelector(".stale-stamp");return stamp?stamp.getAttribute("data-stamp"):null;};
const missingShown=()=>Boolean(main.querySelector(".empty-state"));
const shown=()=>[kindOf(main),Boolean(actionOf(main,"revoke-frame"))];
"""


# The one owner of the project choice and the one send of select_project (plan #116 E3a, R-181).
CHOICE_OWNER = ('let projectChoiceRun=', 'function projectChoice(', 'async function selectProject(')


def frame_page_sources():
    parts = [declaration('17-route-cache.js', prefix) for prefix in ('function staleStampText(', 'function staleStamp(',
                                                                      'function setStampState(')]
    parts += [declaration('70-project-detail.js', prefix) for prefix in (
        'function projectViewSignature(', 'let validatedProjectView=', 'function takeValidatedProjectView(',
        'let projectFocusFresh=', 'function projectTabFor(', 'function projectStakeoutPanel(',
        'async function mountProjectDetail(', 'function projectActiveName(', 'function projectHeader(',
        'function projectExportAction(', 'let projectChromeOwner=', 'function projectChrome(', 'function projectMapStatus(',
        'function renderProjectWithoutMap(', 'async function activateProject(')]
    parts += [declaration('35-components.js', prefix) for prefix in ('const LOADING_TEXT_DELAY_MS=',
                                                                      'function loadingElapsedSeconds(')]
    parts.append(declaration('60-projects.js', 'function pageLife('))
    parts.append(declaration('70-project-detail.js', 'function returnToProjects('))
    parts.append(declaration('65-map.js', 'function mergeMapDelta('))
    parts.append(declaration('70-project-detail.js', 'async function archiveProject(').replace(
        'async function archiveProject(', 'async function realArchiveProject(', 1))
    # #113 A1: the stakeout panel no longer builds a bridge link (no stakeoutPath on the project page).
    parts += [declaration('60-projects.js', prefix) for prefix in ('function cachedProjectMetadata(',
                                                                   'async function mountProjects(')]
    # Plan #116 E3a: the page's activation sends through the one owner of the project choice.
    parts += [declaration('60-projects.js', prefix) for prefix in CHOICE_OWNER]
    return '\n'.join(parts)


@unittest.skipUnless(NODE, 'Node unavailable')
class FramePageReadOrder(unittest.TestCase):
    """Fix round 4 (R-106): every answer that can change the page or the block passes the one read order, whole."""

    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                                 + body)

    def test_an_overtaken_revalidation_brings_nothing_of_its_own(self):
        # The reviewer's probe: the page's revalidation A starts first, a block read B second, B arrives first. A is
        # dropped whole: no assignment and no Undo from it, no "missing", nothing of it in the store or the cache. The
        # page then follows the newest read taken, B: confirmed as it is, rebuilt from B, or "missing" with B.
        self.run_js(r"""
for(const [label,old] of [["a stale assignment",assigned],["an obsolete missing",gone]]){
 const readA=await cachedPage(),readB=await laterRead();assert.notEqual(readA,readB,label);
 const newest=unassigned();answer(readB,newest);await settle();assert.deepEqual(shown(),["unknown",false],label);
 const before=renders,entry=routeCache.get("projects/p1"),readsBefore=reads().length;
 answer(readA,old());await settle();
 if(renders>before)await open();
 assert.equal(missingShown(),false,label+": the page stays");assert.deepEqual(shown(),["unknown",false],label+": neither the assignment nor its Undo comes back");
 assert.equal(renders,before,label+": no rebuild, B is what the page shows");assert.deepEqual(store.state.tracking,newest,label+": the store has B");
 assert.equal(routeCache.get("projects/p1"),entry,label+": no cache entry");assert.equal(reads().length,readsBefore,label+": no further read");
 await advance(0);answer(gets("/api/ui/live").at(-1),{revision:101});await settle();assert.equal(stampState(),"fresh",label+": confirmed by the newest read, after the map round");
 activeController.abort();}
// B differs from the cached page: one rebuild, from B.
let readA=await cachedPage(),readB=await laterRead();const renamed=unassigned();renamed.projects[0].name="Synthetic renamed";
answer(readB,renamed);await settle();const before=renders;answer(readA,assigned());await settle();
assert.equal(renders,before+1);assert.deepEqual(store.state.tracking,renamed);const readsBefore=reads().length;await open();
assert.deepEqual(shown(),["unknown",false]);assert.equal(chrome.title,"Synthetic renamed");assert.equal(reads().length,readsBefore);activeController.abort();
// B says the project is gone, A still has it: "missing" with B.
readA=await cachedPage();readB=await laterRead();answer(readB,gone());await settle();assert.equal(missingShown(),false,"the reload alone does not replace the page");
answer(readA,assigned());await settle();assert.equal(missingShown(),true,"the page's answer is not newer than the read that found the project gone");activeController.abort();
""")

    def test_a_revalidation_arriving_first_is_taken_whole(self):
        # The other arrival order: A arrives first and is the newest read taken: its store, its rebuild with the
        # assignment and its Undo, or its "missing", once.
        self.run_js(r"""
let readA=await cachedPage(),readB=await laterRead();const before=renders,stale=assigned();
answer(readA,stale);await settle();assert.equal(renders,before+1,"one rebuild");assert.deepEqual(store.state.tracking,stale);
const readsBefore=reads().length;await open();assert.deepEqual(shown(),["assigned",true]);assert.equal(reads().length,readsBefore,"the confirmed view does not read again");
answer(readB,unassigned());await settle();assert.deepEqual(shown(),["assigned",true],"B belonged to the replaced view");activeController.abort();
readA=await cachedPage();readB=await laterRead();const rendered=renders;answer(readA,gone());await settle();
assert.equal(missingShown(),true);assert.equal(renders,rendered);answer(readB,unassigned());await settle();assert.equal(missingShown(),true);activeController.abort();
""")

    def test_a_deferred_rebuild_shows_the_newest_read(self):
        # The router-cache case (b2): A arrives first while a map round runs, so its rebuild waits; B arrives in
        # between. The rebuild must not bring A back over B: the confirmed view shows the newest read taken.
        self.run_js(r"""
const readA=await cachedPage();await advance(0);const poll=gets("/api/ui/live").at(-1);assert.ok(poll,"the map round waits for the live state");
const readB=await laterRead(),before=renders;
answer(readA,assigned());await settle();assert.equal(renders,before,"the rebuild waits for the map round");
answer(readB,unassigned());await settle();assert.deepEqual(shown(),["unknown",false]);
answer(poll,{revision:101});await settle();assert.equal(renders,before+1,"one rebuild after the map round");
const readsBefore=reads().length;await open();
assert.deepEqual(shown(),["unknown",false],"the rebuild shows B, not A's assignment with its Undo");
assert.equal(reads().length,readsBefore,"confirmed: no further read");assert.equal(stampState(),"fresh");
// B says the project is gone: the rebuilt page says so.
const firstA=await cachedPage();await advance(0);const round=gets("/api/ui/live").at(-1),lastB=await laterRead();
answer(firstA,assigned());await settle();answer(lastB,gone());await settle();answer(round,{revision:101});await settle();await open();
assert.equal(missingShown(),true,"the newest read is the one shown");
""")

    def test_a_discarded_refresh_marks_its_stamp_as_failed(self):
        # Fix round 5 (review r4): the revalidation found new data while a frame run was open, so its rebuild waits for
        # the run. The confirmation follows, the write answer is lost, and the stored-state read discards that
        # rebuild (no rebuild, fix round 1 finding 5). The cached header then must not stay on "updating": its stamp
        # says "failed" and offers the retry, whether the stored-state read succeeds or fails.
        self.run_js(r"""
for(const outcome of ["read","failure"]){
 const readA=await cachedPage();dev.version=0;dev.assignment=null;dev.dropAnswer=null;
 actionOf(main,"assign-frame").click();await settle();assert.ok(sheetNow(),outcome+": the check reached the sheet");
 const renamed=unassigned();renamed.projects[0].name="Synthetic renamed";const before=renders;
 answer(readA,renamed);await settle();assert.equal(renders,before,outcome+": the rebuild waits for the run");assert.equal(stampState(),"refreshing",outcome);
 dev.dropAnswer="assign_reference_frame";await submit({reference_frame:"Synthetic-Frame"});const stored=reads().at(-1);assert.notEqual(stored,readA,outcome);
 if(outcome==="read")answer(stored,assigned());else stored.reject(new TypeError("Failed to fetch"));await settle();
 assert.equal(frameRuns.size,0,outcome);assert.equal(renders,before,outcome+": no rebuild");
 assert.deepEqual(shown(),outcome==="read"?["assigned",true]:["unknown",false],outcome);
 assert.equal(stampState(),"failed",outcome+": the discarded refresh is not left as updating");
 const retry=main.querySelector(".stale-stamp").querySelector("button");assert.equal(retry.hidden,false,outcome+": the retry is shown");
 await advance(0);answer(gets("/api/ui/live").at(-1),{revision:10});await settle();assert.equal(stampState(),"failed",outcome+": a map round does not confirm it");
 retry.click();await settle();assert.equal(renders,before+1,outcome+": the retry rebuilds");feedback.clear();feedbackLog.length=0;}
// The same when a reload finds the project gone while the check is open: the run ends with its note, its deferred
// rebuild is discarded, the page stays as it was (documented limit) and its stamp says "failed".
const readA=await cachedPage();dev.version=0;dev.assignment=null;dev.dropAnswer=null;
actionOf(main,"assign-frame").click();await settle();assert.ok(sheetNow());
const renamed=unassigned();renamed.projects[0].name="Synthetic renamed";const before=renders;answer(readA,renamed);await settle();assert.equal(stampState(),"refreshing");
const readB=await laterRead();answer(readB,gone());await settle();
assert.equal(sheetNow(),null);assert.deepEqual(frameNotes().map(item=>item.text),[NAME+": Project not found"]);assert.equal(frameRuns.size,0);
assert.equal(renders,before,"no rebuild");assert.equal(missingShown(),false);assert.equal(stampState(),"failed","the discarded refresh is not left as updating");
""")

    def test_an_accepted_stored_read_that_matches_the_page_confirms_its_stamp(self):
        # Review r5 of unit 1, P3 note 2: the revalidation A differs from the page while a frame run is open, so its
        # rebuild waits; after the confirmation the write answer is lost and the stored-state read B is accepted. B is
        # the newest answer and equals what the page shows, so the page is current: its stamp must not say "update
        # failed". Both orders of the map round and the stored-state read; no rebuild in either.
        self.run_js(r"""
for(const order of ["map round first","stored read first"]){
 const readA=await cachedPage();dev.version=0;dev.assignment=null;dev.dropAnswer=null;feedback.clear();feedbackLog.length=0;
 actionOf(main,"assign-frame").click();await settle();assert.ok(sheetNow(),order+": the check reached the sheet");
 const before=renders;answer(readA,assigned());await settle();assert.equal(renders,before,order+": the rebuild waits for the run");assert.equal(stampState(),"refreshing",order);
 const mapRound=async()=>{await advance(0);answer(gets("/api/ui/live").at(-1),{revision:10});await settle();};
 if(order==="map round first"){await mapRound();assert.equal(stampState(),"refreshing",order+": the tracking answer is not confirmed yet");}
 dev.dropAnswer="assign_reference_frame";await submit({reference_frame:"Synthetic-Frame"});const stored=reads().at(-1);assert.notEqual(stored,readA,order);
 answer(stored,unassigned());await settle();
 assert.equal(frameRuns.size,0,order);assert.equal(renders,before,order+": no rebuild");assert.deepEqual(shown(),["unknown",false],order+": the block shows the stored state");
 if(order==="stored read first"){assert.equal(stampState(),"refreshing",order+": waits for the map round, not failed");await mapRound();}
 assert.equal(stampState(),"fresh",order+": the page is current");assert.equal(main.querySelector(".stale-stamp").querySelector("button").hidden,true,order+": no retry offered");
 assert.deepEqual(store.state.tracking,unassigned(),order);activeController.abort();await settle();}
// A map round that fails after such a read still says so.
const readA=await cachedPage();dev.version=0;dev.assignment=null;dev.dropAnswer=null;actionOf(main,"assign-frame").click();await settle();answer(readA,assigned());await settle();
dev.dropAnswer="assign_reference_frame";await submit({reference_frame:"Synthetic-Frame"});answer(reads().at(-1),unassigned());await settle();assert.equal(stampState(),"refreshing");
await advance(0);gets("/api/ui/live").at(-1).reject(new TypeError("Failed to fetch"));await settle();assert.equal(stampState(),"failed");
""")

    def test_a_dropped_redraw_of_a_page_that_ended_changes_neither_stamp_nor_connection(self):
        # Review of unit 2, finding 3: the revalidation A waits for the frame run, the map round is done, the stored
        # read is held. A later block read that equals the page is taken, then the page is left and the stored read
        # settles: the discarded redraw must not confirm anything on the next route.
        self.run_js(r"""
for(const outcome of ["answered","failed"]){
 const readA=await cachedPage();connections.length=0;dev.version=0;dev.assignment=null;dev.dropAnswer=null;feedback.clear();feedbackLog.length=0;
 actionOf(main,"assign-frame").click();await settle();assert.ok(sheetNow(),outcome);answer(readA,assigned());await settle();
 await advance(0);answer(gets("/api/ui/live").at(-1),{revision:10});await settle();assert.equal(stampState(),"refreshing",outcome);
 dev.dropAnswer="assign_reference_frame";await submit({reference_frame:"Synthetic-Frame"});const stored=reads().at(-1);assert.notEqual(stored,readA,outcome);
 const later=await laterRead();assert.notEqual(later,stored,outcome+": a block read started after the stored read");answer(later,unassigned());await settle();
 const stamp=main.querySelector(".stale-stamp"),before=connections.length;navigate("device/display");main.replaceChildren(h("div",{class:"other-page"}));
 if(outcome==="answered")answer(stored,unassigned());else stored.reject(new TypeError("Failed to fetch"));await settle();
 assert.deepEqual(connections.slice(before),[],outcome+": no connection state from the page that ended");
 assert.equal(stamp.getAttribute("data-stamp"),"refreshing",outcome+": its stamp is left as it was");assert.equal(frameRuns.size,0,outcome);}
""")

    def test_the_metadata_answer_after_a_map_failure_passes_the_read_order(self):
        # The fallback callback (70:32): the metadata read A against a later-started block read B, both orders.
        self.run_js(r"""
for(const [label,old] of [["a stale assignment",assigned],["an obsolete missing",gone]]){
 const readA=await fallbackPage(),readB=await laterRead();assert.notEqual(readA,readB,label);
 const newest=unassigned();answer(readB,newest);await settle();
 answer(readA,old());await settle();
 assert.equal(missingShown(),false,label+": the page stays");assert.deepEqual(shown(),["unknown",false],label);
 assert.deepEqual(store.state.tracking,newest,label+": the store has B");assert.ok(main.querySelector("[data-project-fallback]"),label);
 activeController.abort();}
// A arriving first is taken whole, then B decides the block.
let readA=await fallbackPage(),readB=await laterRead();const stale=assigned();
answer(readA,stale);await settle();assert.deepEqual(shown(),["assigned",true]);assert.deepEqual(store.state.tracking,stale);assert.equal(stampState(),null);
assert.ok(main.querySelector("[data-project-fallback]"));answer(readB,unassigned());await settle();assert.deepEqual(shown(),["unknown",false]);activeController.abort();
readA=await fallbackPage();readB=await laterRead();answer(readA,gone());await settle();assert.equal(missingShown(),true);activeController.abort();
// B found the project gone before A answers with it: "missing" with B.
readA=await fallbackPage();readB=await laterRead();answer(readB,gone());await settle();answer(readA,assigned());await settle();assert.equal(missingShown(),true);
""")


PROJECT_PAGE = r"""
const tabOf=id=>main.querySelector('[data-project-tab="'+id+'"]'),selectedTab=()=>main.querySelectorAll("[data-project-tab]").filter(tab=>tab.getAttribute("aria-selected")==="true").map(tab=>tab.dataset.projectTab);
const panelOf=id=>main.querySelector("#project-"+id),shownPanels=()=>["lines","points","stakeout"].filter(id=>!panelOf(id).hidden);
// A page from the route cache at the current hash, its revalidation answered as unchanged.
const cachedAt=async()=>{main.replaceChildren();page.map="ok";cachePut(currentRoute(),{tracking:unassigned(),map:{lines:[],points:[]},bootId:null});await open();const read=reads().at(-1);return read;};
"""

PROJECT_CHROME = r"""
// p1 is not the active project (p2 is): the page offers its activation.
const inactive=()=>{const tracking=unassigned();tracking.active_project_id="p2";tracking.projects.push({id:"p2",name:"Synthetic other",line_count:0,point_count:0});return tracking;};
const exportButton=()=>chrome.action,mainPrimaries=()=>main.querySelectorAll(".primary").map(node=>node.textContent);
const cachedInactive=async()=>{start();cachePut(currentRoute(),{tracking:inactive(),map:{lines:[],points:[]},bootId:null});await open();return reads().at(-1);};
"""

PROJECT_LOADING = r"""
const statusNode=()=>main.querySelector("[data-project-map-status]"),statusKind=()=>statusNode()?statusNode().getAttribute("data-project-map-status"):null;
const mapAnswer=()=>respond(200,{lines:[],points:[]});
// The page while its map read waits: opened without metadata (direct) or from the library's metadata (its read is held).
const loadingPage=async tracking=>{start();connections.length=0;page.map="hold";store.set({tracking});chromeBegin();const mounted=mountProjectDetail(tracking,activeController.signal).then(()=>"resolved",error=>error);await settle();return{mounted,held:mapReads().at(-1)};};
const metadataLoading=async()=>{start();connections.length=0;page.map="hold";cachePut({view:"projects",path:"projects"},inactive());const mounted=open();await settle();return{mounted,read:reads().at(-1),held:mapReads().at(-1)};};
const resetDevice=()=>{dev.version=0;dev.assignment=null;dev.hold.clear();dev.held.length=0;requests.length=0;feedbackLog.length=0;feedback.clear();};
"""


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectPageLoading(unittest.TestCase):
    """Unit 2 (#92): the map loads behind a state form; cancelling unloads the map only and the page stays."""

    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                                 + PROJECT_PAGE + PROJECT_CHROME + PROJECT_LOADING + body)

    def test_map_status_has_the_state_form_parts(self):
        sources = '\n'.join([declaration('35-components.js', 'const LOADING_TEXT_DELAY_MS='),
                             declaration('35-components.js', 'function loadingElapsedSeconds('),
                             declaration('70-project-detail.js', 'function projectMapStatus(')])
        run_frame_harness(self, r"""
const project={id:"p1",name:"Large project",feature_count:2500},failure=Object.assign(new Error("Synthetic map failure"),{status:503});
const part=(node,name)=>node.querySelectorAll('[data-part="'+name+'"]'),texts=()=>RtkI18n.dictionaries[RtkI18n.getLanguage()];
let cancelled=0;
for(const language of ["en","de"]){RtkI18n.setLanguage(language);const count=language==="de"?"2.500":"2,500";
 for(const [kind,detail] of [["loading",()=>{cancelled++;}],["failed",failure],["cancelled",null]]){
  activeController=new AbortController();const node=projectMapStatus(kind,project,detail,activeController.signal),label=language+" "+kind;main.replaceChildren(node);
  assert.equal(node.getAttribute("data-project-map-status"),kind,label);assert.ok(node.hasAttribute("data-state-form"),label);
  assert.equal(part(node,"state").length,1,label);assert.equal(part(node,"state")[0].localName,"b",label);assert.equal(part(node,"cause").length,1,label);assert.equal(part(node,"cause")[0].localName,"p",label);
  const actions=node.querySelectorAll("button");assert.equal(actions.length,1,label+": one action");assert.ok(actions[0].classList.contains("secondary"),label+": never a second primary action");assert.equal(node.querySelectorAll("a").length,0,label);
  const state=part(node,"state")[0].textContent,cause=part(node,"cause")[0];
  if(kind==="loading"){
   assert.equal(state,localText("Loading project map"),label);assert.ok(cause.textContent.startsWith(texts()["project.map_loading_cause"].replace("{count}",count)),label+": names the point count: "+cause.textContent);
   const elapsed=node.querySelector("[data-map-elapsed]");assert.equal(elapsed.textContent,"",label+": no seconds before the first one");
   await advance(1000);assert.equal(elapsed.textContent.trim(),texts()["ui.loading_elapsed"].replace("{seconds}","1"),label);await advance(11000);assert.equal(elapsed.textContent.trim(),texts()["ui.loading_elapsed"].replace("{seconds}","12"),label);
   assert.equal(actions[0].getAttribute("data-action"),"map-cancel",label);assert.equal(actions[0].textContent,texts()["ui.loading_cancel"],label);const before=cancelled;actions[0].click();assert.equal(cancelled,before+1,label);
   // Its clock ends with the node.
   main.replaceChildren();await advance(2000);assert.equal(liveTimers(),0,label+": no timer outlives the status");
  }else{
   assert.equal(state,texts()["project.map_missing"],label);assert.equal(actions[0].textContent,localText("Try again"),label);const before=renders,owner=activeController;actions[0].click();assert.equal(renders,before+1,label+": retry asks the router");
   assert.equal(owner.signal.aborted,true);actions[0].click();assert.equal(renders,before+1,label+": the retry belongs to its page and ends with it");
   if(kind==="failed"){assert.equal(cause.getAttribute("data-notice"),"map-unavailable",label);assert.ok(cause.textContent.startsWith(texts()["ui.project_map_unavailable"]),label);assert.equal(cause.querySelector("small").textContent,"Synthetic map failure",label);}
   else{assert.equal(cause.textContent,texts()["ui.loading_cancelled"],label);assert.equal(cause.getAttribute("data-notice"),null,label);}
  }}}
// An unknown point count is said as unknown, never as a number.
RtkI18n.setLanguage("en");for(const unknown of [undefined,null,-1,NaN,"12"]){const text=part(projectMapStatus("loading",{id:"p1",feature_count:unknown},()=>{},activeController.signal),"cause")[0].textContent;assert.ok(text.includes("\u2014")&&!/NaN|undefined|null|-1/.test(text),String(unknown)+": "+text);}
""", extra=sources)

    def test_cancel_unloads_only_the_map_and_keeps_the_page(self):
        self.run_js(r"""
resetDevice();const tracking=inactive(),view=await loadingPage(tracking);
// Metadata, activation row, frame block and chrome stand while the map loads.
assert.equal(statusKind(),"loading");assert.ok(main.querySelector("[data-project-map-loading]"));assert.equal(main.querySelectorAll(".project-activation").length,1);assert.equal(kindOf(main),"unknown");
assert.ok(exportButton());assert.equal(chrome.bar.length,1);assert.equal(main.querySelectorAll(".project-tabs").length,0);
const signal=activeController.signal,slot=main.querySelector(".frame-notice-slot"),headers=chrome.headers;
// The tap replaces the status form; the focus it held goes to the action of the form that follows, not to nowhere.
actionOf(main,"map-cancel").focus();actionOf(main,"map-cancel").click();await settle();
assert.equal(document.activeElement,statusNode().querySelector("button"),"the focus follows from Cancel to Try again");assert.equal(document.activeElement.isConnected,true);
assert.equal(await view.mounted,"resolved","cancelling is not the router's abort");assert.equal(statusKind(),"cancelled");assert.equal(signal.aborted,false,"the route signal lives");
assert.equal(view.held.options.signal.aborted,true,"the map request ended");assert.ok(main.querySelector("[data-project-fallback]"));assert.equal(main.querySelector("[data-project-map-loading]"),null);
assert.equal(main.querySelector(".frame-notice-slot"),slot,"the same frame block");assert.equal(main.querySelectorAll(".project-activation").length,1);
assert.deepEqual(connections,[],"a cancelled read is neither a failure nor a success");assert.equal(main.querySelectorAll(".notice.warn").length,0,"no whole-page cancel notice");
assert.equal(feedbackLog.length,0);assert.equal(routeCache.has("projects/p1"),false,"nothing is cached without a map");
// Export, the frame block and the primary action work on the page that stayed.
exportButton().click();await settle();assert.ok(sheetNow()&&sheetNow().classList.contains("export-sheet"));sheetNow().close("cancel");await settle();await settle();
actionOf(main,"assign-frame").click();await settle();assert.equal(posts("frame_assignment_preview").length,1);assert.ok(sheetNow(),"the frame check reaches its sheet");await cancel();assert.equal(writes(),0);
chrome.bar[0].click();await settle();assert.equal(posts("select_project").length,1);
// Try again asks the router; the next mount loads the map.
await loadingPage(tracking);actionOf(main,"map-cancel").click();await settle();const before=renders;statusNode().querySelector("button").click();assert.equal(renders,before+1);
page.map="ok";chromeBegin();await mountProjectDetail(tracking,activeController.signal);assert.equal(statusKind(),null);assert.equal(main.querySelectorAll(".project-tabs").length,1);
""")

    def test_cancel_and_map_answer_in_both_orders_and_leaving(self):
        self.run_js(r"""
// (a) The map answers first; the retired cancel button then does nothing.
let view=await loadingPage(inactive());const retired=actionOf(main,"map-cancel");view.held.resolve(mapAnswer());assert.equal(await view.mounted,"resolved");await settle();
assert.equal(statusKind(),null);assert.equal(main.querySelectorAll(".project-tabs").length,1);retired.click();await settle();
assert.equal(statusKind(),null);assert.equal(main.querySelectorAll(".project-tabs").length,1);assert.equal(activeController.signal.aborted,false);activeController.abort();await settle();
// (b) Cancel first; the device still answers the abandoned request: nothing of it is shown or cached.
view=await loadingPage(inactive());actionOf(main,"map-cancel").click();await settle();view.held.resolve(mapAnswer());await settle();
assert.equal(statusKind(),"cancelled");assert.equal(main.querySelectorAll(".project-tabs").length,0);assert.equal(routeCache.has("projects/p1"),false);activeController.abort();await settle();
// (c) Leaving during the read stays the router's cancel path: no view without a map, no chrome from the page that ended.
view=await loadingPage(inactive());let headers=chrome.headers;navigate("device/display");chromeBegin();main.replaceChildren(h("div",{class:"other-page"}));
assert.equal((await view.mounted).name,"AbortError");await settle();assert.ok(main.querySelector(".other-page"));assert.equal(statusKind(),null);assert.equal(chrome.headers,headers);assert.equal(chrome.action,null);
// (d) Cancel, then leave: the retired retry button asks the router for the page that is shown now and writes nothing itself.
view=await loadingPage(inactive());actionOf(main,"map-cancel").click();await settle();const retry=statusNode().querySelector("button");
navigate("device/display");chromeBegin();main.replaceChildren(h("div",{class:"other-page"}));headers=chrome.headers;const asked=renders,maps=mapReads().length;retry.click();await settle();
assert.equal(renders,asked,"a retry of a page that ended does nothing");assert.ok(main.querySelector(".other-page"));assert.equal(chrome.headers,headers);assert.equal(mapReads().length,maps);
// The reviewer's probe: cancel, leave and enter again, start a frame check, then the retired retry: no rebuild, the
// current controller lives and the new check goes on.
resetDevice();view=await loadingPage(inactive());actionOf(main,"map-cancel").click();await settle();const stale=statusNode().querySelector("button");
navigate("device/display");navigate("projects/p1");page.map="ok";chromeBegin();await mountProjectDetail(inactive(),activeController.signal);
dev.hold.add("frame_assignment_preview");actionOf(main,"assign-frame").click();await settle();assert.equal(kindOf(main),"busy");const run=frameRuns.get("p1"),current=activeController,rebuilds=renders;
stale.click();await settle();assert.equal(renders,rebuilds,"no rebuild");assert.equal(activeController,current);assert.equal(current.signal.aborted,false);assert.equal(frameRuns.get("p1"),run);assert.equal(run.ended,false);assert.deepEqual(frameNotes(),[]);
dev.hold.clear();releaseHeld("frame_assignment_preview");await settle();assert.ok(sheetNow(),"the check reaches its sheet");await cancel();activeController.abort();await settle();
// The retired cancel button of a loading view is as dead, and its clock stops with its page even when the view stays in the document (offline).
view=await loadingPage(inactive());const cancelButton=actionOf(main,"map-cancel"),clock=main.querySelector("[data-map-elapsed]");await advance(2000);const shownSeconds=clock.textContent;assert.ok(shownSeconds.includes("2"));
activeController.abort();await view.mounted;await advance(5000);assert.equal(clock.textContent,shownSeconds,"the clock of an ended read stands still");assert.equal(liveTimers(),0);cancelButton.click();await settle();assert.equal(statusKind(),"loading","nothing is rebuilt by a dead button");
// (e) A real failure is still a failure: the view without a map says so and reports the connection.
start();connections.length=0;page.map="fail";chromeBegin();await mountProjectDetail(inactive(),activeController.signal);
assert.equal(statusKind(),"failed");assert.deepEqual(connections,[["Map update failed","error"]]);assert.equal(statusNode().querySelector("small").textContent,"Synthetic map failure");
""")

    def test_cancel_and_a_frame_check_in_both_orders(self):
        self.run_js(r"""
for(const order of ["cancel during the check","check after the cancel"]){
 resetDevice();await loadingPage(inactive());
 if(order==="cancel during the check"){
  dev.hold.add("frame_assignment_preview");actionOf(main,"assign-frame").click();await settle();assert.equal(kindOf(main),"busy",order);const run=frameRuns.get("p1"),slot=main.querySelector(".frame-notice-slot");
  actionOf(main,"map-cancel").click();await settle();assert.equal(statusKind(),"cancelled",order);assert.equal(frameRuns.get("p1"),run,order+": the run goes on");assert.equal(main.querySelector(".frame-notice-slot"),slot,order);
  assert.equal(kindOf(main),"busy",order);assert.deepEqual(frameNotes(),[],order+": no end note");dev.hold.clear();releaseHeld("frame_assignment_preview");await settle();
 }else{actionOf(main,"map-cancel").click();await settle();actionOf(main,"assign-frame").click();await settle();}
 assert.ok(sheetNow(),order+": the check reached its sheet");assert.equal(writes(),0,order+": nothing sent before the tap");
 await submit({reference_frame:"Synthetic-Frame"});assert.equal(posts("assign_reference_frame").length,1,order+": one write after the tap");activeController.abort();await settle();}
""")

    def test_cancel_and_the_metadata_answer_in_both_orders(self):
        self.run_js(r"""
const renamed=()=>{const next=inactive();next.projects[0].name="Synthetic renamed";return next;};
// Cancel, then the metadata answer: the view stays "cancelled" (it did not fail) and follows the fresh name.
let view=await metadataLoading();assert.equal(statusKind(),"loading");actionOf(main,"map-cancel").click();await settle();assert.equal(statusKind(),"cancelled");assert.equal(chrome.title,NAME);
statusNode().querySelector("button").focus();answer(view.read,renamed());await settle();assert.equal(statusKind(),"cancelled");assert.equal(chrome.title,"Synthetic renamed");assert.deepEqual(connections,[]);assert.equal(kindOf(main),"unknown");
assert.equal(document.activeElement,statusNode().querySelector("button"),"the redraw keeps the focus on the retry");assert.equal(document.activeElement.isConnected,true);
// A focus elsewhere is not taken: the read fails on its own while the export button has the focus.
view=await metadataLoading();exportButton().focus();page.map="fail";view.held.reject(Object.assign(new Error("Synthetic map failure"),{status:503}));await settle();assert.equal(statusKind(),"failed");assert.equal(document.activeElement,exportButton(),"a failure does not take the focus");activeController.abort();await settle();
// The metadata answer first (nothing changes while the map is read), then cancel: the fresh name at once.
view=await metadataLoading();answer(view.read,renamed());await settle();assert.equal(statusKind(),"loading");actionOf(main,"map-cancel").click();await settle();
assert.equal(statusKind(),"cancelled");assert.equal(chrome.title,"Synthetic renamed");
// The answer says the project is gone, before or after the cancel: "missing", without export or primary action.
for(const order of ["cancel first","answer first"]){view=await metadataLoading();
 if(order==="cancel first"){actionOf(main,"map-cancel").click();await settle();answer(view.read,gone());await settle();}else{answer(view.read,gone());await settle();actionOf(main,"map-cancel").click();await settle();}
 assert.equal(missingShown(),true,order);assert.equal(chrome.action,null,order);assert.deepEqual(chrome.bar,[],order);assert.equal(statusKind(),null,order);}
// A failed metadata read after a cancel marks its stamp; the view stays "cancelled".
view=await metadataLoading();actionOf(main,"map-cancel").click();await settle();view.read.reject(new TypeError("Failed to fetch"));await settle();assert.equal(statusKind(),"cancelled");assert.equal(stampState(),"failed");
""")


def stakeout_tab_sources():
    """Every top-level declaration of the stakeout modules the project tab runs on (#113 A1)."""
    from stakeout_ui_fixtures import declared_prefixes
    names = ("93-stakeout-guide.js", "95-stakeout.js", "97-stakeout-actions.js")
    skip = ("const STAKEOUT_STATUSES=",)  # the page harness declares its own (FRAME_PAGE)
    return '\n'.join([declaration('10-core.js', 'const fmt=')] + [declaration(name, prefix) for name in names
                                                                   for prefix in declared_prefixes(name) if prefix not in skip])


# The device answers every stakeout read and the page's live read after 10 ms of the hand clock; inFlight[path] counts the
# requests in flight per path (the most at once in most[path]).
PROJECT_STAKEOUT = r"""
class MutationObserver{constructor(fn){this.fn=fn;}observe(){}disconnect(){}}
El.prototype.insertBefore=function(node,ref){const at=ref?this.childNodes.indexOf(ref):-1,child=this.adopt(node);if(at<0)this.childNodes.push(child);else this.childNodes.splice(this.childNodes.indexOf(ref),0,child);return child;};
const removeEventListener=()=>{},STAKEOUT_DOC={set_id:"so-0000000a",reference_frame:"ETRS89",parts:[{part_id:"so-0000000a/1",name:"Part"}],targets:[{tid:"so-0000000a/1/1",part_id:"so-0000000a/1",name:"T1",lat_e8:100000,lon_e8:0,props:{}}]};
const stakeoutDev={empty:false},overviewReads=()=>requests.filter(entry=>entry.path.startsWith("/api/stakeout?project_id")&&!entry.path.includes("set_id=")).length;
const inFlight={},most={},stakeoutAnswer=entry=>{const url=new URL("http://local.test"+entry.path),path=url.pathname;
 if(path==="/api/ui/live")return {revision:10};if(path==="/api/stakeout/live")return {schema:1,fix_seq:++dev.revision,fix_rev:0,fix_age_ms:200,stale:false,position:{lat_e8:0,lon_e8:0,qual:4,fix_status_text:"RTK_FIXED",sats:20,hdop:.8,correction_age_sec:1},gate:{accepted:true,reasons:[]},guidance:{state:"far",reasons:[]},target:null};
 if(path==="/api/stakeout/progress")return {schema:1,project_id:"p1",states:[],floors:{},counts:{}};
 if(path==="/api/stakeout")return url.searchParams.get("set_id")?STAKEOUT_DOC:{sets:stakeoutDev.empty?[]:[{set_id:"so-0000000a",state:"ok",targets:1,imported_at:1,reference_frame:"ETRS89",source:{filename:"a.geojson"}}],session:{target:null,orders:{}},settings:{tolerance_m:.05,fine_radius_m:5}};
 return null;};
const tabDevice=device;device=entry=>{const body=stakeoutAnswer(entry);if(!body)return tabDevice(entry);const path=entry.path.split("?")[0];inFlight[path]=(inFlight[path]||0)+1;most[path]=Math.max(most[path]||0,inFlight[path]);
 return new Promise(resolve=>setTimeout(()=>{inFlight[path]--;resolve(respond(200,body));},10));};
const liveReads=()=>({stakeout:gets("/api/stakeout/live").length,page:gets("/api/ui/live").length});
"""


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectPageStakeoutTab(unittest.TestCase):
    """#113 A1.2 (review r2 finding 10): the stakeout tab's poll beside the page's own live loop (#117 refreshMap)."""

    def test_project_page_live_reads_with_the_stakeout_tab(self):
        run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                          + PROJECT_PAGE + stakeout_tab_sources() + PROJECT_STAKEOUT + r"""
start();navigate("projects/p1/stakeout");await mountProjectDetail(unassigned(),activeController.signal);await settle();
assert.deepEqual(selectedTab(),["stakeout"]);await advance(1000);
const span=async()=>{const from=liveReads();await advance(60000);const to=liveReads();return {stakeout:to.stakeout-from.stakeout,page:to.page-from.page};};
const tabShown=await span();
assert.ok(tabShown.stakeout>=29&&tabShown.stakeout<=31,"tab shown: "+JSON.stringify(tabShown));assert.ok(tabShown.page>=29&&tabShown.page<=31,"page loop: "+JSON.stringify(tabShown));
assert.ok(tabShown.stakeout+tabShown.page<=62,"together at most 62 a minute");
tabOf("lines").click();await settle();const hiddenTab=await span();
assert.equal(hiddenTab.stakeout,0,"no stakeout read while the tab is hidden");assert.ok(hiddenTab.page>=29&&hiddenTab.page<=31,"the page loop runs on: "+JSON.stringify(hiddenTab));
tabOf("stakeout").click();await settle();setHidden(true);await settle();const hiddenDocument=await span();
assert.equal(hiddenDocument.stakeout,0,"no stakeout read in a hidden document");assert.ok(hiddenDocument.page<=1,"the page loop rests: "+JSON.stringify(hiddenDocument));
setHidden(false);await settle();
assert.deepEqual([most["/api/stakeout/live"],most["/api/ui/live"]],[1,1],"at most one request open per path");
""")

    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                                 + PROJECT_PAGE + stakeout_tab_sources() + PROJECT_STAKEOUT + body)

    def test_the_target_tab_survives_a_failed_or_cancelled_map(self):
        # Fix round 1, finding 2: the stakeout bookmark whose map read fails, or whose loading is cancelled, still offers
        # the target list on the fallback view, read once, mounted once.
        self.run_js(r"""
for(const way of ["failed","cancelled"]){
 start();page.map=way==="failed"?"fail":"hold";navigate("projects/p1/stakeout");const mounted=mountProjectDetail(unassigned(),activeController.signal).catch(error=>error);await settle();
 if(way==="cancelled"){actionOf(main,"map-cancel").click();await settle();}await mounted;await advance(100);
 assert.ok(main.querySelector("[data-project-fallback]"),way+": the fallback view");const panel=panelOf("stakeout");
 assert.ok(panel&&panel.querySelector("[data-target-list]"),way+": the target list");assert.equal(main.querySelectorAll(".stakeout-page").length,1,way+": one tab instance");
 assert.equal(overviewReads()>=1,true,way+": the tab read its overview");assert.equal(panel.querySelectorAll("[data-tid]").length,1,way+": its rows");activeController.abort();}
""")

    def test_the_page_has_one_primary_action(self):
        # Finding 5: inactive project - "Activate for measurement" in the bar is the one primary, the tab's buttons are
        # secondary; active project - the tab's lead is the one primary; without sets it is "Use measured points as
        # targets" when the project has points (RC37), otherwise the import. The whole page counts.
        self.run_js(r"""
const inactive=()=>{const tracking=unassigned();tracking.active_project_id="p2";tracking.projects.push({id:"p2",name:"Synthetic other",line_count:0,point_count:0});return tracking;};
const active=()=>Object.assign(unassigned(),{active_project_id:"p1"}),visible=node=>{for(let n=node;n;n=n.parentNode)if(n.hidden)return false;return true;};
const words=RtkI18n.dictionaries[RtkI18n.getLanguage()],activate=localText("Activate for measurement");
for(const [label,tracking,empty,expected] of [["inactive empty",inactive,true,[activate]],["inactive filled",inactive,false,[activate]],["active empty",active,true,[words["stakeout.common.points_use"]]],["active empty without points",()=>{const tracking=active();tracking.projects[0].point_count=0;return tracking;},true,[words["stakeout.list.import_targets"]]],["active filled",active,false,[words["stakeout.list.lead"]]]]){
 start();chromeBegin();stakeoutDev.empty=empty;navigate("projects/p1/stakeout");await mountProjectDetail(tracking(),activeController.signal);await settle();await advance(100);
 const primaries=[...main.querySelectorAll(".primary"),...actionBar.querySelectorAll(".primary")].filter(visible).map(node=>node.textContent);
 assert.equal(primaries.length,1,label+": "+JSON.stringify(primaries));assert.ok(primaries[0].startsWith(expected[0]),label+": "+JSON.stringify(primaries));activeController.abort();}
""")

    def test_the_fallback_follows_an_activation_change_of_the_metadata(self):
        # Fix round 2 (re-review r1, P2): the view without a map takes the metadata answer; when it changes the activation
        # (both directions, after a failed or a cancelled map) the page keeps one primary action and the rows follow it.
        # P3: the page instance that ended keeps no target panel.
        self.run_js(r"""
const inactive=()=>{const tracking=unassigned();tracking.active_project_id="p2";tracking.projects.push({id:"p2",name:"Synthetic other",line_count:0,point_count:0});return tracking;};
const active=()=>Object.assign(unassigned(),{active_project_id:"p1"}),visible=node=>{for(let n=node;n;n=n.parentNode)if(n.hidden)return false;return true;};
const words=RtkI18n.dictionaries[RtkI18n.getLanguage()],activate=localText("Activate for measurement");
for(const way of ["failed","cancelled"])for(const [label,from,to,expected,live] of [["active to inactive",active,inactive,activate,false],["inactive to active",inactive,active,words["stakeout.list.lead"],true]]){
 const name=way+", "+label;start();chromeBegin();stakeoutDev.empty=false;page.map=way==="failed"?"fail":"hold";navigate("projects/p1/stakeout");cachePut({view:"projects",path:"projects"},from());
 const mounted=open().catch(error=>error);await settle();if(way==="cancelled"){actionOf(main,"map-cancel").click();await settle();}await mounted;await advance(100);
 assert.ok(main.querySelector("[data-project-fallback]"),name);answer(reads().at(-1),to());await settle();await advance(100);
 const primaries=[...main.querySelectorAll(".primary"),...actionBar.querySelectorAll(".primary")].filter(visible).map(node=>node.textContent);
 assert.equal(primaries.length,1,name+": "+JSON.stringify(primaries));assert.ok(primaries[0].startsWith(expected),name+": "+JSON.stringify(primaries));
 assert.equal(main.querySelectorAll(".stakeout-page").length,1,name+": one tab instance");const rows=panelOf("stakeout").querySelectorAll("[data-tid]");
 assert.equal(rows.length,1,name+": its rows");assert.equal(rows.every(row=>Boolean(row.getAttribute("href"))),live,name+": the rows follow the activation");
 const panel=projectChromeOwner.targets;assert.ok(panel,name);activeController.abort();main.replaceChildren();
 assert.ok(!projectChromeOwner||!projectChromeOwner.targets,name+": nothing keeps the panel after the end");}
""")


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectPageTabs(unittest.TestCase):
    """Unit 2: kit tabs on the real page; the choice belongs to the project, the bookmark to one navigation."""

    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                                 + PROJECT_PAGE + body)

    def test_three_kit_tabs_select_without_history_and_keep_the_frame_block(self):
        self.run_js(r"""
start();await cachedAt();
const list=main.querySelector(".project-tabs");assert.ok(list.classList.contains("kit-tabs"));assert.equal(list.getAttribute("role"),"tablist");
assert.deepEqual(main.querySelectorAll("[data-project-tab]").map(tab=>tab.dataset.projectTab),["lines","points","stakeout"]);
assert.deepEqual([selectedTab(),shownPanels()],[["lines"],["lines"]]);
for(const id of ["lines","points","stakeout"])assert.equal(panelOf(id).getAttribute("aria-labelledby"),tabOf(id).id,id);
assert.equal(tabOf("lines").querySelector(".kit-count").textContent,"0");assert.equal(tabOf("stakeout").querySelector(".kit-count").hidden,true,"no counter on the stakeout tab");
const block=blockOf(main),hash=location.hash,entries=historyStack.length,state=history.state;
tabOf("points").click();await settle();
assert.deepEqual([selectedTab(),shownPanels()],[["points"],["points"]]);assert.equal(projectMapState.get("p1").tab,"points");
assert.equal(location.hash,hash);assert.equal(historyStack.length,entries);assert.equal(history.state,state);
assert.equal(blockOf(main),block,"the frame block is not rebuilt by a tab change");assert.equal(kindOf(main),"unknown");
tabOf("stakeout").click();await settle();assert.deepEqual([selectedTab(),shownPanels()],[["stakeout"],["stakeout"]]);
// #113 A1: no bridge row; the tab of the lane reads nothing until it is shown (test_ui_stakeout_list, test_hidden_tab_reads_nothing_until_shown).
assert.equal(panelOf("stakeout").querySelector('[data-bridge="#113"]'),null);
assert.equal(requests.filter(entry=>entry.path.includes("stakeout")).length,0,"the page reads nothing of stakeout itself");
""")

    def test_a_tab_change_during_a_frame_check_keeps_the_run_in_both_orders(self):
        # The check answers after the tab change, and the tab changes after the check opened its sheet: the run and its
        # block are the same, nothing is sent without the confirmation tap.
        self.run_js(r"""
for(const order of ["tab first","answer first"]){
 start();projectMapState.clear();dev.version=0;dev.assignment=null;dev.hold.clear();dev.held.length=0;await cachedAt();
 dev.hold.add("frame_assignment_preview");actionOf(main,"assign-frame").click();await settle();assert.equal(kindOf(main),"busy",order);
 const slot=main.querySelector(".frame-notice-slot"),run=frameRuns.get("p1");
 if(order==="tab first"){tabOf("points").click();await settle();assert.equal(kindOf(main),"busy",order);dev.hold.clear();releaseHeld("frame_assignment_preview");await settle();}
 else{dev.hold.clear();releaseHeld("frame_assignment_preview");await settle();assert.ok(sheetNow(),order);tabOf("points").click();await settle();}
 assert.ok(sheetNow(),order+": the check reached its sheet");assert.equal(frameRuns.get("p1"),run,order);assert.equal(main.querySelector(".frame-notice-slot"),slot,order);
 assert.deepEqual(selectedTab(),["points"],order);assert.equal(writes(),0,order+": nothing sent without the tap");
 await cancel();assert.equal(writes(),0,order);assert.equal(frameRuns.size,0,order);assert.equal(kindOf(main),"unknown",order);activeController.abort();}
""")

    def test_the_chosen_tab_survives_rebuilds_and_a_replaced_page_writes_nothing(self):
        self.run_js(r"""
start();projectMapState.clear();const readA=await cachedAt();tabOf("points").click();await settle();
// A revalidation with another signature rebuilds the page: the choice stays.
const renamed=unassigned();renamed.projects[0].name="Synthetic renamed";const before=renders;answer(readA,renamed);await settle();assert.equal(renders,before+1);
const oldTab=tabOf("lines"),oldPanel=panelOf("lines");await open();assert.notEqual(tabOf("lines"),oldTab,"a new page instance");
assert.deepEqual([selectedTab(),shownPanels()],[["points"],["points"]]);
// The replaced instance's tab is dead: no state, no panel change.
oldTab.click();await settle();assert.equal(projectMapState.get("p1").tab,"points");assert.equal(oldPanel.hidden,true);assert.deepEqual(selectedTab(),["points"]);
// Rebuild while hidden and shown again, and after going online: the same.
setHidden(true);setHidden(false);renderRoute();await open();assert.deepEqual(selectedTab(),["points"]);
// Leaving and entering again: the project keeps its tab; another project starts with lines.
navigate("projects");navigate("projects/p1");await cachedAt();assert.deepEqual(selectedTab(),["points"]);
""")

    def test_a_focus_bookmark_applies_once_per_navigation(self):
        self.run_js(r"""
start();projectMapState.clear();navigate("projects/p1/points");await cachedAt();assert.deepEqual([selectedTab(),shownPanels()],[["points"],["points"]]);
// The bookmark's tab is the project's tab from then on: a rebuild before any choice keeps it.
renderRoute();await open();assert.deepEqual(selectedTab(),["points"],"rebuild before a choice");
tabOf("lines").click();await settle();
// Rebuilds of the same visit keep the choice (revalidation, becoming visible, online).
for(let i=0;i<2;i++){renderRoute();await open();assert.deepEqual(selectedTab(),["lines"],"rebuild "+i);}
// A new navigation to the bookmark applies it again.
navigate("projects");navigate("projects/p1/points");await cachedAt();assert.deepEqual(selectedTab(),["points"]);
// A bookmark whose map read fails keeps its focus for the retry of the same visit.
start();projectMapState.clear();page.map="fail";store.set({tracking:unassigned()});dev.trackingHold=false;navigate("projects/p1/points");
const tracking=unassigned();await mountProjectDetail(tracking,activeController.signal);assert.ok(main.querySelector("[data-project-fallback]"));assert.equal(tabOf("points"),null);
page.map="ok";renderRoute();await mountProjectDetail(tracking,activeController.signal);assert.deepEqual(selectedTab(),["points"],"the failed mount did not use up the bookmark");
// A rebuild during the map read: the abandoned mount neither builds tabs nor uses up the bookmark.
start();projectMapState.clear();page.map="hold";navigate("projects/p1/points");const abandoned=mountProjectDetail(tracking,activeController.signal).catch(error=>error);await settle();
renderRoute();const current=mountProjectDetail(tracking,activeController.signal);await settle();assert.equal((await abandoned).name,"AbortError");
mapReads().at(-1).resolve(respond(200,{lines:[],points:[]}));await current;await settle();
assert.equal(main.querySelectorAll(".project-tabs").length,1);assert.deepEqual(selectedTab(),["points"],"the abandoned mount did not use up the bookmark");
// Without a focus the saved tab decides, also on a new navigation.
start();projectMapState.clear();projectMapState.set("p1",{tab:"stakeout"});navigate("projects/p1");await mountProjectDetail(tracking,activeController.signal);assert.deepEqual(selectedTab(),["stakeout"],"no focus: the saved tab");
""")


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectPageChrome(unittest.TestCase):
    """Unit 2: Export in the header, one primary action in the bar, in every view of the page and only from its owner."""

    def run_js(self, body):
        return run_frame_harness(self, FRAME_PROJECTS + FRAME_DEVICE + FRAME_BLOCK + frame_page_sources() + FRAME_PAGE
                                 + PROJECT_PAGE + PROJECT_CHROME + PROJECT_LOADING + body)

    def test_every_view_of_the_page_has_the_export_and_at_most_one_primary(self):
        self.run_js(r"""
// Full view (from the cache), loading view (map held), view without a map: the same chrome, set before main is replaced.
for(const view of ["full","loading","fallback"]){
 start();const tracking=inactive();store.set({tracking});
 if(view==="full"){cachePut(currentRoute(),{tracking,map:{lines:[],points:[]},bootId:null});await open();}
 else{page.map=view==="loading"?"hold":"fail";chromeBegin();const mounted=mountProjectDetail(tracking,activeController.signal).catch(error=>error);await settle();if(view==="fallback")await mounted;}
 assert.equal(chrome.title,NAME,view);assert.equal(chrome.back.href,"/#projects",view);assert.equal(exportButton().dataset.action,"project-export",view);
 assert.deepEqual(chrome.bar.map(node=>[node.classList.contains("primary"),node.textContent]),[[true,localText("Activate for measurement")]],view);assert.equal(chrome.layout,"single",view);
 assert.deepEqual(mainPrimaries(),[],view+": no primary action inside the page");assert.equal(main.querySelectorAll(".project-activation").length,1,view);
 assert.equal(main.querySelector(".project-activation").querySelectorAll("button").length,0,view);assert.equal(main.querySelectorAll("h2").length,0,view+": the title is the header's");
 assert.equal(kindOf(main),"unknown",view+": the frame block is there");
 // The header export opens the shared sheet from every view; closing it changes nothing.
 exportButton().click();await settle();const sheet=sheetNow();assert.ok(sheet&&sheet.classList.contains("export-sheet"),view+": the export sheet opens");sheet.close("cancel");await settle();await settle();
 assert.equal(writes(),0,view);activeController.abort();await settle();}
// The active project has no primary action; its activation row links to Measure.
start();const active=inactive();active.active_project_id="p1";cachePut(currentRoute(),{tracking:active,map:{lines:[],points:[]},bootId:null});await open();
assert.deepEqual(chrome.bar,[]);assert.equal(main.querySelector(".project-activation").querySelector("a").getAttribute("href"),"/#measure");assert.deepEqual(mainPrimaries(),[]);
""")

    def test_a_page_instance_that_ended_writes_no_chrome_in_both_orders(self):
        # The metadata answer after a map failure re-renders the view without a map and its chrome: only while the
        # instance owns the route. The same for the map answer of the loading view.
        self.run_js(r"""
const renamed=()=>{const next=inactive();next.projects[0].name="Synthetic renamed";return next;};
// (a) the answer arrives before the page is left: the header follows the fresh name.
let readA=await fallbackPage();answer(readA,renamed());await settle();assert.equal(chrome.title,"Synthetic renamed");assert.equal(exportButton().dataset.action,"project-export");
// (b) the page is left first: the late answer changes neither header nor bar nor main.
readA=await fallbackPage();const headers=chrome.headers,bars=chrome.bars;navigate("device/display");chromeBegin();main.replaceChildren(h("div",{class:"other-page"}));
answer(readA,renamed());await settle();assert.equal(chrome.headers,headers);assert.equal(chrome.bars,bars);assert.equal(chrome.action,null);assert.deepEqual(chrome.bar,[]);assert.ok(main.querySelector(".other-page"));
// (c) a map answer after leaving builds nothing; before leaving it builds the page under the same chrome.
for(const order of ["answer first","leave first"]){
 start();page.map="hold";const tracking=inactive();chromeBegin();const mounted=mountProjectDetail(tracking,activeController.signal).catch(error=>error);await settle();const held=mapReads().at(-1),before=chrome.headers;
 if(order==="leave first"){navigate("device/display");chromeBegin();main.replaceChildren(h("div",{class:"other-page"}));}
 held.resolve(respond(200,{lines:[],points:[]}));await settle();await mounted;
 if(order==="leave first"){assert.equal(chrome.action,null,order);assert.deepEqual(chrome.bar,[],order);assert.ok(main.querySelector(".other-page"),order);assert.equal(main.querySelectorAll(".project-tabs").length,0,order);}
 else{assert.equal(exportButton().dataset.action,"project-export",order);assert.equal(main.querySelectorAll(".project-tabs").length,1,order);assert.equal(chrome.bar.length,1,order);}
 assert.equal(chrome.headers,before,order+": the chrome is set once per view, not again by the map");activeController.abort();}
// A retired export button and a retired activation button do nothing.
start();cachePut(currentRoute(),{tracking:inactive(),map:{lines:[],points:[]},bootId:null});await open();const oldExport=exportButton(),oldActivate=chrome.bar[0];
navigate("projects/p1");await open();oldExport.click();oldActivate.click();await settle();assert.equal(sheetNow(),null);assert.equal(posts("select_project").length,0);
""")

    def test_a_refused_project_action_from_the_export_sheet_is_reported(self):
        # Review of unit 2, finding 1, with the page's real archive action: the device refuses the archive (409). The
        # refusal is shown once, nothing is left unhandled, and Export stays usable; also when the page was left.
        self.run_js(r"""
archiveProject=realArchiveProject;const unhandled=[];process.on("unhandledRejection",error=>unhandled.push(String(error&&error.message||error)));
for(const order of ["on the page","after leaving"]){
 requests.length=0;feedbackLog.length=0;feedback.clear();page.archiveHold=order==="after leaving";await cachedInactive();
 exportButton().click();await settle();assert.ok(sheetNow()&&sheetNow().classList.contains("export-sheet"),order);
 overlay.querySelector("[data-project-action=archive]").click();await settle();await settle();
 const question=sheetNow();assert.ok(question&&!question.classList.contains("export-sheet"),order+": the archive question");question.querySelector("form").requestSubmit();await settle();
 if(order==="after leaving"){const pending=posts("archive_project").at(-1);assert.ok(pending,order);navigate("device/display");page.archiveHold=false;pending.resolve(refusal());await settle();}
 await settle();assert.equal(posts("archive_project").length,1,order);
 assert.deepEqual(feedbackLog.filter(item=>item.kind==="critical").map(item=>item.text),["Synthetic refusal"],order+": the refusal is shown once");
 assert.deepEqual(unhandled,[],order+": nothing unhandled");assert.equal(feedbackLog.filter(item=>item.kind==="ok").length,0,order);
 if(order==="on the page"){assert.equal(exportButton().disabled,false,order);assert.equal(exportButton().getAttribute("data-state"),"ready",order);
  exportButton().click();await settle();assert.ok(sheetNow()&&sheetNow().classList.contains("export-sheet"),order+": Export opens again");sheetNow().close("cancel");await settle();await settle();}
 activeController.abort();await settle();}
await flush();assert.deepEqual(unhandled,[]);
""")

    def test_the_controls_of_a_page_instance_survive_its_loading_transitions(self):
        # Review of unit 2, finding 4: cancelling or failing the map read, and the metadata answer after it, keep the
        # header's export button and the activation button of the page instance. A pending activation stays the one
        # write, and an Export sheet opened before the transition returns the focus to its opener.
        self.run_js(r"""
const controls=()=>[exportButton(),chrome.bar[0]];
// (1) Activation pending, then the map is cancelled (answer after the transition), and the reverse order.
for(const order of ["transition first","answer first"]){
 resetDevice();page.selectHold=true;const view=await loadingPage(inactive()),before=controls(),rendered=renders;
 chrome.bar[0].click();await settle();const pending=posts("select_project").at(-1);assert.ok(pending,order);assert.equal(chrome.bar[0].disabled,true,order+": busy while the write runs");
 if(order==="transition first"){
  actionOf(main,"map-cancel").click();await settle();assert.equal(statusKind(),"cancelled",order);assert.deepEqual(controls(),before,order+": the same controls");
  assert.equal(chrome.bar[0].isConnected,true,order);assert.equal(chrome.bar[0].disabled,true,order+": still busy");chrome.bar[0].click();await settle();
  assert.equal(posts("select_project").length,1,order+": one write, not two");page.selectHold=false;pending.resolve(respond(200,{ok:true}));await settle();
 }else{page.selectHold=false;pending.resolve(respond(200,{ok:true}));await settle();}
 assert.equal(posts("select_project").length,1,order);assert.equal(renders,rendered+1,order+": one rebuild after the answer");assert.equal(feedbackLog.filter(item=>item.kind==="ok").length,1,order);activeController.abort();await settle();}
// (2) The same when the map read fails, and when the metadata answer redraws the view without a map.
resetDevice();page.selectHold=true;let view=await metadataLoading(),kept=controls();chrome.bar[0].click();await settle();
page.map="fail";view.held.reject(Object.assign(new Error("Synthetic map failure"),{status:503}));await settle();assert.equal(statusKind(),"failed");assert.deepEqual(controls(),kept,"failed map: the same controls");
const renamed=inactive();renamed.projects[0].name="Synthetic renamed";answer(view.read,renamed);await settle();assert.equal(chrome.title,"Synthetic renamed");assert.deepEqual(controls(),kept,"metadata answer: the same controls");
assert.equal(chrome.bar[0].disabled,true);chrome.bar[0].click();await settle();assert.equal(posts("select_project").length,1,"one write across both redraws");
page.selectHold=false;posts("select_project").at(-1).resolve(respond(200,{ok:true}));await settle();activeController.abort();await settle();
// (3) Export opened while the map loads; the transition comes before or after the sheet is closed: the focus returns
// to the opener, which is still the header's button, and the sheet of the renamed project carries the fresh name.
for(const order of ["transition first","close first"]){
 resetDevice();view=await metadataLoading();const opener=exportButton();opener.focus();opener.click();await settle();const sheet=sheetNow();assert.ok(sheet&&sheet.classList.contains("export-sheet"),order);focused=sheet;
 const fail=async()=>{view.held.reject(Object.assign(new Error("Synthetic map failure"),{status:503}));await settle();assert.equal(statusKind(),"failed",order);};
 if(order==="transition first")await fail();
 sheet.close("cancel");await settle();await settle();
 if(order==="close first")await fail();
 assert.equal(exportButton(),opener,order+": the same export button");assert.equal(opener.isConnected,true,order);assert.equal(document.activeElement,opener,order+": the focus is back on Export");
 const fresh=inactive();fresh.projects[0].name="Synthetic renamed";answer(view.read,fresh);await settle();assert.equal(exportButton(),opener,order);
 opener.click();await settle();assert.equal(sheetNow().querySelector("h2").textContent,RtkI18n.dictionaries.en["export.title"].replace("{name}","Synthetic renamed"),order+": the kept button opens the sheet of the fresh project");sheetNow().close("cancel");await settle();await settle();activeController.abort();await settle();}
// (4) A project that is gone takes both controls away; the next page instance gets its own.
const first=await cachedInactive(),old=controls();answer(first,gone());await settle();assert.equal(chrome.action,null);assert.deepEqual(chrome.bar,[]);
await cachedInactive();assert.notEqual(exportButton(),old[0]);assert.notEqual(chrome.bar[0],old[1]);
""")

    def test_a_later_update_of_the_page_leaves_the_focus_on_its_kept_controls(self):
        # Review of fix round 1 (R-156): the fake document takes the focus from a node that leaves it, as a browser
        # does. Renamed metadata that arrives late must not re-insert the control the user is on: the header's export
        # button, the activation button, and a button of the frame block that moves with its view.
        self.run_js(r"""
const renamed=name=>{const next=inactive();next.projects[0].name=name;return next;},failMap=view=>{page.map="fail";view.held.reject(Object.assign(new Error("Synthetic map failure"),{status:503}));};
// (1) The view without a map is redrawn by the metadata answer with a new name: the focused control stays focused.
for(const control of ["export","activation","frame"]){
 resetDevice();const view=await metadataLoading();failMap(view);await settle();assert.equal(statusKind(),"failed",control);
 const node=control==="export"?exportButton():control==="activation"?chrome.bar[0]:actionOf(main,"assign-frame");node.focus();assert.equal(document.activeElement,node,control);
 answer(view.read,renamed("Synthetic renamed"));await settle();assert.equal(chrome.title,"Synthetic renamed",control+": the title follows");
 assert.equal(document.activeElement,node,control+": the same node keeps the focus");assert.equal(node.isConnected,true,control);
 assert.equal(control==="export"?exportButton():control==="activation"?chrome.bar[0]:actionOf(main,"assign-frame"),node,control+": not rebuilt");activeController.abort();await settle();}
// (2) The same when the read is cancelled after the answer waited: cancel hands the fresh name over at once.
resetDevice();let view=await metadataLoading();exportButton().focus();answer(view.read,renamed("Synthetic late"));await settle();
const kept=exportButton();actionOf(main,"map-cancel").click();await settle();assert.equal(chrome.title,"Synthetic late");assert.equal(exportButton(),kept);assert.equal(kept.isConnected,true);activeController.abort();await settle();
// (3) The frame block moves with its view when the map arrives or fails: a focus inside it is there afterwards.
for(const end of ["map","failure"]){
 resetDevice();view=await metadataLoading();const button=actionOf(main,"assign-frame");button.focus();
 if(end==="map"){page.map="ok";view.held.resolve(mapAnswer());}else failMap(view);await view.mounted;await settle();
 assert.equal(statusKind(),end==="map"?null:"failed",end);assert.equal(actionOf(main,"assign-frame"),button,end+": the same frame block");assert.equal(document.activeElement,button,end+": the focus is on it");activeController.abort();await settle();}
// (4) The map view: a delta and a full map answer update the tab counters without touching the tabs or the chrome.
start();projectMapState.clear();cachePut(currentRoute(),{tracking:inactive(),map:{lines:[],points:[],revision:1},bootId:null});await open();
for(const [kind,node] of [["delta",tabOf("points")],["full",tabOf("stakeout")],["delta",exportButton()],["full",chrome.bar[0]]]){
 node.focus();assert.equal(document.activeElement,node,kind);page.refresh=kind;const asked=mapReads().length;await advance(2000);answer(gets("/api/ui/live").at(-1),{revision:2});await settle();
 assert.equal(mapReads().length,asked+1,kind+": the map round ran");assert.equal(document.activeElement,node,kind+": the focus stays");assert.equal(node.isConnected,true,kind);}
page.refresh=null;
// (5) A page that ended writes no title.
view=await metadataLoading();failMap(view);await settle();navigate("device/display");chromeBegin();answer(view.read,renamed("Synthetic stale"));await settle();assert.equal(chrome.title,"Project");
""")

    def test_a_missing_project_takes_the_export_and_the_primary_action_away(self):
        self.run_js(r"""
// Found gone by the revalidation of a cached page, by the metadata answer of the view without a map, and at the start.
let readA=await cachedInactive();assert.ok(exportButton());assert.equal(chrome.bar.length,1);
answer(readA,gone());await settle();assert.equal(missingShown(),true);assert.equal(chrome.action,null,"no export for a project that is gone");assert.deepEqual(chrome.bar,[]);assert.equal(chrome.title,"Project");
readA=await fallbackPage();assert.ok(exportButton());answer(readA,gone());await settle();assert.equal(missingShown(),true);assert.equal(chrome.action,null);assert.deepEqual(chrome.bar,[]);
start();chromeBegin();await mountProjectDetail(gone(),activeController.signal);assert.equal(missingShown(),true);assert.equal(chrome.action,null);assert.deepEqual(chrome.bar,[]);
""")

    def test_activation_from_the_bar_writes_once_and_rebuilds_only_its_own_page(self):
        self.run_js(r"""
// The answer arrives while the page is shown: one write, one success, one rebuild.
await cachedInactive();let before=renders;chrome.bar[0].click();await settle();
assert.deepEqual(posts("select_project").map(entry=>entry.body),[{action:"select_project",project_id:"p1"}]);assert.equal(renders,before+1);
assert.equal(feedbackLog.filter(item=>item.kind==="ok").length,1);
// The page is left while the write is pending: the write stays sent; its answer is neither adopted nor reported (plan
// #116 E3a, R-181 finding 28), nothing is rebuilt.
requests.length=0;feedbackLog.length=0;await cachedInactive();page.selectHold=true;chrome.bar[0].click();await settle();const pending=posts("select_project").at(-1);assert.ok(pending);
navigate("device/display");before=renders;page.selectHold=false;pending.resolve(respond(200,{ok:true}));await settle();
assert.equal(posts("select_project").length,1);assert.equal(renders,before,"no rebuild of a page that was left");assert.equal(feedbackLog.filter(item=>item.kind==="ok").length,0);
// A running frame check ends visibly when the user activates the project (R-88 Q4); nothing of the check is sent.
requests.length=0;feedbackLog.length=0;feedback.clear();dev.version=0;dev.assignment=null;dev.hold.clear();dev.held.length=0;await cachedInactive();
dev.hold.add("frame_assignment_preview");actionOf(main,"assign-frame").click();await settle();assert.equal(kindOf(main),"busy");
chrome.bar[0].click();await settle();assert.equal(posts("select_project").length,1);assert.deepEqual(frameNotes().map(item=>item.text),[ended(NAME)]);
dev.hold.clear();releaseHeld("frame_assignment_preview");await settle();assert.equal(sheetNow(),null);assert.equal(writes(),0);
""")


class ProjectFrameSourceProtection(unittest.TestCase):
    def test_reviewed_preview_authority_survives_the_rewrite(self):
        # Regression check (green on the base): the preview assignment alone outranks the defaults.
        source = (ROOT/'src/72-frame-assignment.js').read_text()
        self.assertEqual(len(re.findall(r'^function frameAssignmentValues\(', source, re.M)), 1)
        declaration = frame_function('frameAssignmentValues')
        self.assertIn('const current=(preview||{}).assignment,source=', declaration)
        self.assertNotIn('(project||{}).frame_assignment', declaration)


FRAME_PURE_STUBS = r'''
const tr=(key,fallback)=>key,trText=(key,fallback)=>key,frameTallyText=frames=>Object.keys(frames).join("+"),deviceDateText=sec=>"D"+sec;
'''


@unittest.skipUnless(NODE, 'Node unavailable')
class FrameAssignmentStateModel(unittest.TestCase):
    def run_node(self, names, body):
        program = "const assert=require('assert');\n"+FRAME_PURE_STUBS+'\n'.join(frame_function(name) for name in names)+'\n'+body
        result = subprocess.run([NODE, '-e', program], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_state_matrix_covers_every_input_class(self):
        self.run_node(['frameAssignmentDate', 'frameAssignmentState'], r'''
const free={run:null,recording:false,online:true},state=(project,extra)=>frameAssignmentState(project,Object.assign({},free,extra));
let s=state({frames:{}});assert.equal(s.kind,"none");assert.equal(s.assign,null);
s=state({frames:{A:3,B:4},mixed_frames:true});assert.equal(s.kind,"mixed");assert.equal(s.assign,null);assert.equal(s.change,null);assert.equal(s.revoke,null);assert.notEqual(s.tally,null);
s=state({frames:{unknown:25},unknown_frames:true});assert.equal(s.kind,"unknown");assert.equal(s.unknown,25);assert.deepEqual(s.assign,{reason:null});assert.equal(s.tally,null);assert.equal(s.change,null);assert.equal(s.revoke,null);
s=state({progress:"empty",line_count:0,point_count:2,frames:{unknown:2}});assert.equal(s.kind,"unknown");assert.deepEqual(s.assign,{reason:null});
s=state({frames:{X:2,unknown:3},mixed_frames:true});assert.equal(s.kind,"unknown");assert.notEqual(s.tally,null);
const assigned={reference_frame:"F",reference_frame_epoch:"",assigned_at:846720000,count:21,token:"t"};
s=state({frames:{F:21,unknown:4},frame_assignment:assigned});assert.equal(s.kind,"assigned");assert.equal(s.unknown,4);assert.equal(s.assign,null);assert.deepEqual(s.change,{reason:null});assert.deepEqual(s.revoke,{reason:null});assert.equal(s.date,"D846720000");assert.equal(s.tally,null);
s=state({frames:{F:21,G:2,unknown:4},frame_assignment:assigned});assert.notEqual(s.tally,null);
s=state({frames:{unknown:4},frame_assignment:Object.assign({},assigned,{count:0})});assert.equal(s.kind,"assigned");
s=state({frames:{F:21},frame_assignment:assigned});assert.equal(s.unknown,0);
s=state({frames:{unknown:4}},{recording:"live"});assert.deepEqual(s.assign,{reason:"frame.recording"});
s=state({frames:{F:21},frame_assignment:assigned},{recording:"live"});assert.deepEqual(s.change,{reason:"frame.recording"});assert.deepEqual(s.revoke,{reason:null});
s=state({frames:{unknown:4}},{recording:"loaded"});assert.deepEqual(s.assign,{reason:"frame.recording_loaded"});
s=state({frames:{F:21},frame_assignment:assigned},{recording:"loaded"});assert.deepEqual(s.change,{reason:"frame.recording_loaded"});assert.deepEqual(s.revoke,{reason:null});
s=state({frames:{unknown:4}},{online:false,recording:"live"});assert.deepEqual(s.assign,{reason:"shell.pill_lost"});
s=state({frames:{F:21},frame_assignment:assigned},{online:false});assert.deepEqual(s.change,{reason:"shell.pill_lost"});assert.deepEqual(s.revoke,{reason:"shell.pill_lost"});
for(const phase of ["check","defaults","confirm","save","read"])for(const project of [{frames:{unknown:4}},{frames:{F:21},frame_assignment:assigned}]){
 s=state(project,{run:{phase,kind:"assign",count:7,started:1}});assert.equal(s.kind,"busy");assert.equal(s.phase,phase);assert.equal(s.assign,null);assert.equal(s.change,null);assert.equal(s.revoke,null);}
''')

    def test_block_state_is_its_repaint_signature_without_the_start_time(self):
        # The block repaints when JSON.stringify(state) changes (frameBlockSignature inlined, fix round 1).
        self.run_node(['frameAssignmentDate', 'frameAssignmentState'], r'''
const signature=JSON.stringify,project={frames:{unknown:4}},a=frameAssignmentState(project,{run:{phase:"check",kind:"assign",count:7,started:1}}),b=frameAssignmentState(project,{run:{phase:"check",kind:"assign",count:7,started:900}});
assert.equal(signature(a),signature(b));
assert.notEqual(signature(a),signature(frameAssignmentState(project,{run:{phase:"save",kind:"assign",count:7,started:1}})));
assert.notEqual(signature(frameAssignmentState(project,{online:true})),signature(frameAssignmentState(project,{online:false})));
''')

    def test_recording_prefers_matching_live_line_over_cached_progress(self):
        self.run_node(['frameRecording'], r'''
assert.equal(frameRecording({progress:"recording"},{recording:false,at:1},true),false);
assert.equal(frameRecording({progress:"recording"},{recording:false,at:1},false),false);
assert.equal(frameRecording({progress:"paused"},{recording:true,at:1},true),"live");
assert.equal(frameRecording({progress:"paused"},{recording:true,at:1},false),"loaded");
assert.equal(frameRecording({progress:"recording"},null,false),"loaded");
assert.equal(frameRecording({progress:"recording"},null,true),"loaded");
assert.equal(frameRecording({progress:"paused"},null,false),false);
assert.equal(frameRecording({},null,false),false);
''')

    def test_assignment_date_only_from_a_plausible_stored_timestamp(self):
        self.run_node(['frameAssignmentDate'], r'''
assert.equal(frameAssignmentDate({assigned_at:846720000}),"D846720000");
for(const bad of [0,-1,12,"846720000",1.5,null,undefined,3155760000,NaN,true])assert.equal(frameAssignmentDate({assigned_at:bad}),null,String(bad));
assert.equal(frameAssignmentDate(null),null);
''')

    def test_same_assignment_compares_trimmed_frame_and_epoch_and_new_points(self):
        self.run_node(['frameSameAssignment'], r'''
const preview=(assignment,fresh=0)=>({assignment,new_unknown:fresh});
const current={reference_frame:"ETRS89",reference_frame_epoch:"2010.0"};
assert.equal(frameSameAssignment({reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},preview(current)),true);
assert.equal(frameSameAssignment({reference_frame:"  ETRS89 ",reference_frame_epoch:" 2010.0"},preview(current)),true);
assert.equal(frameSameAssignment({reference_frame:"ETRS89",reference_frame_epoch:""},preview({reference_frame:"ETRS89",reference_frame_epoch:null})),true);
assert.equal(frameSameAssignment({reference_frame:"ETRS89"},preview({reference_frame:"ETRS89"})),true);
assert.equal(frameSameAssignment({reference_frame:"ETRS89",reference_frame_epoch:"2020.0"},preview(current)),false);
assert.equal(frameSameAssignment({reference_frame:"ITRF2014",reference_frame_epoch:"2010.0"},preview(current)),false);
assert.equal(frameSameAssignment({reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},preview(current,2)),false);
assert.equal(frameSameAssignment({reference_frame:"ETRS89",reference_frame_epoch:"2010.0"},preview(null)),false);
assert.equal(frameSameAssignment({reference_frame:"",reference_frame_epoch:""},{}),false);
''')

    def test_uncertain_write_classification(self):
        self.run_node(['frameWriteUncertain'], r'''
const timeout=Object.assign(new Error("Request timed out"),{name:"TimeoutError"});
for(const error of [timeout,new TypeError("Failed to fetch"),Object.assign(new Error("x"),{status:500}),Object.assign(new Error("x"),{status:502})])assert.equal(frameWriteUncertain(error),true,String(error.status));
for(const status of [409,503,400,403])assert.equal(frameWriteUncertain(Object.assign(new Error("x"),{status})),false,String(status));
''')


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectViewModels(unittest.TestCase):
    def run_node(self, names, body, sources=()):
        source = (ROOT/'src/70-project-detail.js').read_text()
        declarations = [declaration(name, prefix) for name, prefix in sources]
        for name in names:
            start = re.search(r'^(?:async )?function '+re.escape(name)+r'\(', source, re.M).start()
            following = re.search(r'^(?:async )?function \w+\(', source[start+1:], re.M)
            declarations.append(source[start:start+1+following.start()] if following else source[start:])
        program = "const assert=require('assert');\n"+'\n'.join(declarations)+'\n'+body
        result = subprocess.run([NODE, '-e', program], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def run_chrome(self, body):
        # The binding that keeps the controls of a page instance (let projectChromeOwner) stands between the two functions.
        self.run_node(['projectExportAction', 'projectChrome'], body)

    def test_updated_date_uses_actual_firmware_epoch_and_never_browser_time(self):
        # The counts line through the real dictionary: the date in the language's form (#111), from the firmware's
        # 2000 epoch only.
        # const quantity= is part of the harness (plan #116 E2: the export sheet's scope uses it).
        sources = declaration('70-project-detail.js', 'function projectMetadata(')
        out = run_frame_harness(self, r'''
Date.now=()=>{throw Error("Browser time must not invent a project date");};
const counts={line_count:1,point_count:2},shown={};
for(const language of ["en","de"]){RtkI18n.setLanguage(language);const none=RtkI18n.dictionaries[language]["project.updated"].replace("{date}","\u2014");
 shown[language]=[projectMetadata({...counts,updated_at:846720000}),RtkI18n.dictionaries[language]["project.updated"]];
 for(const value of [null,undefined,"846720000",-1,0,NaN,Infinity])assert.ok(projectMetadata({...counts,updated_at:value}).endsWith(none),language+" "+String(value));
 assert.ok(projectMetadata({...counts,created_at:846720000}).endsWith(none),language+": only updated_at counts");}
console.log(JSON.stringify(shown));
''', extra=sources)
        shown = json.loads(out)
        self.assertTrue(shown['en'][0].endswith(shown['en'][1].replace('{date}', '2026-10-31')), shown['en'])
        self.assertTrue(shown['de'][0].endswith(shown['de'][1].replace('{date}', '31.10.2026')), shown['de'])
        self.assertNotIn('toISOString', (ROOT/'src/70-project-detail.js').read_text())

    def test_line_sheet_facts_show_only_known_values(self):
        # #117 E4 (S40a): the line sheet's figures in their order through the real dictionary; a duration only from two
        # safe device times in order; the length through fmt, the point count through capacityNumber.
        fragment = json.loads(re.fullmatch(r'\s*extendDictionaries\((\{.*\})\);\s*', (ROOT/'i18n/70-project.js').read_text().split('\n', 1)[1], re.S).group(1))
        for key in ('project.line_length', 'project.line_duration'):
            self.assertTrue(fragment['en'].get(key) and fragment['de'].get(key), key)
        sources = '\n'.join((declaration('10-core.js', 'const fmt='), declaration('70-project-detail.js', 'function lineSheetFacts(')))
        out = run_frame_harness(self, r'''
const full={vertex_count:12345,length_m:24472.83,created_at:846720000,finished_at:846720000+3*3600+7*60+59,quality_accepted_count:12000,quality_total_count:12345},shown={};
const inputs=Object.freeze(JSON.parse(JSON.stringify(full)));
for(const language of ["en","de"]){RtkI18n.setLanguage(language);const words=RtkI18n.dictionaries[language],legacy=text=>language==="de"?V2_DE[text]:text;
 const labels=[legacy("Recorded vertices"),words["project.line_length"],words["project.line_duration"],legacy("Accepted quality")];
 assert.deepStrictEqual(lineSheetFacts(full).map(row=>row.label),labels,language+": four rows in order");
 assert.deepStrictEqual(lineSheetFacts(inputs).map(row=>row.value),lineSheetFacts(full).map(row=>row.value),language+": the input stays as it was");
 const without=labels.filter((_,index)=>index!==2);
 for(const [name,changed] of [["open",{finished_at:null}],["missing",{finished_at:undefined}],["reversed",{finished_at:full.created_at-1}],["zero start",{created_at:0}],["text",{finished_at:String(full.finished_at)}],["fraction",{finished_at:full.finished_at+.5}],["unsafe",{finished_at:2**53}]])
  assert.deepStrictEqual(lineSheetFacts({...full,...changed}).map(row=>row.label),without,language+": "+name+" has no duration");
 shown[language]={full:lineSheetFacts(full).map(row=>row.value),same:lineSheetFacts({...full,finished_at:full.created_at})[2].value};}
console.log(JSON.stringify(shown));
''', extra=sources)
        shown = json.loads(out)
        self.assertEqual(shown['en']['full'], ['12,345', '24472.8 m', '3 h 07 min', '12000 / 12345'])
        self.assertEqual(shown['de']['full'], ['12.345', '24472,8 m', '3 h 07 min', '12000 / 12345'])
        self.assertEqual(shown['en']['same'], '0 h 00 min')

    def test_line_state_text_translates_every_device_state(self):
        # #117 follow-up: the line row's state tag and the line sheet's subtitle show one translated wording for every
        # line state the firmware sends (tracking/validation.py: recording, paused, finished); anything else is "—".
        detail = (ROOT/'src/70-project-detail.js').read_text()
        self.assertIn('h("span",{class:"state-tag",textRaw:lineStateText(line.state)})', detail)
        self.assertIn('${deviceDateText(r.created_at)} · ${lineStateText(r.state)}', detail)
        sources = declaration('70-project-detail.js', 'function lineStateText(')
        out = run_frame_harness(self, r'''
const shown={};
for(const language of ["en","de"]){RtkI18n.setLanguage(language);
 shown[language]=["recording","paused","finished"].map(lineStateText);
 for(const value of [undefined,null,"","aborted","Finished","constructor","toString",1,{}])assert.equal(lineStateText(value),"—",language+" "+String(value));}
console.log(JSON.stringify(shown));
''', extra=sources)
        shown = json.loads(out)
        self.assertEqual(shown['en'], ['running', 'paused', 'finished'])
        self.assertEqual(shown['de'], ['l\u00e4uft', 'pausiert', 'abgeschlossen'])

    def test_project_tab_follows_the_route_focus_once_then_the_saved_tab(self):
        self.run_node(['projectTabFor'], '''
const route=focus=>({params:{id:"p1",focus}});
assert.equal(projectTabFor(route("points"),{tab:"lines"},true),"points");
assert.equal(projectTabFor(route("points"),{tab:"lines"},false),"lines");
assert.equal(projectTabFor(route("points"),{},false),"lines");
assert.equal(projectTabFor(route("stakeout"),{tab:"lines"},true),"stakeout");
assert.equal(projectTabFor(route("lines"),{tab:"points"},true),"lines");
// #113 A2: the import bookmark lands on the stakeout tab (it opens the import sheet there), once.
assert.equal(projectTabFor(route("import"),{tab:"points"},true),"stakeout");
assert.equal(projectTabFor(route("import"),{},true),"stakeout");
assert.equal(projectTabFor(route("import"),{tab:"points"},false),"points");
assert.equal(projectTabFor(route(undefined),{tab:"stakeout"},true),"stakeout");
for(const saved of [null,undefined,{},{tab:"nonsense"},{tab:"import"},{tab:"toString"}])for(const fresh of [true,false])assert.equal(projectTabFor(route("nonsense"),saved,fresh),"lines");
assert.equal(projectTabFor({params:{}},null,false),"lines");
''')

    def test_stakeout_panel_uses_mount_project_targets_when_present(self):
        # #113 A1: the bridge row to the old overview is gone; without the lane the panel stays empty.
        sources = declaration('70-project-detail.js', 'function projectStakeoutPanel(')
        self.assertNotIn('stakeoutPath', sources)
        run_frame_harness(self, r'''
const panel=h("section"),project={id:"p 1/#",name:"Synthetic"},tracking={projects:[project]},signal=activeController.signal;
projectStakeoutPanel(panel,project,tracking,signal);
assert.equal(panel.children.length,0,"no bridge row");
globalThis.mountProjectTargets=(...args)=>{calls.push(args);};const calls=[],host=h("section");
projectStakeoutPanel(host,project,tracking,signal);
assert.equal(calls.length,1);assert.deepEqual(calls[0].map((value,index)=>value===[host,project,tracking,signal][index]),[true,true,true,true]);
assert.equal(host.children.length,0,"the lane of #113 fills its own panel");
''', extra=sources)

    CHROME_STUBS = r'''
const calls=[],opened=[],activated=[];
const shell={setHeader:options=>{calls.push(["header",options]);return true;},setActionBar:(nodes,layout,signal)=>{calls.push(["bar",nodes,layout,signal]);}};
const ui={button:(kind,options)=>{const button={kind,options:Object.assign({},options),dataset:{},update(next){Object.assign(button.options,next);}};return button;}};
const shown=[],showError=error=>{shown.push(error);},titleNode={textContent:""},$=id=>{assert.equal(id,"view-title");return titleNode;};
const tr=(key,fallback)=>key,localText=text=>"L:"+text,currentRoute=()=>({view:"project",page:"project",params:{id:"p1"}});
const routeParent=route=>({href:"/#"+route.page+"s",title:"Projects"}),routeTitle=view=>"T:"+view;
let sheetResult=Promise.resolve();const openProjectSheet=(...args)=>{opened.push(args);return sheetResult;},activateProject=(...args)=>{activated.push(args);};
const project={id:"p1",name:"Survey"},controller=new AbortController(),signal=controller.signal;
'''

    def test_project_chrome_sets_one_header_action_and_one_primary(self):
        self.run_chrome(self.CHROME_STUBS + r'''
projectChrome(project,{active_project_id:"p2"},signal);
assert.deepEqual(calls.map(call=>call[0]),["header","bar"]);
let header=calls[0][1];assert.equal(header.kind,"sub");assert.equal(header.title,"Survey");assert.equal(header.context,"Projects");assert.equal(header.back.href,"/#projects");
assert.equal(header.action.dataset.action,"project-export");assert.equal(header.action.kind,"secondary");assert.equal(header.signal,signal);
let bar=calls[1];assert.equal(bar[1].kind,"primary");assert.equal(bar[1].options.label,"L:Activate for measurement");assert.equal(bar[1].options.signal,signal);assert.equal(bar[2],"single");assert.equal(bar[3],signal);
bar[1].options.onActivate();assert.equal(activated.length,1);assert.equal(activated[0][0],project);assert.equal(activated[0][1],signal);
// The same page instance again with the same state: nothing is handed to the shell a second time (no node is re-inserted).
const exportButton=header.action,activate=bar[1];calls.length=0;projectChrome(project,{active_project_id:"p2"},signal);assert.deepEqual(calls,[]);
// A new name for the same instance: the title is written in place; the shell is not asked to set the header again, which
// would take the export button out of the document and put it back.
calls.length=0;projectChrome({id:"p1",name:"Renamed"},{active_project_id:"p2"},signal);assert.deepEqual(calls,[]);assert.equal(titleNode.textContent,"Renamed");
activate.options.onActivate();assert.equal(activated[1][0].name,"Renamed","the kept button acts on the fresh project");
// The project became active: the bar is emptied, the header is left alone.
calls.length=0;projectChrome({id:"p1",name:"Renamed"},{active_project_id:"p1"},signal);assert.deepEqual(calls,[["bar",null,"single",signal]]);
// A project that is gone: the page title, the way back, no export and no primary action.
calls.length=0;projectChrome(null,null,signal);header=calls[0][1];assert.equal(header.title,"T:project");assert.equal(header.back.href,"/#projects");assert.ok(!header.action);assert.equal(header.signal,signal);
assert.equal(calls.length,1,"the bar was empty already");
// An instance that ended writes no title.
const ended=new AbortController();projectChrome(project,{active_project_id:"p1"},ended.signal);ended.abort();titleNode.textContent="other page";projectChrome({id:"p1",name:"Late"},{active_project_id:"p1"},ended.signal);assert.equal(titleNode.textContent,"other page");
// Another page instance gets its own controls; the active project has no primary action at all.
const next=new AbortController().signal;calls.length=0;projectChrome(project,{active_project_id:"p1"},next);assert.notEqual(calls[0][1].action,exportButton);assert.equal(calls[0][1].action.dataset.action,"project-export");assert.deepEqual(calls[1].slice(1),[null,"single",next]);
''')

    def test_export_action_opens_the_shared_sheet_with_the_route_signal(self):
        self.run_chrome(self.CHROME_STUBS + r'''
const tracking={active_project_id:"p2"},button=projectExportAction(project,tracking,signal);
assert.equal(button.options.label,"project.export");assert.equal(button.options.signal,signal);
// The sheet's promise is not handed to the button: it would show "Working", stay disabled and grow the header for as
// long as the sheet is open, and the focus could not return to it. A rejection of the sheet (a refused project action)
// is consumed and shown.
assert.equal(button.options.onActivate(),undefined);assert.equal(opened.length,1);
const refused=new Error("refused");sheetResult=Promise.reject(refused);button.options.onActivate();sheetResult=Promise.resolve();opened.length=1;
setImmediate(()=>{try{assert.deepEqual(shown,[refused]);}catch(error){console.error(error);process.exitCode=1;}});
assert.deepEqual(opened[0].map((value,index)=>value===[project,tracking,"export",signal][index]),[true,true,true,true]);
// The header takes the button of projectExportAction: activating it is the same delegation.
projectChrome(project,tracking,signal);calls[0][1].action.options.onActivate();assert.equal(opened.length,2);
assert.deepEqual(opened[1].map((value,index)=>value===[project,tracking,"export",signal][index]),[true,true,true,true]);
''')

    def test_activation_with_a_replaced_route_owner_never_writes(self):
        self.run_node(['projectActiveName', 'activateProject'], r'''
let activeController=new AbortController(),leavingDocument=false,route={path:"projects/p1"},writes=[],renders=0,success=0,errors=0,hold=null,reactivationRun=null;
const currentRoute=()=>route,tr=(k,f)=>f,addEventListener=()=>{},applyTrackingMutation=result=>result;
const api={post:(path,body)=>{writes.push(body);return hold?hold.promise:Promise.resolve({});}},forgetTrackingCache=()=>{},showSuccess=()=>success++,showError=()=>errors++,renderRoute=()=>renders++;
const deferred=()=>{const gate={};gate.promise=new Promise((resolve,reject)=>{gate.resolve=resolve;gate.reject=reject;});return gate;};
const project={id:"p1",name:"Survey"},tracking={active_project_id:"p2",projects:[project,{id:"p2",name:"Other"}]};
assert.equal(projectActiveName(tracking),"Other");assert.equal(projectActiveName({active_project_id:"missing",projects:[]}),"name unavailable");assert.equal(projectActiveName({active_project_id:null,projects:[]}),"none");
(async()=>{
 // A retired, an aborted, a leaving and a re-routed owner send nothing.
 const retired=activeController.signal;activeController=new AbortController();await activateProject(project,retired);assert.deepEqual(writes,[]);
 const aborted=activeController.signal;activeController.abort();await activateProject(project,aborted);assert.deepEqual(writes,[]);
 activeController=new AbortController();leavingDocument=true;await activateProject(project,activeController.signal);assert.deepEqual(writes,[]);leavingDocument=false;
 route={path:"projects/p2"};const elsewhere=activateProject(project,activeController.signal);route={path:"projects/p1"};await elsewhere;assert.deepEqual(writes,[{action:"select_project",project_id:"p1"}],"the path is the one at the tap");
 assert.deepEqual([success,renders],[1,0],"sent from the page shown at the tap; that page is gone, so nothing is rebuilt");
 // The live owner: one write, one success, one rebuild.
 writes=[];success=0;await activateProject(project,activeController.signal);assert.deepEqual(writes,[{action:"select_project",project_id:"p1"}]);assert.deepEqual([success,renders,errors],[1,1,0]);
 // The owner is replaced while the write is pending: sent and reported, no rebuild; a failure there is not shown.
 for(const outcome of ["accepted","refused"]){
  writes=[];success=0;renders=0;errors=0;hold=deferred();const run=activateProject(project,activeController.signal);activeController=new AbortController();
  if(outcome==="accepted")hold.resolve({});else hold.reject(new Error("refused"));hold=null;await run;
  assert.equal(writes.length,1,outcome);assert.deepEqual([success,renders,errors],[outcome==="accepted"?1:0,0,0],outcome);}
 // A failure on the live page is shown once.
 writes=[];hold=deferred();const failing=activateProject(project,activeController.signal);hold.reject(new Error("refused"));hold=null;await failing;assert.deepEqual([success,renders,errors],[0,0,1]);
})().catch(error=>{console.error(error);process.exitCode=1;});
''', sources=[('60-projects.js', prefix) for prefix in CHOICE_OWNER])


# Fix round 1 of #116 E2 (R-222, finding 1): rename and delete with the production modal, its history wait and the W0
# transport. The page's life exists before the confirmation opens: a pagehide while the closed sheet still waits for its
# history entry ends that life, and the confirmed values that arrive afterwards send nothing.
PROJECT_ACTION_LIFE = r'''
const fireWindow=type=>(windowListeners[type]||[]).slice().forEach(fn=>fn({type}));
const project={id:"p1",name:"Synthetic project",feature_count:3};
device=entry=>entry.path==="/api/session"?respond(200,{csrf_token:"csrf-life"}):entry.method==="GET"?respond(200,{projects:[]}):respond(200,{ok:true});
'''


def project_action_life_sources():
    parts = ['const setConnection=()=>{};'] + [declaration('60-projects.js', prefix) for prefix in ('function pageLife(', 'async function reconcileTrackingWrite(')]
    parts.append(declaration('70-project-detail.js', 'function returnToProjects('))
    for name in ('renameProject', 'deleteProject'):
        parts.append(declaration('70-project-detail.js', 'async function ' + name + '(').replace(
            'async function ' + name + '(', 'async function real' + name[0].upper() + name[1:] + '(', 1))
    return '\n'.join(parts)


@unittest.skipUnless(NODE, 'Node unavailable')
class ProjectActionPageLife(unittest.TestCase):
    def test_pagehide_while_the_sheet_settles_sends_nothing(self):
        run_frame_harness(self, FRAME_DEVICE + PROJECT_ACTION_LIFE + r'''
const late=[];
for(const [action,run,values] of [["rename_project",()=>realRenameProject(project),{name:"Renamed"}],
                                  ["delete_project",()=>realDeleteProject(project),{confirm:project.name}]]){
 location.hash="#projects/p1";activeController=new AbortController();const hashBefore=location.hash,rendersBefore=renders;
 const done=run();await settle();assert.ok(sheetNow(),action+": the confirmation is open");
 historyHold=true;await submit(values);assert.equal(sheetNow(),null,action+": closed, history held");
 fireWindow("pagehide");historyHold=false;releaseBacks();await done;await settle();
 late.push([action,posts(action).length,location.hash===hashBefore&&renders===rendersBefore]);
}
// No write, no navigation and no rebuild after pagehide.
assert.deepEqual(late,[["rename_project",0,true],["delete_project",0,true]]);
// The same sequence without pagehide sends exactly one write each (the test reaches the write).
for(const [action,run,values] of [["rename_project",()=>realRenameProject(project),{name:"Renamed"}],
                                  ["delete_project",()=>realDeleteProject(project),{confirm:project.name}]]){
 location.hash="#projects/p1";activeController=new AbortController();
 const done=run();await settle();historyHold=true;await submit(values);historyHold=false;releaseBacks();await done;await settle();
 assert.equal(posts(action).length,1,action+": one write on a live page");
}
''', project_action_life_sources())


if __name__ == '__main__':
    unittest.main()
