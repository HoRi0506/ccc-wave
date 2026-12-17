import unittest


class Contract(unittest.TestCase):
    def test_result(self):
        from failure_signal import classify
        self.assertEqual(classify('MODEL NOT FOUND secret'), 'model_unavailable')
        self.assertEqual(classify('Token_expired'), 'login_required')
        self.assertEqual(classify('please log in model_not_found'), 'model_unavailable')
        self.assertEqual(classify('unrelated'), None)
