"""Equivalence checks for the generated completed-turn tag rules."""

import ast
import importlib.util
import sys
import unittest
from pathlib import Path

USAGE = Path(__file__).resolve().parents[3] / 'wave' / 'usage'
PATTERNS = USAGE / 'reply_patterns.py'
MODULE = '_test_turn_rules_reply_patterns'
SIZES = (0, 1, 16, 17, 8192, 8193, 65536)


def _load_patterns():
    spec = importlib.util.spec_from_file_location(MODULE, PATTERNS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def legacy_dicts(events):
    return all(type(event) is dict for event in events)


def legacy_tags(events):
    return bytes(1 if event.get('type') == 'turn.completed' else 0
                 for event in events)


def outcome(function, events):
    try:
        return 'ok', function(events)
    except Exception as error:
        return 'error', type(error), error.args


def sized(size):
    kinds = ('turn.completed', 'turn.started', None, 7)
    return [{'type': kinds[i % 4]} if i % 6 else {} for i in range(size)]


class Pulls:
    def __init__(self, items):
        self.items, self.pulled = items, 0

    def __iter__(self):
        for item in self.items:
            self.pulled += 1
            yield item


class Truth:
    def __init__(self, log, name, value, error=None):
        self.log, self.name, self.value, self.error = log, name, value, error

    def __bool__(self):
        self.log.append(('bool', self.name))
        if self.error is not None:
            raise self.error
        return self.value


class Probe:
    __hash__ = None

    def __init__(self, log, name, result, error=None, effect=None):
        self.log, self.name, self.result = log, name, result
        self.error, self.effect = error, effect

    def __eq__(self, other):
        self.log.append(('eq', self.name, other))
        if self.effect is not None:
            self.effect()
        if self.error is not None:
            raise self.error
        return self.result


class Tagged(dict):
    def get(self, key, default=None):
        self.log.append(('get', key))
        return dict.get(self, key, default)


class TurnRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        before = set(sys.modules)
        cls.patterns = _load_patterns()
        cls.added = set(sys.modules) - before

    def assert_same(self, build):
        """Run both implementations on fresh inputs; compare outcomes and logs."""
        results = []
        for dicts, tags in ((legacy_dicts, legacy_tags),
                            (self.patterns._turn_dicts, self.patterns._turn_tags)):
            log = []
            events = build(log)
            results.append((outcome(dicts, events), outcome(tags, events),
                            log, len(events)))
        self.assertEqual(results[0], results[1])
        return results[1]

    def test_sizes_match_legacy(self):
        for size in SIZES:
            with self.subTest(size=size):
                dicts, tags, _, length = self.assert_same(lambda log, n=size: sized(n))
                self.assertEqual(dicts, ('ok', True))
                self.assertEqual(length, size)
                expected = bytes(1 if i % 6 and i % 4 == 0 else 0 for i in range(size))
                self.assertEqual(tags, ('ok', expected))
                self.assertIs(type(tags[1]), bytes)
                if size:
                    broken = self.assert_same(lambda log, n=size: sized(n)[:-1] + [None])
                    self.assertEqual(broken[0], ('ok', False))

    def test_dict_subclass(self):
        def build(log):
            first = Tagged(type='turn.completed')
            second = Tagged(type='other')
            first.log = second.log = log
            return [{'type': 'turn.completed'}, first, second]
        dicts, tags, log, _ = self.assert_same(build)
        self.assertEqual(dicts, ('ok', False))
        self.assertEqual(tags, ('ok', b'\x01\x01\x00'))
        self.assertEqual(log, [('get', 'type'), ('get', 'type')])
        self.assertFalse(self.patterns._turn_dicts([Tagged()]))

    def test_short_circuit_order_and_duplicates(self):
        items = [{}, [], {}, object()]
        pulls = []
        for function in (legacy_dicts, self.patterns._turn_dicts):
            source = Pulls(items)
            self.assertFalse(function(source))
            pulls.append(source.pulled)
        self.assertEqual(pulls, [2, 2])
        self.assertTrue(self.patterns._turn_dicts([]))
        self.assertEqual(self.patterns._turn_tags([]), b'')
        shared = {'type': 'turn.completed'}
        events = [shared, {}, shared, {'type': 'turn.started'}, shared]
        snapshot = list(events)
        self.assertTrue(self.patterns._turn_dicts(events))
        self.assertEqual(self.patterns._turn_tags(events), b'\x01\x00\x01\x00\x01')
        self.assertEqual(self.patterns._turn_tags(events), legacy_tags(events))
        self.assertTrue(all(a is b for a, b in zip(events, snapshot)))
        self.assertEqual(len(events), len(snapshot))
        self.assertEqual(shared, {'type': 'turn.completed'})
        source = Pulls(events)
        self.assertEqual(self.patterns._turn_tags(source), b'\x01\x00\x01\x00\x01')
        self.assertEqual(source.pulled, 5)

    def test_comparison_side_effects(self):
        def build(log):
            return [
                {'type': Probe(log, 'a', Truth(log, 'ta', True))},
                {'type': Probe(log, 'b', Truth(log, 'tb', False))},
                {'type': Probe(log, 'c', NotImplemented)},
                {'type': 'turn.completed'},
                {},
            ]
        dicts, tags, log, _ = self.assert_same(build)
        self.assertEqual(dicts, ('ok', True))
        self.assertEqual(tags, ('ok', b'\x01\x00\x00\x01\x00'))
        self.assertEqual(log, [
            ('eq', 'a', 'turn.completed'), ('bool', 'ta'),
            ('eq', 'b', 'turn.completed'), ('bool', 'tb'),
            ('eq', 'c', 'turn.completed'),
        ])

    def test_comparison_errors(self):
        def eq_error(log):
            return [{'type': 'turn.completed'},
                    {'type': Probe(log, 'a', False, ValueError('eq'))},
                    {'type': Probe(log, 'b', True)}]
        _, tags, log, _ = self.assert_same(eq_error)
        self.assertEqual(tags, ('error', ValueError, ('eq',)))
        self.assertEqual(log, [('eq', 'a', 'turn.completed')])

        def bool_error(log):
            return [{'type': Probe(log, 'a', Truth(log, 't', True, KeyError('bool')))}]
        _, tags, log, _ = self.assert_same(bool_error)
        self.assertEqual(tags, ('error', KeyError, ('bool',)))
        self.assertEqual(log, [('eq', 'a', 'turn.completed'), ('bool', 't')])

        def non_dict(log):
            return [{}, None]
        dicts, tags, _, _ = self.assert_same(non_dict)
        self.assertEqual(dicts, ('ok', False))
        self.assertEqual(tags[:2], ('error', AttributeError))

    def test_length_change_during_tagging(self):
        def build(log):
            events = [{}, {}]
            events[0]['type'] = Probe(log, 'g', False, effect=lambda: events.append(
                {'type': 'turn.completed'}))
            return events
        dicts, tags, log, length = self.assert_same(build)
        self.assertEqual(dicts, ('ok', True))
        self.assertEqual(tags, ('ok', b'\x00\x00\x01'))
        self.assertEqual(log, [('eq', 'g', 'turn.completed')])
        self.assertEqual(length, 3)

    def test_section_placement_and_isolated_load(self):
        self.assertEqual(self.added, set())
        self.assertNotIn(MODULE, sys.modules)
        lines = PATTERNS.read_text(encoding='utf-8').splitlines()
        marks = [[i for i, line in enumerate(lines) if line.startswith(prefix)]
                 for prefix in ('# BEGIN TURN RULES', '# END TURN RULES',
                                '# BEGIN HEADER RULES')]
        self.assertEqual([len(found) for found in marks], [1, 1, 1])
        self.assertLess(marks[0][0], marks[1][0])
        self.assertLess(marks[1][0], marks[2][0])
        section = lines[marks[0][0] + 1:marks[1][0]]
        self.assertIn('def _turn_dicts(events):', section)
        self.assertIn('def _turn_tags(events):', section)

    def test_event_summary_wiring(self):
        source = (USAGE / 'event_summary.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        imports = [node for node in ast.walk(tree)
                   if isinstance(node, ast.ImportFrom) and node.module == 'reply_patterns']
        self.assertEqual(sorted(node.level for node in imports), [0, 1])
        for node in imports:
            names = {alias.name for alias in node.names}
            self.assertTrue({'_turn_dicts', '_turn_tags'} <= names)
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name == '_native_turns')
        calls = {}
        for node in ast.walk(function):
            if isinstance(node, ast.Call):
                func = node.func
                name = (func.id if isinstance(func, ast.Name)
                        else func.attr if isinstance(func, ast.Attribute) else None)
                calls.setdefault(name, []).append(node.lineno)
        for name in ('_turn_dicts', '_turn_tags', '_load', '_turn_signature', 'get'):
            self.assertEqual(len(calls.get(name, [])), 1, name)
        self.assertNotIn('all', calls)
        self.assertNotIn('bytes', calls)
        order = [calls[name][0] for name in
                 ('_turn_dicts', '_load', '_turn_signature', '_turn_tags')]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len(set(order)), 4)


if __name__ == '__main__':
    unittest.main()
