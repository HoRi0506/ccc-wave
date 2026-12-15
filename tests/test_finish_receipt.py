"""Completion delivery contract."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))

import json
import os
import stat
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from finish_receipt import record


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.path = self.folder / "finished.json"
        self.receipt = {"head": "a" * 64, "result": "0" * 64, "status": "verified"}

    def assert_only_finished(self):
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"finished.json"})

    def test_publish_and_repeat(self):
        for status in ("verified", "anchor"):
            with self.subTest(status=status):
                receipt = dict(self.receipt, status=status)
                self.assertIs(record(self.folder, receipt), True)
                self.assertEqual(json.loads(self.path.read_text()), receipt)
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
                self.assertIs(record(self.folder, receipt), False)
                self.assert_only_finished()
                self.path.unlink()

    def test_invalid_inputs_create_nothing(self):
        bad = [None, [], {}, dict(self.receipt, extra=1),
               {"head": "a" * 64, "status": "verified"}]
        for field, values in (("head", [None, 5, "A" * 64, "a" * 63, "a" * 64 + "\n"]),
                              ("result", ["g" * 64, "0" * 65]),
                              ("status", [None, "done", 1])):
            bad.extend(dict(self.receipt, **{field: value}) for value in values)
        for receipt in bad:
            with self.subTest(receipt=receipt):
                with mock.patch("finish_receipt.tempfile.mkstemp") as create:
                    with self.assertRaises(ValueError):
                        record(self.folder, receipt)
                    create.assert_not_called()
                self.assertEqual(list(self.folder.iterdir()), [])

    def test_equivalent_json_preserves_mode_and_hardlinks(self):
        content = json.dumps(dict(reversed(list(self.receipt.items()))), indent=3).encode()
        self.path.write_bytes(content)
        self.path.chmod(0o640)
        peer = self.folder / "peer"
        os.link(self.path, peer)
        before = self.path.stat()
        self.assertIs(record(self.folder, self.receipt), False)
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(peer.read_bytes(), content)
        after = self.path.stat()
        self.assertEqual((after.st_ino, after.st_mode, after.st_nlink),
                         (before.st_ino, before.st_mode, before.st_nlink))
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"finished.json", "peer"})

    def test_invalid_existing_bytes_are_unchanged(self):
        valid = json.dumps(self.receipt).encode()
        duplicate = valid[:-1] + b', "head": "' + b'a' * 64 + b'"}'
        cases = [b"", b"\xff", b"{", b"null", b"[]", b"true", b"1", b'"x"',
                 duplicate, b" " * 4097, valid + b" garbage",
                 json.dumps(dict(self.receipt, status="anchor")).encode()]
        for content in cases:
            with self.subTest(content=content[:50]):
                self.path.write_bytes(content)
                before = self.path.stat()
                with self.assertRaises(ValueError):
                    record(self.folder, self.receipt)
                self.assertEqual(self.path.read_bytes(), content)
                self.assertEqual(self.path.stat().st_ino, before.st_ino)
                self.assert_only_finished()

    def test_size_boundary(self):
        content = json.dumps(self.receipt).encode()
        self.path.write_bytes(content + b" " * (4096 - len(content)))
        self.assertIs(record(self.folder, self.receipt), False)
        self.path.write_bytes(self.path.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            record(self.folder, self.receipt)
        self.assertEqual(self.path.stat().st_size, 4097)
        self.assert_only_finished()

    def test_symlinks_and_nonregular_files(self):
        target = self.folder / "target"
        target.write_text(json.dumps(self.receipt))
        for exists in (True, False):
            if not exists:
                target.unlink()
            self.path.symlink_to(target)
            with self.assertRaises(ValueError):
                record(self.folder, self.receipt)
            self.assertTrue(self.path.is_symlink())
            self.assertEqual(target.exists(), exists)
            self.path.unlink()
        for kind in ("directory", "fifo"):
            self.path.mkdir() if kind == "directory" else os.mkfifo(self.path)
            with self.assertRaises(ValueError):
                record(self.folder, self.receipt)
            self.assert_only_finished()
            self.path.rmdir() if kind == "directory" else self.path.unlink()

    def test_publication_failure_cleans_temporary(self):
        with mock.patch("finish_receipt.os.link", side_effect=OSError("failure")):
            with self.assertRaises(OSError):
                record(self.folder, self.receipt)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_thread_concurrency(self):
        barrier = threading.Barrier(16)
        def publish(_):
            barrier.wait()
            return record(self.folder, self.receipt)
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(publish, range(16)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 15)
        self.assertEqual(json.loads(self.path.read_text()), self.receipt)
        self.assert_only_finished()


if __name__ == "__main__":
    unittest.main()
