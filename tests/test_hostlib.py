# SPDX-License-Identifier: AGPL-3.0-only
"""Host authentication and benchmark helpers use only recording transports."""

import host_fakes
import asyncio
import ast
from pathlib import Path
import io
import json
import os
import socket
import sys
import types
import unittest
from unittest import mock

import hostlib
import nmea
import rawrepl
import status


class BenchmarkLifecycleTests(unittest.TestCase):
    def test_interrupted_run_cleans_only_its_prefix_and_preserves_original_interrupt(self):
        interrupted = KeyboardInterrupt()
        runner = mock.Mock(side_effect=[interrupted, b""])
        with self.assertRaises(KeyboardInterrupt) as caught:
            hostlib.run_benchmark("benchmark", port="/dev/ttyFAKE", prefix="synthetic-",
                                  timeout=60, wdt_timeout_ms=90000, name="test", runner=runner)
        self.assertIs(caught.exception, interrupted)
        self.assertEqual(runner.call_count, 2)
        fake = mock.Mock()
        runner.call_args.args[0](fake)
        program = fake.ex.call_args.args[0]
        removed = []
        fake_os = types.SimpleNamespace(listdir=lambda: ["synthetic-a", "synthetic-b", "keep"],
                                        remove=removed.append)
        with mock.patch.dict(sys.modules, {"os": fake_os}):
            exec(program, {})
        self.assertEqual(removed, ["synthetic-a", "synthetic-b"])
        self.assertEqual(runner.call_args.kwargs["attempts"], 3)

    def test_keep_data_prevents_cleanup_and_cleanup_failure_does_not_hide_device_error(self):
        for keep in (False, True):
            error = rawrepl.DeviceError("device failure")
            runner = mock.Mock(side_effect=[error, OSError("cleanup unavailable")])
            with self.subTest(keep=keep), self.assertRaises(rawrepl.DeviceError) as caught:
                hostlib.run_benchmark("benchmark", port="/dev/ttyFAKE", prefix="synthetic-",
                    keep_data=keep, timeout=60, wdt_timeout_ms=90000, name="test", runner=runner)
            self.assertIs(caught.exception, error)
            self.assertEqual(runner.call_count, 1 if keep else 2)

    def test_keep_data_also_suppresses_cleanup_after_keyboard_interrupt(self):
        runner = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            hostlib.run_benchmark("benchmark", port="/dev/ttyFAKE", prefix="synthetic-",
                keep_data=True, timeout=60, wdt_timeout_ms=90000, name="test", runner=runner)
        runner.assert_called_once()

    def test_success_preserves_last_json_object_and_runs_no_host_cleanup(self):
        runner = mock.Mock(return_value=b'log line\n{"points":2,"heap_min":123}\n')
        result = hostlib.run_benchmark("benchmark", port="/dev/ttyFAKE", prefix="synthetic-",
            timeout=60, wdt_timeout_ms=90000, name="test", runner=runner)
        self.assertEqual(result, {"points": 2, "heap_min": 123})
        runner.assert_called_once()
        self.assertEqual(runner.call_args.kwargs["attempts"], 1)

    def test_cleanup_rejects_empty_prefix_and_includes_explicit_extra_prefixes(self):
        with self.assertRaises(ValueError):
            hostlib.prefix_cleanup_program("")
        removed = []
        fake_os = types.SimpleNamespace(listdir=lambda: ["synthetic-a", "config.tmp", "keep"],
                                        remove=removed.append)
        program = hostlib.prefix_cleanup_program("synthetic-", extra_prefixes=("config",))
        with mock.patch.dict(sys.modules, {"os": fake_os}):
            exec(program, {})
        self.assertEqual(removed, ["synthetic-a", "config.tmp"])


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        guard = mock.patch.object(socket.socket, "connect", side_effect=AssertionError("real network attempted"))
        opened = guard.start()
        self.addCleanup(guard.stop)
        self.addCleanup(opened.assert_not_called)

    def test_wifi_login_ignores_proxy_environment_and_forwards_csrf(self):
        login = mock.MagicMock()
        login.__enter__.return_value = io.BytesIO(b'{"csrf_token":"synthetic-csrf"}')
        reply = mock.MagicMock()
        reply.__enter__.return_value.status = 200
        reply.__enter__.return_value.read.return_value = b'{"fix":{},"system":{}}'
        opener = mock.Mock()
        opener.open.side_effect = [login, reply]
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://proxy.invalid:9"}), \
                mock.patch.object(hostlib.urllib.request, "build_opener", return_value=opener) as build:
            client = hostlib.WifiControl("device.invalid", code="synthetic-code", timeout=5)
            self.assertEqual(client.json("/status"), {"fix": {}, "system": {}})
        self.assertEqual(build.call_args.args[0].proxies, {})
        auth_request = opener.open.call_args_list[0].args[0]
        self.assertEqual(json.loads(auth_request.data), {"device_code": "synthetic-code"})
        request = opener.open.call_args_list[1].args[0]
        self.assertEqual(request.get_header("X-csrf-token"), "synthetic-csrf")
        self.assertEqual([call.kwargs["timeout"] for call in opener.open.call_args_list], [5, 5])

    def test_status_uses_shared_client_without_changing_its_output_schema(self):
        with mock.patch.object(status, "WifiControl") as control, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            control.return_value.json.return_value = {"fix": {"sats": 24}, "system": {}}
            self.assertEqual(status.main(["device.invalid", "--device-code", "synthetic-code", "--once", "--json"]), 0)
        control.assert_called_once_with("device.invalid", code="synthetic-code", timeout=5)
        self.assertEqual(json.loads(output.getvalue()), {"fix": {"sats": 24}, "system": {}})

    def test_status_reports_constructor_authentication_failure_with_exit_one(self):
        with mock.patch.object(status, "WifiControl", side_effect=EOFError("device code unavailable")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as error:
            self.assertEqual(status.main(["device.invalid", "--once"]), 1)
        self.assertIn("unreachable", error.getvalue())

    def test_sync_and_async_stream_auth_use_identical_documented_wire_format(self):
        connection = mock.Mock()
        connection.recv.side_effect = [b"AUTH REQUIRED\r\n", b"OK AUTH\r\n"]
        hostlib.stream_auth(connection, "synthetic-token")
        reader = mock.Mock()
        reader.readline = mock.AsyncMock(side_effect=[b"AUTH REQUIRED\r\n", b"OK AUTH\r\n"])
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        asyncio.run(hostlib.stream_auth_async(reader, writer, "synthetic-token"))
        connection.sendall.assert_called_once_with(b"AUTH synthetic-token\r\n")
        writer.write.assert_called_once_with(b"AUTH synthetic-token\r\n")
        connection.recv.side_effect = [b"AUTH REQUIRED", b"NO AUTH"]
        with self.assertRaisesRegex(RuntimeError, "Authentication rejected"):
            hostlib.stream_auth(connection, "synthetic-token")


class RawPrimitiveTests(unittest.TestCase):
    def repl(self, data):
        repl = rawrepl.RawRepl("/dev/ttyFAKE")
        repl.ser = host_fakes.FakeSerial(data)
        return repl

    def test_ex_uses_the_same_acknowledgement_output_and_error_framing(self):
        repl = self.repl(b"OKoutput\x04\x04>")
        self.assertEqual(repl.ex("print(1)"), b"output")
        self.assertEqual(repl.ser.writes, [b"print(1)\x04"])
        self.assertEqual(repl.ser.incoming, b"")

    def test_ready_marker_and_early_end_both_finish_without_reading_stdout_twice(self):
        for output, marker, complete in ((b"ready <<READY>>tail", b"<<READY>>", False),
                                         (b"done", b"<<READY>>", True)):
            repl = self.repl(b"OK" + output + b"\x04\x04>")
            repl.start("program")
            head, ended = repl.read_to_marker(marker, 1)
            self.assertEqual(ended, complete)
            if complete:
                result = repl.finish(1, stdout=head, stdout_complete=True)
            else:
                result = head + repl.finish(1)
            self.assertEqual(result, output)
            self.assertEqual(repl.ser.incoming, b"")

    def test_nmea_resets_and_closes_after_start_or_read_failure(self):
        for start_error in (False, True):
            repl = mock.Mock()
            if start_error:
                repl.start.side_effect = rawrepl.TransportError("bad acknowledgement")
            else:
                repl.ser.read.side_effect = OSError("disconnected")
            with mock.patch.object(nmea, "RawRepl", return_value=repl), \
                    mock.patch.object(nmea.time, "sleep"), mock.patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(nmea.main(["/dev/ttyFAKE"]), 1)
            repl.reset_board.assert_called_once()
            repl.close.assert_called_once()


class SharedConstantTests(unittest.TestCase):
    def test_parallel_control_identifiers_match_firmware_without_importing_it(self):
        import parallel_tracking_test
        source = Path(__file__).resolve().parents[1] / "parallel_benchmark.py"
        tree = ast.parse(source.read_text())
        values = {target.id: ast.literal_eval(node.value)
                  for node in tree.body if isinstance(node, ast.Assign)
                  for target in node.targets if isinstance(target, ast.Name)
                  and target.id in ("PREFIX", "CONFIG_PATH")}
        self.assertEqual(parallel_tracking_test.PREFIX, values["PREFIX"])
        self.assertEqual(parallel_tracking_test.CONFIG_PATH, values["CONFIG_PATH"])


if __name__ == "__main__":
    unittest.main()
