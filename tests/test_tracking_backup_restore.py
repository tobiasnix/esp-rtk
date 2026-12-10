# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking backup restore contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX
import asyncio
import json
import os
from unittest import mock
from support import state
import tracking
import tracking_reference
import cfg

class TestTrackingBackupRestore(TrackingFixture):
    def test_cached_first_summary_of_a_restored_line_never_seeds_the_tally(self):
        # A backup carries the line's cached summary into line_started; its counts
        # never leak into the tally of the restored or newly recorded vertices.
        self.tracker.create_project("Seeded")
        self.tracker.start_line("L", 1)
        line = self.tracker.projects[0]["lines"][0]
        line["_summary"] = {"vertex_count": 0, "length_m": 0.0, "quality_accepted_count": 0,
                            "large_gap_count": 0, "max_gap_m": 0.0, "large_vertical_step_count": 0,
                            "max_vertical_step_m": 0.0, "overlapping": False,
                            "legacy_vertex_count": 0, "frames": {"Invented": 5}}
        self.tracker._project_frames.clear()
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {})
        self.tracker.add_vertex(FIX)
        self.assertEqual(line["_summary"]["frames"], {"unknown": 1})

    def test_project_delete_restore_and_reactivation_keep_the_tally(self):
        first = self._frame_project("First")
        self.tracker.set_line_state("finish")
        second = self.tracker.create_project("Second")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        expected = {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1, "unknown": 1}
        frames = lambda tracker: dict((item["id"], item["frames"])
                                      for item in tracker.status()["projects"])
        self.assertEqual(frames(self.tracker), {first["id"]: expected, second["id"]: {"unknown": 1}})
        backup = list(self.tracker.iter_backup_ndjson())
        archived = self.tracker.archive_project(first["id"])
        self.assertNotIn(first["id"], self.tracker._project_frames)
        self.assertEqual(frames(self.tracker), {second["id"]: {"unknown": 1}})
        self.tracker.reactivate_archive(archived["id"])
        self.assertEqual(frames(self.tracker), {first["id"]: expected, second["id"]: {"unknown": 1}})
        self.tracker.select_project(second["id"])
        self.tracker.delete_project(second["id"])
        self.assertNotIn(second["id"], self.tracker._project_frames)
        self.assertEqual(frames(self.tracker), {first["id"]: expected})
        # A restore replaces every tally, including ones for projects it does not contain.
        self.tracker.restore_ndjson(iter(backup))
        self.assertEqual(frames(self.tracker), {first["id"]: expected, second["id"]: {"unknown": 1}})
        other = tracking.Tracker(os.path.join(self.tmp.name, "other.jsonl"))
        other.restore_ndjson(iter(backup))
        self.assertEqual(frames(other), {first["id"]: expected, second["id"]: {"unknown": 1}})
        reloaded = tracking.Tracker(self.path)
        self.assertEqual(reloaded._project_frames, {first["id"]: expected, second["id"]: {"unknown": 1}})

    def test_schema_constants_and_config_keys_for_schema5(self):
        self.assertEqual(tracking.SCHEMA_VERSION, 5)
        self.assertEqual(tracking.LEGACY_SCHEMA_VERSIONS, (4,))
        for key, value in (("reference_frame", ""), ("reference_frame_epoch", ""), ("antenna_height_m", 0.0)):
            self.assertEqual(cfg.DEFAULT_CONFIG[key], value, key)
            self.assertEqual(cfg.CONFIG[key], value, key)

    def test_measurement_carries_schema5_fields(self):
        cfg.CONFIG["reference_frame"] = "ETRS89 (synthetic)"
        cfg.CONFIG["antenna_height_m"] = 1.8
        try:
            with mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "fallback"}), \
                    mock.patch.dict(cfg.CONFIG, {"ntrip_mount": "PRIMARY1", "ntrip_fallback_mount": "FALLBACK1"}):
                measurement = self.tracker._measurement(FIX)
        finally:
            cfg.CONFIG["reference_frame"] = ""
            cfg.CONFIG["antenna_height_m"] = 0.0
        self.assertEqual(measurement["precision"], "e8")
        self.assertEqual(measurement["geoid_sep_mm"], 45600)
        self.assertEqual(measurement["alt_ellipsoid_mm"], 169000)
        self.assertEqual(measurement["reference_frame"], "ETRS89 (synthetic)")
        self.assertEqual(measurement["ntrip_mount"], "FALLBACK1")
        self.assertEqual(measurement["antenna_height_mm"], 1800)
        self.assertEqual(list(measurement)[-7:], ["precision", "geoid_sep_mm", "alt_ellipsoid_mm",
                                                   "reference_frame", "reference_frame_epoch", "ntrip_mount",
                                                   "antenna_height_mm"])
        self.assertEqual(list(measurement)[-8], "quality")
        self.assertIsNone(measurement["reference_frame_epoch"])        # not configured in this test
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": "2010.0"}):
            self.assertEqual(self.tracker._measurement(FIX)["reference_frame_epoch"], "2010.0")
            # A plain GPS fix is rejected by the default RTK gate, so a route-style call keeps it.
            self.assertIsNone(self.tracker._measurement(dict(FIX, qual=2), allow_rejected=True)
                              ["reference_frame_epoch"])
        self.assertIsNone(self.tracker._measurement(dict(FIX, geoid_sep_mm=None))["alt_ellipsoid_mm"])
        self.assertIsNone(self.tracker._measurement(dict(FIX, geoid_sep_mm=None))["geoid_sep_mm"])
        # Defaults: nothing configured, no caster streaming.
        with mock.patch.dict(state.app.stats, {"ntrip_state": "disabled"}):
            plain = self.tracker._measurement(FIX)
        self.assertEqual((plain["reference_frame"], plain["ntrip_mount"], plain["antenna_height_mm"]),
                         (None, None, 0))
        for key, item in plain.items():
            if key in ("geoid_sep_mm", "alt_ellipsoid_mm", "antenna_height_mm"):
                self.assertTrue(item is None or type(item) is int, key)
        tracking._validate_measurement(plain)

    def test_device_backup_keeps_its_utc_text_on_the_host(self):
        self.tracker.create_project("Time")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        payload = self.tracker.backup()
        payload["projects"][0]["points"][0]["measurement"]["recorded_at"] = 841057764
        other = tracking.Tracker(os.path.join(self.tmp.name, "device.jsonl"))
        other.restore(payload)
        exported = json.loads("".join(other.iter_geojson()))["features"][0]["properties"]["measurement"]
        self.assertEqual(exported["recorded_at_utc"], "2026-08-26T11:09:24Z")
        self.assertFalse(exported["clock_unsynced"])

    def test_restore_strips_the_derived_time_fields_on_every_path(self):
        self.tracker.create_project("Time")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        text = "".join(self.tracker.iter_backup_ndjson())
        other = tracking.Tracker(os.path.join(self.tmp.name, "other.jsonl"))
        other.restore_ndjson(text.splitlines(keepends=True))
        stored = other.projects[0]["points"][0]["measurement"]
        self.assertNotIn("recorded_at_utc", stored); self.assertNotIn("clock_unsynced", stored)
        self.assertEqual("".join(other.iter_backup_ndjson()), text)
        payload = self.tracker.backup()
        payload["projects"][0]["points"][0]["measurement"]["recorded_at_utc"] = "1999-01-01T00:00:00Z"
        payload["projects"][0]["points"][0]["measurement"]["custom_key"] = "kept"
        third = tracking.Tracker(os.path.join(self.tmp.name, "third.jsonl"))
        third.restore(payload)
        stored = third.projects[0]["points"][0]["measurement"]
        self.assertNotIn("recorded_at_utc", stored); self.assertEqual(stored["custom_key"], "kept")

    def test_restore_strips_derived_fields_from_vertices_async_and_archives(self):
        self.tracker.create_project("Time")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.tracker.set_line_state("finish")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        def clean(tracker):
            project = tracker.projects[0]
            measurements = list(project["lines"][0]["measurements"]) + [
                point["measurement"] for point in project["points"]]
            for measurement in measurements:
                self.assertNotIn("recorded_at_utc", measurement)
                self.assertNotIn("clock_unsynced", measurement)
            return len(measurements)
        text = "".join(self.tracker.iter_backup_ndjson())
        ndjson = tracking.Tracker(os.path.join(self.tmp.name, "ndjson.jsonl"))
        ndjson.restore_ndjson(text.splitlines(keepends=True))
        self.assertEqual(clean(ndjson), 3)
        self.assertEqual("".join(ndjson.iter_backup_ndjson()), text)
        payload = self.tracker.backup()
        payload["projects"][0]["lines"][0]["measurements"][0]["clock_unsynced"] = True
        async_target = tracking.Tracker(os.path.join(self.tmp.name, "async.jsonl"))
        asyncio.run(async_target.restore_async(payload))
        self.assertEqual(clean(async_target), 3)
        # A JSON restore renumbers record_order, so it is no byte round trip; the
        # derived fields are regenerated on the next backup.
        regenerated = async_target.backup()["projects"][0]["lines"][0]["measurements"][0]
        self.assertEqual(regenerated["recorded_at_utc"], self.tracker.backup()["projects"][0]
                         ["lines"][0]["measurements"][0]["recorded_at_utc"])
        self.assertFalse(regenerated["clock_unsynced"])
        # Archive files never store the derived fields; reactivation restores clean rows.
        project_id = self.tracker.projects[0]["id"]
        archive = self.tracker.archive_project(project_id)
        with open(self.tracker.archive_dir + "/" + archive["id"] + ".ndjson") as source:
            self.assertNotIn("recorded_at_utc", source.read())
        self.tracker.reactivate_archive(archive["id"])
        self.assertEqual(clean(self.tracker), 3)
        def semantic_rows(stream):
            rows = [json.loads(row) for row in stream]
            for row in rows:
                if row.get("record") == "vertex": row["measurement"].pop("record_order", None)
                if row.get("record") == "asset": row["point"]["measurement"].pop("record_order", None)
            return [row for row in rows if row.get("record") != "integrity"]
        self.assertEqual(semantic_rows(self.tracker.iter_backup_ndjson()),
                         semantic_rows(text.splitlines()))

    def test_backup_with_a_line_linked_asset_validates(self):
        self.tracker.create_project("Linked")
        self.tracker.start_line("L", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800010000, alt_mm=123500))
        point = self.tracker.add_asset("tap", "T-01", "", dict(FIX, lon_e8=800005000, lat_e8=5000000100))
        self.assertIsNotNone(point["line_id"])
        projected = point["projected_coordinate"]
        self.assertEqual(len(projected), 3)
        for value in projected:
            self.assertIs(type(value), int)
        tracking.validate_backup(self.tracker.backup())

    def test_reference_frame_text_is_clamped_to_what_a_backup_accepts(self):
        fix = dict(FIX, qual=4)
        with mock.patch.dict(tracking.CONFIG, {"reference_frame": "F" * 120,
                                               "reference_frame_epoch": "E" * 120}):
            self.assertEqual(tracking._reference_frame(fix), "F" * 80)
            self.assertEqual(tracking._reference_frame_epoch(fix), "E" * 80)
            self.tracker.create_project("Frame")
            self.tracker.start_line("L", 0, fix=fix)
            tracking.validate_backup(self.tracker.backup())
        stored = self.tracker.projects[0]["lines"][0]["measurements"][0]
        self.assertEqual((stored["reference_frame"], stored["reference_frame_epoch"]),
                         ("F" * 80, "E" * 80))

    def test_backup_restore_rename_delete_and_compact(self):
        project = self.tracker.create_project("Original")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.set_line_state("finish")
        self.tracker.rename_project(project["id"], "Renamed")
        backup = self.tracker.backup()
        restored_path = os.path.join(self.tmp.name, "restored.jsonl")
        restored = tracking.Tracker(restored_path)
        restored.restore(backup)
        self.assertEqual(restored.status()["projects"][0]["name"], "Renamed")
        restored.compact()
        again = tracking.Tracker(restored_path)
        self.assertEqual(again.status()["projects"][0]["line_count"], 1)
        again.delete_project(project["id"])
        self.assertEqual(again.status()["projects"], [])

    def test_ndjson_backup_round_trip(self):
        self.tracker.create_project("Original")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_asset("valve", "V", "note", FIX)
        records = list(self.tracker.iter_backup_ndjson())
        self.assertGreater(len(records), 4)
        restored_payload = tracking_reference.parse_backup_ndjson(records)
        restored = tracking.Tracker(os.path.join(self.tmp.name, "ndjson"))
        restored.restore(restored_payload)
        self.assertEqual(restored.feature_count(), 2)
        self.assertEqual(restored.backup()["schema_version"], 5)

    def test_ndjson_restore_stages_records_without_full_payload(self):
        self.tracker.create_project("Streaming")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        records = list(self.tracker.iter_backup_ndjson())
        restored = tracking.Tracker(os.path.join(self.tmp.name, "streamed"))
        result = restored.restore_ndjson(iter(records))
        self.assertEqual(result["features"], 2)
        self.assertEqual(restored.feature_count(), 2)
        self.assertEqual(restored.backup()["projects"][0]["lines"][0][
            "measurements"][1]["station_id"], FIX["station_id"])

    def test_failed_streaming_restore_keeps_existing_store(self):
        self.tracker.create_project("Existing")
        self.tracker.start_line("Line", 0, fix=FIX)
        before = self.tracker.backup()
        broken = list(self.tracker.iter_backup_ndjson())[:-1]
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.tracker.restore_ndjson(iter(broken))
        self.assertEqual(self.tracker.backup(), before)

    def test_schema5_ndjson_round_trip_is_bit_exact(self):
        self.tracker.create_project("Exact")
        self.tracker.start_line("L", 1, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000, alt_mm=-2500))
        self.tracker.add_asset("tap", "T", "", dict(FIX, lat_e8=5000000001))
        first = "".join(self.tracker.iter_backup_ndjson())
        other = tracking.Tracker(os.path.join(self.tmp.name, "other.jsonl"))
        result = other.restore_ndjson(first.splitlines(keepends=True))
        self.assertEqual(result["schema_version"], 5)
        self.assertEqual(result["legacy_values_skipped"], 0)
        self.assertEqual("".join(other.iter_backup_ndjson()), first)
        self.assertIn('"precision": "e8"', first)
        self.assertIn('"coordinate": [800002000, 5000000000, -2500]', first)

    def test_archive_verify_applies_the_rule_of_the_archive_schema(self):
        path = self._write_schema4_archive()
        with open(path, encoding="utf-8") as source:
            rows = [json.loads(raw) for raw in source][:-1]
        # A schema-5 header over float rows is not a valid archive.
        rows[0]["schema_version"] = 5
        with open(path, "w", encoding="utf-8") as target:
            target.write(self._with_integrity(rows))
        self.assertFalse(self.tracker.verify_archive_path(path)["valid"])
        # A legacy vertex outside the V15.8.1 range fails as it did then.
        rows[0]["schema_version"] = 4
        rows[3][3] = [8.0, 95.0, 123.4]
        with open(path, "w", encoding="utf-8") as target:
            target.write(self._with_integrity(rows))
        self.assertFalse(self.tracker.verify_archive_path(path)["valid"])
        rows[3][3] = [8.0, 50.0, 123.4]
        rows[0]["schema_version"] = 1
        with open(path, "w", encoding="utf-8") as target:
            target.write(self._with_integrity(rows))
        self.assertFalse(self.tracker.verify_archive_path(path)["valid"])

    def test_async_restore_yields_and_completes(self):
        self.tracker.create_project("Async")
        self.tracker.start_line("Line", 0, fix=FIX)
        for offset in range(20):
            self.tracker.add_vertex(dict(FIX, lon=8 + offset / 100000.0,
                                         lon_e8=800000000 + offset * 1000))
        backup = self.tracker.backup()
        restored = tracking.Tracker(os.path.join(self.tmp.name, "async-restore"))

        asyncio.run(restored.restore_async(backup))

        self.assertEqual(restored.feature_count(), 21)
        self.assertEqual(restored.operation_progress["state"], "complete")
        self.assertEqual(restored.operation_progress["processed"], 21)

    def test_async_restore_defers_staging_index_updates(self):
        self.tracker.create_project("Async")
        self.tracker.start_line("Line", 0, fix=FIX)
        for offset in range(20):
            self.tracker.add_vertex(dict(FIX, lon=8 + offset / 100000.0,
                                         lon_e8=800000000 + offset * 1000))
        restored = tracking.Tracker(os.path.join(self.tmp.name, "deferred"))
        writes = []
        original = tracking.Tracker._write_index

        def counted(instance):
            if instance.path.endswith(".restore"):
                writes.append(instance.path)
            return original(instance)

        with mock.patch.object(tracking.Tracker, "_write_index", counted):
            import asyncio
            asyncio.run(restored.restore_async(self.tracker.backup()))
        self.assertEqual(len(writes), 1)

    def test_restore_replaces_stale_checkpoint_with_restored_state(self):
        self.tracker.create_project("Old")
        self.tracker._write_checkpoint()
        source = tracking.Tracker(os.path.join(self.tmp.name, "source"))
        source.create_project("New")
        source.start_line("Line", 0, fix=FIX)

        self.tracker.restore(source.backup())
        reloaded = tracking.Tracker(self.path)

        self.assertEqual(reloaded.feature_count(), 1)
        self.assertEqual(reloaded.status()["projects"][0]["name"], "New")
        self.assertFalse(os.path.exists(self.tracker.checkpoint_path + ".previous"))

    def test_line_recorded_after_an_asset_only_restore_survives_reload(self):
        # Codex P1: the activated empty store had generation != 0 and no
        # segment, so the first append went to an unregistered segment 0000.
        for path in ("ndjson", "json_async", "json", "reactivation"):
            with self.subTest(path=path):
                os.makedirs(os.path.join(self.tmp.name, path))
                self.tracker = tracking.Tracker(os.path.join(self.tmp.name, path, "t.jsonl"))
                self.path = self.tracker.path
                self._restore_asset_only(path)
                expected, stored, reloaded = self._record_and_reload()
                self.assertEqual(len(expected), 4)
                self.assertEqual(expected[-1][0], 800003000)
                self.assertEqual(stored, expected)
                self.assertEqual(reloaded.feature_count(), 5)
                self.assertEqual(len(reloaded.projects[0]["points"]), 1)

    def test_compact_and_archive_right_after_an_asset_only_restore(self):
        # Codex P2: the activated empty manifest {G, []} was rejected by the
        # checkpoint probe, so compaction and archiving failed after a restore.
        for path in ("ndjson", "json_async", "json", "reactivation"):
            for action in ("compact_async", "compact", "archive_async"):
                with self.subTest(path=path, action=action):
                    folder = os.path.join(self.tmp.name, "p2-%s-%s" % (path, action))
                    os.makedirs(folder)
                    self.tracker = tracking.Tracker(os.path.join(folder, "t.jsonl"))
                    self.path = self.tracker.path
                    self._restore_asset_only(path)
                    project_id = self.tracker.projects[0]["id"]
                    if action == "compact_async":
                        asyncio.run(self.tracker.compact_async())
                    elif action == "compact":
                        self.tracker.compact()
                    else:
                        archive = asyncio.run(self.tracker.archive_project_async(project_id))
                        self.assertEqual(self.tracker.projects, [])
                        archives = [a["id"] for a in self.tracker.archives]
                        self.assertIn(archive["id"], archives)
                        self.tracker._sync_journal(close=True); self.tracker.point_store.close()
                        reloaded = tracking.Tracker(self.path)
                        self.assertEqual(reloaded.projects, [])
                        self.assertEqual([a["id"] for a in reloaded.archives], archives)
                        reloaded.reactivate_archive(archive["id"])
                        self.assertEqual(len(reloaded.projects[0]["points"]), 1)
                        continue
                    self.tracker.select_project(project_id)
                    expected, stored, reloaded = self._record_and_reload()
                    self.assertEqual(stored, expected)
                    self.assertEqual(reloaded.feature_count(), 5)
