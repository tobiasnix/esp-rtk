# SPDX-License-Identifier: AGPL-3.0-only
"""Rate limit of the persistent log sink: a flood of WARN/ERROR lines from one
source costs a bounded number of flash appends, other sources keep their own
budget, and suppressed lines show up as a count without their text."""
from host_fakes import temporary_directory
import os
import re
import shutil
import time
import unittest
from unittest import mock

from support import cfg, state
from source_checks import called_names, source_tree
import cfg_logging

SUMMARY = r"----- (\d+) more (\w+ \w+) lines suppressed \(rate limit\)"
HOST_EPOCH_OFFSET = 946684800      # host time.time() counts from 1970, the device from 2000
VALID = 1790000000                 # a host time in 2026
INVALID = HOST_EPOCH_OFFSET + 5    # 2000-01-01: the RTC before GNSS or NTP set it
STAMP = re.compile(r"^\[\s*([\d.]+)(?: (\d+))?\] ")


class TestRateLimit(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory(self, prefix="esp-rtk-sink-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "errors.log")
        self.now = [0]
        self.logger = cfg_logging.Logger(
            {"log_level": "INFO", "log_mute": ""}, cfg.SEVERITIES,
            error_file=self.path, clock=lambda: self.now[0])
        self.appends = []
        original = self.logger.append_file

        def counting(line):
            self.appends.append((self.now[0], line))
            return original(line)

        self.logger.append_file = counting
        patcher = mock.patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)

    def log(self, sev, tag, message):
        self.logger.log(sev, tag, message)

    def summaries(self, text):
        return re.findall(SUMMARY, text)

    def message_lines(self, text):
        return [line for line in text.splitlines() if "-----" not in line]

    def drain(self, tag="HTTP", count=7):
        for i in range(count):
            self.log("WARN", tag, "drain %d" % i)

    def test_thousand_varying_warn_lines_in_ten_seconds_cost_at_most_ten_appends(self):
        for i in range(1000):
            self.now[0] = i * 10
            self.log("WARN", "HTTP", "Request rejected: client %d" % i)
        self.assertLessEqual(len(self.appends), 10)
        self.now[0] = 20000
        text = self.logger.read_error()
        kept = text.count("Request rejected: client")
        self.assertEqual(kept, cfg_logging.LOG_RATE_BURST)
        found = self.summaries(text)
        self.assertTrue(found)
        self.assertEqual(sum(int(n) for n, _ in found) + kept, 1000)
        self.assertEqual({key for _, key in found}, {"WARN HTTP"})

    def test_each_source_has_its_own_budget(self):
        sources = (("WARN", "HTTP"), ("WARN", "GNSS"), ("ERROR", "HTTP"))
        for i in range(1000):
            self.now[0] = i * 10
            sev, tag = sources[i % len(sources)]
            self.log(sev, tag, "event %d" % i)
        for sev, tag in sources:
            prefix = " %-5s %-5s " % (sev, tag)
            summary = "more %s %s lines" % (sev, tag)
            own = [line for _, line in self.appends
                   if prefix in line or summary in line]
            self.assertLessEqual(len(own), 10, (sev, tag))
        text = self.logger.read_error()
        for index, (sev, tag) in enumerate(sources):
            self.assertIn("%-5s %-5s event %d\n" % (sev, tag, index), text)

    def test_flood_does_not_hide_another_source(self):
        for i in range(1000):
            self.log("WARN", "HTTP", "flood %d" % i)
        self.log("WARN", "NTRIP", "Caster unreachable")
        self.assertIn("Caster unreachable", self.logger.read_error())

    def test_any_ten_second_window_stays_within_ten_appends(self):
        for i in range(12000):
            self.now[0] = i * 5
            self.log("WARN", "HTTP", "flood %d" % i)
            if self.now[0] % 1000 == 0:
                self.logger.read_error()
        stamps = [ts for ts, _ in self.appends]
        for t in stamps:
            window = [ts for ts in stamps if t <= ts < t + 10000]
            self.assertLessEqual(len(window), 10, t)

    def test_reads_during_a_flood_stay_within_the_budget(self):
        for i in range(1000):
            self.now[0] = i * 10
            self.log("WARN", "HTTP", "flood %d" % i)
            self.logger.read_entries(limit=20)
        self.assertLessEqual(len(self.appends), 10)

    def test_tokens_refill_one_per_interval(self):
        for i in range(7):
            self.log("WARN", "HTTP", "line %d" % i)
        self.assertEqual(len(self.appends), 6)
        self.now[0] = cfg_logging.LOG_RATE_REFILL_MS
        self.log("WARN", "HTTP", "line 7")
        summary, line = self.appends[-2][1], self.appends[-1][1]
        self.assertIn("----- 1 more WARN HTTP lines suppressed (rate limit)", summary)
        self.assertIn("line 7", line)

    def test_negative_tick_difference_refills(self):
        self.now[0] = 2 ** 29
        self.drain()
        self.assertNotIn("drain 6", self.logger.read_error())
        self.now[0] = 0
        self.log("WARN", "HTTP", "after the wrap")
        self.assertIn("after the wrap", self.logger.read_error())

    def test_repeats_of_a_suppressed_line_count_as_suppressed(self):
        for i in range(6):
            self.log("WARN", "HTTP", "line %d" % i)
        for _ in range(6):
            self.log("WARN", "HTTP", "seventh")
        self.now[0] = 20000
        text = self.logger.read_error()
        self.assertNotIn("repeated", text)
        self.assertNotIn("seventh", text)
        self.assertEqual([int(n) for n, _ in self.summaries(text)], [6])

    def test_refused_line_is_written_once_a_token_returns(self):
        for i in range(6):
            self.log("WARN", "HTTP", "line %d" % i)
        self.log("WARN", "HTTP", "X")
        for step in range(1, 4):
            self.now[0] = step * (cfg_logging.LOG_RATE_REFILL_MS + 1000)
            self.log("WARN", "HTTP", "X")
        text = self.logger.read_error()
        written = [line for line in self.message_lines(text)
                   if line.endswith("WARN  HTTP  X")]
        self.assertEqual(len(written), 1)
        lines = text.splitlines()
        index = lines.index(written[0])
        self.assertIn("----- 1 more WARN HTTP lines suppressed (rate limit)",
                      lines[index - 1])
        self.assertIn("----- previous message 2x repeated", lines[index + 1])

    def test_retried_repeats_stay_within_nine_appends_per_window(self):
        for i in range(6):
            self.log("WARN", "HTTP", "line %d" % i)
        for i in range(24000):
            self.now[0] = i * 5
            self.log("WARN", "HTTP", "X")
            if self.now[0] % 1000 == 0:
                self.logger.read_error()
        stamps = [ts for ts, _ in self.appends]
        for t in stamps:
            window = [ts for ts in stamps if t <= ts < t + 10000]
            self.assertLessEqual(len(window), 9, t)
        self.assertIn("WARN  HTTP  X", self.logger.read_error())

    def test_identical_repeats_keep_the_legacy_line(self):
        for _ in range(3):
            self.log("WARN", "HTTP", "same")
        self.log("WARN", "HTTP", "other")
        lines = self.logger.read_error().splitlines()
        repeat = [i for i, line in enumerate(lines)
                  if "----- previous message 2x repeated" in line]
        self.assertEqual(len(repeat), 1)
        self.assertTrue(lines[repeat[0] - 1].endswith(" same"))

    def test_repeats_after_a_foreign_summary_become_suppressed(self):
        for i in range(7):
            self.log("WARN", "HTTP", "http %d" % i)
        self.log("WARN", "GNSS", "A")
        self.now[0] = 10000
        first = self.logger.read_error()
        self.assertIn("----- 1 more WARN HTTP lines suppressed (rate limit)", first)
        for _ in range(3):
            self.log("WARN", "GNSS", "A")
        self.now[0] = 20000
        text = self.logger.read_error()
        self.assertNotIn("repeated", text)
        self.assertIn("----- 3 more WARN GNSS lines suppressed (rate limit)", text)
        self.assertEqual(len([line for line in self.message_lines(text)
                              if line.endswith("WARN  GNSS  A")]), 1)

    def test_failed_append_never_anchors_a_repeat_line(self):
        self.log("WARN", "SYS", "A")
        with mock.patch.object(cfg_logging, "open", side_effect=OSError(5, "EIO"),
                               create=True):
            self.log("WARN", "SYS", "B")
        for _ in range(3):
            self.log("WARN", "SYS", "B")
        self.log("WARN", "SYS", "C")
        self.now[0] = 20000
        text = self.logger.read_error()
        lines = text.splitlines()
        index = [i for i, line in enumerate(lines) if line.endswith(" A")][0]
        after = lines[index + 1]
        self.assertTrue(after.endswith(" C") or re.search(SUMMARY, after), after)
        # The first repeat retries the failed line; only that written line
        # anchors the repeat count of the two repeats after it.
        self.assertIn("----- 1 more WARN SYS lines suppressed (rate limit)", text)
        repeat = [i for i, line in enumerate(lines) if "repeated" in line]
        self.assertEqual(len(repeat), 1)
        self.assertIn("previous message 2x repeated", lines[repeat[0]])
        self.assertTrue(lines[repeat[0] - 1].endswith(" B"))
        self.assertIs(self.logger.append_file("x"), True)
        with mock.patch.object(cfg_logging, "open", side_effect=OSError(5, "EIO"),
                               create=True):
            self.assertIs(self.logger.append_file("x"), False)

    def test_read_entries_classifies_summaries(self):
        self.log("WARN", "SYS", "same")
        self.log("WARN", "SYS", "same")
        self.log("WARN", "SYS", "other")
        for i in range(10):
            self.log("ERROR", "HTTP", "error %d" % i)
        for i in range(10):
            self.log("WARN", "GNSS", "warn %d" % i)
        self.now[0] = 20000
        text = self.logger.read_error()
        self.assertRegex(text, r"\] ----- 4 more ERROR HTTP lines suppressed \(rate limit\)\n")
        self.assertRegex(text, r"\] ----- 4 more WARN GNSS lines suppressed \(rate limit\)\n")
        errors = self.logger.read_entries(level="ERROR")["entries"]
        self.assertIn(("ERROR", "HTTP", "4 more ERROR HTTP lines suppressed (rate limit)"),
                      [(e["level"], e["source"], e["message"]) for e in errors])
        self.assertNotIn("GNSS", [e["source"] for e in errors])
        warns = self.logger.read_entries(level="WARN")["entries"]
        self.assertIn(("WARN", "GNSS", "4 more WARN GNSS lines suppressed (rate limit)"),
                      [(e["level"], e["source"], e["message"]) for e in warns])
        legacy = [e for e in self.logger.read_entries()["entries"]
                  if "repeated" in e["message"]]
        self.assertEqual(len(legacy), 1)
        self.assertEqual(legacy[0]["level"], "")
        self.assertEqual(legacy[0]["source"], "")

    def test_boot_marks_bypass_the_limit(self):
        for i in range(1000):
            self.log("WARN", "SYS", "flood %d" % i)
        self.logger.log_boot("Start X")
        self.assertIn("Start X", self.logger.read_error())

    def test_summary_never_contains_message_text(self):
        for i in range(50):
            self.log("ERROR", "WIFI", "AP password was not configured - could not be "
                     "saved, valid until the next boot: secret-%d" % i)
        self.now[0] = 20000
        text = self.logger.read_error()
        lines = text.splitlines()
        summaries = [line for line in lines if re.search(SUMMARY, line)]
        self.assertTrue(summaries)
        for line in summaries:
            self.assertNotIn("secret", line)
        self.assertEqual(len([line for line in lines if "secret-" in line]),
                         cfg_logging.LOG_RATE_BURST)

    def test_every_flash_write_goes_through_append_file(self):
        self.logger.append_file = lambda line: None
        for i in range(100):
            self.log("WARN", "HTTP", "varying %d" % i)
        for _ in range(100):
            self.log("WARN", "HTTP", "identical")
        self.now[0] = 20000
        self.logger.read_error()
        self.logger.read_entries()
        self.assertFalse(os.path.exists(self.path))

    def test_reset_error_state_clears_budgets(self):
        self.drain()
        self.assertNotIn("drain 6", self.logger.read_error())
        self.logger.reset_error_state()
        self.assertEqual(self.logger.buckets, {})
        self.log("WARN", "HTTP", "after reset")
        self.assertIn("after reset", self.logger.read_error())


class FakeRtc:
    """RTC.memory() without offset: stores a copy, counts writes, 2048 B limit."""

    def __init__(self, data=b""):
        self.data, self.writes = data, 0

    def memory(self, data=None):
        if data is None:
            return self.data
        if len(data) > 2048:
            raise ValueError("RTC memory is limited to 2048 bytes")
        self.data = bytes(data)
        self.writes += 1


class TestRtcBuffer(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory(self, prefix="esp-rtk-rtc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.logger = cfg_logging.Logger(
            {"log_level": "INFO", "log_mute": ""}, cfg.SEVERITIES,
            error_file=os.path.join(self.tmp, "errors.log"), clock=lambda: 0)
        self.fake = FakeRtc()
        self.logger.rtc = self.fake
        self.logger.adopt()
        patcher = mock.patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)

    def mirror(self):
        # #138 2a: the storage-reset slot heads the mirror; at most 2 048 bytes.
        data = b"FSTRIP000000000\n" + "\n".join(self.logger.lines).encode()
        return data if len(data) <= 2048 else data[:16] + data[-2032:]

    def test_buffer_mirrors_lines_with_non_ascii_text(self):
        for i in range(300):
            self.logger.log("INFO", "SYS", "Line %d Gr\u00f6\u00dfe \u00e4 \u00f6 \u00fc %s" % (i, "x" * (i % 70)))
            self.assertEqual(self.fake.data, self.mirror())
            self.assertEqual(bytes(self.logger._rtc), self.mirror())
            self.assertLessEqual(len(self.fake.data) - 16, 1900)

    def test_trim_happens_in_one_step_to_three_quarters(self):
        trimmed = False
        for i in range(40):
            before = len(self.logger.lines)
            self.logger.log("INFO", "SYS", "%03d %s" % (i, "y" * 80))
            if len(self.logger.lines) <= before:
                trimmed = True
                break
        self.assertTrue(trimmed)
        self.assertLessEqual(len(self.logger._rtc) - 16, 1900 * 3 // 4)
        count = len(self.logger.lines)
        for i in range(4):
            self.logger.log("INFO", "SYS", "%03d %s" % (i, "z" * 80))
        self.assertEqual(len(self.logger.lines), count + 4)

    def test_one_rtc_write_per_line(self):
        writes = self.fake.writes            # adopt wrote the slot (#138 2a)
        for i in range(50):
            self.logger.log("INFO", "SYS", "line %d" % i)
        self.assertEqual(self.fake.writes - writes, 50)

    def test_append_does_not_rejoin_lines(self):
        self.assertNotIn("join", called_names(source_tree(cfg_logging.Logger.append)))

    def test_session_start_follows_trimming(self):
        self.fake.data = b"old A\nold B"
        self.logger.adopt()
        for i in range(1, 4):
            self.logger.log("INFO", "SYS", "new %d" % i)
        session = self.logger.lines[self.logger.start:]
        self.assertEqual(len(session), 3)
        for i, line in enumerate(session, 1):
            self.assertTrue(line.endswith("new %d" % i), line)
        for i in range(200):
            self.logger.log("INFO", "SYS", "%03d %s" % (i, "q" * 60))
        session = self.logger.lines[self.logger.start:]
        self.assertTrue(session[-1].endswith("199 " + "q" * 60))
        self.assertFalse([line for line in self.logger.lines if "old A" in line])
        self.assertGreaterEqual(self.logger.start, 0)

    def test_clear_rtc_then_append(self):
        for i in range(5):
            self.logger.log("INFO", "SYS", "line %d" % i)
        self.logger.previous = "old"
        self.logger.clear_rtc()
        self.assertEqual(self.fake.data, b"FSTRIP000000000\n")
        self.assertEqual(self.logger.lines, [])
        self.assertEqual(self.logger.start, 0)
        self.assertEqual(bytes(self.logger._rtc), b"FSTRIP000000000\n")
        self.assertEqual(self.logger.previous, "old")
        self.logger.append("x")
        self.assertTrue(self.fake.data.endswith(b"x"))
        self.assertNotIn(b"\n", self.fake.data[16:])
        self.assertEqual(len(self.logger.lines), 1)
        self.assertEqual(self.logger.lines[self.logger.start:], self.logger.lines)

    def test_start_new_then_append(self):
        for i in range(5):
            self.logger.log("INFO", "SYS", "line %d" % i)
        before = self.fake.data
        self.logger.start_new()
        self.assertEqual(self.fake.data, before)
        self.assertEqual(self.logger.lines, [])
        self.assertEqual(bytes(self.logger._rtc), b"FSTRIP000000000\n")
        self.logger.append("y")
        self.assertTrue(self.fake.data.endswith(b"y"))
        self.assertNotIn(b"\n", self.fake.data[16:])
        self.assertEqual(self.fake.data, self.mirror())


    def test_overlong_single_line_is_kept_alone(self):
        self.logger.append("a" * 2100)
        self.assertEqual(len(self.logger.lines), 1)
        self.logger.append("b" * 2100)
        self.assertEqual(len(self.logger.lines), 1)
        self.assertEqual(bytes(self.logger._rtc), self.mirror())

    def test_without_rtc_nothing_is_mirrored(self):
        self.logger.rtc = None
        self.logger.adopt()
        self.logger.append("z")
        self.assertEqual(self.logger.lines, [])
        self.assertEqual(bytes(self.logger._rtc), b"")


class ClockStamp(unittest.TestCase):
    """#142 F1: lines carry the device clock once it is set; file order is the order."""

    def setUp(self):
        self.tmp = temporary_directory(self, prefix="esp-rtk-stamp-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "errors.log")
        self.now, self.base, self.ticks, self.step = [0], [INVALID], [12500], [0]
        real_gmtime = time.gmtime

        def ticks_ms():
            self.ticks[0] += self.step[0]
            return self.ticks[0]

        def wall():
            return self.base[0] + self.ticks[0] // 1000

        def gmtime(secs=None):
            return real_gmtime(wall() if secs is None else secs)

        for name, fake in (("ticks_ms", ticks_ms), ("time", wall), ("gmtime", gmtime)):
            patcher = mock.patch.object(cfg_logging.time, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logger = cfg_logging.Logger(
            {"log_level": "INFO", "log_mute": ""}, cfg.SEVERITIES,
            error_file=self.path, clock=lambda: self.now[0])

    def entries(self):
        return self.logger.read_entries(limit=200)["entries"]

    def test_lines_carry_the_clock_once_it_is_set(self):
        # Both epochs in one file: unstamped before the clock is set, stamped after.
        self.logger.log("WARN", "GNSS", "before")
        self.base[0] = VALID
        self.logger.log("WARN", "GNSS", "after")
        lines = self.logger.read_error().splitlines()
        self.assertRegex(lines[0], r"^\[\s*[\d.]+\] WARN  GNSS  before$")
        self.assertRegex(lines[1], r"^\[\s*[\d.]+ \d+\] WARN  GNSS  after$")
        first, second = self.entries()
        self.assertNotIn("utc", first)
        self.assertEqual(second["utc"], VALID + 12 - HOST_EPOCH_OFFSET)
        self.assertEqual((second["elapsed_sec"], second["level"], second["source"], second["message"]),
                         (12.5, "WARN", "GNSS", "after"))

    def test_old_lines_stay_readable(self):
        # Regression: passes before and after the change.
        with open(self.path, "w") as fh:
            fh.write("[  12.5] WARN  GNSS x\n")
        (entry,) = self.entries()
        self.assertEqual((entry["elapsed_sec"], entry["level"], entry["source"], entry["message"]),
                         (12.5, "WARN", "GNSS", "x"))
        self.assertNotIn("utc", entry)

    def test_backward_clock_step_keeps_file_order(self):
        self.base[0] = VALID
        self.logger.log("WARN", "GNSS", "A")
        self.base[0] = VALID - 3600
        self.logger.log("WARN", "GNSS", "B")
        entries = self.entries()
        self.assertEqual([e["message"] for e in entries], ["A", "B"])
        self.assertEqual([e["seq"] for e in entries], [0, 1])
        utc = VALID + 12 - HOST_EPOCH_OFFSET
        self.assertEqual([e.get("utc") for e in entries], [utc, utc - 3600])

    def test_summary_lines_never_stamp_after_the_next_line(self):
        self.base[0] = VALID
        self.step[0] = 5000          # every clock read is five seconds later
        for i in range(7):
            self.logger.log("WARN", "HTTP", "line %d" % i)
        self.now[0] = cfg_logging.LOG_RATE_REFILL_MS
        self.logger.log("WARN", "HTTP", "line 7")
        for _ in range(3):
            self.logger.log("WARN", "GNSS", "same")
        self.logger.log("WARN", "GNSS", "other")
        lines = self.logger.read_error().splitlines()
        rate = [i for i, line in enumerate(lines) if re.search(SUMMARY, line)]
        repeat = [i for i, line in enumerate(lines) if "previous message 2x repeated" in line]
        self.assertEqual(len(rate), 1)
        self.assertEqual(len(repeat), 1)
        for index, after in ((rate[0], "line 7"), (repeat[0], "other")):
            self.assertTrue(lines[index + 1].endswith(after), lines[index + 1])
            self.assertEqual(STAMP.match(lines[index]).group(0), STAMP.match(lines[index + 1]).group(0))
        stamps = [STAMP.match(line).groups() for line in lines]
        self.assertEqual([float(e) for e, _ in stamps], sorted(float(e) for e, _ in stamps))
        self.assertEqual([int(u) for _, u in stamps], sorted(int(u) for _, u in stamps))

    def test_unlabelled_lines_lose_the_raw_prefix(self):
        self.logger.log_boot("Start: V1")
        for _ in range(3):
            self.logger.log("WARN", "GNSS", "same")
        self.logger.log("WARN", "GNSS", "other")
        messages = [e["message"] for e in self.entries() if not e["level"]]
        self.assertEqual(messages, ["----- Start: V1", "----- previous message 2x repeated"])

    def test_clock_rule_has_one_definition(self):
        self.assertIs(state.clock_is_valid, getattr(cfg_logging, "clock_is_valid", None))

    def test_rotated_main_and_rtc_history_all_parse(self):
        with open(self.path + ".1", "w") as fh:
            fh.write("[   10.0] WARN  GNSS  old rotated\n[   11.0] ----- previous message 2x repeated\n")
        with open(self.path, "w") as fh:
            fh.write("[    1.0] ----- Start: V16\n[    2.0] ERROR HTTP  old main\n")
        self.logger.rtc = FakeRtc(b"FSTRIP000000000\n[    3.0] WARN  SYS   rtc old\n"
                                  b"[    4.0 830000000] WARN  SYS   rtc new")
        self.logger.adopt()
        self.logger.save_previous()
        self.base[0] = VALID
        self.logger.log_boot("Start: V17")
        self.logger.log("WARN", "SYS", "new")
        entries = self.entries()
        self.assertEqual([e["seq"] for e in entries], list(range(10)))
        self.assertEqual([e["message"] for e in entries],
                         ["old rotated", "----- previous message 2x repeated", "----- Start: V16",
                          "old main", "--- History before the last restart ---", "rtc old",
                          "rtc new", "--- End of history ---", "----- Start: V17", "new"])
        self.assertEqual([e["elapsed_sec"] for e in entries[:8]],
                         [10.0, 11.0, 1.0, 2.0, None, 3.0, 4.0, None])
        utc = VALID + 12 - HOST_EPOCH_OFFSET
        self.assertEqual([e.get("utc") for e in entries],
                         [None] * 6 + [830000000, None, utc, utc])
        self.assertEqual(self.logger.count_levels(), {"error": 1, "warn": 4, "total": 10})

    def test_a_clock_failure_never_costs_the_line(self):
        import builtins
        self.base[0] = VALID
        self.logger.rtc = FakeRtc()
        self.logger.adopt()
        failures = (MemoryError("gmtime"), OSError(5), OverflowError("time"), TypeError("broken time"))
        for index, failure in enumerate(failures):
            for name in ("time", "gmtime"):
                text = "line %d %s" % (index, name)
                self.now[0] += cfg_logging.LOG_RATE_REFILL_MS   # a token for every line
                with self.subTest(failure=failure, name=name), \
                        mock.patch.object(cfg_logging.time, name, side_effect=failure):
                    self.logger.log("WARN", "GNSS", text)
                    printed = builtins.print.call_args[0][0]
                    # The stamp no longer reads gmtime(); only a failing time() drops the utc part.
                    utc = "" if name == "time" else " %d" % (VALID + 12 - HOST_EPOCH_OFFSET)
                    self.assertRegex(printed, r"^\[\s*[\d.]+%s\] WARN  GNSS  %s$" % (utc, text))
                    self.assertEqual(self.logger.lines[-1], printed)
                    self.assertEqual(self.logger.read_error().splitlines()[-1], printed)

    def test_a_clock_failure_never_costs_a_pending_summary(self):
        self.base[0] = VALID
        for _ in range(3):
            self.logger.log("WARN", "GNSS", "same")
        for name in ("time", "gmtime"):
            with self.subTest(name=name):
                self.logger.log("WARN", "GNSS", "same")
                with mock.patch.object(cfg_logging.time, name, side_effect=MemoryError):
                    text = self.logger.read_error()
                utc = "" if name == "time" else " \\d+"
                self.assertRegex(text.splitlines()[-1], r"^\[\s*[\d.]+%s\] ----- previous message \dx repeated$" % utc)

    def test_stamp_samples_the_clock_once(self):
        # gmtime() and time() draw from one clock that leaves 2026 for 2000 between two reads.
        samples = iter([VALID, INVALID])
        real_gmtime = time.gmtime
        sample = lambda: next(samples)  # noqa: E731
        with mock.patch.object(cfg_logging.time, "time", sample), \
                mock.patch.object(cfg_logging.time, "gmtime", lambda s=None: real_gmtime(sample() if s is None else s)):
            self.logger.log("WARN", "GNSS", "x")
        self.assertEqual(self.entries()[0].get("utc"), VALID - HOST_EPOCH_OFFSET)

    def test_stamp_bounds_the_seconds_it_writes(self):
        # ESP32 gmtime narrows to 32 bits: year 2162 reads as 2026 (review of #142 F1).
        far = 5138282496
        real_gmtime = time.gmtime
        wall = HOST_EPOCH_OFFSET + far
        narrowed = lambda s=None: real_gmtime(HOST_EPOCH_OFFSET + ((wall if s is None else s) - HOST_EPOCH_OFFSET) % 2**32)  # noqa: E731
        self.assertEqual(narrowed()[0], 2026)
        with mock.patch.object(cfg_logging.time, "time", lambda: wall), \
                mock.patch.object(cfg_logging.time, "gmtime", narrowed):
            self.logger.log("WARN", "GNSS", "x")
        self.assertNotIn("utc", self.entries()[0])

    def test_malformed_stamps_become_plain_message_lines(self):
        import json
        lines = ["[nan 830000000] WARN  GNSS  a", "[inf 830000000] WARN  GNSS  b",
                 "[nan] WARN  GNSS  c", "[inf] WARN  GNSS  d", "[-inf] ----- Start: V1",
                 "[1e999 5] WARN  GNSS  e", "[  1.0 nan] WARN  GNSS  f", "[] WARN  GNSS  g",
                 # a power cut ended the line inside its stamp; the next boot appended to it
                 "[  29953.0 8483[      1.2] ----- Start: V17",
                 "[  29953.0[      1.2 830000000] WARN  GNSS  h"]
        with open(self.path, "w") as fh:
            fh.write("\n".join(lines) + "\n[  12.5] WARN  GNSS  ok\n")
        entries = self.entries()
        json.dumps(entries, allow_nan=False)
        self.assertEqual([e["message"] for e in entries], lines + ["ok"])
        for entry in entries[:-1]:
            self.assertEqual((entry["elapsed_sec"], entry["level"], entry["source"]), (None, "", ""), entry)
            self.assertNotIn("utc", entry)
        self.assertEqual(entries[-1]["elapsed_sec"], 12.5)

    def test_stamp_window_is_the_clock_rule(self):
        for sec2000, valid in ((cfg_logging.UTC_MIN - 1, False), (cfg_logging.UTC_MIN, True),
                               (cfg_logging.UTC_END - 1, True), (cfg_logging.UTC_END, False)):
            self.assertEqual(cfg_logging.clock_is_valid(time.gmtime(sec2000 + HOST_EPOCH_OFFSET)), valid, sec2000)


if __name__ == "__main__":
    unittest.main()
