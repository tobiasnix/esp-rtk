# SPDX-License-Identifier: AGPL-3.0-only
"""Calls the device runtime does not have (#141 sweep).

The board runs the modules of push.BOARD_FILES under MicroPython 1.28, whose
builtin types lack much of CPython's API (array has append and extend only,
files have no truncate). The host suite runs CPython, so a missing method
only fails on the device. Three mechanical checks, all against the native
unix-port binary rather than a hand-written list:

1. Every board module imports in the native binary (hardware modules and the
   board's frozen uasyncio alias stubbed).
2. Method calls, item deletion, ``in`` tests and stepped slices on values
   that provably come from array(), _offsets(), _copy_offsets(), bytearray(),
   memoryview() or open() (assignments, with targets, dict containers of
   such values) exist on that native type.
3. Every call of a CPython method that no native builtin type has, every
   module attribute the native module lacks, every keyword argument to a
   str or bytes method and every decode() with an errors argument
   (MicroPython accepts it and decodes strict UTF-8) is listed in KNOWN
   (DECODE for the decodes) with its assessment. A new site fails until it
   is assessed there.

What it cannot see: values reaching a function as parameters or through
other containers, attributes of unknown objects whose names also exist on
some native type (pop, index, clear ...), and APIs of the ESP32 port that the
unix port lacks or has extra (os.uname, machine.Pin; stubbed or unused).
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import array as _array
import ast
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from maintenance_fixtures import MICROPYTHON

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTMOD = os.path.normpath(os.path.join(os.path.dirname(MICROPYTHON), "..", "..", "..", "extmod"))


def board_files():
    with open(os.path.join(REPO, "push.py"), encoding="utf-8") as source:
        tree = ast.parse(source.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "BOARD_FILES":
            return [name for name in ast.literal_eval(node.value) if name.endswith(".py")]
    raise AssertionError("push.BOARD_FILES not found")


def module_name(path):
    name = path[:-3].replace("/", ".")
    return name[:-len(".__init__")] if name.endswith(".__init__") else name


# The native names: dir() of each builtin type, of file objects on a
# LittleFS volume (as on the board) and of the modules the firmware imports.
NATIVE_DIRS = r"""
import json, os, sys, vfs
from array import array
BLOCK = 4096


class Ram:
    def __init__(self): self.data = bytearray(b"\xff" * (BLOCK * 16))

    def readblocks(self, block, buffer, offset=0):
        start = block * BLOCK + offset
        buffer[:] = self.data[start:start + len(buffer)]

    def writeblocks(self, block, buffer, offset=0):
        start = block * BLOCK + offset
        self.data[start:start + len(buffer)] = buffer

    def ioctl(self, op, arg):
        if op == 4: return 16
        if op == 5: return BLOCK
        if op == 6: self.data[arg * BLOCK:(arg + 1) * BLOCK] = b"\xff" * BLOCK
        return 0


device = Ram(); vfs.VfsLfs2.mkfs(device); vfs.mount(vfs.VfsLfs2(device), "/s"); os.chdir("/s")
out = {}


def names(value): return sorted(name for name in dir(value) if not name.startswith("__"))


import hashlib, time, gc, struct, math, binascii, errno
for label, value in (("array", array("I")), ("bytearray", bytearray()), ("bytes", b""),
                     ("memoryview", memoryview(b"")), ("dict", {}), ("set", set()),
                     ("frozenset", frozenset()), ("list", []), ("str", ""), ("tuple", ()),
                     ("int", 0), ("float", 0.0), ("sha256", hashlib.sha256())):
    out[label] = names(value)
with open("f", "w") as target: target.write("x")
for mode in ("r", "rb", "w", "wb", "a", "ab", "r+b"):
    with open("f", mode) as handle: out["file_" + mode] = names(handle)
for module in (os, time, json, hashlib, gc, struct, math, binascii, errno, sys):
    out["module_" + module.__name__] = names(module)
print(json.dumps(out))
"""

# Runtime facts the checks rely on (rows: label|outcome).
NATIVE_FACTS = r"""
from array import array


def fact(label, function):
    try: print("%s|ok %r" % (label, function()))
    except Exception as error: print("%s|%s" % (label, type(error).__name__))


def delete(value):
    del value[0]


points = array("I", [1, 2, 3])
fact("array pop", lambda: points.pop())
fact("array del", lambda: delete(points))
fact("array in", lambda: 2 in points)
fact("array step slice", lambda: points[::2])


def shrink():
    points[-1:] = array("I")
    return points


fact("array shrink", shrink)
fact("bytearray del", lambda: delete(bytearray(b"ab")))
fact("bytearray pop", lambda: bytearray(b"ab").pop())
fact("str isalnum", lambda: "a".isalnum())
fact("str isascii", lambda: "a".isascii())
fact("decode ignore", lambda: b"a\xff".decode("utf-8", "ignore"))
fact("decode ascii", lambda: b"a\xc3\xa9".decode("ascii", "ignore"))
fact("split keyword", lambda: "a b".split(maxsplit=1))
"""


def run_native(script, *args, heap="32M"):
    if not os.path.exists(MICROPYTHON):
        raise unittest.SkipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-sweep-")
    try:
        path = os.path.join(folder, "probe.py")
        with open(path, "w", encoding="utf-8") as target: target.write(script)
        result = subprocess.run([MICROPYTHON, "-X", "heapsize=" + heap, path] + list(args),
                                capture_output=True, text=True, timeout=120, cwd=folder)
        if result.returncode != 0:
            raise AssertionError(result.stderr[-2000:] + result.stdout[-2000:])
        return result.stdout
    finally:
        shutil.rmtree(folder, True)


_DIRS = []


def native_dirs():
    if not _DIRS:
        _DIRS.append(json.loads(run_native(NATIVE_DIRS)))
    return _DIRS[0]


# --- the static analysis ---------------------------------------------------
CONSTRUCTORS = {"array": "array", "_offsets": "array", "_copy_offsets": "array",
                "bytearray": "bytearray", "memoryview": "memoryview", "open": "file"}
MODULES = {"os": "os", "time": "time", "json": "json", "ujson": "json", "hashlib": "hashlib",
           "uhashlib": "hashlib", "gc": "gc", "struct": "struct", "math": "math",
           "binascii": "binascii", "ubinascii": "binascii", "errno": "errno", "sys": "sys"}


def _key(node):
    if isinstance(node, ast.Name): return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id + "." + node.attr
    return None


class _Kinds:
    """The provable kinds of names in one scope; self.* names and containers are per file."""

    def __init__(self, names, containers):
        self.names, self.containers = names, containers

    def of(self, node):
        if isinstance(node, ast.Call):
            function = node.func
            if isinstance(function, ast.Name) and function.id in CONSTRUCTORS:
                return CONSTRUCTORS[function.id]
            if (isinstance(function, ast.Attribute) and function.attr in ("get", "setdefault")
                    and _key(function.value) in self.containers):
                return self.containers[_key(function.value)]
        if isinstance(node, ast.Subscript):
            inner = _key(node.value)
            if isinstance(node.slice, ast.Slice):
                return self.names.get(inner)
            return self.containers.get(inner)
        return self.names.get(_key(node))

    def bind(self, target, value):
        if (isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List))
                and len(target.elts) == len(value.elts)):
            for item, item_value in zip(target.elts, value.elts): self.bind(item, item_value)
            return
        name, kind = _key(target), self.of(value)
        if name and "." not in name: self.names.pop(name, None)
        if name and kind: self.names[name] = kind
        if isinstance(target, ast.Subscript) and kind and _key(target.value):
            self.containers[_key(target.value)] = kind
        if name and isinstance(value, ast.DictComp) and self.of(value.value):
            self.containers[name] = self.of(value.value)

    def visit(self, nodes):
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets: self.bind(target, node.value)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self.bind(node.optional_vars, node.context_expr)
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and
                  node.func.attr == "setdefault" and len(node.args) == 2 and
                  self.of(node.args[1]) and _key(node.func.value)):
                self.containers[_key(node.func.value)] = self.of(node.args[1])
            elif (isinstance(node, ast.For) and isinstance(node.iter, ast.Call) and
                  isinstance(node.iter.func, ast.Attribute) and
                  node.iter.func.attr == "values" and
                  _key(node.iter.func.value) in self.containers and _key(node.target)):
                self.names[_key(node.target)] = self.containers[_key(node.iter.func.value)]


def _own_nodes(scope):
    """The nodes of scope without those of nested functions and classes."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                                 ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def _scopes(tree):
    """(function name, own nodes) for the module and every function."""
    yield "<module>", list(_own_nodes(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, list(_own_nodes(node))


def typed_findings(native, root=REPO, files=None):
    """(file, function, text, kind) of every use the native type of its receiver lacks."""
    available = {"array": set(native["array"]), "bytearray": set(native["bytearray"]),
                 "memoryview": set(native["memoryview"]),
                 "file": set().union(*(native[key] for key in native if key.startswith("file_")))}
    found = set()
    for path in board_files() if files is None else files:
        with open(os.path.join(root, path), encoding="utf-8") as source:
            tree = ast.parse(source.read())
        shared, containers = {}, {}
        whole = _Kinds(shared, containers)
        for _ in range(3): whole.visit(ast.walk(tree))
        selves = dict((name, kind) for name, kind in shared.items() if "." in name)
        for function, nodes in _scopes(tree):
            kinds = _Kinds(dict(selves), containers)
            for _ in range(2): kinds.visit(nodes)
            for node in nodes:
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    kind = kinds.of(node.func.value)
                    if kind and node.func.attr not in available[kind]:
                        found.add((path, function, ast.unparse(node.func), kind))
                elif isinstance(node, ast.Delete):
                    for target in node.targets:
                        if (isinstance(target, ast.Subscript) and
                                kinds.of(target.value) in ("array", "bytearray", "memoryview")):
                            found.add((path, function, "del " + ast.unparse(target),
                                       kinds.of(target.value)))
                elif isinstance(node, ast.Compare):
                    for op, right in zip(node.ops, node.comparators):
                        if isinstance(op, (ast.In, ast.NotIn)) and kinds.of(right) == "array":
                            found.add((path, function, "in " + ast.unparse(right), "array"))
                elif (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and
                      node.slice.step is not None and
                      not (isinstance(node.slice.step, ast.Constant) and
                           node.slice.step.value == 1) and
                      kinds.of(node.value) in ("array", "bytearray", "memoryview")):
                    found.add((path, function, ast.unparse(node), kinds.of(node.value)))
    return found


def _cpython_names():
    def names(value): return set(name for name in dir(value) if not name.startswith("__"))
    with open(__file__, "rb") as binary, open(__file__, encoding="utf-8") as text:
        return {"array": names(_array.array("I")), "bytearray": names(bytearray()),
                "bytes": names(b""), "memoryview": names(memoryview(b"")), "dict": names({}),
                "set": names(set()), "list": names([]), "str": names(""), "tuple": names(()),
                "int": names(0), "sha256": names(hashlib.sha256()),
                "file_rb": names(binary), "file_r": names(text)}


def listed_findings(native):
    """(file, function, text, class) of the name-based checks; see the module docstring."""
    on_device = set()
    for key, value in native.items():
        if not key.startswith("module_"): on_device |= set(value)
    nowhere = set()
    for key, value in _cpython_names().items():
        nowhere |= value - set(native.get(key, ())) - on_device
    text_methods = (set(native["str"]) | set(native["bytes"])) - set(native["dict"]) - \
        set(native["list"]) - {"format"}
    found = set()
    for path in board_files():
        with open(os.path.join(REPO, path), encoding="utf-8") as source:
            tree = ast.parse(source.read())
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in MODULES:
                        aliases[alias.asname or alias.name] = MODULES[alias.name]
        for function, nodes in _scopes(tree):
            for node in nodes:
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and
                        node.value.id in aliases and not node.attr.startswith("__") and
                        node.attr not in native["module_" + aliases[node.value.id]]):
                    found.add((path, function, ast.unparse(node), "module attribute"))
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                name = node.func.attr
                if name in nowhere:
                    found.add((path, function, ast.unparse(node.func), "no native type"))
                if name in text_methods and node.keywords:
                    found.add((path, function, ast.unparse(node.func), "keyword argument"))
                if name == "decode" and (len(node.args) > 1 or node.keywords):
                    found.add((path, function, ast.unparse(node)[:60], "decode errors"))
    return found


# Every site the name-based checks list, with its assessment. "custom": a
# method of a firmware class that shares a CPython name; "guarded": the
# missing call is a fallback behind hasattr or except; "decode": MicroPython
# ignores the errors argument and raises UnicodeError (a ValueError) on
# invalid UTF-8, and "ascii" keeps valid UTF-8 above 127 instead of dropping
# it; the note says who catches it.
KNOWN = {
    ("access.py", "_now", "time.monotonic", "module attribute"):
        "guarded: host fallback in except AttributeError after time.ticks_ms()",
    ("fsutil.py", "hex_digest", "digest.hexdigest", "no native type"):
        "guarded: except AttributeError -> hexlify(digest())",
    ("geo.py", "_digits", "text.isascii", "no native type"):
        "guarded: defined only when hasattr(str, 'isascii'); the device uses the other branch",
    ("pointstore.py", "_scan_file_steps", "target.truncate", "no native type"):
        "#132: AttributeError caught; the invalid tail stays on flash",
    ("events.py", "serve", "self.release", "no native type"): "custom: EventHub.release",
    ("net.py", "_run", "machine.release", "no native type"):
        "custom: NtripMachine.release",
    ("stakeout.py", "find_target", "self.release", "no native type"): "custom: TargetStore.release",
    ("stakeout.py", "send_set", "self.release", "no native type"): "custom: TargetStore.release",
    ("web.py", "_capture_action", "measurement_session.release", "no native type"):
        "custom: MeasurementSession.release",
    ("web.py", "_serve_event_stream", "events.hub.release", "no native type"):
        "custom: EventHub.release",
    ("web.py", "_stakeout_export", "store.release", "no native type"):
        "custom: TargetStore.release",
    ("web.py", "_stakeout_export", "stakeout_export.readable", "no native type"):
        "custom: stakeout_export.readable()",
    ("stakeout_progress.py", "load", "self.peek", "no native type"): "custom: ProgressLog.peek",
    ("stakeout_progress.py", "read", "self.peek", "no native type"): "custom: ProgressLog.peek",
    ("web.py", "_stakeout_status_of", "stakeout_progress.progress.peek", "no native type"):
        "custom: ProgressLog.peek",
    ("web.py", "_stakeout_remember", "stakeout_progress.progress.peek", "no native type"):
        "custom: ProgressLog.peek",
}
# decode() with an errors argument: (file, function, call) -> who handles the
# UnicodeError. #143 routed the unguarded sites through fsutil.decode_lossy (the
# GNSS type and checksum fields) or a strict decode with its own guard; these
# remain, each with its guard or the reason it needs none.
DECODE = {
    ("discovery.py", "_decode_name", "packet[offset:offset + length].decode('utf-8', 'ignore')"):
        "_questions' except Exception: the mDNS packet is ignored",
    ("gnss.py", "check_command", "sentence.decode('ascii', 'ignore')"):
        "unreached: UartTx.submit's two callers pass text, the GST enable constant and "
        "_handle_gnss_request (a plain body decoded strictly, not UTF-8: 400; a JSON "
        "sentence that is not text: the empty command, #143)",
    ("gnss.py", "run", "raw.decode('ascii', 'ignore')"):
        "except Exception: continue; the comment 'drops exactly the bytes above 127' holds "
        "on CPython only",
    ("net.py", "_parse_status_line", "line.decode('ascii', 'ignore')"):
        "no local guard: a status line with an invalid byte raises UnicodeError; the NTRIP "
        "attempt records unexpected_error and a throttled persistent ERROR (left as found, "
        "follow-up)",
    ("net.py", "_service_requested_scan", "entry[0].decode('utf-8', 'replace')"):
        "except ValueError: the device skips the name (CPython shows it with U+FFFD)",
    ("web.py", "handle_http_client", "header_lines[0].decode('ascii', 'ignore')"):
        "_request_line_valid admitted only ASCII",
    ("web.py", "parse_post_data", "data.decode('utf-8', 'ignore')"):
        "except Exception: a body that is not UTF-8 gives no fields on the device",
}
# Missing on the device and deliberately left: (file, function, text, kind).
TYPED_KNOWN = {
    ("pointstore.py", "_scan_file_steps", "target.truncate", "file"):
        "#132: AttributeError caught; the invalid tail stays on flash",
}


class NativeImportTests(unittest.TestCase):
    def test_every_board_module_imports_in_the_native_binary(self):
        names = [module_name(path) for path in board_files()]
        script = NATIVE_IMPORTS % {"repo": REPO, "extmod": EXTMOD, "names": names}
        rows = [line for line in run_native(script).splitlines() if line.startswith(("OK ", "FAIL "))]
        self.assertEqual([row for row in rows if not row.startswith("OK ")], [])
        self.assertEqual(len(rows), len(names))


NATIVE_IMPORTS = r"""
import os, sys
sys.path.append(%(extmod)r)
import asyncio
sys.modules["uasyncio"] = asyncio          # the board freezes this alias
import machine as _machine


class _Hardware:
    def __init__(self, *args, **kwargs): pass

    def __getattr__(self, name): return lambda *args, **kwargs: None


class RTC(_Hardware):
    def memory(self, *args): return b""


class _Module:
    # An ESP32 module: constants are ints, everything else a hardware class.
    def __init__(self, name, base=None, **names):
        self.__name__, self._base, self._names = name, base, names

    def __getattr__(self, name):
        if name in self._names: return self._names[name]
        if self._base is not None and hasattr(self._base, name): return getattr(self._base, name)
        if name.isupper() and "_" in name: return 1
        return _Hardware


sys.modules["machine"] = _Module("machine", _machine, RTC=RTC)
for name in ("network", "bluetooth", "esp32", "esp"):
    try: __import__(name)
    except ImportError: sys.modules[name] = _Module(name)
sys.path.insert(0, %(repo)r)
for name in %(names)r:
    try:
        __import__(name); print("OK", name)
    except Exception as error:
        print("FAIL", name, type(error).__name__, error)
"""


# Expressions on points = array("I", [1, 2, 3]); the outcome on the board's
# runtime and on support.DeviceArray must agree (an exception type or "ok").
ARRAY_PROBES = ("points.pop()", "points.insert(0, 1)", "points.remove(1)", "points.index(1)",
                "points.count(1)", "points.reverse()", "points.tobytes()", "points.tolist()",
                "points.typecode", "points.itemsize", "points.append(4)", "points.extend([5])",
                "len(points)", "points[-1]", "list(points)", "points == points", "2 in points",
                "delete(points)", "points[::2]", "points[::-1]", "points[::1]",
                "points[1:].pop()", "points[::1].pop()", "(points + points).pop()",
                "points * 2", "2 * points", "shrink(points)")
ARRAY_MODEL_PROBE = r"""
from array import array


def delete(value):
    del value[0]


def shrink(value):
    value[-1:] = array("I")
    return value


for expression in %r:
    points = array("I", [1, 2, 3])
    try:
        eval(expression); print(expression + "|ok")
    except Exception as error:
        print(expression + "|" + type(error).__name__)
"""


class NativeFactTests(unittest.TestCase):
    """The MicroPython 1.28 behaviour the sweep and #141 rely on."""

    def test_the_native_runtime_lacks_what_the_sweep_assumes(self):
        rows = dict(line.split("|", 1) for line in run_native(NATIVE_FACTS).splitlines())
        self.assertEqual(rows["array pop"], "AttributeError")
        self.assertEqual(rows["array del"], "TypeError")
        self.assertEqual(rows["array in"], "NotImplementedError")
        self.assertEqual(rows["array step slice"], "NotImplementedError")
        self.assertEqual(rows["array shrink"], "ok array('I', [1, 2])")
        self.assertEqual(rows["bytearray del"], "TypeError")
        self.assertEqual(rows["bytearray pop"], "AttributeError")
        self.assertEqual(rows["str isalnum"], "AttributeError")
        self.assertEqual(rows["str isascii"], "AttributeError")
        self.assertEqual(rows["decode ignore"], "UnicodeError")
        self.assertEqual(rows["decode ascii"], "ok 'a\\xe9'")
        self.assertEqual(rows["split keyword"], "TypeError")
        native = native_dirs()
        self.assertEqual(native["array"], ["append", "extend"])
        for mode in ("r", "rb", "w", "wb", "a", "r+b"):
            self.assertNotIn("truncate", native["file_" + mode])


# rc15's _trial_label (cfg.py, 395d6ca), verbatim: the CPython oracle of the fix.
RC15_TRIAL_LABEL = """
def _trial_label(values):
    text = values.get("ntrip_mount") or values.get("ntrip_fallback_mount") or ""
    return "".join(c if c.isalnum() and ord(c) < 128 or c in "_- ." else "?"
                   for c in text[:8])
"""

NATIVE_TRIAL_LABEL = r"""
import sys
sys.path.insert(0, %(repo)r)
import cfg
for values in %(cases)r:
    try: print("ok %%r" %% (cfg._trial_label(values),))
    except Exception as error: print(type(error).__name__)
"""


class TrialLabelTests(unittest.TestCase):
    """The NTRIP trial label without str.isalnum, which MicroPython 1.28 lacks."""

    CASES = ({"ntrip_mount": "Mount_01-x.y"}, {"ntrip_mount": "", "ntrip_fallback_mount": "B 2"},
             {"ntrip_mount": "Fl\u00e4che/\u0661\u00b2\"z"}, {"ntrip_mount": None}, {})

    def test_the_label_is_built_on_the_device_runtime(self):
        import cfg
        output = run_native(NATIVE_TRIAL_LABEL % {"repo": REPO, "cases": self.CASES})
        rows = [line for line in output.splitlines() if not line.startswith("[")]
        self.assertEqual(rows, ["ok %r" % (cfg._trial_label(values),) for values in self.CASES])
        self.assertEqual(rows[:3], ["ok 'Mount_01'", "ok 'B 2'", "ok 'Fl?che??'"])

    def test_cpython_labels_equal_rc15_for_every_character(self):
        import cfg
        namespace = {}
        exec(RC15_TRIAL_LABEL, {}, namespace)
        rc15 = namespace["_trial_label"]
        for start in range(0, 0x110000, 8):
            text = "".join(chr(code) for code in range(start, min(start + 8, 0x110000)))
            values = {"ntrip_mount": text}
            self.assertEqual(cfg._trial_label(values), rc15(values), hex(start))
        for values in self.CASES + ({"ntrip_fallback_mount": "x" * 20},):
            self.assertEqual(cfg._trial_label(values), rc15(values), values)
        for values in ({"ntrip_mount": 5}, {"ntrip_mount": b"ab"}):
            outcomes = []
            for function in (cfg._trial_label, rc15):
                try: outcomes.append(("ok", function(values)))
                except Exception as error: outcomes.append(type(error))
            # Inputs that never worked raise the same exception type.
            self.assertEqual(outcomes[0], outcomes[1], values)


class DeviceArrayModelTests(unittest.TestCase):
    """support.DeviceArray behaves as the board's array for every probe, copies included."""

    def test_the_model_agrees_with_the_native_array(self):
        native = dict(line.split("|", 1) for line in
                      run_native(ARRAY_MODEL_PROBE % (ARRAY_PROBES,)).splitlines())
        namespace = {}
        exec(ARRAY_MODEL_PROBE.split("for expression")[0].replace(
            "from array import array", "from support import DeviceArray as array"), namespace)
        for expression in ARRAY_PROBES:
            with self.subTest(expression):
                namespace["points"] = namespace["array"]("I", [1, 2, 3])
                try:
                    eval(expression, namespace); model = "ok"
                except Exception as error:
                    model = type(error).__name__
                self.assertEqual(model, native[expression])
        self.assertEqual(native["points.pop()"], "AttributeError")
        self.assertEqual(native["points[::1]"], "ok")

    def test_copies_stay_device_arrays(self):
        import copy
        points = support.DeviceArray("I", [1, 2, 3])
        for made in (points[:], points[1:], points + points, copy.copy(points),
                     copy.deepcopy({"line": points})["line"]):
            self.assertIs(type(made), support.DeviceArray)
            self.assertFalse(hasattr(made, "pop"))


class SweepTests(unittest.TestCase):
    def test_a_slice_with_step_one_is_supported_and_other_steps_are_not(self):
        folder = tempfile.mkdtemp(prefix="esp-rtk-sweep-steps-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "probe.py"), "w", encoding="utf-8") as target:
            target.write("def f():\n    points = _offsets()\n    a = points[::1]\n"
                         "    b = points[1::1]\n    c = points[::2]\n    d = points[::-1]\n")
        found = typed_findings(native_dirs(), folder, ["probe.py"])
        self.assertEqual(sorted(text for _path, _function, text, _kind in found),
                         ["points[::-1]", "points[::2]"])

    def test_typed_receivers_use_only_what_the_native_type_has(self):
        found = typed_findings(native_dirs())
        self.assertEqual(sorted(found - set(TYPED_KNOWN)), [])
        self.assertEqual(sorted(set(TYPED_KNOWN) - found), [])

    def test_the_contract_sees_the_rc15_pop_sites(self):
        # The analysis is not blind: rc15's pointstore gives both pop() sites.
        rc15 = subprocess.run(["git", "-C", REPO, "show", "395d6ca:pointstore.py"],
                              capture_output=True, text=True)
        if rc15.returncode != 0:
            self.skipTest("rc15 not in this repository's history")
        folder = tempfile.mkdtemp(prefix="esp-rtk-sweep-rc15-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "pointstore.py"), "w", encoding="utf-8") as target:
            target.write(rc15.stdout)
        found = typed_findings(native_dirs(), folder, ["pointstore.py"])
        self.assertEqual(sorted(text for _path, _function, text, kind in found if kind == "array"),
                         ["points.pop", "points.pop"])

    def test_every_name_based_finding_is_assessed(self):
        found = listed_findings(native_dirs())
        decodes = sorted((path, function, text) for path, function, text, kind in found
                         if kind == "decode errors")
        others = set(entry for entry in found if entry[3] != "decode errors")
        self.assertEqual(sorted(others - set(KNOWN)), [])
        self.assertEqual(sorted(set(KNOWN) - others), [])
        self.assertEqual(decodes, sorted(DECODE))


if __name__ == "__main__":
    unittest.main()
