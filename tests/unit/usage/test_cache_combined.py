"""Combined aggregation routing; arithmetic belongs to the native adapter."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

_USAGE_PATH = str(Path(__file__).resolve().parents[3] / "wave" / "usage")
if _USAGE_PATH not in sys.path:
    sys.path.insert(0, _USAGE_PATH)

import cache_writes
import call_cost
import provider_cache
import usage_totals


class CombinedCacheTests(unittest.TestCase):
    def setUp(self):
        self.native = SimpleNamespace(
            available=Mock(return_value=True),
            count=Mock(side_effect=lambda value: value if usage_totals._valid(value) else -1),
            sum_columns=Mock(),
        )
        for patcher in (
            patch.object(usage_totals, "_ccc_native", self.native),
            patch.object(cache_writes, "_ccc_native", self.native),
            patch.object(call_cost, "cache_saving", return_value=1.5),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.role = {"provider": "codex"}

    def observe(self, pulse, usage, previous_calls=0):
        provider_cache.observe(pulse, self.role, usage, previous_calls)

    def test_first_call_uses_one_batch_and_exact_rows(self):
        self.native.sum_columns.return_value = (10, 2, 3)
        usage = {"input": 10, "cached": 2, "cache_write": 3, "output": 99}
        pulse = {}
        self.observe(pulse, usage)
        self.native.sum_columns.assert_called_once_with([(10, -1, 2, 3)], (0, 2, 3))
        self.assertEqual(pulse["provider_cache"], [[10, 2, 1.5], None])
        self.assertEqual(pulse["provider_writes"], [3, None])
        self.assertEqual(usage["output"], 99)

    def test_previous_row_follows_new_row(self):
        self.native.sum_columns.return_value = (15, 3, 4)
        old = [10, 2, 2.5]
        pulse = {"provider_cache": [old, None], "provider_writes": [3, None]}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 1}, 1)
        self.native.sum_columns.assert_called_once_with(
            [(5, -1, 1, 1), (10, -1, 2, 3)], (0, 2, 3)
        )
        self.assertEqual(pulse["provider_cache"][0], [15, 3, 4.0])
        self.assertEqual(pulse["provider_writes"][0], 4)
        self.assertEqual(old, [10, 2, 2.5])

    def test_providers_accumulate_separately(self):
        self.native.sum_columns.side_effect = [(10, 2, 3), (20, 5, 4), (15, 3, 4)]
        pulse = {}
        self.observe(pulse, {"input": 10, "cached": 2, "cache_write": 3})
        provider_cache.observe(pulse, {"provider": "claude"},
                               {"input": 20, "cached": 5, "cache_write": 4}, 1)
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 1}, 2)
        self.assertEqual(pulse["provider_cache"], [[15, 3, 3.0], [20, 5, 1.5]])
        self.assertEqual(pulse["provider_writes"], [4, 4])
        self.assertEqual(self.native.sum_columns.call_count, 3)
        self.assertEqual(self.native.sum_columns.call_args.args,
                         ([(5, -1, 1, 1), (10, -1, 2, 3)], (0, 2, 3)))

    def test_invalid_pair_makes_both_counts_unknown(self):
        cases = [
            ({"input": True, "cached": 0, "cache_write": 0}, (-1, 0, -1)),
            ({"input": 5, "cached": 6, "cache_write": 0}, (5, -1, -1)),
            ({"input": 5, "cache_write": 0}, (5, -1, -1)),
        ]
        for usage, sums in cases:
            with self.subTest(usage=usage):
                self.native.sum_columns.reset_mock()
                self.native.sum_columns.return_value = sums
                pulse = {}
                self.observe(pulse, usage)
                self.assertEqual(pulse["provider_cache"][0], [None, None, None])
                self.assertIsNone(pulse["provider_writes"][0])
                self.assertEqual(self.native.sum_columns.call_count, 1)

    def test_missing_write_does_not_poison_counts(self):
        self.native.sum_columns.return_value = (5, 1, -1)
        pulse = {}
        self.observe(pulse, {"input": 5, "cached": 1})
        self.native.sum_columns.assert_called_once_with([(5, -1, 1, -1)], (0, 2, 3))
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertIsNone(pulse["provider_writes"][0])

    def test_missing_previous_write_stays_unknown(self):
        self.native.sum_columns.return_value = (15, 3, -1)
        pulse = {"provider_cache": [[10, 2, 2.5], None]}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 1}, 1)
        self.native.sum_columns.assert_called_once_with(
            [(5, -1, 1, 1), (10, -1, 2, -1)], (0, 2, 3)
        )
        self.assertEqual(pulse["provider_cache"][0], [15, 3, 4.0])
        self.assertIsNone(pulse["provider_writes"][0])

    def test_overflow_counts_preserve_independent_writes(self):
        self.native.sum_columns.return_value = (-1, 0, 2)
        pulse = {"provider_cache": [[usage_totals.LIMIT, 0, 1.0], None],
                 "provider_writes": [1, None]}
        self.observe(pulse, {"input": 1, "cached": 0, "cache_write": 1}, 1)
        self.assertEqual(pulse["provider_cache"][0], [None, None, None])
        self.assertEqual(pulse["provider_writes"][0], 2)
        self.assertEqual(self.native.sum_columns.call_count, 1)

    def test_invalid_write_preserves_counts_and_unknown_savings(self):
        self.native.sum_columns.return_value = (15, 3, -1)
        pulse = {"provider_cache": [[10, 2, None], None],
                 "provider_writes": [0, None]}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 5}, 1)
        self.assertEqual(pulse["provider_cache"][0], [15, 3, None])
        self.assertIsNone(pulse["provider_writes"][0])
        self.assertEqual(self.native.sum_columns.call_count, 1)

    def test_old_revision_and_other_provider_are_untouched(self):
        pulse = {}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2}, 1)
        provider_cache.observe(pulse, {"provider": "other"}, {}, 0)
        self.assertEqual(pulse, {})
        self.native.sum_columns.assert_not_called()
        call_cost.cache_saving.assert_not_called()

    def test_non_list_previous_uses_standalone_fallback(self):
        self.native.sum_columns.return_value = (4,)
        pulse = {"provider_cache": [(10, 2, 1.0), None],
                 "provider_writes": [2, None]}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2}, 1)
        self.native.sum_columns.assert_called_once_with(
            [(5, -1, 1, 2), (10, -1, 2, 2)], (3,)
        )
        self.assertEqual(pulse["provider_cache"][0], [None, None, None])
        self.assertEqual(pulse["provider_writes"][0], 4)

    def test_exotic_sample_keeps_distinct_standalone_rules(self):
        class Sample(dict):
            pass
        pulse = {}
        self.observe(pulse, Sample(input=5, cached=1, cache_write=2))
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertIsNone(pulse["provider_writes"][0])
        self.native.sum_columns.assert_not_called()

    def test_unavailable_native_uses_python(self):
        self.native.available.return_value = False
        pulse = {}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2})
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertEqual(pulse["provider_writes"][0], 2)
        self.native.sum_columns.assert_not_called()

    def test_absent_native_uses_python(self):
        with patch.object(usage_totals, "_ccc_native", None), \
                patch.object(cache_writes, "_ccc_native", None):
            pulse = {}
            self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2})
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertEqual(pulse["provider_writes"][0], 2)

    def test_native_exception_runs_existing_fallback_in_order(self):
        self.native.sum_columns.side_effect = RuntimeError("unavailable")
        pulse = {}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2})
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertEqual(pulse["provider_writes"][0], 2)
        self.assertEqual([call.args[1] for call in self.native.sum_columns.call_args_list],
                         [(0, 2, 3), (3,), (0, 2)])

    def test_conversion_exception_uses_python(self):
        self.native.count.side_effect = RuntimeError("conversion unavailable")
        pulse = {}
        self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2})
        self.assertEqual(pulse["provider_cache"][0], [5, 1, 1.5])
        self.assertEqual(pulse["provider_writes"][0], 2)
        self.native.sum_columns.assert_not_called()

    def test_savings_error_preserves_prior_write_update(self):
        self.native.sum_columns.return_value = (5, 1, 2)
        call_cost.cache_saving.side_effect = ValueError("saving failed")
        pulse = {}
        with self.assertRaises(ValueError):
            self.observe(pulse, {"input": 5, "cached": 1, "cache_write": 2})
        self.assertEqual(pulse["provider_cache"], [None, None])
        self.assertEqual(pulse["provider_writes"], [2, None])

    def test_standalone_apis_keep_their_rows_and_results(self):
        self.native.sum_columns.side_effect = [(10, 4, 2), (15, 3), (1,)]
        sample = {"input": 10, "output": 4, "cached": 2, "cache_write": 1}
        self.assertEqual(usage_totals.totals([sample]),
                         {"input": 10, "output": 4, "cached": 2, "hit": 20.0})
        self.assertEqual(usage_totals.add_usage([5, 1], sample), [15, 3])
        self.assertEqual(cache_writes.write_total([sample]), 1)
        calls = self.native.sum_columns.call_args_list
        self.assertEqual(calls[0].args, ([(10, 4, 2, -2)], (0, 1, 2)))
        self.assertEqual(calls[1].args,
                         ([(5, -1, 1, -2), (10, -1, 2, -2)], (0, 2)))
        self.assertEqual(calls[2].args, ([(10, -1, 2, 1)], (3,)))


if __name__ == "__main__":
    unittest.main()
