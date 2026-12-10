# SPDX-License-Identifier: AGPL-3.0-only
"""Accepted-only bounded M3 sample progress and detail transport."""
import support  # noqa: F401
import asyncio
import inspect
import json
import time
import unittest
from unittest import mock
from support import web, cfg, FakeStreamWriter
from measurement_fixtures import FakeReceiver, GGA, GST, fake_clock
from live_snapshot_fixtures import contract_env
from measurement import MeasurementSession, measurement_limit
import measurement
import tracking


class SampleProgressTests(unittest.TestCase):
    def test_fixed_five_thirty_and_full_snapshot_independence(self):
        for count in (5, 30):
            receiver = FakeReceiver(dict(GGA, utc="0", receiver_accuracy=GST))
            session = MeasurementSession(receiver)
            def step(clock):
                receiver.last_fix = dict(GGA, utc=str(clock["sleeps"]), receiver_accuracy=GST)
            with fake_clock(100000, step):
                asyncio.run(session.collect(count))
            live, full = session.snapshot(), session.snapshot(full=True)
            self.assertEqual(live["limit_sec"], max(15, count * 4))
            self.assertEqual(len(live["samples"]), min(10, count))
            self.assertEqual(len(full["samples"]), count)
            self.assertEqual(live["samples"][-1], ((count - 1) // 4, 4, 1, 0))
            self.assertEqual(full["samples"][0], {"h_sigma_m": .01, "v_sigma_m": .02, "qual": 4})
            full["samples"][0]["qual"] = 0
            full["last_rejected_reasons"].append("fake")
            live["samples"].clear()
            self.assertEqual(session.snapshot(full=True)["samples"][0]["qual"], 4)
            self.assertEqual(session.snapshot(full=True)["last_rejected_reasons"], [])

    def test_quality_windows_slide_without_unbounded_metadata(self):
        for window in (3, 5, 30):
            receiver = FakeReceiver(dict(GGA, utc="0", receiver_accuracy=GST))
            session = MeasurementSession(receiver)
            original = tracking.quality_check
            def judge(fix):
                verdict = original(fix)
                if fix and fix.get("accuracy_observation") and session.progress["collected"] < window + 2:
                    return dict(verdict, accepted=False, reasons=["horizontal_spread_too_high"])
                return verdict
            def step(clock):
                receiver.last_fix = dict(GGA, utc=str(clock["sleeps"]),
                    receiver_accuracy=dict(GST, horizontal_sigma_m=.01 + clock["sleeps"] / 1000))
            with mock.patch.dict(cfg.CONFIG, measurement_quality_window_samples=window), \
                    mock.patch.object(measurement, "quality_check", side_effect=judge), fake_clock(1000, step):
                asyncio.run(session.collect("quality"))
            self.assertEqual(len(session.progress["samples"]), window)
            self.assertEqual(len(session.snapshot(full=True)["samples"]), window)
            self.assertEqual(session.snapshot(full=True)["samples"][0]["h_sigma_m"], .012)
            self.assertEqual(len(session.snapshot()["samples"]), min(window, 10))
            self.assertIsNone(session.snapshot()["limit_sec"])

    def test_timeout_after_three_keeps_rejection_after_later_acceptance(self):
        receiver = FakeReceiver(dict(GGA, utc="0", receiver_accuracy=GST))
        session = MeasurementSession(receiver)
        def step(clock):
            n = clock["sleeps"]
            if n <= 3:
                receiver.last_fix = dict(GGA, utc=str(n), qual=0 if n == 1 else 4, receiver_accuracy=GST)
        with fake_clock(1000, step), self.assertRaises(tracking.MeasurementRejected):
            asyncio.run(session.collect(5))
        live, full = session.snapshot(), session.snapshot(full=True)
        self.assertEqual(live["collected"], 3)
        self.assertEqual(len(live["samples"]), 3)
        self.assertEqual(live["waiting_reasons"], [])
        self.assertGreater(live["last_reject_reason"], 0)
        self.assertIn("rtk_fixed_required", full["last_rejected_reasons"])
        self.assertEqual(live["phase"], "failed")
        async def cancel():
            session.cancel()
            await asyncio.sleep(0)
        asyncio.run(cancel())
        self.assertEqual(session.snapshot()["samples"], [])
        self.assertEqual(session.snapshot()["last_reject_reason"], 0)
        self.assertIsNone(session.snapshot()["limit_sec"])
        with fake_clock(100000):
            asyncio.run(session.collect(1))
        self.assertEqual(session.snapshot(full=True)["last_rejected_reasons"], [])

    def test_rejected_epoch_revision_updates_reason_without_double_counting(self):
        receiver = FakeReceiver(dict(GGA, utc="0"))
        session = MeasurementSession(receiver)
        def step(clock):
            if clock["sleeps"] == 1:
                receiver.last_fix = dict(GGA, utc="0", receiver_accuracy=dict(GST, horizontal_sigma_m=5))
            elif clock["sleeps"] == 2:
                receiver.last_fix = dict(GGA, utc="1", receiver_accuracy=GST)
        with fake_clock(1000, step), self.assertRaises(tracking.MeasurementRejected):
            asyncio.run(session.collect(2))
        self.assertEqual(session.snapshot()["rejected_samples"], 1)
        self.assertEqual(session.snapshot(full=True)["last_rejected_reasons"],
                         ["gst_horizontal_error_too_high"])
        self.assertEqual(session.snapshot()["last_reject_reason"], 12)

    def test_cancelled_loop_cannot_replace_successor_metadata(self):
        receiver = FakeReceiver(dict(GGA, utc="old", receiver_accuracy=GST))
        session = MeasurementSession(receiver)
        successor = []
        def step(clock):
            if not successor:
                session.cancel()
                receiver.last_fix = dict(GGA, utc="new", receiver_accuracy=dict(GST, horizontal_sigma_m=.025))
                successor.append(asyncio.create_task(session.collect(1)))
        async def run():
            with self.assertRaisesRegex(ValueError, "cancelled"):
                await session.collect(5)
            await successor[0]
        with fake_clock(1000, step):
            asyncio.run(run())
        self.assertEqual(session.snapshot()["samples"], [(0, 4, 1, 0)])
        self.assertEqual(session.snapshot(full=True)["samples"][0]["h_sigma_m"], .025)
        self.assertEqual(session.snapshot()["last_reject_reason"], 0)
        self.assertIsNone(session.snapshot()["limit_sec"])

    def test_single_has_only_accepted_sample_and_reuses_verdict(self):
        for qual, accepted in ((4, True), (0, False)):
            receiver = FakeReceiver(dict(GGA, utc="0", qual=qual, receiver_accuracy=GST))
            session = MeasurementSession(receiver)
            with fake_clock(1000):
                fix = asyncio.run(session.collect(1))
            self.assertIsNone(session.snapshot()["limit_sec"])
            self.assertEqual(len(session.snapshot()["samples"]), int(accepted))
            self.assertEqual(tracking.Tracker._reusable_verdict(fix)["accepted"], accepted)
            if accepted:
                self.assertEqual(session.snapshot(full=True)["samples"],
                                 [{"h_sigma_m": .01, "v_sigma_m": .02, "qual": 4}])

    def test_relative_time_unknown_latches_and_new_session_resets(self):
        session = MeasurementSession(FakeReceiver(dict(GGA, utc="0", receiver_accuracy=GST)))
        with mock.patch.object(time, "ticks_ms", return_value=2000):
            session._record_sample(GGA, 1000, 30)
            session._record_sample(GGA, 3000, 30)
            session._record_sample(GGA, 1000, 30)
        self.assertEqual([row[0] for row in session.snapshot()["samples"]], [1, None, None])
        with fake_clock(1000):
            asyncio.run(session.collect(1))
        self.assertEqual(session.snapshot()["samples"][0][0], 0)

    def test_relative_time_crosses_tick_wrap(self):
        session = MeasurementSession()
        period = 1 << 30
        difference = lambda a, b: (a - b + period // 2) % period - period // 2
        with mock.patch.object(time, "ticks_ms", return_value=1500), \
                mock.patch.object(time, "ticks_diff", side_effect=difference):
            session._record_sample(GGA, period - 500, 30)
        self.assertEqual(session.snapshot()["samples"][0][0], 2)

    def test_detail_sigmas_are_rounded_once_and_missing_gst_is_null(self):
        session = MeasurementSession()
        with fake_clock(1000):
            session._record_sample(dict(GGA, receiver_accuracy={
                "horizontal_sigma_m": .00146, "altitude_sigma_m": .00246}), 1000, 30)
            session._record_sample(GGA, 1000, 30)
        self.assertEqual(session.snapshot(full=True)["samples"], [
            {"h_sigma_m": .001, "v_sigma_m": .002, "qual": 4},
            {"h_sigma_m": None, "v_sigma_m": None, "qual": 4}])

    def test_deadline_helper_is_the_only_rule(self):
        self.assertEqual([measurement_limit(n) for n in (1, 2, 5, 30)], [None, 15, 20, 120])
        self.assertIsNone(measurement_limit(30, True))
        source = inspect.getsource(measurement.MeasurementSession._collect_samples)
        self.assertNotIn("15000", source)
        self.assertNotIn("4000", source)
        self.assertEqual(source.count('progress["limit_sec"] * 1000'), 2)

    def test_only_progress_get_has_full_rows(self):
        receiver = FakeReceiver(dict(GGA, utc="0", receiver_accuracy=GST))
        session = MeasurementSession(receiver)
        def step(clock):
            receiver.last_fix = dict(GGA, utc=str(clock["sleeps"]), receiver_accuracy=GST)
        with fake_clock(1000, step):
            asyncio.run(session.collect(30))
        with contract_env(), mock.patch.object(web, "measurement_session", session), \
                mock.patch.object(web, "_admin_allowed", return_value=True):
            for query in ("view=progress", ""):
                writer = FakeStreamWriter()
                asyncio.run(web._handle_tracking_request(
                    writer, "/api/tracking", "GET", query, b"", False, {}))
                progress = json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])["measurement_progress"]
                self.assertEqual(len(progress["samples"]), 30 if query else 10)
                self.assertEqual(isinstance(progress["samples"][0], dict), bool(query))
                self.assertEqual("last_rejected_reasons" in progress, bool(query))
            self.assertEqual(len(web.ui_live_snapshot()["measurement_progress"]["samples"]), 10)
            self.assertEqual(len(web.ui_live_snapshot(sse=True)["measurement_progress"]["samples"]), 10)
