# SPDX-License-Identifier: AGPL-3.0-only
"""Three-tier logging: RAM, RTC memory, and flash. The RTC memory of the ESP32 survives every reset except power failure - measured on the device versus a hard reset - and costs no flash wear, so it records the full history, while the flash only starters and errors go.
"""
from support import TempCwdTestCase
from host_fakes import temporary_directory
import os
import sys
import unittest
from unittest import mock

from support import cfg


class TestFlightRecorder(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        logger_path = mock.patch.object(cfg._logger, "error_file", os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE)))
        logger_path.start()
        self.addCleanup(logger_path.stop)
        sys.modules["machine"].RTC().memory(b"")
        cfg.flight_recorder_reset()
        cfg.errorlog_reset_state()

    def tearDown(self):
        os.chdir(self.cwd)
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)

    def test_each_message_lands_in_rtc_memory(self):
        cfg.log("INFO", "WIFI", "STA connected: 192.0.2.5")
        cfg.log("INFO", "NTRIP", "Stream connected")
        text = cfg.read_flight_recorder()
        self.assertIn("STA connected", text)
        self.assertIn("Stream connected", text)

    def test_info_does_not_go_to_flash(self):
        """Exactly the point: in the RTC memory you can afford detail."""
        cfg.log("INFO", "WIFI", "STA connected: 192.0.2.5")
        self.assertIn("STA connected", cfg.read_flight_recorder())
        self.assertNotIn("STA connected", cfg.read_error_log())

    def test_errors_are_written_to_both_stores(self):
        cfg.log("ERROR", "NTRIP", "401 Unauthorized")
        self.assertIn("401", cfg.read_flight_recorder())
        self.assertIn("401", cfg.read_error_log())

    def test_remains_under_the_rtc_boundary(self):
        for i in range(500):
            cfg.log("INFO", "SYS", "Event %d followed by text" % i)
        self.assertLessEqual(len(cfg.read_flight_recorder()), cfg.RTC_LOG_MAX_BYTES)

    def test_recent_events_survive(self):
        for i in range(500):
            cfg.log("INFO", "SYS", "Ereignis %d" % i)
        text = cfg.read_flight_recorder()
        self.assertIn("Ereignis 499", text)
        self.assertNotIn("Ereignis 0 ", text)

    def test_filtered_messages_do_not_come_in(self):
        cfg.CONFIG["log_level"] = "ERROR"
        cfg.log("INFO", "SYS", 'unimportant')
        self.assertNotIn('unimportant', cfg.read_flight_recorder())

    def test_silent_tags_don_t_come_in(self):
        cfg.CONFIG["log_mute"] = "GC"
        cfg.log("DEBUG", "GC", 'Free RAM')
        self.assertNotIn('Free RAM', cfg.read_flight_recorder())


class TestPreviousSession(TempCwdTestCase):
    """After a crash you want to see what happened BEFORE."""

    def setUp(self):
        super().setUp()
        logger_path = mock.patch.object(cfg._logger, "error_file", os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE)))
        logger_path.start()
        self.addCleanup(logger_path.stop)
        sys.modules["machine"].RTC().memory(b"")
        cfg.flight_recorder_reset()
        cfg.errorlog_reset_state()

    def tearDown(self):
        os.chdir(self.cwd)

    def test_it_will_be_taken_over_at_the_start(self):
        cfg.log("INFO", "GNSS", "Fix: RTK_FIXED")
        cfg.log("ERROR", "SYS", "Task gnss has no heartbeat")
        # Simulate restart: same RTC contents, new session
        cfg.flight_recorder_adopt()
        self.assertIn("RTK_FIXED", cfg.previous_flight_recorder())
        self.assertIn("has no heartbeat", cfg.previous_flight_recorder())

    def test_new_session_starts_empty(self):
        cfg.log("INFO", "SYS", "old session")
        cfg.flight_recorder_adopt()
        self.assertNotIn("old session", cfg.read_flight_recorder())

    def test_without_prior_history_it_is_empty(self):
        cfg.flight_recorder_adopt()
        self.assertEqual(cfg.previous_flight_recorder(), "")

    def test_save_writes_history_to_flash(self):
        """If the reset looked like a crash, the course should also survive a later power failure."""
        cfg.log("INFO", "GNSS", "Fix: RTK_FIXED")
        cfg.flight_recorder_adopt()
        cfg.save_flight_recorder()
        self.assertIn("RTK_FIXED", cfg.read_error_log())

    def test_securing_without_prior_history_does_not_write_anything(self):
        cfg.flight_recorder_adopt()
        cfg.save_flight_recorder()
        self.assertEqual(cfg.read_error_log(), "")

    def test_safeguarding_only_works_once(self):
        cfg.log("INFO", "SYS", "einmalig")
        cfg.flight_recorder_adopt()
        cfg.save_flight_recorder()
        cfg.save_flight_recorder()
        self.assertEqual(cfg.read_error_log().count("einmalig"), 1)


class TestWithoutRtc(unittest.TestCase):
    """On firmware without RTC memory, nothing must break."""

    def test_logging_still_works(self):
        echt = sys.modules["machine"].RTC
        sys.modules["machine"].RTC = None
        try:
            cfg.flight_recorder_reset()
            cfg.log("ERROR", "SYS", 'still works')
            self.assertEqual(cfg.read_flight_recorder(), "")
        finally:
            sys.modules["machine"].RTC = echt
            cfg.flight_recorder_reset()


if __name__ == "__main__":
    unittest.main()


class TestHistorySurvivesToolSessions(unittest.TestCase):
    """Each mpexec session takes over the RTC content and then writes the first log line of its own -- which wrote over the history -- and two queries in a row eliminated hours of history."""

    def setUp(self):
        self.tmp = temporary_directory(self, prefix="esp-rtk-fs3-")
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        logger_path = mock.patch.object(cfg._logger, "error_file", os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE)))
        logger_path.start()
        self.addCleanup(logger_path.stop)
        sys.modules["machine"].RTC().memory(b"")
        cfg.flight_recorder_reset()
        cfg.errorlog_reset_state()

    def tearDown(self):
        os.chdir(self.cwd)

    def session(self, lines):
        """Resumes a restart with subsequent log lines."""
        cfg.flight_recorder_adopt()
        for z in lines:
            cfg.log("INFO", "SYS", z)

    def test_short_session_does_not_delete_the_history(self):
        self.session(["long session A", "long session B", "long session C"])
        self.session(["Tool: configuration loaded"])
        # After the short session, the old course must still be in the RTC.
        raw = sys.modules["machine"].RTC().memory().decode()
        self.assertIn("long session A", raw)
        self.assertIn("Tool", raw)

    def test_two_consecutive_queries(self):
        self.session(["wichtig"])
        self.session(["Abfrage 1"])
        self.session(["Abfrage 2"])
        self.assertIn("wichtig", sys.modules["machine"].RTC().memory().decode())

    def test_ongoing_session_remains_distinguishable(self):
        self.session(["old"])
        self.session(["new"])
        self.assertIn("new", cfg.read_flight_recorder())
        self.assertNotIn("old", cfg.read_flight_recorder())

    def test_previous_history_continues_to_be_retrievable(self):
        self.session(["before"])
        self.session(["now"])
        self.assertIn("before", cfg.previous_flight_recorder())

    def test_old_history_is_evicted_when_space_is_low(self):
        self.session(["ganz old"])
        self.session(["x" * 200 for _ in range(30)])
        raw = sys.modules["machine"].RTC().memory().decode()
        self.assertLessEqual(len(raw), cfg.RTC_LOG_MAX_BYTES)
        self.assertNotIn("ganz old", raw)


class FixedRtc:
    """RTC.memory() as on the ESP32: refuses more than 2048 bytes, counts writes."""

    def __init__(self, data=b""):
        self.data, self.writes = bytes(data), 0

    def memory(self, data=None):
        if data is None:
            return self.data
        if len(data) > 2048:
            raise ValueError("buffer too long")
        self.data = bytes(data)
        self.writes += 1


class RefusingRtc(FixedRtc):
    """FixedRtc that counts refused writes instead of raising them past the logger."""

    def __init__(self, data=b""):
        super().__init__(data)
        self.refused = 0

    def memory(self, data=None):
        if data is not None and len(data) > 2048:
            self.refused += 1
        return super().memory(data)


def _slot(flag, streak, op, errno):
    return b"FSTRIP%d%02x%02x%04x\n" % (flag, streak, op, errno)


class StorageResetSlotTests(unittest.TestCase):
    """#138 batch 2a: a 16-byte storage-reset slot heads the RTC memory, and the
    mirror never exceeds the 2 048 bytes RTC.memory() accepts (§3.2)."""

    def setUp(self):
        import cfg_logging
        self.mod = cfg_logging
        self.tmp = temporary_directory(self, prefix="esp-rtk-slot-")
        for name in ("STREAK", "PREVIOUS_TRIP", "_LOGGER", "_RESET"):
            value = getattr(cfg_logging, name)
            self.addCleanup(value.__setitem__, slice(None), list(value))
        self.logger = cfg_logging.Logger({"log_level": "INFO", "log_mute": ""}, cfg.SEVERITIES,
                                         error_file=os.path.join(self.tmp, "errors.log"),
                                         clock=lambda: 0)
        printing = mock.patch("builtins.print")
        printing.start(); self.addCleanup(printing.stop)

    def boot(self, data):
        """A logger adopting RTC memory holding data; returns the fake RTC."""
        rtc = FixedRtc(data)
        self.logger.rtc = rtc
        self.logger.adopt()
        return rtc

    def test_parse_slot_accepts_only_the_exact_layout(self):
        parse = self.mod.parse_slot
        self.assertEqual(self.mod._SLOT_BLANK, b"FSTRIP000000000\n")
        self.assertEqual((self.mod.SLOT_LEN, self.mod.RTC_LIMIT), (16, 2048))
        self.assertEqual(parse(b"FSTRIP000000000\n"), (0, 0, 0, 0))
        self.assertEqual(parse(_slot(1, 3, 1, 28)), (1, 3, 1, 28))
        self.assertEqual(parse(bytearray(_slot(1, 255, 6, 0xffff)) + b"history"),
                         (1, 255, 6, 0xffff))
        for raw in (b"", b"FSTRIP000000000", b"FSTRAP000000000\n", b"fstrip000000000\n",
                    b"FSTRIP200000000\n", b"FSTRIP/00000000\n", b"FSTRIP00000000A\n",
                    b"FSTRIP0000g0000\n", b"FSTRIP000000000\r", b"FSTRIP0000000000",
                    b"FSTRIP0 0000000\n", b"[    1.0] INFO  SYS   rc17 history line"):
            with self.subTest(raw=raw):
                self.assertIsNone(parse(raw))

    def test_rc17_history_migrates_into_previous_raw_and_display(self):
        raw = b"[    1.0] INFO  SYS   first line of rc17\n[    2.0] WARN  GNSS  second"
        rtc = self.boot(raw)
        self.assertEqual(self.logger.previous_raw, raw)
        self.assertEqual(self.logger.previous, raw.decode())
        self.assertEqual(self.logger.lines, raw.decode().split("\n") + ["----- Restart -----"])
        self.assertEqual(self.logger.start, 3)
        self.assertEqual(rtc.data, b"FSTRIP000000000\n" + raw + b"\n----- Restart -----")
        self.assertEqual(bytes(self.logger._rtc), rtc.data)
        self.assertEqual((self.mod.STREAK[0], self.mod.PREVIOUS_TRIP[0]), (0, None))
        # The display form comes from fsutil.decode_lossy, never decode(..., "ignore").
        from source_checks import called_names, source_tree
        tree = source_tree(self.mod.Logger.adopt)
        self.assertIn("decode_lossy", called_names(tree))
        self.assertNotIn("ignore", ast_strings(tree))
        # The next boot finds the slot and the history behind it, unchanged.
        self.logger.adopt()
        self.assertEqual(self.logger.previous_raw, raw + b"\n----- Restart -----")

    def test_non_utf8_corrupt_slot_keeps_its_raw_bytes(self):
        import fsutil
        raw = b"FSTRIP1z\xff\xfe\xc3[ 1.0] INFO x \xe2\x82"
        rtc = self.boot(raw)
        self.assertEqual(self.logger.previous_raw, raw)
        self.assertEqual(self.logger.previous, fsutil.decode_lossy(raw))
        self.assertEqual(rtc.data, b"FSTRIP000000000\n" + raw + b"\n----- Restart -----")
        self.assertEqual((self.mod.STREAK[0], self.mod.PREVIOUS_TRIP[0]), (0, None))

    def test_upgrade_history_of_2040_bytes_bounds_the_mirror_to_2048(self):
        legacy = ((b"[    1.0] INFO  SYS   " + b"h" * 60 + b"\n") * 30)[:2040]
        self.assertEqual(len(legacy), 2040)
        rtc = self.boot(legacy)
        expected = (legacy + b"\n----- Restart -----")[-2032:]
        self.assertEqual(len(self.logger._rtc), 2048)
        self.assertEqual(rtc.data, b"FSTRIP000000000\n" + expected)
        # Display and raw copies keep everything RTC memory held at boot.
        self.assertEqual(self.logger.previous_raw, legacy)
        self.assertEqual(self.logger.previous, legacy.decode())
        self.logger.save_previous()
        with open(self.logger.error_file) as source:
            self.assertIn(legacy.decode().split("\n")[0], source.read())
        # Later lines keep the mirror within the limit and every write accepted.
        for index in range(40):
            self.logger.append("[%9.1f] INFO  SYS   after %d %s" % (index, index, "a" * 70))
            self.assertLessEqual(len(self.logger._rtc), 2048)
            self.assertEqual(rtc.data, bytes(self.logger._rtc))
            self.assertEqual(rtc.data[:16], b"FSTRIP000000000\n")

    def test_oversized_single_line_keeps_the_mirror_within_2048(self):
        rtc = self.boot(b"")
        writes = rtc.writes
        self.logger.append("L" * 2040)
        self.assertEqual(rtc.writes, writes + 1)
        self.assertEqual(rtc.data, b"FSTRIP000000000\n" + b"L" * 2032)
        self.assertEqual(bytes(self.logger._rtc), rtc.data)
        rtc = self.boot(b"[    1.0] INFO  SYS   short history")
        self.logger.append("M" * 2040)
        self.assertEqual(len(rtc.data), 2048)
        self.assertEqual(rtc.data, b"FSTRIP000000000\n" + b"M" * 2032)
        self.logger.append("tail")
        self.assertLessEqual(len(rtc.data), 2048)
        self.assertTrue(rtc.data.startswith(b"FSTRIP000000000\n"))
        self.assertTrue(rtc.data.endswith(b"\ntail"))

    def test_adopt_writes_flag_zero_at_once(self):
        history = b"[    1.0] ERROR TRACK before the trip"
        rtc = self.boot(_slot(1, 3, 1, 28) + history)
        self.assertEqual(rtc.writes, 1)
        self.assertEqual(rtc.data[:16], b"FSTRIP000000000\n")
        self.assertEqual(self.logger.previous_raw, history)
        self.assertEqual(self.mod.STREAK[0], 3)
        self.assertEqual(self.mod.PREVIOUS_TRIP[0], (1, 28, 3))
        # A boot without a trip leaves streak 0 and no record for the next one.
        self.logger.adopt()
        self.assertEqual((self.mod.STREAK[0], self.mod.PREVIOUS_TRIP[0]), (0, None))
        # A valid slot with flag 0 carries no record either.
        self.boot(_slot(0, 4, 2, 5) + history)
        self.assertEqual((self.mod.STREAK[0], self.mod.PREVIOUS_TRIP[0]), (0, None))

    def test_slot_survives_append_trim_start_new_and_clear(self):
        rtc = self.boot(b"[    1.0] INFO  SYS   old")
        self.logger._rtc[7:9] = b"07"          # a slot value the mirror must carry
        slot = bytes(self.logger._rtc[:16])
        for index in range(200):
            self.logger.append("[%9.1f] INFO  SYS   line %d %s" % (index, index, "q" * 40))
            self.assertEqual(rtc.data[:16], slot)
            self.assertLessEqual(len(rtc.data) - 16, 1900)
        self.assertTrue(rtc.data.endswith(b"line 199 " + b"q" * 40))
        self.logger.start_new()
        self.assertEqual(bytes(self.logger._rtc), slot)
        self.logger.append("after start_new")
        self.assertEqual(rtc.data, slot + b"after start_new")
        self.logger.clear_rtc()
        self.assertEqual(rtc.data, slot)
        self.assertEqual(bytes(self.logger._rtc), slot)
        self.logger.append("x")
        self.assertEqual(rtc.data, slot + b"x")
        # An empty mirror (no RTC at boot) starts over with a blank slot.
        self.logger._rtc = bytearray()
        self.logger.start_new()
        self.assertEqual(bytes(self.logger._rtc), b"FSTRIP000000000\n")
        self.logger._rtc = bytearray()
        self.logger.clear_rtc()
        self.assertEqual(rtc.data, b"FSTRIP000000000\n")

    def test_storage_trip_resets_without_logger_rtc_or_slot(self):
        import gc
        resets = []
        self.mod._RESET[0] = lambda: resets.append(1)
        self.addCleanup(gc.enable)
        # No logger at all.
        self.mod._LOGGER[0] = None
        with self.assertRaises(AttributeError):
            self.mod.storage_trip(1, 28)
        self.assertEqual(len(resets), 1)
        # A logger without RTC: the slot is written into the mirror, then reset.
        self.logger.rtc = None
        self.logger._rtc = bytearray(b"FSTRIP000000000\n")
        self.mod._LOGGER[0] = self.logger
        with self.assertRaises(AttributeError):
            self.mod.storage_trip(1, 28)
        self.assertEqual(len(resets), 2)
        # A logger whose mirror has no slot (an empty bytearray).
        self.logger.rtc = FixedRtc()
        self.logger._rtc = bytearray()
        with self.assertRaises(IndexError):
            self.mod.storage_trip(1, 28)
        self.assertEqual((len(resets), self.logger.rtc.writes), (3, 0))
        # A complete logger: the slot is written in place, then reset.
        gc.enable()
        rtc = self.boot(b"history")
        self.mod.STREAK[0] = 4
        self.mod.storage_trip(6, 0x1234)
        self.assertEqual(len(resets), 4)
        self.assertFalse(gc.isenabled())       # the device never returns from the reset
        gc.enable()
        self.assertEqual(rtc.data[:16], _slot(1, 5, 6, 0x1234))
        self.assertEqual(rtc.data[16:], b"history\n----- Restart -----")

    def test_storage_trip_source_reads_no_rtc_and_formats_nothing(self):
        import ast
        tree = source_tree(self.mod.storage_trip)
        names = called_names(tree)
        self.assertNotIn("bytes", names)
        self.assertNotIn("bytearray", names)
        formatting = [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) or
                      (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod)) or
                      (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                       and node.func.attr in ("format", "encode", "decode", "join"))]
        self.assertEqual(formatting, [])
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "memory"]
        self.assertEqual([len(call.args) for call in calls], [1])   # one write, no read
        handler = [node for node in ast.walk(tree) if isinstance(node, ast.Try)][0]
        self.assertEqual(ast.unparse(handler.finalbody[0]), "_RESET[0]()")

    def test_every_mirror_assignment_ends_within_the_rtc_limit(self):
        """Each assignment to Logger._rtc is empty, the slot alone, or a value bounded
        before it is published; the mirror grows in place only within the limit (§9,
        fix round 1, finding 2)."""
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(self.mod.Logger))
        allowed = {"bytearray()", "bytearray(self._rtc[:SLOT_LEN] or _SLOT_BLANK)"}
        checked = 0
        for function in [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]:
            locals_ = {}
            for node in ast.walk(function):
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                    locals_.setdefault(node.targets[0].id, []).append(ast.unparse(node.value))
            for node in ast.walk(function):
                if not (isinstance(node, ast.Assign) and
                        any(ast.unparse(target) == "self._rtc" for target in node.targets)):
                    continue
                value = ast.unparse(node.value)
                with self.subTest(function=function.name, value=value):
                    checked += 1
                    if isinstance(node.value, ast.Name):
                        # A local published only after it was bounded.
                        self.assertTrue(locals_[value])
                        self.assertTrue(all(item.startswith("_bounded(")
                                            for item in locals_[value]), locals_[value])
                    else:
                        self.assertTrue(value in allowed or value.startswith("_bounded("),
                                        value)
        self.assertGreaterEqual(checked, 5)
        # In-place growth of the published mirror only under a test of RTC_LIMIT.
        append = ast.parse(inspect.getsource(self.mod.Logger.append).strip())
        extends = [node for node in ast.walk(append) if isinstance(node, ast.Call)
                   and ast.unparse(node.func) == "self._rtc.extend"]
        guards = [node for node in ast.walk(append) if isinstance(node, ast.If)
                  and "RTC_LIMIT" in ast.unparse(node.test)]
        self.assertEqual(len(extends), 1)
        self.assertTrue(any(extends[0] in list(ast.walk(guard)) for guard in guards))

    def recording_logger(self):
        """A logger that records the length of every value published as _rtc."""
        mod, published = self.mod, []

        class Recording(mod.Logger):
            def __setattr__(self, name, value):
                if name == "_rtc":
                    published.append(len(value))
                object.__setattr__(self, name, value)
        logger = Recording({"log_level": "INFO", "log_mute": ""}, cfg.SEVERITIES,
                           error_file=os.path.join(self.tmp, "recording.log"),
                           clock=lambda: 0)
        return logger, published

    def test_every_published_mirror_is_within_the_rtc_limit(self):
        """No intermediate value above 2 048 bytes is ever published (2 056 was, §9)."""
        for history in (b"", b"[    1.0] INFO  SYS   short history",
                        ((b"[    1.0] INFO  SYS   " + b"h" * 60 + b"\n") * 30)[:2040]):
            with self.subTest(history=len(history)):
                logger, published = self.recording_logger()
                rtc = RefusingRtc(history)
                logger.rtc = rtc
                logger.adopt()
                lengths = []
                for line in ["L" * 2040, "tail", "M" * 2100] + \
                        ["[%9.1f] INFO  SYS   line %d %s" % (i, i, "q" * (i % 90)) for i in range(120)]:
                    logger.append(line)
                    lengths.append(len(logger._rtc))
                self.assertLessEqual(max(published), 2048, published)
                self.assertLessEqual(max(lengths), 2048)
                self.assertEqual((rtc.refused, len(rtc.data) <= 2048), (0, True))
                self.assertTrue(rtc.data.startswith(b"FSTRIP000000000\n"))
                self.assertTrue(rtc.data.endswith(b"q" * (119 % 90)))

    def failing_appends(self):
        """(label, logger prepared to fail inside append(), line) for each failure point."""
        mod = self.mod

        class FailingList(list):
            def append(self, item):
                raise MemoryError("lines.append")

        class FailingText(str):
            def encode(self, *args):
                raise MemoryError("trim encode")
        cases = []
        for history in (b"", b"[    1.0] INFO  SYS   short history"):
            # after the extension: the list append fails (in-place and replacement paths)
            for line in ("short line", "L" * 2040):
                logger, _published = self.recording_logger()
                logger.rtc = RefusingRtc(history); logger.adopt()
                logger.lines = FailingList(logger.lines)
                cases.append(("lines.append %d/%d" % (len(history), len(line)), logger, line,
                              None))
            # before the trim completes: a kept line cannot be measured
            logger, _published = self.recording_logger()
            logger.rtc = RefusingRtc(history); logger.adopt()
            for index in range(30):
                logger.append("[%9.1f] INFO  SYS   %s" % (index, "p" * 40))
            logger.lines[0] = FailingText(logger.lines[0])
            cases.append(("trim %d" % len(history), logger, "x" * 600, None))
            # during the bounding
            logger, _published = self.recording_logger()
            logger.rtc = RefusingRtc(history); logger.adopt()
            cases.append(("bounding %d" % len(history), logger, "B" * 2040,
                          mock.patch.object(mod, "_bounded",
                                            side_effect=MemoryError("bounded"))))
        return cases

    def test_a_failed_append_leaves_a_bounded_mirror_the_trip_can_write(self):
        import gc
        resets = []
        self.mod._RESET[0] = lambda: resets.append(1)
        self.addCleanup(gc.enable)
        for label, logger, line, patch in self.failing_appends():
            with self.subTest(label=label):
                before = bytes(logger._rtc)
                if patch is not None: patch.start()
                try:
                    with self.assertRaises(MemoryError):
                        logger.append(line)
                finally:
                    if patch is not None: patch.stop()
                self.assertLessEqual(len(logger._rtc), 2048)
                self.assertIsInstance(logger._rtc, bytearray)
                self.assertEqual(bytes(logger._rtc[:16]), b"FSTRIP000000000\n")
                self.assertTrue(len(logger._rtc) <= len(before) + 1 + len(line))
                # The storage trip still writes its slot.
                self.mod._LOGGER[0] = logger
                self.mod.STREAK[0] = 2
                count = len(resets)
                self.mod.storage_trip(1, 28)
                gc.enable()
                self.assertEqual(len(resets), count + 1)
                self.assertEqual(logger.rtc.refused, 0)
                self.assertEqual(logger.rtc.data[:16], _slot(1, 3, 1, 28))

    def test_cfg_storage_trip_is_the_logging_function_itself(self):
        self.assertIs(cfg.storage_trip, self.mod.storage_trip)
        self.mod.STREAK[0], self.mod.PREVIOUS_TRIP[0] = 2, (4, 28, 2)
        self.assertEqual((cfg.storage_reset_streak(), cfg.storage_reset_previous()),
                         (2, (4, 28, 2)))
        # The production logger registers itself for the trip.
        cfg.flight_recorder_reset()
        self.assertIs(self.mod._LOGGER[0], cfg._logger)


def ast_strings(tree):
    import ast
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def called_names(tree):
    from source_checks import called_names as names
    return names(tree)


def source_tree(function):
    from source_checks import source_tree as tree
    return tree(function)


class NativeStorageResetSlotTests(unittest.TestCase):
    """The slot under MicroPython 1.28: the real cfg logger on the driver's fake RTC,
    each boot a fresh interpreter that adopts what the previous boot left (§3.2)."""

    def boots(self, actions, initial=b""):
        import base64
        import json
        from maintenance_fixtures import native_store
        rtc, results = initial, []
        for action in actions:
            job = os.path.join(self.tmp, "job.json")
            with open(job, "w") as target:
                json.dump(dict(action, rtc=base64.b64encode(rtc).decode()), target)
            result = native_store("fence_boot", job)
            rtc = base64.b64decode(result["rtc"])
            result["rtc_bytes"] = rtc
            results.append(result)
        return results

    def setUp(self):
        self.tmp = temporary_directory(self, prefix="esp-rtk-native-slot-")

    def test_storage_trip_writes_slot_without_allocation_under_heap_lock(self):
        first, = self.boots([{"action": "trip", "op": 4, "errno": 28}],
                            initial=b"[    1.0] INFO  SYS   rc17 history")
        self.assertEqual(first["trip"], {"resets": 1, "heap_locked": 1, "gc_enabled": 0,
                                         "outcome": "SimulatedReset", "rtc_writes": 1})
        self.assertEqual(first["rtc_bytes"][:16], _slot(1, 1, 4, 28))
        self.assertEqual(first["rtc_bytes"][16:],
                         b"[    1.0] INFO  SYS   rc17 history\n----- Restart -----"
                         + first["logged"].encode())

    def test_streak_rises_over_fresh_logger_boots_and_resets_after_a_clean_boot(self):
        trip = {"action": "trip", "op": 1, "errno": 28}
        results = self.boots([trip] * 6 + [{"action": "clean"}, {"action": "clean"}])
        self.assertEqual([result["streak"] for result in results], [0, 1, 2, 3, 4, 5, 6, 0])
        self.assertEqual([result["previous_trip"] for result in results],
                         [None] + [[1, 28, n] for n in range(1, 7)] + [None])
        # Each fresh boot writes flag 0 at once; a trip writes flag 1 with the next streak.
        for index, result in enumerate(results[:6]):
            self.assertEqual(result["slot_after_adopt"], [0, 0, 0, 0])
            self.assertEqual(result["trip"]["resets"], 1)
            self.assertEqual(result["slot_at_end"], [1, index + 1, 1, 28])
        self.assertEqual(results[6]["slot_at_end"], [0, 0, 0, 0])
        for result in results:
            self.assertLessEqual(result["mirror_len"], 2048)

    def test_a_failed_append_after_a_long_line_keeps_the_slot_writable(self):
        """Fix round 1, finding 2 (the reviewer's probe): MemoryError at the line list
        after a 2 040-byte append left a 2 056-byte mirror the trip could not write."""
        boot, = self.boots([{"action": "append_fail", "size": 2040, "op": 1, "errno": 28}],
                           initial=_slot(1, 2, 1, 28) + b"[    1.0] INFO  SYS   before")
        self.assertEqual(boot["streak"], 2)
        self.assertEqual(boot["append"], "MemoryError")
        self.assertLessEqual(boot["mirror_after_failure"], 2048)
        self.assertEqual(boot["trip"], {"resets": 1, "outcome": "SimulatedReset", "refused": 0})
        self.assertEqual(boot["slot_at_end"], [1, 3, 1, 28])
        self.assertEqual(boot["rtc_writes"][1], 0)

    def test_three_trips_after_a_long_legacy_history_advance_the_streak(self):
        legacy = ((b"[    1.0] INFO  SYS   " + b"h" * 60 + b"\n") * 30)[:2040]
        trip = {"action": "trip", "op": 1, "errno": 28}
        results = self.boots([trip, trip, trip, {"action": "clean"}], initial=legacy)
        self.assertEqual([result["streak"] for result in results], [0, 1, 2, 3])
        self.assertEqual(results[0]["previous_raw_len"], 2040)
        # The boot's first write (adopt: slot + 2 032 history bytes) is the largest one,
        # 2 048 bytes, and no write of any boot is refused.
        self.assertEqual(results[0]["rtc_writes"][1:], [0, 2048])
        for result in results:
            self.assertEqual(result["rtc_writes"][1], 0)
        for result in results[:3]:
            self.assertEqual(result["trip"]["outcome"], "SimulatedReset")
            self.assertLessEqual(len(result["rtc_bytes"]), 2048)
        # One 2 040-byte log line: the mirror stays within 2 048 bytes, the slot
        # intact and the RTC write accepted, ending with the line's newest bytes.
        line, = self.boots([{"action": "line", "size": 2040}], initial=results[-1]["rtc_bytes"])
        self.assertLessEqual(line["mirror_len"], 2048)
        self.assertEqual(len(line["rtc_bytes"]), line["mirror_len"])
        self.assertEqual(line["rtc_bytes"][:16], b"FSTRIP000000000\n")
        self.assertTrue(line["rtc_bytes"].endswith(b"L" * 2032))
