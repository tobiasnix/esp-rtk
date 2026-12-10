# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for navigation; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import json
import os
import subprocess
import unittest
import ui_fixtures as test_ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


NODE = test_ui.NODE


APP_JS = test_ui.APP_JS


APP_LINES = APP_JS.split("\n")


NODE_PRELUDE = r"""
"use strict";
globalThis.RtkI18n = require(process.cwd() + "/i18n.js");
const dict = RtkI18n.dictionaries;
const failures = [];
const eq = (name, actual, expected) => {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    failures.push(name + ": got " + JSON.stringify(actual) + " expected " + JSON.stringify(expected));
};
"""


ROUTE_PREFIXES = ("const MEASURE_ROUTE=", "const ROUTES=",
                  "const BRIDGES=", "function bridgeRow(", "function resolveRoute(", "function routeHash(")


AREA_PREFIXES = ("const tr=",) + ROUTE_PREFIXES + ("const AREAS=", "const ROUTE_META=", "Object.assign(ROUTE_META,", "function routeTitle(",
                                                   "function routeBridge(", "function routeIsRoot(", "function routeParent(")



LIVE_TRANSPORT_PREFIXES = ("const LIVE_WIRE_GATE_KEYS=", "const LIVE_WIRE_REASONS=",
                           "function liveWireReason(", "function decodeLiveSnapshot(")


def app_declarations(prefixes):
    """One app.js declaration per prefix, including known multiline functions."""
    found = []
    for prefix in prefixes:
        lines = [line for line in APP_LINES if line.startswith(prefix)]
        if not lines:
            raise AssertionError("declaration missing: " + prefix)
        if len(lines) != 1:
            raise AssertionError("declaration not unique: " + prefix)
        found.append(multi_line_function(prefix) if lines[0].rstrip().endswith("{")
                     and prefix.startswith(("function ", "async function ")) else lines[0])
    return "\n".join(found)


def run_app_node(prefixes, body, stubs="", asynchronous=False):
    """Run a Node body after the named declarations; stubs come before them, the body uses eq() and fills `out`.

    With asynchronous=True the body runs inside an async function and may use await.
    """
    if NODE is None:
        raise unittest.SkipTest("node is unavailable")
    report = "out.failures = failures;\nconsole.log(JSON.stringify(out));\n"
    if asynchronous:
        body = "(async () => {\n" + body + "\n})().then(() => {\n" + report + \
            "}, error => { console.error(error && error.stack || String(error)); process.exit(1); });\n"
        report = ""
    script = NODE_PRELUDE + stubs + "\n" + app_declarations(prefixes) + "\nconst out = {};\n" + body + \
        "\n" + report
    # Loaded machines may need longer: ESP_RTK_NODE_TIMEOUT (seconds) overrides the default deadline.
    deadline = float(os.environ.get("ESP_RTK_NODE_TIMEOUT", "20"))
    # stdin, not -e: the script may be longer than one command-line argument.
    run = subprocess.run([NODE, "-"], input=script, cwd=ROOT, capture_output=True, text=True, timeout=deadline)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


def source(name):
    with open(os.path.join(ROOT, "src", name), encoding="utf-8") as handle:
        return handle.read()


METHOD_PREFIXES = ("const MEASUREMENT_METHODS=", "function measurementSamples(", "function liveMethod(",
                   "function adoptMeasurementSamples(", "let methodWrite=", "async function saveMeasurementSamples(",
                   "function invalidateLive(", "function fieldSetupInternal(", "let setupRouteOwner=")


STORE_STUB = r"""
let requestSerial = 0;
// No live stream here: invalidateLive() (#27 rule R3) only raises the serial.
const liveSource = {renew() {}};
const store = {state: {live: null}, sets: 0, listeners: new Set(),
  set(patch) { this.sets += 1; Object.assign(this.state, patch); this.listeners.forEach(fn => fn(this.state)); },
  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }};
"""


TREE_STUB = r"""
const h = (tag, attrs, ...children) => ({tag, attrs: attrs || {}, dataset:{}, children: children.flat(Infinity), setAttribute(name, value) { this.attrs[name] = value; },getAttribute(name){return this.attrs[name];}, append(...nodes){this.children.push(...nodes);},prepend(...nodes){this.children.unshift(...nodes);},get classList(){return this._classList||{add:name=>this.attrs.class=((this.attrs.class||"")+" "+name).trim()};},set classList(value){this._classList=value;}});
const walk = (node, found = []) => { if (node && typeof node === "object") { found.push(node); (node.children || []).forEach(child => walk(child, found)); } return found; };
const textOf = node => walk(node).map(item => [item.attrs.text??item.attrs.textRaw, ...(item.children || []).filter(child => typeof child === "string")].filter(Boolean).join(" ")).join(" ");
const iconButton = (label, handler, kind) => h("button", {text: label, kind, handler});
"""


GATE_VALUES = r"""{required_fix: "RTK_FIXED", quality_window_samples: 5, min_satellites: 10, max_hdop: 1.5,
  max_correction_age_sec: 5, max_gst_horizontal_sigma_m: 0.05, max_gst_vertical_sigma_m: 0.1, max_horizontal_spread_m: 0.05}"""


def multi_line_function(prefix):
    """A function whose declaration spans lines (restoreSurvey): from its first line to the closing brace at column 0."""
    start = APP_JS.index("\n" + prefix) + 1
    return APP_JS[start:APP_JS.index("\n}\n", start) + 2]


def app_line(prefix):
    lines = [line for line in APP_LINES if line.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError("declaration missing or not unique: " + prefix)
    return lines[0]


REMINDER_PREFIXES = ("const tr=", "let staleSinceSeq=", "function fixIsUsable(") + ROUTE_PREFIXES + (
    "let frameReminderHidden=", "function frameReminderDismissed(", "function dismissFrameReminder(",
    "function frameReminderInfo(")


SUMMARY_PREFIXES = REMINDER_PREFIXES + ("const V2_DE=", "function localText(", "const fmt=", "const sampleLabel=",
                                        "function capacityText(", "const MEASUREMENT_METHODS=",
                                        "function measurementSamples(", "function fieldSummaryRows(")


SESSION_STUB = r"""
const sessionData = new Map();
let sessionThrows = false;
globalThis.sessionStorage = {
  getItem(key) { if (sessionThrows) throw new Error("blocked"); return sessionData.has(key) ? sessionData.get(key) : null; },
  setItem(key, value) { if (sessionThrows) throw new Error("blocked"); sessionData.set(key, String(value)); }};
"""


DEVICE_STATUS = r"""{system: {display_name: "RTK-TEST", version: "VTEST", uptime_sec: 120, reset_cause: "HARD", ip: "192.0.2.1"},
  board: {fs_total_bytes: 1000000, fs_free_bytes: 100000, wifi_rssi: -55},
  stats: {wifi_ssid_active: "Field <net>", ntrip_state: "streaming", ble_auth_failures: 1, nmea_tcp_auth_failures: 2},
  fix: {qual: 4, fix_status_text: "RTK_FIXED", sats: 17},
  rtcm: {msm: ["MSM5"], mount: "MOUNT", epoch_age_sec: 2, stale: false},
  ble: {clients: 1}, nmea_tcp: {clients: 2}, log_entries: 4}"""


TEXT_STUB = r"""
const textAll = node => walk(node).map(item => [(item.attrs || {}).text, (item.attrs || {}).textRaw].filter(value => value != null).join(" ")).join(" ");
const notices = node => walk(node).filter(item => (item.attrs || {})["data-notice"]).map(item => item.attrs["data-notice"]);
const replace = (target, ...children) => { target.children = children.flat(Infinity); };
"""


# The storage owner of plan #116 E0 (src/60-projects.js), for tests that run the real survey maintenance entries.
STORAGE_OWNER = ("function trackingWriteUncertain(", "function storageOutcome(", "let storageRun=", "function storageOperation(",
                 "function storageOperationSet(", "function storageOperationSubscribe(", "function storageOperationBlocked(",
                 "function storageOperationBegin(", "function storageOperationSent(", "function storageOperationEnd(",
                 "function storageOperationReconcile(", "function storageOperationSettled(")

LIBRARY_STUBS = TREE_STUB + TEXT_STUB + r"""
const main = {children: []};
const skeleton = () => h("skeleton", {});
const quantity = (count, one, many) => count + " " + (count === 1 ? one : many);
const fmt = (value, digits = 2) => Number(value).toFixed(digits);
const dataRow = (label, value) => h("div", {class: "data-row", "data-label": label, text: value});
const setConnection = (...args) => { connection = args; };
let connection = null;
const store = {state: {}, set(patch) { Object.assign(this.state, patch); }};
const PROJECT_READ_TIMEOUT = 20000;
const storageOperationReconcile = () => Promise.resolve();
const api = {calls: [], answer: null, json: async (path, options) => { api.calls.push([path, options && options.signal === signalSeen]); return api.answer(); }};
let signalSeen = null;
const projectCard = project => h("button", {class: "project-card", textRaw: project.name});
function createProject() {}
function restoreSurvey() {}
function compactSurvey() {}
function mountProjectDetail() { throw new Error("not a detail route"); }
let libraryRenders=[];
function renderProjectLibrary(tracking,stamp,archive) { libraryRenders.push({tracking,archive}); }
"""


LIBRARY_CACHE_PREFIXES = ("const ROUTE_CACHE_LIMIT=", "const CACHED_VIEWS=", "const routeCache=", "function cacheKey(", "function cacheGet(",
                          "function cachePut(", "async function swrMount(", "function trackingSignature(",
                          "function trackingFresh(")


LIBRARY_TRACKING = r"""{projects: [{id: "p1", name: "One"}, {id: "p2", name: "Two"}], active_project_id: "p1", storage_bytes: 2048,
  archives: [{id: "a1"}, {id: "a2"}]}"""


EXPORT_PREFIXES = ("const tr=", "const V2_DE=", "function localText(", "function projectExportFormats(",)


EXPORT_STUBS = TREE_STUB


HISTORY_PREFIXES = ("const LEAVE_QUESTION_PAUSE_MS=", "let leavingDocument=", "function leaveDocument(", "let closingSheetFromHistory=", "function pushSheetEntry(",
                    "function bindSheetHistory(", "function onSheetPopstate(", "async function requestSheetClose(")


HISTORY_STUBS = test_ui.tr_stub(text=False) + r"""
const base = "http://local.test/";
let entries = [], index = 0, backs = 0, pushes = 0, queued = 0;
const timers = [];
const setTimeout = (fn, ms) => { timers.push([fn, ms]); return timers.length; };
const overlay = {dialogs: [], querySelectorAll() { return this.dialogs.filter(dialog => dialog.open); },
  querySelector() { return this.querySelectorAll()[0] || null; }};
const copy = value => value == null ? null : JSON.parse(JSON.stringify(value));
const history = {
  get state() { return entries[index].state; },
  pushState(state, title, url) { entries.splice(index + 1); entries.push({state: copy(state), url: url || entries[index].url}); index += 1; pushes += 1; },
  replaceState(state, title, url) { entries[index] = {state: copy(state), url: url || entries[index].url}; },
  back() { backs += 1; queued += 1; }};
const location = {
  get href() { return entries[index].url; },
  get hash() { return "#" + entries[index].url.split("#")[1]; },
  set hash(value) { entries.splice(index + 1); entries.push({state: null, url: base + "#" + String(value).replace(/^#/, "")}); index += 1; onSheetPopstate(); }};
const reset = hash => { entries = [{state: null, url: base + "#" + hash}]; index = 0; backs = 0; pushes = 0; queued = 0; overlay.dialogs = []; timers.length = 0;
  ignoredSheetPops = []; sheetNavigation = null; leavingDocument = false; leaveQuestion = null; leavePause = null; pendingSheetSteps.clear();
  dirty = false; released = 0; answerQuestion = null; questions.length = 0; };
// A queued history.back() lands: one entry down from the page's entry, or where the browser put it (target).
const deliver = target => { if (!queued) { failures.push("popstate delivered without a queued history.back()"); return; } queued -= 1; index = target === undefined ? index - 1 : target; onSheetPopstate(); };
// The user presses Back: one entry down, then popstate.
const userBack = () => { index -= 1; onSheetPopstate(); };
const sheet = guard => {
  const dialog = {open: true, closes: 0, returnValue: "", handlers: [],
    addEventListener(name, fn) { if (name === "close") this.handlers.push(fn); },
    close(value) { if (!this.open) return; this.open = false; this.closes += 1; if (value !== undefined) this.returnValue = value;
      const handlers = this.handlers; this.handlers = []; handlers.forEach(fn => fn()); }};
  if (guard) dialog.closeGuard = guard;
  overlay.dialogs.push(dialog); bindSheetHistory(dialog); return dialog;
};
const tick = () => new Promise(resolve => process.nextTick(resolve));
const onSheet = () => Boolean(history.state && history.state.rtkSheet);
// The unsaved configuration form and the app's question (modal) for leaving the document: dirty is false unless a test sets it.
let dirty = false, released = 0, answerQuestion = null;
const questions = [];
const main = {querySelector: selector => selector === '.configuration-layout[data-dirty="true"]' && dirty ? {} : null};
const releaseDirtyGuard = () => { dirty = false; released += 1; };
const modal = options => { questions.push(options); return new Promise(resolve => { answerQuestion = resolve; }); };
"""


PROJECT_ACTION_STUBS = r"""
let activeController = null, renders = 0, hashes = [], modalAnswer = {name: "New"}, release = null;
const messages = [];
const MEASURE_ROUTE = "measure";
let routePath = "projects/p2";
const currentRoute = () => ({path: routePath});
const location = {set hash(value) { hashes.push(value); }};
const renderRoute = () => { renders += 1; };
const modal = async () => modalAnswer;
const trackingAction = () => new Promise(resolve => { release = resolve; });
const showSuccess = text => messages.push(["ok", text]);
const showError = error => messages.push(["critical", String(error)]);
const setConnection = () => {};
const capacityText = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const capacityNumber = value => value;
const localText = value => value;
"""


# The Kit boundary models components and native close/history/focus only. Domain actions,
# the sheet controller and the export transfer owner are the actual source declarations.
PROJECT_MENU_STUBS = PROJECT_ACTION_STUBS.replace("const modal = async () => modalAnswer;\n", "") + test_ui.tr_stub() + r"""
let leavingDocument = false, settleSheet = null, modalCalls = 0, holdModal = null;
const addEventListener = () => {}; // pagehide of a project action's page life (plan #116 E2)
const nodes = [], focused = [];
Object.defineProperty(location, "hash", {get() { return this.current; }, set(value) { this.current = value; hashes.push(value); }, configurable: true});
location.current = "#projects";
const modal = () => { modalCalls += 1; return holdModal ? new Promise(resolve => { holdModal = resolve; }) : Promise.resolve(modalAnswer); };
const descendants = root => [root, ...root.children.flatMap(descendants)];
const node = (tag, attrs = {}) => ({tag, attrs, children: [], dataset: {}, handlers: [], open: false, disabled: false,
  title: "", isConnected: true, listeners: {}, classList: {add() {}, remove() {}, toggle() {}},
  setAttribute(name, value) { this.attrs[name] = value; }, removeAttribute(name) { delete this.attrs[name]; },
  addEventListener(name, fn, capture) { if (name === "close") this.handlers.push(fn); else { const list = this.listeners[name] ||= []; capture === true ? list.unshift(fn) : list.push(fn); } },
  append(...items) { this.children.push(...items.flat(Infinity)); },
  querySelectorAll(selector) { return descendants(this).slice(1).filter(item => item.tag === selector); },
  showModal() { this.open = true; },
  close(value) { if (!this.open) return; this.open = false; this.returnValue = value; const handlers = this.handlers; this.handlers = []; handlers.forEach(fn => fn()); },
  remove() { this.isConnected = false; },
  focus() { if (!this.disabled) { focused.push(this.attrs.name || this.tag); document.activeElement = this; } },
  click() { if (this.disabled) return; let stopped = false; const event = {preventDefault() {}, stopImmediatePropagation() { stopped = true; }};
    for (const fn of this.listeners.click || []) { fn(event); if (stopped) break; } }});
const h = (tag, attrs = {}, ...children) => { const made = node(tag, attrs); made.append(...children); nodes.push(made);
  for (const [key, value] of Object.entries(attrs)) { if (key.startsWith("data-")) made.dataset[key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
    else if (key === "text" || key === "textRaw") made.textContent = value; else if (key === "hidden") made.hidden = value; }
  return made; };
const replace = (target, ...children) => { target.children = children.flat(Infinity); };
const overlay = {append(dialog) { dialog.sheetHistory = new Promise(resolve => { settleSheet = resolve; }); }};
const opener = node("button", {name: "menu"});
const document = {activeElement: opener, visibilityState: "visible", addEventListener() {}, removeEventListener() {}};
const store = {state: {tracking: {}}};
const fmt = value => String(value);
const performance = {now: () => 1000};
const navigator = {};
const setInterval = () => 1, clearInterval = () => {};
const showWarning = () => {};
const URL = {createObjectURL: () => "blob:test", revokeObjectURL() {}};
const questions = [], requests = [];
const exportCloseQuestion = (signal, kind) => { let answer; const question = {kind, dialog: {close(value) { answer(value === "confirm"); }}, answer: new Promise(resolve => { answer = resolve; })}; questions.push(question); return question; };
const api = {request(path, options) { return new Promise(resolve => { requests.push({path, options, respond(text) { resolve({status: 200, headers: {get: key => key === "Content-Type" ? "application/geo+json" : null}, arrayBuffer: async () => new TextEncoder().encode(text).buffer}); }}); }); }};
const forgetTrackingCache = () => {};
const tick = async (count = 10) => { for (let i = 0; i < count; i += 1) await new Promise(resolve => process.nextTick(resolve)); };
const component = (made, initial, render) => { let model = initial; made.kitModel = () => model; made.update = patch => { model = {...model, ...patch}; render(model); }; made.update({}); return made; };
const ui = {
  stateMark(state, options = {}) {
    const made = h("span", {class: "kit-mark"});
    return component(made, {state, ...options}, model => {
      if (options.signal?.aborted) return;
      if (!["ok", "fail", "warn", "off", "stale", "na", "busy"].includes(model.state)) throw Error("invalid state");
      made.dataset.state = model.state; made.setAttribute("aria-label", RtkI18n.t("kit.state." + model.state));
    });
  },
  button(kind, options) { const reason = h("small", {class: "kit-reason"}), made = h("button", {kind}, reason);
    component(made, options, model => { made.disabled = !!model.disabled; reason.textContent = model.disabled ? model.reason : ""; reason.hidden = !reason.textContent; });
    made.addEventListener("click", event => runButtonAction(made, () => made.kitModel().onActivate(), event)); return made; },
  // The kit row with a menu (plan #116 E1): the row link and the "…" button, whose label comes from menu.label.
  listRow(options) { const primary = h("a", {}), menuButton = options.menu ? h("button", {"aria-haspopup": "dialog"}) : null, made = h("div", {}, primary, menuButton);
    made.primary = primary; made.menuButton = menuButton; if (menuButton) menuButton.addEventListener("click", event => made.kitModel().menu.onActivate(event));
    return component(made, options, model => { if (menuButton) menuButton.setAttribute("aria-label", model.menu.label); }); },
  sectionLabel(value) { return h("h2", {class: "kit-section-label", text: value}); },
  segmented(options) { const made = h("div", {}); const buttons = options.options.map(item => { const button = h("button", {}); button.addEventListener("click", () => made.kitModel().onChange(item.value)); return button; }); made.append(...buttons);
    return component(made, options, model => model.options.forEach((item, index) => { buttons[index].disabled = !!item.disabled; })); },
  sheet(options) { const previous = document.activeElement, dialog = h("dialog", {class: "action-sheet kit-sheet " + options.className, "aria-labelledby": "kit-dialog-test"});
    const heading = h("h2", {id: "kit-dialog-test", textRaw: options.title}), cancel = iconButton("Close", () => dialog.close("cancel")); dialog.append(heading, ...options.content, cancel);
    dialog.result = new Promise(resolve => dialog.addEventListener("close", () => { Promise.resolve(dialog.sheetHistory).then(() => resolve(null)); dialog.remove();
      if (!options.signal.aborted && previous?.isConnected) previous.focus(); }));
    options.onCreate(dialog, {heading, cancel}); overlay.append(dialog); dialog.showModal(); cancel.focus(); return dialog; }
};
// One open sheet; callers settle the same history entry after its native close.
const openMenu = (project, tracking) => {
  nodes.length = 0; focused.length = 0; settleSheet = null;
  const promise = openProjectMenu(project, tracking, activeController.signal), state = {ended: false, failed: null};
  promise.then(() => { state.ended = true; }, error => { state.ended = true; state.failed = String(error); });
  const dialog = nodes.find(item => item.tag === "dialog");
  const action = key => nodes.find(item => item.dataset.projectAction === key);
  // Initial modal focus is outside the behavior under assertion.
  focused.length = 0;
  return {promise, state, dialog, action, nodes: nodes.slice()};
};
""" + multi_line_function("async function archiveProject(")


PROJECT_MENU_PREFIXES = ("function projectActionLock(", "function returnToProjects(", "function pageLife(", "async function renameProject(",
                         "async function deleteProject(", "function openProjectMenu(",
                         "const quantity=", "function frameTallyText(",
                         "const EXPORT_SHEET_GUARDS=", "let projectSheetOwner=", "function guardExportSheetClose(",
                         "async function requestSheetClose(", "async function openProjectSheet(", "function openProjectExport(",
                         ) + test_ui.EXPORT_COMPONENT_PREFIXES + test_ui.EXPORT_COMPONENT_FUNCTIONS


PROJECT_NAME_TEXT_STUBS = r"""
let activeController = new AbortController(), modalOptions = null, modalAnswer = null, renders = 0;
const messages = [], posts = [];
const h = (tag, attrs, ...children) => ({tag, attrs: attrs || {}, children, dataset: {}, classList: {add() {}, toggle() {}}, addEventListener() {},
  setAttribute(name, value) { this.attrs[name] = value; }, getAttribute(name) { return this.attrs[name]; }});
// The kit row of plan #116 E1: the "…" button's aria-label comes from menu.label; the row's other parts are inert here.
const ui = {stateMark: () => h("span"), listRow(options) { const made = h("div"), apply = model => { made.menuButton.setAttribute("aria-label", model.menu.label); };
  made.primary = h("a"); made.menuButton = h("button"); made.update = next => apply(next); apply(options); return made; }};
const text = value => value, routeHash = (name, params) => name + "/" + params.id, frameNoticeInfo = () => null;
const deviceDateText = () => "—", quantity = (count, one, many) => count + " " + (count === 1 ? one : many), localText = value => value;
const runButtonAction = () => {};
const openProjectMenu = () => {};
const modal = async options => { modalOptions = options; return modalAnswer; };
const trackingAction = async (action, fields) => { posts.push([action, fields]); return {}; };
const forgetTrackingCache = () => {};
const renderRoute = () => { renders += 1; };
const showSuccess = text => messages.push(["ok", text]);
const showError = error => messages.push(["critical", String(error)]);
"""


__all__ = [
    'APP_JS',
    'APP_LINES',
    'AREA_PREFIXES',
    'DEVICE_STATUS',
    'EXPORT_PREFIXES',
    'EXPORT_STUBS',
    'GATE_VALUES',
    'HISTORY_PREFIXES',
    'HISTORY_STUBS',
    'LIBRARY_CACHE_PREFIXES',
    'LIBRARY_STUBS',
    'LIBRARY_TRACKING',
    'METHOD_PREFIXES',
    'NODE',
    'NODE_PRELUDE',
    'PROJECT_ACTION_STUBS',
    'PROJECT_MENU_PREFIXES',
    'PROJECT_MENU_STUBS',
    'PROJECT_NAME_TEXT_STUBS',
    'REMINDER_PREFIXES',
    'ROOT',
    'ROUTE_PREFIXES',
    'SESSION_STUB',
    'STORE_STUB',
    'STORAGE_OWNER',
    'SUMMARY_PREFIXES',
    'TEXT_STUB',
    'TREE_STUB',
    'app_declarations',
    'app_line',
    'multi_line_function',
    'run_app_node',
    'source',
]


SETUP_KIT_STUB = r"""
const setupText=(key,fallback,params={})=>RtkI18n.t("setup."+key,params)=== "setup."+key?fallback:RtkI18n.t("setup."+key,params);
const fmt=value=>String(value),gateDeviationText=items=>items.map(item=>item.key).join(" · ");
const fieldSetupValues=()=>({});
const ui={sectionLabel:title=>h("h2",{text:title}),card:options=>h("section",{},...options.content),
 disclosure:options=>{const node=h("details",{title:options.title},options.content);node.open=Boolean(options.open);return node;},
 segmented:options=>{const buttons=options.options.map(option=>h("button",{text:option.label,"aria-checked":String(option.value===options.value)})),node=h("div",{},...buttons);node.columns=options.columns;node.querySelectorAll=()=>buttons;node.update=()=>{};return node;},
 listRow:options=>{const node=h(options.href?"a":"button",{text:options.title,href:options.href},h("small",{text:options.sub}),options.badge);node.querySelector=()=>({hidden:false});node.update=()=>{};return node;},
 stateMark:()=>h("span",{}),badge:(kind,text)=>h("span",{class:"kit-badge",text}),button:(kind,options)=>{const node=h("button",{text:options.label});node.update=()=>{};return node;},
 field:options=>{const input=h("input",{name:options.name,value:String(options.value??"")}),note=h("small",{text:options.help});note.dataset={};const node=h("label",{},input,note);node.input=input;node.querySelector=()=>note;return node;}
};
"""


# Kit boundary for the settings/diagnostic tree tests (navigation and display). Native Kit keyboard,
# focus, lifecycle and downloads run against the actual bundle in the 83/85 acceptance suites.
SETTINGS_KIT_STUB = r"""
function settingsNode(tag,attrs={},children=[]){
 const node=h(tag,attrs,...children);
 node.dataset=new Proxy({}, {set(_,key,value){node.attrs['data-'+key.replace(/[A-Z]/g,c=>'-'+c.toLowerCase())]=String(value);return true;}});
 node.classList={add:value=>{node.attrs.class=[node.attrs.class,value].filter(Boolean).join(' ');}};
 node.append=(...items)=>node.children.push(...items);
 return node;
}
const ui={
 card:model=>settingsNode('section',{class:'kit-card'},model.content||[]),
 callout:(kind,message)=>settingsNode('aside',{class:'kit-callout '+kind,textRaw:message}),
 sectionLabel:label=>settingsNode('h3',{textRaw:label}),
 listRow:model=>settingsNode(model.href?'a':'button',{href:model.href},[h('b',{textRaw:model.title}),h('small',{textRaw:model.sub})]),
 button:(kind,model)=>settingsNode('button',{kind,textRaw:model.label,handler:model.onActivate}),
 segmented:model=>{
  const node=settingsNode('div',{class:'kit-segmented',role:'radiogroup','aria-label':model.label});
  node.update=patch=>{Object.assign(model,patch);for(let i=0;i<model.options.length;i++)node.children[i].attrs['aria-checked']=String(model.options[i].value===model.value);};
  node.children=model.options.map(option=>settingsNode('button',{role:'radio',textRaw:option.label,'aria-checked':String(option.value===model.value),onclick:()=>{if(model.signal.aborted||model.value===option.value)return;node.update({value:option.value});model.onChange(option.value);}}));
  return node;
 }
};
"""
