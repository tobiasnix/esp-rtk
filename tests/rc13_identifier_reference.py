# SPDX-License-Identifier: AGPL-3.0-only
"""The rc13 text of every production function batch 3 (#133) changes: the oracle of #138 AM-5.

Batch 3 issues identifiers above the high-water mark of every identifier in
evidence, counts duplicates the replay meets, raises the mark after restore
and reactivation adoption and refuses an archive over an existing file.
Everything else must behave as V17.0.0-rc13 (fbf9b36): inside
rc13_identifiers() every Tracker runs the rc13 text of those functions
(docstrings as single-quoted strings, code unchanged), each compiled with
the globals of the module it came from. No test discovery.
"""
import contextlib
from unittest import mock

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import stakeout
import tracking
import tracking.archive
import tracking.core
import tracking.model
import tracking.reactivation
import tracking.restore
from rc11_load_reference import _compile

_CORE = r"""
class _Methods:
    def initialize(self):
        if not self._loaded:
            self._load_step = "restore"
            outcome = self._finish_steps(self._recover_restore_steps())
            self._reopen_point_store_after(outcome)
            if not self._point_store_loaded:
                self._load_step = "point_store"
                self.point_store.load()
                self._point_store_loaded = True
            self._load()
            self._load_step = "after_load"
            self._remove_unreferenced_points(outcome)
            self._load_archives_at_start()
            self._loaded = True
        return self


    async def initialize_async(self, reconcile=None):
        '''Recover before accepting mutations, while radio and HTTP keep running.

        reconcile, if given, is an async callable awaited with the tracker
        after the recovery and the archives and before the survey counts as
        loaded (main: the stakeout store's reconcile_deletions); its errors
        are logged and never keep the survey from loading. It does not run
        when the recovery fails.'''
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
        if reconcile is not None:
            try:
                await reconcile(self)
            except Exception as error:
                log("WARN", "TRACK", "Start-up reconciliation failed: %s" % error)
        self._loaded = True
        return self


    def _id(self, prefix):
        self._sequence = (self._sequence + 1) & 0xffff
        return "%s-%08x-%04x" % (prefix, int(time.time()) & 0xffffffff,
                                  self._sequence)


    def create_project(self, name, description=""):
        if len(self.projects) >= MAX_PROJECTS:
            raise ValueError("Project limit reached.")
        project = {"id": self._id("project"), "name": _clean_text(name),
                   "description": _clean_text(description, 240),
                   "created_at": _now_seconds(), "lines": [], "points": []}
        if not project["name"]:
            raise ValueError("Project name is required.")
        self._append({"event": "project_created", "project": project})
        return project
"""

_MODEL = r"""
def _on_project_created(tracker, event):
    created = event["project"]
    if not tracker._project(created["id"]):
        tracker.projects.append(created)
        if (tracker._replaying or created.get("lines") or created.get("points") or
                created.get("frame_assignment")):
            tracker._project_frames.pop(created["id"], None)
        else:
            # An empty new project: its tally is kept from the start.
            tracker._project_frames[created["id"]] = {}
    tracker.active_project_id = created["id"]


def _on_project_selected(tracker, event):
    tracker.active_project_id = event.get("project_id")
    tracker.active_line_id = None


def _on_line_started(tracker, event):
    tracker._pack_line(event["line"])
    project = tracker._project(event.get("project_id"))
    if project and not tracker._line(project, event["line"]["id"]):
        project["lines"].append(event["line"])
    tracker.active_project_id = event.get("project_id")
    tracker.active_line_id = event["line"]["id"]
    tracker.auto_distance_m = event.get("auto_distance_m", 1.0)
    tracker._line_lengths[event["line"]["id"]] = 0.0

"""

_RESTORE = r"""
class _Methods:
    def _adopt_restored_state(self, staging, record, verified_store):
        self.projects = staging.projects
        self._reactivation_receipts = {}
        self.profiles = staging.profiles
        self._reset_profile_cache()
        if verified_store is None:
            self.point_store = FlashPointStore(self.point_path,
                                              geometry_cache=self._point_store_geometry_cache)
        else:
            self.point_store = verified_store
            self.point_store.path = self.point_path
            self.point_store.manifest_path = self.point_path + ".segments.json"
            self.point_store.generation = record["point_generation"]
            self.point_store._verified_prefix = None
        self.point_store.reserve_check = self._pointstore_rotation_allowed
        self.point_store.flush_hook = self._note_point_flush
        self._pack_projects()
        self._project_activity = staging._project_activity
        self._line_lengths = staging._line_lengths
        self._project_frames = {}
        self._frame_tokens = {}
        self._status_cache = None
        self._reset_map_changes(staging._event_sequence + 1)
        self.active_project_id = staging.active_project_id
        self.active_line_id = staging.active_line_id
        self.auto_distance_m = staging.auto_distance_m
        self._event_sequence = staging._event_sequence
        self._checkpoint_order = staging._checkpoint_order
        self._segment_number = staging._segment_number
        self._index_dirty_events = self._pending_point_events = 0
        self._renew_inventory()
        self._measure_storage_bytes(adopt=True)

    def _activate_staged_restore_steps(self, staging, payload, copy_validation=True, verified_store=None):
        '''Verify the staged store, publish it with one rename, then install it.

        Until the commit record is renamed into place nothing of the live
        survey has changed, and boot drops the staging. From that rename on
        boot completes the installation (_restore_roll_forward_steps), so a
        reset at any write leaves either the complete original or the
        complete restore: journal, index, checkpoint and point manifest
        switch together. A cancellation or error after the rename finishes
        the installation at once instead of undoing it.
        '''
        staging._sync_journal(close=True)
        self._sync_journal(close=True)
        staging.point_store.close()
        self.point_store.close()
        yield None
        streaming_summary = "features" in payload and "projects" in payload and (
            not payload["projects"] or isinstance(payload["projects"][0], str))
        staged_backup = (None if streaming_summary else
            validate_backup(staging.backup(), copy_result=copy_validation))
        expected_features = (sum(len(project["points"]) + sum(
            len(line["coordinates"]) for line in project["lines"])
            for project in payload["projects"]) if not streaming_summary
            else int(payload["features"]))
        if (staging.feature_count() != expected_features or
                [project["id"] for project in (staged_backup["projects"] if staged_backup
                    else staging.projects)] != ([project["id"] for project in payload["projects"]]
                    if not streaming_summary else payload["projects"]) or
                (staged_backup or staging.__dict__).get("active_project_id") != payload.get("active_project_id") or
                (staged_backup or staging.__dict__).get("active_line_id") != payload.get("active_line_id")):
            self._drop_restore_staging(staging)
            raise ValueError("The staged survey restore could not be verified.")
        hook = self.before_restore_publish
        if hook is not None:
            # Its error leaves the restore unpublished; the caller drops the staging.
            steps = hook()
            try:
                for item in steps: yield item
            finally:
                close = getattr(steps, "close", None)
                if close: close()
        record = self._write_restore_commit(staging)
        installation = self._restore_roll_forward_steps(record)
        try:
            yield None
            for _ in installation: yield None
        except GeneratorExit:
            installation.close()
            self._finish_published_restore(record)
            self._adopt_restored_state(staging, record, verified_store)
            raise
        except Exception:
            self._finish_published_restore(record)
        self._adopt_restored_state(staging, record, verified_store)
"""

_REACTIVATION = r"""
def _finish_steps(tracker, stage, record):
    progress = tracker.operation_progress
    project_id, order, journal_number = record["project_id"], record["order"], record["journal_segment"]
    tracker.point_store.adopt_additive(stage.point_store, record["generation"],
                                      record["segments"], record["points"])
    tracker._event_sequence = order
    tracker._segment_number = journal_number + 1
    tracker._apply(_event(record))
    tracker._index_dirty_events += 1
    _refresh_index(tracker)
    tracker._measure_storage_bytes(adopt=True)
    progress.update(state="cleanup")
    yield "adopted"
    result = {"id": project_id, "legacy_values_skipped": record["legacy_values_skipped"]}
    cleanup = _cleanup_steps(tracker, record)
    try:
        for item in cleanup: yield item
    except (OSError, ValueError) as error:
        result["cleanup_pending"] = True
        log("WARN", "TRACK", "Project reactivated; archive cleanup pending (%s)." % error)
    finally: cleanup.close()
    tracker.invalidate_storage_sample()
    progress.update(state="cleanup_pending" if result.get("cleanup_pending") else "complete",
                    processed=progress["processed"], total=progress["processed"], result=result)
    yield result

"""

_ARCHIVE = r"""
class _Methods:
    def _archive_project_steps(self, project_id, extra=None):
        '''Write, parse and hash one restorable project before removing it.'''
        project = self._project(project_id)
        if not project:
            raise ValueError("Project not found.")
        if self.active_project_id == project_id and self.active_line_id:
            raise ValueError("Finish the active line before archiving its project.")
        self._require_archive_index()
        archive_id = self._id("archive")
        try: os.mkdir(self.archive_dir)
        except OSError: pass
        final_path = self.archive_dir + "/" + archive_id + ".ndjson"
        temporary = final_path + ".tmp"
        estimated = sum(ARCHIVE_VERTEX_BYTES * len(line["measurements"])
                        for line in project["lines"]) + 32768
        storage = self.storage_capacity((estimated * 5) // 4, force=True)
        if not storage["writable"]:
            raise StorageReserveError("Not enough flash to archive while preserving the reserve.")
        try:
            with open(temporary, "w") as target:
                chunks = self.iter_compact_archive(project_id)
                try:
                    for index, raw in enumerate(chunks):
                        target.write(raw)
                        if index % 4 == 3: yield None
                finally: chunks.close()
            verification = self._verify_archive_path_steps(temporary)
            try:
                for verified in verification:
                    if verified is None: yield None
            finally: verification.close()
            if not verified["valid"]:
                raise ValueError("The completed archive could not be verified.")
            os.rename(temporary, final_path)
            yield None
            metadata = {"id": archive_id, "project_id": project["id"],
                        "name": project["name"], "created_at": project.get("created_at"),
                        "archived_at": _now_seconds(),
                        "point_count": len(project["points"]) + sum(
                            len(line["coordinates"]) for line in project["lines"]),
                        "line_count": len(project["lines"]),
                        "size_bytes": os.stat(final_path)[6], "schema_version": SCHEMA_VERSION,
                        "sha256": verified["sha256"]}
            flag = (extra or {}).get("stakeout_data")
            if type(flag) is bool: metadata["stakeout_data"] = flag
            self.archives.append(metadata)
            self._write_archive_index()
            yield None
            self._append({"event": "project_deleted", "project_id": project_id,
                          "at": _now_seconds(), "archived_as": archive_id})
            yield dict(metadata)
        finally:
            try: os.remove(temporary)
            except OSError: pass


    def _load_archives(self):
        '''Read the archive index into self.archives; True when it was read.

        A valid index.json.tmp without index.json is promoted first, with
        .previous as fallback for an incomplete temporary file. When promotion
        fails and index.json is still missing, the selected copy is read in place
        (WARN; the next index write promotes it or refuses). A .tmp beside an
        index, or beside one whose presence cannot be told, is never read.
        True when an index of kind survey_archive_index was read, or when
        there is no index.json and its .tmp is missing or no index (a cut
        while the first index was written: no archives); False on a stat,
        read, parse or format error of the index, or a read error of that
        .tmp, and self.archives then stays as it was (at start-up: empty,
        and the start marks the archives unverified).
        '''
        path = self.archive_index_path
        try:
            self._promote_archive_index()
        except OSError as error:
            try:
                present = self._archive_index_present()
            except OSError:
                return False
            if not present:
                log("WARN", "TRACK", "The archive index could not be promoted (%s); its "
                    "archives are read from the recovery copy." % error)
                try:
                    path = self._archive_recovery_candidate()
                except OSError:
                    return False
                if path is None:
                    return False
        try:
            archives = _read_archive_index(path)
            if archives is None:
                # No index: verified when its .tmp is missing or no index.
                if path != self.archive_index_path or self._readable_temporary_index():
                    return False
                archives = []
        except (OSError, ValueError, TypeError, AttributeError):
            return False
        self.archives = archives
        self._status_cache = None
        return True
"""

_STAKEOUT = r"""
class _Methods:
    async def reconcile_deletions(self, tracker):
        '''Settle the project deletions a restart interrupted (start-up hook).

        Tracker.initialize_async awaits it before the survey counts as
        loaded, so no request meets an unsettled folder. For every
        "<project_id>.deleting" in the root, by the loaded survey: a project
        that is gone was deleted, its folder is removed (_clear); a live
        project's deletion was not journaled, its folder is renamed back.
        When "<project_id>" exists as well or the rename fails, both stay
        (WARN) and the project is blocked (refuse_blocked). Nothing else is
        touched: an entry that is not a directory is left alone. Yields
        after every file and folder and keeps the tracking heartbeat; errors
        are WARNs and never raised. Until it has looked at every entry of
        the root (a missing root has none), every project counts as blocked:
        a root that cannot be listed leaves it so until the next start,
        without keeping the survey from loading.
        '''
        from state import app

        def beat():
            app.beat("tracking")

        self._unresolved = True
        try:
            names = os.listdir(self.root)
        except Exception as error:
            if not (isinstance(error, OSError) and _errno(error) == _ENOENT):
                log("WARN", "STAKE", "Project deletions could not be checked (%s); every "
                    "project is blocked until the next start." % error)
                return
            names = ()
        live = [project["id"] for project in tracker.projects]
        for name in names:
            project_id = name[:-9]
            if not name.endswith(".deleting") or not valid_project_id(project_id):
                continue
            path = self.root + "/" + name
            source = self.project_path(project_id)
            try:
                if not os.stat(path)[0] & _DIRECTORY:
                    continue
                if project_id not in live:
                    await self._clear(path, beat)
                elif _present(source):
                    self._block("WARN", project_id, "%s stays beside %s" % (path, source))
                elif _move(path, source):
                    log("INFO", "STAKE", "The target sets of %s are back after an "
                        "interrupted deletion." % project_id)
                else:
                    self._block("WARN", project_id, "%s could not be renamed back" % path)
            except Exception as error:
                self._block("WARN", project_id, "%s stays (%s)" % (path, error))
            beat()
            await asyncio.sleep_ms(SERVICE_PAUSE_MS)
        self._unresolved = False

"""

RC13_CORE = _compile(_CORE, tracking.core)
RC13_MODEL = _compile(_MODEL, tracking.model)
RC13_RESTORE = _compile(_RESTORE, tracking.restore)
RC13_REACTIVATION = _compile(_REACTIVATION, tracking.reactivation)
RC13_ARCHIVE = _compile(_ARCHIVE, tracking.archive)
RC13_STAKEOUT = _compile(_STAKEOUT, stakeout)


@contextlib.contextmanager
def rc13_identifiers():
    """Every Tracker issues identifiers, loads, adopts and archives with the rc13 code."""
    patches = [mock.patch.object(tracking.Tracker, name, RC13_CORE[name])
               for name in ("initialize", "initialize_async", "_id", "create_project")]
    patches += [mock.patch.object(tracking.Tracker, name, RC13_RESTORE[name])
                for name in ("_adopt_restored_state", "_activate_staged_restore_steps")]
    patches += [mock.patch.object(tracking.Tracker, name, RC13_ARCHIVE[name])
                for name in ("_archive_project_steps", "_load_archives")]
    patches.append(mock.patch.object(tracking.reactivation, "_finish_steps",
                                     RC13_REACTIVATION["_finish_steps"]))
    patches.append(mock.patch.dict(tracking.model.EVENT_HANDLERS, {
        "project_created": RC13_MODEL["_on_project_created"],
        "line_started": RC13_MODEL["_on_line_started"]}))
    patches.append(mock.patch.object(stakeout.TargetStore, "reconcile_deletions",
                                     RC13_STAKEOUT["reconcile_deletions"]))
    with contextlib.ExitStack() as stack:
        for patch in patches: stack.enter_context(patch)
        yield


__all__ = ["RC13_CORE", "RC13_MODEL", "rc13_identifiers"]
