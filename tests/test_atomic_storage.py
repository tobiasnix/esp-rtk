# SPDX-License-Identifier: AGPL-3.0-only
"""Publication errors retain the old value or a provable committed new value."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401 - MicroPython modules
import cfg_store
import fsutil
import pointstore
import stakeout
import tracking.journal as journal
import tracking.archive as archive
from tracking import Tracker


class AtomicStorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = self.folder.name + "/value.json"
        self.write(self.path, {"value": "old"})

    def write(self, path, value):
        with open(path, "w") as target:
            json.dump(value, target)

    def read(self, path=None):
        with open(path or self.path) as source:
            return json.load(source)

    def replace(self, fs=os, validate=None):
        return fsutil.replace_json(self.path,
            lambda path: self.write(path, {"value": "new"}),
            validate or cfg_store._valid_json, fs=fs)

    def test_normal_path_validates_once_and_does_not_sync(self):
        valid = mock.Mock(wraps=cfg_store._valid_json)
        fs = mock.Mock(wraps=os)
        self.replace(fs, valid)
        valid.assert_called_once_with(self.path + ".tmp")
        fs.sync.assert_not_called()
        self.assertEqual(self.read(), {"value": "new"})

    def test_both_rename_failures_before_and_after_the_move(self):
        real = os.rename
        for phase in ("backup", "publish"):
            for moved in (False, True):
                with self.subTest(phase=phase, moved=moved):
                    self.write(self.path, {"value": "old"})
                    def rename(source, target):
                        selected = (target.endswith(".previous") if phase == "backup"
                                    else source.endswith(".tmp"))
                        if selected:
                            if moved: real(source, target)
                            raise OSError(5, "injected rename failure")
                        return real(source, target)
                    with mock.patch.object(os, "rename", rename):
                        if moved:
                            self.replace()
                        else:
                            with self.assertRaises(OSError): self.replace()
                    self.assertEqual(self.read(), {"value": "new" if moved else "old"})
                    self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_uncertain_publication_preserves_both_surviving_candidates(self):
        real_rename, real_stat = os.rename, os.stat
        failed = []
        def rename(source, target):
            if source.endswith(".tmp"):
                failed.append(True)
                raise OSError(5, "publication unknown")
            return real_rename(source, target)
        def stat(path):
            if failed: raise OSError(5, "cannot inspect outcome")
            return real_stat(path)
        with mock.patch.object(os, "rename", rename), mock.patch.object(os, "stat", stat):
            with self.assertRaises(fsutil.AtomicUncertain): self.replace()
        self.assertEqual(self.read(self.path + ".previous"), {"value": "old"})
        self.assertEqual(self.read(self.path + ".tmp"), {"value": "new"})
        self.assertFalse(os.path.exists(self.path))

    def test_real_stat_or_remove_errors_do_not_touch_the_target(self):
        for operation in ("stat", "remove"):
            with self.subTest(operation=operation):
                fs = mock.Mock(wraps=os)
                getattr(fs, operation).side_effect = OSError(5, "I/O failure")
                with self.assertRaises(OSError): self.replace(fs)
                self.assertEqual(self.read(), {"value": "old"})

    def test_io_error_validating_target_does_not_promote_a_fallback(self):
        self.write(self.path + ".tmp", {"value": "new"})
        def valid(path):
            if path == self.path: raise OSError(5, "read error")
            return cfg_store._valid_json(path)
        with mock.patch.object(os, "rename") as rename:
            with self.assertRaises(OSError):
                fsutil.recover_json(self.path, valid)
        rename.assert_not_called()
        self.assertEqual(self.read(), {"value": "old"})
        self.assertEqual(self.read(self.path + ".tmp"), {"value": "new"})

    def test_recovery_move_then_raise_validates_before_cleanup(self):
        os.rename(self.path, self.path + ".previous")
        self.write(self.path + ".tmp", {"value": "new"})
        real = os.rename
        def rename(source, target):
            real(source, target)
            raise OSError(5, "moved")
        with mock.patch.object(os, "rename", rename):
            self.assertTrue(cfg_store.recover_atomic(self.path))
        self.assertEqual(self.read(), {"value": "new"})
        self.assertFalse(os.path.exists(self.path + ".previous"))

    def test_cleanup_failure_does_not_report_committed_value_as_failed(self):
        fs = mock.Mock(wraps=os)
        calls = []
        def remove(path):
            calls.append(path)
            if len(calls) == 2: raise OSError(5, "cleanup failed")
            return os.remove(path)
        fs.remove.side_effect = remove
        self.replace(fs)
        self.assertEqual(self.read(), {"value": "new"})
        self.assertEqual(self.read(self.path + ".previous"), {"value": "old"})

    def test_unknown_stakeout_commit_keeps_temporary_for_inspection(self):
        temporary = self.path + ".tmp"
        self.write(temporary, {"value": "new"})
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "rename")), \
                mock.patch.object(stakeout.os, "stat", side_effect=OSError(5, "stat")):
            with self.assertRaises(stakeout.StakeoutError):
                stakeout._commit(temporary, self.path, {}, stakeout._BlockMeter())
        self.assertEqual(self.read(temporary), {"value": "new"})
        self.assertEqual(self.read(), {"value": "old"})

    def test_manifest_and_checkpoint_io_errors_retain_all_candidates(self):
        prefix = self.folder.name + "/survey"
        store = pointstore.FlashPointStore(prefix + ".points", autoload=False)
        store._activate_manifest(1, [])
        with mock.patch.object(pointstore, "open", side_effect=OSError(5, "read"), create=True), \
                mock.patch.object(pointstore.os, "rename") as rename:
            with self.assertRaises(OSError): store._load_manifest()
        rename.assert_not_called()
        tracker = Tracker(prefix, autoload=False)
        real_stat = os.stat
        def stat(path):
            if path == tracker.checkpoint_path: raise OSError(5, "stat")
            return real_stat(path)
        with mock.patch.object(journal.os, "stat", side_effect=stat), \
                mock.patch.object(journal.os, "rename") as rename:
            with self.assertRaisesRegex(ValueError, "files retained"):
                tracker._load_checkpoint()
        rename.assert_not_called()

    def test_cooperative_checkpoint_io_errors_stop_before_adoption_or_mutation(self):
        prefix = self.folder.name + "/survey"
        writer = Tracker(prefix)
        writer.create_project("synthetic recovery source")
        writer._write_checkpoint()
        writer.close()
        paths = tuple(writer.checkpoint_path + suffix for suffix in ("", ".tmp", ".previous"))
        complete = Path(paths[0]).read_bytes()
        real_stat, real_open = os.stat, open
        for operation in ("stat", "read"):
            for failed_index, failed_path in enumerate(paths):
                with self.subTest(operation=operation, candidate=failed_index):
                    for index, path in enumerate(paths):
                        Path(path).write_bytes(b"{broken" if index < failed_index else complete)
                    reader = Tracker(prefix, autoload=False, point_store_autoload=False)
                    before = {p.name: p.read_bytes() for p in Path(self.folder.name).rglob("*")
                              if p.is_file()}
                    def stat(path):
                        if operation == "stat" and path == failed_path:
                            raise OSError(5, "synthetic stat failure")
                        return real_stat(path)
                    def read(path, *args, **kwargs):
                        if operation == "read" and path == failed_path:
                            raise OSError(5, "synthetic read failure")
                        return real_open(path, *args, **kwargs)
                    pauses = []
                    steps = reader._load_checkpoint_steps()
                    try:
                        with mock.patch.object(journal.os, "stat", stat), \
                                mock.patch.object(journal, "open", read, create=True), \
                                mock.patch.object(journal.os, "rename") as rename:
                            with self.assertRaisesRegex(ValueError, "files retained"):
                                for item in steps: pauses.append(item)
                            rename.assert_not_called()
                        # M5 services after history inspection and each successful
                        # stat; M4 refuses unknown storage without trying an ancestor.
                        self.assertEqual(len(pauses), 1 + failed_index + (operation == "read"))
                        self.assertTrue(all(item is journal._SERVICE_PAUSE for item in pauses))
                        self.assertFalse(reader.projects)
                        self.assertEqual(before, {
                            p.name: p.read_bytes() for p in Path(self.folder.name).rglob("*")
                            if p.is_file()})
                    finally:
                        steps.close()
                        reader.close()

    def test_archive_previous_recovers_after_incomplete_new_file(self):
        tracker = Tracker(self.folder.name + "/survey", autoload=False)
        os.mkdir(tracker.archive_dir)
        path = tracker.archive_index_path
        self.write(path + ".previous", {"kind": "survey_archive_index", "archives": [{"id": "old"}]})
        with open(path + ".tmp", "w") as target: target.write('{"kind":')
        self.assertTrue(tracker._load_archives())
        self.assertEqual(tracker.archives, [{"id": "old"}])
        self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(path + ".previous"))
        self.assertTrue(tracker._load_archives())
        self.assertEqual(tracker.archives, [{"id": "old"}])

    def test_archive_candidate_read_error_does_not_select_older_previous(self):
        tracker = Tracker(self.folder.name + "/survey", autoload=False)
        os.mkdir(tracker.archive_dir)
        path = tracker.archive_index_path
        self.write(path + ".previous", {"kind": "survey_archive_index", "archives": [{"id": "old"}]})
        real_open = open
        def read(pathname, *args):
            if pathname == path + ".tmp": raise OSError(5, "read error")
            return real_open(pathname, *args)
        with mock.patch.object(archive, "open", read, create=True), \
                mock.patch.object(archive.os, "rename") as rename:
            self.assertFalse(tracker._load_archives())
        rename.assert_not_called()
        self.assertTrue(os.path.exists(path + ".previous"))

    def test_unreadable_archive_previous_is_not_an_empty_inventory(self):
        tracker = Tracker(self.folder.name + "/survey", autoload=False)
        os.mkdir(tracker.archive_dir)
        self.write(tracker.archive_index_path + ".previous", {"not": "an index"})
        self.assertFalse(tracker._load_archives())
        self.assertTrue(os.path.exists(tracker.archive_index_path + ".previous"))
