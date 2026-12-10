# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise benchmark start-up in fresh interpreters, without an import cache."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


REPO = Path(__file__).resolve().parents[1]
BOOT = r'''
import asyncio
import builtins
import json
import os
import sys
from unittest import mock

from support import main, state
from tracking import Tracker

assert "parallel_benchmark" not in sys.modules, "benchmark imported before startup"
names = ("parallel-benchmark.json", "parallel-benchmark.json.tmp",
         "parallel-benchmark.json.previous")
config = {"kind": "parallel_tracking_benchmark", "schema": 1,
          "enabled": True, "target_points": 10000, "interval_ms": 1000}
if scenario != "absent":
    name = names[1] if scenario == "tmp" else names[2] if scenario == "previous" else names[0]
    if scenario == "disabled":
        config["enabled"] = False
    if scenario == "invalid":
        config["interval_ms"] = 500
    with open(name, "w") as target:
        target.write("{" if scenario == "malformed" else json.dumps(config))

production = Tracker("production")
if scenario == "inventory":
    production.create_project("Synthetic production inventory")
opened = []
real_open, real_stat = builtins.open, os.stat
def observed_open(path, *args, **kwargs):
    if str(path) in names:
        opened.append(str(path))
    return real_open(path, *args, **kwargs)
def observed_stat(path, *args, **kwargs):
    if scenario == "stat_io_error" and str(path) == names[0]:
        raise OSError(5, "synthetic stat error")
    return real_stat(path, *args, **kwargs)
workers = []
async def supervise(name, worker):
    workers.append(name)

with mock.patch.object(main, "tracker", production), \
        mock.patch.object(production, "run_worker", mock.AsyncMock()), \
        mock.patch.object(main, "supervise", supervise), \
        mock.patch.object(main, "log"), \
        mock.patch.object(builtins, "open", observed_open), \
        mock.patch.object(os, "stat", observed_stat), \
        mock.patch.object(os, "statvfs", return_value=(
            4096, 4096, 1000000, 900000, 900000, 0, 0, 0, 0, 255)):
    asyncio.run(main.tracking_startup_task())

assert state.app.stats["tracking_startup"]["state"] == "ready"
if scenario == "absent":
    assert "parallel_benchmark" not in sys.modules
    assert opened == [], opened
else:
    assert "parallel_benchmark" in sys.modules
    assert opened, "existing loader was bypassed"
    expected = {"invalid": "invalid_config", "inventory": "refused_real_inventory"}
    if scenario in expected:
        assert state.app.stats["parallel_benchmark_state"] == expected[scenario]
    elif scenario not in ("malformed", "disabled"):
        assert workers == ["parallel_tracking", "parallel_benchmark"], workers
        assert state._instances["parallel_tracker"].active_line_id
        assert state.app.stats["parallel_benchmark_state"] == "starting"
    else:
        assert "parallel_benchmark_state" not in state.app.stats
    if scenario in ("tmp", "previous"):
        assert os.path.isfile(names[0])
        assert not os.path.exists(name)
production.point_store.close()
if "parallel_tracker" in state._instances:
    state._instances["parallel_tracker"].point_store.close()
'''


class ParallelBenchmarkLazyTests(unittest.TestCase):
    def run_boot(self, scenario):
        env = dict(os.environ)
        env["ESP_RTK_NO_DEVICE"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = os.pathsep.join((str(REPO / "tests"), str(REPO)))
        with tempfile.TemporaryDirectory(prefix="esp-rtk-lazy-benchmark-") as directory:
            result = subprocess.run(
                [sys.executable, "-c", "scenario = %r\n" % scenario + textwrap.dedent(BOOT)],
                cwd=directory, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_normal_startup_does_not_import_or_open_benchmark(self):
        self.run_boot("absent")

    def test_valid_configuration_starts_both_benchmark_tasks(self):
        self.run_boot("valid")

    def test_temporary_configuration_is_promoted(self):
        self.run_boot("tmp")

    def test_previous_configuration_is_promoted(self):
        self.run_boot("previous")

    def test_invalid_content_keeps_diagnostic(self):
        self.run_boot("invalid")

    def test_malformed_json_keeps_existing_silent_skip(self):
        self.run_boot("malformed")

    def test_disabled_configuration_does_not_start_workers(self):
        self.run_boot("disabled")

    def test_real_inventory_is_still_refused(self):
        self.run_boot("inventory")

    def test_stat_io_error_defers_to_existing_loader(self):
        self.run_boot("stat_io_error")


if __name__ == "__main__":
    unittest.main()
