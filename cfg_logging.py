# SPDX-License-Identifier: AGPL-3.0-only
"""RTC flight recorder and wear-limited persistent error log."""
import gc
import os
import sys
import time
from fsutil import decode_lossy, note_storage_step

# Token bucket per "<SEV> <TAG>" for persistent appends: a burst of six lines,
# then one more line every ten seconds.
LOG_RATE_BURST = 6
LOG_RATE_REFILL_MS = 10000
_SUMMARY_TAIL = ["lines", "suppressed", "(rate", "limit)"]

# Hot-path log sites (send failures, rejected requests, ...) report a condition
# once, then at most once per interval with a count of what was held back.
HOT_PATH_LOG_INTERVAL_MS = 60000

# Log stamps count seconds since 2000-01-01 UTC, the device epoch, on host and device.
EPOCH_OFFSET = 946684800 if time.gmtime(0)[0] == 1970 else 0
# clock_is_valid's window in seconds since 2000 (2024-01-01 .. 2100-01-01): the log
# bounds the seconds it writes, since ESP32 gmtime() narrows them to 32 bits.
UTC_MIN, UTC_END = 757382400, 3155760000


def clock_is_valid(tm=None):
    """True when the RTC holds a plausible UTC date (2024..2099). The one definition used by gnss, net and the log."""
    if tm is None:
        tm = time.gmtime()
    return 2024 <= tm[0] <= 2099


def throttle_note(n):
    """Suffix for a throttled report; n is the value LogThrottle.hit returned."""
    return "" if n <= 1 else " [%d more since the last report]" % (n - 1)


class LogThrottle:
    """Report each key once, then once per interval, counting what was held back.

    Entries are [last_report_ms, pending]. At most max_keys keys are tracked;
    further keys share one overflow entry. An entry with pending events is
    never dropped, so no count is lost.
    """

    def __init__(self, interval_ms, max_keys=8, clock=None):
        self.interval_ms, self.max_keys = interval_ms, max_keys
        self.clock = clock or time.ticks_ms
        self.entries, self.overflow = {}, None

    def _due(self, entry, now):
        # A negative difference (ticks_ms wrapped) counts as long ago.
        diff = time.ticks_diff(now, entry[0])
        return diff < 0 or diff >= self.interval_ms

    def _count(self, entry, now):
        if self._due(entry, now):
            n = entry[1] + 1; entry[0], entry[1] = now, 0
            return n
        entry[1] += 1
        return 0

    def hit(self, key=None):
        """0 = stay silent, n >= 1 = report; n counts events since the last report."""
        now = self.clock(); entry = self.entries.get(key)
        if entry is None:
            if len(self.entries) >= self.max_keys:
                for old in [k for k, e in self.entries.items()
                            if e[1] == 0 and self._due(e, now)]:
                    del self.entries[old]
            if len(self.entries) < self.max_keys:
                self.entries[key] = [now, 0]
                return 1
            if self.overflow is None:
                self.overflow = [now, 0]
                return 1
            entry = self.overflow
        return self._count(entry, now)

    # test helper
    def pending_total(self):
        total = sum(e[1] for e in self.entries.values())
        return total + (self.overflow[1] if self.overflow else 0)

    def reset(self):
        self.entries, self.overflow = {}, None


# Storage-reset slot (#138 batch 2a): 16 ASCII bytes at the start of RTC memory,
# "FSTRIP", flag (0/1), streak (2 hex), op (2 hex), errno (4 hex), newline. Every
# boot that adopts the RTC writes flag 0 at once; storage_trip() writes flag 1 and
# the next streak in place, then resets. The flight-recorder history follows the
# slot. RTC.memory() refuses more than 2048 bytes before copying, so the mirror is
# bounded after every change and the trip's write is always accepted.
SLOT_LEN = 16
RTC_LIMIT = 2048
_SLOT_BLANK = b"FSTRIP000000000\n"
_HEX = b"0123456789abcdef"
STREAK = [0]             # consecutive trip-ended boots before this one
PREVIOUS_TRIP = [None]   # (op, errno, streak) of the trip that ended the previous boot
_LOGGER = [None]         # the logger whose mirror the trip writes (Logger.reset)
_GC_DISABLE = gc.disable
_RESET = [None]
try:
    import machine as _machine
    _RESET[0] = _machine.reset
except (ImportError, AttributeError):  # pragma: no cover - hosts without machine.reset
    pass


def parse_slot(raw):
    """(flag, streak, op, errno) of the slot at the start of raw, else None."""
    if len(raw) < SLOT_LEN or raw[:6] != b"FSTRIP" or raw[6] not in (0x30, 0x31):
        return None
    for byte in raw[7:15]:
        if byte not in _HEX:
            return None
    if raw[15] != 0x0a:
        return None
    return (raw[6] - 0x30, int(bytes(raw[7:9]), 16), int(bytes(raw[9:11]), 16),
            int(bytes(raw[11:15]), 16))


def _bounded(buf):
    """buf, or its slot and newest history bytes within RTC_LIMIT."""
    if len(buf) <= RTC_LIMIT:
        return buf
    return buf[:SLOT_LEN] + buf[len(buf) - (RTC_LIMIT - SLOT_LEN):]


def storage_trip(op, errno=0):
    """Write the slot in place into the logger's mirror and the RTC, then hard-reset.

    Requires no successful heap allocation: no read of RTC.memory(), no
    formatting, the mirror is at most RTC_LIMIT bytes by construction, and its
    Python frame falls back to the C stack without heap; the GC is off. Without a logger, an RTC or a slot the
    finally still resets. errno is 0..65535 (pointstore.fence_leaf)."""
    try:
        _GC_DISABLE()
        lg = _LOGGER[0]
        b = lg._rtc
        s = STREAK[0] + 1
        b[6] = 49
        b[7] = _HEX[(s >> 4) & 15]; b[8] = _HEX[s & 15]
        b[9] = _HEX[(op >> 4) & 15]; b[10] = _HEX[op & 15]
        b[11] = _HEX[(errno >> 12) & 15]; b[12] = _HEX[(errno >> 8) & 15]
        b[13] = _HEX[(errno >> 4) & 15]; b[14] = _HEX[errno & 15]
        lg.rtc.memory(b)
    finally:
        _RESET[0]()


class Logger:
    def __init__(self, config, severities, error_file="errors.log",
                 error_max=8192, rtc_max=1900, rate_burst=LOG_RATE_BURST,
                 rate_refill_ms=LOG_RATE_REFILL_MS, clock=None):
        self.config, self.severities = config, severities
        self.error_file, self.error_max, self.rtc_max = error_file, error_max, rtc_max
        self.rtc = None
        self.lines, self.start, self.previous = [], 0, ""
        # Mirror of "\n".join(self.lines).encode(), kept across appends.
        self._rtc = bytearray()
        self.saved, self.last, self.repeated = False, None, 0
        self.entry_count = None
        self._level_counts = None
        self._file_tail_open = False
        self.generation = 0
        self.rate_burst, self.rate_refill_ms = rate_burst, rate_refill_ms
        self.clock = clock or time.ticks_ms
        # rate_key -> [tokens, stamp_ms, suppressed]. One bucket per severity
        # and tag, so a flood from one source cannot silence another; tags and
        # severities are code literals, so the set of keys stays small. A
        # summary names only severity, tag and count, never the text of a
        # suppressed line (#3: messages may carry secrets). The limit lowers
        # the number of flash appends; it does not shorten a single write.
        self.buckets = {}
        self.last_rate, self.last_kept, self.tail_key = None, True, None

    def reset(self):
        self.lines, self.previous, self.saved = [], "", False
        self.previous_raw = b""
        self._rtc = bytearray()
        _LOGGER[0] = self
        try:
            import machine
            self.rtc = machine.RTC(); self.rtc.memory()
        except Exception: self.rtc = None
        self.adopt()

    def adopt(self):
        self.saved = False
        if self.rtc is None:
            self.lines, self.start, self.previous = [], 0, ""
            self.previous_raw = b""
            self._rtc = bytearray(); return
        try: raw = self.rtc.memory()
        except Exception: raw = b""
        slot = parse_slot(raw)
        # Migration: without a valid slot (rc17 history, a corrupt slot) every
        # byte is history. Raw bytes stay apart from their display form.
        history = raw[SLOT_LEN:] if slot else raw
        tripped = slot is not None and slot[0] == 1
        STREAK[0] = slot[1] if tripped else 0
        PREVIOUS_TRIP[0] = (slot[2], slot[3], slot[1]) if tripped else None
        self.previous_raw = bytes(history)
        self.previous = decode_lossy(history)
        self.lines = self.previous.split("\n") + ["----- Restart -----"] if history else []
        self.start = len(self.lines)
        self._rtc = _bounded(bytearray(_SLOT_BLANK) + history +
                             (b"\n----- Restart -----" if history else b""))
        try: self.rtc.memory(self._rtc)
        except Exception: pass

    def append(self, line):
        if self.rtc is None: return
        # RTC.memory() has no offset, so the copy into RTC memory stays; what
        # goes away is the join/encode of up to 1.9 KB per line. Trimming down
        # to three quarters amortises the slice copy over several lines.
        # The slot heads the mirror: lines are trimmed behind it, and rtc_max
        # counts the history without the slot. The published mirror stays within
        # RTC_LIMIT at every moment, also when an allocation fails half-way, so
        # storage_trip() can always write it: it grows in place only when the
        # result is within the limit (extend changes nothing when it fails);
        # otherwise the replacement is built and bounded locally and published
        # only after the line list was updated.
        # A mirror shorter than its lines (bounded history or line, undecodable
        # bytes) never loses the line just appended to the cut.
        encoded = line.encode()
        separator = 1 if self.lines else 0
        total = len(self._rtc) + separator + len(encoded)
        trim = total - SLOT_LEN > self.rtc_max
        if not trim and total <= RTC_LIMIT:
            self._rtc.extend(b"\n" + encoded if separator else encoded)
            self.lines.append(line)
        else:
            cut, drop = 0, 0
            if trim:
                target, count = self.rtc_max * 3 // 4, len(self.lines) + 1
                while total - SLOT_LEN - cut > target and count - drop > 1:
                    cut += len(self.lines[drop].encode()) + 1; drop += 1
                cut = min(cut, total - SLOT_LEN - len(encoded))
            history = self._rtc[SLOT_LEN:]
            if separator: history.extend(b"\n")
            history.extend(encoded)
            if drop: history = history[cut:]
            buf = _bounded(self._rtc[:SLOT_LEN] + history)  # one oversized line keeps its newest bytes
            self.lines.append(line)
            if drop:
                del self.lines[:drop]; self.start = max(0, self.start - drop)
            self._rtc = buf
        try: self.rtc.memory(self._rtc)
        except Exception: pass

    def append_file(self, line):
        self.tail_key = None
        step = time.ticks_ms()
        try:
            rotated = False
            try:
                try:
                    if os.stat(self.error_file)[6] > self.error_max:
                        self._level_counts = self.entry_count = None
                        try: os.remove(self.error_file + ".1")
                        except OSError: pass
                        os.rename(self.error_file, self.error_file + ".1")
                        rotated = True
                except OSError: pass
                with open(self.error_file, "a") as fh: fh.write(line + "\n")
            finally: note_storage_step("errorlog_write", step)
            if rotated:
                self.generation += 1
            if self._level_counts is not None:
                if self._file_tail_open:
                    self._level_counts = self.entry_count = None
                else:
                    for record in (line + "\n").splitlines():
                        self._count_record(record, self._level_counts)
                    self.entry_count = self._level_counts[2]
            return True
        except Exception:
            self._level_counts = self.entry_count = None
            return False

    def count_entries(self):
        return self.count_levels()["total"]

    def _retained_records(self):
        """Stream the same concatenated records as read_error().splitlines()."""
        pending, skip_lf = "", False
        for name in (self.error_file + ".1", self.error_file):
            try:
                with open(name) as source:
                    for raw in source:
                        if skip_lf and raw.startswith("\n"):
                            raw = raw[1:]
                        skip_lf = raw.endswith("\r")
                        parts = (pending + raw).splitlines(True)
                        pending = ""
                        for part in parts:
                            record = part.splitlines()[0]
                            if record != part:
                                yield record
                            else:
                                pending = part
            except OSError:
                pass
        self._file_tail_open = bool(pending)
        if pending:
            yield pending

    def _count_record(self, line, counts):
        severity = self._entry_fields(line)[2]
        if severity == "ERROR":
            counts[0] += 1
        elif severity == "WARN":
            counts[1] += 1
        counts[2] += 1

    def count_levels(self):
        """Retained file records only; never logs, flushes, or recursively appends."""
        if self._level_counts is None:
            counts = [0, 0, 0]
            for line in self._retained_records():
                self._count_record(line, counts)
            self._level_counts = counts
            self.entry_count = counts[2]
        return {"error": self._level_counts[0], "warn": self._level_counts[1],
                "total": self._level_counts[2]}

    def _bucket(self, rate_key):
        now = self.clock(); bucket = self.buckets.get(rate_key)
        if bucket is None:
            bucket = self.buckets[rate_key] = [self.rate_burst, now, 0]
            return bucket
        elapsed = time.ticks_diff(now, bucket[1])
        if elapsed < 0:
            # Tick wrap after a long quiet phase counts as "long ago".
            bucket[0], bucket[1] = self.rate_burst, now
        elif elapsed >= self.rate_refill_ms:
            bucket[0] = min(self.rate_burst, bucket[0] + elapsed // self.rate_refill_ms)
            bucket[1] = now
        return bucket

    def _take(self, rate_key):
        bucket = self._bucket(rate_key)
        if bucket[0] > 0:
            bucket[0] -= 1; return True
        return False

    def _stamp(self):
        """"[elapsed]", or "[elapsed utc]" (device clock, s since 2000) once that clock is plausible."""
        elapsed = time.ticks_ms() / 1000
        # The clock is optional: any failure reading it keeps the line, unstamped.
        try:
            utc = time.time() - EPOCH_OFFSET
            if UTC_MIN <= utc < UTC_END:
                return "[%9.1f %d]" % (elapsed, utc)
        except Exception:
            pass
        return "[%9.1f]" % elapsed

    # A summary written in front of an incoming line takes that line's stamp (#142),
    # so it never carries a later time than the line after it.
    def _write_summary(self, rate_key, bucket, stamp=None):
        if bucket[2] and self.append_file(
                "%s ----- %d more %s lines suppressed (rate limit)"
                % (stamp or self._stamp(), bucket[2], rate_key)) is True:
            bucket[2] = 0

    def flush_suppressed(self):
        for rate_key, bucket in self.buckets.items():
            if bucket[2] and self._take(rate_key):
                self._write_summary(rate_key, bucket)

    def flush_repeated(self, stamp=None):
        if not self.repeated: return
        count, self.repeated = self.repeated, 0
        # The repeat line refers to the line right above it, so it is only
        # written while the repeated message is still the last line in the file.
        if self.last_kept and self.tail_key == self.last and self._take(self.last_rate):
            if self.append_file("%s ----- previous message %dx repeated" % (stamp or self._stamp(), count)) is True:
                self.tail_key = self.last; return
        self._bucket(self.last_rate)[2] += count

    def error(self, line, key=None, always=False, rate_key=None, stamp=None):
        if always or key is None:
            self.flush_repeated(stamp); self.last = None; self.append_file(line); return
        # Only a line that reached the file anchors repeats. A repeat of a
        # refused or failed line asks for admission again, so it is written
        # as soon as the bucket has a token instead of staying a bare count.
        if key == self.last and self.last_kept: self.repeated += 1; return
        self.flush_repeated(stamp)
        if rate_key is None: rate_key = key
        self.last, self.last_rate = key, rate_key
        if self._take(rate_key):
            bucket = self.buckets[rate_key]
            self._write_summary(rate_key, bucket, stamp)
            if self.append_file(line) is True:
                self.tail_key, self.last_kept = key, True; return
        else:
            bucket = self.buckets[rate_key]
        bucket[2] += 1; self.last_kept = False

    def log(self, sev, tag, message, print_traceback=False, exception=None):
        rank = self.severities.get(sev, 1)
        if rank < self.severities.get(self.config.get("log_level", "INFO"), 1): return
        muted = tuple(x.strip().upper() for x in self.config.get("log_mute", "").split(",") if x.strip())
        if tag in muted: return
        stamp = self._stamp()
        line = "%s %-5s %-5s %s" % (stamp, sev, tag, message)
        print(line); self.append(line)
        if print_traceback and exception: sys.print_exception(exception)
        if rank >= self.severities["WARN"]:
            self.error(line, "%s|%s|%s" % (sev, tag, message), rate_key=sev + " " + tag, stamp=stamp)

    def log_boot(self, text):
        stamp = self._stamp()
        line = "%s ----- %s" % (stamp, text)
        self.error(line, always=True, stamp=stamp); self.append(line)

    def read_error(self):
        self.flush_repeated(); self.flush_suppressed(); parts = []
        for name in (self.error_file + ".1", self.error_file):
            try:
                with open(name) as fh: parts.append(fh.read())
            except OSError: pass
        return "".join(parts)

    def read_entries(self, cursor=None, limit=200, level=None):
        """Return a bounded incremental view of the persistent log."""
        lines = self.read_error().splitlines()
        count = len(lines)
        start = max(0, count - limit)
        if cursor:
            try:
                generation, offset = [int(value) for value in cursor.split(":", 1)]
                if generation == self.generation and 0 <= offset <= count:
                    start = offset
            except (ValueError, AttributeError):
                pass
        selected = []
        for index, line in enumerate(lines[start:start + limit], start):
            elapsed, utc, severity, source, message = self._entry_fields(line)
            if level and severity != level:
                continue
            entry = {"seq": index, "elapsed_sec": elapsed, "level": severity,
                     "source": source, "message": message}
            if utc is not None:
                entry["utc"] = utc
            selected.append(entry)
        next_offset = min(count, start + limit)
        return {"generation": self.generation,
                "cursor": "%d:%d" % (self.generation, next_offset),
                "entries": selected, "has_more": next_offset < count}

    def _entry_fields(self, line):
        """(elapsed, utc, severity, source, message) of "[elapsed] ..." or "[elapsed utc] ..."."""
        elapsed, utc, severity, source, message = None, None, "", "", line
        if line.startswith("[") and "]" in line:
            stamp, rest = line.split("]", 1)
            numbers = stamp[1:].split()
            try:
                if not 0 < len(numbers) < 3: raise ValueError
                elapsed = float(numbers[0])
                # nan/inf would reach /api/log as bare words, invalid JSON
                if not -1e30 < elapsed < 1e30: raise ValueError
                utc = int(numbers[1]) if len(numbers) == 2 else None
            except ValueError:
                return None, None, "", "", line
            rest = rest.strip(); parts = rest.split(None, 2)
            summary = self._summary_fields(rest)
            if summary:
                severity, source, message = summary
            elif len(parts) >= 2 and parts[0] in self.severities:
                severity, source = parts[0], parts[1]
                message = parts[2] if len(parts) > 2 else ""
            elif elapsed is not None:
                message = rest
        return elapsed, utc, severity, source, message

    def _summary_fields(self, rest):
        """(SEV, TAG, text) for a rate-limit summary, else None."""
        if not rest.startswith("----- "): return None
        text = rest[6:]; words = text.split(" ")
        if (len(words) == 8 and words[0].isdigit() and words[1] == "more"
                and words[2] in self.severities and words[4:] == _SUMMARY_TAIL):
            return words[2], words[3], text
        return None

    def save_previous(self):
        if self.saved or not self.previous: return
        self.saved = True; self.append_file("--- History before the last restart ---")
        for line in self.previous.split("\n"):
            if line: self.append_file(line)
        self.append_file("--- End of history ---")

    def start_new(self):
        self.lines, self.start = [], 0
        self._rtc = bytearray(self._rtc[:SLOT_LEN] or _SLOT_BLANK)
    def reset_error_state(self):
        self.last, self.repeated, self.entry_count = None, 0, None
        self._level_counts = None
        self._file_tail_open = False
        self.buckets, self.last_rate, self.last_kept, self.tail_key = {}, None, True, None
    def clear_rtc(self):
        self.lines, self.start = [], 0
        self._rtc = bytearray(self._rtc[:SLOT_LEN] or _SLOT_BLANK)
        if self.rtc:
            try: self.rtc.memory(self._rtc)
            except Exception: pass
