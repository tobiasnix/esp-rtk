# SPDX-License-Identifier: AGPL-3.0-only
"""Leaf helpers for clocks, encodings and verified file publication.

Writers, format validators and candidate selection remain with each owner.
"""
import os
import time
import ubinascii

# Missing-file errno on MicroPython and POSIX hosts.
_ENOENT = 2


# The storage leaf steps since the loop-lag ticker last reset it (#41 D21):
# [name of the longest, its ms, sum of ms, count]. Only leaf storage calls
# (one LittleFS call or a tight group of them) are noted, never a container
# around them, so the sum counts each call once. Changed in place: no
# allocation per note or per tick.
STORAGE_STEP = [None, 0, 0, 0]


def note_storage_step(name, started_ms):
    """Add one leaf storage step that began at ticks_ms started_ms; its ms."""
    elapsed = time.ticks_diff(time.ticks_ms(), started_ms)
    if elapsed < 0:
        elapsed = 0
    step = STORAGE_STEP
    if step[0] is None or elapsed > step[1]:
        step[0] = name
        step[1] = elapsed
    step[2] += elapsed
    step[3] += 1
    return elapsed


# A cooperative step ended (#134 D1): the runner yields to the event loop.
STEP = object()
# The work of one step: at most STEP_RECORDS rows and at most STEP_BYTES bytes.
STEP_RECORDS = 4
STEP_BYTES = 4096
# Rows above STEP_BYTES since boot, each a step of its own; the survey load
# publishes it as stats.tracking_load_oversized_rows. Changed in place.
STEP_OVERSIZED = [0]


class StepBudget:
    """Cuts a stream of rows into steps of at most STEP_RECORDS and STEP_BYTES.

    before(size) is true when the row must begin a new step (it would pass
    STEP_BYTES); after(size) is true when the step is full. A row above
    STEP_BYTES is a step of its own and is counted in STEP_OVERSIZED."""

    def __init__(self):
        self.rows = self.size = 0

    def before(self, size):
        if size > STEP_BYTES:
            STEP_OVERSIZED[0] += 1
        if self.rows and self.size + size > STEP_BYTES:
            self.rows = self.size = 0
            return True
        return False

    def after(self, size):
        self.rows += 1
        self.size += size
        if self.rows >= STEP_RECORDS or self.size >= STEP_BYTES:
            self.rows = self.size = 0
            return True
        return False


def drive_steps(steps):
    """Run step generator steps to its end without a loop; its return value.

    The synchronous form of a cooperative path, for tools and tests only."""
    try:
        while True:
            next(steps)
    except StopIteration as stop:
        return stop.value
    finally:
        steps.close()


class AtomicUncertain(OSError):
    """Publication cannot be settled; keep every surviving recovery copy."""


def present(path, fs=os):
    """Existence, distinguishing a missing path from an unreadable filesystem."""
    try:
        fs.stat(path)
        return True
    except OSError as error:
        if not error.args or error.args[0] != _ENOENT:
            raise
        return False


def _remove_missing(path, fs):
    try:
        fs.remove(path)
    except OSError as error:
        if not error.args or error.args[0] != _ENOENT:
            raise


def _discard_stale(path, fs):
    # A verified target has committed. Failed housekeeping must not report
    # that durable write as failed; the next recovery can discard this copy.
    try:
        _remove_missing(path, fs)
    except OSError:
        pass


def _move_outcome(source, target, fs):
    try:
        if present(source, fs):
            return False
        return True if present(target, fs) else None
    except OSError:
        return None


def move_file(source, target, fs=os):
    """True if moved, False if not, None if unknown; never retry a rename."""
    try:
        fs.rename(source, target)
        return True
    except OSError:
        return _move_outcome(source, target, fs)


def promote_file(source, target, fs=os, validate=None):
    """Publish an owner-approved candidate without unlinking the target.

    A rename error is settled by source/target presence. When validate is
    supplied, a reported move also checks the target in place; otherwise the
    owner's pre-rename validation remains the content evidence. Ordinary
    successful publication adds no I/O.
    Callers of immutable files must exclude an existing target before this
    synchronous call. Transaction fences may deliberately use direct rename.
    """
    try:
        fs.rename(source, target)
    except OSError as error:
        moved = _move_outcome(source, target, fs)
        if moved is False:
            raise
        if moved:
            try:
                if validate is None or validate(target):
                    return
            except Exception:
                pass
        raise AtomicUncertain("File publication outcome unknown: %s" % error)


def replace_json(path, writer, validate, tmp=None, previous=None,
                 unreadable=None, fs=os, on_publish=None):
    """Write/verify via owner callbacks, preserve the predecessor, publish.

    writer(path) owns serialization, streaming, flush and close. validate(path)
    returns truth on acceptance and must propagate real I/O errors. No helper
    flush, sync, JSON allocation or asynchronous work is added. Definite
    failures discard the proposed value; uncertainty keeps all evidence.
    cfg_boot deliberately retains its stricter counter-specific protocol.

    on_publish() (#146 P-R) runs once, after validate(tmp) accepted the
    candidate and immediately before the first rename (target to backup
    when the target exists, else tmp to target). Whatever follows may have
    published; the helper itself then only restores or discards its own
    candidates (tmp, backup), never a file the owner names elsewhere.
    """
    tmp = path + ".tmp" if tmp is None else tmp
    previous = path + ".previous" if previous is None else previous
    backup = None
    try:
        writer(tmp)
        if not validate(tmp):
            raise ValueError("Temporary file verification failed.")
        if present(path, fs):
            backup = unreadable if unreadable and not validate(path) else previous
            _remove_missing(backup, fs)
            if on_publish is not None:
                on_publish()
            promote_file(path, backup, fs)
        elif on_publish is not None:
            on_publish()
        try:
            promote_file(tmp, path, fs, validate)
        except AtomicUncertain:
            raise
        except Exception:
            if backup is not None:
                # Publication definitely did not move its source. The old
                # target was moved aside, so this restores it without unlink.
                promote_file(backup, path, fs)
            raise
    except AtomicUncertain:
        raise
    except Exception:
        _discard_stale(tmp, fs)
        raise
    _discard_stale(previous, fs)


def recover_json(path, validate, candidates=None, fs=os):
    """First owner-approved candidate; only simple ordered formats use this.

    Checkpoints/manifests retain their richer selection and adoption in their
    owners and call promote_file only after proving the candidate usable.
    """
    if candidates is None:
        candidates = (path, path + ".tmp", path + ".previous")
    for candidate in candidates:
        if not validate(candidate):
            continue
        if candidate != path:
            promote_file(candidate, path, fs, validate)
        for stale in candidates:
            if stale != path:
                _discard_stale(stale, fs)
        return True
    return False


def _ticks_us(clock_module=None):
    """Microsecond tick counter, with the existing CPython wall-clock fallback."""
    if clock_module is None:
        clock_module = time
    try:
        return clock_module.ticks_us()
    except AttributeError:
        return int(clock_module.time() * 1000000)


def elapsed_us(started, clock=_ticks_us, fallback=True, clock_module=None):
    """Nonnegative duration; callers pass their patchable clock binding.

    Checkpoint verification historically requires ticks_diff; fallback=False
    retains its error contract rather than adding host-clock recovery there.
    """
    if clock_module is None:
        clock_module = time
    try:
        return max(0, clock_module.ticks_diff(clock(), started))
    except (AttributeError, TypeError):
        if not fallback:
            raise
        return max(0, clock() - started)


def hex_lower(data):
    """Byte data as lowercase hexadecimal text."""
    return ubinascii.hexlify(data).decode()


def hex_upper(data):
    """Byte data as uppercase hexadecimal text for device identities."""
    return hex_lower(data).upper()


def hex_digest(digest):
    """Keep native hexdigest support and the MicroPython digest-only fallback."""
    try:
        return digest.hexdigest()
    except AttributeError:
        return hex_lower(digest.digest())


def random_token(bytes_count=16, uppercase=False):
    """Random hexadecimal token; capitalization is part of each caller's format."""
    value = hex_lower(os.urandom(bytes_count))
    return value.upper() if uppercase else value


def xor_checksum(payload):
    """NMEA XOR integer for text or byte payloads, without encoding text."""
    value = 0
    if isinstance(payload, str):
        for char in payload:
            value ^= ord(char)
    else:
        for byte in payload:
            value ^= byte
    return value


def decode_lossy(data):
    """UTF-8 bytes, bytearray or memoryview as text that never raises (#143):
    what CPython's decode("utf-8", "ignore") gives.

    MicroPython 1.28 ignores the errors argument and raises UnicodeError. The
    strict decode runs first; only when it fails is the text rebuilt by
    CPython's rules, each maximal invalid subpart dropped, in one pass into an
    output buffer of the input's size (the output is never longer). MicroPython's
    strict decoder accepts overlongs, surrogates and code points above
    U+10FFFF; such input comes back as that decoder gives it."""
    if isinstance(data, memoryview):
        data = bytes(data)
    try:
        return data.decode()
    except UnicodeError:
        pass
    end = len(data)
    out = bytearray(end)
    size = 0
    index = 0
    while index < end:
        lead = data[index]
        if lead < 0x80:
            out[size] = lead
            size += 1
            index += 1
            continue
        low, high = 0x80, 0xBF
        if 0xC2 <= lead <= 0xDF:
            need = 1
        elif 0xE0 <= lead <= 0xEF:
            need = 2
            if lead == 0xE0: low = 0xA0
            elif lead == 0xED: high = 0x9F
        elif 0xF0 <= lead <= 0xF4:
            need = 3
            if lead == 0xF0: low = 0x90
            elif lead == 0xF4: high = 0x8F
        else:
            need = 0
        stop = index + 1
        while stop < end and stop - index <= need and low <= data[stop] <= high:
            low, high = 0x80, 0xBF
            stop += 1
        if need and stop - index == need + 1:
            while index < stop:
                out[size] = data[index]
                size += 1
                index += 1
        index = stop
    return out[:size].decode()
