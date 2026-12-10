# SPDX-License-Identifier: AGPL-3.0-only
"""Theme tokens of app.css (M2 #29c): contrast per theme, dark/auto parity, no literal colors."""

from theme_fixtures import (
    ALLOWED_LITERALS,
    HEX,
    NODE,
    THEMES,
    build_pairs,
    contrast,
    declarations,
    normalize,
    parse_rules,
    read_css,
    rule_block,
    run_theme_node,
    theme_tokens
)

import host_fakes  # noqa: F401 - initializes the host import path and device fakes
import re
import unittest

import ui



















# Literal colors that stay in rules (E4): QR scanability, backdrop and one shadow.




class ThemeTokenTest(unittest.TestCase):
    def test_theme_tokens_meet_contrast_in_every_theme(self):
        tokens = theme_tokens(read_css())
        failures = []
        for theme in THEMES:
            for fg, bg in build_pairs():
                if fg not in tokens[theme] or bg not in tokens[theme]:
                    failures.append((theme, fg, bg, "token missing"))
                    continue
                ratio = contrast(tokens[theme][fg], tokens[theme][bg])
                if ratio < 4.5:
                    failures.append((theme, tokens[theme][fg], tokens[theme][bg], round(ratio, 2)))
        self.assertEqual(failures, [])

    def test_dark_theme_defines_every_color_token(self):
        css = read_css()
        rules = parse_rules(css)
        base, dark = {}, {}
        for media, selector, body in rules:
            if media == "" and selector == ":root":
                base.update(declarations(body))
            elif media == "" and selector == ':root[data-theme="dark"]':
                dark.update(declarations(body))
        missing = [key for key, value in base.items()
                   if key.startswith("--") and HEX.search(value) and key not in dark]
        self.assertEqual(missing, [])
        self.assertEqual(dark.get("color-scheme"), "dark")
        self.assertEqual(base.get("color-scheme"), "light")

    def test_auto_dark_matches_the_dark_theme(self):
        rules = parse_rules(read_css())
        dark, auto = {}, {}
        for media, selector, body in rules:
            if media == "" and selector == ':root[data-theme="dark"]':
                dark.update(declarations(body))
            elif media.replace(" ", "") == "@media(prefers-color-scheme:dark)" and selector == ":root:not([data-theme])":
                auto.update(declarations(body))
        self.assertTrue(dark, "dark theme block exists")
        self.assertEqual(auto, dark)

    def test_colors_come_from_tokens(self):
        found = set()
        for _, selector, body in parse_rules(read_css()):
            props = declarations(body)
            if selector.startswith(":root") and all(k.startswith("--") or k == "color-scheme" for k in props):
                continue
            for name, value in props.items():
                if HEX.search(value):
                    found.add((selector, "%s:%s" % (name, value)))
        self.assertEqual(sorted(found - ALLOWED_LITERALS), [])

    def test_consoles_follow_the_theme(self):
        css = read_css()
        for selector in (".log-console", ".module-console"):
            block = rule_block(css, selector)
            self.assertIn("background:var(--console-bg)", block.replace(" ", ""), selector)
            self.assertIn("color:var(--console-ink)", block.replace(" ", ""), selector)
        self.assertIn("color:var(--console-error)", rule_block(css, ".log-entry.error"))







@unittest.skipUnless(NODE, "node is not installed")
class ThemeStateTest(unittest.TestCase):
    def test_stored_theme_values_are_normalised(self):
        cases = ((None, "ok", "auto"), ("default", "ok", "auto"), ("neon", "ok", "auto"),
                 (None, "locked", "auto"), ("light", "ok", "light"), ("dark", "ok", "dark"),
                 ("high-contrast", "ok", "high-contrast"))
        for stored, storage, expected in cases:
            with self.subTest(stored=stored, storage=storage):
                result = run_theme_node(stored, "out.theme = I.getTheme(); out.attr = attr();", storage)
                self.assertEqual(result["failures"], [])
                self.assertEqual(result["theme"], expected)
                self.assertEqual(result["attr"], None if expected == "auto" else expected)
                self.assertEqual(result["writes"], [], "loading never writes")

    def test_set_theme_validates_persists_and_announces(self):
        result = run_theme_node(None, """
eq("themes", I.themes, ["auto", "light", "dark", "high-contrast"]);
out.frozen = Object.isFrozen(I.themes);
eq("dark returns", I.setTheme("dark"), true);
eq("theme", I.getTheme(), "dark");
eq("stored", store.get("rtk-theme"), "dark");
eq("attribute", attr(), "dark");
eq("events", themeEvents(), [["rtk-theme-change", {theme: "dark"}]]);
clearLogs();
eq("unknown returns", I.setTheme("neon"), false);
eq("unknown keeps the theme", I.getTheme(), "dark");
eq("unknown is silent", [writes.length, events.length], [0, 0]);
eq("auto returns", I.setTheme("auto"), true);
eq("auto attribute", attr(), null);
eq("auto stored", store.get("rtk-theme"), "auto");
""")
        self.assertEqual(result["failures"], [])
        self.assertTrue(result["frozen"])

    def test_choice_survives_a_failing_write(self):
        result = run_theme_node("light", """
eq("start", [I.getTheme(), attr()], ["light", "light"]);
eq("returns", I.setTheme("dark"), true);
eq("theme", I.getTheme(), "dark");
eq("attribute", attr(), "dark");
eq("meta colors", colors(), ["#18212c", "#18212c", "#12171f", "#12171f"]);
eq("one event", themeEvents(), [["rtk-theme-change", {theme: "dark"}]]);
eq("write attempted", writes, [["rtk-theme", "dark"]]);
""", storage="write-fails")
        self.assertEqual(result["failures"], [])

    def test_reselecting_the_theme_is_silent(self):
        result = run_theme_node(None, """
I.setTheme("dark");
clearLogs();
eq("same value", I.setTheme("dark"), true);
eq("no event, no write", [events.length, writes.length], [0, 0]);
""")
        self.assertEqual(result["failures"], [])
        result = run_theme_node("default", """
eq("normalised auto", I.setTheme("auto"), true);
eq("no event, no write", [events.length, writes.length], [0, 0]);
""")
        self.assertEqual(result["failures"], [])

    def test_toggle_theme_keeps_legacy_pages_working(self):
        result = run_theme_node(None, """
const pressed = () => toggles[0].getAttribute("aria-pressed");
I.toggleTheme();
eq("auto to high contrast", [I.getTheme(), attr(), pressed()], ["high-contrast", "high-contrast", "true"]);
I.toggleTheme();
eq("back to auto", [I.getTheme(), attr(), pressed()], ["auto", null, "false"]);
""")
        self.assertEqual(result["failures"], [])
        result = run_theme_node("dark", """
I.toggleTheme();
eq("dark to high contrast", [I.getTheme(), attr(), toggles[0].getAttribute("aria-pressed")], ["high-contrast", "high-contrast", "true"]);
""")
        self.assertEqual(result["failures"], [])

    def test_theme_color_follows_the_theme(self):
        tokens = theme_tokens(read_css())
        for name in ("auto", "light", "dark", "high-contrast"):
            light_side = "light" if name == "auto" else name
            dark_side = "dark" if name == "auto" else name
            expected = [tokens[light_side]["--surface"], tokens[dark_side]["--surface"],
                        tokens[light_side]["--hero"], tokens[dark_side]["--hero"]]
            with self.subTest(theme=name):
                result = run_theme_node(None, 'I.setTheme("%s"); out.colors = colors();' % name)
                self.assertEqual([normalize(value) for value in result["colors"]], expected)

    def test_other_tab_change_is_applied(self):
        result = run_theme_node(None, """
const fire = (key, value) => listeners.storage({key: key, newValue: value});
fire("rtk-theme", "dark");
eq("applied", [I.getTheme(), attr()], ["dark", "dark"]);
eq("one event", themeEvents(), [["rtk-theme-change", {theme: "dark"}]]);
clearLogs();
fire("rtk-theme", "dark");
eq("same value is silent", events.length, 0);
fire("rtk-language", "de");
eq("other key is ignored", [I.getTheme(), events.length], ["dark", 0]);
fire("rtk-theme", "neon");
eq("unknown becomes auto", [I.getTheme(), attr(), themeEvents().length], ["auto", null, 1]);
I.setTheme("dark");
clearLogs();
fire("rtk-theme", null);
eq("deleted key", [I.getTheme(), attr(), themeEvents().length], ["auto", null, 1]);
eq("deleted key does not write", writes, []);
I.setTheme("dark");
clearLogs();
fire(null, null);
eq("storage.clear()", [I.getTheme(), attr(), themeEvents().length], ["auto", null, 1]);
eq("no write back", writes, []);
""")
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["writes"], [], "no storage event writes back")


class ThemeShellTest(unittest.TestCase):
    def test_shell_theme_color_matches_the_tokens(self):
        tokens = theme_tokens(read_css())
        for page, html, key in (("app", ui.APP_V2, "--surface"), ("login", ui.APP_V2_LOGIN, "--surface")):
            metas = re.findall(r'<meta name="theme-color"[^>]*>', html)
            with self.subTest(page=page):
                self.assertEqual(len(metas), 2)
                found = {}
                for meta in metas:
                    media = re.search(r'media="\(prefers-color-scheme: (light|dark)\)"', meta)
                    self.assertTrue(media, meta)
                    content = re.search(r'content="([^"]+)"', meta).group(1)
                    found[media.group(1)] = normalize(content)
                    self.assertIn('data-theme-surface="surface"', meta)
                self.assertEqual(found, {"light": tokens["light"][key], "dark": tokens["dark"][key]})
            self.assertIn('<script defer src="/i18n.js', html)
        self.assertNotIn('content="#111820"', ui.APP_V2)


if __name__ == "__main__":
    unittest.main()
