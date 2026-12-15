"""Exercise promotion without touching an active local server."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import refresh_dev_viewer as refresh


class RefreshViewer(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        root = Path(space.name).resolve()
        self.base = root/'target/wave'
        self.base.mkdir(parents=True, mode=0o700)
        self.old = self.base/'build-old'
        self.old.mkdir(mode=0o700)
        (self.old/'.ccc-owned').touch()
        self.server = self.old/refresh.BINARY
        self.server.parent.mkdir(parents=True)
        self.server.write_bytes(b'old')
        self.binary = root/'new'
        self.binary.write_bytes(b'new')
        refresh.point(self.old)
        self.upgrade = Mock()
        board = self.upgrade.dashboard
        board.SERVER = self.server
        board.shared_viewer.return_value = ('private', 'socket')
        board._shared_dir.side_effect = lambda: os.open(self.base, os.O_RDONLY)
        scope = patch.object(refresh, 'ROOT', root)
        scope.start()
        self.addCleanup(scope.stop)

    def promote(self):
        return refresh.promote(refresh.managed(self.base), self.binary, self.upgrade)

    def test_busy(self):
        self.upgrade.idle.return_value = None
        self.assertEqual(self.promote(), 'busy')
        self.assertEqual(refresh.managed(self.base), self.old)
        self.upgrade.handoff.assert_not_called()

    def test_unchanged(self):
        self.binary.write_bytes(b'old')
        self.assertEqual(self.promote(), 'unchanged')
        self.upgrade.handoff.assert_not_called()

    def test_mismatched_owner(self):
        self.upgrade.owner.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.promote()
        self.upgrade.handoff.assert_not_called()

    def test_deferred_keeps_previous(self):
        self.upgrade.handoff.return_value = False
        self.assertEqual(self.promote(), 'deferred')
        self.assertEqual(refresh.managed(self.base), self.old)
        self.assertEqual(list(self.base.glob('build-*')), [self.old])

    def test_success(self):
        self.upgrade.handoff.return_value = True
        self.assertEqual(self.promote(), 'updated')
        self.assertEqual((refresh.managed(self.base)/refresh.BINARY).read_bytes(), b'new')
        self.assertEqual(self.server.read_bytes(), b'old')

    def test_stage_only_does_not_replace_or_stop_the_server(self):
        import json, hashlib
        status = refresh.promote(self.old,self.binary,self.upgrade,prepare=True)
        self.assertEqual(status,'staged')
        record = json.loads((self.base/'.viewer-ready').read_text())
        self.assertEqual(record['from'],self.old.name)
        self.assertEqual(record['sha256'],hashlib.sha256(b'new').hexdigest())
        self.assertEqual((self.base/record['build']/refresh.BINARY).read_bytes(),b'new')
        self.assertEqual(refresh.managed(self.base),self.old)
        self.upgrade.handoff.assert_not_called()
