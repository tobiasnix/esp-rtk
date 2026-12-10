# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking restore validation contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX
import asyncio
import json
import os
import copy
import support
from support import state
import tracking
import tracking_reference

class TestTrackingRestoreValidation(TrackingFixture):
    def test_schema5_coordinate_validation_names_the_component(self):
        tracking._validate_coordinate([800000000, 5000000000, 123400])
        for limit in ([18000000000, 9000000000, 100000000], [-18000000000, -9000000000, -20000000]):
            tracking._validate_coordinate(limit)
        for bad, text in (([8.0, 50.0, 123.4], r"coordinate\[0\]"), ([800000000, True, 1], r"coordinate\[1\]"),
                          ([18000000001, 0, 0], r"coordinate\[0\]"), ([0, 0, 100000001], r"coordinate\[2\]"),
                          ([0, -9000000001, 0], r"coordinate\[1\]"), ([0, 0, -20000001], r"coordinate\[2\]"),
                          ([0, 0, 1.5], r"coordinate\[2\]"), ([0, 0], "coordinate"), (None, "coordinate")):
            with self.assertRaisesRegex(ValueError, text):
                tracking._validate_coordinate(bad)
        with self.assertRaisesRegex(ValueError, r"projected_coordinate\[1\]"):
            tracking._validate_coordinate([0, 0.5, 0], "projected_coordinate")
        tracking._validate_legacy_coordinate([8.0, 50.0, 123.4])
        for bad in ([8.0, 95.0, 1.0], [181, 50, 1], [8, 50], [8.0, 50.0, float("nan")], [8, 50, True]):
            with self.assertRaises(ValueError):
                tracking._validate_legacy_coordinate(bad)

    def test_private_backup_schemas_are_rejected_without_changing_the_survey(self):
        self.tracker.create_project("Keep")
        self.tracker.start_line("Keep line", 0, fix=FIX)
        before = self.tracker.backup()
        rows = list(self.tracker.iter_backup_ndjson())
        self.tracker._sync_journal(close=True)
        self.tracker.point_store.close()

        def files():
            result = {}
            for directory, _dirs, names in os.walk(self.tmp.name):
                for name in names:
                    path = os.path.join(directory, name)
                    with open(path, "rb") as source:
                        result[os.path.relpath(path, self.tmp.name)] = source.read()
            return result

        saved = files()
        for schema in (1, 2, 3):
            with self.subTest(schema=schema):
                payload = copy.deepcopy(before)
                payload["schema_version"] = schema
                for restore in (self.tracker.restore,
                                lambda value: asyncio.run(self.tracker.restore_async(value))):
                    with self.assertRaises(ValueError):
                        restore(copy.deepcopy(payload))
                    self.assertEqual(self.tracker.backup(), before)
                    self.assertEqual(files(), saved)
                old_rows = [json.dumps(dict(json.loads(rows[0]), schema_version=schema)) + "\n"] + rows[1:]
                for restore in (self.tracker.restore_ndjson,
                                lambda value: asyncio.run(self.tracker.restore_ndjson_async(value))):
                    with self.assertRaises(ValueError):
                        restore(iter(old_rows))
                    self.assertEqual(self.tracker.backup(), before)
                    self.assertEqual(files(), saved)

    def test_restore_refuses_a_timestamp_that_is_not_a_bounded_integer(self):
        self.tracker.create_project("Time")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        for bad in (841057764.0, True, -1, 2 ** 40, "841057764"):
            with self.subTest(bad=bad):
                payload = self.tracker.backup()
                payload["projects"][0]["points"][0]["measurement"]["recorded_at"] = bad
                other = tracking.Tracker(os.path.join(self.tmp.name, "bad.jsonl"))
                with self.assertRaisesRegex(ValueError, "recorded_at"):
                    other.restore(payload)
                rows = [json.loads(line) for line in self.tracker.iter_backup_ndjson()]
                for row in rows:
                    if row.get("record") == "asset":
                        row["point"]["measurement"]["recorded_at"] = bad
                with self.assertRaisesRegex(ValueError, "recorded_at"):
                    other.restore_ndjson(self._with_integrity(
                        [r for r in rows if r.get("record") != "integrity"]).splitlines(keepends=True))
        payload = self.tracker.backup()
        payload["projects"][0]["points"][0]["measurement"]["recorded_at"] = 2 ** 40 - 1
        tracking.Tracker(os.path.join(self.tmp.name, "edge.jsonl")).restore(payload)

    def test_schema5_measurement_without_precision_is_rejected(self):
        # W4: every stored measurement is e8 or legacy_float32; a schema-5 input
        # without the tag (edited or third-party file) is not stored untagged.
        rows = [json.loads(raw) for raw in self._schema5_survey_rows()][:-1]
        for row in rows:
            measurement = row.get("measurement") or (row.get("point") or {}).get("measurement")
            if measurement is not None and row.get("record") == "asset":
                measurement.pop("precision")
        untagged_asset = self._with_integrity(rows).splitlines(keepends=True)
        rows = [json.loads(raw) for raw in self._schema5_survey_rows()][:-1]
        next(row for row in rows if row.get("record") == "vertex")["measurement"].pop("precision")
        untagged_vertex = self._with_integrity(rows).splitlines(keepends=True)
        self.tracker.create_project("Existing")
        before = self.tracker.backup()
        for lines in (untagged_asset, untagged_vertex):
            with self.assertRaisesRegex(ValueError, "precision is required"):
                tracking_reference.parse_backup_ndjson(lines)
            with self.assertRaisesRegex(ValueError, "precision is required"):
                self.tracker.restore_ndjson(lines)
            self.assertEqual(self.tracker.backup(), before)
        payload = tracking_reference.parse_backup_ndjson(self._schema5_survey_rows())
        payload["projects"][0]["points"][0]["measurement"].pop("precision")
        with self.assertRaisesRegex(ValueError, "precision is required"):
            self.tracker.restore(payload)
        self.assertEqual(self.tracker.backup(), before)
        # Legacy inputs are still tagged on the way in.
        result = self.tracker.restore_ndjson(
            self._with_integrity(self._schema4_backup_rows()).splitlines(keepends=True))
        self.assertEqual(result["features"], 3)

    def test_corrupted_schema4_backup_is_rejected_by_both_parsers(self):
        text = self._with_integrity(self._schema4_backup_rows())
        self.assertIn("[8.0, 50.0, 123.4]", text)
        corrupted = text.replace("[8.0, 50.0, 123.4]", "[8.0, 50.0, 123.5]", 1)
        with self.assertRaisesRegex(ValueError, "integrity"):
            tracking_reference.parse_backup_ndjson(corrupted.splitlines(keepends=True))
        self.tracker.create_project("Existing")
        before = self.tracker.backup()
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.tracker.restore_ndjson(corrupted.splitlines(keepends=True))
        self.assertEqual(self.tracker.backup(), before)
        # A schema-4 backup without its integrity record is rejected as well.
        missing = text.splitlines(keepends=True)[:-1]
        with self.assertRaisesRegex(ValueError, "integrity"):
            tracking_reference.parse_backup_ndjson(missing)
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.tracker.restore_ndjson(missing)
        self.assertEqual(self.tracker.backup(), before)

    def test_schema5_backup_relabelled_as_legacy_is_refused_by_every_restore(self):
        import asyncio
        # A header tampered down from 5 to 4 must not slip past the
        # integrity check, and a legacy restore that converts no feature at all
        # must not replace the store with an empty survey.
        lines = self._schema5_survey_rows()
        header = json.loads(lines[0])
        self.assertEqual(header["schema_version"], 5)
        tampered = [json.dumps(dict(header, schema_version=4)) + "\n"] + lines[1:]
        log = self.enterContext(support.patch_module_global("tracking", "log"))
        self.tracker.create_project("Existing")
        before = self.tracker.backup()
        # The original integrity record is still attached: it must be checked.
        with self.assertRaisesRegex(ValueError, "integrity"):
            tracking_reference.parse_backup_ndjson(tampered)
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.tracker.restore_ndjson(tampered)
        self.assertEqual(self.tracker.backup(), before)
        # A valid schema-4 export still identifies exact integers through the
        # precision tags (see _relabelled_exact): nothing is lost.
        stripped = self._with_integrity([json.loads(raw) for raw in tampered[:-1]]).splitlines(keepends=True)
        relabelled = tracking.Tracker(os.path.join(self.tmp.name, "relabelled"))
        self.assertEqual(relabelled.restore_ndjson(stripped)["features"], 3)
        self.assertEqual(relabelled.backup()["projects"],
                         tracking_reference.parse_backup_ndjson(lines)["projects"])
        # Untagged, every e8 integer fails the degree rule: refused, not emptied.
        stripped = [raw.replace('"precision": "e8", ', "").replace(', "precision": "e8"', "")
                    for raw in stripped]
        stripped = self._with_integrity([json.loads(raw) for raw in stripped[:-1]]).splitlines(keepends=True)
        self.assertNotIn('"precision"', "".join(stripped))
        with self.assertRaisesRegex(ValueError, "No coordinate .* could be converted"):
            tracking_reference.parse_backup_ndjson(stripped)
        with self.assertRaisesRegex(ValueError, "No coordinate .* could be converted"):
            self.tracker.restore_ndjson(stripped)
        self.assertEqual(self.tracker.backup(), before)
        # The JSON restore path (the browser converts NDJSON to a payload and
        # drops the integrity record) refuses it the same way.
        payload = tracking_reference.parse_backup_ndjson(lines)
        payload["schema_version"] = 4
        for project in payload["projects"]:
            for line in project["lines"]:
                for measurement in line["measurements"]:
                    measurement.pop("precision")
            for point in project["points"]:
                point["measurement"].pop("precision")
        with self.assertRaisesRegex(ValueError, "No coordinate .* could be converted"):
            self.tracker.restore(json.loads(json.dumps(payload)))
        self.assertEqual(self.tracker.backup(), before)
        with self.assertRaisesRegex(ValueError, "No coordinate .* could be converted"):
            asyncio.run(self.tracker.restore_async(json.loads(json.dumps(payload))))
        self.assertEqual(self.tracker.backup(), before)
        self.assertTrue(any(call.args[0] == "ERROR" for call in log.call_args_list))

    def test_invalid_legacy_vertex_in_a_backup_skips_only_that_vertex(self):
        rows = self._schema4_backup_rows()
        rows[3]["coordinate"] = [8.0, 95.0, 123.4]
        state.app.stats["legacy_conversion_errors"] = 0
        with support.patch_module_global("tracking", "log"):
            result = self.tracker.restore_ndjson(
                self._with_integrity(rows).splitlines(keepends=True))
        self.assertEqual((result["features"], result["legacy_values_skipped"]), (2, 1))
        line = self.tracker.projects[0]["lines"][0]
        self.assertEqual(list(line["coordinates"]), [[800002000, 5000000000, -2500]])
        self.assertEqual(line["measurements"][0]["recorded_at"], 4)
        # A schema-5 backup gets no such allowance: one float rejects it.
        current = self._with_integrity(
            [dict(rows[0], schema_version=5)] + rows[1:3] + [dict(rows[4])] + rows[6:])
        with self.assertRaisesRegex(ValueError, r"coordinate\[0\]"):
            tracking.Tracker(os.path.join(self.tmp.name, "strict")).restore_ndjson(
                current.splitlines(keepends=True))

    def test_restore_rejects_nested_invalid_or_inconsistent_data(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        for mutate in (
                lambda data: data["projects"][0]["lines"][0]["coordinates"].append([8, 95]),
                lambda data: data["projects"][0]["lines"][0]["coordinates"].append(
                    [800000000, 9500000000, 123400]),
                lambda data: data["projects"][0]["lines"][0]["coordinates"].append([8.0, 50.0, 123.4]),
                lambda data: data["projects"][0]["lines"][0].update(state="invalid"),
                lambda data: data.update(active_project_id="unknown")):
            backup = json.loads(json.dumps(self.tracker.backup()))
            mutate(backup)
            with self.assertRaises(ValueError):
                tracking.Tracker(os.path.join(self.tmp.name, "target.jsonl")).restore(backup)

    def test_backup_rejects_invalid_schema5_measurement_fields(self):
        self.tracker.create_project("Fields")
        self.tracker.add_asset("tap", "T", "", FIX)
        valid = json.loads(json.dumps(self.tracker.backup()))
        tracking.validate_backup(valid)
        for key, bad in (("precision", "float64"), ("precision", None), ("geoid_sep_mm", 1.5),
                         ("geoid_sep_mm", True), ("alt_ellipsoid_mm", 1.5), ("antenna_height_mm", 1.5),
                         ("antenna_height_mm", "1800"), ("reference_frame", "x" * 81),
                         ("reference_frame_epoch", "x" * 81), ("ntrip_mount", "x" * 81), ("ntrip_mount", 5)):
            backup = json.loads(json.dumps(valid))
            backup["projects"][0]["points"][0]["measurement"][key] = bad
            with self.assertRaisesRegex(ValueError, key):
                tracking.validate_backup(backup)
        for key, good in (("precision", "legacy_float32"), ("geoid_sep_mm", None), ("alt_ellipsoid_mm", -5),
                          ("antenna_height_mm", 1800), ("reference_frame", "x" * 80),
                          ("reference_frame_epoch", None), ("ntrip_mount", "MOUNT1")):
            backup = json.loads(json.dumps(valid))
            backup["projects"][0]["points"][0]["measurement"][key] = good
            tracking.validate_backup(backup)

    def test_invalid_legacy_vertex_is_skipped_and_broken_lines_quarantined(self):
        events = self._legacy_events(4)
        corrupt = copy.deepcopy(events[2])
        corrupt["coordinate"] = [8.0, 95.0, 123.4]
        valid = copy.deepcopy(events[2])
        valid["order"] = 4
        valid["coordinate"] = [8.00002, 50.0, 123.4]
        valid["measurement"]["recorded_at"] = 4
        events[2] = corrupt
        events.append(valid)
        self._legacy_journal(events)
        segment = self.path + ".segment-000001.jsonl"
        with open(segment, "a", encoding="utf-8") as target:
            target.write('{"schema_version":4,"event":"line_paused"\n')
        state.app.stats["legacy_conversion_errors"] = 0
        with support.patch_module_global("tracking", "log") as log:
            recovered = tracking.Tracker(self.path)
        self.assertEqual(recovered.projects[0]["name"], "Legacy")
        line = recovered.projects[0]["lines"][0]
        # Only the vertex with the invalid value is left out.
        self.assertEqual(list(line["coordinates"]), [[800002000, 5000000000, 123400]])
        self.assertEqual(line["measurements"][0]["record_order"], 4)
        self.assertEqual(state.app.stats["legacy_conversion_errors"], 1)
        errors = [c.args for c in log.call_args_list if c.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][1], "TRACK")
        self.assertIn("line l vertex 3", errors[0][2])
        self.assertNotIn("95", errors[0][2])
        # Broken JSON still takes the malformed-line path; every parseable event
        # stays in the rewritten segment as its original schema-4 text.
        self.assertTrue(os.path.exists(segment + ".corrupt"))
        with open(segment, encoding="utf-8") as source:
            kept = [json.loads(raw) for raw in source if raw.strip()]
        self.assertEqual([(e["order"], e["schema_version"]) for e in kept],
                         [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertEqual(kept[2]["coordinate"], [8.0, 95.0, 123.4])
        recovered._sync_journal(close=True); recovered.point_store.close()
        again = tracking.Tracker(self.path)
        self.assertEqual(list(again.projects[0]["lines"][0]["coordinates"]),
                         [[800002000, 5000000000, 123400]])
