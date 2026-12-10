# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for restore entry; no test discovery or device access."""

import support
import ast
import asyncio
import hashlib
import json
import os
import tempfile
import warnings
from unittest import mock
from support import REPO
import tracking
from fakes import FIX

def tracking_tree():
    """Every module of tracking/ parsed into one syntax tree."""
    folder, body = os.path.join(REPO, "tracking"), []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as source:
                body += ast.parse(source.read()).body
    return ast.Module(body=body, type_ignores=[])


def fix(index, step=0):
    return dict(FIX, lon=8 + index * .00002, lon_e8=800000000 + index * 2000,
                lat_e8=5000000000 + step * 1000)


def rich_survey(tracker, paused=False):
    tracker.create_project("Alpha", "first")
    tracker.start_line("A1", .2, {"k": "v"})
    for index in range(4): tracker.add_vertex(fix(index, 1))
    tracker.add_asset("tree", "T1", "on A1", fix(50, 2))
    tracker.add_vertex(fix(4, 1))
    tracker.set_line_state("finish")
    tracker.start_line("A2", .5)
    for index in range(3): tracker.add_vertex(fix(10 + index, 3))
    tracker.set_line_state("finish")
    tracker.create_project("Beta")
    tracker.add_asset("tap", "T2", "", fix(60, 5), link_to_active_line=False)
    tracker.start_line("B1", .2)
    for index in range(3): tracker.add_vertex(fix(20 + index, 4))
    if paused: tracker._pause_for_capacity()
    return tracker


def without_order(value):
    if isinstance(value, dict):
        return dict((key, without_order(item)) for key, item in value.items()
                    if key != "record_order")
    if isinstance(value, list): return [without_order(item) for item in value]
    return value


def invariants(backup):
    """What a restore must keep: features, line lengths, profile IDs, selection."""
    return {"profiles": sorted(profile["id"] for profile in backup["profiles"]),
            "selection": (backup["active_project_id"], backup["active_line_id"],
                          backup["auto_distance_m"]),
            "projects": [(project["id"], project["name"], project.get("description"),
                          [(line["id"], line["name"], line["state"], line.get("properties"),
                            line.get("recording_mode"), line["coordinates"],
                            without_order(line["measurements"]),
                            line["_summary"]["vertex_count"],
                            round(line["_summary"]["length_m"], 6))
                           for line in project["lines"]],
                          without_order(project["points"]))
                         for project in backup["projects"]]}


def with_integrity(rows):
    rows = [raw for raw in rows if not (isinstance(json.loads(raw), dict) and
                                        json.loads(raw).get("record") == "integrity")]
    digest = hashlib.sha256()
    for raw in rows: digest.update(raw.encode("utf-8"))
    return rows + [json.dumps({"record": "integrity", "algorithm": "sha256",
                               "content_sha256": digest.hexdigest(),
                               "records": len(rows)}) + "\n"]


def restore(kind, tracker, source):
    if kind == "json": return tracker.restore(source.backup())
    if kind == "json_async": return asyncio.run(tracker.restore_async(source.backup()))
    rows = list(source.iter_backup_ndjson())
    if kind == "ndjson": return tracker.restore_ndjson(iter(rows))
    return asyncio.run(tracker.restore_ndjson_async(iter(rows)))


ENTRIES = ("json", "json_async", "ndjson", "ndjson_async")


class RestoreFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-restore-entry-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def tracker(self, name, **options):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, name), **options)
        self.addCleanup(self.close, tracker)
        return tracker

    @staticmethod
    def close(tracker):
        try: tracker.point_store.close(); tracker._sync_journal(True)
        except Exception: pass


__all__ = [
    'ENTRIES',
    'RestoreFixture',
    'fix',
    'invariants',
    'restore',
    'rich_survey',
    'tracking_tree',
    'with_integrity',
    'without_order',
]
