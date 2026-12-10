# SPDX-License-Identifier: AGPL-3.0-only
"""Generation-based segmented flash store with bounded RAM expansion."""
import gc
import os
import time
import ujson
import geo
from fsutil import (_ENOENT, STEP, StepBudget, _ticks_us as _clock_ticks_us, drive_steps,
                    elapsed_us, note_storage_step, replace_json, promote_file)
try:
    import hashlib
except ImportError:  # pragma: no cover
    import uhashlib as hashlib
try:
    from array import array
except ImportError:  # pragma: no cover
    array = None

# Manifest schema 4 introduced record marker 3 (exact [lon_e8, lat_e8, alt_mm]
# integers). Marker 2 records hold float degrees/metres written by schema <= 3
# firmware; they stay readable and decode tagged as "legacy_float32".
POINT_STORE_SCHEMA = 4
_LEGACY_MARKER, _EXACT_MARKER = 2, 3
_INTERNED_KEYS = ("profile_id", "station_id", "reference_frame",
    "reference_frame_epoch", "ntrip_mount")
POINT_CACHE_SIZE = 32
POINT_WRITE_BATCH = 16
POINT_SEGMENT_BYTES = 131072
# Isolated hardware: eight records take 21.5 ms median, while other ready
# services add further time between GNSS turns. Keep each decode turn smaller.
SCAN_BATCH_RECORDS = 4
SCAN_HASH_BYTES = 4096
# Read nearby sampled vertices forward instead of seeking for every map point.
# At most four discarded blocks between selections; sparse indexes still seek.
POINT_READ_BLOCK_BYTES = 4096
POINT_READ_FORWARD_BYTES = 4 * POINT_READ_BLOCK_BYTES
# Optional RAM geometry index, populated by reads already required at startup.
# Exact signed 64-bit triples plus 32-bit locators: <=112 KiB raw payload.
MAP_GEOMETRY_VERTICES = 4096
MAP_GEOMETRY_LINES = 32
_OFFSET_BITS = 20
MAX_POINT_SEGMENT = 0xFFFFFFFF >> _OFFSET_BITS  # Locators are array("I") entries.
_OFFSET_MASK = (1 << _OFFSET_BITS) - 1
_KEYS = ("recorded_at","fix_quality","fix_status","satellites","hdop",
    "correction_age_sec","station_id","source","accuracy_observation",
    "receiver_accuracy","quality","profile_id","record_order","samples",
    "rtk_fixed_samples","horizontal_mean_deviation_m","horizontal_max_deviation_m",
    "vertical_mean_deviation_m","vertical_max_deviation_m","expected_samples",
    "horizontal_sigma_mean_m","horizontal_sigma_max_m","vertical_sigma_mean_m",
    "vertical_sigma_max_m","horizontal_sigma_m","vertical_sigma_m",
    "semi_major_sigma_m","semi_minor_sigma_m","altitude_sigma_m","accepted",
    "reasons","duration_sec","source_samples","gst_complete",
    "accepted_fix_samples","precision","geoid_sep_mm","alt_ellipsoid_mm",
    "reference_frame","reference_frame_epoch","ntrip_mount","antenna_height_mm")
_KEY_TO_CODE = dict((key,index) for index,key in enumerate(_KEYS))
_STRINGS = ("automatic", "manual", "start", "RTK_FIXED", "RTK_FLOAT",
    "GPS", "DGPS", "NMEA_GST", "accepted", "rejected", "e8", "legacy_float32",
    "WGS84/ITRF")
_STRING_TO_CODE = dict((value,index) for index,value in enumerate(_STRINGS))

def _compact(value):
    if isinstance(value,dict):
        out=[-1]
        for key,item in value.items():
            out.extend((_KEY_TO_CODE.get(key,key),_compact(item)))
        return out
    if isinstance(value,list):return [_compact(item) for item in value]
    if isinstance(value,str) and value in _STRING_TO_CODE:
        # A dict marker cannot collide with an application dict: normal dicts
        # have already been converted to the tagged list representation above.
        return {"$":_STRING_TO_CODE[value]}
    return value

def _expand(value):
    if isinstance(value,dict) and len(value)==1 and "$" in value:
        code=value["$"]
        if isinstance(code,int) and 0<=code<len(_STRINGS):return _STRINGS[code]
    if isinstance(value,list) and value and value[0]==-1:
        out={}
        for index in range(1,len(value),2):
            key=value[index]
            if isinstance(key,int) and 0<=key<len(_KEYS):key=_KEYS[key]
            out[key]=_expand(value[index+1])
        return out
    if isinstance(value,list):return [_expand(item) for item in value]
    return value

class RecoveryNeedsSpace(OSError):
    """ENOSPC at an enumerated recovery write of the load (rc21 Part R): the stored
    survey is healthy, its recovery needs free flash. cause is the tracking_startup
    cause; str() is exactly message."""
    cause = "recovery_needs_space"
    message = "Survey recovery needs free flash space. Free space, then restart."

    def __init__(self):
        super().__init__(self.message)


def needs_space(error):
    """RecoveryNeedsSpace for an ENOSPC OSError, else error itself (load-time sites only)."""
    if error.args and error.args[0] == 28:
        return RecoveryNeedsSpace()
    return error


class LegacyConversionError(ValueError):
    """A structurally valid legacy vertex whose coordinate cannot be converted.

    Scans skip only that vertex (see _scan_file_steps); any other ValueError
    from _decode means damaged bytes. order and line_id name the record.
    """
    def __init__(self, order, line_id):
        super().__init__("Legacy point-store coordinate is invalid.")
        self.order, self.line_id = order, line_id

def _legacy_vertex(order, line_id, coordinate, measurement):
    """Decode a float-degree vertex of schema <= 3 into exact integers.

    ``measurement`` is a fresh dict (or None when not requested); it gains the
    "legacy_float32" tag unless it carries a precision already. Raises
    LegacyConversionError when only the coordinate is invalid.
    """
    order = int(order)
    if not isinstance(line_id, str) or not line_id:
        raise ValueError("Invalid point-store line.")
    try:
        coordinate = geo.legacy_coordinate_to_e8(coordinate)
    except ValueError:
        raise LegacyConversionError(order, line_id)
    if measurement is not None and "precision" not in measurement:
        measurement["precision"] = "legacy_float32"
    return {"record":"vertex","order":order,"line_id":line_id,
            "coordinate":coordinate,"measurement":measurement}

def _exact(coordinate):
    """Return an exact [lon_e8, lat_e8, alt_mm] triple or raise ValueError."""
    if (not isinstance(coordinate,(list,tuple)) or len(coordinate)!=3 or
            type(coordinate[0]) is not int or type(coordinate[1]) is not int or
            type(coordinate[2]) is not int):
        raise ValueError("Point-store coordinates must be exact integers.")
    return coordinate

def _offsets(): return array("I") if array else []
def _copy_offsets(values): return array("I", values) if array else list(values)
_NO_OFFSETS = _offsets()


def _drop_last(points):
    """Remove and return the last locator of a non-empty line, in place (#141).

    MicroPython 1.28's array has neither pop() nor item deletion; assigning
    an empty array of the same type code to the last slice shrinks it in
    place without a copy. A list (no array module) takes the same form."""
    removed = points[-1]
    points[-1:] = _NO_OFFSETS
    return removed

def _scan_profile():
    return {key: 0 for key in ("scan_batches", "scan_work_us_sum",
        "scan_batch_last_us", "scan_batch_max_us", "scan_postlude_us",
        "scan_wait_us_sum", "scan_wait_last_us", "scan_wait_max_us",
        "scan_manifest_us", "scan_decoded_records", "scan_hash_bytes",
        "scan_verified_sealed_segments")}
def _ticks_us():
    # Keep the owner's replaceable time module and public test patch target.
    return _clock_ticks_us(time)


def _elapsed(started):
    return elapsed_us(started, _ticks_us, clock_module=time)

class FlashSequence:
    def __init__(self, store, line_id, field):
        self.store, self.line_id, self.field = store, line_id, field
    def __len__(self): return len(self.store.offsets.get(self.line_id, ()))
    def __bool__(self): return bool(len(self))
    def __iter__(self):
        for index in range(len(self)): yield self[index]
    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[item] for item in range(*index.indices(len(self)))]
        if index < 0: index += len(self)
        values = self.store.offsets.get(self.line_id, ())
        if index < 0 or index >= len(values): raise IndexError(index)
        return self.store.read(values[index])[self.field]

# #138 batch 2a, the write fence: after any exception at one of the seven survey
# writer leaves (point writer: write in append and remove_last, flush in sync,
# close in close; journal writer: write, flush, close), that handle is never
# written, flushed, closed or released again. The leaf's handler first calls the
# built-in gc.disable() (no Python frame, so no collection can run after the
# handler's first statement), then fence_leaf(): it latches the op in
# preallocated lists and calls the production trip (cfg.storage_trip: RTC slot,
# hard reset) from its finally. No successful heap allocation is required on the
# way to the reset: a Python frame that finds no heap uses the C stack, and the
# guarded errno read may fail. Without a trip (staging, probes, benchmark) the
# caller re-raises the original exception, the GC is back on and the store stays
# latched.
_gc_disable, _gc_enable = gc.disable, gc.enable
_FENCED = "Survey writes are stopped after a storage error; restart the device."


def fence_leaf(store, op, error):
    _gc_disable()
    trip = store._trip
    try:
        latch = store._latch
        latch[1] = 0; latch[0] = op                 # op first, errno 0: nothing fallible before
        owner = store._owner
        if owner is not None:
            olatch = owner._latch
            olatch[1] = 0; olatch[0] = op
            platch = owner.point_store._latch
            platch[1] = 0; platch[0] = op
        try:
            a = error.args                           # may allocate: guarded
            if a:
                v = a[0]
                if type(v) is int and -32768 <= v <= 65535:   # comparison allocates nothing
                    v = v & 0xffff
                    latch[1] = v
                    if owner is not None:
                        olatch[1] = v; platch[1] = v
        except BaseException:
            pass
    except BaseException:
        pass                                         # a broken owner never replaces the leaf exception
    finally:
        if trip is not None:
            trip(op, store._latch[1])                # does not return on the device
        _gc_enable()                                 # no-trip path only


# #146 P-R: a rewrite's publication attempt, marked by replace_json's on_publish
# hook immediately before the first manifest rename. From then on the manifest on
# flash may name the replacement files: they are never removed, and any error
# before the rewrite counts as committed latches op 7 (fence_leaf) and trips.
def _mark(flag):
    flag[0] = 1


class FlashPointStore:
    """Compact JSON-array segments selected by one atomic manifest."""
    def __init__(self, path, cache_size=POINT_CACHE_SIZE, reserve_check=None, autoload=True,
                 geometry_cache=True):
        self.path, self.manifest_path = path, path + ".segments.json"
        self.cache_size = max(1, int(cache_size))
        self.reserve_check = reserve_check
        self.offsets, self.max_order, self.valid_bytes = {}, 0, 0
        self.segment_lines = {}
        # Orders of legacy vertices per line that a scan skipped because their
        # coordinate cannot be converted (LegacyConversionError). The bytes
        # stay on flash; the tracker logs and counts them.
        self.legacy_skipped = {}
        self.generation, self.segments = 0, []
        # Schema of the manifest on flash; a lower one is relabelled before
        # the first marker-3 write so older firmware never scans those bytes.
        self._manifest_schema = POINT_STORE_SCHEMA
        self.strings, self._string_codes, self._strings_dirty = [], {}, False
        self._cache, self._cache_order = {}, []
        self._geometry, self._geometry_count = {}, 0
        self._geometry_generation = self.generation
        self._geometry_enabled = False
        if geometry_cache:
            try:
                array("q")
                self._geometry_enabled = True
            except (TypeError, ValueError, MemoryError):
                pass
        self._writer, self._pending_writes = None, 0
        self._writer_segment, self._writer_bytes = 0, 0
        # Write fence (#138 2a): [op, errno] of the leaf that failed, the tracker
        # owning this store and the production trip; preallocated, never replaced.
        self._latch, self._owner, self._trip = [0, 0], None, None
        # Called with the ms of every physical flush (the tracker's I/O maxima).
        # Its exceptions are counted, never raised: diagnostics must not change
        # a storage outcome (#41 review r2).
        self.flush_hook, self.flush_hook_errors = None, 0
        # Physical bytes of the named segments and of the manifest, kept without
        # I/O (#41 D7, D27). A scan whose size check failed leaves them uncertain.
        self.segment_bytes, self.manifest_bytes, self.bytes_uncertain = 0, 0, False
        # Set when the writer segment is shorter on flash than _writer_bytes:
        # RAM indexes records flash may not hold (#41 D32, R-46). A scan clears it.
        self.writer_uncertain = False
        # The writer segment's end of file is unknown (its size check failed at
        # the end of a scan): appends and removals are refused until a complete
        # measurement or a scan sets it (#41 review, R-48). Never guessed as 0.
        self.end_unknown = False
        # Sequential readers add read (open/seek/read of blocks) and decode (loads + _decode).
        self.profile_us={"encode":0,"ensure_writer":0,"write":0,"read":0,"decode":0}
        # RAM-only evidence from fully decoded flash, never from pending writes.
        # Its index is the state BEFORE mutable-tail remove events are applied.
        self._verified_prefix = None
        self._verification_expected = None
        self._verification_complete = False
        self.scan_profile = _scan_profile()
        # True only after a recovering load read the main manifest itself and
        # scanned every segment it names; remove_unreferenced requires it.
        self._loaded_from_manifest = self._main_manifest_loaded = False
        # rc21 Part M (#153): True only while generation, segments and strings are
        # those of a candidate the last _load_manifest accepted completely.
        self._manifest_accepted = False
        if autoload:
            self.load()

    def load(self):
        self._clear_geometry()
        self._loaded_from_manifest = False
        if self._load_manifest():
            self._scan_generation()
            self._loaded_from_manifest = self._main_manifest_loaded
        else:
            self._reject_unmanifested_data()

    async def load_async(self, verified_store=None):
        """Read all bytes; reuse decoded sealed-prefix evidence only if unchanged.

        A checkpoint probe is strict and read-only. Ordinary boot/export readers
        retain their existing torn-tail recovery behavior and start with no cache.
        """
        import uasyncio as asyncio
        if verified_store is self:
            raise ValueError("Verification requires an independent point store.")
        self._clear_geometry()
        self.scan_profile = profile = _scan_profile()
        expected = (verified_store._verification_state()
                    if verified_store is not None else None)
        self._verification_expected = None
        self._verification_complete = False
        self._loaded_from_manifest = False
        started = _ticks_us()
        loaded = self._load_manifest(recover=expected is None)
        profile["scan_manifest_us"] = _elapsed(started)
        if expected is not None:
            if (self._verification_state()[:4] != expected[:4] or
                    (not loaded and (expected[1] or self._manifest_exists()))):
                raise ValueError("Point-store manifest changed during verification.")
            self._verification_expected = expected
        if not loaded:
            self._reject_unmanifested_data()
        if loaded:
            prefix = (verified_store._verified_prefix if expected is not None else None)
            steps = self._scan_generation_steps(prefix, strict=expected is not None)
            try:
                while True:
                    started = _ticks_us()
                    done = False
                    try:
                        next(steps)
                    except StopIteration:
                        done = True
                    finally:
                        elapsed = _elapsed(started)
                        profile["scan_work_us_sum"] += elapsed
                        profile["scan_batch_last_us"] = elapsed
                        profile["scan_batch_max_us"] = max(profile["scan_batch_max_us"], elapsed)
                    if done:
                        profile["scan_postlude_us"] = elapsed
                        break
                    profile["scan_batches"] += 1
                    started = _ticks_us()
                    await asyncio.sleep_ms(1)
                    elapsed = _elapsed(started)
                    profile["scan_wait_us_sum"] += elapsed
                    profile["scan_wait_last_us"] = elapsed
                    profile["scan_wait_max_us"] = max(profile["scan_wait_max_us"], elapsed)
            finally:
                steps.close()
            if expected is not None:
                # Producers may enqueue during the scan; changing stored data
                # or its manifest requires a fresh probe before retiring journals.
                if (verified_store._verification_state() != expected or
                        self.max_order != expected[4] or self.valid_bytes != expected[5]):
                    raise ValueError("Point store changed during verification.")
            else:
                self._loaded_from_manifest = self._main_manifest_loaded
        self._verification_complete = expected is not None

    def _reject_unmanifested_data(self):
        # A removed private-format reader must not expose its bytes as a fresh
        # mutable store. Empty restore staging files remain harmless.
        try:
            size = os.stat(self.path)[6]
        except OSError as error:
            if error.args and error.args[0] == _ENOENT:
                return
            raise
        if size:
            raise ValueError("Unexpected unverified legacy point data.")

    def unlisted_data(self):
        """Whether point data exists that no accepted manifest names (rc21 Part M, #153).

        False when the last _load_manifest accepted a candidate completely (main or
        fallback): no file access. Otherwise True when a segment file of this store
        holds a byte. Without an accepted manifest and with every segment file absent
        or empty the store is a valid empty one: a fresh device, or a first segment
        created just before a reset (its manifest is published after the empty file)."""
        if self._manifest_accepted: return False
        for _name, path in self._own_segment_files():
            if os.stat(path)[6]: return True
        return False

    def _manifest_exists(self):
        try: os.stat(self.manifest_path); return True
        except OSError: return False

    def _verification_state(self):
        return (self.path, self.generation, tuple(self.segments), tuple(self.strings),
                self.max_order, self.valid_bytes)

    def accept_verification(self, probe):
        """Publish independent prefix evidence only after the checkpoint passes."""
        expected = probe._verification_expected
        if (expected is None or not probe._verification_complete or
                self._verification_state() != expected or
                probe._verification_state() != expected):
            raise ValueError("Point store changed before verification acceptance.")
        self._verified_prefix = probe._verified_prefix

    def checkpoint_counts_match(self, expected_counts, checkpoint_order):
        """checkpoint_counts_steps run to its end (tools and tests)."""
        return drive_steps(self.checkpoint_counts_steps(expected_counts, checkpoint_order))

    def checkpoint_counts_steps(self, expected_counts, checkpoint_order):
        """Explain a checkpoint deficit only through durable later removes.

        This read-only historical replay is needed only on the uncommon boot
        path after undo. A later append/order alone cannot excuse missing old
        points, and the ordinary checkpoint verification path pays no scan cost.
        It reads the whole store, so it yields STEP after at most four rows or
        4 KiB (#134 D1); every row is decoded in full as rc11 did, so a damaged
        measurement fails as before. Returns whether the deficit is explained.
        """
        counts = {key: 0 for key in expected_counts}
        historical, removed_after = None, set()
        last_order, valid_bytes = 0, 0
        budget = StepBudget()
        for number in self.segments:
            # Binary rows: len() is their UTF-8 size, for the budget and
            # valid_bytes alike. Each row is decoded strictly to the text the
            # text reader gave rc11, then parsed by the same call (#134 R-61).
            with open(self._segment_path(number), "rb") as source:
                for raw in source:
                    text = raw.decode("utf-8")
                    size = len(raw)
                    if budget.before(size): yield STEP
                    try:
                        value = self._decode(ujson.loads(text))
                    except LegacyConversionError as error:
                        # Counted like a stored vertex: the checkpoint saw it.
                        value = {"record": "vertex", "order": error.order,
                                 "line_id": error.line_id}
                    order, line_id = int(value["order"]), value["line_id"]
                    if (order <= last_order or not line_id or
                            value["record"] not in ("vertex", "remove")):
                        raise ValueError("Invalid point-store history.")
                    if historical is None and order > checkpoint_order:
                        historical = dict(counts)
                    if line_id in counts:
                        if value["record"] == "vertex":
                            counts[line_id] += 1
                        elif counts[line_id]:
                            counts[line_id] -= 1
                            if order > checkpoint_order:
                                removed_after.add(line_id)
                    last_order = order
                    valid_bytes += size
                    if budget.after(size): yield STEP
        if historical is None:
            historical = counts
        return (last_order == self.max_order and valid_bytes == self.valid_bytes and
            all(historical[key] == expected and key in removed_after and
                counts[key] == len(self.offsets.get(key, ())) +
                len(self.legacy_skipped.get(key, ()))
                for key, expected in expected_counts.items()))

    def _prefix_matches(self, prefix, generation=None, segments=None):
        """Whether prefix still describes this store, or the manifest generation
        and segments about to be published (#146 P-R: checked before publishing)."""
        if generation is None: generation = self.generation
        if segments is None: segments = self.segments
        return bool(prefix and prefix["path"] == self.path and
            prefix["generation"] == generation and
            len(prefix["segments"]) < len(segments) and
            tuple(segments[:len(prefix["segments"])]) == prefix["segments"] and
            tuple(self.strings[:len(prefix["strings"])]) == prefix["strings"])

    def _prefix_snapshot(self, digests):
        return {"path": self.path, "generation": self.generation,
            "segments": tuple(self.segments[:-1]), "strings": tuple(self.strings),
            "digests": tuple(digests), "max_order": self.max_order,
            "valid_bytes": self.valid_bytes,
            "offsets": {key: _copy_offsets(values) for key, values in self.offsets.items()},
            "segment_lines": {key: set(values) for key, values in self.segment_lines.items()},
            "legacy_skipped": {key: list(values) for key, values in self.legacy_skipped.items()}}

    def _verify_prefix_steps(self, prefix):
        for number, expected_bytes, expected_digest in prefix["digests"]:
            digest, size = hashlib.sha256(), 0
            with open(self._segment_path(number), "rb") as source:
                while True:
                    raw = source.read(SCAN_HASH_BYTES)
                    if not raw: break
                    digest.update(raw); size += len(raw)
                    self.scan_profile["scan_hash_bytes"] += len(raw)
                    yield None
            if size != expected_bytes or digest.digest() != expected_digest:
                raise ValueError("Verified sealed point segment changed.")
            self.scan_profile["scan_verified_sealed_segments"] += 1

    def _segment_path(self, number, generation=None):
        generation = self.generation if generation is None else generation
        return "%s.g%08x-%04d.pjs" % (self.path, generation, number)

    def _load_manifest(self, recover=True):
        self._manifest_accepted = False
        self._main_manifest_loaded = False
        unsupported_private = False
        candidates = ((self.manifest_path, self.manifest_path + ".tmp",
                       self.manifest_path + ".previous") if recover else (self.manifest_path,))
        for candidate in candidates:
            try:
                with open(candidate, "r") as source: raw = source.read()
                value = ujson.loads(raw)
                if value.get("kind") == "point_store" and value.get("schema") == 2:
                    unsupported_private = True
                    continue
                if (value.get("kind") != "point_store" or
                        value.get("schema") not in (3, POINT_STORE_SCHEMA)): continue
                generation = int(value["generation"])
                segments = [int(item) for item in value["segments"]]
                # An empty segment list is valid: an asset-only restore
                # activates a generation before its first line vertex.
                if not generation: continue
                for number in segments: os.stat(self._segment_path(number, generation))
                strings = value.get("strings") or []
                if not isinstance(strings, list): continue
                # rc21 Part M: whatever can still reject the candidate runs before the
                # first assignment (an entry that cannot be a key raises TypeError).
                strings = list(strings)
                codes = dict((item, index) for index, item in enumerate(strings))
                size = len(raw.encode("utf-8"))
                self.generation, self.segments = generation, segments
                self._manifest_schema = value.get("schema")
                self.strings, self._string_codes = strings, codes
                self._main_manifest_loaded = candidate == self.manifest_path
                self.manifest_bytes = size
            except OSError as error:
                if not error.args or error.args[0] != _ENOENT:
                    raise
                continue
            except (ValueError, TypeError, KeyError, AttributeError): continue
            if candidate != self.manifest_path:
                # Outside the candidate loop: a marker that cannot be written
                # must stop the load, not fall through to an older fallback.
                try: self._quarantine_unnamed(candidate)
                except OSError as error: raise needs_space(error)    # rc21 (R1)
                try: promote_file(candidate, self.manifest_path, os)
                except OSError: pass  # loaded; the next boot recovers it again
            self._manifest_accepted = True
            return True
        if unsupported_private:
            raise ValueError("Unsupported private point-store manifest schema 2.")
        return False

    @property
    def quarantine_path(self):
        return self.path + ".recovered.json"

    def _own_segment_files(self):
        """Yield (name, path) of every segment file of this store's prefix."""
        directory, prefix = ".", self.path + ".g"
        if "/" in prefix:
            directory, prefix = prefix.rsplit("/", 1)
        for name in os.listdir(directory or "/"):
            if not (name.startswith(prefix) and name.endswith(".pjs")): continue
            parts = name[len(prefix):-4].split("-")
            if len(parts) != 2 or len(parts[0]) != 8 or not parts[1].isdigit(): continue
            try: int(parts[0], 16)
            except ValueError: continue
            yield name, (name if directory == "." else directory + "/" + name)

    def _names(self, generation, segments):
        # Compared by file name: "./x" and "x" name the same file.
        return set(self._segment_path(int(number), generation).rsplit("/", 1)[-1]
                   for number in segments)

    def _read_quarantine(self):
        """Return (present, names): names is None for an unreadable marker."""
        try:
            with open(self.quarantine_path, "r") as source: raw = source.read()
        except OSError as error:
            # Only "not found" counts as absent; any other read error
            # protects like an unreadable marker.
            return not (error.args and error.args[0] == _ENOENT), None
        try:
            value = ujson.loads(raw)
            if value.get("kind") != "point_store_quarantine": return True, None
            names = set(value["files"])
            if any(type(name) is not str for name in names): return True, None
            return True, names
        except (ValueError, TypeError, KeyError, AttributeError):
            return True, None

    def _protected_names(self):
        """Names a fallback recovery protects, or None without a quarantine.

        An unreadable marker protects every file the active manifest does
        not name.
        """
        present, names = self._read_quarantine()
        if not present: return None
        if names is None:
            live = self._names(self.generation, self.segments)
            names = set(name for name, _path in self._own_segment_files() if name not in live)
        return names

    def _quarantine_unnamed(self, candidate):
        """Persist which files a fallback manifest leaves unnamed, before it is promoted.

        The fallback is older than the damaged main manifest, or a .tmp of a
        switch that may never have been meant to happen. The files it does
        not name can then be the only copy of newer data; once the fallback
        is the main manifest, nothing else would tell a later boot so. The
        marker is written before the rename and an error propagates, so no
        boot can sweep them without it.
        """
        live = self._names(self.generation, self.segments)
        present, names = self._read_quarantine()
        protected = set(names or ())
        protected.update(name for name, _path in self._own_segment_files() if name not in live)
        if not protected and not present: return
        with open(self.quarantine_path, "w") as target:
            target.write(ujson.dumps({"kind": "point_store_quarantine", "schema": 1,
                "source": candidate[len(self.manifest_path):],
                "files": sorted(protected)}))

    def quarantine(self):
        """Return {"files", "bytes"} still protected by a recovery, else None."""
        names = self._protected_names()
        if names is None: return None
        files = size = 0
        for name, path in self._own_segment_files():
            if name not in names: continue
            try: size += os.stat(path)[6]
            except OSError: continue
            files += 1
        return {"files": files, "bytes": size}

    def release_quarantine(self):
        """Explicit decision: the next boot sweep may delete the protected files."""
        try: os.remove(self.quarantine_path)
        except OSError: pass

    def _free_segment_number(self, generation, number):
        """Return number, or the next one whose file no recovery protects.

        _start_segment removes a file of the same name first; a protected
        one (a segment the damaged manifest had already added) must stay.
        """
        names = self._protected_names()
        while names and self._segment_path(number, generation).rsplit("/", 1)[-1] in names:
            number += 1
        return number

    def _next_generation(self, generation):
        """Return generation + 1, skipping a generation whose files are protected.

        Writing a protected generation would truncate the very files a
        recovery kept ("w" and _install_file replace them).
        """
        names = self._protected_names() or ()
        taken = set(name[len(self.path.rsplit("/", 1)[-1]) + 2:][:8] for name in names)
        for _ in range(len(taken) + 1):
            generation = ((generation + 1) & 0xffffffff) or 1
            if "%08x" % generation not in taken: break
        return generation

    def _activate_manifest(self, generation, segments, on_publish=None):
        # #146 P-R (P1): everything that can raise is prepared before the
        # publication; after replace_json only prepared values are stored, so
        # nothing between a published manifest and the adopted RAM state fails.
        new_segments = list(segments)
        encoded = ujson.dumps({"kind":"point_store","schema":POINT_STORE_SCHEMA,
                               "generation":generation,"segments":new_segments,
                               "strings":self.strings})
        manifest_bytes = len(encoded.encode("utf-8"))
        keep_prefix = self._prefix_matches(self._verified_prefix, generation, new_segments)
        def write(path):
            with open(path, "w") as target:
                target.write(encoded)
        def valid(path):
            with open(path, "r") as source: check = ujson.loads(source.read())
            return check.get("generation") == generation
        step = time.ticks_ms()
        try:
            replace_json(self.manifest_path, write, valid, fs=os, on_publish=on_publish)
        except Exception:
            self.bytes_uncertain = True
            raise
        finally:
            note_storage_step("point_manifest", step)
        self.manifest_bytes = manifest_bytes
        self.generation, self.segments = generation, new_segments
        self._manifest_schema = POINT_STORE_SCHEMA
        self._strings_dirty = False
        if not keep_prefix:
            self._verified_prefix = None

    def _decode(self, value, include_measurement=True):
        if isinstance(value, list) and value and value[0] in (_LEGACY_MARKER, _EXACT_MARKER):
            if len(value) == 5:
                measurement = (self._expand_dynamic(_expand(value[4]))
                               if include_measurement else None)
                if value[0] == _EXACT_MARKER:
                    return {"record":"vertex","order":int(value[1]),"line_id":value[2],
                            "coordinate":_exact(value[3]),"measurement":measurement}
                return _legacy_vertex(value[1], value[2], value[3], measurement)
            if len(value) == 3:
                return {"record":"remove","order":int(value[1]),"line_id":value[2]}
        raise ValueError("Unknown point-store record.")

    def _intern(self, value):
        if value is None:return value
        code=self._string_codes.get(value)
        if code is None:
            code=len(self.strings);self.strings.append(value)
            self._string_codes[value]=code;self._strings_dirty=True
        return {"@":code}

    def _expand_dynamic(self, measurement):
        for key in _INTERNED_KEYS:
            marker=measurement.get(key)
            if isinstance(marker,dict) and len(marker)==1 and "@" in marker:
                code=marker["@"]
                if not isinstance(code,int) or not 0<=code<len(self.strings):
                    raise ValueError("Invalid point-store string reference.")
                measurement[key]=self.strings[code]
        return measurement

    def _encode(self, value):
        if value["record"] == "vertex":
            # Marker 3 always means e8/mm integers. An unconverted legacy
            # float must fail here instead of being stored as exact.
            coordinate=_exact(value["coordinate"])
            measurement=dict(value["measurement"])
            for key in _INTERNED_KEYS:
                if isinstance(measurement.get(key),str):
                    measurement[key]=self._intern(measurement[key])
            return [_EXACT_MARKER,value["order"],value["line_id"],coordinate,
                    _compact(measurement)]
        return [_EXACT_MARKER,value["order"],value["line_id"]]

    def _scan_file_steps(self, path, number, strict=False):
        offset = 0
        records = 0
        digest = hashlib.sha256()
        clean = True
        with open(path, "r") as source:
            while True:
                raw = source.readline()
                if not raw: break
                encoded = raw.encode("utf-8")
                following = offset + len(encoded)
                try:
                    try:
                        value = self._decode(ujson.loads(raw))
                    except LegacyConversionError as error:
                        # Only this vertex is unusable: keep its bytes, skip it
                        # from the index and go on. The same rule applies in a
                        # strict scan, because the store it verifies skipped it
                        # too. A later tombstone of the line pops the last kept
                        # vertex, which may not be the one the undo meant.
                        value = {"record": "skipped", "order": error.order,
                                 "line_id": error.line_id}
                    order = int(value["order"])
                    line_id = value["line_id"]
                    if order <= self.max_order or not line_id:
                        raise ValueError("Invalid point-store record order or line.")
                    # Tombstone-only segments still belong to their line. A
                    # later rewrite must not drop its removes and revive points.
                    lines = self.segment_lines.get(number)
                    if lines is None:
                        lines = set(); self.segment_lines[number] = lines
                    lines.add(line_id)
                    if value["record"] == "vertex":
                        points = self.offsets.get(line_id)
                        if points is None:
                            points = _offsets(); self.offsets[line_id] = points
                        locator = (number << _OFFSET_BITS) | offset
                        points.append(locator)
                        if not strict:
                            self._remember_geometry(line_id, locator, value["coordinate"])
                    elif value["record"] == "skipped":
                        self.legacy_skipped.setdefault(line_id, []).append(order)
                    else:
                        points = self.offsets.get(line_id)
                        if points: _drop_last(points)
                    self.max_order, offset = order, following
                    records += 1
                    self.scan_profile["scan_decoded_records"] += 1
                    digest.update(encoded)
                except (ValueError, TypeError, KeyError, AttributeError, IndexError):
                    if strict:
                        raise ValueError("Point-store validation failed; data unchanged.")
                    clean = False
                    break
                if records % SCAN_BATCH_RECORDS == 0:
                    yield offset
        physical = offset
        try:
            physical = os.stat(path)[6]
            if physical != offset:
                if strict:
                    raise ValueError("Point-store length changed during verification.")
                clean = False
                with open(path, "r+b") as target: target.truncate(offset)
                physical = offset
        except AttributeError:
            # MicroPython files have no truncate(): the tail stays on flash and
            # in segment_bytes (#41 D27; its recovery is issue #132).
            pass
        except OSError:
            if strict:
                raise ValueError("Point-store file unavailable during verification.")
            self.bytes_uncertain = True
        self._last_scan_digest, self._last_scan_clean = digest.digest(), clean
        self._last_scan_physical = physical
        yield offset

    def _scan_generation(self):
        for _ in self._scan_generation_steps():
            pass

    def _scan_generation_steps(self, prefix=None, strict=False):
        self.offsets, self.max_order, self.valid_bytes, self.segment_lines = {}, 0, 0, {}
        self.segment_bytes, self.bytes_uncertain, self.writer_uncertain = 0, False, False
        self.end_unknown = False
        self.legacy_skipped = {}
        self._clear_geometry()
        self._verified_prefix = None
        start, digests, clean = 0, [], True
        if self._prefix_matches(prefix):
            verification = self._verify_prefix_steps(prefix)
            try:
                for _ in verification:
                    yield None
            finally:
                verification.close()
            self.offsets = {key: _copy_offsets(values) for key, values in prefix["offsets"].items()}
            self.segment_lines = {key: set(values) for key, values in prefix["segment_lines"].items()}
            self.legacy_skipped = {key: list(values) for key, values in prefix["legacy_skipped"].items()}
            self.max_order, self.valid_bytes = prefix["max_order"], prefix["valid_bytes"]
            # A verified sealed prefix was scanned clean: logical equals physical.
            self.segment_bytes = prefix["valid_bytes"]
            start, digests = len(prefix["segments"]), list(prefix["digests"])
            self._verified_prefix = prefix
            yield None
        for index in range(start, len(self.segments)):
            number = self.segments[index]
            offset = 0
            scan = self._scan_file_steps(self._segment_path(number), number, strict)
            try:
                for offset in scan:
                    yield None
            finally:
                scan.close()
            self.valid_bytes += offset
            self.segment_bytes += self._last_scan_physical
            clean = clean and self._last_scan_clean
            if index < len(self.segments) - 1:
                digests.append((number, offset, self._last_scan_digest))
                if clean and index == len(self.segments) - 2:
                    self._verified_prefix = self._prefix_snapshot(digests)
                    yield None
        if not self.segments:
            # _ensure_writer registers segment 1 before the first record.
            self._writer_segment, self._writer_bytes = 0, 0
            return
        self._writer_segment = self.segments[-1]
        try: self._writer_bytes = os.stat(self._segment_path(self._writer_segment))[6]
        except OSError:
            if strict:
                raise ValueError("Point-store file unavailable during verification.")
            # Never guess the end: 0 would let new records reuse locators.
            self._writer_bytes, self.end_unknown, self.bytes_uncertain = 0, True, True


    def sequences(self,line_id):
        self.offsets.setdefault(line_id,_offsets())
        return FlashSequence(self,line_id,"coordinate"),FlashSequence(self,line_id,"measurement")

    def _start_segment(self,generation,number):
        """Create segment ``number`` empty on flash, then name it in the manifest.

        A file of the same name can survive on flash when power fails before
        cleanup (restored generations restart at old + 1, a clock-derived
        generation repeats after an unsynced boot). Appending behind its
        records would hide the new vertices or revive the old ones on the next
        scan. LittleFS commits an "w" truncation of an open file only at its
        sync or close, so the old file is removed and the new one created and
        flushed before the manifest switch; a power cut can then never leave
        the manifest naming the stale bytes. If the switch fails, the empty
        file stays unnamed and the writer state is unchanged, so the next
        append retries the same step.
        """
        path=self._segment_path(number,generation)
        step=time.ticks_ms()
        try:
            try:os.remove(path)
            except OSError:pass
            writer=open(path,"w")
            try:writer.flush()
            except BaseException:
                writer.close();raise
        finally:note_storage_step("point_segment_create",step)
        try:
            self._activate_manifest(generation,self.segments+[number])
        except BaseException:
            writer.close();raise
        self._writer,self._writer_segment,self._writer_bytes=writer,number,0

    def _ensure_writer(self,size,line_id):
        if not self.segments:
            # A fresh store (generation 0) or an asset-only restore, whose
            # manifest names a generation but no segment: register segment 1
            # before the first record, never append to an unnamed file.
            self.close()
            generation=self.generation or max(1,int(time.time())&0xffffffff)
            self._start_segment(generation,self._free_segment_number(generation,1))
        current_lines=self.segment_lines.get(self._writer_segment,set())
        if self._writer_bytes and (self._writer_bytes+size>POINT_SEGMENT_BYTES or
                (current_lines and line_id not in current_lines)):
            if self.reserve_check is not None and not self.reserve_check():
                raise OSError("Point-store rotation would violate the flash reserve.")
            self.close()
            self._start_segment(self.generation,
                                self._free_segment_number(self.generation,max(self.segments)+1))
        if self._manifest_schema < POINT_STORE_SCHEMA:
            # Schema <= 3 firmware truncates marker-3 records it cannot decode,
            # and vertices are not journaled. Relabel before the first write.
            self._activate_manifest(self.generation,self.segments)
        if self._writer is None:
            step=time.ticks_ms()
            try:self._writer=open(self._segment_path(self._writer_segment),"a")
            finally:note_storage_step("point_writer_open",step)

    def _refuse_latched(self):
        if self._latch[0]:
            raise OSError(_FENCED)

    def _refuse_unknown_end(self):
        if self.end_unknown:
            raise OSError("Point-store end unknown; write refused.")

    def append(self,order,line_id,coordinate,measurement):
        self._refuse_latched()
        order=int(order)
        if order<=self.max_order:return False
        self._refuse_unknown_end()
        value={"record":"vertex","order":order,"line_id":line_id,
               "coordinate":coordinate,"measurement":measurement}
        phase=_ticks_us();raw=ujson.dumps(self._encode(value))+"\n";size=len(raw.encode("utf-8"))
        self.profile_us["encode"]+=_elapsed(phase)
        if self._strings_dirty and self.generation:
            self._activate_manifest(self.generation,self.segments)
        phase=_ticks_us();self._ensure_writer(size,line_id);self.profile_us["ensure_writer"]+=_elapsed(phase)
        locator=(self._writer_segment<<_OFFSET_BITS)|self._writer_bytes
        phase=_ticks_us();step=time.ticks_ms()
        try:self._writer.write(raw)
        except Exception as error:
            _gc_disable(); fence_leaf(self, 1, error); raise
        finally:note_storage_step("point_write",step)
        self.profile_us["write"]+=_elapsed(phase)
        self._writer_bytes+=size;self.valid_bytes+=size;self.segment_bytes+=size
        self.offsets.setdefault(line_id,_offsets()).append(locator);self.max_order=order
        self.segment_lines.setdefault(self._writer_segment,set()).add(line_id)
        self._pending_writes+=1;self._remember(locator,value)
        self._remember_geometry(line_id, locator, coordinate)
        if self._pending_writes>=POINT_WRITE_BATCH:self.sync()
        return True

    def remove_last(self,order,line_id):
        self._refuse_latched()
        order=int(order)
        if order<=self.max_order:return False
        self._refuse_unknown_end()
        value={"record":"remove","order":order,"line_id":line_id}
        raw=ujson.dumps(self._encode(value))+"\n";size=len(raw.encode("utf-8"));self._ensure_writer(size,line_id)
        step=time.ticks_ms()
        try:self._writer.write(raw)
        except Exception as error:
            _gc_disable(); fence_leaf(self, 1, error); raise
        finally:note_storage_step("point_write",step)
        self._writer_bytes+=size;self.valid_bytes+=size;self.segment_bytes+=size;self._pending_writes+=1
        self.segment_lines.setdefault(self._writer_segment,set()).add(line_id)
        points=self.offsets.get(line_id)
        if points:
            removed=_drop_last(points);self._cache.pop(removed,None)
            try:self._cache_order.remove(removed)
            except ValueError:pass
        self.max_order=order;self.sync();return True

    def sync(self):
        """Flush pending records: the one storage leaf of every point flush (#41 D21)."""
        if self._writer is not None and self._pending_writes:
            self._refuse_latched()
            step=time.ticks_ms()
            try:self._writer.flush()
            except Exception as error:
                _gc_disable(); fence_leaf(self, 2, error); raise
            else:self._pending_writes=0
            finally:
                elapsed=note_storage_step("point_flush",step)
                if self.flush_hook is not None:
                    try:self.flush_hook(elapsed)
                    except Exception:self.flush_hook_errors+=1
    def close(self):
        if self._writer is not None:
            # A latched writer stays referenced and unclosed until the reset.
            if self._latch[0]:return
            self.sync()
            try:self._writer.close()
            except Exception as error:
                _gc_disable(); fence_leaf(self, 3, error); raise
            self._writer=None
    def __del__(self):
        try:self.close()
        except Exception:pass

    def _clear_geometry(self):
        self._geometry, self._geometry_count = {}, 0
        self._geometry_generation = self.generation

    def _remember_geometry(self, line_id, locator, coordinate):
        """Optional immutable locator evidence; never retain measurements.

        Undo keeps historical entries valid for snapshots already streaming.
        Full indexes simply fall back to flash. Failure to allocate an optional
        cache cannot turn an already-written vertex into a failed append.
        """
        if not self._geometry_enabled:
            return
        if self._geometry_generation != self.generation:
            self._clear_geometry()
        if self._geometry_count >= MAP_GEOMETRY_VERTICES:
            return
        entry = self._geometry.get(line_id)
        if entry is None and len(self._geometry) >= MAP_GEOMETRY_LINES:
            return
        try:
            if entry is None:
                entry = (_offsets(), array("q"))
                self._geometry[line_id] = entry
            locators, values = entry
            # Segments and append offsets are monotonically increasing. A
            # repeated read must not duplicate entries or change old evidence.
            if locators and locator <= locators[-1]:
                return
            values.extend(coordinate)
            locators.append(locator)
            self._geometry_count += 1
        except Exception:
            self._clear_geometry()
            self._geometry_enabled = False

    def iter_map_coordinates(self, line_id, start=0, stop=None, step=1):
        """Exact sampled coordinates from bounded RAM evidence or flash.

        Capture locators and cache positions before yielding. Appends cannot
        change existing evidence; undo and maintenance retain snapshot behavior.
        Only cache misses open a flash reader, still gathered sequentially.
        """
        values = self.offsets.get(line_id, ())
        stop = len(values) if stop is None else min(len(values), max(0, int(stop)))
        step = int(step)
        if step < 1:
            raise ValueError("Point stride must be positive.")
        locators = _copy_offsets(values[index] for index in range(max(0, int(start)), stop, step))
        entry = (self._geometry.get(line_id)
                 if self._geometry_generation == self.generation else None)
        if not entry:
            return self._map_coordinate_steps(line_id, None, None, locators)
        try:
            indexes, missing = _offsets(), _offsets()
            for locator in locators:
                low, high = 0, len(entry[0])
                while low < high:
                    middle = (low + high) // 2
                    if entry[0][middle] < locator:
                        low = middle + 1
                    else:
                        high = middle
                if low < len(entry[0]) and entry[0][low] == locator:
                    indexes.append(low)
                else:
                    indexes.append(0xffffffff)
                    missing.append(locator)
        except MemoryError:
            # The copied locators are sufficient for the original flash path.
            # Optional lookup arrays must not make an otherwise readable map fail.
            indexes = missing = None
            return self._map_coordinate_steps(line_id, None, None, locators)
        return self._map_coordinate_steps(line_id, entry, indexes, missing)

    def _map_coordinate_steps(self, line_id, entry, indexes, missing):
        rows = self._iter_line_locators(line_id, missing, False) if missing else None
        try:
            if indexes is None:
                if rows is not None:
                    for row in rows:
                        yield row["coordinate"]
                return
            for index in indexes:
                if index == 0xffffffff:
                    yield next(rows)["coordinate"]
                else:
                    values, at = entry[1], index * 3
                    yield [values[at], values[at + 1], values[at + 2]]
        finally:
            if rows is not None:
                rows.close()

    def iter_line(self, line_id, start=0, stop=None, step=1, include_measurement=True):
        """Read surviving indexed vertices sequentially, including after undo.

        The offset index, not physical record order, selects live points. Skip
        interleaved lines and tombstoned vertices without reopening each row.
        Maps can skip measurement expansion; boot and detail readers retain it.
        """
        values = self.offsets.get(line_id, ())
        start = max(0, int(start))
        stop = len(values) if stop is None else min(len(values), max(0, int(stop)))
        step = int(step)
        if step < 1:
            raise ValueError("Point stride must be positive.")
        # Capture only the requested locators; later appends/undo must not move
        # the population under an HTTP response that has already started.
        locators = _copy_offsets(values[index] for index in range(start, stop, step))
        return self._iter_line_locators(line_id, locators, include_measurement)

    def line_locators(self, line_id, stop):
        """A copy of the line's first stop locators: a snapshot for later passes.

        The bytes they name stay valid: segments are append-only, rotation only
        adds segments and a rewrite waits for readers.
        """
        values = self.offsets.get(line_id, ())
        return _copy_offsets(values[index] for index in range(min(int(stop), len(values))))

    def iter_locators(self, line_id, locators, include_measurement=True):
        """Read the vertices of a locator snapshot sequentially, in its order."""
        rows = self._iter_line_locators(line_id, locators, include_measurement)
        try:
            for value in rows:
                yield value
        finally:
            rows.close()

    def _iter_line_locators(self, line_id, locators, include_measurement):
        self.sync()
        profile = self.profile_us
        source, current_number, position = None, None, 0
        buffer, buffer_at = b"", 0
        try:
            for locator in locators:
                number, offset = locator >> _OFFSET_BITS, locator & _OFFSET_MASK
                if number != current_number:
                    if source: source.close()
                    phase = _ticks_us()
                    source = open(self._segment_path(number), "rb")
                    profile["read"] += _elapsed(phase)
                    current_number, position = number, 0
                    buffer, buffer_at = b"", 0
                if offset < position:
                    raise ValueError("Unordered point locator.")
                if not buffer or offset >= buffer_at + len(buffer):
                    ahead = offset - (buffer_at + len(buffer))
                    if ahead > POINT_READ_FORWARD_BYTES:
                        phase = _ticks_us()
                        source.seek(offset)
                        profile["read"] += _elapsed(phase)
                        buffer, buffer_at = b"", offset
                    else:
                        # The file cursor is at the end of buffer. Discard whole
                        # blocks before the selected row, without parsing them.
                        # Never retain the skipped population in RAM.
                        while not buffer or offset >= buffer_at + len(buffer):
                            buffer_at += len(buffer)
                            phase = _ticks_us()
                            buffer = source.read(POINT_READ_BLOCK_BYTES)
                            profile["read"] += _elapsed(phase)
                            if not buffer:
                                raise ValueError("Point locator beyond segment end.")
                start = offset - buffer_at
                while True:
                    end = buffer.find(b"\n", start)
                    if end >= 0:
                        raw = buffer[start:end + 1]
                        break
                    if start:
                        buffer, buffer_at, start = buffer[start:], offset, 0
                    phase = _ticks_us()
                    block = source.read(POINT_READ_BLOCK_BYTES)
                    profile["read"] += _elapsed(phase)
                    if not block:
                        raw = buffer[start:]
                        if not raw:
                            raise ValueError("Point locator beyond segment end.")
                        break
                    buffer += block
                position = offset + len(raw)
                phase = _ticks_us()
                value = self._decode(ujson.loads(raw), include_measurement)
                profile["decode"] += _elapsed(phase)
                if value["record"] != "vertex" or (line_id is not None and value["line_id"] != line_id):
                    raise ValueError("Point locator does not match line.")
                yield value
        finally:
            if source: source.close()

    def read(self,locator):
        if locator in self._cache:
            value=self._cache[locator]
            try:self._cache_order.remove(locator)
            except ValueError:pass
            self._cache_order.append(locator);return value
        self.sync();number,offset=locator>>_OFFSET_BITS,locator&_OFFSET_MASK
        with open(self._segment_path(number),"r") as source:
            source.seek(offset);value=self._decode(ujson.loads(source.readline()))
        if value["record"]!="vertex":raise ValueError("Point locator is not a vertex.")
        self._remember(locator,value);return value

    def _remember(self,locator,value):
        self._cache[locator]=value
        try:self._cache_order.remove(locator)
        except ValueError:pass
        self._cache_order.append(locator)
        while len(self._cache_order)>self.cache_size:self._cache.pop(self._cache_order.pop(0),None)

    def storage_bytes(self):
        """Physical bytes of the named segments and the manifest, without I/O (#41 D7)."""
        return self.segment_bytes+self.manifest_bytes

    def measured_storage_bytes(self):
        """(segment bytes, manifest bytes, writer segment bytes) by stat; None if incomplete.

        Complete only if every named segment and, for a generation, the manifest
        stat (#41 D28). The caller syncs the writer first."""
        segments=writer=0
        try:
            for number in self.segments:
                writer=os.stat(self._segment_path(number))[6];segments+=writer
            manifest=os.stat(self.manifest_path)[6] if self.generation else 0
        except OSError:
            return None
        return segments,manifest,writer
    def sidecar_paths(self):return [self._segment_path(n) for n in self.segments]

    def _manifest_segment_names(self, path):
        """Return the segment file names a readable manifest names, else None."""
        try:
            with open(path, "r") as source: value = ujson.loads(source.read())
            if value.get("kind") != "point_store": return None
            generation = int(value["generation"])
            return set(self._segment_path(int(number), generation)
                       for number in value["segments"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    # test helper
    # Boot uses remove_unreferenced_steps; both share the lifecycle contract below.
    def remove_unreferenced(self):
        """Delete this store's segment files that no manifest names.

        A power cut, an aborted rewrite or an interrupted cleanup can leave
        whole segment files behind that nothing reads any more; they only
        cost flash. Callable only after a boot load read the main manifest
        itself and scanned every segment it names: a missing or invalid
        manifest, or one recovered from .tmp or .previous, deletes nothing,
        because the files may then be the only copy of the newer data. That
        recovery records the files it left unnamed in quarantine_path, and
        every later sweep keeps them until release_quarantine() (or until
        they are gone); an unreadable marker keeps everything. Files named
        by .previous are kept. Never call it while another instance writes
        the same prefix: a new segment exists before its manifest names it.
        Returns (files, bytes) removed.
        """
        result = [0, 0]
        for _ in self.remove_unreferenced_steps(result): pass
        return result[0], result[1]

    def remove_unreferenced_steps(self, result):
        """remove_unreferenced, yielding after each file; adds to result [files, bytes]."""
        if not self._loaded_from_manifest:
            return
        present, protected = self._read_quarantine()
        if present and protected is None:
            return
        keep = self._names(self.generation, self.segments)
        previous = self._manifest_segment_names(self.manifest_path + ".previous")
        if previous: keep |= set(path.rsplit("/", 1)[-1] for path in previous)
        if protected: keep |= protected
        try:
            names = list(self._own_segment_files())
        except OSError:
            return
        remaining = 0
        for name, path in names:
            if name in keep:
                remaining += bool(protected and name in protected)
                continue
            try:
                length = os.stat(path)[6]
                os.remove(path)
            except OSError:
                continue
            result[0] += 1; result[1] += length
            yield None
        if present and not remaining:
            # Every protected file was removed by hand: nothing left to decide.
            self.release_quarantine()
        elif not present:
            # A reset between writing .tmp and the switch leaves a .tmp of a
            # state that never became active; as a later fallback it would
            # revive it. The main manifest rules, so it goes, unless a
            # quarantine keeps it as evidence for a manual recovery.
            temporary = self.manifest_path + ".tmp"
            try:
                length = os.stat(temporary)[6]
                os.remove(temporary)
            except OSError:
                return
            result[0] += 1; result[1] += length
            yield None
    def rewrite_needs_size(self):
        """Whether rewrite_temporary_bytes depends on storage_bytes() (#41 D10)."""
        return not (self.segments and all(len(self.segment_lines.get(n,set()))<=1 for n in self.segments))

    def rewrite_temporary_bytes(self,active_line_ids):
        if not self.rewrite_needs_size():
            return 4096
        return (self.storage_bytes()*5)//4+4096

    def rewrite(self,active_line_ids):
        self.close();wanted=set(active_line_ids)
        # Normal V15 segments never mix lines. Archiving can therefore switch
        # the manifest first and release complete inactive segments without a
        # second full-store generation.
        if self.segments and all(len(self.segment_lines.get(n,set())) <= 1 for n in self.segments):
            kept=[n for n in self.segments if self.segment_lines.get(n,set()) <= wanted and
                  self.segment_lines.get(n,set())]
            dropped=[n for n in self.segments if n not in kept]
            # A normal checkpoint does not change the active line set. Avoid
            # rewriting the manifest and rescanning every point in that common case.
            if not dropped and kept == self.segments:
                return
            if kept:
                attempt=[0]
                try:
                    self._activate_manifest(self.generation,kept,on_publish=lambda:_mark(attempt))
                    self._scan_generation()
                    self.close_cache()
                except Exception as error:
                    if attempt[0]:
                        # Maybe published: the dropped segments stay; latch, trip.
                        _gc_disable(); fence_leaf(self, 7, error); raise
                    raise
                for number in dropped:
                    try:os.remove(self._segment_path(number))
                    except OSError:pass
                return
        retained=[]
        for line_id,values in self.offsets.items():
            if line_id in wanted:retained.extend(values)
        retained.sort();old_generation,old_segments=self.generation,list(self.segments)
        generation=self._next_generation(old_generation);number,size,target=1,0,None;new=[]
        attempt=[0]
        try:
            for locator in retained:
                raw=ujson.dumps(self._encode(self.read(locator)))+"\n";encoded=len(raw.encode("utf-8"))
                if target is None or size+encoded>POINT_SEGMENT_BYTES:
                    if target:target.close()
                    new.append(number);size=0;target=open(self._segment_path(number,generation),"w");number+=1
                target.write(raw);size+=encoded
            if target:target.close();target=None
            if not new:
                new=[1]
                with open(self._segment_path(1,generation),"w"):pass
            self.generation,self.segments=generation,new
            self._scan_generation()
            if sum(len(v)for v in self.offsets.values())!=len(retained):
                raise ValueError("Rewritten point generation failed validation.")
            self._activate_manifest(generation,new,on_publish=lambda:_mark(attempt));self.close_cache()
            for old in old_segments:
                try:os.remove(self._segment_path(old,old_generation))
                except OSError:pass
        except Exception as error:
            if attempt[0]:
                # Maybe published: no rescan of the old generation, both stay; latch, trip.
                _gc_disable(); fence_leaf(self, 7, error); raise
            if target:target.close()
            self.generation,self.segments=old_generation,old_segments;self._scan_generation()
            for item in new:
                try:os.remove(self._segment_path(item,generation))
                except OSError:pass
            raise

    def adopt_additive(self, staged, generation, segments, mapping):
        """Adopt an already published extension without scanning old point files."""
        self.close()
        numbers = {source: target for source, target, _digest in mapping}
        touched = set(staged.offsets)
        for lines in staged.segment_lines.values(): touched.update(lines)
        for line_id in touched:
            offsets = staged.offsets.get(line_id, ())
            relocated = _offsets()
            for locator in offsets:
                relocated.append((numbers[locator >> _OFFSET_BITS] << _OFFSET_BITS) |
                                 (locator & _OFFSET_MASK))
            self.offsets[line_id] = relocated
            self.legacy_skipped.pop(line_id, None)
        for source, lines in staged.segment_lines.items():
            self.segment_lines[numbers[source]] = set(lines)
        self.generation, self.segments = generation, list(segments)
        self.strings = list(staged.strings)
        self._string_codes = dict((value, index) for index, value in enumerate(self.strings))
        self._strings_dirty = False
        self.max_order = max(self.max_order, staged.max_order)
        self.valid_bytes += staged.valid_bytes
        # Installed copies of the staged segments; the tracker measures next.
        self.segment_bytes += staged.segment_bytes
        self.writer_uncertain = self.end_unknown = False
        self._writer_segment = segments[-1] if segments else 0
        self._writer_bytes = os.stat(self._segment_path(self._writer_segment))[6] if segments else 0
        self._verified_prefix = None
        self._clear_geometry()
        self.close_cache()

    def _adopt_index(self, probe):
        self.offsets, self.max_order = probe.offsets, probe.max_order
        self._geometry, self._geometry_count = probe._geometry, probe._geometry_count
        self._geometry_generation = probe._geometry_generation
        self.valid_bytes, self.segment_lines = probe.valid_bytes, probe.segment_lines
        self.segment_bytes, self.bytes_uncertain = probe.segment_bytes, probe.bytes_uncertain
        self.writer_uncertain, self.end_unknown = probe.writer_uncertain, probe.end_unknown
        self._writer_segment, self._writer_bytes = probe._writer_segment, probe._writer_bytes
        self.close_cache()
        self._verified_prefix = None

    async def rewrite_async(self, active_line_ids, unchanged=None):
        """Verify the replacement cooperatively before publishing its manifest."""
        import uasyncio as asyncio
        self.close()
        wanted = set(active_line_ids)
        old_generation, old_segments = self.generation, list(self.segments)
        separate = self.segments and all(len(self.segment_lines.get(n, ())) <= 1
                                         for n in self.segments)
        kept = ([n for n in self.segments if self.segment_lines.get(n, set()) and
                 self.segment_lines[n] <= wanted] if separate else [])
        if separate and kept == self.segments:
            return
        probe = FlashPointStore(self.path, autoload=False)
        probe.strings = list(self.strings)
        probe._string_codes = dict(self._string_codes)
        new_generation = old_generation if kept else self._next_generation(old_generation)
        probe.generation = new_generation
        created, target, rows, scan = [], None, None, None
        committed = False
        attempt = [0]
        async def service():
            await asyncio.sleep_ms(1)
            if unchanged: unchanged()
        try:
            if kept:
                probe.segments = kept
            else:
                retained = []
                for line_id, values in self.offsets.items():
                    if line_id in wanted: retained.extend(values)
                retained.sort()
                rows = self._iter_line_locators(None, retained, True)
                number, size = 0, 0
                for index, value in enumerate(rows):
                    raw = ujson.dumps(probe._encode(value)) + "\n"
                    encoded = len(raw.encode("utf-8"))
                    if target is None or size + encoded > POINT_SEGMENT_BYTES:
                        if target:
                            step = time.ticks_ms()
                            try: target.close()
                            finally: note_storage_step("point_rewrite_close", step)
                        number += 1; size = 0; created.append(number)
                        step = time.ticks_ms()
                        try: target = open(probe._segment_path(number), "w")
                        finally: note_storage_step("point_rewrite_open", step)
                    target.write(raw); size += encoded
                    if index % SCAN_BATCH_RECORDS == SCAN_BATCH_RECORDS - 1:
                        await service()
                if target:
                    step = time.ticks_ms()
                    try: target.close(); target = None
                    finally: note_storage_step("point_rewrite_close", step)
                if not created:
                    created.append(1)
                    step = time.ticks_ms()
                    try:
                        with open(probe._segment_path(1), "w"): pass
                    finally: note_storage_step("point_rewrite_open", step)
                probe.segments = created
            await service()
            scan = probe._scan_generation_steps(strict=True)
            for _ in scan:
                await service()
            expected = sum(len(v) for key, v in self.offsets.items() if key in wanted)
            if sum(len(v) for v in probe.offsets.values()) != expected:
                raise ValueError("Rewritten point generation failed validation.")
            if unchanged: unchanged()
            # Re-encoding may intern strings (a literal legacy station_id, a
            # frame or mount). They must be committed with the new generation.
            old_strings, old_codes = self.strings, self._string_codes
            if probe.strings[:len(old_strings)] != old_strings:
                raise ValueError("Point-store strings changed during rewrite.")
            self.strings, self._string_codes = probe.strings, probe._string_codes
            try:
                self._activate_manifest(probe.generation, probe.segments,
                                        on_publish=lambda: _mark(attempt))
                self._adopt_index(probe)
            except Exception as error:
                if attempt[0]:
                    # Published or maybe published: keep every file, latch, trip.
                    _gc_disable(); fence_leaf(self, 7, error); raise
                self.strings, self._string_codes = old_strings, old_codes
                raise
            committed = True
            for number in old_segments:
                if old_generation == new_generation and number in kept: continue
                # Re-checked before each unlink: while this loop yielded, a
                # capture may have rotated into a recreated segment of this
                # number, which the current manifest names (#41 R-53).
                if self.generation == old_generation and number in self.segments: continue
                step = time.ticks_ms()
                try: os.remove(self._segment_path(number, old_generation))
                except OSError: pass
                note_storage_step("point_remove", step)
                await asyncio.sleep_ms(1)
        finally:
            if rows is not None: rows.close()
            if scan is not None: scan.close()
            if target: target.close()
            if not committed and not attempt[0]:
                for number in created:
                    try: os.remove(probe._segment_path(number))
                    except OSError: pass

    # test helper
    def remove_all(self):
        """Remove this store and its current generation, closing the store first."""
        self.close()
        self._clear_geometry()
        self._verified_prefix = None
        self.segment_bytes=self.manifest_bytes=0
        for path in self.sidecar_paths()+[self.manifest_path,self.manifest_path+".tmp",
                self.manifest_path+".previous",self.path]:
            try:os.remove(path)
            except OSError:pass
    def close_cache(self):self._cache.clear();self._cache_order[:]=[]
