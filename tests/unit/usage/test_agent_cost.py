"""Regression coverage for per-agent reference cost routing."""

import unittest

from agent_cost import estimate


class AgentCostTest(unittest.TestCase):
    def test_codex_gpt_tier_boundary(self):
        agent = dict(provider="codex", model="gpt-6.1-sol")
        self.assertEqual(
            estimate(agent, dict(input=272000, cached=100, output=2)),
            5438300,
        )
        self.assertEqual(
            estimate(agent, dict(input=272001, cached=100, output=2)),
            10876540,
        )

    def test_claude_opus_cache_writes(self):
        agent = dict(provider="claude", model="claude-opus-5-5")
        self.assertEqual(
            estimate(
                agent,
                dict(input=100, cached=10, output=5, cache_write=20, cache_hour=10),
            ),
            5120,
        )
        self.assertIsNone(
            estimate(
                agent,
                dict(input=100, cached=10, output=5, cache_write=20, cache_hour=21),
            )
        )

    def test_mismatched_or_unknown_models(self):
        usage = dict(input=100, cached=10, output=5, cache_write=0, cache_hour=0)
        for provider, model in (
            ("claude", "gpt-6.1-sol"),
            ("codex", "claude-opus-5-5"),
            ("claude", "unknown"),
            ("codex", "unknown"),
        ):
            with self.subTest(provider=provider, model=model):
                self.assertIsNone(
                    estimate(dict(provider=provider, model=model), dict(usage))
                )


if __name__ == "__main__":
    unittest.main()
