# SPDX-License-Identifier: AGPL-3.0-only
"""Factory reset via the BOOT button (GPIO0)."""
from support import TempCwdTestCase
import json
import os
import unittest
from unittest import mock

from support import cfg
import field_diagnostics
import fsutil
import identity
from atomic_identity_fixtures import identity_values
import stakeout
import tracking


class TestFactoryDefaults(unittest.TestCase):
    def test_are_established(self):
        self.assertEqual(cfg.DEFAULT_CONFIG["ap_ssid"], "ESP-RTK-Setup")
        self.assertEqual(cfg.FACTORY_AP_PASS, "12345678")

    def test_are_no_longer_settable_operating_values(self):
        values, error = cfg.validate_settings(
            {"ap_ssid": cfg.DEFAULT_CONFIG["ap_ssid"], "ap_pass": cfg.FACTORY_AP_PASS})
        self.assertIsNone(error)
        self.assertEqual(values, {})

    def test_the_factory_password_is_recognizable(self):
        self.assertTrue(cfg.is_factory_password(cfg.FACTORY_AP_PASS))
        self.assertFalse(cfg.is_factory_password("gnss-0123456789ab"))
        self.assertFalse(cfg.is_factory_password(""))


class TestFactoryReset(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        recorder = field_diagnostics.FieldRecorder()
        self.recorder_patch = mock.patch.object(field_diagnostics, "recorder", recorder)
        self.recorder_patch.start()
        self.tracker = tracking.Tracker(autoload=False, point_store_autoload=False)
        self.tracker_patch = mock.patch.object(tracking, "tracker", self.tracker)
        self.tracker_patch.start()

    def tearDown(self):
        self.tracker.point_store.close()
        self.tracker_patch.stop()
        self.recorder_patch.stop()
        os.chdir(self.cwd)
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)

    def test_delete_the_access_data(self):
        cfg.CONFIG["wifi_ssid"] = "Home"
        cfg.CONFIG["wifi_pass"] = "secret"
        cfg.CONFIG["ntrip_user"] = "nutzer"
        cfg.CONFIG["ntrip_pass"] = "also-secret"
        cfg.CONFIG["wifi_networks"] = [["Auto", "x"]]
        cfg.factory_reset()
        self.assertEqual(cfg.CONFIG["wifi_ssid"], "")
        self.assertEqual(cfg.CONFIG["wifi_pass"], "")
        self.assertEqual(cfg.CONFIG["ntrip_user"], "")
        self.assertEqual(cfg.CONFIG["ntrip_pass"], "")
        self.assertEqual(cfg.CONFIG["wifi_networks"], [])

    def test_retains_the_physical_identity(self):
        cfg.CONFIG["ap_ssid"] = "Irgendwas"
        cfg.CONFIG["ap_pass"] = "gnss-abcdef123456"
        cfg.factory_reset()
        self.assertEqual(cfg.CONFIG["ap_ssid"], "Irgendwas")
        self.assertEqual(cfg.CONFIG["ap_pass"], "gnss-abcdef123456")


    def test_writes_the_file(self):
        self.assertTrue(cfg.factory_reset())
        with open("config.json") as fh:
            saved = json.load(fh)
        self.assertEqual(saved["ap_pass"], cfg.CONFIG["ap_pass"])
        self.assertEqual(saved["wifi_ssid"], "")

    def test_memory_error_breaks_down_before_destructive_steps(self):
        original_save = cfg.save_config
        cfg.CONFIG["wifi_ssid"] = "bestehend"
        with open("tracking.jsonl", "w") as saved:
            saved.write("{}\n")
        try:
            cfg.save_config = lambda new_data=None: False
            self.assertFalse(cfg.factory_reset())
        finally:
            cfg.save_config = original_save
        self.assertEqual(cfg.CONFIG["wifi_ssid"], "bestehend")
        self.assertTrue(os.path.exists("tracking.jsonl"))

    def test_keeps_hardware_values_untouched(self):
        # Pins and baudrate have nothing to do with access data.
        cfg.CONFIG["tx_pin"] = 18
        cfg.factory_reset()
        self.assertEqual(cfg.CONFIG["tx_pin"], 18)

    def test_delete_ble_bonds(self):
        with open("ble-bonds.json", "w") as saved:
            saved.write("[]")
        cfg.factory_reset()
        self.assertFalse(os.path.exists("ble-bonds.json"))

    def test_deletes_survey_data(self):
        with open("tracking.jsonl", "w") as saved:
            saved.write("{}\n")
        cfg.factory_reset()
        self.assertFalse(os.path.exists("tracking.jsonl"))

    def test_deletes_all_runtime_sidecars_and_exports(self):
        names = ("tracking.index.json", "tracking.segment-0001.jsonl",
                 "tracking.segment-0002.corrupt", "survey-export-test.ndjson",
                 "config.pending.json", "config.last_good.json",
                 "config.json.unreadable", "config.last_good.json.unreadable",
                 "config.apply.result.json.unreadable")
        for name in names:
            with open(name, "w") as saved:
                saved.write("runtime")
        cfg.factory_reset()
        self.assertFalse(any(os.path.exists(name) for name in names))

    def test_removes_real_point_store_generations_archives_and_diagnostics(self):
        self.tracker.initialize()
        self.tracker.create_project("Synthetic survey")
        self.tracker.start_line("Synthetic line", .2)
        self.tracker.point_store.append(10, self.tracker.active_line_id,
                                        [800000000, 5000000000, 1000], {})
        self.tracker.point_store.sync()
        self.recorder = field_diagnostics.recorder
        self.recorder.start()
        self.assertTrue(self.recorder.enabled)
        runtime = [self.tracker.checkpoint_path + ".v4",
                   self.tracker.point_path + ".segments.json.previous",
                   self.tracker.path + ".restore.commit.json",
                   self.tracker.path + ".restore.points-v1.jsonl.g00000001-0001.pjs",
                   self.tracker.path + ".reactivate.commit.json",
                   self.tracker.reactivate_path + "-synthetic.checkpoint.json",
                   self.tracker.path + ".journal-history.json.tmp",
                   self.tracker.archive_dir + "/nested/archive.ndjson",
                   stakeout.store.root + "/synthetic-project/targets.json",
                   "stakeout.conflict-1/synthetic-project/targets.json"]
        for name in runtime:
            os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
            with open(name, "w") as target:
                target.write("synthetic runtime data")
        # The firmware package has the same bare name as TRACK_FILE. It must
        # never be mistaken for the survey journal or recursively removed.
        os.makedirs("tracking", exist_ok=True)
        with open("tracking/__init__.py", "w") as target:
            target.write("# firmware\n")
        with open("identity.json", "w") as target:
            target.write("identity retained")
        self.assertTrue(cfg.factory_reset())
        self.assertFalse(self.recorder.enabled)
        self.assertEqual(self.recorder.files, [])
        self.assertFalse(any(os.path.exists(name) for name in runtime))
        self.assertFalse(any(name.startswith(self.tracker.point_path)
                             or name.startswith(self.recorder.prefix) for name in os.listdir()))
        self.assertTrue(os.path.isfile("tracking/__init__.py"))
        with open("identity.json") as source:
            self.assertEqual(source.read(), "identity retained")

    def test_reset_preserves_previous_identity_without_nvs_and_rotates_only_stream_token(self):
        values = identity_values()
        with open(identity.IDENTITY_FILE + ".previous", "w") as target:
            json.dump(dict(schema_version=identity.IDENTITY_SCHEMA_VERSION, **values), target)
        cfg.CONFIG["ap_ssid"] = "Synthetic retained AP"
        cfg.CONFIG["ap_pass"] = "synthetic-ap-password"
        rotated = identity_values(True)["stream_token"]
        with mock.patch.object(identity, "_cached", None), \
                mock.patch.object(identity, "_read_nvs", return_value=None), \
                mock.patch.object(identity, "_write_nvs", return_value=False), \
                mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError), \
                mock.patch.object(identity, "generate_stream_token", return_value=rotated):
            self.assertTrue(cfg.factory_reset())
            recovered = identity.load_identity(force_reload=True)
        self.assertEqual(recovered["device_code"], values["device_code"])
        self.assertEqual(recovered["ble_pin"], values["ble_pin"])
        self.assertEqual(recovered["stream_token"], rotated)
        self.assertEqual(cfg.CONFIG["ap_ssid"], "Synthetic retained AP")
        self.assertEqual(cfg.CONFIG["ap_pass"], "synthetic-ap-password")

    def test_reset_removes_previous_recorder_state_left_by_failed_housekeeping(self):
        recorder = field_diagnostics.recorder
        recorder.initialized = True
        recorder.enabled = True
        recorder.session = "synthetic-old-session"
        recorder._persist(True, recorder.session)
        previous = recorder.prefix + ".state.previous"
        remove = os.remove
        failed = []

        def fail_first_previous_removal(path):
            # The real stop publishes disabled state but may retain its old
            # enabled predecessor when post-commit housekeeping fails.
            if path == previous and os.path.exists(path) and not failed:
                failed.append(path)
                raise OSError(5, "synthetic housekeeping failure")
            return remove(path)

        with mock.patch.object(fsutil.os, "remove", fail_first_previous_removal), \
                mock.patch.object(field_diagnostics.FieldRecorder, "flush"):
            self.assertTrue(cfg.factory_reset())
            self.assertEqual(failed, [previous])
            reopened = field_diagnostics.FieldRecorder(recorder.prefix)
            reopened.initialize()
        self.assertFalse(reopened.enabled)
        self.assertFalse(os.path.exists(previous))
        self.assertIsNone(reopened.session)
        self.assertIsNone(reopened.probe)

    def test_reset_uses_the_storage_owners_paths(self):
        self.tracker.point_path = "synthetic-points"
        self.tracker.archive_dir = "synthetic-archives"
        with open("synthetic-points.gtest-0001.pjs", "w") as target:
            target.write("synthetic")
        os.mkdir("synthetic-archives")
        with open("synthetic-archives/project.ndjson", "w") as target:
            target.write("synthetic")
        self.assertTrue(cfg.factory_reset())
        self.assertFalse(os.path.exists("synthetic-points.gtest-0001.pjs"))
        self.assertFalse(os.path.exists("synthetic-archives"))

    def test_reset_keeps_foreign_files_identity_and_retained_runtime(self):
        names = ("identity.json", "identity.json.tmp", "config.apply.result.json",
                 "bootcount.json", "bootcount.json.tmp", "planned.reset", "errors.log",
                 "parallel-benchmark.json", "parallel-benchmark-v15.result.json",
                 "parallel-benchmark-v15.points-v1.jsonl.g00000001-0001.pjs",
                 "foreign.unreadable", "foreign.ndjson.tmp", "foreign.tracking.tmp",
                 "tracking.index.json.notes", "tracking.points-v1.jsonl.foreign",
                 "tracking.restore.foreign", "tracking.reactivate.foreign")
        for name in names:
            with open(name, "w") as target:
                target.write("retained synthetic data")
        os.makedirs("tracking.checkpoint.json.foreign/nested")
        self.assertTrue(cfg.factory_reset())
        self.assertTrue(all(os.path.isfile(name) for name in names))
        self.assertTrue(os.path.isdir("tracking.checkpoint.json.foreign/nested"))

    def test_reset_removes_current_upload_and_all_owned_recovery_copies(self):
        names = (self.tracker.path + ".upload.ndjson",
                 self.tracker.point_store.quarantine_path,
                 self.tracker.journal_history_path,
                 self.tracker.journal_history_path + ".tmp",
                 self.tracker.checkpoint_path + ".v4.tmp",
                 self.tracker.reactivate_path + ".commit.json.tmp",
                 self.tracker.reactivate_path + ".stage.points-v1.jsonl.recovered.json",
                 self.tracker.segment_prefix + "000001.jsonl.oversize",
                 self.tracker.segment_prefix + "000002.jsonl.corrupt")
        for name in names:
            with open(name, "w") as target:
                target.write("synthetic private data")
        self.assertTrue(cfg.factory_reset())
        self.assertFalse(any(os.path.exists(name) for name in names))

    def test_file_masks_never_recursively_delete_a_same_named_directory(self):
        name = self.tracker.checkpoint_path + ".tmp"
        os.makedirs(name)
        with open(name + "/foreign.txt", "w") as target:
            target.write("foreign data")
        self.assertTrue(cfg.factory_reset())
        self.assertTrue(os.path.isfile(name + "/foreign.txt"))


    def test_stage_paths_follow_the_constructor_when_live_paths_have_moved(self):
        self.tracker.point_path = "synthetic-live-points"
        self.tracker.archive_dir = "synthetic-live-archives"
        self.tracker.index_path = "synthetic-live-index.json"
        # Trimming len(tracker.path) from the changed live path used to invent
        # this unrelated name. It must never become a reset selector.
        foreign = self.tracker.path + ".restore" + self.tracker.point_path[len(self.tracker.path):]
        foreign += ".g00000001-0001.pjs"
        with open(foreign, "w") as target:
            target.write("unrelated synthetic data")
        staging_files = []
        for prefix in (self.tracker.path + ".restore", self.tracker.reactivate_path + ".stage"):
            stage = tracking.Tracker(prefix, autoload=False, point_store_autoload=False)
            stage.initialize()
            stage.create_project("Synthetic stage")
            stage.start_line("Synthetic line", .2)
            stage.point_store.append(10, stage.active_line_id,
                                     [800000000, 5000000000, 1000], {})
            stage.point_store.sync()
            stage._sync_journal(close=True)
            stage.point_store.close()
            os.makedirs(stage.archive_dir)
            with open(stage.archive_dir + "/synthetic.ndjson", "w") as target:
                target.write("synthetic stage archive")
            staging_files += [name for name in os.listdir() if name.startswith(prefix + ".")]
            self.assertTrue(any(name.endswith(".pjs") for name in staging_files))
        self.assertTrue(cfg.factory_reset())
        self.assertFalse(any(os.path.exists(name) for name in staging_files))
        self.assertTrue(os.path.isfile(foreign))

    def test_failed_removal_does_not_report_success(self):
        with open(self.tracker.point_path, "w") as target:
            target.write("synthetic")
        remove = os.remove
        def failing_remove(path):
            if path == self.tracker.point_path:
                raise OSError(5, "synthetic failure")
            return remove(path)
        with mock.patch.object(cfg._factory.os, "remove", failing_remove):
            self.assertFalse(cfg.factory_reset())
        self.assertTrue(os.path.exists(self.tracker.point_path))

    def test_failed_export_config_or_bond_removal_does_not_report_success(self):
        remove = os.remove
        for name in ("survey-export-synthetic.ndjson", "config.last_good.json", "ble-bonds.json"):
            with self.subTest(name=name):
                with open(name, "w") as target:
                    target.write("synthetic private data")
                def failing_remove(path):
                    if path == name:
                        raise OSError(5, "synthetic failure")
                    return remove(path)
                with mock.patch.object(cfg._factory.os, "remove", failing_remove):
                    self.assertFalse(cfg.factory_reset())
                self.assertTrue(os.path.exists(name))
                remove(name)

    def test_failed_export_listing_does_not_report_success(self):
        listing = os.listdir
        calls = []
        def failing_listing(*args):
            calls.append(args)
            if len(calls) == 1:
                raise OSError(5, "synthetic failure")
            return listing(*args)
        with mock.patch.object(cfg._factory.os, "listdir", failing_listing):
            self.assertFalse(cfg.factory_reset())


class TestButtonDetection(unittest.TestCase):
    """The decision is separate from the hardware so that it remains testable: expressed = 0, released = 1."""

    def test_continuous_press_triggers_reset(self):
        self.assertTrue(cfg.button_held([0] * 30, required=15))

    def test_short_pressed_does_not_trigger(self):
        self.assertFalse(cfg.button_held([1]*5 + [0]*10 + [1]*15, required=15))

    def test_not_pressed(self):
        self.assertFalse(cfg.button_held([1] * 30, required=15))

    def test_pressed_later_also_counts(self):
        self.assertTrue(cfg.button_held([1]*10 + [0]*20, required=15))

    def test_button_bounce_interrupts_hold(self):
        # A brief letting go should reset the series.
        self.assertFalse(cfg.button_held([0]*10 + [1] + [0]*10, required=15))

    def test_empty_series_of_measurements(self):
        self.assertFalse(cfg.button_held([], required=15))


if __name__ == "__main__":
    unittest.main()
