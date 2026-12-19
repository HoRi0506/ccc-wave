"""Flat-import coverage of optional physical message-phase spans."""

import ctypes
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


_PATH = Path(__file__).resolve().parents[3] / "wave/usage/message_phase.py"
_SPEC = importlib.util.spec_from_file_location("message_phase", _PATH)
phase = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(phase)


class Export:
    def __init__(self, result, error=None):
        self.argtypes = [ctypes.c_char_p, ctypes.c_int64]
        self.restype = ctypes.c_int64
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, tags, length):
        self.calls.append((tags, length))
        if self.error is not None:
            raise self.error
        return self.result


class BrokenExport:
    @property
    def argtypes(self):
        return None


def make_frames(count=64, gap=None, padding=0):
    frames = [{"type": "start"}, {"item": {"type": "tool_call"}}]
    for index in range(count):
        if index == gap:
            frames.append({"item": {"type": "tool_result"}})
        if index == count - 1:
            frames.extend({"item": {"type": "tool_call"}}
                          for _ in range(padding))
        frames.append({"type": "item.completed", "item": {
            "type": "agent_message", "text": str(index),
            "phase": "final_answer" if index == count - 1 else "commentary",
        }})
    frames.append({"type": "end"})
    return frames


def indices_of(frames):
    return [index for index, frame in enumerate(frames)
            if frame.get("item", {}).get("type") == "agent_message"]


def span_status(frames):
    indices = indices_of(frames)
    if indices[-2] - indices[0] == len(indices) - 2:
        return (indices[0] << 32) | (indices[-2] + 1)
    return 0


class PhaseSpanTests(unittest.TestCase):
    def setUp(self):
        self.legacy = mock.Mock(return_value=object())

    def select(self, frames, functions):
        with mock.patch.object(phase, "_native", return_value=(ctypes, functions)):
            return phase.select_messages(frames, self.legacy)

    def assert_retained(self, result, frames):
        expected = [frame for frame in frames
                    if frame.get("item", {}).get("phase") != "commentary"]
        self.assertIs(type(result), list)
        self.assertIsNot(result, frames)
        self.assertEqual(len(result), len(expected))
        for actual, original in zip(result, expected):
            self.assertIs(actual, original)
        self.legacy.assert_not_called()

    def test_binding_uses_existing_signature(self):
        library = SimpleNamespace(**{name: Export(0) for name in (
            phase._EXPORT, phase._MASK_EXPORT, phase._SPAN_EXPORT)})
        functions = {}
        phase.bind(library, functions, ctypes)
        for name in (phase._EXPORT, phase._MASK_EXPORT, phase._SPAN_EXPORT):
            self.assertIs(functions[name], getattr(library, name))
            self.assertTrue(phase._signed(functions[name], ctypes))

    def test_optional_binding_failures_are_independent(self):
        for broken, other in ((phase._SPAN_EXPORT, phase._MASK_EXPORT),
                              (phase._MASK_EXPORT, phase._SPAN_EXPORT)):
            with self.subTest(broken=broken):
                old, optional = Export(0), Export(0)
                library = SimpleNamespace(**{
                    phase._EXPORT: old, broken: BrokenExport(), other: optional})
                functions = {broken: object()}
                phase.bind(library, functions, ctypes)
                self.assertIs(functions[phase._EXPORT], old)
                self.assertIs(functions[other], optional)
                self.assertNotIn(broken, functions)

    def test_message_count_boundary(self):
        for count in (63, 64):
            with self.subTest(count=count):
                frames = make_frames(count)
                old, span = Export(count), Export(span_status(frames))
                result = self.select(frames, {
                    phase._EXPORT: old, phase._SPAN_EXPORT: span})
                self.assert_retained(result, frames)
                self.assertEqual(len(span.calls), int(count == 64))
                self.assertEqual(len(old.calls), int(count == 63))
                if old.calls:
                    self.assertEqual(old.calls, [(b"\x01" * 62 + b"\x02", 63)])

    def test_density_and_frame_boundaries(self):
        for length in (256, 257, 65536, 65537):
            with self.subTest(length=length):
                frames = make_frames(padding=length - 67)
                old, span = Export(64), Export(span_status(frames))
                result = self.select(frames, {
                    phase._EXPORT: old, phase._SPAN_EXPORT: span})
                self.assert_retained(result, frames)
                self.assertEqual(len(span.calls), int(length == 256))
                self.assertEqual(len(old.calls), int(length != 256))

    def test_physical_tags_and_gap_before_final(self):
        frames = make_frames(padding=17)
        snapshot = frames[:]
        span, old = Export(span_status(frames)), Export(64)
        self.assert_retained(self.select(frames, {
            phase._SPAN_EXPORT: span, phase._EXPORT: old}), frames)
        physical = bytes([4, 4] + [1] * 63 + [4] * 17 + [2, 4])
        self.assertEqual(span.calls, [(physical, len(frames))])
        self.assertIs(type(span.calls[0][0]), bytes)
        self.assertEqual(frames, snapshot)
        self.assertEqual(old.calls, [])

    def test_fragmented_commentary_retains_tools_and_final(self):
        frames = make_frames(gap=10, padding=7)
        span, old = Export(0), Export(64)
        self.assert_retained(self.select(frames, {
            phase._SPAN_EXPORT: span, phase._EXPORT: old}), frames)
        physical = bytes([4, 4] + [1] * 10 + [4] + [1] * 53
                         + [4] * 7 + [2, 4])
        self.assertEqual(span.calls, [(physical, len(frames))])
        self.assertEqual(old.calls, [])

    def test_missing_span_preserves_old_abi(self):
        frames = make_frames(gap=8)
        old = Export(64)
        self.assert_retained(self.select(frames, {phase._EXPORT: old}), frames)
        self.assertEqual(old.calls, [(b"\x01" * 63 + b"\x02", 64)])

    def test_invalid_or_unphased_messages_use_old_abi(self):
        for unphased in (False, True):
            with self.subTest(unphased=unphased):
                frames = make_frames()
                if unphased:
                    for index in indices_of(frames):
                        del frames[index]["item"]["phase"]
                else:
                    frames[2]["item"]["phase"] = "unknown"
                old, span = Export(0 if unphased else -2), Export(0)
                result = self.select(frames, {
                    phase._EXPORT: old, phase._SPAN_EXPORT: span})
                self.assertIs(result, frames if unphased else None)
                self.assertEqual(len(old.calls), 1)
                self.assertEqual(span.calls, [])
                self.legacy.assert_not_called()

    def test_wrong_results_use_legacy_once_without_old_abi(self):
        for gap in (None, 10):
            frames = make_frames(gap=gap)
            wrong = (0 if gap is None else span_status(make_frames()))
            for status in (wrong, -1, None, True, False, 0.0, "0"):
                with self.subTest(gap=gap, status=status):
                    self.legacy.reset_mock()
                    span, old = Export(status), Export(64)
                    result = self.select(frames, {
                        phase._SPAN_EXPORT: span, phase._EXPORT: old})
                    self.assertIs(result, self.legacy.return_value)
                    self.legacy.assert_called_once_with(frames)
                    self.assertEqual(len(span.calls), 1)
                    self.assertEqual(old.calls, [])

    def test_wrong_signatures_use_legacy_without_invocation(self):
        for attribute, value in (("argtypes", [ctypes.c_char_p]),
                                 ("restype", ctypes.c_uint64)):
            with self.subTest(attribute=attribute):
                self.legacy.reset_mock()
                frames = make_frames()
                span, old = Export(span_status(frames)), Export(64)
                setattr(span, attribute, value)
                self.select(frames, {phase._SPAN_EXPORT: span, phase._EXPORT: old})
                self.legacy.assert_called_once_with(frames)
                self.assertEqual(span.calls, [])
                self.assertEqual(old.calls, [])

    def test_native_exception_and_legacy_exception(self):
        frames = make_frames()
        span, old = Export(0, RuntimeError("span failed")), Export(64)
        self.legacy.side_effect = ValueError("legacy failed")
        with self.assertRaisesRegex(ValueError, "legacy failed"):
            self.select(frames, {phase._SPAN_EXPORT: span, phase._EXPORT: old})
        self.legacy.assert_called_once_with(frames)
        self.assertEqual(len(span.calls), 1)
        self.assertEqual(old.calls, [])

    def test_maximum_messages_and_bounded_copy(self):
        frames = make_frames(count=8192, padding=1500)
        span = Export(span_status(frames))
        with mock.patch.object(phase, "_retain", side_effect=AssertionError):
            self.assert_retained(self.select(frames, {
                phase._SPAN_EXPORT: span}), frames)
        self.assertEqual(len(span.calls), 1)

    def test_oversized_message_count_uses_legacy(self):
        frames = make_frames(count=8193)
        with mock.patch.object(phase, "_native") as native:
            self.assertIs(phase.select_messages(frames, self.legacy),
                          self.legacy.return_value)
        native.assert_not_called()
        self.legacy.assert_called_once_with(frames)
