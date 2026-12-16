import unittest
from review_instructions import instructions


class ReviewTiming(unittest.TestCase):
    def test_code_before_tests_only(self):
        packet = dict(candidate={}, originals={})
        rule = instructions('review', 1, packet, True)
        self.assertIn('Static code review', rule)
        self.assertIn('Reject false claims', rule)
        for stage, data in [('review', dict(packet, test_report={})),
                            ('review', dict(limitations=[])), ('final', packet)]:
            self.assertNotIn('Static code review', instructions(stage, 1, data, True))
