# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for tracking model; no test discovery or device access."""

import support
import asyncio
import json
import os
import tempfile
import warnings
from unittest import mock
import cfg
import tracking
from restore_entry_fixtures import fix

CLOCK_START = 1_800_000_000


def record_every_kind(tracker, clock):
    """Every kind a live survey writes, a profile change and a capacity pause."""
    def at(): clock[0] += 1
    alpha = tracker.create_project("Alpha", "first")["id"]; at()
    tracker.start_line("A1", .2, {"k": "v"}, fix(0, 1)); at()
    for index in range(1, 4): tracker.add_vertex(fix(index, 1)); at()
    with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89"}):
        tracker.add_asset("control", "K1", "", fix(50, 2)); at()
    tracker.set_line_state("pause"); at(); tracker.set_line_state("resume"); at()
    with mock.patch.dict(cfg.CONFIG, {"measurement_max_hdop": 1.4, "reference_frame": "ETRS89"}):
        tracker.add_vertex(fix(4, 1)); at()
    tracker.undo_last(); at()
    tracker.set_line_state("finish", {"note": "d"}); at()
    beta = tracker.create_project("Beta")["id"]; at()
    tracker.add_asset("tap", "", "", fix(60, 5), link_to_active_line=False); at()
    tracker.add_asset("tree", "", "", fix(61, 5), link_to_active_line=False); at()
    tracker.undo_last(); at()
    tracker.rename_project(beta, "Beta 2"); at()
    tracker.select_project(alpha); at()
    gamma = tracker.create_project("Gamma")["id"]; tracker.delete_project(gamma); at()
    tracker.select_project(beta); at()
    tracker.start_line("B1", .2, recording_mode="route"); at()
    for index in range(3): tracker.add_vertex(fix(20 + index, 4), source="automatic"); at()
    tracker._pause_for_capacity()
    return alpha, beta


def _without_volatile(value):
    """Drop the cached line summary and the activity time (both rebuilt on load)."""
    if isinstance(value, dict):
        return dict((key, _without_volatile(item)) for key, item in value.items()
                    if key not in ("_summary", "updated_at"))
    if isinstance(value, list): return [_without_volatile(item) for item in value]
    return value


def persistent(tracker):
    """What a reload must reproduce: backup, profiles, summaries and line lengths."""
    s = tracker.status()
    return _without_volatile(json.loads(json.dumps({
        "backup": tracker.backup(), "profiles": tracker.profiles,
        "projects": s["projects"], "active_project_lines": s["active_project_lines"],
        "active_line": dict(s["active_line"] or {}, recording_sec=None),
        "lengths": dict((key, round(value, 6)) for key, value in tracker._line_lengths.items())})))


def damage_checkpoint(path, variant):
    """Point a checkpoint record at a parent that does not exist.

    "line"/"asset": the first record of that kind names "project-nowhere";
    "vertex": a vertex for "line-nowhere" goes in before the footer.
    """
    with open(path) as source: rows = source.read().splitlines(True)
    if variant == "vertex":
        rows.insert(len(rows) - 1, json.dumps(
            {"record": "vertex", "line_id": "line-nowhere",
             "coordinate": [800000000, 5000000000, 1000], "measurement": {}}) + "\n")
    else:
        index = [json.loads(raw)["record"] for raw in rows].index(variant)
        record = json.loads(rows[index]); record["project_id"] = "project-nowhere"
        rows[index] = json.dumps(record) + "\n"
    with open(path, "w") as target: target.write("".join(rows))


def files(folder):
    """Relative path -> content of every file below folder."""
    found = {}
    for root, _, names in os.walk(folder):
        for name in names:
            full = os.path.join(root, name)
            with open(full, "rb") as source:
                found[os.path.relpath(full, folder)] = source.read()
    return found


class ModelFixture:
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-tracking-model-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        self.clock = [CLOCK_START]
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      support.patch_module_global("tracking", "log"),
                      mock.patch.object(tracking.time, "time", lambda: self.clock[0]),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)

    def tracker(self, name, **options):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, name), **options)
        self.addCleanup(self.close, tracker)
        return tracker

    @staticmethod
    def close(tracker):
        try: tracker._sync_journal(close=True); tracker.point_store.close()
        except Exception: pass

    def reload(self, tracker):
        tracker._sync_journal(close=True); tracker.point_store.close()
        reloaded = tracking.Tracker(tracker.path)
        self.addCleanup(self.close, reloaded)
        return reloaded


class HeldGenerators:
    """Holds every generator of a chain so CPython cannot close it by reference counting.

    MicroPython has no reference counting: a generator dropped without close()
    keeps its file handles and finally blocks pending.
    """
    def setUp(self):
        super().setUp()
        self.held = []

    def hold(self, owner, names):
        for name in names:
            patch = mock.patch.object(owner, name, self._holding(name, getattr(owner, name)))
            patch.start(); self.addCleanup(patch.stop)

    def _holding(self, name, function):
        def wrapper(*args, **kwargs):
            generator = function(*args, **kwargs)
            self.held.append((name, generator))
            return generator
        return wrapper

    def open_generators(self):
        return [name for name, generator in self.held if generator.gi_frame is not None]


__all__ = [
    'CLOCK_START',
    'HeldGenerators',
    'ModelFixture',
    '_without_volatile',
    'damage_checkpoint',
    'files',
    'persistent',
    'record_every_kind',
]
