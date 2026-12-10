# SPDX-License-Identifier: AGPL-3.0-only
"""NTRIP form evidence is distinct from transport, counters, and stored flags."""
import json
import os
import re
import subprocess
import unittest

from ui_fixtures import NODE, dictionary_texts

ROOT = os.path.dirname(os.path.dirname(__file__))
# The page texts of the #119 plan per task, [EN, DE]; German lives in the fixture (English-only test sources).
with open(os.path.join(ROOT, "tests", "fixtures", "ntrip_page_texts.json"), encoding="utf-8") as _handle:
    PAGE_TEXTS = json.load(_handle)


@unittest.skipUnless(NODE, "Node is required")
class NtripEvidenceTests(unittest.TestCase):
    def evaluate(self, expression):
        source = ""
        for name in ("78-guided-apply.js", "80-configuration.js"):
            with open(os.path.join(ROOT, "src", name), encoding="utf-8") as handle:
                source += handle.read() + "\n"
        script = "const tr=(key,fallback)=>fallback||key,ntripErrorText=String;\n"
        script += source + "\nconsole.log(JSON.stringify(" + expression + "));"
        return json.loads(subprocess.check_output([NODE, "-e", script], text=True))

    def test_zero_age_needs_same_boot_and_completed_load_fence(self):
        self.assertEqual(self.evaluate("""(()=>{
          const tx={boot:'boot',fence:8,applied:true,applies:false},
            live={system:{boot_id:'boot'},network:{ntrip_config_loads:9,msm_age_sec:0}};
          const run=(a={},b={})=>ntripEvidence({...tx,...a},{...live,...b}).state;
          return [run(),run({fence:9}),run({fence:null}),run({fence:536870911}),
            run({}, {system:{boot_id:'new'}}),run({}, {network:{ntrip_config_loads:536870911,msm_age_sec:0}}),
            run({}, {network:{ntrip_config_loads:9,msm_age_sec:null,ntrip_state:'streaming',rtcm:{msm:['MSM7']}}}),
            run({applied:false,fence:0},{network:{ntrip_config_loads:0,msm_age_sec:0}})];
        })()"""), ["confirmed", "unknown", "unknown", "unknown", "unknown", "unknown", "waiting", "confirmed"])

    def test_trial_zero_is_not_rollback_and_complete_epoch_is_required(self):
        self.assertEqual(self.evaluate("""(()=>{
          const tx={boot:'boot',fence:8,applied:true,applies:true},live={system:{boot_id:'boot'}};
          return [['running',42,null],['running',0,0],['confirmed',0,null],['confirmed',0,0],['reverted',0,null]].map(([state,remaining_sec,msm_age_sec])=>ntripEvidence(tx,{...live,network:{ntrip_config_loads:9,msm_age_sec,ntrip_trial:{state,remaining_sec}}}).state);
        })()"""), ["running", "reverting", "waiting", "confirmed", "reverted"])

    def test_readback_checks_all_caster_fields_and_secret_presence(self):
        self.assertEqual(self.evaluate("""(()=>{
          const base={ntrip_host:'a',ntrip_pass_set:true,ntrip_fallback_host:'b'};
          return [ntripConfigMatches(base,{...base}),ntripConfigMatches(base,{...base,ntrip_fallback_host:'c'}),ntripConfigMatches(base,{...base,ntrip_pass_set:false})];
        })()"""), [True, False, False])

    def test_uncertain_write_never_marks_validation_or_apply_done(self):
        self.assertEqual(self.evaluate("ntripSteps({network:{ntrip_state:'streaming'}},'unknown','unknown',undefined).map(row=>row.state)"), ["pending"] * 4)

    def test_restore_requires_associated_result_readback_and_new_boot(self):
        self.assertEqual(self.evaluate("""(()=>{
          const marker={boot_id:'old'},context={outcome:{state:'connected'},config:{ntrip_enabled:true},live:{system:{boot_id:'new'},network:{ntrip_state:'streaming',msm_age_sec:0}}};
          return [restoreNtripSteps(marker,context).map(row=>row.state),
            restoreNtripSteps(marker,{...context,config:null}).map(row=>row.state),
            restoreNtripSteps(marker,{...context,outcome:{state:'observed'}}).map(row=>row.state),
            restoreNtripSteps(marker,{...context,live:null}).map(row=>row.state)];
        })()"""), [["done"] * 4, ["pending"] * 4, ["pending"] * 4, ["pending"] * 4])

    def test_revision_is_boot_scoped_canonical_and_never_uses_saturated_identity(self):
        self.assertEqual(self.evaluate("""[
          ntripRevision('12345678:0','12345678'),
          ntripRevision('12345678:536870910','12345678'),
          ...[undefined,null,0,'12345678:536870911','12345678:9999999999',
              '12345678:-1','12345678:00','12345678:1e3','12345678:1 ',
              '87654321:1','unknown:1'].map(value=>ntripRevision(value,'12345678'))
        ]"""), ['12345678:0', '12345678:536870910'] + [None] * 11)

    def test_live_authority_ignores_telemetry_but_not_new_generation_or_trial(self):
        self.assertEqual(self.evaluate("""(()=>{
          const live={system:{boot_id:'12345678',uptime_sec:4},network:{ntrip_config_loads:11,
            msm_age_sec:0,ntrip_trial:{state:'confirmed',remaining_sec:0,previous_label:'SYNTH',reason:null}}};
          const same=patch=>ntripAuthority(live)===ntripAuthority({...live,...patch});
          return [same({system:{...live.system,uptime_sec:5},network:{...live.network,msm_age_sec:9}}),
            same({system:{boot_id:'87654321'}}),same({network:{...live.network,ntrip_config_loads:12}}),
            same({network:{...live.network,msm_age_sec:null}}),
            ...[60,0].map(remaining_sec=>same({network:{...live.network,ntrip_trial:{state:'running',remaining_sec}}}))];
        })()"""), [True, False, False, False, False, False])

    def test_readback_cannot_regress_already_observed_load_or_boot(self):
        self.assertEqual(self.evaluate("""(()=>{
          const packet=(boot,load)=>({system:{boot_id:boot},network:{ntrip_config_loads:load,msm_age_sec:0}});
          const observed=packet('12345678',12),old=packet('12345678',11),other=packet('87654321',1);
          return [ntripReadbackCurrent(observed,old,observed,'12345678'),
            ntripReadbackCurrent(other,old,other,'12345678'),
            ntripReadbackCurrent(observed,packet('12345678',13),observed,'12345678'),
            ntripReadbackCurrent(observed,other,observed,'12345678')];
        })()"""), [False, False, True, True])


class ConnectionsPageSource(unittest.TestCase):
    """#119 connections page: source contracts of the configuration form."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "src", "80-configuration.js"), encoding="utf-8") as handle:
            cls.source = handle.read()

    def statement(self, start, end):
        begin = self.source.index(start)
        return self.source[begin:self.source.index(end, begin)]

    def test_save_passes_the_form_owner_to_the_write_boundary(self):
        save = self.statement("  const saveChanges=", '\n  form.addEventListener("submit"')
        self.assertEqual(save.count("api.put("), 1)
        call = save[save.index("api.put("):]
        call = call[:call.index(");") + 2]
        self.assertTrue(call.endswith(",{signal:form.uiSignal});"), call)
        self.assertNotIn("form.configSignal", save)

    def test_secret_fields_are_built_without_a_value(self):
        field = self.statement("function configField(", "\n}\n")
        self.assertIn('value=secret?""', field)
        self.assertNotIn("placeholder:secret?", field)
        call = field[field.index("ui.field({"):]
        self.assertRegex(call, r"[{,]secret,")
        self.assertIn("stored:secret&&", call)

    def test_page_texts_of_this_task_exist_in_both_languages(self):
        texts = PAGE_TEXTS["1.2"]
        for key, pair in texts.items():
            self.assertEqual(dictionary_texts(key), pair, key)
        self.assertEqual(dictionary_texts("ntrip.title"), [])
        self.assertEqual(dictionary_texts("ntrip.context"), [])

    def test_stylesheet_rules_are_scoped(self):
        path = os.path.join(ROOT, "styles", "80-ntrip-apply.css")
        self.assertTrue(os.path.exists(path), path)
        with open(path, encoding="utf-8") as handle:
            css = re.sub(r"/\*.*?\*/", "", handle.read(), flags=re.S)
        selectors = [part.strip() for block in re.findall(r"([^{}]+)\{[^{}]*\}", css) for part in block.split(",")]
        self.assertTrue(selectors)
        for selector in selectors:
            self.assertRegex(selector, r"^\.(config|restart)-", selector)
        self.assertNotIn("data-theme", css)

    def test_fallback_texts_exist_in_both_languages(self):
        for key, pair in PAGE_TEXTS["1.3"].items():
            self.assertEqual(dictionary_texts(key), pair, key)

    def test_dock_texts_exist_in_both_languages(self):
        for key, pair in PAGE_TEXTS["2.2"].items():
            self.assertEqual(dictionary_texts(key), pair, key)

    def test_dock_reads_rows_and_never_writes_them(self):
        dock = self.statement("function ntripDock(", "\n}\n")
        for banned in ("steps.update(", ".kitModel().steps=", "api.", "fetch("):
            self.assertNotIn(banned, dock)
        self.assertIsNone(re.search(r"\btx\b", dock))
        for call in ("inner.begin(", "inner.accepted(", "inner.rejected(", "inner.paint(", "ntripDockView("):
            self.assertEqual(dock.count(call), 1, call)
        # R-177 F2: the one remembered refusal and the one place that clears the status line.
        self.assertEqual(dock.count('"ntrip_trial_pending"'), 1)
        self.assertEqual(dock.count('configNotice(form,"","")'), 1)
        mount = self.statement("async function mountConfiguration(", "\n}\n")
        self.assertIn("const progress=ntripDock(form,attachNtripProgress(form),bar);", mount)
        self.assertIn("shell.setActionBar(progress.node,", mount)
        self.assertNotIn("progress.panel", mount)
