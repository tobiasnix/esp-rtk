# SPDX-License-Identifier: AGPL-3.0-only
"""RMC drift confirmation across UART stalls, bursts and clock handoffs."""
import asyncio
import calendar
from datetime import datetime, timezone
import unittest
from unittest import mock

from support import gnss, state, sentence
from wrap_clock import WrapClock


class TestRmcClockConfirmation(unittest.TestCase):
    def setUp(self):
        self.clock = WrapClock()
        self.base = calendar.timegm((2026, 11, 1, 12, 0, 0))
        self.offset = 0
        self.valid = True
        self.sets = []
        self.events = []
        patches = (
            mock.patch.object(gnss.time, "ticks_ms", self.clock.ticks_ms),
            mock.patch.object(gnss.time, "ticks_diff", self.clock.ticks_diff),
            mock.patch.object(gnss.time, "gmtime", self.device_time),
            mock.patch.object(gnss, "clock_is_valid", lambda: self.valid),
            mock.patch.object(gnss, "RTC", return_value=mock.Mock(datetime=self.set_rtc)),
            mock.patch.object(gnss, "log"),
            mock.patch.object(gnss.field_recorder, "event",
                              side_effect=lambda *args: self.events.append(args)),
            mock.patch.object(state.app, "clock_steps", 0),
            mock.patch.dict(state.app.stats, {}, clear=True),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.handler = gnss.GNSSHandler(object())

    def device_time(self):
        return self.utc(self.base + self.clock.elapsed_ms // 1000 + self.offset).timetuple()

    @staticmethod
    def utc(epoch):
        return datetime.fromtimestamp(epoch, timezone.utc)

    def set_rtc(self, stamp):
        self.sets.append(stamp)
        epoch = calendar.timegm(stamp[:3] + stamp[4:7])
        self.offset = epoch - self.base - self.clock.elapsed_ms // 1000
        self.valid = True

    def receive(self, epoch=None, advance_ms=1000, status="A", backlog=0, age=None):
        """One RMC line; ``age`` bounds how long it waited (fresh by default)."""
        self.clock.advance(advance_ms)
        if epoch is None:
            epoch = self.base + self.clock.elapsed_ms // 1000
        stamp = self.utc(epoch)
        line = sentence(
            "GNRMC,%s.125,%s,5000.000,N,00800.000,E,0,0,%s,,,A"
            % (stamp.strftime("%H%M%S"), status, stamp.strftime("%d%m%y")))
        if age is None:
            self.handler._sync_rmc_clock(line)
        else:
            self.handler._sync_rmc_clock(line, backlog, age)

    def now(self):
        """True UTC of the receive moment in this simulation."""
        return self.base + self.clock.elapsed_ms // 1000

    def late(self, seconds, count, backlog=15000):
        """Paced 1 Hz lines that each waited ``seconds`` before being parsed."""
        for _ in range(count):
            self.clock.advance(1000)
            self.receive(self.now() - seconds, advance_ms=0, backlog=backlog,
                         age=seconds * 1000)

    # --- #100: the field pattern of 08.11. -------------------------------

    def test_steady_backlog_of_paced_late_lines_never_steps_back(self):
        # A constant 10 s backlog: every line is 10 s old, yet 1 Hz paced and
        # advancing, which passed the rc5 confirmation.
        self.late(10, 20)
        self.assertEqual(self.sets, [])
        self.assertEqual(self.events, [])
        self.assertEqual(state.app.clock_steps, 0)
        self.assertEqual(state.app.stats["clock_backlog_skips"], 20)
        self.assertEqual(state.app.stats["nmea_backlog_bytes"], 15000)

    def test_few_bytes_behind_a_late_line_do_not_make_it_fresh(self):
        # Review repro: old lines at the end of a drained buffer have almost
        # nothing behind them. Their age decides, not the byte count.
        self.late(9, 3, backlog=0)
        self.assertEqual(self.sets, [])

    def test_repeated_backlog_phases_never_step(self):
        # 34 events in 68 min on 08.11.: phases of load, each with a backlog
        # of a few to 11 s, separated by normal reading.
        for seconds in (3, 7, 11, 5, 9):
            self.late(seconds, 12)
            for _ in range(5):
                self.receive(age=80)
        self.assertEqual(self.sets, [])
        self.assertEqual(state.app.clock_steps, 0)

    def test_late_lines_take_no_partial_forward_step(self):
        # RTC 7 s behind; lines 3 s late read +4 s. Only fresh lines may
        # measure the step, so it is one step of +7 s, not +4 then +3.
        self.offset = -7
        self.late(3, 10)
        self.assertEqual(self.sets, [])
        for _ in range(4):
            self.receive(backlog=900, age=100)
        self.assertEqual(len(self.sets), 1)
        self.assertEqual([event[1]["delta_s"] for event in self.events], [7])

    def test_fresh_lines_still_step_real_drift_in_both_directions(self):
        for drift in (-7, 3):
            with self.subTest(drift=drift):
                self.handler._clock_candidate = None
                self.offset = -drift
                self.sets.clear()
                self.events.clear()
                for _ in range(3):
                    self.receive(backlog=5000, age=gnss.CLOCK_FRESH_MAX_AGE_MS)
                self.assertEqual(len(self.sets), 1)
                self.assertEqual(self.events[0][1]["delta_s"], drift)
                for _ in range(5):
                    self.receive(age=0)
                self.assertEqual(len(self.sets), 1)

    def test_late_or_unknown_samples_neither_add_nor_reset_evidence(self):
        for stale in (gnss.CLOCK_FRESH_MAX_AGE_MS + 1, -1):
            with self.subTest(age=stale):
                self.handler._clock_candidate = None
                self.offset = 7
                self.sets.clear()
                state.app.stats.pop("clock_backlog_skips", None)
                self.receive(age=100)
                self.receive(age=100)
                for _ in range(4):
                    self.receive(age=stale)          # deviating, but not evidence
                self.assertEqual(self.sets, [])
                self.receive(self.now() + 1 + 7, age=stale)   # late, in sync: ignored
                self.assertEqual(self.sets, [])
                self.receive(age=100)
                self.assertEqual(len(self.sets), 1)
                self.assertEqual(state.app.stats["clock_backlog_skips"], 4)

    def test_fresh_samples_need_not_be_consecutive_within_the_window(self):
        # R-22: stalls can leave no three consecutive fresh seconds, so a
        # real offset must still be corrected from fresh lines in between.
        self.offset = -7
        self.receive(age=100)
        self.receive(advance_ms=5000, age=100)
        self.assertEqual(self.sets, [])
        self.receive(advance_ms=9000, age=100)
        self.assertEqual(len(self.sets), 1)
        data = self.events[0][1]
        self.assertEqual(data["delta_s"], 7)
        self.assertEqual(data["evidence_span_ms"], 14000)

    def test_fresh_in_sync_lines_refute_sporadic_deviations(self):
        # Fresh lines that agree with the RTC reset the candidate, so single
        # deviating lines among them never add up to a step.
        for _ in range(10):
            self.receive(self.now() + 1 - 7, age=100)   # one deviating line
            self.receive(age=100)                        # then a fresh in-sync one
        self.assertEqual(self.sets, [])

    def test_two_fresh_samples_expire_with_the_window(self):
        self.offset = -7
        self.receive(age=100)
        self.receive(age=100)
        self.receive(advance_ms=gnss.CLOCK_CONFIRM_WINDOW_MS, age=100)
        self.assertEqual(self.sets, [])       # the first sample is 31 s old
        self.receive(age=100)
        self.assertEqual(self.sets, [])       # a new candidate of two
        self.receive(age=100)
        self.assertEqual(len(self.sets), 1)

    def test_window_is_tick_wrap_safe(self):
        self.clock.ms = (1 << 30) - 3000
        self.offset = -7
        self.receive(age=100)
        self.receive(advance_ms=10000, age=100)
        self.receive(advance_ms=10000, age=100)
        self.assertEqual(len(self.sets), 1)
        self.assertEqual(self.events[0][1]["evidence_span_ms"], 20000)

    def test_bootstrap_sets_the_clock_even_from_a_late_line(self):
        # An unset clock (2000-01-01) is worse than one a few seconds late; a
        # later fresh confirmation corrects it forward in one step.
        self.valid = False
        self.receive(self.base - 6, advance_ms=0, backlog=9000, age=-1)
        self.assertEqual(len(self.sets), 1)
        self.assertEqual(self.events, [])
        self.assertEqual(state.app.clock_steps, 0)
        for _ in range(3):
            self.receive(age=50)
        self.assertEqual(len(self.sets), 2)
        self.assertEqual([event[1]["delta_s"] for event in self.events], [6])

    def test_clock_resync_event_carries_evidence_age_and_backlog(self):
        self.offset = 7
        for backlog, age in ((300, 40), (120, 310), (90, 25)):
            self.receive(backlog=backlog, age=age)
        data = self.events[0][1]
        self.assertEqual(data["reason"], "drift")
        self.assertEqual(data["evidence_age_ms"], 310)
        self.assertEqual(data["evidence_span_ms"], 2000)
        self.assertEqual(data["backlog_bytes"], 90)
        self.assertEqual(data["backlog_max_bytes"], 300)

    def test_backlog_window_advances_in_whole_windows(self):
        # Review repro: a boundary reset to the arrival time kept the 3000 B
        # peak at 14.8 s, beyond the documented 10 s.
        for at_ms, backlog, peak in ((0, 3000, 3000), (9900, 100, 3000), (14800, 100, 100)):
            self.receive(advance_ms=at_ms - self.clock.elapsed_ms, backlog=backlog, age=0)
            self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], peak, at_ms)

    def test_backlog_window_survives_tick_wrap(self):
        self.clock.ms = (1 << 30) - 2000
        for at_ms, backlog, peak in ((0, 3000, 3000), (9900, 100, 3000), (14800, 100, 100),
                                     (19900, 50, 100), (40000, 10, 10)):
            self.receive(advance_ms=at_ms - self.clock.elapsed_ms, backlog=backlog, age=0)
            self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], peak, at_ms)

    def test_backlog_stats_publish_latest_and_windowed_peak(self):
        self.receive(advance_ms=0, backlog=3000, age=0)
        self.receive(backlog=100, age=0)
        self.assertEqual(state.app.stats["nmea_backlog_bytes"], 100)
        self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], 3000)
        # Invalid solutions are measured too: the backlog is a stream property.
        self.receive(status="V", backlog=200, age=0)
        self.assertEqual(state.app.stats["nmea_backlog_bytes"], 200)
        # The peak stays visible for the current and the next 5-s window, so a
        # reader polling every 5 s with stats.get sees it once at least.
        window = gnss.NMEA_BACKLOG_WINDOW_MS
        self.receive(advance_ms=window, backlog=150, age=0)
        self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], 3000)
        self.receive(advance_ms=window, backlog=120, age=0)
        self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], 150)
        # After a longer silence an old window does not survive.
        self.receive(advance_ms=3 * window, backlog=40, age=0)
        self.assertEqual(state.app.stats["nmea_backlog_max_bytes"], 40)

    def test_backlog_window_matches_the_field_sample_interval(self):
        import field_diagnostics
        self.assertEqual(gnss.NMEA_BACKLOG_WINDOW_MS, field_diagnostics.SAMPLE_INTERVAL_MS)

    def test_delayed_line_then_fresh_time_preserves_clock_and_epoch_cache(self):
        import net
        monitor = net.RtcmCounter()
        monitor.last_epoch_age_ms = 800
        monitor.last_epoch_ticks_ms = 0
        monitor._epoch_clock_steps = state.app.clock_steps
        self.receive(self.base - 7, advance_ms=0)
        self.receive()  # the next fresh RMC is in sync, not a +2 s repair step
        self.receive()
        self.assertEqual(self.sets, [])
        self.assertEqual(self.events, [])
        self.assertEqual(state.app.clock_steps, 0)
        with mock.patch.object(net, "_clock_valid", return_value=True):
            self.assertEqual(monitor.epoch_age_ms(), 2800)

    def test_real_drift_in_both_directions_steps_exactly_once(self):
        for drift in (-7, 2):
            with self.subTest(drift=drift):
                self.handler._clock_candidate = None
                self.offset = -drift
                self.sets.clear()
                self.events.clear()
                before = state.app.clock_steps
                self.receive()
                self.receive()
                self.assertEqual(self.sets, [])
                self.receive()
                for _ in range(4):
                    self.receive()
                self.assertEqual(len(self.sets), 1)
                self.assertEqual(state.app.clock_steps, before + 1)
                self.assertEqual(self.events[0][1]["delta_s"], drift)
                self.assertEqual(state.app.stats["clock_resyncs"], before + 1)
                self.assertIsNone(self.handler._clock_candidate)

    def test_bootstrap_remains_immediate_without_a_step_event(self):
        self.valid = False
        self.receive(advance_ms=0)
        self.assertEqual(len(self.sets), 1)
        self.assertEqual(self.events, [])
        self.assertEqual(state.app.clock_steps, 0)
        self.assertEqual(state.app.stats["clock_source"], "GNSS_RMC")
        self.assertIsNone(self.handler._clock_candidate)

    def test_fast_buffered_backlog_cannot_step(self):
        # Stale samples catch up to UTC while the parser drains a blocked UART.
        for step in range(8):
            self.receive(self.base - 7 + step, advance_ms=20)
        self.receive()
        self.assertEqual(self.sets, [])
        self.assertEqual(state.app.clock_steps, 0)

    def test_compressed_backlog_without_an_arrival_bound_cannot_step(self):
        # Seconds advancing faster than ticks come from a buffered backlog.
        # Since #100 the arrival bound, not pacing, rejects them: the read
        # loop gives such lines an unknown (-1) or old age.
        self.offset = 7
        for step in range(3):
            self.receive(self.base + step, advance_ms=600, age=-1)
        self.assertEqual(self.sets, [])

    def test_receive_jitter_and_one_second_phase_variation_still_confirm(self):
        self.offset = 7
        self.receive(self.base, advance_ms=0)
        self.receive(self.base + 1, advance_ms=700)
        self.receive(self.base + 2, advance_ms=1300)
        self.assertEqual(len(self.sets), 1)
        self.assertEqual(self.events[0][1]["delta_s"], -7)

    def test_duplicate_seconds_cannot_confirm_or_extend_a_candidate(self):
        self.offset = 7
        for _ in range(10):
            self.receive(self.base, advance_ms=200)
        self.assertEqual(self.sets, [])
        self.receive()
        self.receive()
        self.assertEqual(self.sets, [])
        self.receive()
        self.assertEqual(len(self.sets), 1)

    def test_fractional_duplicates_do_not_discard_paced_advancing_seconds(self):
        self.offset = 7
        for _ in range(3):
            self.receive(advance_ms=800)
            self.receive(advance_ms=200)
        self.assertEqual(len(self.sets), 1)

    def test_gap_invalid_solution_and_out_of_order_time_restart_confirmation(self):
        # A gap or a skipped second between fresh samples no longer restarts (#100): see
        # test_fresh_samples_need_not_be_consecutive_within_the_window.
        for interruption in ("invalid", "malformed", "backward", "sign", "magnitude"):
            with self.subTest(interruption=interruption):
                self.handler._clock_candidate = None
                self.offset = 7
                self.sets.clear()
                self.receive()
                self.receive()
                if interruption == "invalid":
                    self.receive(status="V")
                elif interruption == "malformed":
                    self.handler._sync_rmc_clock(sentence("GNRMC,invalid"))
                elif interruption == "backward":
                    self.receive(self.base)
                else:
                    self.offset = -7 if interruption == "sign" else 12
                    self.receive()
                self.assertEqual(self.sets, [])
                self.receive()
                self.assertEqual(self.sets, [])
                for _ in range(3):
                    self.receive()
                self.assertEqual(len(self.sets), 1)

    def test_ntp_step_discards_prior_gnss_evidence(self):
        self.offset = 7
        self.receive()
        self.receive()
        # Even when the remaining delta is similar, the old evidence belongs to
        # a different RTC. NTP and GNSS share the clock_steps generation.
        state.app.clock_steps += 1
        self.offset = 6
        self.receive()
        self.assertEqual(self.sets, [])
        self.receive()
        self.assertEqual(self.sets, [])
        self.receive()
        self.assertEqual(len(self.sets), 1)

    def test_calendar_midnight_and_tick_wrap_preserve_confirmation(self):
        self.base = calendar.timegm((2026, 12, 31, 23, 59, 58))
        self.clock.ms = (1 << 30) - 500
        self.offset = 7
        self.receive(advance_ms=0)
        self.receive()
        self.receive()
        self.assertEqual(self.sets, [(2027, 1, 1, 0, 0, 0, 0, 0)])
        self.assertEqual(self.events[0][1]["old"], "2027-01-01T00:00:07Z")

    def test_rtc_set_failure_requires_fresh_confirmation(self):
        self.offset = 7
        with mock.patch.object(gnss, "RTC", side_effect=OSError("busy")):
            for _ in range(3):
                self.receive()
        self.assertEqual(state.app.stats["gnss_clock_error"], "busy")
        self.assertEqual(state.app.clock_steps, 0)
        self.assertEqual(self.events, [])
        self.receive()
        self.receive()
        self.assertEqual(self.sets, [])
        self.receive()
        self.assertEqual(len(self.sets), 1)


class TestRmcBacklogMeasurement(unittest.IsolatedAsyncioTestCase):
    """The read loop measures the bytes behind each RMC line (#100)."""

    async def test_backlog_is_parse_buffer_tail_plus_pending_uart_bytes(self):
        def wire(body):
            return (sentence(body) + "\r\n").encode()
        rmc = wire("GNRMC,120000.125,A,5000.000,N,00800.000,E,0,0,011126,,,A")
        later = wire("GNRMC,120001.125,A,5000.000,N,00800.000,E,0,0,011126,,,A")
        gga = wire("GNGGA,120000.125,5000.000,N,00800.000,E,1,12,0.9,100,M,47,M,,")
        rest = b"$GNGSV,3,1,12,01,30,100,40"     # unterminated: waits for more bytes
        second = b"*00\r\n" + later
        chunks = [rmc + gga + rest, second]
        calls = []
        stop = asyncio.Event()

        class Queue:
            def put_nowait(self, data): return True
            def qsize(self): return 0

        class UART:
            def any(self): return len(chunks[0]) if chunks else 0
            def read(self): return chunks.pop(0) if chunks else None

        async def schedule(ms):
            if ms and not chunks:
                stop.set()
            await asyncio.sleep(0)

        with mock.patch.dict(state.app.stats, {"crc_errors": 0, "queue_overflows": 0,
                                               "gga_parsed": 0}, clear=True), \
                mock.patch.object(gnss, "shutdown_event", stop), \
                mock.patch.object(gnss.asyncio, "sleep_ms", schedule), \
                mock.patch.object(gnss.app, "update_fix"), \
                mock.patch.object(gnss, "log"):
            handler = gnss.GNSSHandler(Queue())
            handler.uart = UART()
            with mock.patch.object(handler, "_sync_rmc_clock",
                                   side_effect=lambda line, backlog, age: calls.append(
                                       (line, backlog, age))):
                await asyncio.wait_for(handler.run(), 2)
        self.assertEqual([call[0] for call in calls],
                         [rmc.decode().strip(), later.decode().strip()])
        # First RMC: the GGA and the partial GSV behind it in the buffer, plus
        # the second chunk still waiting in the UART driver.
        self.assertEqual(calls[0][1], len(gga) + len(rest) + len(second))
        # The last line of the stream has nothing behind it.
        self.assertEqual(calls[1][1], 0)
        # Bytes already waiting at the first read have no known arrival bound.
        self.assertEqual(calls[0][2], -1)


def _wire(body):
    return (sentence(body) + "\r\n").encode()


class SimUART:
    """A UART driver on a simulated clock: bytes arrive at elapsed times.

    ``pending`` is the ring buffer that any() reports. When it is full, up to
    ``staging`` further bytes wait unseen (hardware FIFO / driver stash) and
    the rest is dropped; the staged bytes enter the ring ``release_ms`` after
    the read that made room, so old data can appear after an empty any()."""

    def __init__(self, clock, arrivals, capacity=16384, staging=128, release_ms=5):
        self.clock = clock
        self.arrivals = sorted(arrivals, key=lambda item: item[0])
        self.pending = b""
        self.capacity = capacity
        self.staging = staging
        self.staged = b""
        self.release_at = None
        self.release_ms = release_ms

    def _pull(self):
        if self.release_at is not None and self.clock.elapsed_ms >= self.release_at:
            self.pending, self.staged, self.release_at = self.pending + self.staged, b"", None
        while self.arrivals and self.arrivals[0][0] <= self.clock.elapsed_ms:
            data = self.arrivals.pop(0)[1]
            if self.staged or self.release_at is not None:
                self.staged += data[:max(0, self.staging - len(self.staged))]
                continue
            room = max(0, self.capacity - len(self.pending))
            self.pending += data[:room]
            self.staged += data[room:][:self.staging]

    def any(self):
        self._pull()
        return len(self.pending)

    def read(self, size=None):
        self._pull()
        data, self.pending = self.pending, b""
        if self.staged and self.release_at is None:
            self.release_at = self.clock.elapsed_ms + self.release_ms
        return data or None

    def write(self, data):
        return len(data)


class TestRmcClockThroughReadLoop(unittest.IsolatedAsyncioTestCase):
    """The real run() loop and clock sync on a simulated clock and UART (#100)."""

    def setUp(self):
        self.clock = WrapClock()
        self.base = calendar.timegm((2026, 11, 1, 12, 0, 0))
        self.offset = 0
        self.valid = True
        self.sets = []
        self.set_at = []
        self.events = []
        self.ages = {}

    def device_time(self):
        return TestRmcClockConfirmation.utc(
            self.base + self.clock.elapsed_ms // 1000 + self.offset).timetuple()

    def set_rtc(self, stamp):
        self.sets.append(stamp)
        self.set_at.append(self.clock.elapsed_ms)
        epoch = calendar.timegm(stamp[:3] + stamp[4:7])
        self.offset = epoch - self.base - self.clock.elapsed_ms // 1000
        self.valid = True

    def epoch(self, second, gsv=9, empty_lines=0):
        """One receiver epoch: RMC first, then GGA and GSV of the same second."""
        stamp = TestRmcClockConfirmation.utc(self.base + second)
        hms, dmy = stamp.strftime("%H%M%S"), stamp.strftime("%d%m%y")
        lines = [b"\r\n" * empty_lines + _wire(
            "GNRMC,%s.000,A,5000.000,N,00800.000,E,0,0,%s,,,A" % (hms, dmy))]
        lines.append(_wire("GNGGA,%s.000,5000.000,N,00800.000,E,1,12,0.9,100,M,47,M,," % hms))
        lines += [_wire("GPGSV,3,%d,12,%02d,30,100,40,%02d,31,101,41,%02d,32,102,42,%02d,33,103,43"
                        % (i % 3 + 1, i, i + 20, i + 40, i + 60)) for i in range(gsv)]
        return lines

    def bursts(self, seconds, spacing_ms=0, **kwargs):
        """Arrivals: each epoch starts 20 ms into its second."""
        arrivals = []
        for second in seconds:
            for index, line in enumerate(self.epoch(second, **kwargs)):
                arrivals.append((second * 1000 + 20 + index * spacing_ms, line))
        return arrivals

    async def run_loop(self, arrivals, end_ms, cost, capacity=16384):
        """Run the handler until ``end_ms``; ``cost(ms, elapsed)`` is each sleep's length.

        ``self.ages`` maps each RMC time to the age bounds the loop passed."""
        stop = asyncio.Event()
        uart = SimUART(self.clock, arrivals, capacity)

        class Queue:
            def put_nowait(self, data): return True
            def qsize(self): return 0

        async def schedule(ms):
            self.clock.advance(cost(ms, self.clock.elapsed_ms))
            if self.clock.elapsed_ms >= end_ms:
                stop.set()
            await asyncio.sleep(0)

        patches = (
            mock.patch.object(gnss.time, "ticks_ms", self.clock.ticks_ms),
            mock.patch.object(gnss.time, "ticks_diff", self.clock.ticks_diff),
            mock.patch.object(gnss.time, "gmtime", self.device_time),
            mock.patch.object(gnss, "clock_is_valid", lambda: self.valid),
            mock.patch.object(gnss, "RTC", return_value=mock.Mock(datetime=self.set_rtc)),
            mock.patch.object(gnss, "log"),
            mock.patch.object(gnss, "shutdown_event", stop),
            mock.patch.object(gnss.asyncio, "sleep_ms", schedule),
            mock.patch.object(gnss.field_recorder, "event",
                              side_effect=lambda *args: self.events.append(args)),
            mock.patch.object(gnss.field_recorder, "observe_nmea"),
            mock.patch.object(gnss.app, "update_fix"),
            mock.patch.object(gnss.app, "attach_gst"),
            mock.patch.object(gnss.app, "check_receiver_link"),
            mock.patch.object(gnss.app, "start_receiver_watch"),
            mock.patch.object(gnss.app, "note_uart_data"),
            mock.patch.object(state.app, "clock_steps", 0),
            mock.patch.dict(state.app.stats, {"crc_errors": 0, "queue_overflows": 0,
                                              "gga_parsed": 0}, clear=True),
            mock.patch.dict(gnss.CONFIG, {"uart_rxbuf_bytes": capacity}),
        )
        for patch in patches:
            patch.start()
        try:
            handler = gnss.GNSSHandler(Queue())
            handler.uart = uart
            sync = handler._sync_rmc_clock

            def spy(line, backlog, age):
                self.ages.setdefault(line.split(",")[1][:6], []).append(age)
                sync(line, backlog, age)

            handler._sync_rmc_clock = spy
            await asyncio.wait_for(handler.run(), 10)
            return dict(state.app.stats)
        finally:
            for patch in reversed(patches):
                patch.stop()

    def resyncs(self):
        return [event[1] for event in self.events if event[0] == "clock_resync"]

    def deltas(self):
        return [data["delta_s"] for data in self.resyncs()]

    @staticmethod
    def stalls(every_ms, length_ms, first_ms=500):
        """A cost function: a stall of ``length_ms`` once per ``every_ms``."""
        due = [first_ms]

        def cost(ms, elapsed):
            if elapsed >= due[0]:
                due[0] += every_ms
                return length_ms
            return max(ms, 1)
        return cost

    async def test_stalls_of_1_s_every_3_s_still_correct_a_real_offset(self):
        # Review R-22: no three consecutive fresh seconds ever occur here.
        self.offset = -7
        stats = await self.run_loop(self.bursts(range(0, 40)), 40000, self.stalls(3000, 1000))
        self.assertEqual(self.deltas(), [7])
        self.assertLessEqual(self.set_at[0], 6000)
        self.assertGreater(stats["clock_backlog_skips"], 0)
        self.assertLessEqual(self.resyncs()[0]["evidence_age_ms"], gnss.CLOCK_FRESH_MAX_AGE_MS)

    async def test_stalls_of_8_s_every_10_s_still_correct_a_real_offset(self):
        self.offset = -7
        await self.run_loop(self.bursts(range(0, 60)), 60000, self.stalls(10000, 8000))
        self.assertEqual(self.deltas(), [7])
        self.assertLessEqual(self.set_at[0], 25000)
        self.assertLessEqual(self.resyncs()[0]["evidence_span_ms"], gnss.CLOCK_CONFIRM_WINDOW_MS)

    async def test_old_bytes_released_after_a_full_buffer_drain_are_not_fresh(self):
        # Review r2: after a full ring buffer, an old RMC can still sit in the
        # FIFO/stash and become visible a few ms after the draining read,
        # after an empty any(). Its bound must stay unknown.
        filler = _wire("GPTXT,01,01,02," + "X" * 40)
        block = filler * (2048 // len(filler))
        block += b"\n" * (2048 - len(block))
        old = self.epoch(0, gsv=0)[0]                       # the RMC of second 0
        arrivals = [(100, block), (200, old)] + self.bursts(range(7, 15))

        def cost(ms, elapsed):
            return 6000 if elapsed < 100 and ms else max(ms, 1)

        stats = await self.run_loop(arrivals, 15000, cost, capacity=len(block))
        self.assertEqual(len(block), 2048)
        stamp = TestRmcClockConfirmation.utc(self.base).strftime("%H%M%S")
        self.assertEqual(self.ages[stamp], [-1])
        self.assertEqual(self.sets, [])
        self.assertGreaterEqual(stats["clock_backlog_skips"], 1)

    async def test_old_lines_paced_by_parse_stalls_never_step(self):
        # Review P1: three old RMCs (seconds 0-2) read at second 9, each behind
        # 15 empty lines, with a 1-s stall at every 16th-line yield. They are
        # parsed at seconds 10, 11, 12 with little or nothing behind them.
        arrivals = [(s * 1000 + 20, line) for s in range(3)
                    for line in self.epoch(s, gsv=0, empty_lines=15)[:1]]
        arrivals += self.bursts(range(13, 25))

        def cost(ms, elapsed):
            if elapsed < 100 and ms:
                return 9000                       # the event loop stalls first
            if ms == 0 and elapsed < 12500:
                return 1000                       # every yield stalls a second
            return max(ms, 1)

        stats = await self.run_loop(arrivals, 25000, cost)
        self.assertEqual(self.sets, [])
        self.assertEqual(self.deltas(), [])
        self.assertGreaterEqual(stats["clock_backlog_skips"], 3)

    async def test_full_same_epoch_burst_behind_rmc_still_corrects(self):
        # Review P2: RMC first and 630+ B of the same epoch behind it, read in
        # one 70-ms turn. The RTC is 7 s behind and must be corrected once.
        self.offset = -7
        arrivals = self.bursts(range(0, 8))
        stats = await self.run_loop(arrivals, 8000, lambda ms, elapsed: max(ms, 70))
        self.assertGreaterEqual(stats["nmea_backlog_max_bytes"], 630)
        self.assertEqual(self.deltas(), [7])
        self.assertEqual(stats.get("clock_backlog_skips", 0), 0)
        self.assertLessEqual(self.resyncs()[0]["evidence_age_ms"], gnss.CLOCK_FRESH_MAX_AGE_MS)

    async def test_idle_cadence_of_100_ms_still_corrects_backward(self):
        self.offset = 7
        arrivals = self.bursts(range(0, 8), spacing_ms=5)
        await self.run_loop(arrivals, 8000, lambda ms, elapsed: max(ms, 100))
        self.assertEqual(self.deltas(), [-7])

    async def test_steady_ten_second_backlog_never_steps(self):
        # 16 lines per epoch and one 1-s stall per 16-line yield: after a 10-s
        # stall the parser runs at exactly the arrival rate, 10 s behind.
        arrivals = self.bursts(range(0, 30), gsv=14)
        stalled = []

        def cost(ms, elapsed):
            if ms == 0 and elapsed >= 3000 and not stalled:
                stalled.append(elapsed)
                return 10000                      # one long stall at a yield
            return 1000 if ms == 0 else max(ms, 1)

        stats = await self.run_loop(arrivals, 45000, cost)
        self.assertEqual(self.sets, [])
        self.assertEqual(self.deltas(), [])
        self.assertGreaterEqual(stats["clock_backlog_skips"], 15)
        self.assertGreater(stats["nmea_backlog_max_bytes"], 9000)

    async def test_old_tail_of_an_overflowed_buffer_never_steps(self):
        # A 30-s stall overflows the 16 KiB driver buffer, which keeps the
        # oldest bytes. Its last lines have nothing behind them but are old.
        arrivals = self.bursts(range(0, 45))

        def cost(ms, elapsed):
            if 2000 <= elapsed < 2100 and ms:
                return 30000
            return max(ms, 1)

        stats = await self.run_loop(arrivals, 45000, cost)
        self.assertEqual(self.sets, [])
        self.assertEqual(self.deltas(), [])
        self.assertGreater(stats["clock_backlog_skips"], 0)

    async def test_tick_wrap_keeps_the_acquisition_bound(self):
        self.clock.ms = (1 << 30) - 1500
        self.offset = -7
        await self.run_loop(self.bursts(range(0, 8)), 8000, lambda ms, elapsed: max(ms, 70))
        self.assertEqual(self.deltas(), [7])
