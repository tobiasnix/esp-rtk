# SPDX-License-Identifier: AGPL-3.0-only
"""Host-only import, export and comparison contracts for visible state cues."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node required")
class StateCueContracts(unittest.TestCase):
    def test_imports_remain_browser_free_and_public_helpers_are_in_manifest(self):
        result = subprocess.run(["node", "-e", r'''
const assert=require('assert'),Module=require('module'),load=Module._load;
Module._load=function(name,...args){assert.notEqual(name,'playwright');return load.call(this,name,...args);};
const helper=require('./tests/acceptance/lib/visual-state-cues');
assert.deepEqual(helper.harnessFiles,['visual-state-cues.js','visual-state-cue-checks.js','visual-state-cue-paint-checks.js']);
assert.equal(typeof helper.extract,'function');assert.equal(typeof helper.browserEvidence,'function');
assert.equal(typeof require('./tests/acceptance/lib/visual-state-cue-checks').selfChecks,'function');
assert.equal(typeof require('./tests/acceptance/lib/visual-state-cue-paint-checks').nativeChecks,'function');
assert.equal(typeof require('./tests/acceptance/lib/visual-state-cue-paint-checks').nativeTextChecks,'function');
assert.equal(typeof require('./tests/acceptance/lib/visual-state-cue-paint-checks').historyReasonChecks,'function');
const v=require('./tests/acceptance/lib/visual');
assert.throws(()=>v.assertCueDifferences([{roles:[{id:'text',state:'a',cue:'Ready'}]},{roles:[{id:'text',state:'b',cue:'Error'}]}]),/unresolved paint/);
for(const roles of [[{id:'same',state:'a',cue:'First'},{id:'same',state:'a',cue:'Second'}],[{id:'',state:'a',cue:'Text'}]])assert.throws(()=>v.assertCueDifferences([{roles}]),/ambiguous state cue role identifier/);
const observation=(state,text,mask)=>({roles:[{id:'history',state,cue:JSON.stringify({text,shapes:[],textUnknown:false,textPaint:{model:'exact-monochrome-role-ink-v1',foreground:[0,0,0],background:[255,255,255],scale:1,mask}})}]});
const a=observation('a','Café','1x1:0'),repeated=observation('a','Error','2x1:0,1'),b=observation('b','Cafe\u0301','1x1:0');
for(const [x,y,z] of [[a,repeated,b],[repeated,a,b],[a,b,repeated],[b,a,repeated],[b,repeated,a],[repeated,b,a]])assert.throws(()=>v.assertCueDifferences([x,y,z]),/identical visible cues/);
v.assertCueDifferences([a,repeated,a]);
v.assertCueDifferences([a,a,observation('b','Error','2x1:0,1')]);
assert.equal(v.matrix().length,30);assert.equal(v.matrix().filter(x=>v.wantsPng(x)).length,8);
for(const cue of ['Text',JSON.stringify({text:'',shapes:['same concrete ink']})])assert.throws(()=>v.assertCueDifferences([{roles:[{id:'state',state:'ok',cue}]},{roles:[{id:'state',state:'fail',cue}]}]),/identical visible cues/);
'''], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        manifest = ROOT / "tools/public_manifest.txt"
        if not manifest.exists():
            # The manifest stays private; the exported public tree runs this test without it.
            return
        self.assertIn("tests/acceptance/lib/*.js", manifest.read_text().splitlines())
