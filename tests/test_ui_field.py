# SPDX-License-Identifier: AGPL-3.0-only
"""#112 L1a: the field frame – three places, the mode switch between measuring and stakeout, the header and the columns.

Texts are read through the dictionary (i18n.js), never as English fallbacks of the bundle (Z1d strips them)."""
import hashlib
import json
import os
import re
import subprocess
import unittest

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import push
from navigation_fixtures import NODE, NODE_PRELUDE, APP_JS, app_declarations, run_app_node
from ui_fixtures import GATE_DECLARATION_PREFIXES, I18N_JS, app_function_source

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def dictionary_texts(key):
    """English and German text of a lane key in i18n.js (the lane files write "key":"text" without a space)."""
    return [json.loads('"%s"' % text) for text in re.findall(r'"%s":\s*"((?:[^"\\]|\\.)*)"' % re.escape(key), I18N_JS)]


def app_line(prefix):
    lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError("%s must be one declaration" % prefix)
    return lines[0]


class TestFieldFrame(unittest.TestCase):
    def test_field_mount_owns_the_measure_page(self):
        mounts = app_line("const VIEW_MOUNTS=")
        self.assertIn("measure:(route,signal)=>mountField(route,signal)", mounts)
        self.assertNotIn("async function mountMeasure(", APP_JS)
        self.assertNotIn("mountMeasure(", APP_JS)
        # #112 B2: "Why not?" is a focus of the measure page (a disclosure), no bridged view of its own.
        self.assertNotIn("mountWhyRoute", APP_JS)
        self.assertNotIn("why:", mounts)
        self.assertEqual(push.I18N_PREFIXES["48-field.js"], ("field.",))
        # test_build.SOURCES, read as text (test modules never import other suites).
        listed = re.search(r"^SOURCES = \[(.*?)\]", read("tests/test_build.py"), re.M | re.S).group(1)
        sources = re.findall(r'"([^"]+)"', listed)
        self.assertEqual(sources.index("48-field.js"), sources.index("45-capacity.js") + 1)
        self.assertEqual(sources.index("50-status.js"), sources.index("48-field.js") + 1)

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_three_area_navigation_has_no_stakeout_entry(self):
        from ui_fixtures import APP_CSS
        self.assertNotIn("NAV_BRIDGES", APP_JS)
        self.assertNotIn(".nav-icon-target", APP_CSS)
        out = run_app_node(("const tr=", "const AREAS=", "function navigation("), r"""
const h = (tag, attrs, ...children) => ({tag, attrs, children});
const links = navigation();
eq("three entries", links.map(link => [link.attrs.href, link.attrs["data-route"], link.attrs["data-bridge"]]),
   [["/#measure", "measure", undefined], ["/#projects", "projects", undefined], ["/#device", "device", undefined]]);
""")
        self.assertEqual(out["failures"], [])

    def test_measure_has_no_project_or_setup_rows(self):
        status = read("src/50-status.js")
        for gone in ("status-project", "status-setup", "openProject", "switchProject"):
            self.assertFalse(gone in status, gone)
        header = app_function_source("function fieldHeader(")
        self.assertIn("shell.setHeader({kind:\"root\",title", header)
        self.assertIn('href:"/#measure/setup"', header)
        self.assertIn('tr("ui.switch_project"', header)

    def test_screen_coordinates_use_decimal_text_and_export_keeps_the_dot(self):
        core = app_function_source("function renderStatusCore(")
        self.assertIn("${decimalText(coordText(fix.lat_e8,fix.lat))} / ${decimalText(coordText(fix.lon_e8,fix.lon))}", core)
        self.assertNotRegex(core, r"\$\{coordText\(")
        mount = app_function_source("function mountStatus(")
        self.assertIn("content:[gate,checks,position]", mount)
        self.assertIn("position.dataset.fieldPosition", mount)

    def test_field_mount_never_mixes_setup_and_field_pages(self):
        # R-108: the dirty guard judges the departure route when the in-place switch calls it, so one mount must never serve a
        # setup page and a non-setup page. The field mount serves measure (stakeout is a mode of it, #113
        # B1); field setup keeps its own mount, so shell.replaceMount refuses that crossing. Since #115 U1 the rules are a
        # section (focus) of the field setup page and no longer have a route or mount of their own.
        mounts = app_line("const VIEW_MOUNTS=")
        self.assertIn('"field-setup":(route,signal)=>mountFieldSetup(route,signal)', mounts)
        self.assertEqual(mounts.count("mountField("), 1)
        assigned = app_line("Object.assign(VIEW_MOUNTS,")
        self.assertNotIn("measurement-rules", assigned)
        self.assertNotIn("mountRulesRoute", read("src/90-live-router.js"))
        self.assertNotIn("mountField", assigned)
        self.assertNotIn("stakeout", assigned)

    def test_field_layout_columns_switch_at_900_and_1180(self):
        css = read("styles/48-field.css")
        media = re.findall(r"@media\(([^)]*)\)", css)
        self.assertEqual(media, ["min-width:900px", "min-width:1180px"])
        wide = css[css.index("@media(min-width:1180px)"):]
        self.assertIn("grid-template-columns:340px minmax(0,1fr) 280px", wide)
        two = css[css.index("@media(min-width:900px)"):css.index("@media(min-width:1180px)")]
        self.assertIn("grid-template-columns:minmax(300px,340px) minmax(0,1fr)", two)
        self.assertRegex(css, r"\.field-side\{[^}]*font-size:13px")

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_field_slots_follow_the_artboard_order(self):
        out = _run(read(FIELD_SOURCE_PATH), r"""
registerFieldMode(provider("measure", "ui"));
const route = new AbortController();
await mountField({page: "measure", path: "measure", params: {}}, route.signal);
const root = main.children[0], ctx = mounted[0].ctx;
eq("one section in main", [main.children.length, root.tag, root.attrs.class, root.dataset.fieldMode], [1, "section", "field-layout", "measure"]);
eq("artboard order", root.children.map(child => child.attrs["data-field-slot"] || child.attrs.class), ["field-modebar", "lead", "map", "context"]);
eq("context is an aside", root.children[3].tag, "aside");
eq("the provider gets the three places and the route signal",
   [ctx.lead === root.children[1], ctx.map === root.children[2], ctx.context === root.children[3], ctx.routeSignal === route.signal], [true, true, true, true]);
eq("fieldSlots names every place and the route signal",
   [fieldSlots.root === root, fieldSlots.modebar === root.children[0], fieldSlots.signal === route.signal], [true, true, true]);
route.abort();
eq("fieldSlots is null after the abort", fieldSlots, null);
""", ())
        self.assertEqual(out["failures"], [])

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_field_constants_read_no_later_bindings_at_load(self):
        # 48-field.js loads before 50/52/53: its top-level const/let must not read their bindings (TDZ).
        source = read("src/48-field.js")
        script = '"use strict";\nnew Function(' + json.dumps(source) + ')();\nconsole.log("loaded");\n'
        run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "loaded")



# Receiver details and the measure activation after a mode end (#112 A2, P5a): 50-status.js as shipped.
DETAIL_STUBS = r"""
let statusRefs = null, statusDetailsUpdatedAt = 0, written = [], answer = null;
const h = (tag, attrs, ...children) => ({tag, attrs, children, querySelector: () => null});
const replace = (target, ...children) => { if (!target) throw new TypeError("no target"); written.push({target, children}); };
const dataRow = (label, value) => ({label, value, querySelector: () => null});
const fmt = value => String(value), duration = value => String(value), notice = (text, kind) => ({text, kind});
const api = {json: () => answer.promise};
const held = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return {promise, resolve, reject}; };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
"""


@unittest.skipIf(NODE is None, "node is unavailable")
class TestMeasureModeExit(unittest.TestCase):
    def run_case(self, body, prefixes, stubs):
        out = run_app_node(prefixes, body, stubs=stubs, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_receiver_details_answer_resolving_before_the_abort_writes_nothing(self):
        self.run_case(r"""
for (const branch of ["success", "error"]) {
  const mode = new AbortController(), refs = {diagnostics: {name: "A"}};
  statusRefs = refs; written = []; answer = held();
  const pending = refreshStatusDetails(mode.signal);
  if (branch === "success") answer.resolve({fix: {}, stats: {}}); else answer.reject(new Error("Synthetic failure"));
  mode.abort(); statusRefs = null;
  let thrown = null; try { await pending; } catch (error) { thrown = String(error); }
  eq(branch + ": no write, no exception", [written.length, thrown], [0, null]);
}
""", ("async function refreshStatusDetails(",), DETAIL_STUBS)

    def test_receiver_details_survive_leaving_and_reentering_measure(self):
        self.run_case(r"""
const refsA = {diagnostics: {name: "A"}}, refsB = {diagnostics: {name: "B"}};
statusRefs = refsA; const first = held(); answer = first;
const a = refreshStatusDetails(new AbortController().signal);
statusRefs = null; statusRefs = refsB; const second = held(); answer = second;
const b = refreshStatusDetails(new AbortController().signal);
first.resolve({fix: {}, stats: {}}); await a;
eq("the answer of A never writes into B", written.length, 0);
second.resolve({fix: {}, stats: {}}); await b;
eq("B writes into B", written.map(item => item.target.name), ["B"]);
""", ("async function refreshStatusDetails(",), DETAIL_STUBS)

    def test_mode_exit_invalidates_the_measure_activation(self):
        self.run_case(r"""
const route = new AbortController(), mode = new AbortController();
activeController = route;
action = held();
const refs = {signal: route.signal, actionButtons: new Map([["object-point", {disposed: 0, dispose() { this.disposed += 1; }}]]), accuracyTimer: 0};
statusRefs = refs;
measureModeExitOn(refs, mode.signal);
const pending = measureActivate("object-point", {currentTarget: {}});
await settle();
store.set({});
eq("before the mode end the activation stays valid", refs.activation && refs.activation.invalid, false);
const activation = refs.activation;
mode.abort();
eq("the mode end clears the measure owner", [statusRefs, refs.actionButtons.get("object-point").disposed], [null, 1]);
store.set({});
eq("the activation is invalid afterwards", activation.invalid, true);
action.resolve(); await pending;
""", ("async function measureActivate(", "function measureModeExitOn("), DETAIL_STUBS + r"""
const store = {state: {live: {active_project: {id: "p1"}, system: {boot_id: "b1"}}}, listeners: new Set(),
  set(patch) { Object.assign(this.state, patch); for (const fn of [...this.listeners]) fn(this.state); },
  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }};
let leavingDocument = false;
const currentRoute = () => ({path: "measure"});
const feedbackItems = [], pendingSheetSteps = new Set();
const restartHoldActive = () => false;
const document = {hidden: false, addEventListener() {}, removeEventListener() {}};
const navigator = {onLine: true};
const addEventListener = () => {}, removeEventListener = () => {};
let action = null, activeController = null;
const MEASURE_ACTIONS = {"object-point": () => action.promise};
""")



FIELD_SOURCE_PATH = "src/48-field.js"

# A Node harness around the shipped frame (src/48-field.js, unchanged by the build) with fakes for the shell, the kit
# and the live state. pick(next) drives the kit switch like ui.segmented: beforeChange, then the value, then onChange.
MODE_STUBS = r"""
const held = () => { let release; const promise = new Promise(resolve => { release = resolve; }); return {promise, release}; };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
// Timers with a delay wait for elapse() (the pause bound); a zero delay is real (settle).
const timers = new Map();
let timerId = 0;
const setTimeout = (fn, ms, ...args) => { if (!ms) return globalThis.setTimeout(fn, 0, ...args); timers.set(++timerId, () => fn(...args)); return timerId; };
const clearTimeout = id => { timers.delete(id); };
const elapse = () => { for (const [id, fn] of [...timers]) { timers.delete(id); fn(); } };
let clock = 1000;
const performance = {now: () => clock};
let navigations = [], mountCalls = [], bars = [], polls = 0, guardCalls = 0, guard = async () => true;
let confirms = [], confirmAnswer = null, pausePosts = 0, pauseImpl = null, mountImpl = null, errors = [];
let captureRun = null, measurementRequestActive = false, requestSerial = 0, pollBusy = false, lost = false, dialogOpen = false, liveAt = 0, liveFixSeen = null;
function node(tag, attrs, ...children) {
  const n = {tag, attrs: attrs || {}, children: children.flat(), dataset: {}, listeners: {},
    append(...more) { this.children.push(...more.flat()); },
    setAttribute(key, value) { this.attrs[key] = value; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }};
  if (n.attrs["data-field-mode"]) n.dataset.fieldMode = n.attrs["data-field-mode"];
  return n;
}
const h = node, main = {};
const replace = (target, ...children) => { target.children = children.flat(); };
const overlay = {querySelector: selector => dialogOpen && selector === "dialog[open]" ? {} : null};
const transportLost = () => lost;
const store = {state: {live: {active_line: null}}, set(patch) { Object.assign(this.state, patch); }};
const tr = (key, fallback, values) => RtkI18n.t(key, values) === key ? fallback : RtkI18n.t(key, values);
const localText = value => value;
const measureText = (key, values) => RtkI18n.t("measure." + key, values);
const showError = error => errors.push(String(error && error.message || error));
const liveBindings = new Set();
const bindLive = (signal, fn) => { if (signal.aborted) return; liveBindings.add(fn); signal.addEventListener("abort", () => liveBindings.delete(fn), {once: true}); };
const pushLive = live => { store.state.live = live; for (const fn of [...liveBindings]) fn(live); };
let pollImpl = null;
const pollLive = async force => { polls += 1; if (pollImpl) return pollImpl(force); };
async function fieldSetupBeforeRoute() { guardCalls += 1; return guard(); }
// The W0 write boundary: the CSRF token wait (tokenGate), then the owner signal is read once right before emission; a refused
// write rejects with AbortError and notEmitted:true. emitted lists what reached the device; writeCalls every attempt.
let tokenGate = null;
const emitted = [], writeCalls = [];
let reactivationRun = null;
async function boundary(action, values, signal) {
  writeCalls.push({action, values, signal});
  if (tokenGate) await tokenGate.promise;
  if (signal && signal.aborted) throw Object.assign(new Error("Request cancelled"), {name: "AbortError", notEmitted: true});
  emitted.push(action + (values && values.project_id ? ":" + values.project_id : ""));
}
// The device answer of a pause: the paused line with the next revision (pause is a journal event). The frame must adopt
// nothing from it (R-164); only pushLive (device data) changes the store.
async function devicePause() {
  pausePosts += 1;
  if (pauseImpl) return pauseImpl("pause");
  const live = store.state.live, line = live.active_line;
  return {tracking_live: {revision: (live.revision || 0) + 1, active_line: Object.assign({}, line, {state: "paused"})}};
}
const routeHash = (view, params) => "projects/" + params.id;
let feedbackItems = [];
const docListeners = {};
const document = {hidden: false, addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); }};
const winListeners = {};
const addEventListener = (type, fn) => { (winListeners[type] = winListeners[type] || []).push(fn); };
const fire = (map, type) => { for (const fn of map[type] || []) fn(); };
let segment = null;
const ui = {
  segmented(options) { segment = {model: Object.assign({}, options), update(patch) { Object.assign(this.model, patch); }}; return segment; },
  button(kind, options) { return node("button", Object.assign({kind}, options)); },
  confirm(options) { confirms.push(options); return {result: confirmAnswer ? confirmAnswer.promise : Promise.resolve(true)}; },
  listRow(options) { return {model: options, kind: "row"}; },
  sheet(options) { sheets.push(options); const sheet = {options, closed: false, close() { this.closed = true; }}; openSheets.push(sheet); return sheet; }};
const sheets = [], openSheets = [];
const rowOf = (sheet, title) => sheet.options.content.find(row => row.model.title === title);
// The kit switch: only an exact true from beforeChange switches; the value is set before onChange.
async function pick(next) {
  const before = await segment.model.beforeChange(next);
  if (before !== true) return "refused";
  segment.update({value: next});
  return segment.model.onChange(next);
}
const routeWrites = [];
const shell = {
  navigate(path) { navigations.push(path); },
  replaceMount(path, signal, {beforeWrite} = {}) {
    if (mountImpl) return mountImpl(path, signal, beforeWrite);
    if (beforeWrite && beforeWrite() !== true) return Promise.resolve(null);
    routeWrites.push(path);
    return Promise.resolve({path, page: path === "measure" ? "measure" : "measure-stakeout", params: {}});
  },
  setActionBar(nodes, layout, signal) { bars.push({nodes, layout, signal}); return {}; },
  setHeader(options) { headers.push(options); return true; }, onFocus() { return true; }};
const headers = [];
const mounted = [];
const provider = (id, liveDemand) => ({id, liveDemand, mount(ctx) { mounted.push({id, ctx}); }});
const api = {json: async path => path === "/api/tracking" ? tracking : {sets: []},
  post: async (path, payload, options) => { await boundary(payload.action, payload, options && options.signal); return devicePause(); }};
let tracking = {active_project_id: "p1", projects: [{id: "p1", name: "Synthetic p1"}, {id: "p2", name: "Synthetic p2"}, {id: "p3", name: "Synthetic p3"}]};
const PROJECT_READ_TIMEOUT = 20000;
const capacityNumber = value => String(value);
"""


def _run(frame, body, prefixes):
    report = "out.failures = failures;\nconsole.log(JSON.stringify(out));\n"
    script = (NODE_PRELUDE + MODE_STUBS + "\n" + frame + "\n" + app_declarations(prefixes) + "\nconst out = {};\n" +
              "(async () => {\n" + body + "\n})().then(() => {\n" + report +
              "}, error => { console.error(error && error.stack || String(error)); process.exit(1); });\n")
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


MOUNT_FIELD = r"""
registerFieldMode(provider("measure", "ui"));
const route = new AbortController();
await mountField({page: "measure", path: "measure", params: {}}, route.signal);
const line = (id, state) => ({id, name: "Synthetic line", state});
"""


@unittest.skipIf(NODE is None, "node is unavailable")
class TestFieldModeSwitch(unittest.TestCase):
    def run_case(self, body, prefixes=()):
        out = _run(read(FIELD_SOURCE_PATH), body, prefixes)
        self.assertEqual(out["failures"], [])
        return out

    def test_mode_switch_aborts_the_previous_mode_owner(self):
        self.run_case(MOUNT_FIELD + r"""
eq("measure mounted first", mounted.map(item => item.id), ["measure"]);
const first = mounted[0].ctx;
eq("first child hangs on the route", [first.signal === route.signal, first.routeSignal === route.signal, first.signal.aborted], [false, true, false]);
eq("without a stakeout provider: exactly one navigate, no mount", [await pick("stakeout"), navigations, mounted.length, routeWrites], [false, ["measure/stakeout"], 1, []]);
eq("the switch shows the actual mode again", segment.model.value, "measure");
registerFieldMode(provider("stakeout", "stakeout"));
const serial = requestSerial, before = polls;
eq("switch to stakeout", await pick("stakeout"), true);
eq("one in-place write with the route signal", routeWrites, ["measure/stakeout"]);
eq("measure child ended, stakeout child alive on the route", [first.signal.aborted, mounted[1].id, mounted[1].ctx.signal.aborted, mounted[1].ctx.routeSignal === route.signal], [true, "stakeout", false, true]);
eq("data-field-mode and requestSerial follow", [fieldMode(), requestSerial > serial], ["stakeout", true]);
eq("no forced poll towards the stakeout demand", polls, before);
const serial2 = requestSerial;
eq("and back", await pick("measure"), true);
eq("stakeout child ended", [mounted[1].ctx.signal.aborted, mounted[2].id, fieldMode()], [true, "measure", "measure"]);
eq("requestSerial rises again and the ui demand polls once", [requestSerial > serial2, polls, typeof fieldSwitchedAt], [true, before + 1, "number"]);
mountImpl = async () => null;
eq("replaceMount refuses: no mount, no navigation", [await pick("stakeout"), mounted.length, navigations.length, fieldMode(), segment.model.value], [false, 3, 1, "measure", "measure"]);
route.abort();
eq("route abort ends the child and the frame", [mounted[2].ctx.signal.aborted, fieldSlots], [true, null]);
""")

    def test_mode_wrapper_passes_the_route_signal_to_the_shell(self):
        self.run_case(MOUNT_FIELD + r"""
const ctx = mounted[0].ctx, nodes = [{}];
bars.length = 0;
eq("actions answers the bar", ctx.actions(nodes, "single") !== null, true);
eq("with the route signal", [bars.length, bars[0].signal === route.signal, bars[0].nodes === nodes, bars[0].layout], [1, true, true, "single"]);
registerFieldMode(provider("stakeout", "stakeout"));
await pick("stakeout");
const count = bars.length;
eq("an ended mode never writes the bar", [ctx.actions(nodes, "single"), bars.length], [null, count]);
""")

    def test_mode_switch_rechecks_ownership_after_every_await(self):
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
// 1: the route ends during the dirty guard.
let gate = held(); guard = () => gate.promise;
let pending = pick("stakeout"); await settle(); route.abort(); gate.release(true);
eq("guard: refused", await pending, "refused");
eq("guard: nothing written", [routeWrites.length, navigations.length, pausePosts, mounted.length], [0, 0, 0, 1]);
""")
        for stage in ("confirm", "pause"):
            self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_line: line("l1", "recording")};
const stage = "%s", gate = held();
if (stage === "confirm") confirmAnswer = gate; else pauseImpl = () => gate.promise.then(() => { store.state.live = {active_line: line("l1", "paused")}; });
const pending = pick("stakeout"); await settle(); await settle();
route.abort(); gate.release(true);
eq(stage + ": refused", await pending, "refused");
eq(stage + ": no write, no navigation, no mount", [routeWrites.length, navigations.length, mounted.length], [0, 0, 1]);
eq(stage + ": pause posted only when the abort came during the post", pausePosts, stage === "pause" ? 1 : 0);
""" % stage)

    def test_late_approval_after_capture_start_does_nothing(self):
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_line: line("l1", "recording")};
let gate = held(); confirmAnswer = gate;
let pending = pick("stakeout"); await settle(); await settle();
captureRun = {kind: "add_asset"}; gate.release(true);
eq("capture started during the question", await pending, "refused");
eq("no pause, no write", [pausePosts, routeWrites.length, mounted.length, fieldMode()], [0, 0, 1, "measure"]);
captureRun = null;
gate = held(); confirmAnswer = gate;
pending = pick("stakeout"); await settle(); await settle();
store.state.live = {active_line: line("l2", "recording")}; gate.release(true);
eq("another line during the question", await pending, "refused");
eq("still no pause, no write", [pausePosts, routeWrites.length], [0, 0]);
eq("the question names the pause", [confirms.length, confirms[0].description], [2, RtkI18n.t("field.pause_for_stakeout")]);
""")

    def test_mode_switch_is_atomic_across_the_shell_await(self):
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
let gate, change;
mountImpl = async (path, signal, beforeWrite) => { await gate.promise; change(); if (beforeWrite() !== true) return null; routeWrites.push(path); return {path, page: "measure-stakeout", params: {}}; };
for (const [name, act] of [["capture", () => { captureRun = {kind: "add_asset"}; }],
                           ["line starts", () => { store.state.live = {active_line: line("l9", "recording")}; }],
                           ["measurement", () => { store.state.live = {active_line: null, measurement_progress: {active: true}}; }]]) {
  gate = held(); change = act;
  const pending = pick("stakeout"); await settle(); gate.release();
  eq(name + ": refused", await pending, false);
  eq(name + ": no route write, no mount, switch back", [routeWrites.length, mounted.length, fieldMode(), segment.model.value], [0, 1, "measure", "measure"]);
  captureRun = null; store.state.live = {active_line: null};
}
store.state.live = {active_line: line("l1", "paused")};
gate = held(); change = () => { store.state.live = {active_line: line("l2", "paused")}; };
let pending = pick("stakeout"); await settle(); gate.release();
eq("line identity changed during the shell await", [await pending, routeWrites.length, mounted.length], [false, 0, 1]);
mountImpl = async () => null;
store.state.live = {active_line: null};
eq("replaceMount null", [await pick("stakeout"), mounted.length, fieldMode(), segment.model.value, navigations.length], [false, 1, "measure", "measure", 0]);
""")

    def test_mode_switch_rechecks_the_line_after_the_pause_post(self):
        # Device data arriving during the post decides; "still recording" waits for the bound, then stays with a message.
        for name, after in (("finished", "null"), ("other id", 'line("l2", "paused")'), ("still recording", 'line("l1", "recording")')):
            self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_line: line("l1", "recording")};
pauseImpl = async () => { pushLive({active_line: %s}); };
const pending = pick("stakeout"); await settle(); await settle(); elapse();
eq("%s: refused", await pending, "refused");
eq("%s: one pause post, no write", [pausePosts, routeWrites.length, mounted.length], [1, 0, 1]);
eq("%s: a message only while the own line still records", errors, "%s" === "still recording" ? [RtkI18n.t("field.pause_wait")] : []);
""" % (after, name, name, name, name))
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_line: line("l1", "recording")};
const pending = pick("stakeout"); await settle(); await settle();
eq("answered, no device data yet: waiting, nothing written, a status read", [routeWrites, polls > 0, store.state.live.active_line.state], [[], true, "recording"]);
pushLive({active_line: line("l1", "paused")});
eq("paused line: switched", await pending, true);
eq("one pause post, one write", [pausePosts, routeWrites, fieldMode()], [1, ["measure/stakeout"], "stakeout"]);
eq("a paused line goes back without a question or post", [await pick("measure"), pausePosts, confirms.length], [true, 1, 1]);
""")

    def test_lost_ui_link_never_locks_the_way_back_from_stakeout(self):
        # In stakeout the ui live demand is off (interval 0, stream stopped), so the measure link ages into "lost" after
        # 10 s; that age must not lock the return to measure. Leaving measure keeps the lock.
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
lost = true;
eq("measure with a lost link: stakeout locked", [fieldModeLocked(store.state.live) !== null, await pick("stakeout"), fieldMode()], [true, "refused", "measure"]);
lost = false; await pick("stakeout"); lost = true;
eq("stakeout with an aged measure link: the way back is free", [fieldModeLocked(store.state.live), await pick("measure"), fieldMode()], [null, true, "measure"]);
""")

    def test_mode_switch_consults_the_dirty_guard_first(self):
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_line: line("l1", "recording")};
guard = async () => false;
eq("dirty guard refuses", await pick("stakeout"), "refused");
eq("no question, no post, no write, no navigation", [guardCalls, confirms.length, pausePosts, routeWrites.length, navigations.length, mounted.length], [1, 0, 0, 0, 0, 1]);
""")

    def test_measure_actions_wait_for_a_fresh_snapshot_after_return(self):
        self.run_case(MOUNT_FIELD + r"""
registerFieldMode(provider("stakeout", "stakeout"));
eq("first mount does not wait", fieldAwaitingFreshLive(), false);
await pick("stakeout"); clock = 2000; await pick("measure");
eq("after the return the frame waits", fieldAwaitingFreshLive(), true);
liveAt = 1500;
eq("an answer older than the switch does not count", fieldAwaitingFreshLive(), true);
clock = 2500; noteLiveAnswer({current_fix: {fix_seq: 2}}, 2400);
eq("a fresh fix ends the wait", fieldAwaitingFreshLive(), false);
""", prefixes=("function noteLiveAnswer(",))
        bar = app_function_source("function renderActionBar(")
        self.assertIn("fieldAwaitingFreshLive()", bar)
        self.assertRegex(bar, r'tr\("field\.mode_refreshing"')
        self.assertEqual(dictionary_texts("field.mode_refreshing"), ["Updating …", "Aktualisiere …"])


@unittest.skipIf(NODE is None, "node is unavailable")
class TestStakeoutAvailability(unittest.TestCase):
    def run_case(self, body):
        out = _run(read(FIELD_SOURCE_PATH), body, ())
        self.assertEqual(out["failures"], [])

    def test_open_target_count_sums_open_targets_of_valid_sets(self):
        self.run_case(r"""
const set = (state, targets, confirmed, skipped) => ({state, targets, progress: {confirmed, verified: confirmed, manual: 0, skipped}});
eq("two valid sets and a damaged one", fieldOpenTargetCount({sets: [set("ok", 10, 3, 1), set("ok", 5, 0, 0), set("damaged", 7, 0, 0)]}), 11);
eq("empty", fieldOpenTargetCount({sets: []}), 0);
eq("null", fieldOpenTargetCount(null), null);
eq("no sets list", fieldOpenTargetCount({}), null);
eq("never below zero per set", fieldOpenTargetCount({sets: [set("ok", 2, 3, 0), set("ok", 4, 0, 1)]}), 3);
eq("a set without progress counts every target", fieldOpenTargetCount({sets: [{state: "ok", targets: 6}]}), 6);
eq("a broken count is unknown", fieldOpenTargetCount({sets: [{state: "ok", targets: "x"}]}), null);
""")

    def test_stakeout_reasons_follow_the_fixed_order(self):
        self.run_case(r"""
eq("no project", fieldStakeoutAvailable(null), {ok: false, reason: RtkI18n.t("field.mode_no_project"), count: null});
eq("still counting", fieldStakeoutAvailable({id: "p1", name: "Synthetic project", openTargets: null}).reason, "Checking …");
eq("no targets", fieldStakeoutAvailable({id: "p1", name: "Synthetic project", openTargets: 0}).reason, RtkI18n.t("field.mode_no_targets"));
captureRun = {kind: "add_asset"};
eq("open targets but a capture runs", fieldStakeoutAvailable({id: "p1", openTargets: 4}),
   {ok: false, reason: RtkI18n.t("measure.locked", {reason: "Measurement running"}), count: RtkI18n.t("field.mode_open", {n: "4"})});
eq("no project wins over the lock", fieldStakeoutAvailable(null).reason, RtkI18n.t("field.mode_no_project"));
captureRun = null;
eq("open targets", fieldStakeoutAvailable({id: "p1", openTargets: 11}), {ok: true, reason: null, count: RtkI18n.t("field.mode_open", {n: "11"})});
""")

    def test_project_context_reads_the_overview_once_per_project_and_mode_entry(self):
        self.run_case(r"""
const reads = [];
api.json = async (path, options) => { reads.push(path); return {sets: [{state: "ok", targets: 3, progress: {confirmed: 1, skipped: 0}}]}; };
registerFieldMode(provider("measure", "ui"));
const route = new AbortController();
store.state.live = {revision: 4, active_project: {id: "p1", name: "Synthetic project"}, active_line: null};
await mountField({page: "measure", path: "measure", params: {}}, route.signal);
await settle();
eq("one overview read after the first paint", reads, ["/api/stakeout?project_id=p1"]);
eq("the switch shows the count", segment.model.options[1], {value: "stakeout", label: RtkI18n.t("field.mode_stakeout"), disabled: false, reason: null, count: RtkI18n.t("field.mode_open", {n: "2"})});
pushLive({revision: 5, active_project: {id: "p1", name: "Synthetic project"}, active_line: null}); await settle();
eq("same project, a new revision (a recorded vertex): no second read", reads.length, 1);
pushLive({revision: 6, active_project: {id: "p2", name: "Synthetic project B"}, active_line: null}); await settle();
registerFieldMode(provider("stakeout", "stakeout"));
await pick("stakeout"); await pick("measure"); pushLive({revision: 7, active_project: {id: "p2", name: "Synthetic project B"}, active_line: null}); await settle();
eq("a new project and a new mode entry read again", reads, ["/api/stakeout?project_id=p1", "/api/stakeout?project_id=p2", "/api/stakeout?project_id=p2"]);
eq("never a set, progress or map read", reads.some(path => /set_id|progress|tracking\/map/.test(path)), false);
pushLive({revision: 6, active_project: null, active_line: null}); await settle();
eq("without a project the reason says so", [segment.model.options[1].disabled, segment.model.options[1].reason], [true, RtkI18n.t("field.mode_no_project")]);
""")


    def test_header_names_the_project_and_keeps_one_action(self):
        self.run_case(r"""
registerFieldMode(provider("measure", "ui"));
const route = new AbortController();
store.state.live = {revision: 1, active_project: null, active_line: null};
await mountField({page: "measure", path: "measure", params: {}}, route.signal);
const first = headers.at(-1);
eq("no project", [first.kind, first.title, first.signal === route.signal, first.action.attrs.href], ["root", "No project selected", true, "/#measure/setup"]);
eq("switch button named", first.titleAction.attrs["aria-label"], RtkI18n.t("ui.switch_project"));
pushLive({revision: 2, active_project: {id: "p1", name: "Synthetic project"}, active_line: null}); await settle();
eq("the project names the page", headers.at(-1).title, "Synthetic project");
const count = headers.length;
pushLive({revision: 3, active_project: {id: "p1", name: "Synthetic project"}, active_line: null}); await settle();
eq("same title: no header write", headers.length, count);
eq("the same nodes stay", [headers.at(-1).titleAction === first.titleAction, headers.at(-1).action === first.action], [true, true]);
""")

@unittest.skipIf(NODE is None, "node is unavailable")
class TestFieldWritesAreOwned(unittest.TestCase):
    """Fix round 1 (R-148): no write of the field frame may redirect, lose or double a capture or a line."""

    def run_case(self, body):
        out = _run(read(FIELD_SOURCE_PATH), MOUNT_FIELD + body, ())
        self.assertEqual(out["failures"], [])

    OPEN = r"""
store.state.live = {revision: 1, active_project: {id: "p1", name: "Synthetic p1"}, active_line: null};
const open = async () => { await openFieldProjectSheet(route.signal); await settle(); return openSheets.at(-1); };
"""

    def test_project_sheet_writes_nothing_and_links_to_the_project(self):
        # R-164 decision 1: the sheet never sends select_project; a foreign row is a link to the project's page.
        self.run_case(self.OPEN + r"""
const sheet = await open(), row = rowOf(sheet, "Synthetic p2"), own = rowOf(sheet, "Synthetic p1");
eq("the active project on top, marked, without a link", [sheet.options.content[0] === own, own.model.status.kind, own.model.href || null], [true, "ok", null]);
eq("a foreign row links to its project page and has no write handler", [row.model.href, row.model.onActivate || null, row.model.disabled], ["/#projects/p2", null, false]);
eq("the last row leads to Projects", sheet.options.content.at(-1).model.href, "/#projects");
eq("opening the sheet sent nothing", [emitted, writeCalls.length, pausePosts], [[], 0, 0]);
""")
        for state in ("recording", "paused"):
            self.run_case(self.OPEN + r"""
store.state.live = Object.assign({}, store.state.live, {active_line: line("l1", "%s")});
const sheet = await open(), row = rowOf(sheet, "Synthetic p2");
eq("%s line: foreign row disabled with the reason, no link", [row.model.disabled, row.model.reason, row.model.href || null], [true, RtkI18n.t("field.project_switch_line"), null]);
eq("%s line: nothing sent", [emitted, writeCalls.length], [[], 0]);
""" % (state, state, state))
        source = read(FIELD_SOURCE_PATH)
        for gone in ("select_project", "fieldSelecting", "fieldSelectBusy", "fieldOwner", "fieldSelectProject", "trackingAction("):
            self.assertNotIn(gone, source)

    def test_pause_is_fenced_at_emission(self):
        for name, change in (("route left", "route.abort();"),
                             ("line replaced", 'store.state.live = Object.assign({}, store.state.live, {active_line: line("l2", "recording")});'),
                             ("project switched", 'store.state.live = Object.assign({}, store.state.live, {active_project: {id: "p9", name: "Synthetic p9"}});'),
                             ("capture started", 'captureRun = {kind: "add_asset"};')):
            self.run_case(r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_project: {id: "p1", name: "Synthetic p1"}, active_line: line("l1", "recording")};
const gate = held(); tokenGate = gate;
const pending = pick("stakeout"); await settle(); await settle();
eq("%s: the pause waits for its token", writeCalls.map(call => call.action), ["pause"]);
%s
gate.release();
eq("%s: refused", await pending, "refused");
eq("%s: nothing sent, no write, no mount", [emitted, routeWrites.length, mounted.length], [[], 0, 1]);
""" % (name, change, name, name))
        self.run_case(r"""
// Emitted, then the outcome is unknown: no switch, the device state is read again.
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_project: {id: "p1", name: "Synthetic p1"}, active_line: line("l1", "recording")};
pauseImpl = async () => { throw new Error("Synthetic lost answer"); };
const before = polls;
eq("unknown pause outcome refuses the switch", await pick("stakeout"), "refused");
eq("emitted once, reconciled, error shown", [emitted, polls > before, errors], [["pause"], true, ["Synthetic lost answer"]]);
""")

    def test_pause_wait_end_is_told_without_a_connection(self):
        # Fix round 4: a successful pause, then no confirming device data while the link is lost or aged. The end of the wait
        # always tells the user; the connection state only governs what the switch allows afterwards.
        reads = {
            "read never answers": 'pollImpl = () => { lost = true; return new Promise(() => {}); };',
            "read fails": 'pollImpl = async () => { lost = true; };',
            "aged frame": 'pollImpl = async () => { lost = true; pushLive(Object.assign({}, store.state.live)); };',
        }
        for variant in ("provider", "bridge"):
            for name, read_step in reads.items():
                self.run_case(r"""
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_project: {id: "p1", name: "Synthetic p1"}, active_line: line("l1", "recording")};
%(read)s
const pending = pick("stakeout"); await settle(); await settle(); await settle();
eq("%(variant)s %(name)s: pause sent once, a status read, still waiting", [emitted, polls > 0, errors], [["pause"], true, []]);
elapse();
eq("%(variant)s %(name)s: refused, Measure selected", [await pending, segment.model.value, fieldMode(), routeWrites.length, navigations.length], ["refused", "measure", "measure", 0, 0]);
eq("%(variant)s %(name)s: the end of the wait is told", errors, [RtkI18n.t("field.pause_wait")]);
eq("%(variant)s %(name)s: lost link: Measure usable, leaving it locked with the reason", [segment.model.options[0].disabled, fieldModeLocked(store.state.live)], [false, measureText("locked", {reason: tr("ui.link_lost", "No connection")})]);
lost = false; pushLive(Object.assign({}, store.state.live));
eq("%(variant)s %(name)s: link back: the switch is usable again", fieldModeLocked(store.state.live), null);
""" % {"variant": variant, "name": name, "read": read_step})
        # The message names the missing confirmation, never a line state the page does not know.
        out = _run(read(FIELD_SOURCE_PATH), r"""
out.text = ["en", "de"].map(lang => RtkI18n.dictionaries[lang]["field.pause_wait"]);
""", ())
        # The German text is pinned by digest (the language policy keeps German prose out of test sources).
        self.assertEqual([out["text"][0], hashlib.sha256(out["text"][1].encode("utf-8")).hexdigest()],
                         ["Pause sent, but the device has not confirmed it yet – Measure stays open.",
                          "f89264674e4ca24f3de70b0951bf9dd669eb9aadfd1379dcb11d3bc227e3b4b2"])

    # Fix round 5: the real writer (trackingAction) and the real adoption of its answers (applyTrackingMutation); the
    # answers change the store without live data, and the status read never answers.
    WRITER = ("function applyTrackingMutation(", "async function trackingAction(")
    WRITER_SETUP = r"""
Object.assign(globalThis, {invalidateLive() {}, updateGlobalStatus() {}, refreshFrameNotice: null, currentRoute: () => ({path: "measure"}), MEASURE_ROUTE: "measure", statusRefs: null});
let revision = 10;
const answers = {pause: () => ({active_line: line("l1", "paused")}), finish: () => ({active_line: null}),
  start_line: () => ({active_line: line("l2", "recording")}), select_project: () => ({active_project: {id: "p2", name: "Synthetic p2"}})};
api.post = async (path, payload, options) => { await boundary(payload.action, payload, options && options.signal); return {ok: true, tracking_live: Object.assign({revision: ++revision}, answers[payload.action]())}; };
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {revision, active_project: {id: "p1", name: "Synthetic p1"}, active_line: line("l1", "recording")};
pollImpl = () => new Promise(() => {});
const pending = pick("stakeout"); await settle(); await settle(); await settle();
eq("%(variant)s %(name)s: pause sent once, still waiting", [emitted, errors], [["pause"], []]);
"""

    def run_writer_case(self, body):
        for variant in ("provider", "bridge"):
            for name, steps in body.items():
                with self.subTest(variant=variant, name=name):
                    out = _run(read(FIELD_SOURCE_PATH),
                               MOUNT_FIELD + (self.WRITER_SETUP + steps) % {"variant": variant, "name": name}, self.WRITER)
                    self.assertEqual(out["failures"], [])

    def test_pause_wait_ends_silently_once_its_line_or_project_is_gone(self):
        self.run_writer_case({
            "finish then a new line": r"""
await trackingAction("finish"); await trackingAction("start_line", {name: "Synthetic line"});
elapse();
eq("%(variant)s %(name)s: refused, Measure selected, the new line shown, no notice", [await pending, segment.model.value, fieldMode(), routeWrites.length, navigations.length, store.state.live.active_line.id, store.state.live.active_line.state, errors], ["refused", "measure", "measure", 0, 0, "l2", "recording", []]);
""",
            "finish only": r"""
await trackingAction("finish");
elapse();
eq("%(variant)s %(name)s: refused, no notice", [await pending, segment.model.value, routeWrites.length, navigations.length, store.state.live.active_line, errors], ["refused", "measure", 0, 0, null, []]);
""",
            "project changed": r"""
await trackingAction("select_project", {project_id: "p2"});
elapse();
eq("%(variant)s %(name)s: refused, no switch, no notice", [await pending, segment.model.value, fieldMode(), routeWrites.length, navigations.length, errors], ["refused", "measure", "measure", 0, 0, []]);
""",
        })

    def test_pause_wait_of_the_same_line_still_ends_as_before(self):
        self.run_writer_case({
            "no data": r"""
elapse();
eq("%(variant)s %(name)s: refused, Measure selected, exactly one notice", [await pending, segment.model.value, fieldMode(), routeWrites.length, navigations.length, errors], ["refused", "measure", "measure", 0, 0, [RtkI18n.t("field.pause_wait")]]);
""",
            "device data": r"""
pushLive({revision: ++revision, active_project: {id: "p1", name: "Synthetic p1"}, active_line: line("l1", "paused")});
eq("%(variant)s %(name)s: device data without a recording line switches", [await pending, routeWrites.length + navigations.length, errors], ["%(variant)s" === "provider" ? true : false, 1, []]);
""",
        })

    def test_provider_completion_never_takes_a_replacement_frame(self):
        self.run_case(r"""
registerFieldMode(provider("stakeout", "stakeout"));
let gate = held();
mountImpl = async (path, signal, beforeWrite) => { await gate.promise; return {path, page: "measure-stakeout", params: {}}; };
const pending = pick("stakeout"); await settle();
route.abort();
const next = new AbortController();
await mountField({page: "measure", path: "measure", params: {}}, next.signal);
const replacement = mounted.at(-1);
gate.release();
eq("the old switch ends quietly", await pending, false);
eq("the replacement frame keeps its measure child", [mounted.length, replacement.id, replacement.ctx.signal.aborted, fieldMode()], [2, "measure", false, "measure"]);
""")
        self.run_case(r"""
registerFieldMode(provider("stakeout", "stakeout"));
let gate = held();
mountImpl = async (path) => { await gate.promise; return {path, page: "measure-stakeout", params: {}}; };
const pending = pick("stakeout"); await settle();
route.abort(); gate.release();
let thrown = null; try { eq("abort without a remount: no switch", await pending, false); } catch (error) { thrown = String(error); }
eq("and no exception", thrown, null);
""")

    def test_line_state_is_rechecked_at_both_navigation_boundaries(self):
        self.run_case(r"""
registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {active_project: {id: "p1"}, active_line: line("l1", "paused")};
let gate = held();
mountImpl = async (path, signal, beforeWrite) => { await gate.promise; if (beforeWrite() !== true) return null; routeWrites.push(path); return {path, page: "measure-stakeout", params: {}}; };
const pending = pick("stakeout"); await settle();
store.state.live = {active_project: {id: "p1"}, active_line: line("l1", "recording")};
gate.release();
eq("a resumed recording refuses the in-place switch", [await pending, routeWrites.length, fieldMode()], [false, 0, "measure"]);
""")
        self.run_case(r"""
// Bridge (no stakeout provider): a recording line that appears during the dirty guard stops the navigation.
store.state.live = {active_project: {id: "p1"}, active_line: null};
let gate = held(); guard = () => gate.promise;
const pending = pick("stakeout"); await settle();
store.state.live = {active_project: {id: "p1"}, active_line: line("l7", "recording")};
gate.release(true);
eq("refused", await pending, "refused");
eq("no navigation", navigations, []);
""")
        self.run_case(r"""
store.state.live = {active_project: {id: "p1"}, active_line: null};
eq("bridge before: free", await pick("stakeout"), false);
eq("one navigation", navigations, ["measure/stakeout"]);
// Between the approval and the navigation a recording line appears: the bridge checks the line again.
eq("approved", await fieldBeforeMode("stakeout"), true);
store.state.live = {active_project: {id: "p1"}, active_line: line("l8", "recording")};
eq("the bridge refuses at its boundary", [await switchFieldMode("stakeout"), navigations.length], [false, 1]);
""")

    def test_open_target_count_retries_and_refreshes(self):
        self.run_case(r"""
let reads = 0, fail = 1;
api.json = async path => { reads += 1; if (fail > 0) { fail -= 1; throw new Error("Synthetic read failure"); } return {sets: [{state: "ok", targets: 4, progress: {confirmed: 1, skipped: 0}}]}; };
const project = {id: "p1", name: "Synthetic p1"};
pushLive({revision: 2, active_project: project, active_line: null}); await settle();
eq("first read failed: still checking", [reads, segment.model.options[1].reason], [1, "Checking …"]);
pushLive({revision: 3, active_project: project, active_line: null}); await settle();
eq("the next snapshot retries and recovers", [reads, segment.model.options[1].count], [2, RtkI18n.t("field.mode_open", {n: "3"})]);
pushLive({revision: 4, active_project: project, active_line: null}); await settle();
eq("a recorded vertex (new revision) does not read", reads, 2);
document.hidden = false; fire(docListeners, "visibilitychange"); await settle();
eq("the page becoming visible refreshes", reads, 3);
fire(winListeners, "online"); await settle();
eq("reconnection refreshes", reads, 4);
fail = 10;
fire(winListeners, "online"); await settle();
for (let n = 5; n < 9; n++) { pushLive({revision: n, active_project: project, active_line: null}); await settle(); }
eq("bounded: three attempts, then an accurate reason", [reads, segment.model.options[1].disabled, segment.model.options[1].reason], [7, true, RtkI18n.t("field.mode_count_failed")]);
""")


    PAUSE_CASES = {
        # R-148 F5 (reviewer's order): pause sent -> live paused -> Resume completes -> the late answer.
        "original": 'pushLive(at(11, "paused")); pushLive(at(12, "recording")); answer.release();',
        # Mirror: the answer first, then Resume completes while the switch waits.
        "mirror": 'answer.release(); await settle(); await settle(); pushLive(at(12, "recording"));',
        # Lower revision: a snapshot with a lower revision says recording, then the answer (revision 12, paused).
        "lower revision": 'pushLive(at(11, "paused")); pushLive(at(5, "recording")); answer.release();',
        # Restart: the revision was reset by a reboot (other boot id), the line records again.
        "restart": 'pushLive(at(11, "paused")); pushLive(Object.assign(at(1, "recording"), {system: {boot_id: "b2"}})); answer.release();',
        # Resume from another client after the answer.
        "other client": 'answer.release(); await settle(); await settle(); pushLive(at(13, "recording"));',
    }

    def test_pause_answer_adopts_nothing_and_device_data_decides(self):
        # R-164 decision 2: the answer of the switch's pause writes no line state; the switch follows device data only.
        for variant in ("provider", "bridge"):
            for name, steps in self.PAUSE_CASES.items():
                self.run_case(r"""
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
const at = (revision, state, id = "l1") => ({revision, system: {boot_id: "b1"}, active_project: {id: "p1"}, active_line: state ? line(id, state) : null});
store.state.live = at(10, "recording");
const answer = held();
pauseImpl = async () => { await answer.promise; return {tracking_live: {revision: 12, active_line: line("l1", "paused")}}; };
const pending = pick("stakeout"); await settle(); await settle();
eq("pause sent once", emitted, ["pause"]);
%(steps)s
await settle(); await settle();
const last = JSON.stringify(store.state.live);
elapse();
eq("%(variant)s %(name)s: refused, never in stake out", [await pending, routeWrites.length, navigations.length, fieldMode()], ["refused", 0, 0, "measure"]);
eq("%(variant)s %(name)s: the store holds the last device data, nothing from the answer", JSON.stringify(store.state.live), last);
eq("%(variant)s %(name)s: the page says so", errors, [RtkI18n.t("field.pause_wait")]);
eq("%(variant)s %(name)s: the switch shows Measure and stays usable", [segment.model.value, fieldModeLocked(store.state.live)], ["measure", null]);
""" % {"variant": variant, "name": name, "steps": steps})
            self.run_case(r"""
// The answer comes, then device data shows the paused line: the switch proceeds.
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {revision: 10, active_project: {id: "p1"}, active_line: line("l1", "recording")};
const pending = pick("stakeout"); await settle(); await settle();
eq("%(variant)s: answered, still recording in the store: waiting", [store.state.live.active_line.state, routeWrites.length, navigations.length], ["recording", 0, 0]);
pushLive({revision: 11, active_project: {id: "p1"}, active_line: line("l1", "paused")});
eq("%(variant)s: device data paused -> the switch proceeds", [await pending, routeWrites.length + navigations.length], ["%(variant)s" === "provider" ? true : false, 1]);
""" % {"variant": variant})
            self.run_case(r"""
// Finish and a new line while the answer is in flight: the owner ended, no switch, no message, the new line stays.
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {revision: 10, active_project: {id: "p1"}, active_line: line("l1", "recording")};
const answer = held();
pauseImpl = async () => { await answer.promise; return {tracking_live: {revision: 11, active_line: line("l1", "paused")}}; };
const pending = pick("stakeout"); await settle(); await settle();
pushLive({revision: 12, active_project: {id: "p1"}, active_line: null});
pushLive({revision: 13, active_project: {id: "p1"}, active_line: line("l2", "recording")});
answer.release();
eq("%(variant)s: refused", await pending, "refused");
eq("%(variant)s: no mode change, the new line as the device says, no message", [routeWrites.length, navigations.length, fieldMode(), store.state.live.active_line.id, store.state.live.active_line.state, errors], [0, 0, "measure", "l2", "recording", []]);
""" % {"variant": variant})
            self.run_case(r"""
// A lost answer: the error shows, the device state is read again, the mode stays.
if ("%(variant)s" === "provider") registerFieldMode(provider("stakeout", "stakeout"));
store.state.live = {revision: 10, active_project: {id: "p1"}, active_line: line("l1", "recording")};
pauseImpl = async () => { throw new Error("Synthetic lost answer"); };
const before = polls;
eq("%(variant)s: refused", await pick("stakeout"), "refused");
eq("%(variant)s: emitted once, reconciled, error shown, measure stays", [emitted, polls > before, errors, routeWrites.length, navigations.length, fieldMode()], [["pause"], true, ["Synthetic lost answer"], 0, 0, "measure"]);
""" % {"variant": variant})
        source = read(FIELD_SOURCE_PATH)
        body = source[source.index("async function fieldPause("):]
        body = body[:body.index("\n")]
        for gone in ("applyTrackingMutation", "revision", "store.set"):
            self.assertNotIn(gone, body)

    def test_open_target_count_follows_stored_results(self):
        self.run_case(r"""
let reads = 0, targets = 0;
api.json = async () => { reads += 1; return {sets: targets ? [{state: "ok", targets, progress: {confirmed: 0, skipped: 0}}] : []}; };
const project = points => ({id: "p1", name: "Synthetic p1", point_count: points});
pushLive({revision: 2, active_project: project(5), active_line: null}); await settle();
eq("first read: the measured points make stakeout available",
   [reads, segment.model.options[1].disabled, segment.model.options[1].reason], [1, false, null]);
targets = 4;
for (let n = 3; n < 8; n++) { pushLive({revision: n, active_project: project(5), active_line: null}); await settle(); }
eq("newer snapshots without a stored result: no read (no read per vertex)", reads, 1);
pushLive({revision: 8, active_project: project(6), active_line: null}); await settle();
eq("a stored result (point count) reads again", [reads, segment.model.options[1].count], [2, RtkI18n.t("field.mode_open", {n: "4"})]);
""")


    def test_tracking_action_hands_the_owner_signal_to_the_write_boundary(self):
        out = run_app_node(("async function trackingAction(",), r"""
const owner = new AbortController().signal;
await trackingAction("pause", undefined, undefined, owner);
await trackingAction("resume", undefined, undefined, owner);
await trackingAction("archive_project", {project_id: "p2"}, undefined, owner);
await trackingAction("finish");
eq("post and write get the signal; old calls stay unchanged", calls.map(call => [call[0], call[1] === owner]),
   [["post", true], ["post", true], ["write", true], ["post", false]]);
eq("archive keeps its long deadline", calls[2][2], 300000);
""", stubs=r"""
const calls = [], reactivationRun = null, tr = (key, fallback) => fallback, applyTrackingMutation = result => result;
const api = {post: async (path, payload, options) => { calls.push(["post", options && options.signal]); return {}; },
  write: async (path, method, payload, type, timeout, signal) => { calls.push(["write", signal, timeout]); return {json: async () => ({})}; }};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])


def styles_text():
    folder = os.path.join(ROOT, "styles")
    return "\n".join(read(os.path.join("styles", name)) for name in sorted(os.listdir(folder)) if name.endswith(".css"))


def rules_with_selector(text, selector):
    """The CSS rules whose selector list names exactly this selector."""
    heads = [rule.split("{")[0] for rule in re.findall(r"[^{}]*\{[^{}]*\}", text)]
    return [head for head in heads if any(part.strip() == selector for part in head.split(","))]


# #112 L1b b1 (B1, B3): the gate card names the block reason once, every locked button carries it, the hero values are held
# with a ticking age, the hero leaves "ready" at the local fix expiry, and the last point carries its own Undo.
MEASURE_TEXT = r"""
const tr = (key, fallback, values) => RtkI18n.t(key, typeof fallback === "object" ? fallback : values);
const localText = value => value;
"""


@unittest.skipIf(NODE is None, "node is unavailable")
class TestMeasureCard(unittest.TestCase):
    def run_case(self, prefixes, body, stubs=""):
        out = run_app_node(prefixes, body, stubs=MEASURE_TEXT + stubs, asynchronous=True)
        self.assertEqual(out["failures"], [])
        return out

    def test_metric_states_map_by_name(self):
        self.run_case(("const measurePut=", "function liveMetricModel(", "function renderHeldMetrics("), r"""
const metrics = [0, 1, 2].map(() => ({models: [], update(model) { this.models.push(model); }}));
statusRefs = {metrics};
entries = {h: {value: .0123, ageMs: 0, origin: "current"}, v: {value: .0234, ageMs: 0, origin: "current"}, corr: {value: 1.25, ageMs: 0, origin: "current"}};
renderHeldMetrics({current_fix: {}}, 1000, [], false, false);
eq("tile states by name", metrics.map(m => m.models[0].state), ["ok", "fail", "na"]);
eq("tile values", metrics.map(m => m.models[0].value), ["0.012", "0.023", "1.3"]);
eq("the live source asks the hold register", holdCalls, [[1000, false, {source: "live"}]]);
entries = {h: {value: .0123, ageMs: 4000, origin: "held"}, v: {value: null, ageMs: null, origin: "unknown"}, corr: {value: 1.25, ageMs: 4000, origin: "held"}};
renderHeldMetrics({current_fix: {pending_gst: true}}, 5000, [], false, true);
eq("held tiles are grey with their age, never ok", metrics.map(m => [m.models[1].state, m.models[1].note, m.models[1].value]),
   [["stale", "gst", "0.012"], ["na", "", null], ["stale", "held 4000", "1.3"]]);
""", r"""
let statusRefs = null, entries = null; const holdCalls = [];
const fmt = (value, digits) => value == null ? "—" : Number(value).toFixed(digits);
const heldValueAge = (ms, {pendingGst} = {}) => pendingGst ? "gst" : "held " + ms;
const holdLiveMetrics = (l, now, lost, options) => { holdCalls.push([now, lost, options]); return entries; };
const metricStates = () => ({horizontal: "ok", vertical: "fail", satellites: "ok", corrections: "unknown"});
""")
        source = app_function_source("function renderHeldMetrics(")
        self.assertIsNone(re.search(r"states\[\s*[\d\[]", source), "metric states are read by name")
        self.assertIsNone(re.search(r"states\[\s*[\d\[]", app_function_source("function renderStatusCore(")))

    def test_action_model_carries_reasons_not_a_footnote(self):
        self.run_case(("const measureText=", "function gatePrimaryRow(", "function fieldActionModel("), r"""
const locked = reason => RtkI18n.t("measure.locked", {reason});
const run = live => { const model = fieldActionModel(live), base = measureActionModel(live);
  eq("the disabled states stay the device's", model.buttons.map(b => b.disabled), base.buttons.map(b => b.disabled));
  eq("key and resume pass through", [model.key, model.resume], [base.key, base.resume]);
  return model.buttons.map(b => [b.id, b.reason]); };
failing = {id: "accuracy", state: "fail", label: "Accuracy"};
eq("gate: the first failing row names it", run({}), [["start-line", ""], ["object-point", locked("Accuracy")]]);
eq("a running measurement comes first", run({measurement_progress: {active: true}, capacity: {level: "full"}}),
   [["start-line", ""], ["object-point", locked("Measurement running")]]);
eq("capacity", run({capacity: {level: "full"}}), [["start-line", ""], ["object-point", locked(RtkI18n.t("field.capacity"))]]);
storage = true;
eq("storage", run({}), [["start-line", ""], ["object-point", locked("Free device storage")]]);
storage = false;
eq("a paused line", run({active_line: {state: "paused"}}), [["start-line", ""], ["object-point", locked("Recording paused")]]);
failing = null;
eq("without a named cause the button still says why", run({}), [["start-line", ""], ["object-point", locked("Measurement running")]]);
""", r"""
let failing = null, storage = false;
const gateRows = () => failing ? [{id: "fix", state: "ok", label: "Fix"}, failing] : [];
const storageBlocked = () => storage;
const measureActionModel = live => ({key: "k", resume: null, reason: "model reason",
  buttons: [{id: "start-line", label: "Start", kind: "primary", disabled: false}, {id: "object-point", label: "Point", kind: "secondary", disabled: true}]});
""")
        model = app_function_source("function fieldActionModel(")
        for name in ("holdLiveMetrics(", "liveHold", "fieldFixCurrent(", "heldValueAge("):
            self.assertNotIn(name, model)
        self.assertIn("fieldActionModel(", app_function_source("function mountStatus("))
        self.assertIn("fieldActionModel(l)", app_function_source("function renderStatusCore("))
        for name in ("function mountStatus(", "function renderStatusCore(", "function renderActionBar("):
            source = app_function_source(name)
            self.assertNotIn("measureActionModel(", source, name)
            for part in ("barReason", "barWhy", "footer", "reasonNode", "point_blocked"):
                self.assertNotIn(part, source, name)

    def test_hero_and_locked_button_name_the_same_cause(self):
        # R-210 (2): the hero names the first device reason (gateHeadline); the locked button names that reason's row, in
        # the device order, never the first failing display row.
        prefixes = GATE_DECLARATION_PREFIXES + ("const V2_DE=", "function localText(", "function measurementApproved(",
                                                "function storageBlocked(", "const measuringNumber=",
                                                "function measureActionModel(", "const measureText=", "function gatePrimaryRow(",
                                                "function fieldActionModel(")
        out = run_app_node(prefixes, r"""
const limits = {fix_quality: "RTK_FIXED", min_satellites: 10, max_hdop: 1.5, max_correction_age_sec: 5,
  max_gst_horizontal_sigma_m: 0.05, max_gst_vertical_sigma_m: 0.1, max_horizontal_spread_m: 0.03};
const live = reasons => ({current_fix: {qual: 1, fix_status_text: "GPS", sats: 14, hdop: 0.7, correction_age_sec: 1.2, fix_seq: 3,
    stale: false, receiver_accuracy: {horizontal_sigma_m: 0.011, altitude_sigma_m: 0.02}},
  current_quality: {accepted: false, reasons, limits}, gnss_accuracy: {state: "receiving", attempts: 0},
  rtcm: {epoch_age_sec: 1, arrival_age_sec: 0.2, stale: false}, network: {ntrip_state: "streaming"},
  capacity: {level: "ok", writable: true}, board: {fs_total_bytes: 1000000, fs_free_bytes: 600000},
  measurement_progress: {active: false}, active_project: {id: "p1", name: "Project", line_count: 0, point_count: 0}, active_line: null});
const pair = reasons => { const l = live(reasons), point = fieldActionModel(l).buttons.find(b => b.id === "object-point");
  return [gateHeadline(l), point.disabled, point.reason]; };
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const t = key => RtkI18n.t(key), locked = reason => RtkI18n.t("measure.locked", {reason});
  eq(language + ": position first", pair(["no_position", "rtk_fixed_required"]),
     [t("gate.no_position"), true, locked(t("ui.gate_row_position"))]);
  eq(language + ": fix first", pair(["rtk_fixed_required", "no_position"]),
     [gateReasonText("rtk_fixed_required", live([])), true, locked(t("ui.gate_row_fix"))]);
}
""")
        self.assertEqual(out["failures"], [])

    def test_no_project_hint_stays_at_the_choose_project_button(self):
        # R-210 on R-209(4): the "No project selected yet" hint stays visible as the reason of "Choose project" while the bar
        # carries it (survey storage not ready); with storage ready the state form's "Switch project" is the one action (R-264).
        prefixes = GATE_DECLARATION_PREFIXES + ("const V2_DE=", "function localText(", "function measurementApproved(",
                                                "function storageBlocked(", "const measuringNumber=",
                                                "function measureActionModel(", "const measureText=", "function gatePrimaryRow(",
                                                "function fieldActionModel(")
        out = run_app_node(prefixes, r"""
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const model = fieldActionModel({active_project: null, tracking_startup: {state: "loading"}});
  eq(language + ": one free button with the hint", model.buttons.map(b => [b.id, b.disabled, b.subtitle]),
     [["choose-project", false, RtkI18n.t("ui.no_project_hint")]]);
  eq(language + ": storage ready: the form carries the action", fieldActionModel({active_project: null}).buttons.length, 0);
}
""")
        self.assertEqual(out["failures"], [])
        bar = app_function_source("function renderActionBar(")
        self.assertIn("subtitle:off?null:item.subtitle||", bar)

    def test_held_metrics_are_composed_by_the_consumer(self):
        held = app_function_source("function renderHeldMetrics(")
        self.assertIn('holdLiveMetrics(l,now,lost,{source:"live"})', held)
        self.assertIn("...liveMetricModel(", held)
        self.assertNotIn("heldMetric(", read("src/50-status.js"))
        self.assertIn("renderHeldMetrics(", app_function_source("function applyLiveFreshness("))
        self.assertIn("renderHeldMetrics(", app_function_source("function renderStatusCore("))
        core = app_function_source("function renderStatusCore(")
        for old in ("last_prefix", "accuracy_previous_short", "refs.metrics.forEach("):
            self.assertNotIn(old, core)

    def test_readiness_closes_at_local_fix_expiry(self):
        self.run_case(("const FIX_STALE_AFTER_MS=", "let pillEpoch=", "function fixFreshness(", "function pillFresh(",
                       "function fieldFixCurrent("), r"""
const packet = seq => ({system: {boot_id: "b1"}, current_fix: {fix_seq: seq, fix_age_ms: 100}});
const seen = [];
for (let t = 0; t <= 4000; t += 1000) { clock = t; const live = packet(7); pillEpoch = fixFreshness(pillEpoch, live, clock, 0).epoch; seen.push([t, fieldFixCurrent(live)]); }
eq("the same fix_seq for 3 s ends the local fix", seen, [[0, true], [1000, true], [2000, true], [3000, false], [4000, false]]);
clock = 5000; const next = packet(8); pillEpoch = fixFreshness(pillEpoch, next, clock, 0).epoch;
eq("a new fix_seq is current again", fieldFixCurrent(next), true);
""", r"""
let clock = 0; const performance = {now: () => clock};
const currentRoute = () => ({path: "measure"}), livePollIntervalMs = () => 2000, liveView = () => ({age: 0, link: "live"});
""")
        core = app_function_source("function renderStatusCore(")
        self.assertIn("current=fieldFixCurrent(l),ready=accepted&&current&&", core)
        self.assertIn('state:lost||stale||!current?"stale"', core)
        self.assertRegex(core, r'else if\(!current&&!lost\)\{title=tr\("ui\.fix_stale_short"')
        model = app_function_source("function fieldActionModel(")
        self.assertNotIn("fieldFixCurrent(", model)
        self.assertNotIn("pillFresh(", model)

    def test_startup_error_names_the_cause_in_words_in_the_state_form(self):
        # B6: the form also carries no project and full capacity, so the hidden cases show a project with room.
        # #114 S41-Z: the cause is a sentence, not the bare firmware code; an unknown code keeps the code beside a generic one.
        self.run_case(("const measurePut=", "function startupCause(", "function renderStatusForm("), r"""
const node = {hidden: true, children: [{textContent: ""}, {textContent: ""}], append(child) { this.children.push(child); }}, refs = {form: node};
renderStatusForm(refs, {tracking_startup: {state: "error", code: "survey_recovery_failed"}});
eq("error: state and cause", [node.hidden, node.children[0].textContent, node.children[1].textContent, refs.formAction.hiddenAttr],
   [false, "Survey storage unavailable", RtkI18n.t("measure.startup_recovery_failed"), true]);
renderStatusForm(refs, {tracking_startup: {state: "error", code: "a_future_code"}});
eq("unknown code", node.children[1].textContent, RtkI18n.t("measure.startup_unknown") + " (a_future_code)");
for (const startup of [{state: "loading"}, {state: "ready"}, undefined]) { renderStatusForm(refs, {tracking_startup: startup, active_project: {id: "p1"}});
  eq("hidden: " + JSON.stringify(startup), node.hidden, true); }
""", stubs="""const ui = {button: () => ({update() {}, toggleAttribute(name, on) { this.hiddenAttr = on; }})};""")
        mount = app_function_source("function mountStatus(")
        self.assertIn('"data-state-form":"",hidden:true', mount)
        self.assertIn('{"data-part":"state"}', mount)
        self.assertIn('{"data-part":"cause"}', mount)
        self.assertIn("renderStatusForm(refs,l)", app_function_source("function renderStatusCore("))

    def test_corrections_cause_is_still_announced_without_the_card_button(self):
        self.run_case(("function renderMeasureHelp(",), r"""
statusRefs = {};
for (const cause of [a, a, b, b]) { current = cause; renderMeasureHelp({}); }
eq("one announcement at the change of the cause", writes, ["Cause B"]);
current = null; renderMeasureHelp({}); current = b; renderMeasureHelp({});
eq("a cause after none is told again", writes, ["Cause B", "Cause B"]);
""", r"""
let statusRefs = null, current = null; const writes = [], a = {id: "a", text: "Cause A"}, b = {id: "b", text: "Cause B"};
const correctionsCause = () => current, $ = id => id === "rtk-feedback-live" ? {set textContent(value) { writes.push(value); }} : null;
""")
        help_ = app_function_source("function renderMeasureHelp(")
        self.assertNotIn("cardWhy", help_)
        self.assertNotIn("cardWhy", app_function_source("function mountStatus("))

    def test_freshness_tick_repaints_hero_and_held_values(self):
        out = self.run_case(("function fieldFixCurrent(", "function applyLiveFreshness("), r"""
const live = {current_fix: {fix_seq: 3, fix_age_ms: 100}};
statusRefs = {signal: new AbortController().signal, lost: false, current: true, syncActions() { syncs += 1; }};
for (let t = 1000; t <= 12000; t += 1000) { clock = t; applyLiveFreshness(live, t); }
eq("one updateStatus at the local expiry", updates, [3000]);
eq("the held values repaint every other second", held, [1000, 2000, 4000, 5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000]);
eq("the bar follows each repaint", syncs, 11);
""", r"""
let statusRefs = null, clock = 0, syncs = 0; const updates = [], held = [];
const MEASURE_ROUTE = "measure", LINK_SYMBOL = {live: "●", lost: "○"}, livePollIntervalMs = () => 2000, currentRoute = () => ({path: "measure"});
const liveView = (interval, now) => { const age = (now ?? clock) - 0; return {age, link: age < 13000 ? "live" : "lost"}; };
const pillFresh = () => ({current: clock < 3000});
const updateStatus = (l, now) => { updates.push(now); statusRefs.current = pillFresh().current; };
const renderHeldMetrics = (l, now, rows, stale, lost) => held.push(now);
const measurePut = () => {}, freshnessText = () => "", liveLostText = () => ({title: ""}), fixIsStale = () => false, gateRows = () => [];
const renderLastRecord = () => {};
""")
        self.assertEqual(out["failures"], [])

    def test_measure_css_has_no_footer_grid_left(self):
        text = styles_text()
        for gone in (".measure-actions:not([hidden]){display:contents}", "grid-column:span 5", ".measure-footer",
                     ".action-reason", ".measure-next", ".measure-readiness-head", ".hero-freshness"):
            self.assertNotIn(gone, text)
        # B1: the hero head and its age; B3: the last point row.
        for selector in (".field-hero-head", ".field-age", ".field-last-row"):
            self.assertEqual(len(rules_with_selector(text, selector)), 1, selector)

    def test_last_point_card_reads_no_detail(self):
        self.assertNotIn("view=progress", app_function_source("function renderLastRecord("))
        for name in ("function mountStatus(", "function measureModeExitOn(", "function renderActionBar(",
                     "function renderLastRecord(", "function applyLiveFreshness("):
            source = app_function_source(name)
            for part in ("lastRead", "lastData", "lastAttempt", "lastKey", "lastAge", "pauseLast"):
                self.assertNotIn(part, source, name)
        self.assertNotIn("renderLastRecord(", app_function_source("function applyLiveFreshness("))
        # The card repaints with the bar (applyCaptureLock calls syncActions at every capture start and each second).
        self.assertRegex(app_function_source("function mountStatus("),
                         r"refs\.syncActions=\(\)=>\{if\(statusRefs===refs&&!signal\.aborted\)\{const l=store\.state\.live\|\|\{\};"
                         r"renderActionBar\(refs\.bar,fieldActionModel\(l\)\);renderLastRecord\(l\);\}\};")

    def test_last_point_undo_is_locked_while_capturing(self):
        out = self.run_case(("const measureText=", "const measurePut=", "function lastUndoLocked(", "function renderLastRecord(",
                             "function gatePrimaryRow(", "function fieldActionModel("), r"""
const candidate = {kind: "asset", label: "P-7", feature_id: "a7", record_order: 7, inventory_epoch: "e1", quality: {a: true}};
const undo = () => ({disabled: refs.lastUndo.model.disabled, reason: refs.lastUndo.model.reason});
statusRefs = refs;
renderLastRecord({undo_candidate: candidate});
eq("a candidate shows the card with a free Undo", [refs.last.hidden, refs.lastTitle.textContent, undo()], [false, "P-7", {disabled: false, reason: ""}]);
running = true; renderLastRecord({undo_candidate: candidate});
eq("a capture run locks Undo with a reason", undo(), {disabled: true, reason: RtkI18n.t("measure.locked", {reason: "Measurement running"})});
running = false; lost = true; renderLastRecord({undo_candidate: candidate});
eq("a lost link locks Undo and says so", undo(), {disabled: true, reason: RtkI18n.t("measure.locked", {reason: RtkI18n.t("ui.link_lost")})});
lost = false; renderLastRecord({undo_candidate: candidate, measurement_progress: {active: true}});
eq("a running measurement locks Undo", undo(), {disabled: true, reason: RtkI18n.t("measure.locked", {reason: "Measurement running"})});
renderLastRecord({undo_candidate: candidate});
eq("free again", undo().disabled, false);
renderLastRecord({});
eq("no candidate hides the card", refs.last.hidden, true);
eq("the bar offers no Undo of its own", fieldActionModel({}).buttons.map(b => b.id), ["start-line", "object-point"]);
eq("no detail read", reads, 0);
""", r"""
let statusRefs = null, running = false, lost = false, reads = 0;
const api = {json: async () => { reads += 1; return {}; }};
const node = () => ({textContent: "", hidden: true, toggleAttribute(name, on) { this[name] = !!on; }});
const refs = {last: node(), lastTitle: node(), lastDetail: node(), lastQuality: node(),
  lastUndo: {model: {}, update(next) { Object.assign(this.model, next); }}};
const transportLost = () => lost, captureLocked = () => running || lost, measureQualityText = () => "quality";
const gateRows = () => [], storageBlocked = () => false;
const measureActionModel = () => ({key: "k", resume: null, buttons: [{id: "start-line", disabled: false}, {id: "object-point", disabled: false},
  {id: "undo-last", label: "Undo last point", kind: "danger ghost", disabled: false}]});
""")
        self.assertEqual(out["failures"], [])
        mount = app_function_source("function mountStatus(")
        self.assertIn('last.dataset.fieldLast=""', mount)
        self.assertIn('last.classList.add("status-last")', mount)
        self.assertIn('lastUndo.dataset.feedbackWrite=""', mount)
        self.assertIn("undoCaptured(c)", mount)
        self.assertIn("!lastUndoLocked(", mount)


    def test_undo_dialog_speaks_german_for_both_candidate_kinds(self):
        # R-214 (P3): the production undoLast opens its dialog in German, with the literal text and the label filled in,
        # for an object point and for a line point.
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(", "function capacityText(",
                            "async function undoLast("), r"""
RtkI18n.setLanguage("de");
// The German texts come from the frozen v2 dictionary; the check guards that each one is a real translation.
const v2 = RtkI18n.v2de, german = text => { eq("translated: " + text, typeof v2[text] === "string" && v2[text] !== text, true); return v2[text]; };
for (const [kind, label, source] of [["asset", "P-7", "Remove object point “{label}”?"], ["vertex", "L-3/12", "Remove line point “{label}”?"]]) {
  sheets.length = 0; actions.length = 0;
  store.state.live = {undo_candidate: {kind, label, feature_id: "f1", record_order: 4, inventory_epoch: "e1"}};
  await undoLast();
  const description = german(source).split("{label}").join(label);
  eq(kind + ": the label is filled in once", [description.includes("{label}"), description.split(label).length - 1], [false, 1]);
  eq(kind + ": one dialog", sheets.length, 1);
  eq(kind + ": the German dialog", sheets[0], {title: german("Undo last point"), description, submit: "Undo last point", danger: true});
  // The submit label is a v2 source text; h(text) shows it through localText.
  eq(kind + ": the German submit label", localText(sheets[0].submit), german("Undo last point"));
  eq(kind + ": the German success text names the label", actions.map(a => [a.name, a.running, a.done.text]),
     [["undo", dict.de["ui.capture_undoing"], german("{label} removed").split("{label}").join(label)]]);
}
""", stubs=r"""
const store = {state: {live: null}};
const sheets = [], actions = [];
const ui = {sheet(options) { sheets.push(options); return {result: Promise.resolve(true)}; }};
const captureLocked = () => false, showError = error => { throw error; }, showFeedback = () => { throw new Error("feedback"); };
const fetchLiveOnce = async () => { throw new Error("no fetch"); };
const trackingAction = () => null, undoIdentity = candidate => candidate.feature_id, FEEDBACK_SUCCESS_MS = 1;
const captureAction = async (name, running, run, done) => { actions.push({name, running, done: done()}); };
""", asynchronous=True)
        self.assertEqual(out["failures"], [])



# #112 L1b B6: the capacity offer runs as the asking phase of E0's storage run (tests/storage_owner_probe.js, real src/15,
# 40, 45, 60, 70 on a device model); every case reports the offered project ids, the preselection and the writes.
CAPACITY_OFFER = r"""
const {World} = require(process.cwd() + '/tests/storage_owner_probe');
async function offer(name, setup, args, between) {
  const w = new World(), d = w.doc;setup(w.device);
  await w.step('first observation', () => { d.api.storageOperationReconcile(); });
  if (between) w.hold(r => r.method === 'GET' && r.path === '/api/tracking');
  await w.step('tap', () => { d.tap('capacity', () => d.api.chooseCapacityProject(...args)); });
  if (between) { await w.step('between the list read and its answer', () => between(w.device));w.holds.length = 0;
    await w.step('the list read is answered', () => w.release(w.pending(r => r.path === '/api/tracking')[0])); }
  const chooser = d.dialog('Choose project to archive'), hint = d.dialog('Manage projects'), field = chooser && chooser.options.fields[0];
  return {w, d, chooser, name, offered: field ? field.options.map(o => o.value) : null, preselected: field ? field.value : null,
    hint: hint ? hint.options.description : null};
}
const writes = w => w.requests.filter(r => r.method !== 'GET').map(r => r.action || r.path);
const three = device => { device.projects.push({id: 'project-c', name: 'Synthetic C', feature_count: 30, point_count: 30, line_count: 0}); };
const result = {};
"""


def run_capacity_offer(body):
    if NODE is None:
        raise unittest.SkipTest("node is unavailable")
    script = CAPACITY_OFFER + "(async () => {\n" + body + "\nconsole.log(JSON.stringify(result));\n})()" + \
        ".catch(error => { console.error(error && error.stack || String(error)); process.exit(1); });\n"
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=120)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


@unittest.skipIf(NODE is None, "node is unavailable")
class TestFieldCapacityState(unittest.TestCase):
    """B6: full capacity and no project are one state with one cause and one action in the hero's state form."""

    def test_full_and_no_project_states_have_one_cause_and_one_action(self):
        out = run_app_node(("const tr=", "const capacityNumber=", "const measurePut=", "function startupCause(", "function renderStatusForm(",
                            "function measureActionModel(", "function fieldActionModel("), r"""
const node = {hidden: true, children: [{textContent: ""}, {textContent: ""}], append(child) { this.children.push(child); }},
  refs = {form: node, signal: "route-signal"};
// R-264 (P2-3): the actions for the project task in the form AND in the bar - exactly one in sum.
const actionsFor = packet => { renderStatusForm(refs, packet);
  return [!node.hidden && refs.formAction && !refs.formAction.hiddenAttr ? 1 : 0, fieldActionModel(packet).buttons.filter(b => b.id === "choose-project").length]; };
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);built.length = 0;calls.length = 0;node.children.length = 2;delete refs.formAction;
  const t = (key, values) => RtkI18n.t(key, values), shown = () => [node.hidden, node.children[0].textContent, node.children[1].textContent,
    refs.formAction ? refs.formAction.label : null, refs.formAction ? !refs.formAction.hiddenAttr : false];
  store.state.live = {active_project: {id: "p1"}};
  renderStatusForm(refs, {active_project: {id: "p1"}, capacity: {level: "full", used: 5000, limit: 5000}});
  const number = Number(5000).toLocaleString(language === "de" ? "de-DE" : "en-US");
  eq(language + ": full", shown(), [false, t("field.cap_reached", {used: number, limit: number}), t("field.cap_reached_cause"),
     "Choose project to archive", true]);
  store.state.live = {active_project: {id: "p2"}};await refs.formAction.onActivate();
  eq(language + ": the offer excludes the project shown at the tap", calls.splice(0), [["choose", {exclude: "p2"}]]);
  renderStatusForm(refs, {active_project: null, capacity: {level: "full", used: 5000, limit: 5000}});
  eq(language + ": no project wins over full", shown(), [false, "No project selected", t("field.no_project_cause"), t("ui.switch_project"), true]);
  await refs.formAction.onActivate();
  eq(language + ": the no-project action opens the projects and writes nothing", calls.splice(0), [["navigate", "projects"]]);
  renderStatusForm(refs, {tracking_startup: {state: "error", code: "survey_recovery_failed"}, active_project: null});
  eq(language + ": load error without an action", shown(), [false, "Survey storage unavailable", RtkI18n.t("measure.startup_recovery_failed"), "", false]);
  for (const [name, packet] of [["loading without a project", {tracking_startup: {state: "loading"}, active_project: null}],
                                ["loading while full", {tracking_startup: {state: "loading"}, active_project: {id: "p1"}, capacity: {level: "full", used: 5000, limit: 5000}}],
                                ["project with room", {active_project: {id: "p1"}, capacity: {level: "critical", used: 4990, limit: 5000}}]]) {
    renderStatusForm(refs, packet);eq(language + ": hidden, " + name, node.hidden, true); }
  eq(language + ": one button, built once, inside the form", [built.length, node.children.length, node.children[2] === refs.formAction], [1, 3, true]);
  eq(language + ": nothing was activated by painting", calls, []);
  eq(language + ": no project, storage ready: the form's action only", actionsFor({active_project: null}), [1, 0]);
  eq(language + ": no project, storage ready (stated): the form's action only", actionsFor({tracking_startup: {state: "ready"}, active_project: null}), [1, 0]);
  eq(language + ": no project while storage loads: the bar keeps its button", actionsFor({tracking_startup: {state: "loading"}, active_project: null}), [0, 1]);
  eq(language + ": no project, storage unavailable: the bar keeps its button", actionsFor({tracking_startup: {state: "error", code: "x"}, active_project: null}), [0, 1]);
}
""", stubs=r"""
const localText = value => value;
const built = [], calls = [], store = {state: {live: {}}}, shell = {navigate: route => calls.push(["navigate", route])};
const gateRows = () => [], storageBlocked = () => false, gatePrimaryRow = () => null, fixIsUsable = () => true, measurementApproved = () => true;
const measureText = key => key, measuringNumber = value => value;
const chooseCapacityProject = options => { calls.push(["choose", options]);return Promise.resolve(); };
const ui = {button(kind, options) { const node = {kind, label: options.label, signal: options.signal, onActivate: options.onActivate,
  update(model) { Object.assign(this, model); }, toggleAttribute(name, on) { if (name === "hidden") this.hiddenAttr = on; }};
  built.push(node);return node; }};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_choose_capacity_project_without_argument_keeps_selection_and_sorting(self):
        out = run_capacity_offer(r"""
for (const [name, recording] of [["no line", false], ["line in the active project", true]]) {
  const o = await offer(name, device => { three(device);device.recording = recording; }, []);
  result[name] = [o.offered, o.preselected];await o.w.step('cancel', () => o.chooser.answer(null)); }
const event = await offer("an activation event as argument", three, [{type: "click"}]);result.event = [event.offered, event.preselected];
""")
        self.assertEqual(out, {"no line": [["project-c", "project-a", "project-b"], "project-c"],
                               "line in the active project": [["project-c", "project-b"], "project-c"],
                               "event": [["project-c", "project-a", "project-b"], "project-c"]})

    def test_choose_capacity_project_cancel_archives_nothing(self):
        out = run_capacity_offer(r"""
for (const args of [[], [{exclude: "project-c"}]]) {
  const o = await offer("cancel", three, args);await o.w.step('cancel the chooser', () => o.chooser.answer(null));
  await o.w.step('5 s pass', () => o.w.advance(5000));
  result[JSON.stringify(args)] = {offered: o.offered.length > 0, writes: writes(o.w), state: o.d.api.storageOperation().state,
    dialog: Boolean(o.d.dialog()), kept: o.w.device.projects.length, violations: o.w.violations}; }
""")
        for args in ("[]", '[{"exclude":"project-c"}]'):
            self.assertEqual(out[args], {"offered": True, "writes": [], "state": "idle", "dialog": False, "kept": 3,
                                         "violations": []}, args)

    def test_archive_offer_excludes_the_active_project(self):
        out = run_capacity_offer(r"""
// The page shows project C; the catalogue names A as active: the offer lists neither (r8 finding 2, W8).
let o = await offer("shown and catalogue-active", three, [{exclude: "project-c"}]);result.both = o.offered;
await o.w.step('choose B', () => o.chooser.answer({project_id: "project-b"}));await o.w.step('the device completes', () => o.w.device.complete());
await o.w.step('settle', () => o.w.settle());result.archived = writes(o.w);
// The list read is newer than the page: a project that becomes active before its answer is not offered either (both orders).
o = await offer("activated during the list read", three, [{exclude: "project-a"}], device => { device.active = "project-c"; });
result.during = o.offered;
o = await offer("activated before the tap", device => { three(device);device.active = "project-c"; }, [{exclude: "project-c"}]);
result.before = o.offered;
// Only the active project has points: the run ends with E0's hint, nothing is archived.
o = await offer("only the active one", device => { three(device);device.projects.forEach(p => { if (p.id !== "project-a") p.feature_count = 0; }); },
  [{exclude: "project-a"}]);
result.only = [o.offered, o.hint, writes(o.w), o.d.api.storageOperation().state];
""")
        self.assertEqual(out["both"], ["project-b"])
        self.assertEqual(out["archived"], ["archive_project"])
        self.assertEqual(out["during"], ["project-b"])
        self.assertEqual(out["before"], ["project-a", "project-b"])
        self.assertEqual(out["only"], [None, "There are no projects with recorded points to archive.", [], "idle"])

    def test_empty_offer_hint_ends_with_the_document(self):
        # R-264 (P1-1): the empty-offer hint lives with the document: pagehide closes it, a persisted pageshow does not reopen it,
        # and a pagehide during the list read leaves no hint at all.
        out = run_capacity_offer(r"""
const empty = device => { three(device);device.projects.forEach(p => { if (p.id !== "project-a") p.feature_count = 0; }); };
let o = await offer("the hint is open", empty, [{exclude: "project-a"}]);const shown = Boolean(o.d.dialog('Manage projects'));
await o.w.step('pagehide', () => o.d.pagehide());const afterHide = Boolean(o.d.dialog('Manage projects'));
await o.w.step('a persisted pageshow', () => o.d.win.dispatch('pageshow', {persisted: true}));await o.w.step('5 s pass', () => o.w.advance(5000));
result.open = [shown, afterHide, Boolean(o.d.dialog()), o.d.win.count('pagehide'), writes(o.w), o.d.navigations.length];
const w = new World(), d = w.doc;empty(w.device);await w.step('first observation', () => { d.api.storageOperationReconcile(); });
w.hold(r => r.method === 'GET' && r.path === '/api/tracking');
await w.step('tap', () => { d.tap('capacity', () => d.api.chooseCapacityProject({exclude: "project-a"})); });
await w.step('pagehide during the list read', () => d.pagehide());w.holds.length = 0;await w.step('5 s pass', () => w.advance(5000));
result.read = [Boolean(d.dialog()), writes(w), d.win.count('pagehide')];
""")
        self.assertEqual(out["open"], [True, False, False, 0, [], 0])
        self.assertEqual(out["read"], [False, [], 0])

    def test_update_capacity_panel_survives_connection_error_without_field_page(self):
        out = run_app_node(("const capacityNumber=", "function capacityText(", "function capacityLevel(", "function capacityMessage(",
                            "function updateCapacityPanel(", "function setConnection("), r"""
const el = cls => ({className: cls, textContent: "", hidden: false, max: 0, value: 0, disabled: false, getAttribute: () => null});
const parts = {".capacity-count": el("capacity-count"), "progress": el(""), ".capacity-remaining": el("capacity-remaining"),
  ".capacity-estimate": el("capacity-estimate"), ".capacity-message": el("capacity-message"), "button": el("")};
const panel = {className: "", querySelector: selector => parts[selector]};
setConnection("x", "error");eq("no field page: no throw", [statusRefs, connectionState.state], [null, "error"]);
// The panel paints its row only; the hero belongs to updateStatus (B6 removes the panel's hero override).
statusRefs = {capacity: panel, capacityBox: {update() {}}};
connectionState = {state: "ok"};updateCapacityPanel(store.state.live);
eq("full: the row names the choice", parts.button.textContent, "Choose project to archive");
setConnection("x", "error");
eq("with the field page the row is unavailable", parts[".capacity-remaining"].textContent, "Recording capacity unavailable");
""", stubs=MEASURE_TEXT + r"""
let statusRefs = null, connectionState = {state: "ok"};
const storageBlocked = () => false, capacityEstimate = {seconds: () => null, reset() {}}, updateGlobalStatus = () => {},
  MEASURE_ROUTE = "measure", currentRoute = () => ({path: MEASURE_ROUTE}), store = {state: {live: {capacity: {used: 5000, limit: 5000}, active_line: null}}};
""")
        self.assertEqual(out["failures"], [])


def w0_block():
    """The real W0 write boundary of the build: the multi-line `const api={...};` of src/15-store-api.js."""
    lines = APP_JS.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("const api={"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "};")
    return "\n".join(lines[start:end + 1])


# #112 M1: the start of a line on the REAL W0 (token wait, owner read right before emission, notEmitted), the real captureAction,
# trackingAction, measuredAction and applyTrackingMutation; the net, the clock, sheets and the page around them are synthetic.
START_PREFIXES = ("const tr=", "const fmt=", "const capacityNumber=", "function capacityText(", "const CAPACITY_CONFIRM_BELOW_M=",
                  "function capacityReachEstimate(", "function capacityReachText(", "function capacityStartHint(", "let capacityAudio=",
                  "function capacityAudioPrime(", "function fieldFence(", "function measureOwned(", "function pageLife(", "async function startLine(",
                  "const CAPTURE_TAGGED=", "function newRequestId(", "function captureLocked(", "function captureFailure(",
                  "function measurementCancelled(", "async function captureAction(", "function applyTrackingMutation(",
                  "const TRACKING_LIVE_KEYS=", "function adoptCheckedLive(", "function ownCandidate(", "async function addVertex(",
                  "async function trackingAction(", "async function measuredAction(", "let csrfToken=", "let leavingDocument=",
                  "function requestAbortError(")
START_STUBS = r"""
let clock = 0, timerId = 0;
const timers = new Map();
const setTimeout = (fn, ms) => { const id = ++timerId; timers.set(id, {fn, at: clock + (ms || 0)}); return id; };
const clearTimeout = id => { timers.delete(id); };
const settle = async () => { for (let i = 0; i < 40; i++) await new Promise(resolve => setImmediate(resolve)); };
const advance = async ms => { const end = clock + ms;
  for (;;) { const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0]; if (!due) break;
    timers.delete(due[0]); clock = due[1].at; due[1].fn(); await settle(); }
  clock = end; };
const subscribers = new Set();
const store = {state: {live: null}, set(patch) { Object.assign(this.state, patch); }, subscribe(fn) { subscribers.add(fn); return () => subscribers.delete(fn); }};
const push = patch => { store.state.live = Object.assign({}, store.state.live, patch); for (const fn of [...subscribers]) fn(); };
const localText = value => value, FEEDBACK_SUCCESS_MS = 4000, MEASURE_ROUTE = "measure", reactivationRun = null, refreshFrameNotice = null;
let statusRefs = null, captureRun = null, measurementRequestActive = false, activeController = null, lost = false;
const currentRoute = () => ({path: "measure"}), restartHoldActive = () => false, signInRedirect = () => {}, transportLost = () => lost;
const invalidateLive = () => {}, updateGlobalStatus = () => {}, updateStatus = () => {}, applyCaptureLock = () => {}, refreshCaptureBar = () => {};
const notices = [], dismissed = [], verifies = [], offers = [];
const showFeedback = spec => { notices.push({kind: spec.kind, text: spec.text}); };
const dismissFeedback = key => { dismissed.push(key); };
// The saved-verification read (verifyCapture's polling is not under test): "absent" unless a case steers its answer.
let verifyNext = null;
const verifyCapture = async id => { verifies.push(id); return verifyNext ? verifyNext(id) : {state: "absent"}; };
const unclearSpec = () => ({kind: "warn", text: "unclear"}), capturedPointSpec = text => ({kind: "ok", text});
const undoChangedSpec = async () => ({kind: "warn", text: "undo"}), rejectionInfo = error => ({text: String(error.message), reasons: []});
const chooseCapacityProject = options => { offers.push(options); return Promise.resolve(); };
const startLineVerdict = () => null, measurementSamples = () => "normal", measuringText = key => key;
const measurementProgressView = () => ({node: {}, update() {}, dispose() {}, pending() {}, fail() {}});
const localStorage = {getItem: () => null, setItem() {}};
const document = {hidden: false, activeElement: null, addEventListener() {}, removeEventListener() {}}, navigator = {onLine: true};
// The window's listeners (pagehide, pageshow): a listener with a signal is removed when it ends, like the platform.
const windowListeners = [];
const addEventListener = (type, fn, options) => { const entry = {type, fn};windowListeners.push(entry);
  if (options && options.signal) options.signal.addEventListener("abort", () => { const at = windowListeners.indexOf(entry);if (at >= 0) windowListeners.splice(at, 1); }, {once: true}); };
const removeEventListener = (type, fn) => { const at = windowListeners.findIndex(entry => entry.type === type && entry.fn === fn);if (at >= 0) windowListeners.splice(at, 1); };
const fire = (type, event = {}) => { for (const entry of windowListeners.filter(e => e.type === type)) entry.fn(Object.assign({type}, event)); };
const pagehideListeners = () => windowListeners.filter(entry => entry.type === "pagehide").length;
// Sheets: a sheet whose owner signal ends closes with null (like modal); an answer after the close changes nothing.
const sheets = [];
const ui = {
  sheet(options) { let resolveSheet; const sheet = {options, open: true, sheetHistory: Promise.resolve(), addEventListener() {}, remove() {},
      contains: () => false, answer(value) { if (!this.open) return; this.open = false; resolveSheet(value); },
      close() { if (!this.open) return; this.open = false; resolveSheet(null); }};
    sheet.result = new Promise(resolve => { resolveSheet = resolve; });
    if (options.signal) { if (options.signal.aborted) sheet.close(); else options.signal.addEventListener("abort", () => sheet.close(), {once: true}); }
    sheets.push(sheet); return sheet; },
  button(kind, options) { return {kind, options, setAttribute() {}}; }};
// The net: every request waits until the case answers it.
const requests = [];
const response = (status, body) => ({status, ok: status >= 200 && status < 300, body: null, json: async () => body,
  text: async () => JSON.stringify(body), blob: async () => null, arrayBuffer: async () => null});
const fetch = (path, options) => new Promise((resolve, reject) => {
  const request = {path, method: options.method || "GET", body: options.body ? JSON.parse(options.body) : null, answered: false,
    answer(body, status = 200) { this.answered = true; resolve(response(status, body)); }};
  requests.push(request);
  options.signal.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), {name: "AbortError"})), {once: true});
});
""" + w0_block()
START_CASE = r"""
const route = new AbortController(), mode = new AbortController(), refs = {mode: mode.signal};
statusRefs = refs;activeController = route;csrfToken = "token";
const live = remaining => ({revision: 1, active_project: {id: "p1", name: "Synthetic p1"}, active_line: null,
  capacity: {used: 5000 - remaining, limit: 5000, remaining}, system: {boot_id: "b1"}});
const values = (patch = {}) => Object.assign({name: "Synthetic line", recording_mode: "route", auto_distance_m: "1", material: "PE",
  diameter_mm: "", burial_depth_m: ""}, patch);
let run = null;
const tap = async () => { run = startLine();await settle(); };
const submit = async (patch = {}) => { sheets[0].answer(values(patch));await settle(); };
const question = () => sheets.find(sheet => sheet.options.submit === RtkI18n.t("field.cap_confirm_start"));
const confirm = async () => { question().answer({});await settle(); };
const offer = async () => { question().options.content[0].options.onActivate();await settle(); };
const session = async () => { for (const request of requests.filter(r => r.path === "/api/session" && !r.answered)) request.answer({csrf_token: "token"});await settle(); };
const posts = action => requests.filter(r => r.method === "POST" && r.body.action === action);
const lineElsewhere = () => push({active_line: {id: "l9", name: "Synthetic other", state: "recording"}});
const otherProject = () => push({active_project: {id: "p2", name: "Synthetic p2"}, revision: 5});
const loud = () => notices.filter(n => ["warn", "critical"].includes(n.kind));
const silent = () => [loud().length, verifies.length, dismissed.includes("capture")];
"""


@unittest.skipIf(NODE is None, "node is unavailable")
class TestStartLineReach(unittest.TestCase):
    """#112 M1 (#126, #127): the estimated reach at the start, the question below 1 km and the archive offer in it."""

    def run_start(self, body):
        out = run_app_node(START_PREFIXES, START_CASE + body, stubs=START_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        return out

    def test_capacity_reach_is_an_estimate(self):
        self.run_start(r"""
eq("points times the distance", capacityReachEstimate({remaining: 1372, used: 3628, limit: 5000}, 1, null), 1372);
eq("a line of 600 m over 300 points: its own spacing", capacityReachEstimate({remaining: 1372}, 1, {vertex_count: 300, length_m: 600}), 2744);
eq("distance 0: no estimate", capacityReachEstimate({remaining: 1372}, 0, null), null);
eq("over the limit: nothing left", capacityReachEstimate({used: 5100, limit: 5000}, 1, null), 0);
eq("5 line points fall back to the distance", capacityReachEstimate({remaining: 100}, 2, {vertex_count: 5, length_m: 600}), 200);
eq("without remaining: limit minus used", capacityReachEstimate({used: 4000, limit: 5000}, 0.5, null), 500);
eq("without capacity: no estimate", capacityReachEstimate(null, 1, null), null);
eq("the question threshold", CAPACITY_CONFIRM_BELOW_M, 1000);
""")

    def test_capacity_reach_text_formats_km_and_m(self):
        self.run_start(r"""
RtkI18n.setLanguage("de");eq("de km", [capacityReachText(1372), capacityReachText(734)], ["≈ 1,4 km", "≈ 730 m"]);
RtkI18n.setLanguage("en");eq("en km", [capacityReachText(1372), capacityReachText(734), capacityReachText(1000)], ["≈ 1.4 km", "≈ 730 m", "≈ 1.0 km"]);
store.state.live = live(1372);
eq("hint with an estimate", capacityStartHint(store.state.live, "1"), RtkI18n.t("field.cap_start_hint", {points: "1,372", reach: "≈ 1.4 km", d: "1.00"}));
eq("hint at 2 m", capacityStartHint(store.state.live, "2"), RtkI18n.t("field.cap_start_hint", {points: "1,372", reach: "≈ 2.7 km", d: "2.00"}));
eq("distance 0: only the points", capacityStartHint(store.state.live, "0"), "1,372 points available");
// The start form's distance field carries the hint as a function of the typed value (fieldHelp supports functions).
await tap();const field = sheets[0].options.fields.find(f => f.name === "auto_distance_m");
eq("the distance field's help follows the value", [typeof field.help, field.help("1")], ["function", capacityStartHint(store.state.live, "1")]);
""")

    def test_every_shown_reach_is_marked_as_an_estimate_once(self):
        self.run_start(r"""
const marks = s => (s.match(/≈|\babout\b|\bestimate\b|\betwa\b|Sch\u00e4tzung/g) || []).length;
store.state.live = live(1372);
for (const lang of ["en", "de"]) {
  RtkI18n.setLanguage(lang);
  const reach = capacityReachText(1372), texts = {
    hint: capacityStartHint(store.state.live, "1"),
    question: RtkI18n.t("field.cap_confirm_title", {reach}),
    warning: RtkI18n.t("field.cap_warn_reach", {percent: 92, reach}),
  };
  for (const [name, text] of Object.entries(texts)) eq(lang + " " + name + " names one approximation: " + text, [marks(text), text.includes(reach)], [1, true]);
}
RtkI18n.setLanguage("en");
""")

    def test_start_line_primes_audio_before_any_await(self):
        body = app_function_source("async function startLine(")
        self.assertTrue(body.split("{", 1)[1].lstrip().startswith("capacityAudioPrime();"), body[:120])
        self.run_start(r"""
const made = [];
globalThis.AudioContext = class { constructor() { made.push("new"); } resume() { made.push("resume"); return Promise.reject(new Error("blocked")); } };
store.state.live = live(4900);startLine();
eq("constructed and resumed synchronously inside the tap", made, ["new", "resume"]);
await settle();eq("a refused resume is swallowed, the context is kept", capacityAudio instanceof globalThis.AudioContext, true);
startLine();eq("one context per document", made, ["new", "resume", "resume"]);
capacityAudio = null;delete globalThis.AudioContext;capacityAudioPrime();eq("without the interface: no context", capacityAudio, null);
globalThis.webkitAudioContext = class { constructor() { throw new Error("denied"); } };capacityAudioPrime();
eq("a throwing constructor leaves no context", capacityAudio, null);
""")

    def test_start_question_is_owned_and_fenced(self):
        cases = {
            "above 1 km: no question, one start": r"""
store.state.live = live(4900);await tap();await submit();
eq("no question", [sheets.length, posts("start_line").length], [1, 1]);""",
            "the project changes while the form is open": r"""
store.state.live = live(4900);await tap();otherProject();await submit();
eq("nothing sent, no question", [posts("start_line").length, sheets.length, offers.length], [0, 1, 0]);""",
            "the project changes while the form is open, below 1 km": r"""
store.state.live = live(100);await tap();otherProject();await submit();
eq("no question, no offer, nothing sent", [sheets.length, offers.length, posts("start_line").length], [1, 0, 0]);""",
            "below 1 km the question names the reach": r"""
store.state.live = live(100);await tap();await submit();
eq("the question", [question().options.title, question().options.signal === sheets[0].options.signal, question().options.signal.aborted],
   [RtkI18n.t("field.cap_confirm_title", {reach: "≈ 100 m"}), true, false]);
eq("nothing sent while asking", posts("start_line").length, 0);
question().answer(null);await settle();await run;eq("cancel sends nothing", posts("start_line").length, 0);""",
            "start anyway": r"""
store.state.live = live(100);await tap();await submit();await confirm();
eq("one start for the shown project", posts("start_line").map(r => r.body.recording_mode), ["route"]);""",
            "a line starts elsewhere during the question": r"""
store.state.live = live(100);await tap();await submit();lineElsewhere();await confirm();await run;
eq("re-checked after the question: no capture run, nothing sent", [notices, posts("start_line").length], [[], 0]);""",
            "the project changes during the question": r"""
store.state.live = live(100);await tap();await submit();otherProject();await confirm();await run;
eq("re-checked after the question: no capture run, nothing sent", [notices, posts("start_line").length], [[], 0]);""",
            "a capture runs when the question is confirmed": r"""
store.state.live = live(100);await tap();await submit();captureRun = {kind: "add_asset"};await confirm();await run;
eq("nothing sent", posts("start_line").length, 0);""",
            "confirmed, the token waits, a line appears": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit();await confirm();
eq("the start waits for its token", [requests.filter(r => r.path === "/api/session").length, posts("start_line").length], [1, 0]);
lineElsewhere();await session();await advance(50000);await run;
eq("never sent and silent past the verify window", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "confirmed, the token waits, the project changes": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit();await confirm();otherProject();await session();await run;
eq("never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "the page ends during the question": r"""
store.state.live = live(100);await tap();await submit();const asked = question();mode.abort();await settle();
asked.answer({});await settle();await run;
eq("the question closed with its mode; nothing sent, no offer", [asked.open, posts("start_line").length, offers.length], [false, 0, 0]);""",
            "the page ends while the form is open": r"""
store.state.live = live(100);await tap();mode.abort();await settle();sheets[0].answer(values());await settle();await run;
eq("nothing sent, no question", [posts("start_line").length, sheets.length], [0, 1]);""",
            "confirmed, the token waits, the page ends": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit();await confirm();mode.abort();await session();await run;
eq("never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "confirmed, the token waits, the document is left": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit();await confirm();leavingDocument = true;await session();await run;
eq("never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "route: the token waits, the document is left": r"""
csrfToken = null;store.state.live = live(4900);await tap();await submit();leavingDocument = true;await session();await run;
eq("never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "survey: the token waits, the document is left": r"""
csrfToken = null;store.state.live = live(4900);await tap();await submit({recording_mode: "survey"});leavingDocument = true;await session();await run;
eq("never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "survey: the token waits, the project changes": r"""
csrfToken = null;store.state.live = live(4900);await tap();await submit({recording_mode: "survey"});otherProject();await session();await run;
eq("measuredAction hands the fence to W0: never sent and silent", [posts("start_line").length, ...silent()], [0, 0, 0, true]);""",
            "survey: the token waits, the page lives": r"""
csrfToken = null;store.state.live = live(4900);await tap();await submit({recording_mode: "survey"});await session();
eq("a survey start of a living page is sent once", posts("start_line").map(r => r.body.recording_mode), ["survey"]);""",
            "archive another project first": r"""
store.state.live = live(100);await tap();await submit();const asked = question();await offer();await run;await advance(5000);
eq("the offer excludes the shown project; nothing starts", [offers, asked.open, posts("start_line").length], [[{exclude: "p1"}], false, 0]);""",
            "the project changes, then archive is chosen": r"""
store.state.live = live(100);await tap();await submit();otherProject();await offer();await run;
eq("no offer, nothing sent", [offers.length, posts("start_line").length], [0, 0]);""",
            "the page ends, then archive is chosen": r"""
store.state.live = live(100);await tap();await submit();const asked = question();mode.abort();await settle();
asked.options.content[0].options.onActivate();await settle();await run;
eq("no offer, nothing sent", [offers.length, posts("start_line").length], [0, 0]);""",
            "capacity drops while the form is open": r"""
store.state.live = live(4900);await tap();push({capacity: live(100).capacity});await submit();
eq("the question uses the capacity at the submit", [Boolean(question()), posts("start_line").length], [true, 0]);""",
            "capacity rises while the form is open": r"""
store.state.live = live(100);await tap();push({capacity: live(4900).capacity});await submit();
eq("no question, one start", [Boolean(question()), posts("start_line").length], [false, 1]);""",
            "capacity rises during the question": r"""
store.state.live = live(100);await tap();await submit();push({capacity: live(4900).capacity});await confirm();
eq("the decision stands: one start, no second question", [sheets.length, posts("start_line").length], [2, 1]);""",
            "the reply arrives while the page lives": r"""
store.state.live = live(4900);await tap();await submit();
posts("start_line")[0].answer({ok: true, tracking_live: {revision: 2, active_line: {id: "l1", name: "Synthetic line", state: "recording"}}});await run;
eq("the reply is adopted; the result is told", [store.state.live.revision, store.state.live.active_line.id, notices.at(-1).kind], [2, "l1", "ok"]);""",
            "the page ends, another project is shown, then the reply arrives": r"""
store.state.live = live(4900);await tap();await submit();mode.abort();otherProject();
posts("start_line")[0].answer({ok: true, tracking_live: {revision: 2, active_project: {id: "p1", name: "Synthetic p1"}, active_line: {id: "l1", state: "recording"}}});await run;
eq("the retired reply adopts nothing; the result is still told", [store.state.live.revision, store.state.live.active_project.id, store.state.live.active_line, notices.at(-1).kind],
   [5, "p2", null, "ok"]);""",
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.run_start(body)

    def test_start_run_ends_with_pagehide_for_good(self):
        # R-264 (P1-1): the start run (form, question, token wait, emission, adoption) ends with pagehide and stays ended after a
        # persisted pageshow; W0 sends nothing, a late answer adopts nothing, its sheets close, nothing of it paints.
        delta = '{ok: true, tracking_live: {revision: 2, active_line: {id: "l1", name: "Synthetic line", state: "recording"}}}'
        for mode in ("route", "survey"):
            pick = '{recording_mode: "%s"}' % mode
            cases = {
                "confirmed, the token waits, pagehide, then the token": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit(%(pick)s);await confirm();fire("pagehide");await session();await settle();
eq("never sent, nothing adopted, silent", [posts("start_line").length, store.state.live.revision, ...silent(), ok()], [0, 1, 0, 0, true, 0]);""",
                "the token arrives, then pagehide: one start, the answer comes after pagehide": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit(%(pick)s);await confirm();await session();
eq("sent before pagehide", posts("start_line").length, 1);fire("pagehide");await settle();
posts("start_line")[0].answer(%(delta)s);await run;
eq("the answer after pagehide adopts nothing and paints nothing", [store.state.live.revision, store.state.live.active_line, ok(), dismissed.includes("capture")], [1, null, 0, true]);""",
                "pagehide, a persisted pageshow, then the token": r"""
csrfToken = null;store.state.live = live(100);await tap();await submit(%(pick)s);await confirm();fire("pagehide");fire("pageshow", {persisted: true});
await session();await settle();
eq("the bfcache return revives nothing: never sent", [posts("start_line").length, store.state.live.revision, ...silent(), ok()], [0, 1, 0, 0, true, 0]);""",
                "sent, pagehide, a persisted pageshow, then the answer": r"""
store.state.live = live(4900);await tap();await submit(%(pick)s);fire("pagehide");fire("pageshow", {persisted: true});await settle();
posts("start_line")[0].answer(%(delta)s);await run;
eq("the bfcache return revives nothing: no delta, no paint", [store.state.live.revision, store.state.live.active_line, ok()], [1, null, 0]);""",
                "the form is open at pagehide": r"""
store.state.live = live(4900);await tap();fire("pagehide");await settle();await run;
eq("the form closed with the document; nothing sent; no listener left", [sheets[0].open, posts("start_line").length, pagehideListeners()], [false, 0, 0]);""",
                "the question is open at pagehide": r"""
store.state.live = live(100);await tap();await submit(%(pick)s);const asked = question();fire("pagehide");await settle();
asked.answer({});await settle();asked.options.content[0].options.onActivate();await settle();await run;
eq("the question closed with the document; nothing sent, no offer", [asked.open, posts("start_line").length, offers.length, pagehideListeners()], [false, 0, 0, 0]);""",
                "a living run": r"""
store.state.live = live(100);await tap();await submit(%(pick)s);await confirm();
eq("listening while it runs", pagehideListeners() > 0, true);
posts("start_line")[0].answer(%(delta)s);await run;
eq("one start, adopted and told; the run's listeners are gone", [posts("start_line").length, store.state.live.revision, ok(), pagehideListeners()], [1, 2, 1, 0]);""",
            }
            for name, body in cases.items():
                with self.subTest(mode + ": " + name):
                    self.run_start('const ok = () => notices.filter(n => n.kind === "ok").length;\n' + body % {"pick": pick, "delta": delta})

    # The recovery of a start whose POST failed (500 or timeout): the saved-verification read finds the line on the device.
    RECOVERY = r"""
const saved = id => ({state: "saved", candidate: {request_id: id}, live: Object.assign({}, store.state.live,
  {revision: 2, active_line: {id: "l1", name: "Synthetic line", state: "recording"}, undo_candidate: {request_id: id}})});
let verifyHold = null;
const holdVerify = () => { verifyNext = id => new Promise(resolve => { verifyHold = () => resolve(saved(id)); }); };
const fail = async (kind, action = "start_line") => { if (kind === "500") posts(action)[0].answer({error: "internal"}, 500);else await advance(130000);await settle(); };
let hiddenAt = null;
const hide = async bfcache => { hiddenAt = notices.length;fire("pagehide");if (bfcache) fire("pageshow", {persisted: true});await settle(); };
const after = () => notices.slice(hiddenAt).map(n => n.kind + ":" + n.text);
"""

    def test_retired_start_recovery_adopts_nothing_and_tells_nothing(self):
        # R-267 (P1): the start run's life is carried through the recovery of a failed POST. Once the run has ended (pagehide,
        # also followed by a persisted pageshow), the verification read adopts nothing and nothing of the run is shown or said;
        # the live poll brings the state. A living run still recovers and reports.
        for mode in ("route", "survey"):
            for kind in ("500", "timeout"):
                pick = '{recording_mode: "%s"}' % mode
                cases = {
                    "pagehide, then the failure answer": r"""
verifyNext = saved;store.state.live = live(4900);await tap();await submit(%(pick)s);eq("sent", posts("start_line").length, 1);
await hide(false);await fail("%(kind)s");await run;
eq("nothing adopted, nothing shown, the run's feedback ends", [store.state.live.revision, store.state.live.active_line, after(), dismissed.includes("capture")],
   [1, null, [], true]);""",
                    "pagehide, a persisted pageshow, then the failure answer": r"""
verifyNext = saved;store.state.live = live(4900);await tap();await submit(%(pick)s);await hide(true);await fail("%(kind)s");await run;
eq("the bfcache return revives nothing", [store.state.live.revision, store.state.live.active_line, after(), dismissed.includes("capture")], [1, null, [], true]);""",
                    "the failure answer, then pagehide before the verification answer": r"""
holdVerify();store.state.live = live(4900);await tap();await submit(%(pick)s);await fail("%(kind)s");
eq("the verification read runs", typeof verifyHold, "function");await hide(false);verifyHold();await settle();await run;
eq("the saved answer adopts nothing and is not told", [store.state.live.revision, store.state.live.active_line, after(), dismissed.includes("capture")],
   [1, null, [], true]);""",
                    "the mode ends, then the failure answer (as the success path: no adoption, still told)": r"""
verifyNext = saved;store.state.live = live(4900);await tap();await submit(%(pick)s);mode.abort();await settle();await fail("%(kind)s");await run;
eq("verified, adopts nothing, told", [verifies.length, store.state.live.revision, store.state.live.active_line, notices.at(-1).kind], [1, 1, null, "ok"]);""",
                    "a living run": r"""
verifyNext = saved;store.state.live = live(4900);await tap();await submit(%(pick)s);await fail("%(kind)s");await run;
eq("recovered: adopted and told", [store.state.live.revision, store.state.live.active_line.id, notices.at(-1).kind, notices.at(-1).text],
   [2, "l1", "ok", RtkI18n.t("ui.capture_confirmed")]);""",
                }
                for name, body in cases.items():
                    with self.subTest(mode + " " + kind + ": " + name):
                        self.run_start(self.RECOVERY + body % {"pick": pick, "kind": kind})

    def test_other_capture_recovery_is_unchanged(self):
        # R-267: only the start run carries a life; add-vertex still verifies after a failed POST and reports as before.
        for kind in ("500", "timeout"):
            with self.subTest(kind):
                self.run_start(self.RECOVERY + r"""
store.state.live = Object.assign(live(4900), {active_line: {id: "l1", name: "Synthetic line", state: "recording"}});verifyNext = saved;
const adding = addVertex();await settle();eq("sent", posts("add_vertex").length, 1);await hide(false);await fail("%s", "add_vertex");await adding;
eq("verified, adopted and told as today", [verifies.length, store.state.live.revision, notices.at(-1).kind, notices.at(-1).text],
   [1, 2, "ok", RtkI18n.t("ui.capture_confirmed")]);""" % kind)

    def test_tracking_action_adopts_a_reply_only_while_its_real_signal_lives(self):
        # Errata R-250: a REAL AbortSignal through trackingAction (route POST and the deadline write of measuredAction), both orders.
        for timeout in ("undefined", "125000"):
            self.run_start(r"""
// An async helper would flatten the answer promise; the holder keeps it.
const sending = signal => { const sent = {answer: trackingAction("start_line", {request_id: "r1"}, %s, signal)};return settle().then(() => sent); };
const delta = {revision: 2, active_line: {id: "l1", state: "recording"}};
store.state.live = live(4900);let owner = new AbortController();let answer = (await sending(owner.signal)).answer;
posts("start_line")[0].answer({ok: true, tracking_live: delta});let result = await answer;
eq("live signal: adopted", [store.state.live.revision, result.ok, "tracking_live" in result], [2, true, false]);
store.state.live = live(4900);owner = new AbortController();answer = (await sending(owner.signal)).answer;owner.abort();
posts("start_line")[1].answer({ok: true, tracking_live: delta});result = await answer;
eq("aborted after emission, then the answer: no delta, the result goes to the caller", [store.state.live.revision, result.ok, "tracking_live" in result], [1, true, false]);
store.state.live = live(4900);owner = new AbortController();answer = (await sending(owner.signal)).answer;
posts("start_line")[2].answer({ok: true, tracking_live: delta});result = await answer;owner.abort();await settle();
eq("answer first, then the abort: adopted, the abort changes nothing", store.state.live.revision, 2);
store.state.live = live(4900);csrfToken = null;owner = new AbortController();const refused = (await sending(owner.signal)).answer.then(() => null, failure => failure);owner.abort();await session();
const error = await refused;
eq("aborted during the token wait: never sent, marked", [posts("start_line").length, error && error.name, error && error.notEmitted], [3, "AbortError", true]);
""" % timeout)


# #112 M2 (#126): the capacity pause banner follows the state; vibration and tone only at the OBSERVED change of one line
# from recording to the capacity pause (W12); the hero's matching "blocked" transition is consumed silently (finding 16).
ALARM_PREFIXES = ("const tr=", "const V2_DE=", "function localText(", "const fmt=", "const capacityNumber=", "function capacityText(", "function capacityReachEstimate(",
                  "function capacityReachText(", "let capacityAudio=", "let capacityLineSeen", "function capacityAlarmTransition(",
                  "function capacityAlarm(", "function capacityBanner(", "function capacityReachWarning(", "function observeCapacityLine(")
ALARM_STUBS = r"""
let hidden = false, vibrations = 0, vibrateThrows = false;
const tones = [], offers = [], feedback = [], dismissed = [];
const document = {get hidden() { return hidden; }, activeElement: null};
const navigator = {vibrate(pattern) { vibrations += 1; if (vibrateThrows) throw new Error("denied"); return true; }};
const text = (tag, attrs) => { const node = {tag, attrs, value: "", writes: 0};
  Object.defineProperty(node, "textContent", {get() { return this.value; }, set(v) { this.value = v; this.writes += 1; }}); return node; };
const h = text;
const host = {hidden: true, firstChild: null, children: [], appended: 0,
  append(...nodes) { this.appended += 1; this.children.push(...nodes); this.firstChild = this.children[0]; }};
const $ = id => id === "shell-capacity" ? host : null;
const ui = {button(kind, options) { return {kind, options, label: options.label, labelWrites: 0,
  update(model) { if ("label" in model && model.label !== this.label) { this.label = model.label;this.labelWrites += 1; } }}; }};
const chooseCapacityProject = options => { offers.push(options); return Promise.resolve(); };
const showFeedback = spec => { feedback.push(spec); }, dismissFeedback = key => { dismissed.push(key); };
const store = {state: {live: null}};
const audioContext = state => ({state, currentTime: 0, destination: {},
  createOscillator() { const o = {frequency: {}, connect: g => g, start() {}, stop(at) { tones.push([o.frequency.value, at]); }}; return o; },
  createGain() { return {gain: {setValueAtTime() {}, exponentialRampToValueAtTime() {}}, connect: d => d}; }});
const rec = id => ({id, state: "recording", auto_distance_m: 1, vertex_count: 3, length_m: 3});
const capPause = id => ({id, state: "paused", pause_reason: "capacity_limit"});
const userPause = id => ({id, state: "paused", pause_reason: "user"});
const live = (line, used = 5000, project = "p1") => ({active_project: {id: project}, active_line: line,
  capacity: {used, limit: 5000, remaining: 5000 - used, level: used >= 5000 ? "full" : "ok"}});
const frame = line => observeCapacityLine({live: live(line)});
"""


@unittest.skipIf(NODE is None, "node is unavailable")
class TestCapacityPause(unittest.TestCase):
    """#112 M2 (#126): banner from the state, alarm only at the observed transition, exactly one announcement."""

    def run_alarm(self, body):
        out = run_app_node(ALARM_PREFIXES, body, stubs=ALARM_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        return out

    def test_capacity_alarm_fires_on_the_transition_only(self):
        # An own store subscriber (observeCapacity, pinned, stays the announcement and is not touched).
        self.assertEqual(APP_JS.split("\n").count("store.subscribe(observeCapacityLine);"), 1)
        self.run_alarm(r"""
eq("first sight", capacityAlarmTransition(undefined, capPause("l1")), false);
eq("recording to the capacity pause", capacityAlarmTransition({id: "l1", state: "recording"}, capPause("l1")), true);
eq("paused stays paused", capacityAlarmTransition({id: "l1", state: "paused"}, capPause("l1")), false);
eq("a user pause", capacityAlarmTransition({id: "l1", state: "recording"}, userPause("l1")), false);
eq("another line", capacityAlarmTransition({id: "l0", state: "recording"}, capPause("l1")), false);
eq("the line is gone", capacityAlarmTransition({id: "l1", state: "recording"}, null), false);
capacityAudio = audioContext("running");
frame(capPause("l1"));eq("reload into an existing pause: banner, no alarm", [host.hidden, vibrations, tones.length], [false, 0, 0]);
frame(rec("l1"));frame(capPause("l1"));eq("the observed transition: one vibration, one tone", [vibrations, tones.length], [1, 1]);
frame(capPause("l1"));frame(capPause("l1"));frame(capPause("l1"));eq("the same frames again: still one", [vibrations, tones.length], [1, 1]);
frame(rec("l1"));eq("resumed: banner gone", host.hidden, true);
frame(capPause("l2"));eq("another line that appears already paused: no alarm", [host.hidden, vibrations], [false, 1]);
frame(rec("l3"));frame(userPause("l3"));eq("a user pause: no alarm, no banner", [host.hidden, vibrations], [true, 1]);
frame(rec("l4"));hidden = true;frame(capPause("l4"));hidden = false;frame(capPause("l4"));
eq("hidden at the transition: nothing, and nothing caught up", [vibrations, tones.length], [1, 1]);
frame(rec("l4"));frame(capPause("l4"));eq("the next observed transition alarms again", [vibrations, tones.length], [2, 2]);
frame(rec("l5"));frame(null);frame(capPause("l5"));eq("a frame without a line makes the next one a first sight", vibrations, 2);
""")

    def test_capacity_alarm_never_throws(self):
        self.run_alarm(r"""
capacityAlarm();eq("no audio context: vibration only", [vibrations, tones.length], [1, 0]);
capacityAudio = audioContext("suspended");capacityAlarm();eq("a suspended context: no oscillator", [vibrations, tones.length], [2, 0]);
capacityAudio = audioContext("running");hidden = true;capacityAlarm();hidden = false;eq("hidden document: neither", [vibrations, tones.length], [2, 0]);
vibrateThrows = true;capacityAlarm();eq("a throwing vibrate still plays the tone (880 Hz, 200 ms)", [vibrations, tones], [3, [[880, 0.2]]]);
vibrateThrows = false;navigator.vibrate = undefined;capacityAlarm();eq("without vibrate: the tone", tones.length, 2);
capacityAudio = {state: "running", createOscillator() { throw new Error("closed"); }};capacityAlarm();eq("a throwing context throws nothing", tones.length, 2);
""")

    def test_capacity_banner_follows_the_state_and_keeps_its_node(self):
        self.run_alarm(r"""
capacityBanner(live(rec("l1")));eq("recording: hidden, nothing built", [host.hidden, host.appended], [true, 0]);
capacityBanner(live(userPause("l1")));eq("a user pause: hidden", [host.hidden, host.appended], [true, 0]);
capacityBanner(live(capPause("l1")));const [state, cause, action] = host.children;
eq("the capacity pause: one state, one cause, one action, no close", [host.hidden, host.appended, host.children.length, state.attrs["data-part"], cause.attrs["data-part"], action.kind],
  [false, 1, 3, "state", "cause", "primary"]);
eq("texts from the dictionary", [state.textContent, cause.textContent, action.label],
  [RtkI18n.t("field.cap_paused_state"), RtkI18n.t("field.cap_paused_cause", {used: "5,000", limit: "5,000"}), "Choose project to archive"]);
capacityBanner(live(capPause("l1")));capacityBanner(live(capPause("l1")));
eq("the same state again: no node and no text written", [host.appended, state.writes, cause.writes], [1, 1, 1]);
capacityBanner(live(capPause("l1"), 4990));eq("a changed count writes the cause only", [host.appended, state.writes, cause.writes], [1, 1, 2]);
store.state.live = live(capPause("l1"), 4990, "p7");action.options.onActivate();
eq("the action offers archiving without the project active now", offers, [{exclude: "p7"}]);
eq("the banner announces nothing itself", [feedback.length, dismissed.length], [0, 0]);
capacityBanner(live(rec("l1")));eq("resumed: hidden", host.hidden, true);
""")

    # The tick of the hero announcement with the REAL capacity line observer (R-264, P2-2): the consumed announcement is bound to
    # the observed transition of one line, the line shown and the hero's cause "capacity".
    HERO_PREFIXES = ("const tr=", "const LIVE_DELAYED_MS=", "function heroAnnouncementKey(", "function announcementDecision(",
                     "function announcementQuiet(", "let announcedKey=", "function flushAnnouncement(", "function tickFreshness(",
                     "let capacityAudio=", "let capacityLineSeen", "function capacityAlarmTransition(", "function capacityAlarm(",
                     "function capacityBanner(", "function capacityReachWarning(", "function observeCapacityLine(")
    HERO_STUBS = r"""
let clock = 0, liveAt = null, liveFailure = null, feedbackItems = [], statusRefs = {lost: false, hero: {className: ""}, title: {textContent: "Title"}, subtitle: {textContent: "Sub"}};
const document = {hidden: false}, store = {state: {live: null}}, liveDialogChecks = [], navigator = {};
const announcer = {value: "", writes: 0, get textContent() { return this.value; }, set textContent(v) { this.value = v; this.writes += 1; }};
const $ = id => id === "rtk-announcer" ? announcer : id === "live-state" ? {dataset: {link: "x"}} : null;
const currentRoute = () => ({path: "measure"}), livePollIntervalMs = () => 1000, liveView = () => ({link: "live", age: 0}), pillState = () => "x";
const updateGlobalStatus = () => {}, onMeasureScreen = () => true, updateStatus = () => {}, applyLiveFreshness = () => {}, liveLostText = () => ({title: ""});
const showFeedback = () => {}, dismissFeedback = () => {};
const rec = id => ({id, state: "recording"}), capPause = id => ({id, state: "paused", pause_reason: "capacity_limit"}), userPause = id => ({id, state: "paused", pause_reason: "user"});
// A frame the store shows (the observer sees it) and a tick of the announcement with the hero's class and cause.
const see = line => observeCapacityLine({live: {active_line: line}});
const tick = (hero, line, items, cause = "capacity") => { statusRefs.hero.className = "readiness-hero " + hero;statusRefs.capacityHero = cause === "capacity";
  store.state.live = {active_line: line};feedbackItems = items;tickFreshness(clock += 1000); };
"""

    def test_capacity_pause_hero_transition_is_consumed_silently(self):
        out = run_app_node(self.HERO_PREFIXES, r"""
see(rec("l1"));tick("ready", rec("l1"), []);tick("ready", rec("l1"), []);eq("ready: nothing to say", announcer.writes, 0);
see(capPause("l1"));tick("blocked", capPause("l1"), [{key: "capacity"}]);eq("the observed capacity pause with its dock entry: consumed silently", [announcedKey, announcer.writes], ["blocked", 0]);
tick("blocked", capPause("l1"), [{key: "capacity"}]);eq("and stays silent", announcer.writes, 0);
see(rec("l1"));tick("ready", rec("l1"), []);eq("ready again is said", [announcedKey, announcer.writes], ["ready", 1]);
tick("blocked", rec("l1"), [], "");eq("blocked by a gate reason is said", [announcedKey, announcer.writes], ["blocked", 2]);
tick("ready", rec("l1"), []);see(capPause("l1"));tick("blocked", capPause("l1"), []);eq("a capacity pause without the dock entry is said", announcer.writes, 4);
tick("stale-critical", capPause("l1"), [{key: "capacity"}]);eq("lost is said", [announcedKey, announcer.writes], ["lost", 5]);
see(userPause("l1"));tick("blocked", userPause("l1"), [{key: "capacity"}], "");eq("a user pause is said", [announcedKey, announcer.writes], ["blocked", 6]);
""", stubs=self.HERO_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_capacity_consumption_never_swallows_another_announcement(self):
        out = run_app_node(self.HERO_PREFIXES, r"""
see(rec("l1"));tick("ready", rec("l1"), []);see(capPause("l2"));tick("blocked", capPause("l2"), [{key: "capacity"}]);
eq("another line shown already paused, with an older capacity item: said", announcer.writes, 1);
see(rec("l3"));tick("ready", rec("l3"), []);see(capPause("l3"));tick("blocked", capPause("l3"), [{key: "capacity"}], "startup");
eq("Ready → survey storage unavailable, with the pause and its item: said", announcer.writes, 3);
see(rec("l4"));tick("ready", rec("l4"), []);see(capPause("l4"));see(capPause("l5"));tick("blocked", capPause("l5"), [{key: "capacity"}]);
eq("the observed transition belongs to another line: said", announcer.writes, 5);
see(rec("l5"));tick("ready", rec("l5"), []);see(capPause("l5"));tick("blocked", capPause("l5"), [{key: "capacity"}]);
eq("a later observed transition is consumed again", announcer.writes, 6);
tick("ready", rec("l5"), []);tick("blocked", capPause("l5"), [{key: "capacity"}]);
eq("consumed once: the next blocked of the same pause is said", announcer.writes, 8);
see(rec("l6"));tick("ready", rec("l6"), []);see(capPause("l6"));see(rec("l6"));tick("blocked", capPause("l6"), [{key: "capacity"}]);
eq("a resume seen before the tick drops the pending transition", announcer.writes, 10);
""", stubs=self.HERO_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    # A reload with the store's order (observeCapacity in set, then the observers) and the REAL dock notice of the first snapshot.
    RELOAD_PREFIXES = HERO_PREFIXES + ("const V2_DE=", "function localText(", "const fmt=", "let capacityWarningLevel=", "const capacityNumber=",
                                       "function capacityText(", "function capacityLevel(", "function capacityMessage(", "function observeCapacity(")
    RELOAD_STUBS = HERO_STUBS.replace("const showFeedback = () => {}, dismissFeedback = () => {};", r"""
const capacityEstimate = {observe() {}}, FEEDBACK_NOTICE_MS = 8000, chooseCapacityProject = () => Promise.resolve();
let dockSaid = 0, vibrations = 0;navigator.vibrate = () => { vibrations += 1;return true; };
const showFeedback = spec => { if (!feedbackItems.some(item => item.key === spec.key)) dockSaid += 1;feedbackItems = feedbackItems.filter(item => item.key !== spec.key).concat([spec]); };
const dismissFeedback = key => { feedbackItems = feedbackItems.filter(item => item.key !== key); };
const full = line => ({active_project: {id: "p1"}, active_line: line, capacity: {used: 5000, limit: 5000}});
const set = patch => { Object.assign(store.state, patch);if (patch.live && patch.live.capacity) observeCapacity(patch.live);observeCapacityLine(store.state); };
const heroTick = (hero, cause = "capacity") => { statusRefs.lost = hero === "stale-critical";statusRefs.hero.className = "readiness-hero " + hero;statusRefs.capacityHero = cause === "capacity";tickFreshness(clock += 1000); };
""")

    def test_delayed_reload_with_a_paused_line_is_announced_once(self):
        # R-267 (P2): reload with a line ALREADY capacity-paused, the hero is lost before the first packet: the dock's notice of the
        # first snapshot is the one announcement; the hero's lost → blocked of that line is its duplicate and is consumed.
        out = run_app_node(self.RELOAD_PREFIXES, r"""
set({route: "measure"});heroTick("stale-critical");heroTick("stale-critical");
set({live: full(capPause("l1"))});heroTick("blocked");
eq("exactly one announcement: the dock's", [dockSaid, announcer.writes, announcedKey], [1, 0, "blocked"]);
eq("no alarm at first sight (W12)", vibrations, 0);
heroTick("blocked");eq("and stays silent", announcer.writes, 0);
""", stubs=self.RELOAD_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        # The same first snapshot, but the hero's cause is not the point limit, or the line shown is not capacity-paused: said.
        out = run_app_node(self.RELOAD_PREFIXES, r"""
set({route: "measure"});heroTick("stale-critical");set({live: full(capPause("l1"))});heroTick("blocked", "startup");
eq("another blocked cause at the first snapshot: said", announcer.writes, 1);
""", stubs=self.RELOAD_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        out = run_app_node(self.RELOAD_PREFIXES, r"""
set({route: "measure"});heroTick("stale-critical");set({live: full(userPause("l1"))});heroTick("blocked", "");
eq("a user pause at the first snapshot: said", announcer.writes, 1);
set({live: full(capPause("l2"))});heroTick("ready");heroTick("blocked");
eq("a later line shown already paused is not the first snapshot: said", announcer.writes, 3);
""", stubs=self.RELOAD_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_capacity_banner_label_follows_the_language(self):
        # R-264 (P2-4): the action's label is set on every refresh; its node and the focus on it stay.
        self.run_alarm(r"""
RtkI18n.setLanguage("en");capacityBanner(live(capPause("l1")));const action = host.children[2];document.activeElement = action;
eq("English label", action.label, "Choose project to archive");
RtkI18n.setLanguage("de");capacityBanner(live(capPause("l1"), 4990));
const german = RtkI18n.v2de["Choose project to archive"];
eq("German label after the next paint, same node, focus kept", [typeof german === "string" && german !== action.options.label, action.label === german,
   host.children[2] === action, host.appended, document.activeElement === action], [true, true, true, 1, true]);
capacityBanner(live(capPause("l1"), 4990));eq("the same paint again writes no label", action.labelWrites, 2);
RtkI18n.setLanguage("en");capacityBanner(live(capPause("l1"), 4990));eq("back to English", action.label, "Choose project to archive");
""")

    def test_capacity_banner_ends_when_the_line_or_the_project_goes(self):
        # R-264 (P2-5): the capacity pause ends the banner on resume, on a stopped line (no active line) and on a project change.
        self.run_alarm(r"""
frame(rec("l1"));frame(capPause("l1"));eq("the pause shows the banner", host.hidden, false);
frame(null);eq("the line stopped (active_line null): hidden", host.hidden, true);
frame(rec("l2"));frame(capPause("l2"));eq("paused again", host.hidden, false);
observeCapacityLine({live: live(null, 5000, "p2")});eq("another project without a line: hidden", host.hidden, true);
capacityBanner(live(capPause("l3")));capacityBanner(live(null));eq("directly: a capacity pause, then no line: hidden", host.hidden, true);
""")


if __name__ == "__main__":
    unittest.main()
