# SPDX-License-Identifier: AGPL-3.0-only
"""Journal stores with malformed, unterminated and foreign rows; no test discovery.

Batch 6a of #138 (R-64) keeps rc12's handling of these rows exactly: valid
JSON without a final newline is replayed and appended behind, a malformed or
non-object row makes the load quarantine the segment (rename to .corrupt,
rewrite of the valid rows), a row of an unknown or missing schema is skipped.
test_journal_load_safety.Rc12EqualityTests proves that over these stores.
They are also the starting states of the later batch 6b (#137), which must
specify durable omission evidence before it changes any of them.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import json
import os

import tracking
from fakes import FIX
from maintenance_fixtures import compaction_survey

TORN = b'{"event": "project_created", "project": {"id": "torn'


def rows(path):
    with open(path, "rb") as source: return source.read().splitlines(True)


def write_rows(path, items):
    with open(path, "wb") as target: target.write(b"".join(items))


def project_row(order, name, schema=5):
    project = {"id": "project-synthetic-%d" % order, "name": name, "description": "",
               "created_at": 1700000000 + order, "lines": [], "points": []}
    event = {"event": "project_created", "project": project, "order": order}
    if schema is not None: event["schema_version"] = schema
    return (json.dumps(event) + "\n").encode()


def tail_segment(t):
    t._sync_journal(close=True)
    return t._segment_path()


def torn_store(t):
    """compaction_survey; its newest segment ends in an unterminated partial row."""
    compaction_survey(t)
    with open(tail_segment(t), "ab") as target: target.write(TORN)


def unterminated_valid(t):
    """compaction_survey; the newest segment ends in a valid row without its newline."""
    compaction_survey(t)
    with open(tail_segment(t), "ab") as target:
        target.write(project_row(t._event_sequence + 1, "Unterminated")[:-1])


def inserted(row, at=1):
    """compaction_survey with row inserted at index at of the journal tail."""
    def builder(t):
        compaction_survey(t)
        path = tail_segment(t)
        original = rows(path)
        write_rows(path, original[:at] + [row] + original[at:])
    return builder


def malformed_project_with_asset(t):
    """A broken project_created row whose project later receives an asset."""
    compaction_survey(t)
    t.create_project("Late")
    t.add_asset("tree", "Late asset", "", FIX, link_to_active_line=False)
    t.create_project("Later")
    path = tail_segment(t)
    original = rows(path)
    index = next(number for number, row in enumerate(original)
                 if b'"Late"' in row and b"project_created" in row)
    original[index] = original[index][:40] + b"\n"
    write_rows(path, original)


def apply_raises(t):
    """A well-formed profile_registered row whose handler raises ValueError on replay."""
    compaction_survey(t)
    path = tail_segment(t)
    row = {"event": "profile_registered", "order": t._event_sequence + 1, "schema_version": 5,
           "profile": {"id": "profile-0000000000", "version": 1, "limits": {"x": 1}}}
    write_rows(path, rows(path)[:1] + [(json.dumps(row) + "\n").encode()] + rows(path)[1:])


def checkpoint_inside_segment(t):
    """A checkpoint at a non-zero offset of a journal segment that continues after it;
    damaged bytes inside the covered prefix and a torn row after the offset."""
    t.create_project("Before one")
    t.create_project("Before two")
    t._sync_journal(close=False)
    t._write_checkpoint()
    t._sync_journal(close=True)
    path = t._segment_path(t._checkpoint_segment)
    prefix = rows(path)
    write_rows(path, [b"#" * (len(prefix[0]) - 1) + b"\n"] + prefix[1:] +
               [project_row(t._event_sequence + 1, "After")] + [TORN])


def with_leftovers(t):
    """A torn tail next to .corrupt and .oversize files of an earlier quarantine."""
    torn_store(t)
    for suffix in (".corrupt", ".oversize"):
        with open(t._segment_path(t._segment_number, suffix), "w") as target:
            target.write("earlier firmware " + suffix)


def rc12_rotation_behind_unterminated(t):
    """Review finding 1: rc12 replays a valid row without its newline, then rotates.

    Segment n is filled to the real 131072-byte limit and ends in a valid
    project_created without its newline; rc12 boots, replays it and puts the
    next event (an asset of that project) into segment n + 1 by rotation."""
    from rc12_load_reference import rc12_load
    keep = t.create_project("Kept")["id"]
    while os.path.getsize(t._segment_path()) < tracking.journal.SEGMENT_MAX_BYTES - 700:
        t.rename_project(keep, "Kept %06d" % t._event_sequence)
    path = tail_segment(t)
    row = project_row(t._event_sequence + 1, "Unterminated")
    assert os.path.getsize(path) + len(row) <= tracking.journal.SEGMENT_MAX_BYTES
    with open(path, "ab") as target: target.write(row[:-1])
    with rc12_load():
        again = tracking.Tracker(t.path)
        try:
            assert again._project()["name"] == "Unterminated"     # replayed, active
            again.add_asset("tree", "Behind the row", "", FIX, link_to_active_line=False)
            assert again._segment_number > int(path[-12:-6]), "no rotation"
        finally:
            again.point_store.close(); again._sync_journal(True)


def rc12_append_behind_unterminated(t):
    """Review finding 2: rc12 appends behind a valid row without its newline.

    The next event is glued to it (one terminated row that does not parse) and
    a third one follows; the next boot (rc12 or this firmware) quarantines."""
    from rc12_load_reference import rc12_load
    compaction_survey(t)
    with open(tail_segment(t), "ab") as target:
        target.write(project_row(t._event_sequence + 1, "Unterminated")[:-1])
    with rc12_load():
        again = tracking.Tracker(t.path)
        try:
            again.create_project("Glued")
            again.create_project("After")
        finally:
            again.point_store.close(); again._sync_journal(True)


def legacy_two_segments(t):
    """A marked store whose journal holds schema-4 events in two segments; the
    first replays vertices into the point store (late-failure fixture, #138 D3)."""
    from tracking_fixtures import TrackingFixture
    t._sync_journal(close=True)
    for name in os.listdir(os.path.dirname(t.path)):
        if ".segment-" in name: os.remove(os.path.join(os.path.dirname(t.path), name))
    events = TrackingFixture._legacy_events(4)
    for order in range(4, 8):
        vertex = json.loads(json.dumps(events[2])); vertex["order"] = order
        vertex["coordinate"] = [8.0 + order * 0.00002, 50.0, 123.4]
        events.append(vertex)
    write_rows(t.path + ".segment-000001.jsonl",
               [(json.dumps(event) + "\n").encode() for event in events])
    late = [{"event": "line_paused" if order % 2 else "line_resumed", "order": order,
             "schema_version": 4, "project_id": "p", "line_id": "l"} for order in range(8, 60)]
    write_rows(t.path + ".segment-000002.jsonl",
               [(json.dumps(event) + "\n").encode() for event in late])


CORPUS = (("torn tail", torn_store), ("unterminated valid row", unterminated_valid),
          ("malformed middle row", inserted(b'{"event": "line_sta\n')),
          ("unknown schema", inserted(project_row(900, "Unknown", schema=9))),
          ("missing schema", inserted(project_row(900, "Missing", schema=None))),
          ("not an object", inserted(b"[1, 2]\n")),
          ("private schema 3", inserted(project_row(900, "Private", schema=3))),
          ("malformed project with asset", malformed_project_with_asset),
          ("apply raises", apply_raises),
          ("checkpoint inside segment", checkpoint_inside_segment),
          ("leftovers and torn tail", with_leftovers),
          ("rc12 rotation behind unterminated row", rc12_rotation_behind_unterminated),
          ("rc12 append behind unterminated row", rc12_append_behind_unterminated))

__all__ = ["CORPUS", "TORN", "legacy_two_segments", "project_row", "rows", "torn_store",
           "write_rows"]
