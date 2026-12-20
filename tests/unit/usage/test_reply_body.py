"""Large completed-reply body diagnostics through flat wave/usage imports."""

import ctypes
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

USAGE = str(Path(__file__).resolve().parents[3] / 'wave' / 'usage')
if USAGE not in sys.path:
    sys.path.insert(0, USAGE)

import event_summary  # noqa: E402
import reply_body  # noqa: E402

UUID = '01234567-89ab-cdef-abcd-ef0123456789'
START = {'type': 'thread.started', 'thread_id': UUID}
TURN = {'type': 'turn.started'}
DONE = {'type': 'turn.completed'}
REASON = {'type': 'item.updated', 'item': {'type': 'reasoning'}}
MESSAGE = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'hi'}}
OTHER = {'type': 'item.completed', 'item': {'type': 'command_execution'}}
DIAGNOSTIC = 'ccc_reply_diagnostic'
BODY = 'ccc_reply_body'
SINGLE_TAGS = b'\x01\x02\x06' + b'\x05' * 60 + b'\x03'


def reply(size, head=(), start=START):
    return [start, TURN] + list(head) + [REASON] * (size - 3 - len(head)) + [DONE]


class Export:
    def __init__(self, result, argtypes, restype=ctypes.c_int64, error=None):
        self.result = result
        self.argtypes = argtypes
        self.restype = restype
        self.error = error
        self.calls = []

    def __call__(self, *arguments):
        self.calls.append(arguments)
        if self.error is not None:
            raise self.error
        return self.result


def diagnostic(result=4):
    return Export(result, [ctypes.c_char_p, ctypes.c_int64] * 2)


def body(result=4, argtypes=None, restype=ctypes.c_int64, error=None):
    if argtypes is None:
        argtypes = [ctypes.c_int64] * 3
    return Export(result, argtypes, restype, error)


class Native:
    _ctypes = ctypes

    def __init__(self, functions):
        self.functions = functions
        self.loads = 0

    def _load(self):
        self.loads += 1
        return self.functions


class ReplyBodyTest(unittest.TestCase):
    def diagnose_with(self, events, functions):
        native = Native(functions)
        with mock.patch.object(event_summary, '_native_metrics', native):
            return event_summary.diagnose(events), native.loads

    def test_size_thresholds(self):
        native_diag, native_body = diagnostic(4), body(4)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        self.assertEqual(self.diagnose_with(reply(63), functions),
                         ('codex.message_missing', 1))
        self.assertEqual(native_body.calls, [])
        self.assertEqual(native_diag.calls, [(b'\x01\x02' + b'\x05' * 60 + b'\x03', 63, b'', 0)])
        for size in (64, 8192):
            native_diag, native_body = diagnostic(4), body(4)
            functions = {DIAGNOSTIC: native_diag, BODY: native_body}
            self.assertEqual(self.diagnose_with(reply(size), functions),
                             ('codex.message_missing', 1))
            self.assertEqual(native_body.calls, [(size - 3, size - 3, 0)])
            self.assertEqual(native_diag.calls, [])
        native_diag, native_body = diagnostic(4), body(4)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        self.assertEqual(self.diagnose_with(reply(8193), functions), (None, 0))
        self.assertEqual(native_body.calls + native_diag.calls, [])

    def test_invalid_interior_after_multiple_messages_short_circuits(self):
        indices = []
        original = event_summary._reply_tag

        def spy(event, index, size):
            indices.append(index)
            return original(event, index, size)

        native_diag, native_body = diagnostic(4), body(3)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        events = reply(64, [MESSAGE, MESSAGE, OTHER, MESSAGE])
        with mock.patch.object(event_summary, '_reply_tag', spy):
            self.assertEqual(self.diagnose_with(events, functions), ('codex.event', 1))
        self.assertEqual([index for index in indices if 2 <= index < 63], [2, 3, 4])
        self.assertEqual(native_body.calls, [(61, 0, 2)])
        self.assertEqual(native_diag.calls, [])

    def test_invalid_positions_report_valid_prefix_counts(self):
        for head, counts in (
            ([OTHER], (61, 0, 0)),
            ([REASON] * 60 + [OTHER], (61, 60, 0)),
            ([MESSAGE, {'type': 'item.started', 'item': {'type': 'agent_message',
                                                         'text': 'x'}}], (61, 0, 1)),
            ([REASON, 'not a dict'], (61, 1, 0)),
        ):
            native_diag, native_body = diagnostic(4), body(3)
            functions = {DIAGNOSTIC: native_diag, BODY: native_body}
            self.assertEqual(self.diagnose_with(reply(64, head), functions),
                             ('codex.event', 1))
            self.assertEqual(native_body.calls, [counts])
            self.assertEqual(native_diag.calls, [])

    def test_valid_message_counts(self):
        for head, result, counts, label in (
            ([], 4, (61, 61, 0), 'codex.message_missing'),
            ([MESSAGE] * 3, 5, (61, 58, 3), 'codex.message_multiple'),
            ([MESSAGE] * 61, 5, (61, 0, 61), 'codex.message_multiple'),
        ):
            native_diag, native_body = diagnostic(4), body(result)
            functions = {DIAGNOSTIC: native_diag, BODY: native_body}
            self.assertEqual(self.diagnose_with(reply(64, head), functions), (label, 1))
            self.assertEqual(native_body.calls, [counts])
            self.assertEqual(native_diag.calls, [])

    def test_single_message_keeps_uuid_path_without_rescan(self):
        indices = []
        original = event_summary._reply_tag

        def spy(event, index, size):
            indices.append(index)
            return original(event, index, size)

        native_diag, native_body = diagnostic(7), body(0)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        with mock.patch.object(event_summary, '_reply_tag', spy):
            self.assertEqual(self.diagnose_with(reply(64, [MESSAGE]), functions),
                             ('codex.answer_json', 1))
        self.assertEqual([index for index in indices if 2 <= index < 63], list(range(2, 63)))
        self.assertEqual(native_diag.calls, [(SINGLE_TAGS, 64, UUID.encode('ascii'), 36)])
        self.assertEqual(native_body.calls, [])

    def test_single_message_thread_cases(self):
        native_diag, native_body = diagnostic(6), body(0)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        events = reply(64, [MESSAGE], {'type': 'thread.started'})
        self.assertEqual(self.diagnose_with(events, functions), ('codex.thread_uuid', 1))
        self.assertEqual(native_diag.calls, [(SINGLE_TAGS, 64, b'', 0)])
        native_diag, native_body = diagnostic(7), body(0)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        events = reply(64, [MESSAGE], {'type': 'thread.started', 'thread_id': 'nope'})
        self.assertEqual(self.diagnose_with(events, functions), (None, 1))
        self.assertEqual(native_diag.calls + native_body.calls, [])
        native_diag, native_body = diagnostic(6), body(0, restype=ctypes.c_int32)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        events = reply(64, [MESSAGE], {'type': 'thread.started'})
        self.assertEqual(self.diagnose_with(events, functions), ('codex.thread_uuid', 1))

    def test_missing_exports_and_loader(self):
        native_diag = diagnostic(4)
        self.assertEqual(self.diagnose_with(reply(64), {DIAGNOSTIC: native_diag}),
                         ('codex.message_missing', 1))
        self.assertEqual(len(native_diag.calls), 1)
        native_body = body(4)
        self.assertEqual(self.diagnose_with(reply(64), {BODY: native_body}), (None, 1))
        self.assertEqual(native_body.calls, [])
        native_diag, native_body = diagnostic(4), body(4)
        native_diag.restype = ctypes.c_int32
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        self.assertEqual(self.diagnose_with(reply(64), functions), (None, 1))
        self.assertEqual(native_body.calls + native_diag.calls, [])
        self.assertEqual(self.diagnose_with(reply(64), None), (None, 1))

    def test_missing_helper_uses_original_path(self):
        native_diag, native_body = diagnostic(4), body(4)
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        with mock.patch.dict(sys.modules, {'reply_body': None}):
            self.assertEqual(self.diagnose_with(reply(64), functions),
                             ('codex.message_missing', 1))
        self.assertEqual(native_body.calls, [])
        self.assertEqual(len(native_diag.calls), 1)

    def test_mismatched_results_defer(self):
        for head, result in (([], 5), ([], 3), ([], 0), ([], -1), ([], True),
                             ([], 4.0), ([], None), ([MESSAGE] * 2, 4), ([OTHER], 5)):
            native_diag, native_body = diagnostic(4), body(result)
            functions = {DIAGNOSTIC: native_diag, BODY: native_body}
            self.assertEqual(self.diagnose_with(reply(64, head), functions), (None, 1))
            self.assertEqual(len(native_body.calls), 1)
            self.assertEqual(native_diag.calls, [])

    def test_bad_signatures_and_errors_defer_once(self):
        for native_body in (
            body(4, argtypes=[ctypes.c_int64] * 2),
            body(4, argtypes=[ctypes.c_int32] * 3),
            body(4, argtypes=None.__class__),
            body(4, restype=ctypes.c_int32),
        ):
            native_diag = diagnostic(4)
            functions = {DIAGNOSTIC: native_diag, BODY: native_body}
            self.assertEqual(self.diagnose_with(reply(64), functions), (None, 1))
            self.assertEqual(native_body.calls + native_diag.calls, [])
        native_body = body(4, argtypes=(ctypes.c_int64,) * 3)
        functions = {DIAGNOSTIC: diagnostic(4), BODY: native_body}
        self.assertEqual(self.diagnose_with(reply(64), functions),
                         ('codex.message_missing', 1))
        native_diag, native_body = diagnostic(4), body(4, error=RuntimeError('boom'))
        functions = {DIAGNOSTIC: native_diag, BODY: native_body}
        self.assertEqual(self.diagnose_with(reply(64), functions), (None, 1))
        self.assertEqual(len(native_body.calls), 1)
        self.assertEqual(native_diag.calls, [])

    def test_route_rejects_ineligible_input_without_loading(self):
        native = Native({})
        for events in (reply(63), reply(8193), tuple(reply(64)), reply(64)[:-1] + [TURN]):
            self.assertIsNone(reply_body.route(
                events, native, event_summary._reply_function,
                event_summary._reply_tag, event_summary._full_diagnosis))
        self.assertEqual(native.loads, 0)

    def test_bind_is_independent(self):
        library = types.SimpleNamespace(ccc_turn_index=types.SimpleNamespace(),
                                        ccc_reply_body=types.SimpleNamespace())
        functions = {DIAGNOSTIC: object()}
        event_summary.bind(library, functions, ctypes)
        self.assertEqual(sorted(functions), [BODY, 'ccc_turn_index'])
        self.assertEqual(functions[BODY].argtypes, [ctypes.c_int64] * 3)
        self.assertIs(functions[BODY].restype, ctypes.c_int64)
        functions = {BODY: object()}
        event_summary.bind(types.SimpleNamespace(), functions, ctypes)
        self.assertEqual(functions, {})


if __name__ == '__main__':
    unittest.main()
