# SPDX-License-Identifier: AGPL-3.0-only
"""Flash stalls fit the overall HTTP deadline without resetting that deadline."""

from support import FakeStreamWriter

import support  # noqa: F401 - initializes the host import path and device fakes
import asyncio
import unittest
from unittest import mock

import cfg_logging
from support import web


class TestHttpFlashDelays(unittest.IsolatedAsyncioTestCase):
    async def read_with_delays(self, parts, body=False):
        clock = [0]

        class ScriptedReader:
            async def read(self, amount):
                delay, value = parts.pop(0)
                clock[0] += delay
                return value

        async def timed_read(coro, timeout):
            started = clock[0]
            result = await coro
            if clock[0] - started > timeout * 1000:
                raise asyncio.TimeoutError()
            return result

        with mock.patch.object(web.time, "ticks_ms", lambda: clock[0]), \
                mock.patch.object(web.asyncio, "wait_for", timed_read):
            return (await web._read_body(ScriptedReader(), b"", 4) if body else
                    await web._read_request(ScriptedReader()))

    async def test_header_survives_one_flash_commit_within_five_seconds(self):
        header, body, error = await self.read_with_delays([
            (2500, b"GET /status HTTP/1.1\r\n"), (200, b"Host: device.invalid\r\n\r\n")])
        self.assertIsNone(error)
        self.assertTrue(header.startswith(b"GET /status"))
        self.assertEqual(body, b"")

    async def test_header_survives_flash_delay_inside_service_budget(self):
        header, body, error = await self.read_with_delays([
            (6500, b"GET /status HTTP/1.1\r\nHost: device.invalid\r\n\r\n")])
        self.assertIsNone(error)
        self.assertTrue(header.startswith(b"GET /status"))
        self.assertEqual(body, b"")

    async def test_header_exceeding_service_budget_is_rejected(self):
        _, _, error = await self.read_with_delays([
            (11000, b"GET /status HTTP/1.1\r\nHost: device.invalid\r\n\r\n")])
        self.assertEqual(error, "header_timeout")

    async def test_parser_rejection_logs_reason_and_closes_connection(self):
        def ResponseWriter():
            return FakeStreamWriter(peer=None, local=None)

        for reason in ("header_timeout", "header_incomplete", "header_too_large"):
            with self.subTest(reason=reason):
                writer = ResponseWriter()
                admitted = web._http_connections
                with mock.patch.object(web, "_read_request", mock.AsyncMock(
                        return_value=(None, None, reason))), \
                        mock.patch.object(web, "_REQUEST_REJECT_LOG", cfg_logging.LogThrottle(
                            cfg_logging.HOT_PATH_LOG_INTERVAL_MS)), \
                        mock.patch.object(web, "log") as logged:
                    await web.handle_http_client(object(), writer)
                logged.assert_called_once_with("WARN", "HTTP",
                                               "Request rejected: %s." % reason)
                expected = b"431" if reason == "header_too_large" else b"400"
                self.assertTrue(writer.data.startswith(b"HTTP/1.0 " + expected))
                self.assertTrue(writer.closed)
                self.assertEqual(web._http_connections, admitted)

    async def test_fragmented_headers_still_share_one_overall_deadline(self):
        _, _, error = await self.read_with_delays([
            (6000, b"GET /status HTTP/1.1\r\n"), (6000, b"Host: device.invalid\r\n\r\n")])
        self.assertEqual(error, "header_timeout")

    async def test_body_survives_flash_but_keeps_overall_deadline(self):
        self.assertEqual(await self.read_with_delays([(2500, b"data")], body=True), b"data")
        self.assertEqual(await self.read_with_delays([(11000, b"data")], body=True), b"")
