"""Generated reply expectation table checks through the flat wave/usage layout."""

import ctypes
import importlib
import itertools
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_USAGE = Path(__file__).resolve().parents[3] / 'wave' / 'usage'
_NAMES = ('reply_patterns', 'event_summary', 'native_metrics')
_MESSAGE = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'x'}}
_EVENTS = [{'type': 'thread.started'}, {'type': 'turn.started'},
           _MESSAGE, dict(_MESSAGE), {'type': 'turn.completed'}]


def _flat_import():
    saved_path = list(sys.path)
    saved = {name: sys.modules.get(name) for name in _NAMES}
    try:
        sys.path.insert(0, str(_USAGE))
        for name in _NAMES:
            sys.modules.pop(name, None)
        return (importlib.import_module('reply_patterns'),
                importlib.import_module('event_summary'))
    finally:
        sys.path[:] = saved_path
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _interiors():
    for size in range(5):
        for interior in itertools.product((5, 6), repeat=size):
            yield interior


def _invalid_interiors():
    for size in range(1, 4):
        for interior in itertools.product((0, 5, 6, 7), repeat=size):
            if sum(tag in (0, 7) for tag in interior) == 1:
                yield interior


def _key(interior):
    return bytes((1, 2) + interior + (3,))


def _want(interior):
    count = interior.count(6)
    return 4 if count == 0 else 7 if count == 1 else 5


class ReplyPatternsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patterns, cls.summary = _flat_import()

    def test_generated_table_matches_independent_counts(self):
        keys = [_key(interior) for interior in _interiors()]
        self.assertEqual(len(keys), 31)
        self.assertEqual(list(self.patterns._PATTERNS)[:31], keys)
        for interior, key in zip(_interiors(), keys):
            with self.subTest(key=key):
                want = _want(interior)
                self.assertEqual(self.patterns._PATTERNS[key], want)
                self.assertEqual(self.patterns.expected(key), want)
                self.assertEqual(self.patterns._reply_expected(key), want)

    def test_generated_invalid_entries_report_three_without_fallback(self):
        keys = [_key(interior) for interior in _invalid_interiors()]
        sizes = [len(key) - 3 for key in keys]
        self.assertEqual((sizes.count(1), sizes.count(2), sizes.count(3)), (2, 8, 24))
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(len(self.patterns._PATTERNS), 65)
        self.assertEqual(list(self.patterns._PATTERNS)[31:], keys)
        original = self.patterns._reply_expected
        with mock.patch.object(self.patterns, '_reply_expected',
                               side_effect=AssertionError('fallback')) as fallback:
            for key in keys:
                with self.subTest(key=key):
                    self.assertEqual(self.patterns._PATTERNS[key], 3)
                    self.assertEqual(original(key), 3)
                    self.assertEqual(self.patterns.expected(key), 3)
        fallback.assert_not_called()

    def test_failed_and_broken_boundaries_use_original_logic(self):
        expected = self.patterns.expected
        for interior in itertools.chain(_interiors(), _invalid_interiors()):
            with self.subTest(interior=interior):
                self.assertEqual(expected(bytes((1, 2) + interior + (4,))), 2)
                self.assertEqual(expected(bytes((1, 2) + interior + (7,))), 1)
                self.assertEqual(expected(bytes((2, 1) + interior + (3,))), 1)
                self.assertEqual(expected(bytes((1, 7) + interior + (3,))), 1)

    def test_invalid_interiors_report_three(self):
        for interior in ((7,), (0,), (5, 7), (6, 4), (5, 6, 3), (6, 6, 6, 1)):
            with self.subTest(interior=interior):
                tags = _key(interior)
                self.assertEqual(self.patterns.expected(tags), 3)

    def test_multiple_errors_and_long_invalid_use_fallback(self):
        original = self.patterns._reply_expected
        for interior in ((0, 7), (7, 0, 5), (0, 0, 0), (5, 5, 5, 0),
                         (7, 6, 6, 6), (5, 5, 5, 5, 7)):
            tags = _key(interior)
            with self.subTest(interior=interior):
                self.assertNotIn(tags, self.patterns._PATTERNS)
                with mock.patch.object(self.patterns, '_reply_expected',
                                       wraps=original) as spy:
                    self.assertEqual(self.patterns.expected(tags), 3)
                spy.assert_called_once_with(tags)

    def test_lengths_outside_table_use_original_logic(self):
        expected = self.patterns.expected
        self.assertEqual(expected(b''), 1)
        self.assertEqual(expected(b'\x01\x02'), 1)
        self.assertEqual(expected(b'\x01\x02\x05\x05\x05\x05\x05\x03'), 4)
        self.assertEqual(expected(b'\x01\x02\x05\x05\x06\x05\x05\x03'), 7)
        self.assertEqual(expected(b'\x01\x02\x06\x05\x06\x05\x05\x03'), 5)
        self.assertEqual(expected(b'\x01\x02\x05\x05\x05\x05\x07\x03'), 3)
        self.assertEqual(expected(b'\x01\x02\x05\x05\x05\x05\x05\x04'), 2)

    def test_only_exact_short_bytes_consult_table(self):
        class Tags(bytes):
            pass

        key = b'\x01\x02\x06\x03'
        bad = b'\x01\x02\x07\x03'
        long = b'\x01\x02\x05\x05\x06\x05\x05\x03'
        short = b'\x01\x02'
        expected = self.patterns.expected
        patch = {key: 99, bad: 99, long: 99, short: 99}
        with mock.patch.dict(self.patterns._PATTERNS, patch):
            self.assertEqual(expected(key), 99)
            self.assertEqual(expected(bad), 99)
            self.assertEqual(expected(Tags(key)), 7)
            self.assertEqual(expected(bytearray(key)), 7)
            self.assertEqual(expected(Tags(bad)), 3)
            self.assertEqual(expected(bytearray(bad)), 3)
            self.assertEqual(expected(long), 7)
            self.assertEqual(expected(short), 1)
        self.assertEqual(expected(key), 7)
        self.assertEqual(expected(bad), 3)

    def test_mutable_inputs_are_evaluated_each_call(self):
        tags = bytearray(b'\x01\x02\x06\x03')
        self.assertEqual(self.patterns.expected(tags), 7)
        tags[2] = 5
        self.assertEqual(self.patterns.expected(tags), 4)
        tags[2] = 0
        self.assertEqual(self.patterns.expected(tags), 3)

    def test_event_summary_uses_generated_expectations(self):
        self.assertIs(self.summary._reply_expected, self.patterns.expected)

    def _diagnose(self, result):
        export = mock.Mock(return_value=result)
        export.argtypes = [ctypes.c_char_p, ctypes.c_int64] * 2
        export.restype = ctypes.c_int64
        native = types.SimpleNamespace(_ctypes=ctypes, _load=lambda: None)
        with mock.patch.object(self.summary, '_native_metrics', native):
            label = self.summary._full_diagnosis(
                _EVENTS, {'ccc_reply_diagnostic': export})
        return label, export

    def test_native_reply_must_match_table(self):
        label, export = self._diagnose(5)
        self.assertEqual(label, 'codex.message_multiple')
        export.assert_called_once_with(b'\x01\x02\x06\x06\x03', 5, b'', 0)
        for wrong in (4, 7, 0, 8, True, None):
            with self.subTest(wrong=wrong):
                self.assertIsNone(self._diagnose(wrong)[0])

    def test_reply_expected_stays_mockable(self):
        with mock.patch.object(self.summary, '_reply_expected', return_value=4):
            self.assertEqual(self._diagnose(4)[0], 'codex.message_missing')
            self.assertIsNone(self._diagnose(5)[0])


if __name__ == '__main__':
    unittest.main()
