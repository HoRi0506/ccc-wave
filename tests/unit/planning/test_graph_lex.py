"""Unit tests for the lexical helpers and their native-scanner boundary."""
import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

# Installed modules are flattened; make the source tree importable the same way.
WAVE = Path(__file__).resolve().parents[3] / 'wave'
for _directory in sorted({str(path.parent) for path in WAVE.rglob('*.py')}):
    if _directory not in sys.path:
        sys.path.append(_directory)

import graph_lex  # noqa: E402
import repo_map  # noqa: E402

REAL_DECL, REAL_WORD = graph_lex.DECL, graph_lex.WORD


def fake_native(data, size, output, capacity):
    """Reference implementation of the native contract."""
    text = data.decode('ascii')
    assert size == len(data) and capacity == len(output) == 3 * ((size + 1) // 2)
    captured = {match.start(1) for match in REAL_DECL.finditer(text)}
    count = 0
    for match in REAL_WORD.finditer(text):
        output[3 * count:3 * count + 3] = [
            match.start(), match.end(), int(match.start() in captured)]
        count += 1
    return count


def returning(count, triples=()):
    def function(_data, _size, output, _capacity):
        flat = [value for triple in triples for value in triple]
        output[:len(flat)] = flat
        return count
    return function


def use_native(function):
    return mock.patch.object(graph_lex, '_native_function', return_value=function)


class LanguageTests(unittest.TestCase):
    def both(self, name, source):
        with use_native(None):
            fallback = graph_lex.analyze(name, source)
        with use_native(fake_native):
            native = graph_lex.analyze(name, source)
        self.assertEqual(native, fallback)
        return fallback

    def test_c_headers_comments_and_function_order(self):
        source = ('#include "x/foo.h"\n// class Hidden\n'
                  'int run(int a) { }\nstruct S {};\n')
        symbols, words, uncertain = self.both('a.c', source)
        self.assertEqual(symbols, ['S', 'run'])
        self.assertEqual(words, {'foo.h', 'int', 'run', 'a', 'struct', 'S'})
        self.assertIs(uncertain, False)

    def test_suffixes_without_c_functions(self):
        source = '#include <foo.h>\nstruct S {};\nint run(int a) { }\n'
        for name in ('a.hxx', 'a.cxx', 'a.rs'):
            with self.subTest(name=name):
                symbols, words, _ = self.both(name, source)
                self.assertEqual(symbols, ['S'])
                self.assertIn('foo.h', words)

    def test_java_jni_is_uncertain_outside_comments(self):
        cases = (('class A { native int go(); }', True),
                 ('class A { void f() { System.loadLibrary("x"); } }', True),
                 ('class A { /* native int go(); */ }', False))
        for source, expected in cases:
            with self.subTest(source=source):
                symbols, _, uncertain = self.both('A.java', source)
                self.assertEqual(symbols[0], 'A')
                self.assertIs(uncertain, expected)

    def test_python_uses_qualified_imports(self):
        source = 'import os\nclass A: pass\ndef f(): pass\n'
        for deps, expected in ((['os'], ({'os'}, False)), (None, (set(), True))):
            with self.subTest(deps=deps), mock.patch.object(
                    graph_lex, 'imports', return_value=deps) as imports:
                self.assertEqual(self.both('a.py', source), (['A', 'f'], *expected))
                imports.assert_called_with(source, qualified=True)

    def test_unknown_suffix_keeps_comments_and_strings(self):
        symbols, words, uncertain = self.both('a.ts', '// class Seen\n"text"')
        self.assertEqual((symbols, words, uncertain),
                         (['Seen'], {'class', 'Seen', 'text'}, False))

    def test_repeated_keywords_and_whitespace(self):
        cases = (('class class Foo', ['class']),
                 ('type type type x', ['type', 'x']),
                 ('struct\x1cX fn\n\t y', ['X', 'y']),
                 ('class-A subclass B fn', []),
                 ('class\x00A def _z9', ['_z9']),
                 (' ;', []))
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(self.both('a.txt', source)[0], expected)

    def test_long_repeated_keywords_do_not_overlap(self):
        for count, tail in ((4000, []), (4001, ['Foo'])):
            source = 'class ' * count + 'Foo'
            self.assertLessEqual(len(source), graph_lex.MAX_NATIVE_BYTES)
            with self.subTest(count=count), \
                    mock.patch.object(graph_lex.LOG, 'warning') as warning:
                symbols, words, uncertain = self.both('a.txt', source)
                self.assertEqual(symbols, ['class'] * 2000 + tail)
                self.assertEqual(symbols, REAL_DECL.findall(source))
                self.assertEqual(words, {'class', 'Foo'})
                self.assertIs(uncertain, False)
                # A warning would mean the native spans were rejected.
                warning.assert_not_called()

    def test_repo_map_api(self):
        self.assertIs(repo_map.analyze, graph_lex.analyze)
        for name in ('DECL', 'C_FUNC', 'NON_CODE'):
            self.assertIs(getattr(repo_map, name), getattr(graph_lex, name))


class NativeTests(unittest.TestCase):
    SOURCE = 'class A b'
    VALID = ((0, 5, 0), (6, 7, 1), (8, 9, 0))
    EXPECTED = (['A'], {'class', 'A', 'b'}, False)

    def test_success_skips_regex_tokenization(self):
        with use_native(returning(3, self.VALID)), \
                mock.patch.object(graph_lex, 'DECL') as decl, \
                mock.patch.object(graph_lex, 'WORD') as word:
            self.assertEqual(graph_lex.analyze('a.txt', self.SOURCE), self.EXPECTED)
        decl.findall.assert_not_called()
        word.findall.assert_not_called()

    def assert_fallback(self, function):
        with use_native(function), self.assertLogs('graph_lex', level='WARNING'):
            self.assertEqual(graph_lex.analyze('a.txt', self.SOURCE), self.EXPECTED)

    def test_invalid_counts_fall_back(self):
        for count in (-1, 6, True, 3.0, None):
            with self.subTest(count=count):
                self.assert_fallback(returning(count, self.VALID))

    def test_malformed_spans_fall_back(self):
        first, second, third = self.VALID
        cases = {
            'no words': (),
            'missing first': (second, third),
            'missing middle': (first, third),
            'missing last': (first, second),
            'bad flag value': (first, (6, 7, 2), third),
            'missing flag': (first, (6, 7, 0), third),
            'extra flag': (first, second, (8, 9, 1)),
            'past end': (first, second, (8, 10, 0)),
            'empty span': (first, (6, 6, 1), third),
            'reversed span': (first, (7, 6, 1), third),
            'wrong order': (second, first, third),
            'duplicate': (first, first, second, third),
            'split word': ((0, 2, 0), (2, 5, 0), second, third),
            'partial word': ((1, 5, 0), second, third),
            'includes separator': ((0, 6, 0), (7, 8, 0), third),
            'separator only': (first, (5, 6, 0), third),
        }
        for label, triples in cases.items():
            with self.subTest(label):
                self.assert_fallback(returning(len(triples), triples))

    def test_call_error_falls_back(self):
        for error in (OSError('fault'), ctypes.ArgumentError('type')):
            with self.subTest(error=error):
                self.assert_fallback(mock.Mock(side_effect=error))

    def test_size_and_ascii_boundaries(self):
        limit = graph_lex.MAX_NATIVE_BYTES
        self.assertEqual(limit, 81920)
        cases = (('', 0), ('a', 1), ('a' * limit, 1), ('a ' * (limit // 2), 1),
                 ('a' * (limit + 1), 0), ('class \u00c9t\u00e9', 0))
        for source, calls in cases:
            function = mock.Mock(side_effect=fake_native)
            with self.subTest(size=len(source)), use_native(function):
                self.assertEqual(
                    graph_lex.analyze('a.txt', source),
                    (REAL_DECL.findall(source), set(REAL_WORD.findall(source)), False))
                self.assertEqual(function.call_count, calls)

    def test_loader_results(self):
        function = object()
        cases = (({'ccc_graph_lex': function}, function), ({}, None), (None, None))
        for functions, expected in cases:
            module = SimpleNamespace(_load=lambda value=functions: value)
            with self.subTest(functions=functions), \
                    mock.patch.dict(sys.modules, {'native_metrics': module}):
                self.assertIs(graph_lex._native_function(), expected)

    def test_loader_absent_or_failing(self):
        with mock.patch.dict(sys.modules, {'native_metrics': None}), \
                mock.patch.object(graph_lex.LOG, 'warning') as warning:
            self.assertEqual(graph_lex.analyze('a.txt', self.SOURCE), self.EXPECTED)
        warning.assert_not_called()
        module = SimpleNamespace(_load=mock.Mock(side_effect=OSError('load')))
        with mock.patch.dict(sys.modules, {'native_metrics': module}), \
                self.assertLogs('graph_lex', level='WARNING'):
            self.assertEqual(graph_lex.analyze('a.txt', self.SOURCE), self.EXPECTED)

    def test_loader_import_error_falls_back(self):
        for error in (OSError('dlopen'), RuntimeError('init'), ImportError('broken'),
                      ModuleNotFoundError('dependency', name='dependency')):
            def find_spec(name, _path=None, _target=None, error=error):
                if name == 'native_metrics':
                    raise error
                return None

            finder = SimpleNamespace(find_spec=find_spec)
            with self.subTest(error=error), mock.patch.dict(sys.modules), \
                    mock.patch.object(sys, 'meta_path', [finder, *sys.meta_path]):
                sys.modules.pop('native_metrics', None)
                with self.assertLogs('graph_lex', level='WARNING'):
                    result = graph_lex.analyze('a.txt', self.SOURCE)
                self.assertEqual(result, self.EXPECTED)

    def test_bind(self):
        function, functions = SimpleNamespace(), {}
        graph_lex.bind(SimpleNamespace(ccc_graph_lex=function), functions, ctypes)
        self.assertIs(functions['ccc_graph_lex'], function)
        self.assertEqual(function.argtypes, [
            ctypes.c_char_p, ctypes.c_int64,
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64])
        self.assertIs(function.restype, ctypes.c_int64)
        missing = {}
        graph_lex.bind(SimpleNamespace(), missing, ctypes)
        self.assertEqual(missing, {})


if __name__ == '__main__':
    unittest.main()
