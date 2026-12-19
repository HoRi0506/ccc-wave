"""Behavioral checks for optional turn selection and its packaging boundary."""

import ctypes
import sys
import types
import unittest
from unittest import mock

import event_overlay
import event_summary
import native_metrics
import response_decode

_AUTO = object()
_KEY = 'payload/scripts/perf_observe.py'
SCRIPT = b"""def observe(events):
    try:
        turns = [e for e in events if e.get('type') == 'turn.completed']
    except (ValueError, TypeError, AttributeError, KeyError):
        return None
    return turns[0] if len(turns) == 1 else None
"""


class Function:
    def __init__(self, result=_AUTO):
        self.result = result
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        if self.result is not _AUTO:
            return self.result
        packed = args[0]
        return packed.find(b'\x01') + 1 if packed.count(b'\x01') == 1 else 0


class BrokenFunction:
    def __setattr__(self, name, value):
        raise TypeError('broken binding')


class EventSummaryTests(unittest.TestCase):
    def setUp(self):
        self.function = Function()
        self.diagnostic = Function(AssertionError('diagnostic must not run'))
        self.functions = {}
        event_summary.bind(types.SimpleNamespace(
            ccc_turn_index=self.function, ccc_reply_diagnostic=self.diagnostic),
            self.functions, ctypes)
        metrics = types.SimpleNamespace(_ctypes=ctypes, _load=lambda: self.functions)
        patcher = mock.patch.object(event_summary, '_native_metrics', metrics)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events = [{}, {'type': 'turn.completed'}, {'type': 'other'}]

    def test_binding_signatures_and_selected_identity(self):
        self.assertEqual(self.function.argtypes, [ctypes.c_char_p, ctypes.c_int64])
        self.assertEqual(self.diagnostic.argtypes,
                         [ctypes.c_char_p, ctypes.c_int64] * 2)
        self.assertIs(self.function.restype, ctypes.c_int64)
        self.assertIs(self.diagnostic.restype, ctypes.c_int64)
        result = event_summary.select_turns(self.events)
        self.assertEqual(len(result), 1)
        self.assertIs(result[0], self.events[1])
        self.assertEqual(self.function.calls, [(b'\x00\x01\x00', 3)])
        self.assertEqual(self.diagnostic.calls, [])

    def test_independent_missing_and_broken_exports(self):
        for broken in (None, BrokenFunction()):
            for failed, healthy in (('ccc_turn_index', 'ccc_reply_diagnostic'),
                                    ('ccc_reply_diagnostic', 'ccc_turn_index')):
                with self.subTest(broken=broken, failed=failed):
                    good = Function()
                    exports = {healthy: good}
                    if broken is not None:
                        exports[failed] = broken
                    functions = {'unrelated': self.function, failed: object()}
                    event_summary.bind(types.SimpleNamespace(**exports), functions, ctypes)
                    self.assertNotIn(failed, functions)
                    self.assertIs(functions[healthy], good)
                    self.assertIs(functions['unrelated'], self.function)

    def test_native_bind_registers_event_module_once(self):
        library = types.SimpleNamespace(**{
            name: Function() for name in (*native_metrics._SCALAR_ARITY, 'ccc_sum')})
        def register(name, export, lib, functions):
            if name == 'event_summary':
                event_summary.bind(lib, functions, ctypes)
        library.ccc_turn_index = self.function
        library.ccc_reply_diagnostic = self.diagnostic
        with mock.patch.object(native_metrics, '_bind_module', side_effect=register) as binder:
            with mock.patch.object(native_metrics, '_batch_counts', None):
                functions = native_metrics._bind(library)
        calls = [call for call in binder.call_args_list if call.args[0] == 'event_summary']
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[:2], ('event_summary', 'ccc_turn_index'))
        self.assertIs(functions['ccc_turn_index'], self.function)
        self.assertIs(functions['ccc_reply_diagnostic'], self.diagnostic)

    def test_wrong_status_and_exception_fall_back(self):
        for status in (None, True, False, -1, 0, 1, 3, 4, 2.0,
                       ctypes.c_int64(2), RuntimeError('native failure')):
            with self.subTest(status=status):
                self.function.result = status
                self.assertIs(event_summary.select_turns(self.events)[0], self.events[1])
        self.assertEqual(len(self.function.calls), 11)

    def test_signature_checked_again_before_each_call(self):
        signatures = ((None, ctypes.c_int64),
                      ([ctypes.c_char_p], ctypes.c_int64),
                      ([ctypes.c_void_p, ctypes.c_int64], ctypes.c_int64),
                      ([ctypes.c_char_p, ctypes.c_uint64], ctypes.c_int64),
                      ([ctypes.c_char_p, ctypes.c_int64], ctypes.c_uint64))
        for arguments, result in signatures:
            self.function.argtypes, self.function.restype = arguments, result
            self.assertIs(event_summary.select_turns(self.events)[0], self.events[1])
        self.assertEqual(self.function.calls, [])

    def test_missing_native_paths(self):
        metrics = event_summary._native_metrics
        for functions in (None, {}):
            with mock.patch.object(metrics, '_load', return_value=functions):
                self.assertIs(event_summary.select_turns(self.events)[0], self.events[1])
        with mock.patch.object(metrics, '_load', side_effect=RuntimeError('load')):
            self.assertIs(event_summary.select_turns(self.events)[0], self.events[1])
        with mock.patch.object(event_summary, '_native_metrics', None):
            self.assertIs(event_summary.select_turns(self.events)[0], self.events[1])
        self.assertEqual(self.function.calls, [])

    def test_duplicates_never_select_one_even_with_wrong_native_index(self):
        first, second = {'type': 'turn.completed'}, {'type': 'turn.completed'}
        events = [first, {}, second, first]
        for status in (_AUTO, 1, 3):
            self.function.result = status
            result = event_summary.select_turns(events)
            self.assertEqual(len(result), 3)
            self.assertIs(result[0], first)
            self.assertIs(result[1], second)
            self.assertIs(result[2], first)
        self.assertEqual(event_summary.select_turns([{}, {'type': None}]), [])

    def test_empty_minimum_maximum_and_over_limit(self):
        self.assertEqual(event_summary.select_turns([]), [])
        selected = self.events[1]
        self.assertIs(event_summary.select_turns([selected])[0], selected)
        events = [{}] * 8191 + [selected]
        self.assertIs(event_summary.select_turns(events)[0], selected)
        self.assertEqual(self.function.calls[-1], (b'\x00' * 8191 + b'\x01', 8192))
        calls = len(self.function.calls)
        self.assertIs(event_summary.select_turns(events + [{}])[0], selected)
        self.assertEqual(len(self.function.calls), calls)

    def test_legacy_iterables_and_errors(self):
        class Event(dict):
            pass
        class Events(list):
            pass
        for events in (tuple(self.events), iter(self.events), Events(self.events),
                       [Event(type='turn.completed')]):
            self.assertEqual(len(event_summary.select_turns(events)), 1)
        with self.assertRaises(AttributeError):
            event_summary.select_turns([self.events[1], None])
        self.assertEqual(self.function.calls, [])

    def test_facade_optional_module_and_legacy_errors(self):
        for module in (event_summary, None):
            with mock.patch.object(response_decode, '_event_summary', module):
                self.assertIs(response_decode.select_turns(self.events)[0], self.events[1])
                with self.assertRaises(AttributeError):
                    response_decode.select_turns([None])


class EventOverlayTests(unittest.TestCase):
    def observer(self, body):
        namespace = {}
        exec(compile(body, '<observer>', 'exec'), namespace)
        return namespace['observe']

    def test_idempotent_preserves_mode_and_unrelated_entries(self):
        items = {_KEY: (SCRIPT, 0o751), 'other': (b'unchanged', 0o600)}
        event_overlay.apply(items)
        first = items.copy()
        event_overlay.apply(items)
        self.assertEqual(items, first)
        self.assertEqual(items[_KEY][1], 0o751)
        self.assertEqual(items['other'], (b'unchanged', 0o600))
        self.assertNotEqual(items[_KEY][0], SCRIPT)

    def test_standalone_and_facade_preserve_single_turn_contract(self):
        items = {_KEY: (SCRIPT, 0o600)}
        event_overlay.apply(items)
        old, new = self.observer(SCRIPT), self.observer(items[_KEY][0])
        turn = {'type': 'turn.completed'}
        for module in (None, types.SimpleNamespace(), response_decode):
            with mock.patch.dict(sys.modules, {'response_decode': module}):
                for events in ([], [{}], [turn], [{}, turn], [turn, turn], [None]):
                    self.assertIs(new(events), old(events))

    def test_drift_duplicate_and_partial_line_rejected_without_mutation(self):
        items = {_KEY: (SCRIPT, 0o600)}
        event_overlay.apply(items)
        patched = items[_KEY][0]
        needle = b" turns = [e for e in events if e.get('type') == 'turn.completed']"
        drifted = SCRIPT.replace(b'turn.completed', b'turn.changed')
        for body in (drifted, SCRIPT + SCRIPT, patched + patched, SCRIPT + patched,
                     SCRIPT.replace(needle, needle + b' or []'),
                     patched.replace(b')(events)', b')(events) or []')):
            with self.subTest(body=body):
                items = {_KEY: (body, 0o640), 'other': (b'keep', 0o700)}
                before = items.copy()
                with self.assertRaises(ValueError):
                    event_overlay.apply(items)
                self.assertEqual(items, before)
