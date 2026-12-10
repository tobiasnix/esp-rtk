# SPDX-License-Identifier: AGPL-3.0-only
"""Four-area shell contracts and exact protected transport baseline (#51)."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import unittest

from api_body_signal_contract import original_api_source
from accuracy_display_contract import original_accuracy_poll_source
from ui_fixtures import APP_CSS, APP_JS, without_field_setup_seams
from navigation_fixtures import AREA_PREFIXES, ROUTE_PREFIXES, multi_line_function, run_app_node
from support import ui

ROOT = Path(__file__).resolve().parents[1]


# Pathways whose owner lane has landed them at their target count; every lane adds its ids (#115: rules; #118: ntrip;
# #112 B2: why).
LANDED = {"rules", "ntrip", "export", "import", "new-project", "why", "stake-target"}


class TestShell(unittest.TestCase):
    def test_registered_pages_parents_and_complete_identifiers(self):
        out = run_app_node(AREA_PREFIXES, r'''
const routes={"measure/setup/rules":["field-setup","/#measure"],"device/connections/edit/ntrip":["connections-edit","/#device/connections"],"device/connections/edit":["connections-edit","/#device/connections"],
 "device/status":["device",undefined],"device/changes":["device",undefined],"device/diagnostics/log":["diagnostics","/#device"],
 "projects/p1/stakeout":["project","/#projects"],"projects/p1/stakeout/targets":["project","/#projects"],"measure/setup":["field-setup","/#measure"]};
for(const [path,[view,parent]] of Object.entries(routes)){const route=resolveRoute(path);eq(path,route.view,view);eq(path+" parent",(routeParent(route)||{}).href,parent);}
for(const [path,area] of [["measure","measure"],["measure/why","measure"],["measure/stakeout","measure"],["projects","projects"],["archive","projects"],["device","device"]]){const route=resolveRoute(path);eq(path+" area",route.root,area);eq(path+" parent",routeParent(route),null);}
const id="project-12345678-abcdef/a b",tid="so-0123456789/23/456";
const route=resolveRoute(routeHash("measure-stakeout",{rest:[tid]})),project=resolveRoute(routeHash("project",{id,focus:"stakeout"}));
eq("full tid",route.params.rest,[tid]);eq("field area",route.root,"measure");
eq("full id",[project.params.id,project.params.focus,project.root],[id,"stakeout","projects"]);eq("target parent hash",routeHash("project",{id:"p1",focus:"stakeout"}),"projects/p1/stakeout");
''')
        self.assertEqual(out["failures"], [])

    def test_direct_field_stakeout_link_has_a_back_target(self):
        # #113 B1: #measure/stakeout/<tid> is the field page's stakeout mode on that target, a root without Back.
        out = run_app_node(AREA_PREFIXES, r'''
const tid="so-0123456789/2/1",route=resolveRoute("measure/stakeout/"+encodeURIComponent(tid));
eq("mode page",[route.view,route.page,route.params.rest],["measure-stakeout","measure-stakeout",[tid]]);
eq("parent",routeParent(route),null);eq("a root",routeIsRoot(route),true);
const overview=resolveRoute("measure/stakeout");eq("overview root",[routeParent(overview),routeIsRoot(overview)],[null,true]);
''')
        self.assertEqual(out["failures"], [])

    def test_device_sections_have_no_bridge(self):
        # #118: the status and changelog are focuses of the device page.
        out = run_app_node(AREA_PREFIXES, r'''
const route=resolveRoute("#device/status");eq("status",[route.view,route.page,route.path,route.params],["device","device","device/status",{focus:"status"}]);
eq("no bridge row",[routeBridge(route),bridgeRow("device","status"),routeParent(route),routeIsRoot(route)],[null,null,null,true]);
eq("no view of its own",[routeHash("device-info",{}),"device-info" in ROUTE_META],["measure",false]);
eq("changes",[resolveRoute("#device/changes").view,resolveRoute("#device/changes").path],["device","device/changes"]);
eq("parent",routeParent(resolveRoute("device/changes")),null);
''')
        self.assertEqual(out["failures"], [])
        self.assertNotIn('"device-info"', (ROOT / "src/75-device.js").read_text() + (ROOT / "src/90-live-router.js").read_text())

    def test_header_has_pill_heading_and_one_action_slot(self):
        page = ui.APP_V2
        header = re.search(r'<header class="app-header">(.*?)</header>', page, re.S).group(1)
        for part in ('id="view-back"', 'id="view-kicker"', 'id="view-title"', 'id="view-title-action"', 'id="live-state"',
                     'id="header-extra"'):
            self.assertEqual(header.count(part), 1, part)
        self.assertNotIn('id="sign-out"', header)
        self.assertLess(header.index('id="view-title"'), header.index('id="view-title-action"'))
        self.assertLess(header.index('id="live-state"'), header.index('id="header-extra"'))
        sidebar = re.search(r'<aside class="app-sidebar"[^>]*>(.*?)</aside>', page, re.S).group(1)
        for part in ('id="sign-out"', 'id="sidebar-name"', 'id="sidebar-version"', 'id="device-summary"', 'id="desktop-nav"'):
            self.assertEqual(sidebar.count(part), 1, part)
        self.assertIn('class="header-action-label"', re.search(r'<button id="sign-out".*?</button>', sidebar, re.S).group(0))
        self.assertNotIn("aria-live", re.search(r'<div id="device-summary"[^>]*>', sidebar).group(0))
        self.assertNotIn('id="sign-out"', ui.APP_V2_LOGIN)
        css = APP_CSS
        for selector in (".mobile-nav a", ".sidebar-device", ".app-brand small"):
            rule = re.search(re.escape(selector) + r"\{([^}]*)\}", css).group(1)
            self.assertIn("font-size:var(--text-size-13)", rule, selector)
        self.assertNotIn("font-size:var(--text-size-12)", re.search(r"\.mobile-nav a\{([^}]*)\}", css).group(1))

    def test_sidebar_identity_keeps_last_values(self):
        out = run_app_node(("function sidebarIdentity(",), r'''
const nodes={"sidebar-name":{textContent:"RTK"},"sidebar-version":{textContent:""}};
globalThis.$=id=>nodes[id];globalThis.location={hostname:"local.test"};
sidebarIdentity({system:{display_name:"RTK-TEST",version:"17.0.0-rc8"}});
eq("identity",[nodes["sidebar-name"].textContent,nodes["sidebar-version"].textContent],["RTK-TEST","V17.0.0-rc8 · local.test"]);
sidebarIdentity({system:{}});sidebarIdentity(null);sidebarIdentity({});
eq("kept",[nodes["sidebar-name"].textContent,nodes["sidebar-version"].textContent],["RTK-TEST","V17.0.0-rc8 · local.test"]);
sidebarIdentity({system:{display_name:"<b>x</b>"}});eq("text only",nodes["sidebar-name"].textContent,"<b>x</b>");
''')
        self.assertEqual(out["failures"], [])
        update = next(line for line in APP_JS.split("\n") if line.startswith("function updateGlobalStatus("))
        self.assertTrue(update.startswith("function updateGlobalStatus(live){ingestFreshness(live);noteLiveAnswer(live);"))
        self.assertIn("\nstore.subscribe(state=>sidebarIdentity(state.live));\n", APP_JS)
        self.assertNotIn("innerHTML", next(line for line in APP_JS.split("\n") if line.startswith("function sidebarIdentity(")))

    def test_action_context_follows_the_mount_view(self):
        out = run_app_node(ROUTE_PREFIXES + ("function actionContext(",), r'''
for(const path of ["measure/stakeout","measure/stakeout/t1"])eq(path,actionContext(resolveRoute(path)),"stakeout");
// #113 A1: the stakeout tab is the project page (its own tab, no stakeout action context); A2: so is the import (a sheet there);
// B1: so is an old target page.
for(const path of ["measure","projects/p1","projects/p1/stakeout","projects/p1/stakeout/targets","projects/p1/stakeout/target/t1","projects/p1/import","projects/p1/stakeout/import","device","measure/why"])eq(path,actionContext(resolveRoute(path)),null);
eq("no route",actionContext(null),null);
''')
        self.assertEqual(out["failures"], [])
        components = (ROOT / "src/35-components.js").read_text()
        # Pin release (R-47): setActionBar derives the context from actionContext; no area test, no resize-time repair.
        self.assertNotIn('root==="stakeout"', components)
        bar = next(line for line in components.split("\n") if line.strip().startswith("setActionBar("))
        self.assertIn('if(actionContext(route))bottom.dataset.context="stakeout";else bottom.removeAttribute("data-context");', bar)
        self.assertNotIn("actionContext(store.state.route)", components)

    def test_route_ownership_carries_focus_and_handler_lifetime(self):
        components = (ROOT / "src/35-components.js").read_text()
        members = {line.strip().split("(")[0]: line.strip() for line in components.split("\n") if line.startswith("    ") and "(" in line}
        # beginRoute and the abort of its signal end the focus handler; finishRoute applies the focus rule for its owner only.
        self.assertIn("focusHandler=null;", members["beginRoute"])
        self.assertEqual(members["beginRoute"].count("focusHandler=null"), 2)
        finish = members["finishRoute"]
        self.assertLess(finish.index("if(owner!==signal"), finish.index("main.focus({preventScroll:true})"))
        # B (R-50): no focus move with a dialog open or while a Measure activation (statusRefs.activation) is in flight.
        self.assertIn('!overlay.querySelector("dialog[open]")', finish)
        self.assertIn('statusRefs&&statusRefs.activation', finish)
        self.assertNotIn("data-shell-info", components)
        self.assertNotIn('attributeFilter:["aria-busy"]', components)
        self.assertIn("navigate(path){return shellNavigate(path,focusHandler);}", components)

    def test_sign_out_never_uses_the_session_question(self):
        sign_out = next(line for line in APP_JS.split("\n") if line.startswith("async function shellSignOutRun("))
        for part in ("fieldSetupDirtyGuard(", "ui.confirm(", 'tr("shell.sign_out_unsaved"', "owner.departing=true", "logout()"):
            self.assertIn(part, sign_out)
        for part in (".ask(", "fieldSetupDocumentQuestion", "ui.sign_in_again", "api.request("):
            self.assertNotIn(part, sign_out)
        self.assertLess(sign_out.index("ui.confirm("), sign_out.index("logout()"))
        header = next(line for line in APP_JS.split("\n") if line.startswith("function headerSignOut("))
        self.assertIn("runButtonAction(button,shellSignOut,event)", header)
        callers = [path.name for path in sorted((ROOT / "src").glob("*.js"))
                   for line in path.read_text(encoding="utf-8").split("\n")
                   if "logout(" in line and not line.startswith("//")]
        self.assertEqual(sorted(callers), ["20-navigation.js", "75-device.js"])
        keys = ["shell.sign_out_unsaved", "shell.sign_out_discard", "shell.sign_out_stay"]
        out = run_app_node((), "out.en = " + json.dumps(keys) + ".map(key => dict.en[key]); out.de = " + json.dumps(keys) + ".map(key => dict.de[key]);")
        self.assertEqual(out["en"], ["Discard changes and sign out?", "Discard and sign out", "Stay"])
        # German wording reviewed in the plan (F2-6); the language policy keeps German prose out of test sources.
        self.assertTrue(all(out["de"]) and all(de != en for de, en in zip(out["de"], out["en"])))

    def test_sign_out_asks_its_own_question_before_the_session_ends(self):
        # Finding 1 (R-47): one pending sign-out for every control; after consent the draft stays (the owner is marked
        # departing, so the leave question is not asked again) and editing and navigation are inert until the DELETE settled.
        out = run_app_node(("let signOutRun=", "function shellSignOut(", "async function shellSignOutRun("), r'''
const calls=[];let answer=true,owner=null,finish=null;globalThis.leavingDocument=false;
globalThis.fieldSetupDirtyGuard=()=>owner&&!owner.departing?owner:null;
globalThis.logout=()=>{calls.push("logout");return new Promise((resolve,reject)=>{finish={resolve,reject};});};
globalThis.ui={confirm(options){calls.push(["confirm",options.title,options.confirmLabel,options.cancelLabel,options.danger,options.signal===owner.signal]);return{result:Promise.resolve(answer)};}};
// C1 (R-50): main, action strip, header, both navigations and the sidebar are locked; the activating control gets focus back.
const nodes={main:{inert:false},"shell-bottom":{inert:false},".app-header":{inert:false},"mobile-nav":{inert:false},".app-sidebar":{inert:false}};globalThis.main=nodes.main;globalThis.$=id=>nodes[id];globalThis.document={querySelector:selector=>nodes[selector]};
// S1 fix wave B4 (D8): while locked the app root is busy and one "Signing out" line is shown; both end when the lock is released.
// R-58 item 4: the explanation has its own slot outside the busy app (#shell-lock, a status region), never a feedback entry.
const app={busy:null,setAttribute(name,value){if(name==="aria-busy")this.busy=value;}},lock={textContent:""};globalThis.$=id=>id==="app"?app:id==="shell-lock"?lock:nodes[id];
globalThis.showFeedback=()=>calls.push("feedback");globalThis.dismissFeedback=()=>calls.push("feedback");
let focused=0;const control={isConnected:true,focus(){focused+=1;}},click={target:{closest:selector=>selector==="button"?control:null}};
const inert=()=>Object.values(nodes).map(node=>node.inert);
const make=extra=>Object.assign({signal:{},description:"Unsaved values",alive:()=>true,departing:false,discard(){calls.push("discard");}},extra);
const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
let run=shellSignOut();await tick();eq("clean asks nothing",calls,["logout"]);eq("clean locks",inert(),[true,true,true,true,true]);
globalThis.leavingDocument=true;finish.resolve();await run;eq("leaving keeps the lock",inert(),[true,true,true,true,true]);globalThis.leavingDocument=false;Object.values(nodes).forEach(node=>{node.inert=false;});calls.length=0;
owner=make();answer=false;await shellSignOut();eq("stay",calls,[["confirm","shell.sign_out_unsaved","shell.sign_out_discard","shell.sign_out_stay",true,true]]);eq("stay unlocked",[inert(),owner.departing],[[false,false,false,false,false],false]);calls.length=0;
answer=true;run=shellSignOut(click);const second=shellSignOut(click);await tick();
eq("one transaction",[run===second,calls.filter(call=>call==="logout").length,calls.filter(call=>Array.isArray(call)).length],[true,1,1]);
eq("consent keeps the draft and locks",[calls.includes("discard"),owner.departing,inert()],[false,true,[true,true,true,true,true]]);
eq("locked says why",[app.busy,lock.textContent,calls.includes("feedback")],["true","shell.signing_out",false]);
eq("no second leave question",fieldSetupDirtyGuard(),null);
finish.reject(new Error("refused"));let failure=null;try{await run;}catch(error){failure=error.message;}
await tick();eq("failure releases",[failure,owner.departing,inert(),calls.includes("discard"),focused],["refused",false,[false,false,false,false,false],false,1]);
eq("released clears why",[app.busy,lock.textContent],["false",""]);
calls.length=0;run=shellSignOut();await tick();eq("usable again",calls.filter(call=>call==="logout").length,1);finish.reject(new Error("x"));await run.catch(()=>{});
owner=make({question:{}});calls.length=0;await shellSignOut();eq("open question",calls,[]);
owner=make({claim:"document"});await shellSignOut();eq("leaving",calls,[]);
owner=make({alive:()=>false});answer=true;await shellSignOut();eq("owner gone",calls.length,1);
''', stubs="const tr=(key,fallback)=>key;", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_sidebar_needs_width_and_height(self):
        css = APP_CSS
        self.assertIn("--sidebar:200px", css)
        wide = css[css.index("@media(min-width:900px) and (min-height:500px){"):]
        self.assertIn("grid-template-columns:var(--sidebar) minmax(0,1fr)", wide[:wide.index("\n}")])
        short = css[css.index("@media(max-height:499px){"):]
        short = short[:short.index("\n}")]
        for part in (".app-header{position:static", ".mobile-nav{position:static", ".shell-bottom{position:static"):
            self.assertIn(part, short)
        self.assertIn("html[data-layout] #app-main{max-width:none}", css)
        # C3 (R-50): the page layout sits on the root element and the served page starts as the Field page (the start
        # route), so the first paint needs no script; the short-screen rules need no :has().
        self.assertIn('<html lang="en" data-layout="field">', ui.APP_V2)
        short_rules = css[css.index("@media(max-height:499px){"):]
        self.assertNotIn(":has(", short_rules[:short_rules.index("\n}")])
        self.assertIn("html:not([data-layout=field]){scroll-padding-block:var(--space-8)}", css)
        self.assertIn(".app-shell{--field-cols:1;", css)
        self.assertRegex(css, r"@media\(min-width:900px\)\{\.app-shell\{--field-cols:2\}")
        self.assertRegex(css, r"@media\(min-width:1180px\)\{\.app-shell\{--field-cols:3\}")
        self.assertRegex(css, r"@media\(min-width:900px\)\{\.action-sheet\{margin:auto;border-radius:var\(--radius-24\)\}")
        # The shell itself never uses the old 400 px boundary; the kit jump bar (styles/20-components.css, #109) still
        # does and is a hand-off to the kit owner (its sticky top should follow the same 499 px boundary).
        self.assertNotIn("max-height:400px", (ROOT / "styles/10-shell.css").read_text())
        self.assertIn('[data-slot="readiness"],.readiness-hero', (ROOT / "src/35-components.js").read_text())

    # Selectors the shell owns; every block of theirs keeps the side insets in env() (Task 5, Codex r2 c).
    SHELL_EDGES = (".app-header", ".mobile-nav", ".shell-bottom", ".app-sidebar", ".skip-link", ".skip-link:focus",
                   ".connection-banner", ".sheet-form")
    # Foreign fixed/sticky rules that do not meet the top/bottom rule; each entry names its lane and reason.
    SAFE_AREA_EXEMPT = {}
    # The sidebar's right side is its inner edge next to the workspace, never a screen edge.

    def test_fixed_chrome_respects_safe_areas(self):
        css = re.sub(r"/\*.*?\*/", "", APP_CSS, flags=re.S)
        blocks, media = [], None
        for match in re.finditer(r"(@media[^{]*)\{|([^{}]+)\{([^{}]*)\}|\}", css):
            if match.group(1):
                media = match.group(1).strip()
            elif match.group(2) is not None:
                for selector in match.group(2).split(","):
                    blocks.append((selector.strip(), media, match.group(3)))
            else:
                media = None

        def declarations(body):
            return [(part.split(":", 1)[0].strip(), part.split(":", 1)[1].strip()) for part in body.split(";") if ":" in part]

        def words(value):
            parts, depth, current = [], 0, ""
            for char in value:
                depth += char == "("
                depth -= char == ")"
                if char == " " and depth == 0:
                    parts.append(current)
                    current = ""
                else:
                    current += char
            return [part for part in parts + [current] if part]

        def sides(name, value):
            if name == "padding":
                v = words(value)
                top, right, bottom, left = (v * 4 if len(v) == 1 else [v[0], v[1], v[0], v[1]] if len(v) == 2
                                            else [v[0], v[1], v[2], v[1]] if len(v) == 3 else v)[:4]
                return {"top": top, "right": right, "bottom": bottom, "left": left}
            if name == "padding-inline":
                v = words(value)
                return {"left": v[0], "right": v[-1]}
            if name.startswith("padding-"):
                return {name[8:]: value}
            return {}

        safe = lambda value, side: "env(safe-area-inset-" + side + ")" in value or re.fullmatch(r"0(px)?", value.strip()) is not None
        positioned = {selector for selector, _, body in blocks if re.search(r"(^|;)position:(fixed|sticky)", body)}
        problems, effective = [], {}
        for selector, where, body in blocks:
            values = dict(declarations(body))
            if selector in positioned and selector not in self.SAFE_AREA_EXEMPT and selector not in self.SHELL_EDGES:
                for side in ("top", "bottom"):
                    value = values.get(side)
                    if value is None or value == "auto" or value.startswith("-"):
                        continue
                    if not (safe(value, side) or side == "top" and "var(--shell-header-space" in value):
                        problems.append((selector, where, side, value))
            if selector in self.SHELL_EDGES:
                slot = effective.setdefault((selector, where), {})
                for name, value in declarations(body):
                    if name in ("top", "bottom", "left", "right"):
                        slot[name] = value
                    for side, part in sides(name, value).items():
                        slot["padding-" + side] = part
        for (selector, where), slot in effective.items():
            for side in ("top", "bottom", "left", "right"):
                value = slot.get(side)
                if value is not None and value != "auto" and not value.startswith("-") and not safe(value, side) and not (side == "top" and "var(--shell-header-space" in value):
                    problems.append((selector, where, side, value))
                if value is not None and re.fullmatch(r"0(px)?", value) and not safe(slot.get("padding-" + side, "x"), side):
                    problems.append((selector, where, "padding-" + side + " at the edge", slot.get("padding-" + side)))
                # A full-width edge (no own inset on this side) keeps its content inside the safe area by padding.
                padding = slot.get("padding-" + side)
                edge = selector in positioned or selector == ".connection-banner"
                if edge and padding is not None and side in ("left", "right") and not any("env(" in (slot.get(other) or "") for other in ("left", "right")) and not safe(padding, side) and (selector, side) != (".app-sidebar", "right"):
                    problems.append((selector, where, "padding-" + side, padding))
        self.assertEqual(problems, [])
        for name in (".app-header", ".mobile-nav", ".shell-bottom"):
            text = " ".join(body for selector, _, body in blocks if selector == name)
            self.assertIn("env(safe-area-inset-left)", text, name)
            self.assertIn("env(safe-area-inset-right)", text, name)
        last_left = [value for selector, _, body in blocks if selector == ".skip-link" for name, value in declarations(body) if name == "left"][-1]
        self.assertIn("env(safe-area-inset-left)", last_left)
        self.assertIn("env(safe-area-inset-top)", [value for selector, _, body in blocks if selector == ".skip-link:focus" for name, value in declarations(body) if name == "top"][-1])
        self.assertIn("env(safe-area-inset-bottom)", " ".join(body for selector, _, body in blocks if selector == ".sheet-form"))
        # .imagery-attribution (30-m2-1.css) is no longer fixed (position:relative in the map grid), so it needs no inset.
        self.assertNotIn(".imagery-attribution", positioned)

    PILL_PREFIXES = ("const tr=", "const trText=", "const fmt=", "const decimalText=", "const formatAge=", "const fixLabel=",
                     "const MEASURE_ROUTE=", "let activeController=", "const LINK_SYMBOL=", "function livePollIntervalMs(",
                     "function pillState(", "function pillGate(", "let staleSinceSeq=", "function fixFreshness(", "const FIX_STALE_AFTER_MS=", "let pillEpoch=", "function pillFresh(",
                     "function fixIsUsable(", "function fixIsStale(", "function ingestFreshness(", "const LIVE_DELAYED_MS=",
                     "function noteLiveAnswer(", "function liveAgeMs(", "function liveLinkState(", "function liveView(",
                     "function currentAccuracy(", "function accuracyValue(", "function previousAccuracy(",
                     "function displayAccuracy(")
    PILL_STUBS = r"""
const nodes = {};
const node = () => ({className: "", dataset: {}, title: "", textContent: "", attrs: {}, setAttribute(name, value) { this.attrs[name] = value; }});
const parts = {};
const $ = id => nodes[id] || (nodes[id] = Object.assign(node(), {querySelector: selector => parts[selector] || (parts[selector] = node())}));
const correctionsCause = () => null, gateRows = live => live.rows || [], routeStartupLabel = () => "", localText = text => text;
const formatClock = s => String(s), currentRoute = () => ({view: "measure", path: "measure"}), RTCM_EPOCH_WARN_SEC = 5;
const capacityEstimate = {reset() {}}, updateCapacityPanel = () => {}, store = {state: {}}, connectionBanner = () => {};
"""

    def test_full_pill_text_under_node(self):
        out = run_app_node(self.PILL_PREFIXES, r"""
let seq = 0;
const packet = (age, extra = {}) => Object.assign({current_fix: {fix_age_ms: 0, fix_status_text: "FIX", sats: 25, fix_seq: ++seq, correction_age_sec: age},
  rtcm: {epoch_age_sec: 0.2}, current_quality: {accepted: true}}, extra);
const text = () => parts.b.textContent + " · " + parts[".pill-word"].textContent + parts[".pill-value"].textContent + parts[".pill-more"].textContent;
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  updateGlobalStatus(packet(1));
  out[language + "-normal"] = text();
  updateGlobalStatus(packet(null));
  out[language + "-unknown"] = text();
  updateGlobalStatus(Object.assign(packet(1), {current_quality: {accepted: false}}));
  out[language + "-label"] = $("live-state").attrs["aria-label"];
  out[language + "-gate"] = parts.b.dataset.gate === undefined;
  const seen = packet(1);
  updateGlobalStatus(seen);
  liveFailure = "Device unreachable";  // the transport failed (R-58 item 2)
  liveAt = performance.now() - 12000;
  updateGlobalStatus(seen);
  out[language + "-lost"] = [text(), $("live-state").dataset.link];
  liveFailure = null;
}
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["en-normal"], "FIX · Corrections 1.0 s · 25 sat")
        self.assertEqual(out["de-normal"], "FIX · Korrekturen 1,0 s · 25 Sat")
        self.assertEqual(out["de-unknown"], "FIX · Korrekturen — · 25 Sat")
        self.assertEqual(out["de-lost"], ["getrennt · vor 12 s", "error"])
        self.assertEqual(out["en-lost"], ["disconnected · 12 s ago", "error"])
        self.assertIn("Open status", out["en-label"])
        self.assertIn("measurement blocked", out["en-label"])
        self.assertTrue(out["en-gate"] and out["de-gate"])
        # S1 fix wave A5: the word and the satellites are real spans (shown from 900 px), never CSS content from attributes.
        self.assertNotIn("attr(data-word)", APP_CSS)
        self.assertNotIn("attr(data-sats)", APP_CSS)

    def test_pill_corrections_are_the_receiver_age(self):
        # S1 fix wave A1: "Corrections" in the pill is current_fix.correction_age_sec (as on Measure and stakeout), never
        # the RTCM epoch age (that one stays labelled as link latency in the accessible name).
        out = run_app_node(self.PILL_PREFIXES, r"""
const live = {current_fix: {fix_age_ms: 0, qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: 1, correction_age_sec: 7},
  rtcm: {epoch_age_sec: 0.2}, current_quality: {accepted: true}};
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  updateGlobalStatus(live);
  out[language] = [parts[".pill-value"].textContent, fmt(live.current_fix.correction_age_sec, 1) + " s", $("live-state").attrs["aria-label"]];
}
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["en"][:2], ["7.0 s", "7.0 s"])
        self.assertEqual(out["de"][:2], ["7,0 s", "7,0 s"])
        self.assertIn("Corrections 7.0 s", out["en"][2])
        self.assertNotIn("0.2", out["en"][2])

    def test_page_errors_never_disconnect_the_pill(self):
        # R-63 item 2: the link state comes only from the age of the last accepted frame, plus the browser offline event as
        # the one immediate signal; no page result (failed mount, map, log, "Device unreachable") sets or clears it.
        out = run_app_node(self.PILL_PREFIXES + ("function setConnection(", 'addEventListener("offline",'), r"""
let seq = 0;
const frame = () => (store.state.live = {current_fix: {qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: ++seq, fix_age_ms: 0, correction_age_sec: 1}, current_quality: {accepted: true}});
const look = () => [$("live-state").dataset.link, parts.b.textContent];
updateGlobalStatus(frame());
for (const label of ["Corrections interrupted", "Project not found", "Map update failed", "Log update failed", "Device unreachable"]) {
  pollBusy = label === "Device unreachable";
  setConnection(label, "error");
  out[label] = look();
}
pollBusy = false;
out.flapping = [];
for (let i = 0; i < 4; i++) { setConnection("Log update failed", "error"); out.flapping.push(look()[0]); updateGlobalStatus(frame()); out.flapping.push(look()[0]); }
const silent = ms => { liveAt = performance.now() - ms; updateGlobalStatus(store.state.live); return pillState(liveView(2000), store.state.live); };
out.silence = [silent(2000), silent(4000), silent(11000)];
out.slow = [11000, 13500].map(ms => { liveAt = performance.now() - ms; return pillState(liveView(5000), store.state.live); });
updateGlobalStatus(frame()); out.resumed = look();
handlers.offline(); setConnection("Offline — waiting", "error"); out.offline = [look(), $("live-state").title];
setConnection("Connection restored", "warn"); updateGlobalStatus(store.state.live); out.stillOffline = look();
updateGlobalStatus(frame()); out.cleared = look();
""", stubs=self.PILL_STUBS + "const handlers = {}; globalThis.addEventListener = (type, fn) => { handlers[type] = fn; };\n" + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        for label in ("Corrections interrupted", "Project not found", "Map update failed", "Log update failed", "Device unreachable"):
            self.assertEqual(out[label], ["live", "RTK FIXED"], label)
        self.assertEqual(out["flapping"], ["live"] * 8, "recurring page failures with healthy frames never flap")
        self.assertEqual(out["silence"], ["live", "held", "lost"], "2 s route: held from 3 s, disconnected from 10 s")
        self.assertEqual(out["slow"], ["held", "lost"], "5 s route: disconnected from 13 s")
        self.assertEqual(out["resumed"], ["live", "RTK FIXED"])
        self.assertEqual(out["offline"][0], ["error", "disconnected"])
        self.assertIn("Offline", out["offline"][1])
        self.assertEqual(out["stillOffline"], ["error", "disconnected"], "only an accepted frame clears the offline state")
        self.assertEqual(out["cleared"], ["live", "RTK FIXED"])

    def test_pill_recording_mark_needs_a_live_pill(self):
        # #149: a recording line or a running point measurement turns the live dot into the dictionary's mark; held,
        # disconnected, stale or before the first frame the pill keeps its own glyph (no claim without fresh device data).
        out = run_app_node(self.PILL_PREFIXES, r"""
let seq = 0;
const frame = (line, extra = {}) => (store.state.live = Object.assign({current_fix: {qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: ++seq, fix_age_ms: 0, correction_age_sec: 1}, current_quality: {accepted: true}, active_line: line}, extra));
const rec = {id: 1, name: "L", state: "recording", recording_sec: 5, vertex_count: 3}, mark = () => parts.span.textContent, name = () => $("live-state").attrs["aria-label"];
const silent = ms => { liveAt = performance.now() - ms; updateGlobalStatus(store.state.live); return [$("live-state").dataset.link, mark()]; };
updateGlobalStatus(null); out.boot = mark();
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const o = out[language] = {word: RtkI18n.t("shell.pill_rec"), recording: localText("Recording")};
  updateGlobalStatus(frame(null)); o.idle = mark();
  updateGlobalStatus(frame(rec)); o.on = mark(); o.name = name();
  updateGlobalStatus(frame(Object.assign({}, rec, {vertex_count: 4}))); o.namePoint = name();
  o.held = silent(4000); o.heldName = name(); o.lost = silent(11000);
  updateGlobalStatus(frame(null)); o.ended = mark();
  silent(11000); store.state.live = Object.assign({}, store.state.live, {active_line: rec}); o.lostThenStart = silent(12000);
  updateGlobalStatus(frame(rec)); o.back = mark();
  updateGlobalStatus(frame(Object.assign({}, rec, {state: "paused"}))); o.paused = mark();
  updateGlobalStatus(frame(null, {measurement_progress: {active: true, elapsed_sec: 2}})); o.point = mark();
  updateGlobalStatus(frame(rec, {current_fix: {qual: 4, fix_seq: ++seq, fix_age_ms: 9000, stale: true}})); o.staleFix = [$("live-state").dataset.link, mark()];
}
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["boot"], "◌")
        for language, word in (("en", "REC"), ("de", "REC")):
            o = out[language]
            self.assertEqual(o["word"], word, language)
            self.assertEqual([o["idle"], o["on"], o["ended"], o["back"], o["paused"], o["point"]], ["●", word, "●", word, "●", word], language)
            self.assertEqual([o["held"], o["lost"], o["lostThenStart"], o["staleFix"]], [["held", "◐"], ["lost", "○"], ["lost", "○"], ["held", "◐"]], language)
            # Screen readers: the name says it once (the existing activity text), a new point does not rename the pill,
            # and a held pill no longer names the recording.
            self.assertEqual(o["name"].count(o["recording"]), 1, language)
            self.assertEqual(o["namePoint"], o["name"], language)
            self.assertNotIn(o["recording"], o["heldName"], language)

    def test_pill_holds_values_from_three_seconds(self):
        # S1 fix wave A3 (D12): from 3 s without an accepted frame the fix word, correction age and satellites are held
        # (neutral, with their age, never ok); from 10 s the pill reads disconnected.
        out = run_app_node(self.PILL_PREFIXES, r"""
const live = {current_fix: {fix_age_ms: 0, qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: 1, correction_age_sec: 1}, current_quality: {accepted: true}};
let seq = 0;
const look = () => ({link: $("live-state").dataset.link, cls: $("live-state").className, symbol: parts.span.textContent,
  label: parts.b.textContent, word: parts[".pill-word"].textContent, value: parts[".pill-value"].textContent,
  more: parts[".pill-more"].textContent, name: $("live-state").attrs["aria-label"],
  heldText: trText("format.held", "previous · {age}", {age: formatAge(6000)})});
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const seconds of [0, 2, 6, 12]) {
    // R-58: the fix epoch ages (a fix this old arrives); 12 s also has no frame for 12 s, so the link is lost.
    const frame = Object.assign({}, live, {current_fix: Object.assign({}, live.current_fix, {fix_seq: ++seq, fix_age_ms: seconds * 1000})});
    updateGlobalStatus(frame);
    if (seconds > 10) { liveAt = performance.now() - seconds * 1000; updateGlobalStatus(frame); }
    out[language + seconds] = look();
  }
}
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        for language in ("en", "de"):
            for seconds in (0, 2):
                current = out[language + str(seconds)]
                self.assertEqual((current["link"], current["cls"], current["symbol"]), ("live", "live-state ok", "●"))
                self.assertTrue(current["more"].endswith("20 sat" if language == "en" else "20 Sat"), current)
            held = out[language + "6"]
            self.assertEqual((held["link"], held["cls"], held["symbol"], held["label"], held["word"], held["more"]),
                             ("held", "live-state na", "◐", "RTK FIXED", "", ""))
            self.assertEqual(held["value"], "6 s ago" if language == "en" else "vor 6 s")
            self.assertIn(held["heldText"], held["name"])
            if language == "en":
                self.assertEqual(held["heldText"], "previous · 6 s ago")
            lost = out[language + "12"]
            self.assertEqual((lost["link"], lost["cls"], lost["symbol"]), ("lost", "live-state error", "○"))
            self.assertEqual(lost["label"], "disconnected" if language == "en" else "getrennt")
            self.assertEqual(lost["value"], "12 s ago" if language == "en" else "vor 12 s")
            if language == "en":
                self.assertIn("No data", lost["name"])  # the lost link word names a silent link

    def test_pill_dot_follows_fix_quality_and_glyph_carries_the_link(self):
        # S1 fix wave A4: connected, the dot takes the fix quality (fixed ok, float warning, DGPS/single/none critical);
        # never green without a fixed, current position. Connecting and held differ by glyph and word, not colour only.
        out = run_app_node(self.PILL_PREFIXES, r"""
updateGlobalStatus(null);
out.connecting = [$("live-state").dataset.link, $("live-state").className, parts.span.textContent, parts.b.textContent];
let seq = 1;
for (const qual of [4, 5, 2, 1, 0]) {
  updateGlobalStatus({current_fix: {fix_age_ms: 0, qual, sats: 12, fix_seq: seq++, correction_age_sec: 1}, current_quality: {accepted: true}});
  out["q" + qual] = [$("live-state").dataset.link, $("live-state").className, parts.span.textContent];
}
updateGlobalStatus({current_fix: {fix_age_ms: 0, qual: 4, sats: 12, fix_seq: seq++, stale: true}, current_quality: {accepted: true}});
out.stale = [$("live-state").className, parts.b.textContent];
liveAt = performance.now() - 4000;
updateGlobalStatus(store.state.live);
out.held = [$("live-state").dataset.link, $("live-state").className, parts.span.textContent];
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["connecting"], ["connecting", "live-state warn", "◌", "Connecting"])
        self.assertEqual(out["q4"], ["live", "live-state ok", "●"])
        self.assertEqual(out["q5"], ["live", "live-state warn", "●"])
        for qual in (2, 1, 0):
            self.assertEqual(out["q" + str(qual)], ["live", "live-state bad", "●"], qual)
        self.assertEqual(out["stale"], ["live-state na", "Position outdated"])  # R-58: a stale fix is held
        self.assertEqual(out["held"], ["held", "live-state na", "◐"])

    def test_pill_freshness_follows_the_fix_epoch(self):
        # R-58 item 1: the pill ages the fix epoch (fix_age_ms, fix_seq, boot) like the D12 registry, not the arrival of an object.
        out = run_app_node(self.PILL_PREFIXES, r"""
const look = () => [$("live-state").dataset.link, $("live-state").className, parts[".pill-value"].textContent];
const frame = (seq, age, extra = {}) => ({current_fix: Object.assign({qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: seq,
  fix_age_ms: age, stale: false, correction_age_sec: 1}, extra), current_quality: {accepted: true}, system: {boot_id: "b1"}});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
// (1) A fix already 2.5 s old, repainted 600 ms later, is held (3.1 s), never ok.
const old = frame(1, 2500);
updateGlobalStatus(old); out.first = look();
await sleep(650); updateGlobalStatus(old); out.repaint = look();
// (2) A new object for the same epoch (same fix_seq, younger fix_age_ms) does not rejuvenate the pill.
updateGlobalStatus(frame(1, 0)); out.same = look();
// A larger fix_seq starts a new epoch.
updateGlobalStatus(frame(2, 0)); out.next = look();
// (3) A fresh frame carrying a stale fix shows its values as held with their age.
updateGlobalStatus(frame(3, 9000, {stale: true})); out.stale = look().concat(parts.b.textContent, parts[".pill-word"].textContent, parts[".pill-more"].textContent);
// (4) An unknown correction age is neutral.
updateGlobalStatus(frame(4, 0, {correction_age_sec: null})); out.unknown = look();
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("), asynchronous=True)
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["first"], ["live", "live-state ok", "1.0 s"])
        self.assertEqual(out["repaint"], ["held", "live-state na", "3 s ago"])
        self.assertEqual(out["same"][0], "held")
        self.assertEqual(out["next"], ["live", "live-state ok", "1.0 s"])
        self.assertEqual(out["stale"], ["held", "live-state na", "9 s ago", "Position outdated", "", ""])
        self.assertEqual(out["unknown"], ["live", "live-state na", "—"])

    def test_lost_link_outranks_the_startup_snapshot(self):
        # Finding 4 (R-47): a connection error or a lost link wins over the storage startup branch; nothing held looks live.
        out = run_app_node(self.PILL_PREFIXES, r"""
const startup = {current_fix: {fix_age_ms: 0, qual: 4, fix_status_text: "RTK_FIXED", sats: 20, fix_seq: 1}, rtcm: {epoch_age_sec: 1},
  tracking_startup: {state: "loading"}};
updateGlobalStatus(startup);
out.startup = [parts.b.textContent, $("live-state").dataset.link];
liveFailure = "Device unreachable";  // the transport failed (R-58 item 2)
updateGlobalStatus(startup);
out.error = [parts.b.textContent, $("live-state").dataset.link, $("live-state").className, parts[".pill-value"].textContent];
liveFailure = null;
liveAt = performance.now() - 20000;
updateGlobalStatus(startup);
out.lost = [parts.b.textContent, $("live-state").dataset.link, parts[".pill-value"].textContent];
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["startup"], ["RTK FIXED", "live"])
        self.assertEqual(out["error"], ["disconnected", "error", "live-state error", "0 s ago"])
        self.assertEqual(out["lost"], ["disconnected", "lost", "20 s ago"])

    def test_pill_name_carries_what_it_shows(self):
        # Finding 5 (R-47): the accessible name repeats the visible line (fix, correction age, satellites) and the link
        # state; an unchanged name is not written again, so assistive technology hears no churn.
        out = run_app_node(self.PILL_PREFIXES, r"""
let writes = 0;
const target = $("live-state"), set = target.setAttribute.bind(target);
target.setAttribute = (name, value) => { if (name === "aria-label") writes += 1; set(name, value); };
const live = {current_fix: {fix_age_ms: 0, qual: 4, fix_status_text: "RTK_FIXED", sats: 25, fix_seq: 1, correction_age_sec: 1}, rtcm: {epoch_age_sec: 1}, current_quality: {accepted: true}};
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  updateGlobalStatus(live);
  out[language] = target.attrs["aria-label"];
}
const before = writes;
updateGlobalStatus(live);
updateGlobalStatus(live);
out.rewrites = writes - before;
// S1 fix wave A5: the title is the name without the purpose (no second, different text); the startup branch names the purpose too.
RtkI18n.setLanguage("en");
updateGlobalStatus(live);
out.title = target.title;
updateGlobalStatus(Object.assign({}, live, {current_fix: Object.assign({}, live.current_fix, {fix_seq: 2}), tracking_startup: {state: "loading"}, current_quality: {accepted: false}}));
out.startup = target.attrs["aria-label"];
out.startupTitle = target.title;
""", stubs=self.PILL_STUBS + multi_line_function("function updateGlobalStatus("))
        self.assertEqual(out["failures"], [])
        self.assertTrue(out["en"].startswith("RTK FIXED · Corrections 1.0 s · 25 sat · Live"), out["en"])
        self.assertIn("1,0 s", out["de"])
        self.assertIn("25 Sat", out["de"])
        self.assertEqual(out["rewrites"], 0)
        for name in (out["en"], out["startup"]):
            self.assertTrue(name.endswith(". Open status"), name)
            self.assertEqual(name.count("Open status"), 1, name)
        self.assertIn("Loading survey storage", out["startup"])
        self.assertNotIn("measurement blocked", out["startup"])
        self.assertEqual(out["title"] + ". Open status", out["en"])
        self.assertEqual(out["startupTitle"] + ". Open status", out["startup"])

    def test_pill_never_reads_held_values(self):
        for prefix in ("function updateGlobalStatus(",):
            body = multi_line_function(prefix)
            for name in ("holdValue(", "holdLiveMetrics(", "liveHold", "heldMetric(", "liveMetricModel("):
                self.assertNotIn(name, body, prefix + " " + name)

    def test_desktop_action_bar_stays_inside_the_insets(self):
        # Finding 7 (R-47): centre and width of the desktop action bar come from the same inset-reduced workspace; the
        # full-height sidebar pads the bottom inset; the fixed bar's height leaves the bottom inset free.
        css = APP_CSS
        wide = css[css.index("@media(min-width:900px) and (min-height:500px){"):]
        wide = wide[:wide.index("\n}")]
        bar = dict(part.split(":", 1) for part in re.search(r"\n\.shell-bottom\{([^}]*)\}", wide).group(1).split(";"))

        def value(expression, width, left, right):
            text = expression.replace("calc(", "(").replace("var(--sidebar)", "200").replace("var(--space-24)", "24")
            text = text.replace("env(safe-area-inset-left)", str(left)).replace("env(safe-area-inset-right)", str(right))
            text = text.replace("100%", str(width))
            self.assertRegex(text, r"^[0-9+\-*/(). ,minax]+$", expression)
            return eval(text, {"__builtins__": {}}, {"min": min, "max": max})

        for width, left, right in ((1024, 44, 0), (1024, 0, 44), (1280, 44, 44), (900, 0, 0)):
            centre, size = value(bar["left"], width, left, right), value(bar["width"], width, left, right)
            self.assertLessEqual(centre + size / 2, width - right + 0.5, (width, left, right))
            self.assertGreaterEqual(centre - size / 2, 200 + left - 0.5, (width, left, right))
        sidebar = re.search(r"\.app-sidebar\{([^}]*)\}", wide).group(1)
        self.assertIn("env(safe-area-inset-bottom)", re.search(r"padding:([^;]*)", sidebar).group(1))
        fixed = re.search(r"\n\.shell-bottom\{position:fixed;([^}]*)\}", css).group(1)
        self.assertIn("env(safe-area-inset-bottom)", re.search(r"max-height:([^;]*)", fixed).group(1))

    def test_slots_dom_order_and_single_announcement_region(self):
        page = ui.APP_V2
        order = ['class="app-header"', 'id="shell-connection"', 'id="shell-capacity"', 'id="feedback-dock"', 'id="overlay-root"', '<main',
                 'id="shell-capture"', 'id="shell-action-bar"', 'id="mobile-nav"', 'class="app-sidebar"']
        indices = [page.index(part) for part in order]
        self.assertEqual(indices, sorted(indices))
        # #110 Task 8: the connection banner slot under the header (content and reconnect owned by #114, R-17 first cut);
        # S1 fix wave D1: the hidden slot is a status region (role=status is the contract), without its own aria-live.
        banner = re.search(r'<section id="shell-connection"[^>]*>', page).group(0)
        self.assertNotIn("aria-live", banner)
        self.assertIn('role="status"', banner)
        self.assertIn(" hidden", banner)
        # #112 M2 (finding 16): the capacity pause banner follows the connection banner; it has no live role of its own, the
        # announcement is the feedback model's (one announcement path).
        capacity = re.search(r'<section id="shell-capacity"[^>]*>', page).group(0)
        self.assertNotIn("aria-live", capacity)
        self.assertNotIn("role=", capacity)
        self.assertIn(" hidden", capacity)
        for slot in ("header-end", "capture", "action-bar", "flow-notices", "connection", "capacity"):
            self.assertEqual(page.count('data-slot="' + slot + '"'), 1)
        self.assertEqual(page.count('id="rtk-feedback-live"'), 1)
        self.assertNotIn('data-slot="capture" aria-live=', page)

    def test_transport_functions_and_stream_implementation_are_unchanged(self):
        baseline = json.loads((ROOT / "tests/fixtures/m3_shell_transport.json").read_text())
        for key, expected in baseline["sha256"].items():
            name, _, prefix = key.partition("|")
            source = without_field_setup_seams(self,name,(ROOT / name).read_text())
            if name == "src/15-store-api.js":
                source = original_api_source(source)
            if name == "src/90-live-router.js":
                source = original_accuracy_poll_source(source)
            if prefix:
                start = source.index(prefix)
                line = source[start:source.index("\n", start)]
                source = source[start:source.index("\n}\n", start) + 2] if line.endswith("{") else line
            if name == "src/15-store-api.js" and not prefix:
                # Root-authorized optional #61 field; every other byte remains frozen.
                seam = 'if(payload&&payload.measurement_refusal&&typeof payload.measurement_refusal==="object"&&!Array.isArray(payload.measurement_refusal))error.measurement_refusal=payload.measurement_refusal;'
                self.assertEqual(source.count(seam), 1)
                source = source.replace(seam, "")
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), expected, key)

    def test_pathways_suite_is_import_safe_and_complete(self):
        script = ('const assert=require("assert"),Module=require("module"),load=Module._load;delete process.env.RTK_APP_HTML;'
                  'Module._load=function(name,...args){if(name==="playwright")throw Error("eager browser import");return load.call(this,name,...args);};'
                  'const suite=require("./tests/acceptance/12-pathways.js");assert.deepStrictEqual(suite.visualStates,[]);assert.equal(typeof suite.main,"function");'
                  'console.log(JSON.stringify({lanes:suite.LANES,paths:suite.PATHS.map(p=>({id:p.id,task:p.task,baseline:p.baseline,target:p.target,lane:p.lane,landed:p.landed,run:typeof p.run}))}));')
        result = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        paths = data["paths"]
        self.assertEqual(len(paths), 13)
        self.assertEqual(len({path["id"] for path in paths}), 13)
        for path in paths:
            self.assertTrue(path["task"] and path["run"] == "function", path)
            self.assertLessEqual(path["target"], path["baseline"], path["id"])
            self.assertTrue(all(lane in data["lanes"] for lane in path["lane"].split("/")), path)
            self.assertIs(path["landed"], path["id"] in LANDED, path["id"])
        import browser_acceptance
        self.assertIn("pathways", [suite[0] for suite in browser_acceptance.discover_suites()])
        # SUITE_SECONDS for shell and pathways is an integrator item (the runner test only times legacy suites).

    def test_acceptance_module_import_has_no_environment_or_browser_side_effects(self):
        result = subprocess.run(["node", "-e", 'const assert=require("assert");delete process.env.RTK_APP_HTML;const value=require("./tests/acceptance/10-shell.js");assert.deepStrictEqual(value.visualStates,[]);assert.equal(typeof value.main,"function");'],
                                cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


def shell_block():
    """The shell IIFE of app.js, assignable to a `let shell` declared in the stubs."""
    lines = APP_JS.split("\n")
    start = lines.index("const shell=(()=>{")
    end = lines.index("})();", start)
    return "shell=" + "\n".join(lines[start:end + 1])[len("const shell="):]


# A minimal DOM for the real shell: elements keep attributes and dataset in one map, the navigation links are
# data-route anchors, and history/location/store record every in-place write (#112 A0).
SHELL_STUBS = r"""
const kebab = key => key.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
class El {
  constructor(id, attrs) { this.id = id; this.attrs = Object.assign({}, attrs); this.children = []; this.hidden = false; this.textContent = ""; this.isConnected = true; this.style = {setProperty() {}};
    const el = this; this.dataset = new Proxy({}, {get: (t, k) => el.attrs["data-" + kebab(String(k))], set: (t, k, v) => { el.attrs["data-" + kebab(String(k))] = String(v); return true; },
      deleteProperty: (t, k) => { delete el.attrs["data-" + kebab(String(k))]; return true; }}); }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; } hasAttribute(k) { return k in this.attrs; } toggleAttribute(k, on) { if (on) this.attrs[k] = ""; else delete this.attrs[k]; }
  replaceChildren(...c) { this.children = c; } append(...c) { this.children.push(...c); } prepend(...c) { this.children.unshift(...c); } remove() {}
  getBoundingClientRect() { return {height: 0, top: 0, bottom: 0}; } querySelector() { return null; } focus() { focusCalls.push(this.id); } contains() { return false; }
  click() { clicks.push(this.attrs.href); }
}
const els = {}, $ = id => els[id] || (els[id] = new El(id)), header = new El("header"), skip = new El("skip");
let links = [], focusCalls = [], clicks = [], entries, replaced, polls, stored;
const navLinks = keys => { links = keys.map(key => new El("nav-" + key, {"data-route": key})); };
const document = {title: "", body: new El("body"), documentElement: new El("html"),
  get activeElement() { return this.body; },
  querySelector(sel) { if (sel === ".app-header") return header; if (sel === ".skip-link") return skip; const m = /^\[data-route="?([\w-]+)"?\]$/.exec(sel); return m ? links.find(link => link.dataset.route === m[1]) || null : null; },
  querySelectorAll(sel) { return sel === "[data-route]" ? links : []; }};
const main = $("app-main");
const overlay = {querySelector: () => null};
const getComputedStyle = () => ({getPropertyValue: () => "0", rowGap: "0", paddingTop: "0", paddingBottom: "0", borderTopWidth: "0", borderBottomWidth: "0", bottom: "0"});
class MutationObserver { observe() {} }
const addEventListener = () => {}, innerHeight = 800, scrollY = 0;
const replace = (target, ...children) => target.replaceChildren(...children.flat(Infinity));
const h = (tag, attrs) => new El(tag, attrs);
const history = {get state() { return entries.at(-1).state; }, set state(value) { entries.at(-1).state = value; },
  replaceState(state, title, url) { replaced += 1; entries[entries.length - 1] = {state, hash: url.split("#")[1]}; }, pushState() { throw new Error("no push"); }, get length() { return entries.length; }};
const location = {pathname: "/", search: "", get hash() { return "#" + entries.at(-1).hash; }};
const store = {state: {route: null}, set(patch) { stored.push(patch.route && patch.route.path); Object.assign(this.state, patch); }};
const startPolling = () => { polls += 1; };
const showError = error => { throw error; };
const openWhyNot = () => {};
const currentRoute = () => resolveRoute(location.hash);
const VIEW_MOUNTS = {};
let guard = async () => true;
async function fieldSetupBeforeRoute() { return guard(); }
const reset = hash => { entries = [{state: null, hash}]; replaced = 0; polls = 0; stored = []; clicks = []; store.state.route = resolveRoute(hash); };
const current = () => links.filter(link => link.getAttribute("aria-current") === "page").map(link => link.dataset.route);
const context = () => $("shell-bottom").dataset.context || null;
const held = () => { let release; const promise = new Promise(resolve => { release = resolve; }); return {promise, release}; };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
let shell;
"""
SHELL_PREFIXES = AREA_PREFIXES + ("function actionContext(", "function livePollIntervalMs(", "function shellWriteRoute(",
                                  "function shellReplaceRoute(", "function shellNavigate(")


class TestShellAdoption(unittest.TestCase):
    """#112 A0: the shell owns the route an in-place write adopts; the action context, the navigation selection and
    the owner checks follow it, while header, focus and the existing in-place routes stay as they were."""

    def run_shell(self, body, prefixes=()):
        out = run_app_node(SHELL_PREFIXES + prefixes, shell_block() + "\n" + body, stubs=SHELL_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_adopted_route_drives_the_action_context(self):
        self.run_shell(r"""
navLinks(["measure", "projects", "device", "stakeout"]);
reset("measure");
const route = new AbortController();
shell.beginRoute(resolveRoute("measure"), route.signal);
eq("adopt by the owner", shell.adopt(resolveRoute("measure/stakeout"), route.signal), true);
shell.setActionBar([new El("action")]);
eq("stakeout context after the in-place switch", context(), "stakeout");
eq("the switch alone already sets it", (shell.adopt(resolveRoute("measure/stakeout"), route.signal), context()), "stakeout");
eq("back to measure", shell.adopt(resolveRoute("measure"), route.signal), true);
eq("context gone after the way back", context(), null);
shell.setActionBar([new El("action")]);
eq("setActionBar follows the adopted route", context(), null);
eq("a foreign signal is refused", shell.adopt(resolveRoute("measure/stakeout"), new AbortController().signal), false);
eq("an undefined signal is refused", shell.adopt(resolveRoute("measure/stakeout")), false);
shell.setActionBar([new El("action")]);
eq("foreign adoption has no effect on the context", context(), null);
eq("nor on the navigation", current(), ["measure"]);
route.abort();
eq("an aborted owner is refused", shell.adopt(resolveRoute("measure/stakeout"), route.signal), false);
""")

    def test_navigation_marks_field_without_a_stakeout_entry(self):
        self.run_shell(r"""
reset("measure");
const route = new AbortController();
navLinks(["measure", "projects", "device"]);
shell.beginRoute(resolveRoute("measure"), route.signal);
shell.adopt(resolveRoute("measure/stakeout"), route.signal);
eq("without a stakeout entry Field is current", current(), ["measure"]);
navLinks(["measure", "projects", "device", "stakeout"]);
shell.adopt(resolveRoute("measure/stakeout"), route.signal);
eq("a stakeout entry is never current: the mode belongs to Field", current(), ["measure"]);
shell.adopt(resolveRoute("measure"), route.signal);
eq("measure itself", current(), ["measure"]);
""")

    def test_replace_mount_checks_the_current_owner_after_the_guard(self):
        self.run_shell(r"""
navLinks(["measure", "projects", "device"]);
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = () => {};
reset("measure");
const first = new AbortController();
shell.beginRoute(resolveRoute("measure"), first.signal);
let gate = held(); guard = () => gate.promise;
const pending = shell.replaceMount("measure/stakeout");
await settle();
const second = new AbortController();
shell.beginRoute(resolveRoute("measure"), second.signal);
gate.release(true);
eq("a new owner during the guard await refuses", await pending, null);
eq("nothing written", [replaced, polls, stored, location.hash], [0, 0, [], "#measure"]);
gate = held(); guard = () => gate.promise;
let calls = 0;
const late = shell.replaceMount("measure/stakeout", second.signal, {beforeWrite: () => { calls += 1; return false; }});
await settle();
eq("before-write waits for the guard", calls, 0);
gate.release(true);
eq("before-write refuses", await late, null);
eq("called once, nothing written", [calls, replaced, polls, stored], [1, 0, 0, []]);
guard = async () => true;
const route = await shell.replaceMount("measure/stakeout", second.signal, {beforeWrite: () => true});
eq("the owner switches in place", route && route.path, "measure/stakeout");
eq("one write: hash, store, poll restart", [replaced, polls, stored, location.hash, history.length], [1, 1, ["measure/stakeout"], "#measure/stakeout", 1]);
eq("and the shell adopted it", [current(), (shell.setActionBar([new El("action")]), context())], [["measure"], "stakeout"]);
eq("a stale signal is refused before the guard", await shell.replaceMount("measure", first.signal), null);
""", prefixes=("async function shellReplaceMount(",))

    def test_replace_mount_refuses_a_dirty_configuration_like_the_link_guard(self):
        # Review A0 P2 (R-108): two pages of one mount with a dirty configuration form stubbed in main; the guard of 99-boot
        # only watches link clicks, so replaceMount itself must refuse while it is dirty. Since #118 (one device page) and
        # #119 (the edit page has its own mount) no real page pair shares a mount, so two stub pages share one (plan H9).
        stubs = SHELL_STUBS.replace("const VIEW_MOUNTS = {};\n", "") + r"""
function mountWhyRoute() {} function mountRulesRoute() {}
function mountDeviceInfo() {} function mountDeviceChanges() {}
const clickListeners = []; document.addEventListener = (type, fn) => { if (type === "click") clickListeners.push(fn); };
let prompts = 0; const modal = async () => { prompts += 1; return false; };
let dirtyForm = null; main.querySelector = sel => sel === '.configuration-layout[data-dirty="true"]' ? dirtyForm : null;
"""
        out = run_app_node(SHELL_PREFIXES + ("async function shellReplaceMount(", "const VIEW_MOUNTS=", "Object.assign(VIEW_MOUNTS,",
                                             'document.addEventListener("click",async event=>{const link='),
                           shell_block() + "\n" + r"""
ROUTES.push({view: "stub-one", path: "device/stub-one", area: "device", parent: "device"},
            {view: "stub-two", path: "device/stub-two", area: "device", parent: "device"});
Object.assign(ROUTE_META, {"stub-one": () => ["Stub one"], "stub-two": () => ["Stub two"]});
const stubMount = async () => {}; VIEW_MOUNTS["stub-one"] = stubMount; VIEW_MOUNTS["stub-two"] = stubMount;
navLinks(["measure", "projects", "device", "stakeout"]);
eq("one mount for both pages", [resolveRoute("device/stub-one").view, resolveRoute("device/stub-two").view, VIEW_MOUNTS["stub-one"] === VIEW_MOUNTS["stub-two"]], ["stub-one", "stub-two", true]);
eq("the real pages keep their own mounts", [typeof VIEW_MOUNTS.device, typeof VIEW_MOUNTS["connections-edit"], VIEW_MOUNTS.device === VIEW_MOUNTS["connections-edit"]], ["function", "function", false]);
reset("device/stub-one");
const route = new AbortController();
shell.beginRoute(resolveRoute("device/stub-one"), route.signal);
dirtyForm = new El("form", {"data-dirty": "true"});
let prevented = 0;
await clickListeners[0]({target: {closest: () => ({href: "/#device/stub-two"})}, preventDefault() { prevented += 1; }});
eq("the link guard asks and a cancel keeps the route", [prompts, prevented, location.hash, replaced], [1, 1, "#device/stub-one", 0]);
eq("dirty: replaceMount refuses", await shell.replaceMount("device/stub-two"), null);
eq("dirty: no prompt, no write, no navigation", [prompts, replaced, polls, stored, clicks, location.hash], [1, 0, 0, [], [], "#device/stub-one"]);
let gate = held(); dirtyForm = null; guard = () => gate.promise;
const pending = shell.replaceMount("device/stub-two");
await settle(); dirtyForm = new El("form", {"data-dirty": "true"}); gate.release(true);
eq("dirty during the guard await: refuses", await pending, null);
eq("still nothing written", [replaced, stored, location.hash], [0, [], "#device/stub-one"]);
dirtyForm = null; guard = async () => true;
eq("clean: in place as before", (await shell.replaceMount("device/stub-two") || {}).path, "device/stub-two");
eq("clean: one write", [replaced, stored, prompts], [1, ["device/stub-two"], 1]);
""", stubs=stubs, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_existing_routes_keep_their_behaviour_after_adopt(self):
        # Before A0, shellWriteRoute applied the route chrome only; the hash, store and poll sequence and the single
        # guarded link of shellReplaceRoute for another target are unchanged, and the header stays the mount's.
        self.run_shell(r"""
navLinks(["measure", "projects", "device", "stakeout"]);
reset("device/diagnostics");
const route = new AbortController();
shell.beginRoute(resolveRoute("device/diagnostics"), route.signal);
const title = $("view-title").textContent;
navLinks(["measure", "projects", "device", "stakeout"]);
eq("tab in place", (shell.replaceRoute("device/diagnostics/field") || {}).path, "device/diagnostics/field");
eq("tab: one replaceState, one store write, no poll, no link", [replaced, stored, polls, clicks, location.hash], [1, ["device/diagnostics/field"], 0, [], "#device/diagnostics/field"]);
eq("tab: chrome (applied to the fresh links) and header", [current(), $("view-title").textContent, context()], [["device"], title, null]);
eq("a custom header is set", shell.setHeader({kind: "root", title: "Synthetic header", signal: route.signal}), true);
eq("tab back in place", (shell.replaceRoute("device/diagnostics") || {}).path, "device/diagnostics");
eq("the custom header stays", $("view-title").textContent, "Synthetic header");
reset("projects/p1");
shell.beginRoute(resolveRoute("projects/p1"), route.signal);
navLinks(["measure", "projects", "device", "stakeout"]);
eq("section in place", (shell.replaceRoute("projects/p1/points") || {}).path, "projects/p1/points");
eq("section: same sequence and chrome", [replaced, stored, polls, clicks, current()], [1, ["projects/p1/points"], 0, [], ["projects"]]);
eq("another target is one guarded link", shell.replaceRoute("device"), null);
eq("no write for it", [replaced, stored, polls, clicks], [1, ["projects/p1/points"], 0, ["/#device"]]);
reset("measure");
const fresh = new AbortController();
shell.beginRoute(resolveRoute("measure"), fresh.signal);
const calls = [];
eq("focus handler registered", shell.onFocus(next => calls.push(next.path), fresh.signal), true);
navLinks(["measure", "projects", "device", "stakeout"]);
shell.navigate("measure/why");
eq("focus: one replaceState, one store write, poll restart by interval, handler", [replaced, stored, polls, clicks, calls], [1, ["measure/why"], livePollIntervalMs("measure/why") === livePollIntervalMs("measure") ? 0 : 1, [], ["measure/why"]]);
eq("focus: chrome", current(), ["measure"]);
shell.navigate("projects");
eq("another page is a link", [clicks, calls.length, replaced], [["/#projects"], 1, 1]);
eq("no focus move by any in-place write", focusCalls, []);
""")


if __name__ == "__main__":
    unittest.main()
