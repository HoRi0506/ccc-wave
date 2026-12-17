"""Tests for offline paired cost comparisons."""

import itertools
import unittest

from paired_cache import compare


class CompareTests(unittest.TestCase):
    def test_contract_example(self):
        self.assertEqual(
            compare([(10, 8), (15, 12)]),
            {"pairs": 2, "fresh": 25, "fork": 20, "saved": 5, "wins": 2},
        )

    def test_wins_losses_and_ties(self):
        cases = [
            ([(10, 8)], 10, 8, 2, 1),
            ([(2, 9)], 2, 9, -7, 0),
            ([(4, 4)], 4, 4, 0, 0),
            ([(0, 0)], 0, 0, 0, 0),
            ([(10, 8), (2, 9), (4, 4)], 16, 21, -5, 1),
        ]
        for rows, fresh, fork, saved, wins in cases:
            with self.subTest(rows=rows):
                self.assertEqual(compare(rows), {
                    "pairs": len(rows), "fresh": fresh, "fork": fork,
                    "saved": saved, "wins": wins,
                })

    def test_order_invariance(self):
        rows = [(10, 8), (2, 9), (4, 4), (0, 0)]
        expected = {
            "pairs": 4, "fresh": 16, "fork": 21, "saved": -5, "wins": 1,
        }
        for ordering in itertools.permutations(rows):
            self.assertEqual(compare(list(ordering)), expected)

    def test_invalid_containers_and_rows(self):
        invalid = [
            None, True, False, 1, "", {}, (), [], ((1, 2),),
            [None], [True], [1], ["12"], [[1, 2]], [{}],
            [()], [(1,)], [(1, 2, 3)],
            [(10, 8), None], [None, (10, 8)],
        ]
        for rows in invalid:
            with self.subTest(rows=rows):
                with self.assertRaises(ValueError):
                    compare(rows)

    def test_invalid_costs_in_either_position(self):
        invalid_costs = [None, True, False, -1, 1.0, "1", [], {}, (1,)]
        for cost in invalid_costs:
            for row in [(cost, 1), (1, cost)]:
                with self.subTest(row=row):
                    with self.assertRaises(ValueError):
                        compare([(10, 8), row])

    def test_large_integer_costs(self):
        cost = 10 ** 100
        self.assertEqual(compare([(cost, cost - 1)]), {
            "pairs": 1, "fresh": cost, "fork": cost - 1,
            "saved": 1, "wins": 1,
        })

    def test_input_is_unchanged(self):
        rows = [(10, 8), (2, 9), (4, 4)]
        original = rows.copy()
        compare(rows)
        self.assertEqual(rows, original)
