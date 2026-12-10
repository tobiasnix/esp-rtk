# SPDX-License-Identifier: AGPL-3.0-only
"""Every #85b writer on filesystem-operation and actual LittleFS block cuts."""
import asyncio
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import support  # noqa: F401 - MicroPython modules
import cfg_store
import pointstore
import stakeout
import tracking
import tracking.journal as journal
from powercut import Injector, PowerCut
from restore_power_cut_fixtures import littlefs
from stakeout_store_fixtures import make_package, set_doc


KINDS = ("config", "manifest", "index", "checkpoint", "archive", "stakeout")


class WriteCase:
    """Real owner writers, using small public-format inventories."""
    def __init__(self, kind, prefix, seed=False):
        self.kind, self.prefix = kind, prefix
        self.tracker = self.store = None
        if kind == "config":
            self.path = prefix + ".config.json"
            if seed:
                assert cfg_store.atomic_dump(self.path, {"value": "old"}, lambda *a: None)
        elif kind == "manifest":
            self.store = pointstore.FlashPointStore(prefix + ".points")
            if seed: self.store._activate_manifest(1, [])
        elif kind == "stakeout":
            plan = asyncio.run(stakeout.validate_import(make_package(targets=3)))
            self.doc = set_doc(plan, project_created_at=1, imported_at=2)
            self.path = prefix + ".set.json"
        else:
            self.tracker = tracking.Tracker(prefix)
            if kind == "index":
                if seed:
                    self.tracker._event_sequence = 1
                    self.tracker._write_index()
            elif kind == "checkpoint":
                if seed:
                    self.tracker.create_project("old")
                    self.tracker._write_checkpoint()
            elif seed:
                self.tracker.archives = [{"id": "old"}]
                self.tracker._write_archive_index()

    def write(self):
        if self.kind == "config":
            assert cfg_store.atomic_dump(self.path, {"value": "new"}, lambda *a: None)
        elif self.kind == "manifest":
            self.store._activate_manifest(2, [])
        elif self.kind == "index":
            self.tracker._event_sequence = 2
            self.tracker._write_index()
        elif self.kind == "checkpoint":
            self.tracker.projects[0]["name"] = "new"
            self.tracker._write_checkpoint()
        elif self.kind == "archive":
            self.tracker.archives = [{"id": "new"}]
            self.tracker._write_archive_index()
        else:
            asyncio.run(stakeout._store_set_file(self.path, self.doc))

    def close(self):
        if self.store: self.store.close()
        if self.tracker:
            self.tracker.point_store.close()
            self.tracker._sync_journal(True)


def recovered(kind, prefix):
    if kind == "config":
        path = prefix + ".config.json"
        assert cfg_store.recover_atomic(path)
        return cfg_store._read_dict(path)["value"]
    if kind == "manifest":
        store = pointstore.FlashPointStore(prefix + ".points")
        try: return {1: "old", 2: "new"}[store.generation]
        finally: store.close()
    if kind == "stakeout":
        path = prefix + ".set.json"
        try:
            with stakeout.open(path, "r") as source:
                value = stakeout.ujson.loads(source.read())
        except OSError as error:
            if error.args[0] == 2: return "old"
            raise
        summary = stakeout._read_trailer(path, value["project_id"], value["set_id"])
        assert summary is not None
        with stakeout.open(path, "rb") as source: raw = source.read()
        assert stakeout._hex(stakeout.hashlib.sha256(raw[:summary["body_bytes"]]).digest()) == summary["body_sha256"]
        return "new"
    tracker = tracking.Tracker(prefix, autoload=False)
    try:
        if kind == "index":
            tracker._recover_index()
            with journal.open(tracker.index_path, "r") as source:
                return {1: "old", 2: "new"}[journal.ujson.loads(source.read())["global_sequence"]]
        if kind == "checkpoint":
            tracker._load_checkpoint()
            return tracker.projects[0]["name"]
        assert tracker._load_archives()
        return tracker.archives[0]["id"]
    finally:
        tracker.point_store.close()


class AtomicPowerCutTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)

    def test_each_writer_before_and_after_every_rename_and_at_all_write_steps(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                initial = self.folder.name + "/" + kind
                os.mkdir(initial)
                seed = WriteCase(kind, initial + "/survey", seed=True)
                seed.close()
                run, image = initial + "-run", initial + "-cut"
                shutil.copytree(initial, run)
                case = WriteCase(kind, run + "/survey")
                with Injector(run, after_rename=True) as injector:
                    case.write()
                case.close()
                total = injector.count
                self.assertGreater(total, 0)
                shutil.rmtree(run)
                outcomes = set()
                for crash_at in range(1, total + 1):
                    shutil.copytree(initial, run)
                    case = WriteCase(kind, run + "/survey")
                    with Injector(run, image, crash_at, after_rename=True):
                        with self.assertRaises(PowerCut, msg=(kind, crash_at)):
                            case.write()
                    case.close()
                    # The new fixture patches owner open bindings also outside
                    # injection, so use the real shim to boot the frozen copy.
                    with Injector(image):
                        value = recovered(kind, image + "/survey")
                        self.assertIn(value, ("old", "new"), (kind, crash_at))
                        self.assertEqual(recovered(kind, image + "/survey"), value)
                    outcomes.add(value)
                    shutil.rmtree(run); shutil.rmtree(image)
                self.assertEqual(outcomes, {"old", "new"})

    @unittest.skipUnless(littlefs, "littlefs-python not installed")
    def test_each_writer_at_every_littlefs_program_and_erase_cut(self):
        from lfs_image import Volume
        for kind in KINDS:
            with self.subTest(kind=kind):
                with Volume() as volume:
                    seed = WriteCase(kind, "survey", seed=True)
                    seed.close()
                    initial = volume.image()
                with Volume(initial) as volume:
                    case = WriteCase(kind, "survey")
                    volume.context.writes = 0
                    case.write()
                    total = volume.context.writes
                    case.close()
                with Volume(initial) as volume:
                    case = WriteCase(kind, "survey")
                    volume.context.writes = 0
                    volume.cut_before(*range(total + 1))
                    case.write()
                    images = volume.images()
                    case.close()
                self.assertGreater(total, 0)
                outcomes = set()
                for point, image in images.items():
                    with Volume(image):
                        value = recovered(kind, "survey")
                        self.assertIn(value, ("old", "new"), (kind, point))
                        self.assertEqual(recovered(kind, "survey"), value)
                        outcomes.add(value)
                self.assertEqual(outcomes, {"old", "new"})
