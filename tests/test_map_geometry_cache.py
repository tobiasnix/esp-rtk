# SPDX-License-Identifier: AGPL-3.0-only
"""Exact map geometry evidence and bounded fallback across store lifecycles."""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401
import pointstore
from pointstore import FlashPointStore
from benchmark_map import ReadProbe


class TestMapGeometryCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'points')
        self.store = FlashPointStore(self.path)
        self.addCleanup(self.store.close)

    def append(self, order, line='line-a'):
        coordinate = [-18000000000 + order, 9000000000 - order, -100000 + order]
        self.store.append(order, line, coordinate, {'record_order': order})
        return coordinate

    def test_cold_scan_populates_exact_geometry_without_map_flash_reads(self):
        expected = [self.append(n) for n in range(1, 31)]
        self.store.close()
        cold = FlashPointStore(self.path)
        self.addCleanup(cold.close)
        with mock.patch('pointstore.open', side_effect=AssertionError('map flash read'), create=True):
            self.assertEqual(list(cold.iter_map_coordinates('line-a', 3, 28, 3)), expected[3:28:3])
        self.assertEqual(cold._geometry_count, 30)
        self.assertEqual(sum(len(keys) * support.host_array(keys).itemsize +
                             len(values) * support.host_array(values).itemsize
                             for keys, values in cold._geometry.values()), 30 * 28)

    def test_full_vertex_and_line_caps_fall_back_to_identical_flash_geometry(self):
        with mock.patch.object(pointstore, 'MAP_GEOMETRY_VERTICES', 3), \
                mock.patch.object(pointstore, 'MAP_GEOMETRY_LINES', 1):
            expected = [self.append(n) for n in range(1, 7)]
            other = self.append(7, 'line-b')
        self.assertEqual(self.store._geometry_count, 3)
        self.assertEqual(len(self.store._geometry), 1)
        probe = ReadProbe()
        with mock.patch('pointstore.open', probe.open, create=True):
            self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)
            self.assertEqual(list(self.store.iter_map_coordinates('line-b')), [other])
        self.assertTrue(probe.handles)
        self.assertTrue(all(handle.closed for handle in probe.handles))

    def test_actual_payload_cap_and_independent_line_cap(self):
        for order in range(1, pointstore.MAP_GEOMETRY_VERTICES + 2):
            self.append(order)
        self.assertEqual(self.store._geometry_count, pointstore.MAP_GEOMETRY_VERTICES)
        raw_bytes = sum(len(keys) * support.host_array(keys).itemsize +
                        len(values) * support.host_array(values).itemsize
                        for keys, values in self.store._geometry.values())
        self.assertEqual(raw_bytes, 114688)
        self.assertLessEqual(raw_bytes, 128 * 1024)
        self.store._clear_geometry()
        with mock.patch.object(pointstore, 'MAP_GEOMETRY_LINES', 1):
            self.store._remember_geometry('one', 1, [1, 2, 3])
            self.store._remember_geometry('two', 2, [4, 5, 6])
        self.assertEqual(self.store._geometry_count, 1)
        self.assertEqual(list(self.store._geometry), ['one'])

    def test_hole_between_cached_locators_uses_only_its_flash_record(self):
        expected = [self.append(n) for n in range(1, 6)]
        keys, values = self.store._geometry['line-a']
        # The device's array has no item deletion; an empty slice assignment shrinks it.
        keys[2:3] = support.host_array(keys)[:0]
        values[6:9] = support.host_array(values)[:0]
        decoded = []
        original = self.store._decode
        def record(value, include_measurement=True):
            decoded.append(value[1])
            return original(value, include_measurement)
        with mock.patch.object(self.store, '_decode', record):
            self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)
        self.assertEqual(decoded, [3])

    def test_missing_entry_or_old_generation_cannot_supply_wrong_coordinates(self):
        expected = [self.append(n) for n in range(1, 6)]
        entry = self.store._geometry.pop('line-a')
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)
        self.store._geometry['line-a'] = entry
        entry[1][0] = 123
        self.store._geometry_generation -= 1
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)

    def test_undo_append_and_inflight_snapshot_do_not_alias_positions(self):
        expected = [self.append(n) for n in range(1, 5)]
        snapshot = self.store.iter_map_coordinates('line-a')
        self.assertEqual(next(snapshot), expected[0])
        self.store.remove_last(5, 'line-a')
        added = self.append(6)
        self.assertEqual(list(snapshot), expected[1:])
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected[:-1] + [added])
        self.store.close()
        self.store.load()
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected[:-1] + [added])

    def test_rewrite_and_new_generation_with_same_offsets_never_reuse_old_geometry(self):
        expected = [self.append(1), self.append(3)]
        self.append(4, 'line-b')
        asyncio.run(self.store.rewrite_async(['line-a']))
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)
        self.assertEqual(list(self.store.iter_map_coordinates('line-b')), [])
        self.store.remove_all()
        self.store = FlashPointStore(self.path)
        self.addCleanup(self.store.close)
        changed = [12345678901, -8765432109, 777]
        self.store.append(1, 'line-a', changed, {})
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), [changed])

    def test_unsupported_q_and_failed_optional_allocation_fall_back(self):
        original = pointstore.array
        def without_q(code, *args):
            if code == 'q':
                raise ValueError('unsupported q')
            return original(code, *args)
        with mock.patch.object(pointstore, 'array', without_q):
            uncached = FlashPointStore(self.path)
        self.addCleanup(uncached.close)
        uncached.append(1, 'line-a', [12345678901, -8765432109, -7], {})
        self.assertEqual(uncached._geometry_count, 0)
        self.assertEqual(list(uncached.iter_map_coordinates('line-a')),
                         [[12345678901, -8765432109, -7]])
        # An optional-cache failure after a durable append does not reject it.
        with mock.patch.object(pointstore, 'array', side_effect=MemoryError):
            self.store._remember_geometry('line-b', 1, [1, 2, 3])
        self.assertEqual(self.store._geometry_count, 0)

    def test_disabled_cache_never_allocates_geometry_on_append_or_reload(self):
        self.store.close()
        original = pointstore.array
        def without_geometry(code, *args):
            if code == 'q':
                raise AssertionError('disabled geometry allocation')
            return original(code, *args)
        with mock.patch.object(pointstore, 'array', without_geometry):
            store = FlashPointStore(self.path, geometry_cache=False)
            self.addCleanup(store.close)
            expected = [[12345678901, -8765432109, -7]]
            store.append(1, 'line-a', expected[0], {})
            store.close()
            store.load()
            self.assertEqual(store._geometry_count, 0)
            self.assertEqual(list(store.iter_map_coordinates('line-a')), expected)

    def test_optional_lookup_allocation_or_growth_failure_uses_flash_snapshot(self):
        expected = [self.append(n) for n in range(1, 6)]
        class FailingGrowth(list):
            def append(self, value):
                raise MemoryError('optional lookup growth')
        for allocations in ([MemoryError()], [[], MemoryError()], [FailingGrowth(), []]):
            with self.subTest(allocations=allocations):
                probe = ReadProbe()
                with mock.patch.object(pointstore, '_offsets', side_effect=allocations), \
                        mock.patch('pointstore.open', probe.open, create=True):
                    stream = self.store.iter_map_coordinates('line-a', 0, 5, 2)
                    # Still capture immutable locators before returning the fallback.
                    last = pointstore._drop_last(self.store.offsets['line-a'])
                    try:
                        self.assertEqual(list(stream), expected[0:5:2])
                    finally:
                        self.store.offsets['line-a'].append(last)
                self.assertTrue(probe.handles)
                self.assertTrue(all(handle.closed for handle in probe.handles))

    def test_uncached_line_needs_no_optional_lookup_arrays(self):
        expected = [self.append(n) for n in range(1, 6)]
        self.store._clear_geometry()
        with mock.patch.object(pointstore, '_offsets', side_effect=MemoryError):
            self.assertEqual(list(self.store.iter_map_coordinates('line-a', 0, 5, 2)),
                             expected[0:5:2])

    def test_legacy_float_conversion_matches_full_decoder(self):
        self.store.close()
        generation = 7
        with open(self.store._segment_path(1, generation), 'w') as target:
            target.write('[2,1,"line-a",[-8.25,50.125,-23.75],[-1]]\n')
        self.store._activate_manifest(generation, [1])
        self.store.load()
        expected = [row['coordinate'] for row in self.store.iter_line('line-a')]
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)

    def test_strict_checkpoint_probe_does_not_duplicate_live_geometry_budget(self):
        expected = [self.append(n) for n in range(1, 10)]
        self.store.sync()
        probe = FlashPointStore(self.path, autoload=False)
        self.addCleanup(probe.close)
        asyncio.run(probe.load_async(verified_store=self.store))
        self.assertEqual(probe._geometry_count, 0)
        self.assertEqual(self.store._geometry_count, 9)
        self.assertEqual(list(probe.iter_map_coordinates('line-a')), expected)
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)

    def test_cache_clear_during_iterator_preserves_captured_geometry(self):
        expected = [self.append(n) for n in range(1, 5)]
        stream = self.store.iter_map_coordinates('line-a')
        self.assertEqual(next(stream), expected[0])
        self.store._clear_geometry()
        self.assertEqual(list(stream), expected[1:])
        self.assertEqual(list(self.store.iter_map_coordinates('line-a')), expected)

    def test_restore_staging_does_not_duplicate_live_cache(self):
        import export_case
        payload = export_case.large_export_payload(lines=1, vertices_per_line=9, points=0)
        live = export_case.build(self.tmp.name, payload)
        self.addCleanup(export_case.close, live)
        live.point_store.close()
        live.point_store.load()
        self.assertEqual(live.point_store._geometry_count, 9)
        stage = live._fresh_restore_store()
        self.addCleanup(export_case.close, stage)
        for event in stage._events_for_backup(payload):
            stage._append(event, defer_index=True)
        self.assertFalse(stage.point_store._geometry_enabled)
        self.assertEqual(stage.point_store._geometry_count, 0)
        self.assertEqual(live.point_store._geometry_count, 9)
        self.assertEqual(stage.map_data()['lines'][0]['coordinates'],
                         live.map_data()['lines'][0]['coordinates'])

    def test_async_checkpoint_boot_populates_first_map_and_proofs_preserve_cache(self):
        import export_case
        import tracking
        payload = export_case.large_export_payload(lines=2, vertices_per_line=1750, points=1)
        with mock.patch.object(tracking.Tracker, 'storage_capacity',
                               return_value=export_case.STORAGE_CAPACITY), \
                mock.patch('uasyncio.sleep_ms', lambda ms: asyncio.sleep(0)):
            live = export_case.build(self.tmp.name, payload)
            self.addCleanup(export_case.close, live)
            live.compact()
            export_case.close(live)
            boot = tracking.Tracker(live.path, autoload=False, point_store_autoload=False)
            self.addCleanup(export_case.close, boot)
            asyncio.run(boot.initialize_async())
            self.assertTrue(boot.is_loaded())
            self.assertEqual(boot._checkpoint_order, live._checkpoint_order)
            self.assertEqual(boot.point_store.scan_profile['scan_decoded_records'], 3500)
            self.assertEqual(boot.point_store._geometry_count, 3500)
            for checkpoint in range(3):
                result = ReadProbe().run(boot)
                self.assertEqual((result['opens'], result['read_bytes'], result['decodes']),
                                 (0, 0, 0))
                if checkpoint < 2:
                    asyncio.run(boot.compact_async(0))
                    self.assertEqual(boot.point_store._geometry_count, 3500)
            self.assertGreater(boot.checkpoint_scan_profile['scan_verified_sealed_segments'], 0)


if __name__ == '__main__': unittest.main()
