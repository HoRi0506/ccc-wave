"""Behavioral fixtures; integration tests exercise the real bundle separately."""
import importlib.util
import itertools
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import light_workers

PEER = 'payload/scripts/cgo_peer.py'
USAGE = 'payload/scripts/cgo_usage.py'
CODEX = b"model in (WORKER, 'gpt-6.2-sol')"
CLAUDE = b'model == REVIEWER'
MODELS = b"('gpt-6.1-sol','gpt-6.2-sol', REVIEWER)"
PEER_SOURCE = b"""WORKER = 'gpt-6.1-sol'
REVIEWER = 'reviewer'

def evaluate(role):
    model = role['model']
    if model in (WORKER, 'gpt-6.2-sol'):
        if role['provider'] != 'codex':
            raise ValueError('codex provider')
    elif model == REVIEWER:
        if role['provider'] != 'claude':
            raise ValueError('claude provider')
    else:
        raise ValueError('unsupported provider')
    schema = 'worker' if model in (WORKER, 'gpt-6.2-sol') else 'reviewer'
    parsed = 'worker' if model in (WORKER, 'gpt-6.2-sol') else 'reviewer'
    return schema, parsed
"""


def fixture():
    return {PEER: (PEER_SOURCE, 0o640),
            USAGE: (b"REVIEWER = 'reviewer'\nMODELS = " + MODELS + b'\n', 0o700),
            'unrelated': (b'unchanged', 0o444)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def repair_module():
    path = (Path(__file__).resolve().parents[3]
            / 'wave/execution/review/repair/repair_transport.py')
    spec = importlib.util.spec_from_file_location('light_worker_repair_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LightWorkersTests(unittest.TestCase):
    def test_twice_preserves_modes_and_original_boundaries(self):
        items = fixture()
        light_workers.apply(items)
        once = items.copy()
        light_workers.apply(items)
        self.assertEqual(items, once)
        self.assertEqual(set(items), set(fixture()))
        for key, (_, mode) in fixture().items():
            self.assertEqual(items[key][1], mode)
        self.assertEqual(items['unrelated'], fixture()['unrelated'])
        self.assertEqual(items[PEER][0].count(CODEX), 3)
        self.assertEqual(items[PEER][0].count(CLAUDE), 1)
        self.assertEqual(items[USAGE][0].count(MODELS), 1)
        namespace = {}
        exec(items[USAGE][0], namespace)
        self.assertEqual(namespace['MODELS'],
                         ('gpt-6.1-sol', 'gpt-6.2-sol', 'reviewer',
                          'gpt-6.1-terra', 'claude-sonnet-5-6'))

    def test_role_matrix(self):
        items = fixture()
        light_workers.apply(items)
        namespace = {}
        exec(items[PEER][0], namespace)
        evaluate = namespace['evaluate']
        for model, provider, effort in (
                ('gpt-6.1-terra', 'codex', 'high'),
                ('claude-sonnet-5-6', 'claude', 'medium')):
            for kind, selected_provider, selected_effort in itertools.product(
                    ('work', 'worker', 'review', None),
                    ('codex', 'claude', None), ('high', 'medium', 'low', None)):
                role = dict(model=model, role=kind, provider=selected_provider,
                            effort=selected_effort, display='work')
                with self.subTest(role=role):
                    if (kind, selected_provider, selected_effort) == ('work', provider, effort):
                        branch = 'worker' if provider == 'codex' else 'reviewer'
                        self.assertEqual(evaluate(role), (branch, branch))
                    else:
                        with self.assertRaises(ValueError):
                            evaluate(role)
            role = dict(model=model, provider=provider, effort=effort, display='work')
            with self.assertRaises(ValueError):
                evaluate(role)
        for model, provider in (('gpt-6.1-sol', 'codex'), ('gpt-6.2-sol', 'codex'),
                                ('reviewer', 'claude')):
            role = dict(model=model, provider=provider, role='review', effort='high')
            branch = 'reviewer' if provider == 'claude' else 'worker'
            self.assertEqual(evaluate(role), (branch, branch))
            role['provider'] = 'claude' if provider == 'codex' else 'codex'
            with self.assertRaises(ValueError):
                evaluate(role)

    def test_missing_payload_rejected_without_mutation(self):
        for key in (PEER, USAGE):
            items = fixture()
            del items[key]
            before = items.copy()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'missing'):
                light_workers.apply(items)
            self.assertEqual(items, before)

    def test_wrong_counts_rejected_without_mutation(self):
        for key, needle in ((PEER, CODEX), (PEER, CLAUDE), (USAGE, MODELS)):
            for extra in (False, True):
                items = fixture()
                body, mode = items[key]
                body = body + b'\n' + needle if extra else body.replace(needle, b'False', 1)
                items[key] = body, mode
                before = items.copy()
                with self.subTest(key=key, needle=needle, extra=extra):
                    with self.assertRaisesRegex(ValueError, 'boundary'):
                        light_workers.apply(items)
                    self.assertEqual(items, before)

    def test_partial_predicate_rejected_without_mutation(self):
        items = fixture()
        light_workers.apply(items)
        body, mode = items[PEER]
        first = body.index(b'(' + CODEX)
        end = body.index(b':\n', first)
        items[PEER] = body[:first] + CODEX + body[end:], mode
        before = items.copy()
        with self.assertRaisesRegex(ValueError, 'partial'):
            light_workers.apply(items)
        self.assertEqual(items, before)


class RepairLightWorkersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repair = repair_module()

    def invoke_role(self, role, changes=None, parent=None):
        def execute(argv, prompt, cwd, **kwargs):
            event = dict(type='result', subtype='success', is_error=False,
                         session_id=argv[argv.index('--session-id') + 1],
                         modelUsage={role['model']: {}}, num_turns=1,
                         result='{"ok":true}')
            event.update(changes or {})
            return json.dumps(event)
        peer = SimpleNamespace(REVIEWER='reviewer', require=require, decode=json.loads,
                               executable=Mock(return_value='claude'),
                               execute=Mock(side_effect=execute), heartbeat=Mock(return_value=None))
        modules = dict(cgo_peer=peer, cgo_usage=SimpleNamespace(observe=Mock()),
                       response_decode=SimpleNamespace(decode=lambda raw, fn: fn(raw)),
                       failure_signal=None, answer_format=None)
        with patch.dict(sys.modules, modules):
            try:
                result = self.repair.invoke(None, role, b'prompt', lambda: False, '.', parent)
            except ValueError:
                if changes is None:
                    peer.execute.assert_not_called()
                raise
        return result, peer.execute.call_args.args[0]

    def test_sonnet_role_matrix(self):
        for kind, provider, effort in itertools.product(
                ('work', 'worker', 'review', None), ('claude', 'codex', None),
                ('medium', 'high', 'low', None)):
            role = dict(model='claude-sonnet-5-6', role=kind, provider=provider,
                        effort=effort, display='work')
            with self.subTest(role=role):
                if (kind, provider, effort) == ('work', 'claude', 'medium'):
                    result, argv = self.invoke_role(role)
                    self.assertTrue(self.repair._is_uuid4(result[0]))
                    self.assertEqual(result[1], {'ok': True})
                    self.assertEqual(argv, self.repair._argv(
                        'claude', role['model'], effort, result[0], None))
                else:
                    with self.assertRaises(ValueError):
                        self.invoke_role(role)
        role = dict(model='claude-sonnet-5-6', provider='claude', effort='medium')
        with self.assertRaises(ValueError):
            self.invoke_role(role)

    def test_existing_reviewer_and_exact_model_usage(self):
        role = dict(model='reviewer', provider='claude', effort='high', role='review')
        self.assertEqual(self.invoke_role(role)[0][1], {'ok': True})
        role.update(model='claude-sonnet-5-6', effort='medium', role='work')
        for usage in ({}, {'reviewer': {}}, {'claude-sonnet-5-6': {}, 'other': {}}):
            with self.subTest(usage=usage), self.assertRaisesRegex(ValueError, 'Claude result'):
                self.invoke_role(role, {'modelUsage': usage})
        for changes in ({'num_turns': 2}, {'is_error': True}, {'subtype': 'error'},
                        {'type': 'message'}, {'session_id': 'invalid'}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'Claude result'):
                self.invoke_role(role, changes)

    def test_isolated_argv_with_parent(self):
        parent = 'd9428888-122b-4e1b-85e1-16f4f1a1be71'
        role = dict(model='claude-sonnet-5-6', provider='claude', effort='medium', role='work')
        result, argv = self.invoke_role(role, parent=parent)
        self.assertEqual(argv, [
            'claude', '-p', '--model', role['model'], '--effort', 'medium', '--tools', '',
            '--strict-mcp-config', '--disable-slash-commands', '--setting-sources', '',
            '--settings', '{"disableAllHooks":true}', '--system-prompt', self.repair.SYSTEM_PROMPT,
            '--resume', parent, '--fork-session', '--no-session-persistence',
            '--session-id', result[0], '--output-format', 'json'])
        with self.assertRaisesRegex(ValueError, 'parent session'):
            self.invoke_role(role, parent='invalid')
