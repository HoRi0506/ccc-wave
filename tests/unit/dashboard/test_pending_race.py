"""Pending receipt replay while other terminals confirm the same receipts."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import uuid

import completion
import controller
import flow
import pending_delivery
from plan import digest, save

WARNING = 'Dashboard: pending receipt needs review.\n'


def intercept(owner, name, target, action):
    """Run action just before owner.name handles target."""
    real = getattr(owner, name)

    def hook(path, *args, **kwargs):
        if path == target:
            action()
        return real(path, *args, **kwargs)
    return mock.patch.object(owner, name, hook)


def mtimes(paths):
    return [path.lstat().st_mtime_ns for path in paths]


class PendingRaceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = self.root / 'session.pending'
        self.base.mkdir(mode=0o700)
        self.start(mock.patch.dict(os.environ))
        os.environ.pop('CCC_LIVE_SOCKET', None)
        self.start(mock.patch.object(pending_delivery, 'session', return_value='terminal'))
        self.directory = self.start(
            mock.patch.object(pending_delivery, 'directory', return_value=self.base))
        self.private = self.start(mock.patch.object(controller, 'private'))
        self.sync = self.start(mock.patch.object(
            completion, 'sync', return_value={'delivery': 'delivered'}))

    def start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def pointer(self, number, receipt=None):
        """Create a run and its pointer; a lower number is older."""
        folder = self.root / 'run-{}'.format(number)
        folder.mkdir(mode=0o700)
        save(folder / 'finished.json', {'run': number})
        path = self.base / digest(str(folder))
        save(path, {'folder': str(folder), 'receipt': digest(receipt or {'run': number})})
        os.utime(path, (1000 + number, 1000 + number))
        return folder, path

    def symlink(self, path):
        """Replace a pointer by a symlink to its own valid content."""
        target = self.root / path.name
        path.rename(target)
        path.symlink_to(target)
        return target

    def resume(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            pending_delivery.resume(('viewer', 'test.sock'))
        self.assertNotIn('CCC_LIVE_SOCKET', os.environ)
        self.assertNotIn(str(self.root), errors.getvalue())
        return errors.getvalue()

    def synced(self):
        return [call.args[0] for call in self.sync.call_args_list]

    def test_pointer_removed_between_listing_and_lstat(self):
        _, gone = self.pointer(0)
        folder, _ = self.pointer(1)
        with intercept(Path, 'lstat', gone, lambda: gone.unlink(missing_ok=True)):
            self.assertEqual(self.resume(), '')
        self.assertFalse(gone.exists())
        self.sync.assert_called_once_with(folder, flow.finish)
        self.private.assert_called_once_with(folder)

    def test_pointer_removed_after_selection(self):
        _, gone = self.pointer(0)
        folder, _ = self.pointer(1)
        with intercept(os, 'open', gone, gone.unlink):
            self.assertEqual(self.resume(), '')
        self.assertFalse(gone.exists())
        self.assertEqual(self.synced(), [folder])

    def test_pointers_replaced_after_selection_are_rejected(self):
        first, _ = self.pointer(0)
        paths = [self.pointer(number)[1] for number in (1, 2, 3)]
        last, _ = self.pointer(4)
        watched, before = list(paths), []

        def replace(folder, finish):
            if folder == first:
                watched.append(self.symlink(paths[0]))
                paths[1].unlink()
                paths[1].mkdir()
                paths[2].unlink()
                os.mkfifo(paths[2])
                before.extend(mtimes(watched))
            return {'delivery': 'delivered'}

        self.sync.side_effect = replace
        self.assertEqual(self.resume(), WARNING * 3)
        self.assertEqual(self.synced(), [first, last])
        self.assertEqual(mtimes(watched), before)

    def test_pointer_lost_during_validation_is_not_replayed(self):
        removed, gone = self.pointer(0)
        replaced, link = self.pointer(1)
        folder, _ = self.pointer(2)

        def private(path):
            if path == removed:
                gone.unlink()
            elif path == replaced:
                self.symlink(link)

        self.private.side_effect = private
        self.assertEqual(self.resume(), WARNING)
        self.assertEqual(self.synced(), [folder])

    def test_stat_failure_warns_and_continues(self):
        _, denied = self.pointer(0)
        folder, _ = self.pointer(1)
        fail = mock.Mock(side_effect=PermissionError(13, 'denied', str(denied)))
        with intercept(Path, 'lstat', denied, fail):
            self.assertEqual(self.resume(), WARNING)
        self.assertEqual(self.synced(), [folder])

    def test_listing_failures(self):
        self.pointer(0)
        cases = ((PermissionError(13, 'denied', str(self.base)), WARNING),
                 (FileNotFoundError(2, 'missing', str(self.base)), ''))
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(Path, 'iterdir', side_effect=error):
                    self.assertEqual(self.resume(), expected)
        self.sync.assert_not_called()

    def test_missing_empty_and_open_directories_are_not_replayed(self):
        self.assertEqual(self.resume(), '')
        self.pointer(0)
        self.base.chmod(0o755)
        self.resume()
        self.directory.return_value = self.root / 'absent.pending'
        self.assertEqual(self.resume(), '')
        self.sync.assert_not_called()

    def test_nonregular_entries_are_neither_touched_nor_loaded(self):
        _, link = self.pointer(0)
        _, nested = self.pointer(1)
        folder, _ = self.pointer(2)
        watched = (link, self.symlink(link), nested)
        nested.unlink()
        nested.mkdir()
        before = mtimes(watched)
        with mock.patch.object(os, 'open', wraps=os.open) as opened:
            self.assertEqual(self.resume(), WARNING)
        for call in opened.call_args_list:
            self.assertNotIn(call.args[0], watched)
        self.assertEqual(mtimes(watched), before)
        self.assertEqual(self.synced(), [folder])

    def test_pending_stops_replay(self):
        folder, _ = self.pointer(0)
        self.pointer(1)
        self.sync.return_value = {'delivery': 'pending'}
        self.assertEqual(self.resume(), '')
        self.assertEqual(self.synced(), [folder])

    def test_two_attempts_oldest_first_then_rotation(self):
        # Create newest first so listing order cannot explain the result.
        folders = {number: self.pointer(number)[0] for number in (2, 1, 0)}
        self.resume()
        self.assertEqual(self.synced(), [folders[0], folders[1]])
        self.resume()
        self.assertEqual(self.synced()[2], folders[2])
        self.assertEqual(self.sync.call_count, 4)

    def test_failed_attempts_count_and_restore_environment(self):
        folders = [self.pointer(number)[0] for number in range(3)]
        self.sync.side_effect = OSError(5, 'failed', str(folders[0]))
        self.assertEqual(self.resume(), WARNING * 2)
        self.assertEqual(self.synced(), folders[:2])

    def test_unexpected_error_restores_environment(self):
        self.pointer(0)
        self.sync.side_effect = RuntimeError('unexpected')
        with self.assertRaises(RuntimeError):
            pending_delivery.resume(('viewer', 'test.sock'))
        self.assertNotIn('CCC_LIVE_SOCKET', os.environ)

    def test_mismatched_receipt_is_not_replayed(self):
        _, stale = self.pointer(0, receipt={'run': 'older'})
        folder, _ = self.pointer(1)
        self.resume()
        self.assertEqual(self.synced(), [folder])
        self.assertTrue(stale.exists())

    def test_private_rejection_is_not_replayed(self):
        self.pointer(0)
        self.private.side_effect = ValueError('not private')
        self.assertEqual(self.resume(), WARNING)
        self.sync.assert_not_called()

    def test_at_most_32_pointers_are_selected(self):
        for number in range(32):
            self.pointer(number, receipt={'run': 'older'})
        folder, last = self.pointer(32)
        before = mtimes([last])
        self.resume()
        self.sync.assert_not_called()
        self.assertEqual(mtimes([last]), before)
        self.resume()
        self.assertEqual(self.synced(), [folder])

    def test_only_vanished_temporary_runs_drop_their_pointer(self):
        name = 'ccc-absent-' + uuid.uuid4().hex
        paths = []
        for folder in (Path('/private/tmp') / name, Path('/Volumes') / name):
            path = self.base / digest(str(folder))
            save(path, {'folder': str(folder), 'receipt': digest({'run': 0})})
            paths.append(path)
        self.assertEqual(self.resume(), '')
        self.assertEqual([path.exists() for path in paths], [False, True])
        self.sync.assert_not_called()
