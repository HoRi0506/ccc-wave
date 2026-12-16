import fcntl
import os
from pathlib import Path
import stat
import tempfile
import unittest

from runner_lock import busy, exclusive


class RunnerLockContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.lock = self.folder / '.runner.lock'
        previous_umask = os.umask(0o022)
        self.addCleanup(os.umask, previous_umask)

    def matching_fds(self):
        info = self.lock.stat()
        result = set()
        for name in os.listdir('/dev/fd'):
            try:
                fd = int(name)
                candidate = os.fstat(fd)
            except (ValueError, OSError):
                continue
            if (candidate.st_dev, candidate.st_ino) == (info.st_dev, info.st_ino):
                result.add(fd)
        return result

    def assert_available(self):
        fd = os.open(str(self.lock), os.O_RDWR | os.O_NONBLOCK)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def assert_invalid(self):
        before = self.matching_fds()
        for api in (busy, exclusive):
            with self.subTest(api=api.__name__):
                with self.assertRaises(OSError):
                    if api is busy:
                        api(self.folder)
                    else:
                        with api(self.folder):
                            self.fail('Invalid lock file was accepted')
                self.assertEqual(self.matching_fds(), before)
                self.assertTrue(os.path.lexists(str(self.lock)))

    def test_absent_probe_does_not_create(self):
        self.assertIs(busy(self.folder), False)
        self.assertFalse(self.lock.exists())

    def test_creation_and_external_exclusion(self):
        with exclusive(self.folder) as value:
            self.assertIsNone(value)
            info = self.lock.stat()
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.geteuid())
            self.assertEqual(info.st_nlink, 1)
            with self.assertRaises(BlockingIOError):
                self.assert_available()
        self.assertTrue(self.lock.exists())
        self.assertEqual(self.matching_fds(), set())
        self.assert_available()

    def test_existing_contents_and_identity_survive_all_probes(self):
        contents = b'999999999\nnot a PID record\x00\xff'
        self.lock.write_bytes(contents)
        self.lock.chmod(0o600)
        original = self.lock.stat()
        self.assertIs(busy(self.folder), False)
        with exclusive(self.folder):
            self.assertIs(busy(self.folder), True)
            with self.assertRaises(BlockingIOError):
                with exclusive(self.folder):
                    self.fail('Nested acquisition succeeded')
            with self.assertRaises(BlockingIOError):
                self.assert_available()
        self.assertIs(busy(self.folder), False)
        self.assertEqual(self.lock.read_bytes(), contents)
        current = self.lock.stat()
        self.assertEqual((current.st_dev, current.st_ino),
                         (original.st_dev, original.st_ino))
        self.assertEqual(self.matching_fds(), set())

    def test_concurrent_observer_does_not_masquerade_as_executor(self):
        fd = os.open(str(self.lock), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.assertFalse(busy(self.folder))
        finally:
            os.close(fd)

    def test_external_contention_and_recovery(self):
        fd = os.open(str(self.lock), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = self.matching_fds()
            self.assertIs(busy(self.folder), True)
            with self.assertRaises(BlockingIOError):
                with exclusive(self.folder):
                    self.fail('Contended acquisition succeeded')
            self.assertEqual(self.matching_fds(), before)
        finally:
            os.close(fd)
        self.assertIs(busy(self.folder), False)
        self.assert_available()

    def test_body_exceptions_are_unchanged_and_release_descriptor(self):
        for error in (ValueError('body'), KeyboardInterrupt('body')):
            with self.subTest(exception=type(error).__name__):
                with self.assertRaises(type(error)) as caught:
                    with exclusive(self.folder):
                        raise error
                self.assertIs(caught.exception, error)
                self.assertEqual(self.matching_fds(), set())
                self.assert_available()

    def test_invalid_files(self):
        target = self.folder / 'target'
        target.write_bytes(b'preserve')
        target.chmod(0o600)
        for kind in ('symlink', 'hardlink', 'directory', 'fifo', 'group', 'other'):
            with self.subTest(kind=kind):
                if kind == 'symlink':
                    self.lock.symlink_to(target)
                elif kind == 'hardlink':
                    os.link(str(target), str(self.lock))
                elif kind == 'directory':
                    self.lock.mkdir()
                elif kind == 'fifo':
                    os.mkfifo(str(self.lock), 0o600)
                else:
                    self.lock.touch(mode=0o600)
                    self.lock.chmod(0o640 if kind == 'group' else 0o601)
                self.assert_invalid()
                self.assertEqual(target.read_bytes(), b'preserve')
                if kind == 'directory':
                    self.lock.rmdir()
                else:
                    self.lock.unlink()
