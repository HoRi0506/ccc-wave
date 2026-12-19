"""Memory-shape tests for message_phase index storage and span copying."""

import sys
import unittest
from array import array
from pathlib import Path
from unittest import mock

_USAGE = str(Path(__file__).resolve().parents[3] / "wave" / "usage")
if _USAGE not in sys.path:
    sys.path.append(_USAGE)

import message_phase  # noqa: E402

REASONING = {"type": "item.completed", "item": {"type": "reasoning"}}
TOOL = {"type": "item.started", "item": {"type": "command_execution"}}


def message(phase, text="t", kind="item.completed"):
    return {"type": kind,
            "item": {"type": "agent_message", "text": text, "phase": phase}}


def build(total, positions):
    """Frames with commentary at positions and final_answer at the last one."""
    frames = [REASONING if i % 2 else TOOL for i in range(total)]
    for position in positions[:-1]:
        frames[position] = message("commentary")
    frames[positions[-1]] = message("final_answer")
    return frames


def without(frames, positions):
    dropped = set(positions[:-1])
    return [f for i, f in enumerate(frames) if i not in dropped]


def oracle(tags):
    count = len(tags)
    if count == 1:
        return {0: 0, 2: 1}.get(tags[0], -2)
    if tags == bytes(count):
        return 0
    if tags == b"\x01" * (count - 1) + b"\x02":
        return count
    return -2


def reference(frames, dropped):
    """Previous _retain semantics, used as the behavioral oracle."""
    kept, start = [], 0
    for index in dropped:
        if start < index:
            kept += frames[start:index]
        start = index + 1
    kept += frames[start:]
    return kept


class Recording(list):
    def __init__(self, values):
        super().__init__(values)
        self.lengths = []

    def __getitem__(self, key):
        value = super().__getitem__(key)
        if isinstance(key, slice):
            self.lengths.append(len(value))
        return value


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.calls, self.legacy_calls = [], []

        def status(tags, *rest):
            self.calls.append((bytes(tags), len(rest)))
            return oracle(tags)

        for patch in (
                mock.patch.object(message_phase, "_native",
                                  lambda: (None, None)),
                mock.patch.object(message_phase, "_native_status", status)):
            patch.start()
            self.addCleanup(patch.stop)

    def legacy(self, frames):
        self.legacy_calls.append(frames)
        return "legacy"

    def assert_selected(self, frames, positions):
        self.calls.clear()
        result = message_phase.select_messages(frames, self.legacy)
        expected = without(frames, positions)
        self.assertEqual(self.legacy_calls, [])
        self.assertIs(type(result), list)
        self.assertIsNot(result, frames)
        self.assertEqual(len(result), len(expected))
        self.assertTrue(all(a is b for a, b in zip(result, expected)))
        count = len(positions)
        self.assertEqual(self.calls, [(b"\x01" * (count - 1) + b"\x02", 2)])

    def test_index_storage_thresholds(self):
        for count in (63, 64, 65):
            with self.subTest(count=count):
                positions = list(range(2, 2 + 3 * count, 3))
                self.assert_selected(build(positions[-1] + 3, positions),
                                     positions)

    def test_large_gaps(self):
        positions = [2, 3001, 3002, 9000, 20000]
        self.assert_selected(build(20500, positions), positions)
        positions = list(range(2, 70)) + [5000, 40000]
        self.assert_selected(build(40100, positions), positions)

    def test_uint16_boundary_lengths(self):
        head = list(range(2, 70))
        for total, tail in ((65536, [65534]), (65537, [65535]),
                            (65538, [65535, 65536])):
            with self.subTest(total=total):
                positions = head + tail
                self.assert_selected(build(total, positions), positions)

    def test_index_65535_in_last_frame_is_rejected(self):
        frames = build(65536, list(range(2, 70)) + [65535])
        self.assertIsNone(message_phase.select_messages(frames, self.legacy))
        self.assertEqual(self.legacy_calls, [])
        self.assertEqual(self.calls[0][0][-1], 3)

    def test_malformed_message_is_rejected(self):
        positions = list(range(2, 72))
        frames = build(80, positions)
        frames[10]["item"]["text"] = None
        self.assertIsNone(message_phase.select_messages(frames, self.legacy))
        self.assertEqual(self.legacy_calls, [])

    def test_message_cutoff(self):
        positions = list(range(2, 2 + 8192))
        self.assert_selected(build(8192 + 3, positions), positions)
        self.calls.clear()
        frames = build(8193 + 3, list(range(2, 2 + 8193)))
        result = message_phase.select_messages(frames, self.legacy)
        self.assertEqual(result, "legacy")
        self.assertEqual(len(self.legacy_calls), 1)
        self.assertIs(self.legacy_calls[0], frames)
        self.assertEqual(self.calls, [])

    def test_non_list_uses_legacy(self):
        frames = tuple(build(10, [2, 3]))
        self.assertEqual(message_phase.select_messages(frames, self.legacy),
                         "legacy")
        self.assertEqual(len(self.legacy_calls), 1)


class RetainTest(unittest.TestCase):
    def check(self, total, dropped):
        frames = Recording(range(total))
        result = message_phase._retain(frames, dropped)
        self.assertIs(type(result), list)
        self.assertIsNot(result, frames)
        self.assertEqual(result, reference(list(range(total)), dropped))
        self.assertLessEqual(max(frames.lengths, default=0), 1024)
        return frames.lengths

    def test_matches_reference_with_bounded_slices(self):
        cases = [(0, []), (10, []), (3000, []), (3000, [0]), (3000, [2999]),
                 (5000, [1, 2, 3000, 3001]), (65536, [65537]),
                 (65536, [70000, 3]), (3000, [-1]), (3000, [-2500]),
                 (3000, [-2500, -10]), (3000, [10, 5]), (3000, [2000, 2000]),
                 (3000, [-5000]), (3000, [1500, -1])]
        for total, dropped in cases:
            with self.subTest(total=total, dropped=dropped):
                self.check(total, dropped)

    def test_array_dropped(self):
        self.check(5000, array("H", [100, 4000]))
        self.check(70000, array("Q", [65536, 69000]))

    def test_short_spans_are_direct(self):
        self.assertEqual(self.check(100, [10, 11]), [10, 88])
        self.assertEqual(self.check(2050, [1024]), [1024, 1024, 1])

    def test_exceptions_match_reference(self):
        for dropped in ([None], [2000.5], ["x"]):
            with self.subTest(dropped=dropped):
                with self.assertRaises(TypeError):
                    reference(list(range(4000)), dropped)
                with self.assertRaises(TypeError):
                    message_phase._retain(list(range(4000)), dropped)


if __name__ == "__main__":
    unittest.main()
