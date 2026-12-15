import unittest
from copy import deepcopy
from itertools import permutations

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
from approved_attempt import approved_turn


class ApprovedTurnTests(unittest.TestCase):
    def setUp(self):
        self.histories = [
            ([['work', 0, 'verified'], ['review', 0, 'verified']], 0),
            ([['work', 0, 'verified'], ['review', 0, 'revise'],
              ['work', 1, 'verified'], ['review', 1, 'verified']], 1),
            ([['work', 0, 'failed'], ['work', 1, 'verified'],
              ['review', 1, 'verified']], 1),
        ]

    def check_result(self, rows, expected):
        snapshot = deepcopy(rows)
        representation = repr(rows)
        identities = [id(row) for row in rows] if isinstance(rows, list) else None
        result = approved_turn(rows)
        self.assertEqual(rows, snapshot, 'Input contents changed')
        self.assertEqual(repr(rows), representation, 'Input types changed')
        if identities is not None:
            self.assertEqual([id(row) for row in rows], identities)
        if expected is None:
            self.assertIsNone(result)
        else:
            self.assertIs(type(result), int)
            self.assertEqual(result, expected)

    def test_all_three_approved_histories_and_repeat_calls(self):
        for rows, expected in self.histories:
            with self.subTest(rows=rows):
                self.check_result(rows, expected)
                self.check_result(rows, expected)

    def test_every_reordering_is_rejected(self):
        for rows, _ in self.histories:
            for ordering in permutations(rows):
                candidate = [row[:] for row in ordering]
                if candidate != rows:
                    with self.subTest(rows=candidate):
                        self.check_result(candidate, None)

    def test_missing_extra_and_duplicate_rows(self):
        for rows, _ in self.histories:
            for index in range(len(rows)):
                self.check_result(rows[:index] + rows[index + 1:], None)
            for index in range(len(rows) + 1):
                for extra in rows + [['review', 0, 'verified']]:
                    self.check_result(rows[:index] + [extra[:]] + rows[index:], None)
            self.check_result(rows + rows, None)

    def test_other_json_values_and_malformed_rows(self):
        for value in (None, False, True, 0, 1, 0.0, '', 'work', {},
                      {'rows': self.histories[0][0]}, [], [None], [[]]):
            self.check_result(value, None)
        for rows, _ in self.histories:
            for index in range(len(rows)):
                for malformed in (None, False, 0, 'work', {}, [],
                                  ['work'], ['work', 0], rows[index] + ['extra']):
                    candidate = deepcopy(rows)
                    candidate[index] = malformed
                    self.check_result(candidate, None)

    def test_single_field_changes_including_bool_are_rejected(self):
        alternatives = [None, False, True, -1, 0, 1, 2, 0.0, 1.0, '',
                        '0', '1', 'work', 'review', 'verified', 'revise',
                        'failed', 'pending', 'WORK', 'Verified', [], {}]
        for rows, _ in self.histories:
            for index, row in enumerate(rows):
                for field, original in enumerate(row):
                    for value in alternatives:
                        if type(value) is type(original) and value == original:
                            continue
                        candidate = deepcopy(rows)
                        candidate[index][field] = value
                        with self.subTest(row=index, field=field, value=value):
                            self.check_result(candidate, None)

    def test_only_exact_builtin_container_and_scalar_types(self):
        list_subclass = type('ListSubclass', (list,), {})
        str_subclass = type('StrSubclass', (str,), {})
        int_subclass = type('IntSubclass', (int,), {})
        for rows, _ in self.histories:
            self.check_result(tuple(rows), None)
            self.check_result(list_subclass(rows), None)
            for index, row in enumerate(rows):
                for replacement in (tuple(row), list_subclass(row)):
                    candidate = deepcopy(rows)
                    candidate[index] = replacement
                    self.check_result(candidate, None)
                for field, subclass in enumerate((str_subclass, int_subclass, str_subclass)):
                    candidate = deepcopy(rows)
                    candidate[index][field] = subclass(row[field])
                    self.check_result(candidate, None)
