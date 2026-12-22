import unittest
from unittest.mock import patch

import agent_cost
import terra_rates


ROLE = {'provider': 'codex', 'model': 'gpt-6.1-terra'}


class TerraRatesTests(unittest.TestCase):
    def cost(self, **changes):
        usage = {'input': 0, 'cached': 0, 'output': 0}
        usage.update(changes)
        return agent_cost.estimate(ROLE, usage)

    def test_short_prices_and_single_rounding(self):
        cases = (
            ({}, 0),
            ({'input': 1}, 10),
            ({'input': 1, 'cached': 1}, 1),
            ({'input': 2, 'cached': 2}, 1),
            ({'output': 1}, 50),
            ({'input': 1, 'cache_write': 1}, 13),
            ({'input': 2, 'cache_write': 2}, 25),
            ({'input': 2, 'cached': 1, 'cache_write': 1}, 13),
            ({'input': 3, 'cached': 1, 'cache_write': 1}, 23),
            ({'input': 3, 'cached': 1, 'cache_write': 1,
              'output': 1}, 73),
        )
        for usage, expected in cases:
            with self.subTest(usage=usage):
                result = self.cost(**usage)
                self.assertEqual(result, expected)
                self.assertIs(type(result), int)

    def test_tier_boundary_and_each_long_coefficient(self):
        cases = (
            ({'input': 272_000}, 2_720_000),
            ({'input': 272_001}, 5_440_020),
            ({'input': 272_000, 'cached': 272_000}, 136_000),
            ({'input': 272_001, 'cached': 272_001}, 272_001),
            ({'input': 272_000, 'cache_write': 272_000}, 3_400_000),
            ({'input': 272_001, 'cache_write': 272_001}, 6_800_025),
            ({'input': 272_000, 'output': 1}, 2_720_050),
            ({'input': 272_001, 'output': 1}, 5_440_095),
            ({'input': 272_000, 'cached': 1, 'cache_write': 1,
              'output': 1}, 2_720_043),
            ({'input': 272_001, 'cached': 1, 'cache_write': 1,
              'output': 1}, 5_440_081),
        )
        for usage, expected in cases:
            with self.subTest(usage=usage):
                self.assertEqual(self.cost(**usage), expected)

    def test_tier_uses_total_including_cache(self):
        self.assertEqual(
            self.cost(input=272_001, cached=272_000), 272_020)
        self.assertEqual(
            self.cost(input=272_001, cache_write=272_000), 6_800_020)
        self.assertEqual(self.cost(output=272_001), 13_600_050)

    def test_missing_or_none_write_defaults_to_zero(self):
        self.assertEqual(self.cost(input=1), 10)
        self.assertEqual(self.cost(input=1, cache_write=None), 10)
        self.assertEqual(self.cost(input=1, cache_write=0, cache_hour=0), 10)

    def test_strict_count_validation(self):
        for field in ('input', 'cached', 'output', 'cache_write', 'cache_hour'):
            for invalid in (True, False, -1, 1_000_000_001, 0.0, '0', [], {}):
                with self.subTest(field=field, invalid=invalid):
                    self.assertIsNone(self.cost(**{field: invalid}))
        for field in ('input', 'cached', 'output', 'cache_hour'):
            with self.subTest(field=field, invalid=None):
                self.assertIsNone(self.cost(**{field: None}))

    def test_required_counts(self):
        for missing in ('input', 'cached', 'output'):
            usage = {'input': 0, 'cached': 0, 'output': 0}
            del usage[missing]
            with self.subTest(missing=missing):
                self.assertIsNone(agent_cost.estimate(ROLE, usage))

    def test_inconsistent_cache_and_unsupported_hour(self):
        cases = (
            {'cached': 1},
            {'cache_write': 1},
            {'input': 1, 'cached': 1, 'cache_write': 1},
            {'cache_hour': 1},
            {'input': 1, 'cache_write': 1, 'cache_hour': 1},
            {'input': 1, 'cache_write': 1, 'cache_hour': 2},
        )
        for usage in cases:
            with self.subTest(usage=usage):
                self.assertIsNone(self.cost(**usage))

    def test_maximum_valid_counts(self):
        self.assertEqual(self.cost(output=1_000_000_000), 50_000_000_000)
        self.assertEqual(
            self.cost(input=1_000_000_000, output=1_000_000_000),
            95_000_000_000)
        self.assertEqual(
            self.cost(input=1_000_000_000, cached=1_000_000_000,
                      output=1_000_000_000),
            76_000_000_000)
        self.assertEqual(
            self.cost(input=1_000_000_000, cache_write=1_000_000_000,
                      output=1_000_000_000),
            100_000_000_000)

    def test_exact_role_without_aliases(self):
        usage = {'input': 1, 'cached': 0, 'output': 0}
        roles = (
            {'provider': 'claude', 'model': 'gpt-6.1-terra'},
            {'provider': 'codex', 'model': 'terra'},
            {'provider': 'codex', 'model': 'gpt-6.1-terra-latest'},
            {'provider': 'codex', 'model': 'GPT-6.1-TERRA'},
            {'model': 'gpt-6.1-terra'},
            {'provider': 'codex'},
            {'provider': 'codex', 'model': None},
            None,
            [],
        )
        for role in roles:
            with self.subTest(role=role):
                self.assertIsNone(agent_cost.estimate(role, usage))
        for invalid_usage in (None, [], ''):
            with self.subTest(usage=invalid_usage):
                self.assertIsNone(agent_cost.estimate(ROLE, invalid_usage))

    def test_terra_is_scalar_only(self):
        identity = ('codex', 'gpt-6.1-terra')
        self.assertNotIn(identity, agent_cost._MODEL_IDS)
        with patch.object(agent_cost, 'call',
                          side_effect=AssertionError('native call')):
            self.assertEqual(self.cost(input=1), 10)
            self.assertEqual(self.cost(input=272_001), 5_440_020)
            self.assertIsNone(self.cost(cached=1))

    def test_flat_helper_defaults_and_validation(self):
        self.assertEqual(terra_rates.calculate(1, 0, 0), 10)
        self.assertEqual(terra_rates.calculate(2, 1, 0, 1), 13)
        self.assertEqual(terra_rates.calculate(272_001, 1, 1, 1), 5_440_081)
        self.assertIsNone(terra_rates.calculate(1, 0, 0, None))
        self.assertIsNone(terra_rates.calculate(1, 0, 0, 1, 1))
        self.assertIsNone(terra_rates.calculate(True, 0, 0))

    def test_existing_sol_and_opus_prices(self):
        cases = (
            ('codex', 'gpt-6.1-sol',
             {'input': 1, 'cached': 0, 'output': 0}, 20),
            ('codex', 'gpt-6.1-sol',
             {'input': 272_000, 'cached': 0, 'output': 0}, 5_440_000),
            ('codex', 'gpt-6.1-sol',
             {'input': 272_001, 'cached': 0, 'output': 1}, 10_880_190),
        )
        with patch.object(agent_cost, 'call', None):
            for provider, model, usage, expected in cases:
                with self.subTest(model=model, usage=usage):
                    self.assertEqual(agent_cost.estimate(
                        {'provider': provider, 'model': model}, usage), expected)
            for model in ('claude-opus-5-5', 'claude-opus-5-6'):
                role = {'provider': 'claude', 'model': model}
                usage = {'input': 1, 'cached': 0, 'output': 0}
                with self.subTest(model=model):
                    self.assertIsNone(agent_cost.estimate(role, usage))
                    usage['cache_write'] = 0
                    self.assertEqual(agent_cost.estimate(role, usage), 40)
                    usage.update(input=2, cache_write=1, cache_hour=1)
                    self.assertEqual(agent_cost.estimate(role, usage), 120)


if __name__ == '__main__':
    unittest.main()
