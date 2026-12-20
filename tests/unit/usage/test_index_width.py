from array import array
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

_MISSING = object()


class TestIndexWidth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(__file__).resolve().parents[3] / "wave" / "usage"
        previous = sys.modules.pop("message_phase", _MISSING)
        old_path = sys.path[:]
        sys.path.insert(0, str(directory))
        try:
            cls.phase = importlib.import_module("message_phase")
        finally:
            sys.path[:] = old_path
            sys.modules.pop("message_phase", None)
            if previous is not _MISSING:
                sys.modules["message_phase"] = previous

    def replace(self, name, **kwargs):
        replacement = patch.object(self.phase, name, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def setUp(self):
        self.ctypes = SimpleNamespace(c_char_p=object(), c_int64=object())
        self.native = Mock(side_effect=lambda tags, n: n)
        self.native.argtypes = [self.ctypes.c_char_p, self.ctypes.c_int64]
        self.native.restype = self.ctypes.c_int64
        self.span, self.mask = Mock(), Mock()
        self.functions = {self.phase._EXPORT: self.native,
                          self.phase._SPAN_EXPORT: self.span,
                          self.phase._MASK_EXPORT: self.mask}
        self.loader = self.replace("_native", return_value=(self.ctypes, self.functions))
        self.status = self.replace("_native_status", wraps=self.phase._native_status)
        self.helper = SimpleNamespace(select=Mock(side_effect=self.h_only))
        self.helper_loader = self.replace("_phase_filter", return_value=self.helper)
        self.allocations = []
        self.array = self.replace("array", side_effect=self.make_array)
        self.retain = self.replace("_retain", wraps=self.phase._retain)

    def make_array(self, code, values):
        self.assertEqual(len(values), 64)
        allocation = array(code, values)
        self.allocations.append(allocation)
        return allocation

    def h_only(self, frames, indices, *rest):
        self.assertEqual(indices.typecode, "H")
        return NotImplemented

    @staticmethod
    def frames(length, count, contiguous=False):
        if contiguous:
            indices = list(range(length - count - 2, length - 2))
        else:
            indices = [2 + i * (length - 4) // (count - 1) for i in range(count)]
        frames = [object() for _ in range(length)]
        for ordinal, index in enumerate(indices):
            phase = "final_answer" if ordinal == count - 1 else "commentary"
            frames[index] = {"type": "item.completed", "item": {
                "type": "agent_message", "phase": phase, "text": str(index)}}
        return frames, indices

    def reset_calls(self):
        for mock in (self.array, self.status, self.native, self.loader,
                     self.helper_loader, self.helper.select, self.retain,
                     self.span, self.mask):
            mock.reset_mock()
        self.allocations.clear()

    def assert_selected(self, frames, indices, result):
        self.assertIsNot(result, frames)
        dropped = set(indices[:-1])
        expected = [frame for index, frame in enumerate(frames) if index not in dropped]
        self.assertEqual(len(result), len(expected))
        self.assertTrue(all(actual is original for actual, original in zip(result, expected)))

    def assert_fallback(self, frames):
        sentinel = object()
        legacy = Mock(return_value=sentinel)
        self.assertIs(self.phase.select_messages(frames, legacy), sentinel)
        legacy.assert_called_once_with(frames)
        self.assertIs(legacy.call_args[0][0], frames)

    def test_supported_platform_widths(self):
        for code, size in (("H", 2), ("I", 4), ("Q", 8)):
            with self.subTest(code=code):
                self.assertEqual(array(code).itemsize, size)

    def test_sparse_width_order_identity_and_retention(self):
        for count in (63, 64, 8192):
            for length in (65536, 65537, 80000):
                with self.subTest(count=count, length=length):
                    self.reset_calls()
                    frames, indices = self.frames(length, count)
                    legacy = Mock()
                    result = self.phase.select_messages(frames, legacy)
                    legacy.assert_not_called()
                    self.assert_selected(frames, indices, result)
                    self.assertEqual(len(frames), length)
                    self.assertEqual(self.array.call_count, int(count >= 64))
                    if count >= 64:
                        allocation, = self.allocations
                        self.assertEqual(allocation.typecode, "H" if length <= 65536 else "I")
                        self.assertEqual(allocation.tolist(), indices)
                        if length == 80000:
                            self.assertGreaterEqual(max(allocation), 65536)
                    self.native.assert_called_once_with(b"\x01" * (count - 1) + b"\x02", count)
                    self.status.assert_called_once()
                    self.retain.assert_called_once()
                    self.helper_loader.assert_not_called()
                    self.span.assert_not_called()
                    self.mask.assert_not_called()

    def test_contiguous_h_route_never_receives_i(self):
        for count in (64, 8192):
            for length in (65536, 65537, 80000):
                with self.subTest(count=count, length=length):
                    self.reset_calls()
                    frames, indices = self.frames(length, count, contiguous=True)
                    legacy = Mock()
                    result = self.phase.select_messages(frames, legacy)
                    legacy.assert_not_called()
                    self.assert_selected(frames, indices, result)
                    allocation, = self.allocations
                    self.assertEqual(allocation.typecode, "H" if length <= 65536 else "I")
                    self.assertEqual(allocation.tolist(), indices)
                    expected_calls = int(length <= 65536)
                    self.assertEqual(self.helper_loader.call_count, expected_calls)
                    self.assertEqual(self.helper.select.call_count, expected_calls)
                    self.status.assert_called_once()
                    self.retain.assert_called_once()
                    self.span.assert_not_called()
                    self.mask.assert_not_called()

    def test_unphased_preserves_original_list_identity(self):
        self.native.side_effect = lambda tags, n: 0
        for length in (65536, 65537, 80000):
            with self.subTest(length=length):
                self.reset_calls()
                frames, indices = self.frames(length, 64)
                for index in indices:
                    del frames[index]["item"]["phase"]
                legacy = Mock()
                self.assertIs(self.phase.select_messages(frames, legacy), frames)
                legacy.assert_not_called()
                self.native.assert_called_once_with(bytes(64), 64)
                self.retain.assert_not_called()
                self.helper_loader.assert_not_called()

    def test_old_library_without_phase_export_falls_back_once(self):
        self.functions.clear()
        frames, _ = self.frames(80000, 64)
        self.assert_fallback(frames)
        self.assertEqual(self.allocations[0].typecode, "I")
        self.status.assert_called_once()
        self.native.assert_not_called()
        self.helper_loader.assert_not_called()
        self.retain.assert_not_called()

    def test_array_errors_fall_back_once_before_native_loading(self):
        frames, _ = self.frames(80000, 64)
        for error in (OverflowError, MemoryError, TypeError):
            with self.subTest(error=error.__name__):
                self.reset_calls()
                with patch.object(self.phase, "array", side_effect=error("array failed")) as allocate:
                    self.assert_fallback(frames)
                    allocate.assert_called_once()
                    self.assertEqual(allocate.call_args[0][0], "I")
                self.loader.assert_not_called()
                self.status.assert_not_called()
                self.retain.assert_not_called()

    def test_invalid_native_results_and_errors_fall_back_once(self):
        frames, _ = self.frames(80000, 64)
        for outcome in (None, -1, -2, 0, 64.0, True, RuntimeError("native failed")):
            with self.subTest(outcome=repr(outcome)):
                self.reset_calls()
                self.native.side_effect = outcome if isinstance(outcome, Exception) else None
                self.native.return_value = outcome
                self.assert_fallback(frames)
                self.native.assert_called_once()
                self.helper_loader.assert_not_called()
                self.retain.assert_not_called()

    def test_incompatible_native_signature_falls_back_once(self):
        self.native.argtypes = []
        frames, _ = self.frames(80000, 64)
        self.assert_fallback(frames)
        self.native.assert_not_called()
        self.status.assert_called_once()

    def test_empty_input_preserves_identity_without_loading(self):
        frames = []
        legacy = Mock()
        self.assertIs(self.phase.select_messages(frames, legacy), frames)
        legacy.assert_not_called()
        self.array.assert_not_called()
        self.loader.assert_not_called()
