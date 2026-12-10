# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking journal contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX
import json
import os
from unittest import mock
import support
import tracking
import tracking_reference
import cfg

class TestTrackingJournal(TrackingFixture):
    def test_create_only_keeps_the_active_project_and_line_after_replay(self):
        current = self.tracker.create_project("Field route")
        line = self.tracker.start_line("Route", 1, fix=FIX)
        created = self.tracker.create_project("For later", activate=False)
        for tracker in (self.tracker, tracking.Tracker(self.path)):
            self.assertEqual(tracker.active_project_id, current["id"])
            self.assertEqual(tracker.active_line_id, line["id"])
            self.assertEqual([p["id"] for p in tracker.projects], [current["id"], created["id"]])

    def test_undo_and_reload_keep_the_tally_consistent(self):
        self.tracker.create_project("Undo")
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.start_line("L", 1, fix=FIX); self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            self.tracker.add_asset("tap", "S", "", dict(FIX, qual=2, fix_status_text="DGPS"), link_to_active_line=False)
        self.tracker.undo_last()                                     # removes the SBAS asset
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        self.tracker.compact()
        reloaded = tracking.Tracker(self.path)
        self.assertEqual(reloaded.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        # a checkpoint written before this change (summary without "frames") rebuilds lazily
        for line in reloaded.projects[0]["lines"]:
            line.get("_summary", {}).pop("frames", None)
        reloaded._project_frames.clear()
        self.assertEqual(reloaded.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        # The same without the status cache: the tally is rebuilt from the summaries.
        reloaded._status_cache = None
        for line in reloaded.projects[0]["lines"]:
            line.get("_summary", {}).pop("frames", None)
        reloaded._project_frames.clear()
        self.assertEqual(reloaded.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        self.assertEqual(reloaded.projects[0]["lines"][0]["_summary"]["frames"], {"ETRS89 (synthetic)": 2})

    def test_archive_reserve_refusal_is_a_storage_reserve_error(self):
        project = self.tracker.create_project("Reserve")
        self.tracker.start_line("L", 1, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.tracker.set_line_state("finish")
        before = ([(p["id"], p["name"]) for p in self.tracker.projects],
                  self.tracker.feature_count())
        low = {"free_flash_bytes": 100, "required_flash_reserve_bytes": 100,
               "estimated_temporary_bytes": 1, "writable": False}
        with mock.patch.object(self.tracker, "storage_capacity", return_value=low):
            with self.assertRaisesRegex(
                    tracking.StorageReserveError,
                    "Not enough flash to archive while preserving the reserve."):
                self.tracker.archive_project(project["id"])
        self.assertEqual(([(p["id"], p["name"]) for p in self.tracker.projects],
                          self.tracker.feature_count()), before)
        self.assertEqual(self.tracker.archives, [])
        left = os.listdir(self.tracker.archive_dir) if os.path.isdir(self.tracker.archive_dir) else []
        self.assertEqual([name for name in left if name.endswith((".ndjson", ".tmp"))], [])

    def test_flash_estimate_reserves_log_and_segment_overlap(self):
        self.storage_patch.stop()
        try:
            with mock.patch.object(tracking.os, "statvfs",
                    return_value=(4096, 4096, 1000, 800, 800, 0, 0, 0, 0, 255)):
                capacity = self.tracker.storage_capacity(1234)
            self.assertEqual(capacity["estimated_temporary_bytes"],
                1234 + tracking.OPERATIONAL_FLASH_HEADROOM_BYTES)
        finally:
            self.storage_patch.start()

    def test_archive_is_verified_removed_from_ram_and_reactivatable(self):
        project = self.tracker.create_project("Archive")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.set_line_state("finish")
        metadata = self.tracker.archive_project(project["id"])
        self.assertEqual(self.tracker.feature_count(), 0)
        self.assertTrue(self.tracker.verify_archive(metadata["id"])["valid"])
        self.assertEqual(self.tracker.capacity()["archived_projects"], 1)
        restored = self.tracker.reactivate_archive(metadata["id"])
        self.assertEqual(restored["id"], project["id"])
        self.assertEqual(self.tracker.feature_count(), 1)

    def test_archive_other_project_preserves_capacity_paused_line_after_reload(self):
        with support.patch_module_global("tracking", "MAX_FEATURES", 3):
            old = self.tracker.create_project("Previous trip")
            self.tracker.start_line("Finished trip", 1, fix=FIX)
            self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
            self.tracker.set_line_state("finish")
            current = self.tracker.create_project("Current trip")
            line = self.tracker.start_line("Continue this", 1, fix=FIX)
            with self.assertRaises(ValueError):
                self.tracker.add_vertex(dict(FIX, lon=8.00004, lon_e8=800004000), source="automatic")
            self.assertEqual(self.tracker.capacity()["used"], 3)
            summary = self.tracker.status()
            self.assertEqual([p["feature_count"] for p in summary["projects"]], [2, 1])
            self.assertEqual(summary["active_line"]["pause_reason"], "capacity_limit")
            with self.assertRaises(ValueError):
                self.tracker.archive_project(current["id"])
            archived = self.tracker.archive_project(old["id"])
            self.assertTrue(self.tracker.verify_archive(archived["id"])["valid"])
            restored = tracking.Tracker(self.path)
            self.assertEqual(restored.active_project_id, current["id"])
            self.assertEqual(restored.active_line_id, line["id"])
            self.assertEqual(restored.status()["active_line"]["state"], "paused")
            self.assertEqual(restored.capacity()["remaining"], 2)
            self.assertEqual(restored.status()["active_line"]["vertex_count"], 1)
            restored.set_line_state("resume")
            self.assertTrue(restored.on_fix(dict(FIX, lon=8.00006, lon_e8=800006000)))
            self.assertEqual(restored.status()["active_line"]["vertex_count"], 2)

    def test_corrupt_archive_is_rejected_without_changing_active_data(self):
        project = self.tracker.create_project("Corrupt archive")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.set_line_state("finish")
        metadata = self.tracker.archive_project(project["id"])
        path = self.tracker.archive_dir + "/" + metadata["id"] + ".ndjson"
        with open(path, "a") as target:
            target.write("{}\n")
        before = self.tracker.feature_count()
        self.assertFalse(self.tracker.verify_archive(metadata["id"])["valid"])
        with self.assertRaisesRegex(ValueError, "verification failed"):
            self.tracker.reactivate_archive(metadata["id"])
        self.assertEqual(self.tracker.feature_count(), before)

    def test_project_archive_contains_only_selected_project(self):
        first = self.tracker.create_project("First")
        self.tracker.start_line("L1", 0, fix=FIX)
        self.tracker.set_line_state("finish")
        second = self.tracker.create_project("Second")
        records = list(self.tracker.iter_backup_ndjson(second["id"]))
        restored = tracking_reference.parse_backup_ndjson(records)
        self.assertEqual([project["id"] for project in restored["projects"]],
                         [second["id"]])
        self.assertNotEqual(first["id"], second["id"])

    def test_journal_survives_reload(self):
        project = self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_asset("valve", "V-01", "", FIX)
        restored = tracking.Tracker(self.path)
        self.assertEqual(restored.status()["active_project_id"], project["id"])
        self.assertEqual(restored.status()["active_line"]["vertex_count"], 1)

    def test_streaming_checkpoint_survives_reload_without_monolithic_json(self):
        self.tracker.create_project("Checkpoint")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        self.tracker.compact()
        with open(self.tracker.checkpoint_path, encoding="utf-8") as source:
            header = json.loads(source.readline())
        self.assertEqual(header["kind"], "survey_checkpoint_stream")
        self.assertEqual(header["segment"], 1)
        self.assertGreater(header["offset"], 0)
        restored = tracking.Tracker(self.path)
        self.assertEqual(restored.feature_count(), 2)
        self.assertEqual(restored.status()["active_line"]["vertex_count"], 2)

    def test_async_checkpoint_yields_and_remains_recoverable(self):
        import asyncio
        self.tracker.create_project("Async checkpoint")
        self.tracker.start_line("Line", 0, fix=FIX)
        with mock.patch.object(tracking.FlashPointStore, "_scan_generation",
                               side_effect=AssertionError("Blocking checkpoint scan")):
            asyncio.run(self.tracker.compact_async())
        restored = tracking.Tracker(self.path)
        self.assertEqual(restored.feature_count(), 1)
        self.assertFalse(os.path.exists(self.tracker.checkpoint_path + ".tmp"))

    def test_failed_async_checkpoint_verification_retains_journal(self):
        import asyncio
        self.tracker.create_project("Failed checkpoint")
        self.tracker.start_line("Line", 0, fix=FIX)
        journal = self.tracker._segment_path(self.tracker._segment_number)
        with mock.patch.object(tracking.Tracker, "_load_checkpoint_async", return_value=0):
            with self.assertRaisesRegex(ValueError, "journal retained"):
                asyncio.run(self.tracker.compact_async())
        self.assertTrue(os.path.exists(journal))
        restored = tracking.Tracker(self.path)
        try:
            self.assertEqual(restored.feature_count(), 1)
        finally:
            restored.point_store.close()

    def test_live_status_is_compact_and_keeps_incremental_length(self):
        self.tracker.create_project("Live")
        self.tracker.start_line("L-1", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        live = self.tracker.live_status()
        self.assertEqual(live["active_project"]["name"], "Live")
        self.assertEqual(live["active_line"]["vertex_count"], 2)
        self.assertGreater(live["active_line"]["length_m"], 1)
        self.assertNotIn("projects", live)
        self.tracker.undo_last()
        self.assertEqual(self.tracker.live_status()["active_line"]["length_m"], 0)

    def test_undo_removes_last_recorded_feature_and_survives_reload(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_asset("tap", "T-01", "", FIX)
        self.tracker.undo_last()
        restored = tracking.Tracker(self.path)
        self.assertEqual(restored.status()["projects"][0]["point_count"], 0)
        self.assertEqual(restored.status()["active_line"]["vertex_count"], 1)

    def test_compaction_preserves_order_and_finished_lines_are_immutable(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Finished", 0, fix=FIX)
        self.tracker.set_line_state("finish")
        self.tracker.compact()
        self.tracker.start_line("Current", 0, fix=dict(FIX, lon=8.001, lon_e8=800100000))
        self.tracker.add_asset("tap", "Newest", "", FIX)
        self.tracker.undo_last()
        project = self.tracker.backup()["projects"][0]
        self.assertEqual(len(project["points"]), 0)
        self.assertEqual(len(project["lines"][0]["coordinates"]), 1)

    def test_stale_first_segment_never_precedes_new_vertices(self):
        # S1: an interrupted cleanup can leave the file a restored generation's
        # first segment will use. New vertices must not land behind its records.
        for path, stale_order in (("ndjson", 1), ("json_async", 999999), ("reactivation", 1)):
            with self.subTest(path=path, stale_order=stale_order):
                os.makedirs(os.path.join(self.tmp.name, "stale-" + path))
                self.tracker = tracking.Tracker(
                    os.path.join(self.tmp.name, "stale-" + path, "t.jsonl"))
                self.path = self.tracker.path
                self._restore_asset_only(path)
                store = self.tracker.point_store
                if path != "reactivation": self.assertEqual(store.segments, [])
                stale = store._segment_path(max(store.segments or [0]) + 1, store.generation)
                with open(stale, "w") as target:
                    target.write(json.dumps([3, stale_order, "line-ghost",
                                             [800000000, 5000000000, 1000], [-1]]) + "\n")
                expected, stored, reloaded = self._record_and_reload()
                self.assertEqual(stored, expected)
                self.assertEqual(len(stored), 4)
                self.assertNotIn("line-ghost", reloaded.point_store.offsets)
                self.assertEqual(reloaded.feature_count(), 5)

    def test_durable_point_store_recovers_a_batched_journal_tail(self):
        self.tracker.create_project("Power")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker._sync_journal(close=False)
        segment = self.tracker._segment_path()
        before = os.path.getsize(segment)
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        self.tracker._sync_journal(close=True)
        with open(segment, "r+b") as target:
            target.truncate(before)
        recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.feature_count(), 2)
        measurements = recovered.backup()["projects"][0]["lines"][0]["measurements"]
        self.assertIn("limits", measurements[-1]["quality"])

    def test_repeated_vertices_are_not_duplicated_in_event_journal(self):
        self.tracker.create_project("Single write")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        self.tracker._sync_journal(close=True)
        parts = []
        for _number, path in self.tracker._segment_files():
            with open(path, encoding="utf-8") as source:
                parts.append(source.read())
        journal = "".join(parts)
        self.assertNotIn('"event": "vertex_added"', journal)
        self.assertIn('"event": "profile_registered"', journal)
        self.assertEqual(tracking.Tracker(self.path).feature_count(), 2)

    def test_index_recovers_after_interrupted_replacement(self):
        self.tracker.create_project("Original")
        # #41 D1: events no longer publish the index; compaction or load does.
        self.tracker._write_index()
        original = self.tracker.backup()
        index = self.path + ".index.json"
        previous = index + ".previous"
        os.rename(index, previous)
        recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.backup()["projects"], original["projects"])

    def test_torn_segment_tail_preserves_complete_events(self):
        self.tracker.create_project("Original")
        with open(self.tracker._segment_path(), "a") as segment:
            segment.write('{"schema_version":2,"event":"project_created"')
        recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.status()["projects"][0]["name"], "Original")
        self.assertTrue(os.path.exists(self.tracker._segment_path() + ".corrupt"))

    def test_oversized_segment_fails_the_load_and_is_kept(self):
        # #136 (batch 6 of #138): skipped, its events were lost at the next
        # compaction; the load fails with a named cause and renames nothing.
        path = self.tracker._segment_path()
        with open(path, "w") as segment:
            segment.write("x" * (tracking.SEGMENT_HARD_LIMIT_BYTES + 1))
        with self.assertRaises(tracking.guards.SurveyLoadError) as raised:
            tracking.Tracker(self.path)
        self.assertEqual(raised.exception.cause, "journal_segment_oversize")
        self.assertEqual(os.path.getsize(path), tracking.SEGMENT_HARD_LIMIT_BYTES + 1)
        self.assertFalse(os.path.exists(path + ".oversize"))

    def test_checkpoint_replays_only_later_events(self):
        self.tracker.create_project("Checkpoint")
        self.tracker.start_line("Tail", 0, fix=FIX)
        self.tracker.compact()
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        self.tracker._sync_journal(close=False)
        recovered = tracking.Tracker(self.path, autoload=False)
        applied = []
        original = recovered._apply
        recovered._apply = lambda event: (applied.append(event["event"]),
                                           original(event))[1]
        recovered.initialize()
        self.assertEqual(applied, [])
        self.assertEqual(recovered.feature_count(), 2)

    def test_vertex_index_updates_are_batched_but_journal_is_authoritative(self):
        self.tracker.create_project("Batch")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker._write_index()  # #41 D1: published by compaction or load only
        with open(self.tracker.index_path) as source:
            before = json.load(source)["global_sequence"]
        self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
        with open(self.tracker.index_path) as source:
            self.assertEqual(json.load(source)["global_sequence"], before)
        self.assertEqual(tracking.Tracker(self.path).feature_count(), 2)

    def test_asset_index_updates_are_batched_but_journal_is_authoritative(self):
        self.tracker.create_project("Batch assets")
        self.tracker._write_index()  # #41 D1: published by compaction or load only
        with open(self.tracker.index_path) as source:
            before = json.load(source)["global_sequence"]
        self.tracker.add_asset("tap", "A-1", "", FIX)
        with open(self.tracker.index_path) as source:
            self.assertEqual(json.load(source)["global_sequence"], before)
        recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.feature_count(), 1)
        self.assertEqual(recovered.projects[0]["points"][0]["name"], "A-1")

    def test_compact_archive_row_stays_within_the_reserve_estimate(self):
        # Sizes as emitted: the host shim's json.dumps and MicroPython's ujson
        # both separate with ", " and ": " (no compact separators are passed).
        self.assertEqual(json.dumps({"a": 1, "b": [1, 2]}), '{"a": 1, "b": [1, 2]}')
        typical = self._archive_vertex_row("ETRS89 (synthetic frame)", "",
                                           "SYNTHETIC_MOUNT_NAME_024")
        self.assertIn('", "', typical)
        self.assertLessEqual(len(typical.encode("utf-8")), tracking.ARCHIVE_VERTEX_BYTES)
        # The longest configured texts: 80-character frame, epoch and mount.
        longest = self._archive_vertex_row("F" * 80, "E" * 80, "M" * 80)
        self.assertGreater(len(longest), len(typical))
        self.assertLessEqual(len(longest.encode("utf-8")), tracking.ARCHIVE_VERTEX_BYTES,
                             longest)
