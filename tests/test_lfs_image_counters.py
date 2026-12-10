# SPDX-License-Identifier: AGPL-3.0-only
"""The LittleFS test volume counts block-device calls and models the device's file API.

The device cost of a storage call is dominated by the number of block-device
read calls, so the read-budget tests count them per operation. A volume can
also be remounted with a different geometry and can model MicroPython files,
which have no truncate().
"""
import unittest

import support  # noqa: F401 - MicroPython compatibility

try:
    import littlefs  # noqa: F401
except ImportError:  # pragma: no cover - optional host dependency
    littlefs = None


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class VolumeCounterTests(unittest.TestCase):
    def setUp(self):
        import lfs_image
        import storage_budget_fixtures
        self.lfs_image, self.fixtures = lfs_image, storage_budget_fixtures

    def test_volume_counts_reads_and_erases_per_operation(self):
        volume = self.lfs_image.Volume(blocks=128)
        with volume:
            with self.fixtures.per_op_stats(volume) as stats:
                with volume.open("data.bin", "wb") as target:
                    target.write(b"x" * 9000)
                volume.stat("data.bin")
                volume.rename("data.bin", "moved.bin")
                volume.statvfs("/")
        counters = volume.counters()
        self.assertGreater(counters["reads"], 0)
        self.assertGreater(counters["progs"], 0)
        self.assertGreater(counters["erases"], 0)
        for name in ("open", "write", "close", "stat", "rename", "statvfs"):
            self.assertIn(name, stats, name)
            self.assertGreaterEqual(stats[name]["count"], 1, name)
        self.assertGreater(stats["stat"]["reads"], 0)
        self.assertGreater(stats["statvfs"]["reads"], 0)
        self.assertGreater(stats["close"]["erases"] + stats["write"]["erases"], 0)
        self.assertEqual(stats["stat"]["max_reads"], stats["stat"]["reads"])
        # Per-volume statvfs reports this volume's block count.
        self.assertEqual(volume.statvfs("/")[2], 128)

    def test_remount_with_tuned_geometry(self):
        with self.lfs_image.Volume() as volume:
            with volume.open("small.json", "w") as target:
                target.write('{"value": 1}')
            with volume.open("large.bin", "wb") as target:
                target.write(bytes(range(256)) * 40)
            image = volume.image()
        tuned = self.lfs_image.Volume(image, geometry=self.lfs_image.TUNED_GEOMETRY)
        with tuned:
            self.assertEqual(tuned.geometry["read_size"], 1024)
            with tuned.open("small.json") as source:
                self.assertEqual(source.read(), '{"value": 1}')
            with tuned.open("large.bin", "rb") as source:
                self.assertEqual(source.read(), bytes(range(256)) * 40)
            with tuned.open("small.json", "a") as target:
                target.write("\n")
            image = tuned.image()
        with self.lfs_image.Volume(image) as again:
            with again.open("small.json") as source:
                self.assertEqual(source.read(), '{"value": 1}\n')

    def test_variant_without_truncate(self):
        with self.lfs_image.Volume() as volume:
            with volume.open("tail.bin", "wb") as target:
                target.write(b"abcdef")
            with volume.open("tail.bin", "r+b") as target:
                self.assertTrue(hasattr(target, "truncate"))
        with self.lfs_image.Volume(truncate=False) as device:
            with device.open("tail.bin", "wb") as target:
                target.write(b"abcdef")
            with device.open("tail.bin", "r+b") as target:
                self.assertFalse(hasattr(target, "truncate"))
                with self.assertRaises(AttributeError):
                    target.truncate(3)
            self.assertEqual(device.stat("tail.bin")[6], 6)

    def test_seeded_tracker_has_a_crowded_root_and_a_survey(self):
        volume = self.lfs_image.Volume(blocks=self.fixtures.SEEDED_BLOCKS)
        with volume:
            tracker = self.fixtures.seeded_tracker(volume)
            try:
                self.assertGreaterEqual(len(volume.listdir("/")), 100)
                self.assertTrue(tracker.projects)
                self.assertTrue(tracker.point_store.segments)
            finally:
                self.fixtures.close(tracker)


class VolumeReaderTests(unittest.TestCase):
    """The read side the raw export uses (#138 B4): readinto and a streaming reader.

    A block-level proof: it fails without littlefs-python (#138 D16)."""

    def setUp(self):
        from maintenance_fixtures import require_littlefs
        require_littlefs(self)
        import lfs_image
        self.lfs_image = lfs_image
        self.data = bytes(range(256)) * 36 + b"tail"          # 9220 bytes

    def write(self, volume):
        with volume.open("data.bin", "wb") as target:
            target.write(self.data)

    def read_into(self, source, size=4096):
        buffer, parts, counts = bytearray(size), [], []
        while True:
            count = source.readinto(buffer)
            counts.append(count)
            if not count:
                return b"".join(parts), counts
            parts.append(bytes(buffer[:count]))

    def test_reader_supports_readinto_and_streaming(self):
        for streaming in (False, True):
            with self.subTest(streaming=streaming):
                volume = self.lfs_image.Volume(streaming=streaming)
                with volume:
                    self.write(volume)
                    with volume.open("data.bin", "rb") as source:
                        data, counts = self.read_into(source)
                        # A memoryview slice of the buffer bounds one read.
                        source.seek(0)
                        view = memoryview(bytearray(4096))
                        self.assertEqual(source.readinto(view[:100]), 100)
                        self.assertEqual(bytes(view[:100]), self.data[:100])
                        self.assertEqual(source.read(28), self.data[100:128])
                        self.assertEqual(source.tell(), 128)
                    self.assertEqual(data, self.data)
                    self.assertEqual(counts, [4096, 4096, 1028, 0])
        # Streaming: the reader reads flash as it goes, not all at open.
        volume = self.lfs_image.Volume(streaming=True)
        with volume:
            self.write(volume)
            source = volume.open("data.bin", "rb")
            opened = volume.counters()["reads"]
            buffer, reads = bytearray(1024), []
            while source.readinto(buffer):
                reads.append(volume.counters()["reads"])
            source.close()
            self.assertTrue(source.closed)
            self.assertEqual(len(reads), 10)
            self.assertGreater(reads[0], opened)
            self.assertGreater(reads[-1], reads[0])
            # It writes nothing and, like a device file opened for reading, has no flush.
            before = volume.counters()
            with volume.open("data.bin", "rb") as source:
                self.assertFalse(hasattr(source, "flush"))
                self.assertEqual(source.read(), self.data)
            after = volume.counters()
            self.assertEqual((after["progs"], after["erases"]),
                             (before["progs"], before["erases"]))
            # Text reads keep the whole-file reader.
            with volume.open("small.txt", "w") as target:
                target.write("line 1\nline 2\n")
            with volume.open("small.txt") as source:
                self.assertEqual(list(source), ["line 1\n", "line 2\n"])
        # The default reader takes the whole file at open (the read budgets rely on it).
        default = self.lfs_image.Volume()
        with default:
            self.write(default)
            source = default.open("data.bin", "rb")
            opened = default.counters()["reads"]
            source.readinto(bytearray(1024))
            self.assertEqual(default.counters()["reads"], opened)
            source.close()

if __name__ == "__main__":
    unittest.main()
