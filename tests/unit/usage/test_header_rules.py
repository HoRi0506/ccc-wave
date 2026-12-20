"""Generated `_stable_header` matches the original fixed-index all() scan."""

import importlib.util
import itertools
import unittest
from pathlib import Path

_USAGE = Path(__file__).resolve().parents[3] / 'wave' / 'usage'


def _load():
    spec = importlib.util.spec_from_file_location(
        '_header_rules_reply_patterns', _USAGE / 'reply_patterns.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MODULE = _load()
_stable_header = _MODULE._stable_header


def _reference(events):
    return all(type(events[i]) is dict and type(events[i].get('type')) is str
               for i in (0, 1, -1))


class _Str(str):
    pass


class _Dict(dict):
    def get(self, *args):
        raise AssertionError('subclass get must not run')


class _Events(list):
    def __init__(self, items):
        super().__init__(items)
        self.calls = []

    def __getitem__(self, index):
        self.calls.append(index)
        return super().__getitem__(index)


def _outcome(function, events):
    recorder = _Events(events)
    try:
        result = function(recorder)
    except Exception as error:
        result = type(error)
    return result, recorder.calls


_GOOD = {'type': 'item.completed'}
_BAD = ({'type': _Str('x')}, _Dict(type='x'), {'type': None}, {'type': 1},
        {'type': b'x'}, {}, None, 'type', ['type'], ('type',))


class StableHeaderTest(unittest.TestCase):
    def test_normal_failed_and_unknown_strings_are_stable(self):
        filler = [dict(_GOOD) for _ in range(61)]
        for first, second, last in (
            ('thread.started', 'turn.started', 'turn.completed'),
            ('thread.started', 'turn.started', 'turn.failed'),
            ('unknown', 'other', 'mystery'),
            ('', '', ''),
        ):
            events = [{'type': first}, {'type': second}, *filler, {'type': last}]
            self.assertIs(_stable_header(events), True)
            self.assertIs(_reference(events), True)

    def test_subtypes_and_non_strings_fail_at_each_position(self):
        for bad in _BAD:
            for position in range(3):
                events = [dict(_GOOD) for _ in range(3)]
                events[position] = bad
                self.assertIs(_stable_header(events), False)
                self.assertIs(_reference(events), False)

    def test_short_circuit_order(self):
        good = [dict(_GOOD) for _ in range(3)]
        self.assertEqual(_outcome(_stable_header, good), (True, [0, 0, 1, 1, -1, -1]))
        for position, bad, calls in (
            (0, None, [0]),
            (0, {'type': None}, [0, 0]),
            (0, _Dict(type='x'), [0]),
            (1, None, [0, 0, 1]),
            (1, {}, [0, 0, 1, 1]),
            (2, None, [0, 0, 1, 1, -1]),
            (2, {'type': _Str('x')}, [0, 0, 1, 1, -1, -1]),
        ):
            events = [dict(_GOOD) for _ in range(3)]
            events[position] = bad
            self.assertEqual(_outcome(_stable_header, events), (False, calls))

    def test_equivalent_to_all_scan(self):
        candidates = (_GOOD, *_BAD)
        for size in range(0, 4):
            for events in itertools.product(candidates, repeat=size):
                events = list(events)
                self.assertEqual(_outcome(_stable_header, events),
                                 _outcome(_reference, events))

    def test_section_placement(self):
        text = (_USAGE / 'reply_patterns.py').read_text(encoding='utf-8')
        self.assertEqual(text.count('# BEGIN HEADER RULES'), 1)
        self.assertEqual(text.count('# END HEADER RULES'), 1)
        self.assertTrue(text.endswith('# END HEADER RULES\n'))
        self.assertLess(text.index('# END GENERATED'), text.index('# BEGIN HEADER RULES'))
        self.assertEqual(len(_MODULE._PATTERNS), 65)


if __name__ == '__main__':
    unittest.main()
