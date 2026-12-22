import concurrent.futures
import os
import stat
import tempfile
import threading
import unittest
from unittest import mock

import peer_cwd


@unittest.skipUnless(hasattr(os, 'getuid') and hasattr(os, 'O_NOFOLLOW'), 'Requires Unix directories')
class PeerCwdTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory
        storage = self.temporary_directory()
        self.addCleanup(storage.cleanup)
        self.root = os.path.realpath(storage.name)
        self.tmp = os.path.join(self.root, 'tmp')
        self.home = os.path.join(self.root, 'home')
        os.mkdir(self.tmp, 0o700)
        os.mkdir(self.home, 0o700)
        os.chmod(self.tmp, 0o700)
        os.chmod(self.home, 0o700)
        self.role = {'provider': 'claude', 'model': 'claude-opus-5-6',
                     'role': 'work', 'task_id': '2', 'effort': 'medium'}
        self.session = mock.Mock(return_value='a' * 64)
        for patcher in (
            mock.patch.object(peer_cwd.tempfile, 'gettempdir', return_value=self.tmp),
            mock.patch.object(peer_cwd.session_scope, 'session', self.session),
            mock.patch.dict(os.environ, {'HOME': self.home}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_fallback(self, role):
        with mock.patch.object(peer_cwd.tempfile, 'TemporaryDirectory',
                               wraps=self.temporary_directory) as ordinary:
            with peer_cwd.directory(role) as path:
                self.assertIsInstance(path, str)
                self.assertEqual(os.listdir(path), [])
            self.assertEqual(ordinary.call_count, 1)
            self.assertFalse(os.path.lexists(path))

    def reserved_path(self):
        with peer_cwd.directory(self.role) as path:
            return path

    def test_stable_path_is_new_empty_and_private(self):
        with mock.patch.object(peer_cwd.tempfile, 'TemporaryDirectory',
                               wraps=self.temporary_directory) as ordinary:
            for unused in range(2):
                with peer_cwd.directory(self.role) as path:
                    if unused == 0:
                        first = path
                    self.assertEqual(path, first)
                    self.assertEqual(os.path.dirname(path), self.tmp)
                    self.assertEqual(os.listdir(path), [])
                    info = os.lstat(path)
                    self.assertEqual(stat.S_IMODE(info.st_mode), 0o700)
                    self.assertEqual(info.st_uid, os.getuid())
                    child = os.path.join(path, 'data')
                    with open(child, 'w') as stream:
                        stream.write('identical bytes')
                    os.unlink(child)
                self.assertFalse(os.path.lexists(path))
            ordinary.assert_not_called()
        self.assertRegex(os.path.basename(first), '^peer-cwd-v1-[0-9a-f]{64}$')
        self.assertNotIn('a' * 64, first)

    def test_role_task_and_session_separation(self):
        paths = set()
        for label in ('work', 'review', 'final'):
            with peer_cwd.directory(dict(self.role, role=label)) as path:
                paths.add(path)
        with peer_cwd.directory(dict(self.role, task_id='3')) as path:
            paths.add(path)
        self.session.return_value = 'b' * 64
        with peer_cwd.directory(self.role) as path:
            paths.add(path)
        self.assertEqual(len(paths), 5)

    def test_codex_and_invalid_roles_use_ordinary_directories(self):
        roles = [None, object(), {}, dict(self.role, provider='codex'),
                 dict(self.role, role='claude'), dict(self.role, role='other'),
                 dict(self.role, task_id=''), dict(self.role, task_id=2)]
        for role in roles:
            with self.subTest(role=role):
                self.assert_fallback(role)
        self.session.assert_not_called()

    def test_invalid_sessions_and_missing_thread(self):
        for session in (None, 12, '', 'a' * 63, 'a' * 65, 'A' * 64, 'a' * 64 + '\n'):
            with self.subTest(session=session):
                self.session.return_value = session
                self.assert_fallback(self.role)
        self.session.side_effect = RuntimeError('No active thread')
        self.assert_fallback(self.role)

    def test_world_writable_tmp_uses_existing_private_home(self):
        os.chmod(self.tmp, 0o1777)
        with peer_cwd.directory(self.role) as path:
            self.assertEqual(os.path.dirname(path), self.home)
        os.chmod(self.home, 0o755)
        self.assert_fallback(self.role)
        missing = os.path.join(self.root, 'missing')
        with mock.patch.dict(os.environ, {'HOME': missing}):
            self.assert_fallback(self.role)
        self.assertFalse(os.path.exists(missing))

    def test_unsafe_tmp_or_wrong_owner_falls_back(self):
        os.chmod(self.tmp, 0o755)
        self.assert_fallback(self.role)
        os.chmod(self.tmp, 0o700)
        uid = os.getuid()
        with mock.patch.object(peer_cwd.os, 'getuid', return_value=uid + 1):
            self.assert_fallback(self.role)

    def test_parent_is_canonical(self):
        alias = os.path.join(self.root, 'alias')
        os.symlink(self.tmp, alias)
        with mock.patch.object(peer_cwd.tempfile, 'gettempdir', return_value=alias):
            with peer_cwd.directory(self.role) as path:
                self.assertEqual(os.path.dirname(path), self.tmp)

    def test_existing_file_directory_and_symlink_are_untouched(self):
        reserved = self.reserved_path()
        with open(reserved, 'w') as stream:
            stream.write('keep')
        self.assert_fallback(self.role)
        with open(reserved) as stream:
            self.assertEqual(stream.read(), 'keep')
        os.unlink(reserved)
        os.mkdir(reserved, 0o700)
        child = os.path.join(reserved, 'keep')
        with open(child, 'w') as stream:
            stream.write('keep')
        self.assert_fallback(self.role)
        self.assertTrue(os.path.isfile(child))
        os.unlink(child)
        os.rmdir(reserved)
        os.symlink(self.home, reserved)
        self.assert_fallback(self.role)
        self.assertTrue(os.path.islink(reserved))
        self.assertEqual(os.readlink(reserved), self.home)
        self.assertEqual(os.listdir(self.home), [])

    def test_simultaneous_contexts_do_not_share_a_directory(self):
        reserved = self.reserved_path()
        barrier = threading.Barrier(2)

        def hold():
            with peer_cwd.directory(self.role) as path:
                self.assertEqual(os.listdir(path), [])
                barrier.wait(timeout=10)
                return path

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(hold) for unused in range(2)]
            paths = [future.result(timeout=15) for future in futures]
        self.assertEqual(len(set(paths)), 2)
        self.assertEqual(paths.count(reserved), 1)
        self.assertTrue(all(not os.path.lexists(path) for path in paths))

    def test_body_exception_propagates_once_in_both_modes(self):
        for provider in ('claude', 'codex'):
            error = RuntimeError('body failed')
            entered = []
            with mock.patch.object(peer_cwd.tempfile, 'TemporaryDirectory',
                                   wraps=self.temporary_directory) as ordinary:
                with self.assertRaises(RuntimeError) as caught:
                    with peer_cwd.directory(dict(self.role, provider=provider)) as path:
                        entered.append(path)
                        raise error
                self.assertIs(caught.exception, error)
                self.assertEqual(len(entered), 1)
                self.assertFalse(os.path.lexists(entered[0]))
                self.assertEqual(ordinary.call_count, int(provider == 'codex'))

    def test_mkdir_error_falls_back(self):
        original = os.mkdir

        def fail_reserved(path, mode=0o777, *, dir_fd=None):
            if dir_fd is not None:
                raise PermissionError('sensitive setup detail')
            return original(path, mode)

        with mock.patch.object(peer_cwd.os, 'mkdir', side_effect=fail_reserved):
            self.assert_fallback(self.role)

    def test_nonempty_cleanup_warns_without_deleting_children(self):
        with self.assertLogs(peer_cwd.__name__, level='WARNING') as logs:
            with peer_cwd.directory(self.role) as path:
                child = os.path.join(path, 'secret-child')
                with open(child, 'w') as stream:
                    stream.write('keep')
        with open(child) as stream:
            self.assertEqual(stream.read(), 'keep')
        warning = ' '.join(logs.output)
        self.assertNotIn(path, warning)
        self.assertNotIn('secret-child', warning)
        self.assertNotIn('a' * 64, warning)

    def test_cleanup_preserves_substituted_symlink_and_directory(self):
        for replacement in ('symlink', 'directory'):
            with self.subTest(replacement=replacement):
                with self.assertLogs(peer_cwd.__name__, level='WARNING'):
                    with peer_cwd.directory(self.role) as path:
                        parked = path + '.parked'
                        os.rename(path, parked)
                        if replacement == 'symlink':
                            os.symlink(self.home, path)
                        else:
                            os.mkdir(path, 0o700)
                self.assertTrue(os.path.isdir(parked))
                self.assertTrue(os.path.lexists(path))
                self.assertEqual(os.path.islink(path), replacement == 'symlink')
                if replacement == 'symlink':
                    os.unlink(path)
                else:
                    os.rmdir(path)
                os.rmdir(parked)


if __name__ == '__main__':
    unittest.main()
