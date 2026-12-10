# SPDX-License-Identifier: AGPL-3.0-only
"""Regression coverage for every UI term reported during the V11 audit."""
import json
import os
import re
import subprocess
import unittest


ROOT = os.path.dirname(os.path.dirname(__file__))


REGEX_PREFIX = set("(,=:[!&|?{};+-*%<>~^")
JS_KEYWORDS = {"return", "typeof", "case", "in", "of", "else", "do", "void", "delete"}
# Mixed-case product and reference-frame names that must stay untranslated.
# Acronym-only tokens (RTK FIXED, GPS FIX, H/V values, unit lines) carry no prose and are
# skipped by the candidate rule itself.
ALLOWED_UNTRANSLATED = {
    "Quectel LC29H",     # receiver module name
    "ETRS89 (ReNEP)",    # reference frame example in a placeholder
    "Bluetooth LE",      # protocol name on the access card
    "EOX Sentinel-2 cloudless 2016 · 10 m",  # named external imagery product
    "EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016)",  # provider's attribution
}


# Units and abbreviations that read the same in every language.
UNITS = {"MHz", "MiB", "dBm", "min", "sat"}


def js_literals(source):
    """Return the text of every string and template literal; ${...} becomes {x}.

    Template expressions are scanned recursively, so literals nested in them count too.
    """
    found = []
    size = len(source)

    def read_string(index, quote):
        end = index + 1
        while end < size and source[end] != quote:
            end += 2 if source[end] == "\\" else 1
        return source[index + 1:end], end + 1

    def read_template(index):
        end, parts = index + 1, []
        while end < size and source[end] != "`":
            if source[end] == "\\":
                parts.append(source[end:end + 2])
                end += 2
            elif source.startswith("${", end):
                depth, cursor = 1, end + 2
                while cursor < size and depth:
                    char = source[cursor]
                    if char in "\"'":
                        cursor = read_string(cursor, char)[1]
                        continue
                    if char == "`":
                        cursor = read_template(cursor)[1]
                        continue
                    depth += (char == "{") - (char == "}")
                    cursor += 1
                found.extend(js_literals(source[end + 2:cursor - 1]))
                parts.append("{x}")
                end = cursor
            else:
                parts.append(source[end])
                end += 1
        return "".join(parts), end + 1

    index, last = 0, ""
    while index < size:
        char = source[index]
        if source.startswith("//", index):
            newline = source.find("\n", index)
            index = size if newline < 0 else newline
        elif source.startswith("/*", index):
            index = source.find("*/", index) + 2
        elif char in "\"'":
            value, index = read_string(index, char)
            found.append(value)
            last = "s"
        elif char == "`":
            value, index = read_template(index)
            found.append(value)
            last = "s"
        elif char == "/" and (last in REGEX_PREFIX or last in ("", "kw")):
            end, in_class = index + 1, False
            while end < size and (in_class or source[end] != "/"):
                if source[end] == "\\":
                    end += 1
                elif source[end] == "[":
                    in_class = True
                elif source[end] == "]":
                    in_class = False
                end += 1
            index = end + 1
            while index < size and source[index].isalpha():
                index += 1
            last = "r"
        elif char.isalnum() or char in "_$":
            end = index
            while end < size and (source[end].isalnum() or source[end] in "_$"):
                end += 1
            last = "kw" if source[index:end] in JS_KEYWORDS else "w"
            index = end
        else:
            if not char.isspace():
                last = char
            index += 1
    return found


def is_ui_prose(value):
    """A literal a person reads: a phrase with at least one lowercase word."""
    text = re.sub(r"\{\w*\}", "", value)
    if " " not in value or not re.search("[A-Za-z]", text):
        return False
    # A template may open with a value, e.g. "{x} task restarts"; plain text opens with a capital or digit.
    if not re.match(r"(?:\{x\}\s*)+\S|[A-Z0-9]", value):
        return False
    if re.match(r"^[.#\[]", value) or re.search("[=<>]", value) or re.match(r"^\w+/\w+$", value):
        return False
    words = re.findall("[A-Za-z]{3,}", text)
    return any(re.search("[a-z]", word) and word not in UNITS for word in words)


class TestI18nCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = (
            "const i=require('./i18n.js');"
            "console.log(JSON.stringify(i.dictionaries));"
        )
        result = subprocess.run(
            ["node", "-e", script], cwd=ROOT, capture_output=True,
            text=True, check=True,
        )
        cls.dictionaries = json.loads(result.stdout)

    def test_languages_have_identical_keys(self):
        self.assertEqual(
            set(self.dictionaries["en"]), set(self.dictionaries["de"])
        )

    def test_login_terms_have_english_translations(self):
        expected = {"login.code": "Device code", "login.submit": "Sign in",
                    "login.high_contrast": "High contrast"}
        for key, value in expected.items():
            self.assertEqual(self.dictionaries["en"][key], value)

    def test_import_input_labels_use_the_verified_closed_enum(self):
        with open(os.path.join(ROOT, "src", "94-stakeout-import.js"), encoding="utf-8") as source:
            text = source.read()
        self.assertEqual(text.count('tr("stakeout.import_"+key,key)'), 1)
        suffixes = set(re.findall(r'\binput\("([^"\n]+)"\s*,', text))
        self.assertEqual(suffixes, {"every", "from", "to"})
        for language in ("en", "de"):
            for suffix in suffixes:
                self.assertTrue(self.dictionaries[language]["stakeout.import_" + suffix])

    def test_app_translation_keys_exist_in_both_languages(self):
        with open(os.path.join(ROOT, "app.js"), encoding="utf-8") as source:
            app_source = source.read()
        keys = set(re.findall(r'\btr\(\s*"([^"]+)"', app_source))
        # "quality." and "asset." are prefixes completed at run time.
        keys = {key for key in keys if not key.endswith(".")}
        # #67 uses these closed enums; check every concrete key instead of the prefix.
        for prefix, suffixes in {"stakeout.import_": ("every", "from", "to"),
                                 "stakeout.export_": ("geojson", "csv"),
                                 "ui.why_step_": ("app", "receiver", "wifi", "caster", "corrections", "accuracy")}.items():
            if prefix in keys:
                keys.remove(prefix)
                keys.update(prefix + suffix for suffix in suffixes)
        self.assertGreater(len(keys), 40)
        for language in ("en", "de"):
            missing = sorted(key for key in keys if key not in self.dictionaries[language])
            self.assertEqual(missing, [], language)

    def test_app_ui_literals_have_german_text(self):
        with open(os.path.join(ROOT, "app.js"), encoding="utf-8") as source:
            app_source = source.read()
        # Dictionary-backed calls, including the #63 setup namespace, carry translated fallbacks.
        app_source = re.sub(
            r'\b(?:tr(?:Text)?|setupText)\(\s*"(?:[^"\\]|\\.)*"\s*,\s*(?:"(?:[^"\\]|\\.)*"|`[^`]*`)', "tr(", app_source)
        script = "console.log(JSON.stringify(require('./i18n.js').v2de));"
        v2de = json.loads(subprocess.run(
            ["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
            check=True).stdout)
        shape = lambda value: re.sub(r"\{\w*\}", "{}", value)
        known = {shape(key) for key in v2de}
        candidates = {
            literal.replace("\\u2026", "\u2026").replace('\\"', '"')
            for literal in js_literals(app_source)}
        missing = sorted(
            value for value in candidates
            if is_ui_prose(value) and value not in ALLOWED_UNTRANSLATED
            and shape(value) not in known)
        self.assertLessEqual(len(ALLOWED_UNTRANSLATED), 15)
        localized_messages = {text for key, text in self.dictionaries["en"].items()
                              if key.startswith("login.") and self.dictionaries["de"].get(key) != text}
        missing = [text for text in missing if text not in localized_messages]
        self.assertEqual(missing, [], "UI literals without a German text")

    def test_quantity_forms_have_german_text(self):
        # The pattern only sees quantity(...) calls whose forms sit on one source line.
        with open(os.path.join(ROOT, "app.js"), encoding="utf-8") as source:
            app_source = source.read()
        forms = set()
        for one, many in re.findall(r'quantity\([^\n]*?,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\)', app_source):
            forms.update((one, many))
        script = "console.log(JSON.stringify(require('./i18n.js').v2de));"
        v2de = json.loads(subprocess.run(
            ["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
            check=True).stdout)
        self.assertGreater(len(forms), 10)
        self.assertEqual(sorted(form for form in forms if form not in v2de), [])

    def test_german_time_uses_24_hour_clock(self):
        # D9: German time, date-time and date never use AM/PM; the date-time reads 25.08.2026 17:04:05.
        script = (
            "const i=require('./i18n.js');"
            "i.setLanguage('de');"
            "const d=new Date('2026-08-25T17:04:05Z');"
            "console.log(JSON.stringify([i.formatTime(d),i.formatDateTime(d),i.formatDate(d)]));"
        )
        result = subprocess.run(
            ["node", "-e", script], cwd=ROOT, capture_output=True,
            text=True, check=True, env={**os.environ, "TZ": "UTC"},
        )
        time_text, date_time, date = json.loads(result.stdout)
        self.assertIn("17", time_text)
        for rendered in (time_text, date_time, date):
            self.assertNotRegex(rendered.lower(), r"\b(am|pm)\b")
        self.assertIn("17:04:05", date_time)
        self.assertIn("25.08.2026", date_time)

    def test_explicit_keys_can_switch_languages(self):
        script = """
const i=require('./i18n.js');
const keys=['login.code','login.submit','login.code_hint'];
i.setLanguage('de');
const german=keys.map(key=>i.t(key));
i.setLanguage('en');
const english=keys.map(key=>i.t(key));
console.log(JSON.stringify({english,german}));
"""
        result = subprocess.run(
            ["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=True)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["german"][:2], ["Ger\u00e4tecode", "Anmelden"])
        self.assertEqual(payload["english"][:2], ["Device code", "Sign in"])
        self.assertNotEqual(payload["german"][2], payload["english"][2])

    def test_login_page_uses_explicit_translation_keys(self):
        with open(os.path.join(ROOT, "ui.py"), encoding="utf-8") as handle:
            source = handle.read()
        for key in ("login.page_title", "login.code", "login.code_hint", "login.show",
                    "login.submit", "login.high_contrast"):
            self.assertIn('data-i18n="%s"' % key, source)
            self.assertIn(key, self.dictionaries["en"])
            self.assertIn(key, self.dictionaries["de"])


if __name__ == "__main__":
    unittest.main()
