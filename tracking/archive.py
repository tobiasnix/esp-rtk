# SPDX-License-Identifier: AGPL-3.0-only
"""Project archives: write, verify, reactivate and stream archived projects."""
import os
import ujson
from fsutil import replace_json, promote_file
from pointstore import _compact
try:
    import hashlib
except ImportError:  # pragma: no cover
    import uhashlib as hashlib
from cfg import log
from tracking.common import (ARCHIVE_VERTEX_BYTES, LEGACY_SCHEMA_VERSIONS, SCHEMA_VERSION,
                             _ENOENT, _expanded_archive_record, _now_seconds,
                             _strip_derived_fields)
from tracking.guards import ArchiveIndexUnavailable, ArchiveNotFound, StorageReserveError
from tracking.validation import _validate_coordinate, _validate_legacy_coordinate


class ArchiveIndexUncertain(OSError):
    """Moving the old archive index or publishing the new one failed: the
    outcome is unknown until the index is read back."""


def _missing(error):
    return bool(error.args) and error.args[0] == _ENOENT


def _read_archive_index(path):
    """The archive list of the index file at path; None when there is no
    file. ValueError for a file that is no archive index, OSError for a
    read error."""
    try:
        with open(path, "r") as source:
            value = ujson.loads(source.read())
    except OSError as error:
        if _missing(error): return None
        raise
    if not isinstance(value, dict) or value.get("kind") != "survey_archive_index":
        raise ValueError("No archive index.")
    return value.get("archives") or []


class ArchiveMixin:
    def _load_archives(self):
        """Read the archive index into self.archives; True when it was read.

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
        """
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
        # Its archive and project ids are identifier evidence: an index read
        # after the boot pass raises the mark before the next id (#133 D7, R-68).
        self._ev = [0, 0, 0]
        for _ in self._evidence_steps(archives=archives): pass
        self._adopt_evidence()
        return True

    def _load_archives_at_start(self):
        """The start-up read: an index that cannot be read leaves the list
        empty and unverified (archive writes wait for a good re-read)."""
        self.archives_unverified = not self._load_archives()
        if self.archives_unverified:
            log("WARN", "TRACK", "Archive index unreadable at start-up; archive actions "
                "answer 503 until it is read again.")

    def _readable_temporary_index(self):
        """Whether index.json.tmp holds an archive index; False when it is
        missing or no index, an OSError (a read error) propagates."""
        try:
            return _read_archive_index(self.archive_index_path + ".tmp") is not None
        except (ValueError, TypeError, AttributeError):
            return False

    def _archive_recovery_candidate(self):
        # Target presence is checked by the caller. An I/O error never permits
        # selecting a potentially older candidate; .previous is new in #85b.
        for suffix in (".tmp", ".previous"):
            path = self.archive_index_path + suffix
            try:
                if _read_archive_index(path) is not None:
                    return path
            except (ValueError, TypeError, AttributeError):
                if suffix == ".previous":
                    raise OSError("Previous archive index is invalid; files retained.")
        return None

    def _promote_archive_index(self):
        """Promote a validated tmp/previous only when the target is absent.

        An existing or unreadable target is authoritative. Errors retain the
        candidates, and mutations wait until publication can be completed.
        """
        if self._archive_index_present():
            return False
        candidate = self._archive_recovery_candidate()
        if candidate is None:
            return False
        promote_file(candidate, self.archive_index_path, os,
                     lambda path: _read_archive_index(path) is not None)
        return True

    def _archive_index_present(self):
        """Whether index.json exists; an error other than ENOENT propagates."""
        try:
            os.stat(self.archive_index_path)
            return True
        except OSError as error:
            if not _missing(error): raise
            return False

    def _require_archive_index(self):
        """Before an archive mutation changes anything: an index left
        unverified is read again and a .tmp without index is promoted; the
        flag is cleared (and the recovery logged) only when both worked.
        ArchiveIndexUnavailable otherwise."""
        if self.archives_unverified and not self._load_archives():
            raise ArchiveIndexUnavailable("Archive index is not readable; try again.")
        try:
            self._promote_archive_index()
        except OSError:
            raise ArchiveIndexUnavailable("Archive index is not readable; try again.")
        if self.archives_unverified:
            self.archives_unverified = False
            log("INFO", "TRACK", "Archive index read again; archive actions are available.")

    def _write_archive_index(self):
        """Publish the verified list, retaining the predecessor until commit.

        The .previous recovery path replaces the former unlink window. A
        definite failure rolls back; uncertainty is settled by the owner's
        index read-back before RAM/API can claim a deletion committed.
        """
        try: os.mkdir(self.archive_dir)
        except OSError: pass
        self._promote_archive_index()
        payload = {"kind": "survey_archive_index", "schema_version": SCHEMA_VERSION,
                   "archives": self.archives}
        def write(path):
            with open(path, "w") as target: target.write(ujson.dumps(payload))
        def valid(path):
            return _read_archive_index(path) is not None
        try:
            replace_json(self.archive_index_path, write, valid, fs=os)
        except Exception as error:
            raise ArchiveIndexUncertain("Archive index publication failed (%s)." % error)

    def archive_project(self, project_id):
        """Archive, then compact(); for tools and tests, never from a running task."""
        result = self._finish_steps(self._archive_project_steps(project_id))
        self.compact()
        return result

    async def archive_project_async(self, project_id, extra=None):
        """extra: {"stakeout_data": bool} for the archive metadata; other keys are ignored."""
        result = await self._finish_steps_async(self._archive_project_steps(project_id, extra))
        await self.compact_async()
        return result

    def _archive_project_steps(self, project_id, extra=None):
        """Write, parse and hash one restorable project before removing it."""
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
        if self._present(final_path):
            # The rename below would replace it (#133): refused before any write.
            raise OSError("Archive file %s exists already; nothing was archived." % final_path)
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

    def verify_archive_path(self, path):
        return self._finish_steps(self._verify_archive_path_steps(path))

    def _verify_archive_path_steps(self, path):
        """Check an archive's structure and digest; schema 4-5 archives are accepted.

        Coordinates are checked by the rule of the archive's own schema. For a
        legacy archive that is the rule older firmware applied when it wrote
        the archive (vertex and asset coordinate); the derived
        projected_coordinate was never checked then and is converted value by
        value on reactivation instead.
        """
        digest = hashlib.sha256(); records = points = 0
        projects, lines, header, footer = set(), set(), False, False
        check = _validate_coordinate
        try:
            with open(path, "r") as source:
                for index, raw in enumerate(source):
                    original = ujson.loads(raw)
                    value = _expanded_archive_record(original)
                    if isinstance(value,dict) and value.get("record") == "integrity":
                        expected = value
                        break
                    digest.update(raw.encode("utf-8")); records += 1
                    kind=value.get("record")
                    if kind=="header":
                        schema=value.get("schema_version")
                        header=(index==0 and value.get("kind")=="survey_backup" and
                                schema in LEGACY_SCHEMA_VERSIONS+(SCHEMA_VERSION,))
                        if header and schema in LEGACY_SCHEMA_VERSIONS:
                            check=_validate_legacy_coordinate
                    elif kind=="project": projects.add((value.get("project")or{}).get("id"))
                    elif kind=="line":
                        if value.get("project_id") not in projects: raise ValueError("line order")
                        lines.add((value.get("line")or{}).get("id"))
                    elif kind=="vertex":
                        if value.get("line_id") not in lines: raise ValueError("vertex order")
                        check(value.get("coordinate"))
                        if not isinstance(value.get("measurement"),dict):raise ValueError("measurement")
                        points+=1
                    elif kind=="asset":
                        if value.get("project_id") not in projects:raise ValueError("asset order")
                        point=value.get("point")or{};check(point.get("coordinate"));points+=1
                    elif kind=="footer":footer=True
                    else:raise ValueError("record")
                    if index % 4 == 3: yield None
                else:
                    yield {"valid": False, "error": "integrity_record_missing"}; return
                if source.read().strip():
                    yield {"valid": False, "error": "trailing_records"}; return
            checksum = self._hex_digest(digest)
            if (not header or not footer or expected.get("algorithm") != "sha256" or
                    expected.get("content_sha256") != checksum or
                    expected.get("records") != records):
                yield {"valid": False, "error": "checksum_mismatch"}; return
            yield {"valid": True, "sha256": checksum,"point_count":points}
        except (OSError, ValueError, TypeError, AttributeError):
            yield {"valid": False, "error": "archive_invalid"}

    def verify_archive(self, archive_id):
        return self._finish_steps(self._verify_archive_steps(archive_id))

    def reactivate_archive(self, archive_id):
        result = self._finish_steps(self._reactivate_archive_steps(archive_id))
        return self._project(result["id"])

    async def verify_archive_async(self, archive_id):
        return await self._finish_steps_async(self._verify_archive_steps(archive_id))

    async def reactivate_archive_async(self, archive_id, request_id=None):
        """Returns {"id": <project id>, "legacy_values_skipped": <count>}."""
        return await self._finish_steps_async(self._reactivate_archive_steps(archive_id, request_id))

    def _archive_metadata(self, archive_id):
        metadata = next((item for item in self.archives if item["id"] == archive_id), None)
        if not metadata: raise ArchiveNotFound("Archive not found.")
        return metadata

    def archive_metadata(self, archive_id):
        """A copy of the index entry of archive_id; ArchiveNotFound when there is none.

        For a deletion's checks: an unverified index is read again first
        (_require_archive_index, ArchiveIndexUnavailable when that fails), so
        ownership is never judged on a stale list."""
        self._require_archive_index()
        return dict(self._archive_metadata(archive_id))

    def project_id_in_use(self, project_id, except_archive=None):
        """Whether a live project or an archive other than except_archive
        carries project_id (the owners of its stakeout folder)."""
        if any(project["id"] == project_id for project in self.projects):
            return True
        return any(item.get("project_id") == project_id and item["id"] != except_archive
                   for item in self.archives)

    def delete_archive(self, archive_id):
        """Remove an archive's file, then publish the index without its entry.

        Returns {"archive_id", "project_id", "freed_bytes"} (the file size
        before the removal, 0 when the file was missing already). Nothing
        reads the archive's records. Raises only while the deletion is not
        published, then nothing but the file is gone: a cut or an error
        after the removal leaves the entry with a missing file (verify:
        archive_missing), which a second deletion clears. An index
        preparation error restores the list in RAM (OSError); an unclear
        publication is settled by reading the index back (_settle_archive_index).
        """
        self._require_archive_index()
        metadata = self._archive_metadata(archive_id)
        path = self.archive_dir + "/" + archive_id + ".ndjson"
        try:
            freed = os.stat(path)[6]
        except OSError as error:
            if not _missing(error): raise
            freed = 0
        try:
            os.remove(path)
        except OSError as error:
            if not _missing(error): raise
        previous = self.archives
        self.archives = [item for item in previous if item["id"] != archive_id]
        published = False
        try:
            try:
                self._write_archive_index()
            except ArchiveIndexUncertain as error:
                self._settle_archive_index(archive_id, previous, error)
            published = True
        except Exception:
            # Not BaseException: a power cut keeps whatever reached the flash.
            self.archives = previous
            raise
        finally:
            self._status_cache = None
            # The file's bytes are free whatever became of the index; after
            # a published deletion the caller measures once it has answered.
            if not published: self.invalidate_storage_sample()
        return {"archive_id": archive_id, "project_id": metadata.get("project_id"),
                "freed_bytes": freed}

    def _settle_archive_index(self, archive_id, previous, error):
        """After an unclear publication only an index read back decides: a
        valid one without archive_id is the deletion's success, a valid one
        with it re-raises error (RAM follows the flash). An index that cannot
        be read keeps previous in RAM, sets archives_unverified (archive
        mutations wait for a good read) and raises ArchiveIndexUnavailable."""
        if not self._load_archives():
            self.archives = previous
            self.archives_unverified = True
            log("WARN", "TRACK", "The archive index is unverified after %s" % error)
            raise ArchiveIndexUnavailable("Archive index is not readable; try again.")
        if any(item["id"] == archive_id for item in self.archives):
            raise error

    def _verify_archive_steps(self, archive_id):
        """Check an indexed archive's file and index digest; the last step is the result.

        A missing file is archive_missing; a failed result of the file check
        is returned unchanged, and only a valid file is compared with the
        index digest (index_checksum_mismatch).
        """
        metadata = self._archive_metadata(archive_id)
        path = self.archive_dir + "/" + archive_id + ".ndjson"
        try:
            os.stat(path)
        except OSError as error:
            if _missing(error):
                yield {"valid": False, "error": "archive_missing"}
                return
        verification = self._verify_archive_path_steps(path)
        result = None
        try:
            for item in verification:
                if item is None: yield None
                else: result = item
        finally: verification.close()
        if result.get("valid") and result.get("sha256") != metadata.get("sha256"):
            result = {"valid": False, "error": "index_checksum_mismatch"}
        yield result

    def _reactivate_archive_steps(self, archive_id, request_id=None):
        from tracking.reactivation import reactivate_steps
        steps = reactivate_steps(self, archive_id, request_id)
        try:
            for item in steps: yield item
        finally: steps.close()

    def _reactivation_files(self):
        folder, prefix = self.reactivate_path.rsplit("/", 1) if "/" in self.reactivate_path else (".", self.reactivate_path)
        return [(folder + "/" + name if folder != "." else name)
                for name in os.listdir(folder) if name.startswith(prefix)]

    def _recover_reactivation_steps(self):
        files = self._reactivation_files()
        if not any(path.startswith(self.reactivate_path + ".") for path in files):
            return
        from tracking.reactivation import recover_steps
        steps = recover_steps(self)
        try:
            for _ in steps: yield None
        finally: steps.close()

    async def _retire_reactivation_metadata(self, expected_event):
        # Only after compaction's durable required-checkpoint fence and covered
        # journal retirement: no permitted replay still depends on these files.
        import uasyncio as asyncio
        for path in self._reactivation_files():
            if self._event_sequence != expected_event:
                raise ValueError("Survey changed during metadata retirement.")
            if path.startswith(self.reactivate_path + "-") and path.endswith(".checkpoint.json"):
                self._remove_present(path)
                await asyncio.sleep_ms(1)

    def iter_compact_archive(self, project_id):
        """Internal text archive with compact measurements and full integrity."""
        digest, records = hashlib.sha256(), 0
        chunks = self.iter_backup_ndjson(project_id)
        try:
            for raw in chunks:
                value = ujson.loads(raw)
                if isinstance(value,dict) and value.get("record") == "integrity": continue
                if isinstance(value,dict) and value.get("record") == "header":
                    value["encoding"] = "compact-measurements-v1"
                elif isinstance(value,dict) and value.get("record") == "vertex":
                    measurement=_strip_derived_fields(dict(value["measurement"]))
                    quality=dict(measurement.get("quality") or {});quality.pop("limits",None)
                    measurement["quality"]=quality
                    value = ["v",value.get("project_id"),value["line_id"],
                             value["coordinate"],_compact(measurement)]
                elif isinstance(value,dict) and value.get("record") == "asset":
                    point=dict(value["point"]);measurement=_strip_derived_fields(dict(point.get("measurement")or{}))
                    quality=dict(measurement.get("quality")or{});quality.pop("limits",None)
                    measurement["quality"]=quality;point["measurement"]=_compact(measurement)
                    value=["a",value.get("project_id"),point]
                encoded=ujson.dumps(value)+"\n";digest.update(encoded.encode("utf-8"));records+=1
                yield encoded
        finally:
            chunks.close()
        yield ujson.dumps({"record":"integrity","algorithm":"sha256",
            "content_sha256":self._hex_digest(digest),"records":records})+"\n"
