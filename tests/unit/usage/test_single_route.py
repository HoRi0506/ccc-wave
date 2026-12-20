"""Flat-import route checks using Python mocks, without a native library."""

import ctypes
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_USAGE = str(Path(__file__).resolve().parents[3] / "wave" / "usage")
sys.path.insert(0, _USAGE)
try:
    with mock.patch.dict(sys.modules, {"native_metrics": types.SimpleNamespace()}):
        summary = importlib.import_module("event_summary")
        body = importlib.import_module("reply_body")
finally:
    sys.path.remove(_USAGE)


class SingleRouteTests(unittest.TestCase):
    def setUp(self):
        pair = [ctypes.c_char_p, ctypes.c_int64]
        self.diagnostic = self.function(7, pair * 2)
        self.thread = self.function(7, pair)
        self.body = self.function(4, [ctypes.c_int64] * 3)
        self.functions = {"ccc_reply_diagnostic": self.diagnostic,
                          "ccc_reply_thread": self.thread,
                          "ccc_reply_body": self.body}
        self.native = types.SimpleNamespace(
            _ctypes=ctypes, _load=mock.Mock(return_value=self.functions))
        patcher = mock.patch.object(summary, "_native_metrics", self.native)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(summary, "_body", return_value=body)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def function(result, arguments):
        function = mock.Mock(return_value=result)
        function.argtypes = arguments
        function.restype = ctypes.c_int64
        return function

    @staticmethod
    def events(size):
        reasoning = {"type": "item.completed", "item": {"type": "reasoning"}}
        message = {"type": "item.completed",
                   "item": {"type": "agent_message", "text": "answer"}}
        return ([{"type": "thread.started", "thread_id": "a" * 32},
                 {"type": "turn.started"}] +
                [dict(reasoning) for _ in range(size - 4)] +
                [message, {"type": "turn.completed"}])

    @staticmethod
    def packed(size):
        return b'\x01\x02' + b'\x05' * (size - 4) + b'\x06\x03'

    def route(self, events):
        return body.route(events, self.native, summary._reply_function,
                          summary._reply_tag, summary._full_diagnosis)

    def test_route_size_and_header_guards(self):
        for events in ([], self.events(63), self.events(8193),
                       tuple(self.events(64))):
            with self.subTest(size=len(events)):
                self.assertIsNone(self.route(events))
        for index in (0, 1, 63):
            events = self.events(64)
            events[index] = {"type": "invalid"}
            self.assertIsNone(self.route(events))
        self.native._load.assert_not_called()
        self.assertIsNone(summary.diagnose(self.events(8193)))
        self.native._load.assert_not_called()

    def test_compact_boundaries_without_synthesis_or_expected_rescan(self):
        for size in (64, 8192):
            with self.subTest(size=size):
                self.native._load.reset_mock()
                self.thread.reset_mock()
                with mock.patch.object(summary, "bytes", create=True,
                                       side_effect=AssertionError("synthesis")), \
                     mock.patch.object(summary, "_reply_expected",
                                       side_effect=AssertionError("rescan")), \
                     mock.patch.object(summary, "_full_diagnosis",
                                       wraps=summary._full_diagnosis) as full:
                    self.assertEqual(summary.diagnose(self.events(size)),
                                     "codex.answer_json")
                self.assertIs(full.call_args.args[2], True)
                self.native._load.assert_called_once_with()
                self.thread.assert_called_once_with(b'a' * 32, 32)
        self.body.assert_not_called()
        self.diagnostic.assert_not_called()

    def test_public_scan_and_absent_thread_preserve_exact_bytes(self):
        self.functions.pop("ccc_reply_thread")
        for size in (64, 8192):
            events = self.events(size)
            self.assertEqual(body.scan(events, summary._reply_tag),
                             (self.packed(size), 1, size - 3))
            with mock.patch.object(summary, "_reply_expected",
                                   wraps=summary._reply_expected) as expected:
                self.assertEqual(self.route(events), "codex.answer_json")
            expected.assert_called_once_with(self.packed(size))
            self.diagnostic.assert_called_with(
                self.packed(size), size, b'a' * 32, 32)
        self.assertEqual(self.native._load.call_count, 2)
        self.body.assert_not_called()

    def test_public_scan_preserves_message_positions(self):
        for position in (2, 31, 62):
            events = self.events(64)
            events[position], events[62] = events[62], events[position]
            packed = (b'\x01\x02' + b'\x05' * (position - 2) + b'\x06' +
                      b'\x05' * (62 - position) + b'\x03')
            self.assertEqual(body.scan(events, summary._reply_tag), (packed, 1, 61))

    def test_empty_packed_full_regression_and_marker_guard(self):
        self.functions.pop("ccc_reply_thread")
        events = self.events(64)
        self.assertEqual(summary._full_diagnosis(events, self.functions, b''),
                         "codex.answer_json")
        self.diagnostic.assert_called_once_with(self.packed(64), 64, b'a' * 32, 32)
        self.diagnostic.reset_mock()
        self.assertIsNone(summary._full_diagnosis(events, self.functions, True))
        self.diagnostic.assert_not_called()
        self.native._load.assert_not_called()

    def test_callback_order_and_single_load(self):
        events = self.events(64)
        calls = []
        def tag(event, index, size):
            calls.append(("tag", index))
            return summary._reply_tag(event, index, size)
        def reply(functions):
            calls.append(("reply",))
            return summary._reply_function(functions)
        def full(*arguments):
            calls.append(("full", arguments[2]))
            return summary._full_diagnosis(*arguments)
        def load():
            calls.append(("load",))
            return self.functions
        def thread(*arguments):
            calls.append(("thread", arguments))
            return 7
        self.native._load.side_effect = load
        self.thread.side_effect = thread
        self.assertEqual(body.route(events, self.native, reply, tag, full),
                         "codex.answer_json")
        self.assertEqual(calls, [("tag", 0), ("tag", 1), ("tag", 63),
                                 ("load",), ("reply",)] +
                         [("tag", index) for index in range(2, 63)] +
                         [("full", True), ("thread", (b'a' * 32, 32))])
        self.native._load.assert_called_once_with()

    def test_signature_rejection_and_unused_body_signature(self):
        events = self.events(64)
        missing = self.events(64)
        missing[-2] = missing[2]
        for function, sample in ((self.diagnostic, events), (self.thread, events),
                                 (self.body, missing)):
            for attribute, value in (("restype", ctypes.c_int), ("argtypes", [])):
                with self.subTest(attribute=attribute), \
                     mock.patch.object(function, attribute, value):
                    self.assertIsNone(self.route(sample))
        self.diagnostic.assert_not_called()
        self.thread.assert_not_called()
        self.body.assert_not_called()
        with mock.patch.object(self.body, "argtypes", []):
            self.assertEqual(self.route(events), "codex.answer_json")

    def test_error_precedence_and_exact_body_counts(self):
        self.thread.argtypes = []
        for case, counts, result in (("missing", (61, 61, 0), 4),
                                     ("multiple", (61, 59, 2), 5),
                                     ("invalid_first", (61, 0, 0), 3),
                                     ("invalid_after", (61, 0, 2), 3)):
            with self.subTest(case=case):
                events = self.events(64)
                events[0]["thread_id"] = object()
                if case == "missing":
                    events[-2] = events[2]
                elif case == "multiple":
                    events[2] = events[-2]
                elif case == "invalid_first":
                    events[2] = None
                else:
                    events[2] = events[3] = events[-2]
                    events[4] = None
                self.body.reset_mock()
                self.body.return_value = result
                with mock.patch.object(summary, "_full_diagnosis",
                                       side_effect=AssertionError("full")):
                    self.assertEqual(summary.diagnose(events), body._LABELS[result])
                self.body.assert_called_once_with(*counts)
        self.thread.assert_not_called()
        self.diagnostic.assert_not_called()

    def test_missing_exports_keep_full_path(self):
        for name in ("ccc_reply_body", "ccc_reply_diagnostic"):
            with self.subTest(name=name):
                function = self.functions.pop(name)
                with mock.patch.object(summary, "_full_diagnosis",
                                       wraps=summary._full_diagnosis) as full:
                    result = self.route(self.events(64))
                self.assertEqual(len(full.call_args.args), 2)
                self.assertEqual(result, "codex.answer_json" if name ==
                                 "ccc_reply_body" else None)
                self.functions[name] = function

    def test_thread_arguments_and_checked_native_results(self):
        for value in ("", "A" * 32, "01234567-89ab-cdef-0123-456789abcdef"):
            events = self.events(64)
            events[0]["thread_id"] = value
            self.thread.return_value = 7 if value else 6
            self.assertEqual(self.route(events), "codex.answer_json" if value else
                             "codex.thread_uuid")
            self.thread.assert_called_with(value.encode("ascii"), len(value))
        for result in (True, 0, 6, 8, "7"):
            self.thread.return_value = result
            self.assertIsNone(self.route(self.events(64)))
        missing = self.events(64)
        missing[-2] = missing[2]
        for result in (True, 0, 3, 5, 8):
            self.body.return_value = result
            self.assertIsNone(self.route(missing))

    def test_exceptions_propagate_from_route_and_fall_back_in_facade(self):
        self.native._load.side_effect = RuntimeError("load failed")
        with self.assertRaises(RuntimeError):
            self.route(self.events(64))
        self.assertIsNone(summary.diagnose(self.events(64)))
        self.native._load.side_effect = None
        self.thread.side_effect = RuntimeError("thread failed")
        self.assertIsNone(summary.diagnose(self.events(64)))
