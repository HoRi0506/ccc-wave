"""Claude 5.6 price table: Opus 5.6 mirrors 5.5, Sonnet 5.6 is scalar only."""
import os
import sys
import unittest
from unittest import mock

try:
    import agent_cost
    import cost_pair
except ImportError:
    try:
        from wave.usage import agent_cost, cost_pair
    except ImportError:
        _HERE = os.path.dirname(os.path.abspath(__file__))
        _ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
        sys.path.insert(0, os.path.join(_ROOT, 'wave', 'usage'))
        import agent_cost
        import cost_pair

SONNET = {'provider': 'claude', 'model': 'claude-sonnet-5-6'}
OPUS56 = {'provider': 'claude', 'model': 'claude-opus-5-6'}
OPUS55 = {'provider': 'claude', 'model': 'claude-opus-5-5'}


def _usage(base, read, output, write, hour):
    return {'input': base + read + write, 'cached': read, 'output': output,
            'cache_write': write, 'cache_hour': hour}


def _forbidden(*args, **kwargs):
    raise AssertionError('native call not expected')


class SonnetScalarTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(agent_cost, 'call', _forbidden)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rates(self):
        rates = agent_cost.PRICES[('claude', 'claude-sonnet-5-6')]
        self.assertEqual(rates, ((0, agent_cost.Rates(
            input=20, read=1, output=100, write=25, hour=40, require_writes=True)),))

    def test_cli_sample_all_hour(self):
        # 2 input, 649 read, 113 output, 2772 1h creation -> USD 0.0122869.
        cost = agent_cost.estimate(SONNET, _usage(2, 649, 113, 2772, 2772))
        self.assertEqual(cost, 122869)

    def test_all_five_minute(self):
        cost = agent_cost.estimate(SONNET, _usage(2, 649, 113, 2772, 0))
        self.assertEqual(cost, 40 + 649 + 11300 + 2772 * 25)

    def test_mixed_ttl(self):
        cost = agent_cost.estimate(SONNET, _usage(10, 0, 0, 100, 40))
        self.assertEqual(cost, 200 + 60 * 25 + 40 * 40)

    def test_missing_cache_write_rejected(self):
        usage = _usage(2, 649, 113, 0, 0)
        del usage['cache_write']
        del usage['cache_hour']
        self.assertIsNone(agent_cost.estimate(SONNET, usage))

    def test_invalid_hour_rejected(self):
        self.assertIsNone(agent_cost.estimate(SONNET, _usage(2, 0, 0, 5, 6)))
        self.assertIsNone(agent_cost.estimate(SONNET, _usage(2, 0, 0, 5, None)))

    def test_unknown_models(self):
        usage = _usage(2, 649, 113, 2772, 2772)
        for role in ({'provider': 'claude', 'model': 'claude-sonnet-5-5'},
                     {'provider': 'codex', 'model': 'claude-sonnet-5-6'},
                     {'provider': 'claude'}, {}):
            self.assertIsNone(agent_cost.estimate(role, usage))


class OpusTest(unittest.TestCase):
    def test_opus55_preserved(self):
        self.assertEqual(agent_cost.PRICES[('claude', 'claude-opus-5-5')], ((0, agent_cost.Rates(
            40, 2, 200, 50, 80, require_writes=True)),))

    def test_opus56_matches_55(self):
        prices = agent_cost.PRICES
        self.assertEqual(prices[('claude', 'claude-opus-5-6')],
                         prices[('claude', 'claude-opus-5-5')])
        usage = _usage(2, 649, 113, 2772, 1000)
        with mock.patch.object(agent_cost, 'call', None):
            self.assertEqual(agent_cost.estimate(OPUS56, usage),
                             agent_cost.estimate(OPUS55, usage))


class NativeMappingTest(unittest.TestCase):
    def test_model_ids(self):
        ids = agent_cost._MODEL_IDS
        self.assertEqual(ids[('claude', 'claude-opus-5-6')], 2)
        self.assertEqual(ids[('claude', 'claude-opus-5-5')], 2)
        self.assertNotIn(('claude', 'claude-sonnet-5-6'), ids)
        models = cost_pair._MODELS
        self.assertEqual(models[('claude', 'claude-opus-5-6')], 2)
        self.assertEqual(models[('claude', 'claude-opus-5-5')], 2)
        self.assertNotIn(('claude', 'claude-sonnet-5-6'), models)

    def test_estimate_routes_opus56_native(self):
        calls = []

        def fake(name, *args):
            calls.append((name,) + args)
            return 7

        with mock.patch.object(agent_cost, 'call', fake), \
                mock.patch.object(agent_cost, 'count', lambda n: n):
            self.assertEqual(agent_cost.estimate(OPUS56, _usage(2, 649, 113, 2772, 0)), 7)
            self.assertEqual(calls[0][:2], ('ccc_cost', 2))
            calls.clear()
            cost = agent_cost.estimate(SONNET, _usage(2, 649, 113, 2772, 2772))
        self.assertEqual(cost, 122869)
        self.assertEqual(calls, [])

    def test_cost_pair_arguments(self):
        usage = _usage(2, 649, 113, 2772, 2772)
        self.assertEqual(cost_pair._arguments(OPUS56, usage), (2, 3423, 649, 113, 2772, 2772))
        self.assertIsNone(cost_pair._arguments(SONNET, usage))
        self.assertIsNone(cost_pair.pair(SONNET, usage, functions={}))


if __name__ == '__main__':
    unittest.main()
