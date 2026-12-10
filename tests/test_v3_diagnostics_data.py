# SPDX-License-Identifier: AGPL-3.0-only
"""Honest #57 diagnostics from actual owner transitions; host only."""
import asyncio
import builtins
import json
import os
import unittest
from unittest import mock

from support import access, cfg, net, state, web, FakeWLAN, TempCwdTestCase
from cfg_logging import Logger
from http_request_fixtures import http_request
from live_snapshot_fixtures import contract_env
from error_log_fixtures import WrapClock


class PortalDiagnostics(unittest.TestCase):
    def setUp(self):
        access.reset()
        self.addCleanup(access.reset)

    def test_checked_failures_lockout_and_expiry_are_distinct(self):
        for _ in range(5):
            self.assertEqual(access.login('wrong-secret', 'device-secret', 'peer', now=0)[1], 'invalid')
        self.assertEqual(access.portal_summary(now=0), {'auth_failures': 5, 'blocked': 1, 'since': 'boot'})
        self.assertEqual(access.login('wrong-secret', 'device-secret', 'peer', now=1)[1], 'blocked')
        self.assertEqual(access.portal_summary(now=59)['auth_failures'], 5)
        self.assertEqual(access.portal_summary(now=60)['blocked'], 0)
        access.login('wrong-secret', 'device-secret', 'peer', now=60)
        self.assertEqual(access.portal_summary(now=60)['blocked'], 1)
        self.assertEqual(access.portal_summary(now=60)['auth_failures'], 6)
        self.assertEqual(access.login('device-secret', 'device-secret', 'peer', now=120)[1], None)
        self.assertEqual(access.portal_summary(now=120)['blocked'], 0)

    def test_expiring_old_history_is_not_a_current_lockout(self):
        for stamp in (0, 1, 2, 3, 599):
            access.login('wrong', 'code', 'peer', now=stamp)
        self.assertEqual(access.portal_summary(now=599)['blocked'], 1)
        self.assertEqual(access.portal_summary(now=604)['blocked'], 0)
        self.assertEqual(access.login('code', 'code', 'peer', now=604)[1], None)

    def test_counter_saturates_and_wrap_does_not_expire_early(self):
        clock = WrapClock()
        clock.now = clock.PERIOD - 1000
        with mock.patch.object(access.time, 'ticks_ms', clock.ticks_ms), \
                mock.patch.object(access.time, 'ticks_diff', clock.ticks_diff):
            access._auth_failures = access._AUTH_FAILURE_MAX - 1
            for _ in range(5):
                access.login('bad', 'code')
            clock.now += 30000
            self.assertEqual(access.portal_summary(), {'auth_failures': 536870911, 'blocked': 1, 'since': 'boot'})
            clock.now += 30000
            self.assertEqual(access.portal_summary()['blocked'], 0)

    def test_access_route_discloses_only_to_unexpired_session_without_refresh(self):
        with contract_env(), mock.patch.object(access.time, 'ticks_ms', return_value=100000) as ticks:
            access.login('wrong-secret', 'device-secret')
            session, _ = access.login('device-secret', 'device-secret', 'admin')
            def request(cookie=''):
                raw = http_request(('GET /api/access HTTP/1.1\r\nHost: rtk.local\r\nCookie: %s\r\n\r\n' % cookie).encode())
                self.assertIn(b'200 OK', raw)
                return json.loads(raw.split(b'\r\n\r\n', 1)[1])
            self.assertNotIn('portal', request())
            self.assertNotIn('portal', request('rtk_session=unknown'))
            cookie = 'rtk_session=' + session['token']
            ticks.return_value = 100000 + (access.SESSION_IDLE_SEC - 1) * 1000
            answer = request(cookie)
            self.assertEqual(answer['portal']['auth_failures'], 1)
            self.assertEqual(access._sessions[session['token']]['last'], 100000)
            self.assertNotIn('device-secret', json.dumps(answer))
            self.assertNotIn('wrong-secret', json.dumps(answer))
            ticks.return_value += 2000
            self.assertNotIn('portal', request(cookie))

    def test_status_and_package_require_session_and_live_omits_portal(self):
        with contract_env(), mock.patch.object(access.time, 'ticks_ms', return_value=100000):
            session, _ = access.login('code', 'code')
            cookie = 'rtk_session=' + session['token']
            for path in ('/status', '/api/diagnostics'):
                for authenticated in (False, True):
                    raw = http_request(('GET %s HTTP/1.1\r\nHost: rtk.local\r\nCookie: %s\r\n\r\n' %
                                        (path, cookie if authenticated else '')).encode())
                    self.assertIn(b'200 OK' if authenticated else b'401 Unauthorized', raw)
                    answer = json.loads(raw.split(b'\r\n\r\n', 1)[1])
                    if authenticated:
                        self.assertEqual(answer['portal'], access.portal_summary())
                        self.assertEqual(set(answer['log_counts']), {'error', 'warn', 'total'})
                        self.assertEqual(set(answer['wifi']), {'profile', 'role', 'unseen', 'scan_age_sec'})
                    else:
                        self.assertNotIn('portal', answer)
            self.assertNotIn('portal', web.ui_live_snapshot())


class LogDiagnostics(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        self.logger = Logger({}, cfg._logger.severities, error_file=os.path.join(self.tmp, 'errors.log'))

    def assert_counts_match_api(self):
        entries = self.logger.read_entries(limit=10000)['entries']
        expected = {'error': sum(e['level'] == 'ERROR' for e in entries),
                    'warn': sum(e['level'] == 'WARN' for e in entries), 'total': len(entries)}
        self.assertEqual(self.logger.count_levels(), expected)
        self.assertEqual(self.logger.count_entries(), len(entries))
        return expected

    def test_three_errors_fourteen_warnings_rotation_and_restart(self):
        for n in range(3):
            self.logger.append_file('[0.0] ERROR TEST error%d' % n)
        self.logger.error_max = 1  # force rotation once; the old file is retained
        self.logger.append_file('[0.0] WARN TEST warn0')
        self.logger.error_max = 8192
        for n in range(1, 14):
            self.logger.append_file('[0.0] WARN TEST warn%d' % n)
        self.assertEqual(self.assert_counts_match_api(), {'error': 3, 'warn': 14, 'total': 17})
        self.logger = Logger({}, cfg._logger.severities, error_file=self.logger.error_file)
        self.assertEqual(self.assert_counts_match_api(), {'error': 3, 'warn': 14, 'total': 17})
        self.logger.error_max = 1
        self.logger.append_file('[0.0] ----- boot')
        self.assertEqual(self.assert_counts_match_api(), {'error': 0, 'warn': 14, 'total': 15})

    def test_suppressed_unwritten_records_and_summaries(self):
        self.logger.rate_burst = 1
        self.logger.clock = lambda: 0
        self.logger.log('ERROR', 'TEST', 'first')
        self.logger.log('ERROR', 'TEST', 'second')
        self.assertEqual(self.logger.count_levels(), {'error': 1, 'warn': 0, 'total': 1})
        self.logger.clock = lambda: self.logger.rate_refill_ms
        self.logger.flush_suppressed()
        self.assertEqual(self.assert_counts_match_api(), {'error': 2, 'warn': 0, 'total': 2})
        self.logger.append_file('[0.0] ----- previous message 7x repeated')
        self.logger.append_file('--- History before the last restart ---')
        self.assertEqual(self.assert_counts_match_api(), {'error': 2, 'warn': 0, 'total': 4})

    def test_streamed_scan_matches_file_concatenation_and_tail_appends(self):
        for old, current in (('old', '[0] WARN TEST tail'), ('old\r', '\n[0] ERROR TEST e\n'),
                             ('\n', '\n'), ('a\rb\r\n', 'c\nd'),
                             ('a\v[0] ERROR TEST e\u2028', '[0] WARN TEST w\f'), ('', '')):
            with self.subTest(old=old, current=current):
                for suffix, content in (('.1', old), ('', current)):
                    with open(self.logger.error_file + suffix, 'w') as target:
                        target.write(content)
                self.logger.reset_error_state()
                self.assert_counts_match_api()
                self.logger.append_file('[1] ERROR TEST appended')
                self.assert_counts_match_api()

    def test_cached_reads_and_appends_do_not_rescan_or_log(self):
        self.logger.append_file('[0] WARN TEST one')
        self.assertEqual(self.logger.count_levels()['warn'], 1)
        with mock.patch.object(self.logger, '_retained_records', side_effect=AssertionError('rescan')), \
                mock.patch.object(self.logger, 'log', side_effect=AssertionError('recursive log')):
            self.logger.append_file('[1] ERROR TEST two')
            self.assertEqual(self.logger.count_levels(), {'error': 1, 'warn': 1, 'total': 2})

    def test_package_counts_include_summaries_flushed_by_its_log_read(self):
        self.logger.log('ERROR', 'TEST', 'same')
        self.logger.log('ERROR', 'TEST', 'same')
        with contract_env(), mock.patch.object(cfg, '_logger', self.logger):
            snapshot = web.diagnostics_snapshot()
        self.assertEqual(snapshot['log_counts'], {'error': 1, 'warn': 0, 'total': 2})
        self.assertEqual(snapshot['log_counts']['total'], len(snapshot['logs']['flash'].splitlines()))

    def test_partial_failed_append_invalidates_without_recursive_logging(self):
        self.logger.append_file('[0] WARN TEST one')
        self.logger.count_levels()
        real_open = builtins.open
        class FailedWrite:
            def __enter__(inner):
                return inner
            def __exit__(inner, *args):
                pass
            def write(inner, text):
                with real_open(self.logger.error_file, 'a') as target:
                    target.write(text[:10])
                raise OSError('storage')
        with mock.patch('builtins.open', return_value=FailedWrite()), \
                mock.patch.object(self.logger, 'log', side_effect=AssertionError('recursive')):
            self.assertFalse(self.logger.append_file('[1] ERROR TEST partial'))
        self.assertIsNone(self.logger._level_counts)
        self.assert_counts_match_api()


class NtripDiagnostics(unittest.TestCase):
    def setUp(self):
        self.app = state.AppState()
        for patcher in (mock.patch.object(net, 'app', self.app), mock.patch.object(web, 'app', self.app),
                        mock.patch.object(cfg, '_NTRIP_TRIAL_SOURCE', cfg._NTRIP_TRIAL_SOURCE),
                        mock.patch.object(net, 'ntrip_trial_tick'),
                        mock.patch.dict(cfg.CONFIG, ntrip_enabled=True, ntrip_host='synthetic.invalid',
                                        ntrip_mount='M', ntrip_user='private-user', ntrip_pass='private-pass')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.machine = net.NtripMachine(net.RtcmCounter())
        self.machine.load()

    def test_missing_provenance_clear_repeated_error_and_wall_jump(self):
        with mock.patch.object(self.app, 'uptime_seconds', return_value=0) as uptime:
            self.app.stats['last_ntrip_error_code'] = 'timeout'
            self.assertIsNone(net.ntrip_error_age_sec())
            net.set_ntrip_error('timeout')
            self.assertEqual(net.ntrip_error_age_sec(), 0)
            uptime.return_value = 30
            with mock.patch.object(net.time, 'time', return_value=2000000000):
                self.assertEqual(web.network_view()['ntrip_error_age_sec'], 30)
            net.set_ntrip_error('timeout')
            self.assertEqual(net.ntrip_error_age_sec(), 0)
            uptime.return_value = 29
            self.assertIsNone(net.ntrip_error_age_sec())
            net.set_ntrip_error(None)
            self.assertIsNone(self.app.stats['ntrip_error_uptime_sec'])
            self.assertIsNone(net.ntrip_error_age_sec())

    def test_zero_timestamp_survives_tick_wrap(self):
        clock = WrapClock()
        clock.now = clock.PERIOD - 1000
        self.app._uptime_at = clock.ticks_ms()
        self.app._uptime_s = self.app._uptime_rem_ms = 0
        with mock.patch.object(net.time, 'ticks_ms', clock.ticks_ms), \
                mock.patch.object(net.time, 'ticks_diff', clock.ticks_diff):
            net.set_ntrip_error('timeout')
            clock.now += 30000
            self.assertEqual(net.ntrip_error_age_sec(), 30)

    def test_attempts_follow_machine_success_stale_release_and_reload(self):
        self.machine.begin_attempt()
        self.assertEqual(web.network_view()['ntrip_attempt'], 1)
        self.machine.settle('timeout', False)
        self.assertEqual(web.network_view()['ntrip_attempt'], 1)
        self.machine.begin_attempt()
        self.assertEqual(web.network_view()['ntrip_attempt'], 2)
        self.app.set_ntrip_state('streaming')
        self.assertIsNone(web.network_view()['ntrip_attempt'])
        self.machine.stable = True
        self.machine.settle('eof', False)
        self.assertIsNone(self.app.stats['ntrip_attempt'])
        self.machine.begin_attempt()
        self.assertEqual(self.app.stats['ntrip_attempt'], 1)
        self.machine.settle('stale_backlog', False)
        self.assertIsNone(self.app.stats['ntrip_attempt'])
        self.machine.begin_attempt()
        self.machine.release()
        self.assertIsNone(self.app.stats['ntrip_attempt'])
        self.assertIsNone(net.ntrip_error_age_sec())
        self.machine.begin_attempt()
        self.machine.load(())
        self.assertIsNone(self.app.stats['ntrip_attempt'])

    def test_projection_maxima_are_small_integers_and_58_bytes(self):
        with mock.patch.object(self.app, 'uptime_seconds', return_value=0) as uptime:
            net.set_ntrip_error('timeout')
            uptime.return_value = net.DIAGNOSTIC_MAX + 123
            self.machine.retry_count = net.DIAGNOSTIC_MAX + 456
            self.machine.begin_attempt()
            view = web.network_view()
        added = {key: view[key] for key in ('ntrip_error_age_sec', 'ntrip_attempt')}
        self.assertEqual(set(added.values()), {net.DIAGNOSTIC_MAX})
        self.assertEqual(len(json.dumps(added, separators=(',', ':'))) - 1, 58)
        self.assertNotIn('private', json.dumps(view))


class WifiDiagnostics(unittest.TestCase):
    def setUp(self):
        self.app = state.AppState()
        self.nm = net.NetworkManager.__new__(net.NetworkManager)
        self.nm.wlan_sta = FakeWLAN(connected=False, active=True)
        self.nm._sta_attempts = 0
        self.nm._last_sta_rssi = self.nm._last_sta_channel = None
        self.nm._scan = mock.AsyncMock(return_value=[(b'FallbackSecret', b'', 1, -50, 3, False)])
        self.networks = [('PrimarySecret', 'password1'), ('FallbackSecret', 'password2')]
        for patcher in (mock.patch.object(net, 'app', self.app),
                        mock.patch.object(net, 'configured_networks', side_effect=lambda: self.networks),
                        mock.patch.object(net, 'log'), mock.patch.object(net, '_sync_ntp_time'),
                        mock.patch.object(self.app, 'recording_active', return_value=False),
                        mock.patch.object(self.app, 'uptime_seconds', return_value=0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        async def connect(ssid, password, seconds):
            # Retain the actual _single_attempt profile selection and success path.
            self.nm.wlan_sta._connected = True
            with mock.patch.object(self.nm.wlan_sta, 'isconnected', return_value=True):
                return await net.NetworkManager._single_attempt(self.nm, ssid, password, seconds)
        self.nm._single_attempt = connect
        state.shutdown_event.clear()

    def test_fallback_missing_primary_and_monotonic_scan_age(self):
        self.assertTrue(asyncio.run(self.nm._connect_sta_attempt()))
        self.assertEqual(self.nm.wifi_view(), {'profile': 'network-2', 'role': 'fallback',
                                              'unseen': ['network-1'], 'scan_age_sec': 0})
        self.app.uptime_seconds.return_value = 30
        self.assertEqual(self.nm.wifi_view()['scan_age_sec'], 30)
        text = json.dumps(self.nm.wifi_view())
        self.assertNotIn('Secret', text)
        self.assertNotIn('password', text)

    def test_successful_empty_scan_is_known_unlike_failed_or_skipped_scan(self):
        for scan, recording, single, expected in (([], False, False, []), (None, False, False, None),
                                                 ([], True, False, None), ([], False, True, None)):
            with self.subTest(scan=scan, recording=recording, single=single):
                self.app.wifi_connected_event.clear()
                self.nm.wlan_sta._connected = False
                self.nm._scan.return_value = scan
                self.app.recording_active.return_value = recording
                if single:
                    self.networks[:] = self.networks[:1]
                self.assertTrue(asyncio.run(self.nm._connect_sta_attempt()))
                self.assertEqual(self.nm.wifi_view()['unseen'], expected)
                self.assertEqual(self.nm.wifi_view()['scan_age_sec'], 0 if expected == [] else None)

    def test_driver_reconnect_resolves_actual_profile_and_drops_old_scan(self):
        self.nm._connect_scan_missing = ['network-1']
        self.nm._connect_scan_sec = 0
        for ssid, profile, role in ((b'PrimarySecret', 'network-1', 'primary'),
                                    ('FallbackSecret', 'network-2', 'fallback'), (None, None, None)):
            self.app.wifi_connected_event.clear()
            with mock.patch.object(self.nm.wlan_sta, 'isconnected', return_value=True), \
                    mock.patch.object(self.nm.wlan_sta, 'config', return_value=ssid):
                self.assertTrue(self.nm._adopt_restored_connection())
            self.assertEqual(self.nm.wifi_view(), {'profile': profile, 'role': role,
                                                  'unseen': None, 'scan_age_sec': None})
            self.assertEqual(self.app.stats['wifi_profile'], profile)

    def test_empty_scan_then_fallback_keeps_missing_primary_evidence(self):
        self.nm._scan.return_value = []
        connect = self.nm._single_attempt
        async def fail_primary(ssid, password, seconds):
            return False if ssid == 'PrimarySecret' else await connect(ssid, password, seconds)
        self.nm._single_attempt = fail_primary
        self.assertTrue(asyncio.run(self.nm._connect_sta_attempt()))
        self.assertEqual(self.nm.wifi_view()['unseen'], ['network-1'])

    def test_failed_scan_after_previous_round_discards_old_evidence(self):
        self.nm._connect_scan_missing, self.nm._connect_scan_sec = ['network-1'], 0
        self.nm._scan.return_value = None
        self.assertTrue(asyncio.run(self.nm._connect_sta_attempt()))
        self.assertIsNone(self.nm.wifi_view()['unseen'])
        self.assertIsNone(self.nm.wifi_view()['scan_age_sec'])

    def test_connected_fallback_is_not_rescanned(self):
        asyncio.run(self.nm._connect_sta_attempt())
        with mock.patch.object(self.nm.wlan_sta, 'isconnected', return_value=True):
            asyncio.run(self.nm._connect_sta_attempt())
        self.nm._scan.assert_awaited_once()
        self.assertEqual(self.nm.wifi_view()['unseen'], ['network-1'])
