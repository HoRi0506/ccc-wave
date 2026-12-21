"""Opt-in observation of why fork counters were replayed in Python."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import fork_usage

SECRET = 'private-marker'
COUNTS = (10, 2, 1)
NATIVE = (7, 3, 2)  # Differs from COUNTS, so the source of a result is visible.
LOADED = {}


def _turn(input_tokens, cached, output):
    usage = dict(input_tokens=input_tokens, cached_input_tokens=cached,
                 output_tokens=output)
    return json.dumps(dict(type='turn.completed', usage=usage,
                           note=SECRET)).encode('utf-8')


RAW = _turn(*COUNTS)


class _BytesSubclass(bytes):
    pass


@contextlib.contextmanager
def _native(result=NATIVE, load_error=None, parse_error=None, limit=4096):
    metrics = SimpleNamespace(
        _load=Mock(return_value=LOADED, side_effect=load_error))
    parser = SimpleNamespace(
        MAX_BYTES=limit, counts=Mock(return_value=result, side_effect=parse_error))
    with patch.object(fork_usage, 'native_metrics', metrics), \
            patch.object(fork_usage, 'fork_json', parser):
        yield metrics, parser


class ForkObserveTests(unittest.TestCase):
    def check(self, raw, label, expected, replays):
        """Observe one call and compare it with an unobserved call."""
        original = fork_usage._python_counts
        with patch.object(fork_usage, '_python_counts', wraps=original) as python:
            with fork_usage.observe_counts() as counters:
                self.assertEqual(counters, {})
                actual = fork_usage._counts(raw)
            self.assertEqual(python.call_args_list, [call(raw)] * replays)
        self.assertEqual(actual, expected)
        self.assertEqual(counters, {label: 1})
        self.assertIs(type(counters), dict)
        self.assertIs(type(counters[label]), int)
        self.assertNotIn(SECRET, repr(counters))
        self.assertEqual(fork_usage._counts(raw), expected)
        self.assertEqual(counters, {label: 1})

    def test_native_success_skips_python(self):
        with _native() as (metrics, parser):
            with fork_usage.observe_counts():
                self.assertEqual(fork_usage._counts(RAW), NATIVE)
            metrics._load.assert_called_once_with()
            parser.counts.assert_called_once_with(LOADED, RAW)
            self.check(RAW, 'native_success', NATIVE, 0)

    def test_unavailable_precedes_other_checks(self):
        for name in ('native_metrics', 'fork_json'):
            for raw, expected in ((RAW, COUNTS), (b'', None), (SECRET, None)):
                with self.subTest(name=name, raw=raw), _native(), \
                        patch.object(fork_usage, name, None):
                    self.check(raw, 'unavailable', expected, 1)

    def test_unsupported_type_precedes_size(self):
        cases = ((_BytesSubclass(RAW), COUNTS), (_BytesSubclass(b''), None),
                 (bytearray(RAW), None), (SECRET, None), (None, None))
        for raw, expected in cases:
            with self.subTest(kind=type(raw)), _native() as (metrics, _):
                self.check(raw, 'unsupported_type', expected, 1)
                metrics._load.assert_not_called()

    def test_size_boundaries(self):
        for raw, limit, expected in ((b'', 4096, None), (RAW, len(RAW) - 1, COUNTS)):
            with self.subTest(limit=limit), _native(limit=limit) as (metrics, _):
                self.check(raw, 'size', expected, 1)
                metrics._load.assert_not_called()
        with _native(limit=len(RAW)):
            self.check(RAW, 'native_success', NATIVE, 0)

    def test_native_exceptions(self):
        for name in ('load_error', 'parse_error'):
            with self.subTest(name=name), \
                    _native(**{name: OSError(SECRET)}) as (metrics, _):
                with fork_usage.observe_counts():
                    fork_usage._counts(RAW)
                metrics._load.assert_called_once_with()
                self.check(RAW, 'native_exception', COUNTS, 1)

    def test_native_declined(self):
        with _native(result=None) as (metrics, parser):
            with fork_usage.observe_counts():
                fork_usage._counts(RAW)
            metrics._load.assert_called_once_with()
            parser.counts.assert_called_once_with(LOADED, RAW)
            self.check(RAW, 'native_declined', COUNTS, 1)
            self.check(b'{', 'native_declined', None, 1)

    def test_accumulates_by_label(self):
        with _native(), fork_usage.observe_counts() as counters:
            for raw in (RAW, b'', RAW):
                fork_usage._counts(raw)
        self.assertEqual(counters, {'native_success': 2, 'size': 1})

    def test_nested_observers_are_independent(self):
        with _native(), fork_usage.observe_counts() as outer:
            fork_usage._counts(RAW)
            with fork_usage.observe_counts() as inner:
                fork_usage._counts(b'')
            fork_usage._counts(RAW)
        self.assertEqual(outer, {'native_success': 2})
        self.assertEqual(inner, {'size': 1})
        self.assertIsNone(fork_usage._observed.get())

    def test_exception_restores_previous_observer(self):
        with _native(), fork_usage.observe_counts() as outer:
            with self.assertRaises(KeyError):
                with fork_usage.observe_counts() as inner:
                    fork_usage._counts(b'')
                    raise KeyError(SECRET)
            self.assertIs(fork_usage._observed.get(), outer)
            fork_usage._counts(RAW)
        self.assertEqual(inner, {'size': 1})
        self.assertEqual(outer, {'native_success': 1})
        with self.assertRaises(KeyError):
            with fork_usage.observe_counts():
                raise KeyError(SECRET)
        self.assertIsNone(fork_usage._observed.get())

    def test_threads_are_isolated(self):
        barrier = threading.Barrier(2)

        def observed(raw):
            with fork_usage.observe_counts() as counters:
                barrier.wait(10)
                fork_usage._counts(raw)
                barrier.wait(10)
            return counters

        with _native(), fork_usage.observe_counts() as outer, \
                ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(pool.submit(fork_usage._counts, RAW).result(10), NATIVE)
            self.assertEqual(outer, {})
            futures = [pool.submit(observed, raw) for raw in (RAW, b'')]
            results = [future.result(30) for future in futures]
        self.assertEqual(results, [{'native_success': 1}, {'size': 1}])
        self.assertEqual(outer, {})

    def test_tampered_counters_keep_results(self):
        cases = ((NATIVE, 'native_success', NATIVE), (None, 'native_declined', COUNTS))
        for result, label, expected in cases:
            for value in ('x', None, True, 1.5, [], object()):
                with self.subTest(label=label, value=value), _native(result=result), \
                        fork_usage.observe_counts() as counters:
                    counters[label] = value
                    self.assertEqual(fork_usage._counts(RAW), expected)
                    self.assertIs(counters[label], value)

    def test_broken_observer_keeps_results(self):
        broken = (Mock(get=Mock(side_effect=RuntimeError(SECRET))),
                  Mock(get=Mock(return_value=object())))
        for observer in broken:
            for result, expected in ((NATIVE, NATIVE), (None, COUNTS)):
                with self.subTest(result=result), _native(result=result), \
                        patch.object(fork_usage, '_observed', observer):
                    self.assertEqual(fork_usage._counts(RAW), expected)
                    observer.get.assert_called()

    def test_incremental_output_is_unchanged(self):
        child = _turn(15, 4, 3)

        def replay():
            with patch.object(fork_usage, '_parents', OrderedDict()):
                return (fork_usage.incremental(RAW, 'parent', None),
                        fork_usage.incremental(child, 'child', 'parent'))

        with _native(result=None):
            plain = replay()
            with fork_usage.observe_counts() as counters:
                observed = replay()
        self.assertEqual(observed, plain)
        self.assertEqual(plain[0], RAW)
        self.assertEqual(json.loads(plain[1])['usage'], dict(
            input_tokens=5, cached_input_tokens=2, output_tokens=2))
        self.assertEqual(counters, {'native_declined': 2})


if __name__ == '__main__':
    unittest.main()
