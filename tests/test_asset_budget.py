# SPDX-License-Identifier: AGPL-3.0-only
"""M3 wire budgets in bytes; only the integrator may raise them with release justification."""
import gzip
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parent.parent
# E-N3 integrator allocation; rationale: docs/internal/M3_ASSET_BUDGET_REALLOCATION.md.
# The user-approved aggregate first-load limit remains unchanged.
ASSET_LIMITS = {"app.js": 201000, "app.css": 23000, "i18n.js": 64000}
FONT_LIMIT = 40000
FIRST_LOAD_LIMIT = 320000


class TestAssetBudget(unittest.TestCase):
    def test_canonical_gzip_and_first_load_budgets(self):
        total = 0
        for name, limit in ASSET_LIMITS.items():
            with self.subTest(name=name):
                plain = (REPO / name).read_bytes()
                packed = (REPO / (name + ".gz")).read_bytes()
                total += len(packed)
                self.assertEqual(packed, gzip.compress(plain, compresslevel=9, mtime=0))
                self.assertLessEqual(len(packed), limit, name + " exceeds its byte budget")
        fonts = sum(path.stat().st_size for path in (REPO / "fonts").glob("*.woff2"))
        self.assertLessEqual(fonts, FONT_LIMIT)
        self.assertLessEqual(total + fonts, FIRST_LOAD_LIMIT)

    def test_on_demand_catalogue_is_canonical_gzip(self):
        plain = (REPO / "i18n-pl.json").read_bytes()
        packed = (REPO / "i18n-pl.json.gz").read_bytes()
        self.assertEqual(packed, gzip.compress(plain, compresslevel=9, mtime=0))
        self.assertLessEqual(len(packed), ASSET_LIMITS["i18n.js"])


if __name__ == "__main__":
    unittest.main()
