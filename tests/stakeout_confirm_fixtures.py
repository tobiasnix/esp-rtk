# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for stakeout confirm; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import json
import os
import time
from unittest import mock
import stakeout
import stakeout_progress
import stakeout_session
import tracking
import web
from http_request_fixtures import FakeHttpWriter, FakeReader
from http_fixtures import _real_open
from stakeout_session_fixtures import on_p2
from stakeout_session_http_fixtures import SET_ID, TID, LiveFixture, SelectFixture
from stakeout_store_fixtures import compact, make_package
from fakes import FIX

CMD = "0123456789abcdef"


PROGRESS = "/api/stakeout/progress"


ZERO = {"confirmed": 0, "verified": 0, "manual": 0, "skipped": 0}


class PowerCut(BaseException):
    """The power fails: no handler catches it, nothing after it runs."""


class ProgressFixture(SelectFixture):
    """SelectFixture (the sample set imported into the active project) with
    helpers for the progress log of its own store (self.progress)."""

    def fp(self, project_id=None):
        project_id = project_id or self.pid
        for project in self.tracker.projects:
            if project["id"] == project_id:
                return project.get("created_at")

    def progress_path(self, project_id=None):
        return os.path.join(self.root, project_id or self.pid, "progress.jsonl")

    def events(self, project_id=None):
        """The events of the progress file (header dropped), [] without a file."""
        try:
            data = self.file_bytes(self.progress_path(project_id))
        except FileNotFoundError:
            return []
        return [json.loads(line) for line in data.decode().splitlines()[1:]]

    def fold(self, project_id=None):
        project_id = project_id or self.pid
        return self.progress.peek(project_id, self.fp(project_id))

    def append(self, event, project_id=None):
        """Append event to the progress of project_id under the change lock."""
        project_id = project_id or self.pid

        async def run():
            async with self.store.mutation():
                fold = await self.progress.load(project_id, self.fp(project_id),
                                                project_id == self.tracker.active_project_id)
                self.progress.append(fold, event)

        asyncio.run(run())

    def stakeout_point(self, tid, gen=0, mode="manual"):
        """A stakeout point of the active project (as a confirmation stores it)."""
        return self.tracker.add_asset("stakeout", "Target", "", dict(FIX), False, stakeout={
            "tid": tid, "gen": gen, "cmd": CMD, "mode": mode, "tolerance_m": None,
            "dn_m": 0.0, "de_m": 0.0, "dist_m": 0.0})

    def progress_list(self, project_id=None):
        query = "" if project_id is None else "?project_id=" + project_id
        return self.api("GET", PROGRESS + query)

    def restart(self):
        """A new store, progress log and session over the same files."""
        self.use_store(stakeout.TargetStore(self.root))
        self.so = stakeout_session.session = stakeout_session.StakeoutSession()

    def imported_at(self, set_id=SET_ID):
        status, answer = self.overview()
        self.assertEqual(status, 200, answer)
        for summary in answer["sets"]:
            if summary["set_id"] == set_id:
                return summary["imported_at"]

    def logged(self, module, level):
        return [call.args for call in module.log.call_args_list if call.args[0] == level]

    def second_set(self):
        """Import a second set of three targets into the active project; its set_id."""
        status, answer = self.import_(make_package(targets=3, project_id=self.pid))
        self.assertEqual(status, 200, answer)
        return answer["set_id"]

    def import_other(self, project_id, **shape):
        """Import a set into project_id (which need not be active); its answer."""
        package = make_package(project_id=project_id, **(shape or {"targets": 2}))
        return self.api("POST", "/api/stakeout/import", compact(package))


class _Opener:
    """open() for stakeout_progress whose append handle raises at stage."""

    def __init__(self, stage):
        self.stage = stage

    def __call__(self, name, mode="r", *args):
        handle = _real_open(name, mode, *args)
        if "a" not in mode:
            return handle
        stage = self.stage

        class Handle:
            def write(self, data):
                if stage == "write":
                    raise OSError(5, "write")
                return handle.write(data)

            def flush(self):
                handle.flush()
                if stage == "flush":
                    raise OSError(5, "flush")

            def close(self):
                handle.close()
                if stage == "close":
                    raise OSError(5, "close")

        return Handle()


def failing_append(stage):
    return mock.patch("stakeout_progress.open", _Opener(stage), create=True)


class _CountingWriter(FakeHttpWriter):
    def __init__(self):
        super().__init__()
        self.writes = 0

    def write(self, data):
        self.writes += 1
        super().write(data)


ANSWER_KEYS = {"persisted", "repeated", "tid", "gen", "status", "mode", "point_id",
               "dn_m", "de_m", "dist_m", "tolerance_m", "actual", "quality"}


UNCERTAIN = "stakeout_write_uncertain"


class ConfirmFixture(ProgressFixture, LiveFixture):
    """The progress fixture with a live fix feed (LiveFixture): the stakeout
    actions, races through the dispatcher and a restart of tracker, store,
    progress log and session over the same files."""

    def action_body(self, action, tid=TID, expect_gen=0, **fields):
        fields.update(action=action, tid=tid, cmd=CMD, expect_gen=expect_gen)
        return fields

    def assert_refusal(self, response, http_status, code, **fields):
        """assert_error whose fields may name the extra "status" too."""
        self.assert_error(response, http_status, code)
        for key, value in fields.items():
            self.assertEqual(response[1].get(key, "missing"), value, response)

    def act(self, action, tid=TID, expect_gen=0, **fields):
        return self.post(self.action_body(action, tid, expect_gen, **fields))

    def confirm_target(self, mode="verified", tid=TID, expect_gen=0, **fields):
        return self.act("confirm", tid, expect_gen, mode=mode, **fields)

    def skip(self, tid=TID, expect_gen=0):
        return self.act("skip", tid, expect_gen)

    def reopen(self, tid=TID, expect_gen=0):
        return self.act("reopen", tid, expect_gen)

    def points(self, tid=None):
        """The stakeout points of the active project (of target tid), from RAM."""
        return [point for point in web._stakeout_points(self.pid)
                if point["object_type"] == "stakeout"
                and tid in (None, point["stakeout_tid"])]

    def row(self, tid=TID):
        """The progress list row of tid; None while it is open at its floor."""
        status, answer = self.progress_list()
        self.assertEqual(status, 200, answer)
        for row in answer["states"]:
            if row[0] == tid:
                return row
        return None

    def fresh_fix(self, qual=4):
        """One fresh fix on P2: with its GST for quality 4, else without."""
        if qual == 4:
            self.pairs(1)
            return
        self.gga_ms += 1000
        self.now = self.gga_ms
        self.app.update_fix(on_p2(utc=self.utc(self.gga_ms), qual=qual, gst=False))

    def journal_size(self):
        self.tracker._sync_journal()
        return os.path.getsize(self.tracker._segment_path())

    def progress_size(self):
        try:
            return os.path.getsize(self.progress_path())
        except OSError:
            return 0

    def reboot(self, journal_size=None, progress_size=None):
        """A restart: the old tracker closes (its buffered journal reaches the
        file), journal or progress file are cut to the given size, then a new
        tracker, store, progress log and session load the same files."""
        old = self.tracker
        old._sync_journal(close=True)
        old.point_store.close()
        if journal_size is not None:
            with _real_open(old._segment_path(), "r+b") as handle:
                handle.truncate(journal_size)
        if progress_size is not None:
            with _real_open(self.progress_path(), "r+b") as handle:
                handle.truncate(progress_size)
        tracker = tracking.Tracker(old.path)
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        self.tracker = web.tracker = tracker
        self.restart()
        self.app.set_fix_listener(self.so.on_fix)
        self.assertEqual(tracker.active_project_id, self.pid)

    async def dispatch(self, path, payload, content_type="application/json"):
        writer = FakeHttpWriter()
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        raw = self.raw_request("POST", path, body, content_type=content_type)
        await web.handle_http_client(FakeReader(raw), writer)
        head, _, body = bytes(writer.data).partition(b"\r\n\r\n")
        return int(head.split(b" ", 2)[1]), json.loads(body)

    def race(self, request, *disturbances, hold="load"):
        """(answer of request, answers of the disturbances): request (a POST
        /api/stakeout) waits after its progress load (hold "load", before the
        commit core of a verified confirmation) or before its target lookup
        (hold "find") while each disturbance runs: a callable, or the
        (path, payload[, content type]) of a request."""
        async def scenario():
            entered, release = asyncio.Event(), asyncio.Event()

            async def wait():
                if not entered.is_set():
                    entered.set()
                    await release.wait()

            if hold == "load":
                real = web._stakeout_load

                async def held(*args):
                    fold = await real(*args)
                    await wait()
                    return fold

                patch = mock.patch.object(web, "_stakeout_load", held)
            else:
                real = self.store.find_target

                async def held(*args, **kwargs):
                    await wait()
                    return await real(*args, **kwargs)

                patch = mock.patch.object(self.store, "find_target", held)
            with patch:
                task = asyncio.ensure_future(self.dispatch("/api/stakeout", request))
                await asyncio.wait_for(entered.wait(), 5)
                answers = []
                for item in disturbances:
                    answers.append(item() if callable(item) else await self.dispatch(*item))
                release.set()
                return await asyncio.wait_for(task, 5), answers

        return asyncio.run(scenario())


NDJSON = "application/x-ndjson"


class _Recorder:
    """open() for stakeout_progress that records each appended write as
    (path, data); an append handle of a path ending in fail raises on close
    (after the real close, so the bytes are in the file)."""

    def __init__(self, fail=None):
        self.fail = fail
        self.writes = []

    def __call__(self, name, mode="r", *args):
        handle = _real_open(name, mode, *args)
        if "a" not in mode:
            return handle
        writes, failing = self.writes, self.fail is not None and name.endswith(self.fail)

        class Handle:
            def write(self, data):
                writes.append((name, data))
                return handle.write(data)

            def flush(self):
                handle.flush()

            def close(self):
                handle.close()
                if failing:
                    raise OSError(5, "close")

        return Handle()


class ReopenFixture(ConfirmFixture):
    """The confirm fixture with a write protocol, undo and both survey restore
    paths (NDJSON import and the restore action)."""

    @contextlib.contextmanager
    def writes(self, during_pause=None):
        """One list of the writes in order: ("progress", ev, event) for each
        ProgressLog.append (after it returned), ("journal", event name, event)
        for each journal event, ("sleep",) for each service pause.
        during_pause(log), if given, runs at each pause (a coroutine
        function: it may dispatch a request)."""
        log = []
        append = stakeout_progress.ProgressLog.append
        journal = tracking.Tracker._write_journal_event
        sleep_ms = stakeout.asyncio.sleep_ms

        def appended(progress, fold, event, *args, **kwargs):
            try:
                return append(progress, fold, event, *args, **kwargs)
            finally:
                log.append(("progress", event["ev"], event))

        def journaled(tracker, event):
            log.append(("journal", event.get("event"), event))
            return journal(tracker, event)

        async def slept(ms):
            log.append(("sleep", time.perf_counter()))
            if during_pause is not None:
                await during_pause(log)
            await sleep_ms(ms)

        with mock.patch.object(stakeout_progress.ProgressLog, "append", appended), \
                mock.patch.object(tracking.Tracker, "_write_journal_event", journaled), \
                mock.patch.object(stakeout.asyncio, "sleep_ms", slept):
            yield log

    @staticmethod
    def names(log):
        return [entry[1] if entry[0] != "sleep" else "sleep" for entry in log]

    def found(self, tid=TID, expect_gen=0):
        """A manual confirmation of tid at a fresh position; its answer."""
        self.fresh_fix()
        status, answer = self.confirm_target("manual", tid, expect_gen)
        self.assertEqual(status, 200, answer)
        return answer

    def undo(self, **fields):
        return self.track("undo", **fields)

    def expect(self):
        """The undo candidate a client sees (GET /api/tracking undo_candidate)."""
        return self.tracker.undo_candidate()

    def valve(self):
        return self.tracker.add_asset("valve", "V1", "", dict(FIX), False)

    def survey_ids(self):
        return [point["id"] for point in web._stakeout_points(self.pid)]

    def ndjson(self):
        return "".join(self.tracker.iter_backup_ndjson()).encode()

    def restore_ndjson(self, raw):
        status, _head, payload = self.call("POST", "/api/tracking/import", raw,
                                           content_type=NDJSON)
        return status, json.loads(payload)

    def restore_json(self, backup):
        return self.track("restore", backup=backup)

    def restored(self, project_id=None):
        """The floors of the restored events in the progress of project_id."""
        return [event["floor"] for event in self.events(project_id)
                if event["ev"] == "restored"]

    def floors(self):
        status, answer = self.progress_list()
        self.assertEqual(status, 200, answer)
        return answer["floors"]

    def refused_again(self, gen, expect_gen=0, tid=TID):
        """The lost manual confirmation at expect_gen again: 409
        target_changed at gen, and no point."""
        count = len(self.points(tid))
        self.fresh_fix()
        self.assert_refusal(self.confirm_target("manual", tid, expect_gen), 409,
                            "target_changed", gen=gen, status="open")
        self.assertEqual(len(self.points(tid)), count)

    def held(self, *requests):
        """The answers of requests ((path, payload[, content type]) each) sent
        while the change lock is held."""
        async def scenario():
            async with self.store.mutation():
                return [await self.dispatch(*request) for request in requests]

        return asyncio.run(scenario())


__all__ = [
    'ANSWER_KEYS',
    'CMD',
    'ConfirmFixture',
    'NDJSON',
    'PROGRESS',
    'PowerCut',
    'ProgressFixture',
    'ReopenFixture',
    'UNCERTAIN',
    'ZERO',
    '_CountingWriter',
    '_Opener',
    '_Recorder',
    'failing_append',
]
