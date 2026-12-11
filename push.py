#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Upload a file or folder to a MicroPython board.

Usage: python3 push.py SOURCE PORT [options]
       python3 push.py [FOLDER] --build-only [--check]

PORT is required; auto explicitly requests discovery. A build project contains
src/, assets.py, and push.py. Its browser assets are built before opening the
board, and only BOARD_FILES are transferred. Other folders are copied unchanged
and require --yes. Single files keep their package path when listed in BOARD_FILES.

Written files are verified by SHA-256; identical files are always skipped.
--skip-unchanged is deprecated and remains accepted with a warning for one release.
--wdt-timeout SEC selects the watchdog deadline during transfer (default: 90).
--keep leaves the application paused instead of restarting after the transfer.

Changed browser assets in a build-project folder need a new ASSET_VERSION.
--allow-stale-asset-version overrides that guard for development. assets.py is
written last, after earlier files have passed verification. Incomplete packages
are refused before any board command; a failed package checksum stops the push.
Retired module files are removed after their package replacements are verified.

--build-only requires no port and never opens the device. Its default folder is
beside this script. --check writes nothing and returns 1 for stale build output.
Argument errors return 2; failed operations or verification return 1."""
import argparse
import ast
import base64
import binascii
import bisect
import gzip
import hashlib
import json
import os
import re
import sys
import zlib

from rawrepl import DEFAULT_WDT_TIMEOUT_MS, with_retry

# Each chunk requires a complete Raw REPL round trip. A 1024-byte chunk
# reduces the former 256-byte transfer from about 190 round trips to 48.
CHUNK = 1024

OPTIONS = ("--keep", "--skip-unchanged", "--build-only", "--check",
           "--allow-stale-asset-version")

# Only these files form the application on the board. Host tools, tests, backups,
# documentation and firmware binaries may not get into the flash when conveniently
# called ``push.py .``.
BOARD_FILES = (
    "boot.py", "fsutil.py", "access.py", "identity.py", "discovery.py", "cfg_validation.py",
    "cfg_boot.py", "cfg_factory.py", "cfg_store.py", "cfg_logging.py",
    "cfg.py", "state/receiver.py", "state/link.py", "state/system.py", "state/storage.py",
    "state/transport.py", "state/__init__.py", "gnss.py", "geo.py", "net.py", "ntrip_source.py", "fanout.py", "esptel.py", "ble.py",
    "qr.js", "i18n.js", "i18n.js.gz", "i18n-pl.json", "i18n-pl.json.gz",
    "app.css", "app.css.gz", "app.js", "app.js.gz", "changelog.txt", "changelog.txt.gz",
    "fonts/fira-sans-400.woff2", "fonts/fira-sans-600.woff2", "fonts/fira-code-600.woff2",
    "fonts/OFL-Sans.txt", "fonts/OFL-Code.txt",
    "assets.py", "ui.py", "web_routing.py", "events.py", "web.py", "main.py",
    "pointstore.py", "tracking/common.py", "tracking/guards.py", "tracking/frames.py",
    "tracking/validation.py", "tracking/fixes.py", "tracking/model.py", "tracking/journal.py",
    "tracking/archive.py", "tracking/restore.py", "tracking/reactivation.py", "tracking/summary.py", "tracking/exports.py",
    "tracking/recording.py", "tracking/core.py", "tracking/__init__.py",
    "measurement.py", "capture.py", "parallel_benchmark.py",
    "field_diagnostics.py", "stakeout.py", "stakeout_session.py", "stakeout_progress.py",
    "stakeout_export.py",
)
# Public host commands and their libraries retain the flat checkout layout.
# Every tracked root Python module belongs to this list or BOARD_FILES.
HOST_TOOLS = (
    "device_export_benchmark.py", "device_nmea_benchmark.py",
    "device_tracking_benchmark.py", "device_tracking_realtime_benchmark.py",
    "espport.py", "hostlib.py", "monitor.py", "mpexec.py", "nmea.py",
    "parallel_tracking_test.py", "pull.py", "push.py", "rawrepl.py",
    "status.py", "stream.py",
)
# Production packages: the folders of BOARD_FILES, each with its __init__.py
# listed last. A package goes to the board completely or not at all.
ASSET_GROUPS = ("fonts",)
ASSET_GROUP_FILES = {group: tuple(name for name in BOARD_FILES if name.startswith(group + "/"))
                     for group in ASSET_GROUPS}
PACKAGES = tuple(sorted({name.split("/")[0] for name in BOARD_FILES
                         if "/" in name and name.split("/")[0] not in ASSET_GROUPS}))
# Binary assets and their notices have the same complete-group/checksum safeguards.
BOARD_GROUPS = PACKAGES + ASSET_GROUPS
# (retired board file, its successor): once the successor checked out in a
# complete push of a build project, the retired file is removed from the board.
# MicroPython imports a folder state/ before state.py, so a leftover /state.py
# is dead flash, and a later rollback that writes it would be shadowed.
RETIRED_BOARD_FILES = (("/state.py", "/state/__init__.py"),
                       ("/tracking.py", "/tracking/__init__.py"),
                       ("/pages.js", "/app.js"),
                       ("/base.css", "/app.css"),
                       ("/pages.css", "/app.css"))


SPDX_LINE = b"// SPDX-License-Identifier: AGPL-3.0-only\n"
APP_JS_HEADER = SPDX_LINE + b'(()=>{"use strict";\n'
APP_JS_FOOTER = b"})();\n"
I18N_HEADER = b"(function (root) {\n"
I18N_FOOTER = b"}(typeof window !== \"undefined\" ? window : globalThis));\n"
APP_JS_SOURCE_DIR = "src"
CSS_SPDX_LINE = b"/* SPDX-License-Identifier: AGPL-3.0-only */\n"
SOURCE_NAME = re.compile(r"^([0-9]{2})-[a-z0-9-]+\.js$")
COMPRESSED_ASSETS = ("app.js", "app.css", "i18n.js", "i18n-pl.json", "changelog.txt")
# The uncompressed browser assets web.STATIC_ASSETS serves; the browser caches
# them under ASSET_VERSION, so a change needs a new version.
VERSIONED_ASSETS = ("i18n.js", "i18n-pl.json", "app.css", "app.js", "qr.js", "changelog.txt",
                    "fonts/fira-sans-400.woff2", "fonts/fira-sans-600.woff2",
                    "fonts/fira-code-600.woff2")
TOP_LEVEL_DECLARATION = re.compile(
    rb"^(?:async[ \t]+)?function(?:[ \t]*\*[ \t]*|[ \t]+)([A-Za-z_$][\w$]*)"
    rb"|^class[ \t]+([A-Za-z_$][\w$]*)"
    rb"|^(?:const|let|var)[ \t]+([A-Za-z_$][\w$]*)", re.MULTILINE)


class BuildError(Exception):
    """Browser sources cannot be built (layout, header, lexical or dictionary contract)."""


def asset_sources(root, folder, extension):
    """Strict unique two-digit slots, in lexical order; None if the source folder is absent."""
    directory = os.path.join(root, folder)
    if not os.path.isdir(directory):
        return None
    pattern = re.compile(r"^([0-9]{2})-[a-z0-9-]+\." + extension + "$")
    names = sorted(name for name in os.listdir(directory) if not name.startswith("."))
    slots = {}
    for name in names:
        match = pattern.fullmatch(name)
        if not match or not os.path.isfile(os.path.join(directory, name)):
            raise BuildError("%s/%s: expected a file named NN-name.%s (two-digit slot)"
                             % (folder, name, extension))
        slot = match.group(1)
        if slot in slots:
            raise BuildError("%s/: slot %s is used twice (%s, %s)"
                             % (folder, slot, slots[slot], name))
        slots[slot] = name
    if not names:
        raise BuildError("%s/ contains no NN-name.%s file" % (folder, extension))
    return [os.path.join(directory, name) for name in names]


def app_js_sources(root):
    """Paths of root/src/NN-name.js in deterministic order."""
    return asset_sources(root, APP_JS_SOURCE_DIR, "js")


def render_fragments(root, folder, extension, header, strip=None):
    """Join SPDX-headed, newline-terminated fragments under a single SPDX header.

    strip(body, name), if given, removes the comments of each fragment body.
    """
    sources = asset_sources(root, folder, extension)
    if sources is None:
        raise BuildError("%s/ does not exist" % folder)
    parts = [header]
    for path in sources:
        with open(path, "rb") as handle:
            data = handle.read()
        if not data.startswith(header):
            raise BuildError("%s/%s: the first line must be the SPDX line"
                             % (folder, os.path.basename(path)))
        rest = data[len(header):]
        if rest and not rest.endswith(b"\n"):
            raise BuildError("%s/%s: must end with a newline" % (folder, os.path.basename(path)))
        parts.append(strip(rest, folder + "/" + os.path.basename(path)) if strip else rest)
    return b"".join(parts)


# Licence comments survive both strippers: SPDX, @license, @preserve (and /*! in CSS).
LICENCE_MARK = re.compile(r"SPDX-License-Identifier:|@license|@preserve")
CSS_KEPT_COMMENT = re.compile(rb"^/\*!|SPDX-License-Identifier:|@license|@preserve")


def css_comment_spans(data):
    """Byte spans (start, end) of the whole-line /* ... */ comments the build may drop.

    A small lexer follows quoted strings (with escapes) and unquoted url(...), so
    comment markers inside them are never seen. A removable comment is preceded on
    its line by blanks only and followed by blanks up to the line end; its span
    covers those lines including the final newline. A comment with
    "SPDX-License-Identifier:", @license, @preserve or the /*! licence mark stays.
    A backslash escape outside a quoted string can spell a function name (u\\72l( is
    url(), so the lexer does not decode it: the fragment is undecidable. For that,
    an unterminated comment, string or url(), a string that crosses a line, a
    comment that shares a line with other bytes, or a fragment that is not UTF-8
    the result is None: the build keeps every comment of that fragment, and the
    unit ratchet in tests/test_build.py fails.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    spans, index, size = [], 0, len(text)
    while index < size:
        char = text[index]
        if char == "\\":
            return None
        elif char in "\"'":
            end = index + 1
            while end < size and text[end] != char:
                if text[end] in "\r\n\f":
                    return None
                end += 2 if text[end] == "\\" else 1
            if end >= size:
                return None
            index = end + 1
        elif text[index:index + 4].lower() == "url(" and (index == 0 or not (text[index - 1].isalnum() or text[index - 1] in "-_\\")):
            end = index + 4
            while end < size and text[end] in " \t\r\n\f":
                end += 1
            if end < size and text[end] in "\"'":
                index = end
                continue
            while end < size and text[end] != ")":
                if text[end] in "\"'(\r\n\f":
                    return None
                end += 2 if text[end] == "\\" else 1
            if end >= size:
                return None
            index = end + 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                return None
            end += 2
            comment = text[index:end].encode("utf-8")
            if CSS_KEPT_COMMENT.search(comment):
                index = end
                continue
            line_start = text.rfind("\n", 0, index) + 1
            line_end = text.find("\n", end)
            line_end = size if line_end < 0 else line_end + 1
            if text[line_start:index].strip(" \t") or text[end:line_end].strip(" \t\r\n"):
                return None
            spans.append((len(text[:line_start].encode("utf-8")), len(text[:line_end].encode("utf-8"))))
            index = end
        else:
            index += 1
    return spans


def strip_css_comments(data, name):
    """Remove the whole-line comments css_comment_spans finds; undecidable fragments stay whole."""
    spans = css_comment_spans(data)
    if spans is None:
        return data
    parts, last = [], 0
    for start, end in spans:
        parts.append(data[last:start])
        last = end
    parts.append(data[last:])
    return b"".join(parts)


def render_app_css(root):
    # Whole-line /* ... */ comments stay in the sources only (see css_comment_spans).
    css = render_fragments(root, "styles", "css", CSS_SPDX_LINE, strip_css_comments)
    # Read this checkout's single version authority, including exported trees.
    if b"/fonts/" in css and b"?v=ASSET_VERSION" in css:
        with open(os.path.join(root, "assets.py"), encoding="utf-8") as handle:
            version = asset_version_of(handle.read())
        if version is None:
            raise BuildError("assets.py: missing ASSET_VERSION for font URLs")
        for name in ("fira-sans-400.woff2", "fira-sans-600.woff2", "fira-code-600.woff2"):
            url = ("/fonts/" + name + "?v=ASSET_VERSION").encode("ascii")
            css = css.replace(url, url.replace(b"ASSET_VERSION", version.encode("ascii")))
    return css


# Prefixes belong to the source slot registry in the M3 execution framework.
I18N_PREFIXES = {
    "10-shell.js": ("shell.",), "15-format.js": ("format.",), "20-kit.js": ("kit.",),
    "40-measuring.js": ("measuring.",), "48-field.js": ("field.",), "50-measure.js": ("measure.",),
    "52-why.js": ("why.",), "60-projects.js": ("projects.",),
    "68-export.js": ("export.",), "70-project.js": ("project.", "frame."),
    "75-device.js": ("device.", "conn."), "76-field-setup.js": ("setup.",),
    "80-ntrip.js": ("ntrip.", "restart.", "login."),
    "83-display.js": ("display.", "maint."), "85-diag.js": ("diag.",),
    "87-changelog.js": ("changelog.",),
    "93-stakeout-guide.js": ("stakeout.guide.",),
    "94-stakeout.js": ("stakeout.list.", "stakeout.common.", "stakeout.import_"),
}
I18N_FOUNDATION = {"00-core.js", "95-v2de.js", "97-pl-login.js", "98-runtime.js", "99-api.js"}


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BuildError("duplicate dictionary key: " + key)
        result[key] = value
    return result


def quoted_property_keys(source):
    """Read double-quoted property keys without treating a quoted value as source."""
    decoder = json.JSONDecoder()
    keys, index = set(), 0
    while index < len(source):
        if source.startswith("//", index):
            end = source.find("\n", index)
            index = len(source) if end < 0 else end + 1
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            index = len(source) if end < 0 else end + 2
        elif source[index] == '"':
            try:
                value, end = decoder.raw_decode(source, index)
            except ValueError:
                index += 1
                continue
            if source[end:].lstrip().startswith(":") or re.match(r"\s*\]\s*=", source[end:]):
                keys.add(value)
            index = end
        elif source[index] in "'`":
            quote = source[index]
            index += 1
            while index < len(source):
                if source[index] == "\\":
                    index += 2
                elif source[index] == quote:
                    index += 1
                    break
                else:
                    index += 1
        else:
            index += 1
    return keys


def validate_i18n_fragments(root):
    sources = asset_sources(root, "i18n", "js")
    if sources is None:
        raise BuildError("i18n/ does not exist")
    seen = set()
    # Core contains the unchanged existing dictionaries, including late additions.
    for path in sources:
        if os.path.basename(path) == "00-core.js":
            with open(path, encoding="utf-8") as handle:
                seen.update(quoted_property_keys(handle.read()))
    for path in sources:
        name = os.path.basename(path)
        if name in I18N_FOUNDATION:
            continue
        if name not in I18N_PREFIXES:
            raise BuildError("i18n/%s: no registered dictionary prefix" % name)
        with open(path, encoding="utf-8") as handle:
            text = "\n".join(line for line in handle.read().splitlines()
                             if not line.lstrip().startswith("//"))
        match = re.fullmatch(r"\s*extendDictionaries\(\s*(\{.*\})\s*\);\s*", text, re.DOTALL)
        if not match:
            raise BuildError("i18n/%s: expected extendDictionaries(JSON object);" % name)
        try:
            fragment = json.loads(match.group(1), object_pairs_hook=unique_json_object)
        except (ValueError, TypeError) as exc:
            raise BuildError("i18n/%s: invalid JSON dictionary: %s" % (name, exc)) from exc
        if set(fragment) != {"en", "de"} or not all(isinstance(d, dict) for d in fragment.values()):
            raise BuildError("i18n/%s: expected en and de dictionary objects" % name)
        keys = set(fragment["en"])
        if keys != set(fragment["de"]):
            raise BuildError("i18n/%s: en/de keys differ" % name)
        if any(not key.startswith(I18N_PREFIXES[name]) for key in keys):
            raise BuildError("i18n/%s: key uses a foreign prefix" % name)
        if any(not isinstance(value, str) for d in fragment.values() for value in d.values()):
            raise BuildError("i18n/%s: dictionary values must be strings" % name)
        if keys & seen:
            raise BuildError("i18n/%s: duplicate dictionary key: %s" % (name, sorted(keys & seen)[0]))
        seen.update(keys)


def render_i18n_js(root):
    # Whole-line // comments stay in the sources only, as for src/*.js.
    rendered = render_fragments(root, "i18n", "js", SPDX_LINE, strip_js_comment_lines)
    validate_i18n_fragments(root)
    return SPDX_LINE + I18N_HEADER + rendered[len(SPDX_LINE):] + I18N_FOOTER


JS_REGEX_KEYWORDS = frozenset("return typeof instanceof in new delete void throw case do else extends".split())
# Words that are keywords only in some positions and plain names elsewhere: "/" after them is undecidable.
JS_CONTEXTUAL_WORDS = frozenset("of yield await async let static get set as from".split())
JS_BLOCK_KEYWORDS = frozenset("else do try finally".split())
JS_CONTROL_KEYWORDS = frozenset("if while for with switch catch".split())
JS_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_$0123456789")
JS_LINE_BREAKS = "\n\r\u2028\u2029"
JS_CLOSERS = {")": ("(", "(if"), "]": ("[",), "}": ("block", "object", "other")}


def _js_name_end(text, index):
    while index < len(text) and (text[index] in JS_NAME_CHARS or
                                 text[index] > "\x7f" and ("a" + text[index]).isidentifier()):
        index += 1
    return index


def js_comment_line_numbers(data):
    """Indices of the physical lines (bytes.splitlines) that are whole // comment lines.

    A small lexer follows strings, templates with nested ${...} code, regex
    literals and block comments. "/" is a regex after an operator, an opening
    bracket, ${, the start, a regex keyword (return, typeof, ...), the ")" of an
    if/while/for/with/switch/catch head or the "}" of a block statement; it is
    division after a name, a number, a literal, ")", "]", postfix ++/-- and the
    "}" of an object literal. A "{" after "}" is a block only when that "}"
    closed a block. Where that is undecidable (after the "}" of a function,
    arrow or class body, after a word that may be a plain name such as of,
    await or yield, ...), for escaped names, HTML-like comments, unbalanced
    brackets or unterminated literals the result is None: the build keeps every
    comment of that fragment, never guessing, and the unit ratchet in
    tests/test_build.py fails, so the developer rephrases the source line.
    Licence lines (SPDX-License-Identifier:, @license, @preserve) and a // line that
    a U+2028/U+2029 continues with code stay.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    starts = [0] + [match.end() for match in re.finditer(r"\r\n|\r|\n", text)]
    found, stack, last, index, size = [], [], ("", "regex"), 0, len(text)
    while index < size:
        char = text[index]
        if char in " \t\v\f" or char in JS_LINE_BREAKS:
            index += 1
        elif text.startswith("//", index):
            end = index + 2
            while end < size and text[end] not in JS_LINE_BREAKS:
                end += 1
            line = bisect.bisect_right(starts, index) - 1
            if (end == size or text[end] in "\r\n") and not text[starts[line]:index].strip(" \t\v\f") \
                    and not LICENCE_MARK.search(text, index, end):
                found.append(line)
            index = end
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                return None
            index = end + 2
        elif text.startswith(("<!--", "-->"), index) or char == "\\":
            return None
        elif char in "'\"":
            end = index + 1
            while end < size and text[end] not in (char, "\n", "\r"):
                end += 2 if text[end] == "\\" else 1
            if end >= size or text[end] != char:
                return None
            index, last = end + 1, (None, "division")
        elif char == "`" or char == "}" and stack and stack[-1] == "${":
            if char == "}":
                stack.pop()
            end = index + 1
            while end < size and text[end] != "`" and not text.startswith("${", end):
                end += 2 if text[end] == "\\" else 1
            if end >= size:
                return None
            if text[end] == "`":
                index, last = end + 1, (None, "division")
            else:
                stack.append("${")
                index, last = end + 2, ("${", "regex")
        elif char == "/":
            if last[1] == "unknown":
                return None
            if last[1] == "division":
                index, last = index + 1, ("/", "regex")
                continue
            end, in_class = index + 1, False
            while end < size and (text[end] != "/" or in_class):
                if text[end] == "\\":
                    end += 1
                elif text[end] == "[":
                    in_class = True
                elif text[end] == "]":
                    in_class = False
                if end >= size or text[end] in JS_LINE_BREAKS:
                    return None
                end += 1
            if end >= size:
                return None
            index, last = _js_name_end(text, end + 1), (None, "division")
        elif char.isascii() and char.isdigit() or char == "." and text[index + 1:index + 2].isdigit():
            end = index + 1
            while end < size and (text[end] in JS_NAME_CHARS or text[end] == "."):
                end += 1
            index, last = end, (None, "division")
        elif char in JS_NAME_CHARS or char > "\x7f" and char.isidentifier() or \
                char == "#" and _js_name_end(text, index + 1) > index + 1:
            end = _js_name_end(text, index + 1)
            word = text[index:end]
            if last[0] in (".", "?."):
                last = (None, "division")
            elif word in JS_CONTEXTUAL_WORDS:
                last = (word, "unknown")
            elif word not in JS_REGEX_KEYWORDS | JS_BLOCK_KEYWORDS | JS_CONTROL_KEYWORDS:
                last = (None, "division")
            else:
                last = (word, "regex" if word in JS_REGEX_KEYWORDS else "division")
            index = end
        elif char in "([{":
            if char == "(":
                kind = "(if" if last[0] in JS_CONTROL_KEYWORDS else "("
            elif char == "[":
                kind = "["
            elif last[0] in ("", ";", "{", ")if") or last[0] in JS_BLOCK_KEYWORDS or last == ("}", "regex"):
                # After "}" only a closed block statement proves a new block; "class extends
                # class{} {" or "class extends function(){} {" opens a class body instead.
                kind = "block"
            else:
                kind = "object" if last[1] == "regex" and last[0] not in ("=>", ":") else "other"
            stack.append(kind)
            index, last = index + 1, (char, "regex")
        elif char in ")]}":
            if not stack or stack[-1] not in JS_CLOSERS[char]:
                return None
            kind = stack.pop()
            slash = {"(if": "regex", "block": "regex", "other": "unknown"}.get(kind, "division")
            index, last = index + 1, (")if" if kind == "(if" else char, slash)
        elif text.startswith(("++", "--"), index):
            # Postfix after a value stays a value; prefix expects an operand.
            index, last = index + 2, (text[index:index + 2], last[1])
        elif text.startswith(("=>", "..."), index) or text.startswith("?.", index) and not text[index + 2:index + 3].isdigit():
            token = "..." if char == "." else text[index:index + 2]
            index, last = index + len(token), (token, "regex")
        elif char in "=<>!+-*%&|^~?:;,.@":
            index, last = index + 1, (char, "regex")
        else:
            return None
    return found if not stack else None


def strip_js_comment_lines(data, name):
    """Remove whole-line // comments (see js_comment_line_numbers), keeping licence lines.

    Multi-line template literals (backtick parity) and backslash line
    continuations are rejected first. Code, strings, template payload, regex
    literals and block comments (with // lines inside) are never changed; if
    the lexer cannot decide, the fragment is returned with every comment.
    """
    for number, line in enumerate(data.splitlines(keepends=True), 1):
        content = line.rstrip(b"\r\n")
        backticks = len(re.findall(rb"(?<!\\)(?:\\\\)*`", content))
        if backticks % 2:
            raise BuildError("%s:%s: multiline template literals are forbidden (backtick parity)" % (name, number))
        if content.endswith(b"\\"):
            raise BuildError("%s:%s: backslash line continuations are forbidden" % (name, number))
    comment_lines = js_comment_line_numbers(data)
    if comment_lines is None:
        return data
    comment_lines = set(comment_lines)
    return b"".join(line for number, line in enumerate(data.splitlines(keepends=True)) if number not in comment_lines)


def top_level_names(body):
    """Names declared at the start of a line (function, async function, class, const, let, var).

    Restricted contract: only the first name of a declaration that begins in
    column 0 is seen. A declaration behind another statement on the same line
    (``let x=null;function f(){}``) and indented or nested declarations are not
    seen; a column-0 line inside a multi-line string or template literal that
    looks like a declaration is a false alarm. There is no scope parser.
    """
    return [next(group for group in match.groups() if group).decode()
            for match in TOP_LEVEL_DECLARATION.finditer(body)]


# Z1d: the English fallback of tr("key","English") ships only in the sources.
TRANSLATORS = ("tr", "trText")
# After these words a "/" may start a regular expression (a new statement after ASI) or follow a
# label; the scanner does not decide that and refuses the fragment.
JS_STATEMENT_JUMPS = frozenset("break continue debugger".split())
JS_LINE_TERMINATORS = "\n\r\u2028\u2029"
# A translator name after these tokens is never a plain call of the binding.
TRANSLATOR_NOT_CALLED = frozenset((".", "?.", "new", "function"))


def js_translation_tokens(text):
    """Significant tokens (kind, text, start, end, depth) of one fragment, or None if undecidable.

    The same state machine as js_comment_line_numbers (strings, templates with ${...} code,
    regex versus division by the previous token and the bracket kind, comments), with two
    additions that make it more conservative: a "/" after break, continue or debugger, or after
    the label of a break/continue on the same line, is undecidable, and so is every case that
    js_comment_line_numbers refuses. kind is name (also "#name"), str, template, regex, num or
    punct; depth is the bracket depth outside the token ("(" and ")" carry the outer depth).
    """
    tokens, stack, last, index, size, newline = [], [], ("", "regex"), 0, len(text), False

    def emit(kind, start, end):
        nonlocal newline
        tokens.append((kind, text[start:end], start, end, len(stack)))
        newline = False

    while index < size:
        char = text[index]
        if char in " \t\v\f":
            index += 1
        elif char in JS_LINE_BREAKS:
            index, newline = index + 1, True
        elif text.startswith("//", index):
            while index < size and text[index] not in JS_LINE_BREAKS:
                index += 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                return None
            newline = newline or any(mark in text[index:end] for mark in JS_LINE_BREAKS)
            index = end + 2
        elif text.startswith(("<!--", "-->"), index) or char == "\\":
            return None
        elif char in "'\"":
            end = index + 1
            while end < size and text[end] not in (char, "\n", "\r"):
                end += 2 if text[end] == "\\" else 1
            if end >= size or text[end] != char:
                return None
            emit("str", index, end + 1)
            index, last = end + 1, (None, "division")
        elif char == "`" or char == "}" and stack and stack[-1] == "${":
            if char == "}":
                stack.pop()
            end = index + 1
            while end < size and text[end] != "`" and not text.startswith("${", end):
                end += 2 if text[end] == "\\" else 1
            if end >= size:
                return None
            if text[end] == "`":
                emit("template", index, end + 1)
                index, last = end + 1, (None, "division")
            else:
                emit("template", index, end + 2)
                stack.append("${")
                index, last = end + 2, ("${", "regex")
        elif char == "/":
            if last[1] == "unknown":
                return None
            if last[1] == "division":
                emit("punct", index, index + 1)
                index, last = index + 1, ("/", "regex")
                continue
            end, in_class = index + 1, False
            while end < size and (text[end] != "/" or in_class):
                if text[end] == "\\":
                    end += 1
                elif text[end] == "[":
                    in_class = True
                elif text[end] == "]":
                    in_class = False
                if end >= size or text[end] in JS_LINE_BREAKS:
                    return None
                end += 1
            if end >= size:
                return None
            end = _js_name_end(text, end + 1)
            emit("regex", index, end)
            index, last = end, (None, "division")
        elif char.isascii() and char.isdigit() or char == "." and text[index + 1:index + 2].isdigit():
            end = index + 1
            while end < size and (text[end] in JS_NAME_CHARS or text[end] == "."):
                end += 1
            emit("num", index, end)
            index, last = end, (None, "division")
        elif char in JS_NAME_CHARS or char > "\x7f" and char.isidentifier() or \
                char == "#" and _js_name_end(text, index + 1) > index + 1:
            end = _js_name_end(text, index + 1)
            word = text[index:end]
            jump_label = last[0] in ("break", "continue") and not newline
            if last[0] in (".", "?."):
                last = (None, "division")
            elif word in JS_CONTEXTUAL_WORDS or word in JS_STATEMENT_JUMPS or jump_label:
                last = (word if word in JS_STATEMENT_JUMPS else None, "unknown")
            elif word not in JS_REGEX_KEYWORDS | JS_BLOCK_KEYWORDS | JS_CONTROL_KEYWORDS:
                last = (None, "division")
            else:
                last = (word, "regex" if word in JS_REGEX_KEYWORDS else "division")
            emit("name", index, end)
            index = end
        elif char in "([{":
            if char == "(":
                kind = "(if" if last[0] in JS_CONTROL_KEYWORDS else "("
            elif char == "[":
                kind = "["
            elif last[0] in ("", ";", "{", ")if") or last[0] in JS_BLOCK_KEYWORDS or last == ("}", "regex"):
                kind = "block"
            else:
                kind = "object" if last[1] == "regex" and last[0] not in ("=>", ":") else "other"
            emit("punct", index, index + 1)
            stack.append(kind)
            index, last = index + 1, (char, "regex")
        elif char in ")]}":
            if not stack or stack[-1] not in JS_CLOSERS[char]:
                return None
            kind = stack.pop()
            emit("punct", index, index + 1)
            slash = {"(if": "regex", "block": "regex", "other": "unknown"}.get(kind, "division")
            index, last = index + 1, (")if" if kind == "(if" else char, slash)
        elif text.startswith(("++", "--"), index):
            emit("punct", index, index + 2)
            index, last = index + 2, (text[index:index + 2], last[1])
        elif text.startswith(("=>", "..."), index) or text.startswith("?.", index) and not text[index + 2:index + 3].isdigit():
            token = "..." if char == "." else text[index:index + 2]
            emit("punct", index, index + len(token))
            index, last = index + len(token), (token, "regex")
        elif char in "=<>!+-*%&|^~?:;,.@":
            emit("punct", index, index + 1)
            index, last = index + 1, (char, "regex")
        else:
            return None
    return tokens if not stack else None


def translator_binding_problems(fragments):
    """Uses of tr/trText that are neither the single top-level declaration nor a plain call.

    fragments: the token lists of every fragment (js_translation_tokens). Property names (after
    "." or "?.") are not the binding; private names (#tr) are other tokens. Any problem leaves the
    whole bundle untransformed: a parameter, destructuring, alias, typeof, label, object key or a
    local declaration named tr could make a "tr(" call something else.
    """
    problems, declared = [], {name: 0 for name in TRANSLATORS}
    for number, tokens in enumerate(fragments):
        for index, (kind, word, start, _end, depth) in enumerate(tokens):
            if kind != "name" or word not in TRANSLATORS:
                continue
            previous = tokens[index - 1][1] if index else ""
            following = tokens[index + 1][1] if index + 1 < len(tokens) else ""
            if previous in (".", "?."):
                continue
            if previous == "const" and depth == 0 and following == "=":
                declared[word] += 1
            elif following != "(" or previous in TRANSLATOR_NOT_CALLED:
                problems.append("fragment %d, offset %d: %s is used other than as a plain call" % (number, start, word))
    problems += ["%s is declared %d times at the top level" % (name, count)
                 for name, count in declared.items() if count != 1]
    return problems


def translation_fallback_edits(text, tokens, keys):
    """(edits, refusals) for the translator calls of one fragment.

    One rule, the same as the parser proof in tests/fallback_parser.js: a plain call
    NAME("key","fallback") or NAME("key","fallback",values) loses its fallback only if it meets
    the boundary rule below, KEY is
    a double-quoted literal without backslash naming a dictionary key, FALLBACK is a quoted
    literal whose value is not empty (with no line terminator inside, an empty value is exactly
    an empty literal), and neither literal contains a line terminator. Two arguments: the bytes
    ',FALLBACK' are deleted; three arguments: FALLBACK's bytes become 'null'. edits are
    (start, end, replacement); refusals are (reason, offset).

    Boundary rule (worded identically in tests/fallback_parser.js): the text is exactly
    NAME("KEY","FALLBACK") for two arguments, or NAME("KEY","FALLBACK", followed directly by
    the third argument for three - no blank, comment or line break anywhere in it - and the
    third argument does not begin with "(" (a parenthesised expression or arrow parameters).
    """
    edits, refusals = [], []
    for index, (kind, word, start, end, depth) in enumerate(tokens):
        if kind != "name" or word not in TRANSLATORS or index + 1 >= len(tokens):
            continue
        opening = tokens[index + 1]
        if opening[1] != "(":
            continue
        previous = tokens[index - 1][1] if index else ""
        if previous in TRANSLATOR_NOT_CALLED:
            refusals.append(("not_a_plain_call", start))
            continue
        arguments, current, close = [], [], None
        for position in range(index + 2, len(tokens)):
            token = tokens[position]
            if token[0] == "punct" and token[1] == ")" and token[4] == opening[4]:
                close = position
                break
            if token[0] == "punct" and token[1] == "," and token[4] == opening[4] + 1:
                arguments.append(current)
                current = []
            else:
                current.append(position)
        if close is None:
            refusals.append(("unclosed_call", start))
            continue
        if current:
            arguments.append(current)
        if len(arguments) < 2:
            continue
        if len(arguments) > 3 or any(not argument or tokens[argument[0]][1] == "..." for argument in arguments):
            refusals.append(("argument_shape", start))
            continue
        if len(arguments[0]) != 1 or tokens[arguments[0][0]][0] != "str":
            refusals.append(("key_not_a_literal", start))
            continue
        if len(arguments[1]) != 1 or tokens[arguments[1][0]][0] != "str":
            refusals.append(("fallback_not_a_literal", start))
            continue
        key, fallback = tokens[arguments[0][0]], tokens[arguments[1][0]]
        after = tokens[arguments[1][0] + 1]
        if not key[1].startswith('"') or "\\" in key[1] or key[1][1:-1] not in keys:
            refusals.append(("key_unknown_or_not_plain", start))
            continue
        if len(fallback[1]) == 2:
            refusals.append(("empty_fallback", start))
            continue
        if any(mark in key[1] + fallback[1] for mark in JS_LINE_TERMINATORS):
            refusals.append(("line_terminator", start))
            continue
        comma = tokens[arguments[0][0] + 1]
        expected = ")" if len(arguments) == 2 else ","
        # Boundary rule: a third argument begins directly after its comma and not with "(" (see the docstring).
        boundary = len(arguments) == 2 or (tokens[arguments[2][0]][2] == after[3] and tokens[arguments[2][0]][1] != "(")
        if not (end == opening[2] and opening[3] == key[2] and key[3] == comma[2] and comma[3] == fallback[2]
                and after[1] == expected and fallback[3] == after[2] and boundary):
            refusals.append(("not_compact", start))
            continue
        edits.append((key[3], fallback[3], "") if len(arguments) == 2 else (fallback[2], fallback[3], "null"))
    return edits, refusals


def apply_text_edits(text, edits):
    parts, last = [], 0
    for start, end, replacement in sorted(edits):
        parts.append(text[last:start])
        parts.append(replacement)
        last = end
    parts.append(text[last:])
    return "".join(parts)


def dictionary_keys(root):
    """Keys of the i18n/ dictionaries as the build sees them (empty without i18n/)."""
    sources = asset_sources(root, "i18n", "js")
    keys = set()
    for path in sources or ():
        name = os.path.basename(path)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        if name == "00-core.js":
            keys |= quoted_property_keys(text)
        elif name in I18N_PREFIXES:
            body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
            match = re.fullmatch(r"\s*extendDictionaries\(\s*(\{.*\})\s*\);\s*", body, re.DOTALL)
            try:
                data = json.loads(match.group(1)) if match else {}
                keys |= set(data.get("en", {})) & set(data.get("de", {}))
            except (ValueError, AttributeError, TypeError):
                continue
    return frozenset(keys)


def translation_fallback_report(texts, keys):
    """What the transform does with the given comment-stripped fragment texts (also for tests)."""
    tokens = [js_translation_tokens(text) for text in texts]
    report = {"undecidable": [number for number, item in enumerate(tokens) if item is None],
              "binding": [], "edits": [], "refusals": []}
    if report["undecidable"]:
        return report
    report["binding"] = translator_binding_problems(tokens)
    if report["binding"]:
        return report
    for text, items in zip(texts, tokens):
        edits, refusals = translation_fallback_edits(text, items, keys)
        report["edits"].append(edits)
        report["refusals"].append(refusals)
    return report


def strip_translation_fallbacks(parts, root):
    """The comment-stripped fragments with their translator fallbacks removed (see
    translation_fallback_edits); if any fragment is undecidable or the binding is not proven,
    every fragment stays as it is. tests/test_fallback_parser.py proves the result with a parser."""
    try:
        texts = [part.decode("utf-8") for part in parts]
    except UnicodeDecodeError:
        return parts
    report = translation_fallback_report(texts, dictionary_keys(root))
    if report["undecidable"] or report["binding"]:
        return parts
    return [apply_text_edits(text, edits).encode("utf-8") for text, edits in zip(texts, report["edits"])]


# R-265 point 2: the last app.js render step removes the leading spaces and tabs of every line.
JS_LEADING_INDENT = re.compile(rb"^[ \t]+", re.MULTILINE)
JS_SPANNING_KINDS = {"str": "string", "template": "template literal", "regex": "regular expression"}


def js_spanning_construct(text):
    """(what, line) of the first literal or block comment of one fragment that spans lines, None if
    there is none, False if js_translation_tokens cannot decide the fragment.

    Between the tokens of js_translation_tokens there are only whitespace, line breaks and comments,
    so a sequential scan of each gap finds every block comment. Inside such a construct a line's
    leading whitespace is content; everywhere else it only separates tokens.
    """
    tokens = js_translation_tokens(text)
    if tokens is None:
        return False
    gaps, previous = [], 0
    for kind, token, start, end, _depth in tokens:
        gaps.append((previous, start))
        previous = end
        if kind in JS_SPANNING_KINDS and ("\n" in token or "\r" in token):
            return JS_SPANNING_KINDS[kind], text.count("\n", 0, start) + 1
    gaps.append((previous, len(text)))
    for start, end in gaps:
        index = start
        while index < end:
            if text.startswith("//", index):
                while index < end and text[index] not in JS_LINE_BREAKS:
                    index += 1
            elif text.startswith("/*", index):
                close = text.find("*/", index + 2) + 2
                if "\n" in text[index:close] or "\r" in text[index:close]:
                    return "block comment", text.count("\n", 0, index) + 1
                index = close
            else:
                index += 1
    return None


def js_spanning_message(name, what, line):
    """The BuildError text for a construct that spans lines (see js_spanning_construct)."""
    return ("%s:%d: a %s spans lines; app.js sources keep every literal and comment on one line"
            " because the build strips the indentation of each line" % (name, line, what))


def strip_js_indentation(data, name):
    """data without the leading spaces and tabs of its lines; line breaks stay, so ASI is unaffected.

    Proven variant: the strip runs only when no string, template literal, regular expression or
    block comment of the fragment spans lines (js_spanning_construct), so every line begins outside
    any literal or comment and its indentation is no part of a token or a comment. Such a construct
    raises a BuildError naming name and line (counted in data); an undecidable fragment is returned
    unchanged. tests/test_indent_strip.py proves the shipped bundle with a parser.
    """
    try:
        found = js_spanning_construct(data.decode("utf-8"))
    except UnicodeDecodeError:
        return data
    if found is False:  # undecidable: no check is possible, so no strip (conservative fallback)
        return data
    if found:
        raise BuildError(js_spanning_message(name, *found))
    return JS_LEADING_INDENT.sub(b"", data)


def render_app_js(root, strip_fallbacks=True, strip_indent=True):
    """The app.js that root/src/*.js produces; raises BuildError, writes nothing.

    Every fragment starts with the SPDX line, which is removed; header, fragments
    in file name order and footer form one IIFE. A fragment must end with a newline
    and no top-level name may be declared twice across the fragments. With
    strip_fallbacks the English fallbacks of tr()/trText() are removed (Z1d);
    without it the result is the reference render that the parser proof compares.
    With strip_indent, as the last step after every other transform and the
    duplicate check, each line loses its indentation (strip_js_indentation, R-265);
    a source literal or block comment that spans lines is then a BuildError where
    the scanner can decide the fragment. A fragment it cannot decide (or that is
    not UTF-8) is not checked and keeps every byte, indentation included: the
    conservative fallback, since an unstripped fragment is always the same program.
    """
    sources = app_js_sources(root)
    if sources is None:
        raise BuildError("%s/ does not exist" % APP_JS_SOURCE_DIR)
    parts, names = [], []
    for path in sources:
        name = os.path.basename(path)
        with open(path, "rb") as handle:
            data = handle.read()
        if not data.startswith(SPDX_LINE):
            raise BuildError("src/%s: the first line must be the SPDX line" % name)
        rest = data[len(SPDX_LINE):]
        if rest and not rest.endswith(b"\n"):
            raise BuildError("src/%s: must end with a newline" % name)
        parts.append(strip_js_comment_lines(rest, "src/" + name))
        names.append("src/" + name)
        if strip_indent:
            try:
                found = js_spanning_construct(rest.decode("utf-8"))
            except UnicodeDecodeError:
                found = None
            if found:  # the source line: the SPDX line is line 1
                raise BuildError(js_spanning_message("src/" + name, found[0], found[1] + 1))
    if strip_fallbacks:
        parts = strip_translation_fallbacks(parts, root)
    body = b"".join(parts)
    seen = set()
    duplicates = set()
    for name in top_level_names(body):
        (duplicates if name in seen else seen).add(name)
    if duplicates:
        raise BuildError("duplicate top-level name(s): " + ", ".join(sorted(duplicates)))
    if strip_indent:
        body = b"".join(strip_js_indentation(part, name + " (rendered)") for part, name in zip(parts, names))
    return APP_JS_HEADER + body + APP_JS_FOOTER


def build_app_js(root):
    """Write root/app.js from root/src/*.js; True if the file changed.

    The fragments are joined in file name order (two-digit slot), so ``99-boot.js``
    comes last; slot 95 is reserved for the stakeout UI. Without src/ or with an
    equal app.js nothing is touched; otherwise app.js is replaced atomically.
    Never edit app.js directly: the next build overwrites it.
    """
    if not os.path.isdir(os.path.join(root, APP_JS_SOURCE_DIR)):
        return False
    return write_built_asset(root, "app.js", render_app_js(root))


def write_built_asset(root, name, rendered):
    """Atomically replace a changed asset; leave equal files untouched."""
    target = os.path.join(root, name)
    try:
        with open(target, "rb") as handle:
            if handle.read() == rendered:
                return False
    except OSError:
        pass
    temporary = target + ".tmp"
    try:
        with open(temporary, "wb") as handle:
            handle.write(rendered)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return True


def render_changelog(root):
    """Build only the public export of CHANGELOG.md; no rc or private history.

    Keep this projection identical to tools/export_public.trim_unpublished;
    the private export test compares their actual bytes in both checkouts.
    """
    with open(os.path.join(root, "CHANGELOG.md"), "rb") as handle:
        original = handle.read()
    try:
        normalized = original.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as error:
        raise BuildError("CHANGELOG.md: UTF-8 required") from error
    source = normalized
    lines = source.split("\n")
    cut = next((index for index, line in enumerate(lines)
                if line.startswith("<!-- unpublished-history")), None)
    if cut is not None:
        source = "\n".join(lines[:cut]).rstrip("\n") + "\n"
    source = re.sub(r"[ \t]*\(#[0-9]+(?:[ \t]*,[ \t]*#[0-9]+)*\)", "", source)
    previous = None
    headings = [line for line in source.splitlines() if line.startswith("## ")]
    if not headings:
        raise BuildError("CHANGELOG.md: public release headings required")
    for heading in headings:
        match = re.fullmatch(r"## V([0-9]+)\.([0-9]+)\.([0-9]+) – [0-9]{4}-[0-9]{2}-[0-9]{2}", heading)
        if not match:
            raise BuildError("CHANGELOG.md: only stable public release headings allowed")
        version = tuple(int(part) for part in match.groups())
        if previous is not None and version >= previous:
            raise BuildError("CHANGELOG.md: public releases must be unique, newest first")
        previous = version
    # The exporter rewrites only a changed projection; otherwise even CRLF
    # and bare-CR source bytes remain intact.
    return original if source == normalized else source.encode("utf-8")


def rendered_assets(root):
    rendered = {name: renderer(root) for name, folder, renderer in ASSET_BUILDERS
                if os.path.isdir(os.path.join(root, folder))}
    # Partial host build fixtures need not carry the public document.
    if os.path.isfile(os.path.join(root, "CHANGELOG.md")):
        rendered["changelog.txt"] = render_changelog(root)
    return rendered


def check_build(root):
    """Problems of the committed build artefacts as ``file: reason``; writes nothing.

    Each asset must equal its available sources; each
    compressed copy must be a valid gzip whose content equals the rendered or
    plain asset. Other gzip representations are fine. A BuildError
    from rendering is passed through.
    """
    rendered = rendered_assets(root)
    problems = []
    for name in COMPRESSED_ASSETS:
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            if name in rendered or name == "changelog.txt" and os.path.isfile(path + ".gz"):
                problems.append(name + ": missing")
            continue
        with open(path, "rb") as handle:
            expected = handle.read()
        if name in rendered:
            if expected != rendered[name]:
                problems.append(name + ": differs from the build of sources")
            expected = rendered[name]
        try:
            with open(path + ".gz", "rb") as handle:
                packed = handle.read()
        except OSError:
            problems.append(name + ".gz: missing")
            continue
        try:
            if gzip.decompress(packed) != expected:
                problems.append(name + ".gz: content differs from " + name)
        except (OSError, EOFError, zlib.error):
            problems.append(name + ".gz: not a valid gzip file")
    return problems


def build_precompressed_assets(src):
    """Keep immutable browser assets in sync without requiring a separate build."""
    if not os.path.isdir(src):
        return
    for name in COMPRESSED_ASSETS:
        source = os.path.join(src, name)
        target = source + ".gz"
        if not os.path.isfile(source):
            continue
        with open(source, "rb") as handle:
            compressed = gzip.compress(handle.read(), compresslevel=9, mtime=0)
        try:
            with open(target, "rb") as handle:
                if handle.read() == compressed:
                    continue
        except OSError:
            pass
        with open(target, "wb") as handle:
            handle.write(compressed)


def build_assets(root):
    """Build available browser sources and public notes, then refresh gzip copies."""
    # Render every source before writing any output: layout errors are atomic.
    rendered = rendered_assets(root)
    for name, data in rendered.items():
        write_built_asset(root, name, data)
    build_precompressed_assets(root)


ASSET_BUILDERS = (("app.js", "src", render_app_js),
                  ("app.css", "styles", render_app_css),
                  ("i18n.js", "i18n", render_i18n_js))

BOARD_HELPERS = (
    "import os, ubinascii as _b, hashlib\n_f=None\n"
    "def _md(p):\n try:\n  os.mkdir(p)\n except OSError:\n  pass\n"
    "def _ow(p):\n global _f\n _f=open(p,'wb')\n"
    "def _wr(d):\n _f.write(_b.a2b_base64(d))\n"
    "def _cl():\n _f.close()\n"
    "def _x(f):\n try:\n  f.close()\n except OSError:\n  pass\n"
    "def _sha(p):\n"
    " try:\n  f=open(p,'rb')\n except OSError:\n  print('')\n  return\n"
    " h=hashlib.sha256()\n"
    " try:\n  while True:\n   b=f.read(512)\n   if not b:\n    break\n   h.update(b)\n"
    " except OSError:\n  _x(f)\n  print('unreadable')\n  return\n"
    " _x(f)\n print(_b.hexlify(h.digest()).decode())\n"
    "def _cat(p):\n"
    " try:\n  f=open(p,'rb')\n except OSError:\n  print('')\n  return\n"
    " try:\n  d=f.read()\n except OSError:\n  d=b''\n"
    " _x(f)\n print(_b.hexlify(d).decode())\n"
    "def _rm(p):\n try:\n  os.remove(p)\n  print('removed')\n"
    " except OSError as e:\n  print('error',e)\n"
)
# What _sha prints for a board file that opens but cannot be read: it never
# equals a digest, so the file is overwritten (and checked again) instead of
# breaking off the push.
BOARD_UNREADABLE = "unreadable"


def asset_version_of(text):
    """The first module-level ASSET_VERSION = "<non-empty str>" in text, else None. Never executes it."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "ASSET_VERSION"):
            value = node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value:
                return value.value
            return None
    return None


def board_text(repl, path):
    """A board file as text via _cat (hexlified on the wire); '' if missing or garbled."""
    try:
        data = binascii.unhexlify(repl.ex("_cat(%r)" % path).strip())
    except (binascii.Error, ValueError):
        return ""
    return data.decode("utf-8", "replace")


def asset_version_problem(changed, local_version, board_version):
    """Why changed browser assets may not be pushed under these versions, or None."""
    if not changed:
        return None
    if local_version is None:
        return "cannot read ASSET_VERSION from assets.py"
    if board_version is None:
        return None
    if local_version == board_version:
        return ("browser assets changed (%s) but ASSET_VERSION %s is already on the board; "
                "raise ASSET_VERSION in assets.py, or pass --allow-stale-asset-version"
                % (", ".join(changed), local_version))
    return None


def source_root(src):
    """The folder whose assets are built before pushing src (a folder or a single file)."""
    if os.path.isdir(src):
        return src
    return os.path.dirname(src) or "."


def is_build_project(root):
    """True for a checkout like this repository: root/src is a folder, assets.py and push.py are files.

    push.py is not in BOARD_FILES, so a backup pulled from a board is never a
    build project, even if a stray /src folder landed on that board.
    """
    return (os.path.isdir(os.path.join(root, APP_JS_SOURCE_DIR))
            and os.path.isfile(os.path.join(root, "assets.py"))
            and os.path.isfile(os.path.join(root, "push.py")))


def uses_allowlist(src):
    """True if the folder src goes through BOARD_FILES: the folder of push.py or a build project."""
    return os.path.isdir(src) and (
        os.path.abspath(src) == os.path.dirname(os.path.abspath(__file__))
        or is_build_project(src))


def validate_push_source(src):
    """Keep another checkout's source and uploader version together.

    Raw board snapshots have no repository markers and remain tree transfers.
    Build-only operations do not access a device and can inspect other trees.
    """
    if not os.path.isdir(src):
        return
    if os.path.realpath(src) == os.path.realpath(os.path.dirname(__file__)):
        return
    if (os.path.exists(os.path.join(src, ".git")) or
            os.path.isdir(os.path.join(src, "tests")) or
            os.path.isfile(os.path.join(src, "push.py"))):
        raise ValueError("Source is another checkout; run that checkout's own push.py.")


def required_asset_group(src, group):
    """An allowlisted source declaring these assets requires the whole group.

    Inspect source declarations rather than the presence of any group member:
    a new board and a checkout with its entire fonts/ directory missing must
    still fail closed. Partial fontless host fixtures and raw legacy backups
    have no such requirement. A caller's selected/available upload files do not
    decide whether the application needs its assets.
    """
    if not uses_allowlist(src):
        return False
    names = ASSET_GROUP_FILES[group]
    # The uploader's own inventory covers incomplete source checkouts; actual
    # CSS/UI/runtime references also cover build targets with a minimal uploader.
    for relative in ("push.py", "styles/02-fonts.css", "app.css", "ui.py", "web.py"):
        path = os.path.join(src, relative)
        if os.path.isfile(path):
            with open(path, "rb") as source:
                data = source.read()
            if any(name.encode("ascii") in data for name in names):
                return True
    return False


def missing_package_files(src):
    """Missing members of present packages and required/present asset groups.

    Wholly absent Python packages remain valid for partial source trees and
    legacy restores. A font-enabled allowlist source requires all five font
    files/notices even when the complete group is absent.
    """
    missing = []
    for package in BOARD_GROUPS:
        names = (ASSET_GROUP_FILES[package] if package in ASSET_GROUP_FILES else
                 [name for name in BOARD_FILES if name.startswith(package + "/")])
        absent = [name for name in names if not os.path.isfile(os.path.join(src, name))]
        required = package in ASSET_GROUPS and required_asset_group(src, package)
        if required or len(absent) < len(names):
            missing.extend(absent)
    return missing


def validate_board_groups(src):
    """Refuse incomplete allowlist sources before port access or any board command."""
    if not uses_allowlist(src):
        return True
    missing = missing_package_files(src)
    for package in BOARD_GROUPS:
        absent = [name for name in missing if name.startswith(package + "/")]
        if absent:
            kind = "package" if package in PACKAGES else "asset group"
            print("ABORTED: incomplete %s %s/ (missing %s); nothing was written"
                  % (kind, package, ", ".join(absent)), file=sys.stderr)
    return not missing


def package_of(dp):
    """The complete board group a path lies in, else None."""
    parts = dp.lstrip("/").split("/")
    return parts[0] if len(parts) > 1 and parts[0] in BOARD_GROUPS else None


def targets(src):
    """(local path, board path) - src may be file or folder.

    The folder of push.py goes through the BOARD_FILES allowlist; another
    checkout must use its own uploader. Snapshots are pushed as a whole tree. A single file keeps
    its path relative to push.py if that path is in BOARD_FILES (state/link.py
    -> /state/link.py), otherwise it lands in the root folder.
    """
    validate_push_source(src)
    if os.path.isfile(src):
        rel = os.path.relpath(os.path.abspath(src), os.path.dirname(os.path.abspath(__file__)))
        rel = rel.replace(os.sep, "/")
        return [(src, "/" + (rel if rel in BOARD_FILES else os.path.basename(src)))]
    if uses_allowlist(src):
        return [(os.path.join(src, name), "/" + name)
                for name in BOARD_FILES if os.path.isfile(os.path.join(src, name))]
    out = []
    for root, dirs, fnames in os.walk(src):
        # Host metadata and python caches never belong on the board. in particular, the
        # documented call ``push.py .`` may not copy the Git repository into the narrow
        # flash.
        dirs[:] = [name for name in dirs
                   if not name.startswith(".") and name != "__pycache__"]
        rel = os.path.relpath(root, src)
        for name in sorted(fnames):
            if name.startswith(".") or name.endswith((".pyc", ".pyo")):
                continue
            dp = "/" + (name if rel == "."
                        else rel.replace(os.sep, "/") + "/" + name)
            out.append((os.path.join(root, name), dp))
    return sorted(out)


def dirs_of(dp):
    """Return parent directories in order from the root toward the file."""
    parts = dp.strip("/").split("/")[:-1]
    cur, out = "", []
    for p in parts:
        cur += "/" + p
        out.append(cur)
    return out


def push(repl, src, *, allow_stale_assets=False):
    """Write targets(src) to the board; True if every file checks out. Builds nothing.

    Files already correct on the board are always skipped. /assets.py goes last and only
    after every earlier file checked out.
    An allowlist source with an incomplete package or required asset group aborts
    before any board command; a failed group file stops the push at once. After a complete
    push of a build project, RETIRED_BOARD_FILES whose successor checked out
    are removed."""
    validate_push_source(src)
    if not validate_board_groups(src):
        return False
    repl.ex(BOARD_HELPERS)
    pairs = targets(src)
    root = source_root(src)
    files = []
    for lp, dp in pairs:
        with open(lp, "rb") as handle:
            blob = handle.read()
        on_board = repl.ex("_sha(%r)" % dp).decode().strip()
        files.append((dp, blob, hashlib.sha256(blob).hexdigest(), on_board))

    if os.path.isdir(src) and is_build_project(root):
        changed = sorted(dp for dp, _blob, local_sha, on_board in files
                         if dp.lstrip("/") in VERSIONED_ASSETS and local_sha != on_board)
        with open(os.path.join(root, "assets.py"), encoding="utf-8", errors="replace") as handle:
            local_version = asset_version_of(handle.read())
        board_version = None
        if changed and local_version is not None:
            board_version = asset_version_of(board_text(repl, "/assets.py"))
        problem = asset_version_problem(changed, local_version, board_version)
        if problem and not allow_stale_assets:
            print("ABORTED: %s" % problem, file=sys.stderr)
            return False
        if problem:
            print("WARNING: %s" % problem, file=sys.stderr)
    else:
        print("NOTE: ASSET_VERSION guard applies only to pushes of a checkout with src/ and assets.py", file=sys.stderr)

    files.sort(key=lambda entry: entry[0] == "/assets.py")
    all_ok = True
    checked = set()
    for dp, blob, local_sha, on_board in files:
        if on_board == local_sha:
            print("  == %-28s %7d bytes  unchanged" % (dp, len(blob)))
            checked.add(dp)
            continue
        if dp == "/assets.py" and not all_ok:
            print("  !! /assets.py held back: earlier files failed", file=sys.stderr)
            return False
        if on_board == BOARD_UNREADABLE:
            print("  ?? %-28s unreadable on the board, overwriting" % dp, file=sys.stderr)

        for d in dirs_of(dp):
            repl.ex("_md(%r)" % d)
        repl.ex("_ow(%r)" % dp)
        for i in range(0, len(blob), CHUNK):
            repl.ex("_wr(%r)" % base64.b64encode(blob[i:i + CHUNK]).decode())
        repl.ex("_cl()")

        remote_sha = repl.ex("_sha(%r)" % dp).decode().strip()
        ok = remote_sha == local_sha
        all_ok = all_ok and ok
        print("  -> %-28s %7d bytes  %s" % (dp, len(blob), "OK " if ok else "ERROR"),
              file=sys.stdout if ok else sys.stderr)
        if ok:
            checked.add(dp)
            continue
        package = package_of(dp)
        if package is not None:
            # A package with a wrong module would look importable: stop before
            # its __init__.py, the mark of a complete package, is written.
            init = "/%s/__init__.py" % package
            held = ("later files and /assets.py" if package in ASSET_GROUPS or dp == init
                    else "later files, %s and /assets.py" % init)
            print("  !! push stopped: %s failed; %s are held back" % (dp, held), file=sys.stderr)
            return False

    if all_ok and os.path.isdir(src) and is_build_project(root):
        for retired, successor in RETIRED_BOARD_FILES:
            # checked: unchanged on the board or written and verified in this push
            if successor not in checked:
                continue
            if not repl.ex("_sha(%r)" % retired).decode().strip():
                continue
            answer = repl.ex("_rm(%r)" % retired).decode().strip()
            if answer == "removed":
                print("  xx %s removed (replaced by %s)" % (retired, successor))
            else:
                all_ok = False
                text = answer[len("error"):].strip() if answer.startswith("error") else answer
                print("  !! %s could not be removed: %s" % (retired, text), file=sys.stderr)
    return all_ok


def _main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", nargs="?")
    parser.add_argument("port", nargs="?", help="serial port, or auto to request discovery")
    for option in OPTIONS:
        parser.add_argument(option, action="store_true")
    parser.add_argument("--yes", action="store_true", help="confirm transfer of a non-build folder")
    parser.add_argument("--wdt-timeout", type=int, default=DEFAULT_WDT_TIMEOUT_MS // 1000, metavar="SEC",
                        help="watchdog timeout during transfer (default: %(default)s seconds)")
    parsed = parser.parse_args()
    opts = [option for option in OPTIONS if getattr(parsed, option[2:].replace("-", "_"))]
    args = ([parsed.source] if parsed.source else [])
    if parsed.port:
        args.append(parsed.port)
    if parsed.wdt_timeout <= 0:
        parser.error("--wdt-timeout must be positive")
    if parsed.skip_unchanged:
        print("Warning: --skip-unchanged is deprecated and will be removed after one release; "
              "unchanged files are always skipped.", file=sys.stderr)
    if "--check" in opts and "--build-only" not in opts:
        print("--check needs --build-only", file=sys.stderr)
        sys.exit(2)
    if "--build-only" in opts:
        root = args[0] if args else os.path.dirname(os.path.abspath(__file__))
        if not os.path.isdir(root):
            print("Not a folder: %s" % root, file=sys.stderr)
            sys.exit(2)
        try:
            if "--check" in opts:
                problems = check_build(root)
                for problem in problems:
                    print(problem, file=sys.stderr)
                if problems:
                    sys.exit(1)
                print("Build check passed: %s" % root)
            elif not is_build_project(root):
                print("Not a build project (needs src/, assets.py and push.py), nothing "
                      "built: %s" % root, file=sys.stderr)
                sys.exit(2)
            else:
                build_assets(root)
                print("Built: %s" % root)
        except BuildError as exc:
            print("Build failed: %s" % exc, file=sys.stderr)
            sys.exit(1)
        return
    if not args:
        parser.error("Source is missing. For the application, run: python3 push.py . PORT")
    src = args[0]
    if not os.path.exists(src):
        print("Source not found: %s" % src, file=sys.stderr)
        sys.exit(2)
    port = parsed.port
    if not port:
        parser.error("an explicit serial port is required (use auto to request discovery)")
    try:
        validate_push_source(src)
    except ValueError as exc:
        parser.error(str(exc))
    if os.path.isdir(src) and not is_build_project(source_root(src)) and not parsed.yes:
        parser.error("pushing a non-build folder requires --yes")
    restart = "--keep" not in opts
    allow = "--allow-stale-asset-version" in opts
    root = source_root(src)
    # Only a build project is built. Backups, rollback trees and single files
    # outside a checkout are pushed exactly as they are: a backup is compared
    # against its SHA-256 list, and a restore must transfer the saved bytes.
    if is_build_project(root):
        try:
            build_assets(root)
        except BuildError as exc:
            print("Build failed: %s" % exc, file=sys.stderr)
            sys.exit(1)

    if not validate_board_groups(src):
        sys.exit(1)

    okay = with_retry(lambda r: push(r, src, allow_stale_assets=allow), port=port, name="push",
                      restart=restart, wdt_timeout_ms=parsed.wdt_timeout * 1000)

    print("Complete: %s -> board%s%s"
          % (src, "" if okay else "  (WITH ERRORS!)",
             "" if restart else "  (application stopped, --keep)"),
          file=sys.stdout if okay else sys.stderr)
    sys.exit(0 if okay else 1)


def main():
    try:
        result = _main()
        return 0 if result is None else result
    except (BuildError, RuntimeError, OSError, ValueError) as exc:
        print("push failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
