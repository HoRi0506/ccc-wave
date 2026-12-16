import os
from pathlib import Path
import tempfile
import unittest

from build_lease import acquire


class LeaseTests(unittest.TestCase):
    def test_multiple_readers_block_removal(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/'.ccc-owned').touch()
            with acquire(root), acquire(root):
                with self.assertRaises(BlockingIOError):
                    acquire(root, exclusive=True)
            with acquire(root, exclusive=True):
                with self.assertRaises(BlockingIOError):
                    acquire(root)

    def test_no_marker_creation_or_link_following(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            marker = root/'.ccc-owned'
            with self.assertRaises(FileNotFoundError):
                acquire(root)
            other = root/'other'
            other.touch()
            marker.symlink_to(other)
            with self.assertRaises(OSError):
                acquire(root)
            marker.unlink()
            os.link(other, marker)
            with self.assertRaises(OSError):
                acquire(root)
