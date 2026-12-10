# SPDX-License-Identifier: AGPL-3.0-only
"""#41 review finding 1 (R-48): an unknown point-store end of file is never guessed.

When the size check of the writer segment at the end of a scan fails, the
store does not assume 0 bytes (new records would reuse existing locators):
appends and removals are refused until a complete measurement has adopted the
physical size or a scan-based recovery ran. Reads keep working. A strict
verification scan fails instead, as it does for its other size checks.
"""
from tracking_fixtures import TrackingFixture
from restore_power_cut_fixtures import fix
from fakes import FIX
import asyncio
import os
from unittest import mock

import support
import pointstore
import tracking
from pointstore import FlashPointStore
from storage_budget_fixtures import failing_final_stat


class UnknownEndTests(TrackingFixture):
    def setUp(self):
        super().setUp()
        patch = support.patch_module_global("tracking", "log")
        patch.start(); self.addCleanup(patch.stop)
        tracker = self.tracker
        tracker.create_project("End")
        tracker.start_line("Line", .2, fix=FIX)
        for index in range(1, 5):
            tracker.add_vertex(fix(index))
        tracker._sync_journal(close=True); tracker.point_store.close()
        self.writer_path = tracker.point_store._segment_path(tracker.point_store.segments[-1])

    def reboot(self, stat=None):
        if stat is None:
            return tracking.Tracker(self.path)
        with mock.patch.object(pointstore.os, "stat", stat), \
                mock.patch.object(tracking.journal.os, "stat", stat):
            return tracking.Tracker(self.path)

    def test_failed_final_stat_refuses_writes_until_measured(self):
        # The load's own measurement fails as well, so the state persists.
        tracker = self.reboot(failing_final_stat(self.writer_path, persistent=True))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        store = tracker.point_store
        self.assertTrue(store.end_unknown)
        self.assertFalse(tracker.storage_bytes_valid())
        existing = [locator for values in store.offsets.values() for locator in values]
        line = tracker.active_line_id
        with self.assertRaisesRegex(OSError, "Point-store end unknown"):
            store.append(store.max_order + 1, line, [800000000, 5000000000, 100000], {})
        with self.assertRaisesRegex(OSError, "Point-store end unknown"):
            store.remove_last(store.max_order + 1, line)
        with self.assertRaises(OSError):
            tracker.add_vertex(fix(20))
        self.assertEqual([locator for values in store.offsets.values() for locator in values],
                         existing)
        # Reads, status and exports keep working.
        self.assertEqual(len(list(store.iter_line(line))), 5)
        self.assertEqual(tracker.status()["projects"][0]["name"], "End")
        self.assertTrue("".join(tracker.iter_geojson(tracker.projects[0]["id"])))
        # A complete measurement adopts the physical end; appends continue there.
        end = os.stat(self.writer_path)[6]
        self.assertIsNotNone(tracker._measure_storage_bytes(adopt=True))
        self.assertFalse(store.end_unknown)
        self.assertTrue(tracker.storage_bytes_valid())
        self.assertEqual(store._writer_bytes, end)
        tracker.add_vertex(fix(21))
        locator = store.offsets[line][-1]
        self.assertNotIn(locator, existing)
        self.assertEqual(locator & pointstore._OFFSET_MASK, end)
        tracker._sync_journal(close=True); store.close()
        rebooted = self.reboot()
        self.addCleanup(lambda: (rebooted.point_store.close(), rebooted._sync_journal(True)))
        self.assertEqual(rebooted.feature_count(), 6)
        self.assertEqual(len(list(rebooted.point_store.iter_line(line))), 6)

    def test_load_measurement_clears_the_state_and_reports_it(self):
        tracker = self.reboot(failing_final_stat(self.writer_path))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        self.assertFalse(tracker.point_store.end_unknown)
        self.assertTrue(tracker.storage_bytes_valid())
        tracker.add_vertex(fix(30))
        self.assertEqual(tracker.feature_count(), 6)

    def test_state_is_visible_in_the_writer_uncertain_key(self):
        tracker = self.reboot()
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker.point_store.end_unknown = True
        stats = {}
        tracker._publish_storage_stats(stats)
        self.assertIs(stats["tracking_point_writer_uncertain"], True)
        self.assertIs(stats["tracking_storage_bytes_valid"], False)

    def test_strict_scan_fails_on_an_unknown_end(self):
        store = FlashPointStore(self.tracker.point_path)
        self.addCleanup(store.close)
        probe = FlashPointStore(self.tracker.point_path, autoload=False)
        self.addCleanup(probe.close)
        with mock.patch.object(pointstore.os, "stat", failing_final_stat(self.writer_path)):
            with self.assertRaisesRegex(ValueError, "unavailable during verification"):
                asyncio.run(probe.load_async(verified_store=store))

    def test_a_scan_based_recovery_clears_the_state(self):
        store = FlashPointStore(self.tracker.point_path)
        self.addCleanup(store.close)
        store.end_unknown = True
        store.load()
        self.assertFalse(store.end_unknown)
