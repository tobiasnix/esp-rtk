# SPDX-License-Identifier: AGPL-3.0-only
"""Complete-CRC generation provenance, monotonic ages and server write fences."""
import asyncio
import json
import unittest
from unittest import mock
from support import cfg, net, state, web, FakeHttpWriter, FakeUART, gnss
from live_snapshot_fixtures import contract_env
from msm_proof_fixtures import observation
import events


class ProofAgeTests(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.dict(cfg.CONFIG, ntrip_enabled=True,
                                      ntrip_host="synthetic.invalid", ntrip_mount="SYNTH"),
                      mock.patch.dict(state.app.stats),
                      mock.patch.object(cfg, "_NTRIP_TRIAL_SOURCE")):
            patch.start()
            self.addCleanup(patch.stop)
        self.client = net.NtripClient(gnss.UartTx(FakeUART()))
        self.machine = self.client.machine
        self.machine.load()

    def test_only_complete_crc_epoch_produces_age_and_zero_is_valid(self):
        counter = self.client.rtcm
        valid = observation()
        for data in (valid[:-1], valid[:-1] + bytes([valid[-1] ^ 1]),
                     observation(more=True), observation(cells=0)):
            counter.reset_msm_proof()
            with mock.patch.object(state.app, "uptime_seconds", return_value=0):
                counter.feed(data)
            self.assertIsNone(self.machine.msm_age_sec())
        counter.reset_msm_proof()
        with mock.patch.object(state.app, "uptime_seconds", return_value=0), \
                mock.patch.object(net.time, "ticks_ms", return_value=0):
            counter.feed(valid)
            self.assertEqual((counter.valid_msm_ms, counter._valid_msm_uptime_sec,
                              self.machine.msm_age_sec()), (0, 0, 0))
        with mock.patch.object(state.app, "uptime_seconds", return_value=9):
            self.assertEqual(self.machine.msm_age_sec(), 9)
            counter.feed(valid)
            self.assertEqual(self.machine.msm_age_sec(), 0)

    def test_configuration_identity_not_connection_or_count_proves_generation(self):
        with mock.patch.object(state.app, "uptime_seconds", return_value=100):
            self.client.rtcm.feed(observation())
            previous = state.app.stats["ntrip_config_loads"]
            self.machine.load()
            self.assertEqual(state.app.stats["ntrip_config_loads"], previous + 1)
            self.assertEqual(self.machine.msm_age_sec(), 0)
            self.client.rtcm.reset_stream()
            self.assertEqual(self.machine.msm_age_sec(), 0)
            for key, value in (("ntrip_pass", "synthetic-only"),
                               ("ntrip_fallback_host", "alternate.invalid"),
                               ("ntrip_mount", "OTHER")):
                cfg.CONFIG[key] = value
                self.assertIsNone(self.machine.msm_age_sec(), "old source cannot prove changed config")
                self.machine.load()
                self.assertIsNone(self.machine.msm_age_sec())
                self.client.rtcm.feed(observation())
                self.assertEqual(self.machine.msm_age_sec(), 0)
            cfg.CONFIG["ntrip_enabled"] = False
            self.assertIsNone(self.machine.msm_age_sec())

    def test_monotonic_wrap_rtc_steps_and_long_ages(self):
        app = state.AppState()
        period = 1 << 30
        clock = [period - 500]
        app._uptime_at, app._uptime_s, app._uptime_rem_ms = clock[0], 0, 0
        diff = lambda a, b: (a - b + period // 2) % period - period // 2
        with mock.patch.object(state.app, "uptime_seconds", side_effect=app.uptime_seconds), \
                mock.patch.object(net.time, "ticks_ms", side_effect=lambda: clock[0]), \
                mock.patch.object(net.time, "ticks_diff", side_effect=diff):
            self.client.rtcm.feed(observation())
            clock[0] = 500
            self.assertEqual(self.machine.msm_age_sec(), 1)
            for wall in ((2000, 1, 1, 0, 0, 0, 0, 0), (2040, 1, 1, 0, 0, 0, 0, 0)):
                with mock.patch.object(net.time, "gmtime", return_value=wall):
                    self.assertEqual(self.machine.msm_age_sec(), 1)
            # Existing system accumulator has continued across many complete wraps.
            app._uptime_s = net.DIAGNOSTIC_MAX + 20
            self.assertEqual(self.machine.msm_age_sec(), net.DIAGNOSTIC_MAX)
            self.client.rtcm._valid_msm_uptime_sec = app._uptime_s + 1
            self.assertIsNone(self.machine.msm_age_sec())
        self.client.rtcm.reset_msm_proof()
        self.assertIsNone(self.machine.msm_age_sec())

    def test_counter_saturation_keeps_truthful_proof_but_cannot_distinguish_loads(self):
        state.app.stats["ntrip_config_loads"] = net.DIAGNOSTIC_MAX
        with mock.patch.object(state.app, "uptime_seconds", return_value=0):
            self.client.rtcm.feed(observation())
            self.machine.load()
            self.assertEqual(state.app.stats["ntrip_config_loads"], net.DIAGNOSTIC_MAX)
            self.assertEqual(self.machine.msm_age_sec(), 0)
            cfg.CONFIG["ntrip_host"] = "changed.invalid"
            self.assertIsNone(self.machine.msm_age_sec())
            self.machine.load()
            self.assertIsNone(self.machine.msm_age_sec())

    def test_full_live_sse_status_diagnostic_use_one_source(self):
        with contract_env() as now, mock.patch.dict(cfg.CONFIG, ntrip_enabled=True,
                ntrip_host="synthetic.invalid", ntrip_mount="SYNTH"), \
                mock.patch.dict(web._instances, ntrip=self.client), \
                mock.patch.object(state.app, "uptime_seconds", return_value=50):
            self.machine.load()
            self.client.rtcm.feed(observation())
            live, sse = web.ui_live_snapshot(now), web.ui_live_snapshot(now, sse=True)
            self.assertEqual(live["network"]["msm_age_sec"], 0)
            self.assertEqual(sse["network"]["msm_age_sec"], 0)
            self.assertEqual(live["network"]["ntrip_config_loads"],
                             sse["network"]["ntrip_config_loads"])
            package = web.diagnostics_snapshot()
            self.assertEqual(package["network"]["msm_age_sec"], 0)
            writer = FakeHttpWriter()
            with mock.patch.object(web, "_read_allowed", return_value=True):
                asyncio.run(web._handle_status_request(writer, "/status", "", False, {}))
            body = json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])
            self.assertEqual(body["stats"]["msm_age_sec"], 0)
        with mock.patch.dict(web._instances, ntrip=None):
            self.assertIsNone(web.network_view()["msm_age_sec"])
        self.assertEqual(events.json_bytes({"msm_age_sec": net.DIAGNOSTIC_MAX}) - 1, 24)


class WriteFenceTests(unittest.TestCase):
    def test_fence_is_captured_before_even_synchronous_load_and_only_on_success(self):
        def stage(_):
            state.app.stats["ntrip_config_loads"] = 6
            return {"restart_required": False, "applied": ["ntrip_host"]}
        with mock.patch.dict(state.app.stats, ntrip_config_loads=5), \
                mock.patch.object(web, "prepare_config_change", return_value=({}, None, None)), \
                mock.patch.object(web, "_ntrip_trial_refused", return_value=False), \
                mock.patch.object(web, "_staging_current", return_value=True), \
                mock.patch.object(web, "stage_config", side_effect=stage):
            writer = FakeHttpWriter()
            web._handle_config_put(writer, b'{}', "")
            answer = json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])
            self.assertEqual(answer["trial"]["load_before"], 5)
        with mock.patch.object(web, "_staging_current", return_value=True), \
                mock.patch.object(web, "stage_config", return_value=None):
            writer = FakeHttpWriter()
            web._handle_config_put(writer, b'{}', "")
            self.assertNotIn(b'load_before', bytes(writer.buf))
