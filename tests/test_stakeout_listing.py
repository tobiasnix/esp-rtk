# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    FakeClock,
    P256_PROP_VALUE_LENGTH,
    PID,
    SAMPLE_SET_ID,
    _StoreCase,
    _no_pause,
    canonical_set_id,
    make_package,
    run,
    set_doc
)
import builtins
import inspect
import json
import os
import shutil
from unittest import mock
import stakeout

class TestListing(_StoreCase):
    """Listings classify the files of a project (C2) and never change them."""

    def stage(self, final=None, tmp=None, set_id=SAMPLE_SET_ID):
        for suffix, data in (("", final), (".tmp", tmp)):
            if data is not None:
                self.write(self.path(set_id) + suffix, data)

    def test_classification_matrix(self):
        data = self.stored_sample()
        summary = json.loads(data)["summary"]
        body = data[:-stakeout.TRAILER_BYTES]
        same_length = bytes([data[0] ^ 1]) + data[1:]
        other = dict(summary, set_id="so-00000000")
        cases = [
            ("final, trailer valid", data, None, "ok"),
            ("final with an interior byte changed (found by downloads)", same_length,
             None, "ok"),
            ("final, trailer of another set", body + stakeout._trailer(other), None,
             "damaged"),
            ("final, truncated", data[:-1], None, "damaged"),
            ("final, no trailer", body, None, "damaged"),
            ("final, empty", b"", None, "damaged"),
            ("final, old flat layout", json.dumps(json.loads(data)).encode(), None,
             "damaged"),
            ("lone .tmp, complete", None, data, "incomplete"),
            ("lone .tmp, truncated", None, data[:100], "incomplete"),
            ("lone .tmp, empty", None, b"", "incomplete"),
            ("final and a .tmp", data, data[:100], "ok"),
            ("final and a complete .tmp", data, data, "ok"),
            ("damaged final and a complete .tmp", data[:-1], data, "damaged"),
        ]
        for label, final, tmp, state in cases:
            with self.subTest(label):
                shutil.rmtree(self.root, True)
                self.stage(final, tmp)
                before = self.snapshot()
                with self.immutable_patches():
                    store = self.fresh()
                    listed = self.sets(store)
                    self.assertEqual([(s["set_id"], s["state"]) for s in listed],
                                     [(SAMPLE_SET_ID, state)])
                    if state != "ok":
                        self.assertEqual(listed[0], {"set_id": SAMPLE_SET_ID,
                                                     "state": state})
                        self.refused("set_damaged", self.download, store=store)
                self.assertEqual(self.snapshot(), before)
                # Every state is deletable, with its .tmp.
                self.delete(store=store)
                self.assertEqual(self.files(), [])

    def test_an_incomplete_set_does_not_count_and_an_import_replaces_it(self):
        # One import time for both imports of the sample, so their bytes match
        # even across a second boundary.
        clock = mock.patch.object(stakeout, "now_seconds", return_value=846000000)
        clock.start()
        self.addCleanup(clock.stop)
        data = self.stored_sample()
        for k in range(3):
            self.add(make_package(targets=3, offset=k))
        self.stage(tmp=data[:100])
        self.assertEqual(sorted(self.states().values()), ["incomplete", "ok", "ok", "ok"])
        answer = self.add(store=self.fresh())
        self.assertEqual(answer["set_id"], SAMPLE_SET_ID)
        self.assertEqual(self.read(self.path()), data)
        self.assertNotIn(self.name() + ".tmp", self.files())
        self.assertEqual(sorted(self.states().values()), ["ok"] * 4)

    def test_unknown_names_are_ignored(self):
        data = self.stored_sample()
        for name in ("so-zzzzzzzz.json", "notes.txt", "so-3a4739b9.jsonx",
                     "so-3a4739b9.json.previous", "so-3a4739b9.json.tmp.tmp",
                     "SO-3A4739B9.json", "so-3a4739b9.JSON", ".json", ".json.tmp"):
            self.write(os.path.join(self.root, "project-a", name), data)
        os.makedirs(os.path.join(self.root, "project-a", "so-3a4739b8.json"))
        self.write(os.path.join(self.root, "project-ab", SAMPLE_SET_ID + ".json"), data)
        self.write(os.path.join(self.root, "project-a.deleting", SAMPLE_SET_ID + ".json"),
                   data)
        self.write(os.path.join(self.tmp, "tracking.stakeout-project-a.%s.json"
                                % SAMPLE_SET_ID), data)
        before = self.snapshot()
        with self.immutable_patches():
            self.assertEqual(self.sets(self.fresh(), project_id="project-a"), [])
        self.assertEqual(self.snapshot(), before)

    def test_missing_project_folder_is_an_empty_cacheable_listing(self):
        store = self.fresh()
        with self.immutable_patches():
            self.assertEqual(self.sets(store), [])
            self.assertEqual(store.orphaned(PID, FP), 0)
            self.assertIn(PID, store._cache)
            with mock.patch.object(stakeout.os, "ilistdir", side_effect=AssertionError):
                self.assertEqual(self.sets(store), [])
        self.assertFalse(os.path.exists(self.root))

    def test_errors_at_each_step_leave_no_cache_and_no_change(self):
        self.add()
        self.add(make_package(targets=3))
        before = self.snapshot()
        real_open = builtins.open

        def failing_handle(method, error):
            class Failing:
                def __init__(self, handle):
                    self.handle = handle

                def __getattr__(self, name):
                    if name == method:
                        raise error
                    return getattr(self.handle, name)

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    self.handle.close()

            def fake_open(path, mode="r", *args, **kwargs):
                return Failing(real_open(path, mode, *args, **kwargs))
            return mock.patch("builtins.open", fake_open)

        def failing_names(error):
            def names(path):
                yield (SAMPLE_SET_ID + ".json", 0x8000, 0)
                raise error
            return mock.patch.object(stakeout.os, "ilistdir", names)

        steps = [("ilistdir", lambda error: mock.patch.object(
                      stakeout.os, "ilistdir", side_effect=error)),
                 ("iteration", failing_names),
                 ("stat", lambda error: mock.patch.object(stakeout.os, "stat",
                                                          side_effect=error)),
                 ("open", lambda error: mock.patch("builtins.open", side_effect=error)),
                 ("seek", lambda error: failing_handle("seek", error)),
                 ("read", lambda error: failing_handle("read", error)),
                 ("parse", lambda error: mock.patch.object(stakeout.ujson, "loads",
                                                           side_effect=error))]
        for step, patch in steps:
            for error, code in ((MemoryError(), "stakeout_busy"),
                                (OSError(5, "io"), "stakeout_read_failed")):
                if step == "parse" and isinstance(error, OSError):
                    continue
                with self.subTest(step=step, error=type(error).__name__):
                    store = self.fresh()
                    with self.immutable_patches(), patch(error):
                        self.refused(code, store.sets, PID, FP)
                    self.assertNotIn(PID, store._cache)
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual(sorted(self.states(store).values()), ["ok", "ok"])

    def test_a_set_file_gone_meanwhile_is_a_change_not_damage(self):
        a, b = self.add()["set_id"], self.add(make_package(targets=3))["set_id"]
        real_trailer = stakeout._read_trailer
        gone = []

        def vanishing(path, *args):
            if not gone:
                gone.append(path)
                os.remove(path)
            return real_trailer(path, *args)

        store = self.fresh()
        with mock.patch.object(stakeout, "_read_trailer", vanishing):
            listed = self.sets(store)
        # Listed once more without the vanished set: never cached as damaged.
        survivor = b if gone[0] == self.path(a) else a
        self.assertEqual([(s["set_id"], s["state"]) for s in listed], [(survivor, "ok")])
        self.assertEqual(store.generation(PID), 1)

    def test_listing_never_renames_or_removes_during_recording_or_maintenance(self):
        # The store has no reading mode any more: the same code lists always.
        self.assertNotIn("recover", inspect.signature(stakeout.TargetStore.sets).parameters)
        data = self.stored_sample()
        self.add(make_package(targets=3))
        self.stage(tmp=data)
        self.stage(set_id="so-00000001", final=data[:-1], tmp=data)
        before = self.snapshot()
        with self.immutable_patches():
            listed = self.sets(self.fresh())
        self.assertEqual(sorted(s["state"] for s in listed), ["damaged", "incomplete", "ok"])
        self.assertEqual(self.snapshot(), before)

    def test_discovery_yields_while_walking_many_names(self):
        self.add()
        for index in range(200):
            self.write(os.path.join(self.root, PID, "stray-%03d" % index), b"")
        pauses = []
        real_pause = stakeout._pause

        async def pause(meter):
            pauses.append(True)
            await real_pause(meter)

        FakeClock(self)
        with mock.patch.object(stakeout, "_pause", pause):
            self.assertEqual(len(self.sets(self.fresh())), 1)
        # At the latest every YIELD_TARGETS names, and once after the trailer.
        self.assertGreaterEqual(len(pauses), 201 // stakeout.YIELD_TARGETS + 1)

    def test_four_large_sets_list_from_their_trailers(self):
        # Four P256-shaped files (host codec): written directly, larger than an
        # import could make them; the listing reads 4 KiB of each.
        written = {}
        with mock.patch.object(stakeout, "_pause", _no_pause):
            for k in range(4):
                pkg = make_package(targets=496, lines=4, coords_per_line=500, props=8,
                                   prop_value="v" * P256_PROP_VALUE_LENGTH, offset=k)
                plan = run(stakeout.validate_import(pkg))
                doc = set_doc(plan, project_created_at=FP, imported_at=100 + k)
                os.makedirs(os.path.join(self.root, PID), exist_ok=True)
                run(stakeout._store_set_file(self.path(doc["set_id"]), doc))
                written[doc["set_id"]] = os.path.getsize(self.path(doc["set_id"]))
        self.assertGreater(min(written.values()), 256 * 1024)
        reads = []
        parsed = []
        real_open, real_loads = builtins.open, stakeout.ujson.loads

        class Watched:
            def __init__(self, handle):
                self.handle = handle

            def read(self, *args):
                data = self.handle.read(*args)
                reads.append(len(data))
                return data

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def loads(data):
            parsed.append(len(data))
            return real_loads(data)

        store = self.fresh()
        with mock.patch("builtins.open", lambda *a, **k: Watched(real_open(*a, **k))), \
                mock.patch.object(stakeout.ujson, "loads", loads), \
                mock.patch.object(stakeout.ujson, "load", side_effect=AssertionError), \
                mock.patch.object(stakeout.hashlib, "sha256", wraps=stakeout.hashlib.sha256):
            listed = self.sets(store)
        self.assertEqual(sorted(s["set_id"] for s in listed), sorted(written))
        self.assertEqual(reads, [stakeout.TRAILER_BYTES] * 4)
        self.assertTrue(all(size < stakeout.TRAILER_BYTES for size in parsed))
        self.assertGreater(store.last_load_ms, 0)
        self.assertLessEqual(store.last_load_block_ms, store.last_load_ms)
        self.assertIs(type(store.last_load_block_ms), int)
        self.sets(store)
        self.assertEqual((store.last_load_ms, store.last_load_block_ms), (0, 0))

    def test_cold_delete_import_and_download_read_no_set_body(self):
        self.add()
        self.add(make_package(targets=3))
        other = canonical_set_id(make_package(targets=3))
        reads = []
        real_open = builtins.open

        class Watched:
            def __init__(self, path, handle):
                self.path, self.handle = path, handle

            def read(self, *args):
                data = self.handle.read(*args)
                reads.append((self.path, len(data)))
                return data

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def watched(path, mode="r", *args, **kwargs):
            return Watched(str(path), real_open(path, mode, *args, **kwargs))

        actions = (("delete", lambda store: self.delete(other, store=store)),
                   ("import", lambda store: self.add(make_package(targets=5), store=store)),
                   ("download", lambda store: self.download(store=store)))
        for label, action in actions:
            with self.subTest(label):
                del reads[:]
                with mock.patch("builtins.open", watched), \
                        mock.patch.object(stakeout.ujson, "load", side_effect=AssertionError):
                    action(self.fresh())
                sets = [(path, size) for path, size in reads if path.endswith(".json")]
                self.assertTrue(sets)
                if label == "download":
                    # The trailers of the listing, then the file in 1 KiB reads.
                    listing = [size for _, size in sets[:2]]
                    self.assertEqual(listing, [stakeout.TRAILER_BYTES] * 2)
                    self.assertTrue(all(size <= 1024 for _, size in sets[2:]))
                else:
                    # Only trailers: one read of TRAILER_BYTES per set file.
                    self.assertEqual([size for _, size in sets],
                                     [stakeout.TRAILER_BYTES] * len(sets))
