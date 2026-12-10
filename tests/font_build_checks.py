#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit host-only rebuild gate: python tests/font_build_checks.py --source-cache DIR.

Requires requirements-fonts.txt. Inputs are independently provisioned pinned
upstream files; no private workspace path or download is built into this test.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def snapshot(folder):
    return {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in folder.iterdir() if path.is_file()}


def run_checks(cache):
    spec = importlib.util.spec_from_file_location("build_fonts", ROOT / "tools/build_fonts.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    manifest = json.loads(builder.MANIFEST.read_text())
    sources = {**manifest["sources"], **manifest["licenses"],
               manifest["archive"]["filename"]: manifest["archive"]}
    before = snapshot(ROOT / "fonts")
    with tempfile.TemporaryDirectory(prefix="rtk-font-checks-") as temporary:
        scratch = Path(temporary)
        for name in ("first", "second"):
            # A fresh interpreter for each build proves process-independent output.
            subprocess.run([sys.executable, str(ROOT / "tools/build_fonts.py"),
                            "--source-cache", str(cache), "--output-dir", str(scratch / name)],
                           check=True, stdout=subprocess.DEVNULL)
        first, second = scratch / "first", scratch / "second"
        assert {p.name: p.read_bytes() for p in first.iterdir()} == {p.name: p.read_bytes() for p in second.iterdir()}
        builder.build(cache, ROOT / "fonts", check=True)
        assert snapshot(ROOT / "fonts") == before, "--check rewrote committed outputs"
        local = scratch / "sources"
        local.mkdir()
        for name in sources:
            shutil.copyfile(cache / name, local / name)
        original = snapshot(first)
        for name in sources:
            data = (local / name).read_bytes()
            (local / name).write_bytes(data + b"drift")
            try:
                builder.build(local, first)
            except builder.FontBuildError as error:
                assert "SHA256 mismatch" in str(error), str(error)
            else:
                raise AssertionError("source drift accepted: " + name)
            assert snapshot(first) == original, "bad source replaced an output"
            (local / name).write_bytes(data)
        # An output-profile mismatch must fail only in staging and replace none.
        bad = json.loads(builder.MANIFEST.read_text())
        bad["faces"][-1]["sha256"] = "0" * 64
        altered = scratch / "bad-manifest.json"
        altered.write_text(json.dumps(bad))
        pinned = builder.MANIFEST
        builder.MANIFEST = altered
        try:
            try:
                builder.build(local, first)
            except builder.FontBuildError as error:
                assert "SHA256 mismatch" in str(error), str(error)
            else:
                raise AssertionError("output drift accepted")
            assert snapshot(first) == original, "bad generated output replaced earlier valid outputs"
        finally:
            builder.MANIFEST = pinned
        # A corrupted installed face is refused in check mode without repair.
        path = first / manifest["faces"][0]["output"]
        path.write_bytes(b"corrupt")
        corrupt = snapshot(first)
        try:
            builder.build(local, first, check=True)
        except builder.FontBuildError as error:
            assert "Committed font/notice differs" in str(error), str(error)
        else:
            raise AssertionError("corrupt committed output accepted")
        assert snapshot(first) == corrupt
    print("font-build-checks=ok (two fresh processes; input/output drift; exact cmap/names/license; atomic validation; read-only check)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path, required=True)
    run_checks(parser.parse_args().source_cache)


if __name__ == "__main__":
    main()
