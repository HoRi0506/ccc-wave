import unittest
import flow
import structure_audit as audit
import bench_tests
from unittest.mock import patch


class ExecutionBoundary(unittest.TestCase):
    def test_ownership(self):
        pair = [dict(provider='codex'), dict(provider='claude')]
        tasks = [dict(files=['a.py', 'b.py']), dict(files=['c.py'])]
        roles = [pair, pair[::-1]]
        changes = {'a.py':'x', 'c.py':'y'}
        flow.validate_owners(tasks, roles, changes)
        for ts, rs, fs in [
            (tasks, roles, {'a.py':'x'}),
            (tasks, roles, dict(changes, extra='x')),
            (tasks, [[pair[0], pair[0]], pair], changes),
            (tasks, [[dict(provider='root'), pair[1]], pair], changes),
            (tasks*2, roles*2, changes),
            (tasks, [], changes),
        ]:
            with self.assertRaises(ValueError):
                flow.validate_owners(ts, rs, fs)

    def test_cycle(self):
        base = {'pkg/a.py':'from . import b', 'pkg/b.py':''}
        update = {'pkg/b.py':'from .a import x'}
        self.assertEqual(audit.evaluate(base, update)['new_cycles'], [sorted(base)])
        self.assertEqual(audit.evaluate({**base, **update}, update)['new_cycles'], [])
        self.assertFalse(audit.evaluate(base, {'pkg/b.py':'if False: import pkg.a'})['new_cycles'])

    def test_boundaries(self):
        changes = {'a.py':'# line\n'*250, 'b.py':'# line\n'*251, 'broken.py':'def (',
                   'c.py':'async def read():\n'+'    pass\n'*60,
                   'd.py':'def parse():\n'+'    pass\n'*59, 'notes.txt':'#\n'*251}
        report = audit.evaluate({}, changes)
        self.assertEqual(report['large_files'], ['b.py'])
        self.assertEqual(report['large_functions'], ['c.py:read'])
        self.assertEqual(report['unparsed'], ['broken.py'])

    def test_probe(self):
        with patch.object(bench_tests.sys,'platform','linux'), patch.object(bench_tests,'run') as run:
            run.side_effect = ValueError('isolated unittest unavailable or interrupted')
            with self.assertRaisesRegex(ValueError, 'AppArmor'):
                bench_tests.preflight()
            run.assert_called_once()
            run.side_effect = ValueError('stop requested')
            with self.assertRaisesRegex(ValueError, '^stop requested$'):
                bench_tests.preflight()

    def test_review_examples(self):
        changes = {'client.py':'from pkg import sub', 'pkg/__init__.py':'import client', 'pkg/sub.py':''}
        self.assertEqual(audit.evaluate({},changes)['new_cycles'], [['client.py','pkg/__init__.py']])
        invalid = {'pkg/__init__.py':'', 'pkg/a.py':'from .. import b', 'b.py':'import pkg.a'}
        self.assertFalse(audit.evaluate({},invalid)['new_cycles'])
        self.assertFalse(audit.evaluate({}, {'a.py':"x = '"+chr(8232)*251+"'"})['large_files'])

    def test_package_over_module(self):
        changes = {'a.py':'import pkg', 'pkg.py':'import a', 'pkg/__init__.py':'import a'}
        self.assertEqual(audit.evaluate({},changes)['new_cycles'], [['a.py','pkg/__init__.py']])

    def test_deep_expression(self):
        result = audit.evaluate({}, {'deep.py':'x = ' + ' + '.join(['1']*1500)})
        self.assertFalse(result['large_functions'])
