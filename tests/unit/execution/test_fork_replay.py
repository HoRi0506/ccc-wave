"""Synthetic replay shared by unit tests and installed-library host checks."""

import builtins
from collections import OrderedDict
from contextlib import ExitStack
import json
import runpy
import unittest
from unittest.mock import patch

import fork_usage
import native_metrics

_FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens')
_MAX = 2 ** 63 - 1


def _turn(counts, compact=False):
    event = dict(type='turn.completed', usage=dict(zip(_FIELDS, counts)))
    if compact:
        return json.dumps(event, separators=(',', ':')).encode('utf-8')
    return b'\n' + json.dumps(event).encode('utf-8') + b'\n\n'


def _pair(name, parent, child, expected):
    raw_parent, raw_child = _turn(parent), _turn(child)
    steps = ((raw_parent, 'p', None), (raw_child, 'c', 'p'),
             (raw_child, 'again', 'p'))
    result = None if expected is None else _turn(expected, compact=True)
    return name, steps, (raw_parent, result, None)


def _cases():
    cases = [
        _pair('valid', (10, 4, 3), (18, 6, 8), (8, 2, 5)),
        _pair('unchanged cache', (10, 4, 3), (18, 4, 8), (8, 0, 5)),
        _pair('i64 max', (0, 0, 0), (_MAX, _MAX, _MAX),
              (_MAX, _MAX, _MAX)),
        _pair('near max', (_MAX - 2, _MAX - 3, _MAX - 4),
              (_MAX, _MAX - 2, _MAX), (2, 1, 4)),
        _pair('huge baseline', (_MAX + 1, 5, _MAX + 1),
              (_MAX + 9, 7, _MAX + 6), (8, 2, 5)),
        _pair('huge delta', (0, 0, 0), (_MAX + 1, 0, _MAX + 1),
              (_MAX + 1, 0, _MAX + 1)),
        _pair('cache decrease', (10, 4, 3), (18, 3, 8), None),
        _pair('excess cache delta', (10, 4, 3), (12, 7, 8), None),
        _pair('no input delta', (10, 4, 3), (10, 4, 8), None),
        _pair('input decrease', (10, 4, 3), (9, 4, 8), None),
        _pair('no output delta', (10, 4, 3), (18, 6, 3), None),
        _pair('output decrease', (10, 4, 3), (18, 6, 2), None),
    ]
    parent, child = _turn((10, 4, 3)), _turn((18, 6, 8))
    bad_inputs = [
        b'{', b'\xff', b'', child + child,
        b'{"type":"turn.completed","usage":null}\n',
        b'{"type":"turn.completed","usage":{"input_tokens":NaN}}\n',
        _turn((18, 19, 8)), _turn((-1, 0, 8)),
        _turn((True, 0, 8)), _turn((18.0, 6, 8)), child.decode('utf-8'),
    ]
    for index, bad in enumerate(bad_inputs):
        cases.append((
            'malformed child %d' % index,
            ((parent, 'p', None), (bad, 'c', 'p'), (child, 'retry', 'p')),
            (parent, None, None)))
        cases.append((
            'malformed replacement %d' % index,
            ((parent, 'p', None), (bad, 'p', None), (child, 'c', 'p')),
            (parent, None, None)))
    cases.append(('missing parent', ((child, 'c', 'missing'),), (None,)))
    decorated = b'{"type":"item.completed"}\n' + parent
    cases.append(('original bytes',
                  ((decorated, 'p', None), (child, 'c', 'p')),
                  (decorated, _turn((8, 2, 5), compact=True))))
    return cases


def _run(steps, functions, times=None):
    clock = {'return_value': 100} if times is None else {'side_effect': times}
    with ExitStack() as stack:
        stack.enter_context(patch.object(fork_usage, '_parents', OrderedDict()))
        stack.enter_context(patch.object(fork_usage, 'native_metrics', native_metrics))
        stack.enter_context(patch.object(fork_usage.time, 'monotonic', **clock))
        stack.enter_context(patch.object(native_metrics, '_load', return_value=functions))
        return tuple(fork_usage.incremental(*step) for step in steps)


def run_replay(functions):
    """Compare fallback and native replays; return actual export invocations.

    Host checks may pass the mapping returned by native_metrics._load().
    Ordinary tests supply a scalar implementation without loading a library.
    """
    check = unittest.TestCase()
    check.assertIsNotNone(functions)
    check.assertIn('ccc_fork_delta', functions)
    function = functions['ccc_fork_delta']
    calls = []

    def invoke(*args):
        calls.append(args)
        return function(*args)

    backed = dict(functions, ccc_fork_delta=invoke)
    for name, steps, expected in _cases():
        fallback = _run(steps, {})
        before = len(calls)
        actual = _run(steps, backed)
        check.assertEqual(fallback, expected, name)
        check.assertEqual(actual, fallback, name)
        if name.startswith('huge'):
            check.assertEqual(len(calls), before, name)
    check.assertTrue(calls, 'replay must invoke the supplied native export')
    check.assertIn((10, 4, 3, 18, 6, 8, 0), calls)
    return calls


def _native_delta(*args):
    parent, child, index = args[:3], args[3:6], args[6]
    if (index not in (0, 1, 2) or any(value < 0 for value in parent + child)
            or parent[1] > parent[0] or child[1] > child[0]):
        return -1
    delta = tuple(value - base for value, base in zip(child, parent))
    if delta[0] <= 0 or delta[2] <= 0 or not 0 <= delta[1] <= delta[0]:
        return -1
    return delta[index]


class ForkReplayTests(unittest.TestCase):
    def test_replay_without_installed_library(self):
        self.assertTrue(run_replay({'ccc_fork_delta': _native_delta}))

    def test_optional_scalar_contract(self):
        self.assertEqual(native_metrics._OPTIONAL_SCALAR_ARITY['ccc_fork_delta'], 7)
        functions = {'ccc_fork_delta': _native_delta}
        with patch.object(native_metrics, '_load', return_value=functions):
            self.assertEqual(native_metrics.call('ccc_fork_delta', 0, 0, 0, 1, 0, 1, 0), 1)
            self.assertEqual(native_metrics.call('ccc_fork_delta', 0), -1)
            self.assertEqual(native_metrics.call('ccc_fork_delta', 0, 0, 0, _MAX + 1, 0, 1, 0), -1)
            self.assertEqual(native_metrics.call('ccc_fork_delta', 0, 0, 0, True, 0, 1, 0), -1)
        with patch.object(native_metrics, '_load', return_value={}):
            self.assertIsNone(native_metrics.call('ccc_fork_delta', 0, 0, 0, 1, 0, 1, 0))

    def test_missing_library_and_export(self):
        for name, steps, expected in _cases():
            for functions in (None, {}):
                with self.subTest(case=name, functions=functions):
                    self.assertEqual(_run(steps, functions), expected)

    def test_incorrect_native_results(self):
        def broken(*args):
            raise RuntimeError('synthetic native failure')

        functions = [broken, lambda *args: 0, lambda *args: -1,
                     lambda *args: _native_delta(*args) + 1,
                     lambda *args: True, lambda *args: None,
                     lambda *args: _MAX + 1]
        for function in functions:
            with self.subTest(function=function):
                run_replay({'ccc_fork_delta': function})

    def test_untrusted_adapter_results(self):
        _, steps, expected = _pair('valid', (10, 4, 3), (18, 6, 8), (8, 2, 5))
        for value in (None, True, 1.0, '8', object(), -1, _MAX + 1):
            with self.subTest(value=value):
                with patch.object(native_metrics, 'call', return_value=value) as call:
                    self.assertEqual(_run(steps, {}), expected)
                    self.assertTrue(call.called)

    def test_parent_expiration_and_capacity(self):
        parent, child = _turn((10, 4, 3)), _turn((18, 6, 8))
        steps = ((parent, 'p', None), (child, 'c', 'p'))
        functions = {'ccc_fork_delta': _native_delta}
        for backend in ({}, functions):
            self.assertEqual(_run(steps, backend, [100, 1000]), (parent, None))
            self.assertEqual(_run(steps, backend, [100, 999]),
                             (parent, _turn((8, 2, 5), compact=True)))
            filled = tuple((parent, 'p%d' % index, None) for index in range(65))
            self.assertEqual(_run(filled + ((child, 'c', 'p0'),), backend),
                             (parent,) * 65 + (None,))

    def test_standalone_without_native_metrics(self):
        original_import = builtins.__import__

        def without_native(name, *args, **kwargs):
            if name == 'native_metrics':
                raise ImportError('synthetic unavailable adapter')
            return original_import(name, *args, **kwargs)

        with patch.object(builtins, '__import__', side_effect=without_native):
            module = runpy.run_path(fork_usage.__file__)
        incremental = module['incremental']
        parent = _turn((10, 4, 3))
        with patch.object(module['time'], 'monotonic', return_value=100):
            self.assertIs(incremental(parent, 'p', None), parent)
            self.assertEqual(incremental(_turn((18, 6, 8)), 'c', 'p'),
                             _turn((8, 2, 5), compact=True))


if __name__ == '__main__':
    unittest.main()
