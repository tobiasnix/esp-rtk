#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic archive-only import benchmark; no serial or network access."""
import asyncio
import json
import os
import tempfile
import time
from unittest import mock

import support
import tracking
from archive_reactivation_fixtures import point_files, seed
from restore_power_cut_fixtures import close


def main():
    for count in (7, 300):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(tracking.Tracker, "storage_capacity", return_value={"writable": True}), \
                mock.patch.object(tracking.Tracker, "feature_limit", return_value=5000), \
                mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)), \
                support.patch_module_global("tracking", "log"):
            tracker = tracking.Tracker(os.path.join(folder, "survey"))
            metadata, _wanted = seed(tracker, active=4000, archived=count - 1)
            before = point_files(tracker)
            started = time.perf_counter()
            result = asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
            elapsed = time.perf_counter() - started
            after = point_files(tracker)
            assert all(after[name] == raw for name, raw in before.items())
            print(json.dumps({"active_points": 4000, "archive_points": count,
                              "elapsed_seconds": round(elapsed, 6),
                              "unchanged_active_files": len(before),
                              "new_point_files": len(after) - len(before),
                              "legacy_values_skipped": result["legacy_values_skipped"]}))
            close(tracker)


if __name__ == "__main__": main()
