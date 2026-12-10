# SPDX-License-Identifier: AGPL-3.0-only
"""NTRIP trial proof, persistence cuts and client lifecycle (all host fakes)."""
import asyncio
import json
import os
import unittest
from unittest import mock

from support import cfg, net, state, web, FakeHttpWriter, TempCwdTestCase, FakeUART, gnss
from fakes import payload_frame
from ntrip_flow_fixtures import NtripFlowFixture
from msm_proof_fixtures import observation
import cfg_factory
import cfg_store




class TestMsmProof(unittest.TestCase):
    def test_every_msm_type_split_at_every_boundary_has_crc_proof_without_rtc(self):
        for number in (base + kind for base in range(1070, 1140, 10) for kind in range(1, 8)):
            data = observation(number)
            for split in range(len(data) + 1):
                counter = net.RtcmCounter()
                with mock.patch.object(net.time, 'ticks_ms', return_value=123), \
                        mock.patch.object(net.time, 'gmtime', return_value=(2000, 1, 1, 0, 0, 0, 0, 0)):
                    counter.feed(data[:split])
                    counter.feed(data[split:])
                self.assertEqual(counter.valid_msm_ms, 123, (number, split))
                self.assertIsNone(counter.last_epoch_age_ms)

    def test_crc_truncation_empty_and_non_msm_do_not_prove_service(self):
        valid = observation()
        bad = valid[:-1] + bytes([valid[-1] ^ 1])
        short = payload_frame(valid[3:15])
        for frame in (bad, short, valid[:-1], observation(cells=0),
                      payload_frame(b'\x3e\xd0' + b'\0' * 30)):
            counter = net.RtcmCounter()
            counter.feed(frame)
            self.assertIsNone(counter.valid_msm_ms)

    def test_terminal_sequence_requires_all_members_crc_and_station_epoch_match(self):
        good = observation(more=True)
        terminal = observation(number=1087)
        for opening in (good[:-1] + bytes([good[-1] ^ 1]),
                        observation(station=55, more=True)):
            counter = net.RtcmCounter()
            counter.feed(opening + terminal)
            self.assertIsNone(counter.valid_msm_ms)
            counter.feed(observation())
            self.assertIsNotNone(counter.valid_msm_ms)
        counter = net.RtcmCounter()
        counter.feed(good)
        self.assertIsNone(counter.valid_msm_ms)
        counter.feed(observation(epoch=345001))
        self.assertIsNone(counter.valid_msm_ms)
        counter.feed(good + terminal)
        self.assertIsNotNone(counter.valid_msm_ms)

    def test_reconnect_discards_unterminated_sequence_but_keeps_prior_working_marker(self):
        counter = net.RtcmCounter()
        counter.feed(observation())
        stamp = counter.valid_msm_ms
        counter.feed(observation(station=55, more=True))
        counter.reset_stream()
        counter.feed(observation())
        self.assertIsNotNone(stamp)
        self.assertIsNotNone(counter.valid_msm_ms)

    def test_maximum_frame_and_many_frames_keep_fixed_storage(self):
        counter = net.RtcmCounter()
        before = len(counter._buf), len(counter._msm_epochs)
        counter.feed(payload_frame(observation()[3:-3] + b'\0' * 900))
        self.assertIsNone(counter.valid_msm_ms)
        for _ in range(100):
            counter.feed(observation())
        self.assertEqual((len(counter._buf), len(counter._msm_epochs)), before)


class TrialFixture(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        names = ('_NTRIP_TRIAL', '_NTRIP_TRIAL_BLOCKED', '_NTRIP_TRIAL_SOURCE',
                 '_NTRIP_TRIAL_AT', '_NTRIP_TRIAL_SAVED', '_NTRIP_TRIAL_WIFI',
                 '_NTRIP_TRIAL_NOTIFIED', '_NTRIP_TRIAL_CONFIRMED', '_TASK_RELOADER', '_CONFIG_FILE_PROTECTED',
                 '_CONFIG_DEFAULTS_ONLY', '_ROLLBACK_OPEN', '_ROLLBACK_CODE',
                 '_STAGING_UNRECOVERED')
        saved = {name: getattr(cfg, name) for name in names}
        self.addCleanup(lambda: [setattr(cfg, name, value) for name, value in saved.items()])
        self.addCleanup(cfg.discard_staged_config)
        self.stats = mock.patch.dict(state.app.stats, {'ntrip_state': 'streaming', 'access_state': 'ONLINE'})
        self.stats.start()
        self.addCleanup(self.stats.stop)
        cfg._CONFIG_FILE_PROTECTED = cfg._CONFIG_DEFAULTS_ONLY = False
        cfg._ROLLBACK_OPEN = cfg._STAGING_UNRECOVERED = False
        cfg._ROLLBACK_CODE = None
        cfg.discard_staged_config()
        cfg.CONFIG.update(ntrip_enabled=True, ntrip_host='old.invalid', ntrip_mount='OLD',
                          ntrip_user='synthetic', ntrip_pass='private-synthetic',
                          ntrip_fallback_host='', ntrip_fallback_mount='')
        cfg.recover_ntrip_trial()
        self.machine = net.NtripMachine(net.RtcmCounter())
        self.machine.load()
        self.machine.rtcm.feed(observation())
        self.reload = mock.Mock(return_value=True)
        cfg.set_task_reloader(self.reload)
        cfg.save_config()
        self.events = mock.patch.object(net.field_recorder, 'event')
        self.event = self.events.start()
        self.addCleanup(self.events.stop)
        self.logger = mock.patch.object(cfg, 'log')
        self.log = self.logger.start()
        self.addCleanup(self.logger.stop)

    def candidate(self, **values):
        self.assertTrue(cfg.apply_live(values or {'ntrip_host': 'new.invalid', 'ntrip_mount': 'NEW'}))
        self.assertTrue(cfg.ntrip_trial_active())

    def tick(self, at, wifi=True, **values):
        cfg.ntrip_trial_tick(at, wifi, **values)

    def start(self):
        self.candidate()
        self.tick(0, start=True)
        self.reload.reset_mock()

    def disk(self):
        with open(cfg.NTRIP_TRIAL_FILE) as source:
            return json.load(source)

    def restart(self):
        cfg.load_config()
        cfg.recover_ntrip_trial()
        cfg.set_ntrip_trial_source(None)

    def outcome(self):
        return cfg.ntrip_trial_view()['s']


class TestNtripTrial(TrialFixture):
    def test_first_setup_disabled_empty_down_and_unproved_never_arm(self):
        for change in ({'ntrip_enabled': False}, {'ntrip_host': ''}, {}):
            with mock.patch.dict(cfg.CONFIG, change):
                self.machine.load()
                self.assertTrue(cfg.apply_live({'ntrip_mount': cfg.CONFIG['ntrip_mount'] + 'X'}))
                self.assertFalse(cfg.ntrip_trial_active())
        self.machine.load()
        self.machine.rtcm.feed(observation())
        with mock.patch.dict(state.app.stats, {'ntrip_state': 'backoff'}):
            self.assertTrue(cfg.apply_live({'ntrip_mount': 'NO_TRIAL'}))
        self.assertIsNone(cfg.ntrip_trial_view())

    def test_invalid_candidate_reverts_once_and_preserves_other_live_values(self):
        self.start()
        self.assertTrue(cfg.apply_live({'ntrip_read_timeout_sec': 7}))
        self.tick(59999)
        self.assertEqual(self.outcome(), 'running')
        self.tick(60000, reason='mount_error')
        self.assertEqual(self.outcome(), 'reverted')
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        self.assertEqual(cfg.CONFIG['ntrip_read_timeout_sec'], 7)
        self.assertEqual(cfg.ntrip_trial_view()['e'], 'mount_error')
        self.tick(90000)
        self.reload.assert_called_once_with()
        self.event.assert_called_once_with('ntrip_trial', {'result': 'reverted', 'reason': 'mount_error'})
        self.assertEqual(len([call for call in self.log.call_args_list
                              if call.args[:2] == ('WARN', 'NTRIP')]), 1)

    def test_first_valid_candidate_at_ten_seconds_confirms(self):
        self.start()
        self.machine.load()
        self.assertFalse(self.machine.trial_eligible())
        self.machine.rtcm.feed(observation())
        self.tick(10000, valid=self.machine.trial_eligible())
        self.assertEqual(self.outcome(), 'confirmed')
        self.tick(80000)
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
        self.reload.assert_not_called()
        self.event.assert_called_once_with('ntrip_trial', {'result': 'confirmed', 'reason': None})

    def test_previous_stream_cannot_confirm_new_generation(self):
        self.start()
        self.assertFalse(self.machine.trial_eligible())
        self.machine.load()
        self.assertIsNone(self.machine.rtcm.valid_msm_ms)
        self.tick(10000, valid=self.machine.trial_eligible())
        self.assertEqual(self.outcome(), 'running')

    def test_clock_waits_for_first_attempt_and_pauses_for_wifi(self):
        self.candidate()
        self.tick(500000)
        self.assertEqual(cfg.ntrip_trial_view()['r'], 60)
        self.tick(500000, start=True)
        self.tick(510000)
        self.tick(510000, False)
        self.tick(900000, False)
        self.assertEqual(cfg.ntrip_trial_view()['r'], 50)
        self.tick(900000)
        self.tick(950000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_identical_retry_preserves_deadline_and_conflicting_apply_refused(self):
        self.start()
        self.tick(20000)
        self.assertTrue(cfg.apply_live({'ntrip_host': 'new.invalid'}))
        self.assertEqual(cfg.ntrip_trial_view()['r'], 40)
        self.assertEqual(cfg.ntrip_trial_refusal({'ntrip_host': 'third.invalid'}), 'ntrip_trial_pending')
        self.assertFalse(cfg.apply_live({'ntrip_host': 'third.invalid'}))
        self.tick(60000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_restart_restores_checkpoint_without_new_sixty_seconds(self):
        self.start()
        self.tick(20000)
        self.restart()
        self.assertEqual(cfg.ntrip_trial_view()['r'], 40)
        self.tick(0)
        self.tick(40000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_intentional_disable_cancels_without_roll_back(self):
        self.start()
        self.assertTrue(cfg.apply_live({'ntrip_enabled': False}))
        self.assertIsNone(cfg.ntrip_trial_view())
        self.restart()
        self.tick(90000)
        self.assertIsNone(cfg.ntrip_trial_view())
        self.assertFalse(cfg.CONFIG['ntrip_enabled'])
        self.event.assert_not_called()

    def test_disable_config_failure_and_journal_rewrite_failure_preserve_authority(self):
        self.start()
        self.tick(20000)
        atomic = cfg._atomic_dump
        writes = []
        def fail(path, value):
            writes.append(path)
            if path == cfg.CONFIG['config_file'] or len(writes) > 2:
                return False
            return atomic(path, value)
        with mock.patch.object(cfg, '_atomic_dump', side_effect=fail):
            self.assertFalse(cfg.apply_live({'ntrip_enabled': False}))
        self.assertEqual(self.disk()['state'], 'cancelling')
        self.assertEqual(self.outcome(), 'running')
        self.assertTrue(cfg.CONFIG['ntrip_enabled'])
        self.restart()
        self.assertEqual(self.outcome(), 'running')
        self.assertEqual(cfg.ntrip_trial_view()['r'], 40)
        self.tick(0)
        self.tick(40000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_journal_preparation_failure_never_saves_candidate(self):
        with mock.patch.object(cfg, '_trial_write', return_value=False):
            self.assertFalse(cfg.apply_live({'ntrip_host': 'new.invalid'}))
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        self.reload.assert_not_called()

    def test_power_cut_after_preparation_before_candidate_is_harmless(self):
        prepared, _old = cfg._trial_prepare({'ntrip_host': 'new.invalid'})
        self.assertTrue(prepared)
        self.restart()
        self.assertFalse(cfg.ntrip_trial_active())
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')

    def test_reverting_decision_must_be_durable_before_caster_restore(self):
        self.start()
        with mock.patch.object(cfg, '_trial_write', return_value=False):
            self.tick(60000)
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
        self.reload.assert_not_called()
        self.tick(60001)
        self.assertEqual(self.outcome(), 'reverted')

    def test_config_write_failure_retries_reverting_after_restart(self):
        self.start()
        with mock.patch.object(cfg, 'save_config', return_value=False):
            self.tick(60000)
        self.assertEqual(self.disk()['state'], 'reverting')
        self.restart()
        self.tick(0)
        self.assertEqual(self.outcome(), 'reverted')
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')

    def test_terminal_write_failure_never_reloads_or_warns_twice(self):
        self.start()
        write = cfg._trial_write
        with mock.patch.object(cfg, '_trial_write', side_effect=lambda data:
                               False if data['state'] == 'reverted' else write(data)):
            self.tick(60000)
            self.tick(61000)
        self.tick(62000)
        self.reload.assert_called_once_with()
        self.event.assert_called_once()
        self.assertEqual(self.outcome(), 'reverted')

    def test_full_wifi_rollback_cannot_resurrect_rejected_candidate(self):
        self.start()
        cfg.stage_config({'wifi_ssid': 'new-network'})
        self.assertTrue(cfg.apply_staged_config('abcdef12'))
        self.tick(60000)
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        cfg._CONFIG_FILE_PROTECTED = cfg._CONFIG_DEFAULTS_ONLY = True
        cfg.CONFIG.update(cfg.DEFAULT_CONFIG)
        self.assertTrue(cfg.complete_rollback())
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        with open(cfg.CONFIG['config_file']) as source:
            self.assertEqual(json.load(source)['ntrip_host'], 'old.invalid')

    def test_corrupt_journal_blocks_changes_but_never_exposes_data(self):
        with open(cfg.NTRIP_TRIAL_FILE, 'w') as target:
            target.write('{broken')
        cfg.recover_ntrip_trial()
        self.assertEqual(cfg.ntrip_trial_refusal({'ntrip_host': 'third.invalid'}), 'ntrip_trial_storage')
        self.assertFalse(cfg.apply_live({'ntrip_host': 'third.invalid'}))
        self.assertIsNone(cfg.ntrip_trial_view())

    def test_runtime_owner_covers_all_atomic_variants_and_reset(self):
        paths = {path: (reset, current) for path, reset, current in cfg_factory.runtime_paths()}
        for suffix in ('', '.tmp', '.previous', '.unreadable'):
            self.assertEqual(paths[cfg.NTRIP_TRIAL_FILE + suffix], (True, True))
        self.start()
        self.assertTrue(cfg.factory_reset())
        self.assertFalse(os.path.exists(cfg.NTRIP_TRIAL_FILE))
        self.assertFalse(cfg.ntrip_trial_active())

    def test_compact_wire_including_key_and_separator_stays_within_120_bytes(self):
        self.start()
        cfg._NTRIP_TRIAL['label'] = '????????'
        for reason in cfg._NTRIP_TRIAL_REASONS:
            cfg._NTRIP_TRIAL['reason'] = reason
            value = web.network_view()['ntrip_trial']
            contribution = len(json.dumps({'ntrip_trial': value}, separators=(',', ':')).encode()) - 1
            self.assertLessEqual(contribution, 120)
            self.assertNotIn('private-synthetic', json.dumps(value))

    def test_put_exposes_trial_and_overlap_is_409(self):
        writer = FakeHttpWriter()
        web._handle_config_put(writer, b'{"ntrip_host":"new.invalid"}', '')
        response = bytes(writer.data).decode()
        self.assertIn('"window_sec": 60', response)
        self.assertIn('"applies": true', response)
        writer = FakeHttpWriter()
        web._handle_config_put(writer, b'{"ntrip_host":"third.invalid"}', '')
        self.assertIn(b'409 Conflict', writer.data)
        self.assertIn(b'ntrip_trial_pending', writer.data)

    def test_damaged_terminal_bit_does_not_clear_poison(self):
        counter = net.RtcmCounter()
        broken = bytearray(observation(more=True))
        broken[9] ^= 2  # Flip MMB to terminal without repairing CRC.
        counter.feed(broken)
        counter.feed(observation())
        self.assertIsNone(counter.valid_msm_ms)
        counter.feed(observation(epoch=345001))
        self.assertIsNotNone(counter.valid_msm_ms)

    def test_valid_epoch_before_deadline_survives_late_monitor_wakeup(self):
        self.start()
        self.tick(59000)
        self.tick(61000, valid=True, valid_ms=59999)
        self.assertEqual(self.outcome(), 'confirmed')

    def test_valid_epoch_at_or_after_deadline_cannot_confirm(self):
        self.start()
        self.tick(59000)
        self.tick(61000, valid=True, valid_ms=60000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_fallback_only_change_starts_on_kept_connection_and_clears_proof(self):
        current = self.machine.endpoint()
        self.candidate(ntrip_fallback_host='fallback.invalid', ntrip_fallback_mount='ALT')
        with mock.patch.object(state.app.wifi_connected_event, 'is_set', return_value=True):
            self.assertTrue(self.machine.load(current))
        self.assertTrue(cfg._NTRIP_TRIAL['started'])
        self.assertIsNone(self.machine.rtcm.valid_msm_ms)

    def test_first_timely_epoch_survives_later_epoch_and_reconnect_before_monitor(self):
        self.start()
        self.machine.load()
        with mock.patch.object(net.time, 'ticks_ms', return_value=59999):
            self.machine.rtcm.feed(observation())
        self.machine.rtcm.reset_stream()
        with mock.patch.object(net.time, 'ticks_ms', return_value=60000):
            self.machine.rtcm.feed(observation(epoch=345001))
        self.assertEqual(self.machine.rtcm.valid_msm_ms, 60000)
        self.assertEqual(self.machine.rtcm.first_valid_msm_ms, 59999)
        self.tick(61000, valid=self.machine.trial_proven(),
                  valid_ms=self.machine.rtcm.first_valid_msm_ms)
        self.assertEqual(self.outcome(), 'confirmed')
        cfg.CONFIG['ntrip_mount'] = 'ANOTHER'
        self.machine.load()
        self.assertIsNone(self.machine.rtcm.first_valid_msm_ms)

    def test_tick_wrap_uses_integer_elapsed_budget(self):
        self.candidate()
        wrap = 1 << 30
        with mock.patch.object(net.time, 'ticks_diff',
                               side_effect=lambda a, b: (a - b + wrap // 2) % wrap - wrap // 2):
            self.tick(wrap - 10000, start=True)
            self.tick(10000)
            self.assertEqual(cfg.ntrip_trial_view()['r'], 40)
            self.tick(50000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_atomic_trial_tmp_and_previous_recover(self):
        self.start()
        self.tick(20000)
        for suffix in ('.tmp', '.previous'):
            os.rename(cfg.NTRIP_TRIAL_FILE, cfg.NTRIP_TRIAL_FILE + suffix)
            self.restart()
            self.assertEqual(self.outcome(), 'running')
            self.assertEqual(cfg.ntrip_trial_view()['r'], 40)
            self.assertTrue(os.path.exists(cfg.NTRIP_TRIAL_FILE))

    def test_disable_after_config_landed_before_terminal_publication_recovers_cancelled(self):
        self.start()
        write = cfg._trial_write
        with mock.patch.object(cfg, '_trial_write', side_effect=lambda data:
                               False if data['state'] == 'none' else write(data)):
            self.assertTrue(cfg.apply_live({'ntrip_enabled': False}))
        self.assertEqual(self.disk()['state'], 'cancelling')
        self.restart()
        self.assertIsNone(cfg.ntrip_trial_view())
        self.assertFalse(cfg.CONFIG['ntrip_enabled'])

    def test_restore_reboot_and_wifi_rollback_preserve_trial(self):
        self.assertTrue(cfg.apply_config_change({'wifi_ssid': 'candidate-network',
                                                'ntrip_host': 'new.invalid'}, 'abcdef12'))
        self.tick(0, start=True)
        self.tick(10000)
        self.restart()
        self.assertEqual(cfg.ntrip_trial_view()['r'], 50)
        self.assertTrue(cfg.rollback_pending_config('authentication_failed'))
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
        self.tick(0)
        self.tick(50000)
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        self.assertEqual(cfg.config_result_read()['status'], 'failed')

    def test_boot_full_wifi_recovery_preserves_reverted_authority_with_unreadable_config(self):
        self.start()
        cfg.stage_config({'wifi_ssid': 'candidate-network'})
        self.assertTrue(cfg.apply_staged_config('abcdef12'))
        self.tick(60000)
        self.assertTrue(cfg.config_result_write('failed', details={'code': 'storage_error'}))
        with open(cfg.CONFIG['config_file'], 'w') as target:
            target.write('{broken')
        cfg.CONFIG.clear()
        cfg.CONFIG.update(cfg.DEFAULT_CONFIG)
        cfg.load_config()
        cfg.recover_ntrip_trial()
        self.assertEqual(self.outcome(), 'reverted')
        cfg.resolve_interrupted_apply()
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')

    def test_journal_io_recovery_failure_blocks_endpoint_changes(self):
        self.start()
        with mock.patch.object(cfg_store, 'recover_atomic', side_effect=OSError(5)):
            cfg.recover_ntrip_trial()
        self.assertTrue(cfg._NTRIP_TRIAL_BLOCKED)
        self.assertFalse(cfg.apply_live({'ntrip_host': 'third.invalid'}))

    def test_confirmation_persistence_failure_never_disarms_rollback(self):
        self.start()
        with mock.patch.object(cfg, '_trial_write', return_value=False):
            self.tick(10000, valid=True)
        self.assertEqual(self.outcome(), 'running')
        self.restart()
        self.assertEqual(self.outcome(), 'running')


class TestTrialClientLifecycle(TrialFixture, unittest.IsolatedAsyncioTestCase):
    async def test_monitor_reverts_while_client_is_parked(self):
        self.start()
        client = net.NtripClient(gnss.UartTx(FakeUART()))
        cfg.set_task_reloader(client.reload)
        stop = asyncio.Event()
        now = [0]
        calls = []
        async def wait(awaitable, timeout):
            awaitable.close()
            calls.append(timeout)
            now[0] += 10000
            raise asyncio.TimeoutError()
        with mock.patch.object(net, 'shutdown_event', stop), \
                mock.patch.object(net.time, 'ticks_ms', side_effect=lambda: now[0]), \
                mock.patch.object(state.app.wifi_connected_event, 'is_set', return_value=True), \
                mock.patch.object(net.asyncio, 'wait_for', side_effect=wait):
            client.machine.load()
            await client._trial_monitor()
        self.assertEqual(self.outcome(), 'reverted')
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        self.assertTrue(client.machine.reload_requested)
        self.assertTrue(all(value == 1 for value in calls))
        self.assertIsNone(client._trial_task)

    async def test_client_cancellation_cleans_monitor_but_preserves_trial(self):
        self.start()
        client = net.NtripClient(gnss.UartTx(FakeUART()))
        entered = asyncio.Event()
        async def stalled():
            entered.set()
            await asyncio.Event().wait()
        with mock.patch.object(client, '_run', side_effect=stalled), \
                mock.patch.object(net, 'shutdown_event', asyncio.Event()):
            task = asyncio.create_task(client.run())
            await entered.wait()
            monitor = client._trial_task
            self.assertIsNotNone(monitor)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(monitor.done())
        self.assertIsNone(client._trial_task)
        self.assertFalse(client._running)
        self.assertEqual(self.outcome(), 'running')

    async def test_no_trial_creates_no_monitor_task(self):
        client = net.NtripClient(gnss.UartTx(FakeUART()))
        with mock.patch.object(client, '_run', new=mock.AsyncMock()), \
                mock.patch.object(net.asyncio, 'create_task') as create:
            await client.run()
        create.assert_not_called()

    async def test_config_auth_and_csrf_refusals_cannot_arm_trial(self):
        for refusal in ('401 Unauthorized', '403 Forbidden'):
            writer = FakeHttpWriter()
            with mock.patch.object(web, '_admin_allowed', return_value=False), \
                    mock.patch.object(web, '_send_auth_refusal',
                                      side_effect=lambda target, *_: target.write(refusal.encode())):
                await web._handle_config_request(writer, '/api/config', 'PUT', '',
                                                 b'{"ntrip_host":"new.invalid"}', False, {})
            self.assertIn(refusal.encode(), writer.data)
            self.assertFalse(cfg.ntrip_trial_active())
            self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')


class TestTrialCasterFlow(TrialFixture, NtripFlowFixture):
    async def test_real_client_reload_confirms_only_candidate_epoch(self):
        original_wait = net.asyncio.wait_for
        async def poll(awaitable, seconds):
            if seconds == 1:
                awaitable.close()
                await asyncio.sleep(0)
                raise asyncio.TimeoutError()
            await asyncio.sleep(0)  # real socket waits yield; immediate fake coroutines do not
            return await original_wait(awaitable, seconds)
        def apply_on_read(count):
            if count == 2:
                self.assertTrue(self.client.machine.trial_eligible())
                cfg.set_task_reloader(self.client.reload)
                self.assertTrue(cfg.apply_live({'ntrip_host': 'new.invalid'}))
                self.assertFalse(self.client.machine.trial_proven())
        with mock.patch.object(net.asyncio, 'wait_for', side_effect=poll):
            await self.run_caster(require_gga=False, on_read=apply_on_read,
                attempts=[{'chunks': [(10, observation()), (0, b'old-tail')]},
                          {'chunks': [(10000, observation())] + [(1, observation())] * 5}],
                backoffs=1)
        self.assertEqual(self.outcome(), 'confirmed')
        self.assertEqual(self.hosts(), ['caster.invalid', 'new.invalid'])
        self.assertEqual(len([item for item in self.events if item[0] == 'ntrip_trial']), 1)
        self.assertEqual([data['reason'] for data, _ in self.end_events()].count('reload'), 1)
        self.assertIsNone(self.client._trial_task)

    async def test_real_client_bad_crc_and_parked_auth_failure_revert(self):
        original_wait = net.asyncio.wait_for
        async def poll(awaitable, seconds):
            if seconds == 1:
                awaitable.close()
                await asyncio.sleep(0)
                raise asyncio.TimeoutError()
            await asyncio.sleep(0)  # real socket waits yield; immediate fake coroutines do not
            return await original_wait(awaitable, seconds)
        def apply_on_read(count):
            if count == 2:
                cfg.set_task_reloader(self.client.reload)
                self.assertTrue(cfg.apply_live({'ntrip_host': 'new.invalid'}))
        corrupt = observation()[:-3] + b'\0\0\0'
        with mock.patch.object(net.asyncio, 'wait_for', side_effect=poll):
            await self.run_caster(require_gga=False, on_read=apply_on_read,
                attempts=[{'chunks': [(10, observation()), (0, b'old-tail')]},
                          {'chunks': [(10000, corrupt)]},
                          {'headers': [b'HTTP/1.1 401 Unauthorized\r\n']}],
                extra_config={'ntrip_retry_delay_sec': 30, 'ntrip_retry_max_sec': 30},
                stop_when=lambda: cfg.ntrip_trial_view() is not None
                                 and cfg.ntrip_trial_view()['s'] == 'reverted', backoffs=100)
        self.assertEqual(self.outcome(), 'reverted')
        events = [data for kind, data, _ in self.events if kind == 'ntrip_trial']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['result'], 'reverted')
        self.assertEqual(self.hosts()[:2], ['caster.invalid', 'new.invalid'])


class TestTrialHttp(TrialFixture):
    def test_real_session_and_csrf_policy_gate_endpoint_changes(self):
        from http_request_fixtures import http_request
        from support import access
        access.reset()
        self.addCleanup(access.reset)
        body = b'{"ntrip_host":"new.invalid"}'
        prefix = b'PUT /api/config HTTP/1.0\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n'
        response = http_request(prefix + b'\r\n' + body)
        self.assertIn(b'401 Unauthorized', response)
        self.assertFalse(cfg.ntrip_trial_active())
        session, error = access.login('ABCDEF123456', 'ABCDEF123456', '203.0.113.9')
        self.assertIsNone(error)
        cookie = b'Cookie: rtk_session=' + session['token'].encode() + b'\r\n'
        response = http_request(prefix + cookie + b'\r\n' + body)
        self.assertIn(b'403 Forbidden', response)
        self.assertFalse(cfg.ntrip_trial_active())
        csrf = b'X-CSRF-Token: ' + session['csrf'].encode() + b'\r\n'
        response = http_request(prefix + cookie + csrf + b'\r\n' + body)
        self.assertIn(b'200 OK', response)
        self.assertTrue(cfg.ntrip_trial_active())
        self.assertIn(b'"applies": true', response)

    def test_config_export_and_diagnostics_never_contain_journal_credentials(self):
        self.start()
        cfg.CONFIG['ntrip_pass'] = 'new-secret-only'
        cfg.CONFIG['ntrip_user'] = 'new-user-only'
        cfg.CONFIG['ntrip_mount'] = 'NEW'
        package = web.diagnostics_snapshot()
        text = json.dumps(package)
        self.assertNotIn('private-synthetic', text)
        self.assertNotIn('new-secret-only', text)
        self.assertEqual(package['network']['ntrip_trial']['s'], 'running')
        backup = web.config_backup()
        self.assertNotIn('ntrip_trial', backup)
        self.assertNotIn('private-synthetic', json.dumps(backup))

    def test_actual_power_loss_after_journal_or_candidate_write_recovers_by_config(self):
        from http_request_fixtures import PowerCut
        atomic = cfg._atomic_dump
        for after in (1, 2):
            cfg.CONFIG.update(ntrip_host='old.invalid', ntrip_mount='OLD')
            cfg._NTRIP_TRIAL = None
            cfg._NTRIP_TRIAL_BLOCKED = False
            self.machine.load()
            self.machine.rtcm.feed(observation())
            cfg.set_ntrip_trial_source(self.machine.trial_eligible)
            cfg.save_config()
            count = [0]
            def cut(path, value):
                result = atomic(path, value)
                count[0] += 1
                if count[0] == after:
                    raise PowerCut()
                return result
            with mock.patch.object(cfg, '_atomic_dump', side_effect=cut):
                with self.assertRaises(PowerCut):
                    cfg.apply_live({'ntrip_host': 'new.invalid'})
            self.restart()
            if after == 1:
                self.assertFalse(cfg.ntrip_trial_active())
                self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
            else:
                self.assertTrue(cfg.ntrip_trial_active())
                self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')

    def _failed_cancel_recovers_phase(self, phase):
        self.start()
        if phase == 'confirmed':
            self.tick(10000, valid=True)
        elif phase == 'reverting':
            with mock.patch.object(cfg, 'save_config', return_value=False):
                self.tick(60000)
        elif phase == 'reverted':
            self.tick(60000)
        elif phase == 'none':
            self.assertTrue(cfg.apply_live({'ntrip_enabled': False}))
        cfg.set_ntrip_trial_source(None)
        cfg.stage_config({'wifi_ssid': 'candidate-network'})
        self.assertTrue(cfg.apply_staged_config('abcdef12'))
        atomic = cfg._atomic_dump
        writes = [0]
        def fail(path, value):
            writes[0] += 1
            return atomic(path, value) if writes[0] == 1 else False
        changes = {'ntrip_enabled': False} if phase in ('reverting', 'reverted') else {'ntrip_host': 'third.invalid'}
        with mock.patch.object(cfg, '_atomic_dump', side_effect=fail):
            self.assertFalse(cfg.apply_live(changes))
        self.assertEqual(self.disk()['state'], 'cancelling')
        self.assertEqual(self.disk()['cancel_state'], phase)
        self.restart()
        self.assertEqual(cfg._NTRIP_TRIAL['state'], phase)
        if phase in ('reverting', 'reverted'):
            cfg.CONFIG.update(cfg.DEFAULT_CONFIG)
            cfg._CONFIG_FILE_PROTECTED = cfg._CONFIG_DEFAULTS_ONLY = True
            self.assertTrue(cfg.complete_rollback())
            self.assertEqual(cfg.CONFIG['ntrip_host'], 'old.invalid')
        else:
            self.assertFalse(cfg.ntrip_trial_active())

    def test_failed_cancel_never_resurrects_confirmed_trial(self):
        self._failed_cancel_recovers_phase('confirmed')

    def test_failed_cancel_preserves_reverting_authority_through_full_wifi_rollback(self):
        self._failed_cancel_recovers_phase('reverting')

    def test_failed_cancel_preserves_reverted_authority_through_full_wifi_rollback(self):
        self._failed_cancel_recovers_phase('reverted')

    def test_failed_cancel_preserves_none_phase(self):
        self._failed_cancel_recovers_phase('none')

    def test_failed_start_checkpoint_remembers_first_attempt_without_another_start(self):
        self.candidate()
        with mock.patch.object(cfg, '_trial_write', return_value=False):
            self.tick(0, start=True)
        self.assertTrue(cfg._NTRIP_TRIAL['started'])
        self.tick(10000)
        self.assertEqual(cfg.ntrip_trial_view()['r'], 50)
        self.tick(60000)
        self.assertEqual(self.outcome(), 'reverted')

    def test_failed_confirmation_checkpoint_retries_timely_decision_after_deadline(self):
        self.start()
        with mock.patch.object(cfg, '_trial_write', return_value=False):
            self.tick(10000, valid=True, valid_ms=10000)
            self.tick(60000, valid=True, valid_ms=10000)
        self.tick(60001, valid=True, valid_ms=10000)
        self.assertEqual(self.outcome(), 'confirmed')
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
        self.reload.assert_not_called()

    def _full_wifi_recovery_supersedes_later_candidate(self, cleanup_error=False):
        self.start()
        self.tick(10000, valid=True)
        cfg.stage_config({'wifi_ssid': 'candidate-network'})
        self.assertTrue(cfg.apply_staged_config('abcdef12'))
        self.machine.load()
        self.machine.rtcm.feed(observation())
        self.assertTrue(cfg.apply_live({'ntrip_host': 'third.invalid'}))
        self.assertTrue(cfg.ntrip_trial_active())
        cfg.CONFIG.update(cfg.DEFAULT_CONFIG)
        cfg._CONFIG_FILE_PROTECTED = cfg._CONFIG_DEFAULTS_ONLY = True
        if cleanup_error:
            with mock.patch.object(cfg_store, 'finish', side_effect=OSError(5)):
                self.assertFalse(cfg.complete_rollback())
        else:
            self.assertTrue(cfg.complete_rollback())
        self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
        self.assertFalse(cfg.ntrip_trial_active())
        self.assertIsNone(cfg.ntrip_trial_refusal({'ntrip_host': 'fourth.invalid'}))

    def test_full_wifi_recovery_cancels_superseded_running_authority(self):
        self._full_wifi_recovery_supersedes_later_candidate()

    def test_full_wifi_cleanup_failure_still_cancels_superseded_running_authority(self):
        self._full_wifi_recovery_supersedes_later_candidate(cleanup_error=True)

    def test_disable_with_long_valid_credential_needs_no_third_credential_copy(self):
        cfg.CONFIG['ntrip_pass'] = 'x' * 700
        self.machine.load()
        self.machine.rtcm.feed(observation())
        self.start()
        self.assertTrue(cfg.apply_live({'ntrip_enabled': False}))
        self.assertFalse(cfg.ntrip_trial_active())
        self.assertFalse(cfg.CONFIG['ntrip_enabled'])

    def test_failed_disable_with_long_credential_keeps_sparse_cancel_recoverable(self):
        cfg.CONFIG['ntrip_pass'] = 'x' * 700
        self.machine.load()
        self.machine.rtcm.feed(observation())
        self.start()
        atomic = cfg._atomic_dump
        writes = [0]
        def fail(path, value):
            writes[0] += 1
            return atomic(path, value) if writes[0] == 1 else False
        with mock.patch.object(cfg, '_atomic_dump', side_effect=fail):
            self.assertFalse(cfg.apply_live({'ntrip_enabled': False}))
        self.assertEqual(self.disk()['cancel'], {'ntrip_enabled': False})
        self.restart()
        self.assertTrue(cfg.ntrip_trial_active())
        self.assertTrue(cfg.CONFIG['ntrip_enabled'])

    def test_canonical_credentials_do_not_acquire_trial_length_limits(self):
        # Ordinary PUT accepts 1100 chars; two partial restores can independently
        # populate much longer secrets while staying below each route body limit.
        for length in (1024, 1100, 14000):
            with self.subTest(length=length):
                cfg._NTRIP_TRIAL = None
                cfg._NTRIP_TRIAL_BLOCKED = False
                cfg._NTRIP_TRIAL_CONFIRMED = False
                cfg.CONFIG.update(ntrip_host='old.invalid', ntrip_enabled=True,
                                  ntrip_pass='x' * length, ntrip_fallback_pass='y' * length)
                self.machine.load()
                self.machine.rtcm.feed(observation())
                cfg.set_ntrip_trial_source(self.machine.trial_eligible)
                self.assertTrue(cfg.save_config())
                clean, code, error = cfg.prepare_config_change({'ntrip_pass': 'x' * length})
                self.assertIsNone(error)
                self.assertEqual(clean['ntrip_pass'], 'x' * length)
                self.assertTrue(cfg.apply_live({'ntrip_host': 'new.invalid'}))
                self.assertTrue(cfg.ntrip_trial_active())
                self.restart()
                self.assertTrue(cfg.ntrip_trial_active())
                self.assertEqual(cfg._NTRIP_TRIAL['previous']['ntrip_pass'], 'x' * length)
                self.assertIs(cfg._NTRIP_TRIAL['previous']['ntrip_pass'], cfg.CONFIG['ntrip_pass'])
                self.assertIs(cfg._NTRIP_TRIAL['candidate']['ntrip_pass'], cfg.CONFIG['ntrip_pass'])
                self.assertTrue(cfg.apply_live({'ntrip_enabled': False}))
                self.assertFalse(cfg.ntrip_trial_active())

    def test_journal_fixed_schema_rejects_unknown_fields_and_wrong_types(self):
        self.start()
        original = self.disk()
        for changes in ({'schema': True}, {'unexpected': {'data': [1, 2]}},
                        {'remaining': '60'}, {'state': 'cancelling'}):
            damaged = dict(original)
            damaged.update(changes)
            with open(cfg.NTRIP_TRIAL_FILE, 'w') as target:
                json.dump(damaged, target)
            cfg.recover_ntrip_trial()
            self.assertTrue(cfg._NTRIP_TRIAL_BLOCKED)
            self.assertEqual(cfg.CONFIG['ntrip_host'], 'new.invalid')
