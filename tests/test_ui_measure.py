# SPDX-License-Identifier: AGPL-3.0-only
"""Measure presentation consumes the server gate and immutable stored quality."""
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

from source_pins import assert_function_pins
from ui_fixtures import NODE, app_function_source

ROOT = Path(__file__).resolve().parents[1]

# The W0 transport straight from app.js (`let csrfToken=` up to `const apiJsonBase=`) plus the real capture and
# tracking-write functions; everything around them is a recording stub. `boot()` gives a fresh scope per scenario.
WRITE_HARNESS = r'''
const app=require("fs").readFileSync("app.js","utf8");
const start=app.indexOf("\nlet csrfToken="),end=app.indexOf("\nconst apiJsonBase=");
if(!(start>0&&end>start))throw new Error("transport region missing");
const region=app.slice(start+1,end);
const ticks=async n=>{for(let i=0;i<n;i++)await null;};
function boot(){
  const calls=[];
  const fetch=(path,options)=>new Promise((resolve,reject)=>{const call={path,method:options.method||"GET"};calls.push(call);
    options.signal.addEventListener("abort",()=>reject(new DOMException("aborted","AbortError")),{once:true});
    call.answer=(status,payload)=>resolve(new Response(JSON.stringify(payload),{status,headers:{"Content-Type":"application/json"}}));});
  const text=region+"\n"+FUNCTIONS+`
let captureRun=null,reactivationRun=null,statusRefs=null,refreshFrameNotice=null;const feedback=[],verify=[];
const CAPTURE_TAGGED=Object.freeze(["add_vertex","add_asset","start_line"]),FEEDBACK_SUCCESS_MS=1,MEASURE_ROUTE="/measure";
const store={state:{live:{active_project:{id:"P1"},revision:50}},sets:0,set(patch){this.sets+=1;Object.assign(this.state,patch);}};
const captureLocked=()=>Boolean(captureRun),newRequestId=()=>"r-own",applyCaptureLock=()=>{},refreshCaptureBar=()=>{};
const showFeedback=spec=>feedback.push(["show",spec.key,spec.kind,spec.text]),dismissFeedback=key=>feedback.push(["dismiss",key]);
const verifyCapture=async id=>{verify.push(id);return{state:"unknown"};},adoptCheckedLive=()=>{},capturedPointSpec=()=>({});
const unclearSpec=()=>({kind:"warn",text:"unclear"}),rejectionInfo=error=>({text:String(error.message)}),undoChangedSpec=async()=>({});
const invalidateLive=()=>{},updateGlobalStatus=()=>{},currentRoute=()=>({path:"/elsewhere"}),updateStatus=()=>{};
return {api,captureAction,trackingAction,store,feedback,verify,run:()=>captureRun};`;
  return Object.assign(new Function("fetch","setTimeout","clearTimeout","tr","restartHoldActive","location","main","modal","releaseDirtyGuard",text)(
    fetch,()=>({}),()=>{},(key,fallback)=>key,()=>false,{hash:"#/measure",replace(){}},{querySelector:()=>null},null,()=>{}),{calls});
}
'''


def run_write_harness(body):
    functions = "\n".join(app_function_source(prefix) for prefix in (
        'function captureFailure(', 'async function captureAction(', 'async function trackingAction(',
        'function applyTrackingMutation('))
    script = "const FUNCTIONS=" + json.dumps(functions) + ";\n" + WRITE_HARNESS + \
        "\n(async()=>{\n" + body + "\n})().then(out=>console.log(JSON.stringify(out)),error=>{console.error(error&&error.stack||String(error));process.exit(1);});\n"
    run = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    if run.returncode != 0:
        raise AssertionError(run.stderr[-2000:])
    return json.loads(run.stdout)


class MeasureContracts(unittest.TestCase):
    def test_stored_quality_never_uses_live_or_substitutes_unknown_values(self):
        code = app_function_source('function measureStoredQuality(')
        script = code + r'''
const decode=quality=>measureStoredQuality({quality});
const results=[decode({f:4,h:.012,v:.034,n:5,r:4,a:true}),
 decode({f:4,h:9,v:9,n:5,r:4,a:false,x:31}),decode({}),
 decode({fix_quality:5,h_sigma_m:.123,v_sigma_m:.234,samples:1,rtk_fixed_samples:0,accepted:false}),
 decode({f:'4',h:NaN,v:-1,n:true,r:null,a:'yes'}),
 decode({f:4,h:.1,v:.2,n:5,r:5,a:true,x:'bad'}),
 decode({f:4,h:.1,v:.2,n:1.5,r:0.5,a:true})];
console.log(JSON.stringify(results));
'''
        result = json.loads(subprocess.check_output([NODE, '-e', script], text=True))
        self.assertEqual(result[0], dict(f=4, h=.012, v=.034, n=5, r=4, accepted=True))
        self.assertEqual(result[1], dict(f=None, h=None, v=None, n=None, r=None, accepted=False))
        self.assertEqual(result[2], dict(f=None, h=None, v=None, n=None, r=None, accepted=None))
        self.assertEqual(result[3], dict(f=5, h=.123, v=.234, n=1, r=0, accepted=False))
        self.assertEqual(result[4], result[2])
        self.assertEqual(result[5], result[2])
        self.assertEqual(result[6], dict(f=4, h=.1, v=.2, n=None, r=None, accepted=True))
        self.assertNotIn('current_fix', code)
        self.assertNotIn('store.', code)

    def test_transport_gate_and_commands_keep_approved_sources(self):
        # Build-owned source changes cannot silently replace protected gate/transport logic.
        expected=json.loads((ROOT/'tests/fixtures/m3_measure_protected.json').read_text())
        # Protected declarations are pinned one by one; presentation in the same files is free (#110/#112).
        assert_function_pins(self,expected)
        for prefix,digest in expected['functions'].items():
            actual=app_function_source(prefix)
            for replacement in expected.get('owned_presentation_substitutions',{}).get(prefix,[]):
                self.assertEqual(actual.count(replacement['current']),1,prefix)
                actual=actual.replace(replacement['current'],replacement['baseline'],1)
            self.assertEqual(hashlib.sha256(actual.encode()).hexdigest(),digest,prefix)
        source=(ROOT/'src/50-status.js').read_text()
        for function in ('refreshStatusDetails','gateRows','gateHeadline','metricStates',
                         'measureActionModel','undoCaptured','addVertex','lineState'):
            self.assertIn('function '+function+'(',source)
        for action in ('start_line','add_asset','add_vertex','cancel_measurement'):
            self.assertIn('"'+action+'"',source)

    def test_capture_origin_is_explicit_and_background_replay_cannot_inherit_it(self):
        code = "\n".join(app_function_source(prefix) for prefix in (
            'function feedbackUpsert(', 'function showFeedback(', 'function measureCaptureObserved('))
        script = r'''
const measureCaptureOrigins=new WeakMap(),statusRefs={activation:{kind:'add_asset',project:'p1'}},trace=[];
let feedbackItems=[];Date.now=()=>123;
const region={set textContent(value){trace.push(['announce',value]);}},$=()=>region,localText=value=>value;
function renderFeedback(){trace.push(['render',feedbackItems.at(-1).text]);}
''' + code + r'''
const origin={kind:'add_asset',projectId:'p1',requestId:'r-actual'},spec={key:'capture',kind:'ok',text:'Saved',record:{kind:'asset',feature_id:'a1'}};
showFeedback({key:'capture',kind:'running',text:'Working'},origin);
const key=showFeedback(spec,origin),own=feedbackItems[0],terminal=statusRefs.activation.item;
showFeedback(spec);const replay=feedbackItems[0];
const foreign={...origin,requestId:'r-other'};showFeedback(spec,foreign);
console.log(JSON.stringify({key,sameModel:JSON.stringify(own)===JSON.stringify(replay),fresh:own!==replay,
 own:measureCaptureOrigins.get(own)===origin,replay:measureCaptureOrigins.has(replay),
 terminal:terminal===own&&statusRefs.activation.item===own,run:statusRefs.activation.origin===origin,
 foreign:measureCaptureOrigins.get(feedbackItems[0])===foreign,trace}));
'''
        result=json.loads(subprocess.check_output([NODE,'-e',script],text=True))
        self.assertEqual(result,dict(key='capture',sameModel=True,fresh=True,own=True,
            replay=False,terminal=True,run=True,foreign=True,trace=[
                ['announce','Working'],['render','Working'],['announce','Saved'],['render','Saved'],
                ['announce','Saved'],['render','Saved'],['announce','Saved'],['render','Saved']]))

    def test_capture_write_refused_before_emission_ends_silently(self):
        # Real W0 transport, real captureAction/captureFailure/trackingAction: an owner that ends while the token is
        # fetched sends nothing, and the capture run ends without a result notice (no verify, no "unclear").
        result = run_write_harness(r'''
const out={};
{const env=boot();let alive=true;const fence={get aborted(){return!alive;}};
 const run=env.captureAction("add_vertex","Saving",requestId=>env.trackingAction("add_vertex",{request_id:requestId},undefined,fence),()=>({kind:"ok",text:"Saved"}));
 await ticks(6);alive=false;env.calls[0].answer(200,{csrf_token:"t1"});const value=await run;
 out.silent={value,paths:env.calls.map(call=>call.method+" "+call.path),feedback:env.feedback,verify:env.verify,run:env.run()};}
{const env=boot();
 const value=await env.captureAction("add_vertex","Saving",()=>{throw new Error("network");},()=>({kind:"ok",text:"Saved"}));
 out.unknown={value,feedback:env.feedback,verify:env.verify.length,run:env.run()};}
return out;
''')
        self.assertEqual(result['silent'], dict(value=None, paths=['GET /api/session'],
            feedback=[['show', 'capture', 'running', 'Saving'], ['dismiss', 'capture']], verify=[], run=None))
        self.assertEqual(result['unknown'], dict(value=None, feedback=[
            ['show', 'capture', 'running', 'Saving'], ['show', 'capture', 'running', 'ui.capture_checking'],
            ['show', 'capture', 'warn', 'unclear']], verify=1, run=None))

    def test_retired_replies_adopt_no_delta(self):
        # W16: the reply of a write whose fence is refused at the answer adopts no tracking_live; the caller keeps the
        # result. A fence that holds and a call without a signal adopt the delta as before.
        result = run_write_harness(r'''
const out={};
for(const mode of ["holds","retired","none"]){
  const env=boot();let alive=true;const fence={get aborted(){return!alive;}};
  const pending=env.trackingAction("start_line",{},undefined,mode==="none"?undefined:fence);
  await ticks(6);env.calls[0].answer(200,{csrf_token:"t1"});await ticks(12);
  if(mode==="retired"){alive=false;env.store.state.live={active_project:{id:"P2"},revision:200};}
  env.calls[1].answer(200,{ok:true,tracking_live:{active_project:{id:"P1"},revision:100}});
  const value=await pending;
  out[mode]={value,live:env.store.state.live,sets:env.store.sets,posts:env.calls.map(call=>call.method+" "+call.path)};
}
return out;
''')
        posts = ['GET /api/session', 'POST /api/tracking']
        adopted = dict(value=dict(ok=True), live=dict(active_project=dict(id='P1'), revision=100), sets=1, posts=posts)
        self.assertEqual(result['holds'], adopted)
        self.assertEqual(result['none'], adopted)
        self.assertEqual(result['retired'], dict(value=dict(ok=True),
            live=dict(active_project=dict(id='P2'), revision=200), sets=0, posts=posts))

    def test_native_measure_descriptors_are_import_safe(self):
        script="const m=require('./tests/acceptance/50-measure');console.log(JSON.stringify({live:m.visualStates.map(state=>state.name),pending:m.pendingVisualStates.length}));"
        result=json.loads(subprocess.check_output([NODE,'-e',script],cwd=ROOT,text=True))
        self.assertCountEqual(result['live'],['measure.ready','measure.position-stale'])
        self.assertGreaterEqual(result['pending'],21)
