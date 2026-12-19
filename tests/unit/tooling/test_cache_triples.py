"""Offline cache triple dispatch, replay, and arithmetic compatibility."""

import ctypes
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


LIMIT = 10**12


class Counts(ctypes.Structure):
    _fields_ = [
        ("input", ctypes.c_int64),
        ("output", ctypes.c_int64),
        ("cached", ctypes.c_int64),
        ("written", ctypes.c_int64),
    ]


def native_total(count, array):
    totals = [sum(array[row * 3 + field] for row in range(count))
              for field in range(3)]
    if any(value > LIMIT for value in totals):
        return Counts(-1, -1, -1, -1)
    return Counts(totals[0], totals[2], totals[1], 0)


def legacy_total(rows, fields):
    return tuple(sum(row[field] for row in rows) for field in fields)


class CacheTriplesTests(unittest.TestCase):
    def setUp(self):
        path = (Path(__file__).resolve().parents[3]
                / "tools/cache_analysis/cache_usage.py")
        spec = importlib.util.spec_from_file_location("cache_triples_usage", path)
        self.usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.usage)
        self.function = mock.Mock(side_effect=native_total)
        self.function.restype = Counts
        self.adapter = mock.Mock(side_effect=legacy_total)
        self.native = SimpleNamespace(
            _load=mock.Mock(return_value={"ccc_cache_triples": self.function}),
            sum_columns=self.adapter,
        )

    def summarize(self, rows, native):
        with mock.patch.object(self.usage, "native_metrics", native):
            result = self.usage.summarize(rows)
        return result

    def python_summary(self, rows):
        return self.usage._summary(*self.usage._python_totals(rows))

    def test_dispatch_consumes_valid_native_totals(self):
        self.function.side_effect = None
        self.function.return_value = Counts(90, 30, 40, 0)
        result = self.summarize([(7, 2, 11)], self.native)
        self.assertEqual(result, {"input": 90, "cached": 40,
                                  "output": 30, "hit": 40 / 90})
        self.native._load.assert_called_once_with()
        self.function.assert_called_once()
        count, array = self.function.call_args.args
        self.assertEqual(count, 1)
        self.assertEqual(list(array[:3]), [7, 2, 11])
        self.assertIs(array._type_, ctypes.c_int64)
        self.assertEqual(len(array), 256 * 3)
        self.adapter.assert_not_called()

    def test_empty_does_not_call_native(self):
        result = self.summarize(iter(()), self.native)
        self.assertEqual(result, {"input": 0, "cached": 0,
                                  "output": 0, "hit": None})
        self.function.assert_not_called()
        self.adapter.assert_not_called()

    def test_generator_boundaries_reuse_one_buffer(self):
        seen = []
        calls = []

        def rows():
            for index in range(513):
                seen.append(index)
                yield 4, 2, 3

        def capture(count, array):
            calls.append((count, id(array), list(array[:count * 3])))
            return native_total(count, array)

        self.function.side_effect = capture
        result = self.summarize(rows(), self.native)
        self.assertEqual(result, {"input": 2052, "cached": 1026,
                                  "output": 1539, "hit": 0.5})
        self.assertEqual(seen, list(range(513)))
        self.assertEqual([call[0] for call in calls], [256, 256, 1])
        self.assertEqual(len({call[1] for call in calls}), 1)
        for count, _, cells in calls:
            self.assertEqual(cells, [4, 2, 3] * count)
        self.assertEqual(self.function.call_count, 3)
        self.adapter.assert_not_called()

    def test_bad_replies_replay_the_batch(self):
        rows = [(6, 2, 3), (9, 4, 5)]
        replies = [
            None, (15, 8, 6, 0),
            SimpleNamespace(input=15, output=8, cached=6, written=0),
            Counts(-1, -1, -1, -1), Counts(1, 0, 2, 0),
            Counts(LIMIT + 1, 0, 0, 0), Counts(1, LIMIT + 1, 0, 0),
            Counts(1, 0, -1, 0), Counts(1, -1, 0, 0),
            Counts(1, 0, 0, 1), Counts(1, 0, 0, -1),
        ]
        self.function.side_effect = None
        for reply in replies:
            with self.subTest(reply=reply):
                self.function.reset_mock()
                self.function.return_value = reply
                result = self.summarize(iter(rows), self.native)
                self.assertEqual(result, self.python_summary(rows))
                self.function.assert_called_once()
                self.adapter.assert_not_called()

    def test_native_exception_replays_the_batch(self):
        rows = [(6, 2, 3), (9, 4, 5)]
        self.function.side_effect = RuntimeError("native unavailable")
        result = self.summarize(iter(rows), self.native)
        self.assertEqual(result, self.python_summary(rows))
        self.function.assert_called_once()
        self.adapter.assert_not_called()

    def test_limit_values_are_accepted(self):
        rows = [(LIMIT, LIMIT, LIMIT)]
        result = self.summarize(iter(rows), self.native)
        self.assertEqual(result, self.python_summary(rows))
        self.function.assert_called_once()
        self.adapter.assert_not_called()

    def test_overflow_and_huge_integers_preserve_python_totals(self):
        rows = [(LIMIT, LIMIT, LIMIT), (1, 0, 1),
                (10**30, 2, 10**30), (3, 1, 2)]
        result = self.summarize(iter(rows), self.native)
        self.assertEqual(result, self.python_summary(rows))
        self.assertEqual([call.args[0] for call in self.function.call_args_list], [2, 1])
        self.adapter.assert_not_called()

    def test_unsupported_integers_keep_original_arithmetic(self):
        rows = [(2, 1, 3), (True, False, True), (-2, -3, -1),
                (10**30, 0, 10**30), (4, 2, 3)]
        result = self.summarize(iter(rows), self.native)
        self.assertEqual(result, self.python_summary(rows))
        self.assertEqual(self.function.call_count, 2)
        self.adapter.assert_not_called()

    def test_mixed_floats_preserve_each_addition(self):
        rows = [(0, 0, 0), (float(2**53), 0.0, 0.0),
                (1, 0, 0), (1, 0, 0), (-float(2**53), 0.0, 0.0)]
        result = self.summarize(iter(rows), self.native)
        self.assertEqual(result, self.python_summary(rows))
        self.assertEqual(result["input"], 0.0)
        self.assertIs(type(result["input"]), float)
        self.function.assert_called_once()
        self.adapter.assert_not_called()

    def test_native_export_does_not_require_legacy_adapter(self):
        native = SimpleNamespace(_load=self.native._load)
        rows = [(7, 2, 11)]
        result = self.summarize(iter(rows), native)
        self.assertEqual(result, self.python_summary(rows))
        self.function.assert_called_once()
        self.adapter.assert_not_called()

    def test_missing_export_or_loader_retains_legacy_arguments(self):
        rows = [(3, 1, 4), (5, 2, 6)]
        loaders = [None, mock.Mock(return_value={}),
                   mock.Mock(side_effect=RuntimeError("loader unavailable"))]
        for loader in loaders:
            with self.subTest(loader=loader):
                adapter = mock.Mock(side_effect=legacy_total)
                native = SimpleNamespace(sum_columns=adapter)
                if loader is not None:
                    native._load = loader
                result = self.summarize(iter(rows), native)
                self.assertEqual(result, self.python_summary(rows))
                adapter.assert_called_once_with(
                    [(3, 4, 1, -2), (5, 6, 2, -2)], (0, 2, 1))
                self.function.assert_not_called()

    def test_no_adapter_keeps_standalone_behavior(self):
        rows = [(3, 1, 4), (0.5, 0.25, 1.5), (10**30, 0, 0)]
        for native in [None, SimpleNamespace(), SimpleNamespace(_load=lambda: {})]:
            with self.subTest(native=native):
                result = self.summarize(iter(rows), native)
                self.assertEqual(result, self.python_summary(rows))
                self.function.assert_not_called()
                self.adapter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
