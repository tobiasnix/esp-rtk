# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for theme; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


THEMES = ("light", "dark", "high-contrast", "auto-dark")


HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")


VAR = re.compile(r"var\((--[a-z0-9-]+)\)")


def read_css() -> str:
    with open(os.path.join(ROOT, "app.css"), encoding="utf-8") as handle:
        return re.sub(r"/\*.*?\*/", "", handle.read(), flags=re.S)


def parse_rules(css: str, media: str = "") -> list:
    """Flat list of (media prelude, selector, body); nested at-rules keep their prelude."""
    rules, index = [], 0
    while index < len(css):
        brace = css.find("{", index)
        if brace < 0:
            break
        prelude = css[index:brace].strip()
        depth, end = 1, brace + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            end += 1
        body = css[brace + 1:end - 1]
        if prelude.startswith("@media") or prelude.startswith("@supports") or prelude.startswith("@keyframes"):
            rules.extend(parse_rules(body, prelude))
        elif prelude.startswith("@"):
            pass  # @keyframes and the like carry no theme colors
        else:
            rules.append((media, prelude, body))
        index = end
    return rules


def declarations(body: str) -> dict:
    result = {}
    for item in re.split(r";(?![^(]*\))", body):
        if ":" in item:
            name, value = item.split(":", 1)
            result[name.strip()] = value.strip()
    return result


def normalize(value: str) -> str:
    value = value.strip().lower()
    short = re.fullmatch(r"#([0-9a-f])([0-9a-f])([0-9a-f])", value)
    if short:
        return "#" + "".join(ch * 2 for ch in short.groups())
    return value


def theme_tokens(css: str) -> dict:
    """Resolved declarations per theme: light, dark, high-contrast and auto-dark."""
    base, dark, contrast_theme, auto_dark = {}, {}, {}, {}
    for media, selector, body in parse_rules(css):
        if media == "" and selector == ":root":
            base.update(declarations(body))
        elif media == "" and selector == ':root[data-theme="dark"]':
            dark.update(declarations(body))
        elif media == "" and selector == ':root[data-theme="high-contrast"]':
            contrast_theme.update(declarations(body))
        elif media.replace(" ", "") == "@media(prefers-color-scheme:dark)" and selector == ":root:not([data-theme])":
            auto_dark.update(declarations(body))
    result = {}
    for name, layer in (("light", {}), ("dark", dark), ("high-contrast", contrast_theme), ("auto-dark", auto_dark)):
        merged = dict(base)
        merged.update(layer)
        resolved = {}
        def resolve(key, stack=()):
            if key not in merged:
                raise ValueError("unknown token: " + key)
            if key in stack:
                raise ValueError("cyclic token: " + " -> ".join(stack + (key,)))
            if key not in resolved:
                value = VAR.sub(lambda match: resolve(match.group(1), stack + (key,)), merged[key])
                if "var(" in value:
                    raise ValueError("unsupported token reference: " + value)
                resolved[key] = normalize(value)
            return resolved[key]
        merged = {key: resolve(key) for key in merged}
        result[name] = merged
    return result


def luminance(color: str) -> float:
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(fg: str, bg: str) -> float:
    high, low = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def build_pairs() -> list:
    pairs = [(fg, bg) for fg in ("--ink", "--muted", "--action", "--ok", "--warn", "--critical")
             for bg in ("--bg", "--surface", "--surface-2")]
    pairs += [("--ink", "--warn-soft"), ("--muted", "--warn-soft"), ("--warn", "--warn-soft"),
              ("--surface", "--ink"), ("--action-ink", "--action"), ("--critical-ink", "--critical"),
              ("--on-hero", "--hero"), ("--hero-muted", "--hero"), ("--hero-ok", "--hero"),
              ("--hero-warn", "--hero")]
    pairs += [(fg, "--console-bg") for fg in ("--console-ink", "--console-strong", "--console-muted",
                                              "--console-debug", "--console-error", "--console-warn")]
    return pairs


ALLOWED_LITERALS = {
    (".qr-bg", "fill:#fff"),
    (".qr-modules", "fill:#000"),
    (".action-sheet::backdrop", "background:#111820b8"),
    (".mobile-nav", "box-shadow:0 -8px 24px #11182012"),
}


def rule_block(css: str, selector: str) -> str:
    return "\n".join(body for _, sel, body in parse_rules(css) if sel == selector)


NODE = next((name for name in ("node", "nodejs")
             if subprocess.run(["sh", "-c", "command -v %s" % name], capture_output=True).returncode == 0), None)


THEME_NODE_PRELUDE = r"""
"use strict";
const mode = process.argv[1], stored = JSON.parse(process.argv[2]);
const writes = [], events = [], listeners = {};
const failures = [];
const eq = (name, actual, expected) => {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    failures.push(name + ": got " + JSON.stringify(actual) + " expected " + JSON.stringify(expected));
};
const store = new Map(stored === null ? [] : [["rtk-theme", stored]]);
globalThis.localStorage = {
  getItem(key) { if (mode === "locked") throw new Error("locked"); return store.has(key) ? store.get(key) : null; },
  setItem(key, value) {
    writes.push([key, value]);
    if (mode === "locked" || mode === "write-fails") throw new Error("write blocked");
    store.set(key, value);
  },
};
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
globalThis.addEventListener = (type, handler) => { listeners[type] = handler; };
const attrs = new Map();
const element = initial => {
  const own = new Map(Object.entries(initial || {}));
  return {setAttribute: (k, v) => own.set(k, String(v)), getAttribute: k => own.has(k) ? own.get(k) : null,
          removeAttribute: k => own.delete(k), addEventListener: () => {}};
};
const metas = [
  element({name: "theme-color", media: "(prefers-color-scheme: light)", "data-theme-surface": "surface", content: "#111820"}),
  element({name: "theme-color", media: "(prefers-color-scheme: dark)", "data-theme-surface": "surface", content: "#111820"}),
  element({name: "theme-color", media: "(prefers-color-scheme: light)", "data-theme-surface": "hero", content: "#111820"}),
  element({name: "theme-color", media: "(prefers-color-scheme: dark)", "data-theme-surface": "hero", content: "#111820"}),
];
const toggles = [element({"data-theme-toggle": ""})];
globalThis.document = {
  readyState: "complete",
  documentElement: {lang: "en", setAttribute: (k, v) => attrs.set(k, String(v)), removeAttribute: k => attrs.delete(k),
                    getAttribute: k => attrs.has(k) ? attrs.get(k) : null},
  body: {dataset: {page: "app-v2"}},
  querySelector: () => null,
  querySelectorAll: sel => sel === 'meta[name="theme-color"]' ? metas : sel === "[data-theme-toggle]" ? toggles : [],
  dispatchEvent: event => { events.push([event.type, event.detail]); return true; },
  addEventListener: () => {},
};
const I = require(process.cwd() + "/i18n.js");
const themeEvents = () => events.filter(item => item[0] === "rtk-theme-change");
const attr = () => attrs.has("data-theme") ? attrs.get("data-theme") : null;
const colors = () => metas.map(meta => meta.getAttribute("content"));
const clearLogs = () => { writes.length = 0; events.length = 0; };
const out = {};
"""


def run_theme_node(stored, body, storage="ok"):
    """Evaluate i18n.js in Node with stubbed storage and document; the body fills `out` and calls eq()."""
    script = THEME_NODE_PRELUDE + body + "\nout.failures = failures; out.writes = writes; out.events = events;\n" \
        "console.log(JSON.stringify(out));\n"
    run = subprocess.run([NODE, "-e", script, storage, json.dumps(stored)], cwd=ROOT,
                         capture_output=True, text=True, timeout=20)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


__all__ = [
    'ALLOWED_LITERALS',
    'HEX',
    'NODE',
    'ROOT',
    'THEMES',
    'THEME_NODE_PRELUDE',
    'VAR',
    'build_pairs',
    'contrast',
    'declarations',
    'luminance',
    'normalize',
    'parse_rules',
    'read_css',
    'rule_block',
    'run_theme_node',
    'theme_tokens',
]
