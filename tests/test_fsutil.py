# SPDX-License-Identifier: AGPL-3.0-only
"""Shared leaf helpers retain the callers' byte formats and clock patch seams."""
import ast
import os
from pathlib import Path
import unittest
from unittest import mock

import support  # noqa: F401 - installs the MicroPython compatibility modules
import access
import cfg_factory
import esptel
import fanout
import field_diagnostics
import fsutil
import gnss
import identity
import pointstore
import stakeout
import stakeout_session
from source_checks import has_internal_sources
from tracking import Tracker
import tracking.journal as journal
from tracking.guards import _new_inventory_epoch


class TestLeafHelpers(unittest.TestCase):
    def test_leaf_module_imports_only_platform_modules(self):
        tree = ast.parse(Path(fsutil.__file__).read_text(encoding="utf-8"))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add(node.module)
        self.assertLessEqual(imports, {"os", "time", "ubinascii", "ujson"})
        self.assertIs(fanout.constant_time_equal, access.constant_time_equal)

    def test_missing_file_errno_is_preserved(self):
        self.assertEqual(fsutil._ENOENT, 2)
        self.assertEqual(pointstore._ENOENT, 2)
        self.assertEqual(stakeout._ENOENT, 2)
        self.assertEqual(field_diagnostics._ENOENT, 2)

    def test_ticks_keep_platform_and_host_fallback(self):
        with mock.patch.object(fsutil.time, "ticks_us", return_value=123, create=True):
            self.assertEqual(fsutil._ticks_us(), 123)
            self.assertEqual(stakeout_session._ticks_us(), 123)
        clock = mock.Mock()
        clock.ticks_us.return_value = 456
        with mock.patch.object(stakeout_session, "time", clock):
            self.assertEqual(stakeout_session._ticks_us(), 456)
        with mock.patch.object(fsutil.time, "ticks_us", side_effect=AttributeError, create=True), \
                mock.patch.object(fsutil.time, "time", return_value=1.25):
            self.assertEqual(fsutil._ticks_us(), 1250000)

    def test_elapsed_wrap_clamp_and_existing_fallbacks(self):
        clock = mock.Mock(return_value=3)
        with mock.patch.object(fsutil.time, "ticks_diff", return_value=8):
            self.assertEqual(fsutil.elapsed_us(995, clock), 8)
        with mock.patch.object(fsutil.time, "ticks_diff", return_value=-8):
            self.assertEqual(fsutil.elapsed_us(995, clock), 0)
        for error in (AttributeError, TypeError):
            with self.subTest(error=error), \
                    mock.patch.object(fsutil.time, "ticks_diff", side_effect=error):
                self.assertEqual(fsutil.elapsed_us(10, lambda: 15), 5)
                self.assertEqual(fsutil.elapsed_us(20, lambda: 15), 0)
                with self.assertRaises(error):
                    fsutil.elapsed_us(10, lambda: 15, fallback=False)

    def test_existing_module_and_tracker_clock_patch_targets_still_drive_elapsed(self):
        with mock.patch.object(fsutil.time, "ticks_diff", side_effect=lambda a, b: a - b):
            with mock.patch.object(gnss, "_ticks_us", return_value=42):
                self.assertEqual(gnss._elapsed_us(12), 30)
            with mock.patch.object(pointstore, "_ticks_us", return_value=42):
                self.assertEqual(pointstore._elapsed(12), 30)
            tracker = Tracker.__new__(Tracker)
            tracker.append_profile_us, tracker.append_profile_max_us = {}, {}
            with mock.patch.object(tracker, "_ticks_us", return_value=42):
                tracker._profile_add("test", 12)
            self.assertEqual(tracker.append_profile_us, {"test": 30})
            self.assertEqual(tracker.append_profile_max_us, {"test": 30})

    def test_whole_owner_clock_replacement_controls_ticks_elapsed_and_fallback(self):
        for owner, elapsed in ((gnss, gnss._elapsed_us),
                               (pointstore, pointstore._elapsed)):
            clock = mock.Mock()
            clock.ticks_us.return_value = 3
            clock.ticks_diff.return_value = 8
            with self.subTest(owner=owner.__name__), mock.patch.object(owner, "time", clock):
                self.assertEqual(owner._ticks_us(), 3)
                self.assertEqual(elapsed(995), 8)
                clock.ticks_diff.assert_called_once_with(3, 995)
                clock.ticks_us.side_effect = AttributeError
                clock.time.return_value = 1.25
                clock.ticks_diff.side_effect = AttributeError
                self.assertEqual(owner._ticks_us(), 1250000)
                self.assertEqual(elapsed(1249900), 100)
        tracker = Tracker.__new__(Tracker)
        tracker.append_profile_us, tracker.append_profile_max_us = {}, {}
        clock = mock.Mock()
        clock.ticks_us.return_value = 3
        clock.ticks_diff.return_value = 8
        with mock.patch.object(journal, "time", clock):
            self.assertEqual(tracker._ticks_us(), 3)
            tracker._profile_add("wrapped", 995)
            clock.ticks_diff.assert_called_once_with(3, 995)
            clock.ticks_us.side_effect = AttributeError
            clock.time.return_value = 1.25
            clock.ticks_diff.side_effect = AttributeError
            tracker._profile_add("fallback", 1249900)
        self.assertEqual(tracker.append_profile_us, {"wrapped": 8, "fallback": 100})

    def test_checksum_text_bytes_and_non_ascii_codepoints_are_not_reencoded(self):
        for payload, expected in (("", 0), (b"", 0), ("ABC", 0x40),
                                  (b"ABC", 0x40), (b"\x00\xff", 255),
                                  ("\u0100\x01", 257)):
            with self.subTest(payload=payload):
                self.assertEqual(fsutil.xor_checksum(payload), expected)
        self.assertEqual(esptel.xor_checksum("ABC"), "40")
        self.assertEqual(esptel.xor_checksum("\x0a"), "0A")
        self.assertEqual(esptel.xor_checksum("\u0100"), "100")

    def test_hexadecimal_case_and_digest_only_fallback(self):
        data = b"\x00\x01\xab\xff"
        self.assertEqual(fsutil.hex_lower(data), "0001abff")
        self.assertEqual(fsutil.hex_upper(data), "0001ABFF")
        self.assertEqual(identity._hex(data), "0001ABFF")
        self.assertEqual(stakeout._hex(data), "0001abff")

        class DigestOnly:
            def digest(self):
                return data

        class NativeDigest:
            def hexdigest(self):
                return "native-unchanged"

        self.assertEqual(fsutil.hex_digest(DigestOnly()), "0001abff")
        self.assertEqual(Tracker._hex_digest(DigestOnly()), "0001abff")
        self.assertEqual(fsutil.hex_digest(NativeDigest()), "native-unchanged")

    def test_random_callers_retain_entropy_length_prefix_and_case(self):
        cases = ((access._token, 16, "ab" * 16),
                 (identity.generate_device_code, 6, "AB" * 6),
                 (identity.generate_stream_token, 16, "AB" * 16),
                 (cfg_factory.generate_ap_password, 6, "gnss-" + "ab" * 6),
                 (cfg_factory.new_boot_id, 4, "ab" * 4),
                 (field_diagnostics.new_id, 8, "ab" * 8),
                 (_new_inventory_epoch, 4, "ab" * 4))
        for function, count, expected in cases:
            with self.subTest(function=function.__name__), \
                    mock.patch.object(os, "urandom", return_value=b"\xab" * count) as random:
                self.assertEqual(function(), expected)
                random.assert_called_once_with(count)
        with mock.patch.object(os, "urandom", return_value=b"") as random:
            self.assertEqual(access._token(bytes_count=0), "")
            random.assert_called_once_with(0)

    def test_constant_time_comparison_retains_text_coercion_and_accepts_wire_bytes(self):
        cases = (("secret", "secret", True), ("secret", "Secret", False),
                 ("a", "a\x00", False), (None, "", True), (0, "", True),
                 (123, "123", True), (b"secret", "secret", True),
                 ("secret", b"secret", True), (b"\xff", b"\xff", True),
                 (b"\xff", b"\xfe", False), (b"", None, True),
                 (b"x", "b'x'", False), (bytearray(b"x"), "bytearray(b'x')", True))
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(access.constant_time_equal(left, right), expected)
                self.assertEqual(fanout.constant_time_equal(left, right), expected)


RC18 = "4400c0d"          # the rc18 firmware batch P starts from (#146)
FIRMWARE = ("access.py", "ble.py", "cfg_store.py", "field_diagnostics.py", "identity.py",
            "parallel_benchmark.py", "pointstore.py", "tracking/archive.py",
            "tracking/journal.py")


def _rc18_fsutil():
    """fsutil.py as rc18 ships it, from git, as a module of its own."""
    import subprocess
    import types
    source = subprocess.run(["git", "-C", str(Path(fsutil.__file__).parent), "show",
                             RC18 + ":fsutil.py"], capture_output=True, check=True,
                            text=True).stdout
    module = types.ModuleType("fsutil_rc18")
    exec(compile(source, "fsutil_rc18.py", "exec"), module.__dict__)
    return module


class _TracingFs:
    """The fs of replace_json: every call in order, with folder-relative paths."""

    def __init__(self, folder, trace, rename=None):
        self.folder, self.trace, self._rename = folder, trace, rename

    def _name(self, path):
        return os.path.relpath(path, self.folder)

    def stat(self, path):
        self.trace.append(("stat", self._name(path)))
        return os.stat(path)

    def remove(self, path):
        self.trace.append(("remove", self._name(path)))
        return os.remove(path)

    def rename(self, source, target):
        self.trace.append(("rename", self._name(source), self._name(target)))
        if self._rename is not None:
            return self._rename(source, target)
        return os.rename(source, target)


def _publication_files(folder):
    result = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), "rb") as source: result[name] = source.read()
    return result


@unittest.skipUnless(has_internal_sources(Path(fsutil.__file__).parent), "Requires internal RC history")
class ReplaceJsonEqualityTests(unittest.TestCase):
    """#146 P-R1 (§15.1): without a hook replace_json behaves exactly as rc18.

    Every call shape the firmware callers use runs once with this tree's helper and once
    with rc18's (from git), on identical folders: the order of filesystem calls and
    owner callbacks, the stored bytes and the outcome are equal. Without a fault this
    cannot show the fix; it proves the default stays byte-identical."""

    @classmethod
    def setUpClass(cls):
        cls.rc18 = _rc18_fsutil()

    def run_shape(self, helper, shape, folder):
        path = os.path.join(folder, "value.json")
        trace = []
        if shape["present"]:
            with open(path, "w") as target: target.write(shape["old"])
        kwargs = {}
        for key in ("tmp", "previous", "unreadable"):
            if shape.get(key):
                kwargs[key] = os.path.join(folder, shape[key])

        def writer(name):
            trace.append(("writer", os.path.relpath(name, folder)))
            with open(name, "w") as target: target.write('{"value": "new"}')

        def validate(name):
            trace.append(("validate", os.path.relpath(name, folder)))
            try:
                with open(name) as source: return '"value"' in source.read()
            except OSError:
                return False
        try:
            outcome = ("ok", helper.replace_json(path, writer, validate,
                                                  fs=_TracingFs(folder, trace), **kwargs))
        except Exception as error:
            outcome = (type(error).__name__, str(error))
        return outcome, trace, _publication_files(folder)

    SHAPES = (
        {"label": "target absent", "present": False},
        {"label": "target present", "present": True, "old": '{"value": "old"}'},
        {"label": "unreadable set, target valid (cfg_store)", "present": True,
         "old": '{"value": "old"}', "unreadable": "value.json.unreadable"},
        {"label": "unreadable set, target invalid (cfg_store)", "present": True,
         "old": "{", "unreadable": "value.json.unreadable"},
        {"label": "own tmp and previous (ble)", "present": True, "old": '{"value": "old"}',
         "tmp": "bond.tmp", "previous": "bond.previous"},
        {"label": "own tmp and previous, target absent (ble)", "present": False,
         "tmp": "bond.tmp", "previous": "bond.previous"},
    )

    def test_every_call_shape_equals_rc18_without_a_hook(self):
        import tempfile
        for shape in self.SHAPES:
            with self.subTest(shape["label"]):
                results = []
                for helper in (self.rc18, fsutil):
                    with tempfile.TemporaryDirectory() as folder:
                        results.append(self.run_shape(helper, shape, folder))
                self.assertEqual(results[1], results[0])
                self.assertEqual(results[1][0][0], "ok")

    def test_every_firmware_caller_uses_a_tested_shape_and_only_the_point_store_a_hook(self):
        root = Path(fsutil.__file__).parent
        callers = {}
        for name in FIRMWARE:
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and
                        node.func.id == "replace_json"):
                    callers.setdefault(name, []).append(
                        sorted(keyword.arg for keyword in node.keywords))
        self.assertEqual(sorted(callers), sorted(set(FIRMWARE) - {"access.py"}))
        tested = {"fs", "tmp", "previous", "unreadable"}
        for name, calls in callers.items():
            for keywords in calls:
                with self.subTest(caller=name, keywords=keywords):
                    # The point-store manifest is the one hooked publication (P-R2).
                    allowed = tested | {"on_publish"} if name == "pointstore.py" else tested
                    self.assertLessEqual(set(keywords), allowed)
                    self.assertIn("fs", keywords)


class ReplaceJsonPublishHookTests(unittest.TestCase):
    """#146 P-R1 (§15.1): on_publish() runs after validate(tmp), immediately before the
    first rename; afterwards the helper cleans up only its own manifest candidates."""

    def setUp(self):
        import tempfile
        self.folder = tempfile.mkdtemp(prefix="esp-rtk-publish-hook-")
        self.addCleanup(__import__("shutil").rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "store.segments.json")
        self.trace = []

    def writer(self, name):
        self.trace.append(("writer", os.path.relpath(name, self.folder)))
        with open(name, "w") as target: target.write('{"generation": 2}')

    def validate(self, name):
        self.trace.append(("validate", os.path.relpath(name, self.folder)))
        with open(name) as source: return '"generation"' in source.read()

    def hook(self):
        self.trace.append(("on_publish",))

    def replace(self, rename=None):
        return fsutil.replace_json(self.path, self.writer, self.validate,
                                   fs=_TracingFs(self.folder, self.trace, rename),
                                   on_publish=self.hook)

    def test_on_publish_runs_before_main_to_previous_and_before_tmp_to_main_without_target(self):
        for present in (True, False):
            with self.subTest(target_present=present):
                del self.trace[:]
                for name in os.listdir(self.folder): os.remove(os.path.join(self.folder, name))
                if present:
                    with open(self.path, "w") as target: target.write('{"generation": 1}')
                self.replace()
                calls = [entry[0] for entry in self.trace]
                self.assertEqual(calls.count("on_publish"), 1)
                hook = calls.index("on_publish")
                # After the temporary file was written and verified ...
                self.assertLess(calls.index("writer"), hook)
                self.assertLess(self.trace.index(("validate", "store.segments.json.tmp")), hook)
                # ... and immediately before the first rename, nothing fallible between.
                first = calls.index("rename")
                self.assertEqual(first, hook + 1)
                self.assertEqual(self.trace[first],
                                 ("rename", "store.segments.json", "store.segments.json.previous")
                                 if present else
                                 ("rename", "store.segments.json.tmp", "store.segments.json"))
                with open(self.path) as source:
                    self.assertEqual(source.read(), '{"generation": 2}')

    def test_without_valid_tmp_the_hook_never_runs(self):
        self.validate = lambda name: False
        with self.assertRaises(ValueError):
            self.replace()
        self.assertNotIn(("on_publish",), self.trace)

    def test_helper_cleanup_after_the_hook_touches_only_manifest_candidates(self):
        segment = os.path.join(self.folder, "store.g00000002-0001.pjs")
        with open(segment, "w") as target: target.write("[3]\n")
        with open(self.path, "w") as target: target.write('{"generation": 1}')

        def rename(source, target):
            if source.endswith(".tmp"):
                raise OSError(5, "definite promotion failure")     # nothing moved
            return os.rename(source, target)
        with self.assertRaises(OSError):
            self.replace(rename)
        calls = [entry[0] for entry in self.trace]
        hook = calls.index("on_publish")
        after = self.trace[hook + 1:]
        # The backup is restored over the target, the temporary file discarded ...
        self.assertIn(("rename", "store.segments.json.previous", "store.segments.json"), after)
        self.assertIn(("remove", "store.segments.json.tmp"), after)
        # ... and nothing but manifest candidates is touched after the attempt.
        for entry in after:
            for name in entry[1:]:
                self.assertTrue(name.startswith("store.segments.json"), entry)
        self.assertEqual(sorted(os.listdir(self.folder)),
                         ["store.g00000002-0001.pjs", "store.segments.json"])
        with open(self.path) as source: self.assertEqual(source.read(), '{"generation": 1}')
        with open(segment) as source: self.assertEqual(source.read(), "[3]\n")


if __name__ == "__main__":
    unittest.main()
