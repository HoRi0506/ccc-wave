"""Tests for Codex fork accounting without real provider dependencies."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import importlib
import json
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import fork_usage as accounting

PARENT = '11111111-1111-4111-8111-111111111111'
CHILD = '22222222-2222-4222-8222-222222222222'
ROLE = dict(provider='codex', model='gpt-6.1-sol', role='work', effort='high')


def completed(i=15562, c=0, o=5):
    return json.dumps(dict(type='turn.completed', usage=dict(
        input_tokens=i, cached_input_tokens=c, output_tokens=o))).encode()


def malformed():
    rows = [b'{', b'\xff', b'', b'\n', b'{}', completed() + b'\n' + completed(),
            completed() + b'\n{', b'{"type":"other","value":NaN}\n' + completed()]
    usages = [None, [], {}, dict(input_tokens=1, output_tokens=1)]
    for field in accounting._FIELDS:
        for value in (True, False, -1, 1.5, '1', None):
            usage = dict(input_tokens=2, cached_input_tokens=0, output_tokens=1)
            usage[field] = value
            usages.append(usage)
    usages.append(dict(input_tokens=1, cached_input_tokens=2, output_tokens=1))
    rows.extend(json.dumps(dict(type='turn.completed', usage=u)).encode() for u in usages)
    return rows


@contextmanager
def invoke_modules(raw, result=(CHILD, {})):
    api = SimpleNamespace(
        WORKER=ROLE['model'], executable=mock.Mock(return_value='codex-test'),
        execute=mock.Mock(return_value=raw), heartbeat=mock.Mock(return_value='pulse'),
        parse_codex=mock.Mock(return_value=result))
    usage = SimpleNamespace(observe=mock.Mock())
    monitor = SimpleNamespace(check=mock.Mock())
    with mock.patch.dict(sys.modules, {'cgo_peer': api, 'cgo_usage': usage,
                                       'failure_signal': monitor}):
        sys.modules.pop('codex_fork', None)
        module = importlib.import_module('codex_fork')
        yield module, api, usage, monitor


class ForkUsageTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(accounting._parents, {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_initial_identity_and_example(self):
        text = '\n{"type":"other","text":"\u2028\u0085"}\n'.encode()
        raw = text + completed() + b'\n\n'
        self.assertIs(accounting.incremental(raw, '345', None), raw)
        self.assertEqual(list(accounting._parents),
                         [hashlib.sha256(b'345').hexdigest()])
        result = accounting.incremental(text + completed(31152, 14592, 10), '456', '345')
        self.assertEqual(json.loads(result), dict(type='turn.completed', usage=dict(
            input_tokens=15590, cached_input_tokens=14592, output_tokens=5)))
        self.assertIsNone(accounting.incremental(completed(31152, 14592, 10), '789', '345'))
        self.assertIsNone(accounting.incremental(completed(40000, 15000, 11), '890', '456'))
        zero = completed(0, 0, 0)
        self.assertIs(accounting.incremental(zero, 'zero', None), zero)
        extra = b'{"type":"turn.completed","usage":{"input_tokens":1,"cached_input_tokens":0,"output_tokens":1,"extra":true},"extra":[]}'
        self.assertIs(accounting.incremental(extra, 'extra', None), extra)

    def test_malformed_initial_removes_existing_baseline(self):
        for raw in malformed():
            with self.subTest(raw=raw):
                accounting.incremental(completed(), 'parent', None)
                self.assertIsNone(accounting.incremental(raw, 'parent', None))
                self.assertIsNone(accounting.incremental(completed(16000, 0, 6), 'child', 'parent'))

    def test_malformed_fork_consumes_parent(self):
        for raw in malformed():
            with self.subTest(raw=raw):
                accounting.incremental(completed(), 'parent', None)
                self.assertIsNone(accounting.incremental(raw, 'child', 'parent'))
                self.assertIsNone(accounting.incremental(completed(16000, 0, 6), 'next', 'parent'))

    def test_delta_violations_and_missing_parent(self):
        for values in ((10, 4, 4), (11, 4, 3), (9, 4, 4),
                       (11, 4, 2), (12, 3, 4), (12, 7, 4)):
            with self.subTest(values=values):
                accounting.incremental(completed(10, 4, 3), 'parent', None)
                self.assertIsNone(accounting.incremental(completed(*values), 'child', 'parent'))
                self.assertIsNone(accounting.incremental(completed(20, 5, 6), 'next', 'parent'))
        self.assertIsNone(accounting.incremental(completed(), 'child', 'missing'))

    def test_expiry_and_refresh(self):
        with mock.patch.object(accounting.time, 'monotonic', return_value=0) as clock:
            accounting.incremental(completed(), 'a', None)
            accounting.incremental(completed(), 'b', None)
            accounting.incremental(completed(), 'refresh', None)
            clock.return_value = 899
            self.assertIsNotNone(accounting.incremental(completed(16000, 0, 6), 'child', 'a'))
            accounting.incremental(completed(20, 2, 3), 'refresh', None)
            clock.return_value = 900
            self.assertIsNone(accounting.incremental(completed(16000, 0, 6), 'child', 'b'))
            result = accounting.incremental(completed(21, 2, 4), 'child', 'refresh')
            self.assertEqual(json.loads(result)['usage']['input_tokens'], 1)

    def test_eviction_refreshes_insertion_order(self):
        with mock.patch.object(accounting.time, 'monotonic', return_value=0):
            for number in range(64):
                accounting.incremental(completed(1, 0, 1), str(number), None)
            accounting.incremental(completed(2, 0, 2), '0', None)
            accounting.incremental(completed(1, 0, 1), '64', None)
            self.assertEqual(len(accounting._parents), 64)
            self.assertIsNone(accounting.incremental(completed(4, 0, 3), 'child', '1'))
            result = accounting.incremental(completed(4, 0, 3), 'child', '0')
            self.assertEqual(json.loads(result)['usage']['input_tokens'], 2)

    def test_concurrent_consumption(self):
        accounting.incremental(completed(), 'parent', None)
        barrier = threading.Barrier(8)

        def consume(number):
            barrier.wait()
            return accounting.incremental(completed(16000, 0, 6), str(number), 'parent')

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(consume, range(8)))
        self.assertEqual(sum(result is not None for result in results), 1)


class InvokeTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(accounting._parents, {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_initial_observes_original_bytes(self):
        raw = completed()
        with invoke_modules(raw) as (module, api, usage, monitor):
            self.assertEqual(module.invoke({}, ROLE, b'prompt', lambda: False, '/private'), (CHILD, {}))
            self.assertIs(api.parse_codex.call_args.args[0], raw)
            self.assertIs(usage.observe.call_args.args[1], raw)
            monitor.check.assert_called_once_with(raw)
            self.assertEqual(api.execute.call_args.args[0], [
                'codex-test', 'exec', '--sandbox', 'read-only', '--ignore-user-config',
                '--skip-git-repo-check', '-m', ROLE['model'], '-c',
                'model_reasoning_effort="high"', '--json', '-'])

    def test_fork_parser_bytes_order_and_delta(self):
        accounting.incremental(completed(), PARENT, None)
        raw = completed(31152, 14592, 10)
        original = accounting.incremental
        with invoke_modules(raw) as (module, api, usage, monitor):
            def incremental(*args):
                monitor.check.assert_called_once_with(raw)
                api.parse_codex.assert_called_once_with(raw)
                usage.observe.assert_not_called()
                return original(*args)

            with mock.patch.object(accounting, 'incremental', side_effect=incremental) as counter:
                stopped = lambda: False
                self.assertEqual(module.invoke({}, ROLE, b'prompt', stopped, '/private', PARENT), (CHILD, {}))
                counter.assert_called_once_with(raw, CHILD, PARENT)
            self.assertIs(api.parse_codex.call_args.args[0], raw)
            self.assertEqual(json.loads(usage.observe.call_args.args[1])['usage'], dict(
                input_tokens=15590, cached_input_tokens=14592, output_tokens=5))
            self.assertEqual(api.execute.call_args.args[0], [
                'codex-test', 'exec', '--sandbox', 'read-only', 'fork', '--ephemeral',
                '--ignore-user-config', '--skip-git-repo-check', '-m', ROLE['model'],
                '-c', 'model_reasoning_effort="high"', '--json', PARENT, '-'])
            self.assertEqual(api.execute.call_args.args[1:], ('prompt', '/private'))
            self.assertIs(api.execute.call_args.kwargs['cancelled'], stopped)
            self.assertEqual(api.execute.call_args.kwargs['progress'], 'pulse')

    def test_none_never_observes_or_rejects_reply(self):
        for raw, parent in ((completed(), PARENT), (b'{', None)):
            with invoke_modules(raw) as (module, api, usage, monitor):
                self.assertEqual(module.invoke({}, ROLE, b'p', lambda: False, '/private', parent), (CHILD, {}))
                usage.observe.assert_not_called()
                self.assertIs(api.parse_codex.call_args.args[0], raw)

    def test_failure_and_reply_guards_precede_accounting(self):
        cases = [('parse', (CHILD, {})), ('session', ('invalid', {})),
                 ('same', (PARENT, {})), ('reply', (CHILD, [])), ('monitor', (CHILD, {}))]
        for kind, result in cases:
            with self.subTest(kind=kind), invoke_modules(completed(), result) as (module, api, usage, monitor):
                if kind == 'parse':
                    api.parse_codex.side_effect = ValueError('rejected')
                if kind == 'monitor':
                    monitor.check.side_effect = ValueError('rejected')
                with mock.patch.object(accounting, 'incremental') as counter:
                    with self.assertRaises(ValueError):
                        module.invoke({}, ROLE, b'p', lambda: False, '/private', PARENT)
                    counter.assert_not_called()
                    usage.observe.assert_not_called()
                if kind == 'monitor':
                    api.parse_codex.assert_not_called()

    def test_scoped_imports_restored_on_exception(self):
        sentinel = object()
        with mock.patch.dict(sys.modules, {'codex_fork': sentinel}):
            before = {key: sys.modules.get(key) for key in
                      ('codex_fork', 'cgo_peer', 'cgo_usage', 'failure_signal')}
            with self.assertRaises(RuntimeError):
                with invoke_modules(completed()):
                    raise RuntimeError('scope exit')
            for key, value in before.items():
                self.assertIs(sys.modules.get(key), value)
