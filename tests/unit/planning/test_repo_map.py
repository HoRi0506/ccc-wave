from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from repo_map import command


class MapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        active = patch('repo_map.active', return_value=None)
        active.start()
        self.addCleanup(active.stop)

    def test_chain(self):
        for target, body, dep, definition in [
            ('main.c','#include "lib.h"','lib.h','int calc(void);'),
            ('main.cpp','int main(){return calc();}', 'math.hpp','int calc();'),
            ('Main.java','class Main { Leaf x; }', 'File.java','class Leaf {}'),
            ('main.rs','mod logic;', 'logic.rs','fn value() {}'),
            ('main.py','import lib', 'lib.py','def value(): pass')]:
            (self.root/target).write_text(body)
            (self.root/dep).write_text(definition)
            args = [str(self.root),'300',target,'--',dep]
            report = command(args)
            self.assertEqual(report['selected'], [target,dep])
            args[1] = '0'
            self.assertEqual(command(args)['selected'], [target])
            (self.root/dep).write_text('changed')
            self.assertNotEqual(report['source_sha256'], command(args)['source_sha256'])

    def test_edges_and_symbols_from_analysis(self):
        many = [f's{index}' for index in range(14)]
        facts = {
            'main.rs': (['run', 'run'], {'Dup', 'pkg', 'run', 'missing'}, False),
            'b.rs': (['Dup', 'Dup', *many], {'main'}, True),
            'a.rs': (['Dup'], {'pkg.mod'}, False),
            'pkg/__init__.py': ([], set(), False),
            'pkg/mod.py': ([], {'mod.py', 'b.rs'}, False)}
        original, names = deepcopy(facts), list(facts)
        (self.root/'pkg').mkdir()
        for name in names:
            (self.root/name).write_text('x')
        with patch('repo_map.analyze_cached', side_effect=lambda *args: facts[args[2]]):
            report = command([str(self.root), '0', names[0], '--', *names[1:]])
        self.assertEqual(list(report['edges'].items()), [
            ('main.rs', ['b.rs', 'a.rs', 'pkg/__init__.py']),
            ('b.rs', ['main.rs']),
            ('a.rs', ['pkg/mod.py']),
            ('pkg/__init__.py', []),
            ('pkg/mod.py', ['b.rs'])])
        self.assertEqual(report['symbols'], {
            'main.rs': ['run'], 'b.rs': ['Dup', *many[:11]], 'a.rs': ['Dup'],
            'pkg/__init__.py': [], 'pkg/mod.py': []})
        self.assertEqual(report['uncertain'], ['b.rs'])
        # Analysis results may be shared with a cache and must stay untouched.
        self.assertEqual(facts, original)

    def test_unsafe(self):
        (self.root/'a.py').write_text('from . import b')
        args = [str(self.root),'100','a.py','--']
        self.assertEqual(command(args)['uncertain'], ['a.py'])
        with self.assertRaises(ValueError):
            command(args+['../b.py'])

    def test_labelled_examples(self):
        from map_references import benchmark
        results = benchmark()
        self.assertEqual(set(results), {'python','java','rust','c','cpp'})
        for result in results.values():
            self.assertEqual(result['extra'] + result['missed'], 0)
            self.assertGreater(result['hits'], 0)

    def test_java_native_binding_is_uncertain(self):
        from repo_map import analyze
        for src in ('class X { native byte[] run(); }', 'class X { native int run(); }',
                    'class X { static { System.loadLibrary("lib"); } }'):
            self.assertTrue(analyze('X.java',src)[2])
        self.assertFalse(analyze('X.java','class X {} // native int run();')[2])
