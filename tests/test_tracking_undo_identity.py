# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking UndoIdentityAndRequestTags contracts."""
import support  # noqa: F401 - initializes MicroPython fakes before tracking
from fakes import FIX
import os
import re
import tempfile
import inspect
import unittest
from unittest import mock
import tracking

class TestUndoIdentityAndRequestTags(unittest.TestCase):
    """#21c Task 1: rejection reasons, an undo that checks its candidate, RAM request tags."""

    def setUp(self):
        self.storage_patch = mock.patch.object(
            tracking.Tracker, "storage_capacity", return_value={
                "free_flash_bytes": 8_000_000,
                "required_flash_reserve_bytes": 3_000_000,
                "estimated_temporary_bytes": 16_384,
                "writable": True})
        self.storage_patch.start()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-undo-identity-")
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        self.tracker = tracking.Tracker(self.path)

    def tearDown(self):
        self.tmp.cleanup()
        self.storage_patch.stop()

    def candidate(self):
        return self.tracker.live_status()["undo_candidate"]

    def stored_bytes(self):
        """Every file below the temporary folder, as one byte string."""
        data = b""
        for folder, _dirs, names in os.walk(self.tmp.name):
            for name in names:
                with open(os.path.join(folder, name), "rb") as handle:
                    data += handle.read()
        return data

    def test_a_rejected_measurement_names_its_reason_codes(self):
        self.tracker.create_project("Rejected")
        fix = dict(FIX, lat_e8=None, lon_e8=None)
        with self.assertRaises(tracking.MeasurementRejected) as caught:
            self.tracker._measurement(fix)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertEqual(caught.exception.reasons, tuple(tracking.quality_check(fix)["reasons"]))
        self.assertIn("no_position", caught.exception.reasons)
        self.assertEqual(str(caught.exception), "Measurement quality rejected: %s." %
                         ", ".join(caught.exception.reasons))

    def test_undo_candidate_carries_its_identity(self):
        self.tracker.create_project("Identity")
        self.tracker.start_line("L", 0)
        self.tracker.add_vertex(FIX)
        first = self.candidate()
        self.tracker.add_vertex(FIX)
        second = self.candidate()
        self.assertEqual((second["kind"], second["index"]), ("vertex", 2))
        self.assertTrue(second["label"].endswith("V-2"))
        self.assertIsInstance(second["record_order"], int)
        self.assertGreater(second["record_order"], first["record_order"])
        self.assertIsNone(second["request_id"])
        self.assertEqual(second["inventory_epoch"], self.tracker.inventory_epoch)
        self.assertTrue(re.fullmatch("[0-9a-f]{8}", second["inventory_epoch"]))
        self.tracker.add_asset("tap", "A1", "", FIX)
        asset = self.candidate()
        self.assertEqual(asset["kind"], "asset")
        self.assertIsNone(asset["index"])
        self.assertEqual(asset["inventory_epoch"], second["inventory_epoch"])

    def test_candidate_coordinates_are_exact_independent_copies(self):
        self.tracker.create_project("Session view")
        self.tracker.start_line("L", 0)
        fix = dict(FIX, lon_e8=-12345678901, lat_e8=2345678901, alt_mm=-12345)
        self.tracker.add_vertex(fix)
        line = self.tracker.active_line()
        expected = list(line["coordinates"][-1])
        candidate = self.candidate()
        self.assertEqual(candidate["coordinate"], expected)
        candidate["coordinate"][0] = 0
        self.assertEqual(self.candidate()["coordinate"], expected)
        point = self.tracker.add_asset("tap", "A", "", FIX)
        self.assertEqual(self.candidate()["coordinate"], point["coordinate"])
        self.tracker.undo_last()
        self.assertEqual(self.candidate()["coordinate"], expected)

    def test_candidate_coordinate_reuses_the_measurement_flash_decode(self):
        self.tracker.create_project("Session read cost")
        self.tracker.start_line("L", 0)
        self.tracker.add_vertex(FIX)
        self.tracker.point_store.close_cache()
        with mock.patch.object(self.tracker.point_store, "_decode",
                               wraps=self.tracker.point_store._decode) as decode:
            candidate = self.tracker.undo_candidate()
            self.assertEqual(decode.call_count, 1)
            self.assertEqual(candidate["coordinate"], self.tracker.active_line()["coordinates"][-1])
            self.tracker.undo_candidate()
            self.assertEqual(decode.call_count, 1, "warm candidate adds no flash decode")

    def test_inventory_epoch_is_random_per_boot_and_stays_in_ram(self):
        self.tracker._sync_journal(True)
        self.tracker.point_store.close()
        with mock.patch.object(tracking.os, "urandom",
                               side_effect=[b"\x01\x02\x03\x04", b"\xaa\xbb\xcc\xdd"]):
            first = tracking.Tracker(self.path)
            first._sync_journal(True)
            first.point_store.close()
            self.tracker = tracking.Tracker(self.path)               # a restart
        self.assertEqual(first.inventory_epoch, "01020304")
        self.assertEqual(self.tracker.inventory_epoch, "aabbccdd")
        self.tracker._sync_journal(True)
        self.tracker.point_store.close()
        self.tracker = tracking.Tracker(self.path)                   # unpatched draw
        self.tracker.create_project("RAM")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        self.tracker._sync_journal(True)
        self.assertNotIn(self.tracker.inventory_epoch.encode(), self.stored_bytes())

    def test_renew_inventory_draws_a_new_epoch_and_clears_the_tags(self):
        self.tracker.create_project("Renew")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        self.tracker.inventory_epoch = "01020304"
        with mock.patch.object(tracking.os, "urandom",
                               side_effect=[b"\x01\x02\x03\x04", b"\x05\x06\x07\x08"]):
            self.assertIsNone(self.tracker._renew_inventory())
        self.assertEqual(self.tracker.inventory_epoch, "05060708")
        self.assertEqual(self.tracker._request_tags, [])
        self.assertIsNone(self.candidate()["request_id"])

    def test_json_restore_renews_the_epoch_and_refuses_a_stale_undo(self):
        self.tracker.create_project("P")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        old = dict(self.candidate())
        self.assertEqual(old["request_id"], "r-a1")
        count = self.tracker.feature_count()
        self.tracker.restore(self.tracker.backup())
        new = self.candidate()
        self.assertEqual((new["kind"], new["feature_id"], new["index"]),
                         (old["kind"], old["feature_id"], old["index"]))
        self.assertNotEqual(new["inventory_epoch"], old["inventory_epoch"])
        self.assertIsNone(new["request_id"])
        self.assertEqual(self.tracker._request_tags, [])
        stale = dict(old, record_order=new["record_order"])
        sequence = self.tracker._event_sequence
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(stale)
        self.assertEqual(self.tracker.feature_count(), count)
        self.assertEqual(self.tracker._event_sequence, sequence)
        self.assertEqual(self.candidate(), new)
        self.tracker.undo_last(new)
        self.assertEqual(self.tracker.status()["projects"][0]["point_count"], 0)

    def test_ndjson_restore_renews_the_epoch_and_refuses_a_stale_undo(self):
        self.tracker.create_project("P")
        line = self.tracker.start_line("L", 0)
        self.tracker.add_vertex(FIX)
        self.tracker.add_vertex(FIX)
        self.assertTrue(self.tracker.tag_request("r-v2", "vertex"))
        old = dict(self.candidate())
        self.assertEqual(old["request_id"], "r-v2")
        lines = list(self.tracker.iter_backup_ndjson())
        self.tracker.restore_ndjson(iter(lines))
        new = self.candidate()
        self.assertEqual((new["kind"], new["feature_id"], new["index"]),
                         ("vertex", line["id"], 2))
        self.assertNotEqual(new["inventory_epoch"], old["inventory_epoch"])
        self.assertIsNone(new["request_id"])
        sequence = self.tracker._event_sequence
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(dict(old, record_order=new["record_order"]))
        self.assertEqual(self.tracker.live_status()["active_line"]["vertex_count"], 2)
        self.assertEqual(self.tracker._event_sequence, sequence)

    def test_archive_reactivation_renews_the_epoch_archiving_does_not(self):
        first = self.tracker.create_project("A")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        self.tracker.create_project("B")
        epoch = self.tracker.inventory_epoch
        archived = self.tracker.archive_project(first["id"])
        self.assertEqual(self.tracker.inventory_epoch, epoch)
        self.assertEqual(len(self.tracker._request_tags), 1)
        self.tracker.reactivate_archive(archived["id"])
        self.assertNotEqual(self.tracker.inventory_epoch, epoch)
        self.assertEqual(self.tracker._request_tags, [])

    def test_a_refused_restore_keeps_the_epoch_and_the_tags(self):
        self.tracker.create_project("Refused")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        epoch, tags = self.tracker.inventory_epoch, list(self.tracker._request_tags)
        with self.assertRaises((ValueError, TypeError)):
            self.tracker.restore({"schema_version": 5, "projects": "x"})
        self.assertEqual(self.tracker.inventory_epoch, epoch)
        self.assertEqual(self.tracker._request_tags, tags)
        self.assertEqual(self.candidate()["request_id"], "r-a1")

    def test_undo_without_the_epoch_is_a_change(self):
        self.tracker.create_project("Epoch")
        self.tracker.add_asset("tap", "A1", "", FIX)
        expect = dict(self.candidate())
        del expect["inventory_epoch"]
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(expect)
        expect["inventory_epoch"] = "00000000"
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(expect)
        self.assertEqual(self.tracker.status()["projects"][0]["point_count"], 1)

    def test_undo_with_a_changed_candidate_removes_nothing(self):
        self.tracker.create_project("Changed")
        self.tracker.start_line("L", 0)
        self.tracker.add_vertex(FIX)
        first = dict(self.candidate())
        self.tracker.add_vertex(FIX)
        sequence = self.tracker._event_sequence
        with self.assertRaises(tracking.UndoCandidateChanged) as caught:
            self.tracker.undo_last(first)
        self.assertEqual(str(caught.exception),
                         "The last recorded point changed. Nothing was removed.")
        self.assertEqual(self.tracker.live_status()["active_line"]["vertex_count"], 2)
        self.assertEqual(self.tracker._event_sequence, sequence)
        self.tracker.undo_last(self.candidate())
        self.assertEqual(self.tracker.live_status()["active_line"]["vertex_count"], 1)

    def test_undo_with_an_explicit_null_expectation_removes_nothing(self):
        self.tracker.create_project("Null")
        self.tracker.start_line("L", 0, fix=FIX)
        self.tracker.add_vertex(FIX)
        self.tracker.set_line_state("finish")
        self.assertIsNone(self.candidate())                   # browser A sees no candidate
        sequence = self.tracker._event_sequence
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(None)
        self.assertEqual(self.tracker._event_sequence, sequence)
        self.tracker.add_asset("tap", "B1", "", FIX)          # browser B records a point
        sequence = self.tracker._event_sequence
        with self.assertRaises(tracking.UndoCandidateChanged):
            self.tracker.undo_last(None)
        self.assertEqual(self.tracker._event_sequence, sequence)
        self.assertEqual(self.candidate()["label"], "B1")

    def test_undo_without_expectation_keeps_the_old_behaviour(self):
        self.tracker.create_project("Old")
        self.tracker.add_asset("tap", "A1", "", FIX)
        self.tracker.add_asset("tap", "B1", "", FIX)
        self.tracker.undo_last()
        self.assertEqual(self.candidate()["label"], "A1")

    def test_undo_rejects_a_malformed_expectation(self):
        self.tracker.create_project("Malformed")
        self.tracker.add_asset("tap", "A1", "", FIX)
        for expect in ("x", 3):
            with self.subTest(expect=expect):
                with self.assertRaises(ValueError) as caught:
                    self.tracker.undo_last(expect)
                self.assertNotIsInstance(caught.exception, tracking.UndoCandidateChanged)
                self.assertEqual(str(caught.exception), "The undo expectation must be an object.")
        self.assertEqual(self.tracker.status()["projects"][0]["point_count"], 1)

    def test_undo_last_stays_synchronous(self):
        for function in (tracking.Tracker.undo_last, tracking.Tracker.tag_request):
            with self.subTest(function=function.__name__):
                self.assertFalse(inspect.iscoroutinefunction(function))
                self.assertFalse(inspect.isgeneratorfunction(function))
                source = inspect.getsource(function)
                self.assertNotIn("await", source)
                self.assertNotIn("yield", source)

    def test_a_request_tag_marks_only_the_new_point(self):
        self.tracker.create_project("Tags")
        first = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertIs(self.tracker.tag_request("r-a1", "asset", first["id"]), True)
        self.assertEqual(self.candidate()["request_id"], "r-a1")
        self.tracker.add_asset("tap", "B1", "", FIX)
        self.assertEqual((self.candidate()["label"], self.candidate()["request_id"]),
                         ("B1", None))
        self.tracker.undo_last()
        self.assertEqual((self.candidate()["label"], self.candidate()["request_id"]),
                         ("A1", "r-a1"))
        tags = list(self.tracker._request_tags)
        self.assertIs(self.tracker.tag_request("r-x", "asset", "point-unknown"), False)
        self.assertEqual(self.tracker._request_tags, tags)

    def test_a_route_start_without_a_vertex_is_not_tagged(self):
        self.tracker.create_project("Route")
        self.tracker.add_asset("tap", "A1", "", FIX)
        line = self.tracker.start_line("Route", 0, fix=None, recording_mode="route")
        self.assertIs(self.tracker.tag_request("r-route", "vertex", line["id"]), False)
        self.assertEqual((self.candidate()["label"], self.candidate()["request_id"]),
                         ("A1", None))

    def test_an_added_vertex_is_tagged_on_the_active_line(self):
        self.tracker.create_project("Vertex")
        self.tracker.start_line("L", 0)
        self.tracker.add_vertex(FIX)
        self.assertIs(self.tracker.tag_request("r-v", "vertex"), True)
        self.assertEqual((self.candidate()["kind"], self.candidate()["request_id"]),
                         ("vertex", "r-v"))
        self.tracker.set_line_state("finish")
        self.assertIs(self.tracker.tag_request("r-w", "vertex"), False)

    def test_request_tags_stay_in_ram(self):
        self.tracker.create_project("RAM")
        point = self.tracker.add_asset("tap", "A1", "", FIX)
        self.assertTrue(self.tracker.tag_request("r-a1", "asset", point["id"]))
        self.tracker._sync_journal(True)
        self.tracker.point_store.close()
        self.tracker = tracking.Tracker(self.path)
        self.assertEqual(self.candidate()["feature_id"], point["id"])
        self.assertIsNone(self.candidate()["request_id"])
        self.tracker._sync_journal(True)
        self.assertNotIn(b"r-a1", self.stored_bytes())

    def test_request_tags_are_bounded(self):
        self.tracker.create_project("Bounded")
        for number in range(10):
            point = self.tracker.add_asset("tap", "P%d" % number, "", FIX)
            self.assertTrue(self.tracker.tag_request("r-%d" % number, "asset", point["id"]))
        self.assertEqual(tracking.REQUEST_TAG_LIMIT, 8)
        self.assertEqual(len(self.tracker._request_tags), tracking.REQUEST_TAG_LIMIT)
        for _ in range(7):
            self.tracker.undo_last()
        self.assertEqual((self.candidate()["label"], self.candidate()["request_id"]),
                         ("P2", "r-2"))
        self.tracker.undo_last()
        self.assertEqual((self.candidate()["label"], self.candidate()["request_id"]),
                         ("P1", None))
