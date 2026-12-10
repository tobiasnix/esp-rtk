# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise production live transport against actual backend fixtures and fake time."""
import os
from pathlib import Path
import subprocess
import unittest


class LiveWireFrontendTests(unittest.TestCase):
    def test_protocol_adapter_and_polling_fences(self):
        root = Path(__file__).resolve().parent.parent
        result = subprocess.run(
            ['node', str(root / 'tests/live_wire_frontend.js')], cwd=root,
            env=dict(os.environ), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('live-wire=ok', result.stdout)
