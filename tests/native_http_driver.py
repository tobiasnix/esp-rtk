# SPDX-License-Identifier: AGPL-3.0-only
"""Native MicroPython 1.28 driver for #143: <repo> <extmod> <in.json> <out.json>.

Runs in the unix port from an empty working directory (errors.log lands
there). Hardware modules and the board's uasyncio alias are stubbed as in
test_device_runtime_calls; web, net, gnss, cfg and the logger are the real
firmware modules. Scenarios:
- "http": raw request bytes through web.handle_http_client with a fake
  reader/writer; the answer, the close, the stats, the console lines and
  every write (open for writing, os.remove/rename/mkdir/rmdir/unlink) of any
  firmware module (trace_firmware).
- "burst": rejected requests in a row, the writes and the changed files of
  the working directory, then a control rejection that writes.
- "wlan": NetworkManager._connect_sta_attempt with a scripted scan.
- "gnss": a receiver stream through GNSSHandler.run with a scripted UART.
- "crc": rc16's GNSSHandler._record_crc_error against the live one.
- "equal": rc16's url_decode/parse_query/_headers/_handle_gnss_request/
  order_networks (exec'd from the reference text) against the live ones on
  valid input.
No test discovery; never touches a device.
"""
import json
import sys
import time

REPO, EXTMOD, SOURCE, OUT = sys.argv[1:5]
sys.path.append(EXTMOD)
import asyncio  # noqa: E402
sys.modules["uasyncio"] = asyncio
import machine as _machine  # noqa: E402


class _Hardware:
    def __init__(self, *args, **kwargs): pass

    def __getattr__(self, name): return lambda *args, **kwargs: None


class RTC(_Hardware):
    def memory(self, *args): return b""


class _Module:
    def __init__(self, name, base=None, **names):
        self.__name__, self._base, self._names = name, base, names

    def __getattr__(self, name):
        if name in self._names: return self._names[name]
        if self._base is not None and hasattr(self._base, name): return getattr(self._base, name)
        if name.isupper() and "_" in name: return 1
        return _Hardware


sys.modules["machine"] = _Module("machine", _machine, RTC=RTC)
for _name in ("network", "bluetooth", "esp32", "esp"):
    try: __import__(_name)
    except ImportError: sys.modules[_name] = _Module(_name)
sys.path.insert(0, REPO)
import access  # noqa: E402
import cfg  # noqa: E402
import gnss  # noqa: E402
import net  # noqa: E402
import web  # noqa: E402
from state import app  # noqa: E402

import os  # noqa: E402

# Every write the firmware makes: opens for writing and the os calls that change
# the volume, traced in every firmware module (trace_firmware), not only the logger.
WRITES = []
_open = open
FIRMWARE = set([name[:-3] for name in os.listdir(REPO) if name.endswith(".py")] +
               ["tracking", "state"])
MUTATING = ("remove", "rename", "mkdir", "rmdir", "unlink")


def _traced_open(path, mode="r", *args):
    if "a" in mode or "w" in mode or "+" in mode:
        WRITES.append(["open_a" if "a" in mode else "open_w", path])
    return _open(path, mode, *args)


class _TracedOs:
    def __init__(self, base): self._base = base

    def __getattr__(self, name):
        value = getattr(self._base, name)
        if name not in MUTATING: return value

        def traced(*args):
            WRITES.append([name] + [str(arg) for arg in args])
            return value(*args)
        return traced


def trace_firmware():
    """open and os of every loaded firmware module traced; their names."""
    traced = []
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] not in FIRMWARE: continue
        module.open = _traced_open
        current = getattr(module, "os", None)
        if current is not None and not isinstance(current, _TracedOs):
            module.os = _TracedOs(current)
        traced.append(name)
    return sorted(traced)


trace_firmware()
# Every line the logger shows on the console and keeps in RTC memory.
CONSOLE = []
_logger_append = cfg._logger.append


def _console_append(line):
    CONSOLE.append(line)
    return _logger_append(line)


cfg._logger.append = _console_append
# No verification or rollback of an earlier configuration change is open.
web._config_refusal = lambda: None


class Reader:
    def __init__(self, data): self.data = data

    async def read(self, size=-1):
        if size < 0: size = len(self.data)
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class Writer:
    def __init__(self):
        self.buf, self.closed, self.waited = bytearray(), 0, 0

    def write(self, data): self.buf.extend(data)

    async def drain(self): pass

    def close(self): self.closed += 1

    async def wait_closed(self): self.waited += 1

    def get_extra_info(self, key):
        if key == "peername": return ("203.0.113.10", 43210)
        if key == "sockname": return ("203.0.113.20", 80)
        return None


def log_text():
    try:
        with _open(cfg.ERRORLOG_FILE) as source: return source.read()
    except OSError:
        return ""


IDENTITY = {"device_id": "A1B2C3D4E5F6", "display_name": "RTK-D4E5F6",
            "ble_name": "RTK-D4E5F6", "hostname": "rtk-d4e5f6", "device_code": "ABCDEF123456"}


def fill(raw, cookie, csrf):
    """As test_request_encoding.fill: the session in place of {cookie}/{csrf}, the
    staging revision with %FF after its second character in place of {revision-ff}."""
    raw = raw.replace(b"{cookie}", cookie.encode()).replace(b"{csrf}", csrf.encode())
    revision = web.staging_revision().encode()
    raw = raw.replace(b"{revision-ff}", revision[:2] + b"%FF" + revision[2:])
    head, _sep, body = raw.partition(b"\r\n\r\n")
    lines = [b"Content-Length: %d" % len(body) if line.startswith(b"Content-Length: ") else line
             for line in head.split(b"\r\n")]
    return b"\r\n".join(lines) + b"\r\n\r\n" + body


def http(scenario):
    app.identity = dict(IDENTITY)
    app.stats["sta_ip"] = "203.0.113.20"
    raw = bytes.fromhex(scenario["raw"])
    if scenario.get("session"):
        session, error = access.login("ABCDEF123456", "ABCDEF123456", "203.0.113.9")
        raw = fill(raw, "rtk_session=" + session["token"], session["csrf"])
    if scenario.get("gnss"):
        class Handler: pass
        handler = Handler(); handler.tx = gnss.UartTx(None)
        web._instances["gnss"] = handler
    if scenario.get("raw_eligible"):
        web.tracker.raw_export_refusal = lambda *args: None
    web._REQUEST_REJECT_LOG.reset()
    cfg.errorlog_reset_state()
    before_log = log_text()
    before = dict((key, app.stats.get(key, 0)) for key in
                  ("http_errors", "http_rejected_requests", "http_requests"))
    trace_firmware()
    del WRITES[:]
    del CONSOLE[:]
    writer = Writer()
    asyncio.run(web.handle_http_client(Reader(raw), writer))
    web._instances.pop("gnss", None)
    if scenario.get("raw_eligible"):
        del web.tracker.raw_export_refusal
    auth_failures = access._auth_failures
    access.reset()
    active = web._raw_export_active
    answer = bytes(writer.buf)
    head, _sep, body = answer.partition(b"\r\n\r\n")
    return {"status": head.split(b"\r\n", 1)[0].decode(), "body": body.decode(),
            "closed": [writer.closed, writer.waited], "console": list(CONSOLE),
            "raw_export_active": active, "auth_failures": auth_failures,
            # As test_request_encoding's host trace: every open for writing, and
            # every write that is not the logger's own file.
            "appends": [[entry[1].rsplit("/", 1)[-1], "a" if entry[0] == "open_a" else "w"]
                        for entry in WRITES if entry[0] in ("open_a", "open_w")],
            "elsewhere": [entry for entry in WRITES if entry[1] != cfg._logger.error_file],
            "log": log_text()[len(before_log):],
            "stats": dict((key, app.stats.get(key, 0) - value) for key, value in before.items())}


class FakeWlan:
    def __init__(self): self.connects = []

    def active(self, *args): return True

    def isconnected(self): return False

    def disconnect(self): pass


def wlan(scenario):
    configured = [tuple(item) for item in scenario["configured"]]
    scan = [(bytes.fromhex(name), b"\x00" * 6, 1, -50, 3, False) for name in scenario["scan"]]
    manager = object.__new__(net.NetworkManager)
    manager.wlan_sta = FakeWlan()
    manager._sta_attempts = 0
    attempts = []

    async def scan_now(): return list(scan)

    async def single(ssid, password, seconds):
        attempts.append(ssid)
        return ssid == scenario["joins"]
    manager._scan, manager._single_attempt = scan_now, single
    net.configured_networks = lambda: list(configured)
    app.recording_active = lambda: False
    try:
        result = asyncio.run(manager._connect_sta_attempt())
        error = None
    except Exception as failure:
        result, error = None, type(failure).__name__
    return {"result": result, "error": error, "attempts": attempts,
            "missing": manager._connect_scan_missing}


class ChunkUart:
    def __init__(self, chunks): self.chunks = list(chunks)

    def any(self): return len(self.chunks[0]) if self.chunks else 0

    def read(self, size=None): return self.chunks.pop(0) if self.chunks else None

    def write(self, data): return len(data)


class Queue:
    def __init__(self): self.items = []

    def put_nowait(self, data):
        self.items.append(bytes(data)); return True

    def qsize(self): return len(self.items)


def gnss_scan(scenario):
    uart = ChunkUart([bytes.fromhex(scenario["stream"])])

    class Stop:
        def is_set(self): return not uart.chunks
    queue = Queue()
    handler = gnss.GNSSHandler(queue)
    handler.uart = uart
    handler.tx = gnss.UartTx(uart)
    handler._sync_rmc_clock = lambda *args: None
    gnss.shutdown_event = Stop()
    del gnss.replies[:]
    app.stats["crc_errors"] = 0
    app.stats.pop("nmea_last_crc_error", None)
    cfg.errorlog_reset_state()
    before = log_text()
    started = time.ticks_ms()
    asyncio.run(handler.run())
    record = app.stats.get("nmea_last_crc_error") or {}
    return {"queue": [item.hex() for item in queue.items], "replies": list(gnss.replies),
            "crc_errors": app.stats["crc_errors"], "log": log_text()[len(before):],
            "elapsed_ms": time.ticks_diff(time.ticks_ms(), started),
            "checksum_provided": record.get("checksum_provided")}


def crc_record(scenario):
    """rc16's _record_crc_error (exec'd from GNSS_CRC_RECORD) against the live one:
    the record of each line without its two clock fields."""
    namespace = dict(gnss.__dict__)
    exec(scenario["source"], namespace)
    rows = []
    for line in scenario["lines"]:
        raw = bytes.fromhex(line)
        records = []
        for method in (gnss.GNSSHandler._record_crc_error, namespace["_Methods"]._record_crc_error):
            handler = gnss.GNSSHandler(Queue())
            handler.uart = ChunkUart([])
            handler._uart_read_at = None
            app.stats["crc_errors"] = 0
            ascii_error = any(byte > 127 for byte in raw)
            method(handler, raw, "GGA", ascii_error, 7)
            record = dict(app.stats["nmea_last_crc_error"])
            record.pop("ticks_ms"); record.pop("device_time_sec")
            records.append(record)
        rows.append([line] + records)
    return rows


def snapshot():
    """Every file below the working directory (the volume) with its bytes."""
    files = {}

    def walk(folder):
        for entry in os.ilistdir(folder):
            path = folder + "/" + entry[0]
            if entry[1] == 0x4000: walk(path)
            else:
                with _open(path, "rb") as source: files[path] = source.read()
    walk(".")
    return files


def changed(before, after):
    return sorted([path for path in set(before) | set(after)
                   if before.get(path) != after.get(path)])


def run_raw(raw):
    writer = Writer()
    asyncio.run(web.handle_http_client(Reader(raw), writer))
    return bytes(writer.buf).split(b"\r\n", 1)[0].decode()


def burst(scenario):
    """The rejected requests one after another, then one control rejection
    that writes its WARN line: the writes and volume changes of both."""
    app.identity = dict(IDENTITY)
    app.stats["sta_ip"] = "203.0.113.20"
    traced = trace_firmware()
    web._REQUEST_REJECT_LOG.reset()
    cfg.errorlog_reset_state()
    rejected = app.stats.get("http_rejected_requests", 0)
    before = snapshot()
    del WRITES[:]
    del CONSOLE[:]
    statuses = [run_raw(bytes.fromhex(raw)) for raw in scenario["requests"]]
    writes, console, after = list(WRITES), list(CONSOLE), snapshot()
    rejected = app.stats.get("http_rejected_requests", 0) - rejected
    del WRITES[:]
    control = run_raw(bytes.fromhex(scenario["control"]))
    return {"traced": traced, "statuses": statuses, "writes": writes, "console": console,
            "changed": changed(before, after),
            "rejected": rejected,
            "control": control, "control_writes": list(WRITES),
            "control_changed": changed(after, snapshot())}


def gnss_command(handler, kind, body):
    """One POST /api/gnss-command through handler (signed in), with a fresh writer
    to a UART that takes every byte; the answer and the bytes on the UART."""
    uart = ChunkUart([])
    written = []
    uart.write = lambda data: written.append(bytes(data)) or len(data)

    class Handler: pass
    instance = Handler(); instance.tx = gnss.UartTx(uart)
    web._instances["gnss"] = instance
    writer = Writer()
    try:
        asyncio.run(handler(writer, "/api/gnss-command", "POST", "", body, False,
                            {"content-type": kind}))
    finally:
        web._instances.pop("gnss", None)
    return [bytes(writer.buf).hex(), b"".join(written).hex()]


def equal(scenario):
    namespace = dict(web.__dict__)
    exec(scenario["web"], namespace)
    networks = dict(net.__dict__)
    exec(scenario["net"], networks)
    rows = []
    for query in scenario["queries"]:
        rows.append(["query", query, web.parse_query(query), namespace["parse_query"](query)])
        rows.append(["form", query, web.parse_post_data(query.encode()),
                     namespace["parse_post_data"](query.encode())])
    for block in scenario["headers"]:
        lines = bytes.fromhex(block).split(b"\r\n")
        rows.append(["headers", block, web._headers(lines), namespace["_headers"](lines)])
    live_admin = web._admin_allowed
    web._admin_allowed = namespace["_admin_allowed"] = lambda *args: True
    try:
        for kind, body in scenario["gnss_bodies"]:
            body = bytes.fromhex(body)
            rows.append(["gnss", [kind, body.hex()], gnss_command(web._handle_gnss_request, kind, body),
                         gnss_command(namespace["_handle_gnss_request"], kind, body)])
    finally:
        web._admin_allowed = live_admin
    configured = [tuple(item) for item in scenario["configured"]]
    for names in scenario["scans"]:
        scan = [(bytes.fromhex(name),) for name in names]
        rows.append(["order", names, net.order_networks(configured, scan),
                     networks["order_networks"](configured, scan)])
    return rows


with _open(SOURCE) as source: scenarios = json.load(source)
results = {}
for item in scenarios:
    results[item["name"]] = {"http": http, "wlan": wlan, "equal": equal,
                              "gnss": gnss_scan, "crc": crc_record,
                              "burst": burst}[item["kind"]](item)
with _open(OUT, "w") as target: json.dump(results, target)
