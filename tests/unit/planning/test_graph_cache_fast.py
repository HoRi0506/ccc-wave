"""Regression tests for import traversal and lexical cache eviction."""

import unittest
from unittest import mock

import unit  # noqa: F401
import analysis_cache as cache
import python_edges


class ImportTests(unittest.TestCase):
    def test_nested_imports(self):
        source = (
            "def outer(flag):\n"
            "    if flag:\n"
            "        import os.path\n"
            "    class Inner:\n"
            "        try:\n"
            "            from pkg.sub import item as alias\n"
            "        except ImportError:\n"
            "            import caf\u00e9\n"
        )
        self.assertEqual(python_edges.imports(source), ["caf\u00e9", "os", "pkg"])
        self.assertEqual(
            python_edges.imports(source, qualified=True),
            ["caf\u00e9", "os", "os.path", "pkg", "pkg.sub", "pkg.sub.item"],
        )

    def test_unsafe_calls_are_uncertain(self):
        for expression in (
            "eval('1')",
            "exec('1')",
            "__import__('x')",
            "loader.import_module('x')",
            "factory().builtins.eval('1')",
            "print([1, {'key': eval('1')}])",
            "lambda value=eval('1'): value",
            "f'{eval(\"1\")}'",
        ):
            with self.subTest(expression=expression):
                self.assertIsNone(python_edges.imports(f"import os\n{expression}\n"))

    def test_uncalled_unsafe_names_are_allowed(self):
        source = "import os\nfirst = eval\nsecond = loader.import_module\n"
        self.assertEqual(python_edges.imports(source), ["os"])

    def test_uncertain_imports(self):
        for source in ("from . import x\n", "from .a import x\n",
                       "from a import *\n", "import (\n"):
            with self.subTest(source=source):
                self.assertIsNone(python_edges.imports(source))


class CacheTests(unittest.TestCase):
    def setUp(self):
        cache.clear_cache()
        self.addCleanup(cache.clear_cache)
        self.calls = []

    def analyzer(self, name, text):
        self.calls.append(name)
        return text.split(), (), False

    def setup_analyzer(self):
        # Bound methods are recreated per access; the cache keys on identity.
        analyzer = self.analyzer
        return lambda name, text="symbol", digest="digest": cache.analyze_cached(
            "session", "/root", name, digest, analyzer, text)

    def test_digest_controls_reuse(self):
        analyze = self.setup_analyzer()
        first = analyze("n0", "old", "d0")
        self.assertIs(analyze("n0", "old", "d0"), first)
        self.assertEqual(self.calls, ["n0"])
        self.assertEqual(analyze("n0", "new", "d1"), (("new",), frozenset(), False))
        self.assertEqual(self.calls, ["n0", "n0"])

    def test_entry_pressure_evicts_least_recent_without_policy(self):
        analyze = self.setup_analyzer()
        with mock.patch.object(cache, "_MAX_ENTRIES", 2), \
                mock.patch.object(cache.graph_policy, "eviction_count") as policy:
            for name in ("n0", "n1", "n0", "n2"):
                analyze(name)
            self.assertEqual(cache.cache_info().entries, 2)
            analyze("n0")
            self.assertEqual(self.calls, ["n0", "n1", "n2"])
            analyze("n1")
            self.assertEqual(self.calls, ["n0", "n1", "n2", "n1"])
        policy.assert_not_called()

    def test_byte_pressure_evicts_batch_with_policy_or_fallback(self):
        analyze = self.setup_analyzer()
        large = "symbol " * 200
        policies = (("native", cache.graph_policy.eviction_count),
                    ("fallback", lambda *_: None))
        for label, implementation in policies:
            with self.subTest(policy=label):
                cache.clear_cache()
                analyze("big", large)
                large_weight = cache.cache_info().estimated_bytes
                cache.clear_cache()
                weights = []
                for name in ("n0", "n1", "n2", "n3"):
                    before = cache.cache_info().estimated_bytes
                    analyze(name)
                    weights.append(cache.cache_info().estimated_bytes - before)
                limit = large_weight + sum(weights[2:])
                with mock.patch.object(cache, "_MAX_BYTES", limit), \
                        mock.patch.object(cache.graph_policy, "eviction_count",
                                          side_effect=implementation) as policy:
                    analyze("big", large)
                policy.assert_called_once_with(
                    cache._MAX_ENTRIES - 1, sum(weights[2:]), weights)
                self.assertEqual(cache.cache_info(), (3, limit))
                self.calls.clear()
                for name in ("n2", "n3", "big"):
                    analyze(name, large if name == "big" else "symbol")
                self.assertEqual(self.calls, [])

    def test_clear_during_analysis_discards_pending_row(self):
        def analyzer(name, text):
            cache.clear_cache()
            return (name,), (), False

        row = cache.analyze_cached("session", "/root", "n0", "d0", analyzer, "")
        self.assertEqual(row, (("n0",), frozenset(), False))
        self.assertEqual(cache.cache_info(), (0, 0))
