# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for restore power cut; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import os
from fakes import FIX

try:
    import littlefs
except ImportError:  # pragma: no cover - optional host dependency
    littlefs = None


SEGMENT_BYTES = 600


FULL = os.environ.get("ESP_RTK_POWER_CUT_FULL") == "1"


def fix(index, lat_step=0):
    return dict(FIX, lon=8 + index * .00002, lon_e8=800000000 + index * 2000,
                lat_e8=5000000000 + lat_step * 1000)


def survey(tracker, name, lines, assets, tail):
    """A project with closed lines, object points and journal-only vertices."""
    tracker.create_project(name)
    for line_index, count in enumerate(lines):
        tracker.start_line("%s line %d" % (name, line_index), .2)
        for index in range(count):
            tracker.add_vertex(fix(index, line_index))
        tracker.set_line_state("finish")
    for index in range(assets):
        tracker.add_asset("tree", "%s asset %d" % (name, index), "", fix(100 + index, 9))
    tracker.compact()
    if tail:
        tracker.start_line("%s open line" % name, .2)
        for index in range(tail):
            tracker.add_vertex(fix(200 + index, 7))


def close(tracker):
    tracker.point_store.close(); tracker._sync_journal(True)


def leftovers(folder):
    return sorted(name for name in os.listdir(folder) if ".restore." in name)


__all__ = [
    'FULL',
    'SEGMENT_BYTES',
    'close',
    'fix',
    'leftovers',
    'littlefs',
    'survey',
]
