# SPDX-License-Identifier: AGPL-3.0-only
"""#69 route, source ownership and browser-suite registration contracts."""
import json
from pathlib import Path
import re
import subprocess
import unittest

from host_fakes import REPO
from navigation_fixtures import APP_JS, AREA_PREFIXES, DEVICE_STATUS, app_declarations, run_app_node
from ui_fixtures import NODE
import browser_acceptance

# A node tree with just enough DOM for the device page: connection follows the tree under main,
# scrolling and focus are recorded, global listeners are kept by type.
PAGE_STUB = r"""
const made = [];
const h = (tag, attrs, ...children) => { const node = {tag, attrs: attrs || {}, dataset: {}, children: children.flat(Infinity).filter(item => item != null),
  append(...nodes) { this.children.push(...nodes); }, setAttribute(name, value) { this.attrs[name] = value; },
  hasAttribute(name) { return name in this.attrs; }, addEventListener(type, fn) { (this.on = this.on || {})[type] = fn; }, get isConnected() { return walk(main).includes(this); },
  scrollIntoView(options) { this.scrolled = options; }, focus() { focused.push(this); }, get lastChild() { return this.children[this.children.length - 1]; },
  get textContent() { return this.attrs.textRaw == null ? "" : String(this.attrs.textRaw); }, set textContent(value) { this.attrs.textRaw = value; },
  querySelector() { return null; }, querySelectorAll() { return []; }, remove() { for (const parent of walk(main)) if ((parent.children || []).includes(this)) parent.children = parent.children.filter(item => item !== this); }, classList: {add(name) { node.attrs.class = ((node.attrs.class || "") + " " + name).trim(); }}};
  made.push(node); return node; };
const walk = (node, found = []) => { if (node && typeof node === "object") { found.push(node); (node.children || []).forEach(child => walk(child, found)); } return found; };
const textAll = node => walk(node).map(item => [(item.attrs || {}).text, (item.attrs || {}).textRaw].filter(value => value != null).join(" ")).join(" ");
const replace = (target, ...children) => { target.children = children.flat(Infinity).filter(item => item != null); };
const main = {children: [], contains: node => walk(main).includes(node)}, focused = [], listeners = {}, watches = [], writes = [], calls = [];
const document = {activeElement: null, body: null}, location = {host: "192.0.2.1"};
globalThis.addEventListener = (type, fn, options) => { (listeners[type] = listeners[type] || []).push(fn);
  if (options && options.signal) options.signal.addEventListener("abort", () => { listeners[type] = listeners[type].filter(item => item !== fn); }); };
const fire = type => (listeners[type] || []).slice().forEach(fn => fn({type}));
const kit = (tag, model) => { const node = h(tag, model, ...[model.content || []].flat()); node.update = patch => Object.assign(node.attrs, patch); return node; };
const ui = {card: m => kit("section", {class: "kit-card", ...m}), listRow: m => kit("a", m), badge: (kind, text) => kit("b", {kind, text}),
  button: (kind, m) => kit("button", {kind, ...m}), callout: (kind, content, m) => kit("div", {kind, text: content, ...m}),
  disclosure: m => kit("details", m), switchRow: m => kit("button", {role: "switch", ...m}),
  jumpBar: m => kit("nav", {class: "kit-jump", ...m, content: []})};
const store = {state: {}}, STORAGE_RESERVE_RATIO = .2, fixLabel = fix => (fix || {}).fix_status_text || "NO FIX", skeleton = () => h("skeleton", {}), fmt = (n, d) => Number(n).toFixed(d), duration = n => n + " s";
const deviceWatch = (signal, paint) => { watches.push(signal); paint(); }, liveView = () => ({link: globalThis.testLink || "live"}), livePollIntervalMs = () => 5000, currentRoute = () => ({path: "device"});
const shell = {replaceRoute: (path, signal) => { writes.push([path, signal]); }}, shellSignOutBridge = () => h("button", {"data-shell-signout": ""});
const api = {answer: null, json: async (path, options) => { calls.push(path); if (!options.signal) throw Error("no owner"); return api.answer(path); },
  text: async path => { calls.push(path); throw Error("no notes in this stub"); }};
const optionalJson = (path, signal) => api.json(path, {signal});
const iconButton = (label, handler) => h("button", {text: label, handler});
const fillDisplaySection = (section, signal) => { section.filled = signal; }, fillMaintenanceSection = fillDisplaySection;
const LABEL = {device_code: "SYNTHETIC-CODE", ble_pin: "000000", stream_token: "SYNTHETIC-KEY"};
let displayLanguageFocusCancel = null;
"""
CHANGELOG_PREFIXES = ("const CHANGELOG_LIMITS=", "function changelogBlocks(", "function changelogInline(", "function changelogBlockNodes(",
                      "function changelogRelease(")
PAGE_PREFIXES = AREA_PREFIXES + ("const V2_DE=", "function localText(", "const dataRow=", "const deviceText=", "function ntripErrorText(",
                                 "const deviceState=", "const deviceValue=", "function deviceLast(", "let staleSinceSeq=", "function fixIsUsable(", "function fixIsStale(", "const DEVICE_SECTIONS=",
                                 "const deviceSectionTitle=", "const deviceJumpLabel=", "function deviceSection(", "function deviceScrollTo(",
                                 "async function mountDevice(", "function deviceSafeMode(", "function fillStatusSection(",
                                 "function blockNotice(", "function fillConnectionsSection(", "const SECRET_MASK=",
                                 "function fillAccessSection(", "function requestAbortError(", "function deviceLabel(",
                                 "function deviceLabelRotated(", "function deviceLabelForget(", "function changelogDisclosure(")


class DeviceContracts(unittest.TestCase):
    def test_device_page_has_five_sections_in_order(self):
        out = run_app_node(PAGE_PREFIXES, r"""
const status = """ + DEVICE_STATUS + r""";
status.log_counts = {error: 2};
api.answer = path => path === "/status" ? status : path === "/api/label" ? LABEL : {wifi_ssid: "Field"};
const route = hash => resolveRoute(hash), sections = () => main.children[0].children.filter(node => node.tag === "section");
let owner = new AbortController();
await mountDevice(route("#device"), owner.signal);
const root = main.children[0], bar = root.children[0];
eq("root", [main.children.length, root.attrs.class, root.ownerSignal === owner.signal], [1, "device-overview device-page", true]);
eq("jump bar first", [bar.attrs.class, bar.attrs.items.map(item => item.id), bar.attrs.value], ["kit-jump", DEVICE_SECTIONS, "status"]);
eq("five sections in order", sections().map(node => node.attrs["data-section"]), ["status", "connections", "access", "display", "maintenance"]);
eq("jump targets are the sections", bar.attrs.items.map((item, i) => item.target === sections()[i]), [true, true, true, true, true]);
for (const node of sections()) {
  const heading = node.children[0];
  eq(node.attrs["data-section"] + " is labelled by its heading", [heading.tag, node.attrs["aria-labelledby"], heading.attrs.textRaw.length > 0], ["h2", heading.attrs.id, true]);
}
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  eq(language + " titles", DEVICE_SECTIONS.map(deviceSectionTitle).every(text => text && !text.includes(".")), true);
  eq(language + " jump labels", DEVICE_SECTIONS.map(deviceJumpLabel).every(text => text && !text.includes(".") && text.length <= 12), true);
}
RtkI18n.setLanguage("en");
eq("exactly two reads", calls, ["/status", "/api/config"]);
eq("display and maintenance are filled with the work signal", [sections()[3].filled === bar.attrs.signal, sections()[4].filled === bar.attrs.signal], [true, true]);
eq("ready", [root.dataset.ready, watches.length > 0, watches.every(signal => signal === bar.attrs.signal)], ["true", true, true]);
const rows = walk(root).filter(node => node.tag === "a");
eq("changelog closed at the firmware row", walk(root).filter(node => node.tag === "details" && "changelog" in (node.dataset || {})).map(node => [node.dataset.changelog, !!node.attrs.open, typeof node.reveal]), [["", false, "function"]]);
eq("status in words", [textAll(root).includes("VTEST"), textAll(root).includes("RTK-TEST"), textAll(root).includes("RTK_FIXED \u00b7 17 satellites")], [true, true, true]);
eq("log row", rows.filter(row => row.attrs.href === "/#device/diagnostics").map(row => [row.attrs.sub, row.attrs.badge.attrs.kind, row.attrs.badge.attrs.text]), [["2 errors since the start", "critical", "2"]]);
eq("no focus and no scroll without a focus", [focused.length, sections().some(node => node.scrolled)], [0, false]);
// Access (E2): nothing is read on entry; code and PIN stand masked until Show reads the label of this page, and the
// section keeps its frame.
const access = sections()[2], slot = () => walk(access).find(node => node.attrs["data-group"] === "access"), open = () => walk(access).find(node => node.tag === "button" && node.attrs.onActivate);
eq("access on entry", [calls.includes("/api/label"), textAll(access).includes("192.0.2.1"), textAll(access).includes("SYNTHETIC-CODE"), access.children[1].children[access.children[1].children.length - 1].attrs["data-shell-signout"]], [false, true, false, ""]);
eq("sign-out only in the access section", walk(root).filter(node => "data-shell-signout" in node.attrs).length, 1);
const child = slot(); await open().attrs.onActivate();
eq("show: the code of this page", [calls.filter(path => path === "/api/label").length, access.children[0].tag, access.attrs["aria-labelledby"], sections().length, textAll(access).includes("SYNTHETIC-CODE"), textAll(access).includes("000000")], [1, "h2", "device-section-access", 5, true, true]);
// A jump writes the hash in place, with the route owner, only for a section of this page.
bar.attrs.onJump("status"); bar.attrs.onJump("connections");
eq("jump writes", writes.map(([path, signal]) => [path, signal === owner.signal]),
  DEVICE_SECTIONS.slice(0, 2).filter(id => resolveRoute("device/" + id).view === "device").map(id => ["device/" + id, true]));
// The work signal ends with the route and with pagehide.
const work = bar.attrs.signal;
eq("own work signal", [work === owner.signal, work.aborted], [false, false]);
fire("pagehide");
eq("pagehide ends the work", [work.aborted, owner.signal.aborted, (listeners.pagehide || []).length], [true, false, 0]);
eq("pagehide removes and empties the access group in the same event", [child.isConnected, child.children.length, textAll(root).includes("SYNTHETIC-CODE"), access.children[0].tag, sections().length], [false, 0, false, "h2", 5]);
owner = new AbortController(); calls.length = 0; watches.length = 0; focused.length = 0;
await mountDevice(route("#device/status"), owner.signal);
const second = main.children[0].children[0].attrs.signal, shown = walk(sections()[2]).find(node => node.attrs["data-group"] === "access");
await walk(sections()[2]).find(node => node.tag === "button" && node.attrs.onActivate).attrs.onActivate();
eq("shown again on the new page", textAll(main).includes("SYNTHETIC-CODE"), true);
owner.abort();
eq("route end ends the work and removes the access child", [second.aborted, shown.isConnected, textAll(main).includes("SYNTHETIC-CODE")], [true, false, false]);
// A focus scrolls and focuses the section; a language handoff keeps the focus free.
owner = new AbortController(); focused.length = 0;
await mountDevice(route("#device/status"), owner.signal);
eq("focus section", [focused.length, focused[0] === sections()[0], Boolean(sections()[0].scrolled), main.children[0].children[0].attrs.value], [1, true, true, "status"]);
owner = new AbortController(); focused.length = 0; displayLanguageFocusCancel = () => {};
await mountDevice(route("#device/status"), owner.signal);
eq("handoff: scroll without focus", [focused.length, Boolean(sections()[0].scrolled)], [0, true]);
displayLanguageFocusCancel = null;
// A control the user focused while the mount was reading keeps the focus (on the page or in the shell); main does not count.
owner = new AbortController(); focused.length = 0;
api.answer = path => { document.activeElement = main.children[0].children[0]; return path === "/status" ? status : {}; };
await mountDevice(route("#device/status"), owner.signal);
eq("user focus kept: scroll without focus", [focused.length, Boolean(sections()[0].scrolled)], [0, true]);
owner = new AbortController(); focused.length = 0;
api.answer = path => { document.activeElement = {id: "live-state"}; return path === "/status" ? status : {}; };
await mountDevice(route("#device/status"), owner.signal);
eq("shell focus kept", focused.length, 0);
owner = new AbortController(); focused.length = 0;
api.answer = path => { document.activeElement = main; return path === "/status" ? status : {}; };
await mountDevice(route("#device/status"), owner.signal);
eq("main is no user focus", focused.length, 1);
document.activeElement = null; api.answer = path => path === "/status" ? status : {wifi_ssid: "Field"};
// An early jump is remembered and written after the mount, never before.
owner = new AbortController(); writes.length = 0;
let release; api.answer = path => path === "/status" ? new Promise(resolve => { release = () => resolve(status); }) : {};
const pending = mountDevice(route("#device"), owner.signal);
await new Promise(resolve => setTimeout(resolve, 0));
main.children[0].children[0].attrs.onJump("status");
eq("no hash while the mount reads", writes, []);
// The access section needs no read: its address, its tap and the sign-out row are there while /status is still out.
eq("sign-out while the mount reads", [walk(main).filter(node => "data-shell-signout" in (node.attrs || {})).length, textAll(main).includes("192.0.2.1")], [1, true]);
release(); await pending;
eq("no hash in the mount itself", writes, []);
await new Promise(resolve => setTimeout(resolve, 5));
eq("hash after the mount", writes.map(([path, signal]) => [path, signal === owner.signal]), [["device/status", true]]);
// The same, but the page ends first.
owner = new AbortController(); writes.length = 0;
const left = mountDevice(route("#device"), owner.signal);
await new Promise(resolve => setTimeout(resolve, 0));
main.children[0].children[0].attrs.onJump("status");
const stale = main.children[0]; calls.length = 0; watches.length = 0;
owner.abort(); release(); await left;
await new Promise(resolve => setTimeout(resolve, 5));
eq("left during the read", [writes, watches, stale.dataset.ready, walk(stale).some(node => node.attrs.value === "VTEST")], [[], [], undefined, false]);
""", stubs=PAGE_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    # #118 E2 (task 2.2): the access section of a page instance; the data streams and the writes belong to that page.
    ACCESS_PREFIXES = PAGE_PREFIXES + ("async function fillStreamDetails(", "async function deviceAccessWrite(", "function rotateStreamKey(",
                                       "function setTcpAuthentication(", "function apiFailure(", "function maintRefusalText(")
    ACCESS_STUB = PAGE_STUB + r"""
let held = {}, confirmAnswer = true, asked = [], dock = [], writesSent = [];
const hold = path => new Promise(resolve => { (held[path] = held[path] || []).push(resolve); });
const FEEDBACK_SUCCESS_MS = 4000, showFeedback = spec => dock.push([spec.key, spec.kind, spec.text]);
ui.confirm = m => { asked.push(m.title); return {result: Promise.resolve(confirmAnswer)}; };
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
if (typeof navigator === "undefined") globalThis.navigator = {};
const access = () => main.children[0].children.find(node => node.attrs["data-section"] === "access");
const streams = () => walk(access()).find(node => node.tag === "details"), details = () => walk(access()).find(node => /stream-details/.test(node.attrs.class || ""));
const button = (root, label) => walk(root).find(node => node.tag === "button" && node.attrs.label === label);
const answer = (path, value) => held[path].shift()(value);
"""

    def test_access_never_writes_secrets_outside_the_page(self):
        out = run_app_node(self.ACCESS_PREFIXES, r"""
api.answer = path => path === "/status" ? """ + DEVICE_STATUS + r""" : path === "/api/label" ? hold(path) : {};
let owner = new AbortController();
await mountDevice(resolveRoute("#device/access"), owner.signal);
let group = walk(access()).find(node => node.attrs["data-group"] === "access"), codes = walk(group).filter(node => node.tag === "code");
eq("code and PIN stand masked", [codes.length, codes.map(node => node.textContent), calls.includes("/api/label")], [2, [SECRET_MASK, SECRET_MASK], false]);
// Shown, then pagehide: masked and removed in the same event.
let shown = button(group, "Show").attrs.onActivate(); answer("/api/label", LABEL); await shown;
eq("shown on request", [codes.map(node => node.textContent), button(group, "Hide") != null], [["SYNTHETIC-CODE", "000000"], true]);
fire("pagehide");
eq("pagehide masks, removes and empties", [codes.map(node => node.textContent), group.isConnected, group.children.length, textAll(main).includes("SYNTHETIC-CODE")], [[SECRET_MASK, SECRET_MASK], false, 0, false]);
// A label answer that arrives after the end shows nothing.
owner = new AbortController();
await mountDevice(resolveRoute("#device/access"), owner.signal);
group = walk(access()).find(node => node.attrs["data-group"] === "access"); codes = walk(group).filter(node => node.tag === "code");
shown = button(group, "Show").attrs.onActivate(); owner.abort(); answer("/api/label", LABEL); await shown;
eq("a late label answer after leaving shows nothing", [codes.map(node => node.textContent), textAll(main).includes("SYNTHETIC-CODE")], [[SECRET_MASK, SECRET_MASK], false]);
""", stubs=self.ACCESS_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])
        # Secrets are text in nodes of the page, never attributes, storage or another place; the label has one reader.
        for prefix in ("function fillAccessSection(", "async function fillStreamDetails(", "async function openLabelSheet(", "function deviceLabel("):
            body = app_declarations((prefix,))
            for forbidden in ("Storage", "dataset", "setAttribute", "globalThis", "window."):
                self.assertNotIn(forbidden, body.replace("window.print()", ""), prefix)
        self.assertEqual(APP_JS.count('"/api/label"'), 1)

    def test_stream_details_load_access_once(self):
        out = run_app_node(self.ACCESS_PREFIXES, r"""
api.answer = path => path === "/status" && calls.filter(item => item === "/status").length === 1 ? """ + DEVICE_STATUS + r""" : path === "/api/access" || path === "/status" ? hold(path) : {};
const owner = new AbortController();
await mountDevice(resolveRoute("#device/access"), owner.signal);
eq("nothing read before the streams open", calls.filter(path => path === "/api/access").length, 0);
streams().attrs.onToggle(true); await tick();
eq("one read each on open", [calls.filter(path => path === "/api/access").length, calls.filter(path => path === "/status").length], [1, 2]);
// Reopened while the first load is out: the newer load wins, the older answer writes nothing.
const first = [held["/api/access"].shift(), held["/status"].shift()];
streams().attrs.onToggle(false); streams().attrs.onToggle(true); await tick();
answer("/api/access", {nmea_tcp: {canonical_port: 2102, authentication_required: true}, portal: {auth_failures: 2}}); answer("/status", {}); await tick();
eq("the newer load", [textAll(details()).includes("2102"), calls.filter(path => path === "/api/access").length], [true, 2]);
first[0]({nmea_tcp: {canonical_port: 1101, authentication_required: true}}); first[1]({}); await tick();
eq("the older answer writes nothing", [textAll(details()).includes("2102"), textAll(details()).includes("1101")], [true, false]);
// Opened, then the page ends: the answer writes nothing.
streams().attrs.onToggle(true); await tick(); owner.abort();
answer("/api/access", {nmea_tcp: {canonical_port: 3103}}); answer("/status", {}); await tick();
eq("after leaving writes nothing", textAll(main).includes("3103"), false);
""", stubs=self.ACCESS_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])
        areas = (Path(REPO) / "src/77-device-areas.js").read_text()
        self.assertEqual(areas.count('api.json("/api/access"'), 1)

    def test_detached_stream_keys_are_masked(self):
        # Fix round 1 (review P2-1): a revealed key node stays reachable from a held clipboard completion; teardown and
        # refill mask it before it leaves the page, so the detached node holds no key.
        out = run_app_node(self.ACCESS_PREFIXES, r"""
api.answer = path => path === "/status" ? """ + DEVICE_STATUS + r""" : path === "/api/access" ? {nmea_tcp: {canonical_port: 2101}} : path === "/api/label" ? LABEL : {};
Object.defineProperty(navigator, "clipboard", {value: {writeText: () => hold("clipboard")}, configurable: true});
const key = () => walk(details()).find(node => /stream-key/.test(node.attrs.class || ""));
const reveal = async () => { const node = key(), copying = button(details(), "Reveal stream key").attrs.onActivate(); await tick(); await tick(); return [node, copying]; };
let owner = new AbortController();
await mountDevice(resolveRoute("#device/access"), owner.signal); streams().attrs.onToggle(true); await tick(); await tick();
// Revealed with the clipboard held, then reopened: the replaced node is masked before the refill.
let [node, copying] = await reveal();
eq("revealed", node.textContent, "SYNTHETIC-KEY");
streams().attrs.onToggle(true); await tick(); await tick();
eq("refill masks the replaced key node", [node.textContent, key() !== node], [SECRET_MASK, true]);
answer("clipboard"); await copying;
// Revealed with the clipboard held, then pagehide: the detached node is masked.
[node, copying] = await reveal();
eq("revealed again", node.textContent, "SYNTHETIC-KEY");
fire("pagehide");
eq("pagehide masks the detached key node", [node.textContent, node.isConnected], [SECRET_MASK, false]);
answer("clipboard"); await copying;
eq("the late clipboard answer writes nothing", node.textContent, SECRET_MASK);
""", stubs=self.ACCESS_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_device_styles_have_no_rule_for_the_removed_secret_panel(self):
        # Fix round 1 (review P3-5): the bridge's secret panel is gone, so is its rule in the owned fragment.
        self.assertNotIn("secret-panel", APP_JS)
        self.assertNotIn(".secret-panel", (Path(REPO) / "styles/75-device.css").read_text())

    def test_access_writes_have_the_page_as_owner(self):
        # P14-P16: asked first, sent with the page's signal; "never sent" is silent; the outcome always reaches the dock, the
        # refill and the rotation only the living page; an unknown outcome forgets the label.
        out = run_app_node(self.ACCESS_PREFIXES, r"""
api.answer = path => path === "/status" ? """ + DEVICE_STATUS + r""" : path === "/api/access" ? {nmea_tcp: {canonical_port: 2101, authentication_required: true}} : path === "/api/label" ? LABEL : {};
let owner = new AbortController(), post = null;
api.post = (path, body, options) => { writesSent.push([path, options && options.signal]); return post(options); };
api.put = api.post;
const page = async () => { owner = new AbortController(); await mountDevice(resolveRoute("#device/access"), owner.signal); streams().attrs.onToggle(true); await tick(); await tick(); return main.children[0].children[0].attrs.signal; };
let work = await page();
// Declined: no write. Accepted: one write with the work signal, success in the dock, the rotation taken, one refill.
confirmAnswer = false; await button(details(), "Rotate stream key").attrs.onActivate();
eq("declined", [asked.length, writesSent.length], [1, 0]);
confirmAnswer = true; post = () => Promise.resolve({stream_token: "SYNTHETIC-NEW"}); calls.length = 0;
await button(details(), "Rotate stream key").attrs.onActivate(); await tick();
eq("one write with the page's work signal", [writesSent.length, writesSent[0][0], writesSent[0][1] === work], [1, "/api/stream-token/rotate", true]);
eq("success in the dock, one refill", [dock.at(-1).slice(0, 2), calls.filter(path => path === "/api/access").length], [["device-access", "ok"], 1]);
await button(details(), "Reveal stream key").attrs.onActivate();
eq("the acknowledged key wins over the label answer", walk(details()).find(node => /stream-key/.test(node.attrs.class || "")).textContent, "SYNTHETIC-NEW");
// Never sent (W0 notEmitted): silent, nothing refreshed.
dock.length = 0; calls.length = 0; post = () => Promise.reject(Object.assign(new Error("cancelled"), {name: "AbortError", notEmitted: true}));
await button(details(), "Rotate stream key").attrs.onActivate(); await tick();
eq("not sent is silent", [dock.length, calls.filter(path => path === "/api/access").length], [0, 0]);
// Sent, then pagehide, then success: the dock reports it, no rotation, no refill.
let release; post = () => new Promise(resolve => { release = resolve; }); dock.length = 0; calls.length = 0;
let writing = button(details(), "Rotate stream key").attrs.onActivate(); await tick(); fire("pagehide"); release({stream_token: "SYNTHETIC-LATE"}); await writing; await tick();
eq("late success after the end", [dock.map(item => item.slice(0, 2)), calls.length], [[["device-access", "ok"]], 0]);
// Refused (definitive): the dictionary text in the dock. Unknown: a warning, and the label is read again.
work = await page(); dock.length = 0;
post = () => Promise.reject(Object.assign(new Error("busy"), {status: 409, code: "storage_busy"}));
await button(details(), "Rotate stream key").attrs.onActivate();
eq("refused", dock.at(-1), ["device-access", "critical", dict.en["maint.refused_busy"]]);
const group = walk(access()).find(node => node.attrs["data-group"] === "access");
await button(group, "Show").attrs.onActivate(); calls.length = 0;
post = () => Promise.reject(new Error("network"));
await button(details(), "Rotate stream key").attrs.onActivate(); await tick();
eq("unknown", dock.at(-1).slice(0, 2), ["device-access", "warn"]);
await button(details(), "Reveal stream key").attrs.onActivate();
eq("the label is read again after an unknown outcome", calls.filter(path => path === "/api/label").length, 1);
// The TCP switch asks only before switching the key off and writes with PUT under the same owner.
asked.length = 0; writesSent.length = 0; post = () => Promise.resolve({});
const toggle = walk(details()).find(node => node.attrs.role === "switch");
toggle.attrs.onChange(false, {currentTarget: {update() {}}}); await tick(); await tick();
eq("tcp off asks and writes", [asked.length, writesSent.map(([path, signal]) => [path, signal === work])], [1, [["/api/tcp-auth", true]]]);
""", stubs=self.ACCESS_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    # #118 E2 (P8, P17): the label of a page instance, read at most once, with the acknowledged rotation on top.
    LABEL_PREFIXES = tuple(prefix for prefix in PAGE_PREFIXES if prefix != "function fillAccessSection(")
    LABEL_STUB = PAGE_STUB + r"""
let pages = [], held = [];
function fillAccessSection(section, page) { pages.push(page); }
api.answer = path => path === "/api/label" ? new Promise(resolve => held.push(resolve)) : path === "/status" ? {system: {}} : {};
const label = token => ({device_code: "SYNTHETIC-CODE", ble_pin: "000000", stream_token: token});
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const mount = async () => { const owner = new AbortController(); await mountDevice(resolveRoute("#device/access"), owner.signal); return [pages.at(-1), owner]; };
"""

    def test_label_cache_applies_the_acknowledged_rotation_in_both_orders(self):
        out = run_app_node(self.LABEL_PREFIXES, r"""
// Rotation acknowledged while the label read is still out: the older answer gets the new key.
let [page] = await mount();
const first = deviceLabel(page), again = deviceLabel(page);
eq("one read for two requests", calls.filter(path => path === "/api/label").length, 1);
deviceLabelRotated(page, "TOKEN-NEW");
held.shift()(label("TOKEN-OLD"));
eq("rotation before the answer", [(await first).stream_token, (await again).stream_token], ["TOKEN-NEW", "TOKEN-NEW"]);
// Answer first, then the rotation: the cached label follows without a new read.
[page] = await mount(); calls.length = 0;
const read = deviceLabel(page); held.shift()(label("TOKEN-OLD")); await read;
deviceLabelRotated(page, "TOKEN-NEW");
eq("rotation after the answer", [(await deviceLabel(page)).stream_token, (await deviceLabel(page)).device_code, calls.filter(path => path === "/api/label").length], ["TOKEN-NEW", "SYNTHETIC-CODE", 1]);
// An unknown outcome (no key in the answer, or forget) drops the label: the next request reads again.
deviceLabelRotated(page, undefined);
const reread = deviceLabel(page); await tick();
eq("forgotten after an unknown outcome", [page.label, calls.filter(path => path === "/api/label").length], [null, 2]);
held.shift()(label("TOKEN-3"));
eq("the new read", (await reread).stream_token, "TOKEN-3");
// A forget while a read is out: the late answer is not taken, the request reads again.
deviceLabelForget(page); const stale = deviceLabel(page); await tick();
deviceLabelForget(page); const pending = deviceLabel(page); await tick();
eq("forget during a read starts a new read", calls.filter(path => path === "/api/label").length, 4);
held.shift()(label("TOKEN-OLD")); held.shift()(label("TOKEN-4"));
eq("only the new answer counts", [(await pending).stream_token, (await stale).stream_token], ["TOKEN-4", "TOKEN-4"]);
""", stubs=self.LABEL_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_label_cache_is_empty_after_pagehide(self):
        out = run_app_node(self.LABEL_PREFIXES, r"""
// Read answered, rotation known, then pagehide: label, read and rotation are gone in the same event.
let [page, owner] = await mount();
const read = deviceLabel(page); held.shift()(label("TOKEN-OLD")); await read; deviceLabelRotated(page, "TOKEN-NEW");
fire("pagehide");
eq("empty after pagehide", [page.label, page.labelRead, page.rotated, owner.signal.aborted], [null, null, null, false]);
deviceLabelRotated(page, "TOKEN-LATE");
eq("a late rotation after pagehide leaves the cache empty", [page.label, page.rotated], [null, null]);
const after = await deviceLabel(page).then(() => "resolved", error => error.name);
eq("no read after the end", [after, calls.filter(path => path === "/api/label").length], ["AbortError", 1]);
// Read held, then pagehide, then the answer: it fills nothing.
[page] = await mount(); calls.length = 0;
const late = deviceLabel(page).then(value => value, error => error.name);
fire("pagehide"); held.shift()(label("TOKEN-LATE"));
eq("a late answer after pagehide fills nothing", [await late, page.label, page.labelRead, calls.filter(path => path === "/api/label").length], ["AbortError", null, null, 1]);
// The route ending works the same way.
[page, owner] = await mount();
const routed = deviceLabel(page).then(value => value, error => error.name); owner.abort(); held.shift()(label("TOKEN-LATE"));
eq("a late answer after leaving fills nothing", [await routed, page.label], ["AbortError", null]);
""", stubs=self.LABEL_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    # Fix round 1 (review P2-2, P2-3): the label sheet with a held QR module and both hotspot cases.
    SHEET_PREFIXES = LABEL_PREFIXES + ("async function openLabelSheet(", "function wifiQrSsid(", "function notice(")
    SHEET_STUB = LABEL_STUB + r"""
require("v8").setFlagsFromString("--expose-gc");
const gc = require("vm").runInNewContext("gc"), qrHeld = [], sheets = [];
const ensureQr = () => new Promise(resolve => qrHeld.push(resolve)), qrGraphic = (value, label) => h("div", {class: "qr-graphic", label});
ui.sectionLabel = text => h("h2", {text});
ui.sheet = m => { const node = kit("dialog", m); let done; node.open = true; node.result = new Promise(resolve => { done = resolve; });
  node.close = () => { if (!node.open) return; node.open = false; main.children = main.children.filter(item => item !== node); done(); };
  if (m.signal) m.signal.addEventListener("abort", node.close, {once: true}); main.children.push(node); sheets.push(node); return node; };
// The label object is made and handed over here, so only a weak reference stays with the test.
const sendLabel = wifi => { const value = {...label("TOKEN"), wifi_qr: wifi}, ref = new WeakRef(value); held.shift()(value); return ref; };
const printButton = () => sheets.at(-1).attrs.actions[0];
"""

    def test_an_ended_label_sheet_releases_the_label(self):
        out = run_app_node(self.SHEET_PREFIXES, r"""
const [page] = await mount();
let ended = false; openLabelSheet(page).then(() => { ended = true; });
const ref = sendLabel("WIFI:T:WPA;S:SYNTH-AP;P:SYNTH;;"); await tick();
eq("waiting for the QR module", qrHeld.length, 1);
fire("pagehide"); await tick(); await tick();
gc(); await tick(); gc();
eq("after pagehide the sheet's wait ends and nothing holds the label", [ended, page.label, ref.deref() === undefined], [true, null, true]);
""", stubs=self.SHEET_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    # Fix round 2 (review finding 2): the real QR module wait and a sheet whose close settles only after a held history step.
    HELD_PREFIXES = SHEET_PREFIXES + ("let qrPromise=",)
    HELD_STUB = LABEL_STUB + r"""
require("v8").setFlagsFromString("--expose-gc");
const gc = require("vm").runInNewContext("gc"), scripts = [], history = [], sheets = [];
document.head = {append(node) { scripts.push(node); }};
const qrGraphic = (value, label) => h("div", {class: "qr-graphic", label});
ui.sectionLabel = text => h("h2", {text});
ui.sheet = m => { const node = kit("dialog", m); let done; node.open = true; node.result = new Promise(resolve => { done = resolve; });
  node.close = () => { if (!node.open) return; node.open = false; main.children = main.children.filter(item => item !== node); history.push(done); };
  if (m.signal) m.signal.addEventListener("abort", node.close, {once: true}); main.children.push(node); sheets.push(node); return node; };
const sendLabel = () => { const value = {...label("TOKEN"), wifi_qr: "WIFI:T:WPA;S:SYNTH-AP;P:SYNTH;;"}, ref = new WeakRef(value); held.shift()(value); return ref; };
const collected = async ref => { await tick(); await tick(); gc(); await tick(); gc(); return ref.deref() === undefined; };
"""

    def test_the_owner_end_releases_the_label_before_the_close_history_settles(self):
        out = run_app_node(self.HELD_PREFIXES, r"""
// pagehide while the QR module loads: the sheet closes, its history step stays held, the label is released at once.
let [page] = await mount(); document.body = {dataset: {}};
let ended = false; openLabelSheet(page).then(() => { ended = true; });
let ref = sendLabel(); await tick();
eq("the real QR module wait is pending", [scripts.length, history.length], [1, 0]);
fire("pagehide");
eq("pagehide: the wait ends and nothing holds the label, history still held", [await collected(ref), ended, history.length, sheets.at(-1).open], [true, true, 1, false]);
history.shift()(); scripts[0].on.error(); await tick();
eq("the late history step and module answer draw nothing", sheets.at(-1).attrs.content.children.length, 0);
// Reverse order: the sheet is closed first (history held), then pagehide releases the label at once.
[page] = await mount(); ended = false; openLabelSheet(page).then(() => { ended = true; });
ref = sendLabel(); await tick();
eq("a new QR module wait is pending", scripts.length, 2);
sheets.at(-1).close(); await tick();
eq("closed, history held: the wait goes on", [ended, history.length], [false, 1]);
fire("pagehide");
eq("then pagehide: the wait ends and nothing holds the label", [await collected(ref), ended, page.label], [true, true, null]);
history.shift()(); scripts[1].on.load(); await tick();
eq("the late history step and module answer draw nothing", sheets.at(-1).attrs.content.children.length, 0);
""", stubs=self.HELD_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_print_waits_for_both_qr_codes(self):
        out = run_app_node(self.SHEET_PREFIXES, r"""
const open = async wifi => { const [page] = await mount(), sheet = openLabelSheet(page); sendLabel(wifi); await tick(); qrHeld.shift()(); await sheet; return printButton().attrs; };
let print = await open("WIFI:T:WPA;S:SYNTH-AP;P:SYNTH;;");
eq("both QR codes: print enabled", [print.disabled, print.reason], [false, ""]);
print = await open("WIFI:T:WPA;S:;P:;;");
eq("no hotspot QR: print stays disabled with the reason", [print.disabled, print.reason], [true, dict.en["ui.hotspot_unconfigured"]]);
""", stubs=self.SHEET_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_gnss_row_is_marked_last_for_a_stale_fix_or_transport(self):
        # #118 fix 1, finding 3: the GNSS row says "Last" when the transport is not fresh or the fix itself is stale.
        out = run_app_node(PAGE_PREFIXES, r"""
const gnss = () => { const row = walk(main).find(node => node.tag === "div" && (node.children[0] || {}).attrs && node.children[0].attrs.text === "GNSS"); return row.lastChild.textContent; };
api.answer = path => path === "/status" ? """ + DEVICE_STATUS + r""" : {};
for (const [name, link, stale, last] of [["fresh transport, stale fix", "live", true, true], ["stale transport, fresh fix", "stale", false, true], ["both fresh", "live", false, false]]) {
  globalThis.testLink = link; store.state.live = {current_fix: {qual: 4, fix_status_text: "RTK_FIXED", sats: 17, fix_seq: 3, stale}};
  await mountDevice(resolveRoute("#device"), new AbortController().signal);
  eq(name, [gnss().startsWith("Last: "), gnss().includes("RTK_FIXED")], [last, true]);
}
""", stubs=PAGE_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_failed_status_keeps_the_page_with_a_retry(self):
        # #118 fix 1, finding 4: a failed /status read ends the mount without rejecting it; the access section and the
        # mobile sign-out stay, the status area offers a retry that fills status and connections.
        out = run_app_node(PAGE_PREFIXES, r"""
const status = """ + DEVICE_STATUS + r""";
let fail = true;
api.answer = path => { if (path === "/status" && fail) throw new Error("synthetic unreachable"); return path === "/status" ? status : {wifi_ssid: "Field"}; };
const owner = new AbortController();
let rejected = null;
await mountDevice(resolveRoute("#device"), owner.signal).catch(error => { rejected = error.message; });
const root = main.children[0], section = id => root.children.find(node => node.attrs["data-section"] === id);
const notice = walk(section("status")).find(node => (node.attrs || {})["data-notice"] === "status-unavailable");
eq("the mount resolves", rejected, null);
eq("the page stays with its sign-out", [root.isConnected, root.dataset.ready, walk(main).filter(node => "data-shell-signout" in (node.attrs || {})).length, textAll(section("access")).includes("192.0.2.1")], [true, "true", 1, true]);
eq("the status area shows a retryable error", [Boolean(notice), textAll(notice || {}).includes("The device status could not be read."), Boolean(notice && walk(notice).find(node => node.tag === "button" && node.attrs.handler))], [true, true, true]);
fail = false;
if (notice) await walk(notice).find(node => node.tag === "button" && node.attrs.handler).attrs.handler();
eq("retry fills status and connections", [textAll(section("status")).includes("RTK_FIXED"), walk(section("connections")).some(node => (node.attrs || {}).href === "/#device/connections/edit")], [true, true]);
""", stubs=PAGE_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_changes_link_opens_the_inline_notes(self):
        # #118 E4 (D10): focus "changes" lands on the status section with the notes open and loaded, at the mount and after
        # a successful status retry; without the focus nothing loads.
        notes = "# Changelog\n\n## V17.0.0 \u2013 2026-11-03\n\nA public change.\n\n### Web\n\n- One `item`\n  wrapped.\n"
        out = run_app_node(PAGE_PREFIXES + CHANGELOG_PREFIXES, r"""
const status = """ + DEVICE_STATUS + r""";
const reads = [];
document.body = {dataset: {assetVersion: "t1"}}; document.activeElement = document.body;
document.createTextNode = value => ({tag: "#text", attrs: {textRaw: value}, children: []});
globalThis.notice = (message, kind) => h("div", {class: "notice " + kind, textRaw: message});
ui.callout = (kind, content) => h("aside", {kind, textRaw: content});
api.text = async (path, options) => { reads.push(path); if (!options.signal) throw Error("no owner");
  return (""" + json.dumps(notes) + r"""); };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
const opened = root => walk(root).filter(node => node.tag === "details" && node.dataset.changelog === "");
let fail = false;
api.answer = path => { if (path === "/status" && fail) throw new Error("synthetic unreachable"); return path === "/status" ? status : {}; };
for (const [name, hash] of [["plain", "#device"], ["changes", "#device/changes"]]) {
  reads.length = 0; writes.length = 0;
  await mountDevice(resolveRoute(hash), new AbortController().signal); await settle();
  const root = main.children[0], [node] = opened(root), focus = name !== "plain";
  eq(name + " jump and scroll", [root.children[0].attrs.value, (root.children.find(item => item.attrs["data-section"] === "status") || {}).scrolled != null], ["status", focus]);
  eq(name + " open and loaded", [Boolean(node && node.attrs.open), reads.length, reads.every(path => path === "/changelog.txt?v=t1")], [focus, focus ? 1 : 0, true]);
  if (focus) eq(name + " notes rendered", [textAll(node).includes("A public change."), walk(node).some(item => item.tag === "li"), walk(node).some(item => item.tag === "code")], [true, true, true]);
}
reads.length = 0; fail = true;
await mountDevice(resolveRoute("#device/changes"), new AbortController().signal);
const root = main.children[0], notice = walk(root).find(node => (node.attrs || {})["data-notice"] === "status-unavailable");
eq("no notes before the status", [opened(root).length, reads.length], [0, 0]);
fail = false; await walk(notice).find(node => node.tag === "button" && node.attrs.handler).attrs.handler(); await settle();
const [node] = opened(root);
eq("retry opens and loads", [Boolean(node && node.attrs.open), reads.length, textAll(node || {}).includes("A public change.")], [true, 1, true]);
""", stubs=PAGE_STUB, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_fallback_route_round_trip_and_device_focuses(self):
        source = (Path(REPO) / "src/20-navigation.js").read_text()
        declarations = "\n".join(line for line in source.splitlines() if line.startswith(
            ("const MEASURE_ROUTE=", "const ROUTES=", "const BRIDGES=",
             "function bridgeRow(", "function resolveRoute(", "function routeHash(")))
        script = declarations + '\nconsole.log(JSON.stringify(["#device/connections/edit/fallback", "#device/access", "#device/connections/edit", "#device/changes"].map(resolveRoute)));'
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
        routes = json.loads(result.stdout)
        self.assertEqual([item["view"] for item in routes], ["connections-edit", "device", "connections-edit", "device"])
        self.assertEqual(routes[0]["params"], {"focus": "fallback"})
        self.assertEqual(routes[1]["params"], {"focus": "access"})
        self.assertEqual(routes[2]["params"], {})

    def test_profile_order_matches_actual_restore_mask_and_network_producer(self):
        from support import cfg, web
        import cfg_validation
        cases = json.loads((Path(REPO) / "tests/fixtures/m3_device_wifi_profiles.json").read_text())
        source = (Path(REPO) / "src/77-device-areas.js").read_text()
        connections = source[source.index("function fillConnectionsSection("):]
        expression = re.search(r",ssids=(.*?\.filter\(Boolean\))[,;]", connections).group(1)
        for case in cases:
            with self.subTest(case=case["name"]):
                values, kept, code, message = cfg.prepare_restore_change(case["config"])
                self.assertEqual((kept, code, message), ((), None, None))
                expected = [ssid for ssid, _ in cfg_validation.configured_networks(values)]
                self.assertEqual(expected, case["profiles"])
                api = {"wifi_ssid": values["wifi_ssid"],
                       "wifi_networks": web.masked_wifi_networks(values["wifi_networks"])}
                self.assertEqual(api, case["api"])
                script = "const config=JSON.parse(process.argv[1]);console.log(JSON.stringify(" + expression + "));"
                result = subprocess.run([NODE, "-e", script, json.dumps(api)], capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(result.stdout), expected)
                for profile in case["wifi"]["unseen"]:
                    self.assertEqual(expected[int(profile[8:]) - 1], case["missing"])

    def test_translation_keys_cover_new_states(self):
        source = (Path(REPO) / "i18n/75-device.js").read_text()
        data = json.loads(source[source.index("{"):source.rindex("}") + 1])
        self.assertEqual(set(data["en"]), set(data["de"]))
        for fragment in ("75-device", "77-device-areas"):
            keys = re.findall(r'deviceText\("([^"]+)"', (Path(REPO) / ("src/" + fragment + ".js")).read_text())
            for key in keys:
                self.assertTrue(data["en"]["device." + key])
                self.assertTrue(data["de"]["device." + key])
        for state in ("running", "confirmed", "reverted", "streaming", "disabled", "waiting_wifi", "connecting", "backoff"):
            self.assertIn("device." + state, data["de"])

    # device.<state> texts completed at run time by deviceState(value) and deviceText(trial.state).
    DEVICE_STATES = ("running", "confirmed", "reverted", "streaming", "disabled", "waiting_wifi", "connecting", "backoff",
                     "receiving", "waiting", "requested", "uart_error", "no_valid_epoch")

    def test_every_lane_key_is_referenced(self):
        # device. and maint. are run-time prefixes, so tests/test_i18n_unused.py cannot see an orphan below them.
        sources = "\n".join(path.read_text() for path in sorted((Path(REPO) / "src").glob("*.js")))
        named = set(re.findall(r'"([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)"', sources))
        named |= {"device." + key for key in re.findall(r'deviceText\("([a-z_]+)"', sources)}
        named |= {"maint." + key for key in re.findall(r'maintenanceText\("([a-z_]+)"', sources)}
        named |= {"maint." + key for key in json.loads(re.search(r"const MAINTENANCE_SCOPE=(\[[^\]]*\])", sources).group(1))}
        named |= {"device." + state for state in self.DEVICE_STATES}
        for fragment in ("75-device", "83-display", "87-changelog"):
            source = (Path(REPO) / ("i18n/" + fragment + ".js")).read_text()
            data = json.loads(source[source.index("{"):source.rindex("}") + 1])
            self.assertEqual(set(data["en"]), set(data["de"]), fragment)
            self.assertEqual(sorted(set(data["en"]) - named), [], fragment)

    def test_no_duplicate_transport_or_secret_attribute_owner(self):
        device = "\n".join((Path(REPO) / ("src/" + name)).read_text() for name in ("75-device.js", "77-device-areas.js"))
        owned = device[:device.index("async function deviceAccessWrite")] + device[device.index("function setTcpAuthentication"): ]
        self.assertNotIn("setInterval(", owned)
        self.assertNotIn("api/ui/live", device)
        self.assertNotIn("localStorage.setItem", device)
        boot = (Path(REPO) / "src/99-boot.js").read_text()
        self.assertNotIn("dataset.streamKey", boot)
        self.assertNotIn("dataset.manageStream", boot)
        self.assertNotIn("api.text", device)
        self.assertNotIn("changelog.txt", device)

    def test_browser_suite_is_discovered_and_import_safe(self):
        self.assertIn("device", [item[0] for item in browser_acceptance.discover_suites()])
        script = '''const assert=require("assert"),Module=require("module"),load=Module._load;
Module._load=function(name,...args){if(name==="playwright")throw Error("eager browser import");return load.call(this,name,...args);};
const suite=require("./tests/acceptance/75-device.js");assert.equal(typeof suite.main,"function");assert.deepEqual(suite.visualStates.map(state=>state.name),["device.overview"]);assert(suite.pendingVisualStates.length);'''
        subprocess.run([NODE, "-e", script], cwd=REPO, check=True, capture_output=True, text=True)
