"""Flat-import coverage for optional native graph policies."""

import ast
import struct
import sys
import types
import unittest
from unittest import mock

import analysis_cache as cache
import graph_policy
import python_edges


def _analyze(name, text):
    return ("symbol",), frozenset(("reference",)), False


class GraphPolicyTests(unittest.TestCase):
    def setUp(self):
        self.exports = {}
        self.requests = []
        self.native = types.SimpleNamespace(_load=lambda: self.exports)
        self.addCleanup(cache.clear_cache)
        patcher = mock.patch.dict(sys.modules, {"native_metrics": self.native})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (("_MAX_ENTRIES", 512), ("_MAX_BYTES", 8 * 1024 * 1024)):
            patcher = mock.patch.object(cache, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        cache.clear_cache()

    def _insert(self, name):
        return cache.analyze_cached("session", "root", name, "digest", _analyze, "pass")

    def _pressure(self, count, remove):
        cache.clear_cache()
        cache._MAX_BYTES = 8 * 1024 * 1024
        for index in range(count):
            self._insert("m%03d" % index)
        self._insert("new0")
        _, (_, self.incoming_weight) = cache._ROWS.popitem(last=True)
        cache._retained_bytes -= self.incoming_weight
        keys = tuple(cache._ROWS)
        weights = [record[1] for record in cache._ROWS.values()]
        cache._MAX_BYTES = (cache._retained_bytes - sum(weights[:remove])
                            + self.incoming_weight)
        return keys, weights

    def _native_eviction(self, data, size):
        words = struct.unpack("<" + "Q" * (len(data) // 8), data)
        self.requests.append((size, words))
        allowed, available = words[:2]
        weights = words[2:]
        total = sum(weights)
        for removed in range(len(weights) + 1):
            if len(weights) - removed <= allowed and total <= available:
                return removed
            total -= weights[removed]

    def _assert_cache(self, keys, removed):
        self.assertEqual(tuple(key[2] for key in cache._ROWS),
                         tuple(key[2] for key in keys[removed:]) + ("new0",))
        self.assertLessEqual(len(cache._ROWS), cache._MAX_ENTRIES)
        self.assertLessEqual(cache._retained_bytes, cache._MAX_BYTES)
        self.assertEqual(cache._retained_bytes,
                         sum(record[1] for record in cache._ROWS.values()))

    def _fallback(self, source, qualified=False):
        self.exports.clear()
        expected = python_edges.imports(source, qualified=qualified)
        self.exports["ccc_py_plain"] = lambda data, size: 1
        with mock.patch.object(python_edges.ast, "parse", wraps=ast.parse) as parse:
            self.assertEqual(python_edges.imports(source, qualified=qualified), expected)
            parse.assert_called_once_with(source)

    def test_plain_fast_path(self):
        native = mock.Mock(return_value=1)
        self.exports["ccc_py_plain"] = native
        sources = ("\n", " \t# comment\n", "pass # comment\npass",
                   "_a=0\n__ = 999999999\t# yes\n_0 = 1", "#" + "x" * 81919)
        with mock.patch.object(python_edges.ast, "parse", side_effect=AssertionError):
            for source in sources:
                self.assertEqual(python_edges.imports(source, qualified=True), [])
        self.assertEqual(native.call_count, len(sources))
        for call, source in zip(native.call_args_list, sources):
            self.assertEqual(call.args, (source.encode("ascii"), len(source)))

    def test_uncertain_grammar_uses_ast(self):
        sources = ("", "#" + "x" * 81920, "# Unicode: é", "pass\r\n", "\x00",
                   "\v", "#\x7f", " pass", " _a=1", "_=1", "_a=01",
                   "_a=1000000000", "_a=-1", "_a=1;pass", "class=1",
                   "import alpha.beta\n" + "# padding\n" * 1000,
                   "from alpha import beta", "from . import beta",
                   "from alpha import *", "__import__('alpha')", "broken (")
        for source in sources:
            with self.subTest(source=source[:30]):
                self._fallback(source, qualified=True)

    def test_plain_tail_parses_only_import_line(self):
        for head in ("import a\n", "import a.b as c, d.e\n", "from a.b import c as d, e\n",
                     "from . import a\n", "import \u00e9\n", "import a b\n"):
            for size, tail in ((1024, "A=1\n_b = 2\n#"), (81920, "_b = 2\nA=1\n#")):
                source = (head + tail).ljust(size, "#")
                self.exports.clear()
                expected = python_edges.imports(source, qualified=True)
                self.exports["ccc_py_plain"] = lambda data, size: 1
                with mock.patch.object(python_edges.ast, "parse", wraps=ast.parse) as parse:
                    self.assertEqual(python_edges.imports(source, qualified=True), expected)
                    parse.assert_called_once_with(head)

    def test_uncertain_import_line_or_tail_uses_full_ast(self):
        for head in ("import\n", "import\ta\n", " import a\n", "import a;\n", "import a # x\n",
                     "import a\r\n", "import a \\\n", "from a import (\n", "import a, '\n",
                     "import a\n\n", "import a\n# x\n", "import a\nb=1\n",
                     "import a\n_a=f()\n", "import a\n_a=1\nimport b\n"):
            self._fallback((head + "_a=1\n#").ljust(1024, "#"), qualified=True)
        for size in (1023, 81921):
            self._fallback("import a\n_a=1\n#".ljust(size, "#"), qualified=True)

    def test_obvious_nonmatch_stops_at_first_line(self):
        with mock.patch.object(graph_policy, "_PLAIN_LINE",
                               wraps=graph_policy._PLAIN_LINE) as lines:
            self.assertFalse(graph_policy.plain_python("import x\n" + "#x\n" * 20000))
            self.assertEqual(lines.match.call_count, 1)

    def test_unsupported_types_keep_ast_behavior(self):
        class Text(str):
            pass
        native = mock.Mock(return_value=1)
        self.exports["ccc_py_plain"] = native
        for source in (b"_a=1", Text("_a=1")):
            with mock.patch.object(python_edges.ast, "parse", wraps=ast.parse) as parse:
                self.assertEqual(python_edges.imports(source), [])
                parse.assert_called_once_with(source)
        with self.assertRaises(TypeError):
            python_edges.imports(None)
        native.assert_not_called()

    def test_plain_missing_invalid_and_error_results_fall_back(self):
        helpers = [None, mock.Mock(side_effect=RuntimeError("optional helper"))]
        helpers.extend(mock.Mock(return_value=value)
                       for value in (None, True, False, 0, 2, -1, "1", 1.0))
        for helper in helpers:
            self.exports.clear()
            if helper is not None:
                self.exports["ccc_py_plain"] = helper
            with mock.patch.object(python_edges.ast, "parse", wraps=ast.parse) as parse:
                self.assertEqual(python_edges.imports("_a=1"), [])
                parse.assert_called_once_with("_a=1")

    def test_loader_errors_and_missing_module_fall_back(self):
        with mock.patch.object(self.native, "_load", side_effect=RuntimeError("load")):
            self.assertEqual(python_edges.imports("pass"), [])
            self.assertIsNone(graph_policy.eviction_count(0, 0, [1]))
        with mock.patch.dict(sys.modules, {"native_metrics": None}):
            self.assertEqual(python_edges.imports("pass"), [])
            self.assertIsNone(graph_policy.eviction_count(0, 0, [1]))

    def test_eviction_result_requires_exact_minimum_integer(self):
        for allowed, available, result in ((3, 15, 0), (2, 12, 1), (0, 0, 3)):
            self.exports["ccc_graph_evict"] = mock.Mock(return_value=result)
            self.assertEqual(graph_policy.eviction_count(allowed, available, [3, 5, 7]),
                             result)
        for result in (None, True, False, -1, 0, 2, 3, 4, 1.0, "1"):
            self.exports["ccc_graph_evict"] = mock.Mock(return_value=result)
            self.assertIsNone(graph_policy.eviction_count(2, 12, [3, 5, 7]))
        self.assertIsNone(graph_policy.eviction_count(0, 0, [1] * 129))
        self.assertIsNone(graph_policy.eviction_count(0, 0, []))
        self.assertIsNone(graph_policy.eviction_count(2 ** 64, 0, [1]))

    def test_single_eviction_never_packs_or_calls_native(self):
        keys, _ = self._pressure(8, 1)
        native = mock.Mock(return_value=1)
        self.exports["ccc_graph_evict"] = native
        with mock.patch.object(graph_policy.struct, "pack", side_effect=AssertionError):
            self._insert("new0")
        native.assert_not_called()
        self._assert_cache(keys, 1)

    def test_multiple_evictions_pack_reserved_budgets(self):
        keys, weights = self._pressure(8, 3)
        self.exports["ccc_graph_evict"] = self._native_eviction
        self._insert("new0")
        self._assert_cache(keys, 3)
        self.assertEqual(len(self.requests), 1)
        size, words = self.requests[0]
        self.assertEqual(size, len(words) * 8)
        self.assertEqual(words[:2], (511, sum(weights[3:])))
        self.assertEqual(words[2:], tuple(weights))

    def test_more_than_128_weights_use_bounded_batches(self):
        keys, weights = self._pressure(300, 140)
        self.exports["ccc_graph_evict"] = self._native_eviction
        self._insert("new0")
        self._assert_cache(keys, 140)
        self.assertEqual(len(self.requests), 2)
        first_size, first = self.requests[0]
        second_size, second = self.requests[1]
        self.assertEqual((first_size, second_size), (1040, 1040))
        self.assertEqual(first[:2], (339, 0))
        self.assertEqual(second[:2], (467, sum(weights[140:256])))
        self.assertEqual(first[2:], tuple(weights[:128]))
        self.assertEqual(second[2:], tuple(weights[128:256]))

    def test_eviction_fallback_matches_old_loop(self):
        helpers = [None, mock.Mock(side_effect=RuntimeError("optional helper"))]
        helpers.extend(mock.Mock(return_value=value)
                       for value in (None, True, False, -1, 0, 2, 4, 9, 3.0, "3"))
        for helper in helpers:
            self.exports.clear()
            keys, _ = self._pressure(8, 3)
            if helper is not None:
                self.exports["ccc_graph_evict"] = helper
            self._insert("new0")
            self._assert_cache(keys, 3)
            if helper is not None:
                helper.assert_called_once()

    def test_generation_and_immutable_rows_are_preserved(self):
        symbols, refs = ("symbol",), frozenset(("reference",))
        analyzer = mock.Mock(return_value=(symbols, refs, 1))
        row = cache.analyze_cached("s", "r", "n", "d", analyzer, "pass")
        self.assertIs(row[0], symbols)
        self.assertIs(row[1], refs)
        self.assertIs(row[2], True)
        self.assertIs(cache.analyze_cached("s", "r", "n", "d", analyzer, "pass"), row)
        analyzer.assert_called_once()
        def clearing(name, text):
            cache.clear_cache()
            return symbols, refs, False
        cache.analyze_cached("s", "r", "new", "d", clearing, "pass")
        self.assertEqual(cache.cache_info(), (0, 0))

    def test_entry_and_oversized_row_caps_are_preserved(self):
        native = mock.Mock(return_value=1)
        self.exports["ccc_graph_evict"] = native
        cache._MAX_ENTRIES = 2
        for name in ("m000", "m001", "m002"):
            self._insert(name)
        self.assertEqual(tuple(key[2] for key in cache._ROWS), ("m001", "m002"))
        cache.clear_cache()
        cache._MAX_BYTES = 1
        self._insert("huge")
        self.assertEqual(cache.cache_info(), (0, 0))
        native.assert_not_called()
