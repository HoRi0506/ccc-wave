"""Behavioral coverage for installed flat modules; no import-path manipulation."""
from contextlib import ExitStack
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import analysis_cache as cache
import repo_map


class AnalysisCacheTests(unittest.TestCase):
    def setUp(self):
        cache.clear_cache()
        self.addCleanup(cache.clear_cache)
        self.analyzer = Mock(return_value=(['symbol'], {'reference'}, False))

    def call(self, name='a.py', analyzer=None):
        return cache.analyze_cached('session', '/project', name, 'digest',
                                    self.analyzer if analyzer is None else analyzer, 'text')

    def test_immutable_rows_do_not_alias_analyzer_results(self):
        symbols, refs = ['symbol'], {'reference'}
        self.analyzer.return_value = (symbols, refs, 1)
        row = self.call()
        symbols.append('later')
        refs.add('later')
        self.assertEqual(self.call(), (('symbol',), frozenset({'reference'}), True))
        self.assertIsInstance(row, tuple)
        with self.assertRaises(TypeError):
            row[0][0] = 'changed'
        self.assertEqual(self.analyzer.call_count, 1)

    def test_errors_are_not_cached(self):
        self.analyzer.side_effect = ValueError('analysis failed')
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, 'analysis failed'):
                self.call()
        self.assertEqual(cache.cache_info().entries, 0)
        self.analyzer.side_effect = None
        self.call()
        self.assertEqual(self.analyzer.call_count, 3)

    def test_unhashable_analyzer_bypasses(self):
        counter = self.analyzer
        class Unhashable:
            __hash__ = None
            def __call__(self, name, text):
                return counter(name, text)
        analyzer = Unhashable()
        self.call(analyzer=analyzer)
        self.call(analyzer=analyzer)
        self.assertEqual(counter.call_count, 2)
        self.assertEqual(cache.cache_info().entries, 0)

    def test_analyzer_identity_ignores_callable_equality(self):
        counter = self.analyzer
        class EqualAnalyzer:
            def __hash__(self):
                return 1
            def __eq__(self, other):
                return True
            def __call__(self, name, text):
                return counter(name, text)
        first, second = EqualAnalyzer(), EqualAnalyzer()
        self.call(analyzer=first)
        self.call(analyzer=second)
        self.call(analyzer=first)
        self.assertEqual(counter.call_count, 2)

    def test_entry_bound_and_lru_eviction(self):
        for index in range(256):
            self.call(str(index))
        self.call('0')
        self.assertEqual(self.analyzer.call_count, 256)
        self.call('256')
        self.assertEqual(cache.cache_info().entries, 256)
        self.assertLessEqual(cache.cache_info().estimated_bytes, 8 * 1024 * 1024)
        self.call('0')
        self.assertEqual(self.analyzer.call_count, 257)
        self.call('1')
        self.assertEqual(self.analyzer.call_count, 258)

    def test_byte_eviction_and_oversize_skip(self):
        self.call('0.py')
        weight = cache.cache_info().estimated_bytes
        cache.clear_cache()
        with patch.object(cache, '_MAX_BYTES', weight * 2):
            for index in range(3):
                self.call(f'{index}.py')
            self.assertEqual(cache.cache_info().entries, 2)
            self.assertLessEqual(cache.cache_info().estimated_bytes, weight * 2)
            count = self.analyzer.call_count
            self.call('1.py')
            self.assertEqual(self.analyzer.call_count, count)
            self.call('0.py')
            self.assertEqual(self.analyzer.call_count, count + 1)
            self.call('1.py')
            self.assertEqual(self.analyzer.call_count, count + 1)
            self.call('2.py')
            self.assertEqual(self.analyzer.call_count, count + 2)
            before = cache.cache_info()
            self.analyzer.return_value = (['x' * (weight * 3)], set(), False)
            self.call('huge.py')
            self.call('huge.py')
            self.assertEqual(cache.cache_info(), before)
            self.assertEqual(self.analyzer.call_count, count + 4)

    def test_clear_during_analysis_does_not_lock_or_repopulate(self):
        entered, release = Event(), Event()
        errors = []
        def analyze(name, text):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('cache lock blocked clear')
            return ['symbol'], set(), False
        def run():
            try:
                self.call(analyzer=analyze)
            except Exception as error:
                errors.append(error)
        worker = Thread(target=run, daemon=True)
        worker.start()
        try:
            self.assertTrue(entered.wait(3))
            cache.clear_cache()
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(cache.cache_info().entries, 0)


class RepoMapCacheTests(unittest.TestCase):
    def setUp(self):
        cache.clear_cache()
        self.addCleanup(cache.clear_cache)
        self.contexts = ExitStack()
        self.addCleanup(self.contexts.close)
        self.root = Path(self.contexts.enter_context(TemporaryDirectory())).resolve()
        self.names = [f'm{index}.py' for index in range(14)]
        for name in self.names:
            (self.root / name).write_text(f'def {Path(name).stem}(): pass\n', encoding='utf-8')
        self.permission = self.contexts.enter_context(patch.object(repo_map, 'allowed'))
        self.contexts.enter_context(patch.object(repo_map, 'active', return_value='active'))
        self.session = self.contexts.enter_context(patch.object(repo_map, 'session', return_value='a'))
        self.snapshot = self.contexts.enter_context(patch.object(repo_map, 'snapshot', side_effect=
            lambda root, names: {n: hashlib.sha256((root / n).read_bytes()).hexdigest()
                                 for n in names}))
        self.analyzer = self.contexts.enter_context(patch.object(repo_map, 'analyze', side_effect=
            lambda name, text: ([Path(name).stem], {'m0'}, False)))

    def command(self, flag=None):
        return repo_map.command(([flag] if flag else []) +
            [str(self.root), '2097152', self.names[0], '--', *self.names[1:]])

    def test_recheck_hits_and_output_mutation_isolated(self):
        first = self.command()
        self.assertEqual(first, self.command())
        self.assertEqual(self.analyzer.call_count, 14)
        self.assertEqual(self.snapshot.call_count, 2)
        self.assertEqual(self.permission.call_count, 2)
        first['symbols']['m0.py'].append('injected')
        first['edges']['m1.py'].append('injected')
        again = self.command()
        self.assertEqual(again['symbols']['m0.py'], ['m0'])
        self.assertNotIn('injected', again['edges']['m1.py'])

    def test_one_changed_and_rename_delete_order_rebuild(self):
        self.command()
        (self.root / 'm0.py').write_text('changed\n', encoding='utf-8')
        self.command()
        self.assertEqual(self.analyzer.call_count, 15)
        (self.root / 'm1.py').rename(self.root / 'renamed.py')
        self.names[1] = 'renamed.py'
        renamed = self.command()
        self.assertEqual(self.analyzer.call_count, 16)
        self.assertEqual(renamed['symbols']['renamed.py'], ['renamed'])
        (self.root / 'm2.py').unlink()
        self.names.remove('m2.py')
        self.names.reverse()
        rebuilt = self.command()
        self.assertEqual(self.analyzer.call_count, 16)
        self.assertNotIn('m2.py', rebuilt['symbols'])
        self.assertEqual(list(rebuilt['edges']), self.names)
        self.assertEqual(rebuilt['required'], self.names[:1])

    def test_root_session_and_analyzer_isolation(self):
        self.command()
        self.session.return_value = 'b'
        self.command()
        self.session.return_value = 'a'
        self.command()
        self.assertEqual(self.analyzer.call_count, 28)
        other = Path(self.contexts.enter_context(TemporaryDirectory())).resolve()
        for name in self.names:
            (other / name).write_bytes((self.root / name).read_bytes())
        self.root = other
        self.command()
        self.assertEqual(self.analyzer.call_count, 42)
        replacement = Mock(return_value=([], set(), False))
        with patch.object(repo_map, 'analyze', replacement):
            self.command()
            self.command()
        self.assertEqual(replacement.call_count, 14)

    def test_none_session_bypasses(self):
        self.session.return_value = None
        self.command()
        self.command()
        self.assertEqual(self.analyzer.call_count, 28)
        self.assertEqual(cache.cache_info().entries, 0)

    def test_small_impact_and_split_bypass(self):
        self.names = self.names[:12]
        modules = {'impact_preview': SimpleNamespace(preview=lambda graph, roots: {}),
                   'parallel_preview': SimpleNamespace(split=lambda result: result)}
        with patch.dict('sys.modules', modules):
            for flag in (None, '--impact', '--split'):
                self.command(flag)
                self.command(flag)
        self.assertEqual(self.analyzer.call_count, 72)
        self.session.assert_not_called()
        self.assertEqual(cache.cache_info().entries, 0)

    def test_hash_and_decode_checks_precede_reuse(self):
        hashes = self.command()['source_sha256']
        (self.root / 'm0.py').write_bytes(b'changed')
        with patch.object(repo_map, 'snapshot', return_value=hashes):
            with self.assertRaisesRegex(Exception, 'source changed'):
                self.command()
        (self.root / 'm0.py').write_bytes(b'\xff')
        with self.assertRaises(UnicodeDecodeError):
            self.command()
        self.assertEqual(self.analyzer.call_count, 14)

    def test_actual_120_candidates(self):
        for index in range(14, 121):
            name = f'm{index}.py'
            (self.root / name).write_text('pass\n', encoding='utf-8')
            self.names.append(name)
        first = self.command()
        self.assertEqual(first, self.command())
        self.assertEqual(len(first['source_sha256']), 121)
        self.assertEqual(self.analyzer.call_count, 121)
