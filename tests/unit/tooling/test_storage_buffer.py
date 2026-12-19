import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "storage"))
import storage_totals


def _expected(rows):
    totals = {}
    for category, logical, allocated in rows:
        count, logical_sum, allocated_sum = totals.get(category, (0, 0, 0))
        totals[category] = (count + 1, logical_sum + logical, allocated_sum + allocated)
    return totals


def _native(mode="valid"):
    def grouped(row_count, group_count, buffer):
        outputs = [[0, 0, 0] for _ in range(group_count)]
        for index in range(row_count):
            offset = index * 3
            group = buffer[offset]
            outputs[group][0] += 1
            outputs[group][1] += buffer[offset + 1]
            outputs[group][2] += buffer[offset + 2]
        for group, output in enumerate(outputs):
            offset = group * 3
            buffer[offset] = output[0]
            buffer[offset + 1] = output[1]
            buffer[offset + 2] = output[2]
        offset = (group_count - 1) * 3
        if mode == "count":
            buffer[offset] += 1
        elif mode == "logical":
            buffer[offset + 1] = storage_totals._MAX_COUNT + 1
        elif mode == "allocated":
            buffer[offset + 2] = -1
        elif mode == "failure":
            return 0
        elif mode == "exception":
            raise RuntimeError("native failure after writing output")
        return 1

    function = Mock(side_effect=grouped)
    native = SimpleNamespace(
        _load=Mock(return_value={"ccc_storage_groups": function}),
        sum_columns=Mock(
            side_effect=lambda rows, columns: tuple(
                sum(row[column] for row in rows) for column in columns
            )
        ),
    )
    return native, function


class StorageBufferTests(unittest.TestCase):
    def test_helper_returns_owned_array_and_sets_signature(self):
        import ctypes

        batches = {
            str(group): [(group + 1, group + 10, -1, -2)] * 2
            for group in range(8)
        }
        native, function = _native()
        with patch.object(storage_totals, "native_metrics", native):
            result = storage_totals._grouped_partials(batches)
        self.assertIsInstance(result, ctypes.Array)
        self.assertIs(result, function.call_args.args[2])
        self.assertEqual(len(result), 16 * 3)
        self.assertEqual(
            function.argtypes,
            [ctypes.c_int64, ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)],
        )
        self.assertIs(function.restype, ctypes.c_int64)
        for group in range(8):
            self.assertEqual(result[group * 3], 2)
            self.assertEqual(result[group * 3 + 1], 2 * (group + 1))
            self.assertEqual(result[group * 3 + 2], 2 * (group + 10))

    def test_distinct_sums_across_full_and_partial_batches(self):
        rows = [(str(index % 13), index + 3, index * 3 + 7) for index in range(600)]
        native, function = _native()
        with patch.object(storage_totals, "native_metrics", native):
            result = storage_totals.summarize(iter(rows))
        self.assertEqual(result, _expected(rows))
        self.assertEqual([call.args[0] for call in function.call_args_list], [256, 256, 88])
        self.assertEqual([call.args[1] for call in function.call_args_list], [13, 13, 13])
        native.sum_columns.assert_not_called()

    def test_invalid_last_triple_falls_back_without_applying_earlier_partials(self):
        rows = [(str(index % 8), index + 2, index * 7 + 1) for index in range(300)]
        for mode in ("count", "logical", "allocated"):
            with self.subTest(mode=mode):
                native, function = _native(mode)
                with patch.object(storage_totals, "native_metrics", native):
                    result = storage_totals.summarize(iter(rows))
                self.assertEqual(result, _expected(rows))
                self.assertEqual(function.call_count, 2)
                self.assertEqual(native.sum_columns.call_count, 16)

    def test_original_generator_is_consumed_once_and_order_is_preserved(self):
        categories = ["zeta", "alpha", "omega", "beta", "delta", "eta", "gamma", "iota"]
        rows = [(categories[index % 8], index, index + 5) for index in range(530)]
        visited = []

        def original():
            for index, row in enumerate(rows):
                visited.append(index)
                yield row

        stream = original()

        class OnePass:
            def __init__(self):
                self.iterations = 0

            def __iter__(self):
                self.iterations += 1
                return stream

        source = OnePass()
        native, function = _native()
        with patch.object(storage_totals, "native_metrics", native):
            result = storage_totals.summarize(source)
        self.assertEqual(source.iterations, 1)
        self.assertEqual(visited, list(range(len(rows))))
        self.assertEqual(list(result), categories)
        self.assertEqual(result, _expected(rows))
        self.assertEqual(function.call_count, 3)

    def test_unsupported_values_preserve_per_row_arithmetic(self):
        rows = [("zeta", 10**12, 10**12)]
        rows.extend((str(index), index, index + 1) for index in range(8))
        rows.extend([
            ("zeta", 0.00001, 0.00001),
            ("zeta", -(10**12), -(10**12)),
            ("zeta", 1, 1),
            ("alpha", True, False),
            ("alpha", 10**12 + 1, 2),
            ("alpha", 0.5, 0.25),
        ])
        native, _ = _native()
        with patch.object(storage_totals, "native_metrics", native):
            result = storage_totals.summarize(iter(rows))
        self.assertEqual(result, _expected(rows))
        self.assertEqual(list(result), list(_expected(rows)))

    def test_row_lists_survive_every_flush_path(self):
        modes = (
            "valid", "count", "logical", "allocated", "failure", "exception",
            "small", "sum_invalid", "sum_exception",
        )
        for mode in modes:
            with self.subTest(mode=mode):
                group_count = 7 if mode == "small" else 8
                batches = {
                    str(group): [(group + 1, group + 4, -1, -2)] * 2
                    for group in range(group_count)
                }
                originals = list(batches.values())
                snapshots = [list(rows) for rows in originals]
                expected = {
                    category: (2, 2 * rows[0][0], 2 * rows[0][1])
                    for category, rows in batches.items()
                }
                native, function = _native("failure" if mode.startswith("sum_") else mode)
                if mode == "sum_invalid":
                    native.sum_columns.side_effect = None
                    native.sum_columns.return_value = (-1, -1)
                elif mode == "sum_exception":
                    native.sum_columns.side_effect = RuntimeError("sum failure")
                totals = {}
                with patch.object(storage_totals, "native_metrics", native):
                    storage_totals._flush(totals, batches)
                self.assertEqual(totals, expected)
                self.assertEqual(batches, {})
                self.assertEqual(originals, snapshots)
                if mode == "small":
                    function.assert_not_called()
                elif mode == "valid":
                    native.sum_columns.assert_not_called()
                for call in native.sum_columns.call_args_list:
                    self.assertTrue(any(call.args[0] is rows for rows in originals))

    def test_standalone_import_and_summary_without_ctypes(self):
        rows = [(str(index), index + 1, index + 5) for index in range(8)]
        spec = importlib.util.spec_from_file_location(
            "_storage_totals_without_ctypes", storage_totals.__file__
        )
        module = importlib.util.module_from_spec(spec)
        native, function = _native()
        with patch.dict(sys.modules, {"ctypes": None, "native_metrics": None}):
            spec.loader.exec_module(module)
            default_native = module.native_metrics
            standalone_result = module.summarize(iter(rows))
            module.native_metrics = native
            fallback_result = module.summarize(iter(rows))
        self.assertIsNone(default_native)
        self.assertEqual(standalone_result, _expected(rows))
        self.assertEqual(fallback_result, _expected(rows))
        function.assert_not_called()
        self.assertEqual(native.sum_columns.call_count, 8)


if __name__ == "__main__":
    unittest.main()
