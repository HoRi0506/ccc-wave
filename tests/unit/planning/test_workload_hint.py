import unittest


class Contract(unittest.TestCase):
    def test_result(self):
        from workload_hint import recommend
        self.assertEqual(recommend('small',4,0,0,False), 'large')
        self.assertEqual(recommend('small',1,16384,0,False), 'large')
        self.assertEqual(recommend('small',1,16383,1,False), 'small')
        self.assertEqual(recommend('small',1,0,2,False), 'large')
        self.assertEqual(recommend('small',4,99999,2,True), 'small')
