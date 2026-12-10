# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for access v11; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from support import FakeStreamReader as FakeReader, FakeHttpWriter
import asyncio
from support import (discovery, web)

EPOCH_2000 = 946_684_800


JUMP_26Y_S = 820_540_800  # 9497 days


def dns_query(name, qtype=1, ident=b"\x12\x34"):
    return (ident + b"\x01\0\0\x01\0\0\0\0\0\0" +
            discovery._encode_name(name) + discovery._u16(qtype) + b"\0\x01")


class PowerCut(BaseException):
    # BaseException on purpose: atomic_dump's `except Exception` cleanup must not run,
    # exactly as after a real power cut.
    pass


def http_request(raw, **writer_args):
    writer = FakeHttpWriter(**writer_args)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(web.handle_http_client(FakeReader(raw), writer))
    finally:
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending,
                                                   return_exceptions=True))
        loop.close()
    return bytes(writer.data)


__all__ = [
    'EPOCH_2000',
    'FakeHttpWriter',
    'FakeReader',
    'JUMP_26Y_S',
    'PowerCut',
    'dns_query',
    'http_request',
]
