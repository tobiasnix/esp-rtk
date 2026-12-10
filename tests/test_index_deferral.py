# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F1: project and line events are journal-only; the survey index is a hint.

The journal is the only replay authority (D3). After Wave 1 an append never
writes the index (D1); persistence.pending_index_events keeps its old
arithmetic (D4) and the true lag is counted separately (D31).
"""
from tracking_fixtures import TrackingFixture
from archive_reactivation_fixtures import ReactivationFixture, inventory, seed
from fakes import FIX
import asyncio
import json
import os
import unittest
from unittest import mock

import state
import tracking
from tracking import reactivation

_POINT_KINDS = ("vertex_added", "asset_added")


class IndexDeferralTests(TrackingFixture):
    def read_index(self):
        with open(self.tracker.index_path) as source:
            return json.load(source)

    def metadata_events(self):
        tracker = self.tracker
        first = tracker.create_project("Bench A")
        second = tracker.create_project("Bench B")
        tracker.select_project(first["id"])
        tracker.rename_project(first["id"], "Bench A renamed")
        tracker.start_line("Line", 0, fix=FIX)
        tracker.set_line_state("pause")
        tracker.set_line_state("resume")
        tracker.set_line_state("finish")
        tracker.delete_project(second["id"])

    def test_metadata_events_do_not_write_the_index(self):
        with mock.patch.object(self.tracker, "_write_index",
                               wraps=self.tracker._write_index) as index:
            self.metadata_events()
        self.assertEqual(index.call_count, 0)

    def test_reload_after_metadata_events_matches_memory(self):
        self.metadata_events()
        self.tracker._sync_journal(close=False)
        expected = self.tracker.backup()
        reloaded = tracking.Tracker(self.path)
        self.assertEqual(reloaded.backup(), expected)
        self.assertEqual(reloaded.active_project_id, self.tracker.active_project_id)
        self.assertEqual(reloaded.active_line_id, self.tracker.active_line_id)
        self.assertEqual(reloaded.event_sequence, self.tracker.event_sequence)
        self.assertEqual(self.read_index()["global_sequence"], reloaded.event_sequence)

    def test_pending_index_events_keeps_its_arithmetic(self):
        tracker = self.tracker
        with mock.patch.object(tracker, "_write_journal_event", return_value=10), \
                mock.patch.object(tracker, "_apply"), \
                mock.patch.object(tracker, "_sync_journal"):
            for defer in (False, True):
                for batch in (False, True):
                    for kind in ("project_renamed", "line_paused") + _POINT_KINDS:
                        with self.subTest(defer=defer, batch=batch, kind=kind):
                            tracker._pending_point_events = 3
                            tracker._batch_restore = batch
                            try:
                                tracker._append({"event": kind}, defer_index=defer)
                            finally:
                                tracker._batch_restore = False
                            expected = 4 if (defer or batch or kind in _POINT_KINDS) else 0
                            self.assertEqual(tracker._pending_point_events, expected)
                            self.assertEqual(
                                tracker.live_status()["persistence"]["pending_index_events"],
                                expected)

    def test_true_index_lag_counts_every_event(self):
        tracker = self.tracker
        tracker._write_index()
        self.assertEqual(tracker._index_dirty_events, 0)
        self.metadata_events()
        tracker.start_line("Second", 0, fix=FIX)
        tracker.add_vertex(dict(FIX, lon_e8=800002000))
        tracker.add_asset("tap", "A-1", "", FIX)
        self.assertEqual(tracker._index_dirty_events, tracker.event_sequence)
        self.assertEqual(self.read_index()["global_sequence"], 0)
        tracker._write_index()
        self.assertEqual((tracker._index_dirty_events, tracker._pending_point_events), (0, 0))
        self.assertEqual(self.read_index()["global_sequence"], tracker.event_sequence)


class LoadIndexTests(TrackingFixture):
    """D2: load rewrites the index only when it is missing or stale."""

    def survey(self):
        tracker = self.tracker
        tracker.create_project("Load")
        tracker.start_line("Line", 0, fix=FIX)
        tracker.add_vertex(dict(FIX, lon_e8=800002000))
        tracker.add_asset("tap", "A-1", "", FIX)
        tracker.compact()
        tracker._sync_journal(close=True); tracker.point_store.close()

    def index(self):
        with open(self.tracker.index_path) as source:
            return json.load(source)

    def write_index(self, value, path=None):
        with open(path or self.tracker.index_path, "w") as target:
            json.dump(value, target)

    def reload(self):
        with mock.patch.object(tracking.Tracker, "_write_index", autospec=True,
                               side_effect=tracking.Tracker._write_index) as index:
            reloaded = tracking.Tracker(self.path)
        reloaded._sync_journal(close=True); reloaded.point_store.close()
        return reloaded, index.call_count

    def test_fresh_index_is_not_rewritten_at_load(self):
        self.survey()
        before = self.index()
        reloaded, writes = self.reload()
        self.assertEqual(writes, 0)
        self.assertEqual(self.index(), before)
        self.assertEqual(reloaded.feature_count(), 3)

    def test_missing_index_is_written_at_load(self):
        self.survey()
        before = self.index()
        os.remove(self.tracker.index_path)
        reloaded, writes = self.reload()
        self.assertEqual(writes, 1)
        self.assertEqual(self.index(), before)

    def test_stale_index_is_replayed_over_and_refreshed(self):
        self.survey()
        tracker = tracking.Tracker(self.path)
        tracker.rename_project(tracker.projects[0]["id"], "Renamed")
        tracker._sequence = 100  # a new instance in the same second would reuse the id
        project = tracker.create_project("Second")
        tracker._sync_journal(close=True); tracker.point_store.close()
        stale = self.index()
        self.assertLess(stale["global_sequence"], tracker.event_sequence)
        reloaded, writes = self.reload()
        self.assertEqual(writes, 1)
        self.assertEqual([p["name"] for p in reloaded.projects], ["Renamed", "Second"])
        self.assertEqual(reloaded.active_project_id, project["id"])
        fresh = self.index()
        self.assertEqual(fresh["global_sequence"], tracker.event_sequence)
        self.assertEqual(fresh["active_project_id"], project["id"])
        # Only point_store_bytes may differ without making the index stale.
        reloaded, writes = self.reload()
        self.assertEqual(writes, 0)
        self.write_index(dict(fresh, point_store_bytes=fresh["point_store_bytes"] + 7))
        reloaded, writes = self.reload()
        self.assertEqual(writes, 0)
        for key, value in (("feature_count", 99), ("point_store_order", 99),
                           ("checkpoint_order", 99), ("active_segment", 99),
                           ("active_line_id", "line-x"), ("kind", "other")):
            with self.subTest(key=key):
                self.write_index(dict(fresh, **{key: value}))
                reloaded, writes = self.reload()
                self.assertEqual(writes, 1)
                self.assertEqual(self.index()["global_sequence"], fresh["global_sequence"])

    def test_legacy_schema_index_counts_as_stale(self):
        self.survey()
        fresh = self.index()
        self.write_index(dict(fresh, schema_version=4))
        reloaded, writes = self.reload()
        self.assertEqual(writes, 1)
        self.assertEqual(self.index()["schema_version"], fresh["schema_version"])

    def test_torn_index_with_valid_previous_is_recovered(self):
        self.survey()
        fresh = self.index()
        self.write_index(fresh, self.tracker.index_path + ".previous")
        with open(self.tracker.index_path, "w") as target:
            target.write('{"kind": "survey_in')
        reloaded, writes = self.reload()
        # The previous copy is promoted; it equals the state, so nothing is written.
        self.assertEqual(writes, 0)
        self.assertEqual(self.index(), fresh)
        self.assertFalse(os.path.exists(self.tracker.index_path + ".previous"))

    def test_torn_index_without_candidates_is_replaced_when_history_exists(self):
        self.survey()
        fresh = self.index()
        with open(self.tracker.index_path, "w") as target:
            target.write('{"kind": "survey_in')
        reloaded, writes = self.reload()
        self.assertEqual(writes, 1)
        self.assertEqual(self.index(), fresh)
        self.assertEqual(reloaded.feature_count(), 3)

    def test_unmarked_store_still_consults_the_index(self):
        tracker = self.tracker
        tracker.create_project("Unmarked")
        tracker._write_index()
        tracker._sync_journal(close=True)
        os.remove(tracker.journal_history_path)
        reloaded, _writes = self.reload()
        self.assertEqual([p["name"] for p in reloaded.projects], ["Unmarked"])
        # An index that claims a checkpoint rules out the journal-only upgrade.
        os.remove(tracker.journal_history_path)
        self.write_index(dict(self.index(), checkpoint_order=1))
        with self.assertRaises(Exception):
            tracking.Tracker(self.path)


class ReactivationIndexTests(ReactivationFixture, unittest.TestCase):
    """D1 (d), D4 (b), D6: a reactivation refreshes the index best-effort."""

    def test_reactivation_writes_the_index_and_reports_zero_pending(self):
        tracker = self.tracker()
        metadata, _wanted = seed(tracker)
        tracker.select_project(tracker.projects[0]["id"])  # pending is 0 now
        tracker.add_asset("tap", "Pending", "", FIX, link_to_active_line=False)
        self.assertEqual(tracker.live_status()["persistence"]["pending_index_events"], 1)
        with mock.patch.object(tracker, "_write_index", wraps=tracker._write_index) as index:
            asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertEqual(index.call_count, 1)
        self.assertEqual(tracker.live_status()["persistence"]["pending_index_events"], 0)
        self.assertEqual(tracker._index_dirty_events, 0)
        with open(tracker.index_path) as source:
            self.assertEqual(json.load(source)["global_sequence"], tracker.event_sequence)

    def test_reactivation_survives_an_index_write_error_and_reports_one_pending(self):
        tracker = self.tracker()
        metadata, wanted = seed(tracker)
        tracker.select_project(tracker.projects[0]["id"])
        self.assertEqual(tracker.live_status()["persistence"]["pending_index_events"], 0)
        with mock.patch.object(tracker, "_write_index", side_effect=OSError(5, "io")), \
                mock.patch.object(reactivation, "log") as log:
            result = asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertEqual(result["id"], metadata["project_id"])
        self.assertEqual(inventory(tracker)["projects"][1], wanted)
        self.assertEqual(tracker.live_status()["persistence"]["pending_index_events"], 1)
        self.assertGreater(tracker._index_dirty_events, 0)
        warnings = [call.args for call in log.call_args_list
                    if call.args[0] == "WARN" and "index" in call.args[2]]
        self.assertEqual(len(warnings), 1)


class WorkerIdleTests(TrackingFixture):
    def test_worker_never_writes_the_index_while_idle(self):
        tracker = self.tracker
        clock = [1000]
        with mock.patch.object(tracking.time, "ticks_ms", side_effect=lambda: clock[0]):
            tracker.create_project("Idle")
            tracker.start_line("Line", 0, fix=FIX)
            tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.assertGreater(tracker._index_dirty_events, 0)
        stop, app = asyncio.Event(), mock.MagicMock(stats={})

        async def run():
            async def advance():
                for _ in range(8):
                    await asyncio.sleep(.02)
                    clock[0] += 20000  # far beyond the old 15-s idle rewrite
                stop.set()
            await asyncio.gather(asyncio.wait_for(tracker.run_worker(), 5), advance())

        with mock.patch.object(state, "shutdown_event", stop), \
                mock.patch.object(state, "app", app), \
                mock.patch.object(tracking.time, "ticks_ms", side_effect=lambda: clock[0]), \
                mock.patch.object(tracker, "_write_index") as index:
            asyncio.run(run())
        index.assert_not_called()
        self.assertNotIn("tracking_background_index_ms", app.stats)
        self.assertGreater(tracker._index_dirty_events, 0)


if __name__ == "__main__":
    unittest.main()
