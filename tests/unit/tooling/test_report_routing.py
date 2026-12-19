"""Verify shape-based report routing without requiring installed native metrics."""

import array
import ctypes
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / "tools" / "cache_analysis"
STORAGE = ROOT / "tools" / "storage"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NativeTotals(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64)
                for name in ("input", "cached", "output", "written")]


class ReportRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(sys, "path", [str(CACHE), str(STORAGE)] + sys.path):
            with mock.patch.dict(sys.modules, {"native_metrics": None}):
                cls.cache = load_module("routing_cache_usage", CACHE / "cache_usage.py")
                cls.disk = load_module("routing_storage_totals", STORAGE / "storage_totals.py")
                dependencies = {"cache_usage": cls.cache, "storage_totals": cls.disk}
                with mock.patch.dict(sys.modules, dependencies):
                    cls.report = load_module("routing_cache_report", CACHE / "cache_report.py")
                    cls.plan = load_module("routing_plan_reuse", CACHE / "plan_reuse.py")
                    cls.storage = load_module("routing_storage_report", STORAGE / "storage_report.py")

    def assert_summary(self, actual, total, cached, output):
        self.assertEqual(actual, {"input": total, "cached": cached, "output": output,
                                  "hit": None if total == 0 else cached / total})

    def test_cache_ordinary_rows_keep_python_order(self):
        rows = [(2**53, 0, 0), (1.0, 0, 0), (-2**53, 0, 0), (1, 0, 0)]
        generator = (row for row in rows)
        with mock.patch.object(self.cache, "_triples_binding") as binding:
            with mock.patch.object(self.cache, "summarize") as direct:
                result = self.cache.summarize_auto(generator)
                duplicates = self.cache.summarize_auto([(10, 3, 2)] * 513)
                empty = self.cache.summarize_auto([])
        self.assert_summary(result, 1.0, 0, 0)
        self.assert_summary(duplicates, 5130, 1539, 1026)
        self.assert_summary(empty, 0, 0, 0)
        self.assertEqual(list(generator), [])
        binding.assert_not_called()
        direct.assert_not_called()

    def test_disk_ordinary_rows_keep_order_and_duplicates(self):
        rows = [("b", 2**53, 5), ("a", 2, 3), ("b", 1.0, 1.0),
                ("b", -2**53, -5), ("b", 1, 0), ("a", 2, 3)]
        generator = (row for row in rows)
        adapter = mock.Mock()
        with mock.patch.object(self.disk, "native_metrics", SimpleNamespace(sum_columns=adapter)):
            with mock.patch.object(self.disk, "_flush") as flush:
                result = self.disk.summarize_auto(generator)
                empty = self.disk.summarize_auto([])
        self.assertEqual(result, {"b": (4, 1.0, 1.0), "a": (2, 4, 6)})
        self.assertEqual(list(result), ["b", "a"])
        self.assertEqual(empty, {})
        self.assertEqual(list(generator), [])
        adapter.assert_not_called()
        flush.assert_not_called()

    def test_packed_sizes_copy_and_dispatch(self):
        for size in (0, 255, 256, 257, 513):
            with self.subTest(size=size):
                packed = array.array("q", [10, 3, 2] * size)
                buffer = (ctypes.c_int64 * 768)()
                observed = []

                def native(count, owned):
                    observed.append(tuple(owned[:count * 3]))
                    return NativeTotals(901, 123, 77, 0)

                function = mock.Mock(restype=NativeTotals, side_effect=native)
                with mock.patch.object(self.cache, "_triples_binding", return_value=(function, buffer)) as binding:
                    result = self.cache.summarize_auto(packed)
                batches = (size + 255) // 256 if size >= 256 else 0
                if batches:
                    self.assert_summary(result, 901 * batches, 123 * batches, 77 * batches)
                    binding.assert_called_once_with()
                else:
                    self.assert_summary(result, size * 10, size * 3, size * 2)
                    binding.assert_not_called()
                self.assertEqual(function.call_count, batches)
                expected = [tuple(packed[start:start + 768])
                            for start in range(0, len(packed), 768)] if batches else []
                self.assertEqual(observed, expected)
                self.assertEqual([call.args[0] for call in function.call_args_list],
                                 [len(batch) // 3 for batch in expected])
                self.assertNotEqual(ctypes.addressof(buffer), packed.buffer_info()[0])
                self.assertEqual(packed.tolist(), [10, 3, 2] * size)

    def test_packed_rejected_batches_replay_exactly(self):
        cases = [((-4, 7, -2), (2556, 775, 510)),
                 ((2, 9, 0), (2562, 777, 512)),
                 ((2**63 - 1, 0, 2**63 - 1),
                  (2560 + 2**63 - 1, 768, 512 + 2**63 - 1))]
        for last, expected in cases:
            with self.subTest(last=last):
                packed = array.array("q", [10, 3, 2] * 256 + list(last))
                function = mock.Mock(restype=NativeTotals, return_value=NativeTotals(-1, -1, -1, -1))
                buffer = (ctypes.c_int64 * 768)()
                with mock.patch.object(self.cache, "_triples_binding", return_value=(function, buffer)):
                    result = self.cache.summarize_auto(packed)
                self.assert_summary(result, *expected)
                self.assertEqual(function.call_count, 2)

    def test_packed_missing_and_older_binding(self):
        packed = array.array("q", [10, 3, 2] * 257)
        with mock.patch.object(self.cache, "_triples_binding", return_value=None) as binding:
            missing = self.cache.summarize_auto(packed)
        loader = mock.Mock(return_value={})
        with mock.patch.object(self.cache, "native_metrics", SimpleNamespace(_load=loader)):
            older = self.cache.summarize_auto(packed)
        self.assert_summary(missing, 2570, 771, 514)
        self.assertEqual(older, missing)
        binding.assert_called_once_with()
        loader.assert_called_once_with()

    def test_packed_malformed_length(self):
        for length in (1, 2, 769):
            with self.subTest(length=length):
                with mock.patch.object(self.cache, "_triples_binding") as binding:
                    with self.assertRaises(ValueError):
                        self.cache.summarize_auto(array.array("q", [0] * length))
                binding.assert_not_called()

    def test_cache_import_and_fallback_without_ctypes(self):
        with mock.patch.dict(sys.modules, {"ctypes": None, "native_metrics": None}):
            standalone = load_module("routing_no_ctypes", CACHE / "cache_usage.py")
            packed = standalone.summarize_auto(array.array("q", [10, 3, 2] * 256))
            direct = standalone.summarize([(10, 3, 2)])
        self.assert_summary(packed, 2560, 768, 512)
        self.assert_summary(direct, 10, 3, 2)

    def test_direct_summarize_keeps_native_adapters(self):
        cache_adapter = mock.Mock(return_value=(901, 123, 77))
        with mock.patch.object(self.cache, "_triples_binding", return_value=None):
            with mock.patch.object(self.cache, "native_metrics", SimpleNamespace(sum_columns=cache_adapter)):
                cache_result = self.cache.summarize([(10, 3, 2)] * 256)
        disk_adapter = mock.Mock(return_value=(901, 77))
        with mock.patch.object(self.disk, "native_metrics", SimpleNamespace(sum_columns=disk_adapter)):
            disk_result = self.disk.summarize([("run", 10, 2)] * 256)
        self.assert_summary(cache_result, 901, 123, 77)
        self.assertEqual(disk_result, {"run": (256, 901, 77)})
        cache_adapter.assert_called_once_with([(10, 2, 3, -2)] * 256, (0, 2, 1))
        disk_adapter.assert_called_once_with([(10, 2, -1, -2)] * 256, (0, 1))

    def test_direct_cache_summarize_keeps_triples_dispatch(self):
        function = mock.Mock(restype=NativeTotals, return_value=NativeTotals(901, 123, 77, 0))
        buffer = (ctypes.c_int64 * 768)()
        with mock.patch.object(self.cache, "_triples_binding", return_value=(function, buffer)):
            result = self.cache.summarize([(10, 3, 2)] * 256)
        self.assert_summary(result, 901, 123, 77)
        function.assert_called_once_with(256, buffer)
        self.assertEqual(list(buffer), [10, 3, 2] * 256)

    def test_cache_reports_route_to_auto(self):
        usage = dict(input=10, cached=3, output=2, cache_write=1)
        role = dict(model="m", provider="p")
        samples = [dict(stage=stage, key="k", size=1, lane=0, usage=usage, **role)
                   for stage in ("plan", "confirm")]
        receipt = dict(role=role, request={"id": 1})
        with mock.patch.object(self.cache, "summarize_auto", wraps=self.cache.summarize_auto) as auto:
            with mock.patch.object(self.cache, "summarize", side_effect=AssertionError("direct routing")) as direct:
                compared = self.report.compare(iter([(10, 3, 2)]), iter([(10, 3, 2)]))
                providers = self.report.by_provider([samples[0], samples[0]])
                stages = self.report.by_stage(sample for sample in samples)
                plan = self.plan.compare_plan(samples, [receipt, receipt])
        summary = dict(input=10, cached=3, output=2, hit=0.3)
        provider = dict(summary, missing=0, writes=1,
                        write_share=self.report.cache_delta.write_share(10, 1))
        self.assertEqual(compared, dict(before=summary, after=summary, input_saving=0, total_saving=0))
        self.assertEqual(providers, {"p": dict(input=20, cached=6, output=4, hit=0.3,
                                             missing=0, writes=2,
                                             write_share=self.report.cache_delta.write_share(20, 2))})
        self.assertEqual(stages, {stage: {"p": provider} for stage in ("plan", "confirm")})
        self.assertEqual(plan, dict(plan=summary, confirm=summary))
        self.assertEqual(auto.call_count, 7)
        direct.assert_not_called()

    def test_storage_report_routes_to_auto(self):
        base = mock.MagicMock()
        base.__truediv__.return_value.exists.return_value = False
        source = (row for row in [("run", 10, 4), ("run", 10, 4), ("run", 1, 2)])
        with mock.patch.object(self.storage, "rows", return_value=source) as rows:
            with mock.patch.object(self.storage, "summarize_auto", wraps=self.disk.summarize_auto) as auto:
                with mock.patch.object(self.disk, "summarize", side_effect=AssertionError("direct routing")) as direct:
                    result = self.storage.report(["folder"], base)
        self.assertEqual(result, {"run": dict(files=3, logical_bytes=21, allocated_bytes=10)})
        auto.assert_called_once()
        rows.assert_called_once_with("folder", "run", set())
        direct.assert_not_called()
        self.assertEqual(list(source), [])


if __name__ == "__main__":
    unittest.main()
