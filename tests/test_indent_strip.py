# SPDX-License-Identifier: AGPL-3.0-only
"""Parser proof of the app.js indent strip (R-265 point 2): the shipped app.js and the render without
the strip are the same program, as a real JavaScript parser (Acorn, Debian package node-acorn) sees it.

tests/indent_strip_parser.js compares the token streams (type, cooked value, regex pattern and flags,
exact token text), every comment and the line count. It shares no code with push.py; whatever the
build's scanner misreads must turn these tests red. Without node or Acorn the tests fail; they never skip.
"""
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import push  # noqa: E402

SCRIPT = os.path.join(HERE, "indent_strip_parser.js")
NODE = shutil.which("node")
LEADING = re.compile(rb"^[ \t]+", re.MULTILINE)


def acorn_proof(pairs):
    """pairs: [(id, reference bytes, stripped bytes)] -> {id: result of indent_strip_parser.js}."""
    if NODE is None:
        raise AssertionError("node is required for the indent-strip parser proof")
    with tempfile.TemporaryDirectory(prefix="indent-proof-") as folder:
        items = []
        for number, (key, reference, stripped) in enumerate(pairs):
            item = {"id": key}
            for name, data in (("reference", reference), ("stripped", stripped)):
                item[name] = os.path.join(folder, "%d-%s.js" % (number, name))
                with open(item[name], "wb") as handle:
                    handle.write(data)
            items.append(item)
        run = subprocess.run([NODE, SCRIPT], input=json.dumps({"pairs": items}), capture_output=True, text=True,
                             timeout=300, cwd=REPO)
    if run.returncode:
        raise AssertionError("indent-strip parser proof failed to run (is node-acorn installed?): " + run.stderr[-3000:])
    return {result["id"]: result for result in json.loads(run.stdout)}


def naive_strip(data):
    """The deliberately wrong strip of the mutants: every line, also inside literals and comments."""
    return LEADING.sub(b"", data)


class TestShippedBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = push.render_app_js(REPO, strip_indent=False)
        with open(os.path.join(REPO, "app.js"), "rb") as handle:
            cls.shipped = handle.read()
        cls.result = acorn_proof([("bundle", cls.reference, cls.shipped)])["bundle"]

    def test_the_shipped_bundle_is_the_same_program_as_the_unstripped_render(self):
        self.assertIsNone(self.result["parse_error"])
        self.assertIsNone(self.result["token_mismatch"])
        self.assertIsNone(self.result["comment_mismatch"])
        self.assertTrue(self.result["ok"])

    def test_the_line_count_is_unchanged(self):
        self.assertEqual(self.result["lines"][0], self.result["lines"][1])
        self.assertEqual(self.reference.count(b"\n"), self.shipped.count(b"\n"))

    def test_the_proof_covers_the_bundle_and_its_surviving_comments(self):
        self.assertGreater(self.result["tokens"], 100000)
        self.assertGreaterEqual(self.result["comments"], 1)  # at least the SPDX line
        self.assertTrue(self.shipped.startswith(push.SPDX_LINE))

    def test_the_only_change_is_leading_whitespace(self):
        self.assertEqual(self.shipped, LEADING.sub(b"", self.reference))

    def test_the_strip_is_not_vacuous(self):
        self.assertGreater(len(self.reference) - len(self.shipped), 5000)

    def test_no_shipped_line_keeps_leading_whitespace(self):
        # Ratchet: a fragment the build's scanner cannot decide keeps its indentation and shows up here.
        self.assertEqual(LEADING.findall(self.shipped), [])


class TestProofMutants(unittest.TestCase):
    """The proof must reject every wrong strip; the fixtures hold the constructs a wrong strip breaks."""

    MUTANTS = {
        "template literal": (b"const t=`a\n    b`;\n", naive_strip, "token_mismatch"),
        "template tail after an expression": (b"const t=`${x}\n  tail`;\n", naive_strip, "token_mismatch"),
        "string continuation": (b'const s="a\\\n    b";\n', naive_strip, "token_mismatch"),
        "licence block comment": (b"/*! @license x\n   kept */\nconst a=1;\n", naive_strip, "comment_mismatch"),
        "plain block comment": (b"f();/* note\n   more */\n", naive_strip, "comment_mismatch"),
        "joined lines": (b"const a=1\n  +2;\n", lambda data: re.sub(rb"\n[ \t]+", b"", data), "lines"),
        "removed inner space": (b'const s="a b";\n', lambda data: data.replace(b"a b", b"ab"), "token_mismatch"),
    }

    @classmethod
    def setUpClass(cls):
        pairs = [(label, body, mutate(body)) for label, (body, mutate, _) in cls.MUTANTS.items()]
        pairs.append(("correct strip", b"function f(){\n  return `a`+/x/g.source;\n\t}\n",
                      b"function f(){\nreturn `a`+/x/g.source;\n}\n"))
        cls.results = acorn_proof(pairs)

    def test_every_mutant_is_rejected_for_the_right_reason(self):
        for label, (body, mutate, reason) in self.MUTANTS.items():
            with self.subTest(label):
                result = self.results[label]
                self.assertNotEqual(mutate(body), body)
                self.assertIsNone(result["parse_error"])
                self.assertFalse(result["ok"])
                if reason == "lines":
                    self.assertIsNone(result["token_mismatch"])
                    self.assertNotEqual(result["lines"][0], result["lines"][1])
                else:
                    self.assertIsNotNone(result[reason])

    def test_a_correct_strip_is_accepted(self):
        self.assertTrue(self.results["correct strip"]["ok"])

    def test_the_build_refuses_every_mutant_fixture_it_would_break(self):
        for label, (body, mutate, reason) in self.MUTANTS.items():
            if reason == "lines" or label == "removed inner space":
                continue
            with self.subTest(label):
                with self.assertRaises(push.BuildError):
                    push.strip_js_indentation(body, "fixture")


class TestConservativeFallback(unittest.TestCase):
    """R-274 P3-4: a fragment whose line starts the scanner cannot decide builds and is not stripped.

    The build rejects a spanning construct only where it can see it; when js_translation_tokens gives
    up on a fragment, that fragment keeps every byte (its indentation too) and the others are stripped.
    """

    DECIDABLE = b"function f(){\n  return 1;\n}\n"
    UNDECIDABLE = {
        # "/" after the identifier "of" is undecidable for the scanner, so it never sees the template;
        # even backtick parity per line, so the comment strip's parity check does not see it either.
        "division after a keyword, then a template that spans lines":
            b'const of=4;\nconst a=of/2;\nconst t="`"+`one\n  two`+"`";\n',
        "malformed regular expression that spans lines": b"const r=/ab\n  cd/;\n  f(r);\n",
    }

    def render(self, body, strip_indent=True):
        with tempfile.TemporaryDirectory(prefix="indent-fallback-") as root:
            os.makedirs(os.path.join(root, "src"))
            for name, data in (("10-a.js", self.DECIDABLE), ("20-b.js", body)):
                with open(os.path.join(root, "src", name), "wb") as handle:
                    handle.write(push.SPDX_LINE + data)
            return push.render_app_js(root, strip_indent=strip_indent)

    def test_the_scanner_cannot_decide_the_fixtures(self):
        for label, body in self.UNDECIDABLE.items():
            with self.subTest(label):
                self.assertIsNone(push.js_translation_tokens(body.decode()))
                self.assertIs(push.js_spanning_construct(body.decode()), False)

    def test_the_undecidable_fragment_builds_byte_identical(self):
        for label, body in self.UNDECIDABLE.items():
            with self.subTest(label):
                self.assertEqual(self.render(body),
                                 push.APP_JS_HEADER + b"function f(){\nreturn 1;\n}\n" + body + push.APP_JS_FOOTER)

    def test_the_token_proof_accepts_the_fallback_render(self):
        # Only the parseable fixture: the malformed regex is no program, and its render is the same bytes.
        label = "division after a keyword, then a template that spans lines"
        body = self.UNDECIDABLE[label]
        result = acorn_proof([(label, self.render(body, strip_indent=False), self.render(body))])[label]
        self.assertIsNone(result["parse_error"])
        self.assertTrue(result["ok"], result)


if __name__ == "__main__":
    unittest.main()
