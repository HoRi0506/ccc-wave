"""Behavioral coverage for advisory target splitting and command compatibility."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import parallel_preview
import repo_map


def lexical_result(targets, edges, uncertain=()):
    return dict(
        state='advisory', model_calls=0, method='lexical',
        source_sha256={name: 'digest-' + name for name in edges},
        required=list(targets), uncertain=list(uncertain), edges=edges,
        selected=list(targets), review_before_omitting=[])


class ParallelPreviewTests(unittest.TestCase):
    def split_graph(self, result, engines=None):
        before = deepcopy(result)
        engine_values = iter(engines or ['python'] * len(result['required']))

        def reverse_preview(graph, roots):
            target, = roots
            direct = [name for name, deps in graph.items()
                      if name != target and target in deps]
            seen = {target}
            pending = [target]
            while pending:
                dependency = pending.pop()
                for name, deps in graph.items():
                    if dependency in deps and name not in seen:
                        seen.add(name)
                        pending.append(name)
            indirect = [name for name in graph
                        if name in seen and name != target and name not in direct]
            return dict(engine=next(engine_values), direct_dependents=direct,
                        indirect_dependents=indirect)

        # Force the Python path here only; other tests that mock preview() still
        # reach the real _native_split when the library is available.
        with patch.object(parallel_preview, '_native_split', return_value=None), \
                patch.object(parallel_preview, 'preview', side_effect=reverse_preview) as mock:
            actual = parallel_preview.split(result)
        self.assertEqual(result, before)
        self.assertEqual(mock.call_args_list,
                         [call(result['edges'], [target]) for target in result['required']])
        return actual

    def test_native_split_matches_python_groups(self):
        result = lexical_result(['a', 'b', 'c'], {'a': [], 'b': [], 'c': []})
        python = self.split_graph(result)
        native_split = parallel_preview._native_split
        returned = []

        def spy(*args, **kwargs):
            returned.append(native_split(*args, **kwargs))
            return returned[-1]

        with patch.object(parallel_preview, '_native_split', side_effect=spy) as native:
            actual = parallel_preview.split(result)
        native.assert_called()
        self.assertIsNotNone(returned[-1], 'native split fell back to Python')
        self.assertEqual(actual['engine'], 'rust')
        self.assertEqual(actual['groups'], [['a'], ['b'], ['c']])
        for key in ('groups', 'conflicts', 'parallel_limit'):
            self.assertEqual(actual[key], python[key])

    def test_independent_exact_output_and_parallel_cap(self):
        result = lexical_result(['a', 'b', 'c'], {'a': [], 'b': [], 'c': []})
        self.assertEqual(self.split_graph(result), dict(
            state='advisory', dispatchable=False, model_calls=0, method='lexical',
            source_sha256=result['source_sha256'], required=['a', 'b', 'c'],
            uncertain=[], groups=[['a'], ['b'], ['c']], parallel_limit=2,
            conflicts=[], engine='python'))

    def test_shared_caller_or_test_conflicts(self):
        result = lexical_result(['a', 'b'], {'a': [], 'b': [], 'test': ['a', 'b']})
        actual = self.split_graph(result)
        self.assertEqual(actual['groups'], [['a', 'b']])
        self.assertEqual(actual['conflicts'], [['a', 'b']])
        self.assertEqual(actual['parallel_limit'], 1)

    def test_indirect_reverse_dependents_conflict(self):
        result = lexical_result(['a', 'b'], {
            'a': [], 'b': [], 'caller': ['a'], 'test': ['caller', 'b']})
        self.assertEqual(self.split_graph(result)['conflicts'], [['a', 'b']])

    def test_transitive_merge_keeps_only_direct_intersection_pairs(self):
        result = lexical_result(['a', 'b', 'c'], {
            'a': [], 'b': [], 'c': [], 'ab': ['a', 'b'], 'bc': ['b', 'c']})
        actual = self.split_graph(result)
        self.assertEqual(actual['groups'], [['a', 'b', 'c']])
        self.assertEqual(actual['conflicts'], [['a', 'b'], ['b', 'c']])

    def test_cycle_merges_without_self_conflicts(self):
        result = lexical_result(['a', 'b', 'c'], {'a': ['b'], 'b': ['a'], 'c': []})
        actual = self.split_graph(result)
        self.assertEqual(actual['groups'], [['a', 'b'], ['c']])
        self.assertEqual(actual['conflicts'], [['a', 'b']])

    def test_shared_read_dependency_does_not_conflict(self):
        result = lexical_result(['a', 'b'], {'a': ['dep'], 'b': ['dep'], 'dep': []})
        actual = self.split_graph(result)
        self.assertEqual(actual['groups'], [['a'], ['b']])
        self.assertEqual(actual['conflicts'], [])

    def test_group_and_conflict_order_follow_input(self):
        result = lexical_result(['z', 'a', 'b', 'y'], {
            'z': [], 'a': [], 'b': ['z'], 'y': ['a']})
        actual = self.split_graph(result)
        self.assertEqual(actual['groups'], [['z', 'b'], ['a', 'y']])
        self.assertEqual(actual['conflicts'], [['z', 'b'], ['a', 'y']])

    def test_uncertainty_groups_all_without_inventing_conflicts(self):
        result = lexical_result(['a', 'b'], {'a': [], 'b': [], 'unknown': []}, ['unknown'])
        actual = self.split_graph(result, ['rust', 'rust'])
        self.assertEqual(actual['groups'], [['a', 'b']])
        self.assertEqual(actual['uncertain'], ['unknown'])
        self.assertEqual(actual['conflicts'], [])
        self.assertEqual(actual['parallel_limit'], 1)
        self.assertEqual(actual['engine'], 'rust')

    def test_engine_requires_every_preview_to_be_rust(self):
        result = lexical_result(['a', 'b'], {'a': [], 'b': []})
        for engines, expected in ((['rust', 'rust'], 'rust'),
                                  (['rust', 'python'], 'python'),
                                  (['python', 'rust'], 'python')):
            with self.subTest(engines=engines):
                self.assertEqual(self.split_graph(result, engines)['engine'], expected)

    def test_preview_errors_propagate(self):
        result = lexical_result(['a'], {'a': []})
        with patch.object(parallel_preview, 'preview', side_effect=RuntimeError('failed')):
            with self.assertRaisesRegex(RuntimeError, 'failed'):
                parallel_preview.split(result)


class RepoMapSplitTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.names = ['f%d.rs' % index for index in range(13)]
        for index, name in enumerate(self.names):
            (self.root / name).write_text('fn s%d() {}\n' % index, encoding='utf-8')
        self.scope = object()
        self.stack.enter_context(patch.object(repo_map, 'active', return_value=self.scope))
        self.allowed = self.stack.enter_context(patch.object(repo_map, 'allowed'))
        self.snapshot = self.stack.enter_context(patch.object(
            repo_map, 'snapshot', side_effect=lambda root, names: {
                name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}))
        self.stack.enter_context(patch.object(
            repo_map, 'rank', side_effect=lambda graph, roots, sizes, budget: list(roots)))

        def require(condition, message):
            if not condition:
                raise ValueError(message)

        self.stack.enter_context(patch.object(repo_map, 'require', side_effect=require))

    def args(self, flag=None, required=1, total=2):
        return ([flag] if flag else []) + [str(self.root), '100000'] + self.names[:required] + [
            '--'] + self.names[required:total]

    def test_old_no_flag_exact_result(self):
        actual = repo_map.command(self.args())
        names = self.names[:2]
        self.assertEqual(actual, dict(
            state='advisory', model_calls=0, method='lexical',
            source_sha256={name: hashlib.sha256((self.root / name).read_bytes()).hexdigest()
                           for name in names},
            required=names[:1], selected=names[:1],
            selected_bytes=len((self.root / names[0]).read_bytes()), budget_bytes=100000,
            uncertain=[], review_before_omitting=names[1:],
            edges={name: [] for name in names}, symbols={names[0]: ['s0'], names[1]: ['s1']}))
        self.allowed.assert_called_once_with(self.root, self.scope)

    def test_old_impact_exact_compact_result(self):
        baseline = repo_map.command(self.args())
        impact = dict(engine='rust', direct_dependents=[], indirect_dependents=[])
        with patch('impact_preview.preview', return_value=impact) as preview:
            actual = repo_map.command(self.args('--impact'))
        expected = {key: baseline[key] for key in (
            'state', 'model_calls', 'method', 'source_sha256', 'required',
            'uncertain', 'selected', 'review_before_omitting')}
        expected.update(dispatchable=False, **impact)
        self.assertEqual(actual, expected)
        preview.assert_called_once_with(baseline['edges'], baseline['required'])

    def test_split_reuses_existing_result_and_hashes(self):
        baseline = repo_map.command(self.args())
        marker = object()
        with patch.object(parallel_preview, 'split', return_value=marker) as split:
            self.assertIs(repo_map.command(self.args('--split')), marker)
        split.assert_called_once_with(baseline)
        self.assertEqual(self.snapshot.call_count, 2)

    def test_split_uses_actual_lexical_reverse_edges(self):
        (self.root / self.names[1]).write_text('fn s1() { s0(); }\n', encoding='utf-8')
        actual = ParallelPreviewTests().split_graph(repo_map.command(self.args(required=2)))
        self.assertEqual(actual['groups'], [self.names[:2]])
        with patch.object(parallel_preview, 'preview', return_value=dict(
                engine='rust', direct_dependents=[self.names[1]], indirect_dependents=[])):
            actual = repo_map.command(self.args('--split'))
        self.assertEqual(actual['groups'], [[self.names[0]]])
        self.assertEqual(actual['required'], [self.names[0]])

    def test_split_minimum_and_maximum_limits(self):
        impact = dict(engine='rust', direct_dependents=[], indirect_dependents=[])
        with patch.object(parallel_preview, 'preview', return_value=impact) as preview:
            minimum = repo_map.command(self.args('--split', required=1, total=1))
            self.assertEqual(minimum['groups'], [[self.names[0]]])
            self.assertEqual(minimum['parallel_limit'], 1)
            preview.reset_mock()
            maximum = repo_map.command(self.args('--split', required=8, total=12))
            self.assertEqual(maximum['groups'], [[name] for name in self.names[:8]])
            self.assertEqual(maximum['parallel_limit'], 2)
            self.assertEqual(len(maximum['source_sha256']), 12)
            self.assertEqual(preview.call_count, 8)

    def test_split_rejects_empty_excess_and_duplicate_targets(self):
        for required, total in ((0, 1), (9, 9), (1, 13)):
            with self.subTest(required=required, total=total), self.assertRaises(ValueError):
                repo_map.command(self.args('--split', required, total))
        args = self.args('--split')
        args[-1] = self.names[0]
        with self.assertRaisesRegex(ValueError, 'duplicate path'):
            repo_map.command(args)

    def test_split_limits_do_not_leak_to_existing_modes(self):
        self.assertEqual(len(repo_map.command(self.args(required=9, total=13))['required']), 9)
        with patch('impact_preview.preview', return_value={}):
            self.assertEqual(len(repo_map.command(self.args('--impact', 9, 12))['required']), 9)
        with self.assertRaisesRegex(ValueError, 'impact preview requires'):
            repo_map.command(self.args('--impact', 1, 13))
