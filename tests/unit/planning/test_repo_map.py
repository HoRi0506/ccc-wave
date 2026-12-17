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
