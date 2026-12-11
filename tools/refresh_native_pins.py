#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Verify or refresh the native visual certificate pins.

tests/acceptance/lib/visual-native-certificate-pins.json lists one {path, sha256}
record per frozen file; tests/acceptance/lib/visual-native-certificate.js refuses
to run the native visual fixtures when any of them differs. Paths are relative to
the repository root, except "@playwright-core/..." which name files of the
installed playwright-core package (a frozen external dependency).

Membership is checked against an independent rule (MEMBERSHIP below: the served
bundle and its sources, styles, fonts, the acceptance harness and its fixtures,
minus the listed exclusions, plus the six playwright-core files) applied to the
files Git tracks: a tracked file the rule expects but the pins lack, a record the
rule does not expect, a record whose file vanished and a matching file Git does not
track (untracked or ignored) all fail. Every path, recorded or newly discovered,
must be canonical, not a symlink, and stay inside the repository (or the
playwright-core package) before it is hashed.

Modes:
  --check   verify only; exit 1 on any digest, membership or path problem.
  --write   refresh changed digests, add expected files and drop records of
            removed files. Refused while a refreshed, added or dropped input has
            uncommitted changes, including an uncommitted deletion (unless
            --allow-dirty); prints the commit whose files it hashed.
  (none)    dry run: list what --write would change, write nothing, exit 2.

The tool never rewrites a dependency pin and keeps the file's exact formatting.
Dependency pins are verified when playwright-core can be resolved (--playwright-core
DIR, else Node's resolution from the root) and are reported as skipped otherwise,
unless --require-dependencies is given.

Only the integrator refreshes these pins, after a reviewed merge, in a commit of
its own (ruling R-15). Lane branches run the host suite with ESP_RTK_LANE=1, which
skips test_native_certificate_pins_match_tree; integration and CI run it.
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys

PINS = "tests/acceptance/lib/visual-native-certificate-pins.json"
DEPENDENCY = "@playwright-core/"
MEMBERSHIP = {
    # One directory level each ("*" never crosses "/").
    "include": ["*.js", "*.css", "src/*.js", "i18n/*.js", "styles/*.css", "fonts/*.woff2", "fonts/*.txt", "fonts/*.json",
                "tests/*.js", "tests/acceptance/*.js", "tests/acceptance/lib/*.js", "tests/acceptance/lib/*.json",
                "tests/fixtures/*.json", "tests/fixtures/*.geojson", "tests/fixtures/*.py"],
    "files": ["assets.py", "i18n-pl.json", "push.py", "ui.py", "web.py"],
    "exclude": ["tests/gst_display_acceptance.js", "tests/acceptance/lib/gst-expiry.js",
                "tests/acceptance/lib/visual-state-cue-checks.js", "tests/acceptance/lib/visual-state-cue-paint-checks.js",
                "tests/acceptance/lib/visual-state-cues.js", PINS],
    "dependencies": ["index.js", "package.json", "browsers.json", "lib/bootstrap.js", "lib/coreBundle.js",
                     "lib/utilsBundle.js"],
}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encode(records):
    return json.dumps(records, indent=2) + "\n"


def load(pins_path):
    text = Path(pins_path).read_text(encoding="utf-8")
    records = json.loads(text)
    if not isinstance(records, list) or any(not isinstance(item, dict) or set(item) != {"path", "sha256"}
                                            or not isinstance(item["path"], str) for item in records):
        raise ValueError("%s: expected a list of {path, sha256} records" % pins_path)
    paths = [item["path"] for item in records]
    if len(set(paths)) != len(paths):
        raise ValueError("%s: duplicate paths" % pins_path)
    if encode(records) != text:
        raise ValueError("%s: not in canonical formatting; refusing to reformat it" % pins_path)
    return records


def canonical(name):
    """True for a plain relative POSIX path without empty, "." or ".." segments."""
    return (bool(name) and "\\" not in name and "\0" not in name and not name.startswith("/")
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and str(PurePosixPath(name)) == name)


def contained(base, name):
    """base/name resolved (symlinks included), or None when it leaves base."""
    base = Path(os.path.realpath(base))
    target = Path(os.path.realpath(base / name))
    return target if target == base or base in target.parents else None


def tracked_files(root):
    """Git-tracked paths under root, or None when root is not a Git checkout."""
    result = subprocess.run(["git", "ls-files", "-z", "--full-name"], cwd=root, capture_output=True, timeout=60,
                            env={key: value for key, value in os.environ.items() if not key.startswith("GIT_")})
    if result.returncode:
        return None
    return {name for name in result.stdout.decode("utf-8", "surrogateescape").split("\0") if name}


def rule_matches(name):
    if name in MEMBERSHIP["exclude"]:
        return False
    if name in MEMBERSHIP["files"]:
        return True
    folder, _, entry = name.rpartition("/")
    return any(pattern.rpartition("/")[0] == folder and fnmatch.fnmatchcase(entry, pattern.rpartition("/")[2])
               for pattern in MEMBERSHIP["include"])


def on_disk(root):
    """Files under root that the membership rule matches, tracked or not."""
    root = Path(root)
    found = set()
    for pattern in MEMBERSHIP["include"]:
        folder, _, mask = pattern.rpartition("/")
        directory = root / folder if folder else root
        if directory.is_dir():
            for entry in os.listdir(directory):
                if fnmatch.fnmatchcase(entry, mask):
                    found.add((folder + "/" if folder else "") + entry)
    found |= {name for name in MEMBERSHIP["files"] if (root / name).exists() or (root / name).is_symlink()}
    return {name for name in found if rule_matches(name)}


def expected_paths(root):
    """(expected, untracked) paths.

    expected: tracked repository paths MEMBERSHIP expects; untracked: rule matches without tracking."""
    tracked = tracked_files(root)
    if tracked is None:
        raise ValueError("membership needs a Git checkout at %s" % root)
    expected = {name for name in tracked if rule_matches(name)} | set(MEMBERSHIP["files"])
    return expected, sorted(on_disk(root) - tracked)


def playwright_core_dir(root, explicit):
    if explicit:
        return Path(explicit)
    node = shutil.which("node") or shutil.which("nodejs")
    if not node:
        return None
    result = subprocess.run([node, "-p", "require.resolve('playwright-core/package.json')"], cwd=root,
                            capture_output=True, text=True, timeout=30)
    return Path(result.stdout.strip()).parent if result.returncode == 0 and result.stdout.strip() else None


def compare(root, records, dependency_dir):
    """Digest, membership and path findings as a dict of lists."""
    report = {"changed": [], "missing": [], "skipped": [], "invalid": [], "unexpected": [], "unpinned": [], "removed": [],
              "untracked": []}
    expected, report["untracked"] = expected_paths(root)
    for name in sorted(expected):
        # Newly discovered paths are confined exactly like recorded ones before anything hashes them.
        if not canonical(name) or contained(root, name) is None or (Path(root) / name).is_symlink():
            report["invalid"].append(name)
    expected -= set(report["invalid"])
    expected_dependencies = {DEPENDENCY + name for name in MEMBERSHIP["dependencies"]}
    pinned = {record["path"] for record in records}
    for name in sorted(expected - pinned) + sorted(expected_dependencies - pinned):
        report["unpinned"].append(name)
    for record in records:
        name = record["path"]
        dependency = name.startswith(DEPENDENCY)
        relative = name[len(DEPENDENCY):] if dependency else name
        if not canonical(relative):
            report["invalid"].append(name)
            continue
        if dependency:
            if name not in expected_dependencies:
                report["unexpected"].append(name)
                continue
            if dependency_dir is None:
                report["skipped"].append(name)
                continue
            path = contained(dependency_dir, relative)
        else:
            path = contained(root, relative)
            if (Path(root) / relative).is_symlink():
                path = None
            if path is not None and name not in expected:
                (report["unexpected"] if path.is_file() else report["removed"]).append(name)
                continue
        if path is None:
            report["invalid"].append(name)
            continue
        if not path.is_file():
            report["missing"].append(name)
            continue
        actual = sha256(path)
        if actual != record["sha256"]:
            report["changed"].append((record, actual))
    return report


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)


def reviewed_commit(root, paths):
    """(commit, dirty paths) of root, or (None, reason) without a usable Git checkout."""
    head = git(root, "rev-parse", "--verify", "HEAD")
    if head.returncode:
        return None, "not a Git checkout with a commit"
    status = git(root, "status", "--porcelain", "--untracked-files=all", "--", *sorted(paths))
    if status.returncode:
        return None, status.stderr.strip() or "git status failed"
    dirty = sorted(line[3:] for line in status.stdout.splitlines() if line.strip())
    return head.stdout.strip(), dirty


def parse(argv):
    head, _, tail = __doc__.partition("\n\n")
    parser = argparse.ArgumentParser(description=head, epilog=tail, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify only, never write")
    mode.add_argument("--write", action="store_true", help="refresh digests and membership of repository records")
    parser.add_argument("--path", action="append", default=[], metavar="PATH",
                        help="with --write: refresh only this changed pinned path (repeatable); other changes refuse the write")
    parser.add_argument("--allow-dirty", action="store_true",
                        help="with --write: hash working-tree files even when they differ from the checked-out commit")
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        help="repository root (default: this checkout)")
    parser.add_argument("--pins", default=None, help="pin file (default: <root>/" + PINS + ")")
    parser.add_argument("--playwright-core", default=None, metavar="DIR",
                        help="installed playwright-core package directory for the dependency pins")
    parser.add_argument("--require-dependencies", action="store_true",
                        help="fail when the dependency pins cannot be verified")
    args = parser.parse_args(argv)
    if (args.path or args.allow_dirty) and not args.write:
        parser.error("--path and --allow-dirty require --write")
    return args


def main(argv=None):
    args = parse(argv)
    root = Path(args.root).resolve()
    pins_path = Path(args.pins) if args.pins else root / PINS
    try:
        records = load(pins_path)
        report = compare(root, records, playwright_core_dir(root, args.playwright_core))
    except (OSError, ValueError) as error:
        print("error: %s" % error, file=sys.stderr)
        return 1
    for kind in ("invalid", "unexpected", "untracked", "missing", "removed", "unpinned"):
        for name in report[kind]:
            print("%-11s %s" % (kind, name))
    for record, actual in report["changed"]:
        print("changed     %s %s -> %s" % (record["path"], record["sha256"], actual))
    if report["skipped"]:
        print("skipped     %d dependency pins (playwright-core not resolvable; use --playwright-core DIR)" % len(report["skipped"]))
    unverified = bool(report["skipped"]) and args.require_dependencies
    summary = ("%d pins: %d changed, %d missing, %d removed, %d unpinned, %d unexpected, %d untracked, %d invalid, "
               "%d dependency pins skipped") % (
        len(records), len(report["changed"]), len(report["missing"]), len(report["removed"]), len(report["unpinned"]),
        len(report["unexpected"]), len(report["untracked"]), len(report["invalid"]), len(report["skipped"]))
    print(summary)
    if args.check:
        failing = any(report[kind] for kind in ("changed", "missing", "removed", "unpinned", "unexpected", "invalid",
                                                 "untracked"))
        return 1 if failing or unverified else 0

    changed = report["changed"]
    selected = [(record, actual) for record, actual in changed if not args.path or record["path"] in args.path]
    unknown = sorted(set(args.path) - {record["path"] for record in records})
    current = sorted(set(args.path) - {record["path"] for record, _ in changed} - set(unknown))
    dependency_changes = [record["path"] for record, _ in changed if record["path"].startswith(DEPENDENCY)]
    additions = [name for name in report["unpinned"] if not name.startswith(DEPENDENCY)]
    refusals = []
    for kind, text in (("invalid", "non-canonical or escaping paths"), ("unexpected", "records the membership rule does not expect"),
                       ("missing", "expected files are missing"), ("untracked", "files Git does not track")):
        if report[kind]:
            refusals.append(text + ": " + ", ".join(report[kind]))
    if any(name.startswith(DEPENDENCY) for name in report["unpinned"]):
        refusals.append("dependency pins are missing")
    if dependency_changes:
        refusals.append("dependency pins differ: " + ", ".join(dependency_changes))
    if unverified:
        refusals.append("dependency pins could not be verified")
    if unknown:
        refusals.append("not pinned: " + ", ".join(unknown))
    if current:
        refusals.append("already current: " + ", ".join(current))
    if args.path and (len(selected) != len(changed) or additions or report["removed"]):
        refusals.append("other pinned files changed as well; name them with --path or omit --path")
    if refusals:
        print("refused: " + "; ".join(refusals), file=sys.stderr)
        return 1
    if not args.write:
        print("dry run: %d refreshed, %d added, %d dropped; pass --write to write them" % (
            len(selected), len(additions), len(report["removed"])), file=sys.stderr)
        return 2
    if not selected and not additions and not report["removed"]:
        print("nothing to refresh")
        return 0
    # A dropped record is an input too: its deletion must be committed like any refreshed file.
    inputs = {record["path"] for record, _ in selected} | set(additions) | set(report["removed"])
    commit, dirty = reviewed_commit(root, inputs)
    if commit is None:
        if not args.allow_dirty:
            print("refused: cannot prove the inputs are committed (%s); pass --allow-dirty to hash them anyway" % dirty,
                  file=sys.stderr)
            return 1
        print("hashing working-tree files without a reviewed commit (--allow-dirty)")
    else:
        if dirty and not args.allow_dirty:
            print("refused: uncommitted changes in pinned inputs: %s; commit them (or pass --allow-dirty)" % ", ".join(dirty),
                  file=sys.stderr)
            return 1
        print("hashing the files of commit %s%s" % (commit, " plus uncommitted changes (--allow-dirty)" if dirty else ""))
    digests = {record["path"]: actual for record, actual in selected}
    refreshed = [dict(record, sha256=digests.get(record["path"], record["sha256"])) for record in records
                 if record["path"] not in report["removed"]]
    for name in additions:
        path = contained(root, name)
        if path is None or not canonical(name) or (root / name).is_symlink() or not path.is_file():
            print("refused: %s escapes the repository" % name, file=sys.stderr)
            return 1
        refreshed.append({"path": name, "sha256": sha256(path)})
        print("added       %s" % name)
    repository = sorted((item for item in refreshed if not item["path"].startswith(DEPENDENCY)), key=lambda item: item["path"])
    if [item for item in records if not item["path"].startswith(DEPENDENCY)] == sorted(
            (item for item in records if not item["path"].startswith(DEPENDENCY)), key=lambda item: item["path"]):
        refreshed = repository + [item for item in refreshed if item["path"].startswith(DEPENDENCY)]
    pins_path.write_text(encode(refreshed), encoding="utf-8")
    print("refreshed %d, added %d, dropped %d pins in %s" % (len(selected), len(additions), len(report["removed"]), pins_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
