"""Behavioral checks for optional lexical impact previews."""
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import impact_preview
import repo_map


FIELDS = ('direct_dependencies', 'indirect_dependencies',
          'direct_dependents', 'indirect_dependents')
CHAIN = {'a': ['b'], 'b': ['c'], 'c': ['d'], 'd': []}


class ImpactPreviewTests(unittest.TestCase):
    def invoke(self, graph, roots, native=None, error=None):
        call = mock.Mock(return_value=native, side_effect=error)
        with mock.patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=call)}):
            result = impact_preview.preview(graph, roots)
        return result, call

    def assert_groups(self, result, expected):
        self.assertEqual([result[field] for field in FIELDS], expected)

    def test_plain_fixture_direction_and_packed_arguments(self):
        packed = 4 | (8 << 12) | (1 << 24)
        result, call = self.invoke(CHAIN, ['b'], packed)
        call.assert_called_once_with('ccc_code_impact', 4, 2,
                                     2 | (4 << 12) | (8 << 24), 0, 0)
        self.assertEqual(result['engine'], 'rust')
        self.assert_groups(result, [['c'], ['d'], ['a'], []])
        self.assertEqual(CHAIN, {'a': ['b'], 'b': ['c'], 'c': ['d'], 'd': []})

    def test_all_three_words_node_eleven_and_input_order(self):
        names = ['node-' + str(index) for index in range(12)]
        graph = {name: names[index + 1:index + 2] for index, name in enumerate(names)}
        packed = (1 << 34) | (0x3ff << 36)
        result, call = self.invoke(graph, [names[11]], packed)
        words = [sum(1 << ((index % 4) * 12 + index + 1)
                     for index in range(start, min(start + 4, 11)))
                 for start in (0, 4, 8)]
        call.assert_called_once_with('ccc_code_impact', 12, 1 << 11, *words)
        self.assertEqual(result['engine'], 'rust')
        self.assert_groups(result, [[], [], [names[10]], names[:10]])
        result, _ = self.invoke(graph, [names[0]], 2 | (0xffc << 12))
        self.assertEqual(result['engine'], 'rust')
        self.assert_groups(result, [[names[1]], names[2:], [], []])

    def test_cycles_and_shortcuts_use_shortest_hop(self):
        graph = {'a': ['b', 'c'], 'b': ['c'], 'c': ['a'], 'd': ['a']}
        result, _ = self.invoke(graph, ['a'])
        self.assert_groups(result, [['b', 'c'], [], ['c', 'd'], ['b']])
        result, _ = self.invoke({'a': ['b'], 'b': ['c'], 'c': ['a']}, ['a'])
        self.assert_groups(result, [['b'], ['c'], ['c'], ['b']])
        result, _ = self.invoke({'a': ['b'], 'b': ['a']}, ['a'])
        self.assert_groups(result, [['b'], [], ['b'], []])

    def test_multiple_roots_are_merged_and_excluded(self):
        result, call = self.invoke(CHAIN, ['c', 'a'])
        self.assert_groups(result, [['b', 'd'], [], ['b'], []])
        self.assertEqual(call.call_args.args[2], 5)
        result, _ = self.invoke(CHAIN, ['a', 'b'])
        self.assert_groups(result, [['c'], ['d'], [], []])
        result, _ = self.invoke(CHAIN, list(CHAIN), 0)
        self.assertEqual(result['engine'], 'rust')
        self.assert_groups(result, [[], [], [], []])

    def test_one_isolated_node_accepts_exact_zero(self):
        result, call = self.invoke({'only': []}, ['only'], 0)
        call.assert_called_once_with('ccc_code_impact', 1, 1, 0, 0, 0)
        self.assertEqual(result['engine'], 'rust')
        self.assert_groups(result, [[], [], [], []])

    def test_missing_and_raising_native_fall_back(self):
        with mock.patch.dict(sys.modules, {'native_metrics': None}):
            result = impact_preview.preview(CHAIN, ['b'])
        self.assertEqual(result['engine'], 'python')
        self.assert_groups(result, [['c'], ['d'], ['a'], []])
        for error in (RuntimeError('native failed'), ImportError('missing export')):
            with self.subTest(error=error):
                result, _ = self.invoke(CHAIN, ['b'], error=error)
                self.assertEqual(result['engine'], 'python')
                self.assert_groups(result, [['c'], ['d'], ['a'], []])
        with mock.patch.dict(sys.modules, {'native_metrics': SimpleNamespace()}):
            result = impact_preview.preview(CHAIN, ['b'])
        self.assertEqual(result['engine'], 'python')

    def test_non_exact_or_out_of_range_native_results_fall_back(self):
        class IntSubclass(int):
            pass
        for value in (None, True, False, -1, 1 << 48, 1 << 63, '0', 0.0, IntSubclass(0)):
            with self.subTest(value=repr(value)):
                result, _ = self.invoke({'only': []}, ['only'], value)
                self.assertEqual(result['engine'], 'python')
                self.assert_groups(result, [[], [], [], []])

    def test_each_native_mask_is_independently_checked(self):
        packed = 4 | (8 << 12) | (1 << 24)
        for shift in (0, 12, 24, 36):
            with self.subTest(shift=shift):
                result, _ = self.invoke(CHAIN, ['b'], packed ^ (2 << shift))
                self.assertEqual(result['engine'], 'python')
                self.assert_groups(result, [['c'], ['d'], ['a'], []])

    def test_invalid_graphs_and_roots_do_not_call_native(self):
        cases = [({}, ['a']), ({str(i): [] for i in range(13)}, ['0']),
                 ({'a': ['a']}, ['a']), ({'a': ['missing']}, ['a']),
                 (CHAIN, []), (CHAIN, ['missing']), (CHAIN, ['a', 'a'])]
        call = mock.Mock()
        with mock.patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=call)}):
            for graph, roots in cases:
                with self.subTest(graph=graph, roots=roots):
                    with self.assertRaises(ValueError):
                        impact_preview.preview(graph, roots)
        call.assert_not_called()


class RepoMapImpactTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.contents = {}
        self.write({'a.py': 'import b\n', 'b.py': 'import c\n',
                    'c.py': 'def end():\n    return 1\n', 'd.py': 'import a\n'})
        self.allowed = self.patch(repo_map, 'allowed')
        self.patch(repo_map, 'active', return_value='test-session')
        self.snapshot = self.patch(repo_map, 'snapshot', side_effect=self.hashes)
        native_patch = mock.patch.dict(sys.modules, {
            'native_metrics': SimpleNamespace(call=mock.Mock(return_value=None))})
        native_patch.start()
        self.addCleanup(native_patch.stop)

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def write(self, contents):
        self.contents.update(contents)
        for name, source in contents.items():
            (self.root / name).write_bytes(source.encode('utf-8'))

    def hashes(self, root, names):
        self.assertEqual(root, self.root)
        return {name: hashlib.sha256(self.contents[name].encode('utf-8')).hexdigest()
                for name in names}

    def args(self, budget=0):
        return [str(self.root), str(budget), 'b.py', '--', 'a.py', 'c.py', 'd.py']

    def test_opt_in_is_compact_and_reuses_normal_map(self):
        normal = repo_map.command(self.args())
        args = ['--impact'] + self.args()
        original = list(args)
        result = repo_map.command(args)
        expected = {key: normal[key] for key in (
            'state', 'model_calls', 'method', 'source_sha256', 'required',
            'uncertain', 'selected', 'review_before_omitting')}
        expected.update(dispatchable=False, engine='python',
                        direct_dependencies=['c.py'], indirect_dependencies=[],
                        direct_dependents=['a.py'], indirect_dependents=['d.py'])
        self.assertEqual(result, expected)
        self.assertEqual(args, original)
        self.allowed.assert_called_with(self.root, 'test-session')
        self.snapshot.assert_called_with(self.root, ['b.py', 'a.py', 'c.py', 'd.py'])

    def test_impact_lists_do_not_depend_on_budget(self):
        small = repo_map.command(['--impact'] + self.args(0))
        large = repo_map.command(['--impact'] + self.args(2097152))
        for field in FIELDS:
            self.assertEqual(small[field], large[field])
        self.assertEqual(small['direct_dependencies'], ['c.py'])
        self.assertEqual(small['indirect_dependents'], ['d.py'])

    def test_normal_command_keeps_existing_result_and_skips_preview(self):
        with mock.patch.object(impact_preview, 'preview', side_effect=AssertionError('called')):
            result = repo_map.command(self.args())
        self.assertEqual(set(result), {
            'state', 'model_calls', 'method', 'source_sha256', 'required', 'selected',
            'selected_bytes', 'budget_bytes', 'uncertain', 'review_before_omitting',
            'edges', 'symbols'})
        self.assertEqual(result['edges'], {
            'b.py': ['c.py'], 'a.py': ['b.py'], 'c.py': [], 'd.py': ['a.py']})
        self.assertEqual(result['budget_bytes'], 0)
        self.assertEqual(result['source_sha256'], self.hashes(self.root, list(result['edges'])))

    def test_command_file_boundaries_and_normal_above_limit(self):
        self.write({'file%d.py' % index: 'pass\n' for index in range(13)})
        def require(condition, message):
            if not condition:
                raise ValueError(message)
        with mock.patch.object(repo_map, 'require', side_effect=require):
            for count in (1, 12):
                names = ['file%d.py' % index for index in range(count)]
                args = [str(self.root), '0', names[0], '--'] + names[1:]
                result = repo_map.command(['--impact'] + args)
                self.assertEqual(len(result['source_sha256']), count)
                self.assertTrue(all(result[field] == [] for field in FIELDS))
            names = ['file%d.py' % index for index in range(13)]
            args = [str(self.root), '0', names[0], '--'] + names[1:]
            self.assertEqual(len(repo_map.command(args)['source_sha256']), 13)
            self.snapshot.reset_mock()
            with self.assertRaisesRegex(ValueError, r'1\.\.12'):
                repo_map.command(['--impact'] + args)
            with self.assertRaises(ValueError):
                repo_map.command(['--impact', str(self.root), '0', '--'])
            self.snapshot.assert_not_called()


if __name__ == '__main__':
    unittest.main()
