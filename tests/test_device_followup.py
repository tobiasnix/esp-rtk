# SPDX-License-Identifier: AGPL-3.0-only
"""Actual load and configuration transaction provenance, without device I/O."""
import json
import unittest
from unittest import mock
from config_identity_fixtures import _IdentityCase
from support import cfg, net, state, web


class LoadCounterTests(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.dict(state.app.stats), mock.patch.dict(cfg.CONFIG),
                      mock.patch.object(cfg, "_NTRIP_TRIAL_SOURCE"),
                      mock.patch.object(net, "ntrip_trial_tick")):
            patch.start()
            self.addCleanup(patch.stop)
        state.app.stats["ntrip_config_loads"] = 0
        cfg.CONFIG.update(ntrip_enabled=True, ntrip_host="synthetic.invalid", ntrip_mount="TEST")

    def test_actual_loads_only_including_preserved_endpoint_and_task_restart(self):
        machine = net.NtripMachine(net.RtcmCounter())
        machine.request_reload()
        machine.request_reload()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 0)
        machine.load()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 1)
        machine.begin_attempt()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 1)
        self.assertTrue(machine.load(current=machine.endpoint()))
        self.assertEqual(state.app.stats["ntrip_config_loads"], 2)
        cfg.CONFIG["ntrip_enabled"] = False
        machine.load()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 3)
        net.NtripMachine(net.RtcmCounter()).load()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 4)
        self.assertEqual(state.AppState().stats["ntrip_config_loads"], 0)

    def test_failed_load_not_counted_and_saturation_has_exact_wire_bound(self):
        machine = net.NtripMachine(net.RtcmCounter())
        with mock.patch.object(machine, "configured_endpoints", side_effect=ValueError):
            with self.assertRaises(ValueError):
                machine.load()
        self.assertEqual(state.app.stats["ntrip_config_loads"], 0)
        state.app.stats["ntrip_config_loads"] = net.DIAGNOSTIC_MAX
        machine.load()
        value = web.network_view()["ntrip_config_loads"]
        self.assertEqual(value, net.DIAGNOSTIC_MAX)
        self.assertEqual(len(json.dumps({"ntrip_config_loads": value}, separators=(",", ":"))) - 1, 31)


class OpenChangeTests(_IdentityCase):
    def test_real_arm_verdict_failed_cleanup_then_closed(self):
        self.assertFalse(web.config_result_for_clients()["open_change"])
        cfg.stage_config({"wifi_ssid": "New"})
        self.assertFalse(web.config_result_for_clients()["open_change"])
        self.assertTrue(cfg.apply_staged_config())
        self.assertTrue(web.config_result_for_clients()["open_change"])
        with mock.patch.object(cfg, "complete_rollback", return_value=False):
            cfg.rollback_pending_config("synthetic_error")
        view = web.config_result_for_clients()
        self.assertEqual(view["status"], "failed")
        self.assertTrue(view["open_change"])
        self.assertNotIn("open_change", cfg.config_result_read())
        self.assertTrue(cfg.complete_rollback())
        self.assertFalse(web.config_result_for_clients()["open_change"])

    def test_failed_query_is_unknown_not_false_and_old_record_not_authority(self):
        cfg.config_result_write("failed")
        self.assertFalse(web.config_result_for_clients()["open_change"])
        with mock.patch.object(web, "_open_change_pending", side_effect=OSError):
            self.assertIsNone(web.config_result_for_clients()["open_change"])
        with mock.patch.object(cfg._store, "recover_staging", return_value=False):
            self.assertTrue(web.config_result_for_clients()["open_change"])

    def test_rollback_write_and_cleanup_cuts_keep_authority(self):
        cfg.stage_config({"wifi_ssid": "New"})
        self.assertTrue(cfg.apply_staged_config())
        real_dump = cfg._atomic_dump
        def cut(path, data):
            return False if path == cfg.CONFIG["config_file"] else real_dump(path, data)
        with mock.patch.object(cfg, "_atomic_dump", side_effect=cut):
            self.assertFalse(cfg.rollback_pending_config("synthetic_failure"))
        self.assertTrue(web.config_result_for_clients()["open_change"])
        with mock.patch.object(cfg._store, "finish", return_value=False):
            self.assertFalse(cfg.complete_rollback())
        self.assertTrue(web.config_result_for_clients()["open_change"])
        self.assertTrue(cfg.complete_rollback())
        self.assertFalse(web.config_result_for_clients()["open_change"])
