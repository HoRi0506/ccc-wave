import unittest
from copy import deepcopy

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
from handoff import stages


class DictSubclass(dict):
    pass


class ListSubclass(list):
    pass


class StringSubclass(str):
    pass


class IntSubclass(int):
    pass


class StagesTests(unittest.TestCase):
    @staticmethod
    def parallel():
        return {
            'nodes': [
                {'id': 'a', 'depends_on': []},
                {'id': 'b', 'depends_on': []},
            ],
            'groups': [['a', 'b']],
        }

    def assert_valid(self, table, count, expected):
        before = deepcopy(table)
        result = stages(table, count)
        self.assertEqual(table, before)
        self.assertIs(type(result), list)
        for level in result:
            self.assertIs(type(level), list)
            for lane in level:
                self.assertIs(type(lane), int)
        self.assertEqual(result, expected)

    def assert_invalid(self, table, count=2):
        before = deepcopy(table)
        with self.assertRaises(ValueError):
            stages(table, count)
        self.assertEqual(table, before)

    def test_none_runs_all_lanes_in_parallel(self):
        self.assert_valid(None, 1, [[1]])
        self.assert_valid(None, 2, [[1, 2]])

    def test_single_lane(self):
        self.assert_valid({
            'nodes': [{'id': 'only', 'depends_on': []}],
            'groups': [['only']],
        }, 1, [[1]])

    def test_parallel_forward_and_reverse_orders(self):
        cases = [
            ([], [], [['a', 'b']], [[1, 2]]),
            ([], ['a'], [['a'], ['b']], [[1], [2]]),
            (['b'], [], [['b'], ['a']], [[2], [1]]),
        ]
        for first, second, groups, expected in cases:
            with self.subTest(groups=groups):
                self.assert_valid({
                    'nodes': [
                        {'id': 'a', 'depends_on': first},
                        {'id': 'b', 'depends_on': second},
                    ],
                    'groups': groups,
                }, 2, expected)

    def test_lane_numbers_follow_node_positions_not_ids(self):
        self.assert_valid({
            'nodes': [
                {'id': 'z', 'depends_on': []},
                {'id': 'a', 'depends_on': []},
            ],
            'groups': [['z', 'a']],
        }, 2, [[1, 2]])
        self.assert_valid({
            'nodes': [
                {'id': '2', 'depends_on': ['1']},
                {'id': '1', 'depends_on': []},
            ],
            'groups': [['1'], ['2']],
        }, 2, [[2], [1]])

    def test_ids_are_nonempty_exact_strings_without_normalization(self):
        for first, second in [(' ', '\t'), ('A', 'a'), ('한글', 'é')]:
            with self.subTest(ids=(first, second)):
                self.assert_valid({
                    'nodes': [
                        {'id': first, 'depends_on': [second]},
                        {'id': second, 'depends_on': []},
                    ],
                    'groups': [[second], [first]],
                }, 2, [[2], [1]])

    def test_extra_dictionary_fields_are_ignored(self):
        table = self.parallel()
        table['metadata'] = {'selected': 99, 'tags': [None, True, 1.5]}
        table['count'] = 99
        table['nodes'][0]['lane'] = 99
        table['nodes'][1]['metadata'] = {'depends_on': ['missing']}
        self.assert_valid(table, 2, [[1, 2]])

    def test_invalid_counts_including_bools_and_integer_subclasses(self):
        for count in [None, False, True, -1, 0, 3, 100, 1.0, 2.0,
                      '1', '2', [], {}, IntSubclass(1), IntSubclass(2)]:
            for table in [None, self.parallel()]:
                with self.subTest(count=repr(count), table=table):
                    self.assert_invalid(table, count)

    def test_invalid_top_level_tables_and_missing_fields(self):
        for table in [False, True, 1, 2.0, '', 'table', [], (), {},
                      {'nodes': []}, {'groups': []},
                      {'Nodes': [], 'Groups': []}]:
            with self.subTest(table=table):
                self.assert_invalid(table)

    def test_node_count_must_equal_count(self):
        for count, table in [
            (1, self.parallel()),
            (2, {'nodes': [{'id': 'a', 'depends_on': []}],
                 'groups': [['a']]}),
            (1, {'nodes': [], 'groups': []}),
            (2, {'nodes': [], 'groups': []}),
            (2, {'nodes': [{'id': name, 'depends_on': []}
                          for name in ['a', 'b', 'c']],
                 'groups': [['a', 'b', 'c']]}),
        ]:
            with self.subTest(count=count, table=table):
                self.assert_invalid(table, count)

    def test_nodes_and_groups_require_lists(self):
        for field in ['nodes', 'groups']:
            for value in [None, False, 1, 'a', {}, ()]:
                table = self.parallel()
                table[field] = value
                with self.subTest(field=field, value=value):
                    self.assert_invalid(table)

    def test_nodes_require_dictionaries_and_both_fields(self):
        for node in [None, False, 1, 'a', [], (), {}, {'id': 'a'},
                     {'depends_on': []}, {'name': 'a', 'dependencies': []}]:
            table = self.parallel()
            table['nodes'][0] = node
            with self.subTest(node=node):
                self.assert_invalid(table)

    def test_invalid_node_ids(self):
        for value in ['', None, False, True, 1, 1.0, [], {}]:
            table = self.parallel()
            table['nodes'][0]['id'] = value
            table['groups'][0][0] = deepcopy(value)
            with self.subTest(value=value):
                self.assert_invalid(table)

    def test_duplicate_node_ids(self):
        table = self.parallel()
        table['nodes'][1]['id'] = 'a'
        for groups in [[['a']], [['a', 'a']], [['a'], ['a']]]:
            table['groups'] = groups
            with self.subTest(groups=groups):
                self.assert_invalid(table)

    def test_dependencies_require_lists_of_known_unique_string_ids(self):
        for dependencies in [None, False, 1, 'a', {}, ('a',),
                             [None], [False], [1], [1.0], [[]], [{}],
                             [''], ['missing'], [' a'], ['a', 'a']]:
            table = self.parallel()
            table['nodes'][1]['depends_on'] = dependencies
            table['groups'] = [['a'], ['b']]
            with self.subTest(dependencies=dependencies):
                self.assert_invalid(table)

    def test_self_cycles_and_two_node_cycle(self):
        self.assert_invalid({
            'nodes': [{'id': 'a', 'depends_on': ['a']}],
            'groups': [['a']],
        }, 1)
        for first, second in [(['a'], []), ([], ['b']), (['b'], ['a'])]:
            for groups in [[], [['a', 'b']], [['a'], ['b']], [['b'], ['a']]]:
                with self.subTest(dependencies=(first, second), groups=groups):
                    self.assert_invalid({
                        'nodes': [
                            {'id': 'a', 'depends_on': first},
                            {'id': 'b', 'depends_on': second},
                        ],
                        'groups': groups,
                    })

    def test_malformed_empty_unknown_and_duplicate_groups(self):
        for groups in [[], [[]], [[], ['a', 'b']], [['a', 'b'], []],
                       ['ab'], [('a', 'b')], [{'a': 1, 'b': 2}], [None],
                       [['a']], [['a', 'missing']], [['a', 'b', 'missing']],
                       [['a', 'a']], [['a', 'b', 'b']],
                       [['a', 'b'], ['a']], [['a'], ['a', 'b']]]:
            table = self.parallel()
            table['groups'] = groups
            with self.subTest(groups=groups):
                self.assert_invalid(table)
        for value in ['', None, False, True, 1, 1.0, [], {}]:
            table = self.parallel()
            table['groups'] = [['a', value]]
            with self.subTest(group_id=value):
                self.assert_invalid(table)

    def test_groups_must_match_complete_levels_in_original_node_order(self):
        for groups in [[['b', 'a']], [['a'], ['b']], [['b'], ['a']]]:
            table = self.parallel()
            table['groups'] = groups
            with self.subTest(parallel_groups=groups):
                self.assert_invalid(table)
        for first, second, groups in [
            ([], ['a'], [['a', 'b']]),
            ([], ['a'], [['b'], ['a']]),
            (['b'], [], [['a', 'b']]),
            (['b'], [], [['a'], ['b']]),
        ]:
            with self.subTest(dependencies=(first, second), groups=groups):
                self.assert_invalid({
                    'nodes': [
                        {'id': 'a', 'depends_on': first},
                        {'id': 'b', 'depends_on': second},
                    ],
                    'groups': groups,
                })

    def test_builtin_subclasses_are_rejected_at_each_required_position(self):
        cases = [DictSubclass(self.parallel())]
        for field in ['nodes', 'groups']:
            table = self.parallel()
            table[field] = ListSubclass(table[field])
            cases.append(table)
        table = self.parallel()
        table['nodes'][0] = DictSubclass(table['nodes'][0])
        cases.append(table)
        table = self.parallel()
        table['groups'][0] = ListSubclass(table['groups'][0])
        cases.append(table)
        table = self.parallel()
        table['nodes'][0]['depends_on'] = ListSubclass()
        cases.append(table)
        table = self.parallel()
        table['nodes'][0]['id'] = StringSubclass('a')
        cases.append(table)
        table = self.parallel()
        table['groups'][0][0] = StringSubclass('a')
        cases.append(table)
        table = self.parallel()
        table['nodes'][1]['depends_on'] = [StringSubclass('a')]
        table['groups'] = [['a'], ['b']]
        cases.append(table)
        for index, table in enumerate(cases):
            with self.subTest(position=index):
                self.assert_invalid(table)

    def test_failure_does_not_prevent_later_valid_calls(self):
        table = self.parallel()
        table['nodes'][1]['depends_on'] = ['missing']
        self.assert_invalid(table)
        table['nodes'][1]['depends_on'] = ['a']
        table['groups'] = [['a'], ['b']]
        self.assert_valid(table, 2, [[1], [2]])
        self.assert_valid(self.parallel(), 2, [[1, 2]])
        self.assert_valid(None, 1, [[1]])


if __name__ == '__main__':
    unittest.main()
