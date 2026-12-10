# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking exports contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX
import json
from unittest import mock
from support import state
import tracking
import tracking_reference
import cfg

class TestTrackingExports(TrackingFixture):
    def test_exports_carry_frame_mount_and_station(self):
        self.tracker.create_project("Frames")
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": "2010.0",
                                          "ntrip_mount": "SYNTH1"}), \
                mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "primary"}):
            self.tracker.add_asset("tap", "RTK", "", FIX, link_to_active_line=False)
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS", "reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.add_asset("tap", "SBAS", "", dict(FIX, qual=2, fix_status_text="DGPS"), link_to_active_line=False)
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": "2010.0"}):
            collection = json.loads("".join(self.tracker.iter_geojson()))
            self.assertEqual(tracking_reference.geojson(self.tracker), collection)
            csv = self.tracker.csv()
        rtk, sbas = (f["properties"] for f in collection["features"])
        self.assertEqual(rtk["reference_frame"], "ETRS89 (synthetic)"); self.assertEqual(rtk["reference_frame_epoch"], "2010.0")
        self.assertEqual(rtk["ntrip_mount"], "SYNTH1"); self.assertEqual(rtk["station_id"], "0054")
        self.assertEqual(sbas["reference_frame"], "WGS84/ITRF"); self.assertIsNone(sbas["reference_frame_epoch"])
        self.assertIn("not transformed", collection["crs_note"]); self.assertIn("MSL height", collection["crs_note"])
        self.assertEqual(collection["crs_note"], (
            "Coordinates are not transformed. Horizontal positions are in the frame named by reference_frame on each "
            "feature: RTK solutions (fix_quality 4 or 5) in the correction service's frame, other solutions in "
            "WGS84/ITRF at observation time, unknown where no frame was configured. The third coordinate is the MSL "
            "height of the antenna phase centre, not the ellipsoidal height RFC 7946 expects; see altitude_ellipsoid_m. "
            'reference_frame_source says how the frame is known: "recorded" with the measurement, "assigned" afterwards '
            "by the user for RTK points of the project that had none (a statement, not a measurement), null where it "
            "is unknown."))
        self.assertEqual((rtk["reference_frame_source"], sbas["reference_frame_source"]), ("recorded", "recorded"))
        header = csv.splitlines()[0].split(",")
        index = header.index("station_id")
        self.assertEqual(header[index:index + 5], ["station_id", "ntrip_mount", "reference_frame", "reference_frame_epoch",
                                                   "reference_frame_source"])
        self.assertEqual(header[index + 5], "gate_profile")
        self.assertIn('"0054","SYNTH1","ETRS89 (synthetic)","2010.0","recorded"', csv.splitlines()[1])
        self.assertIn('"WGS84/ITRF","","recorded"', csv.splitlines()[2])

    def test_csv_frame_cells_are_quoted_as_text_and_unknown_is_printed(self):
        self.tracker.create_project("Cells")
        self.tracker.add_asset("tap", "Before", "", dict(FIX, station_id="=1+1"), link_to_active_line=False)
        rows = self.tracker.csv().splitlines()
        self.assertIn('"\'=1+1","","unknown",""', rows[1])

    def test_line_export_tally_equals_the_summary_tally(self):
        self._frame_project()
        self.tracker.set_line_state("finish")
        self.tracker.start_line("Override", 1, {"measurements": "external"}, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000))
        lines = self.tracker.projects[0]["lines"]
        expected = [dict(line["_summary"]["frames"]) for line in lines]
        self.assertEqual(expected, [{"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1}, {"unknown": 2}])
        for stale in (False, True):
            if stale:                       # e.g. after an undo: the export counts by itself
                for line in lines:
                    line.pop("_summary", None)
            # A current summary answers for the override line without reading its vertices.
            with mock.patch.object(self.tracker, "_count_line_frames", wraps=self.tracker._count_line_frames) as scan, \
                    mock.patch.object(self.tracker, "_count_row_frame", wraps=self.tracker._count_row_frame) as rows:
                streamed = json.loads("".join(self.tracker.iter_geojson()))["features"]
            # The export never rescans a line; a stale one counts its 2 vertices in the geometry pass.
            self.assertEqual((scan.call_count, rows.call_count), (0, 2 if stale else 0))
            direct = tracking_reference.geojson(self.tracker)["features"]
            self.assertEqual([f["properties"]["reference_frames"] for f in streamed[:2]], expected)
            self.assertEqual([f["properties"]["reference_frames"] for f in direct[:2]], expected)
            if stale:                       # the export does not rebuild a summary
                self.assertEqual([line.get("_summary") for line in lines], [None, None])
        self.assertEqual([self.tracker._line_frames(line) for line in lines], expected)

    def test_exports_carry_utc_time_and_unsynced_flag(self):
        with mock.patch("tracking.time.time", return_value=1_777_000_000):
            self.tracker.create_project("Time")
            self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        feature = json.loads("".join(self.tracker.iter_geojson()))["features"][0]
        self.assertEqual(feature["properties"]["measurement"]["recorded_at_utc"], "2026-04-24T03:06:40Z")
        self.assertFalse(feature["properties"]["measurement"]["clock_unsynced"])
        self.assertEqual(json.loads("".join(self.tracker.iter_geojson())), json.loads(json.dumps(tracking_reference.geojson(self.tracker))))
        header = self.tracker.csv().splitlines()[0].split(",")
        self.assertEqual(header[header.index("recorded_at"):header.index("recorded_at") + 4],
                         ["recorded_at", "recorded_at_utc", "clock_unsynced", "note"])
        self.assertEqual(header[header.index("precision") + 1], "recorded_at")
        self.assertIn('"2026-04-24T03:06:40Z"', self.tracker.csv())
        row = self.tracker.csv().splitlines()[1]
        self.assertIn('"%d","2026-04-24T03:06:40Z","false",' % (1_777_000_000 - 946_684_800), row)
        row = next(json.loads(l) for l in self.tracker.iter_backup_ndjson() if '"record": "asset"' in l)
        self.assertEqual(row["point"]["measurement"]["recorded_at_utc"], "2026-04-24T03:06:40Z")
        self.assertIs(row["point"]["measurement"]["clock_unsynced"], False)
        # The backup keeps the stored frame (None), never the export text "unknown".
        self.assertIsNone(row["point"]["measurement"]["reference_frame"])
        self.assertEqual(self.tracker.backup()["projects"][0]["points"][0]["measurement"]
                         ["recorded_at_utc"], "2026-04-24T03:06:40Z")
        preview = self.tracker.map_data()
        self.assertEqual(preview["points"][0]["measurement"]["recorded_at_utc"], "2026-04-24T03:06:40Z")
        self.assertFalse(preview["points"][0]["measurement"]["clock_unsynced"])
        self.tracker.add_asset("tap", "U", "", FIX, link_to_active_line=False)
        delta = self.tracker.map_data(since_revision=preview["revision"])
        change = next(item for item in delta["changes"] if item["op"] == "asset")
        self.assertIn("recorded_at_utc", change["point"]["measurement"])
        self.assertIn("clock_unsynced", change["point"]["measurement"])

    def test_line_exports_carry_utc_time_per_vertex(self):
        with mock.patch("tracking.time.time", return_value=1_777_000_000):
            self.tracker.create_project("Time")
            self.tracker.start_line("Line", 0, fix=FIX)
        streamed = json.loads("".join(self.tracker.iter_geojson()))
        measurement = streamed["features"][0]["properties"]["measurements"][0]
        self.assertEqual(measurement["recorded_at_utc"], "2026-04-24T03:06:40Z")
        self.assertFalse(measurement["clock_unsynced"])
        self.assertEqual(tracking_reference.geojson(self.tracker)["features"][0]["properties"]["measurements"][0]
                         ["recorded_at_utc"], "2026-04-24T03:06:40Z")
        vertex = next(json.loads(l) for l in self.tracker.iter_backup_ndjson() if '"record": "vertex"' in l)
        self.assertEqual(vertex["measurement"]["recorded_at_utc"], "2026-04-24T03:06:40Z")
        self.assertEqual(self.tracker.backup()["projects"][0]["lines"][0]["measurements"][0]
                         ["clock_unsynced"], False)

    def test_csv_guards_a_non_integer_recorded_at_cell_as_text(self):
        self.tracker.create_project("Time")
        for name in ("A", "B"):
            self.tracker.add_asset("tap", name, "", FIX, link_to_active_line=False)
        points = self.tracker.projects[0]["points"]
        points[0]["measurement"]["recorded_at"] = "=HYPERLINK(1)"
        points[1]["measurement"]["recorded_at"] = -5
        rows = self.tracker.csv().splitlines()[1:]
        self.assertIn('"\'=HYPERLINK(1)","","true",', rows[0])
        self.assertIn('"-5","","true",', rows[1])

    def test_hand_edited_timestamps_export_without_crashing(self):
        self.tracker.create_project("Time")
        for name in ("A", "B", "C"):
            self.tracker.add_asset("tap", name, "", FIX, link_to_active_line=False)
        points = self.tracker.projects[0]["points"]
        points[0]["measurement"]["recorded_at"] = 0
        points[1]["measurement"]["recorded_at"] = "abc"
        points[2]["measurement"]["recorded_at"] = 2 ** 40
        exported = [feature["properties"]["measurement"]
                    for feature in json.loads("".join(self.tracker.iter_geojson()))["features"]]
        self.assertEqual([item["recorded_at_utc"] for item in exported],
                         ["2000-01-01T00:00:00Z", None, None])
        self.assertEqual([item["clock_unsynced"] for item in exported], [True, True, True])
        rows = self.tracker.csv().splitlines()[1:]
        self.assertIn('"0","2000-01-01T00:00:00Z","true",', rows[0])
        self.assertIn('"abc","","true",', rows[1])

    def test_exports_geojson_and_csv(self):
        project = self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_asset("tap", "T-01", "quoted \"note\"", FIX)
        geojson = tracking_reference.geojson(self.tracker, project["id"])
        self.assertEqual(geojson["type"], "FeatureCollection")
        self.assertEqual([f["geometry"]["type"] for f in geojson["features"]],
                         ["Point", "Point"])
        self.assertEqual(geojson["features"][0]["properties"]["line_id"],
                         geojson["features"][1]["properties"]["line_id"])
        csv = self.tracker.csv(project["id"])
        self.assertIn('"T-01"', csv)
        self.assertIn('"quoted ""note"""', csv)
        self.assertIn("gst_horizontal_sigma_max_m", csv.splitlines()[0])
        self.assertIn('"0.02"', csv)
        self.assertIn("altitude_msl_m", csv.splitlines()[0])
        self.assertIn(",gst_vertical_sigma_max_m,station_id,ntrip_mount,reference_frame,reference_frame_epoch,reference_frame_source,gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note", csv.splitlines()[0])
        self.assertIn('"8.00000000","50.00000000"', csv)

    def test_empty_string_frame_reads_unknown_in_every_export_and_the_tally(self):
        self.tracker.create_project("Empty")
        self.tracker.start_line("L", 1, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=FIX["lon_e8"] + 2000))
        self.tracker.add_asset("tap", "P", "", FIX, link_to_active_line=False)
        project = self.tracker.projects[0]
        for item in [project["points"][0]["measurement"]] + list(project["lines"][0]["measurements"]):
            item["reference_frame"] = ""; item["reference_frame_epoch"] = ""
        self.tracker._project_frames.clear()
        for line in project["lines"]:
            line.pop("_summary", None)
        features = json.loads("".join(self.tracker.iter_geojson()))["features"]
        point = [f for f in features if f["geometry"]["type"] == "Point"][0]["properties"]
        line = [f for f in features if f["geometry"]["type"] == "LineString"][0]["properties"]
        self.assertEqual(point["reference_frame"], "unknown")
        self.assertIsNone(point["reference_frame_epoch"])
        self.assertEqual(point["measurement"]["reference_frame"], "unknown")
        self.assertEqual({m["reference_frame"] for m in line["measurements"]}, {"unknown"})
        self.assertEqual(line["reference_frame"], "unknown")
        self.assertEqual(line["reference_frames"], {"unknown": 2})
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {"unknown": 3})

    def test_height_chain_in_exports(self):
        self.tracker.create_project("Heights")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.8}):
            self.tracker.add_asset("tap", "A", "", dict(FIX, alt_mm=125200), link_to_active_line=False)
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 2.0}):
            self.tracker.add_asset("tap", "B", "", dict(FIX, alt_mm=125400), link_to_active_line=False)
        self.tracker.add_asset("tap", "C", "", dict(FIX, geoid_sep_mm=None), link_to_active_line=False)
        self.tracker.add_asset("tap", "D", "", dict(FIX, alt_mm=-2500, geoid_sep_mm=-45600), link_to_active_line=False)
        features = json.loads("".join(self.tracker.iter_geojson()))["features"]
        a, b, c, d = (f["properties"] for f in features)
        self.assertEqual(a["ground_height_msl_m"], b["ground_height_msl_m"])
        self.assertEqual(a["ground_height_msl_m"], 123.4)
        self.assertEqual(a["altitude_msl_m"], 125.2)
        self.assertEqual(a["altitude_ellipsoid_m"], 170.8)
        self.assertEqual(a["geoid_separation_m"], 45.6)
        self.assertEqual(a["antenna_height_m"], 1.8)
        self.assertEqual(a["height_reference"], "antenna_phase_centre_msl")
        self.assertIsNone(c["altitude_ellipsoid_m"]); self.assertIsNone(c["geoid_separation_m"])
        self.assertEqual(c["ground_height_msl_m"], 123.4)      # configured antenna height 0 -> ground = MSL
        self.assertEqual(d["altitude_ellipsoid_m"], -48.1); self.assertEqual(d["ground_height_msl_m"], -2.5)
        self.assertEqual(json.loads("".join(self.tracker.iter_geojson())),
                         json.loads(json.dumps(tracking_reference.geojson(self.tracker))))
        header = self.tracker.csv().splitlines()[0].split(",")
        start = header.index("altitude_msl_m")
        self.assertEqual(header[start:start + 6], ["altitude_msl_m", "altitude_ellipsoid_m", "geoid_separation_m",
                                                    "antenna_height_m", "ground_height_msl_m", "height_reference"])
        # HEIGHT_KEYS is the single key list: the CSV block and the GeoJSON point properties follow it.
        self.assertEqual(tuple(header[start:start + len(tracking.HEIGHT_KEYS)]), tracking.HEIGHT_KEYS)
        point_properties = json.loads(json.dumps(tracking_reference.geojson(self.tracker)))["features"][0]["properties"]
        self.assertTrue(set(tracking.HEIGHT_KEYS) <= set(point_properties))
        self.assertEqual(header[-6:], ["gate_profile", "precision", "recorded_at", "recorded_at_utc", "clock_unsynced", "note"])
        rows = self.tracker.csv().splitlines()
        self.assertIn('"125.200","170.800","45.600","1.800","123.400","antenna_phase_centre_msl"', rows[1])
        self.assertIn('"123.400","","","0.000","123.400","antenna_phase_centre_msl"', rows[3])   # empty, never zeros
        self.assertIn('"-2.500","-48.100","-45.600","0.000","-2.500"', rows[4])                   # no formula prefix
        preview = self.tracker.map_data()
        self.assertEqual(preview["points"][0]["measurement"]["antenna_height_mm"], 1800)
        self.assertEqual(preview["points"][0]["measurement"]["alt_ellipsoid_mm"], 170800)
        self.assertEqual(preview["points"][0]["measurement"]["geoid_sep_mm"], 45600)
        revision = preview["revision"]
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.5}):
            self.tracker.add_asset("tap", "E", "", FIX, link_to_active_line=False)
        delta = self.tracker.map_data(since_revision=revision)["changes"][0]["point"]["measurement"]
        self.assertEqual((delta["antenna_height_mm"], delta["alt_ellipsoid_mm"], delta["geoid_sep_mm"]),
                         (1500, 169000, 45600))

    def test_geojson_stream_and_dict_agree_on_a_misaligned_line(self):
        self.tracker.create_project("Misaligned")
        self.tracker.start_line("L", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lat_e8=5000000100, lat=50.000001), source="manual")
        self.tracker.set_line_state("finish")
        for name in ("measurements", "coordinates"):
            line = self.tracker._project()["lines"][0]
            original = line[name]
            try:
                line[name] = list(original) + [original[-1]]       # one extra entry on one side
                streamed = json.loads("".join(self.tracker.iter_geojson()))
                built = json.loads(json.dumps(tracking_reference.geojson(self.tracker)))
                self.assertEqual(streamed, built, name)
                self.assertEqual(len(streamed["features"][0]["properties"]["measurements"]), 2, name)
            finally:
                line[name] = original

    def test_line_vertices_export_the_height_chain(self):
        self.tracker.create_project("Heights")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.8}):
            self.tracker.start_line("L", 0, fix=dict(FIX, alt_mm=125200))
        measurement = tracking_reference.geojson(self.tracker)["features"][0]["properties"]["measurements"][0]
        self.assertEqual((measurement["altitude_msl_m"], measurement["altitude_ellipsoid_m"],
                          measurement["geoid_separation_m"], measurement["antenna_height_m"],
                          measurement["ground_height_msl_m"], measurement["height_reference"]),
                         (125.2, 170.8, 45.6, 1.8, 123.4, "antenna_phase_centre_msl"))
        self.assertEqual(json.loads("".join(self.tracker.iter_geojson())),
                         json.loads(json.dumps(tracking_reference.geojson(self.tracker))))

    def test_geojson_text_coordinates_are_exact_and_negative_safe(self):
        self.tracker.create_project("Exact")
        self.tracker.add_asset("tap", "T", "", dict(FIX, lon_e8=-65432100, lat_e8=-3350000000, alt_mm=-2500),
                               link_to_active_line=False)
        text = "".join(self.tracker.iter_geojson())
        self.assertIn('"coordinates":[-0.65432100,-33.50000000,-2.500]', text.replace(" ", ""))
        self.assertEqual(json.loads(text)["features"][0]["properties"]["measurement"]["precision"], "e8")
        self.assertEqual(json.loads(text), json.loads(json.dumps(tracking_reference.geojson(self.tracker))))

    def test_csv_has_a_precision_column_and_no_formula_prefix_on_numbers(self):
        self.tracker.create_project("Exact")
        self.tracker.add_asset("tap", "T-neg", "=note", dict(
            FIX, lon_e8=-65432100, lat_e8=-3350000000, alt_mm=-2500),
            link_to_active_line=False)
        lines = self.tracker.csv().splitlines()
        header, row = lines[0].split(","), lines[1]
        self.assertIn(",gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note", lines[0])
        self.assertEqual(header[-6:], ["gate_profile", "precision", "recorded_at", "recorded_at_utc", "clock_unsynced", "note"])
        self.assertEqual(len(header), 39)
        self.assertIn('"-0.65432100"', row)
        self.assertNotIn('"\'-0.65432100"', row)
        self.assertIn('"-33.50000000","-2.500"', row)
        self.assertNotIn('"\'-', row)
        # The profile cell precedes the precision cell, the time cells follow, the
        # note is last; a text cell that starts like a formula keeps its guard.
        self.assertRegex(row, r'"e8","\d+","\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ","false","\'=note"$')
        self.assertIn('"T-neg"', row)

    def test_exports_and_map_carry_the_gate_profile(self):
        self.tracker.create_project("Profiles")
        self.tracker.add_asset("tap", "T-default", "", FIX, link_to_active_line=False)
        with mock.patch.dict(cfg.CONFIG, {"measurement_max_hdop": 2.0}):
            self.tracker.add_asset("tap", "T-loose", "", dict(FIX, hdop=1.8), link_to_active_line=False)
        points = self.tracker.projects[0]["points"]
        ids = [p["measurement"]["profile_id"] for p in points]
        self.assertNotEqual(ids[0], ids[1])
        streamed = json.loads("".join(self.tracker.iter_geojson()))
        self.assertEqual([f["properties"]["gate_profile"] for f in streamed["features"]], ids)
        self.assertEqual(streamed["features"][1]["properties"]["gate_limits"]["max_hdop"], 2.0)
        self.assertEqual(streamed["features"][1]["properties"]["gate_limits"],
                         self.tracker.profiles[ids[1]]["limits"])
        self.assertEqual(streamed, json.loads(json.dumps(tracking_reference.geojson(self.tracker))))
        rows = [line.split('","') for line in self.tracker.csv().splitlines()]
        header = self.tracker.csv().splitlines()[0].split(",")
        column = header.index("gate_profile")
        self.assertEqual(header[column + 1], "precision")
        self.assertEqual(rows[1][column].strip('"'), ids[0])
        self.assertEqual(rows[2][column].strip('"'), ids[1])
        preview = self.tracker.map_data()
        self.assertEqual(preview["points"][1]["measurement"]["profile_id"], ids[1])
        self.assertEqual(preview["profiles"][ids[1]]["max_hdop"], 2.0)
        self.assertEqual(sorted(preview["profiles"]), sorted(ids))
        self.assertEqual(json.loads("".join(self.tracker.iter_map_data()))["profiles"], preview["profiles"])
        revision = preview["revision"]
        with mock.patch.dict(cfg.CONFIG, {"measurement_max_hdop": 3.0}):
            self.tracker.add_asset("tap", "T-looser", "", dict(FIX, hdop=2.5), link_to_active_line=False)
        delta = self.tracker.map_data(since_revision=revision)
        change = next(item for item in delta["changes"] if item["op"] == "asset")
        third = self.tracker.projects[0]["points"][2]["measurement"]["profile_id"]
        self.assertEqual(change["point"]["measurement"]["profile_id"], third)
        self.assertEqual(change["point"]["measurement"]["precision"], "e8")
        self.assertEqual(list(delta["profiles"]), [third])
        self.assertEqual(delta["profiles"][third]["max_hdop"], 3.0)
        # A delta without asset changes carries an empty table; an empty map too.
        empty = self.tracker.map_data(since_revision=delta["revision"])
        self.assertEqual(empty["profiles"], {})
        self.assertEqual(empty["changes"], [])

    def test_csv_keeps_the_formula_guard_on_text_cells(self):
        self.tracker.create_project("Guard")
        self.tracker.add_asset("tap", "-minus", "@at", FIX, link_to_active_line=False)
        row = self.tracker.csv().splitlines()[1]
        self.assertIn('"\'-minus"', row)
        self.assertRegex(row, r'"e8","\d+","[^"]+Z","false","\'@at"$')

    def test_geojson_with_several_features_stays_valid_json(self):
        self.tracker.create_project("Several")
        self.tracker.start_line("L", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800002000, alt_mm=-2500))
        self.tracker.add_asset("tap", "Linked", "", dict(FIX, lon_e8=800001000))
        self.tracker.add_asset("tap", "Free", "", FIX, link_to_active_line=False)
        text = "".join(self.tracker.iter_geojson())
        parsed = json.loads(text)
        self.assertEqual(len(parsed["features"]), 3)
        line, linked, free = parsed["features"]
        self.assertEqual(line["geometry"]["type"], "LineString")
        self.assertEqual(line["geometry"]["coordinates"],
                         [[8.0, 50.0, 123.4], [8.00002, 50.0, -2.5]])
        compact = text.replace(" ", "")
        self.assertIn('"coordinates":[[8.00000000,50.00000000,123.400],[8.00002000,50.00000000,-2.500]]',
                      compact)
        # The linked asset carries the projection as a text triple, the other null.
        self.assertIsNotNone(linked["properties"]["projected_coordinate"])
        self.assertRegex(compact, r'"projected_coordinate":\[\d+\.\d{8},\d+\.\d{8},-?\d+\.\d{3}\]')
        self.assertIsNone(free["properties"]["projected_coordinate"])
        self.assertIn('"projected_coordinate":null', compact)
        self.assertEqual(linked["properties"]["measurement"]["reference_frame"], "unknown")
        self.assertEqual(line["properties"]["measurements"][0]["reference_frame"], "unknown")
        self.assertEqual(json.loads(text), json.loads(json.dumps(tracking_reference.geojson(self.tracker))))
        # Storage keeps None for the unknown frame; only the export spells it out.
        stored = self.tracker.projects[0]["points"][0]["measurement"]
        self.assertIsNone(stored["reference_frame"])
