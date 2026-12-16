from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import checks
from combined_scope import inspect_tree


class CombinedScopeTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        (self.root/'job.py').write_text('x = 1')
        self.files = {'job.py': 'x = 2'}
        self.test = self.root/'test_job.py'
        self.test.write_text('import job')
        active = patch('session_scope.active', return_value=None)
        active.start()
        self.addCleanup(active.stop)
        self.tree = inspect_tree(self.root, self.files)

    def assert_blocked(self):
        with patch('checks.check_group') as execute:
            report = checks.run(self.root, list(self.files), self.files, expected_tree=self.tree)
            self.assertEqual(report['state'], 'anchor')
            execute.assert_not_called()

    def test_edit_after_preview(self):
        self.test.write_text('import sys')
        self.assert_blocked()

    def test_add_after_preview(self):
        (self.root/'conftest.py').write_text('import sys')
        self.assert_blocked()

    def test_remove_after_preview(self):
        self.test.unlink()
        self.assert_blocked()

    def test_change_after_copy(self):
        stage = checks.stage

        def modified(source, dest, files):
            groups = stage(source, dest, files)
            (dest/'test_job.py').write_text('changed')
            return groups

        with patch('checks.stage', side_effect=modified):
            self.assert_blocked()

    def test_wrong_candidate_in_copy(self):
        with patch('checks.replace_candidates'):
            self.assert_blocked()
