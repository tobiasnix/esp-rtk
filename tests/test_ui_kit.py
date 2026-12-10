# SPDX-License-Identifier: AGPL-3.0-only
"""Source/build contracts for the v3 library; behavior is tested in 20-kit.js."""
import contextlib
import io
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import browser_acceptance as runner
from source_checks import has_internal_sources

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
MICRO_LABEL_SELECTORS = {".kit-section-label", ".kit-badge"}
FACTORIES = {"stateMark", "tabs", "disclosure", "jumpBar", "dropZone", "badge", "card", "sectionLabel", "metric", "heroTile",
             "listRow", "segmented", "switchRow", "field", "callout", "button", "actionBar",
             "captureStrip", "sheet", "confirm", "stepList", "progress", "sampleStrip"}


class KitContracts(unittest.TestCase):
    def test_success_report_retains_explicit_pending_reference_notice(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            runner._report(("kit", True, 1.0, "NOTICE: pending visual references=4\nkit=ok\n"))
        self.assertIn("NOTICE: pending visual references=4", output.getvalue())

    def test_progress_hatching_uses_semantic_roles_without_component_theme_exception(self):
        from theme_fixtures import read_css, theme_tokens
        values = theme_tokens(read_css())
        self.assertEqual(values["light"]["--progress-fill"], values["light"]["--action"])
        self.assertEqual(values["dark"]["--progress-capacity-fill"], values["dark"]["--capacity-fill"])
        pattern = values["high-contrast"]["--progress-fill"]
        self.assertTrue(pattern.startswith("repeating-linear-gradient("))
        self.assertIn("#000000", pattern)
        self.assertIn("#ffffff", pattern)
        self.assertEqual(values["high-contrast"]["--progress-capacity-fill"], pattern)
        self.assertNotIn("data-theme", (ROOT / "styles/20-components.css").read_text())

    def test_gallery_keeps_complete_localized_fixture_dictionary(self):
        source = (ROOT / "tests/acceptance/lib/kit-gallery.js").read_text()
        phrases = {json.loads(match.group(1)) for match in re.finditer(
            r'\bt\(("(?:[^"\\]|\\.)*")\)', source)}
        translations = json.loads((ROOT / "tests/fixtures/m3_kit_gallery.json").read_text())
        self.assertEqual(phrases, set(translations))
        self.assertTrue(all(isinstance(value, str) and value for value in translations.values()))

    def test_exact_slots_and_prefix_are_buildable(self):
        self.assertTrue((ROOT / "src/36-ui-kit.js").is_file())
        self.assertTrue((ROOT / "styles/20-components.css").is_file())
        source = (ROOT / "i18n/20-kit.js").read_text()
        self.assertIn('"kit.state.stale"', source)
        self.assertIn('"kit.more"', source)
        self.assertNotIn('"ui.', source)
        self.assertNotIn('"v2de', source)

    def test_fixture_directory_is_not_a_suite_but_other_directories_still_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "tests/acceptance"
            (folder / "fixtures").mkdir(parents=True)
            (folder / "20-kit.js").write_text("// fixture\n")
            self.assertEqual(runner.discover_suites(temporary)[-1][0], "kit")
            (folder / "unowned").mkdir()
            with self.assertRaises(runner.SuiteDiscoveryError):
                runner.discover_suites(temporary)

    @unittest.skipUnless(NODE, "node not installed")
    def test_import_is_side_effect_free_and_pending_catalogue_is_explicit(self):
        script = r'''
const assert=require("assert"),Module=require("module"),original=Module._load;
Module._load=function(name,...args){if(name==="playwright")throw Error("browser import during suite collection");return original.call(this,name,...args);};
delete process.env.RTK_APP_HTML;
const mock=require("./tests/acceptance/lib/mock-board");mock.createMockBoard=()=>{throw Error("mock created on import");};
const suite=require("./tests/acceptance/20-kit");assert.deepStrictEqual(suite.visualStates,[]);
assert.deepStrictEqual(suite.pendingVisualStates.map(state=>state.name),["kit.catalogue","kit.sheet","kit.confirm","kit.sheet-blocked"]);
for(const state of suite.pendingVisualStates){assert.equal(typeof state.fixture,"function");assert.equal(typeof state.prepare,"function");assert(state.landmarks.length);}
'''
        done = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "ESP_RTK_NO_DEVICE": "1"}, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_gallery_is_host_only_and_consumes_real_assets(self):
        fixture = (ROOT / "tests/acceptance/fixtures/kit-gallery.html").read_text()
        self.assertIn("ui.APP_V2", fixture)
        self.assertIn("app.js, app.css and i18n.js", fixture)
        self.assertNotIn("kit-gallery", (ROOT / "assets.py").read_text())
        # Exported tests validate the actual fixture above; the private export
        # allowlist itself is present only in the development repository.
        manifest = ROOT / "tools/public_manifest.txt"
        if manifest.exists():
            self.assertIn("tests/acceptance/fixtures/*.html", manifest.read_text())
        kit = (ROOT / "src/36-ui-kit.js").read_text()
        self.assertNotIn("__kit", kit)
        self.assertNotIn("innerHTML", kit)
        self.assertNotIn("setInterval", kit)
        for name in FACTORIES:
            self.assertIn("function " + name + "(", kit)

    def test_contract_document_lists_exactly_the_factories(self):
        kit = (ROOT / "src/36-ui-kit.js").read_text()
        exported = set(re.search(r"return \{([^}]*)\};\n\}\)\(\);", kit).group(1).split(","))
        self.assertEqual(exported, FACTORIES)
        if has_internal_sources(ROOT):
            doc = (ROOT / "docs/internal/UI_KIT_API.md").read_text()
            self.assertEqual(set(re.findall(r"^\| `([a-zA-Z]+)\(", doc, re.M)), FACTORIES)

    def test_native_field_hook_line_still_matches_its_anchor(self):
        hooks = json.loads((ROOT / "tests/acceptance/lib/visual-native-certificate-hooks.json").read_text())
        lines = (ROOT / "src/36-ui-kit.js").read_text().splitlines()
        kit_hooks = [hook for hook in hooks if hook["file"] == "src/36-ui-kit.js"]
        self.assertTrue(kit_hooks)
        for hook in kit_hooks:
            self.assertIn(hook["anchor"], lines[hook["line"] - 1], hook["id"])

    def test_pill_is_gone_from_kit_styles_and_gallery(self):
        for path in ("src/36-ui-kit.js", "styles/20-components.css", "tests/acceptance/lib/kit-gallery.js"):
            self.assertNotIn("pill", (ROOT / path).read_text(), path)

    def test_contract_document_restricts_href_tabs_to_form_free_pages(self):
        if has_internal_sources(ROOT):
            doc = (ROOT / "docs/internal/UI_KIT_API.md").read_text()
            self.assertIn("only on form-free pages", doc)
        kit = (ROOT / "src/36-ui-kit.js").read_text()
        self.assertEqual(kit.count("location.replace("), 1)
        for banned in ("pushState", "replaceState", "location.hash=", "location.href="):
            self.assertNotIn(banned, kit)

    def test_kit_disabled_controls_use_dashed_border_without_stripes(self):
        css = (ROOT / "styles/20-components.css").read_text()
        stripes = [line for line in css.splitlines() if "repeating-linear-gradient" in line]
        self.assertEqual(len(stripes), 1)
        self.assertIn(".kit-progress[data-indeterminate]", stripes[0])
        self.assertRegex(css, r"\.kit-button\.btn:disabled[^{]*\{[^}]*background-image:none[^}]*border-style:dashed")

    def test_kit_secondary_text_is_at_least_13px(self):
        css = (ROOT / "styles/20-components.css").read_text()
        small = re.findall(r"([^{}]+)\{[^}]*var\(--text-size-1[12]\)", css)
        self.assertEqual({item.strip() for item in small} - MICRO_LABEL_SELECTORS, set())


if __name__ == "__main__":
    unittest.main()
