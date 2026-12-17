"""Exercise publication under a platform temporary path, including /var on macOS."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apply_files import commit


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = Path(tmp.name)/'run'
        self.root = Path(tmp.name)/'root'
        self.root.mkdir()
        self.run_dir.mkdir(mode=0o700)
        self.src = self.root/'base.py'
        self.src.write_bytes(b'before')
        self.new = 'pkg/new.py'

    def publish(self):
        return commit(self.run_dir, self.root, {'base.py':'before', self.new:''},
                      {'base.py':'after', self.new:'new'}, {self.new}, lambda: True)

    def test_replay_preserves_record(self):
        self.assertEqual(self.publish()['state'], 'applied')
        outcome = self.run_dir/'apply/outcome.json'
        self.assertEqual(json.loads(outcome.read_text())['state'], 'applied')
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(json.loads(outcome.read_text())['state'], 'applied')

    def test_second_write_failure(self):
        def fail(*args, **kwargs):
            self.assertEqual(self.src.read_bytes(), b'after')
            raise OSError('simulated publication failure')

        with patch('apply_files.os.link', side_effect=fail) as link:
            with self.assertRaises(ValueError):
                self.publish()
            link.assert_called_once()
        self.assertEqual(self.src.read_bytes(), b'before')
        self.assertFalse((self.root/'pkg').exists())

    def test_redirect(self):
        (self.root/'pkg').symlink_to(self.run_dir, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.publish()
        self.assertFalse((self.run_dir/'new.py').exists())
        self.assertEqual(self.src.read_bytes(), b'before')
