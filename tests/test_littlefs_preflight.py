# SPDX-License-Identifier: AGPL-3.0-only
"""The durability gate must not pass silently without littlefs-python.

The LittleFS power-cut sweeps (project events, frame assignment, compaction,
restore, reactivation) and the read-budget tests skip themselves when
littlefs-python cannot be imported. A full-suite run that should prove data
safety therefore fails here instead. A frontend-only lane that runs under a
plain system Python sets ESP_RTK_LANE=1 and skips this check, but never in
CI (environment variable CI set), whose gate is a durability gate.
"""
import os
import sys
import unittest

import support  # noqa: F401 - MicroPython compatibility


def littlefs_importable():
    try:
        import littlefs  # noqa: F401
    except ImportError:
        return False
    return True


def preflight(environ, importable):
    """None when the run may go on; "skip" for a frontend lane; else the failure text."""
    if importable:
        return None
    lane = environ.get("ESP_RTK_LANE") == "1"
    if lane and not environ.get("CI"):
        return "skip"
    return ("littlefs-python is not importable by %s, so the LittleFS power-cut and "
            "read-budget tests would be skipped. Run the suite with the interpreter of "
            "the development venv (python3 -m pip install -r requirements-dev.txt)%s." % (
                sys.executable,
                "; ESP_RTK_LANE=1 does not apply in CI" if lane else
                ", or set ESP_RTK_LANE=1 for a frontend-only lane outside CI"))


class LittleFsPreflight(unittest.TestCase):
    def test_littlefs_is_importable_for_the_durability_gate(self):
        result = preflight(os.environ, littlefs_importable())
        if result == "skip":
            self.skipTest("ESP_RTK_LANE=1: frontend lane without the LittleFS proofs")
        if result is not None:
            self.fail(result)

    def test_the_lane_opt_out_never_applies_in_ci(self):
        self.assertIsNone(preflight({"CI": "true"}, True))
        self.assertEqual(preflight({"ESP_RTK_LANE": "1"}, False), "skip")
        refused = preflight({"ESP_RTK_LANE": "1", "CI": "true"}, False)
        self.assertIn("does not apply in CI", refused)
        self.assertIn("requirements-dev.txt", preflight({}, False))


if __name__ == "__main__":
    unittest.main()
