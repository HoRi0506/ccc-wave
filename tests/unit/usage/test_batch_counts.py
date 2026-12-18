"""Exercise optional batching with flat installed-module imports."""

import ctypes
import importlib.util
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import batch_counts
import native_metrics


def load_adapter(name="batch_test_native_metrics"):
    spec = importlib.util.spec_from_file_location(name, native_metrics.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BatchCountsTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(12, 4, 3, 2), (5, 5, 2, 5)]
        self.totals = (17, 9, 5, 7)
        self.single = Mock(side_effect=lambda field, n, array:
                           self.totals[field] if 0 <= field < 4 else -1)
        self.export = Mock()
        self.functions = {"ccc_sum": self.single}
        batch_counts.bind(SimpleNamespace(ccc_sum_batch=self.export),
                          self.functions, ctypes)
        self.export.side_effect = lambda n, array: self.export.restype(*self.totals)
        for name, value in (("_functions", self.functions),
                            ("_ctypes", ctypes),
                            ("_batch_counts", batch_counts)):
            patcher = patch.object(native_metrics, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_fallback(self, fields=(0, 1, 2, 3), expected=(17, 9, 5, 7)):
        self.single.reset_mock()
        self.export.reset_mock()
        self.assertEqual(native_metrics.sum_columns(self.rows, fields), expected)
        self.assertEqual(self.single.call_count, len(fields))

    def test_one_call_preserves_order_duplicates_and_buffer(self):
        result = native_metrics.sum_columns(self.rows, (3, 0, 3, 2))
        self.assertEqual(result, (7, 17, 7, 5))
        self.export.assert_called_once()
        self.single.assert_not_called()
        n, array = self.export.call_args.args
        self.assertEqual(n, 2)
        self.assertIs(type(array)._type_, ctypes.c_int64)
        self.assertEqual(list(array), [cell for row in self.rows for cell in row])
        self.assertEqual(ctypes.sizeof(array), 8 * 8)
        self.assertEqual(ctypes.sizeof(self.export.restype), 4 * 8)
        self.assertEqual(self.export.argtypes,
                         [ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)])

    def test_two_through_four_fields_use_one_call(self):
        for fields in ((2, 2), (1, 0, 3), (0, 1, 2, 3)):
            with self.subTest(fields=fields):
                self.export.reset_mock()
                self.assertEqual(native_metrics.sum_columns(self.rows, fields),
                                 tuple(self.totals[field] for field in fields))
                self.export.assert_called_once()
        self.single.assert_not_called()

    def test_invalid_field_totals_are_independent_results(self):
        self.export.side_effect = lambda n, array: self.export.restype(-1, 9, 5, -1)
        self.assertEqual(native_metrics.sum_columns(self.rows, (2, 0, 1, 3)),
                         (5, -1, 9, -1))
        self.export.assert_called_once()
        self.single.assert_not_called()

    def test_missing_export_falls_back(self):
        self.functions.pop("ccc_sum_batch")
        self.assert_fallback()
        self.export.assert_not_called()

    def test_broken_export_falls_back(self):
        self.export.side_effect = RuntimeError("broken optional export")
        self.assert_fallback()
        self.export.assert_called_once()

    def test_bad_result_shape_and_type_fall_back(self):
        self.export.side_effect = None
        for result in (None, 7, (17, 9, 5, 7), {"input": 17}, object()):
            with self.subTest(result=result):
                self.export.return_value = result
                self.assert_fallback()
                self.export.assert_called_once()

    def test_bad_result_ranges_fall_back(self):
        for value in (-2, 10 ** 12 + 1, -(2 ** 63), 2 ** 63 - 1):
            with self.subTest(value=value):
                self.export.side_effect = lambda n, array: self.export.restype(
                    value, 9, 5, 7)
                self.assert_fallback()
                self.export.assert_called_once()

    def test_invalid_rows_are_rejected_before_native_calls(self):
        cases = (None, [], (), [[1, 2, 0, 0]], [(1, 2, 0)],
                 [(1, 2, 0, True)], [(1, 2, 0, 2 ** 63)],
                 [(1, 2, 0, -(2 ** 63) - 1)])
        for rows in cases:
            with self.subTest(rows=rows):
                self.assertIsNone(native_metrics.sum_columns(rows, (0, 1)))
        self.export.assert_not_called()
        self.single.assert_not_called()

    def test_legacy_field_inputs_keep_old_calls(self):
        cases = (([0, 3], (17, 7)), ((0,), (17,)), ((), ()),
                 ((0, 1, 2, 3, 0), (17, 9, 5, 7, 17)),
                 ((True, 0), (-1, 17)), ((0, 4), (17, -1)),
                 ((-1, 2), (-1, 5)), ((0, 1.0), (17, -1)))
        for fields, expected in cases:
            with self.subTest(fields=fields):
                self.single.reset_mock()
                self.assertEqual(native_metrics.sum_columns(self.rows, fields), expected)
        self.single.reset_mock()
        self.assertEqual(native_metrics.sum_columns(
            self.rows, (field for field in (3, 1))), (7, 9))
        self.assertEqual(self.single.call_count, 2)
        self.export.assert_not_called()

    def test_optional_helper_absence_and_errors_fall_back(self):
        with patch.object(native_metrics, "_batch_counts", None):
            self.assert_fallback()
            self.export.assert_not_called()
        with patch.object(batch_counts, "sum_columns", side_effect=RuntimeError):
            self.assert_fallback()
            self.export.assert_not_called()

    def test_batch_is_not_exposed_through_call(self):
        self.assertIsNone(native_metrics.call("ccc_sum_batch", 2, object()))
        self.export.assert_not_called()
        self.single.assert_not_called()

    def test_optional_binding_preserves_required_exports(self):
        class BrokenLibrary(SimpleNamespace):
            @property
            def ccc_sum_batch(self):
                raise RuntimeError("broken export lookup")

        exports = {name: Mock() for name in native_metrics._SCALAR_ARITY}
        exports["ccc_sum"] = Mock()
        for library in (SimpleNamespace(**exports), BrokenLibrary(**exports),
                        SimpleNamespace(**exports, ccc_sum_batch=object())):
            functions = native_metrics._bind(library)
            self.assertEqual(set(functions),
                             set(native_metrics._SCALAR_ARITY) | {"ccc_sum"})

    def test_flat_and_relative_imports(self):
        self.assertIs(load_adapter()._batch_counts, batch_counts)
        package = ModuleType("batch_test_usage")
        package.__path__ = []
        relative_counts = ModuleType("batch_test_usage.batch_counts")
        package.batch_counts = relative_counts
        modules = {"batch_counts": None,
                   "batch_test_usage": package,
                   "batch_test_usage.batch_counts": relative_counts}
        with patch.dict(sys.modules, modules):
            module = load_adapter("batch_test_usage.native_metrics")
            self.assertIs(module._batch_counts, relative_counts)

    def test_imports_without_ctypes_or_optional_module(self):
        for missing in ({"batch_counts": None}, {"ctypes": None},
                        {"batch_counts": None, "ctypes": None}):
            with self.subTest(missing=missing), patch.dict(sys.modules, missing):
                module = load_adapter()
                if "batch_counts" in missing:
                    self.assertIsNone(module._batch_counts)
                if "ctypes" in missing:
                    self.assertIsNone(module._ctypes)
                    self.assertFalse(module.available())
                    self.assertIsNone(module.sum_columns(self.rows, (0, 1)))
