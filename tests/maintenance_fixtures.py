# SPDX-License-Identifier: AGPL-3.0-only
"""Store-reload invariants for survey maintenance; no test discovery.

After every maintenance step (a compaction, a deferred rewrite, a back-off) a
fresh tracker must load the same files, see the same survey, and accept every
checkpoint candidate the load could select (#41, rc10 device incident: a
rewrite without a fresh checkpoint left the point store behind the only
checkpoint and made the store unloadable).
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import builtins
import contextlib
import errno
import os
import shutil
import tempfile
from unittest import mock

import pointstore
import state
import tracking
from powercut import Injector, _Writer
from restore_power_cut_fixtures import SEGMENT_BYTES, fix, survey


def _clean(value):
    """A backup without cached summaries (rebuilt lazily, not survey content)."""
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items() if key != "_summary"}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


def survey_of(tracker):
    return _clean(tracker.backup())


def compaction_survey(t):
    # A journal rest after a checkpoint; the undo and the deleted project
    # leave points that the point-store rewrite drops.
    survey(t, "Old", (6, 4), 2, 3)
    t.add_asset("tree", "late", "", fix(150, 9))
    t.set_line_state("finish")
    second = t.create_project("Second")["id"]
    t.start_line("S", .2)
    for index in range(4): t.add_vertex(fix(300 + index, 5))
    t.undo_last(); t.undo_last()
    t.add_vertex(fix(310, 5))
    t.set_line_state("finish")
    gone = t.create_project("Gone")["id"]
    t.start_line("G", .2)
    for index in range(3): t.add_vertex(fix(400 + index, 6))
    t.set_line_state("finish")
    t.select_project(second)
    t.delete_project(gone)


def rc10_survey(t):
    """The rc10 device state: checkpoint C lists Keep and Gone; the journal after
    C deletes Gone, whose line sits alone in its own point segments."""
    keep = t.create_project("Keep")["id"]
    t.start_line("K", .2)
    for index in range(5): t.add_vertex(fix(500 + index, 3))
    t.set_line_state("finish")
    t._sequence = 700
    gone = t.create_project("Gone")["id"]
    t.start_line("G", .2)
    for index in range(8): t.add_vertex(fix(600 + index, 4))
    t.set_line_state("finish")
    t.compact()
    gone_segments = [n for n in t.point_store.segments
                     if len(t.point_store.segment_lines.get(n, ())) == 1 and
                     t._project(gone)["lines"][0]["id"] in t.point_store.segment_lines[n]]
    assert len(gone_segments) >= 2, gone_segments
    t.select_project(keep)
    t.delete_project(gone)


def incident_state(t):
    """The device store of 2026-11-11: the point store is behind its only checkpoint.

    rc10_survey under the 600-byte point-segment patch, then the rc10
    rewrite-only step: the point store drops the line of the deleted project
    while checkpoint C still counts its points. Returns the pre-incident image
    ({name: bytes} of the store folder, point manifest included); a repair
    puts the dropped segments and that manifest back.
    """
    with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", SEGMENT_BYTES):
        rc10_survey(t)
        t._sync_journal(close=False); t.point_store.sync()
        before = file_snapshot(_folder(t.path))
        t.point_store.rewrite([line["id"] for project in t.projects
                               for line in project["lines"]])
    return before


def _folder(path):
    return os.path.dirname(path)


def _fs_open():
    # Through the tracker's bindings: also on a mounted lfs_image.Volume.
    return getattr(tracking.journal, "open", builtins.open)


def file_snapshot(folder):
    """{relative name: bytes} of every file below folder, read through the tracker's os."""
    fs, result = tracking.journal.os, {}

    def walk(directory, prefix):
        for name in sorted(fs.listdir(directory or ".")):
            full = directory + "/" + name if directory else name
            if fs.stat(full)[0] & 0x4000:
                walk(full, prefix + name + "/")
                continue
            with _fs_open()(full, "rb") as source:
                result[prefix + name] = source.read()
    walk(folder, "")
    return result


class FaultyOs:
    """OSError on the chosen file-system calls of the tracking package (#138 §7, B6).

    Each fault is (call, match, times): call is "listdir", "stat", "open" or
    "read" (read, readline and row iteration of a file opened for reading);
    match is a path suffix or a callable(path); times is how many matching
    calls raise, None for every one. Every other call goes to the os and open
    the tracking package had when the injector was entered, so a mutation
    trace or a LittleFS Volume below it stays in effect. raised lists
    (call, path) for every injected error, in order."""

    def __init__(self, *faults, error=errno.EIO):
        self.faults = [[call, match, times] for call, match, times in faults]
        self.error, self.raised = error, []

    def check(self, call, path):
        for fault in self.faults:
            kind, match, times = fault
            if kind != call or times == 0:
                continue
            if not (match(path) if callable(match) else str(path).endswith(match)):
                continue
            if times is not None:
                fault[2] = times - 1
            self.raised.append((call, path))
            raise OSError(self.error, "injected %s error" % call, path)

    def _reads(self, path):
        return any(kind == "read" and times != 0 and
                   (match(path) if callable(match) else str(path).endswith(match))
                   for kind, match, times in self.faults)

    def open(self, path, mode="r", *args, **kwargs):
        self.check("open", path)
        handle = self._open(path, mode, *args, **kwargs)
        if any(flag in mode for flag in "wa+") or not self._reads(path):
            return handle
        return _FaultyReader(self, handle, path)

    def __enter__(self):
        self._os = _FaultyOsModule(self, tracking.journal.os)
        self._open = _fs_open()
        self._active = [support.patch_module_global("tracking", "os", self._os),
                        support.patch_module_global("tracking", "open", self.open,
                                                    create=True)]
        for patch in self._active: patch.start()
        return self

    def __exit__(self, *args):
        for patch in reversed(self._active): patch.stop()


class _FaultyOsModule:
    def __init__(self, faults, real):
        self._faults, self._real = faults, real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def listdir(self, path="."):
        self._faults.check("listdir", path); return self._real.listdir(path)

    def ilistdir(self, path="."):
        # A listing fault holds for the lazy listing as well.
        self._faults.check("listdir", path); return self._real.ilistdir(path)

    def stat(self, path):
        self._faults.check("stat", path); return self._real.stat(path)


class _FaultyReader:
    def __init__(self, faults, handle, path):
        self._faults, self._handle, self._path = faults, handle, path

    def read(self, *args):
        self._faults.check("read", self._path); return self._handle.read(*args)

    def readline(self, *args):
        self._faults.check("read", self._path); return self._handle.readline(*args)

    def __iter__(self): return self

    def __next__(self):
        self._faults.check("read", self._path)
        return next(iter(self._handle))

    def __enter__(self): return self

    def __exit__(self, *args): self._handle.close()

    def __getattr__(self, name): return getattr(self._handle, name)


def called_from(*names):
    """A FaultyOs match: true while a function of one of these names is on the stack."""
    import sys

    def match(_path):
        frame = sys._getframe(1)
        while frame is not None:
            if frame.f_code.co_name in names:
                return True
            frame = frame.f_back
        return False
    return match


def listed_by(name):
    """A FaultyOs listdir match: the journal listing (_segment_files) that function name makes."""
    import sys

    def match(_path):
        frame = sys._getframe(1)
        while frame is not None and frame.f_code.co_name != "_segment_files":
            frame = frame.f_back
        return bool(frame and frame.f_back and frame.f_back.f_code.co_name == name)
    return match


def mutation_trace(folder):
    """An Injector that never cuts and logs every mutating call in order (#138 D3).

    log entries: (kind, path) or ("rename", source, target); see powercut."""
    return Injector(folder, log=[])


def checkpoint_candidate_problems(path, require_candidate=True):
    """Every checkpoint file the load could select that fails validation, as text.

    path is the tracker path inside an isolated copy of the store (or on a
    mounted lfs_image.Volume). A candidate that cannot be read (an OSError
    other than ENOENT) is a problem: the load stops on it instead of trying
    the next one. Unparseable or footerless candidates are skipped, as the
    load skips them; a later staging name (.staged, B5) is never a candidate.
    With require_candidate, a store without any candidate is a problem."""
    problems, found = [], False
    probe = tracking.Tracker(path, autoload=False, point_store_autoload=False)
    try:
        probe.point_store.load()
        history = probe._read_journal_history()
        for candidate_path in (probe.checkpoint_path, probe.checkpoint_path + ".tmp",
                               probe.checkpoint_path + ".previous"):
            name = os.path.basename(candidate_path)
            try:
                # Through the tracker's os binding: also on a LittleFS test volume.
                tracking.journal.os.stat(candidate_path)
            except OSError as error:
                if error.args and error.args[0] == 2:
                    continue
                problems.append("%s: unreadable (%s)" % (name, error)); continue
            found = True
            candidate = tracking.Tracker(path, autoload=False, point_store_autoload=False)
            candidate.point_store = probe.point_store
            try:
                loaded = candidate._read_checkpoint(candidate_path, False)
            except OSError as error:
                problems.append("%s: unreadable (%s)" % (name, error)); continue
            except (ValueError, TypeError, AttributeError):
                continue                       # unparseable: the load skips it
            if loaded is None:
                continue
            if (history and not history["complete"] and
                    int(loaded[0].get("order", 0)) < int(history["order"])):
                continue                       # excluded by the journal fence
            try:
                candidate._validate_checkpoint(*loaded)
            except OSError as error:
                problems.append("%s: unreadable (%s)" % (name, error))
            except (ValueError, TypeError, AttributeError) as error:
                problems.append("%s: %s" % (name, error))
    finally:
        probe.point_store.close()
    if require_candidate and not found and not problems:
        problems.append("no checkpoint candidate")
    return problems


def copy_store(case, tracker):
    """A copy of the store folder as it is on disk; returns the copy's folder.

    The tracker under test is never synced first: data it still buffers is
    not in the copy, like an unsynced LittleFS file after a reset (#138 §7)."""
    copy = tempfile.mkdtemp(prefix="esp-rtk-reload-")
    case.addCleanup(shutil.rmtree, copy, True)
    shutil.copytree(_folder(tracker.path), copy, dirs_exist_ok=True)
    return copy


def assert_store_reloads(case, tracker, expected, boots=2):
    """Real reloads of a copy of the files see the expected inventory.

    expected is the survey (survey_of) the test states; every checkpoint
    candidate of the copy must also be usable (a journal-only store has none:
    the reload itself proves it). Each boot after the first loads the files
    the previous boot left and must see the same survey."""
    copy = copy_store(case, tracker)
    path = os.path.join(copy, os.path.basename(tracker.path))
    case.assertEqual(checkpoint_candidate_problems(path, require_candidate=False), [])
    for boot in range(boots):
        fresh = tracking.Tracker(path)
        try:
            case.assertEqual(survey_of(fresh), expected, "boot %d" % (boot + 1))
        finally:
            fresh.point_store.close(); fresh._sync_journal(True)


# The enumerated recovery prefix of a boot (#138 §5.1, D3 S2) by traced call.
RECOVERY_PREFIX = {
    "a": "restore self-rename probe", "bc": "restore staging discard or roll-forward",
    "d": "reactivation recovery", "e": "point manifest promotion or recovery marker",
    "f": "index candidate promotion or discard", "g": "checkpoint candidate promotion",
    "h": "replay appends and tombstones", "j": "virgin fence", "k": "legacy checkpoint copy"}


def recovery_prefix_class(path, entry):
    """The recovery-prefix letter of one traced mutating call of the store at path, or None."""
    kind, target = entry[0], os.path.basename(entry[1])
    base = os.path.basename(path)
    if kind == "rename" and entry[1] == entry[2] and target == base + ".journal-history.json":
        return "a"
    if ".restore" in target:
        return "bc"
    if target.startswith(base + ".reactivate"):
        return "d"
    if target.startswith(base + ".points-v1.jsonl"):
        return "h" if target.endswith(".pjs") else "e"
    if target.startswith(base + ".index.json"):
        return "f"
    if target.startswith(base + ".checkpoint.json.v4"):
        return "k"
    if target.startswith(base + ".checkpoint.json") and kind == "rename":
        return "g"
    if target.startswith(base + ".journal-history.json"):
        return "j"
    return None


def require_littlefs(case):
    """A block-level proof never skips silently (#138 §7, D16).

    Without littlefs-python it fails, except in a frontend lane outside CI,
    the same rule as test_littlefs_preflight."""
    try:
        import littlefs  # noqa: F401
    except ImportError:
        if os.environ.get("ESP_RTK_LANE") == "1" and not os.environ.get("CI"):
            case.skipTest("ESP_RTK_LANE=1: frontend lane without the LittleFS proofs")
        case.fail("littlefs-python is not importable: the block-level proof cannot run.")


class _RaiseMarks:
    """The mark (a callable's value) at which each exception was first raised (settrace)."""

    def __init__(self, mark):
        self.mark, self.seen = mark, {}

    def __enter__(self):
        import sys
        self._previous = sys.gettrace()
        sys.settrace(self._call)
        return self

    def __exit__(self, *args):
        import sys
        sys.settrace(self._previous)

    def _call(self, frame, event, arg):
        return self._line

    def _line(self, frame, event, arg):
        if event == "exception" and id(arg[1]) not in self.seen:
            self.seen[id(arg[1])] = (arg[1], self.mark())
        return self._line

    def detected(self, error):
        """The mark at the first raise of error or of an exception it was raised from."""
        marks = []
        while error is not None:
            known = self.seen.get(id(error))
            if known and known[0] is error:
                marks.append(known[1])
            error = error.__context__
        return min(marks) if marks else None


def failing_boot(path, *patches, mark=None):
    """One boot of the store at path through main.tracking_startup_task, traced.

    Returns {"state": tracking_startup, "error": the load's exception,
    "trace": every mutating call in order (powercut log; on a LittleFS
    Volume pass mark and patch nothing), "detected": the mark (trace length
    by default) when the failure was first raised, "end": the mark when the
    task returned, the tracker still referenced as main.py keeps it,
    "finalised": the calls made when the tracker was then dropped and
    collected (on the device only a soft reset finalises it, P8),
    "collected": whether it was, "files_at_end" and "files_collected": the
    names and bytes before and after that collection (host stores only)}. The task beats once in its error state,
    then the shutdown event ends it."""
    import gc
    import weakref
    from support import main
    from state import app
    trace = None if mark is not None else mutation_trace(_folder(path) or ".")
    mark = mark or (lambda: len(trace.log))
    tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
    stop, failure, held = asyncio.Event(), [], [tracker.initialize_async]

    async def recording(*args, **kwargs):
        try:
            return await held[0](*args, **kwargs)
        except Exception as error:
            failure.append(error)
            raise

    def beat(name):
        if app.stats["tracking_startup"].get("state") == "error":
            stop.set()
    with contextlib.ExitStack() as outer:
        if trace is not None: outer.enter_context(trace)
        marks = outer.enter_context(_RaiseMarks(mark))
        with contextlib.ExitStack() as stack:
            for patch in (mock.patch.object(main, "tracker", tracker),
                          mock.patch.object(main, "shutdown_event", stop),
                          mock.patch.object(main, "log"), mock.patch.object(app, "beat", beat),
                          mock.patch.object(tracker, "initialize_async", recording),
                          # A load that unexpectedly succeeds ends instead of serving.
                          mock.patch.object(tracker, "run_worker", mock.AsyncMock()),
                          mock.patch("uasyncio.sleep", lambda seconds: asyncio.sleep(0))
                          ) + patches:
                stack.enter_context(patch)
            asyncio.run(main.tracking_startup_task())
        error = failure[0] if failure else None
        detected, end = marks.detected(error), mark()
        marks.seen.clear()
        # Release every reference, then collect inside the trace: what a
        # finaliser of the failed tracker would write.
        cause = error
        while cause is not None:
            cause.__traceback__ = None; cause = cause.__context__
        at_end = file_snapshot(_folder(path)) if trace is not None else None
        # CPython's buffered files have their own finalizers. Keep those files
        # alive through collection so the trace sees the firmware owners flush
        # and close them, regardless of the host collector's finalizer order.
        host_files = [writer._handle for writer in (tracker._journal_writer, tracker.point_store._writer)
                      if isinstance(writer, _Writer)]
        alive = weakref.ref(tracker)
        del tracker, held[:], failure[:]
        gc.collect()
        finalised = trace.log[end:] if trace is not None else mark() - end
        collected = file_snapshot(_folder(path)) if trace is not None else None
        del host_files
    return {"state": dict(app.stats["tracking_startup"]), "error": error,
            "trace": trace.log[:end] if trace is not None else None, "detected": detected,
            "end": end, "finalised": finalised, "collected": alive() is None,
            "files_at_end": at_end, "files_collected": collected}


def assert_load_fails_cleanly(case, path, cause, allowed_prefix, boots=2, repair=None,
                              expected=None, patches=()):
    """#138 D3 for the host store at path: S1, S2 and S3, then an optional repair.

    S1: no mutating call after the failure was first raised. S2: the names
    and bytes are unchanged and every traced call is in allowed_prefix
    (letters of RECOVERY_PREFIX). S3: every boot reports the same cause and
    message and makes the same calls. repair(folder) then puts files back;
    the next boot must load the expected survey. patches (such as a FaultyOs)
    are entered for every failing boot, not for the repaired one. Returns
    the boots."""
    folder = _folder(path)
    before = file_snapshot(folder)
    results = []
    for boot in range(boots):
        label = "boot %d" % (boot + 1)
        result = failing_boot(path, *patches)
        state = result["state"]
        case.assertEqual((state.get("state"), state.get("code"), state.get("cause")),
                         ("error", "survey_recovery_failed", cause), label)
        case.assertIsNotNone(result["detected"], label)
        case.assertEqual(result["trace"][result["detected"]:], [], label + ": S1")
        case.assertTrue(result["collected"], label + ": the tracker was finalised in the trace")
        case.assertEqual(result["finalised"], [], label + ": S1 finalisers")
        case.assertEqual(result["files_collected"], result["files_at_end"],
                         label + ": S1 bytes after finalisation")
        classes = [recovery_prefix_class(path, entry) for entry in result["trace"]]
        case.assertEqual([entry for entry, letter in zip(result["trace"], classes)
                          if letter not in allowed_prefix], [], label + ": S2 calls")
        case.assertEqual(file_snapshot(folder), before, label + ": S2 names and bytes")
        if results:
            case.assertEqual((state, result["trace"]),
                             (results[0]["state"], results[0]["trace"]), label + ": S3")
        results.append(result)
    if repair is not None:
        repair(folder)
        fresh = tracking.Tracker(path)
        try:
            case.assertEqual(survey_of(fresh), expected)
        finally:
            fresh.point_store.close(); fresh._sync_journal(True)
    return results


MICROPYTHON = os.environ.get("ESP_RTK_MICROPYTHON", "")


def micropython_binary():
    """Require the native runtime for the storage and identifier contracts."""
    import subprocess

    supplied = os.environ.get("ESP_RTK_MICROPYTHON")
    if not supplied:
        raise AssertionError("ESP_RTK_MICROPYTHON must name the MicroPython 1.28.0 Unix executable")
    binary = os.path.abspath(supplied)
    if not os.path.isfile(binary) or not os.access(binary, os.X_OK):
        raise AssertionError("ESP_RTK_MICROPYTHON must point to an executable file")
    probe = "import sys; print(sys.implementation.name, *sys.implementation.version[:3])"
    try:
        version = subprocess.run([binary, "-c", probe], capture_output=True, text=True,
                                 check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise AssertionError("ESP_RTK_MICROPYTHON could not run its version probe") from error
    if version != "micropython 1 28 0":
        raise AssertionError("ESP_RTK_MICROPYTHON must be MicroPython 1.28.0")
    return binary

# Row outcomes of rc12's journal replay (batch 6a keeps it exactly, R-64).
AUDIT_ROWS = ("replay", "conversion_skip", "quarantine", "skip_unknown_schema", "unsupported",
              "undecodable", "unterminated_parseable", "unterminated_unparseable", "not_judged")

# Runs under the native MicroPython 1.28 unix port: the device's json parser
# (stops at NUL, takes no BOM) and its strict UTF-8 decode. A decoded binary
# row is the row the text reader gives (NativeMicroPythonTests in
# test_load_cooperative), so this matches the replay's text reads.
_NATIVE_ROWS = r"""
import json, sys


class _Cfg:
    CONFIG = {}; CONFIG_WARNINGS = {}; DEFAULT_CONFIG = {}

    @staticmethod
    def log(*args, **kwargs): pass


class _App:
    stats = {}


class _State:
    app = _App


# The firmware's own legacy conversion, without its board modules.
sys.modules["cfg"], sys.modules["state"] = _Cfg, _State
sys.path.insert(0, sys.argv[2])
from tracking.validation import _upgrade_event
with open(sys.argv[1]) as source: job = json.loads(source.read())
checkpoint_segment, offset = job["checkpoint"]
result = []
for path, number in job["segments"]:
    counts = {}
    for key in job["outcomes"]: counts[key] = 0
    with open(path, "rb") as source: data = source.read()
    start = 0
    if checkpoint_segment and number < checkpoint_segment:
        start = len(data)                         # never read
        counts["not_judged"] = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
    elif number == checkpoint_segment and offset > 0:
        # rc12 seeks to the offset: an offset inside a row exposes its suffix.
        start = min(offset, len(data))
        counts["not_judged"] = data[:start].count(b"\n") + (
            0 if start == 0 or data[start - 1:start] == b"\n" else 1)
    while start < len(data):
        end = data.find(b"\n", start)
        end = len(data) if end < 0 else end + 1
        row, start = data[start:end], end
        terminated = row.endswith(b"\n")
        try: text = row.decode("utf-8")
        except UnicodeError:
            counts["undecodable"] += 1; continue
        try: event = json.loads(text)
        except ValueError:
            counts["quarantine"] += 1
            if not terminated: counts["unterminated_unparseable"] += 1
            continue
        if isinstance(event, dict) and (event.get("schema_version") in (1, 2, 3) or
                                        event.get("event") == "snapshot"):
            counts["unsupported"] += 1; continue
        if not isinstance(event, dict):
            counts["quarantine"] += 1; continue
        if event.get("schema_version") not in (4, 5):
            counts["skip_unknown_schema"] += 1; continue
        try:
            int(event.get("order", 0))
            upgraded = _upgrade_event(event)
        except (ValueError, TypeError, AttributeError):
            counts["quarantine"] += 1; continue
        counts["replay" if upgraded is not None else "conversion_skip"] += 1
        if not terminated: counts["unterminated_parseable"] += 1
    result.append(counts)
print(json.dumps(result))
"""


NATIVE_DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "native_store_driver.py")


def native_store(scenario, arg=None, repo=None, timeout=900):
    """The JSON result of one native_store_driver scenario in the MicroPython 1.28 binary.

    A missing binary fails the caller (#138 write fence: never a skip). The
    process runs in a fresh empty folder, never the caller's working directory;
    repo selects the firmware tree (default: this repository)."""
    import json
    import subprocess
    binary = micropython_binary()
    extmod = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(binary)), "..", "..", "..", "extmod"))
    root = repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-store-")
    try:
        out, work = os.path.join(folder, "out.json"), os.path.join(folder, "cwd")
        os.mkdir(work)
        command = [binary, "-X", "heapsize=256M", NATIVE_DRIVER, root, extmod,
                   scenario, out] + ([str(arg)] if arg is not None else [])
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                cwd=work)
        if result.returncode != 0:
            raise AssertionError("native %s failed: %s%s" % (
                scenario, result.stdout[-1000:], result.stderr[-3000:]))
        with open(out) as source: return json.load(source)
    finally:
        shutil.rmtree(folder, True)


def native_rows(segments, position, binary=MICROPYTHON):
    """Per segment the rc12 replay outcome counts, parsed by native MicroPython; None if absent."""
    import json
    import subprocess
    if not os.path.exists(binary):
        return None
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-audit-")
    try:
        script, job = os.path.join(folder, "rows.py"), os.path.join(folder, "job.json")
        with open(script, "w") as target:
            target.write(_NATIVE_ROWS)
        with open(job, "w") as target:
            json.dump({"segments": segments, "checkpoint": list(position),
                       "outcomes": AUDIT_ROWS}, target)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        # In its own empty folder: never the caller's working directory (R-74).
        output = subprocess.run([binary, script, job, root], capture_output=True, text=True,
                                timeout=300, check=True, cwd=folder).stdout
        return json.loads(output)
    finally:
        shutil.rmtree(folder, True)


def journal_audit(folder, name="tracking", binary=MICROPYTHON):
    """Read-only journal audit of a store backup with rc12 replay semantics (#138 §9, G5).

    folder holds the store files name.* (a device backup: "tracking"); it is
    never written. A copy is loaded once with this firmware, under the
    MicroPython runtime of the equality suites, for the load's
    state and cause and the checkpoint position it used; the copy's names
    before and after that load are compared (index, history fence and the
    other recovery effects are reported as permitted, a journal segment
    change is the quarantine). Every journal row is classified as rc12's
    replay treats it, parsed by native MicroPython (native_rows) from the
    checkpoint offset on, as rc12 seeks there: replayed, left out by the
    legacy conversion, quarantined (unparseable, not an object, or a
    conversion that raises; whether an event's handler would raise is NOT
    evaluated), skipped (unknown or missing schema), unsupported private
    format or undecodable (both fail the load), unterminated last rows
    (parseable: replayed; unparseable: quarantined) and bytes before the
    checkpoint offset (not judged). "reasons" names why the store is not
    healthy: rows not evaluated (no native MicroPython), read errors,
    oversize segments the load needs, rows the load would quarantine or that
    fail it, and, independent of the counts, a failed load of the copy or any
    journal change that load made. name must be a plain file name. Counts,
    flags and causes only: no file content, names, coordinates or user text."""
    if (not isinstance(name, str) or not name or name in (".", "..") or "/" in name or
            "\\" in name or os.path.isabs(name) or os.path.basename(name) != name):
        raise ValueError("The store name must be a plain file name, such as tracking.")
    copy = tempfile.mkdtemp(prefix="esp-rtk-journal-audit-")
    try:
        subject = os.path.join(copy, name)
        if os.path.dirname(os.path.realpath(subject)) != os.path.realpath(copy):
            raise ValueError("The store name leaves the audit copy.")
        for entry in os.listdir(folder):
            source = os.path.join(folder, entry)
            if entry.startswith(name + ".") and os.path.isfile(source):
                # The input is only read; the tracker sees the copy alone.
                with open(source, "rb") as reader, open(os.path.join(copy, entry), "wb") as writer:
                    shutil.copyfileobj(reader, writer)
        before = _listing(copy)
        # The device's parser and text reads (NUL ends a row's JSON, no CRLF
        # translation), as NativeMicroPythonTests prove them.
        from load_equality_fixtures import micropython_runtime
        tracker = tracking.Tracker(subject, autoload=False, point_store_autoload=False)
        try:
            with micropython_runtime():
                tracker.initialize()
            load = {"state": "ready", "cause": None}
        except Exception as error:               # the audit reports, never raises
            load = {"state": "error", "cause": tracker.load_cause(error)}
        finally:
            try: tracker.point_store.close(); tracker._sync_journal(True)
            except Exception: pass
        after = _listing(copy)
        position = (tracker._checkpoint_segment, tracker._checkpoint_offset)
    finally:
        shutil.rmtree(copy, True)
    prefix, segments, read_errors = name + ".segment-", [], 0
    for entry in sorted(os.listdir(folder)):
        if not (entry.startswith(prefix) and entry.endswith(".jsonl")):
            continue
        try: number = int(entry[len(prefix):-6])
        except ValueError: continue
        path = os.path.join(folder, entry)
        try:
            with open(path, "rb") as source: size = len(source.read())
        except OSError:
            read_errors += 1; continue
        needed = not (position[0] and number < position[0])
        segments.append({"number": number, "bytes": size, "path": path,
                         "oversize": needed and size > tracking.journal.SEGMENT_HARD_LIMIT_BYTES})
    counts = native_rows([[segment["path"], segment["number"]] for segment in segments],
                         position, binary)
    totals = dict((key, 0) for key in AUDIT_ROWS)
    for index, segment in enumerate(segments):
        del segment["path"]
        segment["rows"] = counts[index] if counts is not None else None
        for key, value in (segment["rows"] or {}).items():
            totals[key] += value
    leftovers = {"corrupt": 0, "oversize": 0}
    for entry in os.listdir(folder):
        for suffix in leftovers:
            if entry.startswith(prefix) and entry.endswith(".jsonl." + suffix):
                leftovers[suffix] += 1
    effects = {"permitted": 0, "journal": 0}
    for key in set(before) | set(after):
        if before.get(key) != after.get(key):
            effects["journal" if ".segment-" in key else "permitted"] += 1
    oversize = sum(1 for segment in segments if segment["oversize"])
    # The rows explain; the observed load of the copy decides (R-66).
    reasons = [reason for reason, failed in (
        ("native_unavailable", counts is None), ("read_error", read_errors),
        ("oversize", oversize), ("quarantine", totals["quarantine"]),
        ("rows_fail_the_load", totals["undecodable"] or totals["unsupported"]),
        ("load_failed", load["state"] != "ready"),
        ("journal_mutation", effects["journal"])) if failed]
    return {"segments": segments, "totals": totals if counts is not None else None,
            "native": counts is not None, "read_errors": read_errors,
            "oversize_segments": oversize, "leftovers": leftovers, "load": load,
            "checkpoint_segment": position[0], "checkpoint_offset": position[1],
            "files_before": len(before), "files_after": len(after),
            "load_effects": effects, "apply_errors_evaluated": False,
            "reasons": reasons, "healthy": not reasons}


def _listing(folder):
    """{name: (size, sha256)} of the files in folder."""
    import hashlib
    result = {}
    for entry in os.listdir(folder):
        full = os.path.join(folder, entry)
        if os.path.isfile(full):
            with open(full, "rb") as source:
                result[entry] = (os.path.getsize(full), hashlib.sha256(source.read()).hexdigest())
    return result


class LoopYieldProbe:
    """The work between two event-loop yields: rows, bytes and virtual milliseconds.

    A gap ends at every uasyncio.sleep_ms. Rows are the JSON texts that the
    tracking package and the point store decode (their ujson.loads); bytes
    are those texts plus every binary read (digests). The virtual clock
    prices a row at RECORD_MS (pointstore.SCAN_BATCH_RECORDS: eight records
    take 21.5 ms median on the device) and a KiB of binary reads at KIB_MS
    (an assumption), and adds every sleep. gaps holds [rows, bytes, ms] per
    gap with work, plus the set of phases (enter/leave) active at any time
    during it. A phase's gaps are complete: all the work between the two
    yields, whichever code did it. base_open is the open() the probe wraps
    (a Volume's)."""
    RECORD_MS = 21.5 / 8
    KIB_MS = 1.0

    def __init__(self, base_open=None):
        import json
        self._json, self._base_open = json, base_open or builtins.open
        self.gaps, self.current = [], [0, 0, 0.0, set()]
        self.now = self.work_ms = 0.0
        self.sleeps = self.slept_ms = 0
        self.phases = set()

    def enter(self, name):
        self.phases.add(name); self.current[3].add(name)

    def leave(self, name):
        self.phases.discard(name)

    def phase_gaps(self, name):
        """The complete gaps [rows, bytes, ms, phases] during which phase name ran."""
        return [gap for gap in self.gaps if name in gap[3]]

    @property
    def max_records(self):
        return max([gap[0] for gap in self.gaps] or [0])

    @property
    def max_bytes(self):
        return max([gap[1] for gap in self.gaps] or [0])

    @property
    def max_ms(self):
        return max([gap[2] for gap in self.gaps] or [0])

    def _work(self, rows, size, ms):
        current = self.current
        current[0] += rows; current[1] += size; current[2] += ms
        self.now += ms; self.work_ms += ms

    def _end_gap(self):
        if self.current[0] or self.current[1]:
            self.gaps.append(self.current)
        self.current = [0, 0, 0.0, set(self.phases)]

    def loads(self, text):
        size = len(text.encode("utf-8") if isinstance(text, str) else text)
        self._work(1, size, self.RECORD_MS)
        return self._json.loads(text)

    def open(self, path, mode="r", *args, **kwargs):
        handle = self._base_open(path, mode, *args, **kwargs)
        return _CountedReader(self, handle) if mode in ("rb", "br") else handle

    async def sleep_ms(self, ms):
        self._end_gap()
        self.sleeps += 1; self.slept_ms += ms; self.now += ms
        await asyncio.sleep(0)

    def patches(self):
        shim = _JsonShim(self)
        return [support.patch_module_global("tracking", "ujson", shim),
                mock.patch.object(pointstore, "ujson", shim),
                support.patch_module_global("tracking", "open", self.open, create=True),
                mock.patch.object(pointstore, "open", self.open, create=True),
                mock.patch("uasyncio.sleep_ms", self.sleep_ms)]

    def __enter__(self):
        self._active = self.patches()
        for patch in self._active: patch.start()
        return self

    def __exit__(self, *args):
        for patch in reversed(self._active): patch.stop()
        self._end_gap()


class _JsonShim:
    def __init__(self, probe): self._probe = probe

    def loads(self, text): return self._probe.loads(text)

    def __getattr__(self, name): return getattr(self._probe._json, name)


class _CountedReader:
    """Counts read() (digests); rows read by line are counted when decoded."""

    def __init__(self, probe, handle): self._probe, self._handle = probe, handle

    def __iter__(self): return iter(self._handle)

    def read(self, *args):
        data = self._handle.read(*args)
        self._probe._work(0, len(data), len(data) / 1024 * self._probe.KIB_MS)
        return data

    def __enter__(self): return self

    def __exit__(self, *args): self._handle.close()

    def __getattr__(self, name): return getattr(self._handle, name)


class VirtualClock:
    """Virtual uptime for time.ticks_ms and the worker's sleeps."""

    def __init__(self, start=1000):
        self.now, self.stop_at, self.stop = start, None, asyncio.Event()

    def ticks_ms(self):
        return self.now

    async def sleep_ms(self, ms):
        self.now += ms
        if self.stop_at is not None and self.now >= self.stop_at:
            self.stop.set()
        await asyncio.sleep(0)

    def patches(self):
        return [mock.patch.object(tracking.time, "ticks_ms", self.ticks_ms),
                mock.patch("uasyncio.sleep_ms", self.sleep_ms)]


def run_worker(tracker, clock, duration_ms, app=None):
    """Run tracker.run_worker() for duration_ms of virtual uptime; returns the app fake."""
    app = app if app is not None else mock.MagicMock(stats={})
    clock.stop = asyncio.Event()
    clock.stop_at = clock.now + duration_ms

    async def run():
        await asyncio.wait_for(tracker.run_worker(), 60)
    with mock.patch.object(state, "shutdown_event", clock.stop), \
            mock.patch.object(state, "app", app):
        asyncio.run(run())
    return app


__all__ = ["AUDIT_ROWS", "FaultyOs", "MICROPYTHON", "micropython_binary", "native_store", "LoopYieldProbe", "RECOVERY_PREFIX", "VirtualClock", "assert_load_fails_cleanly",
           "called_from", "listed_by",
           "assert_store_reloads", "checkpoint_candidate_problems", "compaction_survey",
           "copy_store", "failing_boot", "recovery_prefix_class", "require_littlefs", "file_snapshot", "incident_state",
           "journal_audit", "mutation_trace", "native_rows", "rc10_survey", "run_worker", "survey_of"]
