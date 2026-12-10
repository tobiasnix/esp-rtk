# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for frame assignment; no test discovery or device access."""

import support
from host_fakes import temporary_directory
import asyncio
import hashlib
import json
import os
import shutil
import unittest
import warnings
from unittest import mock
import cfg
import tracking
from restore_entry_fixtures import fix
from fakes import FIX

EXAMPLE = "ETRS89 (example)"


SYNTHETIC = "ETRS89 (synthetic)"


RESERVED = 'The frame names "unknown" and "mixed" are reserved.'


STORAGE = {"free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
           "estimated_temporary_bytes": 16_384, "writable": True}


LEGACY_MEASUREMENT = {"recorded_at": 3, "fix_quality": 4, "fix_status": "RTK_FIXED",
                      "satellites": 24, "hdop": 0.6, "correction_age_sec": 0.5,
                      "station_id": "0054", "source": "start",
                      "quality": {"accepted": True, "reasons": []}}


DGPS_FIX = dict(FIX, qual=2, fix_status_text="DGPS")


READ_PATHS = ("read", "iter_line", "_iter_line_locators", "_decode")


def legacy_backup(lines, points=(), line_state="finished", active_line=None):
    """The NDJSON lines of a schema-4 backup of project p1, integrity record included.

    lines holds (line_id, name, [measurement fields per vertex]); points holds
    the measurement fields per object point. Every vertex and point gets its
    own float position; all lines are in line_state (finished by default) and
    active_line names the active line (none by default).
    """
    rows = [{"kind": "survey_backup", "schema_version": 4, "record": "header", "profiles": []},
            {"record": "project", "project": {"id": "p1", "name": "Old", "description": "",
                                              "created_at": 1}}]
    positions = iter(range(len(points) + sum(len(vertices) for _id, _name, vertices in lines)))

    def measured(fields):
        index = next(positions)
        return ([8.0 + index * 0.00002, 50.0, 100.0],
                dict(LEGACY_MEASUREMENT, recorded_at=3 + index, **fields))
    for line_id, name, vertices in lines:
        rows.append({"record": "line", "project_id": "p1", "line": {
            "id": line_id, "name": name, "state": line_state, "created_at": 2,
            "finished_at": 6 if line_state == "finished" else None, "properties": {}}})
        for fields in vertices:
            coordinate, measurement = measured(fields)
            rows.append({"record": "vertex", "project_id": "p1", "line_id": line_id,
                         "coordinate": coordinate, "measurement": measurement})
    for number, fields in enumerate(points, 1):
        coordinate, measurement = measured(fields)
        rows.append({"record": "asset", "project_id": "p1", "point": {
            "id": "point-%d" % number, "object_type": "valve", "name": "V-%d" % number,
            "note": "", "line_id": None, "chainage_m": None, "coordinate": coordinate,
            "measurement": dict(measurement, source="asset")}})
    rows.append({"record": "footer", "active_project_id": "p1", "active_line_id": active_line,
                 "auto_distance_m": 1.0})
    raws = [json.dumps(row) + "\n" for row in rows]
    digest = hashlib.sha256("".join(raws).encode("utf-8")).hexdigest()
    return raws + [json.dumps({"record": "integrity", "algorithm": "sha256",
                               "content_sha256": digest, "records": len(raws)}) + "\n"]


def digests(folder):
    """Relative path -> SHA-256 of every file below folder."""
    found = {}
    for root, _, names in os.walk(folder):
        for name in names:
            full = os.path.join(root, name)
            with open(full, "rb") as source:
                found[os.path.relpath(full, folder)] = hashlib.sha256(source.read()).hexdigest()
    return found


def journal_text(tracker):
    """The tracker's journal segments as one text."""
    tracker._sync_journal(close=False)
    text = ""
    for _number, path in tracker._segment_files():
        with open(path, encoding="utf-8") as source:
            text += source.read()
    return text


def journal_events(tracker):
    return [json.loads(raw) for raw in journal_text(tracker).splitlines() if raw.strip()]


class FrameFixture:
    """A tracker in a temporary folder with an empty field setup (no frame configured)."""

    def setUp(self):
        super().setUp()
        self.tmp = temporary_directory(self, prefix="esp-rtk-frames-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value=dict(STORAGE)),
                      support.patch_module_global("tracking", "log"),
                      mock.patch.dict(cfg.CONFIG, {"reference_frame": "",
                                                   "reference_frame_epoch": ""}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)
        self.t = self.tracker("survey")

    def tracker(self, name):
        tracker = tracking.Tracker(os.path.join(self.tmp, name))
        self.addCleanup(self.close, tracker)
        return tracker

    @staticmethod
    def close(tracker):
        try: tracker._sync_journal(close=True); tracker.point_store.close()
        except Exception: pass

    def reload(self, tracker):
        self.close(tracker)
        reloaded = tracking.Tracker(tracker.path)
        self.addCleanup(self.close, reloaded)
        return reloaded

    @staticmethod
    def run_async(coro):
        return asyncio.run(coro)

    def legacy_project(self, tracker=None):
        """Project p1 as after an upgrade from V15.8.1, then measured on with an empty field setup.

        Line l0 "L" (restored, finished): 3 RTK vertices and 1 DGPS vertex, no
        frame. Object points: a restored RTK point without a frame, an RTK
        point recorded in "ETRS89 (synthetic)", a DGPS point (WGS84/ITRF).
        Line "L1" (paused, the active line): 2 RTK vertices without a frame,
        the latest records.
        """
        t = tracker or self.t
        t.restore_ndjson(legacy_backup(
            [("l0", "L", [{}, {}, {}, {"fix_quality": 2, "fix_status": "DGPS/SBAS"}])],
            [{"fix_quality": 5, "fix_status": "RTK_FLOAT"}]))
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": SYNTHETIC}):
            t.add_asset("tap", "R", "", fix(40), link_to_active_line=False)
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            t.add_asset("tap", "D", "", dict(DGPS_FIX, lon_e8=800082000), link_to_active_line=False)
        t.start_line("L1")
        t.add_vertex(fix(42)); t.add_vertex(fix(43))
        t.set_line_state("pause")
        return "p1"

    def preview(self, pid, tracker=None):
        return self.run_async((tracker or self.t).frame_assignment_preview_async(pid))

    def assign(self, pid, frame, epoch="", tracker=None):
        t = tracker or self.t
        shown = self.preview(pid, t)
        return self.run_async(t.assign_frame_async(pid, frame, epoch, shown["total"],
                                                   shown["scope_token"]))

    def frames(self, tracker=None):
        return (tracker or self.t).status()["projects"][0]["frames"]

    def add_rtk_vertex(self, index, tracker=None):
        """One more RTK vertex at the end of the paused active line, which stays paused."""
        t = tracker or self.t
        t.set_line_state("resume"); t.add_vertex(fix(index)); t.set_line_state("pause")

    def other_project_recording(self, tracker):
        """Finish L1 and start recording in a second project (the active one now)."""
        tracker.set_line_state("finish")
        tracker.create_project("Other")
        tracker.start_line("O1"); tracker.add_vertex(fix(70))

    def scan_with(self, action, windows=1):
        """Run action after the first batch of every frame scan, one window per batch."""
        original = tracking.Tracker._frame_scope_steps

        def steps(tracker, project):
            inner, done = original(tracker, project), False
            try:
                for item in inner:
                    yield item
                    if item is None and not done:
                        done = True; action()
            finally:
                inner.close()
        return [mock.patch.object(tracking.Tracker, "_frame_scope_steps", steps),
                support.patch_module_global("tracking", "FRAME_SCAN_WINDOWS", windows)]

    def assert_scope_refused(self, tracker, pid, shown, code="frame_scope_changed"):
        before = json.dumps(tracker._project(pid).get("frame_assignment"))
        with self.assertRaises(tracking.FrameAssignmentError) as caught:
            self.run_async(tracker.assign_frame_async(pid, "A", "", shown["total"],
                                                      shown["scope_token"]))
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(json.dumps(tracker._project(pid).get("frame_assignment")), before)


class FrameAssignmentExportTestsFixture(FrameFixture, unittest.TestCase):
    ASSIGNED = (EXAMPLE, "2010.0", "assigned")
    UNKNOWN = ("unknown", None, None)
    FRAME_KEYS = ("reference_frame", "reference_frame_epoch", "reference_frame_source",
                  "reference_frames", "frame_assignment")
    def collection(self, pid, tracker=None):
        return json.loads("".join((tracker or self.t).iter_geojson(pid)))
    @staticmethod
    def frame_of(values):
        """(frame, epoch, source) of exported values; the source key must be present."""
        return (values["reference_frame"], values.get("reference_frame_epoch"),
                values["reference_frame_source"])
    def without_frames(self, value):
        """A copy of an export without any frame field."""
        if isinstance(value, dict):
            return dict((key, self.without_frames(item)) for key, item in value.items()
                        if key not in self.FRAME_KEYS)
        if isinstance(value, list):
            return [self.without_frames(item) for item in value]
        return value
    def two_lines(self, name, points=0, active="lb"):
        """p1 from a schema-4 backup: paused lines A = [RTK, RTK] and B = [RTK, DGPS, RTK].

        points RTK object points are recorded afterwards with the empty field
        setup (the latest records); then everything is assigned EXAMPLE.
        """
        t = self.tracker(name)
        t.restore_ndjson(legacy_backup(
            [("la", "A", [{}, {}]),
             ("lb", "B", [{}, {"fix_quality": 2, "fix_status": "DGPS/SBAS"},
                          {"fix_quality": 5, "fix_status": "RTK_FLOAT"}])],
            line_state="paused", active_line=active))
        for index in range(points):
            t.add_asset("tap", "", "", fix(80 + index), link_to_active_line=False)
        self.assign("p1", EXAMPLE, tracker=t)
        assignment = t._project("p1")["frame_assignment"]
        self.assertEqual((assignment["lines"], assignment["points"]),
                         ({"la": [2, 2], "lb": [3, 2]}, [points, points]))
        return t
    @staticmethod
    def pull(chunks, feature_id, end=None):
        """Text up to the chunk end after feature_id's feature began (its first chunk without end)."""
        text, inside = "", False
        for chunk in chunks:
            text += chunk
            inside = inside or ('"id":' + json.dumps(feature_id)) in chunk
            if inside and (end is None or chunk == end):
                return text
        raise AssertionError("The export ended before " + feature_id)
    def assert_stopped(self, chunks, text, at_once=True):
        """The export stops with frame_export_changed (at_once: on the next chunk); returns its text."""
        with self.assertRaises(tracking.FrameAssignmentError) as caught:
            if at_once:
                text += next(chunks)
            else:
                for chunk in chunks:
                    text += chunk
        self.assertEqual(caught.exception.code, "frame_export_changed")
        self.assertEqual(str(caught.exception), tracking._FRAME_ASSIGNMENT_MESSAGES[
            "frame_export_changed"])
        with self.assertRaises(ValueError):
            json.loads(text)
        chunks.close()
        return text
    @staticmethod
    def replace_last_vertex(t):
        """Undo the last vertex of B and record an RTK vertex with the empty field setup."""
        t.undo_last()
        t.set_line_state("resume"); t.add_vertex(fix(90)); t.set_line_state("pause")


__all__ = [
    'DGPS_FIX',
    'EXAMPLE',
    'FrameAssignmentExportTestsFixture',
    'FrameFixture',
    'LEGACY_MEASUREMENT',
    'READ_PATHS',
    'RESERVED',
    'STORAGE',
    'SYNTHETIC',
    'digests',
    'journal_events',
    'journal_text',
    'legacy_backup',
]
