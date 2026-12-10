# SPDX-License-Identifier: AGPL-3.0-only
"""On-demand source-table decoder; never imported at boot or by status/live."""
import time
import uasyncio as asyncio
import ubinascii


def _write_ready(sock):
    from uasyncio import core
    yield core._io_queue.queue_write(sock)


async def open_connection(host, port, started):
    """MP1.28's nonblocking Stream handshake with ownership before any await.

    A failed/cancelled connect must close its socket even before a Stream can
    be returned. This connector belongs only to the explicit metadata lookup.
    DNS remains synchronous; check its elapsed time before allocating a socket.
    """
    import socket
    from errno import EINPROGRESS
    sock = None
    try:
        address = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
        if time.ticks_diff(time.ticks_ms(), started) >= 12000:
            raise ValueError("timeout")
        sock = socket.socket(address[0], address[1], address[2])
        sock.setblocking(False)
        try:
            sock.connect(address[-1])
        except OSError as error:
            if not error.args or error.args[0] != EINPROGRESS:
                raise
        stream = asyncio.StreamReader(sock)
        await _write_ready(sock)
        if time.ticks_diff(time.ticks_ms(), started) >= 12000:
            raise ValueError("timeout")
        result = stream, stream
        sock = None  # stream pair now owns it; even tuple allocation preceded this
        return result
    finally:
        if sock is not None:
            sock.close()


_TOKEN = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!#$%&'*+-.^_`|~"


def _field_name(line):
    if b":" not in line or any(c < 32 or c == 127 for c in line):
        raise ValueError("invalid_response")
    name = line.split(b":", 1)[0]
    if not name or any(c not in _TOKEN for c in name):
        raise ValueError("invalid_response")
    return name.lower()


def _chunk_size(line):
    """Bounded chunk-size plus token/quoted-string extensions, including escapes."""
    at, length = 0, len(line)
    while at < length and line[at] in b"0123456789abcdefABCDEF":
        at += 1
    if not 1 <= at <= 8:
        raise ValueError("invalid_chunk")
    size = int(line[:at], 16)
    while at < length:
        if line[at] != 59:  # ;
            raise ValueError("invalid_chunk")
        at += 1
        start = at
        while at < length and line[at] in _TOKEN:
            at += 1
        if at == start:
            raise ValueError("invalid_chunk")
        if at == length or line[at] == 59:
            continue
        if line[at] != 61:  # =
            raise ValueError("invalid_chunk")
        at += 1
        if at < length and line[at] == 34:
            at += 1
            while True:
                if at >= length:
                    raise ValueError("invalid_chunk")
                char = line[at]
                at += 1
                if char == 34:
                    break
                if char == 92:  # quoted-pair: escaped quote/backslash are data
                    if at >= length:
                        raise ValueError("invalid_chunk")
                    char = line[at]
                    at += 1
                if char < 32 or char > 126:
                    raise ValueError("invalid_chunk")
        else:
            start = at
            while at < length and line[at] in _TOKEN:
                at += 1
            if at == start:
                raise ValueError("invalid_chunk")
    return size


class _SourceTableReader:
    """Bounded on-demand HTTP/NTRIP metadata, never the correction transport.

    The deadline is cooperative; synchronous DNS cannot be preempted. Limits
    include framing bytes, so chunk extensions cannot bypass the wire bound.
    """
    LIMIT = 1048576

    def __init__(self, reader, started):
        self.reader, self.started = reader, started
        self.buf, self.at, self.received = b"", 0, 0
        self.chunked, self.chunk_left, self.chunk_started = False, 0, False
        self.remaining, self.ended = None, False

    def seconds_left(self):
        remaining = 12000 - time.ticks_diff(time.ticks_ms(), self.started)
        if remaining <= 0:
            raise ValueError("timeout")
        return remaining / 1000

    async def byte(self):
        self.seconds_left()
        if self.at == len(self.buf):
            if self.received >= self.LIMIT:
                raise ValueError("table_limit")
            self.buf = await asyncio.wait_for(
                self.reader.read(min(256, self.LIMIT - self.received)), self.seconds_left())
            self.at = 0
            self.received += len(self.buf)
            if not self.buf:
                return None
        value = self.buf[self.at]
        self.at += 1
        return value

    async def line(self, limit=512):
        value = bytearray()
        while True:
            char = await self.byte()
            if char is None:
                raise ValueError("incomplete_response")
            if char == 10:
                return bytes(value[:-1] if value and value[-1] == 13 else value)
            if len(value) >= limit:
                raise ValueError("header_limit")
            value.append(char)

    async def headers(self):
        status = await self.line()
        if any(c < 32 or c == 127 for c in status):
            raise ValueError("invalid_response")
        parts = status.split(b" ", 2)
        if len(parts) < 2 or parts[0] not in (b"HTTP/1.0", b"HTTP/1.1", b"SOURCETABLE"):
            raise ValueError("invalid_response")
        if parts[1] != b"200":
            raise ValueError("provider_refused")
        size, kind, length, transfer = len(status), None, None, None
        while True:
            line = await self.line()
            size += len(line) + 2
            if size > 2048:
                raise ValueError("header_limit")
            if not line:
                break
            name = _field_name(line)
            value = line.split(b":", 1)[1].strip().lower()
            if name == b"content-length":
                if length is not None or not value or any(c < 48 or c > 57 for c in value):
                    raise ValueError("invalid_framing")
                if len(value) > 7:
                    raise ValueError("table_limit")
                length = int(value)
                if length > self.LIMIT:
                    raise ValueError("table_limit")
            elif name == b"transfer-encoding":
                if transfer is not None or value != b"chunked":
                    raise ValueError("invalid_framing")
                transfer = value
            elif name == b"content-type":
                kind = value.split(b";", 1)[0]
            elif name == b"content-encoding" and value != b"identity":
                raise ValueError("invalid_content")
        if transfer and length is not None:
            raise ValueError("invalid_framing")
        if kind not in (None, b"text/plain", b"gnss/sourcetable"):
            raise ValueError("invalid_content")
        if parts[0] != b"SOURCETABLE" and kind is None:
            raise ValueError("invalid_content")
        self.chunked, self.remaining = bool(transfer), length

    async def body_byte(self):
        if self.ended:
            return None
        if self.chunked and self.chunk_left == 0:
            if self.chunk_started:
                if await self.byte() != 13 or await self.byte() != 10:
                    raise ValueError("invalid_chunk")
            line = await self.line()
            self.chunk_left = _chunk_size(line)
            if self.chunk_left > self.LIMIT:
                raise ValueError("table_limit")
            self.chunk_started = True
            if self.chunk_left == 0:
                size = 0
                while True:
                    trailer = await self.line()
                    size += len(trailer) + 2
                    if size > 2048:
                        raise ValueError("header_limit")
                    if not trailer:
                        self.ended = True
                        return None
                    if _field_name(trailer) in (b"content-length", b"transfer-encoding", b"content-type"):
                        raise ValueError("invalid_chunk")
        if self.remaining == 0:
            self.ended = True
            return None
        char = await self.byte()
        if char is None:
            if self.chunked or self.remaining is not None:
                raise ValueError("incomplete_response")
            self.ended = True
            return None
        if self.chunked:
            self.chunk_left -= 1
        if self.remaining is not None:
            self.remaining -= 1
        return char

    async def record(self):
        value, oversized = bytearray(), False
        while True:
            char = await self.body_byte()
            if char is None:
                if value or oversized:
                    raise ValueError("incomplete_table")
                return None, False
            if char == 10:
                return bytes(value[:-1] if value and value[-1] == 13 else value), oversized
            if len(value) < 2048:
                value.append(char)
            else:
                oversized = True


def _source_misc(record, mount):
    """STR grammar: quoted delimiters, variable columns, last field is Misc.

    No CRS column exists in this grammar. Return unverified text only; discard
    all intermediate fields including station coordinates.
    """
    try:
        text = record.decode("utf-8")
    except UnicodeError:
        raise ValueError("invalid_text")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("invalid_text")
    start, field, quoted, matched = 0, 0, False, False
    for at, char in enumerate(text):
        if char == '"':
            quoted = not quoted
        if char == ";" and not quoted:
            part = text[start:at].replace('"', '')
            if field == 0 and part != "STR":
                return False, None
            if field == 1:
                matched = part == mount
                if not matched:
                    return False, None
            field += 1
            start = at + 1
    if quoted or field < 18:
        raise ValueError("invalid_record")
    return matched, text[start:]


def _source_note(raw, CONFIG, identity):
    """Suppress echoed credentials before retaining/truncating provider text."""
    for prefix in ("ntrip_", "ntrip_fallback_"):
        user, password = CONFIG.get(prefix + "user", ""), CONFIG.get(prefix + "pass", "")
        encoded = ubinascii.b2a_base64(("%s:%s" % (user, password)).encode()).strip().decode()
        if any(secret and secret in raw for secret in (user, password, encoded)):
            return None, False, True
    for secret in (CONFIG.get("wifi_pass"), CONFIG.get("ap_pass"),
                   identity.get("device_code"), identity.get("stream_token"),
                   identity.get("ble_pin")):
        if secret and str(secret) in raw:
            return None, False, True
    for profile in CONFIG.get("wifi_networks", ()):
        password = profile[1] if isinstance(profile, (list, tuple)) and len(profile) == 2 else None
        if password and password in raw:
            return None, False, True
    data = raw.encode("utf-8")
    truncated = len(data) > 256
    if truncated:
        data = data[:256]
        while True:
            try:
                raw = data.decode("utf-8")
                break
            except UnicodeError:
                data = data[:-1]
    return (raw if raw.strip() and raw.strip().lower() != "none" else None), truncated, False


async def read_table(reader, started, mount, CONFIG, identity):
    source = _SourceTableReader(reader, started)
    await source.headers()
    found, note = False, None
    truncated, redacted = False, False
    for _ in range(8192):
        record, oversized = await source.record()
        if record is None:
            raise ValueError("incomplete_table")
        if record == b"ENDSOURCETABLE" and not oversized:
            # Validate terminal chunk/trailers or the declared remaining length.
            while await source.body_byte() is not None:
                pass
            return {"note": note, "truncated": truncated, "redacted": redacted,
                    "state": "available" if note is not None else "unknown",
                    "error": None if found else "mount_not_found"}
        if not record.startswith(b"STR;"):
            continue
        matched, raw = _source_misc(record, mount)
        if not matched:
            continue
        if oversized:
            raise ValueError("record_limit")
        if found:
            raise ValueError("ambiguous_mount")
        found = True
        note, truncated, redacted = _source_note(raw, CONFIG, identity)
    raise ValueError("record_limit")
