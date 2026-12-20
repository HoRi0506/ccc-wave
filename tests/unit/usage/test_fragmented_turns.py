"""Contiguous MANY selection and fallback regressions (Python 3.9)."""

import unittest
from unittest import mock

import turn_bulk

MANY = 1 << 56


def tags(size, ones=(), invalid=()):
    data = bytearray(size)
    for index in ones:
        data[index] = 1
    for index, value in invalid:
        data[index] = value
    return bytes(data)


def events_of(size):
    return [{'index': index} for index in range(size)]


class FragmentedTurnsTests(unittest.TestCase):
    def assert_fallback(self, events, packed, result):
        fallback = mock.Mock(return_value=mock.sentinel.fallback)
        actual = turn_bulk.select_positions(events, packed, result, fallback)
        self.assertIs(actual, mock.sentinel.fallback)
        fallback.assert_called_once()
        args = fallback.call_args.args
        self.assertEqual(len(args), 3)
        self.assertIs(args[0], events)
        self.assertIs(args[1], packed)
        self.assertIs(args[2], result)
        self.assertEqual(fallback.call_args.kwargs, {})

    def test_contiguous_runs_slice_events_without_fallback(self):
        for size, start, end in ((1024, 0, 5), (1024, 1019, 1024),
                                 (4096, 100, 2000), (8192, 0, 8192)):
            with self.subTest(size=size, start=start, end=end):
                events = events_of(size)
                snapshot = list(events)
                packed = tags(size, range(start, end))
                fallback = mock.Mock(side_effect=AssertionError('fallback'))
                actual = turn_bulk.select_positions(events, packed, MANY, fallback)
                fallback.assert_not_called()
                self.assertIs(type(actual), list)
                self.assertIsNot(actual, events)
                self.assertEqual(len(actual), end - start)
                self.assertTrue(all(a is b for a, b in zip(actual, events[start:end])))
                self.assertEqual(len(events), len(snapshot))
                self.assertTrue(all(a is b for a, b in zip(events, snapshot)))

    def test_dispersed_runs_fall_back_once(self):
        cases = ((1024, (10, 11, 12, 13, 15)), (1024, (0, 1023)),
                 (2048, (100, 101, 102, 103, 104, 106)),
                 (8192, tuple(range(5)) + (8191,)))
        for size, ones in cases:
            with self.subTest(size=size, ones=ones):
                self.assert_fallback(events_of(size), tags(size, ones), MANY)

    def test_invalid_bytes_inside_and_outside_run_fall_back(self):
        for value in (2, 3, 127, 255):
            for index in (10, 15, 19, 0, 9, 20, 1023):
                with self.subTest(value=value, index=index):
                    packed = tags(1024, range(10, 20), ((index, value),))
                    self.assert_fallback(events_of(1024), packed, MANY)

    def test_short_empty_sizes_and_length_mismatch_fall_back(self):
        self.assert_fallback(events_of(1024), tags(1024, range(10, 14)), MANY)
        self.assert_fallback(events_of(1024), tags(1024), MANY)
        for size in (1023, 8193):
            with self.subTest(size=size):
                self.assert_fallback(events_of(size), tags(size, range(10, 20)), MANY)
        self.assert_fallback(events_of(1023), tags(1024, range(10, 20)), MANY)
        self.assert_fallback(events_of(1025), tags(1024, range(10, 20)), MANY)

    def test_forged_arguments_fall_back_with_identity(self):
        class IntSubclass(int):
            pass

        class ListSubclass(list):
            pass

        class BytesSubclass(bytes):
            pass

        packed = tags(1024, range(10, 20))
        for result in (MANY - 1, 0, -1, True, float(MANY), IntSubclass(MANY),
                       str(MANY), None):
            with self.subTest(result=result):
                self.assert_fallback(events_of(1024), packed, result)
        for events in (tuple(events_of(1024)), ListSubclass(events_of(1024)), None):
            with self.subTest(events=type(events)):
                self.assert_fallback(events, packed, MANY)
        for forged in (bytearray(packed), BytesSubclass(packed), memoryview(packed)):
            with self.subTest(packed=type(forged)):
                self.assert_fallback(events_of(1024), forged, MANY)

    def test_each_call_reads_current_arguments(self):
        events = events_of(1024)
        fallback = mock.Mock(return_value=mock.sentinel.fallback)
        first = turn_bulk.select_positions(events, tags(1024, range(5, 10)), MANY, fallback)
        self.assertTrue(all(a is b for a, b in zip(first, events[5:10])))
        fallback.assert_not_called()
        dispersed = tags(1024, (5, 6, 7, 8, 10))
        actual = turn_bulk.select_positions(events, dispersed, MANY, fallback)
        self.assertIs(actual, mock.sentinel.fallback)
        fallback.assert_called_once_with(events, dispersed, MANY)

    def test_fallback_errors_propagate(self):
        error = RuntimeError('fallback failed')
        fallback = mock.Mock(side_effect=error)
        with self.assertRaises(RuntimeError) as caught:
            turn_bulk.select_positions(events_of(1024), tags(1024, (1, 3, 5, 7, 9)),
                                       MANY, fallback)
        self.assertIs(caught.exception, error)
        fallback.assert_called_once()


if __name__ == '__main__':
    unittest.main()
