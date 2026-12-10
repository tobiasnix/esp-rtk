# SPDX-License-Identifier: AGPL-3.0-only
"""Measurement session: sample loop, progress contract, cancel and freshness."""

from measurement_fixtures import (
    EXPECTED_PROGRESS_KEYS,
    FakeReceiver,
    GGA,
    GST,
    _restore_fix_and_gate,
    _save_fix_and_gate,
    attach_gst,
    collected,
    fake_clock,
    held_app,
    publish_app_fix
)
import asyncio
import copy
import time
import unittest
from unittest import mock

from support import cfg, exact_fix, state
import measurement
import tracking
from measurement import MeasurementSession, sample_marker
from tracking import MeasurementRejected
from wait_capture_fixtures import VirtualClock


# Fixed here on purpose: the browser reads exactly these keys, so the test does
# not derive them from measurement.PROGRESS_KEYS.




















class TestMeasurementSession(unittest.TestCase):
    def setUp(self):
        self.session = MeasurementSession()

    def test_progress_contract_exposes_measurement_mode(self):
        self.assertIn(self.session.progress["mode"], ("fixed", "quality"))
        self.assertIn("phase", self.session.progress)
        self.assertIn("elapsed_sec", self.session.progress)

    def test_parallel_measurement_is_rejected_explicitly(self):
        previous_fix = state.app._last_fix
        async def scenario():
            publish_app_fix({"utc": "1", "lat": 50.0, "lon": 8.0})
            first = asyncio.create_task(self.session.collect(10))
            await asyncio.sleep(.05)
            with self.assertRaisesRegex(ValueError, "already running"):
                await self.session.collect(5)
            self.session.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await first
        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)

    def test_running_measurement_can_be_cancelled(self):
        previous_fix = state.app._last_fix
        fix = {"utc": "1", "lat": 50.0, "lon": 8.0, "alt": 100.0}

        async def scenario():
            publish_app_fix(fix)
            task = asyncio.create_task(self.session.collect(10))
            await asyncio.sleep(.05)
            self.assertTrue(self.session.progress["active"])
            self.assertEqual(self.session.cancel(), {"cancelled": True})
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await task

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)
        self.assertFalse(self.session.progress["active"])
        self.assertTrue(self.session.progress["cancelled"])

    def test_single_sample_action_waits_for_the_pending_gst(self):
        app = held_app()
        self.session = MeasurementSession(app)

        async def scenario():
            started = time.ticks_ms()
            task = asyncio.create_task(self.session.collect(1))
            await asyncio.sleep(.2)
            self.assertFalse(task.done())         # still waiting for the epoch's GST
            attach_gst(app)
            result = await task
            self.assertLess(time.ticks_diff(time.ticks_ms(), started), state.GST_GRACE_MS)
            return result

        result = asyncio.run(scenario())
        self.assertEqual(result["utc"], "120001.00")
        self.assertEqual(result["receiver_accuracy"]["horizontal_sigma_m"], .01)
        self.assertEqual(self.session.progress["phase"], "complete")
        self.assertFalse(self.session.progress["active"])

    def test_single_sample_wait_is_exclusive_and_can_be_cancelled(self):
        app = held_app()
        self.session = MeasurementSession(app)

        async def scenario():
            task = asyncio.create_task(self.session.collect(1))
            await asyncio.sleep(.1)
            self.assertTrue(self.session.progress["active"])
            with self.assertRaisesRegex(ValueError, "already running"):
                await self.session.collect(1)
            self.session.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await task

        asyncio.run(scenario())
        self.assertFalse(self.session.progress["active"])
        self.assertEqual(self.session.progress["phase"], "cancelled")

    def test_single_sample_wait_ends_after_the_grace_without_gst(self):
        clock = {"now": 200_000, "sleeps": 0}
        real_sleep = asyncio.sleep

        async def fake_sleep_ms(ms):
            clock["now"] += ms
            clock["sleeps"] += 1
            await real_sleep(0)

        with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]):
            app = held_app()
            started = clock["now"]
            self.session = MeasurementSession(app)
            with mock.patch.object(measurement.asyncio, "sleep_ms", fake_sleep_ms):
                result = asyncio.run(self.session.collect(1))
        self.assertEqual(result["utc"], "120001.00")
        self.assertNotIn("receiver_accuracy", result)
        self.assertEqual(clock["now"] - started, state.GST_GRACE_MS)
        self.assertEqual(clock["sleeps"], state.GST_GRACE_MS // 50)
        self.assertEqual(self.session.progress["phase"], "complete")
        self.assertFalse(self.session.progress["active"])

    def test_single_sample_refuses_a_fix_that_went_stale_while_the_loop_stalled(self):
        clock = {"now": 200_000}
        real_sleep = asyncio.sleep
        app_ref = {}

        async def stalled_sleep_ms(ms):
            clock["now"] += 100
            attach_gst(app_ref["app"])                # GST arrives in time ...
            clock["now"] += 3400                      # ... but the loop resumes late
            await real_sleep(0)

        with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]):
            app = app_ref["app"] = held_app()
            self.session = MeasurementSession(app)
            with mock.patch.object(measurement.asyncio, "sleep_ms", stalled_sleep_ms):
                with self.assertRaisesRegex(ValueError, "stale"):
                    asyncio.run(self.session.collect(1))
        self.assertEqual(self.session.progress["phase"], "failed")
        self.assertFalse(self.session.progress["active"])

    def test_single_sample_does_not_wait_during_a_gst_dropout(self):
        clock = {"now": 300_000, "sleeps": 0}
        real_sleep = asyncio.sleep

        async def fake_sleep_ms(ms):
            clock["now"] += ms
            clock["sleeps"] += 1
            await real_sleep(0)

        with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]):
            app = held_app()                          # hold from 120001.00
            with mock.patch("tracking.tracker") as tracker:
                tracker.enqueue_fix.return_value = False
                for utc in ("120002.00", "120003.00"):
                    clock["now"] += 1000
                    app.update_fix(dict(GGA, utc=utc))
            self.assertEqual(app.gate_state()["quality"]["reasons"], ["gst_required"])
            self.session = MeasurementSession(app)
            with mock.patch.object(measurement.asyncio, "sleep_ms", fake_sleep_ms):
                result = asyncio.run(self.session.collect(1))
        self.assertEqual(result["utc"], "120003.00")
        self.assertEqual(clock["sleeps"], 0)

    def test_counts_distinct_gnss_samples(self):
        previous_fix = state.app._last_fix
        fix = exact_fix({"utc": "120000.00", "lat": 50.0, "lon": 8.0, "alt": 100.0,
                         "qual": 4, "sats": 20, "hdop": 0.6, "correction_age_sec": 1.0,
                         "fix_status_text": "RTK_FIXED",
                         "receiver_accuracy": {"horizontal_sigma_m": .01,
                                               "altitude_sigma_m": .02}})

        async def scenario():
            publish_app_fix(dict(fix))
            task = asyncio.create_task(self.session.collect(3))
            await collected(self.session, 1)
            self.assertTrue(self.session.progress["active"])
            self.assertEqual(self.session.progress["collected"], 1)
            for index in (1, 2):
                await collected(self.session, index)
                publish_app_fix(exact_fix(dict(fix, utc="12000%d.00" % index,
                                                     lat=50.0 + index * 0.000001)))
            await collected(self.session, 3)
            result = await task
            self.assertEqual(result["accuracy_observation"]["samples"], 3)
            self.assertIn("duration_sec", result["accuracy_observation"])

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)
        self.assertFalse(self.session.progress["active"])
        self.assertEqual(self.session.progress["collected"], 3)
        self.assertEqual(self.session.progress["total"], 3)

    def test_distinct_samples_are_told_apart_by_e8_fields(self):
        previous_fix = state.app._last_fix
        fix = {"utc": "120000.00", "lat": 50.0, "lon": 8.0, "alt": 100.0,
               "lat_e8": 5000000000, "lon_e8": 800000000, "alt_mm": 100000,
               "qual": 4, "sats": 20, "hdop": 0.6, "correction_age_sec": 1.0,
               "fix_status_text": "RTK_FIXED",
               "receiver_accuracy": {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}}

        async def scenario():
            publish_app_fix(dict(fix))
            task = asyncio.create_task(self.session.collect(3))
            for index in (1, 2):
                await collected(self.session, index)
                # Same float position, same UTC: only the exact field moves.
                publish_app_fix(dict(fix, lat_e8=5000000000 + index))
            await collected(self.session, 3)
            result = await task
            self.assertEqual(result["accuracy_observation"]["samples"], 3)
            self.assertEqual(result["lat_e8"], 5000000001)

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)

    def test_samples_differing_only_in_the_exact_longitude_are_told_apart(self):
        previous_fix = state.app._last_fix
        fix = {"utc": "120000.00", "lat": 50.0, "lon": 8.0, "alt": 100.0,
               "lat_e8": 5000000000, "lon_e8": 800000000, "alt_mm": 100000,
               "qual": 4, "sats": 20, "hdop": 0.6, "correction_age_sec": 1.0,
               "fix_status_text": "RTK_FIXED",
               "receiver_accuracy": {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}}

        async def scenario():
            publish_app_fix(dict(fix))
            task = asyncio.create_task(self.session.collect(2))
            await collected(self.session, 1)
            # Same UTC, same latitude, same floats: only the exact longitude moves.
            publish_app_fix(dict(fix, lon_e8=800000002))
            await collected(self.session, 2)
            result = await task
            self.assertEqual(result["accuracy_observation"]["samples"], 2)
            self.assertEqual(result["lon_e8"], 800000001)

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)

    def test_samples_without_exact_fields_are_not_collected(self):
        # Floats alone no longer pass the gate, so nothing is collected and the
        # failure names the gate reason instead of failing later at storage.
        session = MeasurementSession(FakeReceiver(last_fix=dict(
            GGA, utc="1", lat_e8=None, lon_e8=None, receiver_accuracy=dict(GST))))
        with fake_clock(100_000):
            with self.assertRaisesRegex(
                    ValueError, r"^Not enough valid GNSS samples were received: .*no_position"):
                asyncio.run(session.collect(2))
        self.assertEqual(session.progress["collected"], 0)

    def test_not_enough_samples_names_the_reason_codes(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(
            GGA, utc="1", lat_e8=None, lon_e8=None, receiver_accuracy=dict(GST))))
        with fake_clock(100_000):
            with self.assertRaises(tracking.MeasurementRejected) as caught:
                asyncio.run(session.collect(2))
        self.assertIsInstance(caught.exception, ValueError)
        self.assertTrue(caught.exception.reasons)
        self.assertEqual(caught.exception.reasons, tuple(session.progress["waiting_reasons"]))
        self.assertTrue(str(caught.exception).startswith(
            "Not enough valid GNSS samples were received: "))

    def test_waits_for_same_epoch_gst_before_counting_sample(self):
        previous_fix = state.app._last_fix
        base = exact_fix({"utc": "1", "lat": 50.0, "lon": 8.0, "alt": 100.0,
                          "qual": 4, "sats": 20, "hdop": .6,
                          "correction_age_sec": 1.0, "fix_status_text": "RTK_FIXED"})
        accuracy = {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}

        async def scenario():
            publish_app_fix(dict(base))
            task = asyncio.create_task(self.session.collect(2))
            await asyncio.sleep(.05)
            self.assertEqual(self.session.progress["collected"], 0)
            self.assertIn("gst_required", self.session.progress["waiting_reasons"])
            publish_app_fix(dict(base, receiver_accuracy=accuracy))
            await asyncio.sleep(.3)
            self.assertEqual(self.session.progress["collected"], 1)
            publish_app_fix(exact_fix(dict(base, utc="2", lat=50.0000001,
                                                 receiver_accuracy=accuracy)))
            await asyncio.sleep(.3)
            result = await task
            self.assertEqual(result["receiver_accuracy"]["samples"], 2)

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)

    def test_reports_running_sigma_and_altitude_means(self):
        previous_fix = state.app._last_fix
        base = exact_fix({"utc": "1", "lat": 50.0, "lon": 8.0, "alt": 100.0,
                          "qual": 4, "sats": 20, "hdop": .6,
                          "receiver_accuracy": {"horizontal_sigma_m": .01,
                                                "altitude_sigma_m": .02}})
        async def scenario():
            publish_app_fix(dict(base))
            task = asyncio.create_task(self.session.collect(2))
            await asyncio.sleep(.05)
            publish_app_fix(exact_fix(dict(base, utc="2", alt=102.0,
                receiver_accuracy={"horizontal_sigma_m": .03,
                                   "altitude_sigma_m": .04})))
            await asyncio.sleep(.3)
            return await task
        try:
            result = asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)
        self.assertEqual(self.session.progress["mean_h_sigma_m"], .02)
        self.assertEqual(self.session.progress["mean_v_sigma_m"], .03)
        self.assertEqual(self.session.progress["mean_alt_m"], 101.0)
        # Worked by hand: horizontal (.01 + .03) / 2, vertical (.02 + .04) / 2.
        self.assertEqual(result["receiver_accuracy"],
                         {"source": "NMEA_GST", "samples": 2, "expected_samples": 2,
                          "horizontal_sigma_mean_m": .02, "horizontal_sigma_max_m": .03,
                          "vertical_sigma_mean_m": .03, "vertical_sigma_max_m": .04})

    def test_quality_mode_uses_a_rolling_window_until_spread_is_accepted(self):
        previous_fix = state.app._last_fix
        base = exact_fix({"utc": "0", "lat": 50.001, "lon": 8.001, "alt": 100.0,
                          "qual": 4, "sats": 20, "hdop": .6,
                          "correction_age_sec": 1.0, "fix_status_text": "RTK_FIXED",
                          "receiver_accuracy": {"horizontal_sigma_m": .01,
                                                "altitude_sigma_m": .02}})

        async def scenario():
            publish_app_fix(dict(base))
            task = asyncio.create_task(self.session.collect("quality"))
            await asyncio.sleep(.05)
            for index in range(1, 6):
                publish_app_fix(exact_fix(dict(base, utc=str(index),
                    lat=50.0 + index * .00000001,
                    lon=8.0 + index * .00000001)))
                await asyncio.sleep(.3)
            result = await task
            self.assertEqual(result["accuracy_observation"]["samples"], 5)
            self.assertLessEqual(
                result["accuracy_observation"]["horizontal_max_deviation_m"], .03)

        try:
            asyncio.run(scenario())
        finally:
            publish_app_fix(previous_fix)
        self.assertFalse(self.session.progress["active"])
        self.assertEqual(self.session.progress["mode"], "quality")
        self.assertIsNone(self.session.progress["total"])
        self.assertEqual(self.session.progress["collected"], 6)

    def test_quality_mode_uses_configured_window(self):
        previous_fix = state.app._last_fix
        previous_window = cfg.CONFIG.get("measurement_quality_window_samples")
        base = exact_fix({"utc": "0", "lat": 50.001, "lon": 8.001, "alt": 100.0,
                          "qual": 4, "sats": 20, "hdop": .6,
                          "correction_age_sec": 1.0, "fix_status_text": "RTK_FIXED",
                          "receiver_accuracy": {"horizontal_sigma_m": .01,
                                                "altitude_sigma_m": .02}})
        async def scenario():
            cfg.CONFIG["measurement_quality_window_samples"] = 3
            publish_app_fix(dict(base))
            task = asyncio.create_task(self.session.collect("quality"))
            await asyncio.sleep(.05)
            for index in range(1, 3):
                publish_app_fix(dict(base, utc=str(index)))
                await asyncio.sleep(.3)
            return await task
        try:
            result = asyncio.run(scenario())
            self.assertEqual(result["accuracy_observation"]["samples"], 3)
        finally:
            publish_app_fix(previous_fix)
            cfg.CONFIG["measurement_quality_window_samples"] = previous_window

    def test_single_sample_resets_live_means(self):
        previous_fix = state.app._last_fix
        publish_app_fix({"lat": 1, "lon": 2, "alt": 3})
        self.session.progress["mean_alt_m"] = 999
        try:
            asyncio.run(self.session.collect(1))
        finally:
            publish_app_fix(previous_fix)
        self.assertFalse(self.session.progress["active"])
        self.assertEqual(self.session.progress["total"], 1)
        self.assertIsNone(self.session.progress["mean_alt_m"])

    def assert_contract(self, progress):
        self.assertEqual(sorted(progress), sorted(EXPECTED_PROGRESS_KEYS))
        self.assertEqual(len(progress), 15)

    def test_progress_contract_by_state(self):
        with self.subTest(state="idle"):
            progress = MeasurementSession().progress
            self.assert_contract(progress)
            self.assertEqual(progress, {
                "active": False, "collected": 0, "total": 0, "mean_h_sigma_m": None,
                "mean_v_sigma_m": None, "mean_alt_m": None, "cancelled": False,
                "waiting_reasons": [], "rejected_samples": 0, "mode": "fixed",
                "phase": "idle", "elapsed_sec": 0, "samples": [],
                "limit_sec": None, "last_reject_reason": 0})

        fix = dict(GGA, utc="1", alt=100.0, receiver_accuracy=dict(GST))

        async def collecting():
            session = MeasurementSession(FakeReceiver(last_fix=dict(fix)))
            task = asyncio.create_task(session.collect(3))
            await collected(session, 1)
            progress = dict(session.progress)
            session.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await task
            return progress, dict(session.progress)

        progress, cancelled = asyncio.run(collecting())
        with self.subTest(state="collecting"):
            self.assert_contract(progress)
            self.assertIs(progress["active"], True)
            self.assertEqual(progress["collected"], 1)
            self.assertEqual(progress["total"], 3)
            self.assertEqual(progress["mean_h_sigma_m"], .01)
            self.assertEqual(progress["mean_v_sigma_m"], .02)
            self.assertEqual(progress["mean_alt_m"], 100.0)
            self.assertIs(progress["cancelled"], False)
            self.assertEqual(progress["waiting_reasons"], [])
            self.assertEqual(progress["rejected_samples"], 0)
            self.assertEqual(progress["mode"], "fixed")
            self.assertEqual(progress["phase"], "collecting")
            self.assertIsInstance(progress["elapsed_sec"], (int, float))
        with self.subTest(state="cancelled"):
            self.assert_contract(cancelled)
            self.assertIs(cancelled["active"], False)
            self.assertIs(cancelled["cancelled"], True)
            self.assertEqual(cancelled["phase"], "cancelled")

        async def quality():
            session = MeasurementSession(FakeReceiver(last_fix=dict(fix)))
            task = asyncio.create_task(session.collect("quality"))
            await asyncio.sleep(.05)
            progress = dict(session.progress)
            session.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await task
            return progress

        progress = asyncio.run(quality())
        with self.subTest(state="quality"):
            self.assert_contract(progress)
            self.assertIsNone(progress["total"])
            self.assertEqual(progress["mode"], "quality")
            self.assertIn(progress["phase"], ("waiting_fix", "collecting"))

        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1")))
        with fake_clock(100_000):
            with self.assertRaisesRegex(ValueError, "Not enough valid GNSS samples"):
                asyncio.run(session.collect(2))
        with self.subTest(state="failed"):
            progress = session.progress
            self.assert_contract(progress)
            self.assertIs(progress["active"], False)
            self.assertEqual(progress["phase"], "failed")
            self.assertEqual(progress["collected"], 0)
            self.assertEqual(progress["total"], 2)
            self.assertEqual(progress["waiting_reasons"], ["gst_required"])
            self.assertEqual(progress["rejected_samples"], 1)
            self.assertIsInstance(progress["waiting_reasons"], list)
            self.assertIsInstance(progress["rejected_samples"], int)

        async def complete():
            receiver = FakeReceiver(last_fix=dict(fix))
            session = MeasurementSession(receiver)
            task = asyncio.create_task(session.collect(2))
            await collected(session, 1)
            receiver.last_fix = exact_fix(dict(fix, utc="2", lat=fix["lat"] + 1e-6))
            await task
            return session.progress

        progress = asyncio.run(complete())
        with self.subTest(state="complete"):
            self.assert_contract(progress)
            self.assertIs(progress["active"], False)
            self.assertEqual(progress["phase"], "complete")
            self.assertEqual(progress["collected"], 2)
            self.assertEqual(progress["total"], 2)

    def test_fixed_mode_success_reports_complete(self):
        fix = dict(GGA, utc="1", receiver_accuracy=dict(GST))
        receiver = FakeReceiver(last_fix=dict(fix))
        session = MeasurementSession(receiver)

        async def scenario():
            task = asyncio.create_task(session.collect(2))
            await collected(session, 1)
            receiver.last_fix = exact_fix(dict(fix, utc="2", lat=fix["lat"] + 1e-6))
            return await task

        result = asyncio.run(scenario())
        self.assertEqual(result["accuracy_observation"]["samples"], 2)
        self.assertIs(session.progress["active"], False)
        self.assertEqual(session.progress["phase"], "complete")
        self.assertEqual(session.progress["collected"], 2)
        self.assertEqual(session.progress["total"], 2)

    def test_sample_marker_uses_the_exact_fields_only(self):
        self.assertEqual(sample_marker({"utc": "1", "lat": 50.0, "lon": 8.0,
                                        "lat_e8": 5000000000, "lon_e8": None}),
                         ("1", 5000000000, None))
        self.assertEqual(sample_marker({"utc": "1", "lat": 50.0, "lon": 8.0}),
                         ("1", None, None))
        self.assertEqual(sample_marker({"utc": "1", "lat": 50.0, "lon": 8.0,
                                        "lat_e8": 0, "lon_e8": 0}), ("1", 0, 0))
        self.assertEqual(sample_marker({}), (None, None, None))

    def test_fixed_mode_fails_after_the_deadline_naming_the_reasons(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1")))
        with fake_clock(100_000) as clock:
            with self.assertRaisesRegex(
                    ValueError, r"^Not enough valid GNSS samples were received: .*gst_required"):
                asyncio.run(session.collect(2))
        self.assertGreaterEqual(clock["now"] - 100_000, 15000)
        self.assertLessEqual(clock["now"] - 100_000, 15250)

    def test_rejected_samples_count_each_distinct_marker_once(self):
        receiver = FakeReceiver(last_fix=dict(GGA, utc="1"))
        session = MeasurementSession(receiver)

        def next_epoch_after_two_polls(clock):
            if clock["sleeps"] == 2:
                receiver.last_fix = dict(GGA, utc="2")

        with fake_clock(100_000, next_epoch_after_two_polls):
            with self.assertRaisesRegex(ValueError, "Not enough valid GNSS samples"):
                asyncio.run(session.collect(2))
        self.assertEqual(session.progress["rejected_samples"], 2)

    def test_sessions_are_independent(self):
        fix = dict(GGA, utc="1", receiver_accuracy=dict(GST))

        async def scenario():
            first = MeasurementSession(FakeReceiver(last_fix=dict(fix)))
            second = MeasurementSession(FakeReceiver(last_fix=dict(fix)))
            running = asyncio.create_task(first.collect(10))
            await asyncio.sleep(.05)
            self.assertTrue(first.active())
            result = await second.collect(1)
            self.assertEqual(result["utc"], "1")
            self.assertEqual(second.cancel(), {"cancelled": True})
            self.assertIs(first.progress["active"], True)
            first.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await running

        asyncio.run(scenario())


class TestSessionGeneration(unittest.TestCase):
    """A superseded measurement loop reports "cancelled" and writes nothing."""

    def test_snapshot_is_a_copy_of_the_progress(self):
        session = MeasurementSession()
        snapshot = session.snapshot()
        self.assertEqual(snapshot, session.progress)
        self.assertIsNot(snapshot, session.progress)
        snapshot["phase"] = "tampered"
        snapshot["waiting_reasons"] = ["x"]
        self.assertEqual(session.progress["phase"], "idle")
        self.assertEqual(session.progress["waiting_reasons"], [])

    def test_snapshot_copies_the_waiting_reasons(self):
        session = MeasurementSession()
        session.progress["waiting_reasons"] = ["gst_required"]
        snapshot = session.snapshot()
        snapshot["waiting_reasons"].append("tampered")
        self.assertEqual(session.progress["waiting_reasons"], ["gst_required"])

    def test_progress_keys_are_the_single_source_of_the_shape(self):
        self.assertEqual(list(measurement.PROGRESS_KEYS), EXPECTED_PROGRESS_KEYS)
        self.assertEqual(list(MeasurementSession().progress), EXPECTED_PROGRESS_KEYS)
        # Every session owns its own waiting_reasons list.
        first, second = MeasurementSession(), MeasurementSession()
        self.assertIsNot(first.progress["waiting_reasons"], second.progress["waiting_reasons"])

    def test_the_cleaner_fires_while_a_restarted_measurement_runs(self):
        receiver = FakeReceiver(last_fix=dict(GGA, utc="1"))      # no GST: never accepted
        session = MeasurementSession(receiver)
        real_sleep = asyncio.sleep

        async def quick(seconds):
            # Only the cleaner's 5 s wait is instant; nothing else may be sped up.
            await real_sleep(0 if seconds == 5 else seconds)

        async def scenario():
            first = asyncio.create_task(session.collect(10))
            await real_sleep(.05)
            session.cancel()                  # arms the cleaner (its 5 s wait is instant)
            second = asyncio.create_task(session.collect(10))
            # Let the cleaner and the new measurement run, then look at once.
            await real_sleep(0)
            await real_sleep(0)
            self.assertIs(session.progress["active"], True)
            self.assertEqual(session.progress["phase"], "waiting_fix")
            self.assertIs(session.progress["cancelled"], False)
            session.cancel()
            for task in (first, second):
                with self.assertRaisesRegex(ValueError, "cancelled"):
                    await task

        with mock.patch.object(measurement.asyncio, "sleep", quick):
            asyncio.run(scenario())

    def test_a_cancelled_loop_does_not_overwrite_the_next_measurement(self):
        receiver = FakeReceiver(last_fix=dict(GGA, utc="1"))      # no GST: never accepted
        session = MeasurementSession(receiver)

        async def scenario():
            first = asyncio.create_task(session.collect(10))
            await asyncio.sleep(.05)
            session.cancel()
            second = asyncio.create_task(session.collect(10))
            await asyncio.sleep(0)
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await first
            self.assertTrue(session.progress["active"])
            self.assertFalse(session.progress["cancelled"])
            self.assertEqual(session.progress["phase"], "waiting_fix")
            with self.assertRaisesRegex(ValueError, "already running"):
                await session.collect(1)
            session.cancel()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await second

        asyncio.run(scenario())

    def test_cancel_and_restart_as_the_deadline_expires(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1")))
        clock = {"now": 100_000}
        runs = {}
        real_sleep = asyncio.sleep

        async def scenario():
            # Events, not the order of the clock, decide who runs when.
            second_rejected, hold_second = asyncio.Event(), asyncio.Event()

            async def sleep_ms(ms):
                task = asyncio.current_task()
                if task is runs.get("second"):      # second run: held after its first rejection
                    second_rejected.set()
                    await hold_second.wait()
                    return
                clock["now"] += ms                  # only the first run advances the clock
                if "second" not in runs and clock["now"] - 100_000 >= 15000:
                    session.cancel()                # cancel + restart exactly at the deadline
                    runs["second"] = asyncio.create_task(session.collect(10))
                    await second_rejected.wait()    # second ran until its first rejection
                    runs["snapshot"] = copy.deepcopy(session.progress)
                await real_sleep(0)                 # wake the old loop

            with mock.patch.object(measurement.asyncio, "sleep_ms", sleep_ms):
                runs["first"] = asyncio.create_task(session.collect(2))
                with self.assertRaisesRegex(ValueError, r"^Measurement cancelled\.$"):
                    await runs["first"]
                self.assertEqual(session.progress, runs["snapshot"])
                self.assertIs(session.progress["active"], True)
                self.assertEqual(session.progress["total"], 10)
                self.assertEqual(session.progress["phase"], "waiting_fix")
                self.assertEqual(session.progress["rejected_samples"], 1)
                self.assertIs(session.progress["cancelled"], False)
                session.cancel()
                hold_second.set()
                with self.assertRaisesRegex(ValueError, "cancelled"):
                    await runs["second"]
                self.assertEqual(session.progress["phase"], "cancelled")

        with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]):
            asyncio.run(scenario())

    def test_cancel_as_the_gst_grace_expires_does_not_return_the_fix(self):
        session = MeasurementSession(FakeReceiver(pending_gst=True, last_fix=dict(GGA, utc="1")))
        clock = {"now": 100_000}
        real_sleep = asyncio.sleep

        async def sleep_ms(ms):
            clock["now"] += 50
            if clock["now"] - 100_000 == state.GST_GRACE_MS:
                session.cancel()                    # the wait would end with this round
            await real_sleep(0)

        with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]), \
                mock.patch.object(measurement.asyncio, "sleep_ms", sleep_ms):
            with self.assertRaisesRegex(ValueError, r"^Measurement cancelled\.$"):
                asyncio.run(session.collect(1))
        self.assertEqual(clock["now"] - 100_000, state.GST_GRACE_MS)
        self.assertEqual(session.progress["phase"], "cancelled")

    def test_cancelled_state_clears_unless_a_new_measurement_followed(self):
        session = MeasurementSession(
            FakeReceiver(last_fix=dict(GGA, utc="1", receiver_accuracy=dict(GST))))
        real_sleep = asyncio.sleep

        async def quick(_seconds):
            await real_sleep(0)

        async def scenario():
            session.cancel()
            self.assertEqual(session.progress["phase"], "cancelled")
            await real_sleep(.01)
            self.assertEqual(session.progress["phase"], "idle")
            self.assertIs(session.progress["cancelled"], False)
            session.cancel()
            await session.collect(1)
            await real_sleep(.01)
            self.assertEqual(session.progress["phase"], "complete")

        with mock.patch.object(measurement.asyncio, "sleep", quick):
            asyncio.run(scenario())


class TestRefusalTypes(unittest.TestCase):
    """Busy, stale and cancelled refusals carry a type and keep today's text (#128 T1)."""

    def test_busy_is_a_measurement_busy_value_error_with_todays_message(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1")))
        session.progress["active"] = True
        with self.assertRaises(ValueError) as caught:
            asyncio.run(session.collect(1))
        self.assertIsInstance(caught.exception, measurement.MeasurementBusy)
        self.assertEqual(str(caught.exception), "A measurement is already running.")
        self.assertIs(caught.exception.exclusive, False)
        self.assertIs(measurement.MeasurementBusy().exclusive, False)
        self.assertIs(measurement.MeasurementBusy(exclusive=True).exclusive, True)

    def test_stale_is_a_fix_stale_value_error_with_todays_message(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1"), stale=True))
        with self.assertRaises(ValueError) as caught:
            asyncio.run(session.collect(1))
        self.assertIsInstance(caught.exception, measurement.FixStale)
        self.assertEqual(str(caught.exception), "GNSS position is stale (no GGA for 0 s).")

    def test_cancel_raises_measurement_cancelled_with_todays_message(self):
        session = MeasurementSession(FakeReceiver(last_fix=dict(GGA, utc="1")))

        async def scenario():
            task = asyncio.create_task(session.collect(5))
            await asyncio.sleep(0)
            session.cancel()
            await task

        with fake_clock(100_000):
            with self.assertRaises(ValueError) as caught:
                asyncio.run(scenario())
        self.assertIsInstance(caught.exception, measurement.MeasurementCancelled)
        self.assertEqual(str(caught.exception), "Measurement cancelled.")
        changed = measurement.CaptureTargetChanged("The active project changed.", "capacity")
        self.assertIsInstance(changed, ValueError)
        self.assertEqual((str(changed), changed.result), ("The active project changed.", "capacity"))
        self.assertEqual(measurement.CaptureTargetChanged("x").result, "target")


class TestCaptureLimits(unittest.TestCase):
    """Every method of a waiting capture has a device deadline (#128 T2, D5-D7)."""

    def test_capture_limit_per_method(self):
        self.assertEqual(measurement.capture_limit(1), 0)
        for count in range(2, 31):
            self.assertEqual(measurement.capture_limit(count), max(15, 4 * count))
        self.assertEqual(measurement.capture_limit(5, True), 120)
        self.assertEqual(measurement.QUALITY_WAIT_LIMIT_SEC, 120)
        self.assertEqual(measurement.WAIT_SEC_MAX, 120)

    def test_wait_plus_method_never_exceeds_the_cap(self):
        methods = [(1, False)] + [(count, False) for count in range(2, 31)] + [(5, True)]
        for wait_sec in range(0, measurement.WAIT_SEC_MAX + 1):
            for count, quality in methods:
                self.assertLessEqual(wait_sec + measurement.capture_limit(count, quality),
                                     measurement.CAPTURE_CAP_SEC)
        self.assertEqual(measurement.CAPTURE_CAP_SEC, 240)

    def test_plain_limits_are_unchanged(self):
        limits = [measurement.measurement_limit(count) for count in range(1, 31)]
        self.assertIsNone(limits[0])
        self.assertEqual(limits[1:], [max(15, 4 * count) for count in range(2, 31)])
        self.assertTrue(all(measurement.measurement_limit(count, True) is None
                            for count in range(1, 31)))


class TestVirtualClock(unittest.TestCase):
    """Self-tests of the virtual clock the waiting-capture tests run on (#128 T7)."""

    def test_virtual_clock_wakes_overlapping_sleepers_in_order(self):
        woken = []

        async def sleeper(name, ms):
            await measurement.asyncio.sleep_ms(ms)
            woken.append((name, time.ticks_ms()))

        async def scenario(clock):
            tasks = [asyncio.create_task(sleeper(name, ms)) for name, ms in
                     (("c", 250), ("a", 100), ("b", 250), ("d", 0))]
            await clock.barrier()
            self.assertEqual(woken, [])
            await clock.advance(300)
            await asyncio.gather(*tasks)

        with VirtualClock(1000) as clock:
            asyncio.run(scenario(clock))
        self.assertEqual(woken, [("d", 1000), ("a", 1100), ("c", 1250), ("b", 1250)])

    def test_barrier_lets_woken_tasks_reach_their_next_sleep(self):
        passes = []

        async def loop():
            for _ in range(3):
                await asyncio.sleep(0)          # a few scheduler turns between sleeps
                await asyncio.sleep(0)
                passes.append(time.ticks_ms())
                await measurement.asyncio.sleep_ms(250)

        async def scenario(clock):
            task = asyncio.create_task(loop())
            await clock.barrier()
            self.assertEqual((passes, len(clock.sleepers)), ([5000], 1))
            await clock.advance(250)
            self.assertEqual((passes, len(clock.sleepers)), ([5000, 5250], 1))
            await clock.advance(500)
            await task

        with VirtualClock(5000) as clock:
            asyncio.run(scenario(clock))
        self.assertEqual(passes, [5000, 5250, 5500])


class TestCaptureReservation(unittest.TestCase):
    """One waiting capture holds the session from admission to its release (#128 T7, D11, D12)."""

    def session(self, fix=None):
        return MeasurementSession(FakeReceiver(last_fix=fix or dict(GGA, utc="1")))

    def test_wait_begin_refuses_any_running_or_inflight_run_exclusively(self):
        session = self.session()
        plain = session.begin(0, None)
        with self.assertRaises(measurement.MeasurementBusy) as caught:
            session.begin(30, "r1")
        self.assertIs(caught.exception.exclusive, True)
        session.release(plain)
        token = session.begin(30, "r1")
        with self.assertRaises(measurement.MeasurementBusy) as caught:
            session.begin(30, "r2")
        self.assertIs(caught.exception.exclusive, True)
        session.release(token)
        session.progress["active"] = True               # a run that did not begin()
        with self.assertRaises(measurement.MeasurementBusy) as caught:
            session.begin(30, "r3")
        self.assertIs(caught.exception.exclusive, True)
        session.progress["active"] = False
        session.release(session.begin(30, "r4"))

    def test_wait_begin_refuses_the_same_request_id_in_flight(self):
        session = self.session()
        self.assertIsNone(session.in_flight_request_id())
        token = session.begin(30, "same")
        self.assertEqual(session.in_flight_request_id(), "same")
        with self.assertRaises(measurement.MeasurementBusy) as caught:
            session.begin(30, "same")
        self.assertIs(caught.exception.exclusive, True)
        self.assertEqual(str(caught.exception), "A measurement is already running.")
        session.release(token)
        self.assertIsNone(session.in_flight_request_id())

    def test_plain_begin_is_refused_only_by_a_wait_run(self):
        session = self.session()
        first, second = session.begin(0, None), session.begin(0, "p2")
        session.progress["active"] = True               # today's collect refuses it later
        third = session.begin(0, None)
        session.progress["active"] = False
        for token in (first, second, third):
            session.release(token)
        token = session.begin(5, "w")
        with self.assertRaises(measurement.MeasurementBusy) as caught:
            session.begin(0, None)
        self.assertIs(caught.exception.exclusive, False)
        session.release(token)
        session.release(token)                           # a second release changes nothing
        session.release(session.begin(0, None))

    def test_holds_request_covers_plain_and_wait_reservations(self):
        session = self.session()
        plain, anonymous = session.begin(0, "p1"), session.begin(0, None)
        self.assertEqual((session.holds_request("p1"), session.holds_request(None),
                          session.holds_request("w1")), (True, False, False))
        session.release(plain)
        session.release(anonymous)
        self.assertFalse(session.holds_request("p1"))
        token = session.begin(30, "w1")
        self.assertTrue(session.holds_request("w1"))
        session.release(token)
        self.assertFalse(session.holds_request("w1"))

    def test_a_failed_token_allocation_changes_no_reservation(self):
        session = self.session()
        for wait_sec in (0, 30):
            with self.subTest(wait_sec=wait_sec), \
                    mock.patch.object(measurement, "_Hold", side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    session.begin(wait_sec, "r1")
            self.assertEqual((session._plain_holders, session._wait_holder,
                              session._plain_pending), (0, None, None))
        session.release(session.begin(30, "r2"))           # a wait is admitted again
        session.release(session.begin(0, None))

    def test_wait_run_stays_active_until_release(self):
        session = self.session()

        async def scenario(clock):
            token = session.begin(1, "r1")
            task = asyncio.create_task(session.collect(1, 1, token=token))
            await clock.barrier()
            self.assertIs(session.active(), True)
            self.assertEqual((session.progress["phase"], session.progress["limit_sec"]),
                             ("waiting_fix", 1))
            await clock.run_until(task.done, 5000)
            with self.assertRaises(MeasurementRejected):
                task.result()
            self.assertIs(session.active(), True)        # the outcome is not yet released
            self.assertEqual(session.progress["phase"], "failed")
            session.release(token, False)
            self.assertIs(session.active(), False)
            self.assertEqual(session.progress["phase"], "failed")

        with VirtualClock() as clock:
            asyncio.run(scenario(clock))
        token = session.begin(1, "r2")
        session.progress["phase"] = "complete"
        token.generation = session.generation()
        session.progress["active"] = True
        session.release(token, True)
        self.assertEqual((session.active(), session.progress["phase"]), (False, "complete"))

    def test_release_and_finalizer_never_overwrite_cancelled(self):
        session = self.session()

        async def scenario(clock):
            token = session.begin(30, "r1")
            task = asyncio.create_task(session.collect(5, 30, token=token))
            await clock.advance(1000)
            session.cancel()
            await clock.run_until(task.done, 1000)
            with self.assertRaises(measurement.MeasurementCancelled):
                task.result()
            session.release(token, False)
            self.assertEqual((session.active(), session.progress["phase"],
                              session.progress["cancelled"]), (False, "cancelled", True))
            session.release(token, True)
            self.assertEqual(session.progress["phase"], "cancelled")

        with VirtualClock() as clock:
            asyncio.run(scenario(clock))

    def test_release_ignores_a_later_generation(self):
        session = self.session(dict(GGA, utc="1", receiver_accuracy=dict(GST)))

        async def scenario(clock):
            token = session.begin(30, "r1")
            task = asyncio.create_task(session.collect(5, 30, token=token))
            await clock.advance(500)
            session.cancel()
            await clock.run_until(task.done, 1000)
            session._wait_holder = None                   # a later plain run starts
            later = asyncio.create_task(session.collect(1))
            await clock.run_until(later.done, 1000)
            snapshot = session.snapshot(full=True)
            session.release(token, False)
            self.assertEqual(session.snapshot(full=True), snapshot)
            self.assertEqual(snapshot["phase"], "complete")

        with VirtualClock() as clock:
            asyncio.run(scenario(clock))

    def test_task_cancel_while_waiting_releases_and_reports_failed(self):
        session = self.session()

        async def handler(token):
            try:
                return await session.collect(1, 60, token=token)
            finally:
                session.release(token, False)

        async def scenario(clock):
            token = session.begin(60, "r1")
            task = asyncio.create_task(handler(token))
            await clock.advance(2000)
            self.assertIs(session.active(), True)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual((session.active(), session.progress["phase"],
                              session.in_flight_request_id()), (False, "failed", None))
            session.release(session.begin(5, "r2"))

        with VirtualClock() as clock:
            asyncio.run(scenario(clock))


def accepted_fix(index, **changes):
    """An exact RTK fixed fix with its GST; index makes the sample marker distinct."""
    fix = dict(GGA, utc="1300%02d.00" % index, lat=50.0 + index * 1e-7,
               receiver_accuracy=dict(GST))
    fix.update(changes)
    return exact_fix(fix)


def run_wait(session, samples, wait_sec, script=(), limit_ms=300_000, guard=None,
             start=100_000):
    """Run one waiting capture on a virtual clock; script holds (at_ms, action) steps.

    Returns (result or exception, token, clock, snapshots by step time)."""
    seen = {}

    async def scenario(clock):
        token = session.begin(wait_sec, "r1")
        task = asyncio.create_task(session.collect(samples, wait_sec, guard=guard,
                                                   token=token))
        await clock.barrier()
        for at_ms, action in script:
            await clock.advance(start + at_ms - clock.now)
            action()
            seen[at_ms] = copy.deepcopy(session.progress)
        await clock.run_until(task.done, limit_ms)
        try:
            return task.result(), token
        except Exception as error:
            return error, token

    with VirtualClock(start) as clock:
        outcome, token = asyncio.run(scenario(clock))
    return outcome, token, clock, seen


class TestWaitWindow(unittest.TestCase):
    """A waiting single capture: the device waits for the gate (#128 T8, D3, D4, D18, D19, D42)."""

    def test_single_waits_and_returns_the_first_accepted_version(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        good = dict(accepted_fix(2), _verdict="stale private key", _stamps={"x": 1})
        outcome, token, clock, seen = run_wait(session, 1, 20, [
            (2900, lambda: setattr(receiver, "last_fix", good))])
        self.assertNotIsInstance(outcome, Exception)
        self.assertEqual(outcome["utc"], good["utc"])
        self.assertNotIn("_stamps", outcome)
        self.assertEqual(outcome["_verdict"][2], "measurement")
        self.assertIs(outcome["_verdict"][1]["accepted"], True)
        self.assertEqual(seen[2900]["phase"], "waiting_fix")
        self.assertEqual(seen[2900]["waiting_reasons"], ["too_few_satellites"])
        progress = session.progress
        self.assertEqual((progress["active"], progress["phase"], progress["collected"],
                          progress["limit_sec"], progress["rejected_samples"]),
                         (True, "complete", 1, 20, 1))
        self.assertEqual(progress["waiting_reasons"], [])
        self.assertEqual(time.ticks_diff(token.t_open, token.t0), 3000)
        self.assertEqual(session.waited_ms(token, clock.now), 3000)
        self.assertEqual(progress["elapsed_sec"], 3.0)
        self.assertEqual(progress["samples"], [(3, 4, .01, .02)])   # counted from admission

    def test_single_times_out_after_wait_sec(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        outcome, token, clock, _seen = run_wait(session, 1, 5)
        self.assertIsInstance(outcome, MeasurementRejected)
        self.assertEqual(outcome.measurement_refusal,
                         ("timeout", 5, 0, 1, ("too_few_satellites",), "waiting_fix"))
        self.assertEqual(str(outcome),
                         "Not enough valid GNSS samples were received: too_few_satellites.")
        self.assertEqual(outcome.reasons, ("too_few_satellites",))
        self.assertEqual(clock.now - 100_000, 5000)
        self.assertEqual((session.progress["phase"], session.progress["active"],
                          session.progress["elapsed_sec"]), ("failed", True, 4.7))
        self.assertIsNone(token.t_open)

    def test_stale_or_missing_fix_is_a_waiting_reason(self):
        receiver = FakeReceiver()
        session = MeasurementSession(receiver)
        no_fix = tracking.quality_check(None)["reasons"]
        self.assertIn("no_position", no_fix)

        def stale_fix():
            receiver.last_fix = accepted_fix(1)
            receiver.stale = True

        def fresh():
            receiver.stale = False
            receiver.last_fix = accepted_fix(2)

        outcome, _token, _clock, seen = run_wait(session, 1, 30, [
            (1000, lambda: None), (2000, stale_fix), (3000, fresh)])
        self.assertEqual(seen[1000]["waiting_reasons"], no_fix)
        self.assertEqual(seen[2000]["waiting_reasons"], no_fix)
        self.assertEqual((seen[2000]["phase"], seen[2000]["rejected_samples"]),
                         ("waiting_fix", 0))
        self.assertEqual(outcome["utc"], accepted_fix(2)["utc"])

    def test_bare_gst_version_is_not_a_rejection(self):
        bare = dict(accepted_fix(1))
        del bare["receiver_accuracy"]
        receiver = FakeReceiver()
        receiver.publish(bare, pending_gst=True)
        session = MeasurementSession(receiver)
        outcome, _token, _clock, seen = run_wait(session, 1, 30, [
            (1000, lambda: None), (1500, receiver.revise_gst)])
        self.assertEqual(seen[1000]["waiting_reasons"], ["gst_required"])
        self.assertEqual((seen[1000]["rejected_samples"], seen[1000]["last_reject_reason"]),
                         (0, 0))
        self.assertEqual(outcome["receiver_accuracy"], GST)
        self.assertEqual(session.progress["rejected_samples"], 0)

    def test_admission_on_pending_gst_times_out_with_gst_required(self):
        bare = dict(accepted_fix(1))
        del bare["receiver_accuracy"]
        receiver = FakeReceiver()
        receiver.publish(bare, pending_gst=True)
        session = MeasurementSession(receiver)
        outcome, _token, _clock, _seen = run_wait(session, 1, 1)
        self.assertEqual(outcome.measurement_refusal,
                         ("timeout", 1, 0, 1, ("gst_required",), "waiting_fix"))
        self.assertEqual(outcome.reasons, ("gst_required",))
        self.assertEqual(session.progress["rejected_samples"], 0)
        # A held bare version over existing reasons leaves them (D42).
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        outcome, _token, _clock, _seen = run_wait(session, 1, 2, [
            (500, lambda: receiver.publish(bare, pending_gst=True))])
        self.assertEqual(outcome.reasons, ("too_few_satellites",))

    def test_waiting_reasons_object_is_kept_while_reasons_repeat(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        objects = []

        def remember():
            objects.append(session.progress["waiting_reasons"])

        def republish(index):
            def step():
                remember()
                receiver.last_fix = dict(accepted_fix(index), sats=3)
            return step

        _outcome, _token, _clock, _seen = run_wait(session, 1, 3, [
            (500, republish(2)), (1000, republish(3)), (1500, remember)])
        self.assertEqual(objects[0], ["too_few_satellites"])
        self.assertTrue(all(item is objects[0] for item in objects))
        self.assertEqual(session.progress["rejected_samples"], 3)

    def test_quality_check_runs_once_per_fix_version(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        with mock.patch.object(measurement, "quality_check",
                               wraps=measurement.quality_check) as judge:
            run_wait(session, 1, 3, [
                (2000, lambda: setattr(receiver, "last_fix", dict(accepted_fix(2), sats=3)))])
        self.assertEqual(judge.call_count, 2)
        self.assertEqual(receiver.gate_state_calls, 0)     # no bare version was judged


def publisher(receiver, fix):
    return lambda: setattr(receiver, "last_fix", fix)


class TestWaitMethodWindows(unittest.TestCase):
    """After the gate opens, the method runs in its own window (#128 T9, D5, D6, D8, D9, D41, D52)."""

    def test_fixed_window_starts_at_gate_open(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        script = [(9900, publisher(receiver, accepted_fix(2))), (10_100, lambda: None)]
        script += [(10_100 + 250 * step, publisher(receiver, accepted_fix(3 + step)))
                   for step in range(1, 5)]
        outcome, token, _clock, seen = run_wait(session, 5, 60, script)
        opened = seen[10_100]
        self.assertEqual((opened["phase"], opened["limit_sec"], opened["elapsed_sec"],
                          opened["collected"], opened["total"]), ("collecting", 20, 0, 1, 5))
        self.assertEqual(time.ticks_diff(token.t_open, token.t0), 10_000)
        self.assertEqual(outcome["accuracy_observation"]["samples"], 5)
        self.assertEqual(session.progress["phase"], "complete")
        self.assertEqual(session.progress["collected"], 5)
        self.assertEqual([row[0] for row in session.progress["samples"]], [0, 0, 0, 1, 1])

    def test_return_to_waiting_does_not_reuse_the_allowance(self):
        receiver = FakeReceiver(last_fix=accepted_fix(1))
        session = MeasurementSession(receiver)
        outcome, token, _clock, seen = run_wait(session, 5, 60, [
            (100, publisher(receiver, dict(accepted_fix(2), sats=3))), (1100, lambda: None),
            (1150, publisher(receiver, accepted_fix(3))), (1300, lambda: None)])
        self.assertEqual((seen[1100]["phase"], seen[1100]["limit_sec"], seen[1100]["elapsed_sec"],
                          seen[1100]["collected"]), ("waiting_fix", 20, 1.0, 1))
        self.assertEqual((seen[1300]["phase"], seen[1300]["collected"]), ("collecting", 2))
        self.assertEqual(outcome.measurement_refusal[1], 20)
        self.assertEqual(outcome.measurement_refusal[5], "collecting")
        self.assertEqual(time.ticks_diff(token.t_open, token.t0), 0)

    def test_fixed_window_timeout_facts_say_collecting(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        outcome, token, clock, _seen = run_wait(session, 5, 60, [
            (1900, publisher(receiver, accepted_fix(2))),
            (2100, publisher(receiver, dict(accepted_fix(3), sats=3)))])
        self.assertEqual(outcome.measurement_refusal,
                         ("timeout", 20, 1, 5, ("too_few_satellites",), "collecting"))
        self.assertEqual(outcome.reasons, ("too_few_satellites",))
        self.assertEqual(clock.now - 100_000, 22_000)
        self.assertEqual(session.progress["elapsed_sec"], 19.7)

    def test_method_timeout_right_after_an_accepted_sample_has_empty_reasons(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        outcome, _token, _clock, _seen = run_wait(session, 3, 60, [
            (1900, publisher(receiver, accepted_fix(2)))])
        self.assertEqual(outcome.reasons, ())
        self.assertEqual(str(outcome), "Not enough valid GNSS samples were received.")
        self.assertEqual(outcome.measurement_refusal,
                         ("timeout", 15, 1, 3, ("too_few_satellites",), "collecting"))

    def test_quality_window_is_120_s_from_gate_open(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        session = MeasurementSession(receiver)
        with mock.patch.dict(cfg.CONFIG, {"measurement_quality_window_samples": 3}):
            outcome, token, clock, seen = run_wait(session, "quality", 30, [
                (4900, publisher(receiver, accepted_fix(2))), (5100, lambda: None)])
        self.assertEqual((seen[5100]["limit_sec"], seen[5100]["total"], seen[5100]["mode"],
                          seen[5100]["phase"]), (120, None, "quality", "collecting"))
        self.assertEqual(clock.now - 100_000, 125_000)
        self.assertEqual(outcome.measurement_refusal[:4], ("timeout", 120, 1, 3))
        self.assertEqual(outcome.measurement_refusal[5], "collecting")

    def test_quality_timeout_facts_carry_window_total_and_fill(self):
        receiver = FakeReceiver(last_fix=accepted_fix(1))
        session = MeasurementSession(receiver)
        far = [accepted_fix(2, lat=50.001), accepted_fix(3, lat=50.002)]
        with mock.patch.dict(cfg.CONFIG, {"measurement_quality_window_samples": 3}):
            outcome, _token, _clock, seen = run_wait(session, "quality", 30, [
                (100, publisher(receiver, far[0])), (350, publisher(receiver, far[1])),
                (600, lambda: None)])
        self.assertEqual(seen[600]["waiting_reasons"], ["horizontal_spread_too_high"])
        self.assertEqual(seen[600]["phase"], "checking_spread")
        self.assertEqual(outcome.measurement_refusal,
                         ("timeout", 120, 3, 3, ("horizontal_spread_too_high",), "collecting"))
        self.assertEqual(session.progress["last_reject_reason"],
                         measurement.reason_code("horizontal_spread_too_high"))

    def test_rejected_spread_keeps_collecting_in_the_same_window(self):
        receiver = FakeReceiver(last_fix=accepted_fix(1, lat=50.001))
        session = MeasurementSession(receiver)
        close = [accepted_fix(index) for index in (3, 4, 5)]
        with mock.patch.dict(cfg.CONFIG, {"measurement_quality_window_samples": 3}):
            outcome, token, _clock, seen = run_wait(session, "quality", 30, [
                (100, publisher(receiver, close[0])), (350, publisher(receiver, close[1])),
                (600, lambda: None), (2100, publisher(receiver, close[2]))])
        self.assertEqual(seen[600]["waiting_reasons"], ["horizontal_spread_too_high"])
        self.assertNotIsInstance(outcome, Exception)
        self.assertEqual(outcome["accuracy_observation"]["samples"], 3)
        self.assertEqual(time.ticks_diff(token.t_open, token.t0), 0)
        self.assertEqual((session.progress["limit_sec"], session.progress["collected"],
                          session.progress["phase"]), (120, 4, "complete"))

    def test_repeated_gst_revisions_count_one_sample(self):
        receiver = FakeReceiver(last_fix=accepted_fix(1))
        session = MeasurementSession(receiver)
        with mock.patch.object(measurement, "quality_check",
                               wraps=measurement.quality_check) as judge:
            outcome, _token, _clock, _seen = run_wait(session, 2, 30, [
                (100, receiver.revise_gst), (350, receiver.revise_gst),
                (600, receiver.revise_gst), (850, publisher(receiver, accepted_fix(2)))])
        self.assertEqual(outcome["accuracy_observation"]["samples"], 2)
        self.assertEqual(session.progress["collected"], 2)
        # Judged: the first marker once, the second marker once, and the average none here.
        self.assertEqual(judge.call_count, 2)

    def test_average_carries_no_verdict(self):
        private = {"_verdict": ("old", {}, "measurement"), "_stamps": {"ntrip_mount": "M"}}
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), **private))
        session = MeasurementSession(receiver)
        outcome, _token, _clock, _seen = run_wait(session, 2, 30, [
            (100, publisher(receiver, dict(accepted_fix(2), **private)))])
        self.assertEqual([key for key in outcome if key.startswith("_")], [])

    def test_stale_in_method_window_refuses_as_today(self):
        receiver = FakeReceiver(last_fix=accepted_fix(1))
        session = MeasurementSession(receiver)
        outcome, _token, _clock, _seen = run_wait(session, 5, 30, [
            (100, lambda: setattr(receiver, "stale", True))])
        self.assertIsInstance(outcome, measurement.FixStale)
        self.assertEqual(str(outcome), "GNSS position is stale (no GGA for 0 s).")
        self.assertEqual(session.progress["phase"], "failed")


TICKS_PERIOD = 1 << 30


def device_ticks_diff(a, b):
    half = TICKS_PERIOD // 2
    return ((a - b + half) & (TICKS_PERIOD - 1)) - half


def device_ticks_add(a, b):
    return (a + b) & (TICKS_PERIOD - 1)


class TestWaitRaces(unittest.TestCase):
    """Within one pass: cancel > deadline > target change > judgement (#128 T10, D3, D14, D43)."""

    def closed(self):
        receiver = FakeReceiver(last_fix=dict(accepted_fix(1), sats=3))
        return receiver, MeasurementSession(receiver)

    def test_cancel_on_the_deadline_tick_wins(self):
        receiver, session = self.closed()
        outcome, _token, clock, _seen = run_wait(session, 1, 5, [(4990, session.cancel)])
        self.assertIsInstance(outcome, measurement.MeasurementCancelled)
        self.assertEqual(clock.now - 100_000, 5000)
        receiver = FakeReceiver(last_fix=accepted_fix(1))
        session = MeasurementSession(receiver)                 # opens at once: L = 15 s
        outcome, _token, clock, _seen = run_wait(session, 2, 5, [(14_990, session.cancel)])
        self.assertIsInstance(outcome, measurement.MeasurementCancelled)
        self.assertEqual(clock.now - 100_000, 15_000)
        self.assertEqual(session.progress["phase"], "cancelled")

    def test_accepted_fix_on_the_deadline_tick_times_out(self):
        receiver, session = self.closed()
        outcome, token, _clock, _seen = run_wait(session, 1, 5, [
            (4990, publisher(receiver, accepted_fix(2)))])
        self.assertIsInstance(outcome, MeasurementRejected)
        self.assertEqual(outcome.measurement_refusal[5], "waiting_fix")
        self.assertIsNone(token.t_open)

    def test_accepted_fix_one_pass_before_the_deadline_saves(self):
        receiver, session = self.closed()
        outcome, token, _clock, _seen = run_wait(session, 1, 5, [
            (4740, publisher(receiver, accepted_fix(2)))])
        self.assertNotIsInstance(outcome, Exception)
        self.assertEqual(time.ticks_diff(token.t_open, token.t0), 4750)
        self.assertEqual(session.progress["elapsed_sec"], 4.7)

    def test_cancel_and_accept_in_one_pass_cancel_wins(self):
        receiver, session = self.closed()

        def both():
            receiver.last_fix = accepted_fix(2)
            session.cancel()

        outcome, token, _clock, _seen = run_wait(session, 1, 30, [(990, both)])
        self.assertIsInstance(outcome, measurement.MeasurementCancelled)
        self.assertIsNone(token.t_open)

    def target_guard(self, flag):
        def guard():
            if flag:
                raise measurement.CaptureTargetChanged(
                    "The active project changed while waiting. Nothing was stored.")
        return guard

    def test_deadline_wins_over_a_target_change_in_one_pass(self):
        _receiver, session = self.closed()
        flag = []
        outcome, _token, _clock, _seen = run_wait(
            session, 1, 5, [(4990, lambda: flag.append(1))], guard=self.target_guard(flag))
        self.assertIsInstance(outcome, MeasurementRejected)

    def test_target_change_wins_over_judgement(self):
        receiver, session = self.closed()
        flag = []

        def both():
            receiver.last_fix = accepted_fix(2)
            flag.append(1)

        outcome, token, _clock, _seen = run_wait(session, 1, 30, [(990, both)],
                                                 guard=self.target_guard(flag))
        self.assertIsInstance(outcome, measurement.CaptureTargetChanged)
        self.assertIsNone(token.t_open)
        self.assertEqual(session.progress["phase"], "failed")

    def test_elapsed_is_floored_below_the_limit_with_irregular_ticks(self):
        async def scenario(clock, stall):
            _receiver, session = self.closed()
            token = session.begin(20, "r1")
            task = asyncio.create_task(session.collect(1, 20, token=token))
            await clock.barrier()
            clock.now += stall                      # one stalled pass
            await clock.wake_due()
            return session, task

        async def just_before(clock):
            session, task = await scenario(clock, 19_999)
            self.assertFalse(task.done())
            self.assertEqual(session.progress["elapsed_sec"], 19.9)
            self.assertLess(session.progress["elapsed_sec"], session.progress["limit_sec"])
            session.cancel()
            await clock.run_until(task.done, 1000)

        async def on_the_deadline(clock):
            session, task = await scenario(clock, 20_000)
            self.assertTrue(task.done())
            self.assertIsInstance(task.exception(), MeasurementRejected)
            self.assertEqual(session.progress["elapsed_sec"], 0)   # not updated on that pass

        for check in (just_before, on_the_deadline):
            with VirtualClock() as clock:
                asyncio.run(check(clock))

    def test_windows_survive_a_tick_wrap(self):
        start = TICKS_PERIOD - 500
        for opens_at, samples, expected_end in ((None, 1, 5000), (1900, 3, 2000 + 15_000)):
            receiver, session = self.closed()
            script = [] if opens_at is None else [(opens_at, publisher(receiver, accepted_fix(2)))]
            with mock.patch.object(time, "ticks_diff", device_ticks_diff), \
                    mock.patch.object(time, "ticks_add", device_ticks_add, create=True):
                clock_box = []

                def wrapped(clock_box=clock_box):
                    return clock_box[0].now & (TICKS_PERIOD - 1)

                real_enter = VirtualClock.__enter__

                def enter(clock, clock_box=clock_box):
                    clock_box.append(clock)
                    result = real_enter(clock)
                    patch = mock.patch.object(time, "ticks_ms", wrapped)
                    patch.start()
                    clock._patches.append(patch)
                    return result

                with mock.patch.object(VirtualClock, "__enter__", enter):
                    outcome, token, clock, _seen = run_wait(session, samples, 5, script,
                                                            start=start)
            with self.subTest(opens_at=opens_at):
                self.assertIsInstance(outcome, MeasurementRejected)
                self.assertEqual(clock.now - start, expected_end)
                self.assertLess(token.t0, TICKS_PERIOD)
                if opens_at is not None:
                    self.assertLess(token.t_open, token.t0)        # wrapped
                    self.assertEqual(device_ticks_diff(token.t_open, token.t0), 2000)
                    self.assertEqual(outcome.measurement_refusal[:4], ("timeout", 15, 1, 3))
                    self.assertEqual(session.progress["samples"][0][0], 0)

    def test_exactly_one_outcome_per_run(self):
        cases = []
        receiver, session = self.closed()
        cases.append((session, run_wait(session, 1, 30, [
            (990, publisher(receiver, accepted_fix(2)))])))
        receiver, session = self.closed()
        cases.append((session, run_wait(session, 1, 2)))
        receiver, session = self.closed()
        cases.append((session, run_wait(session, 5, 30, [(990, session.cancel)])))
        receiver, session = self.closed()
        cases.append((session, run_wait(session, 5, 30, [(990, lambda: None)],
                                        guard=self.target_guard([1]))))
        for session, (outcome, token, clock, _seen) in cases:
            with self.subTest(outcome=type(outcome).__name__):
                self.assertEqual(clock.sleepers, [])      # no pass after the outcome
                self.assertIsNotNone(token.generation)
        self.assertEqual([type(case[1][0]).__name__ for case in cases],
                         ["dict", "MeasurementRejected", "MeasurementCancelled",
                          "CaptureTargetChanged"])


class TestStaleFix(unittest.TestCase):
    def setUp(self):
        self.previous = _save_fix_and_gate()
        self.now = 50_000
        patcher = mock.patch.object(time, "ticks_ms", side_effect=lambda: self.now)
        patcher.start(); self.addCleanup(patcher.stop)
        publish_app_fix(exact_fix({
            "utc": "1", "lat": 50.0, "lon": 8.0, "alt": 100.0, "qual": 4,
            "sats": 20, "hdop": 0.6, "correction_age_sec": 1.0,
            "fix_status_text": "RTK_FIXED",
            "receiver_accuracy": {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}}))
        state.app._fix_ticks_ms, state.app._fix_seq, state.app._fix_rev = self.now, 7, 2
        state.app._fix_expired = False
        state.app.reevaluate_gate()
        self.session = MeasurementSession()

    def tearDown(self):
        _restore_fix_and_gate(self.previous)

    def test_single_sample_measurement_refuses_a_stale_fix(self):
        self.now += 3000
        with self.assertRaisesRegex(ValueError, r"stale \(no GGA for 3 s\)"):
            asyncio.run(self.session.collect(1))
        self.assertFalse(self.session.progress["active"])
        self.assertEqual(self.session.progress["phase"], "failed")

    def test_running_measurement_aborts_when_the_fix_goes_stale(self):
        for mode in (3, "quality"):
            async def scenario():
                task = asyncio.create_task(self.session.collect(mode))
                await asyncio.sleep(0.05)
                self.now += 3000
                with self.assertRaisesRegex(ValueError, "stale"):
                    await asyncio.wait_for(task, 5)
            asyncio.run(scenario())
            self.assertFalse(self.session.progress["active"])
            self.assertEqual(self.session.progress["phase"], "failed")
            self.now = 50_000


if __name__ == "__main__":
    unittest.main()
