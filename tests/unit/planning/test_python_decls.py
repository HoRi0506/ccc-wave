"""Unit tests for the Python declaration fast path; no live library needed."""
import ctypes
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest import mock

CODE_GRAPH = Path(__file__).resolve().parents[3] / 'wave' / 'planning' / 'code_graph'
if str(CODE_GRAPH) not in sys.path:
    sys.path.insert(0, str(CODE_GRAPH))

import graph_lex  # noqa: E402
import python_decls  # noqa: E402

DECL = graph_lex.DECL
SOURCE = 'class A\ndef run\n'
SPANS = [(6, 7), (12, 15)]
UNSET = object()


def scanner(spans=None, count=UNSET):
    """Return a mock native scanner, correct unless spans or count is given."""
    def scan(data, size, output, capacity):
        assert type(data) is bytes and size == len(data)
        assert capacity == len(output) == 2 * ((size + 1) // 4 + 1)
        found = spans
        if found is None:
            found = [m.span(1) for m in DECL.finditer(data.decode('ascii'))]
        for index, value in enumerate(v for span in found for v in span):
            output[index] = value
        return len(found) if count is UNSET else count
    return mock.Mock(side_effect=scan)


def use(function):
    return mock.patch.object(python_decls, '_native_function',
                             return_value=function)


class BrokenFinder:
    """Import hook that makes native_metrics fail while being imported."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name == 'native_metrics':
            raise OSError('broken library')
        return None


class DeclaredNamesTest(unittest.TestCase):
    def assert_silent(self, source):
        with mock.patch.object(python_decls.LOG, 'warning') as warning:
            result = python_decls.declared_names(source, DECL)
        warning.assert_not_called()
        self.assertEqual(result, DECL.findall(source))

    def assert_logged_fallback(self, source=SOURCE):
        with self.assertLogs(python_decls.LOG, 'WARNING') as logs:
            result = python_decls.declared_names(source, DECL)
        self.assertEqual(result, DECL.findall(source))
        self.assertEqual(len(logs.output), 1)
        return logs.output[0]

    def test_valid_results_match_regex(self):
        sources = (
            SOURCE, 'x', 'def', 'def ', 'value = 1\n', 'xclass A', 'class_ A',
            'def class Foo', 'class class class X', 'function fn type T',
            'class \t\r\n B', 'class\x1cA', 'def\x00a def b', 'fn a',
            'fn a ' * 1000)
        for source in sources:
            with self.subTest(source=source[:30]):
                function = scanner()
                with use(function):
                    self.assert_silent(source)
                function.assert_called_once()

    def test_keyword_overlap_is_non_overlapping(self):
        with use(scanner()):
            self.assertEqual(
                python_decls.declared_names('def class Foo', DECL), ['class'])
            self.assertEqual(
                python_decls.declared_names('class class class X', DECL),
                ['class', 'X'])

    def test_overlapping_native_match_is_rejected(self):
        with use(scanner([(4, 9), (10, 13)])):
            self.assert_logged_fallback('def class Foo')

    def test_native_result_avoids_findall(self):
        pattern = mock.Mock(wraps=DECL)
        with use(scanner()):
            self.assertEqual(
                python_decls.declared_names(SOURCE, pattern), ['A', 'run'])
        pattern.findall.assert_not_called()

    def test_invalid_spans_fall_back(self):
        cases = {
            'none': [], 'missing last': SPANS[:1], 'missing first': SPANS[1:],
            'extra': SPANS + [(0, 5)], 'order': SPANS[::-1],
            'duplicate': [SPANS[0], SPANS[0]],
            'out of range': [SPANS[0], (12, 99)],
            'truncated': [SPANS[0], (12, 14)],
            'inverted': [(7, 6), SPANS[1]], 'empty': [(6, 6), SPANS[1]],
        }
        for label, spans in cases.items():
            with self.subTest(label), use(scanner(spans)):
                self.assert_logged_fallback()

    def test_invalid_counts_fall_back(self):
        limit = (len(SOURCE) + 1) // 4 + 1
        for count in (-1, limit + 1, 2 ** 62, True, 2.0, None, '2'):
            with self.subTest(count=count), use(scanner(count=count)):
                self.assert_logged_fallback()

    def test_scanner_error_is_logged_without_payload(self):
        with use(mock.Mock(side_effect=ValueError(SOURCE))):
            message = self.assert_logged_fallback()
        self.assertIn('ValueError', message)
        self.assertNotIn('class A', message)

    def test_size_and_unicode_boundaries(self):
        limit = python_decls.MAX_NATIVE_BYTES
        cases = (
            ('', False), ('class \u00c9t\u00e9', False), ('class A # \u2028', False),
            ('class A'.ljust(limit), True), ('class A'.ljust(limit + 1), False))
        for source, native in cases:
            with self.subTest(size=len(source), native=native):
                function = scanner()
                with use(function):
                    self.assert_silent(source)
                self.assertEqual(function.called, native)


class NativeLoadingTest(DeclaredNamesTest):
    """Loading failures, exercised through the real _native_function."""

    def loaded(self, load):
        module = types.ModuleType('native_metrics')
        module._load = load
        return mock.patch.dict(sys.modules, {'native_metrics': module})

    def test_loaded_function_is_used(self):
        function = scanner()
        with self.loaded(lambda: {python_decls.NATIVE_NAME: function}):
            self.assert_silent(SOURCE)
        function.assert_called_once()

    def test_missing_accelerator_is_silent(self):
        for functions in (None, {}, {'other': scanner()}):
            with self.subTest(functions=functions):
                with self.loaded(lambda: functions):
                    self.assert_silent(SOURCE)
        with mock.patch.dict(sys.modules, {'native_metrics': None}):
            self.assert_silent(SOURCE)

    def test_import_time_oserror_is_logged(self):
        with mock.patch.dict(sys.modules):
            sys.modules.pop('native_metrics', None)
            with mock.patch.object(sys, 'meta_path',
                                   [BrokenFinder] + sys.meta_path):
                self.assertIn('OSError', self.assert_logged_fallback())

    def test_load_errors_are_logged(self):
        errors = (OSError('bad'), ModuleNotFoundError('gone', name='other'))
        for error in errors:
            with self.subTest(error=error):
                with self.loaded(mock.Mock(side_effect=error)):
                    self.assertIn(type(error).__name__,
                                  self.assert_logged_fallback())

    def test_bind_sets_abi_and_tolerates_old_library(self):
        function = types.SimpleNamespace()
        functions = {}
        python_decls.bind(
            types.SimpleNamespace(ccc_graph_decls=function), functions, ctypes)
        self.assertIs(functions['ccc_graph_decls'], function)
        self.assertEqual(function.argtypes, [
            ctypes.c_char_p, ctypes.c_int64,
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64])
        self.assertIs(function.restype, ctypes.c_int64)
        functions = {}
        python_decls.bind(types.SimpleNamespace(), functions, ctypes)
        self.assertEqual(functions, {})

    def test_import_does_not_need_ctypes(self):
        code = ('import sys; sys.path.insert(0, sys.argv[1]); '
                'sys.modules["ctypes"] = None; import python_decls')
        subprocess.run([sys.executable, '-I', '-c', code, str(CODE_GRAPH)],
                       check=True, timeout=60)


class AnalyzeRoutingTest(unittest.TestCase):
    def test_python_uses_only_the_new_scanner(self):
        function = scanner()
        with use(function), \
                mock.patch.object(graph_lex, '_native_scan') as old_scan, \
                mock.patch.object(graph_lex, '_native_function') as old_function, \
                mock.patch.object(graph_lex, 'imports',
                                  return_value=['pkg.mod']) as imports:
            result = graph_lex.analyze('a.py', SOURCE)
        self.assertEqual(result, (['A', 'run'], {'pkg.mod'}, False))
        function.assert_called_once()
        old_scan.assert_not_called()
        old_function.assert_not_called()
        imports.assert_called_once_with(SOURCE, qualified=True)

    def test_invalid_python_keeps_symbols_and_is_uncertain(self):
        with use(scanner()), \
                mock.patch.object(graph_lex, 'imports', return_value=None):
            self.assertEqual(graph_lex.analyze('a.py', 'def broken(:\n'),
                             (['broken'], set(), True))

    def test_other_languages_keep_the_old_scanner(self):
        for name in ('a.rs', 'a.c', 'a.java', 'a.ts'):
            with self.subTest(name), \
                    mock.patch.object(graph_lex, 'declared_names') as new, \
                    mock.patch.object(graph_lex, '_native_function',
                                      return_value=None) as old:
                symbols, words, uncertain = graph_lex.analyze(name, 'struct A')
            self.assertEqual((symbols, words, uncertain),
                             (['A'], {'struct', 'A'}, False))
            old.assert_called_once_with()
            new.assert_not_called()


if __name__ == '__main__':
    unittest.main()
