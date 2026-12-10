# SPDX-License-Identifier: AGPL-3.0-only
"""Project metadata signatures and owner fences around real maintenance actions."""
from pathlib import Path
import json
import re
import subprocess
import unittest

from ui_fixtures import DICTIONARY_PRELUDE, NODE, tr_stub

ROOT = Path(__file__).resolve().parents[1]
# Review #116 E4 P2-4: a Node exit code alone does not prove that an asynchronous scenario ran its awaited assertions (a
# promise that never settles empties the event loop and exits 0). Every scenario prints this line as its last step.
SCENARIO_DONE = "scenario complete"
DONE_LINE = 'console.log("' + SCENARIO_DONE + '");'
# Review #116 E4 r2 P3: app.js runs strict ("use strict" in its wrapper), so every Node program of this module runs strict
# too - an undeclared assignment throws here as it does in the browser.
STRICT = '"use strict";\n'


def run_to_completion(test, program, timeout=15):
    """Run a Node scenario; it must exit 0 AND print SCENARIO_DONE as its last line."""
    result = subprocess.run([NODE, "-e", STRICT + program], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    test.assertEqual(result.returncode, 0, result.stderr)
    test.assertEqual(result.stdout.strip().splitlines()[-1:], [SCENARIO_DONE],
                     "the scenario ended before its last step:\n" + result.stdout[-2000:] + result.stderr[-2000:])


def declaration(name, source="60-projects.js"):
    text = (ROOT / "src" / source).read_text()
    start = re.search(r"^(?:async )?function " + re.escape(name) + r"\(", text, re.M).start()
    following = re.search(r"^(?:async )?function \w+\(", text[start + 1:], re.M)
    return text[start:start + 1 + following.start()] if following else text[start:]


def storage_owner():
    """The storage owner and its runner (plan #116 E0) with the stubs they need; the owner starts idle after one observation."""
    text = (ROOT / "src" / "60-projects.js").read_text()
    start = re.search(r"^// May the device have applied", text, re.M).start()
    end = text.index("\n", re.search(r"^async function maintenanceAction\(", text, re.M).start()) + 1
    return r'''
const store={state:{live:{}}},document={hidden:false,addEventListener(){}},addEventListener=()=>{},restartHoldActive=()=>false;
const PROJECT_READ_TIMEOUT=20000,FEEDBACK_NOTICE_MS=1,FEEDBACK_SUCCESS_MS=1,notices=[],showFeedback=value=>notices.push(value),forgetTrackingCache=()=>{};
const api={json:async()=>{throw Object.assign(Error("Line not found."),{status:404});}};
''' + text[start:end]


@unittest.skipUnless(NODE, "Node unavailable")
class TestProjectLibrary(unittest.TestCase):
    def run_node(self, functions, script):
        program = "const assert=require('assert');\n" + "\n".join(functions) + "\n" + script
        run_to_completion(self, program)

    def test_metadata_changes_invalidate_only_displayed_catalog_state(self):
        self.run_node([declaration("trackingSignature")], r'''
const fmt=(n,d)=>n.toFixed(d),base={active_project_id:"full/id",projects:[{id:"full/id",name:"Synthetic",line_count:1,point_count:2}],archives:[{id:"archive/id",name:"Saved",point_count:2,line_count:1,schema_version:5}]};
const initial=trackingSignature(base);
for(const [key,value] of [["archived_at",0],["size_bytes",0],["sha256","replacement"],["stakeout_data",true]]){
 const changed=structuredClone(base);changed.archives[0][key]=value;assert.notEqual(trackingSignature(changed),initial,key);
}
for(const [key,value] of [["feature_count",5],["progress","finished"],["last_quality_accepted",false]]){
 const changed=structuredClone(base);changed.projects[0][key]=value;assert.notEqual(trackingSignature(changed),initial,key);
}
assert.equal(trackingSignature({...base,device_time:999,current_fix:{qual:4},measurement_progress:{active:true}}),initial,"receiver changes do not refresh catalog presentation");
console.log("scenario complete");
''')

    def test_late_file_read_and_confirmation_cannot_restore_another_view(self):
        self.run_node([storage_owner(), declaration("pickSurveyFile"), declaration("restoreSurvey")], r'''
let activeController=new AbortController(),input,readResolve,confirmResolve,modalCalls=0,writes=0,asked;
document.body={append(){}};
const dismissFeedback=()=>{};
const h=()=>input={files:[{text:()=>new Promise(resolve=>readResolve=resolve)}],addEventListener:(event,handler)=>input[event]=handler,click(){},remove(){}};
const isNdjsonBackup=()=>true,parseSurveyBackup=()=>{throw Error("unexpected parser");},modal=options=>{modalCalls++;asked=options.signal;return new Promise(resolve=>confirmResolve=resolve);};
const trackingAction=()=>{writes++;},api_write=()=>{writes++;},tr=(key,fallback)=>fallback,showError=error=>{throw error;},rejectionInfo=error=>({text:String(error)});
api.write=api_write;
(async()=>{
 await storageOperationReconcile();assert.equal(storageOperation().state,"idle");
 let pending=restoreSurvey();input.change();activeController.abort();for(let turn=0;turn<20&&!readResolve;turn++)await Promise.resolve();readResolve("Synthetic backup");await pending;assert.equal(modalCalls,0);assert.equal(writes,0);assert.equal(storageOperation().state,"idle");
 activeController=new AbortController();readResolve=null;pending=restoreSurvey();input.change();for(let turn=0;turn<20&&!readResolve;turn++)await Promise.resolve();readResolve("Synthetic backup");for(let turn=0;turn<20&&!modalCalls;turn++)await Promise.resolve();assert.equal(modalCalls,1);assert.equal(asked.aborted,false);activeController.abort();assert.equal(asked.aborted,true);confirmResolve(true);await pending;assert.equal(writes,0);assert.equal(storageOperation().last.outcome,"cancelled");
 console.log("scenario complete");
})().catch(error=>{console.error(error);process.exitCode=1;});
''')

    def test_destructive_confirmations_are_owned_before_command_send(self):
        self.run_node([storage_owner(), declaration("compactSurvey"), declaration("deleteArchive", "70-project-detail.js")], r'''
let activeController=new AbortController(),resolveConfirm,options,writes=0;
const modal=value=>{options=value;return new Promise(resolve=>resolveConfirm=resolve);};
const tr=(key,fallback)=>fallback,trText=tr,trackingAction=()=>{writes++;},showError=error=>{throw error;},rejectionInfo=error=>({text:String(error)}),libraryCount=count=>String(count);
(async()=>{
 await storageOperationReconcile();
 let pending=compactSurvey();assert.equal(options.signal.aborted,false);activeController.abort();assert.equal(options.signal.aborted,true);resolveConfirm(true);await pending;assert.equal(writes,0);assert.equal(storageOperation().state,"idle");
 activeController=new AbortController();pending=deleteArchive({id:"full/archive/id",name:"Synthetic <&>"});assert.equal(storageOperation().kind,"delete_archive");assert.equal(options.signal.aborted,false);assert.equal(options.danger,true);assert(options.fields[0].validate("Synthetic <&>"));assert(!options.fields[0].validate("Synthetic"));activeController.abort();assert.equal(options.signal.aborted,true);resolveConfirm({confirm:"Synthetic <&>"});await pending;assert.equal(writes,0);assert.equal(storageOperation().state,"idle");
 console.log("scenario complete");
})().catch(error=>{console.error(error);process.exitCode=1;});
''')

    def test_archive_verification_distinguishes_invalid_unknown_and_old_owner(self):
        self.run_node([storage_owner(), declaration("verifyArchive")], r'''
let answer,resolveRead,mode="reply",success=0,errors=0,activeController=null;
const trackingAction=()=>mode==="held"?new Promise(resolve=>resolveRead=resolve):mode==="network"?Promise.reject(Error("connection lost")):Promise.resolve(answer);
const tr=(key,fallback)=>fallback,capacityText=(text,values)=>text.replace("{name}",values.name),rejectionInfo=error=>({text:error.message}),showSuccess=()=>success++,showError=()=>errors++;
(async()=>{
 await storageOperationReconcile();
 for(const [reply,state] of [[{valid:true},"ok"],[{valid:false,error:"checksum_mismatch"},"fail"],[{},"warn"]]){answer=reply;let outcome;await verifyArchive({id:"archive/id",name:"Synthetic"},{onResult:value=>outcome=value});assert.equal(outcome.state,state);if(reply.error)assert(outcome.text.includes(reply.error));}
 mode="network";let outcome;await verifyArchive({id:"archive/id",name:"Synthetic"},{onResult:value=>outcome=value});assert.equal(outcome.state,"warn");assert(!outcome.text.includes("Invalid archive"));
 mode="held";const owner=new AbortController();let callbacks=0;const pending=verifyArchive({id:"archive/id",name:"Synthetic"},{signal:owner.signal,onResult:()=>callbacks++});owner.abort();for(let turn=0;turn<20&&!resolveRead;turn++)await Promise.resolve();resolveRead({valid:false});await pending;assert.equal(callbacks,0);assert.equal(success,0);assert.equal(errors,0);assert.equal(storageOperation().last.outcome,"succeeded");
 console.log("scenario complete");
})().catch(error=>{console.error(error);process.exitCode=1;});
''')


APP_JS = (ROOT / "app.js").read_text()


class ProjectLibraryChrome(unittest.TestCase):
    """S07 (plan #116 E1 Task 1.1): one heading through the shell, the header action, link tabs and the backup bridge."""

    def test_library_has_one_heading_and_one_header_action(self):
        library = declaration("renderProjectLibrary")
        self.assertEqual(library.count("shell.setHeader("), 1)
        header = library[library.index("shell.setHeader("):]
        header = header[:header.index("})") + 2]
        for part in ('kind:"root"', 'title:routeTitle("projects")', "back:null", "action:", "signal"):
            self.assertIn(part, header)
        self.assertEqual(library.count("ui.tabs("), 1)
        self.assertIn('href:"/#projects"', library)
        self.assertIn('href:"/#archive"', library)
        for absent in ("screen-toolbar", "ui.sectionLabel(", "projects.open_help", '"+ New project"',
                       'nav",{class:"project-library-tabs"'):
            self.assertNotIn(absent, library)

    def test_backup_bridge_is_one_named_function(self):
        text = (ROOT / "src" / "60-projects.js").read_text()
        self.assertEqual(len(re.findall(r"^function libraryBackupBridge\(", text, re.M)), 1)
        self.assertEqual(declaration("renderProjectLibrary").count("libraryBackupBridge("), 1)
        self.assertEqual(APP_JS.count('"/api/tracking/export?format=backup"'), 1)
        self.assertIn('"/api/tracking/export?format=backup"', declaration("libraryBackupBridge"))


def app_declaration(prefix):
    """One declaration of the built app.js (the shipped tr calls keep no English fallback, Z1d)."""
    lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError("declaration missing or not unique: " + prefix)
    if not lines[0].endswith("{"):
        return lines[0]
    start = APP_JS.index("\n" + prefix) + 1
    return APP_JS[start:APP_JS.index("\n}\n", start) + 2]


@unittest.skipUnless(NODE, "Node unavailable")
class ProjectRows(unittest.TestCase):
    """S07-4/6 (plan #116 E1 Task 1.2): one row per project with its menu, the active project first, the short device date."""

    def run_app(self, prefixes, script):
        program = "const assert=require('assert');\n" + DICTIONARY_PRELUDE + "\n".join(app_declaration(p) for p in prefixes) + "\n" + script
        result = subprocess.run([NODE, "-e", STRICT + program], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_row_sub_line_uses_counts_and_the_short_device_date(self):
        self.run_app(("const tr=", "const trText=", "const V2_DE=", "function localText(", "const quantity=", "function deviceDateText(",
                      "const libraryCount=", "function projectRowSub("), r'''
const sec=Date.UTC(2026,9,31,12)/1000-946684800,v=RtkI18n.v2de;
RtkI18n.setLanguage("en");
assert.equal(projectRowSub({line_count:1,point_count:2,updated_at:sec}),"1 line · 2 object points · 2026-10-31");
assert.equal(projectRowSub({line_count:0,point_count:0,created_at:sec}),RtkI18n.dictionaries.en["projects.empty"]+" · 2026-10-31");
assert.equal(projectRowSub({line_count:3,point_count:1}),"3 lines · 1 object point · —");
assert.equal(projectRowSub({line_count:3,point_count:1,updated_at:0,created_at:0}),"3 lines · 1 object point · —");
RtkI18n.setLanguage("de");
assert.equal(projectRowSub({line_count:1,point_count:2,updated_at:sec}),"1 "+v["line"]+" · 2 "+v["object points"]+" · 31.10.2026");
assert.equal(projectRowSub({line_count:0,point_count:0,created_at:sec}),RtkI18n.dictionaries.de["projects.empty"]+" · 31.10.2026");
for(const sub of [projectRowSub({line_count:1,point_count:2,updated_at:sec,progress:"finished",last_quality_accepted:true})])assert(!/finished|accepted|ago|min/.test(sub),sub);
''')

    def test_active_project_comes_first_then_catalog_order(self):
        self.run_app(("function projectOrder(",), r'''
const p1={id:"p1"},p2={id:"p2"},p3={id:"p3"},ids=tracking=>projectOrder(tracking).map(item=>item.id);
assert.deepStrictEqual(ids({active_project_id:"p2",projects:[p1,p2,p3]}),["p2","p1","p3"]);
assert.deepStrictEqual(ids({projects:[p1,p2,p3]}),["p1","p2","p3"]);
assert.deepStrictEqual(ids({active_project_id:"gone",projects:[p1,p2,p3]}),["p1","p2","p3"]);
assert.deepStrictEqual(ids({active_project_id:"p1"}),[]);
''')

    def test_project_card_source_keeps_the_hooks(self):
        card = declaration("projectCard")
        for part in ("ui.listRow(", "menu:{", '"project-card-wrap"', 'classList.add("project-card")', 'classList.add("project-menu")',
                     "dataset.projectMenu=", "frameNoticeInfo(next)", '"data-notice":"frames"', '"data-notice":"quality"', "openProjectMenu("):
            self.assertIn(part, card)
        self.assertNotIn("when(", card)
        self.assertNotIn("function projectMenuButton(", APP_JS)
        self.assertNotIn("const when=", APP_JS)
        for path in sorted((ROOT / "src").glob("*.js")):
            self.assertNotIn(".catch(showError)", path.read_text(), path.name)


FIRST_START_STUBS = r'''
RtkI18n.setLanguage("en");
const order=[],handlers={},timers=new Set(),addEventListener=(name,fn,options)=>{const list=handlers[name]||=[];list.push(fn);if(options&&options.signal)options.signal.addEventListener("abort",()=>list.splice(list.indexOf(fn),1),{once:true});};
let requestSerial=0,pollTimer=0,activeController=new AbortController();const liveSource={stop(){}},setConnection=()=>{};
const document={hidden:false},currentRoute=()=>({path:"projects"}),livePollIntervalMs=()=>5000,liveView=()=>({link:"live"}),pillState=view=>view.link;
const store={state:{live:null},listeners:new Set(),subscribe(fn){this.listeners.add(fn);return()=>{order.push("unsubscribe");this.listeners.delete(fn);};}};
const setInterval=()=>{const id={};timers.add(id);return id;},clearInterval=id=>{order.push("clear");timers.delete(id);};
const find=(root,tag)=>{for(const child of root.children||[]){if(child.tag===tag)return child;const hit=find(child,tag);if(hit)return hit;}return null;};
const el=(tag,attrs={},...children)=>({tag,...attrs,hidden:false,children:children.flat().filter(Boolean),querySelector(selector){return find(this,selector);}});
const h=(tag,attrs,...children)=>el(tag,attrs,...children);
const replace=(target,...children)=>{order.push("paint");target.children=children.flat();};
const ui={button:(kind,options)=>el("button",{kind,...options}),stateMark:state=>({tag:"mark",state})};
const createProject=()=>{},restoreSurvey=()=>{};
'''


@unittest.skipUnless(NODE, "Node unavailable")
class FirstStart(unittest.TestCase):
    """S41-3 (plan #116 E1 Task 1.3): the first start without a project, one state with one action and a live checklist."""

    ROWS = ("const tr=", "const trText=", "const fixLabel=", "const fmt=", "function firstStartRows(")

    def run_app(self, prefixes, script, stubs=""):
        program = ("const assert=require('assert');\n" + DICTIONARY_PRELUDE + stubs + "\n" +
                   "\n".join(app_declaration(p) for p in prefixes) + "\n" + script)
        result = subprocess.run([NODE, "-e", STRICT + program], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_checklist_rows_follow_the_live_snapshot(self):
        self.run_app(self.ROWS, r'''
RtkI18n.setLanguage("en");const d=RtkI18n.dictionaries.en,states=rows=>rows.map(row=>row[0]);
const good={current_fix:{qual:4},rtcm:{epoch_age_sec:1,stale:false},measurement_defaults:{antenna_height_m:1.8}};
// The pill's decision, never the packet's own age: held is never ok, even with a fresh RTK fix in the packet.
let rows=firstStartRows(good,"held");assert.deepStrictEqual(rows[0],["stale",d["projects.first_held"]]);assert.equal(rows[1][0],"warn");
rows=firstStartRows(good,"live");assert.deepStrictEqual(states(rows),["ok","ok","ok"]);assert(rows[0][1].startsWith(d["projects.first_receiver"].split("{fix}")[0]));
assert.equal(rows[1][1],d["projects.first_corrections"].replace("{age}","1.0"));assert.equal(rows[2][1],d["projects.first_antenna"].replace("{height}","1.800 m"));assert.equal(rows[2][2],true);
for(const link of ["lost","error","connecting"]){rows=firstStartRows(good,link);assert.deepStrictEqual(rows[0],["na",d["projects.first_no_link"]],link);assert.equal(rows[1][0],"warn",link);}
assert.equal(firstStartRows({...good,current_fix:{qual:1}},"live")[0][0],"warn");
rows=firstStartRows({...good,measurement_defaults:{antenna_height_m:0}},"live");assert.deepStrictEqual(rows[2],["warn",d["projects.first_antenna_check"].replace("{height}","0.000 m"),true]);
assert.equal(firstStartRows({current_fix:{qual:4}},"live")[2][1],d["projects.first_antenna_check"].replace("{height}","—"));
assert.equal(firstStartRows({...good,rtcm:{epoch_age_sec:1,stale:true}},"live")[1][0],"warn");
assert.equal(firstStartRows({...good,rtcm:{stale:false}},"live")[1][0],"warn");
assert.deepStrictEqual(states(firstStartRows(null,"lost")),["na","warn","warn"]);
''')

    def test_abort_paints_the_unavailable_state_before_cleanup(self):
        # The real offline statement of src/99-boot.js aborts the route owner; the page stays (N8).
        boot = (ROOT / "src" / "99-boot.js").read_text()
        offline = re.search(r'addEventListener\("offline",\(\)=>\{[^}]*\}\);', boot).group(0)
        self.run_app(self.ROWS + ("function projectsFirstStart(",), offline + r'''
store.state.live={current_fix:{qual:4},rtcm:{epoch_age_sec:1,stale:false},measurement_defaults:{antenna_height_m:1.8}};
const node=projectsFirstStart(activeController.signal),row=()=>node.querySelector("ul").children[0];
node.update(store.state.live);assert.equal(row().children[0].state,"ok");assert.equal(store.listeners.size,1);assert.equal(timers.size,1);
for(const handler of handlers.offline)handler();
assert.equal(row().children[0].state,"na","the last paint says there is no current data");
assert.equal(row().children[1].textRaw,RtkI18n.dictionaries.en["projects.first_no_link"]);
assert.equal(store.listeners.size,0,"the subscription is gone");assert.equal(timers.size,0,"the tick is gone");
assert.deepStrictEqual(order.slice(-3),["paint","unsubscribe","clear"],"paint first, then clean up");
''', stubs=FIRST_START_STUBS)

    def test_pagehide_ends_the_checklist_and_hidden_updates_are_rejected(self):
        # R-213 finding 1: the checklist also ends with the document (pagehide), not only with the route.
        self.run_app(self.ROWS + ("function projectsFirstStart(",), r'''
const paints=()=>order.filter(step=>step==="paint").length;
store.state.live={current_fix:{qual:4},rtcm:{epoch_age_sec:1,stale:false},measurement_defaults:{antenna_height_m:1.8}};
const node=projectsFirstStart(activeController.signal),row=()=>node.querySelector("ul").children[0];
node.update(store.state.live);assert.equal(row().children[0].state,"ok");assert.equal((handlers.pagehide||[]).length,1,"one pagehide listener");
for(const handler of [...handlers.pagehide])handler();
assert.equal(row().children[0].state,"na","the document's end paints no current data");
assert.equal(store.listeners.size,0,"no store listener after pagehide");assert.equal(timers.size,0,"no tick after pagehide");
assert.equal(handlers.pagehide.length,0,"the pagehide listener goes with the checklist");
const after=paints();document.hidden=true;store.state.live={current_fix:{qual:5},rtcm:{epoch_age_sec:2,stale:false},measurement_defaults:{antenna_height_m:1.5}};
for(const fn of [...store.listeners])fn(store.state);node.update(store.state.live);
document.hidden=false;node.update(store.state.live);activeController.abort();
assert.equal(paints(),after,"no paint after pagehide");
''', stubs=FIRST_START_STUBS)

    def test_hidden_document_rejects_a_store_update(self):
        self.run_app(self.ROWS + ("function projectsFirstStart(",), r'''
const paints=()=>order.filter(step=>step==="paint").length;
store.state.live={current_fix:{qual:4},rtcm:{epoch_age_sec:1,stale:false},measurement_defaults:{antenna_height_m:1.8}};
const node=projectsFirstStart(activeController.signal),row=()=>node.querySelector("ul").children[0];
node.update(store.state.live);const before=paints();
document.hidden=true;store.state.live={current_fix:{qual:1}};for(const fn of [...store.listeners])fn(store.state);
assert.equal(paints(),before,"a hidden document is not painted");assert.equal(row().children[0].state,"ok");
''', stubs=FIRST_START_STUBS)


def owner_scenarios(*names):
    """Named scenarios of tests/storage_owner_probe.js (the plan's probe harness on the real declarations), one report each."""
    result = subprocess.run([NODE, str(ROOT / "tests" / "storage_owner_probe.js"), "--only", ",".join(names)], cwd=ROOT,
                            capture_output=True, text=True, timeout=240)
    if result.returncode != 0:
        raise AssertionError(result.stderr[-4000:])
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def describe_scenario(report):
    lines = ["%s · %s" % (report["id"], report["title"])]
    lines += ["  %s %s%s" % ("PASS" if ok else "FAIL", label, " — " + detail if detail else "")
              for ok, label, detail in report["checks"]]
    lines += ["  VIOLATION " + text for text in report["violations"]]
    lines += ["  trace: " + text for text in (report.get("trace") or [])[-60:]]
    return "\n".join(lines)


@unittest.skipUnless(NODE, "Node unavailable")
class CreateProjectFlow(unittest.TestCase):
    """Plan #116 E3 (S32-1): "New project" on the real declarations through tests/storage_owner_probe.js. Each select case
    runs both orders - the change while the select awaits its CSRF token (no select) and after it was emitted (it stands)."""

    def assertScenarios(self, *names):
        reports = owner_scenarios(*names)
        self.assertEqual([report["id"] for report in reports], list(names))
        for report in reports:
            with self.subTest(scenario=report["id"]):
                self.assertTrue(report["checks"], report["id"] + ": no check ran")
                self.assertTrue(report["ok"], describe_scenario(report))

    def test_create_and_activate_then_the_project_page(self):
        self.assertScenarios("E3-ACTIVATE")

    def test_switch_off_only_creates(self):
        self.assertScenarios("E3-SWITCH-OFF")

    def test_an_open_line_locks_the_switch_with_its_reason(self):
        self.assertScenarios("E3-OPEN-LINE")

    def test_a_refused_select_says_created_but_not_activated(self):
        self.assertScenarios("E3-SELECT-REFUSED")

    def test_a_refused_create_shows_the_firmware_text_and_reads_nothing(self):
        self.assertScenarios("E3-CREATE-REFUSED")

    def test_leaving_before_the_submit_sends_nothing(self):
        self.assertScenarios("E3-LEAVE")

    def test_select_is_not_sent_when_the_catalogue_alone_names_another_active_project(self):
        self.assertScenarios("C5")

    def test_select_is_not_sent_when_the_live_data_alone_names_another_active_project(self):
        self.assertScenarios("N6-LIVE")

    def test_select_is_not_sent_when_the_device_restarted_meanwhile(self):
        self.assertScenarios("N6-BOOT")

    def test_select_is_not_sent_when_the_page_ends_meanwhile(self):
        self.assertScenarios("N6-PAGE")

    def test_select_is_not_sent_when_a_newer_create_run_starts_meanwhile(self):
        self.assertScenarios("N6-NEWER")

    def test_the_epoch_keeps_its_sources_apart(self):
        self.assertScenarios("EPOCH")

    def test_create_carries_the_page_signal(self):
        self.assertScenarios("N6-CREATE")

    def test_create_and_select_end_with_the_document(self):
        self.assertScenarios("U23-create", "U23-select")

    def test_an_older_create_answer_never_replaces_a_newer_activation(self):
        self.assertScenarios("U25")

    def test_the_new_project_choice_supersedes_an_older_activation(self):
        self.assertScenarios("U26-NEW")

    def test_local_refusal_while_a_reactivation_runs_is_a_refusal(self):
        self.assertScenarios("K1")

    def test_older_run_never_selects_after_a_newer_run(self):
        self.assertScenarios("R1-3")

    # Task 3.2: lost answers - never resent, never guessed, a read afterwards is an observation.
    def test_lost_create_shows_candidates_and_never_selects(self):
        self.assertScenarios("LOST-CREATE")

    def test_lost_create_counts_only_new_ids_of_its_name_and_a_read_before_completion(self):
        self.assertScenarios("R1-2")

    def test_lost_create_counts_against_the_list_the_page_knew(self):
        self.assertScenarios("LOST-CREATE-BASE")

    def test_lost_create_across_a_device_restart_asks_and_chooses_nothing(self):
        self.assertScenarios("LOST-CREATE-RESTART")

    def test_recovery_of_an_older_run_neither_filters_nor_navigates(self):
        self.assertScenarios("N6-OLDER-RECOVERY")

    def test_lost_select_answer_reads_the_active_project(self):
        self.assertScenarios("LOST-SELECT")

    # Fix round 1 (review of E3): P2-1 to P2-4.
    def test_lost_create_from_the_archive_goes_to_current_with_the_filter(self):
        self.assertScenarios("LOST-CREATE-ARCHIVE")

    def test_a_retired_select_error_leaves_no_running_notice(self):
        self.assertScenarios("RETIRED-SELECT")

    # R-243 (fix round 1 of R-240): a retired run's recovery seeds no cache and renders nothing.
    def test_a_retired_lost_create_run_seeds_nothing(self):
        self.assertScenarios("LOST-CREATE-RETIRED")

    def test_the_switch_explanation_follows_the_switch(self):
        self.assertScenarios("E3-SWITCH-TEXT")

    def test_pagehide_closes_the_sheet_and_settles_the_flow(self):
        self.assertScenarios("E3-PAGEHIDE-SHEET")

    def test_the_create_writes_once_through_the_choice_owner(self):
        create = declaration("createProject")
        self.assertEqual(create.count("action:\"create_project\""), 1)
        self.assertEqual(create.count("selectProject("), 1)
        self.assertIn("choice=activate&&projectChoice(run.signal)", create)
        self.assertIn("if(!owned())run.abort();", create)
        # Finding 25: a retired run's create answer loses its live data before it is adopted, nothing else in between.
        self.assertIn('made=await api.post("/api/tracking",{action:"create_project",name,activate:false},bound);'
                      "if(run.signal.aborted)delete made.tracking_live;applyTrackingMutation(made);", create)
        # Finding 23: the run ends with its page and its document; the listeners go with the flow.
        self.assertIn('signal.addEventListener("abort",end,bound);addEventListener("pagehide",end,bound);', create)
        self.assertIn("}finally{life.abort();", create)
        # created_active only after the own answer of the select.
        self.assertEqual(create.count("projects.created_active"), 1)
        self.assertLess(create.index("await selectProject("), create.index("projects.created_active"))


def source_declaration(prefix, source="60-projects.js"):
    """One declaration of a source file by its line prefix (single line, or a block that ends with a line '}')."""
    text = (ROOT / "src" / source).read_text()
    match = re.search(r"^" + re.escape(prefix), text, re.M)
    if not match:
        raise AssertionError("declaration missing: " + prefix)
    start = match.start()
    line_end = text.index("\n", start)
    if not text[start:line_end].endswith("{"):
        return text[start:line_end + 1]
    return text[start:text.index("\n}\n", start) + 3]


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveRows(unittest.TestCase):
    """S08-1/3 (plan #116 E4 Task 4.1): one row per archive, its fixed meta line and the two desktop controls."""

    def test_meta_order_points_lines_date_size(self):
        prefixes = ("const tr=", "const trText=", "const V2_DE=", "function localText(", "const quantity=", "const fmt=",
                    "function deviceDateText(", "const libraryCount=", "function exportSizeText(", "function archiveMeta(")
        program = ("const assert=require('assert');\n" + DICTIONARY_PRELUDE + "\n".join(app_declaration(p) for p in prefixes) + r'''
const sec=Date.UTC(2026,9,31,12)/1000-946684800,v=RtkI18n.v2de,item={point_count:3,line_count:1,archived_at:sec,size_bytes:1024,schema_version:5};
RtkI18n.setLanguage("en");
assert.equal(archiveMeta(item),"3 points · 1 line · 2026-10-31 · 1 kB");
assert.equal(archiveMeta({point_count:0,line_count:0,archived_at:0,size_bytes:0}),"0 points · 0 lines · — · 0 kB");
assert.equal(archiveMeta({size_bytes:-1}),"— points · — lines · — · —");
RtkI18n.setLanguage("de");
assert.equal(archiveMeta(item),"3 "+v["points"]+" · 1 "+v["line"]+" · 31.10.2026 · 1 kB");
for(const text of [archiveMeta(item),archiveMeta({}),archiveMeta({point_count:NaN,line_count:-1,size_bytes:NaN})])assert(!/schema|Schema|undefined|NaN/.test(text),text);
''')
        result = subprocess.run([NODE, "-e", STRICT + program], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_archive_row_source_keeps_the_hooks(self):
        card = declaration("archiveCard")
        for part in ("ui.listRow(", "menu:", 'class:"archive-card"', "archiveMeta(next)", 'dataset.archiveAction="reactivate"',
                     "reactivateArchive(current)", "openArchiveSheet(current,signal)", 'subtitle:tr("projects.reactivate_time"',
                     "node.updateArchive=", "node.syncRun="):
            self.assertIn(part, card)
        self.assertEqual(card.count("stakeoutArchiveMark(next)"), 1)
        for absent in ("ui.card(", "archive-actions", "archive-info", "schema", "deleteArchive(", "verifyArchive("):
            self.assertNotIn(absent, card)


# The sheet's Kit boundary: a dialog that closes with its signal and resolves only once the test settles its history step.
ARCHIVE_SHEET_STUBS = r'''
let leavingDocument=false,route="archive",blocked=null,verifyHeld=null;const settles=[],dialogs=[],calls=[],pagehide=[];
const currentRoute=()=>({path:route}),storageOperationBlocked=()=>blocked,localText=value=>value,showError=error=>{throw error;};
const addEventListener=(name,fn,options)=>{if(name!=="pagehide")return;pagehide.push(fn);options.signal.addEventListener("abort",()=>pagehide.splice(pagehide.indexOf(fn),1),{once:true});};
const libraryCount=(count,one,many)=>count+" "+(count===1?one:many),deviceDateText=()=>"2026-10-31",exportSizeText=()=>"1 kB";
const node=(tag,attrs={},children=[])=>{const made={tag,attrs,children:children.filter(Boolean),dataset:{},hidden:!!attrs.hidden,textContent:attrs.text||"",setAttribute(name,value){this.attrs[name]=value;}};for(const [key,value] of Object.entries(attrs))if(key.startsWith("data-"))made.dataset[key.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=value;return made;};
const h=(tag,attrs,...children)=>node(tag,attrs,children);
const ui={
 stateMark(state,options={}){const made=node("mark");made.state=state;made.update=next=>{if(!(options.signal&&options.signal.aborted))made.state=next.state;};return made;},
 listRow(options){const made=node("div");made.model={...options};made.update=next=>Object.assign(made.model,next);return made;},
 button(kind,options){const made=node("button");made.kind=kind;made.model={...options};made.update=next=>Object.assign(made.model,next);made.click=()=>made.model.disabled||made.model.signal.aborted?undefined:made.model.onActivate();return made;},
 sheet(options){const made=node("dialog"),closers=[];let resolve;made.options=options;made.open=true;made.result=new Promise(done=>resolve=done);
  made.addEventListener=(name,fn)=>{if(name==="close")closers.push(fn);};
  made.close=value=>{if(!made.open)return;made.open=false;made.returnValue=value;closers.splice(0).forEach(fn=>fn());settles.push(()=>resolve(null));};
  options.onCreate(made);dialogs.push(made);if(options.signal.aborted)made.close("cancel");else options.signal.addEventListener("abort",()=>made.close("cancel"),{once:true});return made;}};
const reactivateArchive=item=>{calls.push(["reactivate",item.id]);},deleteArchive=item=>{calls.push(["delete",item.id]);};
const verifyArchive=(item,options)=>new Promise(resolve=>{verifyHeld=outcome=>{options.onResult(outcome);resolve();};});
const tick=async()=>{for(let i=0;i<20;i++)await Promise.resolve();};
const settle=async()=>{await tick();for(const fn of settles.splice(0))fn();await tick();};
const item={id:"archive/1",name:"Synthetic <&>",point_count:3,line_count:1,size_bytes:1024};
const action=(dialog,name)=>dialog.options.content.find(entry=>entry&&entry.dataset.archiveAction===name);
const open=page=>{const state={ended:false};openArchiveSheet(item,page.signal).then(()=>{state.ended=true;});return {state,dialog:dialogs[dialogs.length-1]};};
'''


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveSheet(unittest.TestCase):
    """S08-5 (plan #116 E4 Task 4.1): one sheet with Reactivate · Download · Verify · result · Delete; a chosen action runs after
    the sheet's history step, only while the page, the document and the archive route live (W19); a verify result paints only
    into an open sheet (W20)."""

    PARTS = ("function libraryText(", "function pageLife(", "function archiveMeta(", "let archiveSheetOwner=", "async function openArchiveSheet(")

    def run_sheet(self, script):
        program = ("const assert=require('assert');\n" + tr_stub() + ARCHIVE_SHEET_STUBS +
                   "".join(source_declaration(p) for p in self.PARTS) + "(async()=>{\n" + script +
                   "\n" + DONE_LINE + "\n})().catch(error=>{console.error(error);process.exitCode=1;});")
        run_to_completion(self, program)

    def test_sheet_offers_the_four_actions_in_order(self):
        self.run_sheet(r'''
const page=new AbortController(),{dialog}=open(page);
assert.equal(dialog.options.title,item.name);assert.equal(dialog.options.submit,null);assert.equal(dialog.options.className,"archive-sheet");
assert.equal(dialog.options.description,"3 points · 1 line · 2026-10-31 · 1 kB");
const content=dialog.options.content.map(entry=>entry.dataset.archiveAction||entry.attrs.class);
assert.deepStrictEqual(content,["reactivate","download","verify","archive-result","delete"]);
assert.deepStrictEqual(["reactivate","verify","delete"].map(name=>action(dialog,name).kind),["primary","secondary","danger"]);
assert.equal(action(dialog,"download").attrs.href,"/api/tracking/export?format=archive&archive_id=archive%2F1");
assert.equal(action(dialog,"reactivate").model.subtitle,tr("projects.reactivate_note"));assert.equal(action(dialog,"verify").model.subtitle,tr("projects.verify_note"));
assert.equal(dialog.options.content[3].hidden,true,"no result before a verify");
''')

    def test_chosen_action_runs_only_after_history_on_the_archive_route(self):
        self.run_sheet(r'''
let page=new AbortController(),opened=open(page);
action(opened.dialog,"delete").click();assert.equal(opened.dialog.open,false);await tick();
assert.deepStrictEqual(calls,[],"nothing before the history step");await settle();
assert.deepStrictEqual(calls,[["delete","archive/1"]]);assert.equal(opened.state.ended,true);assert.equal(pagehide.length,0,"no pagehide listener left");
// The route changes between the close and the history step: nothing runs.
calls.length=0;opened=open(page);action(opened.dialog,"reactivate").click();route="projects";await settle();assert.deepStrictEqual(calls,[]);route="archive";
// pagehide between the close and the history step: nothing runs.
opened=open(page);action(opened.dialog,"delete").click();for(const fn of [...pagehide])fn();await settle();assert.deepStrictEqual(calls,[]);assert.equal(opened.state.ended,true);
// The document is leaving: nothing runs.
opened=open(page);action(opened.dialog,"reactivate").click();leavingDocument=true;await settle();assert.deepStrictEqual(calls,[]);leavingDocument=false;
''')

    def test_page_end_or_pagehide_closes_the_open_sheet(self):
        self.run_sheet(r'''
for(const end of ["page","pagehide"]){
 const page=new AbortController(),opened=open(page);assert.equal(pagehide.length,1,end+": one pagehide listener");
 if(end==="page")page.abort();else for(const fn of [...pagehide])fn();
 assert.equal(opened.dialog.open,false,end+": the sheet closes");action(opened.dialog,"delete").click();await settle();
 assert.deepStrictEqual(calls,[],end+": no action");assert.equal(opened.state.ended,true,end+": the flow ends");assert.equal(pagehide.length,0,end+": no listener left");
}
const page=new AbortController();page.abort();const before=dialogs.length;await openArchiveSheet(item,page.signal);assert.equal(dialogs.length,before,"no sheet for an ended page");
''')

    def test_one_archive_sheet_at_a_time(self):
        self.run_sheet(r'''
const page=new AbortController(),first=open(page);open(page);assert.equal(dialogs.length,1,"no second sheet");
first.dialog.close("cancel");await settle();open(page);assert.equal(dialogs.length,2,"a sheet again after the first closed");
''')

    def test_late_verify_result_after_close_is_dropped(self):
        self.run_sheet(r'''
const page=new AbortController();let opened=open(page);const result=opened.dialog.options.content[3];
action(opened.dialog,"verify").click();assert.equal(result.hidden,false);assert.equal(result.children[0].state,"busy");
opened.dialog.close("cancel");await settle();verifyHeld({state:"fail",text:"Invalid archive: synthetic"});
assert.equal(result.children[0].state,"busy","the closed sheet is not painted");assert.equal(result.children[1].textContent,tr("projects.checking"));
opened=open(page);const live=opened.dialog.options.content[3];action(opened.dialog,"verify").click();verifyHeld({state:"ok",text:"verified"});
assert.equal(live.children[0].state,"ok");assert.equal(live.children[1].textContent,"verified");assert.deepStrictEqual(calls,[],"verify keeps the sheet open");
''')

    def test_a_blocked_owner_disables_reactivate_and_delete_with_its_reason(self):
        self.run_sheet(r'''
blocked="Synthetic storage run";const page=new AbortController(),{dialog}=open(page);
for(const name of ["reactivate","delete"]){const button=action(dialog,name);assert.equal(button.model.disabled,true,name);assert.equal(button.model.reason,blocked,name);}
assert(!action(dialog,"verify").model.disabled,"verify asks the owner itself and shows its answer");
''')


def owner_source():
    """The storage owner of plan #116 E0 up to its runner (real declarations, without stubs)."""
    text = (ROOT / "src" / "60-projects.js").read_text()
    start = re.search(r"^// May the device have applied", text, re.M).start()
    return text[start:text.index("\n", re.search(r"^async function maintenanceAction\(", text, re.M).start()) + 1]


# The archive actions on the real owner, runner, row, sheet and entries (60, 70) with a virtual clock for the observation
# spacing, the Kit stubs of ARCHIVE_SHEET_STUBS (without their action stubs) and a device that answers per test: answer is
# a value, an Error, or "hold" (the test settles it with release/refuse).
ARCHIVE_OUTCOME_STUBS = ARCHIVE_SHEET_STUBS.replace(
    'const reactivateArchive=item=>{calls.push(["reactivate",item.id]);},deleteArchive=item=>{calls.push(["delete",item.id]);};\n', "").replace(
    "const verifyArchive=(item,options)=>new Promise(resolve=>{verifyHeld=outcome=>{options.onResult(outcome);resolve();};});\n", "").replace(
    "const libraryCount=(count,one,many)=>count+\" \"+(count===1?one:many),", "const ").replace(
    ",storageOperationBlocked=()=>blocked", "") + r'''
let now=100000,activeController=new AbortController(),catalog={projects:[],archives:[]},busy=false,answer=null,renders=0,forgets=0,modalOptions=null,modalAnswer=true,release=null,refuse=null;const timers=[],notices=[],writes=[];
Date.now=()=>now;const setTimeout=fn=>{timers.push(fn);return timers.length;},clearTimeout=()=>{};
const store={state:{live:{}}},document={hidden:false,addEventListener(){}},restartHoldActive=()=>false,PROJECT_READ_TIMEOUT=20000,FEEDBACK_NOTICE_MS=2,FEEDBACK_SUCCESS_MS=1;
const showFeedback=value=>notices.push(value),showSuccess=text=>notices.push({kind:"ok",text}),forgetTrackingCache=()=>{forgets++;},renderRoute=()=>{renders++;},reportLegacySkipped=result=>result;
const stakeoutArchiveMark=()=>null,capacityText=(text,values)=>text.replace(/\{(\w+)\}/g,(_,key)=>values[key]??""),rejectionInfo=error=>({text:error.message}),quantity=(count,one,many)=>count+" "+(Number(count)===1?one:many);
const api={json:async path=>{if(path.startsWith("/api/tracking/line"))throw busy?Object.assign(Error("Storage maintenance in progress."),{status:503,code:"storage_busy"}):Object.assign(Error("Line not found."),{status:404});return structuredClone(catalog);}};
const modal=async options=>{modalOptions=options;return modalAnswer;};
const reply=async(action,fields)=>{writes.push([action,fields]);const next=answer;if(next==="hold")return new Promise((resolve,reject)=>{release=resolve;refuse=reject;});if(next instanceof Error)throw next;return next;};
const trackingAction=(action,fields)=>reply(action,fields),runReactivation=item=>reply("reactivate_archive",{archive_id:item.id});
const failure=(status,code,message)=>Object.assign(Error(message),{status,code}),lost=()=>Object.assign(Error("connection lost"),{name:"TypeError"});
const observe=async()=>{now+=5000;for(const fn of timers.splice(0))fn();await storageOperationReconcile();await tick();};
const dock=()=>notices.filter(entry=>entry.key==="maintenance").map(entry=>[entry.kind,entry.text]);
const X={id:"archive-x",project_id:"project-x",name:"Synthetic <&> \"X\"",point_count:7,line_count:1};
'''


class ArchiveActionHarness(unittest.TestCase):
    # The production actions, or a mutant of them (ArchiveActionMutants): {declaration prefix: replacement}.
    MUTANT = {}
    PARTS = ("function libraryText(", "const libraryCount=", "function pageLife(", "function archiveMeta(", "function archiveCard(",
             "let archiveSheetOwner=", "async function openArchiveSheet(", "async function verifyArchive(", "function libraryFollowsOwner(")

    def run_outcomes(self, script):
        program = ("const assert=require('assert');\n" + tr_stub() + ARCHIVE_OUTCOME_STUBS + owner_source() +
                   "".join(source_declaration(p) for p in self.PARTS) +
                   "".join(self.MUTANT.get(p) or source_declaration(p, "70-project-detail.js")
                           for p in ("async function reactivateArchive(", "async function deleteArchive(")) +
                   "(async()=>{\nawait storageOperationReconcile();assert.equal(storageOperation().state,\"idle\");\n" + script +
                   "\n" + DONE_LINE + "\n})().catch(error=>{console.error(error);process.exitCode=1;});")
        run_to_completion(self, program)


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveOutcomes(ArchiveActionHarness):
    """Plan #116 E4 Task 4.2 (finding r1-7): every reported outcome of reactivating and verifying an archive - success only
    on the run's own answer, what a read shows afterwards as an observation, the row marked from the owner and the catalog."""

    def test_cleanup_pending_keeps_the_row_marked(self):
        self.run_outcomes(r'''
answer={cleanup_pending:true};await reactivateArchive(X);
assert.deepStrictEqual(dock(),[["warn",tr("ui.reactivation_cleanup_pending")]]);assert.equal(renders,1);
catalog={projects:[{id:"project-x",name:X.name}],archives:[X]};const row=archiveCard(X,activeController.signal);row.updateArchive(X,catalog);
const status=row.children[0].model.status;assert.deepStrictEqual([status.kind,status.text],["warn",tr("projects.archive_project_active")],"the listed archive says its project is in Current");
''')

    def test_already_active_with_archive_retained(self):
        self.run_outcomes(r'''
answer={already_active:true,archive_retained:true};await reactivateArchive(X);
assert.deepStrictEqual(dock(),[["ok",tr("ui.reactivation_already_retained")]]);
notices.length=0;answer={already_active:true};await reactivateArchive(X);assert.deepStrictEqual(dock(),[["ok",tr("ui.reactivation_already_active")]]);
''')

    def test_restart_with_installation_applied(self):
        self.run_outcomes(r'''
answer=Object.assign(Error("Reactivation was not confirmed."),{reactivationUnknown:true});await reactivateArchive(X);
assert.deepStrictEqual(dock(),[["warn",tr("projects.storage_unknown")]]);assert.equal(storageOperation().state,"unknown");assert.equal(renders,0);
catalog={projects:[{id:"project-x",name:X.name}],archives:[]};await observe();
assert.equal(storageOperation().state,"idle");assert.equal(storageOperation().last.outcome,"unknown","the attempt stays unconfirmed");
assert.deepStrictEqual(dock().slice(-1),[["ok",tr("ui.reactivation_already_active")]],"what the list shows, never reactivated");
''')

    def test_restart_with_installation_not_applied(self):
        self.run_outcomes(r'''
answer=Object.assign(Error("Reactivation was not confirmed."),{reactivationUnknown:true});await reactivateArchive(X);
catalog={projects:[],archives:[X]};await observe();
assert.deepStrictEqual(dock().slice(-1),[["warn",trText("projects.not_applied",null,{name:X.name})]]);
''')

    def test_busy_attempt_shows_the_refusal_and_keeps_the_lock(self):
        self.run_outcomes(r'''
const row=archiveCard(X,activeController.signal);row.updateArchive(X,catalog);
answer=failure(409,"storage_busy","Storage maintenance in progress. Please wait.");busy=true;await reactivateArchive(X);
assert.deepStrictEqual(dock(),[["critical","Storage maintenance in progress. Please wait."]],"the firmware's refusal, no result");
assert.deepStrictEqual([storageOperation().state,storageOperation().reason],["unknown","busy"]);
row.syncRun(storageOperation());assert.deepStrictEqual([row.children[1].model.disabled,row.children[1].model.reason],[true,tr("projects.storage_running")],"Reactivate locked with its reason");
await observe();assert.equal(storageOperation().state,"unknown","503 storage_busy keeps the lock");
busy=false;await observe();assert.equal(storageOperation().state,"idle","404 releases it");row.syncRun(storageOperation());assert.equal(row.children[1].model.disabled,false);
assert.equal(dock().length,1,"no result and no reactivated");assert.equal(renders,0);
''')

    def test_unconfirmed_run_reports_what_the_list_shows(self):
        self.run_outcomes(r'''
answer=Object.assign(Error("Reactivation was not confirmed."),{reactivationUnknown:true});await reactivateArchive(X);
catalog={projects:[{id:"project-x",name:X.name}],archives:[X]};await observe();
assert.deepStrictEqual(dock(),[["warn",tr("projects.storage_unknown")],["ok",tr("ui.reactivation_already_retained")]],"one formatter for done and for the observation");
''')

    def test_own_run_marks_its_row_by_kind(self):
        self.run_outcomes(r'''
const row=archiveCard(X,activeController.signal);row.updateArchive(X,catalog);
for(const [kind,key] of [["reactivate","projects.reactivating"],["delete_archive","projects.deleting"],["verify","projects.checking"]]){
 row.syncRun({state:"running",kind,subject:X.id});const status=row.children[0].model.status;assert.deepStrictEqual([status.kind,status.text],["busy",tr(key)],kind);
 row.syncRun({state:"running",kind,subject:"archive-other"});assert.equal(row.children[0].model.status,null,kind+": another archive's run");}
row.syncRun({state:"idle"});assert.equal(row.children[0].model.status,null);
''')

    def test_own_success_and_firmware_failure(self):
        self.run_outcomes(r'''
answer={};await reactivateArchive(X);assert.deepStrictEqual(dock(),[["ok",capacityText("Project “{name}” reactivated",{name:X.name})]]);
assert.deepStrictEqual([renders,storageOperation().last.outcome],[1,"succeeded"],"the own answer: success and one rebuild");
notices.length=0;answer=Object.assign(Error("Synthetic reactivation failure"),{reactivationFailed:true});await reactivateArchive(X);
assert.deepStrictEqual(dock(),[["critical","Synthetic reactivation failure"]]);assert.deepStrictEqual([renders,storageOperation().state,storageOperation().last.outcome],[1,"idle","refused"],"a failure: the firmware's text, the lock free, no rebuild");
''')

    def test_pagehide_after_send_reports_without_rebuild(self):
        # Review #116 E4 P2-1: the POST is emitted, the document goes (pagehide), then the own success arrives - through the
        # row's Reactivate and through the phone sheet. The dock still reports the run; nothing rebuilds, no listener stays.
        self.run_outcomes(r'''
for(const entry of ["row","sheet"]){
 activeController=new AbortController();notices.length=0;renders=0;answer="hold";release=null;
 if(entry==="row"){const row=archiveCard(X,activeController.signal);row.updateArchive(X,catalog);row.children[1].click();}
 else{const {dialog}=open(activeController);action(dialog,"reactivate").click();await settle();}
 await tick();assert.equal(release!==null,true,entry+": sent");
 for(const fn of [...pagehide])fn();release({});await tick();
 assert.deepStrictEqual(dock().slice(-1),[["ok",capacityText("Project “{name}” reactivated",{name:(entry==="row"?X:item).name})]],entry+": the run's own outcome");
 assert.equal(renders,0,entry+": no rebuild after pagehide");assert.equal(pagehide.length,0,entry+": no listener left");}
''')

    def test_pagehide_before_observed_end_reads_nothing(self):
        # Review #116 E4 P2-1: an unconfirmed run, then pagehide, then the observation "free": the archive's subscription
        # neither reads nor rebuilds once the document went; without pagehide it reads once (control).
        self.run_outcomes(r'''
for(const hide of [false,true]){
 activeController=new AbortController();renders=0;const view={archive:true,cards:new Map()};libraryFollowsOwner(view,activeController.signal);
 answer=lost();await reactivateArchive(X);assert.equal(storageOperation().state,"unknown");
 if(hide)for(const fn of [...pagehide])fn();catalog={projects:[],archives:[X]};await observe();
 assert.equal(storageOperation().state,"idle");assert.equal(renders,hide?0:1,hide?"pagehide: no rebuild":"control: one read");
 if(hide)assert.equal(pagehide.length,0,"no listener left");activeController.abort();}
''')

    def test_listed_archive_without_file(self):
        self.run_outcomes(r'''
answer={valid:false,error:"archive_missing"};const {dialog}=open(activeController);action(dialog,"verify").click();await tick();
const line=dialog.options.content[3];assert.deepStrictEqual([line.children[0].state,line.children[1].textContent],["fail",tr("projects.archive_missing")]);
answer={valid:false,error:"index_checksum_mismatch"};action(dialog,"verify").click();await tick();assert(line.children[1].textContent.includes("index_checksum_mismatch"));
''')


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveDelete(ArchiveActionHarness):
    """Plan #116 E4 Task 4.2: deleting an archive - the question names points and lines, the dock runs "Deleting archive …"
    and its own outcome replaces it; a published deletion is never a failure; a lost answer ends in an observation."""

    def test_confirmation_names_points_and_lines(self):
        self.run_outcomes(r'''
answer={archive_id:X.id,stakeout_cleanup:"done"};await deleteArchive(X);
assert.equal(modalOptions.description,trText("projects.archive_delete_text",null,{name:X.name,points:"7 points",lines:"1 line"}));
assert.equal(modalOptions.danger,true);assert(modalOptions.fields[0].validate(X.name));assert(!modalOptions.fields[0].validate("Synthetic"));
''')

    def test_success_replaces_the_running_note_and_reads_once(self):
        self.run_outcomes(r'''
forgets=0;answer={archive_id:X.id,stakeout_cleanup:"done"};await deleteArchive(X);
assert.deepStrictEqual(dock(),[["running",trText("projects.archive_deleting",null,{name:X.name})],["ok",trText("ui.archive_deleted",null,{name:X.name})]]);
assert.deepStrictEqual([writes.length,forgets,renders],[1,1,1]);
''')

    def test_sets_pending_is_a_success_with_a_note(self):
        self.run_outcomes(r'''
answer={archive_id:X.id,stakeout_cleanup:"pending"};await deleteArchive(X);
assert.deepStrictEqual(dock().slice(-1),[["warn",trText("ui.archive_deleted",null,{name:X.name})+" "+tr("projects.sets_pending")]]);
assert.equal(storageOperation().last.outcome,"succeeded");assert.equal(renders,1);
''')

    def test_refusals_report_without_render(self):
        self.run_outcomes(r'''
for(const [status,code,state] of [[409,"recording_active","idle"],[507,"tracking_storage_failed","idle"],[409,"storage_busy","unknown"]]){
 notices.length=0;answer=failure(status,code,"Synthetic refusal "+code);await deleteArchive(X);
 assert.deepStrictEqual(dock().slice(-1),[["critical","Synthetic refusal "+code]],code);assert.equal(storageOperation().state,state,code);
 assert.equal(dock().length,2,code+": the running note, then the refusal");}
assert.equal(renders,0);
''')

    def test_lost_answer_reads_the_list_again(self):
        self.run_outcomes(r'''
for(const [listed,expected] of [[false,["ok",trText("projects.applied",null,{name:X.name})]],[true,["warn",trText("projects.not_applied",null,{name:X.name})]]]){
 notices.length=0;answer=lost();await deleteArchive(X);assert.deepStrictEqual(dock().slice(-1),[["warn",tr("projects.storage_unknown")]]);
 catalog={projects:[],archives:listed?[X]:[]};await observe();assert.deepStrictEqual(dock().slice(-1),[expected],"an observation, never deleted");}
assert.equal(renders,0);
''')

    def test_leaving_before_confirm_sends_nothing(self):
        self.run_outcomes(r'''
for(const leave of ["page","pagehide"]){
 activeController=new AbortController();let confirm;modalAnswer=new Promise(resolve=>confirm=resolve);const pending=deleteArchive(X);await tick();
 if(leave==="page")activeController.abort();else for(const fn of [...pagehide])fn();
 assert.equal(modalOptions.signal.aborted,true,leave);confirm({confirm:X.name});await pending;
 assert.deepStrictEqual(writes,[],leave);assert.equal(storageOperation().last.outcome,"cancelled",leave);assert.equal(pagehide.length,0,leave+": no listener left");}
''')

    def test_leaving_after_send_reports_without_render(self):
        self.run_outcomes(r'''
for(const leave of ["page","pagehide"])for(const outcome of ["ok","refused"]){
 const label=leave+" "+outcome;activeController=new AbortController();notices.length=0;answer="hold";const pending=deleteArchive(X);await tick();
 assert.equal(writes.length>0&&release!==null,true,label+": sent");if(leave==="page")activeController.abort();else for(const fn of [...pagehide])fn();
 if(outcome==="ok")release({archive_id:X.id,stakeout_cleanup:"done"});else refuse(failure(409,"recording_active","Synthetic refusal"));await pending;release=null;
 assert.deepStrictEqual(dock().slice(-1),[outcome==="ok"?["ok",trText("ui.archive_deleted",null,{name:X.name})]:["critical","Synthetic refusal"]],label);
 assert.equal(renders,0,label+": no render for an ended page");assert.equal(pagehide.length,0,label+": no listener left");}
''')


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveRunSync(unittest.TestCase):
    """Plan #116 E4 Task 4.3 (W30): each library instance follows the storage owner - every change reaches its rows; an end
    this instance did not cause (out of "unknown", or of a run that began before it) reads the list once; a run it began
    rebuilds through its own action. No tick, no polling of reactivationRun, never the dock."""

    def test_subscription_rereads_only_on_ends_this_view_did_not_cause(self):
        library = declaration("renderProjectLibrary")
        self.assertEqual(library.count("libraryFollowsOwner(view,signal);"), 1)
        for absent in ("setInterval(", "reactivationRun", "feedbackItems"):
            self.assertNotIn(absent, library)
            self.assertNotIn(absent, declaration("archiveCard"))
            self.assertNotIn(absent, declaration("libraryFollowsOwner"))
        program = "const assert=require('assert');\n" + r'''
let now=1000,listener=null,subscribed=null,renders=0,forgets=0;const synced=[],page=new AbortController();Date.now=()=>now;
const store={state:{live:null}},addEventListener=()=>{},storageOperationSubscribe=(fn,signal)=>{subscribed=signal;listener=fn;fn({state:"idle"},null);},renderRoute=()=>{renders++;},forgetTrackingCache=()=>{forgets++;};
''' + declaration("pageLife") + declaration("libraryFollowsOwner") + r'''
const view={archive:true,cards:new Map([["a",{syncRun:run=>synced.push(run.state)}],["p",{}]])};libraryFollowsOwner(view,page.signal);
assert.equal(view.createdAt,1000);assert.deepStrictEqual(synced,["idle"]);assert.equal(renders,0,"subscribing reads nothing");
const own={state:"running",kind:"reactivate",subject:"a",startedAt:1500};
listener(own,{state:"idle"});listener({state:"idle"},own);assert.equal(renders,0,"an own run that ended rebuilds through its action");
listener(own,{state:"idle"});const lost={state:"unknown",reason:"lost",startedAt:1500};listener(lost,own);listener({state:"idle"},lost);
assert.deepStrictEqual([renders,forgets],[1,1],"three transitions of an own run, one read: out of unknown");
listener({state:"idle"},{state:"running",kind:"reactivate",subject:"a",startedAt:999});assert.deepStrictEqual([renders,forgets],[2,2],"a run older than this instance");
listener({state:"idle"},{state:"unknown",reason:"reload"});assert.equal(renders,3,"after a reload: the first observation");
assert.deepStrictEqual(synced,["idle","running","idle","running","unknown","idle","idle","idle"],"every change reaches the rows");
page.abort();assert.equal(subscribed.aborted,true,"the subscription ends with the instance");listener({state:"idle"},{state:"unknown",reason:"busy"});assert.equal(renders,3,"an ended instance reads nothing");
''' + DONE_LINE
        run_to_completion(self, program)


@unittest.skipUnless(NODE, "Node unavailable")
class ArchiveActionMutants(unittest.TestCase):
    """Review #116 E4 P2-4: the outcome tests fail when both production actions never resolve - their awaited assertions
    are part of the evidence, not only Node's exit code."""

    NEVER = {"async function reactivateArchive(": "async function reactivateArchive(item){return new Promise(()=>{});}\n",
             "async function deleteArchive(": "async function deleteArchive(item){return new Promise(()=>{});}\n"}
    CASES = ((ArchiveOutcomes, "test_own_success_and_firmware_failure"), (ArchiveOutcomes, "test_cleanup_pending_keeps_the_row_marked"),
             (ArchiveDelete, "test_success_replaces_the_running_note_and_reads_once"), (ArchiveDelete, "test_lost_answer_reads_the_list_again"))

    def test_never_resolving_actions_turn_the_outcome_tests_red(self):
        for case, name in self.CASES:
            with self.subTest(test=name):
                mutant = type("Mutant" + case.__name__, (case,), {"MUTANT": self.NEVER})(name)
                with self.assertRaises(AssertionError):
                    getattr(mutant, name)()

    def test_an_undeclared_assignment_turns_the_outcome_tests_red(self):
        # Review #116 E4 r2 P3: the harness runs strict like app.js - a bare assignment (round 2's "settledRead=null") in a
        # production action throws here as it does in the browser, instead of creating a global.
        source = source_declaration("async function deleteArchive(", "70-project-detail.js")
        leak = {"async function deleteArchive(": source.replace("{", "{settledRead=null;", 1)}
        mutant = type("MutantArchiveDelete", (ArchiveDelete,), {"MUTANT": leak})("test_success_replaces_the_running_note_and_reads_once")
        with self.assertRaises(AssertionError):
            mutant.test_success_replaces_the_running_note_and_reads_once()


@unittest.skipUnless(NODE, "Node unavailable")
class CurrentConfirmation(unittest.TestCase):
    """#116 E4 fix round 4 (R-244): Current reads nothing on its own. It compares every paint (the first one too) and every
    live packet with the live data and shows "List not confirmed by the device." + one Reload on a mismatch or after a
    failed route read; Reload is one mount through the route cache. Probe scenarios on the real owner, W0 and "New project"."""

    def assertScenarios(self, *names):
        reports = owner_scenarios(*names)
        self.assertEqual([report["id"] for report in reports], list(names))
        for report in reports:
            with self.subTest(scenario=report["id"]):
                self.assertTrue(report["checks"], report["id"] + ": no check ran")
                self.assertTrue(report["ok"], describe_scenario(report))

    def test_every_paint_of_current_is_compared_with_the_live_data(self):
        library = declaration("renderProjectLibrary")
        self.assertIn("view.tracking=tracking;if(!archive)libraryDoubt(view);", library)
        self.assertIn("load:libraryLoad,render:renderLibrary,fresh:libraryFresh", declaration("mountProjects"))

    def test_a_contradicted_list_shows_the_note_from_the_first_paint(self):
        self.assertScenarios("CUR-FIRST-PAINT")

    def test_a_failed_route_read_shows_the_note_until_an_accepted_read(self):
        self.assertScenarios("CUR-READ-FAILED")

    def test_nothing_is_read_or_painted_after_current_ended(self):
        self.assertScenarios("CUR-ENDED")

    def test_new_project_and_activate_beside_current_is_never_cancelled(self):
        self.assertScenarios("CUR-E3")


if __name__ == "__main__":
    unittest.main()
