#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Reproduce the approved OFL font derivatives from an explicit offline source cache.

Install requirements-fonts.txt on CPython 3.13 first. No download is performed.
See docs/fonts.md for source URLs, cache contents, licenses and reproducibility limits.
Normal push.py builds never import this module or its host-only dependencies.
"""
import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fonts" / "source-manifest.json"
NAME_IDS = [0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 13, 14, 16, 17]


class FontBuildError(ValueError):
    """A source, dependency or reproduced output does not match the approved profile."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_verified(path, digest):
    data = Path(path).read_bytes()
    if sha256(data) != digest:
        raise FontBuildError("SHA256 mismatch: " + Path(path).name)
    return data


def validate_face(path, face, original=None):
    from fontTools.ttLib import TTFont
    data = read_verified(path, face["sha256"])
    if len(data) != face["bytes"]:
        raise FontBuildError("Size mismatch: " + face["output"])
    with TTFont(path, recalcTimestamp=False) as font:
        if set(font.getBestCmap()) != set(face["unicodes"]):
            raise FontBuildError("Exact cmap mismatch: " + face["output"])
        if font["OS/2"].usWeightClass != face["weight"]:
            raise FontBuildError("Weight mismatch: " + face["output"])
        names = font["name"]
        if names.getDebugName(1) != face["family"] or names.getDebugName(2) != face["style"]:
            raise FontBuildError("Derivative name mismatch: " + face["output"])
        for name_id in (0, 13, 14):
            if not names.getDebugName(name_id):
                raise FontBuildError("Attribution/license missing: " + face["output"])
            if original is not None:
                if names.getDebugName(name_id) != original["name"].getDebugName(name_id):
                    raise FontBuildError("Attribution/license changed: " + face["output"])
        cmap = font.getBestCmap()
        # Sans uses its retained GSUB tnum feature; default cmap digits are proportional.
        glyphs = [cmap[ord(digit)] for digit in "0123456789"]
        if "GSUB" in font:
            gsub = font["GSUB"].table
            for feature in gsub.FeatureList.FeatureRecord:
                if feature.FeatureTag == "tnum":
                    for index in feature.Feature.LookupListIndex:
                        for table in gsub.LookupList.Lookup[index].SubTable:
                            glyphs = [table.mapping.get(glyph, glyph) for glyph in glyphs]
        advances = {font["hmtx"].metrics[glyph][0] for glyph in glyphs}
        if len(advances) != 1:
            raise FontBuildError("Digits are not tabular: " + face["output"])
    return data


def build(source_cache, output_dir, check=False):
    """Validate every input and staged output before replacing any destination file."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for package, version in manifest["dependencies"].items():
        if metadata.version(package) != version:
            raise FontBuildError("Install the exact dependencies in requirements-fonts.txt: " + package)
    cache, output = Path(source_cache), Path(output_dir)
    for filename, spec in manifest["sources"].items():
        read_verified(cache / filename, spec["sha256"])
    archive = manifest["archive"]
    read_verified(cache / archive["filename"], archive["sha256"])
    with zipfile.ZipFile(cache / archive["filename"]) as zipped:
        if zipped.read(archive["member"]) != (cache / "FiraCode-SemiBold.ttf").read_bytes():
            raise FontBuildError("Code source differs from the pinned release archive")
    notices = {}
    for filename, spec in manifest["licenses"].items():
        notices[spec["output"]] = read_verified(cache / filename, spec["sha256"])
    # Stage on the destination filesystem for atomic os.replace. Never create the
    # output directory on --check or until input verification has succeeded.
    if check and not output.is_dir():
        raise FontBuildError("Output directory missing")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".font-build-", dir=output.parent) as folder:
        staged = Path(folder)
        generated = {}
        for face in manifest["faces"]:
            with TTFont(cache / face["source"], recalcTimestamp=False) as font:
                if not set(face["unicodes"]) <= set(font.getBestCmap()):
                    raise FontBuildError("Input is missing required Unicode: " + face["source"])
                settings = subset.Options()
                settings.flavor = "woff2"
                settings.recalc_timestamp = False
                settings.hinting = False
                settings.name_IDs = NAME_IDS
                settings.name_legacy = True
                settings.name_languages = [0x409]
                settings.harfbuzz_repacker = False
                settings.ignore_missing_unicodes = False
                settings.layout_features = face["layout_features"]
                tool = subset.Subsetter(options=settings)
                tool.populate(unicodes=face["unicodes"])
                tool.subset(font)
                family, style = face["family"], face["style"]
                names = {1: family, 2: style, 3: family + " 1.0; " + font["name"].getDebugName(5),
                         4: family + " " + style, 6: family.replace(" ", "") + "-" + style,
                         16: family, 17: style}
                for record in font["name"].names:
                    if record.nameID in names:
                        record.string = names[record.nameID].encode(record.getEncoding())
                font.flavor = "woff2"
                font.recalcTimestamp = False
                path = staged / face["output"]
                font.save(path, reorderTables=True)
                generated[face["output"]] = validate_face(path, face, original=font)
        generated.update(notices)
        for filename, data in generated.items():
            path = staged / filename
            path.write_bytes(data)
            if check and (not (output / filename).is_file() or (output / filename).read_bytes() != data):
                raise FontBuildError("Committed font/notice differs: " + filename)
        if not check:
            # All sources, output hashes/cmaps/names and notices passed first.
            for filename in generated:
                os.replace(staged / filename, output / filename)
    return {face["output"]: {"bytes": face["bytes"], "sha256": face["sha256"]}
            for face in manifest["faces"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path, required=True, help="explicit directory of pinned source files")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "fonts")
    parser.add_argument("--check", action="store_true", help="reproduce and compare without replacing outputs")
    args = parser.parse_args()
    try:
        report = build(args.source_cache, args.output_dir, args.check)
    except (FontBuildError, OSError, metadata.PackageNotFoundError, ImportError) as error:
        parser.exit(1, str(error) + "\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
