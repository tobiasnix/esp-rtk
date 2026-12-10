# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for stakeout ui; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import json
import os
import re
import subprocess
import unittest
import navigation_fixtures
from navigation_fixtures import run_app_node

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


FIXTURES = os.path.join(ROOT, "tests", "fixtures")


GEOMETRY_PREFIXES = ("const tr=", "const fmt=", "function stakeoutOffsets(", "function stakeoutDistance(",
                     "const STAKEOUT_FINE_ENTER_M=", "function stakeoutViewMode(", "function stakeoutFineOffset(")


DECLARATION = re.compile(r"^(async function [A-Za-z0-9_$]+\(|function [A-Za-z0-9_$]+\(|const [A-Za-z0-9_$]+=|let [A-Za-z0-9_$]+=)")


def declared_prefixes(*names):
    """The declaration prefix of every top-level line of the named src files (one declaration per line)."""
    prefixes = []
    for name in names:
        with open(os.path.join(ROOT, "src", name), encoding="utf-8") as handle:
            for line in handle:
                match = DECLARATION.match(line)
                if match:
                    prefixes.append(match.group(1))
    return tuple(prefixes)


def import_prefixes():
    return ("const tr=", "const fmt=") + declared_prefixes("93-stakeout-guide.js", "94-stakeout-import.js")


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return json.load(handle)


def validate(package):
    """The device validator on the host: the set document, or the StakeoutError."""
    import asyncio
    import stakeout
    return asyncio.run(stakeout.validate_import(package))


def run_import(body, language="en"):
    out = run_app_node(import_prefixes(), "const fs = require('fs');\nRtkI18n.setLanguage(%s);\n" % json.dumps(language)
                       + body)
    if out["failures"]:
        raise AssertionError(out["failures"])
    return out


SAMPLE_BODY = """
const text = fs.readFileSync('tests/fixtures/stakeout_sample.geojson', 'utf8');
const file = {name: 'stakeout_sample.geojson', size: fs.statSync('tests/fixtures/stakeout_sample.geojson').size};
const preview = normalizeGeoJson(text, file);
"""


MIXED_BODY = """
const text = fs.readFileSync('tests/fixtures/stakeout_mixed.geojson', 'utf8');
const file = {name: 'stakeout_mixed.geojson', size: fs.statSync('tests/fixtures/stakeout_mixed.geojson').size};
const preview = normalizeGeoJson(text, file);
"""


def feature_collection(*features):
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


def point_feature(coordinates, properties=None):
    return {"type": "Feature", "properties": properties or {}, "geometry": {"type": "Point", "coordinates": coordinates}}


def core_prefixes(*extra):
    return ("const tr=", "const fmt=", "const MEASURE_ROUTE=", "const ROUTES=", "function routeHash(",
            "function resolveRoute(") + extra + declared_prefixes("93-stakeout-guide.js", "95-stakeout.js",
                                                                  "97-stakeout-actions.js")


def run_core(body, stubs="", extra=(), asynchronous=False, language="en"):
    out = run_app_node(core_prefixes(*extra), "RtkI18n.setLanguage(%s);\n" % json.dumps(language) + body,
                       stubs=stubs, asynchronous=asynchronous)
    if out["failures"]:
        raise AssertionError(out["failures"])
    return out


def source_text(name):
    with open(os.path.join(ROOT, "src", name), encoding="utf-8") as handle:
        return handle.read()


def sample_set_doc():
    """The set document of the golden sample package (what a download parses into, without the trailer)."""
    result = validate(fixture("stakeout_sample_package.json"))
    return {"set_id": result["set_id"], "project_id": result["project_id"], "source": result["source"],
            "parts": result["parts"], "targets": result["targets"]}


LIVE_PACKET = fixture("stakeout_live_packet.json")


def source_block(name, prefix):
    """A top-level declaration of src/<name> that may span lines: up to the next top-level line."""
    lines = source_text(name).split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith(prefix))
    end = start + 1
    while end < len(lines) and (lines[end].startswith((" ", "\t")) or lines[end] == "}"):
        end += 1
        if lines[end - 1] == "}":
            break
    return "\n".join(lines[start:end])


# #110 pill: correction age and lost age use the #111 formatters.
HEADER_PREFIXES = ("const trText=", "const decimalText=", "const formatAge=", "let csrfToken=", "let activeController=", "const LINK_SYMBOL=", "function livePollIntervalMs(",
                   "function pillState(", "function fixFreshness(", "const FIX_STALE_AFTER_MS=", "let pillEpoch=", "function pillFresh(", "function fixHistoryReset(", "function liveHoldReset(", "const liveHold=", "let holdEpoch=", "function setConnection(", "function pillGate(",
                   "let staleSinceSeq=", "function fixIsUsable(",
                   "function fixIsStale(", "function ingestFreshness(", "const LIVE_DELAYED_MS=",
                   "function noteLiveAnswer(", "function liveAgeMs(", "function liveLinkState(",
                   "function liveView(", "function currentAccuracy(", "function accuracyValue(",
                   "function previousAccuracy(", "function displayAccuracy(", "const store=")


HEADER_STUBS = r"""
const __nodes = {};
const $ = id => __nodes[id] || (__nodes[id] = {id, className: "", dataset: {}, title: "", __parts: {},
  setAttribute() {}, querySelector(selector) { return this.__parts[selector] || (this.__parts[selector] = {textContent: "", dataset: {}}); }});
const capacityEstimate = {reset() {}}, connectionBanner = () => {};
const correctionsCause = () => null, fixLabel = fix => String(fix && fix.fix_status_text), gateRows = () => [];
const routeStartupLabel = () => "", localText = text => text, updateCapacityPanel = () => {}, formatClock = s => String(s);
const currentRoute = () => ({view: "project", path: "projects/p1/stakeout", params: {id: "p1", focus: "stakeout"}}), RTCM_EPOCH_WARN_SEC = 5;
const observeCapacity = () => {}, invalidateLive = () => { ++requestSerial; };
let holdActive = false; const restartHoldActive = () => holdActive;
"""


def run_header(body, asynchronous=False):
    return run_core("const packet = %s;\n" % json.dumps(LIVE_PACKET) + body,
                    stubs=HEADER_STUBS + "\n" + source_block("30-connection.js", "function updateGlobalStatus("),
                    extra=HEADER_PREFIXES, asynchronous=asynchronous)


POLL_PRELUDE = r"""
globalThis.document = {hidden: false};
let clock = 0, nextId = 1; const timers = [];
const setTimer = (fn, ms) => { const t = {id: nextId++, fn, at: clock + ms}; timers.push(t); return t.id; };
const clearTimer = id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); };
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise(r => setImmediate(r)); };
const advance = async ms => { const end = clock + ms; for (;;) { timers.sort((a, b) => a.at - b.at || a.id - b.id);
  const t = timers[0]; if (!t || t.at > end) break; timers.shift(); clock = t.at; t.fn(); await flush(); } clock = end; await flush(); };
let open = 0, maxOpen = 0; const calls = [], accepted = [], failed = [], calmed = [];
const respond = (delay, value, error) => signal => { calls.push(clock); open++; maxOpen = Math.max(maxOpen, open);
  return new Promise((resolve, reject) => setTimer(() => { open--; if (error) reject(error); else resolve(value); }, delay)); };
const controller = new AbortController();
const makePoll = fetch => createStakeoutPoll({signal: controller.signal, fetch, now: () => clock, setTimer, clearTimer,
  accept: (p, at) => accepted.push(at), calm: (code, at) => calmed.push([code, at]), fail: error => failed.push(error.name || error.code)});
const error = (name, status, code) => Object.assign(new Error(name), {name, status, code});
"""


def run_poll(body):
    return run_header(POLL_PRELUDE + body, asynchronous=True)


def api_block():
    """The real request wrapper of src/15-store-api.js: requestAbortError and the multi-line const api={...};."""
    lines = source_text("15-store-api.js").split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("const api={"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "};")
    abort = next(line for line in lines if line.startswith("function requestAbortError("))
    return abort + "\n" + "\n".join(lines[start:end + 1])


MINI_DOM = r"""
class Node {}
class Text extends Node { constructor(value) { super(); this.data = String(value); this.parentNode = null; } get textContent() { return this.data; } }
const camel = name => name.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
class El extends Node {
  constructor(tag, ns) { super(); Object.assign(this, {tagName: tag.toUpperCase(), localName: tag, namespaceURI: ns || null, children: [], attrs: {},
    dataset: {}, listeners: {}, parentNode: null, style: {}, hidden: false, disabled: false, className: "", id: ""});
    this.classList = {add: (...n) => { const set = new Set(this.className.split(/\s+/).filter(Boolean)); n.forEach(x => set.add(x)); this.className = [...set].join(" "); },
      remove: (...n) => { this.className = this.className.split(/\s+/).filter(x => x && !n.includes(x)).join(" "); },
      toggle: (x, on) => { (on ?? !this.classList.contains(x)) ? this.classList.add(x) : this.classList.remove(x); },
      contains: x => this.className.split(/\s+/).includes(x)}; }
  append(...items) { for (const item of items.flat()) { const node = item instanceof Node ? item : new Text(item); if (node.parentNode) node.remove(); node.parentNode = this; this.children.push(node); } }
  prepend(...items) { const rest = this.children.splice(0); this.append(...items); for (const node of rest) this.children.push(node); }
  remove() { if (this.parentNode) { const list = this.parentNode.children; list.splice(list.indexOf(this), 1); this.parentNode = null; } }
  replaceChildren(...items) { for (const node of this.children) node.parentNode = null; this.children = []; this.append(...items); }
  replaceWith(node) { const list = this.parentNode.children, at = list.indexOf(this); list[at] = node; node.parentNode = this.parentNode; this.parentNode = null; }
  get textContent() { return this.children.map(node => node.textContent).join(""); }
  set textContent(value) { this.replaceChildren(new Text(value == null ? "" : value)); }
  setAttribute(key, value) { if (key.startsWith("data-")) this.dataset[camel(key.slice(5))] = String(value); else if (key === "class") this.className = String(value); else if (key === "id") this.id = String(value); else this.attrs[key] = String(value); }
  getAttribute(key) { return key.startsWith("data-") ? (this.dataset[camel(key.slice(5))] ?? null) : key === "class" ? this.className : (this.attrs[key] ?? null); }
  removeAttribute(key) { if (key.startsWith("data-")) delete this.dataset[camel(key.slice(5))]; else delete this.attrs[key]; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  removeEventListener() {}
  all() { const out = []; const walk = node => { for (const child of node.children) if (child instanceof El) { out.push(child); walk(child); } }; walk(this); return out; }
  find(test) { return this.all().filter(test); }
  matches(selector) { return selector.split(",").some(part => matchSelector(this, part.trim())); }
  querySelectorAll(selector) { return this.all().filter(el => el.matches(selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { for (let node = this; node instanceof El; node = node.parentNode) if (node.matches(selector)) return node; return null; }
  get isConnected() { return true; }
}
// Compound selectors (tag, .class, [attr], [attr="value"]) joined by descendant spaces.
const matchCompound = (el, compound) => { const parts = compound.match(/^([a-z0-9-]*)((?:[.][\w-]+|\[[^\]]+\])*)$/i); if (!parts) throw new Error("selector " + compound);
  if (parts[1] && el.localName !== parts[1]) return false;
  for (const token of parts[2].match(/[.][\w-]+|\[[^\]]+\]/g) || []) { if (token[0] === ".") { if (!el.classList.contains(token.slice(1))) return false; continue; }
    const [, name, value] = token.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/), actual = el.getAttribute(name); if (actual === null || actual === undefined || (value !== undefined && String(actual) !== value)) return false; }
  return true; };
const matchSelector = (el, selector) => { const steps = selector.split(/\s+/); if (!matchCompound(el, steps.pop())) return false;
  let node = el.parentNode; while (steps.length && node instanceof El) { if (matchCompound(node, steps[steps.length - 1])) steps.pop(); node = node.parentNode; } return !steps.length; };
globalThis.document = {hidden: false, documentElement: {}, querySelectorAll: () => [], dispatchEvent() {},
  createElement: tag => new El(tag), createElementNS: (ns, tag) => new El(tag, ns), createTextNode: value => new Text(value)};
"""


# Domain-only adapters; native Kit ownership/layout is tested by acceptance/93.
MINI_KIT = r"""
const shell = {bar:null,setActionBar(node){this.bar=node;}};
const ui = {
  button(kind,model){const node=new El("button");let value={},dead=false;node.update=next=>{value={...value,...next};if(!value.content)node.textContent=value.label;node.disabled=!!value.disabled;};node.dispose=()=>{dead=true;};node.update(model);if(model.content)node.append(model.content);node.addEventListener("click",event=>{if(!dead&&!value.signal?.aborted&&!value.disabled)return value.onActivate?.(event);});return node;},
  metric(label,value){const node=new El("div"),body=new El("b");body.dataset.value="";node.append(body);node.update=model=>{body.textContent=model.value??"—";};node.update({value});return node;},
  actionBar(layout,...buttons){const node=new El("div");node.update=model=>{const next=model.buttons||[];if(next.length!==node.children.length||next.some((item,i)=>item!==node.children[i]))node.replaceChildren(...next);};node.update({buttons});return node;},
  sheet(model){return {result:modal(model)};},confirm(model){return {result:modal({...model,fields:[]}).then(Boolean)};}
};
"""


DOM_PREFIXES = ("const V2_DE=", "function localText(", "const text=", "const raw=", "function h(", "const replace=")


MAP_PREFIXES = DOM_PREFIXES + ("function coordToDeg(", "function fixLonLat(", "const POINT_SHAPES=", "function pointShapePath(",
                               "function mapSvg(", "const quantity=")


MAP_STUBS = MINI_DOM + "const fixIsStale = () => false;\n"


GUIDE_STUBS = MAP_STUBS + MINI_KIT + r"""
const gateReasonText = code => "gate:" + code;
let routeController = new AbortController();
const PROJECT_READ_TIMEOUT = 20000, main = new El("main"), overlay = new El("div");
let overviewCalls = 0, overviewAnswer = {sets: [{set_id: "so-3a4739b9", state: "ok", targets: 12}], session: {target: null, orders: {}}};
globalThis.api = {json: async path => { if (!String(path).startsWith("/api/stakeout/progress")) overviewCalls++; await new Promise(r => setTimeout(r, 20)); return structuredClone(overviewAnswer); }};
const store = {state: {live: null}, set() {}};
const showError = () => {}, showSuccess = () => {}, iconButton = (label, fn) => { const b = new El("button"); b.textContent = label; return b; };
"""


COMMAND_HELPERS = r"""
const fail = (status, code) => Object.assign(new Error(code || "refused"), {status, code});
const timeout = () => Object.assign(new Error("Request timed out."), {name: "TimeoutError"});
const offline = () => new TypeError("Failed to fetch");
const script = answers => { const calls = [];
  return {calls, request: async payload => { calls.push(JSON.stringify(payload)); const next = answers.shift();
    if (typeof next === "function") return next(); if (next instanceof Error) throw next; return next; }}; };
const pauses = []; const sleep = async ms => { pauses.push(ms); };
const payload = {action: "confirm", project_id: "p1", tid: "so-3a4739b9/2/1", cmd: "0123456789abcdef", expect_gen: 0, mode: "verified"};
const brief = result => ({outcome: result.outcome, code: result.error ? result.error.code ?? null : null, left: result.left,
  answer: result.answer || null});
"""


ACTION_HELPERS = r"""
const feedback = [], reloads = [], modals = [];
globalThis.showFeedback = spec => { feedback.push([spec.kind, spec.text]); };
globalThis.showSuccess = text => { feedback.push(["ok", text]); };
let modalAnswer = null; globalThis.modal = async spec => { modals.push(spec.fields.map(field => [field.name, field.maxLength])); return modalAnswer; };
const fresh = {packet: {position: {lat_e8: 5100000000, lon_e8: 1000000000}, guidance: {state: "ready", reasons: []}}};
const mkView = o => { const view = {tid: "so-3a4739b9/2/1", projectId: "p1", signal: o.signal || new AbortController().signal,
  overview: o.overview || {progress: {active_tid: null, damaged_lines: 0, write_uncertain: false}},
  latest: () => o.frame === undefined ? fresh : o.frame, frameStale: () => Boolean(o.stale), ready: () => Boolean(o.ready),
  progressOf: () => ({status: o.status, mode: null, gen: o.gen === undefined ? 4 : o.gen}),
  reload: async () => { reloads.push(view.tid); }}; return view; };
const shape = nodes => [].concat(nodes || []).map(node => [node.dataset.action, node.disabled, node.textContent]);
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
"""


def run_actions(body, language="en"):
    return run_core(ACTION_HELPERS + body, stubs=MINI_DOM + MINI_KIT, extra=DOM_PREFIXES, asynchronous=True, language=language)


SAMPLE_PROGRESS_OVERVIEW = {
    "progress": {"active_tid": "so-3a4739b9/1/2", "damaged_lines": 0, "write_uncertain": False},
    "sets": [{"set_id": "so-3a4739b9", "state": "ok", "progress": {"confirmed": 1, "verified": 1, "manual": 0, "skipped": 1}}],
    "stakeout_progress": {"schema": 1, "project_id": "p1", "active_tid": "so-3a4739b9/1/2", "write_uncertain": False,
                          "orders": {}, "floors": {"so-3a4739b9": 2},
                          "counts": {"so-3a4739b9": {"confirmed": 1, "verified": 1, "manual": 0, "skipped": 1}},
                          "states": [["so-3a4739b9/1/2", "confirmed", 3, "verified", "point-1"],
                                     ["so-3a4739b9/1/3", "skipped", 2, None, None],
                                     ["so-3a4739b9/1/4", "open", 5, None, None],
                                     ["so-3a4739b9/1/5", "bogus", 2, None, None]]}}


E19_CODES = ["target_changed", "target_not_open", "target_open", "not_ready", "measurement_active", "quality_rejected",
             "point_limit_reached", "no_position", "storage_reserve", "tracking_storage_failed", "stakeout_write_uncertain",
             "invalid_request", "storage_busy", "stakeout_busy", "project_not_active", "project_changed",
             "recording_active", "target_not_found", "set_not_found", "set_damaged", "undo_candidate_changed"]


def run_context(body):
    """createStakeoutContext with the stubs of the WP3 view contract test and a fully steerable api.json."""
    return run_core("""
const waiting = []; globalThis.api = {json: path => new Promise((resolve, reject) => waiting.push({path, resolve, reject}))};
const until = async n => { for (let i = 0; i < 200 && waiting.length < n; i++) await new Promise(r => setTimeout(r, 0)); return waiting.length; };
let sets = ["so-0000000a", "so-0000000b"];
const body = () => ({sets: sets.map(id => ({set_id: id, state: "ok", targets: 1, progress: {confirmed: 0, verified: 0, manual: 0, skipped: 0}})),
  session: {target: null, orders: {}}, progress: {active_tid: null, damaged_lines: 0, write_uncertain: false}});
const list = {schema: 1, project_id: "p1", active_tid: null, write_uncertain: false, orders: {}, floors: {}, counts: {}, states: []};
const project = {id: "p1", name: "P"}, tracking = {active_project_id: "p1", projects: [project]};
const ctx = createStakeoutContext({params: {id: "p1"}}, routeController.signal, project, tracking, {kind: "overview", tid: null});
""" + body, stubs=GUIDE_STUBS.replace("const fixIsStale = () => false;\n", "") + HEADER_STUBS.replace('localText = text => text, ', "")
                    + "\n" + source_block("30-connection.js", "function updateGlobalStatus("),
                    extra=DOM_PREFIXES + tuple(p for p in HEADER_PREFIXES if p != "const store=") +
                    ("function runButtonAction(", "async function refreshSection(", "function sectionTarget("),
                    asynchronous=True)


# #113 A1: the project tab (mountProjectTargets) on the real store API (W0), the real stakeout code, a manual clock, a
# held network with a device model, window and document events, a MutationObserver on `hidden` and a kit stand-in whose
# controls answer a tap only while they are enabled and their signal lives. Synthetic data only.
TAB_WORLD = r"""
let clock = 1000, timerSeq = 0; const timers = new Map();
const setTimeout = (fn, ms) => { const id = ++timerSeq; timers.set(id, {fn, at: clock + Math.max(0, Number(ms) || 0)}); return id; };
const clearTimeout = id => { timers.delete(id); };
const setInterval = (fn, ms) => { const id = ++timerSeq; timers.set(id, {fn, at: clock + ms, every: ms}); return id; };
const clearInterval = clearTimeout;
const performance = {now: () => clock};
const settle = async (turns = 12) => { for (let i = 0; i < turns; i++) await new Promise(resolve => setImmediate(resolve)); };
const advance = async ms => { const end = clock + ms; for (;;) { let next = null;
  for (const [id, t] of timers) if (t.at <= end && (!next || t.at < next[1].at)) next = [id, t];
  if (!next) break; clock = Math.max(clock, next[1].at); if (next[1].every) next[1].at = clock + next[1].every; else timers.delete(next[0]);
  next[1].fn(); await settle(4); } clock = end; await settle(); };
// hidden is an attribute the MutationObserver of the tab sees (as in a browser: the records of one turn in one callback).
const observers = [];
class MutationObserver { constructor(fn) { this.fn = fn; } observe(node) { observers.push({node, observer: this}); }
  disconnect() { for (let i = observers.length - 1; i >= 0; i--) if (observers[i].observer === this) observers.splice(i, 1); } }
Object.defineProperty(El.prototype, "hidden", {configurable: true, get() { return Boolean(this._hidden); }, set(value) {
  const was = Boolean(this._hidden); this._hidden = Boolean(value); if (was === this._hidden) return;
  for (const entry of observers.filter(item => item.node === this && !item.queued)) { entry.queued = true;
    queueMicrotask(() => { entry.queued = false; if (observers.includes(entry)) entry.observer.fn([{type: "attributes", attributeName: "hidden"}]); }); } }});
El.prototype.insertBefore = function (node, ref) { if (node.parentNode) node.remove(); const at = ref ? this.children.indexOf(ref) : -1;
  if (at < 0) this.children.push(node); else this.children.splice(at, 0, node); node.parentNode = this; return node; };
// Window and document listeners with once and signal, dispatched as the browser does.
const listenersOf = {}, on = (bucket, type, fn, options) => { const list = bucket[type] || (bucket[type] = []), entry = {fn, once: Boolean(options && options.once)};
  if (options && options.signal) { if (options.signal.aborted) return; options.signal.addEventListener("abort", () => { const at = list.indexOf(entry); if (at >= 0) list.splice(at, 1); }, {once: true}); }
  list.push(entry); }, off = (bucket, type, fn) => { const list = bucket[type] || [], at = list.findIndex(entry => entry.fn === fn); if (at >= 0) list.splice(at, 1); };
const windowListeners = {}, documentListeners = {};
const addEventListener = (type, fn, options) => on(windowListeners, type, fn, options), removeEventListener = (type, fn) => off(windowListeners, type, fn);
const dispatch = async (bucket, type, event) => { for (const entry of [...(bucket[type] || [])]) { if (entry.once) off(bucket, type, entry.fn); entry.fn({type, ...event}); } await settle(); };
const fire = (type, event) => dispatch(windowListeners, type, event || {});
document.addEventListener = (type, fn, options) => on(documentListeners, type, fn, options);
document.removeEventListener = (type, fn) => off(documentListeners, type, fn);
const setDocumentHidden = hidden => { document.hidden = hidden; return dispatch(documentListeners, "visibilitychange", {}); };
const listening = type => (windowListeners[type] || []).length;
// The kit stand-in: a node per control with its model in `opts`; update() merges and repaints.
const kitNodes = [], confirms = [], sheets = [], messages = [];
const kitText = (kind, o) => kind === "listRow" ? [o.title, o.sub, o.status && o.status.text, o.value].filter(part => part != null && part !== "").join(" | ")
  : kind === "callout" ? o.text : String(o.label ?? o.title ?? "");
const kitNode = (kind, args) => { const o = args.find(arg => arg && typeof arg === "object" && !(arg instanceof Node) && !Array.isArray(arg)) || {};
  const n = new El(o.href ? "a" : kind === "button" ? "button" : "div"); n.kind = kind; n.dataset.kit = kind; n.opts = {...o};
  if (typeof args[0] === "string") n.opts.variant = args[0]; if (kind === "callout") n.opts.text = args[1]; if (kind === "sectionLabel") n.opts.label = args[0];
  const label = new El("span"); label.dataset.kitText = ""; n.append(label);
  const paint = () => { label.textContent = kitText(kind, n.opts); n.disabled = Boolean(n.opts.disabled); if (n.opts.href) n.setAttribute("href", n.opts.href);
    if (kind === "switchRow") n.dataset.checked = String(Boolean(n.opts.checked)); };
  n.update = model => { Object.assign(n.opts, model || {}); paint(); }; n.dispose = () => { n.disposed = true; }; paint();
  if (kind === "callout" && o.action) n.append(ui.button("secondary", {...o.action, signal: o.signal}));
  if (kind === "field") { n.input = new El("input"); n.input.name = o.name; n.input.value = o.value == null ? "" : String(o.value); n.append(n.input); }
  if (o.content && kind !== "sheet") n.append(...[o.content].flat());
  if (kind === "sheet") { const actions = new El("div"); actions.className = "sheet-actions"; actions.append(...(o.actions || [])); n.append(...(o.content || []), actions);
    n.open = true; n.close = () => { if (!n.open) return; n.open = false; for (const fn of n.listeners.close || []) fn({type: "close"}); };
    // Escape: a cancel event the sheet may prevent; otherwise it closes. The sheet closes with its signal (kit dispose).
    n.cancel = () => { let prevented = false; for (const fn of n.listeners.cancel || []) fn({type: "cancel", preventDefault() { prevented = true; }}); if (!prevented) n.close(); };
    if (o.signal) o.signal.addEventListener("abort", () => n.close(), {once: true}); if (o.onCreate) o.onCreate(n); sheets.push(n); }
  kitNodes.push(n); return n; };
const ui = new Proxy({confirm(model) { let answer; const result = new Promise(resolve => { answer = resolve; }); confirms.push({model, answer}); return {result}; }},
  {get: (target, kind) => target[kind] || ((...args) => kitNode(String(kind), args))});
// A tap as the kit delivers it: nothing for a disabled control or one whose signal ended.
const tap = (node, ...values) => { if (!node || node.opts.disabled || node.opts.signal && node.opts.signal.aborted) return null;
  if (node.kind === "switchRow") node.update({checked: values[0]}); const fn = node.opts.onActivate || node.opts.onChange; return fn ? fn(...values) : null; };
const shell = {navigations: [], navigate(hash) { this.navigations.push(hash); }};
const showSuccess = text => { messages.push(["ok", text]); }, showError = error => { messages.push(["error", error && error.message]); };
const showFeedback = spec => { messages.push([spec.kind, spec.text]); }, requestSheetClose = node => { if (node.closeGuard && node.closeGuard() !== true) return Promise.resolve(false); if (node.close) node.close(); else node.open = false; return Promise.resolve(true); };
// The device: one project p1, sets of targets near 0/0 in e8, progress rows, held writes. reads() and posts() name the requests.
const target = (set, n, name, lat) => ({tid: set + "/1/" + n, part_id: set + "/1", name, lat_e8: lat, lon_e8: 0, props: {}});
const dev = {sets: [{set_id: "so-0000000a", state: "ok", targets: 3, imported_at: 1, reference_frame: "ETRS89", source: {filename: "alpha.geojson"}}],
  docs: {"so-0000000a": {set_id: "so-0000000a", reference_frame: "ETRS89", parts: [{part_id: "so-0000000a/1", name: "Part A"}],
    targets: [target("so-0000000a", 1, "T1", 100000), target("so-0000000a", 2, "T2", 200000), target("so-0000000a", 3, "T3", 300000)]}},
  states: [], orders: {}, settings: {tolerance_m: 0.05, fine_radius_m: 5}, progressFails: false, failSets: new Set(), hold: new Set(), fixSeq: 10,
  position: {lat_e8: 0, lon_e8: 0}, live: true};
const countsOf = setId => { const out = {confirmed: 0, skipped: 0, verified: 0, manual: 0};
  for (const row of dev.states) if (row[0].startsWith(setId + "/")) { if (row[1] === "confirmed") { out.confirmed++; out[row[3]]++; } if (row[1] === "skipped") out.skipped++; } return out; };
const addSet = (setId, frame, names) => { dev.sets.push({set_id: setId, state: "ok", targets: names.length, imported_at: 1, reference_frame: frame, source: {filename: setId + ".geojson"}});
  dev.docs[setId] = {set_id: setId, reference_frame: frame, parts: [{part_id: setId + "/1", name: "Part"}], targets: names.map((name, i) => target(setId, i + 1, name, (i + 1) * 100000))}; };
const overviewBody = () => ({sets: dev.sets.map(set => ({...set, progress: dev.noSetProgress ? null : countsOf(set.set_id)})), session: {target: dev.session ? {tid: dev.session} : null, orders: dev.orders},
  progress: {active_tid: null, damaged_lines: 0, write_uncertain: false}, settings: dev.settings});
const progressBody = () => ({schema: 1, project_id: "p1", active_tid: null, write_uncertain: false, orders: dev.orders, floors: {},
  counts: Object.fromEntries(dev.sets.map(set => [set.set_id, countsOf(set.set_id)])), states: dev.states});
const packet = () => ({...LIVE_TAB_PACKET, fix_seq: dev.fixSeq++, target: null, position: {...LIVE_TAB_PACKET.position, ...dev.position}});
const deviceAnswer = entry => { const url = new URL("http://local.test" + entry.path), q = url.searchParams;
  if (entry.method !== "GET") return dev.autoWrite ? dev.autoWrite(entry) : undefined;
  if ([...dev.hold].some(prefix => entry.path.startsWith(prefix))) return undefined;
  if (dev.read) { const own = dev.read(url); if (own) return own; }
  if (url.pathname === "/api/session") return [200, {csrf_token: "synthetic-token"}];
  if (url.pathname === "/api/stakeout/live") return dev.live ? [200, packet()] : undefined;
  if (url.pathname === "/api/stakeout/progress") return dev.progressFails ? [503, {error: "unavailable"}] : [200, progressBody()];
  if (url.pathname === "/api/stakeout/settings") return [200, {values: dev.settings, defaults: {tolerance_m: 0.05, fine_radius_m: 5}}];
  if (url.pathname === "/api/stakeout" && q.get("set_id")) return dev.failSets.has(q.get("set_id")) ? [503, {error: "unavailable"}] : [200, dev.docs[q.get("set_id")]];
  if (url.pathname === "/api/stakeout") return dev.overviewAnswers && dev.overviewAnswers.length ? dev.overviewAnswers.shift() : [200, overviewBody()];
  return [404, {error: "not_found"}]; };
const requests = [];
const respond = (status, payload) => ({ok: status >= 200 && status < 300, status, body: null, json: async () => JSON.parse(JSON.stringify(payload)),
  text: async () => JSON.stringify(payload), blob: async () => null, arrayBuffer: async () => null});
globalThis.fetch = (path, options = {}) => { const entry = {path, method: options.method || "GET", body: options.body ? JSON.parse(options.body) : null, at: clock};
  requests.push(entry); return new Promise((resolve, reject) => { entry.answer = (status, payload) => resolve(respond(status, payload)); entry.answerWith = response => resolve(response);
    entry.fail = error => reject(error); if (options.signal) options.signal.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), {name: "AbortError"})), {once: true});
    const answer = deviceAnswer(entry); if (answer) Promise.resolve().then(() => entry.answer(answer[0], answer[1])); }); };
const reads = prefix => requests.filter(entry => entry.method === "GET" && entry.path.startsWith(prefix));
const overviewReads = () => reads("/api/stakeout?").filter(entry => !entry.path.includes("set_id=")).length;
const posts = action => requests.filter(entry => entry.method === "POST" && entry.body && entry.body.action === action);
// The project page as the tab sees it: its signal, the panel the tab bar shows or hides, the tracking answer.
let page = new AbortController();
const host = new El("section"), tracking = {active_project_id: "p1", projects: [{id: "p1", name: "Synthetic project"}]}, project = {id: "p1", name: "Synthetic project"};
const q = selector => host.querySelector(selector), qa = selector => host.querySelectorAll(selector);
const kitOf = kind => kitNodes.filter(node => node.kind === kind && node.isAttached());
El.prototype.isAttached = function () { for (let node = this; node; node = node.parentNode) if (node === host) return true; return false; };
const lead = () => host.querySelector('[data-action="guide"]'), rows = () => host.querySelectorAll("[data-tid]");
const rowText = node => node.querySelector("[data-kit-text]").textContent, label = node => node.querySelector("[data-kit-text]").textContent;
const fresh = async (options = {}) => { page.abort(); page = new AbortController(); return mount(options); };
const setCard = () => kitOf("disclosure")[0], setSwitch = () => kitOf("switchRow")[0], setError = () => q("[data-set-error]");
const removeButton = () => setCard().querySelectorAll("button").find(node => node.opts.variant === "danger");
const toleranceButton = () => kitOf("button").find(node => node.opts.variant === "text");
const holdToken = () => { csrfToken = null; dev.hold.add("/api/session"); }, releaseToken = async () => { dev.hold.delete("/api/session");
  for (const entry of reads("/api/session")) entry.answer(200, {csrf_token: "synthetic-token"}); await settle(); };
let mounted = null;
const mount = async (options = {}) => { host.hidden = Boolean(options.hidden); mounted = mountProjectTargets(host, project, options.tracking || tracking, page.signal); await settle(); };
"""


def run_tab(body):
    """mountProjectTargets in TAB_WORLD; the body fills `out` (see TAB_WORLD for the helpers)."""
    return run_core(body,
                    stubs=MINI_DOM + "const LIVE_TAB_PACKET = %s;\n" % json.dumps(LIVE_PACKET) + TAB_WORLD
                    + "const PROJECT_READ_TIMEOUT = 20000, main = new El(\"main\"), overlay = new El(\"div\");\n"
                    + HEADER_STUBS.replace('localText = text => text, ', "") + "\n"
                    + source_block("30-connection.js", "function updateGlobalStatus(") + "\n"
                    + "const signInRedirect = () => {};\n" + api_block(),
                    extra=DOM_PREFIXES + HEADER_PREFIXES,
                    asynchronous=True)


# #113 A2: the import run (and, from A2.2, the import sheet) in TAB_WORLD with the real import code of src/94. Synthetic
# GeoJSON files: geo(n) points, precise=true with nine decimals; file(name, text) as the browser hands it over.
IMPORT_WORLD = r"""
const geo = (n, precise) => JSON.stringify({type: "FeatureCollection", features: Array.from({length: n}, (_, i) => ({type: "Feature",
  properties: {name: "T" + i}, geometry: {type: "Point", coordinates: precise ? [0.123456789 + i * 1e-9, 0.987654321 - i * 3e-9] : [i * 1e-5, i * 2e-5]}}))});
const file = (name, text) => ({name, size: text.length, text: async () => text});
const at_once = () => Promise.resolve();
const importPosts = () => requests.filter(entry => entry.method === "POST" && entry.path === "/api/stakeout/import");
const importedMessages = () => messages.filter(item => item[0] === "ok" && item[1] === tr("stakeout.import_done", "")).length;
let ctx = null, run = null;
// A2.2: every import run the sheet creates; the sheet opened from the tab with its zone, submit and frame fields.
const runs = [], realImportRun = stakeoutImportRun;
stakeoutImportRun = parent => { const made = realImportRun(parent); runs.push(made); return made; };
const importMore = () => kitOf("button").find(node => node.opts.label === tr("stakeout.list.import_more", ""));
const sheetParts = sheet => ({sheet, zone: sheet.find(node => node.kind === "dropZone")[0], submit: sheet.find(node => node.dataset.action === "submit")[0],
  fields: () => sheet.find(node => node.kind === "field"), slot: sheet.find(node => node.dataset.part === "preview")[0]});
const openSheet = async () => { tap(importMore()); await settle(); return sheetParts(sheets[sheets.length - 1]); };
// A file as the kit's zone hands it over: nothing while the zone is locked or its signal ended.
const drop = (zone, chosen) => zone.opts.disabled || zone.opts.signal && zone.opts.signal.aborted ? null : zone.opts.onFile(chosen);
// Lets a file choice settle on the manual clock (the normalization yields through setTimeout 0 after the file is read).
const until = async promise => { let done = false; Promise.resolve(promise).then(() => { done = true; }, () => { done = true; });
  for (let k = 0; !done && k < 200; k++) await advance(1); return promise; };
const choose = (zone, chosen) => until(drop(zone, chosen));
const openRun = async () => { ctx = createStakeoutContext(null, page.signal, project, tracking, {kind: "targets"}); await ctx.refreshOverview(); await settle();
  run = stakeoutImportRun(page.signal); };
"""


# The import world reads the real route of location.hash (the bookmark projects/:id/import); replaceState is recorded.
HEADER_ROUTE = 'const currentRoute = () => ({view: "project", path: "projects/p1/stakeout", params: {id: "p1", focus: "stakeout"}}), '
ROUTE_EXTRA = ("const BRIDGES=", "function bridgeRow(", "const currentRoute=")
ROUTE_WORLD = r"""
globalThis.location = {hash: "#projects/p1/stakeout", pathname: "/", search: ""};
const historyLog = [];
globalThis.history = {state: null, length: 1, replaceState(state, title, url) { this.state = state; historyLog.push(url); location.hash = url.slice(url.indexOf("#")); }};
"""


def run_import_tab(body):
    """The import code of src/94 together with TAB_WORLD (run_tab) and IMPORT_WORLD; the body fills `out`.

    The script goes to Node on stdin: with src/94 it is longer than one command-line argument may be.
    """
    if navigation_fixtures.NODE is None:
        raise unittest.SkipTest("node is unavailable")
    prefixes = core_prefixes(*(DOM_PREFIXES + HEADER_PREFIXES + ROUTE_EXTRA + ("function frameSuggestionCurrent(",)
                               + declared_prefixes("94-stakeout-import.js")))
    stubs = (MINI_DOM + "const LIVE_TAB_PACKET = %s;\n" % json.dumps(LIVE_PACKET) + TAB_WORLD + ROUTE_WORLD
             + "const PROJECT_READ_TIMEOUT = 20000, main = new El(\"main\"), overlay = new El(\"div\");\n"
             + HEADER_STUBS.replace('localText = text => text, ', "").replace(HEADER_ROUTE, "const ") + "\n"
             + source_block("30-connection.js", "function updateGlobalStatus(") + "\n"
             + "const signInRedirect = () => {};\n" + api_block())
    script = (navigation_fixtures.NODE_PRELUDE + stubs + "\n" + navigation_fixtures.app_declarations(prefixes)
              + "\nconst out = {};\n(async () => {\nRtkI18n.setLanguage(\"en\");\n" + IMPORT_WORLD + body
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


__all__ = [
    'ACTION_HELPERS',
    'COMMAND_HELPERS',
    'DECLARATION',
    'DOM_PREFIXES',
    'E19_CODES',
    'FIXTURES',
    'GEOMETRY_PREFIXES',
    'GUIDE_STUBS',
    'HEADER_PREFIXES',
    'HEADER_STUBS',
    'IMPORT_WORLD',
    'LIVE_PACKET',
    'MAP_PREFIXES',
    'MAP_STUBS',
    'MINI_DOM',
    'MIXED_BODY',
    'POLL_PRELUDE',
    'ROOT',
    'SAMPLE_BODY',
    'SAMPLE_PROGRESS_OVERVIEW',
    'TAB_WORLD',
    'api_block',
    'core_prefixes',
    'declared_prefixes',
    'feature_collection',
    'fixture',
    'import_prefixes',
    'point_feature',
    'run_actions',
    'run_context',
    'run_core',
    'run_header',
    'run_import',
    'run_import_tab',
    'run_poll',
    'run_tab',
    'sample_set_doc',
    'source_block',
    'source_text',
    'validate',
]
