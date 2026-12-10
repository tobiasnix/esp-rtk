# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for stakeout session http; no test discovery or device access."""

import support
import ast
import builtins
import contextlib
import inspect
import json
import os
import textwrap
from unittest import mock
import stakeout_session
import state
import tracking
import web
from support import cfg
from http_fixtures import StakeoutHttpFixture, _real_open
from stakeout_session_fixtures import GST_SENTENCE, P2, on_p2

SETTINGS = "/api/stakeout/settings"


FACTORY = {"tolerance_m": 0.1, "fine_radius_m": 5.0}


SET_ID = P2["set_id"]


TID = P2["tid"]


TRACKING = "/api/tracking"


KEEP = {"cancel_measurement", "start_line", "add_vertex", "add_asset", "undo",
        "rename_project", "verify_archive", "compact", "pause", "resume", "finish",
        # #39: a frame assignment changes neither the active project nor the survey.
        "frame_assignment_preview", "assign_reference_frame", "revoke_reference_frame",
        # #91 E12: a deleted archive is no active project; a live owner keeps its sets.
        "delete_archive"}


def _is_action(node):
    return isinstance(node, ast.Name) and node.id == "action"


def _is_text(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _action_literals(func):
    """The action names that func compares the name ``action`` with.

    Read are ``action == "x"`` (either side) and ``action in`` a literal
    tuple, list or set of strings only. ``action in`` a name or attribute
    reads the strings of the web module tuple of that name (such as
    FRAME_ASSIGNMENT_ACTIONS) and is skipped only when web has no such
    tuple (the samples below). Any other comparison of
    ``action`` with a string literal (!=, not in, is, a mixed set) raises
    AssertionError, so no action can escape the inventory. func may also be
    source text.
    """
    source = func if isinstance(func, str) else inspect.getsource(func)
    found = set()
    for node in ast.walk(ast.parse(textwrap.dedent(source))):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left] + node.comparators
        for index, op in enumerate(node.ops):
            left, right = operands[index], operands[index + 1]
            if _is_action(left):
                other = right
            elif _is_action(right):
                other = left
            else:
                continue
            if isinstance(op, ast.Eq) and _is_text(other):
                found.add(other.value)
                continue
            if isinstance(op, ast.In) and other is right:
                if isinstance(other, (ast.Name, ast.Attribute)):
                    name = other.id if isinstance(other, ast.Name) else other.attr
                    group = getattr(web, name, None)
                    if isinstance(group, tuple) and all(isinstance(item, str) for item in group):
                        found.update(group)
                    continue
                if (isinstance(other, (ast.Tuple, ast.List, ast.Set)) and other.elts and
                        all(_is_text(item) for item in other.elts)):
                    found.update(item.value for item in other.elts)
                    continue
            if any(_is_text(item) for item in ast.walk(other)):
                raise AssertionError("unclassified action comparison at line %d"
                                     % node.lineno)
    return found


class SelectFixture(StakeoutHttpFixture):
    """The stakeout HTTP fixture with the sample set imported, a fresh
    stakeout session and the factory stakeout settings."""

    def setUp(self):
        super().setUp()
        self.so = stakeout_session.StakeoutSession()
        for patch in (mock.patch.object(stakeout_session, "session", self.so),
                      mock.patch.dict(cfg.CONFIG, {"stakeout_tolerance_m": 0.1,
                                                   "stakeout_fine_radius_m": 5.0,
                                                   "measurement_quality_window_samples": 5})):
            patch.start()
            self.addCleanup(patch.stop)
        status, answer = self.import_()
        self.assertEqual(status, 200, answer)

    def post(self, payload):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return self.api("POST", "/api/stakeout", body)

    def select(self, tid=TID, **fields):
        fields.update(action="select_target", tid=tid)
        return self.post(fields)

    def order(self, part_id=SET_ID + "/1", reversed=True, **fields):
        fields.update(action="set_order", part_id=part_id, reversed=reversed)
        return self.post(fields)

    def track(self, action, **fields):
        fields["action"] = action
        return self.api("POST", TRACKING, json.dumps(fields).encode())

    def selected(self):
        """Select the sample target P2 and check the answer."""
        status, answer = self.select()
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.so.target["tid"], TID)

    def other_project(self, name="Other"):
        """A second, inactive project; returns its id."""
        project_id = self.tracker.create_project(name)["id"]
        self.tracker.select_project(self.pid)
        return project_id

    def session_view(self, project_id=None):
        status, answer = self.overview(project_id)
        self.assertEqual(status, 200, answer)
        return answer["session"]

    def live(self):
        """(target, guidance state) of the live packet (GET /api/stakeout/live)."""
        packet = web.stakeout_live_snapshot()
        return packet["target"], packet["guidance"]["state"]

    @contextlib.contextmanager
    def no_file_io(self):
        """Every file system call and every store read raises AssertionError."""
        def refuse(*args, **kwargs):
            raise AssertionError("file access")
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(builtins, "open", refuse))
            for name in ("stat", "statvfs", "listdir", "ilistdir"):
                if hasattr(os, name):
                    stack.enter_context(mock.patch.object(os, name, refuse))
            for name in ("find_target", "sets", "send_set"):
                stack.enter_context(mock.patch.object(self.store, name, refuse))
            yield

    def rewrite(self, transform):
        """Replace the set file by transform(its bytes); returns the original bytes."""
        data = self.file_bytes(self.path())
        changed = transform(data)
        self.assertEqual(len(changed), len(data))
        self.assertNotEqual(changed, data)
        with _real_open(self.path(), "wb") as target:
            target.write(changed)
        return data


LIVE = "/api/stakeout/live"


OTHER_TID = SET_ID + "/1/1"


class LiveFixture(SelectFixture):
    """SelectFixture with a fresh AppState as web.app, a test tick clock and
    the stakeout session registered as its fix listener."""

    def setUp(self):
        super().setUp()
        # Start at the real tick reading, so the fixture's login stays valid.
        self.now = time_ticks_ms()
        for patch in (mock.patch.object(state.time, "ticks_ms", lambda: self.now),
                      support.patch_module_global("state", "log"),
                      mock.patch.dict(cfg.CONFIG, {"fix_update_interval_ms": 950,
                                                   "fix_stale_after_ms": 3000}),
                      mock.patch.object(tracking.tracker, "enqueue_fix",
                                        return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = state.AppState()
        self.app.stats["gst_output_state"] = "receiving"
        self.app.set_fix_listener(self.so.on_fix)
        patch = mock.patch.object(web, "app", self.app)
        patch.start()
        self.addCleanup(patch.stop)
        self.gga_ms = self.now

    @staticmethod
    def utc(at_ms):
        return "12%04d.00" % (at_ms // 1000 % 10000)

    def pairs(self, count, north_m=0.0):
        """count GGA+GST pairs north_m north of P2, one per second, each GST
        100 ms after its GGA; the clock stops at the last GST."""
        for _ in range(count):
            self.gga_ms += 1000
            self.now = self.gga_ms
            self.app.update_fix(on_p2(north_m, utc=self.utc(self.gga_ms), gst=False))
            self.now = self.gga_ms + 100
            self.assertTrue(self.app.attach_gst(dict(GST_SENTENCE,
                                                     utc=self.utc(self.gga_ms))))

    def snapshot(self, now_ms=None):
        return web.stakeout_live_snapshot(self.now if now_ms is None else now_ms)

    def state_now(self):
        return self.snapshot()["guidance"]["state"]

    def confirm(self, tid=TID, now_ms=None):
        return web._stakeout_confirm_window(tid, self.now if now_ms is None else now_ms)

    def ready(self, north_m=0.0):
        """Select P2 (if not selected) and reach ready with five pairs."""
        if self.so.target is None:
            self.selected()
        self.pairs(5, north_m)
        self.assertEqual(self.state_now(), "ready")


def time_ticks_ms():
    return state.time.ticks_ms()


def high_sequence_package(project_id="project-00000001-0001"):
    """A package with one thinned line of 5000 vertices (three stored) whose
    targets sit at coord_index 0, 2500 and 4999, so their sequences are
    1, 2501 and 5000."""
    coords = [[1000000000, 5100000000, None], [1000100000, 5100100000, None],
              [1000200000, 5100200000, None]]
    rows = [{"part_index": 0, "coord_index": index, "name": "High %d" % (number + 1),
             "lat_e8": 5100000000 + 1000 * number, "lon_e8": 1000000000 + 1000 * number,
             "alt_import": None, "props": {}}
            for number, index in enumerate((0, 2500, 4999))]
    return {"schema": 1, "project_id": project_id,
            "source": {"filename": "high.geojson", "bytes": 0, "features": 1,
                       "skipped": [], "skipped_total": 0},
            "parts": [{"kind": "line", "name": "Long line", "feature_index": 0,
                       "geometry_index": 0, "coords_total": 5000,
                       "coords_thinned": True, "coords_e8": coords}],
            "targets": rows}


__all__ = [
    'FACTORY',
    'KEEP',
    'LIVE',
    'LiveFixture',
    'OTHER_TID',
    'SETTINGS',
    'SET_ID',
    'SelectFixture',
    'TID',
    'TRACKING',
    '_action_literals',
    '_is_action',
    '_is_text',
    'high_sequence_package',
    'time_ticks_ms',
]
