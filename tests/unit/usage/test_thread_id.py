"""Thread ID diagnosis through fake optional exports, imported flat."""

import ctypes as C
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_USAGE = str(Path(__file__).resolve().parents[3] / 'wave' / 'usage')
if _USAGE not in sys.path:
    sys.path.insert(0, _USAGE)

import event_summary  # noqa: E402  Flat import through wave/usage.

PAIR = [C.c_char_p, C.c_int64]
HEX32 = '0123456789abcdefABCDEF0123456789'
HEX36 = '01234567-89ab-cdef-ABCD-EF0123456789'
ONE = bytes([1, 2, 6, 3])
MESSAGE = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'x'}}


class Text(str):
    pass


MALFORMED = (
    None, 7, 3.0, b'0' * 32, bytearray(b'0' * 32), Text(HEX32), 'g' * 32,
    HEX32[:-1], HEX32 + '0', '{%s}' % HEX36, 'urn:uuid:' + HEX36,
    HEX36[1:] + '0', HEX36.replace('-', ':'), HEX36.replace('-', '0', 1),
    '-' * 36, ' ' + HEX32[1:], HEX32[:-1] + ' ', HEX32[:-1] + '\n',
    '\n' + HEX32[1:], '\uff10' * 32, '\u0660' * 32, '\uff21' * 32,
    HEX32[:8] + '-' + HEX32[9:],
)


def events(thread=None, messages=1, last='turn.completed', missing=False, extra=()):
    start = {'type': 'thread.started'}
    if not missing:
        start['thread_id'] = thread
    return [start, {'type': 'turn.started'}, *extra, *([MESSAGE] * messages),
            {'type': last}]


class Export:
    def __init__(self, result, argtypes, restype=C.c_int64):
        self.result, self.argtypes, self.restype = result, argtypes, restype
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class ThreadIdTest(unittest.TestCase):
    def setUp(self):
        self.loads = 0
        self.functions = {}
        native = types.SimpleNamespace(_load=self._load, _ctypes=C)
        patcher = mock.patch.object(event_summary, '_native_metrics', native)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _load(self):
        self.loads += 1
        return self.functions

    def install(self, diagnostic, thread):
        self.functions = {}
        for name, export in (('ccc_reply_diagnostic', diagnostic),
                             ('ccc_reply_thread', thread)):
            if export is not None:
                self.functions[name] = export
        self.loads = 0
        return diagnostic, thread

    def test_valid_ids_call_only_thread_once(self):
        for value in (HEX32, HEX36, HEX32.lower(), HEX36.upper()):
            with self.subTest(value=value):
                diagnostic, thread = self.install(Export(-1, PAIR * 2), Export(7, PAIR))
                self.assertEqual(event_summary.diagnose(events(value)), 'codex.answer_json')
                self.assertEqual(thread.calls, [(value.encode('ascii'), len(value))])
                self.assertEqual((diagnostic.calls, self.loads), ([], 1))

    def test_missing_or_empty_ids_call_only_thread_once(self):
        for case in (events(missing=True), events('')):
            with self.subTest(case=case):
                diagnostic, thread = self.install(Export(-1, PAIR * 2), Export(6, PAIR))
                self.assertEqual(event_summary.diagnose(case), 'codex.thread_uuid')
                self.assertEqual(thread.calls, [(b'', 0)])
                self.assertEqual((diagnostic.calls, self.loads), ([], 1))

    def test_absent_thread_export_keeps_old_single_call(self):
        for case, thread_id, code in ((events(HEX36), HEX36.encode('ascii'), 7),
                                      (events(''), b'', 6),
                                      (events(missing=True), b'', 6)):
            with self.subTest(thread_id=thread_id):
                diagnostic, _ = self.install(Export(code, PAIR * 2), None)
                self.assertEqual(event_summary.diagnose(case),
                                 event_summary._DIAGNOSTICS[code - 1])
                self.assertEqual(diagnostic.calls,
                                 [(ONE, 4, thread_id, len(thread_id))])
                self.assertEqual(self.loads, 1)

    def test_malformed_ids_call_neither_export(self):
        for value in MALFORMED:
            with self.subTest(value=value):
                self.assertIsNone(event_summary._reply_thread({'thread_id': value}))
                diagnostic, thread = self.install(Export(7, PAIR * 2), Export(7, PAIR))
                self.assertIsNone(event_summary.diagnose(events(value)))
                self.assertEqual((diagnostic.calls, thread.calls, self.loads), ([], [], 0))

    def test_reply_thread_validation(self):
        reply_thread = event_summary._reply_thread
        self.assertEqual(reply_thread({}), b'')
        self.assertEqual(reply_thread({'thread_id': ''}), b'')
        for value in (HEX32, HEX36, HEX32.lower(), HEX36.upper()):
            result = reply_thread({'thread_id': value})
            self.assertEqual((type(result), result), (bytes, value.encode('ascii')))

    def test_malformed_thread_signatures_never_call(self):
        for argtypes, restype in (([C.c_char_p], C.c_int64), (PAIR * 2, C.c_int64),
                                  ([C.c_int64, C.c_int64], C.c_int64),
                                  ([C.c_char_p, C.c_int32], C.c_int64),
                                  (None, C.c_int64), (PAIR, C.c_int32), (PAIR, None)):
            with self.subTest(argtypes=argtypes, restype=restype):
                diagnostic, thread = self.install(
                    Export(7, PAIR * 2), Export(7, argtypes, restype))
                self.assertIsNone(event_summary.diagnose(events(HEX32)))
                self.assertEqual((diagnostic.calls, thread.calls), ([], []))

    def test_old_diagnostic_is_prerequisite(self):
        for diagnostic in (None, Export(7, PAIR), Export(7, PAIR * 2, C.c_int32)):
            with self.subTest(diagnostic=diagnostic):
                _, thread = self.install(diagnostic, Export(7, PAIR))
                self.assertIsNone(event_summary.diagnose(events(HEX32)))
                self.assertEqual(thread.calls, [])
        self.functions = None
        self.assertIsNone(event_summary.diagnose(events(HEX32)))
        diagnostic, thread = self.install(Export(7, PAIR * 2), Export(7, PAIR))
        event_summary._native_metrics._ctypes = None
        self.assertIsNone(event_summary.diagnose(events(HEX32)))
        self.assertEqual((diagnostic.calls, thread.calls), ([], []))

    def test_thread_mismatch_or_error_is_single_call(self):
        for value, results in ((HEX32, (6, -1, 0, 8, True, 7.0, '7', None)),
                               ('', (7, -1, True, 6.0))):
            for result in results + (RuntimeError('boom'),):
                with self.subTest(value=value, result=result):
                    diagnostic, thread = self.install(
                        Export(7, PAIR * 2), Export(result, PAIR))
                    self.assertIsNone(event_summary.diagnose(events(value)))
                    self.assertEqual((len(thread.calls), diagnostic.calls), (1, []))

    def test_old_path_mismatch_or_error_is_single_call(self):
        for result in (6, -1, True, 7.0, None, RuntimeError('boom')):
            with self.subTest(result=result):
                diagnostic, _ = self.install(Export(result, PAIR * 2), None)
                self.assertIsNone(event_summary.diagnose(events(HEX32)))
                self.assertEqual(len(diagnostic.calls), 1)

    def test_other_diagnoses_ignore_thread_export(self):
        for case, code in ((events(HEX32, messages=0), 4),
                           (events('bad', messages=2), 5),
                           (events('bad', last='turn.failed'), 2),
                           (events(HEX32, extra=[{'type': 'other'}]), 3)):
            with self.subTest(code=code):
                diagnostic, thread = self.install(Export(code, PAIR * 2), Export(7, PAIR))
                self.assertEqual(event_summary.diagnose(case),
                                 event_summary._DIAGNOSTICS[code - 1])
                self.assertEqual(thread.calls, [])
                self.assertEqual(len(diagnostic.calls), 1)
                self.assertEqual(diagnostic.calls[0][2:], (b'', 0))

    def test_bind_thread_export_independently(self):
        library = types.SimpleNamespace(ccc_reply_thread=types.SimpleNamespace())
        functions = {'ccc_turn_index': object()}
        event_summary.bind(library, functions, C)
        self.assertEqual(list(functions), ['ccc_reply_thread'])
        self.assertIs(functions['ccc_reply_thread'], library.ccc_reply_thread)
        self.assertEqual(library.ccc_reply_thread.argtypes, PAIR)
        self.assertIs(library.ccc_reply_thread.restype, C.c_int64)
        self.assertTrue(event_summary._turn_signature(library.ccc_reply_thread, C))
        functions = {'ccc_reply_thread': object()}
        event_summary.bind(types.SimpleNamespace(), functions, C)
        self.assertEqual(functions, {})


if __name__ == '__main__':
    unittest.main()
