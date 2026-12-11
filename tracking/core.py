# SPDX-License-Identifier: AGPL-3.0-only
"""The Tracker: construction, start-up, projects and storage capacity, composed of the tracking mixins."""
import os
import time
from pointstore import FlashPointStore, FlashSequence
from fsutil import STEP as _STEP, STEP_OVERSIZED, note_storage_step
from cfg import log
from tracking.common import (CHECKPOINT_IO_SERVICE_MS, FLASH_RECHECK_WRITES, IO_STATVFS,
                             STATVFS_RETRY_MS, _retry_wait,
                             MAX_FEATURES, MAX_PROJECTS,
                             MIN_FLASH_RESERVE_PERCENT, OPERATIONAL_FLASH_HEADROOM_BYTES,
                             RESTORE_SERVICE_MS, TRACK_CHECKPOINT_FILE, TRACK_FILE,
                             TRACK_INDEX_FILE, _add_time_fields, _now_seconds, _profile_id)
from tracking.guards import (ArchiveIndexUnavailable, MeasurementRejected,
                             StorageReserveError, SurveyLoadError, _MaintenanceGuard,
                             _ReaderGuard, _new_inventory_epoch)
from tracking.frames import FrameAssignmentMixin, _effective_frame, _height_fields
from tracking.validation import _SERVICE_PAUSE, _clean_text, _validate_coordinate
from tracking.fixes import (_configured_antenna_height_mm, _gate_current, _ntrip_mount,
                            _reference_frame, _reference_frame_epoch, quality_check)
from tracking.model import ACTIVITY_EVENTS, EVENT_HANDLERS, MAP_CHANGE_BUILDERS, _event_activity
from tracking.journal import JournalMixin
from tracking.archive import ArchiveMixin
from tracking.restore import RestoreMixin
from tracking.summary import SummaryMixin
from tracking.exports import ExportMixin
from tracking.recording import RecordingMixin


# The characters of an identifier's digits as constants, so they are interned:
# indexing a digit then allocates nothing (MicroPython makes a one-character
# string through the qstr pool). Any other character is never indexed: _hex_count
# tells digits from it by counting (R-69).
_ID_CHARS = ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
             "a", "b", "c", "d", "e", "f", "-")
_HEX_CHARS = _ID_CHARS[:16]
_HEX_DIGITS = "".join(_HEX_CHARS)


# What a refused project creation tells the user (#133 R-69); the API codes stay.
_NO_PROJECT = ("%s; no project was created. Restart the device; if it persists, "
               "download a backup and contact support.")


def _hex_count(value, start, end):
    """How many lower-case hex digits value holds in [start, end); allocates nothing."""
    count = 0
    for digit in _HEX_CHARS:
        count += value.count(digit, start, end)
    return count


def _hex4(value, start):
    """The four lower-case hex digits of value at start as a small int, else -1."""
    result = 0
    for index in range(start, start + 4):
        digit = _HEX_DIGITS.find(value[index])
        if digit < 0:
            return -1
        result = result * 16 + digit
    return result


class Tracker(RecordingMixin, JournalMixin, FrameAssignmentMixin, ArchiveMixin, RestoreMixin,
              SummaryMixin, ExportMixin):
    def __init__(self, path=TRACK_FILE, autoload=True, max_features=None,
                 point_store_autoload=True, point_store_geometry_cache=True):
        self._init_storage_paths(path)
        # None intentionally follows the module limit at call time; host tests and
        # release gates patch MAX_FEATURES. Only isolated benchmark stores pin an
        # instance-specific limit.
        self.max_features = (None if max_features is None else max(1, int(max_features)))
        # What the last boot repaired; main.py publishes it in /status stats.
        self.storage_recovery = {"restore": None, "unreferenced_point_files": 0,
                                 "unreferenced_point_bytes": 0}
        self._point_store_geometry_cache = bool(point_store_geometry_cache)
        self.point_store = FlashPointStore(self.point_path, autoload=point_store_autoload,
                                          geometry_cache=self._point_store_geometry_cache)
        self._point_store_loaded = point_store_autoload
        self._replaying = False
        self._segment_number = 1
        self.projects = []
        self.profiles = {}
        self._last_profile_limits = None
        self._last_profile_id = None
        self.archives = []
        self.active_project_id = None
        self.active_line_id = None
        # RAM only (#128 D40): moved by every append of a project or line event and
        # by an inventory exchange, so a waiting capture sees A->B->A and pause->resume.
        self.project_generation = 0
        self.line_generation = 0
        self.auto_distance_m = 1.0
        self._init_runtime_state()
        self.inventory_epoch = _new_inventory_epoch()
        self.boot_id = self.inventory_epoch  # Stable while inventory epochs can change.
        # RAM only: which request created a recent point (#21c); empty after a restart or an inventory exchange.
        self._request_tags = []
        # A function returning the steps a survey restore runs before it publishes (stakeout WP4).
        self.before_restore_publish = None
        # The stakeout listing to try again before a project id while it was unavailable (#133).
        self._names_retry = None
        self._loaded = False
        # Set by main.tracking_startup_task (#138 D8, R-70): its attempts so far, and
        # the attempt that beats in its final error (0 otherwise). The raw store
        # export is offered only then (raw_export_refusal).
        self.load_attempts = 0
        self.final_load_failure = 0
        # The load step running now and whether a checkpoint candidate failed
        # its deficit check: load_cause names a failed load from them (#134 D2).
        self._load_step, self._load_behind = None, False
        # (event, validated candidate) for the project_reactivated handler.
        self._prepared_reactivation = None
        # ms the last load waited in its runner's loop turns (tracking_startup.yield_ms).
        self.load_yield_ms = 0
        if autoload:
            self.initialize()

    def _init_storage_paths(self, path):
        """Set file names only; reset can project staging names without a store."""
        self.path = path
        self.index_path = (TRACK_INDEX_FILE if path == TRACK_FILE
                           else path + ".index.json")
        self.checkpoint_path = (TRACK_CHECKPOINT_FILE if path == TRACK_FILE
                                else path + ".checkpoint.json")
        self.journal_history_path = path + ".journal-history.json"
        self.reactivate_path = path + ".reactivate"
        self.segment_prefix = path + ".segment-"
        self.point_path = path + ".points-v1.jsonl"
        # A restore stages a complete store under path + ".restore" and is
        # published by renaming this record into place (_write_restore_commit).
        self.restore_commit_path = path + ".restore.commit.json"
        self.archive_dir = path + ".archives"
        self.archive_index_path = self.archive_dir + "/index.json"

    def _init_runtime_state(self):
        """The state a new tracker starts with: counters, caches, profiling, guards, queues."""
        self._id_second, self._sequence, self._id_limit, self.duplicate_ids = 0, 0, 0, 0  # #133 D7
        self._event_sequence = 0
        self._checkpoint_order = 0
        self._checkpoint_segment = 0
        self._checkpoint_offset = 0
        self._init_storage_counters()
        self._reactivation_receipts = {}
        self._reactivation_recovered = False
        # Set when a load converted schema <= 4 data (checkpoint or journal);
        # the load then schedules one checkpoint so the next boot reads schema 5.
        self._legacy_loaded = False
        self._legacy_copy_source = None
        self._index_dirty_since = None
        self.last_append_ms = self.max_append_ms = 0
        # Field-diagnostics window since the last diagnostics_sample(): automatic
        # appends, their longest, those over 1 s, the longest background checkpoint.
        self._diagnostics_window = [0, None, 0, None]
        # Observer of line pauses and resumes (#126): main.py sets it to the field
        # recorder's event(kind, data), so tracking never imports the recorder.
        # Its exceptions and the reports it triggers by re-entering the tracker
        # are dropped and counted in event_hook_errors (_notify).
        self.on_event = None
        self.event_hook_errors = 0
        self._notifying = False   # a report is being delivered (no nested reports)
        self.append_profile_us = dict((name, 0) for name in
            ("json_encode", "journal_write", "journal_flush",
             "pointstore_write", "pointstore_flush", "statvfs",
             "quality_check", "profile_calculation", "index", "checkpoint"))
        self.append_profile_count = 0
        self.append_profile_max_us = {}
        self.checkpoint_scan_profile = {}
        self._storage_sample = None
        self._storage_budget_used = 0
        self._writes_until_flash_check = 0
        self.point_store.reserve_check = self._pointstore_rotation_allowed
        self.point_store.flush_hook = self._note_point_flush
        self._latch, self._owner, self._trip, self.point_store._owner = [0, 0], self, None, self  # #138 2a fence
        self._status_cache = None
        # Set when an archive index publication had an unknown outcome and the
        # index could not be read back: archive mutations re-read it first (#91).
        self.archives_unverified = False
        self._status_last_recorded_at = None
        self._map_changes = []
        self._map_change_floor = 0
        self._project_activity = {}
        self._line_lengths = {}
        # Frame tally per project id: {frame_text: count} over its line vertices
        # and object points. An entry that exists is exact; a missing one is
        # rebuilt from the current line summaries on first read (_project_frame_tally);
        # restore clears it.
        self._project_frames = {}
        # Fingerprint of each project's frame assignment (_assignment_token):
        # {project_id: [assignment, token]}, valid while the project holds that
        # very assignment object (assignments are replaced, never changed).
        # Deleting or archiving a project drops its entry; load and restore
        # empty it.
        self._frame_tokens = {}
        self._pending_fixes = []
        self.storage_busy = False
        # Entered maintenance guards (nested ones included); storage_busy follows it.
        self._maintenance_depth = 0
        # Set when a published restore could not be installed: the survey in
        # memory is the old one, and only the next boot may write the store.
        self._install_pending = False
        # Why the last start-up recovery failed, for /status tracking_startup.
        self.startup_error = None
        self.storage_readers = 0
        self._compacting = False
        self._batch_restore = False
        self._journal_writer = None
        self._journal_writer_path = None
        self._journal_pending = 0
        self._journal_writer_bytes = 0
        self.operation_progress = {"operation": None, "state": "idle",
                                   "processed": 0, "total": 0,
                                   "error": None}
        self._last_queued_epoch = None
        self._last_queued_coordinate = None

    def _init_storage_counters(self):
        """Index lag and storage accounting (#41)."""
        # Events since the last index publication (the true index lag, #41 D31).
        self._index_dirty_events = 0
        # persistence.pending_index_events: the pre-#41 arithmetic (#41 D4).
        self._pending_point_events = 0
        self.index_writes = 0
        # The recovered index, and in an unmarked store the candidate's path (#138 D11).
        self._index_on_flash = self._index_candidate = None
        # The running storage-bytes counter (#41 D7): journal segment sizes by
        # number and the index size; the point store keeps its own components.
        self._journal_sizes = {}
        self._index_bytes = 0
        self._storage_bytes_valid = True
        self.storage_bytes_resyncs = 0
        self._storage_repair_at = None
        # Per-sample maxima in ms (IO_SLOTS order) and index writes at the last sample.
        self._io_window = [None, None, None, None, None]
        self._index_writes_sampled = 0
        # A point-store rewrite a compaction deferred (#41 D34).
        self._rewrite_pending = False
        self.rewrite_deferrals = 0
        self._checkpoint_dirty_events = 0
        # Failed flash samples in a row, the last one's ticks_ms, and whether the
        # free space is unknown (writes are refused until a sample succeeds).
        self._sample_failures, self._sample_failed_at, self._reserve_unknown = 0, None, False
        self._durability_refusal_logged = False

    def __del__(self):
        try: self._sync_journal(close=True)
        except Exception: pass
        try: self.point_store.close()
        except Exception: pass

    def close(self):
        """Attempt both storage-owner closures, preserving the first failure."""
        failure = None
        try: self._sync_journal(close=True)
        except Exception as error: failure = error
        try: self.point_store.close()
        except Exception:
            if failure is None: raise
        if failure is not None: raise failure

    def reader(self):
        """async with tracker.reader(): read the survey; refused during maintenance."""
        return _ReaderGuard(self)

    def maintenance(self, reason, progress=None, parent=None, allow_recording=False):
        """async with tracker.maintenance(reason) as job: exclusive storage work."""
        return _MaintenanceGuard(self, reason, progress, parent, allow_recording)

    def is_loaded(self):
        return self._loaded

    def is_install_pending(self):
        return self._install_pending

    def maintenance_active(self):
        return bool(self.storage_busy or self._compacting)

    def pending_count(self):
        return len(self._pending_fixes)

    def has_open_recording(self):
        """An open line (paused included) or queued fixes not yet written."""
        return bool(self.active_line_id or self._pending_fixes)

    def active_line(self):
        return self._line(self._project())

    def operation_snapshot(self):
        return dict(self.operation_progress)

    async def load_without_recovery_async(self):
        """Read point store, checkpoint and journal as stored: no restore
        recovery, no archives, and the tracker stays not loaded."""
        if not self._point_store_loaded:
            await self.point_store.load_async()
            self._point_store_loaded = True
        self._replaying = True
        try:
            await self._run_steps_async(self._load_steps())
        finally:
            self._replaying = False

    @staticmethod
    async def _run_steps_async(steps, pause_ms=CHECKPOINT_IO_SERVICE_MS, beat=False,
                               waited=None):
        """Drive load or verification steps in the event loop; the last result item.

        One loop turn (1 ms) after every _STEP, so no step holds the loop
        longer than its four rows or 4 KiB (#134 D1); pause_ms after a
        _SERVICE_PAUSE; one turn per sixteen other items. With beat, the
        tracking heartbeat is fed at every turn; waited[0] adds the ms spent
        in those turns."""
        import uasyncio as asyncio
        if beat:
            from state import app
        result, index = None, 0
        try:
            for item in steps:
                if item is _SERVICE_PAUSE:
                    wait = pause_ms
                elif item is _STEP or index % 16 == 0:
                    wait = 1
                else:
                    wait = 0
                if item is not None and item is not _SERVICE_PAUSE and item is not _STEP:
                    result = item
                index += 1
                if wait:
                    if beat: app.beat("tracking")
                    if waited is None:
                        await asyncio.sleep_ms(wait)
                    else:
                        started = time.ticks_ms()
                        await asyncio.sleep_ms(wait)
                        waited[0] += max(0, time.ticks_diff(time.ticks_ms(), started))
        finally: steps.close()
        return result

    def _register_profile(self, measurement):
        phase = self._ticks_us()
        quality = measurement.get("quality") or {}
        limits = quality.pop("limits", None)
        profile_id = measurement.get("profile_id")
        if limits:
            profile_id = self._profile_for_limits(limits, profile_id)
            self.profiles[profile_id] = {"id": profile_id, "version": 1,
                                         "limits": limits}
        if profile_id:
            measurement["profile_id"] = profile_id
        self._profile_add("profile_calculation", phase)
        return measurement

    def _reset_profile_cache(self):
        # Whenever the profile table is replaced: the cached ID may name a profile
        # the new table holds under another (legacy) ID or not at all.
        self._last_profile_limits = None
        self._last_profile_id = None

    def _profile_for_limits(self, limits, preferred=None):
        """The profile ID for limits; an existing profile with these limits wins.

        A measurement that already names a profile with exactly these limits
        (a restored backup) keeps that ID. Otherwise the canonical ID is used
        unless the table holds the limits under another ID (a legacy hash-order
        ID), which is reused so one set of limits stays one profile. The table
        holds a handful of entries and is scanned only when the limits change.
        """
        known = self.profiles.get(preferred) if preferred else None
        if known and known.get("limits") == limits:
            return preferred
        if limits == self._last_profile_limits and self._last_profile_id:
            return self._last_profile_id
        profile_id = _profile_id(limits)
        if profile_id not in self.profiles:
            for other_id, profile in self.profiles.items():
                if profile.get("limits") == limits:
                    profile_id = other_id
                    break
        self._last_profile_limits = dict(limits)
        self._last_profile_id = profile_id
        return profile_id

    def _map_profiles(self, profile_ids):
        """The stored limits of each referenced profile, keyed by profile id."""
        table = {}
        for profile_id in profile_ids:
            profile = self.profiles.get(profile_id)
            if profile and isinstance(profile.get("limits"), dict):
                table[profile_id] = dict(profile["limits"])
        return table

    def _expand_measurement(self, measurement):
        result = dict(measurement)
        quality = dict(result.get("quality") or {})
        profile = self.profiles.get(result.get("profile_id"))
        if profile:
            quality["limits"] = dict(profile["limits"])
        result["quality"] = quality
        return result

    def _export_measurement(self, measurement, coordinate=None, assignment=None):
        """The expanded measurement for an export: an unknown frame reads "unknown".

        The derived time fields (recorded_at_utc, clock_unsynced) are added.

        Storage keeps None for an unknown reference frame (the NDJSON backup
        emits that stored value); GeoJSON and CSV print text instead. With the
        stored ``coordinate`` the derived height fields are added too; its third
        value is the MSL height of the antenna phase centre. ``assignment`` is
        the project's frame assignment for a measurement in its scope; the
        frame, epoch and reference_frame_source follow _effective_frame.
        """
        result = self._expand_measurement(measurement)
        # Falsy, not just None: an empty string from a hand-edited backup reads
        # the same as a missing frame in every export (and in the tally).
        frame, epoch, source = _effective_frame(measurement, assignment)
        result["reference_frame"], result["reference_frame_source"] = frame, source
        if source == "assigned" or "reference_frame_epoch" in result:
            # An assigned frame always comes with its epoch, even an empty one.
            result["reference_frame_epoch"] = epoch
        if coordinate is not None:
            result.update(_height_fields(result, coordinate[2]))
        return _add_time_fields(result)

    def _pack_line(self, line):
        coordinates = line.get("coordinates") or ()
        measurements = line.get("measurements") or ()
        if not isinstance(coordinates, FlashSequence):
            for coordinate, measurement in zip(coordinates, measurements):
                measurement = self._register_profile(dict(measurement))
                order = int(measurement.get("record_order", 0))
                if order <= self.point_store.max_order:
                    continue
                self.point_store.append(order, line["id"], coordinate, measurement)
        line["coordinates"], line["measurements"] = self.point_store.sequences(line["id"])
        return line

    def _pack_projects(self):
        for project in self.projects:
            for line in project.get("lines", []):
                self._pack_line(line)
            for point in project.get("points", []):
                if isinstance(point.get("measurement"), dict):
                    point["measurement"] = self._register_profile(point["measurement"])

    def initialize(self):
        if not self._loaded:
            self._load_step = "restore"
            outcome = self._finish_steps(self._recover_restore_steps())
            self._reopen_point_store_after(outcome)
            if not self._point_store_loaded:
                self._load_step = "point_store"
                self.point_store.load()
                self._point_store_loaded = True
            self._refuse_unlisted_points()
            self._load()
            self._load_step = "after_load"
            self._remove_unreferenced_points(outcome)
            self._load_archives_at_start()
            for _ in self._high_water_steps(): pass
            self._loaded = True
        return self

    def _reopen_point_store_after(self, outcome):
        # A store autoloaded in __init__ predates a restore completed since.
        if (outcome == "completed" or self._reactivation_recovered) and self._point_store_loaded:
            self.point_store.close()
            self.point_store = FlashPointStore(self.point_path, autoload=False,
                                              geometry_cache=self._point_store_geometry_cache)
            self.point_store.reserve_check = self._pointstore_rotation_allowed
            self.point_store.flush_hook = self._note_point_flush
            self.point_store._owner, self.point_store._trip = self, self._trip
            self._point_store_loaded = False

    def _refuse_unlisted_points(self):
        """rc21 Part M (#153): point data without an accepted file list fails the load.

        Runs after the restore and reactivation recovery and the point-store load, before
        the journal is read: no writer is open and the sweep has not run, so every point
        file stays as it is and the raw download is offered."""
        self._load_step = "point_store"
        if self.point_store.unlisted_data():
            raise SurveyLoadError("point_manifest_unusable", "Point-store file list is "
                                  "missing or unreadable while point files exist; survey "
                                  "storage remains unavailable; files retained.")

    def _remove_unreferenced_points(self, outcome):
        for _ in self._remove_unreferenced_points_steps(outcome): pass

    def _remove_unreferenced_points_steps(self, outcome):
        """Release segment files no manifest names (boot only, see remove_unreferenced)."""
        removed = [0, 0]
        sweep = self.point_store.remove_unreferenced_steps(removed)
        try:
            for _ in sweep: yield None
        finally: sweep.close()
        files, size = removed
        quarantine = self.point_store.quarantine()
        self.storage_recovery = {"restore": outcome, "unreferenced_point_files": files,
                                 "unreferenced_point_bytes": size,
                                 "quarantined_point_files": quarantine and quarantine["files"],
                                 "quarantined_point_bytes": quarantine and quarantine["bytes"]}
        if files:
            log("INFO", "TRACK", "Removed %d unreferenced point-store files (%d bytes)." %
                (files, size))
        if quarantine:
            log("WARN", "TRACK", "Point store was recovered from a fallback manifest; "
                "%d unnamed point-store files (%d bytes) are kept until %s is removed." %
                (quarantine["files"], quarantine["bytes"], self.point_store.quarantine_path))

    async def initialize_async(self, reconcile=None, names=None):
        """Recover before accepting mutations, while radio and HTTP keep running.

        reconcile, if given, is an async callable awaited with the tracker
        after the recovery and the archives and before the survey counts as
        loaded (main: the stakeout store's reconcile_deletions); its errors
        are logged and never keep the survey from loading. It does not run
        when the recovery fails. The names it returns (the stakeout root
        listing) are identifier evidence: the high-water mark (#133 D7) is
        computed after it, before the survey counts as loaded. When it gives
        None (or fails), that evidence is unavailable: names, if given, lists
        the root again before the next project id (create_project, R-68)."""
        import uasyncio as asyncio
        from state import app
        if self._loaded:
            return self
        # Even an empty store performs recovery lookups and creates its journal
        # completeness fence. Record-count batching alone never serviced that
        # path; give slow flash phases a full receiver/service turn as well.
        app.beat("tracking")
        await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
        outcome = None
        self._load_step = "restore"
        recovery = self._recover_restore_steps()
        try:
            # Also service recovery lookups/listings when there is no work.
            for item in recovery:
                if item is not None and item is not _SERVICE_PAUSE and item is not _STEP:
                    outcome = item
                app.beat("tracking")
                await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
        finally: recovery.close()
        self._reopen_point_store_after(outcome)
        if not self._point_store_loaded:
            self._load_step = "point_store"
            await self.point_store.load_async()
            self._point_store_loaded = True
        self._refuse_unlisted_points()
        app.beat("tracking")
        await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
        self._replaying = True
        try:
            waited = [0]
            try:
                await self._run_steps_async(self._load_steps(), beat=True, waited=waited)
            finally:
                app.stats["tracking_load_oversized_rows"] = STEP_OVERSIZED[0]
                self.load_yield_ms = waited[0]
            self._load_step = "after_load"
            # One remove per step: a sweep after an aborted rewrite can face
            # dozens of segment files.
            sweep = self._remove_unreferenced_points_steps(outcome)
            try:
                for _ in sweep:
                    app.beat("tracking")
                    await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
            finally: sweep.close()
            app.beat("tracking")
            await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
            self._load_archives_at_start()
            app.beat("tracking")
            await asyncio.sleep_ms(CHECKPOINT_IO_SERVICE_MS)
        finally:
            self._replaying = False
        await self._evidence_at_start_async(reconcile, names)
        self._loaded = True
        return self

    async def _evidence_at_start_async(self, reconcile, names):
        """The start-up reconcile, then the high-water pass over all evidence (#133 D7)."""
        from state import app
        listed = ()
        if reconcile is not None:
            try:
                listed = await reconcile(self)
            except Exception as error:
                listed = None
                log("WARN", "TRACK", "Start-up reconciliation failed: %s" % error)
            if listed is None:
                listed, self._names_retry = (), names
        waited = [self.load_yield_ms]
        try:
            await self._run_steps_async(self._high_water_steps(listed), beat=True,
                                        waited=waited)
        finally:
            self.load_yield_ms = waited[0]
        app.stats["tracking_duplicate_ids"] = self.duplicate_ids

    def set_storage_trip(self, trip):
        """The production trip (main.py: cfg.storage_trip) for this tracker and its store.

        Staging, probe and benchmark trackers never get one (#138 2a)."""
        self._trip = trip
        self.point_store._trip = trip

    def load_cause(self, error):
        """The tracking_startup cause of a failed load: that of the first failing step.

        Causes (#134 D2): history_marker_invalid, journal_unsupported_format,
        journal_unreadable, journal_segment_oversize (#136),
        point_store_unreadable, point_manifest_unusable (rc21: point data without an
        accepted point-file list), point_store_behind_checkpoint,
        checkpoint_unusable, journal_replay_failed, recovery_needs_space (rc21: a
        recovery write of the load found no free flash) and unexpected for
        everything else. A deficit found during checkpoint selection wins over
        a journal read or size failure that follows it."""
        cause = getattr(error, "cause", None)
        if cause in ("journal_unreadable", "journal_segment_oversize") and self._load_behind:
            # A checkpoint candidate failed its deficit check first (#134 D2).
            return "point_store_behind_checkpoint"
        if cause:
            return cause
        step = self._load_step
        if step == "checkpoint":
            return ("point_store_behind_checkpoint" if self._load_behind else
                    "checkpoint_unusable")
        if step == "replay":
            return "journal_replay_failed"
        if step == "point_store" and isinstance(error, OSError):
            return "point_store_unreadable"
        return "unexpected"

    def _project(self, project_id=None):
        wanted = project_id or self.active_project_id
        for project in self.projects:
            if project["id"] == wanted:
                return project
        return None

    def _line(self, project, line_id=None):
        wanted = line_id or self.active_line_id
        if not project:
            return None
        for line in project["lines"]:
            if line["id"] == wanted:
                return line
        return None

    def _apply(self, event):
        """Apply one journal event: live, on replay and in a restore's staging store."""
        kind = event.get("event")
        # Only a text kind indexes the tables; any other value is an unknown kind.
        known = kind if isinstance(kind, str) else None
        handler = EVENT_HANDLERS.get(known)
        if handler is not None and handler(self, event) is False:
            return
        project_id, activity = _event_activity(kind, event)
        if project_id and activity is not None and kind in ACTIVITY_EVENTS:
            self._project_activity[project_id] = int(activity)
        if self._replaying:
            return
        builder = MAP_CHANGE_BUILDERS.get(known)
        change = builder(self, event) if builder is not None else None
        if change is not None:
            self._record_map_change(change, event)
        self._status_cache = None

    def _record_map_change(self, change, event):
        """Publish one live map change; past 128 the oldest goes and raises the floor."""
        change["revision"] = int(event.get("order", self._event_sequence))
        self._map_changes.append(change)
        if len(self._map_changes) > 128:
            removed = self._map_changes.pop(0)
            self._map_change_floor = removed["revision"]

    def _reset_map_changes(self, floor):
        """Drop the live map changes; a client behind floor reloads the full map."""
        self._map_changes = []
        self._map_change_floor = floor

    def _id(self, prefix):
        """prefix-<second>-<counter> above every identifier in evidence (#133 D7).

        O(1), no loop and no store access: the clock's second with a random
        counter start when it is above the high-water mark, else the mark's
        next counter, carried into the next second after ffff. The mark
        advances with every identifier issued."""
        now = int(time.time()) & 0xffffffff
        if self._id_limit == 1:
            self._id_limit_error("evidence at the format limit is ignored")
        second = self._id_second
        if now > second:
            self._id_second, self._sequence = now, self._id_start()
        elif self._sequence < 0xffff:
            self._sequence += 1
        elif second < 0xfffffffc:
            self._id_second, self._sequence = second + 1, 0
        else:
            self._id_exhausted(now)
        return "%s-%08x-%04x" % (prefix, self._id_second, self._sequence)

    def _id_limit_error(self, what):
        """The one ERROR of a boot about the format limit (_id_limit 2 or 3 after it)."""
        if self._id_limit < 2:
            self._id_limit = 2
            log("ERROR", "TRACK", "Identifier high-water mark at the format limit: %s." % what)

    def _id_exhausted(self, now):
        """The next id would enter the ignored range (fffffffd and above, R-69).

        Only corrupt evidence gets the mark to fffffffc-ffff. Switch once to the
        clock with a random counter start; from then on evidence is ignored for
        this boot (_id_limit 3, _adopt_evidence), so the identifiers stay
        monotonic. They may meet evidence adopted later in this boot."""
        self._id_limit_error("identifiers follow the clock for the rest of this boot")
        self._id_limit = 3
        self._id_second, self._sequence = now, self._id_start()

    def _id_start(self):
        """The random counter start of the first identifier in a new second (#133 D7)."""
        raw = os.urandom(2)
        return raw[0] << 8 | raw[1]

    def _note_id(self, value, suffix=None):
        """Raise the evidence maximum (_ev) to value if it is a larger identifier.

        prefix-%08x-%04x only (before suffix, when value ends with it); any
        other value, a non-string included, is no evidence. Allocates nothing:
        small ints only (the second as two halves), and the characters read
        are interned (_ID_CHARS). The only reader of an identifier's fields:
        it orders identifiers and never compares a second with the clock."""
        if type(value) is not str:
            return
        end = len(value)
        if suffix is not None and value.endswith(suffix):
            end -= len(suffix)
        if end < 15 or not value.startswith("-", end - 14) or not value.startswith("-", end - 5):
            return
        if _hex_count(value, end - 13, end) != 12:
            return                           # before any character is indexed
        high, low, counter = _hex4(value, end - 13), _hex4(value, end - 9), _hex4(value, end - 4)
        if high < 0 or low < 0 or counter < 0:
            return
        if high == 0xffff and low >= 0xfffd:
            if self._id_limit == 0:
                self._id_limit = 1           # corrupt: no evidence; _id logs it once
            return
        best = self._ev
        if high > best[0] or (high == best[0] and (low > best[1] or (
                low == best[1] and counter > best[2]))):
            best[0], best[1], best[2] = high, low, counter

    def _evidence_steps(self, projects=(), archives=(), receipts=None, store=None, names=()):
        """Note every identifier in evidence into _ev (#133 D7); one None per identifier.

        RAM only: projects with their lines and assets, archive-index entries
        (archive and project ids), reactivation receipts (keys and values),
        point-store line keys (offsets and segment_lines) and names (the
        stakeout project folders the start-up reconcile listed, ".deleting"
        aside). Computes the maximum and nothing else (R-68): no set, no copy,
        nothing hashed, so it allocates nothing proportional to the store."""
        # self._note_id(...) directly: a bound method in a local would be allocated.
        for project in projects:
            self._note_id(project.get("id"))
            yield None
            for line in project.get("lines") or ():
                self._note_id(line.get("id"))
                yield None
            for point in project.get("points") or ():
                self._note_id(point.get("id"))
                yield None
        if type(archives) is not list and type(archives) is not tuple:
            archives = ()                    # the index lists unchecked, the list too
        for entry in archives:
            if type(entry) is dict:
                self._note_id(entry.get("id")); self._note_id(entry.get("project_id"))
            yield None
        if receipts:
            for key in receipts:
                self._note_id(key); self._note_id(receipts[key])
                yield None
        if store is not None:
            for key in store.offsets:
                self._note_id(key)
                yield None
            segments = store.segment_lines
            for number in segments:
                for key in segments[number]:
                    self._note_id(key)
                    yield None
        if type(names) is not list and type(names) is not tuple:
            names = ()                       # what a start-up hook returned
        for name in names:
            self._note_id(name, ".deleting")
            yield None

    def _adopt_evidence(self):
        """Raise the high-water mark to the evidence maximum (_ev) and clear it."""
        best = self._ev
        second, counter = best[0] << 16 | best[1], best[2]
        best[0] = best[1] = best[2] = 0
        if self._id_limit == 3:
            return                           # the format was exhausted this boot
        if second > self._id_second or (second == self._id_second and counter > self._sequence):
            self._id_second, self._sequence = second, counter

    def _high_water_steps(self, names=()):
        """The load's pass over every identifier in evidence; then the mark is raised."""
        self._ev = [0, 0, 0]
        yield from self._evidence_steps(self.projects, self.archives,
                                        self._reactivation_receipts, self.point_store, names)
        self._adopt_evidence()

    def _raise_high_water(self, project):
        """Raise the mark at once over the identifiers of one adopted project."""
        self._ev = [0, 0, 0]
        for _ in self._evidence_steps((project,)): pass
        self._adopt_evidence()

    @staticmethod
    def _reusable_verdict(fix):
        """A copy of the verdict enqueue_fix attached to fix, None when void.

        The verdict holds while the gate limits it was judged under are still
        the current ones (same _gate_current() generation). A copy, because
        _register_profile pops the limits of the stored measurement and the
        verdict is shared with the gate cache and the fix listener."""
        verdict = fix.get("_verdict")
        if not verdict or verdict[0] != _gate_current()[0]:
            return None
        quality = verdict[1]
        return dict(quality, reasons=list(quality["reasons"]),
                    limits=dict(quality["limits"]))

    def _measurement(self, fix, allow_rejected=False):
        phase = self._ticks_us()
        quality = self._reusable_verdict(fix)
        if quality is None:
            quality = quality_check(fix)
        self._profile_add("quality_check", phase)
        if not quality["accepted"] and not allow_rejected:
            raise MeasurementRejected("Measurement quality rejected: %s." %
                                      ", ".join(quality["reasons"]), quality["reasons"])
        geoid_sep_mm, alt_mm = fix.get("geoid_sep_mm"), fix.get("alt_mm")
        if type(geoid_sep_mm) is not int:
            geoid_sep_mm = None
        # A queued fix carries the stamps of its queue time (private key, never stored).
        stamps = fix.get("_stamps")
        return {
            "recorded_at": _now_seconds(), "fix_quality": int(fix.get("qual", 0)),
            "fix_status": fix.get("fix_status_text", "UNKNOWN"),
            "satellites": int(fix.get("sats", 0)), "hdop": fix.get("hdop"),
            "correction_age_sec": fix.get("correction_age_sec"),
            "station_id": fix.get("station_id"),
            "accuracy_observation": fix.get("accuracy_observation"),
            "receiver_accuracy": fix.get("receiver_accuracy"),
            "quality": quality,
            "precision": "e8",
            "geoid_sep_mm": geoid_sep_mm,
            "alt_ellipsoid_mm": (alt_mm + geoid_sep_mm if geoid_sep_mm is not None
                                 and type(alt_mm) is int else None),
            "reference_frame": _reference_frame(fix),
            "reference_frame_epoch": _reference_frame_epoch(fix),
            "ntrip_mount": stamps["ntrip_mount"] if stamps else _ntrip_mount(),
            "antenna_height_mm": (stamps["antenna_height_mm"] if stamps
                                  else _configured_antenna_height_mm()),
        }

    def storage_capacity(self, temporary_bytes=16384, force=False):
        """Conservative reserve check including one copy-on-write flash window."""
        if ((force or self._storage_sample is None) and not (
                self._sample_failures >= 2 and
                _retry_wait(time.ticks_ms(), self._sample_failed_at, STATVFS_RETRY_MS))):
            phase = self._ticks_us()
            failed = False
            try:
                volume = self.path.rsplit("/", 1)[0] if "/" in self.path else "."
                step = time.ticks_ms()
                try: values = os.statvfs(volume or ".")
                finally: self._note_io(IO_STATVFS, note_storage_step("statvfs", step))
                block = int(values[1] or values[0]); total = block * int(values[2])
                free = block * int(values[4])
            except (OSError, AttributeError, IndexError):
                total = free = block = 0
                failed = True
            self._profile_add("statvfs", phase)
            self._storage_budget_used = 0
            if failed:
                # No sample (#41 review): the next check retries once at once,
                # later ones at most every STATVFS_RETRY_MS (review r2).
                self._storage_sample = None
                self._writes_until_flash_check = 0
                self._sample_failures += 1
                self._sample_failed_at = time.ticks_ms()
                self._reserve_unknown = True
            else:
                self._storage_sample = (total, free, block)
                # A fresh sample serves the next writes (#41 D19).
                self._writes_until_flash_check = FLASH_RECHECK_WRITES
                self._sample_failures, self._reserve_unknown = 0, False
        if self._storage_sample is None:
            # Unknown free space: no write may pass unmeasured.
            return {"free_flash_bytes": 0, "required_flash_reserve_bytes": 0,
                    "estimated_temporary_bytes": (max(0, int(temporary_bytes or 0)) +
                                                  OPERATIONAL_FLASH_HEADROOM_BYTES),
                    "writable": False}
        else:
            total, free, _ = self._storage_sample
        free = max(0, free - self._storage_budget_used)
        reserve = (total * MIN_FLASH_RESERVE_PERCENT + 99) // 100 if total else 0
        temporary = (max(0, int(temporary_bytes or 0)) +
                     OPERATIONAL_FLASH_HEADROOM_BYTES)
        return {"free_flash_bytes": free,
                "required_flash_reserve_bytes": reserve,
                "estimated_temporary_bytes": temporary,
                "writable": not total or free - temporary >= reserve}

    def cached_flash_space(self):
        """Return the display estimate without sampling or changing the write budget."""
        sample = self._storage_sample
        if sample is None:
            return None, None
        total, free, _ = sample
        return total, max(0, free - self._storage_budget_used)

    def charge_storage(self, written):
        """Count a file of written bytes against the cached flash sample.

        No statvfs: whole blocks of the sample's block size plus one for the
        metadata, added to the budget until the next forced sample resets it.
        Without a sample the next check measures anyway.
        """
        sample = self._storage_sample
        if sample and sample[2]:
            block = sample[2]
            self._storage_budget_used += (-(-written // block) + 1) * block

    def _note_io(self, slot, elapsed):
        """Keep the longest ms of one I/O slot until the next field sample (#41 F5)."""
        window = self._io_window
        if window[slot] is None or elapsed > window[slot]:
            window[slot] = elapsed

    async def warm_flash_sample_async(self):
        """Take the boot's first flash sample before the survey accepts captures (#41 F4).

        Waits while storage maintenance runs. A failed statvfs leaves no
        sample and no write allowance, so the first write measures again; the
        failure is logged and readiness is not delayed."""
        import uasyncio as asyncio
        while self.maintenance_active():
            await asyncio.sleep_ms(20)
        try:
            self.storage_capacity(force=True)
            failure = None if self._storage_sample is not None else "statvfs failed"
        except Exception as error:
            self._storage_sample, self._writes_until_flash_check = None, 0
            failure = error
        if failure is not None:
            log("WARN", "TRACK", "Start-up flash sample failed: %s" % failure)

    def invalidate_storage_sample(self):
        """Make the next storage_capacity() measure the flash again."""
        self._storage_sample = None

    def _require_write_capacity(self, automatic=False, force=False):
        force = force or self._writes_until_flash_check <= 0
        storage = self.storage_capacity(force=force)
        self._writes_until_flash_check = (FLASH_RECHECK_WRITES if force else
                                          self._writes_until_flash_check - 1)
        if not storage["writable"]:
            if automatic:
                self._pause_for_capacity("storage_reserve")
            if self._reserve_unknown:
                raise StorageReserveError("Flash reserve unknown: free space could not be measured.")
            raise StorageReserveError("Flash reserve would fall below 20 percent.")

    def _coordinate(self, fix):
        # The stored coordinate is built from the fix's exact fields only, never
        # from the float lat/lon/alt, which are display values (32-bit on the
        # device). Never manufacture an altitude for a route sample either: a
        # zero inserted for a missing GGA field would look like a valid
        # measurement in exports and would violate the lossless evidence model.
        # Validating here makes add_vertex, add_asset, on_fix and enqueue_fix
        # reject floats, bools and out-of-range values alike.
        if (not isinstance(fix, dict) or fix.get("lon_e8") is None or
                fix.get("lat_e8") is None or fix.get("alt_mm") is None):
            raise ValueError("An exact position (lat_e8, lon_e8, alt_mm) is required.")
        coordinate = [fix["lon_e8"], fix["lat_e8"], fix["alt_mm"]]
        _validate_coordinate(coordinate)
        return coordinate

    def feature_limit(self):
        return MAX_FEATURES if self.max_features is None else self.max_features

    def create_project(self, name, description="", activate=True):
        if len(self.projects) >= MAX_PROJECTS:
            raise ValueError("Project limit reached.")
        if self.archives_unverified:
            # The index names archived projects' ids (#133 R-68): read it first,
            # or refuse as archive mutations do (ArchiveIndexUnavailable, 503).
            try:
                self._require_archive_index()
            except ArchiveIndexUnavailable:
                raise ArchiveIndexUnavailable(_NO_PROJECT % "Archive index is not readable")
        if self._names_retry is not None:
            # Stakeout folders are named by project ids: list them first, or refuse.
            listed = self._names_retry()
            if listed is None:
                raise OSError(_NO_PROJECT % "Stakeout folders cannot be listed")
            self._ev = [0, 0, 0]
            for _ in self._evidence_steps(names=listed): pass
            self._adopt_evidence()
            self._names_retry = None         # only once the evidence is in the mark (R-69)
        project = {"id": self._id("project"), "name": _clean_text(name),
                   "description": _clean_text(description, 240),
                   "created_at": _now_seconds(), "lines": [], "points": []}
        if not project["name"]:
            raise ValueError("Project name is required.")
        event = {"event": "project_created", "project": project}
        if not activate:
            event["activate"] = False
        self._append(event)
        return project

    def select_project(self, project_id):
        if not self._project(project_id):
            raise ValueError("Project not found.")
        if self.active_line_id and project_id != self.active_project_id:
            raise ValueError("Pause or finish the active line before changing project.")
        self._append({"event": "project_selected", "project_id": project_id})

    def rename_project(self, project_id, name):
        if not self._project(project_id):
            raise ValueError("Project not found.")
        name = _clean_text(name)
        if not name:
            raise ValueError("Project name is required.")
        self._append({"event": "project_renamed", "project_id": project_id,
                      "name": name, "at": _now_seconds()})

    def check_deletable(self, project_id):
        """Raise ValueError unless delete_project(project_id) may run."""
        if self.active_project_id == project_id and self.active_line_id:
            raise ValueError("Finish the active line before deleting its project.")
        if not self._project(project_id):
            raise ValueError("Project not found.")

    def delete_project(self, project_id):
        self.check_deletable(project_id)
        self._append({"event": "project_deleted", "project_id": project_id})

    @staticmethod
    def _finish_steps(steps):
        result = None
        try:
            for item in steps:
                if item is not None and item is not _SERVICE_PAUSE and item is not _STEP:
                    result = item
        finally: steps.close()
        return result

    @staticmethod
    async def _finish_steps_async(steps):
        import uasyncio as asyncio
        result = None
        try:
            for item in steps:
                if item is _SERVICE_PAUSE:
                    await asyncio.sleep_ms(RESTORE_SERVICE_MS); continue
                if item is not None and item is not _STEP: result = item
                await asyncio.sleep_ms(1)
        finally: steps.close()
        return result
