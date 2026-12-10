# SPDX-License-Identifier: AGPL-3.0-only
"""Streaming archive completeness without collecting a second survey tree."""
from pathlib import Path
import json
import re
import subprocess
import unittest

from ui_fixtures import (NODE, EXPORT_COMPONENT_FUNCTIONS, EXPORT_COMPONENT_PREFIXES,
                         EXPORT_COMPONENT_STUBS, run_export_node)
from tracking_fixtures import TrackingFixture
from fakes import FIX

ROOT = Path(__file__).resolve().parent.parent


# Review #116 E4 r2 P3: the Node programs and the export sources they evaluate run strict, as app.js does in the browser.
STRICT = '"use strict";\n'


def validate_producer_documents(documents):
    script = r'''
const fs=require("node:fs"),vm=require("node:vm"),scope=vm.createContext({console,Uint8Array});
vm.runInContext('"use strict";'+fs.readFileSync("src/68-export-flow.js","utf8")+";globalThis.check=exportValidator;",scope);
const documents=JSON.parse(fs.readFileSync(0,"utf8")),out={};
for(const [format,text]of Object.entries(documents)){
 out[format]=[1,7,4096].map(size=>{const v=scope.check(format),bytes=Buffer.from(text,"utf8");
 for(let at=0;at<bytes.length;at+=size)v.scan(bytes.subarray(at,at+size));return v.complete();});
}
console.log(JSON.stringify(out));
'''
    run = subprocess.run([NODE, "-e", STRICT + script], cwd=ROOT, input=json.dumps(documents),
                         capture_output=True, text=True, timeout=30)
    if run.returncode:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


@unittest.skipUnless(NODE, "node is unavailable")
class ExportActualProducerTests(TrackingFixture):
    def test_all_three_real_project_exports_with_unicode_and_quoted_multiline_notes(self):
        self.tracker.create_project("Synthetic export")
        self.tracker.start_line("Synthetic line", 1, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.tracker.add_asset("tap", 'Synthetic "name", \u00e9', "First\r\nsecond\nthird",
                               FIX, link_to_active_line=False)
        project_id = self.tracker.projects[0]["id"]
        documents = {"geojson": "".join(self.tracker.iter_geojson(project_id)),
                     "csv": self.tracker.csv(project_id),
                     "archive": "".join(self.tracker.iter_backup_ndjson(project_id))}
        self.assertIn('"First\r\nsecond\nthird"', documents["csv"])
        browser = (ROOT / "tests/acceptance/68-project-export.js").read_text()
        header = json.loads(re.search(r'const csvHeader=("[^"\n]+");', browser).group(1))
        self.assertEqual(documents["csv"].splitlines()[0], header)
        self.assertEqual(validate_producer_documents(documents),
                         {name: [True] * 3 for name in documents})

    def test_empty_project_exports_remain_valid(self):
        self.tracker.create_project("Synthetic empty export")
        project_id = self.tracker.projects[0]["id"]
        documents = {"geojson": "".join(self.tracker.iter_geojson(project_id)),
                     "csv": self.tracker.csv(project_id),
                     "archive": "".join(self.tracker.iter_backup_ndjson(project_id))}
        self.assertEqual(validate_producer_documents(documents),
                         {name: [True] * 3 for name in documents})


@unittest.skipUnless(NODE, "node is unavailable")
class ExportTransferContracts(unittest.TestCase):
    def run_flow(self, body):
        out = run_export_node(body, EXPORT_COMPONENT_STUBS, EXPORT_COMPONENT_PREFIXES,
                              EXPORT_COMPONENT_FUNCTIONS)
        self.assertEqual(out["failures"], [])

    def test_each_format_keeps_its_captured_endpoint_name_type_and_file(self):
        self.run_flow(r'''
const archive=[{record:"header",kind:"survey_backup",schema_version:5,profiles:[]},
 {record:"footer",active_project_id:"a/b",active_line_id:null,auto_distance_m:1},
 {record:"integrity",algorithm:"sha256",content_sha256:"0".repeat(64),records:2}].map(JSON.stringify).join("\n")+"\n";
const bodies={geojson:DOC,csv:projectCsvHeader()+"\r\n",archive},specs=projectExportFormats(project);
for(const spec of specs){
 const controller=sheet(),busy=[];let selected=spec.format,shared;
 navigator={canShare:()=>true,share:async data=>{shared=data.files[0];}};
 const node=exportGeojsonControl(project,{signal:controller.signal,getFormat:()=>selected,onBusy:value=>busy.push(value)});
 action(node,"start").click();await settle();const request=requests.at(-1);
 selected=spec.format==="csv"?"archive":"csv";node.setFormat();
 eq(spec.format+" captured encoded endpoint",request.path,spec.href);
 request.respond();await settle();const text=bodies[spec.format];request.feed(text.slice(0,13));request.feed(text.slice(13));request.end();await settle();
 eq(spec.format+" ready",view(node).phase,"ready");eq(spec.format+" lock releases",busy,[true,false]);
 eq(spec.format+" captured format",node.dataset.fileFormat,spec.format);
 action(node,"share").click();await settle();
 eq(spec.format+" actual file",[shared.name,shared.type,await shared.text()],["Field."+spec.extension,spec.type,text]);
 action(node,"download").click();await settle();eq(spec.format+" explicit download",downloads.at(-1)[1],"Field."+spec.extension);
 controller.abort();eq(spec.format+" no lingering transfer timer",liveIntervals(),0);
}
''')

    def test_wrong_status_mime_or_declared_length_never_offers_a_file(self):
        self.run_flow(r'''
for(const [label,status,type,length]of [
 ["partial",206,"application/geo+json",null],["no content",204,"application/geo+json",null],
 ["HTML",200,"text/html",null],["wrong format",200,"text/csv",null],
 ["short length",200,"application/geo+json",String(DOC.length+1)],
 ["long length",200,"application/geo+json",String(DOC.length-1)],
 ["invalid length",200,"application/geo+json","1e3"]]){
 const controller=sheet(),node=exportGeojsonControl(project,{signal:controller.signal});action(node,"start").click();await settle();
 const request=requests.at(-1);request.respond({status,headers:{get:name=>name.toLowerCase()==="content-type"?type:length}});await settle();
 if(view(node).phase==="transferring"){request.feed(DOC);request.end();await settle();}
 eq(label+" refuses result",[view(node).outcome,actionNames(node)],["incomplete",[]]);controller.abort();
}
eq("rejected headers/lengths never trigger a download",downloads,[]);eq("all failed transfers release timers",liveIntervals(),0);
''')

    def test_no_stream_fallback_reports_elapsed_only_and_still_validates(self):
        self.run_flow(r'''
for(const mode of ["arrayBuffer","blob"]){
 const controller=sheet(),node=exportGeojsonControl(project,{signal:controller.signal});action(node,"start").click();await settle();
 const request=requests.at(-1);let release;const held=new Promise(resolve=>release=resolve);
 request.respond({body:null,[mode]:()=>held});await settle();clock+=31500;tick();
 eq(mode+" elapsed only",part(node,"export-flow-meta").textContent,fill(dict.en["export.elapsed"],{elapsed:"0:31"}));
 release(mode==="blob"?new Blob([DOC]):new TextEncoder().encode(DOC).buffer);await settle();
 eq(mode+" valid complete file",[view(node).phase,actionNames(node)],["ready",["download","discard"]]);controller.abort();
}
eq("fallbacks release timers",liveIntervals(),0);
''')

    def test_cancel_ignoring_abort_opaque_reader_unlocks_before_late_completion(self):
        self.run_flow(r'''
for(const mode of ["arrayBuffer","blob"])for(const late of ["resolve","reject"]){
 const controller=sheet(),busy=[],node=exportGeojsonControl(project,{signal:controller.signal,onBusy:value=>busy.push(value)});
 action(node,"start").click();await settle();let resolve,reject;
 const wire=requests.at(-1).options.signal,add=wire.addEventListener.bind(wire),remove=wire.removeEventListener.bind(wire),listeners=new Set();
 wire.addEventListener=(type,fn,options)=>{if(type==="abort")listeners.add(fn);return add(type,fn,options);};
 wire.removeEventListener=(type,fn)=>{if(type==="abort")listeners.delete(fn);return remove(type,fn);};
 requests.at(-1).respond({body:null,[mode]:()=>new Promise((yes,no)=>{resolve=yes;reject=no;})});await settle();
 eq(mode+late+" one local abort listener",listeners.size,1);action(node,"cancel").click();await settle();
 eq(mode+late+" local abort listener detached",listeners.size,0);
 eq(mode+late+" immediate cancel",[view(node).phase,action(node,"start").disabled,busy,liveIntervals()],["cancelled",false,[true,false],0]);
 const text=part(node,"export-flow-phase"),writes=text.writes;
 if(late==="reject")reject(Error("late rejection"));else resolve(mode==="blob"?new Blob([DOC]):new TextEncoder().encode(DOC).buffer);
 await settle();eq(mode+late+" no late paint",text.writes,writes);eq(mode+late+" no files",actionNames(node),[]);controller.abort();
}
eq("never auto downloads",downloads,[]);
''')

    def test_route_abort_discards_late_fallback_without_rendering_or_download(self):
        self.run_flow(r'''
const controller=sheet(),node=exportGeojsonControl(project,{signal:controller.signal});action(node,"start").click();await settle();
let release;requests[0].respond({body:null,arrayBuffer:()=>new Promise(resolve=>release=resolve)});await settle();
const text=part(node,"export-flow-phase"),writes=text.writes;controller.abort();release(new TextEncoder().encode(DOC).buffer);await settle();
eq("late fallback never repaints",text.writes,writes);eq("late fallback never offers a file",actionNames(node),["cancel"]);
eq("late fallback never downloads",downloads,[]);eq("late fallback cleans up",[liveIntervals(),guards.has(controller.signal)],[0,false]);
''')


class ExportArchiveValidation(unittest.TestCase):
    def node(self, body):
        script = r'''
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const source=fs.readFileSync("src/68-export-flow.js","utf8"),scope=vm.createContext({console,Set,Number,JSON,Object,Uint8Array});
vm.runInContext('"use strict";'+source.slice(source.indexOf("function exportUtf8State("),source.indexOf("const EXPORT_STALL_MS="))+";globalThis.checks={archive:exportArchiveValidator,json:exportJsonRecord,utf8:exportUtf8State,scan:exportUtf8Scan,csv:exportCsvValidator,csvHeader:projectCsvHeader};",scope);
const {archive,json,utf8,scan,csv,csvHeader}=scope.checks;
const encode=text=>Buffer.from(text,"utf8");
const rows=[{record:"header",kind:"survey_backup",schema_version:5,profiles:[]},
 {record:"project",project:{id:"p1",name:"Synthetic project"}},
 {record:"asset",project_id:"p1",point:{id:"a1",name:"Quoted \"name\"",note:"Line one\nLine two",coordinate:[800000000,5000000000,-1234]}},
 {record:"footer",active_project_id:"p1",active_line_id:null,auto_distance_m:1},
 {record:"integrity",algorithm:"sha256",content_sha256:"0".repeat(64),records:4}];
const render=value=>value.map(row=>JSON.stringify(row)).join("\n")+"\n";
const valid=(text,size=7)=>{const v=archive(),bytes=encode(text);for(let i=0;i<bytes.length;i+=size)v.scan(bytes.subarray(i,i+size));return v.complete();};
const clone=()=>structuredClone(rows);
''' + body
        result = subprocess.run([NODE, "-e", STRICT + script], cwd=ROOT, capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_validation_harness_runs_strict(self):
        # Review #116 E4 r2 P3: an undeclared assignment throws in this harness as it does in app.js.
        with self.assertRaises(AssertionError):
            self.node("leakedExportValue=1;")
        source = (ROOT / "tests" / "test_ui_export.py").read_text()
        self.assertEqual(source.count("vm.runInContext('\"use strict\";'+"), 2, "both evaluated export sources run strict")
        self.assertEqual(source.count('new Function("fetch","setTimeout","clearTimeout",\'"use strict";\'+source'), 1)

    def test_every_chunk_boundary_and_unordered_producer_keys(self):
        self.node(r'''
const text=render(rows),bytes=encode(text);
for(let cut=0;cut<=bytes.length;cut++){const v=archive();v.scan(bytes.subarray(0,cut));v.scan(bytes.subarray(cut));assert(v.complete(),"split "+cut);}
for(const size of [1,2,3,7,31,64,65536])assert(valid(text,size));
const shuffled=rows.map(row=>Object.fromEntries(Object.entries(row).reverse()));assert(valid(render(shuffled),1));
const escaped=text.replace('"record":"header"','"rec\\u006frd":"hea\\u0064er"');assert(valid(escaped,1));
''')

    def test_missing_or_truncated_end_never_completes(self):
        self.node(r'''
const text=render(rows);
for(let end=0;end<text.length;end++)assert(!valid(text.slice(0,end)),"truncation "+end);
for(const index of [0,3,4]){const changed=clone();changed.splice(index,1);assert(!valid(render(changed)),"missing record "+index);}
for(const suffix of ["\n","{}\n",render([rows[4]])])assert(!valid(text+suffix));
''')

    def test_record_count_metadata_order_and_types(self):
        self.node(r'''
for(const count of [0,3,5,-1,4.5,"4",true,null,1e30]){const changed=clone();changed[4].records=count;assert(!valid(render(changed)),"bad count "+count);}
for(const change of [r=>r[0].schema_version=4,r=>r[0].schema_version="5",r=>r[0].kind="other",
 r=>r[0].profiles=null,r=>r[4].algorithm="other",r=>r[4].content_sha256="x".repeat(64),
 r=>r[4].content_sha256="0".repeat(63),r=>r[3].active_line_id=2,r=>delete r[3].active_project_id]){
 const changed=clone();change(changed);assert(!valid(render(changed)));}
const duplicate=clone();duplicate.splice(3,0,duplicate[0]);duplicate[5].records=5;assert(!valid(render(duplicate)));
const afterFooter=clone();afterFooter.splice(4,0,afterFooter[2]);afterFooter[5].records=5;assert(!valid(render(afterFooter)));
assert(!valid(render(rows).replace('"records":4','"records":4,"records":4')));
// This is a structural/count check. It deliberately does not claim SHA verification.
const wellFormed=clone();wellFormed[2].point.name="Different content";assert(valid(render(wellFormed)));
''')

    def test_json_grammar_and_large_header_are_incremental(self):
        self.node(r'''
for(const value of ['{}','{"a":[]}', '{"a":[-1,0,1.5,1e-10,true,false,null,"x"]}']){
 const p=json();for(const b of encode(value))p.feed(b);assert(p.finish());}
for(const value of ['[]','{"a":}','{"a":01}','{"a":1.}','{"a":1e}',
 '{"a":truefalse}','{"a":[1,]}','{"a":1,}','{"a" 1}','{"a":{]}', '{}{}','{"a":"bad\\x"}']){
 const p=json();for(const b of encode(value))p.feed(b);assert.equal(p.finish(),null,value);}
const large=clone();large[0].profiles=Array.from({length:10000},(_,i)=>({id:"profile-"+i,limits:{name:"Synthetic profile",value:1e-20}}));
assert(render(large).length>500000);assert(valid(render(large),127));
// Existing restore accepts arbitrary profile dictionaries. Avoid an invented32-level limit.
const deep=clone();let limits={};for(let i=0;i<1000;i++)limits={nested:limits};
deep[0].profiles=[{id:"profile-01234567",limits}];assert(valid(render(deep),31));
const unknown=clone();unknown[0]["x".repeat(1000)]={nested:[true,null]};assert(valid(render(unknown),1));
''')

    def test_utf8_validation_across_chunks(self):
        self.node(r'''
const multilingual=clone();multilingual[2].point.name="\u00e9\u03c3\ud83d\udccd";assert(valid(render(multilingual),1));
for(const bytes of [[0xc0,0x80],[0xed,0xa0,0x80],[0xf4,0x90,0x80,0x80],[0x80],[0xe0,0x80,0x80]]){
 const state=utf8();for(const byte of bytes)scan(state,Uint8Array.of(byte));assert(!state.valid);}
const v=archive();v.scan(encode(render(rows)));v.scan(Uint8Array.of(0xe2,0x82));assert(!v.complete());
''')

    def test_csv_quoted_newlines_escapes_and_every_chunk_boundary(self):
        self.node(r'''
const quote=value=>'"'+value.replaceAll('"','""')+'"',n=csvHeader().split(",").length;
const cells=Array.from({length:n},(_,i)=>"v"+i);cells[2]='Quoted "name", \u00e9';cells[n-1]="first\r\nsecond\nthird";
const text=csvHeader()+"\r\n"+cells.map(quote).join(",")+"\r\n",bytes=encode(text);
for(let cut=0;cut<=bytes.length;cut++){const v=csv();v.scan(bytes.subarray(0,cut));v.scan(bytes.subarray(cut));assert(v.complete(),"CSV split "+cut);}
const v=csv();for(const b of bytes)v.scan(Uint8Array.of(b));assert(v.complete());
const empty=csv();empty.scan(encode(csvHeader()+"\r\n"));assert(empty.complete(),"zero object points still produce a valid header");
''')

    def test_csv_truncation_and_bad_header_or_record_shape(self):
        self.node(r'''
const n=csvHeader().split(",").length,cells=Array.from({length:n},()=>"x"),row=cells.map(x=>'"'+x+'"').join(","),text=csvHeader()+"\r\n"+row+"\r\n";
const check=text=>{const v=csv();v.scan(encode(text));return v.complete();};
for(const bad of [text.slice(0,-1),text.slice(0,-2),text.replace("id,type,name","other,type,name"),csvHeader()+"\r\n\r\n",
 csvHeader()+"\r\n"+cells.slice(1).join(",")+"\r\n",csvHeader()+"\r\n"+row+',"extra"\r\n',
 csvHeader()+"\r\n"+row.replace('"x"','"x"bad')+"\r\n",csvHeader()+"\r\n\"unclosed\r\n"])
 assert(!check(bad),"invalid CSV");
assert(check(text));
''')


@unittest.skipUnless(NODE, "node is unavailable")
class ExportApiBodySignal(unittest.TestCase):
    def test_opt_in_native_body_lifetime_and_default_contract(self):
        script = r'''
const fs=require("fs"),assert=require("assert");
const source=fs.readFileSync("src/15-store-api.js","utf8");
let answer,wire,timerId=0;const timers=new Map();
const api=new Function("fetch","setTimeout","clearTimeout",'"use strict";'+source+";return api;")(
 async(path,options)=>{wire=options.signal;return answer;},
 fn=>{timers.set(++timerId,fn);return timerId;},id=>timers.delete(id));
function external(){const c=new AbortController(),add=c.signal.addEventListener.bind(c.signal),remove=c.signal.removeEventListener.bind(c.signal),listeners=new Set();
 c.signal.addEventListener=(type,fn,options)=>{if(type==="abort")listeners.add(fn);return add(type,fn,options);};
 c.signal.removeEventListener=(type,fn)=>{if(type==="abort")listeners.delete(fn);return remove(type,fn);};c.listeners=listeners;return c;}
function response(){const r=new Response('{"ok":true}');Object.defineProperty(r,"body",{value:null});return r;}
(async()=>{
 for(const method of ["json","text","blob","arrayBuffer"]){
  const c=external();answer=response();const r=await api.request("/synthetic",{signal:c.signal,keepBodySignal:true});
  assert.equal(c.listeners.size,1);assert.equal(timers.size,1);await r[method]();assert.equal(c.listeners.size,0);assert.equal(timers.size,0);
  c.abort();assert.equal(wire.aborted,false,"completed reader detaches external abort");
 }
 const ordinary=external();answer=response();await api.request("/synthetic",{signal:ordinary.signal});
 assert.equal(ordinary.listeners.size,0);assert.equal(timers.size,0);ordinary.abort();assert.equal(wire.aborted,false,"default no-body behavior stays exact");
 answer=response();Object.defineProperty(answer,"arrayBuffer",{value:undefined});
 await assert.rejects(api.request("/synthetic"),TypeError);assert.equal(timers.size,0,"default missing-method behavior unchanged");
 answer=response();Object.defineProperty(answer,"arrayBuffer",{value:undefined});const blobOnly=external();
 const r=await api.request("/synthetic",{signal:blobOnly.signal,keepBodySignal:true});assert.equal(await(await r.blob()).text(),'{"ok":true}');assert.equal(blobOnly.listeners.size,0);
 for(const reason of ["cancel","timeout","failure"]){
  let stream;answer=new Response(new ReadableStream({start(c){stream=c;}}));Object.defineProperty(answer,"body",{value:null});
  const c=external(),r=await api.request("/synthetic",{signal:c.signal,keepBodySignal:true});
  wire.addEventListener("abort",()=>stream.error(new DOMException("Aborted","AbortError")),{once:true});
  const held=r.arrayBuffer();if(reason==="cancel")c.abort();else if(reason==="timeout")[...timers.values()][0]();else stream.error(Error("body failed"));
  await assert.rejects(held,error=>error.name===(reason==="timeout"?"TimeoutError":reason==="cancel"?"AbortError":"Error"));
  assert.equal(c.listeners.size,0);assert.equal(timers.size,0);
 }
 console.log("native API opt-in lifetime and untouched defaults: PASS");
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
        run = subprocess.run([NODE, "-e", STRICT + script], cwd=ROOT, capture_output=True,
                             text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)


def project_sheet_source():
    text = (ROOT / "src" / "68-export-flow.js").read_text()
    start = text.index("async function openProjectSheet(")
    return text[start:text.index("\n}\n", start) + 2]


# Plan #116 E2 Task 2.1: one sheet "Export · name" with both panels; the hooks of the library menu, the project page
# (L5) and the export transfer stay where every caller expects them.
class ExportSheetSource(unittest.TestCase):
    def test_one_sheet_keeps_the_hooks_of_every_caller(self):
        body = project_sheet_source()
        for needle in ('"data-project-panel":"export"', '"data-project-panel":"project"', "dataset.projectAction=item.key",
                       'h("section",{class:"project-menu-danger"}', 'className:"project-sheet export-sheet project-menu-sheet"',
                       'ui.sectionLabel(tr("export.more"', 'title:trText("export.title"', "closeGuard", "requestSheetClose(node)",
                       "preventDefault()", "EXPORT_SHEET_GUARDS.get(sheetSignal)", "exportGeojsonControl(project,{signal:sheetSignal",
                       "if(chosen&&!signal.aborted&&!leavingDocument&&location.hash===from)return chosen();"):
            self.assertIn(needle, body)
        for needle in ("export.section", "data-project-section", "projectSection", "scrollIntoView", ".catch(showError)", ".hidden="):
            self.assertNotIn(needle, body)
        self.assertEqual([body.count("ui.sheet("), body.count("exportGeojsonControl(")], [1, 1])

    @unittest.skipUnless(NODE, "node is unavailable")
    def test_scope_and_frame_facts_under_node(self):
        from navigation_fixtures import PROJECT_MENU_PREFIXES, PROJECT_MENU_STUBS, run_app_node
        from ui_fixtures import dictionary_texts
        texts = json.dumps({key: dictionary_texts(key)[:1] for key in ("export.scope", "export.frame", "export.points")})
        out = run_app_node(PROJECT_MENU_PREFIXES, "const texts = " + texts + r""";
activeController = new AbortController();
const fill = (template, values) => template.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const facts = menu => menu.nodes.filter(item => item.attrs.class === "export-fact")
  .map(item => item.children.map(child => child.textContent));
const frames = {ETRS89: 3397, unknown: 134};
let menu = openMenu({id: "p2", name: "Two", line_count: 2, point_count: 1, feature_count: 3531, frames}, {});
eq("scope and frame", facts(menu), [[texts["export.scope"][0], "2 lines · 1 object point · " + fill(texts["export.points"][0] || "", {count: 3531})],
  [texts["export.frame"][0], frameTallyText(frames)]]);
eq("one list of facts", menu.nodes.filter(item => item.tag === "dl" && item.attrs.class === "export-facts").length, 1);
menu.dialog.close(); settleSheet(); await tick();
menu = openMenu({id: "p2", name: "Two", line_count: 1, point_count: 0}, {});
eq("no frames, unknown points", facts(menu), [[texts["export.scope"][0], "1 line · 0 object points · —"]]);
menu.dialog.close(); settleSheet(); await tick();
""", stubs=PROJECT_MENU_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])


# Plan #116 E2 Task 2.2: rename and delete with the real declarations. A write carries the page's life (instance and
# pagehide, R-213 finding 4: nothing goes out after either); an answer that never came is "not confirmed" at once, and
# only the one read afterwards says what the list shows – as a finding of that read, never as the action's success.
PROJECT_ACTION_OUTCOME_STUBS = r"""
let activeController = new AbortController(), renders = 0, hashes = [], routePath = "projects/p2", modalAnswer = {confirm: "Two"}, forgotten = 0;
const modals = [], writes = [], dock = [], shown = [], connection = [], reads = [], pagehide = new Set();
const currentRoute = () => ({path: routePath});
const location = {set hash(value) { hashes.push(value); }};
const renderRoute = () => { renders += 1; };
const modal = async options => { modals.push(options); return modalAnswer; };
const trackingAction = (action, values, timeout, signal) => new Promise((resolve, reject) => writes.push({action, values, timeout, signal, resolve, reject}));
const showFeedback = spec => dock.push([spec.key, spec.kind, spec.text]);
const showSuccess = text => shown.push(["ok", text]);
const showError = error => shown.push(["critical", error.message]);
const setConnection = (label, state) => connection.push([label, state]);
const capacityNumber = value => value.toLocaleString("en-US");
const capacityText = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const api = {json: (path, options) => new Promise((resolve, reject) => reads.push({path, options, resolve, reject}))};
const PROJECT_READ_TIMEOUT = 20000, FEEDBACK_SUCCESS_MS = 1;
const forgetTrackingCache = () => { forgotten += 1; };
const addEventListener = (type, fn, options) => { if (type !== "pagehide") return; pagehide.add(fn);
  if (options && options.signal) options.signal.addEventListener("abort", () => pagehide.delete(fn), {once: true}); };
const firePagehide = () => [...pagehide].forEach(fn => fn());
const tick = async (count = 10) => { for (let i = 0; i < count; i += 1) await new Promise(resolve => process.nextTick(resolve)); };
const reset = () => { activeController = new AbortController(); renders = 0; hashes = []; forgotten = 0;
  for (const list of [modals, writes, dock, shown, connection, reads]) list.length = 0; };
const fail = (status, code) => Object.assign(new Error("Synthetic " + (code || status)), {status, code});
const lost = () => Object.assign(new Error("timed out"), {name: "TimeoutError"});
const fill = (key, values) => dict.en[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
const project = {id: "p2", name: "Two <&> $' {name}", feature_count: 4200};
const others = {projects: [{id: "p1", name: "One"}]}, still = {projects: [{id: "p1", name: "One"}, {id: "p2", name: project.name}]};
"""
PROJECT_ACTION_OUTCOME_PREFIXES = ("function trackingWriteUncertain(", "const storageObserved=", "function pageLife(",
                                   "async function reconcileTrackingWrite(", "function returnToProjects(",
                                   "async function renameProject(", "async function deleteProject(")


@unittest.skipUnless(NODE, "node is unavailable")
class ProjectActionOutcome(unittest.TestCase):
    def run_body(self, body):
        from navigation_fixtures import run_app_node
        from ui_fixtures import tr_stub
        out = run_app_node(PROJECT_ACTION_OUTCOME_PREFIXES, "modalAnswer = {confirm: project.name};\n" + body,
                           stubs=tr_stub() + PROJECT_ACTION_OUTCOME_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_confirmation_names_the_point_count(self):
        self.run_body(r"""
let done = deleteProject(project); await tick();
eq("asks with the point count", modals[0].description, fill("export.delete_text", {name: project.name, points: "4,200"}));
writes[0].resolve({}); await done; reset();
modalAnswer = null;
await deleteProject({id: "p3", name: "Three"});
eq("unknown count", modals[0].description, fill("export.delete_text", {name: "Three", points: "—"}));
eq("cancelled: nothing written", writes.length, 0);
""")

    def test_refusal_keeps_todays_outcome(self):
        self.run_body(r"""
for (const error of [fail(400, "bad_request"), fail(507, "storage_reserve"), new Error("Reactivation is still running.")]) {
  reset();
  const done = deleteProject(project); await tick();
  writes[0].reject(error); await done;
  eq(error.message + ": today's outcome", [connection, shown, dock, reads.length, renders, hashes],
    [[["Deleting project …", "warn"], ["Project was not deleted", "error"]], [["critical", error.message]], [], 0, 0, []]);
}
""")

    def test_lost_delete_answer_is_unconfirmed_until_an_owned_read(self):
        self.run_body(r"""
const unconfirmed = fill("projects.unconfirmed", {name: project.name});
for (const [list, expected] of [[others, ["ok", fill("projects.applied", {name: project.name})]],
                                [still, ["warn", fill("projects.not_applied", {name: project.name})]]]) {
  reset(); routePath = "projects/p2";
  const done = deleteProject(project); await tick();
  writes[0].reject(lost()); await tick();
  eq("at once only not confirmed", [dock, shown, connection.slice(1)], [[["project:p2", "warn", unconfirmed]], [], []]);
  eq("one read of the list", reads.map(read => [read.path, read.options.timeout]), [["/api/tracking", 20000]]);
  reads[0].resolve(list); await done;
  eq("the read's finding", dock.slice(1), [["project:p2", ...expected]]);
  eq("never 'deleted' or 'not deleted'", [shown, connection.slice(1)], [[], []]);
  eq("cache forgotten, back to the library", [forgotten > 0, hashes], [true, ["projects"]]);
}
""")

    def test_507_after_an_applied_delete_is_unconfirmed(self):
        self.run_body(r"""
const done = deleteProject(project); await tick();
writes[0].reject(fail(507, "tracking_storage_failed")); await tick();
reads[0].resolve(others); await done;
eq("a finding of the read", dock, [["project:p2", "warn", fill("projects.unconfirmed", {name: project.name})],
  ["project:p2", "ok", fill("projects.applied", {name: project.name})]]);
eq("no failure text", [shown, connection.length], [[], 1]);
""")

    def test_failed_reconciliation_read_says_so(self):
        self.run_body(r"""
const done = deleteProject(project); await tick();
writes[0].reject(lost()); await tick();
reads[0].reject(lost()); await done;
const unconfirmed = fill("projects.unconfirmed", {name: project.name});
eq("no finding", dock, [["project:p2", "warn", unconfirmed], ["project:p2", "warn", unconfirmed + " " + dict.en["projects.check_failed"]]]);
eq("nothing else", [shown, connection.length], [[], 1]);
""")

    def test_leaving_before_reconciliation(self):
        self.run_body(r"""
const done = deleteProject(project); await tick();
writes[0].reject(lost()); await tick();
activeController.abort(); await tick();
eq("the read still runs", reads.length, 1);
reads[0].resolve(others); await done;
eq("the dock finding appears", dock.at(-1), ["project:p2", "ok", fill("projects.applied", {name: project.name})]);
eq("no rebuild, no navigation", [renders, hashes], [0, []]);
eq("no listener left", pagehide.size, 0);
""")

    def test_device_completes_after_the_read(self):
        self.run_body(r"""
const done = deleteProject(project); await tick();
writes[0].reject(lost()); await tick();
reads[0].resolve(still); await done;
eq("true for that read", dock.at(-1), ["project:p2", "warn", fill("projects.not_applied", {name: project.name})]);
eq("no 'not deleted' text, no second write or read", [connection.length, shown, writes.length, reads.length], [1, [], 1, 1]);
eq("the next list reads afresh", forgotten > 0, true);
""")

    def test_lost_rename_answer(self):
        self.run_body(r"""
modalAnswer = {name: "Renamed"};
for (const leave of [false, true]) for (const [list, expected] of [
  [{projects: [{id: "p2", name: "Renamed"}]}, ["ok", fill("projects.applied", {name: "Renamed"})]],
  [{projects: [{id: "p2", name: project.name}]}, ["warn", fill("projects.not_applied", {name: project.name})]]]) {
  reset(); routePath = "projects/p2";
  const done = renameProject(project); await tick();
  writes[0].reject(lost()); await tick();
  if (leave) activeController.abort();
  eq("not confirmed first", dock, [["project:p2", "warn", fill("projects.unconfirmed", {name: project.name})]]);
  reads[0].resolve(list); await done;
  eq("finding (leave " + leave + ")", dock.at(-1), ["project:p2", ...expected]);
  eq("navigation only on the live page", hashes, leave ? [] : ["projects"]);
  eq("no error", shown, []);
}
// The answer itself before and after leaving: back to the library only while the page lives; nothing reported.
for (const leave of [false, true]) {
  reset(); routePath = "projects/p2";
  const done = renameProject(project); await tick();
  if (leave) activeController.abort();
  writes[0].resolve({}); await done;
  eq("answered (leave " + leave + ")", [hashes, dock, shown, forgotten > 0], [leave ? [] : ["projects"], [], [], true]);
}
""")

    def test_pagehide_before_the_outcome_neither_rebuilds_nor_navigates(self):
        # R-222 finding 2: the library (rebuild) and the project page (navigation) after pagehide, on the action's own
        # answer and on a lost answer's reconciliation; the dock reports stay.
        self.run_body(r"""
const renamed = {projects: [{id: "p2", name: "Renamed"}]};
for (const entry of ["projects", "projects/p2"]) for (const [name, run] of [
  ["rename", () => { modalAnswer = {name: "Renamed"}; return renameProject(project); }],
  ["delete", () => { modalAnswer = {confirm: project.name}; return deleteProject(project); }]]) for (const outcome of ["answer", "lost"]) {
  reset(); routePath = entry;
  const label = entry + " " + name + " " + outcome, done = run(); await tick();
  firePagehide();
  if (outcome === "answer") writes[0].resolve({});
  else { writes[0].reject(lost()); await tick(); reads[0].resolve(name === "rename" ? renamed : others); }
  await done;
  eq(label + ": no rebuild, no navigation", [renders, hashes], [0, []]);
  const applied = fill("projects.applied", {name: name === "rename" ? "Renamed" : project.name});
  eq(label + ": the dock reports stay", outcome === "answer" ? shown : dock.at(-1),
    outcome === "answer" ? (name === "delete" ? [["ok", "Project “" + project.name + "” deleted"]] : []) : ["project:p2", "ok", applied]);
  eq(label + ": no listener left", pagehide.size, 0);
}
""")

    def test_writes_carry_the_page_signal(self):
        # R-213 finding 4 (E2 part): the write is bound to the page instance and to pagehide; aborted before it went out
        # (W0 notEmitted) nothing is reported, and no listener stays.
        self.run_body(r"""
const notEmitted = () => Object.assign(new DOMException("Request cancelled", "AbortError"), {notEmitted: true});
for (const [name, run] of [["rename", () => { modalAnswer = {name: "Renamed"}; return renameProject(project); }],
                           ["delete", () => { modalAnswer = {confirm: project.name}; return deleteProject(project); }]]) {
  for (const end of ["leave", "pagehide"]) {
    reset();
    const done = run(); await tick();
    eq(name + " one write with a live signal", [writes.length, writes[0].timeout, writes[0].signal && writes[0].signal.aborted], [1, undefined, false]);
    if (end === "leave") activeController.abort(); else firePagehide();
    eq(name + " " + end + " ends the write's signal", writes[0].signal.aborted, true);
    writes[0].reject(notEmitted()); await done;
    eq(name + " " + end + ": nothing reported", [dock, shown, connection.filter(item => item[1] === "error"), reads.length, renders, hashes], [[], [], [], 0, 0, []]);
    eq(name + " " + end + ": no listener left", pagehide.size, 0);
  }
  reset();
  const done = run(); await tick(); writes[0].resolve({}); await done;
  eq(name + " answered: no listener left", pagehide.size, 0);
}
""")


# Plan #116 E2 Task 2.3: archiving from the export sheet runs through the storage owner (E0); the dock shows its running
# notice once the run is sent and the success on the run's own answer; a refusal clears the running entry and goes on to
# the caller (showError there, as today).
ARCHIVE_OWNED_STUBS = r"""
let activeController = new AbortController(), routePath = "projects/p2", hashes = [], renders = 0, release = null, refuse = null, modalAnswer = true;
const dock = [], dismissed = [], MEASURE_ROUTE = "measure";
const currentRoute = () => ({path: routePath});
const location = {set hash(value) { hashes.push(value); }};
const renderRoute = () => { renders += 1; };
const modal = async () => modalAnswer;
const trackingAction = (action, values, timeout, signal) => new Promise((resolve, reject) => { release = resolve; refuse = reject; });
const showFeedback = spec => dock.push([spec.key, spec.kind, spec.text]);
const dismissFeedback = key => dismissed.push(key);
const showSuccess = text => dock.push(["action", "ok", text]);
const rejectionInfo = error => ({text: error.message});
const capacityText = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const capacityNumber = value => String(value);
const api = {json: async () => { throw Object.assign(new Error("Line not found."), {status: 404}); }};
const store = {state: {live: {}}}, document = {hidden: false, addEventListener() {}}, pagehide = new Set();
const addEventListener = (type, fn, options) => { if (type !== "pagehide") return; pagehide.add(fn);
  if (options && options.signal) options.signal.addEventListener("abort", () => pagehide.delete(fn), {once: true}); };
const firePagehide = () => [...pagehide].forEach(fn => fn());
const restartHoldActive = () => false, PROJECT_READ_TIMEOUT = 20000, FEEDBACK_NOTICE_MS = 1, FEEDBACK_SUCCESS_MS = 2;
const forgetTrackingCache = () => {};
const returnToProjects = view => { if (!(view && view.aborted)) hashes.push("projects"); };
const tick = async (count = 20) => { for (let i = 0; i < count; i += 1) await new Promise(resolve => process.nextTick(resolve)); };
const fill = (key, values) => dict.en[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
const project = {id: "p2", name: "Two <&> $'", feature_count: 3};
"""


@unittest.skipUnless(NODE, "node is unavailable")
class ArchiveProjectOwned(unittest.TestCase):
    def run_body(self, body):
        from navigation_fixtures import STORAGE_OWNER, multi_line_function, run_app_node
        from ui_fixtures import tr_stub
        out = run_app_node(STORAGE_OWNER + ("const storageObserved=", "async function maintenanceAction(", "function pageLife("),
                           "await storageOperationReconcile();\n" + body, asynchronous=True,
                           stubs=tr_stub() + ARCHIVE_OWNED_STUBS + "\n" + multi_line_function("async function archiveProject("))
        self.assertEqual(out["failures"], [])

    def test_archive_shows_running_and_success_in_the_dock(self):
        self.run_body(r"""
let done = archiveProject(project); await tick();
eq("running once sent", dock, [["maintenance", "running", fill("export.archiving", {name: project.name})]]);
release({}); await done;
eq("success in the dock on the own answer", dock.slice(1), [["maintenance", "ok", "Project “" + project.name + "” archived"]]);
eq("back to the library, owner idle", [hashes, storageOperation().state, storageOperation().last.outcome], [["projects"], "idle", "succeeded"]);
// The capacity flow: the project is known only after the pick; the running notice names it.
dock.length = 0; hashes = [];
done = archiveProject(null, true, async () => project); await tick();
eq("running names the picked project", dock, [["maintenance", "running", fill("export.archiving", {name: project.name})]]);
release({}); await done;
eq("back to Measure", [dock.at(-1)[1], hashes], ["ok", ["measure"]]);
""")

    def test_pagehide_before_the_answer_keeps_the_dock_and_stays(self):
        # R-222 finding 2 (the archive return path): after pagehide neither the library nor Measure is opened.
        self.run_body(r"""
for (const [label, start] of [["library", () => archiveProject(project)], ["capacity", () => archiveProject(null, true, async () => project)]]) {
  dock.length = 0; hashes = [];
  const done = start(); await tick();
  firePagehide(); release({}); await done;
  eq(label + ": success in the dock", dock.at(-1), ["maintenance", "ok", "Project “" + project.name + "” archived"]);
  eq(label + ": no navigation", hashes, []);
  eq(label + ": no listener left", pagehide.size, 0);
}
""")

    def test_refusal_clears_the_running_entry_and_rethrows(self):
        self.run_body(r"""
const done = archiveProject(project).then(() => "resolved", error => error.message); await tick();
refuse(Object.assign(new Error("Synthetic refusal"), {status: 400, code: "bad_request"}));
eq("rethrown to the caller", await done, "Synthetic refusal");
eq("running entry cleared", [dock.map(item => item[1]), dismissed], [["running"], ["maintenance"]]);
eq("owner idle, nothing navigated", [storageOperation().state, storageOperation().last.outcome, hashes], ["idle", "refused", []]);
""")


if __name__ == "__main__":
    unittest.main()
