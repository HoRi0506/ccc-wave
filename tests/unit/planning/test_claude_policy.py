"""Claude selection and read-only migration of explicit worker policies."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import plan
import worker_policy


LEGACY = 'claude-opus-5-5'
CURRENT = 'claude-opus-5-6'
PAIRS = (('high', 'medium'), ('xhigh', 'high'))


class ClaudePolicyTests(unittest.TestCase):
    def setUp(self):
        self.native = Mock(return_value=None)
        self.selected = Mock(return_value='gpt-6.1-sol')
        modules = patch.dict(sys.modules, {
            'native_metrics': SimpleNamespace(call=self.native),
            'codex_catalog': SimpleNamespace(selected=self.selected),
        })
        modules.start()
        self.addCleanup(modules.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'worker-policy.json'
        location = patch.object(worker_policy, 'PATH', self.path)
        location.start()
        self.addCleanup(location.stop)

    def policy(self, model=CURRENT, pair=PAIRS[0]):
        policy = worker_policy.defaults()
        policy['claude']['model'] = model
        policy['codex']['effort'], policy['claude']['effort'] = pair
        return policy

    def write_policy(self, policy):
        self.path.write_text(json.dumps(policy, indent=2) + '\n', encoding='utf-8')
        self.path.chmod(0o600)

    def snapshot(self):
        info = self.path.lstat()
        return (self.path.read_bytes(), info.st_ino, info.st_mtime_ns,
                info.st_mode, info.st_size, info.st_nlink)

    def assert_read_rejected(self, policy):
        self.write_policy(policy)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            worker_policy.read()
        self.assertEqual(self.snapshot(), before)

    def test_selection_defaults_and_codex_catalog_are_preserved(self):
        for codex in ('gpt-6.1-sol', 'gpt-6.2-sol'):
            self.selected.return_value = codex
            for review in (False, True):
                self.assertEqual(plan.selection('claude', review), {
                    'provider': 'claude', 'model': CURRENT,
                    'effort': 'high' if review else 'medium',
                })
                self.assertEqual(plan.selection('codex', review), {
                    'provider': 'codex', 'model': codex,
                    'effort': 'xhigh' if review else 'high',
                })

    def test_native_effort_overrides_remain_available(self):
        for provider, number in (('codex', 1), ('claude', 2)):
            for review in (False, True):
                for native, effort in enumerate(('medium', 'high', 'xhigh'), 1):
                    self.native.return_value = native
                    role = plan.selection(provider, review)
                    self.assertEqual(role['effort'], effort)
                    self.assertEqual(role['model'], CURRENT if provider == 'claude'
                                     else 'gpt-6.1-sol')
                    self.native.assert_called_with('ccc_effort', number, int(review))

    def test_invalid_native_results_preserve_default_efforts(self):
        for value in (None, False, True, 0, 4, '3'):
            self.native.return_value = value
            for provider in ('codex', 'claude'):
                for review in (False, True):
                    expected = ('xhigh' if review else 'high') if provider == 'codex' else (
                        'high' if review else 'medium')
                    self.assertEqual(plan.selection(provider, review)['effort'], expected)
        self.native.side_effect = RuntimeError('native unavailable')
        self.assertEqual(plan.selection('claude')['effort'], 'medium')
        self.assertEqual(plan.selection('claude', True)['effort'], 'high')
        self.assertEqual(plan.selection('codex')['effort'], 'high')
        self.assertEqual(plan.selection('codex', True)['effort'], 'xhigh')

    def test_missing_policy_uses_current_defaults_without_creating_file(self):
        self.assertEqual(worker_policy.read(), worker_policy.defaults())
        self.assertEqual(worker_policy.read()['claude']['model'], CURRENT)
        self.assertFalse(self.path.exists())

    def test_current_and_legacy_reads_preserve_file_and_other_fields(self):
        for model in (CURRENT, LEGACY):
            for pair in PAIRS:
                with self.subTest(model=model, pair=pair):
                    original = self.policy(model, pair)
                    original.update(small='codex', large='claude', allow_fallback=True,
                                    availability={'codex': 'ready', 'claude': 'unavailable'})
                    self.write_policy(original)
                    before = self.snapshot()
                    self.assertEqual(worker_policy.read_raw(), original)
                    expected = copy.deepcopy(original)
                    expected['claude']['model'] = CURRENT
                    result = worker_policy.read()
                    self.assertEqual(result, expected)
                    self.assertEqual(result['codex'], original['codex'])
                    self.assertEqual(worker_policy.read(), expected)
                    self.assertEqual(worker_policy.read_raw(), original)
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual(original['claude']['model'], model)

    def test_validate_is_strict_and_does_not_migrate(self):
        for pair in PAIRS:
            current = self.policy(pair=pair)
            self.assertIs(worker_policy.validate(current), current)
            legacy = self.policy(LEGACY, pair)
            snapshot = copy.deepcopy(legacy)
            with self.assertRaises(ValueError):
                worker_policy.validate(legacy)
            self.assertEqual(legacy, snapshot)

    def test_only_supported_effort_pairs_are_accepted_after_migration(self):
        for codex in ('medium', 'high', 'xhigh'):
            for claude in ('medium', 'high', 'xhigh'):
                if (codex, claude) not in PAIRS:
                    for model in (CURRENT, LEGACY):
                        policy = self.policy(model, (codex, claude))
                        with self.assertRaises(ValueError):
                            worker_policy.validate(policy)
                        self.assert_read_rejected(policy)

    def test_migration_does_not_bypass_full_validation(self):
        changes = (
            (('small',), 'other'), (('large',), 'other'),
            (('allow_fallback',), 1), (('availability',), {}),
            (('availability', 'claude'), 'offline'),
            (('codex', 'model'), LEGACY), (('codex', 'provider'), 'claude'),
            (('claude', 'provider'), 'codex'), (('claude',), None),
            (('claude',), []), (('codex', 'effort'), None),
        )
        for model in (CURRENT, LEGACY):
            for path, value in changes:
                with self.subTest(model=model, path=path, value=value):
                    policy = self.policy(model)
                    target = policy
                    for key in path[:-1]:
                        target = target[key]
                    target[path[-1]] = value
                    with self.assertRaises(ValueError):
                        worker_policy.validate(policy)
                    self.assert_read_rejected(policy)
            for path in ((), ('claude',), ('codex',)):
                for extra in (False, True):
                    policy = self.policy(model)
                    target = policy[path[0]] if path else policy
                    if extra:
                        target['extra'] = 'unexpected'
                    else:
                        del target['model' if path else 'small']
                    self.assert_read_rejected(policy)

    def test_read_rejects_other_model_names_without_rewriting(self):
        for model in ('claude-opus-5-7', LEGACY + '-extra', CURRENT.upper(), '', None, 5):
            self.assert_read_rejected(self.policy(model))
        for policy in (None, [], {}):
            self.assert_read_rejected(policy)

    def test_legacy_migration_preserves_unsafe_file_rejection(self):
        self.write_policy(self.policy(LEGACY))
        self.path.chmod(0o620)
        before = self.snapshot()
        with self.assertRaises(ValueError):
            worker_policy.read()
        self.assertEqual(self.snapshot(), before)
        self.path.chmod(0o600)
        os.link(self.path, self.path.with_name('policy-link.json'))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            worker_policy.read()
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
