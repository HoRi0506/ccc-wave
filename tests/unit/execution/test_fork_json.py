"""Unit tests for the optional native ccc_fork_json fast path."""

import ctypes
import json
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    import fork_json
except ImportError:  # pragma: no cover - outside the flattened layout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'wave' / 'usage'))
    import fork_json
import fork_usage
import native_metrics

VALID = (b'{"type":"turn.completed","usage":{"input_tokens":10,'
         b'"cached_input_tokens":4,"output_tokens":3}}\n')
PY = (10, 4, 3)
UNSUPPORTED = (-1, -1, -1)


class FakeExport:
    """Stand-in for a ctypes export; bind() configures its signature."""

    def __init__(self, *replies, error=None, log=None):
        self.argtypes = self.restype = None
        self.replies, self.error, self.log, self.calls = list(replies), error, log, []

    def __call__(self, size, data):
        self.calls.append((size, data))
        if self.log is not None:
            self.log.append('native')
        if self.error is not None:
            raise self.error
        reply = self.replies.pop(0)
        return self.restype(*reply) if type(reply) is tuple else reply


def bound(*replies, error=None, log=None):
    fake = FakeExport(*replies, error=error, log=log)
    functions = {}
    fork_json.bind(types.SimpleNamespace(ccc_fork_json=fake), functions, ctypes)
    return fake, functions


class ForkJsonTest(unittest.TestCase):
    def setUp(self):
        self.assertIs(fork_usage.native_metrics, native_metrics)
        self.assertIs(fork_usage.fork_json, fork_json)
        self.log = []

    def counts(self, functions, raw):
        python = fork_usage._python_counts

        def spy(value):
            self.log.append('python')
            return python(value)

        with mock.patch.object(native_metrics, '_load', return_value=functions):
            with mock.patch.object(fork_usage, '_python_counts', spy):
                return fork_usage._counts(raw)

    def check(self, functions, raw, expected, log):
        self.log.clear()
        self.assertEqual(self.counts(functions, raw), expected)
        self.assertEqual(self.log, log)

    def test_bind_installs_exact_signature(self):
        fake, functions = bound()
        self.assertIs(functions[fork_json.NAME], fake)
        self.assertEqual(fake.argtypes, [ctypes.c_int64, ctypes.c_char_p])
        self.assertIs(fake.restype, fork_json.ForkJsonReply)
        self.assertTrue(fork_json._LAYOUT_OK)
        self.assertEqual(ctypes.sizeof(fork_json.ForkJsonReply), 24)
        self.assertEqual([name for name, _ in fork_json.ForkJsonReply._fields_],
                         ['input', 'cached', 'output'])
        empty = {}
        fork_json.bind(types.SimpleNamespace(), empty, ctypes)
        fork_json.bind(types.SimpleNamespace(ccc_fork_json=fake), empty, None)
        self.assertEqual(empty, {})

    def test_native_metrics_registration_is_independent(self):
        fake, functions = FakeExport(), {}
        native_metrics._bind_fork_json(types.SimpleNamespace(ccc_fork_json=fake), functions)
        self.assertIs(functions[fork_json.NAME], fake)

        def broken(library, functions, module):
            functions[fork_json.NAME] = fake
            raise RuntimeError('bind failed')

        functions = {'ccc_sum': fake}
        with mock.patch.object(fork_json, 'bind', broken):
            native_metrics._bind_fork_json(types.SimpleNamespace(), functions)
        self.assertEqual(functions, {'ccc_sum': fake})
        fake, functions = bound((1, 0, 1))
        with mock.patch.object(native_metrics, '_load', return_value=functions):
            self.assertIsNone(native_metrics.call(fork_json.NAME, 1, 0))
        self.assertEqual(fake.calls, [])

    def test_fast_path_skips_python_json(self):
        fake, functions = bound(PY, log=self.log)
        with mock.patch.object(fork_usage.json, 'loads', side_effect=AssertionError):
            result = self.counts(functions, VALID)
        self.assertEqual(result, PY)
        self.assertTrue(type(result) is tuple and all(type(v) is int for v in result))
        self.assertEqual(fake.calls, [(len(VALID), VALID)])
        self.assertIs(fake.calls[0][1], VALID)
        self.assertEqual(self.log, ['native'])

    def test_each_call_consumes_its_own_reply(self):
        first = fork_json.ForkJsonReply(7, 2, 1)
        fake, functions = bound(first, (9, 9, 4))
        result = self.counts(functions, VALID)
        first.input = 99
        self.assertEqual(result, (7, 2, 1))
        self.assertEqual(self.counts(functions, VALID + b'\n'), (9, 9, 4))
        self.assertEqual([size for size, _ in fake.calls], [len(VALID), len(VALID) + 1])
        self.assertEqual(fake.replies, [])

    def test_invalid_replies_and_exceptions_fall_back(self):
        class Other(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int64) for name in ('input', 'cached', 'output')]

        class Sub(fork_json.ForkJsonReply):
            pass

        for reply in (UNSUPPORTED, (5, -1, 3), (-2, 0, 0), (3, 4, 1), (1, 0, 1, 0),
                      Other(1, 0, 1), Sub(1, 0, 1), 7, None):
            with self.subTest(reply=reply):
                self.check(bound(reply, log=self.log)[1], VALID, PY, ['native', 'python'])
        functions = bound(error=OSError('native failed'), log=self.log)[1]
        self.check(functions, VALID, PY, ['native', 'python'])
        with mock.patch.object(native_metrics, '_load', side_effect=RuntimeError('load')):
            self.assertEqual(fork_usage._counts(VALID), PY)

    def test_altered_signature_or_missing_native_skip_call(self):
        for attribute, value in (('restype', ctypes.c_int64), ('restype', None),
                                 ('argtypes', [ctypes.c_int64, ctypes.c_void_p]),
                                 ('argtypes', [ctypes.c_int64]), ('argtypes', None)):
            with self.subTest(attribute=attribute, value=value):
                fake, functions = bound((1, 0, 1), log=self.log)
                setattr(fake, attribute, value)
                self.check(functions, VALID, PY, ['python'])
                self.assertEqual(fake.calls, [])
        for functions in (None, {}, {'ccc_sum': object()}, []):
            with self.subTest(functions=functions):
                self.check(functions, VALID, PY, ['python'])
        fake, functions = bound((1, 0, 1), log=self.log)
        for name, target in (('native_metrics', fork_usage), ('fork_json', fork_usage),
                             ('_LAYOUT_OK', fork_json)):
            with self.subTest(name=name), mock.patch.object(target, name, None):
                self.check(functions, VALID, PY, ['python'])
        self.assertEqual(fake.calls, [])

    def test_embedded_nul_passes_exact_bytes(self):
        raw = VALID + b'\x00\n'
        fake, functions = bound(PY, UNSUPPORTED, log=self.log)
        self.check(functions, raw, PY, ['native'])
        self.check(functions, raw, None, ['native', 'python'])
        self.assertEqual(fake.calls, [(len(raw), raw)] * 2)

    def test_fake_length_subclass_and_non_bytes_skip_native(self):
        class Liar(bytes):
            def __len__(self):
                return 3

        fake, functions = bound((1, 0, 1), log=self.log)
        self.check(functions, Liar(VALID), PY, ['python'])
        self.assertIsNone(fork_json.counts(functions, Liar(VALID)))
        for raw in (bytearray(VALID), memoryview(VALID), VALID.decode(), None):
            with self.subTest(kind=type(raw).__name__):
                self.check(functions, raw, None, ['python'])
        self.assertEqual(fake.calls, [])

    def test_size_bounds(self):
        fake, functions = bound(UNSUPPORTED, (1, 0, 1), log=self.log)
        self.check(functions, b'', None, ['python'])
        self.check(functions, b'\n', None, ['native', 'python'])
        top = b' ' * (fork_json.MAX_BYTES - 1) + b'\n'
        self.check(functions, top, (1, 0, 1), ['native'])
        self.check(functions, top + b' ', None, ['python'])
        self.assertEqual([size for size, _ in fake.calls], [1, fork_json.MAX_BYTES])

    def test_malformed_lines_and_huge_ints_match_python(self):
        usage = (b'{"type":"turn.completed","usage":{"input_tokens":%s,'
                 b'"cached_input_tokens":%s,"output_tokens":%s}}')
        samples = (b'{"type":', b'not json\n', b'\xff\n', VALID + VALID,
                   usage % (b'NaN', b'0', b'1'), usage % (b'1', b'2', b'1'),
                   b'{"type":"turn.completed","usage":[]}',
                   b'[1]\n' + b'[' * 100000 + b'\n')
        for raw in samples:
            with self.subTest(raw=raw[:40]):
                self.check(bound(UNSUPPORTED, log=self.log)[1], raw, None,
                           ['native', 'python'])
                self.assertIsNone(fork_usage._python_counts(raw))
        huge = usage % (b'%d' % 10 ** 30, b'1', b'%d' % 2 ** 63)
        self.check(bound(UNSUPPORTED, log=self.log)[1], huge, (10 ** 30, 1, 2 ** 63),
                   ['native', 'python'])

    def test_concurrent_calls_are_independent(self):
        expected = [(n + 1, 0, n + 1) for n in range(8)]
        fake, functions = bound(*expected)
        results = []
        with mock.patch.object(native_metrics, '_load', return_value=functions):
            threads = [threading.Thread(
                target=lambda: results.append(fork_usage._counts(VALID)))
                for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(sorted(results), expected)
        self.assertEqual(fake.calls, [(len(VALID), VALID)] * 8)

    def test_incremental_uses_native_counts(self):
        def clear():
            with fork_usage._lock:
                fork_usage._parents.clear()

        clear()
        self.addCleanup(clear)
        fake, functions = bound((100, 40, 10), (150, 60, 25))
        with mock.patch.object(native_metrics, '_load', return_value=functions):
            self.assertIs(fork_usage.incremental(VALID, 'parent-session', None), VALID)
            delta = fork_usage.incremental(VALID, 'child', 'parent-session')
        self.assertEqual(json.loads(delta), {
            'type': 'turn.completed',
            'usage': {'input_tokens': 50, 'cached_input_tokens': 20,
                      'output_tokens': 15}})
        self.assertEqual(len(fake.calls), 2)


if __name__ == '__main__':
    unittest.main()
