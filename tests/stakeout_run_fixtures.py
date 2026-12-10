# SPDX-License-Identifier: AGPL-3.0-only
"""#113 B1: the target run of the stakeout mode on the host (DOM-free); no test discovery or device access.

RUN_WORLD drives one stakeout context of the mode kind and its target runs in TAB_WORLD (manual clock, held network,
the real W0 `api`, the real stakeout code): a device model after web.py answers held writes on request (`deliver`),
loses them after applying (`lose`) or fails them on the way (`fail`); W0's own mark is recorded at the write boundary
(`w0`), never taken from the lane's result. Synthetic data only.
"""
import contextlib
import json
import os
import subprocess
import unittest

import navigation_fixtures
from stakeout_ui_fixtures import (DOM_PREFIXES, HEADER_PREFIXES, HEADER_ROUTE, HEADER_STUBS, LIVE_PACKET, MINI_DOM, ROOT,
                                  ROUTE_EXTRA, ROUTE_WORLD, TAB_WORLD, api_block, core_prefixes, source_block)

RUN_PREFIXES = DOM_PREFIXES + HEADER_PREFIXES + (
    "let refreshFrameNotice=", "function applyTrackingMutation(", "let reactivationRun=", "function undoIdentity(",
    "async function fetchLiveOnce(")

RUN_WORLD = r"""
const T = n => "so-0000000a/1/" + n;
let ctx = null, run = null, mode = new AbortController();
// The frame's mode switch: each refresh records the busy mark of the run shown at that moment.
const syncs = []; globalThis.fieldSyncModeSwitch = () => { syncs.push(run ? run.busy : null); };
globalThis.apiJsonBase = api.json.bind(api);
// W0's own mark at the write boundary: every write that rejects, with notEmitted as W0 set it.
const w0 = [], realWrite = api.write.bind(api);
api.write = function (path, method, payload, type, timeout, signal) { const out = realWrite(path, method, payload, type, timeout, signal);
  out.then(() => {}, error => { w0.push({path, body: payload, notEmitted: Boolean(error && error.notEmitted === true)}); }); return out; };
// The device: rows [tid, status, gen, mode, point]; points in record order (the last one is the undo candidate).
dev.states = [[T(1), "open", 0, null, null], [T(2), "open", 0, null, null], [T(3), "open", 0, null, null]];
dev.points = []; dev.revision = 1; dev.near = false; dev.session = null; dev.position = {lat_e8: 100000, lon_e8: 0};
const cmds = new Map(), answers = [];
const stateOf = tid => dev.states.find(row => row[0] === tid);
const candidate = () => { const last = dev.points[dev.points.length - 1]; return last ? {...last} : null; };
dev.read = url => url.pathname === "/api/ui/live" ? [200, {revision: dev.revision, undo_candidate: candidate()}] : null;
const deviceWrite = entry => { const b = entry.body;
  if (entry.path === "/api/tracking") { const last = dev.points[dev.points.length - 1];
    if (!last || !b.expect || b.expect.feature_id !== last.feature_id) return [409, {error: "undo_candidate_changed"}];
    dev.points.pop(); const row = stateOf(last.tid); row[1] = "open"; row[2] += 1; row[3] = null; row[4] = null; dev.revision += 1;
    return [200, {ok: true, tracking_live: {revision: dev.revision, undo_candidate: candidate()}}]; }
  if (b.action === "select_target") { dev.session = b.tid; return [200, {ok: true, target: {tid: b.tid}}]; }
  if (cmds.has(b.cmd)) return cmds.get(b.cmd);
  const row = stateOf(b.tid), answer = (() => {
    if (b.expect_gen !== row[2]) return [409, {error: "target_changed"}];
    if (b.action === "reopen") { if (row[1] === "open") return [409, {error: "target_open"}];
      row[1] = "open"; row[2] += 1; row[3] = null; row[4] = null; return [200, {persisted: true, status: "open", tid: b.tid, gen: row[2]}]; }
    if (row[1] !== "open") return [409, {error: "target_changed"}];
    if (b.action === "skip") { row[1] = "skipped"; return [200, {persisted: true, status: "skipped", tid: b.tid, gen: row[2]}]; }
    if (b.mode === "verified" && !dev.near) return [409, {error: "not_ready"}];
    const empty = b.record_position === false, id = empty ? null : "pt" + (dev.points.length + 1);
    row[1] = "confirmed"; row[3] = b.mode; row[4] = id; dev.revision += 1;
    if (id) dev.points.push({kind: "asset", feature_id: id, inventory_epoch: 1, index: dev.points.length, record_order: dev.points.length + 1, tid: b.tid});
    return [200, {persisted: true, status: "confirmed", mode: b.mode, tid: b.tid, gen: row[2], point_id: id,
      actual: empty ? null : {lat_e8: dev.position.lat_e8 + 3, lon_e8: dev.position.lon_e8 - 2, alt_mm: null},
      quality: empty ? null : {fix_quality: "RTK_FIXED", samples: 5, spread_max_m: 0.004},
      dist_m: empty ? null : 0.012, dn_m: empty ? null : 0.01, de_m: empty ? null : -0.007}]; })();
  cmds.set(b.cmd, answer); return answer; };
// Held writes: pending(action) names the open ones; deliver answers as the device does (a frozen copy kept in `answers`),
// lose applies on the device and loses the answer, fail breaks the request on its way (the device never saw it).
const pending = action => requests.filter(entry => entry.method === "POST" && !entry.done && (entry.path === action || entry.body && entry.body.action === action));
const emitted = action => requests.filter(entry => entry.method === "POST" && (entry.path === action || entry.body && entry.body.action === action)).length;
const deliver = async entry => { entry.done = true; const [status, payload] = deviceWrite(entry); answers.push(JSON.parse(JSON.stringify(payload))); entry.answer(status, payload); await settle(); };
const lose = async entry => { entry.done = true; deviceWrite(entry); entry.fail(new TypeError("Failed to fetch")); await settle(); };
const fail = async entry => { entry.done = true; entry.fail(new TypeError("Failed to fetch")); await settle(); };
const deliverAll = async action => { for (const entry of pending(action)) await deliver(entry); };
// Packets of the device's session target; near puts the guidance in state ready.
const runPacket = () => { const row = dev.session && stateOf(dev.session);
  return {...LIVE_TAB_PACKET, fix_seq: dev.fixSeq++, fix_age_ms: 100, stale: false, position: {...LIVE_TAB_PACKET.position, ...dev.position},
    target: row ? {tid: row[0], lat_e8: 100000, lon_e8: 0, status: row[1]} : null, guidance: {...LIVE_TAB_PACKET.guidance, state: dev.near ? "ready" : "guiding"}}; };
const sendPacket = async () => { ctx.accept(runPacket(), clock); await settle(); };
const said = key => messages.filter(item => item[1] === tr(key, "")).length;
// The mode instance (its signal), one target run per shown target, the own selection, readiness.
const enter = async () => { mode = new AbortController(); ctx = createStakeoutContext(null, mode.signal, project, tracking, {kind: "mode"});
  await ctx.refreshOverview(); await settle(); };
const show = async tid => { if (run) run.end(); run = stakeoutTargetRun(mode.signal, tid); const own = run; stakeoutRunSelect(ctx, own); await settle(); return own; };
const ready = async (tid = T(1)) => { await enter(); await show(tid); await deliverAll("select_target"); dev.near = true; await sendPacket(); };
const isReady = () => stakeoutRunReady(ctx, run, clock);
const confirmed = async () => { const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); await deliverAll("confirm"); return p; };
"""


# #113 B1.2: the stakeout mode on the frame's slots with the real field lock (48), the real route of location.hash, the
# real hold of the distance (25); the map is a stand-in that records the target of every build (stakeoutMapLayers).
MODE_PREFIXES = RUN_PREFIXES + ROUTE_EXTRA + (
    "const projectMapState=", "const FIELD_MODES=", "let fieldSlots=", "function registerFieldMode(", "function fieldMode(",
    "function fieldCaptureBusy(", "function fieldModeLocked(", "function liveHoldClean(", "function holdValue(",
    "function heldValueAge(", "function liveMetricModel(",
    "function fixFreshness(", "function holdLiveMetrics(", "function liveAccuracyNow(", "const ACCURACY_PREVIOUS_LATE_MS=")

MODE_STUBS = r"""
let captureRun = null, measurementRequestActive = false, feedbackItems = [];
const measureText = (key, o) => o.reason, transportLost = () => false, bindMapGestures = (svg, state, changed) => { svg.gesture = changed; };
El.prototype.hasAttribute = function (key) { return this.getAttribute(key) !== null; };
El.prototype.toggleAttribute = function (key, on) { if (on) this.setAttribute(key, ""); else this.removeAttribute(key); };
const navigator = {onLine: true};
const skeleton = text => { const node = new El("div"); node.dataset.skeleton = ""; node.textContent = text; return node; };
// The map: the real target layers on a stand-in world; the rover's stale cue is recorded (svg.stale).
const mapSvg = (map, fix, options) => { const svg = new El("svg"), world = new El("g"); svg.mapWorld = world; svg.append(world);
  svg.project = ([x, y]) => [x / 1000, y / 1000]; svg.updatePosition = () => {}; svg.setStale = stale => { svg.stale = stale; };
  const dot = new El("circle"); dot.setAttribute("class", "map-position"); world.append(dot);
  svg.scaleText = new El("text"); svg.scaleMetres = 50; if (options && options.layers) options.layers(world, svg.project); return svg; };
// The shared background manager (66) is tested by the browser imagery suite; here a silent stand-in.
const createMapImagery = () => ({credit: new El("div"), start() {}, attach() {}, resetDevice() {}}),
  mapImageryControls = () => Object.assign(new El("section"), {update() {}});
"""

MODE_WORLD = r"""
// The frame: its mode signal (slots.signal), the route signal, the four slots; replaceMount writes location.hash.
const routeWrites = [], bars = [], layerTids = [], realLayers = stakeoutMapLayers;
// The bar records its items (the kit stand-in keeps no children of an action bar).
ui.actionBar = (layout, ...items) => Object.assign(kitNode("actionBar", [layout]), {items});
stakeoutMapLayers = (set, statusOf, tid) => { layerTids.push(tid); return realLayers(set, statusOf, tid); };
let frameCtl = new AbortController(), routeCtl = new AbortController(), slots = null;
fieldSlots = {root: {dataset: {fieldMode: "stakeout"}}}; registerFieldMode(stakeoutFieldProvider);
dev.read = (inner => url => url.pathname === "/api/tracking" ? [200, {active_project_id: dev.active === undefined ? "p1" : dev.active, projects: [project]}]
  : url.pathname === "/api/stakeout/live" ? [200, runPacket()] : inner(url))(dev.read);
shell.replaceMount = async (path, signal, options) => { await null; const ok = !!signal && !signal.aborted && (!options || !options.beforeWrite || options.beforeWrite() === true);
  routeWrites.push({path, ok, current: stakeoutModeNow && stakeoutModeNow.run && stakeoutModeNow.run.tid}); if (ok) location.hash = "#" + path; return ok ? resolveRoute(path) : null; };
globalThis.fieldSyncModeSwitch = () => { syncs.push(fieldModeLocked(store.state.live)); };
const mountMode = async (hash = "#measure/stakeout") => { location.hash = hash; frameCtl = new AbortController(); routeCtl = new AbortController();
  slots = {lead: new El("div"), map: new El("div"), context: new El("aside"), actions: (nodes, layout) => { bars.push(nodes); }, signal: frameCtl.signal,
    routeSignal: routeCtl.signal, route: resolveRoute(hash)}; mountStakeoutMode(slots); await settle(30); syncRun(); };
// The run the mode shows and the world's `run` (RUN_WORLD helpers act on it).
const syncRun = () => { const m = stakeoutModeNow; run = m && m.run; ctx = m && m.ctx; };
const modeReady = async (hash) => { await mountMode(hash); await deliverAll("select_target"); dev.near = true; await advance(1100); syncRun(); };
const buttons = action => kitNodes.filter(node => node.kind === "button" && node.dataset.action === action && !(node.opts.signal && node.opts.signal.aborted));
const leadText = () => slots.lead.textContent;
const metricOf = () => kitNodes.filter(node => node.kind === "metric" && node.classList.contains("stakeout-distance")).pop();
const showTid = async tid => { stakeoutShowTarget(stakeoutModeNow, tid); await settle(20); syncRun(); };
"""


def _run(body, prefixes, stubs, world):
    if navigation_fixtures.NODE is None:
        raise unittest.SkipTest("node is unavailable")
    script = (navigation_fixtures.NODE_PRELUDE + stubs + "\n" + navigation_fixtures.app_declarations(core_prefixes(*prefixes))
              + "\nconst out = {};\n(async () => {\nRtkI18n.setLanguage(\"en\");\n" + world + body
              + "\n})().then(() => {\nout.failures = failures;\nconsole.log(JSON.stringify(out));\n}, error => {"
              + " console.error(error && error.stack || String(error)); process.exit(1); });\n")
    deadline = float(os.environ.get("ESP_RTK_NODE_TIMEOUT", "20"))
    done = subprocess.run([navigation_fixtures.NODE, "-"], input=script, cwd=ROOT, capture_output=True, text=True,
                          timeout=deadline)
    if done.returncode != 0 or not done.stdout.strip():
        raise RuntimeError(done.stderr or "the body never finished (an awaited answer never came)")
    out = json.loads(done.stdout)
    if out["failures"]:
        raise AssertionError(out["failures"])
    return out


def _stubs(header):
    return (MINI_DOM + "const LIVE_TAB_PACKET = %s;\n" % json.dumps(LIVE_PACKET) + TAB_WORLD
            + "const PROJECT_READ_TIMEOUT = 20000, main = new El(\"main\"), overlay = new El(\"div\");\n"
            + "let statusRefs = null;\n" + header + "\n"
            + source_block("30-connection.js", "function updateGlobalStatus(") + "\n"
            + "const signInRedirect = () => {};\n" + api_block())


def run_run(body):
    """RUN_WORLD after TAB_WORLD; the body fills `out`. The script goes to Node on stdin (longer than one argument)."""
    return _run(body, RUN_PREFIXES, _stubs(HEADER_STUBS.replace('localText = text => text, ', "")), RUN_WORLD)


def run_mode(body):
    """MODE_WORLD after RUN_WORLD: mountStakeoutMode on stand-in slots with the real route of location.hash."""
    header = HEADER_STUBS.replace('localText = text => text, ', "").replace(HEADER_ROUTE, "const ")
    return _run(body, MODE_PREFIXES, _stubs(header) + ROUTE_WORLD + MODE_STUBS, RUN_WORLD + MODE_WORLD)


@contextlib.contextmanager
def mutated(edits):
    """The built app.js with the edits applied (each anchor exactly once) for the Node runs of this block."""
    saved = navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES
    text = saved[0]
    for before, after in edits:
        if text.count(before) != 1:
            raise AssertionError("mutant anchor not unique: " + before)
        text = text.replace(before, after)
    navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES = text, text.split("\n")
    try:
        yield
    finally:
        navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES = saved
