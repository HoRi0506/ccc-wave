import itertools
import unittest
from unittest import mock

import turn_positions


class ListSubclass(list):
    pass


class BytesSubclass(bytes):
    pass


class IntSubclass(int):
    pass


class TurnBulkTests(unittest.TestCase):
    def events(self, length):
        pool = [object() for _ in range(7)]
        return [pool[index % len(pool)] for index in range(length)]

    def tags(self, length, count):
        return bytes(
            (index + 1) * count // length > index * count // length
            for index in range(length)
        )

    def assert_selection(self, events, packed, result):
        expected = [event for event, tag in zip(events, packed) if tag]
        selected = turn_positions.select_positions(events, packed, result)
        self.assertIs(type(selected), list)
        self.assertIsNot(selected, events)
        self.assertEqual(len(selected), len(expected))
        for actual, wanted in zip(selected, expected):
            self.assertIs(actual, wanted)

    def test_many_size_density_and_full_boundaries(self):
        for length in (5, 1023, 1024, 1025, 8192, 8193):
            counts = {
                5, length // 2 - 1, length // 2,
                (length + 1) // 2, length - 1, length,
            }
            for count in sorted(counts):
                if not 4 < count <= length:
                    continue
                with self.subTest(length=length, count=count):
                    events = self.events(length)
                    packed = self.tags(length, count)
                    eligible = 1024 <= length <= 8192
                    full_copy = eligible and count == length
                    counted_path = eligible and count < length and count * 2 >= length
                    with mock.patch.object(
                        turn_positions, '_CountedSelection',
                        wraps=turn_positions._CountedSelection,
                    ) as counted:
                        with mock.patch.object(
                            turn_positions.itertools, 'compress',
                            wraps=itertools.compress,
                        ) as compress:
                            self.assert_selection(events, packed, turn_positions._MANY)
                        self.assertEqual(compress.call_count, 0 if full_copy else 1)
                    if counted_path:
                        counted.assert_called_once_with(events, packed, count)
                    else:
                        counted.assert_not_called()

    def test_counted_iterable_protocol(self):
        events = self.events(1024)
        packed = self.tags(1024, 512)
        selection = turn_positions._CountedSelection(events, packed, 512)
        self.assertFalse(hasattr(selection, '__dict__'))
        self.assertEqual(len(selection), 512)
        iterator = iter(selection)
        self.assertIsInstance(iterator, itertools.compress)
        expected = [event for event, tag in zip(events, packed) if tag]
        for collected in (list(iterator), list(selection), list(selection)):
            self.assertEqual(len(collected), 512)
            for actual, wanted in zip(collected, expected):
                self.assertIs(actual, wanted)

    def test_ineligible_types_and_lengths_keep_compress(self):
        for count in (512, 1024):
            events = self.events(1024)
            packed = self.tags(1024, count)
            cases = (
                ('tuple', tuple(events), packed),
                ('list subclass', ListSubclass(events), packed),
                ('bytes subclass', events, BytesSubclass(packed)),
                ('bytearray', events, bytearray(packed)),
                ('list tags', events, list(packed)),
                ('short events', events[:-1], packed),
                ('long events', events + [object()], packed),
            )
            for name, supplied_events, supplied_tags in cases:
                with self.subTest(case=name, count=count):
                    with mock.patch.object(turn_positions, '_CountedSelection') as counted:
                        with mock.patch.object(
                            turn_positions.itertools, 'compress',
                            wraps=itertools.compress,
                        ) as compress:
                            self.assert_selection(
                                supplied_events, supplied_tags, turn_positions._MANY,
                            )
                        compress.assert_called_once_with(supplied_events, supplied_tags)
                    counted.assert_not_called()

    def test_invalid_tags_keep_compress_and_reject_native_error(self):
        events = self.events(1024)
        for count in (5, 512, 1023):
            for invalid in (2, 3, 128, 255):
                packed = b'\x01' * count + b'\x00' * (1023 - count) + bytes([invalid])
                with self.subTest(count=count, invalid=invalid):
                    with mock.patch.object(turn_positions, '_CountedSelection') as counted:
                        with mock.patch.object(
                            turn_positions.itertools, 'compress',
                            wraps=itertools.compress,
                        ) as compress:
                            self.assert_selection(events, packed, turn_positions._MANY)
                        compress.assert_called_once_with(events, packed)
                    counted.assert_not_called()
                    self.assertIsNone(turn_positions.select_positions(events, packed, -1))

    def test_only_exact_integer_sentinel_is_accepted(self):
        invalid_results = (
            -1, 0, 1, turn_positions._MANY - 1,
            turn_positions._MANY + 1, 1 << 57,
            True, False, float(turn_positions._MANY),
            IntSubclass(turn_positions._MANY), None,
        )
        for length, count in ((5, 5), (1024, 512), (1024, 1024)):
            events = self.events(length)
            packed = self.tags(length, count)
            for result in invalid_results:
                with self.subTest(length=length, count=count, result=repr(result)):
                    with mock.patch.object(turn_positions, '_CountedSelection') as counted:
                        with mock.patch.object(turn_positions.itertools, 'compress') as compress:
                            self.assertIsNone(
                                turn_positions.select_positions(events, packed, result),
                            )
                        compress.assert_not_called()
                    counted.assert_not_called()

    def test_zero_through_four_positions_remain_checked(self):
        for length in (0, 4, 5, 1024, 8192):
            events = self.events(length)
            for count in range(min(4, length) + 1):
                packed = self.tags(length, count)
                positions = [index + 1 for index, tag in enumerate(packed) if tag]
                result = sum(position << (slot * 14) for slot, position in enumerate(positions))
                with self.subTest(length=length, count=count):
                    with mock.patch.object(turn_positions, '_CountedSelection') as counted:
                        self.assert_selection(events, packed, result)
                    counted.assert_not_called()
                    for invalid in (-1, turn_positions._MANY, result | (1 << (count * 14))):
                        self.assertIsNone(turn_positions.select_positions(events, packed, invalid))
                    if count:
                        self.assertIsNone(turn_positions.select_positions(events, packed, result ^ 1))

    def test_small_results_reject_wrong_slot_order_and_integer_subclasses(self):
        events = self.events(5)
        packed = b'\x01\x00\x01\x01\x01'
        valid = 1 | (3 << 14) | (4 << 28) | (5 << 42)
        for invalid in (3 | (1 << 14) | (4 << 28) | (5 << 42), IntSubclass(valid), True):
            self.assertIsNone(turn_positions.select_positions(events, packed, invalid))

    def test_select_index_behavior_is_preserved(self):
        events = self.events(5)
        self.assertEqual(turn_positions.select_index(events, b'\x00' * 5, 0), [])
        single = b'\x00\x01\x00\x00\x00'
        selected = turn_positions.select_index(events, single, 2)
        self.assertIs(type(selected), list)
        self.assertIs(selected[0], events[1])
        for invalid in (0, 1, 6, -1, True, IntSubclass(2)):
            self.assertIsNone(turn_positions.select_index(events, single, invalid))
        packed = b'\x01\x00\x01\x00\x01'
        selected = turn_positions.select_index(events, packed, 0)
        self.assertIsNot(selected, events)
        self.assertEqual(len(selected), 3)
        for actual, index in zip(selected, (0, 2, 4)):
            self.assertIs(actual, events[index])
        for invalid in (1, 3, turn_positions._MANY):
            self.assertIsNone(turn_positions.select_index(events, packed, invalid))


if __name__ == '__main__':
    unittest.main()
