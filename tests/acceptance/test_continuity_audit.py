import unittest


class Contract(unittest.TestCase):
    def test_result(self):
        from .continuity_audit import complete
        self.assertEqual(complete([('a',1,'anchor'),('b',1,'verified'),('a',2,'verified')]), True)
        self.assertEqual(complete([('a',1,'anchor')]), False)
        self.assertEqual(complete([]), False)
        self.assertEqual(complete([('a',1,'verified'),('a',2,'verified')]), False)
