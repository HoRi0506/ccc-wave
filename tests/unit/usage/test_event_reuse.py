"""Unit tests for native zero-outcome turn reuse and packed reply checks."""

import copy
import ctypes
import itertools
import os
import sys
import types
import unittest
from unittest import mock

_USAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), 'wave', 'usage')
if _USAGE not in sys.path:
    sys.path.insert(0, _USAGE)

import event_summary  # noqa: E402

_COMPUTED = object()


class _FakeTurnIndex:
    """Records every mask and returns a configured or computed result."""

    def __init__(self, result=_COMPUTED, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def __call__(self, packed, size):
        self.calls.append((packed, size))
        if self.error is not None:
            raise self.error
        if self.result is not _COMPUTED:
            return self.result
        if packed.count(b'\x01') == 1:
            return packed.find(b'\x01') + 1
        return 0


def _patched(function):
    library = types.SimpleNamespace(ccc_turn_index=function)
    functions = {}
    event_summary.bind(library, functions, ctypes)
    fake = types.SimpleNamespace(_load=lambda: functions, _ctypes=ctypes)
    return mock.patch.object(event_summary, '_native_metrics', fake), functions


def _completed():
    return {'type': 'turn.completed', 'usage': {'input_tokens': 1}}


def _reasoning():
    return {'type': 'item.completed', 'item': {'type': 'reasoning'}}


def _message():
    return {'type': 'item.completed',
            'item': {'type': 'agent_message', 'text': 'x'}}


def _two_completions():
    return [_completed(), _reasoning(), _completed()]


class NativeTurnsTest(unittest.TestCase):
    def test_bind_registers_only_available_turn_index(self):
        function = _FakeTurnIndex()
        _, functions = _patched(function)
        self.assertIs(functions.get('ccc_turn_index'), function)
        self.assertNotIn('ccc_reply_diagnostic', functions)
        self.assertEqual(function.argtypes, [ctypes.c_char_p, ctypes.c_int64])
        self.assertIs(function.restype, ctypes.c_int64)
        self.assertEqual(function.calls, [])

    def test_zero_without_completion_returns_empty(self):
        function = _FakeTurnIndex()
        patch, _ = _patched(function)
        events = [{'type': 'thread.started'}, _reasoning(), _message()]
        with patch:
            self.assertEqual(event_summary._native_turns(events), [])
            self.assertEqual(event_summary.select_turns(events), [])
        self.assertEqual(function.calls, [(b'\x00\x00\x00', 3)] * 2)

    def test_zero_multiple_retains_identity_order_and_repeats(self):
        function = _FakeTurnIndex()
        patch, _ = _patched(function)
        first, second = _completed(), _completed()
        events = [first, _reasoning(), second, _message(), first, second]
        snapshot = copy.deepcopy(events)
        with patch:
            selected = event_summary._native_turns(events)
            via_facade = event_summary.select_turns(events)
        mask = b'\x01\x00\x01\x00\x01\x01'
        self.assertEqual(function.calls, [(mask, 6)] * 2)
        for result in (selected, via_facade):
            self.assertIsNot(result, events)
            self.assertEqual(len(result), 4)
            for actual, wanted in zip(result, [first, second, first, second]):
                self.assertIs(actual, wanted)
        self.assertEqual(list(itertools.compress(events, mask)), selected)
        self.assertEqual(events, snapshot)

    def test_zero_with_single_completion_falls_back(self):
        function = _FakeTurnIndex(result=0)
        patch, _ = _patched(function)
        events = [_reasoning(), _completed(), _message()]
        with patch:
            self.assertIsNone(event_summary._native_turns(events))
            selected = event_summary.select_turns(events)
        self.assertEqual(len(selected), 1)
        self.assertIs(selected[0], events[1])
        self.assertEqual(function.calls, [(b'\x00\x01\x00', 3)] * 2)

    def test_non_int_results_fall_back(self):
        for result in (False, True, 0.0, None, '0', b'\x00'):
            with self.subTest(result=result):
                function = _FakeTurnIndex(result=result)
                patch, _ = _patched(function)
                events = _two_completions()
                with patch:
                    self.assertIsNone(event_summary._native_turns(events))
                    selected = event_summary.select_turns(events)
                self.assertEqual(len(function.calls), 2)
                self.assertIs(selected[0], events[0])
                self.assertIs(selected[1], events[2])

    def test_wrong_positive_or_negative_index_falls_back(self):
        cases = (
            ([_reasoning(), _completed()], 1),
            ([_reasoning(), _completed()], 3),
            ([_reasoning(), _completed()], -1),
            (_two_completions(), 1),
            (_two_completions(), 3),
        )
        for events, result in cases:
            with self.subTest(result=result, size=len(events)):
                function = _FakeTurnIndex(result=result)
                patch, _ = _patched(function)
                with patch:
                    self.assertIsNone(event_summary._native_turns(events))
                self.assertEqual(len(function.calls), 1)

    def test_abi_failure_falls_back_to_legacy(self):
        function = _FakeTurnIndex(error=OSError('abi'))
        patch, _ = _patched(function)
        events = _two_completions()
        with patch:
            self.assertIsNone(event_summary._native_turns(events))
            selected = event_summary.select_turns(events)
        self.assertEqual([id(e) for e in selected], [id(events[0]), id(events[2])])

    def test_signature_mismatch_skips_call(self):
        function = _FakeTurnIndex()
        patch, _ = _patched(function)
        function.restype = ctypes.c_int32
        with patch:
            self.assertIsNone(event_summary._native_turns(_two_completions()))
        self.assertEqual(function.calls, [])

    def test_gates_skip_native_call(self):
        class Event(dict):
            pass

        too_many = [_reasoning()] * (event_summary._MAX_EVENTS + 1)
        cases = ([], tuple(_two_completions()), [Event(type='turn.completed')],
                 [_completed(), None], too_many)
        for events in cases:
            with self.subTest(size=len(events)):
                function = _FakeTurnIndex()
                patch, _ = _patched(function)
                with patch:
                    self.assertIsNone(event_summary._native_turns(events))
                self.assertEqual(function.calls, [])

    def test_mutation_between_calls_rebuilds_mask(self):
        function = _FakeTurnIndex()
        patch, _ = _patched(function)
        first, second = _completed(), _completed()
        events = [first, _message(), second]
        with patch:
            self.assertEqual(event_summary.select_turns(events), [first, second])
            second['type'] = 'item.completed'
            selected = event_summary.select_turns(events)
            self.assertEqual(len(selected), 1)
            self.assertIs(selected[0], first)
            first['type'] = 'turn.failed'
            self.assertEqual(event_summary.select_turns(events), [])
        masks = [call[0] for call in function.calls]
        self.assertEqual(masks, [b'\x01\x00\x01', b'\x01\x00\x00', b'\x00\x00\x00'])


def _reference_expected(tags):
    if len(tags) < 3 or tags[:2] != b'\x01\x02':
        return 1
    if tags[-1] == 4:
        return 2
    if tags[-1] != 3:
        return 1
    if any(tag not in (5, 6) for tag in tags[2:-1]):
        return 3
    count = tags.count(b'\x06')
    return 4 if count == 0 else 5 if count > 1 else 7


class ReplyExpectedTest(unittest.TestCase):
    def check(self, tags, expected):
        self.assertEqual(event_summary._reply_expected(bytes(tags)), expected)

    def test_short_and_boundaries(self):
        for tags in ([], [1], [1, 2], [2, 1, 3], [1, 1, 3], [0, 2, 3], [1, 2, 7]):
            with self.subTest(tags=tags):
                self.check(tags, 1)
        self.check([1, 2, 3], 4)
        self.check([1, 2, 4], 2)

    def test_priority(self):
        self.check([1, 2, 7, 4], 2)
        self.check([1, 2, 0, 7], 1)
        self.check([2, 2, 5, 4], 1)
        self.check([1, 2, 7, 6, 3], 3)

    def test_duplicates(self):
        self.check([1, 2, 6, 6, 3], 5)
        self.check([1, 2, 5, 6, 5, 6, 3], 5)
        self.check([1, 2, 5, 5, 3], 4)
        self.check([1, 2, 5, 6, 5, 3], 7)
        self.check([1, 2, 6, 3], 7)

    def test_invalid_interiors(self):
        for bad in (0, 1, 2, 3, 4, 7):
            for tags in ([1, 2, bad, 5, 6, 3], [1, 2, 5, bad, 6, 3],
                         [1, 2, 5, 6, bad, 3], [1, 2, bad, 3]):
                with self.subTest(tags=tags):
                    self.check(tags, 3)

    def test_matches_reference_exhaustively(self):
        for size in range(6):
            for tags in itertools.product(range(8), repeat=size):
                packed = bytes(tags)
                self.assertEqual(event_summary._reply_expected(packed),
                                 _reference_expected(packed), packed)


if __name__ == '__main__':
    unittest.main()
