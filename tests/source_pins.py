# SPDX-License-Identifier: AGPL-3.0-only
"""Declaration-level source pins for protected frontend logic; no test discovery.

A pin key is "<file>|<segment>[|<segment>...]". Each segment is the start of one
construct, written as source text and compared token by token (tests/js_lexer.py),
so comments, strings, templates and regex literals never match. The first segment
is found at the top level of the file; each further segment at the top level of the
previous construct's inner block (a function, method or arrow body, or an object
literal, whose members are then matched). A construct must start exactly once
there, and its end is syntactic: the closing brace of a function, method or class
body; for a declaration or statement the ";" at its level (or an automatic
semicolon at a line break); for an object member the next "," at its level.

The digest covers the construct's exact text; a construct spanning several lines
also covers its final line break (the format of the earlier whole-line pins).

pin_mismatches compares digests. program_problems additionally reads every
src/*.js fragment in build order (they share one IIFE) and requires each binding
a pin declares to be declared exactly once and written only inside its own pin or
inside the pins its fixture lists under "writers"; members of a pinned object
literal may not be written from outside their owner's construct.
"""
import hashlib
import json
import os
from pathlib import Path
import re

from js_lexer import LexError, tokenize
from source_checks import has_internal_sources

ROOT = Path(__file__).resolve().parents[1]
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_ISSUE = re.compile(r"^#\d+$")
_SOURCE = re.compile(r"^[0-9]{2}-[a-z0-9-]+\.js$")
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??="}
DECLARE = {"const", "let", "var"}
EXPRESSION_END = {"name", "num", "str", "template", "regex"}
MUTATORS = {("Object", "assign"), ("Object", "defineProperty"), ("Object", "defineProperties"),
            ("Object", "setPrototypeOf"), ("Reflect", "set"), ("Reflect", "defineProperty"),
            ("Reflect", "deleteProperty"), ("Reflect", "setPrototypeOf")}
MUTATOR_METHODS = {"clear", "delete", "add", "set", "push", "pop", "shift", "unshift", "splice", "sort", "reverse",
                   "fill", "copyWithin"}
NOT_CALLS = {"if", "for", "while", "switch", "with", "catch", "return", "typeof", "await"}


class PinError(AssertionError):
    pass


class Source:
    """One lexed file with bracket partners and enclosing brackets per token."""

    _cache = {}

    def __init__(self, text):
        self.text = text
        self.tokens = tokenize(text)
        self.partner, self.parent, stack = {}, [], []
        for index, token in enumerate(self.tokens):
            closes = token.text in ")]}" and token.kind == "punct" or token.kind == "template" and token.text.startswith("}")
            if closes:
                self.partner[stack.pop()] = index
            self.parent.append(stack[-1] if stack else -1)
            if token.kind == "punct" and token.text in "([{" or token.kind == "template" and token.text.endswith("${"):
                stack.append(index)
        self.by_text = {}
        for index, token in enumerate(self.tokens):
            self.by_text.setdefault(token.text, []).append(index)
        self.resolved = {}
        self.declared = set()
        for index, token in enumerate(self.tokens):
            if token.kind == "name" and token.text in DECLARE and not self.is_member(index):
                self.declared.update(position for _, position in self.declarators(index))

    @classmethod
    def read(cls, path):
        path = str(path)
        text = Path(path).read_text(encoding="utf-8")
        cached = cls._cache.get(path)
        if cached is None or cached.text != text:
            cached = cls._cache[path] = cls(text)
        return cached

    def tok(self, index):
        return self.tokens[index] if 0 <= index < len(self.tokens) else None

    def text_at(self, index):
        token = self.tok(index)
        return token.text if token else None

    def is_member(self, index):
        return self.text_at(index - 1) in (".", "?.")

    # Construct boundaries -------------------------------------------------------------
    def automatic_end(self, index, depth):
        token, previous = self.tokens[index], self.tokens[index - 1]
        if not (token.newline and token.depth == depth and (previous.kind in EXPRESSION_END or previous.text in (")", "]", "}"))):
            return False
        # A template after a line break continues the expression (tagged template); "++"/"--" never
        # attach to the previous line (restricted production) and start the next statement.
        return (token.kind in ("name", "num", "str") and token.text not in ("in", "of", "instanceof")
                or token.kind == "punct" and token.text in ("++", "--"))

    def function_body(self, index):
        """Body brace of the function or class starting at index, else None."""
        j = index
        if self.text_at(j) == "async" and self.text_at(j + 1) == "function":
            j += 1
        if self.text_at(j) == "function":
            j += 1
            if self.text_at(j) == "*":
                j += 1
            if self.tok(j).kind == "name":
                j += 1
            if self.text_at(j) != "(":
                raise PinError("malformed function at %d" % self.tokens[index].start)
            j = self.partner[j] + 1
            return j if self.text_at(j) == "{" else None
        if self.text_at(j) == "class":
            depth = self.tokens[j].depth
            while not (self.text_at(j) == "{" and self.tokens[j].depth == depth):
                j += 1
            return j
        return None

    def method_body(self, index):
        j = index
        while self.text_at(j) in ("async", "get", "set", "static", "*") and self.text_at(j + 1) not in ("(", ":", ",", "}"):
            j += 1
        if self.tok(j) and self.tok(j).kind in ("name", "str", "num") and self.text_at(j + 1) == "(":
            close = self.partner[j + 1]
            if self.text_at(close + 1) == "{":
                return close + 1
        return None

    def construct_end(self, index, limit, depth, mode):
        body = self.function_body(index)
        if body is not None:
            return self.partner[body]
        if mode == "object":
            body = self.method_body(index)
            if body is not None:
                return self.partner[body]
            j = index
            while j < limit and not (self.tokens[j].depth == depth and self.tokens[j].text == ","):
                j += 1
            return j - 1
        j = index
        while j < limit:
            token = self.tokens[j]
            if token.depth == depth:
                if token.text == ";" and token.kind == "punct":
                    return j
                if j > index and self.automatic_end(j, depth):
                    return j - 1
            j += 1
        return limit - 1

    def inner(self, start, end):
        """(lo, hi, depth, mode) of the construct's inner block."""
        body = self.function_body(start)
        if body is None:
            body = self.method_body(start)
        if body is None:
            body = next((j for j in range(start, end + 1) if self.text_at(j) == "{" and self.tokens[j].kind == "punct"), None)
            if body is None:
                raise PinError("construct at %d has no inner block" % self.tokens[start].start)
            mode = "block" if self.text_at(body - 1) in ("=>", ")") else "object"
        else:
            mode = "block"
        return body + 1, self.partner[body], self.tokens[body].depth + 1, mode

    def starts_here(self, index, mode):
        previous = self.tok(index - 1)
        if previous is None:
            return True
        if mode == "object":
            return previous.text in ("{", ",")
        if previous.text in (";", "}", "{") and previous.kind == "punct":
            return True
        return self.automatic_end(index, self.tokens[index].depth)

    def locate(self, prefix, container):
        lo, hi, depth, mode = container
        try:
            wanted = [(token.kind, token.text) for token in tokenize(prefix, partial=True)]
        except LexError as error:
            raise PinError("unlexable prefix %r: %s" % (prefix, error))
        if not wanted:
            raise PinError("empty prefix")
        hits = [i for i in self.by_text.get(wanted[0][1], ()) if lo <= i <= hi - len(wanted)
                and self.tokens[i].depth == depth and self.starts_here(i, mode)
                and [(token.kind, token.text) for token in self.tokens[i:i + len(wanted)]] == wanted]
        if len(hits) != 1:
            raise PinError("%r must start exactly one construct here (found %d)" % (prefix, len(hits)))
        start = hits[0]
        end = self.construct_end(start, hi, depth, mode)
        if mode == "object":
            name = self.member_name(start)
            same = [i for i in range(lo, hi) if self.tokens[i].depth == depth and self.text_at(i - 1) in ("{", ",")
                    and self.member_name(i) == name]
            if name and len(same) != 1:
                raise PinError("member %r is defined %d times" % (name, len(same)))
            # Computed or spread members could redefine a pinned member under another spelling.
            hidden = [self.tokens[i].start for i in range(lo, hi) if self.tokens[i].depth == depth
                      and self.text_at(i - 1) in ("{", ",") and (self.text_at(i) in ("[", "...") or self.text_at(i) in
                                                                  ("get", "set", "async", "static", "*") and self.text_at(i + 1) == "[")]
            if hidden:
                raise PinError("object with pinned members has computed or spread members at %s" % hidden)
        return start, end, mode

    def member_name(self, index):
        j = index
        while self.text_at(j) in ("async", "get", "set", "static", "*") and self.text_at(j + 1) not in ("(", ":", ",", "}"):
            j += 1
        token = self.tok(j)
        if token and token.kind in ("name", "str") and self.text_at(j + 1) in ("(", ":", ",", "}", "="):
            return token.text.strip("'\"")
        return None

    def construct_text(self, start, end):
        text = self.text[self.tokens[start].start:self.tokens[end].end]
        return text + "\n" if "\n" in text else text

    # Bindings ---------------------------------------------------------------------------
    def declarators(self, index):
        """(name, token index) declared by the const/let/var keyword at index."""
        depth, j, out = self.tokens[index].depth, index + 1, []
        while j < len(self.tokens):
            token = self.tokens[j]
            if token.kind == "name":
                out.append((token.text, j))
                j += 1
            elif token.text in ("{", "["):
                out.extend(self.pattern_names(j, self.partner[j]))
                j = self.partner[j] + 1
            else:
                break
            while j < len(self.tokens):
                token = self.tokens[j]
                if token.depth < depth or token.depth == depth and (
                        token.text in (",", ";") or token.text in ("of", "in") or self.automatic_end(j, depth)):
                    break
                j += 1
            if self.text_at(j) != "," or self.tokens[j].depth != depth:
                break
            j += 1
        return out

    def pattern_names(self, open_index, close_index):
        return [(self.tokens[j].text, j) for j in range(open_index + 1, close_index)
                if self.tokens[j].kind == "name" and self.text_at(j + 1) in (",", "}", "]", "=")
                and self.text_at(j - 1) not in (".", "?.", "=")]

    def construct_names(self, start, end):
        token = self.tokens[start]
        j = start + 1 if token.text == "async" else start
        if self.text_at(j) in ("function", "class"):
            j += 1
            if self.text_at(j) == "*":
                j += 1
            return [self.tokens[j].text] if self.tokens[j].kind == "name" else []
        if token.text in DECLARE:
            return [name for name, _ in self.declarators(start)]
        return []

    def is_parameter_paren(self, index):
        close = self.partner.get(index)
        if close is None:
            return False
        before = self.tok(index - 1)
        if self.text_at(close + 1) == "=>":
            return True
        if before and before.text in ("function", "catch"):
            return True
        if before and before.kind == "name" and before.text not in NOT_CALLS and self.text_at(close + 1) == "{":
            return self.text_at(index - 2) in ("function", "*", "{", ",", "}", ";", "async", "get", "set", "static") or self.tok(index - 2) is None
        return False

    def is_declaration(self, index):
        previous = self.text_at(index - 1)
        if previous in ("function", "class") or previous == "*" and self.text_at(index - 2) == "function":
            return True
        if index in self.declared:
            return True
        if self.is_member(index):
            return False
        if self.text_at(index + 1) == "=>":
            return True
        parent = self.parent[index]
        while parent >= 0 and self.text_at(parent) in ("{", "[") and self.text_at(parent - 1) not in ("=>", ")"):
            parent = self.parent[parent]
        if parent >= 0 and self.text_at(parent) == "(" and self.is_parameter_paren(parent):
            return previous in ("(", ",", "...", ":", "{", "[") and self.text_at(index + 1) in (",", ")", "=", "}", "]")
        return False

    def write_kind(self, index):
        """Why the binding reference at index writes, or None."""
        t, previous = self.tokens, self.text_at(index - 1)
        following = self.text_at(index + 1)
        opened, closed = index - 1, index + 1
        while self.text_at(opened) == "(" and self.partner.get(opened) == closed:
            if self.text_at(closed + 1) in ASSIGN or self.text_at(closed + 1) in ("++", "--"):
                return "parenthesised assignment"
            opened, closed = opened - 1, closed + 1
        if following in ASSIGN and t[index + 1].kind == "punct":
            return "assignment"
        if following in ("++", "--") or previous in ("++", "--"):
            return "update"
        j, moved = index + 1, False
        while j < len(t):
            if t[j].text in (".", "?.") and self.tok(j + 1) and t[j + 1].kind == "name":
                j, moved = j + 2, True
            elif t[j].text == "[" and t[j].kind == "punct":
                j, moved = self.partner[j] + 1, True
            else:
                break
        if moved and (self.text_at(j) in ASSIGN or self.text_at(j) in ("++", "--") or previous in ("delete", "++", "--")):
            return "member write"
        if moved and self.text_at(j) == "(":
            method = self.text_at(j - 1)
            if method in MUTATOR_METHODS and self.text_at(j - 2) in (".", "?."):
                return "mutator method " + method
            if self.text_at(j - 1) == "]":
                return "computed call"
        if previous == "(" and (self.text_at(index - 4), self.text_at(index - 2)) in MUTATORS and self.text_at(index - 3) == ".":
            return "mutator call"
        if previous == "(" and self.text_at(index - 2) == "for" and following in ("of", "in"):
            return "loop target"
        parent = self.parent[index]
        while parent >= 0 and self.text_at(parent) in ("{", "["):
            close = self.partner[parent]
            if self.text_at(close + 1) == "=" and self.text_at(parent - 1) not in DECLARE:
                if following in (",", "}", "]", "=") and previous not in (".", "?."):
                    return "destructuring target"
            parent = self.parent[parent]
        return None


def fragments(root):
    """The src/*.js fragments of the app bundle in build order (push.py)."""
    names = sorted(name for name in os.listdir(Path(root) / "src") if _SOURCE.match(name))
    return ["src/" + name for name in names]


def resolve(key, root=ROOT):
    """(source, [(start, end, mode) per segment]) for one pin key."""
    name, *segments = key.split("|")
    if not segments or not all(segments):
        raise PinError("pin key must be <file>|<segment>[|<segment>...]: %r" % key)
    try:
        source = Source.read(Path(root) / name)
    except LexError as error:
        raise PinError("%s: %s" % (name, error))
    cached = source.resolved.get(tuple(segments))
    if cached is not None:
        return source, cached
    container, chain = (0, len(source.tokens), 0, "block"), []
    for index, segment in enumerate(segments):
        start, end, mode = source.locate(segment, container)
        chain.append((start, end, mode))
        if index + 1 < len(segments):
            container = source.inner(start, end)
    source.resolved[tuple(segments)] = chain
    return source, chain


def pin_source(key, root=ROOT):
    source, chain = resolve(key, root)
    return source.construct_text(*chain[-1][:2])


def pin_digest(key, root=ROOT):
    return hashlib.sha256(pin_source(key, root).encode("utf-8")).hexdigest()


def pin_mismatches(fixture, root=ROOT):
    """Keys of fixture["pins"] whose construct changed or no longer starts exactly once."""
    failed = []
    for key, digest in fixture["pins"].items():
        try:
            actual = pin_digest(key, root)
        except (PinError, OSError):
            actual = None
        if actual != digest:
            failed.append(key)
    return failed


def program_problems(fixture, root=ROOT):
    """Bindings declared by pins: one declaration, no writes outside the allowed pins."""
    problems, files = [], fragments(root)
    if not files:
        return ["no src/*.js fragments under %s" % root]
    try:
        program = {name: Source.read(Path(root) / name) for name in files}
    except LexError as error:
        return ["program does not lex: %s" % error]
    ranges, protected, const_binding = {}, {}, {}
    for key in fixture["pins"]:
        try:
            source, chain = resolve(key, root)
        except (PinError, OSError) as error:
            problems.append("%s: %s" % (key, error))
            continue
        name = key.partition("|")[0]
        start, end, mode = chain[-1]
        ranges[key] = (name, source.tokens[start].start, source.tokens[end].end)
        top = (name, source.tokens[chain[0][0]].start, source.tokens[chain[0][1]].end)
        scope = None if len(chain) == 1 else top
        for binding in source.construct_names(start, end) if mode != "object" else []:
            protected[(binding, scope)] = (key, ranges[key])
            const_binding[(binding, scope)] = source.text_at(start) == "const"
        if len(chain) > 1:
            # The owner of nested pins (ui, shell, mountConfiguration ...): one declaration, no outside writes.
            for binding in source.construct_names(chain[0][0], chain[0][1]):
                protected.setdefault((binding, None), (key, top))
    writers = fixture.get("writers", {})
    for binding, keys in writers.items():
        for key in keys:
            if key not in fixture["pins"]:
                problems.append("writer %s of %s is not pinned" % (key, binding))

    def inside(name, position, allowed):
        return any(name == file and start <= position < end for file, start, end in allowed)

    registries = fixture.get("registries", {})
    for binding, entry in registries.items():
        if not set(entry.get("methods", [])) <= MUTATOR_METHODS or not str(entry.get("reason", "")).strip():
            problems.append("registry %s needs mutator methods and a reason" % binding)

    def judged(source, name, index, binding, scope, allowed):
        kind = source.write_kind(index)
        if kind and scope and (kind in ("member write", "mutator call", "computed call") or kind.startswith("mutator method")):
            return None  # function-local bindings are mostly DOM nodes and arrays; their rebinding is what counts
        if kind and kind.startswith("mutator method ") and kind.split()[-1] in registries.get(binding, {}).get("methods", []):
            return None  # a registry's own add/delete API (fixture "registries")
        if kind and not inside(name, source.tokens[index].start, allowed):
            return kind
        return None

    for (binding, scope), (key, own) in sorted(protected.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        allowed = [own] + [ranges[k] for k in writers.get(binding, []) if k in ranges]
        declarations = []
        for name, source in program.items():
            if scope and name != scope[0]:
                continue
            for index in source.by_text.get(binding, ()):
                token = source.tokens[index]
                if token.kind != "name" or source.is_member(index):
                    continue
                if scope and not scope[1] <= token.start < scope[2]:
                    continue
                if source.is_declaration(index):
                    declarations.append((name, token.start))
                    continue
                kind = judged(source, name, index, binding, scope, allowed)
                if kind:
                    problems.append("%s: %s of %s at %s:%d outside its pins" % (key, kind, binding, name, token.start))
                if scope or not const_binding.get((binding, scope)):
                    continue
                # Best effort for tables and registries (const): a plain alias (const|let|var x=<binding>)
                # whose members are written or which a mutator method changes in the same file.
                if source.text_at(index - 1) == "=" and source.text_at(index - 3) in DECLARE \
                        and source.tok(index - 2).kind == "name" and (source.text_at(index + 1) in (";", ",", None)
                                                                     or source.automatic_end(index + 1, token.depth)):
                    alias = source.text_at(index - 2)
                    for other in source.by_text.get(alias, ()):
                        if other != index - 2 and not source.is_member(other) and source.tokens[other].kind == "name":
                            kind = judged(source, name, other, binding, None, allowed)
                            if kind and kind not in ("assignment", "update", "parenthesised assignment", "loop target",
                                                     "destructuring target"):
                                problems.append("%s: %s of %s through its alias %s at %s:%d" % (
                                    key, kind, binding, alias, name, source.tokens[other].start))
        if len(declarations) != 1 or not inside(declarations[0][0], declarations[0][1], [own]):
            problems.append("%s: %s must be declared exactly once, inside its pin (found %s)" % (key, binding, declarations))
    return sorted(set(problems))


def owner_problems(fixture, root=ROOT):
    """Provenance rules of fixture["function_owners"] (one entry per pinned or released file).

    Every entry names the reviewed source commit and a reason. baseline_sha256 keeps the retired
    whole-file digest; an entry with "delegate" stays whole-file pinned by that fixture at exactly
    this digest; an entry without pins and without delegate releases a presentation-only file."""
    problems = []
    owners = fixture["function_owners"]
    pinned = {key.partition("|")[0] for key in fixture["pins"]}
    for name in sorted(pinned - set(owners)):
        problems.append("%s: pinned without a function_owners entry" % name)
    for name, owner in owners.items():
        if not _COMMIT.match(owner.get("source", "")):
            problems.append("%s: source must be a full commit id" % name)
        if not str(owner.get("reason", "")).strip():
            problems.append("%s: reason missing" % name)
        baseline = owner.get("baseline_sha256")
        if baseline is not None and not _SHA256.match(baseline):
            problems.append("%s: baseline_sha256 malformed" % name)
        delegate = owner.get("delegate")
        if delegate:
            if name in pinned:
                problems.append("%s: delegated files carry no own pins" % name)
            other = json.loads((Path(root) / delegate).read_text(encoding="utf-8"))
            if baseline is None or other.get("sha256", {}).get(name) != baseline:
                problems.append("%s: %s no longer pins the whole file at baseline_sha256" % (name, delegate))
        elif name not in pinned and baseline is None:
            problems.append("%s: a released file must keep its retired baseline_sha256" % name)
    return problems


def successor_problems(fixture, root=ROOT, *, require_plan=True):
    """Validate release metadata and, in development trees, its references to committed plans."""
    problems = []
    for key, entry in fixture.get("released_with_successor", {}).items():
        try:
            resolve(key, root)
        except (PinError, OSError) as error:
            problems.append("%s: released construct not found (drop the entry once its lane removed it): %s" % (key, error))
        if set(entry) != {"issue", "plan", "tests"}:
            problems.append("%s: entry must have exactly issue, plan and tests" % key)
        if not _ISSUE.match(str(entry.get("issue", ""))):
            problems.append("%s: issue must look like #123" % key)
        plan = str(entry.get("plan", ""))
        path = Path(root) / plan
        if (not plan.startswith("docs/internal/superpowers/plans/") or not plan.endswith(".md")
                or (require_plan and not path.is_file())):
            problems.append("%s: plan must be a committed plan file" % key)
            continue
        text = path.read_text(encoding="utf-8") if require_plan else None
        tests = entry.get("tests")
        if not tests or not isinstance(tests, list):
            problems.append("%s: successor tests missing" % key)
            continue
        for test in tests:
            if not isinstance(test, str) or not re.fullmatch(r"test_[a-z0-9_]+", test):
                problems.append("%s: successor %r is not a test name" % (key, test))
            elif text is not None and not re.search(r"(?<![a-z0-9_])%s(?![a-z0-9_])" % re.escape(test), text):
                problems.append("%s: successor %s does not occur in %s" % (key, test, plan))
        if key in fixture["pins"]:
            problems.append("%s: is pinned and released at once" % key)
    return problems


def assert_function_pins(case, fixture, root=ROOT):
    case.assertEqual(owner_problems(fixture, root), [])
    case.assertEqual(pin_mismatches(fixture, root), [])
    case.assertEqual(program_problems(fixture, root), [])
    case.assertEqual(successor_problems(fixture, root, require_plan=has_internal_sources(root)), [])


FORBIDDEN_FOLDERS = ("src", "i18n")
DOCUMENT_WRITERS = {"write", "writeln"}
PROTOTYPE_MUTATORS = {"defineProperty", "defineProperties", "assign", "set", "setPrototypeOf"}


def forbidden_constructs(root=ROOT, allowed=()):
    """Constructs the redesign may not introduce anywhere in src/*.js and i18n/*.js.

    eval, the Function constructor, with, prototype mutation (assignment, Object/Reflect
    mutators on X.prototype), setPrototypeOf, __proto__, optional/computed access to (or
    aliasing of) Object and Reflect, writes to store.state outside src/15-store-api.js,
    document.write, and (through the lexer) HTML-like comments and hashbangs. allowed maps
    (file, rule) to the exact number of existing occurrences; each needs a reason where it
    is declared."""
    found = []
    for folder in FORBIDDEN_FOLDERS:
        directory = Path(root) / folder
        if not directory.is_dir():
            continue
        for entry in sorted(os.listdir(directory)):
            if entry.endswith(".js") and (directory / entry).is_file():
                found += _forbidden_in(folder + "/" + entry, Path(root) / folder / entry)
    out = []
    for (name, rule), count in sorted(dict(allowed).items()):
        hits = [item for item in found if item[0] == name and item[2] == rule]
        if len(hits) != count:
            out.append((name, -1, "allow-listed %s expected %d time(s), found %d" % (rule, count, len(hits))))
    return out + [item for item in found if (item[0], item[2]) not in dict(allowed)]


def _forbidden_in(name, path):
    found = []
    try:
        source = Source.read(path)
    except LexError as error:
        return [(name, 0, "unlexable, HTML-like comment or hashbang: %s" % error)]
    t = source.tokens

    def hit(index, rule):
        found.append((name, t[index].start, rule))

    for index, token in enumerate(t):
        if token.kind != "name":
            continue
        text, following = token.text, source.text_at(index + 1)
        if text == "prototype" and source.is_member(index):
            j = index + 1
            while j < len(t) and (t[j].text in (".", "?.") and source.tok(j + 1) and t[j + 1].kind == "name"
                                  or t[j].text == "[" and t[j].kind == "punct"):
                j = source.partner[j] + 1 if t[j].text == "[" else j + 2
            if j > index + 1 and (source.text_at(j) in ASSIGN or source.text_at(j) in ("++", "--")) \
                    or following in ASSIGN:
                hit(index, "prototype mutation")
            continue
        if source.is_member(index):
            if text == "__proto__":
                hit(index, "__proto__")
            continue
        if text == "eval":
            hit(index, "eval")
        elif text == "Function" and not (following == "." and source.text_at(index + 2) == "prototype"
                                         and source.text_at(index + 3) == "."
                                         and source.text_at(index + 4) in ("call", "toString")):
            hit(index, "Function constructor")
        elif text == "with" and following == "(":
            hit(index, "with")
        elif text in ("Object", "Reflect"):
            if following in ("?.", "["):
                hit(index, "optional or computed %s access" % text)
            elif following != ".":
                hit(index, "%s used as a value" % text)
            elif source.text_at(index + 2) == "setPrototypeOf":
                hit(index, "setPrototypeOf")
            elif source.text_at(index + 2) in PROTOTYPE_MUTATORS and source.text_at(index + 3) == "(":
                close = source.partner.get(index + 3, index + 3)
                depth = t[index + 3].depth + 1
                first = []
                for item in t[index + 4:close]:
                    if item.text == "," and item.depth == depth:
                        break
                    first.append(item.text)
                if "prototype" in first or "__proto__" in first:
                    hit(index, "prototype mutation")
        elif text == "__proto__":
            hit(index, "__proto__")
        elif text == "document" and following == "." and source.text_at(index + 2) in DOCUMENT_WRITERS:
            hit(index, "document.write")
        elif text == "store" and following == "." and source.text_at(index + 2) == "state" and name != "src/15-store-api.js":
            kind = source.write_kind(index)
            if kind and kind not in ("assignment", "update", "parenthesised assignment"):
                hit(index, "store.state write")
    return found
