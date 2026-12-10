# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic LittleFS roots for storage read-budget tests; no test discovery.

The device keeps the survey store in a crowded root directory (configuration,
logs, recorder slices, stakeout and survey files side by side). LittleFS reads
grow with the number of entries in the directory a call touches, so the
budget tests seed a root of similar size with synthetic files.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import errno
import os
from contextlib import contextmanager

from restore_power_cut_fixtures import close, fix

# Room for the seed files, the survey and its compactions.
SEEDED_BLOCKS = 384
SEED_FILES = 100


def seed_root(volume, count=SEED_FILES):
    """Write count synthetic files into the root: most inline, some a few blocks."""
    for index in range(count):
        size = (5000 + 97 * index) if index % 10 == 0 else (40 + index % 80)
        with volume.open("seed-%03d.dat" % index, "wb") as target:
            target.write(bytes((index + offset) & 0xff for offset in range(size)))


def seeded_tracker(volume, projects=3, lines=6, points=6, seed=True):
    """seed_root, then a tracker on "tracking" with projects, closed lines and assets.

    Every line has its own point segment, so the store names one segment per
    line (an index write stats each of them). The tracker stays open.
    """
    import tracking
    if seed:
        seed_root(volume)
    tracker = tracking.Tracker("tracking")
    for project in range(projects):
        tracker.create_project("Bench %d" % project)
        for line in range(lines):
            tracker.start_line("Bench %d line %d" % (project, line), .2)
            for index in range(points):
                tracker.add_vertex(fix(index, project * lines + line))
            tracker.set_line_state("finish")
        tracker.add_asset("tree", "Bench %d asset" % project, "", fix(100 + project, 9))
    tracker.compact()
    return tracker


def physical(store, listdir, stat):
    """Bytes of the manifest and every segment file the manifest names."""
    total = stat(store.manifest_path)[6] if store.generation else 0
    for number in store.segments:
        total += stat(store._segment_path(number))[6]
    return total


def tracker_physical(tracker, stat=os.stat):
    """Journal segments + index + point store, as status() reported before #41."""
    tracker._sync_journal(close=False); tracker.point_store.sync()
    total = sum(stat(path)[6] for _number, path in tracker._segment_files())
    try: total += stat(tracker.index_path)[6]
    except OSError: pass
    return total + physical(tracker.point_store, None, stat)


def failing_final_stat(path, persistent=False):
    """os.stat failing the third stat of path (manifest check, scan, final size).

    With persistent, every later stat of path fails as well."""
    real, calls = os.stat, []

    def stat(candidate):
        if candidate == path:
            calls.append(candidate)
            if len(calls) == 3 or (persistent and len(calls) > 3):
                raise OSError(errno.EIO, "io", candidate)
        return real(candidate)
    return stat


@contextmanager
def per_op_stats(volume):
    """Collect {name: {count, reads, progs, erases, max_reads}} of the operations inside.

    The dict is filled when the block ends.
    """
    stats, previous = {}, volume.op_log
    volume.op_log = log = []
    try:
        yield stats
    finally:
        volume.op_log = previous
        for name, reads, progs, erases in log:
            entry = stats.setdefault(name, {"count": 0, "reads": 0, "progs": 0,
                                            "erases": 0, "max_reads": 0})
            entry["count"] += 1
            entry["reads"] += reads
            entry["progs"] += progs
            entry["erases"] += erases
            entry["max_reads"] = max(entry["max_reads"], reads)
        if previous is not None:
            previous.extend(log)


__all__ = ["SEEDED_BLOCKS", "SEED_FILES", "close", "per_op_stats", "failing_final_stat", "physical", "seed_root",
           "seeded_tracker", "tracker_physical"]
