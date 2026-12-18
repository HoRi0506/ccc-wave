"""Standalone cache summary tests; no installed CCC library is required."""

import builtins
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock


MAX_COUNT = 10**12
SOURCE = (Path(__file__).resolve().parents[3]
          / "tools" / "cache_analysis" / "cache_usage.py")


def load_usage(native=None):
    spec = importlib.util.spec_from_file_location("_offline_cache_usage", SOURCE)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"native_metrics": native}):
        spec.loader.exec_module(module)
    return module


def reference(rows):
    total = cached = output = 0
    for row_total, row_cached, row_output in rows:
        total += row_total
        cached += row_cached
        output += row_output
    return {"input": total, "cached": cached, "output": output,
            "hit": None if total == 0 else cached / total}


class OfflineCacheTests(unittest.TestCase):
    def setUp(self):
        self.native_calls = []
        self.adapter = mock.Mock(side_effect=self.native_sum)
        self.usage = load_usage(SimpleNamespace(sum_columns=self.adapter))

    def native_sum(self, rows, fields):
        self.native_calls.append((rows, fields))
        totals = tuple(sum(row[field] for row in rows) for field in fields)
        return tuple(value if value <= MAX_COUNT else -1 for value in totals)

    def tearDown(self):
        # Assert outside the adapter so product exception handling cannot
        # swallow a failed check and make an invalid dispatch pass.
        for rows, fields in self.native_calls:
            self.assertIs(type(rows), list)
            self.assertGreater(len(rows), 0)
            self.assertLessEqual(len(rows), 256)
            self.assertEqual(fields, (0, 2, 1))
            for row in rows:
                self.assertIs(type(row), tuple)
                self.assertEqual(len(row), 4)
                self.assertTrue(all(type(value) is int for value in row))
                self.assertEqual(row[3], -2)

    def test_dispatch_encoding_and_unrounded_ratio(self):
        rows = [(2, 1, 5), (1, 0, 2)]
        self.assertEqual(self.usage.summarize(rows), reference(rows))
        self.adapter.assert_called_once_with(
            [(2, 5, 1, -2), (1, 2, 0, -2)], (0, 2, 1))
        self.assertEqual(self.usage.summarize([(3, 1, 0)])["hit"], 1 / 3)

    def test_valid_native_result_is_consumed_in_requested_order(self):
        self.adapter.side_effect = None
        for result in ((9, 4, 6), (9, 4, 16)):
            with self.subTest(result=result):
                self.adapter.reset_mock()
                self.adapter.return_value = result
                actual = self.usage.summarize([(2, 1, 5), (1, 0, 2)])
                self.assertEqual(actual, {"input": 9, "cached": 4,
                                          "output": result[2], "hit": 4 / 9})
                self.adapter.assert_called_once_with(
                    [(2, 5, 1, -2), (1, 2, 0, -2)], (0, 2, 1))

    def test_empty_and_zero(self):
        self.assertEqual(self.usage.summarize([]), reference([]))
        self.adapter.assert_not_called()
        self.assertEqual(self.usage.summarize([(0, 0, 0)]), reference([(0, 0, 0)]))

    def test_exact_batch_boundary(self):
        for count, sizes in ((255, [255]), (256, [256]), (257, [256, 1])):
            with self.subTest(count=count):
                self.adapter.reset_mock()
                rows = [(3, 1, 2)] * count
                self.assertEqual(self.usage.summarize(rows), reference(rows))
                self.assertEqual([len(call.args[0])
                                  for call in self.adapter.call_args_list], sizes)

    def test_single_pass_generator_is_bounded(self):
        produced = []
        checkpoints = []

        def rows():
            for index in range(600):
                produced.append(index)
                yield (3, 1, 2)

        def adapter(batch, fields):
            checkpoints.append(len(produced))
            return self.native_sum(batch, fields)

        self.adapter.side_effect = adapter
        self.assertEqual(self.usage.summarize(rows()), reference([(3, 1, 2)] * 600))
        self.assertEqual(checkpoints, [256, 512, 600])
        self.assertEqual(produced, list(range(600)))

    def test_iterable_is_entered_once(self):
        class Once:
            def __init__(self):
                self.entered = False

            def __iter__(self):
                if self.entered:
                    raise AssertionError("iterable reread")
                self.entered = True
                yield (8, 2, 3)

        self.assertEqual(self.usage.summarize(Once()), reference([(8, 2, 3)]))

    def test_inclusive_native_limit(self):
        rows = [(MAX_COUNT, MAX_COUNT, MAX_COUNT), (0, 0, 0)]
        self.assertEqual(self.usage.summarize(rows), reference(rows))
        self.adapter.assert_called_once()

    def test_batch_overflow_replays_python(self):
        for rows in (
            [(MAX_COUNT, MAX_COUNT, MAX_COUNT)] * 2,
            [(1, 0, MAX_COUNT), (1, 0, 1)],
        ):
            with self.subTest(rows=rows):
                self.assertEqual(self.usage.summarize(iter(rows)), reference(rows))

    def test_python_accumulation_across_batches_is_unbounded(self):
        rows = [(MAX_COUNT, MAX_COUNT, MAX_COUNT)] * 513
        self.assertEqual(self.usage.summarize(iter(rows)), reference(rows))
        self.assertEqual(self.adapter.call_count, 3)

    def test_unsupported_rows_flush_then_keep_python_arithmetic(self):
        rows = [(10, 3, 2), (True, False, True),
                (10**100, 10**99, 10**101), (7, 2, 1)]
        self.assertEqual(self.usage.summarize(iter(rows)), reference(rows))
        self.assertEqual(self.adapter.call_args_list, [
            mock.call([(10, 2, 3, -2)], (0, 2, 1)),
            mock.call([(7, 1, 2, -2)], (0, 2, 1)),
        ])

    def test_unsafe_rows_are_never_dispatched(self):
        class IntSubclass(int):
            pass

        for row in ((-1, 0, 0), (1, 2, 0), (1, 0, -1),
                    (MAX_COUNT + 1, 0, 0), (1, 0, MAX_COUNT + 1),
                    (IntSubclass(3), 1, 0), (True, False, True)):
            with self.subTest(row=row):
                self.adapter.reset_mock()
                self.assertEqual(self.usage.summarize([row]), reference([row]))
                self.adapter.assert_not_called()

    def test_float_arithmetic_preserves_row_order(self):
        rows = [(3, 1, 2), (1e16, 0.0, 0.0), (1, 0, 0), (1, 0, 0)]
        self.assertEqual(self.usage.summarize(rows), reference(rows))
        self.adapter.assert_called_once_with([(3, 2, 1, -2)], (0, 2, 1))

    def test_original_arithmetic_error_after_flush(self):
        with self.assertRaises(TypeError):
            self.usage.summarize([(3, 1, 2), ("invalid", 0, 0)])
        self.adapter.assert_called_once()

    def test_malformed_native_responses_replay_same_batch(self):
        class TupleSubclass(tuple):
            pass

        responses = [None, [], (1, 0), (1, 0, 0, 0),
                     (True, 0, 0), (1, False, 0), (1, 0, False),
                     (1.0, 0, 0), (-1, 0, 0), (1, -1, 0), (1, 0, -1),
                     (MAX_COUNT + 1, 0, 0), (1, 0, MAX_COUNT + 1),
                     (1, 2, 0), TupleSubclass((1, 0, 0))]
        rows = [(8, 3, 2), (7, 1, 5)]
        self.adapter.side_effect = None
        for response in responses:
            with self.subTest(response=response):
                self.adapter.return_value = response
                self.assertEqual(self.usage.summarize(iter(rows)), reference(rows))

    def test_native_exception_falls_back_for_each_batch(self):
        self.adapter.side_effect = RuntimeError("native unavailable")
        rows = [(3, 1, 2)] * 257
        self.assertEqual(self.usage.summarize(iter(rows)), reference(rows))
        self.assertEqual(self.adapter.call_count, 2)

    def test_missing_or_noncallable_adapter_uses_unbuffered_path(self):
        rows = [(True, False, True), (10**100, 2, 3), (3, 1, 2)]
        for native in (None, SimpleNamespace(), SimpleNamespace(sum_columns=3)):
            with self.subTest(native=native):
                usage = load_usage(native)
                with mock.patch.object(usage, "_sum_batch", side_effect=AssertionError):
                    self.assertEqual(usage.summarize(iter(rows)), reference(rows))

    def test_import_exception_is_optional(self):
        original_import = builtins.__import__

        def failing_import(name, *args, **kwargs):
            if name == "native_metrics":
                raise RuntimeError("broken installation")
            return original_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=failing_import):
            usage = load_usage()
        self.assertEqual(usage.summarize([(3, 1, 2)]), reference([(3, 1, 2)]))

    def test_adapter_lookup_exception_is_optional(self):
        class BrokenNative:
            @property
            def sum_columns(self):
                raise RuntimeError("broken adapter")

        usage = load_usage(BrokenNative())
        self.assertEqual(usage.summarize([(3, 1, 2)]), reference([(3, 1, 2)]))
