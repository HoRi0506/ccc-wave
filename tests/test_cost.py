# CCC cost preview
"""Behavioral tests for sol_cost.estimate and opus_cost.estimate."""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"wave"))

import opus_cost
import sol_cost

MAX = 1000000000


class _IntSub(int):
    pass


BAD_VALUES = (True, False, 1.0, "1", None, [1], _IntSub(1), -1, MAX + 1)


class SolEstimateTests(unittest.TestCase):
    def test_exact_mixed_cache_total(self):
        self.assertEqual(sol_cost.estimate(1000, 200, 50), 21200)

    def test_zero(self):
        self.assertEqual(sol_cost.estimate(0, 0, 0), 0)

    def test_all_cached(self):
        self.assertEqual(sol_cost.estimate(500, 500, 0), 500)

    def test_threshold_inclusive_uses_standard_rate(self):
        self.assertEqual(sol_cost.estimate(272000, 0, 0), 5440000)
        self.assertEqual(sol_cost.estimate(272000, 0, 1), 5440100)

    def test_above_threshold_doubles_inputs_and_raises_output(self):
        self.assertEqual(sol_cost.estimate(272001, 0, 0), 10880040)
        self.assertEqual(sol_cost.estimate(272001, 1, 10), 10881502)

    def test_inclusive_upper_bound(self):
        self.assertEqual(sol_cost.estimate(MAX, 0, 0), 40 * MAX)
        self.assertEqual(sol_cost.estimate(MAX, MAX, MAX), 152000000000)

    def test_cached_exceeds_total(self):
        self.assertIsNone(sol_cost.estimate(10, 11, 0))

    def test_invalid_values_each_position(self):
        for bad in BAD_VALUES:
            for args in ((bad, 0, 0), (MAX, bad, 0), (0, 0, bad)):
                with self.subTest(args=args):
                    self.assertIsNone(sol_cost.estimate(*args))

    def test_result_is_exact_int(self):
        self.assertIs(type(sol_cost.estimate(272001, 1, 10)), int)


class OpusEstimateTests(unittest.TestCase):
    def test_exact_mixed_cache_total(self):
        self.assertEqual(opus_cost.estimate(1000, 200, 50, 100), 43400)

    def test_zero(self):
        self.assertEqual(opus_cost.estimate(0, 0, 0, 0), 0)

    def test_written_only(self):
        self.assertEqual(opus_cost.estimate(100, 0, 0, 100), 5000)

    def test_cached_plus_written_equal_total(self):
        self.assertEqual(opus_cost.estimate(100, 60, 10, 40), 4120)

    def test_no_long_context_change(self):
        self.assertEqual(opus_cost.estimate(272000, 0, 0, 0), 10880000)
        self.assertEqual(opus_cost.estimate(272001, 0, 0, 0), 10880040)
        self.assertEqual(opus_cost.estimate(272001, 0, 1, 0), 10880240)

    def test_inclusive_upper_bound(self):
        self.assertEqual(
            opus_cost.estimate(MAX, MAX // 2, MAX, MAX // 2), 226000000000)
        self.assertEqual(opus_cost.estimate(MAX, 0, MAX, 0), 240000000000)

    def test_cached_plus_written_exceeds_total(self):
        self.assertIsNone(opus_cost.estimate(100, 60, 0, 41))
        self.assertIsNone(opus_cost.estimate(10, 11, 0, 0))
        self.assertIsNone(opus_cost.estimate(10, 0, 0, 11))

    def test_invalid_values_each_position(self):
        for bad in BAD_VALUES:
            for args in ((bad, 0, 0, 0), (MAX, bad, 0, 0),
                         (0, 0, bad, 0), (MAX, 0, 0, bad)):
                with self.subTest(args=args):
                    self.assertIsNone(opus_cost.estimate(*args))

    def test_result_is_exact_int(self):
        self.assertIs(type(opus_cost.estimate(1000, 200, 50, 100)), int)


if __name__ == "__main__":
    unittest.main()
