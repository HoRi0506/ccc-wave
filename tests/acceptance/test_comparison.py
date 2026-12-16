import unittest

from .comparison_totals import totals


class ComparisonTests(unittest.TestCase):
    def test_missing_cost_stays_unknown(self):
        result = totals([(100, 40, 2, 1), (10, 0, 3, None)])
        self.assertEqual(result, dict(calls=2, inputs=110, cached=40, outputs=5,
                                      hit=36.36, units=None))

    def test_empty_input(self):
        self.assertIsNone(totals([(0, 0, 0, 0)])['hit'])
        with self.assertRaises(ValueError):
            totals([])
