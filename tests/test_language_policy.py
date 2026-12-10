# SPDX-License-Identifier: AGPL-3.0-only
"""V11 language and translation contract gates."""
from host_fakes import temporary_directory
import json
import os
import re
import shutil
import subprocess
import unittest
import ast

from source_checks import repository_files


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_EXTENSIONS = (".py", ".js", ".css", ".html", ".sh")


# i18n.js and this file itself must contain the words this gate looks for,
# since recognizing German text is their entire purpose. The other
# candidates are files that exist only in the upstream repository (release
# tooling that must contain German samples); filtering by os.path.exists
# keeps the exclusion working there while leaving the public copy, which
# never contains those files, unconfusing about paths it does not have.
CANDIDATE_EXCLUDED = ("i18n.js", "tests/test_language_policy.py",
                      "tools/export_public.py", "tools/export_gates.py",
                      "tests/test_export_public.py")


def _excluded_names(repo=None):
    repo = REPO if repo is None else repo
    return {name for name in CANDIDATE_EXCLUDED if os.path.exists(os.path.join(repo, name))}


def repository_sources():
    """Yield versioned source files covered by the English-code policy."""
    excluded = _excluded_names()
    for relative in repository_files(REPO):
        if relative not in excluded and not relative.startswith("i18n/") and (relative.endswith(SOURCE_EXTENSIONS) or relative == "tools/hooks/pre-push"):
            yield relative, os.path.join(REPO, relative)


BASE_GERMAN_WORDS = tuple((
    'der die das den dem des und oder aber wenn dann sonst ohne fuer ueber zur zum wird '
    'werden bleibt kein keine nicht hier beim damit geraet konfiguration antwort '
    'pruefsumme ungueltig fehler ist sind passwort schluessel satz saetze zeichen zaehlt '
    'laeuft haengt quelle zeile zeilen meldung neustart vorher nachher eingabe ausgabe '
    'speichern laden verbindung netzwerk werte noetig geschuetzt erlaubt abgelehnt '
    'erwartet vorhanden befehl sitzung seite zugang daten speicher datei feld liste '
    'eintrag erfolg anfrage schreiben lesen startet beendet loescht behaelt erkennt '
    'enthaelt verwendet standardmaessig zufaellig gespeichert geheimnis gehalten '
    'abschalten kanalwechsel messwert absturz zaehler mehrere gleiche falsch richtig erste '
    'letzte waehrend zwischen innerhalb sofort erneut niemals bereits '
).split())

HOST_GERMAN_WORDS = frozenset(BASE_GERMAN_WORDS) | frozenset((
    "alles gut lokal entfernt helfer auflisten versuche versuch ergebnis teile ende tot "
    "mitleser art modus nichts aktion laufende schleife abbrechen unerwartete "
    "grundoperationen einstieg".split()))


def host_source_names():
    """Read the existing host registry and versioned private tool modules."""
    with open(os.path.join(REPO, "push.py"), encoding="utf-8") as source:
        tree = ast.parse(source.read())
    host = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "HOST_TOOLS" for target in node.targets))
    return sorted(name for name in repository_files(REPO)
                  if (name in host or (name.startswith("tools/") and name.endswith(".py")))
                  and name not in _excluded_names())


def host_text_violations(source):
    """Cover host comments and strings as well as underscore-separated source words."""
    return [(number, word) for number, line in enumerate(source.splitlines(), 1)
            for word in re.split(r"[_\W]+", line.lower()) if word in HOST_GERMAN_WORDS]


def host_identifier_violations(source):
    """Check complete underscore-separated identifier components, not substrings."""
    violations = []
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Name): names = [node.id]
        elif isinstance(node, ast.arg): names = [node.arg]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): names = [node.name]
        elif isinstance(node, ast.Attribute): names = [node.attr]
        elif isinstance(node, ast.alias): names = [node.asname or node.name.split(".")[-1]]
        elif isinstance(node, ast.keyword) and node.arg: names = [node.arg]
        for name in names:
            if set(name.lower().split("_")) & HOST_GERMAN_WORDS:
                violations.append((node.lineno, name))
    return sorted(set(violations))


class TestExcludedNames(unittest.TestCase):
    """(F6) the exclusion set is built from candidates filtered by existence,
    so the public copy (which never has the upstream-only files) is not
    left referencing files it does not contain."""

    def repo_with(self, names):
        repo = temporary_directory(self, prefix="esp-rtk-lang-repo-")
        self.addCleanup(shutil.rmtree, repo, True)
        for name in names:
            path = os.path.join(repo, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w", encoding="utf-8").close()
        return repo

    def test_only_existing_candidates_are_excluded(self):
        repo = self.repo_with(["tests/test_language_policy.py"])
        self.assertEqual(_excluded_names(repo), {"tests/test_language_policy.py"})

    def test_all_candidates_excluded_when_all_are_present(self):
        repo = self.repo_with(CANDIDATE_EXCLUDED)
        self.assertEqual(_excluded_names(repo), set(CANDIDATE_EXCLUDED))


class TestCanonicalNames(unittest.TestCase):
    def test_removed_german_identifiers_do_not_return(self):
        forbidden = ("flug" + "schreiber", "werks" + "einstellung", "netzwerk" + "liste",
                     "fehler" + "log", "zugangstaste_pruefen", "zaehle_fixqualitaet",
                     "board_metriken", "netze_ordnen", "verbindung_uebernehmen")
        for relative, path in repository_sources():
            if not relative.endswith((".py", ".js")):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read().lower()
            for word in forbidden:
                self.assertNotIn(word, text, "%s contains %s" % (path, word))

    def test_production_runtime_strings_are_not_german(self):
        german = re.compile(
            r"(?:[äöüß]|\b(?:der|die|das|den|dem|des|eine?|einer|einen|einem|"
            r"und|oder|aber|wenn|dann|sonst|ohne|fuer|ueber|zur|zum|wird|"
            r"werden|bleibt|kein|keine|nicht|hier|beim|damit|geraet|"
            r"konfiguration|antwort|pruefsumme|ungueltig|fehler)\b)", re.I)
        for name, path in repository_sources():
            if not name.endswith(".py") or name.startswith("tests/"):
                continue
            with open(path, encoding="utf-8") as source:
                tree = ast.parse(source.read(), filename=path)
            docstrings = set()
            for owner in ast.walk(tree):
                if not isinstance(owner, (ast.Module, ast.ClassDef,
                                          ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if owner.body and isinstance(owner.body[0], ast.Expr):
                    value = owner.body[0].value
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        docstrings.add(id(value))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and id(node) not in docstrings):
                    self.assertIsNone(
                        german.search(node.value),
                        "%s:%s contains German runtime text" % (path, node.lineno),
                    )

    def test_all_source_text_is_english(self):
        """Reject German prose and identifiers anywhere in versioned source."""
        words = BASE_GERMAN_WORDS
        pattern = re.compile(
            r"(?:[äöüß]|\b(?:%s)\b)" % "|".join(map(re.escape, words)), re.I
        )
        violations = []
        for relative, path in repository_sources():
            with open(path, encoding="utf-8") as source:
                for line_number, line in enumerate(source, 1):
                    match = pattern.search(line)
                    if match:
                        violations.append(
                            "%s:%d: %s" % (relative, line_number, match.group(0))
                        )
        self.assertEqual([], violations, "German source text found:\n" + "\n".join(violations))

    def test_host_identifier_components_are_english(self):
        violations = []
        for relative in host_source_names():
            with open(os.path.join(REPO, relative), encoding="utf-8") as source:
                violations += [(relative, *item) for item in host_identifier_violations(source.read())]
        self.assertEqual(violations, [], "German host identifiers: %r" % violations)

    def test_host_comments_and_runtime_words_are_english(self):
        violations = []
        for relative in host_source_names():
            with open(os.path.join(REPO, relative), encoding="utf-8") as source:
                violations += [(relative, *item) for item in host_text_violations(source.read())]
        self.assertEqual(violations, [], "German host source words: %r" % violations)

    def test_host_word_gate_catches_comment_and_runtime_regressions(self):
        source = "# laufende Schleife\nlabel = 'Download-Modus'\n"
        self.assertEqual(host_text_violations(source), [(1, "laufende"), (1, "schleife"), (2, "modus")])

    def test_host_identifier_gate_catches_compound_names_without_substring_false_positives(self):
        self.assertEqual(host_identifier_violations("alles_gut = True\n"), [(1, "alles_gut")])
        self.assertEqual(host_identifier_violations("total = 1\nstart = 2\n"), [])

    def test_host_docstrings_have_readable_line_lengths(self):
        violations = []
        for relative in host_source_names():
            with open(os.path.join(REPO, relative), encoding="utf-8") as source:
                tree = ast.parse(source.read())
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    doc = ast.get_docstring(node)
                    if doc and any(len(line) > 100 for line in doc.splitlines()):
                        violations.append((relative, getattr(node, "lineno", 1)))
        self.assertEqual(violations, [], "Host docstrings exceed 100 columns: %r" % violations)


class TestTranslations(unittest.TestCase):
    @unittest.skipUnless(subprocess.run(["sh", "-c", "command -v node"],
                                        capture_output=True).returncode == 0,
                         "Node is required")
    def test_dictionaries_match_and_interpolation_is_escaped(self):
        script = r"""
const i=require('./i18n.js');
const en=Object.keys(i.dictionaries.en).sort(), de=Object.keys(i.dictionaries.de).sort();
if(JSON.stringify(en)!==JSON.stringify(de)) throw Error('dictionary mismatch');
i.setLanguage('en');
const escaped=i.t('sample',{value:'<script>'});
console.log(JSON.stringify({en,de,escaped}));
"""
        # Add the sample key equally without making the production dictionary
        # carry a test-only string: unknown keys still exercise interpolation.
        script = script.replace("const escaped=", "i.dictionaries.en.sample='{value}'; i.dictionaries.de.sample='{value}'; const escaped=")
        result = subprocess.run(["node", "-e", script], cwd=REPO,
                                text=True, capture_output=True, check=True)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["escaped"], "&lt;script&gt;")
        self.assertTrue(payload["en"])

    def test_no_unresolved_template_placeholders_in_dictionary_values(self):
        with open(os.path.join(REPO, "i18n.js"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("TODO", source)
        self.assertNotIn("TRANSLATE_ME", source)


if __name__ == "__main__":
    unittest.main()
