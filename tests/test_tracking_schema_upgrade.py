# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking schema upgrade contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX, FIX_E8
import json
import os
import copy
from unittest import mock
import support
from support import state
import tracking
import tracking_reference
import cfg
from pointstore import _compact

class TestTrackingSchemaUpgrade(TrackingFixture):
    def test_legacy_height_floats_follow_the_integer_means(self):
        # The sample floats differ from the means, so only a recomputation passes.
        low = dict(FIX_E8, geoid_sep_mm=40000, geoid_sep_m=40.0, altitude_ellipsoid_m=163.4)
        high = dict(FIX_E8, geoid_sep_mm=42000, geoid_sep_m=42.0, altitude_ellipsoid_m=165.4)
        averaged = tracking.average_fixes([low, high])
        self.assertEqual(averaged["geoid_sep_mm"], 41000)
        self.assertEqual(averaged["geoid_sep_m"], 41.0)
        self.assertEqual(averaged["altitude_ellipsoid_m"], 164.4)
        self.assertAlmostEqual(averaged["altitude_ellipsoid_m"], averaged["alt"] + 41.0, places=9)

    def test_legacy_height_floats_go_when_a_sample_has_no_separation(self):
        # Without a mean separation the floats would be the last sample's values.
        with_sep = dict(FIX_E8, geoid_sep_mm=40000, geoid_sep_m=40.0, altitude_ellipsoid_m=163.4)
        without = dict(FIX_E8, geoid_sep_mm=None, geoid_sep_m=None, altitude_ellipsoid_m=None)
        for order in ((with_sep, without), (without, with_sep)):
            averaged = tracking.average_fixes(list(order))
            for key in ("geoid_sep_mm", "geoid_sep_m", "altitude_ellipsoid_m"):
                self.assertNotIn(key, averaged, key)

    def test_legacy_points_keep_missing_antenna_height(self):
        result = self.tracker.restore_ndjson(self._with_integrity(self._schema4_backup_rows()).splitlines(keepends=True))
        self.assertEqual(result["legacy_values_skipped"], 0)
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.8}):   # must not be substituted
            features = json.loads("".join(self.tracker.iter_geojson()))["features"]
            rows = self.tracker.csv().splitlines()
        point = [f for f in features if f["id"] == "point-1"][0]["properties"]
        self.assertEqual(point["measurement"]["precision"], "legacy_float32")
        self.assertEqual(point["altitude_msl_m"], 100.0)
        for key in ("altitude_ellipsoid_m", "geoid_separation_m", "antenna_height_m", "ground_height_msl_m"):
            self.assertIsNone(point[key], key)
        self.assertEqual(point["height_reference"], "antenna_phase_centre_msl")
        line = [f for f in features if f["id"] == "l1"][0]["properties"]["measurements"]
        self.assertEqual([m["altitude_msl_m"] for m in line], [123.4, -2.5])
        for measurement in line:
            for key in ("altitude_ellipsoid_m", "geoid_separation_m", "antenna_height_m", "ground_height_msl_m"):
                self.assertIsNone(measurement[key], key)
        self.assertIn('"100.000","","","","","antenna_phase_centre_msl"', rows[1])
        self.assertNotIn("None", rows[1])
        self.assertIsNone(self.tracker.projects[0]["points"][0]["measurement"].get("antenna_height_mm"))

    def test_map_and_line_detail_expose_precision_and_the_legacy_count(self):
        rows = self._schema4_backup_rows()
        rows[2]["line"]["state"] = "recording"
        rows[-1]["active_line_id"] = "l1"
        result = self.tracker.restore_ndjson(self._with_integrity(rows).splitlines(keepends=True))
        self.assertEqual(result["legacy_values_skipped"], 0)
        self.tracker.add_vertex(dict(FIX, lon_e8=800004000))
        line_id = self.tracker.projects[0]["lines"][0]["id"]
        detail = self.tracker.line_detail(line_id)
        self.assertEqual([row["precision"] for row in detail["vertices"]],
                         ["legacy_float32", "legacy_float32", "e8"])
        self.assertEqual(detail["legacy_vertex_count"], 2)
        # The count covers the whole line, not the requested page.
        page = self.tracker.line_detail(line_id, 2, 1)
        self.assertEqual([row["precision"] for row in page["vertices"]], ["e8"])
        self.assertEqual(page["legacy_vertex_count"], 2)
        self.assertEqual(self.tracker.status()["active_project_lines"][0]["legacy_vertex_count"], 2)
        # The incremental append kept the cached summary consistent with a rescan.
        line = self.tracker.projects[0]["lines"][0]
        self.assertEqual(line["_summary"]["legacy_vertex_count"], 2)
        cached = dict(line["_summary"])
        line.pop("_summary")
        self.assertEqual(self.tracker._line_summary(line)["legacy_vertex_count"], 2)
        self.assertEqual(line["_summary"]["legacy_vertex_count"], cached["legacy_vertex_count"])
        # A summary written before the count existed is rebuilt, not trusted.
        line["_summary"].pop("legacy_vertex_count")
        self.assertEqual(self.tracker.line_detail(line_id)["legacy_vertex_count"], 2)
        self.assertEqual(line["_summary"]["legacy_vertex_count"], 2)
        line["_summary"].pop("legacy_vertex_count")
        self.tracker.add_vertex(dict(FIX, lon_e8=800006000))
        self.assertEqual(line["_summary"]["legacy_vertex_count"], 2)
        # An incremental legacy append is not possible (new points are e8), but the
        # map payloads carry the precision of the asset measurement.
        mapped = self.tracker.map_data()
        self.assertEqual(mapped["points"][0]["measurement"]["precision"], "legacy_float32")
        revision = mapped["revision"]
        self.tracker.add_asset("tap", "New", "", FIX, link_to_active_line=False)
        delta = self.tracker.map_data(since_revision=revision)
        self.assertEqual(delta["changes"][0]["point"]["measurement"]["precision"], "e8")
        self.tracker.add_vertex(dict(FIX, lon_e8=800008000))
        delta = self.tracker.map_data(since_revision=revision)
        self.assertEqual([item["op"] for item in delta["changes"]], ["asset", "vertex"])
        self.assertEqual(delta["changes"][1]["precision"], "e8")
        self.assertEqual(self.tracker.map_data()["points"][1]["measurement"]["precision"], "e8")

    def test_schema4_ndjson_restore_converts_and_tags(self):
        header = '{"kind": "survey_backup", "schema_version": 4, "record": "header", "profiles": []}\n'
        meas = json.dumps(self.LEGACY_MEASUREMENT)
        rows = header + ('{"record": "project", "project": {"id": "p1", "name": "Old", "description": "", "created_at": 1}}\n'
                         '{"record": "line", "project_id": "p1", "line": {"id": "l1", "name": "L", "state": "finished", "properties": {}}}\n'
                         '{"record": "vertex", "project_id": "p1", "line_id": "l1", "coordinate": [8.0, 50.0, 123.4], "measurement": ' + meas + '}\n'
                         '{"record": "footer", "active_project_id": null, "active_line_id": null, "auto_distance_m": 1.0}\n')
        rows_with_integrity = self._with_integrity(rows.splitlines(keepends=True))
        result = self.tracker.restore_ndjson(rows_with_integrity.splitlines(keepends=True))
        self.assertEqual(result, {"schema_version": 5, "projects": 1, "features": 1,
                                  "legacy_values_skipped": 0})
        line = self.tracker.projects[0]["lines"][0]
        self.assertEqual(list(line["coordinates"]), [[800000000, 5000000000, 123400]])
        self.assertEqual(line["measurements"][0]["precision"], "legacy_float32")
        self.assertEqual(self.tracker.backup()["schema_version"], 5)
        # The same rows through the payload parser give the same schema-5 data.
        payload = tracking_reference.parse_backup_ndjson(rows_with_integrity.splitlines(keepends=True))
        self.assertEqual(payload["schema_version"], 5)
        self.assertEqual(payload["projects"][0]["lines"][0]["coordinates"],
                         [[800000000, 5000000000, 123400]])
        self.assertEqual(payload["projects"][0]["lines"][0]["measurements"][0]["precision"],
                         "legacy_float32")

    def test_schema4_ndjson_backup_converts_vertices_assets_and_line_summary(self):
        text = self._with_integrity(self._schema4_backup_rows())
        result = self.tracker.restore_ndjson(text.splitlines(keepends=True))
        self.assertEqual((result["features"], result["legacy_values_skipped"]), (3, 0))
        project = self.tracker.projects[0]
        line = project["lines"][0]
        self.assertEqual(list(line["coordinates"]), [[800000000, 5000000000, 123400],
                                                     [800002000, 5000000000, -2500]])
        point = project["points"][0]
        self.assertEqual(point["coordinate"], [800001000, 5000000000, 100000])
        self.assertEqual(point["projected_coordinate"], [800001000, 5000000000, 100000])
        self.assertEqual(point["measurement"]["precision"], "legacy_float32")
        # The cached summary came from the former float model and is rebuilt.
        self.assertLess(self.tracker._line_summary(line)["length_m"], 2.0)
        backup = self.tracker.backup()
        self.assertEqual(backup["schema_version"], 5)
        tracking.validate_backup(backup)

    def test_schema4_json_backup_restore_upgrades_to_five(self):
        payload = {"kind": "survey_backup", "schema_version": 4, "profiles": [],
                   "projects": [{"id": "p1", "name": "Old", "description": "",
                                 "created_at": 1, "lines": [], "points": [
                                     dict(self._legacy_asset(), line_id=None,
                                          projected_coordinate=None, chainage_m=None,
                                          lateral_offset_m=None, side=None,
                                          coordinate=[8.0, 50.0, 100.0])]}],
                   "active_project_id": "p1", "active_line_id": None, "auto_distance_m": 1.0}
        result = self.tracker.restore(payload)
        self.assertEqual(result, {"schema_version": 5, "projects": 1, "features": 1,
                                  "legacy_values_skipped": 0})
        backup = self.tracker.backup()
        self.assertEqual(backup["schema_version"], 5)
        point = backup["projects"][0]["points"][0]
        self.assertEqual(point["coordinate"], [800000000, 5000000000, 100000])
        self.assertEqual(point["measurement"]["precision"], "legacy_float32")
        # Integers labelled as schema 5 are never converted again.
        self.assertEqual(tracking.upgrade_restore_backup(backup), backup)

    def test_legacy_profile_references_survive_the_upgrade(self):
        # Codex #2: V15.8.1 compact archives and backups carry the profile table
        # in the header and only a profile_id in each measurement.
        legacy_id = tracking._profile_id(self.LIMITS)
        profile = {"id": legacy_id, "version": 1, "limits": self.LIMITS}
        rows = self._schema4_backup_rows()
        rows[0]["profiles"] = [profile]
        for row in rows:
            measurement = (row.get("measurement") or (row.get("point") or {}).get("measurement"))
            if measurement is not None:
                measurement["profile_id"] = legacy_id
        # One measurement still carries inline limits (an older writer).
        rows[4]["measurement"]["quality"] = {"accepted": True, "reasons": [],
                                             "limits": {"max_hdop": 1.0}}
        rows[4]["measurement"].pop("profile_id")
        text = self._with_integrity(rows)
        payload = tracking_reference.parse_backup_ndjson(text.splitlines(keepends=True))
        ids = sorted(item["id"] for item in payload["profiles"])
        inline_id = tracking._profile_id({"max_hdop": 1.0})
        self.assertEqual(ids, sorted([legacy_id, inline_id]))
        line = payload["projects"][0]["lines"][0]
        self.assertEqual([m["profile_id"] for m in line["measurements"]],
                         [legacy_id, inline_id])
        self.assertEqual(payload["projects"][0]["points"][0]["measurement"]["profile_id"],
                         legacy_id)
        # The compact archive of the same rows reactivates with its profiles.
        compact = [dict(rows[0], encoding="compact-measurements-v1")]
        for row in rows[1:]:
            if row.get("record") == "vertex":
                row = ["v", row["project_id"], row["line_id"], row["coordinate"],
                       _compact(row["measurement"])]
            elif row.get("record") == "asset":
                row = ["a", row["project_id"], dict(
                    row["point"], measurement=_compact(row["point"]["measurement"]))]
            compact.append(row)
        archived = tracking_reference.parse_backup_ndjson(
            self._with_integrity(compact).splitlines(keepends=True))
        self.assertEqual(sorted(item["id"] for item in archived["profiles"]), ids)
        # A schema-4 JSON payload with profile references restores as well.
        legacy = {"kind": "survey_backup", "schema_version": 4, "profiles": [profile],
                  "projects": [{"id": "p1", "name": "Old", "description": "",
                                "created_at": 1, "lines": [], "points": [
                                    dict(self._legacy_asset(), line_id=None,
                                         projected_coordinate=None)]}],
                  "active_project_id": "p1", "active_line_id": None, "auto_distance_m": 1.0}
        legacy["projects"][0]["points"][0]["measurement"]["profile_id"] = legacy_id
        result = self.tracker.restore(copy.deepcopy(legacy))
        self.assertEqual(result["features"], 1)
        self.assertIn(legacy_id, self.tracker.profiles)
        self.assertEqual(self.tracker.backup()["projects"][0]["points"][0]["measurement"]
                         ["profile_id"], legacy_id)
        # A profile whose ID does not derive from its limits is not registered,
        # but unreferenced it does not stop the restore.
        foreign = copy.deepcopy(legacy)
        foreign["profiles"].append({"id": "profile-foreign", "version": 1,
                                    "limits": {"max_hdop": 9.0}})
        other = tracking.Tracker(os.path.join(self.tmp.name, "foreign"))
        self.assertEqual(other.restore(foreign)["features"], 1)
        self.assertNotIn("profile-foreign", other.profiles)
        # An unknown reference is still rejected.
        legacy["profiles"] = []
        with self.assertRaisesRegex(ValueError, "unknown profile"):
            tracking.Tracker(os.path.join(self.tmp.name, "unknown")).restore(legacy)

    def test_legacy_backup_with_some_features_converted_still_restores(self):
        # Only a restore that keeps nothing at all is refused.
        rows = self._schema4_backup_rows()
        rows[3]["coordinate"] = [8.0, 95.0, 123.4]
        with support.patch_module_global("tracking", "log"):
            result = self.tracker.restore_ndjson(
                self._with_integrity(rows).splitlines(keepends=True))
        self.assertEqual(result["features"], 2)
        # A legacy backup without any feature restores as an empty survey.
        empty = [rows[0], rows[1], rows[-1]]
        result = tracking.Tracker(os.path.join(self.tmp.name, "empty")).restore_ndjson(
            self._with_integrity(empty).splitlines(keepends=True))
        self.assertEqual((result["projects"], result["features"]), (1, 0))

    def test_schema4_archive_can_be_verified_and_reactivated(self):
        self._write_schema4_archive()
        verified = self.tracker.verify_archive("archive-legacy")
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["point_count"], 3)
        project = self.tracker.reactivate_archive("archive-legacy")
        self.assertEqual(project["id"], "p1")
        line = project["lines"][0]
        self.assertEqual(list(line["coordinates"]), [[800000000, 5000000000, 123400],
                                                     [800002000, 5000000000, -2500]])
        self.assertEqual([m["precision"] for m in line["measurements"]],
                         ["legacy_float32"] * 2)
        point = project["points"][0]
        self.assertEqual(point["coordinate"], [800001000, 5000000000, 100000])
        self.assertEqual(point["projected_coordinate"], [800001000, 5000000000, 100000])
        self.assertEqual(point["measurement"]["precision"], "legacy_float32")
        self.assertEqual(self.tracker.backup()["schema_version"], 5)
        reloaded = tracking.Tracker(self.path)
        self.assertEqual(reloaded.backup(), self.tracker.backup())

    def test_schema4_line_started_with_embedded_legacy_vertices_is_converted(self):
        events = self._legacy_events(4)[:2]
        embedded = events[1]["line"]
        embedded["coordinates"] = [[8.0, 50.0, 100.0], [8.00002, 50.0, -2.5]]
        embedded["measurements"] = [
            dict(self._legacy_events(4)[2]["measurement"], record_order=2),
            dict(self._legacy_events(4)[2]["measurement"], record_order=3,
                 precision="legacy_float32")]
        embedded["_summary"] = {"vertex_count": 2, "length_m": 999.0}
        events[1]["order"] = 4
        self._legacy_journal(events)
        recovered = tracking.Tracker(self.path)
        line = recovered.projects[0]["lines"][0]
        self.assertEqual(list(line["coordinates"]), [[800000000, 5000000000, 100000],
                                                     [800002000, 5000000000, -2500]])
        self.assertEqual([m["precision"] for m in line["measurements"]],
                         ["legacy_float32", "legacy_float32"])
        self.assertAlmostEqual(recovered._line_summary(line)["length_m"],
                               recovered._line_length(line), places=3)
        self.assertLess(recovered._line_summary(line)["length_m"], 999.0)

    def test_legacy_asset_with_an_extrapolated_projection_is_kept_from_the_journal(self):
        events = self._legacy_events(4)[:2]
        point = {"id": "point-far", "object_type": "valve", "name": "V-far", "note": "",
                 "line_id": "l", "chainage_m": 1300.5, "lateral_offset_m": 0.25,
                 "side": "left", "coordinate": [8.0, 50.0, 100.0],
                 "projected_coordinate": [8.0, 50.0, 120100.0],
                 "measurement": dict(self._legacy_events(4)[2]["measurement"],
                                     source="asset")}
        events.append({"event": "asset_added", "order": 3, "schema_version": 4,
                       "project_id": "p", "point": point})
        self._legacy_journal(events)
        state.app.stats["legacy_conversion_errors"] = 0
        with support.patch_module_global("tracking", "log") as log:
            recovered = tracking.Tracker(self.path)
        kept = recovered.projects[0]["points"][0]
        self.assertEqual(kept["id"], "point-far")
        self.assertIsNone(kept["projected_coordinate"])
        self.assertEqual(kept["coordinate"], [800000000, 5000000000, 100000])
        self.assertEqual((kept["chainage_m"], kept["lateral_offset_m"], kept["side"]),
                         (1300.5, 0.25, "left"))
        self.assertEqual(kept["measurement"]["precision"], "legacy_float32")
        self.assertEqual(state.app.stats["legacy_conversion_errors"], 1)
        errors = [c.args[2] for c in log.call_args_list if c.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertIn("point point-far", errors[0])
        self.assertIn("projected_coordinate", errors[0])
        self.assertNotIn("120100", errors[0])
        self.assertFalse(os.path.exists(self.path + ".segment-000001.jsonl.corrupt"))

    def test_legacy_index_is_accepted_and_rewritten(self):
        self.tracker.create_project("Index")
        self.tracker._write_index()  # #41 D1: published by compaction or load only
        with open(self.tracker.index_path, encoding="utf-8") as source:
            index = json.load(source)
        index["schema_version"] = 4
        with open(self.tracker.index_path, "w", encoding="utf-8") as target:
            json.dump(index, target)
        older = dict(index, schema_version=5, active_segment=99)
        with open(self.tracker.index_path + ".previous", "w", encoding="utf-8") as target:
            json.dump(older, target)
        # The schema-4 index is the valid current one: the stale previous copy goes
        # instead of replacing it.
        with mock.patch.object(tracking.Tracker, "_write_index"):
            recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.projects[0]["name"], "Index")
        self.assertFalse(os.path.exists(self.tracker.index_path + ".previous"))
        with open(self.tracker.index_path, encoding="utf-8") as source:
            self.assertEqual(json.load(source), index)
        # A normal boot rewrites the stale index with the current schema.
        recovered = tracking.Tracker(self.path)
        with open(self.tracker.index_path, encoding="utf-8") as source:
            self.assertEqual(json.load(source)["schema_version"], 5)

    def test_schema_two_rotates_bounded_segments_and_replays_5000_features(self):
        measurement = self.tracker._measurement(FIX)
        measurement["source"] = "automatic"
        coordinates, measurements = [], []
        for index in range(5000):
            coordinates.append([800000000 + index * 100, 5000000000, 123400])
            item = copy.deepcopy(measurement)
            item["recorded_at"] = index + 1
            item["record_order"] = index + 1
            measurements.append(item)
        payload = {"schema_version": tracking.SCHEMA_VERSION,
                   "kind": "survey_backup", "active_project_id": "p",
                   "active_line_id": None, "auto_distance_m": 1,
                   "projects": [{"id": "p", "name": "Load", "description": "",
                       "created_at": 1, "points": [], "lines": [{"id": "l",
                           "name": "Load", "state": "finished", "created_at": 1,
                           "finished_at": 5001, "coordinates": coordinates,
                           "measurements": measurements, "properties": {}}]}]}
        self.tracker.restore(payload)
        segments = self.tracker._segment_files()
        self.assertEqual(len(segments), 1)
        self.assertGreater(len(self.tracker.point_store.segments), 1)
        self.assertTrue(all(os.stat(path).st_size <= tracking.SEGMENT_MAX_BYTES
                            for _number, path in segments))
        replayed = tracking.Tracker(self.path)
        self.assertEqual(replayed.feature_count(), 5000)
        self.assertEqual(replayed.backup()["schema_version"], 5)
