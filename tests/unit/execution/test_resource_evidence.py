import unittest

from acceptance.cache_tradeoff import beneficial
from acceptance.cli_window import summarize


class Evidence(unittest.TestCase):
    def test_large_values_and_bad_samples(self):
        self.assertEqual(summarize([1,2,3,4,5,6,7,8])['delta'], 6)
        self.assertEqual(summarize([3])['delta'], 0)
        for data in (None, [], [True], [0], [1,-1]):
            with self.assertRaises(ValueError):
                summarize(data)

    def test_review_cost_and_uncached_input_must_both_hold(self):
        before = dict(input=100,cached=80,units=55,valid=True)
        after = dict(input=85,cached=65,units=54,valid=True)
        self.assertTrue(beneficial([before]*2,[after]*2))
        for change in [dict(valid=False),dict(cached=64),dict(cached=100),dict(units=55),
                       dict(units=True),dict(input=100,cached=90)]:
            self.assertFalse(beneficial([before]*2,[dict(after,**change)]*2))
        self.assertFalse(beneficial([before],[after]))
