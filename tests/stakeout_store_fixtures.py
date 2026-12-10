# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for stakeout store; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from host_fakes import temporary_directory
import asyncio
import builtins
import contextlib
import copy
import hashlib
import json
import os
import shutil
import types
import unittest
from unittest import mock
import geo
import stakeout

TESTS = os.path.dirname(os.path.abspath(__file__))


FIXTURES = os.path.join(TESTS, "fixtures")


REPO = os.path.dirname(TESTS)


SAMPLE_GEOJSON = os.path.join(FIXTURES, "stakeout_sample.geojson")


SAMPLE_PACKAGE = os.path.join(FIXTURES, "stakeout_sample_package.json")


SAMPLE_SET_ID = "so-3a4739b9"


TARGET_KEYS = {"tid", "name", "part_id", "seq", "coord_index", "lat_e8",
               "lon_e8", "alt_import", "props"}


PART_KEYS = {"part_id", "kind", "name", "feature_index", "geometry_index",
             "coords_e8", "coords_total", "coords_thinned"}


SOURCE_KEYS = {"filename", "bytes", "features", "skipped", "skipped_total"}


def run(coro):
    return asyncio.run(coro)


def compact(pkg):
    """The package bytes as the browser sends them (JSON.stringify)."""
    return json.dumps(pkg, separators=(",", ":")).encode()


def sample_package(project_id="project-00000001-0001"):
    with open(SAMPLE_PACKAGE, encoding="utf-8") as fh:
        pkg = json.load(fh)
    pkg["project_id"] = project_id
    return pkg


def make_package(targets=1, lines=0, coords_per_line=0, offset=0, props=0,
                 prop_value="", project_id="project-00000001-0001"):
    """A synthetic import package of a given shape.

    One multipoint part carries ``targets`` targets, then ``lines`` unthinned
    line parts with ``coords_per_line`` vertices each carry one target on
    their first vertex. Different ``offset`` values give different set IDs.
    """
    parts = []
    rows = []
    names = iter(range(1, targets + lines + 1))

    def target(part_index, coord_index, lat_e8, lon_e8):
        rows.append({"part_index": part_index, "coord_index": coord_index,
                     "name": "Target %03d" % next(names),
                     "lat_e8": lat_e8, "lon_e8": lon_e8, "alt_import": None,
                     "props": {"k%d" % j: prop_value for j in range(props)}})

    if targets:
        parts.append({"kind": "multipoint", "name": "Group", "feature_index": 0,
                      "geometry_index": 0, "coords_total": targets,
                      "coords_thinned": False, "coords_e8": []})
        for i in range(targets):
            target(0, i, 5100000000 + offset + 1000 * i, 1000000000)
    for line in range(lines):
        lat_e8 = 5101000000 + offset + 100000 * line
        coords = [[1000000000 + 1000 * j, lat_e8, None]
                  for j in range(coords_per_line)]
        parts.append({"kind": "line", "name": "Line %d" % (line + 1),
                      "feature_index": len(parts), "geometry_index": 0,
                      "coords_total": coords_per_line, "coords_thinned": False,
                      "coords_e8": coords})
        if coords:
            target(len(parts) - 1, 0, coords[0][1], coords[0][0])
    return {"schema": 1, "project_id": project_id,
            "source": {"filename": "generated.geojson", "bytes": 0,
                       "features": len(parts), "skipped": [], "skipped_total": 0},
            "parts": parts, "targets": rows}


P256_PROP_VALUE_LENGTH = 26


P128 = make_package(targets=496, lines=4, coords_per_line=500)


P256 = make_package(targets=496, lines=4, coords_per_line=500, props=8,
                    prop_value="v" * P256_PROP_VALUE_LENGTH)


def set_doc(plan, project_created_at=0, imported_at=0):
    """The stored set document built from a validation plan."""
    doc = {"kind": "stakeout_set", "schema": stakeout.SCHEMA,
           "project_id": plan["project_id"],
           "project_created_at": project_created_at,
           "set_id": plan["set_id"], "imported_at": imported_at,
           "source": plan["source"], "parts": plan["parts"],
           "targets": plan["targets"], "reference_frame": plan.get("reference_frame"),
           "reference_frame_epoch": plan.get("reference_frame_epoch")}
    return json.loads(json.dumps(doc))


def canonical_set_id(pkg):
    rows = sorted((t["part_index"], t["coord_index"], t["lat_e8"], t["lon_e8"])
                  for t in pkg["targets"])
    text = "".join("%d,%d,%d,%d\n" % row for row in rows)
    return "so-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def geojson_positions(geometry, geometry_index):
    """Positions of one geometry part (MultiLineString: one of its lines)."""
    kind, coordinates = geometry["type"], geometry["coordinates"]
    if kind == "Point":
        return [coordinates]
    if kind == "MultiLineString":
        return coordinates[geometry_index]
    return coordinates


def position_e8(position):
    alt = geo.parse_decimal_fixed(position[2], 3) if len(position) > 2 else None
    return [geo.parse_decimal_fixed(position[0], 8),
            geo.parse_decimal_fixed(position[1], 8), alt]


def _set(path, value):
    """A mutation that assigns value at a key path of the package."""
    def mutate(pkg):
        node = pkg
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    return mutate


def _delete(path):
    def mutate(pkg):
        node = pkg
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]
    return mutate


def _many_props(pkg):
    pkg["targets"][0]["props"] = {"k%d" % j: "v" for j in range(9)}


def _copy_first_target(pkg):
    pkg["targets"][1] = copy.deepcopy(pkg["targets"][0])


def _many_skipped(pkg):
    entry = pkg["source"]["skipped"][0]
    pkg["source"]["skipped"] = [dict(entry, feature_index=i) for i in range(51)]
    pkg["source"]["features"] = 60
    pkg["source"]["skipped_total"] = 51


REJECTIONS = [
    ("payload is a list", lambda pkg: [pkg], "invalid_stakeout_import", ""),
    ("schema 2", _set(["schema"], 2), "invalid_stakeout_import", "schema"),
    ("schema True", _set(["schema"], True), "invalid_stakeout_import", "schema"),
    ("project_id ../x", _set(["project_id"], "../x"), "invalid_stakeout_import", "project_id"),
    ("project_id empty", _set(["project_id"], ""), "invalid_stakeout_import", "project_id"),
    ("project_id too long", _set(["project_id"], "a" * 65), "invalid_stakeout_import", "project_id"),
    ("project_id dot", _set(["project_id"], "p.1"), "invalid_stakeout_import", "project_id"),
    ("project_id null", _set(["project_id"], None), "invalid_stakeout_import", "project_id"),
    ("lat float", _set(["targets", 0, "lat_e8"], 5100000000.0),
     "invalid_stakeout_import", "targets[0].lat_e8"),
    ("lat bool", _set(["targets", 0, "lat_e8"], True),
     "invalid_stakeout_import", "targets[0].lat_e8"),
    ("lat out of range", _set(["targets", 4, "lat_e8"], 9000000001),
     "coordinate_out_of_range", "targets[4].lat_e8"),
    ("lon out of range", _set(["targets", 4, "lon_e8"], -18000000001),
     "coordinate_out_of_range", "targets[4].lon_e8"),
    ("alt float", _set(["targets", 4, "alt_import"], 412.3),
     "invalid_stakeout_import", "targets[4].alt_import"),
    ("alt bool", _set(["targets", 4, "alt_import"], True),
     "invalid_stakeout_import", "targets[4].alt_import"),
    ("alt out of range", _set(["targets", 4, "alt_import"], 100000001),
     "coordinate_out_of_range", "targets[4].alt_import"),
    ("lat missing", _delete(["targets", 0, "lat_e8"]),
     "invalid_stakeout_import", "targets[0].lat_e8"),
    ("alt missing", _delete(["targets", 4, "alt_import"]),
     "invalid_stakeout_import", "targets[4].alt_import"),
    ("part_index beyond parts", _set(["targets", 0, "part_index"], 5),
     "invalid_stakeout_import", "targets[0].part_index"),
    ("coord_index beyond coords_total", _set(["targets", 3, "coord_index"], 4),
     "invalid_stakeout_import", "targets[3].coord_index"),
    ("multipoint coord_index beyond coords_total", _set(["targets", 6, "coord_index"], 2),
     "invalid_stakeout_import", "targets[6].coord_index"),
    ("duplicate target", _copy_first_target, "invalid_stakeout_import", "targets[1]"),
    ("target off its unthinned line", _set(["targets", 1, "lat_e8"], 5100008990),
     "invalid_stakeout_import", "targets[1].lat_e8"),
    ("target longitude off its unthinned line", _set(["targets", 1, "lon_e8"], 1000000001),
     "invalid_stakeout_import", "targets[1].lon_e8"),
    ("target altitude off its unthinned line", _set(["targets", 1, "alt_import"], 0),
     "invalid_stakeout_import", "targets[1].alt_import"),
    ("name too long", _set(["targets", 0, "name"], "x" * 81),
     "invalid_stakeout_import", "targets[0].name"),
    ("name with newline", _set(["targets", 0, "name"], "a\nb"),
     "invalid_stakeout_import", "targets[0].name"),
    ("name blank", _set(["targets", 0, "name"], "  "),
     "invalid_stakeout_import", "targets[0].name"),
    ("name null", _set(["targets", 0, "name"], None),
     "invalid_stakeout_import", "targets[0].name"),
    ("nine props", _many_props, "invalid_stakeout_import", "targets[0].props"),
    ("prop key too long", _set(["targets", 0, "props"], {"k" * 41: "v"}),
     "invalid_stakeout_import", "targets[0].props"),
    ("props not an object", _set(["targets", 0, "props"], []),
     "invalid_stakeout_import", "targets[0].props"),
    ("prop value a number", _set(["targets", 0, "props"], {"material": 5}),
     "invalid_stakeout_import", "targets[0].props.material"),
    ("prop value too long", _set(["targets", 0, "props"], {"material": "x" * 81}),
     "invalid_stakeout_import", "targets[0].props.material"),
    ("part kind polygon", _set(["parts", 0, "kind"], "polygon"),
     "invalid_stakeout_import", "parts[0].kind"),
    ("part name empty", _set(["parts", 0, "name"], ""),
     "invalid_stakeout_import", "parts[0].name"),
    ("point with two coordinates", _set(["parts", 1, "coords_total"], 2),
     "invalid_stakeout_import", "parts[1].coords_total"),
    ("point with stored coordinates", _set(["parts", 1, "coords_e8"], [[999999943, 5100000027, 412300]]),
     "invalid_stakeout_import", "parts[1].coords_e8"),
    ("line thinned flag wrong", _set(["parts", 0, "coords_thinned"], True),
     "invalid_stakeout_import", "parts[0].coords_thinned"),
    ("line coordinate without altitude", _set(["parts", 0, "coords_e8", 1], [1000000000, 5100008989]),
     "invalid_stakeout_import", "parts[0].coords_e8[1]"),
    ("line coordinate out of range", _set(["parts", 0, "coords_e8", 0, 1], 9000000001),
     "coordinate_out_of_range", "parts[0].coords_e8[0][1]"),
    ("line coordinate float", _set(["parts", 0, "coords_e8", 0, 0], 1000000000.0),
     "invalid_stakeout_import", "parts[0].coords_e8[0][0]"),
    ("line with one stored coordinate", _set(["parts", 3, "coords_e8"], [[1000100000, 5100100000, None]]),
     "invalid_stakeout_import", "parts[3].coords_e8"),
    ("part without targets", _delete(["targets", 4]), "invalid_stakeout_import", "parts[1]"),
    ("no parts", _set(["parts"], []), "invalid_stakeout_import", "parts"),
    ("skip reason unknown", _set(["source", "skipped", 0, "reason"], "other"),
     "invalid_stakeout_import", "source.skipped[0].reason"),
    ("skip type empty", _set(["source", "skipped", 0, "type"], ""),
     "invalid_stakeout_import", "source.skipped[0].type"),
    ("51 skipped features", _many_skipped, "invalid_stakeout_import", "source.skipped"),
    ("skipped_total below the list", _set(["source", "skipped_total"], 0),
     "invalid_stakeout_import", "source.skipped_total"),
    ("source too large", _set(["source", "bytes"], 4194305),
     "invalid_stakeout_import", "source.bytes"),
    ("source missing", _delete(["source"]), "invalid_stakeout_import", "source"),
    ("no targets", _set(["targets"], []), "invalid_stakeout_import", "targets"),
]


PID = "project-00000001-0001"


FP = 700000000


_real_open = builtins.open


_real_rename = os.rename


_real_stat = os.stat


_real_load = json.load  # what the ujson stub calls


def _pad(text, length):
    return text + "x" * (length - len(text)) if length > len(text) else text


def wide_package(name_len, coords):
    """500 line parts with one target each: the worst case for the file size.

    Names are padded with "x" to name_len characters; every target carries
    eight short properties. Key order as in the import contract.
    """
    parts, targets = [], []
    for i in range(500):
        coords_e8 = [[1000000000 + 1000 * c, 5100000000 + 100000 * i, None]
                     for c in range(coords)]
        parts.append({"kind": "line", "name": _pad("Line %03d" % i, name_len),
                      "feature_index": i, "geometry_index": 0, "coords_total": coords,
                      "coords_e8": coords_e8, "coords_thinned": False})
        targets.append({"part_index": i, "coord_index": 0,
                        "name": _pad("Line %03d / P001" % i, name_len),
                        "lat_e8": coords_e8[0][1], "lon_e8": coords_e8[0][0],
                        "alt_import": None,
                        "props": {"p%d" % j: "v%d" % j for j in range(8)}})
    return {"schema": 1, "project_id": PID,
            "source": {"filename": "wide.geojson", "bytes": 1000000, "features": 500,
                       "skipped": [], "skipped_total": 0},
            "parts": parts, "targets": targets}


def _failing_open(predicate, error):
    """builtins.open that raises error for the paths and modes predicate selects."""
    def fake_open(path, mode="r", *args, **kwargs):
        if predicate(str(path), mode):
            raise error
        return _real_open(path, mode, *args, **kwargs)
    return fake_open


class _MemoryLowFile:
    """A file whose second write raises MemoryError."""

    def __init__(self, handle):
        self.handle = handle
        self.writes = 0

    def write(self, data):
        self.writes += 1
        if self.writes > 1:
            raise MemoryError
        return self.handle.write(data)

    def __getattr__(self, name):
        return getattr(self.handle, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.handle.close()


class _HeadWriter:
    """Records what a download writes; the head is kept apart from the file."""

    def __init__(self, fail_at=None, error=None):
        self.head = None
        self.pieces = []
        self.drains = 0
        self.fail_at = fail_at
        self.error = error

    def write(self, data):
        if self.head is None:
            self.head = bytes(data)
            return
        if len(self.pieces) + 1 == self.fail_at:
            raise self.error
        self.pieces.append(bytes(data))

    async def drain(self):
        self.drains += 1

    @property
    def body(self):
        return b"".join(self.pieces)


def _head(size):
    return b"HEAD %d\n" % size


class _StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory(self, prefix="stakeout-store-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "stakeout")
        self.store = stakeout.TargetStore(self.root)
        self.check = lambda pid: FP
        self.ok = lambda n: True
        logger = mock.patch.object(stakeout, "log")
        self.log = logger.start()
        self.addCleanup(logger.stop)

    # --- helpers ---------------------------------------------------------

    def add(self, pkg=None, store=None, check=None, capacity=None, body=None, **kwargs):
        if body is None:
            body = compact(pkg or sample_package(PID))
        return run((store or self.store).import_package(
            body, check or self.check, capacity or self.ok, **kwargs))

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(stakeout.StakeoutError) as caught:
            result = call(*args, **kwargs)
            if asyncio.iscoroutine(result):
                run(result)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception

    def refused_import(self, code, **kwargs):
        return self.refused(code, self.add, **kwargs)

    def sets(self, store=None, fingerprint=FP, project_id=PID):
        return run((store or self.store).sets(project_id, fingerprint))

    def delete(self, set_id=SAMPLE_SET_ID, store=None, fingerprint=FP, project_id=PID,
               **kwargs):
        return run((store or self.store).delete_set(project_id, fingerprint, set_id, 0,
                                                    **kwargs))

    def download(self, set_id=SAMPLE_SET_ID, store=None, fingerprint=FP, project_id=PID,
                 writer=None):
        """The bytes a download sends after its head."""
        writer = writer or _HeadWriter()
        run((store or self.store).send_set(writer, project_id, fingerprint, set_id, _head))
        self.assertEqual(writer.head, _head(len(writer.body)))
        return writer.body

    def path(self, set_id=SAMPLE_SET_ID, project_id=PID):
        return os.path.join(self.root, project_id, set_id + ".json")

    def name(self, set_id=SAMPLE_SET_ID, project_id=PID):
        return "%s/%s.json" % (project_id, set_id)

    def files(self):
        """Every file under the store root, as <project_id>/<name>."""
        found = []
        for folder, _dirs, names in os.walk(self.root):
            for name in names:
                found.append(os.path.relpath(os.path.join(folder, name),
                                             self.root).replace(os.sep, "/"))
        return sorted(found)

    def snapshot(self):
        result = {}
        for name in self.files():
            with _real_open(os.path.join(self.root, name), "rb") as fh:
                result[name] = fh.read()
        return result

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _real_open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else json.dumps(data).encode())

    def read(self, path):
        with _real_open(path, "rb") as fh:
            return fh.read()

    def fresh(self):
        return stakeout.TargetStore(self.root)

    def stored_sample(self):
        """The bytes of the sample set as the store writes them."""
        self.add()
        data = self.read(self.path())
        os.remove(self.path())
        self.store.invalidate(PID)
        return data

    def assert_no_set(self):
        self.assertEqual(self.files(), [])
        self.assertIs(self.store.busy, False)
        self.assertEqual(self.sets(self.fresh()), [])

    def states(self, store=None):
        return {s["set_id"]: s["state"] for s in self.sets(store or self.fresh())}

    @contextlib.contextmanager
    def immutable_patches(self):
        """Fails the test if anything renames, removes or makes a file or folder."""
        with contextlib.ExitStack() as stack:
            for name in ("rename", "remove", "rmdir", "mkdir"):
                stack.enter_context(mock.patch.object(
                    stakeout.os, name, side_effect=AssertionError("os." + name)))
            yield


class _Gate:
    """Holds the first service pause that until(meter) selects until opened."""

    def __init__(self, test, until=None):
        self.reached = asyncio.Event()
        self.opened = asyncio.Event()
        self.until = until or (lambda: True)
        self.used = False
        real_pause = stakeout._pause

        async def pause(meter):
            if not self.used and self.until():
                self.used = True
                self.reached.set()
                await self.opened.wait()
            await real_pause(meter)

        patch = mock.patch.object(stakeout, "_pause", pause)
        patch.start()
        test.addCleanup(patch.stop)


class _Survey:
    """The part of a tracker reconcile_deletions reads: the live projects."""

    def __init__(self, *project_ids):
        self.projects = [{"id": project_id} for project_id in project_ids]


class FakeClock:
    """A tick counter that moves only when a test moves it.

    Wraps like MicroPython's ticks_ms (period 2**30) and gives ticks_diff its
    wrap-safe meaning. A service pause (asyncio.sleep_ms) costs `suspension`
    ms of other tasks' time and then really yields to the event loop.
    """
    PERIOD = 1 << 30

    def __init__(self, test, start=1000, suspension=0):
        self.now = start
        self.suspension = suspension
        self.sleeps = 0
        for patch in (mock.patch.object(stakeout.time, "ticks_ms", self.ticks_ms),
                      mock.patch.object(stakeout.time, "ticks_diff", self.ticks_diff),
                      mock.patch.object(stakeout.asyncio, "sleep_ms", self.sleep_ms)):
            patch.start()
            test.addCleanup(patch.stop)

    def ticks_ms(self):
        return self.now % self.PERIOD

    @classmethod
    def ticks_diff(cls, a, b):
        half = cls.PERIOD >> 1
        return ((a - b + half) & (cls.PERIOD - 1)) - half

    def advance(self, ms):
        self.now += ms

    async def sleep_ms(self, ms):
        self.sleeps += 1
        self.now += self.suspension
        await asyncio.sleep(0)


class _CostModel:
    """A deterministic model of what the stakeout store costs on the device.

    One clock for one sequential workload. Every file, directory, hash and
    JSON operation of the store charges a modeled number of milliseconds
    (ASSUMPTIONS, not measurements: the device checks in the validation
    protocol decide). A service pause ends a stretch; the longest stretch
    without a pause is the modeled block. The injected costs of single slow
    calls (the parse of the package, gc.collect, the flash probe and the
    serialization of one huge part) are charged like any other but also
    summed per stretch, so the budget can exclude them (`worst`) while the
    diagnostics must still see them (`raw_worst`).
    """
    ENTRY = 0.25        # ms per directory entry listed
    CALL = {"ilistdir": 20, "listdir": 20, "stat": 3, "mkdir": 40, "rename": 60,
            "remove": 50, "rmdir": 40, "open": 10, "seek": 1, "read": 3,
            "write": 8, "flush": 30, "close": 40}
    HASH_PER_KIB = 0.5
    DUMPS_PER_KIB = 2.0         # JSON text written, 1 ms per 512 bytes
    VALIDATE_PER_UNIT = {"targets": 1.0, "coords": 0.15}  # per target/part head, per vertex
    SUSPENSION = 2              # ms the other tasks keep the loop per pause
    # Injected single costs.
    PARSE_PER_KIB = 7.0         # ujson.loads of the package (about 819 ms for P128)
    GC = 100
    STATVFS = 600
    HUGE_DUMPS = 60000          # a dumps result this long is one huge part

    def __init__(self):
        self.now = 1000.0
        self.since = self.now
        self.injected = 0.0
        self.calls = []         # (kind, ms) of every injected call
        self.sleeps = 0
        self.validating = False
        self.worst = 0
        self.raw_worst = 0

    # --- the clock -------------------------------------------------------

    def ticks_ms(self):
        return int(self.now) % FakeClock.PERIOD

    def charge(self, ms):
        self.now += ms

    def inject(self, kind, ms):
        self.calls.append((kind, ms))
        self.now += ms
        self.injected += ms

    def close(self):
        raw = self.now - self.since
        self.raw_worst = max(self.raw_worst, raw)
        self.worst = max(self.worst, raw - self.injected)

    async def sleep_ms(self, ms):
        self.close()
        self.sleeps += 1
        self.now += self.SUSPENSION
        await asyncio.sleep(0)
        self.since = self.now
        self.injected = 0.0

    def begin(self):
        self.worst = self.raw_worst = 0
        self.since = self.now
        self.injected = 0.0
        del self.calls[:]

    def end(self):
        self.close()
        return int(self.worst), int(self.raw_worst)

    # --- the patched environment -----------------------------------------

    def installed(self):
        model = self
        real_os, real_json, real_hashlib = os, stakeout.ujson, hashlib
        real_validate, real_due = stakeout.validate_import, stakeout._Pacer.due

        class Files:
            def __init__(self, handle):
                self.handle = handle

            def read(self, size=-1):
                model.charge(model.CALL["read"])
                return self.handle.read(size)

            def write(self, data):
                model.charge(model.CALL["write"])
                return self.handle.write(data)

            def seek(self, *args):
                model.charge(model.CALL["seek"])
                return self.handle.seek(*args)

            def flush(self):
                model.charge(model.CALL["flush"])
                self.handle.flush()

            def close(self):
                model.charge(model.CALL["close"])
                self.handle.close()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

        class Os:
            def __getattr__(self, name):
                return getattr(real_os, name)

            def ilistdir(self, path):
                entries = real_os.ilistdir(path)
                model.charge(model.CALL["ilistdir"])
                return self.counted(entries)

            @staticmethod
            def counted(entries):
                for entry in entries:
                    model.charge(model.ENTRY)
                    yield entry

            def listdir(self, path):
                names = real_os.listdir(path)
                model.charge(model.CALL["listdir"] + model.ENTRY * len(names))
                return names

        def operation(name):
            def call(*args, **kwargs):
                result = getattr(real_os, name)(*args, **kwargs)
                model.charge(model.CALL[name])
                return result
            return call

        for name in ("stat", "mkdir", "rename", "remove", "rmdir"):
            setattr(Os, name, staticmethod(operation(name)))

        def open_file(path, mode="r", *args, **kwargs):
            model.charge(model.CALL["open"])
            return Files(_real_open(path, mode, *args, **kwargs))

        def dumps(item):
            text = real_json.dumps(item)
            ms = len(text) / 1024 * model.DUMPS_PER_KIB
            if len(text) > model.HUGE_DUMPS:
                model.inject("dumps", ms)
            else:
                model.charge(ms)
            return text

        def loads(data):
            if len(data) > 16384:
                model.inject("parse", len(data) / 1024 * model.PARSE_PER_KIB)
            else:
                model.charge(len(data) / 1024 * model.DUMPS_PER_KIB)
            return real_json.loads(data)

        class Digest:
            def __init__(self, *args):
                self.real = real_hashlib.sha256(*args)

            def update(self, data):
                model.charge(len(data) / 1024 * model.HASH_PER_KIB)
                self.real.update(data)

            def __getattr__(self, name):
                return getattr(self.real, name)

        async def validate(payload, meter=None):
            model.validating = True
            try:
                return await real_validate(payload, meter)
            finally:
                model.validating = False

        def due(pacer, kind, units=1):
            if model.validating:
                model.charge(model.VALIDATE_PER_UNIT[kind] * units)
            return real_due(pacer, kind, units)

        stack = contextlib.ExitStack()
        for target, name, value, create in (
                (stakeout.time, "ticks_ms", self.ticks_ms, False),
                (stakeout.time, "ticks_diff", FakeClock.ticks_diff, False),
                (stakeout.asyncio, "sleep_ms", self.sleep_ms, False),
                (stakeout, "os", Os(), False),
                (stakeout, "open", open_file, True),
                (stakeout, "ujson", types.SimpleNamespace(dumps=dumps, loads=loads), False),
                (stakeout, "hashlib", types.SimpleNamespace(sha256=Digest), False),
                (stakeout, "gc", types.SimpleNamespace(
                    collect=lambda: model.inject("gc", model.GC)), False),
                (stakeout, "validate_import", validate, False),
                (stakeout._Pacer, "due", due, False)):
            stack.enter_context(mock.patch.object(target, name, value, create=create))
        return stack


UINT32 = 4294967295


TRAILER_HEAD = b',\n"summary": '


async def _no_pause(meter):
    """A service pause that does not sleep (the size tests write many files)."""
    meter.resume(meter.suspend())


def device_dumps(value):
    """ujson.dumps as on the device: raw UTF-8, not \\u escapes."""
    return json.dumps(value, ensure_ascii=False)


def maximal_summary(text_char="\U0001d11e"):
    """The largest summary C1 allows: every text and integer at its maximum."""
    body = stakeout.MAX_SET_FILE_BYTES - stakeout.TRAILER_BYTES
    return {"layout": 2, "set_id": "so-ffffffff", "project_id": "P" * 64,
            "project_created_at": UINT32, "imported_at": UINT32,
            "source": {"filename": text_char * stakeout.MAX_FILENAME,
                       "bytes": stakeout.MAX_SOURCE_BYTES,
                       "features": stakeout.MAX_FEATURES,
                       "skipped_total": stakeout.MAX_FEATURES},
            "parts": 500, "targets": 500, "coords": stakeout.MAX_COORDS_PER_SET,
            "body_bytes": body, "body_sha256": "f" * 64, "targets_offset": body - 1}


def maximal_text_package(char, props, value_length):
    """As many targets as fit 131072 bytes, each with a maximal name and
    props maximal keys with values of value_length, all in char, plus a
    maximal filename and skip list: the text that expands most when stored."""
    def build(count):
        targets = []
        for i in range(count):
            keys = [("%d" % j) + char * (stakeout.MAX_PROP_KEY - 1) for j in range(props)]
            targets.append({"part_index": 0, "coord_index": i,
                            "name": char * stakeout.MAX_NAME, "lat_e8": -9000000000, "lon_e8": -18000000000,
                            "alt_import": -20000000,
                            "props": {key: char * value_length for key in keys}})
        skipped = [{"feature_index": 4999, "type": char * stakeout.MAX_TYPE,
                    "reason": "unsupported_geometry"}] * stakeout.MAX_SKIPPED
        return {"schema": 1, "project_id": "P" * 64,
                "source": {"filename": char * stakeout.MAX_FILENAME, "bytes": 4194304,
                           "features": 5000, "skipped": skipped, "skipped_total": 5000},
                "parts": [{"kind": "multipoint", "name": char * stakeout.MAX_NAME,
                           "feature_index": 4999, "geometry_index": 4999,
                           "coords_total": 1000000, "coords_thinned": False,
                           "coords_e8": []}],
                "targets": targets}

    def size(pkg):
        # The browser sends raw UTF-8 (JSON.stringify).
        return len(json.dumps(pkg, separators=(",", ":"), ensure_ascii=False).encode())

    count = 1
    while count < 500 and size(build(count + 1)) <= stakeout.MAX_IMPORT_BYTES:
        count += 1
    return build(count)


class _SetFileCase(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory(self, prefix="stakeout-setfile-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        logger = mock.patch.object(stakeout, "log")
        self.log = logger.start()
        self.addCleanup(logger.stop)

    def doc(self, pkg=None, created=FP, imported=845000000):
        plan = run(stakeout.validate_import(pkg or sample_package(PID)))
        return set_doc(plan, project_created_at=created, imported_at=imported)

    def path(self, doc):
        return os.path.join(self.tmp, doc["set_id"] + ".json")

    def store(self, doc, path=None, **kwargs):
        """Write doc with the layout-2 writer; returns (summary, file bytes)."""
        path = path or self.path(doc)
        summary = run(stakeout._store_set_file(path, doc, **kwargs))
        with _real_open(path, "rb") as fh:
            return summary, fh.read()

    def files(self):
        return sorted(os.listdir(self.tmp))


class _ReadSpy:
    """A file that records (position, requested, returned) of every read;
    fail["on"] makes the next reads raise OSError(5)."""

    def __init__(self, handle, reads, fail=None):
        self.handle = handle
        self.reads = reads
        self.fail = fail

    def read(self, size=-1):
        if self.fail is not None and self.fail["on"]:
            raise OSError(5, "io")
        at = self.handle.tell()
        data = self.handle.read(size)
        self.reads.append((at, size, len(data)))
        return data

    def __getattr__(self, name):
        return getattr(self.handle, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.handle.close()


@contextlib.contextmanager
def _writes_and_pauses(fail=None):
    """Records every os.remove, os.rmdir and os.rename of stakeout (by base
    name) and every service pause; fail(kind, name), if given, may return an
    exception to raise instead of the call."""
    events = []
    real = {kind: getattr(os, kind) for kind in ("remove", "rmdir", "rename")}
    real_sleep = stakeout.asyncio.sleep_ms

    def recording(kind):
        def call(path, *args):
            name = os.path.basename(path)
            events.append((kind, name))
            error = fail(kind, name) if fail is not None else None
            if error is not None:
                raise error
            return real[kind](path, *args)
        return call

    async def sleep_ms(ms):
        events.append(("sleep",))
        await real_sleep(ms)

    with contextlib.ExitStack() as stack:
        for kind in real:
            stack.enter_context(mock.patch.object(stakeout.os, kind, recording(kind)))
        stack.enter_context(mock.patch.object(stakeout.asyncio, "sleep_ms", sleep_ms))
        yield events


def _nth(kind, number, error):
    """A fail() for _writes_and_pauses: error at the number-th call of kind."""
    seen = []

    def fail(called, _name):
        if called == kind:
            seen.append(called)
            if len(seen) == number:
                return error
        return None
    return fail


class _LockCase(_StoreCase):
    def assert_paced(self, events):
        """Every write is followed by a pause before the next write or the end."""
        last = None
        for event in events:
            if event[0] == "sleep":
                last = "sleep"
            else:
                self.assertNotEqual(last, "write", events)
                last = "write"
        self.assertEqual(last, "sleep", events)

    def warned(self):
        return [call for call in self.log.call_args_list if call[0][0] == "WARN"]

    def locked_clear(self, store=None, project_id=PID):
        store = store or self.store

        async def scenario():
            async with store.mutation():
                return await store.clear_removed(project_id)
        return run(scenario())

    def imported_at(self, store=None, set_id=SAMPLE_SET_ID):
        for summary in self.sets(store):
            if summary["set_id"] == set_id:
                return summary["imported_at"]
        raise AssertionError("not listed: " + set_id)


__all__ = [
    'FIXTURES',
    'FP',
    'FakeClock',
    'P128',
    'P256',
    'P256_PROP_VALUE_LENGTH',
    'PART_KEYS',
    'PID',
    'REJECTIONS',
    'REPO',
    'SAMPLE_GEOJSON',
    'SAMPLE_PACKAGE',
    'SAMPLE_SET_ID',
    'SOURCE_KEYS',
    'TARGET_KEYS',
    'TESTS',
    'TRAILER_HEAD',
    'UINT32',
    '_CostModel',
    '_Gate',
    '_HeadWriter',
    '_LockCase',
    '_MemoryLowFile',
    '_ReadSpy',
    '_SetFileCase',
    '_StoreCase',
    '_Survey',
    '_copy_first_target',
    '_delete',
    '_failing_open',
    '_head',
    '_many_props',
    '_many_skipped',
    '_no_pause',
    '_nth',
    '_pad',
    '_real_load',
    '_real_open',
    '_real_rename',
    '_real_stat',
    '_set',
    '_writes_and_pauses',
    'canonical_set_id',
    'compact',
    'device_dumps',
    'geojson_positions',
    'make_package',
    'maximal_summary',
    'maximal_text_package',
    'position_e8',
    'run',
    'sample_package',
    'set_doc',
    'wide_package',
]
