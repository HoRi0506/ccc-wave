"""Paired native cost export: binding, validation, selection and fallbacks."""
import ctypes
import sys
import tempfile
import threading
import types
import unittest
from contextlib import nullcontext
from unittest import mock

import batch_counts
import cost_pair
import provider_cache

try:
    import pulse
except ImportError:
    from dashboard import pulse

CLAUDE = {'provider': 'claude', 'model': 'claude-opus-5-5'}
CODEX = {'provider': 'codex', 'model': 'gpt-6.1-sol'}
PRIOR = ('ccc_cache_detail', 'ccc_cost_sum', 'ccc_storage_groups', 'ccc_sum_batch',
         'ccc_report_pairs', 'ccc_cache_triples', 'ccc_provider_usage')
I64 = ctypes.c_int64

def usage(**changes):
    sample = {'input': 100, 'cached': 40, 'output': 7, 'cache_write': 10}
    sample.update(changes)  # a value of ... removes that key
    return {k: v for k, v in sample.items() if v is not ...}

def struct(base, *fields):
    return type('Result', (base,), {'_fields_': list(fields)})

def module(**attrs):
    fake = types.ModuleType('fake')
    fake.__dict__.update(attrs)
    return fake

class Fake:
    """Synthetic native function: records calls and returns its bound restype."""

    def __init__(self, result=(30, 50), error=None, make=None):
        self.argtypes, self.restype, self.calls = None, None, []
        self.result, self.error, self.make = result, error, make

    def __call__(self, *args):
        self.calls.append(args)
        if self.error is not None:
            raise self.error
        return self.make() if self.make else self.restype(*self.result)

class Broken:
    def __getattr__(self, name):
        raise RuntimeError(name)

class Evil(str):
    __hash__ = str.__hash__

    def __eq__(self, other):
        raise RuntimeError('compare')

def bound(**kwargs):
    function, functions = Fake(**kwargs), {}
    cost_pair.bind(types.SimpleNamespace(ccc_cost_pair=function), functions, ctypes)
    return function, functions

class PairTest(unittest.TestCase):
    def test_claude_single_call_and_signed_saving(self):
        for result, expected in (((30, 50), (30, 20)), ((80, 50), (80, -30))):
            function, functions = bound(result=result)
            self.assertEqual(cost_pair.pair(CLAUDE, usage(cache_hour=4), functions), expected)
            self.assertEqual(function.calls, [(2, 100, 40, 7, 10, 4)])

    def test_codex_write_defaults(self):
        function, functions = bound()
        for sample in (usage(cache_write=...), usage(cache_write=None, cache_hour=0)):
            self.assertEqual(cost_pair.pair(CODEX, sample, functions), (30, 20))
        self.assertEqual(function.calls, [(1, 100, 40, 7, 0, 0)] * 2)

    def test_provider_limits_and_bounds(self):
        function, functions = bound()
        rejected = [(CODEX, usage(cache_hour=1)), (CLAUDE, usage(cache_write=...)),
                    (CLAUDE, usage(cache_write=None)), (CLAUDE, usage(cache_hour=None)),
                    (CLAUDE, usage(cache_hour=True)), (CLAUDE, usage(cache_hour=11)),
                    (CLAUDE, usage(cached=91)), (CLAUDE, usage(input=10 ** 9 + 1)),
                    (CLAUDE, usage(output=-1)), (CLAUDE, usage(output=True)),
                    (CLAUDE, usage(output=7.0)), (CODEX, usage(cache_write=91)),
                    (CLAUDE, usage(input=...)), (CODEX, usage(cached='40'))]
        for role, sample in rejected:
            self.assertIsNone(cost_pair.pair(role, sample, functions), sample)
        self.assertEqual(function.calls, [])
        top = usage(input=10 ** 9, cached=0, output=10 ** 9, cache_write=10 ** 9,
                    cache_hour=10 ** 9)
        self.assertEqual(cost_pair.pair(CLAUDE, top, functions), (30, 20))
        self.assertEqual(function.calls, [(2, 10 ** 9, 0, 10 ** 9, 10 ** 9, 10 ** 9)])

    def test_unknown_roles_and_shapes(self):
        function, functions = bound()
        cases = [({'provider': 'claude', 'model': 'other'}, usage()),
                 ({'provider': 'gemini', 'model': 'claude-opus-5-5'}, usage()),
                 ({'provider': 'codex', 'model': 'claude-opus-5-5'}, usage()),
                 (type('Role', (dict,), {})(CLAUDE), usage()), (CLAUDE, None),
                 (None, usage()), (CLAUDE, type('Usage', (dict,), {})(usage()))]
        for role, sample in cases:
            self.assertIsNone(cost_pair.pair(role, sample, functions))
        self.assertEqual(function.calls, [])

    def test_invalid_results_and_errors(self):
        for result in ((-1, -1), (-1, 5), (5, -1), (9 * 10 ** 15 + 1, 0)):
            function, functions = bound(result=result)
            self.assertIsNone(cost_pair.pair(CLAUDE, usage(), functions))
            self.assertEqual(len(function.calls), 1)
        function, functions = bound(error=OSError('native'))
        self.assertIsNone(cost_pair.pair(CLAUDE, usage(), functions))
        self.assertEqual(len(function.calls), 1)
        _, functions = bound(result=(0, 9 * 10 ** 15))
        self.assertEqual(cost_pair.pair(CLAUDE, usage(), functions), (0, 9 * 10 ** 15))

    def test_missing_and_loaded_binding(self):
        self.assertIsNone(cost_pair.pair(CLAUDE, usage(), {}))
        self.assertIsNone(cost_pair.pair(CLAUDE, usage(), []))
        for load in (lambda: None, lambda: {}):
            with mock.patch.dict(sys.modules, {'native_metrics': module(_load=load)}):
                self.assertIsNone(cost_pair.pair(CLAUDE, usage()))
        with mock.patch.object(cost_pair, '_load', side_effect=ImportError('absent')):
            self.assertIsNone(cost_pair.pair(CLAUDE, usage()))
        function, functions = bound()
        with mock.patch.dict(sys.modules, {'native_metrics': module(_load=lambda: functions)}):
            self.assertEqual(cost_pair.pair(CLAUDE, usage()), (30, 20))
        self.assertEqual(len(function.calls), 1)

    def test_changed_abi_rejected(self):
        S, I32 = ctypes.Structure, ctypes.c_int32
        layouts = [('argtypes', [I64] * 5 + [I32]), ('argtypes', [I64] * 5),
                   ('argtypes', [I64] * 7), ('argtypes', None), ('restype', I64),
                   ('restype', struct(S, ('actual', I32), ('baseline', I32))),
                   ('restype', struct(S, ('baseline', I64), ('actual', I64))),
                   ('restype', struct(S, ('actual', I64), ('baseline', I64), ('extra', I64))),
                   ('restype', struct(ctypes.Union, ('actual', I64), ('baseline', I64))),
                   ('restype', None)]
        for attribute, value in layouts:
            function, functions = bound()
            setattr(function, attribute, value)
            self.assertIsNone(cost_pair.pair(CLAUDE, usage(), functions), value)
            self.assertEqual(function.calls, [])

    def test_result_must_be_bound_type(self):
        twin = struct(ctypes.Structure, ('actual', I64), ('baseline', I64))
        function, functions = bound(make=lambda: twin(30, 50))
        self.assertIsNone(cost_pair.pair(CLAUDE, usage(), functions))
        self.assertEqual(len(function.calls), 1)

    def test_hostile_key_returns_none(self):
        function, functions = bound()
        sample = {Evil('input'): 100, 'cached': 40, 'output': 7, 'cache_write': 10}
        self.assertIsNone(cost_pair.pair(CLAUDE, sample, functions))
        role = {Evil('provider'): 'claude', 'model': 'claude-opus-5-5'}
        self.assertIsNone(cost_pair.pair(role, usage(), functions))
        self.assertEqual(function.calls, [])

    def test_bind_absent_or_broken(self):
        functions = {}
        cost_pair.bind(types.SimpleNamespace(), functions, ctypes)
        cost_pair.bind(Broken(), functions, ctypes)
        cost_pair.bind(types.SimpleNamespace(ccc_cost_pair=Fake()), functions, None)
        self.assertEqual(functions, {})

class BatchCountsTest(unittest.TestCase):
    def library(self, *extra):
        return types.SimpleNamespace(**{name: Fake() for name in PRIOR + extra})

    def test_bind_preserves_prior_and_adds_pair(self):
        library, functions = self.library('ccc_cost_pair'), {}
        batch_counts.bind(library, functions, ctypes)
        self.assertEqual(set(functions), set(PRIOR) | {'ccc_cost_pair'})
        self.assertEqual(library.ccc_sum_batch.argtypes, [I64, ctypes.POINTER(I64)])
        self.assertEqual(cost_pair.pair(CODEX, usage(), functions), (30, 20))
        self.assertEqual(library.ccc_cost_pair.calls, [(1, 100, 40, 7, 10, 0)])

    def test_bind_without_pair_or_with_failure_keeps_prior(self):
        library, functions = self.library(), {}
        batch_counts.bind(library, functions, ctypes)
        self.assertEqual(set(functions), set(PRIOR))
        self.assertIsNone(cost_pair.pair(CLAUDE, usage(), functions))
        library, functions = self.library('ccc_cost_pair'), {}
        with mock.patch.object(cost_pair, 'bind', side_effect=RuntimeError('bind')):
            batch_counts.bind(library, functions, ctypes)
        self.assertEqual(set(functions), set(PRIOR))

class ProviderCacheTest(unittest.TestCase):
    def setUp(self):
        self.savings = []
        add = lambda old, s: [a + b for a, b in zip(old or (0, 0), (s['input'], s['cached']))]
        modules = {'call_cost': module(cache_saving=lambda r, s: self.savings.append(r) or 9),
                   'usage_totals': module(_native_ready=lambda: False, add_usage=add),
                   'cache_writes': module(write_total=lambda samples: 0)}
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_uses_cache_saving(self):
        state = {}
        provider_cache.observe(state, CLAUDE, usage(), 0)
        self.assertEqual(state['provider_cache'], [None, [100, 40, 9]])
        self.assertEqual(self.savings, [CLAUDE])

    def test_precomputed_signed_saving(self):
        state = {}
        provider_cache.observe(state, CODEX, usage(), 0, saving=-3)
        provider_cache.observe(state, CODEX, usage(), 1, saving=-2)
        self.assertEqual(state['provider_cache'], [[200, 80, -5], None])
        self.assertEqual(self.savings, [])

class PulseMeasureTest(unittest.TestCase):
    def measure(self, costs):
        seen = {'estimate': [], 'accumulate': [], 'observe': [], 'pair': []}
        modules = {
            'call_cost': module(estimate=lambda r, s: seen['estimate'].append(s) or 11,
                                accumulate=lambda d, k, v: seen['accumulate'].append((k, v))),
            'provider_cache': module(observe=lambda *a, **k: seen['observe'].append(k)),
            'cost_pair': module(pair=lambda r, s: seen['pair'].append(s) or costs),
            'cgo_usage': module(record=lambda *a: nullcontext()),
            'run_resources': module(observing=lambda peers: nullcontext())}
        sample, live = usage(), types.SimpleNamespace(data={'pulse': {'usage': [None] * 3}})
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(sys.modules, modules), \
                mock.patch.object(pulse, 'load', return_value={'usage': sample}), \
                mock.patch.object(pulse, 'totals', return_value=dict(input=1, output=2, cached=3)):
            peers = types.SimpleNamespace(turn=lambda stage, lane: 4, folder=folder,
                                          lock=threading.Lock(), live=live, measured=0)
            with pulse.measure(peers, 'code', CLAUDE, 'a'):
                pass
        self.assertEqual((seen['pair'], peers.measured), ([sample], 1))
        self.assertEqual(live.data['pulse']['usage'], [1, 2, 3])
        return seen

    def test_pair_replaces_scalar_estimates(self):
        seen = self.measure((30, -4))
        self.assertEqual((seen['estimate'], seen['observe']), ([], [{'saving': -4}]))
        self.assertEqual(seen['accumulate'], [(('code', 'a', 4), 30)])

    def test_fallback_keeps_existing_calls(self):
        seen = self.measure(None)
        self.assertEqual((len(seen['estimate']), seen['observe']), (1, [{}]))
        self.assertEqual(seen['accumulate'], [(('code', 'a', 4), 11)])
