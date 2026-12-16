# CCC cost preview
"""Behavioral tests for sol and opus."""
import unittest


from agent_cost import estimate


def price(provider, model, total, cached, output, written=None, hour=0):
    return estimate(dict(provider=provider, model=model), dict(
        input=total, cached=cached, output=output, cache_write=written, cache_hour=hour))


def opus(*args):
    return price('claude', 'claude-opus-5-5', *args)


def sol(*args):
    return price('codex', 'gpt-6.1-sol', *args)

MAX = 1000000000


class _IntSub(int):
    pass


BAD_VALUES = (True, False, 1.0, "1", None, [1], _IntSub(1), -1, MAX + 1)


class SolEstimateTests(unittest.TestCase):
    def test_exact_mixed_cache_total(self):
        self.assertEqual(sol(1000, 200, 50), 21200)

    def test_zero(self):
        self.assertEqual(sol(0, 0, 0), 0)

    def test_all_cached(self):
        self.assertEqual(sol(500, 500, 0), 500)

    def test_threshold_inclusive_uses_standard_rate(self):
        self.assertEqual(sol(272000, 0, 0), 5440000)
        self.assertEqual(sol(272000, 0, 1), 5440100)

    def test_above_threshold_doubles_inputs_and_raises_output(self):
        self.assertEqual(sol(272001, 0, 0), 10880040)
        self.assertEqual(sol(272001, 1, 10), 10881502)

    def test_inclusive_upper_bound(self):
        self.assertEqual(sol(MAX, 0, 0), 40 * MAX)
        self.assertEqual(sol(MAX, MAX, MAX), 152000000000)

    def test_cached_exceeds_total(self):
        self.assertIsNone(sol(10, 11, 0))

    def test_invalid_values_each_position(self):
        for bad in BAD_VALUES:
            for args in ((bad, 0, 0), (MAX, bad, 0), (0, 0, bad)):
                with self.subTest(args=args):
                    self.assertIsNone(sol(*args))

    def test_result_is_exact_int(self):
        self.assertIs(type(sol(272001, 1, 10)), int)


class OpusEstimateTests(unittest.TestCase):
    def test_exact_mixed_cache_total(self):
        self.assertEqual(opus(1000, 200, 50, 100), 43400)

    def test_zero(self):
        self.assertEqual(opus(0, 0, 0, 0), 0)

    def test_written_only(self):
        self.assertEqual(opus(100, 0, 0, 100), 5000)

    def test_cached_plus_written_equal_total(self):
        self.assertEqual(opus(100, 60, 10, 40), 4120)

    def test_no_long_context_change(self):
        self.assertEqual(opus(272000, 0, 0, 0), 10880000)
        self.assertEqual(opus(272001, 0, 0, 0), 10880040)
        self.assertEqual(opus(272001, 0, 1, 0), 10880240)

    def test_inclusive_upper_bound(self):
        self.assertEqual(
            opus(MAX, MAX // 2, MAX, MAX // 2), 226000000000)
        self.assertEqual(opus(MAX, 0, MAX, 0), 240000000000)

    def test_cached_plus_written_exceeds_total(self):
        self.assertIsNone(opus(100, 60, 0, 41))
        self.assertIsNone(opus(10, 11, 0, 0))
        self.assertIsNone(opus(10, 0, 0, 11))

    def test_invalid_values_each_position(self):
        for bad in BAD_VALUES:
            for args in ((bad, 0, 0, 0), (MAX, bad, 0, 0),
                         (0, 0, bad, 0), (MAX, 0, 0, bad)):
                with self.subTest(args=args):
                    self.assertIsNone(opus(*args))

    def test_result_is_exact_int(self):
        self.assertIs(type(opus(1000, 200, 50, 100)), int)


class CostTests(unittest.TestCase):
    def test_default(self):
        self.assertEqual(opus(100,10,5,20),4820)
        self.assertEqual(opus(100,10,5,20,0),4820)
    def test_hour(self):
        self.assertEqual(opus(100,10,5,20,10),5120)
        self.assertEqual(opus(100,10,5,20,20),5420)
        self.assertEqual(opus(1_000_000_000,0,0,1_000_000_000,1_000_000_000),80_000_000_000)
    def test_invalid(self):
        for x in (None, True, -1, 21, 1.0,'0'):
            self.assertIsNone(opus(100,10,5,20,x))
        self.assertIsNone(opus(100,90,5,20))

    def test_new_model_and_unknown(self):
        from unittest.mock import patch
        from agent_cost import PRICES, Rates
        with patch.dict(PRICES, {('test', 'mini'): ((0, Rates(5, 1, 20, 8)),)}):
            self.assertEqual(price('test', 'mini', 10, 2, 4), 122)
            self.assertIsNone(price('codex', 'mini', 10, 2, 4))
        self.assertIsNone(price('test', 'mini', 10, 2, 4))

    def test_validated_ttl(self):
        import json
        from agent_cost import extend
        from call_cost import cache_saving
        role = dict(provider='claude', model='claude-opus-5-5')
        counts = dict(input=100, cached=10, output=5, cache_write=20)
        for hour in (10, True, -1, 11):
            detail = dict(ephemeral_5m_input_tokens=10, ephemeral_1h_input_tokens=hour)
            extend('claude', json.dumps(dict(usage=dict(cache_creation=detail))), counts)
            if hour == 10:
                self.assertEqual(cache_saving(role, counts), -120)
            else:
                self.assertIsNone(estimate(role, counts))


if __name__ == "__main__":
    unittest.main()
