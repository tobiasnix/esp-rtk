# SPDX-License-Identifier: AGPL-3.0-only
"""Shared NMEA stream fixtures of the line scanner tests (test_gnss_line_scanner,
test_request_encoding); no test discovery or device access."""


CLOCK_MS = 5000
CHUNK_SIZES = (1, 7, 64, 333, 512, 4096)
GGA_BODY = "GNGGA,%s,4807.038123,N,01131.000456,E,4,24,0.6,545.412,M,46.903,M,1.0,0001"


def _line(body, end=b"\r\n", lead=b"", trail=b""):
    """One sentence as bytes; ``body`` may hold raw non-ASCII bytes."""
    data = body if isinstance(body, bytes) else body.encode()
    value = 0
    for byte in data:
        value ^= byte
    return lead + b"$" + data + (b"*%02X" % value) + trail + end


def _vtg(index):
    return "GNVTG,%d.00,T,,M,0.02,N,0.04,K,R" % index


def _corpus():
    """Every filter and error path of the line loop, then 40 GSV for the limit."""
    lines = []
    for index in range(12):
        utc = "1235%02d.00" % index
        lines += [
            _line(GGA_BODY % utc),
            _line("GNRMC,%s,A,4807.038123,N,01131.000456,E,0.02,45.00,011026,,,R,V" % utc),
            _line("GNGSA,A,3,01,02,03,04,05,06,07,08,09,10,11,12,1.2,0.6,1.0,1"),
            _line("GPGSV,3,1,12,%02d,30,100,40" % index),
            _line("GNGST,%s,0.8,0.012,0.010,45.0,0.011,0.013,0.020" % utc),
            _line(_vtg(index)),
            _line(_vtg(index), end=b"\n"),                      # LF only
            _line(_vtg(index), end=b"\r\r\n"),
            _line(_vtg(index), lead=b"  ", trail=b" \t"),       # spaces around
            _line(_vtg(index), lead=b" ", end=b"\n"),           # two bytes stripped, no CRLF
            b"\r\n", b"\n", b"   \r\n",                         # empty lines
            _line("PQTMVERNO,LC29H,%d,OK" % index),              # command reply
            _line("PAIR001,%03d,0" % index),
            _line("GNVTG,1.00,T,,M,0.02,N,0.04,K,R")[:-5] + b"00\r\n",   # wrong CRC
            _line(b"GNGGA,\xff" + (GGA_BODY % utc).encode()[6:]),         # 0xFF whitelist
            _line(b"GNGSA,A,3,01,\xc3\xa4,03,04,05,06,07,08,09,10,11,12,1.2,0.6,1.0,1"),
            _line(b"GNXYZ,\xff,1"),                               # 0xFF foreign
            _line(b"PQTMXYZ,\xc3\xa4,1"),                         # UTF-8 pair, foreign reply
            _line(b"G\xffRMC,%s,V,,,,,,,011026,,,N,V" % utc.encode()),   # bad talker byte
            _line(b"G\xffGGA,%s,,,,,0,00,,,M,,M,," % utc.encode()),     # type shifts by one
            b"garbage without a sentence start\r\n",
            _line("GNVTG,1.00,T,,M,0.02,N,0.04,K,R").replace(b"*", b"**", 1),  # two stars
        ]
    lines += [_line("GLGSV,3,2,12,%02d,30,100,40" % index) for index in range(40)]
    lines.append(_line(GGA_BODY % "123600.00"))
    # The unterminated tail never reaches the queue.
    return b"".join(lines) + b"$GNGGA,123601.00,4807"


class ChunkUART:
    """Delivers one prepared chunk per read, also to reads inside the loop."""

    def __init__(self, chunks):
        self.chunks = list(chunks)

    def any(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, n=None):
        return self.chunks.pop(0) if self.chunks else None

    def write(self, data):
        return len(data)


class Queue:
    def __init__(self):
        self.items = []

    def put_nowait(self, data):
        self.items.append(data)
        return True

    def qsize(self):
        return len(self.items)


def _chunks(stream, sizes=CHUNK_SIZES):
    chunks, pos, index = [], 0, 0
    while pos < len(stream):
        size = sizes[index % len(sizes)]
        chunks.append(stream[pos:pos + size])
        pos += size
        index += 1
    return chunks


__all__ = ["CHUNK_SIZES", "CLOCK_MS", "ChunkUART", "GGA_BODY", "Queue", "_chunks", "_corpus",
           "_line", "_vtg"]
