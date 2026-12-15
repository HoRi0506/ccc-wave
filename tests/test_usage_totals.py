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


if __name__ == "__main__":
    unittest.main()
