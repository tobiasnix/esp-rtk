# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for rtcm service crs; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import random
import time
import unittest
from unittest import mock
from support import net, state
from fakes import payload_frame as frame
from fakes import SUNDAY_0001

def _pack(bits):
    bits += "0" * ((-len(bits)) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, "big")


def _chars(name):
    raw = name.encode("latin-1") if isinstance(name, str) else bytes(name)
    return format(len(raw), "05b") + "".join(format(c, "08b") for c in raw)


def _finish(payload, payload_len):
    if payload_len is not None:
        payload = payload[:payload_len]
    return frame(payload)


def crs_1300(name, ce, extra=b"", payload_len=None):
    """CRC-valid 1300 frame; `extra` appends payload bytes, `payload_len` cuts the
    payload before the CRC."""
    bits = format(1300, "012b") + _chars(name) + format(ce, "016b")
    return _finish(_pack(bits) + extra, payload_len)


def crs_1302(name, anchor, plate, links=(), payload_len=None):
    """CRC-valid 1302 frame; each database link is a 5-bit length plus characters."""
    bits = (format(1302, "012b") + _chars(name) + str(anchor) + format(plate, "05b")
            + format(len(links), "03b"))
    for link in links:
        bits += _chars(link)
    return _finish(_pack(bits), payload_len)


def flip_payload_bit(data, index, bit=0):
    """Copy of frame `data` with one bit of payload byte `index` inverted."""
    bad = bytearray(data)
    bad[3 + index] ^= 1 << bit
    return bytes(bad)


LONG_1302_LINKS = ("EPSG::4258",) + ("X" * 31,) * 6


_CRC_TABLE = []


for _value in range(256):
    _crc = _value << 16
    for _ in range(8):
        _crc <<= 1
        if _crc & 0x1000000:
            _crc ^= 0x1864CFB
    _CRC_TABLE.append(_crc & 0xFFFFFF)


def _fast_frame(payload):
    prefix = b"\xd3" + len(payload).to_bytes(2, "big") + payload
    crc = 0
    for byte in prefix:
        crc = ((crc << 8) & 0xFFFFFF) ^ _CRC_TABLE[(crc >> 16) ^ byte]
    return prefix + crc.to_bytes(3, "big")


TODAYS_CASTER_TYPES = ((1006, (21, 21)), (1008, (6, 40)), (1013, (9, 70)),
                       (1033, (20, 80)), (1075, (100, 300)), (1085, (100, 300)),
                       (1095, (100, 300)), (1125, (100, 300)))


def todays_caster_stream(seed, rounds=2000):
    """`rounds` x each type of today's caster (no 1300/1302), CRC-valid frames with
    random payload after the message number (0xD3 included), as one byte string."""
    rng = random.Random(seed)
    frames = []
    for _ in range(rounds):
        for number, (low, high) in TODAYS_CASTER_TYPES:
            payload = bytearray(rng.randbytes(rng.randint(low, high)))
            payload[0] = number >> 4
            payload[1] = ((number & 0x0F) << 4) | (payload[1] & 0x0F)
            frames.append(_fast_frame(bytes(payload)))
    return b"".join(frames)


def random_chunks(rng, data, largest=1024):
    position = 0
    while position < len(data):
        size = rng.randint(1, largest)
        yield data[position:position + size]
        position += size


NO_FAILURES = {"crc_failures": 0, "rejected": 0}


class CrsCase(unittest.TestCase):
    def setUp(self):
        self.now = 500_000
        for patcher in (mock.patch.object(time, "gmtime", return_value=SUNDAY_0001),
                        mock.patch.object(time, "ticks_ms",
                                          side_effect=lambda: self.now)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = state.AppState()
        patcher = mock.patch.object(net, "app", self.app)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.counter = net.RtcmCounter()

    def frames(self):
        return self.counter.crs_summary()["crs_frames"]


__all__ = [
    'CrsCase',
    'LONG_1302_LINKS',
    'NO_FAILURES',
    'TODAYS_CASTER_TYPES',
    '_',
    '_CRC_TABLE',
    '_chars',
    '_crc',
    '_fast_frame',
    '_finish',
    '_pack',
    '_value',
    'crs_1300',
    'crs_1302',
    'flip_payload_bit',
    'random_chunks',
    'todays_caster_stream',
]
