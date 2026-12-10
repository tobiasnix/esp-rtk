# SPDX-License-Identifier: AGPL-3.0-only
"""M3 semantic color roles, source ownership and exact legacy migration boundaries."""
import collections
import hashlib
import json
from pathlib import Path
import re
import unittest

from theme_fixtures import contrast, declarations, parse_rules, read_css, theme_tokens

ROOT = Path(__file__).resolve().parent.parent
ROLE_SPEC = json.loads((ROOT / "tests/fixtures/m3_token_roles.json").read_text())
LEGACY = json.loads((ROOT / "tests/fixtures/m3_token_legacy.json").read_text())
LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|device-cmyk|light-dark)\(", re.I)
NAMED = re.compile(r"\b(?:aliceblue|antiquewhite|aqua|aquamarine|azure|beige|bisque|black|blanchedalmond|blue|blueviolet|brown|burlywood|cadetblue|chartreuse|chocolate|coral|cornflowerblue|cornsilk|crimson|cyan|darkblue|darkcyan|darkgoldenrod|darkgray|darkgreen|darkgrey|darkkhaki|darkmagenta|darkolivegreen|darkorange|darkorchid|darkred|darksalmon|darkseagreen|darkslateblue|darkslategray|darkslategrey|darkturquoise|darkviolet|deeppink|deepskyblue|dimgray|dimgrey|dodgerblue|firebrick|floralwhite|forestgreen|fuchsia|gainsboro|ghostwhite|gold|goldenrod|gray|green|greenyellow|grey|honeydew|hotpink|indianred|indigo|ivory|khaki|lavender|lavenderblush|lawngreen|lemonchiffon|lightblue|lightcoral|lightcyan|lightgoldenrodyellow|lightgray|lightgreen|lightgrey|lightpink|lightsalmon|lightseagreen|lightskyblue|lightslategray|lightslategrey|lightsteelblue|lightyellow|lime|limegreen|linen|magenta|maroon|mediumaquamarine|mediumblue|mediumorchid|mediumpurple|mediumseagreen|mediumslateblue|mediumspringgreen|mediumturquoise|mediumvioletred|midnightblue|mintcream|mistyrose|moccasin|navajowhite|navy|oldlace|olive|olivedrab|orange|orangered|orchid|palegoldenrod|palegreen|paleturquoise|palevioletred|papayawhip|peachpuff|peru|pink|plum|powderblue|purple|rebeccapurple|red|rosybrown|royalblue|saddlebrown|salmon|sandybrown|seagreen|seashell|sienna|silver|skyblue|slateblue|slategray|slategrey|snow|springgreen|steelblue|tan|teal|thistle|tomato|turquoise|violet|wheat|white|whitesmoke|yellow|yellowgreen)\b", re.I)
ALIASES = re.compile(r"var\((" + "|".join(re.escape(name) for name in LEGACY["alias_limits"]) + r")\)")


def allowed_rule(name, selector, body, entries):
    digest = hashlib.sha256(body.encode()).hexdigest()
    return any(row["file"] == name and row["selector"] == selector and row["body_sha256"] == digest for row in entries)


def lint_source(name, source):
    failures = []
    literal_uses = collections.Counter()
    rules = parse_rules(re.sub(r"/\*.*?\*/", "", source, flags=re.S))
    for _, selector, body in rules:
        props = declarations(body)
        if name != "00-tokens.css":
            if "data-theme" in selector and not allowed_rule(name, selector, body, LEGACY["theme_overrides"]):
                failures.append((selector, "unregistered theme override"))
            for key, value in props.items():
                if LITERAL.search(value) or NAMED.search(value):
                    if not allowed_rule(name, selector, body, [row for row in LEGACY["literal_exceptions"]
                                                             if row["property"] == key and row["value"] == value]):
                        failures.append((selector, "literal color: " + key))
                    else:
                        literal_uses[(selector, key, value)] += 1
                        if literal_uses[(selector, key, value)] > 1:
                            failures.append((selector, "duplicate literal exception"))
        value = props.get("opacity")
        if value is not None and float(value) < 1 and ":disabled" not in selector and "[disabled]" not in selector:
            if not allowed_rule(name, selector, body, LEGACY["opacity"]):
                failures.append((selector, "unregistered text opacity"))
    return failures


def composite(color, base):
    match = re.fullmatch(r"rgba\((\d+),(\d+),(\d+),([.\d]+)\)", color)
    if not match:
        raise ValueError("unsupported alpha color: " + color)
    red, green, blue, alpha = match.groups()
    values = [round(int(channel) * float(alpha) + int(base[index:index + 2], 16) * (1 - float(alpha)))
              for channel, index in zip((red, green, blue), (1, 3, 5))]
    return "#" + "".join(format(value, "02x") for value in values)


class SemanticTokensTest(unittest.TestCase):
    def test_all_role_pairs_in_all_themes_including_hatches_and_stakeout(self):
        tokens = theme_tokens(read_css())
        for theme, values in tokens.items():
            for foreground, background, minimum in ROLE_SPEC["pairs"]:
                with self.subTest(theme=theme, foreground=foreground, background=background):
                    self.assertGreaterEqual(contrast(values["--" + foreground], values["--" + background]), minimum)
            for state in ("ok", "critical", "neutral", "stale"):
                background = composite(values["--hero-tile-overlay"], values["--hero-state-" + state])
                self.assertGreaterEqual(contrast(values["--hero-tile-text"], background), 7)

    def test_alias_resolution_rejects_unknown_and_cyclic_references(self):
        for css in (":root{--a:var(--missing)}", ":root{--a:var(--b);--b:var(--a)}"):
            with self.assertRaises(ValueError):
                theme_tokens(css)

    def test_source_lint_and_exact_legacy_exceptions(self):
        for path in sorted((ROOT / "styles").glob("*.css")):
            self.assertEqual(lint_source(path.name, path.read_text()), [], path.name)
        self.assertTrue(all(row["owner"] for group in ("opacity", "theme_overrides") for row in LEGACY[group]))

    def test_lint_rejects_new_colors_theme_selectors_and_faded_text(self):
        for source in (".future{color:#fff}", ".future{color:rgb(1,2,3)}", ".future{color:hsl(0,0%,0%)}",
                       ".future{color:white}", ".future{border:1px solid rebeccapurple}", ".qr-bg{fill:#fff}", ".future{color:color(srgb 1 0 0)}", "@keyframes future{to{color:#fff}}", "@keyframes future{to{opacity:.5}}",
                       ':root:not([data-theme]) .future{color:var(--text)}', ':root[data-theme="dark"] .future{color:var(--text)}',
                       ".future[data-stale=true]{opacity:.6}", ".stakeout-actions[data-stale=true] *{opacity:.6}"):
            self.assertTrue(lint_source("50-measure.css", source), source)
        self.assertTrue(lint_source("30-m2-1.css", ".qr-bg{fill:#fff}.qr-bg{fill:#fff}"))
        row = LEGACY["opacity"][0]
        self.assertTrue(lint_source("30-m2-1.css", row["selector"] + "{opacity:.5}"))
        rules = parse_rules(read_css())
        for group in ("opacity", "theme_overrides"):
            row = LEGACY[group][0]
            body = next(body for _, selector, body in rules if selector == row["selector"]
                        and hashlib.sha256(body.encode()).hexdigest() == row["body_sha256"])
            self.assertTrue(lint_source("50-measure.css", row["selector"] + "{" + body + "}"))

    def test_alias_use_limits_never_increase(self):
        counts = collections.Counter()
        for path in (ROOT / "styles").glob("*.css"):
            counts.update(ALIASES.findall(path.read_text()))
        self.assertFalse(set(counts) - set(LEGACY["alias_limits"]))
        for name, count in counts.items():
            self.assertLessEqual(count, LEGACY["alias_limits"][name], name)

    def test_scales_weights_and_safe_area_contract(self):
        css = read_css()
        values = theme_tokens(css)["light"]
        for prefix, numbers in (("radius", (6, 10, 12, 14, 16, 24, 999)),
                                ("space", (2, 4, 8, 12, 16, 24)),
                                ("text-size", (11, 12, 13, 14, 15, 16, 17, 20, 22, 24, 28, 56, 72))):
            for number in numbers:
                self.assertEqual(values["--%s-%s" % (prefix, number)], str(number) + "px")
        self.assertEqual([values["--tap"], values["--action-h"], values["--nav-h"]], ["48px", "54px", "58px"])
        self.assertIn("env(safe-area-inset-bottom)", css)
        self.assertFalse(re.findall(r"font-weight:(?!400\b|600\b)\d+", css))
        self.assertFalse(re.findall(r"font:\s*[7-9]\d\d\b", css))
        self.assertFalse(re.findall(r"font-size:(?:[0-9]|10)(?:\.\d+)?px\b", css))

    def test_high_contrast_is_monochrome_and_stakeout_stays_independently_dark(self):
        tokens = theme_tokens(read_css())
        for name, value in tokens["high-contrast"].items():
            if re.fullmatch(r"#[0-9a-f]{6}", value):
                self.assertEqual(value[1:3], value[3:5], name)
                self.assertEqual(value[3:5], value[5:7], name)
        for name in ("light", "dark", "auto-dark"):
            self.assertEqual(tokens[name]["--so-surface"], "#12171f")
        self.assertEqual(tokens["high-contrast"]["--so-surface"], "#000000")
        for name in tokens:
            self.assertEqual(tokens[name]["--elev-sheet"], "none" if name != "light" else "0 -4px 24px #12171f26")


if __name__ == "__main__":
    unittest.main()
