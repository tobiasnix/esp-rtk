# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for tracking; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from fakes import FIX
from host_fakes import temporary_directory
import hashlib
import json
import os
import tempfile
import unittest
from unittest import mock
from support import state
import tracking
import cfg
from pointstore import _compact

class TrackingFixture(unittest.TestCase):
    def setUp(self):
        # A CI host may legitimately have less than 20% disk free. Unit tests
        # model device flash explicitly so their result never depends on the
        # shared runner's current disk occupancy.
        self.storage_patch = mock.patch.object(
            tracking.Tracker, "storage_capacity", return_value={
                "free_flash_bytes": 8_000_000,
                "required_flash_reserve_bytes": 3_000_000,
                "estimated_temporary_bytes": 16_384,
                "writable": True})
        self.storage_patch.start()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-tracking-")
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        self.tracker = tracking.Tracker(self.path)
    def tearDown(self):
        self.tmp.cleanup()
        self.storage_patch.stop()
    def _frame_project(self, name="Frames"):
        """Two RTK vertices under a configured frame, one DGPS vertex, one unknown asset."""
        project = self.tracker.create_project(name)
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.start_line("L", 1, fix=FIX)
            self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            self.tracker.add_vertex(dict(FIX, lon_e8=800004000, qual=2, fix_status_text="DGPS"))
        self.tracker.add_asset("tap", "U", "", FIX, link_to_active_line=False)
        return project
    LEGACY_MEASUREMENT = {"recorded_at": 3, "fix_quality": 4, "fix_status": "RTK_FIXED",
                          "satellites": 24, "hdop": 0.6, "correction_age_sec": 0.5,
                          "station_id": "0054", "source": "start",
                          "quality": {"accepted": True, "reasons": []}}
    @staticmethod
    def _with_integrity(rows):
        """NDJSON text plus the integrity record, computed like iter_backup_ndjson does."""
        raws = [row if isinstance(row, str) else json.dumps(row) + "\n" for row in rows]
        digest = hashlib.sha256()
        for raw in raws:
            digest.update(raw.encode("utf-8"))
        return "".join(raws) + json.dumps({"record": "integrity", "algorithm": "sha256",
                                           "content_sha256": digest.hexdigest(),
                                           "records": len(raws)}) + "\n"
    def _legacy_asset(self, projected_altitude=100.0):
        return {"id": "point-1", "object_type": "valve", "name": "V-1", "note": "",
                "line_id": "l1", "chainage_m": 0.7, "lateral_offset_m": 0.25,
                "side": "left", "coordinate": [8.00001, 50.0, 100.0],
                "projected_coordinate": [8.00001, 50.0, projected_altitude],
                "measurement": dict(self.LEGACY_MEASUREMENT, recorded_at=5, source="asset")}
    def _schema4_backup_rows(self, projected_altitude=100.0):
        return [
            {"kind": "survey_backup", "schema_version": 4, "record": "header", "profiles": []},
            {"record": "project", "project": {"id": "p1", "name": "Old", "description": "",
                                              "created_at": 1}},
            {"record": "line", "project_id": "p1", "line": {
                "id": "l1", "name": "L", "state": "finished", "created_at": 2,
                "finished_at": 6, "properties": {},
                "_summary": {"vertex_count": 2, "length_m": 999.0}}},
            {"record": "vertex", "project_id": "p1", "line_id": "l1",
             "coordinate": [8.0, 50.0, 123.4], "measurement": dict(self.LEGACY_MEASUREMENT)},
            {"record": "vertex", "project_id": "p1", "line_id": "l1",
             "coordinate": [8.00002, 50.0, -2.5],
             "measurement": dict(self.LEGACY_MEASUREMENT, recorded_at=4, source="automatic")},
            {"record": "asset", "project_id": "p1", "point": self._legacy_asset(projected_altitude)},
            {"record": "footer", "active_project_id": "p1", "active_line_id": None,
             "auto_distance_m": 1.0}]
    def _write_schema4_archive(self, projected_altitude=100.0):
        """Write and register a compact project archive as V15.8.1 wrote it."""
        rows = self._schema4_backup_rows(projected_altitude)
        rows[0]["encoding"] = "compact-measurements-v1"
        compact = []
        for row in rows:
            if row.get("record") == "vertex":
                row = ["v", row["project_id"], row["line_id"], row["coordinate"],
                       _compact(row["measurement"])]
            elif row.get("record") == "asset":
                point = dict(row["point"], measurement=_compact(row["point"]["measurement"]))
                row = ["a", row["project_id"], point]
            compact.append(row)
        text = self._with_integrity(compact)
        os.makedirs(self.tracker.archive_dir, exist_ok=True)
        path = self.tracker.archive_dir + "/archive-legacy.ndjson"
        with open(path, "w", encoding="utf-8") as target:
            target.write(text)
        digest = hashlib.sha256("".join(text.splitlines(keepends=True)[:-1]).encode()).hexdigest()
        self.tracker.archives.append({
            "id": "archive-legacy", "project_id": "p1", "name": "Old", "created_at": 1,
            "archived_at": 7, "point_count": 3, "line_count": 1,
            "size_bytes": os.stat(path).st_size, "schema_version": 4, "sha256": digest})
        return path
    def _route_fix(self, **extra):
        return dict(FIX, utc="1", **extra)
    LIMITS = {"max_hdop": 2.0, "min_satellites": 6}
    def _schema5_survey_rows(self):
        """A small schema-5 survey from another store as NDJSON rows (no integrity)."""
        source = tracking.Tracker(temporary_directory(self, dir=self.tmp.name) + "/source.jsonl")
        source.create_project("Exact")
        source.start_line("L", 1, fix=FIX)
        source.add_vertex(dict(FIX, lon_e8=800002000))
        source.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        return list(source.iter_backup_ndjson())
    def _asset_only_source(self):
        source = tracking.Tracker(os.path.join(os.path.dirname(self.path), "assets-only"))
        source.create_project("Assets")
        source.add_asset("tap", "A", "", FIX, link_to_active_line=False)
        return source
    def _restore_asset_only(self, path):
        """Restore an asset-only backup into self.tracker by one restore path."""
        source = self._asset_only_source()
        if path == "ndjson":
            self.tracker.restore_ndjson(list(source.iter_backup_ndjson()))
        elif path == "json_async":
            import asyncio
            asyncio.run(self.tracker.restore_async(source.backup()))
        elif path == "json":
            self.tracker.restore(source.backup())
        elif path == "reactivation":
            self.tracker.restore_ndjson(list(source.iter_backup_ndjson()))
            archive = self.tracker.archive_project(self.tracker.projects[0]["id"])
            self.tracker.reactivate_archive(archive["id"])
        else:
            raise AssertionError(path)
        self.tracker.select_project(self.tracker.projects[0]["id"])
    def _record_and_reload(self):
        self.tracker.start_line("After restore", 0, fix=FIX)
        for step in (1, 2, 3):
            self.tracker.add_vertex(dict(FIX, lon_e8=800000000 + step * 1000))
        expected = [list(c) for c in self.tracker.projects[0]["lines"][0]["coordinates"]]
        self.tracker._sync_journal(close=True); self.tracker.point_store.close()
        reloaded = tracking.Tracker(self.path)
        line = reloaded.projects[0]["lines"][0]
        return expected, [list(c) for c in line["coordinates"]], reloaded
    def _legacy_journal(self, events):
        """Replace the store with a journal written by schema <= 4 firmware."""
        self.tracker._sync_journal(close=True); self.tracker.point_store.close()
        self.tmp.cleanup(); os.makedirs(self.tmp.name)
        with open(self.path + ".segment-000001.jsonl", "w", encoding="utf-8") as target:
            for event in events:
                target.write(json.dumps(event) + "\n")
    @staticmethod
    def _legacy_events(schema):
        measurement = {"recorded_at": 3, "fix_quality": 4, "fix_status": "RTK_FIXED",
                       "satellites": 24, "hdop": 0.6, "station_id": "0054",
                       "source": "start", "quality": {"accepted": True, "reasons": []}}
        return [
            {"event": "project_created", "order": 1, "schema_version": schema,
             "project": {"id": "p", "name": "Legacy", "description": "",
                         "created_at": 1, "lines": [], "points": []}},
            {"event": "line_started", "order": 2, "schema_version": schema,
             "project_id": "p", "auto_distance_m": 1.0,
             "line": {"id": "l", "name": "L", "state": "recording", "created_at": 2,
                      "finished_at": None, "properties": {},
                      "coordinates": [], "measurements": []}},
            {"event": "vertex_added", "order": 3, "schema_version": schema,
             "project_id": "p", "line_id": "l", "coordinate": [8.0, 50.0, 123.4],
             "measurement": measurement}]
    AVERAGED_FIX = dict(FIX, accuracy_observation={
        "samples": 5, "rtk_fixed_samples": 5, "accepted_fix_samples": 5,
        "horizontal_mean_deviation_m": 0.0012, "horizontal_max_deviation_m": 0.0031,
        "vertical_mean_deviation_m": 0.002, "vertical_max_deviation_m": 0.004,
        "duration_sec": 6.5}, receiver_accuracy={
        "source": "NMEA_GST", "samples": 5, "expected_samples": 5,
        "horizontal_sigma_mean_m": 0.0081, "horizontal_sigma_max_m": 0.0093,
        "vertical_sigma_mean_m": 0.0142, "vertical_sigma_max_m": 0.0161})
    def _archive_vertex_row(self, frame, epoch, mount):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, "budget-%d" % len(frame)))
        tracker.create_project("Budget")
        with mock.patch.dict(state.app.stats, {"ntrip_state": "streaming",
                                               "ntrip_endpoint": "primary"}), \
                mock.patch.dict(cfg.CONFIG, {"reference_frame": frame,
                                             "reference_frame_epoch": epoch,
                                             "ntrip_mount": mount}):
            tracker.start_line("L", 1, fix=self.AVERAGED_FIX)
        rows = [row for row in tracker.iter_compact_archive(tracker.active_project_id)
                if row.startswith('["v"')]
        tracker.point_store.close()
        self.assertEqual(len(rows), 1)
        return rows[0]


STAKEOUT_TID = "so-3a4739b9/1/1"


STAKEOUT_CMD = "0123456789abcdef"


STAKEOUT_ONLY = "^Stakeout points come only from a stakeout confirmation\\.$"


STAKEOUT_KEYS = ("object_type", "name", "line_id", "coordinate", "stakeout_tid", "stakeout_gen",
                 "stakeout_cmd", "stakeout_tolerance_m", "stakeout_dn_m", "stakeout_de_m",
                 "stakeout_dist_m")


def stakeout_confirmation(**fields):
    """The stakeout argument of add_asset for a valid confirmation."""
    value = {"tid": STAKEOUT_TID, "gen": 2, "cmd": STAKEOUT_CMD, "mode": "verified",
             "tolerance_m": 0.1, "dn_m": 0.012, "de_m": -0.004, "dist_m": 0.013}
    value.update(fields)
    return value


class _Sink:
    """Collects what an HTTP answer writes."""

    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf.extend(data)

    def get_extra_info(self, key):
        return ("192.168.4.2", 12345)

    async def drain(self):
        pass


class StakeoutTrackerCase(unittest.TestCase):
    """A real tracker in a temporary folder with modelled free flash (WP4 A1)."""

    def setUp(self):
        self.storage_patch = mock.patch.object(
            tracking.Tracker, "storage_capacity", return_value={
                "free_flash_bytes": 8_000_000,
                "required_flash_reserve_bytes": 3_000_000,
                "estimated_temporary_bytes": 16_384,
                "writable": True})
        self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-stakeout-point-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        self.tracker = self.open_tracker(self.path)

    def open_tracker(self, path):
        tracker = tracking.Tracker(path)
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        return tracker

    def reopen(self, tracker):
        tracker.point_store.close()
        tracker._sync_journal(close=True)
        return self.open_tracker(tracker.path)

    def add_stakeout(self, fix=FIX, **fields):
        return self.tracker.add_asset("stakeout", "Line A / P001", "", fix, False,
                                      stakeout_confirmation(**fields))

    @staticmethod
    def stakeout_fields(point):
        fields = dict((key, point.get(key)) for key in STAKEOUT_KEYS)
        fields["source"] = point["measurement"].get("source")
        fields["accepted"] = point["measurement"]["quality"]["accepted"]
        return fields

    @staticmethod
    def find_point(tracker, point_id):
        return next(point for project in tracker.projects for point in project["points"]
                    if point["id"] == point_id)


def tracking_progress_limit():
    import stakeout_progress
    return stakeout_progress.GEN_LIMIT


__all__ = [
    'STAKEOUT_CMD',
    'STAKEOUT_KEYS',
    'STAKEOUT_ONLY',
    'STAKEOUT_TID',
    'StakeoutTrackerCase',
    'TrackingFixture',
    '_Sink',
    'stakeout_confirmation',
    'tracking_progress_limit',
]
