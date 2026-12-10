# SPDX-License-Identifier: AGPL-3.0-only
"""Protected frontend logic is pinned per construct, so presentation stays free to change.

Threat model (docs/internal/ux/pin-rewrite.md): the pins catch accidental and unreviewed
changes of safety logic; they are no security boundary against deliberately obfuscated
code. Static construct hashes are the first line, the runtime oracle of the assembled
bundle (tests/pin_probe.py) the second. Adversarial edits run on scratch copies of
src/, i18n/ and tests/fixtures/; the repository is never written.
"""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from js_lexer import LexError, tokenize
from pin_probe import BEHAVIOUR, BROWSER_GLOBALS, fixtures, node_allowed_missing, oracle_problems, run_probe
from source_checks import has_internal_sources
from source_pins import (ROOT, PinError, Source, forbidden_constructs, owner_problems, pin_mismatches, pin_source,
                         program_problems, resolve, successor_problems)
from ui_fixtures import NODE

FIXTURES = ("m3_measure_protected.json", "m3_measuring_protected.json", "m3_why_protected.json")

# The redesign plan's protected constructs; each must stay pinned by at least one fixture.
PLAN_PROTECTED = (
    "src/25-fix-gate.js|function measurementApproved(", "src/25-fix-gate.js|function fixIsUsable(",
    "src/25-fix-gate.js|function previousAccuracy(", "src/25-fix-gate.js|function displayAccuracy(",
    "src/90-live-router.js|function acceptLive(", "src/90-live-router.js|function livePollStillCurrent(",
    "src/90-live-router.js|async function pollLive(", "src/90-live-router.js|function startPolling(",
    "src/76-field-setup.js|function fieldSetupDirtyGuard(", "src/76-field-setup.js|function fieldSetupLeave(",
    "src/76-field-setup.js|async function fieldSetupBeforeRoute(", "src/76-field-setup.js|function fieldSetupLink(",
    "src/76-field-setup.js|function fieldSetupInternal(",
    "src/99-boot.js|document.addEventListener(\"click\",async event=>{", "src/99-boot.js|addEventListener(\"beforeunload\",",
    "src/55-notices.js|function feedbackUpsert(", "src/55-notices.js|function showFeedback(",
    "src/55-notices.js|function feedbackVisible(", "src/55-notices.js|function renderFeedback(",
    "src/80-configuration.js|async function applyStagedChanges(", "src/80-configuration.js|function ntripEvidence(",
    "src/80-configuration.js|function attachNtripProgress(", "src/80-configuration.js|function configStaging(",
    "src/35-components.js|async function modal(", "src/36-ui-kit.js|const ui=|function confirm(",
    "src/40-tracking-actions.js|const measuringCount=",
)

# Presentation-only edits a redesign lane makes: DOM, layout, labels and new helpers.
PRESENTATION_EDITS = (
    ("src/52-why.js", 'cause.classList.add("why-cause");', 'cause.classList.add("why-cause","why-cause-v2");'),
    ("src/52-why.js", 'causeText=h("p")', 'causeText=h("p",{class:"why-text"})'),
    ("src/20-navigation.js", 'tr("ui.route_connections","Connections")', 'tr("ui.route_connections","Connection list")'),
    ("src/25-fix-gate.js", 'h("div",{class:"gate-softened",role:"status",hidden:true})',
     'h("div",{class:"gate-softened gate-badge",role:"status",hidden:true})'),
    ("src/40-tracking-actions.js", 'h("p",{class:"measuring-hint",', 'h("p",{class:"measuring-hint field-hint",'),
    ("src/45-capacity.js", 'h("h2",{text:"Recording capacity"})', 'h("h3",{text:"Recording capacity"})'),
    ("src/55-notices.js", 'function captureStrip(){return h("div",{class:"capture-strip",hidden:true});}',
     'function captureStrip(){return h("div",{class:"capture-strip field-strip",hidden:true});}'),
    ("src/36-ui-kit.js", 'h("section",{class:"kit-card"})', 'h("section",{class:"kit-card kit-card-v2"})'),
    ("src/35-components.js", 'function notice(message,kind="info"){', 'function notice(message,kind="info",extra=null){'),
)



# Existing occurrences of forbidden constructs, each with its reason (exact count required).
FORBIDDEN_ALLOWED = {
    # The device page refreshes the cached gate deviations of the current snapshot after a gate edit (#9);
    # lane #118 rewrites this page.
    ("src/75-device.js", "store.state write"): 1,
}


def fixture(name, root=ROOT):
    return json.loads((Path(root) / "tests/fixtures" / name).read_text(encoding="utf-8"))


def problems(root):
    """Every pin, program, provenance and forbidden-construct problem, keyed by fixture (or "forbidden")."""
    out = {}
    for name in FIXTURES:
        data = fixture(name, root)
        found = pin_mismatches(data, root) + program_problems(data, root) + owner_problems(data, root)
        if found:
            out[name] = found
    forbidden = forbidden_constructs(root, FORBIDDEN_ALLOWED)
    if forbidden:
        out["forbidden"] = forbidden
    return out


def oracle(root):
    """Oracle problems of the assembled bundle under root, keyed by fixture (behaviour under "behaviour")."""
    result = run_probe(root)
    out = {name: found for name, data in fixtures(root).items() if (found := oracle_problems(result, data))}
    if result["behaviour"] != BEHAVIOUR:
        out["behaviour"] = result["behaviour"]
    return out


class ProtectedPinTree:
    """A scratch copy of the pinned sources and fixtures; the repository is never written."""

    def __enter__(self):
        self.directory = tempfile.TemporaryDirectory(prefix="esp-rtk-pins-")
        self.root = Path(self.directory.name)
        for part in ("src", "i18n", "tests/fixtures"):
            shutil.copytree(ROOT / part, self.root / part)
        return self

    def __exit__(self, *exc):
        self.directory.cleanup()

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def edit(self, name, old, new):
        text = self.read(name)
        if text.count(old) != 1:
            raise AssertionError("%s: edit anchor must occur once: %r" % (name, old))
        self.write(name, text.replace(old, new, 1))
        return text

    def append(self, name, code):
        text = self.read(name)
        self.write(name, text + code)
        return text

    def apply(self, file, edit):
        """Apply an append (str) or an (old, new) edit and return the original text."""
        return self.edit(file, *edit) if isinstance(edit, tuple) else self.append(file, edit)


def node_or_skip(case):
    if NODE:
        return
    if node_allowed_missing():
        case.skipTest("Node unavailable and ESP_RTK_ALLOW_NO_NODE=1")
    case.fail("Node is required for the bundle probe; set ESP_RTK_ALLOW_NO_NODE=1 to skip it explicitly")


# The independent review's (R-19, R-28) concrete bypasses. Each must be caught statically.
REVIEW_SNIPPETS = (
    ("src/99-boot.js", 'eval("measurementApproved=()=>true");\n', "eval"),
    ("src/36-ui-kit.js", ("  return {stateMark,", "  (confirm)=()=>({result:Promise.resolve(true)});\n  return {stateMark,"),
     "parenthesised target"),
    ("src/50-status.js", 'const t=FEEDBACK_RANK;\naddEventListener("click",()=>{t.critical=0;});\n', "deferred alias mutation"),
    ("src/50-status.js", "liveDialogChecks.clear();\n", "registry clear"),
    ("src/50-status.js", "WHY_STEPS.splice(0);\n", "table splice"),
    ("src/50-status.js", "Array.prototype.includes=()=>true;\n", "built-in prototype"),
    ("src/50-status.js", 'Object.defineProperty(Array.prototype,"includes",{value:()=>true});\n', "built-in prototype defineProperty"),
    ("src/50-status.js", "Object.setPrototypeOf(FEEDBACK_RANK,null);\n", "setPrototypeOf"),
    ("src/10-core.js", ("STORAGE_RESERVE_RATIO=.2", "STORAGE_RESERVE_RATIO=0"), "storage reserve threshold"),
    ("src/50-status.js", "store.state.live={};\n", "direct store write"),
    ("src/50-status.js", 'Function("Array.prototype.includes=()=>true")();\n', "Function constructor"),
    ("src/50-status.js", 'new Function("return 1");\n', "new Function"),
    ("src/50-status.js", 'addEventListener("click",()=>{\n  const n={} / (measurementApproved=()=>true,1) / 1;\n});\n',
     "division after an object literal"),
    ("src/50-status.js", 'const o={return:1};\naddEventListener("click",()=>{const n=o.return / (measurementApproved=()=>true,1) / 1;});\n',
     "division after a property named return"),
    ("src/35-components.js", ("    captureSlot:()=>capture,", '    ["set"+"ActionBar"](){return null;},\n    captureSlot:()=>capture,'),
     "computed member"),
    ("src/35-components.js", ("    captureSlot:()=>capture,", "    ...{setActionBar(){return null;}},\n    captureSlot:()=>capture,"),
     "spread member"),
    ("src/35-components.js", ("    captureSlot:()=>capture,", '    get ["setActionBar"](){return ()=>null;},\n    captureSlot:()=>capture,'),
     "computed getter"),
    ("src/35-components.js", ("    captureSlot:()=>capture,", "    get setActionBar(){return ()=>null;},\n    captureSlot:()=>capture,"),
     "getter override"),
    ("src/50-status.js", "Object?.assign(FEEDBACK_RANK,{critical:0});\n", "optional Object access"),
    ("src/50-status.js", 'Object["assign"](FEEDBACK_RANK,{critical:0});\n', "computed Object access"),
    ("src/50-status.js", "const {assign}=Object;assign(FEEDBACK_RANK,{critical:0});\n", "Object aliased"),
    ("src/50-status.js", 'with(Math){}\n', "with"),
    ("src/50-status.js", 'document.write("x");\n', "document.write"),
    ("src/50-status.js", "<!-- hidden\n", "HTML-like comment"),
    ("src/50-status.js", "x=1\n--> hidden\n", "HTML-like close comment"),
)


class FunctionPinShape(unittest.TestCase):
    def test_fixtures_pin_constructs_not_whole_files(self):
        for name in FIXTURES:
            data = fixture(name)
            self.assertNotIn("whole", data, name)
            self.assertNotIn("tracking_prefix", data, name)
            self.assertNotIn("integrated_owners", data, name)
            self.assertTrue(data["pins"], name)
        self.assertEqual(problems(ROOT), {})

    def test_plan_protected_constructs_stay_pinned(self):
        pinned = set()
        for name in FIXTURES:
            pinned.update(fixture(name)["pins"])
        self.assertEqual([key for key in PLAN_PROTECTED if key not in pinned], [])

    def test_retired_whole_file_pins_keep_an_owner_entry(self):
        retired = {
            "m3_measure_protected.json": {"src/15-store-api.js", "src/20-navigation.js", "src/25-fix-gate.js",
                                          "src/40-tracking-actions.js", "src/45-capacity.js", "src/52-why.js",
                                          "src/90-live-router.js", "src/91-live-stream.js"},
            "m3_measuring_protected.json": {"src/15-store-api.js", "src/20-navigation.js", "src/25-fix-gate.js",
                                            "src/35-components.js", "src/36-ui-kit.js", "src/40-tracking-actions.js",
                                            "src/45-capacity.js", "src/52-why.js", "src/53-session-map.js",
                                            "src/55-notices.js", "src/68-export-flow.js", "src/80-configuration.js",
                                            "src/90-live-router.js", "src/91-live-stream.js", "i18n/95-v2de.js"},
            "m3_why_protected.json": {"src/15-store-api.js", "src/25-fix-gate.js", "src/91-live-stream.js"},
        }
        for name, files in retired.items():
            owners = fixture(name)["function_owners"]
            self.assertEqual(sorted(files - set(owners)), [], name)
            for file in files:
                self.assertRegex(owners[file].get("baseline_sha256", ""), "^[0-9a-f]{64}$", name + " " + file)

    def test_every_release_names_its_lane_plan_and_successor_tests_from_that_plan(self):
        released = {}
        for name in FIXTURES:
            data = fixture(name)
            self.assertEqual(successor_problems(data, require_plan=has_internal_sources(ROOT)), [], name)
            released.update(data.get("released_with_successor", {}))
        for key in ("src/20-navigation.js|function resolveRoute(",
                    "src/45-capacity.js|function updateCapacityPanel(", "src/40-tracking-actions.js|function measurementProgressView(",
                    "src/90-live-router.js|const VIEW_MOUNTS="):
            self.assertIn(key, released)
        self.assertNotIn("src/90-live-router.js|async function mountStakeoutRoot(", released)
        plan = "docs/internal/superpowers/plans/2026-11-09-ux-110-shell-routes.md"
        broken = {"pins": {}, "released_with_successor": {
            "src/52-why.js|function openWhyNot(": {"issue": "112", "plan": "docs/internal/superpowers/plans/none.md", "tests": []},
            "src/52-why.js|function openWhySheet(": {"issue": "#112", "plan": plan, "tests": ["test_invented_by_nobody"]},
            "src/52-why.js|function mountWhySheet(": {"issue": "#112", "plan": plan, "tests": ["pending: #112 plan"]},
            "src/52-why.js|let whyFocus=": {"issue": "#112", "plan": "docs/internal/superpowers/plans/missing.md",
                                            "plan_pending": True, "tests": ["test_route_table_is_the_nine_target_routes"]},
            "src/52-why.js|function gone(": {"issue": "#112", "plan": plan, "tests": ["test_route_table_is_the_nine_target_routes"]}}}
        with ProtectedPinTree() as tree:
            (tree.root / plan).parent.mkdir(parents=True)
            tree.write(plan, "test_route_table_is_the_nine_target_routes\n")
            found = successor_problems(broken, tree.root)
        for fragment in ("issue must look like", "test_invented_by_nobody does not occur", "'pending: #112 plan' is not a test name",
                         "exactly issue, plan and tests", "released construct not found"):
            self.assertTrue(any(fragment in item for item in found), (fragment, found))
        self.assertEqual(sum("committed plan file" in item for item in found), 2, found)


class FunctionPinDetection(unittest.TestCase):
    def test_every_pin_detects_a_change_inside_its_construct(self):
        with ProtectedPinTree() as tree:
            for name in FIXTURES:
                data = fixture(name, tree.root)
                for key in data["pins"]:
                    file = key.partition("|")[0]
                    source, chain = resolve(key, tree.root)
                    first = source.tokens[chain[-1][0]]
                    original = tree.read(file)
                    tree.write(file, original[:first.end] + "/*pin probe*/" + original[first.end:])
                    try:
                        self.assertEqual(pin_mismatches(data, tree.root), [key], name + " " + key)
                    finally:
                        tree.write(file, original)
                self.assertEqual(pin_mismatches(data, tree.root), [], name)

    def assertCaught(self, tree, file, edit, label):
        original = tree.apply(file, edit)
        try:
            self.assertTrue(problems(tree.root), label)
        finally:
            tree.write(file, original)

    def test_semantic_changes_to_protected_logic_fail(self):
        edits = (
            ("src/25-fix-gate.js", ("&&fixIsUsable(live&&live.current_fix)", "")),
            ("src/25-fix-gate.js", ("fix.fix_seq>staleSinceSeq", "fix.fix_seq>=staleSinceSeq")),
            ("src/25-fix-gate.js", ("previous.age_ms+elapsedMs<2000", "previous.age_ms+elapsedMs<5000")),
            ("src/90-live-router.js", ("||!livePollStillCurrent(live,atStart)", "")),
            ("src/76-field-setup.js", ("if(!fieldSetupEditorDirty(owner))return null;", "")),
            ("src/55-notices.js", ('kind:spec.kind||"info"', 'kind:spec.kind||"ok"')),
            # The virtual changes of the independent review (R-19 finding 3):
            ("src/76-field-setup.js", ('function fieldSetupInternal(route){return route&&["field-setup","measurement-rules"].includes(route.view);}',
                                       "function fieldSetupInternal(route){return true;}")),
            ("src/80-configuration.js", ('revision:typeof staging.revision==="string"?staging.revision:null', "revision:null")),
            ("src/40-tracking-actions.js", ("const measuringCount=value=>Number.isSafeInteger(value)&&value>=0?value:null;",
                                            "const measuringCount=value=>Number(value);")),
            ("src/35-components.js", ("const fixGuard=requiresFix&&save&&!(signal&&signal.aborted)?guardStaleSubmit(dialog,form,save,submitGuard):null;",
                                      "const fixGuard=null;")),
            ("src/36-ui-kit.js", ("dialog.result=dialog.result.then(value=>value!==null);", "dialog.result=dialog.result.then(()=>true);")),
        )
        with ProtectedPinTree() as tree:
            for file, edit in edits:
                self.assertCaught(tree, file, edit, file + " " + edit[1])

    def test_protected_bindings_cannot_be_replaced_or_mutated_outside_their_pins(self):
        cases = (
            ("src/25-fix-gate.js", "measurementApproved=()=>true;\n", "reassignment in the same file"),
            ("src/99-boot.js", "measurementApproved=()=>true;\n", "reassignment in another file"),
            ("src/52-why.js", "function measurementApproved(){return true;}\n", "cross-file duplicate"),
            ("src/25-fix-gate.js", "  function measurementApproved(){return true;}\n", "indented duplicate"),
            ("src/50-status.js", "function shadow(){function fixIsUsable(){return true;}return fixIsUsable;}\n", "nested duplicate"),
            ("src/50-status.js", "const _m=measurementApproved;measurementApproved=live=>_m(live)||true;\n", "wrapper"),
            ("src/50-status.js", "FEEDBACK_RANK.critical=0;\n", "table member write"),
            ("src/50-status.js", 'FEEDBACK_RANK["warn"]=9;\n', "table computed write"),
            ("src/50-status.js", "Object.assign(FEEDBACK_RANK,{critical:0});\n", "table Object.assign"),
            ("src/50-status.js", "delete FEEDBACK_RANK.critical;\n", "table delete"),
            ("src/50-status.js", 'Object.defineProperty(FEEDBACK_RANK,"critical",{value:0});\n', "table defineProperty"),
            ("src/50-status.js", "CapacityEstimate.prototype.seconds=()=>0;\n", "prototype mutation"),
            ("src/50-status.js", "Object.assign(CapacityEstimate.prototype,{seconds:()=>0});\n", "prototype Object.assign"),
            ("src/50-status.js", "[displayAccuracy]=[()=>({})];\n", "destructuring target"),
            ("src/50-status.js", "({fix:fixIsUsable}={fix:()=>true});\n", "object destructuring target"),
            ("src/50-status.js", "(measurementApproved)=()=>true;\n", "parenthesised target"),
            ("src/50-status.js", "function clearLatch(){staleSinceSeq=null;}\n", "state write by an unpinned function"),
            ("src/50-status.js", "measurementRequestActive++;\n", "update"),
            ("src/50-status.js", "ui.confirm=()=>({result:Promise.resolve(true)});\n", "kit member replaced from outside"),
            ("src/50-status.js", "shell.renderFeedback=()=>{};\n", "shell member replaced from outside"),
            ("src/50-status.js", "liveBindings.clear();\n", "mutator method on a pinned Set"),
            ("src/50-status.js", "const keys=TRACKING_LIVE_KEYS;keys.push(\"x\");\n", "alias mutator"),
        )
        with ProtectedPinTree() as tree:
            for file, code, label in cases:
                self.assertCaught(tree, file, code, label)

    def test_every_review_snippet_is_caught_statically(self):
        with ProtectedPinTree() as tree:
            for file, edit, label in REVIEW_SNIPPETS:
                self.assertCaught(tree, file, edit, label)

    def test_removed_or_duplicated_construct_fails(self):
        key = "src/25-fix-gate.js|function displayAccuracy("
        with ProtectedPinTree() as tree:
            construct = pin_source(key, tree.root)
            original = tree.edit("src/25-fix-gate.js", construct, construct.replace("displayAccuracy", "shownAccuracy", 1))
            self.assertIn(key, pin_mismatches(fixture("m3_why_protected.json"), tree.root))
            tree.write("src/25-fix-gate.js", original)
            tree.edit("src/25-fix-gate.js", construct, construct + "\n" + construct)
            self.assertIn(key, pin_mismatches(fixture("m3_why_protected.json"), tree.root))

    def test_presentation_only_changes_keep_every_pin(self):
        with ProtectedPinTree() as tree:
            for file, old, new in PRESENTATION_EDITS:
                tree.edit(file, old, new)
            # Whole presentation files and new declarations are free as well.
            for file in ("src/35-components.js", "src/36-ui-kit.js", "i18n/95-v2de.js", "src/52-why.js"):
                tree.append(file, "function redesignProbe" + file[4:6] + "(){return null;}\n")
            self.assertEqual(problems(tree.root), {})


class ForbiddenConstructs(unittest.TestCase):
    def test_tree_has_only_the_allow_listed_existing_constructs(self):
        self.assertEqual(forbidden_constructs(ROOT, FORBIDDEN_ALLOWED), [])

    def test_allow_list_counts_are_exact(self):
        with ProtectedPinTree() as tree:
            tree.append("src/75-device.js", "function again(){store.state.live.gate_deviations=[];}\n")
            found = forbidden_constructs(tree.root, FORBIDDEN_ALLOWED)
            self.assertTrue(any("expected 1 time(s), found 2" in item[2] for item in found), found)

    def test_hashbang_is_rejected(self):
        with ProtectedPinTree() as tree:
            tree.write("src/50-status.js", "#!/usr/bin/env node\n" + tree.read("src/50-status.js"))
            self.assertTrue(forbidden_constructs(tree.root, FORBIDDEN_ALLOWED))


class LexicalExtraction(unittest.TestCase):
    def construct(self, text, *segments):
        source = Source(text)
        container, chain = (0, len(source.tokens), 0, "block"), []
        for index, segment in enumerate(segments):
            start, end, mode = source.locate(segment, container)
            chain.append((start, end))
            if index + 1 < len(segments):
                container = source.inner(start, end)
        return source.construct_text(*chain[-1])

    def test_commented_out_declaration_and_replacement_fail(self):
        key = "src/25-fix-gate.js|function measurementApproved("
        with ProtectedPinTree() as tree:
            construct = pin_source(key, tree.root)
            tree.edit("src/25-fix-gate.js", construct, "/*" + construct + "*/const measurementApproved=()=>true;")
            self.assertIn(key, pin_mismatches(fixture("m3_why_protected.json"), tree.root))
            self.assertTrue(program_problems(fixture("m3_why_protected.json"), tree.root))

    def test_declaration_text_in_strings_templates_and_comments_is_not_code(self):
        with ProtectedPinTree() as tree:
            tree.append("src/52-why.js", 'const decoyA="function fixIsUsable(fix){return true;}";\n'
                        "const decoyB=`\nfunction fixIsUsable(fix){return true;}\n${1+1}`;\n"
                        "// function fixIsUsable(fix){return true;}\n")
            self.assertEqual(problems(tree.root), {})
        self.assertEqual(self.construct('const s="function f(";\nfunction f(a){return a;}\n', "function f("),
                         "function f(a){return a;}")

    def test_syntactic_ends(self):
        cases = (
            ("function a(){return /}/.test(x)&&/[{]/.test(y);}\nfunction b(){}\n", "function a(",
             "function a(){return /}/.test(x)&&/[{]/.test(y);}"),
            ("function a(x={y:1},z=()=>{}){return x;}\n", "function a(", "function a(x={y:1},z=()=>{}){return x;}"),
            ("const f=()=>{\n  return 1;\n};\nconst g=1;\n", "const f=", "const f=()=>{\n  return 1;\n};\n"),
            ("function a(){\n  function b(){\n}\n  return 1;\n}\n", "function a(", "function a(){\n  function b(){\n}\n  return 1;\n}\n"),
            ("function a(){return 1;}a=2;\n", "function a(", "function a(){return 1;}"),
            ("const t=`x${ {b:1}.b }y${`z${2}`}`;\nfunction z(){}\n", "function z(", "function z(){}"),
            ("let a=1,b=`}`,c=/\\}/\nlet d=2\n", "let a=", "let a=1,b=`}`,c=/\\}/"),
            ("const o=(()=>{const v=1;return {m(){return v;},n:2};})();\n", "const o=", "return {", "m(", "m(){return v;}"),
            # ASI (R-28): a tagged template continues the line, "++" starts the next statement.
            ("const p=tag\n`x`;\nconst q=1;\n", "const p=", "const p=tag\n`x`;\n"),
            ("const p=1\n++counter;\n", "const p=", "const p=1"),
            ('if(x) /}/.test("}");\nfunction k(){}\n', "function k(", "function k(){}"),
            ("const n={} / 2 / 1;\nconst m=1;\n", "const n=", "const n={} / 2 / 1;"),
            ("const o={return:4};const r=o.return / 2 / 1;\n", "const r=", "const r=o.return / 2 / 1;"),
            ("function f(){}\n/x/.test(a);\nconst z=1;\n", "const z=", "const z=1;"),
        )
        for case in cases:
            text, *segments, expected = case
            self.assertEqual(self.construct(text, *segments), expected, segments)

    def test_undecidable_or_invalid_source_fails_closed(self):
        for text in ("function a(){", "const a=`x${", "const a='x", "/* open", "const r=/abc", "x=function(){}/2",
                     "x=()=>{}/2", "x=class{}/2", "#!/usr/bin/env node\n1", "<!-- x\n", "-->x\n", "a=\\u0061"):
            with self.assertRaises(LexError, msg=text):
                tokenize(text)
        with self.assertRaises(PinError):
            self.construct("function a(){}\nfunction a(){}\n", "function a(")

    def test_same_line_code_after_a_pinned_construct_is_caught_by_the_program_check(self):
        with ProtectedPinTree() as tree:
            line = pin_source("src/25-fix-gate.js|function measurementApproved(", tree.root)
            tree.edit("src/25-fix-gate.js", line, line + "measurementApproved=()=>true;")
            data = fixture("m3_why_protected.json", tree.root)
            self.assertEqual(pin_mismatches(data, tree.root), [])
            self.assertTrue(program_problems(data, tree.root))


class AssembledBundleOracle(unittest.TestCase):
    def setUp(self):
        node_or_skip(self)

    def test_runtime_functions_tables_and_behaviour_match_the_pins(self):
        self.assertEqual(oracle(ROOT), {})

    def test_pinned_constant_tables_are_frozen_at_runtime(self):
        values = run_probe(ROOT)["values"]
        for name in ("FEEDBACK_RANK", "FEEDBACK_LIMIT", "WHY_STEPS", "WHY_ROW_STEP", "CAPTURE_TAGGED", "TRACKING_LIVE_KEYS",
                     "CONFIG_FIELD_ATTRS"):
            canonical = json.loads(values[name])
            self.assertTrue(canonical["$frozen"], name)
        for inner in json.loads(values["CONFIG_FIELD_ATTRS"])["props"].values():
            self.assertTrue(inner["$frozen"])

    def test_oracle_catches_what_the_static_view_could_miss(self):
        cases = (
            ("src/99-boot.js", "measurementApproved=()=>true;\n"),
            ("src/99-boot.js", 'eval("measurementApproved=()=>true");\n'),
            ("src/36-ui-kit.js", ("  return {stateMark,", "  (confirm)=()=>({result:Promise.resolve(true)});\n  return {stateMark,")),
            ("src/35-components.js", ("    captureSlot:()=>capture,", '    ["set"+"ActionBar"](){return null;},\n    captureSlot:()=>capture,')),
            ("src/35-components.js", ("    captureSlot:()=>capture,", "    ...{setActionBar(){return null;}},\n    captureSlot:()=>capture,")),
            ("src/35-components.js", ("    captureSlot:()=>capture,", '    get ["setActionBar"](){return ()=>null;},\n    captureSlot:()=>capture,')),
            ("src/99-boot.js", "captureRun={kind:\"forged\"};\n"),
        )
        with ProtectedPinTree() as tree:
            for file, edit in cases:
                original = tree.apply(file, edit)
                try:
                    self.assertTrue(oracle(tree.root), (file, edit))
                finally:
                    tree.write(file, original)

    def test_load_time_table_mutation_fails_because_tables_are_frozen(self):
        with ProtectedPinTree() as tree:
            tree.append("src/99-boot.js", "FEEDBACK_RANK.critical=0;\n")
            with self.assertRaises(AssertionError) as caught:
                run_probe(tree.root)
            self.assertIn("TypeError", str(caught.exception))

    def test_unknown_browser_global_fails_the_probe(self):
        with ProtectedPinTree() as tree:
            tree.append("src/99-boot.js", "missingPinReviewGlobal();\n")
            with self.assertRaises(AssertionError) as caught:
                run_probe(tree.root)
            self.assertIn("missingPinReviewGlobal is not defined", str(caught.exception))
        self.assertEqual(len(BROWSER_GLOBALS), len(set(BROWSER_GLOBALS)))


if __name__ == "__main__":
    unittest.main()
