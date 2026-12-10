# SPDX-License-Identifier: AGPL-3.0-only
"""Every text anchor of the native visual certificate adapter matches its real input exactly once.

tests/acceptance/lib/visual-native-certificate.js instruments the served app.js and i18n.js by exact text
replacement; each replacement asserts that its anchor occurs exactly once. The adapter only runs inside the
`visual` browser suite, so a build change (for example the app.js indent strip) can break an anchor
without any host test noticing. This test rebuilds, in node and without a browser, the served app.js of
the native state the way the adapter's prepare() does (registered descriptor fixture + mock board over
the SHIPPED app.js), applies the adapter's `instrument` to it and to the shipped i18n.js, and checks the
receipt. It never skips: without node it fails. Since #113 B1 the adapter certifies only the NTRIP field group;
the stakeout quality bar it once certified (six readouts and their guide owner) no longer exists. The fixture modules import playwright at load time only
for their browser runs; the probe hands them a stand-in so the check needs no browser install.
"""
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import ui  # noqa: E402

LIB = os.path.join(HERE, "acceptance", "lib")
HOOKS = os.path.join(LIB, "visual-native-certificate-hooks.json")
NODE = shutil.which("node")
STATES = [("80-ntrip", "ntrip.trial")]

PROBE = r"""
const Module=require('module'),load=Module._load;
Module._load=function(request,...rest){return request==='playwright'?{chromium:null}:load.call(this,request,...rest);};
const fs=require('fs'),path=require('path');
const [lib,repo]=process.argv.slice(1),{html,states}=JSON.parse(fs.readFileSync(0,'utf8'));
const {instrument}=require(path.join(lib,'visual-native-certificate.js'));
const attempt=(source,kind)=>{const receipt=[];try{instrument(source,kind,receipt);return {ok:true,receipt};}
  catch(error){return {ok:false,error:String(error&&error.message||error),receipt};}};
(async()=>{
  const result={};
  for(const [suite,name] of states){
    const state=require(path.join(lib,'..',suite)).pendingVisualStates.find(item=>item.name===name);
    const mock=require(path.join(lib,'mock-board')).createMockBoard({html});await state.fixture(mock);let body;
    const request={url:()=>'http://local.test/app.js',method:()=>'GET',postData:()=>null,headers:()=>({})};
    await mock.fixture({request:()=>request,fulfill:options=>{body=options.body;}});
    result[name]=attempt(body,'app');
  }
  const native=require(path.join(lib,'visual-native-certificate.js')),plain={},stakeout={name:'stakeout.guide-ready'};
  result.applicability={stakeoutContextPlain:await native.createContext({newContext:async()=>plain},{},stakeout.name)===plain,
    stakeoutPrepared:await native.prepare({},stakeout,{},html)};
  result.i18n=attempt(fs.readFileSync(path.join(repo,'i18n.js'),'utf8'),'i18n');
  process.stdout.write(JSON.stringify(result));
})().catch(error=>{console.error(error);process.exit(1);});
"""

# The adapter's own anchors in instrument(); the hook file adds the rest.
OWN_APP = ["consume-app-bridge", "capture-route-owner", "capture-config-constructor"]
OWN_I18N = ["consume-i18n-bridge"]


class TestNativeAdapterAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if NODE is None:
            raise AssertionError("node is required for the native adapter anchor check")
        payload = json.dumps({"html": ui.APP_V2, "states": STATES})
        run = subprocess.run([NODE, "-e", PROBE, LIB, REPO], input=payload, capture_output=True, text=True,
                             timeout=120, cwd=REPO)
        if run.returncode:
            raise AssertionError("native adapter anchor probe failed to run: " + run.stderr[-3000:])
        cls.result = json.loads(run.stdout)
        with open(HOOKS, encoding="utf-8") as handle:
            cls.hooks = json.load(handle)

    def check(self, key, expected):
        entry = self.result[key]
        self.assertTrue(entry["ok"], key + ": " + entry.get("error", ""))
        self.assertEqual([item["id"] for item in entry["receipt"]], expected)
        self.assertTrue(all(item["count"] == 1 for item in entry["receipt"]))

    def test_app_anchors_match_the_served_copy_of_each_native_state(self):
        expected = OWN_APP + [hook["id"] for hook in self.hooks if hook["file"] != "i18n.js"]
        for _suite, name in STATES:
            with self.subTest(state=name):
                self.check(name, expected)

    def test_native_applicability_is_ntrip_only(self):
        # A stakeout state gets a plain context and no native preparation: nothing there is certified any more.
        self.assertEqual(self.result["applicability"], {"stakeoutContextPlain": True, "stakeoutPrepared": False})

    def test_i18n_anchors_match_the_shipped_dictionary(self):
        self.check("i18n", OWN_I18N + [hook["id"] for hook in self.hooks if hook["file"] == "i18n.js"])


if __name__ == "__main__":
    unittest.main()
