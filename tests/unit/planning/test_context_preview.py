import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from context_preview import preview
from python_edges import imports


class ContextPreview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        scope = patch('context_preview.active', return_value=None)
        scope.start()
        self.addCleanup(scope.stop)
        for name, body in [('a','import b'),('b','from c import x'),('c','import a'),('d','')]:
            (self.root/(name+'.py')).write_text(body)

    def test_cycle_and_freshness(self):
        def run():
            return preview(self.root, ['a.py'], ['b.py','c.py','d.py'])
        report = run()
        self.assertEqual(report['suggested'], ['b.py','c.py'])
        self.assertEqual(report['review_before_omitting'], ['d.py'])
        (self.root/'b.py').write_text('exec(code)')
        after = run()
        self.assertTrue(after['uncertain'])
        self.assertFalse(after['review_before_omitting'])
        self.assertNotEqual(report['source_sha256'], after['source_sha256'])

    def test_boundaries(self):
        (self.root/'link.py').symlink_to(self.root/'a.py')
        for path in ['link.py', '../a.py', 'build/a.py', 'a.py', '.hidden.py']:
            with self.assertRaises(ValueError):
                preview(self.root, ['a.py'], [path])
        for code in ('from . import a', 'import a\x00', 'from x import *'):
            self.assertIsNone(imports(code))

    def test_limit_and_required(self):
        self.assertEqual(preview(self.root,['d.py','a.py'],['b.py'])['required'],['d.py','a.py'])
        (self.root/'d.py').write_bytes(b' '*81921)
        with self.assertRaises(ValueError):
            preview(self.root,['d.py'],[])
