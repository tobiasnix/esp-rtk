# SPDX-License-Identifier: AGPL-3.0-only
"""Typed views preserve the shared dict, lazy imports and the public host reader."""
import host_fakes  # noqa: F401 - blocks real serial access in host tests
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from support import REPO, state
import parallel_benchmark
import parallel_tracking_test
from parallel_export_fixtures import FakeCompletedRun
from stats_fixtures import board_sources


class TypedStatsTests(unittest.TestCase):
    def test_composition_is_cached_and_reads_replaced_backing(self):
        owner = state.AppState()
        original = owner.stats
        self.assertNotIn('_transport_stats', vars(owner))
        view = owner.transport_stats
        self.assertIs(view, owner.transport_stats)
        self.assertIs(original, owner.stats)
        owner.stats['gga_parsed'] = 41
        owner.stats['wifi_ssid_active'] = 'Field'
        owner.stats['task_restarts'] = 2
        self.assertEqual((view.gga_parsed, view.link.wifi_ssid_active,
                          view.system.task_restarts), (41, 'Field', 2))
        owner.stats = {'gga_parsed': 0, 'wifi_ssid_active': '', 'task_restarts': 0}
        self.assertEqual((view.gga_parsed, view.link.wifi_ssid_active,
                          view.system.task_restarts), (0, '', 0))
        self.assertIs(view.link, view.link)
        self.assertIs(view.system, view.system)
        for target, key in ((view, 'gga_parsed'), (view.link, 'wifi_ssid_active'),
                            (view.system, 'task_restarts'), (view, 'link')):
            with self.assertRaises(AttributeError):
                setattr(target, key, 99)

    def test_shallow_export_keeps_unknown_values_and_insertion_order(self):
        owner = state.AppState()
        owner.stats = {'future': {'nested': [1]}, 'task_restarts': 2,
                       'ntrip_attempt': None, 'gga_parsed': 0,
                       'wifi_ssid_active': '', 'boot_count': 0}
        view = owner.transport_stats
        exported = view.to_dict()
        self.assertIsNot(exported, owner.stats)
        self.assertEqual(json.dumps(exported), json.dumps(owner.stats))
        self.assertEqual(list(view.link.to_dict()), ['ntrip_attempt', 'wifi_ssid_active'])
        self.assertEqual(list(view.system.to_dict()), ['task_restarts', 'boot_count'])
        self.assertIs(exported['future'], owner.stats['future'])
        exported['gga_parsed'] = 9
        self.assertEqual(view.gga_parsed, 0)
        # Read defaults must not add keys or coerce a present null/false.
        owner.stats = {'gga_parsed': None, 'task_restarts': False}
        self.assertIsNone(view.gga_parsed)
        self.assertIs(view.system.task_restarts, False)
        self.assertEqual(view.ble_tx_bytes, 0)
        self.assertIsNone(view.link.access_state)
        self.assertEqual(view.link.to_dict(), {})
        self.assertEqual(list(owner.stats), ['gga_parsed', 'task_restarts'])

    def test_cold_status_live_and_idle_benchmark_do_not_import_view(self):
        code = '''
import sys
sys.path.insert(0, 'tests')
from support import state
assert 'state.transport' not in sys.modules
from state_body_fixtures import state_bodies
state_bodies()
assert 'state.transport' not in sys.modules
assert not hasattr(state.app, '_transport_stats')
import parallel_benchmark
parallel_benchmark.control_status()
assert 'state.transport' not in sys.modules
snapshot = parallel_benchmark._service_snapshot()
assert 'state.transport' in sys.modules
assert state.app.transport_stats.gga_parsed == snapshot['gnss_messages']
print('PASS cold imports, status/live, idle benchmark, opt-in benchmark acquisition')
'''
        result = subprocess.run([sys.executable, '-c', code], cwd=REPO,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS cold imports', result.stdout)

    def test_firmware_and_shipped_frontends_have_no_alias_reader_or_writer(self):
        sources = board_sources()
        for name in ('app.js', 'src/75-device.js', 'src/77-device-areas.js'):
            with open(os.path.join(REPO, name), encoding='utf-8') as source:
                sources[name] = source.read()
        for name, source in sources.items():
            with self.subTest(source=name):
                self.assertNotIn('gnss_msgs', source)
                self.assertNotIn('wifi_ssid_aktiv', source)
        self.assertNotIn('gnss_msgs', state.AppState().stats)
        self.assertNotIn('wifi_ssid_aktiv', state.AppState().stats)

    def test_benchmark_tracks_canonical_counter_and_live_link_system_views(self):
        owner = state.AppState()
        with mock.patch.object(parallel_benchmark, 'app', owner):
            owner.stats.update(gga_parsed=0, gnss_msgs=123,
                               access_state='ONLINE', task_restarts=3)
            snapshot = parallel_benchmark._service_snapshot()
            self.assertEqual(snapshot['gnss_messages'], 0)
            self.assertEqual(snapshot['access_state'], 'ONLINE')
            self.assertEqual(snapshot['task_restarts'], 3)
            owner.stats = {'gga_parsed': 7, 'access_state': None, 'task_restarts': None}
            snapshot = parallel_benchmark._service_snapshot()
            self.assertEqual(snapshot['gnss_messages'], 7)
            self.assertIsNone(snapshot['access_state'])
            self.assertIsNone(snapshot['task_restarts'])
            self.assertEqual(snapshot['ntrip_bytes'], 0)


class PublicHostCompatibilityTests(unittest.TestCase):
    def read(self, edit):
        client = FakeCompletedRun()
        client.status_changes[0] = lambda status: edit(status['stats'])
        return parallel_tracking_test.read_runtime_snapshot(client)['services']['gnss_messages']

    def test_current_canonical_and_old_public_alias(self):
        self.assertEqual(self.read(lambda stats: None), 10)
        def legacy(stats):
            stats['gnss_msgs'] = stats.pop('gga_parsed')
        self.assertEqual(self.read(legacy), 10)

    def test_canonical_zero_is_authoritative(self):
        self.assertEqual(self.read(lambda stats: stats.update(gga_parsed=0, gnss_msgs=99)), 0)

    def test_invalid_present_canonical_never_uses_valid_legacy_alias(self):
        for invalid in (None, False, -1, 2.5, '10'):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                self.read(lambda stats: stats.update(gga_parsed=invalid, gnss_msgs=99))

    def test_missing_or_invalid_old_counter_still_fails_closed(self):
        for value in (None, False, -1, 2.5, '10'):
            def edit(stats):
                del stats['gga_parsed']
                stats['gnss_msgs'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.read(edit)
        with self.assertRaises(ValueError):
            self.read(lambda stats: stats.pop('gga_parsed'))
