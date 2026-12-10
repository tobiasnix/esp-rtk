# SPDX-License-Identifier: AGPL-3.0-only
"""Additive archive transactions preserve active segments through retries and resets."""

from archive_reactivation_fixtures import (
    ReactivationFixture,
    inventory,
    point_files,
    seed
)
import asyncio
import json
import os
import shutil
import unittest
from unittest import mock

import support
from support import state  # noqa: F401
import tracking
from tracking import reactivation
from fakes import FIX
from restore_power_cut_fixtures import close, fix, littlefs
from powercut import Injector, PowerCut










class AdditiveReactivationTests(ReactivationFixture, unittest.TestCase):
    def test_staging_cache_is_disabled_while_live_geometry_remains_available(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker, orphan=True)
        before = tracker.map_data()['lines'][0]['coordinates']
        live_count = tracker.point_store._geometry_count
        self.assertGreater(live_count, 0)
        observed = []
        original = reactivation._stage_steps
        def stage_without_cache(live, stage, archived, verified):
            steps = original(live, stage, archived, verified)
            try:
                for item in steps:
                    self.assertFalse(stage.point_store._geometry_enabled)
                    self.assertEqual(stage.point_store._geometry_count, 0)
                    self.assertEqual(live.point_store._geometry_count, live_count)
                    observed.append(stage.point_store.max_order)
                    yield item
            finally:
                steps.close()
        with mock.patch.object(reactivation, '_stage_steps', stage_without_cache):
            tracker.reactivate_archive(metadata['id'])
        self.assertTrue(observed)
        self.assertEqual(tracker.map_data(project_id=tracker.projects[0]['id'])['lines'][0]['coordinates'],
                         before)
        self.assertEqual(inventory(tracker)['projects'][1], wanted)
        restored = tracker.map_data(project_id=metadata['project_id'])
        self.assertEqual(restored['lines'][0]['coordinates'], wanted['lines'][0]['coordinates'])

    def test_only_archive_points_are_read_and_written_and_retry_is_idempotent(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker)
        active = tracker.backup()["projects"][0]
        before = point_files(tracker)
        with mock.patch.object(tracker, "iter_backup_ndjson", side_effect=AssertionError("Full export")), \
                mock.patch.object(tracker, "restore_ndjson_async", side_effect=AssertionError("Full restore")), \
                mock.patch.object(tracker.point_store, "iter_line", side_effect=AssertionError("Active scan")), \
                mock.patch.object(tracker.point_store, "read", side_effect=AssertionError("Active point read")):
            result = asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertEqual(result, {"id": metadata["project_id"], "legacy_values_skipped": 0})
        self.assertEqual(tracker.backup()["projects"][0], active)
        self.assertEqual(inventory(tracker)["projects"][1], wanted)
        for name, raw in before.items():
            with open(os.path.join(self.folder, name), "rb") as source: self.assertEqual(source.read(), raw)
        self.assertEqual(tracker.archives, [])
        self.assertFalse(os.path.exists(tracker.archive_dir + "/" + metadata["id"] + ".ndjson"))
        self.assertEqual(tracker.operation_snapshot()["state"], "complete")
        after = point_files(tracker)
        again = asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertTrue(again["already_active"])
        self.assertEqual(point_files(tracker), after)
        close(tracker)
        reloaded = self.tracker()
        self.assertEqual(inventory(reloaded)["projects"][1], wanted)
        self.assertTrue(asyncio.run(reloaded.reactivate_archive_async(metadata["id"]))["already_active"])
        reloaded.compact()
        self.assertFalse(any(name.startswith("survey.reactivate-") for name in os.listdir(self.folder)))
        close(reloaded)
        self.assertTrue(asyncio.run(self.tracker().reactivate_archive_async(metadata["id"]))["already_active"])

    def test_orphan_same_line_points_are_cleared_only_by_new_segments(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker, orphan=True)
        before = point_files(tracker)
        tracker.reactivate_archive(metadata["id"])
        self.assertEqual(inventory(tracker)["projects"][1], wanted)
        for name, raw in before.items():
            with open(os.path.join(self.folder, name), "rb") as source: self.assertEqual(source.read(), raw)
        close(tracker)
        reloaded = self.tracker()
        self.assertEqual(inventory(reloaded)["projects"][1], wanted)
        self.assertEqual(reloaded.feature_count(), 20)

    def test_verification_and_limits_refuse_before_staging(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        before = point_files(tracker)
        with mock.patch.object(tracker, "feature_limit", return_value=12):
            with self.assertRaisesRegex(ValueError, "point limit"): tracker.reactivate_archive(metadata["id"])
        with mock.patch.object(tracker, "storage_capacity", return_value={"writable": False}):
            with self.assertRaises(tracking.StorageReserveError): tracker.reactivate_archive(metadata["id"])
        with open(tracker.archive_dir + "/" + metadata["id"] + ".ndjson", "a") as target:
            target.write("corrupt")
        with self.assertRaisesRegex(ValueError, "verification"): tracker.reactivate_archive(metadata["id"])
        self.assertEqual(point_files(tracker), before)
        self.assertFalse(any("reactivate.stage" in name for name in os.listdir(self.folder)))
        self.assertEqual(len(tracker.projects), 1)

    def test_cleanup_failure_allows_recording_and_boot_does_not_restore_old_manifest(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        with mock.patch.object(tracker, "delete_archive", side_effect=OSError(5, "cleanup")):
            result = asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertTrue(result["cleanup_pending"])
        tracker.start_line("After committed import", .2)
        tracker.add_vertex(fix(1000)); tracker.set_line_state("finish")
        expected = inventory(tracker)
        close(tracker)
        reloaded = self.tracker()
        self.assertEqual(inventory(reloaded), expected)
        self.assertEqual(reloaded.archives, [])
        self.assertFalse(os.path.exists(reloaded.reactivate_path + ".commit.json"))

    def test_unknown_commit_publication_preserves_staging_for_boot(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker)
        rename = os.rename
        def uncertain(source, target):
            rename(source, target)
            if target == tracker.reactivate_path + ".commit.json":
                raise OSError(5, "published but response lost")
        with mock.patch.object(reactivation.os, "rename", uncertain):
            with self.assertRaises(OSError): tracker.reactivate_archive(metadata["id"])
        self.assertFalse(tracker.is_loaded())
        close(tracker)
        reloaded = self.tracker()
        self.assertEqual(inventory(reloaded)["projects"][1], wanted)
        self.assertEqual(reloaded.archives, [])

    def test_receipts_stay_bounded_across_archive_cycles_and_deletion(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        for _ in range(6):
            tracker.reactivate_archive(metadata["id"])
            self.assertEqual(tracker._reactivation_receipts, {metadata["id"]: metadata["project_id"]})
            tracker.compact(); close(tracker); tracker = self.tracker()
            self.assertTrue(tracker._finish_steps(tracker._reactivate_archive_steps(metadata["id"]))["already_active"])
            metadata = tracker.archive_project(metadata["project_id"])
            self.assertEqual(tracker._reactivation_receipts, {})
        tracker.reactivate_archive(metadata["id"])
        tracker.delete_project(metadata["project_id"])
        tracker.compact(); close(tracker)
        self.assertEqual(self.tracker()._reactivation_receipts, {})

    def test_staged_metadata_is_validated_before_commit_or_archive_deletion(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        before, old = point_files(tracker), inventory(tracker)
        write = tracking.Tracker._write_checkpoint
        def damaged(stage):
            write(stage)
            if stage.path != tracker.reactivate_path + ".stage": return
            with open(stage.checkpoint_path) as source: rows = [json.loads(line) for line in source]
            for row in rows:
                if row.get("record") == "line": row["line"]["_summary"] = {"length_m": []}
            with open(stage.checkpoint_path, "w") as target:
                for row in rows: target.write(json.dumps(row) + "\n")
        with mock.patch.object(tracking.Tracker, "_write_checkpoint", damaged):
            with self.assertRaises((TypeError, ValueError)): tracker.reactivate_archive(metadata["id"])
        self.assertTrue(tracker.is_loaded())
        self.assertEqual(inventory(tracker), old)
        self.assertEqual(point_files(tracker), before)
        self.assertFalse(os.path.exists(tracker.reactivate_path + ".commit.json"))
        self.assertTrue(os.path.exists(tracker.archive_dir + "/" + metadata["id"] + ".ndjson"))

    def test_segment_locator_boundary_is_checked_before_commit(self):
        for number in (4094, 4095):
            with self.subTest(number=number):
                folder = os.path.join(self.tmp.name, "boundary-%d" % number); os.mkdir(folder)
                tracker = self.tracker(folder)
                metadata, wanted = seed(tracker, active=1, archived=1)
                store = tracker.point_store; store.close()
                self.assertEqual(len(store.segments), 1)
                os.rename(store._segment_path(store.segments[0]), store._segment_path(number))
                store._activate_manifest(store.generation, [number])
                close(tracker); tracker = self.tracker(folder)
                before, old = point_files(tracker), inventory(tracker)
                if number == 4095:
                    with self.assertRaisesRegex(ValueError, "optimize storage"):
                        tracker.reactivate_archive(metadata["id"])
                    self.assertTrue(tracker.is_loaded())
                    self.assertEqual(inventory(tracker), old)
                    self.assertFalse(os.path.exists(tracker.reactivate_path + ".commit.json"))
                    self.assertTrue(os.path.exists(tracker.archive_dir + "/" + metadata["id"] + ".ndjson"))
                else:
                    tracker.reactivate_archive(metadata["id"])
                    self.assertEqual(tracker.point_store.segments, [4094, 4095])
                    self.assertEqual(inventory(tracker)["projects"][1], wanted)
                for name, raw in before.items(): self.assertEqual(point_files(tracker)[name], raw)
                expected = inventory(tracker); close(tracker)
                self.assertEqual(inventory(self.tracker(folder)), expected)

    def test_corrupt_segment_mapping_cannot_replace_an_active_segment(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        before = point_files(tracker)
        with mock.patch.object(reactivation, "_install_steps", side_effect=OSError(5, "before install")):
            with self.assertRaises(OSError): tracker.reactivate_archive(metadata["id"])
        close(tracker)
        commit = tracker.reactivate_path + ".commit.json"
        with open(commit) as source: record = json.load(source)
        record["points"][0][1] = record["base_segments"][0]
        with open(commit, "w") as target: json.dump(record, target)
        booted = self.tracker(autoload=False, point_store_autoload=False)
        with self.assertRaisesRegex(ValueError, "commit is unreadable"): booted.initialize()
        for name, raw in before.items():
            with open(os.path.join(self.folder, name), "rb") as source: self.assertEqual(source.read(), raw)
        self.assertTrue(os.path.exists(tracker.archive_dir + "/" + metadata["id"] + ".ndjson"))

    def test_public_schema4_restores_and_private_schemas_preserve_active_points(self):
        import hashlib
        from tracking_fixtures import TrackingFixture as TestTracking
        fixture = TestTracking()
        for schema in (2, 3, 4):
            with self.subTest(schema=schema):
                folder = os.path.join(self.tmp.name, "legacy-%d" % schema); os.mkdir(folder)
                tracker = self.tracker(folder)
                tracker.create_project("Active synthetic"); tracker.start_line("Current", .2)
                tracker.add_vertex(FIX); tracker.set_line_state("finish")
                active, before = tracker.backup()["projects"][0], point_files(tracker)
                fixture.tracker = tracker
                path = fixture._write_schema4_archive(projected_altitude=120100.0)
                with open(path) as source: rows = [json.loads(line) for line in source]
                rows[0]["schema_version"] = schema
                text = fixture._with_integrity(rows[:-1])
                with open(path, "w") as target: target.write(text)
                metadata = tracker.archives[0]
                metadata.update(schema_version=schema, size_bytes=len(text.encode()),
                                sha256=hashlib.sha256("".join(text.splitlines(keepends=True)[:-1]).encode()).hexdigest())
                tracker._write_archive_index()
                if schema in (2, 3):
                    original = tracker.backup()
                    with self.assertRaises(ValueError):
                        tracker.reactivate_archive(metadata["id"])
                    self.assertEqual(tracker.backup(), original)
                    self.assertEqual(point_files(tracker), before)
                    with open(path) as source: self.assertEqual(source.read(), text)
                    self.assertFalse(os.path.exists(tracker.reactivate_path + ".commit.json"))
                    close(tracker)
                    self.assertEqual(self.tracker(folder).backup(), original)
                    continue
                reference_folder = os.path.join(self.tmp.name, "reference-%d" % schema)
                os.mkdir(reference_folder)
                reference = self.tracker(reference_folder)
                reference.restore_ndjson(text.splitlines(keepends=True))
                wanted = inventory(reference)["projects"][0]
                result = tracker._finish_steps(tracker._reactivate_archive_steps(metadata["id"]))
                self.assertEqual(result["legacy_values_skipped"], 1)
                self.assertEqual(inventory(tracker)["projects"][1], wanted)
                self.assertEqual(tracker.backup()["projects"][0], active)
                for name, raw in before.items(): self.assertEqual(point_files(tracker)[name], raw)
                close(tracker)
                self.assertEqual(inventory(self.tracker(folder))["projects"][1], wanted)

    def test_unknown_index_publication_is_reconciled_before_retry(self):
        for published in (False, True):
            with self.subTest(published=published):
                folder = os.path.join(self.tmp.name, str(published)); os.mkdir(folder)
                tracker = self.tracker(folder)
                metadata, wanted = seed(tracker)
                rename = os.rename
                def uncertain(source, target):
                    if target == tracker.archive_index_path:
                        if published: rename(source, target)
                        raise OSError(5, "index publication uncertain")
                    rename(source, target)
                with mock.patch.object(reactivation.os, "rename", uncertain):
                    result = tracker._finish_steps(tracker._reactivate_archive_steps(metadata["id"]))
                # A definite failed publication now retains the old index in
                # .previous. Its installed transaction retries cleanup later;
                # a rename that moved then raised still commits immediately.
                self.assertEqual(result.get("cleanup_pending", False), not published)
                self.assertEqual(inventory(tracker)["projects"][1], wanted)
                self.assertEqual(os.path.exists(tracker.reactivate_path + ".commit.json"),
                                 not published)
                retry = tracker._finish_steps(tracker._reactivate_archive_steps(metadata["id"]))
                self.assertTrue(retry["already_active"])
                self.assertFalse(os.path.exists(tracker.reactivate_path + ".commit.json"))
                self.assertFalse(os.path.exists(tracker.archive_dir + "/" + metadata["id"] + ".ndjson"))
                close(tracker)
                self.assertEqual(inventory(self.tracker(folder))["projects"][1], wanted)

    def test_missing_or_corrupt_committed_metadata_stops_boot_without_quarantine(self):
        from tracking.guards import ReactivationUnavailable
        for missing in (False, True):
            with self.subTest(missing=missing):
                folder = os.path.join(self.tmp.name, str(missing)); os.mkdir(folder)
                tracker = self.tracker(folder)
                metadata, _wanted = seed(tracker)
                tracker.reactivate_archive(metadata["id"])
                close(tracker)
                path = next(os.path.join(folder, name) for name in os.listdir(folder)
                            if name.startswith("survey.reactivate-") and name.endswith(".checkpoint.json"))
                if missing: os.remove(path)
                else:
                    with open(path, "w") as target: target.write("broken")
                def bytes_on_disk():
                    values = {}
                    for name in os.listdir(folder):
                        full = os.path.join(folder, name)
                        if os.path.isfile(full):
                            with open(full, "rb") as source: values[name] = source.read()
                    return values
                before = bytes_on_disk()
                booted = self.tracker(folder, autoload=False, point_store_autoload=False)
                with self.assertRaises(ReactivationUnavailable): booted.initialize()
                self.assertFalse(booted.is_loaded())
                with self.assertRaises(ValueError): booted.compact()
                self.assertEqual(bytes_on_disk(), before)


class ReactivationPowerCutTests(ReactivationFixture, unittest.TestCase):
    def test_every_file_operation_keeps_active_points_and_complete_old_or_new_inventory(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker, orphan=True, active=4, archived=3)
        old, before = inventory(tracker), point_files(tracker)
        close(tracker)
        def run(folder):
            value = self.tracker(folder)
            try:
                value.reactivate_archive(metadata["id"])
                return inventory(value)
            finally: close(value)
        with Injector(self.copy("count")) as injector:
            new = run(os.path.join(self.tmp.name, "count"))
        total = injector.count
        self.assertGreater(total, 30)
        for crash in range(1, total + 1):
            with self.subTest(crash=crash, total=total):
                folder, image = self.copy("run"), os.path.join(self.tmp.name, "image")
                if os.path.exists(image): shutil.rmtree(image)
                with Injector(folder, image, crash):
                    with self.assertRaises(PowerCut): run(folder)
                booted = self.tracker(image)
                self.assertIn(inventory(booted), (old, new))
                for name, raw in before.items():
                    with open(os.path.join(image, name), "rb") as source: self.assertEqual(source.read(), raw)
                booted.reactivate_archive(metadata["id"])
                self.assertEqual(inventory(booted), new)
                self.assertEqual(inventory(booted)["projects"][1], wanted)
                close(booted)
                self.assertEqual(inventory(self.tracker(image)), new)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class LittleFsReactivationTests(unittest.TestCase):
    def setUp(self):
        from lfs_image import Volume
        self.Volume = Volume
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity", return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        with self.Volume() as volume:
            tracker = tracking.Tracker("survey")
            self.metadata, _wanted = seed(tracker, orphan=True, active=4, archived=3)
            self.old, self.before = inventory(tracker), point_files(tracker)
            close(tracker); self.base = volume.image()

    def run_import(self, cuts=()):
        volume = self.Volume(self.base); volume.cut_before(*cuts)
        with volume:
            tracker = tracking.Tracker("survey")
            try: tracker.reactivate_archive(self.metadata["id"])
            finally: close(tracker)
        return volume.context.writes, volume.images()

    def test_every_littlefs_block_write_and_retry_preserves_active_segments(self):
        total, _images = self.run_import()
        _total, images = self.run_import(range(total + 1))
        expected = None
        for write, image in sorted(images.items(), reverse=True):
            with self.subTest(write=write, total=total), self.Volume(image) as volume:
                tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
                tracker.initialize()
                state_before = inventory(tracker)
                tracker.reactivate_archive(self.metadata["id"])
                final = inventory(tracker)
                if expected is None: expected = final
                self.assertEqual(final, expected)
                self.assertIn(state_before, (self.old, expected))
                for name, raw in self.before.items():
                    with volume.open(name, "rb") as source: self.assertEqual(source.read(), raw)
                self.assertEqual(tracker.archives, [])
                close(tracker)
                booted = tracking.Tracker("survey")
                self.assertEqual(inventory(booted), expected)
                close(booted)

    def test_power_cut_during_boot_recovery_is_repeatable(self):
        total, _images = self.run_import()
        _total, images = self.run_import(range(total + 1))
        pending = None
        for _write, image in sorted(images.items()):
            with self.Volume(image):
                probe = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
                record = reactivation._read_record(probe)
                if record and record["phase"] == "committed":
                    pending = image; break
        self.assertIsNotNone(pending)
        def boot(image, cuts=()):
            with self.Volume(image) as volume:
                volume.cut_before(*cuts)
                tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
                tracker.initialize()
                result = inventory(tracker)
                close(tracker)
                return result, volume.context.writes, volume.images()
        wanted, writes, _cuts = boot(pending)
        _wanted, _writes, cuts = boot(pending, range(writes + 1))
        for write, image in cuts.items():
            with self.subTest(write=write, total=writes), self.Volume(image) as volume:
                tracker = tracking.Tracker("survey")
                self.assertEqual(inventory(tracker), wanted)
                self.assertTrue(tracker._finish_steps(tracker._reactivate_archive_steps(self.metadata["id"]))["already_active"])
                for name, raw in self.before.items():
                    with volume.open(name, "rb") as source: self.assertEqual(source.read(), raw)
                close(tracker)


if __name__ == "__main__": unittest.main()
