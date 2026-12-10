# SPDX-License-Identifier: AGPL-3.0-only
"""rc21 Part R: a recovery write of the load that finds the flash full is named.

Five recovery writes run only while the survey loads (R1 the quarantine marker of
a fallback point-file list, R2 a replayed event's point-store write that is not a
leaf, R3 the journal-history fence of virgin storage, R4 the start's completion of
a published restore, R5 that of a committed reactivation). When one of them finds
no space (ENOSPC, errno 28) the start fails with the cause recovery_needs_space and
the message "Survey recovery needs free flash space. Free space, then restart.";
R4 keeps its code restore_install_failed and gains the cause and the message.
Every other errno keeps rc20's cause; a capture while the survey runs keeps its
OSError(28) and its 507. At R2 the point writer is flushed and closed before the
named error is built, so the raw download is offered.

The native tests run the real firmware under MicroPython 1.28 on a LittleFS RAM
volume (tests/native_store_driver.py, scenario fence_rns) with the production
trip wired; the fault is injected at the real call (the open, the rename) and
counted. Every site starts twice failed and twice after freeing. Names are
synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import ast
import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest
import warnings
from unittest import mock

import tracking
from maintenance_fixtures import native_store
from restore_power_cut_fixtures import close, fix
from source_checks import has_internal_sources

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC20 = "625c820"
CAUSE = "recovery_needs_space"
MESSAGE = "Survey recovery needs free flash space. Free space, then restart."
SITES = ("R1", "R2", "R3", "R4", "R5")
_NATIVE = {}


def native(arg, repo=None):
    key = (arg, repo)
    if key not in _NATIVE:
        _NATIVE[key] = native_store("fence_rns", arg, repo=repo)
    return _NATIVE[key]


_RC20_TREE = []


def rc20_tree():
    """rc20 (625c820) extracted from git once, for the errno comparison."""
    if not _RC20_TREE:
        folder = tempfile.mkdtemp(prefix="esp-rtk-rc20-tree-")
        archive = subprocess.run(["git", "-C", REPO, "archive", RC20], capture_output=True,
                                 check=True).stdout
        subprocess.run(["tar", "-x", "-C", folder], input=archive, check=True)
        _RC20_TREE.append(folder)
    return _RC20_TREE[0]


def tearDownModule():
    for folder in _RC20_TREE:
        shutil.rmtree(folder, True)


class RecoveryNeedsSpaceAssertions(unittest.TestCase):
    def assert_named(self, start, label, code="survey_recovery_failed",
                     kind="RecoveryNeedsSpace"):
        self.assertEqual((start["state"], start.get("code"), start.get("cause"),
                          start.get("message")), ("error", code, CAUSE, MESSAGE), label)
        self.assertEqual(start["type"], kind, label)
        self.assertEqual(start["resets"], 0, label)
        self.assertIsNone(start["raw_export"], label)
        self.assertFalse(start["writer_open"], label)

    def assert_site(self, case, label, lines, code="survey_recovery_failed",
                    kind="RecoveryNeedsSpace", injected=True):
        """Two failed starts with the fault, two ready starts after freeing."""
        failed, freed = case["failed"], case["freed"]
        self.assertEqual((len(failed), len(freed)), (2, 2))
        for index, start in enumerate(failed):
            where = "%s, failed start %d" % (label, index + 1)
            self.assert_named(start, where, code, kind)
            self.assertGreaterEqual(start["fault_hits"], 1, where)
            if injected:
                self.assertTrue(start["fault_raised"], where)
        # The two failed starts leave the same files, byte by byte.
        self.assertEqual(failed[0]["inventory"], failed[1]["inventory"], label)
        for index, start in enumerate(freed):
            where = "%s, start %d after freeing" % (label, index + 1)
            self.assertEqual((start["state"], start["lines"]), ("ready", lines), where)
            self.assertEqual(start["resets"], 0, where)


class SiteTests(RecoveryNeedsSpaceAssertions):
    def test_r1_a_fallback_list_whose_quarantine_marker_finds_no_space(self):
        self.assert_site(native("R1"), "R1", {"Line A": 3, "Line B": 3})

    def test_r1_on_a_really_full_volume(self):
        self.assert_site(native("R1_full"), "R1 full", {"Line A": 3, "Line B": 3},
                         injected=False)

    def test_r2_a_replayed_write_whose_new_segment_finds_no_space(self):
        self.assert_site(native("R2"), "R2", {"Line A": 2})

    def test_r3_virgin_storage_whose_journal_history_finds_no_space(self):
        self.assert_site(native("R3"), "R3", {})

    def test_restore_completion_keeps_its_code_and_gains_the_cause(self):
        """R4: the original OSError(28) is re-raised; tracking_startup carries the
        code restore_install_failed with the cause and the message."""
        self.assert_site(native("R4"), "R4", {"Line S": 4}, code="restore_install_failed",
                         kind="OSError")

    def test_reactivation_completion_is_named_recovery_needs_space(self):
        """R5, injected and on a really full volume."""
        self.assert_site(native("R5"), "R5", {"Line A": 3})
        self.assert_site(native("R5_full"), "R5 full", {"Line A": 3}, injected=False)

    def test_every_recovery_needs_space_state_offers_the_raw_download(self):
        """No writer is open in any failed start of R1 to R5; the download is offered."""
        for site in SITES:
            with self.subTest(site):
                for start in native(site)["failed"]:
                    self.assertIsNone(start["raw_export"])
                    self.assertFalse(start["writer_open"])


class ErrnoTests(unittest.TestCase):
    @unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
    def test_another_errno_at_each_of_the_five_sites_keeps_its_rc20_cause(self):
        """EIO (errno 5) at the same calls: code, cause, message and the starts after it
        equal rc20's (the same driver, run with the firmware of 625c820)."""
        now, rc20 = native("eio"), native("eio", rc20_tree())
        for site in SITES:
            with self.subTest(site):
                for index in range(2):
                    mine, theirs = now[site]["failed"][index], rc20[site]["failed"][index]
                    self.assertGreaterEqual(mine["fault_hits"], 1)
                    self.assertTrue(mine["fault_raised"])
                    for key in ("state", "code", "cause", "message", "type", "raw_export"):
                        self.assertEqual(mine.get(key), theirs.get(key), (site, index, key))
                    self.assertNotEqual(mine.get("cause"), CAUSE)
                for index in range(2):
                    self.assertEqual(now[site]["freed"][index]["state"], "ready")


class ReplayWriterTests(unittest.TestCase):
    """R2 with the point writer open: two journaled vertices with new texts are
    replayed, and the second one's point-file list publication finds no space."""

    def test_a_replay_that_needs_space_closes_its_point_writer_and_offers_the_raw_download(self):
        case = native("R2_writer")["unlocked"]
        first = case["starts"][0]
        self.assertEqual(first["hits"], 1)
        self.assertEqual(first["error_leaving_the_list_publication"], "OSError[28]")
        self.assertEqual((first["state"], first["cause"], first["message"]),
                         ("error", CAUSE, MESSAGE))
        self.assertFalse(first["point_writer_open"])
        self.assertIsNone(first["raw_export"])
        # The rows the replay had written are on flash and in the download.
        self.assertEqual(first["block_writes_after_the_fault"][0] > 0, True)
        self.assertGreater(first["raw_download_point_bytes"], 0)
        for later in case["later"]:
            self.assertEqual((later["state"], later["lines"]), ("ready", {"L": 2}))

    def test_when_that_flush_finds_no_space_the_leaf_restarts_and_safe_mode_offers_the_download(self):
        """Every flush of the point writer finds no space (the heap locks there): one
        reset per start through the point-flush leaf, six starts on one RTC."""
        case = native("R2_writer")["flush_full"]
        starts = case["starts"]
        self.assertEqual(len(starts), 6)
        for index, start in enumerate(starts):
            self.assertEqual(start["hits"], 1)
            self.assertEqual(start["state"], "reset")
            self.assertEqual(start["resets"], 1)
            self.assertEqual(start["slot"], [1, index + 1, 2, 28])
            self.assertEqual(start["heap_locked_at_reset"], 1)
            self.assertEqual(start["writes_fault_to_reset"], [0, 0])
            self.assertEqual(start["streak_at_start"], index)
            self.assertIsNone(start["raw_export_in_safe_mode"])
        for later in case["later"]:
            self.assertEqual((later["state"], later["lines"]), ("ready", {"L": 2}))

    def test_the_replay_closes_its_writer_with_the_heap_locked(self):
        """A block device that allocates nothing; the heap is locked when the OSError(28)
        leaves the list publication. The writer is flushed and closed with the heap still
        locked; the download is offered and holds the replayed row; only the name needs
        memory: that start reads journal_replay_failed (the MemoryError of building it),
        and the same image started with memory reads recovery_needs_space."""
        case = native("R2_writer")["handler"]
        for start in case["starts"][:1]:
            self.assertEqual(start["hits"], 1)
            self.assertEqual(start["error_leaving_the_list_publication"], "OSError[28]")
            self.assertEqual(start["heap_locked_when_the_load_ended"], 1)
            self.assertFalse(start["point_writer_open"])
            self.assertGreater(start["block_writes_after_the_fault"][0], 0)
            self.assertIsNone(start["raw_export"])
            # The download is complete and its point file holds the replayed row.
            self.assertIs(start["raw_download_complete"], True)
            self.assertIn([800000001, 5000000000, 123400], start["raw_download_vertices"])
            self.assertEqual((start["state"], start["cause"], start["exception"]),
                             ("error", "journal_replay_failed", "MemoryError"))
            self.assertEqual(start["resets"], 0)
        self.assertEqual(native("R2_writer")["unlocked"]["starts"][0]["cause"], CAUSE)
        for later in case["later"][-2:]:
            self.assertEqual((later["state"], later["lines"]), ("ready", {"L": 2}))

    def test_without_memory_at_the_failing_list_write_the_start_ends_as_rc20(self):
        """Stated limit (Q12): the heap locks inside the failing open; the cleanup of
        fsutil.replace_json replaces the errno by a MemoryError before R2 runs. That
        start ends as in rc20: journal_replay_failed, the writer open, the download
        refused, nothing written. A start with memory names the state and offers it."""
        case = native("R2_writer")["open"]
        for start in case["starts"]:
            self.assertEqual(start["error_leaving_the_list_publication"][:11], "MemoryError")
            self.assertEqual((start["state"], start["cause"]), ("error", "journal_replay_failed"))
            self.assertTrue(start["point_writer_open"])
            self.assertEqual(start["raw_export"], "survey_writer_open")
            self.assertEqual(start["block_writes_after_the_fault"], [0, 0])
        memory = case["later"][0]
        self.assertEqual((memory["state"], memory["cause"]), ("error", CAUSE))
        self.assertIsNone(memory["raw_export"])
        for later in case["later"][1:]:
            self.assertEqual((later["state"], later["lines"]), ("ready", {"L": 2}))


class NotThisStateTests(unittest.TestCase):
    def test_a_reserve_refusal_at_replay_keeps_journal_replay_failed(self):
        case = native("reserve")
        for start in case["failed"]:
            self.assertEqual((start["state"], start["code"], start["cause"]),
                             ("error", "survey_recovery_failed", "journal_replay_failed"))
            self.assertTrue(start["message"].endswith(
                "Point-store rotation would violate the flash reserve."))
        for start in case["freed"]:
            self.assertEqual(start["state"], "ready")

    def test_a_fenced_load_time_enospc_trips_instead(self):
        """A replayed tombstone whose write into the open writer segment finds no space
        restarts the device (2a), as in rc20."""
        load = native_store("fence_load")["load"]
        self.assertEqual(load["resets"], 1)
        self.assertEqual(load["slot"][2:], [1, 28])
        for boot in load["trip"]:
            self.assertEqual(boot["state"], "ready")

    def test_a_running_capture_that_finds_no_space_is_not_converted(self):
        result = native("running_capture")
        self.assertEqual(result["hits"], 1)
        self.assertEqual(result["error"], ["OSError", 28])
        self.assertFalse(result["named"])

    def test_a_full_volume_with_nothing_to_recover_loads(self):
        result = native("full_boot")
        self.assertGreater(result["filler_bytes"], 0)
        for start in result["starts"]:
            self.assertEqual((start["state"], start["lines"]),
                             ("ready", {"Line A": 3, "Line B": 3}))


# --- host (CPython) -------------------------------------------------------------------
def startup(path, *patches):
    """Run main.tracking_startup_task on a fresh tracker for path until its error
    status beats once; (tracking_startup, None, tracker)."""
    from support import main
    from state import app
    tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
    stop = asyncio.Event()

    def beat(name):
        if name == "tracking" and app.stats["tracking_startup"].get("state") == "error":
            stop.set()

    async def sleep(seconds):
        await asyncio.sleep(0)
    with mock.patch.object(main, "tracker", tracker), \
            mock.patch.object(main, "shutdown_event", stop), \
            mock.patch.object(main, "log"), \
            mock.patch.object(app, "beat", beat), \
            mock.patch.object(tracker, "run_worker", mock.AsyncMock()), \
            mock.patch("uasyncio.sleep", sleep):
        for patch in patches: patch.start()
        try: asyncio.run(main.tracking_startup_task())
        finally:
            for patch in reversed(patches): patch.stop()
    return dict(app.stats["tracking_startup"]), None, tracker


class HostFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-rc21-r-")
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

    @staticmethod
    def full_history(real_open):
        def failing(path, mode="r", *args, **kwargs):
            if "journal-history" in path and ("w" in mode or "a" in mode):
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *args, **kwargs)
        return failing


class HostTests(HostFixture):
    def test_the_exact_message_reaches_tracking_startup(self):
        """R3 through main.tracking_startup_task: tracking_startup carries the code, the
        cause and exactly the message."""
        failing = self.full_history(open)
        state, _beats, tracker = startup(self.path, support.patch_module_global(
            "tracking", "open", failing, create=True))
        self.addCleanup(close, tracker)
        self.assertEqual(state, {"state": "error", "code": "survey_recovery_failed",
                                 "cause": CAUSE, "message": MESSAGE})
        self.assertFalse(tracker.is_loaded())

    def test_benchmark_enospc_keeps_its_cause(self):
        """ENOSPC after initialize_async (the benchmark inventory) is not converted."""
        from support import main
        state, _beats, tracker = startup(self.path, mock.patch.object(
            main, "prepare_parallel_benchmark",
            mock.AsyncMock(side_effect=OSError(28, "No space left on device"))))
        self.addCleanup(close, tracker)
        self.assertEqual((state["state"], state["code"], state["cause"]),
                         ("error", "survey_recovery_failed", "unexpected"))
        self.assertIn("No space left on device", state["message"])

    def test_a_running_capture_that_finds_no_space_keeps_its_507(self):
        """On the host: the capture's OSError(28) keeps its class and errno, so the web
        layer answers 507 as in rc20."""
        import pointstore
        t = tracking.Tracker(self.path)
        self.addCleanup(close, t)
        t.create_project("Alpha"); t.start_line("Line A", .2); t.add_vertex(fix(0))
        real_open = open

        def failing(path, mode="r", *args, **kwargs):
            if path.endswith(".pjs") and "w" in mode:
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *args, **kwargs)
        with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 1), \
                mock.patch.object(pointstore, "open", failing, create=True):
            with self.assertRaises(OSError) as caught:
                t.add_vertex(fix(1))
        self.assertIs(type(caught.exception), OSError)
        self.assertEqual(caught.exception.args[0], 28)


class RouteTests(HostFixture):
    """The procedure of O10: Diagnostics, stop recording, delete recordings, restart.
    Both routes need only the admin gate, not a loaded survey. The full flash is
    modelled at the R3 write: the journal-history fence of a virgin store finds no
    space while a field-diagnostics recording occupies the flash."""

    def route(self, fail_stop):
        import json
        from field_diagnostics import FieldRecorder
        from http_fixtures import FakeWriter
        from support import web
        folder = self.tmp.name
        recorder = FieldRecorder(os.path.join(folder, "diagnostic"), segment_bytes=4096,
                                 max_segments=3)
        recorder.start()
        for _ in range(40):
            recorder.event("marker", {"label": "marker"})
        recorder.flush()

        def recordings():
            return [name for name in os.listdir(folder)
                    if name.startswith("diagnostic-") and name.endswith(".jsonl")]
        self.assertTrue(recordings())
        real_open = open

        def full(path, mode="r", *args, **kwargs):
            if ("journal-history" in path and ("w" in mode or "a" in mode) and
                    recordings()):
                raise OSError(28, "No space left on device")
            return real_open(path, mode, *args, **kwargs)

        def start():
            t = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
            with support.patch_module_global("tracking", "open", full, create=True):
                try:
                    asyncio.run(t.initialize_async())
                    state = {"state": "ready"}
                except Exception as error:
                    state = {"state": "error", "cause": t.load_cause(error)}
                    t.load_attempts = t.final_load_failure = 1
            state["raw_export"] = t.raw_export_refusal(False)
            close(t)
            return state, t

        def post(tracker, action):
            writer = FakeWriter()
            with mock.patch.object(web, "field_recorder", recorder), \
                    mock.patch.object(web, "_admin_allowed", return_value=True), \
                    mock.patch.object(web, "tracker", tracker), \
                    mock.patch.object(web, "DELETE_PAUSE_MS", 0):
                asyncio.run(web._handle_field_diagnostics(
                    writer, "/api/field-diagnostics", "POST",
                    json.dumps({"action": action}).encode(), False, {}))
            head, _sep, body = bytes(writer.buf).partition(b"\r\n\r\n")
            return int(head.split()[1]), json.loads(body or b"{}")
        failed, tracker = start()
        self.assertFalse(tracker.is_loaded())
        result = {"failed": failed}
        if fail_stop:
            recorder.deleting = True           # a deletion in progress refuses the stop
            try:
                result["stop"], body = post(tracker, "stop")
            finally:
                recorder.deleting = False
            result["stop_error"] = body.get("error")
            recorder.stop()
        else:
            result["stop"], _body = post(tracker, "stop")
            result["delete"], body = post(tracker, "delete")
            result["freed_bytes"] = body.get("freed_bytes")
            self.assertEqual(recordings(), [])
        result["after"] = [start()[0], start()[0]]
        return result

    def test_diagnostics_stop_and_delete_free_space_then_two_start_ups_are_ready(self):
        result = self.route(fail_stop=False)
        self.assertEqual(result["stop"], 200)
        self.assertEqual(result["delete"], 200)
        self.assertGreater(result["freed_bytes"], 0)
        self.assertEqual(result["failed"]["cause"], CAUSE)
        for start in result["after"]:
            self.assertEqual(start["state"], "ready")

    def test_a_failed_stop_leaves_the_usb_procedure(self):
        result = self.route(fail_stop=True)
        self.assertEqual(result["stop"], 409)
        self.assertEqual(result["stop_error"], "diagnostics_busy")
        self.assertEqual(result["failed"]["cause"], CAUSE)
        # Nothing was freed; the next start still names the state, and the raw
        # download (the USB procedure's backup) is offered.
        self.assertEqual(result["after"][0]["cause"], CAUSE)
        self.assertIsNone(result["after"][0]["raw_export"])


class SourceContractTests(unittest.TestCase):
    @staticmethod
    def function(path, name, cls=None):
        with open(os.path.join(REPO, path)) as source:
            tree = ast.parse(source.read())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
        raise AssertionError(name)

    def test_r2_tests_the_errno_closes_and_only_then_builds_the_error(self):
        apply = self.function("tracking/journal.py", "_apply_replayed")
        handlers = [node for node in ast.walk(apply) if isinstance(node, ast.ExceptHandler)
                    and ast.unparse(node.type) == "OSError"]
        self.assertEqual(len(handlers), 1)
        first = handlers[0].body[0]
        self.assertIsInstance(first, ast.If)
        self.assertEqual(ast.unparse(first.test), "error.args and error.args[0] == 28")
        self.assertEqual([ast.unparse(item) for item in first.body],
                         ["self.point_store.close()", "raise RecoveryNeedsSpace()"])
        for path, name in (("tracking/journal.py", "_apply_replayed"),
                           ("tracking/restore.py", "_recover_restore_steps")):
            self.assertNotIn("needs_space(", ast.unparse(self.function(path, name)))

    def test_needs_space_is_called_only_at_the_three_load_time_sites(self):
        calls = {}
        for path in ("pointstore.py", "tracking/journal.py", "tracking/restore.py",
                     "tracking/reactivation.py", "tracking/core.py", "web.py", "main.py"):
            with open(os.path.join(REPO, path)) as source:
                tree = ast.parse(source.read())
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    count = sum(1 for item in ast.walk(node) if isinstance(item, ast.Call) and
                                ast.unparse(item.func) == "needs_space")
                    if count:
                        calls[node.name] = calls.get(node.name, 0) + count
        self.assertEqual(calls, {"_load_manifest": 1, "_journal_fallback_allowed_steps": 1,
                                 "recover_steps": 1})

    def test_the_named_error_is_exactly_its_message_and_is_re_raised_before_os_errors(self):
        import pointstore
        error = pointstore.RecoveryNeedsSpace()
        self.assertEqual(str(error), MESSAGE)
        self.assertEqual((error.cause, error.message), (CAUSE, MESSAGE))
        self.assertIsInstance(error, OSError)
        self.assertIs(type(pointstore.needs_space(OSError(28))), pointstore.RecoveryNeedsSpace)
        other = OSError(5)
        self.assertIs(pointstore.needs_space(other), other)
        for name in ("_replay_segment_steps", "_load_checkpoint_steps"):
            handlers = [node for node in ast.walk(self.function("tracking/journal.py", name))
                        if isinstance(node, ast.Try)]
            ordered = [[ast.unparse(handler.type) if handler.type is not None else ""
                        for handler in node.handlers] for node in handlers]
            named = [types for types in ordered
                     if any("RecoveryNeedsSpace" in value for value in types)]
            self.assertEqual(len(named), 1, name)
            types = named[0]
            index = [i for i, value in enumerate(types) if "RecoveryNeedsSpace" in value][0]
            self.assertTrue(all(i > index for i, value in enumerate(types)
                                if value in ("OSError", "Exception", "")), (name, types))


if __name__ == "__main__":
    unittest.main()
