# SPDX-License-Identifier: AGPL-3.0-only
"""W0: api.write never emits a write after its owner signal ended.

The transport runs under Node straight from the built app.js before its indent strip (tests/app_source.py; from `let csrfToken=` up to the end of the
`api` object) with a scripted fetch. OLD_METHODS is the write/post/put text of the base 294a14a (pinned by
OLD_METHODS_SHA256); the no-signal equality test runs the same scenario against the bundle with those methods
put back.

Two kinds of tests: the behaviour tests (WriteBoundaryWithSignal, WriteBoundaryNotEmittedMark) were red before
the change they prove; the controls (WriteBoundaryControls) pass on the base by design and guard against an
implementation that reaches too far (changed defaults, aborted emitted writes, marks on uncertain outcomes).
"""

import hashlib
import json
import subprocess
import unittest

from app_source import app_js_text_path
from ui_fixtures import NODE, ROOT

OLD_METHODS = (
    '  async write(path,method,payload,contentType="application/json",timeout=15000){return this.request(path,'
    '{method,headers:{"Content-Type":contentType,"X-CSRF-Token":await this.csrf()},body:contentType==='
    '"application/json"&&typeof payload!=="string"?JSON.stringify(payload):payload,timeout});},\n'
    '  async post(path,payload){return(await this.write(path,"POST",payload)).json();},async put(path,payload)'
    '{return(await this.write(path,"PUT",payload)).json();}'
)
# sha256 of the text between "\n  async write(" and "\n};" in `git show 294a14a:app.js` (lines 143-144).
OLD_METHODS_SHA256 = "d62dcbbd9a43b71c45ba67d38d10bd3c2ab3773fb3bce00e1af6dd9eae043b20"
BASE_COMMIT = "294a14a"

HARNESS = r"""
"use strict";
const fs=require("fs"),assert=require("assert");
const app=fs.readFileSync(APP_JS_PATH,"utf8");
const start=app.indexOf("\nlet csrfToken="),end=app.indexOf("\nconst apiJsonBase=");
assert(start>0&&end>start,"transport region missing");
const region=app.slice(start+1,end);
const methodsStart=region.indexOf("\n  async write("),methodsEnd=region.lastIndexOf("\n};");
assert(methodsStart>0&&methodsEnd>methodsStart,"write methods missing");
const oldRegion=region.slice(0,methodsStart+1)+OLD_METHODS+region.slice(methodsEnd);
function boot(text){
  const log=[],calls=[];
  const fetch=(path,options)=>{
    const call={path,method:options.method||"GET",signal:options.signal};
    const keys=Object.keys(options).filter(key=>key!=="signal").sort();
    calls.push(call);
    // Like fetch: an aborted request (its own deadline or a request-level abort) rejects.
    const rejectOnAbort=new Promise((_,reject)=>options.signal.addEventListener("abort",()=>reject(new DOMException("The operation was aborted.","AbortError")),{once:true}));
    log.push(["fetch",call.method,path,options.headers?Object.assign({},options.headers):null,options.body,
      options.timeout===undefined?"undefined":options.timeout,options.userAction===undefined?"undefined":options.userAction,keys]);
    return Promise.race([rejectOnAbort,new Promise((resolve,reject)=>{
      call.answer=(status,payload)=>resolve(new Response(JSON.stringify(payload),{status,headers:{"Content-Type":"application/json"}}));
      call.raw=(status,text)=>resolve(new Response(text,{status}));
      call.fail=error=>reject(error);
    })]);
  };
  const timers=[],timeout=(fn,ms)=>{log.push(["timer",ms]);const timer={fn,ms};timers.push(timer);return timer;};
  const location={hash:"#/w0",replace(target){log.push(["redirect",target]);}};
  const env=new Function("fetch","setTimeout","clearTimeout","tr","restartHoldActive","location","main","modal","releaseDirtyGuard",
    text+"\nreturn {api,token:()=>csrfToken};")(fetch,timeout,()=>{},key=>key,()=>false,location,{querySelector:()=>null},null,()=>{});
  return Object.assign(env,{log,calls,timers});
}
const shape=error=>({name:error&&error.name,message:error&&error.message,status:error&&error.status,code:error&&error.code,
  reasons:error&&error.reasons,path:error&&error.path,cls:error&&error.constructor&&error.constructor.name,
  notEmitted:error&&Object.prototype.hasOwnProperty.call(error,"notEmitted")?error.notEmitted:"absent"});
function track(env,promise,label){
  const box={state:"pending"};
  promise.then(value=>{box.state="ok";box.value=value;env.log.push([label,"ok",value]);},
    error=>{box.state="error";box.error=shape(error);env.log.push([label,"error",box.error]);});
  return box;
}
// Microtask turns; the fetch count after each one goes to the log, so a changed emission time shows.
async function ticks(env,n){const seen=[];for(let i=0;i<n;i++){await null;seen.push(env.calls.length);}env.log.push(["ticks",seen]);}
const last=env=>env.calls[env.calls.length-1];
const aborted=()=>{const c=new AbortController();c.abort();return c.signal;};
// The rejection of a write that was never emitted: the transport's abort error plus notEmitted:true.
const ABORT={name:"AbortError",message:"Request cancelled",status:undefined,code:undefined,reasons:undefined,path:undefined,cls:"Error",notEmitted:true};
"""


def run_node(body):
    if NODE is None:
        raise unittest.SkipTest("node is unavailable")
    script = "const OLD_METHODS=" + json.dumps(OLD_METHODS) + ";\nconst APP_JS_PATH=" + json.dumps(app_js_text_path()) + \
        ";\n" + HARNESS + \
        "\n(async()=>{\n" + body + "\n})().then(()=>console.log('W0 PASS'),error=>{console.error(error&&error.stack||String(error));process.exit(1);});\n"
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    if run.returncode != 0 or "W0 PASS" not in run.stdout:
        raise AssertionError(run.stderr or run.stdout)


class WriteBoundaryWithSignal(unittest.TestCase):
    """Behaviour, each red before its change: an owner that ended before emission gets nothing sent."""

    def test_signal_aborted_before_the_call_requests_nothing(self):
        run_node(r"""
for(const cached of [false,true]){
  const env=boot(region);
  if(cached){track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
    last(env).answer(200,{});await ticks(env,12);}
  const before=env.calls.length,logBefore=env.log.length;
  const calls=[track(env,env.api.post("/api/reboot",{apply_id:"a"},{signal:aborted()}),"post"),
    track(env,env.api.put("/api/config",{},{signal:aborted()}),"put"),
    track(env,env.api.write("/api/tracking","POST",{},"application/json",120000,aborted()),"write")];
  await ticks(env,20);
  assert.equal(env.calls.length,before,"no request at all (cached="+cached+")");
  assert.deepStrictEqual(env.log.slice(logBefore).filter(row=>row[0]==="timer"),[],"no deadline started");
  for(const box of calls)assert.deepStrictEqual(box.error,ABORT);
}
""")

    def test_abort_during_held_csrf_fetch_emits_no_write_and_keeps_the_token(self):
        run_node(r"""
for(const how of ["post","put","write"]){
  const env=boot(region),owner=new AbortController();
  const promise=how==="post"?env.api.post("/api/reboot",{apply_id:"a"},{signal:owner.signal}):how==="put"?env.api.put("/api/config",{},{signal:owner.signal})
    :env.api.write("/api/tracking","POST",{},"application/json",120000,owner.signal);
  const box=track(env,promise,how);
  await ticks(env,6);assert.equal(env.calls.length,1);assert.equal(env.calls[0].path,"/api/session");
  assert.equal(env.calls[0].signal.aborted,false);
  owner.abort();await ticks(env,6);
  assert.equal(env.calls[0].signal.aborted,false,"the token request itself is not cancelled");
  env.calls[0].answer(200,{csrf_token:"t1"});await ticks(env,20);
  assert.equal(env.calls.length,1,how+": no write after the owner ended");
  assert.deepStrictEqual(box.error,ABORT);
  assert.equal(env.token(),"t1","the token that arrived stays cached");
  track(env,env.api.post("/api/next",{}),"next");await ticks(env,6);
  assert.equal(env.calls.length,2);assert.equal(last(env).path,"/api/next");
}
""")

    def test_csrf_answer_then_abort_in_the_same_turn_emits_no_write(self):
        run_node(r"""
const env=boot(region),owner=new AbortController();
const box=track(env,env.api.post("/api/config/apply",{apply_id:"a"},{signal:owner.signal}),"apply");
await ticks(env,6);assert.equal(env.calls.length,1);
env.calls[0].answer(200,{csrf_token:"t1"});owner.abort();
await ticks(env,20);
assert.equal(env.calls.length,1,"the token arrived, but the owner ended before the write was emitted");
assert.deepStrictEqual(box.error,ABORT);assert.equal(env.token(),"t1");
""")

    def test_owner_ending_in_the_last_turn_before_emission_sends_nothing(self):
        run_node(r"""
const seed=async env=>{track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
  last(env).answer(200,{});await ticks(env,12);};
for(const cached of [false,true]){
  const env=boot(region);if(cached)await seed(env);
  // Synchronously after the call (cached token) or in the turn of the token answer.
  const owner=new AbortController(),before=env.calls.length;
  const early=track(env,env.api.post("/api/reboot",{apply_id:"a"},{signal:owner.signal}),"early");
  if(cached)owner.abort();else{await ticks(env,6);assert.equal(last(env).path,"/api/session");last(env).answer(200,{csrf_token:"t1"});owner.abort();}
  await ticks(env,20);
  assert.equal(env.calls.length,before+(cached?0:1),"ended before emission: no write (cached="+cached+")");
  assert.deepStrictEqual(early.error,ABORT);
}
""")

    def test_owner_ending_during_payload_serialisation_sends_nothing(self):
        run_node(r"""
const seed=async env=>{track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
  last(env).answer(200,{});await ticks(env,12);};
// The payload's own code ends the owner while the body is built (toJSON, a getter): still nothing is sent.
const payloads={toJSON:owner=>({toJSON(){owner.abort();return {value:1};}}),
  getter:owner=>({get value(){owner.abort();return 1;}})};
for(const cached of [false,true])for(const [kind,make] of Object.entries(payloads))for(const how of ["post","put","write"]){
  const env=boot(region);if(cached)await seed(env);
  const owner=new AbortController(),payload=make(owner),before=env.calls.length;
  const promise=how==="post"?env.api.post("/api/reboot",payload,{signal:owner.signal}):how==="put"?env.api.put("/api/config",payload,{signal:owner.signal})
    :env.api.write("/api/tracking","POST",payload,"application/json",120000,owner.signal);
  const box=track(env,promise,kind);
  if(!cached){await ticks(env,6);assert.equal(last(env).path,"/api/session");last(env).answer(200,{csrf_token:"t1"});}
  await ticks(env,20);
  const label=kind+"/"+how+" cached="+cached;
  assert.equal(owner.signal.aborted,true,label+": the payload was serialised");
  assert.equal(env.calls.length,before+(cached?0:1),label+": no write");
  assert.deepStrictEqual(box.error,ABORT,label);
}
""")

    def test_abort_then_token_failure_rejects_as_not_emitted(self):
        run_node(r"""
const env=boot(region),owner=new AbortController();
const box=track(env,env.api.post("/api/reboot",{},{signal:owner.signal}),"abort-then-fail");
await ticks(env,6);owner.abort();await ticks(env,4);env.calls[0].fail(new TypeError("Failed to fetch"));await ticks(env,20);
assert.equal(env.calls.length,1);assert.deepStrictEqual(box.error,ABORT);
""")

    def test_owner_ending_during_the_token_refetch_after_a_403_sends_nothing(self):
        run_node(r"""
const seed=async env=>{track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
  last(env).answer(200,{});await ticks(env,12);};
const env=boot(region);await seed(env);
track(env,env.api.put("/api/field-setup",{a:3},{signal:new AbortController().signal}),"refused");await ticks(env,6);last(env).answer(403,{});await ticks(env,14);
assert.equal(env.token(),null);
const ending=new AbortController(),count=env.calls.length;
const ended=track(env,env.api.put("/api/field-setup",{a:4},{signal:ending.signal}),"ended");await ticks(env,6);
assert.equal(last(env).path,"/api/session");ending.abort();last(env).answer(200,{csrf_token:"t3"});await ticks(env,20);
assert.equal(env.calls.length,count+1,"only the token request");assert.deepStrictEqual(ended.error,ABORT);assert.equal(env.token(),"t3");
""")


class WriteBoundaryNotEmittedMark(unittest.TestCase):
    """Behaviour, red before the mark: notEmitted:true on both not-emitted paths."""

    def test_the_mark_is_set_only_on_the_two_not_emitted_paths(self):
        run_node(r"""
// Path 1: aborted at the call. Path 2: aborted during the token wait (answer, failure, same turn).
const env=boot(region),seen=[];
seen.push(track(env,env.api.post("/api/reboot",{},{signal:aborted()}),"at-call"));
for(const end of ["answer","fail","same-turn"]){
  const owner=new AbortController();env.log.length=0;
  if(env.token()!==null){track(env,env.api.post("/api/drop",{}),"drop");await ticks(env,6);last(env).answer(403,{});await ticks(env,14);}
  const box=track(env,env.api.put("/api/config",{},{signal:owner.signal}),end);await ticks(env,6);
  assert.equal(last(env).path,"/api/session");
  if(end==="same-turn"){last(env).answer(200,{csrf_token:"t"});owner.abort();}
  else{owner.abort();await ticks(env,4);if(end==="answer")last(env).answer(200,{csrf_token:"t"});else last(env).fail(new TypeError("Failed to fetch"));}
  await ticks(env,20);seen.push(box);
}
for(const box of seen){assert.equal(box.state,"error");assert.strictEqual(box.error.notEmitted,true,JSON.stringify(box.error));}
assert(!env.calls.some(call=>call.path==="/api/reboot"||call.path==="/api/config"),"none of them was emitted");
""")


class WriteBoundaryControls(unittest.TestCase):
    """Controls: green on the base by design; they fail if the change reaches too far."""

    def test_old_methods_are_the_base_text(self):
        self.assertEqual(hashlib.sha256(OLD_METHODS.encode()).hexdigest(), OLD_METHODS_SHA256)
        base = subprocess.run(["git", "show", BASE_COMMIT + ":app.js"], cwd=ROOT, capture_output=True, text=True)
        if base.returncode != 0:
            self.skipTest("base commit not available")
        start = base.stdout.index("\n  async write(") + 1
        self.assertEqual(base.stdout[start:base.stdout.index("\n};", start)], OLD_METHODS)

    def test_no_signal_and_live_signal_match_the_old_function(self):
        run_node(r"""
async function scenario(env,signal){
  const {api}=env,opts=signal===undefined?undefined:{signal};
  // No token yet: /api/session first, then the write; the payload is read after the token arrived.
  const first={x:1};track(env,api.post("/api/a",first,opts),"post-session");await ticks(env,6);first.x=2;
  last(env).answer(200,{csrf_token:"t1"});await ticks(env,14);last(env).answer(200,{ok:1});await ticks(env,14);
  // Cached token: the write goes out after the same number of turns; a mutation right after the call is sent.
  const second={v:1};track(env,api.put("/api/b",second,opts),"put-cached");second.v=2;await ticks(env,6);
  last(env).answer(200,{ok:2});await ticks(env,14);
  // Raw write with its own content type and deadline; 403 drops the token.
  track(env,api.write("/api/c","POST","raw-line\n","application/x-ndjson",300000,signal).then(r=>r.json()),"write-403");await ticks(env,6);
  last(env).answer(403,{error:"csrf_rejected",message:"x"});await ticks(env,14);env.log.push(["token",env.token()]);
  // A fresh token, then a refusal with the full error contract (status, code, reasons, path).
  track(env,api.post("/api/d",{n:1},opts),"post-422");await ticks(env,6);last(env).answer(200,{csrf_token:"t2"});await ticks(env,14);
  last(env).answer(422,{error:"invalid_value",message:"Value refused",reasons:["too_far",7,"too_old"],path:"field.height"});await ticks(env,14);
  // Not JSON: the text is the message.
  track(env,api.put("/api/e",[1,2],opts),"put-500");await ticks(env,6);last(env).raw(500,"plain failure");await ticks(env,14);
  // No deadline and a string body under the JSON content type.
  track(env,api.write("/api/f","POST",'{"s":1}',"application/json",null,signal).then(r=>r.json()),"write-null");await ticks(env,6);
  last(env).answer(200,{ok:3});await ticks(env,14);
  // Empty options keep the default shape.
  track(env,api.post("/api/g",null,signal===undefined?{}:opts),"post-empty");await ticks(env,6);last(env).answer(200,{ok:4});await ticks(env,14);
  // The session itself refused: no write, the 403 error reaches the caller, the token stays empty.
  track(env,api.post("/api/h",{},opts),"post-forbidden");await ticks(env,6);last(env).answer(403,{error:"csrf_rejected"});await ticks(env,14);
  track(env,api.post("/api/i",{},opts),"post-session-403");await ticks(env,6);last(env).answer(403,{error:"origin"});await ticks(env,14);
  env.log.push(["token",env.token()]);
  // The session fetch fails on the network: the error is the fetch error.
  track(env,api.put("/api/j",{},opts),"put-network");await ticks(env,6);last(env).fail(new TypeError("Failed to fetch"));await ticks(env,14);
  // Two writes without a token fetch the session twice (existing behaviour).
  track(env,api.post("/api/k",{k:1},opts),"post-k");track(env,api.post("/api/l",{l:1},opts),"post-l");await ticks(env,6);
  env.calls[env.calls.length-2].answer(200,{csrf_token:"t3"});last(env).answer(200,{csrf_token:"t4"});await ticks(env,14);
  env.calls[env.calls.length-2].answer(200,{k:1});last(env).answer(200,{l:1});await ticks(env,14);
  // 401 on a write: sign-in redirect and "Session expired".
  track(env,api.post("/api/m",{},opts),"post-401");await ticks(env,6);last(env).answer(401,{error:"session"});await ticks(env,14);
  return env.log;
}
const reference=await scenario(boot(oldRegion));
const fetches=reference.filter(row=>row[0]==="fetch");
assert(fetches.length===17,"reference scenario is not trivial: "+fetches.length);
assert(reference.some(row=>row[0]==="redirect"),"401 path ran");
assert(reference.some(row=>row[0]==="post-422"&&row[2].code==="invalid_value"&&row[2].path==="field.height"&&row[2].status===422),"error contract ran");
const variants={"old with signal":await scenario(boot(oldRegion),new AbortController().signal),
  "new without signal":await scenario(boot(region)),
  "new with live signal":await scenario(boot(region),new AbortController().signal)};
for(const [name,log] of Object.entries(variants))assert.deepStrictEqual(log,reference,name);
""")

    def test_owner_ending_after_emission_lets_the_write_complete(self):
        run_node(r"""
const seed=async env=>{track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
  last(env).answer(200,{});await ticks(env,12);};
for(const cached of [false,true]){
  const env=boot(region);if(cached)await seed(env);
  const owner=new AbortController(),before=env.calls.length;
  const box=track(env,env.api.post("/api/reboot",{apply_id:"b"},{signal:owner.signal}),"late");
  await ticks(env,6);
  if(!cached){assert.equal(last(env).path,"/api/session");last(env).answer(200,{csrf_token:"t2"});await ticks(env,14);}
  const write=last(env);assert.equal(write.path,"/api/reboot");assert.equal(env.calls.length,before+(cached?1:2));
  owner.abort();await ticks(env,6);
  assert.equal(write.signal.aborted,false,"an emitted write is not aborted by the owner signal");
  assert.equal(box.state,"pending");
  write.answer(200,{state:"accepted"});await ticks(env,14);
  assert.equal(box.state,"ok");assert.deepStrictEqual(box.value,{state:"accepted"},"result delivered");
}
""")

    def test_token_failure_with_a_live_owner_is_unchanged_and_unmarked(self):
        run_node(r"""
// Nothing was sent, yet there is no mark: the absence of notEmitted does not prove emission.
let env=boot(region),owner=new AbortController();
let box=track(env,env.api.post("/api/reboot",{},{signal:owner.signal}),"fail-then-abort");
await ticks(env,6);env.calls[0].fail(new TypeError("Failed to fetch"));await ticks(env,20);owner.abort();await ticks(env,6);
assert.equal(env.calls.length,1);assert.equal(box.error.name,"TypeError");assert.equal(box.error.message,"Failed to fetch");
assert.equal(box.error.notEmitted,"absent");
env=boot(region);owner=new AbortController();
box=track(env,env.api.post("/api/reboot",{},{signal:owner.signal}),"refused");
await ticks(env,6);env.calls[0].answer(403,{error:"origin"});await ticks(env,20);
assert.equal(env.calls.length,1);assert.equal(box.error.name,"ForbiddenError");assert.equal(box.error.status,403);
assert.equal(box.error.notEmitted,"absent");
""")

    def test_forbidden_drops_the_token_and_a_live_signal_fetches_a_new_one(self):
        run_node(r"""
const seed=async env=>{track(env,env.api.post("/api/seed",{}),"seed");await ticks(env,4);last(env).answer(200,{csrf_token:"t1"});await ticks(env,12);
  last(env).answer(200,{});await ticks(env,12);};
const env=boot(region),owner=new AbortController();await seed(env);
const refused=track(env,env.api.put("/api/field-setup",{a:1},{signal:owner.signal}),"refused");await ticks(env,6);
assert.equal(last(env).path,"/api/field-setup");
last(env).answer(403,{error:"csrf_rejected"});await ticks(env,14);
assert.equal(refused.error.name,"ForbiddenError");assert.equal(refused.error.status,403);assert.equal(env.token(),null);
const again=track(env,env.api.put("/api/field-setup",{a:2},{signal:owner.signal}),"again");await ticks(env,6);
assert.equal(last(env).path,"/api/session");last(env).answer(200,{csrf_token:"t2"});await ticks(env,14);
const write=last(env);assert.equal(write.path,"/api/field-setup");
const sent=env.log.filter(row=>row[0]==="fetch"&&row[2]==="/api/field-setup").pop();
assert.equal(sent[3]["X-CSRF-Token"],"t2");assert.equal(sent[4],'{"a":2}');assert.equal(sent[5],15000);
write.answer(200,{saved:true});await ticks(env,14);
assert.deepStrictEqual(again.value,{saved:true});
""")

    def test_emitted_writes_that_fail_in_flight_carry_no_mark(self):
        run_node(r"""
const seed=env=>{track(env,env.api.post("/api/seed",{}),"seed");return ticks(env,4).then(()=>{last(env).answer(200,{csrf_token:"t1"});return ticks(env,12);})
  .then(()=>{last(env).answer(200,{});return ticks(env,12);});};
const deadline=(env,ms)=>{const timer=env.timers.filter(t=>t.ms===ms).pop();timer.fn();};
for(const owner of ["none","live","ended"]){
  // The emitted write times out (its own 15 s deadline), with the owner alive, absent, or ended after emission.
  let env=boot(region);await seed(env);const controller=new AbortController(),signal=owner==="none"?undefined:controller.signal;
  let box=track(env,env.api.post("/api/config/apply",{apply_id:"a"},signal&&{signal}),owner+"-timeout");await ticks(env,6);
  assert.equal(last(env).path,"/api/config/apply");
  if(owner==="ended"){controller.abort();await ticks(env,6);assert.equal(box.state,"pending");}
  deadline(env,15000);await ticks(env,20);
  assert.equal(box.error.name,"TimeoutError",owner);assert.equal(box.error.notEmitted,"absent",owner+": a timed-out emitted write is uncertain");
  // The emitted write is aborted in flight by the transport (401 during the request) after the owner ended.
  env=boot(region);await seed(env);const second=new AbortController();
  box=track(env,env.api.post("/api/reboot",{apply_id:"b"},owner==="none"?undefined:{signal:second.signal}),owner+"-inflight");await ticks(env,6);
  assert.equal(last(env).path,"/api/reboot");if(owner==="ended")second.abort();
  last(env).answer(401,{});await ticks(env,20);
  assert.equal(box.error.name,"AbortError",owner);assert.equal(box.error.notEmitted,"absent",owner+": an in-flight abort is uncertain");
  // The emitted write fails on the network after the owner ended.
  env=boot(region);await seed(env);const third=new AbortController();
  box=track(env,env.api.put("/api/field-setup",{},owner==="none"?undefined:{signal:third.signal}),owner+"-network");await ticks(env,6);
  if(owner==="ended")third.abort();last(env).fail(new TypeError("Failed to fetch"));await ticks(env,20);
  assert.equal(box.error.name,"TypeError");assert.equal(box.error.notEmitted,"absent");
}
""")


if __name__ == "__main__":
    unittest.main()
