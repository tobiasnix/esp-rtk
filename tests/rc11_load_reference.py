# SPDX-License-Identifier: AGPL-3.0-only
"""The rc11 checkpoint load, verbatim, as the oracle for the cooperative steps (#134, R1).

The cooperative load (B1) must select, reject and adopt exactly what rc11
selected, rejected and adopted. Inside rc11_load() every Tracker runs the rc11
text of the checkpoint read, validation, deficit replay, journal fallback,
origin proof, segment replay and reactivation validation, and inside
rc11_live_adoption() a reactivation adopts as rc11 did; each function is
compiled with the globals of the module it came from, so the os/open/ujson
patches of a test apply to it as to the live code. No test discovery.
"""
import contextlib
import types
from unittest import mock

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import pointstore
import tracking
import tracking.journal
import tracking.reactivation

_JOURNAL = r"""
class _Methods:
    def _journal_digest(self, path, size=None):
        import hashlib
        digest, read = hashlib.sha256(), 0
        with open(path, "rb") as source:
            while size is None or read < size:
                raw = source.read(4096 if size is None else min(4096, size - read))
                if not raw:
                    break
                read += len(raw)
                digest.update(raw)
        if size is not None and size != read:
            raise ValueError("Incomplete journal prefix.")
        return read, self._hex_digest(digest)


    def _journal_fallback_allowed_steps(self, history, saw_checkpoint):
        if history is not None:
            if not history["complete"]:
                yield False; return
            for number, size, digest in history["segments"]:
                if self._journal_digest(self._segment_path(number), size) != (size, digest):
                    yield False; return
                yield _SERVICE_PAUSE
            yield True; return
        segments = self._segment_files()
        yield _SERVICE_PAUSE
        if not saw_checkpoint and segments and self._journal_origin_proven(segments):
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


    def _journal_origin_proven(self, segments):
        '''Upgrade unmarked journal-only stores with contiguous durable orders.

        Since V15.8 vertices can live only in the point store. Merge both
        ordered streams without a point-sized set in RAM; a point removal
        alone cannot replace its metadata event. An index claiming a checkpoint
        rules out this upgrade path, even when journal segment 1 survives.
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

        def journal_orders():
            torn_tail = False
            for _number, path in segments:
                with open(path, "r") as source:
                    for raw in source:
                        if torn_tail:
                            raise ValueError("Journal has records after a torn append.")
                        try: event = ujson.loads(raw)
                        except ValueError:
                            torn_tail = True
                            continue
                        _reject_private_journal_event(event)
                        if event.get("schema_version") not in LEGACY_SCHEMA_VERSIONS + (SCHEMA_VERSION,):
                            raise ValueError("Unknown journal schema.")
                        for measurement in (event.get("line") or {}).get("measurements") or []:
                            yield int(measurement["record_order"]), True
                        yield int(event["order"]), True

        def point_orders():
            for number in self.point_store.segments:
                with open(self.point_store._segment_path(number), "r") as source:
                    for raw in source:
                        point = self.point_store._decode(ujson.loads(raw))
                        yield int(point["order"]), point["record"] == "vertex"

        journal, points = journal_orders(), point_orders()
        try:
            left, right = next(journal, None), next(points, None)
            last = 0
            while left is not None or right is not None:
                order = min(left[0] if left is not None else right[0],
                            right[0] if right is not None else left[0])
                if order != last + 1:
                    return False
                covered = False
                while left is not None and left[0] == order:
                    covered = covered or left[1]
                    left = next(journal, None)
                while right is not None and right[0] == order:
                    covered = covered or right[1]
                    right = next(points, None)
                if not covered:
                    return False
                last = order
            return last >= high_water and last > 0
        finally:
            journal.close(); points.close()


    def _load_checkpoint_steps(self, readonly=False):
        paths = ((self.checkpoint_path,) if readonly else
                 (self.checkpoint_path, self.checkpoint_path + ".tmp",
                  self.checkpoint_path + ".previous"))
        history = None if readonly else self._read_journal_history()
        yield _SERVICE_PAUSE
        saw_checkpoint = False
        for path in paths:
            try:
                os.stat(path)
                saw_checkpoint = True
            except OSError as error:
                if not error.args or error.args[0] != _ENOENT:
                    raise ValueError("Cannot inspect survey checkpoint; complete journal "
                                     "history is not proven; files retained.")
                yield _SERVICE_PAUSE
                continue
            yield _SERVICE_PAUSE
            # Candidate parsing and validation must never leak profiles,
            # projects or counters into the next candidate or journal replay.
            candidate = type(self)(self.path, autoload=False, point_store_autoload=False)
            empty_store = candidate.point_store
            candidate.point_store = self.point_store
            try:
                try:
                    loaded = candidate._read_checkpoint(path, readonly)
                    if loaded is None:
                        continue
                    candidate._validate_checkpoint(*loaded)
                    if (history and not history["complete"] and
                            int(loaded[0].get("order", 0)) < int(history["order"])):
                        continue
                except OSError as error:
                    if not error.args or error.args[0] != _ENOENT:
                        raise ValueError("Cannot read survey checkpoint; complete journal "
                                         "history is not proven; files retained.")
                    continue
                except (ValueError, TypeError, AttributeError):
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
                    if item is None or item is _SERVICE_PAUSE: yield item
                    else: allowed = item
            finally: fallback.close()
            if allowed:
                yield 0; return
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass
        raise ValueError("No usable survey checkpoint; complete journal history is not proven. "
                         "Survey storage remains unavailable; files retained.")


    def _validate_checkpoint(self, value, checkpoint_schema, expected_points, legacy):
        # Validate every field that adoption converts before it can append old
        # embedded vertices. KeyError deliberately remains a hard startup error.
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
            for line in project.get("lines", []):
                line_id = line["id"]
                if not isinstance(line_id, str) or not line_id:
                    raise ValueError("Invalid checkpoint line ID.")
                if len(line.get("coordinates", [])) != len(line.get("measurements", [])):
                    raise ValueError("Checkpoint coordinates and measurements disagree.")
                float((line.get("_summary") or {}).get("length_m", 0.0))
                for coordinate, measurement in zip(line.get("coordinates", []),
                                                   line.get("measurements", [])):
                    measurement = self._register_profile(ujson.loads(ujson.dumps(measurement)))
                    order = int(measurement.get("record_order", 0))
                    if encoding is None:
                        encoding = FlashPointStore(self.point_path, autoload=False)
                    ujson.dumps(encoding._encode({"record": "vertex", "order": order,
                        "line_id": line_id, "coordinate": coordinate, "measurement": measurement}))
                if checkpoint_schema is not None and checkpoint_schema >= 4:
                    count = len(self.point_store.offsets.get(line_id, ()))
                    count += len(self.point_store.legacy_skipped.get(line_id, ()))
                    if count < expected_points.get(line_id, 0):
                        deficits[line_id] = expected_points[line_id]
            for point in project.get("points", []):
                if isinstance(point.get("measurement"), dict):
                    self._register_profile(ujson.loads(ujson.dumps(point["measurement"])))
        if deficits and not self._rc11_counts_match(
                deficits, int(value.get("order", 0))):
            raise ValueError("Point store is behind checkpoint.")


    def _read_checkpoint(self, path, readonly):
        '''(value, checkpoint_schema, expected_points, legacy), or None to try the next file.'''
        checkpoint_schema, expected_points, legacy = None, {}, False
        with open(path, "r") as source:
            first_raw = source.readline()
            value = ujson.loads(first_raw)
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
                value = self._read_checkpoint_stream(source, value, legacy, readonly,
                                                     expected_points)
                if value is None:
                    return None
            else:
                return None
        if (value.get("kind") != "survey_checkpoint" or
                value.get("schema_version") not in LEGACY_SCHEMA_VERSIONS + (
                    SCHEMA_VERSION,)):
            return None
        return value, checkpoint_schema, expected_points, legacy


    def _read_checkpoint_stream(self, source, header, legacy, readonly, expected_points):
        '''The records after a stream header as a checkpoint value; None without a footer.'''
        projects, project_lookup, line_lookup = [], {}, {}
        self.profiles = dict((profile["id"], profile) for profile in
                             header.get("profiles", []))
        self._reset_profile_cache()
        footer = None
        for raw in source:
            record = ujson.loads(raw)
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
                if legacy and not _upgrade_legacy_point(point):
                    continue
                project_lookup[record.get("project_id")]["points"].append(point)
            elif kind == "footer":
                footer = record
            else:
                raise ValueError("Unknown checkpoint record.")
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


"""

_POINTSTORE_SOURCE = r"""
    def checkpoint_counts_match(self, expected_counts, checkpoint_order):
        '''Explain a checkpoint deficit only through durable later removes.

        This read-only historical replay is needed only on the uncommon boot
        path after undo. A later append/order alone cannot excuse missing old
        points, and the ordinary checkpoint verification path pays no scan cost.
        '''
        counts = {key: 0 for key in expected_counts}
        historical, removed_after = None, set()
        last_order, valid_bytes = 0, 0
        for number in self.segments:
            with open(self._segment_path(number), "r") as source:
                for raw in source:
                    try:
                        value = self._decode(ujson.loads(raw))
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
                    valid_bytes += len(raw.encode("utf-8"))
        if historical is None:
            historical = counts
        return (last_order == self.max_order and valid_bytes == self.valid_bytes and
            all(historical[key] == expected and key in removed_after and
                counts[key] == len(self.offsets.get(key, ())) +
                len(self.legacy_skipped.get(key, ()))
                for key, expected in expected_counts.items()))


"""

_REACTIVATION_SOURCE = r"""
def _apply_event(tracker, event):
    '''Adopt validated project metadata; the point manifest is already durable.'''
    archive_id, project_id = event["archive_id"], event["project_id"]
    if tracker._project(project_id):
        if tracker._reactivation_receipts.get(archive_id) != project_id:
            raise ValueError("Reactivation project ID collision.")
        return
    if list(tracker._journal_digest(_metadata_path(tracker, event))) != event["metadata_digest"]:
        raise ValueError("Reactivation metadata is damaged; files retained.")
    candidate = type(tracker)(tracker.path, autoload=False, point_store_autoload=False)
    empty_store = candidate.point_store
    candidate.point_store = tracker.point_store
    try:
        loaded = candidate._read_checkpoint(_metadata_path(tracker, event), True)
        if loaded is None: raise ValueError("Reactivation metadata is incomplete.")
        candidate._validate_checkpoint(*loaded)
        value = loaded[0]
        candidate.projects = value["projects"]
        if len(candidate.projects) != 1 or candidate.projects[0]["id"] != project_id:
            raise ValueError("Reactivation project does not match its commit.")
        candidate._pack_projects()
        for key, profile in candidate.profiles.items():
            if key in tracker.profiles and tracker.profiles[key] != profile:
                raise ValueError("Reactivation measurement profile conflicts with active data.")
        tracker.profiles.update(candidate.profiles)
        tracker._reset_profile_cache()
        tracker.projects.append(candidate.projects[0])
        tracker._reactivation_receipts[archive_id] = project_id
        tracker.active_project_id, tracker.active_line_id = project_id, None
        tracker._project_activity[project_id] = candidate.projects[0].get("created_at")
        for line in candidate.projects[0]["lines"]:
            tracker._line_lengths[line["id"]] = float((line.get("_summary") or {}).get("length_m", 0))
        tracker._reset_map_changes(event["order"])
        if not tracker._replaying: tracker._renew_inventory()
    finally:
        candidate.point_store = empty_store


def _validate_staged_metadata(stage, probe):
    candidate = type(stage)(stage.path, autoload=False, point_store_autoload=False)
    empty_store, candidate.point_store = candidate.point_store, probe
    try:
        loaded = candidate._read_checkpoint(stage.checkpoint_path, True)
        if loaded is None: raise ValueError("Reactivation metadata is incomplete.")
        candidate._validate_checkpoint(*loaded)
        candidate.projects = loaded[0]["projects"]
        candidate._pack_projects()
    finally: candidate.point_store = empty_store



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


def _compile(source, module):
    namespace = {}
    exec(compile(source, "rc11_" + module.__name__, "exec"), dict(vars(module)), namespace)
    result = {}
    for name, value in namespace.items():
        if isinstance(value, type):
            for key, item in vars(value).items():
                if isinstance(item, types.FunctionType):
                    result[key] = _rebind(item, module)
        elif isinstance(value, types.FunctionType):
            result[name] = _rebind(value, module)
    return result


def _rebind(function, module):
    return types.FunctionType(function.__code__, vars(module), function.__name__,
                              function.__defaults__, function.__closure__)


_RC11_POINTSTORE = _compile("class _Methods:\n" + _POINTSTORE_SOURCE, pointstore)
_RC11_REACTIVATION = _compile(_REACTIVATION_SOURCE, tracking.reactivation)
_RC11_JOURNAL = _compile(_JOURNAL, tracking.journal)


def _rc11_counts_match(self, expected_counts, checkpoint_order):
    return rc11_counts_match(self.point_store, expected_counts, checkpoint_order)


def _rc11_apply_replayed(self, event):
    # rc11 validated a reactivation inside the event handler; afterwards the
    # live handler finds the project adopted and leaves it as it is.
    if event.get("event") == "project_reactivated":
        try:
            _RC11_REACTIVATION["_apply_event"](self, event)
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
            raise tracking.guards.ReactivationUnavailable(
                "Reactivation metadata unavailable; files retained: %s" % error)
    return _LIVE_APPLY_REPLAYED(self, event)


_LIVE_APPLY_REPLAYED = tracking.Tracker._apply_replayed
_METHODS = ("_journal_digest", "_journal_fallback_allowed_steps", "_journal_origin_proven",
            "_load_checkpoint_steps", "_validate_checkpoint", "_read_checkpoint",
            "_read_checkpoint_stream", "_replay_segment_steps")


@contextlib.contextmanager
def rc11_load():
    """Every Tracker loads its checkpoint and replays its journal with the rc11 code."""
    patches = [mock.patch.object(tracking.Tracker, name, _RC11_JOURNAL[name], create=True)
               for name in _METHODS]
    patches += [mock.patch.object(tracking.Tracker, "_rc11_counts_match", _rc11_counts_match,
                                  create=True),
                mock.patch.object(tracking.Tracker, "_apply_replayed", _rc11_apply_replayed)]
    with contextlib.ExitStack() as stack:
        for patch in patches: stack.enter_context(patch)
        yield


@contextlib.contextmanager
def rc11_live_adoption():
    """A reactivation adopts its project with the rc11 _finish_steps (#134 R-61)."""
    with mock.patch.object(tracking.reactivation, "_finish_steps",
                           _RC11_REACTIVATION["_finish_steps"]):
        yield


def rc11_counts_match(store, expected_counts, checkpoint_order):
    return _RC11_POINTSTORE["checkpoint_counts_match"](store, expected_counts, checkpoint_order)


__all__ = ["rc11_counts_match", "rc11_live_adoption", "rc11_load"]
