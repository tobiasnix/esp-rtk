# SPDX-License-Identifier: AGPL-3.0-only
"""A small JavaScript lexer for source pins; no test discovery.

It knows exactly what the pin checks need: comments, single/double-quoted strings,
template literals with nested ${...} code, regular expression literals, names,
numbers and punctuators, each with its source range and bracket depth. Code inside
${...} is lexed as code. Bracket kinds (block, object literal, function or class
body, condition head) decide regex versus division (see tokenize); where they
cannot, LexError is raised instead of guessing. No grammar beyond that.
"""
from collections import namedtuple
import re

Token = namedtuple("Token", "kind text start end depth newline")
"""kind: name, num, str, template, regex, punct; depth: bracket depth before the token;
newline: a line break separates it from the previous significant token."""

PUNCTUATORS = sorted("""
>>>= ... === !== **= <<= >>= >>> &&= ||= ??= => == != <= >= && || ?? ?. ++ -- += -= *= /= %= &= |= ^= ** << >>
{ } ( ) [ ] ; , < > + - * / % & | ^ ! ~ ? : = . @ #
""".split(), key=len, reverse=True)
NAME = re.compile(r"[A-Za-z_$\u0080-￿][\w$\u0080-￿]*")
NUMBER = re.compile(r"(?:0[xXoObB][0-9a-fA-F_]+|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?)n?")
REGEX_AFTER_KEYWORDS = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case",
                        "do", "else", "yield", "await", "extends"}
CONTROL = {"if", "while", "for", "with", "switch", "catch"}
BLOCK_AFTER_NAMES = {"else", "do", "try", "finally", "static"}
OPEN, CLOSE = "([{", ")]}"
OPENER = {"(": "(", "condition": "(", "params": "(", "declaration": "(", "[": "[", "${": "${"}


class LexError(ValueError):
    pass


def _property(tokens, index):
    return index > 0 and tokens[index - 1].kind == "punct" and tokens[index - 1].text in (".", "?.")


def tokenize(text, partial=False):
    """Significant tokens of text (comments and whitespace dropped); raises LexError.

    "/" starts a regex only at the start, after an operator, an opening bracket, ",", ";",
    ":", "=>", the ")" of an if/while/for/with/switch/catch head, the "}" of a block
    statement, or the keywords return/typeof/instanceof/in/of/new/delete/void/throw/case/
    do/else/yield/await (not as property names). It is division after ")", "]", a name, a
    number, a string, a regex, a template end, "++"/"--" and the "}" of an object literal.
    After the "}" of a function, arrow or class body LexError is raised: the lexer never
    guesses. HTML-like comments, a hashbang and escaped identifiers are rejected as well.
    partial accepts brackets left open at the end (a pin prefix such as "function f(")."""
    tokens, stack, pending, i, n = [], [], [0], 0, len(text)
    state = {"newline": False, "closed": None, "colon": None}

    if text.startswith("#!"):
        raise LexError("hashbang is not allowed")

    def emit(kind, start, end, closes=None):
        tokens.append(Token(kind, text[start:end], start, end, len(stack), state["newline"]))
        state["newline"], state["closed"] = False, closes

    def last():
        return tokens[-1] if tokens else None

    def regex_allowed():
        token = last()
        if token is None:
            return True
        if token.kind == "template":
            return token.text.endswith("${")
        if token.kind in ("num", "str", "regex"):
            return False
        if token.kind == "name":
            return token.text in REGEX_AFTER_KEYWORDS and not _property(tokens, len(tokens) - 1)
        if token.text == ")":
            return state["closed"] == "condition"
        if token.text == "]":
            return False
        if token.text == "}":
            if state["closed"] == "object":
                return False
            if state["closed"] == "block":
                return True
            raise LexError("cannot classify '/' after a %s body at %d" % (state["closed"], i))
        return token.text not in ("++", "--")

    def brace_kind():
        token = last()
        if token is None or token.kind == "punct" and token.text in (";", "{", "}"):
            return "block"
        if token.kind == "punct" and token.text == "=>":
            return "arrow"
        if token.kind == "punct" and token.text == ")":
            return "function" if state["closed"] == "params" else "block"
        if token.kind == "punct" and token.text == ":":
            ternary = state["colon"] == "ternary"
            return "object" if ternary or stack and stack[-1] not in ("block", "function", "arrow", "class") else "block"
        if token.kind == "name" and not _property(tokens, len(tokens) - 1):
            if token.text in BLOCK_AFTER_NAMES:
                return "block"
            if token.text not in REGEX_AFTER_KEYWORDS:
                return "class"
        return "object"

    def paren_kind():
        token = last()
        if token is not None and token.kind == "name" and not _property(tokens, len(tokens) - 1):
            if token.text in CONTROL:
                return "condition"
            before = tokens[-2] if len(tokens) > 1 else None
            if token.text == "function" or before is not None and before.text in ("function", "*"):
                k = len(tokens) - 1
                while k > 0 and tokens[k].text != "function":
                    k -= 1
                if k > 0 and tokens[k - 1].text == "async":
                    k -= 1
                statement = k == 0 or tokens[k - 1].kind == "punct" and tokens[k - 1].text in (";", "{", "}")
                return "declaration" if statement else "params"
        return "("

    def template(start):
        """Scan template characters from start (after ` or }) to the closing ` or ${."""
        j = start
        while j < n:
            c = text[j]
            if c == "\\":
                j += 2
                continue
            if c == "`":
                return j + 1, False
            if c == "$" and text.startswith("${", j):
                return j + 2, True
            j += 1
        raise LexError("unterminated template literal")

    def open_bracket(kind):
        stack.append(kind)
        pending.append(0)

    while i < n:
        c = text[i]
        if c in " \t\r\f\v﻿ ":
            i += 1
        elif c in "\n  ":
            state["newline"], i = True, i + 1
        elif text.startswith("<!--", i) or text.startswith("-->", i) and (state["newline"] or not tokens):
            raise LexError("HTML-like comment at %d is not allowed" % i)
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise LexError("unterminated block comment")
            if "\n" in text[i:end]:
                state["newline"] = True
            i = end + 2
        elif c in "'\"":
            j = i + 1
            while j < n and text[j] != c:
                if text[j] == "\n":
                    raise LexError("line break in string literal")
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                raise LexError("unterminated string literal")
            emit("str", i, j + 1)
            i = j + 1
        elif c == "`":
            end, opened = template(i + 1)
            emit("template", i, end)
            if opened:
                open_bracket("${")
            i = end
        elif c == "}" and stack and stack[-1] == "${":
            stack.pop()
            pending.pop()
            end, opened = template(i + 1)
            emit("template", i, end)
            if opened:
                open_bracket("${")
            i = end
        elif c == "/" and regex_allowed():
            j, in_class = i + 1, False
            while j < n:
                d = text[j]
                if d == "\n":
                    raise LexError("line break in regex literal at %d" % i)
                if d == "\\":
                    j += 2
                    continue
                if d == "[":
                    in_class = True
                elif d == "]":
                    in_class = False
                elif d == "/" and not in_class:
                    break
                j += 1
            if j >= n:
                raise LexError("unterminated regex literal")
            j += 1
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            emit("regex", i, j)
            i = j
        elif NAME.match(text, i):
            end = NAME.match(text, i).end()
            emit("name", i, end)
            i = end
        elif c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()):
            end = NUMBER.match(text, i).end()
            emit("num", i, end)
            i = end
        else:
            punct = next((p for p in PUNCTUATORS if text.startswith(p, i)), None)
            if punct == "?." and i + 2 < n and text[i + 2].isdigit():
                punct = "?"
            if punct is None:
                raise LexError("unexpected character %r at %d" % (c, i))
            if punct in CLOSE:
                expected = OPEN[CLOSE.index(punct)]
                if not stack or OPENER.get(stack[-1], "{") != expected:
                    raise LexError("unbalanced %r at %d" % (punct, i))
                kind = stack.pop()
                pending.pop()
                emit("punct", i, i + 1, kind)
            else:
                kind = paren_kind() if punct == "(" else brace_kind() if punct == "{" else "[" if punct == "[" else None
                if punct == "?":
                    pending[-1] += 1
                elif punct == ":":
                    state["colon"] = "ternary" if pending[-1] else "label"
                    pending[-1] = max(0, pending[-1] - 1)
                emit("punct", i, i + len(punct))
                if kind:
                    open_bracket(kind)
            i += len(punct)
    if stack and not partial:
        raise LexError("unclosed %r at end of source" % stack[-1])
    return tokens


def matching(tokens, index):
    """Index of the token closing the bracket at tokens[index] (or ending its ${...})."""
    depth = tokens[index].depth
    for j in range(index + 1, len(tokens)):
        if tokens[j].depth == depth and (tokens[j].text in CLOSE or tokens[j].kind == "template"):
            return j
    raise LexError("no closing bracket for %r at %d" % (tokens[index].text, tokens[index].start))
