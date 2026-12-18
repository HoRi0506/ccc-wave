"""Flat-import coverage for optional paired reports and whole-report fallback."""

import ctypes
import importlib.util
import os
from pathlib import Path
import random
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


_USAGE = Path(__file__).resolve().parents[3] / "wave" / "usage"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, _USAGE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


batch = _load("report_pairs_test_batch", "batch_counts.py")
with patch.dict(sys.modules, {"native_metrics": ModuleType("native_metrics")}):
    cache = _load("report_pairs_test_cache", "cache_report.py")


def _native():
    """Bind an ABI-shaped Python export that mirrors Rust validation."""
    def export(n, array):
        export.calls += 1
        export.buffers.append(id(array))
        assert isinstance(array, ctypes.Array) and len(array) == 1024
        assert 1 <= n <= 256
        totals = [-1] * 4
        for row in range(n):
            for offset in (0, 2):
                total, cached = array[row * 4 + offset], array[row * 4 + offset + 1]
                if (total, cached) == (-1, -1):
                    continue
                if not 0 <= cached <= total <= cache.LIMIT:
                    return export.restype(-1, -1, -1, -1)
                totals[offset] = max(totals[offset], 0) + total
                totals[offset + 1] = max(totals[offset + 1], 0) + cached
                if totals[offset] > cache.LIMIT or totals[offset + 1] > cache.LIMIT:
                    return export.restype(-1, -1, -1, -1)
        return export.restype(*totals)

    export.calls = 0
    export.buffers = []
    functions = {}
    batch.bind(SimpleNamespace(ccc_report_pairs=export), functions, ctypes)
    native = SimpleNamespace(_batch_counts=batch, _load=Mock(return_value=functions),
                             available=Mock(return_value=False))
    return native, export, functions


class ReportPairsTests(unittest.TestCase):
    def report(self, rows, native=None):
        with patch.object(cache, "native_metrics", native):
            return cache.cache_report(rows)

    def test_optional_bindings_are_independent_and_share_layout(self):
        scalar = lambda *args: None
        pairs = lambda *args: None
        functions = {"existing": object()}
        batch.bind(SimpleNamespace(ccc_sum_batch=scalar, ccc_report_pairs=pairs),
                   functions, ctypes)
        self.assertIs(functions["ccc_sum_batch"], scalar)
        self.assertIs(functions["ccc_report_pairs"], pairs)
        self.assertIs(scalar.restype, pairs.restype)
        self.assertEqual(ctypes.sizeof(pairs.restype), 32)
        self.assertEqual(pairs.argtypes, [ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)])
        self.assertIn("existing", functions)
        functions = {}
        batch.bind(SimpleNamespace(ccc_report_pairs=pairs), functions, ctypes)
        self.assertEqual(list(functions), ["ccc_report_pairs"])
        functions = {}
        batch.bind(SimpleNamespace(ccc_sum_batch=scalar), functions, ctypes)
        self.assertEqual(list(functions), ["ccc_sum_batch"])
        class Broken:
            @property
            def ccc_sum_batch(self):
                raise RuntimeError("unavailable")
            ccc_report_pairs = staticmethod(pairs)
        functions = {}
        batch.bind(Broken(), functions, ctypes)
        self.assertIs(functions["ccc_report_pairs"], pairs)

    def test_threshold_and_reused_owned_buffer(self):
        for n, expected_calls in ((255, 0), (256, 1), (257, 2), (769, 4)):
            with self.subTest(n=n):
                native, export, _ = _native()
                rows = [[[7, 3, object()], [11, 2, None]] for _ in range(n)]
                self.assertEqual(self.report(rows, native), self.report(rows))
                self.assertEqual(export.calls, expected_calls)
                if expected_calls:
                    self.assertEqual(len(set(export.buffers)), 1)
                    native.available.assert_not_called()
                else:
                    native._load.assert_not_called()

    def test_absent_zero_and_independent_provider_presence(self):
        for slots in ((None, None), ([0, 0, None], None),
                      (None, [0, 0, None]), ([0, 0, None], [0, 0, None])):
            rows = [[slots[0], slots[1]] for _ in range(257)]
            native, _, _ = _native()
            self.assertEqual(self.report(rows, native), self.report(rows))
        rows = [[None, None] for _ in range(257)]
        rows[0] = [[10, 3, None], None]
        rows[-1] = [None, [0, 0, None]]
        native, _, _ = _native()
        self.assertEqual(self.report(rows, native), self.report(rows))
        self.assertEqual(self.report(rows, native)["claude"]["percent"], None)

    def test_invalid_slots_fall_back_without_poisoning_other_provider(self):
        class ExoticInt(int):
            pass
        class ExoticList(list):
            pass
        invalid = ([True, 0, None], [1, False, None], [-1, -1, None],
                   [1, -1, None], [1, 2, None], [cache.LIMIT + 1, 0, None],
                   [2 ** 63, 0, None], [1, 0], (1, 0, None),
                   [ExoticInt(1), 0, None], ExoticList([1, 0, None]))
        for slot in invalid:
            with self.subTest(slot=slot):
                rows = [[None, [2, 1, None]] for _ in range(257)]
                rows[-1][0] = slot
                native, _, _ = _native()
                actual = self.report(rows, native)
                self.assertEqual(actual, self.report(rows))
                self.assertIsNone(actual["codex"])
                self.assertEqual(actual["claude"]["input"], 514)

    def test_chunk_and_cumulative_overflow_keep_full_python_sum(self):
        for n, positions in ((256, (0, 1)), (257, (0, 256))):
            rows = [[[0, 0, None], [2, 1, None]] for _ in range(n)]
            rows[positions[0]][0] = [cache.LIMIT, cache.LIMIT, None]
            rows[positions[1]][0] = [1, 1, None]
            native, _, _ = _native()
            actual = self.report(rows, native)
            self.assertEqual(actual, self.report(rows))
            self.assertEqual(actual["codex"]["input"], cache.LIMIT + 1)
            self.assertEqual(actual["codex"]["cached"], cache.LIMIT + 1)

    def test_bad_results_and_late_errors_discard_all_fast_totals(self):
        rows = [[[5, 2, None], [7, 1, None]] for _ in range(513)]
        for failure in ("type", "absent", "range", "order", "raise"):
            native, export, functions = _native()
            calls = []
            def broken(n, array):
                calls.append(n)
                if len(calls) == 2:
                    if failure == "raise":
                        raise RuntimeError("late failure")
                    if failure == "type":
                        return object()
                    values = {"absent": (-1, -1, -1, -1),
                              "range": (cache.LIMIT + 1, 0, 0, 0),
                              "order": (1, 2, 0, 0)}
                    return export.restype(*values[failure])
                return export(n, array)
            broken.restype = export.restype
            functions["ccc_report_pairs"] = broken
            self.assertEqual(self.report(rows, native), self.report(rows))
            self.assertEqual(calls, [256, 256])

    def test_legacy_mocks_and_unbound_symbols_keep_legacy_path(self):
        rows = [[[3, 1, None], None] for _ in range(256)]
        native = Mock()
        native.available.return_value = False
        self.assertEqual(self.report(rows, native), self.report(rows))
        self.assertEqual(native.mock_calls, [call.available(), call.available()])
        for mapping in ({}, Mock(), {"ccc_report_pairs": None}):
            native, _, _ = _native()
            native._load.return_value = mapping
            self.assertEqual(self.report(rows, native), self.report(rows))
        native, _, _ = _native()
        native._load.side_effect = RuntimeError("loader failed")
        self.assertEqual(self.report(rows, native), self.report(rows))

    def test_outer_validation_precedes_loading(self):
        for rows in (None, (), [None] * 256, [[None]] * 256,
                     [[None, None]] * 255 + [(None, None)]):
            native, _, _ = _native()
            self.assertEqual(self.report(rows, native), {"codex": None, "claude": None})
            native._load.assert_not_called()
            native.available.assert_not_called()

    @unittest.skipUnless(os.environ.get("CCC_REPORT_PAIRS_LIBRARY"),
                         "set CCC_REPORT_PAIRS_LIBRARY for host library differential")
    def test_real_library_differential(self):
        functions = {}
        library = ctypes.CDLL(os.environ["CCC_REPORT_PAIRS_LIBRARY"])
        batch.bind(library, functions, ctypes)
        self.assertIn("ccc_report_pairs", functions)
        native = SimpleNamespace(_batch_counts=batch, _load=lambda: functions,
                                 available=lambda: False)
        rng = random.Random(109)
        for n in (255, 256, 257, 1025, 32768):
            rows = []
            for _ in range(n):
                summary = []
                for _ in range(2):
                    total = rng.randrange(1000000)
                    slot = [total, rng.randrange(total + 1), None]
                    summary.append(None if rng.randrange(4) == 0 else slot)
                rows.append(summary)
            self.assertEqual(self.report(rows, native), self.report(rows))
        for slot in (None, [0, 0, None], [cache.LIMIT, cache.LIMIT, None],
                     [-1, -1, None], [1, 2, None], [cache.LIMIT + 1, 0, None]):
            rows = [[slot, [0, 0, None]] for _ in range(257)]
            self.assertEqual(self.report(rows, native), self.report(rows))


if __name__ == "__main__":
    unittest.main()
