# SPDX-License-Identifier: AGPL-3.0-only
"""Survey-store scenarios under the MicroPython 1.28 unix port (#141); no test discovery.

Runs only in the native binary, never under CPython:

    micropython native_store_driver.py REPO EXTMOD SCENARIO OUT [ARG]

The caller runs it in an empty temporary folder, and the firmware is
imported only after an empty RAM volume became the working directory: no
host file is written (the load scenario only reads its input folder). The
real firmware modules (tracking, pointstore and what they import) run on a
LittleFS volume (vfs.VfsLfs2) on a RAM block device with the device's
4 KiB blocks. A reload is a fresh Tracker on a copy of the block image as it
is at that instant, without syncing the tracker under test: data a file
still buffers is not on flash, as after a reset. A power cut before block
write N is the image just before that program or erase call.

OUT receives one JSON object. Every survey is the tracker's backup without
cached summaries (maintenance_fixtures.survey_of); every listing maps each
file name to its size; "files" hold the store files of a step (base64) for
the host-side reload invariant. Names are synthetic.
"""
import gc
import json
import os
import sys
import vfs

import ubinascii

REPO, EXTMOD, SCENARIO, OUT = sys.argv[1:5]
ARG = sys.argv[5] if len(sys.argv) > 5 else None
sys.path.insert(0, REPO)
sys.path.append(EXTMOD)
import asyncio  # noqa: E402 - from EXTMOD; the board freezes it with its uasyncio alias
sys.modules["uasyncio"] = asyncio

BLOCK = 4096
BLOCKS = 128
FIX = {"lat": 50.0, "lon": 8.0, "alt": 123.4, "qual": 4,
       "lat_e8": 5000000000, "lon_e8": 800000000, "alt_mm": 123400,
       "geoid_sep_mm": 45600, "fix_status_text": "RTK_FIXED", "sats": 24, "hdop": 0.6,
       "correction_age_sec": 0.5, "station_id": "0054",
       "receiver_accuracy": {"source": "NMEA_GST", "semi_major_sigma_m": 0.02,
                             "altitude_sigma_m": 0.04}}


class Ram:
    """A block device; with cuts set, the image before every program or erase is kept."""

    def __init__(self, data=None):
        self.data = bytearray(data) if data is not None else bytearray(b"\xff" * (BLOCK * BLOCKS))
        self.cuts = None

    def readblocks(self, block, buffer, offset=0):
        start = block * BLOCK + offset
        buffer[:] = self.data[start:start + len(buffer)]

    def writeblocks(self, block, buffer, offset=None):
        if self.cuts is not None: self.cuts.append(bytes(self.data))
        if offset is None:
            offset = 0
            self.data[block * BLOCK:(block + 1) * BLOCK] = b"\xff" * BLOCK
        start = block * BLOCK + offset
        self.data[start:start + len(buffer)] = buffer

    def ioctl(self, op, arg):
        if op == 4: return len(self.data) // BLOCK
        if op == 5: return BLOCK
        if op == 6:
            if self.cuts is not None: self.cuts.append(bytes(self.data))
            self.data[arg * BLOCK:(arg + 1) * BLOCK] = b"\xff" * BLOCK
        return 0


def mount(device, point, fresh=False):
    if fresh: vfs.VfsLfs2.mkfs(device)
    vfs.mount(vfs.VfsLfs2(device), point)
    os.chdir(point)


def unmount(point):
    os.chdir(IDLE)
    vfs.umount(point)


# --- #138 batch 2a: locked-heap faults, simulated reset, bounded fake RTC ------
# Everything a fence path touches is preallocated here: from the moment a Faulty
# call locks the heap until the simulated reset, any allocation raises
# MemoryError. Counters are small integers in preallocated lists.
import micropython  # noqa: E402


class SimulatedReset(BaseException):
    """machine.reset() under test: a BaseException, so no `except Exception` stops it."""


RESET = SimulatedReset()
RESETS = [0]            # simulated resets so far
LOCKED = [0]            # 1 while a Faulty call holds the heap lock
UNLOCKS = [0]
AT_RESET = [0, 0, 0, 0]  # heap locked, GC enabled, programs, erases at the last reset
AT_FAULT = [0, 0]        # programs, erases when the last Faulty call fired
TRIPPED = [0]            # set by the reset: the counting device discards later writes
DEVICE = [None]          # the counting device of the volume under test
RTC_TOO_LONG = ValueError("buffer too long")
RTC_SINK_ERROR = OSError(5)
SINK_FAULT = [None]      # "rtc" or "file": the next write of that log sink fails once
SINK_HIT = [0]


class CountingRam(Ram):
    """A RAM device counting programs and erases; after the simulated reset it counts
    them in after_trip and discards them, so its image stays the image at the reset."""

    def __init__(self, data=None):
        Ram.__init__(self, data)
        self.counts = [0, 0]       # programs, erases
        self.after_trip = [0, 0]
        DEVICE[0] = self

    def readblocks(self, block, buffer, offset=0):
        start = block * BLOCK + offset
        try:
            buffer[:] = self.data[start:start + len(buffer)]
        except MemoryError:
            # A finaliser run by a collection (the heap is locked meanwhile).
            data = self.data
            for index in range(len(buffer)):
                buffer[index] = data[start + index]

    def writeblocks(self, block, buffer, offset=None):
        if TRIPPED[0]:
            self.after_trip[0] += 1
            if offset is None: self.after_trip[1] += 1
            return
        if DEVICE_FAIL[0]:
            return self._fail()
        self.counts[0] += 1
        if offset is None: self.counts[1] += 1
        try:
            Ram.writeblocks(self, block, buffer, offset)
        except MemoryError:
            data, base = self.data, block * BLOCK
            if offset is None:
                offset = 0
                for index in range(BLOCK):
                    data[base + index] = 0xff
            for index in range(len(buffer)):
                data[base + offset + index] = buffer[index]

    def ioctl(self, op, arg):
        if op == 6:
            if TRIPPED[0]:
                self.after_trip[1] += 1
                return 0
            if DEVICE_FAIL[0]:
                return self._fail()
            self.counts[1] += 1
            try:
                return Ram.ioctl(self, op, arg)
            except MemoryError:
                data = self.data
                for index in range(BLOCK):
                    data[arg * BLOCK + index] = 0xff
                return 0
        return Ram.ioctl(self, op, arg)

    def _fail(self):
        """The armed device fault (matrix): return -5 (EIO) or raise OSError(-0x101)."""
        if not DEVICE_FAULTS[0]:
            AT_FAULT[0] = self.counts[0]; AT_FAULT[1] = self.counts[1]
        DEVICE_FAULTS[0] += 1
        if DEVICE_FAIL[0] == 1:
            return -5
        raise RAISED


DEVICE_FAIL = [0]        # 1: program and erase return -5; 2: they raise RAISED
DEVICE_FAULTS = [0]
RAISED = OSError(-0x101)


def fake_reset():
    """The machine.reset() of the fence scenarios: counts, records, raises RESET."""
    RESETS[0] += 1
    AT_RESET[0] = LOCKED[0]
    AT_RESET[1] = 1 if gc.isenabled() else 0
    device = DEVICE[0]
    if device is not None:
        AT_RESET[2] = device.counts[0]; AT_RESET[3] = device.counts[1]
    TRIPPED[0] = 1
    raise RESET


class FakeRtc:
    """ESP32 RTC.memory(): refuses more than 2048 bytes before copying, then copies byte
    by byte into fixed memory (no allocation); a read returns a new bytes object."""

    def __init__(self):
        self.mem = bytearray(2048)
        self.size = [0]
        self.writes = [0]
        self.refused = [0]
        self.largest = [0]

    def memory(self, data=None):
        if data is None:
            return bytes(self.mem[:self.size[0]])
        if SINK_FAULT[0] == "rtc":
            SINK_FAULT[0] = None
            SINK_HIT[0] += 1
            raise RTC_SINK_ERROR             # cfg_logging's RTC sink swallows it (H3 path)
        n = len(data)
        if n > 2048:
            self.refused[0] += 1
            raise RTC_TOO_LONG
        if n > self.largest[0]: self.largest[0] = n
        i = 0
        while i < n:
            self.mem[i] = data[i]; i += 1
        self.size[0] = n
        self.writes[0] += 1
        return None


RTC = FakeRtc()


class _Machine:
    """sys.modules["machine"] of the fence scenarios: the fake RTC and reset."""
    RTC = None
    reset = None


def install_machine():
    machine = _Machine()
    machine.RTC = lambda: RTC
    machine.reset = fake_reset
    sys.modules["machine"] = machine


class Faulty:
    """A real handle that fails at its first `call` (write, flush or close): it sets
    LOCKED, locks the heap and raises the preallocated error. Every later call of
    any kind is counted in after_fire and raises the same error without locking."""

    def __init__(self, real, call, error):
        self.real, self.call, self.error = real, call, error
        self.fired = [0]
        self.after_fire = [0]
        self.passed = [0, 0, 0]          # write, flush, close passed to the real handle

    def _fire(self):
        if self.fired[0]:
            self.after_fire[0] += 1
            raise self.error
        self.fired[0] = 1
        if self.call.endswith("_due"):
            # An unreachable dirty LittleFS writer and a collection due at the next
            # heap allocation; the heap stays unlocked (fix round 1, finding 1).
            _orphan()
            _scrub(8)
            device = DEVICE[0]
            AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
            self.error.__traceback__ = None      # its preallocated traceback room is reused
            gc.threshold(0)
            raise self.error
        device = DEVICE[0]
        if device is not None:
            AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
        if not self.call.endswith("_nolock"):
            LOCKED[0] = 1
            micropython.heap_lock()
        raise self.error

    def _is(self, name):
        return self.call in (name, name + "_nolock", name + "_due")

    def write(self, data):
        if self.fired[0] or self._is("write"): self._fire()
        self.passed[0] += 1
        return self.real.write(data)

    def flush(self):
        if self.fired[0] or self._is("flush"): self._fire()
        self.passed[1] += 1
        return self.real.flush()

    def close(self):
        if self.fired[0] or self._is("close"): self._fire()
        self.passed[2] += 1
        return self.real.close()

    def tell(self):
        return self.real.tell()


ORPHANS = [0]


def _orphan():
    """Open a file on the volume under test, leave bytes in its cache, drop it."""
    ORPHANS[0] += 1
    handle = open("orphan-%d.bin" % ORPHANS[0], "wb")
    handle.write(b"o" * 300)
    handle = None
    return None


def _scrub(depth):
    """Overwrite stale stack slots, so the conservative GC finds no pointer to the orphan."""
    if depth:
        _scrub(depth - 1)
    return depth


def _grow_traceback(error, depth=8):
    """Give a preallocated error traceback room for depth entries (raised and caught)."""
    def deeper(level):
        if level:
            deeper(level - 1)
        raise error
    try:
        deeper(depth)
    except type(error):
        pass
    error.__traceback__ = None


def unlock():
    """Unlock the heap exactly once if a Faulty call locked it; 1 if it did, else 0."""
    if not LOCKED[0]:
        return 0
    LOCKED[0] = 0
    micropython.heap_unlock()
    UNLOCKS[0] += 1
    return 1


def clear_trip():
    """Back to a normal run after a simulated reset: heap unlocked, GC on, device live."""
    unlock()
    gc.enable()
    TRIPPED[0] = 0
    RESETS[0] = 0


if SCENARIO.startswith("fence") or SCENARIO.startswith("pub"):
    install_machine()
JOB = {}
if SCENARIO in ("fence_boot", "fence_drill"):
    # One fresh boot: RTC memory holds what the previous boot left (ARG: a job file).
    with open(ARG) as _source: JOB = json.loads(_source.read())
    RTC.memory(ubinascii.a2b_base64(JOB["rtc"]))
    RTC.writes[0] = RTC.refused[0] = RTC.largest[0] = 0


# The firmware reads and recovers its files (config.json ...) in the working
# directory when it is imported: that is an empty RAM volume of its own, never
# a folder of the host, and the driver returns to it between volumes.
IDLE = "/idle"
mount(Ram(), IDLE, fresh=True)
if SCENARIO != "fence_drill":
    # The drill reads the RTC slot before anything imports cfg (D2a.1).
    import tracking  # noqa: E402
    import pointstore  # noqa: E402


def fix(index, lat_step=0):
    value = dict(FIX)
    value["lon"] = 8 + index * .00002
    value["lon_e8"] = 800000000 + index * 2000
    value["lat_e8"] = 5000000000 + lat_step * 1000
    return value


def clean(value):
    if isinstance(value, dict):
        return dict((key, clean(item)) for key, item in value.items() if key != "_summary")
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def survey(tracker):
    return clean(tracker.backup())


def close(tracker):
    tracker.point_store.close(); tracker._sync_journal(True)


def listing():
    return dict((name, os.stat(name)[6]) for name in sorted(os.listdir()))


def files():
    result = {}
    for name in sorted(os.listdir()):
        with open(name, "rb") as source:
            result[name] = ubinascii.b2a_base64(source.read()).decode().strip()
    return result


def outcome(function):
    try:
        function()
        return "ok"
    except Exception as error:
        return "%s: %s" % (type(error).__name__, error)


def boot(image):
    """(survey or error text, listing, image after the boot) of a fresh Tracker on image."""
    device = Ram(image)
    mount(device, "/boot")
    try:
        tracker = None
        try:
            tracker = tracking.Tracker("survey")
            result = survey(tracker)
        except Exception as error:
            result = "%s: %s" % (type(error).__name__, error)
        finally:
            if tracker is not None:
                try: close(tracker)
                except Exception: pass
        names = listing()
    finally:
        unmount("/boot")
    gc.collect()
    return result, names, bytes(device.data)


def reloads(image, boots=3):
    """Each boot loads what the previous boot left; surveys and listings per boot."""
    surveys, listings = [], []
    for _ in range(boots):
        result, names, image = boot(image)
        surveys.append(result); listings.append(names)
    return {"boots": surveys, "listings": listings}


class Store:
    """The tracker under test on the volume /s."""

    def __init__(self, image=None):
        self.device = Ram(image)
        mount(self.device, "/s", fresh=image is None)
        self.tracker = tracking.Tracker("survey")
        self.steps = []

    def step(self, label, action=None, files_too=True):
        result = outcome(action) if action is not None else "ok"
        record = {"step": label, "outcome": result, "live": survey(self.tracker),
                  "listing": listing()}
        if files_too: record["files"] = files()
        record.update(reloads(bytes(self.device.data)))
        os.chdir("/s")
        self.steps.append(record)
        return record

    def finish(self):
        close(self.tracker)
        image = bytes(self.device.data)
        unmount("/s")
        return image


def line(store, name, count, start=0, lat_step=0):
    t = store.tracker
    t.start_line(name, .2)
    for index in range(start, start + count):
        t.add_vertex(fix(index, lat_step))


def scenario_undo():
    """(a)-(d): undo the last vertex, then record further vertices."""
    store = Store()
    t = store.tracker
    t.create_project("Alpha")
    line(store, "Line A", 5)
    store.step("recorded")
    store.step("undo", t.undo_last)
    store.step("more", lambda: [t.add_vertex(fix(index)) for index in (10, 11)])
    store.finish()
    return store.steps


def scenario_compact():
    """(e): a compaction after the undo, then a vertex after the compaction."""
    store = Store()
    t = store.tracker
    t.create_project("Alpha")
    line(store, "Line A", 5)
    store.step("undo", t.undo_last)
    store.step("compact", t.compact)
    store.step("after", lambda: t.add_vertex(fix(20)))
    store.finish()
    return store.steps


def scenario_undo_all():
    """(f): undo every vertex of the line, then one undo too many."""
    store = Store()
    t = store.tracker
    t.create_project("Alpha")
    line(store, "Line A", 4)
    for index in range(4):
        store.step("undo %d" % (index + 1), t.undo_last)
    store.step("undo empty", t.undo_last)
    store.step("again", lambda: t.add_vertex(fix(30)))
    store.finish()
    return store.steps


def scenario_rotation():
    """(g): point segments of about two records; undo across segment boundaries,
    and one undo whose tombstone opens a segment of its own."""
    pointstore.POINT_SEGMENT_BYTES = int(ARG)
    store = Store()
    t = store.tracker
    t.create_project("Alpha")
    line(store, "Line A", 5)
    store.step("recorded")
    for index in range(3):
        store.step("undo %d" % (index + 1), t.undo_last)
    store.step("more", lambda: [t.add_vertex(fix(index)) for index in (40, 41, 42)])
    # The writer's segment one byte short of full: the tombstone opens a segment.
    pointstore.POINT_SEGMENT_BYTES = t.point_store._writer_bytes + 1
    store.step("undo 4", t.undo_last)
    pointstore.POINT_SEGMENT_BYTES = int(ARG)
    store.step("compact", t.compact)
    store.finish()
    return store.steps


def scenario_cuts():
    """(h): a power cut before every block write of one undo."""
    store = Store()
    t = store.tracker
    t.create_project("Alpha")
    line(store, "Line A", 5)
    base = store.finish()
    before = boot(base)
    device = Ram(base)
    mount(device, "/s")
    tracker = tracking.Tracker("survey")
    device.cuts = []
    result = outcome(tracker.undo_last)
    cuts, device.cuts = device.cuts, None
    try: close(tracker)
    except Exception: pass
    unmount("/s")
    final = bytes(device.data)
    after = boot(final)
    runs = []
    for image in cuts + [final]:
        first = boot(image)
        second = boot(first[2])
        runs.append({"first": first[0], "second": second[0]})
    return {"outcome": result, "before": before[0], "after": after[0], "runs": runs}


def scenario_load():
    """A store written elsewhere (ARG: its folder), copied to the volume and loaded twice."""
    device = Ram()
    mount(device, "/s", fresh=True)
    for name in os.listdir(ARG):
        with open(ARG + "/" + name, "rb") as source, open(name, "wb") as target:
            target.write(source.read())
    image = bytes(device.data)
    unmount("/s")
    return reloads(image, 2)


def scenario_alloc():
    """Bytes allocated by pointstore._drop_last for lines of 5, 500 and 5000 vertices."""
    from array import array
    drop = getattr(pointstore, "_drop_last", None)
    result = {"helper": drop is not None}
    if drop is None: return result
    for count in (5, 500, 5000):
        points = array("I", range(count))
        gc.collect(); gc.disable()
        before = gc.mem_alloc()
        removed = drop(points)
        used = gc.mem_alloc() - before
        gc.enable()
        result[str(count)] = {"bytes": used, "removed": removed, "length": len(points)}
        # The copy a slice would make, for comparison.
        gc.collect(); gc.disable()
        before = gc.mem_alloc()
        copy = points[:-1]
        result[str(count)]["copy_bytes"] = gc.mem_alloc() - before
        gc.enable()
        del copy
    return result


def _selftest_faulty(call):
    class Real:
        def __init__(self): self.calls = [0, 0, 0]
        def write(self, data): self.calls[0] += 1
        def flush(self): self.calls[1] += 1
        def close(self): self.calls[2] += 1
    real = Real()
    error = OSError(28)
    faulty = Faulty(real, call, error)
    order = ("write", "flush", "close")
    # The calls before the chosen one pass through to the real handle.
    for name in order[:order.index(call)]:
        getattr(faulty, name)(*((b"x",) if name == "write" else ()))
    passthrough = list(real.calls)
    method = getattr(faulty, call)
    args = (b"x",) if call == "write" else ()
    first = {"identical": False, "locked": False, "alloc_while_locked": None, "real_calls": 0}
    probe = [None]
    try:
        method(*args)
    except OSError as raised:
        first["identical"] = raised is error
        first["locked"] = LOCKED[0] == 1
        try:
            probe[0] = bytearray(64)          # must fail: the heap is locked
            first["alloc_while_locked"] = "allocated"
        except MemoryError:
            first["alloc_while_locked"] = "MemoryError"
    unlocks = [unlock(), unlock()]
    first["real_calls"] = real.calls[order.index(call)] - passthrough[order.index(call)]
    alloc_after = len(bytearray(64)) == 64
    second = {"identical": False, "locked": False, "after_fire": 0}
    try:
        faulty.write(b"y")
    except OSError as raised:
        second["identical"] = raised is error
        second["locked"] = LOCKED[0] == 1
    second["after_fire"] = faulty.after_fire[0]
    expected = [1 if name in order[:order.index(call)] else 0 for name in order]
    return {"first": first, "unlocks": unlocks, "alloc_after_unlock": alloc_after,
            "second": second, "passthrough": passthrough, "expected_passthrough": expected}


def scenario_fence_selftest():
    """#138 2a-1: the Faulty wrapper, the fake RTC, the reset and the counting device."""
    result = {"faulty": dict((call, _selftest_faulty(call)) for call in ("write", "flush", "close"))}
    rtc = FakeRtc()
    rtc.memory(b"a" * 2048)
    accepted = [rtc.size[0], rtc.memory() == b"a" * 2048]
    try:
        rtc.memory(b"b" * 2049)
        refused = ["accepted", False]
    except ValueError as error:
        refused = [type(error).__name__, rtc.memory() == b"a" * 2048 and error is RTC_TOO_LONG]
    data = bytearray(b"FSTRIP0000000000")
    outcome_ = ["?"]
    micropython.heap_lock()
    try:
        rtc.memory(data)
        outcome_[0] = "ok"
    except MemoryError:
        outcome_[0] = "MemoryError"
    micropython.heap_unlock()
    resets = {"identical": False, "count": 0, "base_only": False}
    for _ in range(2):
        try:
            fake_reset()
        except Exception:
            resets["base_only"] = False
            break
        except BaseException as error:
            resets["identical"] = error is RESET
            resets["base_only"] = True
    resets["count"] = RESETS[0]
    clear_trip()
    device = CountingRam()
    mount(device, "/selftest", fresh=True)
    with open("f", "w") as target: target.write("x" * 5000)
    counted = device.counts[0] > 0 and device.counts[1] > 0
    image = bytes(device.data)
    TRIPPED[0] = 1
    device.writeblocks(3, b"\0" * BLOCK)
    device.ioctl(6, 3)
    after = list(device.after_trip)
    unchanged = bytes(device.data) == image
    TRIPPED[0] = 0
    unmount("/selftest")
    result["rtc"] = {"accepted_2048": accepted, "refused_2049": refused,
                     "locked_write": outcome_[0],
                     "read_after_locked_write": rtc.memory().decode(),
                     "reset": resets,
                     "device": {"counted": counted, "after_trip_counted": after,
                                "image_unchanged_after_trip": unchanged}}
    return result


def _slot_list(raw):
    import cfg_logging
    if not hasattr(cfg_logging, "parse_slot"):      # rc17: no slot
        return None
    slot = cfg_logging.parse_slot(raw)
    return list(slot) if slot is not None else None


def trip_locked(op, errno):
    """cfg.storage_trip(op, errno) with the heap locked, as a leaf calls it."""
    import cfg
    outcome_ = ["returned"]
    LOCKED[0] = 1
    micropython.heap_lock()
    try:
        cfg.storage_trip(op, errno)
    except SimulatedReset:
        outcome_[0] = "SimulatedReset"
    except BaseException:
        outcome_[0] = "other"
    unlock()
    gc.enable()
    return outcome_[0]


def scenario_fence_boot():
    """#138 2a: one fresh boot of the real cfg logger on the fake RTC (ARG: job file).

    The job names the RTC memory the boot finds and what the boot does: "clean"
    (two log lines), "trip" (two log lines, then the real storage trip with the
    heap locked) or "line" (one log line of the given size)."""
    import cfg
    import cfg_logging
    logger = cfg._logger
    result = {"streak": cfg.storage_reset_streak(),
              "previous_trip": (list(cfg.storage_reset_previous())
                                if cfg.storage_reset_previous() else None),
              "previous_raw_len": len(logger.previous_raw),
              "slot_after_adopt": _slot_list(RTC.memory()),
              "adopt_writes": RTC.writes[0], "mirror_after_adopt": len(logger._rtc),
              "registered": cfg_logging._LOGGER[0] is logger}
    action = JOB["action"]
    logged = ""
    if action in ("clean", "trip"):
        for text in ("boot work 1", "boot work 2"):
            cfg.log("INFO", "SYS", text)
        logged = "\n" + "\n".join(logger.lines[logger.start:])
    if action == "trip":
        writes = RTC.writes[0]
        outcome_ = trip_locked(JOB["op"], JOB["errno"])
        result["trip"] = {"resets": RESETS[0], "heap_locked": AT_RESET[0],
                          "gc_enabled": AT_RESET[1], "outcome": outcome_,
                          "rtc_writes": RTC.writes[0] - writes}
    if action == "line":
        logger.append("L" * JOB["size"])
    if action == "append_fail":
        # Fix round 1, finding 2: the line list cannot grow (MemoryError) after a
        # long line; then the real storage trip with the heap locked.
        class FailingList(list):
            def append(self, item):
                raise MemoryError("lines.append")
        cfg.log("INFO", "SYS", "short history before the failure")
        kept = logger.lines
        logger.lines = FailingList(kept)
        try:
            logger.append("L" * JOB["size"])
            result["append"] = "ok"
        except MemoryError:
            result["append"] = "MemoryError"
        logger.lines = kept
        result["mirror_after_failure"] = len(logger._rtc)
        refused = RTC.refused[0]
        outcome_ = trip_locked(JOB["op"], JOB["errno"])
        result["trip"] = {"resets": RESETS[0], "outcome": outcome_,
                          "refused": RTC.refused[0] - refused}
    result["logged"] = logged
    result["mirror_len"] = len(logger._rtc)
    result["rtc_writes"] = [RTC.writes[0], RTC.refused[0], RTC.largest[0]]
    result["slot_at_end"] = _slot_list(RTC.memory())
    result["rtc"] = ubinascii.b2a_base64(RTC.memory()).decode().strip()
    return result


# --- #138 2a-3: the seven fence leaves with production wiring --------------------
ERR = OSError(28)               # what LittleFS raises for a full volume (ENOSPC)
BIG = OSError(1 << 100)         # an errno no latch may store
CAUGHT = [None]
LEAF_OPS = {"point_write_append": 1, "point_write_undo": 1, "point_flush": 2,
            "point_close": 3, "journal_write": 4, "journal_flush": 5, "journal_close": 6}
LEAVES = ("point_write_append", "point_write_undo", "point_flush", "point_close",
          "journal_write", "journal_flush", "journal_close")


def no_wait():
    sleep_ms = asyncio.sleep_ms
    asyncio.sleep_ms = lambda ms: sleep_ms(0)


def fresh_logger():
    """A boot of the real cfg logger on an empty fake RTC: streak 0, flag 0."""
    import cfg
    RTC.memory(b"")
    cfg._logger.adopt()


def main_boot(image, trip=False):
    """One start-up as main.py runs it on image: (result, image after the boot).

    With trip, the tracker is wired to the real storage trip before the load,
    as main.py does before tracking_startup_task starts."""
    import cfg
    device = CountingRam(image)
    mount(device, "/boot")
    try:
        tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
        if trip: tracker.set_storage_trip(cfg.storage_trip)
        try:
            asyncio.run(tracker.initialize_async())
            result = {"state": "ready", "survey": survey(tracker)}
        except Exception as error:
            result = {"state": "error", "cause": tracker.load_cause(error),
                      "message": "%s: %s" % (type(error).__name__, error)}
        try: close(tracker)
        except Exception: pass
    finally:
        unmount("/boot")
    gc.collect()
    return result, bytes(device.data)


def consumed_reloads(image):
    """Two start-ups, the second on the image the first left."""
    first, image = main_boot(image)
    second, image = main_boot(image)
    return [first, second]


class Leaf:
    """One fenced call on a fresh volume: the state, the fault, the trip image."""

    def __init__(self, name, mode="prod", error=ERR, lock=True, due=False):
        import cfg
        self.name, self.mode = name, mode
        fresh_logger()
        self.device = CountingRam()
        mount(self.device, "/s", fresh=True)
        self.tracker = t = tracking.Tracker("survey")
        if mode != "notrip":
            t.set_storage_trip(cfg.storage_trip)       # production wiring (main.py)
        self.project = t.create_project("Alpha")
        t.start_line("Line A", .2)
        for index in range(3): t.add_vertex(fix(index))
        t._sync_journal(close=False); t.point_store.sync()
        self.acknowledged = survey(t)
        self.before = bytes(self.device.data)
        self.error, self.lock, self.due = error, lock, due

    def arm(self):
        t, ps, name = self.tracker, self.tracker.point_store, self.name
        if name.startswith("point"):
            if ps._writer is None: ps._ensure_writer(1, t.active_line_id)
            call = {"point_write_append": "write", "point_write_undo": "write",
                    "point_flush": "flush", "point_close": "close"}[name]
            self.faulty = ps._writer = Faulty(ps._writer, call, self.error)
        else:
            call = name.split("_")[1]
            self.faulty = t._journal_writer = Faulty(t._journal_writer, call, self.error)
        if not self.lock: self.faulty.call = call + "_nolock"
        if self.due: self.faulty.call = call + "_due"
        if self.mode == "broken":
            if name.startswith("point"): ps._owner = 123
            else: t._owner = 123
        if name == "point_close":
            # The next capture rotates the segment: close() of the writer.
            pointstore.POINT_SEGMENT_BYTES = ps._writer_bytes + 1
        if name == "journal_close":
            # The next event rotates the journal segment: _sync_journal(close=True).
            tracking.journal.SEGMENT_MAX_BYTES = t._journal_writer_bytes + 1

    def act(self):
        t = self.tracker
        if self.name in ("point_write_append", "point_flush", "point_close"):
            t.add_vertex(fix(9))
        elif self.name == "point_write_undo":
            t.undo_last()
        else:
            t.rename_project(self.project["id"], "Beta")

    def run(self):
        RESETS[0] = 0; TRIPPED[0] = 0
        AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
        self.arm()
        CAUGHT[0] = None
        try:
            self.act()
        except BaseException as error:
            CAUGHT[0] = error
        unlocked = unlock()
        gc.enable()
        pointstore.POINT_SEGMENT_BYTES = 131072
        tracking.journal.SEGMENT_MAX_BYTES = 131072
        t, ps = self.tracker, self.tracker.point_store
        caught = CAUGHT[0]
        image = bytes(self.device.data)
        result = {"leaf": self.name, "mode": self.mode,
                  "caught": type(caught).__name__ if caught is not None else None,
                  "caught_is_original": caught is self.error,
                  "resets": RESETS[0], "unlocked": unlocked,
                  "heap_locked_at_reset": AT_RESET[0], "gc_enabled_at_reset": AT_RESET[1],
                  "gc_enabled_after": gc.isenabled(),
                  "writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0], AT_RESET[3] - AT_FAULT[1]]
                  if RESETS[0] else None,
                  "writes_after_trip": list(self.device.after_trip),
                  "store_latch": list(ps._latch), "tracker_latch": list(t._latch),
                  "fired": self.faulty.fired[0], "after_fire": self.faulty.after_fire[0],
                  "handle_kept": (ps._writer is self.faulty) if self.name.startswith("point")
                  else (t._journal_writer is self.faulty),
                  "slot": _slot_list(RTC.memory()),
                  "acknowledged": self.acknowledged,
                  "before": consumed_reloads(self.before)}
        TRIPPED[0] = 0
        if not RESETS[0]:
            result["live"] = survey(t)
        result["trip"] = consumed_reloads(image)
        try: unmount("/s")
        except Exception: pass
        return result


ERR_DUE = OSError(28)


def scenario_fence_gc():
    """Fix round 1, finding 1: each leaf fails with the heap UNLOCKED while a collection
    is due at the next allocation and an unreachable dirty LittleFS writer exists.
    Between the fault and the reset no block may be programmed or erased, the GC must
    be off at the reset; the orphan is then collected to prove it was there and dirty."""
    no_wait()
    _grow_traceback(ERR_DUE)
    runs = []
    for name in LEAVES:
        leaf = Leaf(name, ARG or "prod", ERR_DUE, lock=False, due=True)
        RESETS[0] = 0; TRIPPED[0] = 0
        AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
        leaf.arm()
        CAUGHT[0] = None
        try:
            leaf.act()
        except BaseException as error:
            CAUGHT[0] = error
        gc.threshold(-1)
        gc_after = gc.isenabled()
        gc.enable()
        pointstore.POINT_SEGMENT_BYTES = 131072
        tracking.journal.SEGMENT_MAX_BYTES = 131072
        t = leaf.tracker
        image = bytes(leaf.device.data)
        before_collect = list(leaf.device.after_trip)
        caught = CAUGHT[0]
        latch = list(t.point_store._latch) if name.startswith("point") else list(t._latch)
        run = {"leaf": name, "fired": leaf.faulty.fired[0], "resets": RESETS[0],
               "caught_is_original": caught is ERR_DUE, "gc_enabled_after": gc_after,
               "gc_enabled_at_reset": AT_RESET[1],
               "writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0], AT_RESET[3] - AT_FAULT[1]]
               if RESETS[0] else None,
               "writes_after_trip": before_collect, "latch": latch,
               "slot": _slot_list(RTC.memory()), "acknowledged": leaf.acknowledged}
        CAUGHT[0] = caught = None
        gc.collect(); gc.collect()
        run["orphan_flushed_after"] = [leaf.device.after_trip[0] - before_collect[0],
                                       leaf.device.counts[0] - AT_RESET[2]
                                       if RESETS[0] else None]
        TRIPPED[0] = 0
        if RESETS[0]:
            run["trip"] = consumed_reloads(image)
        try: unmount("/s")
        except Exception: pass
        runs.append(run)
    return runs


def scenario_fence_leaves():
    """#138 2a-3: each of the seven leaves fails once (ARG: prod, broken or notrip)."""
    no_wait()
    return [Leaf(name, ARG).run() for name in LEAVES]


def scenario_fence_variants():
    """#138 2a-3, R4-5: no trip wired. A broken owner and an errno no latch may store
    re-raise the original object with the GC back on; a compaction after a point
    latch with the journal handle closed refuses before writing anything."""
    no_wait()
    result = {}
    for label, error in (("broken_owner", ERR), ("huge_errno", BIG)):
        leaf = Leaf("point_write_append", "notrip", error)
        if label == "broken_owner": leaf.tracker.point_store._owner = 123
        leaf.arm()
        CAUGHT[0] = None
        RESETS[0] = 0
        try:
            leaf.act()
        except BaseException as caught:
            CAUGHT[0] = caught
        unlock()
        gc_after = gc.isenabled()
        gc.enable()
        t = leaf.tracker
        result[label] = {"caught_is_original": CAUGHT[0] is error, "gc_enabled_after": gc_after,
                         "resets": RESETS[0], "store_latch": list(t.point_store._latch),
                         "tracker_latch": list(t._latch),
                         "refused": outcome(lambda: t.add_vertex(fix(20))),
                         "after_fire": leaf.faulty.after_fire[0],
                         "acknowledged": leaf.acknowledged,
                         "reloads": consumed_reloads(bytes(leaf.device.data))}
        unmount("/s")
    for label in ("compaction", "compaction_store_latch_only"):
        leaf = Leaf("point_write_append", "notrip", ERR, lock=False)
        t = leaf.tracker
        t._sync_journal(close=True)
        absent = t._journal_writer is None
        leaf.arm()
        outcome(leaf.act)
        latch = list(t.point_store._latch)
        if label == "compaction_store_latch_only":
            t._latch[0] = t._latch[1] = 0
        before_files = files()
        counts = list(leaf.device.counts)
        compaction = outcome(t.compact)
        result[label] = {"journal_handle_absent": absent, "store_latch": latch,
                         "compaction": compaction,
                         "writes": [leaf.device.counts[0] - counts[0],
                                    leaf.device.counts[1] - counts[1]],
                         "files_unchanged": files() == before_files,
                         "before": leaf_before(leaf),
                         "reloads": consumed_reloads(bytes(leaf.device.data))}
        unmount("/s")
    return result


def leaf_before(leaf):
    return consumed_reloads(leaf.before)


CREATED = []


def _record_trackers():
    real = tracking.Tracker._init_runtime_state

    def init(self):
        real(self)
        CREATED.append(self)
    tracking.Tracker._init_runtime_state = init
    return real


def _fault_opens(prefix, call, modes=("w", "a")):
    """pointstore's open(): the first writer opened under prefix fails at call (no lock)."""
    import builtins
    real = builtins.open
    made = []

    def faulty_open(path, mode="r", *args):
        handle = real(path, mode, *args)
        if not made and mode in modes and path.startswith(prefix) and path.endswith(".pjs"):
            handle = Faulty(handle, call + "_nolock", ERR)
            made.append(handle)
        return handle
    pointstore.open = faulty_open
    return made


def _unfault_opens():
    try: del pointstore.open
    except (AttributeError, KeyError): pass


def _staging_result(store, live, made, outcome_):
    others = [t for t in CREATED if t is not live]
    faulted = [t for t in others if t.point_store._writer is made[0]] if made else []
    return {"production_wired": live._trip is not None and live.point_store._trip is not None,
            "others": len(others),
            "other_trips": [1 for t in others if t._trip is not None or
                            t.point_store._trip is not None],
            "fired": made[0].fired[0] if made else 0, "resets": RESETS[0],
            "production_latches": [list(live._latch), list(live.point_store._latch)],
            "faulted_latch": list(faulted[0].point_store._latch) if faulted else None,
            "faulted_tracker_latch": list(faulted[0]._latch) if faulted else None,
            "outcome": outcome_,
            # The volume as a reset would leave it now, started twice.
            "reloads": consumed_reloads(bytes(store.device.data))}


def _wired_store():
    import cfg
    fresh_logger()
    store = Store()
    t = store.tracker
    t.set_storage_trip(cfg.storage_trip)
    project = t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    return store, t, project


def scenario_fence_staging():
    """#138 2a-3: restore staging, the reactivation stage, the compaction probe and a
    benchmark tracker never get a trip; a fault in their writers latches only them."""
    no_wait()
    _record_trackers()
    result = {}
    RESETS[0] = 0
    # Restore staging.
    store, t, project = _wired_store()
    backup = t.backup()
    live_before = survey(t)
    del CREATED[:]
    made = _fault_opens("survey.restore", "write")
    try: restored = outcome(lambda: t.restore(backup))
    finally: _unfault_opens()
    unlock(); gc.enable()
    result["restore"] = _staging_result(store, t, made, restored)
    result["restore"].update(live_before=live_before, live_after=survey(t))
    store.finish()
    # Reactivation stage.
    store, t, project = _wired_store()
    t.set_line_state("finish")
    other = t.create_project("Other")
    archive = t.archive_project(project["id"])
    live_before = survey(t)
    del CREATED[:]
    made = _fault_opens("survey.reactivate", "write")
    try: reactivated = outcome(lambda: t.reactivate_archive(archive["id"]))
    finally: _unfault_opens()
    unlock(); gc.enable()
    result["reactivation"] = _staging_result(store, t, made, reactivated)
    result["reactivation"].update(live_before=live_before, live_after=survey(t))
    del other
    store.finish()
    # Compaction probe: built during compact(); afterwards one of its leaves fails.
    store, t, project = _wired_store()
    del CREATED[:]
    compacted = outcome(t.compact)
    live_before = survey(t)
    probes = [item for item in CREATED if item is not t]
    made = []
    if probes:
        probe = probes[0]
        ps = probe.point_store
        ps._writer = Faulty(Recorder(), "flush_nolock", ERR)
        ps._pending_writes = 1
        made.append(ps._writer)
        failed = outcome(ps.sync)
    else:
        failed = "no probe"
    result["probe"] = _staging_result(store, t, made, failed)
    result["probe"].update(live_before=live_before, live_after=survey(t), compaction=compacted)
    if probes: probes[0].point_store._latch[0] = 0; probes[0].point_store._writer = None
    store.finish()
    # A benchmark tracker next to the wired production tracker (parallel_benchmark).
    store, t, project = _wired_store()
    live_before = survey(t)
    del CREATED[:]
    bench = tracking.Tracker("parallel-benchmark-v15", max_features=50)
    bench.create_project("Synthetic benchmark")
    bench.start_line("Synthetic one-hertz line", .2)
    bench.add_vertex(fix(1))
    made = [Faulty(bench.point_store._writer, "write_nolock", ERR)]
    bench.point_store._writer = made[0]
    failed = outcome(lambda: bench.add_vertex(fix(2)))
    result["benchmark"] = _staging_result(store, t, made, failed)
    result["benchmark"].update(live_before=live_before, live_after=survey(t))
    store.finish()
    return result


class Recorder:
    """A stand-in handle without a file."""
    def write(self, data): return len(data)
    def flush(self): pass
    def close(self): pass


def scenario_fence_load():
    """#138 2a-3: the trip runs during the load (a replayed tombstone fails) and while running."""
    no_wait()
    import cfg
    # A store whose point segment lost the tombstone of a journaled undo: the load
    # replays it through remove_last (recovery prefix h), a point-writer leaf.
    fresh_logger()
    device = CountingRam()
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.undo_last()
    close(t)
    segment = t.point_store._segment_path(t.point_store._writer_segment)
    with open(segment, "rb") as source: data = source.read()
    with open(segment, "wb") as target: target.write(data[:data[:-1].rfind(b"\n") + 1])
    unmount("/s")
    image = bytes(device.data)
    healthy = consumed_reloads(image)
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam(image)
    mount(device, "/boot")
    tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
    tracker.set_storage_trip(cfg.storage_trip)
    made_locking = []

    import builtins
    real = builtins.open

    def locking_open(path, mode="r", *args):
        handle = real(path, mode, *args)
        if not made_locking and mode == "a" and path.endswith(".pjs"):
            handle = Faulty(handle, "write", ERR)
            made_locking.append(handle)
        return handle
    pointstore.open = locking_open
    CAUGHT[0] = None
    try:
        asyncio.run(tracker.initialize_async())
    except BaseException as error:
        CAUGHT[0] = error
    unlocked = unlock()
    gc.enable()
    _unfault_opens()
    trip_image = bytes(device.data)
    load = {"replayed": made_locking[0].fired[0] if made_locking else 0,
            "resets": RESETS[0], "heap_locked_at_reset": AT_RESET[0], "unlocked": unlocked,
            "slot": _slot_list(RTC.memory()), "store_latch": list(tracker.point_store._latch),
            "writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0], AT_RESET[3] - AT_FAULT[1]],
            "writes_after_trip": list(device.after_trip),
            "healthy": healthy[0].get("survey"), "healthy_state": healthy[0]["state"]}
    TRIPPED[0] = 0
    try: unmount("/boot")
    except Exception: pass
    load["trip"] = consumed_reloads(trip_image)
    running = Leaf("point_write_append").run()
    return {"load": load, "running": running}


# --- #138 2a-5: the acceptance flows (R-86 flow (a), issue #147) ------------------
FENCED_TEXT = "OSError: Survey writes are stopped after a storage error; restart the device."


def fill(name="filler.bin"):
    """Append to name in flushed 256-byte steps until the volume refuses; bytes added."""
    added = 0
    target = open(name, "ab")
    try:
        while True:
            target.write(b"\0" * 256); target.flush(); added += 256
    except OSError:
        pass
    try: target.close()
    except OSError: pass
    return added


def attempt(function):
    """outcome(), and "reset" where the simulated reset ended the call."""
    try:
        function()
        return "ok"
    except SimulatedReset:
        unlock(); gc.enable()
        return "reset"
    except Exception as error:
        unlock(); gc.enable()
        return "%s: %s" % (type(error).__name__, error)


def lines_of(tracker):
    return dict((line["name"], len(line["coordinates"]))
                for project in tracker.projects for line in project["lines"])


def gaps_boot(image):
    result, image = main_boot(image)
    if result["state"] == "ready":
        survey_ = result.pop("survey")
        result["lines"] = dict((line["name"], len(line["coordinates"]))
                               for project in survey_["projects"] for line in project["lines"])
        result["projects"] = sorted(project["name"] for project in survey_["projects"])
    return result, image


def gaps_boots(image):
    first, image = gaps_boot(image)
    second, image = gaps_boot(image)
    return [first, second]


def _wire(tracker):
    import cfg
    if hasattr(tracker, "set_storage_trip"):       # rc17 has no fence
        tracker.set_storage_trip(cfg.storage_trip)
        return True
    return False


def _gaps_state(tracker):
    latch = getattr(tracker, "_latch", None)
    return {"latch": list(latch) if latch is not None else None,
            "store_latch": list(tracker.point_store._latch)
            if hasattr(tracker.point_store, "_latch") else None}


def flow_enospc():
    """R-86 flow (a): a valid capacity sample, the volume filled through another file
    (topped up before every capture), captures until one fails, the file removed,
    three more captures, then two start-ups of the image the reset left."""
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam()
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    wired = _wire(t)
    t.create_project("Alpha")
    t.start_line("Line A", .2)                 # forces the capacity sample
    for index in range(3): t.add_vertex(fix(index))
    sample = t._storage_sample
    attempts, failure = [], None
    for index in range(10, 40):
        fill()
        acknowledged = lines_of(t).get("Line A")
        result = attempt(lambda index=index: t.add_vertex(fix(index)))
        attempts.append(result)
        if result != "ok":
            failure = {"acknowledged": acknowledged, "resets": RESETS[0],
                       "slot": _slot_list(RTC.memory()),
                       "writes_after_trip": list(device.after_trip)}
            failure.update(_gaps_state(t))
            break
    trip_image = bytes(device.data)
    # The volume is frozen at a reset (later block writes are discarded): the
    # filler stays, as it would on the device.
    if not RESETS[0]: os.remove("filler.bin")
    counts = list(device.counts), list(device.after_trip)
    after = [attempt(lambda index=index: t.add_vertex(fix(index))) for index in (70, 71, 72)]
    writes = [device.counts[0] - counts[0][0], device.counts[1] - counts[0][1],
              device.after_trip[0] - counts[1][0], device.after_trip[1] - counts[1][1]]
    live = lines_of(t).get("Line A")
    TRIPPED[0] = 0
    if not RESETS[0]:
        close(t)
        trip_image = bytes(device.data)
    unmount("/s")
    return {"wired": wired, "sample": list(sample) if sample else None, "attempts": attempts,
            "failure": failure, "after": after, "writes_after_failure": writes, "live": live,
            "boots": gaps_boots(trip_image)}


def flow_journal():
    """Issue #147: a project action fails on a full volume; space is freed; the next
    project action is acknowledged; two start-ups of what flash then holds."""
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam()
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    wired = _wire(t)
    alpha = t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    acknowledged, renames = None, 0
    for index in range(30):
        fill()
        acknowledged = sorted(project["name"] for project in t.projects)
        failed = attempt(lambda index=index: t.rename_project(alpha["id"], "Name %d" % index))
        if failed != "ok": break
        renames += 1
    state = {"failed": failed, "resets": RESETS[0], "slot": _slot_list(RTC.memory()),
             "writes_after_trip": list(device.after_trip)}
    state.update(_gaps_state(t))
    trip_image = bytes(device.data)
    if not RESETS[0]: os.remove("filler.bin")
    following = attempt(lambda: t.rename_project(alpha["id"], "Gamma"))
    live = sorted(project["name"] for project in t.projects)
    TRIPPED[0] = 0
    if not RESETS[0]:
        close(t)
        trip_image = bytes(device.data)
    unmount("/s")
    state.update(wired=wired, acknowledged=acknowledged, renames=renames,
                 following=following, live=live,
                 boots=gaps_boots(trip_image))
    return state


def scenario_fence_gaps():
    """#138 2a-5: flow (a) and the #147 journal flow with this tree (ARG: label only)."""
    no_wait()
    return {"enospc": flow_enospc(), "journal": flow_journal()}


# --- #138 2a-5: leaf-site injection at every call index (the matrix) -----------
TRACKER = [None]
LEAF_CALLS = [0]
ARMED = [0, 0]           # the leaf call index that fails (0: none), fault kind
KINDS = {"enospc": 0, "device_return_eio": 1, "device_raise": 2}


class Leafwrap:
    """A writable handle of pointstore or tracking.journal; counts the calls made while
    it is TRACKER's point writer or journal writer (the seven leaves) and fails the
    armed one: ENOSPC raised with the heap locked, or the block device failing."""

    def __init__(self, real): self.real = real

    def _leaf(self):
        t = TRACKER[0]
        return t is not None and (t.point_store._writer is self or t._journal_writer is self)

    def _call(self, name, args):
        method = getattr(self.real, name)
        if ARMED[0] and self._leaf():
            LEAF_CALLS[0] += 1
            if LEAF_CALLS[0] == ARMED[0]:
                if ARMED[1] == 0:
                    device = DEVICE[0]
                    AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
                    LOCKED[0] = 1
                    micropython.heap_lock()
                    raise ERR
                DEVICE_FAIL[0] = ARMED[1]
                try:
                    return method(*args)
                finally:
                    DEVICE_FAIL[0] = 0
        elif not ARMED[0] and self._leaf():
            LEAF_CALLS[0] += 1
        return method(*args)

    def write(self, data): return self._call("write", (data,))
    def flush(self): return self._call("flush", ())
    def close(self): return self._call("close", ())
    def tell(self): return self.real.tell()
    def seek(self, *args): return self.real.seek(*args)
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


def _wrapping_open(path, mode="r", *args):
    import builtins
    handle = builtins.open(path, mode, *args)
    return Leafwrap(handle) if ("w" in mode or "a" in mode) else handle


def _wrap_opens(on):
    for module in (pointstore, tracking.journal):
        if on:
            module.open = _wrapping_open
        else:
            try: del module.open
            except (AttributeError, KeyError): pass


def _matrix_state(op):
    """(tracker, volume image) of the state an operation starts from; deterministic."""
    t = tracking.Tracker("survey")
    project = t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    if op == "compaction":
        t.set_line_state("finish")
        gone = t.create_project("Gone")
        t.start_line("Line G", .2)
        for index in range(2): t.add_vertex(fix(30 + index, 2))
        t.set_line_state("finish")
        t.select_project(project["id"])
        t.delete_project(gone["id"])
    t._sync_journal(close=False); t.point_store.sync()
    return t, project


def _matrix_action(op, t, project):
    if op == "capture": return lambda: t.add_vertex(fix(9))
    if op == "undo": return t.undo_last
    if op == "point_rotation":
        pointstore.POINT_SEGMENT_BYTES = t.point_store._writer_bytes + 1
        return lambda: t.add_vertex(fix(9))
    if op == "journal_rotation":
        tracking.journal.SEGMENT_MAX_BYTES = t._journal_writer_bytes + 1
        return lambda: t.rename_project(project["id"], "Beta")
    if op == "project_action": return lambda: t.create_project("Beta")
    if op == "compaction": return t.compact


def _replay_image():
    """A store whose point segment lost the tombstone of a journaled undo."""
    device = CountingRam()
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.undo_last()
    close(t)
    segment = t.point_store._segment_path(t.point_store._writer_segment)
    with open(segment, "rb") as source: data = source.read()
    with open(segment, "wb") as target: target.write(data[:data[:-1].rfind(b"\n") + 1])
    unmount("/s")
    return bytes(device.data)


def matrix_run(op, index, kind, base=None):
    """One operation with the leaf call `index` failing (0: none); the trip image's
    two consumed reloads."""
    import cfg
    fresh_logger()
    RESETS[0] = TRIPPED[0] = DEVICE_FAULTS[0] = LEAF_CALLS[0] = 0
    AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
    if op == "replay":
        device = CountingRam(base)
        mount(device, "/s")
        t = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
        before = None
        action = lambda: asyncio.run(t.initialize_async())
    else:
        device = CountingRam()
        mount(device, "/s", fresh=True)
        t, project = _matrix_state(op)
        before = bytes(device.data)
        action = _matrix_action(op, t, project)
    t.set_storage_trip(cfg.storage_trip)
    TRACKER[0] = t
    # Handles opened before the operation are wrapped as later opens are.
    if t.point_store._writer is not None:
        t.point_store._writer = Leafwrap(t.point_store._writer)
    if t._journal_writer is not None:
        t._journal_writer = Leafwrap(t._journal_writer)
    _wrap_opens(True)
    ARMED[0], ARMED[1] = index, KINDS[kind]
    CAUGHT[0] = None
    try:
        action()
    except BaseException as error:
        CAUGHT[0] = error
    unlocked = unlock()
    gc.enable()
    ARMED[0] = 0
    DEVICE_FAIL[0] = 0
    _wrap_opens(False)
    TRACKER[0] = None
    pointstore.POINT_SEGMENT_BYTES = 131072
    tracking.journal.SEGMENT_MAX_BYTES = 131072
    caught = CAUGHT[0]
    result = {"op": op, "index": index, "kind": kind, "calls": LEAF_CALLS[0],
              "resets": RESETS[0], "heap_locked_at_reset": AT_RESET[0], "unlocked": unlocked,
              "device_faults": DEVICE_FAULTS[0],
              "caught": None if caught is None else "%s: %s" % (type(caught).__name__, caught),
              "latch": list(t._latch), "store_latch": list(t.point_store._latch),
              "slot": _slot_list(RTC.memory()),
              "writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0], AT_RESET[3] - AT_FAULT[1]]
              if RESETS[0] else None,
              "writes_after_trip": list(device.after_trip)}
    if not RESETS[0] and caught is None and op != "replay":
        try: close(t)
        except Exception as error: result["close"] = "%s: %s" % (type(error).__name__, error)
    image = bytes(device.data)
    TRIPPED[0] = 0
    try: unmount("/s")
    except Exception: pass
    if before is not None:
        result["before"] = main_boot(before)[0].get("survey")
    result["reloads"] = consumed_reloads(image)
    return result


MATRIX_OPS = ("capture", "undo", "point_rotation", "journal_rotation", "project_action",
              "compaction", "replay")


def scenario_fence_matrix():
    """#138 2a-5: every leaf call index of each operation, three fault kinds (ARG: op)."""
    no_wait()
    base = _replay_image()
    ops = MATRIX_OPS if ARG is None else (ARG,)
    result = {}
    for op in ops:
        clean = matrix_run(op, 0, "enospc", base)
        runs = []
        for index in range(1, clean["calls"] + 1):
            for kind in KINDS:
                runs.append(matrix_run(op, index, kind, base))
        result[op] = {"clean": clean, "runs": runs}
    return result


def scenario_fence_drill():
    """#138 2a-6: one boot of tools/drill/fence_drill_main.py (ARG: job with the RTC
    memory the boot finds and the drill's file); a fresh interpreter per boot."""
    with open(JOB["drill"]) as source: text = source.read()
    namespace = {"__name__": "fence_drill"}
    exec(text, namespace)
    namespace["DRILL_BOOTS"] = JOB["boots"]
    # Heap bytes per block-device call of the asset's own device (GC off meanwhile).
    sample = namespace["RamBlocks"]()
    block, small = bytearray(4096), bytearray(128)
    per_call = {}
    for label, call in (("erase", lambda n: sample.ioctl(6, n % 8)),
                        ("program", lambda n: sample.writeblocks(n % 8, block, 0)),
                        ("read", lambda n: sample.readblocks(n % 8, small, 0))):
        gc.collect(); gc.disable()
        before = gc.mem_alloc()
        for n in range(64): call(n)
        per_call[label] = (gc.mem_alloc() - before) // 64
        gc.enable()
    sample = block = small = None
    gc.collect()
    # Every block-device call of the boot, counted around the asset's own device.
    calls = {"reads": 0, "read_bytes": 0, "programs": 0, "program_bytes": 0, "erases": 0}
    base = namespace["RamBlocks"]

    class Counted(base):
        def readblocks(self, block, buffer, offset=0):
            calls["reads"] += 1; calls["read_bytes"] += len(buffer)
            return base.readblocks(self, block, buffer, offset)

        def writeblocks(self, block, buffer, offset=None):
            calls["programs"] += 1; calls["program_bytes"] += len(buffer)
            if offset is None: calls["erases"] += 1
            return base.writeblocks(self, block, buffer, offset)

        def ioctl(self, op, arg):
            if op == 6: calls["erases"] += 1
            return base.ioctl(self, op, arg)
    namespace["RamBlocks"] = Counted
    outcome_ = ["?"]
    try:
        outcome_[0] = namespace["drill"]()
    except SimulatedReset:
        outcome_[0] = "reset"
    unlock(); gc.enable()
    import cfg_logging
    return {"outcome": outcome_[0], "resets": RESETS[0], "slot": _slot_list(RTC.memory()),
            "blocks": calls, "heap_per_call": per_call, "progress": list(namespace.get("PROGRESS", ())),
            "cfg_imported": "cfg" in sys.modules,
            "faultram": [name for name in os.listdir("/faultram")]
            if "cfg" in sys.modules else None,
            "rtc_bytes": len(RTC.memory()), "parse_slot": hasattr(cfg_logging, "parse_slot"),
            "rtc": ubinascii.b2a_base64(RTC.memory()).decode().strip()}


# --- #146 batch P-R: rewrite publication (§15.1, §15.5 P-R2, P-R3) ----------------
# A point-store rewrite (rewrite_async through a real compaction, or the synchronous
# rewrite()) fails at one real call site. Before the publication attempt nothing is
# published and rc18's cleanup runs; from the attempt on the replacement files stay,
# the store latches op 7 and the production trip resets. Faults come from shims of
# pointstore's os, open and ujson and from instruments placed where the site is (the
# probe's segment list, the live store's cache order); every error is preallocated.
PR_MEM = MemoryError("injected at a rewrite site")
PR_EIO = OSError(5)
PR_ENOSPC = OSError(28)
PR_SITE = [None]          # the armed site
PR_REACHED = [0]          # how often the armed site fired
PR_ITER = [0]             # iterations of a FaultySegments sequence
PR_LIVE = [None]          # the live point store under test
PR_PATH = [None]          # "kept" or "full": the rewrite path the run took
PR_STAT_FAIL = [0]        # 1: the next pointstore stat raises (an unknown outcome)
PR_SCAN_FAIL = [0]        # 1: the next read of a point segment raises
PR_PUBLISHED = [0]        # 1: the new manifest was renamed into place
PR_TRACE = []             # pointstore renames and removes during the rewrite
_PR_REAL = {}
PR_MEM_DUE = MemoryError("injected with a collection due")
PT_EIO_DUE = OSError(5)


def _due(error):
    """Fix-round-1 conditions at a boundary fault, heap unlocked: an unreachable dirty
    LittleFS writer exists and a collection runs at the next heap allocation. A
    collection before the handler's gc.disable() would finalise it and program blocks."""
    _orphan()
    _scrub(8)
    device = DEVICE[0]
    AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
    error.__traceback__ = None      # its preallocated traceback room is reused
    gc.threshold(0)
    return error


def _due_after(device, before):
    """After the call of a due site (before: after_trip right after the call, heap and
    GC untouched): the counts at the fault and the reset, then the orphan collected
    to prove it was there and dirty."""
    result = {"writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0], AT_RESET[3] - AT_FAULT[1]]
              if RESETS[0] else None, "gc_enabled_at_reset": AT_RESET[1]}
    gc.collect(); gc.collect()
    result["orphan_flushed_after"] = device.after_trip[0] - before[0]
    return result


class FaultySegments(list):
    """A probe's segment list whose iteration raises the preallocated MemoryError;
    indexing and len() still work (the strict scan uses only those)."""

    def __iter__(self):
        PR_ITER[0] += 1
        PR_REACHED[0] += 1
        raise PR_MEM


class TrapList(list):
    """The live store's _cache_order after a publication: its slice assignment
    (close_cache) locks the heap and raises the preallocated MemoryError."""

    def __setitem__(self, key, value):
        PR_REACHED[0] += 1
        if PR_SITE[0] == "adopt_due":
            raise _due(PR_MEM_DUE)
        if PR_SITE[0] != "adopt_unlocked":
            LOCKED[0] = 1
            micropython.heap_lock()
        raise PR_MEM


class _PrOs:
    """pointstore's os during a rewrite: the armed site fails at its real call."""

    def __init__(self, real):
        self.real = real

    def __getattr__(self, name):
        return getattr(self.real, name)

    def stat(self, path):
        if PR_STAT_FAIL[0]:
            PR_STAT_FAIL[0] = 0
            raise PR_EIO
        return self.real.stat(path)

    def remove(self, path):
        PR_TRACE.append(["remove", path])
        site = PR_SITE[0]
        if site == "discard" and PR_PUBLISHED[0] and path.endswith(".segments.json.previous") \
                and not PR_REACHED[0]:
            PR_REACHED[0] += 1
            raise PR_EIO                       # H8: housekeeping after the publication
        return self.real.remove(path)

    def rename(self, source, target):
        PR_TRACE.append(["rename", source, target])
        site = PR_SITE[0]
        manifest = target.endswith(".segments.json")
        if site == "main_previous" and target.endswith(".segments.json.previous") \
                and not PR_REACHED[0]:
            PR_REACHED[0] += 1
            raise PR_EIO                       # nothing moved: a definite failure
        if manifest and source.endswith(".segments.json.tmp") and not PR_REACHED[0]:
            if site in ("tmp_main", "uncertain"):
                PR_REACHED[0] += 1
                if site == "uncertain": PR_STAT_FAIL[0] = 1
                raise PR_EIO
            if site == "settled":
                self.real.rename(source, target)
                PR_REACHED[0] += 1
                raise PR_EIO                   # H9: moved, settled by presence
        result = self.real.rename(source, target)
        if manifest and source.endswith(".segments.json.tmp"):
            # The new manifest is in place: arm the sites after the publication.
            PR_PUBLISHED[0] = 1
            if site in ("adopt", "adopt_unlocked", "adopt_due", "close_cache"):
                live = PR_LIVE[0]
                live._cache_order = TrapList(live._cache_order)
            if site == "scan": PR_SCAN_FAIL[0] = 1
        return result


class _PrUjson:
    """pointstore's ujson: dumps of the point manifest raises when armed."""

    def __init__(self, real):
        self.real = real
        self.loads = real.loads

    def dumps(self, value):
        if PR_SITE[0] == "dumps" and isinstance(value, dict) and \
                value.get("kind") == "point_store" and not PR_REACHED[0]:
            PR_REACHED[0] += 1
            raise PR_MEM
        return self.real.dumps(value)


class _PrFile:
    """A manifest temporary file whose write fails (ENOSPC) or whose read differs."""

    def __init__(self, real=None, text=None):
        self.real, self.text = real, text

    def __enter__(self): return self

    def __exit__(self, *args):
        if self.real is not None: self.real.close()

    def write(self, data):
        PR_REACHED[0] += 1
        raise PR_ENOSPC

    def read(self, *args):
        PR_REACHED[0] += 1
        return self.text

    def close(self):
        if self.real is not None: self.real.close()


def _pr_open(path, mode="r", *args):
    site = PR_SITE[0]
    if path.endswith(".segments.json.tmp") and not PR_REACHED[0]:
        if site == "tmp_write" and "w" in mode:
            return _PrFile(_PR_REAL["open"](path, mode, *args))
        if site == "validate" and "r" in mode and "w" not in mode:
            return _PrFile(text='{"generation": -1}')
    if PR_SCAN_FAIL[0] and path.endswith(".pjs") and mode == "r":
        PR_SCAN_FAIL[0] = 0
        PR_REACHED[0] += 1
        raise PR_EIO
    if "w" in mode and path.endswith(".pjs") and PR_LIVE[0] is not None:
        if "-g%08x-" % PR_LIVE[0].generation not in path: PR_PATH[0] = "full"
    return _PR_REAL["open"](path, mode, *args)


def _pr_note(name, started):
    """pointstore's note_storage_step: the timing call in _activate_manifest's finally
    raises once after the new manifest was renamed into place (site "note")."""
    if PR_SITE[0] == "note" and PR_PUBLISHED[0] and name == "point_manifest" and \
            not PR_REACHED[0]:
        PR_REACHED[0] += 1
        raise PR_MEM
    return _PR_REAL["note"](name, started)


def _pr_prefix(self, *args):
    if PR_SITE[0] == "prefix" and self is PR_LIVE[0] and not PR_REACHED[0]:
        PR_REACHED[0] += 1
        raise PR_MEM
    return _PR_REAL["prefix"](self, *args)


def _pr_install(site, live):
    import builtins
    RealStore = pointstore.FlashPointStore
    _PR_REAL.update({"os": pointstore.os, "ujson": pointstore.ujson, "open": builtins.open,
                     "store": RealStore, "prefix": RealStore._prefix_matches,
                     "note": pointstore.note_storage_step})

    class ProbeStore(RealStore):
        """rewrite_async's probe: records the path; with site "list" its segment list
        is replaced by a FaultySegments sequence once its strict scan is complete."""

        def _scan_generation_steps(self, prefix=None, strict=False):
            yield from RealStore._scan_generation_steps(self, prefix, strict)
            PR_PATH[0] = "kept" if self.generation == PR_LIVE[0].generation else "full"
            if PR_SITE[0] == "list":
                self.segments = FaultySegments(self.segments)
    PR_SITE[0], PR_REACHED[0], PR_ITER[0] = site, 0, 0
    PR_LIVE[0], PR_PATH[0] = live, None
    PR_STAT_FAIL[0] = PR_SCAN_FAIL[0] = PR_PUBLISHED[0] = 0
    del PR_TRACE[:]
    pointstore.os = _PrOs(_PR_REAL["os"])
    pointstore.ujson = _PrUjson(_PR_REAL["ujson"])
    pointstore.open = _pr_open
    pointstore.FlashPointStore = ProbeStore
    RealStore._prefix_matches = _pr_prefix
    pointstore.note_storage_step = _pr_note


def _pr_uninstall():
    pointstore.os = _PR_REAL["os"]
    pointstore.ujson = _PR_REAL["ujson"]
    try: del pointstore.open
    except (AttributeError, KeyError): pass
    pointstore.FlashPointStore = _PR_REAL["store"]
    _PR_REAL["store"]._prefix_matches = _PR_REAL["prefix"]
    pointstore.note_storage_step = _PR_REAL["note"]
    PR_SITE[0] = None
    PR_LIVE[0] = None
    PR_STAT_FAIL[0] = PR_SCAN_FAIL[0] = 0


def _pr_survey(path, entry):
    """Alpha (lines A and B; for "full" B is written into A's segment, as pre-V15
    firmware mixed lines) and Beta (line C), Beta deleted. For the synchronous entry
    the compaction defers its rewrite (reserve refused), as before a tool's rewrite."""
    import cfg
    fresh_logger()
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.set_storage_trip(cfg.storage_trip)
    ps = t.point_store
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    t.start_line("Line B", .2)
    if path == "full":
        ps.segment_lines.setdefault(ps._writer_segment, set()).add(t.active_line_id)
    for index in range(3): t.add_vertex(fix(10 + index, 1))
    t.set_line_state("finish")
    beta = t.create_project("Beta")
    t.start_line("Line C", .2)
    for index in range(3): t.add_vertex(fix(20 + index, 2))
    t.set_line_state("finish")
    alpha = [project for project in t.projects if project["name"] == "Alpha"][0]
    t.select_project(alpha["id"])
    t.delete_project(beta["id"])
    if entry == "sync":
        ps.rewrite_temporary_bytes = lambda active_line_ids: 1 << 30
        t.compact()
        del ps.rewrite_temporary_bytes
        ps.close()
    t._sync_journal(close=False); t.point_store.sync()
    return device, t


def _manifest_bytes(name="survey.points-v1.jsonl.segments.json"):
    try:
        with open(name, "rb") as source: return ubinascii.b2a_base64(source.read()).decode()
    except OSError:
        return None


def _pjs():
    return sorted(name for name in os.listdir() if name.endswith(".pjs"))


def pr_case(entry, path, site):
    """One rewrite on a fresh volume, faulted at site; the run, its trip image reloaded."""
    device, t = _pr_survey(path, entry)
    ps = t.point_store
    acknowledged = survey(t)
    before = bytes(device.data)
    manifest_before, files_before = _manifest_bytes(), _pjs()
    old_generation = ps.generation
    RESETS[0] = 0; TRIPPED[0] = 0
    AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
    _pr_install(site, ps)
    counts = list(device.counts)
    CAUGHT[0] = None
    try:
        if entry == "async":
            t.compact()
        else:
            PR_PATH[0] = "kept"
            ps.rewrite([line["id"] for project in t.projects for line in project["lines"]])
        outcome_ = "ok"
    except SimulatedReset:
        outcome_ = "reset"
    except Exception as error:
        CAUGHT[0] = error
        outcome_ = "error"
    if RESETS[0]:
        outcome_ = "reset"         # what the simulation unwinds after the reset never runs
    gc.threshold(-1)
    unlocked = unlock()
    after_call = list(device.after_trip)      # GC still off: nothing collected yet
    gc_at_reset = AT_RESET[1]
    gc.enable()
    due = _due_after(device, after_call) if site == "adopt_due" else None
    reached, iterations, taken = PR_REACHED[0], PR_ITER[0], PR_PATH[0]
    trace = [[entry_[0]] + [name.rsplit("/", 1)[-1] for name in entry_[1:]]
             for entry_ in PR_TRACE]
    _pr_uninstall()
    caught = CAUGHT[0]
    CAUGHT[0] = None
    image = bytes(device.data)
    result = {"entry": entry, "path": path, "site": site, "path_taken": taken,
              "outcome": outcome_,
              "error": ("%s: %s" % (type(caught).__name__, caught)) if caught else None,
              "reached": reached, "iterations": iterations, "resets": RESETS[0],
              "unlocked": unlocked, "gc_enabled_at_reset": gc_at_reset,
              "writes_after_trip": after_call,
              "writes": [device.counts[0] - counts[0], device.counts[1] - counts[1]],
              "store_latch": list(ps._latch), "tracker_latch": list(t._latch),
              "slot": _slot_list(RTC.memory()), "due": due,
              "old_generation": old_generation, "generation": t.point_store.generation,
              "manifest_unchanged": _manifest_bytes() == manifest_before,
              "files_before": files_before, "files_after": _pjs(),
              "names_after": sorted(os.listdir()), "trace": trace,
              "acknowledged": acknowledged}
    # The continuation: a new line and a capture. Refused when latched (the device
    # would be resetting); accepted otherwise, and then present in both reloads.
    counts = list(device.counts)
    after_trip = list(device.after_trip)

    def continuation():
        t.start_line("Line D", .2)
        t.add_vertex(fix(30, 3))
        t._sync_journal(close=False); t.point_store.sync()
    result["continuation"] = attempt(continuation)
    result["continuation_writes"] = [device.counts[0] - counts[0] +
                                     device.after_trip[0] - after_trip[0],
                                     device.counts[1] - counts[1] +
                                     device.after_trip[1] - after_trip[1]]
    result["continued"] = lines_of(t)
    TRIPPED[0] = 0
    result["trip"] = consumed_reloads(image)
    result["final"] = consumed_reloads(bytes(device.data))
    result["before"] = consumed_reloads(before)
    try: unmount("/s")
    except Exception: pass
    gc.collect()
    return result


PR_CASES = {
    "async": {"full": ("none", "list", "dumps", "prefix", "tmp_write", "validate",
                       "main_previous", "tmp_main", "uncertain", "adopt", "adopt_due",
                       "note", "settled", "discard"),
              "kept": ("none", "list", "dumps", "prefix", "tmp_write", "validate",
                       "main_previous", "tmp_main", "uncertain", "adopt", "note", "settled",
                       "discard")},
    "sync": {"kept": ("none", "tmp_write", "main_previous", "tmp_main", "uncertain",
                      "scan", "settled", "discard"),
             "full": ("none", "tmp_write", "main_previous", "tmp_main", "uncertain",
                      "close_cache", "settled", "discard")}}


def scenario_pub_rewrite():
    """#146 P-R: ARG "async" or "sync", optionally ":path:site" for one case."""
    no_wait()
    _grow_traceback(PR_MEM_DUE)
    parts = (ARG or "async").split(":")
    entry = parts[0]
    if len(parts) == 3:
        return [pr_case(entry, parts[1], parts[2])]
    return [pr_case(entry, path, site) for path in ("full", "kept")
            for site in PR_CASES[entry][path]]


# --- #146 batch P-T: restore and reactivation commit boundary (§15.2, P-T1..P-T3) ----
# A restore (restore_ndjson, restore_ndjson_async) or a reactivation fails at one
# real call site. Before the commit rename attempt nothing is published and rc18's
# cleanup runs; from the attempt through completed RAM adoption every failure
# refuses (_refuse_after_commit: latch op 11 or 12, trip) and the next start-up
# completes the published transaction or drops the unpublished staging. The
# filesystem shims of tracking.restore, tracking.journal, tracking.reactivation and
# pointstore count every rename and remove after the commit rename; "install:N"
# fails the N-th with a definite error (nothing done). Names are synthetic.
PT_EIO = OSError(5)
PT_ENOSPC = OSError(28)
PT_MEM = MemoryError("injected at a commit-boundary site")
PT_VALUE = ValueError("injected in the inventory renewal")
PT_SITE = [None]
PT_N = [0]                # install:N: the N-th mutating call after the commit fails
PT_PHASE = [0]            # 1 once the commit record was renamed into place
PT_CALLS = [0]            # mutating calls after the commit
PT_REACHED = [0]
PT_PASSES = [0]           # installation passes of the live tracker
PT_ADOPTED = [0]          # 1 once the live tracker's RAM adoption returned
PT_ARMED = [0]            # h4 sites: armed after the inventory renewal
PT_TRACE = []
PT_RECORD = [None]        # the commit record's file name (restore or reactivation)
_PT_REAL = {}


def _pt_present(real, path):
    try:
        real.stat(path); return True
    except OSError:
        return False


class _PtOs:
    """One module's os: records and, when armed, fails a rename, remove, stat or
    listdir at its real call."""

    def __init__(self, real, label):
        self.real, self.label = real, label

    def __getattr__(self, name):
        return getattr(self.real, name)

    def _nth(self):
        if not PT_PHASE[0]:
            return False
        PT_CALLS[0] += 1
        if PT_SITE[0] == "install" and PT_CALLS[0] == PT_N[0]:
            PT_REACHED[0] += 1
            return True
        return False

    def stat(self, path):
        site = PT_SITE[0]
        if site == "stat" and not PT_PHASE[0] and self.label == "restore" and \
                path.endswith(".restore.index.json") and not PT_REACHED[0]:
            PT_REACHED[0] += 1
            raise PT_EIO
        if PT_ARMED[0] and ((site == "h4_journal" and self.label == "journal") or
                            (site == "h4_points" and self.label == "points")):
            PT_ARMED[0] = 0
            PT_REACHED[0] += 1
            raise PT_EIO
        return self.real.stat(path)

    def listdir(self, *args):
        if PT_SITE[0] == "h2_list" and PT_PHASE[0] and self.label == "restore" and \
                not PT_REACHED[0]:
            PT_REACHED[0] += 1
            PT_TRACE.append([self.label, "listdir", "-", 0])
            raise PT_EIO
        return self.real.listdir(*args)

    def remove(self, path):
        existed = _pt_present(self.real, path)
        name = path.rsplit("/", 1)[-1]
        site = PT_SITE[0]
        if PT_PHASE[0]:
            PT_TRACE.append([self.label, "remove", name, 1 if existed else 0,
                             PT_TAG[0], PT_ADOPTED[0]])
        if self._nth():
            raise PT_EIO
        if PT_PHASE[0] and not PT_REACHED[0]:
            if site == "h1" and self.label == "restore" and name.endswith(".pjs") and \
                    ".g%08x-" % PT_OLD[0] in name:
                PT_REACHED[0] += 1
                raise PT_EIO
            if site == "h2_remove" and self.label == "restore" and ".restore." in name:
                PT_REACHED[0] += 1
                raise PT_EIO
            if site == "h7" and self.label == "restore" and existed and \
                    ".restore." not in name and not name.endswith(".pjs"):
                self.real.remove(path)
                PT_REACHED[0] += 1
                raise PT_EIO                     # removed: settled by absence
            if site == "h8" and self.label == "points" and PT_PUB[0] and \
                    name.endswith(".previous"):
                PT_REACHED[0] += 1
                raise PT_EIO
        return self.real.remove(path)

    def rename(self, source, target):
        name, site = target.rsplit("/", 1)[-1], PT_SITE[0]
        commit = name == PT_RECORD[0] and source.endswith(".tmp")
        if PT_PHASE[0]:
            PT_TRACE.append([self.label, "rename", source.rsplit("/", 1)[-1], name,
                             PT_TAG[0], PT_ADOPTED[0]])
        if self._nth():
            raise PT_EIO
        if commit and not PT_PHASE[0]:
            if site == "commit_locked_before":
                PT_REACHED[0] += 1
                LOCKED[0] = 1
                micropython.heap_lock()
                raise PT_MEM
            result = self.real.rename(source, target)
            PT_PHASE[0] = 1
            if site == "commit_io":
                PT_REACHED[0] += 1
                raise PT_EIO
            if site == "commit_due":
                PT_REACHED[0] += 1
                raise _due(PT_EIO_DUE)
            if site == "commit_locked_after":
                PT_REACHED[0] += 1
                LOCKED[0] = 1
                micropython.heap_lock()
                raise PT_MEM
            return result
        if PT_PHASE[0] and self.label == "points" and source.endswith(".segments.json.tmp"):
            PT_PUB[0] = 1
        if site == "h9" and PT_PHASE[0] and self.label == "points" and \
                source.endswith(".segments.json.tmp") and not PT_REACHED[0]:
            self.real.rename(source, target)
            PT_REACHED[0] += 1
            raise PT_EIO                         # moved: settled by presence
        return self.real.rename(source, target)


PT_OLD = [0]              # the live point generation before the restore
PT_TAG = [None]           # "index" while the reactivation refreshes its index (H3)
PT_PUB = [0]              # 1 once a point manifest was renamed into place after the commit


class _PtFile:
    def __init__(self, real=None, text=None):
        self.real, self.text = real, text

    def __enter__(self): return self

    def __exit__(self, *args):
        if self.real is not None: self.real.close()

    def write(self, data):
        PT_REACHED[0] += 1
        raise PT_ENOSPC

    def read(self, *args):
        PT_REACHED[0] += 1
        return self.text


def _pt_open(path, mode="r", *args):
    site = PT_SITE[0]
    if path.endswith(".commit.json.tmp") and not PT_PHASE[0] and not PT_REACHED[0]:
        if site == "tmp_write" and "w" in mode:
            return _PtFile(_PT_REAL["open"](path, mode, *args))
        if site == "verify" and "w" not in mode:
            return _PtFile(text="{}")
    return _PT_REAL["open"](path, mode, *args)


def _pt_install(site, n=0):
    import builtins
    import tracking.restore
    import tracking.journal
    import tracking.reactivation
    import tracking.recording
    PT_SITE[0], PT_N[0] = site, n
    PT_PHASE[0] = PT_CALLS[0] = PT_REACHED[0] = PT_PASSES[0] = PT_ADOPTED[0] = 0
    PT_ARMED[0] = PT_PUB[0] = 0
    del PT_TRACE[:]
    _PT_REAL.update({"open": builtins.open, "os": os,
                     "epoch": tracking.recording._new_inventory_epoch})
    for module, label in ((tracking.restore, "restore"), (tracking.journal, "journal"),
                          (tracking.reactivation, "reactivation"), (pointstore, "points")):
        module.os = _PtOs(os, label)
    tracking.restore.open = _pt_open
    tracking.reactivation.open = _pt_open

    def epoch():
        if PT_SITE[0] == "adopt_inventory" and PT_PHASE[0] and not PT_REACHED[0]:
            PT_REACHED[0] += 1
            raise PT_VALUE
        return _PT_REAL["epoch"]()
    tracking.recording._new_inventory_epoch = epoch


def _pt_uninstall():
    import tracking.restore
    import tracking.journal
    import tracking.reactivation
    import tracking.recording
    for module in (tracking.restore, tracking.journal, tracking.reactivation, pointstore):
        module.os = os
    for module in (tracking.restore, tracking.reactivation):
        try: del module.open
        except (AttributeError, KeyError): pass
    tracking.recording._new_inventory_epoch = _PT_REAL["epoch"]
    PT_SITE[0] = None
    PT_ARMED[0] = 0


def _pt_instrument(t, site):
    """Instance-level instruments of the live tracker: pass counter, adoption flag,
    the h4 arming point and the locked MemoryError in _reset_profile_cache."""
    real_roll = t._restore_roll_forward_steps
    real_adopt = t._adopt_restored_state
    real_renew = t._renew_inventory

    def roll(record):
        PT_PASSES[0] += 1
        return real_roll(record)

    def adopt(*args):
        real_adopt(*args)
        PT_ADOPTED[0] = 1

    def renew():
        real_renew()
        if PT_SITE[0] in ("h4_journal", "h4_points") and PT_PHASE[0]:
            PT_ARMED[0] = 1

    def profile_cache():
        if PT_SITE[0] == "adopt_profile":
            PT_REACHED[0] += 1
            LOCKED[0] = 1
            micropython.heap_lock()
            raise PT_MEM
        t._last_profile_limits = None
        t._last_profile_id = None
    t._restore_roll_forward_steps = roll
    t._adopt_restored_state = adopt
    t._renew_inventory = renew
    if site == "adopt_profile":
        t._reset_profile_cache = profile_cache


def _pt_backup():
    """The NDJSON backup of a synthetic source survey, built on a volume of its own."""
    mount(Ram(), "/src", fresh=True)
    source = tracking.Tracker("source")
    source.create_project("Source")
    source.start_line("Line S", .2)
    for index in range(4): source.add_vertex(fix(index, 5))
    source.add_asset("tree", "Asset S", "", fix(70, 5))
    source.set_line_state("finish")
    lines = list(source.iter_backup_ndjson())
    expected = survey(source)
    close(source)
    unmount("/src")
    return lines, expected


PT_BACKUP = [None]


def _pt_live():
    import cfg
    fresh_logger()
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.set_storage_trip(cfg.storage_trip)
    t.create_project("Before")
    t.start_line("Line B", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    t._write_index()
    # A stale index fallback candidate: its removal is a class R part of H7.
    with open("survey.index.json", "rb") as source: data = source.read()
    with open("survey.index.json.previous", "wb") as target: target.write(data)
    t._sync_journal(close=False); t.point_store.sync()
    return device, t


def _staging_names():
    return sorted(name for name in os.listdir() if ".restore." in name or ".stage." in name)


def _record_bytes(name):
    try:
        with open(name, "rb") as source: return ubinascii.b2a_base64(source.read()).decode()
    except OSError:
        return None


def _pt_unlock(device):
    """After the call: the heap unlocked once (if a site locked it), the writes after
    the trip noted while the GC is still off, then the GC on."""
    gc.threshold(-1)
    unlocked = unlock()
    after_call = list(device.after_trip)
    gc_at_reset = AT_RESET[1]
    gc.enable()
    return unlocked, gc_at_reset, after_call


def _pt_result(kind, entry, site, n, device, t, outcome_, caught, unlocked, extra):
    gc_at_reset = unlocked[1]
    unlocked = unlocked[0]
    result = {"kind": kind, "entry": entry, "site": site, "n": n, "outcome": outcome_,
              "error": ("%s: %s" % (type(caught).__name__, caught)) if caught else None,
              "reached": PT_REACHED[0], "passes": PT_PASSES[0], "adopted": PT_ADOPTED[0],
              "calls_after_commit": PT_CALLS[0], "phase": PT_PHASE[0],
              "trace": [list(item) for item in PT_TRACE],
              "resets": RESETS[0], "unlocked": unlocked, "gc_enabled_at_reset": gc_at_reset,
              "writes_after_trip": extra.pop("after_call"),
              "tracker_latch": list(t._latch), "store_latch": list(t.point_store._latch),
              "loaded": t._loaded, "install_pending": t._install_pending,
              "pending_fixes": len(t._pending_fixes),
              "slot": _slot_list(RTC.memory()), "record": _record_bytes(PT_RECORD[0]),
              "staging": _staging_names(), "names": sorted(os.listdir())}
    result.update(extra)
    _pt_uninstall()
    return result


def _pt_continue(result, device, t, image):
    """The continuation, then the trip image and the final image, two start-ups each."""
    os.chdir("/s")                     # the reloads of the image before left /s
    counts = list(device.counts)
    after_trip = list(device.after_trip)

    def continuation():
        t.select_project(t.projects[0]["id"])
        t.start_line("Line N", .2)
        t.add_vertex(fix(40, 4))
        t._sync_journal(close=False); t.point_store.sync()
    result["continuation"] = attempt(continuation)
    result["continuation_writes"] = [device.counts[0] - counts[0] +
                                     device.after_trip[0] - after_trip[0],
                                     device.counts[1] - counts[1] +
                                     device.after_trip[1] - after_trip[1]]
    TRIPPED[0] = 0
    result["trip"] = consumed_reloads(image)
    result["final"] = consumed_reloads(bytes(device.data))
    try: unmount("/s")
    except Exception: pass
    gc.collect()
    return result


def _pt_drive(entry, steps_call, site):
    """Run the operation synchronously or through the asynchronous runner; the
    cancellation sites cancel the task at their point (before the commit rename,
    after it, after the adoption)."""
    if entry == "sync":
        return steps_call(False)
    task = [None]

    async def watcher():
        while True:
            await asyncio.sleep_ms(0)
            if task[0].done(): return
            if (site == "cancel_before" and PT_CALLS[0] == 0 and _staging_names() or
                    site == "cancel_between" and PT_PHASE[0] or
                    site == "cancel_after" and PT_ADOPTED[0]):
                PT_REACHED[0] += 1
                task[0].cancel()
                return

    async def main():
        task[0] = asyncio.create_task(steps_call(True))
        if site.startswith("cancel"):
            asyncio.create_task(watcher())
        return await task[0]
    return asyncio.run(main())


def pt_restore_case(entry, site, n=0):
    lines, expected = PT_BACKUP[0]
    device, t = _pt_live()
    acknowledged = survey(t)
    before = bytes(device.data)
    PT_RECORD[0] = "survey.restore.commit.json"
    PT_OLD[0] = t.point_store.generation
    manifest_before = _manifest_bytes()
    RESETS[0] = 0; TRIPPED[0] = 0
    AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
    _pt_install(site, n)
    _pt_instrument(t, site)
    CAUGHT[0] = None

    def call(asynchronous):
        if asynchronous: return t.restore_ndjson_async(iter(list(lines)))
        return t.restore_ndjson(iter(list(lines)))
    try:
        _pt_drive(entry, call, site)
        outcome_ = "ok"
    except SimulatedReset:
        outcome_ = "reset"
    except asyncio.CancelledError:
        outcome_ = "cancelled"
    except Exception as error:
        CAUGHT[0] = error
        outcome_ = "error"
    if RESETS[0]:
        # The device ends at the reset; what the simulation unwinds afterwards (under
        # a still locked heap) never runs there. writes_after_trip proves no effect.
        outcome_ = "reset"
    unlocked = _pt_unlock(device)
    after_call = unlocked[2]
    due = _due_after(device, after_call) if site == "commit_due" else None
    caught = CAUGHT[0]
    CAUGHT[0] = None
    image = bytes(device.data)
    result = _pt_result("restore", entry, site, n, device, t, outcome_, caught, unlocked,
                        {"acknowledged": acknowledged, "expected": expected,
                         "after_call": after_call,
                         "manifest_unchanged": _manifest_bytes() == manifest_before,
                         "due": due,
                         "startup": dict(__import__("state").app.stats.get(
                             "tracking_startup") or {})})
    result["before"] = consumed_reloads(before)
    return _pt_continue(result, device, t, image)


PT_RESTORE_SITES = ("none", "stat", "tmp_write", "verify", "commit_io", "commit_due",
                    "commit_locked_before",
                    "commit_locked_after", "adopt_profile", "adopt_inventory", "h1", "h2_remove",
                    "h2_list", "h4_journal", "h4_points", "h7", "h8", "h9")
PT_CANCEL_SITES = ("cancel_before", "cancel_between", "cancel_after")


def scenario_pub_restore():
    """#146 P-T1/P-T2: ARG "sync" or "async"[:site[:n]]; without a site every named
    site, then install:N for N = 1, 2, ... until a run reaches no N-th call."""
    no_wait()
    _grow_traceback(PT_EIO_DUE)
    PT_BACKUP[0] = _pt_backup()
    parts = (ARG or "sync").split(":")
    entry = parts[0]
    if len(parts) > 1:
        return [pt_restore_case(entry, parts[1], int(parts[2]) if len(parts) > 2 else 0)]
    runs = [pt_restore_case(entry, site) for site in PT_RESTORE_SITES]
    if entry == "async":
        runs += [pt_restore_case(entry, site) for site in PT_CANCEL_SITES]
    n = 1
    while True:
        run = pt_restore_case(entry, "install", n)
        runs.append(run)
        if not run["reached"]:
            break
        n += 1
    return runs




def _pt_react_instrument(t, site):
    """The reactivating tracker: adoption done after its storage measurement; the
    index refresh tagged (H3); _raise_high_water under a locked heap."""
    real_measure = t._measure_storage_bytes
    real_index = t._write_index
    real_raise = t._raise_high_water

    def measure(*args, **kwargs):
        value = real_measure(*args, **kwargs)
        if PT_PHASE[0] and kwargs.get("adopt"): PT_ADOPTED[0] = 1
        return value

    def write_index():
        PT_TAG[0] = "index" if PT_PHASE[0] and not PT_ADOPTED[0] else None
        try:
            return real_index()
        finally:
            PT_TAG[0] = None

    def raise_high_water(project):
        if site == "adopt_locked" and PT_PHASE[0]:
            PT_REACHED[0] += 1
            LOCKED[0] = 1
            micropython.heap_lock()                  # the real [0, 0, 0] allocation fails
        return real_raise(project)
    t._measure_storage_bytes = measure
    t._write_index = write_index
    t._raise_high_water = raise_high_water


class _PtReactOs(_PtOs):
    """As _PtOs; site h3 fails the index publication of the refresh (H3)."""

    def rename(self, source, target):
        if PT_SITE[0].startswith("h3") and PT_TAG[0] == "index" and self.label == "journal" and \
                not PT_REACHED[0]:
            PT_REACHED[0] += 1
            PT_TRACE.append([self.label, "rename", source.rsplit("/", 1)[-1],
                             target.rsplit("/", 1)[-1], "index", PT_ADOPTED[0]])
            if PT_SITE[0] == "h3_rtc": SINK_FAULT[0] = "rtc"
            if PT_SITE[0] == "h3_file": SINK_FAULT[0] = "file"
            raise PT_EIO
        return _PtOs.rename(self, source, target)


def _pt_react_live():
    import cfg
    fresh_logger()
    # Each case starts with the error log's rate limit cleared, so the H3 warning
    # reaches the error-log file sink in every case, not only in the first one.
    cfg._logger.reset_error_state()
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.set_storage_trip(cfg.storage_trip)
    alpha = t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    t.create_project("Other")
    archive = t.archive_project(alpha["id"])
    t._sync_journal(close=False); t.point_store.sync()
    return device, t, archive["id"]


def pt_react_case(entry, site, n=0):
    device, t, archive_id = _pt_react_live()
    acknowledged = survey(t)
    before = bytes(device.data)
    PT_RECORD[0] = "survey.reactivate.commit.json"
    PT_OLD[0] = t.point_store.generation
    manifest_before = _manifest_bytes()
    RESETS[0] = 0; TRIPPED[0] = 0
    AT_RESET[0] = AT_RESET[1] = AT_RESET[2] = AT_RESET[3] = 0
    _pt_install(site, n)
    import tracking.restore
    import tracking.journal
    import tracking.reactivation
    for module, label in ((tracking.restore, "restore"), (tracking.journal, "journal"),
                          (tracking.reactivation, "reactivation"), (pointstore, "points")):
        module.os = _PtReactOs(os, label)
    PT_TAG[0] = None
    SINK_FAULT[0], SINK_HIT[0] = None, 0
    import cfg_logging
    if site == "h3_file":
        import builtins
        real_open = builtins.open

        def sink_open(path, mode="r", *args):
            if SINK_FAULT[0] == "file" and "a" in mode and path.endswith("errors.log"):
                SINK_FAULT[0] = None
                SINK_HIT[0] += 1
                raise PT_EIO                 # cfg_logging's file sink swallows it (H3 path)
            return real_open(path, mode, *args)
        cfg_logging.open = sink_open
    _pt_react_instrument(t, site)
    CAUGHT[0] = None
    answer = [None]

    def call(asynchronous):
        if asynchronous: return t.reactivate_archive_async(archive_id)

        def run():
            answer[0] = t.reactivate_archive(archive_id)["id"]
        return run()
    try:
        value = _pt_drive(entry, call, site)
        if entry == "async": answer[0] = value["id"]
        outcome_ = "ok"
    except SimulatedReset:
        outcome_ = "reset"
    except asyncio.CancelledError:
        outcome_ = "cancelled"
    except Exception as error:
        CAUGHT[0] = error
        outcome_ = "error"
    if RESETS[0]:
        outcome_ = "reset"         # what the simulation unwinds after the reset never runs
    unlocked = _pt_unlock(device)
    after_call = unlocked[2]
    due = _due_after(device, after_call) if site == "commit_due" else None
    try: del cfg_logging.open
    except (AttributeError, KeyError): pass
    sink = [SINK_HIT[0], SINK_FAULT[0]]
    SINK_FAULT[0] = None
    caught = CAUGHT[0]
    CAUGHT[0] = None
    image = bytes(device.data)
    result = _pt_result("reactivation", entry, site, n, device, t, outcome_, caught, unlocked,
                        {"acknowledged": acknowledged, "after_call": after_call,
                         "manifest_unchanged": _manifest_bytes() == manifest_before,
                         "answer": answer[0],
                         "progress": dict(t.operation_progress)
                         if isinstance(t.operation_progress, dict) else None,
                         "index_pending": t._pending_point_events, "due": due,
                         "sink": sink})
    result["before"] = consumed_reloads(before)
    return _pt_continue(result, device, t, image)


PT_REACT_SITES = ("none", "commit_locked", "commit_due", "commit_locked_before", "adopt_locked",
                  "h3", "h3_rtc", "h3_file")


def scenario_pub_react():
    """#146 P-T3: ARG "sync" or "async"[:site[:n]]; without a site every named site,
    then install:N for N = 1, 2, ... until a run reaches no N-th call."""
    no_wait()
    _grow_traceback(PT_EIO_DUE)
    parts = (ARG or "sync").split(":")
    entry = parts[0]
    if len(parts) > 1:
        site = parts[1]
        if site == "commit_locked": site = "commit_locked_after"
        return [pt_react_case(entry, site, int(parts[2]) if len(parts) > 2 else 0)]
    runs = [pt_react_case(entry, "commit_locked_after" if site == "commit_locked" else site)
            for site in PT_REACT_SITES]
    if entry == "async":
        runs += [pt_react_case(entry, site) for site in PT_CANCEL_SITES]
    n = 1
    while True:
        run = pt_react_case(entry, "install", n)
        runs.append(run)
        if not run["reached"]:
            break
        n += 1
    return runs


# --- rc21 Part M (#153): point data without a usable point-file list -------------
MANIFEST = "survey.points-v1.jsonl.segments.json"
POINTS = "survey.points-v1.jsonl"
M_MESSAGE = ("Point-store file list is missing or unreadable while point files exist; "
             "survey storage remains unavailable; files retained.")


class GenerationClock:
    """pointstore's time module with a settable time(), the source of a first
    segment's generation (_ensure_writer); everything else is the real module."""

    def __init__(self, real):
        self.real, self.value = real, None

    def __getattr__(self, name):
        return getattr(self.real, name)

    def time(self):
        return self.real.time() if self.value is None else self.value


def _m_build(kind, blocks=256):
    """An image after a clean shutdown (synthetic names).

    plain:     Alpha: Line A (3 points, open), one segment.
    compacted: plain after one storage maintenance.
    kept:      Alpha: Line A (segment 1), Beta: Line C (segment 2, project deleted),
               Alpha: Line B (segment 3, open). A rewrite keeps [1, 3].
    mixed:     Alpha: Lines A and B in segment 1 (as pre-V15 firmware mixed lines),
               Beta: Line C (segment 2, project deleted). A rewrite is a full copy."""
    device = Ram(b"\xff" * (BLOCK * blocks))
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    ps = t.point_store
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    if kind == "compacted":
        t.compact()
    if kind in ("kept", "mixed"):
        t.set_line_state("finish")
        if kind == "mixed":
            t.start_line("Line B", .2)
            ps.segment_lines.setdefault(ps._writer_segment, set()).add(t.active_line_id)
            for index in range(3): t.add_vertex(fix(10 + index, 1))
            t.set_line_state("finish")
        beta = t.create_project("Beta")
        t.start_line("Line C", .2)
        for index in range(3): t.add_vertex(fix(20 + index, 3))
        t.set_line_state("finish")
        alpha = [project for project in t.projects if project["name"] == "Alpha"][0]
        t.select_project(alpha["id"])
        t.delete_project(beta["id"])
        if kind == "kept":
            t.start_line("Line B", .2)
            for index in range(3): t.add_vertex(fix(10 + index, 2))
    close(t)
    image = bytes(device.data)
    unmount("/s")
    return image


def _m_with_files(base, change, blocks=256):
    """base's image (None: an empty formatted volume) after change() ran on it."""
    if base is None:
        device = Ram(b"\xff" * (BLOCK * blocks))
        vfs.VfsLfs2.mkfs(device)
    else:
        device = Ram(base)
    mount(device, "/m")
    change()
    image = bytes(device.data)
    unmount("/m")
    return image


def _m_point_files():
    """Every point file of the mounted volume and its bytes."""
    value = {}
    for name in _pjs():
        with open(name, "rb") as source: value[name] = source.read()
    return value


def _m_sizes(files_):
    return dict((name[len(POINTS) + 1:], len(body)) for name, body in files_.items())


def _m_tar_members(tracker):
    """The raw store download, parsed: member name -> bytes."""
    tar = b"".join(bytes(chunk) for chunk in tracker.iter_raw_store_tar())
    members, pos = {}, 0
    while tar[pos:pos + 512] != b"\0" * 512:
        head = tar[pos:pos + 512]
        name = head[:100].split(b"\0")[0].decode()
        size = int(head[124:136].split(b"\0")[0].strip() or b"0", 8)
        members[name] = tar[pos + 512:pos + 512 + size]
        pos += 512 + ((size + 511) // 512) * 512
    return members


def _raw_offer(tracker, state):
    """raw_export_refusal() as main.tracking_startup_task leaves the tracker: None = offered."""
    if state["state"] == "error":
        tracker._loaded = False
        tracker.load_attempts = 1
        tracker.final_load_failure = 1
    else:
        tracker._loaded = state["state"] == "ready"
    return tracker.raw_export_refusal(False)


def _startup(tracker):
    """initialize_async as main.tracking_startup_task runs it; the state it publishes."""
    try:
        asyncio.run(tracker.initialize_async())
        return {"state": "ready", "lines": lines_of(tracker),
                "projects": sorted(project["name"] for project in tracker.projects)}
    except SimulatedReset:
        unlock(); gc.enable()
        return {"state": "reset", "slot": _slot_list(RTC.memory())}
    except Exception as error:
        reason = tracker.startup_error or {"code": "survey_recovery_failed",
                                           "cause": tracker.load_cause(error),
                                           "message": str(error)}
        return dict(reason, state="error", type=type(error).__name__)


M_CHECKS = [0]           # calls of Tracker._refuse_unlisted_points (0 where it does not exist)
M_COUNTING = [0]         # 1 once the check is wrapped


def _m_count_checks():
    """Count every call of the Part M check (wrapped once per interpreter)."""
    real = getattr(tracking.Tracker, "_refuse_unlisted_points", None)
    if real is None or M_COUNTING[0]:
        return

    def counted(self):
        M_CHECKS[0] += 1
        return real(self)
    M_COUNTING[0] = 1
    tracking.Tracker._refuse_unlisted_points = counted


def m_start(image, expected, capture=True):
    """One start as main.py runs it, the production trip wired. A failed start: a
    capture attempt (and the store's block writes during it) and the raw download,
    parsed and compared with expected. A ready start: a capture into the open line,
    or into a new one. (state, image after the start)."""
    import cfg
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam(image)
    mount(device, "/boot")
    t = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
    t.set_storage_trip(cfg.storage_trip)
    _m_count_checks()
    checks = M_CHECKS[0]
    state = _startup(t)
    state["m_checks"] = M_CHECKS[0] - checks
    state["raw_export_refusal"] = _raw_offer(t, state)
    if state["state"] == "error":
        before = list(device.counts)
        try:
            t.add_vertex(fix(800))
            state["capture"] = "ACCEPTED"
        except Exception as error:
            state["capture"] = "refused: %s: %s" % (type(error).__name__, error)
        state["survey_loaded"] = t.is_loaded()
        state["capture_block_writes"] = [device.counts[0] - before[0],
                                         device.counts[1] - before[1]]
        if state["raw_export_refusal"] is None:
            members = _m_tar_members(t)
            end = members.get("RAW-EXPORT-END.json")
            state["raw_round_trip"] = bool(
                end is not None and json.loads(end)["complete"] and
                all(members.get(name) == body for name, body in expected.items()))
            state["raw_point_members"] = sorted(name for name in members if name.endswith(".pjs"))
            members = None
    elif state["state"] == "ready" and capture:
        if not t.projects: t.create_project("Synthetic")
        if t.active_project_id is None: t.select_project(t.projects[0]["id"])
        state["capture"] = attempt(lambda: (t.active_line_id or
                                            t.start_line("Synthetic continuation", .2),
                                            t.add_vertex(fix(90))))
        state["lines_after_capture"] = lines_of(t)
    state["writer_open"] = t.point_store._writer is not None
    state["resets"] = RESETS[0]
    try: close(t)
    except Exception: pass
    now = _m_point_files()
    state["point_files_byte_identical"] = all(now.get(name) == body
                                              for name, body in expected.items())
    state["point_files"] = _m_sizes(now)
    TRIPPED[0] = 0
    image = bytes(device.data)
    unmount("/boot")
    asyncio.new_event_loop()
    gc.collect()
    return state, image


def m_starts(image, count=3, capture=True):
    """count consumed starts; each on the image the previous one left."""
    device = Ram(image)
    mount(device, "/m")
    expected = _m_point_files()
    listing_ = listing()
    unmount("/m")
    starts = []
    for _ in range(count):
        state, image = m_start(image, expected, capture)
        starts.append(state)
    return {"point_files_before": _m_sizes(expected), "listing_before": listing_,
            "starts": starts}


def m_damage(kind):
    """The point-file list of the mounted volume made unusable in one way."""
    if kind == "missing":
        os.remove(MANIFEST)
        return
    with open(MANIFEST, "rb") as source: raw = source.read()
    if kind == "empty": data = b""
    elif kind == "cut": data = raw[:len(raw) // 2]
    elif kind == "cut_last_byte": data = raw[:-1]
    elif kind == "not_json": data = b"{broken"
    elif kind == "ff_bytes": data = b"\xff" * len(raw)
    else:
        value = json.loads(raw)
        if kind == "unknown_schema": value["schema"] = 99
        elif kind == "schema_2": value["schema"] = 2
        elif kind == "wrong_kind": value["kind"] = "other"
        elif kind == "generation_0": value["generation"] = 0
        elif kind == "names_a_missing_segment": value["segments"] = [7]
        elif kind == "segments_not_a_list": value["segments"] = "x"
        elif kind == "strings_entry_a_list": value["strings"] = [[]]
        elif kind == "strings_entry_an_object": value["strings"] = [{}]
        else: raise ValueError(kind)
        data = json.dumps(value).encode()
    with open(MANIFEST, "wb") as target: target.write(data)


M_KINDS = ("missing", "empty", "cut", "cut_last_byte", "not_json", "ff_bytes",
           "unknown_schema", "wrong_kind", "generation_0", "names_a_missing_segment",
           "segments_not_a_list", "schema_2")
M_LATE = ("strings_entry_a_list", "strings_entry_an_object")


def _m_generation():
    return int(_pjs()[0].split(".g")[1][:8], 16)


def m_kind_case(base, kind, clock_case):
    """A survey whose list is unusable (kind); three starts with the clock giving the
    old generation ("same") or another one ("other") to a first segment."""
    clock = pointstore.time
    holder = []

    def change():
        holder.append(_m_generation())
        m_damage(kind)
    image = _m_with_files(base, change)
    generation = holder[0]
    if not isinstance(clock, GenerationClock):
        clock = pointstore.time = GenerationClock(clock)
    clock.value = generation if clock_case == "same" else generation + 1000
    try:
        return m_starts(image)
    finally:
        clock.value = None


def m_fields(base, kind):
    """_load_manifest on a list damaged by kind (None: undamaged), against a fresh store:
    its result and the fields that differ from the fresh store's afterwards."""
    PS = pointstore.FlashPointStore
    device = Ram(base)
    mount(device, "/m")
    if kind is not None:
        m_damage(kind)
    store, fresh = PS(POINTS, autoload=False), PS(POINTS, autoload=False)
    try:
        returned = store._load_manifest()
    except Exception as error:
        returned = "%s: %s" % (type(error).__name__, error)
    names = ("generation", "segments", "strings", "_string_codes", "_manifest_schema",
             "manifest_bytes", "_main_manifest_loaded", "_manifest_accepted")
    differ = [name for name in names
              if getattr(store, name, "absent") != getattr(fresh, name, "absent")]
    flags = [getattr(store, "_main_manifest_loaded", "absent"),
             getattr(store, "_manifest_accepted", "absent")]
    unmount("/m")
    return {"returned": returned, "differ": differ, "flags": flags}


def _m_fallback(which):
    def change():
        with open(MANIFEST, "rb") as source: raw = source.read()
        if which == "previous":
            os.rename(MANIFEST, MANIFEST + ".previous")
        elif which == "tmp":
            os.rename(MANIFEST, MANIFEST + ".tmp")
        else:                                   # a late-rejected main list, .previous valid
            with open(MANIFEST + ".previous", "wb") as target: target.write(raw)
            m_damage("strings_entry_a_list")
    return change


def _m_empty_first_segment():
    # A first capture's segment created and flushed, the reset before its list.
    with open(POINTS + ".g00000007-0001.pjs", "wb"): pass


def _m_first_capture_cut():
    # The very first capture, cut while its list's temporary file was written: an
    # empty segment and an empty .tmp candidate, no main list.
    _m_empty_first_segment()
    with open(MANIFEST + ".tmp", "wb"): pass


def _m_every_point_file_empty(kind):
    def change():
        for name in _pjs():
            with open(name, "wb"): pass
        m_damage(kind)
    return change


def _m_all_gone():
    for name in _pjs(): os.remove(name)
    os.remove(MANIFEST)


def _m_projects_without_points():
    t = tracking.Tracker("survey")
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    t.create_project("Beta")
    close(t)


def _m_names_fewer():
    with open(MANIFEST) as source: value = json.loads(source.read())
    value["segments"] = value["segments"][:1]
    with open(MANIFEST, "w") as target: target.write(json.dumps(value))


class _CutHere(BaseException):
    """A power cut at a named moment of an installation (the image is kept)."""


def m_installation_cut(which, entry):
    """A restore onto a survey without point files, or a reactivation, cut right after
    its first point file was installed, before its list names it; then two starts
    through entry ("async": initialize_async; "constructor": a Tracker that loads)."""
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/m", fresh=True)
    snapshot = []
    if which == "restore":
        import tracking.restore as module
        lines, _expected = _pt_backup()
        os.chdir("/m")
        t = tracking.Tracker("survey")
        t.create_project("Before")
        run = lambda: t.restore_ndjson(lines)
    else:
        import tracking.reactivation as module
        t = tracking.Tracker("survey")
        alpha = t.create_project("Alpha")
        t.start_line("Line A", .2)
        for index in range(3): t.add_vertex(fix(index))
        t.set_line_state("finish")
        t.create_project("Other")
        archive = t.archive_project(alpha["id"])
        run = lambda: t.reactivate_archive(archive["id"])
    real_os = module.os

    class CutOs:
        def __getattr__(self, name): return getattr(real_os, name)

        def rename(self, source, target):
            real_os.rename(source, target)
            if target.endswith(".pjs") and not snapshot:
                snapshot.append(bytes(device.data))
                raise _CutHere()
    module.os = CutOs()
    try: run()
    except _CutHere: pass
    finally: module.os = real_os
    unlock(); gc.enable()
    try: unmount("/m")
    except Exception: pass
    asyncio.new_event_loop()
    image = snapshot[0]
    device = Ram(image)
    mount(device, "/m")
    state = {"list_present": MANIFEST in os.listdir(),
             "point_files": _m_sizes(_m_point_files())}
    unmount("/m")
    boots = []
    for _ in range(2):
        if entry == "async":
            one, image = m_start(image, {}, capture=False)
            boots.append({"state": one["state"], "lines": one.get("lines"),
                          "cause": one.get("cause"), "m_checks": one["m_checks"]})
        else:
            device = Ram(image)
            mount(device, "/m")
            _m_count_checks()
            checks = M_CHECKS[0]
            try:
                tracker = tracking.Tracker("survey")
                boots.append({"state": "ready", "lines": lines_of(tracker)})
                close(tracker)
            except Exception as error:
                boots.append({"state": "error", "message": "%s: %s" % (type(error).__name__,
                                                                         error)})
            boots[-1]["m_checks"] = M_CHECKS[0] - checks
            image = bytes(device.data)
            unmount("/m")
    state["boots"] = boots
    return state


def m_new_station(index, lat=2, name="synthetic-new-station"):
    value = fix(index, lat)
    value["station_id"] = name
    return value


def m_one_byte_case(maintained=None):
    """Reviewer (stated limit, O13): bits are cleared in one byte of the list as it lies
    in the flash image: the 3 (0x33) of "segments": [1, 2, 3] becomes a space (0x20),
    and MicroPython reads [1, 2, ] as [1, 2]. maintained "before": a maintenance ran
    before Line B existed; "after": after Line B's points were stored (it counts them)."""
    if maintained == "before":
        device = Ram(_m_build("plain"))
        mount(device, "/q")
        t = tracking.Tracker("survey")
        t.compact()
        t.set_line_state("finish"); t.start_line("Line B", .2)
    else:
        device = Ram(_m_build("kept"))
        mount(device, "/q")
        t = tracking.Tracker("survey")
    # Captures with long station texts: the list outgrows what LittleFS stores inline.
    for index in range(3):
        t.add_vertex(m_new_station(30 + index, 2, "synthetic-station-%d-" % index + "x" * 40))
    if maintained == "after":
        t.compact()
    close(t)
    with open(MANIFEST) as source: text = source.read()
    expected = _m_point_files()
    unmount("/q")
    payload = text.encode()
    image = bytearray(device.data)
    found, at = 0, -1
    position = bytes(image).find(payload)
    while position >= 0:
        found += 1; at = position
        position = bytes(image).find(payload, position + 1)
    mark = text.index('"segments"')
    close_at = text.index("]", mark)
    target = at + close_at - 1
    was = image[target]
    image[target] = was & 0x20
    device = Ram(bytes(image))
    mount(device, "/q")
    with open(MANIFEST) as source: changed = source.read()
    try: read_as = json.loads(changed)["segments"]
    except Exception as error: read_as = type(error).__name__
    unchanged = _m_point_files() == expected
    unmount("/q")
    starts, current = [], bytes(image)
    for _ in range(2):
        state, current = m_start(current, expected, capture=False)
        starts.append(state)
    return {"found_in_image": found, "byte": [was, was & 0x20],
            "segments_before": text[mark:close_at + 1],
            "segments_after": changed[mark:close_at + 1], "read_as": read_as,
            "point_bytes_unchanged_before_the_load": unchanged,
            "point_files_before": _m_sizes(expected), "starts": starts}


def _m_cut_initial(which):
    if which == "first":
        device = Ram(b"\xff" * (BLOCK * 128))
        mount(device, "/i", True)
        t = tracking.Tracker("survey")
        t.create_project("Synthetic"); t.start_line("L", .2); close(t)
        image = bytes(device.data)
        unmount("/i")
        return image
    image = _m_build("mixed" if which == "full" else "kept" if which == "kept" else "plain",
                     128)
    if which == "reactivation":
        device = Ram(image)
        mount(device, "/i")
        t = tracking.Tracker("survey")
        t.set_line_state("finish"); pid = t.projects[0]["id"]; t.create_project("Other")
        t.archive_project(pid); close(t)
        image = bytes(device.data)
        unmount("/i")
    return image


def _m_cut_action(t, which, backup):
    if which in ("first", "rotation", "strings"):
        if which == "rotation": pointstore.POINT_SEGMENT_BYTES = 1
        value = fix(100)
        if which == "strings": value["station_id"] = "synthetic-distinct"
        t.add_vertex(value)
    elif which in ("kept", "full"): t.compact()
    elif which == "restore": t.restore_ndjson(backup)
    elif which == "reactivation": t.reactivate_archive(t.archives[0]["id"])


def scenario_fence_m_cuts():
    """Part M: a power cut before every block write of one operation (ARG: first,
    rotation, strings, kept, full, restore, reactivation); every cut image is started
    twice as main.py does and once through the constructor."""
    no_wait()
    which = ARG
    backup = _pt_backup()[0] if which == "restore" else None
    segment_bytes = pointstore.POINT_SEGMENT_BYTES
    device = Ram(_m_cut_initial(which))
    mount(device, "/op")
    t = tracking.Tracker("survey")
    device.cuts = []
    _m_cut_action(t, which, backup)
    close(t)
    cuts = device.cuts
    device.cuts = None
    cuts.append(bytes(device.data))
    unmount("/op")
    pointstore.POINT_SEGMENT_BYTES = segment_bytes
    _m_count_checks()
    checks = M_CHECKS[0]
    outcomes, unstable, constructor_failed, constructor_mismatch = {}, [], [], []
    for index, image in enumerate(cuts):
        first, after = m_start(image, {}, capture=False)
        second, after = m_start(after, {}, capture=False)
        key = first.get("cause") or first["state"]
        outcomes[key] = outcomes.get(key, 0) + 1
        if (first["state"] != "ready" or second["state"] != "ready" or
                first.get("lines") != second.get("lines")):
            unstable.append([index, first.get("cause"), second.get("cause")])
        check = Ram(image)
        mount(check, "/constructor")
        try:
            tracker = tracking.Tracker("survey")
            lines = lines_of(tracker)
            projects = sorted(project["name"] for project in tracker.projects)
            close(tracker)
            # The constructor loads the same survey as the asynchronous start did.
            if (lines, projects) != (first.get("lines"), first.get("projects")):
                constructor_mismatch.append([index, lines, first.get("lines"),
                                             projects, first.get("projects")])
        except Exception as error:
            constructor_failed.append([index, "%s: %s" % (type(error).__name__, error)])
        unmount("/constructor")
        gc.collect()
    return {"positions": len(cuts), "outcomes": outcomes, "unstable": unstable,
            "constructor_failed": constructor_failed,
            "constructor_mismatch": constructor_mismatch, "checks": M_CHECKS[0] - checks,
            "starts": 3 * len(cuts)}


def m_make_image():
    """A healthy store written by the tree under test (rc17, rc18, rc20 or this one):
    an undo, a deleted project, a compaction, an open line. Its image and its lines."""
    device = Ram(b"\xff" * (BLOCK * 256))
    mount(device, "/s", fresh=True)
    t = tracking.Tracker("survey")
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(20): t.add_vertex(fix(index))
    t.undo_last()
    t.add_vertex(fix(30))
    t.set_line_state("finish")
    t.start_line("Line B", .2)
    for index in range(5): t.add_vertex(fix(40 + index, 2))
    t.set_line_state("finish")
    beta = t.create_project("Beta")
    t.start_line("Line C", .2)
    for index in range(3): t.add_vertex(fix(50 + index, 3))
    t.set_line_state("finish")
    alpha = [project for project in t.projects if project["name"] == "Alpha"][0]
    t.select_project(alpha["id"])
    t.delete_project(beta["id"])
    t.compact()
    t.start_line("Line D", .2)
    for index in range(4): t.add_vertex(fix(60 + index, 4))
    lines = lines_of(t)
    close(t)
    image = bytes(device.data)
    unmount("/s")
    return lines, image


def scenario_fence_m_make_image():
    """m_make_image with the tree under test (ARG unused); the image as base64."""
    no_wait()
    lines, image = m_make_image()
    return {"lines": lines, "image": ubinascii.b2a_base64(image).decode().strip()}


def scenario_fence_m_load_image():
    """An image another tree wrote (ARG: the output of fence_m_make_image): two starts
    as main.py does with a capture, a compaction, a capture after it, two more starts."""
    no_wait()
    import cfg
    with open(ARG) as source: made = json.loads(source.read())
    image = ubinascii.a2b_base64(made["image"])
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam(image)
    mount(device, "/boot")
    t = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
    t.set_storage_trip(cfg.storage_trip)
    _m_count_checks()
    first = _startup(t)
    first["m_checks"] = M_CHECKS[0]
    steps = {"capture": attempt(lambda: t.add_vertex(fix(300, 4))),
             "compaction": attempt(t.compact),
             "capture after": attempt(lambda: t.add_vertex(fix(301, 4)))}
    live = lines_of(t)
    latch = list(t._latch)
    close(t)
    image = bytes(device.data)
    unmount("/boot")
    asyncio.new_event_loop()
    later = []
    for _ in range(2):
        state, image = m_start(image, {}, capture=False)
        later.append({"state": state["state"], "cause": state.get("cause"),
                      "lines": state.get("lines")})
    return {"written": made["lines"], "first": first, "steps": steps, "live": live,
            "latch": latch, "resets": RESETS[0], "later": later}


def scenario_fence_m():
    """Part M (rc21, #153). ARG: the group (kinds, late, fields, empty, fallback,
    installation, limits)."""
    no_wait()
    group = ARG
    result = {}
    if group == "kinds":
        for base_name in ("plain", "compacted"):
            base = _m_build(base_name)
            for kind in M_KINDS:
                for clock_case in ("same", "other"):
                    result["%s/%s/%s" % (base_name, kind, clock_case)] = m_kind_case(
                        base, kind, clock_case)
                    gc.collect()
    elif group == "late":
        plain = _m_build("plain")
        compacted = _m_build("compacted")
        for kind in M_LATE:
            result["never_maintained/" + kind] = m_starts(
                _m_with_files(plain, lambda: m_damage(kind)))
            result["maintained/" + kind] = m_starts(
                _m_with_files(compacted, lambda: m_damage(kind)))
    elif group == "fields":
        for base_name in ("plain", "compacted"):
            base = _m_build(base_name)
            for kind in M_KINDS + M_LATE + (None,):
                result["%s/%s" % (base_name, kind)] = m_fields(base, kind)
    elif group == "empty":
        plain = _m_build("plain")
        result["fresh_device"] = m_starts(_m_with_files(None, lambda: None))
        result["first_segment_empty_no_list"] = m_starts(
            _m_with_files(None, _m_empty_first_segment))
        result["first_capture_cut_empty_tmp_list"] = m_starts(
            _m_with_files(None, _m_first_capture_cut))
        result["projects_without_line_points"] = m_starts(
            _m_with_files(None, _m_projects_without_points))
        result["late_rejected_list_every_point_file_empty"] = m_starts(
            _m_with_files(plain, _m_every_point_file_empty("strings_entry_a_list")))
        result["garbage_list_every_point_file_empty"] = m_starts(
            _m_with_files(plain, _m_every_point_file_empty("not_json")))
        result["list_and_point_files_gone"] = m_starts(_m_with_files(plain, _m_all_gone))
    elif group == "fallback":
        kept = _m_build("kept")
        for which in ("previous", "tmp", "late_main_previous_valid"):
            result[which] = m_starts(_m_with_files(kept, _m_fallback(which)))
        result["healthy"] = m_starts(kept)
    elif group == "installation":
        for which in ("restore", "reactivation"):
            for entry in ("async", "constructor"):
                result[which + "/" + entry] = m_installation_cut(which, entry)
    elif group == "limits":
        result["one_byte"] = m_one_byte_case()
        result["one_byte_maintained_before"] = m_one_byte_case("before")
        result["one_byte_maintained_after"] = m_one_byte_case("after")
        result["names_fewer"] = m_starts(_m_with_files(_m_build("kept"), _m_names_fewer),
                                         count=2, capture=False)
    else:
        raise ValueError(group)
    return result


# --- rc21 Part R: a recovery write of the load that finds no space -------------------
def _r_walk(folder=""):
    for entry in os.ilistdir(folder or "."):
        name, kind = entry[0], entry[1]
        path = folder + "/" + name if folder else name
        if kind == 0x4000:
            for item in _r_walk(path): yield item
        else:
            yield path


def _r_inventory():
    """Every file of the mounted volume (subfolders included): path -> SHA-256."""
    import hashlib
    value = {}
    for path in sorted(_r_walk()):
        with open(path, "rb") as source:
            value[path] = ubinascii.hexlify(hashlib.sha256(source.read()).digest()).decode()
    return value


class _RFault:
    """A fault at the real call: writing opens of module (match(path)), or renames of
    module.os to a matching target, raise OSError(errno); hits and raises counted."""

    def __init__(self, module, match, errno, call="open"):
        self.module, self.match, self.errno, self.call = module, match, errno, call
        self.hits, self.raised = [0], [0]

    def install(self):
        import builtins
        fault = self
        if self.call == "open":
            real = builtins.open

            def faulty(path, mode="r", *args):
                if ("w" in mode or "a" in mode) and fault.match(path):
                    fault.hits[0] += 1
                    fault.raised[0] += 1
                    raise OSError(fault.errno)
                return real(path, mode, *args)
            self.module.open = faulty
        else:
            real_os = self.module.os

            class FaultyOs:
                def __getattr__(self, name): return getattr(real_os, name)

                def rename(self, source, target):
                    if fault.match(target):
                        fault.hits[0] += 1
                        fault.raised[0] += 1
                        raise OSError(fault.errno)
                    return real_os.rename(source, target)
            self.real_os = real_os
            self.module.os = FaultyOs()

    def remove(self):
        if self.call == "open":
            try: del self.module.open
            except (AttributeError, KeyError): pass
        else:
            self.module.os = self.real_os


class _RCalls:
    """Counts the calls of owner.name (the enclosed write of a site) without failing
    them: the hit counter of a really full volume."""

    def __init__(self, owner, name):
        self.owner, self.name = owner, name
        self.hits, self.raised = [0], [0]

    def install(self):
        real = self.real = getattr(self.owner, self.name)
        hits = self.hits

        def counted(*args):
            hits[0] += 1
            return real(*args)
        setattr(self.owner, self.name, counted)

    def remove(self):
        setattr(self.owner, self.name, self.real)


def r_start(image, fault=None, before=None, after=None):
    """One start as main.py runs it, the production trip wired, with fault installed
    for its duration: (state, image after the start)."""
    import cfg
    fresh_logger()
    RESETS[0] = 0; TRIPPED[0] = 0
    device = CountingRam(image)
    mount(device, "/boot")
    if before is not None: before()
    if fault is not None:
        hits, raised = fault.hits[0], fault.raised[0]
        fault.install()
    t = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
    t.set_storage_trip(cfg.storage_trip)
    try:
        state = _startup(t)
    finally:
        if fault is not None: fault.remove()
        if after is not None: after()
    if fault is not None:
        state["fault_hits"] = fault.hits[0] - hits
        state["fault_raised"] = fault.raised[0] - raised
    state["resets"] = RESETS[0]
    state["writer_open"] = (t.point_store._writer is not None or
                            t._journal_writer is not None)
    state["raw_export"] = _raw_offer(t, state)
    try: close(t)
    except Exception: pass
    state["inventory"] = _r_inventory()
    TRIPPED[0] = 0
    image = bytes(device.data)
    unmount("/boot")
    asyncio.new_event_loop()
    gc.collect()
    return state, image


def _r_filled(image):
    device = Ram(image)
    mount(device, "/r")
    filler = fill()
    image = bytes(device.data)
    unmount("/r")
    return image, filler


def _r_freed(image):
    device = Ram(image)
    mount(device, "/r")
    try: os.remove("filler.bin")
    except OSError: pass
    image = bytes(device.data)
    unmount("/r")
    return image


def r_case(image, fault, full=False, before=None, after=None):
    """Two starts with the fault and the hooks before/after (full: on a volume filled to
    the last block, the fault only counting), then two plain starts after the fault
    was lifted (full: the filler removed)."""
    if full:
        image, _filler = _r_filled(image)
    failed, freed = [], []
    for _ in range(2):
        state, image = r_start(image, fault, before, after)
        failed.append(state)
    if full:
        image = _r_freed(image)
    for _ in range(2):
        state, image = r_start(image)
        freed.append(state)
    return {"failed": failed, "freed": freed}


def _r_fallback_image():
    """R1: the main list missing, .previous valid, and one point file more than it names
    (a copy of the first segment under another generation): the fallback needs its
    quarantine marker."""
    def change():
        os.rename(MANIFEST, MANIFEST + ".previous")
        with open(_pjs()[0], "rb") as source: data = source.read()
        with open(POINTS + ".g12345678-0001.pjs", "wb") as target: target.write(data)
    return _m_with_files(_m_build("kept"), change)


def _r_quarantine_full_image():
    """R1 on a really full volume: the main list moved to .previous with a valid .tmp
    candidate beside it and 110 unnamed point files; then every free block taken."""
    device = Ram(_m_build("kept"))
    mount(device, "/r")
    with open(MANIFEST, "rb") as source: manifest = source.read()
    generation = json.loads(manifest.decode())["generation"]
    os.rename(MANIFEST, MANIFEST + ".previous")
    with open(MANIFEST + ".tmp", "wb") as target: target.write(manifest)
    for number in range(110):
        with open(POINTS + ".g%08x-%04d.pjs" % (generation + 7, number + 1), "wb"):
            pass
    image = bytes(device.data)
    unmount("/r")
    return image


def _r_replay_image():
    """R2: a store whose point segment lost the tombstone of a journaled undo; the load
    replays it, and with a segment limit of one byte it must open a new segment."""
    device = Ram(b"\xff" * (BLOCK * 256))
    mount(device, "/r", fresh=True)
    t = tracking.Tracker("survey")
    t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.undo_last()
    close(t)
    segment = t.point_store._segment_path(t.point_store._writer_segment)
    with open(segment, "rb") as source: data = source.read()
    with open(segment, "wb") as target: target.write(data[:data[:-1].rfind(b"\n") + 1])
    image = bytes(device.data)
    unmount("/r")
    return image


class _CutBefore(BaseException):
    """Ends an operation at a named call; the image at that moment is kept."""


def _r_restore_image():
    """R4: a published restore, cut before its start-up completion installs anything."""
    lines, _expected = _pt_backup()
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/r", fresh=True)
    t = tracking.Tracker("survey")
    t.create_project("Before")
    t.start_line("Line B", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    real = tracking.Tracker._restore_roll_forward_steps
    snapshot = []

    def cut(self, record):
        snapshot.append(bytes(device.data))
        raise _CutBefore()
        yield
    tracking.Tracker._restore_roll_forward_steps = cut
    try: t.restore_ndjson(lines)
    except _CutBefore: pass
    finally: tracking.Tracker._restore_roll_forward_steps = real
    unlock(); gc.enable()
    try: unmount("/r")
    except Exception: pass
    asyncio.new_event_loop()
    return snapshot[0]


def _r_reactivation_image():
    """R5: a committed reactivation, cut before its start-up completion installs."""
    import tracking.reactivation as reactivation
    device = CountingRam(b"\xff" * (BLOCK * 256))
    mount(device, "/r", fresh=True)
    t = tracking.Tracker("survey")
    alpha = t.create_project("Alpha")
    t.start_line("Line A", .2)
    for index in range(3): t.add_vertex(fix(index))
    t.set_line_state("finish")
    t.create_project("Other")
    archive = t.archive_project(alpha["id"])
    real = reactivation._install_steps
    snapshot = []

    def cut(tracker, record):
        snapshot.append(bytes(device.data))
        raise _CutBefore()
        yield
    reactivation._install_steps = cut
    try: t.reactivate_archive(archive["id"])
    except _CutBefore: pass
    finally: reactivation._install_steps = real
    unlock(); gc.enable()
    try: unmount("/r")
    except Exception: pass
    asyncio.new_event_loop()
    return snapshot[0]


def _r_virgin_image():
    device = Ram(b"\xff" * (BLOCK * 256))
    vfs.VfsLfs2.mkfs(device)
    return bytes(device.data)


def _r_sites(errno):
    """The five sites with the fault errno at the real call: name -> r_case."""
    import tracking.journal as journal
    import tracking.restore as restore_module
    import tracking.reactivation as reactivation
    segment_bytes = pointstore.POINT_SEGMENT_BYTES
    real_allowed = tracking.Tracker._pointstore_rotation_allowed

    def rotate():
        pointstore.POINT_SEGMENT_BYTES = 1          # the replayed tombstone rotates
        tracking.Tracker._pointstore_rotation_allowed = lambda self: True

    def restore():
        pointstore.POINT_SEGMENT_BYTES = segment_bytes
        tracking.Tracker._pointstore_rotation_allowed = real_allowed
    pjs = lambda path: path.endswith(".pjs")
    return {
        "R1": lambda: r_case(_r_fallback_image(), _RFault(
            pointstore, lambda path: path.endswith(".recovered.json"), errno)),
        "R2": lambda: r_case(_r_replay_image(), _RFault(pointstore, pjs, errno),
                             before=rotate, after=restore),
        "R3": lambda: r_case(_r_virgin_image(), _RFault(
            journal, lambda path: "journal-history" in path, errno)),
        "R4": lambda: r_case(_r_restore_image(), _RFault(restore_module, pjs, errno, "rename")),
        "R5": lambda: r_case(_r_reactivation_image(), _RFault(reactivation, pjs, errno,
                                                             "rename")),
    }


class _QuietRam(CountingRam):
    """A counting RAM device whose methods allocate nothing (loops, no slices), as the
    flash driver of the device allocates nothing: a real flush or close can then run
    with the heap locked."""

    def readblocks(self, block, buffer, offset=0):
        data = self.data; start = block * BLOCK + offset
        for index in range(len(buffer)): buffer[index] = data[start + index]

    def writeblocks(self, block, buffer, offset=None):
        data = self.data; counts = self.counts
        if TRIPPED[0]:
            self.after_trip[0] += 1
            return
        if offset is None:
            offset = 0; start = block * BLOCK
            for index in range(BLOCK): data[start + index] = 255
            counts[1] += 1
        counts[0] += 1
        start = block * BLOCK + offset
        for index in range(len(buffer)): data[start + index] = buffer[index]

    def ioctl(self, op, arg):
        if op == 4: return len(self.data) // BLOCK
        if op == 5: return BLOCK
        if op == 6:
            if TRIPPED[0]:
                self.after_trip[1] += 1
                return 0
            data = self.data; start = arg * BLOCK
            for index in range(BLOCK): data[start + index] = 255
            self.counts[1] += 1
        return 0


class _FlushFails:
    """A point writer whose flushes after the first `passes` lock the heap and raise the
    preallocated ENOSPC error (the flash stays full)."""

    def __init__(self, real, passes):
        self.real, self.passes = real, [passes]

    def write(self, data): return self.real.write(data)

    def flush(self):
        if self.passes[0]:
            self.passes[0] -= 1
            return self.real.flush()
        device = DEVICE[0]
        AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
        if not LOCKED[0]:
            LOCKED[0] = 1
            micropython.heap_lock()
        raise ERR

    def close(self): return self.real.close()

    def tell(self): return self.real.tell()


LEFT = [None]        # the exception that left the list publication (replace_json)


def _r2_image():
    """Two journaled vertices with new station texts, not yet in the point store."""
    device = Ram(b"\xff" * (BLOCK * 128))
    mount(device, "/r", True)
    t = tracking.Tracker("survey")
    t.create_project("Synthetic"); t.start_line("L", .2)
    order = t._event_sequence
    segment = t._journal_writer_path
    close(t)
    with open(segment, "a") as target:
        for index in (1, 2):
            event = {"schema_version": 5, "event": "vertex_added", "order": order + index,
                     "project_id": t.active_project_id, "line_id": t.active_line_id,
                     "coordinate": [800000000 + index, 5000000000, 123400],
                     "measurement": {"recorded_at": 100 + index, "precision": "e8",
                                     "station_id": "s" + str(index)}}
            target.write(json.dumps(event) + "\n")
    image = bytes(device.data)
    unmount("/r")
    return image


def r2_writer_case(lock, full=False):
    """Reviewer: the second replayed vertex needs a new entry of the string table, and
    that list publication finds no space while the point writer is open.
    lock "open": the open of the list's temporary file locks the heap before it raises
        the preallocated ENOSPC (the reviewer's probe; Q12).
    lock "handler": the heap locks as that ENOSPC leaves the list publication.
    lock None: no lock. full: every later flush of the point writer finds no space
    either (the heap locks there), on every start, one RTC across the starts."""
    import cfg
    image = _r2_image()
    real_replace = pointstore.replace_json
    starts = []

    def watching(*args, **kwargs):
        try:
            return real_replace(*args, **kwargs)
        except BaseException as error:
            LEFT[0] = error
            if lock == "handler" and error is ERR and not LOCKED[0]:
                LOCKED[0] = 1
                micropython.heap_lock()
            raise
    for index in range(6 if full else 2):
        if index == 0: fresh_logger()
        else: cfg._logger.adopt()
        RESETS[0] = 0; TRIPPED[0] = 0
        device = _QuietRam(image)
        mount(device, "/boot")
        tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
        tracker.set_storage_trip(cfg.storage_trip)
        import builtins
        real_open = builtins.open
        hits = []

        def faulty(path, mode="r", *args):
            if (path.endswith("segments.json.tmp") and "w" in mode and
                    tracker.point_store._writer is not None):
                hits.append(1)
                AT_FAULT[0] = device.counts[0]; AT_FAULT[1] = device.counts[1]
                if lock == "open":
                    LOCKED[0] = 1
                    micropython.heap_lock()
                raise ERR
            handle = real_open(path, mode, *args)
            if full and mode in ("w", "a") and path.endswith(".pjs"):
                handle = _FlushFails(handle, 1 if mode == "w" else 0)
            return handle
        pointstore.open = faulty
        pointstore.replace_json = watching
        CAUGHT[0] = None; LEFT[0] = None
        try:
            asyncio.run(tracker.initialize_async())
        except BaseException as error:
            CAUGHT[0] = error
        heap_locked = unlock(); gc.enable()
        pointstore.replace_json = real_replace
        try: del pointstore.open
        except (AttributeError, KeyError): pass
        error = CAUGHT[0]
        CAUGHT[0] = None
        if RESETS[0]:
            state = {"state": "reset", "slot": _slot_list(RTC.memory()),
                     "heap_locked_at_reset": AT_RESET[0],
                     "writes_fault_to_reset": [AT_RESET[2] - AT_FAULT[0],
                                               AT_RESET[3] - AT_FAULT[1]]}
        elif error is None:
            state = {"state": "ready", "lines": lines_of(tracker)}
        else:
            state = {"state": "error", "cause": tracker.load_cause(error),
                     "exception": type(error).__name__, "message": str(error)}
        state["heap_locked_when_the_load_ended"] = heap_locked
        state["error_leaving_the_list_publication"] = (
            None if LEFT[0] is None else "%s%s" % (type(LEFT[0]).__name__,
                                                   list(LEFT[0].args)[:1]))
        LEFT[0] = None
        state["point_writer_open"] = tracker.point_store._writer is not None
        if state["state"] != "reset":
            state["block_writes_after_the_fault"] = (
                [device.counts[0] - AT_FAULT[0], device.counts[1] - AT_FAULT[1]]
                if hits else None)
            state["raw_export"] = _raw_offer(tracker, state)
            if state["raw_export"] is None:
                members = _m_tar_members(tracker)
                state["raw_download_point_bytes"] = sum(
                    len(body) for name, body in members.items() if name.endswith(".pjs"))
                end = members.get("RAW-EXPORT-END.json")
                state["raw_download_complete"] = (None if end is None
                                                  else json.loads(end).get("complete"))
                # The point files of the download, decoded: every vertex coordinate.
                rows = []
                for name, body in sorted(members.items()):
                    if not name.endswith(".pjs"): continue
                    for line in body.decode().split("\n"):
                        if not line: continue
                        row = tracker.point_store._decode(json.loads(line), False)
                        if row["record"] == "vertex":
                            rows.append(list(row["coordinate"]))
                state["raw_download_vertices"] = rows
                members = None
        else:
            fresh = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
            state["raw_export_in_safe_mode"] = fresh.raw_export_refusal(True)
        state["hits"] = len(hits)
        state["resets"] = RESETS[0]
        state["streak_at_start"] = cfg.storage_reset_streak()
        starts.append(state)
        TRIPPED[0] = 0
        image = bytes(device.data)
        try: unmount("/boot")
        except Exception: pass
        asyncio.new_event_loop()
        gc.collect()
    later = []
    if lock and not full:
        # The same image with memory again and the flash still full.
        still_full = _RFault(pointstore, lambda path: path.endswith("segments.json.tmp"), 28)
        state, image = r_start(image, still_full)
        later.append({"state": state["state"], "cause": state.get("cause"),
                      "raw_export": state["raw_export"], "with": "memory, flash full"})
    for _ in range(2):
        state, image = r_start(image)
        later.append({"state": state["state"], "cause": state.get("cause"),
                      "lines": state.get("lines"), "with": "space freed"})
    return {"starts": starts, "later": later}


def r_running_capture():
    """A ready survey whose next capture must open a new segment, and that open finds no
    space: the capture's error keeps its class and errno."""
    device = Ram(_m_build("plain"))
    mount(device, "/r")
    t = tracking.Tracker("survey")
    segment_bytes = pointstore.POINT_SEGMENT_BYTES
    fault = _RFault(pointstore, lambda path: path.endswith(".pjs"), 28)
    pointstore.POINT_SEGMENT_BYTES = 1
    fault.install()
    error = None
    try:
        t.add_vertex(fix(50))
    except Exception as caught:
        error = caught
    finally:
        fault.remove()
        pointstore.POINT_SEGMENT_BYTES = segment_bytes
    try: close(t)
    except Exception: pass
    unmount("/r")
    RecoveryNeedsSpace = getattr(pointstore, "RecoveryNeedsSpace", None)
    return {"hits": fault.hits[0],
            "error": None if error is None else [type(error).__name__, error.args[0]],
            "named": RecoveryNeedsSpace is not None and isinstance(error, RecoveryNeedsSpace)}


def r_full_boot():
    """A healthy store on a completely full volume with nothing to recover."""
    image, filler = _r_filled(_m_build("kept"))
    starts = []
    for _ in range(2):
        state, image = r_start(image)
        starts.append({"state": state["state"], "cause": state.get("cause"),
                       "lines": state.get("lines")})
    return {"filler_bytes": filler, "starts": starts}


def scenario_fence_rns():
    """rc21 Part R. ARG: R1 .. R5 (ENOSPC injected at the real call), R1_full and R5_full
    (a really full volume), eio (EIO at the five sites), R2_writer (the replay with the
    point writer open), reserve, running_capture, full_boot."""
    no_wait()
    import tracking.reactivation as reactivation
    if ARG in ("R1", "R2", "R3", "R4", "R5"):
        return _r_sites(28)[ARG]()
    if ARG == "eio":
        return dict((name, run()) for name, run in sorted(_r_sites(5).items()))
    if ARG == "R1_full":
        return r_case(_r_quarantine_full_image(),
                      _RCalls(pointstore.FlashPointStore, "_quarantine_unnamed"), full=True)
    if ARG == "R5_full":
        return r_case(_r_reactivation_image(), _RCalls(reactivation, "_install_steps"),
                      full=True)
    if ARG == "R2_writer":
        return {"unlocked": r2_writer_case(None), "handler": r2_writer_case("handler"),
                "open": r2_writer_case("open"), "flush_full": r2_writer_case(None, True)}
    if ARG == "reserve":
        real_allowed = tracking.Tracker._pointstore_rotation_allowed
        segment_bytes = pointstore.POINT_SEGMENT_BYTES

        def refuse():
            pointstore.POINT_SEGMENT_BYTES = 1
            tracking.Tracker._pointstore_rotation_allowed = lambda self: False

        def restore():
            pointstore.POINT_SEGMENT_BYTES = segment_bytes
            tracking.Tracker._pointstore_rotation_allowed = real_allowed
        return r_case(_r_replay_image(), None, before=refuse, after=restore)
    if ARG == "running_capture":
        return r_running_capture()
    if ARG == "full_boot":
        return r_full_boot()
    raise ValueError(ARG)


SCENARIOS = {"fence_m": scenario_fence_m, "fence_m_cuts": scenario_fence_m_cuts,
             "fence_m_make_image": scenario_fence_m_make_image,
             "fence_m_load_image": scenario_fence_m_load_image, "fence_rns": scenario_fence_rns}
SCENARIOS.update({"pub_react": scenario_pub_react, "pub_restore": scenario_pub_restore, "pub_rewrite": scenario_pub_rewrite, "fence_gc": scenario_fence_gc, "fence_drill": scenario_fence_drill, "fence_matrix": scenario_fence_matrix, "fence_gaps": scenario_fence_gaps, "fence_staging": scenario_fence_staging, "fence_load": scenario_fence_load,
             "fence_variants": scenario_fence_variants, "fence_leaves": scenario_fence_leaves, "fence_boot": scenario_fence_boot, "fence_selftest": scenario_fence_selftest, "undo": scenario_undo, "compact": scenario_compact, "undo_all": scenario_undo_all,
             "rotation": scenario_rotation, "cuts": scenario_cuts, "load": scenario_load,
             "alloc": scenario_alloc})

value =SCENARIOS[SCENARIO]()
with open(OUT, "w") as target:
    target.write(json.dumps(value))
