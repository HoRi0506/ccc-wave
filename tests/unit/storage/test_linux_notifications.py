"""Linux event inputs can be checked without connecting to a provider."""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from linux_inotify import removed
from linux_poll import classify


class LinuxEventTests(unittest.TestCase):
    def test_directory_invalidations(self):
        write = struct.pack('<iiii4s', 1, 8, 0, 4, b'abc')
        self.assertFalse(removed(write))
        for mask in (0x400, 0x800, 0x2000, 0x4000, 0x8000):
            record = struct.pack('<iiii', 1, mask, 0, 0)
            self.assertTrue(removed(write + record))
            with self.assertRaises(ValueError):
                removed(record + write[:-1])

    def test_owner_and_unknown(self):
        with self.assertRaises(BrokenPipeError):
            classify([(4, 1), (5, 16)], 4, 5, {})
        with self.assertRaises(ValueError):
            classify([(5, 1), (9, 1)], 4, 5, {})

    @unittest.skipUnless(sys.platform == 'linux', 'Linux kernel notifications')
    def test_live_kernel(self):
        from linux_events import watch
        with tempfile.TemporaryDirectory() as folder, watch([folder]) as wait:
            Path(folder, 'frame').write_text('done')
            self.assertEqual(wait(), [])
        with subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE) as proc:
            with watch(pids=[proc.pid]) as wait:
                proc.stdin.write(b'1\n')
                proc.stdin.flush()
                self.assertEqual(wait(), [proc.pid])
        read, write = os.pipe()
        try:
            with watch(owner=read, paths=[Path.cwd()]) as wait:
                os.close(write)
                with self.assertRaises(BrokenPipeError):
                    wait()
        finally:
            os.close(read)
