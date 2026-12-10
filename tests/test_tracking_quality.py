# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking quality contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX, FIX_E8, FIX_FLOAT
import json
from unittest import mock
import geo
import tracking
import cfg

class TestTrackingQuality(TrackingFixture):
    def test_gate_deviations_list_only_looser_limits(self):
        self.assertEqual(tracking.measurement_gate_deviations(), [])
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS", "measurement_max_hdop": 2.0,
                                          "measurement_max_gst_horizontal_sigma_m": 2.0,
                                          "measurement_quality_window_samples": 3,
                                          "measurement_min_satellites": 12}):   # tighter, not a deviation
            deviations = tracking.measurement_gate_deviations()
        self.assertEqual([item["key"] for item in deviations],
                         ["required_fix", "max_hdop", "max_gst_horizontal_sigma_m", "quality_window_samples"])
        self.assertEqual(deviations[0], {"key": "required_fix", "value": "DGPS", "default": "RTK_FIXED"})

    def test_every_gate_key_has_a_looser_and_a_tighter_side(self):
        looser = {"measurement_required_fix": "RTK_FLOAT", "measurement_min_satellites": 9,
                  "measurement_max_hdop": 1.6, "measurement_max_correction_age_sec": 6.0,
                  "measurement_max_horizontal_spread_m": 0.06, "measurement_max_gst_horizontal_sigma_m": 0.06,
                  "measurement_max_gst_vertical_sigma_m": 0.11, "measurement_quality_window_samples": 4}
        tighter = {"measurement_required_fix": "RTK_FIXED", "measurement_min_satellites": 11,
                   "measurement_max_hdop": 1.4, "measurement_max_correction_age_sec": 4.0,
                   "measurement_max_horizontal_spread_m": 0.04, "measurement_max_gst_horizontal_sigma_m": 0.04,
                   "measurement_max_gst_vertical_sigma_m": 0.09, "measurement_quality_window_samples": 6}
        with mock.patch.dict(cfg.CONFIG, looser):
            self.assertEqual(len(tracking.measurement_gate_deviations()), 8)
        with mock.patch.dict(cfg.CONFIG, tighter):
            self.assertEqual(tracking.measurement_gate_deviations(), [])

    def test_charge_storage_counts_whole_blocks_of_the_sample_plus_one(self):
        self.storage_patch.stop()
        try:
            def volume(block, free):
                return (block, block, 100000, free, free, 0, 0, 0, 0, 255)

            with mock.patch.object(tracking.os, "statvfs",
                                   return_value=volume(4096, 1000)) as stat:
                free = self.tracker.storage_capacity(force=True)["free_flash_bytes"]
                self.assertEqual(free, 1000 * 4096)
                # On top of a budget other writes already used.
                self.tracker._storage_budget_used = 2048
                self.tracker.charge_storage(4097)     # two blocks plus one
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 free - 2048 - 3 * 4096)
                self.tracker.charge_storage(0)        # the metadata block alone
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 free - 2048 - 4 * 4096)
                self.assertEqual(stat.call_count, 1)
                # A forced sample starts the budget over.
                self.tracker.storage_capacity(force=True)
                self.tracker.charge_storage(8192)
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 free - 3 * 4096)
            # An intermediate sample with another block size: the charge
            # uses the block size of the sample it is counted against.
            with mock.patch.object(tracking.os, "statvfs", return_value=volume(512, 8000)):
                self.tracker.storage_capacity(force=True)
                self.tracker.charge_storage(1000)
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 8000 * 512 - 3 * 512)
        finally:
            self.storage_patch.start()

    def test_charge_without_a_sample_waits_for_the_next_measurement(self):
        self.storage_patch.stop()
        try:
            with mock.patch.object(tracking.os, "statvfs",
                                   return_value=(4096, 4096, 1000, 800, 800,
                                                 0, 0, 0, 0, 255)) as stat:
                self.tracker.charge_storage(100000)
                self.assertEqual(stat.call_count, 0)
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 800 * 4096)
                self.tracker.charge_storage(4096)
                self.tracker.invalidate_storage_sample()
                # The next check measures again, without the old charge.
                self.assertEqual(self.tracker.storage_capacity()["free_flash_bytes"],
                                 800 * 4096)
                self.assertEqual(stat.call_count, 2)
        finally:
            self.storage_patch.start()

    def test_append_profile_reports_individual_phases(self):
        self.tracker.create_project("Profile")
        self.tracker.start_line("Line", 0, fix=FIX)
        profile = self.tracker.append_profile()
        self.assertGreaterEqual(profile["append_count"], 3)
        for phase in ("json_encode", "journal_write", "journal_flush",
                      "pointstore_write", "pointstore_flush", "statvfs",
                      "quality_check", "profile_calculation", "index"):
            self.assertIn(phase, profile)

    def test_single_sample_counts_follow_fix_quality_and_gst(self):
        # X1: a point that was not averaged is one sample; it counts as RTK
        # fixed only with fix quality 4 and as a GST sample only with GST.
        self.tracker.create_project("Counts")
        with mock.patch.dict(cfg.CONFIG, {"measurement_required_fix": "DGPS"}):
            self.tracker.add_asset("tap", "RTK", "", FIX, link_to_active_line=False)
            self.tracker.add_asset("tap", "DGPS", "", dict(FIX, qual=2, fix_status_text="DGPS"),
                                   link_to_active_line=False)
            self.tracker.add_asset("tap", "NOGST", "", FIX, link_to_active_line=False)
            self.tracker.add_asset("tap", "AVG", "", FIX, link_to_active_line=False)
        points = self.tracker.projects[0]["points"]
        # A route point or a hand-edited backup can lack the GST accuracy.
        points[2]["measurement"]["receiver_accuracy"] = None
        # An averaged point keeps its stored counts (a DGPS gate admits these).
        points[3]["measurement"]["accuracy_observation"] = {
            "samples": 5, "rtk_fixed_samples": 3, "accepted_fix_samples": 5,
            "horizontal_max_deviation_m": 0.01}
        points[3]["measurement"]["receiver_accuracy"] = {
            "source": "NMEA_GST", "samples": 4, "expected_samples": 5,
            "horizontal_sigma_max_m": 0.02, "vertical_sigma_max_m": 0.03}
        self.assertEqual([tracking._sample_counts(p["measurement"])
                          for p in points],
                         [(1, 1, 1), (1, 0, 1), (1, 1, 0), (5, 3, 4)])
        lines = self.tracker.csv().splitlines()
        header = lines[0].split(",")
        cells = [[cell.strip('"') for cell in line.split(",")] for line in lines[1:]]
        columns = [header.index(name) for name in ("samples", "rtk_fixed_samples", "gst_samples")]
        self.assertEqual([[row[i] for i in columns] for row in cells],
                         [["1", "1", "1"], ["1", "0", "1"], ["1", "1", "0"], ["5", "3", "4"]])
        # GeoJSON carries the stored objects and invents no counts.
        features = json.loads("".join(self.tracker.iter_geojson()))["features"]
        dgps = features[1]["properties"]
        self.assertIsNone(dgps["measurement"]["accuracy_observation"])
        self.assertNotIn("rtk_fixed_samples", dgps)
        self.assertNotIn("samples", dgps["measurement"]["receiver_accuracy"])

    def test_quality_gate_requires_precise_rtk(self):
        rejected = tracking.quality_check(dict(FIX, qual=5))
        self.assertFalse(rejected["accepted"])
        self.assertIn("rtk_fixed_required", rejected["reasons"])
        spread = dict(FIX, accuracy_observation={"samples": 5,
            "rtk_fixed_samples": 5, "horizontal_max_deviation_m": 0.08})
        self.assertIn("horizontal_spread_too_high",
                      tracking.quality_check(spread)["reasons"])
        self.assertIn("gst_required", tracking.quality_check(
            dict(FIX, receiver_accuracy=None))["reasons"])
        self.assertIn("gst_horizontal_error_too_high", tracking.quality_check(
            dict(FIX, receiver_accuracy={"semi_major_sigma_m": 0.08,
                                         "altitude_sigma_m": 0.04}))["reasons"])

    def test_measurement_gate_can_be_configured_and_reset_to_defaults(self):
        saved = dict(cfg.CONFIG)
        try:
            values = tracking.measurement_gate()
            values.update(required_fix="RTK_FLOAT", min_satellites=8,
                          max_hdop=2.0)
            clean, error = tracking.validate_measurement_gate(values)
            self.assertIsNone(error)
            cfg.CONFIG.update(clean)
            self.assertTrue(tracking.quality_check(dict(FIX, qual=5))["accepted"])
            self.assertEqual(tracking.measurement_gate(True)["required_fix"],
                             "RTK_FIXED")
        finally:
            cfg.CONFIG.clear()
            cfg.CONFIG.update(saved)

    def test_measurement_gate_rejects_partial_and_unsafe_values(self):
        self.assertIsNotNone(tracking.validate_measurement_gate({})[1])
        values = tracking.measurement_gate()
        values["max_hdop"] = 0
        self.assertIn("max_hdop", tracking.validate_measurement_gate(values)[1])

    def test_quality_ok_window_is_configurable_and_has_safe_default(self):
        self.assertEqual(tracking.measurement_gate(True)["quality_window_samples"], 5)
        values = tracking.measurement_gate()
        values["quality_window_samples"] = 12
        clean, error = tracking.validate_measurement_gate(values)
        self.assertIsNone(error)
        self.assertEqual(clean["measurement_quality_window_samples"], 12)
        values["quality_window_samples"] = 2
        self.assertIn("quality_window_samples",
                      tracking.validate_measurement_gate(values)[1])

    def test_average_records_observed_repeatability(self):
        fixes = [dict(FIX, lon=8.0), dict(FIX, lon=8.000001, lon_e8=800000100),
                 dict(FIX, lon=8.000002, lon_e8=800000200, qual=5, fix_status_text="RTK_FLOAT")]
        averaged = tracking.average_fixes(fixes)
        observed = averaged["accuracy_observation"]
        self.assertEqual(observed["samples"], 3)
        self.assertEqual(observed["rtk_fixed_samples"], 2)
        self.assertGreater(observed["horizontal_max_deviation_m"], 0)
        receiver = averaged["receiver_accuracy"]
        self.assertEqual(receiver["samples"], 3)
        self.assertEqual(receiver["horizontal_sigma_max_m"], 0.02)

    def test_identical_e8_samples_have_exactly_zero_spread(self):
        averaged = tracking.average_fixes([dict(FIX_E8, geoid_sep_mm=45600 + i % 2) for i in range(5)])
        observed = averaged["accuracy_observation"]
        self.assertEqual(observed["horizontal_max_deviation_m"], 0.0)
        self.assertEqual(observed["vertical_max_deviation_m"], 0.0)
        self.assertEqual(averaged["lat_e8"], 5000000000)
        self.assertEqual(averaged["alt_mm"], 123400)
        self.assertEqual(averaged["lat"], 50.0)
        self.assertEqual(averaged["geoid_sep_mm"], 45600)  # mean of 45600,45601,45600,45601,45600
        self.assertNotIn("geoid_sep_mm", tracking.average_fixes([dict(FIX_E8), dict(FIX_E8, geoid_sep_mm=None)]))

    def test_samples_without_exact_fields_are_refused(self):
        bad_values = {
            "lon_e8": (None, 800000000.0, True, 18000000001),
            "lat_e8": (None, 5000000000.0, True, 9000000001),
            "alt_mm": (None, 123400.0, True, 100000001),
        }
        for key, values in bad_values.items():
            for value in values:
                bad = dict(FIX_E8, **{key: value})
                for order in ((dict(FIX_E8), bad), (bad, dict(FIX_E8))):
                    with self.subTest(key=key, value=value, first=order[0] is bad):
                        with self.assertRaisesRegex(ValueError, "no exact position"):
                            tracking.average_fixes(list(order))
        # A float-only sample never reaches a float mean or a float distance.
        with mock.patch.object(geo, "distance_deg_m", side_effect=AssertionError):
            for order in ((dict(FIX_E8), dict(FIX_FLOAT)), (dict(FIX_FLOAT), dict(FIX_E8))):
                with self.assertRaisesRegex(ValueError, "no exact position"):
                    tracking.average_fixes(list(order))

    def test_a_missing_exact_component_refuses_the_average(self):
        # Either half of the horizontal position alone refuses the average.
        for key in ("lat_e8", "lon_e8"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, "no exact position"):
                    tracking.average_fixes([dict(FIX_E8), dict(FIX_E8, **{key: None})])

    def test_exact_means_and_spread_come_from_the_integers(self):
        # Height: alt and altitude_msl_m come from the millimetre mean (123401.5 rounds up).
        averaged = tracking.average_fixes([dict(FIX_E8), dict(FIX_E8, alt_mm=123403)])
        self.assertEqual(averaged["alt_mm"], 123402)
        self.assertEqual(averaged["alt"], 123.402)
        self.assertEqual(averaged["altitude_msl_m"], 123.402)
        self.assertEqual(averaged["accuracy_observation"]["vertical_max_deviation_m"], 0.002)
        # Both floats are 123.4, so only the integers give 2 mm and 1 mm (mean 1.5 mm).
        self.assertEqual(averaged["accuracy_observation"]["vertical_mean_deviation_m"], 0.0015)
        # One sample without alt_mm refuses the average, whichever sample is last.
        for order in ((dict(FIX_E8, alt_mm=None), dict(FIX_E8)),
                      (dict(FIX_E8), dict(FIX_E8, alt_mm=None))):
            with self.assertRaisesRegex(ValueError, "no exact position"):
                tracking.average_fixes(list(order))
        # The mirror of the float-only test: the last sample is the exact one.
        with self.assertRaisesRegex(ValueError, "no exact position"):
            tracking.average_fixes([dict(FIX_FLOAT, lat=50.000001), dict(FIX_E8)])
        # The spread comes from the integers: equal floats, e8 symmetric about the mean.
        averaged = tracking.average_fixes(
            [dict(FIX_E8, lat_e8=5000000000 + delta) for delta in (-2, 0, 2)])
        self.assertEqual(averaged["accuracy_observation"]["horizontal_max_deviation_m"], 0.0022)
        # A non-integer geoid separation does not produce an integer mean.
        self.assertNotIn("geoid_sep_mm", tracking.average_fixes(
            [dict(FIX_E8, geoid_sep_mm=45600.5), dict(FIX_E8, geoid_sep_mm=45603)]))

    def test_average_fixes_derives_the_floats_from_the_integers(self):
        # The sample floats are wrong on purpose, so only a derivation passes.
        fixes = [dict(FIX_E8, lat=0.0, lon=0.0, alt=0.0, lat_e8=5000000000 + delta,
                      lon_e8=800000000 + delta, alt_mm=123400 + delta) for delta in (0, 3, 6)]
        mean = tracking.average_fixes(fixes)
        self.assertEqual(mean["lat_e8"], 5000000003)
        self.assertEqual(mean["lat"], geo.e8_to_deg(mean["lat_e8"]))
        self.assertEqual(mean["lon"], geo.e8_to_deg(mean["lon_e8"]))
        self.assertEqual(mean["alt"], mean["alt_mm"] / 1000)
        self.assertEqual(mean["altitude_msl_m"], mean["alt_mm"] / 1000)

    def test_project_summary_reports_progress_and_latest_quality(self):
        self.tracker.create_project("Progress")
        self.assertEqual(self.tracker.status()["projects"][0]["progress"], "empty")
        self.tracker.start_line("Line", 0, fix=FIX)
        summary = self.tracker.status()["projects"][0]
        self.assertEqual(summary["progress"], "recording")
        self.assertTrue(summary["last_quality_accepted"])
