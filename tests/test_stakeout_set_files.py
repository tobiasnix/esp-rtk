# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    P128,
    PID,
    SAMPLE_SET_ID,
    TRAILER_HEAD,
    UINT32,
    _MemoryLowFile,
    _SetFileCase,
    _failing_open,
    _no_pause,
    _real_open,
    _real_rename,
    device_dumps,
    make_package,
    maximal_summary,
    maximal_text_package,
    sample_package
)
import asyncio
import contextlib
import copy
import hashlib
import json
import os
from unittest import mock
import stakeout

class TestSetFileWriter(_SetFileCase):
    def unicode_package(self):
        pkg = sample_package("project-unicode")
        pkg["source"]["filename"] = "Gr\u00f6sse \U0001d11e.geojson"
        for target in pkg["targets"]:
            target["name"] = "Gr\u00f6\u00dfe \u2713 \U0001d11e"
            target["props"] = {"note": "Gr\u00f6\u00dfe \u2713 \U0001d11e", "quote": 'a "b" \\ c'}
        return pkg

    def assert_layout(self, doc, summary, data):
        """The file is doc plus summary in layout 2, recomputed from its bytes."""
        trailer_bytes = stakeout.TRAILER_BYTES
        self.assertEqual(json.loads(data), dict(doc, summary=summary))
        body, trailer = data[:-trailer_bytes], data[-trailer_bytes:]
        self.assertEqual(len(trailer), 4096)
        self.assertTrue(trailer.startswith(TRAILER_HEAD))
        self.assertTrue(trailer.endswith(b"}\n"))
        self.assertEqual(json.loads(trailer[len(TRAILER_HEAD):-2]), summary)
        self.assertTrue(body.endswith(b"\n]"))
        # Body: the head without its closing brace, one line per part and
        # target, ",\n" between the items.
        head = {key: value for key, value in doc.items() if key not in ("parts", "targets")}
        lines = body.split(b"\n")
        parts, targets = len(doc["parts"]), len(doc["targets"])
        self.assertEqual(lines[0], stakeout.ujson.dumps(head)[:-1].encode() + b",")
        self.assertEqual(lines[1], b'"parts": [')
        for index, part in enumerate(doc["parts"]):
            ending = b"," if index < parts - 1 else b""
            self.assertEqual(lines[2 + index], stakeout.ujson.dumps(part).encode() + ending)
        self.assertEqual(lines[2 + parts:4 + parts], [b"],", b'"targets": ['])
        for index, target in enumerate(doc["targets"]):
            ending = b"," if index < targets - 1 else b""
            self.assertEqual(lines[4 + parts + index],
                             stakeout.ujson.dumps(target).encode() + ending)
        self.assertEqual(lines[4 + parts + targets:], [b"]"])
        # The summary, its body fields recomputed independently.
        coords = sum(len(part["coords_e8"]) for part in doc["parts"])
        source = doc["source"]
        marker = b'\n"targets": [\n'
        self.assertEqual(body.count(marker), 1)
        self.assertEqual(summary, {
            "layout": 3, "set_id": doc["set_id"], "project_id": doc["project_id"],
            "project_created_at": doc["project_created_at"],
            "imported_at": doc["imported_at"],
            "source": {key: source[key]
                       for key in ("filename", "bytes", "features", "skipped_total")},
            "parts": parts, "targets": targets, "coords": coords,
            "body_bytes": len(body),
            "body_sha256": hashlib.sha256(body).hexdigest(),
            "targets_offset": body.index(marker) + len(marker),
            "reference_frame": doc["reference_frame"],
            "reference_frame_epoch": doc["reference_frame_epoch"],
            "summary_sha256": summary["summary_sha256"]})
        # WP2 finds every target by scanning lines from targets_offset.
        scanned = body[summary["targets_offset"]:].split(b"\n")[:targets]
        self.assertEqual([json.loads(line.rstrip(b",")) for line in scanned], doc["targets"])

    def test_round_trip_of_head_parts_targets_and_trailer(self):
        p128 = copy.deepcopy(P128)
        p128["project_id"] = "project-p128"
        points = make_package(targets=3)
        for label, pkg, created in (("sample", sample_package(PID), FP),
                                    ("p128", p128, None),
                                    ("unicode", self.unicode_package(), 0),
                                    ("points only", points, UINT32)):
            for encoding, dumps in (("host", json.dumps), ("device", device_dumps)):
                with self.subTest(label, encoding=encoding), \
                        mock.patch.object(stakeout.ujson, "dumps", dumps):
                    doc = self.doc(pkg, created=created, imported=UINT32)
                    summary, data = self.store(doc)
                    self.assert_layout(doc, summary, data)
                    self.assertEqual(self.files(), [doc["set_id"] + ".json"])
                    self.assertEqual(stakeout._read_trailer(self.path(doc), doc["project_id"],
                                                            doc["set_id"]), summary)
                    os.remove(self.path(doc))
        # A set of points and multipoints stores no vertices.
        self.assertEqual(self.doc(points)["parts"][0]["coords_e8"], [])

    def test_the_file_is_serialized_once(self):
        doc = self.doc(P128)
        with mock.patch.object(stakeout.ujson, "dumps", wraps=json.dumps) as dumps:
            summary, data = self.store(doc)
        # The head, every part, every target and the summary, once each.
        self.assertEqual(dumps.call_count, 1 + len(doc["parts"]) + len(doc["targets"]) + 1)
        self.assertEqual(len(data), summary["body_bytes"] + stakeout.TRAILER_BYTES)

    def test_writes_and_reads_back_in_pieces_with_a_recheck_after_every_yield(self):
        doc = self.doc(P128)
        writes, reads = [], []

        class Recorded:
            def __init__(self, handle):
                self.handle = handle

            def write(self, data):
                writes.append(len(data))
                return self.handle.write(data)

            def read(self, *args):
                data = self.handle.read(*args)
                reads.append(len(data))
                return data

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def recorded_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)
            return Recorded(handle) if str(path).endswith(".tmp") else handle

        recheck = mock.Mock()
        meter = stakeout._BlockMeter()
        timing = {}
        with mock.patch("builtins.open", recorded_open):
            summary, data = self.store(doc, timing=timing, recheck=recheck, meter=meter)
        self.assertEqual(sum(writes), len(data))
        self.assertEqual(sum(reads), len(data))
        self.assertEqual(reads[-1], 0)  # the end of the file
        blocks = reads[:-1]
        self.assertTrue(all(0 < size <= stakeout.WRITE_PIECE for size in writes + blocks))
        self.assertGreater(len(blocks), 16)
        # A yield after every full piece of the body, one before the trailer,
        # one after the write phase, one after every block read back and one
        # before the rename; recheck after each.
        full = summary["body_bytes"] // stakeout.WRITE_PIECE
        self.assertEqual(meter.pauses, full + 1 + 1 + len(blocks) + 1)
        self.assertEqual(recheck.call_count, meter.pauses)
        for key in ("write", "verify", "rename", "write_work", "write_wait",
                    "verify_work", "verify_wait"):
            self.assertIn(key, timing)

    def test_worst_case_summary_fits_the_trailer_in_both_encodings(self):
        for encoding, dumps in (("host", json.dumps), ("device", device_dumps)):
            for char in ("\U0001d11e", "\u00e9", "\x7f"):
                with self.subTest(encoding, char=char), \
                        mock.patch.object(stakeout.ujson, "dumps", dumps):
                    trailer = stakeout._trailer(maximal_summary(char))
                    self.assertEqual(len(trailer), stakeout.TRAILER_BYTES)
                    spare = len(trailer) - 2 - len(trailer[:-2].rstrip(b" "))
                    self.assertGreaterEqual(spare, 64)
        # Under the host shim the worst summary is far the larger one.
        self.assertGreater(len(json.dumps(maximal_summary())), 1500)

    def test_worst_case_target_line_stays_under_the_line_limit(self):
        def worst_doc():
            props = {chr(0x1F600 + j) * stakeout.MAX_PROP_KEY:
                     chr(0x1F680 + j) * stakeout.MAX_PROP_VALUE
                     for j in range(stakeout.MAX_PROPS)}
            part = {"kind": "multipoint", "name": "\U0001d11e" * stakeout.MAX_NAME,
                    "feature_index": 4999, "geometry_index": 4999,
                    "coords_total": 1000000, "coords_e8": [], "coords_thinned": False,
                    "part_id": "so-ffffffff/500"}
            target = {"name": "\U0001d11e" * stakeout.MAX_NAME, "coord_index": 999999,
                      "lat_e8": -9000000000, "lon_e8": -18000000000,
                      "alt_import": -20000000, "props": props,
                      "tid": "so-ffffffff/500/1000000", "part_id": "so-ffffffff/500",
                      "seq": 1000000}
            return {"kind": "stakeout_set", "schema": 1, "project_id": "P" * 64,
                    "project_created_at": UINT32, "set_id": "so-ffffffff",
                    "imported_at": UINT32,
                    "source": {"filename": "x", "bytes": 1, "features": 1, "skipped": [],
                               "skipped_total": 0},
                    "parts": [part], "targets": [target, dict(target, seq=999999)]}

        lengths = {}
        for encoding, dumps in (("host", json.dumps), ("device", device_dumps)):
            with self.subTest(encoding), mock.patch.object(stakeout.ujson, "dumps", dumps):
                doc = worst_doc()
                summary, data = self.store(doc)
                body = data[:summary["body_bytes"]]
                lines = body[summary["targets_offset"]:].split(b"\n")[:2]
                lengths[encoding] = max(len(line) + 1 for line in lines)  # with "\n"
                self.assertLess(lengths[encoding], stakeout.TARGET_LINE_MAX)
                os.remove(self.path(doc))
        self.assertEqual(stakeout.TARGET_LINE_MAX, 16384)
        # The host shim escapes each character to 12 bytes: about 12.7 KB.
        self.assertGreater(lengths["host"], 12000)
        self.assertGreater(lengths["host"], lengths["device"])

    def test_worst_131072_byte_packages_stay_under_the_file_limit(self):
        shapes = [("\U0001d11e", 8, 80), ("\U0001d11e", 8, 40), ("\U0001d11e", 4, 80),
                  ("\u00e9", 8, 80), ("\u00e9", 4, 80), ("\u20ac", 8, 80)]
        largest = 0
        with mock.patch.object(stakeout, "_pause", _no_pause):
            for char, props, length in shapes:
                pkg = maximal_text_package(char, props, length)
                body = json.dumps(pkg, separators=(",", ":"), ensure_ascii=False).encode()
                self.assertLessEqual(len(body), stakeout.MAX_IMPORT_BYTES)
                self.assertGreater(len(body), stakeout.MAX_IMPORT_BYTES - 4096)
                doc = self.doc(pkg, created=UINT32, imported=UINT32)
                for encoding, dumps in (("host", json.dumps), ("device", device_dumps)):
                    with self.subTest(char=char, props=props, length=length,
                                      encoding=encoding), \
                            mock.patch.object(stakeout.ujson, "dumps", dumps):
                        summary, data = self.store(doc)
                        self.assertLessEqual(len(data), stakeout.MAX_SET_FILE_BYTES)
                        largest = max(largest, len(data))
                        os.remove(self.path(doc))
        self.assertEqual(stakeout.MAX_SET_FILE_BYTES, 393216)
        # The worst shape comes close: the limit is not loose by accident.
        self.assertGreater(largest, 360000)

    def test_overflow_while_writing_is_too_many_targets_without_a_tmp(self):
        doc = self.doc(make_package(targets=64))
        summary, data = self.store(doc)
        os.remove(self.path(doc))
        size = len(data)
        self.assertGreater(summary["body_bytes"], 2 * stakeout.WRITE_PIECE)
        for limit in (size - 1, stakeout.TRAILER_BYTES + stakeout.WRITE_PIECE + 1, 0):
            with self.subTest(limit=limit), \
                    mock.patch.object(stakeout, "MAX_SET_FILE_BYTES", limit):
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    self.store(doc)
                error = caught.exception
                self.assertEqual((error.code, error.status, error.path),
                                 ("too_many_targets", "400 Bad Request", ""))
                self.assertEqual(self.files(), [])
        with mock.patch.object(stakeout, "MAX_SET_FILE_BYTES", size):
            self.assertEqual(self.store(doc), (summary, data))

    def test_the_tmp_never_grows_past_the_limit(self):
        doc = self.doc(make_package(targets=64))
        limit = stakeout.TRAILER_BYTES + 2 * stakeout.WRITE_PIECE + 100
        written = []

        class Counting(_MemoryLowFile):
            def write(self, data):
                written.append(len(data))
                return self.handle.write(data)

        def counting_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)
            return Counting(handle) if "w" in mode else handle

        with mock.patch.object(stakeout, "MAX_SET_FILE_BYTES", limit), \
                mock.patch("builtins.open", counting_open):
            with self.assertRaises(stakeout.StakeoutError):
                self.store(doc)
        self.assertLessEqual(sum(written), limit - stakeout.TRAILER_BYTES)
        self.assertEqual(self.files(), [])

    def test_failures_before_the_commit_leave_no_file(self):
        doc = self.doc(make_package(targets=64))

        def tmp(mode):
            return lambda path, used: path.endswith(".tmp") and mode in used

        def wrapped_open(wrapper):
            def fake_open(path, mode="r", *args, **kwargs):
                handle = _real_open(path, mode, *args, **kwargs)
                return wrapper(handle) if tmp("w")(str(path), mode) else handle
            return fake_open

        def changing(number, change):
            """Changes write number (or the trailer's) on its way to the flash."""
            class Changing(_MemoryLowFile):
                def write(self, data):
                    self.writes += 1
                    trailer = bytes(data).startswith(TRAILER_HEAD)
                    if self.writes == number or (number == "trailer" and trailer):
                        data = change(bytes(data))
                    return self.handle.write(data)
            return Changing

        class FailingFlush(_MemoryLowFile):
            def write(self, data):
                return self.handle.write(data)

            def flush(self):
                raise OSError(5, "io")

        flip = lambda data: bytes([data[0] ^ 1]) + data[1:]  # Intentional local callable fixture.
        drop = lambda data: b""  # Intentional local callable fixture.
        extra = lambda data: data + b" "  # Intentional local callable fixture.
        cases = [
            ("open fails", "stakeout_write_failed",
             mock.patch("builtins.open", _failing_open(tmp("w"), OSError(28, "no space")))),
            ("write runs out of memory", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(_MemoryLowFile))),
            ("flush fails", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(FailingFlush))),
            ("verification unreadable", "stakeout_write_failed",
             mock.patch("builtins.open", _failing_open(tmp("r"), OSError(5, "io")))),
            ("body digest differs", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(changing(2, flip)))),
            ("body shorter", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(changing(2, drop)))),
            ("trailer differs", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(changing("trailer", flip)))),
            ("trailer longer", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(changing("trailer", extra)))),
            ("trailer missing", "stakeout_write_failed",
             mock.patch("builtins.open", wrapped_open(changing("trailer", drop)))),
            ("rename fails", "stakeout_write_failed",
             mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io"))),
            ("memory runs out while verifying", "stakeout_busy",
             mock.patch.object(stakeout, "_read_back", side_effect=MemoryError)),
        ]
        statuses = {"stakeout_write_failed": "507 Insufficient Storage",
                    "stakeout_busy": "503 Service Unavailable"}
        for label, code, patch in cases:
            with self.subTest(label):
                with patch, mock.patch.object(stakeout.gc, "collect") as collect:
                    with self.assertRaises(stakeout.StakeoutError) as caught:
                        self.store(doc)
                self.assertEqual((caught.exception.code, caught.exception.status),
                                 (code, statuses[code]))
                if "memory" in label:
                    self.assertTrue(collect.called)
                self.assertEqual(self.files(), [])
        # A summary the reader would refuse is never committed: one that does
        # not fit its trailer, one outside the ranges, one of another length.
        writes = []

        def counting_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)

            class Counting(_MemoryLowFile):
                def write(self, data):
                    writes.append(bytes(data))
                    return self.handle.write(data)
            return Counting(handle) if "w" in mode else handle

        too_long = copy.deepcopy(doc)
        too_long["source"]["filename"] = "x" * stakeout.TRAILER_BYTES
        out_of_range = dict(copy.deepcopy(doc), imported_at=UINT32 + 1)
        short = mock.patch.object(stakeout, "_trailer", lambda summary: b"}\n")
        for label, changed, patch in (("too long", too_long, None),
                                      ("out of range", out_of_range, None),
                                      ("other length", doc, short)):
            with self.subTest(label), patch or contextlib.nullcontext(), \
                    mock.patch("builtins.open", counting_open):
                del writes[:]
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    self.store(changed)
                self.assertEqual((caught.exception.code, caught.exception.status),
                                 ("stakeout_write_failed", "507 Insufficient Storage"))
                self.assertFalse(any(data.startswith(TRAILER_HEAD) for data in writes))
                self.assertEqual(self.files(), [])

    def test_an_existing_set_file_is_never_replaced(self):
        doc = self.doc()
        with _real_open(self.path(doc), "wb") as fh:
            fh.write(b"kept")
        with self.assertRaises(stakeout.StakeoutError) as caught:
            self.store(doc)
        self.assertEqual((caught.exception.code, caught.exception.set_id),
                         ("already_imported", doc["set_id"]))
        self.assertEqual(self.files(), [doc["set_id"] + ".json"])
        with _real_open(self.path(doc), "rb") as fh:
            self.assertEqual(fh.read(), b"kept")

    def test_recheck_and_cancellation_stop_the_writer_without_a_file(self):
        doc = self.doc(make_package(targets=64))
        for stop in (stakeout.StakeoutError("project_not_found", "gone"),
                     asyncio.CancelledError()):
            for after in (1, 3, 6, 8):
                calls = []

                def recheck():
                    calls.append(1)
                    if len(calls) == after:
                        raise stop

                with self.subTest(stop=type(stop).__name__, after=after):
                    with self.assertRaises(type(stop)):
                        self.store(doc, recheck=recheck)
                    self.assertEqual(self.files(), [])

    def test_rename_that_raises_after_moving_counts_as_committed(self):
        doc = self.doc()

        def rename_then_fail(source, target):
            _real_rename(source, target)
            raise OSError(5, "io")

        def copy_then_fail(source, target):
            with _real_open(source, "rb") as fh, _real_open(target, "wb") as out:
                out.write(fh.read())
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "rename", rename_then_fail):
            summary, data = self.store(doc)
        self.assertEqual(self.files(), [doc["set_id"] + ".json"])
        self.assertEqual(summary["body_bytes"] + stakeout.TRAILER_BYTES, len(data))
        os.remove(self.path(doc))
        with mock.patch.object(stakeout.os, "rename", copy_then_fail):
            with self.assertRaises(stakeout.StakeoutError) as caught:
                self.store(doc)
        self.assertEqual(caught.exception.code, "stakeout_write_failed")
        self.assertNotIn(doc["set_id"] + ".json.tmp", self.files())


class TestTrailerReader(_SetFileCase):
    def setUp(self):
        super().setUp()
        self.set_doc = self.doc()
        self.summary, self.data = self.store(self.set_doc)
        self.file = self.path(self.set_doc)

    def read(self, path=None, project_id=PID, set_id=SAMPLE_SET_ID):
        return stakeout._read_trailer(path or self.file, project_id, set_id)

    def rewrite(self, data, path=None):
        with _real_open(path or self.file, "wb") as fh:
            fh.write(data)

    def body(self):
        return self.data[:-stakeout.TRAILER_BYTES]

    def with_summary(self, summary, body=None):
        """The file with summary in a writer-made trailer (body kept unless given)."""
        self.rewrite((self.body() if body is None else body) + stakeout._trailer(summary))

    def assert_damaged(self, label, **read):
        with self.subTest(label):
            self.assertIsNone(self.read(**read))

    def test_intact_file_gives_the_writers_summary(self):
        self.assertEqual(self.read(), self.summary)
        self.assertEqual(self.summary["set_id"], SAMPLE_SET_ID)

    def test_wrong_ids_are_damaged(self):
        self.assert_damaged("other set", set_id="so-00000000")
        self.assert_damaged("other project", project_id="project-other")
        self.assert_damaged("invalid set", set_id="so-3A4739B9")
        self.assert_damaged("invalid project", project_id="project.x")

    def test_frame_damage(self):
        trailer = self.data[-stakeout.TRAILER_BYTES:]
        text = trailer[len(TRAILER_HEAD):-2].rstrip(b" ")
        pad = lambda content: content + b" " * (  # Intentional local callable fixture.
            stakeout.TRAILER_BYTES - len(TRAILER_HEAD) - 2 - len(content))
        cases = {
            "prefix": b";" + trailer[1:],
            "prefix newline": trailer.replace(b",\n", b", ", 1),
            "suffix brace": trailer[:-2] + b" \n",
            "suffix newline": trailer[:-1] + b" ",
            "malformed": TRAILER_HEAD + pad(text[:-1]) + b"}\n",
            "two objects": TRAILER_HEAD + pad(text + b" {}") + b"}\n",
            "not an object": TRAILER_HEAD + pad(b"[" + text + b"]") + b"}\n",
            "invalid UTF-8": TRAILER_HEAD + pad(text.replace(b'"layout"', b'"\xff\xfeyout"'))
            + b"}\n",
        }
        for label, damaged in cases.items():
            self.assertEqual(len(damaged), stakeout.TRAILER_BYTES, label)
            self.rewrite(self.body() + damaged)
            self.assert_damaged(label)
        # A summary too large for the trailer moves the frame out of place.
        large = dict(self.summary, source=dict(self.summary["source"],
                                               filename="\U0001d11e" * 400))
        self.with_summary(large)
        self.assertGreater(os.path.getsize(self.file),
                           self.summary["body_bytes"] + stakeout.TRAILER_BYTES)
        self.assert_damaged("oversized summary")

    def test_length_must_agree_with_stat(self):
        body = self.body()
        for label, data in (("byte added to the body", body + b" " + self.data[len(body):]),
                            ("byte missing from the body", body[1:] + self.data[len(body):]),
                            ("trailer only", self.data[len(body):]),
                            ("shorter than a trailer", self.data[-100:]),
                            ("empty", b""),
                            ("byte after the trailer", self.data + b" ")):
            self.rewrite(data)
            self.assert_damaged(label)
        # A missing file is no damage: the caller decides (a change meanwhile).
        os.remove(self.file)
        with self.assertRaises(OSError) as caught:
            self.read()
        self.assertEqual(caught.exception.args[0], 2)

    def test_every_field_outside_its_range_is_damaged(self):
        body_max = stakeout.MAX_SET_FILE_BYTES - stakeout.TRAILER_BYTES
        good = self.summary
        bad_values = {
            "layout": [1, 4, True, 2.0, "2", None],
            "set_id": ["so-00000000", "so-3A4739B9", None, 1],
            "project_id": ["project-other", "", None, ["x"]],
            "project_created_at": [-1, UINT32 + 1, 1.5, "1", True],
            "imported_at": [-1, UINT32 + 1, None, 1.5, True],
            "parts": [0, 501, None, "1", True],
            "targets": [0, 501, None, 1.0, True],
            "coords": [-1, stakeout.MAX_COORDS_PER_SET + 1, None, False],
            "body_sha256": ["0" * 63, "0" * 65, "A" * 64, "g" * 64, None, 0],
            "targets_offset": [0, -1, good["body_bytes"], good["body_bytes"] + 1, None,
                               1.0, True],
            "source": [None, [], "x", {}],
        }
        for key, values in bad_values.items():
            for value in values:
                self.with_summary(dict(good, **{key: value}))
                self.assert_damaged("%s=%r" % (key, value))
        source_values = {
            "filename": ["x" * (stakeout.MAX_FILENAME + 1), None, 5, "a\x01b"],
            "bytes": [-1, stakeout.MAX_SOURCE_BYTES + 1, None, 1.0, True],
            "features": [-1, stakeout.MAX_FEATURES + 1, None, True],
            "skipped_total": [-1, stakeout.MAX_FEATURES + 1, None, True],
        }
        for key, values in source_values.items():
            for value in values:
                source = dict(good["source"], **{key: value})
                self.with_summary(dict(good, source=source))
                self.assert_damaged("source.%s=%r" % (key, value))
        for key in list(good) + ["source." + key for key in good["source"]]:
            summary = copy.deepcopy(good)
            if key.startswith("source."):
                del summary["source"][key[7:]]
            else:
                del summary[key]
            self.with_summary(summary)
            self.assert_damaged("missing " + key)
        self.with_summary(dict(good, extra=1))
        self.assert_damaged("extra member")
        self.with_summary(dict(good, source=dict(good["source"], skipped=[])))
        self.assert_damaged("extra source member")
        # body_bytes out of range with a file length that agrees with it.
        for body_bytes in (0, body_max + 1):
            self.with_summary(dict(good, body_bytes=body_bytes, targets_offset=1),
                              body=b" " * body_bytes)
            self.assert_damaged("body_bytes=%d" % body_bytes)

    def test_extremes_inside_the_ranges_are_accepted(self):
        body_max = stakeout.MAX_SET_FILE_BYTES - stakeout.TRAILER_BYTES
        for label, summary in (("maximal", maximal_summary()),
                               ("minimal", dict(maximal_summary(), project_created_at=None,
                                                imported_at=0, parts=1, targets=1,
                                                coords=0, body_bytes=2, targets_offset=1,
                                                source={"filename": "", "bytes": 0,
                                                        "features": 0,
                                                        "skipped_total": 0}))):
            body = b" " * summary["body_bytes"]
            self.with_summary(summary, body=body)
            with self.subTest(label):
                self.assertEqual(self.read(project_id="P" * 64, set_id="so-ffffffff"),
                                 summary)
        self.assertEqual(maximal_summary()["body_bytes"], body_max)

    def test_reads_only_the_trailer(self):
        size = len(self.data)
        events = []

        class Watched:
            def __init__(self, handle):
                self.handle = handle

            def seek(self, *args):
                events.append(("seek",) + args)
                return self.handle.seek(*args)

            def read(self, *args):
                at = self.handle.tell()
                data = self.handle.read(*args)
                events.append(("read", at, len(data)))
                return data

            def readinto(self, *args):
                raise AssertionError("readinto")

            def readline(self, *args):
                raise AssertionError("readline")

            def __iter__(self):
                raise AssertionError("iteration")

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def watched_open(path, mode="r", *args, **kwargs):
            return Watched(_real_open(path, mode, *args, **kwargs))

        with mock.patch("builtins.open", watched_open):
            self.assertEqual(self.read(), self.summary)
        self.assertEqual(events, [("seek", size - stakeout.TRAILER_BYTES),
                                  ("read", size - stakeout.TRAILER_BYTES,
                                   stakeout.TRAILER_BYTES)])

    def test_memory_and_io_errors_propagate(self):
        with mock.patch.object(stakeout.ujson, "loads", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                self.read()
        with mock.patch("builtins.open", _failing_open(lambda path, mode: True,
                                                       MemoryError())):
            with self.assertRaises(MemoryError):
                self.read()
        with mock.patch("builtins.open", _failing_open(lambda path, mode: True,
                                                       OSError(5, "io"))):
            with self.assertRaises(OSError):
                self.read()
        with mock.patch.object(stakeout.os, "stat", side_effect=OSError(5, "io")):
            with self.assertRaises(OSError):
                self.read()
        with mock.patch("builtins.open", _failing_open(lambda path, mode: True,
                                                       OSError(2, "gone"))):
            with self.assertRaises(OSError):
                self.read()
