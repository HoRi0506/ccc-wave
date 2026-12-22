"""Review forks for both providers, driven through a fake cgo_peer."""
import importlib
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

EXECUTION = Path(__file__).resolve().parents[3] / 'wave' / 'execution'
PATHS = [str(EXECUTION / 'review' / 'repair'), str(EXECUTION)]
ROLES = {'claude': ('claude-opus-5-6', 'high'), 'codex': ('gpt-6.1-sol', 'xhigh')}
FLAGS = {'CCC_CLAUDE_REVIEW_FORK': '1', 'CCC_CODEX_REVIEW_FORK': '1'}
REVISE = {'verdict': 'revise', 'findings': ['fix it']}


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Peers:
    def __init__(self):
        self.lock, self.pins, self.current = threading.Lock(), {'cli': 'pin'}, 0
        self.repair_answers, self.assignment = True, 'assigned'

    def turn(self, stage, lane):
        return self.current


class ReviewSessionTest(unittest.TestCase):
    def setUp(self):
        peer = SimpleNamespace(
            REVIEWER='claude-opus-5-6', WORKER='gpt-6.1-sol', require=require,
            decode=json.loads, parse_codex=json.loads, execute=self.execute,
            executable=lambda bundle, provider: provider, heartbeat=lambda role: None)
        fakes = dict(
            cgo_peer=peer, cgo_usage=SimpleNamespace(observe=lambda *a: None),
            fork_usage=SimpleNamespace(incremental=lambda *a: None),
            worker_delta=SimpleNamespace(dispatch=lambda *a: a[-1](*a[-2])),
            response_decode=None, answer_format=None, failure_signal=None)
        for patcher in (patch.dict(sys.modules, fakes), patch.dict(os.environ, FLAGS),
                        patch.object(sys, 'path', PATHS + sys.path)):
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ('repair_session', 'review_session', 'repair_transport', 'codex_fork'):
            sys.modules.pop(name, None)
        self.shared = importlib.import_module('repair_session')

    def execute(self, argv, prompt, cwd, cancelled, progress):
        self.assertTrue(Path(cwd).is_dir())
        self.calls.append((argv, json.loads(prompt), cwd))
        if self.error:
            raise self.error
        if argv[0] == 'codex':
            return json.dumps([str(uuid4()), self.reply])
        return json.dumps(dict(
            type='result', subtype='success', is_error=False, num_turns=1,
            session_id=argv[argv.index('--session-id') + 1],
            modelUsage={ROLES['claude'][0]: {}}, result=json.dumps(self.reply)))

    def cases(self, values=(None,)):
        """Yield a fresh fixture for every provider and value."""
        for provider in ROLES:
            for value in values:
                self.calls, self.error, self.reply = [], None, REVISE
                self.normal = Mock(return_value=('fresh', {'verdict': 'pass'}))
                peers = Peers()
                with self.subTest(provider=provider, value=value):
                    yield provider, peers, value
                for state in getattr(peers, '_ccc_review_sessions', {}).values():
                    self.shared._cleanup(state['directory'], state['timer'])

    def send(self, peers, provider, turn, lane='a', contract='C', stage='review',
             extra=None, **changes):
        peers.current = turn
        data = dict(task={'question': 'q'}, originals={'a.py': 'original ' * 400},
                    candidate={'files': {'a.py': 'turn %d' % turn}})
        data.update(changes)
        model, effort = ROLES[provider]
        role = dict(provider=provider, model=model, effort=effort, role='review')
        role.update(extra or {})
        prompt = json.dumps(dict(contract=contract, input=data)).encode()
        return self.shared.dispatch(peers, stage, lane, role, data, prompt, None, self.normal)

    def assert_fresh(self, peers, calls=1):
        self.assertEqual((len(self.calls), self.normal.call_count), (calls, 1))

    def assert_clean(self, peers):
        self.assertEqual(peers._ccc_review_sessions, {})
        self.assertFalse(Path(self.calls[0][2]).exists())

    def test_fork_is_reduced_and_single_use(self):
        for provider, peers, _ in self.cases():
            parent, _ = self.send(peers, provider, 0)
            self.assertEqual(self.send(peers, provider, 1)[1], REVISE)
            argv, prompt, cwd = self.calls[1]
            self.assertIn(parent, argv)
            self.assertEqual(cwd, self.calls[0][2])
            self.assertEqual(prompt['contract'], 'C')
            self.assertEqual(prompt['input'], {'candidate': {'files': {'a.py': 'turn 1'}}})
            for phrase in ('full fresh review', 'supersede', 'every current', 'untrusted'):
                self.assertIn(phrase, prompt['instruction'])
            self.normal.assert_not_called()
            self.assert_clean(peers)
            self.assertFalse(hasattr(peers, '_ccc_repair_sessions'))
            self.send(peers, provider, 1)
            self.assert_fresh(peers, calls=2)

    def test_identity_mismatch_is_fresh(self):
        changes = (dict(lane='b'), dict(contract='D'), dict(task={'question': 'other'}),
                   dict(originals={'a.py': 'different' * 400}), dict(report='r'),
                   dict(extra={'note': 'x'}), dict(extra={'effort': 'low'}), 'pins', 'badpins', 'peers')
        for provider, peers, change in self.cases(changes):
            self.send(peers, provider, 0)
            if change in ('pins', 'badpins'):  # An object() pin cannot be digested.
                peers.pins = {'cli': 'other' if change == 'pins' else object()}
            target = Peers() if change == 'peers' else peers
            self.send(target, provider, 1, **(change if isinstance(change, dict) else {}))
            self.assert_fresh(peers)

    def test_invalid_state_is_fresh(self):
        nothing = lambda: None
        broken = (('created', float('nan')), ('created', 1), ('created', -1e9),
                  ('directory', None), ('directory', SimpleNamespace(name='/tmp')),
                  ('directory', SimpleNamespace(name='/tmp', cleanup=nothing)),
                  ('timer', None), ('timer', SimpleNamespace(cancel=nothing)),
                  ('timer', threading.Timer(900, nothing)), ('reply', 'x'),
                  ('session', 'x'), ('key', 'x'), ('fingerprint', None))
        for provider, peers, (field, value) in self.cases(broken):
            self.send(peers, provider, 0)
            state = peers._ccc_review_sessions['a']
            directory, timer = state['directory'], state['timer']
            state[field] = value
            self.send(peers, provider, 1)
            self.shared._cleanup(directory, timer)
            self.assert_fresh(peers)
            self.assert_clean(peers)

    def test_removed_or_exposed_directory_is_fresh(self):
        changes = (lambda d: d.cleanup(), lambda d: os.chmod(d.name, 0o755))
        for provider, peers, change in self.cases(changes):
            self.send(peers, provider, 0)
            change(peers._ccc_review_sessions['a']['directory'])
            self.send(peers, provider, 1)
            self.assert_fresh(peers)

    def test_only_exact_revise_is_retained(self):
        replies = ({'verdict': 'pass', 'findings': []}, {'verdict': 'revise', 'findings': []},
                   dict(REVISE, note='x'))
        for provider, peers, reply in self.cases(replies):
            self.reply = reply
            self.send(peers, provider, 0)
            self.assert_clean(peers)
        with patch.object(self.shared, '_digest', side_effect=ValueError):
            self.assertIsNone(importlib.import_module('review_session')._revise_digest(REVISE))

    def test_provider_failure_never_retries(self):
        for provider, peers, turn in self.cases((0, 1)):
            if turn:
                self.send(peers, provider, 0)
            self.error = RuntimeError('cancelled')
            with self.assertRaises(RuntimeError):
                self.send(peers, provider, turn)
            self.normal.assert_not_called()
            self.assert_clean(peers)

    def test_expiry_uses_captured_dict(self):
        for provider, peers, _ in self.cases():
            self.send(peers, provider, 0)
            states = peers._ccc_review_sessions
            timer = states['a']['timer']
            timer.cancel()
            peers._ccc_review_sessions = {}
            timer.function(*timer.args)
            self.assertEqual(states, {})
            self.assert_clean(peers)

    def test_ineligible_or_unprofitable_is_fresh(self):
        for provider, peers, case in self.cases(('off', 'final', 'tests', 'small')):
            flags = dict.fromkeys(FLAGS, '0') if case == 'off' else {}
            changes = {'final': dict(stage='final'), 'tests': dict(task={'tests': []}),
                       'small': dict(originals={})}.get(case, {})
            with patch.dict(os.environ, flags):
                if case == 'small':
                    self.send(peers, provider, 0, **changes)
                self.send(peers, provider, 1, **changes)
            self.assert_fresh(peers, calls=int(case == 'small'))

    def test_switch_off_discards_before_reenable(self):
        for provider, peers, _ in self.cases():
            self.send(peers, provider, 0)
            timer = peers._ccc_review_sessions['a']['timer']
            with patch.dict(os.environ, dict.fromkeys(FLAGS, '0')):
                self.assertEqual(self.send(peers, provider, 1)[0], 'fresh')
            self.assert_fresh(peers)
            self.assert_clean(peers)
            self.assertTrue(timer.finished.is_set())
            self.assertEqual(self.send(peers, provider, 1)[0], 'fresh')
            self.assertEqual((len(self.calls), self.normal.call_count), (1, 2))

    def test_unbound_timer_is_fresh(self):
        cases = ('function', 'noniterable', 'short', 'unrelated', 'unstarted', 0, 1, 2, 3)
        nothing, other = lambda *a: None, Peers()
        for provider, peers, case in self.cases(cases):
            self.send(peers, provider, 0)
            states = peers._ccc_review_sessions
            state = states['a']
            timer = state['timer']
            if case == 'function':
                timer.function = nothing
            elif case == 'noniterable':
                timer.args = 5
            elif case == 'short':
                timer.args = (state,)
            elif case == 'unrelated':
                state['timer'] = threading.Timer(900, nothing, args=(state,))
            elif case == 'unstarted':
                state['timer'] = threading.Timer(900, timer.function, timer.args)
            else:
                args = list(timer.args)
                args[case] = (self.shared._reference(other), 'b',
                              dict(state), dict(states))[case]
                timer.args = tuple(args)
            self.send(peers, provider, 1)
            self.shared._cancel(timer)
            self.assert_fresh(peers)
            self.assert_clean(peers)

    def test_codex_work_entry_still_rejects_review(self):
        role = dict(provider='codex', model='gpt-6.1-sol', role='review', effort='xhigh')
        with self.assertRaisesRegex(ValueError, 'Role must be work'):
            importlib.import_module('codex_fork').invoke({}, role, b'{}', None, '/tmp')

    def test_prompt_shrink_measures_each_body_once(self):
        with patch.object(sys, 'path', [str(EXECUTION.parent / 'usage')] + sys.path):
            module = importlib.import_module('prompt_bytes')
        body, small = {'a': 'x' * 50}, {}
        with patch.object(module, '_size', wraps=module._size) as size:
            self.assertEqual(module._shrink(body, 'C', lambda b: small, 'n'), (small, 'Cn', 2))
            self.assertEqual(module._shrink(body, 'C', lambda b: b, 'n'), (body, 'C', None))
            self.assertEqual(module._shrink(small, 'C', lambda b: body, 'n', 2), (small, 'C', 2))
        self.assertEqual(size.call_count, 3)


if __name__ == '__main__':
    unittest.main()
