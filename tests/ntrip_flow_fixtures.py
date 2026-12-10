# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for ntrip flow; no test discovery or device access."""

import support
import asyncio
import contextlib
import time
import types
import unittest
from unittest import mock
from support import net, cfg, gnss, state, FakeUART
from fakes import SUNDAY_0001
from uart_tx_fixtures import frame

JUMP_26Y_MS = 820_540_800_000  # 9497 days


INVALID_CLOCK = (2000, 1, 1, 0, 1, 0, 5, 1)       # before NTP/RMC sync


EXPECTED_EVENTS_FOR_FIVE_FAILED_ATTEMPTS = 25


SCRIPT_500 = {"headers": [b"ICY 500 Internal Server Error\r\n"]}


IDLE_WITHOUT_DATA = {"chunks": [(5000, asyncio.TimeoutError())] * 2}   # with idle_timeout=10


FALLBACK = {"ntrip_fallback_host": "fallback.invalid", "ntrip_fallback_mount": "FB"}


NEW = {"ntrip_host": "new.invalid", "ntrip_mount": "NEW"}


OTHER_FALLBACK = {"ntrip_fallback_host": "other.invalid", "ntrip_fallback_mount": "FB2"}


A = frame(20)


B = frame(8, 0x42)


C = frame(5, 0x43)


TX_COUNTERS = ("uart_writes", "uart_bytes", "uart_short_writes", "uart_write_ms",
               "uart_write_max_ms", "uart_dropped_bytes", "uart_commands_sent",
               "uart_commands_deferred", "uart_commands_dropped", "uart_command_wait_max_ms")


class NtripFlowFixture(unittest.IsolatedAsyncioTestCase):
    async def run_caster(self, *, require_gga=True, chunks=None, clock_start=100000,
                         uart_delay=0, uart_accept=None, on_uart_sleep=None, gga_delay=0,
                         sentence="$GNGGA,synthetic", gga_interval=10, gga_source=None,
                         fail_gga=False, idle_timeout=60, wall_jump_per_read=0,
                         extra_config=None, gmtime=SUNDAY_0001,
                         dns_delay=0, dns_sleep=0.0, connect_delay=0, connect_sleep=0.0,
                         addrinfo=None, resolve_error=None, connect_error=None,
                         backoffs=None, record_events=True, attempts=None, stop_when=None,
                         supervised=False, on_read=None, wifi_up=True, on_block=None,
                         writer_style="cpython", backlog=None):
        """Run the real client against a scripted caster.

        Without attempts, one connection serves chunks and the end of the chunks sets stop.
        With attempts, every connect takes the next script once, at its start (keys
        connect_sleep, connect_error, stop_first, request_error, headers, chunks, block,
        block_end); an exhausted chunk list reads as EOF without stop.
        stop_when is checked on every patched asyncio.sleep; supervised runs the client
        under state.supervise (without relying on its restart delay). on_read(n) runs at
        the start of every read with its number over all connections; a callable entry in
        a script's headers runs at that readline, which then returns the next entry. Hooks
        may change cfg.CONFIG (restored afterwards) and call self.client.reload().

        block ("request_drain", "status_line", "read" once the chunks are used up,
        "gga_drain") makes that operation wait until the connection is closed; on_block
        runs soon after it starts waiting. The close then ends it with block_end:
        "oserror" (default) or "eof" (b"" from readline/read). backlog (bytes) is a caster
        backlog already waiting in the socket: every read returns at most its size argument
        from it, as a real socket does, and the drained backlog ends the run like the end of
        the chunks. writer_style "cpython"
        closes with Writer.close(); with "micropython", Writer.close() is a no-op and only
        Writer.s.close() closes (as wait_closed() does). Once closed, every further
        read/readline/drain raises OSError(9). A block not closed within 1 s real time
        is noted in self.unclosed_blocks and raises asyncio.TimeoutError.

        The client writes through a real gnss.UartTx (self.tx). uart_accept has one entry
        per uart.write call: a number of bytes taken, None = all, an exception = raise it;
        exhausted = all. The list itself is used, not a copy, so a hook can change what the
        UART takes from then on. Only taken bytes reach the wire (b"".join(delivered),
        receiver commands included). net.asyncio.sleep_ms (the UartTx waits; sleep stays
        the backoff) advances the clock by ms, then runs on_uart_sleep(n) with its number
        over the whole run, before the pump of that step."""
        if backoffs is None:
            backoffs = 1000 if stop_when is not None else 1
        # The fake getaddrinfo really blocks the loop; that is not a debug-mode finding here.
        asyncio.get_running_loop().slow_callback_duration = 1.0
        stop = asyncio.Event()
        wifi = asyncio.Event()
        if wifi_up:
            wifi.set()
        clock = [clock_start]
        reads = [0]
        wall_offset = [0]
        writes = []
        delivered = []
        chunks = list(chunks or [])
        pending = [backlog]
        attempts = None if attempts is None else list(attempts)
        self.wifi = wifi
        self.clock = clock
        self.writes = writes
        self.connect_clocks = []    # harness clock at every connect
        self.states = []        # every app.set_ntrip_state argument
        self.state_codes = []   # (state, last_ntrip_error_code) at every set_ntrip_state
        self.beats = []         # harness clock at every app.beat("ntrip")
        self.events = []        # (kind, data, stats snapshot) from field_recorder.event
        self.snapshots = []     # app.stats["ntrip_substate"] at the start of every read
        self.resolved = []      # (host, port) handed to getaddrinfo
        self.connected = []     # (host, port) handed to open_connection
        self.resets = []        # RtcmCounter.reset_stream calls, with the counts at that time
        self.connect_times = []     # time.monotonic() at every connect start
        self.closes = []        # per connection: {"calls": close calls, "phase": flow phase at the first}
        self.unclosed_blocks = []   # scripted blocks that no close ended
        original_reset = net.RtcmCounter.reset_stream

        def spy_reset(counter):
            self.resets.append(dict(counter.counts))
            original_reset(counter)

        def record_event(kind, data=None):
            self.events.append((kind, data, {
                key: net.app.stats.get(key) for key in
                ("ntrip_retries", "last_ntrip_error_code", "ntrip_substate",
                 "ntrip_backoff_sec")}))

        original_set_ntrip_state = net.app.set_ntrip_state
        original_beat = net.app.beat

        def spy_set_ntrip_state(value):
            self.states.append(value)
            self.state_codes.append((value, net.app.stats.get("last_ntrip_error_code")))
            original_set_ntrip_state(value)

        def spy_beat(name):
            if name == "ntrip":
                self.beats.append(clock[0])
            original_beat(name)

        self_outer = self

        class Connection:
            """What a connection's Reader and Writer share: its script and its close."""

            def __init__(self, script):
                self.script = script or {}
                self.closed = asyncio.Event()
                self.record = {"calls": 0, "phase": None}
                self_outer.closes.append(self.record)

            def close(self, closing):
                if not self.record["calls"]:
                    self.record["phase"] = self_outer.client._flow["phase"]
                self.record["calls"] += 1
                if closing:
                    self.closed.set()

            def check_open(self):
                if self.closed.is_set():
                    raise OSError(9, "closed")

            def blocks(self, operation):
                return self.script.get("block") == operation

            async def blocked(self, operation):
                if on_block is not None:
                    asyncio.get_running_loop().call_soon(on_block)
                try:
                    await asyncio.wait_for(self.closed.wait(), 1.0)
                except asyncio.TimeoutError:
                    self_outer.unclosed_blocks.append(operation)
                    raise
                if self.script.get("block_end", "oserror") == "oserror":
                    raise OSError(9, "closed")
                return b""

        class ScriptedReader:
            def __init__(self, connection):
                self.connection = connection
                script = connection.script
                self.scripted = attempts is not None
                self.headers = list(script.get("headers", [b"ICY 200 OK\r\n", b"\r\n"]))
                self.chunks = list(script.get("chunks", [])) if self.scripted else chunks
                self.lines = 0

            async def readline(self):
                self.connection.check_open()
                self.lines += 1
                if self.lines == 1 and self.connection.blocks("status_line"):
                    return await self.connection.blocked("status_line")
                line = self.headers.pop(0)
                if callable(line):
                    line()
                    line = self.headers.pop(0)
                if isinstance(line, BaseException):
                    raise line
                return line

            async def read(self, size):
                self.connection.check_open()
                reads[0] += 1
                if on_read is not None:
                    on_read(reads[0])
                wall_offset[0] += wall_jump_per_read
                self_outer.snapshots.append(net.app.stats.get("ntrip_substate"))
                if require_gga:
                    if len([v for v in writes if v.startswith(b"$GNGGA")]) < 2:
                        clock[0] += 5000
                        if clock[0] - clock_start >= 30000:
                            stop.set()
                        raise asyncio.TimeoutError
                    stop.set()
                    return b"corrections-after-gga"
                if pending[0] is not None:
                    data, pending[0] = pending[0][:size], pending[0][size:]
                    if data:
                        return data
                    pending[0] = None
                if not self.chunks:
                    if self.connection.blocks("read"):
                        return await self.connection.blocked("read")
                    if not self.scripted:
                        stop.set()
                    return b""
                delay, data = self.chunks.pop(0)
                clock[0] += delay
                if isinstance(data, BaseException):
                    raise data
                return data

        class ResponseWriter:
            def __init__(self, connection):
                self.connection = connection
                self.request_error = connection.script.get("request_error")
                if writer_style == "micropython":
                    # Stream.close() of MicroPython 1.28 is a no-op; the socket closes.
                    self.s = types.SimpleNamespace(close=lambda: connection.close(True))

            def write(self, data):
                writes.append(bytes(data))

            async def drain(self):
                self.connection.check_open()
                if writes[-1].startswith(b"GET "):
                    if self.request_error is not None:
                        raise self.request_error
                    if self.connection.blocks("request_drain"):
                        await self.connection.blocked("request_drain")
                if writes[-1].startswith(b"$GNGGA"):
                    if self.connection.blocks("gga_drain"):
                        await self.connection.blocked("gga_drain")
                    clock[0] += gga_delay
                    if fail_gga:
                        raise OSError("synthetic GGA send failure")

            def close(self):
                self.connection.close(writer_style == "cpython")

            async def wait_closed(self):
                if writer_style == "micropython":
                    self.s.close()

        class UART(FakeUART):
            def write(self, data):
                clock[0] += uart_delay
                step = accept.pop(0) if accept else None
                if isinstance(step, BaseException):
                    raise step
                taken = len(data) if step is None else min(step, len(data))
                if taken:
                    delivered.append(bytes(data[:taken]))
                return taken

        def getaddrinfo(host, port, *args):
            clock[0] += dns_delay
            time.sleep(dns_sleep)       # a real blocking call, as on the device
            self.resolved.append((host, port))
            if resolve_error is not None:
                raise resolve_error
            return [(2, 1, 0, "", ("192.0.2.10", port))] if addrinfo is None else addrinfo

        async def connect(host, port):
            self.connect_times.append(time.monotonic())
            self.connect_clocks.append(clock[0])
            clock[0] += connect_delay
            self.connected.append((host, port))
            # Taken once, at the start, and kept: a connect that its deadline cancels
            # must not leave its script to the next attempt.
            script = attempts.pop(0) if attempts else None
            sleep = connect_sleep if script is None else script.get("connect_sleep", connect_sleep)
            await asyncio.sleep(sleep)      # the real asyncio, not net.asyncio.sleep
            if connect_error is not None:
                raise connect_error
            if attempts is None:
                connection = Connection(None)
                return ScriptedReader(connection), ResponseWriter(connection)
            if script is None:
                stop.set()
                raise OSError("no scripted attempt")
            if script.get("stop_first"):
                stop.set()
            if script.get("connect_error") is not None:
                raise script["connect_error"]
            connection = Connection(script)
            return ScriptedReader(connection), ResponseWriter(connection)

        backoff_calls = [0]

        async def backoff(seconds):
            clock[0] += int(seconds * 1000)
            backoff_calls[0] += 1
            if backoff_calls[0] >= backoffs:
                stop.set()
            if stop_when is not None and stop_when():
                stop.set()

        accept = [] if uart_accept is None else uart_accept
        uart_sleeps = [0]

        async def uart_sleep(ms):
            clock[0] += ms
            uart_sleeps[0] += 1
            if on_uart_sleep is not None:
                on_uart_sleep(uart_sleeps[0])
            await asyncio.sleep(0)          # the real asyncio, not net.asyncio.sleep

        def spies_and_supervisor():
            # One stack: a single with statement allows at most 20 nested blocks.
            stack = contextlib.ExitStack()
            stack.enter_context(mock.patch.object(net.asyncio, "sleep_ms", uart_sleep))
            stack.enter_context(mock.patch.object(gnss, "log"))     # UartTx log lines
            stack.enter_context(mock.patch.dict(net.app.heartbeat, {}, clear=True))
            stack.enter_context(mock.patch.object(net.app, "set_ntrip_state", spy_set_ntrip_state))
            stack.enter_context(mock.patch.object(net.app, "beat", spy_beat))
            if supervised:
                stack.enter_context(mock.patch.object(state, "shutdown_event", stop))
                stack.enter_context(support.patch_module_global("state", "log"))
            return stack

        period = 1 << 30
        with mock.patch.dict(cfg.CONFIG, {
                "ntrip_enabled": True, "ntrip_host": "caster.invalid",
                "ntrip_mount": "SYNTHETIC", "ntrip_user": "", "ntrip_pass": "",
                "ntrip_fallback_host": "", "ntrip_gga_interval_sec": gga_interval,
                "ntrip_idle_timeout_sec": idle_timeout, "ntrip_read_timeout_sec": 5,
                **(extra_config or {})}), \
                mock.patch.object(net.time, "gmtime", return_value=gmtime), \
                (mock.patch.object(net.field_recorder, "event", side_effect=record_event)
                 if record_events else contextlib.nullcontext()), \
                mock.patch.object(net, "socket", types.SimpleNamespace(
                    getaddrinfo=getaddrinfo, SOCK_STREAM=1), create=True), \
                mock.patch.object(net.RtcmCounter, "reset_stream", spy_reset), \
                mock.patch.dict(net.app.stats, {"ntrip_bytes": 0, "ntrip_gga_sent": 0,
                                              "ntrip_retries": 0, "task_restarts": 0},
                                clear=True), \
                spies_and_supervisor(), \
                mock.patch.object(net, "shutdown_event", stop), \
                mock.patch.object(net.app, "wifi_connected_event", wifi), \
                mock.patch.object(net.app, "gga_for_caster",
                                  gga_source or (lambda now_ms=None: sentence)), \
                mock.patch.object(net.asyncio, "open_connection", connect), \
                mock.patch.object(net.asyncio, "sleep", backoff), \
                mock.patch.object(net.time, "time", lambda: (clock[0] + wall_offset[0]) // 1000), \
                mock.patch.object(net.time, "ticks_ms", lambda: clock[0] % period), \
                mock.patch.object(net.time, "ticks_diff",
                                  lambda a, b: (a - b + period // 2) % period - period // 2), \
                mock.patch.object(net, "log") as net_log, mock.patch.object(net.app, "log_error"):
            self.net_log = net_log
            self.tx = gnss.UartTx(UART())
            client = net.NtripClient(self.tx)
            self.client = client
            try:
                if supervised:
                    await asyncio.wait_for(state.supervise("ntrip", client.run), 2)
                else:
                    await asyncio.wait_for(client.run(), 2)
            finally:
                self.final_stats = dict(net.app.stats)     # also when run() raises
            flow = client.flow_summary() if hasattr(client, "flow_summary") else None
            stats = dict(net.app.stats)
            return delivered, writes, stats, flow
    def substate_events(self):
        return [(data["previous"], data["state"], data["epoch_age_sec"])
                for kind, data, _ in self.events if kind == "ntrip_substate"]
    def end_events(self):
        return [(data, snapshot) for kind, data, snapshot in self.events if kind == "ntrip_end"]
    def reload_end_snapshots(self):
        return [snapshot for data, snapshot in self.end_events() if data["reason"] == "reload"]
    def _sample_once(self, client):
        with mock.patch.object(client.rtcm, "epoch_age_ms", wraps=client.rtcm.epoch_age_ms) as age:
            client.machine.update_stale(500_000)
        self.assertEqual(age.call_count, 1)
        self.assertEqual(net.app.stats["ntrip_substate"], "stale")
        net.app.stats["ntrip_substate"] = None
    def errors(self):
        return [d for k, d, _ in self.events if k == "ntrip_error"]
    def backoff_delays(self):
        return [d["delay_sec"] for k, d, _ in self.events if k == "ntrip_backoff"]
    def backoff_snapshots(self):
        return [snapshot for k, _, snapshot in self.events if k == "ntrip_backoff"]
    def hosts(self):
        return [host for host, _ in self.resolved]
    def first(self):
        return [d for k, d, _ in self.events if k == "ntrip_first_data"]


__all__ = [
    'A',
    'B',
    'C',
    'EXPECTED_EVENTS_FOR_FIVE_FAILED_ATTEMPTS',
    'FALLBACK',
    'IDLE_WITHOUT_DATA',
    'INVALID_CLOCK',
    'JUMP_26Y_MS',
    'NEW',
    'NtripFlowFixture',
    'OTHER_FALLBACK',
    'SCRIPT_500',
    'TX_COUNTERS',
]
