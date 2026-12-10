# SPDX-License-Identifier: AGPL-3.0-only
import host_fakes  # noqa: F401 - blocks real serial access in host tests

from device_tracking_benchmark_fixtures import (
    BOUND,
    fake_device_modules,
    real_bindings,
    run_isolated
)

import json
import re
import types
import unittest

import device_tracking_benchmark as benchmark









class TestDeviceTrackingBenchmark(unittest.TestCase):
    def test_generated_program_compiles_and_formats_metrics(self):
        source=benchmark.program(5000,True)
        compile(source,"<device-benchmark>","exec")
        self.assertNotIn("%%d",source)
        self.assertIn("'points':done",source)
        self.assertIn("'append_profile_us':t.append_profile()", source)
        self.assertIn("POINT_SEGMENT_BYTES=128*1024", source)
        self.assertIn("scale-benchmark-v15",source)

    def test_program_sets_tracking_limits_in_every_module(self):
        before = real_bindings()
        source = benchmark.program(2, False, segment_kib=64)
        self.assertIsNone(re.search(r"tracking\.[A-Z_]+\s*=", source))
        mods = fake_device_modules()
        ns = run_isolated(source, mods)
        seen = mods["tracking"].seen
        self.assertEqual(seen[0][0], "new")
        self.assertEqual(seen[1][0], "add")
        for name in BOUND:
            self.assertEqual(seen[0][1][name], (5000, 64 * 1024), name)
            self.assertEqual(seen[1][1][name], (max(10000, 2), 64 * 1024), name)
        self.assertEqual(seen[1][1]["tracking.frames"], (None, None))
        self.assertEqual(seen[1][1]["trackingx"], (5000, 131072))
        self.assertEqual(mods["trackingx"].MAX_FEATURES, 5000)
        self.assertFalse(hasattr(mods["tracking.frames"], "MAX_FEATURES"))
        self.assertEqual(mods["pointstore"].POINT_SEGMENT_BYTES, 64 * 1024)
        self.assertEqual(json.loads(ns["_printed"][-1])["points"], 2)
        self.assertEqual(real_bindings(), before)

    def test_experimental_target_raises_only_benchmark_limit(self):
        before = real_bindings()
        mods = fake_device_modules()
        mods["tracking"].start_features = 19999
        ns = run_isolated(benchmark.program(20000, False), mods)
        add = mods["tracking"].seen[1]
        self.assertEqual(add[0], "add")
        for name in BOUND:
            self.assertEqual(add[1][name][0], 20000, name)
        self.assertEqual(json.loads(ns["_printed"][-1])["points"], 20000)
        self.assertEqual(real_bindings(), before)

    def test_tset_sets_each_bound_module(self):
        before = real_bindings()
        a, b, c, d = (types.ModuleType(n) for n in ("a", "b", "c", "d"))
        for m in (a, b, d):
            m.MAX_FEATURES = 1
        ns = run_isolated(benchmark.TRACKING_SET,
                          {"tracking": a, "tracking.x": b, "tracking.y": c, "trackingx": d})
        ns["_tset"]("MAX_FEATURES", 9)
        self.assertEqual((a.MAX_FEATURES, b.MAX_FEATURES, d.MAX_FEATURES), (9, 9, 1))
        self.assertFalse(hasattr(c, "MAX_FEATURES"))
        self.assertEqual(real_bindings(), before)


if __name__ == "__main__":
    unittest.main()
