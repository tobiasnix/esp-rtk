# SPDX-License-Identifier: AGPL-3.0-only
"""Executable source contracts of the #138 data-safety wave (D16); helpers in source_checks."""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import host_fakes  # noqa: F401 - blocks real serial access in host tests (push)
import ast
import os
import re
import unittest

import push
from source_checks import repository_files

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# A name that holds an identifier: id, project_id, archive_ids, the "id" key, ...
_ID_NAME = re.compile(r"(?:^|_)ids?$")
# JavaScript that would read the second or the counter of an identifier: a
# capture of the eight second digits between hyphens, parseInt(…, 16) of an
# id-like name, a hyphen split or a negative slice of one. A format check
# (a regex without that capture, .test()) is no parse.
_JS_ID_PARSE = (re.compile(r"-\(\[0-9a-f\]\{8\}\)-"),
                re.compile(r"parseInt\(\s*[\w.$\[\]\"']*(?:I[dD]|[a-z_]id)\b[^;\n]*,\s*16\s*\)"),
                re.compile(r"(?:I[dD]|\b[a-z_]*id)\??\.(?:split|slice|substring|substr)\(\s*"
                           r"(?:[\"']-[\"']|-\d)"))


def _id_like(node, aliases):
    for item in ast.walk(node):
        if isinstance(item, ast.Name) and (_ID_NAME.search(item.id) or item.id in aliases):
            return True
        if isinstance(item, ast.Attribute) and _ID_NAME.search(item.attr):
            return True
        if (isinstance(item, ast.Constant) and isinstance(item.value, str) and
                _ID_NAME.search(item.value)):
            return True
    return False


def _hex_base(call):
    """True for int(x, 16) and int(x, base=16)."""
    if len(call.args) == 2:
        base = call.args[1]
    else:
        base = next((keyword.value for keyword in call.keywords if keyword.arg == "base"), None)
    return isinstance(base, ast.Constant) and base.value == 16


def _identifier_parses(tree):
    """(function, line) of every known way to read an identifier's fields.

    A hex int() or a '-' split (split, rsplit, partition, rpartition) of an
    id-like name, of an "id" key or of a local alias assigned from one. A
    heuristic over known patterns: passing it is no proof that nothing reads
    an identifier's time."""
    found = []
    scopes = [node for node in ast.walk(tree)
              if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))] + [tree]
    seen = set()
    for scope in scopes:
        aliases = set()
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign) and _id_like(node.value, aliases):
                aliases.update(target.id for target in node.targets
                               if isinstance(target, ast.Name))
        for node in ast.walk(scope):
            if not isinstance(node, ast.Call) or id(node) in seen:
                continue
            func = node.func
            hex_int = (isinstance(func, ast.Name) and func.id == "int" and node.args and
                       _hex_base(node) and _id_like(node.args[0], aliases))
            split = (isinstance(func, ast.Attribute) and
                     func.attr in ("split", "rsplit", "partition", "rpartition") and
                     node.args and isinstance(node.args[0], ast.Constant) and
                     node.args[0].value == "-" and _id_like(func.value, aliases))
            if hex_int or split:
                seen.add(id(node))
                found.append((getattr(scope, "name", None), node.lineno))
    return sorted(found, key=lambda item: item[1])


class IdentifierTimeContracts(unittest.TestCase):
    """#133 D7: identifiers ahead of the clock change nothing, because nothing reads their time.

    The check finds no KNOWN pattern of reading an identifier's time in board
    code, tests and the UI sources; it is a heuristic, not a proof of absence.
    The one intended reader is tracking.core's _note_id/_hex4, which orders
    identifiers by their fields and never compares a second with the clock."""

    def test_no_board_code_parses_the_time_of_an_identifier(self):
        files = repository_files(REPO)
        python = sorted(set(name for name in push.BOARD_FILES if name.endswith(".py")) |
                        set(name for name in files
                            if name.startswith("tests/") and name.endswith(".py")))
        parses = []
        for name in python:
            with open(os.path.join(REPO, name), encoding="utf-8") as source:
                tree = ast.parse(source.read())
            parses += [(name, function, line) for function, line in _identifier_parses(tree)]
        self.assertEqual(parses, [])
        scripts = [name for name in files if name.endswith(".js") and
                   (name.startswith("src/") or name == "qr.js")]
        self.assertGreater(len(scripts), 30)
        for name in scripts:
            with open(os.path.join(REPO, name), encoding="utf-8") as source:
                text = source.read()
            for pattern in _JS_ID_PARSE:
                self.assertIsNone(pattern.search(text), (name, pattern.pattern))

    def test_the_contract_finds_the_known_python_patterns(self):
        tree = ast.parse(
            "def f(point):\n    return int(point['id'][-13:-5], 16)\n"
            "def g(line_id):\n    return line_id.split('-')\n"
            "def h(project_id):\n    return int(project_id[-13:-5], base=16)\n"
            "def k(point):\n    value = point['id']\n    return int(value[-13:-5], 16)\n")
        self.assertEqual(_identifier_parses(tree), [("f", 2), ("g", 4), ("h", 6), ("k", 9)])

    def test_the_contract_leaves_unrelated_python_alone(self):
        tree = ast.parse("def h(size, version):\n    a = int(size[:4], 16)\n"
                         "    b = version.split('-')\n    return '2026-11-11'.split('-'), a, b\n")
        self.assertEqual(_identifier_parses(tree), [])

    def test_the_contract_finds_the_known_script_patterns(self):
        for text in (r"const m=/^project-([0-9a-f]{8})-([0-9a-f]{4})$/.exec(v);",
                     "parseInt(id.slice(-13,-5),16)", "parseInt(projectId.slice(-13,-5),16)",
                     'const parts=projectId.split("-");', "const s=line.id.slice(-13);"):
            with self.subTest(text):
                self.assertTrue(any(p.search(text) for p in _JS_ID_PARSE))

    def test_the_contract_leaves_format_checks_and_unrelated_scripts_alone(self):
        for text in (r"if(/^project-[0-9a-f]{8}-[0-9a-f]{4}$/.test(value))ok();",
                     'const day=date.split("-");', "parseInt(size,16)",
                     r"boot=/^([0-9a-f]{8})-\d+$/.exec(revision)"):
            with self.subTest(text):
                self.assertFalse(any(p.search(text) for p in _JS_ID_PARSE))


if __name__ == "__main__":
    unittest.main()
