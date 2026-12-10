# SPDX-License-Identifier: AGPL-3.0-only
"""Z1d parser proof (R-112): the shipped app.js is the untransformed reference render plus exactly the
permitted fallback edits, as a real JavaScript parser (Acorn, Debian package node-acorn) derives them.
Both sides are taken before the indent strip, the build's last step (tests/app_source.py, R-265).

The build's own scanner (push.translation_fallback_edits) is not trusted here; whatever it misreads
must turn these tests red. The ratchet enumerates every remaining tr/trText call with a second
argument in the SHIPPED bundle as a multiset per class (tests/fixtures/z1d_retained_fallbacks.json).
Without node or Acorn the tests fail; they never skip.
"""
import host_fakes  # noqa: F401 - blocks real serial access in host tests
from collections import Counter
import json
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import fallback_parser  # noqa: E402
from app_source import APP_JS_TEXT  # noqa: E402
import push  # noqa: E402
from pin_probe import without_comment_lines  # noqa: E402
from source_pins import pin_source  # noqa: E402

FOOTER = push.APP_JS_FOOTER
LS = chr(0x2028)
CLASSES = ("empty", "template", "dynamic_key", "other", "unvalidated_null")


def insert(bundle, text):
    """bundle with text appended as the last statement inside the IIFE."""
    assert bundle.endswith(FOOTER)
    return bundle[:-len(FOOTER)] + text.encode("utf-8") + FOOTER


def transform_report(root=REPO):
    texts = []
    for path in push.app_js_sources(root):
        with open(path, "rb") as handle:
            body = handle.read()[len(push.SPDX_LINE):]
        texts.append(push.strip_js_comment_lines(body, path).decode("utf-8"))
    return push.translation_fallback_report(texts, push.dictionary_keys(root))


class ShippedBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Both before the indent strip, the build's last step: tests/test_indent_strip.py proves that the
        # committed app.js is token for token this shipped render (tests/app_source.py).
        cls.reference = push.render_app_js(REPO, strip_fallbacks=False, strip_indent=False)
        cls.shipped = APP_JS_TEXT.encode("utf-8")
        cls.result = fallback_parser.check_bundle(REPO, cls.reference, cls.shipped)
        with open(os.path.join(REPO, "tests", "fixtures", "z1d_retained_fallbacks.json"), encoding="utf-8") as handle:
            cls.ratchet = json.load(handle)

    def proof(self, reference, shipped):
        return fallback_parser.check_bundle(REPO, reference, shipped)


class TestShippedBundleProof(ShippedBundle):
    def test_shipped_app_js_is_the_reference_with_exactly_the_permitted_edits(self):
        self.assertEqual(self.result["binding"], [])
        self.assertIsNone(self.result["mismatch"])
        self.assertTrue(self.result["ok"])

    def test_the_build_makes_exactly_the_edits_the_parser_derives(self):
        report = transform_report()
        edits = [edit for fragment in report["edits"] for edit in fragment]
        self.assertEqual(self.result["edits"], {"deleted": sum(1 for edit in edits if edit[2] == ""),
                                                "placeholder": sum(1 for edit in edits if edit[2] == "null")})
        self.assertGreater(self.result["edits"]["deleted"], 700)

    def test_the_proof_is_not_vacuous(self):
        unchanged = self.proof(self.reference, self.reference)
        self.assertFalse(unchanged["ok"])
        self.assertIsNotNone(unchanged["mismatch"])


class TestRetainedFallbackRatchet(ShippedBundle):
    def test_every_retained_call_is_listed_per_class_as_a_multiset(self):
        for name in CLASSES:
            with self.subTest(cls=name):
                self.assertEqual(Counter(self.result["classes"][name]), Counter(self.ratchet[name]),
                                 "update tests/fixtures/z1d_retained_fallbacks.json only with a reason")

    def test_each_class_is_counted(self):
        counts = {name: len(self.result["classes"][name]) for name in CLASSES}
        self.assertEqual(counts, {name: len(self.ratchet[name]) for name in CLASSES})
        self.assertEqual((counts["other"], counts["unvalidated_null"]), (0, 0))
        self.assertEqual(len(self.result["classes"]["placeholder"]), self.ratchet["placeholder_count"])
        # Each null placeholder is a validated three-argument edit of the proof, no blanket exemption.
        self.assertEqual(len(self.result["classes"]["placeholder"]), self.result["edits"]["placeholder"])

    def test_the_transform_refusals_agree_with_the_parser_classes(self):
        report = transform_report()
        self.assertEqual((report["undecidable"], report["binding"]), ([], []))
        refusals = Counter(reason for fragment in report["refusals"] for reason, _ in fragment)
        classes = self.result["classes"]
        self.assertEqual(refusals, Counter({"empty_fallback": len(classes["empty"]),
                                            "key_not_a_literal": len(classes["dynamic_key"]),
                                            "fallback_not_a_literal": len(classes["template"]) + len(classes["other"])}))

    def test_every_stripped_key_has_english_and_german_text(self):
        keys = sorted({self.reference_key(fragment, edit) for fragment, edits in self.edited() for edit in edits})
        script = "const d=require('./i18n.js').dictionaries;console.log(JSON.stringify(%s.filter(k=>" \
                 "!(typeof d.en[k]==='string'&&d.en[k]!==''&&d.en[k]!==k&&k in d.de))))" % json.dumps(keys)
        bad = json.loads(subprocess.run(["node", "-e", script], cwd=REPO, capture_output=True, text=True, check=True).stdout)
        self.assertGreater(len(keys), 700)
        self.assertEqual(bad, [])

    @staticmethod
    def edited():
        texts = []
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                texts.append(push.strip_js_comment_lines(handle.read()[len(push.SPDX_LINE):], path).decode("utf-8"))
        report = push.translation_fallback_report(texts, push.dictionary_keys(REPO))
        return list(zip(texts, report["edits"]))

    @staticmethod
    def reference_key(text, edit):
        start = edit[0] if edit[2] == "" else text.rindex(",", 0, edit[0])
        return text[text.rindex('"', 0, start - 1) + 1:start - 1]


class TestProofRejectsMutations(ShippedBundle):
    """What a misreading transform could ship; every case must turn the proof red (R-112)."""

    def assertRejected(self, reference, shipped):
        result = self.proof(reference, shipped)
        self.assertFalse(result["ok"])
        return result

    def test_regex_text_after_break_is_never_a_call(self):
        # Review r2 P1: tests/js_lexer.py reads this regex as code; the transform refuses the fragment.
        for jump in ("while(false)break", "z1d:while(false)break z1d", "for(;;){continue", "debugger"):
            closing = "}" if jump.startswith("for") else ""
            counterfeit = jump + '\n/tr("app.projects","P")/.source' + closing + ";\n"
            with self.subTest(jump=jump):
                self.assertEqual(push.translation_fallback_report([counterfeit], frozenset({"app.projects"}))["undecidable"], [0])
                reference, shipped = insert(self.reference, counterfeit), insert(self.shipped, counterfeit)
                self.assertTrue(self.proof(reference, shipped)["ok"])
                self.assertRejected(reference, insert(self.shipped, counterfeit.replace(',"P"', "")))

    def test_a_line_break_after_return_is_rejected(self):
        self.assertIn(b"return mode===", self.shipped)
        self.assertRejected(self.reference, self.shipped.replace(b"return mode===", b"return\nmode===", 1))

    def test_private_and_member_calls_are_never_permitted_edits(self):
        for code, stripped in (
                ('class Z1dA{#tr(k,f){return f}m(){return this.#tr("app.projects","P")}}',
                 'this.#tr("app.projects")'),
                ('class Z1dB{static #trText(k,f){return f}static m(){return Z1dB.#trText("app.projects","P",{})}}',
                 'Z1dB.#trText("app.projects",null,{})'),
                ('class Z1dC{tr(k,f){return f}}const z1dC=new Z1dC().tr("app.projects","P");', '.tr("app.projects")'),
                ('const z1dD={tr(k,f){return f}};const z1dE=z1dD?.tr("app.projects","P");', '?.tr("app.projects")')):
            with self.subTest(code=code):
                reference, shipped = insert(self.reference, code + "\n"), insert(self.shipped, code + "\n")
                self.assertTrue(self.proof(reference, shipped)["ok"])
                original = stripped.replace('("app.projects")', '("app.projects","P")').replace(",null,", ',"P",')
                self.assertIn(original, code)
                self.assertRejected(reference, insert(self.shipped, code.replace(original, stripped) + "\n"))

    def test_changed_arguments_are_rejected(self):
        two = b'tr("app.projects")'
        self.assertIn(two, self.shipped)
        three = self.shipped.index(b",null,")
        for label, shipped in (
                ("key", self.shipped.replace(two, b'tr("app.device")', 1)),
                ("2-argument call given a placeholder", self.shipped.replace(two, b'tr("app.projects",null)', 1)),
                ("value argument", self.shipped[:three + 6] + b"0||" + self.shipped[three + 6:]),
                ("placeholder dropped", self.shipped[:three] + b"," + self.shipped[three + 6:]),
                ("empty fallback removed", self.shipped.replace(b'tr("stakeout.settings_pair","")', b'tr("stakeout.settings_pair")', 1))):
            with self.subTest(label=label):
                self.assertNotEqual(shipped, self.shipped)
                self.assertRejected(self.reference, shipped)

    def test_the_third_argument_boundary_is_one_rule(self):
        # A blank, comment or line break after the comma before the third argument: no permitted edit, and the
        # build's transform leaves the call alone (tests/test_fallback_strip.py checks the same cases).
        prelude = "const tr=(k,f,v)=>f;const trText=(k,f,v)=>f;\n"
        for gap in (" ", "/* c */", "\n"):
            code = 'const z1dH=tr("ui.cached_as_of","P",' + gap + '{time:1});\n'
            with self.subTest(gap=gap):
                self.assertEqual(push.translation_fallback_report([prelude, code], frozenset({"ui.cached_as_of"}))["edits"][1], [])
                reference = insert(self.reference, code)
                self.assertTrue(self.proof(reference, insert(self.shipped, code))["ok"])
                self.assertRejected(reference, insert(self.shipped, code.replace('"P"', "null")))
        compact = 'const z1dI=tr("ui.cached_as_of","P",{time:1});\n'
        self.assertTrue(self.proof(insert(self.reference, compact), insert(self.shipped, compact.replace('"P"', "null")))["ok"])

    def test_transform_and_parser_derive_the_same_edits_for_every_argument_shape(self):
        # One boundary rule in push.py and tests/fallback_parser.js: whatever the build makes of these calls, the
        # parser proof must accept, and both leave the parenthesised and blank-separated shapes untouched.
        prelude = "const tr=(k,f,v)=>f;const trText=(k,f,v)=>f;\n"
        keys = frozenset({"ui.cached_as_of", "app.projects"})
        shapes = {  # third argument (or call) -> does the build strip it?
            '{time:1}': True, '[1]': True, 'f(1)': True, 'v': True, '`t`': True, '/a/': True, '-1': True,
            '!v': True, 'new Map()': True, 'async(t)=>t': True, 't=>t': True, 'v?.w': True,
            '({time:1})': False, '(t)=>t': False, '(v)': False, ' {time:1}': False, '/* c */{time:1}': False,
            '\n{time:1}': False}
        for third, stripped in shapes.items():
            code = 'const z1dJ=tr("ui.cached_as_of","P",' + third + ');\n'
            with self.subTest(third=third):
                edits = push.translation_fallback_report([prelude, code], keys)["edits"][1]
                self.assertEqual(bool(edits), stripped)
                shipped = push.apply_text_edits(code, edits)
                self.assertTrue(self.proof(insert(self.reference, code), insert(self.shipped, shipped))["ok"])
        for code in ('const z1dK=tr(("app.projects"),"P");\n', 'const z1dL=tr("app.projects",("P"));\n'):
            with self.subTest(code=code):
                self.assertEqual(push.translation_fallback_report([prelude, code], keys)["edits"][1], [])
                self.assertTrue(self.proof(insert(self.reference, code), insert(self.shipped, code))["ok"])

    def test_crlf_line_ends_are_rejected(self):
        self.assertRejected(self.reference, self.shipped.replace(b"\n", b"\r\n"))
        self.assertRejected(self.reference, self.shipped.replace(b"\n", b"\r\n", 1))

    def test_a_fallback_that_decodes_to_empty_is_never_removed(self):
        code = 'const z1dF=tr("app.projects","\\' + LS + '");\n'
        reference = insert(self.reference, code)
        self.assertTrue(self.proof(reference, insert(self.shipped, code))["ok"])
        self.assertRejected(reference, insert(self.shipped, 'const z1dF=tr("app.projects");\n'))
        prelude = "const tr=(k,f,v)=>f;const trText=(k,f,v)=>f;\n"
        self.assertEqual(push.translation_fallback_report([prelude, code], frozenset({"app.projects"}))["refusals"][1][0][0],
                         "line_terminator")

    def test_a_shadowing_binding_fails_the_proof(self):
        result = self.proof(insert(self.reference, "function z1dG(tr){return tr}\n"),
                            insert(self.shipped, "function z1dG(tr){return tr}\n"))
        self.assertFalse(result["ok"])
        self.assertTrue(result["binding"])


class TestPinnedConstructProof(unittest.TestCase):
    """The oracle's per-function comparison (tests/pin_probe.py) uses the same parser rule."""

    KEY = "src/25-fix-gate.js|function startLineVerdict("

    def test_a_pinned_function_matches_its_shipped_text_and_a_line_break_does_not(self):
        source = without_comment_lines(pin_source(self.KEY, REPO).rstrip("\n"))
        with open(os.path.join(REPO, "app.js"), encoding="utf-8") as handle:
            shipped = next(line for line in handle.read().split("\n") if line.startswith("function startLineVerdict("))
        result = fallback_parser.check_constructs(REPO, [("ok", source, shipped),
                                                         ("asi", source, shipped.replace("return mode===", "return\nmode===", 1)),
                                                         ("unchanged", source, source)])
        self.assertTrue(result["ok"]["ok"])
        self.assertEqual(result["ok"]["edits"], 2)
        self.assertFalse(result["asi"]["ok"])
        self.assertFalse(result["unchanged"]["ok"])


if __name__ == "__main__":
    unittest.main()
