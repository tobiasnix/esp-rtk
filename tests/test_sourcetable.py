# SPDX-License-Identifier: AGPL-3.0-only
"""Bounded provider metadata over fake streams; never a caster/device request."""
import asyncio
import contextlib
import json
import builtins
import sys
import types
import unittest
from unittest import mock
from support import cfg, net, state, web, FakeHttpWriter
import ntrip_source
from http_status_matrix_fixtures import _DeviceCase, request


@contextlib.contextmanager
def source_connection(connect):
    """Inject fake I/O even when the request owns a fresh lazy module import."""
    original = builtins.__import__
    changed = []
    async def adapter(host, port, started):
        return await connect(host, port)
    def load(name, *args, **kwargs):
        module = original(name, *args, **kwargs)
        if name == "ntrip_source" and not any(item[0] is module for item in changed):
            changed.append((module, module.open_connection))
            module.open_connection = adapter
        return module
    with mock.patch.object(builtins, "__import__", side_effect=load):
        try:
            yield
        finally:
            for module, previous in changed:
                module.open_connection = previous


def record(note="provider frame suggestion", mount="TEST", extra=""):
    return ("STR;" + mount + ";station;RTCM 3;1077;2;GPS;network;XXX;0;0;1;1;generator;none;B;N;1000;"
            + extra + note + "\r\n").encode()


def response(body, framing="length"):
    if framing == "source":
        return b"SOURCETABLE 200 OK\r\n\r\n" + body
    head = b"HTTP/1.1 200 OK\r\nContent-Type: gnss/sourcetable\r\n"
    if framing == "chunked":
        chunks = [body[i:i+7] for i in range(0, len(body), 7)]
        return head + b"Transfer-Encoding: chunked\r\n\r\n" + b"".join(
            ("%x;test=\"value\"\r\n" % len(c)).encode() + c + b"\r\n" for c in chunks
            ) + b"0;done=yes\r\nX-Meta: discarded\r\n\r\n"
    return head + (b"Content-Length: %d\r\n" % len(body) if framing == "length" else b"") + b"\r\n" + body


class Reader:
    def __init__(self, data, fragment=256):
        self.data, self.fragment, self.requests = data, fragment, []

    async def read(self, n):
        self.requests.append(n)
        n = min(n, self.fragment)
        result, self.data = self.data[:n], self.data[n:]
        return result


class Writer:
    def __init__(self):
        self.data, self.closed, self.waited = b"", False, False

    def write(self, data):
        self.data += data

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.waited = True


class ConnectorTests(unittest.TestCase):
    def test_socket_owned_before_stream_on_each_failure_and_cancel(self):
        async def run():
            for phase in ("dns", "blocking", "refused", "connect_memory", "stream_memory", "cancel", "ready"):
                created, entered = [], asyncio.Event()
                class Socket:
                    closed = False
                    def setblocking(self, value):
                        if phase == "blocking":
                            raise OSError(5)
                    def connect(self, address):
                        if phase == "refused":
                            raise OSError(111)
                        if phase == "connect_memory":
                            raise MemoryError
                        raise OSError(115)
                    def close(self):
                        self.closed = True
                def dns(*args):
                    if phase == "dns":
                        raise OSError(5)
                    return [(2, 1, 0, "", ("synthetic.invalid", 2101))]
                def allocate(*args):
                    value = Socket()
                    created.append(value)
                    return value
                def stream(sock):
                    if phase == "stream_memory":
                        raise MemoryError
                    return types.SimpleNamespace(s=sock)
                async def ready(sock):
                    entered.set()
                    if phase == "cancel":
                        await asyncio.sleep(100)
                fake = types.SimpleNamespace(SOCK_STREAM=1, getaddrinfo=dns, socket=allocate)
                with mock.patch.dict(sys.modules, socket=fake), \
                        mock.patch.object(ntrip_source.asyncio, "StreamReader", side_effect=stream), \
                        mock.patch.object(ntrip_source, "_write_ready", side_effect=ready):
                    task = asyncio.create_task(ntrip_source.open_connection("synthetic.invalid", 2101,
                                                                           net.time.ticks_ms()))
                    if phase == "cancel":
                        await entered.wait()
                        task.cancel()
                    if phase == "ready":
                        reader, writer = await task
                        self.assertIs(reader, writer)
                        self.assertFalse(writer.s.closed)
                        writer.s.close()
                    else:
                        with self.assertRaises((OSError, MemoryError, asyncio.CancelledError)):
                            await task
                self.assertTrue(all(sock.closed for sock in created), phase)
                self.assertEqual(len(created), 0 if phase == "dns" else 1)
        asyncio.run(run())

    def test_deadline_after_dns_allocates_nothing(self):
        async def run():
            fake = types.SimpleNamespace(SOCK_STREAM=1, getaddrinfo=mock.Mock(return_value=[(2, 1, 0, "", ())]),
                                         socket=mock.Mock())
            with mock.patch.dict(sys.modules, socket=fake), \
                    mock.patch.object(net.time, "ticks_ms", return_value=12000):
                with self.assertRaisesRegex(ValueError, "timeout"):
                    await ntrip_source.open_connection("synthetic.invalid", 2101, 0)
                fake.socket.assert_not_called()
        asyncio.run(run())


class SourceTests(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.dict(cfg.CONFIG), mock.patch.dict(state.app.stats),
                      mock.patch.object(cfg, "_NTRIP_TRIAL_SOURCE"),
                      mock.patch.object(state.app, "identity", {})):
            patch.start()
            self.addCleanup(patch.stop)
        cfg.CONFIG.update(ntrip_enabled=True, ntrip_host="provider.invalid", ntrip_port=2101,
                          ntrip_mount="TEST", ntrip_user="synthetic-user", ntrip_pass="synthetic-password",
                          ntrip_fallback_user="", ntrip_fallback_pass="", wifi_pass="", ap_pass="",
                          wifi_networks=[])

    def parse(self, data, fragment=256):
        reader = Reader(data, fragment)
        result = asyncio.run(ntrip_source.read_table(reader, net.time.ticks_ms(), "TEST", cfg.CONFIG, state.app.identity or {}))
        self.assertLessEqual(max(reader.requests), 256)
        return result

    def test_framing_fragmentation_quotes_extensions_and_provider_provenance(self):
        body = record('"Unknown; provider datum"', extra="extension;") + b"ENDSOURCETABLE\r\n"
        for framing in ("length", "chunked", "source", "close"):
            for fragment in (1, 2, 7, 256):
                with self.subTest(framing=framing, fragment=fragment):
                    result = self.parse(response(body, framing), fragment)
                    self.assertEqual(result["note"], '"Unknown; provider datum"')
                    self.assertEqual(result["state"], "available")

    def test_no_inference_missing_none_unrelated_mount_and_exact_match(self):
        for body, code in ((record("none"), None), (record("", "TEST"), None),
                           (record("ITRF2020", "TEST2"), "mount_not_found"),
                           (record("ETRS89", "test"), "mount_not_found")):
            view = self.parse(response(body + b"ENDSOURCETABLE\n"))
            self.assertIsNone(view["note"])
            self.assertEqual(view["error"], code)

    def test_redaction_precedes_retention_and_unicode_truncation(self):
        for secret in (cfg.CONFIG["ntrip_user"], cfg.CONFIG["ntrip_pass"],
                       net.ubinascii.b2a_base64(b"synthetic-user:synthetic-password").strip().decode()):
            result = self.parse(response(record("x" * 300 + secret) + b"ENDSOURCETABLE\n"))
            self.assertIsNone(result["note"])
            self.assertTrue(result["redacted"])
        result = self.parse(response(record("€" * 100) + b"ENDSOURCETABLE\n"), 1)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["note"].encode()), 256)
        self.assertEqual(result["note"], "€" * 85)

    def test_negative_framing_terminal_chunk_and_record_cases(self):
        body = record() + b"ENDSOURCETABLE\n"
        chunked = response(body, "chunked")
        cases = [chunked[:-3], chunked.replace(b"0;done=yes", b"z;done=yes"),
                 chunked.replace(b"X-Meta: discarded", b"Content-Length: 0"),
                 chunked.replace(b"7;test=", b"7g;test=", 1),
                 response(body).replace(b"gnss/sourcetable", b"text/html"),
                 response(body).replace(b"200 OK", b"302 Redirect"),
                 response(body).replace(b"Content-Length:", b"Transfer-Encoding: chunked\r\nContent-Length:"),
                 response(body)[:-1], response(record()),
                 response(record() + record() + b"ENDSOURCETABLE\n"),
                 response(record("x" * 2200) + b"ENDSOURCETABLE\n"),
                 response(record("bad\x00text") + b"ENDSOURCETABLE\n"),
                 response(record().replace(b"provider", b"\xff") + b"ENDSOURCETABLE\n"),
                 b"HTTP/1.1 200 OK\r\nX:" + b"x" * 513 + b"\r\n\r\n",
                 response(body).replace(b"Content-Length:", b"Content-Encoding: gzip\r\nContent-Length:")]
        for data in cases:
            with self.subTest(case=cases.index(data)), self.assertRaises(ValueError):
                self.parse(data, 2)

    def test_chunk_extensions_status_and_trailer_strict_syntax(self):
        body = record() + b"ENDSOURCETABLE\n"
        source = response(body, "chunked")
        valid = source.replace(b'test="value"', b'test="escaped\\\"quote\\\\end";bare;other=token')
        self.assertEqual(self.parse(valid, 1)["state"], "available")
        for bad in (b'test="value', b'test="dangling\\', b'=value', b'test=',
                    b'test="closed"junk', b'test=invalid value', b';'):
            with self.subTest(extension=bad), self.assertRaises(ValueError):
                self.parse(source.replace(b'test="value"', bad), 1)
        for bad in (b": empty", b"Bad Name: value", b"Bad\tName: value", b"No colon"):
            with self.subTest(trailer=bad), self.assertRaises(ValueError):
                self.parse(source.replace(b"X-Meta: discarded", bad), 1)
        for bad in (b"200 OK\x00bad", b"200 OK\x7fbad", b"200 OK\tbad"):
            with self.subTest(status=bad), self.assertRaises(ValueError):
                self.parse(source.replace(b"200 OK", bad), 1)

    def test_large_table_over_old_limits_streams_to_matching_entry(self):
        body = record(mount="OTHER") * 1100 + record() + b"ENDSOURCETABLE\n"
        self.assertGreater(len(body), 65536)
        self.assertEqual(self.parse(response(body))["state"], "available")

    def test_record_wire_and_cooperative_time_limits(self):
        for data in (response(b"CAS;ignored\n" * 8193),
                     b"SOURCETABLE 200 OK\r\n\r\n" + b"x" * (1048576 + 1)):
            with self.assertRaises(ValueError):
                self.parse(data)
        with mock.patch.object(net.time, "ticks_ms", return_value=12000):
            with self.assertRaisesRegex(ValueError, "timeout"):
                asyncio.run(ntrip_source.read_table(Reader(response(record())), 0, "TEST", cfg.CONFIG, {}))

    def client(self):
        return net.NtripClient(None)

    def test_lookup_closes_socket_and_does_not_touch_correction_state(self):
        async def run():
            client, writer = self.client(), Writer()
            before = dict(state.app.stats)
            body = record("<b>provider only</b>") + b"ENDSOURCETABLE\n"
            async def connect(host, port):
                self.assertEqual((host, port), ("provider.invalid", 2101))
                return Reader(response(body, "chunked"), 3), writer
            with source_connection(connect), \
                    mock.patch.object(state.app, "uptime_seconds", return_value=0):
                view = await client.read_sourcetable("primary")
            self.assertEqual(view["age_sec"], 0)
            self.assertIsNone(view["frame"])
            self.assertEqual(view["source"], "ntrip_str.misc")
            self.assertEqual(view["note"], "<b>provider only</b>")
            self.assertTrue(writer.closed and writer.waited)
            self.assertTrue(writer.data.startswith(b"GET / HTTP/1.0\r\n"))
            self.assertNotIn(b"GGA", writer.data)
            self.assertEqual(state.app.stats, before)
            self.assertIsNone(client.rtcm.valid_msm_ms)
            self.assertIsNone(client._attempt_writer)
            with mock.patch.object(state.app, "uptime_seconds", return_value=23):
                self.assertEqual(client.sourcetable_view()["age_sec"], 23)
        asyncio.run(run())

    def test_concurrent_busy_reload_aba_and_external_cancellation(self):
        async def run(cancel):
            client, writer, entered = self.client(), Writer(), asyncio.Event()
            class Slow:
                async def read(self, n):
                    entered.set()
                    await asyncio.sleep(100)
            async def connect(*args):
                return Slow(), writer
            with source_connection(connect):
                task = asyncio.create_task(client.read_sourcetable("primary"))
                await entered.wait()
                with self.assertRaisesRegex(ValueError, "sourcetable_busy"):
                    await client.read_sourcetable("primary")
                if cancel:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    old = cfg.CONFIG["ntrip_host"]
                    cfg.CONFIG["ntrip_host"] = "other.invalid"
                    client.reload()
                    cfg.CONFIG["ntrip_host"] = old
                    result = await task
                    self.assertEqual(result["error"], "configuration_changed")
                self.assertTrue(writer.closed and writer.waited)
                self.assertIsNone(client.sourcetable_view())
                self.assertIsNone(client._source_task)
        asyncio.run(run(False))
        asyncio.run(run(True))

    def test_lookup_failure_closes_and_reports_no_provider_exception_text(self):
        async def run():
            for failure in ("drain", "read"):
                writer, reader = Writer(), Reader(b"")
                async def broken(*args):
                    raise OSError("private provider content")
                setattr(writer if failure == "drain" else reader, failure, broken)
                async def connect(*args):
                    return reader, writer
                with source_connection(connect):
                    view = await self.client().read_sourcetable("primary")
                self.assertEqual(view["error"], "lookup_failed")
                self.assertNotIn("private provider content", json.dumps(view))
                self.assertTrue(writer.closed and writer.waited)
        asyncio.run(run())

    def test_owned_lazy_import_evicted_but_foreign_module_preserved(self):
        async def run(foreign):
            saved = sys.modules.pop("ntrip_source", None)
            if foreign:
                sys.modules["ntrip_source"] = saved
            try:
                async def connect(*args):
                    return Reader(response(record() + b"ENDSOURCETABLE\n")), Writer()
                with source_connection(connect):
                    self.assertEqual((await self.client().read_sourcetable("primary"))["state"], "available")
                self.assertIs(sys.modules.get("ntrip_source"), saved if foreign else None)
            finally:
                if saved is not None:
                    sys.modules["ntrip_source"] = saved
        asyncio.run(run(False))
        asyncio.run(run(True))

    def test_import_and_parser_memory_failure_fail_closed_and_release_owner(self):
        original = builtins.__import__
        def refuse(name, *args, **kwargs):
            if name == "ntrip_source":
                raise MemoryError
            return original(name, *args, **kwargs)
        async def run():
            client = self.client()
            with mock.patch.object(builtins, "__import__", side_effect=refuse), \
                    mock.patch.object(ntrip_source, "open_connection") as connect:
                result = await client.read_sourcetable("primary")
            self.assertEqual(result["error"], "lookup_failed")
            connect.assert_not_called()
            self.assertIsNone(client._source_task)
            writer = Writer()
            async def connect(*args):
                return Reader(b""), writer
            with source_connection(connect), \
                    mock.patch.object(ntrip_source, "read_table", side_effect=MemoryError):
                result = await client.read_sourcetable("primary")
            self.assertEqual(result["error"], "lookup_failed")
            self.assertTrue(writer.closed and writer.waited)
            self.assertIsNone(client._source_task)
        asyncio.run(run())

    def test_supported_long_credentials_and_close_failure_do_not_skip_final_cleanup(self):
        async def run():
            cfg.CONFIG["ntrip_pass"] = "p" * 4096
            writer = Writer()
            def fail_close():
                raise OSError("close")
            writer.close = fail_close
            async def connect(*args):
                return Reader(response(record("provider hint") + b"ENDSOURCETABLE\n")), writer
            client = self.client()
            with source_connection(connect):
                value = await client.read_sourcetable("primary")
            self.assertEqual(value["state"], "available")
            self.assertTrue(writer.waited)
            self.assertIsNone(client._source_task)
            encoded = net.ubinascii.b2a_base64((cfg.CONFIG["ntrip_user"] + ":" + cfg.CONFIG["ntrip_pass"]).encode()).strip()
            self.assertIn(encoded, writer.data)
        asyncio.run(run())

    def test_cache_role_stays_primary_when_runtime_falls_back_and_wall_time_jumps(self):
        async def run():
            async def connect(*args):
                return Reader(response(record() + b"ENDSOURCETABLE\n")), Writer()
            client = self.client()
            with source_connection(connect), \
                    mock.patch.object(state.app, "uptime_seconds", return_value=0):
                await client.read_sourcetable("primary")
            state.app.stats["ntrip_endpoint"] = "fallback"
            with mock.patch.object(state.app, "uptime_seconds", return_value=30), \
                    mock.patch.object(net.time, "time", return_value=-100000):
                view = client.sourcetable_view()
            self.assertEqual((view["endpoint"], view["age_sec"]), ("primary", 30))
            cfg.CONFIG["ntrip_host"] = "changed.invalid"
            self.assertIsNone(client.sourcetable_view())
        asyncio.run(run())

    def test_unconfigured_endpoint_and_views_never_import_or_fetch(self):
        async def run():
            client = self.client()
            with mock.patch.object(builtins, "__import__", wraps=builtins.__import__) as imported, \
                    mock.patch.object(ntrip_source, "open_connection") as connect:
                self.assertIsNone(client.sourcetable_view())
                with self.assertRaisesRegex(ValueError, "endpoint_unavailable"):
                    await client.read_sourcetable("unknown")
                self.assertNotIn("ntrip_source", [call.args[0] for call in imported.call_args_list])
                connect.assert_not_called()
        asyncio.run(run())

    def test_slow_drip_clock_deadline_and_tick_wrap(self):
        async def run():
            class ClockReader(Reader):
                async def read(self, n):
                    clock[0] += 1000
                    return await super().read(n)
            clock = [0]
            with mock.patch.object(net.time, "ticks_ms", side_effect=lambda: clock[0]):
                with self.assertRaisesRegex(ValueError, "timeout"):
                    await ntrip_source.read_table(ClockReader(response(record()), 1), 0, "TEST", cfg.CONFIG, {})
            with mock.patch.object(net.time, "ticks_ms", return_value=4), \
                    mock.patch.object(net.time, "ticks_diff", return_value=14):
                view = await ntrip_source.read_table(Reader(response(record() + b"ENDSOURCETABLE\n")),
                                                     1073741814, "TEST", cfg.CONFIG, {})
                self.assertEqual(view["state"], "available")
        asyncio.run(run())


class SourceHttpTests(_DeviceCase):
    def test_authenticated_role_validation_and_no_target_overrides(self):
        async def run():
            client = mock.Mock()
            client.read_sourcetable = mock.AsyncMock(return_value={"frame": None})
            with mock.patch.dict(web._instances, ntrip=client), \
                    mock.patch.object(web, "_admin_allowed", return_value=True):
                for supplied in ({}, {"endpoint": []}, {"endpoint": "other"},
                                 {"endpoint": "primary", "host": "injected.invalid"}):
                    writer = FakeHttpWriter()
                    await web._handle_sourcetable_request(writer, "POST", json.dumps(supplied).encode(), False, {})
                    self.assertIn(b"400 Bad Request", bytes(writer.buf))
                client.read_sourcetable.assert_not_called()
                writer = FakeHttpWriter()
                await web._handle_sourcetable_request(writer, "POST", b'{"endpoint":"primary"}', False, {})
                client.read_sourcetable.assert_awaited_once_with("primary")
        asyncio.run(run())

    def test_get_and_head_cannot_fetch(self):
        for method in ("GET", "HEAD"):
            self.assertEqual(request(method, "/api/ntrip/sourcetable")[0], 405)

    def test_private_module_is_not_an_http_asset(self):
        self.assertEqual(request("GET", "/ntrip_source.py")[0], 404)
