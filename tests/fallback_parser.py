# SPDX-License-Identifier: AGPL-3.0-only
"""Python side of the Z1d parser proof (tests/fallback_parser.js, Acorn); no test discovery.

check_bundle(root, reference, shipped) -> the proof for a whole bundle (bytes in, no newline
normalisation); check_constructs(root, items) -> per pinned construct. Node and the Debian package
node-acorn are required: a missing parser raises, it never skips.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fallback_parser.js")
NODE = shutil.which("node")


def _run(payload, root, folder):
    """Runs the parser; the dictionaries come from i18n.js as push.py renders it from root's sources."""
    if NODE is None:
        raise AssertionError("node is required for the Z1d parser proof")
    if payload.get("i18n") is None:
        sys.path.insert(0, os.path.dirname(HERE))
        import push
        payload["i18n"] = os.path.join(folder, "i18n.js")
        with open(payload["i18n"], "wb") as handle:
            handle.write(push.render_i18n_js(root))
    run = subprocess.run([NODE, SCRIPT], input=json.dumps(payload), capture_output=True, text=True,
                         timeout=300, cwd=root)
    if run.returncode:
        raise AssertionError("Z1d parser proof failed to run (is node-acorn installed?): " + run.stderr[-3000:])
    return json.loads(run.stdout)


def check_bundle(root, reference, shipped, i18n=None):
    """reference/shipped: bytes. i18n: path of an i18n.js (default: rendered from root's i18n/)."""
    with tempfile.TemporaryDirectory(prefix="z1d-parser-") as folder:
        paths = {}
        for name, data in (("reference", reference), ("shipped", shipped)):
            paths[name] = os.path.join(folder, name + ".js")
            with open(paths[name], "wb") as handle:
                handle.write(data)
        return _run({"mode": "bundle", "reference": paths["reference"], "shipped": paths["shipped"], "i18n": i18n},
                    root, folder)


def check_constructs(root, items, i18n=None):
    """items: [(id, reference text, shipped text)] -> {id: {"ok": bool, ...}}."""
    with tempfile.TemporaryDirectory(prefix="z1d-parser-") as folder:
        return _run({"mode": "constructs", "i18n": i18n,
                     "items": [{"id": key, "reference": reference, "shipped": shipped} for key, reference, shipped in items]},
                    root, folder)
