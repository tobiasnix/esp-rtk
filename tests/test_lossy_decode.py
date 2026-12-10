# SPDX-License-Identifier: AGPL-3.0-only
"""#143: fsutil.decode_lossy, the device-proof form of decode("utf-8", "ignore").

MicroPython 1.28 ignores the errors argument of bytes.decode() and raises
UnicodeError on invalid UTF-8. decode_lossy takes bytes, bytearray or a
memoryview (also a slice), tries the strict decode first and only on
UnicodeError rebuilds the text by CPython's rules (each maximal invalid
subpart is dropped) into an output buffer allocated once at the input's
size. On CPython it therefore equals decode("utf-8", "ignore") for every
input. MicroPython's strict decoder only checks the byte structure (lead
byte class, number of continuation bytes; py/unicode.c utf8_check): it
accepts overlongs (C0, C1, E0 80-9F, F0 80-8F), surrogates (ED A0-BF) and
code points above U+10FFFF (F4 90-BF, F5-F7). Such an input comes back on
the device as that decoder gives it; every input it rejects gets CPython's
result. The native classes pin both statements over a generated corpus in
every buffer type, the decoder model below, and the linear cost.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import itertools
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest

import fsutil
from maintenance_fixtures import MICROPYTHON

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# One byte of each class the decoders tell apart.
CLASSES = (0x00, 0x41, 0x7F, 0x80, 0x8F, 0x90, 0x9F, 0xA0, 0xBF, 0xC0, 0xC1, 0xC2, 0xDF,
           0xE0, 0xE1, 0xEC, 0xED, 0xEE, 0xEF, 0xF0, 0xF1, 0xF3, 0xF4, 0xF5, 0xF7, 0xF8,
           0xFB, 0xFC, 0xFE, 0xFF)
CONTINUATIONS = (0x80, 0x8F, 0x90, 0x9F, 0xA0, 0xBF)
SPECIAL = (
    b"", b"plain ascii", "Gr\u00fc\u00dfe".encode(), "\u20ac and \U0001f600".encode(),
    b"\xc0\x80", b"\xc0\xaf", b"\xc1\xbf", b"\xe0\x80\x80", b"\xe0\x9f\xbf", b"\xe0\xa0\x80",
    b"\xf0\x80\x80\x80", b"\xf0\x8f\xbf\xbf", b"\xf0\x90\x80\x80",            # overlongs, edges
    b"\xed\xa0\x80", b"\xed\xbf\xbf", b"\xed\xa0\xbd\xed\xb2\xa9", b"\xed\x9f\xbf",  # surrogates
    b"\xf4\x8f\xbf\xbf", b"\xf4\x90\x80\x80", b"\xf5\x80\x80\x80", b"\xf7\xbf\xbf\xbf",
    b"\xf8\x88\x80\x80\x80", b"\xfc\x84\x80\x80\x80\x80",
    b"\xe2\x82", b"\xe2\x82A", b"\xf0\x9f\x98", b"\xf0\x9f\x98A", b"\xf0\x9f", b"\xc3",
    b"ok\xc3", b"\xc3\xa9\xff", b"a\xffb\xfec", b"\x80\x80\x80", b"\xe2\x28\xa1",
    b"X: \xff", b"%s\xff" % ("\u00e4" * 200).encode(), b"\xff" * 64)


def corpus():
    """Every single byte, every pair of classes, lead + continuation triples and
    quadruples, truncations, the special cases and a seeded random sample."""
    items = [bytes([value]) for value in range(256)]
    items += [bytes(pair) for pair in itertools.product(CLASSES, repeat=2)]
    leads = [value for value in CLASSES if value >= 0xC0]
    for lead in leads:
        for tail in itertools.product(CONTINUATIONS + (0x41,), repeat=2):
            items.append(bytes((lead,) + tail))
        for tail in itertools.product(CONTINUATIONS[::2] + (0x41,), repeat=3):
            items.append(bytes((lead,) + tail))
    valid = ["\u00e9", "\u20ac", "\U0001f600", "\uabcd", "\u07ff", "\u0800", "\uffff", "\U00010000", "\U0010ffff"]
    for text in valid:
        raw = text.encode()
        for cut in range(1, len(raw)):
            for after in (b"", b"A", b"\xc3\xa9", b"\xff"):
                items.append(raw[:cut] + after)
                items.append(b"x" + raw[:cut] + raw[:cut] + after)
    items += list(SPECIAL)
    rng = random.Random(143)
    alphabet = CLASSES + CONTINUATIONS + (0x20, 0x3A, 0x61)
    for _ in range(3000):
        items.append(bytes(rng.choice(alphabet) for _ in range(rng.randint(1, 12))))
    return sorted(set(items))


def micropython_accepts(data):
    """py/unicode.c utf8_check of MicroPython 1.28: structure only."""
    need = 0
    for value in data:
        if need:
            if value & 0xC0 != 0x80:
                return False
            need -= 1
        elif value >= 0xF8 or 0x80 <= value < 0xC0:
            return False
        elif value >= 0xC0:
            need = (0xE5 >> ((value >> 3) & 0x6)) & 3
    return need == 0


def cpython_valid(data):
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def buffers(data):
    """data as bytes, bytearray, memoryview of each, and sliced memoryviews."""
    framed = b"!" + data + b"?"
    return [("bytes", data), ("bytearray", bytearray(data)), ("memoryview", memoryview(data)),
            ("memoryview_slice", memoryview(framed)[1:-1]),
            ("bytearray_view_slice", memoryview(bytearray(framed))[1:len(framed) - 1])]


class HostTests(unittest.TestCase):
    def test_equals_cpython_ignore_for_the_corpus_in_every_buffer_type(self):
        for data in corpus():
            expected = data.decode("utf-8", "ignore")
            for kind, buffer in buffers(data):
                with self.subTest(data=data, kind=kind):
                    self.assertEqual(fsutil.decode_lossy(buffer), expected)

    def test_there_is_no_replace_mode(self):
        with self.assertRaises(TypeError):
            fsutil.decode_lossy(b"\xff", True)
        self.assertFalse(hasattr(fsutil, "_REPLACEMENT"))

    def test_valid_input_takes_one_strict_decode_only(self):
        calls = []

        class Recorded(bytes):
            def decode(self, *args):
                calls.append(args)
                return bytes.decode(self, *args)
        self.assertEqual(fsutil.decode_lossy(Recorded("Gr\u00fc\u00dfe".encode())), "Gr\u00fc\u00dfe")
        self.assertEqual(calls, [()])

    def test_the_decoder_model_differs_from_cpython_only_where_documented(self):
        laxer = [data for data in corpus() if micropython_accepts(data) and not cpython_valid(data)]
        stricter = [data for data in corpus() if cpython_valid(data) and not micropython_accepts(data)]
        self.assertEqual(stricter, [])
        self.assertTrue(laxer)
        for data in laxer:
            with self.subTest(data=data):
                # Overlong, surrogate or above U+10FFFF: the documented difference.
                self.assertTrue(any(value in (0xC0, 0xC1, 0xE0, 0xED, 0xF0, 0xF4, 0xF5, 0xF6, 0xF7)
                                    for value in data))


NATIVE = r"""
import gc, json, sys, time
sys.path.insert(0, sys.argv[1])
import fsutil
with open(sys.argv[2]) as source: items = [bytes.fromhex(item) for item in json.load(source)]


def buffers(data):
    framed = b"!" + data + b"?"
    return [bytes(data), bytearray(data), memoryview(data), memoryview(framed)[1:-1],
            memoryview(bytearray(framed))[1:len(framed) - 1]]


rows = []
for data in items:
    try:
        data.decode(); strict = True
    except UnicodeError:
        strict = False
    row = [strict]
    for buffer in buffers(data):
        try: row.append(fsutil.decode_lossy(buffer).encode().hex())
        except Exception as error: row.append("raised " + type(error).__name__)
    rows.append(row)


def cost(data, rounds=200):
    fsutil.decode_lossy(data)
    gc.collect(); gc.disable()
    before = gc.mem_alloc(); fsutil.decode_lossy(data); allocated = gc.mem_alloc() - before
    gc.enable(); gc.collect()
    started = time.ticks_us()
    for _ in range(rounds): fsutil.decode_lossy(data)
    return [allocated, time.ticks_diff(time.ticks_us(), started) / rounds]


def seconds(data):
    best = None
    for _ in range(3):
        gc.collect()
        started = time.ticks_us()
        fsutil.decode_lossy(data)
        took = time.ticks_diff(time.ticks_us(), started)
        best = took if best is None or took < best else best
    return best


header = b"GET /api/tracking?view=status HTTP/1.1\r\nHost: rtk.local\r\nX-Note: " + b"\xc3\xa4" * 4
header += b"a" * (512 - len(header))
costs = {"valid_512": cost(header), "one_invalid_512": cost(header[:-1] + b"\xff"),
         "all_invalid_512": cost(b"\xff" * 512), "truncated_512": cost(b"\xe2\x82" * 256),
         "mixed_512": cost(b"\xe2\x82\xac\xff" * 128)}
# Time against size: 16, 128 and 256 KiB of 0xFF, and of a euro sign followed by 0xFF.
timing = {}
for name, unit in (("ff", b"\xff"), ("euro_ff", b"\xe2\x82\xac\xff")):
    timing[name] = [seconds(unit * (size // len(unit))) for size in (16384, 131072, 262144)]
with open(sys.argv[3], "w") as target:
    json.dump({"rows": rows, "costs": costs, "timing": timing}, target)
"""


def run_native():
    if not os.path.exists(MICROPYTHON):
        raise unittest.SkipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-decode-")
    try:
        items, script, out = (os.path.join(folder, name) for name in ("items.json", "probe.py",
                                                                         "out.json"))
        with open(items, "w") as target: json.dump([data.hex() for data in corpus()], target)
        with open(script, "w") as target: target.write(NATIVE)
        result = subprocess.run([MICROPYTHON, "-X", "heapsize=64M", script, REPO, items, out],
                                capture_output=True, text=True, timeout=300, cwd=folder)
        if result.returncode != 0:
            raise AssertionError(result.stderr[-2000:] + result.stdout[-2000:])
        with open(out) as source: return json.load(source)
    finally:
        shutil.rmtree(folder, True)


_NATIVE = []


def native():
    if not _NATIVE: _NATIVE.append(run_native())
    return _NATIVE[0]


class NativeTests(unittest.TestCase):
    def test_never_raises_and_equals_cpython_wherever_the_device_rejects(self):
        rows = native()["rows"]
        items = corpus()
        self.assertEqual(len(rows), len(items))
        for data, (strict, *results) in zip(items, rows):
            with self.subTest(data=data):
                self.assertEqual(strict, micropython_accepts(data))
                # bytes, bytearray, memoryview and two sliced memoryviews
                self.assertEqual(len(results), 5)
                if strict:
                    # The device decoder's own result: the input bytes as text.
                    self.assertEqual(results, [data.hex()] * 5)
                else:
                    self.assertEqual(results, [data.decode("utf-8", "ignore").encode().hex()] * 5)

    def test_cost_on_a_512_byte_header(self):
        costs = native()["costs"]
        # Fast path: the strict decode's own string, nothing else.
        self.assertLess(costs["valid_512"][0], 1024)
        for name in ("one_invalid_512", "all_invalid_512", "truncated_512", "mixed_512"):
            # One output buffer of the input's size, its slice and their text.
            self.assertLess(costs[name][0], 4 * 512, name)

    def test_time_grows_linearly_with_the_size(self):
        timing = native()["timing"]
        self.assertEqual(sorted(timing), ["euro_ff", "ff"])
        for name, (small, large, largest) in timing.items():
            with self.subTest(name, microseconds=(small, large, largest)):
                # 8 and 16 times the input: linear about 8 and 16, at most twice that.
                self.assertLess(large, 16 * max(small, 1), name)
                self.assertLess(largest, 32 * max(small, 1), name)


if __name__ == "__main__":
    unittest.main()
