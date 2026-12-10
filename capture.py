# SPDX-License-Identifier: AGPL-3.0-only
"""One point capture (#128): its run, its result by storage stage and its field-log event.

A capture attempt is one authorised tracking POST of add_asset, add_vertex or
a survey start_line. Its run is the part after admission. The result follows
from the storage stage the run reached (the tracker's event_sequence grows
before anything is written), then from the type of the refusal. Building the
attempt and the event never raises; nothing here imports web.
"""
import time

from cfg import CONFIG
from measurement import (WAIT_SEC_MAX, CaptureTargetChanged, FixStale, MeasurementBusy,
                         MeasurementCancelled)
from tracking.guards import MeasurementRejected, StorageBusy, StorageReserveError


CAPTURE_ACTIONS = ("add_asset", "add_vertex", "start_line")
RESULTS = ("saved", "uncertain", "partial", "duplicate", "timeout", "refused", "cancelled",
           "stale", "busy", "capacity", "target", "unavailable", "invalid", "error")
MAX_REASONS = 13
_CAPACITY_MESSAGES = ("Tracking point limit reached.", "Line limit reached.")
_TARGET_MESSAGES = ("Select a project first.", "No line is currently recording.",
                    "Finish the active line first.")


class CaptureUncertain(OSError):
    """A waiting capture's storage call raised after storage entry: maybe stored (507)."""

    def __init__(self):
        super().__init__("Could not store tracking data.")


def wait_sec_value(supplied, action):
    """The wait_sec of one tracking POST (D1): 0 when absent, else 0 to 120.

    ValueError when present on another action than add_asset or add_vertex,
    or when not an integer (bool, float, string, null and containers) in range."""
    if "wait_sec" not in supplied:
        return 0
    if action not in ("add_asset", "add_vertex"):
        raise ValueError("wait_sec is only allowed with add_asset and add_vertex.")
    value = supplied["wait_sec"]
    if type(value) is not int or not 0 <= value <= WAIT_SEC_MAX:
        raise ValueError("wait_sec must be an integer from 0 to 120.")
    return value


def capture_method(samples):
    """(method, n) with collect()'s own expressions; (None, None) when samples cannot parse."""
    try:
        if samples == "quality":
            return "quality", int(CONFIG.get("measurement_quality_window_samples", 5))
        count = max(1, min(int(samples or 1), 30))
    except Exception:
        return None, None
    return ("single" if count == 1 else "fixed"), count


class CaptureRun:
    """The admitted part of one capture: stage, storage witness, ticks and frozen facts.

    stage is "measuring", "collected", "storing" (past the commit boundary)
    or "stored" (the storage call returned). facts is (phase, limit_sec,
    collected, rejected_samples, waited_ms) of exactly this run, or None."""

    def __init__(self, action, wait_sec, n, admitted):
        self.action = action
        self.wait_sec = wait_sec
        self.n = n
        self.stage = "measuring"
        self.token = None
        self.seq0 = None
        self.seq1 = None
        self.admitted = admitted
        self.measured_at = None
        self.commit_at = None
        self.stored_at = None
        self.facts = None

    def measured(self, now, progress, own_generation, started_generation, waited_ms=None):
        """collect() returned or raised: freeze the facts in this same turn (D44).

        A session that started another run since has no facts of this one."""
        self.measured_at = now
        if own_generation is not None and own_generation == started_generation:
            self.facts = (progress.get("phase"), progress.get("limit_sec"),
                          progress.get("collected"), progress.get("rejected_samples"),
                          waited_ms)
        if self.stage == "measuring":
            self.stage = "collected"

    def storing(self, seq0, now):
        """The commit boundary: the storage call starts with event_sequence seq0."""
        self.stage = "storing"
        self.seq0 = seq0
        self.commit_at = now

    def raised(self, seq1, now):
        """The storage call raised with event_sequence seq1."""
        self.seq1 = seq1
        self.stored_at = now

    def stored(self, now):
        """The storage call returned: saved, whatever a later step raises (D35 c)."""
        self.stage = "stored"
        self.stored_at = now

    def entered(self):
        """True when the raised storage call had begun an append (storage entry, D35)."""
        return self.seq0 is not None and self.seq1 is not None and self.seq1 != self.seq0


class CaptureAttempt:
    """One capture POST from its opening (D48) to its single event (D22).

    request_id is set only once _request_id accepted it; result is an
    explicit outcome without an exception (early refusals, duplicate)."""

    def __init__(self, action, supplied, started, stamps=None):
        self.action = action
        # ticks_ms when the attempt opened; run_ms counts from here.
        self.started = started
        # #41 D22: accept, handler start and tracking-route entry (None if unknown).
        self.accepted, self.handler, self.route = stamps if stamps else (None, None, None)
        self.request_id = None
        try:
            self.wait_sec = wait_sec_value(supplied, action)
        except Exception:
            self.wait_sec = None
        self.method, self.n = capture_method(supplied.get("samples", 1))
        self.run = None
        self.result = None
        self.error = None
        self.emitted = False

    def refuse(self, result):
        self.result = result


def open_capture_attempt(supplied, stamps=None):
    """The attempt of a parsed tracking POST body, None for anything but a capture.

    stamps: ticks_ms of (accept, handler start, tracking route entry), any of
    them None (#41 D22). Never raises: any failure means no attempt and no
    event (D49)."""
    try:
        if not isinstance(supplied, dict):
            return None
        action = supplied.get("action")
        if not isinstance(action, str) or action not in CAPTURE_ACTIONS:
            return None
        if action == "start_line" and supplied.get("recording_mode", "survey") == "route":
            return None
        return CaptureAttempt(action, supplied, time.ticks_ms(), stamps)
    except Exception:
        return None


def admit(attempt, now):
    """The run of an admitted attempt; n again with collect()'s expression, in its turn."""
    if attempt.method == "quality":
        attempt.n = capture_method("quality")[1]
    run = CaptureRun(attempt.action, attempt.wait_sec, attempt.n, now)
    attempt.run = run
    return run


def capture_result(subject, error):
    """The result (RESULTS) of a run or attempt that ended with error (None: no exception)."""
    attempt = subject if isinstance(subject, CaptureAttempt) else None
    run = attempt.run if attempt is not None else subject
    if attempt is not None and attempt.result is not None:
        return attempt.result
    if run is not None:
        if run.stage == "stored":
            return "saved"
        if run.stage == "storing" and run.entered():
            return "partial" if run.action == "start_line" else "uncertain"
    if error is None or not isinstance(error, Exception):
        # Task cancellation (a BaseException) or no decided outcome: nothing stored.
        return "error"
    if isinstance(error, MeasurementCancelled):
        return "cancelled"
    if isinstance(error, FixStale):
        return "stale"
    if isinstance(error, MeasurementBusy):
        return "busy"
    if isinstance(error, CaptureTargetChanged):
        return error.result
    if isinstance(error, StorageReserveError):
        return "capacity"
    if isinstance(error, MeasurementRejected):
        facts = getattr(error, "measurement_refusal", None)
        return "timeout" if facts and facts[0] == "timeout" else "refused"
    if isinstance(error, StorageBusy):
        return "unavailable"
    if isinstance(error, (ValueError, TypeError)):
        message = str(error)
        if message in _CAPACITY_MESSAGES:
            return "capacity"
        if message in _TARGET_MESSAGES:
            return "target"
        return "invalid"
    return "error"


def _call(owner, name, *args):
    """owner.name(*args), None when the method is missing or raises (test fakes, D23)."""
    try:
        method = getattr(owner, name, None)
        return method(*args) if method is not None else None
    except Exception:
        return None


def _since(later, earlier):
    if later is None or earlier is None:
        return None
    return time.ticks_diff(later, earlier)


def _reasons(result, error):
    if result == "timeout":
        facts = getattr(error, "measurement_refusal", None)
        reasons = list(facts[4]) if facts and len(facts) > 4 else []
        if not reasons:
            reasons = list(getattr(error, "reasons", ()) or ())
    elif result == "refused":
        reasons = list(getattr(error, "reasons", ()) or ())
    else:
        reasons = []
    return reasons[:MAX_REASONS]


def capture_event_data(attempt, receiver, tracker, now):
    """The data of the attempt's capture_attempt record (section 3); missing values are None."""
    run = attempt.run
    result = capture_result(attempt, attempt.error)
    facts = run.facts if run is not None and run.facts is not None else (None,) * 5
    fix = getattr(receiver, "last_fix", None)
    if not isinstance(fix, dict):
        fix = {}
    gst = fix.get("receiver_accuracy")
    sigma = gst.get("horizontal_sigma_m") if isinstance(gst, dict) else None
    streaks = _call(receiver, "quality_streaks")
    line = _call(tracker, "active_line")
    return {
        "action": attempt.action, "result": result, "method": attempt.method,
        "n": run.n if run is not None else attempt.n, "wait_sec": attempt.wait_sec,
        "request_id": attempt.request_id, "phase": facts[0], "limit_sec": facts[1],
        "collected": facts[2], "rejected": facts[3], "waited_ms": facts[4],
        "measure_ms": _since(run.measured_at, run.admitted) if run is not None else None,
        "prepare_ms": _since(run.commit_at, run.measured_at) if run is not None else None,
        "storage_ms": _since(run.stored_at, run.commit_at) if run is not None else None,
        "run_ms": time.ticks_diff(now, attempt.started),
        # #41 D22: contiguous intervals before admission; None without a stamp.
        "accept_wait_ms": _since(attempt.handler, attempt.accepted),
        "request_read_ms": _since(attempt.route, attempt.handler),
        "dispatch_ms": _since(attempt.started, attempt.route),
        "admit_ms": _since(run.admitted, attempt.started) if run is not None else None,
        "reasons": _reasons(result, attempt.error),
        "fix_quality": fix.get("qual"), "fix_age_ms": _call(receiver, "fix_age_ms"),
        "correction_age_sec": fix.get("correction_age_sec"),
        "gst_h": round(sigma, 3) if type(sigma) in (int, float) else None,
        "gate_open": streaks.get("gate_accepted") if isinstance(streaks, dict) else None,
        "line": line.get("state") if isinstance(line, dict) else None}


_FEATURE_KEYS = ("inventory_epoch", "kind", "feature_id", "index", "record_order")


def _identity(candidate):
    return dict((key, candidate.get(key)) for key in _FEATURE_KEYS)


def feature_of(tracker):
    """The undo identity F of the current undo candidate, best-effort: None on any failure."""
    try:
        candidate = tracker.undo_candidate()
        return _identity(candidate) if candidate else None
    except Exception:
        return None


def duplicate_feature(tracker, action, request_id):
    """F when request_id tags the current undo candidate of the action's kind (D50), else None.

    Stateless: it reports only what the device sees now. It reads the
    candidate once; an undo, another capture or a restart ends the match."""
    kind = {"add_asset": "asset", "add_vertex": "vertex"}.get(action)
    if kind is None or request_id is None:
        return None
    candidate = tracker.undo_candidate()
    if (not candidate or candidate.get("kind") != kind or
            candidate.get("request_id") != request_id):
        return None
    return _identity(candidate)


def admission_guard(tracker, action, object_type):
    """The admission precheck of a waiting capture (D17), then its target guard (D40)."""
    return target_guard(tracker, tracker.capture_target(action, object_type))


def target_guard(tracker, snapshot):
    """The per-pass target check of a waiting capture (D16, D40).

    While nothing changed it compares two integers; otherwise it raises
    CaptureTargetChanged with the tracker's classification."""
    project_generation, line_generation = snapshot[3], snapshot[4]
    vertex = snapshot[0] == "add_vertex"

    def guard():
        if (tracker.project_generation != project_generation or
                (vertex and tracker.line_generation != line_generation)):
            failure = tracker.capture_target_error(snapshot)
            if failure is not None:
                raise CaptureTargetChanged(failure[1], failure[0])
    return guard
