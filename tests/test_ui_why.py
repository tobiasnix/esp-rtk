# SPDX-License-Identifier: AGPL-3.0-only
"""Why's actual producer model, protected live ownership, and native history fences."""
import hashlib
import json
from pathlib import Path
import unittest

from source_pins import assert_function_pins, pin_mismatches
from ui_fixtures import without_field_setup_seams

from ui_fixtures import PageFixture, run_gate_node
from ui_fixtures import APP_JS, GATE_DECLARATION_PREFIXES, app_function_source, dictionary_texts
from navigation_fixtures import ROUTE_PREFIXES, run_app_node

ROOT = Path(__file__).resolve().parents[1]


class TestWhyModel(PageFixture):
    def test_real_details_first_red_and_no_cached_status_on_loss(self):
        out = run_gate_node(r'''
const live=reasonLive([], {current_fix:{...fix,qual:4,fix_status_text:"RTK_FIXED",fix_age_ms:800},
 link:{receiver:"ok",corrections:"ok"},board:{wifi_rssi:-61},gnss_accuracy:{state:"receiving"},
 network:{net_mode:"STA",access_state:"ONLINE",ntrip_state:"backoff",ntrip_config:"complete",last_ntrip_error_code:"network_error",ntrip_error_age_sec:0,ntrip_attempt:0},
 rtcm:{mount:"M<&>",epoch_age_sec:.7}});
const status={stats:{wifi_ssid_active:"Field <&>",last_ntrip_error:"ECONNRESET <&>",ntrip_backoff_sec:8},log_counts:{error:3}};
let steps=g.whyNotSteps(live,{link:"live",age:1000},status);
eq("actual receiver",steps[1].detail.includes("0.8")&&steps[1].detail.includes("7 satellites"),true);
eq("actual SSID and RSSI literal",steps[2].detail,"Field <&> · -61 dBm");
eq("actual errno",steps[3].detail.includes("ECONNRESET <&>"),true);
eq("backoff",steps[3].detail.includes("8.0"),true);
eq("zero provenance is valid",steps[3].detail.includes("Error 0.0 s ago")&&steps[3].detail.includes("Attempt 0"),true);
eq("actual limit and epoch",steps[4].detail.includes("12.0")&&steps[4].detail.includes("5.0")&&steps[4].detail.includes("0.7"),true);
const malformed=g.whyNotSteps({...live,network:{...live.network,ntrip_attempt:-2,ntrip_error_age_sec:null}},{link:"live",age:1000},{stats:{wifi_ssid_active:{guess:"fake"},last_ntrip_error:{guess:"fake"},ntrip_backoff_sec:-3}});
eq("malformed optional metadata stays unknown",JSON.stringify(malformed).includes("[object Object]")||malformed[3].detail.includes("Attempt -2")||malformed[3].detail.includes("Retry in -3"),false);

eq("first red caster",g.whyNotCause(steps),3);
for(const prefix of ["warn","off","unknown","ok"]){
 eq("only red cause after "+prefix,g.whyNotCause([{state:prefix},{state:"fail"},{state:"fail"}]),1);
 eq("no red cause for "+prefix,g.whyNotCause([{state:prefix}]),-1);
}
let lost=g.whyNotSteps(live,{link:"lost",age:12000},status);
eq("lost states",lost.map(step=>step.state),["fail","unknown","unknown","unknown","unknown","unknown"]);
eq("last known live",lost[1].detail.startsWith("Last known:"),true);
eq("no stale status-only details",JSON.stringify(lost).includes("ECONNRESET")||JSON.stringify(lost).includes("Field <&>"),false);
eq("no invented former values",g.whyNotSteps(null,{link:"lost",age:null},status).slice(1).every(step=>!step.detail),true);
const ap={...live,network:{...live.network,net_mode:"AP_SETUP",access_state:"SETUP",ntrip_state:"waiting_wifi"}};
steps=g.whyNotSteps(ap,{link:"live",age:1000},status);
eq("hotspot neutral",[steps[2].state,steps[2].detail],["off",""]);
eq("hotspot not red",g.whyNotCause(steps),-1);
for(const [label,access,error,state] of [["configured STA failure","RECOVERY","authentication_failed","warn"],["blocked rollback","RECOVERY",null,"warn"],["unavailable access",null,null,"unknown"]]){
 const recovery={...live,network:{net_mode:"AP_RECOVERY",access_state:access,ntrip_state:"waiting_wifi",last_wifi_error:error}};
 const row=g.whyNotSteps(recovery,{link:"live",age:1000},status)[2];
 eq(label+" actual recovery state",row.state,state);eq(label+" no absent configuration claim",/not configured|unconfigured|no internet Wi-Fi configured|keeps trying/i.test(row.text),false);eq(label+" stale station details hidden",row.detail,"");eq(label+" not an invented red cause",g.whyNotCause(g.whyNotSteps(recovery,{link:"live",age:1000},status)),-1);
}
eq("forced setup does not infer absent credentials",/configured|unconfigured/i.test(g.whyNotSteps(ap,{link:"live",age:1000},status)[2].text),false);

const pending={...live,network:{...live.network,ntrip_state:"streaming"},current_fix:{...live.current_fix,utc:"120001.00",pending_gst:true,receiver_accuracy:null,previous_receiver_accuracy:{utc:"120000.00",age_ms:900,horizontal_sigma_m:.021,altitude_sigma_m:.034}}};
steps=g.whyNotSteps(pending,{link:"live",age:1000});
eq("GST actual held quality",steps[5].detail.includes("0.021")&&steps[5].detail.includes("0.034"),true);
eq("GST does not invent cause",g.whyNotCause(steps),-1);
for(const lang of ["en","de"])for(const key of Object.keys(dict.en).filter(key=>key.startsWith("ui.why_")||key.startsWith("why.")))eq("registered "+lang+key,typeof dict[lang][key],"string");
''', extra_prefixes=self.WHY_PREFIXES, extra_exports=self.WHY_EXPORTS)
        self.assertEqual(out["failures"], [])


class TestWhyOwnership(unittest.TestCase):
    def test_transport_and_gate_source_remain_exact(self):
        expected = json.loads((ROOT / "tests/fixtures/m3_why_protected.json").read_text())
        # Gate declarations are pinned one by one; transport files stay whole in m3_shell_transport.json.
        assert_function_pins(self, expected)
        source = without_field_setup_seams(self,"src/90-live-router.js",(ROOT / "src/90-live-router.js").read_text())
        for name, digest in expected["router"].items():
            line = next(line for line in source.splitlines()
                        if line.startswith(("function " + name + "(", "async function " + name + "(")))
            start = source.index(line)
            body = source[start:source.index("\n}\n", start) + 2] if line.endswith("{") else line
            self.assertEqual(hashlib.sha256(body.encode()).hexdigest(), digest, name)


# #112 B2: "Why not?" is a disclosure on the gate card. The harness loads the real whyDisclosure with the real gate and
# why helpers; DOM, kit, store, shell and api are small recording stubs, the clock and the timers are fake.
WHY_DISCLOSURE_STUBS = r"""
let now = 0, timerId = 0, leavingDocument = false, restart = false, view = {link: "live", age: 500};
let maxOpen = 0;
const timers = [], reads = [], navs = [], listeners = [];
const performance = {now: () => now};
const setTimeout = (fn, ms) => { const timer = {fn, at: now + Math.max(0, ms || 0), id: ++timerId}; timers.push(timer); return timer.id; };
const clearTimeout = id => { const index = timers.findIndex(timer => timer.id === id); if (index >= 0) timers.splice(index, 1); };
const flush = () => new Promise(resolve => setImmediate(resolve));
const advance = async ms => { const end = now + ms; for (;;) { timers.sort((a, b) => a.at - b.at || a.id - b.id); const next = timers[0];
  if (!next || next.at > end) break; timers.shift(); now = next.at; next.fn(); await flush(); } now = end; await flush(); };
const on = (target, type, fn, options) => { listeners.push({target, type, fn}); if (options && options.signal)
  options.signal.addEventListener("abort", () => { const index = listeners.findIndex(item => item.fn === fn && item.type === type); if (index >= 0) listeners.splice(index, 1); }, {once: true}); };
const fire = (target, type) => { for (const item of listeners.filter(item => item.target === target && item.type === type)) item.fn(); };
const document = {hidden: false, addEventListener: (type, fn, options) => on("document", type, fn, options)};
const navigator = {onLine: true};
const addEventListener = (type, fn, options) => on("window", type, fn, options);
const liveDialogChecks = new Set();
const restartHoldActive = () => restart;
const MEASURE_ROUTE = "measure";
const livePollIntervalMs = () => 2000;
const liveView = () => view;
const currentRoute = () => ({path: MEASURE_ROUTE});
const store = {state: {live: null}};
const shell = {navigate: route => navs.push(route)};
const api = {json(path, options) { return new Promise((resolve, reject) => { const read = {path, signal: options.signal, resolve, reject, aborted: false};
  reads.push(read); maxOpen = Math.max(maxOpen, open()); options.signal.addEventListener("abort", () => { read.aborted = true; }, {once: true}); }); }};
const open = () => reads.filter(read => !read.aborted && !read.done).length;
const answer = async (read, data) => { read.done = true; read.resolve(data); await flush(); };
class El { constructor(tag) { this.tag = tag; this.attrs = {}; this.children = []; this.textContent = ""; this.classes = []; this.classList = {add: (...names) => this.classes.push(...names)}; }
  toggleAttribute(name, on) { this.attrs[name] = Boolean(on); } append(...nodes) { this.children.push(...nodes); } }
const h = (tag, attrs, ...children) => { const node = new El(tag); Object.assign(node.attrs, attrs || {}); node.children.push(...children); return node; };
const buttons = [];
const ui = {
  stepList: () => ({model: null, update(model) { this.model = model; }}),
  card: ({content}) => h("section", {}, content),
  button: (kind, options) => { const node = h("button", {}); Object.assign(node, {label: options.label, click: () => options.onActivate(), update(model) { Object.assign(this, model); }}); buttons.push(node); return node; },
  disclosure: options => { const node = h("details", {}); node.model = {open: false, title: options.title}; node.content = options.content; node.focused = 0;
    node.summary = {focus: () => { node.focused++; }}; node.update = model => { Object.assign(node.model, model); };
    node.toggle = value => { node.model.open = value; options.onToggle(value); }; return node; }};
const button = label => buttons.find(node => node.label === label || String(node.label).startsWith(label));
"""

WHY_DISCLOSURE_PREFIXES = tuple(dict.fromkeys(GATE_DECLARATION_PREFIXES + ("const V2_DE=", "function localText(") +
                                              PageFixture.WHY_PREFIXES + ("function measurementApproved(",
                                                                          "function gatePrimaryRow(",
                                                                          # the hero's freshness and the action model's lock (R-272 P2-4/P2-5)
                                                                          "const FIX_STALE_AFTER_MS=", "function fixFreshness(", "let pillEpoch=",
                                                                          "function pillFresh(", "function fieldFixCurrent(", "function storageBlocked(",
                                                                          "const measuringNumber=", "const measureText=", "function measureActionModel(",
                                                                          "function fieldActionModel(", "const WAIT_BACKLOG_FACTOR=",
                                                                          "function whyWaitHint(", "function whyDisclosure(")))

# A DGPS fix: the gate row "fix" fails, every other step is fine, so the first red step is accuracy.
WHY_DGPS_LIVE = r"""
const dgps = () => ({current_fix: {qual: 2, fix_status_text: "DGPS", sats: 14, hdop: 0.7, lat: 50, lon: 8, alt: 100, fix_seq: 3,
    fix_age_ms: 800, stale: false, correction_age_sec: 1.2, receiver_accuracy: {horizontal_sigma_m: 0.011, altitude_sigma_m: 0.02}},
  current_quality: {accepted: false, reasons: ["rtk_fixed_required"], limits: {fix_quality: "RTK_FIXED", min_satellites: 10, max_hdop: 1.5,
    max_correction_age_sec: 5, max_gst_horizontal_sigma_m: 0.05, max_gst_vertical_sigma_m: 0.1, max_horizontal_spread_m: 0.03}},
  link: {receiver: "ok", corrections: "ok"}, gnss_accuracy: {state: "receiving", attempts: 0}, board: {wifi_rssi: -61},
  rtcm: {mount: "MOUNT", epoch_age_sec: 0.7, arrival_age_sec: 0.2, stale: false},
  network: {net_mode: "STA", access_state: "ONLINE", ntrip_state: "streaming", ntrip_config: "complete"}});
"""


class TestWhyDisclosure(unittest.TestCase):
    def run_why(self, body):
        self.assertTrue("\nfunction whyDisclosure(" in APP_JS, "the gate card's disclosure is missing")
        out = run_app_node(WHY_DISCLOSURE_PREFIXES, WHY_DGPS_LIVE + body, stubs=WHY_DISCLOSURE_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        return out

    def test_why_has_no_route_and_no_history_entry(self):
        out = run_app_node(ROUTE_PREFIXES, r"""
const route = resolveRoute("measure/why");
out.route = {view: route.view, page: route.page, path: route.path, params: route.params};
out.bridges = BRIDGES.map(row => row.view);
""")
        self.assertEqual(out["route"], {"view": "measure", "page": "measure", "path": "measure/why", "params": {"focus": "why"}})
        self.assertNotIn("why", out["bridges"])
        router = (ROOT / "src/90-live-router.js").read_text()
        self.assertNotIn("mountWhyRoute", router)
        self.assertNotIn("why:", next(line for line in router.splitlines() if line.startswith("Object.assign(VIEW_MOUNTS,")))
        self.assertNotIn("why:", next(line for line in (ROOT / "src/20-navigation.js").read_text().splitlines()
                                      if line.startswith("Object.assign(ROUTE_META,")))
        why = (ROOT / "src/52-why.js").read_text()
        for gone in ("ui.sheet(", "mountWhySheet", "openWhySheet", "openWhyNot", "whyFocus", "why-sheet"):
            self.assertNotIn(gone, why)
        self.assertTrue("\nfunction whyDisclosure(" in APP_JS, "the gate card's disclosure is missing")
        block = app_function_source("function whyDisclosure(")
        for write in ("pushState", "replaceState", "location.hash=", "history."):
            self.assertNotIn(write, block)
        texts = dictionary_texts("ui.why_close")
        self.assertEqual(len(texts), 2)
        self.assertTrue(all(texts), texts)

    def test_why_reads_status_only_while_open_and_5s_apart(self):
        self.run_why(r"""
store.state.live = dgps();
const signal = new AbortController(), why = whyDisclosure({signal: signal.signal}), status = errors => ({log_counts: {error: errors}});
const logLabel = () => button(RtkI18n.t("ui.log")).label;
why.update(); await advance(20000);
eq("closed: no read", reads.length, 0);
why.node.toggle(true); await flush();
eq("opened: one read at once", [reads.length, reads[0].path, open()], [1, "/status", 1]);
await advance(4000); eq("one read at a time", reads.length, 1);
await answer(reads[0], status(3)); eq("the answer counts", logLabel(), RtkI18n.t("why.log_count", {count: 3}));
await advance(4999); eq("the next read waits 5 s", reads.length, 1);
await advance(1); eq("+5 s: the second read", reads.length, 2);
await answer(reads[1], status(3)); await advance(5000);
eq("third read", reads.length, 3);
document.hidden = true; fire("document", "visibilitychange"); await flush();
eq("hidden: the running read is aborted", [reads[2].aborted, open()], [true, 0]);
await advance(2000); eq("hidden: no read", reads.length, 3);
document.hidden = false; fire("document", "visibilitychange"); await flush();
eq("visible 2 s after the last read: it waits", reads.length, 3);
await advance(2999); eq("still waiting 4.999 s after the last read", reads.length, 3);
await advance(1); eq("read 5 s after the last one", [reads.length, open()], [4, 1]);
await answer(reads[3], status(3));
for (const [label, stop, go] of [
    ["offline", () => { navigator.onLine = false; fire("window", "offline"); }, () => { navigator.onLine = true; fire("window", "online"); }],
    ["restart hold", () => { restart = true; why.update(); }, () => { restart = false; why.update(); }],
    ["lost link", () => { view = {link: "lost", age: 12000}; why.update(); }, () => { view = {link: "live", age: 500}; why.update(); }]]) {
  await advance(5000); const before = reads.length; eq(label + ": a read is running", open(), 1);
  stop(); await flush(); eq(label + ": the read is aborted", [reads[before - 1].aborted, open()], [true, 0]);
  await advance(12000); eq(label + ": no read", reads.length, before);
  go(); await flush(); eq(label + ": resumes with one read", [reads.length, open()], [before + 1, 1]);
  await answer(reads[before], status(3));
}
eq("never two reads at once", maxOpen, 1);
""")

    def test_why_closing_aborts_and_a_late_answer_changes_nothing(self):
        self.run_why(r"""
store.state.live = dgps();
const signal = new AbortController(), why = whyDisclosure({signal: signal.signal}), status = errors => ({log_counts: {error: errors}});
const logLabel = () => button(RtkI18n.t("ui.log")).label;
why.node.toggle(true); await flush(); await answer(reads[0], status(3));
eq("open: the log names the errors", logLabel(), RtkI18n.t("why.log_count", {count: 3}));
await advance(5000); eq("second read", reads.length, 2);
why.node.toggle(false); await flush();
eq("closing aborts the read and forgets the status", [reads[1].aborted, logLabel()], [true, RtkI18n.t("ui.log")]);
await answer(reads[1], status(7)); why.update();
eq("a late answer changes nothing", logLabel(), RtkI18n.t("ui.log"));
await advance(1000); why.node.toggle(true); await flush();
eq("reopened 1 s after the last read: waits", reads.length, 2);
await advance(3999); eq("still no read at 4.999 s", reads.length, 2);
await advance(1); eq("read 5 s after the last one", reads.length, 3);
signal.abort(); await flush();
eq("page end aborts the read", [reads[2].aborted, open()], [true, 0]);
why.update(); await advance(30000); eq("page end: no further read", reads.length, 3);
eq("page end: the render check is gone", liveDialogChecks.size, 0);
""")

    def test_why_ends_with_its_mode_while_the_route_lives(self):
        self.run_why(r"""
store.state.live = dgps();
const route = new AbortController(), mode = new AbortController(), why = whyDisclosure({signal: mode.signal});
why.node.toggle(true); await flush(); await answer(reads[0], {log_counts: {error: 3}}); await advance(5000);
eq("a read is running", open(), 1);
const before = JSON.stringify([why.node.model, buttons.map(node => node.label)]);
mode.abort(); await flush();
eq("the mode end aborts the read while the route lives", [reads[1].aborted, route.signal.aborted], [true, false]);
await answer(reads[1], {log_counts: {error: 9}}); why.update(); for (const check of liveDialogChecks) check();
eq("its late answer changes nothing", JSON.stringify([why.node.model, buttons.map(node => node.label)]), before);
await advance(30000); eq("no further read", reads.length, 2);
""")
        mount = app_function_source("function mountStatus(")
        self.assertIn("whyDisclosure({signal:slots.signal})", mount)
        self.assertNotIn("whyDisclosure({signal})", mount)

    def test_why_jump_targets_check_the_owner(self):
        self.run_why(r"""
store.state.live = dgps();
let signal = new AbortController(), why = whyDisclosure({signal: signal.signal});
button(RtkI18n.t("field.why_connections")).click();
button(RtkI18n.t("ui.log")).click();
eq("live owner: the jumps navigate", navs.splice(0), [HELP_ROUTES.corrections, "device/diagnostics/log"]);
signal.abort();
for (const node of buttons) node.click();
eq("ended owner: no jump", navs, []);
""")

    def test_why_diagnostics_jump_opens_the_rtcm_tab_for_corrections(self):
        self.run_why(r"""
const why = whyDisclosure({signal: new AbortController().signal}), diagnostics = button(RtkI18n.t("ui.cause_action_diagnostics"));
store.state.live = dgps(); diagnostics.click();
store.state.live = Object.assign(dgps(), {network: {net_mode: "STA", access_state: "ONLINE", ntrip_state: "auth_error",
  ntrip_config: "complete", last_ntrip_error_code: "auth_error"}});
eq("the corrections case has a cause", Boolean(correctionsCause(store.state.live)), true);
diagnostics.click();
eq("diagnostics, then its RTCM tab for corrections", navs, [HELP_ROUTES.diagnostics, "device/diagnostics/rtcm"]);
""")

    def test_why_summary_names_the_step_label(self):
        out = self.run_why(r"""
store.state.live = dgps();
const why = whyDisclosure({signal: new AbortController().signal}), l = store.state.live;
why.update();
const cause = why.node.content.find(node => node.classes && node.classes.includes("why-cause"));
out.closed = {title: why.node.model.title, sub: why.node.model.sub, open: why.node.model.open};
out.expected = {title: RtkI18n.t("shell.why"), sub: RtkI18n.t("kit.cause") + ": " + RtkI18n.t("ui.why_step_accuracy"), open: false};
out.headline = gateHeadline(l);
out.cause = cause ? cause.children[0].textContent : null;
store.state.live.current_fix.qual = 4; store.state.live.current_fix.fix_status_text = "RTK_FIXED";
store.state.live.current_quality = {accepted: true, reasons: [], limits: l.current_quality.limits}; why.update();
out.ready = [why.node.model.title, why.node.model.sub, cause.attrs.hidden];
out.readyExpected = [RtkI18n.t("why.summary_ready", {count: 6}), "", true];
const node = why.node; why.setOpen(true, true); await flush();
eq("setOpen opens the same node and focuses its summary", [why.isOpen(), why.node === node, node.model.open, node.focused], [true, true, true, 1]);
""")
        self.assertEqual(out["closed"], out["expected"])
        self.assertTrue(out["headline"])
        self.assertNotIn(out["headline"], out["closed"]["sub"])
        self.assertIn(out["headline"], out["cause"])
        self.assertEqual(out["ready"], out["readyExpected"])

    def test_why_summary_names_the_primary_cause_of_hero_and_button(self):
        # R-227 P2-1: device reason order decides; the satellites row (receiver step) comes first on screen, the fix row
        # (accuracy step) first in the firmware's list. Hero, locked button and summary name the fix; the list stays whole.
        self.run_why(r"""
const why = whyDisclosure({signal: new AbortController().signal});
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const l = dgps(); l.current_fix.sats = 4; l.current_quality.reasons = ["rtk_fixed_required", "too_few_satellites"];
  store.state.live = l; why.update();
  const t = key => RtkI18n.t(key), model = why.node.content[0].model;
  const cause = why.node.content.find(node => node.classes && node.classes.includes("why-cause")).children[0].textContent;
  eq(language + ": hero and button name the fix", [gateHeadline(l), gateRows(l).filter(row => row.state === "fail").map(row => row.id)],
     [gateReasonText("rtk_fixed_required", l), ["fix", "satellites"]]);
  eq(language + ": both steps are red", model.steps.filter(step => step.state === "fail").map(step => step.id), ["receiver", "accuracy"]);
  eq(language + ": the summary names the fix's step", [why.node.model.title, why.node.model.sub],
     [t("shell.why"), t("kit.cause") + ": " + t("ui.why_step_accuracy")]);
  eq(language + ": the active step and the cause card carry the hero's reason", [model.activeId, cause.includes(gateHeadline(l))], ["accuracy", true]);
  eq(language + ": the step list stays complete", model.steps.map(step => step.id), WHY_STEPS);
}
""")
        self.assertIn("gatePrimaryRow(l)", app_function_source("function fieldActionModel("))
        self.assertIn("gatePrimaryRow(", app_function_source("function whyDisclosure("))

    def test_why_claims_ready_only_with_an_accepted_device_verdict(self):
        # R-227 P2-2: without a device verdict the hero waits and the button is locked; the summary claims nothing.
        self.run_why(r"""
const why = whyDisclosure({signal: new AbortController().signal});
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const l = dgps(); l.current_fix.qual = 4; l.current_fix.fix_status_text = "RTK_FIXED"; l.current_quality = null;
  store.state.live = l; why.update();
  const ready = RtkI18n.t("why.summary_ready", {count: 6});
  eq(language + ": no verdict, no red step", Boolean(why.node.content[0].model.activeId), false);
  eq(language + ": no verdict, no ready claim", [why.node.model.title, why.node.model.sub], [RtkI18n.t("shell.why"), ""]);
  store.state.live = {...l, current_quality: {accepted: false, reasons: [], limits: dgps().current_quality.limits}}; why.update();
  eq(language + ": a refused verdict, no ready claim", why.node.model.title === ready, false);
  store.state.live = {...l, current_quality: {accepted: true, reasons: [], limits: dgps().current_quality.limits}}; why.update();
  eq(language + ": an accepted verdict is ready", [why.node.model.title, why.node.model.sub], [ready, ""]);
}
""")


# #128 M3: will waiting help? One case per row of the plan's table plus the honesty rules: a named NTRIP cause is shown as
# itself (never as a backlog), an unnamed device condition promises nothing, the label is the primary row's (hero, button,
# summary), never the hero's full reason.
WAIT_HINT_CASES = r"""
const cases = () => {
  const make = (name, edit) => { const l = dgps(); l.active_project = {id: "p1", name: "Test"}; edit(l); return [name, l]; };
  const fixed = l => { l.current_fix.qual = 4; l.current_fix.fix_status_text = "RTK_FIXED"; };
  return [
    make("backlog 34 s", l => { fixed(l); l.current_fix.correction_age_sec = 34; l.current_quality.reasons = ["corrections_too_old"]; }),
    make("late 6 s", l => { fixed(l); l.current_fix.correction_age_sec = 6; l.current_quality.reasons = ["corrections_too_old"]; }),
    make("float 4 s", l => { l.current_fix.qual = 5; l.current_fix.fix_status_text = "RTK_FLOAT"; l.current_fix.correction_age_sec = 4; }),
    make("ntrip backoff without age", l => { l.current_fix.correction_age_sec = null; Object.assign(l.network, {ntrip_state: "backoff", last_ntrip_error_code: "network_error"}); l.link.corrections = "down"; }),
    make("ntrip backoff with an old age", l => { l.current_fix.correction_age_sec = 34; l.current_quality.reasons = ["rtk_fixed_required", "corrections_too_old"]; Object.assign(l.network, {ntrip_state: "backoff", last_ntrip_error_code: "network_error"}); l.link.corrections = "down"; }),
    make("ntrip switched off", l => { l.current_fix.correction_age_sec = null; Object.assign(l.network, {ntrip_state: "disabled", ntrip_config: "switched_off"}); l.link.corrections = "off"; }),
    make("link off without a named cause", l => { l.current_fix.correction_age_sec = null; delete l.network; l.link.corrections = "off"; }),
    make("primary accuracy before fix", l => { l.current_fix.receiver_accuracy.horizontal_sigma_m = 0.2; l.current_quality.reasons = ["gst_horizontal_error_too_high", "rtk_fixed_required"]; }),
    make("unnamed device condition", l => { fixed(l); l.current_quality.reasons = ["condition_from_newer_firmware"]; }),
    make("gst without output", l => { fixed(l); l.current_quality.reasons = ["gst_required"]; l.gnss_accuracy = {state: "uart_error", attempts: 3}; }),
    make("gst arriving", l => { fixed(l); l.current_quality.reasons = ["gst_required"]; }),
    make("approved", l => { fixed(l); l.current_quality = {accepted: true, reasons: [], limits: l.current_quality.limits}; }),
    make("no verdict", l => { l.current_quality = null; }),
    make("stale fix", l => { l.current_fix.stale = true; l.current_fix.fix_age_ms = 9000; }),
  ];
};
// Fix round 1 (R-272): the expectations are written out here and in tests/fixtures/why_wait_hint_texts.json (TEXTS, EN and
// DE) and never read from the code under test or the dictionary. A code's row and whether it only asks for a new measurement
// (retry: the device judged the collected samples, waiting does not repair them).
const TEXTS = __WAIT_HINT_TEXTS__;
const ORACLE = {
  codes: {rtk_fixed_required: ["fix"], required_fix_not_met: ["fix"], not_all_samples_rtk_fixed: ["fix", "retry"],
    corrections_too_old: ["corrections"], gst_horizontal_error_too_high: ["accuracy"], gst_vertical_error_too_high: ["accuracy"],
    horizontal_spread_too_high: ["accuracy", "retry"], too_few_satellites: ["satellites"], hdop_too_high: ["satellites"],
    gst_required: ["gst"], not_all_samples_have_gst: ["gst", "retry"], no_position: ["position"], altitude_required: ["position"]},
  unknown: "condition_from_newer_firmware",
};
const helpsText = (language, row) => TEXTS[language].helps + TEXTS[language].label[row];
const ageText = (language, age) => TEXTS[language].age.replace("{age}", age), causeText = (language, id) => TEXTS[language].cause[id];
const NONE = ["none", ""];
// A fresh RTK-fixed snapshot with a project, corrections streaming and the given device reasons.
const withReasons = (reasons, edit) => { const l = dgps(); l.current_fix.qual = 4; l.current_fix.fix_status_text = "RTK_FIXED";
  l.active_project = {id: "p1", name: "Test"}; l.current_quality.reasons = reasons; if (edit) edit(l); return l; };
const kindText = hint => [hint.kind, hint.text];
// The cases above, written out (EN, DE).
const expectedCase = (language, name) => { const helps = row => ["helps", helpsText(language, row)];
  return {
    "backlog 34 s": ["rarely", ageText(language, "34")],
    "late 6 s": helps("corrections"),
    "float 4 s": helps("fix"),
    "ntrip backoff without age": ["rarely", causeText(language, "connection_error")],
    "ntrip backoff with an old age": ["rarely", causeText(language, "connection_error")],
    "ntrip switched off": ["rarely", causeText(language, "switched_off")],
    "link off without a named cause": NONE,
    "primary accuracy before fix": helps("accuracy"),
    "unnamed device condition": NONE,
    "gst without output": NONE,
    "gst arriving": helps("gst"),
    "approved": NONE,
    "no verdict": NONE,
    "stale fix": NONE,
  }[name]; };
"""
WAIT_HINT_CASES = WAIT_HINT_CASES.replace("__WAIT_HINT_TEXTS__", (ROOT / "tests/fixtures/why_wait_hint_texts.json").read_text())


class TestWhyWaitHint(unittest.TestCase):
    def run_hint(self, body):
        out = run_app_node(WHY_DISCLOSURE_PREFIXES, WHY_DGPS_LIVE + WAIT_HINT_CASES + body, stubs=WHY_DISCLOSURE_STUBS,
                           asynchronous=True)
        self.assertEqual(out["failures"], [])
        return out

    def test_wait_hint_classifies_backlog_and_helpful_waits(self):
        self.run_hint(r"""
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const [name, l] of cases()) eq(language + ": " + name, kindText(whyWaitHint(l)), expectedCase(language, name));
  eq(language + ": the backlog names its age", whyWaitHint(cases()[0][1]).text.includes("34"), true);
  // R-272 P2-2: the age is all the device says (GGA field 13); no field names a reception backlog, so none is claimed.
  for (const [name, l] of cases()) eq(language + ": " + name + " claims no backlog", /backing up|staut/.test(whyWaitHint(l).text), false);
  const at = age => whyWaitHint(withReasons(["corrections_too_old"], l => { l.current_fix.correction_age_sec = age; }));
  eq(language + ": exactly twice the limit still helps", kindText(at(10)), ["helps", helpsText(language, "corrections")]);
  eq(language + ": above twice the limit only the age", kindText(at(10.6)), ["rarely", ageText(language, "11")]);
  for (const [name, l] of cases()) { const before = JSON.stringify(l); whyWaitHint(l); eq(language + ": pure for " + name, JSON.stringify(l), before); }
  eq(language + ": no snapshot, no claim", whyWaitHint(null), {kind: "none", text: ""});
}
""")

    def test_wait_hint_needs_every_blocker_curable_by_waiting(self):
        # R-272 P2-1/P2-7: every reason alone and all 182 ordered pairs of the 13 known codes and one unknown code. An
        # unknown or retry-only reason anywhere in the list, GST after a failed request anywhere, or a correction link that
        # is down or off without a named cause: no forecast. Otherwise the label is the first reason's row (gatePrimaryRow).
        self.run_hint(r"""
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const all = Object.keys(ORACLE.codes).concat([ORACLE.unknown]);
  const expect = reasons => reasons.some(code => !ORACLE.codes[code] || ORACLE.codes[code][1] === "retry") ? NONE
    : ["helps", helpsText(language, ORACLE.codes[reasons[0]][0])];
  let pairs = 0;
  for (const a of all) {
    eq(language + ": alone " + a, kindText(whyWaitHint(withReasons([a]))), expect([a]));
    for (const b of all) if (a !== b) { pairs++; eq(language + ": pair " + a + " + " + b, kindText(whyWaitHint(withReasons([a, b]))), expect([a, b])); }
  }
  eq(language + ": every ordered pair", pairs, 182);
  const failedGst = l => { l.gnss_accuracy = {state: "uart_error", attempts: 3}; };
  for (const other of Object.keys(ORACLE.codes)) if (other !== "gst_required")
    for (const reasons of [[other, "gst_required"], ["gst_required", other]])
      eq(language + ": GST request failed, " + reasons.join(" + "), kindText(whyWaitHint(withReasons(reasons, failedGst))), NONE);
  eq(language + ": GST request failed, GST alone", kindText(whyWaitHint(withReasons(["gst_required"], failedGst))), NONE);
  for (const [name, edit] of [["down", l => { l.link.corrections = "down"; }], ["off", l => { l.link.corrections = "off"; }],
                              ["absent", l => { delete l.link; }]])
    for (const reasons of [["rtk_fixed_required"], ["too_few_satellites", "rtk_fixed_required"]])
      eq(language + ": correction link " + name + " without a named cause, " + reasons.join(" + "),
         kindText(whyWaitHint(withReasons(reasons, edit))), NONE);
  eq(language + ": a stale but streaming correction link still lets waiting help",
     kindText(whyWaitHint(withReasons(["rtk_fixed_required"], l => { l.link.corrections = "stale"; }))), ["helps", helpsText(language, "fix")]);
  eq(language + ": satellites", kindText(whyWaitHint(withReasons(["too_few_satellites"]))), ["helps", helpsText(language, "satellites")]);
  eq(language + ": HDOP", kindText(whyWaitHint(withReasons(["hdop_too_high", "gst_horizontal_error_too_high"]))), ["helps", helpsText(language, "satellites")]);
}
""")

    def test_wait_hint_names_each_ntrip_cause_by_its_own_short_text(self):
        # R-272 P2-6: each of the nine correctionsCause branches with its own short text (EN, DE), before any age text.
        self.run_hint(r"""
const causes = [
  ["parked", {ntrip_state: "backoff", last_ntrip_error_code: "retries_exhausted"}, "down", "parked"],
  ["switched off", {ntrip_state: "disabled", ntrip_config: "switched_off"}, "off", "switched_off"],
  ["incomplete", {ntrip_state: "disabled", ntrip_config: "incomplete"}, "off", "incomplete"],
  ["inactive", {ntrip_state: "disabled", ntrip_config: "complete"}, "off", "unavailable"],
  ["waiting for Wi-Fi", {ntrip_state: "waiting_wifi"}, "down", "waiting_wifi"],
  ["login refused", {ntrip_state: "auth_error"}, "down", "auth_error"],
  ["mountpoint missing", {ntrip_state: "mount_error"}, "down", "mount_error"],
  ["backoff", {ntrip_state: "backoff", last_ntrip_error_code: "network_error"}, "down", "connection_error"],
  ["reconnecting", {ntrip_state: "connecting", last_ntrip_error_code: "stale_backlog"}, "down", "reconnecting"],
];
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const [name, network, link, id] of causes)
    for (const [gate, reasons, age] of [["failing fix", ["rtk_fixed_required"], 1.2], ["old corrections", ["rtk_fixed_required", "corrections_too_old"], 34]]) {
      const l = withReasons(reasons, l => { Object.assign(l.network, network); l.link.corrections = link; l.current_fix.correction_age_sec = age; });
      eq(language + ": " + name + ", " + gate, kindText(whyWaitHint(l)), ["rarely", causeText(language, id)]);
    }
  eq(language + ": connecting without an error names no cause and forecasts nothing",
     kindText(whyWaitHint(withReasons(["rtk_fixed_required"], l => { l.network.ntrip_state = "connecting"; l.link.corrections = "down"; }))), NONE);
}
""")

    def test_wait_hint_is_silent_while_capture_needs_the_user(self):
        # R-272 P2-4: capacity full, a paused line, the storage reserve, no project (and a running measurement, the action
        # model's own lock): capture needs a user action anyway, so no forecast of any kind, whatever the gate says.
        self.run_hint(r"""
const locks = [
  ["capacity full", l => { l.capacity = {level: "full", writable: true}; }],
  ["line paused", l => { l.active_line = {id: "l1", state: "paused", vertex_count: 2}; }],
  ["storage not writable", l => { l.capacity = {level: "ok", writable: false}; }],
  ["storage reserve reached", l => { l.board = {wifi_rssi: -61, fs_total_bytes: 1000000, fs_free_bytes: 100000}; }],
  ["no project", l => { delete l.active_project; }],
  ["measurement running", l => { l.measurement_progress = {active: true, elapsed_sec: 3}; }],
];
const gates = [
  ["failing fix", ["rtk_fixed_required"], null],
  ["old corrections", ["corrections_too_old"], l => { l.current_fix.correction_age_sec = 34; }],
  ["named NTRIP cause", ["rtk_fixed_required"], l => { Object.assign(l.network, {ntrip_state: "auth_error"}); l.link.corrections = "down"; }],
];
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const free = fieldActionModel(withReasons(["rtk_fixed_required"])).reason;
  for (const [lock, edit] of locks) for (const [gate, reasons, extra] of gates) {
    const l = withReasons(reasons, l => { if (extra) extra(l); edit(l); });
    eq(language + ": " + lock + " is a lock of the action model", lock === "no project" ? measureActionModel(l).buttons[0].id : fieldActionModel(l).reason !== free,
       lock === "no project" ? "choose-project" : true);
    eq(language + ": " + lock + ", " + gate, kindText(whyWaitHint(l)), NONE);
  }
  eq(language + ": a recording line is no lock", kindText(whyWaitHint(withReasons(["rtk_fixed_required"], l => { l.active_line = {id: "l1", state: "recording", vertex_count: 2}; }))),
     ["helps", helpsText(language, "fix")]);
  eq(language + ": free capacity and storage are no lock", kindText(whyWaitHint(withReasons(["rtk_fixed_required"], l => {
     l.capacity = {level: "ok", writable: true}; l.board = {wifi_rssi: -61, fs_total_bytes: 1000000, fs_free_bytes: 900000}; }))), ["helps", helpsText(language, "fix")]);
}
""")

    def test_open_disclosure_follows_the_heros_freshness(self):
        # R-272 P2-5: the hero's decision (fieldFixCurrent: local expiry of the live answer) comes before any forecast; a lost
        # link forecasts nothing either.
        self.run_hint(r"""
const why = whyDisclosure({signal: new AbortController().signal});
const content = why.node.content, hint = content[content.findIndex(node => node.classes && node.classes.includes("why-cause")) + 1];
const shown = () => hint.attrs.hidden ? null : hint.textContent;
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const [gate, reasons, edit] of [["failing fix", ["rtk_fixed_required"], null],
       ["old corrections", ["corrections_too_old"], l => { l.current_fix.correction_age_sec = 34; }],
       ["named NTRIP cause", ["rtk_fixed_required"], l => { Object.assign(l.network, {ntrip_state: "backoff", last_ntrip_error_code: "network_error"}); l.link.corrections = "down"; }]]) {
    const want = {"failing fix": helpsText(language, "fix"), "old corrections": ageText(language, "34"),
                  "named NTRIP cause": causeText(language, "connection_error")}[gate];
    store.state.live = withReasons(reasons, edit); view = {link: "live", age: 500}; why.setOpen(true); await flush();
    eq(language + ": " + gate + ", fresh: the hero is current", fieldFixCurrent(store.state.live), true);
    eq(language + ": " + gate + ", fresh", shown(), want);
    view = {link: "delayed", age: 4500}; why.update();
    eq(language + ": " + gate + ", locally expired: the hero is not current", fieldFixCurrent(store.state.live), false);
    eq(language + ": " + gate + ", locally expired", shown(), null);
    view = {link: "live", age: 500}; why.update();
    eq(language + ": " + gate + ", fresh again", shown(), want);
    view = {link: "lost", age: 12000}; why.update();
    eq(language + ": " + gate + ", link lost", shown(), null);
    view = {link: "live", age: 500}; why.setOpen(false);
  }
}
""")

    def test_inactive_disclosure_writes_no_hint(self):
        # R-272 P2-3: closed, hidden document, after pagehide: zero hint writes (text or hidden flag). The closed row's
        # summary keeps its own update; opening, a visible document and pageshow paint the current snapshot again.
        self.run_hint(r"""
const why = whyDisclosure({signal: new AbortController().signal});
const content = why.node.content, hint = content[content.findIndex(node => node.classes && node.classes.includes("why-cause")) + 1];
let writes = 0, value = "";
Object.defineProperty(hint, "textContent", {get: () => value, set: next => { writes++; value = next; }});
const toggle = hint.toggleAttribute.bind(hint); hint.toggleAttribute = (name, on) => { writes++; toggle(name, on); };
const shown = () => hint.attrs.hidden ? null : value;
const fixLive = () => withReasons(["rtk_fixed_required"]), satLive = () => withReasons(["too_few_satellites"]);
const accepted = () => withReasons([], l => { l.current_quality.accepted = true; });
const sat = language => helpsText(language, "satellites");
const tick = () => { why.update(); for (const check of liveDialogChecks) check(); };
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  store.state.live = fixLive(); why.setOpen(true); await flush();
  eq(language + ": open paints", shown(), helpsText(language, "fix"));
  writes = 0; why.setOpen(false); store.state.live = satLive(); tick(); store.state.live = accepted(); tick();
  eq(language + ": closed: no hint write", writes, 0);
  eq(language + ": closed: the summary still follows the snapshot", why.node.model.sub, "");
  store.state.live = satLive(); why.setOpen(true);
  eq(language + ": reopened: the current snapshot", shown(), sat(language));
  writes = 0; document.hidden = true; fire("document", "visibilitychange"); store.state.live = fixLive(); tick();
  eq(language + ": hidden document: no hint write", writes, 0);
  document.hidden = false; fire("document", "visibilitychange");
  eq(language + ": visible again: the current snapshot", shown(), helpsText(language, "fix"));
  writes = 0; fire("window", "pagehide"); store.state.live = satLive(); tick(); store.state.live = accepted(); tick();
  eq(language + ": after pagehide: no hint write", writes, 0);
  store.state.live = satLive(); fire("window", "pageshow"); tick();
  eq(language + ": pageshow: the current snapshot", shown(), sat(language));
  why.setOpen(false);
}
""")

    def test_wait_hint_never_repeats_the_hero_reason(self):
        self.run_hint(r"""
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const [name, l] of cases()) {
    const headline = gateHeadline(l), text = whyWaitHint(l).text;
    eq(language + ": " + name + " never repeats the hero's reason", Boolean(headline && text.includes(headline)), false);
    eq(language + ": " + name + " no raw placeholder", /\{|undefined|NaN/.test(text), false);
  }
}
""")

    def test_fix_gate_stays_byte_identical(self):
        expected = json.loads((ROOT / "tests/fixtures/m3_why_protected.json").read_text())
        gate = {key: digest for key, digest in expected["pins"].items()
                if key.split("|")[1] in ("function fixIsUsable(", "function fixIsStale(", "function measurementApproved(",
                                         "function startLineVerdict(")}
        self.assertEqual(len(gate), 4, sorted(gate))
        self.assertEqual(pin_mismatches({"pins": gate}), [])
        self.assertIn("\nfunction whyWaitHint(", (ROOT / "src/52-why.js").read_text())
        self.assertNotIn("whyWaitHint", (ROOT / "src/25-fix-gate.js").read_text())
        block = app_function_source("function whyWaitHint(")
        for write in ("store.set", "store.state.", "api.", "fetch", "=>{", "setTimeout"):
            self.assertNotIn(write, block)

    def test_open_disclosure_shows_the_wait_hint_under_the_cause(self):
        self.run_hint(r"""
const why = whyDisclosure({signal: new AbortController().signal});
const content = why.node.content, cause = content.findIndex(node => node.classes && node.classes.includes("why-cause"));
const hint = content[cause + 1];
eq("a paragraph right under the cause card", [cause >= 0, hint && hint.tag], [true, "p"]);
const shown = () => hint.attrs.hidden ? null : hint.textContent;
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const [name, l] of cases()) {
    store.state.live = l; view = {link: "live", age: 500}; why.setOpen(true); await flush();
    const [kind, text] = expectedCase(language, name), headline = gateHeadline(l);
    eq(language + ": " + name + " shows the hint", shown(), kind === "none" ? null : text);
    if (headline && kind !== "none") eq(language + ": " + name + " the cause card keeps the hero's reason", content[cause].children[0].textContent.includes(headline), true);
  }
  store.state.live = cases()[2][1]; why.update();
  eq(language + ": float shows waiting helps", shown(), helpsText(language, "fix"));
  view = {link: "lost", age: 12000}; why.update();
  eq(language + ": a lost link forecasts nothing", shown(), null);
  view = {link: "live", age: 500}; why.update();
  eq(language + ": a fresh link shows it again", shown(), helpsText(language, "fix"));
  why.setOpen(false);
}
""")
