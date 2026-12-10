# SPDX-License-Identifier: AGPL-3.0-only
"""Store builders, the corpus and the runtimes of the load equality suites; no test discovery.

The rc11 equality of batch 1 (test_load_cooperative) and the rc12 equality of
batch 6 (test_journal_load_safety) load the same fixture stores, once with
the previous firmware's functions and once with the current ones.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import json
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import pointstore
import tracking
from fakes import FIX
from restore_power_cut_fixtures import SEGMENT_BYTES, close, fix
from maintenance_fixtures import compaction_survey, file_snapshot, incident_state, rc10_survey, survey_of

ROWS, KIB4 = 4, 4096


def deficit_store(t, keep=24, gone=24):
    """The incident shape with more rows: the point store drops Gone behind checkpoint C."""
    keep_id = t.create_project("Keep")["id"]
    t.start_line("K", .2)
    for index in range(keep): t.add_vertex(fix(index, 3))
    t.set_line_state("finish")
    t._sequence = 700
    gone_id = t.create_project("Gone")["id"]
    t.start_line("G", .2)
    for index in range(gone): t.add_vertex(fix(100 + index, 4))
    t.set_line_state("finish")
    t.compact()
    gone_line = t._project(gone_id)["lines"][0]["id"]
    t.select_project(keep_id)
    t.delete_project(gone_id)
    t._sync_journal(close=False); t.point_store.sync()
    t.point_store.rewrite([line["id"] for project in t.projects for line in project["lines"]])
    return gone_line


def asset_store(t, assets=40):
    t.create_project("Assets")
    for index in range(assets):
        t.add_asset("tree", "Asset %d" % index, "synthetic", fix(index, 2),
                    link_to_active_line=False)
    t.compact()


def undo_deficit_store(t):
    """A checkpoint written before two undos: later removes explain its deficit."""
    t.create_project("Undo")
    t.start_line("U", .2)
    for index in range(9): t.add_vertex(fix(index, 6))
    t.compact()
    t.undo_last(); t.undo_last()


def rc10_store(t):
    with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", SEGMENT_BYTES):
        rc10_survey(t)


class CooperativeLoadFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-coop-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def store(self, builder, name="store"):
        folder = os.path.join(self.tmp.name, name)
        os.mkdir(folder)
        if getattr(builder, "files", None) is not None:
            for file_name, text in builder.files.items():
                with open(os.path.join(folder, file_name), "w") as target: target.write(text)
            return os.path.join(folder, "survey"), None
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try: extra = builder(tracker)
        finally: close(tracker)
        return os.path.join(folder, "survey"), extra

    def boot(self, path, probe, *patches):
        """initialize_async under the probe; returns (tracker, exception or None)."""
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        error = None
        with contextlib.ExitStack() as stack:
            for patch in patches: stack.enter_context(patch)
            stack.enter_context(probe)
            try: asyncio.run(tracker.initialize_async())
            except Exception as raised: error = raised
        return tracker, error

    def assert_bounded(self, gaps, label):
        self.assertTrue(gaps, label)
        for rows, size, _ms, _phases in gaps:
            self.assertLessEqual(rows, ROWS, (label, gaps))
            self.assertLessEqual(size, KIB4, (label, gaps))


def rc11_corpus():
    """(name, builder) of the stores the rc11 equality covers; reused by later batches."""
    from tracking_model_fixtures import record_every_kind

    def every_kind(t):
        record_every_kind(t, [1_800_000_000]); t.compact()

    def damaged(variant):
        def builder(t):
            compaction_survey(t)
            from tracking_model_fixtures import damage_checkpoint
            damage_checkpoint(t.checkpoint_path, variant)
        return builder

    def candidates(t):
        # A later .tmp and .previous next to the main checkpoint.
        compaction_survey(t)
        shutil.copy(t.checkpoint_path, t.checkpoint_path + ".previous")
        t.add_asset("tree", "after", "", FIX, link_to_active_line=False)
        t.compact()
        shutil.copy(t.checkpoint_path, t.checkpoint_path + ".tmp")

    def journal_only(t):
        compaction_survey(t)
        t.add_asset("tree", "tail", "", FIX, link_to_active_line=False)
        for suffix in ("", ".tmp", ".previous"):
            for name in (t.checkpoint_path, t.journal_history_path):
                if os.path.exists(name + suffix): os.remove(name + suffix)

    def unmarked_journal(t):
        t.create_project("Unmarked")
        t.start_line("J", .2)
        for index in range(6): t.add_vertex(fix(index, 1))
        t.set_line_state("finish")
        os.remove(t.journal_history_path)

    def reactivated(t):
        from archive_reactivation_fixtures import seed
        metadata, _wanted = seed(t)
        asyncio.run(t.reactivate_archive_async(metadata["id"]))

    public = []
    for tag in ("v15.8.0", "v15.8.1"):
        with open(os.path.join(os.path.dirname(__file__), "fixtures",
                               "public-%s-upgrade.json" % tag)) as source:
            snapshot = json.load(source)
        for suffix in ("", ".tmp", ".previous"):
            files = dict((name + suffix if name in (
                "survey.checkpoint.json", "survey.points-v1.jsonl.segments.json") else name,
                text) for name, text in snapshot["files"].items())
            public.append(("public %s%s" % (tag, suffix), mock.Mock(files=files)))
        public.append(("public %s journal" % tag, mock.Mock(files=snapshot["journal_files"])))
    return tuple(public) + (("compaction", compaction_survey), ("rc10", rc10_store),
            ("incident", incident_state), ("deficit", deficit_store),
            ("undo deficit", undo_deficit_store), ("assets", asset_store),
            ("every kind", every_kind), ("damaged line", damaged("line")),
            ("damaged asset", damaged("asset")), ("damaged vertex", damaged("vertex")),
            ("candidates", candidates), ("journal only", journal_only),
            ("unmarked journal", unmarked_journal), ("reactivated", reactivated))


def load_outcome(folder):
    """(result, files) of one load of the store in folder, as an rc11 caller sees it."""
    tracker = tracking.Tracker(os.path.join(folder, "survey"), autoload=False,
                               point_store_autoload=False)
    try:
        try:
            tracker.initialize()
            result = ("loaded", json.dumps(survey_of(tracker), sort_keys=True),
                      tracker._checkpoint_order, tracker._checkpoint_segment,
                      tracker._checkpoint_offset, tracker._event_sequence,
                      json.dumps(tracker.profiles, sort_keys=True))
        except Exception as error:
            # As rc11 callers see it: SurveyLoadError (#134 D2) is a ValueError.
            builtin = next(kind for kind in type(error).__mro__
                           if kind.__module__ == "builtins")
            result = ("failed", builtin.__name__, str(error))
    finally: close(tracker)
    return result, file_snapshot(folder)


def micropython_runtime():
    """ujson.loads and text files as MicroPython 1.28 has them (NativeMicroPythonTests).

    The parser takes text or bytes up to the first NUL and does not check
    bytes for UTF-8 first; text files decode strict UTF-8 per row and never
    translate line ends (CPython's text reader turns CRLF into LF)."""
    import builtins

    def loads(value):
        if isinstance(value, (bytes, bytearray)):
            value = bytes(value).decode("utf-8", "surrogateescape")
        return json.loads(value.split("\x00", 1)[0])
    shim = mock.Mock(loads=loads, dumps=json.dumps)
    base = getattr(tracking.journal, "open", builtins.open)
    base_points = getattr(pointstore, "open", builtins.open)

    def opener(original):
        def open_(path, mode="r", *args, **kwargs):
            if "b" not in mode:
                kwargs.setdefault("newline", "")
                kwargs.setdefault("encoding", "utf-8")
            handle = original(path, mode, *args, **kwargs)
            # MicroPython files have no truncate(): a scan keeps a damaged tail.
            return _NoTruncate(handle) if mode == "r+b" else handle
        return open_
    stack = contextlib.ExitStack()
    stack.enter_context(support.patch_module_global("tracking", "ujson", shim))
    stack.enter_context(mock.patch.object(pointstore, "ujson", shim))
    stack.enter_context(support.patch_module_global("tracking", "open", opener(base),
                                                    create=True))
    stack.enter_context(mock.patch.object(pointstore, "open", opener(base_points),
                                          create=True))
    return stack


class _NoTruncate:
    def __init__(self, handle): self._handle = handle

    def truncate(self, *args):
        raise AttributeError("'FileIO' object has no attribute 'truncate'")

    def __enter__(self): return self

    def __exit__(self, *args): self._handle.close()

    def __getattr__(self, name): return getattr(self._handle, name)


__all__ = ["CooperativeLoadFixture", "asset_store", "deficit_store", "load_outcome",
           "micropython_runtime", "rc10_store", "rc11_corpus", "undo_deficit_store"]
