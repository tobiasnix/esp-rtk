# SPDX-License-Identifier: AGPL-3.0-only
"""Z1d: the build transform that drops the English fallback of tr()/trText() calls (push.py).

The transform is conservative and refuses what it cannot decide; it is not the safety boundary.
tests/test_fallback_parser.py proves the shipped bundle against a real parser.
"""
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import os
import shutil
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from host_fakes import temporary_directory  # noqa: E402
import push  # noqa: E402

KEYS = frozenset({"app.projects", "ui.cached_as_of", "ui.just_now"})
PRELUDE = "const tr=(key,fallback,values)=>fallback;const trText=(key,fallback,values)=>fallback;\n"
LS, PS = chr(0x2028), chr(0x2029)


def report(*fragments, keys=KEYS):
    return push.translation_fallback_report([PRELUDE] + [text + "\n" for text in fragments], keys)


def strip(text, keys=KEYS):
    """The fragment after the transform (the prelude fragment is dropped again)."""
    result = report(text, keys=keys)
    if result["undecidable"] or result["binding"]:
        return text
    return push.apply_text_edits(text + "\n", result["edits"][1])[:-1]


class TestStrippedShapes(unittest.TestCase):
    def test_two_arguments_lose_the_fallback(self):
        self.assertEqual(strip('x=tr("app.projects","Projects");'), 'x=tr("app.projects");')

    def test_three_arguments_get_a_null_placeholder(self):
        self.assertEqual(strip('x=tr("ui.cached_as_of","As of {time}",{time});'), 'x=tr("ui.cached_as_of",null,{time});')
        self.assertEqual(strip('x=trText("ui.cached_as_of","As of {time}",{time:t()});'),
                         'x=trText("ui.cached_as_of",null,{time:t()});')

    def test_calls_in_template_code_and_in_values_are_stripped(self):
        self.assertEqual(strip('x=`a${tr("app.projects","P")}b`;'), 'x=`a${tr("app.projects")}b`;')
        self.assertEqual(strip('x=tr("ui.cached_as_of","As of {time}",{time:tr("app.projects","P")});'),
                         'x=tr("ui.cached_as_of",null,{time:tr("app.projects")});')

    def test_single_quoted_fallbacks_are_stripped(self):
        self.assertEqual(strip("x=tr(\"app.projects\",'P');"), 'x=tr("app.projects");')


class TestRefusedCalls(unittest.TestCase):
    CASES = (
        ('o.tr("app.projects","P");', "not_a_plain_call"),
        ('o?.tr("app.projects","P");', "not_a_plain_call"),
        ("x=tr('app.projects','P');", "key_unknown_or_not_plain"),
        ('x=tr("app.proj\\x65cts","P");', "key_unknown_or_not_plain"),
        ('x=tr("ui.no_such_key","P");', "key_unknown_or_not_plain"),
        ('x=tr("app.projects","");', "empty_fallback"),
        ("x=tr(\"app.projects\",'');", "empty_fallback"),
        ('x=tr("app.projects",`P`);', "fallback_not_a_literal"),
        ('x=tr("app.projects","P"+"x");', "fallback_not_a_literal"),
        ('x=tr("app.projects",p);', "fallback_not_a_literal"),
        ('x=tr(k,"P");', "key_not_a_literal"),
        ('x=tr("app.projects"+k,"P");', "key_not_a_literal"),
        ('x=tr("app.projects","P",...v);', "argument_shape"),
        ('x=tr("app.projects","P",a,b);', "argument_shape"),
        ('x=tr("app.projects", "P");', "not_compact"),
        ('x=tr ("app.projects","P");', "not_compact"),
        ('x=tr( "app.projects","P");', "not_compact"),
        ('x=tr("app.projects" ,"P");', "not_compact"),
        ('x=tr("app.projects","P" );', "not_compact"),
        ('x=tr("app.projects","P",);', "not_compact"),
        ('x=tr("app.projects","P" ,v);', "not_compact"),
        # The boundary to a third argument: it must start right after its comma (the parser proof's rule).
        ('x=tr("ui.cached_as_of","P", {time});', "not_compact"),
        ('x=tr("ui.cached_as_of","P",/* c */{time});', "not_compact"),
        ('x=tr("ui.cached_as_of","P",\n{time});', "not_compact"),
        # A third argument that begins with "(" (parenthesised expression or arrow parameters) is never touched.
        ('x=tr("ui.cached_as_of","P",({time}));', "not_compact"),
        ('x=tr("ui.cached_as_of","P",(t)=>t);', "not_compact"),
        ('x=tr(("app.projects"),"P");', "key_not_a_literal"),
        ('x=tr("app.projects",("P"));', "fallback_not_a_literal"),
        ('x=tr("app.projects",/* @license keep */"P");', "not_compact"),
        ('x=tr("app.projects",\n"P");', "not_compact"),
        ('x=tr("app.projects","\\' + LS + '");', "line_terminator"),
        ('x=tr("app.projects","a' + PS + 'b");', "line_terminator"),
    )

    def test_every_refused_call_stays_byte_for_byte_with_its_reason(self):
        for text, reason in self.CASES:
            with self.subTest(text=text):
                result = report(text)
                self.assertEqual(result["undecidable"], [])
                self.assertEqual(result["binding"], [])
                self.assertEqual(result["edits"][1], [])
                self.assertEqual([item[0] for item in result["refusals"][1]], [reason])

    def test_private_and_member_calls_are_never_stripped(self):
        for text in ('class A{#tr(k,f){return f}m(){return this.#tr("app.projects","P")}}',
                     'class B{static #trText(k,f){return f}static m(){return B.#trText("app.projects","P",{})}}',
                     'class C{tr(k,f){return f}}x=new C().tr("app.projects","P");',
                     'x=super_.tr("app.projects","P");x=o["tr"]("app.projects","P");'):
            with self.subTest(text=text):
                result = report(text)
                self.assertEqual((result["undecidable"], result["binding"], result["edits"][1]), ([], [], []))

    def test_text_in_strings_templates_regex_and_comments_is_not_code(self):
        for text in ('s="tr(\\"app.projects\\",\\"P\\")";', "s='tr(\"app.projects\",\"P\")';",
                     's=`tr("app.projects","P")`;', 'r=/tr\\("app.projects","P"\\)/;',
                     '/* tr("app.projects","P") */x=1;', 'x=1;// tr("app.projects","P")'):
            with self.subTest(text=text):
                result = report(text)
                self.assertEqual((result["undecidable"], result["binding"], result["edits"][1], result["refusals"][1]),
                                 ([], [], [], []))


class TestWholeBundleRefusals(unittest.TestCase):
    def test_other_uses_of_the_name_leave_every_call_alone(self):
        for text in ('function f(tr){return tr("app.projects","P")}', "const t=tr;", "x=typeof tr;",
                     "x={tr:1};", "x={tr};", 'x=new tr("app.projects","P");', "x=tr`P`;", "x=tr?.(1);",
                     'function g(){const tr=1;return tr}', "let {tr:a}=o;"):
            with self.subTest(text=text):
                result = report(text, 'y=tr("app.projects","P");')
                self.assertNotEqual(result["binding"], [])
                self.assertEqual(result["edits"], [])

    def test_a_second_or_missing_declaration_is_a_binding_problem(self):
        self.assertNotEqual(push.translation_fallback_report(["const tr=1;\n", "const tr=2;\n"], KEYS)["binding"], [])
        self.assertNotEqual(push.translation_fallback_report(['x=tr("app.projects","P");\n'], KEYS)["binding"], [])

    def test_a_regex_after_break_continue_debugger_or_a_label_is_undecidable(self):
        # Review r2 P1: the test lexer reads the regex text as code; this scanner refuses the fragment.
        for text in ('while(false)break\n/tr("app.projects","P")/.source;',
                     'a:while(false)break a\n/tr("app.projects","P")/.source;',
                     'for(;;){continue\n/tr("app.projects","P")/.source}',
                     'b:for(;;){continue b\n/tr("app.projects","P")/.source}',
                     'debugger\n/tr("app.projects","P")/.source;'):
            with self.subTest(text=text):
                result = report(text, 'y=tr("app.projects","P");')
                self.assertEqual(result["undecidable"], [1])
                self.assertEqual(result["edits"], [])

    def test_existing_undecidable_contexts_stay_undecidable(self):
        for text in ("function f(){}\n/x/.test(s);", "x=y\nof\n/1/;", "a\\u0062c=1;"):
            with self.subTest(text=text):
                self.assertEqual(report(text)["undecidable"], [1])


class TestRender(unittest.TestCase):
    def make_root(self, fragments, dictionary=True):
        root = temporary_directory(self)
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "src"))
        for name, text in fragments.items():
            with open(os.path.join(root, "src", name), "wb") as handle:
                handle.write(push.SPDX_LINE + text.encode("utf-8"))
        if dictionary:
            os.makedirs(os.path.join(root, "i18n"))
            with open(os.path.join(root, "i18n", "00-core.js"), "wb") as handle:
                handle.write(push.SPDX_LINE + b'const dictionaries={en:{"app.projects":"Projects"},de:{"app.projects":"Projekte"}};\n')
        return root

    def test_render_strips_only_when_asked_and_keeps_comment_stripping(self):
        root = self.make_root({"10-core.js": PRELUDE, "20-a.js": '// note\nx=tr("app.projects","Projects");\n'})
        reference = push.render_app_js(root, strip_fallbacks=False)
        self.assertIn(b'x=tr("app.projects","Projects");', reference)
        self.assertNotIn(b"// note", reference)
        self.assertEqual(push.render_app_js(root, strip_fallbacks=True),
                         reference.replace(b'tr("app.projects","Projects")', b'tr("app.projects")'))

    def test_without_dictionaries_nothing_is_stripped(self):
        root = self.make_root({"10-core.js": PRELUDE, "20-a.js": 'x=tr("app.projects","Projects");\n'}, dictionary=False)
        self.assertEqual(push.dictionary_keys(root), frozenset())
        self.assertEqual(push.render_app_js(root, strip_fallbacks=True), push.render_app_js(root, strip_fallbacks=False))

    def test_one_undecidable_fragment_leaves_the_whole_bundle_untransformed(self):
        root = self.make_root({"10-core.js": PRELUDE, "20-a.js": 'x=tr("app.projects","Projects");\n',
                               "30-b.js": "while(false)break\n/x/.source;\n"})
        self.assertEqual(push.render_app_js(root, strip_fallbacks=True), push.render_app_js(root, strip_fallbacks=False))


class TestRepositoryFragments(unittest.TestCase):
    """R4a/R4b: every src/ fragment is decidable for the transform's scanner and the binding is proven."""

    @classmethod
    def setUpClass(cls):
        texts = []
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                body = handle.read()[len(push.SPDX_LINE):]
            texts.append(push.strip_js_comment_lines(body, path).decode("utf-8"))
        cls.report = push.translation_fallback_report(texts, push.dictionary_keys(REPO))

    def test_no_fragment_is_undecidable(self):
        self.assertEqual(self.report["undecidable"], [])

    def test_the_translator_binding_is_proven(self):
        self.assertEqual(self.report["binding"], [])

    def test_only_reviewed_refusal_reasons_occur(self):
        reasons = {reason for refusals in self.report["refusals"] for reason, _ in refusals}
        self.assertLessEqual(reasons, {"empty_fallback", "key_not_a_literal", "fallback_not_a_literal"})


if __name__ == "__main__":
    unittest.main()
