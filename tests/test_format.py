# SPDX-License-Identifier: AGPL-3.0-only
"""Issue #111 (D9, D12, H, I): locale formats, the default language and held live values."""
import csv
import glob
import io
import json
import os
import re
import subprocess
import tempfile
import unittest

import export_case
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import push
from held_value_fixtures import HOLD_EXPORTS, HOLD_PREFIXES
from b_live_fixtures import common_live_worst_case, running_live_snapshot
from source_pins import Source
from support import cfg
from ui_fixtures import APP_JS, NODE, ROOT, run_gate_node


def node(script, *args, tz="UTC"):
    """Run a Node script in the repository root and return its parsed JSON output."""
    run = subprocess.run([NODE, "-e", script, *args], cwd=ROOT, capture_output=True, text=True, timeout=20,
                         env={**os.environ, "TZ": tz})
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


HEAD = re.compile(r"^(?:async function [\w$]+\(|function [\w$]+\(|const [\w$]+=|let [\w$]+=)")


def top_level_spans(source):
    """(head, start, end) per top-level declaration: from its first line up to the next declaration."""
    spans, head, begin, offset = [], None, 0, 0
    for line in source.split("\n"):
        match = HEAD.match(line)
        if match:
            if head is not None:
                spans.append((head, begin, offset))
            head, begin = match.group(0), offset
        offset += len(line) + 1
    if head is not None:
        spans.append((head, begin, len(source)))
    return spans


def top_level_blocks(source):
    """(head, text) per top-level declaration: from its first line up to the next declaration."""
    return [(head, source[begin:end]) for head, begin, end in top_level_spans(source)]


def owner(spans, position):
    """The head of the top-level declaration that contains a character position."""
    return next((head for head, begin, end in spans if begin <= position < end), None)


def block(source, head):
    """The one top-level block of source that starts with head."""
    found = [text for name, text in top_level_blocks(source) if name == head]
    if len(found) != 1:
        raise AssertionError("%s must be declared once, found %d" % (head, len(found)))
    return found[0]


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as source:
        return source.read()


def src_sources():
    """{"src/NN-name.js": text} of every app source in build order."""
    return {os.path.relpath(path, ROOT): read(path) for path in sorted(glob.glob(os.path.join(ROOT, "src", "*.js")))}


def call_arguments(source, call):
    """The argument text of every `call(` in source, by bracket counting."""
    found, start = [], source.find(call)
    while start >= 0:
        index, depth = start + len(call), 1
        while depth:
            depth += {"(": 1, ")": -1}.get(source[index], 0)
            index += 1
        found.append(source[start + len(call):index - 1])
        start = source.find(call, index)
    return found


def app_declarations(*prefixes):
    """The single-line app.js declarations with these prefixes, joined for a Node run."""
    found = []
    for prefix in prefixes:
        lines = [line for line in APP_JS.split("\n") if line.startswith(prefix)]
        if len(lines) != 1:
            raise AssertionError("%s must be one single-line declaration" % prefix)
        found.append(lines[0])
    return "\n".join(found)


def run_app(body, prefixes, names, tz="UTC"):
    """Node run with i18n.js loaded and the named app.js declarations in `g`; the body fills `out`."""
    script = ("globalThis.RtkI18n=require(process.cwd()+'/i18n.js');"
              "const g=new Function('\"use strict\";'+process.argv[1]+'\\nreturn {'+process.argv[2]+'};')();"
              "const out={};" + body + "\nconsole.log(JSON.stringify(out));")
    return node(script, app_declarations(*prefixes), ", ".join(names), tz=tz)


CORE_PREFIXES = ("const tr=", "const trText=", "const formatAge=", "function heldValueAge(",
                 "function deviceDateText(", "const decimalText=")
CORE_NAMES = ("formatAge", "heldValueAge", "deviceDateText", "decimalText")

# .toFixed( stays only where the exact dot is the point (D9 ratchet, R-9 Q6).
EXACT_OR_NOT_TEXT = {  # permanent; (file, declaration): (count, reason)
    ("src/10-core.js", "function coordText("): (1, "exact coordinate string; screen wraps it in decimalText, export/copy keep the dot (R-9)"),
    ("src/25-fix-gate.js", "function gateLimitFormat("): (1, "exact limit string; displays wrap it in decimalText"),
    ("src/55-notices.js", "function positionText("): (3, "exact legacy lat/lon and height; screen wraps it in decimalText (R-9)"),
    ("src/65-map.js", "function pointShapePath("): (2, "SVG path data"),
    ("src/65-map.js", "function mapSvg("): (1, "point de-duplication key"),
    ("src/66-imagery.js", "function imageryWmsUrl("): (1, "WMS BBOX request parameter")}
PENDING = {}  # removed by the owner lane when it switches the call site (#112 L1b B1 removed fixedText)


def to_fixed_findings(sources, allowed):
    """Every declaration whose toFixed count differs from the reviewed map, and every stale entry.

    Lexed tokens, not text: `.toFixed (3)`, `?.toFixed(` and `["toFixed"]` count as well."""
    counts = {}
    for path, source in sources.items():
        lexed, spans = Source(source), top_level_spans(source)
        for index, token in enumerate(lexed.tokens):
            if token.kind == "name" and token.text == "toFixed" and lexed.is_member(index) or \
                    token.kind == "str" and token.text[1:-1] == "toFixed":
                key = (path, owner(spans, token.start))
                counts[key] = counts.get(key, 0) + 1
    findings = ["%s %s: %d .toFixed( calls, reviewed %d" % (path, head, count, allowed.get((path, head), (0,))[0])
                for (path, head), count in sorted(counts.items()) if allowed.get((path, head), (0,))[0] != count]
    findings += ["%s %s: stale entry, no .toFixed( left" % key for key in sorted(allowed) if key not in counts]
    return findings


# Names that mark a live value: registry and accuracy readers, accuracy, position and stakeout guidance fields, and
# the fields of a hold entry read as members (entry.value, entry.ageMs, entry.origin).
LIVE_NAMES = {"holdLiveMetrics", "holdValue", "liveAccuracyNow", "displayAccuracy", "currentAccuracy",
              "previousAccuracy", "receiver_accuracy", "previous_receiver_accuracy", "horizontal_sigma_m",
              "altitude_sigma_m", "gst_h_sigma_m", "gst_v_sigma_m", "hdop", "coordText", "fixLonLat",
              "guidance", "dn_m", "de_m", "stakeDistance"}
ENTRY_MEMBERS = {"value", "ageMs", "origin", "held"}
DATA_KEYS = {"value", "state", "note", "held"}


def metric_calls(lexed, spans):
    """(open, close, positional) token indexes of each kit metric call: x.metric(...), or .update(...) on a receiver
    named like a metric or inside a declaration that creates kit metrics (fields[key].update in a metric table)."""
    tokens, calls, creators = lexed.tokens, [], set()
    for index, token in enumerate(tokens[:-1]):
        if token.kind == "name" and token.text == "metric" and lexed.is_member(index) and tokens[index + 1].text == "(":
            creators.add(owner(spans, token.start))
    for index, token in enumerate(tokens[:-1]):
        if token.kind != "name" or tokens[index + 1].text != "(" or not lexed.is_member(index):
            continue
        receiver = tokens[index - 2] if index > 1 else None
        if token.text == "metric" or token.text == "update" and (
                receiver is not None and receiver.kind == "name" and "metric" in receiver.text.lower()
                or owner(spans, token.start) in creators):
            close = lexed.partner[index + 1]
            depth = tokens[index + 1].depth + 1
            positional = token.text == "metric" and any(
                tokens[i].text == "," and tokens[i].depth == depth for i in range(index + 2, close))
            calls.append((index + 1, close, positional))
    return calls


def touches_live(lexed, first, last):
    for index in range(first, last + 1):
        token = lexed.tokens[index]
        if token.kind == "name" and (token.text in LIVE_NAMES or lexed.is_member(index) and token.text in ENTRY_MEMBERS):
            return True
        if token.kind == "str" and token.text[1:-1] in LIVE_NAMES:
            return True
    return False


def consumer_findings(sources, allowed):
    """R-23: every kit metric call that carries a live value spreads ...liveMetricModel( in its own arguments.

    Token based and per call: a call carries data when its arguments set value, state, note or held (quoted keys
    too); it is live when its arguments touch a live name or entry member, its declaration touches a live name at all,
    or it sets state or held on a metric that elsewhere takes the model. A call with the spread may not set state,
    held or note beside it."""
    findings, matched = [], set()
    for path, source in sources.items():
        lexed, spans = Source(source), top_level_spans(source)
        tokens = lexed.tokens
        for index, token in enumerate(tokens[:-1]):
            if (token.kind == "name" and token.text == "held" or token.kind == "str" and token.text[1:-1] == "held") \
                    and tokens[index + 1].text == ":" and index and tokens[index - 1].text in ("{", ","):
                findings.append("%s: object key held: (only the liveMetricModel spread sets it)" % path)
        declarations = {}
        for head, begin, end in spans:
            inside = [i for i, token in enumerate(tokens) if begin <= token.start < end]
            if inside:
                declarations[head] = touches_live(lexed, inside[0], inside[-1])
        calls, live_metrics = metric_calls(lexed, spans), set()

        def spreads(first, last):
            return any(tokens[i].text == "..." and tokens[i + 1].text == "liveMetricModel" and tokens[i + 2].text == "("
                       for i in range(first + 1, last - 2))

        def receiver(first):
            # m.update( -> m; const m=ui.metric( -> m
            if tokens[first - 1].text == "update":
                return tokens[first - 3].text
            return tokens[first - 5].text if first >= 5 and tokens[first - 4].text == "=" else None

        for first, last, _ in calls:
            if spreads(first, last):
                live_metrics.add(receiver(first))
        # Any later update( on a metric that takes the model elsewhere is a metric call as well.
        known = {first for first, _, _ in calls}
        calls += [(index + 1, lexed.partner[index + 1], False) for index, token in enumerate(tokens[:-1])
                  if token.kind == "name" and token.text == "update" and tokens[index + 1].text == "("
                  and lexed.is_member(index) and tokens[index - 2].text in live_metrics and index + 1 not in known]
        for first, last, positional in calls:
            head = owner(spans, tokens[first].start)
            # Object keys, quoted or not, at any depth of the call's arguments.
            keys = {tokens[i].text.strip("\"'") for i in range(first + 1, last)
                    if tokens[i].kind in ("name", "str") and tokens[i + 1].text in (":", ",", "}")
                    and tokens[i - 1].text in ("{", ",") and (tokens[i].kind == "name" or tokens[i + 1].text == ":")}
            if spreads(first, last):
                # The model spread is the last word on state/held/note: no such key and no later spread beside it.
                model = next(i for i in range(first + 1, last - 2)
                             if tokens[i].text == "..." and tokens[i + 1].text == "liveMetricModel")
                later = any(tokens[i].text == "..." and lexed.parent[i] == lexed.parent[model]
                            for i in range(model + 1, last))
                if keys & {"state", "held", "note"} or later:
                    findings.append("%s %s: live metric overrides ...liveMetricModel(" % (path, head))
                continue
            live = touches_live(lexed, first, last) or declarations.get(head) or \
                receiver(first) in live_metrics and keys & {"state", "held"}
            if not (positional or keys & DATA_KEYS) or not live:
                continue
            matched.add((path, head))
            if (path, head) not in allowed:
                findings.append("%s %s: live metric without ...liveMetricModel(" % (path, head))
    findings += ["%s %s: stale allow-list entry" % key for key in sorted(allowed) if key not in matched]
    return sorted(findings)


@unittest.skipIf(NODE is None, "node is unavailable")
class LanguageDefaultTests(unittest.TestCase):
    def test_default_language_is_german_unless_the_browser_prefers_english(self):
        cases = [  # (stored, navigator.language or None, expected)
            (None, "en-US", "en"), (None, "EN-gb", "en"), (None, "en", "en"),
            (None, "de-DE", "de"), (None, "pt-PT", "de"), (None, "fr", "de"),
            (None, None, "en"),        # no navigator (Node): stays English
            (None, "", "en"),          # empty language: stays English
            ("en", "de-DE", "en"), ("de", "en-US", "de"), ("xx", "en-US", "en"), ("xx", "nl-NL", "de")]
        script = ("const language=%s;delete globalThis.navigator;"
                  "if(language!==null)Object.defineProperty(globalThis,'navigator',{value:{language}});"
                  "globalThis.localStorage={getItem:()=>%s,setItem(){}};"
                  "console.log(JSON.stringify(require('./i18n.js').getLanguage()));")
        for stored, language, expected in cases:
            with self.subTest(stored=stored, language=language):
                code = script % (json.dumps(language), json.dumps(stored))
                self.assertEqual(node(code), expected)


I18N_RUN = "const i=require('./i18n.js');const out={};"


@unittest.skipIf(NODE is None, "node is unavailable")
class DateFormatTests(unittest.TestCase):
    def test_format_date_is_short_and_locale_dependent(self):
        script = I18N_RUN + (
            "const values=[new Date('2026-11-09T12:00:00Z'),new Date(Date.UTC(2026,0,5,0,0,0)),'x',NaN];"
            "for(const language of ['en','de']){i.setLanguage(language);out[language]=values.map(i.formatDate);}"
            "console.log(JSON.stringify(out));")
        out = node(script)
        self.assertEqual(out["en"], ["2026-11-09", "2026-01-05", "\u2014", "\u2014"])
        self.assertEqual(out["de"], ["09.11.2026", "05.01.2026", "\u2014", "\u2014"])

    def test_format_date_uses_the_browser_time_zone(self):
        script = I18N_RUN + ("i.setLanguage('de');"
                             "console.log(JSON.stringify(i.formatDate(new Date('2026-11-09T12:00:00Z'))));")
        self.assertEqual(node(script, tz="Pacific/Kiritimati"), "10.11.2026")

    def test_format_date_time_joins_date_and_time(self):
        script = I18N_RUN + (
            "const d=new Date('2026-08-25T17:04:05Z');"
            "for(const language of ['en','de']){i.setLanguage(language);out[language]=i.formatDateTime(d);}"
            "i.setLanguage('de');out.invalid=[i.formatDateTime('x'),i.formatDateTime(NaN)];"
            "console.log(JSON.stringify(out));")
        out = node(script)
        self.assertEqual(out["de"], "25.08.2026 17:04:05")
        self.assertTrue(out["en"].startswith("2026-08-25 "), out["en"])
        self.assertTrue(out["en"].endswith("PM"), out["en"])
        self.assertEqual(out["invalid"], ["\u2014", "\u2014"])

    def test_format_keys_exist_in_both_languages_with_their_placeholders(self):
        script = I18N_RUN + ("const d=i.dictionaries;const pick=l=>Object.fromEntries(Object.keys(d[l])"
                             ".filter(k=>k.startsWith('format.')).map(k=>[k,d[l][k]]));"
                             "console.log(JSON.stringify({en:pick('en'),de:pick('de')}));")
        out = node(script)
        keys = ["format.age_s", "format.age_min", "format.age_h", "format.held", "format.held_gst"]
        for language in ("en", "de"):
            self.assertEqual(sorted(out[language]), sorted(keys), language)
            for key in ("format.age_s", "format.age_min", "format.age_h"):
                self.assertIn("{n}", out[language][key])
            self.assertIn("{age}", out[language]["format.held"])
            self.assertNotIn("{", out[language]["format.held_gst"])
        self.assertEqual(out["en"]["format.held_gst"], "previous \u00b7 waiting for GST")
        # The German word for "previous" is pinned by i18n/15-format.js (English-only test sources).
        previous = out["de"]["format.held"].split(" \u00b7 ")[0]
        self.assertTrue(previous.isalpha() and previous != "previous", previous)
        self.assertEqual(out["de"]["format.held"], previous + " \u00b7 {age}")
        self.assertEqual(out["de"]["format.held_gst"], previous + " \u00b7 wartet auf GST")


@unittest.skipIf(NODE is None, "node is unavailable")
class CoreFormatTests(unittest.TestCase):
    def test_format_age_is_relative_in_whole_units(self):
        out = run_app("const ages=[0,999,59999,60000,3599999,3600000,90000000,null,-1,NaN,undefined,Infinity];"
                      "for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]=ages.map(a=>g.formatAge(a));}",
                      CORE_PREFIXES, CORE_NAMES)
        self.assertEqual(out["en"], ["0 s ago", "0 s ago", "59 s ago", "1 min ago", "59 min ago", "1 h ago",
                                     "25 h ago", "", "", "", "", ""])
        self.assertEqual(out["de"], ["vor 0 s", "vor 0 s", "vor 59 s", "vor 1 min", "vor 59 min", "vor 1 h",
                                     "vor 25 h", "", "", "", "", ""])

    def test_held_value_age_is_the_finished_note_for_held_metrics(self):
        out = run_app("const ages=[0,1,59999,3600000,null,NaN,-1];"
                      "for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]={age:g.heldValueAge(12500),"
                      "gst:g.heldValueAge(12500,{pendingGst:true}),zero:g.heldValueAge(0),"
                      "all:ages.map(a=>g.heldValueAge(a)),again:g.heldValueAge(12500)};}"
                      "out.previous=RtkI18n.dictionaries.de['format.held'].split(' \u00b7 ')[0];",
                      CORE_PREFIXES, CORE_NAMES)
        self.assertEqual(out["en"]["age"], "previous \u00b7 12 s ago")
        self.assertEqual(out["en"]["gst"], "previous \u00b7 waiting for GST")
        previous = out["previous"] + " \u00b7 "
        self.assertEqual(out["de"]["age"], previous + "vor 12 s")
        self.assertEqual(out["de"]["gst"], previous + "wartet auf GST")
        self.assertEqual(out["de"]["zero"], previous + "vor 0 s")
        for language in ("en", "de"):
            self.assertNotIn("", out[language]["all"])
            self.assertEqual(out[language]["again"], out[language]["age"])
        self.assertEqual(out["de"]["all"][4:], [previous + "vor 0 s"] * 3)
        line = app_declarations("function heldValueAge(")
        for impure in ("setTimeout", "setInterval", "Date.now", "performance.now", "new Date"):
            self.assertNotIn(impure, line)

    def test_device_date_text_uses_the_local_short_date(self):
        body = ("const sec=Date.UTC(2026,10,9,12)/1000-946684800;const bad=[0,-5,NaN,null,'12',undefined];"
                "for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]=[g.deviceDateText(sec),...bad.map(g.deviceDateText)];}"
                "RtkI18n.setLanguage('de');out.late=g.deviceDateText(Date.UTC(2026,10,9,23,30)/1000-946684800);"
                "delete globalThis.RtkI18n;out.fallback=g.deviceDateText(Date.UTC(2026,10,9,23,30)/1000-946684800);")
        utc = run_app(body, CORE_PREFIXES, CORE_NAMES)
        self.assertEqual(utc["en"], ["2026-11-09"] + ["\u2014"] * 6)
        self.assertEqual(utc["de"], ["09.11.2026"] + ["\u2014"] * 6)
        self.assertEqual(utc["late"], "09.11.2026")
        self.assertEqual(utc["fallback"], "2026-11-09")
        # UTC+14: 23:30 UTC is already the next local day, with and without i18n (local getters, never ISO/UTC).
        east = run_app(body, CORE_PREFIXES, CORE_NAMES, tz="Pacific/Kiritimati")
        self.assertEqual(east["de"][0], "10.11.2026")
        self.assertEqual(east["late"], "10.11.2026")
        self.assertEqual(east["fallback"], "2026-11-10")

    def test_decimal_text_changes_only_the_decimal_mark(self):
        out = run_app("const texts=['50.12345678','147.100 m','-1.234 m','H \u2264 0.035 m \u00b7 HDOP \u2264 1.5',"
                      "'\u226510 sat','V16.0.1',null];"
                      "for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]=texts.map(g.decimalText);}",
                      CORE_PREFIXES, CORE_NAMES)
        self.assertEqual(out["de"], ["50,12345678", "147,100 m", "-1,234 m", "H \u2264 0,035 m \u00b7 HDOP \u2264 1,5",
                                     "\u226510 sat", "V16,0,1", "\u2014"])
        self.assertEqual(out["en"], ["50.12345678", "147.100 m", "-1.234 m", "H \u2264 0.035 m \u00b7 HDOP \u2264 1.5",
                                     "\u226510 sat", "V16.0.1", "\u2014"])
        invalid = run_app("const texts=[NaN,Infinity,-Infinity,undefined,'NaN','Infinity m','-Infinity','NaN.NaN m'];"
                          "for(const l of ['en','de']){RtkI18n.setLanguage(l);out[l]=texts.map(g.decimalText);}",
                          CORE_PREFIXES, CORE_NAMES)
        self.assertEqual(invalid, {"en": ["\u2014"] * 8, "de": ["\u2014"] * 8})


class BundleCommentTests(unittest.TestCase):
    def test_core_comment_lines_are_stripped_from_the_bundle(self):
        # push.py strips full-line comments only from a source without a division inside ${...};
        # src/10-core.js stays strippable, so its comments (the D9/D12 helper notes) cost no bundle bytes.
        source = read("src/10-core.js").encode()
        self.assertTrue(push.strip_js_comment_lines(source, "src/10-core.js") != source, "src/10-core.js keeps its comments")
        self.assertNotIn("// Deprecated (D9)", APP_JS)


class PresentationGuardTests(unittest.TestCase):
    LOCALE_FORMATTERS = ("fmt(", "decimalText(", "formatDate", "formatDateTime", "deviceDateText(", "formatAge(",
                         "toLocale")

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_export_never_uses_locale_decimals(self):
        out = run_app("RtkI18n.setLanguage('de');out.values=[g.e8Text(5012345678),g.coordText(null,50.1),"
                      "g.mmText(-1234),g.gateLimitFormat(0.035,2),JSON.stringify({x:1.5})];",
                      CORE_PREFIXES + ("function e8Text(", "function coordText(", "function mmText(",
                                       "function gateLimitFormat("),
                      CORE_NAMES + ("e8Text", "coordText", "mmText", "gateLimitFormat"))
        self.assertEqual(out["values"], ["50.12345678", "50.1000000", "-1.234 m", "0.035", '{"x":1.5}'])
        sources = src_sources()
        paths = {"projectExportFormats": block(sources["src/68-export-flow.js"], "function projectExportFormats("),
                 "diagDownload": block(sources["src/86-diagnostics.js"], "async function diagDownload("),
                 "archive download": next(line for line in sources["src/60-projects.js"].split("\n")
                                          if "format=archive&archive_id=" in line)}
        copies = [argument for source in sources.values()
                  for argument in call_arguments(source, "navigator.clipboard.writeText(")]
        self.assertTrue(copies, "no clipboard copy found; the guard would be empty")
        paths.update(("copy %d" % index, argument) for index, argument in enumerate(copies))
        for name, text in paths.items():
            for formatter in self.LOCALE_FORMATTERS:
                self.assertFalse(formatter in text, "%s uses %s" % (name, formatter))

    def test_export_bytes_keep_decimal_points_and_utc_dates(self):
        payload = export_case.mixed_export_payload()
        payload["projects"][0]["points"].append(export_case._point(3, [1000600123, 4000600456, -1234]))
        with tempfile.TemporaryDirectory(prefix="esp-rtk-format-export-") as directory:
            tracker = export_case.build(directory, payload)
            try:
                with export_case.fixed_clock():
                    geojson = "".join(tracker.iter_geojson(export_case.PROJECT_ID))
                    table = tracker.csv(export_case.PROJECT_ID)
            finally:
                export_case.close(tracker)
        iso = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        rows = list(csv.reader(io.StringIO(table)))
        header, body = rows[0], rows[1:]
        self.assertEqual(len(body), 3)
        self.assertEqual({len(row) for row in rows}, {len(header)})
        numeric = ["longitude", "latitude", "altitude_msl_m", "altitude_ellipsoid_m", "geoid_separation_m",
                   "antenna_height_m", "ground_height_msl_m", "hdop", "correction_age_sec"] + \
            [name for name in header if "sigma" in name or "deviation" in name]
        for row in body:
            cells = dict(zip(header, row))
            for name in numeric:
                if cells[name]:
                    self.assertNotIn(",", cells[name], name)
                    float(cells[name])
            self.assertRegex(cells["recorded_at_utc"], iso)
        self.assertIn("-1.234", [dict(zip(header, row))["altitude_msl_m"] for row in body])
        self.assertIn("10.00600123", [dict(zip(header, row))["longitude"] for row in body])
        document = json.loads(geojson)
        points = [feature for feature in document["features"] if (feature["geometry"] or {}).get("type") == "Point"]
        self.assertLessEqual({"synthetic-point-1", "synthetic-point-2", "synthetic-point-3"},
                             {feature["id"] for feature in points})
        for feature in points:
            self.assertTrue(all(type(value) is float for value in feature["geometry"]["coordinates"]))
        raw = re.findall(r'"type":"Point","coordinates":\[([^\]]*)\]', geojson)
        self.assertEqual(len(raw), len(points))
        for text in raw:
            for number in text.split(","):
                self.assertRegex(number, r"^-?\d+\.\d+$")
        self.assertIn("10.00600123,40.00600456,-1.234", raw)

        def utc_values(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key.endswith("_utc") and item is not None:
                        yield key, item
                    yield from utc_values(item)
            elif isinstance(value, list):
                for item in value:
                    yield from utc_values(item)
        found = list(utc_values(document))
        self.assertTrue(found)
        for key, text in found:
            self.assertRegex(text, iso, key)
        exporter = read("tracking/exports.py")
        self.assertNotIn("rtk-language", exporter)
        self.assertNotIn("lang", exporter)

    def test_presentation_numbers_use_the_locale_formatter(self):
        self.assertEqual(to_fixed_findings(src_sources(), {**EXACT_OR_NOT_TEXT, **PENDING}), [])

    def test_ratchet_rejects_an_extra_call_inside_an_allowed_declaration(self):
        """Spaced, optional and literal-bracket calls count. Computed access such as x["to"+"Fixed"](3) is deliberate
        obfuscation and outside the threat model of docs/internal/ux/pin-rewrite.md (review covers it)."""
        sources = src_sources()
        allowed = {**EXACT_OR_NOT_TEXT, **PENDING}
        notices = sources["src/55-notices.js"]
        self.assertEqual(to_fixed_findings({"src/55-notices.js": notices},
                                           {k: v for k, v in allowed.items() if k[0] == "src/55-notices.js"}), [])
        head = "function positionText("
        start = notices.index("\n" + head) + 1
        mutated = notices[:start] + notices[start:].replace(".toFixed(", ".toFixed(2)+(0).toFixed(", 1)
        findings = to_fixed_findings({"src/55-notices.js": mutated},
                                     {k: v for k, v in allowed.items() if k[0] == "src/55-notices.js"})
        self.assertEqual(findings, ["src/55-notices.js function positionText(: 4 .toFixed( calls, reviewed 3"])
        spaced = notices[:start] + notices[start:].replace(".toFixed(", ".toFixed(2)+(0).toFixed (", 1)
        self.assertEqual(to_fixed_findings({"src/55-notices.js": spaced},
                                           {k: v for k, v in allowed.items() if k[0] == "src/55-notices.js"}),
                         ["src/55-notices.js function positionText(: 4 .toFixed( calls, reviewed 3"])

    def test_relative_ages_stay_out_of_list_and_detail_sources(self):
        sources = src_sources()
        for path in ("src/60-projects.js", "src/68-export-flow.js", "src/70-project-detail.js",
                     "src/84-maintenance.js", "src/87-changelog.js"):
            self.assertIn(path, sources)
            self.assertFalse("formatAge(" in sources[path], "%s shows a relative age" % path)



STAKEOUT_PREFIXES = ("const STAKEOUT_POLL_MS=", "function stakeoutFrame(", "function stakeoutLiveDelta(")
HOLD_DECLARATIONS = ("FIX_STALE_AFTER_MS", "liveHold", "holdEpoch", "liveHoldClean", "liveHoldReset", "holdValue",
                     "liveAccuracyNow", "holdLiveMetrics", "liveMetricModel")
# R-63: the pill shares the one freshness decision (fixFreshness) and with it the stale threshold, never a held value.
PILL_SHARED = {"FIX_STALE_AFTER_MS"}

# Synthetic live frames: fr(seq, extra) is an RTK fixed epoch with its own GST unless extra replaces fields.
FRAMES = r"""
const fr = (seq, extra, live) => Object.assign({
  current_fix: Object.assign({qual: 4, fix_seq: seq, fix_age_ms: 0, stale: false, utc: "U" + seq, sats: 20,
    hdop: 0.6, correction_age_sec: 1, lat_e8: 5000000000, lon_e8: 800000000, lat: 50, lon: 8, alt: 100,
    receiver_accuracy: {horizontal_sigma_m: 0.01, altitude_sigma_m: 0.02}}, extra || {}),
  current_quality: {accepted: true, reasons: [], limits}, system: {boot_id: "boot"},
  rtcm: {epoch_age_sec: 1, arrival_age_sec: 0.2, stale: false}, network: {ntrip_state: "streaming"}}, live || {});
const answer = (live, t) => { g.noteLiveAnswer(live, t); return live; };
const pick = entry => ({origin: entry.origin, value: entry.value, ageMs: entry.ageMs});
const STAKE = {source: "stakeout"}, LIVE = {source: "live"};
const PREVIOUS = {horizontal_sigma_m: 0.01, altitude_sigma_m: 0.02, utc: "U1", age_ms: 900};
const packet = (seq, extra) => Object.assign({fix_seq: seq, fix_rev: 1, fix_age_ms: 0, stale: false,
  position: {lat_e8: 5000000000, lon_e8: 800000000, alt_mm: 100000, qual: 4, fix_status_text: "RTK_FIXED", sats: 20,
    hdop: 0.6, correction_age_sec: 1, gst_h_sigma_m: 0.01, gst_v_sigma_m: 0.02},
  corrections: {rtcm_age_sec: 1, ntrip_state: "streaming"}, gate: {accepted: true, reasons: []},
  guidance: {state: "guiding"}}, extra || {});
"""


def run_hold(body, prefixes=()):
    exports = HOLD_EXPORTS + (("stakeoutFrame", "stakeoutLiveDelta") if prefixes else ())
    return run_gate_node(FRAMES + body, HOLD_PREFIXES + tuple(prefixes), exports)


def top_level_index(source):
    """{name: (first, last token)} of every top-level declaration of a lexed Source.

    app.js wraps the sources in one arrow function body: its depth is the depth of the first declaration."""
    index, tokens, i = {}, source.tokens, 0
    depth = next(token.depth for token in tokens if token.text in ("const", "let", "function"))
    while i < len(tokens):
        token = tokens[i]
        if token.depth == depth and token.kind == "name" and token.text in ("function", "async", "const", "let", "class") \
                and not source.is_member(i) and (token.text != "async" or source.text_at(i + 1) == "function"):
            end = source.construct_end(i, len(tokens), depth, "statement")
            for name in source.construct_names(i, end):
                index[name] = (i, end)
            i = end + 1
        else:
            i += 1
    return index


APP_SOURCE = []


def declaration_closure(roots, stubs=()):
    """(names, code) of the app.js top-level declarations roots reach, transitively, without the stubs.

    Quoted strings are separate tokens and never count as references; template code inside ${...} does."""
    if not APP_SOURCE:
        source = Source(APP_JS)
        APP_SOURCE.append((source, top_level_index(source)))
    source, index = APP_SOURCE[0]
    wanted, queue = set(), list(roots)
    while queue:
        name = queue.pop()
        if name in wanted or name in stubs:
            continue
        if name not in index:
            raise AssertionError("%s is no top-level declaration of app.js" % name)
        wanted.add(name)
        first, last = index[name]
        queue.extend(source.tokens[j].text for j in range(first, last + 1)
                     if source.tokens[j].kind == "name" and source.tokens[j].text in index and not source.is_member(j))
    spans = sorted({index[name] for name in wanted})
    names = {name for name, span in index.items() if span in spans}
    code = "\n".join(source.text[source.tokens[first].start:source.tokens[last].end] for first, last in spans)
    return names, code


PILL_STUBS = ("$", "connectionState", "currentRoute", "localText", "tr", "text", "connectionBanner")
POINT_STUBS = ("api", "applyTrackingMutation", "reactivationRun")
PILL_NAMES = {"updateGlobalStatus", "fmt", "formatClock", "quantity", "fixLabel", "fixIsStale", "fixIsUsable",
              "ingestFreshness", "staleSinceSeq", "liveAt", "liveSince", "freshnessUptime", "noteLiveAnswer", "liveView",
              "liveLinkState", "liveAgeMs", "LIVE_DELAYED_MS", "LIVE_LOST_MS", "livePollIntervalMs", "MEASURE_ROUTE",
              "pillGate", "pillState", "LINK_SYMBOL", "gateRows", "GATE_ROW_IDS", "GATE_REASON_ROW", "gateReasonText",
              "gstStateText", "requiredFixName", "staleText", "correctionLinkState", "RTCM_EPOCH_WARN_SEC",
              "correctionsCause", "wifiErrorText", "ntripErrorText", "displayAccuracy", "currentAccuracy",
              "previousAccuracy", "previousAccuracyExplicit", "ACCURACY_PREVIOUS_LATE_MS", "accuracyValue",
              "routeStartupLabel"}

# A harness module: test clock, header pill element and the stubbed globals, then the declarations.
HARNESS = r"""
const clock = {now: 0};
const performance = {now: () => clock.now};
const localText = value => value == null ? "" : String(value);
const tr = (key, fallback, values) => String(fallback).replace(/\{(\w+)\}/g, (m, n) => values && n in values ? String(values[n]) : m);
const text = value => ({textContent: localText(value)});
let connectionState = {label: "Connected", state: "ok"};
const connectionBanner = () => {};
const currentRoute = () => ({path: "measure"});
const part = () => ({textContent: "", dataset: {}});
const parts = {b: part(), span: part(), small: part()};
const target = {className: "", dataset: {}, title: "", attrs: {}, querySelector: selector => parts[selector] || (parts[selector] = part()),
  setAttribute(name, value) { this.attrs[name] = String(value); }};
const $ = id => id === "live-state" ? target : null;
const snap = () => JSON.stringify({className: target.className, link: target.dataset.link, label: parts.b.textContent,
  gate: parts.b.dataset.gate, symbol: parts.span.textContent, detail: [".pill-word", ".pill-value", ".pill-more"].map(name => (parts[name] || {}).textContent).join(""), title: target.title,
  aria: target.attrs["aria-label"]});
const posts = [];
const api = {post: async (path, payload) => { posts.push(JSON.stringify([path, payload])); return {id: "p"}; },
  write: async () => { throw new Error("unexpected write"); }};
const applyTrackingMutation = result => result;
let reactivationRun = null;
"""


HARNESS_NAMES = PILL_STUBS + POINT_STUBS


def run_closure(roots, body):
    """Node run: make() returns a fresh module (harness + closure of roots); the async body fills `out`."""
    names, code = declaration_closure(roots, HARNESS_NAMES)
    exports = ", ".join(sorted({name for name in names if name in set(roots) | {"liveHold", "noteLiveAnswer"}}
                               | {"clock", "snap", "posts"}))
    script = ("globalThis.RtkI18n=require(process.cwd()+'/i18n.js');"
              "const make=()=>new Function('\"use strict\";'+process.argv[1]+'\\n'+process.argv[2]+"
              "'\\nreturn {'+process.argv[3]+'};')();"
              "const limits={fix_quality:'RTK_FIXED',min_satellites:10,max_hdop:1.5,max_correction_age_sec:5,"
              "max_gst_horizontal_sigma_m:0.035,max_gst_vertical_sigma_m:0.04,max_horizontal_spread_m:0.03};"
              "const out={};(async()=>{" + FRAMES.replace("g.noteLiveAnswer", "m.noteLiveAnswer").replace(
                  "const answer = (live, t)", "const answer = (m, live, t)") + body +
              "\n})().then(()=>console.log(JSON.stringify(out)),e=>{console.error(e);process.exit(1);});")
    return node(script, HARNESS, code, exports)


@unittest.skipIf(NODE is None, "node is unavailable")
class HeldValueTests(unittest.TestCase):
    def test_held_metric_keeps_value_and_age_and_never_turns_ok(self):
        out = run_hold(r"""
out.a = g.holdValue("h", .012, {seq: 1, boot: "b", now: 1000});
out.b = g.holdValue("h", null, {seq: 2, boot: "b", now: 13500});
RtkI18n.setLanguage("en");
out.en = g.liveMetricModel(out.b, "ok"); out.value = g.fmt(out.b.value, 3);
RtkI18n.setLanguage("de");
out.de = g.liveMetricModel(out.b, "ok"); out.deGst = g.liveMetricModel(out.b, "ok", {pendingGst: true});
out.previous = dict.de["format.held"].split(" · ")[0];
RtkI18n.setLanguage("en");
out.current = g.liveMetricModel(out.a, "warn");
g.liveHoldReset();
out.never = g.holdValue("v", null, {now: 5}); out.neverModel = g.liveMetricModel(out.never, "ok");
out.unknownKey = [g.holdValue("x", 1, {now: 0}).origin, g.liveHold.has("x")];
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["a"], {"value": 0.012, "ageMs": 0, "origin": "current"})
        self.assertEqual(out["b"], {"value": 0.012, "ageMs": 12500, "origin": "held"})
        self.assertEqual(out["en"], {"held": True, "note": "previous · 12 s ago", "state": "stale"})
        self.assertEqual(out["value"], "0.012")
        self.assertEqual(out["de"]["note"], out["previous"] + " · vor 12 s")
        self.assertEqual(out["deGst"]["note"], out["previous"] + " · wartet auf GST")
        self.assertEqual(out["current"], {"held": False, "note": "", "state": "warn"})
        self.assertEqual(out["never"], {"value": None, "ageMs": None, "origin": "unknown"})
        self.assertEqual(out["neverModel"], {"held": False, "note": "", "state": "na"})
        self.assertEqual(out["unknownKey"], ["unknown", False])

    def test_no_empty_or_green_flash_until_new_value(self):
        out = run_hold(r"""
const steps = [];
let known = false;
const rec = (name, live, t, lost) => {
  const m = g.holdLiveMetrics(live, t, lost, LIVE), quality = g.metricStates(g.gateRows(live), false).horizontal,
    model = g.liveMetricModel(m.h, quality, {pendingGst: live.current_fix.pending_gst === true});
  if (m.h.value != null) known = true;
  if (known && (m.h.value == null || m.h.value === "—")) failures.push(name + ": empty after a known value");
  if (model.held && model.state !== "stale") failures.push(name + ": held but " + model.state);
  if (model.state === "ok" && model.held) failures.push(name + ": held and ok");
  steps.push(Object.assign(pick(m.h), {name, state: model.state,
    others: ["v", "corr", "sats"].map(key => m[key].origin)}));
};
const pending = fr(2, {pending_gst: true, receiver_accuracy: undefined, previous_receiver_accuracy: PREVIOUS});
rec("t0", answer(fr(1), 0), 0);
rec("t1000", answer(pending, 1000), 1000);
rec("t1400", pending, 1400);
rec("t1600", pending, 1600);
rec("t1700", answer(fr(2, {receiver_accuracy: {horizontal_sigma_m: .02, altitude_sigma_m: .03}}), 1700), 1700);
const none = answer(fr(3, {receiver_accuracy: undefined}), 3000);
rec("t3000", none, 3000);
rec("t13000", none, 13000, true);
rec("t13500", answer(fr(4, {receiver_accuracy: {horizontal_sigma_m: .03, altitude_sigma_m: .04}}), 13500), 13500);
g.liveHoldReset(); known = false;
rec("plain0", answer(fr(1), 20000), 20000);
rec("plain1000", answer(fr(2, {receiver_accuracy: undefined, previous_receiver_accuracy: PREVIOUS}), 21000), 21000);
out.steps = steps; out.keys = Object.keys(g.holdLiveMetrics(none, 3000, false, LIVE));
g.liveHoldReset();
const withCapacity = answer(fr(1, {}, {capacity: {writable: true, points_left: 10}, active_project: {id: "p1"}}), 30000);
out.capacity = [500, 900].map(dt => pick(g.holdLiveMetrics(withCapacity, 30000 + dt, false, LIVE).capacity));
out.capacity.push(pick(g.holdLiveMetrics(withCapacity, 42000, true, LIVE).capacity));
""")
        self.assertEqual(out["failures"], [])
        held3 = ["held"] * 3
        expected = [  # name, origin, value, ageMs, state
            ("t0", "current", .01, 0, "ok"), ("t1000", "current", .01, 900, "ok"),
            ("t1400", "current", .01, 1300, "ok"), ("t1600", "held", .01, 1500, "stale"),
            ("t1700", "current", .02, 700, "ok"), ("t3000", "held", .02, 2000, "stale"),
            ("t13000", "held", .02, 12000, "stale"), ("t13500", "current", .03, 0, "ok"),
            ("plain0", "current", .01, 0, "ok"), ("plain1000", "held", .01, 1000, "stale")]
        self.assertEqual([(step["name"], step["origin"], step["value"], step["ageMs"], step["state"])
                          for step in out["steps"]], expected)
        self.assertEqual(out["steps"][6]["others"], held3)
        self.assertEqual(out["steps"][7]["others"], ["current"] * 3)
        # Plan cut 2 (review round 3, budget): HDOP and position are not part of holdLiveMetrics.
        self.assertEqual(sorted(out["keys"]), ["capacity", "corr", "h", "sats", "v"])
        self.assertEqual(out["capacity"], [{"origin": "current", "value": {"writable": True, "points_left": 10},
                                            "ageMs": 500},
                                           {"origin": "current", "value": {"writable": True, "points_left": 10},
                                            "ageMs": 900},
                                           {"origin": "held", "value": {"writable": True, "points_left": 10},
                                            "ageMs": 12000}])

    def test_hold_resets_on_boot_or_scope_change_and_ignores_reordered_frames(self):
        out = run_hold(r"""
g.holdValue("sats", 20, {seq: 5, now: 0});
out.reordered = g.holdValue("sats", 99, {seq: 4, now: 100});
out.stored = [g.liveHold.get("sats").value, g.liveHold.get("sats").seq];
out.repaint = [g.holdValue("hdop", .6, {seq: 1, observedAt: 0, now: 0}), g.holdValue("hdop", .6, {seq: 1, observedAt: 0, now: 5000})];
g.holdValue("h", .01, {seq: 9, boot: "a", now: 0});
out.reboot = g.holdValue("h", .05, {seq: 1, boot: "b", now: 10});
out.rebootStored = [g.liveHold.get("h").boot, g.liveHold.get("h").seq];
g.holdValue("v", .01, {seq: 9, boot: "a", now: 0});
out.nullNew = g.holdValue("v", .05, {seq: 1, boot: null, now: 10});
g.holdValue("corr", 1, {seq: 9, boot: null, now: 0});
out.nullOld = g.holdValue("corr", 2, {seq: 1, boot: "a", now: 10});
g.holdValue("stakeDistance", 12.5, {scope: "t1", now: 0});
out.target = g.holdValue("stakeDistance", null, {scope: "t2", now: 10});
out.targetKept = g.liveHold.has("stakeDistance");
g.liveHoldReset();
const one = answer(fr(1, {}, {capacity: {writable: true}, active_project: {id: "p1"}}), 0);
out.project = [g.holdLiveMetrics(one, 0, false, LIVE).capacity.origin];
const two = answer(fr(2, {}, {active_project: {id: "p2"}}), 1000);
out.project.push(pick(g.holdLiveMetrics(two, 1000, false, LIVE).capacity));
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["reordered"], {"value": 20, "ageMs": 100, "origin": "held"})
        self.assertEqual(out["stored"], [20, 5])
        self.assertEqual(out["repaint"], [{"value": .6, "ageMs": 0, "origin": "current"},
                                          {"value": .6, "ageMs": 5000, "origin": "current"}])
        self.assertEqual(out["reboot"], {"value": .05, "ageMs": 0, "origin": "current"})
        self.assertEqual(out["rebootStored"], ["b", 1])
        self.assertEqual(out["nullNew"]["origin"], "held")
        self.assertEqual(out["nullOld"]["origin"], "held")
        self.assertEqual(out["target"], {"value": None, "ageMs": None, "origin": "unknown"})
        self.assertFalse(out["targetKept"])
        self.assertEqual(out["project"], ["current", {"origin": "unknown", "value": None, "ageMs": None}])

    def test_live_metric_model_reaches_ok_only_for_current_origin(self):
        out = run_hold(r"""
const qualities = ["ok", "fail", "warn", "off", "stale", "na", "busy", undefined, "green"];
out.rows = [];
for (const origin of ["current", "held", "unknown", undefined, "bogus", null])
  for (const quality of qualities) {
    const entry = origin === null ? null : {origin, value: .01, ageMs: 4000};
    out.rows.push([origin === undefined ? "undefined" : origin, quality === undefined ? "undefined" : quality,
                   g.liveMetricModel(entry, quality)]);
  }
""")
        self.assertEqual(out["failures"], [])
        kit = {"ok", "fail", "warn", "off", "stale", "na", "busy"}
        for origin, quality, model in out["rows"]:
            with self.subTest(origin=origin, quality=quality):
                self.assertEqual(model["state"] == "ok", origin == "current" and quality == "ok")
                if origin == "current":
                    self.assertEqual(model, {"held": False, "note": "",
                                             "state": "na" if quality == "undefined" else quality})
                elif origin == "held":
                    self.assertEqual((model["held"], model["state"]), (True, "stale"))
                    self.assertEqual(model["note"], "previous · 4 s ago")
                else:
                    self.assertEqual(model, {"held": False, "note": "", "state": "na"})
                self.assertTrue(model["state"] in kit or model["state"] == quality)

    def test_previous_age_is_not_double_counted_when_first_seen_late(self):
        out = run_hold(r"""
g.holdLiveMetrics(answer(fr(1), 0), 0, false, LIVE);
const late = answer(fr(2, {pending_gst: true, receiver_accuracy: undefined, previous_receiver_accuracy: PREVIOUS}), 1000);
out.h = pick(g.holdLiveMetrics(late, 1200, false, LIVE).h);
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["h"], {"origin": "current", "value": .01, "ageMs": 1100})

    def test_reordered_sequence_never_rejuvenates_the_epoch(self):
        out = run_hold(r"""
out.epochs = [];
const seen = () => out.epochs.push([g.holdEpoch.seq, g.holdEpoch.at]);
g.holdLiveMetrics(answer(fr(5), 0), 0, false, LIVE); seen();
out.t500 = pick(g.holdLiveMetrics(answer(fr(4, {receiver_accuracy: {horizontal_sigma_m: .02, altitude_sigma_m: .03}}), 500), 500, false, LIVE).h); seen();
out.t800 = pick(g.holdLiveMetrics(answer(fr(5), 800), 800, false, LIVE).h); seen();
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["t500"], {"origin": "held", "value": .01, "ageMs": 500})
        self.assertEqual(out["t800"], {"origin": "current", "value": .01, "ageMs": 800})
        self.assertEqual(out["epochs"], [[5, 0]] * 3)

    def test_current_value_expires_locally_before_link_loss(self):
        out = run_hold(r"""
const live = answer(fr(1, {fix_age_ms: 500}), 0);
const keys = ["h", "v", "corr", "sats"];
const gate = () => [g.pillGate(live, "delayed", false), g.measurementApproved(live)];
const before = gate();
out.t2400 = keys.map(key => g.holdLiveMetrics(live, 2400, false, LIVE)[key].origin);
const m2500 = g.holdLiveMetrics(live, 2500, false, LIVE);
out.t2500 = keys.map(key => m2500[key].origin); out.h2500 = m2500.h.ageMs;
const m4000 = g.holdLiveMetrics(live, 4000, false, LIVE);
out.t4000 = pick(m4000.h); out.link = g.liveLinkState(4000);
out.model = g.liveMetricModel(m4000.h, "ok"); out.note = g.heldValueAge(4500);
out.gate = [before, gate()];
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["t2400"], ["current"] * 4)
        self.assertEqual(out["t2500"], ["held"] * 4)
        self.assertEqual(out["h2500"], 3000)
        self.assertEqual(out["t4000"], {"origin": "held", "value": .01, "ageMs": 4500})
        self.assertEqual(out["link"], "delayed")
        self.assertEqual(out["model"], {"held": True, "note": out["note"], "state": "stale"})
        self.assertEqual(out["gate"][0], out["gate"][1])

    def test_replayed_frames_never_restore_a_stale_value(self):
        out = run_hold(r"""
g.holdLiveMetrics(answer(fr(5), 0), 0, false, LIVE);
g.holdLiveMetrics(answer(fr(4), 500), 500, false, LIVE);
const m = g.holdLiveMetrics(answer(fr(5), 4000), 4000, false, LIVE);
out.h = pick(m.h); out.sats = m.sats.origin; out.model = g.liveMetricModel(m.h, "ok").state;
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["h"], {"origin": "held", "value": .01, "ageMs": 4000})
        self.assertEqual(out["sats"], "held")
        self.assertEqual(out["model"], "stale")

    def test_invalid_numbers_are_never_current(self):
        out = run_hold(r"""
out.values = [Infinity, -Infinity, NaN, -1, "0.01", true].map(value => {
  g.liveHoldReset();
  const fresh = g.holdValue("h", value, {now: 0});
  g.holdValue("h", .01, {now: 0});
  const kept = g.holdValue("h", value, {now: 100});
  return [String(value), fresh.origin, kept.origin, kept.value];
});
g.liveHoldReset();
out.observed = g.holdValue("h", .01, {now: 0, observedAt: NaN}).origin;
g.liveHoldReset();
const stake = fr(1, {utc: undefined, accuracy_age_ms: -1});
const sm = g.holdLiveMetrics(answer(stake, 0), 0, false, STAKE);
out.stake = [pick(sm.h), g.liveMetricModel(sm.h, "ok").state];
g.liveHoldReset();
const future = answer(fr(1, {fix_age_ms: -10000}), 10000);
out.future = [0, 4000].map(dt => g.holdLiveMetrics(future, 10000 + dt, false, LIVE).h.origin);
""")
        self.assertEqual(out["failures"], [])
        for value, fresh, kept, held_value in out["values"]:
            with self.subTest(value=value):
                self.assertEqual((fresh, kept, held_value), ("unknown", "held", .01))
        self.assertEqual(out["observed"], "unknown")
        self.assertEqual(out["stake"], [{"origin": "unknown", "value": .01, "ageMs": None}, "na"])
        self.assertEqual(out["future"], ["unknown", "unknown"])

    def test_registry_values_are_strict_by_type(self):
        """R-38: scalars are finite numbers >= 0 within the domain bound; only pos and capacity are objects."""
        out = run_hold(r"""
const bad = {"{}": {}, "[]": [], "boxed": new Number(1), "boxed Infinity": new Number(Infinity), "string": "1",
             "true": true, "null": null, "undefined": undefined, "NaN": NaN, "Infinity": Infinity, "-1": -1};
out.scalar = {};
for (const key of ["h", "v", "corr", "sats", "hdop", "stakeDistance"])
  for (const [name, value] of Object.entries(bad)) {
    g.liveHoldReset();
    const fresh = g.holdValue(key, value, {now: 0}).origin;
    g.holdValue(key, 1, {now: 0});
    out.scalar[key + " " + name] = [fresh, g.holdValue(key, value, {now: 10}).origin];
  }
out.bounds = [["h", 1e4], ["h", 10001], ["v", 10001], ["sats", 255], ["sats", 256], ["hdop", 99.9], ["hdop", 100],
              ["corr", 1e6]].map(([key, value]) => { g.liveHoldReset(); return [key, value, g.holdValue(key, value, {now: 0}).origin]; });
out.objects = [["pos", {lat_e8: -5000000000, lon_e8: -800000000, lat: -50, lon: -8, alt: -1}], ["pos", {lat_e8: "5"}],
               ["pos", {lat: Infinity}], ["pos", [1, 2]], ["pos", 5], ["capacity", {used: 1, level: "ok", writable: true}],
               ["capacity", {used: -1}], ["capacity", {used: NaN}], ["capacity", []], ["capacity", 10],
               ["capacity", {used: "bad", limit: 5000}], ["capacity", {used: {}}], ["pos", {lat: 91, lon: 8}],
               ["pos", {lat: 50, lon: 181}], ["pos", {lat_e8: 9000000001, lon_e8: 0}], ["pos", {lat: 50, lon: 8, alt: "1"}],
               ["pos", Object.create({lat: 50, lon: 8})], ["pos", {lat: 90, lon: -180, alt: -430}]]
  .map(([key, value]) => { g.liveHoldReset(); return g.holdValue(key, value, {now: 0}).origin; });
// Own members only, read once: an inherited member is never stored or read.
g.liveHoldReset();
const inherited = Object.assign(Object.create({alt: Infinity}), {lat: 50, lon: 8});
g.holdValue("pos", inherited, {now: 0});
out.inherited = [g.liveHold.get("pos").value.alt, Object.keys(g.liveHold.get("pos").value).sort()];
g.liveHoldReset();
const frame = live => { const m = g.holdLiveMetrics(answer(live, 0), 0, false, LIVE); return ["corr", "sats"].map(key => m[key].origin); };
out.fields = [frame(fr(1, {hdop: {}, sats: [], correction_age_sec: "1"})), frame(fr(2, {hdop: new Number(1), sats: 300, correction_age_sec: true}))];
""")
        self.assertEqual(out["failures"], [])
        for case, (fresh, kept) in out["scalar"].items():
            with self.subTest(case=case):
                self.assertEqual((fresh, kept), ("unknown", "held"))
        self.assertEqual([origin for *_, origin in out["bounds"]],
                         ["current", "unknown", "unknown", "current", "unknown", "current", "unknown", "current"])
        self.assertEqual(out["objects"], ["current", "unknown", "unknown", "unknown", "unknown", "current", "unknown",
                                          "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "unknown",
                                          "unknown", "unknown", "unknown", "current"])
        self.assertEqual(out["inherited"], [None, ["lat", "lon"]])
        self.assertEqual(out["fields"], [["unknown"] * 2, ["unknown"] * 2])

    def test_registry_keys_are_checked_at_the_callers(self):
        """Plan cut 1: no key list at run time. Literal keys at the callers are the documented ones, the bound table names
        the scalars, and only holdLiveMetrics passes a computed key (from its own field lists)."""
        known = {"h", "v", "corr", "sats", "hdop", "pos", "capacity", "stakeDistance"}
        table = re.search(r"value<=\{([^}]*)\}\[key\]", APP_JS)
        self.assertIsNotNone(table)
        self.assertEqual({item.split(":")[0] for item in table.group(1).split(",")}, known - {"pos", "capacity"})
        literal, computed = set(), set()
        for path, source in src_sources().items():
            lexed, spans = Source(source), top_level_spans(source)
            for index, token in enumerate(lexed.tokens[:-2]):
                if token.text == "holdValue" and lexed.tokens[index + 1].text == "(" and lexed.tokens[index - 1].text != "function":
                    key = lexed.tokens[index + 2]
                    if key.kind == "str":
                        literal.add(key.text[1:-1])
                    else:
                        computed.add((path, owner(spans, key.start)))
        self.assertLessEqual(literal, known)
        self.assertEqual(computed, {("src/25-fix-gate.js", "function holdLiveMetrics(")})

    def test_only_numeric_sequences_refresh_the_epoch(self):
        out = run_hold(r"""
const run = (first, second) => {
  g.liveHoldReset();
  g.holdLiveMetrics(answer(fr(1, {fix_seq: first}), 0), 0, false, LIVE);
  const m = g.holdLiveMetrics(answer(fr(1, {fix_seq: second}), 4000), 4000, false, LIVE);
  return [m.h.origin, m.sats.origin];
};
out.missing = run(5, undefined); out.strings = run("10", "2"); out.higher = run(5, 6);
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["missing"], ["held", "held"])
        self.assertEqual(out["strings"], ["held", "held"])
        self.assertEqual(out["higher"], ["current", "current"])

    def test_an_invalid_fix_age_on_an_equal_sequence_holds_every_metric(self):
        out = run_hold(r"""
g.holdLiveMetrics(answer(fr(5), 0), 0, false, LIVE);
const m = g.holdLiveMetrics(answer(fr(5, {fix_age_ms: -1}), 500), 500, false, LIVE);
out.origins = ["h", "v", "corr", "sats"].map(key => m[key].origin);
const again = g.holdLiveMetrics(answer(fr(5), 900), 900, false, LIVE);
out.again = again.sats.origin;
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["origins"], ["held"] * 4)
        self.assertEqual(out["again"], "held")

    def test_frame_age_and_order_hold_every_metric_of_the_frame(self):
        """fix_age_ms is always on the wire (state/receiver.py fix_state via web.py current_fix_view, kept by events.py
        and required by decodeLiveSnapshot for v2), so a missing, null or invalid age makes the whole frame stale."""
        out = run_hold(r"""
const keys = ["h", "v", "corr", "sats"];
const after = (age, t) => {
  g.liveHoldReset();
  g.holdLiveMetrics(answer(fr(5), 0), 0, false, LIVE);
  const extra = age === "missing" ? {} : {fix_age_ms: age}, f = fr(5, extra);
  if (age === "missing") delete f.current_fix.fix_age_ms;
  const m = g.holdLiveMetrics(answer(f, t), t, false, LIVE);
  return keys.map(key => m[key].origin);
};
out.ages = ["missing", null, undefined, "5", 10000].map(age => after(age, 500));
g.liveHoldReset();
g.holdLiveMetrics(answer(fr(5, {receiver_accuracy: undefined}), 0), 0, false, LIVE);
const older = g.holdLiveMetrics(answer(fr(4, {hdop: .5}), 500), 500, false, LIVE);
out.older = keys.map(key => older[key].origin);
out.olderStored = g.liveHold.has("h");
g.liveHoldReset();
out.firstNew = g.holdLiveMetrics(answer(fr(1, {fix_age_ms: 10000}), 2000), 2000, false, LIVE).sats.origin;
""")
        self.assertEqual(out["failures"], [])
        for age, origins in zip(["missing", "null", "undefined", "string", "10000"], out["ages"]):
            with self.subTest(age=age):
                self.assertEqual(origins, ["held"] * 4)
        self.assertEqual(out["older"], ["unknown", "unknown", "held", "held"])
        self.assertFalse(out["olderStored"])
        self.assertEqual(out["firstNew"], "unknown")

    def test_null_or_non_object_options_mean_unknown_provenance(self):
        out = run_hold(r"""
out.cases = [null, "live", 5].map(options => {
  g.liveHoldReset();
  const live = answer(fr(1), 0);
  return [g.holdLiveMetrics(live, 0, false, options).h.origin, g.liveAccuracyNow(live.current_fix, 0, options).ageMs];
});
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["cases"], [["unknown", None]] * 3)

    def test_live_provenance_is_trusted_only_when_passed_explicitly(self):
        out = run_hold(r"""
out.cases = [[undefined], [{}], [{source: null}], [{source: "Live"}], [LIVE]].map(([options]) => {
  g.liveHoldReset();
  const live = answer(fr(1), 0), args = options === undefined ? [live, 0, false] : [live, 0, false, options];
  const h = g.holdLiveMetrics(...args).h;
  return [h.origin, g.liveMetricModel(h, "ok").state, (accuracy => accuracy ? accuracy.ageMs : "none")(g.liveAccuracyNow(live.current_fix, 0, options))];
});
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["cases"], [["unknown", "na", None]] * 4 + [["current", "ok", 0]])

    def test_capacity_is_dropped_on_a_new_boot(self):
        out = run_hold(r"""
const project = {active_project: {id: "p1"}};
const a = answer(fr(1, {}, Object.assign({capacity: {points_left: 10}, system: {boot_id: "a"}}, project)), 0);
out.a = g.holdLiveMetrics(a, 0, false, LIVE).capacity.origin;
const b = answer(fr(1, {}, Object.assign({system: {boot_id: "b"}}, project)), 1000);
out.b = pick(g.holdLiveMetrics(b, 1000, false, LIVE).capacity);
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["a"], "current")
        self.assertEqual(out["b"], {"origin": "unknown", "value": None, "ageMs": None})

    def test_ui_live_accuracy_is_current_on_poll_and_sse(self):
        snapshots = {}
        with common_live_worst_case() as now:
            for transport, sse in (("poll", False), ("sse", True)):
                snapshots[transport] = json.loads(json.dumps(running_live_snapshot(now, sse=sse)))
        self.assertNotIn("utc", snapshots["sse"]["current_fix"])
        out = run_closure(["decodeLiveSnapshot", "holdLiveMetrics", "liveMetricModel", "noteLiveAnswer"],
                          "const snapshots=" + json.dumps(snapshots) + r""";
for (const [transport, packet] of Object.entries(snapshots)) {
  const m = make(), live = m.decodeLiveSnapshot(packet);
  m.noteLiveAnswer(live, 1000);
  const h = m.holdLiveMetrics(live, 1000, false, LIVE).h, lost = m.holdLiveMetrics(live, 13000, true, LIVE).h;
  const stake = make(), staked = stake.decodeLiveSnapshot(packet);
  stake.noteLiveAnswer(staked, 1000);
  out[transport] = {h, model: m.liveMetricModel(h, "ok").state, lost, stored: m.liveHold.has("h"),
                    stake: stake.holdLiveMetrics(staked, 1000, false, {source: "stakeout"}).h.origin};
}
""")
        for transport in ("poll", "sse"):
            with self.subTest(transport=transport):
                result = out[transport]
                self.assertEqual(result["h"]["origin"], "current")
                self.assertEqual(result["h"]["value"], .01)
                self.assertEqual(result["model"], "ok")
                self.assertTrue(result["stored"])
                self.assertEqual((result["lost"]["origin"], result["lost"]["value"]), ("held", .01))
                self.assertEqual(result["stake"], "unknown")

    def test_fix_expiry_mirrors_the_device_setting(self):
        found = re.findall(r"^const FIX_STALE_AFTER_MS=(\d+);", APP_JS, re.M)
        self.assertEqual(found, [str(cfg.CONFIG["fix_stale_after_ms"])])
        self.assertEqual(cfg.CONFIG["fix_stale_after_ms"], 3000)

    def test_stakeout_accuracy_without_provenance_is_neutral(self):
        out = run_hold(r"""
out.cases = [];
for (const [name, seq, t, sigma] of [["own", 1, 0, .01], ["late held GST", 2, 1000, .01]]) {
  const live = answer(Object.assign({}, fr(0), g.stakeoutLiveDelta(fr(0), packet(seq, {position: Object.assign(
    {}, packet(seq).position, {gst_h_sigma_m: sigma})}), false)), t);
  const h = g.holdLiveMetrics(live, t + 200, false, STAKE).h;
  out.cases.push({name, h: pick(h), model: g.liveMetricModel(h, "ok"), stored: g.liveHold.has("h"),
                  utc: "utc" in live.current_fix});
}
""", STAKEOUT_PREFIXES)
        self.assertEqual(out["failures"], [])
        for case in out["cases"]:
            with self.subTest(case=case["name"]):
                self.assertFalse(case["utc"])
                self.assertEqual(case["h"], {"origin": "unknown", "value": .01, "ageMs": None})
                self.assertEqual(case["model"], {"held": False, "note": "", "state": "na"})
                self.assertFalse(case["stored"])

    def test_stakeout_accuracy_with_age_is_held_after_the_late_threshold(self):
        out = run_hold(r"""
const stake = (seq, age) => fr(seq, {utc: undefined, accuracy_age_ms: age});
const live = answer(stake(1, 200), 0);
out.t0 = pick(g.holdLiveMetrics(live, 0, false, STAKE).h);
const m = g.holdLiveMetrics(live, 1400, false, STAKE);
out.t1400 = pick(m.h); out.model = g.liveMetricModel(m.h, "ok"); out.note = g.heldValueAge(1600);
g.liveHoldReset();
out.late = pick(g.holdLiveMetrics(answer(stake(2, 1600), 5000), 5000, false, STAKE).h);
out.lateModel = g.liveMetricModel(g.holdLiveMetrics(stake(2, 1600), 5000, false, STAKE).h, "ok").state;
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["t0"], {"origin": "current", "value": .01, "ageMs": 200})
        self.assertEqual(out["t1400"], {"origin": "held", "value": .01, "ageMs": 1600})
        self.assertEqual(out["model"], {"held": True, "note": out["note"], "state": "stale"})
        self.assertEqual(out["late"], {"origin": "held", "value": .01, "ageMs": 1600})
        self.assertEqual(out["lateModel"], "stale")

    def test_stakeout_accuracy_origin_end_to_end_through_the_model(self):
        out = run_hold(r"""
out.cases = {};
for (const [name, age] of [["absent", undefined], ["late", 1600], ["fresh", 200]]) {
  g.liveHoldReset();
  const base = fr(0), live = Object.assign({}, base, g.stakeoutLiveDelta(base, packet(1), false));
  if (age !== undefined) live.current_fix = Object.assign({}, live.current_fix, {accuracy_age_ms: age});
  answer(live, 0);
  out.cases[name] = {model: g.liveMetricModel(g.holdLiveMetrics(live, 0, false, STAKE).h, "ok"), note: g.heldValueAge(age)};
}
""", STAKEOUT_PREFIXES)
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["cases"]["absent"]["model"], {"held": False, "note": "", "state": "na"})
        self.assertEqual(out["cases"]["late"]["model"],
                         {"held": True, "note": out["cases"]["late"]["note"], "state": "stale"})
        self.assertEqual(out["cases"]["fresh"]["model"], {"held": False, "note": "", "state": "ok"})

    def test_bootless_stakeout_restart_resets_the_hold_via_frame_restarted(self):
        out = run_hold(r"""
// #113 L2b copies position.accuracy_age_ms into current_fix (H5); the packets here carry it already.
const merge = (live, p, restarted) => {
  const next = Object.assign({}, live, g.stakeoutLiveDelta(live, p, restarted));
  next.current_fix = Object.assign({}, next.current_fix, {accuracy_age_ms: 0});
  return next;
};
const live0 = fr(0);
const frame9 = g.stakeoutFrame(null, packet(9), 0);
g.holdValue("stakeDistance", 12.5, {seq: 9, scope: "t1", observedAt: frame9.receivedAt, now: 0});
const live9 = answer(merge(live0, packet(9), false), 0);
g.holdLiveMetrics(live9, 0, false, STAKE);
out.h9 = [g.liveHold.get("h").seq, g.liveHold.get("h").value];
const p1 = packet(1, {position: Object.assign({}, packet(1).position, {gst_h_sigma_m: .02})});
const frame1 = g.stakeoutFrame(frame9, p1, 1000);
out.restarted = frame1.restarted;
const live1 = answer(merge(live9, p1, frame1.restarted), 1000);
out.boot = live1.system.boot_id;
out.without = g.holdValue("stakeDistance", 3.2, {seq: 1, scope: "t1", observedAt: frame1.receivedAt, now: 1000});
out.withoutH = pick(g.holdLiveMetrics(live1, 1000, false, STAKE).h);
if (frame1.restarted) g.liveHoldReset();
out.with = g.holdValue("stakeDistance", 3.2, {seq: 1, scope: "t1", observedAt: frame1.receivedAt, now: 1000});
out.withH = pick(g.holdLiveMetrics(live1, 1000, false, STAKE).h);
""", STAKEOUT_PREFIXES)
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["h9"], [9, .01])
        self.assertIs(out["restarted"], True)
        self.assertEqual(out["boot"], "boot")
        self.assertEqual(out["without"], {"value": 12.5, "ageMs": 1000, "origin": "held"})
        self.assertEqual(out["withoutH"], {"origin": "held", "value": .01, "ageMs": 1000})
        self.assertEqual(out["with"], {"value": 3.2, "ageMs": 0, "origin": "current"})
        self.assertEqual(out["withH"], {"origin": "current", "value": .02, "ageMs": 0})

    def test_consumers_build_live_metrics_only_through_the_model(self):
        consumers = ["src/48-field.js", "src/50-status.js", "src/93-stakeout-guide.js", "src/95-stakeout.js"]
        allow = {}
        sources = src_sources()
        present = {path: sources[path] for path in consumers if path in sources}
        skipped = sorted(set(consumers) - set(present))
        self.assertEqual(skipped, [], "skipped consumer sources changed: %r" % skipped)
        self.assertEqual(consumer_findings(present, allow), [])
        guide = present["src/93-stakeout-guide.js"] + (
            "\nfunction stakeoutSigmaTile(packet){const m=ui.metric({label:\"H\"});"
            "m.update({value:fmt(packet.position.gst_h_sigma_m,3)});return m;}\n")
        guide_allow = {k: v for k, v in allow.items() if k[0] == "src/93-stakeout-guide.js"}
        self.assertEqual(consumer_findings({"src/93-stakeout-guide.js": guide}, guide_allow),
                         ["src/93-stakeout-guide.js function stakeoutSigmaTile(: live metric without ...liveMetricModel("])
        # Bypasses: a held entry's value with its own state, and a model call elsewhere in the same function.
        bypasses = (
            "\nfunction stakeoutHeldTile(entry){const m=ui.metric({label:\"H\"});m.update({value:entry.value,state:\"ok\"});return m;}"
            "\nfunction stakeoutTiles(live){const h=holdLiveMetrics(live,performance.now()).h,other=ui.metric({label:\"V\"});"
            "other.update({label:\"V\",...liveMetricModel(h,\"ok\")});const m=ui.metric({label:\"H\"});"
            "m.update({value:fmt(h.value,3),state:\"ok\"});return [m,other];}\n")
        self.assertEqual(consumer_findings({"src/93-stakeout-guide.js": present["src/93-stakeout-guide.js"] + bypasses},
                                           guide_allow),
                         ["src/93-stakeout-guide.js function stakeoutHeldTile(: live metric without ...liveMetricModel(",
                          "src/93-stakeout-guide.js function stakeoutTiles(: live metric without ...liveMetricModel("])
        # Round 2: a state beside the spread overrides the model; quoted keys after a compliant first update.
        overrides = (
            "\nfunction stakeoutOverride(e){return ui.metric({label:\"H\",...liveMetricModel(e,\"ok\"),state:\"ok\"});}"
            "\nfunction stakeoutQuoted(e){const m=ui.metric({label:\"H\"});"
            "m.update({label:\"H\",value:fmt(e.value,3),...liveMetricModel(e,\"ok\")});return m;}"
            "\nfunction stakeoutRepaint(m){m.update({\"state\":\"ok\"});}"
            "\nfunction stakeoutDefaults(e){const defaults={state:\"ok\"};"
            "return ui.metric({value:e.value,...liveMetricModel(e,\"ok\"),...defaults});}\n")
        self.assertEqual(consumer_findings({"src/93-stakeout-guide.js": present["src/93-stakeout-guide.js"] + overrides},
                                           guide_allow),
                         ["src/93-stakeout-guide.js function stakeoutDefaults(: live metric overrides ...liveMetricModel(",
                          "src/93-stakeout-guide.js function stakeoutOverride(: live metric overrides ...liveMetricModel(",
                          "src/93-stakeout-guide.js function stakeoutRepaint(: live metric without ...liveMetricModel("])
        own = present["src/95-stakeout.js"] + "\nfunction stakeoutHeld(){return {held:true};}\n"
        self.assertEqual(consumer_findings({"src/95-stakeout.js": own}, {}),
                         ["src/95-stakeout.js: object key held: (only the liveMetricModel spread sets it)"])

    def test_pill_harness_closure_is_complete(self):
        names, _ = declaration_closure(["updateGlobalStatus"], PILL_STUBS)
        self.assertLessEqual(PILL_NAMES, names)
        self.assertFalse(names & (set(HOLD_DECLARATIONS) - PILL_SHARED))
        out = run_closure(["updateGlobalStatus"], r"""
const m = make(); m.clock.now = 1000; m.updateGlobalStatus(fr(1)); out.snap = JSON.parse(m.snap());
""")
        self.assertEqual(out["snap"]["link"], "live")
        names, _ = declaration_closure(["trackingAction"], POINT_STUBS)
        self.assertIn("trackingAction", names)
        self.assertFalse(names & (set(HOLD_DECLARATIONS) - PILL_SHARED))
        out = run_closure(["trackingAction"], r"""
const m = make(); await m.trackingAction("add_asset", {name: "P-1"}); out.posts = m.posts;
""")
        self.assertEqual(out["posts"], ['["/api/tracking",{"action":"add_asset","name":"P-1"}]'])

    def test_gate_pill_and_approval_never_read_held_values(self):
        out = run_hold(r"""
const frames = {
  approved: fr(4),
  grace: fr(5, {pending_gst: true, receiver_accuracy: undefined, previous_receiver_accuracy: Object.assign({}, PREVIOUS, {age_ms: 400})}),
  noAccuracy: fr(6, {receiver_accuracy: undefined}, {current_quality: {accepted: false, reasons: ["gst_required"], limits}}),
  stale: fr(7, {stale: true}, {current_quality: {accepted: false, reasons: ["no_position"], limits}}),
  lost: fr(8)};
const view = (live, link) => {
  const rows = g.gateRows(live), stale = !g.fixIsUsable(live.current_fix);
  return JSON.stringify([g.measurementApproved(live), g.startLineVerdict(live, "survey"), rows, g.gateHeadline(live),
    g.metricStates(rows, stale), g.pillGate(live, link, stale),
    g.displayAccuracy(live.current_fix)]);
};
out.diff = [];
let t = 100000;
for (const [name, live] of Object.entries(frames)) {
  const link = name === "lost" ? "lost" : "live", before = JSON.stringify(live);
  g.liveHoldReset();
  const empty = view(live, link);
  for (let seq = 1; seq <= 3; seq++) g.holdLiveMetrics(answer(fr(seq), t += 1000), t, false, LIVE);
  g.holdLiveMetrics(live, t + 500, name === "lost", LIVE);
  g.holdLiveMetrics(live, t + 12000, true, LIVE);
  if (view(live, link) !== empty) out.diff.push(name);
  if (JSON.stringify(live) !== before) out.diff.push(name + " mutated");
}
out.filled = g.liveHold.size;
""")
        self.assertEqual(out["failures"], [])
        self.assertEqual(out["diff"], [])
        self.assertGreater(out["filled"], 0)
        guarded = ["function measurementApproved(", "function fixIsUsable(", "function previousAccuracy(",
                   "function displayAccuracy(", "function currentAccuracy(", "function previousAccuracyExplicit(",
                   "function startLineVerdict(", "function gateReasonText(", "function gateRows(",
                   "function gateHeadline(", "function metricStates(", "function liveLinkState(", "function liveView(",
                   "function pillGate(", "function pillState(", "function updateGlobalStatus(",
                   "function guardStaleSubmit(", "function measureActionModel(", "function fieldActionModel(",
                   "async function trackingAction("]
        sources = src_sources()
        bodies = {head: text for source in sources.values() for head, text in top_level_blocks(source)}
        for head in guarded:
            with self.subTest(declaration=head):
                self.assertIn(head, bodies)
                for reader in ("holdValue(", "holdLiveMetrics(", "liveHold", "heldValueAge("):
                    self.assertFalse(reader in bodies[head], "%s reads %s" % (head, reader))
                # #113 A1 (Q15): the static closure reaches the project tab (mountProjectTargets) through the typeof name in
                # projectStakeoutPanel, and from there acceptStakeoutPacket -> fixHistoryReset -> liveHoldReset. A reset reads
                # no held value, so the closure stops at liveHoldReset.
                names, _ = declaration_closure([re.search(r"function (\w+)\(", head).group(1)],
                                               PILL_STUBS + POINT_STUBS + ("liveHoldReset",))
                self.assertFalse(names & (set(HOLD_DECLARATIONS) - PILL_SHARED), head)

    def test_live_pill_dom_is_identical_with_and_without_hold_history(self):
        out = run_closure(["updateGlobalStatus", "holdLiveMetrics", "liveMetricModel"], r"""
const steps = [[0, fr(1)], [1000, fr(2)], [2000, fr(3)], [3000, fr(4)],
  [4000, fr(5, {pending_gst: true, receiver_accuracy: undefined, previous_receiver_accuracy: Object.assign({}, PREVIOUS, {age_ms: 400})})],
  [5000, fr(6, {receiver_accuracy: undefined}, {current_quality: {accepted: false, reasons: ["gst_required"], limits}})],
  [6000, fr(7, {stale: true}, {current_quality: {accepted: false, reasons: ["no_position"], limits}})],
  [7000, fr(8)]];
steps.push([20000, steps[steps.length - 1][1]]);
const run = hold => {
  const m = make(), seen = [];
  for (const [t, live] of steps) {
    m.clock.now = t;
    if (hold) { m.noteLiveAnswer(live, t); m.holdLiveMetrics(live, t, t === 20000, LIVE); }
    m.updateGlobalStatus(live); seen.push(m.snap());
    if (hold) m.liveMetricModel(m.holdLiveMetrics(live, t + 1, false, LIVE).h, "ok");
  }
  return {seen, size: m.liveHold.size};
};
const plain = run(false), held = run(true);
out.plain = plain.seen; out.held = held.seen; out.size = [plain.size, held.size];
""")
        self.assertEqual(out["held"], out["plain"])
        self.assertEqual(out["size"][0], 0)
        self.assertGreater(out["size"][1], 0)
        links = [json.loads(snapshot)["link"] for snapshot in out["plain"]]
        self.assertEqual(links[0], "live")
        self.assertEqual(links[-1], "lost")

    def test_pill_and_registry_share_one_freshness_decision(self):
        # R-63 item 1: sequence up/same/down x age present/absent/larger x boot same/changed: the pill is live exactly when
        # the registry calls the frame's values current (one shared decision, timing passed in).
        out = run_closure(["updateGlobalStatus", "holdLiveMetrics"], r"""
out.rows = [];
for (const [seqName, seq] of [["up", 11], ["same", 10], ["down", 9]])
  for (const [ageName, age] of [["present", 0], ["absent", undefined], ["larger", 3500]])
    for (const [bootName, boot] of [["same", "boot"], ["changed", "b2"]]) {
      const m = make();
      m.clock.now = 1000; const first = fr(10); m.updateGlobalStatus(first); m.holdLiveMetrics(first, 1000, false, LIVE);
      m.clock.now = 1100; const next = fr(seq, {fix_age_ms: age}, {system: {boot_id: boot}});
      m.updateGlobalStatus(next);
      const registry = m.holdLiveMetrics(next, 1100, false, LIVE).corr.origin === "current";
      out.rows.push([seqName, ageName, bootName, JSON.parse(m.snap()).link === "live", registry]);
    }
""")
        self.assertEqual(len(out["rows"]), 18)
        for row in out["rows"]:
            self.assertEqual(row[3], row[4], row)
        down = [row for row in out["rows"] if row[:3] == ["down", "present", "same"]][0]
        self.assertEqual(down[3:], [False, False], "10 -> 9 after 100 ms is held for both")

    def test_bootless_restart_resets_pill_and_registry_together(self):
        out = run_closure(["updateGlobalStatus", "holdLiveMetrics", "fixHistoryReset"], r"""
const m = make();
m.clock.now = 1000; const a = fr(100); m.updateGlobalStatus(a); m.holdLiveMetrics(a, 1000, false, LIVE);
m.fixHistoryReset();
m.clock.now = 1100; const b = fr(1); m.updateGlobalStatus(b);
out.after = [JSON.parse(m.snap()).link, m.holdLiveMetrics(b, 1100, false, LIVE).corr.origin];
""")
        self.assertEqual(out["after"], ["live", "current"])

    def test_point_submission_payload_is_identical_with_and_without_hold_history(self):
        out = run_closure(["trackingAction", "holdLiveMetrics", "measurementApproved", "noteLiveAnswer"], r"""
const values = {object_type: "valve", name: "P-1", note: "synthetic", line_id: null};
const submitting = fr(9);
const run = async hold => {
  const m = make();
  if (hold) for (let seq = 1; seq <= 8; seq++) {
    const live = fr(seq, seq === 5 ? {receiver_accuracy: undefined} : {});
    m.noteLiveAnswer(live, seq * 1000); m.holdLiveMetrics(live, seq * 1000, false, LIVE); m.holdLiveMetrics(live, seq * 1000 + 12000, true, LIVE);
  }
  const approved = m.measurementApproved(submitting);
  await m.trackingAction("add_asset", values);
  return {posts: m.posts, approved, size: m.liveHold.size};
};
out.plain = await run(false); out.held = await run(true);
""")
        self.assertEqual(out["plain"]["posts"], out["held"]["posts"])
        self.assertEqual(len(out["plain"]["posts"]), 1)
        self.assertEqual(out["plain"]["approved"], out["held"]["approved"])
        self.assertEqual(out["plain"]["size"], 0)
        self.assertGreater(out["held"]["size"], 0)


if __name__ == "__main__":
    unittest.main()
