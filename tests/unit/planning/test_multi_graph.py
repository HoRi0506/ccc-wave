"""Multi-file task advice, checked against the real parallel_preview.split."""
import copy
import hashlib
import tempfile
import unittest
from unittest.mock import Mock, patch

import graph_advice
from parallel_preview import split

UNAVAILABLE = dict(state='unavailable', dispatchable=False, model_calls=0)


def digests(root, names):
    return {name: hashlib.sha256(name.encode()).hexdigest() for name in names}


def make_nodes(*owned):
    return [dict(id='t%d' % index, files=list(files), tests=[], context=[], depends_on=[])
            for index, files in enumerate(owned)]


class MultiGraphTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plan = dict(root=folder.name)
        self.links = {}
        self.uncertain = []
        # The real allowed() returns None on success and raises on denial.
        self.allowed = Mock(return_value=None)
        self.snapshot = Mock(side_effect=digests)
        self.edges = Mock(side_effect=self.fake_edges)
        for target, mock in (('session_scope.allowed', self.allowed),
                             ('session_scope.active', Mock(return_value=None)),
                             ('symbol_preview.snapshot', self.snapshot),
                             ('graph_cache.edges', self.edges)):
            patcher = patch(target, mock)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_edges(self, root, names, hashes, analyze):
        return self.graph(names), list(self.uncertain), 0

    def graph(self, names):
        return {name: list(self.links.get(name, [])) for name in names}

    def advise(self, nodes):
        """Return advice after checking the rules that hold for every result."""
        before = copy.deepcopy(nodes)
        result = graph_advice.advise(self.plan, nodes)
        self.assertEqual(nodes, before)
        self.assertEqual(result['state'], 'advisory')
        self.assertIs(result['dispatchable'], False)
        self.assertEqual(result['model_calls'], 0)
        targets = [name for node in nodes for name in node['files']]
        names = list(result['source_sha256'])
        direct = split(dict(edges=self.graph(names), required=targets,
                            uncertain=list(self.uncertain),
                            source_sha256=digests(None, names)))
        for key in graph_advice.FIELDS - {'parallel_limit'}:
            self.assertEqual(result[key], direct[key], key)
        tasks = [task for group in result['task_groups'] for task in group]
        self.assertEqual(sorted(tasks), sorted(node['id'] for node in nodes))
        self.assertEqual(result['parallel_limit'], min(2, len(result['task_groups'])))
        return result

    def unavailable(self, nodes):
        self.assertEqual(graph_advice.advise(self.plan, nodes), UNAVAILABLE)

    def test_disjoint_tasks_stay_separate(self):
        result = self.advise(make_nodes(['a.py', 'b.py'], ['c.py', 'd.py']))
        self.assertEqual(result['groups'], [['a.py'], ['b.py'], ['c.py'], ['d.py']])
        self.assertEqual(result['conflicts'], [])
        self.assertEqual(result['task_groups'], [['t0'], ['t1']])
        self.assertEqual(result['parallel_limit'], 2)
        self.assertIs(result['linked'], False)

    def test_conflict_through_second_file(self):
        self.links = {'b.py': ['c.py']}
        result = self.advise(make_nodes(['a.py', 'b.py'], ['c.py']))
        self.assertEqual(result['groups'], [['a.py'], ['b.py', 'c.py']])
        self.assertEqual([set(pair) for pair in result['conflicts']], [{'b.py', 'c.py'}])
        self.assertEqual(result['task_groups'], [['t0', 't1']])
        # Two file groups exist, but both belong to one task group.
        self.assertEqual(result['parallel_limit'], 1)

    def test_one_task_is_never_parallel_with_itself(self):
        result = self.advise(make_nodes(['a.py', 'b.py']))
        self.assertEqual(len(result['groups']), 2)
        self.assertEqual(result['task_groups'], [['t0']])
        self.assertEqual(result['parallel_limit'], 1)

    def test_ownership_chain_is_transitive(self):
        self.links = {'b.py': ['c.py'], 'd.py': ['e.py']}
        result = self.advise(make_nodes(['a.py', 'b.py'], ['c.py', 'd.py'], ['e.py']))
        self.assertEqual(result['groups'], [['a.py'], ['b.py', 'c.py'], ['d.py', 'e.py']])
        self.assertEqual(result['task_groups'], [['t0', 't1', 't2']])

    def test_late_task_bridges_earlier_groups(self):
        self.links = {'a.py': ['c.py'], 'b.py': ['d.py']}
        result = self.advise(make_nodes(['a.py'], ['b.py'], ['c.py', 'd.py']))
        self.assertEqual(result['task_groups'], [['t0', 't1', 't2']])

    def test_members_follow_task_order(self):
        # File groups list t2 before t1, but the task group must not.
        self.links = {'a.py': ['d.py'], 'b.py': ['c.py']}
        result = self.advise(make_nodes(['a.py', 'b.py'], ['c.py'], ['d.py']))
        self.assertEqual(result['task_groups'], [['t0', 't1', 't2']])

    def test_groups_follow_first_task(self):
        self.links = {'c.py': ['e.py']}
        result = self.advise(make_nodes(['a.py', 'b.py'], ['c.py'], ['d.py'], ['e.py']))
        self.assertEqual(result['task_groups'], [['t0'], ['t1', 't3'], ['t2']])
        self.assertEqual(result['parallel_limit'], 2)

    def test_uncertain_file_is_reported_and_projected(self):
        self.uncertain = ['b.py']
        nodes = make_nodes(['a.py', 'b.py'], ['c.py'], ['d.py'])
        result = self.advise(nodes)
        self.assertEqual(result['uncertain'], ['b.py'])
        owners = {name: node['id'] for node in nodes for name in node['files']}
        for group in result['groups']:
            tasks = {owners[name] for name in group}
            self.assertTrue(any(tasks <= set(item) for item in result['task_groups']))

    def test_declared_dependency_only_sets_linked(self):
        nodes = make_nodes(['a.py', 'b.py'], ['c.py'])
        nodes[1]['depends_on'] = ['t0']
        result = self.advise(nodes)
        self.assertIs(result['linked'], True)
        self.assertEqual(result['task_groups'], [['t0'], ['t1']])

    def test_eight_targets_pass_and_nine_fail(self):
        names = ['f%d.py' % index for index in range(9)]
        for cut in (1, 4):
            result = self.advise(make_nodes(names[:cut], names[cut:8]))
            self.assertEqual(result['required'], names[:8])
            self.assertEqual(result['task_groups'], [['t0'], ['t1']])
        self.assertEqual(self.advise(make_nodes(names[:8]))['task_groups'], [['t0']])
        self.snapshot.reset_mock()
        for owned in ([names], [names[:4], names[4:]], [names[:8], names[8:]]):
            with self.subTest(owned=owned):
                self.unavailable(make_nodes(*owned))
        self.snapshot.assert_not_called()

    def test_total_name_limit_still_applies(self):
        nodes = make_nodes(['f%d.py' % index for index in range(8)])
        nodes[0]['context'] = ['x%d.py' % index for index in range(4)]
        self.assertEqual(len(self.advise(nodes)['source_sha256']), 12)
        nodes[0]['tests'] = ['extra.py']
        self.unavailable(nodes)

    def test_duplicate_and_malformed_files_are_rejected(self):
        cases = ([['a.py', 'a.py']], [['a.py', 'b.py'], ['c.py', 'b.py']],
                 [['a.py', '']], [['a.py', None]], [['a.py', ['b.py']]],
                 [['a.py', 'b.py'], []])
        for owned in cases:
            with self.subTest(owned=owned):
                self.unavailable(make_nodes(*owned))
        self.snapshot.assert_not_called()

    def test_scope_denied_before_or_after(self):
        nodes = make_nodes(['a.py', 'b.py'], ['c.py'])
        denial = ValueError('outside this session selection')
        self.allowed.side_effect = [denial]
        self.unavailable(nodes)
        self.snapshot.assert_not_called()
        self.edges.assert_not_called()
        self.allowed.side_effect = [None, denial]
        self.unavailable(nodes)
        self.edges.assert_called_once()
        self.assertEqual(self.allowed.call_count, 3)

    def test_change_in_second_file_is_stale(self):
        names = ['a.py', 'b.py', 'c.py']
        first = digests(None, names)
        self.snapshot.side_effect = [first, dict(first, **{'b.py': '0' * 64})]
        self.unavailable(make_nodes(names[:2], names[2:]))
        self.assertEqual(self.snapshot.call_count, 2)


if __name__ == '__main__':
    unittest.main()
