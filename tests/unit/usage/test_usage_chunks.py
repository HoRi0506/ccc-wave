"""Bounded native staging and independent usage total merging."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


_ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "_usage_chunks_totals", _ROOT / "wave/usage/usage_totals.py")
_totals = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_totals)
LIMIT = _totals.LIMIT


class UsageChunksTest(unittest.TestCase):
    def setUp(self):
        self.native = Mock(spec=("available", "count", "sum_columns", "call"))
        self.native.available.return_value = True
        self.native.count.side_effect = self.count
        self.native.sum_columns.side_effect = self.sum_rows
        self.native.call.side_effect = self.dispatch
        self.patcher = patch.object(_totals, "_ccc_native", self.native)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    @staticmethod
    def count(value):
        return value if type(value) is int and 0 <= value <= LIMIT else -1

    @staticmethod
    def samples(size):
        return [{"input": 4, "output": 2, "cached": 1} for _ in range(size)]

    @staticmethod
    def sum_rows(rows, fields):
        results = []
        for field in fields:
            values = [row[field] for row in rows]
            invalid = any(not 0 <= value <= LIMIT for value in values)
            if field == 2:
                invalid = invalid or any(
                    0 <= row[0] <= LIMIT and 0 <= row[2] <= LIMIT
                    and row[2] > row[0] for row in rows)
            total = sum(values)
            results.append(-1 if invalid or total > LIMIT else total)
        return tuple(results)

    @staticmethod
    def dispatch(name, *args):
        if name == "ccc_merge_count":
            previous, partial = args
            if not (0 <= previous <= LIMIT and 0 <= partial <= LIMIT):
                return -1
            return previous + partial if previous <= LIMIT - partial else -1
        if name == "ccc_hit":
            inp, cached, digits = args
            return int(round(100 * cached / inp, digits) * 10 ** digits)
        raise AssertionError(name)

    def assert_staging(self, sizes):
        calls = self.native.sum_columns.call_args_list
        self.assertEqual([len(call.args[0]) for call in calls], sizes)
        for call in calls:
            self.assertLessEqual(len(call.args[0]), 256)
            self.assertEqual(call.args[1], (0, 1, 2))
            self.assertTrue(all(row[3] == -2 for row in call.args[0]))

    def test_chunk_dispatch_and_final_hit(self):
        for size, sizes in [(257, [256, 1]), (513, [256, 256, 1])]:
            with self.subTest(size=size):
                self.native.reset_mock()
                samples = self.samples(size)
                with patch.object(_totals, "_native_rows",
                                  wraps=_totals._native_rows) as rows:
                    result = _totals.totals(samples)
                self.assertEqual(result, {
                    "input": 4 * size, "output": 2 * size,
                    "cached": size, "hit": 25.0})
                self.assert_staging(sizes)
                self.assertEqual(self.native.count.call_count, 3 * size)
                self.assertEqual([len(call.args[0]) for call in rows.call_args_list],
                                 sizes)
                self.assertTrue(all(call.kwargs == {"output": True}
                                    for call in rows.call_args_list))
                names = [call.args[0] for call in self.native.call.call_args_list]
                self.assertEqual(names, ["ccc_merge_count"] * (3 * len(sizes))
                                 + ["ccc_hit"])
                self.native.call.assert_called_with(
                    "ccc_hit", 4 * size, size, 1)

    def test_256_rows_keep_short_path_without_merge_export(self):
        def old_call(name, *args):
            return None if name == "ccc_merge_count" else self.dispatch(name, *args)

        self.native.call.side_effect = old_call
        self.assertEqual(_totals.totals(self.samples(256)), {
            "input": 1024, "output": 512, "cached": 256, "hit": 25.0})
        self.assert_staging([256])
        self.native.call.assert_called_once_with("ccc_hit", 1024, 256, 1)

    def test_missing_input_preserves_cached_and_stays_unknown(self):
        samples = self.samples(513)
        samples[256] = {"output": 2, "cached": 7}
        with patch.object(_totals, "_python_totals") as fallback:
            result = _totals.totals(samples)
        fallback.assert_not_called()
        self.assertEqual(result, {
            "input": None, "output": 1026, "cached": 519, "hit": None})
        self.assert_staging([256, 256, 1])
        self.native.call.assert_any_call("ccc_merge_count", -1, 4)
        self.assertEqual(self.native.call.call_count, 9)

    def test_late_invalid_fields_preserve_other_totals(self):
        cases = [
            ("output", True, {"input": 2052, "output": None,
                              "cached": 513, "hit": 25.0}),
            ("cached", 5, {"input": 2052, "output": 1026,
                           "cached": None, "hit": None}),
        ]
        for field, value, expected in cases:
            with self.subTest(field=field):
                self.native.reset_mock()
                samples = self.samples(513)
                samples[256][field] = value
                with patch.object(_totals, "_python_totals") as fallback:
                    self.assertEqual(_totals.totals(samples), expected)
                fallback.assert_not_called()
                self.assert_staging([256, 256, 1])
                partial = 2 if field == "output" else 1
                self.native.call.assert_any_call("ccc_merge_count", -1, partial)

    def test_late_overflow_preserves_independent_fields(self):
        for field in ("input", "output", "cached"):
            with self.subTest(field=field):
                self.native.reset_mock()
                samples = [{"input": 0, "output": 0, "cached": 0}
                           for _ in range(513)]
                samples[0][field] = LIMIT
                samples[256][field] = 1
                expected = {"input": 0, "output": 0, "cached": 0, "hit": None}
                expected[field] = None
                if field == "cached":
                    samples[0]["input"] = LIMIT
                    samples[256]["input"] = 1
                    expected["input"] = None
                with patch.object(_totals, "_python_totals") as fallback:
                    self.assertEqual(_totals.totals(samples), expected)
                fallback.assert_not_called()
                self.assert_staging([256, 256, 1])
                self.native.call.assert_any_call("ccc_merge_count", -1, 0)

    def test_unavailable_malformed_and_exception_fall_back_to_full_samples(self):
        modes = ("missing_merge", "merge_error", "bad_merge", "missing_sums",
                 "malformed_sums", "sum_error")
        for mode in modes:
            with self.subTest(mode=mode):
                self.native.reset_mock()
                self.native.sum_columns.side_effect = self.sum_rows
                merges = 0

                def call(name, *args):
                    nonlocal merges
                    if name == "ccc_merge_count":
                        merges += 1
                        if mode == "missing_merge":
                            return None
                        if mode == "merge_error" and merges == 4:
                            raise RuntimeError("merge unavailable")
                        if mode == "bad_merge":
                            return True
                    return self.dispatch(name, *args)

                def sums(rows, fields):
                    if mode == "missing_sums":
                        return None
                    if mode == "malformed_sums":
                        return (0, 0)
                    if mode == "sum_error":
                        raise RuntimeError("sum unavailable")
                    return self.sum_rows(rows, fields)

                self.native.call.side_effect = call
                self.native.sum_columns.side_effect = sums
                samples = self.samples(513)
                expected = _totals._python_totals(samples)
                with patch.object(_totals, "_python_totals",
                                  wraps=_totals._python_totals) as fallback:
                    self.assertEqual(_totals.totals(samples), expected)
                fallback.assert_called_once_with(samples)
                self.assertIs(fallback.call_args.args[0], samples)
                sizes = [len(call.args[0])
                         for call in self.native.sum_columns.call_args_list]
                self.assert_staging([256, 256] if mode == "merge_error" else [256])
                self.assertTrue(all(size <= 256 for size in sizes))
                self.assertFalse(any(call.args[0] == "ccc_hit"
                                     for call in self.native.call.call_args_list))


if __name__ == "__main__":
    unittest.main()
