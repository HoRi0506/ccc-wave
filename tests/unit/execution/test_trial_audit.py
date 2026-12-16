import unittest

from acceptance.edit_overlap import measure
from acceptance.recovery_audit import consistent


class TrialAudit(unittest.TestCase):
    def test_only_exact_long_duplicates_count_in_utf8_bytes(self):
        text = '가' * 256
        sample = dict(a=text, b=text, c=text[:-1], d=text[:-1], e=text+' ')
        self.assertEqual(measure(sample), dict(files=5, bytes=3 * (3 * 256 + 2 * 255) + 1,
                                              duplicates=1, saved_bytes=768))

    def test_coverage_requires_disjoint_complete_lanes(self):
        self.assertTrue(consistent(3, [2], [1, 3]))
        for invoked in ([1], [1, 2, 3], [1, 3, 3], [True, 3], [1, 4]):
            self.assertFalse(consistent(3, [2], invoked))
