"""Native percentage dispatch and independent Python fallbacks."""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


def _load_module(name):
    path = Path(__file__).resolve().parents[3] / "wave" / "usage" / (name + ".py")
    spec = importlib.util.spec_from_file_location("_test_native_percent_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


NATIVE = _load_module("native_metrics")
USAGE = _load_module("usage_totals")
REPORT = _load_module("cache_report")


def _usage_hit(total, cached):
    return USAGE._with_hit(dict(input=total, cached=cached))["hit"]


class NativePercentTests(unittest.TestCase):
    def test_optional_export_dispatch(self):
        self.assertEqual(NATIVE._OPTIONAL_SCALAR_ARITY["ccc_hit"], 3)
        function = Mock(return_value=62)
        with patch.object(NATIVE, "_functions", {"ccc_hit": function}):
            self.assertEqual(NATIVE.call("ccc_hit", 16, 1, 1), 62)
            function.assert_called_once_with(16, 1, 1)
        with patch.object(NATIVE, "_functions", {}):
            self.assertIsNone(NATIVE.call("ccc_hit", 16, 1, 1))

    def test_totals_dispatches_one_decimal(self):
        adapter = SimpleNamespace(
            available=lambda: True, count=NATIVE.count,
            sum_columns=Mock(return_value=(16, 7, 1)),
            call=Mock(return_value=62),
        )
        with patch.object(USAGE, "_ccc_native", adapter):
            result = USAGE.totals([dict(input=16, output=7, cached=1)])
        self.assertEqual(result, dict(input=16, output=7, cached=1, hit=6.2))
        self.assertIs(type(result["hit"]), float)
        adapter.call.assert_called_once_with("ccc_hit", 16, 1, 1)

    def test_summary_dispatches_two_decimals(self):
        adapter = SimpleNamespace(
            available=lambda: True, count=NATIVE.count,
            sum_columns=Mock(return_value=(16, 1)),
            call=Mock(return_value=625),
        )
        with patch.object(REPORT, "native_metrics", adapter):
            result = REPORT.cache_report([[[16, 1, 0], None]])
        self.assertEqual(result, {
            "codex": dict(input=16, cached=1, percent=6.25), "claude": None,
        })
        self.assertIs(type(result["codex"]["percent"]), float)
        adapter.call.assert_called_once_with("ccc_hit", 16, 1, 2)

    def test_pair_path_dispatches_for_both_providers(self):
        batch = ModuleType("batch_counts")
        batch.report_pairs = Mock(return_value=(16, 1, 32, 1))
        adapter = SimpleNamespace(
            _batch_counts=batch, _load=lambda: {"ccc_report_pairs": object()},
            call=Mock(side_effect=(625, 312)),
        )
        with patch.object(REPORT, "native_metrics", adapter):
            result = REPORT.cache_report([[None, None] for _ in range(256)])
        self.assertEqual(result, {
            "codex": dict(input=16, cached=1, percent=6.25),
            "claude": dict(input=32, cached=1, percent=3.12),
        })
        self.assertEqual(adapter.call.call_args_list, [
            call("ccc_hit", 16, 1, 2), call("ccc_hit", 32, 1, 2),
        ])

    def test_scaled_reply_boundaries(self):
        for module, attribute, function, digits in self._paths():
            scale = 10 ** digits
            for cached, reply, expected in ((0, 0, 0.0), (1, 100 * scale, 100.0)):
                with self.subTest(digits=digits, cached=cached):
                    adapter = SimpleNamespace(call=Mock(return_value=reply))
                    with patch.object(module, attribute, adapter):
                        result = function(1, cached)
                    self.assertEqual(result, expected)
                    self.assertIs(type(result), float)
                    adapter.call.assert_called_once_with("ccc_hit", 1, cached, digits)

    def test_malformed_replies_use_python_round(self):
        for module, attribute, function, digits in self._paths():
            replies = (None, -1, True, False, 2.67, "267", 100 * 10 ** digits + 1,
                       10 ** 100)
            for reply in replies:
                with self.subTest(digits=digits, reply=reply):
                    adapter = SimpleNamespace(call=Mock(return_value=reply))
                    with patch.object(module, attribute, adapter):
                        self.assertEqual(function(4000, 107), round(100 * 107 / 4000, digits))
                    adapter.call.assert_called_once_with("ccc_hit", 4000, 107, digits)

    def test_missing_and_raising_adapters_use_python_round(self):
        for module, attribute, function, digits in self._paths():
            adapters = [None, SimpleNamespace()]
            adapters.extend(SimpleNamespace(call=Mock(side_effect=error)) for error in (
                RuntimeError("unavailable"), OverflowError("overflow"),
            ))
            for adapter in adapters:
                with self.subTest(digits=digits, adapter=adapter):
                    with patch.object(module, attribute, adapter):
                        self.assertEqual(function(4000, 107), round(100 * 107 / 4000, digits))

    def test_invalid_or_unsupported_counts_never_dispatch(self):
        pairs = ((0, 0), (0, 1), (True, 0), (1, True), (1.0, 0),
                 (1, 0.0), (1, 2), (10 ** 12 + 1, 1), (10 ** 40, 10 ** 40 - 1))
        for module, attribute, function, digits in self._paths():
            adapter = SimpleNamespace(call=Mock(side_effect=AssertionError("native")))
            with patch.object(module, attribute, adapter):
                for total, cached in pairs:
                    with self.subTest(digits=digits, total=total, cached=cached):
                        expected = round(100 * cached / total, digits) if total else None
                        self.assertEqual(function(total, cached), expected)
            adapter.call.assert_not_called()
        adapter = SimpleNamespace(call=Mock())
        with patch.object(USAGE, "_ccc_native", adapter):
            self.assertIsNone(_usage_hit(None, 1))
            self.assertIsNone(_usage_hit(1, None))
        adapter.call.assert_not_called()

    def test_python_reference_paths_never_dispatch(self):
        adapter = SimpleNamespace(
            available=lambda: False,
            call=Mock(side_effect=AssertionError("native")),
        )
        samples = [dict(input=16, output=7, cached=1)]
        with patch.object(USAGE, "_ccc_native", adapter):
            self.assertEqual(USAGE._python_totals(samples)["hit"], 6.2)
            self.assertEqual(USAGE.totals(samples)["hit"], 6.2)
        with patch.object(REPORT, "native_metrics", adapter):
            self.assertEqual(REPORT._summarize_python([[16, 1, 0]])["percent"], 6.25)
            limit = REPORT.LIMIT
            rows = [[[limit, limit - 1, 0], None] for _ in range(2)]
            result = REPORT.cache_report(rows)
            self.assertEqual(result["codex"], dict(
                input=2 * limit, cached=2 * (limit - 1),
                percent=round(100 * (2 * (limit - 1)) / (2 * limit), 2),
            ))
            self.assertIsNone(result["claude"])
        adapter.call.assert_not_called()

    def test_pair_totals_above_native_limit_use_python_round(self):
        total, cached = 10 ** 40, 10 ** 40 - 1
        batch = ModuleType("batch_counts")
        batch.report_pairs = Mock(return_value=(total, cached, -1, -1))
        adapter = SimpleNamespace(
            _batch_counts=batch, _load=lambda: {"ccc_report_pairs": object()},
            call=Mock(side_effect=AssertionError("native")),
        )
        with patch.object(REPORT, "native_metrics", adapter):
            result = REPORT._report_pairs([])
        self.assertEqual(result["codex"], dict(
            input=total, cached=cached, percent=round(100 * cached / total, 2),
        ))
        self.assertIsNone(result["claude"])
        adapter.call.assert_not_called()

    @staticmethod
    def _paths():
        return (
            (USAGE, "_ccc_native", _usage_hit, 1),
            (REPORT, "native_metrics", REPORT._percent, 2),
        )


if __name__ == "__main__":
    unittest.main()
