import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import errno
import fcntl
import os
import stat
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import child_hold


class ChildHoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def matching_path(self):
        return self.folder / (".child-" + uuid.uuid4().hex + ".lock")

    def test_overlap_and_release(self):
        self.assertEqual(child_hold.remaining(self.folder), 0)
        with child_hold.lease(self.folder) as first:
            self.assertEqual(child_hold.remaining(self.folder), 1)
            with child_hold.lease(self.folder) as second:
                self.assertNotEqual(first, second)
                self.assertEqual(child_hold.remaining(self.folder), 2)
            self.assertEqual(child_hold.remaining(self.folder), 1)
        self.assertEqual(child_hold.remaining(self.folder), 0)
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_descriptor_and_permanent_private_file(self):
        with child_hold.lease(self.folder) as fd:
            self.assertIsInstance(fd, int)
            self.assertFalse(os.get_inheritable(fd))
            info = os.fstat(fd)
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_nlink, 1)
            self.assertEqual(info.st_uid, os.geteuid())
            path, = self.folder.iterdir()
            self.assertRegex(path.name, r"^\.child-[0-9a-f]{32}\.lock$")
            identifier = uuid.UUID(hex=path.name[7:-5])
            self.assertEqual(identifier.version, 4)
            os.write(fd, b"preserved")
        with self.assertRaises(OSError) as caught:
            os.fstat(fd)
        self.assertEqual(caught.exception.errno, errno.EBADF)
        self.assertEqual(child_hold.remaining(self.folder), 0)
        self.assertEqual(path.read_bytes(), b"preserved")

    def test_exception_releases_descriptor(self):
        with self.assertRaisesRegex(RuntimeError, "body failed"):
            with child_hold.lease(self.folder):
                raise RuntimeError("body failed")
        self.assertEqual(child_hold.remaining(self.folder), 0)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_invalid_matching_symlink(self):
        target = self.folder / "target"
        target.write_bytes(b"untouched")
        path = self.matching_path()
        path.symlink_to(target)
        with self.assertRaises(OSError):
            child_hold.remaining(self.folder)
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_bytes(), b"untouched")

    def test_unrelated_names_are_ignored(self):
        (self.folder / "unrelated").mkdir()
        (self.folder / ".child-invalid.lock").symlink_to("missing")
        (self.folder / (".child-" + "a" * 32 + ".lock.extra")).mkdir()
        self.assertEqual(child_hold.remaining(self.folder), 0)

    def test_invalid_matching_mode(self):
        path = self.matching_path()
        path.touch()
        path.chmod(0o640)
        with self.assertRaises(OSError):
            child_hold.remaining(self.folder)

    def test_invalid_matching_hardlink(self):
        with child_hold.lease(self.folder):
            path, = self.folder.iterdir()
            os.link(path, self.folder / "another-link")
            with self.assertRaises(OSError):
                child_hold.remaining(self.folder)

    def test_invalid_matching_fifo(self):
        os.mkfifo(self.matching_path(), 0o600)
        with self.assertRaises(OSError):
            child_hold.remaining(self.folder)

    def test_concurrent_probes_accept_held_shared_lock(self):
        with child_hold.lease(self.folder):
            path, = self.folder.iterdir()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with ThreadPoolExecutor(max_workers=8) as pool:
                counts = list(pool.map(child_hold.remaining, [self.folder] * 32))
            self.assertEqual(counts, [0] * 32)
        finally:
            os.close(fd)


if __name__ == "__main__":
    unittest.main()
