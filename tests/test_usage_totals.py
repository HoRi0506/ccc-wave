import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import copy
import unittest

import usage_totals
from usage_totals import totals

NONE = {"input": None, "output": None, "cached": None, "hit": None}


class TotalsTest(unittest.TestCase):
    def test_basic_sum_and_hit(self):
        samples = [
            {"input": 100, "output": 10, "cached": 50},
            {"input": 200, "output": 20, "cached": 50},
        ]
        self.assertEqual(
            totals(samples),
            {"input": 300, "output": 30, "cached": 100, "hit": 33.3},
        )

    def test_exact_keys_and_no_echo(self):
        result = totals([{"input": 1, "output": 2, "cached": 0, "model": "x"}])
        self.assertEqual(set(result), {"input", "output", "cached", "hit"})
        self.assertEqual(result["hit"], 0.0)

    def test_empty_and_non_list(self):
        self.assertEqual(totals([]), NONE)
        self.assertEqual(totals(None), NONE)
        self.assertEqual(totals(({"input": 1},)), NONE)

    def test_missing_sample_makes_all_none(self):
        self.assertEqual(totals([{"input": 1, "output": 1, "cached": 0}, None]), NONE)

    def test_fields_independent(self):
        result = totals([{"input": 5, "output": 3}, {"input": 5, "output": 2}])
        self.assertEqual(result, {"input": 10, "output": 5, "cached": None, "hit": None})

    def test_rejects_bool_float_negative_str(self):
        for bad in (True, False, 1.0, -1, "5", None):
            with self.subTest(bad=bad):
                result = totals([{"input": 10, "output": bad, "cached": 1}])
                self.assertIsNone(result["output"])
                self.assertEqual(result["input"], 10)
                self.assertEqual(result["cached"], 1)

    def test_value_and_total_limits(self):
        limit = usage_totals.LIMIT
        self.assertEqual(totals([{"output": limit}])["output"], limit)
        self.assertIsNone(totals([{"output": limit + 1}])["output"])
        self.assertIsNone(totals([{"output": limit}, {"output": 1}])["output"])

    def test_cached_exceeding_input_invalidates_cached(self):
        result = totals([
            {"input": 10, "output": 1, "cached": 11},
            {"input": 100, "output": 1, "cached": 0},
        ])
        self.assertEqual(result, {"input": 110, "output": 2, "cached": None, "hit": None})

    def test_cached_check_ignores_samples_with_invalid_input(self):
        result = totals([{"input": True, "cached": 5}, {"input": 10, "cached": 2}])
        self.assertIsNone(result["input"])
        self.assertEqual(result["cached"], 7)
        self.assertIsNone(result["hit"])

    def test_zero_input_no_hit(self):
        result = totals([{"input": 0, "output": 0, "cached": 0}])
        self.assertEqual(result, {"input": 0, "output": 0, "cached": 0, "hit": None})

    def test_hit_rounding(self):
        self.assertEqual(totals([{"input": 3, "cached": 2}])["hit"], 66.7)
        self.assertEqual(totals([{"input": 8, "cached": 8}])["hit"], 100.0)

    def test_does_not_mutate_input(self):
        samples = [{"input": 4, "output": 1, "cached": 2, "extra": [1]}, None]
        before = copy.deepcopy(samples)
        totals(samples)
        self.assertEqual(samples, before)


class AddUsageTest(unittest.TestCase):
    def test_initial_zero_and_accumulation(self):
        result = usage_totals.add_usage(None, {'input': 0, 'cached': 0})
        self.assertIs(type(result), list)
        self.assertEqual(result, [0, 0])
        result = usage_totals.add_usage(result, {'input': 10, 'cached': 4})
        self.assertEqual(result, [10, 4])
        result = usage_totals.add_usage(result, {'input': 3, 'cached': 3})
        self.assertEqual(result, [13, 7])
        self.assertEqual(
            usage_totals.add_usage(None, {'input': 5, 'cached': 2}), [5, 2]
        )

    def test_success_returns_fresh_independent_lists(self):
        previous = [10, 4]
        sample = {'input': 3, 'cached': 2}
        first = usage_totals.add_usage(previous, sample)
        second = usage_totals.add_usage(previous, sample)
        self.assertIs(type(first), list)
        self.assertEqual(first, [13, 6])
        self.assertEqual(second, [13, 6])
        self.assertIsNot(first, previous)
        self.assertIsNot(second, first)
        first[0] = 999
        self.assertEqual(previous, [10, 4])
        self.assertEqual(second, [13, 6])
        self.assertEqual(sample, {'input': 3, 'cached': 2})

    def test_extra_sample_keys_are_ignored(self):
        sample = {
            'input': 10, 'cached': 4, 'output': None,
            'cache_write': -1, 'extra': ['unchanged'],
        }
        before = copy.deepcopy(sample)
        self.assertEqual(usage_totals.add_usage([5, 2], sample), [15, 6])
        self.assertEqual(sample, before)

    def test_invalid_previous_container_or_length(self):
        for previous in (0, False, 1.0, '', {}, (), (10, 0), [], [1], [1, 0, 0]):
            with self.subTest(previous=previous):
                self.assertEqual(
                    usage_totals.add_usage(previous, {'input': 10, 'cached': 0}),
                    [None, None],
                )

    def test_sample_must_be_dict_with_both_fields(self):
        samples = (
            None, False, 0, 1.0, '', [], [10, 0],
            (('input', 10), ('cached', 0)), {},
            {'input': 0}, {'cached': 0}, {'output': 10},
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(usage_totals.add_usage(None, sample), [None, None])
                self.assertEqual(usage_totals.add_usage([10, 0], sample), [None, None])

    def test_each_field_requires_nonnegative_exact_builtin_int(self):
        int_subclass = type('IntSubclass', (int,), {})
        invalid = (True, False, 10.0, -1, '10', None, [], {}, int_subclass(10))
        for field, index in (('input', 0), ('cached', 1)):
            for bad in invalid:
                with self.subTest(field=field, bad=bad, kind=type(bad).__name__):
                    previous = [10, 0]
                    previous[index] = bad
                    sample = {'input': 10, 'cached': 0}
                    self.assertEqual(usage_totals.add_usage(previous, sample), [None, None])
                    sample[field] = bad
                    self.assertEqual(usage_totals.add_usage(None, sample), [None, None])

    def test_cached_cannot_exceed_input_in_either_operand(self):
        self.assertEqual(
            usage_totals.add_usage([2, 3], {'input': 100, 'cached': 0}),
            [None, None],
        )
        self.assertEqual(
            usage_totals.add_usage([100, 0], {'input': 2, 'cached': 3}),
            [None, None],
        )
        self.assertEqual(usage_totals.add_usage(None, {'input': 0, 'cached': 1}), [None, None])

    def test_limit_equality_is_valid_for_fields_and_sums(self):
        limit = usage_totals.LIMIT
        self.assertEqual(limit, 10 ** 12)
        for cached in (0, limit):
            with self.subTest(cached=cached):
                sample = {'input': limit, 'cached': cached}
                self.assertEqual(usage_totals.add_usage(None, sample), [limit, cached])
                self.assertEqual(
                    usage_totals.add_usage([limit, cached], {'input': 0, 'cached': 0}),
                    [limit, cached],
                )
        self.assertEqual(
            usage_totals.add_usage([limit - 2, limit - 2], {'input': 2, 'cached': 2}),
            [limit, limit],
        )
        self.assertEqual(
            usage_totals.add_usage([limit - 2, 1], {'input': 2, 'cached': 1}),
            [limit, 2],
        )

    def test_oversized_fields_and_overflow_make_both_totals_unknown(self):
        limit = usage_totals.LIMIT
        cases = (
            (None, {'input': limit + 1, 'cached': 0}),
            (None, {'input': limit + 1, 'cached': limit + 1}),
            ([limit + 1, 0], {'input': 0, 'cached': 0}),
            ([limit + 1, limit + 1], {'input': 0, 'cached': 0}),
            ([limit, 0], {'input': 1, 'cached': 0}),
            ([limit - 1, 0], {'input': 2, 'cached': 0}),
            ([limit, limit], {'input': 1, 'cached': 1}),
        )
        for previous, sample in cases:
            with self.subTest(previous=previous, sample=sample):
                before = copy.deepcopy((previous, sample))
                result = usage_totals.add_usage(previous, sample)
                self.assertIs(type(result), list)
                self.assertEqual(result, [None, None])
                self.assertEqual((previous, sample), before)

    def test_unknown_is_sticky_and_returns_fresh_lists(self):
        for previous in ([None, None], [None, 0], [10, None]):
            for sample in ({'input': 0, 'cached': 0}, {'input': 10, 'cached': 4}):
                with self.subTest(previous=previous, sample=sample):
                    before = previous[:]
                    result = usage_totals.add_usage(previous, sample)
                    self.assertEqual(result, [None, None])
                    self.assertIsNot(result, previous)
                    again = usage_totals.add_usage(result, sample)
                    self.assertEqual(again, [None, None])
                    self.assertIsNot(again, result)
                    self.assertEqual(previous, before)
        for sample in ({'input': 1}, {'input': 1, 'cached': 2}):
            unknown = usage_totals.add_usage(None, sample)
            self.assertEqual(unknown, [None, None])
            self.assertEqual(
                usage_totals.add_usage(unknown, {'input': 10, 'cached': 0}),
                [None, None],
            )
        overflow = usage_totals.add_usage(
            [usage_totals.LIMIT, 0], {'input': 1, 'cached': 0}
        )
        self.assertEqual(
            usage_totals.add_usage(overflow, {'input': 0, 'cached': 0}), [None, None]
        )


if __name__ == "__main__":
    unittest.main()
