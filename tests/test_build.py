# SPDX-License-Identifier: AGPL-3.0-only
"""Requires no board: the app.js build (src/*.js -> app.js) and its consistency check in push.py."""
from host_fakes import temporary_directory
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import gzip
import hashlib
import json
import subprocess
import os
import re
import shutil
import sys
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import js_lexer
import push
from support import web

SPDX = push.SPDX_LINE


# Semantic snapshot of the pre-#48 API. Time formatting is locale/timezone dependent,
# so its functions are checked by type; translations, labels and themes are checked by value.
I18N_API_PROBE = r"""
const fs=require("fs"),m=require(process.argv[1]),keys=JSON.parse(fs.readFileSync(0,"utf8"));
const result={exports:Object.keys(m).sort().map(key=>[key,typeof m[key]]),themes:m.themes};
for(const lang of ["en","de"]){
  m.setLanguage(lang);
  result[lang]=keys.map(key=>[key,m.t(key,{n:12,reason:"<&>\"",frame:"Frame",epoch:2020})]);
}
result.escape=m.escapeHtml("<&>\"'");result.unknown=[m.t("missing.key")];
result.theme=[];for(const name of ["light","dark","high-contrast","auto","invalid"])
  result.theme.push([name,m.setTheme(name),m.getTheme()]);
console.log(JSON.stringify(result));
"""

# Compiles (never runs) each source with V8 and prints whether it parsed: the code-context oracle.
COMPILES_PROBE = r"""
const vm=require("vm"),sources=JSON.parse(require("fs").readFileSync(0,"utf8"));
console.log(JSON.stringify(sources.map(source=>{try{new vm.Script(source);return true}catch(e){
  if(!(e instanceof SyntaxError))throw e;return false}})));
"""


def lines_outside_code(source, line_numbers):
    """Line numbers (bytes.splitlines indices) that V8 does not see as starting in code context.

    Independent of push.py and tests/js_lexer.py: the first "//" of each line is replaced by
    ")@(". In code context that is a syntax error; inside a block comment, a template or a
    string the program still compiles, so the line was payload rather than a line comment."""
    lines = source.splitlines(keepends=True)
    variants = [source]
    for number in line_numbers:
        variant = list(lines)
        variant[number] = variant[number].replace(b"//", b")@(", 1)
        variants.append(b"".join(variant))
    done = subprocess.run(["node", "-e", COMPILES_PROBE], capture_output=True, check=True,
                          input=json.dumps([variant.decode("utf-8") for variant in variants]).encode())
    compiled = json.loads(done.stdout)
    if not compiled[0]:
        raise AssertionError("the unmodified source does not compile")
    return [number for number, still in zip(line_numbers, compiled[1:]) if still]


# #66 changes this one legacy key to describe the bounded validation accurately.
# Assert the new values, then restore only these leaves for the unchanged frozen hashes.
with open(os.path.join(REPO, "tests", "fixtures", "m3_export_ready_labels.json"), encoding="utf-8") as source:
    EXPORT_READY_LABELS = json.load(source)
EXPORT_READY_OLD = EXPORT_READY_LABELS["old"]
EXPORT_READY_NEW = EXPORT_READY_LABELS["current"]
POINT_COPY_CORE = {
    "stakeout.error.project_points_changed",
    "stakeout.error.project_points_frame_invalid",
}
NO_SETS_OLD = {
    "en": "No target set yet. Import a GeoJSON file.",
    "de": "Noch \u006bein Ziel-Set. Importiere eine GeoJSON-\u0044atei.",
}
NO_SETS_NEW = {"en": "No target set yet.", "de": "Noch \u006beine Absteckziele."}


def normalized_css_rules(source):
    """Split only real closing braces; retain strings, escapes and comment contents."""
    rules, text, index, quote, comment, pending_space = [], [], 0, None, False, False
    while index < len(source):
        char = source[index]
        if comment:
            text.append(char)
            if source.startswith("*/", index):
                text.append("/")
                index += 2
                comment = False
                continue
        elif quote:
            text.append(char)
            if char == "\\" and index + 1 < len(source):
                text.append(source[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
        elif char.isspace():
            pending_space = bool(text)
            index += 1
            continue
        else:
            if pending_space:
                text.append(" ")
                pending_space = False
            if source.startswith("/*", index):
                text.append("/*")
                index += 2
                comment = True
                continue
            text.append(char)
            if char in "\"'":
                quote = char
            elif char == "\\" and index + 1 < len(source):
                text.append(source[index + 1])
                index += 2
                continue
            elif char == "}":
                rules.append("".join(text).strip())
                text = []
                pending_space = False
        index += 1
    if text:
        rules.append("".join(text).strip())
    return rules


class RootCase(unittest.TestCase):
    def make_root(self, files, app_js=None, plain=None):
        """Temp tree with src/<name> (bytes; sub folders are created) and optional app.js / plain files."""
        root = temporary_directory(self)
        self.addCleanup(shutil.rmtree, root, True)
        if files is not None:
            os.makedirs(os.path.join(root, "src"))
            for name, data in files.items():
                path = os.path.join(root, "src", name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as handle:
                    handle.write(data)
        if app_js is not None:
            self.write(root, "app.js", app_js)
        for name, data in (plain or {}).items():
            self.write(root, name, data)
        return root

    @staticmethod
    def write(root, name, data):
        with open(os.path.join(root, name), "wb") as handle:
            handle.write(data)

    @staticmethod
    def read(root, name):
        with open(os.path.join(root, name), "rb") as handle:
            return handle.read()

    @staticmethod
    def stat(root, name):
        info = os.stat(os.path.join(root, name))
        return info.st_mtime_ns, info.st_size


class TestRenderAppJs(RootCase):
    def test_concatenates_in_file_name_order_inside_one_iife(self):
        root = self.make_root({"20-b.js": SPDX + b"const b=2;\n", "10-a.js": SPDX + b"const a=1;\n"})
        self.assertEqual(push.APP_JS_HEADER,
                         b'// SPDX-License-Identifier: AGPL-3.0-only\n(()=>{"use strict";\n')
        self.assertEqual(push.APP_JS_FOOTER, b"})();\n")
        self.assertEqual(push.render_app_js(root),
                         push.APP_JS_HEADER + b"const a=1;\nconst b=2;\n" + push.APP_JS_FOOTER)

    def test_strips_exactly_the_first_spdx_line(self):
        root = self.make_root({"10-a.js": SPDX + SPDX + b"x;\n"})
        self.assertEqual(push.render_app_js(root).count(SPDX), 2)  # header + the second one

    def test_a_source_without_spdx_is_rejected(self):
        with self.assertRaisesRegex(push.BuildError, "10-a.js"):
            push.render_app_js(self.make_root({"10-a.js": b"const a=1;\n"}))

    def test_a_missing_src_directory_is_rejected(self):
        with self.assertRaises(push.BuildError):
            push.render_app_js(self.make_root(None))

    def test_unexpected_entries_are_rejected(self):
        for bad in ("a.js", "10_a.js", "10-A.js", "100-a.js", "10-a.mjs", "views/10-a.js"):
            with self.subTest(bad=bad):
                with self.assertRaises(push.BuildError):
                    push.render_app_js(self.make_root({"05-ok.js": SPDX, bad: SPDX}))

    def test_dotfiles_are_ignored(self):
        root = self.make_root({"10-a.js": SPDX + b"a;\n", ".10-a.js.swp": b"junk"})
        self.assertEqual(push.render_app_js(root), push.APP_JS_HEADER + b"a;\n" + push.APP_JS_FOOTER)

    def test_duplicate_slot_numbers_are_rejected(self):
        with self.assertRaisesRegex(push.BuildError, "10"):
            push.render_app_js(self.make_root({"10-a.js": SPDX, "10-b.js": SPDX}))

    def test_an_empty_source_directory_is_rejected(self):
        with self.assertRaises(push.BuildError):
            push.render_app_js(self.make_root({}))

    def test_a_directory_with_only_dotfiles_is_rejected(self):
        with self.assertRaises(push.BuildError):
            push.render_app_js(self.make_root({".keep": b""}))

    def test_a_fragment_must_end_with_a_newline(self):
        with self.assertRaisesRegex(push.BuildError, "10-a.js"):
            push.render_app_js(self.make_root({"10-a.js": SPDX + b"const a=1;"}))

    def test_an_spdx_only_fragment_contributes_nothing(self):
        root = self.make_root({"10-a.js": SPDX + b"a;\n", "95-empty.js": SPDX})
        self.assertEqual(push.render_app_js(root), push.APP_JS_HEADER + b"a;\n" + push.APP_JS_FOOTER)

    def test_duplicate_top_level_declarations_are_rejected(self):
        for first, second in ((b"function foo(){}\n", b"async function foo(){}\n"),
                              (b"const foo=1;\n", b"let foo=2;\n"),
                              (b"class foo {}\n", b"function foo(){}\n")):
            with self.subTest(second=second):
                root = self.make_root({"10-a.js": SPDX + first, "20-b.js": SPDX + second})
                with self.assertRaisesRegex(push.BuildError, "foo"):
                    push.render_app_js(root)

    def test_reassignments_and_nested_declarations_are_not_duplicates(self):
        root = self.make_root({"10-a.js": SPDX + b"function foo(){}\nconst base=foo;\n",
                               "20-b.js": SPDX + b"foo=function(){};\n  function foo(){}\n"
                                                 b"const bar=()=>{function foo(){}};\n"})
        push.render_app_js(root)  # no BuildError

    def test_top_level_names(self):
        self.assertEqual(push.top_level_names(
            b"function a(){}\nasync function b(){}\nclass C {}\nconst d=1,e=2;\nlet f;\n  const g=1;\n"),
            ["a", "b", "C", "d", "f"])

    def test_limited_contract_is_pinned(self):
        # E5: a declaration after another statement on the same line is not seen (app.js: ensureQr).
        self.assertEqual(push.top_level_names(b"let qrPromise=null;function ensureQr(){}\n"), ["qrPromise"])
        # `function` must be followed by whitespace or `*`: an identifier that merely starts with it is no declaration.
        self.assertEqual(push.top_level_names(b"functionality=1;\nfunctions.push(1);\n"), [])
        self.assertEqual(push.top_level_names(b"function*gen(){}\nfunction * spaced(){}\nasync function  b(){}\n"),
                         ["gen", "spaced", "b"])


class TestIndentStrip(RootCase):
    """R-265 point 2: the last render step removes the leading spaces and tabs of every app.js line."""

    def test_every_line_loses_its_leading_spaces_and_tabs(self):
        root = self.make_root({"10-a.js": SPDX + b"function f(){\n  if(x){\n\t  return 1;\n  }\n}\n"})
        self.assertEqual(push.render_app_js(root),
                         push.APP_JS_HEADER + b"function f(){\nif(x){\nreturn 1;\n}\n}\n" + push.APP_JS_FOOTER)

    def test_without_the_strip_the_render_keeps_the_indentation(self):
        body = b"function f(){\n  return 1;\n}\n"
        root = self.make_root({"10-a.js": SPDX + body})
        self.assertEqual(push.render_app_js(root, strip_indent=False), push.APP_JS_HEADER + body + push.APP_JS_FOOTER)

    def test_inner_whitespace_and_line_breaks_stay(self):
        body = b'const s="a  b",t=`x ${ y } z`;\n  call( 1 ,\n    2 );\n\n'
        self.assertEqual(push.strip_js_indentation(body, "fixture"),
                         b'const s="a  b",t=`x ${ y } z`;\ncall( 1 ,\n2 );\n\n')

    def test_a_kept_licence_line_is_stripped_before_the_comment_only(self):
        self.assertEqual(push.strip_js_indentation(b"  // @license MIT\n  a();\n", "fixture"),
                         b"// @license MIT\na();\n")

    def test_the_duplicate_check_still_sees_the_indented_source(self):
        root = self.make_root({"10-a.js": SPDX + b"function f(){\n  const a=1;\n}\n", "20-b.js": SPDX + b"const a=2;\n"})
        self.assertEqual(push.render_app_js(root),
                         push.APP_JS_HEADER + b"function f(){\nconst a=1;\n}\nconst a=2;\n" + push.APP_JS_FOOTER)

    def test_a_construct_that_spans_lines_fails_the_build_with_file_and_line(self):
        cases = {
            # Even backtick parity per line: the comment strip's parity check does not see this template.
            "template": (b'const a=1;\nconst t="`"+`x\n  y`+"`";\n', r"src/10-a\.js:3: a template literal spans lines"),
            "template tail": (b'const t=`${"`"}\n  tail`+"`";\n', r"src/10-a\.js:2: a template literal spans lines"),
            "block comment": (b"a();\n/* @license x\n   kept */\n", r"src/10-a\.js:3: a block comment spans lines"),
        }
        for label, (body, message) in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(push.BuildError, message):
                    push.render_app_js(self.make_root({"10-a.js": SPDX + body}))
                self.assertIn(body, push.render_app_js(self.make_root({"10-a.js": SPDX + body}), strip_indent=False))

    def test_the_strip_itself_refuses_every_construct_that_spans_lines(self):
        cases = {
            "template": (b"x();\nconst t=`a\n  b`;\n", "fixture:2: a template literal spans lines"),
            "string": (b'const s="a\\\n  b";\n', "fixture:1: a string spans lines"),
            "block comment": (b"/* a\n  b */\n", "fixture:1: a block comment spans lines"),
            "carriage return": (b"/* a\r  b */\n", "fixture:1: a block comment spans lines"),
        }
        for label, (body, message) in cases.items():
            with self.subTest(label):
                with self.assertRaises(push.BuildError) as raised:
                    push.strip_js_indentation(body, "fixture")
                self.assertIn(message, str(raised.exception))

    def test_single_line_comments_and_literals_are_fine(self):
        body = b"  /* one line */ a(/x\\/y/g, `t`, '/*');\n  // /* not a block\n  b();\n"
        self.assertEqual(push.strip_js_indentation(body, "fixture"),
                         b"/* one line */ a(/x\\/y/g, `t`, '/*');\n// /* not a block\nb();\n")

    def test_an_undecidable_fragment_keeps_its_indentation(self):
        body = b"const of=4;\nconst a=of\n  /2;\n"  # "/" after "of" is undecidable for the scanner
        self.assertIsNone(push.js_translation_tokens(body.decode()))
        self.assertEqual(push.strip_js_indentation(body, "fixture"), body)

    def test_building_twice_gives_the_same_bytes(self):
        root = self.make_root({"10-a.js": SPDX + b"function f(){\n  return 1;\n}\n"})
        self.assertTrue(push.build_app_js(root))
        first = self.read(root, "app.js")
        self.assertFalse(push.build_app_js(root))
        self.assertEqual(self.read(root, "app.js"), first)
        self.assertEqual(push.render_app_js(root), first)


class TestBuildAppJs(RootCase):
    FILES = {"10-a.js": SPDX + b"const a=1;\n", "20-b.js": SPDX + b"const b=2;\n"}

    def test_an_equal_app_js_is_left_untouched(self):
        root = self.make_root(self.FILES)
        self.write(root, "app.js", push.render_app_js(root))
        os.utime(os.path.join(root, "app.js"), (1_000_000, 1_000_000))
        self.assertIs(push.build_app_js(root), False)
        self.assertEqual(os.stat(os.path.join(root, "app.js")).st_mtime, 1_000_000)
        self.assertEqual(self.read(root, "app.js"), push.render_app_js(root))

    def test_a_missing_app_js_is_written(self):
        root = self.make_root(self.FILES)
        self.assertIs(push.build_app_js(root), True)
        self.assertEqual(self.read(root, "app.js"), push.render_app_js(root))
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.tmp")))

    def test_a_differing_app_js_is_rebuilt(self):
        root = self.make_root(self.FILES, app_js=b"edited\n")
        self.assertIs(push.build_app_js(root), True)
        self.assertEqual(self.read(root, "app.js"), push.render_app_js(root))
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.tmp")))

    def test_a_failed_replace_removes_the_temporary_file(self):
        root = self.make_root(self.FILES, app_js=b"keep\n")
        with mock.patch.object(push.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                push.build_app_js(root)
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.tmp")))
        self.assertEqual(self.read(root, "app.js"), b"keep\n")

    def test_a_failed_write_removes_the_temporary_file(self):
        root = self.make_root(self.FILES, app_js=b"keep\n")
        real_open = open

        def open_with_failing_write(path, mode="r", *args, **kwargs):
            handle = real_open(path, mode, *args, **kwargs)
            if str(path).endswith(".tmp"):
                handle.write(b"partial")
                handle.close()
                raise OSError("disk full")
            return handle
        with mock.patch.object(push, "open", open_with_failing_write, create=True):
            with self.assertRaisesRegex(OSError, "disk full"):
                push.build_app_js(root)
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.tmp")))
        self.assertEqual(self.read(root, "app.js"), b"keep\n")

    def test_without_src_nothing_happens(self):
        root = self.make_root(None, app_js=b"x\n")
        self.assertIs(push.build_app_js(root), False)
        self.assertEqual(self.read(root, "app.js"), b"x\n")

    def test_a_failing_render_leaves_app_js_untouched(self):
        root = self.make_root({"10-a.js": SPDX + b"const foo=1;\n", "20-b.js": SPDX + b"let foo=2;\n"},
                              app_js=b"keep\n")
        with self.assertRaisesRegex(push.BuildError, "foo"):
            push.build_app_js(root)
        self.assertEqual(self.read(root, "app.js"), b"keep\n")
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.tmp")))

    def test_build_assets_writes_the_compressed_copy(self):
        root = self.make_root(self.FILES)
        self.assertIsNone(push.build_assets(root))
        self.assertEqual(gzip.decompress(self.read(root, "app.js.gz")), self.read(root, "app.js"))
        self.assertEqual(self.read(root, "app.js"), push.render_app_js(root))


class TestCheckBuild(RootCase):
    FILES = {"10-a.js": SPDX + b"const a=1;\n", "20-b.js": SPDX + b"const b=2;\n"}
    PLAIN = {"app.css": b"body{margin:0}\n", "i18n.js": b"const T={};\n"}

    def consistent_root(self):
        root = self.make_root(self.FILES, plain=self.PLAIN)
        push.build_assets(root)
        return root

    def test_a_consistent_tree_has_no_problems(self):
        root = self.consistent_root()
        self.assertEqual(push.check_build(root), [])

    def test_a_stale_app_js_is_reported(self):
        root = self.consistent_root()
        self.write(root, "app.js", b"old\n")
        problems = push.check_build(root)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("app.js:"), problems)
        self.assertEqual(self.read(root, "app.js"), b"old\n")

    def test_only_a_stale_committed_gzip_is_reported(self):
        root = self.consistent_root()
        self.write(root, "app.js.gz", gzip.compress(b"old\n"))
        os.utime(os.path.join(root, "app.js.gz"), (1_000_000, 1_000_000))
        before = self.read(root, "app.js.gz")
        problems = push.check_build(root)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("app.js.gz"), problems)
        self.assertEqual(self.read(root, "app.js.gz"), before)
        self.assertEqual(os.stat(os.path.join(root, "app.js.gz")).st_mtime, 1_000_000)

    def test_a_missing_or_broken_gzip_is_reported(self):
        root = self.consistent_root()
        os.remove(os.path.join(root, "app.css.gz"))
        self.write(root, "i18n.js.gz", b"nogzip")
        problems = push.check_build(root)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any(p.startswith("app.css.gz") for p in problems), problems)
        self.assertTrue(any(p.startswith("i18n.js.gz") for p in problems), problems)
        self.assertFalse(os.path.exists(os.path.join(root, "app.css.gz")))
        self.assertEqual(self.read(root, "i18n.js.gz"), b"nogzip")

    def test_a_missing_app_js_is_reported_when_src_exists(self):
        root = self.consistent_root()
        os.remove(os.path.join(root, "app.js"))
        self.assertEqual(push.check_build(root), ["app.js: missing"])

    def test_a_different_gzip_representation_is_fine(self):
        root = self.consistent_root()
        self.write(root, "app.js.gz",
                   gzip.compress(self.read(root, "app.js"), compresslevel=1, mtime=123))
        self.assertEqual(push.check_build(root), [])

    def test_without_src_app_js_is_checked_against_its_own_gzip(self):
        root = self.make_root(None, app_js=b"x;\n", plain={"app.js.gz": gzip.compress(b"y;\n")})
        problems = push.check_build(root)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("app.js.gz"), problems)

    def test_a_render_error_is_passed_through(self):
        root = self.make_root({"10-a.js": b"no spdx\n"}, app_js=b"x\n")
        with self.assertRaises(push.BuildError):
            push.check_build(root)


SOURCES = ["05-login.js", "10-core.js", "15-store-api.js", "17-route-cache.js", "20-navigation.js", "25-fix-gate.js",
           "30-connection.js", "35-components.js", "36-ui-kit.js", "40-tracking-actions.js", "45-capacity.js", "48-field.js",
           "50-status.js", "52-why.js", "53-session-map.js", "55-notices.js", "60-projects.js", "65-map.js", "66-imagery.js", "68-export-flow.js", "70-project-detail.js",
           "72-frame-assignment.js",
           "75-device.js", "76-field-setup.js", "77-device-areas.js", "78-guided-apply.js", "80-configuration.js", "82-restart-panel.js",
           "83-display.js", "84-maintenance.js", "85-log.js", "86-diagnostics.js", "87-changelog.js",
           "90-live-router.js", "91-live-stream.js", "93-stakeout-guide.js", "94-stakeout-import.js", "95-stakeout.js", "97-stakeout-actions.js",
           "99-boot.js"]


class TestRepositoryBuild(unittest.TestCase):
    def test_committed_app_js_is_the_build_of_src(self):
        with open(os.path.join(REPO, "app.js"), "rb") as fh:
            committed = fh.read()
        self.assertEqual(push.render_app_js(REPO), committed,
                         "app.js differs from src/: never edit app.js directly; edit src/*.js, "
                         "then run python3 push.py . --build-only")

    def test_committed_artifacts_pass_the_build_check(self):
        self.assertEqual(push.check_build(REPO), [])

    def test_source_layout(self):
        names = sorted(os.listdir(os.path.join(REPO, "src")))
        self.assertEqual(names, SOURCES)  # 95 is reserved for 95-stakeout.js (stakeout UI)

    def test_every_source_starts_at_a_top_level_statement(self):
        start = re.compile(rb"^(?:const |let |function |async function |class |// |addEventListener\()")
        for name in SOURCES:
            with open(os.path.join(REPO, "src", name), "rb") as fh:
                data = fh.read()
            self.assertTrue(data.startswith(push.SPDX_LINE), name)
            # A separator newline may belong to the next fragment after the
            # byte-preserving EOF cleanup; indentation of code still fails.
            self.assertRegex(data[len(push.SPDX_LINE):].lstrip(b"\n"), start, name)

    def test_build_sources_never_reach_the_board(self):
        self.assertEqual([n for n in push.BOARD_FILES if n.startswith("src")], [])
        self.assertEqual([dp for _lp, dp in push.targets(REPO) if dp.startswith("/src")], [])
        self.assertEqual([f for f, _t in web.STATIC_ASSETS.values() if f.startswith("src")], [])


    def test_progress_module_is_a_board_file(self):
        self.assertIn("stakeout_progress.py", push.BOARD_FILES)
        self.assertEqual(push.BOARD_FILES.index("stakeout_progress.py"),
                         push.BOARD_FILES.index("stakeout_session.py") + 1)


class TestCiWorkflow(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_ci_checks_the_committed_build_before_the_unit_tests(self):
        self.assertIn("run: python3 push.py . --build-only --check\n", self.text)
        self.assertLess(self.text.index("push.py . --build-only --check"),
                        self.text.index("python3 -m unittest discover -s tests"))

    def test_ci_runs_the_browser_acceptance_with_the_pinned_install(self):
        self.assertIn("python3 tests/browser_acceptance.py --install --with-deps"
                      " --shard ${{ matrix.shard }} --exclude-suite visual\n", self.text)
        self.assertIn("npm install --prefix /tmp/visual-playwright --no-save"
                      " --no-package-lock playwright@1.62.1\n", self.text)
        self.assertIn('args=(--suite visual --visual-profile ci --visual-mode "$RTK_VISUAL_MODE")', self.text)
        self.assertIn('python3 tests/browser_acceptance.py "${args[@]}"\n', self.text)
        self.assertLess(self.text.index("name: Check JavaScript syntax"),
                        self.text.index("tests/browser_acceptance.py"))

    def test_ci_runs_every_browser_shard(self):
        self.assertIn('shard: ["1/4", "2/4", "3/4", "4/4"]\n', self.text)
        self.assertIn("fail-fast: false\n", self.text)

    def test_ci_provides_the_pinned_parser_before_the_unit_tests(self):
        # Z1d: tests/test_fallback_parser.py needs Acorn and fails without it. CI installs the pinned version
        # after selecting Node and checks that this Node resolves exactly that version before any test runs.
        install = 'npm install --prefix "$RUNNER_TEMP/esp-rtk-node" --no-save --no-package-lock acorn@8.8.1\n'
        self.assertIn(install, self.text)
        self.assertIn('echo "NODE_PATH=$RUNNER_TEMP/esp-rtk-node/node_modules" >> "$GITHUB_ENV"\n', self.text)
        check = self.text.index('require("acorn")')
        self.assertIn('version!=="8.8.1"', self.text)
        self.assertLess(self.text.index("actions/setup-node@v5"), self.text.index(install))
        self.assertLess(self.text.index(install), check)
        self.assertLess(check, self.text.index("python3 -m unittest discover -s tests"))

    def test_ci_checks_every_src_file_on_its_own(self):
        self.assertIn("git ls-files -z -- '*.js' | xargs -0 -r -n 1 node --check\n", self.text)


class TestFragmentAssets(RootCase):
    def asset_root(self, folder, extension, header):
        root = self.make_root(None)
        os.makedirs(os.path.join(root, folder))
        self.write(root, folder + ("/00-core." if folder == "i18n" else "/10-base.") + extension, header + b"base\n")
        return root

    def test_committed_css_rule_sequence_snapshot(self):
        with open(os.path.join(REPO, "app.css"), encoding="utf-8") as handle:
            css = handle.read()
        # Remove only the owned fragments; preserve the complete inherited rule sequence. The kit
        # stylesheet slot (20-components.css) is owned by the kit lane and covered by the kit browser
        # suite, so its redesign no longer moves this snapshot.
        for name in ("02-fonts.css", "20-components.css", "65-map.css", "70-project.css", "72-frame.css", "76-field-setup.css",
                     "75-device.css", "83-display.css", "84-maintenance.css", "87-changelog.css", "85-diagnostics.css", "80-ntrip-apply.css",
                     "60-projects.css", "68-export.css"):
            with open(os.path.join(REPO,"styles",name),encoding="utf-8") as handle:
                owned=handle.read().split("\n",1)[1]
            # Z1c/S1: the build drops the fragment's whole-line comments.
            owned = push.strip_css_comments(owned.encode(), name).decode()
            if name == "02-fonts.css":
                import assets
                owned = owned.replace("ASSET_VERSION", assets.ASSET_VERSION)
            self.assertEqual(css.count(owned),1,name)
            css=css.replace(owned,"",1)
        # Preserve the original digest while requiring the explicit accessibility and presentation deltas.
        for rule in (
                '.action-sheet :is(a,button,input,select,textarea,summary,[tabindex]){scroll-margin-block:var(--space-8)}',
                '.readiness-hero .kit-metric b,.condition-detail{font-variant-numeric:tabular-nums}'):
            complete_line = "\n" + rule + "\n"
            self.assertEqual(css.count(complete_line), 1, rule)
            css = css.replace(complete_line, "\n", 1)
        # Only the three direct placeholder spans receive skeleton decoration.
        for before in (
                ".screen-skeleton span{display:block;height:92px;border-radius:var(--r-md);background:linear-gradient(90deg,var(--surface-2),var(--surface),var(--surface-2));background-size:220% 100%;animation:shimmer 1.4s infinite}",
                ':root[data-theme="high-contrast"] .screen-skeleton span{background:repeating-linear-gradient(135deg,var(--surface),var(--surface) 8px,var(--ink) 9px,var(--ink) 11px)}'):
            after = before.replace(".screen-skeleton span", ".screen-skeleton>span")
            self.assertEqual(css.count(after), 1)
            css = css.replace(after, before, 1)
        # #105 reserves metric caption height for the explicit previous-epoch label.
        # Reverse only that declared delta; keep the inherited rule-order digest.
        before = ".readiness-hero .kit-metric>span{font-size:var(--text-size-12)}"
        after = ".readiness-hero .kit-metric>span{font-size:var(--text-size-12);min-height:2.8em}"
        self.assertEqual(css.count(after), 1)
        css = css.replace(after, before, 1)
        rules = normalized_css_rules(css)
        digest = hashlib.sha256(json.dumps(rules, ensure_ascii=False).encode()).hexdigest()
        # Integrated #51/#52/#104 and owned #60/#61/#62/#64/#66/#68/#69/#70/#71/#72 replacements; generated from source fragments.
        # Renewed for the Stage-1 fix wave (pill classes and stacking, title wrap, kit focus and forced colours; B5 sub-page navigation; R-58 sign-out slot and pill wrap; R-63 wrapping pill text).
        # Renewed for Z1c/S1: the build drops whole-line comments; app.css is the former build minus
        # exactly its 40 comments (42 lines), so only comment text left the rule sequence.
        # Renewed for #118 E1 (device page on one page: styles/75-device.css, styles/83-display.css).
        # Renewed for #120 unit A (diagnostics page: styles/85-diagnostics.css).
        # Renewed for #119 V1 F3 (the last-change status region primed at mount: .config-last-change-region, :empty out of flow).
        # Renewed for #116 E1 (project list: styles/60-projects.css and styles/68-export.css joined the owned exclusions).
        # Renewed for #113 A1 (the project's stakeout tab replaces the overview page: .stakeout-tabs, .stakeout-overview,
        # .stakeout-list-tools, .target-row and .stakeout-set rules out, .targets-* rules in, styles/95-stakeout.css).
        # Renewed for #112 L1b b1 (field card: footer grid, footnote and next-step rules out, .field-last-row in).
        # Renewed for #113 A2 (the import sheet replaces the import page: .import-file, .import-counter, .import-actions and
        # .import-extra out, the .stakeout-import rules moved to .stakeout-import-sheet, one sheet content rule in).
        # Renewed for #112 L1b b2 (the six .why-sheet rules out with the sheet; three field-card map rules changed in fix round 4).
        # Renewed for #114 S41-Z (the connection banner rule in styles/10-shell.css: .connection-banner and its [hidden];
        # its spacing then took the header's tokens); fix round 1: the field routes hide it ([data-layout=field]).
        # Renewed for #113 B1 (the old guide, its quality bar and dock retired: .guide-tools/-bearing/-direction/-search/
        # -navigation/-age, .stakeout-quality and the six .stakeout-actions rules out; the mode rules and .stakeout-next-list in).
        # Renewed for #113 B1 fix round 1b (the rover's stale cue retargeted to .stakeout-map; .guide-tools and its pressed
        # follow control back on the mode's map).
        # #113 B2 replaces the retired dial's rules with the fine grid and moves the inverse surface to the number panel.
        # #121 replaces the sign-in layout and removes the legacy setup link.
        # Project detail keeps its full heading and moves wide header actions down on narrow screens.
        self.assertEqual(digest, "98d2ff8849cb0f3c6c7e4d5a65f294d1495ba5a4a57a985bad4958217748e787")

    def test_project_fragments_scope_every_owned_rule(self):
        from theme_fixtures import parse_rules
        for name, prefix in (("65-map.css", ".project-"), ("70-project.css", ".project-"),
                             ("72-frame.css", ".frame-")):
            with open(os.path.join(REPO, "styles", name), encoding="utf-8") as handle:
                text = handle.read()
            rules = parse_rules(re.sub(r"/\*.*?\*/", "", text, flags=re.S))
            self.assertTrue(rules, name)
            for _context, selector, _body in rules:
                for item in selector.split(","):
                    self.assertTrue(item.strip().startswith(prefix), (name, selector))
            self.assertNotIn("data-theme", text, name)

    def test_css_normalization_respects_strings_comments_and_escaped_braces(self):
        original = r'.x{content:"}  x";background:url(a\}b)}/* } */@media(x){.y{color:red}}'
        reflowed = r'.x{content:"}  x";background:url(a\}b)}' + "\n" + '/* } */@media(x){.y{color:red}\n}'
        self.assertEqual(normalized_css_rules(original), normalized_css_rules(reflowed))
        self.assertIn('"}  x"', normalized_css_rules(original)[0])

    def test_css_and_i18n_order_and_single_header(self):
        for folder, extension, header, render in (
                ("styles", "css", push.CSS_SPDX_LINE, push.render_app_css),
                ("i18n", "js", SPDX, push.render_i18n_js)):
            with self.subTest(folder=folder):
                root = self.asset_root(folder, extension, header)
                self.write(root, folder + ("/99-api." if folder == "i18n" else "/20-next.") + extension, header + b"next\n")
                expected = header + b"base\nnext\n"
                if folder == "i18n":
                    expected = SPDX + push.I18N_HEADER + b"base\nnext\n" + push.I18N_FOOTER
                self.assertEqual(render(root), expected)

    def test_invalid_layout_headers_and_newlines_fail_for_both_assets(self):
        for folder, ext, header, render in (
                ("styles", "css", push.CSS_SPDX_LINE, push.render_app_css),
                ("i18n", "js", SPDX, push.render_i18n_js)):
            for name, content in (("10-other." + ext, header),
                                  ("bad." + ext, header),
                                  ("20-other." + ext, b"no header\n"),
                                  ("20-other." + ext, header + b"no newline")):
                with self.subTest(folder=folder, name=name, content=content):
                    root = self.asset_root(folder, ext, header)
                    self.write(root, folder + "/" + name, content)
                    with self.assertRaises(push.BuildError):
                        render(root)

    def test_css_and_i18n_staleness_is_checked_without_writes(self):
        root = self.make_root(None)
        for folder, ext, header in (("styles", "css", push.CSS_SPDX_LINE), ("i18n", "js", SPDX)):
            os.makedirs(os.path.join(root, folder))
            self.write(root, folder + "/00-core." + ext, header + b"base\n")
        push.build_assets(root)
        for name in ("app.css", "i18n.js"):
            expected = self.read(root, name)
            self.write(root, name, b"old\n")
            self.assertEqual(push.check_build(root), [name + ": differs from the build of sources"])
            self.assertEqual(self.read(root, name), b"old\n")
            self.write(root, name, expected)
            os.remove(os.path.join(root, name))
            self.assertEqual(push.check_build(root), [name + ": missing"])
            self.assertFalse(os.path.exists(os.path.join(root, name)))
            self.write(root, name, expected)

    def test_bad_css_prevents_js_or_gzip_writes(self):
        root = self.make_root({"10-base.js": SPDX + b"x;\n"}, app_js=b"old\n")
        os.makedirs(os.path.join(root, "styles"))
        self.write(root, "styles/bad.css", push.CSS_SPDX_LINE)
        with self.assertRaises(push.BuildError):
            push.build_assets(root)
        self.assertEqual(self.read(root, "app.js"), b"old\n")
        self.assertFalse(os.path.exists(os.path.join(root, "app.js.gz")))

    def test_repository_source_layout_and_board_boundary(self):
        self.assertEqual([os.path.basename(p) for p in push.asset_sources(REPO, "styles", "css")],
                         ["00-tokens.css", "02-fonts.css", "05-base.css", "10-shell.css", "20-components.css", "30-m2-1.css", "40-measuring.css", "48-field.css", "50-measure.css", "52-why.css", "60-projects.css", "65-map.css", "68-export.css", "70-project.css", "72-frame.css", "75-device.css", "76-field-setup.css", "80-ntrip-apply.css", "83-display.css", "84-maintenance.css", "85-diagnostics.css", "87-changelog.css", "93-stakeout-guide.css", "95-stakeout.css"])
        self.assertEqual([os.path.basename(p) for p in push.asset_sources(REPO, "i18n", "js")],
                         ["00-core.js", "10-shell.js", "15-format.js", "20-kit.js", "40-measuring.js", "48-field.js", "50-measure.js", "52-why.js", "60-projects.js", "68-export.js", "70-project.js", "75-device.js", "76-field-setup.js", "80-ntrip.js", "83-display.js", "85-diag.js", "87-changelog.js", "93-stakeout-guide.js", "94-stakeout.js", "95-v2de.js", "97-pl-login.js", "98-runtime.js", "99-api.js"])
        for name, folder, render in push.ASSET_BUILDERS:
            self.assertEqual(self.read(REPO, name), render(REPO))
            self.assertFalse(any(path.startswith(folder + "/") for path in push.BOARD_FILES))
            self.assertFalse(any(path.startswith(folder + "/") for path, _ in web.STATIC_ASSETS.values()))


class TestCommentStrip(RootCase):
    def test_only_full_comment_lines_are_removed_and_spdx_survives(self):
        body = (b"// drop\n  // drop too\n" + SPDX + b"const x='// text'; // inline\n"
                b"const t=`inline // template`;\nconst r=/[/*]/;\n"
                b"/* block starts\n// block payload and closing marker */\n// drop last\nx();\n")
        expected = (SPDX + b"const x='// text'; // inline\n"
                    b"const t=`inline // template`;\nconst r=/[/*]/;\n"
                    b"/* block starts\n// block payload and closing marker */\nx();\n")
        self.assertEqual(push.strip_js_comment_lines(body, "fixture"), expected)

    def test_licence_comment_lines_stay_in_js_and_i18n(self):
        # Review fix round 1: @license and @preserve lines are licence notices, like SPDX lines.
        body = b"// Library 1.0 @license MIT\n  // @preserve notice\n// drop\nx();\n"
        expected = b"// Library 1.0 @license MIT\n  // @preserve notice\nx();\n"
        self.assertEqual(push.strip_js_comment_lines(body, "fixture"), expected)
        root = self.make_root(None)
        os.makedirs(os.path.join(root, "i18n"))
        self.write(root, "i18n/00-core.js", SPDX + body)
        self.assertEqual(push.render_i18n_js(root), SPDX + push.I18N_HEADER + expected + push.I18N_FOOTER)

    def test_multiline_templates_and_string_continuations_are_rejected_before_stripping(self):
        for body in (b"const t=`first\n// payload\nlast`;\n", b"const s='first\\\n// payload';\n",
                     b"// odd ` even in a comment\n"):
            with self.subTest(body=body), self.assertRaises(push.BuildError):
                push.render_app_js(self.make_root({"10-fixture.js": SPDX + body}))

    def test_escaped_backticks_are_counted_by_escape_parity(self):
        push.strip_js_comment_lines(b"const t=`escaped \\` inside`;\n", "fixture")
        with self.assertRaises(push.BuildError):
            push.strip_js_comment_lines(b"const t=`escaped slash \\\\`; stray `\n", "fixture")

    def test_regex_keywords_control_parentheses_and_postfix_division_keep_block_closers(self):
        for first in (b'function f(){return /"/;', b'if (true) /[/*]/.test("x");',
                      b'while (false) /"/.test("x");', b'let n=1;n++ / 2;',
                      b'const obj={if(){return 1}};obj.if(1) / 2;',
                      b'const obj={return:1};obj.return / 2;',
                      b'const obj={if:(1) / 2};'):
            suffix = b'\n// close */\n' + (b'return 1;}\n' if first.startswith(b'function') else b'x();\n')
            body = first + b' /* start' + suffix + b'// removable\n'
            result = push.strip_js_comment_lines(body, "fixture")
            self.assertIn(b'// close */', result)
            self.assertNotIn(b'// removable', result)
            if shutil.which("node"):
                done = subprocess.run(["node", "--check"], input=result, capture_output=True)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_cross_line_division_and_classified_closing_braces_are_decided(self):
        # A slash after a number, an object literal or a block statement has one reading.
        for body in (b'const n=1\n / 2; /* start\n// close */\nx();\n// drop\n',
                     b'const n={} / 2; /* start\n// close */\nx();\n// drop\n',
                     b'if(true){} /"/.test("x"); /* start\n// close */\nx();\n// drop\n'):
            with self.subTest(body=body):
                self.assertEqual(push.strip_js_comment_lines(body, "fixture"), body.replace(b"// drop\n", b""))
        unicode_identifier = 'const πreturn=2;const n=πreturn / 2; /* block\n// close */\n// drop\n'.encode()
        self.assertEqual(push.strip_js_comment_lines(unicode_identifier, "fixture"),
                         unicode_identifier.replace(b"// drop\n", b""))
        # The physical-line guards still apply to the whole fragment.
        with self.assertRaises(push.BuildError):
            push.strip_js_comment_lines(b'const n={} / 2;\nconst t=`multiline\n', "fixture")

    def test_undecidable_slashes_and_escapes_keep_all_comments(self):
        for body in (b'const g=function(){} / 2; /* start\n// close */\n// keep\n',
                     b'const g=()=>{}\n/x/.test("y"); /* start\n// close */\n// keep\n',
                     b'class A {} / 2; /* start\n// close */\n// keep\n',
                     b'const \\u0061=1; /* start\n// close */\n// keep\n',
                     b'x<!--y\n// keep\n',
                     'const a=1;\u00a0/x/;\n// keep\n'.encode(),
                     b'const unbalanced=1);\n// keep\n',
                     b'const s="unterminated;\n// keep\n'):
            with self.subTest(body=body):
                self.assertIsNone(push.js_comment_line_numbers(body))
                self.assertEqual(push.strip_js_comment_lines(body, "fixture"), body)

    def test_nested_templates_preserve_quotes_and_decide_interpolated_division(self):
        inline = b'const t=`x ${true?`"`:""}`; /* block\n// closer */\nx();\n// strip\n'
        self.assertEqual(push.strip_js_comment_lines(inline, "fixture"), inline.rsplit(b"// strip", 1)[0])
        division = b'const t=`${Math.floor(100/2)}`;\n// drop\n'
        self.assertEqual(push.strip_js_comment_lines(division, "fixture"), b'const t=`${Math.floor(100/2)}`;\n')

    def test_adversarial_literals_keep_their_payload(self):
        cases = (
            # // in quoted strings and URL strings
            (b"const a='// x', b=\"// y\", u=\"http://x\";\n// drop\n",
             b"const a='// x', b=\"// y\", u=\"http://x\";\n"),
            # // in template text and as code-string inside ${}
            (b"const t=`a // b ${'//'} ${\"http://x\"}//c`;\n// drop\n",
             b"const t=`a // b ${'//'} ${\"http://x\"}//c`;\n"),
            # division inside ${} must not open a regex that swallows a block comment
            (b"const a=4,b=2,t=`${a/b}`, y=1 /* open\n// in block */\n// drop\n",
             b"const a=4,b=2,t=`${a/b}`, y=1 /* open\n// in block */\n"),
            # nested templates with division
            (b"const a=4,t=`${`${a/2}`}` /* open\n// in block */\n// drop\n",
             b"const a=4,t=`${`${a/2}`}` /* open\n// in block */\n"),
            # object literal and nested braces inside ${}
            (b"const a=4,t=`${{v:a}.v/2}${(()=>{return a})()/2}` /* open\n// in block */\n// drop\n",
             b"const a=4,t=`${{v:a}.v/2}${(()=>{return a})()/2}` /* open\n// in block */\n"),
            # regex literals containing // and /*
            (b"const r=/\\/\\/x/, s=/a[/*]b/, q=/\\/*/;\n// drop\n",
             b"const r=/\\/\\/x/, s=/a[/*]b/, q=/\\/*/;\n"),
            # a regex after return holding /*
            (b"function f(s){return /[/*]/.test(s);}\n// drop\n",
             b"function f(s){return /[/*]/.test(s);}\n"),
            # division after ), ] and an identifier must not open a regex
            (b"const a=[4],b=(a[0]) / 2 /* open\n// in block */\n// drop\n",
             b"const a=[4],b=(a[0]) / 2 /* open\n// in block */\n"),
            (b"const a=[4],b=a[0] / 2 /* open\n// in block */\n// drop\n",
             b"const a=[4],b=a[0] / 2 /* open\n// in block */\n"),
            (b"const a=4,b=a / 2 /* open\n// in block */\n// drop\n",
             b"const a=4,b=a / 2 /* open\n// in block */\n"),
            # a trailing comment after code is not a whole-line comment
            (b"const a=4,b=2,c=a / b // comment\n// drop\n",
             b"const a=4,b=2,c=a / b // comment\n"),
            # a // line inside a block comment stays
            (b"/*\n// inside\n*/\n// drop\n", b"/*\n// inside\n*/\n"),
            # CRLF line endings and a fragment without a final newline
            (b"a();\r\n  // drop\r\nb();\r\n// drop", b"a();\r\nb();\r\n"),
            # private names
            (b"class C{#a=4;m(){return this.#a / 2 /* open\n// in block */}}\n// drop\n",
             b"class C{#a=4;m(){return this.#a / 2 /* open\n// in block */}}\n"),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                result = push.strip_js_comment_lines(body, "fixture")
                self.assertEqual(result, expected)
                if shutil.which("node"):
                    done = subprocess.run(["node", "--check"], input=result, capture_output=True)
                    self.assertEqual(done.returncode, 0, done.stderr)

    def test_line_separator_inside_a_line_comment_keeps_the_line(self):
        body = "// note\u2028x();\n// drop\n".encode()
        self.assertEqual(push.strip_js_comment_lines(body, "fixture"), "// note\u2028x();\n".encode())

    def test_template_payload_lines_are_never_comment_lines(self):
        body = b"const t=`first\n// payload\nlast`;\n// drop\n"
        self.assertEqual(push.js_comment_line_numbers(body), [3])
        with self.assertRaises(push.BuildError):
            push.strip_js_comment_lines(body, "fixture")

    def test_no_repository_fragment_falls_back_to_keeping_its_comments(self):
        # Ratchet: a new source line that the scanner cannot classify must not silently
        # re-inflate the bundle; teach the scanner (or rephrase the line) instead.
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            with self.subTest(path=os.path.basename(path)):
                self.assertIsNotNone(push.js_comment_line_numbers(body))

    def test_i18n_build_drops_whole_line_comments_and_keeps_spdx_and_payload(self):
        # Z1c/I2: the i18n fragments go through the same stripper as src/*.js.
        root = self.make_root(None)
        os.makedirs(os.path.join(root, "i18n"))
        body = (b"  // drop\n  const d={\"a\":\"// text\", \"u\":\"http://x\"}; // inline\n" + SPDX +
                b"/* block\n// payload */\n// drop too\n")
        self.write(root, "i18n/00-core.js", SPDX + body)
        self.write(root, "i18n/99-api.js", SPDX + b"// drop\nconst api=1;\n")
        expected = (b"  const d={\"a\":\"// text\", \"u\":\"http://x\"}; // inline\n" + SPDX +
                    b"/* block\n// payload */\n" + b"const api=1;\n")
        self.assertEqual(push.render_i18n_js(root), SPDX + push.I18N_HEADER + expected + push.I18N_FOOTER)
        # An undecidable fragment keeps every comment; the others are still stripped.
        self.write(root, "i18n/00-core.js", SPDX + b"const g=function(){} / 2;\n// keep\n")
        self.assertEqual(push.render_i18n_js(root),
                         SPDX + push.I18N_HEADER + b"const g=function(){} / 2;\n// keep\nconst api=1;\n" + push.I18N_FOOTER)

    def test_no_i18n_fragment_falls_back_to_keeping_its_comments(self):
        # Ratchet as for src/*.js: rephrase a line the scanner cannot classify.
        for path in push.asset_sources(REPO, "i18n", "js"):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            with self.subTest(path=os.path.basename(path)):
                self.assertIsNotNone(push.js_comment_line_numbers(body))

    def test_repository_i18n_loses_only_whole_comment_lines(self):
        fragments, removed = [], 0
        for path in push.asset_sources(REPO, "i18n", "js"):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            rendered = push.strip_js_comment_lines(body, path)
            source_lines = iter(body.splitlines(keepends=True))
            for line in rendered.splitlines(keepends=True):
                for original in source_lines:
                    if original == line:
                        break
                    self.assertTrue(original.lstrip().startswith(b"//"), path)
                else:
                    self.fail("rendered line was not in the source: " + path)
            for original in source_lines:
                self.assertTrue(original.lstrip().startswith(b"//"), path)
            if shutil.which("node"):
                found = push.js_comment_line_numbers(body)
                self.assertEqual(lines_outside_code(body, found), [], path)
            removed += len(body.splitlines()) - len(rendered.splitlines())
            fragments.append(rendered)
        self.assertGreater(removed, 10)
        self.assertEqual(push.render_i18n_js(REPO), SPDX + push.I18N_HEADER + b"".join(fragments) + push.I18N_FOOTER)
        self.assertNotRegex(push.render_i18n_js(REPO)[len(SPDX):], rb"(?m)^[ \t]*//")

    def test_css_whole_line_comments_go_and_strings_urls_and_licences_stay(self):
        # Z1c/S1: only comments alone on their lines are dropped; markers in strings and url() are payload.
        css = push.CSS_SPDX_LINE
        cases = (
            (b'a{content:"/* x */"}\n/* drop */\n', b'a{content:"/* x */"}\n'),
            (b"a{content:'*/ /*'}\n  /* drop\n   over lines */\nb{}\n", b"a{content:'*/ /*'}\nb{}\n"),
            (b"b{background:url(/a/*b*/c.png)}\n/* drop */\n", b"b{background:url(/a/*b*/c.png)}\n"),
            (b'b{background:URL( "/*" )}\n/* drop */\n', b'b{background:URL( "/*" )}\n'),
            (b'c{content:"\\"/*"}\n\t/* drop */  \n', b'c{content:"\\"/*"}\n'),
            (b"/*! licence */\n" + css + b"/* drop */\n@media(x){\n/* drop */\n.y{color:red}}\n",
             b"/*! licence */\n" + css + b"@media(x){\n.y{color:red}}\n"),
            (b"a{}\r\n/* drop */\r\nb{}\r\n", b"a{}\r\nb{}\r\n"),
            (b"/* Library 1.0 @license MIT */\n/* drop */\n/* @preserve notice */\na{}\n",
             b"/* Library 1.0 @license MIT */\n/* @preserve notice */\na{}\n"),
        )
        for body, expected in cases:
            with self.subTest(body=body):
                self.assertEqual(push.strip_css_comments(body, "fixture"), expected)

    def test_undecidable_css_keeps_every_comment(self):
        for body in (b"a{}/* shares the line */\n/* keep */\n",
                     b"/* keep */ a{}\n",
                     b"a{color:red/* in a value */}\n/* keep */\n",
                     b"/* unterminated\n",
                     b'a{content:"unterminated}\n/* keep */\n',
                     b"a{background:url(x\n/* keep */\n",
                     b"a{background:url(a(b))}\n/* keep */\n",
                     # Review fix round 1: an escape outside a string can spell url( (u\72l( = url().
                     b"a{background:u\\72l(\n/*payload*/\n)}\n",
                     b"a{background:U\\52l(\n/*payload*/\n)}\n",
                     b"a{background:\\75 Rl(\n/*payload*/\n)}\n",
                     b".a\\:b{}\n/* keep */\n",
                     b"\xff/* keep */\n"):
            with self.subTest(body=body):
                self.assertIsNone(push.css_comment_spans(body))
                self.assertEqual(push.strip_css_comments(body, "fixture"), body)

    def test_app_css_build_strips_each_fragment(self):
        root = self.make_root(None)
        os.makedirs(os.path.join(root, "styles"))
        css = push.CSS_SPDX_LINE
        self.write(root, "styles/10-a.css", css + b"/* drop */\na{}\n")
        self.write(root, "styles/20-b.css", css + b"b{}/* undecidable, kept */\n/* kept */\n")
        self.assertEqual(push.render_app_css(root), css + b"a{}\nb{}/* undecidable, kept */\n/* kept */\n")

    def test_no_css_fragment_falls_back_to_keeping_its_comments(self):
        # Ratchet as for src/*.js: a comment the scanner cannot place must be rephrased.
        for path in push.asset_sources(REPO, "styles", "css"):
            with open(path, "rb") as handle:
                body = handle.read()[len(push.CSS_SPDX_LINE):]
            with self.subTest(path=os.path.basename(path)):
                self.assertIsNotNone(push.css_comment_spans(body))

    def test_repository_css_loses_exactly_its_comment_lines(self):
        fragments, removed = [], 0
        for path in push.asset_sources(REPO, "styles", "css"):
            with open(path, "rb") as handle:
                body = handle.read()[len(push.CSS_SPDX_LINE):]
            rendered = push.strip_css_comments(body, path)
            gone = []
            source_lines = iter(body.splitlines(keepends=True))
            for line in rendered.splitlines(keepends=True):
                for original in source_lines:
                    if original == line:
                        break
                    gone.append(original)
                else:
                    self.fail("rendered line was not in the source: " + path)
            gone += list(source_lines)
            # The dropped lines are complete comments and nothing else.
            self.assertEqual(re.sub(rb"[ \t]*/\*.*?\*/[ \t]*\r?\n", b"", b"".join(gone), flags=re.S), b"", path)
            self.assertNotIn(b"/*", rendered, path)
            self.assertEqual(normalized_css_rules(rendered.decode()),
                             normalized_css_rules(re.sub(r"/\*.*?\*/", "", body.decode(), flags=re.S)), path)
            removed += len(gone)
            fragments.append(rendered)
        self.assertGreater(removed, 40)
        import assets
        version = b"?v=" + assets.ASSET_VERSION.encode()
        self.assertEqual(push.render_app_css(REPO).replace(version, b"?v=ASSET_VERSION"),
                         push.CSS_SPDX_LINE + b"".join(fragments))

    def test_contextual_words_and_nested_class_heritage_never_expose_a_block_comment(self):
        # Codex review (R-37): `of`, `await` and `yield` can be plain identifiers, and a "{" after
        # a "}" can be a class body after a heritage expression. Expected [] or None, never [1].
        tail = b" /*\n// keep */\nconsole.log(1); // */\n"
        for body in (b"const t=`${4/2}`; let of=4; of/2;" + tail,
                     b"let await=4; await/2;" + tail,
                     b"let yield=4; yield/2;" + tail,
                     b"let of=4; for (const x of [1]) of/2;" + tail,
                     b"const n=class extends class{}{} /2;" + tail,
                     b"const n=class extends function(){} {} /2;" + tail,
                     b"const n=class extends {} {} /2;" + tail):
            with self.subTest(body=body):
                self.assertIn(push.js_comment_line_numbers(body), (None, []))
                self.assertEqual(push.strip_js_comment_lines(body, "fixture"), body)

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_v8_sees_every_stripped_fixture_line_in_code_context(self):
        bodies = [b"const t=`${4/2}`, a=4; let b=a/2; /* x\n// in block */\n// drop\n",
                  b"if(true){} {} /x/.test('y');\n// drop\n",
                  b"function f(){ do {} while (false) /x/.test('y') }\n// drop\n",
                  b"const t=`first\n// payload\nlast`;\n// drop\n"]
        for body in bodies:
            with self.subTest(body=body):
                found = push.js_comment_line_numbers(body)
                self.assertTrue(found)
                self.assertEqual(lines_outside_code(body, found), [])
        # The oracle itself rejects a block-comment line and a template payload line.
        self.assertEqual(lines_outside_code(b"/* x\n// in block */\n", [1]), [1])
        self.assertEqual(lines_outside_code(b"const t=`a\n// payload\n`;\n", [1]), [1])
        # It catches both inputs of the R-37 review that a shared lexer rule had accepted.
        tail = b" /*\n// keep */\nconsole.log(1); // */\n"
        for body in (b"const t=`${4/2}`; let of=4; of/2;" + tail, b"const n=class extends class{}{} /2;" + tail):
            self.assertEqual(lines_outside_code(body, [1]), [1])

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_v8_sees_every_stripped_repository_line_in_code_context(self):
        # Second, grammar-aware oracle: V8 decides, not a hand-written lexer.
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            found = push.js_comment_line_numbers(body)
            source = push.APP_JS_HEADER + body + push.APP_JS_FOOTER
            offset = push.APP_JS_HEADER.count(b"\n")
            lines = source.splitlines(keepends=True)
            with self.subTest(path=os.path.basename(path)):
                self.assertIsNotNone(found)
                for number in found:
                    self.assertRegex(lines[number + offset], rb"^[ \t]*//")
                self.assertEqual(lines_outside_code(source, [number + offset for number in found]), [])

    def test_repository_fragments_lose_exactly_the_lexed_comment_lines(self):
        # Independent oracle: tests/js_lexer.py yields the tokens; the gaps between them hold
        # whitespace and comments only, so every line comment is found by scanning the gaps.
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            with self.subTest(path=os.path.basename(path)):
                text = body.decode("utf-8")
                self.assertNotIn("\r", text)
                tokens = js_lexer.tokenize(text)
                comment_lines = set()
                gaps = zip([0] + [token.end for token in tokens], [token.start for token in tokens] + [len(text)])
                for start, end in gaps:
                    index = start
                    while index < end:
                        if text.startswith("//", index):
                            line_start = text.rfind("\n", 0, index) + 1
                            if not text[line_start:index].strip() and \
                                    not text.startswith("// SPDX-License-Identifier:", index):
                                comment_lines.add(text.count("\n", 0, index))
                            stop = text.find("\n", index)
                            index = end if stop < 0 else stop
                        elif text.startswith("/*", index):
                            index = text.index("*/", index + 2) + 2
                        else:
                            index += 1
                lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
                expected = "".join(line for number, line in enumerate(lines) if number not in comment_lines)
                self.assertEqual(push.strip_js_comment_lines(body, path).decode("utf-8"), expected)

    def test_repository_js_contains_every_non_comment_byte_in_order(self):
        def code_lines(body):
            return [line for line in body.splitlines(keepends=True)
                    if not line.lstrip().startswith(b"//")
                    or line.lstrip().startswith(b"// SPDX-License-Identifier:")]
        fragments, removed = [], 0
        for path in push.app_js_sources(REPO):
            with open(path, "rb") as handle:
                body = handle.read()[len(SPDX):]
            rendered = push.strip_js_comment_lines(body, path)
            self.assertEqual(code_lines(rendered), code_lines(body), path)
            # Every removed physical line is a full comment; retained comments and
            # executable bytes form an exact subsequence of the source.
            source_lines = iter(body.splitlines(keepends=True))
            for line in rendered.splitlines(keepends=True):
                for original in source_lines:
                    if original == line:
                        break
                    self.assertTrue(original.lstrip().startswith(b"//"), path)
                else:
                    self.fail("rendered line was not in the source: " + path)
            for original in source_lines:
                self.assertTrue(original.lstrip().startswith(b"//"), path)
            removed += len(body.splitlines()) - len(rendered.splitlines())
            fragments.append(rendered)
        self.assertGreater(removed, 300)
        # The reference render is the comment strip alone; the shipped app.js differs from it only by the
        # translator-fallback edits that tests/test_fallback_parser.py proves with a parser (Z1d) and the
        # indent strip that tests/test_indent_strip.py proves with a parser (R-265).
        self.assertEqual(push.render_app_js(REPO, strip_fallbacks=False, strip_indent=False),
                         push.APP_JS_HEADER + b"".join(fragments) + push.APP_JS_FOOTER)


class TestDictionaryFragments(RootCase):
    def extension_root(self, body):
        root = self.make_root(None)
        os.makedirs(os.path.join(root, "i18n"))
        self.write(root, "i18n/00-core.js", SPDX + b'const dictionaries={en:{"shell.old":"Old"},de:{"shell.old":"Alt"}};\n')
        self.write(root, "i18n/10-shell.js", SPDX + body)
        return root

    def test_valid_fragment_is_joined_between_core_and_runtime(self):
        body = b'extendDictionaries({"en":{"shell.new":"New"},"de":{"shell.new":"Neu"}});\n'
        root = self.extension_root(body)
        self.write(root, "i18n/98-runtime.js", SPDX + b"const runtime=true;\n")
        result = push.render_i18n_js(root)
        self.assertLess(result.index(body), result.index(b"const runtime"))

    def test_missing_language_foreign_prefix_duplicate_keys_and_non_string_values_fail(self):
        bodies = [
            b'extendDictionaries({"en":{"shell.x":"X"},"de":{}});\n',
            b'extendDictionaries({"en":{"wrong.x":"X"},"de":{"wrong.x":"X"}});\n',
            b'extendDictionaries({"en":{"shell.old":"X"},"de":{"shell.old":"X"}});\n',
            b'extendDictionaries({"en":{"shell.x":"X","shell.x":"Y"},"de":{"shell.x":"X"}});\n',
            b'extendDictionaries({"en":{"shell.x":2},"de":{"shell.x":"X"}});\n',
            b'extendDictionaries({"en":{},"de":{}}); runCode();\n',
        ]
        for body in bodies:
            with self.subTest(body=body), self.assertRaises(push.BuildError):
                push.render_i18n_js(self.extension_root(body))

    def test_stakeout_import_namespace_keeps_single_owner_and_foreign_rejection(self):
        self.assertEqual(push.I18N_PREFIXES["94-stakeout.js"],
                         ("stakeout.list.", "stakeout.common.", "stakeout.import_"))
        root = self.extension_root(b'extendDictionaries({"en":{},"de":{}});\n')
        self.write(root, "i18n/00-core.js", SPDX +
                   b'const dictionaries={en:{"stakeout.import_file":"File"},de:{"stakeout.import_file":"Item"}};\n')
        for key, valid in (("stakeout.import_ring", True), ("stakeout.import_file", False),
                           ("stakeout.guide.foreign", False)):
            body = 'extendDictionaries({"en":{%s:"New"},"de":{%s:"Neu"}});\n' % (
                json.dumps(key), json.dumps(key))
            self.write(root, "i18n/94-stakeout.js", SPDX + body.encode())
            if valid:
                self.assertIn(body.encode(), push.render_i18n_js(root))
            else:
                with self.assertRaises(push.BuildError):
                    push.render_i18n_js(root)

    def test_foreign_slot_and_frozen_slot_collision_fail(self):
        root = self.extension_root(b'extendDictionaries({"en":{},"de":{}});\n')
        for name in ("11-unknown.js", "95-stakeout.js"):
            self.write(root, "i18n/" + name, SPDX + b"// fixture\n")
            with self.assertRaises(push.BuildError):
                push.render_i18n_js(root)
            os.remove(os.path.join(root, "i18n", name))
        self.write(root, "i18n/95-v2de.js", SPDX)
        self.write(root, "i18n/95-stakeout.js", SPDX)
        with self.assertRaisesRegex(push.BuildError, "slot 95"):
            push.render_i18n_js(root)

    def test_property_scanner_skips_quoted_values_and_comments(self):
        self.assertEqual(push.quoted_property_keys('const d={"a":"\\\"fake\\\":", "b":"B"}; // "c":\n/* "d": */'), {"a", "b"})

    def test_core_table_rows_are_unique_string_pairs_in_dictionary_order(self):
        # Z1c/I1: the original core dictionaries are one table key: [English, German],
        # split at load; the runtime EN and DE dictionaries start with the table in its order.
        with open(os.path.join(REPO, "i18n", "00-core.js"), encoding="utf-8") as source:
            lines = source.read().split("\n")
        start = lines.index("  const coreTable = {")
        end = lines.index("  };", start)
        body = "\n".join(line for line in lines[start + 1:end] if not line.lstrip().startswith("//"))
        pairs = json.loads("{" + body + "}", object_pairs_hook=lambda items: items)
        keys = [key for key, _row in pairs]
        # Plausibility floor against a truncated table; deleting unused keys is intended (R-217).
        self.assertGreater(len(keys), 470)
        self.assertEqual(len(keys), len(set(keys)), "duplicate table key")
        for key, row in pairs:
            with self.subTest(key=key):
                self.assertIsInstance(row, list)
                self.assertEqual(len(row), 2)
                self.assertTrue(all(isinstance(text, str) for text in row))
                self.assertFalse(key.isdigit(), "an array-index key would change the object key order")
        self.assertEqual(lines[end + 1:end + 2], ["  const dictionaries = {en: {}, de: {}};"])
        if shutil.which("node"):
            script = 'const m=require(process.argv[1]);console.log(JSON.stringify([Object.entries(m.dictionaries.en),Object.entries(m.dictionaries.de)]));'
            en, de = json.loads(subprocess.check_output(["node", "-e", script, os.path.join(REPO, "i18n.js")], text=True))
            self.assertEqual([key for key, _ in en[:len(pairs)]], keys)
            self.assertEqual([key for key, _ in de[:len(pairs)]], keys)
            self.assertEqual([[key, [english, german]] for (key, english), (_, german) in zip(en, de)][:len(pairs)],
                             [[key, row] for key, row in pairs])

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_existing_translations_and_api_behavior_match_baseline(self):
        # #99 intentionally updates only CRS/file/range wording in both languages.
        with open(os.path.join(REPO, "i18n", "00-core.js"), encoding="utf-8") as source:
            keys = sorted(key for key in push.quoted_property_keys(source.read())
                          if "." in key and key not in POINT_COPY_CORE)
        done = subprocess.run(["node", "-e", I18N_API_PROBE, os.path.join(REPO, "i18n.js")],
                              input=json.dumps(keys), text=True, capture_output=True, check=True)
        value = json.loads(done.stdout)
        for lang in ("en", "de"):
            row = next(row for row in value[lang] if row[0] == "ui.export_flow_ready")
            self.assertEqual(row[1:], [EXPORT_READY_NEW[lang]])
            row[1:] = [EXPORT_READY_OLD[lang]]
            row = next(row for row in value[lang] if row[0] == "stakeout.no_sets")
            self.assertEqual(row[1:], [NO_SETS_NEW[lang]])
            row[1:] = [NO_SETS_OLD[lang]]
        # #111 adds exactly one export (formatDate, R-9 Q3); the rest of the API stays at the frozen baseline.
        self.assertIn(["formatDate", "function"], value["exports"])
        value["exports"].remove(["formatDate", "function"])
        # Polish adds three locale-aware helpers, without changing the prior API.
        for name in ("local", "locale", "quantityWord"):
            self.assertIn([name, "function"], value["exports"])
            value["exports"].remove([name, "function"])
        canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        # Z1c renewed both digests: each equals the BASE digest computed without the 29 deleted
        # keys (I5, I6, I8); every other key, label and API result is unchanged.
        # #115 U1 renewed it again: two more core keys removed (app.measure, ui.setup_browser_hint).
        # #118 E1 renewed it: the device page keys (device.*, display.*, maint.refused_*) replace the old device views' keys.
        # #120 unit A renewed it: ui.route_rtcm, ui.route_console and ui.console_restart_link removed (ui.route_log kept).
        # #118 E2 renewed it: ui.group_access removed with the old access group.
        # #116 E3a renewed it: stakeout.activated removed with its only consumer (the base digest without it).
        # #116 E1 renewed it: ui.just_now and ui.minutes_ago removed with the old relative project dates.
        # #113 A1 renewed it: five stakeout core keys orphaned by the old overview page removed (stakeout.counts,
        # stakeout.counts_unknown, stakeout.entry_text, stakeout.import, stakeout.next_open); its fix round 1 removed the four
        # stakeout.set_state_* keys with their only consumer (the dead stakeoutStateMark).
        # #112 L1b b1 renewed it: the nine quality_action.* keys and ui.why_open removed with their only consumers.
        # #116 E2 renewed it: ui.project_export removed with the old "Export …" entry (the export sheet uses export.title).
        # #113 A2 renewed it: stakeout.import_counter and stakeout.import_go_overview removed with the old import page.
        # #116 E4 renewed it: ui.archive_delete and ui.archive_delete_text removed with the old archive card actions.
        # #113 B1 renewed it: 38 stakeout keys of the retired target page, its dock, quality bar and activation removed.
        # #113 B2 removes the dial, movement label and eight cardinal labels, all unused after the fine-grid replacement.
        # #121 retires the reverse lookup and its unused keys.
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), "96f7ab2406b33ab182658ff66740e51c1010faf236a3b5cee9d95ec186794410")

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_frozen_legacy_dictionary_and_existing_dictionary_values(self):
        script = 'const m=require(process.argv[1]);console.log(JSON.stringify({dictionaries:m.dictionaries,v2de:m.v2de}));'
        result = json.loads(subprocess.check_output(["node", "-e", script, os.path.join(REPO, "i18n.js")], text=True))
        with open(os.path.join(REPO, "i18n", "00-core.js"), encoding="utf-8") as source:
            core_keys = set(push.quoted_property_keys(source.read())) - POINT_COPY_CORE
        existing = {lang: {key: value for key, value in values.items() if key in core_keys}
                    for lang, values in result["dictionaries"].items()}
        for lang in ("en", "de"):
            self.assertEqual(existing[lang]["ui.export_flow_ready"], EXPORT_READY_NEW[lang])
            existing[lang]["ui.export_flow_ready"] = EXPORT_READY_OLD[lang]
            self.assertEqual(existing[lang]["stakeout.no_sets"], NO_SETS_NEW[lang])
            existing[lang]["stakeout.no_sets"] = NO_SETS_OLD[lang]
        canonical = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        # #118 E2 renewed it: ui.group_access removed with the old access group.
        # #116 E3a renewed it: stakeout.activated removed with its only consumer (the base digest without it).
        # #116 E1 renewed it: ui.just_now and ui.minutes_ago removed with the old relative project dates.
        # #113 A1 renewed it: the same five stakeout core keys as above removed, and in fix round 1 the four set_state_ keys.
        # #112 L1b b1 renewed it: the same nine quality_action.* keys and ui.why_open as above removed.
        # #116 E2 renewed it: ui.project_export removed as above.
        # #113 A2 renewed it: the same two import keys as above removed.
        # #116 E4 renewed it: the same two archive keys as above removed.
        # #120 D renewed it: ui.field_download_busy removed.
        # #113 B1 renewed it: the same 38 stakeout keys as above removed.
        # #113 B2 removes the same ten retired dial keys as above.
        self.assertEqual(hashlib.sha256(canonical(existing)).hexdigest(), "f88a63d5d924ded2c8ffb965550c86bded929e761d588754d85e6a340ea9d13e")
        # Z1c/I3 removed the 112 v2de entries whose English text occurs nowhere (692 -> 580);
        # the frame block of #117 unit 1 replaced two more phrases by keys (580 -> 578);
        # the #112 L1a field frame dropped three phrases it no longer shows (578 -> 575);
        # #115 U1 dropped "Configure acceptance rules" with the rules page (575 -> 574);
        # #118 E1 dropped five phrases of the old device views (574 -> 569);
        # #120 unit A dropped 14 phrases of the old RTCM/log/console views (569 -> 555);
        # #119 VK + V1 dropped six phrases of the old connections form (555 -> 549);
        # #118 E2 dropped "Encrypted pairing PIN" and "Access updated" (549 -> 547);
        # #116 E1 dropped "+ New project", "quality accepted", "last quality rejected" and "No projects yet" (547 -> 543);
        # #116 E2 dropped "{name} and all contained survey data will be permanently deleted. …" with the old delete dialog (543 -> 542);
        # #120 B dropped "Automatic on", "Automatic off", "Time since start" and "Clock time" (542 -> 538);
        # #116 E3 dropped the placeholder "e.g. Field road east" with the old new-project dialog (538 -> 537);
        # #116 E4 dropped "{points} · {lines} · schema {version}" and the old restore question with the archive card (537 -> 535);
        # #120 C dropped five phrases of the old RTCM view (535 -> 530);
        # #120 D dropped "FIELD TEST" and "Stop field diagnostics before downloading." (530 -> 528);
        # #117 E3 dropped "Map preview is simplified because this project contains more than 500 features." with the old map note (528 -> 527);
        # the remaining entries and their German texts stay frozen.
        # #121 removes the seven phrases used only by the retired sign-in.
        self.assertEqual(len(result["v2de"]), 520)
        # #116 E4 renewed it (535 entries); #120 C renewed it again: the v2de without the five old RTCM phrases (530 entries); #120 D renewed it again (528 entries); #117 E3 renewed it (527 entries).
        self.assertEqual(hashlib.sha256(canonical(result["v2de"])).hexdigest(), "277f9f511c39264ab0906749c7a5a3805f42dec49a90374d102a63c2126f17fd")


if __name__ == "__main__":
    unittest.main()
