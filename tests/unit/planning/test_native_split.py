"""Exercise the Python bridge with a mocked, independently encoded ABI."""
import copy
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock


class NativeSplitTests(unittest.TestCase):
    def setUp(self):
        self.engine = 'python'
        impact = types.ModuleType('impact_preview')
        self.preview = mock.Mock(side_effect=self._preview)
        impact.preview = self.preview
        self.native = types.ModuleType('native_metrics')
        self.native.call = mock.Mock(side_effect=self._native)
        modules = mock.patch.dict(sys.modules, {
            'impact_preview': impact, 'native_metrics': self.native})
        modules.start()
        self.addCleanup(modules.stop)
        path = (Path(__file__).resolve().parents[3]
                / 'wave/planning/code_graph/parallel_preview.py')
        spec = importlib.util.spec_from_file_location('split_under_test', path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.result = self._result({
            'shared': ['left', 'right'], 'alone': [], 'right': [],
            'leaf': ['shared'], 'left': []}, ['right', 'alone', 'left'])

    @staticmethod
    def _result(edges, targets, uncertain=()):
        return dict(edges=edges, required=list(targets), uncertain=list(uncertain),
                    source_sha256={'source.py': 'digest'})

    @staticmethod
    def _reach(edges, target):
        seen, pending = {target}, [target]
        while pending:
            dependency = pending.pop()
            for user, dependencies in edges.items():
                if dependency in dependencies and user not in seen:
                    seen.add(user)
                    pending.append(user)
        return seen

    def _preview(self, edges, targets):
        self.assertEqual(len(targets), 1)
        target = targets[0]
        direct = {user for user, dependencies in edges.items()
                  if target in dependencies}
        return dict(direct_dependents=direct,
                    indirect_dependents=self._reach(edges, target) - direct - {target},
                    engine=self.engine)

    def _native(self, symbol, n, k, *words):
        self.assertEqual(symbol, 'ccc_code_split')
        self.assertEqual(len(words), 3)
        self.assertTrue(1 <= n <= 12 and 1 <= k <= min(8, n))
        for word in words:
            self.assertTrue(0 <= word < (1 << 48))
        edges = {}
        for index in range(12):
            row = (words[index // 4] >> ((index % 4) * 12)) & 4095
            if index >= n:
                self.assertEqual(row, 0)
                continue
            self.assertEqual(row >> n, 0)
            self.assertEqual(row & (1 << index), 0)
            edges[index] = [node for node in range(n) if row & (1 << node)]
        footprints = [self._reach(edges, target) for target in range(k)]
        adjacency = {index: [] for index in range(k)}
        packed, bit = 0, 0
        for left in range(k):
            for right in range(left + 1, k):
                if footprints[left] & footprints[right]:
                    packed |= 1 << bit
                    adjacency[left].append(right)
                    adjacency[right].append(left)
                bit += 1
        for index in range(k):
            packed |= min(self._reach(adjacency, index)) << (28 + 3 * index)
        return packed

    def _expected(self, engine='python', uncertain=()):
        targets = ['right', 'alone', 'left']
        return dict(
            state='advisory', dispatchable=False, model_calls=0, method='lexical',
            source_sha256={'source.py': 'digest'}, required=targets,
            uncertain=list(uncertain),
            groups=[targets[:]] if uncertain else [['right', 'left'], ['alone']],
            parallel_limit=1 if uncertain else 2,
            conflicts=[['right', 'left']], engine=engine)

    def test_valid_native_and_target_first_packing(self):
        output = self.module.split(self.result)
        self.assertEqual(output, self._expected('rust'))
        self.native.call.assert_called_once_with(
            'ccc_code_split', 5, 3, 5 << 36, 8, 0)
        self.assertEqual(self.preview.call_args_list, [
            mock.call(self.result['edges'], [target])
            for target in self.result['required']])

    def test_preview_import_remains_patchable(self):
        with mock.patch.object(self.module, 'preview', wraps=self._preview) as preview:
            self.module.split(self.result)
            self.assertEqual(preview.call_args_list, [
                mock.call(self.result['edges'], [target])
                for target in self.result['required']])
        self.preview.assert_not_called()

    def test_invalid_results_preserve_entire_legacy_output(self):
        class IntegerSubclass(int):
            pass

        valid = 2 | (1 << 31)
        invalid = [None, True, False, float(valid), IntegerSubclass(valid), -1,
                   valid ^ 1, valid ^ (1 << 31), valid | (2 << 28),
                   valid | (1 << 34), valid | (1 << 27),
                   valid | (1 << 37), valid | (1 << 63)]
        self.native.call.side_effect = None
        for value in invalid:
            with self.subTest(value=value):
                self.native.call.reset_mock()
                self.native.call.return_value = value
                self.assertEqual(self.module.split(self.result), self._expected())
                self.native.call.assert_called_once()

    def test_missing_module_and_missing_symbol(self):
        for module in (None, types.ModuleType('native_metrics')):
            with self.subTest(module=module):
                with mock.patch.dict(sys.modules, {'native_metrics': module}):
                    self.assertEqual(self.module.split(self.result), self._expected())

    def test_exception_preserves_reachability_engine(self):
        self.native.call.side_effect = RuntimeError('ABI unavailable')
        self.assertEqual(self.module.split(self.result), self._expected())
        self.engine = 'rust'
        self.assertEqual(self.module.split(self.result), self._expected('rust'))
        self.assertEqual(self.native.call.call_count, 2)

    def test_transitive_conflict_component(self):
        result = self._result({'a': [], 'b': [], 'c': [],
                               'ab': ['a', 'b'], 'bc': ['b', 'c']}, ['a', 'b', 'c'])
        output = self.module.split(result)
        self.assertEqual(output['conflicts'], [['a', 'b'], ['b', 'c']])
        self.assertEqual(output['groups'], [['a', 'b', 'c']])
        self.assertEqual(output['engine'], 'rust')

    def test_uncertainty_is_applied_after_native_validation(self):
        self.result['uncertain'] = ['maybe']
        self.assertEqual(self.module.split(self.result), self._expected('rust', ['maybe']))
        self.native.call.assert_called_once()
        self.native.call.side_effect = None
        self.native.call.return_value = 2
        self.assertEqual(self.module.split(self.result), self._expected('python', ['maybe']))

    def test_single_node(self):
        result = self._result({'a': []}, ['a'])
        output = self.module.split(result)
        self.assertEqual(output['groups'], [['a']])
        self.assertEqual(output['conflicts'], [])
        self.assertEqual(output['engine'], 'rust')
        self.native.call.assert_called_once_with('ccc_code_split', 1, 1, 0, 0, 0)

    def test_twelve_nodes_eight_targets_all_rows_and_pair_bits(self):
        names = ['n' + str(index) for index in range(12)]
        edges = {names[index]: names[:index] for index in reversed(range(12))}
        targets = names[7::-1]
        output = self.module.split(self._result(edges, targets))
        order = targets + names[11:7:-1]
        words = [0, 0, 0]
        for index, name in enumerate(order):
            row = sum(1 << order.index(dependency) for dependency in edges[name])
            words[index // 4] |= row << ((index % 4) * 12)
        self.native.call.assert_called_once_with('ccc_code_split', 12, 8, *words)
        self.assertEqual(output['groups'], [targets])
        self.assertEqual(len(output['conflicts']), 28)
        self.assertEqual(output['engine'], 'rust')

    def test_eight_isolated_targets_have_minimum_labels(self):
        targets = ['n' + str(index) for index in range(8)]
        result = self._result({name: [] for name in reversed(targets)}, targets)
        output = self.module.split(result)
        self.assertEqual(output['groups'], [[name] for name in targets])
        self.assertEqual(output['conflicts'], [])
        self.assertEqual(output['engine'], 'rust')

    def test_outside_native_limits_uses_legacy(self):
        for n, k in ((0, 0), (1, 0), (13, 1), (9, 9)):
            with self.subTest(n=n, k=k):
                targets = ['n' + str(index) for index in range(n)]
                result = self._result({name: [] for name in targets}, targets[:k])
                output = self.module.split(result)
                self.assertEqual(output['groups'], [[name] for name in targets[:k]])
                self.assertEqual(output['engine'], 'python' if k else 'rust')
        self.native.call.assert_not_called()

    def test_unrepresentable_graph_uses_legacy(self):
        for dependencies in (['right'], ['outside']):
            with self.subTest(dependencies=dependencies):
                result = copy.deepcopy(self.result)
                result['edges']['right'] = dependencies
                self.assertEqual(self.module.split(result), self._expected())
        self.native.call.assert_not_called()

    def test_no_input_mutation_or_output_aliases(self):
        before = copy.deepcopy(self.result)
        output = self.module.split(self.result)
        self.assertEqual(self.result, before)
        output['source_sha256']['source.py'] = 'changed'
        output['required'].append('extra')
        output['uncertain'].append('extra')
        output['groups'][0].append('extra')
        self.assertEqual(self.result, before)


if __name__ == '__main__':
    unittest.main()
