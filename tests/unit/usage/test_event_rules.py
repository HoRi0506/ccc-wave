"""Differential tests for the generated _interior_tag event rules."""

import importlib
import itertools
import sys
import unittest
from pathlib import Path

_USAGE = Path(__file__).resolve().parents[3] / 'wave' / 'usage'
_NAMES = ('native_metrics', 'reply_patterns', 'event_summary', 'reply_body')
_BEGIN = '# BEGIN EVENT RULES'
_END = '# END EVENT RULES'


def _flat_import():
    saved_path = list(sys.path)
    saved = {name: sys.modules.get(name) for name in _NAMES}
    try:
        sys.path.insert(0, str(_USAGE))
        for name in _NAMES:
            sys.modules.pop(name, None)
        return (importlib.import_module('event_summary'),
                importlib.import_module('reply_body'))
    finally:
        sys.path[:] = saved_path
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class _Boom:
    """Unhashable value whose comparisons raise."""

    __hash__ = None

    def __eq__(self, other):
        raise RuntimeError('compare')

    __ne__ = __eq__

    def __repr__(self):
        return '_Boom()'


class _Dict(dict):
    """dict subclass whose lookups must never run."""

    def get(self, *args):
        raise AssertionError('dict subclass get called')

    def __contains__(self, key):
        raise AssertionError('dict subclass contains called')


_MISSING = object()
_KINDS = (
    _MISSING, 'item.started', 'item.updated', 'item.completed',
    'turn.completed', 'thread.started', '', None, 1, ['item.completed'],
    {'type': 'item.completed'}, _Boom(),
)
_ITEM_TYPES = (
    _MISSING, 'reasoning', 'agent_message', 'other', None, 1,
    ['reasoning'], _Boom(),
)
_TEXTS = (_MISSING, 'hi', '', None, ['x'])
_NON_DICTS = (
    None, 0, 'item.completed', b'', [], (), object(),
    [('type', 'item.completed')],
    _Dict(type='item.completed', item={'type': 'agent_message', 'text': 'x'}),
    _Dict(type='item.started', item={'type': 'reasoning'}),
)


def _items():
    yield _MISSING
    yield from (None, 'reasoning', [], 1, _Boom())
    for item_type, text in itertools.product(_ITEM_TYPES, _TEXTS):
        item = {}
        if item_type is not _MISSING:
            item['type'] = item_type
        if text is not _MISSING:
            item['text'] = text
        yield item
        yield _Dict(item)


def _event(kind, item):
    event = {'id': 'e'}
    if kind is not _MISSING:
        event['type'] = kind
    if item is not _MISSING:
        event['item'] = item
    return event


def _outcome(function, event):
    try:
        return ('value', function(event))
    except Exception as error:  # compared, never discarded
        return ('error', type(error))


class InteriorTagTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary, cls.body = _flat_import()

    def _legacy(self, event):
        return self.summary._reply_tag(event, 2, 4)

    def _same(self, event):
        expected = _outcome(self._legacy, event)
        actual = _outcome(self.body._interior_tag, event)
        with self.subTest(event=repr(event)):
            self.assertEqual(actual, expected)
            if actual[0] == 'value':
                self.assertIn(actual[1], (0, 5, 6, 7))
        return actual

    def test_non_dicts_and_subclasses(self):
        for event in _NON_DICTS:
            self.assertEqual(self._same(event), ('value', 0))

    def test_all_combinations_match_reply_tag(self):
        outcomes = set()
        for kind, item in itertools.product(_KINDS, list(_items())):
            outcomes.add(self._same(_event(kind, item)))
        self.assertEqual(
            outcomes,
            {('value', 5), ('value', 6), ('value', 7),
             ('error', RuntimeError)})

    def test_expected_tags(self):
        tag = self.body._interior_tag
        for kind in ('item.started', 'item.updated', 'item.completed'):
            self.assertEqual(tag(_event(kind, {'type': 'reasoning'})), 5)
        message = {'type': 'agent_message', 'text': None}
        self.assertEqual(tag(_event('item.completed', message)), 6)
        self.assertEqual(tag(_event('item.updated', message)), 7)
        self.assertEqual(
            tag(_event('item.completed', {'type': 'agent_message'})), 7)
        self.assertEqual(tag(_event('turn.completed', {'type': 'reasoning'})), 7)
        self.assertEqual(tag({}), 7)
        with self.assertRaises(RuntimeError):
            tag(_event(_Boom(), {'type': 'reasoning'}))

    def test_markers_appear_once(self):
        lines = (_USAGE / 'reply_body.py').read_text('utf-8').splitlines()
        begins = [i for i, line in enumerate(lines)
                  if line.lstrip().startswith(_BEGIN)]
        ends = [i for i, line in enumerate(lines)
                if line.lstrip().startswith(_END)]
        self.assertEqual(len(begins), 1)
        self.assertEqual(len(ends), 1)
        self.assertLess(begins[0], ends[0])
        self.assertIn('def _interior_tag(event):',
                      lines[begins[0]:ends[0]])


if __name__ == '__main__':
    unittest.main()
