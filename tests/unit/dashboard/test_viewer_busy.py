import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch


class BusyTests(unittest.TestCase):
    def test_only_verified_successor_supersedes_activity(self):
        with patch.dict(sys.modules, dashboard=SimpleNamespace()):
            from viewer_upgrade import busy

        def frame(revision, phase, state, session='a'):
            return dict(frame=dict(session=session, id='request', revision=revision,
                                   demo=False, rows=[[phase, 0, 0, state]]))

        for stage in ('work', 'review', 'checks', 'final', 'confirm'):
            self.assertTrue(busy(dict(entries=[frame(1, stage, 'verified')])))
        self.assertFalse(busy(dict(entries=[frame(1, 'odyssey', 'verified')])))
        self.assertFalse(busy(dict(entries=[frame(1, 'review', 'anchor')])))
        old = frame(1, 'odyssey', 'running')
        for newer in [frame(2, 'result', 'anchor'), frame(2, 'review', 'verified'),
                      frame(2, 'result', 'verified', 'b'), frame(1, 'result', 'verified')]:
            self.assertTrue(busy(dict(entries=[old, newer])))
        done = frame(2, 'result', 'verified')
        self.assertFalse(busy(dict(entries=[old, done])))
        self.assertTrue(busy(dict(entries=[old, done, frame(3, 'work', 'running')])))
