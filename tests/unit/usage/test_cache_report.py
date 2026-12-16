import unittest
from cache_report import cache_report


class Report(unittest.TestCase):
    def test_weighted_and_unknown(self):
        summary = cache_report([[[10,0,0],None],[[30,10,None],[100,0,-40]]])
        self.assertEqual(summary['codex'],dict(input=40,cached=10,percent=25.0))
        self.assertEqual(summary['claude']['percent'],0)
        for bad in [[10,11,None],[None,None,None],[True,0,0]]:
            result = cache_report([[bad,[10,5,-1]]])
            self.assertIsNone(result['codex'])
            self.assertEqual(result['claude']['percent'],50)
        self.assertIsNone(cache_report([None])['claude'])
