from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from call_counts import counts, mark, refresh


class Observations(unittest.TestCase):
    def test_legacy_unknown(self):
        self.assertIsNone(counts(Path('.'), {'calls': 5, 'pulse': {}}))

    def test_parallel_gap_and_unstarted(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            frame = dict(calls=4, pulse=dict(call_counts=[0, 0, 0]))
            for i in (1, 3, 4):
                mark(run, i, 'started')
            mark(run, 4, 'sent')
            mark(run, 1, 'sent')
            mark(run, 4, 'saved')
            mark(run, 2, 'saved')
            refresh(run, frame)
            self.assertEqual(frame['pulse']['call_counts'], [3, 2, 1])
            self.assertEqual(frame['calls'], 4)
            self.assertEqual(counts(run, frame), [3, 2, 1])
