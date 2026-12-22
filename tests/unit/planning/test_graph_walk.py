"""Parity tests for import traversal and lexical-row cache replacement."""
import argparse
import ast
from collections import OrderedDict
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

import unit  # noqa: F401  (installs the flattened module search path)
import analysis_cache
import python_edges

UNSAFE = ('__import__', 'import_module', 'exec', 'eval')


def oracle(source, qualified=False):
    """The previous ast.walk implementation, without the plain shortcut."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split('.', 1)[0])
                if qualified:
                    modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level or any(alias.name == '*' for alias in node.names):
                return None
            if node.module is None:
                return None
            modules.add(node.module.split('.', 1)[0])
            if qualified:
                modules.add(node.module)
                modules.update(node.module + '.' + a.name for a in node.names)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in UNSAFE:
                return None
            if isinstance(func, ast.Attribute) and func.attr in UNSAFE:
                return None
    return sorted(modules)


class ImportWalkTests(unittest.TestCase):
    def setUp(self):
        # Force the general path regardless of the native shortcut.
        policy = SimpleNamespace(plain_python=lambda source: False)
        patcher = mock.patch.object(python_edges, 'graph_policy', policy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def parity(self, source):
        for qualified in (False, True):
            self.assertEqual(python_edges.imports(source, qualified=qualified),
                             oracle(source, qualified), source[:300])

    def test_nested_clauses(self):
        source = (
            'try:\n    import a.b\nexcept E:\n    from c.d import e as z\n'
            'else:\n    import f\nfinally:\n    with x() as y:\n        import g\n'
            'class K:\n    async def m(self):\n        for i in y:\n'
            '            while i:\n                import h\n'
            '            else:\n                import i.j.k\n')
        self.assertEqual(
            python_edges.imports(source, qualified=True),
            ['a', 'a.b', 'c', 'c.d', 'c.d.e', 'f', 'g', 'h', 'i', 'i.j.k'])
        self.parity(source)

    def test_calls_in_every_expression_position(self):
        templates = [
            '@CALL\ndef f(): pass', 'def f(a=CALL): pass',
            'def f(*, a=CALL): pass', 'def f(a: CALL) -> int: pass',
            'def f() -> CALL: pass', 'class A(B, metaclass=CALL): pass',
            '[CALL for i in y]', '[i for i in CALL]', '{i for i in y if CALL}',
            '{i: CALL for i in y}', '(i for j in y for i in CALL)',
            'g = lambda: CALL', "f'{CALL}'", "f'{a:{CALL}}'", 'g(*CALL)',
            'g(k=CALL)', 'g(**CALL)', '{**CALL}', 'a[1:CALL]', 'a = b = CALL',
            'raise A from CALL', 'assert a, CALL', 'CALL(y)', 'CALL.b',
            'a < b < CALL', 'del a[CALL]', '(a := CALL)',
        ]
        if sys.version_info >= (3, 10):
            templates += ['match a:\n    case 1 if CALL: pass',
                          'match a:\n    case 1:\n        CALL']
        for template in templates:
            source = 'import os\n' + template
            safe = source.replace('CALL', 'safe(x)')
            self.assertEqual(python_edges.imports(safe), ['os'], safe)
            for name in UNSAFE:
                for form in (name, 'mod.' + name, 'a().b.' + name):
                    unsafe = source.replace('CALL', form + '(x)')
                    self.assertIsNone(python_edges.imports(unsafe), unsafe)
                    self.parity(unsafe)

    def test_certainty_and_unicode_normalization(self):
        for source, expected in (
                ('import a\nf = eval', ['a']), ('import a\nx.exec = 1', ['a']),
                ('import a\nt["eval"]()', ['a']), ('import a\neval.run()', ['a']),
                ('from . import a', None), ('from ..b import a', None),
                ('from a import *', None), ('def f():\n    from .b import c', None),
                ('import \ufb01le', ['file']), ('\uff45val(x)', None),
                ('import \u00e9, z, a', ['a', 'z', '\u00e9']),
                ('m.\uff49mport_module(x)', None),
                ('from \ufb01le.\u00e9 import \uff41', ['file'])):
            self.assertEqual(python_edges.imports(source), expected, source)
            self.parity(source)

    def test_parse_failures(self):
        for source in ('def (', 'import', 'x = \0', ' import a\nimport b'):
            self.assertIsNone(python_edges.imports(source))
            self.parity(source)
        for error in (SyntaxError, ValueError, RecursionError, OverflowError):
            with mock.patch.object(python_edges.ast, 'parse', side_effect=error):
                self.assertIsNone(python_edges.imports('import a'))
        with mock.patch.object(python_edges.ast, 'parse', side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                python_edges.imports('import a')

    def test_plain_shortcut_precedes_parsing(self):
        python_edges.graph_policy.plain_python = lambda source: True
        with mock.patch.object(python_edges.ast, 'parse', side_effect=AssertionError):
            self.assertEqual(python_edges.imports('x = 1'), [])

    def test_generated_and_real_sources(self):
        rng = random.Random(7)
        leaves = ['import a.b', 'import c as d, e', 'from f.g import h, i',
                  'x = [j for j in k if j]', 'run(x)', 'pass'] * 4
        leaves += ['from . import q', 'o.eval(x)']
        heads = ['if x:', 'for i in x:', 'def f():', 'class C:', 'with x:']

        def block(depth):
            lines = []
            for _ in range(rng.randint(1, 3)):
                if depth and rng.random() < 0.6:
                    lines.append(rng.choice(heads))
                    lines.extend('    ' + line for line in block(depth - 1))
                else:
                    lines.append(rng.choice(leaves))
            return lines

        for _ in range(200):
            self.parity('\n'.join(block(4)))
        for module in (argparse, ast, random):
            self.parity(Path(module.__file__).read_text(encoding='utf-8'))


class CacheReplacementTests(unittest.TestCase):
    def setUp(self):
        analysis_cache.clear_cache()
        self.addCleanup(analysis_cache.clear_cache)
        self.rows, self.calls = {}, []
        # Keys use analyzer identity, so keep a single bound-method object.
        self.analyzer = self.analyze

    def analyze(self, name, text):
        self.calls.append(text)
        return self.rows.get(text, (('s',), frozenset(('r',)), False))

    def load(self, digest):
        return analysis_cache.analyze_cached(
            'session', '/root', 'mod.py', digest, self.analyzer, digest)

    def weigh(self, digest):
        analysis_cache.clear_cache()
        self.load(digest)
        return analysis_cache.cache_info().estimated_bytes

    def assert_state(self, digests):
        records = analysis_cache._ROWS
        self.assertEqual([key[3] for key in records], list(digests))
        self.assertEqual(analysis_cache.cache_info(), (
            len(records), sum(record[1] for record in records.values())))

    def limits(self, entries, size=analysis_cache._MAX_BYTES):
        return mock.patch.multiple(
            analysis_cache, _MAX_ENTRIES=entries, _MAX_BYTES=size)

    def test_only_changed_digests_are_analyzed(self):
        first = self.load('a')
        self.assertIs(self.load('a'), first)
        self.load('b')
        self.assertIs(self.load('a'), first)
        self.assertEqual(self.calls, ['a', 'b'])
        self.assert_state('ba')

    def test_single_replacement_skips_policy_and_lowered_limit_batches(self):
        policy = SimpleNamespace(eviction_count=mock.Mock(side_effect=AssertionError))
        with self.limits(3), mock.patch.object(analysis_cache, 'graph_policy', policy):
            for digest in 'abcade':
                self.load(digest)
            self.assert_state('ade')
        with self.limits(2):
            self.load('f')
            self.assert_state('ef')

    def test_policy_none_falls_back_to_exact_eviction(self):
        self.rows['z'] = (('z' * 5000,), frozenset(), False)
        small, big = self.weigh('a'), self.weigh('z')
        analysis_cache.clear_cache()
        policy = SimpleNamespace(eviction_count=mock.Mock(return_value=None))
        with self.limits(10, small + big), \
                mock.patch.object(analysis_cache, 'graph_policy', policy):
            for digest in 'abcz':
                self.load(digest)
            self.assert_state('cz')
        policy.eviction_count.assert_called_once_with(9, small, [small] * 3)

    def test_clear_and_reentrant_insert(self):
        def clearing(name, text):
            analysis_cache.clear_cache()
            return ('s',), (), 0

        def nested(name, text):
            if text == 'outer':
                analysis_cache.analyze_cached('s', '/', name, 'd', nested, 'inner')
            return ('s',), (), 0

        row = analysis_cache.analyze_cached('s', '/', 'm', 'd', clearing, 't')
        self.assertEqual(row, (('s',), frozenset(), False))
        self.assert_state('')
        with self.limits(1):
            analysis_cache.analyze_cached('s', '/', 'm', 'd', nested, 'outer')
            self.assert_state('d')

    def test_random_pressure_matches_simple_lru(self):
        digests = 'abcdefghijkl'
        for n, digest in enumerate(digests):
            self.rows[digest] = (('s' * (n * 211 % 1500),), frozenset(), False)
        weights = {digest: self.weigh(digest) for digest in digests}
        top, rng = max(weights.values()), random.Random(11)
        for entries, size in ((4, 99 * top), (99, 3 * top), (5, 3 * top),
                              (1, top), (4, top - 1), (0, top)):
            analysis_cache.clear_cache()
            model = OrderedDict()
            with self.limits(entries, size):
                for digest in rng.choices(digests, k=300):
                    self.load(digest)
                    if entries and weights[digest] <= size:
                        model[digest] = weights[digest]
                        model.move_to_end(digest)
                        while len(model) > entries or sum(model.values()) > size:
                            model.popitem(last=False)
                    self.assert_state(model)
