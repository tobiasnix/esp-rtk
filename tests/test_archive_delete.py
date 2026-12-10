# SPDX-License-Identifier: AGPL-3.0-only
"""Deleting archives and publishing the archive index (#91)."""
from host_fakes import temporary_directory
import builtins
import io
import os
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401  (MicroPython shims)
import tracking
import tracking.archive as archive_module
from tracking import Tracker
from fakes import FIX

_real_open = builtins.open
_real_remove = os.remove
_real_rename = os.rename


class ArchiveDeleteTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, 'survey')
        self.tracker = self.open_tracker()
        logger = mock.patch.object(archive_module, 'log', create=True)
        self.log = logger.start()
        self.addCleanup(logger.stop)

    # --- helpers ---------------------------------------------------------

    def open_tracker(self):
        tracker = Tracker(self.path)
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        return tracker

    def restart(self):
        self.tracker._sync_journal(True)
        self.tracker.point_store.close()
        self.tracker = self.open_tracker()
        return self.tracker

    def fresh(self):
        """A new survey in its own folder with two archives; returns (A, B)."""
        self.path = os.path.join(temporary_directory(self, dir=self.folder.name), 'survey')
        self.tracker = self.open_tracker()
        return self.archive('A')[1], self.archive('B')[1]

    def project(self, name, count=4):
        project = self.tracker.create_project(name)
        self.tracker.start_line('Route', .2)
        for index in range(count):
            self.tracker.add_vertex(dict(FIX, lon=8 + index * .00002,
                                         lon_e8=800000000 + index * 2000))
        self.tracker.set_line_state('finish')
        return project['id']

    def archive(self, name):
        project_id = self.project(name)
        return project_id, self.tracker.archive_project(project_id)['id']

    def ids(self):
        return [item['id'] for item in self.tracker.archives]

    def status_ids(self):
        return [item['id'] for item in self.tracker.status()['archives']]

    def file(self, archive_id):
        return os.path.join(self.tracker.archive_dir, archive_id + '.ndjson')

    @property
    def index(self):
        return self.tracker.archive_index_path

    def read(self, path):
        with _real_open(path, 'rb') as source:
            return source.read()

    def write(self, path, data):
        with _real_open(path, 'wb') as target:
            target.write(data)

    def patch_open(self, fake):
        """Route open() of tracking.archive through fake(path, mode)."""
        def call(path, mode='r', *args, **kwargs):
            answer = fake(str(path), mode)
            if answer is not None:
                return answer
            return _real_open(path, mode, *args, **kwargs)
        return mock.patch.object(archive_module, 'open', call, create=True)

    def patch_os(self, name, fake):
        """os.<name> through fake(real, *args) for paths of the archive index only."""
        real = getattr(os, name)
        index = self.index

        def call(*args, **kwargs):
            if str(args[0]).startswith(index):
                return fake(real, *args, **kwargs)
            return real(*args, **kwargs)
        return mock.patch.object(os, name, call)

    # --- deletion --------------------------------------------------------

    def test_delete_archive_removes_file_and_index_entry(self):
        pid_a, first = self.archive('A')
        _pid_b, second = self.archive('B')
        size = os.stat(self.file(first))[6]
        self.assertGreater(size, 0)
        self.tracker.status()
        result = self.tracker.delete_archive(first)
        self.assertEqual(result, {'archive_id': first, 'project_id': pid_a,
                                  'freed_bytes': size})
        self.assertFalse(os.path.exists(self.file(first)))
        self.assertEqual(self.ids(), [second])
        status = self.tracker.status()
        self.assertEqual([item['id'] for item in status['archives']], [second])
        self.assertEqual(status['capacity']['archived_projects'], 1)
        self.restart()
        self.assertEqual(self.ids(), [second])
        self.assertIs(self.tracker.verify_archive(second)['valid'], True)

    def test_unknown_archive_raises_archive_not_found(self):
        self.archive('A')
        before = self.read(self.index)
        self.assertTrue(issubclass(tracking.ArchiveNotFound, ValueError))
        for call in (self.tracker.delete_archive, self.tracker.verify_archive,
                     self.tracker.reactivate_archive):
            with self.subTest(call.__name__):
                with self.assertRaises(tracking.ArchiveNotFound) as caught:
                    call('archive-x')
                self.assertEqual(str(caught.exception), 'Archive not found.')
        self.assertEqual(self.read(self.index), before)

    def test_a_missing_file_is_no_error_and_verify_names_it(self):
        _pid, first = self.archive('A')
        os.remove(self.file(first))
        self.assertEqual(self.tracker.verify_archive(first),
                         {'valid': False, 'error': 'archive_missing'})
        self.assertEqual(self.tracker.delete_archive(first)['freed_bytes'], 0)
        self.assertEqual(self.ids(), [])
        self.restart()
        self.assertEqual(self.ids(), [])

    def test_a_remove_error_changes_nothing(self):
        _pid, first = self.archive('A')
        path, data, before = self.file(first), self.read(self.file(first)), self.read(self.index)
        listed = list(self.tracker.archives)

        def remove(target):
            if target == path:
                raise OSError(5, 'io')
            return _real_remove(target)

        with mock.patch.object(os, 'remove', remove):
            with self.assertRaises(OSError):
                self.tracker.delete_archive(first)
        self.assertEqual(self.read(path), data)
        self.assertEqual(self.tracker.archives, listed)
        self.assertEqual(self.read(self.index), before)

    # --- publishing the index ---------------------------------------------

    def broken_reads(self, state):
        """open(index.json, "r") raises OSError(5) while state["broken"]."""
        index = self.index

        def fake(path, mode):
            if path == index and 'r' in mode and state['broken']:
                raise OSError(5, 'io')
        return self.patch_open(fake)

    def assert_lists(self, expected, missing=()):
        """RAM, status() and the next start list expected; missing files verify so."""
        self.assertEqual(self.ids(), expected)
        self.assertEqual(self.status_ids(), expected)
        self.restart()
        self.assertEqual(self.ids(), expected)
        for archive_id in missing:
            self.assertEqual(self.tracker.verify_archive(archive_id)['error'],
                             'archive_missing')

    def assert_unverified(self, first, second, error):
        self.assertIsInstance(error, tracking.ArchiveIndexUnavailable)
        self.assertEqual(self.ids(), [first, second])
        self.assertIs(self.tracker.archives_unverified, True)
        self.assertEqual(self.status_ids(), [first, second])

    def test_index_publication_failures_agree_in_ram_api_and_restart(self):
        def open_fails(path, mode):
            if path.endswith('index.json.tmp') and 'w' in mode:
                raise OSError(28, 'no space')

        class FailingWrite(io.StringIO):
            def write(self, data):
                raise OSError(28, 'no space')

        def write_fails(path, mode):
            if path.endswith('index.json.tmp') and 'w' in mode:
                _real_open(path, 'w').close()
                return FailingWrite()

        def check_fails(path, mode):
            if path.endswith('index.json.tmp') and 'r' in mode:
                return io.StringIO('{"archives": []}')

        def check_reads(text):
            """The read-back of the .tmp gives text: no JSON, or no object."""
            def fake(path, mode):
                if path.endswith('index.json.tmp') and 'r' in mode:
                    return io.StringIO(text)
            return fake

        def remove_fails(real, path):
            raise OSError(5, 'io')

        def removes_then_fails(real, path):
            real(path)
            raise OSError(5, 'io')

        def first_rename_fails():
            """The predecessor move fails; publication must retain the old list."""
            renames = []

            def rename(real, source, target):
                renames.append(source)
                if len(renames) == 1:
                    raise OSError(5, 'io')
                return real(source, target)
            return rename

        def renames_then_fails(real, source, target):
            real(source, target)
            raise OSError(5, 'io')

        # (patches, outcome): "kept" raises an OSError and keeps A everywhere;
        # "gone" succeeds and lists only B.
        cases = {
            'p1 open': (lambda: self.patch_open(open_fails), 'kept'),
            'p1 write': (lambda: self.patch_open(write_fails), 'kept'),
            'p2 check': (lambda: self.patch_open(check_fails), 'kept'),
            'p2 check no JSON': (lambda: self.patch_open(check_reads('{"kind')), 'kept'),
            'p2 check no object': (lambda: self.patch_open(check_reads('[]')), 'kept'),
            'p3 remove': (lambda: self.patch_os('remove', remove_fails), 'kept'),
            'p4 remove then fail': (lambda: self.patch_os('remove', removes_then_fails),
                                    'gone'),
            'p5 rename': (lambda: self.patch_os('rename', first_rename_fails()), 'kept'),
            'p6 rename then fail': (lambda: self.patch_os('rename', renames_then_fails),
                                    'gone'),
        }
        for label, (patch, outcome) in cases.items():
            with self.subTest(label):
                first, second = self.fresh()
                before = self.read(self.index)
                with patch():
                    if outcome == 'kept':
                        with self.assertRaises(OSError):
                            self.tracker.delete_archive(first)
                    else:
                        result = self.tracker.delete_archive(first)
                if outcome == 'kept':
                    self.assertFalse(os.path.exists(self.file(first)))
                    if not label.startswith('p3'):
                        self.assertEqual(self.read(self.index), before)
                    self.assert_lists([first, second], missing=[first])
                else:
                    self.assertEqual(result['archive_id'], first)
                    self.assert_lists([second])
                    self.assertFalse(os.path.exists(self.index + '.tmp'))
                self.assertIs(self.tracker.archives_unverified, False)
        self.unverified_cases()

    def prime_low_storage_sample(self):
        """A cached flash sample with almost nothing free (as before a delete)."""
        with mock.patch.object(os, 'statvfs', return_value=(4096, 4096, 1000, 0, 0, 0, 0, 0, 0, 0)):
            self.assertFalse(self.tracker.storage_capacity(force=True)['writable'])
        self.assertIsNotNone(self.tracker._storage_sample)

    def assert_sample_measured_again(self):
        self.assertIsNone(self.tracker._storage_sample)
        self.assertTrue(self.tracker.storage_capacity()['writable'])

    def test_a_failed_publication_after_the_removal_drops_the_flash_sample(self):
        """The file's bytes are free once it is removed, however the index ends."""
        class Cancelled(BaseException):
            pass

        def open_fails(path, mode):
            if path.endswith('index.json.tmp') and 'w' in mode:
                raise OSError(5, 'io')

        def uncertain(tracker):
            return mock.patch.multiple(
                tracker, _load_archives=lambda: False,
                _write_archive_index=mock.Mock(
                    side_effect=archive_module.ArchiveIndexUncertain('unclear')))

        cases = {
            'index write raises EIO': (lambda: self.patch_open(open_fails), OSError),
            'unclear publication, index unreadable': (lambda: uncertain(self.tracker),
                                                      tracking.ArchiveIndexUnavailable),
            'cancelled while publishing': (
                lambda: mock.patch.object(self.tracker, '_write_archive_index',
                                          side_effect=Cancelled()), Cancelled),
        }
        for label, (patch, error) in cases.items():
            with self.subTest(label):
                first, _second = self.fresh()
                self.prime_low_storage_sample()
                with patch():
                    with self.assertRaises(error):
                        self.tracker.delete_archive(first)
                self.assertFalse(os.path.exists(self.file(first)))
                self.assert_sample_measured_again()

    def test_a_refused_removal_and_a_published_deletion_keep_the_flash_sample(self):
        first, second = self.fresh()
        self.prime_low_storage_sample()
        sample = self.tracker._storage_sample

        def remove(target):
            raise OSError(5, 'io')

        with mock.patch.object(os, 'remove', remove):
            with self.assertRaises(OSError):
                self.tracker.delete_archive(first)
        self.assertIs(self.tracker._storage_sample, sample)
        # The success path leaves the new measurement to the caller (web.py
        # measures again after the answer).
        self.tracker.delete_archive(first)
        self.assertIs(self.tracker._storage_sample, sample)

    def unverified_cases(self):
        """p7-p9: the reload after an unclear publication cannot read the index."""
        def remove_fails(real, path):
            raise OSError(5, 'io')

        def renames_then_fails(real, source, target):
            real(source, target)
            raise OSError(5, 'io')

        with self.subTest('p7 remove, reload unreadable'):
            self.unreadable_old_index(remove_fails)
        with self.subTest('p8 rename, reload of another kind'):
            self.promoted_index_of_another_kind()
        with self.subTest('p9 rename then fail, reload unreadable'):
            first, second = self.fresh()
            state = {'broken': True}
            with self.broken_reads(state), self.patch_os('rename', renames_then_fails):
                with self.assertRaises(tracking.ArchiveIndexUnavailable) as caught:
                    self.tracker.delete_archive(first)
            self.assert_unverified(first, second, caught.exception)
            self.assert_next_mutation_sees_only(first, second)
        with self.subTest('p10 remove, reload cannot stat the index'):
            self.unstatable_old_index()

    def unstatable_old_index(self):
        """p10: as p3 (the new .tmp lies beside the old index), and the reload
        cannot stat index.json: the .tmp must not be taken for the index."""
        first, second = self.fresh()
        before = self.read(self.index)
        state = {'broken': False}
        index = self.index

        def remove_fails(real, path):
            state['broken'] = True
            raise OSError(5, 'io')

        def stat(real, path, *args, **kwargs):
            if path == index and state['broken']:
                raise OSError(5, 'io')
            return real(path, *args, **kwargs)

        with self.patch_os('remove', remove_fails), self.patch_os('stat', stat):
            with self.assertRaises(tracking.ArchiveIndexUnavailable) as caught:
                self.tracker.delete_archive(first)
        self.assert_unverified(first, second, caught.exception)
        self.assertEqual(self.read(self.index), before)
        self.assertTrue(os.path.exists(self.index + '.tmp'))
        self.assert_lists([first, second], missing=[first])

    def unreadable_old_index(self, remove_fails):
        """p7: the old index stays, the reload cannot read it."""
        first, second = self.fresh()
        state = {'broken': True}
        with self.broken_reads(state), self.patch_os('remove', remove_fails):
            with self.assertRaises(tracking.ArchiveIndexUnavailable) as caught:
                self.tracker.delete_archive(first)
        self.assert_unverified(first, second, caught.exception)
        data = self.read(self.file(second))
        with self.broken_reads(state):
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.delete_archive(second)
        self.assertEqual(self.read(self.file(second)), data)
        self.assertIs(self.tracker.archives_unverified, True)
        state['broken'] = False
        result = self.tracker.delete_archive(second)
        self.assertEqual(result['archive_id'], second)
        self.assertIs(self.tracker.archives_unverified, False)
        self.assertFalse(os.path.exists(self.file(second)))
        self.assert_lists([first], missing=[first])

    def promoted_index_of_another_kind(self):
        """p8: a failed predecessor move keeps the target; an unreadable
        settlement blocks mutations until that old index can be read."""
        first, second = self.fresh()
        renames = []

        def once(real, source, target):
            renames.append(source)
            if len(renames) == 1:
                raise OSError(5, 'io')
            return real(source, target)

        def other_kind(path, mode):
            if path == self.index and 'r' in mode:
                return io.StringIO('{"kind": "x", "archives": []}')

        with self.patch_os('rename', once), self.patch_open(other_kind):
            with self.assertRaises(tracking.ArchiveIndexUnavailable) as caught:
                self.tracker.delete_archive(first)
        self.assertEqual(len(renames), 1)
        self.assert_unverified(first, second, caught.exception)
        # No unlink window and no blind retry: the first archive remains
        # indexed (its file was removed), and an explicit retry clears it.
        result = self.tracker.delete_archive(first)
        self.assertEqual(result['archive_id'], first)
        self.assert_lists([second])

    def assert_next_mutation_sees_only(self, first, second):
        """The index is readable again: the next mutation clears the flag and
        sees only B (A is unknown now)."""
        with self.assertRaises(tracking.ArchiveNotFound):
            self.tracker.delete_archive(first)
        self.assertIs(self.tracker.archives_unverified, False)
        self.assertEqual(self.ids(), [second])
        self.assertEqual(self.status_ids(), [second])
        self.restart()
        self.assertEqual(self.ids(), [second])

    def test_a_temporary_index_without_a_main_index_is_promoted(self):
        _pid, first = self.archive('A')
        _pid, second = self.archive('B')
        temporary = self.index + '.tmp'
        os.rename(self.index, temporary)
        self.restart()
        self.assertEqual(self.ids(), [first, second])
        self.assertTrue(os.path.exists(self.index))
        self.assertFalse(os.path.exists(temporary))

        def empty_then_fails(path, mode):
            if path == temporary and 'w' in mode:
                _real_open(path, 'w').close()
                raise OSError(28, 'no space')

        with self.patch_open(empty_then_fails):
            with self.assertRaises(OSError):
                self.tracker.delete_archive(first)
        self.restart()
        self.assertEqual(self.ids(), [first, second])
        # A .tmp of another kind without an index is no index and stays.
        os.remove(self.index)
        self.write(temporary, b'{"kind": "x"}')
        self.restart()
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.read(temporary), b'{"kind": "x"}')
        self.assertFalse(os.path.exists(self.index))
        # A .tmp beside a valid index is ignored.
        self.tracker.archives = [{'id': 'archive-y', 'project_id': 'project-y'}]
        self.tracker._write_archive_index()
        self.write(temporary, b'{"kind": "survey_archive_index", "archives": []}')
        self.restart()
        self.assertEqual(self.ids(), ['archive-y'])
        self.assertTrue(os.path.exists(temporary))

    def test_a_failed_promotion_refuses_index_writes(self):
        _pid, first = self.archive('A')
        _pid, second = self.archive('B')
        live = self.project('P')
        temporary = self.index + '.tmp'
        os.rename(self.index, temporary)
        data = self.read(temporary)

        def rename_fails(real, source, target):
            raise OSError(5, 'io')

        with self.patch_os('rename', rename_fails):
            self.restart()
            self.assertEqual(self.ids(), [first, second])
            self.assertEqual(self.log.call_args[0][0], 'WARN')
            files = sorted(os.listdir(self.tracker.archive_dir))
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.archive_project(live)
            self.assertEqual(sorted(os.listdir(self.tracker.archive_dir)), files)
            self.assertIn(live, [project['id'] for project in self.tracker.projects])
            self.assertEqual(self.read(temporary), data)
            archived = self.read(self.file(first))
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.delete_archive(first)
            self.assertEqual(self.read(self.file(first)), archived)
            self.assertEqual(self.read(temporary), data)
            self.assertFalse(os.path.exists(self.index))
        self.tracker.delete_archive(first)
        self.assertFalse(os.path.exists(temporary))
        self.restart()
        self.assertEqual(self.ids(), [second])

    def test_an_unreadable_index_at_start_up_leaves_the_archives_unverified(self):
        # Fix wave: an empty list from a failed read must not become the next index.
        _pid, first = self.archive('A')
        _pid, second = self.archive('B')
        live = self.project('P')
        before = self.read(self.index)
        state = {'broken': True}
        with self.broken_reads(state):
            self.log.reset_mock()
            self.restart()
            self.assertIs(self.tracker.archives_unverified, True)
            self.assertEqual(self.ids(), [])
            self.assertEqual(self.log.call_args_list, [mock.call(
                'WARN', 'TRACK', 'Archive index unreadable at start-up; archive actions '
                'answer 503 until it is read again.')])
            files = sorted(os.listdir(self.tracker.archive_dir))
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.archive_project(live)
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.delete_archive(first)
            self.assertEqual(sorted(os.listdir(self.tracker.archive_dir)), files)
            self.assertEqual(self.read(self.index), before)
            self.assertIn(live, [project['id'] for project in self.tracker.projects])
        state['broken'] = False
        self.log.reset_mock()
        third = self.tracker.archive_project(live)['id']
        self.assertIs(self.tracker.archives_unverified, False)
        self.assertIn(mock.call('INFO', 'TRACK', 'Archive index read again; archive actions '
                                'are available.'), self.log.call_args_list)
        self.assertEqual(self.ids(), [first, second, third])
        self.restart()
        self.assertEqual(self.ids(), [first, second, third])

    def test_a_re_read_from_the_tmp_logs_recovery_only_after_its_promotion(self):
        # Unverified at start-up, then the .tmp reads again but its promotion still
        # fails: 503 and no "available" line; it is logged once the promotion works.
        _pid, first = self.archive('A')
        _pid, second = self.archive('B')
        live = self.project('P')
        temporary = self.index + '.tmp'
        os.rename(self.index, temporary)
        state = {'broken': True}

        def unreadable(path, mode):
            if path == temporary and 'r' in mode and state['broken']:
                raise OSError(5, 'io')

        def rename_fails(real, source, target):
            raise OSError(5, 'io')

        available = mock.call('INFO', 'TRACK', 'Archive index read again; archive actions '
                              'are available.')
        with self.patch_os('rename', rename_fails):
            with self.patch_open(unreadable):
                self.restart()
            self.assertIs(self.tracker.archives_unverified, True)
            state['broken'] = False
            self.log.reset_mock()
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.archive_project(live)
            self.assertNotIn(available, self.log.call_args_list)
            self.assertIs(self.tracker.archives_unverified, True)
            self.assertFalse(os.path.exists(self.index))
        self.log.reset_mock()
        third = self.tracker.archive_project(live)['id']
        self.assertIn(available, self.log.call_args_list)
        self.assertEqual(self.ids(), [first, second, third])

    def test_a_start_without_an_index_is_verified_unless_the_tmp_cannot_be_read(self):
        # No index and no .tmp, or a .tmp that is no index (a cut while the first index
        # was written): no archives, verified. A .tmp that cannot be read stays unclear.
        temporary = self.index + '.tmp'
        self.assertIs(self.tracker.archives_unverified, False)
        os.makedirs(self.tracker.archive_dir, exist_ok=True)
        for label, data in (('garbage', b'{"kind": "survey_archive_ind'),
                            ('another kind', b'{"kind": "x"}')):
            with self.subTest(label):
                self.write(temporary, data)
                self.restart()
                self.assertEqual(self.ids(), [])
                self.assertIs(self.tracker.archives_unverified, False)
        live = self.project('P')
        archived = self.tracker.archive_project(live)['id']
        self.assertEqual(self.ids(), [archived])
        self.assertFalse(os.path.exists(temporary))
        self.restart()
        self.assertEqual(self.ids(), [archived])
        os.remove(self.index)
        self.write(temporary, b'{"kind": "x"}')
        state = {'broken': True}

        def unreadable(path, mode):
            if path == temporary and 'r' in mode and state['broken']:
                raise OSError(5, 'io')
        with self.patch_open(unreadable):
            self.restart()
            self.assertIs(self.tracker.archives_unverified, True)
            with self.assertRaises(tracking.ArchiveIndexUnavailable):
                self.tracker.archive_project(self.project('Q'))

    # --- verification ---------------------------------------------------

    def test_verify_returns_the_inner_failure_unchanged(self):
        _pid, first = self.archive('A')
        path = self.file(first)
        data = self.read(path)
        os.remove(path)
        self.assertEqual(self.tracker.verify_archive(first),
                         {'valid': False, 'error': 'archive_missing'})
        self.write(path, data)

        def unreadable(target, mode):
            if target == path:
                raise OSError(5, 'io')

        with self.patch_open(unreadable):
            self.assertEqual(self.tracker.verify_archive(first),
                             {'valid': False, 'error': 'archive_invalid'})
        # One changed digit of the first vertex's longitude.
        position = data.index(b'800000000', data.index(b'["v"'))
        changed = data[:position] + b'9' + data[position + 1:]
        self.write(path, changed)
        result = self.tracker.verify_archive(first)
        self.assertIs(result['valid'], False)
        self.assertIn(result['error'], ('checksum_mismatch', 'archive_invalid'))
        self.write(path, data)
        entry = self.tracker.archive_metadata(first)
        self.assertIs(self.tracker.verify_archive(first)['valid'], True)
        self.tracker.archives[0]['sha256'] = '0' * 64
        self.assertEqual(self.tracker.verify_archive(first),
                         {'valid': False, 'error': 'index_checksum_mismatch'})
        self.tracker.archives[0]['sha256'] = entry['sha256']

    # --- owners and metadata --------------------------------------------

    def test_project_id_in_use(self):
        project_id = self.project('P')
        self.assertIs(self.tracker.project_id_in_use(project_id), True)
        first = self.tracker.archive_project(project_id)['id']
        self.assertIs(self.tracker.project_id_in_use(project_id, except_archive=first), False)
        self.assertIs(self.tracker.project_id_in_use(project_id), True)
        self.tracker.reactivate_archive(first)
        self.assertIs(self.tracker.project_id_in_use(project_id, except_archive=first), True)
        second = self.tracker.archive_project(project_id)['id']
        self.assertNotEqual(first, second)
        self.assertIs(self.tracker.project_id_in_use(project_id, except_archive=first), True)
        self.assertIs(self.tracker.project_id_in_use('project-none'), False)

    def test_archive_metadata_is_a_copy(self):
        _pid, first = self.archive('A')
        metadata = self.tracker.archive_metadata(first)
        self.assertEqual(metadata, self.tracker.archives[0])
        metadata['name'] = 'Changed'
        self.assertNotEqual(self.tracker.archives[0]['name'], 'Changed')
        with self.assertRaises(tracking.ArchiveNotFound):
            self.tracker.archive_metadata('archive-x')

    def test_deleting_an_archive_reads_no_archive_payload(self):
        _pid, first = self.archive('A')
        self.archive('B')
        opened = []

        def logging_open(path, *args, **kwargs):
            opened.append(str(path))
            return _real_open(path, *args, **kwargs)

        with mock.patch.object(builtins, 'open', logging_open):
            self.tracker.delete_archive(first)
        self.assertTrue(opened)
        self.assertEqual([path for path in opened if path.endswith('.ndjson')], [])


if __name__ == '__main__':
    unittest.main()
