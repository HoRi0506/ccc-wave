"""Constant-memory phase sequence checks for wave/usage/message_phase.py."""

import itertools
import sys
import unittest
from pathlib import Path

_USAGE = Path(__file__).resolve().parents[3] / "wave" / "usage"
_SAVED_PATH = list(sys.path)
sys.path.insert(0, str(_USAGE))
try:
    import message_phase
finally:
    sys.path[:] = _SAVED_PATH

_ABSENT = object()
_MISSING = object()
_PHASES = {0: _ABSENT, 1: "commentary", 2: "final_answer", 3: "draft"}
_PATCHED = ("_native", "_native_status", "_phase_filter", "_COMMENTARY", "_FINAL")


def _message(tag):
    item = {"type": "agent_message", "text": "t"}
    phase = _PHASES[tag]
    if phase is not _ABSENT:
        item["phase"] = phase
    return {"type": "item.completed", "item": item}


def _frames(tags):
    head = [{"type": "thread.started"}, {"type": "turn.started"}]
    return head + [_message(tag) for tag in tags] + [{"type": "turn.completed"}]


def _oracle(tags):
    """Independent list-based oracle for the expected native status."""
    tags = list(tags)
    if set(tags) == {0}:
        return 0
    if tags == [1] * (len(tags) - 1) + [2]:
        return len(tags)
    return -2


def _kept(frames):
    return [frame for frame in frames
            if not (isinstance(frame.get("item"), dict)
                    and frame["item"].get("phase") == "commentary")]


class _RecordingBytes(bytes):
    """Records repetition or concatenation used to build comparison buffers."""

    def __new__(cls, value, log):
        self = super().__new__(cls, value)
        self.log = log
        return self

    def __mul__(self, n):
        self.log.append(("mul", n))
        return bytes(self) * n

    __rmul__ = __mul__

    def __add__(self, other):
        self.log.append(("add", len(other)))
        return bytes(self) + other

    def __radd__(self, other):
        self.log.append(("radd", len(other)))
        return other + bytes(self)


class _Native:
    def __init__(self, status):
        self.status = status
        self.calls = []
        self.ctypes = object()
        self.functions = {}

    def native(self):
        self.calls.append(("native",))
        return self.ctypes, self.functions

    def native_status(self, packed, ctypes=_MISSING, functions=None):
        self.calls.append(("status", packed, ctypes, functions))
        if isinstance(self.status, BaseException):
            raise self.status
        return self.status


class PhaseSequenceTest(unittest.TestCase):
    def setUp(self):
        saved = {name: getattr(message_phase, name) for name in _PATCHED}

        def restore():
            for name, value in saved.items():
                setattr(message_phase, name, value)
            message_phase.__dict__.pop("bytes", None)

        self.addCleanup(restore)
        self.assertNotIn("bytes", message_phase.__dict__)
        message_phase._phase_filter = lambda: None
        self.int_buffers = []

        def recording_bytes(*args):
            if args and type(args[0]) is int:
                self.int_buffers.append(args[0])
            return bytes(*args)

        message_phase.bytes = recording_bytes
        self.products = []
        message_phase._COMMENTARY = _RecordingBytes(saved["_COMMENTARY"], self.products)
        message_phase._FINAL = _RecordingBytes(saved["_FINAL"], self.products)

    def install(self, status):
        native = _Native(status)
        message_phase._native = native.native
        message_phase._native_status = native.native_status
        return native

    def run_select(self, frames):
        calls, sentinel = [], object()

        def legacy(value):
            calls.append(value)
            return sentinel

        return message_phase.select_messages(frames, legacy), calls, sentinel

    def assert_no_comparison_buffers(self):
        self.assertEqual(self.int_buffers, [])
        self.assertEqual(self.products, [])

    def assert_selected(self, frames, tags, result, native):
        expected = _oracle(tags)
        self.assertEqual(len(native.calls), 2)
        self.assertEqual(native.calls[0], ("native",))
        _, packed, ctypes, functions = native.calls[1]
        self.assertEqual(packed, bytes(list(tags)))
        self.assertIs(ctypes, native.ctypes)
        self.assertIs(functions, native.functions)
        if expected == 0:
            self.assertIs(result, frames)
        elif expected == -2:
            self.assertIsNone(result)
        else:
            kept = _kept(frames)
            self.assertIsNot(result, frames)
            self.assertEqual(len(result), len(kept))
            self.assertTrue(all(a is b for a, b in zip(result, kept)))

    def test_constants_remain_compatible(self):
        self.assertEqual(bytes(message_phase._COMMENTARY), bytes([1]))
        self.assertEqual(bytes(message_phase._FINAL), bytes([2]))

    def test_small_combinations_match_independent_oracle(self):
        for count in (2, 3, 4):
            for tags in itertools.product(range(4), repeat=count):
                with self.subTest(tags=tags):
                    frames = _frames(tags)
                    native = self.install(_oracle(tags))
                    result, legacy, _ = self.run_select(frames)
                    self.assertEqual(legacy, [])
                    self.assert_selected(frames, tags, result, native)
        self.assert_no_comparison_buffers()

    def test_wrong_native_results_fall_back_once(self):
        for tags in ((1, 2), (0, 0), (2, 1), (2, 2), (1, 2, 2), (1, 2, 1)):
            expected = _oracle(tags)
            wrong = (expected + 1, -1, len(tags), str(expected), float(expected), True, None)
            for status in wrong:
                if type(status) is int and status == expected:
                    continue
                with self.subTest(tags=tags, status=status):
                    frames = _frames(tags)
                    self.install(status)
                    result, legacy, sentinel = self.run_select(frames)
                    self.assertIs(result, sentinel)
                    self.assertEqual(len(legacy), 1)
                    self.assertIs(legacy[0], frames)
        self.assert_no_comparison_buffers()

    def test_native_exception_falls_back_once(self):
        frames = _frames((1, 2))
        self.install(OSError("boom"))
        result, legacy, sentinel = self.run_select(frames)
        self.assertIs(result, sentinel)
        self.assertEqual(len(legacy), 1)
        self.assertIs(legacy[0], frames)

    def test_single_message_uses_unbound_status(self):
        for tag, status in ((0, 0), (2, 1), (1, -2), (3, -2)):
            with self.subTest(tag=tag):
                frames = _frames((tag,))
                native = self.install(status)
                result, legacy, _ = self.run_select(frames)
                self.assertEqual(legacy, [])
                self.assertEqual(native.calls, [("status", bytes([tag]), _MISSING, None)])
                if status == 0:
                    self.assertIs(result, frames)
                elif status == -2:
                    self.assertIsNone(result)
                else:
                    self.assertIsNot(result, frames)
                    self.assertEqual(result, frames)

    def test_no_messages_and_non_lists(self):
        frames = [{"type": "turn.started"}, {"item": {"type": "reasoning"}}]
        native = self.install(0)
        result, legacy, _ = self.run_select(frames)
        self.assertIs(result, frames)
        self.assertEqual((legacy, native.calls), ([], []))
        result, legacy, sentinel = self.run_select(tuple(frames))
        self.assertIs(result, sentinel)
        self.assertEqual(len(legacy), 1)

    def test_boundary_counts(self):
        for count in (63, 64, 8192):
            for tags in ((0,) * count, (1,) * (count - 1) + (2,)):
                with self.subTest(count=count, final=tags[-1]):
                    frames = _frames(tags)
                    native = self.install(_oracle(tags))
                    result, legacy, _ = self.run_select(frames)
                    self.assertEqual(legacy, [])
                    self.assert_selected(frames, tags, result, native)
        self.assert_no_comparison_buffers()

    def test_too_many_messages_fall_back_before_native(self):
        for tags in ((0,) * 8193, (1,) * 8192 + (2,)):
            with self.subTest(final=tags[-1]):
                frames = _frames(tags)
                native = self.install(_oracle(tags))
                result, legacy, sentinel = self.run_select(frames)
                self.assertIs(result, sentinel)
                self.assertEqual(len(legacy), 1)
                self.assertIs(legacy[0], frames)
                self.assertEqual(native.calls, [])
        self.assert_no_comparison_buffers()


if __name__ == "__main__":
    unittest.main()
