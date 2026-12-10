# SPDX-License-Identifier: AGPL-3.0-only
"""#138 B4 (D8, R-70): the raw survey store as a ustar download after a final failed load.

GET /api/tracking/raw[?archives=1] (admin session) answers only while
Tracker.raw_export_refusal() is None: the start-up task beats in its final
error (or safe mode), the tracker is not loaded, no restore is pending or
running, and no journal or point-store writer exists. The endpoint asks
before the listing and again before every chunk; a lost eligibility ends the
download at once (no further read, no END member). The archive holds
RAW-EXPORT.json (format version, notice, boot_id, start-up state, the one
listing, skipped names), the store's admitted `<base>.*` regular files at
their listed sizes, `<base>.archives/` only when asked, and RAW-EXPORT-END.json
(complete flag, short and unreadable names). One export at a time, each drain
bounded to 10 s, one reused 4-KiB buffer for every byte, no file-system
mutation and no persistent log line on any path, failures included.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import errno
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tracemalloc
import unittest
import warnings
from unittest import mock

import cfg_logging
import tracking
import tracking.exports
from fakes import FIX
from http_request_fixtures import FakeHttpWriter, FakeReader
from http_status_matrix_fixtures import HOST, ORIGIN, _DeviceCase, header_value, request
from journal_tail_fixtures import legacy_two_segments
from maintenance_fixtures import (MICROPYTHON, FaultyOs, compaction_survey, file_snapshot,
                                  incident_state, mutation_trace, survey_of)
from powercut import Injector
from restore_power_cut_fixtures import close, fix, survey
from support import cfg, state, web

RAW = "/api/tracking/raw"
FAILED = {"state": "error", "code": "survey_recovery_failed",
          "cause": "point_store_behind_checkpoint",
          "message": "No usable survey checkpoint (synthetic)."}
END = "RAW-EXPORT-END.json"
LEAD = "RAW-EXPORT.json"


def tail_segment(path):
    """The journal segment after the checkpoint of a compaction_survey store."""
    folder, base = os.path.dirname(path), os.path.basename(path)
    names = sorted(name for name in os.listdir(folder)
                   if name.startswith(base + ".segment-") and name.endswith(".jsonl"))
    assert len(names) == 1, names
    return os.path.join(folder, names[0])


def oversize_tail(t):
    """A compacted store whose journal tail is above 64 KiB (the Batch 6a oversize store)."""
    survey(t, "Oversize", (3,), 1, 0)
    t.create_project("Many assets")
    index = 0
    while os.path.getsize(t._segment_path()) <= 65536:
        t.add_asset("tree", "Asset %d" % index, "n" * 200, fix(index, 3),
                    link_to_active_line=False)
        index += 1


def members(body):
    """[(name, bytes)] of a ustar stream, checking every header block by hand."""
    result, offset = [], 0
    while True:
        block = body[offset:offset + 512]
        assert len(block) == 512, offset
        if block == bytes(512):
            assert body[offset + 512:] == bytes(512), "end of archive"
            return result
        assert block[257:265] == b"ustar\x0000", block[257:265]
        assert block[156:157] == b"0", block[156:157]
        stored = int(block[148:154], 8)
        assert stored == sum(block[:148]) + 8 * 32 + sum(block[156:]), "checksum"
        size = int(block[124:135], 8)
        name = block[:100].rstrip(b"\0").decode()
        prefix = block[345:500].rstrip(b"\0").decode()
        if prefix: name = prefix + "/" + name
        data = body[offset + 512:offset + 512 + size]
        result.append((name, data))
        offset += 512 + (size + 511) // 512 * 512


def boot_patches(tracker, stop):
    from support import main

    def beat(name):
        if name == "tracking" and state.app.stats["tracking_startup"].get("state") == "error":
            stop.set()
    return (mock.patch.object(main, "tracker", tracker),
            mock.patch.object(main, "shutdown_event", stop),
            mock.patch.object(main, "log"),
            mock.patch.object(state.app, "beat", beat),
            mock.patch.object(tracker, "run_worker", mock.AsyncMock()),
            mock.patch("uasyncio.sleep", lambda seconds: asyncio.sleep(0)))


def failed_startup(path, *patches, tracker=None):
    """main.tracking_startup_task on a tracker for path, ended after its first error beat.

    Returns (tracking_startup, tracker); the tracker stays as main.py keeps it,
    final: the shutdown event ends the beat loop only after one beat, so the
    tracker is returned while its attempt was final; the flag is put back."""
    from support import main
    tracker = tracker or tracking.Tracker(path, autoload=False, point_store_autoload=False)
    stop = asyncio.Event()
    with contextlib.ExitStack() as stack:
        for patch in boot_patches(tracker, stop) + patches:
            stack.enter_context(patch)
        seen = []
        real_beat = state.app.beat

        def beat(name):
            seen.append(tracker.final_load_failure)
            real_beat(name)
        stack.enter_context(mock.patch.object(state.app, "beat", beat))
        asyncio.run(main.tracking_startup_task())
    # The beat loop ran while the attempt was final; the test continues in that state.
    if seen and seen[-1]:
        tracker.final_load_failure = seen[-1]
    return dict(state.app.stats["tracking_startup"]), tracker


def from_export():
    """True while the raw export's generator is on the stack."""
    import sys
    frame = sys._getframe(2)
    while frame is not None:
        if frame.f_code.co_name in ("raw_tar_chunks", "raw_store_listing"):
            return True
        frame = frame.f_back
    return False


class Counting:
    """os calls, and the export's own opens and readinto calls, recorded in order (into log).

    Opens of anything else (a start-up retry) pass unwrapped and unrecorded."""

    def __init__(self, log=None):
        self.calls = [] if log is None else log
        self.handles = []

    def __enter__(self):
        real_os, real_open = tracking.exports.os, getattr(tracking.exports, "open", open)
        counter = self

        class Os:
            def __getattr__(self, name):
                counter.calls.append((name,))
                return getattr(real_os, name)

        class Handle:
            def __init__(self, handle, name):
                self._handle, self._name = handle, name

            def readinto(self, buffer):
                counter.calls.append(("readinto", self._name))
                return self._handle.readinto(buffer)

            def close(self): self._handle.close()

            @property
            def closed(self): return self._handle.closed

            def __getattr__(self, name): return getattr(self._handle, name)

        def counted_open(path, mode="r", *args, **kwargs):
            if not from_export():
                return real_open(path, mode, *args, **kwargs)
            counter.calls.append(("open", os.path.basename(path), mode))
            handle = Handle(real_open(path, mode, *args, **kwargs), os.path.basename(path))
            counter.handles.append(handle)
            return handle
        self._patches = [support.patch_module_global("tracking", "os", Os()),
                         support.patch_module_global("tracking", "open", counted_open,
                                                     create=True)]
        for patch in self._patches: patch.start()
        return self

    def reads(self):
        return [call for call in self.calls if call[0] in ("open", "readinto")]

    def __exit__(self, *args):
        for patch in reversed(self._patches): patch.stop()


class RawExportFixture(_DeviceCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-raw-export-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      mock.patch.dict(state.app.stats),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "survey")
        self.cookie = self.login()[0]

    def quiet(self):
        """web.log as a mock (tests that do not trace the real logger)."""
        patch = mock.patch.object(web, "log")
        patch.start(); self.addCleanup(patch.stop)

    def store(self, archive=False):
        """A small synthetic survey; with archive, one archived project."""
        tracker = tracking.Tracker(self.path)
        try:
            alpha = tracker.create_project("Alpha")["id"]
            tracker.start_line("Alpha line", .2, fix=FIX)
            for index in range(1, 6): tracker.add_vertex(fix(index))
            tracker.set_line_state("finish")
            tracker.add_asset("tree", "Alpha tree", "", fix(50, 9))
            if archive:
                beta = tracker.create_project("Beta")["id"]
                tracker.add_asset("tree", "Beta tree", "", fix(60, 9))
                tracker.select_project(alpha)
                tracker.archive_project(beta)
        finally: close(tracker)

    def unloaded(self, startup=FAILED, final=True):
        """A tracker that never loaded, in a final failed start-up unless final is False."""
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        tracker.final_load_failure = 1 if final else 0
        self.addCleanup(close, tracker)
        for patch in (mock.patch.object(web, "tracker", tracker),
                      mock.patch.dict(state.app.stats, {"tracking_startup": startup})):
            patch.start(); self.addCleanup(patch.stop)
        return tracker

    def export(self, query="", cookie=True):
        return request("GET", RAW + query, cookie=self.cookie if cookie else None)

    def store_files(self, archives=False, folder=None):
        """{member name: bytes} the export must carry, read from the folder."""
        files = file_snapshot(folder or self.tmp.name)
        return {name: data for name, data in files.items()
                if name.startswith("survey.") and "/" not in name or
                archives and name.startswith("survey.archives/") and name.count("/") == 1}

    def assert_error(self, reply, status, code):
        self.assertEqual(reply[0], status, reply[2][:300])
        self.assertEqual(json.loads(reply[2])["error"], code)

    def assert_round_trip(self, body, archives=False):
        found = dict(members(body))
        expected = self.store_files(archives)
        self.assertEqual(sorted(found), sorted(list(expected) + [LEAD, END]))
        for name, data in expected.items():
            self.assertEqual(found[name], data, name)
        self.assertEqual(json.loads(found[END]), {"complete": True, "short": [],
                                                  "unreadable": []})


class RawExportContentTests(RawExportFixture):
    def setUp(self):
        super().setUp()
        self.quiet()

    def test_raw_export_streams_the_survey_store_as_ustar_with_leading_and_trailing_members(self):
        tracker = tracking.Tracker(self.path)
        try: incident_state(tracker)
        finally: close(tracker)
        startup, failed = failed_startup(self.path)
        self.addCleanup(close, failed)
        self.assertEqual((startup["state"], startup["cause"]),
                         ("error", "point_store_behind_checkpoint"))
        expected = self.store_files()
        with mock.patch.object(web, "tracker", failed):
            status, head, body = self.export()
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(header_value(head, "Content-Type"), "application/x-tar")
        self.assertEqual(header_value(head, "Cache-Control"), "no-store")
        self.assertIsNone(header_value(head, "Content-Length"))
        self.assertEqual(len(body) % 512, 0)
        found = members(body)
        names = [name for name, _data in found]
        self.assertEqual(names[0], LEAD)
        self.assertEqual(names[-1], END)
        self.assertEqual(names[1:-1], sorted(expected))
        for name, data in found[1:-1]:
            self.assertEqual(data, expected[name], name)
        leading = json.loads(found[0][1])
        self.assertEqual(leading["format_version"], 1)
        self.assertEqual(leading["boot_id"], cfg.BOOT_ID)
        self.assertEqual(leading["tracking_startup"], startup)
        self.assertFalse(leading["archives"])
        self.assertEqual(leading["files"], [{"name": name, "size": len(expected[name])}
                                            for name in sorted(expected)])
        self.assertEqual((leading["skipped"], leading["skipped_more"]), ([], 0))
        self.assertEqual(json.loads(found[-1][1]),
                         {"complete": True, "short": [], "unreadable": []})
        # Python's tarfile reads the same members.
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:") as archive:
            self.assertEqual(archive.getnames(), names)
            for info in archive.getmembers():
                self.assertTrue(info.isreg(), info.name)
                self.assertEqual(archive.extractfile(info).read(), dict(found)[info.name])

    def test_get_only(self):
        self.store()
        self.unloaded()
        for method in ("HEAD", "POST", "PUT", "DELETE"):
            with self.subTest(method):
                status, _head, body = request(method, RAW, cookie=self.cookie)
                self.assertEqual(status, 405)
                self.assertEqual(body, b"" if method == "HEAD" else b"GET required")
        self.assertFalse(web._raw_export_active)

    def test_only_tracking_files_and_archives_only_when_asked(self):
        self.store(archive=True)
        self.unloaded()
        archived = sorted(name for name in self.store_files(archives=True)
                          if name.startswith("survey.archives/"))
        self.assertEqual(len(archived), 2, archived)          # index.json and one archive
        for query, with_archives in (("", False), ("?archives=0", False),
                                     ("?archives=1", True)):
            with self.subTest(query=query):
                status, _head, body = self.export(query)
                self.assertEqual(status, 200, body[:300])
                self.assert_round_trip(body, with_archives)
                found = dict(members(body))
                self.assertEqual(json.loads(found[LEAD])["archives"], with_archives)
                self.assertEqual(bool(set(archived) & set(found)), with_archives)

    def test_no_logs_or_other_files(self):
        self.store(archive=True)
        folder = self.tmp.name
        for name in ("errors.log", "errors.log.1", "field-diagnostics.state", "surveyX.json",
                     "other.survey.json", "SURVEY.index.json"):
            with open(os.path.join(folder, name), "w") as target: target.write("private")
        os.makedirs(os.path.join(folder, "survey"))                    # the package folder
        with open(os.path.join(folder, "survey", "__init__.py"), "w") as target:
            target.write("# code")
        os.makedirs(os.path.join(folder, "survey.restore.archives"))   # another folder
        with open(os.path.join(folder, "survey.restore.archives", "index.json"), "w") as target:
            target.write("{}")
        os.makedirs(os.path.join(folder, "survey.archives", "nested"))
        with open(os.path.join(folder, "survey.archives", "nested", "x.ndjson"), "w") as target:
            target.write("{}")
        self.unloaded()
        status, _head, body = self.export("?archives=1")
        self.assertEqual(status, 200, body[:300])
        found = members(body)
        names = [name for name, _data in found]
        expected = sorted(self.store_files(archives=True))
        self.assertEqual(names, [LEAD] + expected + [END])
        self.assertEqual(json.loads(found[0][1])["skipped"],
                         ["survey.archives/nested", "survey.restore.archives"])

    def test_only_printable_ascii_names_within_the_ustar_limit(self):
        self.store()
        folder = self.tmp.name
        admitted = ["survey." + "a" * 93, 'survey.quote"mark', "survey.space name"]
        refused = ["survey." + "b" * 94, "survey.new\nline", "survey.back\\slash",
                   "survey.café", "survey.tab\tname", "survey.bell\x07"]
        self.assertEqual([len(name.encode()) for name in admitted[:1] + refused[:1]],
                         [100, 101])
        for name in admitted + refused:
            with open(os.path.join(folder, name), "wb") as target: target.write(b"n")
        self.unloaded()
        status, _head, body = self.export()
        self.assertEqual(status, 200, body[:300])
        found = dict(members(body))
        for name in admitted:
            self.assertEqual(found.get(name), b"n", name)
        self.assertFalse(set(refused) & set(found))
        leading = json.loads(found[LEAD])
        self.assertEqual(sorted(leading["skipped"]), sorted(refused))
        # Escaped: the member data of the leading member is ASCII only.
        self.assertTrue(all(byte < 0x80 for byte in found[LEAD]))
        self.assertNotIn(b"\n", found[LEAD])

    def test_a_pathological_root_is_capped(self):
        tracker = self.unloaded()
        for index in range(340):
            with open("%s.segment-%06d.jsonl" % (self.path, index), "wb") as target:
                target.write(b"x")
        body = b"".join(bytes(chunk) for chunk in tracker.iter_raw_store_tar(False, {}))
        found = members(body)
        leading = json.loads(found[0][1])
        self.assertEqual(len(leading["files"]), 256)
        self.assertEqual(len(found), 256 + 2)
        self.assertEqual(len(leading["skipped"]), 64)
        self.assertEqual(leading["skipped_more"], 20)
        exported = {entry["name"] for entry in leading["files"]}
        self.assertFalse(exported & set(leading["skipped"]))
        self.assertEqual(json.loads(found[-1][1])["complete"], True)

    def test_labelled_private_survey_data(self):
        self.store()
        self.unloaded()
        status, head, body = self.export()
        self.assertEqual(status, 200)
        notice = "private survey data (coordinates and user text)"
        self.assertEqual(header_value(head, "X-Content-Notice"), notice)
        self.assertEqual(json.loads(dict(members(body))[LEAD])["content"], notice)
        disposition = header_value(head, "Content-Disposition")
        self.assertEqual(disposition, "attachment; filename=survey-raw-export.tar")
        identity = state.app.identity
        for value in (identity["device_id"], identity["hostname"], identity["display_name"],
                      identity["device_code"], cfg.BOOT_ID, HOST):
            self.assertNotIn(value.lower(), disposition.lower())


class RawExportStateTests(RawExportFixture):
    def setUp(self):
        super().setUp()
        self.quiet()

    def test_only_in_the_final_failed_load_state_and_safe_mode(self):
        self.store()
        cases = (("final failed load", FAILED, 1, False),
                 ("safe mode", {"state": "error"}, 0, True),
                 ("restore code", {"state": "error", "code": "restore_commit_unreadable",
                                   "message": "synthetic"}, 1, False))
        for label, startup, final, safe in cases:
            with self.subTest(label):
                tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
                tracker.final_load_failure = final
                with mock.patch.object(web, "tracker", tracker), \
                        mock.patch.dict(state.app.stats, {"tracking_startup": startup,
                                                          "safe_mode": safe}):
                    status, _head, body = self.export()
                close(tracker)
                self.assertEqual(status, 200, body[:300])
                leading = json.loads(dict(members(body))[LEAD])
                self.assertEqual(leading["tracking_startup"],
                                 {key: startup.get(key) for key in
                                  ("state", "code", "cause", "message")})

    def test_refused_while_loading_or_ready(self):
        self.store()
        loaded = tracking.Tracker(self.path)
        self.addCleanup(close, loaded)

        def unloaded(final=0, **attributes):
            tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
            self.addCleanup(close, tracker)
            tracker.final_load_failure = final
            for name, value in attributes.items():
                previous = getattr(tracker, name)
                setattr(tracker, name, value)
                self.addCleanup(setattr, tracker, name, previous)    # before close()
            return tracker
        writer = object()
        point_writer = unloaded(1)
        point_writer.point_store._writer = writer
        self.addCleanup(setattr, point_writer.point_store, "_writer", None)
        cases = (
            ("loading", unloaded(), {"state": "loading"}, 503, "survey_loading"),
            ("before start-up", unloaded(), None, 503, "survey_loading"),
            # The failure status is set, the attempt not final (main.py:286 before the beat
            # loop, or a supervisor restart): never eligible.
            ("error, not final", unloaded(), FAILED, 503, "survey_loading"),
            ("ready", loaded, {"state": "ready", "duration_ms": 1}, 409, "survey_ready"),
            ("loaded although final", loaded, FAILED, 409, "survey_ready"),
            ("install pending", unloaded(1, _install_pending=True),
             {"state": "error", "code": "restore_install_pending"}, 409,
             "restore_install_pending"),
            ("maintenance", unloaded(1, storage_busy=True), FAILED, 409, "storage_busy"),
            ("journal writer", unloaded(1, _journal_writer=writer), FAILED, 409,
             "survey_writer_open"),
            ("point-store writer", point_writer, FAILED, 409, "survey_writer_open"))
        loaded.final_load_failure = 1
        for label, tracker, startup, status, code in cases:
            with self.subTest(label):
                stats = {"tracking_startup": startup} if startup else {}
                with mock.patch.object(web, "tracker", tracker), \
                        mock.patch.dict(state.app.stats, stats), Counting() as calls:
                    if startup is None: state.app.stats.pop("tracking_startup", None)
                    self.assert_error(self.export(), status, code)
                self.assertEqual(calls.calls, [])
                self.assertFalse(web._raw_export_active)

    def test_requires_admin_access(self):
        self.store()
        self.unloaded()
        with Counting() as calls:
            for cookie in (None, "rtk_session=" + "0" * 32):
                with self.subTest(cookie=cookie):
                    reply = request("GET", RAW, cookie=cookie)
                    self.assert_error(reply, 401, "admin_session_required")
        self.assertEqual(calls.calls, [])
        status, _head, _body = self.export()
        self.assertEqual(status, 200)


class EligibilityByCauseTests(RawExportFixture):
    """Real failed boots: which load failures leave the store eligible (R-70)."""

    def setUp(self):
        super().setUp()
        self.quiet()

    def built(self, builder, name):
        folder = os.path.join(self.tmp.name, name)
        os.mkdir(folder)
        path = os.path.join(folder, "survey")
        tracker = tracking.Tracker(path)
        try: builder(tracker)
        finally: close(tracker)
        return path

    def export_after(self, path, *patches):
        startup, failed = failed_startup(path, *patches)
        self.addCleanup(close, failed)
        with mock.patch.object(web, "tracker", failed):
            return startup, failed, self.export()

    def test_the_incident_and_the_batch_6a_failures_stay_eligible(self):
        incident = self.built(incident_state, "incident")
        tail_store = self.built(compaction_survey, "tail")
        tail = os.path.basename(tail_segment(tail_store))
        oversize = self.built(oversize_tail, "oversize")
        marker = self.built(compaction_survey, "marker")
        with open(marker + ".journal-history.json", "w") as target: target.write("{")
        limit = mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES", 65536)
        cases = (("incident", incident, (), "point_store_behind_checkpoint"),
                 ("tail stat", tail_store, (FaultyOs(("stat", tail, None)),),
                  "journal_unreadable"),
                 ("tail open", tail_store, (FaultyOs(("open", tail, None)),),
                  "journal_unreadable"),
                 ("tail read", tail_store, (FaultyOs(("read", tail, None)),),
                  "journal_unreadable"),
                 ("oversize", oversize, (limit,), "journal_segment_oversize"),
                 ("history marker", marker, (), "history_marker_invalid"))
        for label, path, patches, cause in cases:
            with self.subTest(label):
                startup, failed, (status, _head, body) = self.export_after(path, *patches)
                self.assertEqual(startup["cause"], cause)
                self.assertIsNone(failed.point_store._writer)
                self.assertIsNone(failed._journal_writer)
                self.assertEqual(status, 200, body[:300])
                found = dict(members(body))
                self.assertEqual(json.loads(found[END])["complete"], True)
                for name, data in self.store_files(folder=os.path.dirname(path)).items():
                    self.assertEqual(found[name], data, name)

    def test_a_late_failure_after_a_schema4_replay_keeps_its_writer_and_is_refused(self):
        path = self.built(legacy_two_segments, "legacy")
        sizes = [os.path.getsize(path + ".segment-%06d.jsonl" % number) for number in (1, 2)]
        for label, patch, cause, pending in (
                ("read", FaultyOs(("read", "segment-000002.jsonl", None)),
                 "journal_unreadable", 5),
                ("oversize", mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES",
                                               sum(sizes) // 2),
                 "journal_segment_oversize", 0)):
            with self.subTest(label):
                copy = os.path.join(self.tmp.name, "legacy-" + label)
                shutil.copytree(os.path.dirname(path), copy)
                before = file_snapshot(copy)
                trace = mutation_trace(copy)
                with trace:
                    startup, failed = failed_startup(os.path.join(copy, "survey"), patch)
                    mark, at_failure = len(trace.log), file_snapshot(copy)
                    with mock.patch.object(web, "tracker", failed):
                        reply = self.export()
                    after = trace.log[mark:]
                self.assertEqual(startup["cause"], cause)
                self.assert_error(reply, 409, "survey_writer_open")
                # Refused without touching the writer: nothing flushed, synced or closed.
                self.assertEqual(after, [])
                self.assertIsNotNone(failed.point_store._writer)
                self.assertEqual(failed.point_store._pending_writes, pending)
                self.assertEqual(file_snapshot(copy), at_failure)
                self.assertEqual(sorted(set(before) - set(at_failure)), [])
                failed.point_store._writer.close(); failed.point_store._writer = None

    def test_a_crash_after_the_failure_status_is_not_final(self):
        tracker = tracking.Tracker(self.path)
        try: incident_state(tracker)
        finally: close(tracker)
        from support import main
        failing = mock.patch.object(main, "log", side_effect=OSError(errno.EIO, "log"))
        fresh = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, fresh)
        stop = asyncio.Event()
        with contextlib.ExitStack() as stack:
            for patch in boot_patches(fresh, stop)[:2] + boot_patches(fresh, stop)[3:]:
                stack.enter_context(patch)
            stack.enter_context(failing)
            with self.assertRaises(OSError):
                asyncio.run(main.tracking_startup_task())
        self.assertEqual(state.app.stats["tracking_startup"]["state"], "error")
        self.assertEqual(fresh.final_load_failure, 0)
        with mock.patch.object(web, "tracker", fresh):
            self.assert_error(self.export(), 503, "survey_loading")


class Draining:
    """An HTTP peer whose drains wait for release (or forever); records the writes."""

    def __init__(self):
        self.writer = FakeHttpWriter()
        self.released = asyncio.Event()
        self.drains = 0
        writer = self.writer
        original = writer.drain

        async def drain():
            self.drains += 1
            await self.released.wait()
            await original()
        writer.drain = drain


def raw_request(cookie, query=""):
    return ("GET %s%s HTTP/1.0\r\nHost: %s\r\nOrigin: %s\r\nCookie: %s\r\n\r\n"
            % (RAW, query, HOST, ORIGIN, cookie)).encode()


class RawExportConcurrencyTests(RawExportFixture):
    def setUp(self):
        super().setUp()
        self.quiet()

    def test_one_export_at_a_time(self):
        self.store()
        self.unloaded()

        async def scenario():
            first = Draining()
            task = asyncio.ensure_future(web.handle_http_client(
                FakeReader(raw_request(self.cookie)), first.writer))
            for _ in range(50):
                await asyncio.sleep(0)
                if first.drains: break
            self.assertEqual(first.drains, 1)
            second = FakeHttpWriter()
            await web.handle_http_client(FakeReader(raw_request(self.cookie)), second)
            first.released.set()
            await task
            third = FakeHttpWriter()
            await web.handle_http_client(FakeReader(raw_request(self.cookie)), third)
            return bytes(first.writer.data), bytes(second.data), bytes(third.data)
        first, second, third = asyncio.run(scenario())
        busy_head, _sep, busy_body = second.partition(b"\r\n\r\n")
        self.assertTrue(busy_head.startswith(b"HTTP/1.0 409 Conflict"), busy_head)
        self.assertEqual(json.loads(busy_body)["error"], "export_busy")
        for answer in (first, third):
            head, _sep, body = answer.partition(b"\r\n\r\n")
            self.assertTrue(head.startswith(b"HTTP/1.0 200 OK"), head[:80])
            self.assert_round_trip(body)

    def interrupted(self, interrupt):
        """An export interrupted by interrupt(writer, task) once a member file was read.

        Returns (written bytes, the Counting record, the drain bounds, the next export)."""
        self.store()
        # Several chunks in one member: the interruption lands inside a file.
        with open(self.path + ".points-v1.jsonl.big", "wb") as target:
            target.write(bytes(range(256)) * 64)
        self.unloaded()
        bounds, real_wait_for = [], asyncio.wait_for

        def wait_for(awaitable, timeout):
            # The answer's drains; a stalled one ends after 20 ms instead of 10 s.
            if "drain" in getattr(awaitable, "__qualname__", ""):
                bounds.append(timeout)
                timeout = 0.02
            return real_wait_for(awaitable, timeout)

        async def scenario(counting):
            writer = Draining()
            writer.released.set()
            task = asyncio.ensure_future(web.handle_http_client(
                FakeReader(raw_request(self.cookie)), writer.writer))
            for _ in range(500):
                await asyncio.sleep(0)
                if any(call[0] == "readinto" and call[1].endswith(".big")
                       for call in counting.calls):
                    break
            self.assertTrue(counting.handles)
            interrupt(writer, task)
            try: await real_wait_for(task, 5)
            except asyncio.CancelledError: pass
            return bytes(writer.writer.data)
        with Counting() as counting, mock.patch.object(web.asyncio, "wait_for", wait_for):
            written = asyncio.run(scenario(counting))
        later = self.export()
        return written, counting, bounds, later

    def assert_released(self, written, counting, later):
        self.assertTrue(written.startswith(b"HTTP/1.0 200 OK"), written[:80])
        self.assertNotIn(END.encode(), written)
        self.assertTrue(counting.handles)
        self.assertTrue(all(handle.closed for handle in counting.handles))
        self.assertFalse(web._raw_export_active)
        self.assertEqual(later[0], 200, later[2][:300])
        self.assert_round_trip(later[2])

    def test_drain_timeout_releases_the_export(self):
        def stall(writer, _task):
            writer.released.clear()
        written, counting, bounds, later = self.interrupted(stall)
        self.assert_released(written, counting, later)
        self.assertEqual(set(bounds), {10})

    def test_client_disconnect_releases_the_export(self):
        def disconnect(writer, _task):
            def gone(data): raise OSError(104, "Connection reset by peer")
            writer.writer.write = gone
        written, counting, _bounds, later = self.interrupted(disconnect)
        self.assert_released(written, counting, later)

    def test_cancellation_releases_the_export(self):
        def cancel(_writer, task):
            task.cancel()
        written, counting, _bounds, later = self.interrupted(cancel)
        self.assert_released(written, counting, later)

    def test_yields_after_every_chunk_while_a_slow_client_drains(self):
        self.store()
        with open(self.path + ".checkpoint.json", "ab") as target:
            target.write(b"\n" * 20000)
        self.unloaded()
        turns, writes = [0], []

        class Slow(FakeHttpWriter):
            def write(self, data):
                writes.append((len(data), turns[0]))
                super().write(data)

            async def drain(self):
                await asyncio.sleep(0.001)          # a slow client, far below the bound

        async def ticker(stop):
            while not stop.is_set():
                turns[0] += 1
                await asyncio.sleep(0)

        async def scenario():
            stop = asyncio.Event()
            beat = asyncio.ensure_future(ticker(stop))
            writer = Slow()
            await web.handle_http_client(FakeReader(raw_request(self.cookie)), writer)
            stop.set(); await beat
            return bytes(writer.data)
        body = asyncio.run(scenario()).partition(b"\r\n\r\n")[2]
        self.assert_round_trip(body)
        sizes = [size for size, _turn in writes[1:]]
        self.assertTrue(max(sizes) <= 4096, max(sizes))
        self.assertGreater(len(sizes), 10)
        # The loop turned between every two writes of the body.
        stamps = [turn for _size, turn in writes[1:]]
        self.assertEqual([b - a > 0 for a, b in zip(stamps, stamps[1:])],
                         [True] * (len(stamps) - 1))

    def test_a_start_up_retry_ends_the_download_before_its_first_write(self):
        tracker = tracking.Tracker(self.path)
        try: incident_state(tracker)
        finally: close(tracker)
        with open(self.path + ".points-v1.jsonl.big", "wb") as target:
            target.write(bytes(range(256)) * 64)
        from support import main
        events = []
        trace = Injector(self.tmp.name, log=events)
        with trace:
            _startup, failed = failed_startup(self.path)
            del events[:]
            self.addCleanup(close, failed)

            async def scenario(counting):
                writer = Draining()
                writer.released.set()
                export = asyncio.ensure_future(web.handle_http_client(
                    FakeReader(raw_request(self.cookie)), writer.writer))
                for _ in range(500):
                    await asyncio.sleep(0)
                    if any(call[0] == "readinto" for call in counting.calls): break
                events.append(("retry starts",))
                stop = asyncio.Event()
                with contextlib.ExitStack() as stack:
                    for patch in boot_patches(failed, stop): stack.enter_context(patch)
                    await main.tracking_startup_task()      # fails again, beats, ends
                await asyncio.wait_for(export, 5)
                return bytes(writer.writer.data)
            with mock.patch.object(web, "tracker", failed), Counting(events) as counting:
                written = asyncio.run(scenario(counting))
        start = events.index(("retry starts",))
        mutations = [index for index, event in enumerate(events)
                     if event[0] not in ("open", "readinto", "listdir", "stat", "retry starts")
                     and len(event) > 1]
        self.assertTrue(mutations)                     # the retry wrote (its recovery prefix)
        reads_after = [event for event in events[start:] if event[0] in ("open", "readinto")]
        self.assertEqual(reads_after, [])
        self.assertNotIn(END.encode(), written)
        self.assertFalse(web._raw_export_active)
        # Final again after the retry: a new export completes.
        failed.final_load_failure = failed.load_attempts
        with mock.patch.object(web, "tracker", failed):
            status, _head, body = self.export()
        self.assertEqual(status, 200, body[:300])
        self.assert_round_trip(body)

    def test_a_retry_that_fails_again_still_ends_the_download(self):
        # The retry reaches its final error again before the export resumes: a new
        # attempt, so the export that began in the old one stops (no END member).
        tracker = tracking.Tracker(self.path)
        try: incident_state(tracker)
        finally: close(tracker)
        with open(self.path + ".points-v1.jsonl.big", "wb") as target:
            target.write(bytes(range(256)) * 64)
        from support import main
        _startup, failed = failed_startup(self.path)
        self.addCleanup(close, failed)
        first_attempt = failed.final_load_failure

        async def scenario(counting):
            writer = Draining()
            writer.released.set()
            export = asyncio.ensure_future(web.handle_http_client(
                FakeReader(raw_request(self.cookie)), writer.writer))
            for _ in range(500):
                await asyncio.sleep(0)
                if any(call[0] == "readinto" for call in counting.calls): break
            writer.released.clear()                    # the export waits in its drain
            stop = asyncio.Event()
            patches = list(boot_patches(failed, stop))
            patches[3] = mock.patch.object(state.app, "beat", lambda name: None)
            with contextlib.ExitStack() as stack:
                for patch in patches: stack.enter_context(patch)
                retry = asyncio.ensure_future(main.tracking_startup_task())
                for _ in range(5000):
                    await asyncio.sleep(0)
                    if failed.final_load_failure: break
                self.assertEqual(failed.final_load_failure, first_attempt + 1)
                reads = len(counting.reads())
                writer.released.set()
                await asyncio.wait_for(export, 5)
                after = counting.reads()[reads:]
                stop.set()
                await asyncio.wait_for(retry, 5)
            return bytes(writer.writer.data), after
        with mock.patch.object(web, "tracker", failed), Counting() as counting:
            written, after = asyncio.run(scenario(counting))
        self.assertEqual(after, [])
        self.assertNotIn(END.encode(), written)
        self.assertFalse(web._raw_export_active)


def readinto_fails(after):
    """An open for the tracking package whose readinto raises EIO after `after` calls."""
    real_open = getattr(tracking.exports, "open", open)
    calls = [0]

    class Failing:
        def __init__(self, handle): self._handle = handle

        def readinto(self, buffer):
            calls[0] += 1
            if calls[0] > after: raise OSError(errno.EIO, "injected read error")
            return self._handle.readinto(buffer)

        def close(self): self._handle.close()

    def failing_open(path, mode="r", *args, **kwargs):
        return Failing(real_open(path, mode, *args, **kwargs))
    return support.patch_module_global("tracking", "open", failing_open, create=True)


class NoFlashWriteTests(RawExportFixture):
    """R-70 (2): no path of the endpoint writes to flash, the real error logger included."""

    def traced(self, scenario):
        """Run scenario() under a mutation trace that covers the logger; returns the trace."""
        cfg.errorlog_reset_state()
        trace = Injector(self.tmp.name, log=[], extra_modules=(cfg_logging,))
        with trace:
            # The trace sees the logger: an ERROR line is a traced append.
            cfg.log("ERROR", "TEST", "probe")
            probe = list(trace.log)
            del trace.log[:]
            scenario()
        self.assertTrue([entry for entry in probe if entry[0] == "open_a"], probe)
        return trace.log

    def test_no_failure_path_writes_to_flash(self):
        self.store()
        tracker = self.unloaded()
        folder = self.tmp.name

        def listing_eio():
            with FaultyOs(("listdir", lambda path: path == folder, None)):
                reply = self.export()
            self.assert_error(reply, 500, "raw_export_failed")

        def open_eio():
            name = sorted(self.store_files())[0]
            with FaultyOs(("open", name, None)):
                status, _head, body = self.export()
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(dict(members(body))[END])["unreadable"], [name])

        def read_eio():
            with readinto_fails(1):
                status, _head, body = self.export()
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(dict(members(body))[END])["complete"])

        def client_gone():
            async def run():
                writer = FakeHttpWriter()
                writes = [0]
                original = writer.write

                def write(data):
                    writes[0] += 1
                    if writes[0] > 3: raise OSError(104, "Connection reset by peer")
                    original(data)
                writer.write = write
                await web.handle_http_client(FakeReader(raw_request(self.cookie)), writer)
            asyncio.run(run())

        def drain_timeout():
            async def run():
                stalled = Draining()
                with mock.patch.object(web, "RAW_EXPORT_DRAIN_SEC", 0.02):
                    await web.handle_http_client(FakeReader(raw_request(self.cookie)),
                                                 stalled.writer)
                self.assertEqual(stalled.drains, 1)
            asyncio.run(run())

        def eligibility_lost():
            async def run():
                writer = FakeHttpWriter()
                original = writer.write
                count = [0]

                def write(data):
                    count[0] += 1
                    if count[0] == 4: tracker.final_load_failure = 0   # a retry begins
                    original(data)
                writer.write = write
                await web.handle_http_client(FakeReader(raw_request(self.cookie)), writer)
                self.assertNotIn(END.encode(), bytes(writer.data))
            asyncio.run(run())
            tracker.final_load_failure = 1

        def handler_raises():
            # Any other exception inside the export, after the header.
            with mock.patch.object(tracking.exports, "_tar_header",
                                   side_effect=[None, ValueError("boom")]):
                async def run():
                    await web.handle_http_client(FakeReader(raw_request(self.cookie)),
                                                 FakeHttpWriter())
                asyncio.run(run())
        def listing_eio_then_drain_eio():
            # The 500 answer's own drain fails: still nothing reaches the logger's file.
            async def run():
                writer = FakeHttpWriter()

                async def drain(): raise OSError(errno.EIO, "drain")
                writer.drain = drain
                with FaultyOs(("listdir", lambda path: path == folder, None)):
                    await asyncio.wait_for(web.handle_http_client(
                        FakeReader(raw_request(self.cookie)), writer), 5)
                self.assertIn(b"raw_export_failed", bytes(writer.data))
            asyncio.run(run())

        def stalled_error_drains():
            # Error answers whose drain never completes end within the route's bound.
            async def run(raw, reason):
                stalled = Draining()
                with mock.patch.object(web, "RAW_EXPORT_DRAIN_SEC", 0.02):
                    await asyncio.wait_for(web.handle_http_client(FakeReader(raw),
                                                                  stalled.writer), 5)
                self.assertEqual(stalled.drains, 1, reason)
                self.assertIn(reason.encode(), bytes(stalled.writer.data))
            with FaultyOs(("listdir", lambda path: path == folder, None)):
                asyncio.run(run(raw_request(self.cookie), "raw_export_failed"))
            tracker.final_load_failure = 0
            asyncio.run(run(raw_request(self.cookie), "survey_loading"))
            tracker.final_load_failure = 1
            asyncio.run(run(raw_request("rtk_session=" + "0" * 32), "admin_session_required"))
            web._raw_export_active = True
            try: asyncio.run(run(raw_request(self.cookie), "export_busy"))
            finally: web._raw_export_active = False

        def read_eio_inside_one_member():
            big = self.path + ".points-v1.jsonl.big"
            with open(big, "wb") as target: target.write(bytes(range(256)) * 64)
            seen = []
            real_open = getattr(tracking.exports, "open", open)

            class Failing:
                def __init__(self, handle): self._handle, self._reads = handle, 0

                def readinto(self, buffer):
                    self._reads += 1
                    if self._reads == 2:
                        seen.append(self._handle.closed)          # open at the interruption
                        raise OSError(errno.EIO, "injected read error")
                    return self._handle.readinto(buffer)

                def close(self): self._handle.close()

                @property
                def closed(self): return self._handle.closed

            handles = []

            def failing_open(path, mode="r", *args, **kwargs):
                handle = real_open(path, mode, *args, **kwargs)
                if path == big:
                    handle = Failing(handle)
                    handles.append(handle)
                return handle
            try:
                with support.patch_module_global("tracking", "open", failing_open, create=True):
                    status, _head, body = self.export()
            finally: os.remove(big)
            self.assertEqual(status, 200)
            self.assertEqual(seen, [False])
            self.assertTrue(handles[0].closed)
            found = dict(members(body))
            name = os.path.basename(big)
            self.assertEqual(found[name], bytes(range(256)) * 16 + bytes(4096 * 3))
            self.assertEqual(json.loads(found[END]),
                             {"complete": False, "short": [name], "unreadable": [name]})

        def cancelled():
            big = self.path + ".points-v1.jsonl.big"
            with open(big, "wb") as target: target.write(bytes(range(256)) * 64)

            async def run(counting):
                writer = Draining()
                writer.released.set()
                task = asyncio.ensure_future(web.handle_http_client(
                    FakeReader(raw_request(self.cookie)), writer.writer))
                for _ in range(500):
                    await asyncio.sleep(0)
                    if any(call[0] == "readinto" and call[1].endswith(".big")
                           for call in counting.calls):
                        break
                self.assertFalse(counting.handles[-1].closed)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError): await task
            try:
                with Counting() as counting:
                    asyncio.run(run(counting))
            finally: os.remove(big)
            self.assertTrue(all(handle.closed for handle in counting.handles))
        before = file_snapshot(folder)
        for label, scenario in (("listing EIO", listing_eio), ("open EIO", open_eio),
                                ("read EIO mid-file", read_eio), ("client gone", client_gone),
                                ("drain timeout", drain_timeout),
                                ("eligibility lost", eligibility_lost),
                                ("exception after the header", handler_raises),
                                ("listing EIO, then drain EIO", listing_eio_then_drain_eio),
                                ("stalled drains of error answers", stalled_error_drains),
                                ("read EIO inside one member", read_eio_inside_one_member),
                                ("cancellation", cancelled)):
            with self.subTest(label):
                self.assertEqual(self.traced(scenario), [])
                self.assertFalse(web._raw_export_active)
        self.assertEqual(file_snapshot(folder), before)


class EncodingRejectionTests(RawExportFixture):
    """#143 (R-77, R-82): a query that is not UTF-8 is answered 400 like every encoding
    rejection, with the real logger: never 500 raw_export_failed, nothing on flash.
    It is parsed where rc16 parsed it, inside the listing's handler after the export
    was marked active; the handler's finally clears the flag again."""

    traced = NoFlashWriteTests.traced

    def test_a_query_that_is_not_utf8_is_a_bad_request_without_a_flash_write(self):
        self.store()
        self.unloaded()
        folder = self.tmp.name
        before = file_snapshot(folder)
        rejected = state.app.stats.get("http_rejected_requests", 0)
        queries = ("?return=%FF", "?archives=1%FF", "?ar%C3chives=1", "?archives=1&x=%E2%82")
        for query in queries:
            with self.subTest(query):
                web._REQUEST_REJECT_LOG.reset()
                replies = []
                with mock.patch.object(web, "log", wraps=web.log) as log:
                    trace = self.traced(lambda: replies.append(self.export(query)))
                status, _head, body = replies[0]
                self.assertEqual((status, body), (400, b"Invalid HTTP request."))
                self.assertEqual(trace, [])
                self.assertFalse(web._raw_export_active)
                self.assertIn(mock.call("INFO", "HTTP",
                                        "Request rejected: parameter_encoding_invalid."),
                              log.call_args_list)
                self.assertFalse([call for call in log.call_args_list
                                  if call.args[0] in ("WARN", "ERROR")], log.call_args_list)
        self.assertEqual(state.app.stats["http_rejected_requests"] - rejected, len(queries))
        self.assertEqual(file_snapshot(folder), before)
        # The flag was set and cleared: the next export is admitted.
        self.assertEqual(self.export("?archives=1")[0], 200)
        self.assertFalse(web._raw_export_active)

    def test_a_memory_error_while_parsing_a_valid_query_is_rc16s_500(self):
        from rc16_decode_reference import rc16_http
        self.store()
        self.unloaded()
        replies, traces = [], []
        for reference in (False, True):
            with contextlib.ExitStack() as stack:
                if reference: stack.enter_context(rc16_http())
                stack.enter_context(mock.patch.object(web, "parse_query",
                                                      side_effect=MemoryError))
                log = stack.enter_context(mock.patch.object(web, "log", wraps=web.log))
                traces.append(self.traced(lambda: replies.append(self.export("?archives=1"))))
            self.assertFalse(web._raw_export_active)
            self.assertFalse([call for call in log.call_args_list
                              if call.args[0] in ("WARN", "ERROR")], log.call_args_list)
        self.assert_error(replies[0], 500, "raw_export_failed")
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(traces, [[], []])
        self.assertEqual(self.export("?archives=1")[0], 200)

    def test_a_failing_diagnosis_still_drains_the_400(self):
        self.store()
        self.unloaded()
        writer = FakeHttpWriter()
        drains = []
        original = writer.drain

        async def drain():
            drains.append(bytes(writer.data))
            await original()
        writer.drain = drain

        def scenario():
            with mock.patch.object(web, "_diagnose_failure", side_effect=RuntimeError("boom")):
                asyncio.run(web.handle_http_client(
                    FakeReader(raw_request(self.cookie, "?archives=%FF")), writer))
        before = file_snapshot(self.tmp.name)
        self.assertEqual(self.traced(scenario), [])
        self.assertTrue(bytes(writer.data).startswith(b"HTTP/1.0 400 Bad Request"))
        self.assertTrue(bytes(writer.data).endswith(b"Invalid HTTP request."))
        self.assertEqual(len(drains), 1)
        self.assertTrue(drains[0].endswith(b"Invalid HTTP request."))
        self.assertFalse(web._raw_export_active)
        self.assertEqual(file_snapshot(self.tmp.name), before)

    def test_valid_queries_answer_as_rc16(self):
        from rc16_decode_reference import rc16_http
        self.store(archive=True)
        tracker = self.unloaded()
        for final in (1, 0):
            tracker.final_load_failure = final
            for query in ("", "?archives=1", "?archives=0", "?archives=1&note=caf%C3%A9",
                          "?archives=%31", "?return=%2Fsetup&archives=1", "?archives=2",
                          "?x&archives=1&archives=0"):
                with self.subTest(final=final, query=query):
                    now = self.export(query)
                    with rc16_http():
                        then = self.export(query)
                    self.assertEqual(now, then)
                    self.assertFalse(web._raw_export_active)
            self.assertEqual(self.export("?archives=1")[0], 200 if final else 503)

    def test_the_refusals_before_the_query_keep_their_order(self):
        self.store()
        tracker = self.unloaded()
        query = "?archives=%FF"
        self.assert_error(self.export(query, cookie=False), 401, "admin_session_required")
        tracker.final_load_failure = 0
        self.assert_error(self.export(query), 503, "survey_loading")
        tracker.final_load_failure = 1
        web._raw_export_active = True
        try: self.assert_error(self.export(query), 409, "export_busy")
        finally: web._raw_export_active = False
        self.assertEqual(self.export(query)[0], 400)
        self.assertEqual(self.export("?archives=1")[0], 200)


class RawExportStreamTests(RawExportFixture):
    """The generator behind the endpoint: limits, padding, buffer, memory, mutations."""

    def setUp(self):
        super().setUp()
        self.quiet()

    def test_per_file_limits_from_one_listing_and_short_files_padded_and_listed(self):
        self.store()
        tracker = self.unloaded()
        listed = self.store_files()
        segment = sorted(name for name in listed if ".segment-" in name)[-1]
        shrinking = sorted(name for name in listed if ".points-v1.jsonl" in name and
                           len(listed[name]) > 10)[0]
        changed = []
        real_open = getattr(tracking.exports, "open", open)

        def changing_open(path, mode="r", *args, **kwargs):
            if not changed:
                # After the listing, before the first read: one file shrinks, one grows.
                changed.append(True)
                with open(os.path.join(self.tmp.name, shrinking), "r+b") as target:
                    target.truncate(10)
                with open(os.path.join(self.tmp.name, segment), "ab") as target:
                    target.write(b"x" * 5000)
            return real_open(path, mode, *args, **kwargs)
        with support.patch_module_global("tracking", "open", changing_open, create=True), \
                Counting() as calls:
            chunks = tracker.iter_raw_store_tar(False, {"boot_id": "b"})
            body = b"".join(bytes(chunk) for chunk in chunks)
        found = dict(members(body))
        self.assertEqual(found[shrinking], listed[shrinking][:10] +
                         bytes(len(listed[shrinking]) - 10))
        self.assertEqual(found[segment], listed[segment])            # cut at its listed size
        self.assertEqual(json.loads(found[END]),
                         {"complete": False, "short": [shrinking], "unreadable": []})
        self.assertEqual([entry["size"] for entry in json.loads(found[LEAD])["files"]],
                         [len(listed[name]) for name in sorted(listed)])
        # One listing: one listdir of the folder, one stat per entry, no later stat.
        names = [call[0] for call in calls.calls]
        self.assertEqual(names.count("ilistdir"), 1)
        self.assertEqual(names.count("listdir"), 0)
        first_open = names.index("open")
        self.assertNotIn("stat", names[first_open:])
        self.assertNotIn("ilistdir", names[first_open:])

    def test_unreadable_file_is_padded_and_named(self):
        self.store()
        tracker = self.unloaded()
        listed = self.store_files()
        victim = sorted(name for name in listed if ".segment-" in name)[0]
        with FaultyOs(("open", victim, None)):
            body = b"".join(bytes(chunk) for chunk in tracker.iter_raw_store_tar(False, {}))
        found = dict(members(body))
        self.assertEqual(found[victim], bytes(len(listed[victim])))
        self.assertEqual(json.loads(found[END]),
                         {"complete": False, "short": [victim], "unreadable": [victim]})
        for name in listed:
            if name != victim: self.assertEqual(found[name], listed[name], name)

    def test_zero_mutating_calls_and_no_sync(self):
        tracker = tracking.Tracker(self.path)
        try: incident_state(tracker)
        finally: close(tracker)
        before = file_snapshot(self.tmp.name)
        trace = mutation_trace(self.tmp.name)
        with trace:
            # The failed tracker is made inside the trace: a sync, flush or close of
            # any handle it opened is a traced call.
            startup, failed = failed_startup(self.path)
            self.assertEqual(startup["state"], "error")
            mark = len(trace.log)
            store = failed.point_store
            guards = [mock.patch.object(failed, name, wraps=getattr(failed, name))
                      for name in ("_sync_journal", "close")] + [
                      mock.patch.object(store, name, wraps=getattr(store, name))
                      for name in ("sync", "close", "flush") if hasattr(store, name)]
            mocks = [guard.start() for guard in guards]
            sync = mock.patch.object(os, "sync", create=True)
            os_sync = sync.start()
            try:
                with mock.patch.object(web, "tracker", failed):
                    for query in ("", "?archives=1"):
                        status, _head, body = self.export(query)
                        self.assertEqual(status, 200, body[:300])
            finally:
                sync.stop()
                for guard in reversed(guards): guard.stop()
            self.assertEqual(trace.log[mark:], [])
        for called in mocks + [os_sync]:
            called.assert_not_called()
        self.assertEqual(file_snapshot(self.tmp.name), before)
        close(failed)

    def test_one_reused_buffer(self):
        self.store(archive=True)
        tracker = self.unloaded()
        made = []
        real = bytearray

        def counted(*args):
            value = real(*args)
            made.append(value)
            return value
        with mock.patch.object(tracking.exports, "bytearray", counted, create=True):
            owners = []
            for chunk in tracker.iter_raw_store_tar(True, {"boot_id": "b" * 3000}):
                self.assertIsInstance(chunk, memoryview)
                self.assertLessEqual(len(chunk), 4096)
                owners.append(chunk.obj)
        self.assertEqual([len(value) for value in made], [4096])
        self.assertEqual({id(owner) for owner in owners} -
                         {id(made[0]), id(tracking.exports._ZERO)}, set())

    def test_memory_is_bounded_from_before_the_listing(self):
        tracker = self.unloaded()

        def measure(count):
            for name in os.listdir(self.tmp.name):
                os.remove(os.path.join(self.tmp.name, name))
            for index in range(count):
                with open("%s.segment-%06d.jsonl" % (self.path, index), "wb") as target:
                    target.write(bytes(range(256)) * 9 + b"tail")     # 2308 bytes
            sizes = []
            tracemalloc.start()
            try:
                for chunk in tracker.iter_raw_store_tar(False, {"boot_id": "b"}):
                    sizes.append(len(chunk))
                return tracemalloc.get_traced_memory()[1], sizes
            finally: tracemalloc.stop()
        small, small_sizes = measure(30)
        large, large_sizes = measure(200)
        self.assertLessEqual(max(small_sizes + large_sizes), 4096)
        self.assertGreater(sum(large_sizes), 6 * sum(small_sizes))
        # The listing (name, size) per file and a file object at a time; nothing else
        # grows with the file count.
        self.assertLess((large - small) / 170, 400, (small, large))
        self.assertLess(large, 100 * 1024, large)


class RawExportRecoveryTests(RawExportFixture):
    def setUp(self):
        super().setUp()
        self.quiet()

    def test_extracted_export_of_a_repaired_store_reloads_to_the_expected_survey(self):
        tracker = tracking.Tracker(self.path)
        try:
            before = incident_state(tracker)
            expected = survey_of(tracker)
        finally: close(tracker)
        startup, failed = failed_startup(self.path)
        self.addCleanup(close, failed)
        self.assertEqual(startup["cause"], "point_store_behind_checkpoint")
        on_device = file_snapshot(self.tmp.name)
        with mock.patch.object(web, "tracker", failed):
            status, _head, body = self.export("?archives=1")
        self.assertEqual(status, 200, body[:300])
        target = tempfile.mkdtemp(prefix="esp-rtk-raw-extract-")
        self.addCleanup(shutil.rmtree, target, True)
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:") as archive:
            archive.extractall(target, filter="data")
        extracted = file_snapshot(target)
        for name in (LEAD, END):
            extracted.pop(name)
        self.assertEqual(extracted, on_device)
        # Still unloadable as exported; the repair of the incident makes it load.
        fresh = tracking.Tracker(os.path.join(target, "survey"), autoload=False,
                                 point_store_autoload=False)
        with self.assertRaisesRegex(ValueError, "No usable survey checkpoint"):
            fresh.initialize()
        close(fresh)
        manifest = "survey.points-v1.jsonl.segments.json"
        for name, data in before.items():
            if name not in extracted or name == manifest:
                with open(os.path.join(target, name), "wb") as out: out.write(data)
        repaired = tracking.Tracker(os.path.join(target, "survey"))
        try: self.assertEqual(survey_of(repaired), expected)
        finally: close(repaired)
        self.assertEqual([project["name"] for project in expected["projects"]], ["Keep"])


NATIVE_TAR = r"""
import gc, os, sys


class _Cfg:
    CONFIG = {}; CONFIG_WARNINGS = {}; DEFAULT_CONFIG = {}

    @staticmethod
    def log(*args, **kwargs): pass


class _App:
    stats = {}


class _State:
    app = _App


sys.modules["cfg"], sys.modules["state"] = _Cfg, _State
sys.path.insert(0, sys.argv[2])
from tracking.exports import raw_store_listing, raw_tar_chunks
os.chdir(sys.argv[1])
gc.collect()
start = gc.mem_alloc()
listing = raw_store_listing("tracking", sys.argv[4] == "1")
gc.collect()
retained = gc.mem_alloc() - start
# Live memory at every chunk (collected first; no growing record of it).
largest, live = 0, 0
with open(sys.argv[3], "wb") as out:
    for chunk in raw_tar_chunks(listing, {"boot_id": "native"}):
        out.write(chunk)
        if len(chunk) > largest: largest = len(chunk)
        gc.collect()
        if gc.mem_alloc() - start > live: live = gc.mem_alloc() - start
print("retained=%d live=%d largest=%d" % (retained, live, largest))
"""


class NativeMicroPythonTests(RawExportFixture):
    """The tar stream under the MicroPython 1.28 unix port equals the host's.

    Skipped only when the unix-port binary is absent."""

    def native(self, archives=True):
        if not os.path.exists(MICROPYTHON):
            self.skipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        # Outside the store's names: neither file is listed.
        script, output = (os.path.join(self.tmp.name, name) for name in ("probe.py", "out.tar"))
        with open(script, "w") as target: target.write(NATIVE_TAR)
        work = tempfile.mkdtemp(prefix="esp-rtk-raw-native-")
        self.addCleanup(shutil.rmtree, work, True)
        result = subprocess.run([MICROPYTHON, script, self.tmp.name, repo, output,
                                 "1" if archives else "0"],
                                capture_output=True, text=True, timeout=120, check=True, cwd=work)
        with open(output, "rb") as source: native = source.read()
        os.remove(output)
        numbers = dict(item.split("=") for item in result.stdout.split())
        return native, {key: int(value) for key, value in numbers.items()}

    def test_native_stream_equals_the_host_stream(self):
        self.path = os.path.join(self.tmp.name, "tracking")
        self.store(archive=True)
        for name in ("tracking.long-" + "n" * 120, "tracking.café"):
            with open(os.path.join(self.tmp.name, name), "wb") as target:
                target.write(b"refused name")
        native, numbers = self.native()
        cwd = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            host = b"".join(bytes(chunk) for chunk in tracking.exports.raw_tar_chunks(
                tracking.exports.raw_store_listing("tracking", True), {"boot_id": "native"}))
        finally: os.chdir(cwd)
        self.assertEqual(native, host)                 # byte for byte, JSON members included
        native, host = members(native), members(host)
        self.assertGreater(len(native), 5)
        self.assertEqual(sorted(json.loads(dict(host)[LEAD])["skipped"]),
                         ["tracking.café", "tracking.long-" + "n" * 120])
        self.assertLessEqual(numbers["largest"], 4096)

    def test_native_memory_for_30_and_200_files(self):
        self.path = os.path.join(self.tmp.name, "tracking")
        results = {}
        for count in (30, 200):
            for name in os.listdir(self.tmp.name):
                os.remove(os.path.join(self.tmp.name, name))
            for index in range(count):
                with open("%s.segment-%06d.jsonl" % (self.path, index), "wb") as target:
                    target.write(bytes(range(256)) * 9 + b"tail")
            _native, results[count] = self.native(archives=False)
        for count, numbers in results.items():
            self.assertLessEqual(numbers["largest"], 4096, count)
            # Beyond the listing: the buffer and one file at a time.
            self.assertLess(numbers["live"] - numbers["retained"], 8192, results)
        # Per file only the retained (name, size) entry (64-bit unix port).
        growth = results[200]["retained"] - results[30]["retained"]
        self.assertLess(growth / 170, 128, results)
        self.assertLess(abs((results[200]["live"] - results[200]["retained"]) -
                            (results[30]["live"] - results[30]["retained"])), 1024, results)


NATIVE_LISTING = r"""
import gc, os, sys


class _Cfg:
    CONFIG = {}; CONFIG_WARNINGS = {}; DEFAULT_CONFIG = {}

    @staticmethod
    def log(*args, **kwargs): pass


class _App:
    stats = {}


class _State:
    app = _App


sys.modules["cfg"], sys.modules["state"] = _Cfg, _State
sys.path.insert(0, sys.argv[2])
import tracking.exports as exports
os.chdir(sys.argv[1])
peak = [0]


class _SampledOs:
    # The listing's os: ilistdir samples live memory at every entry (collected first).

    def __getattr__(self, name):
        return getattr(os, name)

    def ilistdir(self, path):
        for entry in os.ilistdir(path):
            gc.collect()
            used = gc.mem_alloc() - start
            if used > peak[0]: peak[0] = used
            yield entry

    def listdir(self, path):
        # Sampled the same way, so a whole-directory listing shows in the peak.
        names = os.listdir(path)
        gc.collect()
        used = gc.mem_alloc() - start
        if used > peak[0]: peak[0] = used
        return names


exports.os = _SampledOs()
gc.collect()
start = gc.mem_alloc()
listing = exports.raw_store_listing("tracking", False)
gc.collect()
print("peak=%d retained=%d files=%d skipped=%d more=%d" % (
    peak[0], gc.mem_alloc() - start, len(listing["files"]), len(listing["skipped"]),
    listing["skipped_more"]))
"""


class NativeListingTests(unittest.TestCase):
    """The listing never holds a whole directory (R-72): MicroPython 1.28 unix port.

    Skipped only when the unix-port binary is absent."""

    def listing(self, matching, unrelated):
        if not os.path.exists(MICROPYTHON):
            self.skipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
        folder = tempfile.mkdtemp(prefix="esp-rtk-raw-listing-")
        self.addCleanup(shutil.rmtree, folder, True)
        for index in range(matching):
            open(os.path.join(folder, "tracking.segment-%06d.jsonl" % index), "wb").close()
        for index in range(unrelated):
            open(os.path.join(folder, "unrelated-file-name-%06d.bin" % index), "wb").close()
        script = os.path.join(tempfile.mkdtemp(prefix="esp-rtk-raw-probe-"), "probe.py")
        self.addCleanup(shutil.rmtree, os.path.dirname(script), True)
        with open(script, "w") as target: target.write(NATIVE_LISTING)
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        result = subprocess.run([MICROPYTHON, "-X", "heapsize=4096k", script, folder, repo],
                                capture_output=True, text=True, timeout=300, check=True,
                                cwd=os.path.dirname(script))
        return {key: int(value) for key, value in
                (item.split("=") for item in result.stdout.split())}

    def test_listing_peak_does_not_grow_with_the_names_in_the_root(self):
        few_unrelated, many_unrelated = self.listing(0, 50), self.listing(0, 5000)
        # 400 matching names already fill both caps (256 files, 64 skipped names).
        few_matching, many_matching = self.listing(400, 0), self.listing(5000, 0)
        self.assertEqual((many_unrelated["files"], many_matching["files"]), (0, 256))
        self.assertEqual((many_matching["skipped"], many_matching["more"]),
                         (64, 5000 - 256 - 64))
        # Unrelated names cost nothing that stays; matching names beyond the caps
        # only a count.
        self.assertLess(many_unrelated["peak"] - few_unrelated["peak"], 1024,
                        (few_unrelated, many_unrelated))
        self.assertLess(many_unrelated["peak"], 4096, many_unrelated)
        self.assertLess(many_matching["peak"] - few_matching["peak"], 1024,
                        (few_matching, many_matching))
        self.assertLess(many_matching["retained"] - few_matching["retained"], 1024)


class VolumeExportTests(RawExportFixture):
    """The export on a LittleFS image: identical bytes, no program or erase (#138 D16)."""

    def test_export_from_a_littlefs_volume_programs_nothing(self):
        from maintenance_fixtures import require_littlefs
        require_littlefs(self)
        import lfs_image
        volume = lfs_image.Volume(blocks=256, streaming=True)
        with volume:
            tracker = tracking.Tracker("tracking")
            try:
                tracker.create_project("Volume")
                tracker.start_line("V", .2, fix=FIX)
                for index in range(1, 30): tracker.add_vertex(fix(index))
                tracker.set_line_state("finish")
            finally: close(tracker)
            expected = {}
            for name in volume.listdir("/"):
                if name.startswith("tracking.") and not volume.stat(name)[0] & 0x4000:
                    with volume.open(name, "rb") as source: expected[name] = source.read()
            before = volume.counters()
            unloaded = tracking.Tracker("tracking", autoload=False, point_store_autoload=False)
            body = b"".join(bytes(chunk) for chunk in unloaded.iter_raw_store_tar(True, {}))
            after = volume.counters()
        found = dict(members(body))
        self.assertEqual(sorted(found), sorted(list(expected) + [LEAD, END]))
        for name, data in expected.items():
            self.assertEqual(found[name], data, name)
        self.assertEqual((after["progs"], after["erases"]), (before["progs"], before["erases"]))
        self.assertGreater(after["reads"], before["reads"])


if __name__ == "__main__":
    unittest.main()
