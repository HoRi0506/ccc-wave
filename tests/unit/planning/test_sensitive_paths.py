"""Exercise path exclusions through the real routing modules."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import worker_tier
from sensitive_paths import has_sensitive_paths


class SensitivePathsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name)
        self.root = self.parent / 'project'
        self.root.mkdir()

    def write(self, name, content='value = 1\n'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def task(self, *names, **overrides):
        task = {
            'id': 'local', 'tier': 'auto', 'size': 'small',
            'kind': 'implement', 'files': list(names),
        }
        task.update(overrides)
        return task

    def test_normal_and_nested_files_remain_simple(self):
        for name in ('plain.py', 'ordinary/nested/worker.py'):
            with self.subTest(name=name):
                path = self.write(name)
                for logical in (name, str(path)):
                    self.assertFalse(has_sensitive_paths([logical], self.root))
                    self.assertTrue(worker_tier._simple(
                        self.task(logical), self.root))

    def test_each_token_in_basenames_and_nested_components(self):
        tokens = (
            'auth', 'authentication', 'authorization', 'oauth',
            'password', 'passwords', 'secret', 'secrets',
            'credential', 'credentials', 'permission', 'permissions',
            'security', 'recovery', 'rollback', 'migration', 'migrations',
            'crypto', 'payment', 'payments',
        )
        for token in tokens:
            for name in (
                token + '.py',
                'ordinary/' + token.upper() + '/plain.py',
                'ordinary/pre-' + token.upper() + '_post.py',
                'ordinary/pre.' + token + '.post.py',
            ):
                with self.subTest(name=name):
                    path = self.write(name)
                    for logical in (name, str(path)):
                        self.assertTrue(has_sensitive_paths(
                            [logical], self.root))
                        self.assertFalse(worker_tier._simple(
                            self.task(logical), self.root))

    def test_special_basenames(self):
        for basename in (
            '.env', '.ENV.local', '.env.production.json',
            'client.PEM', 'server.KEY', '.pem', '.key',
        ):
            for prefix in ('', 'ordinary/nested/'):
                name = prefix + basename
                with self.subTest(name=name):
                    self.write(name)
                    self.assertTrue(has_sensitive_paths([name], self.root))
                    self.assertFalse(worker_tier._simple(
                        self.task(name), self.root))

    def test_negative_token_and_basename_boundaries(self):
        for name in (
            'author.py', 'monkey.py', 'ecosystem.py', 'recoverytool.py',
            'authenticationtool.py', 'presecurity.py', 'payments2.py',
            '.environment', '.envoy', 'my.env', 'file.keymap',
            'file.pem.txt', 'ordinary/authors/worker.py',
            'securityé.py',
        ):
            with self.subTest(name=name):
                self.write(name)
                self.assertFalse(has_sensitive_paths([name], self.root))
                self.assertTrue(worker_tier._simple(
                    self.task(name), self.root))

    def test_second_sensitive_file_blocks_before_any_source_read(self):
        self.write('plain.py')
        self.write('nested/security.py')
        with patch.object(Path, 'open', side_effect=AssertionError('read')):
            self.assertFalse(worker_tier._simple(
                self.task('plain.py', 'nested/security.py'), self.root))

    def test_benign_symlink_to_sensitive_target_blocks_before_reads(self):
        target = self.write('nested/credentials/worker.py')
        self.write('plain.py')
        (self.root / 'alias.py').symlink_to(target)
        self.assertTrue(has_sensitive_paths(['alias.py'], self.root))
        with patch.object(Path, 'open', side_effect=AssertionError('read')):
            self.assertFalse(worker_tier._simple(
                self.task('plain.py', 'alias.py'), self.root))

    def test_sensitive_logical_symlink_to_benign_target(self):
        target = self.write('ordinary/worker.py')
        (self.root / 'auth.py').symlink_to(target)
        self.assertTrue(has_sensitive_paths(['auth.py'], self.root))
        self.assertFalse(worker_tier._simple(
            self.task('auth.py'), self.root))

    def test_sensitive_logical_component_survives_parent_traversal(self):
        self.write('plain.py')
        (self.root / 'security').mkdir()
        name = 'security/../plain.py'
        for logical in (name, str(self.root / name)):
            with self.subTest(logical=logical):
                self.assertTrue(has_sensitive_paths([logical], self.root))
                self.assertFalse(worker_tier._simple(
                    self.task(logical), self.root))

    def test_root_names_and_absolute_parent_alias_are_ignored(self):
        real_parent = self.parent / 'security'
        root = real_parent / 'credentials'
        root.mkdir(parents=True)
        (root / 'plain.py').write_text('value = 1\n', encoding='utf-8')
        alias = self.parent / 'ordinary'
        alias.symlink_to(real_parent, target_is_directory=True)
        for name in (
            'plain.py', str(root / 'plain.py'),
            str(alias / 'credentials' / 'plain.py'),
        ):
            with self.subTest(name=name):
                self.assertFalse(has_sensitive_paths([name], root))
                self.assertTrue(worker_tier._simple(self.task(name), root))
        (root / 'security').mkdir()
        sensitive = root / 'security' / 'plain.py'
        sensitive.write_text('value = 1\n', encoding='utf-8')
        logical = str(alias / 'credentials' / 'security' / 'plain.py')
        self.assertTrue(has_sensitive_paths([logical], root))
        self.assertFalse(worker_tier._simple(self.task(logical), root))

    def test_outermost_root_alias_preserves_internal_components(self):
        self.write('plain.py')
        (self.root / 'security').symlink_to(self.root, target_is_directory=True)
        logical = str(self.root / 'security' / 'plain.py')
        self.assertTrue(has_sensitive_paths([logical], self.root))
        self.assertFalse(worker_tier._simple(self.task(logical), self.root))

    def test_outside_paths_are_rejected(self):
        outside = self.parent / 'plain.py'
        outside.write_text('value = 1\n', encoding='utf-8')
        for name in (str(outside), '../plain.py'):
            with self.subTest(name=name):
                self.assertTrue(has_sensitive_paths([name], self.root))
                self.assertFalse(worker_tier._simple(
                    self.task(name), self.root))

    def test_existing_eligibility_and_content_limits(self):
        self.write('plain.py')
        self.assertTrue(worker_tier._simple(
            self.task('plain.py', kind='tests'), self.root))
        for overrides in (
            {'tier': 'standard'}, {'size': 'large'}, {'kind': 'review'},
            {'context': ['extra']}, {'files': []},
            {'files': ['plain.py', 'plain.py']},
        ):
            with self.subTest(overrides=overrides):
                self.assertFalse(worker_tier._simple(
                    self.task('plain.py', **overrides), self.root))
        self.write('empty.py', '')
        self.write('large.py', 'x' * worker_tier._LIMIT)
        for name in ('empty.py', 'large.py', 'missing.py'):
            self.assertFalse(worker_tier._simple(self.task(name), self.root))
        self.write('plain.py', 'secret password credentials\n')
        self.assertTrue(worker_tier._simple(self.task('plain.py'), self.root))

    def test_apply_keeps_standard_workers_and_other_profiles(self):
        self.write('plain.py')
        self.write('nested/payment.py')
        for provider, model, effort in (
            ('codex', 'gpt-6.1-sol', 'high'),
            ('claude', 'claude-opus-5-6', 'medium'),
        ):
            with self.subTest(provider=provider):
                worker = {'provider': provider, 'model': model, 'effort': effort}
                nodes = [{
                    'selected': 1, 'reason': 'selected',
                    'candidates': [{'worker': dict(worker)}],
                }]
                roles = [[dict(worker), {'model': 'reviewer'}]]
                expected = deepcopy((nodes, roles))
                task = self.task('plain.py', 'nested/payment.py')
                worker_tier.apply([task], nodes, roles, self.root)
                self.assertEqual((nodes, roles), expected)
