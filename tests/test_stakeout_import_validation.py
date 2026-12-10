# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    P128,
    P256,
    PART_KEYS,
    REJECTIONS,
    REPO,
    SAMPLE_GEOJSON,
    SAMPLE_SET_ID,
    SOURCE_KEYS,
    TARGET_KEYS,
    canonical_set_id,
    compact,
    geojson_positions,
    make_package,
    position_e8,
    run,
    sample_package
)
import ast
import json
import os
import unittest
from unittest import mock
import stakeout
from cfg_validation import has_control_characters

class TestValidateImport(unittest.TestCase):
    def test_package_fixture_matches_the_geojson_fixture(self):
        with open(SAMPLE_GEOJSON, encoding="utf-8") as fh:
            geojson = json.load(fh, parse_float=str, parse_int=str)
        pkg = sample_package()
        features = geojson["features"]
        for part_index, part in enumerate(pkg["parts"]):
            with self.subTest(part=part["name"]):
                geometry = features[part["feature_index"]]["geometry"]
                positions = [position_e8(position) for position in
                             geojson_positions(geometry, part["geometry_index"])]
                self.assertEqual(part["coords_total"], len(positions))
                if part["kind"] == "line":
                    self.assertEqual(part["coords_e8"], positions)
                targets = [t for t in pkg["targets"] if t["part_index"] == part_index]
                self.assertTrue(targets)
                for target in targets:
                    lon_e8, lat_e8, alt = positions[target["coord_index"]]
                    self.assertEqual((target["lat_e8"], target["lon_e8"], target["alt_import"]),
                                     (lat_e8, lon_e8, alt))
        self.assertEqual(features[4]["geometry"]["type"], "Polygon")
        self.assertEqual(pkg["source"]["skipped"][0]["feature_index"], 4)
        self.assertEqual(pkg["source"]["bytes"], os.path.getsize(SAMPLE_GEOJSON))
        self.assertEqual(pkg["source"]["features"], 5)
        self.assertEqual(len(features), 5)

    def test_sample_yields_twelve_targets_in_source_order(self):
        pkg = sample_package()
        plan = run(stakeout.validate_import(pkg))
        self.assertEqual(plan["set_id"], SAMPLE_SET_ID)
        self.assertEqual(plan["project_id"], "project-00000001-0001")
        self.assertEqual([t["tid"] for t in plan["targets"]], [
            "so-3a4739b9/1/1", "so-3a4739b9/1/2", "so-3a4739b9/1/3", "so-3a4739b9/1/4",
            "so-3a4739b9/2/1", "so-3a4739b9/3/1", "so-3a4739b9/3/2", "so-3a4739b9/4/1",
            "so-3a4739b9/4/2", "so-3a4739b9/5/1", "so-3a4739b9/5/2", "so-3a4739b9/5/3"])
        self.assertEqual([t["seq"] for t in plan["targets"][:4]], [1, 2, 3, 4])
        self.assertEqual([p["part_id"] for p in plan["parts"]],
                         ["so-3a4739b9/%d" % n for n in range(1, 6)])
        # A MultiLineString keeps its lines apart: own parts, own vertices.
        self.assertEqual(plan["parts"][3]["coords_e8"], pkg["parts"][3]["coords_e8"])
        self.assertEqual(plan["parts"][4]["coords_e8"], pkg["parts"][4]["coords_e8"])
        self.assertEqual([t["part_id"] for t in plan["targets"][7:]],
                         ["so-3a4739b9/4"] * 2 + ["so-3a4739b9/5"] * 3)
        self.assertEqual([t["seq"] for t in plan["targets"][7:]], [1, 2, 1, 2, 3])
        first, manhole = plan["targets"][0], plan["targets"][5]
        self.assertEqual((first["lat_e8"], first["lon_e8"]),
                         (manhole["lat_e8"], manhole["lon_e8"]))
        self.assertNotEqual(first["tid"], manhole["tid"])
        self.assertEqual(plan["targets"][4]["alt_import"], 412300)
        self.assertIs(type(plan["targets"][4]["alt_import"]), int)
        self.assertEqual(plan["targets"][0]["props"], {"material": "PE"})
        self.assertEqual(plan["source"]["skipped"], pkg["source"]["skipped"])
        self.assertEqual(plan["source"]["skipped_total"], 1)

    def test_set_id_is_the_sha256_of_the_canonical_rows(self):
        pkg = sample_package()
        self.assertEqual(canonical_set_id(pkg), SAMPLE_SET_ID)
        self.assertEqual(run(stakeout.validate_import(pkg))["set_id"], canonical_set_id(pkg))

        renamed = sample_package(project_id="project-00000002-0001")
        for target in renamed["targets"]:
            target["name"] = "Renamed"
            target["props"] = {"note": "changed"}
        for part in renamed["parts"]:
            part["name"] = "Renamed"
        renamed["source"].update(filename="other.geojson", bytes=17, features=9,
                                 skipped_total=4)
        self.assertEqual(run(stakeout.validate_import(renamed))["set_id"], SAMPLE_SET_ID)

        moved = sample_package()
        moved["targets"][0]["lat_e8"] += 1
        moved["parts"][0]["coords_e8"][0][1] += 1
        moved_id = run(stakeout.validate_import(moved))["set_id"]
        self.assertNotEqual(moved_id, SAMPLE_SET_ID)
        self.assertEqual(moved_id, canonical_set_id(moved))

        self.assertEqual(stakeout.set_id_for(
            [(t["part_index"], t["coord_index"], t["lat_e8"], t["lon_e8"])
             for t in reversed(pkg["targets"])]), SAMPLE_SET_ID)
        self.assertNotEqual(run(stakeout.validate_import(make_package(offset=0)))["set_id"],
                            run(stakeout.validate_import(make_package(offset=1)))["set_id"])

    def test_duplicate_names_are_kept(self):
        pkg = sample_package()
        pkg["targets"][5]["name"] = "Line A / P001"
        plan = run(stakeout.validate_import(pkg))
        self.assertEqual(plan["targets"][0]["name"], "Line A / P001")
        self.assertEqual(plan["targets"][5]["name"], "Line A / P001")
        self.assertEqual(len({t["tid"] for t in plan["targets"]}), 12)

    def test_unknown_keys_are_not_stored(self):
        pkg = sample_package()
        pkg["extra"] = 1
        pkg["source"]["extra"] = 1
        pkg["source"]["skipped"][0]["extra"] = 1
        for item in pkg["parts"] + pkg["targets"]:
            item["extra"] = 1
        plan = run(stakeout.validate_import(pkg))
        self.assertEqual(set(plan), {"project_id", "set_id", "source", "parts", "targets",
                                    "reference_frame", "reference_frame_epoch"})
        self.assertEqual(set(plan["source"]), SOURCE_KEYS)
        self.assertEqual(set(plan["source"]["skipped"][0]), {"feature_index", "type", "reason"})
        for part in plan["parts"]:
            self.assertEqual(set(part), PART_KEYS)
        for target in plan["targets"]:
            self.assertEqual(set(target), TARGET_KEYS)

    def test_text_is_stored_stripped(self):
        pkg = sample_package()
        pkg["targets"][0]["name"] = "  Line A / P001 "
        pkg["targets"][0]["props"] = {" material ": " PE ", "empty": "", "none": None}
        target = run(stakeout.validate_import(pkg))["targets"][0]
        self.assertEqual(target["name"], "Line A / P001")
        self.assertEqual(target["props"], {"material": "PE", "empty": "", "none": None})

    def test_rejections_name_the_path(self):
        for label, mutate, code, path in REJECTIONS:
            with self.subTest(label):
                pkg = sample_package()
                payload = mutate(pkg)
                if payload is None:
                    payload = pkg
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    run(stakeout.validate_import(payload))
                error = caught.exception
                self.assertEqual((error.code, error.path), (code, path))
                self.assertEqual(error.status, "400 Bad Request")
                self.assertEqual(error.payload()["path"], path)
                self.assertTrue(error.message)

    def test_count_limits_are_too_many_targets(self):
        def rejection(pkg):
            with self.assertRaises(stakeout.StakeoutError) as caught:
                run(stakeout.validate_import(pkg))
            return caught.exception.code, caught.exception.path

        self.assertEqual(rejection(make_package(targets=501)), ("too_many_targets", "targets"))
        points = make_package(targets=0)
        points["parts"] = [{"kind": "point", "name": "Point %d" % i, "feature_index": i,
                            "geometry_index": 0, "coords_total": 1,
                            "coords_thinned": False, "coords_e8": []} for i in range(501)]
        points["targets"] = [{"part_index": i, "coord_index": 0, "name": "Target %03d" % i,
                              "lat_e8": 5100000000 + i, "lon_e8": 1000000000,
                              "alt_import": None, "props": {}} for i in range(501)]
        self.assertEqual(rejection(points), ("too_many_targets", "parts"))
        self.assertEqual(rejection(make_package(targets=1, lines=2, coords_per_line=1001)),
                         ("too_many_targets", "parts"))
        plan = run(stakeout.validate_import(make_package(targets=496, lines=4,
                                                         coords_per_line=500)))
        self.assertEqual(len(plan["targets"]), 500)
        self.assertEqual(sum(len(p["coords_e8"]) for p in plan["parts"]), 2000)

    def test_validation_yields_cooperatively(self):
        # Counts the vertices and targets checked since the last pause; the
        # widest stretch between two pauses (or before the first and after
        # the last) must stay within one yield quantum of each kind.
        pauses = []
        since = {"coords": 0, "targets": 0}
        widest = {"coords": 0, "targets": 0}
        real_coord, real_target = stakeout._coord, stakeout._target

        def counted(kind, real):
            def check(*args):
                since[kind] += 1
                widest[kind] = max(widest[kind], since[kind])
                return real(*args)
            return check

        async def counting_pause(meter):
            pauses.append(dict(since))
            since.update(coords=0, targets=0)

        with mock.patch.object(stakeout, "_pause", counting_pause), \
                mock.patch.object(stakeout, "_coord", counted("coords", real_coord)), \
                mock.patch.object(stakeout, "_target", counted("targets", real_target)):
            run(stakeout.validate_import(P128))
        self.assertLessEqual(widest["coords"], stakeout.YIELD_COORDS)
        self.assertLessEqual(widest["targets"], stakeout.YIELD_TARGETS)
        self.assertGreaterEqual(len(pauses), 500 // 32 + 2000 // 128)
        self.assertEqual(sum(p["coords"] for p in pauses) + since["coords"], 2000)
        self.assertEqual(sum(p["targets"] for p in pauses) + since["targets"], 500)

    def test_no_whole_file_path_remains(self):
        # A stored set is never parsed or read whole on the device: listings
        # read trailers, downloads stream, the writer serializes once.
        for name in ("check_set_doc", "_check_set_doc", "_read_set_doc", "_measure",
                     "_encoded_size", "_set_chunks", "_write_set_file", "_read_digest",
                     "read_set_bytes", "_source", "_check_coord"):
            self.assertFalse(hasattr(stakeout, name), name)
            self.assertFalse(hasattr(stakeout.TargetStore, name), name)
        with open(stakeout.__file__, encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("ujson.load(", source)
        self.assertNotIn(".read()", source)

    def test_device_packages_have_the_planned_sizes(self):
        self.assertLessEqual(110000, len(compact(P128)))
        self.assertLessEqual(len(compact(P128)), 131072)
        self.assertLessEqual(240000, len(compact(P256)))
        self.assertLessEqual(len(compact(P256)), 262144)
        plan = run(stakeout.validate_import(P128))
        self.assertEqual(len(plan["targets"]), 500)


class TestIdsAndErrors(unittest.TestCase):
    def test_project_ids(self):
        for value in ("project-00000001-0001", "A_b-9", "a" * 64):
            self.assertIs(stakeout.valid_project_id(value), True, value)
        for value in ("", "a" * 65, "../x", "p.1", "a/b", "a b", "\u00e4", None, 5, ["a"]):
            self.assertIs(stakeout.valid_project_id(value), False, value)

    def test_set_ids(self):
        for value in ("so-3a4739b9", "so-00000000"):
            self.assertIs(stakeout.valid_set_id(value), True, value)
        for value in ("so-3A4739B9", "so-3a4739b", "so-3a4739b90", "xx-3a4739b9",
                      "so-3a4739bg", "", None, 5):
            self.assertIs(stakeout.valid_set_id(value), False, value)

    def test_error_payload_names_path_and_set_only_when_given(self):
        plain = stakeout.StakeoutError("too_many_sets", "Too many sets.", "409 Conflict")
        self.assertEqual(plain.payload(), {"error": "too_many_sets", "message": "Too many sets."})
        self.assertEqual(plain.status, "409 Conflict")
        self.assertIsInstance(plain, ValueError)
        full = stakeout.StakeoutError("already_imported", "Imported.", "409 Conflict",
                                      path="", set_id="so-3a4739b9")
        self.assertEqual(full.payload(), {"error": "already_imported", "message": "Imported.",
                                          "path": "", "set_id": "so-3a4739b9"})

    def test_now_seconds_counts_from_2000(self):
        with mock.patch.object(stakeout.time, "time", return_value=946684800 + 42.9):
            self.assertEqual(stakeout.now_seconds(), 42)

    def test_module_imports_no_application_layers(self):
        with open(os.path.join(REPO, "stakeout.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertFalse(imported & {"tracking", "web", "cfg_store"})


class TestControlCharacters(unittest.TestCase):
    """stakeout's local text check agrees with cfg_validation's, always."""

    @staticmethod
    def samples():
        yield from (chr(code) for code in range(0x300))
        yield from ("", " ", "abc", "a b", "a\tb", "a\nb", "a\x7fb", "a\x80b",
                    "\u00a0", "\u2028", "\u200b", "Gr\u00f6\u00dfe \u2713", "\U0001d11e", "\U0001f600 x", "x" * 79 + "\x00",
                    "\x1f" + "x" * 79, "x" * 80, "\x00" * 5, "\u00e4" * 40 + "\x7f")

    def test_agrees_with_the_shared_check(self):
        differing = [text for text in self.samples()
                     if stakeout._controlled(text) is not has_control_characters(text)]
        self.assertEqual(differing, [])

    def test_boundaries(self):
        self.assertTrue(stakeout._controlled("\x1f"))
        self.assertFalse(stakeout._controlled(" "))
        self.assertTrue(stakeout._controlled("\x7f"))
        self.assertFalse(stakeout._controlled("\x80"))
        self.assertFalse(stakeout._controlled("\x9f\u00a0"))
        self.assertFalse(stakeout._controlled(""))

    def test_text_checks_the_stripped_value(self):
        self.assertEqual(stakeout._text("\t name \n", 1, 80, "x"), "name")
        for bad in ("a\x00b", "a\nb", "a\x7fb"):
            with self.assertRaises(stakeout.StakeoutError) as caught:
                stakeout._text(bad, 1, 80, "targets[0].name")
            self.assertEqual(caught.exception.path, "targets[0].name")
        for text, minimum, maximum in (("", 1, 5), ("abcdef", 1, 5), ("   ", 1, 5)):
            with self.assertRaises(stakeout.StakeoutError):
                stakeout._text(text, minimum, maximum, "x")
        self.assertEqual(stakeout._text("\U0001f600\U0001d11e", 2, 2, "x"), "\U0001f600\U0001d11e")


class TestTargetIdLimits(unittest.TestCase):
    def test_tid_accepts_every_importable_sequence(self):
        self.assertEqual(stakeout.parse_tid("so-3a4739b9/1/2001"),
                         ("so-3a4739b9", 1, 2001))
        self.assertEqual(stakeout.MAX_TARGET_SEQ, 1000000)
        self.assertEqual(stakeout.parse_tid("so-3a4739b9/1/1000000"),
                         ("so-3a4739b9", 1, 1000000))
        for tid in ("so-3a4739b9/1/1000001", "so-3a4739b9/0/1", "so-3a4739b9/501/1",
                    "so-3a4739b9/1/01", "so-3a4739b9/1/+5", "so-3a4739b9/1/-1",
                    "so-3a4739b9/1/1.0"):
            with self.subTest(tid=tid):
                self.assertIsNone(stakeout.parse_tid(tid))

    def test_target_keys_never_collide(self):
        self.assertEqual(stakeout.SEQ_BITS, 20)
        keys = {}
        for part in (1, 2, 499, 500):
            for seq in (1, 2000, 2001, 2048, 999999, 1000000):
                key = stakeout.target_key(part, seq)
                self.assertNotIn(key, keys, (part, seq, keys.get(key)))
                keys[key] = (part, seq)
        self.assertEqual(stakeout.target_key(500, 1000000), 525288000)
        self.assertLess(stakeout.target_key(500, 1000000), 2 ** 30)
