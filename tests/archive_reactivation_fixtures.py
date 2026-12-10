# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for archive reactivation; no test discovery or device access."""

import support
import asyncio
import os
import shutil
import tempfile
from unittest import mock
import tracking
import pointstore
from fakes import FIX
from restore_power_cut_fixtures import close, fix

def point_files(tracker):
    result = {}
    for number in tracker.point_store.segments:
        path = tracker.point_store._segment_path(number)
        with getattr(pointstore, "open", open)(path, "rb") as source: result[os.path.basename(path)] = source.read()
    return result


def inventory(tracker):
    value = tracker.backup()
    # Imported record orders are fresh global sequence positions; active orders
    # are asserted separately. Cached summaries do not change survey semantics.
    def clean(item):
        if isinstance(item, dict):
            return {key: clean(value) for key, value in item.items()
                    if key not in ("_summary", "updated_at", "record_order")}
        if isinstance(item, list): return [clean(value) for value in item]
        return item
    return clean(value)


def seed(tracker, orphan=False, active=12, archived=7):
    active_id = tracker.create_project("Synthetic alpha project")["id"]
    tracker.start_line("Active line", .2)
    for index in range(active): tracker.add_vertex(fix(index))
    tracker.set_line_state("finish")
    archived_id = tracker.create_project("Synthetic retired project")["id"]
    tracker.start_line("Retained path", .2)
    for index in range(archived): tracker.add_vertex(fix(100 + index))
    tracker.set_line_state("finish")
    tracker.add_asset("tree", "Reference tree", "synthetic", FIX, link_to_active_line=False)
    wanted = inventory(tracker)["projects"][-1]
    if orphan:
        metadata = tracker._finish_steps(tracker._archive_project_steps(archived_id))
    else:
        metadata = tracker.archive_project(archived_id)
    tracker.select_project(active_id)
    return metadata, wanted


class ReactivationFixture:
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="rtk-reactivation-")
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity", return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.folder = os.path.join(self.tmp.name, "base"); os.mkdir(self.folder)

    def tracker(self, folder=None, **options):
        value = tracking.Tracker(os.path.join(folder or self.folder, "survey"), **options)
        self.addCleanup(close, value)
        return value

    def copy(self, name):
        folder = os.path.join(self.tmp.name, name)
        if os.path.exists(folder): shutil.rmtree(folder)
        shutil.copytree(self.folder, folder)
        return folder


__all__ = [
    'ReactivationFixture',
    'inventory',
    'point_files',
    'seed',
]
