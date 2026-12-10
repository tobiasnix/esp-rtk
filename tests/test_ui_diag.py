# SPDX-License-Identifier: AGPL-3.0-only
"""Diagnostic provenance, owned source boundaries and import-safe browser suite."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from host_fakes import REPO
from ui_fixtures import NODE, app_function_source
import browser_acceptance


class DiagnosticContracts(unittest.TestCase):
    def run_js(self, source, values):
        result = subprocess.run([NODE, "-e", source], cwd=REPO,
                                check=True, text=True, input=json.dumps(values), capture_output=True)
        return json.loads(result.stdout)

    def test_omitted_entries_come_from_actual_retained_logger_sequence(self):
        from support import cfg  # installs the host time facade
        from cfg_logging import Logger
        self.assertIsNotNone(cfg)
        logger = Logger({}, {}, clock=lambda: 0)
        logger.read_error = lambda: "\n".join("[1] INFO SYS row" for _ in range(413))
        payload = logger.read_entries(limit=200)
        source = (Path(REPO) / "src/85-log.js").read_text()
        function = next(line for line in source.splitlines() if line.startswith("function diagOmitted("))
        cases = [[payload["entries"], payload]]
        cases += [[[], payload], [payload["entries"], {**payload, "generation": 99}],
                  [[{**item, "seq": None} for item in payload["entries"]], payload],
                  [payload["entries"][1:], payload]]
        script = function + ";console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8')).map(([e,p])=>diagOmitted(e,p))));"
        self.assertEqual(self.run_js(script, cases), [213, None, None, None, 214])
        logger.read_error = lambda: "[1] INFO SYS one"
        payload = logger.read_entries(limit=200)
        self.assertEqual(self.run_js(script, [[payload["entries"], payload]]), [0])
        malformed = [[[], {"generation": 3, "cursor": value}] for value in
                     ("3:", "3:NaN", "3:-1", "3:9007199254740992")]
        self.assertEqual(self.run_js(script, malformed), [None] * 4)
        logger.read_error = lambda: ""
        payload = logger.read_entries(limit=200)
        self.assertEqual(self.run_js(script, [[payload["entries"], payload]]), [0])

    def test_only_owned_module_defines_moved_mounts(self):
        device = (Path(REPO) / "src/75-device.js").read_text()
        diag = (Path(REPO) / "src/86-diagnostics.js").read_text()
        for function in ("rtcmRows", "rtcmState", "diagRtcmPane", "diagConsole", "diagFieldPane", "mountDiagnostics"):
            self.assertNotIn("function " + function + "(", device)
            self.assertEqual(diag.count("function " + function + "("), 1)
        for gone in ("mountRtcm", "mountModule", "mountFieldDiagnostics", "diagNav", "mountLog", "rtcmHeroStale"):
            self.assertNotIn("function " + gone + "(", diag + device)
        self.assertNotIn("setTimeout(()=>renderRoute(", diag)
        self.assertNotIn("pollLive(", diag)
        self.assertNotIn("localStorage", diag)
        self.assertNotIn("innerHTML", diag)
        self.assertNotIn("ntrip_pass", diag)
        self.assertIn('diagPost("/api/ntrip/sourcetable",{endpoint:selector.input.value},signal)', diag)

    def test_new_keys_have_two_real_languages(self):
        source = (Path(REPO) / "i18n/85-diag.js").read_text()
        values = json.loads(source[source.index("{"):source.rindex("}") + 1])
        self.assertEqual(values["en"].keys(), values["de"].keys())
        expected=json.loads((Path(REPO) / "tests/fixtures/m3_diag_translation_labels.json").read_text())
        self.assertEqual(values["de"]["diag.flow"], expected["flow"])
        self.assertIn(expected["support_phrase"], values["de"]["diag.support"])

    def test_field_pane_has_one_toggle_through_the_owner(self):
        # Unit D (S20-5): one primary toggle that asks the owner for the action it shows; download and delete live in the
        # "⋯" menu as kit buttons with their reason, never a warning instead of a reason.
        pane = app_function_source("async function diagFieldPane(")
        self.assertEqual(pane.count('ui.button("primary"'), 1)
        self.assertIn('disabled:!recorder.may(status.enabled?"stop":"start")', pane)
        self.assertIn('recorder.write(recorder.status.enabled?"stop":"start")', pane)
        self.assertIn('"aria-expanded"', pane)
        self.assertNotIn("showWarning(", pane)
        self.assertNotIn("iconButton(", pane)

    def test_browser_suite_import_has_no_browser_side_effect(self):
        self.assertIn("diag", [item[0] for item in browser_acceptance.discover_suites()])
        source = '''const Module=require("module"),load=Module._load;Module._load=function(name,...args){if(name==="playwright")throw Error("eager browser");return load.call(this,name,...args);};const x=require("./tests/acceptance/85-diag");console.log(JSON.stringify([typeof x.main,x.visualStates.map(state=>state.name),x.pendingVisualStates.map(state=>state.name)]));'''
        self.assertEqual(self.run_js(source, None), ["function", ["diag.log-errors", "diag.rtcm-streaming"], [
            "diag.rtcm-stale", "diag.recorder", "diag.console",
            "diag.log-empty", "diag.log-filtered", "diag.log-share", "diag.log-download",
            "diag.rtcm-off", "diag.rtcm-no-messages", "diag.rtcm-1300",
            "diag.recorder-running", "diag.recorder-storage-error", "diag.transfer-failed",
        ]])

    def test_browser_main_calls_every_case(self):
        # Every browser case of the suite runs: each `async function <name>(browser…)` is awaited in main(); only the
        # two world builders, which the cases call themselves, are exempt.
        import re
        source = (Path(REPO) / "tests/acceptance/85-diag.js").read_text()
        cases = set(re.findall(r"^async function (\w+)\(browser\b", source, re.M))
        main = source[source.index("async function main(){"):].split("\n", 1)[0]
        called = set(re.findall(r"await (\w+)\(browser\b", main))
        self.assertEqual(cases - called, {"diagWorld", "logWorld"})
        self.assertLessEqual(called, cases)


# ---- unit A of lane L8 (#120): the page, the session's recorder owner, transfers, the gate ----

MODEL_PRELUDE = r"""
let gate = "idle";
const diagGateNow = () => gate, tr = key => key, localText = value => value, fmt = (value, digits) => Number(value).toFixed(digits || 0);
const notices = {success: [], error: [], warning: []};
const showSuccess = text => notices.success.push(String(text)), showError = error => notices.error.push(String(error && error.message || error)), showWarning = text => notices.warning.push(String(text));
const held = () => { const item = {}; item.promise = new Promise((resolve, reject) => { item.resolve = resolve; item.reject = reject; }); return item; };
// Every recorder GET and POST is held until the case answers it; an answer that arrives after an abort still arrives (the
// recorder, not the transport, has to drop it).
const gets = [], posts = [];
const api = {json(path, options) { const item = held(); item.path = path; item.signal = options && options.signal; gets.push(item); return item.promise; }};
async function diagPost(path, body, signal) { const item = held(); item.path = path; item.body = body; item.signal = signal; posts.push(item); return item.promise; }
const flush = async () => { for (let i = 0; i < 6; i++) await new Promise(resolve => setImmediate(resolve)); };
const timeout = () => Object.assign(new Error("timeout"), {name: "TimeoutError"});
const neverSent = () => Object.assign(new Error("aborted"), {name: "AbortError", notEmitted: true});
const actions = ["start", "stop", "mark", "delete"];
const offers = handle => actions.filter(action => handle.may(action));
"""


def run_model(body):
    """Runs the built diagRecorder with held GETs and POSTs; body is an async function body returning JSON."""
    source = MODEL_PRELUDE + app_function_source("function diagRecorder(") + "\nconst owner = diagRecorder();\n" + \
        "const page = () => { const controller = new AbortController(); return {controller, signal: controller.signal, handle: owner.join(controller.signal)}; };\n" + \
        "(async () => {" + body + "})().then(value => console.log(JSON.stringify(value)), error => { console.error(error); process.exit(1); });"
    result = subprocess.run([NODE, "-e", source], cwd=REPO, check=True, text=True, capture_output=True, timeout=60)
    return json.loads(result.stdout)


class RecorderModel(unittest.TestCase):
    """The rows of the state table in plan #120 (E0-E12, J1-J5) against the built recorder owner."""

    def test_r01_reads_share_one_follow_up_get(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.read(p.signal); await flush();
          let resolved = 0; p.handle.read(p.signal).then(() => resolved++); p.handle.read(p.signal).then(() => resolved++); await flush();
          const during = gets.length; gets[0].resolve({enabled: false}); await flush(); const after = gets.length;
          gets[1].resolve({enabled: false}); await flush();
          return [during, after, resolved, gets.length];"""), [1, 2, 2, 2])

    def test_r02_r03_older_read_and_queued_read_lose_against_a_change(self):
        for action, before, answer, old in (("start", False, True, False), ("stop", True, False, True)):
            with self.subTest(action=action):
                self.assertEqual(run_model("""
                  const p = page(); p.handle.offer({enabled: %s}); p.handle.read(p.signal); await flush();
                  let queued = false; p.handle.read(p.signal).then(() => queued = true);
                  p.handle.write("%s"); await flush(); const dropped = queued;
                  gets[0].resolve({enabled: %s}); await flush(); posts[0].resolve({enabled: %s}); await flush();
                  return [p.handle.status.enabled, p.handle.may("%s"), dropped, gets.length, posts.length];""" % (
                    json.dumps(before), action, json.dumps(old), json.dumps(answer), action)),
                    [answer, False, True, 1, 1])

    def test_r04_write_answer_first_then_the_older_read(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.read(p.signal); await flush(); p.handle.write("start"); await flush();
          posts[0].resolve({enabled: true}); await flush(); gets[0].resolve({enabled: false}); await flush();
          return [p.handle.status.enabled, p.handle.known, p.handle.may("stop")];"""), [True, "current", True])

    def test_r05_read_during_a_change_waits_and_is_accepted_after_it(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush();
          let done = false; p.handle.read(p.signal).then(() => done = true); await flush(); const during = gets.length;
          posts[0].resolve({enabled: true, segments: 0}); await flush(); const after = gets.length;
          gets[0].resolve({enabled: true, segments: 1}); await flush();
          return [during, after, done, p.handle.status.segments];"""), [0, 1, True, 1])

    def test_r06_automatic_answers_of_ended_runs_or_closed_gates_are_dropped(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, seq: 0}); const out = [];
          let run = new AbortController(); p.handle.read(run.signal, true); await flush(); run.abort(); gets[0].resolve({enabled: true, seq: 1}); await flush(); out.push(p.handle.status.seq);
          run = new AbortController(); p.handle.read(run.signal, true); await flush(); gate = "unknown"; gets[1].resolve({enabled: true, seq: 2}); await flush(); out.push(p.handle.status.seq);
          gate = "idle"; run = new AbortController(); p.handle.read(run.signal, true); await flush(); run.abort(); gets[2].reject(new Error("synthetic read failure")); await flush(); out.push(notices.error.length);
          run = new AbortController(); p.handle.read(run.signal, true); await flush(); gets[3].resolve({enabled: true, seq: 4}); await flush(); out.push(p.handle.status.seq);
          return out;"""), [0, 0, 0, 4])

    def test_r07_a_write_that_was_never_sent_leaves_nothing_behind(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); p.controller.abort();
          posts[0].reject(neverSent()); await flush();
          return [p.handle.busy, p.handle.status.enabled, p.handle.known, gets.length, notices.error.length];"""),
            [None, False, "current", 0, 0])

    def test_r08_r09_an_uncertain_write_is_unknown_until_a_later_read(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); posts[0].reject(timeout()); await flush();
          const unknown = [p.handle.known, offers(p.handle), p.handle.lock.begin(), p.handle.busy, gets.length, gets[0].signal === p.signal];
          gets[0].resolve({enabled: true}); await flush();
          return [unknown, p.handle.known, offers(p.handle)];"""),
            [["unknown", [], False, None, 1, True], "current", ["stop", "mark"]])
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); posts[0].reject(timeout()); await flush();
          gets[0].reject(new Error("read-back failed")); await flush(); const still = p.handle.known;
          p.handle.read(p.signal); await flush(); gets[1].resolve({enabled: false}); await flush();
          return [still, gets.length, p.handle.known, offers(p.handle)];"""), ["unknown", 2, "current", ["start"]])

    def test_r10_failed_delete_and_failed_read_back_block_the_export(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, segments: 2}); p.handle.write("delete"); await flush();
          posts[0].reject(Object.assign(new Error("diagnostics_storage_error"), {status: 503})); await flush(); gets[0].reject(new Error("read-back failed")); await flush();
          return [p.handle.known, p.handle.lock.begin(), p.handle.busy, notices.error.length];"""), ["unknown", False, None, 1])

    def test_r11_the_export_holds_the_slot_and_checks_the_gate_at_the_tap(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, segments: 1}); const begun = p.handle.lock.begin();
          const during = [p.handle.busy, offers(p.handle)]; p.handle.read(p.signal); await flush(); const reads = gets.length;
          p.handle.lock.end(); await flush(); const after = gets.length; gets[0].resolve({enabled: false, segments: 1}); await flush();
          gate = "unknown"; const closed = [p.handle.lock.begin(), p.handle.busy];
          return [begun, during, reads, after, closed];"""), [True, ["export", []], 0, 1, [False, None]])

    def test_r12_no_write_while_the_slot_is_held_or_the_state_unknown(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, segments: 1}); p.handle.write("start"); await flush(); p.handle.write("start"); p.handle.write("stop"); await flush();
          const s1 = posts.length; posts[0].resolve({enabled: false, segments: 1}); await flush();
          p.handle.lock.begin(); p.handle.write("start"); p.handle.write("delete"); await flush(); const s2 = posts.length; p.handle.lock.end(); await flush();
          p.handle.write("start"); await flush(); posts[1].reject(timeout()); await flush(); p.handle.write("start"); p.handle.write("stop"); await flush();
          return [s1, s2, posts.length, p.handle.known];"""), [1, 1, 2, "unknown"])

    def test_r13_delete_is_checked_again_after_the_confirmation(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, segments: 2}); const before = p.handle.may("delete");
          p.handle.read(p.signal); await flush(); gets[0].resolve({enabled: true, segments: 2}); await flush();
          p.handle.write("delete"); await flush();
          return [before, p.handle.may("delete"), posts.length];"""), [True, False, 0])
        pane = app_function_source("async function diagFieldPane(")
        self.assertIn('if(!accepted||signal.aborted||!recorder.may("delete"))return;recorder.write("delete");', pane)

    def test_r14_an_ended_page_is_not_painted(self):
        self.assertEqual(run_model("""
          const p = page(); let paints = 0; p.handle.offer({enabled: false}); p.handle.view(() => paints++, p.signal);
          p.handle.read(p.signal); await flush(); p.handle.write("start"); await flush(); const before = paints; p.controller.abort();
          gets[0].resolve({enabled: false}); posts[0].resolve({enabled: true}); await flush();
          return [before > 0, paints === before, p.handle.status.enabled];"""), [True, True, True])

    def test_r15_joining_drops_the_knowledge(self):
        self.assertEqual(run_model("""
          const p = page(); const fresh = [p.handle.known, offers(p.handle)]; p.handle.offer({enabled: false});
          const offered = [p.handle.known, offers(p.handle)]; p.controller.abort(); const q = page();
          return [fresh, offered, q.handle.known, offers(q.handle)];"""),
            [["unknown", []], ["current", ["start"]], "unknown", []])

    def _change_outlives_its_page(self, action, write_first):
        before = {"enabled": action in ("stop", "mark"), "segments": 2}
        answer = {"enabled": action == "start" or action == "mark", "segments": 0 if action == "delete" else 2, "dropped_events": 0}
        return run_model("""
          const p = page(); p.handle.offer(%s); p.handle.write("%s", "marker"); await flush(); p.controller.abort(); const q = page();
          if (%s) { posts[0].resolve(%s); await flush(); }
          q.handle.offer(%s); const during = [offers(q.handle), q.handle.busy]; q.handle.read(q.signal); q.handle.write("%s"); await flush(); const reads = gets.length;
          if (!%s) { posts[0].resolve(%s); await flush(); }
          return [during, reads, posts.length, q.handle.status, q.handle.known, gets.length];""" % (
            json.dumps(before), action, json.dumps(write_first), json.dumps(answer), json.dumps(before), action,
            json.dumps(write_first), json.dumps(answer)))

    def test_r16_a_change_outlives_its_page_and_blocks_the_next(self):
        for action in ("start", "stop", "mark", "delete"):
            with self.subTest(action=action):
                during, reads, post_count, status, known, get_count = self._change_outlives_its_page(action, False)
                self.assertEqual(during, [[], action])
                self.assertEqual([reads, post_count, known, get_count], [0, 1, "current", 1])
                self.assertEqual(status["segments"], 0 if action == "delete" else 2)

    def test_r17_write_answer_before_the_offer_wins(self):
        for action in ("start", "stop"):
            with self.subTest(action=action):
                during, reads, post_count, status, known, get_count = self._change_outlives_its_page(action, True)
                self.assertEqual(status["enabled"], action == "start")
                self.assertEqual([post_count, known], [1, "current"])

    def test_r18_never_sent_after_a_join_leaves_the_state_unknown_until_read(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); p.controller.abort(); const q = page();
          q.handle.offer({enabled: false}); q.handle.read(q.signal); await flush(); const held = gets.length;
          posts[0].reject(neverSent()); await flush(); const after = [q.handle.busy, q.handle.known, offers(q.handle), gets.length];
          gets[0].resolve({enabled: false}); await flush();
          return [held, after, q.handle.known, offers(q.handle)];"""),
            [0, [None, "unknown", [], 1], "current", ["start"]])
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); p.controller.abort();
          posts[0].reject(neverSent()); await flush(); const q = page();
          return [q.handle.known, offers(q.handle), gets.length];"""), ["unknown", [], 0])

    def test_r19_notices_belong_to_the_page_that_tapped(self):
        cases = """
          const run = async (action, before, answer, end, second) => {
            notices.success.length = notices.error.length = notices.warning.length = 0; const p = page(); p.handle.offer(before);
            p.handle.write(action, "marker"); await flush(); if (end) p.controller.abort(); const q = second ? page() : null;
            const post = posts[posts.length - 1]; if (answer instanceof Error) post.reject(answer); else post.resolve(answer); await flush();
            const now = q || p; const result = [notices.success.length + notices.error.length + notices.warning.length, now.handle.busy, answer instanceof Error ? owner.join && now.handle.known : now.handle.status.enabled];
            p.controller.abort(); if (q) q.controller.abort(); return result; };
          const out = [];
          for (const [end, second] of [[true, false], [true, true], [false, false]]) out.push([
            await run("mark", {enabled: true, dropped_events: 0}, {enabled: true, dropped_events: 0}, end, second),
            await run("delete", {enabled: false, segments: 2}, {enabled: false, segments: 0, freed_bytes: 1048576}, end, second),
            await run("start", {enabled: false}, timeout(), end, second)]);
          return out;"""
        self.assertEqual(run_model(cases), [
            [[0, None, True], [0, None, False], [0, None, "unknown"]],
            [[0, None, True], [0, None, False], [0, None, "unknown"]],
            [[1, None, True], [1, None, False], [1, None, "unknown"]]])

    def test_r20_the_export_slot_ends_with_its_page_and_is_freed_only_by_its_holder(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); const begun = p.handle.lock.begin(); p.controller.abort(); const freed = p.handle.busy;
          const q = page(); q.handle.offer({enabled: false}); const again = q.handle.lock.begin(); p.handle.lock.end();
          return [begun, freed, again, q.handle.busy];"""), [True, None, True, "export"])

    def test_r21_an_earlier_handle_is_inert_once_another_page_joined(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, seq: 1}); const q = page(); q.handle.offer({enabled: false, seq: 2});
          let painted = 0; const pane = new AbortController(); p.handle.view(() => painted++, pane.signal);
          p.handle.write("start"); const begun = p.handle.lock.begin(); p.handle.offer({enabled: true, seq: 3}); await flush();
          return [offers(p.handle), begun, posts.length, q.handle.status.seq, q.handle.busy, painted, p.signal.aborted];"""),
            [[], False, 0, 2, None, 0, False])

    def test_r22_a_one_off_read_keeps_its_owner_and_kind_against_an_automatic(self):
        self.assertEqual(run_model("""
          const out = []; const p = page(); p.handle.offer({enabled: false, seq: 0});
          // one-off waits, an automatic joins, the run ends and the gate closes: the one-off still reads and is accepted
          p.handle.read(p.signal); await flush(); let run = new AbortController(); p.handle.read(p.signal); p.handle.read(run.signal, true);
          run.abort(); gate = "recording"; gets[0].resolve({enabled: false, seq: 1}); await flush(); out.push(gets.length, gets[1].signal === p.signal);
          gets[1].resolve({enabled: false, seq: 2}); await flush(); out.push(p.handle.status.seq);
          // automatic waits, a one-off joins: one-off
          gate = "idle"; p.handle.read(p.signal); await flush(); run = new AbortController(); p.handle.read(run.signal, true); p.handle.read(p.signal);
          run.abort(); gate = "recording"; gets[2].resolve({enabled: false, seq: 3}); await flush(); gets[3].resolve({enabled: false, seq: 4}); await flush();
          out.push(gets[3].signal === p.signal, p.handle.status.seq);
          // two automatics: the newer run
          gate = "idle"; p.handle.read(p.signal); await flush(); const first = new AbortController(), second = new AbortController();
          p.handle.read(first.signal, true); p.handle.read(second.signal, true); first.abort(); gets[4].resolve({enabled: false, seq: 5}); await flush();
          gets[5].resolve({enabled: false, seq: 6}); await flush(); out.push(gets[5].signal === second.signal, p.handle.status.seq);
          return out;"""), [2, True, 2, True, 4, True, 6])

    def test_r23_reading_and_reads_without_a_living_page(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); const idle = p.handle.reading; p.handle.read(p.signal); await flush(); const running = p.handle.reading;
          p.handle.read(p.signal); const waiting = p.handle.reading; gets[0].resolve({enabled: false}); await flush(); const still = p.handle.reading;
          gets[1].resolve({enabled: false}); await flush(); const done = p.handle.reading;
          p.controller.abort(); let resolved = false; await p.handle.read(p.signal).then(() => resolved = true);
          return [idle, running, waiting, still, done, resolved, gets.length];"""), [False, True, True, True, False, True, 2])

    def test_r24_the_read_back_uses_the_page_that_lives_now(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false}); p.handle.write("start"); await flush(); p.controller.abort(); const q = page();
          posts[0].reject(timeout()); await flush(); const one = [gets.length, gets[0] && gets[0].signal === q.signal]; q.controller.abort();
          const r = page(); r.handle.offer({enabled: false}); r.handle.write("start"); await flush(); r.controller.abort(); posts[1].reject(timeout()); await flush();
          return [one, gets.length, owner.join ? r.handle.known : null];"""), [[1, True], 1, "unknown"])

    def test_r25_a_marker_is_saved_only_with_an_unchanged_drop_counter(self):
        self.assertEqual(run_model("""
          const run = async (answer, end) => { notices.success.length = notices.warning.length = notices.error.length = 0;
            const p = page(); p.handle.offer({enabled: true, dropped_events: 3}); p.handle.write("mark", "marker"); await flush(); if (end) p.controller.abort();
            posts[posts.length - 1].resolve(answer); await flush(); p.controller.abort();
            return [notices.success.slice(), notices.warning.length, notices.warning.every(text => text.includes("diag.marker_unconfirmed") && text.endsWith(": " + answer.dropped_events))]; };
          return [await run({enabled: true, dropped_events: 4}), await run({enabled: true, dropped_events: 0}), await run({enabled: true, dropped_events: 3}),
                  await run({enabled: true, dropped_events: 3, error: "write_failed"}), await run({enabled: true, dropped_events: 4}, true)];"""),
            [[[], 1, True], [[], 1, True], [["Field marker saved"], 0, True], [[], 0, True], [[], 0, True]])

    def test_r26_releasing_the_export_wakes_the_page_that_survives(self):
        for release in ("p.controller.abort()", "p.handle.lock.end()"):
            with self.subTest(release=release):
                self.assertEqual(run_model("""
                  const p = page(); p.handle.offer({enabled: false}); p.handle.lock.begin(); const q = page(); q.handle.read(q.signal); await flush();
                  const before = gets.length; %s; await flush(); const after = gets.length; gets[0] && gets[0].resolve({enabled: false}); await flush();
                  return [before, after, gets[0] && gets[0].signal === q.signal, q.handle.reading, q.handle.known];""" % release),
                    [0, 1, True, False, "current"])

    def test_r27_views_do_not_paint_into_ended_pages(self):
        self.assertEqual(run_model("""
          const p = page(); const pane = new AbortController(); let painted = 0; p.handle.offer({enabled: false}); p.handle.lock.begin();
          p.handle.view(() => painted++, pane.signal); const first = painted; const q = page();
          p.signal.addEventListener("abort", () => pane.abort(), {once: true}); p.controller.abort(); await flush();
          return [first, painted, q.handle.busy];"""), [1, 1, None])

    def test_r28_a_replaced_page_does_not_read(self):
        self.assertEqual(run_model("""
          const p = page(); p.handle.offer({enabled: false, serial: 1}); const q = page(); let resolved = false;
          await p.handle.read(p.signal).then(() => resolved = true); const reads = gets.length; q.handle.offer({enabled: false, serial: 2}); const offered = q.handle.status.serial;
          q.handle.read(q.signal); await flush(); gets[0].resolve({enabled: false, serial: 3}); await flush();
          return [resolved, reads, offered, gets.length, q.handle.status.serial];"""), [True, 0, 2, 1, 3])


class RecorderSession(unittest.TestCase):
    def test_named_sequences_and_seeded_walks(self):
        result = subprocess.run([NODE, str(Path(REPO) / "tests/diag_recorder_walk.js")], cwd=REPO, text=True,
                                capture_output=True, timeout=120)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-2000:])
        self.assertEqual(lines[-1], "diag-recorder-walk=ok")


class PageContracts(unittest.TestCase):
    def node(self, source):
        result = subprocess.run([NODE, "-e", source], cwd=REPO, check=True, text=True, capture_output=True, timeout=60)
        return json.loads(result.stdout)

    def test_focus_selects_one_tab(self):
        source = app_function_source("function diagTab(") + """;console.log(JSON.stringify([{},{focus:"log"},{focus:"rtcm"},{focus:"field"},{focus:"console"},{focus:"nope"}].map(params=>diagTab({params}))));"""
        self.assertEqual(self.node(source), ["log", "log", "rtcm", "field", "field", "log"])

    def test_gate_is_idle_only_with_fresh_quiet_live(self):
        cases = """[[null,{link:"live"}],[{},{never:true,link:"connecting"}],[{},{link:"delayed"}],[{},{link:"lost"}],[{active_line:{state:"recording"}},{link:"live"}],[{measurement_progress:{active:true}},{link:"live"}],[{active_line:{state:"paused"}},{link:"live"}],[{},{link:"live"}]]"""
        source = "let measurementRequestActive=false;" + app_function_source("function diagLiveGate(") + \
            ";const out=%s.map(([l,v])=>diagLiveGate(l,v));measurementRequestActive=true;out.push(diagLiveGate({},{link:\"live\"}));console.log(JSON.stringify(out));" % cases
        self.assertEqual(self.node(source), ["unknown", "unknown", "unknown", "unknown", "recording", "recording", "idle",
                                             "idle", "recording"])

    def test_transfer_cause_names_the_reason(self):
        source = "const tr=key=>key;" + app_function_source("function diagTransferCause(") + \
            """;console.log(JSON.stringify([{name:"AbortError"},{name:"TimeoutError"},{status:503},{status:409},{status:500,message:"synthetic cause"},"plain"].map(e=>diagTransferCause(typeof e==="string"?Object.assign(new Error(""),{toString:()=>e}):Object.assign(new Error(e.message||""),e)))));"""
        self.assertEqual(self.node(source), ["diag.transfer_cancelled", "diag.transfer_timeout", "diag.transfer_device_busy",
                                             "diag.transfer_device_busy", "synthetic cause", "plain"])

    def test_console_passes_the_pane_signal_itself(self):
        from navigation_fixtures import multi_line_function
        console = multi_line_function("function diagConsole(")
        self.assertIn('api.write("/gnss","POST",command.input.value,"text/plain",15000,signal)', console)
        self.assertNotIn("{signal})", console.split("api.write(", 1)[1].split(".text()", 1)[0])
        self.assertNotIn("api.csrf(", console)

    def test_poll_intervals_are_named(self):
        self.assertIn("const LOG_RING_LIMIT=1000,LOG_POLL_MS=5000;", (Path(REPO) / "src/85-log.js").read_text())
        self.assertIn("DIAG_FIELD_POLL_MS=3000;", (Path(REPO) / "src/86-diagnostics.js").read_text())
        log = app_function_source("async function diagLogPane(")
        tick = log[log.index("const timer=setInterval("):]
        self.assertIn('diagGateNow()!=="idle"', tick.split("LOG_POLL_MS)", 1)[0])
        pane = app_function_source("async function diagFieldPane(")
        tick = pane[pane.index("const timer=setInterval("):].split("DIAG_FIELD_POLL_MS)", 1)[0]
        self.assertIn('diagGateNow()!=="idle"', tick)
        self.assertIn("recorder.read(run.signal,true)", tick)
        self.assertIn("!recorder.busy&&!recorder.reading", tick)
        for source in (log, pane):
            self.assertEqual(source.count("diagGateWatch(signal,"), 1)

    def test_one_recorder_owner_per_document(self):
        diag = (Path(REPO) / "src/86-diagnostics.js").read_text()
        self.assertEqual(diag.count("diagRecorder("), 2)
        self.assertIn("\nconst diagRecorderSession=diagRecorder();\n", diag)
        mount = app_function_source("async function mountDiagnostics(")
        self.assertLess(mount.index("diagRecorderSession.join(signal)"), mount.index("await "))
        self.assertNotIn("diagRecorder(", mount)

    def test_download_deadlines_run_to_the_end_of_a_held_body(self):
        # The headers arrive at once and the body is held: the deadline of each kind (20 s support package, 900 s field
        # log) still ends the download, timed by a fake clock against the built api.request and diagDownload. The mutant
        # that clears the deadline once the headers arrived stays pending, so this scenario tells the two apart.
        from ui_fixtures import APP_JS
        start = APP_JS.index("\nconst api={") + 1
        real = APP_JS[start:APP_JS.index("\n};\n", start) + 3]
        header_cleanup = "if(!response.body&&!options.keepBodySignal)cleanup();"
        self.assertEqual(real.count(header_cleanup), 1)
        helpers = "\n".join(app_function_source(prefix) for prefix in (
            "const DIAG_SUPPORT_TIMEOUT_MS=", "function requestAbortError(", "function diagTransferCause(", "async function diagDownload("))
        prelude = r"""
const clock={now:0,timers:[]};
globalThis.setTimeout=(fn,ms)=>{const timer={fn,at:clock.now+ms};clock.timers.push(timer);return timer;};
globalThis.clearTimeout=timer=>{const at=clock.timers.indexOf(timer);if(at>=0)clock.timers.splice(at,1);};
const flush=async()=>{for(let i=0;i<10;i++)await new Promise(resolve=>setImmediate(resolve));};
const advance=async ms=>{const end=clock.now+ms;for(;;){clock.timers.sort((a,b)=>a.at-b.at);const next=clock.timers[0];if(!next||next.at>end)break;clock.timers.shift();clock.now=next.at;next.fn();await flush();}clock.now=end;await flush();};
const tr=key=>key,restartHoldActive=()=>false,signInRedirect=()=>{};let csrfToken=null;
// Headers at once; every body reader is held until the request's own signal aborts it, as fetch does.
globalThis.fetch=async(path,options)=>{const held=()=>new Promise((resolve,reject)=>{const fail=()=>reject(Object.assign(new Error("aborted"),{name:"AbortError"}));if(options.signal.aborted)return fail();options.signal.addEventListener("abort",fail,{once:true});});
  return{ok:true,status:200,body:{},json:held,text:held,blob:held,arrayBuffer:held};};
"""
        body = r"""
(async()=>{const out=[];for(const [kind,deadline] of [["support",20000],["field",900000]]){const begin=clock.now;let outcome="pending",cause=null;
  diagDownload(kind,new AbortController().signal).then(()=>{outcome="file";},error=>{outcome=error.name+"@"+(clock.now-begin);cause=diagTransferCause(error);});
  await flush();await advance(deadline-1);const before=outcome;await advance(1);out.push([kind,before,outcome,cause]);await advance(deadline*2);}
  console.log(JSON.stringify(out));})();"""
        expected = [["support", "pending", "TimeoutError@20000", "diag.transfer_timeout"],
                    ["field", "pending", "TimeoutError@900000", "diag.transfer_timeout"]]
        self.assertEqual(self.node(prelude + real + helpers + body), expected)
        mutant = real.replace(header_cleanup, "cleanup();")
        self.assertEqual(self.node(prelude + mutant + helpers + body),
                         [["support", "pending", "pending", None], ["field", "pending", "pending", None]])


class LogRows(unittest.TestCase):
    """Unit B (#120): rows of the log tab, read through the real Logger."""

    def test_start_text_only_for_device_start_lines(self):
        from support import cfg  # installs the host time facade
        from cfg_logging import Logger
        self.assertIsNotNone(cfg)
        # The same line forms the device writes: log_boot ("----- <text>"), the repeat and rate-limit summaries, the
        # copied history frame, a restart mark and ordinary severity lines (two of them carrying start text).
        lines = ["[%9.1f] ----- %s" % (22.5, "Start: cause HARD, failed boots 0 | V0"),
                 "[%9.1f] ----- previous message %dx repeated" % (30.0, 3),
                 "[%9.1f] ----- %d more %s lines suppressed (rate limit)" % (31.0, 4, "WARN SYNTH"),
                 "--- History before the last restart ---", "----- Restart -----",
                 "[%9.1f] %-5s %-5s %s" % (32.0, "WARN", "SYNTH", "synthetic warning"),
                 "[%9.1f] %-5s %-5s %s" % (33.0, "INFO", "SYS", "Start: cause HARD, failed boots 0"),
                 # a severity line whose message quotes a start mark: it has a level, so it is no start mark
                 "[%9.1f] %-5s %-5s %s" % (34.0, "WARN", "SYNTH", "[      1.0] ----- Start: quoted")]
        logger = Logger({}, cfg.SEVERITIES, clock=lambda: 0)
        logger.read_error = lambda: "\n".join(lines)
        entries = logger.read_entries(limit=200)["entries"]
        self.assertEqual([entry["level"] for entry in entries], ["", "", "WARN", "", "", "WARN", "INFO", "WARN"])
        script = app_function_source("function logStartText(") + \
            ";console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8')).map(logStartText)));"
        result = subprocess.run([NODE, "-e", script], cwd=REPO, check=True, text=True, input=json.dumps(entries),
                                capture_output=True, timeout=60)
        self.assertEqual(json.loads(result.stdout),
                         ["Start: cause HARD, failed boots 0 | V0", None, None, None, None, None, None, None])

    def test_start_text_reads_both_firmware_formats(self):
        # Entries exactly as the stamping firmware's tests assert them (tests/test_log_sink.py at 387b9d7e,
        # ClockStamp): old-format unlabelled lines arrive without the raw prefix too, stamped ones carry utc.
        new = [{"seq": 2, "elapsed_sec": 1.0, "level": "", "source": "", "message": "----- Start: V16"},
               {"seq": 8, "elapsed_sec": 12.5, "utc": 1790000012 - 946684800, "level": "", "source": "",
                "message": "----- Start: V17"},
               {"seq": 1, "elapsed_sec": 11.0, "level": "", "source": "", "message": "----- previous message 2x repeated"},
               {"seq": 4, "elapsed_sec": None, "level": "", "source": "", "message": "--- History before the last restart ---"},
               {"seq": 9, "elapsed_sec": 12.5, "utc": 1790000012 - 946684800, "level": "WARN", "source": "SYS",
                "message": "new"}]
        script = app_function_source("function logStartText(") + \
            ";console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8')).map(logStartText)));"
        result = subprocess.run([NODE, "-e", script], cwd=REPO, check=True, text=True, input=json.dumps(new),
                                capture_output=True, timeout=60)
        self.assertEqual(json.loads(result.stdout), ["Start: V16", "Start: V17", None, None, None])

    def test_log_time_uses_only_the_device_clock(self):
        # The page's clock is fixed at 2026-11-18 12:00 UTC; utc counts device seconds since 2000.
        sec = "(Date.UTC(%s)/1000-946684800)"
        script = (
            "globalThis.RtkI18n=require(process.cwd()+'/i18n.js');const Real=Date;"
            "globalThis.Date=class extends Real{constructor(...a){super(...(a.length?a:[Real.UTC(2026,10,18,12)]));}};"
            "Date.UTC=Real.UTC;" + app_function_source("const fmt=") + ";" + app_function_source("function logTime(") +
            ";const items=[{utc:" + sec % "2026,10,18,10,22,3" + ",elapsed_sec:5},{utc:" + sec % "2026,10,17,23,59,58" +
            "},{elapsed_sec:12.5},{utc:0,elapsed_sec:3},{utc:'848317927',elapsed_sec:4},{utc:1.5,elapsed_sec:6},{}];"
            "const out={};for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]=items.map(item=>logTime(item));"
            "out[l+'_file']=items.slice(0,3).map(item=>logTime(item,true));}"
            "console.log(JSON.stringify(out));")
        result = subprocess.run([NODE, "-e", script], cwd=REPO, check=True, text=True, capture_output=True,
                                timeout=60, env=dict(os.environ, TZ="UTC"))
        out = json.loads(result.stdout.replace(" ", " "))
        self.assertEqual(out["en"], ["10:22:03 AM", "2026-11-17 11:59:58 PM", "+12.5 s", "+3.0 s", "+4.0 s", "+6.0 s", ""])
        self.assertEqual(out["de"], ["10:22:03", "17.11.2026 23:59:58", "+12,5 s", "+3,0 s", "+4,0 s", "+6,0 s", ""])
        # R-293: a file line always carries the date, today too; an unstamped line stays elapsed.
        self.assertEqual(out["en_file"], ["2026-11-18 10:22:03 AM", "2026-11-17 11:59:58 PM", "+12.5 s"])
        self.assertEqual(out["de_file"], ["18.11.2026 10:22:03", "17.11.2026 23:59:58", "+12,5 s"])
        self.assertNotIn("Date.now", app_function_source("function logTime("))

    def test_log_has_no_clock_mode(self):
        # Times come from logTime (test_log_time_uses_only_the_device_clock, diag logLayout (f)/(h)).
        pane = app_function_source("async function diagLogPane(")
        for gone in ("bootEpoch", "formatDateTime", '"clock"', "clockTime", "Time since start", "Clock time"):
            self.assertNotIn(gone, pane)


class RtcmRows(unittest.TestCase):
    """Unit C (#120): RTCM table rows and the one stream state, from observed data only."""

    def node(self, source):
        result = subprocess.run([NODE, "-e", source], cwd=REPO, check=True, text=True, capture_output=True, timeout=60)
        return json.loads(result.stdout)

    def rows(self, cases):
        source = app_function_source("function rtcmRows(") + \
            ";console.log(JSON.stringify(%s.map(([m,f])=>rtcmRows(m,f))));" % json.dumps(cases)
        return self.node(source)

    def test_absent_types_only_for_received_msm_families(self):
        single, mixed, empty, station = self.rows([[{"1075": 2, "1085": 3}, ["MSM5"]],
                                                   [{"1074": 1, "1077": 1}, ["MSM4", "MSM7"]],
                                                   [{}, []], [{"1005": 1}, ["MSM5"]]])
        self.assertEqual(single, [{"type": 1075, "count": 2}, {"type": 1085, "count": 3},
                                  {"type": 1095, "count": 0, "absent": True}, {"type": 1125, "count": 0, "absent": True}])
        # Per received family the three GPS/GLONASS/Galileo/BeiDou types that did not arrive; SBAS and QZSS never.
        self.assertEqual([row["type"] for row in mixed], [1074, 1077, 1084, 1087, 1094, 1097, 1124, 1127])
        self.assertEqual([row["type"] for row in mixed if row.get("absent")], [1084, 1087, 1094, 1097, 1124, 1127])
        self.assertTrue(all(row["count"] == 0 for row in mixed if row.get("absent")))
        # Nothing received: no invented expectation; station messages are never added.
        self.assertEqual(empty, [])
        self.assertEqual([row["type"] for row in station], [1005, 1075, 1085, 1095, 1125])
        self.assertEqual(self.rows([[None, None], [{"1006": 1}, []]]), [[], [{"type": 1006, "count": 1}]])

    def test_ntrip_state_from_the_newest_compatible_observation(self):
        # /status answered at uptime 120 s; the live frame is used only when it is fresh and its uptime is higher; on equal uptime
        # (one counter step) "disabled" from either side wins, never a false "flowing"; otherwise the /status answer. Uptime
        # cannot prove the same boot (/status has no boot id).
        source = "let link='live';const currentRoute=()=>({path:'device/diagnostics/rtcm'}),livePollIntervalMs=()=>5000," \
            "liveView=()=>({link});" + app_function_source("function rtcmNtripState(") + \
            """;const status={system:{uptime_sec:120},stats:{ntrip_state:"streaming"}},
live=(state,uptime)=>({network:{ntrip_state:state},system:{uptime_sec:uptime}}),out=[
rtcmNtripState(status,live("disabled",130)),rtcmNtripState(status,live("disabled",120)),rtcmNtripState(status,live("disabled",100)),
rtcmNtripState(status,{system:{uptime_sec:130}}),rtcmNtripState(status,live("disabled",undefined)),rtcmNtripState(status,null),
rtcmNtripState({system:{uptime_sec:120},stats:{ntrip_state:"disabled"}},live("streaming",110)),
rtcmNtripState({stats:{ntrip_state:"disabled"}},live("streaming",130)),
rtcmNtripState({system:{uptime_sec:120},stats:{ntrip_state:"disabled"}},live("streaming",120)),
rtcmNtripState(status,live("connecting",120))];
for(link of ["delayed","lost","connecting"])out.push(rtcmNtripState(status,live("disabled",130)));console.log(JSON.stringify(out));"""
        self.assertEqual(self.node(source), ["disabled", "disabled", "streaming", "streaming", "streaming", "streaming",
                                             "disabled", "disabled", "disabled", "streaming",
                                             "streaming", "streaming", "streaming"])

    def test_stale_follows_the_producer_flag(self):
        source = "const tr=(key,text,params)=>params?key+JSON.stringify(params):key,localText=value=>value," \
            "fmt=(value,digits)=>Number(value).toFixed(digits||0),RTCM_ARRIVAL_LIVE_SEC=5;" + \
            app_function_source("function rtcmState(") + """;console.log(JSON.stringify([
[{stale:true,epoch_age_sec:90,arrival_age_sec:0},"streaming"],[{stale:false,arrival_age_sec:0},"disabled"],
[{stale:false,arrival_age_sec:null,last_msg_age_sec:null},"connecting"],[{stale:false,arrival_age_sec:null,last_msg_age_sec:null},null],
[{stale:true,epoch_age_sec:20,arrival_age_sec:0.3},undefined],[{stale:false,arrival_age_sec:0.3},"streaming"],
[{stale:false,last_msg_age_sec:2},"streaming"],[{stale:false,arrival_age_sec:5.1},"streaming"],[{stale:true,arrival_age_sec:0},"off"]
].map(([rtcm,state])=>{const view=rtcmState(rtcm,state);return[view.state,view.text,view.age,view.flow];})));"""
        self.assertEqual(self.node(source), [
            ["stale", 'ui.corrections_stale{"seconds":"90.0"}', 0, False], ["off", "Disabled", 0, False],
            ["na", "diag.no_data", None, False], ["na", "ui.why_state_unknown", None, False],
            # The producer flag alone makes the stream stale, whatever the NTRIP substate (here: none at all).
            ["stale", 'ui.corrections_stale{"seconds":"20.0"}', 0.3, False],
            ["ok", "diag.flow", 0.3, True], ["ok", "diag.flow", 2, True],
            ["na", "Stream interrupted", 5.1, False], ["off", "Disabled", 0, False]])
