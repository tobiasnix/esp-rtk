# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for ui; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import functools
import json
import os
import re
import subprocess
import unittest
from unittest import mock
from support import web
from app_source import APP_JS_TEXT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# The bundle before the build's indent strip; tests/app_source.py says why that is the shipped program.
APP_JS = APP_JS_TEXT


with open(os.path.join(ROOT, "app.css"), encoding="utf-8") as source:
    APP_CSS = source.read()


with open(os.path.join(ROOT, "i18n.js"), encoding="utf-8") as source:
    I18N_JS = source.read()


# The stylesheet sources in build order; their comments do not reach app.css (Z1c).
STYLE_SOURCES = ""
for _name in sorted(os.listdir(os.path.join(ROOT, "styles"))):
    if _name.endswith(".css"):
        with open(os.path.join(ROOT, "styles", _name), encoding="utf-8") as source:
            STYLE_SOURCES += source.read()


def css_section(marker, start=0):
    """Index in APP_CSS where the source section headed by the comment starting with marker begins.

    The build drops whole-line comments, so the section begins with the first rule line
    after the comment; that line must occur exactly once in app.css. start is a position
    in STYLE_SOURCES from which the marker is searched.
    """
    at = STYLE_SOURCES.index(marker, start)
    rest = STYLE_SOURCES[STYLE_SOURCES.index("*/", at) + 2:]
    line = next(line for line in rest.split("\n") if line.strip() and not line.lstrip().startswith("/*"))
    assert APP_CSS.count(line) == 1, (marker, line)
    return APP_CSS.index(line)


def dictionary_texts(key):
    """The source texts of a dictionary key in i18n.js, English first.

    A key of the core table is one row "key": [English, German] (Z1c); every other
    key has one "key": "text" pair per language. An absent key gives [].
    """
    string = r'"((?:[^"\\]|\\.)*)"'
    rows = re.findall(r'^"%s": \[%s, %s\],?$' % (re.escape(key), string, string), I18N_JS, re.M)
    pairs = re.findall(r'"%s": %s' % (re.escape(key), string), I18N_JS)
    if rows:
        assert len(rows) == 1 and not pairs, key
        return [json.loads('"%s"' % text) for text in rows[0]]
    return [json.loads('"%s"' % text) for text in pairs]


# Z1d: the build drops the English fallback of tr("key","English"), so code cut out of app.js needs the
# dictionary. DICTIONARY_PRELUDE loads the real i18n.js (RtkI18n); TR_STUB stands in for tr/trText where a
# harness must not load it: the EN dictionary text with values HTML-escaped like RtkI18n.t for tr and
# raw for trText; a key without text gives the fallback (unfilled, as today), a missing fallback the key.
DICTIONARY_PRELUDE = "globalThis.RtkI18n = require(%s);\n" % json.dumps(os.path.join(ROOT, "i18n.js"))


@functools.lru_cache(maxsize=None)
def tr_stub(language="en", text=True):
    """JavaScript defining const tr (and const trText unless text=False); see tests/acceptance/lib/tr-stub.js."""
    script = "process.stdout.write(require(%s).trStub(%s,{language:%s,text:%s}))" % (
        json.dumps(os.path.join(ROOT, "tests", "acceptance", "lib", "tr-stub.js")), json.dumps(ROOT),
        json.dumps(language), "true" if text else "false")
    return subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout


NODE = next((name for name in ("node", "nodejs")
             if subprocess.run(["sh", "-c", "command -v %s" % name],
                               capture_output=True).returncode == 0), None)


GATE_DECLARATION_PREFIXES = (
    "const tr=", "const fmt=", "const fixLabel=", "const quantity=", "let staleSinceSeq=",
    "const RTCM_EPOCH_WARN_SEC=", "const GATE_ROW_IDS=", "const GATE_REASON_ROW=",
    "function currentAccuracy(", "function accuracyValue(", "function previousAccuracy(",
    "const ACCURACY_PREVIOUS_LATE_MS=", "function previousAccuracyExplicit(", "function liveAgeMs(", "function displayAccuracy(", "function fixIsUsable(", "function fixIsStale(",
    "function staleText(", "function requiredFixName(", "function correctionLinkState(",
    "function gstStateText(", "function gateReasonText(", "function gateRows(",
    "function gateHeadline(",
    # gateRows reads the corrections cause (#30), so its helpers are part of every gate run.
    "const HELP_ROUTES=", "function wifiErrorText(", "function ntripErrorText(", "function correctionsCause(")


GATE_CODE_ROWS = {
    "rtk_fixed_required": "fix", "required_fix_not_met": "fix", "not_all_samples_rtk_fixed": "fix",
    "corrections_too_old": "corrections",
    "gst_horizontal_error_too_high": "accuracy", "gst_vertical_error_too_high": "accuracy",
    "horizontal_spread_too_high": "accuracy",
    "too_few_satellites": "satellites", "hdop_too_high": "satellites",
    "gst_required": "gst", "not_all_samples_have_gst": "gst",
    "no_position": "position", "altitude_required": "position"}


GATE_NODE_PRELUDE = r"""
globalThis.RtkI18n = require(process.cwd() + "/i18n.js");
const g = new Function('"use strict";const localText=value=>value;' + process.argv[1] +
  "\nreturn {gateRows, gateHeadline, gateReasonText, gstStateText, correctionLinkState, displayAccuracy, GATE_ROW_IDS, GATE_REASON_ROW" +
  (process.argv[2] ? ", " + process.argv[2] : "") + "};")();
const dict = RtkI18n.dictionaries;
const failures = [];
const eq = (name, actual, expected) => {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    failures.push(name + ": got " + JSON.stringify(actual) + " expected " + JSON.stringify(expected));
};
const fill = (template, params) => Object.keys(params || {}).reduce(
  (text, key) => text.split("{" + key + "}").join(params[key]), template);
const limits = {fix_quality: "RTK_FIXED", min_satellites: 10, max_hdop: 1.5, max_correction_age_sec: 5,
  max_gst_horizontal_sigma_m: 0.035, max_gst_vertical_sigma_m: 0.04, max_horizontal_spread_m: 0.03};
const fix = {qual: 1, sats: 7, hdop: 2.25, lat: 50, lon: 8, alt: 100, correction_age_sec: 12, fix_seq: 3,
  stale: false, receiver_accuracy: {horizontal_sigma_m: 0.0512, altitude_sigma_m: 0.0834}};
const baseLive = {current_fix: fix, gnss_accuracy: {state: "requested", attempts: 3},
  rtcm: {epoch_age_sec: 1, arrival_age_sec: 0.2, stale: false}, network: {ntrip_state: "streaming"}};
const withVerdict = (verdict, extra) => Object.assign({}, baseLive, {current_quality: verdict}, extra || {});
const reasonLive = (reasons, extra) => withVerdict({accepted: reasons.length === 0, reasons, limits}, extra);
"""


def gate_declarations(extra_prefixes=()):
    """The single-line gate helpers of app.js, joined for a Node run (each prefix must be unique)."""
    found = []
    for prefix in GATE_DECLARATION_PREFIXES + tuple(p for p in extra_prefixes if p not in GATE_DECLARATION_PREFIXES):
        lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
        if len(lines) != 1:
            raise AssertionError("%s must be one single-line declaration" % prefix)
        if prefix == "function whyNotSteps(":
            start = APP_JS.index("\n" + prefix) + 1
            found.append(APP_JS[start:APP_JS.index("\n}\n", start) + 2])
        else:
            found.append(lines[0])
    return "\n".join(found)


def run_gate_node(body, extra_prefixes=(), extra_exports=()):
    """Run a Node body after the gate prelude; the body assigns to `out` and uses eq() for expectations.

    extra_prefixes add single-line app.js declarations, extra_exports add their names to the object `g`."""
    script = GATE_NODE_PRELUDE + "const out = {};\n" + body + \
        "\nout.failures = failures;\nconsole.log(JSON.stringify(out));\n"
    run = subprocess.run([NODE, "-e", script, gate_declarations(extra_prefixes), ", ".join(extra_exports)], cwd=ROOT,
                         capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


FRESHNESS_DECLARATION_PREFIXES = (
    "const tr=", "const fmt=", "let staleSinceSeq=", "const LIVE_DELAYED_MS=", "function noteLiveAnswer(",
    "function noteLiveAttempt(", "function liveAgeMs(", "function liveLinkState(", "function liveView(",
    "const LINK_SYMBOL=", "function livePollIntervalMs(", "function pillState(", "function fixFreshness(", "const FIX_STALE_AFTER_MS=", "let pillEpoch=", "function pillFresh(", "function freshnessText(",
    "function liveLostText(", "function heroAnnouncementKey(", "function announcementDecision(",
    "function announcementQuiet(", "let announcedKey=", "function flushAnnouncement(",
    "function quietAnnouncements(", "const MEASURE_ROUTE=")


FRESHNESS_NODE_PRELUDE = r"""
"use strict";
globalThis.RtkI18n = require(process.cwd() + "/i18n.js");
const localText = value => value;
const dict = RtkI18n.dictionaries;
const failures = [];
const eq = (name, actual, expected) => {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    failures.push(name + ": got " + JSON.stringify(actual) + " expected " + JSON.stringify(expected));
};
let route = "measure";
const currentRoute = () => ({path: route});
const announcer = {textContent: ""};
const $ = id => id === "rtk-announcer" ? announcer : null;
"""


def freshness_declarations(extra_prefixes=()):
    """The single-line freshness helpers of app.js, joined for a Node run (each prefix must be unique)."""
    found = []
    for prefix in FRESHNESS_DECLARATION_PREFIXES + tuple(extra_prefixes):
        lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
        if len(lines) != 1:
            raise AssertionError("%s must be one single-line declaration" % prefix)
        found.append(lines[0])
    return "\n".join(found)


def run_freshness_node(body, extra_prefixes=(), stubs=""):
    """Run a Node body after the freshness helpers; stubs come before the declarations, the body uses eq()."""
    script = FRESHNESS_NODE_PRELUDE + stubs + "\n" + freshness_declarations(extra_prefixes) + \
        "\nconst out = {};\n" + body + "\nout.failures = failures;\nconsole.log(JSON.stringify(out));\n"
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


FEEDBACK_DECLARATION_PREFIXES = (
    "const tr=", "const V2_DE=", "function localText(", "const FEEDBACK_RANK=", "function feedbackUpsert(",
    "function feedbackVisible(", "function feedbackNextExpiry(")


FEEDBACK_NODE_PRELUDE = r"""
"use strict";
globalThis.RtkI18n = require(process.cwd() + "/i18n.js");
const dict = RtkI18n.dictionaries;
const failures = [];
const eq = (name, actual, expected) => {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    failures.push(name + ": got " + JSON.stringify(actual) + " expected " + JSON.stringify(expected));
};
"""


def feedback_declarations(extra_prefixes=()):
    """The single-line feedback helpers of app.js, joined for a Node run (each prefix must be unique)."""
    found = []
    for prefix in FEEDBACK_DECLARATION_PREFIXES + tuple(extra_prefixes):
        lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
        if len(lines) != 1:
            raise AssertionError("%s must be one single-line declaration" % prefix)
        found.append(lines[0])
    return "\n".join(found)


def run_feedback_node(body, extra_prefixes=(), stubs=""):
    """Run an (async) Node body after the feedback helpers; stubs come before the declarations, the body uses eq()."""
    script = FEEDBACK_NODE_PRELUDE + stubs + "\n" + feedback_declarations(extra_prefixes) + \
        "\nconst out = {};\n(async () => {\n" + body + \
        "\n})().then(() => { out.failures = failures; console.log(JSON.stringify(out)); }," \
        " error => { console.error(error); process.exitCode = 1; });\n"
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


class PageFixture(unittest.TestCase):
    def rejection_bodies(self):
        """Real 400 answers of both rejection sites: Tracker._measurement and MeasurementSession._collect_samples."""
        import http_fixtures as test_http
        import measurement_fixtures as test_measurement
        from fakes import FIX
        helper = test_http.MeasurementEndpointsFixture("runTest")
        self.addCleanup(helper.doCleanups)
        tracker = helper.real_tracker()
        tracker.start_line("L1", 0, None, dict(FIX), "survey")
        bodies = {}
        with mock.patch.object(web.measurement_session, "collect",
                               mock.AsyncMock(return_value=dict(FIX, lat_e8=None, lon_e8=None))):
            status, bodies["tracker"] = helper.post_real(tracker, {"action": "add_vertex"})
        self.assertIn(b"400 Bad Request", status)
        session = test_measurement.MeasurementSession(test_measurement.FakeReceiver(last_fix=dict(
            test_measurement.GGA, utc="1", lat_e8=None, lon_e8=None,
            receiver_accuracy=dict(test_measurement.GST))))
        with mock.patch.object(web.measurement_session, "collect", session.collect), \
                test_measurement.fake_clock(100_000):
            status, bodies["session"] = helper.post_real(tracker, {"action": "add_vertex", "samples": 2})
        self.assertIn(b"400 Bad Request", status)
        return bodies
    def block_of(self, prefix):
        """A top-level declaration up to the next top-level line (multi-line functions end with their `}` line)."""
        lines = APP_JS.split("\n")
        starts = [index for index, line in enumerate(lines) if line.startswith(prefix)]
        self.assertEqual(len(starts), 1, prefix)
        block = [lines[starts[0]]]
        for line in lines[starts[0] + 1:]:
            if not line.startswith((" ", "}")):
                break
            block.append(line)
            if line.startswith("}"):
                break
        return "\n".join(block)
    def line_of(self, prefix):
        lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
        self.assertEqual(len(lines), 1, "%s must be one single-line declaration" % prefix)
        return lines[0]
    def i18n_json(self, expression):
        script = "console.log(JSON.stringify(require('./i18n.js').%s));" % expression
        return json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                         check=True, cwd=ROOT).stdout)
    CAUSE_PREFIXES = ("const HELP_ROUTES=", "function wifiErrorText(", "function ntripErrorText(", "function correctionsCause(")
    CAUSE_EXPORTS = ("HELP_ROUTES", "wifiErrorText", "ntripErrorText", "correctionsCause")
    WHY_PREFIXES = CAUSE_PREFIXES + (
        "const whyText=", "const trText=",
        "const WHY_STEPS=", "const WHY_ROW_STEP=", "function whyNotSteps(", "function whyNotCause(",
        "function freshnessText(", "function liveLostText(", "const LIVE_DELAYED_MS=")
    WHY_EXPORTS = ("WHY_STEPS", "WHY_ROW_STEP", "GATE_ROW_IDS", "gateRows", "whyNotSteps", "whyNotCause",
                   "correctionsCause", "wifiErrorText", "HELP_ROUTES")


SUGGESTION_PREFIXES = (
    "const tr=", "const trText=", "const setupText=", "function setupCard(", "function fieldSetupValues(",
    "function fieldSetupDirty(", "function fieldSetupBaseline(", "function setupValidation(", "function setupValidate(", "const V2_DE=", "function localText(", "function capacityText(", "const replace=",
    "let frameSuggestionHidden=", "function frameSuggestionSignature(", "function frameSuggestionDismissed(",
    "function dismissFrameSuggestion(", "function frameSuggestionCurrent(", "function frameSuggestionInfo(",
    "function frameSuggestionFor(", "function frameSuggestionKey(", "let frameAdoptPending=",
    "let fieldSetupSaving=", "function fieldSetupWriteStart(", "function fieldSetupWriteEnd(", "function fieldSetupWriting(", "function fieldSetupChangedCount(", "function syncSaveBar(", "function syncSaveLock(", "function syncFieldSetupLock(",
    "async function saveFieldSetup(",
    "function frameEpochText(", "function frameServiceName(", "function frameDiffersText(",
    "function frameSuggestionBox(", "function syncFrameSlot(",
    "function adoptFrameValues(", "function invalidateLive(", "async function adoptFrameSuggestion(", "function sectionTarget(",
    "function fieldSetupCard(", "function setupHelp(", "const CONFIG_ROUTE=")


SUGGESTION_STUBS = r"""
const matchesSelector = (node, selector) => {
  const parts = /^(\w+)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/.exec(selector);
  if (selector.startsWith("#")) return node.attrs.id === selector.slice(1);
  if (selector.startsWith(".")) return String(node.attrs.class || "").split(" ").includes(selector.slice(1));
  if (!parts) throw new Error("selector not supported: " + selector);
  return (!parts[1] || node.tag === parts[1]) && (!parts[2] || (parts[3] === undefined ? parts[2] in node.attrs : node.attrs[parts[2]] === parts[3]));
};
class El {
  constructor(tag, attrs, children) { this.tag = tag; this.attrs = attrs; this.children = children; this.dataset = new Proxy({}, {get: (_, key) => this.attrs["data-"+key.replace(/[A-Z]/g,c=>"-"+c.toLowerCase())], set: (_, key, value) => { this.attrs["data-"+key.replace(/[A-Z]/g,c=>"-"+c.toLowerCase())]=value; return true; }}); this.isConnected = true; this.disabled = false; this.value = attrs.value; }
  get classList() { return {add: name => { this.attrs.class = ((this.attrs.class || "") + " " + name).trim(); }}; }
  get id() { return this.attrs.id; }
  set id(value) { this.attrs.id = value; }
  append(...items) { this.children.push(...items.flat(Infinity)); }
  prepend(...items) { this.children.unshift(...items.flat(Infinity)); }
  addEventListener() {}
  replaceChildren(...items) { this.children = items.flat(Infinity); }
  setAttribute(name, value) { this.attrs[name] = value; }
  removeAttribute(name) { delete this.attrs[name]; }
  get name() { return this.attrs.name; }
  focus() { this.focused = true; }
  all(found = []) { found.push(this); this.children.forEach(child => child instanceof El && child.all(found)); return found; }
  querySelector(selector) { return this.all().slice(1).find(node => matchesSelector(node, selector)) || null; }
  querySelectorAll(selector) { return this.all().slice(1).filter(node => matchesSelector(node, selector)); }
  text() { return [this.attrs.textRaw != null ? String(this.attrs.textRaw) : this.attrs.text != null ? localText(this.attrs.text) : "",
    ...this.children.map(child => child instanceof El ? child.text() : String(child))].filter(Boolean).join(" "); }
}
const h = (tag, attrs, ...children) => new El(tag, Object.assign({}, attrs), children.flat(Infinity));
const iconButton = (label, handler, kind) => { const button = h("button", {text: label, kind});
  button.click = () => button.disabled ? undefined : handler(); return button; };
let requestSerial = 0, activeController = new AbortController();
// No live stream here: invalidateLive() (#27 rule R3) only raises the serial.
const liveSource = {renew() {}};
const store = {state: {live: null}, sets: 0, listeners: new Set(),
  set(patch) { this.sets += 1; Object.assign(this.state, patch); this.listeners.forEach(fn => fn(this.state)); },
  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }};
const main = new El("main", {}, []);
const puts = [], successes = [], errors = [];
let hold = null, answer = null;
const api = {put: (path, body) => { puts.push([path, body]); return hold || Promise.resolve(answer(body)); }};
const showSuccess = message => successes.push(message), showError = error => errors.push(error.message);
// What mountFieldSetup reads besides the field setup card: the other cards are plain sections (no rule command runs).
let loadedSetup = null, gateMount = null;
const mountGateRead = () => async () => ({gate: await api.json(), valid: () => true});
const methodCard = () => h("section", {"data-card": "method"}), gateCard = () => h("section", {"data-card": "gate"});
const skeleton = () => h("div", {}), setConnection = () => {};
api.json = async path => path === "/api/field-setup" ? loadedSetup : ({values: {quality_window_samples: 5}});
const shown = (card = main) => card.querySelector('[data-slot="frame-suggestion"]');
const buttons = card => shown(card).querySelectorAll("button");
const suggestion = (state, frame, epoch, anchor) => ({reference_frame: frame, reference_frame_epoch: epoch, anchor: anchor || null, state});
const setup = (values, extra) => Object.assign({values: Object.assign({antenna_height_m: 1.8, reference_frame: "", reference_frame_epoch: ""}, values), defaults: {}}, extra);
const freshCard = card => { if(card.setupSave)card.append(card.setupSave);main.replaceChildren(card); activeController = new AbortController(); return card; };

const ui={
 card:({content})=>h("section",{class:"kit-card"},content),sectionLabel:title=>h("h2",{text:title}),
 field:options=>{const input=h("input",{name:options.name,value:String(options.value??""),type:options.type}),note=h("small",{id:options.name+"-help",text:options.help}),node=h("label",{class:"kit-field"},h("span",{text:options.label}),input,note);node.input=input;node.update=()=>{};return node;},
 button:(kind,options)=>{const node=iconButton(options.label,options.onActivate,kind);node.update=patch=>{Object.assign(options,patch);node.disabled=!!options.disabled;node.attrs.text=options.label;};node.update({});return node;},
 actionBar:(layout,...buttons)=>h("div",{class:"kit-actions","data-layout":layout},buttons),
 // #115 T2.2: the status rows of the field setup card (correction source, saved line).
 listRow:options=>{const node=h("a",{href:options.href,text:options.title});node.update=patch=>{Object.assign(options,patch);node.status=options.status;return true;};node.update({});return node;},
 stateMark:state=>{const node=h("span",{"data-state":state});node.update=next=>{node.attrs["data-state"]=typeof next==="string"?next:next.state;return true;};return node;}
};
// The live wiring of the status rows: no correction cause, a live view, a ticker set.
const correctionsCause=()=>null,liveView=()=>({link:"live",never:false}),livePollIntervalMs=()=>5000,currentRoute=()=>({path:"measure/setup"});
if(typeof navigator==="undefined")globalThis.navigator={onLine:true};
if(typeof addEventListener==="undefined"){const page=new EventTarget();globalThis.addEventListener=page.addEventListener.bind(page);globalThis.dispatchEvent=page.dispatchEvent.bind(page);}
const liveBindings=new Set(),bindLive=(signal,fn)=>{liveBindings.add(fn);signal.addEventListener("abort",()=>liveBindings.delete(fn),{once:true});},liveDialogChecks=new Set();

const shell={setHeader(){},setActionBar(){}};
const fieldSetupOwn=()=>{};
let fieldSetupOwner=null;
const fieldSetupReadStart=owner=>({owner}),fieldSetupReadCurrent=()=>true;
const fieldSetupFocusAllowed=()=>true;
"""


def navigation():
    import navigation_fixtures as test_navigation
    return test_navigation


SUMMARY_WARNING_PREFIXES = tuple(dict.fromkeys(SUGGESTION_PREFIXES + (
    "let staleSinceSeq=", "function fixIsUsable(", "const MEASURE_ROUTE=", "const ROUTES=",
    "function resolveRoute(", "function routeHash(", "let frameReminderHidden=", "function frameReminderDismissed(",
    "function dismissFrameReminder(", "function frameReminderInfo(", "const fmt=", "const sampleLabel=",
    "const MEASUREMENT_METHODS=", "function measurementSamples(", "function fieldSummaryRows(",
    "function frameDiffersNotice(", "function renderFieldSummary(")))


SUMMARY_WARNING_STUBS = SUGGESTION_STUBS + r"""
const sessionData = new Map();
globalThis.sessionStorage = {getItem: key => sessionData.has(key) ? sessionData.get(key) : null,
  setItem: (key, value) => sessionData.set(key, String(value))};
let statusRefs = null;
"""


EXPORT_FLOW_PREFIXES = (
    "const EXPORT_STALL_MS=", "function exportElapsedText(", "function exportSizeText(", "function jsonEnvelopeStart(",
    "function jsonEnvelopeScan(", "function jsonEnvelopeComplete(", "function exportFailure(",
    "function exportShareOutcome(", "function exportPhaseText(", "function exportMetaText(", "function exportBusy(",
    "function exportUnhanded(")


def app_function_source(prefix):
    """One app.js function: its single line, or up to the closing brace at column 0 when its first line ends with '{'."""
    lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
    if len(lines) != 1:
        raise AssertionError("%s must be declared exactly once" % prefix)
    if not lines[0].endswith("{"):
        return lines[0]
    start = APP_JS.index("\n" + prefix) + 1
    return APP_JS[start:APP_JS.index("\n}\n", start) + 2]


EXPORT_DOM_STUBS = r"""
let focused = null;
const downloads = [];
const camel = name => name.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
class El {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.dataset = {}; this.children = []; this.listeners = {}; this.hidden = false;
    this.disabled = false; this.own = ""; this.writes = 0; this.className = ""; this.isConnected = true; this.open = false; this.returnValue = "";
    this.classList = {
      contains: name => this.className.split(/\s+/).includes(name),
      add: (...names) => { this.className = [...new Set([...this.className.split(/\s+/).filter(Boolean), ...names])].join(" "); },
      remove: (...names) => { this.className = this.className.split(/\s+/).filter(name => name && !names.includes(name)).join(" "); }}; }
  get textContent() { return this.own + this.children.map(child => child.textContent).join(""); }
  set textContent(value) { this.own = String(value); this.children = []; this.writes += 1; }
  setAttribute(name, value) { if (name.startsWith("data-")) this.dataset[camel(name.slice(5))] = String(value); else this.attrs[name] = String(value); }
  getAttribute(name) { return name.startsWith("data-") ? this.dataset[camel(name.slice(5))] ?? null : this.attrs[name] ?? null; }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); }
  append(...nodes) { nodes.forEach(node => { node.isConnected = true; }); this.children.push(...nodes); }
  replaceChildren(...nodes) { this.own = ""; this.children = nodes; }
  remove() { this.isConnected = false; }
  focus() { if (!this.disabled) focused = this; }
  click() { if (this.tag === "a") downloads.push([this.href, this.download, this.isConnected]); (this.listeners.click || []).forEach(fn => fn({})); }
  showModal() { this.open = true; }
  close(value) { if (!this.open) return; this.open = false; if (value !== undefined) this.returnValue = value;
    const handlers = this.listeners.close || []; this.listeners.close = []; handlers.forEach(fn => fn()); }
}
const h = (tag, attrs, ...children) => { const node = new El(tag);
  for (const [key, value] of Object.entries(attrs || {})) { if (value == null || value === false && !key.startsWith("aria-")) continue;
    if (key === "class") node.className = value; else if (key === "text" || key === "textRaw") node.own = String(value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (["hidden", "disabled", "type", "href", "download", "id"].includes(key)) node[key] = value; else node.setAttribute(key, value === true ? "" : value); }
  children.flat(Infinity).forEach(child => node.children.push(child instanceof El ? child : Object.assign(new El("#text"), {own: String(child)})));
  return node; };
const replace = (target, ...children) => target.replaceChildren(...children.flat(Infinity));
const all = (node, found = []) => { found.push(node); node.children.forEach(child => all(child, found)); return found; };
const find = (node, test) => all(node).filter(test);
const settle = () => new Promise(resolve => setTimeout(resolve, 5));
const fill = (template, values) => Object.keys(values).reduce((text, key) => text.split("{" + key + "}").join(values[key]), template);
const errors = [];
const showError = error => errors.push(String(error && error.message || error));
"""


# Boundary adapter only; actual native Kit painting/ownership is exercised by 68-project-export.js.
EXPORT_KIT_STUBS = r"""
let kitSequence = 0;
const ui = {
  stateMark(state, options = {}) {
    const node = h("span", {class: "kit-mark"}); let model = {state, ...options};
    node.kitAlive = () => !options.signal?.aborted;
    node.update = next => { model = {...model, ...next}; if (!node.kitAlive()) return;
      if (!["ok", "fail", "warn", "off", "stale", "na", "busy"].includes(model.state)) throw Error("invalid state");
      node.dataset.state = model.state; node.setAttribute("aria-label", RtkI18n.t("kit.state." + model.state)); };
    node.update({}); return node;
  },
  button(kind, options) {
    let model = {...options}, dead = false, previous;
    const title = h("span"), reason = h("small", {class: "kit-reason", id: "reason-" + (++kitSequence)}),
      mark = ui.stateMark("busy", {signal: options.signal});
    const put = (target, value) => { if (target.textContent !== value) target.textContent = value; };
    const node = iconButton("", event => {
      if (!node.kitAlive() || model.disabled) return;
      const result = model.onActivate?.(event);
      if (result && typeof result.then === "function") { put(reason, RtkI18n.t("kit.state.busy"));
        reason.hidden = false; mark.hidden = false; node.dataset.state = "busy"; node.setAttribute("aria-describedby", reason.id); }
      return result;
    }, kind);
    node.className = "btn kit-button " + kind; replace(node, mark, title, reason);
    node.kitAlive = () => !dead && !options.signal?.aborted;
    node.kitModel = () => model;
    node.dispose = () => { dead = true; };
    node.kitRefresh = () => { if (!node.kitAlive()) return; const busy = node.classList.contains("busy"),
      why = model.disabled ? model.reason : busy ? RtkI18n.t("kit.state.busy") : "";
      if (model.disabled && !why) throw Error("disabled without reason");
      node.disabled = !!(model.disabled || busy); mark.hidden = !busy; reason.hidden = !why;
      put(reason, why || ""); node.dataset.state = busy ? "busy" : model.disabled ? "disabled" : "ready";
      if (why) node.setAttribute("aria-describedby", reason.id); else node.removeAttribute("aria-describedby"); };
    node.update = next => { model = {...model, ...next}; if (!node.kitAlive()) return false;
      const signature = JSON.stringify([model.label, model.disabled, model.reason, RtkI18n.getLanguage()]);
      if (signature === previous) return false; put(title, model.label); node.kitRefresh(); previous = signature; return true; };
    node.update({}); return node;
  }
};
"""


EXPORT_COMPONENT_STUBS = EXPORT_DOM_STUBS + EXPORT_KIT_STUBS + r"""
let clock = 1000, navigator = {};
const intervals = [], warnings = [], guardCalls = [], guards = new Map(), questions = [], revoked = [], requests = [], docListeners = {};
let created = 0;
const performance = {now: () => clock};
const setInterval = (fn, ms) => { intervals.push({fn, ms, live: true}); return intervals.length; };
const clearInterval = id => { if (intervals[id - 1]) intervals[id - 1].live = false; };
const tick = () => intervals.filter(item => item.live).forEach(item => item.fn());
const liveIntervals = () => intervals.filter(item => item.live).length;
const document = {visibilityState: "visible", get activeElement() { return focused; },
  addEventListener(name, fn) { (docListeners[name] = docListeners[name] || []).push(fn); },
  removeEventListener(name, fn) { docListeners[name] = (docListeners[name] || []).filter(item => item !== fn); }};
const visibility = state => { document.visibilityState = state; (docListeners.visibilitychange || []).slice().forEach(fn => fn()); };
const URL = {createObjectURL: () => { created += 1; return "blob:" + created; }, revokeObjectURL: url => revoked.push(url)};
const showWarning = (text, key) => warnings.push([key, text]);
const showFeedback = spec => warnings.push([spec.key, spec.text]);
const guardExportSheetClose = (signal, guard) => { guardCalls.push(guard === null ? null : typeof guard); if (guard === null) guards.delete(signal); else guards.set(signal, guard); };
const exportCloseQuestion = (signal, kind = "running") => { let answer; const question = {signal, kind, dialog: {closed: null, close(value) { if (this.closed !== null) return; this.closed = value; answer(value === "confirm"); }}};
  question.answer = new Promise(resolve => { answer = resolve; }); questions.push(question); return question; };
const api = {request(path, options) {
  const entry = {path, options, queue: [], waiting: null, released: 0, cancelled: 0, aborted: false};
  const deliver = item => { if (entry.waiting) { const waiting = entry.waiting; entry.waiting = null; if (item instanceof Error) waiting.reject(item); else waiting.resolve(item); } else entry.queue.push(item); };
  entry.reader = {read: () => entry.queue.length ? (item => item instanceof Error ? Promise.reject(item) : Promise.resolve(item))(entry.queue.shift())
      : new Promise((resolve, reject) => { entry.waiting = {resolve, reject}; }),
    releaseLock() { entry.released += 1; }, async cancel() { entry.cancelled += 1; }};
  entry.feed = text => deliver({done: false, value: new TextEncoder().encode(text)});
  entry.end = () => deliver({done: true});
  entry.fail = () => deliver(new TypeError("Failed to fetch"));
  requests.push(entry);
  return new Promise((resolve, reject) => {
    entry.respond = (extra = {}) => resolve({status: 200, headers: {get: name => name.toLowerCase() === "content-type"
      ? path.includes("format=csv") ? "text/csv; charset=utf-8" : path.includes("format=backup") ? "application/x-ndjson" : "application/geo+json"
      : null}, body: {getReader: () => entry.reader}, ...extra});
    entry.refuse = error => reject(error);
    options.signal.addEventListener("abort", () => { entry.aborted = true; const error = Object.assign(new Error("Request cancelled"), {name: "AbortError"}); reject(error); deliver(error); });
  });
}};
// The sheet signal counts the abort listeners registered on it (added minus removed).
const sheet = () => { const controller = new AbortController(), signal = controller.signal, add = signal.addEventListener.bind(signal), remove = signal.removeEventListener.bind(signal);
  controller.listeners = 0;
  signal.addEventListener = (type, fn, options) => { if (type === "abort") controller.listeners += 1; add(type, fn, options); };
  signal.removeEventListener = (type, fn, options) => { if (type === "abort") controller.listeners -= 1; remove(type, fn, options); };
  return controller; };
const project = {id: "a/b", name: "Field"};
const DOC = '{"type":"FeatureCollection","name":"A \\"}]","features":[{"geometry":{"type":"Point","coordinates":[8.1,50.2]}}]}';
const part = (node, name) => find(node, item => item.className === name)[0];
const action = (node, name) => find(node, item => item.dataset.exportAction === name)[0] || null;
const actionNames = node => find(part(node, "export-flow-actions"), item => item.tag === "button").map(item => item.dataset.exportAction);
const view = node => ({phase: node.dataset.phase, outcome: node.dataset.outcome, text: part(node, "export-flow-phase").textContent,
  hidden: part(node, "export-flow-status").hidden, kind: part(node, "export-flow-status").dataset.kind});
async function runToReady(node, request) { request.respond(); await settle(); request.feed(DOC.slice(0, 20)); await settle(); request.feed(DOC.slice(20)); request.end(); await settle(); }
"""


EXPORT_COMPONENT_PREFIXES = EXPORT_FLOW_PREFIXES + (
    "function runButtonAction(", "function iconButton(", "function exportUtf8State(",
    "function exportUtf8Scan(", "function projectCsvHeader(", "function projectExportFormats(",
    "function exportResponseLength(", "function exportValidator(")
EXPORT_COMPONENT_FUNCTIONS = (
    "function exportJsonRecord(", "function exportCsvValidator(", "function exportArchiveValidator(",
    "function exportGeojsonControl(")


def run_export_node(body, stubs, prefixes, functions=()):
    """Run an async Node body after the fake DOM stubs, single-line app.js declarations and whole functions."""
    script = FRESHNESS_NODE_PRELUDE + stubs + "\n" + freshness_declarations(prefixes) + "\n" + \
        "\n".join(app_function_source(prefix) for prefix in functions) + "\nconst out = {};\n(async () => {\n" + body + \
        "\n})().then(() => { out.failures = failures; console.log(JSON.stringify(out)); }," \
        " error => { console.error(error && error.stack || String(error)); process.exitCode = 1; });\n"
    run = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


__all__ = [
    'APP_CSS',
    'DICTIONARY_PRELUDE',
    'APP_JS',
    'EXPORT_COMPONENT_FUNCTIONS',
    'EXPORT_COMPONENT_PREFIXES',
    'EXPORT_COMPONENT_STUBS',
    'EXPORT_DOM_STUBS',
    'EXPORT_FLOW_PREFIXES',
    'FEEDBACK_DECLARATION_PREFIXES',
    'FEEDBACK_NODE_PRELUDE',
    'FRESHNESS_DECLARATION_PREFIXES',
    'FRESHNESS_NODE_PRELUDE',
    'GATE_CODE_ROWS',
    'GATE_DECLARATION_PREFIXES',
    'GATE_NODE_PRELUDE',
    'I18N_JS',
    'NODE',
    'tr_stub',
    'PageFixture',
    'ROOT',
    'SUGGESTION_PREFIXES',
    'SUGGESTION_STUBS',
    'SUMMARY_WARNING_PREFIXES',
    'SUMMARY_WARNING_STUBS',
    'app_function_source',
    'feedback_declarations',
    'freshness_declarations',
    'gate_declarations',
    'navigation',
    'run_export_node',
    'run_feedback_node',
    'run_freshness_node',
    'run_gate_node',
    'source',
]


def without_field_setup_seams(case,name,data):
    """Remove only the exact Root-approved #63 hooks; all prior fingerprints still apply."""
    from pathlib import Path
    seams=json.loads((Path(ROOT)/'tests/fixtures/m3_setup_shared_seams.json').read_text())
    for seam in seams.get(name,{}).get('seams',[]):
        current,baseline=seam['current'],seam['baseline']
        if isinstance(data,bytes):
            current,baseline=current.encode(),baseline.encode()
        case.assertEqual(data.count(current),1,name)
        data=data.replace(current,baseline,1)
    return data
