import unittest

from acceptance.container_trace import valid
from acceptance.language_selection import score
from acceptance.session_drift import drift


class AcceptanceMetrics(unittest.TestCase):
    def test_container_needs_pressure_and_release(self):
        self.assertTrue(valid([2, 2, 1, 1, 2]))
        for trace in ([2, True, 2], [2, 1], [1, 1, 2], [2, 2, 2], [2, 0, 2], None):
            self.assertFalse(valid(trace))

    def test_selection_includes_missing_dependencies_once(self):
        metrics = score({'a': '한', 'b': 'B', 'c': ''}, ['a', 'a'], ['c', 'b', 'b'])
        self.assertEqual(metrics, dict(total=4, retained=3, missing=['b', 'c']))

    def test_drift_excludes_middle_samples(self):
        rows = [[i, i*30, i, -i, 44] for i in range(9)]
        rows[4][4] = 1000
        self.assertEqual(drift(rows), [7, -7, 0])
