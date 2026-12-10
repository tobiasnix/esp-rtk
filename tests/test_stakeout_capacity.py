# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    FakeClock,
    PID,
    _CostModel,
    _HeadWriter,
    _StoreCase,
    _Survey,
    _head,
    _real_open,
    _real_rename,
    compact,
    make_package,
    run,
    sample_package
)
from host_fakes import temporary_directory
import asyncio
import os
import shutil
import unittest
from unittest import mock
import stakeout

class TestImportCapacity(_StoreCase):
    """The import charges its file and never measures the flash twice (C4)."""

    def test_charge_comes_right_after_the_commit_and_is_timed(self):
        clock = FakeClock(self, suspension=3)
        charged = []

        def charge(size):
            charged.append((size, os.path.exists(self.path())))
            clock.advance(9)

        answer = self.add(charge=charge, remeasure=mock.Mock(side_effect=AssertionError))
        self.assertEqual(charged, [(answer["bytes"], True)])
        self.assertEqual(answer["timing_ms"]["capacity_refresh"], 9)

    def test_the_failure_path_after_the_commit_is_charged_too(self):
        charged = []
        with mock.patch.object(stakeout.TargetStore, "_remember", side_effect=MemoryError):
            self.refused_import("import_committed_response_failed", charge=charged.append)
        self.assertEqual(charged, [os.path.getsize(self.path())])

    def test_failures_before_the_commit_charge_nothing(self):
        charged = []
        remeasured = []
        for label, patch in (("reserve", mock.patch.object(self, "ok", lambda n: False)),
                             ("write", mock.patch.object(stakeout.os, "rename",
                                                         side_effect=OSError(5, "io")))):
            with self.subTest(label), patch:
                with self.assertRaises(stakeout.StakeoutError):
                    self.add(charge=charged.append,
                             remeasure=lambda: remeasured.append(True))
        self.assertEqual((charged, remeasured), ([], []))

    def test_an_unremovable_tmp_makes_the_next_check_measure(self):
        remeasured = []
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")), \
                mock.patch.object(stakeout.os, "remove", side_effect=OSError(5, "io")):
            self.refused_import("stakeout_write_failed",
                                remeasure=lambda: remeasured.append(True))
        self.assertEqual(remeasured, [True])
        self.assertEqual(self.files(), [self.name() + ".tmp"])


class TestWorkloadModel(_StoreCase):
    """G4/G5 on the host: every entry point on a heavy project, on a cost model."""

    BUDGET = 250
    STRAYS = 300

    def package(self, offset, huge=False):
        if huge:
            return make_package(targets=3, lines=1, coords_per_line=2000, offset=offset)
        return make_package(targets=20, lines=2, coords_per_line=200, offset=offset)

    def build_project(self):
        """Four sets (two with a damaged trailer), stale .tmp files, many strays."""
        self.ids = {}
        for label, offset, huge in (("huge", 0, True), ("plain", 1, False),
                                    ("bad_trailer", 2, False), ("truncated", 3, False)):
            self.ids[label] = self.add(self.package(offset, huge))["set_id"]
        path = lambda label: self.path(self.ids[label])
        data = self.read(path("bad_trailer"))
        self.write(path("bad_trailer"), data[:-stakeout.TRAILER_BYTES]
                   + b"x" * stakeout.TRAILER_BYTES)
        self.write(path("truncated"), self.read(path("truncated"))[:1000])
        folder = os.path.join(self.root, PID)
        self.ids["incomplete"] = "so-0000000e"
        self.write(os.path.join(folder, "so-0000000e.json.tmp"), b'{"kind"')
        self.write(path("huge") + ".tmp", self.read(path("huge"))[:5000])
        for i in range(self.STRAYS):
            name = ("stray-%03d.txt", "so-%08x.bak", "SO-%08X.json", "note %03d")[i % 4]
            self.write(os.path.join(folder, name % i), b"x" * (i % 7))
        for i in range(5):
            os.makedirs(os.path.join(folder, "folder-%d" % i))
        os.makedirs(os.path.join(folder, "so-0000000d.json"))

    def measure(self, label, call, *args, refused=None):
        self.model.begin()
        try:
            result = run(call(*args))
        except stakeout.StakeoutError as error:
            self.assertEqual(error.code, refused, label)
            result = None
        else:
            self.assertIsNone(refused, label)
        self.blocks[label] = self.model.end()
        return result

    def test_every_entry_point_stays_within_the_modeled_block_budget(self):
        self.build_project()
        ids = self.ids
        self.blocks = {}
        self.model = model = _CostModel()
        with model.installed():
            # Overview: a cold listing, then a cached one.
            store = self.fresh()
            sets = self.measure("overview, cold", store.sets, PID, FP)
            self.assertEqual({entry["set_id"]: entry["state"] for entry in sets},
                             {ids["huge"]: "ok", ids["plain"]: "ok",
                              ids["bad_trailer"]: "damaged", ids["truncated"]: "damaged",
                              ids["incomplete"]: "incomplete"})
            self.assertEqual(self.blocks["overview, cold"][1], store.last_load_block_ms)
            self.assertGreater(store.last_load_ms, store.last_load_block_ms)
            self.measure("overview, cached", store.sets, PID, FP)
            self.assertEqual((store.last_load_ms, store.last_load_block_ms), (0, 0))
            # Downloads: the 2000-vertex set, a small one, the damaged ones refused.
            for label, refused in (("huge", None), ("plain", None),
                                   ("bad_trailer", "set_damaged"),
                                   ("truncated", "set_damaged"),
                                   ("incomplete", "set_damaged")):
                writer = _HeadWriter()
                self.measure("download " + label, store.send_set, writer, PID, FP,
                             ids[label], _head, refused=refused)
                if refused is None:
                    self.assertEqual(writer.body, self.read(self.path(ids[label])))
            # Deleting the damaged sets from a cold store, then importing a second
            # huge set into the project, again cold, with the slow calls injected.
            for label in ("bad_trailer", "truncated", "incomplete"):
                self.measure("delete " + label, self.fresh().delete_set, PID, FP,
                             ids[label], 0)
            self.assertEqual(sorted(self.states().values()), ["ok", "ok"])
            body = compact(self.package(5, huge=True))
            self.assertLess(len(body), stakeout.MAX_IMPORT_BYTES)

            def probe(needed):
                model.inject("statvfs", model.STATVFS)
                return True

            importer = self.fresh()
            answer = self.measure("import", importer.import_package, body, self.check,
                                  probe, lambda size: None)
            timing = answer["timing_ms"]
            injected = dict(model.calls)
            worst, raw = self.blocks["import"]
            # Nothing is hidden: the diagnostics see every injected call.
            self.assertEqual(timing["gc"], model.GC)
            self.assertGreaterEqual(timing["max_capacity"], model.STATVFS)
            self.assertGreaterEqual(timing["max_serialize"], int(injected["dumps"]))
            self.assertGreaterEqual(timing["longest_block"], int(injected["parse"]))
            self.assertAlmostEqual(timing["longest_block"], raw, delta=2)
            self.assertGreater(raw, 2 * self.BUDGET)
            # Project deletion: the folder is set aside, then removed file by file.
            # (A stray subdirectory would keep it pending, see known-limitations.)
            for name in os.listdir(os.path.join(self.root, PID)):
                if os.path.isdir(os.path.join(self.root, PID, name)):
                    os.rmdir(os.path.join(self.root, PID, name))
            self.measure("delete project", self.delete_whole_project, importer)
            self.assertFalse(os.path.exists(os.path.join(self.root, PID)))
            self.assertFalse(os.path.exists(os.path.join(self.root, PID + ".deleting")))
            # Start-up settling: one folder of a deleted project, one to put back.
            gone = os.path.join(self.root, "project-gone.deleting")
            for i in range(120):
                self.write(os.path.join(gone, "so-%08x.json" % i), b"{}")
            self.write(os.path.join(self.root, "project-live.deleting",
                                    "so-0000000a.json"), b"{}")
            self.measure("reconcile", self.fresh().reconcile_deletions,
                         _Survey("project-live"))
            self.assertFalse(os.path.exists(gone))
            self.assertTrue(os.path.exists(os.path.join(self.root, "project-live",
                                                        "so-0000000a.json")))
        for label, (worst, raw) in sorted(self.blocks.items()):
            with self.subTest(label):
                self.assertLessEqual(worst, self.BUDGET, "%s: %s" % (label, self.blocks))
        for label in ("overview, cold", "download huge", "import", "delete project",
                      "reconcile"):
            self.assertGreater(self.blocks[label][1], 0, label)
        self.assertGreater(model.sleeps, 500)

    async def delete_whole_project(self, store):
        """What the web adapter does around the journal append, without the tracker."""
        self.assertTrue(store.begin_project_delete(PID))
        return await store.finish_project_delete(PID)


class TestImportDiagnostics(unittest.TestCase):
    """The import's timing_ms on a fake clock with injected operation costs."""

    def setUp(self):
        self.tmp = temporary_directory(self, prefix="stakeout-meter-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = stakeout.TargetStore(os.path.join(self.tmp, "stakeout"))
        logger = mock.patch.object(stakeout, "log")
        logger.start()
        self.addCleanup(logger.stop)

    def add(self, pkg=None, capacity=None, store=None):
        return run((store or self.store).import_package(
            compact(pkg or sample_package(PID)), lambda pid: FP,
            capacity or (lambda n: True)))

    def costs(self, clock, **costs):
        """Patches the heavy operations to cost the given ms on clock."""
        real_load = stakeout.TargetStore._load
        real_remember = stakeout.TargetStore._remember
        real_loads = stakeout.ujson.loads
        seen = {"dumps": 0}

        def loads(body):
            clock.advance(costs.get("parse", 0))
            return real_loads(body)

        async def listing(store, *args):
            clock.advance(costs.get("listing", 0))
            return await real_load(store, *args)

        def remember(store, *args):
            clock.advance(costs.get("remember", 0))
            return real_remember(store, *args)

        def rename(source, target):
            clock.advance(costs.get("rename", 0))
            return _real_rename(source, target)

        real_dumps = stakeout.ujson.dumps

        def dumps(value):
            text = real_dumps(value)
            cost = len(text) // costs.get("dumps_per", 1 << 30)
            seen["dumps"] = max(seen["dumps"], cost)
            clock.advance(cost)
            return text

        for patch in (mock.patch.object(stakeout.ujson, "loads", loads),
                      mock.patch.object(stakeout.ujson, "dumps", dumps),
                      mock.patch.object(stakeout.TargetStore, "_load", listing),
                      mock.patch.object(stakeout.TargetStore, "_remember", remember),
                      mock.patch.object(stakeout.os, "rename", rename)):
            patch.start()
            self.addCleanup(patch.stop)
        return seen

    def test_longest_block_includes_prefix_work(self):
        clock = FakeClock(self, suspension=40)
        self.costs(clock, parse=450, listing=100, rename=60)
        timing = self.add()["timing_ms"]
        self.assertEqual(timing["longest_block"], 450)
        self.assertEqual(timing["parse"], 450)

    def test_gc_before_the_parse_is_timed_at_a_service_point(self):
        clock = FakeClock(self, suspension=40)
        self.costs(clock, parse=120, listing=100, rename=60)
        events = []
        real_pause = stakeout._pause
        real_loads = stakeout.ujson.loads

        async def pause(meter):
            events.append("pause")
            await real_pause(meter)

        def collect():
            events.append("gc")
            clock.advance(400)

        def loads(body):
            events.append("parse")
            return real_loads(body)

        with mock.patch.object(stakeout, "_pause", pause), \
                mock.patch.object(stakeout.ujson, "loads", loads), \
                mock.patch.object(stakeout.gc, "collect", collect):
            timing = self.add()["timing_ms"]
        # A yield on each side: the collection is a block of its own, apart
        # from the parse, and it is the longest one here.
        self.assertEqual(events[:4], ["pause", "gc", "pause", "parse"])
        self.assertEqual(events.count("gc"), 1)
        self.assertEqual(timing["gc"], 400)
        self.assertEqual(timing["longest_block"], 400)
        self.assertEqual(timing["parse"], 120)

    def test_longest_block_includes_suffix_work(self):
        clock = FakeClock(self, suspension=40)
        self.costs(clock, parse=120, rename=200, remember=150)

        def capacity(size):
            clock.advance(300)          # a statvfs
            return True

        timing = self.add(capacity=capacity)["timing_ms"]
        # rename and the cache update follow the last yield: one stretch.
        self.assertEqual(timing["longest_block"], 350)
        self.assertEqual(timing["max_capacity"], 300)
        self.assertEqual(timing["max_dir"], 200)

    def test_longest_block_includes_capacity_and_ignores_other_tasks(self):
        clock = FakeClock(self, suspension=40)
        self.costs(clock, parse=120, listing=100, rename=60)

        def capacity(size):
            clock.advance(300)
            return True

        meters = []

        async def overview():
            # Another operation busy while the import is suspended.
            meter = stakeout._BlockMeter()
            meters.append(meter)
            for _ in range(500):
                clock.advance(1000)
                await stakeout._pause(meter)

        async def scenario():
            task = asyncio.ensure_future(overview())
            answer = await self.store.import_package(
                compact(sample_package(PID)), lambda pid: FP, capacity)
            await task
            return answer

        timing = run(scenario())["timing_ms"]
        self.assertEqual(timing["longest_block"], 300)
        self.assertEqual(timing["max_capacity"], 300)
        self.assertEqual(timing["max_dir"], 60)  # the rename
        self.assertEqual(meters[0].lap(), 1000)
        self.assertGreaterEqual(timing["max_pause"], 1000)

    def test_file_operations_report_their_slowest_call(self):
        clock = FakeClock(self, suspension=7)
        seen = self.costs(clock, dumps_per=40)
        costs = {"write": 13, "read": 21, "flush": 34, "close": 55}

        class Slow:
            def __init__(self, handle):
                self.handle = handle

            def write(self, data):
                clock.advance(costs["write"])
                return self.handle.write(data)

            def read(self, *args):
                clock.advance(costs["read"])
                return self.handle.read(*args)

            def flush(self):
                clock.advance(costs["flush"])
                return self.handle.flush()

            def close(self):
                clock.advance(costs["close"])
                return self.handle.close()

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

        def slow_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)
            return Slow(handle) if str(path).endswith(".tmp") else handle

        with mock.patch("builtins.open", slow_open):
            timing = self.add(make_package(targets=64))["timing_ms"]
        self.assertGreater(seen["dumps"], 0)
        self.assertEqual(timing["max_serialize"], seen["dumps"])
        for kind, cost in costs.items():
            self.assertEqual(timing["max_" + kind], cost, kind)

    def test_phase_wall_time_is_split_into_work_and_suspension(self):
        clock = FakeClock(self, suspension=7)
        self.costs(clock)
        reads = []
        writes = []

        class Slow:
            def __init__(self, handle):
                self.handle = handle

            def write(self, data):
                clock.advance(2)
                writes.append(len(data))
                return self.handle.write(data)

            def read(self, *args):
                clock.advance(3)
                reads.append(1)
                return self.handle.read(*args)

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def slow_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)
            return Slow(handle) if str(path).endswith(".tmp") else handle

        with mock.patch("builtins.open", slow_open):
            answer = self.add(make_package(targets=64))
        timing, size = answer["timing_ms"], answer["bytes"]
        pieces = -(-size // stakeout.WRITE_PIECE)
        for phase in ("validate", "write", "verify"):
            self.assertEqual(timing[phase + "_work"] + timing[phase + "_wait"],
                             timing[phase], phase)
        self.assertEqual(timing["write_work"], 2 * len(writes))
        self.assertEqual(timing["write_wait"], 7 * (size // stakeout.WRITE_PIECE))
        self.assertEqual(timing["verify_work"], 3 * len(reads))
        # The yield after the flush belongs to the verification.
        self.assertEqual(timing["verify_wait"], 7 * (pieces + 1))
        self.assertEqual(timing["validate_work"], 0)
        self.assertGreater(timing["validate_wait"], 0)
        self.assertEqual(timing["validate_wait"] % 7, 0)
        self.assertEqual(timing["max_pause"], 7)
        self.assertEqual(clock.sleeps, timing["pauses"])

    def test_diagnostics_are_constant_size_integers(self):
        timing = self.add(make_package(targets=300))["timing_ms"]
        self.assertEqual(set(timing), set(stakeout.TIMING_KEYS))
        for key, value in timing.items():
            self.assertIs(type(value), int, key)
        self.assertGreater(timing["pauses"], 5)

    def test_a_later_import_does_not_inherit_a_failed_ones_meter(self):
        FakeClock(self, suspension=3)
        baseline = self.add(make_package(targets=64, offset=0))["timing_ms"]
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")):
            with self.assertRaises(stakeout.StakeoutError):
                self.add(make_package(targets=64, offset=7))
        self.assertIs(self.store.busy, False)
        again = self.add(make_package(targets=64, offset=0, ),
                         store=stakeout.TargetStore(os.path.join(self.tmp, "other")))
        self.assertEqual(again["timing_ms"]["pauses"], baseline["pauses"])
        self.assertEqual(again["timing_ms"]["max_pause"], 3)

    def test_cancelled_import_leaves_no_meter_behind(self):
        FakeClock(self, suspension=3)

        async def scenario():
            task = asyncio.ensure_future(self.store.import_package(
                compact(make_package(targets=64)), lambda pid: FP, lambda n: True))
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIs(self.store.busy, False)
            return await self.store.import_package(
                compact(make_package(targets=64, offset=9)), lambda pid: FP,
                lambda n: True)

        timing = run(scenario())["timing_ms"]
        clean = self.add(make_package(targets=64, offset=9),
                         store=stakeout.TargetStore(os.path.join(self.tmp, "clean")))
        self.assertEqual(timing["pauses"], clean["timing_ms"]["pauses"])
        self.assertEqual(timing["longest_block"], 0)

    def test_failure_after_the_commit_still_closes_the_meter(self):
        FakeClock(self, suspension=3)
        with mock.patch.object(stakeout.TargetStore, "_remember", side_effect=MemoryError):
            with self.assertRaises(stakeout.StakeoutError) as caught:
                self.add(make_package(targets=64))
        self.assertEqual(caught.exception.code, "import_committed_response_failed")
        self.assertIs(self.store.busy, False)
        timing = self.add(make_package(targets=64, offset=5))["timing_ms"]
        self.assertEqual(timing["max_pause"], 3)
        self.assertEqual(timing["longest_block"], 0)
