import itertools
import unittest
from unittest import mock

import turn_positions


_MANY = 1 << 56


def _encode(positions):
    return sum((position + 1) << (14 * slot)
               for slot, position in enumerate(positions))


def _tags(length, positions):
    packed = bytearray(length)
    for position in positions:
        packed[position] = 1
    return bytes(packed)


def _legacy_positions(events, packed, result):
    if type(result) is not int:
        return None
    count = packed.count(1)
    if count > 4:
        if result != _MANY:
            return None
        return list(itertools.compress(events, packed))
    if result < 0 or result >> (count * 14):
        return None
    selected = []
    start = 0
    for slot in range(count):
        found = packed.find(b'\x01', start)
        position = (result >> (slot * 14)) & ((1 << 14) - 1)
        if found < 0 or position != found + 1:
            return None
        selected.append(events[found])
        start = found + 1
    return selected


class TurnReuseTests(unittest.TestCase):
    def assertSelection(self, actual, expected):
        if expected is None:
            self.assertIsNone(actual)
            return
        self.assertIsInstance(actual, list)
        self.assertEqual(len(actual), len(expected))
        for selected, original in zip(actual, expected):
            self.assertIs(selected, original)

    def test_zero_through_five_at_fast_path_boundaries(self):
        for length in (1024, 8192):
            events = [object() for _ in range(length)]
            candidates = (0, 1, length // 2, length - 2, length - 1)
            for count in range(6):
                positions = sorted(candidates[-count:]) if count else []
                result = _encode(positions) if count <= 4 else _MANY
                with self.subTest(length=length, count=count):
                    self.assertSelection(
                        turn_positions.select_positions(
                            events, _tags(length, positions), result),
                        [events[position] for position in positions])

    def test_sparse_path_does_not_compress(self):
        events = [object() for _ in range(1024)]
        compress = itertools.compress
        with mock.patch.object(turn_positions.itertools, 'compress',
                               wraps=compress) as patched:
            for positions in ([], [0], [1023], [0, 9, 500, 1023]):
                self.assertSelection(
                    turn_positions.select_positions(
                        events, _tags(1024, positions), _encode(positions)),
                    [events[position] for position in positions])
            self.assertEqual(patched.call_count, 0)

    def test_forged_slots_gaps_and_unused_bits(self):
        events = [object() for _ in range(1024)]
        positions = [0, 9, 10, 1023]
        packed = _tags(1024, positions)
        forged = (
            0, _encode([0, 9, 10]), _encode([0, 10, 1023]),
            _encode([0, 9, 10, 1022]), _encode([9, 0, 10, 1023]),
            _encode([0, 9, 9, 1023]), 1 | (11 << 28), 11 << 14,
            _encode(positions) | _MANY, 1 << 57,
            _encode([0, 9, 10, 16382]), -1,
        )
        for result in forged:
            with self.subTest(result=result):
                self.assertIsNone(turn_positions.select_positions(
                    events, packed, result))
        self.assertIsNone(turn_positions.select_positions(
            events, _tags(1024, [0, 9, 10]), _encode(positions)))
        self.assertIsNone(turn_positions.select_positions(
            events, _tags(1024, [0, 9, 10, 100, 1023]),
            _encode([0, 9, 10, 100])))
        self.assertIsNone(turn_positions.select_positions(
            events, bytes(1024), 1))

    def test_identity_order_and_duplicates(self):
        events = [object() for _ in range(1024)]
        shared = object()
        events[2] = events[900] = shared
        positions = [2, 10, 900, 1023]
        selected = turn_positions.select_positions(
            events, _tags(1024, positions), _encode(positions))
        self.assertSelection(selected, [events[index] for index in positions])
        self.assertIs(selected[0], selected[2])
        self.assertIsNot(selected, events)

    def test_repeated_calls_observe_changes(self):
        events = [object() for _ in range(1024)]
        positions = [1, 5]
        packed = _tags(1024, positions)
        result = _encode(positions)
        first = turn_positions.select_positions(events, packed, result)
        original = events[1]
        events[1] = object()
        second = turn_positions.select_positions(events, packed, result)
        self.assertIs(first[0], original)
        self.assertSelection(second, [events[1], events[5]])
        packed = _tags(1024, [2, 6])
        self.assertIsNone(turn_positions.select_positions(events, packed, result))
        self.assertSelection(turn_positions.select_positions(
            events, packed, _encode([2, 6])), [events[2], events[6]])

    def test_nonbinary_tags_retain_count_one_semantics(self):
        events = [object() for _ in range(1024)]
        for positions in ([], [0, 20, 1023], [0, 1, 20, 900, 1023]):
            packed = bytearray(_tags(1024, positions))
            packed[10] = 2
            packed[11] = 255
            packed = bytes(packed)
            result = _MANY if len(positions) > 4 else _encode(positions)
            with self.subTest(positions=positions):
                self.assertSelection(
                    turn_positions.select_positions(events, packed, result),
                    _legacy_positions(events, packed, result))

    def test_many_compress_calls_are_preserved(self):
        cases = (
            (1024, 1024, list(range(1024)), 0),
            (1024, 1024, list(range(512)), 1),
            (1024, 1024, list(range(5)), 1),
            (1023, 1023, list(range(1023)), 1),
            (8193, 8193, list(range(8193)), 1),
            (1024, 1023, list(range(1024)), 1),
        )
        for length, event_count, positions, calls in cases:
            events = [object() for _ in range(event_count)]
            packed = _tags(length, positions)
            expected = _legacy_positions(events, packed, _MANY)
            compress = itertools.compress
            with self.subTest(length=length, event_count=event_count,
                              count=len(positions)):
                with mock.patch.object(turn_positions.itertools, 'compress',
                                       wraps=compress) as patched:
                    actual = turn_positions.select_positions(events, packed, _MANY)
                    self.assertEqual(patched.call_count, calls)
                self.assertSelection(actual, expected)

    def test_exact_result_type_is_required(self):
        class IntResult(int):
            pass

        events = [object() for _ in range(1024)]
        for positions in ([], list(range(5))):
            for result in (False, True, 0.0, None, '0', IntResult(0)):
                with self.subTest(positions=positions, result=result):
                    self.assertIsNone(turn_positions.select_positions(
                        events, _tags(1024, positions), result))

    def test_fallback_types_and_lengths_match_legacy(self):
        class EventList(list):
            pass

        class PackedBytes(bytes):
            def count(self, value, *args):
                counts.append(value)
                return super().count(value, *args)

        counts = []
        events = [object() for _ in range(1024)]
        packed = _tags(1024, [0, 20])
        cases = (
            (tuple(events), packed), (EventList(events), packed),
            (events, PackedBytes(packed)), (events, bytearray(packed)),
            (events[:-1], packed), (events + [object()], packed),
        )
        for source, tags in cases:
            with self.subTest(events_type=type(source), tags_type=type(tags),
                              length=len(source)):
                self.assertSelection(
                    turn_positions.select_positions(source, tags, _encode([0, 20])),
                    _legacy_positions(source, tags, _encode([0, 20])))
        self.assertEqual(counts, [1, 1])

    def test_differential_lengths_counts_and_results(self):
        for length in (0, 1, 1023, 1024, 8192, 8193):
            events = [object() for _ in range(length)]
            for count in range(min(5, length) + 1):
                positions = [(slot + 1) * length // (count + 1)
                             for slot in range(count)]
                packed = _tags(length, positions)
                valid = _MANY if count > 4 else _encode(positions)
                for result in (valid, 0, valid + 1, _MANY, _MANY + 1, -1):
                    with self.subTest(length=length, count=count, result=result):
                        self.assertSelection(
                            turn_positions.select_positions(events, packed, result),
                            _legacy_positions(events, packed, result))
