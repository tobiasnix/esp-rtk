# SPDX-License-Identifier: AGPL-3.0-only
"""Removed journal formats cannot publish or retire an incomplete inventory."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from support import web
import tracking
from http_fixtures import FakeWriter


class PrivateSurveyRejectionTests(unittest.TestCase):
    @staticmethod
    def files(folder):
        return {str(path.relative_to(folder)): path.read_bytes()
                for path in Path(folder).rglob("*") if path.is_file()}

    @staticmethod
    def close(tracker):
        tracker._sync_journal(close=True)
        tracker.point_store.close()

    def assert_boot_rejects(self, folder, path, cooperative):
        before = self.files(folder)
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        try:
            with self.assertRaises(ValueError):
                if cooperative:
                    asyncio.run(tracker.initialize_async())
                else:
                    tracker.initialize()
            self.assertFalse(tracker.is_loaded())
            writer = FakeWriter()
            with mock.patch.object(web, "tracker", tracker), \
                    mock.patch.object(web, "_admin_allowed", return_value=True):
                asyncio.run(web._handle_tracking_request(writer, "/api/tracking", "POST", "",
                    b'{"action":"project_create","name":"replacement"}', False, {}))
            self.assertIn(b"503 Service Unavailable", writer.buf)
        finally:
            self.close(tracker)
        self.assertEqual(self.files(folder), before)

    def test_removed_events_stop_boot_with_or_without_a_valid_checkpoint(self):
        project = {"id": "private-project", "name": "Private inventory", "lines": [], "points": []}
        events = [{"schema_version": schema, "event": "project_created", "project": project}
                  for schema in (1, 2, 3)]
        events += [{"schema_version": schema, "event": "snapshot", "projects": [project]}
                   for schema in (None, 1, 2, 3, 4, 5)]
        for event in events:
            for checkpoint in (False, True):
                for cooperative in (False, True):
                    with self.subTest(event=event["event"], schema=event["schema_version"],
                                      checkpoint=checkpoint, cooperative=cooperative), \
                            tempfile.TemporaryDirectory() as folder:
                        path, order, segment = str(Path(folder) / "survey"), 1, 1
                        if checkpoint:
                            tracker = tracking.Tracker(path)
                            tracker.create_project("Public inventory")
                            tracker.compact()
                            order, segment = tracker._event_sequence + 1, tracker._segment_number
                            self.close(tracker)
                        journal = Path(path + ".segment-%04d.jsonl" % segment)
                        journal.write_text(json.dumps(dict(event, order=order)) + "\n")
                        self.assert_boot_rejects(folder, path, cooperative)

    def test_complete_history_marker_does_not_authorize_removed_event_replay(self):
        for cooperative in (False, True):
            with self.subTest(cooperative=cooperative), tempfile.TemporaryDirectory() as folder:
                path = str(Path(folder) / "survey")
                tracker = tracking.Tracker(path)
                tracker.create_project("Public inventory")
                tracker._sync_journal(close=True)
                journal = Path(tracker._segment_path(tracker._segment_number))
                with journal.open("a") as target:
                    target.write(json.dumps({"schema_version": 4, "event": "snapshot",
                        "order": tracker._event_sequence + 1, "projects": []}) + "\n")
                size, digest = tracker._journal_digest(str(journal))
                tracker._write_journal_history(True, tracker._event_sequence + 1,
                                               [[tracker._segment_number, size, digest]])
                self.close(tracker)
                self.assert_boot_rejects(folder, path, cooperative)

    def test_public_schema4_journal_origin_remains_supported(self):
        for cooperative in (False, True):
            with self.subTest(cooperative=cooperative), tempfile.TemporaryDirectory() as folder:
                path = str(Path(folder) / "survey")
                project = {"id": "public-project", "name": "Public inventory",
                           "created_at": 1, "lines": [], "points": []}
                journal = Path(path + ".segment-0001.jsonl")
                journal.write_text(json.dumps({"schema_version": 4, "event": "project_created",
                    "order": 1, "project": project}) + "\n")
                before = journal.read_bytes()
                tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
                try:
                    if cooperative:
                        asyncio.run(tracker.initialize_async())
                    else:
                        tracker.initialize()
                    self.assertTrue(tracker.is_loaded())
                    self.assertEqual([p["id"] for p in tracker.projects], ["public-project"])
                    self.assertEqual(journal.read_bytes(), before)
                finally:
                    self.close(tracker)
