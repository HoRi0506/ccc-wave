"""Dispatch policy tests for response_decode.select_turns."""

import unittest
from unittest import mock

import response_decode


class _Spy:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def select_turns(self, events):
        self.calls.append(events)
        if self.error is not None:
            raise self.error
        return self.result


def _events(n):
    kinds = ('turn.completed', 'item.started', 'turn.started')
    return [{'type': kinds[i % 3], 'i': i} for i in range(n)]


def _legacy(events):
    return [e for e in events if e.get('type') == 'turn.completed']


class _SubList(list):
    pass


class SelectTurnsDispatchTest(unittest.TestCase):
    def _with(self, module):
        return mock.patch.object(response_decode, '_event_summary', module)

    def test_threshold_value(self):
        self.assertEqual(response_decode._SHORT_TURNS_MAX, 16)

    def test_short_exact_lists_skip_module(self):
        for n in (0, 1, 16):
            with self.subTest(n=n):
                spy = _Spy(result=object())
                events = _events(n)
                with self._with(spy):
                    got = response_decode.select_turns(events)
                self.assertEqual(spy.calls, [])
                want = _legacy(events)
                self.assertEqual(len(got), len(want))
                for a, b in zip(got, want):
                    self.assertIs(a, b)

    def test_longer_exact_lists_delegate(self):
        for n in (17, 8192):
            with self.subTest(n=n):
                sentinel = object()
                spy = _Spy(result=sentinel)
                events = _events(n)
                with self._with(spy):
                    got = response_decode.select_turns(events)
                self.assertIs(got, sentinel)
                self.assertEqual(len(spy.calls), 1)
                self.assertIs(spy.calls[0], events)

    def test_non_exact_inputs_delegate_even_when_short(self):
        for events in (_SubList(_events(2)), tuple(_events(2)), iter(_events(2))):
            with self.subTest(kind=type(events).__name__):
                sentinel = object()
                spy = _Spy(result=sentinel)
                with self._with(spy):
                    got = response_decode.select_turns(events)
                self.assertIs(got, sentinel)
                self.assertEqual(len(spy.calls), 1)
                self.assertIs(spy.calls[0], events)

    def test_delegated_errors_propagate(self):
        spy = _Spy(error=ValueError('native'))
        with self._with(spy):
            with self.assertRaises(ValueError):
                response_decode.select_turns(_events(17))

    def test_missing_module_uses_legacy(self):
        for n in (0, 1, 16, 17, 8192):
            with self.subTest(n=n):
                events = _events(n)
                with self._with(None):
                    got = response_decode.select_turns(events)
                want = _legacy(events)
                self.assertEqual(len(got), len(want))
                for a, b in zip(got, want):
                    self.assertIs(a, b)
        sub = _SubList(_events(4))
        with self._with(None):
            self.assertEqual(response_decode.select_turns(sub), _legacy(sub))

    def test_malformed_short_raises_attribute_error(self):
        spy = _Spy(result=[])
        with self._with(spy):
            with self.assertRaises(AttributeError):
                response_decode.select_turns([{'type': 'turn.completed'}, 3])
        self.assertEqual(spy.calls, [])

    def test_malformed_long_missing_module_raises(self):
        events = _events(17) + [None]
        with self._with(None):
            with self.assertRaises(AttributeError):
                response_decode.select_turns(events)

    def test_duplicates_and_order_preserved(self):
        a = {'type': 'turn.completed', 'n': 1}
        b = {'type': 'turn.completed', 'n': 2}
        events = [a, {'type': 'x'}, a, b, a]
        with self._with(_Spy(result=object())):
            got = response_decode.select_turns(events)
        self.assertEqual(len(got), 4)
        for x, y in zip(got, [a, a, b, a]):
            self.assertIs(x, y)

    def test_mutation_between_calls_not_cached(self):
        events = [{'type': 'turn.completed'}]
        with self._with(None):
            first = response_decode.select_turns(events)
            events[0]['type'] = 'turn.started'
            events.append({'type': 'turn.completed'})
            second = response_decode.select_turns(events)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertIs(second[0], events[1])
        self.assertIsNot(first, second)

    def test_growth_past_threshold_switches_to_delegation(self):
        events = _events(16)
        spy = _Spy(result=object())
        with self._with(spy):
            response_decode.select_turns(events)
            self.assertEqual(spy.calls, [])
            events.append({'type': 'turn.completed'})
            response_decode.select_turns(events)
        self.assertEqual(len(spy.calls), 1)
        self.assertIs(spy.calls[0], events)


if __name__ == '__main__':
    unittest.main()
