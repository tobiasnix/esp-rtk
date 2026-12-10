# SPDX-License-Identifier: AGPL-3.0-only
"""#138 batch 2a: the write fence at the seven survey-writer leaves.

After any exception at one of the seven write, flush or close calls on the
point writer or the journal writer, that handle is never written, flushed,
closed or released again; with the production trip wired the device records
the cause in the RTC slot and hard-resets without allocating. The native
tests run the real firmware under MicroPython 1.28 on a LittleFS RAM volume
(tests/native_store_driver.py): a wrapper around the real handle locks the
heap and raises a preallocated error, the simulated reset is counted, and
every trip image is reloaded twice, the second start-up on the image the first
one left. Names are synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import ast
import asyncio
import gc
import inspect
import os
import tempfile
import unittest
import warnings
from unittest import mock

import pointstore
import tracking
from maintenance_fixtures import native_store
from restore_power_cut_fixtures import close, fix
from source_checks import has_internal_sources

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FENCED = "Survey writes are stopped after a storage error; restart the device."
OPS = {"point_write_append": 1, "point_write_undo": 1, "point_flush": 2, "point_close": 3,
       "journal_write": 4, "journal_flush": 5, "journal_close": 6}
_NATIVE = {}
# #146 P-R: the functions whose rewrite publication latches op 7 through fence_leaf.
REWRITE_BOUNDARIES = ("rewrite", "rewrite_async")


def native(scenario, arg=None):
    key = (scenario, arg)
    if key not in _NATIVE:
        _NATIVE[key] = native_store(scenario, arg)
    return _NATIVE[key]


def ready(boot):
    return boot["state"], boot.get("cause")


def firmware_files():
    """Every Python file of the repository outside tests, tools and docs."""
    for root, dirs, names in os.walk(REPO):
        relative = os.path.relpath(root, REPO)
        if relative != "." and relative.split(os.sep)[0] in (
                ".git", ".worktrees", ".superpowers", "tests", "tools", "docs"):
            dirs[:] = []
            continue
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(root, name)


class NativeLeafTests(unittest.TestCase):
    """The seven real leaves with production wiring (main.py's set_storage_trip)."""

    def assert_trip_image_reloads(self, run):
        """Two consumed start-ups of the trip image: ready, the acknowledged survey."""
        first, second = run["trip"]
        self.assertEqual(ready(first), ("ready", None), run["leaf"])
        self.assertEqual(ready(second), ("ready", None), run["leaf"])
        self.assertEqual(first["survey"], second["survey"], run["leaf"])
        # A reset loses only what a power cut at the same instant loses: the image
        # just before the failing call loads the same survey.
        self.assertEqual(first["survey"], run["before"][0]["survey"], run["leaf"])
        self.assertEqual(first["survey"], run["acknowledged"], run["leaf"])
        self.assertEqual(run["before"][0]["survey"], run["before"][1]["survey"])

    def test_each_of_the_seven_leaves_reaches_the_reset_with_the_heap_locked(self):
        runs = native("fence_leaves", "prod")
        self.assertEqual([run["leaf"] for run in runs], list(OPS))
        for run in runs:
            with self.subTest(leaf=run["leaf"]):
                op = OPS[run["leaf"]]
                self.assertEqual(run["fired"], 1)
                self.assertEqual(run["resets"], 1)
                # From the fault to the reset the heap stayed locked, the GC off, and
                # no block was programmed or erased; nothing after the reset either.
                self.assertEqual((run["heap_locked_at_reset"], run["gc_enabled_at_reset"]),
                                 (1, 0))
                self.assertEqual(run["writes_fault_to_reset"], [0, 0])
                self.assertEqual(run["writes_after_trip"], [0, 0])
                self.assertEqual(run["unlocked"], 1)
                # Every latch holds the op and the errno; the slot names them.
                self.assertEqual(run["store_latch"], [op, 28])
                self.assertEqual(run["tracker_latch"], [op, 28])
                self.assertEqual(run["slot"], [1, 1, op, 28])
                # The failed handle was never called again and is still referenced.
                self.assertEqual(run["after_fire"], 0)
                self.assertTrue(run["handle_kept"])
                self.assert_trip_image_reloads(run)

    def test_reset_is_reached_when_the_owner_is_broken(self):
        for run in native("fence_leaves", "broken"):
            with self.subTest(leaf=run["leaf"]):
                op = OPS[run["leaf"]]
                self.assertEqual((run["resets"], run["heap_locked_at_reset"]), (1, 1))
                self.assertEqual(run["writes_fault_to_reset"], [0, 0])
                self.assertEqual(run["writes_after_trip"], [0, 0])
                # The leaf's own latch holds the op (errno 0: the owner failed first).
                latch = run["store_latch"] if run["leaf"].startswith("point") \
                    else run["tracker_latch"]
                self.assertEqual(latch, [op, 0])
                self.assertEqual(run["slot"], [1, 1, op, 0])
                self.assertEqual(run["after_fire"], 0)
                self.assert_trip_image_reloads(run)

    def test_no_collection_runs_between_handler_entry_and_reset_with_an_unlocked_heap(self):
        """Fix round 1, finding 1: the heap stays unlocked, a collection is due at the next
        allocation (gc.threshold(0)) and an unreachable LittleFS writer still holds
        bytes in its cache. A collection at the helper's frame allocation would run its
        finaliser and program blocks before the latch; the handler's first statement,
        the built-in gc.disable(), prevents it."""
        runs = native("fence_gc", "prod")
        self.assertEqual([run["leaf"] for run in runs], list(OPS))
        for run in runs:
            with self.subTest(leaf=run["leaf"]):
                op = OPS[run["leaf"]]
                self.assertEqual((run["fired"], run["resets"]), (1, 1))
                self.assertEqual(run["gc_enabled_at_reset"], 0)
                self.assertEqual(run["writes_fault_to_reset"], [0, 0])
                self.assertEqual(run["writes_after_trip"], [0, 0])
                self.assertEqual(run["latch"], [op, 28])
                self.assertEqual(run["slot"], [1, 1, op, 28])
                # The orphan was there and dirty: collected after the reset, it writes.
                self.assertGreater(run["orphan_flushed_after"][0], 0)
                first, second = run["trip"]
                self.assertEqual((ready(first), ready(second)), (("ready", None),) * 2)
                self.assertEqual(first["survey"], run["acknowledged"])
                self.assertEqual(second["survey"], run["acknowledged"])

    def test_without_trip_an_unlocked_fault_reraises_the_original_and_restores_gc(self):
        for run in native("fence_gc", "notrip"):
            with self.subTest(leaf=run["leaf"]):
                self.assertEqual(run["resets"], 0)
                self.assertTrue(run["caught_is_original"])
                self.assertTrue(run["gc_enabled_after"])
                self.assertEqual(run["latch"], [OPS[run["leaf"]], 28])

    def test_without_trip_a_broken_owner_or_huge_errno_reraises_the_original_and_restores_gc(self):
        result = native("fence_variants")
        for label in ("broken_owner", "huge_errno"):
            with self.subTest(label=label):
                run = result[label]
                self.assertEqual(run["resets"], 0)
                self.assertTrue(run["caught_is_original"])
                self.assertTrue(run["gc_enabled_after"])
                self.assertEqual(run["store_latch"], [1, 0])
                self.assertEqual(run["after_fire"], 0)
                self.assertEqual(run["refused"], "OSError: " + FENCED)
                for boot in run["reloads"]:
                    self.assertEqual(ready(boot), ("ready", None))
                    self.assertEqual(boot["survey"], run["acknowledged"])
        self.assertEqual(result["huge_errno"]["tracker_latch"], [1, 0])

    def test_compaction_after_a_point_latch_without_journal_handle_refuses_with_zero_mutations(self):
        # The second run clears the tracker latch first: the point-store latch alone refuses.
        for label in ("compaction", "compaction_store_latch_only"):
            with self.subTest(label=label):
                run = native("fence_variants")[label]
                self.assertTrue(run["journal_handle_absent"])
                self.assertEqual(run["store_latch"], [1, 28])
                self.assertEqual(run["compaction"], "OSError: " + FENCED)
                self.assertEqual(run["writes"], [0, 0])
                self.assertTrue(run["files_unchanged"])
                for boot in run["reloads"]:
                    self.assertEqual(ready(boot), ("ready", None))
                    self.assertEqual(boot["survey"], run["before"][0]["survey"])

    def test_staging_probe_and_benchmark_trackers_latch_without_reset(self):
        result = native("fence_staging")
        self.assertEqual(sorted(result), ["benchmark", "probe", "reactivation", "restore"])
        for label, run in result.items():
            with self.subTest(label=label):
                # The production tracker is wired, the others never are.
                self.assertTrue(run["production_wired"])
                self.assertEqual(run["other_trips"], [])
                self.assertGreaterEqual(run["others"], 1)
                # A fault in the other tracker's writer latches only that tracker.
                self.assertEqual(run["fired"], 1)
                self.assertEqual(run["resets"], 0)
                self.assertEqual(run["production_latches"], [[0, 0], [0, 0]])
                self.assertIn(run["faulted_latch"], ([1, 28], [2, 28], [3, 28], [4, 28],
                                                     [5, 28], [6, 28]))
                self.assertTrue(run["outcome"].startswith("OSError"), run["outcome"])
                self.assertEqual(run["live_after"], run["live_before"])
                for boot in run["reloads"]:
                    self.assertEqual(ready(boot), ("ready", None))
                    self.assertEqual(boot["survey"], run["live_after"])

    def test_trip_runs_during_load_and_running(self):
        result = native("fence_load")
        load = result["load"]
        # The replay writes the tombstone the point store lost; that write fails.
        self.assertEqual(load["healthy_state"], "ready")
        self.assertEqual(load["replayed"], 1)
        self.assertEqual((load["resets"], load["heap_locked_at_reset"]), (1, 1))
        self.assertEqual(load["slot"], [1, 1, 1, 28])
        self.assertEqual(load["store_latch"], [1, 28])
        self.assertEqual(load["writes_fault_to_reset"], [0, 0])
        self.assertEqual(load["writes_after_trip"], [0, 0])
        for boot in load["trip"]:
            self.assertEqual(ready(boot), ("ready", None))
            self.assertEqual(boot["survey"], load["healthy"])
        running = result["running"]
        self.assertEqual((running["resets"], running["slot"]), (1, [1, 1, 1, 28]))
        for boot in running["trip"]:
            self.assertEqual(ready(boot), ("ready", None))


@unittest.skipUnless(has_internal_sources(REPO), "The hardware drill tool stays in the development tree")
class NativeDrillTests(unittest.TestCase):
    """The drill main.py of D2a.1 (tools/drill/fence_drill_main.py), each boot a fresh
    MicroPython interpreter with the fake RTC holding what the previous boot left."""

    def test_drill_main_trips_on_fresh_boots_and_stops_at_the_streak_without_cfg(self):
        import base64
        import json
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-drill-")
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        rtc, boots = b"[    1.0] INFO  SYS   synthetic history before the drill", []
        for _ in range(7):
            job = os.path.join(folder, "job.json")
            with open(job, "w") as target:
                json.dump({"rtc": base64.b64encode(rtc).decode(), "boots": 5,
                           "drill": os.path.join(REPO, "tools", "drill",
                                                 "fence_drill_main.py")}, target)
            result = native_store("fence_drill", job)
            rtc = base64.b64decode(result.pop("rtc"))
            boots.append(result)
        for streak, boot in enumerate(boots[:5], 1):
            # The real trip of the real point-write leaf on the RAM volume.
            self.assertEqual((boot["outcome"], boot["resets"]), ("reset", 1))
            self.assertEqual(boot["slot"], [1, streak, 1, 28])
            self.assertTrue(boot["cfg_imported"])
            self.assertIn("filler.bin", boot["faultram"])
            self.assertLessEqual(boot["rtc_bytes"], 2048)
        for boot in boots[5:]:
            # Streak 5 reached: the result, without importing cfg (the slot stays flag 1).
            self.assertEqual((boot["outcome"], boot["resets"], boot["cfg_imported"]),
                             ("done", 0, False))
            self.assertEqual(boot["slot"], [1, 5, 1, 28])
        # The flight-recorder history before the drill is still behind the slot.
        self.assertIn(b"synthetic history before the drill", rtc)
        # Every phase reports a FENCE-DRILL line, so a stalled one is visible.
        for boot in boots[:5]:
            progress = boot["progress"]
            self.assertTrue(all(line.startswith("FENCE-DRILL ") for line in progress), progress)
            kinds = [line.split()[1] for line in progress]
            self.assertEqual(kinds[:4], ["BOOT", "MKFS", "TRACKER", "FILLED"], progress)
            self.assertEqual(set(kinds[4:]), {"CAPTURE"}, progress)
            self.assertLessEqual(len(kinds[4:]), 16)
        for boot in boots[5:]:
            self.assertEqual([line.split()[1] for line in boot["progress"]], ["DONE"])

    # One drill boot of the first device run (V17.0.0-rc18 drill, 2026-11-12): 280 134
    # block reads (15 986 656 bytes), 38 911 programs (4 744 640 bytes) and 2 145 erases
    # in the native count; on the device it had not finished the first fill after 600 s.
    FIRST_DEVICE_RUN = {"reads": 280134, "read_bytes": 15986656, "programs": 38911,
                        "program_bytes": 4744640, "erases": 2145}

    def test_one_drill_boot_needs_a_small_fraction_of_the_first_runs_block_calls(self):
        """Host-speed independent: the block-device calls and bytes of one drill boot."""
        import json
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-drill-count-")
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        job = os.path.join(folder, "job.json")
        with open(job, "w") as target:
            json.dump({"rtc": "", "boots": 5,
                       "drill": os.path.join(REPO, "tools", "drill", "fence_drill_main.py")},
                      target)
        boot = native_store("fence_drill", job)
        self.assertEqual((boot["outcome"], boot["slot"]), ("reset", [1, 1, 1, 28]))
        calls = boot["blocks"]
        # Block-device calls (each a Python method call on the board): at most a
        # twentieth of the first run, and an absolute bound per boot.
        for key, limit in (("reads", 8000), ("programs", 1500)):
            with self.subTest(key=key):
                self.assertLessEqual(calls[key] * 20, self.FIRST_DEVICE_RUN[key], calls)
                self.assertLessEqual(calls[key], limit, calls)
        # Erases and bytes follow from the volume the tracker's flash reserve needs
        # filled (about 440 KB, once per boot instead of before every capture).
        self.assertLessEqual(calls["erases"], 200, calls)
        # No block-sized allocation per call: at most a small view object each
        # (the first run allocated a 4 KiB erase block or a read copy per call).
        for label, used in boot["heap_per_call"].items():
            with self.subTest(call=label):
                self.assertLessEqual(used, 64, boot["heap_per_call"])
        for key in ("erases", "read_bytes", "program_bytes"):
            with self.subTest(key=key):
                self.assertLessEqual(calls[key] * 8, self.FIRST_DEVICE_RUN[key], calls)


class _HostStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-fence-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "survey")
        self.addCleanup(gc.enable)


class Recorder:
    """A handle that records every call; raises error at the chosen call."""

    def __init__(self, fail=None, error=None):
        self.calls, self.fail, self.error = [], fail, error

    def _call(self, name):
        self.calls.append(name)
        if name == self.fail:
            raise self.error

    def write(self, data): self._call("write"); return len(data)
    def flush(self): self._call("flush")
    def close(self): self._call("close")


class ArgsProbe(OSError):
    """An error that records the latches when the fence reads its args."""

    seen = None
    latches = None

    @property
    def args(self):
        ArgsProbe.seen = [list(latch) for latch in ArgsProbe.latches()]
        return (28,)


class HostFenceTests(_HostStore):
    def started(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(lambda: (setattr(tracker.point_store, "_latch", [0, 0]),
                                 setattr(tracker, "_latch", [0, 0]), close(tracker)))
        tracker.create_project("Alpha")
        tracker.start_line("Line A", .2)
        for index in range(2): tracker.add_vertex(fix(index))
        return tracker

    def test_latch_holds_op_with_errno_zero_before_extraction(self):
        tracker = self.started()
        store = tracker.point_store
        ArgsProbe.latches = lambda: (store._latch, tracker._latch)
        error = ArgsProbe("probe")
        trips = []
        tracker.set_storage_trip(lambda op, errno: trips.append((op, errno, gc.isenabled())))
        real = store._writer
        store._writer = Recorder("write", error)
        with self.assertRaises(ArgsProbe) as raised:
            tracker.add_vertex(fix(5))
        self.assertIs(raised.exception, error)
        # When the fence read error.args every latch already held [op, 0].
        self.assertEqual(ArgsProbe.seen, [[1, 0], [1, 0]])
        self.assertEqual((store._latch, tracker._latch), ([1, 28], [1, 28]))
        # The trip ran with the GC disabled and got the bounded errno.
        self.assertEqual(trips, [(1, 28, False)])
        self.assertTrue(gc.isenabled())
        store._writer = real
        # Only small integers are stored, masked to 16 bits.
        for value, stored in ((28, 28), (-0x101, 0xfeff), (-32768, 0x8000), (65535, 65535),
                              (65536, 0), (-32769, 0), (1 << 100, 0), (True, 0), ("x", 0)):
            with self.subTest(value=value):
                latch_store = pointstore.FlashPointStore(os.path.join(self.tmp.name, "x%s" % stored))
                latch_store._trip = None
                pointstore.fence_leaf(latch_store, 2, OSError(value))
                self.assertEqual(latch_store._latch, [2, stored])

    def test_fence_leaf_source_follows_the_specification(self):
        tree = ast.parse(inspect.getsource(pointstore.fence_leaf))
        body = tree.body[0].body
        self.assertEqual(ast.unparse(body[0]), "_gc_disable()")
        self.assertEqual(ast.unparse(body[1]), "trip = store._trip")
        outer = body[2]
        self.assertIsInstance(outer, ast.Try)
        self.assertEqual(len(body), 3)
        final = [ast.unparse(node) for node in outer.finalbody]
        self.assertEqual(final, ["if trip is not None:\n    trip(op, store._latch[1])",
                                 "_gc_enable()"])
        # Op with errno 0 into every latch before error.args is read, which sits
        # in its own try; only bounded small integers are masked.
        text = ast.unparse(outer)
        self.assertLess(text.index("latch[1] = 0"), text.index("error.args"))
        self.assertLess(text.index("platch[0] = op"), text.index("error.args"))
        inner = [node for node in ast.walk(outer) if isinstance(node, ast.Try)
                 and node is not outer]
        self.assertEqual(len(inner), 1)
        self.assertIn("error.args", ast.unparse(inner[0].body[0]))
        self.assertIn("type(v) is int and -32768 <= v <= 65535", text)
        self.assertEqual(text.count("& 65535") + text.count("& 0xffff"), 1)

    def test_exactly_seven_leaf_clauses_at_the_named_calls(self):
        expected = {("pointstore.py", "append", "self._writer.write", 1),
                    ("pointstore.py", "remove_last", "self._writer.write", 1),
                    ("pointstore.py", "sync", "self._writer.flush", 2),
                    ("pointstore.py", "close", "self._writer.close", 3),
                    ("tracking/journal.py", "_write_journal_event",
                     "self._journal_writer.write", 4),
                    ("tracking/journal.py", "_sync_journal", "self._journal_writer.flush", 5),
                    ("tracking/journal.py", "_sync_journal", "self._journal_writer.close", 6)}
        found, rewrites = [], []
        for path in firmware_files():
            if True:
                with open(path) as source: tree = ast.parse(source.read())
                for function in ast.walk(tree):
                    if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    for node in ast.walk(function):
                        if not isinstance(node, ast.Try): continue
                        for handler in node.handlers:
                            calls = [call for call in ast.walk(handler)
                                     if isinstance(call, ast.Call) and
                                     ast.unparse(call.func) == "fence_leaf"]
                            for call in calls:
                                if call.args[1].value == 7:
                                    # #146 P-R: the rewrite publication boundaries (op 7),
                                    # checked in test_rewrite_publication.
                                    rewrites.append((os.path.relpath(path, REPO),
                                                     function.name))
                                    continue
                                self.assertEqual(len(node.body), 1, ast.unparse(node))
                                leaf = node.body[0].value.func
                                found.append((os.path.relpath(path, REPO), function.name,
                                              ast.unparse(leaf), call.args[1].value))
                                self.assertEqual(ast.unparse(handler.type), "Exception")
                                # The built-in gc.disable() first: no Python frame,
                                # no allocation, so no collection before the latch.
                                self.assertEqual([ast.unparse(n) for n in handler.body],
                                                 ["_gc_disable()",
                                                  "fence_leaf(self, %d, error)" %
                                                  call.args[1].value, "raise"])
        self.assertEqual(sorted(found), sorted(expected))
        # No other call site of fence_leaf anywhere in the firmware.
        calls = 0
        for path in firmware_files():
            if True:
                if True:
                    with open(path) as source:
                        calls += sum(1 for node in ast.walk(ast.parse(source.read()))
                                     if isinstance(node, ast.Call) and
                                     ast.unparse(node.func) == "fence_leaf")
        self.assertEqual(calls, 7 + len(rewrites))
        self.assertEqual(sorted(set(rewrites)), [("pointstore.py", name)
                                                 for name in REWRITE_BOUNDARIES])
        # _gc_disable in both leaf modules is the built-in itself, not a wrapper.
        self.assertIs(pointstore._gc_disable, gc.disable)
        self.assertIs(tracking.journal._gc_disable, gc.disable)

    def test_latched_handle_is_never_written_flushed_closed_or_dropped(self):
        tracker = self.started()
        store = tracker.point_store
        real = store._writer
        self.addCleanup(setattr, store, "_writer", real)
        writer = store._writer = Recorder("write", OSError(28))
        with self.assertRaises(OSError):
            tracker.add_vertex(fix(5))
        self.assertEqual(writer.calls, ["write"])
        for action in (lambda: store.append(99, tracker.active_line_id, [1, 2, 3], {}),
                       lambda: store.remove_last(99, tracker.active_line_id),
                       lambda: tracker.add_vertex(fix(6)), tracker.undo_last):
            with self.assertRaises(OSError) as raised:
                action()
            self.assertEqual(str(raised.exception), FENCED)
        store._pending_writes = 1
        with self.assertRaises(OSError):
            store.sync()
        store.close(); store.__del__()
        self.assertEqual(writer.calls, ["write"])
        self.assertIs(store._writer, writer)
        # The journal writer of a second tracker: one failed flush, then nothing ever again.
        tracker = tracking.Tracker(os.path.join(self.tmp.name, "second"))
        tracker.create_project("Alpha")
        real_journal = tracker._journal_writer
        self.addCleanup(lambda: (setattr(tracker, "_latch", [0, 0]),
                                 setattr(tracker, "_journal_writer", real_journal),
                                 close(tracker)))
        journal = tracker._journal_writer = Recorder("flush", OSError(5))
        sequence = tracker._event_sequence
        with self.assertRaises(OSError):
            tracker._sync_journal(close=False)
        self.assertEqual(tracker._latch, [5, 5])
        for action in (lambda: tracker._write_journal_event({"event": "x"}),
                       lambda: tracker._sync_journal(close=False),
                       lambda: tracker._append({"event": "project_renamed"}),
                       lambda: tracker.create_project("Gamma")):
            with self.assertRaises(OSError) as raised:
                action()
            self.assertEqual(str(raised.exception), FENCED)
        self.assertEqual(tracker._event_sequence, sequence)
        tracker._sync_journal(close=True)
        tracker.close(); tracker.__del__()
        self.assertEqual(journal.calls, ["flush"])
        self.assertIs(tracker._journal_writer, journal)

    def test_firmware_refusals_do_not_latch(self):
        tracker = self.started()
        trips = []
        tracker.set_storage_trip(lambda op, errno: trips.append(op))
        store = tracker.point_store
        # The flash reserve refuses a point-segment rotation.
        with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 1), \
                mock.patch.object(tracking.Tracker, "_pointstore_rotation_allowed",
                                  return_value=False):
            store.reserve_check = tracker._pointstore_rotation_allowed
            with self.assertRaisesRegex(OSError, "flash reserve"):
                tracker.add_vertex(fix(7))
        store.reserve_check = tracker._pointstore_rotation_allowed
        # An unknown end of the writer segment refuses appends.
        store.end_unknown = True
        with self.assertRaisesRegex(OSError, "end unknown"):
            tracker.add_vertex(fix(8))
        # Unresolved durability refuses a compaction.
        with self.assertRaisesRegex(OSError, "durability unresolved"):
            tracker.compact()
        store.end_unknown = False
        self.assertEqual((store._latch, tracker._latch, trips), ([0, 0], [0, 0], []))

    def test_every_point_store_has_owner_and_trip_wiring(self):
        def trip(op, errno): pass
        tracker = tracking.Tracker(self.path)
        self.addCleanup(close, tracker)
        # 1. construction
        self.assertIs(tracker._owner, tracker)
        self.assertIs(tracker.point_store._owner, tracker)
        self.assertEqual((tracker._trip, tracker.point_store._trip), (None, None))
        self.assertEqual((tracker._latch, tracker.point_store._latch), ([0, 0], [0, 0]))
        # 2. set_storage_trip
        tracker.set_storage_trip(trip)
        self.assertEqual((tracker._trip, tracker.point_store._trip), (trip, trip))
        tracker.create_project("Alpha")
        tracker.start_line("Line A", .2)
        tracker.add_vertex(fix(1))
        backup = tracker.backup()
        # 3. _reopen_point_store_after a completed restore
        old = tracker.point_store
        tracker._point_store_loaded = True
        tracker._reopen_point_store_after("completed")
        self.assertIsNot(tracker.point_store, old)
        self.assertIs(tracker.point_store._owner, tracker)
        self.assertIs(tracker.point_store._trip, trip)
        tracker.point_store.load()
        # 4. and 5. _adopt_restored_state with a new store and with the verified one
        sites = []
        real = tracking.Tracker._adopt_restored_state

        def adopt(self, staging, record, verified_store):
            real(self, staging, record, verified_store)
            sites.append((verified_store is None, self.point_store._owner is self,
                          self.point_store._trip))
        with mock.patch.object(tracking.Tracker, "_adopt_restored_state", adopt):
            tracker.restore(backup)                 # adopts the verified staged store
            staging = tracking.Tracker(os.path.join(self.tmp.name, "staging"))
            self.addCleanup(close, staging)
            staging.create_project("Staged")
            tracker._adopt_restored_state(staging, {"point_generation": 0}, None)
        self.assertEqual(sites, [(False, True, trip), (True, True, trip)])
        source = inspect.getsource(tracking.restore.RestoreMixin._adopt_restored_state)
        self.assertEqual(source.count("self.point_store._owner, self.point_store._trip = "
                                      "self, self._trip"), 1)
        self.assertTrue(source.index("self.point_store._owner") >
                        source.index("self.point_store = verified_store"))


if __name__ == "__main__":
    unittest.main()
