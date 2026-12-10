# SPDX-License-Identifier: AGPL-3.0-only
"""Archive-sized, additive reactivation transactions; imported only when needed.

A commit installs new point segments, an immutable metadata checkpoint and one
journal event. Existing point segments are never opened for writing. The durable
installed phase permits ordinary writes while archive cleanup is being retried.
"""
import os
import ujson
from pointstore import FlashPointStore, MAX_POINT_SEGMENT, _gc_disable, needs_space
from fsutil import STEP as _STEP, drive_steps
from cfg import log
from tracking.common import MAX_PROJECTS, SCHEMA_VERSION
from tracking.validation import _SERVICE_PAUSE, _legacy_error_count
from tracking.guards import StorageReserveError, ReactivationUnavailable


def _files(tracker, prefix):
    folder, base = prefix.rsplit("/", 1) if "/" in prefix else (".", prefix)
    return [(folder + "/" + name if folder != "." else name)
            for name in os.listdir(folder) if name.startswith(base)]


def _drop_staging(tracker):
    paths = _files(tracker, tracker.reactivate_path + ".stage.")
    yield None
    for path in paths:
        tracker._remove_present(path)
        yield None


def _metadata_path(tracker, record):
    key = record["metadata_id"]
    if not isinstance(key, str) or not key.startswith("reactivation-") or any(
            char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in key):
        raise ValueError("Invalid reactivation metadata name.")
    return tracker.reactivate_path + "-" + key + ".checkpoint.json"


def _write_record(tracker, record, attempt=None):
    """Write, verify and rename the record; attempt (the commit only, #146 P-T) is
    marked immediately before the rename."""
    path = tracker.reactivate_path + ".commit.json"
    with open(path + ".tmp", "w") as target:
        target.write(ujson.dumps(record))
    with open(path + ".tmp", "r") as source:
        if ujson.loads(source.read()) != record:
            raise ValueError("Reactivation commit verification failed.")
    if attempt is not None:
        attempt[0] = 1
    os.rename(path + ".tmp", path)


def _valid_digest(value):
    return (isinstance(value, list) and len(value) == 2 and type(value[0]) is int and
            value[0] >= 0 and isinstance(value[1], str) and len(value[1]) == 64 and
            all(char in "0123456789abcdef" for char in value[1]))


def _validate_record(record):
    positive = lambda value: type(value) is int and value > 0
    if (not isinstance(record["archive_id"], str) or not record["archive_id"] or
            any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
                for char in record["archive_id"]) or
            not isinstance(record["project_id"], str) or not record["project_id"] or
            not _valid_digest(record["metadata_digest"]) or
            not isinstance(record["strings"], list) or
            any(item is not None and not isinstance(item, (str, int, float))
                for item in record["strings"]) or
            len(set(record["strings"])) != len(record["strings"])):
        raise ValueError("Invalid reactivation identity or digest.")
    base, points = record["base_segments"], record["points"]
    if (not isinstance(base, list) or any(not positive(n) for n in base) or
            base != sorted(set(base)) or any(n > MAX_POINT_SEGMENT for n in base) or
            not isinstance(points, list)):
        raise ValueError("Invalid reactivation base segments.")
    sources, targets = [], []
    for row in points:
        if (not isinstance(row, list) or len(row) != 3 or not positive(row[0]) or
                not positive(row[1]) or row[1] > MAX_POINT_SEGMENT or
                row[1] <= max(base or [0]) or not _valid_digest(row[2])):
            raise ValueError("Invalid reactivation segment mapping.")
        sources.append(row[0]); targets.append(row[1])
    if (sources != sorted(set(sources)) or targets != sorted(set(targets)) or
            record["segments"] != base + targets or
            (points and not positive(record["staged_generation"]))):
        raise ValueError("Invalid reactivation segment order.")


def _read_record(tracker):
    path = tracker.reactivate_path + ".commit.json"
    if not tracker._present(path):
        return None
    try:
        with open(path, "r") as source: record = ujson.loads(source.read())
        if (record["kind"] != "survey_reactivation" or record["version"] != 1 or
                record["phase"] not in ("committed", "installed") or
                not _metadata_path(tracker, record) or
                type(record["order"]) is not int or record["order"] <= 0 or
                type(record["generation"]) is not int or record["generation"] <= 0 or
                type(record["journal_segment"]) is not int or record["journal_segment"] <= 0 or
                not isinstance(record["archive_id"], str) or not isinstance(record["project_id"], str)):
            raise ValueError("Invalid reactivation commit.")
        _validate_record(record)
        return record
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("Reactivation commit is unreadable; transaction files retained.")


def _digest_steps(tracker, path):
    from tracking.archive import hashlib
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as source:
        while True:
            raw = source.read(4096)
            if not raw: break
            digest.update(raw); size += len(raw)
            yield None
    yield [size, tracker._hex_digest(digest)]


def _checked_file_steps(tracker, path, expected):
    actual = None
    steps = _digest_steps(tracker, path)
    try:
        for value in steps:
            if value is None: yield None
            else: actual = value
    finally: steps.close()
    if actual != expected:
        raise ValueError("Reactivation file verification failed; transaction retained.")


def _event(record):
    return {"event": "project_reactivated", "schema_version": SCHEMA_VERSION,
            "order": record["order"], "project_id": record["project_id"],
            "archive_id": record["archive_id"], "metadata_id": record["metadata_id"],
            "metadata_digest": record["metadata_digest"]}


def _install_new_file(tracker, source, target):
    # Destinations were reserved while maintenance held the live inventory.
    # Never replace an existing point file, even if a damaged record names it.
    if tracker._present(source):
        if tracker._present(target):
            raise ValueError("Reactivation destination already exists; files retained.")
        os.rename(source, target)
    elif not tracker._present(target):
        raise ValueError("Reactivation staged file is missing; files retained.")


def _install_steps(tracker, record):
    if record["phase"] == "installed":
        return
    staging = type(tracker)(tracker.reactivate_path + ".stage", autoload=False,
                            point_store_autoload=False, point_store_geometry_cache=False)
    live = FlashPointStore(tracker.point_path, autoload=False, geometry_cache=False)
    try:
        for source_number, target_number, _digest in record["points"]:
            source = staging.point_store._segment_path(source_number, record["staged_generation"])
            target = live._segment_path(target_number, record["generation"])
            if tracker._present(source) and tracker._present(target):
                raise ValueError("Reactivation destination collision; files retained.")
        for source_number, target_number, expected in record["points"]:
            source = staging.point_store._segment_path(source_number, record["staged_generation"])
            target = live._segment_path(target_number, record["generation"])
            _install_new_file(tracker, source, target)
            yield _SERVICE_PAUSE
            check = _checked_file_steps(tracker, target, expected)
            try:
                for _ in check: yield None
            finally: check.close()
        _install_new_file(tracker, staging.checkpoint_path, _metadata_path(tracker, record))
        yield _SERVICE_PAUSE
        check = _checked_file_steps(tracker, _metadata_path(tracker, record), record["metadata_digest"])
        try:
            for _ in check: yield None
        finally: check.close()
        live.strings = record["strings"]
        live._activate_manifest(record["generation"], record["segments"])
        yield _SERVICE_PAUSE
        # One atomic segment publication makes all metadata visible together.
        path = tracker._segment_path(record["journal_segment"])
        wanted = _event(record)
        if tracker._present(path):
            with open(path, "r") as source:
                if ujson.loads(source.read()) != wanted:
                    raise ValueError("Reactivation journal segment collision.")
        else:
            with open(path + ".tmp", "w") as target:
                target.write(ujson.dumps(wanted) + "\n")
            with open(path + ".tmp", "r") as source:
                if ujson.loads(source.read()) != wanted:
                    raise ValueError("Reactivation journal verification failed.")
            os.rename(path + ".tmp", path)
        yield _SERVICE_PAUSE
        # Later recording/compaction must never replay the old manifest snapshot.
        record["phase"] = "installed"
        _write_record(tracker, record)
        yield _SERVICE_PAUSE
    finally:
        staging.point_store.close(); live.close()


def _cleanup_steps(tracker, record):
    """Only the installed phase may remove the source archive and its index."""
    tracker._require_archive_index()
    if any(item["id"] == record["archive_id"] for item in tracker.archives):
        tracker.delete_archive(record["archive_id"])
        yield _SERVICE_PAUSE
    else:
        tracker._remove_present(tracker.archive_dir + "/" + record["archive_id"] + ".ndjson")
        yield None
    steps = _drop_staging(tracker)
    try:
        for _ in steps: yield None
    finally: steps.close()
    tracker._remove_present(tracker.reactivate_path + ".commit.json")
    yield None


def recover_steps(tracker):
    record = _read_record(tracker)
    yield None
    if record is None:
        steps = _drop_staging(tracker)
        try:
            for _ in steps: yield None
        finally: steps.close()
        tracker._remove_present(tracker.reactivate_path + ".commit.json.tmp")
        return
    installed = _install_steps(tracker, record)
    try:
        for _ in installed: yield None
    except OSError as error: raise needs_space(error)   # rc21 (R5): recovery_needs_space
    finally: installed.close()
    tracker._reactivation_recovered = True
    # Read the archive index before retrying its publication. An installed
    # transaction remains safe to use if only source-archive cleanup fails.
    tracker._load_archives_at_start()
    cleanup = _cleanup_steps(tracker, record)
    try:
        for _ in cleanup: yield None
    except (OSError, ValueError) as error:
        log("WARN", "TRACK", "Project reactivated; archive cleanup will be retried (%s)." % error)
    finally: cleanup.close()


_UNAVAILABLE = (OSError, ValueError, TypeError, AttributeError, KeyError)


def apply_event(tracker, event):
    """The handler of a project_reactivated event: adopt its project, no yield.

    The boot replay validates the metadata first, in steps
    (validated_event_steps), and hands the result over in
    tracker._prepared_reactivation. Otherwise (the live adoption, as in rc11,
    and tools) the same steps are driven here synchronously."""
    prepared, tracker._prepared_reactivation = tracker._prepared_reactivation, None
    try:
        if prepared is not None and prepared[0] is event:
            candidate = prepared[1]
        else:
            candidate = drive_steps(_validated_steps(tracker, event, tracker.point_store))
        _prepare(tracker, candidate, tracker.point_store)
        _publish(tracker, event, candidate)
    except _UNAVAILABLE as error:
        raise ReactivationUnavailable("Reactivation metadata unavailable; files retained: %s" % error)


def validated_event_steps(tracker, event, store):
    """Read and validate the metadata of event against store in steps (#134 D1).

    Changes nothing the tracker publishes. Returns the candidate to adopt, or
    None when the project is adopted already."""
    try:
        return (yield from _validated_steps(tracker, event, store))
    except _UNAVAILABLE as error:
        raise ReactivationUnavailable("Reactivation metadata unavailable; files retained: %s" % error)


def _validated_steps(tracker, event, store):
    archive_id, project_id = event["archive_id"], event["project_id"]
    if tracker._project(project_id):
        if tracker._reactivation_receipts.get(archive_id) != project_id:
            raise ValueError("Reactivation project ID collision.")
        return None
    yield _STEP
    digest = yield from tracker._journal_digest_steps(_metadata_path(tracker, event))
    if list(digest) != event["metadata_digest"]:
        raise ValueError("Reactivation metadata is damaged; files retained.")
    candidate = type(tracker)(tracker.path, autoload=False, point_store_autoload=False)
    empty_store, candidate.point_store = candidate.point_store, store
    try:
        loaded = yield from candidate._read_checkpoint_steps(_metadata_path(tracker, event), True)
        if loaded is None: raise ValueError("Reactivation metadata is incomplete.")
        yield from candidate._validate_checkpoint_steps(*loaded)
        candidate.projects = loaded[0]["projects"]
        if len(candidate.projects) != 1 or candidate.projects[0]["id"] != project_id:
            raise ValueError("Reactivation project does not match its commit.")
    finally:
        candidate.point_store = empty_store
    yield _STEP
    return candidate


def _prepare(tracker, candidate, store):
    """Pack the validated project against store and check its profiles; publishes nothing."""
    if candidate is None:
        return
    empty_store, candidate.point_store = candidate.point_store, store
    try:
        candidate._pack_projects()
    finally:
        candidate.point_store = empty_store
    for key, profile in candidate.profiles.items():
        if key in tracker.profiles and tracker.profiles[key] != profile:
            raise ValueError("Reactivation measurement profile conflicts with active data.")


def _publish(tracker, event, candidate):
    """Publish a prepared project; the point manifest is already durable."""
    if candidate is None:
        return
    archive_id, project_id = event["archive_id"], event["project_id"]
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


def _existing_steps(tracker, archive_id):
    # Finish cleanup before another import can replace the transaction slot.
    pending = _read_record(tracker)
    if pending:
        if pending["phase"] != "installed":
            raise ValueError("A reactivation must finish at startup before retrying.")
        cleanup = _cleanup_steps(tracker, pending)
        try:
            for item in cleanup: yield item
        finally: cleanup.close()
    existing = tracker._reactivation_receipts.get(archive_id)
    if existing and tracker._project(existing):
        result = {"id": existing, "already_active": True, "legacy_values_skipped": 0}
        yield result; return
    tracker._require_archive_index()
    metadata = tracker._archive_metadata(archive_id)
    project_id = metadata["project_id"]
    if tracker._project(project_id):
        result = {"id": project_id, "already_active": True, "archive_retained": True,
                  "legacy_values_skipped": 0}
        yield result; return


def _verify_steps(tracker, archive_id):
    metadata = tracker._archive_metadata(archive_id)
    if len(tracker.projects) >= MAX_PROJECTS:
        raise ValueError("Reactivation would exceed the active project limit.")
    available = tracker.feature_limit() - tracker.feature_count()
    if int(metadata.get("point_count", 0)) > available:
        raise ValueError("Reactivation would exceed the active point limit.")
    verified = None
    steps = tracker._verify_archive_steps(archive_id)
    try:
        for value in steps:
            if value is None: yield None
            else: verified = value
    finally: steps.close()
    if not verified or not verified.get("valid"):
        raise ValueError("Archive verification failed.")
    if verified["point_count"] > available:
        raise ValueError("Reactivation would exceed the active point limit.")
    temporary = (int(metadata.get("size_bytes", 0)) * 3 + 32768) * 5 // 4
    if not tracker.storage_capacity(temporary, force=True)["writable"]:
        raise StorageReserveError("Not enough flash for additive reactivation and the reserve.")
    yield verified


def _active_id_exists(tracker, key):
    for project in tracker.projects:
        if project["id"] == key: return True
        for line in project["lines"]:
            if line["id"] == key: return True
        for point in project["points"]:
            if point["id"] == key: return True
    return False


def _same_offsets(left, right):
    for key, values in left.items():
        other = right.get(key, ())
        if len(values) != len(other) or any(a != b for a, b in zip(values, other)):
            return False
    return not any(values and key not in left for key, values in right.items())


def _validate_staged_metadata_steps(stage, probe):
    """Read and validate the staged metadata against probe in steps (#134 D1)."""
    candidate = type(stage)(stage.path, autoload=False, point_store_autoload=False)
    empty_store, candidate.point_store = candidate.point_store, probe
    try:
        loaded = yield from candidate._read_checkpoint_steps(stage.checkpoint_path, True)
        if loaded is None: raise ValueError("Reactivation metadata is incomplete.")
        yield from candidate._validate_checkpoint_steps(*loaded)
        candidate.projects = loaded[0]["projects"]
        candidate._pack_projects()
    finally: candidate.point_store = empty_store


def _stage_steps(tracker, stage, metadata, verified):
    available = tracker.feature_limit() - tracker.feature_count()
    project_id = metadata["project_id"]
    progress = tracker.operation_progress
    stage._batch_restore = True
    stage._event_sequence = max(tracker._event_sequence, tracker.point_store.max_order)
    stage.point_store.strings = list(tracker.point_store.strings)
    stage.point_store._string_codes = dict((s, i) for i, s in enumerate(stage.point_store.strings))
    progress.update(state="writing", total=verified["point_count"])
    errors_before, summary, check = _legacy_error_count(), {}, {}
    archive_path = tracker.archive_dir + "/" + metadata["id"] + ".ndjson"
    with open(archive_path, "r") as source:
        records = stage._ndjson_records(source, check)
        events = stage._events_for_backup(records, available, check, summary)
        try:
            for event in events:
                if event is None: yield None; continue
                kind = event["event"]
                key = (event["project"]["id"] if kind == "project_created" else
                       event["line"]["id"] if kind == "line_started" else
                       event["point"]["id"] if kind == "asset_added" else None)
                if key is not None and _active_id_exists(tracker, key):
                    raise ValueError("Archived feature ID conflicts with active data.")
                if kind == "line_started":
                    # Old deleted/archived line records may still be in the
                    # live generation. Existing tombstones clear them on
                    # replay before any replacement vertices are appended.
                    for _ in range(len(tracker.point_store.offsets.get(key, ()))):
                        stage._event_sequence += 1
                        stage.point_store.remove_last(stage._event_sequence, key)
                        yield None
                stage._append(event, defer_index=True)
                if kind in ("vertex_added", "asset_added"): progress["processed"] += 1
                yield None
        finally: events.close(); records.close()
    if summary["projects"] != [project_id]:
        raise ValueError("Archive must contain exactly its indexed project.")
    for key, profile in stage.profiles.items():
        if key in tracker.profiles and tracker.profiles[key] != profile:
            raise ValueError("Archived measurement profile conflicts with active data.")
    stage.active_project_id, stage.active_line_id = project_id, None
    stage._sync_journal(close=True); stage.point_store.close()
    stage._write_checkpoint(); yield _SERVICE_PAUSE
    probe = FlashPointStore(stage.point_path, autoload=False)
    if probe._load_manifest(recover=False):
        scan = probe._scan_generation_steps(strict=True)
        try:
            for _ in scan: yield None
        finally: scan.close()
    if (probe.max_order != stage.point_store.max_order or
            not _same_offsets(probe.offsets, stage.point_store.offsets)):
        raise ValueError("Reactivation point verification failed.")
    yield from _validate_staged_metadata_steps(stage, probe)
    yield {"features": summary["features"], "legacy_values_skipped": _legacy_error_count() - errors_before}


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
    journal_number = max([n for n, _p in tracker._segment_files(strict=True)] +
                         [tracker._segment_number]) + 1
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


def _refresh_index(tracker):
    """Publish the index best-effort: it is a hint, the reactivation stands (#41 D1, D6)."""
    try:
        tracker._write_index()
    except OSError as error:
        tracker._pending_point_events += 1
        log("WARN", "TRACK", "Project reactivated; survey index not refreshed (%s)." % error)


def _finish_steps(tracker, stage, record):
    progress = tracker.operation_progress
    project_id, order, journal_number = record["project_id"], record["order"], record["journal_segment"]
    tracker.point_store.adopt_additive(stage.point_store, record["generation"],
                                      record["segments"], record["points"])
    tracker._event_sequence = order
    tracker._segment_number = journal_number + 1
    tracker._apply(_event(record))
    # Its lines and assets are evidence now (#133 D7); nothing in between issues an id.
    tracker._raise_high_water(tracker._project(project_id) or {})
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


def reactivate_steps(tracker, archive_id, request_id=None):
    progress = tracker.operation_progress
    progress.update(operation="reactivate_archive", archive_id=archive_id, state="verifying",
                    processed=0, total=0, error=None, result=None, request_id=request_id)
    stage, adopted = None, False
    # #146 P-T: from the commit rename attempt through completed RAM adoption any
    # failure or cancellation refuses the tracker and trips; the boot completes the
    # installation (record present) or drops the unpublished staging.
    attempt = [0]
    try:
        steps = _existing_steps(tracker, archive_id)
        try:
            for value in steps:
                if isinstance(value, dict):
                    progress.update(state="complete", result=value)
                    yield value; return
                yield value
        finally: steps.close()
        metadata = tracker._archive_metadata(archive_id)
        verified = None
        steps = _verify_steps(tracker, archive_id)
        try:
            for value in steps:
                if isinstance(value, dict): verified = value
                else: yield value
        finally: steps.close()
        tracker._sync_journal(close=True); tracker.point_store.close()
        steps = _drop_staging(tracker)
        try:
            for _ in steps: yield None
        finally: steps.close()
        stage = type(tracker)(tracker.reactivate_path + ".stage", point_store_geometry_cache=False)
        # Staging flushes count in the live tracker's per-sample maximum (#41 review r2).
        stage.point_store.flush_hook = tracker._note_point_flush
        steps = _stage_steps(tracker, stage, metadata, verified)
        try:
            for value in steps:
                if isinstance(value, dict): summary = value
                else: yield value
        finally: steps.close()
        steps = _record_steps(tracker, stage, metadata, summary)
        try:
            for value in steps:
                if isinstance(value, dict): record = value
                else: yield value
        finally: steps.close()
        progress.update(state="committing")
        _write_record(tracker, record, attempt)
        steps = _install_steps(tracker, record)
        try:
            for item in steps: yield item
        finally: steps.close()
        steps = _finish_steps(tracker, stage, record)
        try:
            for item in steps:
                if item == "adopted": adopted = True
                else: yield item
        finally: steps.close()
    except BaseException as error:
        if attempt[0] and not adopted:
            _gc_disable()
            tracker._refuse_after_commit(12)
        progress.update(state="failed", error=str(error))
        raise
    finally:
        if stage is not None:
            stage._sync_journal(close=True); stage.point_store.close()
        if not attempt[0]:
            cleanup = _drop_staging(tracker)
            try:
                for _ in cleanup: pass
            finally: cleanup.close()
