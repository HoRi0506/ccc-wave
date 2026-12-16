import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import flow
import language
from check_readiness import require_mixed_tests


class Preflight(unittest.TestCase):
    def test_setup_and_before_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'api.py').touch()
            (root/'api.c').touch()
            (root/'nested').mkdir()
            (root/'nested/CMakeLists.txt').touch()
            plan = dict(mode='code', level='full', root=str(root),
                        tasks=[dict(provider='claude',question='fix',files=['api.c','api.py'])])
            report = language.scan(root)['test_readiness']
            self.assertEqual(report['missing'], ['CMakeLists.txt'])
            self.assertFalse(report['tests_run'])
            with patch('flow.images') as images, patch('flow.binding', return_value=None):
                with self.assertRaisesRegex(ValueError, 'CMakeLists'):
                    flow.ready(plan, root/'example')
                images.assert_not_called()
            (root/'CMakeLists.txt').write_text('add_subdirectory(nested)\n')
            require_mixed_tests(plan)
            self.assertTrue(language.scan(root)['test_readiness']['confirm'])
            (root/'CMakeLists.txt').write_text('add_test(NAME smoke COMMAND smoke)\n')
            (root/'test_api.py').touch()
            report = language.scan(root)['test_readiness']
            self.assertEqual(report['confirm'], [])
            self.assertFalse(report['tests_run'])
