"""Offline graph enrichment invariants; imports match the installed flat layout."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from worker_graph import HINT_HEADER, QUESTION_LIMIT, SKILL_RESERVE, enrich


def task(candidates=None):
    return {'id': 'work', 'kind': 'implement', 'size': 'small',
            'question': 'Update the required source.', 'files': ['root.py'],
            'skills': ['code-graph'],
            'graph_candidates': ['a.py'] if candidates is None else candidates}


def graph_for(item):
    paths = item['files'] + item['graph_candidates']
    return {'source_sha256': {path: 'a' * 64 for path in paths},
            'edges': {path: [] for path in paths}, 'uncertain': [],
            'symbols': {path: ['Symbol'] for path in paths}}


def summary(question):
    return json.loads(question.split(HINT_HEADER, 1)[1][:-1])


class WorkerGraphTests(unittest.TestCase):
    def run_enrich(self, item, graph, **kwargs):
        with patch('repo_map.command', return_value=graph) as command:
            result = enrich([item], '/project', **kwargs)
        command.assert_called_once_with(
            ['/project', '2097152', *item['files'], '--', *item['graph_candidates']])
        return result

    def test_absent_is_exact_noop_including_legacy(self):
        item = task()
        del item['graph_candidates']
        items = [item]
        with patch('repo_map.command') as command:
            for legacy in (False, True):
                prepared, bindings = enrich(items, '/project', legacy=legacy)
                self.assertIs(prepared, items)
                self.assertEqual(bindings, [])
        command.assert_not_called()

    def test_transitive_undirected_cycles_and_uncertainty(self):
        item = task(['a.py', 'b.py', 'c.py', 'd.py', 'e.py', 'unused.py'])
        graph = graph_for(item)
        graph['edges']['a.py'] = ['root.py', 'b.py']
        graph['edges']['b.py'] = ['c.py']
        graph['edges']['c.py'] = ['a.py']
        graph['edges']['e.py'] = ['d.py']
        graph['uncertain'] = ['d.py']
        original, original_graph = deepcopy(item), deepcopy(graph)
        prepared, bindings = self.run_enrich(item, graph)
        payload = summary(prepared[0]['question'])
        self.assertEqual([row['path'] for row in payload['candidates']],
                         ['a.py', 'b.py', 'c.py', 'd.py', 'e.py'])
        self.assertEqual(payload['omitted'], 1)
        self.assertEqual(payload['uncertain'], 1)
        self.assertEqual(item, original)
        self.assertEqual(graph, original_graph)
        self.assertIsNot(prepared[0], item)
        self.assertEqual(prepared[0]['files'], ['root.py'])
        self.assertNotIn('context', prepared[0])
        self.assertEqual(bindings[0]['source_sha256'], graph['source_sha256'])
        self.assertEqual(bindings[0]['question'], prepared[0]['question'])
        self.assertTrue(prepared[0]['question'].isprintable())

    def test_more_than_twelve_and_maximum_candidates(self):
        for count in (13, 120):
            with self.subTest(count=count):
                item = task(['p%03d.py' % index for index in range(count)])
                graph = graph_for(item)
                graph['edges']['root.py'] = item['graph_candidates'][:]
                prepared, _ = self.run_enrich(item, graph)
                question = prepared[0]['question']
                payload = summary(question)
                self.assertGreater(len(payload['candidates']), 12)
                self.assertEqual(len(payload['candidates']) + payload['omitted'], count)
                self.assertLessEqual(len(question), QUESTION_LIMIT - SKILL_RESERVE)
                self.assertTrue(question.startswith(item['question'] + HINT_HEADER))
                self.assertTrue(question.isprintable())

    def test_bounded_symbols_and_hidden_source_drift(self):
        item = task(['a.py', 'b.py'])
        graph = graph_for(item)
        graph['edges']['root.py'] = ['a.py', 'b.py']
        graph['symbols']['b.py'] = ['x' * 5000]
        prepared, binding = self.run_enrich(item, graph)
        self.assertEqual(summary(prepared[0]['question'])['omitted'], 1)
        changed = deepcopy(graph)
        changed['source_sha256']['b.py'] = 'b' * 64
        again, changed_binding = self.run_enrich(item, changed)
        self.assertEqual(prepared, again)
        self.assertNotEqual(binding, changed_binding)
        item['question'] += ' Preserve behavior.'
        _, question_binding = self.run_enrich(item, graph)
        self.assertNotEqual(binding, question_binding)

    def test_advisory_keys_and_deterministic_printable_json(self):
        item = task(['b.py', 'a.py'])
        graph = graph_for(item)
        graph.update(state='ready', model_calls=0, method='offline',
                     required=['root.py'], selected=item['graph_candidates'],
                     selected_bytes=10, budget_bytes=2097152,
                     review_before_omitting=True)
        graph['edges']['root.py'] = ['b.py', 'a.py']
        graph['symbols']['a.py'] = ['z', 'a', 'z', 'line\nbreak', '\u2603']
        prepared, bindings = self.run_enrich(item, graph)
        reordered = deepcopy(graph)
        reordered['source_sha256'] = dict(reversed(list(graph['source_sha256'].items())))
        reordered['edges']['root.py'].reverse()
        reordered['symbols']['a.py'].reverse()
        self.assertEqual((prepared, bindings), self.run_enrich(item, reordered))
        self.assertTrue(prepared[0]['question'].isprintable())
        self.assertEqual(summary(prepared[0]['question'])['candidates'][0]['symbols'],
                         sorted(set(graph['symbols']['a.py'])))

    def test_context_and_tests_accept_empty_or_disjoint_paths(self):
        for field in ('context', 'tests'):
            for count in (0, 128):
                with self.subTest(field=field, count=count):
                    item = task()
                    item[field] = ['helper%d.py' % i for i in range(count)]
                    original = deepcopy(item)
                    graph = graph_for(item)
                    prepared, bindings = self.run_enrich(item, graph)
                    self.assertEqual(item, original)
                    self.assertEqual(prepared[0][field], original[field])
                    self.assertEqual(bindings[0]['source_sha256'],
                                     graph['source_sha256'])

    def test_invalid_opt_ins_fail_before_reading(self):
        changes = [
            {'graph_candidates': []}, {'graph_candidates': 'a.py'},
            {'graph_candidates': ['a.py', 'a.py']},
            {'graph_candidates': ['root.py']}, {'graph_candidates': ['../a.py']},
            {'graph_candidates': ['/a.py']}, {'graph_candidates': ['a//b.py']},
            {'graph_candidates': ['a/./b.py']}, {'graph_candidates': ['a\\b.py']},
            {'graph_candidates': ['bad\n.py']}, {'graph_candidates': [None]},
            {'graph_candidates': ['p%d.py' % i for i in range(121)]},
            {'skills': 'code-graph'}, {'skills': []}, {'skills': [None, 'code-graph']},
            {'create': False}, {'create': None}, {'workbench': False},
            {'kind': 'workbench'}, {'mode': 'workbench'},
            {'files': []}, {'files': ['root.py', 'root.py']},
            {'files': ['r%d.py' % i for i in range(128)]},
            {'question': None}, {'question': 'bad\nquestion'},
            {'question': ''}, {'question': '   '},
        ]
        for field in ('context', 'tests'):
            changes.extend({field: value} for value in (
                ['a.py'], 'helper.py', None, {}, [None],
                ['helper.py', 'helper.py'], ['../helper.py'], ['/helper.py'],
                ['a//helper.py'], ['a/./helper.py'], ['a\\helper.py'],
                ['bad\n.py'], [''], ['helper%d.py' % i for i in range(129)]))
        with patch('repo_map.command') as command:
            for change in changes:
                with self.subTest(change=change):
                    item = task()
                    item.update(change)
                    original = deepcopy(item)
                    with self.assertRaises(ValueError):
                        enrich([item], '/project')
                    self.assertEqual(item, original)
            with self.assertRaises(ValueError):
                enrich([task()], '/project', legacy=True)
        command.assert_not_called()

    def test_unknown_or_incomplete_graph_shapes_rejected(self):
        item = task()
        valid = graph_for(item)
        invalid = [None, [], {}]
        for field in ('source_sha256', 'edges', 'symbols', 'uncertain'):
            missing = deepcopy(valid)
            del missing[field]
            invalid.append(missing)
        changes = [
            ('source_sha256', {'root.py': 'a' * 64}),
            ('source_sha256', {'root.py': 'A' * 64, 'a.py': 'a' * 64}),
            ('source_sha256', {'root.py': 12, 'a.py': 'a' * 64}),
            ('edges', {'root.py': [], 'a.py': ['outside.py']}),
            ('edges', {'root.py': [], 'a.py': 'root.py'}),
            ('edges', {'root.py': []}),
            ('symbols', {'root.py': [], 'a.py': [{'name': 'x'}]}),
            ('symbols', {'root.py': [], 'a.py': 'Symbol'}),
            ('symbols', {'root.py': []}),
            ('uncertain', 'a.py'), ('uncertain', ['outside.py']),
            ('uncertain', [None]), ('uncertain', ['a.py', 'a.py']),
        ]
        for key, value in changes:
            changed = deepcopy(valid)
            changed[key] = value
            invalid.append(changed)
        for graph in invalid:
            with self.subTest(graph=graph):
                with patch('repo_map.command', return_value=graph):
                    with self.assertRaises(ValueError):
                        enrich([item], '/project')

    def test_no_question_truncation_and_read_failure_propagates(self):
        item = task()
        item['question'] = 'q' * (QUESTION_LIMIT - SKILL_RESERVE)
        original = deepcopy(item)
        with self.assertRaises(ValueError):
            self.run_enrich(item, graph_for(item))
        self.assertEqual(item, original)
        with patch('repo_map.command', side_effect=ValueError('source unavailable')):
            with self.assertRaisesRegex(ValueError, 'source unavailable'):
                enrich([task()], '/project')


if __name__ == '__main__':
    unittest.main()
