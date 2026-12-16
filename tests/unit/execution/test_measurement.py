import unittest
from acceptance.skill_delta import measure
from acceptance.reference_gate import failures


class Measurements(unittest.TestCase):
    def test_unknown_tokens_stay_unknown(self):
        self.assertEqual(measure([('가',None)], [('ab',1)]),
                         dict(old_bytes=3, new_bytes=2, byte_delta=-1, token_delta=None))
        self.assertEqual(measure([('x',10)], [('y',4)])['token_delta'], -6)

    def test_incomplete_evidence_is_not_a_pass(self):
        row = dict(map_hits=['a'], lsp_hits=['a'], unavailable=[], map_misses=[],
                   lsp_misses=[], map_extra=[], lsp_extra=[])
        self.assertEqual(failures({'c':row}, ['c']), [])
        for change in [dict(lsp_hits=None), dict(map_extra=['other']), dict(unavailable=['error']),
                       dict(map_hits=[]), dict(map_hits=[{}]), dict(lsp_hits=['b'])]:
            self.assertEqual(failures({'c':dict(row, **change)}, ['rust','c']), ['c','rust'])
