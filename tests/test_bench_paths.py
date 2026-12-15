"""Contract tests for pure package path validation."""

import copy
import unittest

from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))
from bench_paths import module, validate_layout


class ModuleTests(unittest.TestCase):
    def test_valid_paths(self):
        cases = {
            'a.py': 'a',
            'Alpha_09.py': 'Alpha_09',
            'pkg/sub/File_2.py': 'pkg.sub.File_2',
            'pkg/__init__.py': 'pkg.__init__',
            'pkg/sub/__init__.py': 'pkg.sub.__init__',
            'Class/TRUE.py': 'Class.TRUE',
            '/'.join(['a'] * 8 + ['z.py']): '.'.join(['a'] * 8 + ['z']),
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(module(path), expected)

    def test_malformed_paths(self):
        paths = [
            '', 'a', 'a.PY', 'a.pyc', 'a.py.py', '.py', '__init__.py',
            '/a.py', 'a.py/', 'pkg//a.py', './a.py', 'pkg/../a.py',
            'pkg\\a.py', ' a.py', 'a.py ', 'pkg /a.py', 'a.py\n',
            'a\x00.py', 'a\nb.py', '_a.py', '1a.py', 'a-b.py',
            'a.b.py', 'é.py', 'Aé.py', 'K.py', 'Ａ.py',
            '_pkg/a.py', '1pkg/a.py', 'p-kg/a.py', 'p.kg/a.py',
            'é/a.py', '__init__/a.py', 'pkg/_sub/a.py',
            'class.py', 'async.py', 'await.py', 'True.py', 'None.py',
            'class/a.py', 'pkg/for/a.py', 'pkg/False.py',
            '/'.join(['a'] * 9 + ['z.py']),
        ]
        for path in paths:
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    module(path)

    def test_invalid_types(self):
        for value in [None, True, 0, 1.5, b'a.py', [], ['a.py'], {}, ()]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    module(value)


class LayoutTests(unittest.TestCase):
    def test_valid_layouts(self):
        layouts = [
            ['a.py'],
            ['pkg/__init__.py'],
            ['a/__init__.py', 'a/x.py'],
            ['a/x.py', 'a/__init__.py', 'a/sub/__init__.py', 'a/sub/y.py'],
            ['pkg/x.py', 'pkg/y.py', 'pkg/sub/z.py'],
            ['left/Thing.py', 'right/thing.py'],
            ['left/Pack/x.py', 'right/pack/y.py'],
            ['a.py', 'b/a.py'],
            ['foo.py', 'foobar/x.py'],
            ['/'.join(['a'] * 8 + ['z.py'])],
        ]
        for paths in layouts:
            with self.subTest(paths=paths):
                before = copy.deepcopy(paths)
                self.assertIsNone(validate_layout(paths))
                self.assertEqual(paths, before)

    def test_conflicting_layouts_in_both_orders(self):
        conflicts = [
            ['a.py', 'a.py'],
            ['a/__init__.py', 'a/__init__.py'],
            ['a.py', 'A.py'],
            ['A/x.py', 'a/y.py'],
            ['pkg/X.py', 'pkg/x.py'],
            ['pkg/Sub/x.py', 'pkg/sub/y.py'],
            ['a.py', 'a/b.py'],
            ['a.py', 'A/b.py'],
            ['a.py', 'a/__init__.py'],
            ['a.py', 'A/__init__.py'],
            ['pkg/x.py', 'pkg/X/y.py'],
            ['pkg/x.py', 'pkg/x/__init__.py'],
        ]
        for pair in conflicts:
            for paths in [pair, pair[::-1]]:
                with self.subTest(paths=paths):
                    before = copy.deepcopy(paths)
                    with self.assertRaises(ValueError):
                        validate_layout(paths)
                    self.assertEqual(paths, before)

    def test_invalid_layout_types(self):
        values = [
            None, True, 0, 1.5, '', 'a.py', b'a.py',
            (), ('a.py',), {}, {'a.py': None}, {'a.py'},
        ]
        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_layout(value)

    def test_empty_or_malformed_layouts_without_mutation(self):
        layouts = [
            [], [''], ['__init__.py'], ['pkg//x.py'], ['class/x.py'],
            ['ok.py', 'bad.PY'], ['ok.py', None], ['ok.py', True],
            ['ok.py', 42], ['ok.py', 1.5], ['ok.py', b'x.py'],
            ['ok.py', ['x.py']], ['ok.py', {'path': 'x.py'}],
            ['/'.join(['a'] * 9 + ['z.py'])],
        ]
        for paths in layouts:
            with self.subTest(paths=paths):
                before = copy.deepcopy(paths)
                with self.assertRaises(ValueError):
                    validate_layout(paths)
                self.assertEqual(paths, before)


if __name__ == '__main__':
    unittest.main()
