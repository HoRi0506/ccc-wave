"""Exercise owned counts buffers with flat imports and mocked native calls."""

import ctypes
import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_USAGE = Path(__file__).resolve().parents[3] / "wave" / "usage"
with mock.patch.object(sys, "path", [str(_USAGE)] + sys.path):
    batch_counts = importlib.import_module("batch_counts")
    native_metrics = importlib.import_module("native_metrics")


class CountsBufferTests(unittest.TestCase):
    fields = (0, 1, 2, 3)

    def setUp(self):
        self.rows = []
        self.calls = []
        self.functions = {"ccc_sum": self._sum}
        for name, value in (
            ("_ctypes", ctypes),
            ("_batch_counts", batch_counts),
            ("_load", mock.Mock(return_value=self.functions)),
        ):
            patcher = mock.patch.object(native_metrics, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _record(self, row_count, array):
        self.assertIs(type(row_count), int)
        self.assertEqual(row_count, len(self.rows))
        self.assertIsInstance(array, ctypes.Array)
        self.assertIs(type(array)._type_, ctypes.c_int64)
        self.assertEqual(ctypes.sizeof(array), row_count * 32)
        self.assertEqual(list(array), [cell for row in self.rows for cell in row])
        self.calls.append((row_count, array))

    def _sum(self, field, row_count, array):
        self._record(row_count, array)
        return sum(array[index * 4 + field] for index in range(row_count))

    def _expected(self):
        return tuple(sum(row[field] for row in self.rows) for field in self.fields)

    def test_nonempty_scalar_buffers_use_one_validated_pack(self):
        for row_count in (1, 2, 3, 16, 63, 64, 65, 4096):
            with self.subTest(rows=row_count):
                self.rows = [(index, index + 1, 2, 3)
                             for index in range(row_count)]
                self.calls.clear()
                with mock.patch.object(batch_counts, "pack_rows",
                                       wraps=batch_counts.pack_rows) as packing:
                    with mock.patch.object(native_metrics, "_valid_rows",
                                           wraps=native_metrics._valid_rows) as validation:
                        result = native_metrics.sum_columns(self.rows, self.fields)
                self.assertEqual(result, self._expected())
                packing.assert_called_once_with(self.rows, row_count, ctypes)
                validation.assert_not_called()
                self.assertEqual(len(self.calls), 4)
                self.assertTrue(all(array is self.calls[0][1]
                                    for _, array in self.calls))

    def test_batch_export_borrows_the_same_packed_array(self):
        class Counts(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int64)
                        for name in ("input", "output", "cached", "written")]

        def batch(row_count, array):
            self._record(row_count, array)
            return Counts(*(sum(array[index * 4 + field]
                                for index in range(row_count))
                            for field in self.fields))

        batch.restype = Counts
        self.functions["ccc_sum_batch"] = batch
        for row_count in (3, 16, 63, 4096):
            with self.subTest(rows=row_count):
                self.calls.clear()
                self.rows = [(index, 2, 3, 4) for index in range(row_count)]
                self.assertEqual(native_metrics.sum_columns(self.rows, self.fields),
                                 self._expected())
                self.assertEqual(len(self.calls), 1)

    def test_missing_helper_uses_scalar_fallback(self):
        legacy = SimpleNamespace(sum_columns=mock.Mock(
            side_effect=AssertionError("missing helper must use scalar fallback")))
        for helper in (None, legacy):
            with self.subTest(helper=helper):
                self.rows = [(1, 2, 3, 4)] * 65
                self.calls.clear()
                with mock.patch.object(native_metrics, "_batch_counts", helper):
                    result = native_metrics.sum_columns(self.rows, self.fields)
                self.assertEqual(result, self._expected())
                self.assertEqual(len(self.calls), 4)

    def test_exact_i64_boundary_cells(self):
        for row_count in (3, 16, 63, 64):
            with self.subTest(rows=row_count):
                self.rows = [(0, 0, 0, 0)] * row_count
                self.rows[-1] = (-(2 ** 63), 2 ** 63 - 1, -1, 1)
                self.assertEqual(native_metrics.sum_columns(self.rows, self.fields),
                                 self._expected())

    def test_invalid_cells_at_end_never_reach_native(self):
        class IntSubclass(int):
            pass

        for row_count in (3, 16, 63, 64, 65):
            for value in (True, False, IntSubclass(1), 1.0, None,
                          -(2 ** 63) - 1, 2 ** 63):
                for field in self.fields:
                    with self.subTest(rows=row_count, value=value, field=field):
                        self.rows = [(0, 0, 0, 0)] * row_count
                        last = [0, 0, 0, 0]
                        last[field] = value
                        self.rows[-1] = tuple(last)
                        self.assertIsNone(native_metrics.sum_columns(
                            self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_invalid_row_shape_at_end_never_reaches_native(self):
        class TupleSubclass(tuple):
            pass

        for row_count in (3, 16, 63, 64, 65):
            for row in ([0, 0, 0, 0], (0, 0, 0), (0, 0, 0, 0, 0),
                        TupleSubclass((0, 0, 0, 0))):
                with self.subTest(rows=row_count, row=row):
                    self.rows = [(0, 0, 0, 0)] * row_count
                    self.rows[-1] = row
                    self.assertIsNone(native_metrics.sum_columns(
                        self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_packer_rejects_mismatched_or_invalid_counts(self):
        rows = [(0, 0, 0, 0)] * 64
        for count in (63, 65, True, -1, 2 ** 63, 64.0):
            with self.subTest(count=count):
                self.assertIsNone(batch_counts.pack_rows(rows, count, ctypes))

    def test_insufficient_packed_capacity_never_reaches_native(self):
        for row_count in (3, 16, 63, 64):
            with self.subTest(rows=row_count):
                self.rows = [(0, 0, 0, 0)] * row_count
                short_array = (ctypes.c_int64 * ((row_count - 1) * 4))()
                with mock.patch.object(batch_counts, "pack_rows", return_value=short_array):
                    self.assertIsNone(native_metrics.sum_columns(self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_size_drift_during_packing_never_reaches_native(self):
        original = batch_counts._ROW_STRUCT.pack_into
        for grow in (False, True):
            for row_count in (3, 16, 63, 64, 65):
                with self.subTest(grow=grow, rows=row_count):
                    self.rows = [(1, 2, 3, 4)] * row_count

                    def pack_into(array, offset, *cells):
                        original(array, offset, *cells)
                        if offset == 0:
                            if grow:
                                self.rows.append((5, 6, 7, 8))
                            else:
                                self.rows.pop()

                    packer = SimpleNamespace(pack_into=pack_into)
                    with mock.patch.object(batch_counts, "_ROW_STRUCT", packer):
                        self.assertIsNone(native_metrics.sum_columns(
                            self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_size_drift_after_packing_never_reaches_native(self):
        original = batch_counts.pack_rows

        def pack_rows(rows, row_count, ctypes_module):
            array = original(rows, row_count, ctypes_module)
            rows.append((5, 6, 7, 8))
            return array

        for row_count in (3, 16, 63, 64):
            with self.subTest(rows=row_count):
                self.rows = [(1, 2, 3, 4)] * row_count
                with mock.patch.object(batch_counts, "pack_rows", side_effect=pack_rows):
                    self.assertIsNone(native_metrics.sum_columns(self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_small_path_size_drift_never_reaches_native(self):
        self.rows = [(1, 2, 3, 4)] * 63
        original = batch_counts.pack_rows

        def pack_rows(rows, row_count, ctypes_module):
            array = original(rows, row_count, ctypes_module)
            rows.append((5, 6, 7, 8))
            return array

        with mock.patch.object(batch_counts, "pack_rows", side_effect=pack_rows):
            self.assertIsNone(native_metrics.sum_columns(self.rows, self.fields))
        self.assertEqual(self.calls, [])

    def test_size_drift_between_scalar_calls_stops_fallback(self):
        def scalar(field, row_count, array):
            result = self._sum(field, row_count, array)
            self.rows.append((5, 6, 7, 8))
            return result

        self.functions["ccc_sum"] = scalar
        for row_count in (3, 16, 63, 64):
            with self.subTest(rows=row_count):
                self.calls.clear()
                self.rows = [(1, 2, 3, 4)] * row_count
                self.assertIsNone(native_metrics.sum_columns(self.rows, self.fields))
                self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
