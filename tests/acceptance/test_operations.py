import unittest

from .cache_balance import weighted
from .linux_pair import paired
from .soak_window import drift


class OperationalEvidence(unittest.TestCase):
    def test_pairs(self):
        rows = [('work','codex',1), ('work','claude',2),
                ('review','codex',2), ('review','claude',1)]
        self.assertTrue(paired(rows))
        for invalid in ([], rows[:-1], rows[::-1], rows + [rows[-1]],
                        [rows[0], ('review','codex',1)]):
            self.assertFalse(paired(invalid))

    def test_balanced_order(self):
        class Label(str):
            pass

        for order in ('ABBABAAB','BAABABBA'):
            rows = [(Label(label), i+1, i) for i,label in enumerate(order)]
            self.assertEqual(weighted(rows), dict(A=(14,18), B=(14,18)))
            self.assertIsNone(weighted(rows[:-1]))
            for inputs,cached in ((1,True),(0,0),(2,3),(4,-1)):
                self.assertIsNone(weighted([(order[0],inputs,cached)]+rows[1:]))

    def test_signed_peak_changes(self):
        rows = [(1,8),(4,2),(2,9),(1,4)]
        self.assertEqual(drift(rows,2), (-2,1))
        for width in (True,3,0):
            self.assertIsNone(drift(rows,width))

    def test_real_inputs_and_server_samples(self):
        from .map_savings import compare
        from .board_window import trend
        self.assertEqual(compare(dict(inputs=10,cached=8),dict(inputs=5,cached=0)), (5,-3,-8))
        self.assertIsNone(trend([(1,2)], 1))
        self.assertEqual(trend([(4,1),(3,4),(9,5),(5,8),(6,7)],2), (2,6,9))

    def test_batch_and_mixed(self):
        from .selection_audit import missing
        from .batch_delta import delta
        self.assertEqual(missing(['z.c','z.c','A.java'],['a.java']), ['A.java','z.c'])
        split = dict(correct=True,cost=10,milliseconds=30,calls=7)
        grouped = dict(correct=True,cost=8,milliseconds=32,calls=4)
        self.assertEqual(delta(split,grouped),(3,2,-2))
        self.assertIsNone(delta(split,dict(grouped,cost=None)))
        self.assertIsNone(delta(split,dict(grouped,correct=False)))
