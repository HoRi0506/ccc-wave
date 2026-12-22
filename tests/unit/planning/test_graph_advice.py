import copy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import graph_advice
import grouping

UNAVAILABLE = dict(state='unavailable', dispatchable=False, model_calls=0)


def make_node(index, **changes):
    worker = dict(worker=dict(id='w'), reviewer=dict(id='r'))
    return dict(dict(id='t%d' % index, kind='implement', size='small', selected=1,
                     files=['src/f%d.py' % index], done='done', depends_on=[],
                     candidates=[worker], skills=['code-graph']), **changes)


def fake_pairs(sizes, limit):
    return [(0, 1)] if len(sizes) > 1 else []


def fake_split(request):
    targets = request['required']
    return dict(groups=[[name] for name in targets], conflicts=[],
                parallel_limit=min(2, len(targets)), method='lexical',
                engine='python', state='advisory', model_calls=0, dispatchable=False,
                source_sha256=request['source_sha256'], required=targets,
                uncertain=request['uncertain'])


class RealSplitTest(unittest.TestCase):
    def test_real_split_passes_and_method_is_exact(self):
        from parallel_preview import split
        targets = ['a.py', 'b.py']
        hashes = {'a.py': 'a' * 64, 'b.py': 'b' * 64}
        result = split(dict(edges={'a.py': [], 'b.py': []}, required=targets,
                            source_sha256=hashes, uncertain=[]))
        graph_advice._check(result, targets, hashes, [])
        self.assertEqual(result['method'], 'lexical')
        missing = {key: result[key] for key in result if key != 'method'}
        for bad in (missing, dict(result, method='other'), dict(result, method=None)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                graph_advice._check(bad, targets, hashes, [])


class GraphAdviceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plan = dict(root=folder.name)
        self.root = Path(folder.name).resolve()
        self.analyze = object()
        self.scope = object()
        # The real allowed() returns None on success and raises on denial.
        self.allowed = Mock(return_value=None)
        self.snapshot = Mock(side_effect=lambda root, names: {n: 'h:' + n for n in names})
        self.edges = Mock(return_value=({}, [], 3))
        self.split = Mock(side_effect=fake_split)
        patcher = patch.dict(sys.modules, dict(
            session_scope=SimpleNamespace(allowed=self.allowed, active=lambda: self.scope),
            symbol_preview=SimpleNamespace(snapshot=self.snapshot),
            graph_cache=SimpleNamespace(edges=self.edges),
            repo_map=SimpleNamespace(analyze=self.analyze),
            parallel_preview=SimpleNamespace(split=self.split),
            flow=SimpleNamespace(budget=lambda clean, roles: 10 + len(roles))))
        patcher.start()
        self.addCleanup(patcher.stop)

    def preview(self, nodes):
        compiled = (dict(table=dict(nodes=nodes, max_calls=9)),
                    dict(tasks=[dict(question='q') for _ in nodes]),
                    ['role'] * 4, {node['files'][0]: 'x' for node in nodes})
        with patch.object(grouping, 'compile_plan', return_value=compiled):
            with patch.object(grouping, 'pair_indices', side_effect=fake_pairs):
                return grouping.preview(self.plan)

    def unavailable(self, nodes):
        self.assertEqual(graph_advice.advise(self.plan, nodes), UNAVAILABLE)

    def test_legacy_output_is_exact_without_skill(self):
        empty = [make_node(i, skills=[]) for i in range(2)]
        absent = copy.deepcopy(empty)
        for node in absent:
            del node['skills']
        for nodes in (empty, absent):
            with patch.object(graph_advice, 'advise') as advise:
                result = self.preview(nodes)
            advise.assert_not_called()
            self.assertEqual(result, dict(
                state='consider_grouping', pairs=[['t0', 't1']], max_calls=9,
                hypothetical_max_calls=12, model_calls=0, dispatchable=False))

    def test_graph_is_only_an_added_key(self):
        nodes = [make_node(i) for i in range(2)]
        before = copy.deepcopy((self.plan, nodes))
        result = self.preview(nodes)
        self.assertEqual((self.plan, nodes), before)
        graph = result.pop('graph')
        self.assertEqual(result, self.preview([make_node(i, skills=[]) for i in range(2)]))
        targets = ['src/f0.py', 'src/f1.py']
        hashes = {name: 'h:' + name for name in targets}
        self.assertEqual(graph, dict(
            groups=[[name] for name in targets], parallel_limit=2, conflicts=[],
            engine='python', state='advisory', model_calls=0, dispatchable=False,
            source_sha256=hashes, required=targets, uncertain=[], cache_hits=3,
            method='lexical', task_groups=[['t0'], ['t1']], linked=False))

    def test_one_skilled_node_enables_advice(self):
        result = self.preview([make_node(0, skills=[]), make_node(1)])
        self.assertEqual(result['graph']['state'], 'advisory')
        self.assertEqual((result['state'], result['pairs']), ('keep_split', []))

    def test_failure_keeps_legacy_fields(self):
        self.edges.side_effect = RuntimeError('secret detail')
        result = self.preview([make_node(0), make_node(1)])
        self.assertEqual(result.pop('graph'), UNAVAILABLE)
        self.assertEqual(result['pairs'], [['t0', 't1']])

    def test_names_order_and_call_arguments(self):
        nodes = [make_node(0, tests=['a', 'src/f1.py'], context=['b']),
                 make_node(1, tests=['b', 'c'], context=['a'])]
        names = ['src/f0.py', 'src/f1.py', 'a', 'b', 'c']
        hashes = {name: 'h:' + name for name in names}
        graph_advice.advise(self.plan, nodes)
        self.edges.assert_called_once_with(self.root, names, hashes, self.analyze)
        self.split.assert_called_once_with(dict(
            edges={}, required=names[:2], uncertain=[], source_sha256=hashes))
        self.assertEqual(self.snapshot.call_count, 2)
        self.snapshot.assert_called_with(self.root, names)
        self.allowed.assert_called_with(self.root, self.scope)

    def test_dependencies_are_flagged_and_group_order_is_kept(self):
        self.split.side_effect = lambda request: dict(
            fake_split(request), groups=[['src/f1.py', 'src/f0.py']],
            parallel_limit=1, conflicts=[['src/f0.py', 'src/f1.py']])
        result = graph_advice.advise(
            self.plan, [make_node(0), make_node(1, depends_on=['t0'])])
        self.assertIs(result['linked'], True)
        self.assertEqual(result['task_groups'], [['t1', 't0']])

    def test_target_boundaries(self):
        for count in (1, 8):
            result = graph_advice.advise(self.plan, [make_node(i) for i in range(count)])
            self.assertEqual(len(result['task_groups']), count)
        self.snapshot.reset_mock()
        for count in (0, 9):
            self.unavailable([make_node(i) for i in range(count)])
        self.snapshot.assert_not_called()

    def test_total_name_boundary(self):
        extra = ['e%d' % i for i in range(12)]
        result = graph_advice.advise(self.plan, [make_node(0, context=extra[:11])])
        self.assertEqual(len(result['source_sha256']), 12)
        self.unavailable([make_node(0, context=extra)])

    def test_invalid_shapes(self):
        cases = [[make_node(0, files=[])], [make_node(0, files=list('abcdefghi'))],
                 [make_node(0), make_node(1, files=['src/f0.py'])],
                 [make_node(0, files='a')], [make_node(0, tests='abc')],
                 [make_node(0, context=[None])], [make_node(0, files=[''])]]
        for nodes in cases:
            with self.subTest(nodes=nodes):
                self.unavailable(nodes)
        self.snapshot.assert_not_called()

    def test_missing_root(self):
        for plan in ({}, dict(root=str(self.root / 'absent'))):
            self.assertEqual(graph_advice.advise(plan, [make_node(0)]), UNAVAILABLE)

    def test_scope_denied_before_or_after(self):
        for denial in (ValueError('outside this session selection'), False):
            with self.subTest(denial=denial):
                for mock in (self.allowed, self.snapshot, self.split):
                    mock.reset_mock()
                self.allowed.side_effect = [denial]
                self.unavailable([make_node(0)])
                self.assertEqual(self.allowed.call_count, 1)
                self.snapshot.assert_not_called()
                self.allowed.side_effect = [None, denial]
                self.unavailable([make_node(0)])
                self.assertEqual(self.allowed.call_count, 3)
                self.snapshot.assert_called_once()
                self.split.assert_called_once()

    def test_stale_or_incomplete_snapshot(self):
        self.snapshot.side_effect = [{'src/f0.py': 'old'}, {'src/f0.py': 'new'}]
        self.unavailable([make_node(0)])
        self.split.assert_called_once()
        self.snapshot.side_effect = [{}]
        self.unavailable([make_node(0)])

    def test_missing_cache_module(self):
        with patch.dict(sys.modules, {'graph_cache': None}):
            self.unavailable([make_node(0)])

    def test_invalid_cache_hits(self):
        for hits in (-1, True, None):
            with self.subTest(hits=hits):
                self.edges.return_value = ({}, [], hits)
                self.unavailable([make_node(0)])

    def assert_rejected(self, nodes, changes):
        self.assertEqual(graph_advice.advise(self.plan, nodes)['state'], 'advisory')
        for change in changes:
            with self.subTest(change=change):
                self.split.side_effect = lambda request: dict(fake_split(request), **change)
                self.unavailable(nodes)

    def test_mismatched_split_is_rejected(self):
        self.assert_rejected([make_node(0), make_node(1)], [
            dict(groups=[]), dict(groups=[['src/f0.py']], parallel_limit=1),
            dict(groups=[['src/f0.py'], ['src/f1.py'], []]),
            dict(groups=[['src/f0.py'], ['src/f0.py']]),
            dict(parallel_limit=3), dict(conflicts=[['src/f0.py', 'other']]),
            dict(conflicts=[['src/f0.py', 'src/f0.py']]), dict(method='other'),
            dict(engine='other'), dict(state='ready'), dict(model_calls=1),
            dict(dispatchable=True), dict(source_sha256={}),
            dict(required=[]), dict(uncertain=['x']), dict(extra=1)])

    def test_malformed_split_types_are_rejected(self):
        # One-letter targets make a bare string look like a list of names.
        self.assert_rejected([make_node(0, files=['a']), make_node(1, files=['b'])], [
            dict(groups=['ab'], parallel_limit=1), dict(groups=['a', 'b']),
            dict(groups=(['a'], ['b'])), dict(groups=[('a',), ('b',)]),
            dict(groups=[['a'], [1]]), dict(groups=None),
            dict(conflicts=['ab']), dict(conflicts=(['a', 'b'],)),
            dict(conflicts=[('a', 'b')]), dict(conflicts=[['a']]),
            dict(conflicts=None), dict(parallel_limit=2.0),
            dict(groups=[['a', 'b']], parallel_limit=True),
            dict(model_calls=False), dict(model_calls=0.0), dict(dispatchable=0)])


if __name__ == '__main__':
    unittest.main()
