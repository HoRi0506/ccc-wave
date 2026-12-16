import tempfile
import unittest
import json
from pathlib import Path

from pending_carry import approved_before_dispatch
from plan import digest


class PendingCarry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = dict(execution_order=True)
        self.marker = self.folder/'interrupted.json'
        self.marker.write_text(json.dumps(dict(phase='go', head=digest(self.plan))))
        self.frame = dict(revision=1, calls=3, pulse=dict(interruption=1,call_counts=[3,3,3]),
                          rows=[['work',1,0,'verified','opus','medium'],
                                ['work',2,0,'pending','sol','high'],
                                ['review',1,0,'verified','sol','xhigh']])

    def candidate(self):
        return approved_before_dispatch(self.folder,self.plan,self.frame,[[1],[2]])

    def test_exact_boundary(self):
        self.assertEqual(self.candidate(),1)
        (self.folder/'work-2.json').touch()
        self.assertIsNone(self.candidate())

    def test_requires_matching_exit_and_full_observation(self):
        self.frame['pulse']['call_counts'] = [3,3,2]
        self.assertIsNone(self.candidate())
        self.frame['pulse']['call_counts'] = [3,3,3]
        self.marker.write_text(json.dumps(dict(phase='go',head='wrong')))
        self.assertIsNone(self.candidate())

    def test_no_started_or_reviewed_second_lane(self):
        self.frame['rows'][1][3] = 'running'
        self.assertIsNone(self.candidate())
        self.frame['rows'][1][3] = 'pending'
        self.frame['rows'].append(['review',2,0,'pending','opus','high'])
        self.assertIsNone(self.candidate())
