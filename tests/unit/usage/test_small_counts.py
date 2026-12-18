"""Owned buffers and batch dispatch using real ctypes layouts."""

import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "wave" / "usage"))
try:
    import batch_counts
finally:
    sys.path.pop(0)


class IntSubclass(int):
    pass


class TupleSubclass(tuple):
    pass


class SmallCountsTests(unittest.TestCase):
    def setUp(self):
        self.native = mock.Mock()
        self.functions = {}
        batch_counts.bind(
            SimpleNamespace(ccc_sum_batch=self.native), self.functions, ctypes
        )
        self.counts = self.native.restype
        self.native.return_value = self.counts(11, 22, 33, 44)
        self.valid_rows = mock.Mock(return_value=True)
        self.valid_array = mock.Mock(return_value=True)
        self.scalar = mock.Mock(
            side_effect=lambda symbol, field, count, array: (11, 22, 33, 44)[field]
        )

    def sum_rows(self, rows, fields):
        return batch_counts.sum_rows(
            rows, fields, len(rows), ctypes, lambda: self.functions,
            self.valid_rows, self.valid_array, self.scalar,
        )

    def test_nonempty_buffers_have_exact_cells_and_use_batch_dispatch(self):
        source = [(-(2 ** 63), 2 ** 63 - 1, -1, 0), (5, 6, 7, 8)]
        for count in (1, 2, 3, 16, 63, 64):
            with self.subTest(count=count):
                rows = source[:1] + [source[1]] * (count - 1)
                original = list(rows)
                self.native.reset_mock()
                self.valid_array.reset_mock()
                with mock.patch.object(
                    batch_counts, "pack_rows", wraps=batch_counts.pack_rows
                ) as pack, mock.patch.object(
                    batch_counts, "sum_columns", wraps=batch_counts.sum_columns
                ) as columns:
                    self.assertEqual(self.sum_rows(rows, (0, 2)), (11, 33))
                pack.assert_called_once_with(rows, count, ctypes)
                columns.assert_called_once()
                self.native.assert_called_once()
                actual_count, array = self.native.call_args.args
                self.assertEqual(actual_count, count)
                self.assertEqual(list(array), [cell for row in rows for cell in row])
                self.assertEqual(ctypes.sizeof(array), count * 32)
                self.valid_array.assert_called_once_with(array, count)
                self.assertEqual(rows, original)
        self.valid_rows.assert_not_called()
        self.scalar.assert_not_called()

    def test_invalid_late_row_is_rejected_before_native_calls(self):
        invalid_rows = [
            (1, 2, 3, True),
            (1, 2, 3, False),
            (1, 2, 3, 2 ** 63),
            (1, 2, 3, -(2 ** 63) - 1),
            (1, 2, 3, IntSubclass(4)),
            [1, 2, 3, 4],
            TupleSubclass((1, 2, 3, 4)),
            (1, 2, 3),
        ]
        for count in (2, 3, 16, 63):
            for invalid in invalid_rows:
                with self.subTest(count=count, row=invalid):
                    rows = [(1, 2, 3, 4)] * (count - 1) + [invalid]
                    original = list(rows)
                    self.assertIsNone(self.sum_rows(rows, (0, 2)))
                    self.assertEqual(rows, original)
        self.valid_rows.assert_not_called()
        self.valid_array.assert_not_called()
        self.native.assert_not_called()
        self.scalar.assert_not_called()

    def test_middle_and_large_rows_use_one_validated_pack(self):
        for count in (3, 16, 63, 64):
            with self.subTest(count=count):
                self.valid_rows.reset_mock()
                rows = [(1, 2, 3, 4)] * count
                with mock.patch.object(
                    batch_counts, "pack_rows", wraps=batch_counts.pack_rows
                ) as pack:
                    array = batch_counts.prepare_rows(
                        rows, count, ctypes, self.valid_rows
                    )
                self.assertEqual(list(array), [1, 2, 3, 4] * count)
                self.valid_rows.assert_not_called()
                pack.assert_called_once_with(rows, count, ctypes)

    def test_zero_rows_keep_validator_and_empty_buffer(self):
        rows = []
        with mock.patch.object(batch_counts, "pack_rows") as pack:
            array = batch_counts.prepare_rows(rows, 0, ctypes, self.valid_rows)
            self.valid_rows.assert_called_once_with(rows)
            self.assertIsInstance(array, ctypes.Array)
            self.assertIs(type(array)._type_, ctypes.c_int64)
            self.assertEqual(list(array), [])
            self.assertEqual(ctypes.sizeof(array), 0)
            self.valid_rows.reset_mock()
            self.valid_rows.return_value = False
            self.assertIsNone(batch_counts.prepare_rows(
                rows, 0, ctypes, self.valid_rows
            ))
            self.valid_rows.assert_called_once_with(rows)
        pack.assert_not_called()

    def test_tiny_buffer_still_requires_array_validation(self):
        self.valid_array.return_value = False
        self.assertIsNone(self.sum_rows([(1, 2, 3, 4)], (0, 2)))
        self.valid_array.assert_called_once()
        self.native.assert_not_called()
        self.scalar.assert_not_called()

    def test_common_fields_and_duplicate_order(self):
        cases = [
            ((0, 1, 2), (11, 22, 33)),
            ((0, 2, 3), (11, 33, 44)),
            ((0, 2), (11, 33)),
            ((3, 3), (44, 44)),
            ((2, 0, 2), (33, 11, 33)),
            ((3, 1, 3, 0), (44, 22, 44, 11)),
        ]
        for fields, expected in cases:
            with self.subTest(fields=fields):
                result = self.sum_rows([(1, 2, 3, 4)], fields)
                self.assertIs(type(result), tuple)
                self.assertEqual(result, expected)
        self.scalar.assert_not_called()

    def test_fields_require_exact_tuple_and_ints(self):
        array = (ctypes.c_int64 * 4)(1, 2, 3, 4)
        invalid_fields = [
            (False, 2), (0, True, 2), (0, 2, IntSubclass(3)),
            (0, IntSubclass(2)), TupleSubclass((0, 2)), [0, 2],
            (), (0,), (0, 1, 2, 3, 0), (-1, 2), (0, 4),
        ]
        for fields in invalid_fields:
            with self.subTest(fields=fields):
                self.assertIsNone(batch_counts.sum_columns(
                    self.functions, fields, 1, array
                ))
        self.native.assert_not_called()

    def test_every_result_field_is_validated_including_unused_fields(self):
        array = (ctypes.c_int64 * 4)(1, 2, 3, 4)
        for index in range(4):
            for invalid in (-2, batch_counts._COUNT_LIMIT + 1):
                with self.subTest(index=index, invalid=invalid):
                    values = [11, 22, 33, 44]
                    values[index] = invalid
                    self.native.return_value = self.counts(*values)
                    self.assertIsNone(batch_counts.sum_columns(
                        self.functions, (0, 2), 1, array
                    ))
        self.native.return_value = self.counts(-1, 0, batch_counts._COUNT_LIMIT, -1)
        self.assertEqual(batch_counts.sum_columns(
            self.functions, (0, 2, 3), 1, array
        ), (-1, batch_counts._COUNT_LIMIT, -1))
        self.native.return_value = object()
        self.assertIsNone(batch_counts.sum_columns(
            self.functions, (0, 2), 1, array
        ))

    def test_patched_batch_failure_uses_scalar_calls(self):
        rows = [(1, 2, 3, 4), (5, 6, 7, 8)]
        for count in (2, 3, 16, 63):
            source = [rows[index % 2] for index in range(count)]
            for failure in (None, RuntimeError("batch unavailable")):
                with self.subTest(count=count, failure=failure):
                    self.scalar.reset_mock()
                    with mock.patch.object(
                        batch_counts, "sum_columns", return_value=None,
                        side_effect=failure,
                    ) as columns:
                        self.assertEqual(self.sum_rows(source, (0, 2)), (11, 33))
                    columns.assert_called_once()
                    calls = self.scalar.call_args_list
                    self.assertEqual([call.args[:3] for call in calls], [
                        ("ccc_sum", 0, count), ("ccc_sum", 2, count),
                    ])
                    self.assertIs(calls[0].args[3], calls[1].args[3])
                    self.assertEqual(list(calls[0].args[3]),
                                     [cell for row in source for cell in row])
        self.native.assert_not_called()

    def test_legacy_iterable_fields_preserve_scalar_order_and_duplicates(self):
        for fields in ([2, 0, 2], iter((2, 0, 2))):
            with self.subTest(fields=fields):
                self.scalar.reset_mock()
                self.assertEqual(
                    self.sum_rows([(1, 2, 3, 4)], fields), (33, 11, 33)
                )
                self.assertEqual(
                    [call.args[1] for call in self.scalar.call_args_list], [2, 0, 2]
                )
        self.native.assert_not_called()

    def test_malformed_unused_result_requests_scalar_fallback(self):
        self.native.return_value = self.counts(11, 22, 33, -2)
        self.assertEqual(self.sum_rows([(1, 2, 3, 4)], (0, 2)), (11, 33))
        self.assertEqual(self.scalar.call_count, 2)


if __name__ == "__main__":
    unittest.main()
