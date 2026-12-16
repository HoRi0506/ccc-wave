import unittest
from plan_reuse import compare_plan


class MatchedPlan(unittest.TestCase):
    def setUp(self):
        model = dict(model='example', provider='claude')
        self.receipts = [dict(role=dict(model, effort='high'), request='id') for _ in range(2)]
        self.samples = [dict(model, stage=stage, key='private', size=200, lane=0,
                             usage=dict(input=40, cached=read, output=7))
                        for stage, read in [('plan',0), ('confirm',30)]]

    def test_report(self):
        result = compare_plan(self.samples, self.receipts)
        self.assertEqual(result['plan']['hit'], 0)
        self.assertEqual(result['confirm']['hit'], .75)
        self.assertNotIn('private', repr(result))

    def test_incomparable(self):
        for delta in [dict(key='other'), dict(stage='plan'), dict(usage={}),
                      dict(model='other'), dict(size=100), dict(lane=1)]:
            self.assertIsNone(compare_plan([self.samples[0], dict(self.samples[1], **delta)], self.receipts))
        self.receipts[1]['role']['effort']='medium'
        self.assertIsNone(compare_plan(self.samples, self.receipts))
