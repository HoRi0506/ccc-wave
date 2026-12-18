"""Exercise optional storage aggregation without requiring a native install."""

from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import storage_totals


MAX_COUNT = 10**12


class TupleSubclass(tuple):
    pass


class IntSubclass(int):
    pass


class StorageTotalsTests(unittest.TestCase):
    def assert_totals(self, actual, expected):
        self.assertEqual(actual, expected)
        self.assertEqual(list(actual), list(expected))
        for category, values in actual.items():
            self.assertIs(type(values), tuple)
            for value, wanted in zip(values, expected[category]):
                self.assertIs(type(value), type(wanted))

    def assert_calls(self, calls, expected):
        self.assertEqual(calls, expected)
        for rows, fields in calls:
            self.assertIs(type(rows), list)
            self.assertGreater(len(rows), 0)
            self.assertLessEqual(len(rows), 256)
            self.assertIs(type(fields), tuple)
            self.assertEqual(fields, (0, 1))
            for field in fields:
                self.assertIs(type(field), int)
            for row in rows:
                self.assertIs(type(row), tuple)
                self.assertEqual(len(row), 4)
                for value in row:
                    self.assertIs(type(value), int)
                self.assertEqual(row[2:], (-1, -2))
                for value in row[:2]:
                    self.assertGreaterEqual(value, 0)
                    self.assertLessEqual(value, MAX_COUNT)

    def test_native_dispatch_global_batches_and_one_pass(self):
        source = [(str(i % 7), i % 3, i % 5) for i in range(600)]
        seen, calls, positions = [], [], []

        def generate():
            for row in source:
                seen.append(row)
                yield row

        def native(rows, fields):
            calls.append((rows, fields))
            positions.append(len(seen))
            return (101, 202)

        expected_calls, expected_positions, expected = [], [], {}
        for start in range(0, len(source), 256):
            grouped = {}
            chunk = source[start:start + 256]
            for category, logical, allocated in chunk:
                grouped.setdefault(category, []).append((logical, allocated, -1, -2))
            self.assertLessEqual(sum(map(len, grouped.values())), 256)
            for category, batch in grouped.items():
                expected_calls.append((batch, (0, 1)))
                expected_positions.append(start + len(chunk))
                count, logical, allocated = expected.get(category, (0, 0, 0))
                expected[category] = (count + len(batch), logical + 101, allocated + 202)
        with patch.object(storage_totals, 'native_metrics', SimpleNamespace(sum_columns=native)):
            result = storage_totals.summarize(generate())
        self.assert_totals(result, expected)
        self.assert_calls(calls, expected_calls)
        self.assertEqual(positions, expected_positions)
        self.assertEqual(seen, source)

    def test_empty(self):
        calls = []

        def native(rows, fields):
            calls.append((rows, fields))
            return (91, 92)

        with patch.object(storage_totals, 'native_metrics', SimpleNamespace(sum_columns=native)):
            result = storage_totals.summarize(iter(()))
        self.assert_totals(result, {})
        self.assertEqual(calls, [])

    def test_unavailable_preserves_order_zero_and_duplicates(self):
        rows = [('b', 0, 0), ('a', 2, 3), ('b', 0, 0), ('a', 2, 3)]
        with patch.object(storage_totals, 'native_metrics', None):
            result = storage_totals.summarize(iter(rows))
        self.assert_totals(result, {'b': (2, 0, 0), 'a': (2, 4, 6)})

    def test_malformed_results_replay_entire_group(self):
        malformed = [
            None, [91, 92], TupleSubclass((91, 92)),
            (IntSubclass(91), 92), (91, IntSubclass(92)),
            (91.0, 92), (91, 92.0), (True, 92), (91, False),
            (-1, 92), (91, -1), (-2, 92), (91, -2),
            (MAX_COUNT + 1, 92), (91, MAX_COUNT + 1),
            (), (91,), (91, 92, 93),
        ]
        expected_calls = [([(1, 2, -1, -2), (3, 4, -1, -2)], (0, 1))]
        for candidate in malformed:
            with self.subTest(candidate=candidate):
                calls = []

                def native(rows, fields):
                    calls.append((rows, fields))
                    return candidate

                adapter = SimpleNamespace(sum_columns=native)
                with patch.object(storage_totals, 'native_metrics', adapter):
                    result = storage_totals.summarize([('a', 1, 2), ('a', 3, 4)])
                self.assert_totals(result, {'a': (2, 4, 6)})
                self.assert_calls(calls, expected_calls)

    def test_adapter_exceptions(self):
        for error in (RuntimeError('unavailable'), AssertionError('adapter failure')):
            with self.subTest(error=error):
                calls = []

                def native(rows, fields):
                    calls.append((rows, fields))
                    raise error

                with patch.object(storage_totals, 'native_metrics', SimpleNamespace(sum_columns=native)):
                    result = storage_totals.summarize([('a', 1, 2), ('a', 3, 4)])
                self.assert_totals(result, {'a': (2, 4, 6)})
                self.assert_calls(calls, [([(1, 2, -1, -2), (3, 4, -1, -2)], (0, 1))])

    def test_unsupported_values_flush_before_original_arithmetic(self):
        events, calls = [], []

        class OriginalArithmetic:
            def __radd__(self, other):
                events.append('python')
                return other + 7

        def native(rows, fields):
            calls.append((rows, fields))
            events.append('native')
            return (sum(row[0] for row in rows), sum(row[1] for row in rows))

        rows = [
            ('a', 1, 2), ('b', True, 0), ('a', 3, 4), ('b', -2, 5),
            ('a', MAX_COUNT + 1, 0), ('c', IntSubclass(2), 3),
            ('d', 1.5, 2.5), ('a', 0, 0), ('e', OriginalArithmetic(), 0),
            ('f', 0, False), ('g', 0, -3), ('h', 0, MAX_COUNT + 1),
            ('i', 0, IntSubclass(4)),
        ]
        with patch.object(storage_totals, 'native_metrics', SimpleNamespace(sum_columns=native)):
            result = storage_totals.summarize(iter(rows))
        self.assert_totals(result, {
            'a': (4, MAX_COUNT + 5, 6), 'b': (2, -1, 5), 'c': (1, 2, 3),
            'd': (1, 1.5, 2.5), 'e': (1, 7, 0), 'f': (1, 0, 0),
            'g': (1, 0, -3), 'h': (1, 0, MAX_COUNT + 1), 'i': (1, 0, 4),
        })
        self.assert_calls(calls, [
            ([(1, 2, -1, -2)], (0, 1)), ([(3, 4, -1, -2)], (0, 1)),
            ([(0, 0, -1, -2)], (0, 1)),
        ])
        self.assertEqual(events, ['native', 'native', 'native', 'python'])

    def test_valid_rows_after_non_integer_totals_keep_arithmetic_order(self):
        for native_enabled in (False, True):
            for initial in ((1e16, 0), (0, 1e16)):
                with self.subTest(native_enabled=native_enabled, initial=initial):
                    calls = []

                    def native(rows, fields):
                        calls.append((rows, fields))
                        return (91, 92)

                    adapter = SimpleNamespace(sum_columns=native) if native_enabled else None
                    rows = [('a', initial[0], initial[1]), ('a', 1, 1), ('a', 1, 1)]
                    with patch.object(storage_totals, 'native_metrics', adapter):
                        result = storage_totals.summarize(iter(rows))
                    self.assert_totals(result, {
                        'a': (3, initial[0] + 1 + 1, initial[1] + 1 + 1),
                    })
                    self.assertEqual(calls, [])

    def test_overflow_and_arbitrary_precision_merging(self):
        for value in (MAX_COUNT, MAX_COUNT // 256):
            with self.subTest(value=value):
                calls = []

                def native(rows, fields):
                    calls.append((rows, fields))
                    sums = tuple(sum(row[field] for row in rows) for field in fields)
                    return tuple(total if total <= MAX_COUNT else -1 for total in sums)

                source = [('a', value, value)] * 600
                with patch.object(storage_totals, 'native_metrics', SimpleNamespace(sum_columns=native)):
                    result = storage_totals.summarize(iter(source))
                self.assert_totals(result, {'a': (600, 600 * value, 600 * value)})
                self.assert_calls(calls, [
                    ([(value, value, -1, -2)] * size, (0, 1)) for size in (256, 256, 88)
                ])

    def test_standalone_without_payload_or_pythonpath(self):
        script = (
            'import runpy, sys\n'
            'module = runpy.run_path(sys.argv[1])\n'
            'assert module["native_metrics"] is None\n'
            'print(module["summarize"](iter([("x", 2, 3), ("x", 3, 4)])))\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, '-I', '-S', '-B', '-c', script,
                 str(Path(storage_totals.__file__).resolve())],
                cwd=directory, capture_output=True, text=True, check=True,
            )
        self.assertEqual(result.stdout, "{'x': (2, 5, 7)}\n")


if __name__ == '__main__':
    unittest.main()
