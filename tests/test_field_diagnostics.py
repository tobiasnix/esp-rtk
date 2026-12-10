# SPDX-License-Identifier: AGPL-3.0-only
"""Durability, bounded diagnostic work, frame validation and access control."""

from fakes import payload_frame as frame, msm
import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from support import state, net, gnss, web, sentence, access, FakeUART
import field_diagnostics
from field_diagnostics import (FieldRecorder, CorrectionProbe, MAX_RTCM_QUEUE,
                               MAX_NMEA, SAMPLE_INTERVAL_MS, FLUSH_INTERVAL_MS,
                               FLUSH_SLICE_BYTES, DELETE_PAUSE_MS)
from http_fixtures import FakeWriter








class ProbeTests(unittest.TestCase):
    def test_fragmented_crc_verified_masks_and_station(self):
        probe = CorrectionProbe()
        encoded = msm()
        for byte in b'noise' + encoded:
            probe.feed(bytes([byte]))
        result = probe.snapshot()
        self.assertEqual(result['types'], {'1077': 1})
        self.assertEqual(result['msm'][0]['signal_ids'], [2, 22])
        self.assertEqual(result['msm'][0]['satellite_ids'], [1, 12])
        self.assertEqual(result['msm'][0]['station'], 54)
        self.assertEqual(result['msm'][0]['epoch_raw'], 345000)
        self.assertEqual(result['msm'][0]['active_cells'], 4)
        self.assertEqual(probe.snapshot()['types'], {})

    def test_bad_crc_is_rejected_and_next_frame_recovers(self):
        probe = CorrectionProbe()
        bad = bytearray(msm());bad[-1] ^= 1
        probe.feed(bad + msm(1097))
        result = probe.snapshot()
        self.assertEqual(result['types'], {'1097': 1})
        self.assertEqual(result['crc_failures'], 1)

    def test_multiple_masks_same_type_survive_and_memory_is_bounded(self):
        probe = CorrectionProbe()
        for i in range(1, 65):
            probe.feed(msm(satellites=(i,)))
        report = probe.snapshot()
        self.assertEqual(report['types'], {'1077': 64})
        self.assertEqual(len(report['msm']), 32)
        self.assertEqual(report['mask_drops'], 32)
        probe.feed(b'\xd3\x03\xff' + b'a' * 2000)
        self.assertLessEqual(len(probe.buffer), 1029)

    def test_reconnect_does_not_join_frames_from_separate_tcp_streams(self):
        probe = CorrectionProbe()
        encoded = msm()
        probe.feed(encoded[:12])
        probe.reset_stream()
        probe.feed(encoded)
        result = probe.snapshot()
        self.assertEqual(result['types'], {'1077': 1})
        self.assertEqual(result['crc_failures'], 0)
        self.assertEqual(result['truncated_frames'], 1)

    def test_short_msm_does_not_invent_signals(self):
        probe = CorrectionProbe()
        probe.feed(frame(b'\x43\x50'))
        self.assertEqual(probe.snapshot()['msm'], [])


class RunDriverMixin:
    """Drives FieldRecorder.run() of self.recorder on a fake clock."""

    def drive_run(self, stop_at, statvfs=os.statvfs, on_sleep=None):
        """Run run() on a fake clock until stop_at; log flush calls, sleeps,
        statvfs calls and segment opens in order. on_sleep(ms, clock), if
        given, runs inside every sleep before the clock advances."""
        clock, log = [0], []
        recorder = self.recorder
        real_flush = recorder.flush

        async def fake_sleep(ms):
            log.append(('sleep', clock[0], ms))
            if on_sleep is not None:
                on_sleep(ms, clock)
            clock[0] += ms

        def flush(max_bytes=None):
            log.append(('flush', clock[0], max_bytes, [r['kind'] for r in recorder.events]))
            real_flush(max_bytes)

        def logged_statvfs(path):
            log.append(('statvfs', clock[0]))
            return statvfs(path)

        def logged_open(path, mode='r'):
            log.append(('open', clock[0], os.path.basename(path), mode))
            return open(path, mode)

        with mock.patch.dict(state.app.stats, {'loop_lag_ms': 0, 'loop_lag_max_ms': 0}), \
                mock.patch.object(state.app, '_loop_lag_window_max_ms', None), \
                mock.patch.dict(state._instances, {}, clear=True), \
                mock.patch.object(state, 'shutdown_event', SimpleNamespace(is_set=lambda: clock[0] >= stop_at)), \
                mock.patch.object(time, 'ticks_ms', side_effect=lambda: clock[0]), \
                mock.patch('field_diagnostics.asyncio.sleep_ms', fake_sleep), \
                mock.patch('field_diagnostics.os.statvfs', logged_statvfs), \
                mock.patch('field_diagnostics.open', logged_open, create=True), \
                mock.patch.object(recorder, 'flush', flush):
            asyncio.run(recorder.run())
        return log


class RecorderTests(RunDriverMixin, unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.prefix = self.folder.name + '/diagnostic'
        self.recorder = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)

    def tearDown(self):
        self.folder.cleanup()

    def records(self, recorder=None):
        result = []
        for item in (recorder or self.recorder).files:
            with open(item[1]) as handle:
                for line in handle:
                    try: result.append(json.loads(line))
                    except ValueError: pass
        return result

    def test_off_means_no_flash_and_no_capture(self):
        self.recorder.event('ignored')
        self.recorder.observe_rtcm(msm())
        self.recorder.observe_nmea('$GPGSV')
        self.recorder.sample()
        self.assertEqual(os.listdir(self.folder.name), [])
        self.assertEqual(self.recorder.rtcm_bytes, 0)
        self.assertEqual(self.recorder.nmea, [])

    def test_resume_after_torn_tail_uses_new_boot_and_same_session(self):
        first = self.recorder
        first.start();first.event('marker', {'label': 'walking'});first.flush()
        path = first.current[1]
        with open(path, 'ab') as handle: handle.write(b'{"incomplete":')
        old_bytes = Path(path).read_bytes()
        resumed = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        resumed.initialize();resumed.flush()
        self.assertTrue(resumed.enabled)
        self.assertEqual(resumed.session, first.session)
        self.assertNotEqual(resumed.boot, first.boot)
        self.assertNotEqual(resumed.current[1], path)
        self.assertEqual(Path(path).read_bytes(), old_bytes)
        self.assertEqual(self.records(resumed)[-1]['kind'], 'boot')
        resumed.stop()
        stopped = FieldRecorder(self.prefix);stopped.initialize()
        self.assertFalse(stopped.enabled)

    def test_ring_removes_only_owned_old_segments(self):
        protected = self.folder.name + '/diagnostic-user.jsonl'
        with open(protected, 'w') as handle: handle.write('keep')
        self.recorder.start()
        for i in range(80):
            self.recorder.event('test', {'padding': 'a' * 800, 'number': i})
            self.recorder.flush()
        self.assertLessEqual(len(self.recorder.files), 3)
        self.assertLessEqual(self.recorder.status()['stored_bytes'], 3 * 4096)
        self.assertEqual(Path(protected).read_text(), 'keep')
        self.assertEqual(self.records()[-1]['data']['number'], 79)
        self.assertGreater(self.recorder.rotations, 0)

    def test_connection_burst_uses_one_reserve_check_per_flash_batch(self):
        self.recorder.start()
        for _ in range(5): self.recorder.event('wifi_attempt', {'profile': 'network-1'})
        with mock.patch.object(self.recorder, '_space', wraps=self.recorder._space) as space:
            self.recorder.flush()
        self.assertEqual(space.call_count, 1)
        self.assertEqual(sum(r['kind'] == 'wifi_attempt' for r in self.records()), 5)

    def test_storage_error_is_visible_and_stop_disables_resume(self):
        self.recorder.start()
        with mock.patch.object(self.recorder, '_space', side_effect=OSError('storage_reserve')):
            self.recorder.event('marker');self.recorder.flush()
            self.assertEqual(self.recorder.status()['error'], 'storage_reserve')
            self.recorder.stop()
        resumed = FieldRecorder(self.prefix);resumed.initialize()
        self.assertFalse(resumed.enabled)

    def test_clock_reset_explicit_and_uptime_monotonic(self):
        self.recorder.start()
        before = self.recorder.stamp('before', {})
        with mock.patch('field_diagnostics.time.gmtime', return_value=(2000, 1, 1, 0, 0, 0, 0, 1)):
            invalid = self.recorder.stamp('invalid', {})
        after = self.recorder.stamp('after', {})
        self.assertIsNone(invalid['utc'])
        self.assertFalse(invalid['clock_valid'])
        self.assertTrue(after['clock_valid'])
        self.assertLessEqual(before['up_ms'], invalid['up_ms'])
        self.assertLessEqual(invalid['up_ms'], after['up_ms'])

    def test_queue_limits_report_evidence_loss(self):
        self.recorder.start()
        for _ in range(100):
            self.recorder.observe_nmea(sentence('GPGSV,1,1,01,01,30,120,40,1'))
            self.recorder.event('marker')
        self.assertEqual(len(self.recorder.nmea), MAX_NMEA)
        self.assertGreater(self.recorder.dropped_events, 0)
        self.assertEqual(self.recorder.dropped_nmea, 100 - MAX_NMEA)
        self.recorder.observe_rtcm(b'x' * MAX_RTCM_QUEUE)
        self.recorder.observe_rtcm(b'x')
        self.assertEqual(self.recorder.rtcm_bytes, 0)
        self.assertEqual(self.recorder.dropped_rtcm_bytes, MAX_RTCM_QUEUE + 1)

    def test_rtcm_queue_holds_several_full_ntrip_reads(self):
        # #125: the NTRIP client now reads up to NTRIP_READ_BYTES per scheduler round.
        # A worker that falls one turn behind while a backlog drains must not drop the
        # queue and reset the frame probe.
        from net import NTRIP_READ_BYTES
        self.recorder.start()
        for _ in range(3):
            self.recorder.observe_rtcm(b'x' * NTRIP_READ_BYTES)
        self.assertEqual(self.recorder.dropped_rtcm_bytes, 0)
        self.assertEqual(self.recorder.rtcm_bytes, 3 * NTRIP_READ_BYTES)

    def test_stationary_snapshot_contains_actual_gst_and_correction_fields(self):
        self.wide_recorder()  # #41's sample fields: a whole sample in one record
        self.recorder.start()
        fix = {'utc': '120000.00', 'qual': 4, 'sats': 20, 'hdop': .5,
               'lat': 1., 'lon': 2., 'alt': 3., 'station_id': '0054', 'correction_age_sec': 2.,
               'receiver_accuracy': {'utc': '120000.00', 'horizontal_sigma_m': .003, 'altitude_sigma_m': .005}}
        with mock.patch.object(state.app, '_last_fix', fix), mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.sample();self.recorder.flush()
        saved = self.records()[-1]
        self.assertEqual(saved['kind'], 'sample')
        self.assertEqual(saved['data']['fix']['correction_age_sec'], 2.)
        self.assertEqual(saved['data']['fix']['station_id'], '0054')
        self.assertEqual(saved['data']['fix']['receiver_accuracy']['altitude_sigma_m'], .005)
        self.assertEqual(saved['data']['signal_summary']['observations'], [])

    def test_sample_carries_tick_based_fix_age_and_stale_flag(self):
        self.recorder.start()
        fix = {'utc': '120000.00', 'qual': 4, 'lat': 1., 'lon': 2., 'alt': 3.}
        with mock.patch.object(state.app, '_last_fix', fix), \
                mock.patch.object(state.app, '_fix_ticks_ms', 47000), \
                mock.patch.object(state.app, '_fix_expired', False), \
                mock.patch.object(state.time, 'ticks_ms', return_value=50000), \
                mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.sample(); self.recorder.flush()
        saved = self.records()[-1]
        self.assertEqual(saved['data']['fix_age_ms'], 3000)
        self.assertIs(saved['data']['fix_stale'], True)

    def test_sample_carries_the_exact_integer_position_fields(self):
        self.recorder.start()
        fix = {'utc': '120000.00', 'qual': 4, 'lat': 1., 'lon': 2., 'alt': 3.,
               'lat_e8': 12345600, 'lon_e8': -65432100,
               'alt_mm': 123456, 'geoid_sep_mm': 12300}
        with mock.patch.object(state.app, '_last_fix', fix), mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.sample()
            self.recorder.flush()
        saved = self.records()[-1]['data']['fix']
        for key in ('lat_e8', 'lon_e8', 'alt_mm', 'geoid_sep_mm'):
            self.assertEqual(saved[key], fix[key], key)

    def test_sample_derives_the_ellipsoid_height_from_alt_and_geoid_separation(self):
        self.recorder.start()
        fix = {'utc': '120000.00', 'qual': 4, 'alt_mm': 123456, 'geoid_sep_mm': 12300}
        with mock.patch.object(state.app, '_last_fix', fix), mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.sample()
            self.recorder.flush()
        self.assertEqual(self.records()[-1]['data']['fix']['alt_ellipsoid_mm'], 135756)
        for partial in ({'utc': '120000.00', 'qual': 4, 'alt_mm': 123456},
                        {'utc': '120000.00', 'qual': 4, 'alt_mm': 123456, 'geoid_sep_mm': None}):
            with mock.patch.object(state.app, '_last_fix', partial), mock.patch.dict(state._instances, {}, clear=True):
                self.recorder.sample()
                self.recorder.flush()
            saved = self.records()[-1]['data']['fix']
            self.assertIn('alt_ellipsoid_mm', saved)
            self.assertIsNone(saved['alt_ellipsoid_mm'])

    def test_nmea_is_compacted_outside_producer_path(self):
        self.wide_recorder()  # #41's sample fields: a whole sample in one record
        self.recorder.start()
        self.recorder.observe_nmea(sentence('GPGSV,1,1,02,01,30,120,40,02,20,200,35,1'))
        self.recorder.observe_nmea(sentence('GNGSA,A,3,01,02,,,,,,,,,,,1.0,0.5,0.8,1'))
        self.assertEqual(len(self.recorder.nmea), 2)
        self.recorder._consume_nmea()
        self.assertEqual(self.recorder.nmea, [])
        self.recorder.sample();self.recorder.flush()
        summary = self.records()[-1]['data']['signal_summary']
        self.assertEqual(summary['observations'][0], ['GP', '1', 1, 30, 120, 40])
        self.assertEqual(summary['observations'][1], ['GP', '1', 2, 20, 200, 35])
        self.assertEqual(summary['used_satellites']['1'], [1, 2])

    def test_segment_advertises_reduced_cadence_and_batched_flush(self):
        self.recorder.start()
        header = next(r for r in self.records() if r['kind'] == 'segment')
        self.assertEqual(header['data']['schema'], 2)
        self.assertEqual(header['data']['sample_interval_ms'], SAMPLE_INTERVAL_MS)
        self.assertEqual(header['data']['flush_interval_ms'], FLUSH_INTERVAL_MS)

    def test_latest_gst_retains_its_own_epoch_before_gga_attachment(self):
        self.wide_recorder()  # #41's sample fields: a whole sample in one record
        self.recorder.start()
        latest = {'utc': '120001.00', 'horizontal_sigma_m': .004, 'altitude_sigma_m': .008}
        handler = SimpleNamespace(last_gst=latest, last_gst_time=1)
        with mock.patch.object(state.app, '_last_fix', {'utc': '120000.00'}), mock.patch.dict(state._instances, {'gnss': handler}, clear=True):
            self.recorder.sample();self.recorder.flush()
        data = self.records()[-1]['data']
        self.assertIsNone(data['fix']['receiver_accuracy'])
        self.assertEqual(data['latest_gst'], latest)

    def test_sample_separates_network_silence_from_storage_delay(self):
        self.recorder.start()
        client = net.NtripClient(gnss.UartTx(FakeUART()))
        client._flow.update({'read_timeouts': 2, 'rx_chunks': 100,
                             'connections': 1,
                             'dns_ms': 12, 'dns_max_ms': 900, 'connect_ms': 30,
                             'connect_max_ms': 4700, 'dns_unseparated': 0})
        client.tx.counters['uart_write_max_ms'] = 7
        self.recorder.last_write_ms = 2500
        self.recorder.max_write_ms = 3100
        before = self.recorder.flush_count
        with mock.patch.dict(state._instances, {'ntrip': client}, clear=True):
            self.recorder.sample()
        self.assertEqual(self.recorder.flush_count, before)
        self.recorder.flush()
        data = self.records()[-1]['data']
        self.assertEqual(data['ntrip']['flow']['read_timeouts'], 2)
        self.assertEqual(data['ntrip']['flow']['rx_chunks'], 100)
        self.assertIsNone(data['ntrip']['flow']['rx_age_ms'])
        self.assertEqual(data['ntrip']['flow']['dns_max_ms'], 900)
        self.assertEqual(data['ntrip']['flow']['connect_max_ms'], 4700)
        self.assertEqual(data['ntrip']['flow']['dns_unseparated'], 0)
        self.assertEqual(data['ntrip']['flow']['uart_write_max_ms'], 7)   # from UartTx (#28b)
        # #41 adds the per-sample open/write/close/statvfs maxima (tested below).
        self.assertEqual({key: data['storage'][key] for key in
                          ('flush_count', 'last_write_ms', 'max_write_ms')},
                         {'flush_count': before, 'last_write_ms': 2500, 'max_write_ms': 3100})
        self.assertNotIn('host', data['ntrip']['flow'])
        self.assertEqual(self.recorder.flush_count, before + 1)
        self.assertIsNone(data['ntrip']['epoch_age_sec'])
        self.assertIsNone(data['ntrip']['substate'])

    def loop_lag_samples(self):
        self.recorder.flush()
        return [r['data']['loop_lag_max_ms'] for r in self.records() if r['kind'] == 'sample']

    def test_sample_reports_loop_lag_since_the_previous_sample(self):
        with mock.patch.dict(state.app.stats, {'loop_lag_ms': 0, 'loop_lag_max_ms': 0}), \
                mock.patch.object(state.app, '_loop_lag_window_max_ms', None), \
                mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.start()
            for lag in (40, 900, 10):
                state.app.note_loop_lag(lag)
            self.recorder.sample(); self.recorder.sample()
            lags = self.loop_lag_samples()
        self.assertEqual(lags, [900, None])

    def test_recording_start_discards_lag_from_before_the_recording(self):
        with mock.patch.dict(state.app.stats, {'loop_lag_ms': 0, 'loop_lag_max_ms': 0}), \
                mock.patch.object(state.app, '_loop_lag_window_max_ms', None), \
                mock.patch.dict(state._instances, {}, clear=True):
            state.app.note_loop_lag(3000)                  # boot phase before the first start
            self.recorder.start(); state.app.note_loop_lag(50); self.recorder.sample()
            self.recorder.stop(); state.app.note_loop_lag(2500)   # pause between recordings
            self.recorder.start(); self.recorder.sample()
            state.app.note_loop_lag(70); self.recorder.sample()
            lags = self.loop_lag_samples()
        self.assertEqual(lags, [50, None, 70])

    def test_first_sample_after_start_waits_one_interval_and_carries_ticker_lag(self):
        # run() was idle long enough for its sampling deadline to have elapsed; the
        # 100 ms ticker notes lag on every tick. start() discards the lag window, so a
        # sample taken right after it would report null although the ticker is healthy.
        clock, stop, taken = [0], [False], []
        start_at = 60000

        async def fake_sleep(ms):
            before = clock[0]
            clock[0] += ms
            if clock[0] // 100 != before // 100:
                state.app.note_loop_lag(5)
            if not self.recorder.enabled and clock[0] >= start_at and not taken:
                self.recorder.start()
            if clock[0] >= start_at + 2 * SAMPLE_INTERVAL_MS:
                stop[0] = True

        real_sample = self.recorder.sample

        def sample():
            taken.append(clock[0])
            real_sample()

        with mock.patch.dict(state.app.stats, {'loop_lag_ms': 0, 'loop_lag_max_ms': 0}), \
                mock.patch.object(state.app, '_loop_lag_window_max_ms', None), \
                mock.patch.dict(state._instances, {}, clear=True), \
                mock.patch.object(state, 'shutdown_event', SimpleNamespace(is_set=lambda: stop[0])), \
                mock.patch.object(time, 'ticks_ms', side_effect=lambda: clock[0]), \
                mock.patch('field_diagnostics.asyncio.sleep_ms', fake_sleep), \
                mock.patch.object(self.recorder, 'sample', sample):
            asyncio.run(self.recorder.run())
            lags = self.loop_lag_samples()
        self.assertTrue(taken)
        self.assertGreaterEqual(taken[0], start_at + SAMPLE_INTERVAL_MS)
        self.assertEqual(lags[0], 5)
        self.assertNotIn(None, lags)

    def statvfs_with_headroom(self, headroom):
        """statvfs tuple whose reserve headroom (free - total // 5) is exactly headroom."""
        return (1, 1, 1000000, 200000 + headroom, 200000 + headroom, 0, 0, 0, 0, 255)

    def big_recorder(self):
        return FieldRecorder(self.prefix, segment_bytes=65536)

    def test_reserve_budget_skips_statvfs_for_small_batches_in_one_segment(self):
        recorder = self.big_recorder()
        with mock.patch('field_diagnostics.os.statvfs', wraps=os.statvfs) as statvfs:
            recorder.start()
            for i in range(5):
                recorder.event('marker', {'number': i})
                recorder.flush()
        self.assertEqual(statvfs.call_count, 1)
        self.assertEqual([r['data']['number'] for r in self.records(recorder) if r['kind'] == 'marker'],
                         list(range(5)))

    def test_every_new_segment_gets_a_real_reserve_check(self):
        with mock.patch('field_diagnostics.os.statvfs', wraps=os.statvfs) as statvfs:
            self.recorder.start()
            for i in range(20):
                self.recorder.event('test', {'padding': 'a' * 800, 'number': i})
                self.recorder.flush()
        self.assertGreaterEqual(self.recorder.sequence, 3)
        self.assertGreaterEqual(statvfs.call_count, self.recorder.sequence)

    def test_exhausted_reserve_budget_checks_again(self):
        recorder = self.big_recorder()
        # Headroom just above what the start batch (header + start record) requires.
        with mock.patch('field_diagnostics.os.statvfs',
                        return_value=self.statvfs_with_headroom(8192 + 400)) as statvfs:
            recorder.start()
            self.assertEqual(statvfs.call_count, 1)
            self.assertIsNone(recorder.error)
            recorder.event('marker')
            recorder.flush()
        self.assertEqual(statvfs.call_count, 2)
        self.assertIsNone(recorder.error)
        self.assertEqual(self.records(recorder)[-1]['kind'], 'marker')

    def test_reserve_shortfall_without_removable_segments_reports_error_and_clears_budget(self):
        recorder = self.big_recorder()
        with mock.patch('field_diagnostics.os.statvfs',
                        return_value=self.statvfs_with_headroom(8192 + 400)) as statvfs:
            recorder.start()
            self.assertGreater(recorder._reserve_budget, 0)
            statvfs.return_value = self.statvfs_with_headroom(100)
            recorder.event('marker')
            recorder.flush()
        self.assertEqual(recorder.status()['error'], 'storage_reserve')
        self.assertEqual(recorder._reserve_budget, 0)
        self.assertEqual(len(recorder.files), 1)
        self.assertEqual(recorder.status()['pending_records'], 1)

    def test_sliced_flush_writes_one_batch_up_to_the_slice_size(self):
        recorder = self.big_recorder()
        recorder.start()
        for i in range(3):
            recorder.event('test', {'padding': 'a' * 1400, 'number': i})
        recorder.flush(FLUSH_SLICE_BYTES)
        self.assertEqual(len(recorder.events), 1)
        self.assertEqual(recorder.events[0]['data']['number'], 2)
        self.assertEqual([r['data']['number'] for r in self.records(recorder) if r['kind'] == 'test'], [0, 1])
        self.assertIsNone(recorder.error)

    def test_sliced_flush_writes_a_record_larger_than_the_slice_alone(self):
        recorder = self.big_recorder()
        recorder.start()
        recorder.event('test', {'padding': 'a' * 10000, 'number': 0})
        recorder.event('test', {'number': 1})
        recorder.flush(FLUSH_SLICE_BYTES)
        self.assertIsNone(recorder.error)
        self.assertEqual(len(recorder.events), 1)
        self.assertEqual(recorder.events[0]['data']['number'], 1)
        self.assertEqual([r['data']['number'] for r in self.records(recorder) if r['kind'] == 'test'], [0])

    def test_run_drains_due_records_in_slices_between_loop_iterations(self):
        self.recorder = self.big_recorder()
        self.recorder.start()
        for i in range(8):
            self.recorder.event('test', {'padding': 'a' * 1400, 'number': i})
        # Samples (every 5 s) queue behind the test records; the final flush must
        # find no test record left, so only the drain can have written them.
        log = self.drive_run(FLUSH_INTERVAL_MS + 2000)
        sliced = [index for index, entry in enumerate(log)
                  if entry[0] == 'flush' and entry[2] == FLUSH_SLICE_BYTES]
        # 8 test records and the 6 samples up to the due time, all about 1.6 KB,
        # go two per 4 KB slice into the one 64 KB segment: 4 + 3 slices.
        self.assertEqual([log[index][3][0] for index in sliced], ['test'] * 4 + ['sample'] * 3)
        self.assertTrue(all(log[index][1] >= FLUSH_INTERVAL_MS for index in sliced))
        for first, second in zip(sliced, sliced[1:]):
            self.assertTrue(any(entry[0] == 'sleep' for entry in log[first + 1:second]))
        final = log[-1]
        self.assertEqual(final[:3], ('flush', FLUSH_INTERVAL_MS + 2000, None))
        self.assertNotIn('test', final[3])
        self.assertEqual([r['data']['number'] for r in self.records() if r['kind'] == 'test'],
                         list(range(8)))
        self.assertIsNone(self.recorder.error)

    def test_run_stops_draining_after_a_write_error_until_the_next_interval(self):
        self.recorder = self.big_recorder()
        self.recorder.start()
        self.recorder.event('marker')
        with mock.patch.object(self.recorder, '_space', side_effect=OSError('storage_reserve')):
            log = self.drive_run(2 * FLUSH_INTERVAL_MS + 1000)
        sliced = [entry[1] for entry in log if entry[0] == 'flush' and entry[2] == FLUSH_SLICE_BYTES]
        # Exactly one slice per due interval, not one per 50 ms loop iteration.
        self.assertEqual(sliced, [FLUSH_INTERVAL_MS, 2 * FLUSH_INTERVAL_MS])
        self.assertEqual(self.recorder.status()['error'], 'storage_reserve')

    def segment_creations(self, log):
        return [index for index, entry in enumerate(log) if entry[0] == 'open' and entry[3] == 'wb']

    def test_run_checks_the_reserve_for_a_new_segment_one_pass_before_writing_it(self):
        self.recorder.start()                       # 4096-byte segments, ring of 3
        for i in range(4):
            self.recorder.event('test', {'padding': 'a' * 1400, 'number': i})
        log = self.drive_run(FLUSH_INTERVAL_MS + 2000)
        created = self.segment_creations(log)
        self.assertGreaterEqual(len(created), 3)    # including ring removals
        # One statvfs per new segment and none for the slices in between.
        self.assertEqual(sum(entry[0] == 'statvfs' for entry in log), len(created))
        for index in created:
            before = [i for i in range(index) if log[i][0] in ('open', 'statvfs')]
            check = before[-1]
            # The check comes after the previous segment's last write, in an
            # earlier loop pass than the header ...
            self.assertEqual(log[check][0], 'statvfs')
            self.assertEqual(log[before[-2]][0], 'open')
            self.assertTrue(any(entry[0] == 'sleep' for entry in log[check + 1:index]))
            # ... and the header pass writes the slice too, without a new check.
            following = log[index + 1]
            self.assertEqual(following[:3], ('open', log[index][1], log[index][2]))
            self.assertEqual(following[3], 'ab')
        self.assertGreater(self.recorder.rotations, 0)
        self.assertEqual(log[-1][:3], ('flush', FLUSH_INTERVAL_MS + 2000, None))
        self.assertNotIn('test', log[-1][3])
        self.assertIsNone(self.recorder.error)

    def test_run_stops_draining_after_an_error_in_the_reserve_pass_until_the_next_interval(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=4096)   # no ring removal
        self.recorder.start()
        for i in range(2):                          # nearly fill the first segment
            self.recorder.event('test', {'padding': 'a' * 1400, 'number': i})
            self.recorder.flush()
        self.recorder.event('marker')
        self.recorder.event('test', {'padding': 'a' * 1400, 'number': 2})
        calls, real_statvfs = [], os.statvfs     # drive_run patches os.statvfs itself

        def statvfs(path):
            calls.append(path)
            if len(calls) == 1:
                raise OSError(5)
            return real_statvfs(path)

        log = self.drive_run(2 * FLUSH_INTERVAL_MS + 1000, statvfs)
        sliced = [entry[1] for entry in log if entry[0] == 'flush' and entry[2] == FLUSH_SLICE_BYTES]
        # The failed check ends the drain: one slice in the first interval.
        self.assertEqual([t for t in sliced if t < 2 * FLUSH_INTERVAL_MS], [FLUSH_INTERVAL_MS])
        first_open = self.segment_creations(log)[0]
        # The next interval checks again in its first pass and writes in the second.
        self.assertEqual(log[first_open][1], 2 * FLUSH_INTERVAL_MS + 50)
        self.assertEqual([entry[1] for entry in log if entry[0] == 'statvfs'][:2],
                         [FLUSH_INTERVAL_MS, 2 * FLUSH_INTERVAL_MS])
        self.assertEqual([r['kind'] for r in self.records() if r['kind'] in ('marker', 'test')],
                         ['test', 'test', 'marker', 'test'])
        self.assertIsNone(self.recorder.error)

    def test_synchronous_flush_across_a_rotation_checks_once_and_writes_in_the_same_call(self):
        self.recorder.start()
        for i in range(3):                          # one record per 2 KB batch
            self.recorder.event('test', {'padding': 'a' * 1400, 'number': i})
        with mock.patch('field_diagnostics.os.statvfs', wraps=os.statvfs) as statvfs:
            self.recorder.flush()
        self.assertEqual(self.recorder.sequence, 2)
        self.assertEqual(statvfs.call_count, 1)
        self.assertEqual(self.recorder.events, [])
        with open(self.recorder.files[-1][1]) as handle:
            kinds = [json.loads(line)['kind'] for line in handle]
        self.assertEqual(kinds, ['segment', 'test'])
        self.assertIsNone(self.recorder.error)

    def test_sample_carries_the_epoch_age_and_stale_substate(self):
        from fakes import SUNDAY_0001, msm_epoch
        self.recorder.start()
        client = net.NtripClient(gnss.UartTx(FakeUART()))
        with mock.patch.object(time, 'gmtime', return_value=SUNDAY_0001):
            client.rtcm.feed(msm_epoch(1075, 18_000))          # 60 s old
            with mock.patch.dict(state._instances, {'ntrip': client}, clear=True), \
                    mock.patch.dict(state.app.stats, {'ntrip_substate': 'stale'}):
                self.recorder.sample()
        self.recorder.flush()
        ntrip = self.records()[-1]['data']['ntrip']
        self.assertEqual(ntrip['epoch_age_sec'], 60.0)
        self.assertEqual(ntrip['substate'], 'stale')

    def wide_recorder(self):
        # A whole sample fits one record (half a segment) whatever state the
        # earlier test modules left in the app.
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536, max_segments=3)

    def sample_field(self, name):
        self.recorder.flush()
        return [r['data'][name] for r in self.records() if r['kind'] == 'sample']

    RECORDER_STEPS = {'recorder_open': 7, 'recorder_write': 11, 'recorder_close': 13,
                      'recorder_statvfs': 17, 'recorder_remove': 3}

    def test_sample_reports_recorder_open_write_close_statvfs_maxima(self):
        import field_diagnostics
        self.wide_recorder()
        with mock.patch.object(field_diagnostics, 'note_storage_step',
                               lambda name, started: self.RECORDER_STEPS[name]):
            self.recorder.start()
            self.recorder.event('marker', {'label': 'one'})
            self.recorder.flush()
            self.recorder.sample()
        [storage] = self.sample_field('storage')
        self.assertEqual({key: storage[key] for key in
                          ('open_max_ms', 'write_max_ms', 'close_max_ms', 'statvfs_max_ms')},
                         {'open_max_ms': 7, 'write_max_ms': 11, 'close_max_ms': 13,
                          'statvfs_max_ms': 17})

    def test_recorder_maxima_reset_per_sample(self):
        import field_diagnostics
        self.wide_recorder()
        with mock.patch.object(field_diagnostics, 'note_storage_step',
                               lambda name, started: self.RECORDER_STEPS[name]):
            self.recorder.start()
            self.recorder.event('marker', {'label': 'one'})
            self.recorder.flush()
            self.recorder.sample()
            self.recorder.sample()
        first, second = self.sample_field('storage')
        self.assertEqual(first['write_max_ms'], 11)
        self.assertEqual({key: second[key] for key in
                          ('open_max_ms', 'write_max_ms', 'close_max_ms', 'statvfs_max_ms')},
                         dict.fromkeys(('open_max_ms', 'write_max_ms', 'close_max_ms',
                                        'statvfs_max_ms')))

    def test_field_sample_has_tracking_block(self):
        self.wide_recorder()
        # #126: a line paused at the limit is visible in the field log, as an
        # event from the tracker's hook and as state in every later sample.
        import tracking
        from fakes import FIX
        writable = {'free_flash_bytes': 8_000_000, 'required_flash_reserve_bytes': 3_000_000,
                    'estimated_temporary_bytes': 16_384, 'writable': True}
        with mock.patch.object(tracking.Tracker, 'storage_capacity', return_value=writable):
            tracker = tracking.Tracker(self.folder.name + '/tracking.jsonl')
            try:
                tracker.max_features = 2
                tracker.on_event = self.recorder.event
                tracker.create_project('Diagnostics')
                line = tracker.start_line('Line', 1, fix=FIX)
                tracker._note_append({}, 1400)
                self.recorder.start()
                with mock.patch.dict(state._instances, {'tracking': tracker}, clear=True):
                    self.recorder.sample()
                    tracker.add_vertex(dict(FIX, lon_e8=800002000), source='automatic')
                    with self.assertRaisesRegex(ValueError, 'point limit'):
                        tracker.add_vertex(dict(FIX, lon_e8=800004000), source='automatic')
                    self.recorder.sample()
                with mock.patch.dict(state._instances, {}, clear=True):
                    self.recorder.sample()
            finally:
                tracker.point_store.close()
                tracker._sync_journal(True)
        first, paused, absent = self.sample_field('tracking')
        # The append window covers the time since the previous sample and restarts.
        self.assertEqual(first, {'used': 1, 'limit': 2, 'line_state': 'recording',
                                 'pause_reason': None, 'queue_depth': 0, 'appends': 1,
                                 'max_append_ms': 1400, 'appends_over_1000ms': 1,
                                 'background_checkpoint_ms': None, 'hook_errors': 0,
                                 'io_max_ms': first['io_max_ms'], 'index_writes': 0,
                                 'index_lag_events': 3, 'storage_bytes_valid': True,
                                 'rewrite_pending': False})
        # #41: the first window saw the journal flushes of the two events.
        self.assertIsInstance(first['io_max_ms']['journal_flush'], int)
        self.assertEqual(paused, {'used': 2, 'limit': 2, 'line_state': 'paused',
                                  'pause_reason': 'capacity_limit', 'queue_depth': 0,
                                  'appends': 0, 'max_append_ms': None,
                                  'appends_over_1000ms': 0, 'background_checkpoint_ms': None,
                                  'hook_errors': 0, 'io_max_ms': paused['io_max_ms'],
                                  'index_writes': 0, 'index_lag_events': 5,
                                  'storage_bytes_valid': True, 'rewrite_pending': False})
        self.assertIsNone(absent)
        [event] = [r for r in self.records() if r['kind'] == 'line_paused']
        self.assertEqual(event['data']['reason'], 'capacity_limit')
        self.assertEqual(event['data']['line_id'], line['id'])
        self.assertEqual((event['data']['used'], event['data']['limit']), (2, 2))
        # Every value at its widest still adds only a small block to each sample.
        widest = dict(paused, used=10000, limit=10000, queue_depth=64, appends=99,
                      max_append_ms=99999, appends_over_1000ms=99,
                      background_checkpoint_ms=99999, hook_errors=99)
        # The #41 storage fields have their own budget (test_sample_growth).
        for key in ('io_max_ms', 'index_writes', 'index_lag_events', 'storage_bytes_valid',
                    'rewrite_pending'):
            widest.pop(key)
        self.assertLessEqual(len(json.dumps({'tracking': widest})), 260)

    def diagnostic_tracker(self):
        import tracking
        from fakes import FIX
        writable = {'free_flash_bytes': 8_000_000, 'required_flash_reserve_bytes': 3_000_000,
                    'estimated_temporary_bytes': 16_384, 'writable': True}
        patch = mock.patch.object(tracking.Tracker, 'storage_capacity', return_value=writable)
        patch.start()
        self.addCleanup(patch.stop)
        tracker = tracking.Tracker(self.folder.name + '/tracking.jsonl')
        self.addCleanup(tracker._sync_journal, True)
        self.addCleanup(tracker.point_store.close)
        tracker.create_project('Diagnostics')
        tracker.start_line('Line', 1, fix=FIX)
        return tracker

    def test_a_new_recording_discards_writes_from_before_it(self):
        self.wide_recorder()
        # The first sample of a recording covers only its own interval; the
        # since-boot /status counters are not touched.
        tracker = self.diagnostic_tracker()
        stats = {}
        with mock.patch.dict(state._instances, {'tracking': tracker}, clear=True):
            tracker._note_append(stats, 1500)
            tracker._note_checkpoint(stats, 800)
            self.recorder.start()                    # initial enable
            self.recorder.sample()
            tracker._note_append(stats, 30)
            self.recorder.sample()
            self.recorder.stop()
            tracker._note_append(stats, 1200)        # while the recorder is off
            self.recorder.start()                    # stop -> start
            self.recorder.sample()
        windows = [(block['appends'], block['max_append_ms'], block['appends_over_1000ms'],
                    block['background_checkpoint_ms']) for block in self.sample_field('tracking')]
        self.assertEqual(windows, [(0, None, 0, None), (1, 30, 0, None), (0, None, 0, None)])
        self.assertEqual(stats, {'tracking_max_append_ms': 1500, 'tracking_appends_over_1000ms': 2,
                                 'tracking_background_checkpoint_ms': 800})

    def test_a_full_event_queue_counts_drops_not_hook_errors(self):
        tracker = self.diagnostic_tracker()
        tracker.on_event = self.recorder.event
        self.recorder.start()
        with mock.patch.object(self.recorder, 'flush'):
            while len(self.recorder.events) < field_diagnostics.MAX_EVENTS:
                self.recorder.event('marker', {'label': 'marker'})
            before = self.recorder.dropped_events
            tracker.set_line_state('pause')
        self.assertEqual(self.recorder.dropped_events, before + 1)
        self.assertEqual(tracker.event_hook_errors, 0)
        self.assertNotIn('line_paused', [record['kind'] for record in self.recorder.events])

    def test_sample_carries_the_clock_backlog_skips_only_as_reported(self):
        self.wide_recorder()
        self.recorder.start()
        with mock.patch.dict(state._instances, {}, clear=True), \
                mock.patch.dict(state.app.stats):
            state.app.stats['clock_backlog_skips'] = 3
            self.recorder.sample()
            del state.app.stats['clock_backlog_skips']
            self.recorder.sample()
        reported, absent = self.sample_field('runtime')
        self.assertEqual(reported['clock_backlog_skips'], 3)
        self.assertIsNone(absent['clock_backlog_skips'])

    def test_sample_carries_capture_event_errors_only_as_reported(self):
        self.wide_recorder()
        self.recorder.start()
        with mock.patch.dict(state._instances, {}, clear=True), \
                mock.patch.dict(state.app.stats):
            state.app.stats.update({'capture_event_errors': 2, 'capture_drain_timeouts': 1})
            self.recorder.sample()
            for key in ('capture_event_errors', 'capture_drain_timeouts'):
                del state.app.stats[key]
            self.recorder.sample()
        reported, absent = self.sample_field('runtime')
        self.assertEqual((reported['capture_event_errors'], reported['capture_drain_timeouts']),
                         (2, 1))
        self.assertIsNone(absent['capture_event_errors'])
        self.assertIsNone(absent['capture_drain_timeouts'])

    def test_a_failing_tracking_probe_does_not_lose_the_sample(self):
        self.wide_recorder()
        self.recorder.start()
        tracker = mock.Mock()
        tracker.diagnostics_sample.side_effect = RuntimeError('broken')
        with mock.patch.dict(state._instances, {'tracking': tracker}, clear=True):
            self.recorder.sample()
        self.assertEqual(self.sample_field('tracking'), [None])

    def test_sample_carries_the_nmea_backlog_only_as_reported(self):
        self.wide_recorder()
        self.recorder.start()
        with mock.patch.dict(state._instances, {}, clear=True), \
                mock.patch.dict(state.app.stats):
            state.app.stats.update({'nmea_backlog_bytes': 812, 'nmea_backlog_max_bytes': 9400})
            self.recorder.sample()
            for key in ('nmea_backlog_bytes', 'nmea_backlog_max_bytes'):
                del state.app.stats[key]
            self.recorder.sample()
        reported, absent = self.sample_field('runtime')
        self.assertEqual((reported['nmea_backlog_bytes'], reported['nmea_backlog_max_bytes']),
                         (812, 9400))
        self.assertIsNone(absent['nmea_backlog_bytes'])
        self.assertIsNone(absent['nmea_backlog_max_bytes'])

    def test_network_transitions_have_profile_without_credentials(self):
        self.recorder.start()
        with mock.patch.dict(state._instances, {'field_diagnostics': self.recorder}):
            old = dict(state.app.stats)
            try:
                state.app.stats['wifi_profile'] = 'network-2'
                state.app.set_access_state('CONNECTING')
                state.app.set_access_state('ONLINE')
                state.app.set_ntrip_state('connecting')
                state.app.set_ntrip_state('streaming')
            finally:
                state.app.stats.clear();state.app.stats.update(old)
        self.recorder.flush()
        transitions = [r for r in self.records() if r['kind'].endswith('_state')]
        self.assertTrue(transitions)
        self.assertTrue(all(r['data']['profile'] == 'network-2' for r in transitions))

    def test_download_excludes_active_files_and_blocks_restart_while_streaming(self):
        self.recorder.start()
        writer = FakeWriter()
        with mock.patch.object(web, 'field_recorder', self.recorder), mock.patch.object(web, '_admin_allowed', return_value=True):
            asyncio.run(web._handle_field_diagnostics(writer, '/api/field-diagnostics/export', 'GET', b'', False, {}))
        self.assertIn(b'409 Conflict', writer.buf)
        self.recorder.stop()
        recorder = self.recorder
        class RacingWriter(FakeWriter):
            async def drain(inner):
                with self.assertRaises(ValueError): recorder.start()
        writer = RacingWriter()
        with mock.patch.object(web, 'field_recorder', self.recorder), mock.patch.object(web, '_admin_allowed', return_value=True):
            asyncio.run(web._handle_field_diagnostics(writer, '/api/field-diagnostics/export', 'GET', b'', False, {}))
        self.assertIn(b'200 OK', writer.buf)
        self.assertIn(b'"kind": "stop"', writer.buf)
        self.assertEqual(self.recorder.export_readers, 0)
        self.recorder.start()

    def test_field_log_length_includes_every_segment_separator(self):
        for count in (0, 1, 32):
            with self.subTest(segments=count), tempfile.TemporaryDirectory() as folder:
                prefix = str(Path(folder) / "diagnostic")
                parts = [b'{"kind":"sample"}\n' * (i + 1) for i in range(count)]
                for i, part in enumerate(parts, 1):
                    Path(f"{prefix}-{i:08d}.jsonl").write_bytes(part)
                recorder = FieldRecorder(prefix)
                expected = b"".join(part + b"\n" for part in parts)
                with mock.patch.object(web, "field_recorder", recorder), \
                        mock.patch.object(web, "_admin_allowed", return_value=True):
                    for method, body in (("GET", expected), ("HEAD", b"")):
                        writer = FakeWriter()
                        asyncio.run(web._handle_field_export(writer, method, b"", False, {}))
                        headers, _, actual = writer.buf.partition(b"\r\n\r\n")
                        self.assertIn(b"200 OK", headers)
                        self.assertIn(b"Content-Length: " + str(len(expected)).encode(), headers.split(b"\r\n"))
                        self.assertEqual(actual, body)
                        self.assertEqual(recorder.export_readers, 0)

    def test_missing_field_log_segment_refuses_before_streaming(self):
        path = Path(f"{self.recorder.prefix}-00000001.jsonl")
        path.write_bytes(b'{"kind":"sample"}\n')
        self.recorder.initialize()
        self.assertEqual(len(self.recorder.files), 1)
        path.unlink()
        writer = FakeWriter()
        with mock.patch.object(web, "field_recorder", self.recorder), \
                mock.patch.object(web, "_admin_allowed", return_value=True):
            asyncio.run(web._handle_field_export(writer, "GET", b"", False, {}))
        self.assertIn(b"500 Internal Server Error", writer.buf)
        self.assertIn(b"diagnostics_unreadable", writer.buf)
        self.assertNotIn(b"200 OK", writer.buf)
        self.assertEqual(self.recorder.export_readers, 0)

    def test_real_session_requires_csrf_and_same_origin_for_controls(self):
        access.reset()
        session, error = access.login("test-code", "test-code")
        self.assertIsNone(error)
        headers = {"cookie": "rtk_session=" + session["token"], "host": "local.test"}
        with mock.patch.object(web, 'field_recorder', self.recorder):
            def call(method, extra):
                writer = FakeWriter()
                asyncio.run(web._handle_field_diagnostics(writer, '/api/field-diagnostics', method,
                    b'{"action":"start"}', False, dict(headers, **extra)))
                return writer.buf
            self.assertIn(b'200 OK', call('GET', {}))
            self.assertIn(b'403 Forbidden', call('POST', {}))
            self.assertIn(b'403 Forbidden', call('POST', {'x-csrf-token': session['csrf'], 'origin': 'http://external.test'}))
            self.assertFalse(self.recorder.enabled)
            self.assertIn(b'200 OK', call('POST', {'x-csrf-token': session['csrf'], 'origin': 'http://local.test'}))
            self.assertTrue(self.recorder.enabled)
        access.reset()

    def test_api_authorization_and_csrf_checks_precede_initialization(self):
        with mock.patch.object(web, 'field_recorder', self.recorder), mock.patch.object(web, '_admin_allowed', return_value=False) as allowed:
            for path, method in [('/api/field-diagnostics', 'GET'), ('/api/field-diagnostics', 'POST'), ('/api/field-diagnostics/export', 'HEAD')]:
                writer = FakeWriter()
                asyncio.run(web._handle_field_diagnostics(writer, path, method, b'{"action":"start"}', False, {}))
                self.assertIn(b'401 Unauthorized', writer.buf)
                self.assertEqual(allowed.call_args.args[2], method)
        self.assertFalse(self.recorder.initialized)
        self.assertFalse(self.recorder.enabled)


class DeleteRecordingsFixture:
    """A temporary recorder folder and helpers shared by the deletion tests."""

    def setUp(self):
        self.use_fresh_folder()

    def use_fresh_folder(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.prefix = self.folder.name + '/diagnostic'
        self.recorder = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)

    def fill(self):
        self.recorder.start()
        for i in range(10):
            self.recorder.event('test', {'padding': 'a' * 800, 'number': i})
            self.recorder.flush()
        self.recorder.stop()
        self.assertEqual(len(self.recorder.files), 3)

    def segment_names(self):
        return sorted(name for name in os.listdir(self.folder.name)
                      if name.startswith('diagnostic-') and name.endswith('.jsonl')
                      and len(name) == len('diagnostic-00000000.jsonl') and name[11:19].isdigit())

    def failing_remove(self, stuck):
        real_remove = os.remove

        def remove(path):
            if path == stuck:
                raise OSError(5, 'EIO')
            return real_remove(path)
        return remove

    def saved_state(self):
        with open(self.prefix + '.state') as handle:
            return json.load(handle)


class DeleteRecordingsTests(RunDriverMixin, DeleteRecordingsFixture, unittest.TestCase):
    def test_delete_removes_every_segment_and_resets_the_recorder(self):
        protected = self.folder.name + '/diagnostic-user.jsonl'
        with open(protected, 'w') as handle: handle.write('keep')
        self.fill()
        r = self.recorder
        before = r.status()['stored_bytes']
        r.dropped_events, r.dropped_nmea, r.dropped_rtcm_bytes = 2, 3, 4
        r.error = 'write_failed'
        sizes = list(r.delete_recordings())
        self.assertEqual(len(sizes), 3)
        self.assertEqual(sum(sizes), before)
        self.assertEqual(self.segment_names(), [])
        self.assertEqual(Path(protected).read_text(), 'keep')
        with open(self.prefix + '.state') as handle:
            self.assertEqual(json.load(handle), {'enabled': False, 'session': None})
        status = r.status()
        for key, value in (('segments', 0), ('stored_bytes', 0), ('rotations_this_boot', 0),
                           ('samples_this_boot', 0), ('dropped_events', 0), ('dropped_nmea', 0),
                           ('dropped_rtcm_bytes', 0), ('max_write_ms', 0), ('error', None),
                           ('pending_records', 0), ('session', None), ('enabled', False)):
            self.assertEqual(status[key], value, key)
        self.assertEqual((r.sequence, r.current, r.last_sample, r._reserve_budget, r._prepared, r.deleting, r.flush_count),
                         (0, None, None, 0, False, False, 0))
        self.assertNotIn('freed_bytes', status)

    def test_delete_does_not_rescan_before_removing(self):
        self.fill()
        r = self.recorder
        with mock.patch.object(r, '_scan_segments', wraps=r._scan_segments) as scan:
            steps = r.delete_recordings()
            next(steps)
            self.assertEqual(scan.call_count, 0)
            list(steps)
            # Only the final rebuild scans the folder.
            self.assertEqual(scan.call_count, 1)

    def test_delete_removes_more_than_32_segments_and_keeps_foreign_entries(self):
        for number in range(1, 41):
            with open('%s-%08d.jsonl' % (self.prefix, number), 'w') as handle:
                handle.write('0123456789')
        for number in range(200):
            with open('%s/other-%03d.txt' % (self.folder.name, number), 'w') as handle:
                handle.write('x')
        r = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        r.initialize()
        self.assertEqual(len(r.files), 40)
        sizes = list(r.delete_recordings())
        self.assertEqual(len(sizes), 40)
        self.assertEqual(sum(sizes), 400)
        self.assertEqual(self.segment_names(), [])
        self.assertEqual(len([name for name in os.listdir(self.folder.name) if name.startswith('other-')]), 200)

    def test_a_vanished_segment_counts_as_removed(self):
        self.fill()
        r = self.recorder
        os.remove(r.files[1][1])
        sizes = list(r.delete_recordings())
        self.assertEqual(len(sizes), 3)
        self.assertNotIn(None, sizes)
        self.assertIsNone(r.status()['error'])
        self.assertEqual(r.status()['segments'], 0)

    def test_boot_after_delete_finds_nothing_and_does_not_resume(self):
        self.fill()
        list(self.recorder.delete_recordings())
        booted = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        booted.initialize()
        self.assertEqual(booted.status()['segments'], 0)
        self.assertFalse(booted.enabled)
        self.assertIsNone(booted.session)
        self.assertEqual(booted.sequence, 0)

    def test_start_after_delete_begins_at_sequence_one(self):
        self.fill()
        r = self.recorder
        list(r.delete_recordings())
        r.start()
        self.assertEqual(r.files[0][0], 1)
        self.assertTrue(r.files[0][1].endswith('-00000001.jsonl'))
        self.assertEqual(r.status()['segments'], 1)

    def test_delete_is_refused_while_recording_exporting_or_deleting(self):
        r = self.recorder
        r.start()
        names = self.segment_names()
        with self.assertRaises(ValueError) as ctx:
            next(r.delete_recordings())
        self.assertEqual(str(ctx.exception), 'diagnostics_busy')
        self.assertEqual(self.segment_names(), names)
        self.assertFalse(r.deleting)
        r.stop()
        r.export_readers = 1
        names = self.segment_names()
        with self.assertRaises(ValueError) as ctx:
            next(r.delete_recordings())
        self.assertEqual(str(ctx.exception), 'diagnostics_busy')
        self.assertEqual(self.segment_names(), names)
        self.assertFalse(r.deleting)
        r.export_readers = 0
        first = r.delete_recordings()
        next(first)
        self.assertTrue(r.deleting)
        with self.assertRaises(ValueError) as ctx:
            next(r.delete_recordings())
        self.assertEqual(str(ctx.exception), 'diagnostics_busy')
        with self.assertRaises(ValueError) as ctx:
            r.start()
        self.assertEqual(str(ctx.exception), 'delete_in_progress')
        list(first)
        self.assertFalse(r.deleting)

    def test_scan_failure_before_deleting_leaves_the_lock_free(self):
        self.fill()
        names = self.segment_names()
        r = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        self.assertFalse(r.initialized)
        with mock.patch.object(field_diagnostics.os, 'listdir', side_effect=OSError(5, 'EIO')):
            with self.assertRaises(OSError):
                next(r.delete_recordings())
        self.assertFalse(r.deleting)
        self.assertEqual(self.segment_names(), names)
        self.assertEqual(len(names), 3)

    def test_delete_continues_after_a_failed_removal_and_rebuilds_from_the_filesystem(self):
        self.fill()
        r = self.recorder
        stuck = r.files[1]
        sizes = []
        with mock.patch.object(field_diagnostics.os, 'remove', side_effect=self.failing_remove(stuck[1])):
            with self.assertRaises(OSError) as ctx:
                for size in r.delete_recordings():
                    sizes.append(size)
        self.assertEqual(str(ctx.exception), 'delete_incomplete')
        self.assertEqual(len(sizes), 3)
        self.assertIsNone(sizes[1])
        self.assertEqual(r.files, [stuck])
        self.assertEqual(r.files[0][2], os.stat(stuck[1]).st_size)
        self.assertEqual(r.sequence, stuck[0])
        self.assertEqual(r.status()['error'], 'delete_failed')
        self.assertFalse(r.deleting)
        self.assertEqual(self.saved_state(), {'enabled': False, 'session': None})

    def test_state_write_failure_after_delete_is_reported_and_releases_the_lock(self):
        self.fill()
        r = self.recorder
        with mock.patch.object(r, '_persist', side_effect=OSError('enospc')):
            with self.assertRaises(OSError) as ctx:
                list(r.delete_recordings())
        self.assertEqual(str(ctx.exception), 'delete_incomplete')
        self.assertEqual(self.segment_names(), [])
        self.assertFalse(r.deleting)
        self.assertEqual(r.error, 'delete_failed')

    def test_final_scan_failure_reports_conservatively_and_releases_the_lock(self):
        for error in (OSError(5, 'EIO'), MemoryError()):
            with self.subTest(error=type(error).__name__):
                self.use_fresh_folder()
                self.fill()
                r = self.recorder
                stuck = r.files[1]
                with mock.patch.object(field_diagnostics.os, 'remove', side_effect=self.failing_remove(stuck[1])), \
                        mock.patch.object(r, '_scan_segments', side_effect=error):
                    with self.assertRaises(OSError) as ctx:
                        list(r.delete_recordings())
                self.assertEqual(str(ctx.exception), 'delete_incomplete')
                self.assertFalse(r.deleting)
                self.assertEqual(r.error, 'delete_failed')
                self.assertEqual(r.files, [stuck])
                self.assertEqual(r.status()['segments'], 1)

    def test_close_with_failing_final_scan_releases_the_lock_without_raising(self):
        self.fill()
        r = self.recorder
        steps = r.delete_recordings()
        next(steps)
        with mock.patch.object(r, '_scan_segments', side_effect=OSError(5, 'EIO')):
            steps.close()
        self.assertFalse(r.deleting)
        self.assertEqual(r.error, 'delete_failed')
        self.assertEqual(len(r.files), 2)

    def test_closing_the_delete_generator_midway_releases_the_lock_and_rebuilds(self):
        self.fill()
        r = self.recorder
        steps = r.delete_recordings()
        next(steps)
        steps.close()
        self.assertFalse(r.deleting)
        self.assertEqual(len(r.files), 2)
        self.assertEqual(len(self.segment_names()), 2)
        self.assertEqual(r.status()['stored_bytes'],
                         sum(os.stat(self.folder.name + '/' + name).st_size for name in self.segment_names()))

    def test_boot_after_an_interrupted_delete_finds_the_rest_and_does_not_resume(self):
        self.fill()
        steps = self.recorder.delete_recordings()
        next(steps)
        # Power loss: neither close() nor the final phase runs.
        booted = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        booted.initialize()
        self.assertEqual(booted.status()['segments'], 2)
        self.assertFalse(booted.enabled)

    def test_delete_without_segments_is_allowed_and_frees_nothing(self):
        r = self.recorder
        self.assertEqual(list(r.delete_recordings()), [])
        self.assertEqual(self.saved_state(), {'enabled': False, 'session': None})
        self.assertIsNone(r.error)
        self.assertFalse(r.deleting)

    def test_pending_records_of_a_failed_stop_are_discarded(self):
        r = self.recorder
        r.start()
        r.event('marker')
        with mock.patch.object(r, '_space', side_effect=OSError('storage_reserve')):
            r.stop()
        self.assertGreater(r.status()['pending_records'], 0)
        steps = r.delete_recordings()
        next(steps)
        self.assertEqual((r.events, r.nmea, r.rtcm_queue), ([], [], []))
        names, flushes = self.segment_names(), r.flush_count
        r.flush()
        self.assertEqual(self.segment_names(), names)
        self.assertEqual(r.flush_count, flushes)
        list(steps)
        self.assertEqual(r.status()['segments'], 0)
        self.assertEqual(r.status()['pending_records'], 0)

    def test_paused_worker_writes_no_segment_during_delete(self):
        r = self.recorder
        r.start()
        for i in range(6):
            r.event('test', {'padding': 'a' * 800, 'number': i})
            r.flush()
        self.assertGreater(len(r.files), 1)
        for i in range(3):
            r.event('test', {'padding': 'a' * 800, 'number': i})
        r.observe_rtcm(msm())
        paused = {}

        def on_sleep(ms, clock):
            # The worker yields after feeding the RTCM chunk: stop and delete now.
            if ms != 0 or paused:
                return
            r.stop()
            r.events.extend(r.stamp('test', {'padding': 'a' * 800, 'number': n}) for n in range(3))
            steps = r.delete_recordings()
            next(steps)
            self.assertEqual(r.events, [])
            # A batch that slipped past the drop must not reach flash either.
            r.events.extend(r.stamp('test', {'padding': 'a' * 800, 'number': n}) for n in range(3))
            paused.update(at=clock[0], steps=steps, names=self.segment_names())
            clock[0] += FLUSH_INTERVAL_MS + 1000    # the flush is due on resumption

        log = self.drive_run(FLUSH_INTERVAL_MS + 2000, on_sleep=on_sleep)
        self.assertIn('steps', paused)
        self.assertEqual([entry for entry in log if entry[0] == 'open' and entry[1] > paused['at']], [])
        # run() itself re-checks after the yield: no slice flush is even attempted.
        self.assertEqual([entry for entry in log if entry[0] == 'flush' and entry[2] == FLUSH_SLICE_BYTES
                          and entry[1] > paused['at']], [])
        self.assertEqual(self.segment_names(), paused['names'])
        list(paused['steps'])
        self.assertEqual(r.status()['segments'], 0)

    def test_shutdown_flush_during_delete_writes_nothing(self):
        self.fill()
        r = self.recorder
        steps = r.delete_recordings()
        next(steps)
        names = self.segment_names()
        r.events.extend(r.stamp('test', {'number': n}) for n in range(3))
        log = self.drive_run(0)
        self.assertEqual([entry[0] for entry in log], ['flush'])
        self.assertEqual([entry for entry in log if entry[0] == 'open'], [])
        self.assertEqual(self.segment_names(), names)
        list(steps)
        self.assertEqual(r.status()['segments'], 0)


class DeleteRecordingsHttpTests(DeleteRecordingsFixture, unittest.TestCase):
    URL = '/api/field-diagnostics'

    def call(self, path='/api/field-diagnostics', method='POST', body=b'{"action":"delete"}', sleep=None):
        writer, sleeps = FakeWriter(), []

        async def fake_sleep(ms):
            sleeps.append((ms, len(self.segment_names())))
            if sleep: await sleep(len(sleeps))
        with mock.patch.object(web, 'field_recorder', self.recorder), \
                mock.patch.object(web, '_admin_allowed', return_value=True), \
                mock.patch.object(web, '_refresh_flash_sample', new=mock.AsyncMock()) as refresh, \
                mock.patch.object(web.tracker, 'invalidate_storage_sample') as invalidate, \
                mock.patch.object(web.asyncio, 'sleep_ms', fake_sleep):
            try:
                asyncio.run(web._handle_field_diagnostics(writer, path, method, body, False, {}))
            finally:
                self.refresh, self.invalidate = refresh, invalidate
        head, _, payload = bytes(writer.buf).partition(b'\r\n\r\n')
        return head, payload, sleeps

    def assert_busy(self, head, payload):
        self.assertIn(b'409 Conflict', head)
        self.assertEqual(json.loads(payload), {'error': 'diagnostics_busy', 'message': web._FIELD_BUSY})

    def test_http_delete_answers_status_with_freed_bytes_and_refreshes_flash(self):
        self.fill()
        before = self.recorder.status()['stored_bytes']
        head, payload, sleeps = self.call()
        self.assertIn(b'200 OK', head)
        answer = json.loads(payload)
        self.assertEqual(answer['freed_bytes'], before)
        self.assertEqual(answer['segments'], 0)
        self.assertEqual(answer['stored_bytes'], 0)
        self.assertIs(answer['enabled'], False)
        self.assertIsInstance(answer['delete_ms'], int)
        self.assertIn('loop_lag_max_ms', answer)
        # One pause after every removal, none added before the answer.
        self.assertEqual(sleeps, [(DELETE_PAUSE_MS, 2), (DELETE_PAUSE_MS, 1), (DELETE_PAUSE_MS, 0)])
        self.assertEqual(self.invalidate.call_count, 1)
        self.assertEqual(self.refresh.await_count, 1)
        head, payload, _ = self.call(method='GET', body=b'')
        self.assertIn(b'200 OK', head)
        answer = json.loads(payload)
        self.assertNotIn('freed_bytes', answer)
        self.assertNotIn('delete_ms', answer)
        head, payload, _ = self.call(path=self.URL + '/export', method='GET', body=b'')
        self.assertIn(b'200 OK', head)
        self.assertEqual(payload, b'')

    def test_http_delete_measures_an_isolated_lag_window(self):
        self.fill()
        with mock.patch.object(state.app, '_loop_lag_window_max_ms', 900), \
                mock.patch.object(state.app, 'take_loop_lag_window_max', side_effect=[900, 7]) as take:
            head, payload, _ = self.call()
        self.assertIn(b'200 OK', head)
        self.assertEqual(json.loads(payload)['loop_lag_max_ms'], 7)
        self.assertEqual(take.call_count, 2)
        # A refused deletion leaves the window of a running recording alone.
        self.recorder.start()
        with mock.patch.object(state.app, '_loop_lag_window_max_ms', 42):
            head, payload, _ = self.call()
            self.assert_busy(head, payload)
            self.assertEqual(state.app._loop_lag_window_max_ms, 42)
        self.recorder.stop()

    def test_http_delete_is_refused_while_recording_or_exporting(self):
        self.fill()
        self.recorder.start()
        head, payload, _ = self.call()
        self.assert_busy(head, payload)
        self.assertEqual(len(self.segment_names()), 3)
        self.assertEqual(self.invalidate.call_count, 0)
        self.assertEqual(self.refresh.await_count, 0)
        self.recorder.stop()
        self.recorder.export_readers = 1
        try:
            head, payload, _ = self.call()
        finally:
            self.recorder.export_readers = 0
        self.assert_busy(head, payload)
        self.assertEqual(len(self.segment_names()), 3)
        self.assertEqual(self.invalidate.call_count, 0)
        self.assertEqual(self.refresh.await_count, 0)

    def test_export_start_stop_mark_and_delete_are_busy_while_deleting(self):
        self.fill()
        answers = []

        async def meanwhile(count):
            if count != 1:
                return
            for path, method, body in ((self.URL + '/export', 'GET', b''),
                                       (self.URL, 'POST', b'{"action":"start"}'),
                                       (self.URL, 'POST', b'{"action":"stop"}'),
                                       (self.URL, 'POST', b'{"action":"mark","label":"marker"}'),
                                       (self.URL, 'POST', b'{"action":"delete"}'),
                                       (self.URL, 'GET', b'')):
                writer = FakeWriter()
                await web._handle_field_diagnostics(writer, path, method, body, False, {})
                answers.append(bytes(writer.buf).partition(b'\r\n\r\n'))

        head, payload, sleeps = self.call(sleep=meanwhile)
        self.assertEqual(len(answers), 6)
        for busy_head, _, busy_payload in answers[:5]:
            self.assert_busy(busy_head, busy_payload)
        self.assertIn(b'200 OK', answers[5][0])
        self.assertEqual(json.loads(answers[5][2])['segments'], 2)
        self.assertIn(b'200 OK', head)
        self.assertEqual(len(sleeps), 3)
        self.assertIs(json.loads(payload)['enabled'], False)
        self.assertFalse(self.recorder.enabled)
        self.assertFalse(self.recorder.deleting)
        self.assertEqual(self.segment_names(), [])

    def test_http_delete_reports_partial_failure_with_status(self):
        self.fill()
        before = self.recorder.status()['stored_bytes']
        first_path, size_first = self.recorder.files[0][1], self.recorder.files[0][2]
        with mock.patch.object(field_diagnostics.os, 'remove', self.failing_remove(first_path)):
            head, payload, sleeps = self.call()
        self.assertIn(b'503 Service Unavailable', head)
        body = json.loads(payload)
        self.assertEqual(body['error'], 'diagnostics_storage_error')
        self.assertEqual(body['message'], 'Some field diagnostics recordings could not be deleted.')
        self.assertEqual(body['status']['segments'], 1)
        self.assertEqual(body['status']['error'], 'delete_failed')
        self.assertEqual(body['freed_bytes'], before - size_first)
        self.assertIn('delete_ms', body)
        self.assertIn('loop_lag_max_ms', body)
        self.assertEqual(len(sleeps), 3)
        self.assertEqual(self.invalidate.call_count, 1)
        self.assertEqual(self.refresh.await_count, 1)
        self.assertFalse(self.recorder.deleting)

    def test_http_delete_maps_a_memory_error_to_a_storage_error(self):
        self.fill()
        with mock.patch.object(field_diagnostics.os, 'remove', side_effect=MemoryError()):
            head, payload, sleeps = self.call()
        self.assertIn(b'503 Service Unavailable', head)
        body = json.loads(payload)
        self.assertEqual(body['error'], 'diagnostics_storage_error')
        self.assertEqual((body['status']['segments'], body['status']['error']), (3, 'delete_failed'))
        self.assertEqual((body['freed_bytes'], body['loop_lag_max_ms']), (0, None))
        self.assertEqual(sleeps, [])
        self.assertEqual(self.invalidate.call_count, 0)
        self.assertEqual(self.refresh.await_count, 0)
        self.assertFalse(self.recorder.deleting)

    def test_http_delete_cancelled_midway_releases_the_lock_and_invalidates_the_storage_cache(self):
        self.fill()

        async def cancel(count):
            raise asyncio.CancelledError()

        with self.assertRaises(asyncio.CancelledError):
            self.call(sleep=cancel)
        self.assertFalse(self.recorder.deleting)
        self.assertEqual(len(self.recorder.files), 2)
        self.assertEqual(len(self.segment_names()), 2)
        self.assertEqual(self.invalidate.call_count, 1)
        self.assertEqual(self.refresh.await_count, 0)
        head, _, _ = self.call(body=b'{"action":"start"}')
        self.assertIn(b'200 OK', head)
        self.recorder.stop()

    def test_http_delete_of_an_empty_segment_still_invalidates_the_storage_cache(self):
        with open(self.prefix + '-00000001.jsonl', 'w'):
            pass
        self.recorder = FieldRecorder(self.prefix, segment_bytes=4096, max_segments=3)
        head, payload, _ = self.call()
        self.assertIn(b'200 OK', head)
        answer = json.loads(payload)
        self.assertEqual((answer['freed_bytes'], answer['segments']), (0, 0))
        self.assertEqual(self.invalidate.call_count, 1)
        self.assertEqual(self.refresh.await_count, 1)
        # Without any segment nothing is freed, so nothing is measured again.
        self.use_fresh_folder()
        head, payload, sleeps = self.call()
        self.assertIn(b'200 OK', head)
        answer = json.loads(payload)
        self.assertEqual(answer['freed_bytes'], 0)
        self.assertIsNone(answer['loop_lag_max_ms'])
        self.assertEqual(sleeps, [])
        self.assertEqual(self.invalidate.call_count, 0)
        self.assertEqual(self.refresh.await_count, 0)

    def test_http_delete_requires_an_admin_session(self):
        self.fill()
        writer = FakeWriter()
        with mock.patch.object(web, 'field_recorder', self.recorder), \
                mock.patch.object(web, '_admin_allowed', return_value=False):
            asyncio.run(web._handle_field_diagnostics(writer, self.URL, 'POST', b'{"action":"delete"}', False, {}))
        self.assertIn(b'401 Unauthorized', writer.buf)
        self.assertEqual(len(self.segment_names()), 3)


def capture_data(number=0, **changes):
    """A capture_attempt payload of about 0.6 KB, as the web layer builds it (#128)."""
    data = {"action": "add_asset", "result": "timeout", "method": "fixed", "n": 5,
            "wait_sec": 60, "request_id": "r%014d" % number, "phase": "waiting_fix",
            "limit_sec": 60, "collected": 0, "rejected": 12, "waited_ms": 60012,
            "measure_ms": 60012, "prepare_ms": None, "storage_ms": None, "run_ms": 60030,
            "reasons": ["too_few_satellites"], "fix_quality": 5, "fix_age_ms": 412,
            "correction_age_sec": 7.0, "gst_h": 0.084, "gate_open": False,
            "line": "recording"}
    data.update(changes)
    return data


class CaptureEventRing(RunDriverMixin, DeleteRecordingsFixture, unittest.TestCase):
    """capture_attempt records have their own bounded room in the recorder (#128 T3, D38)."""

    def records(self, recorder=None):
        result = []
        for item in (recorder or self.recorder).files:
            with open(item[1]) as handle:
                for line in handle:
                    try: result.append(json.loads(line))
                    except ValueError: pass
        return result

    def written(self, kinds=('marker', 'capture_attempt', 'line_paused')):
        return [(r['kind'], r['data'].get('label', r['data'].get('request_id')))
                for r in self.records() if r['kind'] in kinds]

    def capture(self, number, **changes):
        self.recorder.event('capture_attempt', capture_data(number, **changes))

    def test_capture_events_survive_a_full_event_queue(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536)
        self.recorder.start()
        for i in range(field_diagnostics.MAX_EVENTS):
            self.recorder.event('marker', {'label': 'm%d' % i})
        dropped = self.recorder.dropped_events
        self.capture(1)
        self.assertEqual(self.recorder.dropped_events, dropped)
        self.assertEqual(len(self.recorder.capture_events), 1)
        self.assertEqual(self.recorder.status()['pending_records'],
                         field_diagnostics.MAX_EVENTS + 1)
        self.recorder.flush()
        self.assertEqual(self.written()[-1], ('capture_attempt', 'r00000000000001'))
        self.assertEqual(self.recorder.capture_events, [])

    def test_ring_overflow_drops_the_oldest_capture_and_counts_it(self):
        self.recorder.start()
        for number in range(1, field_diagnostics.CAPTURE_EVENT_SLOTS + 2):
            self.capture(number)
        self.assertEqual(field_diagnostics.CAPTURE_EVENT_SLOTS, 8)
        self.assertEqual(self.recorder.dropped_capture_events, 1)
        self.assertEqual([record['data']['request_id'] for _after, record in
                          self.recorder.capture_events],
                         ['r%014d' % number for number in range(2, 10)])
        self.assertEqual(self.recorder.status()['dropped_capture_events'], 1)

    def test_a_failed_enqueue_keeps_the_full_ring(self):
        class RefusingList(list):
            def append(self, item):
                raise MemoryError()

        self.recorder.start()
        for number in range(1, field_diagnostics.CAPTURE_EVENT_SLOTS + 1):
            self.capture(number)
        before = [record['data']['request_id'] for _after, record in self.recorder.capture_events]
        with mock.patch.object(self.recorder, 'stamp', side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                self.capture(9)
        self.recorder.capture_events = RefusingList(self.recorder.capture_events)
        with self.assertRaises(MemoryError):
            self.capture(10)
        self.assertEqual([record['data']['request_id'] for _after, record in
                          self.recorder.capture_events], before)
        self.assertEqual(self.recorder.dropped_capture_events, 0)

    def test_flush_keeps_enqueue_order_across_both_lists(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536)
        self.recorder.start()
        with mock.patch.object(time, 'ticks_ms', return_value=time.ticks_ms()):
            self.recorder.event('marker', {'label': 'a'})
            self.capture(1)
            self.recorder.event('line_paused', {'label': 'paused'})
            self.capture(2)
            self.capture(3)
            self.recorder.event('marker', {'label': 'b'})
            ups = {record['up_ms'] for record in self.recorder.events}
            ups |= {record['up_ms'] for _after, record in self.recorder.capture_events}
            self.assertEqual(len(ups), 1)
            self.recorder.flush()
        self.assertEqual(self.written(), [
            ('marker', 'a'), ('capture_attempt', 'r00000000000001'), ('line_paused', 'paused'),
            ('capture_attempt', 'r00000000000002'), ('capture_attempt', 'r00000000000003'),
            ('marker', 'b')])

    def test_sliced_flush_keeps_the_first_record_rule_and_the_slice_bound(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536)
        self.recorder.start()
        self.recorder.event('marker', {'label': 'big', 'padding': 'a' * 10000})
        self.capture(1)
        self.recorder.flush(FLUSH_SLICE_BYTES)
        self.assertIsNone(self.recorder.error)
        self.assertEqual(self.written(), [('marker', 'big')])
        self.assertEqual(len(self.recorder.capture_events), 1)
        for i in range(3):
            self.recorder.event('marker', {'label': 'm%d' % i, 'padding': 'a' * 1400})
        self.recorder.flush(FLUSH_SLICE_BYTES)
        # The capture first (enqueued first), then two 1.5 KB markers within 4 KB.
        self.assertEqual(self.written()[1:], [('capture_attempt', 'r00000000000001'),
                                              ('marker', 'm0'), ('marker', 'm1')])
        self.assertEqual([record['data']['label'] for record in self.recorder.events], ['m2'])
        self.assertEqual(self.recorder.capture_events, [])

    def test_record_too_large_rule_is_unchanged(self):
        self.recorder.start()                     # 4096-byte segments: 2048-byte limit
        self.capture(1)
        self.recorder.event('marker', {'label': 'huge', 'padding': 'a' * 3000})
        self.recorder.flush()
        self.assertEqual(self.recorder.error, 'write_failed')
        self.assertEqual(len(self.recorder.capture_events), 1)
        self.assertEqual(len(self.recorder.events), 1)
        self.assertNotIn(('capture_attempt', 'r00000000000001'), self.written())

    def test_worker_keeps_draining_captures_after_the_ordinary_queue_is_empty(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536)
        self.recorder.start()
        self.recorder.event('marker', {'label': 'first', 'padding': 'a' * 2800})
        for number in range(1, 4):
            self.capture(number)
        pending = []

        def on_sleep(_ms, clock):
            pending.append((clock[0], len(self.recorder.events),
                            len(self.recorder.capture_events)))

        with mock.patch.object(self.recorder, 'sample'):
            log = self.drive_run(FLUSH_INTERVAL_MS + 1000, on_sleep=on_sleep)
        sliced = [entry for entry in log if entry[0] == 'flush' and entry[2] == FLUSH_SLICE_BYTES]
        self.assertGreaterEqual(len(sliced), 2)
        self.assertEqual(sliced[1][3], [])          # the ordinary queue was already empty
        drained = [when for when, ordinary, captures in pending if not ordinary and not captures]
        self.assertTrue(drained)
        self.assertLess(drained[0], FLUSH_INTERVAL_MS + 1000)
        self.assertEqual([kind for kind, _label in self.written()],
                         ['marker'] + ['capture_attempt'] * 3)

    def test_failed_write_keeps_captures_queued_and_counted(self):
        self.recorder.start()
        self.capture(1)
        self.recorder.event('marker', {'label': 'm'})
        with mock.patch.object(self.recorder, '_space', side_effect=OSError('storage_reserve')):
            self.recorder.flush()
        self.assertEqual(self.recorder.error, 'storage_reserve')
        self.assertEqual(len(self.recorder.capture_events), 1)
        self.assertEqual(self.recorder.status()['pending_records'], 2)
        self.recorder.flush()
        self.assertEqual(self.written(), [('capture_attempt', 'r00000000000001'), ('marker', 'm')])

    def test_stop_flushes_the_ring(self):
        self.recorder.start()
        self.capture(1)
        self.recorder.stop()
        self.assertEqual(self.recorder.capture_events, [])
        self.assertIn(('capture_attempt', 'r00000000000001'), self.written())

    def test_start_discards_nothing_like_the_ordinary_queue(self):
        self.recorder.start()
        session = self.recorder.session
        self.capture(1)
        with mock.patch.object(self.recorder, '_space', side_effect=OSError('storage_reserve')):
            self.recorder.stop()
        self.assertEqual(len(self.recorder.capture_events), 1)
        self.recorder.start()
        captured = [r for r in self.records() if r['kind'] == 'capture_attempt']
        self.assertEqual([r['session'] for r in captured], [session])
        self.assertEqual(self.recorder.capture_events, [])

    def test_delete_drops_pending_capture_events(self):
        self.fill()
        self.recorder.start()
        self.capture(1)
        self.recorder.dropped_capture_events = 3
        with mock.patch.object(self.recorder, '_space', side_effect=OSError('storage_reserve')):
            self.recorder.stop()
        self.assertEqual(len(self.recorder.capture_events), 1)
        list(self.recorder.delete_recordings())
        self.assertEqual(self.recorder.capture_events, [])
        self.assertEqual(self.recorder.status()['pending_records'], 0)
        self.assertEqual(self.recorder.status()['dropped_capture_events'], 0)
        self.assertEqual(self.segment_names(), [])

    def test_rotation_writes_capture_events_like_any_record(self):
        self.recorder.start()                       # 4096-byte segments, ring of 3
        for number in range(1, 41):
            self.capture(number)
            self.recorder.flush()
        self.assertGreater(self.recorder.rotations, 0)
        self.assertLessEqual(len(self.recorder.files), 3)
        self.assertEqual(self.written()[-1], ('capture_attempt', 'r00000000000040'))
        self.assertIsNone(self.recorder.error)

    def test_disabled_recorder_queues_no_capture_event(self):
        self.capture(1)
        self.assertEqual(self.recorder.capture_events, [])
        self.assertEqual(self.recorder.dropped_capture_events, 0)
        self.assertEqual(os.listdir(self.folder.name), [])

    def test_status_and_sample_runtime_report_dropped_capture_events(self):
        self.recorder = FieldRecorder(self.prefix, segment_bytes=65536, max_segments=3)
        self.recorder.start()
        self.assertEqual(self.recorder.status()['dropped_capture_events'], 0)
        for number in range(1, 11):
            self.capture(number)
        status = self.recorder.status()
        self.assertEqual(status['dropped_capture_events'], 2)
        self.assertEqual(status['pending_records'], 8)
        with mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.sample()
        self.recorder.flush()
        runtime = [r['data']['runtime'] for r in self.records() if r['kind'] == 'sample']
        self.assertEqual([block['dropped_capture_events'] for block in runtime], [2])

    def test_capture_attempt_worst_case_record_fits_1024_bytes(self):
        from events import REJECTION_REASONS
        self.recorder.start()
        worst = capture_data(
            action="add_vertex", result="unavailable", method="quality", n=30, wait_sec=120,
            request_id="R" * 32, phase="checking_spread", limit_sec=120, collected=30,
            rejected=2 ** 30, waited_ms=2 ** 30, measure_ms=2 ** 30, prepare_ms=2 ** 30,
            storage_ms=2 ** 30, run_ms=2 ** 30, reasons=list(REJECTION_REASONS),
            fix_quality=5, fix_age_ms=2 ** 30, correction_age_sec=-123456.7,
            gst_h=-12345.678, gate_open=False, line="recording")
        self.assertEqual(len(worst["reasons"]), 13)
        self.recorder.event('capture_attempt', worst)
        record = self.recorder.capture_events[0][1]
        self.assertLessEqual(len(json.dumps(record).encode()), 1024)
        typical = self.recorder.stamp('capture_attempt', capture_data(0))
        self.assertLess(len(json.dumps(typical).encode()), 700)


if __name__ == '__main__': unittest.main()
