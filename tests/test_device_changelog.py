# SPDX-License-Identifier: AGPL-3.0-only
"""Public offline changelog provenance, build and streamed HTTP contracts."""
import asyncio
import gzip
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from support import web, FakeStreamWriter
from host_fakes import REPO
from http_request_fixtures import http_request
import push
from navigation_fixtures import run_app_node

PUBLIC = "# Changelog\nPublic introduction.\n\n## V17.0.0 – 2026-11-03\n\nA public change.\n\n## V16.1.0 – 2026-11-02\n\nOlder notes.\n".encode()


class ChangelogBuildTests(unittest.TestCase):
    def test_exact_authoritative_bytes_and_deterministic_gzip(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root)/"CHANGELOG.md"
            source.write_bytes(PUBLIC)
            push.build_assets(root)
            self.assertEqual(source.read_bytes(), PUBLIC)
            self.assertEqual(push.render_changelog(root), PUBLIC)
            self.assertEqual((Path(root)/"changelog.txt.gz").read_bytes(), gzip.compress(PUBLIC, compresslevel=9, mtime=0))
            self.assertEqual(push.check_build(root), [])
            source.write_bytes(PUBLIC.replace(b"A public change.", b"Updated public wording."))
            self.assertEqual(push.check_build(root), ["changelog.txt: differs from the build of sources",
                                                     "changelog.txt.gz: content differs from changelog.txt"])
            push.build_assets(root)
            self.assertEqual(gzip.decompress((Path(root)/"changelog.txt.gz").read_bytes()), source.read_bytes())

    def test_public_noop_preserves_raw_newlines_in_plain_and_gzip(self):
        with tempfile.TemporaryDirectory() as root:
            for newline in (b"\r\n", b"\r"):
                with self.subTest(newline=newline):
                    original = PUBLIC.replace(b"\n", newline)
                    (Path(root)/"CHANGELOG.md").write_bytes(original)
                    push.build_assets(root)
                    self.assertEqual((Path(root)/"changelog.txt").read_bytes(), original)
                    self.assertEqual(gzip.decompress((Path(root)/"changelog.txt.gz").read_bytes()), original)
                    self.assertEqual(push.check_build(root), [])

    def test_private_history_and_issue_numbers_never_enter_asset(self):
        source = PUBLIC.replace(b"A public change.", b"A public change. (#104, #51)")
        source += b"<!-- unpublished-history: omit below -->\n## V1.0.0-rc1 - private\nPRIVATE_ONLY_SENTINEL\n"
        with tempfile.TemporaryDirectory() as root:
            (Path(root)/"CHANGELOG.md").write_bytes(source)
            push.build_assets(root)
            self.assertEqual((Path(root)/"changelog.txt").read_bytes(), PUBLIC.rstrip(b"\n") + b"\n")
            self.assertEqual((Path(root)/"CHANGELOG.md").read_bytes(), source)
            self.assertNotIn(b"PRIVATE_ONLY_SENTINEL", gzip.decompress((Path(root)/"changelog.txt.gz").read_bytes()))

    def test_missing_corrupt_gzip_and_partial_build(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(push.check_build(root), [])
            push.build_assets(root)
            source = Path(root)/"CHANGELOG.md"; packed = Path(root)/"changelog.txt.gz"
            source.write_bytes(PUBLIC)
            push.build_assets(root)
            packed.unlink()
            self.assertEqual(push.check_build(root), ["changelog.txt.gz: missing"])
            packed.write_bytes(b"broken")
            self.assertEqual(push.check_build(root), ["changelog.txt.gz: not a valid gzip file"])
            push.build_assets(root)
            (Path(root)/"changelog.txt").unlink()
            self.assertEqual(push.check_build(root), ["changelog.txt: missing"])

    def test_reject_nonpublic_headings_and_bad_order_before_asset_writes(self):
        variants = [PUBLIC.replace(b"V17.0.0", b"V17.0.0-rc1"), PUBLIC.replace(b"V17.0.0", b"Unreleased"),
                    PUBLIC.replace(b"V17.0.0", b"V16.1.0"), PUBLIC.replace(b"V17.0.0", b"V15.0.0"), b"No releases\n", b"\xff"]
        with tempfile.TemporaryDirectory() as root:
            for value in variants:
                with self.subTest(value=value):
                    (Path(root)/"CHANGELOG.md").write_bytes(value)
                    with self.assertRaises(push.BuildError):push.build_assets(root)
                    self.assertFalse((Path(root)/"changelog.txt.gz").exists())

    def test_board_boundary_public_source_and_version_guard(self):
        self.assertIn("changelog.txt", push.BOARD_FILES)
        self.assertNotIn("CHANGELOG.md", push.BOARD_FILES)
        self.assertIn("changelog.txt.gz", push.BOARD_FILES)
        self.assertIn("changelog.txt", push.VERSIONED_ASSETS)
        self.assertEqual(push.render_changelog(REPO), (Path(REPO)/"changelog.txt").read_bytes())
        self.assertNotIn(b"## V17.0.0-rc", push.render_changelog(REPO))
        self.assertIn("ASSET_VERSION", push.asset_version_problem(["changelog.txt"], "17.0.0-rc1", "17.0.0-rc1"))
        self.assertIsNone(push.asset_version_problem(["changelog.txt"], "17.0.0", "17.0.0-rc1"))


class ChangelogHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        prior = os.getcwd(); os.chdir(self.tmp.name); self.addCleanup(os.chdir, prior)
        Path("changelog.txt").write_bytes(PUBLIC)
        Path("changelog.txt.gz").write_bytes(gzip.compress(PUBLIC, mtime=0))

    def test_public_get_head_mime_security_cache_and_gzip(self):
        with mock.patch.object(web, "_admin_allowed", side_effect=AssertionError("public release notes need no administrator")):
            for method in ("GET", "HEAD"):
                for compression in (False, True):
                    request = (method + " /changelog.txt?v=17.0.0-rc1 HTTP/1.0\r\n" + ("Accept-Encoding: gzip\r\n" if compression else "") + "\r\n").encode()
                    header, body = http_request(request).split(b"\r\n\r\n", 1)
                    self.assertIn(b"200 OK", header)
                    self.assertIn(b"Content-Type: text/plain; charset=utf-8", header)
                    self.assertIn(b"X-Content-Type-Options: nosniff", header)
                    self.assertIn(b"Content-Security-Policy:", header)
                    self.assertIn(b"max-age=31536000, immutable", header)
                    expected = Path("changelog.txt.gz").read_bytes() if compression else PUBLIC
                    self.assertIn(("Content-Length: %d" % len(expected)).encode(), header)
                    self.assertEqual(body, b"" if method == "HEAD" else expected)
                    self.assertEqual(b"Content-Encoding: gzip" in header, compression)

    def test_missing_asset_and_write_methods_refused(self):
        self.assertIn(b"405 Method Not Allowed", http_request(b"POST /changelog.txt HTTP/1.0\r\nContent-Length: 0\r\n\r\n"))
        Path("changelog.txt").unlink()
        answer = http_request(b"GET /changelog.txt HTTP/1.0\r\n\r\n")
        self.assertIn(b"404 Not Found", answer)
        self.assertIn(b"Cache-Control: no-store", answer)

    def test_stream_closes_on_cancel_without_reading_whole_document(self):
        Path("changelog.txt").write_bytes(b"x" * 10000)
        original = open
        reads = []; handles = []
        class File:
            def __init__(self, handle):self.handle=handle
            def read(self, size):reads.append(size);return self.handle.read(size)
            def close(self):self.handle.close()
        def capture(path, mode):
            handle=original(path,mode);handles.append(handle);return File(handle)
        class Cancel(FakeStreamWriter):
            async def drain(self):raise asyncio.CancelledError()
        with mock.patch("builtins.open", capture), self.assertRaises(asyncio.CancelledError):
            asyncio.run(web._http_send_file(Cancel(), "changelog.txt", "text/plain; charset=utf-8"))
        self.assertEqual(reads, [1024])
        self.assertTrue(all(handle.closed for handle in handles))


CHANGELOG_PREFIXES = ("const CHANGELOG_LIMITS=", "function changelogBlocks(", "function changelogInline(")
RENDER_STUBS = r"""
const document = {createTextNode: value => ({text: String(value)})};
const h = (tag, attrs, ...children) => ({tag, text: attrs && attrs.textRaw != null ? String(attrs.textRaw) : null,
  children: children.flat(Infinity)});
"""
HEAD = "## V1.0.0 – 2026-01-01\n\n"


class ChangelogRenderTests(unittest.TestCase):
    """#118 E4: the inline changelog parser and inline renderer (S40-4)."""

    def parse(self, document):
        body = "try { out.parsed = changelogBlocks(%s); } catch (error) { out.error = error.message; }" % json.dumps(document)
        return run_app_node(CHANGELOG_PREFIXES, body, RENDER_STUBS)

    def blocks(self, parsed):
        found = list(parsed["intro"])
        for release in parsed["releases"]:
            found += release["blocks"]
            for section in release["sections"]:
                found += section["blocks"]
        return found

    def test_releases_sections_items_and_wrapped_lines(self):
        document = PUBLIC.decode() + "\n### Maps   \n\n- First item\n  continues here\n- Second\n\nA paragraph\nwith two lines.\n"
        parsed = self.parse(document.replace("\n", "\r\n"))["parsed"]
        self.assertEqual(parsed, {
            "intro": [{"kind": "text", "text": "Public introduction."}],
            "releases": [
                {"version": "17.0.0", "date": "2026-11-03", "blocks": [{"kind": "text", "text": "A public change."}],
                 "sections": []},
                {"version": "16.1.0", "date": "2026-11-02", "blocks": [{"kind": "text", "text": "Older notes."}],
                 "sections": [{"title": "Maps", "blocks": [
                     {"kind": "item", "text": "First item continues here"}, {"kind": "item", "text": "Second"},
                     {"kind": "text", "text": "A paragraph with two lines."}]}]}],
            "truncated": False})

    def test_unknown_markdown_stays_text(self):
        document = ("### Early\n\n" + HEAD + "<script>window.x=1</script>\n\n<img src=x onerror=alert(1)>\n\n"
                    "> quote\n\n1. item\n")
        parsed = self.parse(document)["parsed"]
        self.assertEqual(parsed["intro"], [{"kind": "text", "text": "### Early"}])
        self.assertEqual(parsed["releases"][0]["blocks"], [
            {"kind": "text", "text": "<script>window.x=1</script>"},
            {"kind": "text", "text": "<img src=x onerror=alert(1)>"},
            {"kind": "text", "text": "> quote"}, {"kind": "text", "text": "1. item"}])
        self.assertEqual(parsed["releases"][0]["sections"], [])
        self.assertFalse(parsed["truncated"])

    def test_inline_code_bold_and_links_as_text(self):
        value = "Use \x60push.py\x60 and **bold** with [a link](https://example.invalid/x) <b>end</b>"
        out = run_app_node(CHANGELOG_PREFIXES, "out.parts = changelogInline(%s);" % json.dumps(value), RENDER_STUBS)
        self.assertEqual(out["parts"], [
            {"text": "Use "}, {"tag": "code", "text": "push.py", "children": []}, {"text": " and "},
            {"tag": "strong", "text": "bold", "children": []}, {"text": " with "}, {"text": "a link"},
            {"text": " <b>end</b>"}])

    def test_every_bound_sets_truncated(self):
        def releases(n):
            return "".join("## V1.0.%d – 2026-01-01\n\nNote %d.\n\n" % (i, i) for i in range(n))
        cases = {
            "start block": ("x" * 25000 + "\n\n" + HEAD + "Note.\n",
                            lambda p: len(p["intro"][0]["text"]) == 4000),
            "section title": (HEAD + "### " + "t" * 300 + "\n- p\n",
                              lambda p: len(p["releases"][0]["sections"][0]["title"]) == 200),
            "item": (HEAD + "- " + "i" * 5000 + "\n", lambda p: len(p["releases"][0]["blocks"][0]["text"]) == 4000),
            "paragraph": (HEAD + "p" * 5000 + "\n", lambda p: len(p["releases"][0]["blocks"][0]["text"]) == 4000),
            "continuation": (HEAD + "- start\n" + "".join("  " + "c" * 1000 + "\n" for _ in range(45)),
                             lambda p: len(p["releases"][0]["blocks"]) == 1
                             and len(p["releases"][0]["blocks"][0]["text"]) == 4000),
            "input": (HEAD + ("w" * 99 + "\n\n") * 700,
                      lambda p: sum(len(b["text"]) for b in self.blocks(p)) < 65536
                      and len(self.blocks(p)) < 700),
            "releases": (releases(70), lambda p: len(p["releases"]) == 64),
            "sections": (HEAD + "".join("### S%d\n- p%d\n\n" % (i, i) for i in range(500)),
                         lambda p: len(p["releases"][0]["sections"]) == 32 and p["releases"][0]["blocks"] == []
                         and p["releases"][0]["sections"][-1]["blocks"] == [{"kind": "item", "text": "p31"}]),
            "blocks": (HEAD + "".join("- p%d\n" % i for i in range(2500)),
                       lambda p: len(self.blocks(p)) == 2000),
        }
        for name, (document, bounded) in cases.items():
            with self.subTest(name):
                parsed = self.parse(document)["parsed"]
                self.assertTrue(bounded(parsed))
                self.assertTrue(parsed["truncated"])

    def test_no_release_heading_throws(self):
        for document in ("# Changelog\n\nJust text.\n", "## V1.0 – 2026-01-01\n", "## V1.0.0 - 2026-01-01\n"):
            with self.subTest(document=document):
                self.assertEqual(self.parse(document), {"error": "public_changelog_invalid", "failures": []})

    def test_shipped_changelog_parses_untruncated(self):
        document = (Path(REPO)/"changelog.txt").read_text(encoding="utf-8")
        parsed = self.parse(document)["parsed"]
        self.assertEqual(len(parsed["releases"]), len(re.findall(r"^## V", document, re.M)))
        self.assertGreater(len(parsed["releases"]), 0)
        self.assertFalse(parsed["truncated"])
        for block in self.blocks(parsed):
            self.assertFalse(block["text"].startswith(("###", "- ")), block["text"][:60])


if __name__ == "__main__":unittest.main()
