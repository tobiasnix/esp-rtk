# SPDX-License-Identifier: AGPL-3.0-only
"""The event journal, index and checkpoint: append, load, replay and compaction."""
import os
import time
import ujson
from fsutil import (_ENOENT, STEP as _STEP, StepBudget, _ticks_us as _clock_ticks_us,
                    drive_steps, elapsed_us, hex_digest, note_storage_step, replace_json,
                    recover_json, promote_file)
from pointstore import (FlashPointStore, POINT_WRITE_BATCH, RecoveryNeedsSpace,
                        _FENCED, _gc_disable, fence_leaf, needs_space)
from cfg import log
from tracking.common import (CHECKPOINT_BATCH_EVENTS, CHECKPOINT_IO_SERVICE_MS,
                             LEGACY_SCHEMA_VERSIONS, SCHEMA_VERSION, SEGMENT_HARD_LIMIT_BYTES,
                             SEGMENT_MAX_BYTES, _retry_wait, IO_INDEX_BUILD,
                             IO_INDEX_REPLACE, IO_JOURNAL_FLUSH, IO_POINT_FLUSH)
from tracking.guards import PointStoreBehind, SurveyLoadError
from tracking.validation import (_SERVICE_PAUSE, _legacy_conversion_error, _upgrade_event,
                                 _upgrade_legacy_line, _upgrade_legacy_point)


# Events that change a waiting capture's target (#128 D40): a project event moves
# both generations, a line event only the line generation.
_PROJECT_TARGET_EVENTS = ("project_created", "project_selected", "project_deleted")
_LINE_TARGET_EVENTS = ("line_started", "line_paused", "line_resumed", "line_finished",
                       "line_selected")


def _reject_private_journal_event(event):
    # Removed readers must not turn a durable inventory into an ignored event,
    # or let that event prove complete journal coverage before retirement.
    if isinstance(event, dict) and (event.get("schema_version") in (1, 2, 3) or
                                   event.get("event") == "snapshot"):
        raise SurveyLoadError("journal_unsupported_format",
                              "Unsupported private survey journal format; files retained.")


class _JournalReadError(OSError):
    """A journal segment the checkpoint fallback needs could not be read (#136, B6).

    An OSError, as before, for every caller outside the load (a compaction's
    history check); the load names it journal_unreadable."""


def _journal_read_error(what, error):
    return _JournalReadError(error.args[0] if error.args else 0, what)


def _journal_unreadable(what, error):
    """The load failure of a journal listing, stat, open or read error (#136, B6)."""
    return SurveyLoadError("journal_unreadable", "%s (errno %s); survey storage remains "
                           "unavailable; files retained." % (
                               what, error.args[0] if error.args else "unknown"))


def _next_order(stream):
    """The next item of an order stream, or None; passes the stream's _STEP on."""
    item = next(stream, None)
    while item is _STEP:
        yield _STEP
        item = next(stream, None)
    return item


class JournalReplayError(Exception):
    """An event could not be applied during replay: the load fails (#41 review r2).

    Deliberately neither an OSError (the segment reader treats those as an
    unreadable file) nor one of the malformed-row classes (quarantine)."""


class JournalMixin:
    _hex_digest = staticmethod(hex_digest)

    def _segment_path(self, number=None, suffix=""):
        return "%s%06d.jsonl%s" % (self.segment_prefix,
                                    number or self._segment_number, suffix)

    def _segment_files(self, strict=False):
        """(number, path) of the journal segments; strict lets a listdir error raise."""
        directory, prefix = ".", self.segment_prefix
        if "/" in self.segment_prefix:
            directory, prefix = self.segment_prefix.rsplit("/", 1)
        try:
            names = os.listdir(directory)
        except OSError:
            if strict: raise
            return []
        result = []
        for name in names:
            if name.startswith(prefix) and name.endswith(".jsonl"):
                try:
                    number = int(name[len(prefix):-6])
                except ValueError:
                    continue
                result.append((number, (directory + "/" + name)
                               if directory != "." else name))
        return sorted(result)

    def _index_state(self):
        """The index fields that make a published index fresh or stale (#41 D2)."""
        return {"kind": "survey_index", "schema_version": SCHEMA_VERSION,
                "global_sequence": self._event_sequence,
                "checkpoint_order": self._checkpoint_order,
                "active_segment": self._segment_number,
                "active_project_id": self.active_project_id,
                "active_line_id": self.active_line_id,
                "feature_count": self.feature_count(),
                "point_store_order": self.point_store.max_order}

    def _index_payload(self):
        """The survey index as _write_index would publish it now."""
        payload = self._index_state()
        payload["point_store_bytes"] = self.point_store.storage_bytes()
        return payload

    def _write_index(self):
        """Publish the index: a hint for tools, never replay authority (#41 D1, D3).

        Written only by compaction, by a load that found it missing or stale,
        by restore staging and at the end of a reactivation; never per event.
        """
        if not self.storage_bytes_valid():
            self._repair_storage_bytes()
        step = time.ticks_ms()
        encoded = ujson.dumps(self._index_payload())
        self._note_io(IO_INDEX_BUILD, max(0, time.ticks_diff(time.ticks_ms(), step)))
        def write(path):
            with open(path, "w") as target:
                target.write(encoded)
        def valid(path):
            with open(path, "r") as source:
                check = ujson.loads(source.read())
            return (check.get("schema_version") == SCHEMA_VERSION and
                    check.get("kind") == "survey_index")
        step = time.ticks_ms()
        try:
            replace_json(self.index_path, write, valid, fs=os)
        except Exception:
            self._storage_bytes_valid = False
            raise
        finally:
            self._note_io(IO_INDEX_REPLACE, note_storage_step("index_replace", step))
        self._index_bytes = len(encoded.encode("utf-8"))
        self._index_dirty_events = 0
        self._pending_point_events = 0
        self.index_writes += 1

    def _write_checkpoint(self):
        checkpoint_phase = self._ticks_us()
        self._sync_journal(close=False)
        self.point_store.sync()
        estimated = 4096 + 512 * sum(len(project.get("lines", [])) +
                                     len(project.get("points", []))
                                     for project in self.projects)
        # The old checkpoint and journal are already included in current free
        # space. Reserve the complete new stream plus 25% for LittleFS COW.
        if not self.storage_capacity((estimated * 5) // 4, force=True)["writable"]:
            raise OSError("Checkpoint would violate the 20 percent flash reserve.")
        segment_number = self._segment_number
        try:
            segment_offset = os.stat(self._segment_path(segment_number))[6]
        except OSError:
            segment_offset = 0
        # Publish replay evidence before replacing any checkpoint candidate.
        step = time.ticks_ms()
        try: self._checkpoint_history()
        finally: note_storage_step("checkpoint_history", step)
        def write(path):
            with open(path, "w") as target:
                header = {"kind": "survey_checkpoint_stream",
                    "schema_version": SCHEMA_VERSION, "record": "header",
                    "order": self._event_sequence, "segment": segment_number,
                    "offset": segment_offset,
                    "profiles": list(self.profiles.values())}
                if self._reactivation_receipts: header["reactivation_receipts"] = self._reactivation_receipts
                target.write(ujson.dumps(header) + "\n")
                for project in self.projects:
                    metadata = dict(project)
                    metadata.pop("lines", None); metadata.pop("points", None)
                    target.write(ujson.dumps({"record": "project",
                        "project": metadata}) + "\n")
                    for line in project.get("lines", []):
                        line_metadata = dict(line)
                        line_metadata["point_count"] = len(line["coordinates"])
                        line_metadata.pop("coordinates", None)
                        line_metadata.pop("measurements", None)
                        target.write(ujson.dumps({"record": "line",
                            "project_id": project["id"],
                            "line": line_metadata}) + "\n")
                    for point in project.get("points", []):
                        target.write(ujson.dumps({"record": "asset",
                            "project_id": project["id"], "point": point}) + "\n")
                target.write(ujson.dumps({"record": "footer",
                    "active_project_id": self.active_project_id,
                    "active_line_id": self.active_line_id,
                    "auto_distance_m": self.auto_distance_m}) + "\n")
        def valid(path):
            with open(path, "r") as source:
                first = ujson.loads(source.readline())
                last = None
                for raw in source:
                    if raw.strip(): last = raw
                last = ujson.loads(last) if last else None
            return (first.get("kind") == "survey_checkpoint_stream" and
                    first.get("schema_version") == SCHEMA_VERSION and
                    last and last.get("record") == "footer")
        step = time.ticks_ms()
        try: replace_json(self.checkpoint_path, write, valid, fs=os)
        finally: note_storage_step("checkpoint_write", step)
        self._checkpoint_order = self._event_sequence
        self._checkpoint_segment = segment_number
        self._checkpoint_offset = segment_offset
        self._segment_number = segment_number + 1
        self._profile_add("checkpoint", checkpoint_phase)

    @staticmethod
    def _ticks_us():
        # The owner's time binding remains replaceable by host clock tests.
        return _clock_ticks_us(time)

    def _profile_add(self, name, started):
        elapsed = elapsed_us(started, self._ticks_us, clock_module=time)
        self.append_profile_us[name] = self.append_profile_us.get(name, 0) + elapsed
        self.append_profile_max_us[name] = max(self.append_profile_max_us.get(name, 0), elapsed)

    def append_profile(self):
        result = dict(self.append_profile_us)
        result["append_count"] = self.append_profile_count
        result["phase_max_us"] = dict(self.append_profile_max_us)
        result["pointstore_detail"] = dict(self.point_store.profile_us)
        result["checkpoint_scan"] = dict(self.checkpoint_scan_profile)
        return result

    def _pointstore_rotation_allowed(self):
        return self.storage_capacity(force=True)["writable"]

    def _write_journal_event(self, event):
        if self._latch[0]: raise OSError(_FENCED)
        phase = self._ticks_us(); encoded = ujson.dumps(event) + "\n"
        self._profile_add("json_encode", phase)
        segment = self._segment_path()
        if self._journal_writer_path == segment:
            size = self._journal_writer_bytes
        else:
            try: size = os.stat(segment)[6]
            except OSError as error:
                size = 0; self._note_size_error(error)
        encoded_size = len(encoded.encode("utf-8"))
        if size and size + encoded_size > SEGMENT_MAX_BYTES:
            if not self.storage_capacity(force=True)["writable"]:
                raise OSError("Journal rotation would violate the flash reserve.")
            self._segment_number += 1; segment = self._segment_path()
        if self._journal_writer_path != segment:
            self._sync_journal(close=True)
            step = time.ticks_ms()
            try:
                self._journal_writer = open(segment, "a")
                self._journal_writer_path = segment
                try: self._journal_writer_bytes = os.stat(segment)[6]
                except OSError as error:
                    self._journal_writer_bytes = 0; self._note_size_error(error)
            finally: note_storage_step("journal_open", step)
            self._journal_sizes[self._segment_number] = self._journal_writer_bytes
        phase = self._ticks_us(); step = time.ticks_ms()
        try: self._journal_writer.write(encoded)
        except Exception as error:
            _gc_disable(); fence_leaf(self, 4, error); raise
        finally: note_storage_step("journal_write", step)
        self._profile_add("journal_write", phase)
        self._journal_writer_bytes += encoded_size; self._journal_pending += 1
        self._journal_sizes[self._segment_number] = self._journal_writer_bytes
        return encoded_size

    def _note_point_flush(self, elapsed):
        """The point store's flush hook: feeds the per-sample point_flush maximum."""
        self._note_io(IO_POINT_FLUSH, elapsed)

    def _note_size_error(self, error):
        """A swallowed size check: only a missing file leaves the counter valid (#41 D28)."""
        if not error.args or error.args[0] != _ENOENT:
            self._storage_bytes_valid = False

    def storage_bytes_valid(self):
        """Whether storage_bytes() is known to equal the files (#41 D28, D33)."""
        store = self.point_store
        return (self._storage_bytes_valid and not store.bytes_uncertain and
                not store.writer_uncertain and not store.end_unknown)

    def _repair_storage_bytes(self):
        """Measure an invalid counter at most once per minute of uptime (#41 D33).

        The first repair runs at once; every later one waits STORAGE_RETRY_MS
        after the previous attempt, successful or not. Meanwhile callers serve
        the last counter value. True if the counter is valid afterwards."""
        if self.storage_bytes_valid():
            return True
        now = time.ticks_ms()
        if _retry_wait(now, self._storage_repair_at):
            return False
        self._storage_repair_at = now
        self._measure_storage_bytes(adopt=True)
        return self.storage_bytes_valid()

    def _measure_storage_bytes(self, adopt=False):
        """Measure every counter component; None unless complete (#41 D8, D28).

        Complete: the directory lists, every journal segment and every named
        point-store file stats, and the index stats or is missing. With adopt
        each component is set separately and the writers are rebased (D32)."""
        self._sync_journal(close=False)
        self.point_store.sync()
        writer_number = None
        step = time.ticks_ms()
        try:
            journal = {}
            for number, path in self._segment_files(strict=True):
                journal[number] = os.stat(path)[6]
                if path == self._journal_writer_path: writer_number = number
            try: index = os.stat(self.index_path)[6]
            except OSError as error:
                if not error.args or error.args[0] != _ENOENT: raise
                index = 0
        except OSError:
            note_storage_step("storage_measure", step)
            if adopt: self._storage_bytes_valid = False
            return None
        points = self.point_store.measured_storage_bytes()
        note_storage_step("storage_measure", step)
        if points is None:
            # Never adopted (D28); a scheduled measurement leaves the counter invalid.
            if adopt: self._storage_bytes_valid = False
            return None
        if adopt:
            self._journal_sizes, self._index_bytes = journal, index
            # No locator depends on the journal writer's length.
            if writer_number is not None:
                self._journal_writer_bytes = journal[writer_number]
            self._storage_bytes_valid = self._adopt_point_measurement(points)
        return journal, index, points

    def _adopt_point_measurement(self, points):
        """Adopt the point-store sizes; rebase its writer forward only (#41 D32, R-46).

        A writer segment shorter on flash than _writer_bytes means RAM indexes
        records flash does not hold: the sizes are not adopted, the writer
        length stays (no locator is reused) and only a scan clears the state."""
        store = self.point_store
        if store.writer_uncertain:
            return False
        segments, manifest, writer = points
        if store.end_unknown:
            # Nothing was appended since the scan (appends are refused), so the
            # measured size is the end: the forward case (#41 review, R-48).
            store._writer_bytes, store.end_unknown = writer, False
        if store.segments and writer < store._writer_bytes:
            store.writer_uncertain = True
            log("ERROR", "TRACK", "Point-store writer segment is %d bytes shorter on flash "
                "than in memory; storage size unknown until the next load." % (
                    store._writer_bytes - writer))
            return False
        if store.segments and writer > store._writer_bytes:
            store._writer_bytes = writer
        store.segment_bytes, store.manifest_bytes = segments, manifest
        store.bytes_uncertain = False
        return True

    def _verify_storage_bytes(self, expected_event):
        """After a store rewrite: if quiescent, measure and adopt a drift (#41 D9)."""
        if self._event_sequence != expected_event or self._pending_fixes:
            return
        store = self.point_store
        before = (dict(self._journal_sizes), self._index_bytes, store.segment_bytes,
                  store.manifest_bytes)
        counted = self.storage_bytes()
        if self._measure_storage_bytes(adopt=True) is None:
            return
        if before != (self._journal_sizes, self._index_bytes, store.segment_bytes,
                      store.manifest_bytes):
            self.storage_bytes_resyncs += 1
            log("WARN", "TRACK", "Survey storage size corrected after compaction: "
                "%d counted, %d on flash." % (counted, self.storage_bytes()))

    def storage_bytes(self):
        """Journal segments, index and point store as on flash, without I/O (#41 F2)."""
        total = self._index_bytes + self.point_store.storage_bytes()
        for size in self._journal_sizes.values():
            total += size
        return total

    @property
    def event_sequence(self):
        """The order of the last append begun; it grows before anything is written."""
        return self._event_sequence

    def _append(self, event, defer_index=False, notify=False):
        """Write, apply and flush one event; with notify, report it once durable.

        _notify(event) runs after the journal flush, so a record that never
        reached flash never reports. _notify never raises. No index write.
        An exception leaves the written length unknown (#41 D28)."""
        if self._latch[0]: raise OSError(_FENCED)
        try:
            self._append_event(event, defer_index, notify)
        except Exception:
            self._storage_bytes_valid = False
            raise

    def _append_event(self, event, defer_index, notify):
        started = time.ticks_ms()
        self._event_sequence += 1
        # Before any write and before _apply: a partly applied event that raises
        # has moved the target generations already (#128 D40).
        kind = event.get("event")
        if kind in _PROJECT_TARGET_EVENTS:
            self.project_generation += 1
            self.line_generation += 1
        elif kind in _LINE_TARGET_EVENTS:
            self.line_generation += 1
        event["order"] = self._event_sequence
        event["schema_version"] = SCHEMA_VERSION
        limits = ((event.get("measurement") or {}).get("quality") or {}).get("limits")
        profile_id = (self._profile_for_limits(
            limits, event["measurement"].get("profile_id")) if limits else None)
        new_profile = bool(profile_id and profile_id not in self.profiles)
        journal_bytes = 0
        if event.get("event") == "vertex_added":
            if new_profile:
                journal_bytes = self._write_journal_event({
                    "event": "profile_registered", "order": event["order"],
                    "schema_version": SCHEMA_VERSION,
                    "profile": {"id": profile_id, "version": 1,
                                "limits": limits}})
                # A point may reference this profile only after its definition is
                # durable. Profile changes are rare, so this does not affect the
                # normal one-store point path.
                self._sync_journal(close=False)
        else:
            journal_bytes = self._write_journal_event(event)
            if event.get("frame_scope") is not None:
                # The scope must shrink durably before the point store forgets
                # the vertex: _apply's remove_last syncs the point store itself.
                self._sync_journal(close=False)
        self._apply(event)
        if event.get("event") == "vertex_added" and not self._batch_restore:
            phase = self._ticks_us(); self.point_store.sync()
            self._profile_add("pointstore_flush", phase)
        if (event.get("event") != "vertex_added" or new_profile or
                self._journal_pending >= POINT_WRITE_BATCH):
            self._sync_journal(close=False)
        if notify:
            self._notify(event)
        # The journal is the only replay authority; the index is a hint that
        # compaction and load refresh (#41 D1). _index_dirty_events is the true
        # lag; pending_index_events keeps its pre-#41 arithmetic (D4).
        self._index_dirty_events += 1
        if event.get("event") in ("vertex_added", "asset_added", "feature_removed"):
            self._checkpoint_dirty_events += 1
        if defer_index or self._batch_restore or event.get("event") in ("vertex_added", "asset_added"):
            self._pending_point_events += 1
        else:
            self._pending_point_events = 0
        elapsed = max(0, time.ticks_diff(time.ticks_ms(), started))
        self.last_append_ms = elapsed
        self.max_append_ms = max(getattr(self, "max_append_ms", 0), elapsed)
        self.append_profile_count += 1
        self._storage_budget_used += max(2048, journal_bytes * 2)

    def _sync_journal(self, close=False):
        if self._journal_writer is not None:
            if self._latch[0]:
                # Write fence (#138 2a): a latched writer is kept, never closed.
                if close: return
                raise OSError(_FENCED)
            phase = self._ticks_us(); step = time.ticks_ms()
            try:
                try: self._journal_writer.flush()
                except Exception as error:
                    _gc_disable(); fence_leaf(self, 5, error); raise
                self._profile_add("journal_flush", phase)
                self._journal_pending = 0
                if close:
                    try: self._journal_writer.close()
                    except Exception as error:
                        _gc_disable(); fence_leaf(self, 6, error); raise
                    self._journal_writer = None
                    self._journal_writer_path = None
                    self._journal_writer_bytes = 0
            finally:
                self._note_io(IO_JOURNAL_FLUSH, note_storage_step("journal_flush", step))

    def _load(self):
        self._replaying = True
        try:
            for _ in self._load_steps():
                pass
        finally:
            self._replaying = False

    def _load_steps(self):
        # The step a failure belongs to names its cause (load_cause, #134 D2).
        self._load_step = "index"
        self._recover_index()
        if self.point_store.end_unknown:
            # Resolve the point-store end before any replayed event may write
            # to it: one complete measurement, outside the repair limiter.
            self._measure_storage_bytes(adopt=True)
        yield _SERVICE_PAUSE
        for line_id, orders in self.point_store.legacy_skipped.items():
            for order in orders:
                _legacy_conversion_error("line %s vertex %s" % (line_id, order),
                                         "coordinate")
        self._load_step = "checkpoint"
        checkpoint = self._load_checkpoint_steps()
        try:
            for item in checkpoint:
                if item is None or item is _SERVICE_PAUSE or item is _STEP: yield item
                else: checkpoint_order = item
        finally: checkpoint.close()
        if self._legacy_copy_source:
            source, self._legacy_copy_source = self._legacy_copy_source, None
            legacy = self._keep_legacy_checkpoint_steps(source)
            try:
                for _ in legacy: yield None
            finally: legacy.close()
        self._event_sequence = max(self._event_sequence, self.point_store.max_order)
        segments = self._journal_segments()
        yield _SERVICE_PAUSE
        self._load_step = "replay"
        for number, path in segments:
            replay = self._replay_segment_steps(number, path, checkpoint_order)
            try:
                for item in replay:
                    yield item              # None per event, _STEP within a reactivation
            finally: replay.close()
        self._load_step = "summaries"
        refresh = self._refresh_summaries_steps()
        try:
            for _ in refresh:
                yield None
        finally: refresh.close()
        self._finish_load(segments)
        yield _SERVICE_PAUSE

    def _journal_segments(self):
        """The journal segments by number; numbers continue after the newest one."""
        if self._checkpoint_segment:
            self._segment_number = max(self._segment_number,
                                       self._checkpoint_segment + 1)
        try:
            # Strict: a listing error never replays a partial journal (#136).
            segments = self._segment_files(strict=True)
        except OSError as error:
            raise _journal_unreadable("Cannot list the survey journal", error)
        if segments:
            self._segment_number = max(self._segment_number, segments[-1][0])
        return segments

    def _replay_segment_steps(self, number, path, checkpoint_order):
        """Replay one segment after the checkpoint; quarantine it if a record is malformed.

        A segment that cannot be inspected, opened or read, or that is
        oversize, fails the load and keeps every file (#136): skipped, a later
        compaction would retire its unreplayed events. After a file-system
        error nothing is written (R-65, E1); only an oversize segment, found
        by a successful stat, first flushes the replay's buffered point-store
        records (recovery prefix h). Rows are handled exactly as in rc12."""
        if self._checkpoint_segment and number < self._checkpoint_segment:
            return
        source = self._open_replay_segment(number, path)
        try:
            with source:
                if (number == self._checkpoint_segment and
                        self._checkpoint_offset > 0):
                    source.seek(self._checkpoint_offset)
                valid_records, malformed = [], False
                for raw in source:
                    try:
                        event = ujson.loads(raw)
                    except (ValueError, TypeError, AttributeError):
                        malformed = True
                        continue
                    # Outside malformed-row recovery: rejecting a known old
                    # format must stop boot, not rewrite a partial journal.
                    _reject_private_journal_event(event)
                    try:
                        if event.get("schema_version") in LEGACY_SCHEMA_VERSIONS + (
                                SCHEMA_VERSION,):
                            # The journal keeps the original text; a legacy event
                            # whose feature cannot be converted is not applied.
                            if (event.get("schema_version") != SCHEMA_VERSION and
                                    int(event.get("order", 0)) > checkpoint_order):
                                self._legacy_loaded = True
                            upgraded = _upgrade_event(event)
                            valid_records.append(raw if raw.endswith("\n") else raw + "\n")
                            self._event_sequence = max(self._event_sequence,
                                                       int(event.get("order", 0)))
                            if (upgraded is not None and
                                    int(event.get("order", 0)) > checkpoint_order):
                                if event.get("event") == "project_reactivated":
                                    # rc11 validated in the handler; here in steps
                                    # (#134 D1), and the handler then adopts.
                                    from tracking.reactivation import validated_event_steps
                                    candidate = yield from validated_event_steps(
                                        self, event, self.point_store)
                                    self._prepared_reactivation = (event, candidate)
                                self._apply_replayed(event)
                            yield None
                    except (ValueError, TypeError, AttributeError):
                        malformed = True
                        continue
        except RecoveryNeedsSpace:
            raise                       # a replay write found no space (rc21, R2)
        except OSError as error:
            # Only the reads raise OSError here: _apply_replayed and the
            # reactivation validation turn theirs into other exceptions.
            raise _journal_unreadable("Cannot read journal segment %d" % number, error)
        if malformed:
            self._quarantine_segment(path, valid_records)

    def _open_replay_segment(self, number, path):
        """The text reader of a segment the replay needs; its failures fail the load (#136)."""
        try:
            size = os.stat(path)[6]
        except OSError as error:
            raise _journal_unreadable("Cannot inspect journal segment %d" % number, error)
        if size > SEGMENT_HARD_LIMIT_BYTES:
            raise self._replay_failure(SurveyLoadError(
                "journal_segment_oversize", "Journal segment %d has %d bytes, more than %d; "
                "survey storage remains unavailable; files retained." % (
                    number, size, SEGMENT_HARD_LIMIT_BYTES)))
        try:
            return open(path, "r")
        except OSError as error:
            raise _journal_unreadable("Cannot open journal segment %d" % number, error)

    @staticmethod
    def _quarantine_segment(path, valid_records):
        """rc12's quarantine of a segment with a malformed row, unchanged (#137 is batch 6b)."""
        try:
            quarantine = path + ".corrupt"
            try: os.remove(quarantine)
            except OSError: pass
            os.rename(path, quarantine)
            if valid_records:
                with open(path, "w") as recovered:
                    for raw in valid_records:
                        recovered.write(raw)
        except OSError:
            return

    def _replay_failure(self, error):
        """error, after the replay's buffered point-store writes reached flash (#138 D3).

        Only for a failure the load detects without a file-system error (an
        oversize segment): no handle keeps replay data that a later close or
        finaliser could commit. After a file-system error nothing is written,
        as in rc12 (R-65; E1: the mount is not provably safe). The writes are
        recovery prefix h, idempotent by the order high-water."""
        try:
            self.point_store.sync()
        except Exception:
            pass                        # the load fails with its own cause all the same
        return error

    def _apply_replayed(self, event):
        """Apply one replayed event; any failure but a malformed row fails the load.

        Other exceptions already leave the segment reader. An OSError would be
        taken for an unreadable segment and skip the rest of it, which a later
        checkpoint would make permanent, so it becomes a JournalReplayError
        (#41 review r2, R-49)."""
        try:
            self._apply(event)
        except OSError as error:
            if error.args and error.args[0] == 28:
                # rc21 (R2): no space for a recovery write. The raw download needs
                # no survey writer open: flush and close through the fenced leaves
                # (a failure there restarts, as 2a). Nothing from the test above to
                # the closed writer allocates; the named error is built afterwards.
                self.point_store.close()
                raise RecoveryNeedsSpace()
            raise JournalReplayError("Journal replay failed at order %s: %s" %
                                     (event.get("order"), error))

    def _refresh_summaries_steps(self):
        """Rebuild the line summaries the checkpoint lacks or the journal outdated."""
        self._repair_active_references()
        self._project_frames = {}
        self._frame_tokens = {}
        outdated = False
        for project in self.projects:
            for line in project.get("lines", []):
                cached = line.get("_summary") or {}
                # A summary without the frame tally predates it and is rebuilt.
                missing = "legacy_vertex_count" not in cached or "frames" not in cached
                if cached.get("vertex_count") != len(line["coordinates"]) or missing:
                    # Rebuilt only for a missing field (same vertex count): the
                    # checkpoint is outdated and is rewritten on the first idle turn,
                    # else every boot repeats the scan. Vertices from the journal are
                    # normal and do not count.
                    if missing and cached.get("vertex_count") == len(line["coordinates"]):
                        outdated = True
                    line.pop("_summary", None)
                    summary = self._iter_line_summary(line)
                    try:
                        for _ in summary:
                            yield None
                    finally: summary.close()
                self._line_lengths[line["id"]] = float(
                    (line.get("_summary") or {}).get("length_m", 0.0))
            # Every summary is current now, so this reads no flash.
            self._project_frame_tally(project)
        if outdated:
            self._checkpoint_dirty_events = max(self._checkpoint_dirty_events,
                                                CHECKPOINT_BATCH_EVENTS)

    def _index_stale(self):
        """True if the recovered index is missing or differs from _write_index's payload (#41 D2).

        point_store_bytes is informational and never makes an index stale."""
        found = self._index_on_flash
        if not isinstance(found, dict):
            return True
        current = self._index_state()
        for key in current:
            if found.get(key) != current[key]:
                return True
        return False

    def _finish_load(self, segments):
        """Refresh a missing or stale index, settle a legacy conversion, restart map deltas.

        The index is a hint: only a marked store refreshes it, and a failed
        refresh leaves the loaded survey loaded (#138 D11, Review 6, 8)."""
        if (segments or self.projects) and self._index_stale() and self._history_marked():
            try:
                self._write_index()
            except (OSError, ValueError) as error:
                log("WARN", "TRACK", "Survey loaded; index not refreshed (%s)." % error)
        self._index_on_flash = None
        self._measure_storage_bytes(adopt=True)
        if self._legacy_loaded:
            # Persist the conversion once: the storage worker compacts on its
            # first idle turn (it waits while storage_busy, and compaction
            # checks the flash reserve), so later boots read a schema-5
            # checkpoint with cached line summaries instead of converting,
            # rebuilding and logging the same legacy values again.
            self._checkpoint_dirty_events = max(self._checkpoint_dirty_events,
                                                CHECKPOINT_BATCH_EVENTS)
            log("INFO", "TRACK", "Legacy survey data converted; a schema-5 "
                "checkpoint follows on the first idle turn.")
        else:
            # A copy interrupted by a reset is never completed later.
            try: os.remove(self.checkpoint_path + ".v4.tmp")
            except OSError: pass
        # A new boot requires a full map before incremental changes can follow.
        self._reset_map_changes(self._event_sequence)

    def _read_journal_history(self):
        try:
            os.stat(self.journal_history_path)
        except OSError as error:
            if error.args and error.args[0] == 2:
                return None
            raise ValueError("Cannot read journal completeness marker.")
        try:
            with open(self.journal_history_path, "r") as source:
                value = ujson.loads(source.read())
            if (value.get("kind") != "survey_journal_history" or
                    value.get("version") != 1 or type(value.get("complete")) is not bool or
                    type(value.get("order")) is not int or value["order"] < 0 or
                    not isinstance(value.get("segments"), list) or
                    (value["complete"] and value["order"] > 0 and not value["segments"])):
                raise ValueError("Invalid journal completeness marker.")
            last = 0
            for number, size, digest in value["segments"]:
                if (type(number) is not int or number <= last or type(size) is not int or size < 0 or
                        not isinstance(digest, str) or len(digest) != 64 or
                        any(char not in "0123456789abcdef" for char in digest)):
                    raise ValueError("Invalid journal completeness evidence.")
                last = number
            return value
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            raise ValueError("Invalid or unreadable journal completeness marker; files retained.")

    def _write_journal_history(self, complete, order=0, segments=None):
        self._finish_steps(self._write_journal_history_steps(complete, order, segments))

    def _write_journal_history_steps(self, complete, order=0, segments=None):
        """Close and verify the temporary fence before its atomic publication.

        Cancellation leaves either the old fence or the published new fence;
        an unpublished temporary fence is never accepted by recovery.
        """
        value = {"kind": "survey_journal_history", "version": 1,
                 "complete": complete, "order": order,
                 "segments": segments or []}
        temporary = self.journal_history_path + ".tmp"
        with open(temporary, "w") as target:
            target.write(ujson.dumps(value))
        yield _SERVICE_PAUSE
        with open(temporary, "r") as source:
            if ujson.loads(source.read()) != value:
                raise ValueError("Journal completeness marker verification failed.")
        yield _SERVICE_PAUSE
        # LittleFS replacement is atomic. Never unlink the old fence first.
        os.rename(temporary, self.journal_history_path)
        yield _SERVICE_PAUSE

    def _journal_digest(self, path, size=None):
        """_journal_digest_steps run to its end (the synchronous checkpoint write, tools)."""
        return drive_steps(self._journal_digest_steps(path, size))

    def _journal_digest_steps(self, path, size=None):
        """(bytes, sha256 hex) of path or of its first size bytes; _STEP per 4 KiB read.

        A digest begins in a fresh step: work before it never shares its first 4 KiB."""
        import hashlib
        yield _STEP
        digest, read = hashlib.sha256(), 0
        with open(path, "rb") as source:
            while size is None or read < size:
                raw = source.read(4096 if size is None else min(4096, size - read))
                if not raw:
                    break
                read += len(raw)
                digest.update(raw)
                yield _STEP
        if size is not None and size != read:
            raise ValueError("Incomplete journal prefix.")
        return read, self._hex_digest(digest)

    def _checkpoint_history(self):
        history = self._read_journal_history()
        if history and history["complete"]:
            if not self._journal_fallback_allowed(history, False):
                self._write_journal_history(False, self._checkpoint_order)
                return
            segments = []
            # Strict: a listing error never records a complete journal without
            # its segments (#136); the checkpoint write fails before any write.
            for number, path in self._segment_files(strict=True):
                size, digest = self._journal_digest(path)
                segments.append([number, size, digest])
            self._write_journal_history(True, self._event_sequence, segments)
        elif history is None:
            # An old valid checkpoint may already be the only copy of metadata.
            self._write_journal_history(False, self._checkpoint_order)

    def _journal_fallback_allowed(self, history, saw_checkpoint):
        return self._finish_steps(self._journal_fallback_allowed_steps(history, saw_checkpoint))

    def _journal_fallback_allowed_steps(self, history, saw_checkpoint):
        if history is not None:
            if not history["complete"]:
                yield False; return
            for number, size, digest in history["segments"]:
                try:
                    found = yield from self._journal_digest_steps(self._segment_path(number), size)
                except OSError as error:
                    if error.args and error.args[0] == _ENOENT:
                        raise                   # a missing segment: not proven, as before
                    raise _journal_read_error("Cannot read journal segment %d" % number, error)
                if found != (size, digest):
                    yield False; return
                yield _SERVICE_PAUSE
            yield True; return
        try:
            # Strict: a listing error is never virgin storage (#136).
            segments = self._segment_files(strict=True)
        except OSError as error:
            raise _journal_unreadable("Cannot list the survey journal", error)
        yield _SERVICE_PAUSE
        proven = False
        if not saw_checkpoint and segments:
            proven = yield from self._journal_origin_proven_steps(segments)
        if proven:
            yield _SERVICE_PAUSE
        else:
            if saw_checkpoint or segments or self.point_store.max_order:
                yield False; return
            # Empty checkpoints and asset-only surveys also need protection. An
            # index is not authority for replay, but its presence rules out virgin storage.
            for path in (self.index_path, self.index_path + ".tmp", self.index_path + ".previous",
                         self.point_store.manifest_path):
                try:
                    os.stat(path)
                    yield False; return
                except OSError as error:
                    if not error.args or error.args[0] != 2:
                        raise
                yield _SERVICE_PAUSE
        publication = self._write_journal_history_steps(True)
        try:
            for item in publication: yield item
        except OSError as error: raise needs_space(error)       # rc21 (R3)
        finally: publication.close()
        yield True

    def _journal_origin_proven(self, segments):
        """_journal_origin_proven_steps run to its end (tools and tests)."""
        return drive_steps(self._journal_origin_proven_steps(segments))

    def _journal_origin_proven_steps(self, segments):
        """Upgrade unmarked journal-only stores with contiguous durable orders.

        Since V15.8 vertices can live only in the point store. Merge both
        ordered streams without a point-sized set in RAM; a point removal
        alone cannot replace its metadata event. An index claiming a checkpoint
        rules out this upgrade path, even when journal segment 1 survives.
        Both streams are read in steps of at most four rows or 4 KiB (#134 D1).
        """
        high_water = self.point_store.max_order
        # The candidate _recover_index selected: what rc12 had promoted to the
        # index path before this read (#138 D11).
        index_path = self._index_candidate or self.index_path
        try:
            with open(index_path, "r") as source:
                index = ujson.loads(source.read())
            if (index.get("kind") != "survey_index" or
                    int(index.get("checkpoint_order", 0)) != 0):
                return False
            high_water = max(high_water, int(index["global_sequence"]))
        except OSError:
            if self._present(index_path):
                raise

        # One budget for both streams: a row counts when it is decoded, and a
        # full step ends before the merge sees that row's orders (#134 D1).
        budget = StepBudget()
        journal, points = self._journal_orders(segments, budget), self._point_orders(budget)
        try:
            yield _STEP
            left = yield from _next_order(journal)
            right = yield from _next_order(points)
            last = 0
            while left is not None or right is not None:
                order = min(left[0] if left is not None else right[0],
                            right[0] if right is not None else left[0])
                if order != last + 1:
                    return False
                covered = False
                while left is not None and left[0] == order:
                    covered = covered or left[1]
                    left = yield from _next_order(journal)
                while right is not None and right[0] == order:
                    covered = covered or right[1]
                    right = yield from _next_order(points)
                if not covered:
                    return False
                last = order
            return last >= high_water and last > 0
        finally:
            journal.close(); points.close()

    def _journal_orders(self, segments, budget):
        """(order, durable) of every journal record and line measurement; _STEP between rows.

        A segment that cannot be opened or read raises _JournalReadError (#136)."""
        torn_tail = False
        for number, path in segments:
            try:
                with open(path, "rb") as source:                # rows in UTF-8 bytes
                    for raw in source:
                        # Decoded where the text reader decoded, outside the torn-tail
                        # catch: invalid UTF-8 fails as it did, never as a tail.
                        text = raw.decode("utf-8")
                        if budget.before(len(raw)): yield _STEP
                        if torn_tail:
                            raise ValueError("Journal has records after a torn append.")
                        try: event = ujson.loads(text)
                        except ValueError:
                            torn_tail = True
                            if budget.after(len(raw)): yield _STEP
                            continue
                        _reject_private_journal_event(event)
                        if event.get("schema_version") not in LEGACY_SCHEMA_VERSIONS + (
                                SCHEMA_VERSION,):
                            raise ValueError("Unknown journal schema.")
                        # The boundary comes at once: the other stream must not use
                        # a budget this row has filled.
                        if budget.after(len(raw)): yield _STEP
                        for measurement in (event.get("line") or {}).get("measurements") or []:
                            yield int(measurement["record_order"]), True
                        yield int(event["order"]), True
            except _JournalReadError:
                raise
            except OSError as error:
                raise _journal_read_error("Cannot read journal segment %d" % number, error)

    def _point_orders(self, budget):
        """(order, is a vertex) of every point-store record; _STEP between rows."""
        for number in self.point_store.segments:
            with open(self.point_store._segment_path(number), "rb") as source:
                for raw in source:
                    text = raw.decode("utf-8")
                    if budget.before(len(raw)): yield _STEP
                    point = self.point_store._decode(ujson.loads(text))
                    if budget.after(len(raw)): yield _STEP
                    yield int(point["order"]), point["record"] == "vertex"

    def _load_checkpoint(self, readonly=False):
        """_load_checkpoint_steps run to its end (tools and tests)."""
        return self._finish_steps(self._load_checkpoint_steps(readonly))

    async def _load_checkpoint_async(self, readonly=False):
        """_load_checkpoint_steps in the event loop: a turn after every step (#134 D1)."""
        return await self._run_steps_async(self._load_checkpoint_steps(readonly), pause_ms=1)

    def _load_checkpoint_steps(self, readonly=False):
        paths = ((self.checkpoint_path,) if readonly else
                 (self.checkpoint_path, self.checkpoint_path + ".tmp",
                  self.checkpoint_path + ".previous"))
        try:
            history = None if readonly else self._read_journal_history()
        except ValueError as error:
            raise SurveyLoadError("history_marker_invalid", str(error))
        yield _SERVICE_PAUSE
        saw_checkpoint = self._load_behind = False
        for path in paths:
            try:
                os.stat(path)
                saw_checkpoint = True
            except OSError as error:
                if not error.args or error.args[0] != _ENOENT:
                    raise self._selection_error("Cannot inspect survey checkpoint; complete "
                                                "journal history is not proven; files retained.")
                yield _SERVICE_PAUSE
                continue
            yield _SERVICE_PAUSE
            # Candidate parsing and validation must never leak profiles,
            # projects or counters into the next candidate or journal replay.
            candidate = type(self)(self.path, autoload=False, point_store_autoload=False)
            empty_store = candidate.point_store
            candidate.point_store = self.point_store
            try:
                loaded = yield from self._usable_candidate_steps(candidate, path, readonly,
                                                                 history)
                if loaded is None:
                    continue
                # Adoption can migrate embedded legacy points. Once it begins,
                # any failure stops boot; never replay onto a partially migrated store.
                order = candidate._adopt_checkpoint(path, readonly, *loaded)
                for name in ("projects", "profiles", "_line_lengths", "_project_activity",
                             "active_project_id", "active_line_id", "auto_distance_m",
                             "_checkpoint_order", "_checkpoint_segment", "_checkpoint_offset",
                             "_event_sequence", "_legacy_loaded", "_legacy_copy_source",
                             "_reactivation_receipts"):
                    setattr(self, name, getattr(candidate, name))
                self._reset_profile_cache()
                # A deficit of a rejected candidate names no later failure (R-66).
                self._load_behind = False
                yield order; return
            finally:
                # The candidate does not own the live store or its open handles.
                candidate.point_store = empty_store
        if readonly:
            yield 0; return
        try:
            fallback, allowed = self._journal_fallback_allowed_steps(history, saw_checkpoint), False
            try:
                for item in fallback:
                    if item is None or item is _SERVICE_PAUSE or item is _STEP: yield item
                    else: allowed = item
            finally: fallback.close()
            if allowed:
                yield 0; return
        except (SurveyLoadError, RecoveryNeedsSpace):
            raise                       # a named cause, such as a private format (#134 D2)
        except _JournalReadError as error:
            # A journal segment the fallback needs cannot be read (#136).
            raise _journal_unreadable(error.args[1] if len(error.args) > 1 else
                                      "Cannot read the survey journal", error)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass
        raise self._selection_error("No usable survey checkpoint; complete journal history is "
                                    "not proven. Survey storage remains unavailable; files "
                                    "retained.")

    def _usable_candidate_steps(self, candidate, path, readonly, history):
        """What candidate read from path if it is usable, else None: try the next one."""
        try:
            loaded = yield from candidate._read_checkpoint_steps(path, readonly)
            if loaded is None:
                return None
            yield from candidate._validate_checkpoint_steps(*loaded)
            if (history and not history["complete"] and
                    int(loaded[0].get("order", 0)) < int(history["order"])):
                return None
        except OSError as error:
            if not error.args or error.args[0] != _ENOENT:
                raise self._selection_error("Cannot read survey checkpoint; complete journal "
                                            "history is not proven; files retained.")
            return None
        except PointStoreBehind:
            self._load_behind = True
            return None
        except (ValueError, TypeError, AttributeError):
            return None
        return loaded

    def _selection_error(self, message):
        """The checkpoint selection failed: behind if any candidate failed its deficit check."""
        return SurveyLoadError("point_store_behind_checkpoint" if self._load_behind else
                               "checkpoint_unusable", message)

    def _validate_checkpoint(self, value, checkpoint_schema, expected_points, legacy):
        """_validate_checkpoint_steps run to its end (tools and tests)."""
        drive_steps(self._validate_checkpoint_steps(value, checkpoint_schema, expected_points,
                                                    legacy))

    def _validate_checkpoint_steps(self, value, checkpoint_schema, expected_points, legacy):
        """Raise unless the checkpoint read by _read_checkpoint_steps is usable.

        Yields _STEP after at most four records or 4 KiB (#134 D1): projects,
        lines, embedded vertices and assets each count as a record, a
        measurement by its encoded size. The deficit replay of the point store
        runs in the same steps."""
        # Validate every field that adoption converts before it can append old
        # embedded vertices. KeyError deliberately remains a hard startup error.
        budget = StepBudget()
        yield _STEP                     # the read's last rows end their own step
        for field in ("order", "segment", "offset"):
            if int(value.get(field, 0)) < 0:
                raise ValueError("Negative checkpoint position.")
        float(value.get("auto_distance_m", 1.0))
        self.profiles = dict((profile["id"], profile) for profile in value.get("profiles", []))
        self._reset_profile_cache()
        # Encoding on a throwaway store validates all embedded records without
        # changing the live string table, offsets, segments or file bytes.
        encoding = None
        deficits = {}
        for project in value.get("projects") or []:
            if not isinstance(project["id"], str) or not project["id"]:
                raise ValueError("Invalid checkpoint project ID.")
            if budget.after(0): yield _STEP
            for line in project.get("lines", []):
                line_id = line["id"]
                if not isinstance(line_id, str) or not line_id:
                    raise ValueError("Invalid checkpoint line ID.")
                if len(line.get("coordinates", [])) != len(line.get("measurements", [])):
                    raise ValueError("Checkpoint coordinates and measurements disagree.")
                float((line.get("_summary") or {}).get("length_m", 0.0))
                if budget.after(0): yield _STEP
                for coordinate, measurement in zip(line.get("coordinates", []),
                                                   line.get("measurements", [])):
                    text = ujson.dumps(measurement)
                    size = len(text.encode("utf-8"))        # the budget counts bytes
                    if budget.before(size): yield _STEP
                    measurement = self._register_profile(ujson.loads(text))
                    order = int(measurement.get("record_order", 0))
                    if encoding is None:
                        encoding = FlashPointStore(self.point_path, autoload=False)
                    ujson.dumps(encoding._encode({"record": "vertex", "order": order,
                        "line_id": line_id, "coordinate": coordinate, "measurement": measurement}))
                    if budget.after(size): yield _STEP
                if checkpoint_schema is not None and checkpoint_schema >= 4:
                    count = len(self.point_store.offsets.get(line_id, ()))
                    count += len(self.point_store.legacy_skipped.get(line_id, ()))
                    if count < expected_points.get(line_id, 0):
                        deficits[line_id] = expected_points[line_id]
            for point in project.get("points", []):
                size = 0
                if isinstance(point.get("measurement"), dict):
                    text = ujson.dumps(point["measurement"])
                    size = len(text.encode("utf-8"))
                    if budget.before(size): yield _STEP
                    self._register_profile(ujson.loads(text))
                if budget.after(size): yield _STEP
        if deficits:
            yield _STEP
            try:
                explained = yield from self.point_store.checkpoint_counts_steps(
                    deficits, int(value.get("order", 0)))
            except ValueError as error:
                raise PointStoreBehind(str(error))
            if not explained:
                raise PointStoreBehind("Point store is behind checkpoint.")

    def _read_checkpoint(self, path, readonly):
        """_read_checkpoint_steps run to its end (tools and tests)."""
        return drive_steps(self._read_checkpoint_steps(path, readonly))

    def _read_checkpoint_steps(self, path, readonly):
        """(value, checkpoint_schema, expected_points, legacy), or None to try the next file.

        Yields _STEP after at most four rows or 4 KiB (#134 D1)."""
        checkpoint_schema, expected_points, legacy = None, {}, False
        budget = StepBudget()
        # Binary rows: len() is the UTF-8 size the step budget counts. Each row
        # is decoded to text before parsing, exactly as the text reader did.
        with open(path, "rb") as source:
            first_raw = source.readline()
            # Strict UTF-8 to the text the text reader gave rc11, then the same
            # parser call: bytes would reach the parser unchecked (#134 R-61).
            first = first_raw.decode("utf-8")
            budget.before(len(first_raw))
            value = ujson.loads(first)
            if readonly and (value.get("kind") != "survey_checkpoint_stream" or
                             value.get("schema_version") != SCHEMA_VERSION):
                raise ValueError("Unexpected checkpoint verification format.")
            if value.get("kind") == "survey_checkpoint_stream":
                checkpoint_schema = value.get("schema_version")
                if checkpoint_schema not in LEGACY_SCHEMA_VERSIONS + (SCHEMA_VERSION,):
                    # The stream is relabelled below; an unknown schema
                    # must not pass as current data.
                    return None
                legacy = checkpoint_schema in LEGACY_SCHEMA_VERSIONS
                if budget.after(len(first_raw)): yield _STEP
                value = yield from self._read_checkpoint_stream_steps(
                    source, value, legacy, readonly, expected_points, budget)
                if value is None:
                    return None
            else:
                return None
        if (value.get("kind") != "survey_checkpoint" or
                value.get("schema_version") not in LEGACY_SCHEMA_VERSIONS + (
                    SCHEMA_VERSION,)):
            return None
        return value, checkpoint_schema, expected_points, legacy

    def _read_checkpoint_stream_steps(self, source, header, legacy, readonly, expected_points,
                                      budget):
        """The records after a stream header as a checkpoint value; None without a footer."""
        projects, project_lookup, line_lookup = [], {}, {}
        self.profiles = dict((profile["id"], profile) for profile in
                             header.get("profiles", []))
        self._reset_profile_cache()
        footer = None
        for raw in source:
            text = raw.decode("utf-8")              # as the text reader did (#134 R-61)
            size = len(raw)
            if budget.before(size): yield _STEP
            record = ujson.loads(text)
            kind = record.get("record")
            if kind == "project":
                project = record.get("project") or {}
                project["lines"], project["points"] = [], []
                projects.append(project)
                project_lookup[project.get("id")] = project
            elif kind == "line":
                line = record.get("line") or {}
                expected_points[line.get("id")] = int(
                    line.pop("point_count", 0))
                if legacy:
                    _upgrade_legacy_line(line)
                line["coordinates"], line["measurements"] = [], []
                project_lookup[record.get("project_id")]["lines"].append(line)
                line_lookup[line.get("id")] = line
            elif kind == "asset":
                point = record.get("point")
                if not legacy or _upgrade_legacy_point(point):
                    project_lookup[record.get("project_id")]["points"].append(point)
            elif kind == "footer":
                footer = record
            else:
                raise ValueError("Unknown checkpoint record.")
            if budget.after(size): yield _STEP
        if not footer:
            return None
        return {"kind": "survey_checkpoint",
                "schema_version": SCHEMA_VERSION,
                "profiles": list(self.profiles.values()),
                "reactivation_receipts": header.get("reactivation_receipts", {}),
                "order": header.get("order", 0), "projects": projects,
                "segment": header.get("segment", 0),
                "offset": header.get("offset", 0),
                "active_project_id": footer.get("active_project_id"),
                "active_line_id": footer.get("active_line_id"),
                "auto_distance_m": footer.get("auto_distance_m", 1.0)}

    def _adopt_checkpoint(self, path, readonly, value, checkpoint_schema,
                          expected_points, legacy):
        """Take over a checkpoint read from path; returns its order."""
        self.projects = value.get("projects") or []
        self._reactivation_receipts = dict(value.get("reactivation_receipts") or {})
        self.profiles = dict((profile["id"], profile) for profile in
                             value.get("profiles", []))
        self._reset_profile_cache()
        self._pack_projects()
        self._line_lengths = dict((line["id"], float(
            (line.get("_summary") or {}).get("length_m", 0.0)))
            for project in self.projects for line in project.get("lines", [])
            if (line.get("_summary") or {}).get("vertex_count") ==
            len(line["coordinates"]))
        self._project_activity = dict((project["id"], project.get("created_at"))
                                      for project in self.projects)
        self.active_project_id = value.get("active_project_id")
        self.active_line_id = value.get("active_line_id")
        self.auto_distance_m = value.get("auto_distance_m", 1.0)
        self._checkpoint_order = max(0, int(value.get("order", 0)))
        self._checkpoint_segment = max(0, int(value.get("segment", 0)))
        self._checkpoint_offset = max(0, int(value.get("offset", 0)))
        self._event_sequence = self._checkpoint_order
        copy_source = path
        if path != self.checkpoint_path:
            try:
                promote_file(path, self.checkpoint_path, os)
                copy_source = self.checkpoint_path
            except OSError: pass
        if legacy and not readonly:
            self._legacy_loaded = True
            # _load_steps copies it in chunks after this step returns.
            self._legacy_copy_source = copy_source
        return self._checkpoint_order

    def _keep_legacy_checkpoint_steps(self, path):
        """Keep a one-time copy of the schema <= 4 checkpoint before schema 5 replaces it.

        The copy is the way back to the original data if a conversion went
        wrong. It is streamed in 4 KB chunks with a yield after each, so the
        boot loop keeps the scheduler and the watchdog running. When it would
        use the flash reserve, or the write fails, the upgrade goes on
        without the copy. A .v4.tmp left by a reset during the copy means an
        attempt did not finish: it is removed and not retried.
        """
        target_path = self.checkpoint_path + ".v4"
        temporary = target_path + ".tmp"
        try:
            os.stat(target_path)
            return
        except OSError:
            pass
        try:
            os.stat(temporary)
            interrupted = True
        except OSError:
            interrupted = False
        if interrupted:
            try: os.remove(temporary)
            except OSError: pass
            log("ERROR", "TRACK", "The copy of the legacy checkpoint did not finish on "
                "an earlier boot; no copy kept.")
            return
        try:
            size = os.stat(path)[6]
        except OSError:
            return
        if not self.storage_capacity(temporary_bytes=size, force=True)["writable"]:
            log("WARN", "TRACK", "No copy of the legacy checkpoint kept: "
                "it would use the flash reserve.")
            return
        try:
            with open(path, "rb") as source, open(temporary, "wb") as target:
                while True:
                    chunk = source.read(4096)
                    if not chunk:
                        break
                    target.write(chunk)
                    yield None
            os.rename(temporary, target_path)
            self._storage_budget_used += size
        except OSError as error:
            try: os.remove(temporary)
            except OSError: pass
            log("WARN", "TRACK", "No copy of the legacy checkpoint kept: %s" % error)

    def _history_marked(self):
        """Whether the journal-history marker exists; any doubt counts as unmarked."""
        try:
            os.stat(self.journal_history_path)
            return True
        except OSError:
            return False

    def _recover_index(self):
        # The first accepted candidate is the one recovered; _finish_load
        # compares it with the replayed state (#41 D2). In an unmarked store
        # every candidate is evidence for the journal-origin proof: it is
        # selected in RAM, never promoted or discarded (#138 D11).
        self._index_on_flash = self._index_candidate = None
        def valid(path):
            try:
                with open(path, "r") as source:
                    value = ujson.loads(source.read())
                # Public legacy indexes still identify valid segments.
                accepted = (value.get("kind") == "survey_index" and
                            value.get("schema_version") in LEGACY_SCHEMA_VERSIONS + (
                                SCHEMA_VERSION,))
                if accepted and self._index_on_flash is None:
                    self._index_on_flash = value
                return accepted
            except OSError as error:
                if not error.args or error.args[0] != _ENOENT:
                    raise
                return False
            except (ValueError, TypeError, AttributeError):
                return False
        if self._history_marked():
            recover_json(self.index_path, valid, fs=os)
            return
        for candidate in (self.index_path, self.index_path + ".tmp",
                          self.index_path + ".previous"):
            if valid(candidate):
                self._index_candidate = candidate
                return

    async def _compact_rewrite_async(self, probe, unchanged, expected_event):
        """The optional point-store rewrite of a compaction, then the counter check.

        Invariant (#41 R-51, rc10 device incident): the point store may lose a
        line's records only when a checkpoint without that line is durable and
        is the one the next load uses. So the rewrite runs only here, after
        this compaction wrote and verified its checkpoint, and keeps exactly
        the lines of that verified checkpoint (probe). If its size stays
        unknown or the reserve refuses it, it is deferred to a later
        compaction and the caller completes normally (#41 D9, D10, D34)."""
        import uasyncio as asyncio
        active_lines = [line["id"] for project in self.projects
                        for line in project.get("lines", [])]
        verified = set(line["id"] for project in probe.projects
                       for line in project.get("lines", []))
        if set(active_lines) != verified:
            raise ValueError("Point-store rewrite refused: its lines differ from the "
                             "verified checkpoint.")
        if not self._repair_storage_bytes() and self.point_store.rewrite_needs_size():
            return self._defer_rewrite("storage size unknown")
        temporary = self.point_store.rewrite_temporary_bytes(active_lines)
        if not self.storage_capacity(temporary, force=True)["writable"]:
            return self._defer_rewrite("it would violate the flash reserve")
        await asyncio.sleep_ms(1)
        unchanged()
        phase = self._ticks_us()
        self.point_store.accept_verification(probe.point_store)
        await self.point_store.rewrite_async(active_lines, unchanged)
        self._pack_projects()
        self._profile_add("checkpoint_rewrite", phase)
        self._rewrite_pending = False
        self._verify_storage_bytes(expected_event)

    def _refuse_unresolved_durability(self):
        """No compaction may start while RAM and flash may disagree on points.

        A checkpoint written now could count points flash does not hold and
        replace the last usable one (#41 R-53, incident review 2). Raised
        before anything is written; one ERROR per episode."""
        store = self.point_store
        if self._latch[0] or store._latch[0]:
            raise OSError(_FENCED)
        if store.writer_uncertain or store.end_unknown or store.bytes_uncertain:
            if not self._durability_refusal_logged:
                self._durability_refusal_logged = True
                log("ERROR", "TRACK", "Compaction refused: point-store durability unresolved "
                    "(RAM and flash may disagree).")
            raise OSError("Point-store durability unresolved; compaction refused.")
        self._durability_refusal_logged = False

    def _defer_rewrite(self, reason):
        """Keep the point store as it is; the next regular compaction retries (#41 R-53).

        _rewrite_pending is a diagnostics gauge of this boot: it starts no
        compaction and is not reconstructed at load."""
        self.rewrite_deferrals += 1
        if not self._rewrite_pending:
            log("WARN", "TRACK", "Point-store rewrite deferred: %s. Flash of deleted lines "
                "is reclaimed later." % reason)
        self._rewrite_pending = True

    def _repair_active_references(self):
        project = self._project(self.active_project_id)
        if project is None:
            self.active_project_id = self.active_line_id = None
            return
        line = self._line(project, self.active_line_id)
        if line is None or line.get("state") == "finished":
            self.active_line_id = None

    def compact(self):
        """compact_async() run to completion without the service windows.

        For tools and tests outside the event loop; never from a running task."""
        import uasyncio as asyncio
        asyncio.run(self.compact_async(0))

    async def compact_async(self, service_ms=None):
        """Checkpoint in scheduler-sized phases while preserving sync semantics."""
        import uasyncio as asyncio
        if not self._loaded:
            raise ValueError("Survey storage is not loaded; compaction refused.")
        service_ms = CHECKPOINT_IO_SERVICE_MS if service_ms is None else service_ms
        self._refuse_unresolved_durability()
        if self._compacting:
            raise ValueError("Storage maintenance already in progress.")
        self._compacting = True
        try:
            while self.storage_readers:
                await asyncio.sleep_ms(20)
            expected_event = self._event_sequence
            expected_points = self.point_store._verification_state()
            self._write_checkpoint()
            expected_order = self._checkpoint_order
            covered_segment = self._checkpoint_segment

            def unchanged():
                if (self._event_sequence != expected_event or
                        self._checkpoint_order != expected_order or
                        self._checkpoint_segment != covered_segment or
                        self.point_store._verification_state() != expected_points):
                    raise ValueError("Checkpoint changed; remaining journal retained.")
            # Let complete socket request/response chains and UART draining run
            # before the next potentially slow flash commit.
            await asyncio.sleep_ms(service_ms)
            phase = self._ticks_us()
            self._write_index()
            self._profile_add("checkpoint_index", phase)
            await asyncio.sleep_ms(service_ms)
            phase = self._ticks_us()
            probe = type(self)(self.path, autoload=False, point_store_autoload=False)
            try:
                await probe.point_store.load_async(verified_store=self.point_store)
                checkpoint_started = self._ticks_us()
                verified_order = await probe._load_checkpoint_async(readonly=True)
                probe.point_store.scan_profile["checkpoint_load_us"] = elapsed_us(
                    checkpoint_started, self._ticks_us, fallback=False, clock_module=time)
                if verified_order != expected_order:
                    raise ValueError("Checkpoint verification failed; journal retained.")
                unchanged()
            finally:
                self.checkpoint_scan_profile = dict(probe.point_store.scan_profile)
                probe.point_store.close()
            self._profile_add("checkpoint_verify", phase)
            await asyncio.sleep_ms(1)
            unchanged()
            # Once the checkpoint and its point-store high-water mark have been
            # read back, covered journal segments are redundant. Releasing them
            # before the optional store rewrite materially lowers temporary flash
            # pressure while leaving the verified checkpoint and old store intact.
            # Revoke replay completeness durably before the first deletion.
            # Its order also excludes obsolete checkpoint fallback candidates.
            self._write_journal_history(False, expected_order)
            self._sync_journal(close=True)
            for number, path in self._segment_files(strict=True):
                unchanged()
                if number <= covered_segment:
                    step = time.ticks_ms()
                    try:
                        os.remove(path)
                        self._journal_sizes.pop(number, None)
                    except OSError: self._storage_bytes_valid = False
                    note_storage_step("journal_segment_remove", step)
                await asyncio.sleep_ms(1)
            await self._compact_rewrite_async(probe, unchanged, expected_event)
            await self._retire_reactivation_metadata(expected_event)
        except Exception:
            self._storage_bytes_valid = False
            raise
        finally:
            self._compacting = False
