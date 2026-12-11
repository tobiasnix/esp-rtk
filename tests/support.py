# SPDX-License-Identifier: AGPL-3.0-only
"""MicroPython compatibility and isolated host fixtures.

Import before firmware modules. All hardware adapters are in-memory fakes;
ESP_RTK_NO_DEVICE blocks accidental real host-tool device access. Shared
reference algorithms live separately and never call production calculations.
"""

from fakes import nmea_checksum, sentence
import atexit
import builtins
import copy
import os
import sys
import types
import unittest
import tempfile
import time as _real_time
from unittest import mock as _mock

from host_fakes import REPO, temporary_directory


# --- MicroPython extensions of the time module --------------------------
# main.py uses time.ticks_ms()/ticks_diff(). This is not available under CPython; to get
# it here is cheaper than a complete time-stub module, which the tester himself would
# use.
if not hasattr(_real_time, "ticks_ms"):
    _real_time.ticks_ms = lambda: int(_real_time.monotonic() * 1000)
    _real_time.ticks_diff = lambda a, b: a - b
    _real_time.sleep_ms = lambda ms: _real_time.sleep(ms / 1000)


# --- MicroPython extensions of the gc module ---------------------------
import gc as _real_gc

if not hasattr(_real_gc, "mem_free"):
    _real_gc.mem_free = lambda: 8_300_000
    _real_gc.mem_alloc = lambda: 40_000
    _real_gc.threshold = lambda *a: None


def _module(name, **attrs):
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


# --- ubinascii / ujson ------------------------------------------------------
import binascii as _binascii
import json as _json

_module("ubinascii", b2a_base64=_binascii.b2a_base64,
        a2b_base64=_binascii.a2b_base64, hexlify=_binascii.hexlify,
        unhexlify=_binascii.unhexlify)
_module("ujson", dumps=_json.dumps, loads=_json.loads,
        dump=_json.dump, load=_json.load)


# --- machine ----------------------------------------------------------------
class FakeUART:
    def __init__(self, *a, **kw):
        self.written = bytearray()
        self.rx = bytearray()

    def any(self):
        return len(self.rx)

    def read(self, n=None):
        data = bytes(self.rx[:n]) if n else bytes(self.rx)
        del self.rx[:len(data)]
        return data or None

    def write(self, data):
        self.written.extend(data)
        return len(data)

    def deinit(self):
        pass


class FakePin:
    OUT = 1
    IN = 0

    def __init__(self, *a, **kw):
        self._v = 0

    def value(self, v=None):
        if v is None:
            return self._v
        self._v = int(bool(v))

    def on(self):
        self._v = 1

    def off(self):
        self._v = 0


class FakeRTC:
    """RTC memory: survives any reset except power failure on the device."""

    _memory = b""

    def memory(self, data=None):
        if data is None:
            return FakeRTC._memory
        if len(data) > 2048:
            raise ValueError("buffer too long")
        FakeRTC._memory = bytes(data)


class FakeWDT:
    def __init__(self, *a, **kw):
        self.feeds = 0

    def feed(self):
        self.feeds += 1


_module("machine", UART=FakeUART, Pin=FakePin, WDT=FakeWDT, RTC=FakeRTC,
        reset=lambda: None, reset_cause=lambda: 1, freq=lambda: 160000000,
        PWRON_RESET=1, HARD_RESET=2, WDT_RESET=3, DEEPSLEEP_RESET=4,
        SOFT_RESET=5)


# --- network ----------------------------------------------------------------
class FakeWLAN:
    PM_NONE = 0   # as on the ESP32 port

    def __init__(self, iface=0, connected=False, ip="192.168.4.1", active=False):
        self.iface = iface
        self._active = active
        self.connected, self.ip = connected, ip
        self.cfg = {}

    def active(self, value=None):
        if value is None:
            return self._active
        self._active = bool(value)
        return self._active

    def isconnected(self):
        return self.connected

    def connect(self, *a):
        pass

    def disconnect(self):
        pass

    def config(self, *a, **kw):
        if a and a[0] == "mac":
            return b"\xa1\xb2\xc3\xd4\xe5\xf6"
        self.cfg.update(kw)

    def ifconfig(self, cfg=None):
        if cfg is None:
            return (self.ip, "255.255.255.0", "192.168.4.1", "192.168.4.1")
        return cfg


_module("network", WLAN=FakeWLAN, STA_IF=0, AP_IF=1,
        AUTH_WPA_WPA2_PSK=3, hostname=lambda *a: "esp-rtk")


# --- bluetooth --------------------------------------------------------------
class FakeUUID:
    def __init__(self, value):
        self.value = value

    def __bytes__(self):
        return b"\x00" * 16


class FakeBLE:
    def __init__(self):
        self._active = False
        self.notified = []
        self.configured = {}
        self.advertisements = []
        self.disconnections = []
        self.pairings = []
        self.passkeys = []
        self.values = {}

    def active(self, value=None):
        if value is None:
            return self._active
        self._active = bool(value)
        return self._active

    def config(self, **kw):
        self.configured.update(kw)

    def irq(self, handler):
        self.handler = handler

    def gatts_register_services(self, services):
        return ((1, 2),)

    def gatts_notify(self, conn, handle, data):
        self.notified.append((conn, bytes(data)))

    def gap_advertise(self, *a, **kw):
        self.advertisements.append((a, kw))

    def gap_disconnect(self, conn):
        self.disconnections.append(conn)

    def gap_pair(self, conn):
        self.pairings.append(conn)

    def gap_passkey(self, conn, action, passkey):
        self.passkeys.append((conn, action, passkey))

    def gatts_read(self, handle):
        return self.values.get(handle, b"")


_module("bluetooth", BLE=FakeBLE, UUID=FakeUUID,
        FLAG_NOTIFY=0x10, FLAG_WRITE=0x08, FLAG_WRITE_NO_RESPONSE=0x04)


# --- esp / esp32 ------------------------------------------------------------
_module("esp", flash_size=lambda: 16777216)
class FakeNVS:
    namespaces = {}

    def __init__(self, namespace):
        self.values = self.namespaces.setdefault(namespace, {})

    def get_blob(self, key, buffer):
        if key not in self.values:
            raise OSError(2)
        value = self.values[key]
        buffer[:len(value)] = value
        return len(value)

    def set_blob(self, key, value):
        self.values[key] = bytes(value)

    def commit(self):
        pass


_module("esp32", mcu_temperature=lambda: 46, HEAP_DATA=0, HEAP_EXEC=1, NVS=FakeNVS,
        idf_heap_info=lambda kind: [(253368, 168984, 163840, 28),
                                    (8388608, 8320372, 8257536, 8320372)])


# --- micropython ------------------------------------------------------------
_module("micropython", alloc_emergency_exception_buf=lambda n: None,
        const=lambda x: x, native=lambda function: function)


# --- uasyncio ---------------------------------------------------------------
import asyncio as _asyncio

_uasyncio = _module("uasyncio")
for _name in dir(_asyncio):
    if not _name.startswith("_"):
        setattr(_uasyncio, _name, getattr(_asyncio, _name))
_uasyncio.sleep_ms = lambda ms: _asyncio.sleep(ms / 1000)


# --- sys.print_exception ----------------------------------------------------
if not hasattr(sys, "print_exception"):
    import traceback

    def _print_exception(exc, *args):
        if sys.stderr is not _console_stderr:
            traceback.print_exception(type(exc), exc, exc.__traceback__)

    sys.print_exception = _print_exception


# --- Deterministic volume ---------------------------------------------------
# Unit tests must not depend on the runner's current disk usage: tracking and
# field_diagnostics refuse writes below the 20 % flash reserve, and CI runners
# are often fuller than that. The production reserve calculation stays
# exercised against a 4 KiB-block volume well above the reserve; tests that
# need a full or failing volume patch os.statvfs themselves.
_real_statvfs = os.statvfs


def _roomy_statvfs(path):
    _real_statvfs(path)  # a missing path must still raise OSError
    return os.statvfs_result((4096, 4096, 1000000, 900000, 900000, 0, 0, 0, 0, 255))


os.statvfs = _roomy_statvfs


# --- os.ilistdir --------------------------------------------------------------
# MicroPython's lazy directory listing: (name, type, inode) per entry; a
# missing directory raises at the call, as on the device.
if not hasattr(os, "ilistdir"):
    def _ilistdir(path="."):
        entries = os.scandir(path)

        def items():
            with entries:
                for entry in entries:
                    yield (entry.name, 0x4000 if entry.is_dir() else 0x8000, 0)
        return items()

    os.ilistdir = _ilistdir


# --- guard of a package facade (#26c) ------------------------------------------
# A plain patch of a facade global (mock.patch.object(tracking, "log"), an assignment
# tracking.MAX_FEATURES = 1, ...) reaches none of the package modules that bind the name
# themselves, so the test would pass without testing anything. The guarded facade refuses
# it; only patch_module_global (below) may replace such a name.
def _facade_check(module, name, value=None):
    cls = type(module)
    if name in cls.owned:
        return
    submodule = sys.modules.get(cls.package + "." + name)
    if submodule is not None and (value is submodule or vars(module).get(name) is submodule):
        return  # the import machinery binds a submodule to its package
    # Frame 0 is this check, 1 the guard's __setattr__/__delattr__, 2 its caller: for a
    # fan-out replacement that is mock._patch.__enter__/__exit__ with the patcher as self.
    caller = sys._getframe(2).f_locals.get("self")
    if getattr(caller, "_package_fanout", False):
        return
    raise AttributeError("%s.%s: patch it with support.patch_module_global('%s', '%s')"
                         % (cls.package, name, cls.package, name))


def guard_package_facade(package, owned):
    """Let the facade `package` refuse every attribute change except its own names.

    Allowed are the names in `owned` (bound by the facade itself, such as the tracker
    singleton), submodule attributes set by the import machinery and the single patchers
    of patch_module_global. Everything else raises AttributeError naming the helper.
    The guard class carries `package` and `owned` (a frozenset). Host tests only.
    """
    def __setattr__(self, name, value):
        _facade_check(self, name, value)
        types.ModuleType.__setattr__(self, name, value)

    def __delattr__(self, name):
        _facade_check(self, name)
        types.ModuleType.__delattr__(self, name)

    module = sys.modules[package]
    guarded = type("GuardedFacade", (types.ModuleType,),
                   {"package": package, "owned": frozenset(owned),
                    "__setattr__": __setattr__, "__delattr__": __delattr__})
    types.ModuleType.__setattr__(module, "__class__", guarded)


# --- MicroPython 1.28 array (#141) ------------------------------------------
# The board's array.array has append() and extend() and none of CPython's other
# methods; item deletion raises TypeError and "in" NotImplementedError
# (test_device_runtime_calls.NativeFactTests). CPython's array type cannot lose
# methods, so every firmware module that binds the name array to array.array gets
# DeviceArray instead when it is imported: the arrays it creates afterwards fail
# like the device's. Copies stay DeviceArrays (slices, +, copy, deepcopy); a slice
# with a step other than 1 raises NotImplementedError and * TypeError, as on the
# board. Not modelled: arrays a module builds while it is being imported (they
# stay CPython arrays).
import array as _array_module
import importlib.machinery as _machinery

DEVICE_ARRAY_MISSING = ("pop", "insert", "remove", "index", "count", "reverse", "tobytes",
                        "frombytes", "tolist", "fromlist", "byteswap", "buffer_info",
                        "fromfile", "tofile", "fromunicode", "tounicode", "typecode", "itemsize")
_ARRAY_TYPECODE = _array_module.array.__dict__["typecode"].__get__


class _DeviceMissing:
    def __set_name__(self, owner, name): self.name = name

    def __get__(self, instance, owner=None):
        if instance is None: return self
        raise AttributeError("'array' object has no attribute '%s'" % self.name)


def _no_item_deletion(self, key):
    raise TypeError("'array' object doesn't support item deletion")


def _no_contains(self, value):
    raise NotImplementedError("MicroPython 1.28: no 'in' on array")


def _device_copy(self, memo=None):
    return DeviceArray(_ARRAY_TYPECODE(self), self)


_ARRAY_GETITEM, _ARRAY_ADD = _array_module.array.__getitem__, _array_module.array.__add__


def _device_getitem(self, key):
    # A slice stays a DeviceArray; MicroPython slices with step 1 only.
    value = _ARRAY_GETITEM(self, key)
    if type(key) is not slice:
        return value
    if key.step not in (None, 1):
        raise NotImplementedError("only slices with step=1 (aka None) are supported")
    return DeviceArray(_ARRAY_TYPECODE(self), value)


def _device_add(self, other):
    return DeviceArray(_ARRAY_TYPECODE(self), _ARRAY_ADD(self, other))


def _no_multiply(self, other):
    raise TypeError("unsupported types for __mul__: 'array', '%s'" % type(other).__name__)


DeviceArray = type("array", (_array_module.array,), dict(
    [(name, _DeviceMissing()) for name in DEVICE_ARRAY_MISSING],
    __slots__=(), __module__=__name__, __qualname__="DeviceArray",
    __delitem__=_no_item_deletion, __contains__=_no_contains,
    __copy__=_device_copy, __deepcopy__=_device_copy, __getitem__=_device_getitem,
    __add__=_device_add, __mul__=_no_multiply, __rmul__=_no_multiply,
    __imul__=_no_multiply))


def host_array(value):
    """A CPython copy of a DeviceArray, for test-side inspection (itemsize, pop ...)."""
    return _array_module.array(_ARRAY_TYPECODE(value), value)


def _firmware_file(path):
    if not path or not os.path.abspath(path).startswith(REPO + os.sep):
        return False
    return os.path.relpath(path, REPO).split(os.sep)[0] not in ("tests", "tools")


def _device_runtime(module):
    if vars(module).get("array") is _array_module.array:
        module.array = DeviceArray


class _DeviceRuntimeFinder:
    """Rebinds array in each firmware module right after it is imported."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        spec = _machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None or not _firmware_file(spec.origin):
            return None
        exec_module = spec.loader.exec_module

        def run(module):
            exec_module(module)
            _device_runtime(module)
        spec.loader.exec_module = run
        return spec


sys.meta_path.insert(0, _DeviceRuntimeFinder)
for _module in list(sys.modules.values()):
    if _firmware_file(getattr(_module, "__file__", None)):
        _device_runtime(_module)


# --- Import main.py ----------------------------------------------------
# From an empty directory, so that load_config() does not read a real config.json of the
# developer when imported and rotates the tests.
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# Quiet the console sink, while preserving real formatting, flash writes and
# explicit output captures/mocks in logger tests.
_console_print, _console_stdout, _console_stderr = builtins.print, sys.stdout, sys.stderr


def _quiet_print(*args, **options):
    if builtins.print is not _console_print or sys.stdout is not _console_stdout:
        return builtins.print(*args, **options)


import cfg_logging
cfg_logging.print = _quiet_print


# Order no matter - the modules import each other themselves in the correct sequence
# (cfg <- state <- {net,web,ble,gnss} <- main).
_cwd = os.getcwd()
_runtime_directory = tempfile.TemporaryDirectory(prefix="esp-rtk-test-")
atexit.register(_runtime_directory.cleanup)
os.chdir(_runtime_directory.name)
try:
    import cfg
    import identity
    import access
    import state
    import net
    import web
    import ble
    import gnss
    import fanout
    import ui
    import discovery
    import main
    import tracking
    guard_package_facade("tracking", owned=("tracker",))
finally:
    os.chdir(_cwd)

cfg._logger.error_file = os.path.join(_runtime_directory.name, os.path.basename(cfg.ERRORLOG_FILE))

# #133 D7: the first identifier of a new second starts its counter at a random
# value on the device. Host tests pin that start to the counter rc13 issued next,
# so fixtures and goldens keep their identifiers; tests of the random start use
# REAL_ID_START.
REAL_ID_START = tracking.Tracker._id_start
tracking.Tracker._id_start = lambda self: (self._sequence + 1) & 0xffff


class _ModuleGlobalPatch:
    """Handle returned by patch_module_global: start()/stop() and a context manager."""

    def __init__(self, package, name, new, create, mock_kwargs):
        if new is not _mock.DEFAULT and mock_kwargs:
            raise TypeError("patch_module_global: mock options need new=mock.DEFAULT")
        self._package = package
        self._name = name
        self._new = _mock.MagicMock(**mock_kwargs) if new is _mock.DEFAULT else new
        self._create = create
        self._patchers = []

    def start(self):
        if not self._patchers:
            modules = [module for key, module in list(sys.modules.items())
                       if module is not None and (key == self._package
                                                  or key.startswith(self._package + "."))]
            targets = [module for module in modules if self._name in vars(module)]
            if not targets:
                if not self._create:
                    raise AttributeError("%s: no module binds %s"
                                         % (self._package, self._name))
                targets = modules
            try:
                for module in targets:
                    patcher = _mock.patch.object(module, self._name, self._new,
                                                 create=self._create)
                    patcher._package_fanout = True      # passes guard_package_facade
                    patcher.start()
                    self._patchers.append(patcher)
            except BaseException:
                self.stop()
                raise
        return self._new

    def stop(self):
        # Each single replacement is stopped at most once, also after mock.patch.stopall().
        patchers, self._patchers = self._patchers, []
        for patcher in reversed(patchers):
            try:
                patcher.stop()
            except RuntimeError:
                pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False


def patch_module_global(package, name, new=_mock.DEFAULT, create=False, **mock_kwargs):
    """Replace the global `name` in `package` and in each of its submodules that defines it.

    Works for a plain module and for a package alike (after the state.py -> state/ and
    tracking.py -> tracking/ moves the code that uses `log` or `time` lives in several
    modules). Without `new` one MagicMock(**mock_kwargs) replaces the name in every module.
    When no module binds `name`, create=True adds it to every loaded module of the package
    (and stop() removes it again); without create that is an AttributeError at start().
    Every replacement is a mock.patch.object started with start(), so mock.patch.stopall()
    undoes it as well. Returns an object with start()/stop() and a context manager;
    start()/__enter__ return the shared replacement.
    """
    return _ModuleGlobalPatch(package, name, new, create, mock_kwargs)






def exact_fix(fix):
    """Copy of a test fix whose exact fields mirror its float fields.

    lat_e8/lon_e8/alt_mm are overwritten from lat/lon/alt (None when the float
    is None or missing), so a fixture with only floats passes the gate that
    judges the integers. Apply it again after every float variation.
    """
    import geo
    out = dict(fix)
    for key, exact in (("lat", "lat_e8"), ("lon", "lon_e8")):
        value = fix.get(key)
        out[exact] = None if value is None else geo.deg_to_e8(value)
    alt = fix.get("alt")
    out["alt_mm"] = None if alt is None else int(round(alt * 1000))
    return out


class TempCwdTestCase(unittest.TestCase):
    """Restore configuration, logger and RTC state around an owned scratch cwd."""

    def setUp(self):
        self.saved = copy.deepcopy(cfg.CONFIG)
        self.cwd = os.getcwd()
        self.tmp = temporary_directory(self, prefix="esp-rtk-case-")
        self.addCleanup(os.chdir, self.cwd)
        self.addCleanup(self._restore_config, self.saved)
        for flag in ("_CONFIG_FILE_PROTECTED", "_CONFIG_DEFAULTS_ONLY"):
            self.addCleanup(setattr, cfg, flag, getattr(cfg, flag))
        warnings = copy.deepcopy(cfg.CONFIG_WARNINGS)
        self.addCleanup(lambda: cfg.CONFIG_WARNINGS.__setitem__(slice(None), warnings))
        logger = cfg._logger
        saved_logger = {key: (copy.deepcopy(value) if key != "config" and
                              isinstance(value, (dict, list, bytearray)) else value)
                        for key, value in vars(logger).items()}
        self.addCleanup(self._restore_logger, logger, saved_logger)
        rtc = FakeRTC._memory
        self.addCleanup(setattr, FakeRTC, "_memory", rtc)
        os.chdir(self.tmp)
        logger.error_file = os.path.join(self.tmp, os.path.basename(cfg.ERRORLOG_FILE))
        logger.reset_error_state()

    @staticmethod
    def _restore_config(saved):
        cfg.CONFIG.clear()
        cfg.CONFIG.update(saved)

    @staticmethod
    def _restore_logger(logger, saved):
        vars(logger).clear()
        vars(logger).update(saved)


class FakeStreamReader:
    """A finite byte stream; read() never contacts a socket."""

    def __init__(self, data=b""):
        self.data = bytearray(data)

    async def read(self, size=-1):
        if size < 0:
            size = len(self.data)
        chunk = bytes(self.data[:size])
        del self.data[:size]
        return chunk


class FakeStreamWriter:
    """Collect writes and model peer/local socket metadata and close state."""

    def __init__(self, peer="192.168.4.2", local="192.168.4.1", fails=False,
                 sockname_supported=True):
        self.buf = self.data = bytearray()
        self.peer = peer if peer is None or isinstance(peer, tuple) else (peer, 12345)
        self.local = local if local is None or isinstance(local, tuple) else (local, 80)
        self.fails, self.sockname_supported = fails, sockname_supported
        self.closed = False

    def write(self, data):
        if self.fails:
            raise OSError(104, "Connection reset by peer")
        self.buf.extend(data)

    async def drain(self):
        if self.fails:
            raise OSError(104, "Connection reset by peer")

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass

    def get_extra_info(self, key):
        if key == "peername":
            return self.peer
        if key == "sockname" and self.sockname_supported:
            return self.local
        return None


class RingUART:
    """Finite drop-new RX ring; a timing model, never an ESP-IDF emulator."""

    def __init__(self, wire, now, capacity=16384, initial=3000, rate=1820, read_delay=0):
        self.wire, self.now = wire, now
        self.capacity, self.initial, self.rate = capacity, initial, rate
        self.buf = bytearray(wire[:initial])
        self.source_offset = len(self.buf)
        self.dropped, self.highwater = 0, len(self.buf)
        self.read_delay = read_delay
        self.read_times, self.read_durations = [], []

    def advance(self, milliseconds):
        self.now[0] += milliseconds
        end = min(len(self.wire), self.initial + self.now[0] * self.rate // 1000)
        arrived = self.wire[self.source_offset:end]
        room = max(0, self.capacity - len(self.buf))
        self.buf.extend(arrived[:room])
        self.dropped += max(0, len(arrived) - room)
        self.source_offset = end
        self.highwater = max(self.highwater, len(self.buf))

    def any(self):
        return len(self.buf)

    def read(self):
        self.read_times.append(self.now[0])
        self.advance(self.read_delay)
        self.read_durations.append(self.read_delay)
        chunk = bytes(self.buf)
        self.buf.clear()
        return chunk


class FakeHttpWriter(FakeStreamWriter):
    """An HTTP peer outside the AP, with explicit local-address support."""

    def __init__(self, peer="203.0.113.10", local="203.0.113.20", sockname_supported=True):
        super().__init__(peer=(peer, 43210), local=local, sockname_supported=sockname_supported)

    def close(self):
        # HTTP tests track an early disconnect separately from normal teardown.
        pass


class ScriptedLineReader:
    """A scripted sequence of protocol lines, including deliberately partial lines."""

    def __init__(self, lines):
        self.lines = list(lines)

    async def readline(self):
        return self.lines.pop(0) if self.lines else b""
