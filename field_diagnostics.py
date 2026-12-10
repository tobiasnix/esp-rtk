# SPDX-License-Identifier: AGPL-3.0-only
"""Optional bounded field recorder. Producers never touch flash.

NDJSON records have explicit UTC validity, boot/session IDs and monotonic uptime.
MSM masks describe received signals, not successful use by the receiver.
"""
import os
import time
from fsutil import _ENOENT, note_storage_step, random_token, recover_json, replace_json
import ujson as json
import uasyncio as asyncio

MAX_SEGMENTS = 32
SEGMENT_BYTES = 131072
MAX_EVENTS = 32
# Reserved room for capture_attempt records (#128): ordinary events cannot displace them.
CAPTURE_EVENT_SLOTS = 8
MAX_NMEA = 48
# Four full NTRIP reads (net.NTRIP_READ_BYTES, #125): a worker one turn behind while a
# backlog drains keeps the queue and the frame probe.
MAX_RTCM_QUEUE = 16384
SAMPLE_INTERVAL_MS = 5000
FLUSH_INTERVAL_MS = 30000
FLUSH_SLICE_BYTES = 4096
MAX_SIGNAL_OBSERVATIONS = 128
# Pause between two segment removals of a deletion; each remove may stall LittleFS (#41).
DELETE_PAUSE_MS = 10


def new_id():
    return random_token(8)


def bits(data, start, width):
    value = 0
    for index in range(start, start + width):
        value = (value << 1) | ((data[index // 8] >> (7 - index % 8)) & 1)
    return value


class CorrectionProbe:
    """CRC24Q framing and MSM header masks; at most one 1029-byte frame.

    Header offsets follow RTCM MSM / RTKLIB decode_msm_head. No observation,
    frequency-name or ambiguity interpretation is performed on the device.
    """
    def __init__(self):
        self.buffer = bytearray()
        self.table = []
        for value in range(16):
            crc = value << 20
            for _ in range(4):
                crc = (crc << 1) ^ (0x1864cfb if crc & 0x800000 else 0)
            self.table.append(crc & 0xffffff)
        self.counts = {}
        self.masks = {}
        self.bad_crc = 0
        self.truncated_frames = 0
        self.mask_drops = 0
        self.last_ms = None

    def reset_stream(self):
        self.truncated_frames += bool(self.buffer)
        self.buffer = bytearray()

    def feed(self, data):
        for byte in data:
            buf = self.buffer
            if not buf and byte != 0xd3:
                continue
            buf.append(byte)
            if len(buf) == 2 and buf[1] & 0xfc:
                self.buffer = bytearray(b"\xd3" if byte == 0xd3 else b"")
                continue
            if len(buf) < 3:
                continue
            size = ((buf[1] & 3) << 8) + buf[2] + 6
            if len(buf) < size:
                continue
            crc = 0
            for value in buf[:-3]:
                crc ^= value << 16
                crc = ((crc << 4) & 0xffffff) ^ self.table[crc >> 20]
                crc = ((crc << 4) & 0xffffff) ^ self.table[crc >> 20]
            if crc == bits(buf, (size - 3) * 8, 24):
                self._frame(buf[3:-3])
                self.last_ms = time.ticks_ms()
            else:
                self.bad_crc += 1
            self.buffer = bytearray()

    def _frame(self, payload):
        if len(payload) < 2:
            return
        number = bits(payload, 0, 12)
        key = str(number)
        if key in self.counts or len(self.counts) < 64:
            self.counts[key] = self.counts.get(key, 0) + 1
        if not (1071 <= number <= 1127 and 1 <= number % 10 <= 7 and len(payload) >= 22):
            return
        satellites = [i + 1 for i in range(64) if bits(payload, 73 + i, 1)]
        signals = [i + 1 for i in range(32) if bits(payload, 137 + i, 1)]
        cell_count = len(satellites) * len(signals)
        if 169 + cell_count > len(payload) * 8:
            return
        station = bits(payload, 12, 12)
        # Different masks in multiple messages of the same type must survive.
        key = (number, station, tuple(satellites), tuple(signals))
        if key not in self.masks and len(self.masks) >= 32:
            self.mask_drops += 1
            return
        self.masks[key] = {"type": number, "station": station,
                           "satellite_ids": satellites, "signal_ids": signals,
                           "epoch_raw": bits(payload, 24, 30),
                           "multiple_message": bits(payload, 54, 1),
                           "active_cells": sum(bits(payload, 169 + i, 1)
                                               for i in range(cell_count))}

    def snapshot(self):
        result = {"types": self.counts, "msm": list(self.masks.values()),
                  "crc_failures": self.bad_crc, "truncated_frames": self.truncated_frames,
                  "mask_drops": self.mask_drops,
                  "valid_frame_age_ms": None if self.last_ms is None else
                  max(0, time.ticks_diff(time.ticks_ms(), self.last_ms))}
        self.counts = {}
        self.masks = {}
        return result


class FieldRecorder:
    def __init__(self, prefix="field-diagnostics", segment_bytes=SEGMENT_BYTES,
                 max_segments=MAX_SEGMENTS):
        self.prefix = prefix
        self.segment_bytes = segment_bytes
        self.max_segments = max_segments
        # Per-sample maxima in ms of open, write, close and statvfs (#41 F5).
        self._io_max = [None, None, None, None]
        self.enabled = False
        self.initialized = False
        self.boot = new_id()
        self.session = None
        self.files = []
        self.current = None
        self.sequence = 0
        self.events = []
        # (after, record): after is how many ordinary records were ever queued
        # before this capture_attempt; flush writes both lists in enqueue order.
        self.capture_events = []
        self._events_appended = 0
        self._events_consumed = 0
        self.nmea = []
        self.signals = {}
        self.used_satellites = {}
        self.rtcm_queue = []
        self.rtcm_bytes = 0
        self.probe = None
        self.error = None
        self.export_readers = 0
        # delete_recordings() runs: no start, export, deletion or flush meanwhile.
        self.deleting = False
        self.dropped_events = 0
        self.dropped_capture_events = 0
        self.dropped_nmea = 0
        self.dropped_rtcm_bytes = 0
        self.samples = 0
        self.rotations = 0
        self.last_write_ms = 0
        self.max_write_ms = 0
        self.flush_count = 0
        # Bytes that may still be written without a new statvfs reserve check.
        self._reserve_budget = 0
        # The budget was checked for the next segment, which may start on it.
        self._prepared = False
        self.last_sample = None
        self._last_ticks = time.ticks_ms()
        self._uptime_ms = 0
        # Sampling deadline of run(); start() moves it so the first window is complete.
        self._sample_due = self._last_ticks

    def stamp(self, kind, data):
        now = time.ticks_ms()
        self._uptime_ms += max(0, time.ticks_diff(now, self._last_ticks))
        self._last_ticks = now
        clock = time.gmtime()
        valid = clock[0] >= 2024
        utc = ("%04d-%02d-%02dT%02d:%02d:%02dZ" % clock[:6]) if valid else None
        return {"kind": kind, "boot": self.boot, "session": self.session,
                "utc": utc, "clock_valid": valid, "up_ms": self._uptime_ms,
                "data": data}

    def initialize(self):
        if self.initialized:
            return
        from state import app
        self._uptime_ms = app.uptime_seconds() * 1000
        self._last_ticks = time.ticks_ms()
        self.files = self._scan_segments()
        self.sequence = self.files[-1][0] if self.files else 0
        saved = {}

        def validate(path):
            value = self._read_state(path)
            if value is None:
                return False
            saved.clear()
            saved.update(value)
            return True

        recover_json(self.prefix + ".state", validate, fs=os)
        self.session = saved.get("session")
        self.enabled = saved.get("enabled") is True and isinstance(self.session, str)
        self.initialized = True
        if self.enabled:
            self.probe = CorrectionProbe()
            self.event("boot", {"reset_cause": app.stats.get("reset_cause"), "resumed": True})
            # Persist the boot before potentially lengthy survey-store recovery.
            self.flush()

    def _scan_segments(self):
        """Sorted [sequence, path, size] of every <prefix>-<8 digits>.jsonl."""
        folder, base = self.prefix.rsplit("/", 1) if "/" in self.prefix else (".", self.prefix)
        files = []
        for name in os.listdir(folder):
            stem = name[len(base) + 1:-6]
            if name.startswith(base + "-") and name.endswith(".jsonl") and len(stem) == 8 and stem.isdigit():
                path = folder + "/" + name
                files.append([int(stem), path, os.stat(path)[6]])
        files.sort()
        return files

    @staticmethod
    def _read_state(path):
        try:
            with open(path) as handle:
                value = json.load(handle)
            return value if isinstance(value, dict) else None
        except OSError as error:
            if not error.args or error.args[0] != _ENOENT:
                raise
        except (ValueError, TypeError):
            pass
        return None

    def _persist(self, enabled, session):
        value = {"enabled": enabled, "session": session}

        def write(path):
            with open(path, "w") as handle:
                json.dump(value, handle)

        def validate(path):
            saved = self._read_state(path)
            # Equality alone accepts numeric 1 for True, but initialize()
            # deliberately resumes only an actual JSON boolean true.
            return saved == value and saved.get("enabled") is enabled

        replace_json(self.prefix + ".state", write, validate, fs=os)

    def start(self):
        self.initialize()
        if self.deleting:
            raise ValueError("delete_in_progress")
        if self.export_readers:
            raise ValueError("export_in_progress")
        if self.enabled:
            return self.status()
        session = new_id()
        self._persist(True, session)
        self.session = session
        self.enabled = True
        # Drop lag from the boot phase or the pause between recordings. The first
        # sample is due one full interval later, so its window has seen the ticker.
        from state import app
        app.take_loop_lag_window_max()
        app.take_lag_steps()
        # Likewise the tracker's append window (#126); its since-boot counters stay.
        from state import _instances
        tracker = _instances.get("tracking")
        if tracker is not None:
            try:
                tracker.restart_diagnostics_window()
            except Exception:
                pass
        self._sample_due = time.ticks_ms()
        self.error = None
        self.probe = CorrectionProbe()
        self.current = None
        self.last_sample = None
        self.nmea = []
        self.signals = {}
        self.used_satellites = {}
        self.rtcm_queue = []
        self.rtcm_bytes = 0
        self.event("start", {})
        self.flush()
        return self.status()

    def stop(self):
        self.initialize()
        # Disable the resume marker before flushing, including on write failure.
        self._persist(False, self.session)
        self.event("stop", {})
        self.flush()
        self.enabled = False
        self.probe = None
        self.nmea = []
        self.signals = {}
        self.used_satellites = {}
        self.rtcm_queue = []
        self.rtcm_bytes = 0
        self.current = None
        return self.status()

    def delete_recordings(self):
        """Remove every recognised segment, one per step, and reset the recorder.

        A generator so that callers decide the pacing: the HTTP action sleeps
        DELETE_PAUSE_MS between steps, a factory reset (#2) may drive it
        synchronously. Phases: the first next() initialises the recorder
        (its errors propagate) and refuses with ValueError("diagnostics_busy")
        while recording, exporting or deleting, without any change. Then,
        under the deleting lock, pending records are dropped and each entry of
        self.files is removed in place; every step yields the entry's size (an
        int, also 0; a vanished file counts as removed) or None if the removal
        failed, which keeps the entry. A final metadata phase writes .state
        (stopped, no session) and rebuilds the segment list from the folder,
        also when the generator is closed early. An incomplete deletion
        (failed removal, state write or rebuild) ends the normal run with
        OSError("delete_incomplete") and leaves error = "delete_failed".
        """
        self.initialize()
        if self.enabled or self.export_readers or self.deleting:
            raise ValueError("diagnostics_busy")
        self.deleting = True
        try:
            persisted = False
            try:
                # Pending records, also those of a failed stop() flush, belong
                # to the recording that is going away.
                self.events = []
                self._events_consumed = self._events_appended
                self.capture_events = []
                self.nmea = []
                self.signals = {}
                self.used_satellites = {}
                self.rtcm_queue = []
                self.rtcm_bytes = 0
                self.current = None
                self.probe = None
                index = 0
                while index < len(self.files):
                    entry = self.files[index]
                    kept = False
                    try:
                        os.remove(entry[1])
                    except OSError as error:
                        kept = not (error.args and error.args[0] == _ENOENT)
                    if kept:
                        # Pause outside the handler: the exception must not stay alive across it.
                        index += 1
                        yield None
                        continue
                    del self.files[index]
                    yield entry[2]
                try:
                    self._persist(False, None)
                    persisted = True
                except (OSError, MemoryError):
                    pass
            finally:
                try:
                    self._reset_after_delete(not persisted)
                except Exception:
                    # self.files still holds exactly the entries not removed.
                    self.sequence = self.files[-1][0] if self.files else 0
                    self.error = "delete_failed"
            if self.error is not None:
                raise OSError("delete_incomplete")
        finally:
            # No file work here: the lock must fall on every path.
            self.deleting = False

    def _reset_after_delete(self, persist_failed):
        """Clear the RAM state of the deleted recording, then rebuild the
        segment list from the folder. The caller handles a failing scan."""
        self.current = None
        self.session = None
        self.last_sample = None
        self.samples = 0
        self.rotations = 0
        self.dropped_events = 0
        self.dropped_capture_events = 0
        self.dropped_nmea = 0
        self.dropped_rtcm_bytes = 0
        self.last_write_ms = 0
        self.max_write_ms = 0
        self.flush_count = 0
        self._reserve_budget = 0
        self._prepared = False
        self.files = self._scan_segments()
        self.sequence = self.files[-1][0] if self.files else 0
        self.error = "delete_failed" if self.files or persist_failed else None

    def event(self, kind, data=None):
        if not self.enabled:
            return
        if kind == "capture_attempt":
            # Its own ring: a full ordinary queue never drops a capture outcome.
            # Queue the new record first; only then evict, so a failed stamp or
            # append leaves the ring and its overflow count as they were.
            self.capture_events.append((self._events_appended, self.stamp(kind, data or {})))
            if len(self.capture_events) > CAPTURE_EVENT_SLOTS:
                self.capture_events.pop(0)
                self.dropped_capture_events += 1
            return
        if len(self.events) >= MAX_EVENTS:
            self.dropped_events += 1
            return
        self.events.append(self.stamp(kind, data or {}))
        self._events_appended += 1

    def _pending(self):
        """Both queues merged in enqueue order, as (is_capture, record) pairs.

        The ordinary record with absolute index i precedes a capture whose
        after is greater than i; up_ms plays no part in the order."""
        captures = self.capture_events
        index, position = self._events_consumed, 0
        for record in self.events:
            while position < len(captures) and captures[position][0] <= index:
                yield True, captures[position][1]
                position += 1
            yield False, record
            index += 1
        while position < len(captures):
            yield True, captures[position][1]
            position += 1

    def observe_nmea(self, line):
        if not self.enabled:
            return
        if len(self.nmea) >= MAX_NMEA or len(line) > 160:
            self.dropped_nmea += 1
        else:
            self.nmea.append(line)

    def _consume_nmea(self, limit=4):
        """Compact queued GSV/GSA outside the GNSS receive path."""
        for _ in range(min(limit, len(self.nmea))):
            line = self.nmea.pop(0)
            try:
                fields = line.split("*", 1)[0].split(",")
                sentence_type = fields[0][3:6]
                if sentence_type == "GSV":
                    values = fields[4:]
                    signal = values[-1] if len(values) % 4 == 1 else ""
                    if signal:
                        values = values[:-1]
                    talker = fields[0][1:3]
                    for index in range(0, len(values) - 3, 4):
                        satellite = values[index]
                        if not satellite:
                            continue
                        key = (talker, signal, satellite)
                        if key not in self.signals and len(self.signals) >= MAX_SIGNAL_OBSERVATIONS:
                            self.dropped_nmea += 1
                            continue
                        self.signals[key] = [talker, signal, int(satellite),
                                             int(values[index + 1]) if values[index + 1] else None,
                                             int(values[index + 2]) if values[index + 2] else None,
                                             int(values[index + 3]) if values[index + 3] else None]
                elif sentence_type == "GSA":
                    system = fields[-1] if len(fields) > 18 else ""
                    self.used_satellites[system] = [int(value) for value in fields[3:15]
                                                    if value]
            except (ValueError, IndexError, TypeError):
                self.dropped_nmea += 1

    def _signal_snapshot(self):
        result = {"format": "talker,signal,satellite,elevation_deg,azimuth_deg,cn0_dbhz",
                  "observations": list(self.signals.values()),
                  "used_satellites": self.used_satellites}
        self.signals = {}
        self.used_satellites = {}
        return result

    def rtcm_boundary(self):
        if not self.enabled:
            return
        if len(self.rtcm_queue) >= MAX_EVENTS:
            self.dropped_rtcm_bytes += self.rtcm_bytes
            self.rtcm_queue = []
            self.rtcm_bytes = 0
        # Preserve order: consume old queued frames before resetting framing.
        self.rtcm_queue.append(None)

    def observe_rtcm(self, data):
        if not self.enabled:
            return
        if self.rtcm_bytes + len(data) > MAX_RTCM_QUEUE:
            self.dropped_rtcm_bytes += len(data)
            # A missing chunk invalidates the pending partial frame.
            self.dropped_rtcm_bytes += self.rtcm_bytes
            self.rtcm_queue = []
            self.rtcm_bytes = 0
            self.probe.reset_stream()
        else:
            self.rtcm_queue.append(bytes(data))
            self.rtcm_bytes += len(data)

    def _remove_oldest(self):
        old = self.files[0]
        if self.current is old:
            return False
        step = time.ticks_ms()
        try: os.remove(old[1])
        finally: note_storage_step("recorder_remove", step)
        self.files.pop(0)
        self.rotations += 1
        return True

    def _space(self, required):
        # statvfs walks the whole LittleFS volume (0.5-0.6 s measured on the
        # device), so a successful check grants a budget that later batches spend
        # without a new check. The budget is capped at one segment plus this
        # request and every new segment checks again, so after other writers
        # (tracking) have consumed the reserve, the recorder itself can overshoot
        # the 20 % line by at most one segment plus this request before the next
        # check.
        if self._reserve_budget >= required:
            return
        folder = self.prefix.rsplit("/", 1)[0] if "/" in self.prefix else "."
        while True:
            step = time.ticks_ms()
            try: stat = os.statvfs(folder)
            finally: self._note_io(3, note_storage_step("recorder_statvfs", step))
            headroom = stat[0] * stat[3] - stat[0] * stat[2] // 5
            if headroom - required >= 0:
                self._reserve_budget = min(headroom, self.segment_bytes + required)
                return
            if not self.files or not self._remove_oldest():
                self._reserve_budget = 0
                raise OSError("storage_reserve")

    def _spend_reserve(self, written):
        self._reserve_budget = max(0, self._reserve_budget - written)

    def _rotation_due(self, size):
        return self.current is None or self.current[2] + size > self.segment_bytes

    def _prepare_segment(self, required):
        """Close the current segment, make room in the ring and check the reserve
        once for exactly the next segment, whose first write may spend it."""
        self.current = None
        self._prepared = False
        self._reserve_budget = 0
        while len(self.files) >= self.max_segments:
            self._remove_oldest()
        self._space(required)
        self._prepared = True

    def _note_io(self, slot, elapsed):
        """Longest open, write, close, statvfs (slots 0-3) until the next sample (#41 F5)."""
        window = self._io_max
        if window[slot] is None or elapsed > window[slot]:
            window[slot] = elapsed

    def _append_file(self, path, mode, data):
        """Open, write and close as three storage leaf steps (#41 D21); the bytes written."""
        # Each leaf is timed in finally: a failing call keeps its time (#41 review).
        step = time.ticks_ms()
        try: handle = open(path, mode)
        finally: self._note_io(0, note_storage_step("recorder_open", step))
        try:
            step = time.ticks_ms()
            try: written = handle.write(data)
            finally: self._note_io(1, note_storage_step("recorder_write", step))
        finally:
            step = time.ticks_ms()
            try: handle.close()
            finally: self._note_io(2, note_storage_step("recorder_close", step))
        return written

    def _write(self, data):
        rotate = self._rotation_due(len(data))
        if rotate and not self._prepared:
            self._prepare_segment(len(data) + 8192)
        # One reserve check per batch, including the possible segment header.
        self._space(len(data) + 8192)
        self._prepared = False
        if rotate:
            self.sequence += 1
            path = "%s-%08d.jsonl" % (self.prefix, self.sequence)
            from cfg import CONFIG
            header = self.stamp("segment", {"schema": 2, "firmware": CONFIG.get("version"),
                                "sequence": self.sequence,
                                "sample_interval_ms": SAMPLE_INTERVAL_MS,
                                "flush_interval_ms": FLUSH_INTERVAL_MS,
                                "gsv_format": "compact latest checksum-valid GSV/GSA observations",
                                "rtcm_format": "CRC24Q-valid frame counts and MSM signal masks",
                                "power_loss": "pending records may be lost; ignore incomplete final lines"})
            line = (json.dumps(header) + "\n").encode()
            self._append_file(path, "wb", line)
            self._spend_reserve(len(line))
            self.current = [self.sequence, path, os.stat(path)[6]]
            self.files.append(self.current)
        if self._append_file(self.current[1], "ab", data) != len(data):
            raise OSError("short_write")
        self._spend_reserve(len(data))
        self.current[2] += len(data)

    def flush(self, max_bytes=None):
        """Write all pending records, or with max_bytes exactly one batch.

        A bounded batch always takes its first record, even a larger one, and
        further records only while the batch stays within max_bytes.
        """
        if self.deleting:
            # Nothing may reach flash during delete_recordings(), not even
            # the worker's drain or the shutdown flush.
            return
        started = time.ticks_ms()
        had_records = bool(self.events or self.capture_events)
        try:
            while self.events or self.capture_events:
                # statvfs and close/commit are expensive on LittleFS. A burst of
                # connection events must share one reserve check and append.
                encoded = []
                size = 0
                ordinary = captured = 0
                limit = min(32768, self.segment_bytes // 2)
                bound = limit if max_bytes is None else min(limit, max_bytes)
                for is_capture, record in self._pending():
                    line = (json.dumps(record) + "\n").encode()
                    if len(line) > limit:
                        raise ValueError("record_too_large")
                    if encoded and size + len(line) > bound:
                        break
                    encoded.append(line)
                    size += len(line)
                    if is_capture:
                        captured += 1
                    else:
                        ordinary += 1
                if max_bytes is not None and self._rotation_due(size) and not self._prepared:
                    # The new segment's statvfs takes this slice on its own; the
                    # next slice writes header and data on the checked budget.
                    self._prepare_segment(size + 8192)
                    break
                self._write(b"".join(encoded))
                # The batch is a prefix of the merged order: a prefix of each list.
                del self.events[:ordinary]
                self._events_consumed += ordinary
                del self.capture_events[:captured]
                if max_bytes is not None:
                    break
            self.error = None
        except (OSError, ValueError, MemoryError) as error:
            self.error = "storage_reserve" if str(error) == "storage_reserve" else "write_failed"
            # Do not append valid JSON to a possibly torn final record.
            self.current = None
            # Check the reserve again on the next attempt.
            self._reserve_budget = 0
            self._prepared = False
        self.last_write_ms = max(0, time.ticks_diff(time.ticks_ms(), started))
        self.max_write_ms = max(self.max_write_ms, self.last_write_ms)
        if had_records:
            self.flush_count += 1

    @staticmethod
    def _tracking_snapshot(tracker):
        """The tracker's diagnostics_sample() (#126); None without one or if it fails.

        main.py registers the tracker in _instances, so this module never
        imports tracking and tracking never imports this module."""
        if tracker is None:
            return None
        try:
            return tracker.diagnostics_sample()
        except Exception:
            return None

    def sample(self):
        if not self.enabled:
            return
        from state import app, _instances
        fix = app.last_fix or {}
        network = _instances.get("network")
        ntrip = _instances.get("ntrip")
        gnss = _instances.get("gnss")
        radio = {"rssi": None, "channel": None}
        link_connected = None
        if network is not None:
            try:
                link_connected = network.wlan_sta.isconnected()
                if link_connected:
                    radio = {"rssi": network.wlan_sta.status("rssi"),
                             "channel": network.wlan_sta.config("channel")}
            except (OSError, ValueError, AttributeError):
                pass
        selected = {key: fix.get(key) for key in
                    ("utc", "qual", "sats", "hdop", "lat", "lon", "alt",
                     "lat_e8", "lon_e8", "alt_mm", "geoid_sep_mm",
                     "correction_age_sec", "station_id", "receiver_accuracy")}
        alt_mm, geoid_mm = fix.get("alt_mm"), fix.get("geoid_sep_mm")
        selected["alt_ellipsoid_mm"] = (alt_mm + geoid_mm if type(alt_mm) is int and type(geoid_mm) is int
                                        else None)
        gst = selected.get("receiver_accuracy")
        if gst:
            selected["receiver_accuracy"] = {key: gst.get(key) for key in
                ("utc", "horizontal_sigma_m", "altitude_sigma_m")}
        now = time.ticks_ms()
        io_max, self._io_max = self._io_max, [None, None, None, None]
        flow = ntrip.flow_summary() if ntrip else {}
        epoch_age = ntrip.rtcm.epoch_age_ms(now) if ntrip else None
        epoch_age_sec = None if epoch_age is None else round(epoch_age / 1000, 1)
        data = {"fix": selected,
                "fix_age_ms": app.fix_age_ms(now),
                "fix_stale": app.fix_is_stale(now),
                "sample_gap_ms": None if self.last_sample is None else time.ticks_diff(now, self.last_sample),
                "loop_lag_max_ms": app.take_loop_lag_window_max(),
                "lag_steps": app.take_lag_steps(),
                "periodic_gc": (dict(app.stats["periodic_gc"])
                                if app.stats.get("periodic_gc") is not None else None),
                "route_startup": app.stats.get("route_startup"),
                "wifi": {"state": app.stats.get("access_state"), "profile": app.stats.get("wifi_profile"),
                         "link_connected": link_connected,
                         "ready_event": app.wifi_connected_event.is_set(), "radio": radio},
                "ntrip": {"state": app.stats.get("ntrip_state"), "endpoint": app.stats.get("ntrip_endpoint"),
                          "bytes": app.stats.get("ntrip_bytes"), "gga_sent": app.stats.get("ntrip_gga_sent"),
                          "epoch_age_sec": epoch_age_sec, "substate": app.stats.get("ntrip_substate"),
                          "uart_short_writes": flow.get("uart_short_writes"),
                          "service_crs": ntrip.rtcm.service_crs if ntrip else None,
                          "flow": {key: flow.get(key) for key in
                                   ("connections", "read_timeouts", "rx_age_ms", "rx_chunks",
                                    "rx_gap_max_ms", "uart_write_max_ms", "gga_failures",
                                    "gga_gap_max_ms", "dns_ms", "dns_max_ms", "dns_unseparated",
                                    "connect_ms", "connect_max_ms")}},
                "storage": {"flush_count": self.flush_count,
                            "last_write_ms": self.last_write_ms,
                            "max_write_ms": self.max_write_ms,
                            "open_max_ms": io_max[0], "write_max_ms": io_max[1],
                            "close_max_ms": io_max[2], "statvfs_max_ms": io_max[3]},
                "rtcm": self.probe.snapshot(), "signal_summary": self._signal_snapshot(),
                "latest_gst": dict(gnss.last_gst) if gnss and gnss.last_gst else None,
                "gst_age_ms": (max(0, time.ticks_diff(now, gnss.last_gst_time))
                               if gnss and gnss.last_gst_time is not None else None),
                "drops": {"events": self.dropped_events, "nmea": self.dropped_nmea,
                          "rtcm_bytes": self.dropped_rtcm_bytes},
                "tracking": self._tracking_snapshot(_instances.get("tracking")),
                "runtime": {key: app.stats.get(key) for key in
                            ("crc_errors", "gga_parse_errors", "queue_overflows", "task_restarts",
                             "nmea_backlog_bytes", "nmea_backlog_max_bytes",
                             "clock_backlog_skips", "capture_event_errors",
                             "capture_drain_timeouts", "http_busy_503")}}
        data["runtime"]["dropped_capture_events"] = self.dropped_capture_events
        self.last_sample = now
        self.samples += 1
        self.event("sample", data)

    def status(self):
        return {"enabled": self.enabled, "session": self.session, "boot": self.boot,
                "error": self.error, "samples_this_boot": self.samples,
                "stored_bytes": sum(item[2] for item in self.files),
                "limit_bytes": self.max_segments * self.segment_bytes,
                "segments": len(self.files), "rotations_this_boot": self.rotations,
                "dropped_events": self.dropped_events,
                "dropped_capture_events": self.dropped_capture_events,
                "dropped_nmea": self.dropped_nmea,
                "dropped_rtcm_bytes": self.dropped_rtcm_bytes,
                "max_write_ms": self.max_write_ms,
                "sample_interval_ms": SAMPLE_INTERVAL_MS,
                "flush_interval_ms": FLUSH_INTERVAL_MS,
                "pending_records": len(self.events) + len(self.capture_events),
                "pending_nmea": len(self.nmea)}

    async def run(self):
        from state import app, shutdown_event
        self.initialize()
        self._sample_due = time.ticks_ms()
        flush_due = self._sample_due
        draining = False
        while not shutdown_event.is_set():
            app.beat("field_diagnostics")
            if self.enabled:
                # Bounded extra work, after corrections have already reached UART.
                if self.rtcm_queue:
                    chunk = self.rtcm_queue.pop(0)
                    if chunk is None:
                        self.probe.reset_stream()
                    else:
                        self.rtcm_bytes -= len(chunk)
                        self.probe.feed(chunk)
                    await asyncio.sleep_ms(0)
            # stop() or delete_recordings() may have run during the yield.
            if self.enabled and not self.deleting:
                self._consume_nmea(4)
                now = time.ticks_ms()
                if time.ticks_diff(now, self._sample_due) >= SAMPLE_INTERVAL_MS:
                    self._sample_due = now
                    self.sample()
                if time.ticks_diff(now, flush_due) >= FLUSH_INTERVAL_MS:
                    flush_due = now
                    draining = True
                # Drain in slices, one per loop pass: a single 27 KB batch held
                # the loop for 0.6-0.7 s plus statvfs, a single record <= 0.25 s.
                # A write error ends the drain until the next due interval.
                if draining:
                    self.flush(FLUSH_SLICE_BYTES)
                    draining = bool(self.events or self.capture_events) and self.error is None
            else:
                # stop() has already written everything synchronously; a
                # deletion drops whatever is left.
                draining = False
            await asyncio.sleep_ms(50)
        self.flush()


recorder = FieldRecorder()
