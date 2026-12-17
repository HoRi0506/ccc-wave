import unittest
from run_snapshot import RECORD

class TestRecords(unittest.TestCase):
    def test_exact(self):
        for name in ['structure.json','checks.json','work-1-repair.json','plan.json']:
            self.assertTrue(RECORD.fullmatch(name))
        for name in ['structureXjson','structure.json.bak','structure-1.json','other.json','sub/structure.json']:
            self.assertFalse(RECORD.fullmatch(name))
