# SPDX-License-Identifier: AGPL-3.0-only
"""M3 target-frame persistence and legacy integrity, using synthetic files."""
import asyncio
import copy
import hashlib
import json
import unittest
from unittest import mock

from stakeout_store_fixtures import (
    PID, _SetFileCase, _StoreCase, device_dumps, make_package, maximal_summary, run,
)
import stakeout


def summary_digest(summary):
    """Independent byte-contract oracle, intentionally no JSON serialization."""
    fields = {}
    for key, value in summary.items():
        if key == "source":
            fields.update(("source." + k, v) for k, v in value.items())
        elif key != "summary_sha256":
            fields[key] = value
    encoded = bytearray()
    for key, value in sorted(fields.items()):
        name = key.encode("utf-8")
        if value is None:
            data = b"n"
        elif isinstance(value, str):
            data = b"s" + value.encode("utf-8")
        else:
            data = ("i%d" % value).encode("ascii")
        encoded.extend((str(len(name)) + ":").encode() + name)
        encoded.extend((str(len(data)) + ":").encode() + data)
    return hashlib.sha256(encoded).hexdigest()


class TestFrameValidation(unittest.TestCase):
    def test_optional_unknown_and_explicit_frames_preserve_identity(self):
        package = make_package()
        baseline = run(stakeout.validate_import(package))["set_id"]
        for frame, epoch, expected in ((None, None, (None, None)),
                                       (" ", " ", (None, None)),
                                       (" Frame-A ", " 2020.0 ", ("Frame-A", "2020.0")),
                                       ("frame-a", None, ("frame-a", None))):
            with self.subTest(frame=frame):
                plan = run(stakeout.validate_import(dict(package, reference_frame=frame,
                                                         reference_frame_epoch=epoch)))
                self.assertEqual(plan["set_id"], baseline)
                self.assertEqual((plan["reference_frame"], plan["reference_frame_epoch"]), expected)

    def test_invalid_metadata_names_the_path(self):
        cases = [("reference_frame", x) for x in (False, 1, [], {}, "a" * 41,
                 "a\n", "\tFrame-A", "Unknown", "MIXED", "a\x7f", " " * 41)]
        cases += [("reference_frame_epoch", x) for x in (True, 2020, "a" * 17, "a\x01")]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                package = dict(make_package(), reference_frame="Frame-A")
                package[key] = value
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    run(stakeout.validate_import(package))
                self.assertEqual(caught.exception.path, key)
        with self.assertRaises(stakeout.StakeoutError) as caught:
            run(stakeout.validate_import(dict(make_package(), reference_frame_epoch="2020")))
        self.assertEqual(caught.exception.path, "reference_frame_epoch")


class TestFrameFiles(_SetFileCase):
    def test_body_and_summary_roundtrip_and_independent_checksum(self):
        package = dict(make_package(project_id=PID), reference_frame="Frame-\U0001d11e",
                       reference_frame_epoch="2020.0")
        doc = self.doc(package)
        summary, data = self.store(doc)
        decoded = json.loads(data)
        self.assertEqual(decoded["reference_frame"], package["reference_frame"])
        self.assertEqual(summary["reference_frame"], decoded["reference_frame"])
        self.assertEqual(summary["reference_frame_epoch"], "2020.0")
        self.assertEqual(summary["summary_sha256"], summary_digest(summary))
        self.assertEqual(summary["body_sha256"], hashlib.sha256(data[:-4096]).hexdigest())
        reordered = dict(reversed(list(summary.items())))
        reordered["source"] = dict(reversed(list(summary["source"].items())))
        self.assertEqual(stakeout._summary_digest(reordered), summary["summary_sha256"])

    def test_every_summary_field_is_checksum_covered(self):
        doc = self.doc(dict(make_package(project_id=PID), reference_frame="Frame-A",
                            reference_frame_epoch="2020.0"))
        summary, data = self.store(doc)
        for key in summary:
            nested = summary[key] if key == "source" else {key: summary[key]}
            for subkey, value in nested.items():
                with self.subTest(key=key, subkey=subkey):
                    changed = copy.deepcopy(summary)
                    at = changed["source"] if key == "source" else changed
                    at[subkey] = value + 1 if type(value) is int else str(value) + "x"
                    with open(self.path(doc), "wb") as handle:
                        handle.write(data[:-4096] + stakeout._trailer(changed))
                    self.assertIsNone(stakeout._read_trailer(self.path(doc), PID, doc["set_id"]))

    def test_legacy_layout_two_is_unknown_and_never_rewritten(self):
        doc = self.doc(make_package(project_id=PID))
        doc.pop("reference_frame")
        doc.pop("reference_frame_epoch")
        mark = [0, 0]
        body = b"".join(stakeout._body_chunks(doc, mark))
        summary = stakeout._summary(doc)
        summary.update(layout=2, body_bytes=len(body), targets_offset=mark[1],
                       body_sha256=hashlib.sha256(body).hexdigest())
        del summary["reference_frame"]
        del summary["reference_frame_epoch"]
        data = body + stakeout._trailer(summary)
        with open(self.path(doc), "wb") as handle:
            handle.write(data)
        actual = stakeout._read_trailer(self.path(doc), PID, doc["set_id"])
        self.assertEqual(actual, summary)
        visible = stakeout._entry(actual)["summary"]
        self.assertIsNone(visible["reference_frame"])
        self.assertIsNone(visible["reference_frame_epoch"])
        with open(self.path(doc), "rb") as handle:
            self.assertEqual(handle.read(), data)

    def test_maximum_unicode_summary_fits_both_json_encodings(self):
        for char in ("\U0001d11e", "\u00e4", '"', "\\"):
            summary = maximal_summary(char)
            summary.update(layout=3, reference_frame=char * 40, reference_frame_epoch=char * 16)
            summary["summary_sha256"] = summary_digest(summary)
            for dumps in (json.dumps, device_dumps):
                with self.subTest(char=char, dumps=dumps), mock.patch.object(stakeout.ujson, "dumps", dumps):
                    self.assertEqual(len(stakeout._trailer(summary)), 4096)
                    self.assertTrue(stakeout._summary_ok(summary, summary["project_id"],
                                                         summary["set_id"], summary["body_bytes"] + 4096))


class TestFrameStore(_StoreCase):
    def test_reimport_with_a_different_frame_keeps_original_commit(self):
        package = dict(make_package(project_id=PID), reference_frame="Frame-A")
        answer = self.add(package)
        path = self.store.set_path(PID, answer["set_id"])
        with open(path, "rb") as handle:
            before = handle.read()
        package["reference_frame"] = "Frame-B"
        self.refused_import("already_imported", pkg=package)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        summary, = self.sets(stakeout.TargetStore(self.root))
        self.assertEqual(summary["reference_frame"], "Frame-A")
        self.assertEqual(summary["reference_frame_epoch"], None)

    def test_cancelled_new_import_keeps_existing_commit(self):
        first = dict(make_package(project_id=PID), reference_frame="Frame-A")
        answer = self.add(first)
        path = self.store.set_path(PID, answer["set_id"])
        with open(path, "rb") as handle:
            before = handle.read()
        second = dict(make_package(project_id=PID, offset=10), reference_frame="Frame-B")
        with mock.patch.object(stakeout, "_read_back", side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                self.add(second)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(len(self.sets(stakeout.TargetStore(self.root))), 1)
        self.assertEqual(self.sets()[0]["reference_frame"], "Frame-A")
