import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import project_environment as project


class ProjectTools(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root/'app.py').touch()
        scope = patch('session_scope.active', return_value=None)
        scope.start()
        self.addCleanup(scope.stop)

    def test_default_and_consent(self):
        with patch('tool_probe.find',return_value=None), patch('subprocess.run') as run:
            plan = project.preview(self.root)
            self.assertEqual(plan['method'], 'venv')
            self.assertEqual(plan['actions'][0][1:4], ['-I','-m','venv'])
            self.assertTrue(plan['blocked'])
            self.assertFalse((self.root/'.venv').exists())
            (self.root/'test_sample.py').write_text('def test_ok(): pass')
            with self.assertRaises(ValueError):
                project.install(self.root, plan['approval'])
            run.assert_not_called()

    def test_prefer_uv_and_reject_link(self):
        with patch('tool_probe.find',return_value='/usr/bin/true'):
            self.assertEqual(project.preview(self.root)['method'], 'uv')
        (self.root/'.venv').symlink_to(self.root)
        with self.assertRaises(ValueError):
            project.preview(self.root)

    def test_no_python(self):
        (self.root/'app.py').unlink()
        (self.root/'lib.rs').touch()
        self.assertEqual(project.preview(self.root)['state'], 'not_required')
