import ctypes
import unittest
from types import SimpleNamespace
from unittest import mock

import event_summary
import turn_bulk


_MANY = 1 << 56


def _tags(size, positions):
    packed = bytearray(size)
    for position in positions:
        packed[position] = 1
    return bytes(packed)


def _function(result):
    function = mock.Mock(return_value=result)
    function.argtypes = [ctypes.c_char_p, ctypes.c_int64]
    function.restype = ctypes.c_int64
    return function


class TurnTransferTests(unittest.TestCase):
    def assertSelection(self, actual, expected):
        self.assertIs(type(actual), list)
        self.assertEqual(len(actual), len(expected))
        for selected, original in zip(actual, expected):
            self.assertIs(selected, original)

    def assertDelegates(self, events, packed, result):
        marker = object()
        fallback = mock.Mock(return_value=marker)
        self.assertIs(turn_bulk.select_positions(
            events, packed, result, fallback), marker)
        self.assertEqual(fallback.call_count, 1)
        arguments = fallback.call_args[0]
        self.assertEqual(len(arguments), 3)
        for actual, original in zip(arguments, (events, packed, result)):
            self.assertIs(actual, original)

    def test_contiguous_runs_include_full_copy_and_preserve_identity(self):
        for size in (1024, 8192):
            events = [object() for _ in range(size)]
            events[2] = events[4] = events[size // 2] = events[-1]
            for start, end in ((0, size), (0, 5), (size - 5, size),
                               (size // 2 - 3, size // 2 + 4)):
                with self.subTest(size=size, start=start, end=end):
                    fallback = mock.Mock(side_effect=AssertionError('fallback'))
                    selected = turn_bulk.select_positions(
                        events, _tags(size, range(start, end)), _MANY, fallback)
                    self.assertSelection(selected, events[start:end])
                    self.assertIsNot(selected, events)
                    fallback.assert_not_called()

    def test_forged_and_nonexact_results_delegate(self):
        class IntResult(int):
            pass

        events = [object() for _ in range(1024)]
        packed = _tags(1024, range(10, 20))
        for result in (-1, 0, _MANY - 1, _MANY + 1, 1 << 57,
                       True, False, float(_MANY), IntResult(_MANY), None):
            with self.subTest(result=result, kind=type(result)):
                self.assertDelegates(events, packed, result)

    def test_short_and_discontinuous_runs_delegate(self):
        events = [object() for _ in range(1024)]
        cases = [range(count) for count in range(5)]
        cases += ([0, 1, 2, 3, 5], [0, 100, 200, 300, 1023],
                  list(range(20)) + list(range(21, 1024)))
        for positions in cases:
            with self.subTest(count=len(positions)):
                self.assertDelegates(events, _tags(1024, positions), _MANY)

    def test_every_invalid_byte_delegates_inside_and_outside_run(self):
        events = [object() for _ in range(1024)]
        valid = _tags(1024, range(100, 110))
        for invalid in range(2, 256):
            for position in (0, 31, 99, 100, 104, 109, 110, 1023):
                with self.subTest(invalid=invalid, position=position):
                    packed = bytearray(valid)
                    packed[position] = invalid
                    self.assertDelegates(events, bytes(packed), _MANY)

    def test_nonexact_container_types_delegate(self):
        class EventList(list):
            pass

        class PackedBytes(bytes):
            pass

        events = [object() for _ in range(1024)]
        packed = _tags(1024, range(10))
        cases = ((tuple(events), packed), (EventList(events), packed),
                 (events, PackedBytes(packed)), (events, bytearray(packed)),
                 (events, memoryview(packed)))
        for source, tags in cases:
            with self.subTest(events=type(source), packed=type(tags)):
                self.assertDelegates(source, tags, _MANY)

    def test_lengths_and_changed_event_lengths_delegate(self):
        for size in (0, 1, 1023, 8193):
            events = [object() for _ in range(size)]
            with self.subTest(size=size):
                self.assertDelegates(events, b'\x01' * size, _MANY)
        for size in (1024, 8192):
            for difference in (-1, 1):
                with self.subTest(size=size, difference=difference):
                    events = [object() for _ in range(size + difference)]
                    self.assertDelegates(events, b'\x01' * size, _MANY)

    def test_four_positions_keep_original_selection(self):
        events = [object() for _ in range(1024)]
        events[2] = events[900]
        positions = (2, 10, 900, 1023)
        result = sum((position + 1) << (14 * slot)
                     for slot, position in enumerate(positions))
        fallback = mock.Mock(wraps=event_summary._turn_positions.select_positions)
        selected = turn_bulk.select_positions(
            events, _tags(1024, positions), result, fallback)
        self.assertSelection(selected, [events[position] for position in positions])
        self.assertEqual(fallback.call_count, 1)

    def test_entrypoint_calls_positions_and_helper_once(self):
        events = [object() for _ in range(1024)]
        packed = _tags(1024, range(20, 30))
        positions = _function(_MANY)
        index = _function(0)
        fallback = event_summary._turn_positions.select_positions
        with mock.patch.object(turn_bulk, 'select_positions',
                               wraps=turn_bulk.select_positions) as helper:
            selected = event_summary._select_native_turns(
                events, packed, index, {'ccc_turn_positions': positions}, ctypes)
        self.assertSelection(selected, events[20:30])
        positions.assert_called_once_with(packed, len(packed))
        index.assert_not_called()
        helper.assert_called_once_with(events, packed, _MANY, fallback)

    def test_native_boundaries_keep_index_and_legacy_paths(self):
        for size in (1023, 1024, 8192, 8193):
            events = [{'type': 'turn.completed'} for _ in range(size)]
            positions = _function(_MANY)
            index = _function(0)
            native = SimpleNamespace(
                _ctypes=ctypes, _load=mock.Mock(return_value={
                    'ccc_turn_index': index, 'ccc_turn_positions': positions}))
            with self.subTest(size=size):
                with mock.patch.object(event_summary, '_native_metrics', native):
                    selected = event_summary.select_turns(events)
                self.assertSelection(selected, events)
                self.assertIsNot(selected, events)
                self.assertEqual(positions.call_count, int(1024 <= size <= 8192))
                self.assertEqual(index.call_count, int(size == 1023))
                self.assertEqual(native._load.call_count, int(size <= 8192))

    def test_length_change_during_native_call_delegates_once(self):
        for difference in (-1, 1):
            events = [object() for _ in range(1024)]
            packed = b'\x01' * 1024
            positions = _function(_MANY)
            index = _function(0)

            def mutate(*arguments):
                if difference < 0:
                    events.pop()
                else:
                    events.append(object())
                return _MANY

            positions.side_effect = mutate
            marker = object()
            with self.subTest(difference=difference):
                with mock.patch.object(event_summary._turn_positions,
                                       'select_positions', return_value=marker) as fallback:
                    self.assertIs(event_summary._select_native_turns(
                        events, packed, index, {'ccc_turn_positions': positions},
                        ctypes), marker)
                positions.assert_called_once_with(packed, 1024)
                fallback.assert_called_once_with(events, packed, _MANY)
                index.assert_not_called()

    def test_invalid_positions_signature_is_not_called(self):
        events = [{'type': 'turn.completed'} for _ in range(1024)]
        for attribute, value in (('argtypes', [ctypes.c_char_p]),
                                 ('restype', ctypes.c_int32)):
            positions = _function(_MANY)
            setattr(positions, attribute, value)
            index = _function(0)
            native = SimpleNamespace(
                _ctypes=ctypes, _load=mock.Mock(return_value={
                    'ccc_turn_index': index, 'ccc_turn_positions': positions}))
            with self.subTest(attribute=attribute):
                with mock.patch.object(event_summary, '_native_metrics', native):
                    self.assertIsNone(event_summary._native_turns(events))
                positions.assert_not_called()
                index.assert_not_called()

    def test_old_library_uses_index_once(self):
        events = [{'type': 'turn.completed'} for _ in range(1024)]
        index = _function(0)
        native = SimpleNamespace(
            _ctypes=ctypes, _load=mock.Mock(return_value={'ccc_turn_index': index}))
        with mock.patch.object(event_summary, '_native_metrics', native):
            with mock.patch.object(turn_bulk, 'select_positions') as helper:
                selected = event_summary._native_turns(events)
        self.assertSelection(selected, events)
        index.assert_called_once_with(b'\x01' * 1024, 1024)
        helper.assert_not_called()
