# SPDX-License-Identifier: AGPL-3.0-only
"""Live recording: lines, vertices, asset points, undo and the fix worker."""
import time
import ujson
from tracking.common import (CHECKPOINT_BATCH_EVENTS, IO_SLOTS, MAX_LINES_PER_PROJECT, OBJECT_TYPES,
                             _STAKEOUT_ONLY, _retry_wait, _age_sec, _now_seconds, _sample_counts)
from tracking.guards import (REQUEST_TAG_LIMIT, StorageBusy, UNDO_UNCHECKED, UndoCandidateChanged,
                             _new_inventory_epoch)
from tracking.frames import _assignable, _frame_assignment
from tracking.validation import _clean_text, _validate_properties
from tracking.fixes import (_distance_m, _gate_current, _setup_stamps, project_to_line,
                            quality_check)


# Accept/read/response chains need several scheduler turns between flash writes.
# A zero-delay yield lets the next queued append interrupt every one of them.
RECORD_IO_SERVICE_MS = 100


def _record_quality(measurement, detail=False):
    """Stored evidence only; compact unknown bits refer callers to HTTP detail."""
    receiver = measurement.get("receiver_accuracy") or {}
    n, r, _gst = _sample_counts(measurement)
    values = (measurement.get("fix_quality"),
              receiver.get("horizontal_sigma_mean_m", receiver.get(
                  "horizontal_sigma_m", receiver.get("semi_major_sigma_m"))),
              receiver.get("vertical_sigma_mean_m", receiver.get("altitude_sigma_m")),
              n, r, (measurement.get("quality") or {}).get("accepted"))
    if detail:
        return dict(zip(("fix_quality", "h_sigma_m", "v_sigma_m", "samples",
                         "rtk_fixed_samples", "accepted"), values))
    result, unknown = {}, 0
    for index, key in enumerate(("f", "h", "v", "n", "r", "a")):
        value = values[index]
        valid = value is None
        if value is not None:
            if index in (1, 2):
                valid = (type(value) in (int, float) and value >= 0
                         and value < float("inf"))
                if valid:
                    # float32 round(x, 3) overflows near FLT_MAX. Large values
                    # already have coarser precision than a millimetre.
                    value = round(value, 3) if value < 1000000 else value
                    valid = value < float("inf") and (value < 1000000 or
                            len(ujson.dumps(value)) <= 18)
            elif index == 5:
                valid = type(value) is bool
            else:
                valid = type(value) is int and 0 <= value <= (8 if index == 0 else 30)
        if valid:
            result[key] = value
        else:
            unknown |= 1 << index
    if unknown:
        result["x"] = unknown
    return result


class RecordingMixin:
    def _notify(self, event):
        """Report a durable line_paused or line_resumed journal event to on_event (#126).

        _append calls it once the record is flushed. Never raises: building and
        delivering the report share one boundary, and a failure is counted in
        event_hook_errors. An observer must not change the tracker; if it does,
        the change happens, but its own report is dropped and counted instead
        of being delivered recursively."""
        hook = self.on_event
        if hook is None:
            return
        if self._notifying:
            self.event_hook_errors += 1
            return
        self._notifying = True
        try:
            line_id = event["line_id"]
            if event["event"] == "line_resumed":
                hook("line_resumed", {"line_id": line_id})
            else:
                line = self._line(self._project(event["project_id"]), line_id)
                hook("line_paused", {
                    "reason": event.get("reason") or "manual", "used": self.feature_count(),
                    "limit": self.feature_limit(), "line_id": line_id,
                    "vertex_count": len(line["coordinates"]),
                    "length_m": round(self._line_lengths.get(line_id, 0.0), 2)})
        except Exception:
            self.event_hook_errors += 1
        finally:
            self._notifying = False

    def restart_diagnostics_window(self):
        """Discard the per-sample window, for a field recording that starts now."""
        window = self._diagnostics_window
        window[0], window[1], window[2], window[3] = 0, None, 0, None
        io = self._io_window
        io[0] = io[1] = io[2] = io[3] = io[4] = None
        self._index_writes_sampled = self.index_writes

    def _note_append(self, stats, elapsed):
        """Count one automatic append: since boot in stats, per sample in the window."""
        stats["tracking_max_append_ms"] = max(stats.get("tracking_max_append_ms", 0), elapsed)
        window = self._diagnostics_window
        window[0] += 1
        window[1] = elapsed if window[1] is None else max(window[1], elapsed)
        if elapsed > 1000:
            stats["tracking_appends_over_1000ms"] = stats.get("tracking_appends_over_1000ms", 0) + 1
            window[2] += 1

    def _note_checkpoint(self, stats, elapsed):
        """Count one background checkpoint: the last in stats, the window's longest here."""
        stats["tracking_background_checkpoint_ms"] = elapsed
        window = self._diagnostics_window
        window[3] = elapsed if window[3] is None else max(window[3], elapsed)

    def diagnostics_sample(self):
        """The tracking block of a field-diagnostics sample, None until the store is loaded.

        used, limit, line_state, pause_reason and queue_depth are the values at the
        call. appends, max_append_ms and appends_over_1000ms (automatic vertices)
        and background_checkpoint_ms (the longest checkpoint) cover the time since
        the previous call, which restarts them; the two maxima are None without one.
        #41: io_max_ms (longest journal flush, index build and replacement,
        statvfs and point flush) and index_writes cover the same window;
        index_lag_events, storage_bytes_valid and rewrite_pending are gauges.
        """
        appends, longest, slow, checkpoint = self._diagnostics_window
        io_max = dict(zip(IO_SLOTS, self._io_window))
        index_writes = self.index_writes - self._index_writes_sampled
        self.restart_diagnostics_window()
        if not self._loaded:
            return None
        line = self._line(self._project())
        return {"used": self.feature_count(), "limit": self.feature_limit(),
                "line_state": line["state"] if line else None,
                "pause_reason": line.get("pause_reason") if line else None,
                "queue_depth": len(self._pending_fixes), "appends": appends,
                "max_append_ms": longest, "appends_over_1000ms": slow,
                "background_checkpoint_ms": checkpoint,
                "hook_errors": self.event_hook_errors,
                "io_max_ms": io_max, "index_writes": index_writes,
                "index_lag_events": self._index_dirty_events,
                "storage_bytes_valid": self.storage_bytes_valid(),
                "rewrite_pending": self._rewrite_pending}

    def start_line(self, name, auto_distance_m=1.0, properties=None, fix=None,
                   recording_mode="survey"):
        project = self._project()
        if not project:
            raise ValueError("Select a project first.")
        if self.active_line_id:
            raise ValueError("Finish the active line first.")
        self._require_write_capacity(force=True)
        if len(project["lines"]) >= MAX_LINES_PER_PROJECT:
            raise ValueError("Line limit reached.")
        distance = float(auto_distance_m or 0)
        if distance and not 0.2 <= distance <= 100:
            raise ValueError("Automatic point distance must be between 0.2 and 100 metres.")
        properties = properties if properties is not None else {}
        _validate_properties(properties)
        if recording_mode not in ("survey", "route"):
            raise ValueError("Recording mode must be survey or route.")
        if fix:
            self._measurement(fix, allow_rejected=recording_mode == "route")
            # An unusable position must fail before the line exists.
            self._coordinate(fix)
        line = {"id": self._id("line"), "name": _clean_text(name),
                "state": "recording", "created_at": _now_seconds(),
                "finished_at": None, "coordinates": [], "measurements": [],
                "properties": properties, "recording_mode": recording_mode}
        if not line["name"]:
            raise ValueError("Line name is required.")
        self._append({"event": "line_started", "project_id": project["id"],
                      "line": line, "auto_distance_m": distance})
        if fix:
            self.add_vertex(fix, source="start")
        return line

    def add_vertex(self, fix, source="manual"):
        project, line = self._project(), self._line(self._project())
        if not line or line["state"] != "recording":
            raise ValueError("No line is currently recording.")
        if self.feature_count() >= self.feature_limit():
            if source == "automatic":
                self._pause_for_capacity()
            raise ValueError("Tracking point limit reached.")
        self._require_write_capacity(source == "automatic")
        route_automatic = (line.get("recording_mode") == "route" and
                           source in ("automatic", "start"))
        if route_automatic and fix.get("route_ready") is False:
            raise ValueError("Route position is still stabilizing after receiver startup.")
        measurement = self._measurement(fix, allow_rejected=route_automatic)
        coordinate = self._coordinate(fix)
        measurement["source"] = source
        self._append({"event": "vertex_added", "project_id": project["id"],
                      "line_id": line["id"], "coordinate": coordinate,
                      "measurement": measurement})
        if route_automatic and not measurement["quality"]["accepted"]:
            try:
                from state import app
                app.stats["route_rejected_points"] = (
                    app.stats.get("route_rejected_points", 0) + 1)
            except (ImportError, AttributeError):
                pass
        return measurement

    def add_asset(self, object_type, name, note, fix, link_to_active_line=True, stakeout=None):
        """Append an object point; stakeout (a confirmation's tid, gen, cmd, mode,
        tolerance_m, dn_m, de_m, dist_m) makes it the point of a stakeout target."""
        project = self._project()
        if not project:
            raise ValueError("Select a project first.")
        if self.feature_count() >= self.feature_limit():
            raise ValueError("Tracking point limit reached.")
        if (stakeout is not None or object_type == "stakeout") and (
                object_type != "stakeout" or not isinstance(stakeout, dict) or
                stakeout.get("mode") not in ("verified", "manual")):
            raise ValueError(_STAKEOUT_ONLY)
        self._require_write_capacity(False)
        if object_type not in OBJECT_TYPES:
            raise ValueError("Unknown object type.")
        # "Found on site" keeps a rejected fix; its verdict stays in measurement.quality.
        measurement = self._measurement(fix, stakeout is not None and stakeout["mode"] == "manual")
        coordinate = self._coordinate(fix)
        line = self._line(project) if link_to_active_line else None
        relation = project_to_line(line["coordinates"], coordinate) if line else None
        clean_name = _clean_text(name)
        if not clean_name:
            prefix = "K" if object_type == "control" else "O"
            used = set(item.get("name") for item in project["points"])
            number = 1
            while "%s-%d" % (prefix, number) in used:
                number += 1
            clean_name = "%s-%d" % (prefix, number)
        point = {"id": self._id("point"), "object_type": object_type,
                 "name": clean_name, "note": _clean_text(note, 500),
                 "line_id": line["id"] if line else None,
                 "chainage_m": relation["chainage_m"] if relation else None,
                 "lateral_offset_m": relation["lateral_offset_m"] if relation else None,
                 "side": relation["side"] if relation else None,
                 "projected_coordinate": relation["projected_coordinate"] if relation else None,
                 "coordinate": coordinate, "measurement": measurement}
        if stakeout is not None:
            from stakeout_progress import valid_point_fields
            measurement["source"] = "stakeout_" + stakeout["mode"]
            for key in ("tid", "gen", "cmd", "tolerance_m", "dn_m", "de_m", "dist_m"):
                point["stakeout_" + key] = stakeout.get(key)
            if not valid_point_fields(point):
                raise ValueError(_STAKEOUT_ONLY)
        self._append({"event": "asset_added", "project_id": project["id"],
                      "point": point})
        return point

    def capture_target(self, action, object_type=None):
        """Admission precheck and target snapshot of a waiting capture (#128 D17, D40).

        Raises the ValueError the storage call would raise for a target that is
        known to refuse; returns (action, project_id, line_id,
        project_generation, line_generation)."""
        if action == "add_vertex":
            line = self._line(self._project())
            if not line or line["state"] != "recording":
                raise ValueError("No line is currently recording.")
            if self.feature_count() >= self.feature_limit():
                raise ValueError("Tracking point limit reached.")
        else:
            if not self._project():
                raise ValueError("Select a project first.")
            if self.feature_count() >= self.feature_limit():
                raise ValueError("Tracking point limit reached.")
            if object_type == "stakeout":
                raise ValueError(_STAKEOUT_ONLY)
            if object_type not in OBJECT_TYPES:
                raise ValueError("Unknown object type.")
        return (action, self.active_project_id, self.active_line_id,
                self.project_generation, self.line_generation)

    def capture_target_error(self, snapshot):
        """None while the snapshot's target holds, else (result, message) (#128 D40).

        Assets watch the project generation only; vertices also the line."""
        action, _project_id, line_id, project_generation, line_generation = snapshot
        if self.project_generation != project_generation:
            return ("target", "The active project changed while waiting. Nothing was stored.")
        if action != "add_vertex" or self.line_generation == line_generation:
            return None
        line = self._line(self._project())
        if line is None or self.active_line_id != line_id:
            return ("target", "The active line changed while waiting. Nothing was stored.")
        if line["state"] != "recording":
            return ("capacity" if line.get("pause_reason") in ("capacity_limit", "storage_reserve")
                    else "target", "The line stopped recording while waiting. Nothing was stored.")
        return ("target", "The line was interrupted while waiting. Nothing was stored.")

    def _pause_for_capacity(self, reason="capacity_limit"):
        line = self._line(self._project())
        if line and line.get("state") == "recording":
            self._pending_fixes = []
            self._last_queued_epoch = None
            self._last_queued_coordinate = None
            self._append({"event": "line_paused", "project_id": self.active_project_id,
                          "line_id": line["id"], "at": _now_seconds(),
                          "reason": reason}, notify=True)

    def set_line_state(self, action, diagnostics=None):
        project, line = self._project(), self._line(self._project())
        if not line:
            raise ValueError("No active line exists.")
        mapping = {"pause": "line_paused", "resume": "line_resumed",
                   "finish": "line_finished"}
        if action not in mapping:
            raise ValueError("Unknown line action.")
        if action == "resume" and self.feature_count() >= self.feature_limit():
            raise ValueError("Archive or delete survey data before resuming the line.")
        if action == "resume":
            self._require_write_capacity(False)
        event = {"event": mapping[action], "project_id": project["id"],
                 "line_id": line["id"], "at": _now_seconds()}
        if action == "finish" and diagnostics:
            event["diagnostics"] = diagnostics
        self._append(event, notify=action != "finish")

    def undo_candidate(self, detail=False):
        """The undo candidate of the active project (see _undo_candidate), None without a project."""
        project = self._project()
        return self._undo_candidate(project, detail=True) if project and detail else (
            self._undo_candidate(project) if project else None)

    def _undo_candidate(self, project, detail=False):
        # Runs on every live poll: the scan over the object points compares the
        # record_order integers and builds no key per point. The full key
        # (record_order, "asset", id, None) decides only on an exact tie, which
        # selects the same record as comparing the whole key for every point.
        candidate, coordinate, selected, owner = None, None, None, None
        best_order = best_point = None
        for point in project["points"]:
            order = point["measurement"].get("record_order", 0)
            if best_point is None or order > best_order or (
                    order == best_order and point["id"] > best_point["id"]):
                best_order, best_point = order, point
        if best_point is not None:
            candidate = (best_order, "asset", best_point["id"], None)
            coordinate = best_point["coordinate"]
            selected, owner = best_point["measurement"], best_point
        for line in project["lines"]:
            if line.get("state") != "finished" and line["measurements"]:
                measurement = line["measurements"][-1]
                key = (measurement.get("record_order", 0),
                       "vertex", line["id"], line["id"])
                if candidate is None or key > candidate:
                    # The measurement above has already loaded this immutable
                    # record into the point cache: no second flash decode.
                    candidate, coordinate = key, line["coordinates"][-1]
                    selected, owner = measurement, line
        if candidate is None:
            return None
        record_order, kind, feature_id, line_id = candidate
        index = None
        if kind == "asset":
            label = owner.get("name") or "Object point"
        else:
            index = len(owner["measurements"])
            label = "%s · V-%d" % (owner.get("name", "Line"), index)
        key = (kind, feature_id, index, record_order)
        request_id = None
        for tagged, tag in self._request_tags:
            if tagged == key:
                request_id = tag
        result = {"kind": kind, "feature_id": feature_id, "line_id": line_id,
                "label": label, "index": index, "record_order": record_order,
                "request_id": request_id, "inventory_epoch": self.inventory_epoch,
                "coordinate": list(coordinate),
                "quality": _record_quality(selected, detail)}
        if detail:
            result["age_sec"] = _age_sec(_now_seconds(), selected.get("recorded_at"))
            result["object_type"] = owner.get("object_type") if kind == "asset" else None
        return result

    def undo_last(self, expect=UNDO_UNCHECKED):
        """Remove the undo candidate; with expect only if it is still that candidate (#21c E7).

        expect None means the client saw no candidate; a dict names the
        inventory_epoch, kind, feature_id, index and record_order it saw. Check
        and append run without a suspension point in between."""
        project = self._project()
        if not project:
            raise ValueError("Select a project first.")
        candidate = self._undo_candidate(project)
        if expect is None:
            raise UndoCandidateChanged()
        if expect is not UNDO_UNCHECKED and not isinstance(expect, dict):
            raise ValueError("The undo expectation must be an object.")
        if not candidate:
            raise ValueError("No recorded point can be undone.")
        if expect is not UNDO_UNCHECKED and any(
                candidate[key] != expect.get(key) for key in
                ("inventory_epoch", "kind", "feature_id", "index", "record_order")):
            raise UndoCandidateChanged()
        event = {"event": "feature_removed", "project_id": project["id"],
                 "feature_kind": candidate["kind"], "feature_id": candidate["feature_id"],
                 "line_id": candidate["line_id"], "at": _now_seconds()}
        assignment = _frame_assignment(project)
        entry = (assignment["lines"].get(candidate["line_id"])
                 if assignment and candidate["kind"] == "vertex" else None)
        if entry:
            measurements = self._line(project, candidate["line_id"])["measurements"]
            if len(measurements) <= entry[0]:
                # A vertex in the frame assignment's scope: the replay cannot
                # read it (A7), so the event says whether it was assignable.
                event["frame_scope"] = 1 if _assignable(measurements[-1]) else 0
        self._append(event)

    def tag_request(self, request_id, kind, feature_id=None):
        """Mark the undo candidate as created by request_id, in RAM only (#21c E19).

        Only when the candidate is the point just recorded: kind and feature_id
        (a vertex without one: the active line). True when marked."""
        project = self._project()
        if not project:
            return False
        if feature_id is None and kind == "vertex":
            line = self._line(project)
            if not line:
                return False
            feature_id = line["id"]
        candidate = self._undo_candidate(project)
        if not candidate or candidate["kind"] != kind or candidate["feature_id"] != feature_id:
            return False
        self._request_tags.append(((kind, feature_id, candidate["index"],
                                    candidate["record_order"]), request_id))
        while len(self._request_tags) > REQUEST_TAG_LIMIT:
            self._request_tags.pop(0)
        return True

    def _renew_inventory(self):
        """A new inventory epoch and no request tags: the survey was exchanged (#21c E21)."""
        epoch = _new_inventory_epoch()
        while epoch == self.inventory_epoch:
            epoch = _new_inventory_epoch()
        self.inventory_epoch = epoch
        self._request_tags = []
        # Restore or reactivation exchanged the survey: every waiting capture's target is gone.
        self.project_generation += 1
        self.line_generation += 1

    def on_fix(self, fix):
        """enqueue_fix() plus the worker's write, for tools and tests."""
        queued = self.enqueue_fix(fix)
        while queued and self._pending_fixes:
            self.add_vertex(self._pending_fixes.pop(0), source="automatic")
        return bool(queued)

    def enqueue_fix(self, fix, quality=None, origin=None):
        """Validate and queue an automatic point without touching flash.

        quality is the gate verdict AppState already judged this fix version
        with, origin its _fix_seq (the published GGA; a GST enrichment keeps
        it). With quality no second quality_check runs here, and the queued copy
        carries "_verdict" (generation, quality, origin) for the write. A GST
        that enriches a queued point adopts its verdict only for the same
        origin; another GGA of the same UTC voids it, the write judges again.
        """
        if not self._loaded:
            return False
        line = self._line(self._project())
        if not line or line["state"] != "recording" or not self.auto_distance_m:
            return False
        route = line.get("recording_mode") == "route"
        if route and fix.get("route_ready") is False:
            return False
        if not route and not (quality if quality is not None
                              else quality_check(fix))["accepted"]:
            return False
        epoch = fix.get("utc")
        try:
            coordinate = self._coordinate(fix)
        except (ValueError, TypeError, KeyError):
            if route:
                try:
                    from state import app
                    app.stats["route_invalid_fixes"] = (
                        app.stats.get("route_invalid_fixes", 0) + 1)
                except (ImportError, AttributeError):
                    pass
            return False
        if epoch is not None and epoch == self._last_queued_epoch:
            # GST commonly follows GGA. Enrich the queued point instead of
            # discarding its receiver accuracy as a duplicate position.
            if fix.get("receiver_accuracy"):
                for queued in reversed(self._pending_fixes):
                    if queued.get("utc") == epoch:
                        queued["receiver_accuracy"] = dict(fix["receiver_accuracy"])
                        verdict = queued.get("_verdict")
                        if (quality is not None and verdict is not None and
                                origin is not None and verdict[2] == origin):
                            queued["_verdict"] = (_gate_current()[0], quality, origin)
                        else:
                            queued.pop("_verdict", None)
                        break
            return False
        previous = (self._last_queued_coordinate or
                    (line["coordinates"][-1] if line["coordinates"] else None))
        if previous and _distance_m(previous, coordinate) < self.auto_distance_m:
            return False
        if len(self._pending_fixes) >= 64:
            return None
        queued = dict(fix)
        queued["_stamps"] = _setup_stamps()
        if quality is not None:
            queued["_verdict"] = (_gate_current()[0], quality, origin)
        if route and fix.get("raw") and not fix.get("receiver_accuracy"):
            queued["_gst_wait_started_ms"] = time.ticks_ms()
        self._pending_fixes.append(queued)
        self._last_queued_epoch = epoch
        self._last_queued_coordinate = coordinate
        return True

    def _publish_storage_stats(self, stats):
        """The storage counter's state for /status (#41 D33, R-46)."""
        stats["tracking_storage_bytes_valid"] = self.storage_bytes_valid()
        stats["tracking_storage_bytes_resyncs"] = self.storage_bytes_resyncs
        stats["tracking_rewrite_deferrals"] = self.rewrite_deferrals
        store = self.point_store
        stats["tracking_point_writer_uncertain"] = store.writer_uncertain or store.end_unknown

    def _idle_storage_job(self, retry):
        """True when an idle pass runs a compaction: as in rc9, only for
        CHECKPOINT_BATCH_EVENTS dirty events (a legacy conversion sets them).

        A deferred point-store rewrite starts no compaction (#41 R-53); the
        next regular compaction performs it. retry is the worker's own
        [last failed compaction] in ticks_ms: a failed compaction waits
        STORAGE_RETRY_MS. Explicit maintenance never sees this timer. No idle
        index rewrite (#41 D1)."""
        if not self._loaded or self._checkpoint_dirty_events < CHECKPOINT_BATCH_EVENTS:
            return False
        return not _retry_wait(time.ticks_ms(), retry[0])

    def _idle_storage_done(self, app, retry, started, error=None):
        """Book one idle compaction: back-off timers, counters and the error log."""
        if error is not None:
            retry[0] = time.ticks_ms()
            app.stats["tracking_write_errors"] = app.stats.get("tracking_write_errors", 0) + 1
            app.log_error("TRACK_CHECKPOINT", str(error))
            return
        self._checkpoint_dirty_events = 0
        retry[0] = None
        self._note_checkpoint(app.stats, max(0, time.ticks_diff(time.ticks_ms(), started)))

    async def run_worker(self):
        import uasyncio as asyncio
        from state import app, shutdown_event
        retry = [None]
        while not shutdown_event.is_set():
            if self.storage_busy or self._install_pending:
                await asyncio.sleep_ms(50)
                continue
            if not self._pending_fixes:
                app.stats["tracking_queue_depth"] = 0
                if self._idle_storage_job(retry):
                    started = time.ticks_ms()
                    try:
                        async with self.maintenance("tracking_checkpoint",
                                                    allow_recording=True):
                            await self.compact_async()
                        self._idle_storage_done(app, retry, started)
                    except Exception as error:
                        self._idle_storage_done(app, retry, started, error)
                if not self.storage_bytes_valid():
                    # An invalid counter or an unknown point-store end must not
                    # wait for status polling (#41 review r2); same limiter.
                    self._repair_storage_bytes()
                self._publish_storage_stats(app.stats)
                await asyncio.sleep_ms(50)
                continue
            line = self._line(self._project())
            if line and line["coordinates"] and not self._summary_current(line):
                # An undo dropped the summary: rebuild it cooperatively instead
                # of the synchronous scan add_vertex would run, then try again.
                try:
                    ready = await self.refresh_summaries_async((line,))
                except StorageBusy:
                    ready = False
                if not ready:
                    await asyncio.sleep_ms(50)
                continue
            pending = self._pending_fixes[0]
            waiting_since = pending.get("_gst_wait_started_ms")
            if (waiting_since is not None and not pending.get("receiver_accuracy") and
                    time.ticks_diff(time.ticks_ms(), waiting_since) < 400):
                # Bounded grace for same-epoch GST; missing GST never stops a route.
                await asyncio.sleep_ms(20)
                continue
            fix = self._pending_fixes.pop(0)
            app.stats["tracking_queue_depth"] = len(self._pending_fixes)
            try:
                self.add_vertex(fix, source="automatic")
                self._note_append(app.stats, self.last_append_ms)
            except Exception as error:
                app.stats["tracking_write_errors"] = (
                    app.stats.get("tracking_write_errors", 0) + 1)
                app.log_error("TRACK", str(error))
            await asyncio.sleep_ms(RECORD_IO_SERVICE_MS)
