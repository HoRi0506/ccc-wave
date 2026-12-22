import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from role_cache import observe, summarize


LIMIT = 10**12


def measured(incoming=10, cached=2, provider='codex', stage='work'):
    pulse = {}
    observe(pulse, {'provider': provider}, stage, {'input': incoming, 'cached': cached})
    return pulse


class RoleCacheTests(unittest.TestCase):
    def test_providers_stages_explore_and_retries(self):
        pulse = {}
        for provider in ('codex', 'claude'):
            for stage in ('work', 'review', 'final', 'odyssey', 'explore', 'work'):
                observe(pulse, {'provider': provider}, stage, {'input': 10, 'cached': 2})
        result = summarize([pulse])
        self.assertTrue(result['complete'])
        for provider in ('codex', 'claude'):
            self.assertEqual(set(result[provider]), {'work', 'review', 'final', 'odyssey'})
            self.assertEqual(result[provider]['work'],
                             {'calls': 3, 'input': 30, 'cached': 6, 'percent': 20.0})
            for stage in ('review', 'final', 'odyssey'):
                self.assertEqual(result[provider][stage]['calls'], 1)

    def test_malformed_and_missing_samples_are_unknown(self):
        samples = [None, [], {}, {'input': 10}, {'cached': 2},
                   {'input': True, 'cached': 0}, {'input': 10, 'cached': False},
                   {'input': 1.0, 'cached': 0}, {'input': '1', 'cached': 0},
                   {'input': -1, 'cached': 0}, {'input': 10, 'cached': -1},
                   {'input': 10, 'cached': 11}, {'input': LIMIT + 1, 'cached': 0}]
        for sample in samples:
            with self.subTest(sample=sample):
                pulse = {}
                observe(pulse, {'provider': 'codex'}, 'work', sample)
                result = summarize([pulse])
                self.assertFalse(result['complete'])
                self.assertEqual(result['codex']['work'],
                                 {'calls': 1, 'input': None, 'cached': None, 'percent': None})

    def test_unknown_sample_poisoning_survives_more_calls_and_frames(self):
        pulse = measured()
        observe(pulse, {'provider': 'codex'}, 'work', None)
        observe(pulse, {'provider': 'codex'}, 'work', {'input': 5, 'cached': 1})
        result = summarize([pulse, measured()])
        self.assertFalse(result['complete'])
        self.assertEqual(result['codex']['work']['calls'], 4)
        self.assertIsNone(result['codex']['work']['input'])
        self.assertIsNone(result['codex']['work']['cached'])
        self.assertIsNone(result['codex']['work']['percent'])

    def test_weighted_percentage_and_stage_separation(self):
        frames = [measured(100, 50), measured(900, 90),
                  measured(20, 20, stage='review'), measured(40, 0, provider='claude')]
        result = summarize(frames)
        self.assertTrue(result['complete'])
        self.assertEqual(result['codex']['work']['percent'], 14.0)
        self.assertEqual(result['codex']['review']['percent'], 100.0)
        self.assertEqual(result['claude']['work']['percent'], 0.0)
        self.assertNotIn('final', result['codex'])

    def test_zero_maximum_and_overflow(self):
        self.assertIsNone(summarize([measured(0, 0)])['codex']['work']['percent'])
        pulse = measured(LIMIT, LIMIT)
        observe(pulse, {'provider': 'codex'}, 'work', {'input': 0, 'cached': 0})
        self.assertTrue(pulse['role_cache']['complete'])
        self.assertEqual(pulse['role_cache']['codex']['work']['input'], LIMIT)
        overflow = summarize([pulse, measured(1, 0)])
        self.assertFalse(overflow['complete'])
        self.assertIsNone(overflow['codex']['work']['input'])
        self.assertIsNone(overflow['codex']['work']['cached'])
        observe(pulse, {'provider': 'codex'}, 'work', {'input': 1, 'cached': 0})
        self.assertIsNone(pulse['role_cache']['codex']['work']['input'])

    def test_call_count_overflow_remains_unknown(self):
        pulse = measured(0, 0)
        pulse['role_cache']['codex']['work']['calls'] = LIMIT
        observe(pulse, {'provider': 'codex'}, 'work', {'input': 0, 'cached': 0})
        self.assertFalse(pulse['role_cache']['complete'])
        self.assertIsNone(pulse['role_cache']['codex']['work']['calls'])
        self.assertEqual(pulse['role_cache']['codex']['work']['input'], 0)

    def test_legacy_frames_and_explicit_invalid_field(self):
        self.assertIsNone(summarize([]))
        self.assertIsNone(summarize([{}, {'usage': [10, 1, 2]}]))
        result = summarize([{}, measured(), {}])
        self.assertFalse(result['complete'])
        self.assertEqual(result['codex']['work']['input'], 10)
        self.assertEqual(result['claude'], {})
        invalid = summarize([{'role_cache': None}])
        self.assertEqual(invalid, {'complete': False, 'codex': {}, 'claude': {}})

    def test_resumed_legacy_frame_does_not_claim_coverage(self):
        for pulse, count in [({'usage': [50, 5, 10]}, 0), ({}, 1),
                             ({'measured_cost_calls': 3}, 0)]:
            observe(pulse, {'provider': 'codex'}, 'work', {'input': 10, 'cached': 2}, count)
            self.assertFalse(pulse['role_cache']['complete'])
            self.assertEqual(pulse['role_cache']['codex']['work']['calls'], 1)

    def test_malformed_persisted_counters_are_not_zero(self):
        for changes in ({'calls': True}, {'input': '10'}, {'cached': 11},
                        {'calls': 0}, {'input': LIMIT + 1}, {'cached': None}):
            with self.subTest(changes=changes):
                pulse = measured()
                pulse['role_cache']['codex']['work'].update(changes)
                result = summarize([measured(), pulse])
                self.assertFalse(result['complete'])
                row = result['codex']['work']
                if 'calls' in changes:
                    self.assertIsNone(row['calls'])
                else:
                    self.assertIsNone(row['input'])
                    self.assertIsNone(row['cached'])

    def test_malformed_shapes_are_bounded_and_incomplete(self):
        for value in ([], 7, {'complete': True},
                      {'complete': True, 'codex': [], 'claude': {}},
                      {'complete': True, 'codex': {'work': []}, 'claude': {}}):
            with self.subTest(value=value):
                result = summarize([{'role_cache': value}])
                self.assertFalse(result['complete'])
                self.assertEqual(set(result), {'complete', 'codex', 'claude'})
        pulse = measured()
        pulse['role_cache']['codex']['unexpected'] = {'raw': 'discard'}
        result = summarize([pulse])
        self.assertFalse(result['complete'])
        self.assertNotIn('unexpected', result['codex'])

    def test_unknown_provider_and_stage_do_not_retain_identifiers(self):
        for role, stage in (({'provider': 'private'}, 'work'),
                            ({'provider': []}, 'work'), (None, 'work'),
                            ({'provider': 'codex'}, 'private'),
                            ({'provider': 'codex'}, [])):
            pulse = {}
            observe(pulse, role, stage, {'input': 10, 'cached': 2})
            self.assertEqual(pulse['role_cache'],
                             {'complete': False, 'codex': {}, 'claude': {}})

    def test_only_counters_are_retained_and_summary_does_not_mutate(self):
        pulse = {}
        observe(pulse, {'provider': 'codex', 'model': 'private'}, 'work',
                {'input': 10, 'cached': 2, 'prompt': 'private', 'output': 3})
        before = copy.deepcopy(pulse)
        result = summarize([pulse])
        self.assertEqual(pulse, before)
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(set(pulse['role_cache']['codex']['work']), {'calls', 'input', 'cached'})

    def test_resource_report_keeps_legacy_shape_and_marks_mixed_runs(self):
        from run_resources import report
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve(strict=True)
            (root/'plan.json').write_text('{}', encoding='utf-8')
            (root/'frame.json').write_text('{"pulse": {}}', encoding='utf-8')
            legacy = report(root)
            self.assertNotIn('role_cache', legacy)
            child = root/'revision-1'
            child.mkdir(mode=0o700)
            (child/'plan.json').write_text('{}', encoding='utf-8')
            (child/'frame.json').write_text(json.dumps({'pulse': measured()}), encoding='utf-8')
            result = report(root)
            self.assertEqual(set(result), set(legacy) | {'role_cache'})
            self.assertEqual(result['runs'], 2)
            self.assertFalse(result['role_cache']['complete'])
            self.assertEqual(result['role_cache']['codex']['work']['input'], 10)
