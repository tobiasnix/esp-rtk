# SPDX-License-Identifier: AGPL-3.0-only
"""Map data, the GeoJSON and CSV export streams, and the raw store after a failed load."""
import os
import ujson
import geo
from pointstore import FlashSequence
from tracking.common import MAP_MEASUREMENT_KEYS, SCHEMA_VERSION, _sample_counts, _utc_fields
from tracking.frames import (CRS_NOTE, HEIGHT_KEYS, HEIGHT_REFERENCE, _assigned_tally, _assignment_count,
                             _count_frame, _effective_frame, _frame_assignment,
                             _frame_assignment_error, _frame_properties, _height_fields,
                             _line_frame)
from tracking.fixes import _coordinate_text, _distance_m


# The raw survey store after a final failed load (#138 D8, R-70): a ustar
# stream of the store files. Every byte goes through one reused 4-KiB buffer;
# the files are only read. Retained: one (name, size) per admitted file.
RAW_EXPORT_VERSION = 1
RAW_CHUNK = 4096
RAW_MAX_FILES = 256
RAW_MAX_SKIPPED = 64
RAW_NOTICE = "private survey data (coordinates and user text)"
_ZERO = bytes(512)
_ZERO_VIEW = memoryview(_ZERO)
# ustar header bytes 100-123: mode 0644, uid 0, gid 0.
_MODE_IDS = b"0000644\x000000000\x000000000\x00"
_HEX = "0123456789abcdef"


def _raw_name_ok(name):
    """Printable ASCII without '/' or '\\', 1 to 100 bytes: one ustar name field."""
    if not name or len(name) > 100:
        return False
    for char in name:
        if char < " " or char > "~" or char == "/" or char == "\\":
            return False
    return True


def _json_string(text):
    """text as an ASCII-only JSON string; anything else is escaped."""
    plain = True
    for char in text:
        if char < " " or char > "~" or char == '"' or char == "\\":
            plain = False
            break
    if plain:
        return '"' + text + '"'
    parts = ['"']
    for char in text:
        if " " <= char <= "~" and char != '"' and char != "\\":
            parts.append(char)
            continue
        code = ord(char)
        if code > 0xffff:
            code -= 0x10000
            for unit in (0xd800 + (code >> 10), 0xdc00 + (code & 0x3ff)):
                parts.append("\\u" + _HEX[unit >> 12] + _HEX[(unit >> 8) & 15] +
                             _HEX[(unit >> 4) & 15] + _HEX[unit & 15])
        else:
            parts.append("\\u" + _HEX[code >> 12] + _HEX[(code >> 8) & 15] +
                         _HEX[(code >> 4) & 15] + _HEX[code & 15])
    parts.append('"')
    return "".join(parts)


def _json_value(value):
    """None, bools, ints, strings and dicts of them as ASCII-only JSON (sorted keys)."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return "%d" % value
    if isinstance(value, dict):
        return "{" + ",".join([_json_string(key) + ":" + _json_value(value[key])
                               for key in sorted(value)]) + "}"
    return _json_string(value if isinstance(value, str) else str(value))


def _raw_skip(listing, name):
    if len(listing["skipped"]) < RAW_MAX_SKIPPED:
        listing["skipped"].append(name)
    else:
        listing["skipped_more"] += 1


def _raw_add(listing, name, size):
    if len(listing["files"]) < RAW_MAX_FILES:
        listing["files"].append((name, size))
    else:
        _raw_skip(listing, name)


def _raw_path(directory, name):
    return name if directory == "." else directory + "/" + name


def raw_store_listing(path, archives=False):
    """The one listing of a raw export of the store at path (#138 D8); read-only.

    files: (member name, size) of the admitted regular root files named
    path's base + "." and, with archives, of base + ".archives/" (sorted, at
    most RAW_MAX_FILES); the size is the one stat at listing time and limits
    the member. skipped: other folders, names that are not printable ASCII
    within the ustar name field, and files beyond the cap (at most
    RAW_MAX_SKIPPED names, the rest counted in skipped_more). unreadable:
    entries whose stat or folder listing failed. Only the root listing raises.
    Folders are walked with os.ilistdir, one entry at a time: no whole folder is
    held, only the admitted records up to the caps (#138 R-72)."""
    directory, base = ".", path
    if "/" in path:
        directory, base = path.rsplit("/", 1)
    prefix, archive_folder = base + ".", base + ".archives"
    listing = {"directory": directory, "files": [], "skipped": [], "skipped_more": 0,
               "unreadable": [], "archives": bool(archives)}
    for item in os.ilistdir(directory or "/"):
        name = item[0]
        if not name.startswith(prefix):
            continue
        if not _raw_name_ok(name):
            _raw_skip(listing, name)
            continue
        full = _raw_path(directory, name)
        try:
            info = os.stat(full)
        except OSError:
            _raw_unreadable(listing, name)
            continue
        if not info[0] & 0x4000:
            _raw_add(listing, name, info[6])
        elif name != archive_folder:
            _raw_skip(listing, name)
        elif archives:
            _raw_list_archives(listing, name, full)
    listing["files"].sort()
    listing["skipped"].sort()
    listing["unreadable"].sort()
    return listing


def _raw_unreadable(listing, name):
    if len(listing["unreadable"]) < RAW_MAX_SKIPPED:
        listing["unreadable"].append(name)
    else:
        listing["skipped_more"] += 1


def _raw_list_archives(listing, name, full):
    try:
        entries = os.ilistdir(full)
    except OSError:
        _raw_unreadable(listing, name + "/")
        return
    for entry in entries:
        item = entry[0]
        member = name + "/" + item
        if not _raw_name_ok(item):
            _raw_skip(listing, member)
            continue
        try:
            info = os.stat(full + "/" + item)
        except OSError:
            _raw_unreadable(listing, member)
            continue
        if info[0] & 0x4000:
            _raw_skip(listing, member)
        else:
            _raw_add(listing, member, info[6])


def _octal(buffer, offset, width, value):
    """width octal digits of value at offset, then a NUL; no intermediate string."""
    end = offset + width
    buffer[end] = 0
    while end > offset:
        end -= 1
        buffer[end] = 0x30 + (value & 7)
        value >>= 3


def _tar_header(buffer, head, name, size):
    """One ustar regular-file header in buffer[0:512]; head is the view on it.

    name is an admitted member name (ASCII): at most 100 bytes, or a folder
    prefix and a name of at most 100 bytes."""
    buffer[0:512] = _ZERO
    encoded = name.encode()
    if len(encoded) <= 100:
        buffer[0:len(encoded)] = encoded
    else:
        cut = encoded.rfind(b"/")
        buffer[345:345 + cut] = encoded[:cut]
        buffer[0:len(encoded) - cut - 1] = encoded[cut + 1:]
    buffer[100:124] = _MODE_IDS
    _octal(buffer, 124, 11, size)
    _octal(buffer, 136, 11, 0)                # mtime: the device clock may be unset
    buffer[148:156] = b"        "
    buffer[156] = 0x30                        # regular file
    buffer[257:265] = b"ustar\x0000"
    _octal(buffer, 148, 6, sum(head))
    buffer[155] = 0x20


def _text_member(buffer, view, head, name, pieces):
    """A member whose content is the ASCII text pieces() yields, streamed through buffer.

    pieces is called twice (size, then content) and must yield the same text."""
    size = 0
    for piece in pieces():
        size += len(piece)
    _tar_header(buffer, head, name, size)
    yield head
    fill = 0
    for piece in pieces():
        data = memoryview(piece.encode())
        offset = 0
        while offset < len(data):
            take = len(data) - offset
            if take > RAW_CHUNK - fill:
                take = RAW_CHUNK - fill
            buffer[fill:fill + take] = data[offset:offset + take]
            fill += take
            offset += take
            if fill == RAW_CHUNK:
                yield view
                fill = 0
    pad = -size % 512
    if pad:
        buffer[fill:fill + pad] = _ZERO_VIEW[:pad]
    if fill + pad:
        yield view[:fill + pad]


def _names(names):
    for index in range(len(names)):
        yield ("," if index else "") + _json_string(names[index])


def _lead_pieces(listing, info):
    def pieces():
        yield '{"format_version":%d,"content":%s' % (RAW_EXPORT_VERSION, _json_string(RAW_NOTICE))
        for key in sorted(info):
            yield ",%s:%s" % (_json_string(key), _json_value(info[key]))
        yield ',"archives":%s,"files":[' % ("true" if listing["archives"] else "false")
        files = listing["files"]
        for index in range(len(files)):
            yield '%s{"name":%s,"size":%d}' % ("," if index else "",
                                              _json_string(files[index][0]), files[index][1])
        yield '],"skipped":['
        yield from _names(listing["skipped"])
        yield '],"skipped_more":%d}' % listing["skipped_more"]
    return pieces


def _end_pieces(short, unreadable):
    def pieces():
        yield '{"complete":%s,"short":[' % ("false" if short or unreadable else "true")
        yield from _names(short)
        yield '],"unreadable":['
        yield from _names(unreadable)
        yield "]}"
    return pieces


def raw_tar_chunks(listing, info):
    """The ustar stream of a raw_store_listing, chunk by chunk (#138 D8).

    Members: RAW-EXPORT.json (format version, content notice, info such as
    boot_id and tracking_startup, the listing, skipped names), every listed
    file at exactly its listed size (a file that grew is cut; a shorter or
    unreadable one is zero-padded and named), RAW-EXPORT-END.json (complete,
    short and unreadable names), then the end-of-archive blocks. Every chunk
    is a memoryview of at most RAW_CHUNK bytes in the one reused buffer (or
    the zero block), so the caller writes (copies) it before asking for the
    next. Files are only opened for reading and closed again, also when the
    caller stops early."""
    buffer = bytearray(RAW_CHUNK)
    view = memoryview(buffer)
    head = view[:512]
    yield from _text_member(buffer, view, head, "RAW-EXPORT.json", _lead_pieces(listing, info))
    directory = listing["directory"]
    short, unreadable = [], list(listing["unreadable"])
    for name, size in listing["files"]:
        _tar_header(buffer, head, name, size)
        yield head
        sent, source = 0, None
        try:
            source = open(_raw_path(directory, name), "rb")
            while sent < size:
                count = source.readinto(buffer)
                if not count:
                    break
                if count > size - sent:
                    count = size - sent               # grown since the listing: cut
                sent += count
                yield view if count == RAW_CHUNK else view[:count]
        except OSError:
            unreadable.append(name)
        finally:
            if source is not None:
                source.close()
        owed = size - sent
        if owed:
            short.append(name)
        owed += -size % 512                           # zeros still owed, block padding included
        zeros = _ZERO_VIEW
        if owed > 512:
            buffer[0:512] = _ZERO
            for offset in range(512, RAW_CHUNK, 512):
                buffer[offset:offset + 512] = _ZERO
            zeros = view
        while owed:
            part = owed if owed < len(zeros) else len(zeros)
            yield zeros if part == len(zeros) else zeros[:part]
            owed -= part
    unreadable.sort()
    yield from _text_member(buffer, view, head, "RAW-EXPORT-END.json",
                            _end_pieces(short, unreadable))
    yield _ZERO_VIEW
    yield _ZERO_VIEW


class ExportMixin:
    def raw_export_refusal(self, safe_mode=False, attempt=None):
        """None when the raw store may be read now (#138 D8, R-70), else the refusal code.

        Eligible only in a final failed start-up: the start-up task beats in its
        error (final_load_failure names that attempt; safe mode never starts
        it), the survey is not loaded, no restore is pending or running, and
        no journal or point-store writer exists (an open writer is refused,
        never flushed or closed). attempt: the final attempt an export
        started in; a later attempt (a supervisor restart) ends it."""
        if self._loaded:
            return "survey_ready"
        if self._install_pending:
            return "restore_install_pending"
        if not (self.final_load_failure or safe_mode):
            return "survey_loading"
        if attempt is not None and self.final_load_failure != attempt:
            return "survey_loading"
        if self.maintenance_active():
            return "storage_busy"
        if self._journal_writer is not None or self.point_store._writer is not None:
            return "survey_writer_open"
        return None

    def iter_raw_store_tar(self, archives=False, info=None):
        """The raw store files as ustar chunks (raw_tar_chunks); the listing is taken now.

        Only path names of this tracker are used: it works on a tracker that
        never loaded (a failed load, safe mode) and touches none of its state."""
        return raw_tar_chunks(raw_store_listing(self.path, archives), info or {})

    @staticmethod
    def _map_measurement(measurement):
        measurement = measurement or {}
        result = {key: measurement.get(key) for key in MAP_MEASUREMENT_KEYS}
        result["recorded_at_utc"], result["clock_unsynced"] = _utc_fields(
            measurement.get("recorded_at"))
        return result

    def map_data(self, limit=500, project_id=None, since_revision=None):
        return ujson.loads("".join(self.iter_map_data(limit, project_id, since_revision)))

    def iter_map_data(self, limit=500, project_id=None, since_revision=None):
        """Emit a map incrementally so HTTP can yield between flash reads."""
        limit = max(1, min(int(limit), 500))
        project = self._project(project_id)
        if not project:
            yield ujson.dumps({"project_id": project_id, "lines": [], "points": [],
                               "truncated": False, "revision": self._event_sequence})
            return
        if since_revision is not None:
            since_revision = max(0, int(since_revision))
            if since_revision >= self._map_change_floor:
                changes = [dict(change) for change in self._map_changes
                           if change["revision"] > since_revision and
                           change.get("project_id") == project["id"]]
                yield ujson.dumps({"project_id": project["id"], "revision": self._event_sequence,
                        "changes": changes,
                        "profiles": self._map_profiles(
                            change["point"]["measurement"].get("profile_id")
                            for change in changes if change.get("op") == "asset"),
                        "delta": True})
                return
        # Capture the population before yielding; points appended while a map
        # is transmitted are subsequently available through its revision delta.
        # A preview must never rebuild a summary from every flash vertex.
        # Summary preparation has its own cooperative path. A missing/stale
        # length is explicitly unknown until that path has caught up.
        lines = []
        for line in project["lines"]:
            count = len(line["coordinates"])
            summary = line.get("_summary") or {}
            length = (round(float(summary["length_m"]), 3)
                      if summary.get("vertex_count") == count and
                      summary.get("length_m") is not None else
                      0.0 if count < 2 else None)
            lines.append((line, count, {"id": line["id"], "name": line["name"],
                          "state": line["state"], "vertex_count": count, "length_m": length}))
        points = list(project["points"][-limit:])
        point_count = len(project["points"])
        revision = self._event_sequence
        truncated = False
        yield '{"project_id":%s,"revision":%s,"lines":[' % (
            ujson.dumps(project["id"]), revision)
        for line_index, (line, count, metadata) in enumerate(lines):
            if line_index:
                yield ","
            coordinates = line["coordinates"]
            step = max(1, count // limit)
            selected_count = (count + step - 1) // step
            start = max(0, selected_count - limit) * step
            truncated = truncated or min(selected_count, limit) < count
            yield ujson.dumps(metadata)[:-1] + ',"coordinates":['
            rows = (coordinates.store.iter_map_coordinates(coordinates.line_id, start, count, step)
                    if isinstance(coordinates, FlashSequence) else None)
            try:
                for index in range(start, count, step):
                    coordinate = next(rows) if rows is not None else coordinates[index]
                    yield ("," if index != start else "") + ujson.dumps(coordinate)
            finally:
                if rows is not None:
                    rows.close()
            yield "]}"
        yield '],"points":['
        truncated = truncated or len(points) < point_count
        profile_ids = []
        for index, point in enumerate(points):
            measurement = point.get("measurement", {})
            profile_id = measurement.get("profile_id")
            if profile_id and profile_id not in profile_ids:
                profile_ids.append(profile_id)
            yield ("," if index else "") + ujson.dumps({"id": point["id"], "type": point["object_type"],
             "name": point["name"], "note": point.get("note", ""),
             "coordinate": point["coordinate"], "line_id": point.get("line_id"),
             "chainage_m": point["chainage_m"],
             "recorded_at": measurement.get("recorded_at"),
             "receiver_accuracy": measurement.get("receiver_accuracy"),
             "measurement": self._map_measurement(measurement)})
        yield '],"profiles":%s,"truncated":%s}' % (
            ujson.dumps(self._map_profiles(profile_ids)), "true" if truncated else "false")

    def _geojson_line_properties(self, line, length_m):
        properties = {"line_id": line["id"], "name": line["name"],
                      "object_type": "survey_line",
                      "recording_mode": line.get("recording_mode", "survey"),
                      "state": line["state"], "length_m": round(length_m, 3)}
        properties.update(line["properties"])
        return properties

    def iter_geojson(self, project_id=None):
        """Yield GeoJSON text without materializing a line's flash sequences.

        Each coordinate, expanded measurement and asset is a separate chunk so
        an HTTP caller can yield to other services between flash reads. Each
        line's vertices are captured when its output begins and read
        sequentially in two passes (geometry, measurements); a point undone or
        added meanwhile does not change that line in this file, including its
        frame tally.

        The frame assignment is taken in the same step as the head; when it or
        the project is replaced while the export runs, the stream stops with
        frame_export_changed instead of mixing two states (E16).
        """
        project = self._project(project_id)
        if not project:
            raise ValueError("Project not found.")
        snapshot = project.get("frame_assignment")
        assignment = _frame_assignment(project)
        head = ""
        if assignment:
            head = ',"frame_assignment":' + ujson.dumps({
                "reference_frame": assignment["reference_frame"],
                "reference_frame_epoch": assignment["reference_frame_epoch"],
                "assigned_at_utc": _utc_fields(assignment["assigned_at"])[0],
                "count": _assignment_count(assignment)})
        yield ('{"type":"FeatureCollection","name":' +
               ujson.dumps(project["name"]) + ',"schema_version":' +
               str(SCHEMA_VERSION) + ',"crs_note":' + ujson.dumps(CRS_NOTE) + head +
               ',"features":[')
        scopes = assignment["lines"] if assignment else {}
        first_feature = True
        for line in project["lines"]:
            self._check_export_snapshot(project, snapshot, True)
            entry = scopes.get(line["id"]) or (0, 0)
            line_stream = self._iter_geojson_line(
                line, first_feature, (entry[0], entry[1], snapshot, project))
            try:
                for chunk in line_stream:
                    yield chunk
            finally:
                line_stream.close()
            first_feature = False
        self._check_export_snapshot(project, snapshot, True)
        in_scope = assignment["points"][0] if assignment else 0
        for index, point in enumerate(project["points"]):
            self._check_export_snapshot(project, snapshot)
            yield self._geojson_point_text(point, first_feature,
                                           assignment if index < in_scope else None)
            first_feature = False
        self._check_export_snapshot(project, snapshot, True)
        yield ']}'

    def _check_export_snapshot(self, project, assignment, full=False):
        """Stop an export whose project or frame assignment changed since it began.

        An assignment is replaced, never changed in place, so an identity check
        tells whether it still holds; full also checks that the project itself
        was not replaced (restore) or deleted. O(1), O(projects) with full.
        """
        if (project.get("frame_assignment") is not assignment or
                full and self._project(project["id"]) is not project):
            raise _frame_assignment_error("frame_export_changed")

    def _line_locators(self, line, count):
        """A snapshot of the locators of a flash line's first count vertices, else None."""
        coordinates, measurements = line["coordinates"], line["measurements"]
        if (isinstance(coordinates, FlashSequence) and
                isinstance(measurements, FlashSequence) and
                coordinates.store is measurements.store and
                coordinates.line_id == measurements.line_id):
            return coordinates.store.line_locators(coordinates.line_id, count)
        return None

    def _line_rows(self, line, count, locators, include_measurement):
        """(coordinate, measurement or None) of the line's first count vertices, in order.

        A flash line reads its locator snapshot sequentially (one open file per
        segment); a line held in RAM (locators None) is read by index.
        """
        if locators is None:
            coordinates, measurements = line["coordinates"], line["measurements"]
            for index in range(count):
                yield (coordinates[index],
                       measurements[index] if include_measurement and
                       index < len(measurements) else None)
            return
        sequence = line["coordinates"]
        rows = sequence.store.iter_locators(
            sequence.line_id, locators[:count] if count < len(locators) else locators,
            include_measurement)
        try:
            for value in rows:
                yield value["coordinate"], value["measurement"]
        finally:
            rows.close()

    def _iter_geojson_line(self, line, first_feature, scope=None):
        """Yield one line feature in chunks; its vertices are captured on the first step.

        scope is (n, c, assignment, project) from iter_geojson: the first n
        vertices take the assignment, c of them assignable; every vertex first
        checks that the project's assignment is still the one exported. Both
        passes read the same locator snapshot sequentially, so a point undone or
        added meanwhile changes neither the line nor its frame tally (E2).
        """
        coordinate_count, measurement_count = len(line["coordinates"]), len(line["measurements"])
        # Equal lengths are an invariant; min() keeps stream and dict identical if it breaks.
        count = min(coordinate_count, measurement_count)
        tally = self._export_line_frames(line, coordinate_count, measurement_count)
        in_scope, assignment, project = (scope[0], scope[2], scope[3]) if scope else (0, None, None)
        if tally is not None and in_scope:
            tally = _assigned_tally(tally, assignment["reference_frame"], scope[1])
        locators = self._line_locators(line, coordinate_count)
        # Custom scalar properties historically override built-in fields,
        # including "measurements"; preserve that export contract. Without a
        # current summary the frame tally rides along a vertex pass, so it
        # costs no extra reads (the geometry pass when "measurements" is overridden).
        override = "measurements" in line["properties"]
        counted = {} if tally is None else None
        yield (("" if first_feature else ",") + '{"type":"Feature","id":' +
               ujson.dumps(line["id"]) + ',"geometry":')
        length_m, previous = 0.0, None
        rows = self._line_rows(line, coordinate_count, locators,
                               override and counted is not None)
        try:
            if coordinate_count >= 2:
                yield '{"type":"LineString","coordinates":['
            for index in range(coordinate_count):
                if project is not None:
                    self._check_export_snapshot(project, assignment)
                coordinate, measurement = next(rows)
                if measurement is not None and index < count:
                    self._count_row_frame(counted, measurement,
                                          scope if index < in_scope else None)
                if coordinate_count == 1:
                    yield '{"type":"Point","coordinates":' + _coordinate_text(coordinate) + '}'
                    break
                if previous is not None:
                    length_m += _distance_m(previous, coordinate)
                previous = coordinate
                yield ("," if index else "") + _coordinate_text(coordinate)
        finally:
            rows.close()
        if coordinate_count != 1:
            yield ']}' if coordinate_count else 'null'
        yield ',"properties":{'
        properties = self._geojson_line_properties(line, length_m)
        for index, (key, value) in enumerate(properties.items()):
            yield (("," if index else "") + ujson.dumps(key) + ":" +
                   ujson.dumps(value))
        if not override:
            yield ',"measurements":['
            rows = self._line_rows(line, count, locators, True)
            try:
                for index in range(count):
                    if project is not None:
                        self._check_export_snapshot(project, assignment)
                    coordinate, measurement = next(rows)
                    exported = self._export_measurement(measurement, coordinate,
                                                        assignment if index < in_scope else None)
                    if counted is not None:
                        _count_frame(counted, exported["reference_frame"])
                    yield ("," if index else "") + ujson.dumps(exported)
            finally:
                rows.close()
            yield ']'
        if tally is None:
            tally = counted
        for key, value in (("reference_frame", _line_frame(tally)), ("reference_frames", tally)):
            if key not in properties:
                yield "," + ujson.dumps(key) + ":" + ujson.dumps(value)
        yield '}}'

    def _geojson_point_text(self, point, first_feature, assignment=None):
        # The coordinate triples are decimal text, so the feature is written
        # in pieces; the remaining properties go through ujson. assignment is
        # the project's frame assignment when the point is in its scope.
        properties = dict((key, self._export_measurement(value, assignment=assignment)
                           if key == "measurement" else value)
                          for key, value in point.items()
                          if key not in ("coordinate", "projected_coordinate"))
        profile_id = (point.get("measurement") or {}).get("profile_id")
        properties["gate_profile"] = profile_id
        properties["gate_limits"] = self._map_profiles((profile_id,)).get(profile_id)
        properties.update(_height_fields(point.get("measurement") or {}, point["coordinate"][2]))
        properties.update(_frame_properties(point.get("measurement") or {}, assignment))
        projected = point.get("projected_coordinate")
        return (("" if first_feature else ",") + '{"type":"Feature","id":' +
                ujson.dumps(point["id"]) + ',"geometry":{"type":"Point","coordinates":' +
                _coordinate_text(point["coordinate"]) + '},"properties":' +
                ujson.dumps(properties)[:-1] + ',"projected_coordinate":' +
                ("null" if projected is None else _coordinate_text(projected)) + '}}')

    def csv(self, project_id=None):
        # Built in one step without a yield, so the frame assignment read here
        # holds for every row (no snapshot check as in iter_geojson).
        project = self._project(project_id)
        if not project:
            raise ValueError("Project not found.")
        assignment = _frame_assignment(project)
        in_scope = assignment["points"][0] if assignment else 0
        rows = ["id,type,name,longitude,latitude," + ",".join(HEIGHT_KEYS) + ",line_id,chainage_m,lateral_offset_m,side,fix_status,satellites,hdop,correction_age_sec,samples,rtk_fixed_samples,horizontal_max_deviation_m,vertical_max_deviation_m,gst_samples,gst_horizontal_sigma_mean_m,gst_horizontal_sigma_max_m,gst_vertical_sigma_mean_m,gst_vertical_sigma_max_m,station_id,ntrip_mount,reference_frame,reference_frame_epoch,reference_frame_source,gate_profile,precision,recorded_at,recorded_at_utc,clock_unsynced,note"]
        def quote(value, numeric=False):
            text = "" if value is None else str(value)
            # Numbers keep their minus sign; the prefix only guards text cells.
            if not numeric and text.startswith(("=", "+", "-", "@")):
                text = "'" + text
            return '"' + text.replace('"', '""') + '"'
        for index, point in enumerate(project["points"]):
            coordinate, measurement = point["coordinate"], point["measurement"]
            frame_cells = _effective_frame(measurement, assignment if index < in_scope else None)
            observed = measurement.get("accuracy_observation") or {}
            receiver = measurement.get("receiver_accuracy") or {}
            samples, fixed_samples, gst_samples = _sample_counts(measurement)
            recorded_at = measurement.get("recorded_at")
            utc_text, unsynced = _utc_fields(recorded_at)
            text_cells = (point["id"], point["object_type"], point["name"])
            number_cells = (geo.format_e8(coordinate[0]), geo.format_e8(coordinate[1]),
                            geo.format_mm(coordinate[2]))
            # Heights in integer millimetres; None stays an empty cell, never 0.
            antenna_mm = measurement.get("antenna_height_mm")
            height_cells = tuple(
                None if value is None else geo.format_mm(value) for value in (
                    measurement.get("alt_ellipsoid_mm"), measurement.get("geoid_sep_mm"), antenna_mm,
                    None if antenna_mm is None else coordinate[2] - antenna_mm))
            rows.append(",".join([quote(value) for value in text_cells] +
                [quote(value, True) for value in number_cells + height_cells] +
                [quote(HEIGHT_REFERENCE)] +
                [quote(point["line_id"])] +
                [quote(value, True) for value in (
                    point["chainage_m"], point.get("lateral_offset_m"))] +
                [quote(value) for value in (
                    point.get("side"), measurement["fix_status"])] +
                [quote(value, True) for value in (
                    measurement["satellites"], measurement["hdop"],
                    measurement.get("correction_age_sec"),
                    samples, fixed_samples,
                    observed.get("horizontal_max_deviation_m"),
                    observed.get("vertical_max_deviation_m"), gst_samples,
                    receiver.get("horizontal_sigma_mean_m", receiver.get("semi_major_sigma_m")),
                    receiver.get("horizontal_sigma_max_m", receiver.get("semi_major_sigma_m")),
                    receiver.get("vertical_sigma_mean_m", receiver.get("altitude_sigma_m")),
                    receiver.get("vertical_sigma_max_m", receiver.get("altitude_sigma_m")))] +
                [quote(value) for value in (
                    measurement.get("station_id"), measurement.get("ntrip_mount")) + frame_cells] +
                [quote(value) for value in (measurement.get("profile_id"), measurement.get("precision"))] +
                [quote(recorded_at, type(recorded_at) is int), quote(utc_text),
                 quote("true" if unsynced else "false"), quote(point["note"])]))
        return "\r\n".join(rows) + "\r\n"
