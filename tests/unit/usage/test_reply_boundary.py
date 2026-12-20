"""Boundary shortcut tests for the optional native reply diagnostic."""

import ctypes
import pathlib
import sys
import types
import unittest
from unittest import mock

_USAGE = pathlib.Path(__file__).resolve().parents[3] / "wave" / "usage"
if str(_USAGE) not in sys.path:
    sys.path.insert(0, str(_USAGE))

import event_summary  # noqa: E402

UUID = "123e4567-e89b-12d3-a456-426614174000"
PAIR = [ctypes.c_char_p, ctypes.c_int64]
SCALARS = [ctypes.c_int64] * 3


class FakeFunction:
    def __init__(self, arguments, result=None, error=None):
        self.argtypes = list(arguments)
        self.restype = ctypes.c_int64
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, *arguments):
        self.calls.append(arguments)
        if self.error is not None:
            raise self.error
        return self.result


def make_events(size, last="turn.completed", first="thread.started",
                item="reasoning", message=False):
    events = [{"type": first, "thread_id": UUID}, {"type": "turn.started"}]
    for _ in range(size - 3):
        events.append({"type": "item.completed", "item": {"type": item}})
    if message:
        events[-1] = {"type": "item.completed",
                      "item": {"type": "agent_message", "text": "{}"}}
    events.append({"type": last})
    return events


class BindTest(unittest.TestCase):
    def test_bind_sets_signatures_independently(self):
        names = (event_summary._TURN_INDEX, event_summary._REPLY_DIAGNOSTIC,
                 event_summary._REPLY_BOUNDARY)
        library = types.SimpleNamespace(**{name: FakeFunction([]) for name in names})
        functions = {}
        event_summary.bind(library, functions, ctypes)
        boundary = functions[event_summary._REPLY_BOUNDARY]
        self.assertEqual(boundary.argtypes, SCALARS)
        self.assertIs(boundary.restype, ctypes.c_int64)
        self.assertEqual(functions[event_summary._REPLY_DIAGNOSTIC].argtypes, PAIR * 2)
        self.assertEqual(functions[event_summary._TURN_INDEX].argtypes, PAIR)
        self.assertEqual(boundary.calls, [])

    def test_missing_boundary_does_not_affect_other_exports(self):
        library = types.SimpleNamespace(**{
            event_summary._TURN_INDEX: FakeFunction([]),
            event_summary._REPLY_DIAGNOSTIC: FakeFunction([]),
        })
        functions = {event_summary._REPLY_BOUNDARY: object()}
        event_summary.bind(library, functions, ctypes)
        self.assertNotIn(event_summary._REPLY_BOUNDARY, functions)
        self.assertIn(event_summary._REPLY_DIAGNOSTIC, functions)
        self.assertIn(event_summary._TURN_INDEX, functions)


class ReplyBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.full = FakeFunction(PAIR * 2, result=2)
        self.boundary = FakeFunction(SCALARS, result=2)
        self.functions = {event_summary._REPLY_DIAGNOSTIC: self.full,
                          event_summary._REPLY_BOUNDARY: self.boundary}
        self.loads = 0

        def load():
            self.loads += 1
            return self.functions

        fake = types.SimpleNamespace(_load=load, _ctypes=ctypes)
        patcher = mock.patch.object(event_summary, "_native_metrics", fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failed_shortcut_skips_full_native_call(self):
        for size in (64, 8192):
            self.boundary.calls.clear()
            label = event_summary.diagnose(make_events(size, "turn.failed"))
            self.assertEqual(label, "codex.turn_failed")
            self.assertEqual(self.boundary.calls, [(1, 2, 4)])
        self.assertEqual(self.full.calls, [])

    def test_size_limits(self):
        label = event_summary.diagnose(make_events(63, "turn.failed"))
        self.assertEqual(label, "codex.turn_failed")
        self.assertEqual(self.boundary.calls, [])
        self.assertEqual(len(self.full.calls), 1)
        self.assertEqual(self.full.calls[0][1], 63)
        self.assertIsNone(event_summary.diagnose(make_events(8193, "turn.failed")))
        self.assertEqual(self.boundary.calls, [])
        self.assertEqual(len(self.full.calls), 1)

    def test_malformed_prefix_precedes_last(self):
        self.boundary.result = 1
        bad_second = make_events(64, "turn.failed")
        bad_second[1] = {"type": "thread.started"}
        not_dict = make_events(64)
        not_dict[0] = ["thread.started"]
        cases = [
            (make_events(64, "turn.failed", first="turn.started"), (7, 2, 4)),
            (make_events(64, first="turn.started"), (7, 2, 3)),
            (bad_second, (1, 7, 4)),
            (not_dict, (0, 2, 3)),
            (make_events(64, "item.completed"), (1, 2, 7)),
        ]
        for events, tags in cases:
            self.boundary.calls.clear()
            self.assertEqual(event_summary.diagnose(events), "codex.boundary")
            self.assertEqual(self.boundary.calls, [tags])
        self.assertEqual(self.full.calls, [])

    def test_mixed_tool_items_with_failed_turn(self):
        events = make_events(100, "turn.failed", item="command_execution",
                             message=True)
        events[50] = "not an event"
        self.assertEqual(event_summary.diagnose(events), "codex.turn_failed")
        self.assertEqual(self.boundary.calls, [(1, 2, 4)])
        self.assertEqual(self.full.calls, [])

    def test_missing_boundary_export_uses_full_path(self):
        del self.functions[event_summary._REPLY_BOUNDARY]
        label = event_summary.diagnose(make_events(64, "turn.failed"))
        self.assertEqual(label, "codex.turn_failed")
        (tags, size, thread, thread_size), = self.full.calls
        self.assertEqual((size, len(tags)), (64, 64))
        self.assertEqual((tags[:2], tags[-1]), (b"\x01\x02", 4))
        self.assertEqual((thread, thread_size), (b"", 0))
        self.assertEqual(self.loads, 1)

    def test_original_export_required_for_shortcut(self):
        events = make_events(64, "turn.failed")
        del self.functions[event_summary._REPLY_DIAGNOSTIC]
        self.assertIsNone(event_summary.diagnose(events))
        self.functions[event_summary._REPLY_DIAGNOSTIC] = FakeFunction(PAIR, result=2)
        self.assertIsNone(event_summary.diagnose(events))
        self.functions = None
        self.assertIsNone(event_summary.diagnose(events))
        self.assertEqual(self.boundary.calls, [])

    def test_invalid_boundary_results_return_none_once(self):
        failed = make_events(64, "turn.failed")
        malformed = make_events(64, first="turn.started")
        cases = [(failed, value) for value in (1, 0, -1, 3, 7, True, 2.0, None, "2")]
        cases.append((malformed, True))
        cases.append((malformed, 2))
        for events, value in cases:
            self.boundary.calls.clear()
            self.boundary.result = value
            self.assertIsNone(event_summary.diagnose(events), repr(value))
            self.assertEqual(len(self.boundary.calls), 1)
        self.assertEqual(self.full.calls, [])

    def test_boundary_exception_returns_none(self):
        self.boundary.error = OSError("native failure")
        self.assertIsNone(event_summary.diagnose(make_events(64, "turn.failed")))
        self.assertEqual(len(self.boundary.calls), 1)
        self.assertEqual(self.full.calls, [])

    def test_boundary_signature_mismatch_returns_none(self):
        events = make_events(64, "turn.failed")
        for arguments, restype in ((SCALARS[:2], ctypes.c_int64),
                                   (PAIR + [ctypes.c_int64], ctypes.c_int64),
                                   (SCALARS, ctypes.c_int32)):
            self.boundary.argtypes = arguments
            self.boundary.restype = restype
            self.assertIsNone(event_summary.diagnose(events))
        self.assertEqual(self.boundary.calls, [])
        self.assertEqual(self.full.calls, [])

    def test_valid_completed_reply_unchanged(self):
        self.full.result = 7
        sizes = (4, 63, 64, 8192)
        for size in sizes:
            label = event_summary.diagnose(make_events(size, message=True))
            self.assertEqual(label, "codex.answer_json")
        self.assertEqual(self.boundary.calls, [])
        self.assertEqual(len(self.full.calls), len(sizes))
        self.assertEqual(self.loads, len(sizes))
        for (tags, size, thread, thread_size), expected in zip(self.full.calls, sizes):
            self.assertEqual((len(tags), size), (expected, expected))
            self.assertEqual((thread, thread_size), (UUID.encode("ascii"), 36))

    def test_small_failed_reply_unchanged(self):
        for size in (3, 4, 63):
            label = event_summary.diagnose(make_events(size, "turn.failed"))
            self.assertEqual(label, "codex.turn_failed")
        self.assertEqual(self.boundary.calls, [])
        self.assertEqual(len(self.full.calls), 3)


if __name__ == "__main__":
    unittest.main()
