# SPDX-License-Identifier: AGPL-3.0-only
"""Averaged GNSS measurement: sample loop, live progress and cancel."""
import time
import uasyncio as asyncio

from cfg import CONFIG
from state import app, GST_GRACE_MS
from tracking import MeasurementRejected, Tracker, average_fixes, quality_check, receiver_sigma_stats
from tracking.fixes import _gate_current
from events import reason_code


# The progress the browser polls; exactly these keys, in this order.
PROGRESS_KEYS = ("active", "collected", "total", "mean_h_sigma_m", "mean_v_sigma_m",
                 "mean_alt_m", "cancelled", "waiting_reasons", "rejected_samples",
                 "mode", "phase", "elapsed_sec", "samples", "limit_sec", "last_reject_reason")


def idle_progress():
    """The progress of a session that has not measured yet, in PROGRESS_KEYS order."""
    return dict(zip(PROGRESS_KEYS, (False, 0, 0, None, None, None, False, [], 0,
                                    "fixed", "idle", 0, [], None, 0)))


def measurement_limit(sample_count, quality_mode=False):
    """The sole device deadline rule, also published to clients in seconds."""
    return max(15, sample_count * 4) if not quality_mode and sample_count > 1 else None


# A waiting capture (#128): the wait for the gate and the method window after it.
WAIT_SEC_MAX = 120
QUALITY_WAIT_LIMIT_SEC = 120
CAPTURE_CAP_SEC = 240


def capture_limit(sample_count, quality_mode=False):
    """The method window of a waiting capture in seconds, from the gate opening on.

    0 for a single point, measurement_limit() for N samples, 120 for the
    quality method; WAIT_SEC_MAX plus this never exceeds CAPTURE_CAP_SEC."""
    if quality_mode:
        return QUALITY_WAIT_LIMIT_SEC
    return max(15, sample_count * 4) if sample_count > 1 else 0


class MeasurementBusy(ValueError):
    """Another measurement holds the session; exclusive marks a refused wait run (409)."""

    def __init__(self, exclusive=False):
        super().__init__("A measurement is already running.")
        self.exclusive = exclusive


class FixStale(ValueError):
    """The latest fix is older than the stale limit."""


class MeasurementCancelled(ValueError):
    """The measurement was cancelled or superseded by a newer one."""

    def __init__(self):
        super().__init__("Measurement cancelled.")


class CaptureTargetChanged(ValueError):
    """The project or line of a waiting capture changed; result is "target" or "capacity"."""

    def __init__(self, message, result="target"):
        super().__init__(message)
        self.result = result


def sample_marker(fix):
    """What tells two samples apart: UTC plus the exact position.

    The exact integers tell samples apart that one 32-bit float cannot; the
    gate only lets fixes with integers through, so there is no float fallback.
    """
    current = fix or {}
    return (current.get("utc"), current.get("lat_e8"), current.get("lon_e8"))


def _public(fix):
    """A copy of fix without its private keys (a leading underscore, never stored)."""
    return dict((key, value) for key, value in fix.items() if not key.startswith("_"))


def _ticks_add(ticks, delta):
    try:
        return time.ticks_add(ticks, delta)
    except AttributeError:      # a host without MicroPython's tick arithmetic
        return ticks + delta


class _Hold:
    """One reservation of the session by a capture request (begin() to release())."""

    def __init__(self, wait, request_id):
        self.wait = wait
        self.request_id = request_id
        self.generation = None      # set when its collect() starts
        self.t0 = None              # wait runs: the admission tick
        self.t_open = None          # wait runs: the tick of the first accepted sample
        self.released = False


class MeasurementSession:
    """One measurement at a time over a receiver facade.

    The receiver provides last_fix, fix_is_stale(), fix_age_ms(), gate_state()
    and fix_version(); without one the session reads the module global app at call
    time.
    """

    def __init__(self, receiver=None):
        self._receiver = receiver
        self._generation = 0
        self.progress = idle_progress()
        self._last_rejected_reasons = []
        self._sample_time_known = True
        # Capture reservations (#128): plain requests in flight, the one waiting
        # capture, and the generation of the run that started last.
        self._plain_holders = 0
        self._plain_ids = []        # the request ids of the plain reservations
        self._wait_holder = None
        self._started_generation = 0
        # The plain token begin() handed out for the collect(samples) that follows
        # it in the same turn; that call keeps today's signature.
        self._plain_pending = None

    def begin(self, wait_sec=0, request_id=None):
        """Reserve the session for one capture request; release(token) ends it.

        A waiting capture (wait_sec >= 1) is exclusive: any running or
        reserved run refuses it with MeasurementBusy(exclusive=True). A plain
        request is refused here only by a waiting capture; collect() keeps
        today's own check."""
        if wait_sec:
            if self._wait_holder is not None or self._plain_holders or self.active():
                raise MeasurementBusy(exclusive=True)
            self._wait_holder = _Hold(True, request_id)
            return self._wait_holder
        if self._wait_holder is not None:
            raise MeasurementBusy()
        # Allocate first: a failure must leave no reservation without a token.
        hold = _Hold(False, request_id)
        self._plain_ids.append(request_id)
        self._plain_holders += 1
        self._plain_pending = hold
        return hold

    def release(self, token, saved=False):
        """End a reservation once; a waiting capture's run stops being active.

        Never overwrites a cancellation and never touches the progress of a
        later run: only while its own generation is still current."""
        if token is None or token.released:
            return
        token.released = True
        if not token.wait:
            self._plain_holders = max(0, self._plain_holders - 1)
            if token.request_id in self._plain_ids:
                self._plain_ids.remove(token.request_id)
            if self._plain_pending is token:
                self._plain_pending = None
            return
        if self._wait_holder is token:
            self._wait_holder = None
        if token.generation is not None and token.generation == self._generation:
            self.progress["active"] = False
            self.progress["phase"] = "complete" if saved else "failed"

    def in_flight_request_id(self):
        """The request_id of the waiting capture that holds the session, None without one."""
        return self._wait_holder.request_id if self._wait_holder is not None else None

    def holds_request(self, request_id):
        """True while a reserved capture, waiting or plain, carries request_id (D12)."""
        return request_id is not None and (request_id == self.in_flight_request_id() or
                                           request_id in self._plain_ids)

    def started_generation(self):
        """The generation of the run that started last; cancel() does not change it."""
        return self._started_generation

    def waited_ms(self, token, now):
        """A waiting capture's wait for the gate: to its opening, else to now; None otherwise."""
        if token is None or not token.wait or token.t0 is None:
            return None
        return time.ticks_diff(token.t_open if token.t_open is not None else now, token.t0)

    def _app(self):
        return self._receiver if self._receiver is not None else app

    def receiver(self):
        """The receiver facade this session reads (state.app in production)."""
        return self._app()

    def active(self):
        return bool(self.progress.get("active"))

    def snapshot(self, full=False):
        snapshot = dict(self.progress)
        snapshot["waiting_reasons"] = list(snapshot.get("waiting_reasons") or [])
        samples = self.progress.get("samples") or []
        if full:
            snapshot["samples"] = [{"h_sigma_m": row[2], "v_sigma_m": row[3], "qual": row[1]}
                                    for row in samples]
            snapshot["last_rejected_reasons"] = list(self._last_rejected_reasons)
        else:
            snapshot["samples"] = [(row[0], row[1], 1, 0) for row in samples[-10:]]
        return snapshot

    def cancel(self):
        """Invalidate the running averaging loop without cancelling its HTTP task.

        The cancelled state clears after 5 s unless a measurement started since.
        """
        self._generation += 1
        progress = self.progress
        progress["active"] = False
        progress["cancelled"] = True
        progress["phase"] = "cancelled"
        progress.update(samples=[], limit_sec=None, last_reject_reason=0)
        self._last_rejected_reasons = []
        generation = self._generation

        async def clear_cancelled():
            await asyncio.sleep(5)
            if generation == self._generation:
                self.progress["cancelled"] = False
                self.progress["phase"] = "idle"
        try:
            asyncio.create_task(clear_cancelled())
        except Exception:
            pass
        return {"cancelled": True}

    def _stale_fix_error(self, receiver):
        return FixStale("GNSS position is stale (no GGA for %d s)." %
                          ((receiver.fix_age_ms() or 0) // 1000))

    def _check_generation(self, generation):
        """Stop a superseded loop; it must not write the progress of its successor."""
        if generation != self._generation:
            raise MeasurementCancelled()

    def generation(self):
        """The current measurement generation; read it right after collect() returns."""
        return self._generation

    def check_generation(self, generation):
        """ValueError("Measurement cancelled.") when a measurement was cancelled or
        started since generation was read: the collected fix must not be stored."""
        self._check_generation(generation)

    def _finish(self, generation):
        if generation != self._generation:
            return
        progress = self.progress
        progress["active"] = False
        if progress.get("phase") != "complete":
            progress["phase"] = ("cancelled" if progress.get("cancelled") else "failed")

    async def collect(self, samples, wait_sec=0, guard=None, token=None):
        """Collect distinct current fixes without blocking other device tasks.

        Only the waiting capture that holds the session (token from begin())
        waits up to wait_sec for the gate; guard() is its per-pass target check.
        A plain call takes the token of the begin() just before it, if any."""
        if token is None:
            token, self._plain_pending = self._plain_pending, None
        if self.progress.get("active"):
            raise MeasurementBusy()
        quality_mode = samples == "quality"
        sample_count = (int(CONFIG.get("measurement_quality_window_samples", 5))
                        if quality_mode else max(1, min(int(samples or 1), 30)))
        # Each start and each cancel opens a new generation; a loop that sees
        # another one has been superseded and writes nothing more.
        self._generation += 1
        generation = self._generation
        self._started_generation = generation
        if token is not None:
            token.generation = generation
        if wait_sec and token is not None and token is self._wait_holder:
            return await self._collect_wait(self._app(), sample_count, quality_mode,
                                            generation, token, wait_sec, guard)
        self.progress.update(active=False, collected=0,
                             total=None if quality_mode else sample_count,
                             mean_h_sigma_m=None, mean_v_sigma_m=None,
                             mean_alt_m=None, cancelled=False,
                             waiting_reasons=[], rejected_samples=0,
                             mode="quality" if quality_mode else "fixed",
                             phase="waiting_fix", elapsed_sec=0, samples=[],
                             limit_sec=measurement_limit(sample_count, quality_mode),
                             last_reject_reason=0)
        self._last_rejected_reasons = []
        self._sample_time_known = True
        receiver = self._app()
        if sample_count == 1 and not quality_mode:
            return await self._collect_single(receiver, generation)
        return await self._collect_samples(receiver, sample_count, quality_mode, generation)

    async def _collect_single(self, receiver, generation):
        progress = self.progress
        if receiver.fix_is_stale():
            progress["active"] = False
            progress["phase"] = "failed"
            raise self._stale_fix_error(receiver)
        # The receiver sends GGA before GST: give the held epoch its GST first.
        # The wait is a running measurement: it is exclusive and can be cancelled.
        progress["active"] = True
        try:
            waited = time.ticks_ms()
            while (receiver.gate_state()["pending_gst"]
                   and not (receiver.last_fix or {}).get("receiver_accuracy")
                   and time.ticks_diff(time.ticks_ms(), waited) < GST_GRACE_MS):
                await asyncio.sleep_ms(50)
                self._check_generation(generation)
            # A stalled event loop can resume after the fix went stale.
            if receiver.fix_is_stale(time.ticks_ms()):
                raise self._stale_fix_error(receiver)
            self._check_generation(generation)
            fix = receiver.last_fix
            quality = Tracker._reusable_verdict(fix) or quality_check(fix)
            if quality["accepted"]:
                self._record_sample(fix, waited, 1)
            else:
                self._record_rejection(quality["reasons"])
            progress["phase"] = "complete"
            # Share this precise verdict with the existing authoritative store
            # check; a changed gate generation still invalidates it there.
            return dict(fix, _verdict=(_gate_current()[0], quality, "measurement"))
        finally:
            self._finish(generation)

    def _record_rejection(self, reasons):
        self._last_rejected_reasons = list(reasons)
        self.progress["last_reject_reason"] = reason_code(reasons[0]) if reasons else 255

    def _record_sample(self, fix, started, window):
        elapsed = time.ticks_diff(time.ticks_ms(), started)
        # The 2**30 device tick space has at most six digits of unambiguous
        # seconds. Longer host tick spaces do not enlarge the wire contract.
        self._sample_time_known = self._sample_time_known and 0 <= elapsed <= 536870911
        relative = elapsed // 1000 if self._sample_time_known else None
        receiver = fix.get("receiver_accuracy") or {}
        horizontal = receiver.get("horizontal_sigma_m", receiver.get("semi_major_sigma_m"))
        vertical = receiver.get("altitude_sigma_m")
        rows = self.progress["samples"]
        # Round the sample once; rounding the four-decimal aggregate helper's
        # output again would change values near millimetre boundaries.
        rows.append((relative, fix.get("qual"),
                     round(horizontal, 3) if horizontal is not None else None,
                     round(vertical, 3) if vertical is not None else None))
        if len(rows) > window:
            rows.pop(0)

    def _record_progress(self, samples, accepted_total):
        """Count an accepted sample and refresh the live means."""
        progress = self.progress
        progress["collected"] = accepted_total
        progress["waiting_reasons"] = []
        altitudes = [float(item["alt"]) for item in samples
                     if item.get("alt") is not None]
        sigma = receiver_sigma_stats(samples)
        progress["mean_h_sigma_m"] = sigma["horizontal_sigma_mean_m"]
        progress["mean_v_sigma_m"] = sigma["vertical_sigma_mean_m"]
        progress["mean_alt_m"] = (
            round(sum(altitudes) / len(altitudes), 3) if altitudes else None)

    async def _collect_samples(self, receiver, sample_count, quality_mode, generation):
        progress = self.progress
        progress["active"] = True
        samples, previous, judged, rejected_marker, accepted_total = [], None, None, None, 0
        started = time.ticks_ms()
        if not quality_mode:
            try:
                deadline = time.ticks_add(time.ticks_ms(), progress["limit_sec"] * 1000)
            except AttributeError:
                deadline = time.ticks_ms() + progress["limit_sec"] * 1000
        try:
            while (quality_mode or len(samples) < sample_count) and (
                    quality_mode or time.ticks_diff(deadline, time.ticks_ms()) > 0):
                self._check_generation(generation)
                progress["elapsed_sec"] = max(0, round(
                    time.ticks_diff(time.ticks_ms(), started) / 1000, 1))
                if receiver.fix_is_stale():
                    raise self._stale_fix_error(receiver)
                fix = receiver.last_fix
                marker = sample_marker(fix)
                # Judged once per fix version (fix_version(): a GST or a corrected GGA
                # of the same fix is a new version); a sample marker is taken once.
                sample_quality = None
                if fix and marker != previous:
                    version = receiver.fix_version()
                    if version != judged:
                        sample_quality = quality_check(fix)
                        judged = version
                if sample_quality is not None and sample_quality["accepted"]:
                    progress["phase"] = "collecting"
                    samples.append(dict(fix))
                    accepted_total += 1
                    if quality_mode and len(samples) > sample_count:
                        samples.pop(0)
                    previous = marker
                    rejected_marker = None
                    self._record_sample(fix, started, sample_count)
                    self._record_progress(samples, accepted_total)
                    if quality_mode and len(samples) == sample_count:
                        progress["phase"] = "checking_spread"
                        averaged = average_fixes(samples)
                        averaged_quality = quality_check(averaged)
                        if averaged_quality["accepted"]:
                            progress["phase"] = "complete"
                            averaged["accuracy_observation"]["duration_sec"] = round(
                                time.ticks_diff(time.ticks_ms(), started) / 1000, 2)
                            return averaged
                        progress["waiting_reasons"] = list(averaged_quality["reasons"])
                elif sample_quality is not None:
                    progress["phase"] = "waiting_fix"
                    progress["waiting_reasons"] = list(sample_quality["reasons"])
                    self._record_rejection(sample_quality["reasons"])
                    if marker != rejected_marker:
                        progress["rejected_samples"] += 1
                        rejected_marker = marker
                if quality_mode or len(samples) < sample_count:
                    await asyncio.sleep_ms(250)
                    self._check_generation(generation)
            # Cancel and restart can coincide with the deadline.
            self._check_generation(generation)
            if not quality_mode and len(samples) < sample_count:
                reasons = progress.get("waiting_reasons") or []
                detail = (": " + ", ".join(reasons)) if reasons else ""
                error = MeasurementRejected(
                    "Not enough valid GNSS samples were received%s." % detail, reasons)
                # Request-local final facts, never a reference to mutable progress.
                error.measurement_refusal = (
                    "timeout", progress["limit_sec"], accepted_total, sample_count,
                    tuple(self._last_rejected_reasons))
                raise error
            averaged = average_fixes(samples)
            averaged["accuracy_observation"]["duration_sec"] = round(
                time.ticks_diff(time.ticks_ms(), started) / 1000, 2)
            progress["phase"] = "complete"
            return averaged
        finally:
            self._finish(generation)

    def _wait_reasons(self, reasons):
        """Publish waiting reasons, replacing the list only when its content changes (D26)."""
        if self.progress["waiting_reasons"] != reasons:
            self.progress["waiting_reasons"] = list(reasons)

    def _accept_single(self, fix, quality, started):
        """The gate opened for a waiting single point: complete, with today's verdict (D41)."""
        clean = _public(fix)
        self._record_sample(clean, started, 1)
        self._record_progress([clean], 1)
        self.progress["phase"] = "complete"
        return dict(clean, _verdict=(_gate_current()[0], quality, "measurement"))

    def _accept_sample(self, fix, samples, sample_count, quality_mode, accepted_total, started):
        """Count one accepted sample of a waiting capture's method window.

        Returns the average once the method is done, else None. The average
        never carries a verdict: the storage call judges it again (D41)."""
        progress = self.progress
        progress["phase"] = "collecting"
        samples.append(_public(fix))
        if quality_mode and len(samples) > sample_count:
            samples.pop(0)
        self._record_sample(fix, started, sample_count)
        self._record_progress(samples, accepted_total)
        if not quality_mode and len(samples) < sample_count:
            return None
        if quality_mode:
            if len(samples) < sample_count:
                return None
            progress["phase"] = "checking_spread"
        averaged = average_fixes(samples)
        averaged.pop("_verdict", None)
        if quality_mode:
            verdict = quality_check(averaged)
            if not verdict["accepted"]:
                # A failed spread check is the last rejection of a waiting run.
                self._wait_reasons(verdict["reasons"])
                self._record_rejection(verdict["reasons"])
                return None
        averaged["accuracy_observation"]["duration_sec"] = round(
            time.ticks_diff(time.ticks_ms(), started) / 1000, 2)
        progress["phase"] = "complete"
        return averaged

    def _wait_timeout(self, phase, total, collected):
        """The timeout refusal of a waiting capture with its 6-tuple facts (D20, D21)."""
        progress = self.progress
        reasons = progress.get("waiting_reasons") or []
        detail = (": " + ", ".join(reasons)) if reasons else ""
        error = MeasurementRejected(
            "Not enough valid GNSS samples were received%s." % detail, reasons)
        error.measurement_refusal = (
            "timeout", progress["limit_sec"], collected, total,
            tuple(self._last_rejected_reasons or reasons), phase)
        return error

    async def _collect_wait(self, receiver, sample_count, quality_mode, generation, token,
                            wait_sec, guard):
        """A waiting capture (#128): wait up to wait_sec for the gate, then the method window.

        Every 250 ms pass runs, in this order: cancel, deadline, elapsed time,
        target guard, then the judgement of the current fix. The session stays
        active until release(); the finally only marks a failure of this run."""
        progress = self.progress
        t0 = token.t0 = time.ticks_ms()
        progress.update(active=True, collected=0,
                        total=None if quality_mode else sample_count,
                        mean_h_sigma_m=None, mean_v_sigma_m=None, mean_alt_m=None,
                        cancelled=False, waiting_reasons=[], rejected_samples=0,
                        mode="quality" if quality_mode else "fixed",
                        phase="waiting_fix", elapsed_sec=0, samples=[],
                        limit_sec=wait_sec, last_reject_reason=0)
        self._last_rejected_reasons = []
        self._sample_time_known = True
        single = sample_count == 1 and not quality_mode
        window_start = t0
        deadline = _ticks_add(t0, wait_sec * 1000)
        opened = False                  # the method window runs from t_open on
        samples, accepted_total = [], 0
        judged = accepted_marker = rejected_marker = None
        usable = True
        try:
            while True:
                self._check_generation(generation)
                now = time.ticks_ms()
                if time.ticks_diff(deadline, now) <= 0:
                    if opened:
                        raise self._wait_timeout("collecting", sample_count, len(samples))
                    raise self._wait_timeout("waiting_fix", sample_count, 0)
                # Floored tenths, only before the deadline: elapsed < limit (D9, D43).
                progress["elapsed_sec"] = (time.ticks_diff(now, window_start) // 100) / 10
                if guard is not None:
                    guard()
                fix = receiver.last_fix
                if opened and receiver.fix_is_stale(now):
                    raise self._stale_fix_error(receiver)      # the method window: as today
                if fix is None or receiver.fix_is_stale(now):
                    # Waiting tolerates stale and missing fixes (D18); the
                    # reasons are computed once per transition.
                    if usable:
                        usable = False
                        self._wait_reasons(quality_check(None)["reasons"])
                else:
                    usable = True
                    version = receiver.fix_version()
                    marker = sample_marker(fix)
                    # Judged once per fix version; an accepted marker never again (D41).
                    if version != judged and marker != accepted_marker:
                        judged = version
                        quality = quality_check(fix)
                        if quality["accepted"]:
                            accepted_marker = marker
                            rejected_marker = None
                            if not opened:
                                opened = True
                                token.t_open = now
                                if single:
                                    # A single point's row counts from admission.
                                    return self._accept_single(fix, quality, t0)
                                window_start = now
                                # One allowance per run: the method window opens once (D5, D6, D8).
                                limit = capture_limit(sample_count, quality_mode)
                                deadline = _ticks_add(now, limit * 1000)
                                progress["limit_sec"] = limit
                                progress["elapsed_sec"] = 0
                            accepted_total += 1
                            result = self._accept_sample(fix, samples, sample_count,
                                                         quality_mode, accepted_total,
                                                         window_start)
                            if result is not None:
                                return result
                        elif (quality["reasons"] == ["gst_required"] and
                              not fix.get("receiver_accuracy") and
                              receiver.gate_state()["pending_gst"]):
                            # Held for its GST: not yet judged, not a rejection (D19, D42).
                            if not progress["waiting_reasons"]:
                                progress["waiting_reasons"] = ["gst_required"]
                        else:
                            progress["phase"] = "waiting_fix"
                            self._wait_reasons(quality["reasons"])
                            self._record_rejection(quality["reasons"])
                            if marker != rejected_marker:
                                progress["rejected_samples"] += 1
                                rejected_marker = marker
                await asyncio.sleep_ms(250)
        finally:
            if (generation == self._generation and
                    progress.get("phase") not in ("complete", "cancelled")):
                progress["phase"] = "failed"


measurement_session = MeasurementSession()
