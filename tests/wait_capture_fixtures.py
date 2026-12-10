# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for the waiting capture (#128); no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from support import FakeStreamWriter as FakeWriter, exact_fix, state, web
from host_fakes import temporary_directory
import asyncio
import contextlib
import json
import os
import shutil
import time
from unittest import mock

import measurement
import tracking
import tracking.core
from measurement import MeasurementSession
from measurement_fixtures import FakeReceiver, GGA, GST, fake_clock

# A fixed wall clock (2026-09-21) and inventory epoch make ids and stamps repeatable.
FIXED_TIME = 1_790_000_000
FIXED_EPOCH = "a1b2c3d4"
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "m5_128_plain_wire.json")


def good_fix(index, **changes):
    """An accepted RTK fixed fix with its GST; index makes the sample marker distinct."""
    fix = dict(GGA, utc="1200%02d.00" % index, lat=50.0 + index * 1e-7,
               receiver_accuracy=dict(GST))
    fix.update(changes)
    return exact_fix(fix)


def bare_fix(index):
    """The same epoch without its GST: refused with gst_required."""
    return exact_fix(dict(GGA, utc="1200%02d.00" % index, lat=50.0 + index * 1e-7))


@contextlib.contextmanager
def deterministic_tracker(testcase, project=True):
    """A real tracker in a temporary folder with fixed ids, epoch and wall time."""
    folder = temporary_directory(testcase, prefix="esp-rtk-wait-capture-")
    with mock.patch.object(time, "time", return_value=FIXED_TIME), \
            mock.patch.object(tracking.core, "_new_inventory_epoch", return_value=FIXED_EPOCH), \
            mock.patch.object(tracking.Tracker, "storage_capacity", return_value={
                "free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
                "estimated_temporary_bytes": 16_384, "writable": True}), \
            mock.patch.dict(state.app.stats), mock.patch.object(state.app, "errors", []):
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            if project:
                tracker.create_project("Golden")
            yield tracker
        finally:
            tracker._sync_journal(True)
            tracker.point_store.close()
            shutil.rmtree(folder, True)


async def post(tracker_writer_list, body):
    """One tracking POST as handle_http_client runs it; returns the raw answer bytes."""
    raw = FakeWriter()
    writer = web._HttpAnswer(raw)
    tracker_writer_list.append(raw)
    try:
        await web._handle_tracking_request(
            writer, "/api/tracking", "POST", "", json.dumps(body).encode(), False, {})
    except Exception as error:
        await web._answer_failure(writer, error)
    return bytes(raw.buf).decode("utf-8")


class Transcript:
    """What a client and the device can observe of one scenario."""

    def __init__(self, session):
        self.session = session
        self.trace = []

    def note(self, _clock=None):
        session = self.session
        self.trace.append([session.active(), session.snapshot(), session.snapshot(full=True)])


def run_scenario(testcase, scenario, wait=None):
    """Run scenario(ctx) against a real tracker and a scripted receiver.

    scenario is an async function of ctx (tracker, session, receiver, post,
    script, clock); wait, when not None, is added as wait_sec to every point
    action posted through ctx.post. Returns the JSON-ready transcript."""
    receiver = FakeReceiver()
    session = MeasurementSession(receiver)
    transcript = Transcript(session)
    script = {}

    def on_sleep(clock):
        update = script.get(clock["sleeps"])
        if update is not None:
            update()
        transcript.note(clock)

    answers = []
    writers = []

    class Context:
        pass

    ctx = Context()
    ctx.session, ctx.receiver, ctx.script = session, receiver, script

    async def ctx_post(body):
        body = dict(body)
        if wait is not None and body.get("action") in ("add_asset", "add_vertex"):
            body["wait_sec"] = wait
        answer = await post(writers, body)
        answers.append(answer)
        return answer

    ctx.post = ctx_post
    # The clock comes first: the tracker's own appends time themselves with it.
    with fake_clock(500_000, on_sleep) as clock, \
            deterministic_tracker(testcase, getattr(scenario, "project", True)) as tracker, \
            mock.patch.object(web, "tracker", tracker), \
            mock.patch.object(web, "measurement_session", session), \
            mock.patch.object(web, "_admin_allowed", return_value=True), \
            mock.patch.object(web, "log"), \
            mock.patch.dict(measurement.CONFIG, {"measurement_quality_window_samples": 3}):
        ctx.tracker, ctx.clock = tracker, clock
        setup = getattr(scenario, "setup", None)
        if setup is not None:
            setup(ctx)
        asyncio.run(scenario(ctx))
        progress = session.snapshot(full=True)
    # Through JSON, as a client reads it: sample rows are tuples on the device.
    return json.loads(json.dumps({"answers": answers, "trace": transcript.trace,
                                  "after": progress}))


async def until_sleeps(clock, count):
    """Yield to the event loop until the fake clock has seen count sleeps."""
    for _ in range(10000):
        if clock["sleeps"] >= count:
            return
        await asyncio.sleep(0)
    raise AssertionError("the scenario never reached %d sleeps" % count)


# --- The T0 scenarios: today's measured tracking actions -----------------------

async def single_accepted_asset(ctx):
    ctx.receiver.last_fix = good_fix(1)
    await ctx.post({"action": "add_asset", "object_type": "tap", "name": "", "note": "",
                    "samples": 1, "request_id": "g1"})


async def single_gate_refused(ctx):
    ctx.receiver.last_fix = bare_fix(1)
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 1})


async def single_stale(ctx):
    ctx.receiver.last_fix = good_fix(1)
    ctx.receiver.stale = True
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 1,
                    "request_id": "g3"})


def _publish(ctx, fix):
    def update():
        ctx.receiver.last_fix = fix
    return update


async def fixed_success_with_rejection(ctx):
    ctx.receiver.last_fix = good_fix(1)
    for sleep, fix in ((1, bare_fix(2)), (2, good_fix(3)), (3, good_fix(4)),
                       (4, good_fix(5)), (5, good_fix(6))):
        ctx.script[sleep] = _publish(ctx, fix)
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 5,
                    "request_id": "g4"})


async def fixed_timeout(ctx):
    ctx.receiver.last_fix = good_fix(1)
    ctx.script[1] = _publish(ctx, bare_fix(2))
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 5,
                    "request_id": "g5"})


async def quality_success(ctx):
    ctx.receiver.last_fix = good_fix(1)
    ctx.script[1] = _publish(ctx, good_fix(2))
    ctx.script[2] = _publish(ctx, good_fix(3))
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": "quality",
                    "request_id": "g6"})


async def cancel_during_fixed(ctx):
    ctx.receiver.last_fix = good_fix(1)
    first = asyncio.ensure_future(ctx.post({"action": "add_asset", "object_type": "tap",
                                            "samples": 5, "request_id": "g7"}))
    await until_sleeps(ctx.clock, 2)
    await ctx.post({"action": "cancel_measurement"})
    await first


async def busy_second_asset(ctx):
    ctx.receiver.last_fix = good_fix(1)
    for sleep in range(1, 5):
        ctx.script[sleep + 2] = _publish(ctx, good_fix(sleep + 1))
    first = asyncio.ensure_future(ctx.post({"action": "add_asset", "object_type": "tap",
                                            "samples": 5, "request_id": "g8"}))
    await until_sleeps(ctx.clock, 1)
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 1,
                    "request_id": "g8b"})
    await first


async def asset_without_project(ctx):
    ctx.receiver.last_fix = good_fix(1)
    await ctx.post({"action": "add_asset", "object_type": "tap", "samples": 1,
                    "request_id": "g9"})


asset_without_project.project = False


async def vertex_without_line(ctx):
    ctx.receiver.last_fix = good_fix(1)
    await ctx.post({"action": "add_vertex", "samples": 1, "request_id": "g10"})


async def survey_start_line(ctx):
    ctx.receiver.last_fix = good_fix(1)
    await ctx.post({"action": "start_line", "name": "L1", "samples": 1,
                    "request_id": "g11"})


def _line_with_stale_summary(ctx):
    """A survey line whose summary is stale, so add_vertex prepares it first."""
    tracker = ctx.tracker
    tracker.start_line("L12", 0, None, good_fix(0))
    for index in range(1, 70):
        tracker.add_vertex(good_fix(index % 60, lon=8.0 + index * 1e-7,
                                    utc="13%04d.00" % index))
    tracker.undo_last()


async def vertex_through_preparation(ctx):
    ctx.receiver.last_fix = good_fix(1, lon=8.001, utc="140000.00")
    await ctx.post({"action": "add_vertex", "samples": 1, "request_id": "g12"})


vertex_through_preparation.setup = _line_with_stale_summary


# (name, scenario, point action): point actions also run with "wait_sec": 0.
PLAIN_SCENARIOS = (
    ("01_single_accepted_add_asset", single_accepted_asset, True),
    ("02_single_gate_refused", single_gate_refused, True),
    ("03_single_stale", single_stale, True),
    ("04_fixed5_success_with_one_rejection", fixed_success_with_rejection, True),
    ("05_fixed5_timeout_with_request_id", fixed_timeout, True),
    ("06_quality_success_window_3", quality_success, True),
    ("07_cancel_during_fixed5", cancel_during_fixed, True),
    ("08_busy_second_add_asset", busy_second_asset, True),
    ("09_add_asset_without_project", asset_without_project, True),
    ("10_add_vertex_without_line", vertex_without_line, True),
    ("11_start_line_survey_single", survey_start_line, False),
    ("12_add_vertex_through_preparation", vertex_through_preparation, True),
)


class VirtualClock:
    """time.ticks_ms and uasyncio.sleep_ms on one virtual timeline (#128 T7).

    Every sleep_ms registers its wake time and waits for an event. advance()
    moves the clock in 10 ms steps; at each step the due sleepers wake in due
    order (wake time, then registration), then a barrier lets the woken tasks
    run until they block again."""

    def __init__(self, start=100_000):
        self.now = start
        self.sleepers = []
        self.sequence = 0
        self.sleeps = 0
        self._patches = []

    def ticks_ms(self):
        return self.now

    async def sleep_ms(self, ms):
        self.sequence += 1
        self.sleeps += 1
        event = asyncio.Event()
        self.sleepers.append((self.now + max(0, ms), self.sequence, event))
        await event.wait()

    async def barrier(self):
        """Yield until no task is runnable (at most 50 rounds)."""
        loop = asyncio.get_running_loop()
        for _ in range(50):
            await asyncio.sleep(0)
            if not loop._ready:
                return

    async def wake_due(self):
        due = sorted(item for item in self.sleepers if item[0] <= self.now)
        for item in due:
            self.sleepers.remove(item)
            item[2].set()
        await self.barrier()

    async def advance(self, ms, step=10):
        await self.wake_due()
        target = self.now + ms
        while self.now < target:
            self.now = min(target, self.now + step)
            await self.wake_due()

    async def run_until(self, predicate, limit_ms=300_000, step=10):
        """Advance until predicate() holds; AssertionError after limit_ms."""
        end = self.now + limit_ms
        await self.wake_due()
        while not predicate():
            if self.now >= end:
                raise AssertionError("the condition did not hold within %d ms" % limit_ms)
            self.now = min(end, self.now + step)
            await self.wake_due()

    def __enter__(self):
        self._patches = [mock.patch.object(time, "ticks_ms", self.ticks_ms),
                         mock.patch.object(measurement.asyncio, "sleep_ms", self.sleep_ms)]
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in reversed(self._patches):
            patch.stop()
        return False


def answer(raw):
    """(status line, JSON body, body text) of one raw HTTP answer."""
    head, _, body = raw.partition("\r\n\r\n")
    return head.split("\r\n", 1)[0], (json.loads(body) if body else None), body


# A wait_sec the request leaves out (None is a value: JSON null).
ABSENT = object()


class WaitHttpFixture:
    """A real tracker, a scripted receiver and its session behind POST /api/tracking."""

    def setUp(self):
        context = deterministic_tracker(self)
        self.tracker = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.receiver = FakeReceiver(last_fix=good_fix(1))
        self.session = MeasurementSession(self.receiver)
        for patch in (mock.patch.object(web, "tracker", self.tracker),
                      mock.patch.object(web, "measurement_session", self.session),
                      mock.patch.object(web, "_admin_allowed", return_value=True),
                      mock.patch.object(web, "log")):
            patch.start()
            self.addCleanup(patch.stop)

    def close_gate(self, index=50):
        self.receiver.last_fix = good_fix(index, sats=3)

    def open_gate(self, index=60):
        self.receiver.last_fix = good_fix(index)

    async def post(self, body):
        return answer(await post([], body))

    def run_clock(self, scenario, start=100_000):
        """asyncio.run(scenario(clock)) on a virtual clock; returns its result."""
        with VirtualClock(start) as clock:
            self.clock = clock
            return asyncio.run(scenario(clock))

    def call(self, body):
        """One POST on the virtual clock, run until it answers."""
        async def scenario(clock):
            task = asyncio.ensure_future(self.post(body))
            await clock.run_until(task.done, 300_000)
            return task.result()
        return self.run_clock(scenario)

    def asset(self, request_id="r1", wait_sec=30, **extra):
        body = {"action": "add_asset", "object_type": "tap", "samples": 1,
                "request_id": request_id, "wait_sec": wait_sec}
        body.update(extra)
        if request_id is None:
            del body["request_id"]
        if wait_sec is ABSENT:
            del body["wait_sec"]
        return body

    def vertex(self, request_id="v1", wait_sec=30, **extra):
        body = self.asset(request_id, wait_sec, **extra)
        body["action"] = "add_vertex"
        del body["object_type"]
        return body


__all__ = [
    'ABSENT',
    'WaitHttpFixture',
    'answer',
    'FIXED_EPOCH',
    'FIXED_TIME',
    'FIXTURE',
    'FakeWriter',
    'MeasurementSession',
    'PLAIN_SCENARIOS',
    'Transcript',
    'VirtualClock',
    'bare_fix',
    'deterministic_tracker',
    'good_fix',
    'post',
    'run_scenario',
    'until_sleeps',
]
