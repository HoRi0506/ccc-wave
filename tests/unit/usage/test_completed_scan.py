import ctypes
import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_USAGE = Path(__file__).resolve().parents[3] / "wave" / "usage"
_NAMES = ("native_metrics", "reply_patterns", "event_summary", "reply_body")
_MISSING = object()
_UUID = "a" * 32


class CompletedScanTests(unittest.TestCase):
    def setUp(self):
        self.path, self.saved = sys.path[:], {n: sys.modules.get(n, _MISSING) for n in _NAMES}
        self.addCleanup(self.restore)
        for name in _NAMES:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(_USAGE))
        modules = [importlib.import_module(name) for name in _NAMES]
        self.native, _, self.summary, self.body = modules
        self.functions = {}
        self.export("ccc_reply_diagnostic", [ctypes.c_char_p, ctypes.c_int64] * 2,
                    self.diagnostic)
        self.export("ccc_reply_thread", [ctypes.c_char_p, ctypes.c_int64],
                    lambda thread, size: 7 if thread else 6)
        self.export("ccc_reply_body", [ctypes.c_int64] * 3,
                    lambda total, reasoning, messages:
                    3 if reasoning + messages != total else 4 if messages == 0 else 5)
        self.native._ctypes = ctypes
        self.load = self.native._load = mock.Mock(return_value=self.functions)

    def restore(self):
        sys.path[:] = self.path
        for name, previous in self.saved.items():
            sys.modules.pop(name, None)
            if previous is not _MISSING:
                sys.modules[name] = previous

    def export(self, name, arguments, implementation):
        function = mock.Mock(side_effect=implementation)
        function.argtypes, function.restype = arguments, ctypes.c_int64
        self.functions[name] = function

    def diagnostic(self, tags, size, thread, length):
        expected = self.summary._reply_expected(tags)
        return 6 if expected == 7 and not thread else expected

    def events(self, size=64, messages=0, thread=_UUID):
        events = [{"type": "thread.started", "thread_id": thread},
                  {"type": "turn.started"}]
        events.extend({"type": "item.completed", "item": {"type": "reasoning"}}
                      for _ in range(size - 3))
        for index in range(messages):
            events[index + 2] = {"type": "item.completed",
                                 "item": {"type": "agent_message", "text": "ok"}}
        return events + [{"type": "turn.completed"}] if size else []

    def test_fast_path_visits_headers_and_interior_once_and_stops(self):
        original = self.summary._reply_tag
        for stop in (None, 4):
            with self.subTest(stop=stop):
                events = self.events()
                if stop is not None:
                    events[stop] = {}
                calls = []
                def profile(frame, event, arg):
                    if event == "call" and frame.f_code is original.__code__:
                        calls.append(frame.f_locals["index"])
                with mock.patch.object(self.body, "route", side_effect=AssertionError), \
                        mock.patch.object(self.body, "_interior_tag",
                                          wraps=self.body._interior_tag) as interior:
                    previous = sys.getprofile()
                    try:
                        sys.setprofile(profile)
                        result = self.summary.diagnose(events)
                    finally:
                        sys.setprofile(previous)
                self.assertEqual(result, "codex.event" if stop else "codex.message_missing")
                self.assertEqual(calls, [0, 1, 63])
                end = stop + 1 if stop is not None else 63
                self.assertEqual(interior.call_args_list,
                                 [mock.call(events[i]) for i in range(2, end)])
                self.functions["ccc_reply_body"].assert_called_with(
                    61, stop - 2 if stop is not None else 61, 0)

    def test_patched_tag_retains_public_route_and_callback_order(self):
        events = self.events()
        with mock.patch.object(self.summary, "_reply_tag",
                               wraps=self.summary._reply_tag) as tag, \
                mock.patch.object(self.body, "route", wraps=self.body.route) as route, \
                mock.patch.object(self.body, "_route_completed", side_effect=AssertionError), \
                mock.patch.object(self.body, "_interior_tag", side_effect=AssertionError):
            self.assertEqual(self.summary.diagnose(events), "codex.message_missing")
        route.assert_called_once()
        self.assertEqual([call.args[1] for call in tag.call_args_list],
                         [0, 1, 63, 0, 1, 63] + list(range(2, 63)))

    def test_special_boundary_types_cannot_use_fast_path(self):
        class Kind(str):
            pass
        class Event(dict):
            pass
        for position in (0, 1, -1):
            for subclass in (Kind, Event):
                with self.subTest(position=position, subclass=subclass):
                    events = self.events()
                    if subclass is Kind:
                        events[position]["type"] = Kind(events[position]["type"])
                    else:
                        events[position] = Event(events[position])
                    with mock.patch.object(self.body, "_route_completed",
                                           side_effect=AssertionError) as fast, \
                            mock.patch.object(self.body, "route", wraps=self.body.route) as route:
                        result = self.summary.diagnose(events)
                    self.assertEqual(result, "codex.message_missing" if subclass is Kind
                                     else "codex.boundary")
                    self.assertEqual(route.call_count, int(subclass is Kind))
                    fast.assert_not_called()

    def test_boundary_mutation_preserves_growth_limit_and_short_fallback(self):
        for equality, shrink in ((True, False), (False, False), (True, True), (False, True)):
            with self.subTest(equality=equality, shrink=shrink):
                events = self.events()
                self.load.reset_mock()
                def mutate():
                    if shrink:
                        events[2:-1] = events[2:9]
                    else:
                        events[2:2] = [events[2]] * 8936
                class Changing:
                    def __eq__(self, other):
                        events[0]["type"] = "thread.started"
                        mutate()
                        return other == "thread.started"
                if equality:
                    events[0]["type"] = Changing()
                original = self.summary._boundary
                def boundary(current):
                    result = original(current)
                    if not equality:
                        mutate()
                    return result
                with mock.patch.object(self.summary, "_boundary", side_effect=boundary), \
                        mock.patch.object(self.body, "_route_completed",
                                          side_effect=AssertionError) as fast, \
                        mock.patch.object(self.body, "route", wraps=self.body.route) as route:
                    result = self.summary.diagnose(events)
                self.assertEqual(result, "codex.message_missing" if shrink else None)
                self.assertEqual(len(events), 10 if shrink else 9000)
                self.assertIs(type(events[0]["type"]), str)
                self.assertEqual(route.call_count, int(not shrink))
                fast.assert_not_called()
                self.assertEqual(self.load.call_count, int(shrink))

    def test_old_helper_and_libraries_preserve_labels_compact_and_uuid(self):
        exports = self.functions.copy()
        cases = ((0, _UUID, "codex.message_missing"), (2, _UUID, "codex.message_multiple"),
                 (1, _UUID, "codex.answer_json"), (1, "", "codex.thread_uuid"),
                 (1, "bad", None))
        for messages, thread, expected in cases:
            with self.subTest(messages=messages, thread=thread):
                events = self.events(messages=messages, thread=thread)
                self.functions.update(exports)
                with mock.patch.object(self.summary, "_full_diagnosis",
                                       wraps=self.summary._full_diagnosis) as full:
                    self.assertEqual(self.summary.diagnose(events), expected)
                if messages == 1:
                    self.assertIs(full.call_args.args[2], True)
                old = SimpleNamespace(route=self.body.route)
                with mock.patch.object(self.summary, "_body", return_value=old):
                    self.assertEqual(self.summary.diagnose(events), expected)
                self.functions.pop("ccc_reply_thread")
                self.assertEqual(self.summary.diagnose(events), expected)
                self.functions.pop("ccc_reply_body")
                self.assertEqual(self.summary.diagnose(events), expected)

    def test_empty_short_maximum_and_oversized_inputs(self):
        for size in (0, 63, 64, 8192, 8193):
            with self.subTest(size=size), mock.patch.object(
                    self.body, "_route_completed", wraps=self.body._route_completed) as fast:
                self.load.reset_mock()
                expected = "codex.message_missing" if 0 < size <= 8192 else None
                self.assertEqual(self.summary.diagnose(self.events(size)), expected)
                self.assertEqual(fast.call_count, int(64 <= size <= 8192))
                if size in (0, 8193):
                    self.load.assert_not_called()
        self.assertIsNone(self.summary.diagnose(tuple(self.events())))

    def test_public_scan_keeps_callbacks_none_and_legacy_bytes(self):
        for stop in (None, 5):
            events = self.events(messages=1)
            if stop is not None:
                events[stop] = {}
            calls = []
            def tag(event, index, size):
                calls.append(index)
                return self.summary._reply_tag(event, index, size)
            with mock.patch.object(self.body, "bytes", create=True, side_effect=AssertionError), \
                    mock.patch.object(self.body, "bytearray", create=True,
                                      side_effect=AssertionError), \
                    mock.patch.object(self.body, "_interior_tag", side_effect=AssertionError):
                result = self.body.scan(events, tag)
            self.assertEqual(calls, list(range(2, stop + 1 if stop is not None else 63)))
            expected = (None, 1, 3) if stop else (
                b'\x01\x02\x06' + b'\x05' * 60 + b'\x03', 1, 61)
            self.assertEqual(result, expected)
        self.assertEqual(self.body.scan([], None), (None, 0, -3))
        with self.assertRaises(TypeError):
            self.body.scan(self.events(), None)
        with self.assertRaises(TypeError):
            self.body.route(self.events(), self.native, self.summary._reply_function,
                            None, self.summary._full_diagnosis)

    def test_public_route_uses_size_before_header_callback_shrinks_list(self):
        events = self.events()
        calls = []
        def tag(event, index, size):
            calls.append((index, size))
            if index == 0:
                events[2:-1] = events[2:9]
            return self.summary._reply_tag(event, index, size)
        with mock.patch.object(self.body, "_interior_tag", side_effect=AssertionError):
            result = self.body.route(events, self.native, self.summary._reply_function,
                                     tag, self.summary._full_diagnosis)
        self.assertEqual(len(events), 10)
        self.assertEqual(result, "codex.event")
        self.functions["ccc_reply_body"].assert_called_once_with(61, 7, 0)
        self.assertEqual(calls, [(0, 64), (1, 64), (63, 64)]
                         + [(index, 10) for index in range(2, 9)])
        self.load.assert_called_once_with()

    def test_optional_failures_keep_fallback(self):
        events = self.events()
        with mock.patch.object(self.summary, "_body", return_value=None):
            self.assertEqual(self.summary.diagnose(events), "codex.message_missing")
        with mock.patch.object(self.summary, "_native_metrics", None):
            self.assertIsNone(self.summary.diagnose(events))
        with mock.patch.object(self.load, "side_effect", RuntimeError("unavailable")):
            self.assertIsNone(self.summary.diagnose(events))
        with mock.patch.object(self.load, "return_value", None):
            self.assertIsNone(self.summary.diagnose(events))
        self.functions["ccc_reply_body"].restype = None
        self.assertIsNone(self.summary.diagnose(events))
