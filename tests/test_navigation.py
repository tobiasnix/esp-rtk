# SPDX-License-Identifier: AGPL-3.0-only
"""#24-UI: one route model for Measure, Projects and Device; old links redirect.

The route helpers run under Node straight from the single-line declarations of app.js.
"""

from navigation_fixtures import (
    APP_JS,
    APP_LINES,
    AREA_PREFIXES,
    DEVICE_STATUS,
    EXPORT_PREFIXES,
    EXPORT_STUBS,
    GATE_VALUES,
    HISTORY_PREFIXES,
    HISTORY_STUBS,
    LIBRARY_CACHE_PREFIXES,
    LIBRARY_STUBS,
    LIBRARY_TRACKING,
    METHOD_PREFIXES,
    PROJECT_ACTION_STUBS,
    PROJECT_MENU_PREFIXES,
    PROJECT_MENU_STUBS,
    PROJECT_NAME_TEXT_STUBS,
    REMINDER_PREFIXES,
    ROOT,
    ROUTE_PREFIXES,
    SESSION_STUB,
    SETTINGS_KIT_STUB,
    STORE_STUB,
    SETUP_KIT_STUB,
    STORAGE_OWNER,
    SUMMARY_PREFIXES,
    TEXT_STUB,
    TREE_STUB,
    app_line,
    multi_line_function,
    run_app_node,
    source
)
import json
from pathlib import Path
import re
import unittest

from support import ui
import ui_fixtures as test_ui

# Shared Node prelude: loads the dictionaries and offers eq() to collect failed expectations.
# Only the alias table itself may name an alias (Task 4: the transitional legacyDeviceMount is gone).








class TestTargetRoutes(unittest.TestCase):
    """#110: nine target pages, flat aliases and legacy mount bridges."""

    def test_route_table_is_the_nine_target_routes(self):
        out = run_app_node(ROUTE_PREFIXES, r"""
eq("routes", ROUTES, [
  {view: "measure", path: "measure", area: "measure", focus: ["why"], root: true, layout: "field"},
  {view: "measure-stakeout", path: "measure/stakeout", area: "measure", rest: true, root: true, layout: "field"},
  {view: "field-setup", path: "measure/setup", area: "measure", parent: "measure", focus: ["method", "rules", "frame", "correction"], layout: "wide"},
  {view: "projects", path: "projects", area: "projects", root: true},
  {view: "archive", path: "archive", area: "projects", root: true},
  {view: "project", path: "projects/:id", area: "projects", parent: "projects", focus: ["lines", "points", "stakeout", "import"], layout: "wide"},
  {view: "device", path: "device", area: "device", focus: ["status", "connections", "access", "display", "maintenance", "changes"], root: true},
  {view: "connections-edit", path: "device/connections/edit", area: "device", parent: "connections", focus: ["wifi", "ntrip", "fallback"]},
  {view: "diagnostics", path: "device/diagnostics", area: "device", parent: "device", focus: ["log", "rtcm", "field", "console"], layout: "wide"}]);
const cases = [
  ["", "measure", "measure", "measure", {}, "measure"],
  ["#measure?x=1", "measure", "measure", "measure", {}, "measure"],
  ["#measure/x", "measure", "measure", "measure", {}, "measure"],
  ["#nonsense", "measure", "measure", "measure", {}, "measure"],
  ["#measure/setup/frame", "field-setup", "field-setup", "measure/setup/frame", {focus: "frame"}, "measure"],
  ["#measure/setup/correction", "field-setup", "field-setup", "measure/setup/correction", {focus: "correction"}, "measure"],
  ["#measure/setup/bogus", "field-setup", "field-setup", "measure/setup", {}, "measure"],
  ["#archive/x", "archive", "archive", "archive", {}, "projects"],
  ["#projects/", "projects", "projects", "projects", {}, "projects"],
  ["#projects/p1/points", "project", "project", "projects/p1/points", {id: "p1", focus: "points"}, "projects"],
  ["#projects/%E0%A4%A", "project", "project", "projects/%25E0%25A4%25A", {id: "%E0%A4%A"}, "projects"],
  ["#/device/access/", "device", "device", "device/access", {focus: "access"}, "device"],
  ["#device/nope", "device", "device", "device", {}, "device"],
  ["#device/diagnostics/field", "diagnostics", "diagnostics", "device/diagnostics/field", {focus: "field"}, "device"],
  ["#device/connections/edit/wifi", "connections-edit", "connections-edit", "device/connections/edit/wifi", {focus: "wifi"}, "device"]];
for (const [hash, view, page, path, params, root] of cases) {
  let route;
  try { route = resolveRoute(hash); } catch (error) { failures.push(hash + ": threw " + error.message); continue; }
  eq(hash, [route.view, route.page, route.path, route.params, route.root], [view, page, path, params, root]);
  eq(hash + " is stable", resolveRoute("#" + route.path).path, route.path);
}
for (const route of ROUTES) {
  const base = route.path.includes(":id") ? {id: "a/b c"} : {};
  for (const focus of [undefined, ...(route.focus || [])]) {
    const params = focus ? Object.assign({}, base, {focus}) : base, back = resolveRoute("#" + routeHash(route.view, params));
    eq(route.view + " " + focus, [back.page, back.path], [route.view, routeHash(route.view, params)]);
  }
}
""")
        self.assertEqual(out["failures"], [])

    def test_connections_edit_mounts_itself_for_every_focus(self):
        out = run_app_node(AREA_PREFIXES, r"""
for (const [hash, focus] of [["#device/connections/edit", undefined], ["#device/connections/edit/wifi", "wifi"],
                             ["#device/connections/edit/ntrip", "ntrip"], ["#device/connections/edit/fallback", "fallback"]]) {
  const route = resolveRoute(hash);
  eq(hash + " view", route.view, "connections-edit");
  eq(hash + " bridge", routeBridge(route), null);
  eq(hash + " focus", route.params.focus, focus);
}
eq("no bridge rows", BRIDGES.some(row => row.page === "connections-edit"), false);
""")
        self.assertEqual(out["failures"], [])
        router = source("90-live-router.js")
        self.assertEqual(router.count('"connections-edit":(route,signal)=>mountConfiguration(signal)'), 1)
        self.assertNotIn("mountNtripRoute", router)

    def test_retired_hashes_fall_back_to_their_area(self):
        out = run_app_node(ROUTE_PREFIXES, r"""
for (const [old, path] of [["status", "measure"], ["stakeout", "measure"],
  ["device/configuration", "device"], ["device/connections/internet", "device"],
  ["device/info/changes", "device"], ["projects/p1/stakeout/targets", "projects/p1"]]) {
  eq(old, resolveRoute("#" + old).path, path);
}
""")
        self.assertEqual(out["failures"], [])

    def test_parameterized_stakeout_bookmarks(self):
        out = run_app_node(ROUTE_PREFIXES + ("const currentRoute=",), r"""
const pick = route => [route.path, route.page, route.view, route.params];
// #113 A1: the old target list is the project's stakeout tab (the same page as the overview).
eq("list", pick(resolveRoute("#projects/a%2Fb/stakeout/targets")),
  ["projects/a%2Fb", "project", "project", {id: "a/b"}]);
// #113 A2: the import is a sheet of that tab; both import bookmarks are the project page with the focus import.
eq("import", pick(resolveRoute("#projects/a%2Fb/stakeout/import")),
  ["projects/a%2Fb", "project", "project", {id: "a/b"}]);
eq("import focus", pick(resolveRoute("#projects/a%2Fb/import")),
  ["projects/a%2Fb/import", "project", "project", {id: "a/b", focus: "import"}]);
eq("overview", pick(resolveRoute("#projects/a%2Fb/stakeout")),
  ["projects/a%2Fb/stakeout", "project", "project", {id: "a/b", focus: "stakeout"}]);
// #113 B1: the old target dial is the project's stakeout tab; the guide is the field page's stakeout mode.
eq("dial", pick(resolveRoute("#projects/a%2Fb/stakeout/target/so-x%2F1%2F3")),
  ["projects/a%2Fb", "project", "project", {id: "a/b"}]);
eq("dial root", resolveRoute("#projects/p1/stakeout/target/t1").root, "projects");
eq("measure stakeout target", pick(resolveRoute("#measure/stakeout/so-x%2F1")),
  ["measure/stakeout/so-x%2F1", "measure-stakeout", "measure-stakeout", {rest: ["so-x/1"]}]);
eq("measure stakeout root", pick(resolveRoute("#measure/stakeout")), ["measure/stakeout", "measure-stakeout", "measure-stakeout", {}]);
eq("two segments fall back", resolveRoute("#measure/stakeout/a/b").path, "measure/stakeout");
eq("unknown stakeout part", resolveRoute("#projects/a%2Fb/stakeout/bogus").path, "projects/a%2Fb");
for (const hash of ["#projects/%E0%A4%A/stakeout/target/%E0", "#measure/stakeout/%E0%A4%A", "#%%%"]) {
  try { resolveRoute(hash); } catch (error) { failures.push(hash + " threw " + error.message); }
}
globalThis.location = {hash: "#device/connections/edit"};
eq("current route", currentRoute().path, "device/connections/edit");
""")
        self.assertEqual(out["failures"], [])

    def test_sign_in_return_to_retired_hash_canonicalizes(self):
        out = run_app_node(ROUTE_PREFIXES + ("const signInTarget=", "function signInHash(", "const currentRoute=",
                                             "function canonicalizeRoute("), r"""
const cases = [
  [["#device/configuration", ""], "device"],
  [["", "?return=/%23device/connections/edit/ntrip"], "device/connections/edit/ntrip"],
  [["#measure/stakeout", ""], "measure/stakeout"],
  [["#measure/stakeout/so-x%2F1", ""], "measure"]];
for (const [args, expected] of cases) eq(JSON.stringify(args), resolveRoute(signInHash(...args)).path, expected);
const writes = [];
globalThis.location = {hash: "#device/info", pathname: "/", search: "?x=1"};
globalThis.history = {state: {keep: true}, replaceState(state, title, url) { writes.push([state, url]); }};
eq("canonical route", canonicalizeRoute().path, "device");
eq("replaced in place", writes, [[{keep: true}, "/?x=1#device"]]);
""")
        self.assertEqual(out["failures"], [])

    def test_diagnostics_has_no_bridge_rows(self):
        out = run_app_node(AREA_PREFIXES, r"""
eq("no diagnostics bridge", BRIDGES.filter(row => row.page === "diagnostics"), []);
const cases = [["device/diagnostics", "device/diagnostics"], ["device/diagnostics/log", "device/diagnostics/log"],
  ["device/diagnostics/rtcm", "device/diagnostics/rtcm"], ["device/diagnostics/field", "device/diagnostics/field"],
  ["device/diagnostics/console", "device/diagnostics/console"]];
RtkI18n.setLanguage("en");
for (const [hash, path] of cases) {
  const route = resolveRoute("#" + hash);
  eq(hash, [route.view, route.page, route.path], ["diagnostics", "diagnostics", path]);
  eq(hash + " parent", routeParent(route), {href: "/#device", title: dict.en["app.device"]});
}
""")
        self.assertEqual(out["failures"], [])

    def test_retired_view_names_build_their_new_hash(self):
        out = run_app_node(ROUTE_PREFIXES, r"""
const expected = {connections: "measure", display: "measure", maintenance: "measure",
  "device-info": "measure", "device-changes": "measure", ntrip: "measure",
  why: "measure", "measurement-rules": "measure", stakeout: "measure", nope: "measure"};
for (const [view, hash] of Object.entries(expected)) eq(view, routeHash(view, {}), hash);
eq("field setup focus", routeHash("field-setup", {focus: "frame"}), "measure/setup/frame");
eq("project id is one escaped segment", routeHash("project", {id: "a/b c"}), "projects/a%2Fb%20c");
const seen = new Set();
for (const row of BRIDGES) {
  if (seen.has(row.view)) continue;
  seen.add(row.view);
  eq(row.view + " lands on its page", resolveRoute(routeHash(row.view, {id: "p1"})).page, row.page);
}
""")
        self.assertEqual(out["failures"], [])

    def test_bridge_rows_are_owned_and_mounted(self):
        out = run_app_node(ROUTE_PREFIXES + ("function viewFallback(",), r"""
// Owner lane per bridged page (the compact rows carry no lane; the comment above BRIDGES names the same owners).
const lanes = {measure: "#112", "measure-stakeout": "#113", "field-setup": "#115", device: "#118", "connections-edit": "#119", diagnostics: "#120"};
for (const row of BRIDGES) {
  const page = ROUTES.find(route => route.view === row.page), name = row.page + "/" + row.focus;
  eq(name + " lane", Boolean(lanes[row.page]), true);
  eq(name + " page", Boolean(page), true);
  eq(name + " focus", row.focus === "" || ((page || {}).focus || []).includes(row.focus), true);
  eq(name + " parent", !row.parent || ROUTES.some(route => route.view === row.parent) || BRIDGES.some(other => other.view === row.parent), true);
}
eq("no stakeout bridge", bridgeRow("measure-stakeout", undefined), null);
eq("no bridge", bridgeRow("device", undefined), null);
out.views = [...new Set(BRIDGES.map(row => row.view).concat(ROUTES.map(route => route.view)))];
eq("unmounted page falls back", viewFallback(resolveRoute("#archive")), "measure");
""", stubs="const VIEW_MOUNTS = {measure: () => {}};")
        self.assertEqual(out["failures"], [])
        mounts = source("90-live-router.js") + source("95-stakeout.js")
        for view in out["views"]:
            self.assertTrue(re.search(r'(VIEW_MOUNTS\["%s"\]=|[{,]"?%s"?:)' % (re.escape(view), re.escape(view)), mounts), view)

    def test_device_log_row_title_comes_from_the_dictionary(self):
        # #120 unit A retired the log view, but the device page's log row still uses ui.route_log: the real tr() and the
        # shipped dictionary answer it in both languages, without the English fallback.
        self.assertIn('tr("ui.route_log","Log")', (Path(ROOT) / "src/75-device.js").read_text(encoding="utf-8"))
        out = run_app_node(("const tr=",), r"""
for (const [language, word] of [["de", "Protokoll"], ["en", "Log"]]) {
  RtkI18n.setLanguage(language);
  eq(language + " dictionary", dict[language]["ui.route_log"], word);
  eq(language + " lookup", [tr("ui.route_log"), tr("ui.route_log", "Log")], [word, word]);
}
RtkI18n.setLanguage("en");
""")
        self.assertEqual(out["failures"], [])

    def test_every_page_and_bridge_has_a_title(self):
        out = run_app_node(AREA_PREFIXES, r"""
const views = new Set(ROUTES.map(route => route.view).concat(BRIDGES.map(row => row.view)));
for (const area of Object.values(AREAS)) for (const page of area.pages || []) views.add(page);
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  for (const view of views) {
    const meta = ROUTE_META[view] ? ROUTE_META[view]() : [];
    eq(language + " " + view, meta.length === 1 && typeof meta[0] === "string" && meta[0].length > 0 && !meta[0].includes("."), true);
    eq(language + " " + view + " title", routeTitle(view), meta[0]);
  }
}
eq("edit title", routeTitle("connections-edit"), "Verbindungen bearbeiten");
eq("field", routeTitle("measure"), dict.de["shell.nav_field"]);
RtkI18n.setLanguage("en");
eq("edit title en", routeTitle("connections-edit"), "Edit connections");
eq("field en", [routeTitle("measure"), routeTitle("measure-stakeout")], ["Field", "Field"]);
eq("parents", ["device/display", "device/connections/edit", "device/diagnostics/log", "measure/setup/rules", "measure/stakeout/t1"]
  .map(path => routeParent(resolveRoute(path))), [null, {href: "/#device/connections", title: "Connections"},
  {href: "/#device", title: "Device"}, {href: "/#measure", title: "Field"}, null]);
""")
        self.assertEqual(out["failures"], [])

    def test_live_poll_interval_is_zero_on_measure_stakeout(self):
        out = run_app_node(("const MEASURE_ROUTE=", "function livePollIntervalMs("), r"""
const cases = {"measure/stakeout": 0, "measure/stakeout/so-x%2F1": 0, "measure/stakeoutx": 5000, "measure": 2000,
  "measure/why": 2000, "projects/p1": 2000, "measure/setup": 5000, "device": 5000, "stakeout": 5000};
for (const [path, delay] of Object.entries(cases)) eq(path, livePollIntervalMs(path), delay);
""")
        self.assertEqual(out["failures"], [])

    def test_device_sections_are_focuses_of_one_page(self):
        # #118: a device section is a focus of the device page, never a view of its own; the editor goes back to its section.
        out = run_app_node(AREA_PREFIXES + ("const DEVICE_SECTIONS=",), r"""
eq("the five sections", DEVICE_SECTIONS, ["status", "connections", "access", "display", "maintenance"]);
eq("no bridge row of a section is left", BRIDGES.filter(row => row.page === "device").map(row => row.focus), []);
for (const id of DEVICE_SECTIONS) {
  const route = resolveRoute("#device/" + id);
  eq(id, [route.view, route.page, route.path, route.params, routeIsRoot(route), routeBridge(route)], ["device", "device", "device/" + id, {focus: id}, true, null]);
}
for (const path of ["device/connections/edit", "device/connections/edit/wifi", "device/connections/edit/ntrip", "device/connections/edit/fallback"])
  eq(path + " back", routeParent(resolveRoute(path)), {href: "/#device/connections", title: routeTitle("connections")});
""")
        self.assertEqual(out["failures"], [])

    def test_root_flag_drives_root_views(self):
        # #113 B1: a stakeout target link (measure/stakeout/<tid>) is the field page's stakeout mode, a root.
        out = run_app_node(AREA_PREFIXES, r"""
for (const path of ["measure", "measure/why", "measure/stakeout", "measure/stakeout/t1", "projects", "archive", "device", "device/status", "device/connections", "device/access", "device/display", "device/maintenance"])
  eq(path + " root", routeIsRoot(resolveRoute(path)), true);
for (const path of ["measure/setup", "projects/p1", "projects/p1/stakeout", "device/connections/edit",
  "device/diagnostics", "device/diagnostics/log"])
  eq(path + " sub", routeIsRoot(resolveRoute(path)), false);
""")
        self.assertEqual(out["failures"], [])

    def test_three_areas_and_no_context_navigation(self):
        out = run_app_node(AREA_PREFIXES + ("function navigation(",), r"""
eq("areas", Object.keys(AREAS), ["measure", "projects", "device"]);
for (const language of ["en", "de"]) {
  RtkI18n.setLanguage(language);
  const links = navigation();
  out[language] = links.map(link => link.children[1].attrs.textRaw);
  out[language + "-keys"] = ["shell.nav_field", "app.projects", "app.device"].map(key => dict[language][key]);
  eq(language + " hrefs", links.map(link => link.attrs.href), ["/#measure", "/#projects", "/#device"]);
  eq(language + " routes", links.map(link => link.attrs["data-route"]), ["measure", "projects", "device"]);
  eq(language + " bridge", links.map(link => link.attrs["data-bridge"] || null), [null, null, null]);
  eq(language + " icons", links.map(link => link.children[0].attrs.class), ["nav-icon nav-icon-circle", "nav-icon nav-icon-diamond", "nav-icon nav-icon-square"]);
}
""", stubs="const h = (tag, attrs, ...children) => ({tag, attrs: attrs || {}, children});")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["en"], ["Field", "Projects", "Device"])
        self.assertEqual(out["de"], out["de-keys"])
        self.assertNotEqual(out["de"], out["en"])
        self.assertNotIn("desktop-context-nav", ui.APP_V2)
        self.assertNotIn("context-nav", ui.APP_V2)
        self.assertNotIn("contextLinks(", APP_JS)
        css = test_ui.APP_CSS
        nav = re.search(r"\.mobile-nav\{([^}]*)\}", css).group(1)
        self.assertIn("grid-auto-flow:column", nav)
        self.assertNotIn("repeat(4", nav)
        self.assertNotIn(".context-nav", css)


class TestRouteModel(unittest.TestCase):

    def test_views_without_a_mount_fall_back(self):
        out = run_app_node(ROUTE_PREFIXES + ("function viewFallback(",), r"""
eq("the old target dial is the project page", viewFallback(resolveRoute("#projects/a%2Fb/stakeout/target/so-1%2F1%2F1")), null);
eq("the import is the project page", viewFallback(resolveRoute("#projects/a%2Fb/stakeout/import")), null);
eq("the stakeout tab is the project page", viewFallback(resolveRoute("#projects/a%2Fb/stakeout")), null);
eq("measure", viewFallback(resolveRoute("#measure")), null);
eq("project", viewFallback(resolveRoute("#projects/p1")), null);
""", stubs="const VIEW_MOUNTS = {measure: () => {}, projects: () => {}, project: () => {}};")
        self.assertEqual(out["failures"], [])

    def test_sign_in_hash_reads_the_return_parameter(self):
        out = run_app_node(("const signInTarget=", "function signInHash("), r"""
const cases = [
  [["", "?return=%2F%23device%2Fconnections%2Fedit"], "#device/connections/edit"],
  [["#projects/p1", ""], "#projects/p1"],
  [["", ""], "#measure"],
  [["", undefined], "#measure"],
  [["", "?return=https%3A%2F%2Fevil%23x"], "#measure"],
  [["", "?return=%2Fui-v2%23bad%20hash"], "#measure"],
  [["", "?return=%2F%23archive"], "#archive"],
  [["#code=ABC", ""], "#measure"],
  [["#status", ""], "#status"],
  [["#projects/p1", "?return=%2F%23archive"], "#projects/p1"],
  [["", "?signed_in=1"], "#measure"]];
for (const [args, expected] of cases) eq(JSON.stringify(args), signInHash(...args), expected);
eq("fallback", signInTarget("#Device"), "#measure");
""")
        self.assertEqual(out["failures"], [])


class TestCanonicalLinks(unittest.TestCase):

    def test_owned_links_are_canonical(self):
        self.assertNotIn('livePollIntervalMs("status")', APP_JS)
        self.assertNotIn('location.hash="status"', APP_JS)
        self.assertIn('href="/#measure"', ui.APP_V2)
        self.assertNotIn("/#status", ui.APP_V2)
        # #118: the device page has no menu of views; its sections are the focus values of the device route.
        menu = json.loads(app_line("const DEVICE_SECTIONS=").split("=", 1)[1].rstrip(";"))
        self.assertEqual(menu, ["status", "connections", "access", "display", "maintenance"])
        # Owned and generated routes are canonical.
        out = run_app_node(AREA_PREFIXES + ("function navigation(", "const HELP_ROUTES=", "const CONFIG_ROUTE="), r"""
const canonical = (name, value) => {
  eq(name + " canonical", resolveRoute("#" + value).path, value);
};
const lands = (name, value, page, focus) => {
  const route = resolveRoute("#" + value);
  eq(name + " page", [route.page, route.path.slice(routeHash(route.page, {id: route.params.id}).length + 1) || null], [page, focus]);
};
canonical("FIELD_SETUP_ROUTE", FIELD_SETUP_ROUTE);
canonical("CONFIG_ROUTE", CONFIG_ROUTE);
eq("CONFIG_ROUTE page", resolveRoute("#" + CONFIG_ROUTE).page, "connections-edit");
eq("help routes", HELP_ROUTES, {corrections: "device/connections/edit", wifi: "device/connections/edit",
  diagnostics: "device/diagnostics"});
lands("HELP_ROUTES.corrections", HELP_ROUTES.corrections, "connections-edit", null);
canonical("HELP_ROUTES.diagnostics", HELP_ROUTES.diagnostics);
for (const route of ROUTES) if (!route.path.includes(":id")) canonical("ROUTES " + route.view, route.path);
const tabs = navigation();
out.tabs = tabs.map(tab => [tab.attrs.href, tab.attrs["data-route"], tab.attrs["data-bridge"] || null]);
for (const tab of tabs) canonical("tab " + tab.attrs.href, tab.attrs.href.replace(/^\/#/, ""));
for (const id of """ + json.dumps(menu) + r""") canonical("device section " + id, "device/" + id);
eq("device sections are focus values", """ + json.dumps(menu) + r""".every(id => ROUTES.find(route => route.view === "device").focus.includes(id)), true);
""", stubs="const h = (tag, attrs, ...children) => ({tag, attrs: attrs || {}, children});")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["tabs"], [["/#measure", "measure", None], ["/#projects", "projects", None],
                                       ["/#device", "device", None]])
    def test_boot_and_render_canonicalize_first(self):
        self.assertIn("canonicalizeRoute();resumeRestartWatch();renderRoute();", source("99-boot.js"))
        render = next(line for line in APP_LINES if line.startswith("async function renderRoute("))
        hold = render.index("restartHoldActive()")
        canonical = render.index("canonicalizeRoute()")
        self.assertLess(hold, canonical)
        self.assertLess(canonical, render.index("startPolling()"))
        self.assertIn("VIEW_MOUNTS[", render)
        for gone in ("mountDeviceChild(", "refineSettings(", 'route.path==="device"'):
            self.assertNotIn(gone, render)


# Field setup (Task 2): the measurement method is a device value, read from the live snapshot.
# A store that counts set() calls and notifies its listeners like the real one.
# Minimal h(): plain objects, so cards can be inspected without a DOM.






# gateCard shows the lock of a running rule command (#115 T1.0).
GATE_LOCK_PREFIXES = ("let gateRun=", "function syncGateLock(", "function gateCardLock(")


class TestFieldSetup(unittest.TestCase):

    def test_measurement_samples_come_from_the_device(self):
        out = run_app_node(("const MEASUREMENT_METHODS=", "function measurementSamples("), r"""
const cases = [[{measurement_defaults: {samples: 10}}, 10], [{measurement_defaults: {samples: "quality"}}, "quality"],
  [{measurement_defaults: {samples: 1}}, 1], [{measurement_defaults: {samples: "10"}}, 5],
  [{measurement_defaults: {samples: 7}}, 5], [{}, 5], [null, 5], [{measurement_defaults: null}, 5]];
for (const [live, expected] of cases) eq(JSON.stringify(live), measurementSamples(live), expected);
eq("methods", MEASUREMENT_METHODS, [1, 5, 10, "quality"]);
""")
        self.assertEqual(out["failures"], [])

    def test_adopt_measurement_samples_publishes_once(self):
        out = run_app_node(METHOD_PREFIXES, r"""
requestSerial = 3;
const seen = [];
store.subscribe(state => seen.push(JSON.parse(JSON.stringify(state.live.measurement_defaults))));
const old = {current_fix: {qual: 4}, measurement_defaults: {samples: 5, reference_frame: ""}};
store.state.live = old;
adoptMeasurementSamples(10);
eq("one set", store.sets, 1);
eq("listener sees the new method and the same frame", seen, [{samples: 10, reference_frame: ""}]);
eq("old live object unchanged", old.measurement_defaults, {samples: 5, reference_frame: ""});
eq("other live fields kept", store.state.live.current_fix, {qual: 4});
eq("serial", requestSerial, 4);
store.state.live = {current_fix: {}};
adoptMeasurementSamples(10);
eq("no defaults: no set", store.sets, 1);
eq("no defaults: serial still counts", requestSerial, 5);
store.state.live = null;
let threw = null;
try { adoptMeasurementSamples(10); } catch (error) { threw = error.message; }
eq("no live: no throw, no set", [threw, store.sets], [null, 1]);
""", stubs=STORE_STUB + "const main = {querySelectorAll: () => []};")
        self.assertEqual(out["failures"], [])

    def test_optional_json_keeps_aborts(self):
        out = run_app_node(("async function optionalJson(",), r"""
const outcome = promise => promise.then(value => ["ok", value], error => ["rejected", error.name || error.message]);
answer = () => Promise.resolve({values: {antenna_height_m: 2}});
const live = new AbortController();
eq("data", await outcome(optionalJson("/api/field-setup", live.signal)), ["ok", {values: {antenna_height_m: 2}}]);
eq("signal passed on", calls[0], ["/api/field-setup", true]);
answer = () => Promise.reject(Object.assign(new Error("Internal error"), {status: 500}));
eq("server error", await outcome(optionalJson("/api/field-setup", live.signal)), ["ok", null]);
answer = () => Promise.reject(Object.assign(new Error("Request cancelled"), {name: "AbortError"}));
eq("abort error", await outcome(optionalJson("/api/field-setup", live.signal)), ["rejected", "AbortError"]);
const gone = new AbortController();
gone.abort();
answer = () => Promise.reject(new Error("boom"));
eq("aborted signal", await outcome(optionalJson("/api/field-setup", gone.signal)), ["rejected", "Error"]);
""", stubs=r"""
let answer = null;
const calls = [];
const api = {json: (path, options) => { calls.push([path, Boolean(options && options.signal)]); return answer(); }};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_section_refresh_ends_after_navigation(self):
        out = run_app_node(("function sectionTarget(", "async function refreshSection("), r"""
eq("no match", sectionTarget('[data-card="gate"]'), null);
eq("asked for", main.asked, '[data-card="gate"]');
const section = {isConnected: true};
main.found = section;
const then = activeController, target = sectionTarget('[data-card="gate"]');
eq("target", target && [target.section === section, target.signal === then.signal], [true, true]);
const fills = [];
const fill = (node, signal) => { fills.push([node === section, signal === activeController.signal]); };
// Navigation: a new controller, the old one aborted.
activeController = new AbortController();
then.abort();
await refreshSection(target, fill);
eq("aborted view", fills.length, 0);
const fresh = sectionTarget('[data-card="gate"]');
section.isConnected = false;
await refreshSection(fresh, fill);
eq("detached section", fills.length, 0);
await refreshSection(null, fill);
eq("no target", fills.length, 0);
section.isConnected = true;
await refreshSection(fresh, fill);
eq("valid target", fills, [[true, true]]);
activeController = null;
eq("no controller", sectionTarget('[data-card="gate"]'), null);
eq("never renderRoute", renders, 0);
""", stubs=r"""
let activeController = new AbortController(), renders = 0;
const main = {found: null, asked: null, querySelector(selector) { this.asked = selector; return this.found; }};
function renderRoute() { renders += 1; }
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_method_save_publishes_after_unlocking(self):
        out = run_app_node(METHOD_PREFIXES, r"""
store.state.live = {measurement_defaults: {samples: 5, reference_frame: ""}};
const log = [];
store.subscribe(state => log.push({write: methodWrite, disabled: buttons.map(button => button.disabled), value: liveMethod(state.live)}));
let release = null;
hold = new Promise(resolve => { release = resolve; });
const first = saveMeasurementSamples(10);
eq("buttons locked during the PUT", buttons.map(button => button.disabled), [true, true, true, true]);
const second = saveMeasurementSamples(10);
eq("one PUT", puts, [["/api/measurement-gate", {samples: 10}]]);
eq("the tap is a command activity when it starts (R-166)", touches, [false]);
eq("no early notification", log.length, 0);
release({samples: 10});
const [a, b] = await Promise.all([first, second]);
eq("both calls end with the saved answer", [a, b === a], [{samples: 10}, true]);
eq("and when it ends, with the one fresh read", touches, [false, true]);
eq("one notification after unlocking", log, [{write: null, disabled: [false, false, false, false], value: 10}]);
eq("serial", requestSerial, 1);
eq("success", successes, ["Measurement method saved for new measurements"]);
eq("pressed state is left to the subscription", buttons.map(button => button.pressed), [undefined, undefined, undefined, undefined]);
hold = null;
fail = true;
const failed = await saveMeasurementSamples(1);
eq("failure", [failed, log.length, buttons.map(button => button.disabled), errors, requestSerial],
  [null, 1, [false, false, false, false], ["refused"], 1]);
eq("still one PUT per save", puts.length, 2);
eq("a failed tap starts and ends as well", touches, [false, true, false, true]);
eq("live unchanged", liveMethod(store.state.live), 10);
""", stubs=STORE_STUB + test_ui.tr_stub(text=False) + r"""
const touches = [], gateTouch = end => { touches.push(Boolean(end)); };
const buttons = [{}, {}, {}, {}].map(button => Object.assign(button, {disabled: false, update(patch){this.disabled=patch.disabled;}}));
const setupText=(key,fallback)=>fallback;
const syncMethodLock=(card,locked)=>buttons.forEach(button=>button.update({disabled:locked}));
const methodFocusReturn=()=>()=>{};
const controller=new AbortController(),card={isConnected:true,querySelectorAll:()=>buttons};
const sectionTarget=()=>({section:card,signal:controller.signal});
const main = {querySelectorAll: selector => selector === ".measurement-choice button" ? buttons : []};
const puts = [], successes = [], errors = [];
let hold = null, fail = false;
const api = {put: (path, payload) => { puts.push([path, payload]); if (fail) return Promise.reject(new Error("refused"));
  return hold || Promise.resolve({samples: payload.samples}); }};
const showSuccess = message => successes.push(message), showError = error => errors.push(error.message);
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_gate_read_does_not_touch_the_method(self):
        out = run_app_node(METHOD_PREFIXES + ("function setupRuleRows(", "function gateCard(", "function methodQualityHint(",
                                              "async function fillGateCard(", "function gateLimitFormat(", "function setupCard(") + GATE_LOCK_PREFIXES, r"""
store.state.live = {measurement_defaults: {samples: 10}};
const section = {isConnected: true, replaced: null, replaceWith(node) { this.replaced = node; }};
await fillGateCard(section, new AbortController().signal);
eq("gate GET", gets, [["/api/measurement-gate", true]]);
eq("card replaced", section.replaced && section.replaced.attrs["data-card"], "gate");
eq("the section carries the refreshed window", walk(section.replaced).filter(node => node.tag === "dd").map(node => node.attrs.textRaw)[1], "12");
// The method hint takes the refreshed sample window in place; nothing else on the page is queried.
eq("hint follows the window", /last 12 accepted samples/.test(hint.textContent), true);
eq("only the method card is looked up", queried, ['[data-card="method"]']);
hint.textContent = "untouched";
eq("no store write", store.sets, 0);
eq("serial unchanged", requestSerial, 0);
eq("method stays", liveMethod(store.state.live), 10);
const late = {isConnected: true, replaced: null, replaceWith(node) { this.replaced = node; }}, controller = new AbortController();
const pending = fillGateCard(late, controller.signal);
controller.abort();
await pending;
eq("aborted: no replace", late.replaced, null);
eq("aborted: hint untouched", hint.textContent, "untouched");
const detached = {isConnected: true, replaced: null, replaceWith(node) { this.replaced = node; }};
const pending2 = fillGateCard(detached, new AbortController().signal);
detached.isConnected = false;
await pending2;
eq("detached: no replace", detached.replaced, null);
eq("detached: hint untouched", hint.textContent, "untouched");
""", stubs=STORE_STUB + TREE_STUB + SETUP_KIT_STUB + test_ui.tr_stub() + r"""
const localText = value => value;
const hint = {textContent: "mount"}, queried = [];
const main = {querySelectorAll: () => [], querySelector: selector => { queried.push(selector); return {querySelector:selector=>selector.includes("method-quality")?hint:null}; }};
const gets = [];
const api = {json: async (path, options) => { gets.push([path, Boolean(options && options.signal)]);
  return {samples: 5, values: Object.assign(""" + GATE_VALUES + r""", {quality_window_samples: 12}), deviations: []}; }};
const dataRow = (label, value) => h("div", {class: "data-row"}, h("span", {text: label}), h("b", {textRaw: value}));
const frameMixHint = () => "";
const gateBadge = () => h("div", {class: "gate-softened"}), renderGateBadge = (node, items) => { node.items = items; };
let settingsGateDeviations = [];
const editMeasurementGate = () => {}, resetMeasurementGate = () => {};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])
        self.assertNotIn("gate.samples", APP_JS)
        for prefix in ("async function fillGateCard(", "async function mountFieldSetup("):
            self.assertNotIn("adoptMeasurementSamples", app_line(prefix), prefix)
        self.assertEqual(APP_JS.count("adoptMeasurementSamples("), 2)
        self.assertIn("adoptMeasurementSamples(", app_line("async function saveMeasurementSamples("))

    def test_no_browser_local_measurement_method(self):
        self.assertNotIn("sampleCount", APP_JS)
        self.assertEqual(APP_JS.count("rtk-samples"), 1)
        self.assertIn('localStorage.removeItem("rtk-samples")', APP_JS)
        # measuredAction spans several lines of src/40-tracking-actions.js: from its declaration to the closing brace.
        lines = source("40-tracking-actions.js").split("\n")
        start = next(index for index, line in enumerate(lines) if line.startswith("async function measuredAction("))
        end = next(index for index in range(start, len(lines)) if lines[index] == "}")
        action = "\n".join(lines[start:end + 1])
        self.assertEqual(action.count("measurementSamples(store.state.live)"), 1)
        self.assertRegex(action, r"\{samples(?::samples)?\}")
        self.assertNotIn("sampleCount", action)
        for prefix in ("async function editMeasurementGate(", "async function resetMeasurementGate("):
            line = app_line(prefix)
            self.assertNotIn("renderRoute(", line, prefix)
            self.assertTrue(line.startswith(prefix + "){const target=sectionTarget('[data-card=\"gate\"]');"), prefix)
            # R-166: the command's fresh read is the one of its end (run.end() → gateTouch), never a second one.
            self.assertNotIn("refreshSection(", line, prefix)
            self.assertIn("finally{await run.end();}", line, prefix)
        self.assertIn("refreshSection(sectionTarget('[data-card=\"gate\"]'),fillGateCard)", app_line("let gateRun="))
        self.assertIn('api.put("/api/measurement-gate",values,{signal:owner})', app_line("async function editMeasurementGate("))
        self.assertNotIn("renderRoute(", app_line("async function refreshSection("))
        self.assertNotIn("methodWrite", app_line("async function mountFieldSetup("))

    def test_field_setup_page_marks_new_measurements(self):
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(", "const sampleLabel=", "const CONFIG_ROUTE=")
                           + METHOD_PREFIXES + ("function setupMethodLabel(", "function setupMethodOptions(", "function syncMethodAttributes(", "function setupRuleRows(", "function methodCard(", "function methodQualityHint(", "function gateCard(",
                                                "function fieldSetupCard(", "function setupHelp(", "const trText=", "function gateLimitFormat(", "function setupCard(") + GATE_LOCK_PREFIXES, r"""
const pressed = card => walk(card).filter(node => node.tag === "button" && node.attrs["aria-pressed"] !== undefined)
  .map(node => [node.attrs.text, String(node.attrs["aria-pressed"])]);
const badge = card => walk(card).filter(node => /\bscope-badge\b/.test(node.attrs.class || "")).map(node => node.attrs.text);
const hint = (card, name) => walk(card).filter(node => node.attrs["data-hint"] === name);
for (const lang of ["en", "de"]) {
  RtkI18n.setLanguage(lang);
  const words = dict[lang], card = methodCard("quality", 7), quality = setupMethodLabel("quality",7);
  eq(lang + " method card", card.attrs["data-card"], "method");
  eq(lang + " four choices", pressed(card).map(item => item[0]), [1, 5, 10, "quality"].map(value=>setupMethodLabel(value,7)));
  eq(lang + " only quality pressed", pressed(card).filter(item => item[1] === "true").map(item => item[0]), [quality]);
  eq(lang + " no scope badge", [badge(card), textOf(card).includes(words["ui.new_measurements_only"])], [[], false]);
  eq(lang + " two columns, no fixed orientation", [walk(card).find(node => node.columns !== undefined).columns, walk(card).some(node => node.attrs["aria-orientation"] !== undefined)], [2, false]);
  const folded = walk(card).filter(node => node.tag === "details");
  eq(lang + " one folded explanation", folded.map(node => [node.open, node.attrs.title]), [[false, words["setup.quality_how"]]]);
  eq(lang + " the explanation is inside it", hint(folded[0], "method-quality").length, 1);
  eq(lang + " saved immediately", textOf(card).includes(words["setup.method_now"]), true);
  const help = textOf(card);
  eq(lang + " help text exists", typeof words["ui.method_quality_help"], "string");
  eq(lang + " window count", help.includes(String(words["ui.method_quality_help"]).replace("{count}", "7")), true);
  eq(lang + " no consecutive", /consecutive|aufeinanderfolgend/i.test(help), false);
  eq(lang + " nothing pressed without a device value", pressed(methodCard(null, 5)).filter(item => item[1] === "true"), []);
  const dgps = gateCard({values: Object.assign({}, """ + GATE_VALUES + r""", {required_fix: "DGPS"}),
    deviations: [{key: "required_fix", value: "DGPS", default: "RTK_FIXED"}]});
  eq(lang + " gate card", dgps.attrs["data-card"], "gate");
  eq(lang + " frame mix hint", hint(dgps, "frame-mix").length, 1);
  eq(lang + " reset text", walk(dgps).some(node => node.tag === "button" && node.attrs.text === words["ui.rules_reset"]), true);
  eq(lang + " edit action", walk(dgps).filter(node => node.tag === "button" && node.dataset.action === "edit-rules").map(node => node.attrs.text), [words["setup.rules_edit"]]);
  eq(lang + " no link to a sub page", walk(dgps).filter(node => node.tag === "a").length, 0);
  const rows = card => { const list = walk(card).find(node => node.tag === "dl"); return list.children.map(node => [node.tag, node.attrs.textRaw]); };
  const comma = lang === "de" ? "," : ".", better = lang === "de" ? RtkI18n.v2de["DGPS or better"] : "DGPS or better";
  eq(lang + " eight rule values", rows(dgps), [["dt", words["setup.rule_fix"]], ["dd", better], ["dt", words["setup.rule_window"]], ["dd", "5"],
    ["dt", "H ≤"], ["dd", "0" + comma + "05 m"], ["dt", localText("Satellites ≥")], ["dd", "10"], ["dt", "V ≤"], ["dd", "0" + comma + "10 m"],
    ["dt", "HDOP ≤"], ["dd", "1" + comma + "5"], ["dt", localText("Correction age ≤")], ["dd", "5 s"], ["dt", localText("Horizontal spread ≤")], ["dd", "0" + comma + "05 m"]]);
  eq(lang + " labels are translated", [localText("Satellites ≥"), localText("Correction age ≤"), localText("Horizontal spread ≤")].every(text => typeof text === "string" && text.length > 2), true);
  eq(lang + " deviations shown", walk(dgps).filter(node => node.attrs.class==="kit-badge").map(node => node.attrs.text), [words["setup.deviation"].replace("{count}","1")]);
  eq(lang + " deviations kept", settingsGateDeviations.length, 1);
  eq(lang + " no frame mix for RTK FIXED", hint(gateCard({values: """ + GATE_VALUES + r""", deviations: []}), "frame-mix").length, 0);
  eq(lang + " a missing value has no unit", rows(gateCard({values: {}, deviations: []})).filter(row => row[0] === "dd").map(row => row[1]), Array(8).fill("—"));
  eq(lang + " finer limits keep their digits", rows(gateCard({values: {max_gst_horizontal_sigma_m: 0.035, max_correction_age_sec: 2.5, max_hdop: 2}, deviations: []})).filter(row => row[0] === "dd").map(row => row[1]).filter(text => text !== "—"),
    ["0" + comma + "035 m", "2" + comma + "0", "2" + comma + "5 s"]);
  const setup = fieldSetupCard({}), helps = walk(setup).filter(node => node.tag === "details");
  eq(lang + " three closed helps behind a question mark", helps.map(node => [node.attrs.class, Boolean(node.attrs.open || node.open), node.children[0].tag, node.children[0].attrs.textRaw]), Array(3).fill(["setup-help", false, "summary", "?"]));
  eq(lang + " one short help per field", walk(setup).filter(node => node.tag === "small").map(node => node.attrs.text), ["setup.height_short", "setup.frame_short", "setup.epoch_short"].map(key => words[key]));
  eq(lang + " short helps fit 28 characters", ["setup.height_short", "setup.frame_short", "setup.epoch_short"].every(key => words[key].length <= 28), true);
  eq(lang + " summary named after the field", helps[0].children[0].attrs["aria-label"], words["setup.help_more"].replace("{field}", words["ui.antenna_height"] + " (m)"));
  eq(lang + " frame epoch help in its details", [hint(setup, "frame-epoch").length, hint(helps[2], "frame-epoch").map(node => node.attrs.textRaw)], [1, [words["ui.frame_epoch_help"]]]);
  eq(lang + " long helps in the details", helps.map(node => node.children[1].attrs.textRaw), [words["ui.antenna_height_help"] + " " + words["setup.height_empty"], words["setup.frame_help"] + " " + words["ui.field_setup_points_keep"], words["ui.frame_epoch_help"]]);
  eq(lang + " points keep only in the frame details", textOf(setup).split(words["ui.field_setup_points_keep"]).length, 2);
  eq(lang + " no badge on the rules and the field setup", [badge(dgps), badge(setup), textOf(dgps).includes(words["ui.new_measurements_only"]), textOf(setup).includes(words["ui.new_measurements_only"])], [[], [], false, false]);
  eq(lang + " points keep", textOf(setup).includes(words["ui.field_setup_points_keep"]), true);
  eq(lang + " no configuration link (the correction row of the chrome leads there)", walk(setup).filter(node => node.tag === "a").length, 0);
}
RtkI18n.setLanguage("en");
""", stubs=STORE_STUB + TREE_STUB + SETUP_KIT_STUB + r"""
const main = {querySelectorAll: () => []};
const dataRow = (label, value) => h("div", {class: "data-row"}, h("span", {text: label}), h("b", {textRaw: value}));
const frameMixHint = fix => fix === "DGPS" ? "mix" : "";
const gateBadge = () => h("div", {class: "gate-softened"}), renderGateBadge = (node, items) => { node.items = items; };
let settingsGateDeviations = [];
const editMeasurementGate = () => {}, resetMeasurementGate = () => {}, saveFieldSetup = () => {};
""")
        self.assertEqual(out["failures"], [])


# Measure summary (#24-UI Task 3) and the #38a reminder: pure helpers under Node, sessionStorage stubbed.


class TestMeasureSummary(unittest.TestCase):

    def test_frame_reminder_follows_fix_and_frame(self):
        out = run_app_node(REMINDER_PREFIXES, r"""
const base = () => ({measurement_defaults: {reference_frame: "", samples: 5, antenna_height_m: 0},
  current_fix: {qual: 4, fix_seq: 9, stale: false}});
const variant = patch => { const live = base(); patch(live); return live; };
RtkI18n.setLanguage("en");
const info = frameReminderInfo(base(), false);
eq("rtk fixed: shown", info !== null, true);
eq("route", info && info.route, "measure/setup/frame");
eq("en text", info && info.text, dict.en["ui.frame_reminder"]);
eq("en text exists", typeof dict.en["ui.frame_reminder"], "string");
eq("rtk float", frameReminderInfo(variant(live => { live.current_fix.qual = 5; }), false) !== null, true);
for (const qual of [2, 1, 0]) eq("qual " + qual, frameReminderInfo(variant(live => { live.current_fix.qual = qual; }), false), null);
eq("stale fix", frameReminderInfo(variant(live => { live.current_fix.stale = true; }), false), null);
staleSinceSeq = 9;
eq("fix older than the stale mark", frameReminderInfo(base(), false), null);
staleSinceSeq = null;
eq("no fix", frameReminderInfo(variant(live => { delete live.current_fix; }), false), null);
eq("blank frame", frameReminderInfo(variant(live => { live.measurement_defaults.reference_frame = "  "; }), false) !== null, true);
eq("frame set", frameReminderInfo(variant(live => { live.measurement_defaults.reference_frame = "ETRS89"; }), false), null);
eq("frame null", frameReminderInfo(variant(live => { live.measurement_defaults.reference_frame = null; }), false) !== null, true);
eq("key missing", frameReminderInfo(variant(live => { delete live.measurement_defaults.reference_frame; }), false), null);
eq("defaults missing", frameReminderInfo(variant(live => { delete live.measurement_defaults; }), false), null);
eq("defaults null", frameReminderInfo(variant(live => { live.measurement_defaults = null; }), false), null);
eq("no live", frameReminderInfo(null, false), null);
eq("dismissed", frameReminderInfo(base(), true), null);
RtkI18n.setLanguage("de");
eq("de text", (frameReminderInfo(base(), false) || {}).text, dict.de["ui.frame_reminder"]);
RtkI18n.setLanguage("en");
// Dismissal: per tab session, with a module fallback when storage is unavailable.
eq("not dismissed at start", frameReminderDismissed(), false);
dismissFrameReminder();
eq("dismissed after the call", frameReminderDismissed(), true);
eq("stored for the session", sessionData.get("rtk-frame-reminder"), "dismissed");
frameReminderHidden = false;
eq("a reload of the tab keeps it hidden", frameReminderDismissed(), true);
sessionData.clear();
eq("a new session shows it", frameReminderDismissed(), false);
sessionThrows = true;
let threw = null;
try { eq("blocked storage reads as shown", frameReminderDismissed(), false); dismissFrameReminder();
  eq("blocked storage: hidden until reload", frameReminderDismissed(), true); } catch (error) { threw = error.message; }
eq("storage errors never throw", threw, null);
""", stubs=SESSION_STUB)
        self.assertEqual(out["failures"], [])

    def test_field_summary_rows(self):
        out = run_app_node(SUMMARY_PREFIXES, r"""
const fixed = {qual: 4, fix_seq: 9, stale: false};
const live = (defaults, fix = fixed) => ({measurement_defaults: defaults, current_fix: fix});
const full = {samples: "quality", antenna_height_m: 1.85, reference_frame: "ETRS89 <x>", reference_frame_epoch: "2010.0"};
for (const lang of ["en", "de"]) {
  RtkI18n.setLanguage(lang);
  const rows = fieldSummaryRows(live(full));
  eq(lang + " method", rows.method, localText("Until quality is OK"));
  eq(lang + " antenna", rows.antenna, lang === "de" ? "1,85 m" : "1.85 m");
  eq(lang + " frame and epoch", rows.frame, lang === "de" ? "ETRS89 <x>, Epoche 2010.0" : "ETRS89 <x>, epoch 2010.0");
  eq(lang + " frame without epoch", fieldSummaryRows(live(Object.assign({}, full, {reference_frame_epoch: ""}))).frame, "ETRS89 <x>");
  eq(lang + " empty frame", fieldSummaryRows(live(Object.assign({}, full, {reference_frame: " "}))).frame, dict[lang]["ui.frame_not_set"]);
  eq(lang + " frame null", fieldSummaryRows(live(Object.assign({}, full, {reference_frame: null}))).frame, dict[lang]["ui.frame_not_set"]);
  eq(lang + " ten samples", fieldSummaryRows(live(Object.assign({}, full, {samples: 10}))).method, sampleLabel(10));
  const unknown = fieldSummaryRows({current_fix: fixed});
  eq(lang + " without defaults", [unknown.method, unknown.antenna, unknown.frame], ["—", "—", "—"]);
}
eq("en not set text", dict.en["ui.frame_not_set"], "not set");
RtkI18n.setLanguage("en");
const signature = defaults => fieldSummaryRows(live(defaults)).signature;
const first = signature(full);
eq("signature is stable", signature(Object.assign({}, full)), first);
for (const [name, patch] of [["method", {samples: 5}], ["antenna", {antenna_height_m: 2}], ["frame", {reference_frame: "ITRF2014"}],
  ["epoch", {reference_frame_epoch: "2020.0"}]]) eq("signature changes with " + name, signature(Object.assign({}, full, patch)) !== first, true);
const empty = Object.assign({}, full, {reference_frame: ""});
const shown = signature(empty);
dismissFrameReminder();
eq("signature changes when the reminder is hidden", signature(empty) !== shown, true);
""", stubs=SESSION_STUB)
        self.assertEqual(out["failures"], [])

    def test_measure_screen_order(self):
        mount = test_ui.app_function_source("function mountStatus(")
        lead = re.search(r'replace\(slots\.lead,([\w,]+)\);replace\(slots\.context,([\w,]+)\);', mount)
        self.assertIsNotNone(lead, "native Measure content in the field places")
        self.assertEqual(lead.group(1).split(","), ["hero", "last"])
        self.assertEqual(lead.group(2).split(","), ["setup", "reminders", "lineContext", "quality", "capacityBox", "diagnostics"])
        for name in ('setup.classList.add("field-setup-summary")', 'hero.classList.add("readiness-hero"',
                     'last.classList.add("status-last")', 'title:tr("ui.field_setup"'):
            self.assertIn(name, mount)
        self.assertIn('slots.actions(actions,"single")', mount)
        self.assertNotIn("footer", mount)
        self.assertNotIn("contextRow('Measurement')", mount)
        self.assertIn('last=ui.card()', mount)
        # The summary renders as the last step of the single updateStatus (#29b E7), exactly once.
        self.assertEqual(APP_JS.count("renderFieldSummary(l);"), 1)
        self.assertIn("renderFieldSummary(l);", test_ui.app_function_source("function renderStatusCore("))
        self.assertEqual(APP_JS.count("function updateStatus("), 1)
        self.assertIsNone(re.search(r"^updateStatus=", APP_JS, re.M), "no updateStatus layer")


# Device overview and connections (#24-UI Task 4): four areas, one connections page, secrets without the QR module.
# Every text of a node tree, translated (text) and raw (textRaw) alike.


DEVICE_KIT_STUB = r"""
function kitNode(tag,model={}){const n=h(tag,model,...(model.content||[]));n.append=(...items)=>n.children.push(...items);n.classList={add:value=>n.attrs.class=(n.attrs.class||"")+" "+value};n.update=patch=>{Object.assign(n.attrs,patch);if(patch.badge&&!n.children.includes(patch.badge))n.children.push(patch.badge);};return n;}
const ui={card:m=>kitNode("section",{class:"kit-card",...m}),heroTile:m=>kitNode("article",m),listRow:m=>kitNode("a",m),stateMark:state=>kitNode("span",{state}),badge:(kind,text)=>kitNode("b",{kind,text}),button:(kind,m)=>kitNode("button",{kind,text:m.label,handler:m.onActivate})};
"""


class TestDeviceAreas(unittest.TestCase):

    def test_connections_load_access_once(self):
        areas, device = source("77-device-areas.js"), source("75-device.js")
        self.assertEqual(areas.count('api.json("/api/access"'), 1)
        self.assertNotIn('"/api/access"', device)
        self.assertNotIn("mountConfiguration(", areas)
        self.assertIn('"data-group":"access"', areas)
        # #118 E2: the data streams read /api/access only when opened, with the work signal of the page; the codes need no QR module.
        section = multi_line_function("function fillAccessSection(")
        self.assertIn("onToggle:open=>{if(open)fillStreamDetails(slot,page);}", section)
        self.assertNotIn("ensureQr(", section)
        self.assertNotIn("fillStreamDetails(", multi_line_function("async function mountDevice("))
        self.assertNotIn("configuration-layout", areas)
        write = app_line("async function deviceAccessWrite(")
        self.assertNotIn("renderRoute(", write)
        self.assertIn("{signal:page.signal}", write)
        self.assertEqual(APP_JS.count('"/api/label"'), 1)
        # #118: the connections overview is a section of the device page; no bridge row mounts the old view any more.
        self.assertNotIn("function mountConnections(", APP_JS)
        self.assertNotIn("setInterval", areas)

    def test_qr_loader_can_retry(self):
        out = run_app_node(("let qrPromise=null;",), r"""
const first = await ensureQr().then(() => "resolved", error => "rejected: " + error.message);
eq("first load fails", first, "rejected: QR code module could not be loaded.");
eq("failed script removed", scripts[0].removed, true);
const second = await ensureQr().then(() => "resolved", () => "rejected");
eq("retry loads again", [second, scripts.length], ["resolved", 2]);
eq("versioned source", scripts[1] && scripts[1].attrs.src, "/qr.js?v=v1");
eq("loaded module is reused", [ensureQr() === ensureQr(), scripts.length], [true, 2]);
""", stubs=r"""
const scripts = [], outcomes = ["error", "load"];
const h = (tag, attrs) => ({tag, attrs, listeners: {}, removed: false,
  addEventListener(type, fn) { this.listeners[type] = fn; }, remove() { this.removed = true; }});
globalThis.document = {body: {dataset: {assetVersion: "v1"}},
  head: {append(node) { scripts.push(node); const outcome = outcomes.shift(); setTimeout(() => node.listeners[outcome](), 0); }}};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])



class TestDisplayPage(unittest.TestCase):

    def test_header_sign_out_follows_the_language(self):
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(", "function runButtonAction(",
                            "function headerSignOut(", "let signOutRun=", "function shellSignOut(", "async function shellSignOutRun("), r"""
const read = () => ({text: label.textContent, aria: button.attrs["aria-label"], title: button.title});
RtkI18n.setLanguage("en");
headerSignOut();
eq("english", read(), {text: "Sign out", aria: "Sign out", title: "Sign out"});
await button.onclick({});
await new Promise(resolve => setTimeout(resolve, 0));
eq("click signs out", logouts, 1);
RtkI18n.setLanguage("de");
headerSignOut();
eq("german", read(), {text: dict.de["ui.sign_out"], aria: dict.de["ui.sign_out"], title: dict.de["ui.sign_out"]});
eq("german word", dict.de["ui.sign_out"], "Abmelden");
await button.onclick({});
await new Promise(resolve => setTimeout(resolve, 0));
eq("one handler after two calls", logouts, 2);
// A refused DELETE (network error, timeout, CSRF refusal) goes to showError; the button is free again afterwards.
failure = new Error("refused");
const unhandled = [];
process.on("unhandledRejection", reason => unhandled.push(String(reason && reason.message || reason)));
button.onclick({});
eq("busy while signing out", [button.disabled, button.attrs["aria-busy"]], [true, "true"]);
await new Promise(resolve => setTimeout(resolve, 0));
await new Promise(resolve => setTimeout(resolve, 0));
eq("the rejection is shown", errors, ["refused"]);
eq("no unhandled rejection", unhandled, []);
eq("free again", [button.disabled, button.attrs["aria-busy"]], [false, undefined]);
RtkI18n.setLanguage("en");
""", stubs=r"""
const label = {textContent: "Sign out"};
const button = {attrs: {}, title: "", onclick: null, disabled: false, isConnected: true,
  classList: {add() {}, remove() {}},
  setAttribute(name, value) { this.attrs[name] = value; }, removeAttribute(name) { delete this.attrs[name]; },
  querySelector: selector => selector === ".header-action-label" ? label : null};
const navs = {}, main = {}, document = {querySelector: () => ({})};
const $ = id => id === "sign-out" ? button : (navs[id] ||= {setAttribute() {}});
const showFeedback = () => {}, dismissFeedback = () => {};
let logouts = 0, failure = null, leavingDocument = false;
const errors = [];
const showError = error => errors.push(error.message);
async function logout() { logouts += 1; if (failure) throw failure; }
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_boot_wires_the_header_button(self):
        boot = source("99-boot.js")
        # Once at start and again after every language change (the label is not part of the re-rendered page).
        self.assertGreaterEqual(boot.count("headerSignOut()"), 2)
        handler = boot[boot.index('"rtk-language-change"'):]
        self.assertIn("headerSignOut()", handler.split("\n")[0])

    def test_logout_asks_before_discarding_a_dirty_form(self):
        out = run_app_node(("const LEAVE_QUESTION_PAUSE_MS=", "let leavingDocument=", "function leaveDocument(", "async function logout("), r"""
const run = async (dirty, accept) => {
  calls.length = 0; dialogs.length = 0; replaced.length = 0; form.dataset.dirty = dirty ? "true" : "false"; form.released = false;
  answer = accept;
  await logout();
  return {calls: calls.slice(), dialogs: dialogs.length, replaced: replaced.slice(), released: form.released, dirty: form.dataset.dirty};
};
eq("clean form signs out", await run(false, true),
  {calls: ["DELETE /api/session csrf"], dialogs: 0, replaced: ["/"], released: false, dirty: "false"});
const cancelled = await run(true, false);
eq("cancel: no DELETE, no navigation", [cancelled.calls, cancelled.replaced, cancelled.released], [[], [], false]);
eq("cancel: the form stays dirty", cancelled.dirty, "true");
eq("one dialog with the link guard texts", dialogs, [{title: "Discard unsaved changes?",
  description: "The Wi-Fi and NTRIP values on this page have not been saved.", submit: "Discard changes", danger: true}]);
const accepted = await run(true, true);
eq("accept: guard released, then DELETE and leave", [accepted.released, accepted.calls, accepted.replaced, accepted.dialogs],
  [true, ["DELETE /api/session csrf"], ["/"], 1]);
""", stubs=r"""
const calls = [], dialogs = [], replaced = [];
let answer = true;
const form = {dataset: {dirty: "false"}, released: false};
const main = {querySelector: selector => selector === '.configuration-layout[data-dirty="true"]' && form.dataset.dirty === "true" ? form : null};
const releaseDirtyGuard = () => { form.released = true; form.dataset.dirty = "false"; };
const modal = async options => { dialogs.push(options); return answer; };
const api = {csrf: async () => "csrf", request: async (path, options) => { calls.push(options.method + " " + path + " " + options.headers["X-CSRF-Token"]); }};
globalThis.location = {replace: url => replaced.push(url)};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])


# Diagnostics with expert pages and the maintenance area (#24-UI Task 6).
class TestDiagnosticsAndMaintenance(unittest.TestCase):

    def test_restart_and_backup_live_under_maintenance(self):
        # #118: maintenance is a section of the device page; its body is the maintenance layout and carries the owner signal.
        out = run_app_node(AREA_PREFIXES + ("const V2_DE=", "function localText(", "const MAINTENANCE_SCOPE=", "const maintenanceText=", "function rawExport(", "function rawExportShow(", "function fillMaintenanceSection("), r"""
const owner=new AbortController().signal;
const run=async lang=>{RtkI18n.setLanguage(lang);api.calls=[];const section={body:settingsNode('div',{class:'device-section-body'})};fillMaintenanceSection(section,owner);main.children=[section.body];return section.body;};
const layout=await run('en');
eq('layout',[layout.attrs.class,layout.ownerSignal===owner],['device-section-body maintenance-layout',true]);
const cards=layout.children.filter(node=>node.attrs&&node.attrs['data-card']);
eq('cards',cards.map(node=>node.attrs['data-card']),['config-backup','restart']);
eq('no automatic requests',api.calls,[]);
const backup=cards[0],restart=cards[1];
eq('restore notice slot',/(^| )config-backup( |$)/.test(backup.attrs.class),true);
eq('title',textAll(walk(backup).find(node=>node.tag==='h2')),dict.en['ui.maintenance_backup_title']);
eq('actual backup sections',walk(backup).filter(node=>node.attrs['data-backup-section']).map(node=>node.attrs['data-backup-section']),['connections','credentials','measurement','field_setup','stakeout']);
for(const key of ['maint.private','maint.excluded'])eq('truthful '+key,textAll(backup).includes(dict.en[key]),true);
eq('rules and method scope',textAll(backup).includes(dict.en['ui.rules_title'])&&textAll(backup).includes(dict.en['ui.method_title']),true);
eq('projects remain separate',walk(backup).filter(node=>node.tag==='a').map(node=>node.attrs.href),['/#projects']);
eq('no link to a section of the same page',walk(restart).filter(node=>node.tag==='a').length,0);
const actions=walk(backup).filter(node=>node.tag==='button');
eq('backup and restore actions',actions.map(node=>[node.attrs.textRaw,node.attrs.handler===maintenanceBackup,node.attrs.handler===restoreConfiguration]),[[dict.en['maint.backup'],true,false],[dict.en['ui.guided_backup_restore'],false,true]]);
eq('restart title',textAll(walk(restart).find(node=>node.tag==='h2')),dict.en['ui.maintenance_restart_title']);
eq('accurate resume/cancel consequences',textAll(restart).includes(dict.en['maint.restart_scope']),true);
eq('restart action',walk(restart).filter(node=>node.tag==='button').map(node=>[node.attrs.textRaw,node.attrs.kind,node.attrs.handler===rebootDevice]),[[dict.en['ui.device_restart'],'danger',true]]);
await run('de');const german=textAll(main);
for(const key of ['ui.maintenance_backup_title','maint.private','maint.excluded','ui.rules_title','ui.method_title','ui.route_field_setup','maint.stakeout','ui.maintenance_restart_title','maint.restart_scope','maint.backup','ui.guided_backup_restore'])eq('german '+key,german.includes(dict.de[key]),true);
RtkI18n.setLanguage('en');
""", stubs=TREE_STUB + TEXT_STUB + SETTINGS_KIT_STUB + r"""
const main={children:[]},api={calls:[],json:async path=>{api.calls.push(path);throw Error('maintenance must not fetch automatically');}};
function maintenanceBackup(){}function restoreConfiguration(){}function rebootDevice(){}
const store={state:{live:null}},deviceWatch=(signal,paint)=>paint();
""", asynchronous=True)
        self.assertEqual(out["failures"], [])
        maintenance=app_line("function fillMaintenanceSection(")
        self.assertNotIn("setConnection(",maintenance)
        self.assertEqual(maintenance.count("onActivate:maintenanceBackup"),1)
        self.assertEqual(maintenance.count("onActivate:restoreConfiguration"),1)
        self.assertEqual(maintenance.count("onActivate:rebootDevice"),1)
        form=source("80-configuration.js")
        form=form[form.index("async function mountConfiguration("):]
        for gone in ('"/api/config/backup"',"restoreConfiguration","config-backup","restoreButton","rebootDevice"):
            self.assertNotIn(gone,form)
        self.assertNotIn("rebootDevice",multi_line_function("function diagConsole("))

    def test_device_view_mounts_every_device_section(self):
        # #118: one mount for the device page; a section has no view of its own.
        router = source("90-live-router.js")
        self.assertIn("device:(route,signal)=>mountDevice(route,signal)", router)
        for gone in ("display:", "maintenance:", '"device-info":', "mountMaintenance", "mountDisplay", "mountDeviceInfo"):
            self.assertNotIn(gone, router)
        mount = multi_line_function("async function mountDevice(")
        for fill in ("fillStatusSection(sections.status,", "fillConnectionsSection(sections.connections,", "fillAccessSection(sections.access,", "fillDisplaySection(sections.display,", "fillMaintenanceSection(sections.maintenance,"):
            self.assertEqual(mount.count(fill), 1, fill)

    def test_diagnostics_page_mounts_tabs(self):
        out = run_app_node(AREA_PREFIXES + ("const V2_DE=", "function localText(", "function capacityText(", "const dataRow=", "function diagTab(", "function diagMetrics(", "function diagFacts(", "function stakeoutInstance(", "async function mountDiagnostics(", "const deviceState=", "function ntripErrorText("), r"""
const status=Object.assign(""" + DEVICE_STATUS + r""",{});Object.assign(status.board,{ram_free_bytes:2097152,ram_alloc_bytes:1048576});api.answer=()=>status;
Date.now=()=>1700000000000;
const run=async(lang,focus)=>{RtkI18n.setLanguage(lang);main.children=[];api.calls=[];mounted.length=0;await mountDiagnostics({view:'diagnostics',params:focus?{focus}:{}},new AbortController().signal);return main.children[0];};
const layout=await run('en');
eq('one status request',api.calls,['/status']);
eq('recorder joined before the read, offered the status',[joined,offered],[1,1]);
eq('tab model',tabsModel.items.map(item=>item.id),['log','rtcm','field']);
eq('tab from the route',tabsModel.value,'log');
eq('tab commit waits for the shell',typeof tabsModel.beforeChange,'function');
const summary=layout.children[0];
eq('summary first, then the tabs',[/diagnostics-summary/.test(summary.attrs.class),layout.children[1].attrs.class],[true,'kit-tabs']);
const articles=summary.children.filter(node=>node.tag==='article');
eq('four figures',articles.map(node=>node.attrs.class),['metric device-metric','metric device-metric','metric device-metric','metric device-metric']);
eq('figure values',articles.slice(1).map(node=>node.children.map(child=>child.attrs.text)),[['GNSS','RTK_FIXED','17 satellites'],[dict.en['diag.link_age'],dict.en['device.streaming'],'2.0 s'],['Memory','2.0 MB','of 3.0 MB']]);
const snapshot=summary.children.find(node=>/diag-snapshot/.test((node.attrs||{}).class||''));
eq('snapshot time of the read',snapshot&&snapshot.attrs.textRaw,dict.en['diag.snapshot_at'].replace('{time}',RtkI18n.formatTime(new Date(1700000000000))));
const footer=walk(layout).find(node=>node.tag==='footer');
eq('one support row',walk(footer).filter(node=>(node.attrs||{}).textRaw===dict.en['diag.support_title']).length,1);
eq('support provenance',textAll(footer).includes(dict.en['diag.support']),true);
eq('no menu, no refresh',[walk(layout).filter(node=>node.tag==='nav').length,textAll(layout).includes(localText('Refresh'))],[0,false]);
eq('the selected pane mounts',mounted.map(item=>item[0]),['log']);
eq('pane contract',mounted[0][1],['page','readAt','recorder','repaint','status','transfers']);
await run('en','console');eq('console focus opens the field tab',[tabsModel.value,mounted.map(item=>item[0]),mounted[0][2]],['field',['field'],true]);
await run('de');
eq('translated support row',textAll(main).includes(dict.de['diag.support_title'])&&textAll(main).includes(dict.de['diag.support']),true);
eq('translated snapshot',walk(main).some(node=>(node.attrs||{}).textRaw===dict.de['diag.snapshot_at'].replace('{time}',RtkI18n.formatTime(new Date(1700000000000)))),true);
// rc31 finding 4: the link state uses the device page's wording (deviceState), "—" when the device names none.
const linkState=()=>walk(main).filter(node=>node.tag==='article').map(node=>node.children.map(child=>child.attrs.text)).find(row=>row[0]===RtkI18n.t('diag.link_age'))[1];
eq('translated link state',linkState(),dict.de['device.streaming']);
eq('one wording on both pages',linkState(),deviceState('streaming'));
// rc31 fix round 1 (R-276 3): only the seven firmware states reach the shared formatter; anything else shows "—".
for(const lang of ['en','de']){
for(const state of ['disabled','waiting_wifi','connecting','streaming','backoff','auth_error','mount_error']){status.stats.ntrip_state=state;await run(lang);const shown=linkState();RtkI18n.setLanguage(lang);eq('known link state '+lang+' '+state,[shown,shown===state],[deviceState(state),false]);}
for(const state of ['unrecognized_state','undefined','null','']){status.stats.ntrip_state=state;await run(lang);eq('unrecognized link state '+lang+' '+JSON.stringify(state),linkState(),'—');}
}
delete status.stats.ntrip_state;await run('en');eq('unknown link state',linkState(),'—');
RtkI18n.setLanguage('en');
""", stubs=TREE_STUB + TEXT_STUB + SETTINGS_KIT_STUB + r"""
globalThis.addEventListener=()=>{};globalThis.removeEventListener=()=>{};
const main={children:[]},api={calls:[],answer:null,json:async path=>{api.calls.push(path);if(joined!==1+offered)throw Error('join before the first request');return api.answer();}};
const skeleton=()=>h('skeleton',{}),fmt=(value,digits=2)=>Number(value).toFixed(digits),quantity=(count,one,many)=>count+' '+(count===1?one:many),duration=seconds=>seconds+' s';
const setConnection=()=>{},notice=(message,kind)=>h('div',{class:'notice '+kind,text:message});
const shell={replaceRoute:()=>({})};let tabsModel=null,joined=0,offered=0;
ui.tabs=model=>{tabsModel=model;const node=settingsNode('div',{class:'kit-tabs'});node.update=patch=>Object.assign(model,patch);return node;};
ui.disclosure=model=>settingsNode('details',{},[].concat(model.content||[]));
const diagRecorderSession={join:()=>{joined++;return{status:{},known:'current',view:fn=>fn(),offer:()=>{offered++;},lock:{}};}};
const diagTransfer=(kind,signal,title)=>({node:h('div',{class:'diag-transfer'}),start(){},busy:()=>false,view(){}});
const mounted=[],pane=id=>async(host,signal,ctx,flags)=>{mounted.push([id,Object.keys(ctx).sort(),flags.console,Object.isFrozen(flags)]);};
const diagLogPane=pane('log'),diagRtcmPane=pane('rtcm'),diagFieldPane=pane('field');
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_console_has_no_cross_links(self):
        console = multi_line_function("function diagConsole(")
        for gone in ("href:", "rebootDevice", "Receiver", "Firmware", "Task restarts", "listRow"):
            self.assertNotIn(gone, console)


# The library and the archive mount through the route cache (#29b); these tests start each mount without an entry.


class TestProjectLibrary(unittest.TestCase):

    def test_library_has_one_export_place(self):
        library = multi_line_function("function renderProjectLibrary(")
        self.assertIn("render:renderLibrary", app_line("async function mountProjects("))
        self.assertNotIn("ACTIVE PROJECT EXPORT", library)
        self.assertNotIn("export-card", library)
        self.assertNotIn("format=geojson", library)
        # The complete survey backup has one place; the project view keeps its own per-project backup link.
        self.assertEqual(APP_JS.count('"/api/tracking/export?format=backup"'), 1)
        # Plan #116 E1: the backup lives in the bridge until #118 shows it under Device › Maintenance.
        self.assertIn('"/api/tracking/export?format=backup"', app_line("function libraryBackupBridge("))
        self.assertIn("libraryBackupBridge(", library)
        self.assertNotIn("archiveLibrary", source("15-store-api.js"))
        self.assertIn("archive:(route,signal)=>mountArchive(route,signal)", source("90-live-router.js"))

    def test_library_mount_has_one_owned_read_and_keeps_catalog_state(self):
        # Native tabs, translated backup controls and layout are covered by acceptance/60-projects.js.
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(") +
                           LIBRARY_CACHE_PREFIXES + ("function pageLife(", "let libraryFailed=", "function libraryLoad(",
                                                     "function libraryFresh(", "function renderLibrary(",
                                                     "async function mountProjects("), r"""
const tracking = """ + LIBRARY_TRACKING + r""";
const controller = new AbortController();signalSeen=controller.signal;
// #116 E4 fix round 4 (R-244): the read goes on the page's life (the route's signal and pagehide), not on the bare signal.
globalThis.addEventListener=()=>{};
const json=api.json;let readSignal=null;api.json=(path,options)=>{readSignal=options.signal;return json(path,options);};
api.answer=()=>tracking;
await mountProjects({view:"projects",path:"projects"},controller.signal);
eq("one bounded tracking read",api.calls.map(call=>call[0]),["/api/tracking"]);
eq("one current renderer",libraryRenders.map(item=>item.archive),[false]);
eq("actual catalog preserved",libraryRenders[0].tracking,tracking);
eq("tracking kept",store.state.tracking,tracking);
eq("reading never selects another project",store.state.tracking.active_project_id,"p1");
eq("catalog never refreshes receiver data",store.state.live,undefined);
routeCache.clear();const page = new AbortController();api.answer=()=>new Promise(()=>{});mountProjects({view:"projects",path:"projects"},page.signal);await Promise.resolve();
eq("the read lives while its page lives",readSignal.aborted,false);page.abort();eq("and ends with it",readSignal.aborted,true);
""", stubs=LIBRARY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_library_texts_are_defined_in_both_languages(self):
        out = run_app_node((), r"""
const expected = {
  "ui.archive_empty": ["No archived projects."],
  "ui.data_management_title": ["Survey data backup & data management"],
  "ui.data_management_scope": ["Backs up and restores all projects with their points. The device configuration (Wi-Fi, NTRIP, measurement settings) is backed up separately under Device → Maintenance."],
  "ui.survey_backup_download": ["Download survey data backup"]};
for (const [key, [en]] of Object.entries(expected)) {
  eq(key + " en", dict.en[key], en);
  const de = dict.de[key];
  eq(key + " de translated", [typeof de === "string" && de.trim() !== "", de !== en, (de.match(/\{\w+\}/g) || []).sort()], [true, true, (en.match(/\{\w+\}/g) || []).sort()]);
}
""")
        self.assertEqual(out["failures"], [])

    def test_archive_mount_is_direct_and_ignores_aborted_revalidation(self):
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(") + LIBRARY_CACHE_PREFIXES +
                           ("function renderArchive(", "async function mountArchive("), r"""
const tracking = """ + LIBRARY_TRACKING + r""";
let controller=new AbortController();signalSeen=controller.signal;api.answer=()=>tracking;
await mountArchive({view:"archive",path:"archive"},controller.signal);
eq("one direct owned read",api.calls,[["/api/tracking",true]]);
eq("one archive renderer",libraryRenders.map(item=>item.archive),[true]);
eq("actual archive metadata retained",libraryRenders[0].tracking.archives,tracking.archives);
eq("current catalog state",store.state.tracking,tracking);
eq("fresh connection",connection,["Projects updated","ok"]);
routeCache.clear();libraryRenders.length=0;api.calls=[];delete store.state.tracking;
controller=new AbortController();signalSeen=controller.signal;
api.answer=()=>{controller.abort();return tracking;};
await mountArchive({view:"archive",path:"archive"},controller.signal);
eq("aborted read never renders",libraryRenders.length,0);
eq("aborted read never updates store",store.state.tracking,undefined);
eq("aborted route keeps its skeleton",main.children.map(node=>node.tag),["skeleton"]);
""", stubs=LIBRARY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_store_no_longer_appends_the_archive_library(self):
        out = run_app_node(("const store=",), r"""
store.set({tracking: {archives: [{id: "a1"}]}});
await new Promise(resolve => setTimeout(resolve, 20));
eq("nothing appended to the library", appended, 0);
eq("nothing asked of the archive card builder", built, 0);
""", stubs=r"""
let appended = 0, built = 0;
const main = {append() { appended += 1; }, querySelector: () => null};
const currentRoute = () => ({path: "projects"});
const archiveLibrary = () => { built += 1; return {}; };
const observeCapacity = () => {};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_survey_maintenance_actions_end_quietly_after_navigation(self):
        # The real storage owner and runner (plan #116 E0): nothing is sent after the page ended, only "ok" follows a
        # sent run (after the runner's "running"), and every run leaves the owner idle.
        out = run_app_node(STORAGE_OWNER + ("const storageEnded=", "async function maintenanceAction(",
                                            "function pickSurveyFile(", "async function compactSurvey("), r"""
await storageOperationReconcile();
eq("the owner is idle after its first observation", storageOperation().state, "idle");
async function act(run, navigate) {
  renders = 0; trackingWrites = 0; feedbackKinds.length = 0; activeController = new AbortController();
  const done = run();
  if (navigate === "after-send") for (let turn = 0; turn < 20 && !trackingWrites; turn++) await Promise.resolve();
  if (navigate) activeController.abort();
  await done;
  eq("the run ends idle", storageOperation().state, "idle");
  return renders;
}
eq("compact stays on its view", await act(() => compactSurvey(), false), 1);
eq("compact before confirmation: no render", await act(() => compactSurvey(), true), 0);
eq("compact before confirmation: no command or old notice", [trackingWrites,feedbackKinds], [0,[]]);
eq("compact sent before navigation: no render", await act(() => compactSurvey(), "after-send"), 0);
eq("compact sent before navigation: durable outcome still reported", [trackingWrites,feedbackKinds], [1,["running","ok"]]);
async function restore(navigate) {
  renders = 0; activeController = new AbortController();
  const done = restoreSurvey();
  const input = lastInput;
  input.files = [{text: async () => "{}"}];
  input.listeners.change();
  if (navigate) activeController.abort();
  await done;
  eq("the restore ends idle", storageOperation().state, "idle");
  return renders;
}
eq("restore stays on its view", await restore(false), 1);
eq("restore after navigation: no render", await restore(true), 0);
""", stubs=r"""
let renders = 0, trackingWrites = 0, activeController = null, modalAnswer = true, lastInput = null;
const feedbackKinds = [];
const h = (tag, attrs) => { const node = {tag, attrs: attrs || {}, files: [], listeners: {}, addEventListener(name, fn) { this.listeners[name] = fn; }, click() {}, remove() {}}; lastInput = node; return node; };
const tr = (key, english) => english == null ? key : english;
const renderRoute = () => { renders += 1; };
const modal = async () => modalAnswer;
const isNdjsonBackup = () => true;
const api = {write: async () => ({json: async () => ({projects: []})}), json: async () => { throw Object.assign(new Error("Line not found."), {status: 404}); }};
const store = {state: {live: {}}}, document = {hidden: false, body: {append() {}}, addEventListener() {}}, addEventListener = () => {};
const restartHoldActive = () => false, PROJECT_READ_TIMEOUT = 20000;
const applyTrackingMutation = result => result;
const trackingAction = async () => { trackingWrites++; return {}; };
const reportLegacySkipped = () => {};
const showError = error => { throw error; };
const rejectionInfo = error => ({text: String(error)});
const restoreSummaryText = () => "restored";
const FEEDBACK_NOTICE_MS = 1, FEEDBACK_SUCCESS_MS = 1;
const showFeedback = entry => { feedbackKinds.push(entry.kind); };
const dismissFeedback = () => {};
const forgetTrackingCache = () => {};
""" + multi_line_function("async function restoreSurvey("), asynchronous=True)
        self.assertEqual(out["failures"], [])



# History stubs for the sheet binding: entries with state and URL; history.back() is queued like in a browser and lands
# later through deliver(target), which fires popstate; a hash assignment is a fragment navigation with a synchronous popstate.


class TestProjectView(unittest.TestCase):

    def test_project_export_formats(self):
        out = run_app_node(EXPORT_PREFIXES, r"""
RtkI18n.setLanguage("de");
const formats = projectExportFormats({id: "a/b", name: "Field"});
eq("formats", formats.map(item => item.format), ["geojson", "csv", "archive"]);
eq("geojson href", formats[0].href, "/api/tracking/export?project_id=a%2Fb&format=geojson");
eq("mime and extension", formats.map(item => [item.type, item.extension]), [["application/geo+json", "geojson"], ["text/csv", "csv"], ["application/x-ndjson", "ndjson"]]);
eq("csv href", (formats[1] || {}).href, "/api/tracking/export?project_id=a%2Fb&format=csv");
eq("archive href", (formats[2] || {}).href, "/api/tracking/export?project_id=a%2Fb&format=backup");
const parts = key => String(dict.de[key]).split(" – ");
eq("german names and descriptions", formats.map(item => [item.label, item.description]),
  [parts("ui.export_geojson"), parts("ui.export_csv"), parts("ui.export_archive")]);
RtkI18n.setLanguage("en");
eq("english names and descriptions", projectExportFormats({id: "p1"}).map(item => [item.label, item.description]),
  [["GeoJSON", "lines and object points"], ["Point CSV", "object points"], ["Project archive", "can be restored"]]);
""", stubs=EXPORT_STUBS)
        self.assertEqual(out["failures"], [])

    def test_export_action_texts_are_fixed(self):
        out = run_app_node(EXPORT_PREFIXES, r"""
eq("en share", dict.en["ui.export_share"], "Share file");
eq("de share translated", dict.de["ui.export_share"] !== dict.en["ui.export_share"], true);
eq("en download", dict.en["ui.export_download"], "Download file");
eq("de download translated", dict.de["ui.export_download"] !== dict.en["ui.export_download"], true);
""", stubs=EXPORT_STUBS)
        self.assertEqual(out["failures"], [])
        # #46: the ready actions of the export flow carry these texts (the share and download cases are browser cases).
        component = test_ui.app_function_source("function exportGeojsonControl(")
        self.assertIn('tr("ui.export_share"', component)
        self.assertIn('tr("ui.export_download"', component)

    def test_export_has_one_geojson_place(self):
        self.assertEqual(APP_JS.count("function exportGeojsonControl("), 1)
        self.assertIn("api.request(spec.href", test_ui.app_function_source("function exportGeojsonControl("))
        # The log page keeps its own text share; the project view has no share closure any more.
        self.assertNotIn("const share=async", source("70-project-detail.js"))

    def test_sheet_close_guard(self):
        out = run_app_node(("async function requestSheetClose(", "const EXPORT_SHEET_GUARDS=", "function guardExportSheetClose("), r"""
const stub = guard => { const dialog = {open: true, closes: 0, close() { this.closes += 1; this.open = false; }}; if (guard) dialog.closeGuard = guard; return dialog; };
const run = async guard => { const dialog = stub(guard); const result = await requestSheetClose(dialog); return [result, dialog.open, dialog.closes]; };
eq("no guard", await run(null), [true, false, 1]);
eq("guard false", await run(() => false), [false, true, 0]);
eq("guard Promise false", await run(() => Promise.resolve(false)), [false, true, 0]);
eq("guard yes is not true", await run(() => "yes"), [false, true, 0]);
eq("guard Promise true", await run(() => Promise.resolve(true)), [true, false, 1]);
eq("guard throws", await run(() => { throw new Error("broken"); }), [true, false, 1]);
eq("guard rejects", await run(() => Promise.reject(new Error("broken"))), [true, false, 1]);
const closed = stub(() => true); closed.open = false;
eq("an already closed sheet is not closed again", [await requestSheetClose(closed), closed.closes], [true, 0]);
const s1 = {}, s2 = {}, g1 = () => true, g2 = () => false, g3 = () => true;
guardExportSheetClose(s1, g1); guardExportSheetClose(s2, g2);
eq("registered per signal", [EXPORT_SHEET_GUARDS.get(s1) === g1, EXPORT_SHEET_GUARDS.get(s2) === g2], [true, true]);
guardExportSheetClose(s1, g3);
eq("a second call replaces", [EXPORT_SHEET_GUARDS.get(s1) === g3, EXPORT_SHEET_GUARDS.get(s2) === g2], [true, true]);
guardExportSheetClose(s1, null);
eq("null removes", EXPORT_SHEET_GUARDS.has(s1), false);
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_sheet_history_ignores_its_own_back(self):
        out = run_app_node(HISTORY_PREFIXES, r"""
// (a) Back closes a sheet without a guard, without a history.back() of its own.
reset("projects/p1");
let a = sheet();
eq("a: sheet entry", [onSheet(), entries.length], [true, 2]);
userBack();
eq("a: closed by Back, no own back", [a.open, backs, onSheet()], [false, 0, false]);
// (b) A dialog over the sheet closes normally: one back, its popstate is ignored, the sheet stays open.
reset("projects/p1");
const b = sheet(), question = sheet();
question.close();
eq("b: one back", backs, 1);
deliver();
eq("b: the sheet stays open on its own entry", [b.open, onSheet(), index], [true, true, 1]);
b.close();
deliver();
eq("b: the sheet's own back lands on the page", [b.open, backs, onSheet(), index], [false, 2, false, 0]);
// (c) Guard says no: the entry is restored, the sheet stays.
reset("projects/p1");
const c = sheet(() => false);
userBack();
eq("c: entry restored", [pushes, onSheet()], [2, true]);
await tick(); await tick();
eq("c: sheet open", [c.open, backs], [true, 0]);
// (d) Guard says yes: restored, closed, then exactly one back removes the restored entry.
reset("projects/p1");
const d = sheet(() => true);
userBack();
await tick(); await tick();
eq("d: closed after the restore", [pushes, d.open, backs], [2, false, 1]);
deliver();
eq("d: back on the page entry, no sheet entry left", [onSheet(), index, entries.length], [false, 0, 2]);
// (e) Two open dialogs: Back closes only the upper one.
reset("projects/p1");
const lower = sheet(), upper = sheet();
userBack();
eq("e: only the upper one closes", [upper.open, lower.open, backs], [false, true, 0]);
// (f) A navigation between the own back and its popstate is not undone (Chromium lands on the page entry).
reset("projects/p1");
const f = sheet();
f.close();
location.hash = "device";
deliver(0);
eq("f: the navigation stays", [location.hash, onSheet()], ["#device", false]);
eq("f: Back from there returns to the project", entries[index - 1] && entries[index - 1].url, base + "#projects/p1");
// (g) A sheet opened before the closed sheet's popstate arrives stays open and keeps an entry (R2, object point -> measure).
for (const target of [0, undefined]) {
  reset("projects/p1");
  const point = sheet();
  point.close();
  const measure = sheet();
  deliver(target);
  eq("g" + target + ": measure sheet open on a sheet entry", [measure.open, onSheet()], [true, true]);
  measure.close();
  deliver();
  eq("g" + target + ": its own back leaves no sheet entry", [measure.open, onSheet()], [false, false]);
}
// (h) The close settles after the own popstate, at once without a back, and at the latest after the wait.
reset("projects/p1");
const settledAfter = async dialog => { let done = false; Promise.resolve(dialog.sheetHistory).then(() => { done = true; }); await tick(); await tick(); return done; };
const h1 = sheet();
h1.close();
eq("h: not settled before the popstate", await settledAfter(h1), false);
deliver();
eq("h: settled after the popstate", await settledAfter(h1), true);
const h2 = sheet();
userBack();
eq("h: closed by Back settles at once", await settledAfter(h2), true);
const h3 = sheet();
h3.close();
const wait = timers[timers.length - 1];
eq("h: the wait is bounded", wait && wait[1], 1000);
if (wait) wait[0]();
eq("h: settled by the wait", await settledAfter(h3), true);
const late = sheet();
deliver(0);
eq("h: a late own popstate still does not close the next sheet", late.open, true);
""", stubs=HISTORY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_sheet_closing_runs_through_one_path(self):
        export = multi_line_function("async function openProjectSheet(")
        for needle in ("closeGuard", "requestSheetClose(node)", "preventDefault()",
                       "EXPORT_SHEET_GUARDS.get(sheetSignal)", "exportGeojsonControl(project,{signal:sheetSignal"):
            self.assertIn(needle, export, needle)
        self.assertEqual(APP_JS.count("async function openProjectSheet("), 1)
        self.assertIn('return openProjectSheet(project,tracking,"project",signal,document.activeElement)',
                      app_line("function openProjectMenu("))
        self.assertIn('return openProjectSheet(project,store.state.tracking,"export",signal,opener)',
                      app_line("function openProjectExport("))
        navigation = source("20-navigation.js")
        self.assertIn('addEventListener("popstate",onSheetPopstate)', navigation)
        self.assertNotIn('overlay.querySelector("dialog[open]")', navigation)
        self.assertIn('bindSheetHistory(node,node.dataset.historyReuse==="true")', navigation)

    def test_document_navigation_is_not_lost_to_a_sheet_history_step(self):
        # A sign-in redirect issued while a closing sheet's own history.back() is in flight was aborted when that
        # traversal landed (feedback step (h)): the document navigation waits for the step, and once it started no
        # sheet takes another one.
        out = run_app_node(HISTORY_PREFIXES + ("function navigateAfterSheet(",), r"""
const gone = [];
const leave = () => leaveDocument(() => gone.push(location.hash));
// (a) No sheet step pending: the document navigation starts at once, in the same task.
reset("measure");
gone.length = 0;
leave();
eq("a: goes at once without a pending step", gone, ["#measure"]);
// (b) A closed sheet's own back is in flight: the navigation waits until it landed, then goes exactly once.
reset("measure");
gone.length = 0;
const b = sheet();
b.close();
const waiting = leave();
await tick(); await tick();
eq("b: waits for the own back", [gone, backs], [[], 1]);
deliver();
await waiting;
eq("b: goes after the own back landed", gone, ["#measure"]);
// (c) Two steps in flight (object point sheet, then the measurement sheet): it waits for both.
reset("measure");
gone.length = 0;
const point = sheet();
point.close();
const measure = sheet();
deliver();
measure.close();
const both = leave();
await tick(); await tick();
eq("c: waits for the second own back", [gone, backs, measure.open], [[], 2, false]);
deliver();
await both;
eq("c: goes after the last own back", gone, ["#measure"]);
// (d) A sheet closing after the navigation started takes no history step and settles at once.
reset("measure");
gone.length = 0;
const d = sheet();
leave();
d.close();
let settled = false;
Promise.resolve(d.sheetHistory).then(() => { settled = true; });
await tick(); await tick();
eq("d: no history step after the start", [backs, queued, settled, gone], [0, 0, true, ["#measure"]]);
// (e) An own back landing while the document leaves restores no sheet entry and replays no fragment navigation.
reset("projects/p1");
gone.length = 0;
const e = sheet();
e.close();
location.hash = "device";
const next = sheet();
const pushesBefore = pushes, entriesBefore = entries.length;
const replay = leave();
deliver(0);
await replay;
eq("e: no entry pushed and no hash set", [pushes - pushesBefore, entries.length, location.hash, next.open],
  [0, entriesBefore, "#projects/p1", true]);
eq("e: the navigation went once", gone.length, 1);
// (f) A bounded wait: a popstate that never comes does not hold the navigation forever.
reset("measure");
gone.length = 0;
const f = sheet();
f.close();
const bounded = leave();
const wait = timers[timers.length - 1];
eq("f: the wait is bounded", wait && wait[1], 1000);
if (wait) wait[0]();
await bounded;
eq("f: goes after the wait", gone, ["#measure"]);
// (g) A sheet action's hash navigation that is still due does not run once the document leaves.
reset("measure");
gone.length = 0;
const g = sheet();
g.close();
const target = navigateAfterSheet(g, "device/connections/internet");
leave();
deliver();
await target;
eq("g: the hash stays", location.hash, "#measure");
""", stubs=HISTORY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        self.assertIn("leaveDocument(()=>location.replace(target),userAction)", app_line("function signInRedirect("))
        self.assertIn('leaveDocument(()=>location.replace("/"))', app_line("async function logout("))
        reload = multi_line_function("function reloadForSignIn(")
        self.assertLess(reload.index("leaveDocument(()=>{"), reload.index("history.replaceState("))
        self.assertLess(reload.index("history.replaceState("), reload.index("location.reload();"))

    def test_leaving_with_unsaved_changes_asks_first(self):
        # A 401 redirect over an unsaved configuration form (Codex P2): the browser's leave prompt could cancel it and
        # leave the page marked as leaving. The app asks first; cancel leaves everything as it was.
        out = run_app_node(HISTORY_PREFIXES + ("function navigateAfterSheet(",), r"""
const gone = [];
const leave = () => leaveDocument(() => gone.push(location.hash));
// (a) Cancel: no navigation, not leaving, the form stays dirty, and the page keeps its sheet history.
reset("device/connections/internet");
gone.length = 0;
dirty = true;
const cancelled = leave();
await tick();
eq("a: one question, nothing left yet", [questions.length, gone, leavingDocument], [1, [], false]);
eq("a: the question", questions[0], {title: "Discard unsaved changes?",
  description: "The session has ended. Signing in again discards the Wi-Fi and NTRIP values on this page that have not been saved.",
  submit: "Sign in again", danger: true});
answerQuestion(false);
await cancelled;
eq("a: cancel keeps the page", [gone, leavingDocument, dirty, released], [[], false, true, 0]);
const later = sheet();
later.close();
eq("a: a later sheet close still takes its history step", [backs, queued], [1, 1]);
deliver();
eq("a: and lands on the page entry", [onSheet(), index], [false, 0]);
const action = sheet();
action.close();
const moved = navigateAfterSheet(action, "device/maintenance");
deliver();
await moved;
eq("a: a sheet action still navigates", location.hash, "#device/maintenance");
// (b) The next attempt asks again; confirm releases the guard, then leaves once.
reset("device/connections/internet");
gone.length = 0;
dirty = true;
const confirmed = leave();
await tick();
answerQuestion(true);
await confirmed;
eq("b: confirm leaves once", [questions.length, released, dirty, leavingDocument, gone], [1, 1, false, true, ["#device/connections/internet"]]);
// (c) Further attempts while the question is open join it: one question, one navigation.
reset("device/connections/internet");
gone.length = 0;
dirty = true;
const first = leave(), second = leave();
await tick();
eq("c: one question", questions.length, 1);
answerQuestion(true);
await Promise.all([first, second]);
eq("c: one navigation", gone.length, 1);
// (d) Confirm with a sheet back still in flight: the navigation waits for it, as without unsaved changes.
reset("device/connections/internet");
gone.length = 0;
dirty = true;
const d = sheet();
d.close();
const waiting = leave();
await tick();
answerQuestion(true);
await tick(); await tick();
eq("d: waits for the own back", [gone, leavingDocument], [[], true]);
deliver();
await waiting;
eq("d: then leaves", gone.length, 1);
// (e) Nothing unsaved: no question, as before.
reset("measure");
gone.length = 0;
leave();
eq("e: no question, at once", [questions.length, gone], [0, ["#measure"]]);
""", stubs=HISTORY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_cancelled_leaving_question_waits_before_it_asks_again(self):
        # A question on every 401 poll would make the page unusable: after Cancel, polls do not ask for 30 s; a user's
        # own write that gets a 401 asks at once.
        out = run_app_node(HISTORY_PREFIXES, r"""
const gone = [];
const leave = userAction => leaveDocument(() => gone.push(location.hash), userAction);
const pauses = () => timers.filter(timer => timer[1] === 30000);
reset("device/connections/internet");
dirty = true;
const first = leave(false);
await tick();
answerQuestion(false);
await first;
eq("cancel starts one 30 s pause", pauses().length, 1);
leave(false);
leave();
await tick();
eq("polls in the pause neither ask nor leave", [questions.length, gone, leavingDocument, dirty], [1, [], false, true]);
const own = leave(true);
await tick();
eq("a user's write in the pause asks at once", questions.length, 2);
answerQuestion(false);
await own;
eq("its cancel starts a new pause", pauses().length, 2);
pauses()[0][0]();
leave(false);
await tick();
eq("the first pause ending does not end the second", questions.length, 2);
pauses()[1][0]();
const again = leave(false);
await tick();
eq("after the pause the next 401 asks again", questions.length, 3);
answerQuestion(true);
await again;
eq("and confirm leaves", [gone.length, leavingDocument, released], [1, true, 1]);
// Without unsaved changes a 401 in the pause leaves at once.
reset("device/connections/internet");
gone.length = 0;
dirty = true;
const cancelled = leave(false);
await tick();
answerQuestion(false);
await cancelled;
dirty = false;
leave(false);
eq("a clean page leaves in the pause", [questions.length, gone.length], [1, 1]);
""", stubs=HISTORY_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])
        self.assertIn("leaveDocument(()=>location.replace(target),userAction)", app_line("function signInRedirect(userAction)"))
        # A write (any method but GET) and the CSRF token fetch made for one count as the user's own action.
        self.assertIn('signInRedirect(Boolean(options.userAction||options.method&&options.method!=="GET"))', APP_JS)
        self.assertIn('this.json("/api/session",{userAction:true})', APP_JS)

    def test_leaving_question_texts_are_defined_in_both_languages(self):
        out = run_app_node((), r"""
const expected = {
  "ui.sign_in_again": ["Sign in again"],
  "ui.sign_in_unsaved": ["The session has ended. Signing in again discards the Wi-Fi and NTRIP values on this page that have not been saved."],
};
for (const [key, [en]] of Object.entries(expected)) {
  eq(key + " en", dict.en[key], en);
  const de = dict.de[key];
  eq(key + " de translated", [typeof de === "string" && de.trim() !== "", de !== en, (de.match(/\{\w+\}/g) || []).sort()], [true, true, (en.match(/\{\w+\}/g) || []).sort()]);
}
const title = RtkI18n.v2de["Discard unsaved changes?"];
eq("title translated", [typeof title === "string" && title.trim() !== "", title !== "Discard unsaved changes?"], [true, true]);
""")
        self.assertEqual(out["failures"], [])
        line = app_line("function leaveDocument(")
        for needle in ('tr("ui.sign_in_unsaved"', 'tr("ui.sign_in_again"', "releaseDirtyGuard()"):
            self.assertIn(needle, line, needle)

    def test_sheet_action_navigates_after_the_sheet_history(self):
        out = run_app_node(("let leavingDocument=", "function navigateAfterSheet("), r"""
let settle;
const dialog = {sheetHistory: new Promise(resolve => { settle = resolve; })};
location.hash = "#measure";
const done = navigateAfterSheet(dialog, "device/connections/internet");
await Promise.resolve();
eq("waits for the sheet history", location.hash, "#measure");
settle();
await done;
eq("then navigates", location.hash, "#device/connections/internet");
// A navigation made while the sheet's own back is due wins.
let settleLate;
const late = {sheetHistory: new Promise(resolve => { settleLate = resolve; })};
location.hash = "#measure";
const lateDone = navigateAfterSheet(late, "device/connections/internet");
location.hash = "#projects";
settleLate();
await lateDone;
eq("the navigation in the window stays", location.hash, "#projects");
// A dialog without history entry navigates at once.
location.hash = "#measure";
await navigateAfterSheet({}, "device/connections/internet");
eq("without sheet history", location.hash, "#device/connections/internet");
""", stubs=r"""
// Like the browser: the hash reads back with its leading "#".
let currentHash = "";
globalThis.location = {get hash() { return currentHash; }, set hash(value) { currentHash = "#" + String(value).replace(/^#/, ""); }};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_panel_order(self):
        detail = multi_line_function("async function mountProjectDetail(")
        panel = detail[detail.index("const panel="):detail.index("const legend=")]
        order = ["projectHeader(project,tracking,signal,projectCounts)", "frameSlot", "tabs,linePanel,pointPanel,stakeoutPanel,controls"]
        positions = [panel.find(needle) for needle in order]
        self.assertNotIn(-1, positions, dict(zip(order, positions)))
        self.assertEqual(positions, sorted(positions))
        self.assertIn('class:"map-workspace project-workspace"},canvas,panel', detail)
        self.assertIn('frameBlockMount(project,signal)', detail)
        self.assertNotIn("projectActionBar(", detail)
        header = test_ui.app_function_source("function projectHeader(")
        for needle in ('href:"/#measure"', '"ui.go_measure"', '"project.inactive"'):
            self.assertIn(needle, header, needle)
        # #117 unit 2: the one primary action and the header export are the page's chrome.
        chrome = test_ui.app_function_source("function projectChrome(")
        self.assertIn("activateProject(project,signal)", chrome)
        self.assertIn("projectExportAction(project,tracking,signal,", chrome)
        self.assertIn('openProjectSheet(project,tracking,"export",signal)', test_ui.app_function_source("function projectExportAction("))
        self.assertNotIn("projectStakeout(", test_ui.APP_JS)
        self.assertIn("projectChrome(project,tracking,signal)", detail)
        fallback = test_ui.app_function_source("function renderProjectWithoutMap(")
        self.assertIn("projectChrome(project,tracking,signal)", fallback)
        self.assertIn("projectHeader(project,tracking,signal)", fallback)

    def test_project_view_without_map(self):
        # #91 E5 (Ruling 8): a map read that really fails (timeout, 503) renders the view without the map, once, with that
        # error; nothing is cached and no map poll starts. Leaving the view (abort) stays the router's cancel path.
        out = run_app_node((), r"""
const project = {id: "p1", name: "One", line_count: 1, point_count: 2};
const tracking = {projects: [project], active_project_id: null, active_line: null};
async function mount(error, abortFirst) {
  calls.length = 0; fallbacks.length = 0; reads.length = 0;
  const controller = new AbortController();
  mapAnswer = () => { if (abortFirst) controller.abort(); return Promise.reject(error); };
  let outcome = "resolved";
  try { await mountProjectDetail(tracking, controller.signal, null); } catch (thrown) { outcome = thrown; }
  return {outcome, signal: controller.signal};
}
const timeout = Object.assign(new Error("timeout"), {name: "TimeoutError"});
let result = await mount(timeout, false);
eq("(i) the mount ends", result.outcome, "resolved");
eq("(i) one map read with the project deadline", reads, [["/api/tracking/map?limit=500&project_id=p1", 20000, true]]);
eq("(i) the view without the map, once", fallbacks.length, 1);
eq("(i) with the project, its tracking state, the view's signal and the error",
  fallbacks.map(args => [args[0] === project, args[1] === tracking, args[2] === result.signal, args[3] === timeout]), [[true, true, true, true]]);
eq("(i) chrome, then the loading status inside the metadata view, no cache, no poll, no success", calls,
  ["chrome:One", "status:loading", ["metadata"], "fallback"]);
const busy = Object.assign(new Error("Storage maintenance in progress. Please wait."), {status: 503, code: "storage_busy"});
result = await mount(busy, false);
eq("(ii) a 503 too", [result.outcome, fallbacks.length, fallbacks.length && fallbacks[0][3] === busy], ["resolved", 1, true]);
eq("(ii) no cache, no poll, no success", calls,
  ["chrome:One", "status:loading", ["metadata"], "fallback"]);
const abort = Object.assign(new Error("Request cancelled"), {name: "AbortError"});
result = await mount(abort, true);
eq("(iii) leaving the view rejects with the AbortError", result.outcome === abort, true);
eq("(iii) no view without the map", [fallbacks.length, calls],
  [0, ["chrome:One", "status:loading", ["metadata"]]]);
// Either sign of leaving is enough: an AbortError on a live signal, or any error after the view was left.
result = await mount(abort, false);
eq("(iii) an AbortError alone", [result.outcome === abort, fallbacks.length], [true, 0]);
result = await mount(timeout, true);
eq("(iii) a left view alone", [result.outcome === timeout, fallbacks.length], [true, 0]);
""", stubs=r"""
const calls = [], fallbacks = [], reads = [];
let mapAnswer = null;
const PROJECT_READ_TIMEOUT = 20000;
const main = {};
const currentRoute = () => ({path: "projects/p1", params: {id: "p1"}});
const $ = id => ({set textContent(value) { calls.push(id === "view-title" ? "title:" + value : id); }});
const store = {state: {live: null}};
const tr = (key, fallback) => fallback;
const projectMapStatus = kind => { calls.push("status:" + kind); return {status: kind}; };
const h = (tag, attrs, ...children) => ({tag, attrs, children});
const quantity = (count, single, plural) => count + " " + (count === 1 ? single : plural);
const iconButton = label => ({button: label});
const notice = label => ({notice: label});
const projectChrome = (project, state, signal) => { calls.push("chrome:" + project.name); };
const projectHeader = () => ({header: true});
const frameBlockMount = () => ({node: [], sync() {}, begin: () => 1, take: () => false});
const frameMissingHandlerSet = () => {}, frameRunEndProject = () => {}, localText = text => text;
const replace = (target, ...children) => {
  calls.push(children.map(child => child && child.attrs &&
    child.attrs["data-project-map-loading"] !== undefined ? "metadata" : child));
};
const api = {json(path, options) { reads.push([path, options.timeout, options.signal instanceof AbortSignal]); return mapAnswer(); }};
const cachePut = () => { calls.push("cachePut"); };
const setConnection = label => { calls.push("connection:" + label); };
const setTimeout = () => { calls.push("timer"); };
const renderProjectWithoutMap = (...args) => { fallbacks.push(args); calls.push("fallback"); };
""" + multi_line_function("async function mountProjectDetail("), asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_view_texts_are_defined_in_both_languages(self):
        out = run_app_node((), r"""
const expected = {
  "ui.export_share_hint": ["Share hands the file to another app; Download saves it through the browser."],
  "ui.export_geojson": ["GeoJSON – lines and object points"],
  "ui.export_csv": ["Point CSV – object points"],
  "ui.export_archive": ["Project archive – can be restored"],
  "ui.export_share": ["Share file"],
  "ui.export_download": ["Download file"],
  "ui.go_measure": ["Go to Measure"],
  "ui.project_delete": ["Delete project"]};
for (const [key, [en]] of Object.entries(expected)) {
  eq(key + " en", dict.en[key], en);
  const de = dict.de[key];
  eq(key + " de translated", [typeof de === "string" && de.trim() !== "", de !== en, (de.match(/\{\w+\}/g) || []).sort()], [true, true, (en.match(/\{\w+\}/g) || []).sort()]);
}
""")
        self.assertEqual(out["failures"], [])

    def test_project_actions_end_quietly_after_navigation(self):
        # Archiving runs through the storage owner of plan #116 E0 (real declarations); the expectations stay.
        out = run_app_node(STORAGE_OWNER + ("const storageObserved=", "async function maintenanceAction(",
                                            "let projectChoiceRun=", "function projectChoice(",
                                            "async function selectProject(", "async function activateProject(",
                                            "function returnToProjects(", "function pageLife(",
                                            "async function reconcileTrackingWrite(", "async function renameProject(",
                                            "async function deleteProject("), r"""
await storageOperationReconcile();
const project = {id: "p2", name: "Two", feature_count: 3};
async function act(run, navigate) {
  renders = 0; hashes = []; messages.length = 0; release = null; activeController = new AbortController();
  const signal = activeController.signal, done = run(signal);
  for (let i = 0; i < 20 && !release; i += 1) await new Promise(resolve => process.nextTick(resolve));
  if (navigate) activeController.abort();
  if (release) release({});
  await done;
  return [renders, hashes, messages.map(item => item[0])];
}
eq("activate stays and shows the active state", await act(signal => activateProject(project, signal), false), [1, [], ["ok"]]);
// Plan #116 E3a (R-181 finding 28): the answer of a choice whose page ended is neither adopted nor reported.
eq("activate after navigation: not reported", await act(signal => activateProject(project, signal), true), [0, [], []]);
eq("rename returns to the library", await act(() => renameProject(project), false), [0, ["projects"], []]);
eq("rename after navigation: stays where the user went", await act(() => renameProject(project), true), [0, [], []]);
modalAnswer = {confirm: "Two"};
eq("delete returns to the library", await act(() => deleteProject(project), false), [0, ["projects"], ["ok"]]);
eq("delete after navigation: reported only", await act(() => deleteProject(project), true), [0, [], ["ok"]]);
modalAnswer = true;
eq("archive returns to the library", await act(() => archiveProject(project), false), [0, ["projects"], ["ok"]]);
eq("archive after navigation: reported only", await act(() => archiveProject(project), true), [0, [], ["ok"]]);
eq("archive from Measure returns to Measure", await act(() => archiveProject(project, true, async () => project), false), [0, ["measure"], ["ok"]]);
// #91 E2: from the library (same hash, no hashchange) the actions render the library again instead of setting the hash.
routePath = "projects";
modalAnswer = {name: "New"};
eq("rename from the library renders it again", await act(() => renameProject(project), false), [1, [], []]);
eq("rename from the library after navigation", await act(() => renameProject(project), true), [0, [], []]);
modalAnswer = {confirm: "Two"};
eq("delete from the library renders it again", await act(() => deleteProject(project), false), [1, [], ["ok"]]);
eq("delete from the library after navigation", await act(() => deleteProject(project), true), [0, [], ["ok"]]);
modalAnswer = true;
eq("archive from the library renders it again", await act(() => archiveProject(project), false), [1, [], ["ok"]]);
eq("archive from the library after navigation", await act(() => archiveProject(project), true), [0, [], ["ok"]]);
eq("archive from Measure still returns to Measure", await act(() => archiveProject(project, true, async () => project), false), [0, ["measure"], ["ok"]]);
""", stubs=PROJECT_ACTION_STUBS + r"""
const tr = (key, english) => english, trText = tr;
const api = {json: async () => { throw Object.assign(new Error("Line not found."), {status: 404}); },
  post: () => new Promise(resolve => { release = resolve; })};
let reactivationRun = null;
const applyTrackingMutation = result => result;
const store = {state: {live: {}}}, document = {hidden: false, addEventListener() {}}, addEventListener = () => {};
const restartHoldActive = () => false, PROJECT_READ_TIMEOUT = 20000, FEEDBACK_NOTICE_MS = 1;
// Plan #116 E2 Task 2.3: archiving reports its success in the dock (the running notice is not an outcome).
const showFeedback = spec => { if (spec.kind !== "running") messages.push([spec.kind, spec.text]); }, rejectionInfo = error => ({text: String(error)});
const dismissFeedback = () => {}, FEEDBACK_SUCCESS_MS = 1;
""" + "\nconst leavingDocument = false;\nconst forgetTrackingCache = () => {};\n" + multi_line_function("async function archiveProject("),
                           asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_action_lock(self):
        out = run_app_node(("function projectActionLock(",), r"""
const line = {id: "l1"};
eq("active line in the active project", projectActionLock({id: "p1"}, {active_project_id: "p1", active_line: line}), true);
eq("another project", projectActionLock({id: "p2"}, {active_project_id: "p1", active_line: line}), false);
eq("no active line", projectActionLock({id: "p1"}, {active_project_id: "p1", active_line: null}), false);
""")
        self.assertEqual(out["failures"], [])


# #91 E1-E3: the project card's action sheet. h() builds plain nodes; a dialog's close handlers run synchronously and
# overlay.append gives each dialog a sheetHistory the test settles itself (settleSheet), like bindSheetHistory's own back.


class TestProjectMenu(unittest.TestCase):

    def test_row_menu_takes_the_focus_back_after_a_cancelled_action(self):
        # Plan #116 E1 (H3): the row's kit "…" opens the sheet; a cancelled rename writes nothing and the focus goes back to
        # that "…". The kit menu button is never busy; a second click while the sheet is open opens no second dialog (the
        # owner loop of openProjectSheet keeps one sheet).
        out = run_app_node(PROJECT_MENU_PREFIXES + ("function libraryText(", "const libraryCount=", "function projectRowSub(", "function projectCard("), r"""
globalThis.trText = (key, fallback, values) => tr(key, fallback, values);
const project = {id: "p2", name: "Two", feature_count: 3, line_count: 0, point_count: 3}, tracking = {active_project_id: "p1", active_line: null};
routePath = "projects";
activeController = new AbortController();
const row = projectCard(project, tracking), button = row.menuButton;
button.attrs.name = "project menu";
document.activeElement = button;
nodes.length = 0; focused.length = 0;
button.click();
focused.length = 0; // Ignore the initial Close-button focus while opening the native sheet.
const dialogs = () => nodes.filter(item => item.tag === "dialog").length;
eq("one sheet", dialogs(), 1);
button.click();
eq("a second click opens no second sheet", dialogs(), 1);
modalAnswer = null;
nodes.find(item => item.dataset.projectAction === "rename").click();
settleSheet();
await tick();
await new Promise(resolve => setTimeout(resolve, 5));
eq("cancelled: nothing written", [modalCalls, release], [1, null]);
eq("the focus is back on the row menu", [button.disabled, focused.slice(-1)], [false, ["project menu"]]);
""", stubs=PROJECT_MENU_STUBS + r"""
const text = value => ({tag: "#text", textContent: value, children: []}), routeHash = (name, params) => name + "/" + params.id;
const frameNoticeInfo = () => null, deviceDateText = () => "—"; // quantity is the real declaration (PROJECT_MENU_PREFIXES)
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_menu_runs_the_action_after_the_sheet_history(self):
        out = run_app_node(PROJECT_MENU_PREFIXES, r"""
const project = {id: "p2", name: "Two", feature_count: 3}, tracking = {active_project_id: "p1", active_line: null};
routePath = "projects";
activeController = new AbortController();
// The sheet: classes, title, one button per action, delete in its own danger section, no lock hint.
let menu = openMenu(project, tracking);
eq("dialog", [menu.dialog.tag, menu.dialog.attrs.class, menu.dialog.attrs["aria-labelledby"], menu.dialog.open],
  ["dialog", "action-sheet kit-sheet project-sheet export-sheet project-menu-sheet", "kit-dialog-test", true]);
eq("title", menu.nodes.filter(item => item.attrs.id === "kit-dialog-test").map(item => item.attrs.textRaw), [dict.en["export.title"].replace("{name}", "Two")]);
// Plan #116 E2 Task 2.1: one sheet, both panels visible, no section switch; "…" puts the focus on the first action of More.
eq("actions", ["rename", "archive", "export", "delete"].map(key => Boolean(menu.action(key))), [true, true, false, true]);
eq("both panels visible", ["export", "project"].map(key => { const panel = menu.nodes.find(item => item.dataset.projectPanel === key); return Boolean(panel) && !panel.hidden; }), [true, true]);
eq("no section switch", menu.nodes.some(item => item.dataset.projectSection !== undefined), false);
eq("focus on rename", document.activeElement === menu.action("rename"), true);
const danger = menu.nodes.find(item => item.tag === "section" && item.attrs.class === "project-menu-danger");
eq("delete in the danger section", Boolean(danger && danger.children.includes(menu.action("delete"))), true);
eq("all enabled", ["rename", "archive", "delete"].map(key => menu.action(key).disabled), [false, false, false]);
eq("no lock hint", menu.nodes.some(item => item.attrs["data-hint"] === "project-locked"), false);
// Rename runs only once the sheet's own history step settled; the menu's promise ends after the rename.
holdModal = true;
menu.action("rename").click();
await tick();
eq("closed, nothing run before the history step", [menu.dialog.open, modalCalls, menu.state.ended], [false, 0, false]);
settleSheet();
await tick();
eq("rename asks after the history step", [modalCalls, menu.state.ended], [1, false]);
const answer = holdModal; holdModal = null;
answer({name: "New"});
await tick();
eq("rename writes", release !== null, true);
eq("still running during the write", menu.state.ended, false);
release({});
await tick();
eq("ended after the rename", [menu.state.ended, menu.state.failed, renders, hashes], [true, null, 1, []]);
// Close without an action: the promise ends without a call; the focus goes back to the opener.
modalCalls = 0; release = null; renders = 0;
menu = openMenu(project, tracking);
const close = menu.nodes.find(item => item.tag === "button" && item.attrs.text === "Close");
close.click();
await tick();
eq("closed without an action", [menu.dialog.open, menu.state.ended, modalCalls, requests.length], [false, false, 0, 0]);
settleSheet();
await tick();
eq("focus back to the opener", focused, ["menu"]);
eq("still nothing called", [modalCalls, requests.length, release === null, renders], [0, 0, true, 0]);
// Export and every format stay in this sheet, with the same history entry.
menu = openMenu(project, tracking);
const sameDialog = menu.dialog, sameHistory = menu.dialog.sheetHistory;
for (const format of ["csv", "archive", "geojson"]) {
  menu.nodes.find(item => item.dataset.exportFormat === format).click();
  eq(format + " selected in the same sheet", [nodes.filter(item => item.tag === "dialog").length, sameDialog.open,
    sameDialog.sheetHistory === sameHistory, menu.state.ended], [1, true, true, false]);
  eq(format + " belongs to the transfer owner", menu.nodes.find(item => item.attrs.class === "export-flow").dataset.export, format);
}
eq("export panel visible", Boolean(menu.nodes.find(item => item.dataset.projectPanel === "export").hidden), false);
menu.dialog.close(); settleSheet(); await tick();
// A route change closes the open menu without an action.
menu = openMenu(project, tracking);
activeController.abort();
await tick();
eq("closed by the route change", [menu.dialog.open, menu.state.ended, modalCalls], [false, false, 0]);
settleSheet(); await tick();
eq("route close settles without action", [menu.state.ended, modalCalls], [true, 0]);
activeController = new AbortController();
// A locked project (active line in it): archive and delete show their disabled reasons; rename and export stay.
menu = openMenu({id: "p1", name: "One"}, {active_project_id: "p1", active_line: {id: "l1"}});
eq("locked", ["rename", "archive", "delete"].map(key => menu.action(key).disabled), [false, true, true]);
eq("export stays", menu.nodes.find(item => item.dataset.exportAction === "start").disabled, false);
eq("reasons", [menu.action("archive").kitModel().reason, menu.action("delete").kitModel().reason],
  ["Archive and delete are available once the active line is finished.", "Archive and delete are available once the active line is finished."]);
eq("visible disabled reasons", ["archive", "delete"].map(key => menu.action(key).children
  .filter(item => item.attrs.class === "kit-reason").map(item => [item.hidden, item.textContent])),
  [[[false, "Archive and delete are available once the active line is finished."]], [[false, "Archive and delete are available once the active line is finished."]]]);
menu.action("delete").click();
eq("a disabled action does nothing", menu.dialog.open, true);
menu.dialog.close();
""", stubs=PROJECT_MENU_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_mutation_respects_the_unhanded_file_close_guard(self):
        out = run_app_node(PROJECT_MENU_PREFIXES, r"""
const project = {id: "p2", name: "Two", feature_count: 3}, tracking = {};
activeController = new AbortController();
const menu = openMenu(project, tracking);
menu.nodes.find(item => item.dataset.exportAction === "start").click();
await tick();
eq("one transfer with encoded format URL", requests.map(item => item.path), ["/api/tracking/export?project_id=p2&format=geojson"]);
eq("mutations and format changes locked during transfer", [menu.action("rename").disabled,
  menu.nodes.find(item => item.dataset.exportFormat === "csv").disabled], [true, true]);
requests[0].respond('{"type":"FeatureCollection","features":[]}');
await tick();
eq("file ready", menu.nodes.find(item => item.attrs.class === "export-flow").dataset.phase, "ready");
menu.action("rename").click();
await tick();
eq("ready file blocks mutation pending discard answer", [questions.map(item => item.kind), menu.dialog.open, modalCalls, release], [["ready"], true, 0, null]);
questions[0].dialog.close("stay");
await tick();
eq("keep file leaves project untouched", [menu.dialog.open, modalCalls, release], [true, 0, null]);
menu.action("rename").click();
await tick();
questions[1].dialog.close("confirm");
await tick();
eq("discard closes before action or history settlement", [menu.dialog.open, modalCalls, menu.state.ended], [false, 0, false]);
modalAnswer = null;
settleSheet(); await tick();
eq("cancelled rename remains non destructive", [modalCalls, release, menu.state.ended], [1, null, true]);
""", stubs=PROJECT_MENU_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_project_menu_ignores_an_action_after_navigation(self):
        # Ruling 6: a route change or another hash between the click and the settled history step starts nothing.
        out = run_app_node(PROJECT_MENU_PREFIXES, r"""
const project = {id: "p2", name: "Two", feature_count: 3}, tracking = {active_project_id: "p1", active_line: null};
routePath = "projects";
for (const key of ["rename", "delete", "archive"]) {
  for (const how of ["abort", "hash"]) {
    activeController = new AbortController(); location.current = "#projects"; modalCalls = 0; release = null; requests.length = 0; hashes = [];
    const menu = openMenu(project, tracking);
    menu.action(key).click();
    await tick();
    if (how === "abort") activeController.abort(); else location.hash = "device";
    settleSheet();
    await tick();
    eq(key + " after " + how, [menu.state.ended, menu.state.failed, modalCalls, release === null, requests.length],
      [true, null, 0, true, 0]);
  }
}
// leavingDocument: the document is going away, no action either.
activeController = new AbortController(); location.current = "#projects"; modalCalls = 0;
const menu = openMenu(project, tracking);
leavingDocument = true;
menu.action("rename").click();
settleSheet();
await tick();
eq("rename while leaving the document", [menu.state.ended, modalCalls], [true, 0]);
""", stubs=PROJECT_MENU_STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])


# #91 fix wave: a project name goes into the menu label, the archive-delete dialog and its message as typed; RtkI18n.t
# escapes substituted values for HTML, but these texts are set as text and attributes.


class TestProjectNamesInTexts(unittest.TestCase):

    def test_names_with_markup_characters_stay_as_typed(self):
        # The archive deletion runs through the storage owner of plan #116 E0 (real declarations).
        out = run_app_node(("const tr=", "const trText=", "function libraryText(", "const libraryCount=", "function projectRowSub(", "function projectCard(") + STORAGE_OWNER
                           + ("const storageObserved=", "function pageLife(", "async function maintenanceAction(", "async function deleteArchive("), r"""
await storageOperationReconcile();
const names = ["Tom's field & track", "A <b> \"quoted\" $& $' {name} &amp;"];
const fill = (template, name) => template.split("{name}").join(name);
for (const lang of ["en", "de"]) {
  RtkI18n.setLanguage(lang);
  for (const name of names) {
    const label = lang + " " + name;
    eq(label + ": menu label", projectCard({id: "p1", name}, {}).menuButton.attrs["aria-label"], fill(dict[lang]["ui.project_menu"], name));
    modalAnswer = {confirm: name}; messages.length = 0; posts.length = 0;
    await deleteArchive({id: "ar1", project_id: "p1", name, point_count: 2, line_count: 1});
    eq(label + ": dialog text", modalOptions.description, fill(dict[lang]["projects.archive_delete_text"], name).replace("{points}", "2 points").replace("{lines}", "1 line"));
    eq(label + ": the typed name confirms", modalOptions.fields[0].validate(name), true);
    eq(label + ": one delete", posts, [["delete_archive", {archive_id: "ar1"}]]);
    // Plan #116 E4 Task 4.2: the dock runs "Deleting archive …" and the run's own answer replaces it.
    eq(label + ": message", messages, [["running", fill(dict[lang]["projects.archive_deleting"], name)], ["ok", fill(dict[lang]["ui.archive_deleted"], name)]]);
  }
}
RtkI18n.setLanguage("en");
eq("other placeholders stay", trText("ui.archive_deleted", "x", {}), "Archive “{name}” deleted");
""", stubs=PROJECT_NAME_TEXT_STUBS + r"""
const api = {json: async () => { throw Object.assign(new Error("Line not found."), {status: 404}); }};
const store = {state: {live: {}}}, document = {hidden: false, addEventListener() {}}, addEventListener = () => {};
const restartHoldActive = () => false, PROJECT_READ_TIMEOUT = 20000, FEEDBACK_NOTICE_MS = 1, FEEDBACK_SUCCESS_MS = 1;
const showFeedback = value => { if (value.key === "maintenance") messages.push([value.kind, value.text]); }, rejectionInfo = error => ({text: String(error)});
""", asynchronous=True)
        self.assertEqual(out["failures"], [])



class TestInPlaceRoutes(unittest.TestCase):
    """#110 Task 6: shell.replaceRoute and shell.onFocus switch tabs, sections and focus with +0 history entries."""

    STUBS = r"""
let entries, replaced, pushed, polls, chrome, renders, clicks, errors;
const reset = hash => { entries = [{state: null, hash}]; replaced = 0; pushed = 0; polls = 0; chrome = []; renders = 0; clicks = []; errors = []; store.state.route = resolveRoute(hash); };
const history = {get state() { return entries.at(-1).state; }, set state(value) { entries.at(-1).state = value; },
  replaceState(state, title, url) { replaced += 1; entries[entries.length - 1] = {state, hash: url.split("#")[1]}; },
  pushState() { pushed += 1; }, get length() { return entries.length; }};
const location = {pathname: "/", search: "", get hash() { return "#" + entries.at(-1).hash; }};
const store = {state: {route: null}, set(patch) { Object.assign(this.state, patch); }};
const startPolling = () => { polls += 1; };
const renderRoute = () => { renders += 1; };
const showError = error => errors.push(String(error.message || error));
const shell = {adopt: (route, signal) => { chrome.push(route.path); return true; }};
const overlay = {querySelector: () => null};
const openWhyNot = () => {};
const h = (tag, attrs) => ({attrs, click() { clicks.push(attrs.href); }, remove() {}});
const document = {body: {append() {}}};
const currentRoute = () => resolveRoute(location.hash);
"""

    def test_replace_route_keeps_history_and_refuses_over_a_sheet(self):
        # Finding 3 (R-47): in place only on the same page and the same mount view (a focus/section/tab change of that
        # entry); any other page or view, or a mount still pending, goes through the guarded router (a link click).
        out = run_app_node(ROUTE_PREFIXES + ("function livePollIntervalMs(", "function shellWriteRoute(",
                                             "function shellReplaceRoute(", "function shellNavigate("), r"""
const owner = new AbortController().signal;
reset("device/diagnostics");
eq("same page and view", (shellReplaceRoute("device/diagnostics/field", owner, owner) || {}).path, "device/diagnostics/field");
eq("replaced once", [replaced, pushed, polls, clicks, location.hash, store.state.route.path, chrome], [1, 0, 0, [], "#device/diagnostics/field", "device/diagnostics/field", ["device/diagnostics/field"]]);
reset("device/connections/edit");
eq("other page", shellReplaceRoute("device/access", owner, owner), null);
eq("guarded link instead", [replaced, clicks, store.state.route.path], [0, ["/#device/access"], "device/connections/edit"]);
reset("device");
eq("a section of the device page", (shellReplaceRoute("device/maintenance", owner, owner) || {}).path, "device/maintenance");
eq("section written in place", [replaced, pushed, clicks, location.hash], [1, 0, [], "#device/maintenance"]);
reset("device");
eq("old changes link is a focus of the device page", (shellReplaceRoute("device/changes", owner, owner) || {}).path, "device/changes");
reset("projects/p1");
eq("the stakeout tab is a focus of the page", (shellReplaceRoute("projects/p1/stakeout", owner, owner) || {}).path, "projects/p1/stakeout");
eq("tab written in place", [replaced, pushed, clicks], [1, 0, []]);
// #113 A2: the old import view is the focus import of the same page (its tab opens the import sheet on a fresh mount).
reset("projects/p1");
eq("the import bookmark is a focus of the page", (shellReplaceRoute("projects/p1/import", owner, owner) || {}).path, "projects/p1/import");
eq("focus written in place", [replaced, pushed, clicks], [1, 0, []]);
reset("projects/p1");
eq("other project", shellReplaceRoute("projects/p2", owner, owner), null);
eq("guarded link for the id", clicks, ["/#projects/p2"]);
// A3 (R-50): a different rest (stakeout overview vs target guide, target list vs import) is another sub-screen of the
// mount, never an in-place tab: it goes through the guarded router.
reset("measure/stakeout");
eq("other rest", shellReplaceRoute("measure/stakeout/t1", owner, owner), null);
eq("guarded link for the rest", [replaced, clicks], [0, ["/#measure/stakeout/t1"]]);
reset("device/diagnostics");
busy = "true";
eq("pending mount", shellReplaceRoute("device/diagnostics/field", owner, owner), null);
eq("pending goes through the router", [replaced, clicks], [0, ["/#device/diagnostics/field"]]);
busy = "false";
reset("device/diagnostics");
history.state = {rtkSheet: true};
eq("sheet on top", shellReplaceRoute("device/diagnostics/log", owner, owner), null);
reset("device/diagnostics");
eq("foreign signal", shellReplaceRoute("device/diagnostics/field", new AbortController().signal, owner), null);
const aborted = new AbortController(); aborted.abort();
eq("aborted owner", shellReplaceRoute("device/diagnostics/field", aborted.signal, aborted.signal), null);
eq("no owner", shellReplaceRoute("device/diagnostics/field", undefined, null), null);
eq("nothing written or clicked", [replaced, pushed, polls, clicks], [0, 0, 0, []]);
""", stubs=self.STUBS + "let busy = \"false\";\nconst main = {getAttribute: name => name === \"aria-busy\" ? busy : null};\n")
        self.assertEqual(out["failures"], [])

    def test_focus_handler_replaces_hash_without_remount(self):
        out = run_app_node(ROUTE_PREFIXES + ("function livePollIntervalMs(", "function shellWriteRoute(",
                                             "function shellNavigate("), r"""
const VIEW_MOUNTS = {};
const calls = [];
const handler = {fn: route => calls.push([route.page, route.params.focus || null, route.path])};
reset("measure");
shellNavigate("measure/why", handler);
eq("focus in place", [replaced, pushed, renders, clicks, location.hash, calls], [1, 0, 0, [], "#measure/why", [["measure", "why", "measure/why"]]]);
shellNavigate("measure/why", handler);
eq("identical path calls again", [replaced, pushed, calls.length], [1, 0, 2]);
eq("history unchanged", history.length, 1);
shellNavigate("projects", handler);
eq("other page is a link click", [clicks, calls.length], [["/#projects"], 2]);
reset("measure");
shellNavigate("measure/why", null);
eq("no handler is a link click", clicks, ["/#measure/why"]);
reset("measure");
history.state = {rtkSheet: true};
shellNavigate("measure/why", handler);
eq("sheet on top is a link click", [clicks, calls.length], [["/#measure/why"], 2]);
reset("measure");
shellNavigate("measure/why", {fn() { throw new Error("handler failed"); }});
eq("a failing handler goes to showError", errors, ["handler failed"]);
""", stubs=self.STUBS)
        self.assertEqual(out["failures"], [])

    def test_shell_registers_one_focus_handler_per_owner(self):
        source_text = source("35-components.js")
        self.assertIn("onFocus(fn,signal=owner){", source_text)
        self.assertIn("replaceRoute(path,signal=owner){return shellReplaceRoute(path,signal,owner);}", source_text)
        self.assertIn("navigate(path){return shellNavigate(path,focusHandler);}", source_text)


class TestReplaceMount(unittest.TestCase):
    """#112 A0: shellReplaceMount switches two pages of one mount in place (the later field modes), behind the same
    fences as shellReplaceRoute, the dirty guard and the current owner after its await; it never navigates itself."""

    PREFIXES = ROUTE_PREFIXES + ("function livePollIntervalMs(", "function shellWriteRoute(", "async function shellReplaceMount(")
    STUBS = TestInPlaceRoutes.STUBS + r"""
let busy = "false", guardCalls = 0, guard = async () => true;
const main = {getAttribute: name => name === "aria-busy" ? busy : null, querySelector: () => null};
const VIEW_MOUNTS = {};
async function fieldSetupBeforeRoute() { guardCalls += 1; return guard(); }
const held = () => { let release; const promise = new Promise(resolve => { release = resolve; }); return {promise, release}; };
const settle = () => new Promise(resolve => setTimeout(resolve, 0));
let current = new AbortController().signal;
const owner = () => current;
const writes = () => [replaced, pushed, polls, clicks.length, chrome.length];
"""

    def run_case(self, body):
        out = run_app_node(self.PREFIXES, body, stubs=self.STUBS, asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_replace_mount_switches_pages_of_one_mount_in_place(self):
        self.run_case(r"""
const field = () => {}, other = () => {};
VIEW_MOUNTS.measure = field; VIEW_MOUNTS["measure-stakeout"] = field; VIEW_MOUNTS.project = other;
reset("measure"); guardCalls = 0;
const route = await shellReplaceMount("measure/stakeout", current, owner);
eq("same mount: the route", route && [route.page, route.path], ["measure-stakeout", "measure/stakeout"]);
eq("one replaceState, no push, one poll restart, no link", [replaced, pushed, polls, clicks, guardCalls], [1, 0, 1, [], 1]);
eq("hash, store and shell adoption follow", [location.hash, store.state.route.path, chrome], ["#measure/stakeout", "measure/stakeout", ["measure/stakeout"]]);
eq("history length unchanged", history.length, 1);
eq("and back", (await shellReplaceMount("measure", current, owner) || {}).path, "measure");
eq("back is one more write", [replaced, pushed, polls, clicks.length, location.hash], [2, 0, 2, 0, "#measure"]);
VIEW_MOUNTS["measure-stakeout"] = other;
reset("measure"); guardCalls = 0;
eq("different mounts", await shellReplaceMount("measure/stakeout", current, owner), null);
eq("no write, no navigation, no guard", [writes(), guardCalls], [[0, 0, 0, 0, 0], 0]);
delete VIEW_MOUNTS["measure-stakeout"]; delete VIEW_MOUNTS.measure;
eq("two missing mounts are not one mount", await shellReplaceMount("measure/stakeout", current, owner), null);
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = "field";
eq("a mount must be callable", await shellReplaceMount("measure/stakeout", current, owner), null);
eq("neither reaches the guard", guardCalls, 0);
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = field;
reset("projects/p1");
eq("other id", await shellReplaceMount("projects/p2", current, owner), null);
eq("nothing written or clicked", writes(), [0, 0, 0, 0, 0]);
""")

    def test_replace_mount_switches_targets_of_the_stakeout_mode_in_place(self):
        # #113 B1.2 (Q13): only measure-stakeout has a rest; a target change of the mode writes the hash in place, the
        # separate setup mount still refuses.
        self.run_case(r"""
const field = () => {};
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = field; VIEW_MOUNTS["field-setup"] = () => {};
reset("measure/stakeout/t1"); guardCalls = 0;
const route = await shellReplaceMount("measure/stakeout/t2", current, owner);
eq("other target, same mount", route && [route.page, route.params.rest], ["measure-stakeout", ["t2"]]);
eq("one replaceState, no push", [replaced, pushed, guardCalls, location.hash, history.length], [1, 0, 1, "#measure/stakeout/t2", 1]);
reset("measure/stakeout/t1");
eq("the setup has its own mount", await shellReplaceMount("measure/setup", current, owner), null);
""")

    def test_replace_mount_refuses_when_the_dirty_guard_says_no(self):
        self.run_case(r"""
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = () => {};
reset("measure"); guard = async () => false;
eq("dirty guard refuses", await shellReplaceMount("measure/stakeout", current, owner), null);
eq("asked once, nothing written, nothing navigated", [guardCalls, writes(), location.hash, store.state.route.path], [1, [0, 0, 0, 0, 0], "#measure", "measure"]);
""")

    def test_replace_mount_refuses_a_stale_owner(self):
        self.run_case(r"""
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = () => {};
reset("measure");
eq("signal of an earlier route", await shellReplaceMount("measure/stakeout", new AbortController().signal, owner), null);
const ended = new AbortController(); current = ended.signal; ended.abort();
eq("aborted owner", await shellReplaceMount("measure/stakeout", current, owner), null);
eq("no owner", await shellReplaceMount("measure/stakeout", undefined, () => undefined), null);
eq("stale callers never reach the guard", [guardCalls, writes()], [0, [0, 0, 0, 0, 0]]);
current = new AbortController().signal;
const first = current, gate = held(); guard = () => gate.promise;
const pending = shellReplaceMount("measure/stakeout", first, owner);
await settle();
current = new AbortController().signal;
gate.release(true);
eq("owner changed during the guard await", await pending, null);
const route = new AbortController(); current = route.signal; const second = held(); guard = () => second.promise;
const late = shellReplaceMount("measure/stakeout", current, owner);
await settle(); route.abort(); second.release(true);
eq("owner aborted during the guard await", await late, null);
eq("nothing written after either await", [guardCalls, writes(), location.hash], [2, [0, 0, 0, 0, 0], "#measure"]);
""")

    def test_replace_mount_refuses_over_a_sheet_or_while_mounting(self):
        self.run_case(r"""
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = () => {};
reset("measure"); history.state = {rtkSheet: true};
eq("sheet on top", await shellReplaceMount("measure/stakeout", current, owner), null);
reset("measure"); busy = "true";
eq("mount pending", await shellReplaceMount("measure/stakeout", current, owner), null);
busy = "false";
eq("neither asks the guard", guardCalls, 0);
reset("measure"); let gate = held(); guard = () => gate.promise;
let pending = shellReplaceMount("measure/stakeout", current, owner);
await settle(); history.state = {rtkSheet: true}; gate.release(true);
eq("sheet opened during the guard await", await pending, null);
reset("measure"); gate = held(); guard = () => gate.promise;
pending = shellReplaceMount("measure/stakeout", current, owner);
await settle(); busy = "true"; gate.release(true);
eq("mount started during the guard await", await pending, null);
busy = "false";
reset("measure"); gate = held(); guard = () => gate.promise;
pending = shellReplaceMount("measure/stakeout", current, owner);
await settle(); history.replaceState(null, "", "/#projects"); replaced = 0; gate.release(true);
eq("route moved during the guard await", await pending, null);
eq("no write and no navigation in any case", writes(), [0, 0, 0, 0, 0]);
""")

    def test_replace_mount_checks_before_write_once_after_the_guard(self):
        self.run_case(r"""
VIEW_MOUNTS.measure = VIEW_MOUNTS["measure-stakeout"] = () => {};
const order = [];
reset("measure"); guard = async () => { order.push("guard"); return true; };
eq("before-write refuses", await shellReplaceMount("measure/stakeout", current, owner, () => { order.push("before"); return false; }), null);
eq("called once, after the guard; nothing written", [order, writes()], [["guard", "before"], [0, 0, 0, 0, 0]]);
order.length = 0;
eq("only exactly true writes", await shellReplaceMount("measure/stakeout", current, owner, () => { order.push("before"); return 1; }), null);
order.length = 0;
const route = await shellReplaceMount("measure/stakeout", current, owner, () => { order.push("before:" + location.hash); return true; });
eq("before-write runs right before the write", [route && route.path, order, writes()], ["measure/stakeout", ["guard", "before:#measure"], [1, 0, 1, 0, 1]]);
""")


if __name__ == "__main__":
    unittest.main()
