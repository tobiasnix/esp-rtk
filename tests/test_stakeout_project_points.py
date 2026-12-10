# SPDX-License-Identifier: AGPL-3.0-only
"""Use saved measurements as stakeout targets through the real HTTP dispatcher."""

import json
import unittest
from unittest import mock

from http_fixtures import StakeoutHttpFixture
from stakeout_session_fixtures import fix_at
from support import cfg
from tracking_fixtures import stakeout_confirmation
import stakeout
import web


class ProjectPoints(StakeoutHttpFixture, unittest.TestCase):
    def post(self, action="use_project_points", **fields):
        body = {"action": action, "project_id": self.pid, **fields}
        return self.api("POST", "/api/stakeout", json.dumps(body).encode())

    def add_point(self, name, frame=None, epoch=None):
        fix = fix_at(5100000123, 1000000456)
        with mock.patch.dict(cfg.CONFIG, reference_frame=frame, reference_frame_epoch=epoch):
            return self.tracker.add_asset("control", name, "", fix, False)

    def read_doc(self, answer):
        status, _, body = self.read_set(answer["set_id"])
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_existing_points_become_selectable_targets_and_are_not_duplicated(self):
        first = self.add_point("Synthetic A", "ETRS89", "2010.0")
        second = self.add_point("Synthetic B", "ETRS89", "2010.0")
        self.tracker.create_project("Other")
        self.add_point("Other point")
        self.tracker.select_project(self.pid)
        before = json.dumps(self.tracker._project(self.pid)["points"])
        status, answer = self.post()
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["targets"], answer["remaining"]), (2, 0))
        doc = self.read_doc(answer)
        self.assertEqual(doc["source"]["filename"], stakeout.PROJECT_POINTS_SOURCE)
        self.assertEqual((doc["reference_frame"], doc["reference_frame_epoch"]),
                         ("ETRS89", "2010.0"))
        for measured, target in zip((first, second), doc["targets"]):
            self.assertEqual(target["name"], measured["name"])
            self.assertEqual(target["props"]["point_id"], measured["id"])
            self.assertEqual([target["lon_e8"], target["lat_e8"], target["alt_import"]],
                             measured["coordinate"])
        with mock.patch.object(web.stakeout_session, "session",
                               web.stakeout_session.StakeoutSession()):
            status, selection = self.post("select_target", tid=doc["targets"][0]["tid"])
            self.assertEqual(status, 200, selection)
            self.assertEqual(selection["selected"]["name"], first["name"])
        self.assertEqual(json.dumps(self.tracker._project(self.pid)["points"]), before)

        # A cold target store (e.g. after restart) still knows the source point IDs.
        self.store.invalidate(self.pid)
        self.assertEqual(self.post(), (200, {"project_id": self.pid, "targets": 0,
                                             "remaining": 0}))
        later = self.add_point("Synthetic C", "ETRS89", "2010.0")
        status, next_set = self.post()
        self.assertEqual(status, 200, next_set)
        self.assertEqual([t["props"]["point_id"] for t in self.read_doc(next_set)["targets"]],
                         [later["id"]])
        self.assertEqual(len(self.overview()[1]["sets"]), 2)

    def test_different_frames_are_separate_and_stakeout_results_are_not_copied(self):
        self.add_point("Synthetic known", "ETRS89", "2010.0")
        self.add_point("Synthetic unknown")
        self.tracker.add_asset("stakeout", "Synthetic result", "",
                               fix_at(5100000000, 1000000000), False,
                               stakeout_confirmation())
        status, first = self.post()
        self.assertEqual(status, 200, first)
        self.assertEqual((first["targets"], first["remaining"]), (1, 1))
        self.assertEqual(self.read_doc(first)["reference_frame"], "ETRS89")
        status, second = self.post()
        self.assertEqual(status, 200, second)
        self.assertEqual((second["targets"], second["remaining"]), (1, 0))
        self.assertIsNone(self.read_doc(second)["reference_frame"])
        self.assertEqual(self.post()[1]["targets"], 0)

    def test_existing_geojson_targets_are_unchanged_and_recording_guard_applies(self):
        status, imported = self.import_()
        self.assertEqual(status, 200, imported)
        before = self.read_doc(imported)
        self.add_point("Synthetic A")
        with mock.patch.object(web, "recording_active", return_value=True):
            self.assert_error(self.post(), 409, "recording_active")
        self.assertEqual(len(self.overview()[1]["sets"]), 1)
        status, answer = self.post()
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["targets"], 1)
        self.assertEqual(self.read_doc(imported), before)
        self.assertEqual(len(self.overview()[1]["sets"]), 2)

    def test_change_during_preparation_leaves_no_targets(self):
        self.add_point("Synthetic A")
        prepare = web._stakeout_prepare_import

        async def change(project_id):
            await prepare(project_id)
            self.add_point("Synthetic B")

        with mock.patch.object(web, "_stakeout_prepare_import", change):
            self.assert_error(self.post(), 409, "project_points_changed")
        self.assertEqual(self.overview()[1]["sets"], [])

    def test_target_limit_leaves_the_rest_for_the_next_batch(self):
        for number in range(3):
            self.add_point("Synthetic %d" % number)
        with mock.patch.object(stakeout, "MAX_TARGETS_PER_SET", 2):
            status, first = self.post()
            self.assertEqual(status, 200, first)
            self.assertEqual((first["targets"], first["remaining"]), (2, 1))
            status, second = self.post()
            self.assertEqual(status, 200, second)
            self.assertEqual((second["targets"], second["remaining"]), (1, 0))

    def test_legacy_frame_too_long_is_reported_before_writing(self):
        self.add_point("Synthetic A", "F" * 41)
        self.assert_error(self.post(), 400, "project_points_frame_invalid")
        self.assertEqual(self.overview()[1]["sets"], [])
