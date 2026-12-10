# SPDX-License-Identifier: AGPL-3.0-only
"""stability contracts, grouped by the production responsibility."""
from support import TempCwdTestCase
import itertools
import os
import unittest
from unittest import mock
from support import cfg, state
import cfg_logging


class _SupervisorIsolation(unittest.TestCase):
    """Saves and restores the shared state that supervisor tests touch."""

    def setUp(self):
        app = state.app
        self._saved = (app._uptime_at, app._uptime_s, app._uptime_rem_ms,
                       list(app.errors),
                       app.stats["task_restarts"], dict(app.heartbeat))
        state.shutdown_event.clear()
        app.stats["task_restarts"] = 0
        app.heartbeat.clear()

    def tearDown(self):
        app = state.app
        (app._uptime_at, app._uptime_s, app._uptime_rem_ms, errors, restarts,
         beats) = self._saved
        app.errors[:] = errors
        app.stats["task_restarts"] = restarts
        app.heartbeat.clear()
        app.heartbeat.update(beats)
        state.shutdown_event.clear()

class FakeServer:
    def __init__(self):
        self.closed = False
        self.waited = False

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.waited = True

class TestErrorLogRotation(TempCwdTestCase):
    """The error log must not complete the flash."""

    def setUp(self):
        super().setUp()
        logger_path = mock.patch.object(cfg._logger, "error_file", os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE)))
        logger_path.start()
        self.addCleanup(logger_path.stop)
        cfg.CONFIG["log_level"] = "DEBUG"
        cfg.errorlog_reset_state()
        # These tests exercise rotation, not the rate limit: every bucket
        # lookup sees one refill interval more, so no line is suppressed.
        clock = mock.patch.object(
            cfg._logger, "clock",
            side_effect=itertools.count(0, cfg_logging.LOG_RATE_REFILL_MS).__next__)
        clock.start()
        self.addCleanup(clock.stop)

    def tearDown(self):
        os.chdir(self.cwd)
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)
        cfg.errorlog_reset_state()

    def used_bytes(self):
        total = 0
        for name in (cfg.ERRORLOG_FILE, cfg.ERRORLOG_FILE + ".1"):
            try:
                total += os.stat(name)[6]
            except OSError:
                pass
        return total

    def test_rotates_and_remains_capped(self):
        for i in range(4000):
            cfg.log("ERROR", "SYS", "Error number %d followed by text" % i)
        self.assertLessEqual(self.used_bytes(), 2 * cfg.ERRORLOG_MAX_BYTES + 4096)
        self.assertTrue(os.path.exists(cfg.ERRORLOG_FILE))
        self.assertTrue(os.path.exists(cfg.ERRORLOG_FILE + ".1"))

    def test_recent_entries_survive(self):
        for i in range(4000):
            cfg.log("ERROR", "SYS", "Error number %d followed by text" % i)
        self.assertIn("3999", cfg.read_error_log())

    def test_only_warning_and_error_land_in_the_log(self):
        cfg.log("DEBUG", "SYS", "debug")
        cfg.log("INFO", "SYS", "info")
        self.assertEqual(self.used_bytes(), 0)
        cfg.log("WARN", "SYS", 'warning')
        self.assertGreater(self.used_bytes(), 0)

    def test_read_returns_oldest_first(self):
        for i in range(4000):
            cfg.log("ERROR", "SYS", "Error number %d followed by text" % i)
        text = cfg.read_error_log()
        first = text.index("Error number")
        # The file .1 is the older one and must be in the front.
        old = int(text[first:].split("Error number ")[1].split(" ")[0])
        new = int(text.rsplit("Error number ", 1)[1].split(" ")[0])
        self.assertLess(old, new)


class TestErrorLogWriteProtection(TempCwdTestCase):
    """It's not the risk, it's the write frequency. A task restart loop would write the same line every two seconds -- 1800 flashes per hour for zero cognition gain.
    """

    def setUp(self):
        super().setUp()
        logger_path = mock.patch.object(cfg._logger, "error_file", os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE)))
        logger_path.start()
        self.addCleanup(logger_path.stop)
        cfg.errorlog_reset_state()

    def tearDown(self):
        os.chdir(self.cwd)
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)
        cfg.errorlog_reset_state()

    def count_write_operations(self, operation):
        import builtins
        real_open = builtins.open
        counters = {"n": 0}

        def counted(*a, **kw):
            if a and os.path.abspath(str(a[0])).startswith(os.path.abspath(cfg.ERRORLOG_FILE)) and "a" in str(kw.get("mode", a[1] if len(a) > 1 else "r")):
                counters["n"] += 1
            return real_open(*a, **kw)

        builtins.open = counted
        try:
            operation()
        finally:
            builtins.open = real_open
        return counters["n"]

    def test_repeats_are_not_written_individually(self):
        def operation():
            for _ in range(500):
                cfg.log("ERROR", "SYS", 'Task gnss gestorben: broken')
        n = self.count_write_operations(operation)
        self.assertLessEqual(n, 3, "500 identical messages -> %d write operations" % n)

    def test_repeats_are_reported_counted(self):
        for _ in range(500):
            cfg.log("ERROR", "SYS", 'Task gnss gestorben: broken')
        cfg.log("ERROR", "SYS", 'different event')
        text = cfg.read_error_log()
        self.assertIn("499", text)
        self.assertIn("repeated", text)

    def test_first_message_is_immediately_in_it(self):
        cfg.log("ERROR", "SYS", "one-time error")
        self.assertIn("one-time error", cfg.read_error_log())

    def test_different_messages_are_all_written(self):
        for i in range(5):
            cfg.log("ERROR", "SYS", "Error %d" % i)
        text = cfg.read_error_log()
        for i in range(5):
            self.assertIn("Error %d" % i, text)

    def test_reading_makes_open_repetitions_visible(self):
        # Otherwise, when you look it up, you don't see that it's rattling.
        for _ in range(100):
            cfg.log("ERROR", "SYS", 'repeated event')
        self.assertIn("99", cfg.read_error_log())

    def test_entry_count_is_cached_and_tracks_appends(self):
        with open(cfg.ERRORLOG_FILE + ".1", "w") as target:
            target.write("old one\nold two\n")
        with open(cfg.ERRORLOG_FILE, "w") as target:
            target.write("current")
        cfg.errorlog_reset_state()
        self.assertEqual(cfg.error_log_entries(), 3)
        cfg.log("ERROR", "SYS", "new entry")
        # An unterminated tail and the append remain one physical API record.
        self.assertEqual(cfg.error_log_entries(), 3)
        self.assertEqual(cfg.error_log_entries(), len(cfg.incremental_error_log()["entries"]))

    def test_repetition_flush_counts_as_one_entry(self):
        cfg.log("ERROR", "SYS", "same")
        cfg.log("ERROR", "SYS", "same")
        cfg.log("ERROR", "SYS", "different")
        self.assertEqual(cfg.error_log_entries(), 3)

    def test_incremental_log_cursor_returns_only_new_entries(self):
        cfg.log("ERROR", "SYS", "first")
        initial = cfg.incremental_error_log(limit=20)
        self.assertTrue(initial["entries"])
        cfg.log("WARN", "WIFI", "second")
        delta = cfg.incremental_error_log(cursor=initial["cursor"], limit=20)
        self.assertEqual([entry["message"] for entry in delta["entries"]],
                         ["second"])
        self.assertIn(":", delta["cursor"])

    def test_boat_brand_is_always_written(self):
        cfg.log_boot("Start A")
        cfg.log_boot("Start B")
        text = cfg.read_error_log()
        self.assertIn("Start A", text)
        self.assertIn("Start B", text)
