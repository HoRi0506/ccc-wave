import ctypes
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import storage_totals


def expected_totals(rows):
    totals = {}
    for category, logical, allocated in rows:
        count, logical_sum, allocated_sum = totals.get(category, (0, 0, 0))
        totals[category] = (count + 1, logical_sum + logical, allocated_sum + allocated)
    return totals


class GroupedStorageTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SimpleNamespace(
            _load=Mock(return_value={}),
            sum_columns=Mock(side_effect=lambda rows, columns: (
                sum(row[0] for row in rows), sum(row[1] for row in rows)
            )),
        )
        self.patch = patch.object(storage_totals, "native_metrics", self.adapter)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.calls = []

    def install_grouped(self, change=None, result=1, after=None):
        self.calls = []

        def aggregate(n, groups, buffer):
            packed = tuple(buffer)
            self.calls.append((n, groups, packed))
            partials = [[0, 0, 0] for _ in range(groups)]
            for offset in range(0, n * 3, 3):
                group, logical, allocated = packed[offset:offset + 3]
                partials[group][0] += 1
                partials[group][1] += logical
                partials[group][2] += allocated
            if change is not None:
                change(partials)
            for group, partial in enumerate(partials):
                for column, value in enumerate(partial):
                    buffer[group * 3 + column] = value
            if after is not None:
                after(buffer)
            return result

        function = Mock(side_effect=aggregate)
        self.adapter._load.return_value = {"ccc_storage_groups": function}
        return function

    def test_multiple_full_batches_for_eight_and_256_categories(self):
        def change(partials):
            for partial in partials:
                partial[1] += 7
                partial[2] += 11

        for categories in (8, 256):
            with self.subTest(categories=categories):
                self.adapter.sum_columns.reset_mock()
                function = self.install_grouped(change=change)
                rows = [("g%d" % (i % categories), i + 1, i + 2) for i in range(512)]
                expected = {
                    name: (count, logical + 14, allocated + 22)
                    for name, (count, logical, allocated) in expected_totals(rows).items()
                }
                self.assertEqual(storage_totals.summarize(iter(rows)), expected)
                self.assertEqual(len(self.calls), 2)
                for batch, actual in enumerate(self.calls):
                    chunk = rows[batch * 256:(batch + 1) * 256]
                    packed = tuple(
                        value
                        for group in range(categories)
                        for name, logical, allocated in chunk
                        if name == "g%d" % group
                        for value in (group, logical, allocated)
                    )
                    self.assertEqual(actual, (256, categories, packed))
                self.adapter.sum_columns.assert_not_called()
                self.assertEqual(function.restype, ctypes.c_int64)
                self.assertEqual(function.argtypes, [
                    ctypes.c_int64, ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)
                ])

    def test_insertion_order_duplicates_and_one_pass(self):
        self.install_grouped()
        names = ["z", "a", "y", "b", "x", "c", "w", "d"]
        rows = [(name, i, i + 1) for i, name in enumerate(names)]
        rows += [rows[0], rows[2], rows[0]]

        class OnePass:
            used = False

            def __iter__(self):
                if self.used:
                    raise AssertionError("input iterated twice")
                self.used = True
                return iter(rows)

        result = storage_totals.summarize(OnePass())
        self.assertEqual(result, expected_totals(rows))
        self.assertEqual(list(result), names)
        packed = tuple(
            value
            for group, category in enumerate(names)
            for name, logical, allocated in rows
            if name == category
            for value in (group, logical, allocated)
        )
        self.assertEqual(self.calls, [(len(rows), 8, packed)])

    def test_last_invalid_partial_does_not_update_any_totals(self):
        rows = [("g%d" % (i % 8), i + 1, i + 2) for i in range(16)]
        for column, value in ((0, 1), (1, -1), (1, 10**12 + 1),
                              (2, -1), (2, 10**12 + 1)):
            with self.subTest(column=column, value=value):
                def change(partials):
                    for partial in partials:
                        partial[1] += 100
                        partial[2] += 200
                    partials[-1][column] = value

                self.install_grouped(change=change)
                self.adapter.sum_columns.reset_mock()
                batches = {}
                totals = {"g0": (3, 40, 50)}
                for name, logical, allocated in rows:
                    batches.setdefault(name, []).append((logical, allocated, -1, -2))
                expected = expected_totals([("g0", 40, 50)] + rows)
                count, logical, allocated = expected["g0"]
                expected["g0"] = (count + 2, logical, allocated)
                storage_totals._flush(totals, batches)
                self.assertEqual(totals, expected)
                self.assertEqual(batches, {})
                self.assertEqual(self.adapter.sum_columns.call_count, 8)

    def test_failure_statuses_and_exception_after_overwrite(self):
        rows = [(str(i), i + 1, i + 2) for i in range(8)]

        def change(partials):
            for partial in partials:
                partial[1] = 999
                partial[2] = 888

        def fail(buffer):
            buffer[0] = -999
            raise RuntimeError("native failure after writing")

        for status in (0, -1, 2, True, 1.0, None):
            with self.subTest(status=status):
                self.install_grouped(change=change, result=status)
                self.assertEqual(storage_totals.summarize(rows), expected_totals(rows))
        self.install_grouped(change=change, after=fail)
        self.assertEqual(storage_totals.summarize(rows), expected_totals(rows))

    def test_missing_adapters_symbols_and_loader_failures(self):
        rows = [(str(i), i, i + 1) for i in range(8)]
        expected = expected_totals(rows)
        with patch.object(storage_totals, "native_metrics", None):
            self.assertEqual(storage_totals.summarize(rows), expected)
        old_adapter = SimpleNamespace(sum_columns=self.adapter.sum_columns)
        with patch.object(storage_totals, "native_metrics", old_adapter):
            self.assertEqual(storage_totals.summarize(rows), expected)
        for functions in (None, {}, {"ccc_sum_columns": object()}, [],
                          {"ccc_storage_groups": object()}):
            with self.subTest(functions=functions):
                self.adapter._load.return_value = functions
                self.assertEqual(storage_totals.summarize(rows), expected)
        self.adapter._load.side_effect = RuntimeError("load failed")
        self.assertEqual(storage_totals.summarize(rows), expected)

    def test_small_batches_keep_column_path(self):
        function = self.install_grouped()
        rows = [(str(i % 7), i, i + 1) for i in range(300)]
        self.assertEqual(storage_totals.summarize(rows), expected_totals(rows))
        function.assert_not_called()
        self.adapter._load.assert_not_called()
        self.assertEqual(self.adapter.sum_columns.call_count, 14)

    def test_huge_integers_and_float_arithmetic_order(self):
        self.install_grouped()
        rows = [(str(i), i, i + 1) for i in range(8)]
        rows += [
            ("float", 1e16, 1e16),
            ("float", 1, 1),
            ("float", -1e16, -1e16),
            ("float", 3, 4),
            ("huge", 10**50, 10**60),
            ("huge", 10**12, 10**12),
            ("negative", -5, -6),
            ("bool", True, False),
        ]
        result = storage_totals.summarize(iter(rows))
        self.assertEqual(result, expected_totals(rows))
        self.assertEqual(result["float"], (4, 3.0, 4.0))
        self.assertEqual(list(result), list(expected_totals(rows)))
        self.assertEqual(len(self.calls), 1)

    def test_empty_input(self):
        function = self.install_grouped()
        self.assertEqual(storage_totals.summarize(iter(())), {})
        function.assert_not_called()
        self.adapter.sum_columns.assert_not_called()


if __name__ == "__main__":
    unittest.main()
