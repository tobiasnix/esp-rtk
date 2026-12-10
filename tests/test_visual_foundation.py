# SPDX-License-Identifier: AGPL-3.0-only
"""Visual runner contracts that do not require a browser installation."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import browser_acceptance as runner

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


class VisualOptions(unittest.TestCase):
    def invoke(self, args, version=runner.PLAYWRIGHT_VERSION):
        with mock.patch.object(runner.shutil, "which", return_value="node"), \
                mock.patch.object(runner, "playwright_version", return_value=version), \
                mock.patch.object(runner.push, "build_assets"), \
                mock.patch.object(runner, "run_suites", return_value=[]) as run, \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            result = runner.main(args)
        return result, run

    def test_updates_require_an_explicit_reason_and_visual_selection(self):
        for args in (["--update-visual"], ["--update-visual", "--visual-reason", "  "],
                     ["--visual-reason", "reason"],
                     ["--update-visual", "--visual-reason", "reason", "--suite", "app"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as raised:
                self.invoke(args)
            self.assertEqual(raised.exception.code, 2)

    def test_update_selects_visual_and_passes_reason_and_artifact_path(self):
        result, run = self.invoke(["--update-visual", "--visual-reason", "approved geometry change",
                                   "--visual-artifacts", "local-evidence"])
        self.assertEqual(result, 0)
        self.assertEqual([suite[0] for suite in run.call_args.args[0]], ["visual"])
        env = run.call_args.args[1]
        self.assertEqual(env["RTK_VISUAL_UPDATE"], "1")
        self.assertEqual(env["RTK_VISUAL_REASON"], "approved geometry change")
        self.assertEqual(env["RTK_VISUAL_ARTIFACT_DIR"], str(ROOT / "local-evidence"))

    def test_provisional_rejects_update_and_profile_reaches_runner(self):
        with self.assertRaises(SystemExit):
            self.invoke(["--visual-mode", "provisional", "--update-visual", "--visual-reason", "x"])
        result, run = self.invoke(["--suite", "visual", "--visual-mode", "provisional", "--visual-profile", "full"])
        self.assertEqual(result, 0)
        self.assertEqual(run.call_args.args[1]["RTK_VISUAL_MODE"], "provisional")
        self.assertEqual(run.call_args.args[1]["RTK_VISUAL_PROFILE"], "full")

    def test_visual_requires_pinned_browser_even_when_other_suites_can_warn(self):
        result, run = self.invoke(["--suite", "visual"], version="0.0.0")
        self.assertEqual(result, 2)
        run.assert_not_called()

    def test_visual_timeout_reports_the_effective_ci_limit(self):
        with mock.patch.object(runner.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("node", 590, output=b"progress")) as run:
            [result] = runner.run_suites([("visual", ["check.js"], "visual=ok")],
                                         {"RTK_VISUAL_PROFILE": "ci"}, "/tmp/app.html", timeout=1200)
        self.assertEqual(run.call_args.kwargs["timeout"], 590)
        self.assertFalse(result[1])
        self.assertIn("progress\ntimeout after 590 s", result[3])

    def test_dedicated_visual_shard_excludes_visual_from_all_regular_shards(self):
        seen = []
        for index in range(1, 5):
            result, run = self.invoke(["--shard", "%s/4" % index, "--exclude-suite", "visual"])
            self.assertEqual(result, 0)
            seen.extend(suite[0] for suite in run.call_args.args[0])
        names = [suite[0] for suite in runner.discover_suites() if suite[0] != "visual"]
        self.assertEqual(sorted(seen), sorted(names))


@unittest.skipUnless(NODE, "node not installed")
class VisualModuleContracts(unittest.TestCase):
    def node(self, script, *args):
        done = subprocess.run([NODE, "-e", script, *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=30,
                              env={**os.environ, "ESP_RTK_NO_DEVICE": "1"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_import_collection_does_not_launch_browsers_or_create_mocks(self):
        output = self.node(r'''
const assert=require("assert"),Module=require("module"),original=Module._load;
Module._load=function(name,...args){if(name==="playwright")return {chromium:{launch(){throw Error("browser on import");}}};return original.call(this,name,...args);};
delete process.env.RTK_APP_HTML;
const mock=require("./tests/acceptance/lib/mock-board");mock.createMockBoard=()=>{throw Error("mock on import");};
const v=require("./tests/acceptance/lib/visual");assert(Array.isArray(v.collectStates()));assert(Array.isArray(v.collectStates(undefined,{pending:true})));
console.log("import-safe=ok");
''')
        self.assertEqual(output.strip(), "import-safe=ok")

    def test_collector_validates_registration_and_retains_fixture_without_running_it(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "03-example.js"
            source.write_text('module.exports.visualStates=[{name:"measure.ready",route:"measure",'
                              'landmarks:["main"],fixture(){throw Error("fixture called");}}];')
            self.node(r'''
const assert=require("assert"),v=require("./tests/acceptance/lib/visual");
const found=v.collectStates(process.argv[1]);assert.equal(found.length,1);assert.equal(found[0].suite,"03-example");assert.equal(typeof found[0].fixture,"function");
''', directory)
            source.write_text('module.exports.visualStates=[{name:"bad",route:"measure",fixture(){}}];')
            self.node(r'''
const assert=require("assert"),v=require("./tests/acceptance/lib/visual");assert.throws(()=>v.collectStates(process.argv[1]),/landmark/);
''', directory)

    def test_root_login_route_keeps_local_app_route_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            self.node(r'''
const assert=require("assert"),fs=require("fs"),path=require("path"),v=require("./tests/acceptance/lib/visual");
const file=path.join(process.argv[1],"03-login.js");
function collect(document,route){
  fs.writeFileSync(file,"module.exports.visualStates=["+JSON.stringify({name:"login.default",document,route,landmarks:["form"]}).slice(0,-1)+",fixture(){throw Error('fixture called');}}];");
  delete require.cache[file];return v.collectStates(process.argv[1]);
}
assert.equal(collect("login","").length,1);
for(const document of ["login","app",undefined]){
  for(const route of ["https://remote.invalid","//remote.invalid",null,7])assert.throws(()=>collect(document,route),/local route/);
  if(document!=="login")assert.throws(()=>collect(document,""),/local route/);
}
assert.equal(collect("app","measure").length,1);
''', directory)

    def test_visual_manifest_precedence_and_mode_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            self.node(r'''
const assert=require("assert"),fs=require("fs"),path=require("path");
const {loadManifest}=require("./tests/acceptance/lib/visual-provisional");
const root=process.argv[1],folder=path.join(root,"tests/visual");fs.mkdirSync(folder,{recursive:true});
const standard=path.join(folder,"manifest.json"),envFile=path.join(root,"environment.json"),option=path.join(root,"option.json");
const env={RTK_VISUAL_MANIFEST:envFile};
assert.equal(loadManifest("final",{},{},root),null);
for(const [file,source] of [[standard,"standard"],[envFile,"environment"],[option,"option"]])fs.writeFileSync(file,JSON.stringify({source}));
assert.deepStrictEqual(loadManifest("final",{},{},root),{source:"standard"});
assert.deepStrictEqual(loadManifest("final",{},env,root),{source:"environment"});
assert.deepStrictEqual(loadManifest("final",{manifest:option},env,root),{source:"option"});
const supplied={source:"supplied"};assert.strictEqual(loadManifest("final",{manifest:supplied},env,root),supplied);
for(const mode of ["provisional","foundation"]){
  assert.equal(loadManifest(mode,{},{},root),null);
  assert.deepStrictEqual(loadManifest(mode,{},env,root),{source:"environment"});
}
fs.writeFileSync(standard,"{");
assert.throws(()=>loadManifest("final",{},{},root),/visual manifest unreadable: .*manifest\.json/);
assert.equal(loadManifest("foundation",{},{},root),null);
fs.unlinkSync(envFile);
assert.throws(()=>loadManifest("final",{},env,root),/visual manifest unreadable: .*environment\.json/);
fs.writeFileSync(option,"not JSON");
assert.throws(()=>loadManifest("final",{manifest:option},env,root),/visual manifest unreadable: .*option\.json/);
''', directory)

    def test_committed_lead_states_cover_the_manifest_without_pending_duplicates(self):
        self.node(r'''
const assert=require("assert"),Module=require("module"),original=Module._load;
// Collecting states needs no browser; the suites import it at load time.
Module._load=function(name,...args){if(name==="playwright")return {chromium:{launch(){throw Error("browser on import");}}};return original.call(this,name,...args);};
const visual=require("./tests/acceptance/lib/visual");
const policy=require("./tests/acceptance/lib/visual-provisional");
const states=visual.collectStates(),pending=visual.collectStates(undefined,{pending:true});
const target=({suite,name})=>suite+"/"+name;
const manifest=policy.loadManifest("final",{},{},process.cwd());
const reviewed={...manifest,approved:true};
policy.validateCoverage(states,reviewed);
assert.equal(states.length,21);
assert.equal(new Set(states.map(target)).size,21);
assert.equal(states.length*visual.matrix("full").length,630);
assert(!pending.some(state=>manifest.targets.includes(target(state))));
const incomplete={...reviewed,cases:reviewed.cases.filter(entry=>entry.id!=="S34.high-contrast")};
assert.throws(()=>policy.validateCoverage(states,incomplete),/incomplete required case coverage/);
assert.throws(()=>policy.validateCoverage(states,{...reviewed,approved:false}),/reviewed coverage/);
''')

    def test_reference_publication_rolls_back_io_and_report_failures(self):
        self.node(r'''
const assert=require("assert"),fs=require("fs"),os=require("os"),path=require("path");
const {publishReferences}=require("./tests/acceptance/lib/visual-references");
for(const mode of ["second-partial-write","staging","final-report","all-reports"]){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"visual-publication-fault-"));
 const one=path.join(dir,"one.json"),two=path.join(dir,"two.json"),report=path.join(dir,"report.json");
 fs.writeFileSync(one,"previous one");fs.writeFileSync(two,"previous two");
 const write=fs.writeFileSync,stderr=process.stderr.write;let reportWrites=0,injected=false,log="";
 process.stderr.write=value=>{log+=value;return true;};
 fs.writeFileSync=function(file,body,...args){
  if(file===report)reportWrites++;
  const fault=(mode==="second-partial-write"&&file===two)||(mode==="staging"&&String(file).endsWith(".stage"))||(mode==="final-report"&&file===report&&reportWrites===2)||(mode==="all-reports"&&file===report);
  if(fault){injected=true;if(mode==="second-partial-write")write.call(this,file,"partial");throw Error("injected "+mode);}
  return write.call(this,file,body,...args);
 };
 try{assert.throws(()=>publishReferences([{file:one,body:Buffer.from("new one")},{file:two,body:Buffer.from("new two")}],report,{reason:"synthetic I/O regression",failures:[]}),/Reference update failed/);}
 finally{fs.writeFileSync=write;process.stderr.write=stderr;}
 assert(injected);assert.equal(fs.readFileSync(one,"utf8"),"previous one");assert.equal(fs.readFileSync(two,"utf8"),"previous two");
 if(mode==="all-reports")assert(log.includes("visual-update-report=")&&log.includes("rolled-back"));
 else {const record=JSON.parse(fs.readFileSync(report));assert.equal(record.status,"rolled-back");assert(record.failures.length);assert.deepStrictEqual(record.files,[]);}
 assert(!fs.readdirSync(dir).some(name=>/\.visual-/.test(name)));fs.rmSync(dir,{recursive:true,force:true});
}
''')

    def test_runner_rejects_unapproved_modes_before_starting_a_browser(self):
        self.node(r'''
const assert=require("assert"),Module=require("module"),original=Module._load;
Module._load=function(name,...args){if(name==="playwright")return {chromium:{launch(){throw Error("browser must not launch");}}};return original.call(this,name,...args);};
const {main}=require("./tests/acceptance/90-visual");
(async()=>{
 await assert.rejects(main({mode:"final",states:[]}),/empty/);
 await assert.rejects(main({mode:"final",states:[{suite:"synthetic",name:"case"}]}),/reviewed/);
 process.env.RTK_VISUAL_UPDATE="1";process.env.RTK_VISUAL_REASON="Cannot authorize provisional references";
 await assert.rejects(main({mode:"provisional",states:[]}),/rejects reference updates/);
 await assert.rejects(main({mode:"foundation",states:[{suite:"actual",name:"case"}]}),/cannot update repository references/);
})().catch(error=>{console.error(error);process.exitCode=1;});
''')

    def test_final_coverage_rejects_empty_unapproved_and_unmapped_cases(self):
        self.node(r'''
const assert=require("assert"),{validateCoverage}=require("./tests/acceptance/lib/visual-provisional");
const states=[{suite:"01-case",name:"case.ready"}],target="01-case/case.ready";
assert.throws(()=>validateCoverage([],{}),/empty/);assert.throws(()=>validateCoverage(states,{}),/reviewed/);
const good={approved:true,review:"review receipt",fontDecision:"decision pin",source:"source pin",targets:[target],requiredCases:[target],requiredScreens:["01"],cases:[{id:target,target,screen:"01",behavior:"native test"}]};
validateCoverage(states,good);
assert.throws(()=>validateCoverage(states,{...good,targets:[]}),/canonical/);
assert.throws(()=>validateCoverage(states,{...good,requiredCases:[target,"missing"]}),/required case/);
assert.throws(()=>validateCoverage(states,{...good,requiredScreens:["01","02"]}),/screens/);
''')

    def test_matrix_reference_policy_and_geometry_tolerance(self):
        self.node(r'''
const assert=require("assert"),v=require("./tests/acceptance/lib/visual");assert.equal(v.matrix().length,30);assert.equal(v.matrix("ci").length,2);assert.equal(v.matrix("full").filter(x=>v.wantsPng(x,"ci")).length,2);
assert.equal(v.matrix().filter(x=>v.wantsPng(x)).length,8);
assert.deepStrictEqual(v.matrix("ci"),[{width:390,theme:"light",language:"de"},{width:390,theme:"high-contrast",language:"de"}]);
assert.throws(()=>v.matrix("subset"));
assert.deepStrictEqual(v.structureDiff({x:1,width:10},{x:2,width:9}),[]);
assert(v.structureDiff({x:1},{x:2.01}).length);assert(v.structureDiff({color:"red"},{color:"blue"}).length);
assert(v.structureDiff({roles:[]},{roles:[{}]}).length);
''')

    def test_foundation_ignores_application_descriptors(self):
        self.node(r'''
const assert=require("assert"),v=require("./tests/acceptance/lib/visual");
const states=Array.from({length:21},(_,index)=>({suite:"50-measure",name:`test.${index}`}));
const synthetic=[{suite:"synthetic",name:"fixture.ready"}];
assert.deepStrictEqual(v.statesFor("foundation",states),[]);
assert.strictEqual(v.statesFor("foundation",synthetic,{synthetic:true}),synthetic);
assert.throws(()=>v.statesFor("foundation",states,{synthetic:true}),/mechanism fixtures only/);
for(const mode of ["final","provisional"])assert.strictEqual(v.statesFor(mode,states),states);
for(const mode of ["final","foundation","provisional"]){
  assert.equal(v.collectsPending(mode,{}),mode==="provisional");
  assert.throws(()=>v.collectsPending(mode,{RTK_VISUAL_STATE_SET:"other"}),/requires provisional/);
  if(mode!=="provisional")assert.throws(()=>v.collectsPending(mode,{RTK_VISUAL_STATE_SET:"lead"}),/requires provisional/);
}
assert.equal(v.collectsPending("provisional",{RTK_VISUAL_STATE_SET:"lead"}),false);
''')

    def test_ci_compare_wiring_and_updates_use_structure_only_for_application(self):
        self.node(r'''
const assert=require("assert"),fs=require("fs"),os=require("os"),path=require("path"),v=require("./tests/acceptance/lib/visual");
const application={suite:"50-measure"},synthetic={suite:"synthetic"};
assert.equal(v.comparesPixels(application,{CI:"1"}),false);
assert.equal(v.comparesPixels(application,{CI:"1",RTK_VISUAL_PIXELS:"1"}),false);
assert.equal(v.comparesPixels(synthetic,{CI:"1"}),true);
assert.equal(v.comparesPixels(application,{RTK_VISUAL_PIXELS:"1"}),true);
assert.equal(v.comparesPixels(application,{}),false);
(async()=>{
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),"visual-compare-"));
  try{
    const baseline=path.join(directory,"measure.ready"),pending=[];
    const options={state:application,variant:v.matrix("ci")[0],mode:"final",env:{CI:"1"},baseline,
      actualJson:Buffer.from('{"color":"black"}'),png:Buffer.from("png"),pending,
      comparePng:()=>{throw Error("application pixels must not be compared");}};
    assert.deepStrictEqual(await v.compareCase(options),["missing reference: measure.ready.json"]);
    fs.writeFileSync(baseline+".json",'{"color":"white"}');
    assert.match((await v.compareCase(options))[0],/^structure:/);
    assert.deepStrictEqual(await v.compareCase({...options,update:true}),[]);
    assert.deepStrictEqual(pending.map(item=>item.file),[baseline+".json"]);
    assert.deepStrictEqual(await v.compareCase({...options,mode:"provisional",update:true}),[]);
    assert.equal(pending.length,1);
    fs.writeFileSync(baseline+".json",options.actualJson);
    fs.writeFileSync(baseline+".png",options.png);
    assert.match((await v.compareCase({...options,state:synthetic,comparePng:async()=>({failed:true})}))[0],/^pixel difference /);
  }finally{fs.rmSync(directory,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1;});
''')


if __name__ == "__main__":
    unittest.main()
