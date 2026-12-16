import unittest

from cache_diagnosis import diagnose
from acceptance.repeat_metrics import summarize


class CacheDiagnosis(unittest.TestCase):
    def test_unknown_and_zero(self):
        self.assertIsNone(diagnose(None))
        for invalid in [-1, 6, True]:
            self.assertIsNone(diagnose(dict(input=8, cached=3, written=invalid)))
        self.assertEqual(diagnose(dict(input=8, cached=0)),
                         dict(state='unknown_writes', uncached=8, fresh=None))
        self.assertEqual(diagnose(dict(input=8, cached=0, written=0))['state'], 'uncached')
        self.assertEqual(diagnose(dict(input=0, cached=0))['state'], 'empty')

    def test_write_only_and_reuse(self):
        self.assertEqual(diagnose(dict(input=4515, cached=0, written=4513)),
                         dict(state='write_only', uncached=4515, fresh=2))
        self.assertEqual(diagnose(dict(input=4514, cached=4147, written=365)),
                         dict(state='reused', uncached=367, fresh=2))

    def test_weighted_usage(self):
        self.assertEqual(summarize([(20, 0, None, 0), (80, 50, 9, 1)]),
                         dict(calls=2, inputs=100, cached=50, hit=50, peak=9,
                              missing=1, survivors=1))
        self.assertIsNone(summarize([(0, 0, None, 0)])['hit'])
        with self.assertRaises(ValueError):
            summarize([])
