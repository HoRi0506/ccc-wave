"""Exact short single-message diagnosis: fast expected path and legacy parity."""

import ctypes
import importlib
import os
import sys
import types
import unittest
from unittest import mock

_USAGE = os.path.abspath(os.path.join(
    os.path.dirname(__file__), '..', '..', '..', 'wave', 'usage'))


def _import_event_summary():
    # A placeholder native module keeps the import independent of any library.
    placeholder = types.ModuleType('native_metrics')
    with mock.patch.object(sys, 'path', [_USAGE] + list(sys.path)):
        with mock.patch.dict(sys.modules, {'native_metrics': placeholder}):
            sys.modules.pop('event_summary', None)
            return importlib.import_module('event_summary')


ES = _import_event_summary()
REPLY, THREAD = 'ccc_reply_diagnostic', 'ccc_reply_thread'
EXACT = bytes([1, 2, 6, 3])
UUID = '123e4567-e89b-12d3-a456-426614174000'
HEX = '0123456789abcdef0123456789ABCDEF'
MISSING = object()
TURN = {'type': 'turn.started'}
MESSAGE = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'hi'}}
REASONING = {'type': 'item.updated', 'item': {'type': 'reasoning'}}
NO_TEXT = {'type': 'item.completed', 'item': {'type': 'agent_message'}}
DONE, FAILED = {'type': 'turn.completed'}, {'type': 'turn.failed'}
MALFORMED = ('not-a-uuid', 'g' * 32, UUID + '0', UUID[:-1], chr(0xe9) * 32, 5, None)
IDS = ((MISSING, 6, 'codex.thread_uuid'), ('', 6, 'codex.thread_uuid'),
       (UUID, 7, 'codex.answer_json'), (UUID.upper(), 7, 'codex.answer_json'),
       (HEX, 7, 'codex.answer_json'))


def start(thread_id=MISSING):
    event = {'type': 'thread.started'}
    if thread_id is not MISSING:
        event['thread_id'] = thread_id
    return event


def exact(thread_id=MISSING):
    return [start(thread_id), TURN, MESSAGE, DONE]


def export(argtypes, result, restype=ctypes.c_int64):
    function = mock.Mock(return_value=result)
    function.argtypes, function.restype = list(argtypes), restype
    return function


def reply(result, **kwargs):
    return export([ctypes.c_char_p, ctypes.c_int64] * 2, result, **kwargs)


def thread(result, **kwargs):
    return export([ctypes.c_char_p, ctypes.c_int64], result, **kwargs)


class NeverEqual(bytes):
    """Test-only tags whose equality always fails, forcing the legacy scan."""
    __hash__ = bytes.__hash__

    def __eq__(self, other):
        return False


def plain(calls):
    return [tuple(bytes(a) if isinstance(a, bytes) else a for a in c.args) for c in calls]


NONEXACT = (
    ('first', [{'type': 'other'}, TURN, MESSAGE, DONE], 1, 'codex.boundary'),
    ('second', [start(UUID), MESSAGE, MESSAGE, DONE], 1, 'codex.boundary'),
    ('third reasoning', [start(UUID), TURN, REASONING, DONE], 4, 'codex.message_missing'),
    ('third other', [start(UUID), TURN, NO_TEXT, DONE], 3, 'codex.event'),
    ('fourth failed malformed', [start('bad'), TURN, MESSAGE, FAILED], 2, 'codex.turn_failed'),
    ('fourth other', [start(UUID), TURN, MESSAGE, MESSAGE], 1, 'codex.boundary'),
    ('three events', [start(UUID), TURN, DONE], 4, 'codex.message_missing'),
    ('five multiple malformed', [start('bad'), TURN, MESSAGE, MESSAGE, DONE], 5,
     'codex.message_multiple'),
)


class ShortReplyTest(unittest.TestCase):
    def call(self, functions, run):
        fake = types.SimpleNamespace(_ctypes=ctypes, _load=mock.Mock(return_value=functions))
        with mock.patch.object(ES, '_native_metrics', fake), mock.patch.object(
                ES, '_reply_expected', wraps=ES._reply_expected) as expected:
            result = run()
        return result, fake._load, expected

    def diagnose(self, events, functions):
        return self.call(functions, lambda: ES.diagnose(events))

    def test_original_scan_matches_exact_constant(self):
        self.assertEqual(ES._reply_expected(bytes([1, 2, 6, 3])), 7)
        self.assertEqual(bytes(ES._reply_tag(e, i, 4) for i, e in enumerate(exact(UUID))), EXACT)
        self.assertFalse(NeverEqual(EXACT) == EXACT)
        self.assertEqual(ES._reply_expected(NeverEqual(EXACT)), 7)

    def test_exact_ids_bypass_scan_with_one_thread_call(self):
        for value, code, label in IDS:
            with self.subTest(thread_id=value):
                functions = {REPLY: reply(code), THREAD: thread(code)}
                result, load, expected = self.diagnose(exact(value), functions)
                self.assertEqual(result, label)
                load.assert_called_once_with()
                expected.assert_not_called()
                encoded = b'' if value is MISSING else value.encode('ascii')
                functions[THREAD].assert_called_once_with(encoded, len(encoded))
                functions[REPLY].assert_not_called()

    def test_malformed_id_makes_no_native_call(self):
        for value in MALFORMED:
            with self.subTest(thread_id=value):
                functions = {REPLY: reply(7), THREAD: thread(7)}
                result, load, expected = self.diagnose(exact(value), functions)
                self.assertIsNone(result)
                load.assert_not_called()
                expected.assert_not_called()
                functions[THREAD].assert_not_called()
                functions[REPLY].assert_not_called()

    def test_absent_thread_export_calls_original_with_exact_bytes(self):
        for value, code, label in IDS:
            with self.subTest(thread_id=value):
                functions = {REPLY: reply(code)}
                result, load, expected = self.diagnose(exact(value), functions)
                self.assertEqual(result, label)
                load.assert_called_once_with()
                expected.assert_not_called()
                encoded = b'' if value is MISSING else value.encode('ascii')
                functions[REPLY].assert_called_once_with(EXACT, 4, encoded, len(encoded))
                self.assertIs(type(functions[REPLY].call_args.args[0]), bytes)

    def test_wrong_signature_or_missing_reply_export_returns_none(self):
        bad = [ctypes.c_char_p, ctypes.c_int32]
        cases = (
            {REPLY: export(bad * 2, 6), THREAD: thread(6)},
            {REPLY: reply(6, restype=ctypes.c_int32), THREAD: thread(6)},
            {REPLY: reply(6), THREAD: export(bad, 6)},
            {REPLY: reply(6), THREAD: thread(6, restype=ctypes.c_int32)},
            {THREAD: thread(6)},
        )
        for index, functions in enumerate(cases):
            with self.subTest(case=index):
                result, load, _ = self.diagnose(exact(), functions)
                self.assertIsNone(result)
                load.assert_called_once_with()
                for function in functions.values():
                    function.assert_not_called()
        result, load, _ = self.diagnose(exact(), None)
        self.assertIsNone(result)
        load.assert_called_once_with()

    def test_wrong_native_result_returns_none(self):
        for value in (7, 5, 0, 8, -1, True, 6.0, None):
            with self.subTest(thread_result=value):
                functions = {REPLY: reply(6), THREAD: thread(value)}
                self.assertIsNone(self.diagnose(exact(), functions)[0])
                functions[THREAD].assert_called_once_with(b'', 0)
        for value in (5, 7, True):
            with self.subTest(reply_result=value):
                functions = {REPLY: reply(value)}
                self.assertIsNone(self.diagnose(exact(), functions)[0])
                functions[REPLY].assert_called_once_with(EXACT, 4, b'', 0)

    def test_nonexact_variants_use_original_scan_and_precedence(self):
        for name, events, code, label in NONEXACT:
            with self.subTest(name):
                tags = bytes(ES._reply_tag(e, i, len(events)) for i, e in enumerate(events))
                self.assertNotEqual(tags, EXACT)
                functions = {REPLY: reply(code), THREAD: thread(7)}
                result, load, expected = self.diagnose(events, functions)
                self.assertEqual(result, label)
                load.assert_called_once_with()
                expected.assert_called_once_with(tags)
                functions[REPLY].assert_called_once_with(tags, len(tags), b'', 0)
                functions[THREAD].assert_not_called()
                wrong = {REPLY: reply(7), THREAD: thread(7)}
                self.assertIsNone(self.diagnose(events, wrong)[0])

    def test_five_event_single_message_scans_then_uses_thread(self):
        tags = bytes([1, 2, 5, 6, 3])
        events = [start(UUID), TURN, REASONING, MESSAGE, DONE]
        functions = {REPLY: reply(7), THREAD: thread(7)}
        result, load, expected = self.diagnose(events, functions)
        self.assertEqual(result, 'codex.answer_json')
        load.assert_called_once_with()
        expected.assert_called_once_with(tags)
        functions[THREAD].assert_called_once_with(UUID.encode('ascii'), 36)
        functions[REPLY].assert_not_called()
        events[0] = start('bad')
        functions = {REPLY: reply(7), THREAD: thread(7)}
        result, load, expected = self.diagnose(events, functions)
        self.assertIsNone(result)
        load.assert_not_called()
        expected.assert_called_once_with(tags)

    def test_true_marker_regression(self):
        def run(events, functions):
            return self.call(functions, lambda: ES._full_diagnosis(events, None, True))
        functions = {REPLY: reply(7), THREAD: thread(7)}
        result, load, expected = run(exact(UUID), functions)
        self.assertEqual(result, 'codex.answer_json')
        load.assert_called_once_with()
        expected.assert_not_called()
        functions[THREAD].assert_called_once_with(UUID.encode('ascii'), 36)
        functions[REPLY].assert_not_called()
        functions = {REPLY: reply(6), THREAD: thread(6)}
        self.assertEqual(run(exact(), functions)[0], 'codex.thread_uuid')
        functions[THREAD].assert_called_once_with(b'', 0)
        functions = {REPLY: reply(7)}
        self.assertIsNone(run(exact(UUID), functions)[0])
        functions[REPLY].assert_not_called()
        result, load, _ = run(exact('bad'), {REPLY: reply(7), THREAD: thread(7)})
        self.assertIsNone(result)
        load.assert_not_called()

    def test_exact_fast_path_matches_explicit_legacy_reference(self):
        cases = [(v, c, h) for v, c, _ in IDS for h in (True, False)]
        cases += [(MISSING, 5, True), (MISSING, 5, False), ('bad', 7, True)]
        for value, code, helper in cases:
            with self.subTest(thread_id=value, helper=helper):
                fast, legacy = ({REPLY: reply(code), THREAD: thread(code)} if helper
                                else {REPLY: reply(code)} for _ in range(2))
                f_result, f_load, f_expected = self.call(
                    fast, lambda: ES._full_diagnosis(exact(value), None))
                l_result, l_load, l_expected = self.call(
                    legacy, lambda: ES._full_diagnosis(exact(value), None, NeverEqual(EXACT)))
                self.assertEqual(f_result, l_result)
                self.assertEqual(f_load.call_count, l_load.call_count)
                f_expected.assert_not_called()
                self.assertEqual(plain(l_expected.call_args_list), [(EXACT,)])
                for name in fast:
                    self.assertEqual(plain(fast[name].call_args_list),
                                     plain(legacy[name].call_args_list))
