"""Provider-level usage aggregation tests."""
import unittest

import cache_report


KEYS = {"input", "cached", "output", "hit", "missing", "writes", "write_share"}


def _s(provider, **usage):
    return {"provider": provider, "usage": usage}


class ByProviderTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(cache_report.by_provider([]), {})

    def test_mixed_providers(self):
        result = cache_report.by_provider([
            _s("claude", input=100, cached=60, cache_write=20, output=10),
            _s("codex", input=200, cached=120, output=30),
            _s("claude", input=50, cached=0, cache_write=50, output=5),
        ])
        self.assertEqual(set(result), {"claude", "codex"})
        claude, codex = result["claude"], result["codex"]
        self.assertEqual(set(claude), KEYS)
        self.assertEqual(set(codex), KEYS)
        self.assertEqual((claude["input"], claude["cached"], claude["output"]), (150, 60, 15))
        self.assertAlmostEqual(claude["hit"], 60 / 150)
        self.assertEqual((claude["missing"], claude["writes"]), (0, 70))
        self.assertAlmostEqual(claude["write_share"], 70 / 150)
        self.assertEqual((codex["input"], codex["cached"], codex["output"]), (200, 120, 30))
        self.assertAlmostEqual(codex["hit"], 0.6)
        self.assertEqual(codex["missing"], 0)
        self.assertIsNone(codex["writes"])
        self.assertIsNone(codex["write_share"])

    def test_only_present_providers(self):
        result = cache_report.by_provider([_s("codex", input=4, cached=1, output=1)])
        self.assertEqual(set(result), {"codex"})

    def test_invalid_rows_counted_and_excluded(self):
        result = cache_report.by_provider([
            {"provider": "claude"},
            {"provider": "claude", "usage": None},
            _s("claude", input=True, cached=0, output=1),
            _s("claude", input=10, cached=-1, output=1),
            _s("claude", input=10, cached=11, output=1),
            _s("claude", input=10, cached=5, cache_write=6, output=1),
            _s("claude", input=10, cached=0, output=1.0),
            _s("claude", input=10, cached=2, cache_write=4, output=3),
        ])["claude"]
        self.assertEqual(result["missing"], 7)
        self.assertEqual((result["input"], result["cached"], result["output"]), (10, 2, 3))
        self.assertAlmostEqual(result["hit"], 0.2)
        self.assertEqual(result["writes"], 4)
        self.assertAlmostEqual(result["write_share"], 0.4)

    def test_any_valid_row_without_write_makes_writes_unknown(self):
        for last in ({}, {"cache_write": None}):
            result = cache_report.by_provider([
                _s("claude", input=10, cached=0, cache_write=5, output=1),
                _s("claude", input=10, cached=3, output=1, **last),
            ])["claude"]
            self.assertEqual(result["input"], 20)
            self.assertIsNone(result["writes"], last)
            self.assertIsNone(result["write_share"], last)

    def test_invalid_row_without_write_does_not_hide_writes(self):
        result = cache_report.by_provider([
            _s("codex", input=10, cached=0, cache_write=5, output=1),
            _s("codex", input=-1, cached=0, output=0),
        ])["codex"]
        self.assertEqual((result["missing"], result["writes"]), (1, 5))
        self.assertAlmostEqual(result["write_share"], 0.5)

    def test_no_valid_rows(self):
        result = cache_report.by_provider([
            {"provider": "codex"},
            _s("codex", input=1, cached=2, cache_write=0, output=0),
        ])
        self.assertEqual(result, {"codex": {
            "input": 0, "cached": 0, "output": 0, "hit": None,
            "missing": 2, "writes": None, "write_share": None,
        }})

    def test_zero_input_with_known_writes(self):
        result = cache_report.by_provider([
            _s("claude", input=0, cached=0, cache_write=0, output=9),
        ])["claude"]
        self.assertEqual((result["output"], result["writes"], result["missing"]), (9, 0, 0))
        self.assertIsNone(result["hit"])
        self.assertIsNone(result["write_share"])

    def test_extra_usage_keys_ignored(self):
        result = cache_report.by_provider([
            _s("codex", input=8, cached=2, cache_write=2, output=1, model="m"),
        ])["codex"]
        self.assertEqual((result["missing"], result["writes"]), (0, 2))
        self.assertAlmostEqual(result["write_share"], 0.25)


if __name__ == "__main__":
    unittest.main()
