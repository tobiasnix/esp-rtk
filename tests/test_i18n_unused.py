# SPDX-License-Identifier: AGPL-3.0-only
"""Ratchets for the browser dictionary keys (#86/#123), in both directions.

Missing keys: every complete key the app names literally (translation calls,
prefixing helpers, indirect key tables, data-i18n attributes) must exist in EN
and DE, every reviewed dynamic prefix must cover at least one key, and every
measurement rejection code of the firmware must have its quality.<code> text.

Unreferenced keys: a key counts as referenced when its full name appears in a
shipped or served source, in the browser acceptance harness, or outside the
dictionary definitions of an i18n segment, or when it lies under a prefix that
the app completes at run time. A new unreferenced key fails.
"""
import ast
import glob
import json
import os
import re
import shutil
import subprocess
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Prefixes completed at run time (tr("quality."+code), RtkI18n.t("login."+key), ...),
# resolved through prefixing helpers (ui-kit label("state."+x) builds kit.state.*).
# Every key below one of them counts as live. A new dynamic prefix must be added here.
DYNAMIC_PREFIXES = frozenset((
    "asset.", "device.", "import.", "kit.", "kit.state.", "login.", "maint.", "measure.",
    "measuring.", "measuring.phase_", "ntrip.", "ntrip_error.", "quality.",
    "setup.", "stakeout.error.", "stakeout.export_", "stakeout.guide.reason.",
    "stakeout.import_", "stakeout.reason.", "stakeout.status.", "survey.",
    "ui.why_", "ui.why_step_",
))

TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]*")
KEY = r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+"
# A literal key prefix directly completed by concatenation or a template expression.
DYNAMIC = re.compile(r"""["']([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*[._])["']\s*\+|`([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*[._])\$\{""")
# Helpers that prepend a fixed prefix to their first argument; the None entry applies to every file.
PREFIXING_HELPERS = {
    None: {"whyText": "ui.why_", "measureText": "measure.", "measuringText": "measuring.",
           "deviceText": "device.", "setupText": "setup."},
    "src/36-ui-kit.js": {"label": "kit."},
}
HELPER_CALL = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\(\s*$")
# A complete literal key passed straight to a translation call, in any quote style.
TRANSLATE_CALL = re.compile(r"(?<![\w$.])(?:tr|trText|(?:window\.|globalThis\.)?RtkI18n\.t)\(\s*([\"'`])("
                            + KEY + r")\1\s*[,)]")
HELPER_LITERAL = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\(\s*([\"'`])([a-z0-9_.]+)\2\s*[,)]")
# Keys supplied indirectly: why.js num(value, "key"), the guided-apply cause table, data-i18n attributes.
NUM_KEY = re.compile(r"(?<![\w$.])num\([^()\"'`]*(?:\([^()]*\)[^()\"'`]*)*,\s*([\"'`])(" + KEY + r")\1\s*\)")
CAUSE_KEY = re.compile(r"[\w$]:\s*\"(ui\.guided_cause_[a-z_]+)\"\s*[,}]")
ATTRIBUTE_KEY = re.compile(r"data-i18n(?:-[a-z]+)?=\\?[\"'](" + KEY + r")\\?[\"']")


def read(relative):
    with open(os.path.join(ROOT, relative), encoding="utf-8") as handle:
        return handle.read()


def paths(*patterns):
    return sorted({os.path.relpath(path, ROOT) for pattern in patterns
                   for path in glob.glob(os.path.join(ROOT, pattern), recursive=True)})


# Shipped or served sources: the app, the legacy pages, the firmware that renders
# HTML or JSON for the browser, and the i18n runtime.
APP_SOURCES = paths("src/*.js", "qr.js")
REFERENCE_SOURCES = (APP_SOURCES + paths("*.py", "state/*.py", "tracking/*.py",
                                         "i18n/98-runtime.js", "i18n/99-api.js")
                     + paths("tests/browser_acceptance.py", "tests/*.js", "tests/acceptance/**/*.js"))
# Sources whose literal keys must exist: the app, the legacy pages and their HTML, the runtime.
LITERAL_SOURCES = APP_SOURCES + paths("i18n/98-runtime.js", "ui.py", "web.py")


def helpers_for(relative):
    return {**PREFIXING_HELPERS[None], **PREFIXING_HELPERS.get(relative, {})}


def dynamic_prefixes(sources):
    """Every key prefix the app completes at run time, resolved through prefixing helpers."""
    found = set()
    for relative, text in sources.items():
        helpers = helpers_for(relative)
        for match in DYNAMIC.finditer(text):
            prefix = match.group(1) or match.group(2)
            helper = HELPER_CALL.search(text, 0, match.start())
            if helper and helper.group(1) in helpers:
                prefix = helpers[helper.group(1)] + prefix
            found.add(prefix)
    return found


def literal_keys(sources):
    """Complete keys named literally in a translation call or supplied indirectly, with their files."""
    found = {}
    for relative, text in sources.items():
        keys = {match.group(2) for match in TRANSLATE_CALL.finditer(text)}
        keys |= {match.group(2) for match in NUM_KEY.finditer(text)}
        keys |= {match.group(1) for match in CAUSE_KEY.finditer(text)}
        keys |= {match.group(1) for match in ATTRIBUTE_KEY.finditer(text)}
        helpers = helpers_for(relative)
        keys |= {helpers[match.group(1)] + match.group(3) for match in HELPER_LITERAL.finditer(text)
                 if match.group(1) in helpers}
        for key in keys:
            found.setdefault(key, set()).add(relative)
    return found


def missing_keys(dictionaries, references):
    return sorted(key for key in references
                  if key not in dictionaries["en"] or key not in dictionaries["de"])


def unmatched_prefixes(keys, prefixes):
    return sorted(prefix for prefix in prefixes if not any(key.startswith(prefix) for key in keys))


def tokens(text):
    found = set()
    for token in TOKEN.findall(text):
        found.add(token)
        found.add(token.rstrip("."))
    return found


def dictionary_references(keys):
    """Keys named in an i18n segment anywhere except as a dictionary property."""
    found = set()
    for relative in paths("i18n/*.js"):
        text = read(relative)
        for key in keys:
            if key not in text:
                continue
            for match in re.finditer(r"(?<![A-Za-z0-9_])" + re.escape(key) + r"(?![A-Za-z0-9_])", text):
                after = text[match.end():match.end() + 8]
                if not (re.match(r'"\s*:', after) or re.match(r'"\]\s*=', after)):
                    found.add(key)
                    break
    return found


def unreferenced_keys(keys):
    seen = set()
    for relative in REFERENCE_SOURCES:
        seen |= tokens(read(relative))
    referenced = (keys & seen) | dictionary_references(keys - seen)
    return {key for key in keys - referenced if not any(key.startswith(prefix) for prefix in DYNAMIC_PREFIXES)}


def rejection_reasons():
    """events.REJECTION_REASONS: the closed set of codes the app shows as quality.<code>."""
    tree = ast.parse(read("events.py"))
    return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "REJECTION_REASONS"
                        for target in node.targets))


@unittest.skipUnless(shutil.which("node"), "node unavailable")
class TestTranslationKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            ["node", "-e", "console.log(JSON.stringify(require('./i18n.js').dictionaries))"],
            cwd=ROOT, capture_output=True, text=True, check=True)
        cls.dictionaries = json.loads(result.stdout)
        cls.keys = set(cls.dictionaries["en"])
        cls.sources = {relative: read(relative) for relative in LITERAL_SOURCES}
        cls.references = literal_keys(cls.sources)

    def without(self, *keys):
        return {language: {key: value for key, value in values.items() if key not in keys}
                for language, values in self.dictionaries.items()}

    def test_dynamic_prefixes_are_the_reviewed_set(self):
        app = {relative: self.sources[relative] for relative in APP_SOURCES}
        self.assertEqual(sorted(dynamic_prefixes(app)), sorted(DYNAMIC_PREFIXES))

    def test_every_dynamic_prefix_has_dictionary_keys(self):
        for language in ("en", "de"):
            self.assertEqual(unmatched_prefixes(set(self.dictionaries[language]), DYNAMIC_PREFIXES), [], language)

    def test_every_literal_key_exists_in_both_languages(self):
        self.assertGreater(len(self.references), 900)
        self.assertEqual(missing_keys(self.dictionaries, self.references), [])

    def test_every_rejection_reason_has_a_quality_text(self):
        codes = rejection_reasons()
        self.assertGreater(len(codes), 10)
        for language in ("en", "de"):
            self.assertEqual([code for code in codes if "quality." + code not in self.dictionaries[language]], [],
                             language)

    def test_every_key_is_referenced(self):
        self.assertEqual(set(self.dictionaries["en"]), set(self.dictionaries["de"]))
        self.assertEqual(sorted(unreferenced_keys(self.keys)), [],
                         "unreferenced keys: delete them in en and de")

    # Mutation proofs: each check fails when one live key, prefix or text is taken away.
    def test_mutation_a_removed_literal_key_is_reported(self):
        for key in ("field.map", "ui.guided_cause_connection_lost", "why.retry",
                    "login.code", "ui.why_connecting", "kit.cause", "login.high_contrast"):
            with self.subTest(key=key):
                self.assertIn(key, self.references)
                self.assertEqual(missing_keys(self.without(key), self.references), [key])
        scratch = dict(self.sources)
        scratch["src/53-session-map.js"] += '\nconst scratch=tr(`ui.no_such_key`,"x");\n'
        self.assertEqual(missing_keys(self.dictionaries, literal_keys(scratch)), ["ui.no_such_key"])

    def test_mutation_a_prefix_without_keys_is_reported(self):
        emptied = {key for key in self.keys if key.startswith("ntrip_error.")}
        self.assertEqual(unmatched_prefixes(self.keys - emptied, DYNAMIC_PREFIXES), ["ntrip_error."])
        self.assertEqual(unmatched_prefixes(self.keys, DYNAMIC_PREFIXES | {"ui.no_such_prefix_"}),
                         ["ui.no_such_prefix_"])

    def test_mutation_a_new_dynamic_prefix_is_reported(self):
        source = 'const text=tr("ui.no_such_prefix_"+code,code);'
        self.assertEqual(dynamic_prefixes({"src/99-scratch.js": source}), {"ui.no_such_prefix_"})

    def test_mutation_a_removed_rejection_text_is_reported(self):
        mutated = self.without("quality.no_position")
        self.assertEqual([code for code in rejection_reasons() if "quality." + code not in mutated["de"]],
                         ["no_position"])

    def test_mutation_a_new_unreferenced_key_is_reported(self):
        self.assertEqual(sorted(unreferenced_keys(self.keys | {"ui.no_such_key"})),
                         ["ui.no_such_key"])


if __name__ == "__main__":
    unittest.main()
