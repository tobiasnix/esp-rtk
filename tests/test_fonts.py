# SPDX-License-Identifier: AGPL-3.0-only
"""Offline production contracts; font rebuilding uses separate pinned host dependencies."""
import host_fakes  # noqa: F401 - disables real serial access and resolves checkout imports
import ast
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import push
import ui
import assets

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = {
    "fira-sans-400.woff2": (14504, "e8608d489c529603a38ac09746f7813d6f732e23cf2a35b8984f41068de1c025"),
    "fira-sans-600.woff2": (14836, "bd556e6cf0af6e6b4fca87b718f3d94649a7d0e1524b08ff73e0601f64ebaa29"),
    "fira-code-600.woff2": (2404, "6092253144fd454a938adbc928932c0f9b5202d945e68da544587f89d8cf36f8"),
}


class TestFonts(unittest.TestCase):
    def test_exact_approved_binary_outputs_and_license_sources(self):
        manifest = json.loads((ROOT / "fonts/source-manifest.json").read_text())
        self.assertEqual({row["output"]: (row["bytes"], row["sha256"]) for row in manifest["faces"]}, OUTPUTS)
        self.assertEqual({p.name for p in (ROOT / "fonts").glob("*.woff2")}, set(OUTPUTS))
        for name, (size, digest) in OUTPUTS.items():
            data = (ROOT / "fonts" / name).read_bytes()
            self.assertEqual(data[:4], b"wOF2")
            self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (size, digest))
            self.assertIn("fonts/" + name, push.VERSIONED_ASSETS)
            self.assertFalse((ROOT / "fonts" / (name + ".gz")).exists())
        for row in manifest["licenses"].values():
            data = (ROOT / "fonts" / row["output"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), row["sha256"])
            self.assertIn(b"SIL OPEN FONT LICENSE", data)
        self.assertEqual(sum(size for size, _sha in OUTPUTS.values()), 31744)

    def test_fixed_repertoires_exclusions_weights_and_features(self):
        manifest = json.loads((ROOT / "fonts/source-manifest.json").read_text())
        sans = set(range(0x20, 0x7f)) | set(range(0xa0, 0x100)) | set(map(ord, "€–—‘’‚“”„…·•‹›±×÷°µσΔ≥≤→ĄĆĘŁŃÓŚŹŻąćęłńóśźż"))
        mono = set(map(ord, '0123456789+−-,.:/%°\'"m s km h dBm Hz MB KB'))
        self.assertEqual((len(sans), len(mono)), (225, 32))
        for face, weight in zip(manifest["faces"], (400, 600, 600)):
            points = set(face["unicodes"])
            self.assertEqual(points, mono if face["family"] == "RTK Mono" else sans)
            self.assertEqual(face["weight"], weight)
            self.assertTrue(set(map(ord, "✓✕▲◌●◐○")).isdisjoint(points))
            self.assertIn("tnum", face["layout_features"])
            if face["family"] == "RTK Mono":
                self.assertNotIn("liga", face["layout_features"])

    def test_exact_font_version_substitution_tracks_checkout_authority(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "styles").mkdir()
            (root / "styles/02-fonts.css").write_bytes((ROOT / "styles/02-fonts.css").read_bytes())
            for version in ("font-test-one", "font-test-two"):
                (root / "assets.py").write_text('ASSET_VERSION = "' + version + '"\n')
                css = push.render_app_css(root)
                self.assertNotIn(b"ASSET_VERSION", css)
                for filename in OUTPUTS:
                    self.assertIn(("/fonts/" + filename + "?v=" + version).encode(), css)
            (root / "assets.py").write_text("unrelated = 1\n")
            with self.assertRaisesRegex(push.BuildError, "ASSET_VERSION"):
                push.render_app_css(root)

    def test_one_matching_app_preload_and_no_login_preload(self):
        self.assertEqual(ui.APP_V2.count('rel="preload"'), 1)
        self.assertIn('href="/fonts/fira-sans-400.woff2?v=' + assets.ASSET_VERSION + '" as="font" type="font/woff2" crossorigin', ui.APP_V2)
        self.assertNotIn('rel="preload"', ui.APP_V2_LOGIN)
        self.assertIn('/app.css?v=' + assets.ASSET_VERSION, ui.APP_V2_LOGIN)
        css = (ROOT / "app.css").read_text()
        self.assertIn('/fonts/fira-sans-400.woff2?v=' + assets.ASSET_VERSION, css)
        self.assertEqual(css.count("font-display:swap"), 3)
        self.assertIn("font-synthesis:none", css)
        self.assertIn("font-variant-numeric:tabular-nums", css)
        self.assertIn('--font:"RTK Sans",system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif', css)
        self.assertIn('--mono:"RTK Mono",ui-monospace,SFMono-Regular,Consolas,monospace', css)

    def test_normal_build_never_imports_font_dependencies_or_builder(self):
        with mock.patch("builtins.__import__", wraps=__import__) as imported:
            self.assertEqual(push.render_app_css(ROOT), (ROOT / "app.css").read_bytes())
            self.assertEqual(push.check_build(ROOT), [])
        self.assertFalse({"fontTools", "brotli", "build_fonts"} & {call.args[0] for call in imported.call_args_list})
        module = ast.parse((ROOT / "tools/build_fonts.py").read_text())
        imports = {alias.name for node in ast.walk(module) if isinstance(node, ast.Import) for alias in node.names}
        self.assertFalse({"requests", "urllib", "socket"} & imports)


class TestFontHTTP(unittest.TestCase):
    def request(self, method, path, gzip=True):
        from http_request_fixtures import http_request
        raw = (method + " " + path + " HTTP/1.1\r\nHost: local.test\r\n" +
               ("Accept-Encoding: gzip, deflate, br\r\n" if gzip else "") + "\r\n").encode()
        before = os.getcwd()
        try:
            os.chdir(ROOT)
            return http_request(raw).partition(b"\r\n\r\n")[::2]
        finally:
            os.chdir(before)

    def test_production_get_head_raw_bytes_csp_and_immutable_cache(self):
        from support import web
        from web_routing import ROUTES
        for name, (size, _digest) in OUTPUTS.items():
            for method in ("GET", "HEAD"):
                for gzip in (False, True):
                    with self.subTest(name=name, method=method, gzip=gzip):
                        head, body = self.request(method, "/fonts/" + name + "?v=" + assets.ASSET_VERSION, gzip)
                        self.assertIn(b"200 OK", head)
                        self.assertIn(b"Content-Type: font/woff2", head)
                        self.assertIn(b"Content-Length: " + str(size).encode(), head)
                        self.assertIn(b"max-age=31536000, immutable", head)
                        self.assertIn(b"Content-Security-Policy: " + web.CONTENT_SECURITY_POLICY.encode(), head)
                        self.assertNotIn(b"Content-Encoding:", head)
                        self.assertEqual(body, b"" if method == "HEAD" else (ROOT / "fonts" / name).read_bytes())
            self.assertEqual(ROUTES["/fonts/" + name][0], ("GET", "HEAD"))
        self.assertIn("font-src 'self'", web.CONTENT_SECURITY_POLICY)
        self.assertNotIn("'unsafe-inline'", web.CONTENT_SECURITY_POLICY)

    def test_unlisted_font_source_license_and_traversal_paths_are_not_public(self):
        for path in ("/fonts/missing.woff2", "/fonts/OFL-Sans.txt", "/fonts/source-manifest.json",
                     "/fonts/../assets.py", "/fonts/fira-sans-400.woff2.gz"):
            with self.subTest(path=path):
                head, _body = self.request("GET", path)
                self.assertIn(b"404 Not Found", head)

    def test_stray_gzip_sidecar_is_ignored_for_woff2(self):
        import asyncio
        from support import web, FakeStreamWriter
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "face.woff2"
            path.write_bytes(b"raw-woff2")
            Path(str(path) + ".gz").write_bytes(b"stray-sidecar")
            writer = FakeStreamWriter()
            asyncio.run(web._http_send_file(writer, str(path), "font/woff2", "GET", True))
            head, _, body = bytes(writer.data).partition(b"\r\n\r\n")
            self.assertEqual(body, b"raw-woff2")
            self.assertNotIn(b"Content-Encoding", head)
