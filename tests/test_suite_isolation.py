# SPDX-License-Identifier: AGPL-3.0-only
"""Host fixtures own their files and restore configuration even after setUp fails."""
import ast
import copy
import os
from pathlib import Path
import unittest

import support
from host_fakes import temporary_directory
from source_checks import repository_files


class TestSuiteIsolation(unittest.TestCase):
    def test_default_log_target_is_absolute_and_outside_the_checkout(self):
        path = Path(support.cfg._logger.error_file)
        self.assertTrue(path.is_absolute())
        self.assertFalse(path.is_relative_to(Path(support.REPO)))
        self.assertEqual(path.name, Path(support.cfg.ERRORLOG_FILE).name)

    def test_failed_setup_restores_cwd_config_logger_and_removes_its_directory(self):
        paths = []
        config = copy.deepcopy(support.cfg.CONFIG)
        logger_path = support.cfg._logger.error_file
        original_cwd = os.getcwd()

        class FailingCase(support.TempCwdTestCase):
            def setUp(self):
                super().setUp()
                paths.append(self.tmp)
                support.cfg.CONFIG["wifi_networks"].append(["synthetic", "fixture"])
                support.cfg._CONFIG_FILE_PROTECTED = True
                support.FakeRTC._memory = b"synthetic RTC"
                support.cfg.log("ERROR", "SYS", "synthetic failure")
                raise RuntimeError("synthetic setup failure")

            def runTest(self):
                raise AssertionError("failed setup must prevent the test body")

        protected = support.cfg._CONFIG_FILE_PROTECTED
        rtc = support.FakeRTC._memory
        result = unittest.TestResult()
        FailingCase().run(result)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(support.cfg.CONFIG, config)
        self.assertEqual(os.getcwd(), original_cwd)
        self.assertEqual(support.cfg._logger.error_file, logger_path)
        self.assertEqual(support.cfg._CONFIG_FILE_PROTECTED, protected)
        self.assertEqual(support.FakeRTC._memory, rtc)
        self.assertTrue(paths)
        self.assertFalse(any(Path(path).exists() for path in paths))

    def test_directory_helper_also_cleans_after_a_failed_setup(self):
        paths = []

        class FailingCase(unittest.TestCase):
            def setUp(self):
                paths.append(temporary_directory(self, prefix="esp-rtk-owned-"))
                raise RuntimeError("synthetic setup failure")

            def runTest(self):
                pass

        FailingCase().run(unittest.TestResult())
        self.assertFalse(any(Path(path).exists() for path in paths))

    def test_test_modules_share_fixtures_without_importing_other_suites(self):
        imports = []
        for name in repository_files(support.REPO):
            if not name.startswith("tests/test_") or not name.endswith(".py"):
                continue
            tree = ast.parse((Path(support.REPO) / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                modules = ([node.module] if isinstance(node, ast.ImportFrom) else
                           [alias.name for alias in node.names] if isinstance(node, ast.Import) else [])
                for module in modules:
                    if module and module.startswith("test_"):
                        imports.append((name, module))
        # This metatest deliberately executes the actual language-gate methods,
        # including source-archive fallback; replacing it with a fake loses coverage.
        self.assertEqual(imports, [("tests/test_repository_sources.py", "test_language_policy")])


if __name__ == "__main__":
    unittest.main()
