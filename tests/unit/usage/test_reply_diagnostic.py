"""Checked diagnostic ABI and legacy facade behavior; no native library needed."""

import ctypes
from types import SimpleNamespace
import unittest
from unittest import mock

import event_summary
import response_decode


UUID = '0123456789abcdefABCDEF0123456789'
CANONICAL = '01234567-89ab-cdef-ABCD-EF0123456789'
LABELS = ('boundary', 'turn_failed', 'event', 'message_missing',
          'message_multiple', 'thread_uuid', 'answer_json')


def reply(thread=UUID):
    return [
        {'type': 'thread.started', 'thread_id': thread},
        {'type': 'turn.started'},
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'x'}},
        {'type': 'turn.completed'},
    ]


def reasoning(kind='item.updated'):
    return {'type': kind, 'item': {'type': 'reasoning'}}


class ReplyDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.function = mock.Mock(return_value=7)
        self.functions = {}
        library = SimpleNamespace(ccc_reply_diagnostic=self.function)
        event_summary.bind(library, self.functions, ctypes)
        self.metrics = SimpleNamespace(_load=lambda: self.functions, _ctypes=ctypes)
        patcher = mock.patch.object(event_summary, '_native_metrics', self.metrics)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tags_and_diagnostic_priority(self):
        base = reply()
        missing = reply()
        del missing[0]['thread_id']
        class DictSubclass(dict):
            pass
        cases = [
            ('one', base[:1], b'\x01', 1),
            ('two', base[:2], b'\x01\x02', 1),
            ('second-before-last', [base[0], base[-1]], b'\x01\x07', 1),
            ('non-dict-start', [None] + base[1:], b'\x00\x02\x06\x03', 1),
            ('bad-start', [{}, *base[1:]], b'\x07\x02\x06\x03', 1),
            ('bad-second', [base[0], {}, *base[2:]], b'\x01\x07\x06\x03', 1),
            ('failed', base[:-1] + [{'type': 'turn.failed'}], b'\x01\x02\x06\x04', 2),
            ('failed-priority', base[:2] + [None, {'type': 'turn.failed'}], b'\x01\x02\x00\x04', 2),
            ('invalid-last', base[:2] + [None, {}], b'\x01\x02\x00\x07', 1),
            ('nul-tag', base[:2] + [None, base[-1]], b'\x01\x02\x00\x03', 3),
            ('invalid-interior', base[:2] + [{}, base[-1]], b'\x01\x02\x07\x03', 3),
            ('dict-subclass', base[:2] + [DictSubclass(base[2]), base[-1]], b'\x01\x02\x00\x03', 3),
            ('item-subclass', base[:2] + [{'type': 'item.completed', 'item': DictSubclass(type='agent_message', text='x')}, base[-1]], b'\x01\x02\x07\x03', 3),
            ('missing-text', base[:2] + [{'type': 'item.completed', 'item': {'type': 'agent_message'}}, base[-1]], b'\x01\x02\x07\x03', 3),
            ('missing', base[:2] + base[-1:], b'\x01\x02\x03', 4),
            ('multiple', base[:3] + base[2:], b'\x01\x02\x06\x06\x03', 5),
            ('event-before-multiple', base[:3] + [None] + base[2:], b'\x01\x02\x06\x00\x06\x03', 3),
            ('empty-thread', reply(''), b'\x01\x02\x06\x03', 6),
            ('missing-thread', missing, b'\x01\x02\x06\x03', 6),
            ('compact', base, b'\x01\x02\x06\x03', 7),
            ('canonical', reply(CANONICAL), b'\x01\x02\x06\x03', 7),
        ]
        for kind in ('item.started', 'item.updated', 'item.completed'):
            cases.append((kind, base[:2] + [reasoning(kind)] + base[2:], b'\x01\x02\x05\x06\x03', 7))
        for name, rows, tags, expected in cases:
            with self.subTest(name=name):
                self.function.reset_mock()
                self.function.return_value = expected
                self.assertEqual(event_summary.diagnose(rows), 'codex.' + LABELS[expected - 1])
                thread = rows[0]['thread_id'].encode('ascii') if expected == 7 else b''
                self.function.assert_called_once_with(tags, len(tags), thread, len(thread))

    def test_size_and_exact_list_gate(self):
        class ListSubclass(list):
            pass
        for rows in ([], (), tuple(reply()), ListSubclass(reply()), [None] * 8193):
            with self.subTest(kind=type(rows), size=len(rows)):
                self.assertIsNone(event_summary.diagnose(rows))
        self.function.assert_not_called()
        base = reply()
        rows = base[:2] + [reasoning()] * 8188 + base[2:]
        self.assertEqual(event_summary.diagnose(rows), 'codex.answer_json')
        args = self.function.call_args.args
        self.assertEqual((len(args[0]), args[1], args[3]), (8192, 8192, 32))

    def test_unusual_thread_forms_defer(self):
        values = (None, 1, b'', [], {}, '{' + CANONICAL + '}',
                  'urn:uuid:' + CANONICAL, 'g' * 32, 'é' * 32,
                  UUID + '\x00', CANONICAL.replace('-', '_'), 'x')
        for value in values:
            with self.subTest(value=value):
                self.assertIsNone(event_summary.diagnose(reply(value)))
        self.function.assert_not_called()

    def test_wrong_native_results_and_exception_defer(self):
        arguments = (b'\x01\x02\x06\x03', 4, UUID.encode('ascii'), 32)
        for result in (-1, 0, 8, True, False, 7.0, '7', None, 1, 2, 3, 4, 5, 6):
            with self.subTest(result=result):
                self.function.reset_mock()
                self.function.return_value = result
                self.assertIsNone(event_summary.diagnose(reply()))
                self.function.assert_called_once_with(*arguments)
        self.function.reset_mock()
        self.function.side_effect = RuntimeError('unavailable')
        self.assertIsNone(event_summary.diagnose(reply()))
        self.function.assert_called_once_with(*arguments)

    def test_unavailable_or_invalid_binding_defers(self):
        cases = [None, SimpleNamespace(_load=lambda: None, _ctypes=ctypes),
                 SimpleNamespace(_load=lambda: {}, _ctypes=ctypes),
                 SimpleNamespace(_load=lambda: self.functions, _ctypes=None),
                 SimpleNamespace(_load=mock.Mock(side_effect=OSError), _ctypes=ctypes)]
        for metrics in cases:
            with self.subTest(metrics=metrics):
                with mock.patch.object(event_summary, '_native_metrics', metrics):
                    self.assertIsNone(event_summary.diagnose(reply()))
        signature = [ctypes.c_char_p, ctypes.c_int64] * 2
        for arguments, result in ((None, ctypes.c_int64), (signature[:2], ctypes.c_int64),
                                  ([ctypes.c_void_p] * 4, ctypes.c_int64),
                                  (signature, ctypes.c_int32)):
            with self.subTest(arguments=arguments, result=result):
                self.function.argtypes, self.function.restype = arguments, result
                self.assertIsNone(event_summary.diagnose(reply()))
        self.function.assert_not_called()

    def test_bind_exports_independently_without_calling(self):
        for available, missing, pairs in (
            ('ccc_turn_index', 'ccc_reply_diagnostic', 1),
            ('ccc_reply_diagnostic', 'ccc_turn_index', 2),
        ):
            with self.subTest(available=available):
                function = mock.Mock()
                functions = {missing: object()}
                event_summary.bind(SimpleNamespace(**{available: function}), functions, ctypes)
                self.assertEqual(functions, {available: function})
                self.assertEqual(function.argtypes, [ctypes.c_char_p, ctypes.c_int64] * pairs)
                self.assertIs(function.restype, ctypes.c_int64)
                function.assert_not_called()


class DiagnosticFacadeTests(unittest.TestCase):
    def test_checked_label_skips_legacy(self):
        rows = reply()
        helper = mock.Mock(return_value='codex.answer_json')
        legacy = mock.Mock()
        with mock.patch.object(response_decode, '_event_summary', SimpleNamespace(diagnose=helper)):
            self.assertEqual(response_decode.diagnose(rows, legacy), 'codex.answer_json')
        helper.assert_called_once_with(rows)
        legacy.assert_not_called()

    def test_optional_failures_call_legacy_once_and_propagate_its_error(self):
        rows = reply()
        for failure in ('missing-module', 'old-module', 'none', 'raises'):
            for raises in (False, True):
                with self.subTest(failure=failure, raises=raises):
                    helper = mock.Mock(return_value=None)
                    if failure == 'raises':
                        helper.side_effect = RuntimeError('optional')
                    module = None if failure == 'missing-module' else SimpleNamespace()
                    if failure in ('none', 'raises'):
                        module.diagnose = helper
                    marker = object()
                    error = ValueError('legacy')
                    legacy = mock.Mock(return_value=marker, side_effect=error if raises else None)
                    with mock.patch.object(response_decode, '_event_summary', module):
                        if raises:
                            with self.assertRaises(ValueError) as caught:
                                response_decode.diagnose(rows, legacy)
                            self.assertIs(caught.exception, error)
                        else:
                            self.assertIs(response_decode.diagnose(rows, legacy), marker)
                    legacy.assert_called_once_with(rows)
                    if failure in ('none', 'raises'):
                        helper.assert_called_once_with(rows)

    def test_fake_binding_through_facade_falls_back_on_mismatch(self):
        rows = reply()
        function = mock.Mock(return_value=7)
        functions = {}
        event_summary.bind(SimpleNamespace(ccc_reply_diagnostic=function), functions, ctypes)
        metrics = SimpleNamespace(_load=lambda: functions, _ctypes=ctypes)
        legacy = mock.Mock(return_value='legacy')
        with mock.patch.object(event_summary, '_native_metrics', metrics):
            with mock.patch.object(response_decode, '_event_summary', event_summary):
                self.assertEqual(response_decode.diagnose(rows, legacy), 'codex.answer_json')
                legacy.assert_not_called()
                function.return_value = -1
                self.assertEqual(response_decode.diagnose(rows, legacy), 'legacy')
        legacy.assert_called_once_with(rows)
