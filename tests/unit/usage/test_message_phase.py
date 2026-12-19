"""Checked phase selection and the exact packaged selection boundary."""

import ctypes
import itertools
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import message_phase
import native_metrics
import phase_overlay
import response_decode

_ABSENT = object()


def frames_for(phases):
    frames = [{"type": "start"}, {"type": "metadata"}]
    for phase in phases:
        item = {"type": "agent_message", "text": "answer"}
        if phase is not _ABSENT:
            item["phase"] = phase
        frames.append({"type": "item.completed", "item": item})
    return frames + [{"type": "end"}]


def legacy_select(frames):
    indices = [i for i, frame in enumerate(frames)
               if type(frame) is dict and type(frame.get("item")) is dict
               and frame["item"].get("type") == "agent_message"]
    if not any("phase" in frames[i]["item"] for i in indices):
        return frames
    phases = []
    for i in indices:
        frame, item = frames[i], frames[i]["item"]
        if (not 2 <= i < len(frames) - 1 or frame.get("type") != "item.completed"
                or type(item.get("text")) is not str
                or type(item.get("phase")) is not str):
            return None
        phases.append(item["phase"])
    if phases != ["commentary"] * (len(phases) - 1) + ["final_answer"]:
        return None
    removed = set(indices[:-1])
    return [frame for i, frame in enumerate(frames) if i not in removed]


class FakeExport:
    def __init__(self):
        self.calls = []
        self.result = _ABSENT
        self.error = None

    def __call__(self, tags, length):
        self.calls.append((tags, length))
        if self.error is not None:
            raise self.error
        if self.result is not _ABSENT:
            return self.result
        if tags == b"\x00" * length:
            return 0
        return length if tags == b"\x01" * (length - 1) + b"\x02" else -2


class MessagePhaseTests(unittest.TestCase):
    def setUp(self):
        self.export = FakeExport()
        functions = {}
        message_phase.bind(SimpleNamespace(ccc_message_phase=self.export), functions, ctypes)
        active = patch.object(native_metrics, "_functions", functions)
        active.start()
        self.addCleanup(active.stop)
        self.legacy = Mock(side_effect=legacy_select)

    def select(self, frames):
        return response_decode.select_messages(frames, self.legacy)

    def test_signature_and_optional_binding(self):
        self.assertEqual(self.export.argtypes, [ctypes.c_char_p, ctypes.c_int64])
        self.assertIs(self.export.restype, ctypes.c_int64)
        functions = {}
        message_phase.bind(SimpleNamespace(), functions, ctypes)
        self.assertEqual(functions, {})

    def test_identity_without_phases_or_messages(self):
        for frames in ([], [{"item": None}], frames_for([_ABSENT, _ABSENT])):
            self.assertIs(self.select(frames), frames)
        self.assertEqual(self.export.calls, [(b"\x00\x00", 2)])
        self.legacy.assert_not_called()

    def test_removes_only_commentary_preserving_identity_and_order(self):
        frames = frames_for(["commentary", "commentary", "final_answer"])
        other = {"type": "tool", "item": {"phase": "commentary"}}
        frames.insert(3, other)
        expected = [frames[i] for i in (0, 1, 3, 5, 6)]
        selected = self.select(frames)
        self.assertIsNot(selected, frames)
        self.assertEqual(len(selected), len(expected))
        self.assertTrue(all(a is b for a, b in zip(selected, expected)))
        self.assertEqual(self.export.calls, [(b"\x01\x01\x02", 3)])
        self.legacy.assert_not_called()

    def test_phase_sequences_match_reference(self):
        for size in range(1, 5):
            for phases in itertools.product((_ABSENT, "commentary", "final_answer", "bad"), repeat=size):
                with self.subTest(phases=phases):
                    frames = frames_for(phases)
                    self.assertEqual(self.select(frames), legacy_select(frames))
        self.legacy.assert_not_called()

    def test_malformed_messages_and_positions(self):
        cases = []
        for field, values in (("phase", (None, False, 1, [], {})),
                              ("text", (None, False, 1, [], {}))):
            for value in values:
                frames = frames_for(["final_answer"])
                frames[2]["item"][field] = value
                cases.append(frames)
        frames = frames_for(["final_answer"])
        del frames[2]["item"]["text"]
        cases.append(frames)
        frames = frames_for(["final_answer"])
        frames[2]["type"] = "item.started"
        cases.append(frames)
        for index in (0, 1, 3):
            frames = frames_for(["final_answer"])
            frames[index], frames[2] = frames[2], frames[index]
            cases.append(frames)
        for frames in cases:
            with self.subTest(frames=frames):
                self.assertIsNone(self.select(frames))
        self.legacy.assert_not_called()

    def test_exact_dicts_only_and_unphased_fields_ignored(self):
        class DictSubclass(dict):
            pass
        frames = frames_for([_ABSENT])
        frames[2]["type"] = None
        frames[2]["item"]["text"] = None
        frames.insert(0, DictSubclass(item={"type": "agent_message", "phase": "bad"}))
        frames.append({"item": DictSubclass(type="agent_message", phase="bad")})
        self.assertIs(self.select(frames), frames)
        self.assertEqual(self.export.calls, [(b"\x00", 1)])

    def test_unexpected_results_fall_back_once(self):
        frames = frames_for(["commentary", "final_answer"])
        for result in (-1, -2, 0, 1, 3, 256, None, True, 2.0, "2", 10 ** 30):
            with self.subTest(result=result):
                self.legacy.reset_mock()
                self.export.result = result
                self.assertEqual(self.select(frames), legacy_select(frames))
                self.legacy.assert_called_once_with(frames)

    def test_wrong_positive_never_accepts_invalid_phases(self):
        for phases in (("final_answer", "commentary"), (_ABSENT, "final_answer"), (None,)):
            frames = frames_for(phases)
            self.export.result = len(phases)
            self.legacy.reset_mock()
            self.assertIsNone(self.select(frames))
            self.legacy.assert_called_once_with(frames)
        frames = frames_for([_ABSENT])
        self.export.result = 1
        self.assertIs(self.select(frames), frames)

    def test_missing_error_and_signature_failures_use_legacy(self):
        frames = frames_for(["final_answer"])
        for functions in (None, {}):
            with patch.object(native_metrics, "_functions", functions):
                self.legacy.reset_mock()
                self.assertEqual(self.select(frames), legacy_select(frames))
                self.legacy.assert_called_once_with(frames)
        for attribute, value in (("argtypes", [ctypes.c_int64] * 2),
                                 ("restype", ctypes.c_int32), ("error", RuntimeError("native"))):
            with patch.object(self.export, attribute, value):
                self.legacy.reset_mock()
                self.assertEqual(self.select(frames), legacy_select(frames))
                self.legacy.assert_called_once_with(frames)

    def test_legacy_exception_propagates_once_outside_native_try(self):
        legacy = Mock(side_effect=ValueError("legacy"))
        with patch.object(native_metrics, "_functions", None):
            with self.assertRaisesRegex(ValueError, "legacy"):
                message_phase.select_messages(frames_for(["final_answer"]), legacy)
        legacy.assert_called_once()

    def test_message_count_boundaries_and_missing_facade_module(self):
        frames = frames_for(["commentary"] * 8191 + ["final_answer"])
        self.assertEqual(len(self.select(frames)), 4)
        self.assertEqual(self.export.calls[-1][1], 8192)
        frames.insert(2, frames[2])
        self.assertEqual(self.select(frames), legacy_select(frames))
        self.legacy.assert_called_once_with(frames)
        self.assertEqual(len(self.export.calls), 1)
        with patch.object(response_decode, "_message_phase", None):
            self.legacy.reset_mock()
            self.assertEqual(self.select(frames), legacy_select(frames))
            self.legacy.assert_called_once_with(frames)

    def test_oversized_unphased_and_late_malformed_tags(self):
        frames = frames_for([_ABSENT] * 8193)
        self.assertIs(self.select(frames), frames)
        self.legacy.assert_called_once_with(frames)
        self.assertEqual(self.export.calls, [])
        frames = frames_for(["commentary"] * 8190 + ["bad", "final_answer"])
        self.assertIsNone(self.select(frames))
        self.assertEqual(self.export.calls, [(b"\x01" * 8190 + b"\x03\x02", 8192)])
        self.legacy.assert_called_once()


class PhaseOverlayTests(unittest.TestCase):
    def test_exact_edit_mode_preservation_and_idempotence(self):
        body = b"def parse():\n    selected = _final_only(frames)\n    return selected\n"
        other = (b"unchanged", 0o640)
        items = {phase_overlay._KEY: (body, 0o755), "other": other}
        phase_overlay.apply(items)
        expected = body.replace(phase_overlay._BEFORE, phase_overlay._AFTER)
        self.assertEqual(items[phase_overlay._KEY], (expected, 0o755))
        self.assertIs(items["other"], other)
        once = dict(items)
        phase_overlay.apply(items)
        self.assertEqual(items, once)

    def test_drift_and_duplicates_rejected_without_mutation(self):
        before, after = phase_overlay._BEFORE, phase_overlay._AFTER
        for body in (b"", before + b"\n" + before, after + b"\n" + after,
                     before + b"\n" + after, b"#" + before, before + b" # drift",
                     after + b"extra", b" selected = _final_only(other)\n"):
            with self.subTest(body=body):
                items = {phase_overlay._KEY: (body, 0o600)}
                original = dict(items)
                with self.assertRaises(ValueError):
                    phase_overlay.apply(items)
                self.assertEqual(items, original)
