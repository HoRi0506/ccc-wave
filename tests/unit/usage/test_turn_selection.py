import ctypes
import importlib.util
from pathlib import Path
import sys
import types
import unittest


def _load_summary(native):
    directory = Path(__file__).resolve().parents[3] / 'wave' / 'usage'
    previous_path = sys.path[:]
    previous_modules = sys.modules.copy()
    try:
        sys.path.insert(0, str(directory))
        for name in ('event_summary', 'native_metrics', 'reply_patterns', 'reply_body'):
            sys.modules.pop(name, None)
        sys.modules['native_metrics'] = native
        spec = importlib.util.spec_from_file_location(
            'event_summary', directory / 'event_summary.py')
        if spec is None or spec.loader is None:
            raise RuntimeError('Cannot load event_summary source')
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = previous_path
        for name in tuple(sys.modules):
            if name not in previous_modules:
                del sys.modules[name]
        sys.modules.update(previous_modules)


class _Export:
    def __init__(self, result):
        self.argtypes = [ctypes.c_char_p, ctypes.c_int64]
        self.restype = ctypes.c_int64
        self.result = result
        self.calls = []

    def __call__(self, packed, size):
        self.calls.append((packed, size))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class _Native(types.ModuleType):
    def __init__(self):
        super().__init__('native_metrics')
        self._ctypes = ctypes
        self.functions = {}
        self.error = None
        self.calls = 0
        self.order = []

    def _load(self):
        self.calls += 1
        self.order.append('load')
        if self.error is not None:
            raise self.error
        return self.functions


class TestTurnSelection(unittest.TestCase):
    def setUp(self):
        self.native = _Native()
        self.summary = _load_summary(self.native)
        self.completed = {'type': 'turn.completed'}
        self.other = {'type': 'turn.started'}

    def export(self, result):
        function = _Export(result)
        self.native.functions = {'ccc_turn_index': function}
        return function

    def assert_identity(self, selected, expected):
        self.assertEqual(len(selected), len(expected))
        for actual, wanted in zip(selected, expected):
            self.assertIs(actual, wanted)

    def assert_fallback(self, events):
        expected = [event for event in events
                    if event.get('type') == 'turn.completed']
        self.assertIsNone(self.summary._native_turns(events))
        self.assert_identity(self.summary.select_turns(events), expected)

    def test_checked_results_preserve_order_duplicates_and_identity(self):
        first, other = self.completed, self.other
        distinct = {'type': 'turn.completed'}
        for events, result, expected in (
            ([other], 0, []),
            ([first], 1, [first]),
            ([first, other], 1, [first]),
            ([other, first], 2, [first]),
            ([first, other, first], 0, [first, first]),
            ([first, distinct], 0, [first, distinct]),
        ):
            with self.subTest(events=events, result=result):
                function = self.export(result)
                self.assert_identity(self.summary._native_turns(events), expected)
                self.assert_identity(self.summary.select_turns(events), expected)
                packed = bytes(event is not other for event in events)
                self.assertEqual(function.calls, [(packed, len(events))] * 2)

    def test_negative_out_of_range_and_non_int_results_fall_back(self):
        for events in ([self.other], [self.completed],
                       [self.other, self.completed], [self.completed] * 2):
            for result in (-2, -1, len(events) + 1, True, False, 1.0, None, '1'):
                with self.subTest(size=len(events), result=result):
                    self.export(result)
                    self.assert_fallback(events)

    def test_zero_for_single_and_inconsistent_positive_results_fall_back(self):
        for events, result in (
            ([self.completed], 0),
            ([self.other, self.completed], 0),
            ([self.other], 1),
            ([self.other, self.completed], 1),
            ([self.completed, self.other], 2),
            ([self.completed] * 2, 1),
            ([self.completed] * 2, 2),
        ):
            with self.subTest(events=events, result=result):
                self.export(result)
                self.assert_fallback(events)

    def test_empty_maximum_and_oversized_inputs(self):
        self.export(0)
        self.assert_fallback([])
        self.assertEqual(self.native.calls, 0)
        events = [self.other] * 8191 + [self.completed]
        self.export(8192)
        self.assert_identity(self.summary._native_turns(events), [self.completed])
        events[0] = self.completed
        self.export(0)
        self.assert_identity(self.summary._native_turns(events), [self.completed] * 2)
        calls = self.native.calls
        self.assert_fallback(events + [self.completed])
        self.assertEqual(self.native.calls, calls)

    def test_exact_container_guards_precede_loading_and_iterables_survive(self):
        class DictSubclass(dict):
            pass

        class ListSubclass(list):
            pass

        self.export(1)
        for events in ([self.completed, DictSubclass(self.completed)],
                       ListSubclass([self.completed]), (self.completed,)):
            self.assert_fallback(events)
        self.assertIsNone(self.summary._native_turns([self.completed, None]))
        generator = (event for event in [self.other, self.completed])
        self.assertIsNone(self.summary._native_turns(generator))
        self.assert_identity(self.summary.select_turns(generator), [self.completed])
        self.assertEqual(self.native.calls, 0)

    def test_loading_precedes_one_type_comparison_per_event(self):
        order = self.native.order

        class Kind:
            def __eq__(self, other):
                order.append('compare')
                return other == 'turn.completed'

        events = [{'type': Kind()}, {'type': Kind()}]
        self.export(0)
        self.assert_identity(self.summary._native_turns(events), events)
        self.assertEqual(order, ['load', 'compare', 'compare'])

    def test_untrusted_signatures_are_not_called(self):
        for attribute, value in (
            ('argtypes', None),
            ('argtypes', [ctypes.c_void_p, ctypes.c_int64]),
            ('argtypes', [ctypes.c_char_p]),
            ('restype', ctypes.c_int32),
        ):
            with self.subTest(attribute=attribute, value=value):
                function = self.export(1)
                setattr(function, attribute, value)
                self.assert_fallback([self.completed])
                self.assertEqual(function.calls, [])
        function = self.export(1)
        function.argtypes = tuple(function.argtypes)
        self.assert_identity(self.summary._native_turns([self.completed]),
                             [self.completed])

    def test_optional_native_failures_preserve_fallback(self):
        for result in (RuntimeError('native failure'), TypeError('ABI failure')):
            self.export(result)
            self.assert_fallback([self.other, self.completed, self.completed])
        self.native.error = RuntimeError('load failure')
        self.assert_fallback([self.completed])
        self.native.error = None
        for functions in (None, {}):
            self.native.functions = functions
            self.assert_fallback([self.completed])
        self.export(1)
        self.native._ctypes = None
        self.assert_fallback([self.completed])
        self.summary._native_metrics = None
        self.assert_fallback([self.completed])

    def test_flat_import_restores_path_and_modules(self):
        previous_path = sys.path[:]
        previous_modules = sys.modules.copy()
        summary = _load_summary(_Native())
        self.assertFalse(summary.__package__)
        self.assertEqual(sys.path, previous_path)
        self.assertEqual(sys.modules, previous_modules)


if __name__ == '__main__':
    unittest.main()
