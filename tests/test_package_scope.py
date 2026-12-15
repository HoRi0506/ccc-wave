"""Only declared read-only context may cross Python worker boundaries."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import bench
import bench_tests
from package_plan import prepare as fixture
from plan import prepare


class PackageScope(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.plan = fixture(self.root)
        self.plan.pop('titles')
        self.left, self.right = self.plan['tasks']

    def test_context_is_shared_but_not_writable(self):
        _, originals = prepare(self.plan)
        self.assertEqual(len(originals),8)
        catalog = bench.names(self.left)
        self.assertNotIn(self.right['files'][0],catalog)
        request = bench.packet(self.left, originals, {'read':catalog})
        self.assertEqual(set(request['sources']),set(catalog))
        for path in self.left['context'] + self.left['tests'] + self.right['files']:
            with self.assertRaises(ValueError):
                bench.inputs(request, {'files':{path:'changed'}}, originals)
        with self.assertRaises(ValueError):
            bench.packet(self.left, originals, {'read':self.left['files']+self.right['files']})

    def test_cross_lane_write_or_read_conflict(self):
        self.left['context'].extend(self.right['files'])
        for order in range(2):
            with self.assertRaises(ValueError):
                prepare(self.plan)
            self.plan['tasks'].reverse()

    def test_initializer_must_be_declared_per_lane(self):
        self.left['context'].remove('fleet/__init__.py')
        with self.assertRaisesRegex(ValueError,'declare package'):
            prepare(self.plan)

    def test_directory_symlink_and_hard_link(self):
        (self.root/'alias').symlink_to(self.root/'fleet/east',target_is_directory=True)
        self.left['files'] = ['alias/main.py']
        with self.assertRaisesRegex(ValueError,'linked'):
            prepare(self.plan)
        import os
        os.link(self.root/'fleet/east/main.py',self.root/'copy.py')
        self.left['files'] = ['copy.py']
        with self.assertRaisesRegex(ValueError,'unlinked'):
            prepare(self.plan)

    def test_scope_excludes_undeclared_sources(self):
        original = prepare(self.plan)
        (self.root/'fleet/east/unrelated.py').write_text('raise Exception()')
        self.assertEqual(prepare(self.plan),original)

    def test_runner_refuses_escape_before_launch(self):
        with patch.object(bench_tests.subprocess,'Popen') as launch:
            for path in ['../test_x.py','/test_x.py','pkg/../test_x.py','pkg//test_x.py']:
                with self.assertRaises(ValueError):
                    bench_tests.run({path:'pass'},[path],lambda:False)
            launch.assert_not_called()
