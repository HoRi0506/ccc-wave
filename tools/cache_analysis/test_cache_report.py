# CCC cache analysis
"""Unit tests for cache_usage, cache_delta and cache_report."""

import unittest

import cache_delta
import cache_report
import cache_usage


class SummarizeTests(unittest.TestCase):
    def test_mixed_hits(self):
        result = cache_usage.summarize([(100, 40, 10), (200, 0, 5), (50, 50, 0)])
        self.assertEqual(result["input"], 350)
        self.assertEqual(result["cached"], 90)
        self.assertEqual(result["output"], 15)
        self.assertAlmostEqual(result["hit"], 90 / 350)

    def test_zero_input(self):
        result = cache_usage.summarize([(0, 0, 7), (0, 0, 3)])
        self.assertEqual((result["input"], result["cached"]), (0, 0))
        self.assertEqual(result["output"], 10)
        self.assertIsNone(result["hit"])

    def test_empty(self):
        result = cache_usage.summarize([])
        self.assertEqual(result, {"input": 0, "cached": 0, "output": 0, "hit": None})

    def test_full_hit(self):
        self.assertAlmostEqual(cache_usage.summarize([(8, 8, 1)])["hit"], 1.0)


class ValidTests(unittest.TestCase):
    def test_accepts_well_formed(self):
        self.assertIs(cache_usage.valid({"input": 10, "cached": 4, "output": 2}), True)
        self.assertIs(cache_usage.valid({"input": 0, "cached": 0, "output": 0}), True)

    def test_cache_write_optional_or_none(self):
        base = {"input": 10, "cached": 4, "output": 2}
        self.assertIs(cache_usage.valid(dict(base, cache_write=3)), True)
        self.assertIs(cache_usage.valid(dict(base, cache_write=None)), True)
        self.assertIs(cache_usage.valid(dict(base, cache_write=0)), True)

    def test_other_keys_allowed(self):
        usage = {"input": 5, "cached": 1, "output": 1, "model": "x", "extra": -3}
        self.assertIs(cache_usage.valid(usage), True)

    def test_cached_plus_write_bound(self):
        self.assertIs(cache_usage.valid({"input": 10, "cached": 6, "cache_write": 4, "output": 0}), True)
        self.assertIs(cache_usage.valid({"input": 10, "cached": 6, "cache_write": 5, "output": 0}), False)
        self.assertIs(cache_usage.valid({"input": 10, "cached": 10, "output": 0}), True)
        self.assertIs(cache_usage.valid({"input": 10, "cached": 11, "output": 0}), False)
        self.assertIs(cache_usage.valid({"input": 0, "cached": 0, "cache_write": 1, "output": 0}), False)

    def test_rejects_non_dict(self):
        for value in (None, [], (1, 0, 1), "usage", 3):
            self.assertIs(cache_usage.valid(value), False, value)

    def test_rejects_missing_required_key(self):
        full = {"input": 10, "cached": 4, "output": 2}
        for key in full:
            usage = dict(full)
            del usage[key]
            self.assertIs(cache_usage.valid(usage), False, key)

    def test_rejects_bad_counters(self):
        full = {"input": 10, "cached": 4, "output": 2}
        for key in full:
            for bad in (True, False, -1, 1.0, "3", None):
                usage = dict(full)
                usage[key] = bad
                self.assertIs(cache_usage.valid(usage), False, (key, bad))

    def test_rejects_bad_cache_write(self):
        base = {"input": 10, "cached": 0, "output": 2}
        for bad in (True, False, -1, 2.0, "1"):
            self.assertIs(cache_usage.valid(dict(base, cache_write=bad)), False, bad)


class SavingTests(unittest.TestCase):
    def test_reduced(self):
        self.assertAlmostEqual(cache_delta.saving(200, 50), 0.75)

    def test_increased_usage_is_negative(self):
        self.assertAlmostEqual(cache_delta.saving(100, 150), -0.5)

    def test_zero_before(self):
        self.assertIsNone(cache_delta.saving(0, 0))
        self.assertIsNone(cache_delta.saving(0, 5))

    def test_unchanged_and_eliminated(self):
        self.assertAlmostEqual(cache_delta.saving(40, 40), 0.0)
        self.assertAlmostEqual(cache_delta.saving(40, 0), 1.0)


class WriteShareTests(unittest.TestCase):
    def test_ratio(self):
        self.assertAlmostEqual(cache_delta.write_share(100, 25), 0.25)
        self.assertAlmostEqual(cache_delta.write_share(3, 1), 1 / 3)

    def test_bounds(self):
        self.assertAlmostEqual(cache_delta.write_share(40, 0), 0.0)
        self.assertAlmostEqual(cache_delta.write_share(40, 40), 1.0)

    def test_unknown_written(self):
        self.assertIsNone(cache_delta.write_share(100, None))
        self.assertIsNone(cache_delta.write_share(0, None))

    def test_zero_total(self):
        self.assertIsNone(cache_delta.write_share(0, 0))


class CompareTests(unittest.TestCase):
    def test_reduced_input_increased_output(self):
        result = cache_report.compare([(1000, 200, 100)], [(600, 400, 300)])
        self.assertEqual(result["before"]["input"], 1000)
        self.assertEqual(result["after"]["output"], 300)
        self.assertAlmostEqual(result["before"]["hit"], 0.2)
        self.assertAlmostEqual(result["after"]["hit"], 400 / 600)
        self.assertAlmostEqual(result["input_saving"], 0.4)
        self.assertAlmostEqual(result["total_saving"], 200 / 1100)

    def test_increased_usage(self):
        result = cache_report.compare([(100, 0, 10)], [(150, 50, 20)])
        self.assertAlmostEqual(result["input_saving"], -0.5)
        self.assertAlmostEqual(result["total_saving"], (110 - 170) / 110)

    def test_mixed_rows_are_summed(self):
        before = [(100, 50, 10), (300, 0, 30)]
        after = [(50, 25, 5), (150, 150, 5)]
        result = cache_report.compare(before, after)
        self.assertEqual(result["before"], cache_usage.summarize(before))
        self.assertEqual(result["after"], cache_usage.summarize(after))
        self.assertAlmostEqual(result["input_saving"], 0.5)
        self.assertAlmostEqual(result["total_saving"], (440 - 210) / 440)

    def test_empty(self):
        result = cache_report.compare([], [])
        empty = {"input": 0, "cached": 0, "output": 0, "hit": None}
        self.assertEqual(result["before"], empty)
        self.assertEqual(result["after"], empty)
        self.assertIsNone(result["input_saving"])
        self.assertIsNone(result["total_saving"])

    def test_zero_input_before_with_output(self):
        result = cache_report.compare([(0, 0, 10)], [(5, 0, 5)])
        self.assertIsNone(result["input_saving"])
        self.assertAlmostEqual(result["total_saving"], 0.0)

    def test_keys(self):
        result = cache_report.compare([(1, 0, 1)], [(1, 1, 1)])
        self.assertEqual(
            set(result), {"before", "after", "input_saving", "total_saving"}
        )


if __name__ == "__main__":
    unittest.main()
