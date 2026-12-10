# SPDX-License-Identifier: AGPL-3.0-only
"""The rc12 journal load, listings and index recovery, verbatim: the oracle of batch 6 (#138 AM-5).

Batch 6 (#136, #137) changes the journal replay, the shared row classifier
of the origin proof and the history fallback, the strict journal listings,
the index recovery of unmarked stores and the index refresh at load. Every
store outside the six intended changes must load exactly as V17.0.0-rc12
(959b2a8) loaded it: inside rc12_load() every Tracker runs the rc12 text of
those functions (docstrings as single-quoted strings, code unchanged), each
compiled with the globals of the module it came from, so the os/open/ujson
patches of a test apply to it as to the live code. No test discovery.
"""
import contextlib
from unittest import mock

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import tracking
import tracking.journal
import tracking.reactivation
import tracking.restore
from rc11_load_reference import _compile

_JOURNAL = r"""
class _Methods:
    def _journal_segments(self):
        '''The journal segments by number; numbers continue after the newest one.'''
        if self._checkpoint_segment:
            self._segment_number = max(self._segment_number,
                                       self._checkpoint_segment + 1)
        segments = self._segment_files()
        if segments:
            self._segment_number = max(self._segment_number, segments[-1][0])
        return segments

    def _replay_segment_steps(self, number, path, checkpoint_order):
        '''Replay one segment after the checkpoint; quarantine it if a record is malformed.'''
        if self._checkpoint_segment and number < self._checkpoint_segment:
            return
        try:
            if os.stat(path)[6] > SEGMENT_HARD_LIMIT_BYTES:
                os.rename(path, path + ".oversize")
                return
        except OSError:
            return
        try:
            with open(path, "r") as source:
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
            if malformed:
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

    def _finish_load(self, segments):
        '''Refresh a missing or stale index, settle a legacy conversion, restart map deltas.'''
        if (segments or self.projects) and self._index_stale():
            self._write_index()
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

    def _checkpoint_history(self):
        history = self._read_journal_history()
        if history and history["complete"]:
            if not self._journal_fallback_allowed(history, False):
                self._write_journal_history(False, self._checkpoint_order)
                return
            segments = []
            for number, path in self._segment_files():
                size, digest = self._journal_digest(path)
                segments.append([number, size, digest])
            self._write_journal_history(True, self._event_sequence, segments)
        elif history is None:
            # An old valid checkpoint may already be the only copy of metadata.
            self._write_journal_history(False, self._checkpoint_order)

    def _journal_fallback_allowed_steps(self, history, saw_checkpoint):
        if history is not None:
            if not history["complete"]:
                yield False; return
            for number, size, digest in history["segments"]:
                found = yield from self._journal_digest_steps(self._segment_path(number), size)
                if found != (size, digest):
                    yield False; return
                yield _SERVICE_PAUSE
            yield True; return
        segments = self._segment_files()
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
        finally: publication.close()
        yield True

    def _journal_origin_proven_steps(self, segments):
        '''Upgrade unmarked journal-only stores with contiguous durable orders.

        Since V15.8 vertices can live only in the point store. Merge both
        ordered streams without a point-sized set in RAM; a point removal
        alone cannot replace its metadata event. An index claiming a checkpoint
        rules out this upgrade path, even when journal segment 1 survives.
        Both streams are read in steps of at most four rows or 4 KiB (#134 D1).
        '''
        high_water = self.point_store.max_order
        try:
            with open(self.index_path, "r") as source:
                index = ujson.loads(source.read())
            if (index.get("kind") != "survey_index" or
                    int(index.get("checkpoint_order", 0)) != 0):
                return False
            high_water = max(high_water, int(index["global_sequence"]))
        except OSError:
            if self._present(self.index_path):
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
        '''(order, durable) of every journal record and line measurement; _STEP between rows.'''
        torn_tail = False
        for _number, path in segments:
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
                    if event.get("schema_version") not in LEGACY_SCHEMA_VERSIONS + (SCHEMA_VERSION,):
                        raise ValueError("Unknown journal schema.")
                    # The boundary comes at once: the other stream must not use
                    # a budget this row has filled.
                    if budget.after(len(raw)): yield _STEP
                    for measurement in (event.get("line") or {}).get("measurements") or []:
                        yield int(measurement["record_order"]), True
                    yield int(event["order"]), True

    def _recover_index(self):
        # The first accepted candidate is the one recovered; _finish_load
        # compares it with the replayed state (#41 D2).
        self._index_on_flash = None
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
        recover_json(self.index_path, valid, fs=os)

    async def compact_async(self, service_ms=None):
        '''Checkpoint in scheduler-sized phases while preserving sync semantics.'''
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
            for number, path in self._segment_files():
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
"""

_RESTORE = r"""
class _Methods:
    def _write_restore_commit(self, staging, attempt=None):
        '''Publish the verified staging: write, verify and rename the commit record.

        attempt: only the caller contract of #146 P-T (rc12 had no flag).'''
        for path in (staging.checkpoint_path, staging.index_path):
            os.stat(path)
        record = {"kind": "survey_restore_commit", "schema_version": 1,
                  "point_generation": self.point_store._next_generation(self.point_store.generation),
                  "point_segments": list(staging.point_store.segments),
                  "point_strings": list(staging.point_store.strings),
                  "staged_point_generation": staging.point_store.generation,
                  "journal_segments": [number for number, _path in staging._segment_files()],
                  "old_point_generation": self.point_store.generation,
                  "old_point_segments": list(self.point_store.segments)}
        temporary = self.restore_commit_path + ".tmp"
        with open(temporary, "w") as target: target.write(ujson.dumps(record))
        if self._read_restore_commit(temporary) != record:
            raise ValueError("Restore commit record verification failed.")
        if attempt is not None:
            attempt[0] = 1
        os.rename(temporary, self.restore_commit_path)
        return record

    def _restore_roll_forward_steps(self, record):
        '''Install a published restore; every step may be repeated after a reset.

        Each staged file is moved over its live name only while it still
        exists, live files the restore does not name are removed, and the
        record goes last, so boot can run this again from the start.
        '''
        staging = type(self)(self.path + ".restore", autoload=False,
                             point_store_autoload=False, point_store_geometry_cache=False)
        live = FlashPointStore(self.point_path, autoload=False, geometry_cache=False)
        generation = record["point_generation"]
        for number in record["point_segments"]:
            self._install_file(staging.point_store._segment_path(
                number, record["staged_point_generation"]), live._segment_path(number, generation))
            yield None
        live.strings = list(record["point_strings"])
        live._activate_manifest(generation, record["point_segments"])
        yield None
        wanted = record["journal_segments"]
        for number in wanted:
            self._install_file(staging._segment_path(number), self._segment_path(number))
            yield None
        for number, path in self._segment_files():
            if number not in wanted:
                # A kept old segment would replay into the restored survey.
                self._remove_present(path)
                yield None
        for target, source in ((self.index_path, staging.index_path),
                               (self.checkpoint_path, staging.checkpoint_path)):
            # A stale .tmp or .previous would be a fallback into the old survey.
            for stale in (target + ".tmp", target + ".previous"):
                self._remove_present(stale)
            self._install_file(source, target)
            yield None
        # Restore may replace a survey with a lower event order. Publish a
        # fence for this inventory before removing the commit record. Reading
        # the installed header also supports commits from older firmware that
        # staged no journal-history file. Every retry repeats this safely.
        with open(self.checkpoint_path, "r") as source:
            restored_order = int(ujson.loads(source.readline())["order"])
        self._write_journal_history(False, restored_order)
        yield None
        old = record["old_point_generation"]
        if old and old != generation:
            for number in record["old_point_segments"]:
                try: os.remove(live._segment_path(number, old))
                except OSError: pass
                yield None
        self._discard_restore_staging()
        # Never report success while the record stays: the next boot would
        # repeat the installation and drop everything recorded since.
        self._remove_present(self.restore_commit_path)
        yield None
"""

_REACTIVATION = r"""
def _record_steps(tracker, stage, metadata, summary):
    # The staged validation may end with a partial step: the digests start anew.
    yield _STEP
    project_id = metadata["project_id"]
    archive_id = metadata["id"]
    order = stage._event_sequence + 1
    unique = tracker._id("reactivation")
    metadata_path = tracker.reactivate_path + "-" + unique + ".checkpoint.json"
    while tracker._present(metadata_path):
        unique = tracker._id("reactivation")
        metadata_path = tracker.reactivate_path + "-" + unique + ".checkpoint.json"
    generation = tracker.point_store.generation or max(1, stage.point_store.generation or 1)
    next_number = max(tracker.point_store.segments or [0]) + 1
    points = []
    for number in stage.point_store.segments:
        next_number = tracker.point_store._free_segment_number(generation, next_number)
        if next_number > MAX_POINT_SEGMENT:
            raise ValueError("Point segment range exhausted; optimize storage before reactivation.")
        digest = None
        steps = _digest_steps(tracker, stage.point_store._segment_path(number))
        try:
            for value in steps:
                if value is None: yield None
                else: digest = value
        finally: steps.close()
        points.append([number, next_number, digest]); next_number += 1
    metadata_digest = list((yield from tracker._journal_digest_steps(stage.checkpoint_path)))
    journal_number = max([n for n, _p in tracker._segment_files()] + [tracker._segment_number]) + 1
    record = {"kind": "survey_reactivation", "version": 1, "phase": "committed",
              "archive_id": archive_id, "project_id": project_id, "order": order,
              "generation": generation, "staged_generation": stage.point_store.generation,
              "base_segments": list(tracker.point_store.segments),
              "segments": list(tracker.point_store.segments) + [p[1] for p in points],
              "strings": list(stage.point_store.strings), "points": points,
              "metadata_id": unique, "metadata_digest": metadata_digest,
              "journal_segment": journal_number,
              "legacy_values_skipped": summary["legacy_values_skipped"]}
    yield record
"""

_RC12_JOURNAL = _compile(_JOURNAL, tracking.journal)
_RC12_RESTORE = _compile(_RESTORE, tracking.restore)
_RC12_REACTIVATION = _compile(_REACTIVATION, tracking.reactivation)
JOURNAL_METHODS = ('_journal_segments', '_replay_segment_steps', '_finish_load', '_checkpoint_history', '_journal_fallback_allowed_steps', '_journal_origin_proven_steps', '_journal_orders', '_recover_index', 'compact_async')
RESTORE_METHODS = ('_write_restore_commit', '_restore_roll_forward_steps')


@contextlib.contextmanager
def rc12_load():
    """Every Tracker lists, replays, recovers its index and compacts with the rc12 code."""
    patches = [mock.patch.object(tracking.Tracker, name, _RC12_JOURNAL[name])
               for name in JOURNAL_METHODS]
    patches += [mock.patch.object(tracking.Tracker, name, _RC12_RESTORE[name])
                for name in RESTORE_METHODS]
    patches.append(mock.patch.object(tracking.reactivation, "_record_steps",
                                     _RC12_REACTIVATION["_record_steps"]))
    with contextlib.ExitStack() as stack:
        for patch in patches: stack.enter_context(patch)
        yield


__all__ = ["JOURNAL_METHODS", "RESTORE_METHODS", "rc12_load"]
