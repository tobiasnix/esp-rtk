# SPDX-License-Identifier: AGPL-3.0-only
"""Effective source identity across coalesced loads and settled mutation failures."""
import asyncio
import json
from unittest import mock

from support import cfg, net, state, web, access, TempCwdTestCase, FakeHttpWriter
from http_request_fixtures import http_request
from msm_proof_fixtures import observation
import cfg_factory
import cfg_store


class RevisionTests(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        for name, value in {
            '_NTRIP_REVISION_SERIAL': 0, '_NTRIP_REVISION_VALUES': None,
            '_NTRIP_TRIAL': None, '_NTRIP_TRIAL_SOURCE': None,
            '_NTRIP_TRIAL_BLOCKED': False, '_TASK_RELOADER': None,
            '_NTRIP_TRIAL_AT': None, '_NTRIP_TRIAL_SAVED': 60000,
            '_NTRIP_TRIAL_WIFI': False, '_NTRIP_TRIAL_NOTIFIED': False,
            '_NTRIP_TRIAL_CONFIRMED': False,
            '_RESTART_REQUIRED': False, '_ROLLBACK_OPEN': False,
            '_ROLLBACK_CODE': None, '_STAGING_UNRECOVERED': False,
            '_CONFIG_FILE_PROTECTED': False, '_CONFIG_DEFAULTS_ONLY': False,
            '_STAGED': {}, 'BOOT_ID': '01234567',
        }.items():
            patch = mock.patch.object(cfg, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for patch in (mock.patch.dict(state.app.stats, access_state='ONLINE'),
                      mock.patch.object(cfg, 'log')):
            patch.start()
            self.addCleanup(patch.stop)
        cfg.CONFIG.update(ntrip_enabled=True, ntrip_host='synthetic.invalid',
                          ntrip_mount='SYNTH', ntrip_user='synthetic',
                          ntrip_pass='synthetic-old', ntrip_fallback_host='',
                          ntrip_fallback_mount='', ntrip_fallback_user='',
                          ntrip_fallback_pass='')
        self.assertTrue(cfg.save_config())
        self.initial = cfg.ntrip_revision()

    def request(self, method, value=None):
        writer = FakeHttpWriter()
        with mock.patch.object(web, '_admin_allowed', return_value=True):
            asyncio.run(web._handle_config_request(writer, '/api/config', method, '',
                         json.dumps(value or {}).encode(), False, {}))
        head, body = bytes(writer.buf).split(b'\r\n\r\n', 1)
        return head, json.loads(body)

    def test_coalesced_credentials_and_aba_bind_each_accepted_tuple_not_one_load(self):
        machine = net.NtripMachine(net.RtcmCounter())
        with mock.patch.object(net, 'ntrip_trial_tick'), \
                mock.patch.object(state.app, 'uptime_seconds', return_value=0):
            machine.load()
            cfg.set_task_reloader(lambda: (machine.request_reload(), True)[1])
            state.app.stats['ntrip_config_loads'] = 10
            revisions = []
            for secret in ('synthetic-A', 'synthetic-B', 'synthetic-A'):
                head, answer = self.request('PUT', {'ntrip_pass': secret})
                self.assertIn(b'200 OK', head)
                self.assertFalse(answer['trial']['applies'])
                self.assertEqual(answer['trial']['load_before'], 10)
                revisions.append(answer['trial']['revision'])
            self.assertEqual(len(set(revisions)), 3)
            self.assertEqual(state.app.stats['ntrip_config_loads'], 10)
            machine.load()
            self.assertEqual(state.app.stats['ntrip_config_loads'], 11)
            self.assertIsNone(machine.msm_age_sec())
            machine.rtcm.feed(observation())
            self.assertEqual(machine.msm_age_sec(), 0)
            head, readback = self.request('GET')
            self.assertEqual(readback['ntrip_revision'], revisions[-1])
            self.assertNotEqual(readback['ntrip_revision'], revisions[0])
            self.assertNotIn('ntrip_pass', readback)
            self.assertNotIn('synthetic-A', json.dumps(readback))
            self.assertEqual(cfg._NTRIP_REVISION_VALUES, machine.endpoint_values())
            # Unchanged loads preserve revision and valid historical proof.
            machine.load()
            self.assertEqual(cfg.ntrip_revision(), revisions[-1])
            self.assertEqual(machine.msm_age_sec(), 0)

    def test_all_eleven_values_noop_and_non_source_changes(self):
        self.assertEqual(self.initial, '01234567:0')
        self.assertEqual(len(cfg._TASK_RESTART_KEYS), 11)
        self.assertFalse(set(cfg._TASK_RESTART_KEYS) & set(cfg.VERIFIED_REBOOT_KEYS))
        changes = (False, 'other.invalid', 2201, 'OTHER', 'other-user', 'synthetic-new',
                   'fallback.invalid', 2202, 'FALLBACK', 'fallback-user', 'synthetic-fallback')
        for index, (key, value) in enumerate(zip(cfg._TASK_RESTART_KEYS, changes), 1):
            with self.subTest(key=key):
                self.assertTrue(cfg.apply_live({key: value}, trial=False))
                self.assertEqual(cfg.ntrip_revision(), '01234567:%d' % index)
                self.assertTrue(cfg.apply_live({key: value}, trial=False))
                self.assertEqual(cfg.ntrip_revision(), '01234567:%d' % index)
                self.assertIs(cfg._NTRIP_REVISION_VALUES[index - 1], cfg.CONFIG[key])
        unchanged = cfg.ntrip_revision()
        cfg.stage_config({'wifi_ssid': 'Synthetic WiFi', 'ntrip_retry_delay_sec': 17})
        self.assertEqual(cfg.ntrip_revision(), unchanged)
        self.assertTrue(cfg.apply_staged_config())
        self.assertEqual(cfg.ntrip_revision(), unchanged)

    def test_unobserved_mutations_cannot_reuse_identity_after_aba(self):
        original = cfg.CONFIG['ntrip_pass']
        for value in ('synthetic-A', 'synthetic-B', original):
            self.assertTrue(cfg.apply_live({'ntrip_pass': value}, trial=False))
        # No intervening public getter: the mutation owner, not observation, versions changes.
        self.assertEqual(cfg.ntrip_revision(), '01234567:3')
        self.assertNotEqual(cfg.ntrip_revision(), self.initial)

    def test_noop_put_and_sync_reloader_keep_pre_stage_load_fence(self):
        machine = net.NtripMachine(net.RtcmCounter())
        cfg.set_task_reloader(lambda: (machine.load(), True)[1])
        state.app.stats['ntrip_config_loads'] = 20
        _, answer = self.request('PUT', {'ntrip_host': 'changed.invalid'})
        self.assertEqual(answer['trial']['load_before'], 20)
        self.assertEqual(state.app.stats['ntrip_config_loads'], 21)
        self.assertEqual(answer['trial']['revision'], cfg.ntrip_revision())
        _, retry = self.request('PUT', {'ntrip_host': 'changed.invalid'})
        self.assertEqual(retry['applied'], [])
        self.assertEqual(retry['trial']['load_before'], 21)
        self.assertEqual(retry['trial']['revision'], answer['trial']['revision'])
        self.assertIsNone(machine.msm_age_sec(), 'revision/load are not CRC proof')

    def test_save_refusal_restores_ram_even_if_disk_outcome_is_uncertain(self):
        atomic = cfg._atomic_dump
        def landed_but_false(path, data):
            self.assertTrue(atomic(path, data))
            return False
        with mock.patch.object(cfg, '_atomic_dump', side_effect=landed_but_false):
            self.assertFalse(cfg.apply_live({'ntrip_pass': 'synthetic-new'}, trial=False))
        self.assertEqual(cfg.ntrip_revision(), self.initial)
        with open(cfg.CONFIG['config_file']) as source:
            self.assertNotEqual(json.load(source)['ntrip_pass'], cfg.CONFIG['ntrip_pass'])
        # A subsequent load actually changes RAM; revision is not a durability claim.
        cfg.load_config()
        self.assertNotEqual(cfg.ntrip_revision(), self.initial)

    def test_exception_preserves_existing_operation_semantics_and_versions_actual_ram(self):
        error = OSError('synthetic write exception')
        with mock.patch.object(cfg, '_atomic_dump', side_effect=error):
            with self.assertRaises(OSError) as raised:
                cfg.apply_live({'ntrip_pass': 'synthetic-new'}, trial=False)
        self.assertIs(raised.exception, error)
        # save_config does not roll RAM back on an escaping exception: describe it truthfully.
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')
        self.assertEqual(cfg._NTRIP_REVISION_VALUES[5], cfg.CONFIG['ntrip_pass'])

    def test_handover_failure_does_not_relabel_saved_settings(self):
        cfg.set_task_reloader(mock.Mock(side_effect=OSError('synthetic handover')))
        self.assertTrue(cfg.apply_live({'ntrip_host': 'changed.invalid'}, trial=False))
        self.assertTrue(cfg.config_restart_required())
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')

    def test_restore_arm_failure_keeps_saved_source_revision_without_acceptance(self):
        with mock.patch.object(cfg_store, 'arm', return_value=False):
            self.assertFalse(cfg.apply_config_change({'ntrip_pass': 'synthetic-restored',
                                                       'wifi_ssid': 'Synthetic WiFi'}))
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')
        self.assertEqual(cfg.staged_config(), {})
        self.assertEqual(cfg._NTRIP_REVISION_VALUES[5], cfg.CONFIG['ntrip_pass'])

    def prepare_full_rollback(self):
        cfg.stage_config({'wifi_ssid': 'Synthetic WiFi'})
        self.assertTrue(cfg.apply_staged_config())
        self.assertTrue(cfg.apply_live({'ntrip_host': 'changed.invalid'}, trial=False))
        cfg._CONFIG_FILE_PROTECTED = cfg._CONFIG_DEFAULTS_ONLY = True
        return cfg.ntrip_revision()

    def test_full_rollback_versions_effective_restore_even_if_cleanup_fails(self):
        changed = self.prepare_full_rollback()
        with mock.patch.object(cfg_store, 'finish', side_effect=OSError('synthetic cleanup')):
            self.assertFalse(cfg.complete_rollback())
        restored = cfg.ntrip_revision()
        self.assertNotEqual(restored, changed)
        self.assertNotEqual(restored, self.initial, 'ABA does not reuse the old identity')
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'synthetic.invalid')
        self.assertTrue(cfg.complete_rollback())
        self.assertEqual(cfg.ntrip_revision(), restored)

    def test_rollback_before_effective_restore_keeps_revision(self):
        changed = self.prepare_full_rollback()
        with mock.patch.object(cfg_store, 'atomic_dump', return_value=False):
            self.assertFalse(cfg.complete_rollback())
        self.assertEqual(cfg.ntrip_revision(), changed)

    def test_trial_reversion_save_failure_then_retry_has_one_settled_revision(self):
        machine = net.NtripMachine(net.RtcmCounter())
        machine.load()
        machine.rtcm.feed(observation())
        cfg.set_ntrip_trial_source(machine.trial_eligible)
        state.app.stats['ntrip_state'] = 'streaming'
        self.assertTrue(cfg.apply_live({'ntrip_host': 'changed.invalid'}))
        candidate = cfg.ntrip_revision()
        cfg.ntrip_trial_tick(0, True, start=True)
        with mock.patch.object(cfg, 'save_config', return_value=False):
            cfg.ntrip_trial_tick(60000, True)
        self.assertEqual(cfg.ntrip_revision(), candidate)
        cfg.ntrip_trial_tick(60001, True)
        self.assertEqual(cfg.ntrip_trial_view()['s'], 'reverted')
        self.assertNotEqual(cfg.ntrip_revision(), candidate)
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'synthetic.invalid')
        reverted = cfg.ntrip_revision()
        cfg.ntrip_trial_tick(70000, True)
        self.assertEqual(cfg.ntrip_revision(), reverted)

    def test_factory_failed_save_does_not_version_temporary_defaults(self):
        with mock.patch.object(cfg, '_atomic_dump', return_value=False), \
                mock.patch.object(cfg_factory, '_clear_runtime_data') as clear:
            self.assertFalse(cfg.factory_reset())
        clear.assert_not_called()
        self.assertEqual(cfg.ntrip_revision(), self.initial)

    def test_factory_cleanup_failure_after_saved_defaults_versions_effective_change(self):
        with mock.patch.object(cfg_factory, '_clear_runtime_data',
                               side_effect=OSError('synthetic cleanup')):
            self.assertFalse(cfg.factory_reset())
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')
        self.assertEqual(cfg.CONFIG['ntrip_pass'], cfg.DEFAULT_CONFIG['ntrip_pass'])

    def test_boot_scope_zero_saturation_and_metadata_memory_failure(self):
        with mock.patch.object(cfg, 'BOOT_ID', '89abcdef'):
            self.assertEqual(cfg.ntrip_revision(), '89abcdef:0')
        cfg._NTRIP_REVISION_SERIAL = 536870910
        self.assertEqual(cfg.ntrip_revision(), '01234567:536870910')
        self.assertTrue(cfg.apply_live({'ntrip_host': 'changed.invalid'}, trial=False))
        self.assertIsNone(cfg.ntrip_revision())
        self.assertIsNone(cfg._NTRIP_REVISION_VALUES)
        self.assertTrue(cfg.apply_live({'ntrip_host': 'again.invalid'}, trial=False))
        self.assertIsNone(cfg.ntrip_revision())
        cfg._NTRIP_REVISION_SERIAL, cfg._NTRIP_REVISION_VALUES = 0, None
        with mock.patch.object(cfg, 'tuple', side_effect=MemoryError, create=True):
            self.assertTrue(cfg.apply_live({'ntrip_pass': 'synthetic-new'}, trial=False))
        self.assertIsNone(cfg.ntrip_revision())
        self.assertIsNone(cfg._NTRIP_REVISION_VALUES)

    def test_load_partial_failure_versions_actual_ram_without_replacing_exception(self):
        error = OSError('synthetic load exception')
        def partial(*args):
            cfg.CONFIG['ntrip_fallback_pass'] = 'synthetic-partial'
            raise error
        with mock.patch.object(cfg_store, 'load', side_effect=partial):
            with self.assertRaises(OSError) as raised:
                cfg.load_config()
        self.assertIs(raised.exception, error)
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')

    def test_factory_save_exception_keeps_existing_effective_defaults_and_exception(self):
        error = OSError('synthetic reset save exception')
        with mock.patch.object(cfg, '_atomic_dump', side_effect=error), \
                mock.patch.object(cfg_factory, '_clear_runtime_data') as clear:
            with self.assertRaises(OSError) as raised:
                cfg.factory_reset()
        clear.assert_not_called()
        self.assertIs(raised.exception, error)
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')
        self.assertEqual(cfg.CONFIG['ntrip_pass'], cfg.DEFAULT_CONFIG['ntrip_pass'])

    def test_token_format_memory_failure_is_permanently_unknown(self):
        class Unformattable:
            def __str__(self):
                raise MemoryError
        with mock.patch.object(cfg, 'BOOT_ID', Unformattable()):
            self.assertIsNone(cfg.ntrip_revision())
        self.assertIsNone(cfg.ntrip_revision())
        self.assertIsNone(cfg._NTRIP_REVISION_VALUES)

    def test_real_http_auth_csrf_readonly_and_failed_put_publish_no_revision(self):
        access.reset()
        self.addCleanup(access.reset)
        body = b'{"ntrip_host":"changed.invalid"}'
        prefix = b'PUT /api/config HTTP/1.0\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n'
        response = http_request(prefix + b'\r\n' + body)
        self.assertIn(b'401 Unauthorized', response)
        self.assertNotIn(b'"revision"', response)
        session, error = access.login('ABCDEF123456', 'ABCDEF123456', '203.0.113.9')
        self.assertIsNone(error)
        cookie = b'Cookie: rtk_session=' + session['token'].encode() + b'\r\n'
        response = http_request(prefix + cookie + b'\r\n' + body)
        self.assertIn(b'403 Forbidden', response)
        self.assertEqual(cfg.ntrip_revision(), self.initial)
        csrf = b'X-CSRF-Token: ' + session['csrf'].encode() + b'\r\n'
        response = http_request(prefix + cookie + csrf + b'\r\n' + body)
        self.assertIn(b'"revision": "01234567:1"', response)
        response = http_request(b'GET /api/config HTTP/1.0\r\n' + cookie + b'\r\n')
        self.assertIn(b'"ntrip_revision": "01234567:1"', response)
        head, answer = self.request('PUT', {'ntrip_revision': self.initial})
        self.assertIn(b'202 Accepted', head)
        self.assertEqual(answer['applied'], [])
        self.assertEqual(answer['trial']['revision'], '01234567:1')
        self.assertNotIn('ntrip_revision', cfg.CONFIG)
        with mock.patch.object(cfg, '_atomic_dump', return_value=False):
            head, answer = self.request('PUT', {'ntrip_host': 'refused.invalid'})
        self.assertIn(b'500 Internal Server Error', head)
        self.assertNotIn('trial', answer)
        self.assertEqual(cfg.ntrip_revision(), '01234567:1')

    def test_metadata_is_not_persisted_or_exported_and_has_bounded_http_size(self):
        self.assertTrue(cfg.apply_live({'ntrip_pass': 'x' * 17000}, trial=False))
        self.assertIs(cfg._NTRIP_REVISION_VALUES[5], cfg.CONFIG['ntrip_pass'])
        with open(cfg.CONFIG['config_file']) as source:
            self.assertNotIn('ntrip_revision', json.load(source))
        self.assertNotIn('ntrip_revision', web.config_backup())
        self.assertNotIn('ntrip_revision', web.network_view())
        for name, maximum, unknown in (('ntrip_revision', 38, 22), ('revision', 32, 16)):
            for value, size in (('01234567:536870910', maximum), (None, unknown)):
                self.assertEqual(len(json.dumps({name: value}, separators=(',', ':'))) - 1, size)
