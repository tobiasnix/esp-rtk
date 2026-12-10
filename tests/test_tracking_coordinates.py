# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking coordinates contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX
import json
import os
import struct
from unittest import mock
import support
from support import state
import gnss
import tracking
import tracking_reference
import cfg

class TestTrackingCoordinates(TrackingFixture):
    def test_line_features_summarise_their_frames(self):
        self.tracker.create_project("Lines")
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.start_line("L", 1, fix=FIX)
            self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        line = json.loads("".join(self.tracker.iter_geojson()))["features"][0]["properties"]
        self.assertEqual(line["reference_frame"], "ETRS89 (synthetic)")
        self.assertEqual(line["reference_frames"], {"ETRS89 (synthetic)": 2})
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            self.tracker.add_vertex(dict(FIX, lon_e8=800004000, qual=2, fix_status_text="DGPS"))
        line = json.loads("".join(self.tracker.iter_geojson()))["features"][0]["properties"]
        self.assertEqual(line["reference_frame"], "mixed")
        self.assertEqual(line["reference_frames"], {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1})
        self.assertEqual(tracking_reference.geojson(self.tracker)["features"][0]["properties"]["reference_frames"],
                         line["reference_frames"])

    def test_line_frame_is_unknown_without_a_configured_frame_and_empty_without_vertices(self):
        self.tracker.create_project("Unknown")
        self.tracker.start_line("L", 1, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.tracker.set_line_state("finish")
        self.tracker.start_line("Empty", 0)
        lines = [f["properties"] for f in json.loads("".join(self.tracker.iter_geojson()))["features"]]
        self.assertEqual(lines[0]["reference_frame"], "unknown")
        self.assertEqual(lines[0]["reference_frames"], {"unknown": 2})
        self.assertEqual(lines[1]["reference_frame"], "unknown")
        self.assertEqual(lines[1]["reference_frames"], {})

    def test_changing_the_frame_does_not_rewrite_stored_points(self):
        self.tracker.create_project("Frames")
        self.tracker.add_asset("tap", "Before", "", FIX, link_to_active_line=False)       # frame unconfigured -> None
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.add_asset("tap", "After", "", FIX, link_to_active_line=False)
            frames = [f["properties"]["reference_frame"] for f in json.loads("".join(self.tracker.iter_geojson()))["features"]]
        self.assertEqual(frames, ["unknown", "ETRS89 (synthetic)"])

    def test_project_frame_tally_and_mixing_flag(self):
        self.tracker.create_project("Mixed")
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.start_line("L", 1, fix=FIX)
            self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        self.assertFalse(self.tracker.status()["projects"][0]["mixed_frames"])
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            self.tracker.add_asset("tap", "S", "", dict(FIX, qual=2, fix_status_text="DGPS"), link_to_active_line=False)
        project = self.tracker.status()["projects"][0]
        self.assertEqual(project["frames"], {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1})
        self.assertTrue(project["mixed_frames"])
        line = self.tracker.projects[0]["lines"][0]
        line.pop("_summary", None)                       # a stale summary is rebuilt with the tally
        for _ in self.tracker._iter_line_summary(line): pass
        self.assertEqual(line["_summary"]["frames"], {"ETRS89 (synthetic)": 2})
        self.assertEqual(self.tracker.live_status()["active_project"]["frames"], project["frames"])

    def test_unconfigured_frame_counts_as_unknown(self):
        self.tracker.create_project("Unknown")
        self.tracker.add_asset("tap", "U", "", FIX, link_to_active_line=False)
        project = self.tracker.status()["projects"][0]
        self.assertEqual(project["frames"], {"unknown": 1})
        self.assertFalse(project["mixed_frames"]); self.assertTrue(project["unknown_frames"])

    def test_summary_without_frames_is_rebuilt_on_the_next_vertex_not_double_counted(self):
        self._frame_project()
        line = self.tracker.projects[0]["lines"][0]
        line["_summary"].pop("frames")                               # written before this change
        self.tracker.add_vertex(dict(FIX, lon_e8=800006000))
        self.assertEqual(line["_summary"]["frames"], {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1,
                                                      "unknown": 1})
        self.assertEqual(line["_summary"]["vertex_count"], 4)
        self.assertEqual(self.tracker.status()["projects"][0]["frames"],
                         {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1, "unknown": 2})

    def test_gga_parser_height_reaches_recorded_coordinate(self):
        sentence = ("$GNGGA,123519.00,5000.0000,N,00800.0000,E,4,20,0.6,"
                    "123.456,M,46.9,M,0.5,0054*00")
        fix = gnss.GNSSHandler.parse_gga(object(), sentence)
        fix["receiver_accuracy"] = FIX["receiver_accuracy"]
        self.tracker.create_project("Parser integration")
        self.tracker.start_line("Height", 0, fix=fix)
        coordinate = self.tracker.map_data()["lines"][0]["coordinates"][0]
        self.assertEqual(coordinate, [800000000, 5000000000, 123456])

    def test_coordinate_is_the_exact_integer_triple(self):
        self.assertEqual(self.tracker._coordinate(FIX), [800000000, 5000000000, 123400])
        with self.assertRaisesRegex(ValueError, "exact position"):
            self.tracker._coordinate(dict(FIX, lat_e8=None))
        with self.assertRaisesRegex(ValueError, "exact position"):
            self.tracker._coordinate({"lat": 50.0, "lon": 8.0, "alt": 1.0})
        for bad in (dict(FIX, lat_e8=50.0), dict(FIX, lon_e8=True), dict(FIX, alt_mm=100000001),
                    dict(FIX, lat_e8=9000000001)):
            with self.assertRaisesRegex(ValueError, r"coordinate\["):
                self.tracker._coordinate(bad)
        self.tracker.create_project("Assets")
        # The gate rejects before _coordinate runs, so the user sees the gate reason.
        with self.assertRaisesRegex(ValueError, "no_position"):
            self.tracker.add_asset("tap", "T", "", dict(FIX, lat_e8=50.0), link_to_active_line=False)
        # A start position without exact fields must not leave an empty line behind.
        with self.assertRaisesRegex(ValueError, "no_position"):
            self.tracker.start_line("Bad start", 1, fix=dict(FIX, lon_e8=None))
        with self.assertRaisesRegex(ValueError, "altitude_required"):
            self.tracker.start_line("Bad start", 1, fix=dict(FIX, alt_mm=123400.0))
        self.assertEqual(self.tracker.projects[0]["lines"], [])
        # Every writer is gated and goes through _coordinate, so none stores a lossy position.
        self.tracker.start_line("Line", 1)
        with self.assertRaisesRegex(ValueError, "no_position"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800002000.0))
        self.assertFalse(self.tracker.on_fix(dict(FIX, utc="1", lon_e8=800002000.5)))
        self.assertFalse(self.tracker.enqueue_fix(dict(FIX, utc="2", lat_e8=True)))
        self.assertEqual(self.tracker.feature_count(), 0)

    def test_reference_frame_and_mount_follow_quality_and_stream_state(self):
        self.assertEqual(tracking._reference_frame(dict(FIX, qual=2)), "WGS84/ITRF")
        self.assertEqual(tracking._reference_frame(dict(FIX, qual=1)), "WGS84/ITRF")
        self.assertIsNone(tracking._reference_frame(dict(FIX, qual=0)))
        self.assertIsNone(tracking._reference_frame(dict(FIX, qual=4)))  # unconfigured
        self.assertIsNone(tracking._reference_frame_epoch(dict(FIX, qual=4)))
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": "2010.0"}):
            for qual in (4, 5):
                self.assertEqual(tracking._reference_frame(dict(FIX, qual=qual)), "ETRS89 (synthetic)")
                self.assertEqual(tracking._reference_frame_epoch(dict(FIX, qual=qual)), "2010.0")
            self.assertEqual(tracking._reference_frame(dict(FIX, qual=2)), "WGS84/ITRF")
            for qual in (0, 1, 2):
                self.assertIsNone(tracking._reference_frame_epoch(dict(FIX, qual=qual)))
        with mock.patch.dict(state.app.stats, {"ntrip_state": "backoff", "ntrip_endpoint": "primary"}), \
                mock.patch.dict(cfg.CONFIG, {"ntrip_mount": "PRIMARY1"}):
            self.assertIsNone(tracking._ntrip_mount())
        with mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "primary"}), \
                mock.patch.dict(cfg.CONFIG, {"ntrip_mount": "PRIMARY1", "ntrip_fallback_mount": "FALLBACK1"}):
            self.assertEqual(tracking._ntrip_mount(), "PRIMARY1")
        with mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "fallback"}), \
                mock.patch.dict(cfg.CONFIG, {"ntrip_mount": "PRIMARY1", "ntrip_fallback_mount": "FALLBACK1"}):
            self.assertEqual(tracking._ntrip_mount(), "FALLBACK1")
        with mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "fallback"}), \
                mock.patch.dict(cfg.CONFIG, {"ntrip_fallback_mount": ""}):
            self.assertIsNone(tracking._ntrip_mount())

    def test_auto_distance_suppresses_close_points(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 10, fix=FIX)
        self.assertFalse(self.tracker.on_fix(dict(FIX, lon=8.000001, lon_e8=800000100)))
        self.assertEqual(self.tracker.status()["active_line"]["vertex_count"], 1)

    def test_route_skips_fix_without_complete_coordinate(self):
        self.tracker.create_project("Route")
        self.tracker.start_line("Drive", 1, recording_mode="route")
        self.assertFalse(self.tracker.enqueue_fix(dict(FIX, alt=None, alt_mm=None, utc="1")))
        self.assertEqual(self.tracker.feature_count(), 0)

    def test_field_setup_frame_text_is_stripped_but_not_case_folded(self):
        clean, error = tracking.validate_field_setup(
            {"reference_frame": " ETRS89 ", "reference_frame_epoch": "  2010.0 "})
        self.assertIsNone(error)
        self.assertEqual(clean, {"reference_frame": "ETRS89", "reference_frame_epoch": "2010.0"})
        self.assertEqual(tracking.validate_field_setup({"reference_frame": "etrs89"})[0], {"reference_frame": "etrs89"})
        self.assertEqual(tracking.validate_field_setup({"reference_frame": "   "})[0], {"reference_frame": ""})

    def test_stamped_frame_variants_tally_as_one_key(self):
        self.tracker.create_project("Spaces")
        self.tracker.start_line("L", 1, fix=FIX)
        for text in (" ETRS89", "ETRS89 ", "ETRS89"):
            with mock.patch.dict(cfg.CONFIG, {"reference_frame": text, "reference_frame_epoch": " 2010.0"}):
                self.tracker.add_vertex(dict(FIX, lon_e8=FIX["lon_e8"] + 2000))
        project = self.tracker.status()["projects"][0]
        self.assertEqual(project["frames"].get("ETRS89"), 3)
        self.assertFalse(any(key not in ("ETRS89", "unknown") for key in project["frames"]), project["frames"])
        epochs = {m["reference_frame_epoch"] for m in self.tracker.projects[0]["lines"][0]["measurements"]}
        self.assertEqual(epochs - {None}, {"2010.0"})
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "  ", "reference_frame_epoch": " "}):
            fix = dict(FIX)
            self.assertIsNone(tracking._reference_frame(fix))
            self.assertIsNone(tracking._reference_frame_epoch(fix))

    def test_projection_on_integer_coordinates(self):
        line = [[800000000, 5000000000, 100000], [800100000, 5000000000, 100000]]
        relation = tracking.project_to_line(line, [800050000, 5000001000, 100000])
        self.assertAlmostEqual(relation["chainage_m"], 35.85, delta=0.05)
        self.assertAlmostEqual(abs(relation["lateral_offset_m"]), 1.112, delta=0.005)
        self.assertEqual(relation["side"], "left")
        self.assertEqual(relation["projected_coordinate"], [800050000, 5000000000, 100000])
        for value in relation["projected_coordinate"]:
            self.assertIs(type(value), int)

    def test_projection_interpolates_the_altitude_in_millimetres(self):
        line = [[800000000, 5000000000, 100000], [800100000, 5000000000, 100999]]
        relation = tracking.project_to_line(line, [800050000, 5000001000, 0])
        self.assertEqual(relation["projected_coordinate"], [800050000, 5000000000, 100500])
        self.assertIs(type(relation["projected_coordinate"][2]), int)

    def test_projection_of_a_single_coordinate_and_an_empty_line(self):
        self.assertIsNone(tracking.project_to_line([], [800000000, 5000000000, 0]))
        relation = tracking.project_to_line([[800000000, 5000000000, 0]],
                                            [800004000, 5000000000, 7000])
        self.assertAlmostEqual(relation["chainage_m"], 2.868, delta=0.005)
        self.assertEqual(relation["side"], "on_line")
        self.assertEqual(relation["projected_coordinate"], [800004000, 5000000000, 7000])

    def test_vertex_chainage_equals_the_distance_prefix_sum(self):
        path = os.path.join(os.path.dirname(__file__), "fixtures", "stakeout_geometry_vectors.json")
        with open(path, encoding="utf-8") as handle:
            vertices = json.load(handle)["line_1km"]["vertices"]
        prefix = 0.0
        for index, vertex in enumerate(vertices):
            if index:
                prefix += tracking._distance_m(vertices[index - 1], vertex)
            relation = tracking.project_to_line(vertices, vertex)
            self.assertAlmostEqual(relation["chainage_m"], prefix, delta=0.001)
            self.assertAlmostEqual(relation["lateral_offset_m"], 0.0, delta=0.001)
            self.assertEqual(relation["projected_coordinate"], list(vertex))

    def test_distance_no_longer_uses_the_sphere(self):
        # 0.001 degrees of latitude at 50 N: sphere 111.19 m, ellipsoid 111.23 m.
        self.assertAlmostEqual(tracking._distance_m([800000000, 5000000000, 0],
                                                    [800000000, 5000100000, 0]), 111.229, delta=0.01)
        self.assertEqual(tracking._distance_m(None, [800000000, 5000000000, 0]), 0.0)

    def test_distance_of_stored_integer_coordinates_is_in_metres(self):
        # The same 0.001 degrees of latitude as above, and 0.00004 degrees of longitude,
        # as the e8 integers the tracker stores.
        self.assertAlmostEqual(tracking._distance_m([800000000, 5000000000, 0],
                                                    [800000000, 5000100000, 0]), 111.229, delta=0.01)
        self.assertAlmostEqual(tracking._distance_m([800000000, 5000000000, 0],
                                                    [800004000, 5000000000, 123400]), 2.868, delta=0.005)

    def test_projection_pins_the_latitude_scale_on_a_north_south_line(self):
        # The chainage runs along the meridian, so a latitude scale left on the
        # 6371 km sphere would give 55.597 m instead of 55.615 m.
        line = [[800000000, 5000000000, 0], [800000000, 5000100000, 0]]
        relation = tracking.project_to_line(line, [800001000, 5000050000, 0])
        self.assertAlmostEqual(relation["chainage_m"], 55.615, delta=0.005)
        self.assertAlmostEqual(abs(relation["lateral_offset_m"]), 0.717, delta=0.005)

    def test_missing_altitude_is_rejected(self):
        self.tracker.create_project("Test")
        with self.assertRaisesRegex(ValueError, "altitude_required"):
            self.tracker.start_line("Line", 0, fix=dict(FIX, alt=None, alt_mm=None))

    def test_queued_route_fix_keeps_a_zero_antenna_height(self):
        self.tracker.create_project("Route")
        self.tracker.start_line("Drive", 1, recording_mode="route")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 0.0}):
            self.assertTrue(self.tracker.enqueue_fix(self._route_fix()))
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 2.0}):
            measurement = self.tracker.add_vertex(self.tracker._pending_fixes.pop(0), source="automatic")
        self.assertEqual(measurement["antenna_height_mm"], 0)

    def test_invalid_configured_antenna_height_stamps_none_and_logs_once(self):
        logged = []
        with mock.patch.object(state.app, "log_error", lambda *args: logged.append(args), create=True):
            for bad in (float("nan"), 5.0, -1.0, "abc", True, float("inf"), [1]):
                with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": bad}):
                    measurement = self.tracker._measurement(FIX)
                self.assertIsNone(measurement["antenna_height_mm"], repr(bad))
                tracking._validate_measurement(measurement)
            self.assertIsNone(tracking._height_fields(measurement, 123400)["ground_height_msl_m"])
            first = len(logged)
            with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 5.0}):
                self.tracker._measurement(FIX); self.tracker._measurement(FIX)
                self.tracker._measurement(FIX)
            self.assertEqual(len(logged), first + 1)      # a value is logged once, not per measurement
        self.assertGreaterEqual(first, 1)
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": "1.8"}):
            self.assertEqual(self.tracker._measurement(FIX)["antenna_height_mm"], 1800)
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": None}):
            self.assertEqual(self.tracker._measurement(FIX)["antenna_height_mm"], 0)
        # An invalid value queued and processed later is stamped None as well, without raising.
        self.tracker.create_project("Route")
        self.tracker.start_line("Drive", 1, recording_mode="route")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": float("nan")}):
            self.assertTrue(self.tracker.enqueue_fix(self._route_fix()))
        measurement = self.tracker.add_vertex(self.tracker._pending_fixes.pop(0), source="automatic")
        self.assertIsNone(measurement["antenna_height_mm"])
        vertex = tracking_reference.geojson(self.tracker)["features"][0]["properties"]["measurements"][0]
        self.assertIsNone(vertex["ground_height_msl_m"])

    def test_control_check_compares_ground_heights(self):
        self.tracker.create_project("Controls")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.8}):
            self.tracker.add_asset("control", "CP-01", "", dict(FIX, alt_mm=125200))
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 2.0}):
            self.tracker.add_asset("control", "CP-01", "", dict(FIX, alt_mm=125400))
        check = self.tracker.status()["control_checks"][0]
        self.assertEqual(check["vertical_reference"], "ground")
        self.assertEqual(check["vertical_delta_m"], 0.0)         # both marks export ground 123.400
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 2.0}):
            self.tracker.add_asset("control", "CP-01", "", dict(FIX, alt_mm=125450))
        check = self.tracker.status()["control_checks"][0]
        self.assertEqual((check["vertical_reference"], check["vertical_delta_m"]), ("ground", 0.05))

    def test_control_check_falls_back_to_phase_centre_without_antenna_heights(self):
        self.tracker.create_project("Controls")
        self.tracker.add_asset("control", "CP-02", "", FIX)
        self.tracker.add_asset("control", "CP-02", "", dict(FIX, alt_mm=123450))
        project = self.tracker._project()
        for point in project["points"]:
            point["measurement"]["antenna_height_mm"] = None       # legacy points
        self.tracker._status_cache = None
        check = self.tracker.status()["control_checks"][0]
        self.assertEqual((check["vertical_reference"], check["vertical_delta_m"]), ("phase_centre", 0.05))
        project["points"][1]["measurement"]["antenna_height_mm"] = 1800   # only one side known
        self.tracker._status_cache = None
        self.assertEqual(self.tracker.status()["control_checks"][0]["vertical_reference"], "phase_centre")

    def test_integer_coordinates_survive_a_float32_json_round_trip(self):
        # Emulate the device's ujson (32-bit floats, exact ints) on a schema-5 backup line.
        f32 = lambda text: struct.unpack("f", struct.pack("f", float(text)))[0]
        self.tracker.create_project("Exact")
        self.tracker.add_asset("tap", "T", "", dict(FIX, lat_e8=5112345678, lon_e8=1012345678),
                               link_to_active_line=False)
        row = next(line for line in self.tracker.iter_backup_ndjson() if '"record": "asset"' in line)
        reparsed = json.loads(row, parse_float=f32)
        self.assertEqual(reparsed["point"]["coordinate"], [1012345678, 5112345678, 123400])
        self.assertNotEqual(f32("51.12345678"), 51.12345678)  # the float path would have lost it

    def test_v15_8_1_extrapolated_projection_costs_only_that_value(self):
        # V15.8.1 stored an unbounded extrapolated projection (120100 m altitude).
        state.app.stats["legacy_conversion_errors"] = 0
        log = self.enterContext(support.patch_module_global("tracking", "log"))
        text = self._with_integrity(self._schema4_backup_rows(120100.0))
        result = self.tracker.restore_ndjson(text.splitlines(keepends=True))
        self.assertEqual(result, {"schema_version": 5, "projects": 1, "features": 3,
                                  "legacy_values_skipped": 1})
        point = self.tracker.projects[0]["points"][0]
        self.assertIsNone(point["projected_coordinate"])
        self.assertEqual(point["coordinate"], [800001000, 5000000000, 100000])
        self.assertEqual((point["line_id"], point["chainage_m"], point["side"]), ("l1", 0.7, "left"))
        self.assertEqual(len(self.tracker.projects[0]["lines"][0]["coordinates"]), 2)
        self.assertEqual(state.app.stats["legacy_conversion_errors"], 1)
        errors = [c.args[2] for c in log.call_args_list if c.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertIn("projected_coordinate", errors[0])
        self.assertNotIn("120100", errors[0])
        tracking.validate_backup(self.tracker.backup())
        # The JSON payload path keeps the asset the same way.
        payload = tracking_reference.parse_backup_ndjson(text.splitlines(keepends=True))
        self.assertIsNone(payload["projects"][0]["points"][0]["projected_coordinate"])
        legacy = json.loads(text.splitlines()[0])
        legacy.update(kind="survey_backup", projects=[dict(
            json.loads(text.splitlines()[1])["project"], lines=[], points=[
                self._legacy_asset(120100.0)])], active_project_id="p1",
            active_line_id=None, auto_distance_m=1.0)
        legacy["projects"][0]["points"][0]["line_id"] = None
        legacy.pop("record")
        other = tracking.Tracker(os.path.join(self.tmp.name, "json-restore"))
        self.assertEqual(other.restore(legacy)["legacy_values_skipped"], 1)
        self.assertIsNone(other.projects[0]["points"][0]["projected_coordinate"])
        # The project archive of the same data verifies and reactivates completely.
        self.tracker.delete_project("p1")
        self._write_schema4_archive(120100.0)
        state.app.stats["legacy_conversion_errors"] = 0
        self.assertTrue(self.tracker.verify_archive("archive-legacy")["valid"])
        project = self.tracker.reactivate_archive("archive-legacy")
        self.assertEqual(len(project["lines"][0]["coordinates"]), 2)
        self.assertEqual([p["id"] for p in project["points"]], ["point-1"])
        self.assertIsNone(project["points"][0]["projected_coordinate"])
        self.assertEqual(state.app.stats["legacy_conversion_errors"], 1)
