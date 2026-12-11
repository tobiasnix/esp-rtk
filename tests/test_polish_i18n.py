# SPDX-License-Identifier: AGPL-3.0-only
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node is required for the browser dictionaries")
class TestPolish(unittest.TestCase):
    def run_node(self, script):
        run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_complete_catalogue_keeps_placeholders(self):
        english, literals = json.loads(self.run_node(
            "const a=require('./i18n.js');console.log(JSON.stringify([a.dictionaries.en,a.v2de]));"))
        polish = json.loads((ROOT / "i18n-pl.json").read_text(encoding="utf-8"))
        self.assertEqual(polish["messages"].keys(), english.keys())
        self.assertEqual(polish["literals"].keys(), literals.keys())
        embedded_source = (ROOT / "i18n/97-pl-login.js").read_text(encoding="utf-8")
        embedded = json.loads(embedded_source.split("const polishLogin = ", 1)[1].strip().removesuffix(";"))
        self.assertEqual(embedded, {k: v for k, v in polish["messages"].items() if k.startswith("login.")})
        for translated, original in ((polish["messages"], english), (polish["literals"], dict.fromkeys(literals))):
            for key, value in translated.items():
                self.assertTrue(value.strip(), key)
                self.assertEqual(sorted(re.findall(r"\{\w+\}", value)),
                                 sorted(re.findall(r"\{\w+\}", original[key] or key)), key)

    def test_failed_or_superseded_load_keeps_the_selected_language(self):
        self.run_node(r"""
const assert=require('node:assert/strict'),api=require('./i18n.js'),data=require('./i18n-pl.json');
(async()=>{
  let fetches=0, finish;
  global.fetch=async()=>{fetches++;return {ok:false};};
  assert.equal(api.setLanguage('en'),true);assert.equal(fetches,0);
  assert.equal(await api.setLanguage('pl'),false);assert.equal(api.getLanguage(),'en');
  global.fetch=()=>{fetches++;return new Promise(resolve=>{finish=resolve;});};
  const pending=api.setLanguage('pl');await Promise.resolve();
  api.setLanguage('de');finish({ok:true,json:async()=>data});
  assert.equal(await pending,false);assert.equal(api.getLanguage(),'de');
  assert.equal(api.setLanguage('pl'),true);assert.equal(fetches,2);
  assert.equal(api.t('field.mode_stakeout'),'Tyczenie');
  assert.equal(api.local('Receiver'),'Odbiornik');
  assert.equal(api.formatDate(new Date(2026,11,10,12)),'10.12.2026');
  assert.equal(api.locale(),'pl-PL');
  assert.deepEqual([1,2,5,12,22].map(n=>api.quantityWord(n,'point','points')),
                   ['punkt','punkty','punktów','punktów','punkty']);
})().catch(error=>{console.error(error);process.exitCode=1;});
""")
