import unittest


class Contract(unittest.TestCase):
    def test_result(self):
        from model_eligibility import choose
        self.assertEqual(choose({'gpt-6.2-sol':['high','xhigh']},None), 'gpt-6.2-sol')
        self.assertEqual(choose({'gpt-6.2-sol':['high','xhigh']},'gpt-6.1-sol'), None)
        self.assertEqual(choose({'gpt-6.1-sol':['high']},None), None)
        self.assertEqual(choose({'bad':['high','xhigh']},None), None)
