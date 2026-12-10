# SPDX-License-Identifier: AGPL-3.0-only
"""Gate display in the field app: the header pill names a blocked measurement gate, the checklist
shows an unknown correction age as unknown, and each hero tile shows only the state of its own check.
Display only; the device gate is unchanged."""

import host_fakes  # noqa: F401 - initializes the host import path and device fakes
import re
import unittest

import ui_fixtures as test_ui

APP_JS = test_ui.APP_JS
APP_CSS = test_ui.APP_CSS
NODE = test_ui.NODE
run_gate_node = test_ui.run_gate_node


def section(start, end):
    return APP_JS[APP_JS.index(start):APP_JS.index(end)]


class TestPillGate(unittest.TestCase):
    PREFIXES = ("function pillGate(",)
    EXPORTS = ("pillGate",)

    def test_pill_gate_state_under_node(self):
        if NODE is None:
            self.skipTest("node is unavailable")
        out = run_gate_node(r"""
const dgps = Object.assign({}, fix, {qual: 2, fix_status_text: "DGPS", receiver_accuracy: {horizontal_sigma_m: 5.7, altitude_sigma_m: 9}});
const rtk = Object.assign({}, fix, {qual: 4, fix_status_text: "RTK_FIXED", sats: 20, hdop: 0.6, correction_age_sec: 1.2});
const state = (l, link, stale) => g.pillGate(l, link || "live", Boolean(stale));
eq("blocked", state(reasonLive(["rtk_fixed_required"], {current_fix: dgps})), "blocked");
eq("blocked while delayed", state(reasonLive(["rtk_fixed_required"], {current_fix: dgps}), "delayed"), "blocked");
eq("ready", state(reasonLive([], {current_fix: rtk})), "ready");
eq("rejected without reason", state(withVerdict({accepted: false, reasons: [], limits}, {current_fix: rtk})), "blocked");
eq("accepted with a reason follows the rows", state(withVerdict({accepted: true, reasons: ["hdop_too_high"], limits}, {current_fix: rtk})), "blocked");
eq("accepted as a string", state(withVerdict({accepted: "yes", reasons: [], limits}, {current_fix: rtk})), "blocked");
for (const verdict of [null, undefined, "x", 7]) eq("no verdict " + verdict, state(withVerdict(verdict, {current_fix: rtk})), "unknown");
eq("no live", [null, undefined].map(item => state(item)), ["unknown", "unknown"]);
eq("stale fix", state(reasonLive([], {current_fix: rtk}), "live", true), "unknown");
eq("lost link", state(reasonLive(["rtk_fixed_required"], {current_fix: dgps}), "lost"), "unknown");
eq("connecting", state(reasonLive([], {current_fix: rtk}), "connecting"), "unknown");
""", extra_prefixes=self.PREFIXES, extra_exports=self.EXPORTS)
        self.assertEqual(out["failures"], [])

    def test_pill_keeps_the_gate_out_of_sight(self):
        # #110 R-10 Q2 (provisional, user check at rc8): the pill shows fix quality and link only; the gate stays in
        # title/aria-label (and once in the hero). Class, symbol and data-link never come from the gate (#21b).
        body = section("function updateGlobalStatus(", "function setHeader(")
        self.assertIn("target.dataset.link=pill.state;symbol.textContent=pill.symbol;", body)
        apply_link = re.search(r"const applyLink=pill=>\{([^}]*)\}", body).group(1)
        self.assertNotIn("gate", apply_link.lower())
        self.assertNotIn("label.dataset.gate=", body)
        self.assertNotIn("dataset.gate", body)
        self.assertIn("pillGate(live,link,stale)", body)
        self.assertIn('tr("ui.pill_measurement_blocked"', body)
        self.assertNotIn("ui.pill_gate_blocked", body)
        self.assertNotIn('"ui.pill_gate_blocked"', test_ui.I18N_JS)
        self.assertEqual(len(test_ui.dictionary_texts("ui.pill_measurement_blocked")), 2, "en and de")

    def test_pill_label_has_no_gate_colour(self):
        from theme_fixtures import contrast, read_css, theme_tokens
        self.assertNotIn(".live-state b[data-gate=", APP_CSS)
        for theme, tokens in theme_tokens(read_css()).items():
            self.assertEqual(tokens["--muted"], tokens["--text-muted"], theme)
            self.assertGreaterEqual(contrast(tokens["--text-muted"], tokens["--surface"]), 4.5, theme)


class TestUnknownCorrectionAge(unittest.TestCase):
    WHY_PREFIXES = test_ui.PageFixture.WHY_PREFIXES
    WHY_EXPORTS = test_ui.PageFixture.WHY_EXPORTS

    def test_corrections_row_is_unknown_without_an_age_under_node(self):
        if NODE is None:
            self.skipTest("node is unavailable")
        out = run_gate_node(r"""
const live = (age, reasons, extra) => reasonLive(reasons, Object.assign({current_fix: Object.assign({}, fix, {correction_age_sec: age})}, extra || {}));
const row = (age, reasons, extra) => g.gateRows(live(age, reasons, extra)).find(item => item.id === "corrections");
const noAge = Object.assign({}, fix); delete noAge.correction_age_sec;
eq("null age", row(null, []).state, "unknown");
eq("absent age", g.gateRows(reasonLive([], {current_fix: noAge})).find(item => item.id === "corrections").state, "unknown");
eq("known ages", [1.2, 5, 60].map(age => row(age, []).state), ["ok", "ok", "ok"]);
eq("device reason wins", [row(null, ["corrections_too_old"]).state, row(12, ["corrections_too_old"]).state], ["fail", "fail"]);
eq("detail unchanged", row(null, []).detail, "corrections age unknown (max. 5.0 s)");
eq("no reason texts", row(null, []).reasonTexts, []);
eq("other rows stay ok", g.gateRows(live(null, [])).filter(item => item.id !== "corrections").map(item => item.state), ["ok", "ok", "ok", "ok", "ok"]);
eq("no headline", g.gateHeadline(live(null, [])), null);
eq("stale fails every row", g.gateRows(live(null, [], {current_fix: Object.assign({}, fix, {correction_age_sec: null, stale: true})})).map(item => item.state),
  ["fail", "fail", "fail", "fail", "fail", "fail"]);
""")
        self.assertEqual(out["failures"], [])

    def test_why_corrections_step_is_unknown_without_an_age_under_node(self):
        if NODE is None:
            self.skipTest("node is unavailable")
        out = run_gate_node(r"""
const view = {age: 1000, link: "live"};
const base = (age, extra) => Object.assign({
  link: {receiver: "ok", uart_silence_ms: 40, corrections: "ok", rtcm_silence_ms: 90},
  network: {ntrip_state: "streaming", ntrip_config: "ready", access_state: "ONLINE"},
  gnss_accuracy: {state: "receiving"},
  rtcm: {mount: "MOUNT1", epoch_age_sec: 1, arrival_age_sec: 0.2, stale: false},
  current_fix: Object.assign({}, fix, {correction_age_sec: age})}, extra || {});
const steps = (age, reasons, extra) => g.whyNotSteps(reasonLive(reasons, base(age, extra)), view);
const unknown = steps(null, []);
eq("unknown age step", [unknown[4].state, unknown[4].text], ["unknown", dict.en["ui.why_corrections_age_unknown"]]);
eq("unknown age is no cause", g.whyNotCause(unknown), -1);
eq("other steps ok", unknown.filter(step => step.id !== "corrections").map(step => step.state), ["ok", "ok", "ok", "ok", "ok"]);
eq("known age ok", steps(1.2, [])[4].state, "ok");
eq("device reason fails", steps(null, ["corrections_too_old"])[4].state, "fail");
eq("late corrections still warn", steps(null, [], {link: {receiver: "ok", corrections: "stale"}})[4].state, "warn");
""", extra_prefixes=self.WHY_PREFIXES, extra_exports=self.WHY_EXPORTS)
        self.assertEqual(out["failures"], [])

    def test_unknown_rows_never_count_as_failing(self):
        core = section("function renderStatusCore(", "function measureActionModel(")
        model = APP_JS[APP_JS.index("function measureActionModel("):]
        model = model[:model.index("\n")]
        # Only a failing row closes the gate: an unknown row informs, it never blocks the hero or the actions.
        self.assertIn('rows=gateRows(l),accepted=!rows.some(row=>row.state==="fail")', core)
        self.assertIn('accepted=!gateRows(l).some(row=>row.state==="fail")', model)
        self.assertNotIn('every(row=>row.state==="ok")', APP_JS)

    def test_unknown_row_renders_neutral(self):
        core = section("function renderStatusCore(", "function measureActionModel(")
        self.assertIn('state==="unknown"?"na":state', core)
        self.assertIn('r.mark.update({state:mark})', core)
        # Native Kit's n/a mark is neutral; the server unknown row still cannot fail the gate.
        self.assertIn('.kit-mark{display:inline-flex;flex:none;color:var(--neutral-strong)', APP_CSS)
        self.assertIn('na:"M12 2a10 10 0 1 0 .1 0M7 12h10"', APP_JS)


class TestHeroMetricStates(unittest.TestCase):
    PREFIXES = ("function metricStates(",)
    EXPORTS = ("metricStates", "fixIsStale")

    def test_each_tile_follows_its_own_row_under_node(self):
        if NODE is None:
            self.skipTest("node is unavailable")
        out = run_gate_node(r"""
const ready = Object.assign({}, fix, {qual: 4, sats: 20, hdop: 0.6, correction_age_sec: 1.2});
const tiles = (reasons, patch, extra) => {
  const live = reasonLive(reasons, Object.assign({current_fix: Object.assign({}, ready, patch || {})}, extra || {}));
  return g.metricStates(g.gateRows(live), g.fixIsStale(live.current_fix));
};
// The field report: DGPS, both sigmas too large, 40 satellites and no correction age.
const dgps = {qual: 2, sats: 40, hdop: 0.6, correction_age_sec: null, receiver_accuracy: {horizontal_sigma_m: 5.7, altitude_sigma_m: 9.1}};
eq("field report", tiles(["rtk_fixed_required", "gst_horizontal_error_too_high", "gst_vertical_error_too_high"], dgps),
  {horizontal: "fail", vertical: "fail", satellites: "ok", corrections: "unknown"});
eq("fix type alone fails no tile", tiles(["rtk_fixed_required"], dgps), {horizontal: "ok", vertical: "ok", satellites: "ok", corrections: "unknown"});
eq("ready", tiles([]), {horizontal: "ok", vertical: "ok", satellites: "ok", corrections: "ok"});
eq("horizontal sigma", tiles(["gst_horizontal_error_too_high"]), {horizontal: "fail", vertical: "ok", satellites: "ok", corrections: "ok"});
eq("horizontal spread", tiles(["horizontal_spread_too_high"]), {horizontal: "fail", vertical: "ok", satellites: "ok", corrections: "ok"});
eq("vertical sigma", tiles(["gst_vertical_error_too_high"]), {horizontal: "ok", vertical: "fail", satellites: "ok", corrections: "ok"});
for (const code of ["too_few_satellites", "hdop_too_high"])
  eq(code, tiles([code]), {horizontal: "ok", vertical: "ok", satellites: "fail", corrections: "ok"});
eq("corrections too old", tiles(["corrections_too_old"]), {horizontal: "ok", vertical: "ok", satellites: "ok", corrections: "fail"});
eq("corrections too old without an age", tiles(["corrections_too_old"], {correction_age_sec: null}).corrections, "fail");
eq("unknown age", tiles([], {correction_age_sec: null}).corrections, "unknown");
for (const code of ["gst_required", "no_position", "altitude_required", "future_code"])
  eq(code + " fails no tile", tiles([code]), {horizontal: "ok", vertical: "ok", satellites: "ok", corrections: "ok"});
eq("stale follows the rows", tiles([], {stale: true}), {horizontal: "fail", vertical: "fail", satellites: "fail", corrections: "fail"});
// A stale position keeps the device reasons on the rows: staleness wins before the axis split.
const allFail = {horizontal: "fail", vertical: "fail", satellites: "fail", corrections: "fail"};
eq("stale with a horizontal reason", tiles(["gst_horizontal_error_too_high"], {stale: true}), allFail);
eq("stale with a vertical reason", tiles(["gst_vertical_error_too_high"], {stale: true}), allFail);
eq("stale with a spread reason", tiles(["horizontal_spread_too_high"], {stale: true}), allFail);
eq("stale with both reasons", tiles(["gst_horizontal_error_too_high", "gst_vertical_error_too_high"], {stale: true}), allFail);
eq("stale by age with a horizontal reason", tiles(["gst_horizontal_error_too_high"], {fix_age_ms: 9000, stale: true}), allFail);
const axisRows = [{id: "accuracy", state: "fail", reasons: ["gst_horizontal_error_too_high"]}, {id: "satellites", state: "fail", reasons: []}, {id: "corrections", state: "fail", reasons: []}];
eq("stale flag splits no axis", g.metricStates(axisRows, true), allFail);
eq("fresh rows split the axes", g.metricStates(axisRows, false), {horizontal: "fail", vertical: "ok", satellites: "fail", corrections: "fail"});
eq("no verdict", g.metricStates(g.gateRows(withVerdict(null, {current_fix: ready}))), {horizontal: "ok", vertical: "ok", satellites: "ok", corrections: "ok"});
// An accuracy row that fails without an H- or V-specific reason marks both tiles.
eq("unspecific accuracy failure", g.metricStates([{id: "accuracy", state: "fail", reasons: []}, {id: "satellites", state: "ok", reasons: []}, {id: "corrections", state: "ok", reasons: []}]),
  {horizontal: "fail", vertical: "fail", satellites: "ok", corrections: "ok"});
eq("missing rows are unknown", g.metricStates([]), {horizontal: "unknown", vertical: "unknown", satellites: "unknown", corrections: "unknown"});
""", extra_prefixes=self.PREFIXES, extra_exports=self.EXPORTS)
        self.assertEqual(out["failures"], [])

    def test_tiles_carry_id_and_state_from_the_rows(self):
        mount = test_ui.app_function_source("function mountStatus(")
        self.assertIn('ui.metric("H 1σ (m)","—",{live:true})', mount)
        self.assertIn('ui.metric("V 1σ (m)","—",{live:true})', mount)
        self.assertIn('ui.metric(tr("ui.gate_row_corrections"', mount)
        self.assertNotIn('ui.metric(tr("ui.gate_row_satellites"', mount)
        # #112 B1: the tiles are composed by renderHeldMetrics from the hold register and the rows' states by name.
        core = section("function renderStatusCore(", "function measureActionModel(")
        self.assertIn("renderHeldMetrics(l,now,rows,stale,lost)", core)
        held = test_ui.app_function_source("function renderHeldMetrics(")
        self.assertIn("metricStates(rows,stale)", held)
        self.assertIn('"horizontal"', held)
        self.assertIn('"vertical"', held)
        self.assertIn('"corrections"', held)
        states = test_ui.app_function_source("function metricStates(")
        self.assertNotIn("current_quality", states)
        self.assertNotIn("reasons:", states)

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_metric_updates_deliver_axis_values_labels_and_gate_states(self):
        from held_value_fixtures import HOLD_PREFIXES
        # #112 B1: the real renderHeldMetrics over the real hold register (source "live"); a late or held accuracy is
        # grey with its note (format.held_gst while the device holds the frame), never a "previous" label suffix.
        out = run_gate_node(r"""
const show=(current,reasons,lost=false,t=10000)=>{
  const live=reasonLive(reasons,{current_fix:current,system:{boot_id:"b1"}}),models=[];g.liveHoldReset();g.noteLiveAnswer(live,t);
  g.refs={metrics:[0,1,2].map(()=>({update:model=>models.push(model)}))};
  g.renderHeldMetrics(live,t,g.gateRows(live),g.fixIsStale(current),lost);return models;
};
const current={...fix,correction_age_sec:1.2,fix_age_ms:0};
out.current=show(current,['gst_horizontal_error_too_high']);
const previous={...current,utc:'120001.00',receiver_accuracy:undefined,previous_receiver_accuracy:{utc:'120000.00',age_ms:900,horizontal_sigma_m:.123,altitude_sigma_m:.234}};
out.previous=show(previous,['rtk_fixed_required','gst_required']);
const heldReasons=['rtk_fixed_required','gst_horizontal_error_too_high','gst_vertical_error_too_high'],held={...previous,pending_gst:true};
out.held=show(held,heldReasons);
out.late=show({...held,previous_receiver_accuracy:{...previous.previous_receiver_accuracy,age_ms:1500}},heldReasons);
out.expired=show({...previous,previous_receiver_accuracy:{...previous.previous_receiver_accuracy,age_ms:2000}},['rtk_fixed_required','gst_required']);
out.partial=show({...current,receiver_accuracy:{horizontal_sigma_m:.123,altitude_sigma_m:null}},['gst_required']);
out.stale=show({...current,stale:true},[]);
out.gst=dict.en['format.held_gst'];
// One register over a sequence (no reset): the device holds the GGA frame (pending_gst), then GST turns late at 1500 ms.
const step=(current,reasons,t,lost=false)=>{const live=reasonLive(reasons,{current_fix:current,system:{boot_id:"b1"}}),models=[];g.noteLiveAnswer(live,t);
  g.refs={metrics:[0,1,2].map(()=>({update:model=>models.push(model)}))};g.renderHeldMetrics(live,t,g.gateRows(live),g.fixIsStale(current),lost);return models;};
g.liveHoldReset();
out.seq=[step({...current,fix_seq:11},[],20000),step({...held,fix_seq:12},heldReasons,20500),
 step({...held,fix_seq:13,previous_receiver_accuracy:{...previous.previous_receiver_accuracy,age_ms:1500}},heldReasons,21100),
 step({...held,fix_seq:13,previous_receiver_accuracy:{...previous.previous_receiver_accuracy,age_ms:1500}},heldReasons,33000,true)];
""", extra_prefixes=HOLD_PREFIXES + ("let statusRefs=", "function renderHeldMetrics("),
                            extra_exports=("liveHoldReset", "noteLiveAnswer", "fixIsStale", "renderHeldMetrics",
                                           "set refs(value){statusRefs=value;}"))
        self.assertEqual(out["failures"], [])
        pick = lambda models, key: [item[key] for item in models]
        self.assertEqual(pick(out["current"], "value"), ["0.051", "0.083", "1.2"])
        self.assertEqual(pick(out["current"], "state"), ["fail", "ok", "ok"])
        self.assertEqual(pick(out["current"], "label")[:2], ["H 1σ (m)", "V 1σ (m)"])
        for case in ("current", "previous", "held", "late", "expired", "partial", "stale"):
            self.assertFalse(any("previous" in item["label"] for item in out[case]), case + ": no label suffix")
        # A held GGA frame (pending_gst) shows the GST frame it matches; without a held value nothing is shown as current.
        self.assertEqual(pick(out["held"], "value")[:2], ["0.123", "0.234"])
        self.assertEqual(pick(out["held"], "state")[:2], ["fail", "fail"])
        for case in ("previous", "late", "expired", "partial", "stale"):
            self.assertEqual(pick(out[case], "state")[:2], ["na", "na"], case)
            self.assertFalse(any(item["held"] for item in out[case][:2]), case)
        self.assertEqual(pick(out["partial"], "value")[:2], ["0.123", None])
        self.assertEqual(pick(out["stale"], "state"), ["na", "na", "na"])
        # One register over a sequence: from 1500 ms the late GST is held grey with the GST note, then with its age.
        current, held_frame, late, lost = out["seq"]
        self.assertEqual(pick(current, "state"), ["ok", "ok", "ok"])
        self.assertEqual(pick(held_frame, "value")[:2], ["0.123", "0.234"])
        self.assertEqual([pick(late, key)[:2] for key in ("value", "state", "note", "held")],
                         [["0.123", "0.234"], ["stale", "stale"], [out["gst"], out["gst"]], [True, True]])
        self.assertEqual(pick(lost, "state"), ["stale", "stale", "stale"])
        self.assertTrue(lost[2]["held"] and lost[2]["note"] and lost[2]["note"] != out["gst"])

    def test_failed_and_unknown_tiles_are_named_in_words(self):
        # State cues now come from the native Kit SVG, with localized accessible words.
        mark = APP_JS[APP_JS.index("function stateMark("):]
        mark = mark[:mark.index("\n")]
        self.assertIn('svg.setAttribute("aria-label",label("state."+model.state,model.state))', mark)
        import json, subprocess
        words=json.loads(subprocess.check_output([NODE, "-e", "console.log(JSON.stringify(require('./i18n.js').dictionaries))"],cwd=test_ui.ROOT,text=True))
        for language in ("en", "de"):
            for state in ("fail", "na", "stale"):
                self.assertTrue(words[language]["kit.state."+state])

    def test_tile_colours_come_from_tokens(self):
        from theme_fixtures import contrast, read_css, theme_tokens
        # Native metric numbers remain full-contrast text. Their state mark carries each axis verdict.
        self.assertIn('color:var(--text)', APP_CSS)
        self.assertIn('.kit-mark[data-state="fail"]', APP_CSS)
        self.assertIn('.kit-mark{display:inline-flex;flex:none;color:var(--neutral-strong)', APP_CSS)
        self.assertNotIn('.readiness-hero.stale-critical .signal', APP_CSS)
        for theme,tokens in theme_tokens(read_css()).items():
            self.assertGreaterEqual(contrast(tokens['--text'],tokens['--surface']),4.5,theme)
            self.assertGreaterEqual(contrast(tokens['--critical-strong'],tokens['--surface']),3,theme)
            self.assertGreaterEqual(contrast(tokens['--neutral-strong'],tokens['--surface']),3,theme)


if __name__ == "__main__":
    unittest.main()
