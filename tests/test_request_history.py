"""Offline projection tests.

eligible 순수 판정의 정상 사례와 반례를 검증합니다.
"""

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from request_history import eligible


def _snap(**over):
    snap = {'scope': {'session': 's1', 'selection': None},
            'plan': {'mode': 'code', 'root': '/repo'},
            'titles': ['A', 'B', 'c', 'd']}
    snap.update(over)
    return snap


def _frame(**over):
    frame = {'revision': 1, 'demo': False,
             'rows': [['plan', 0, 0, 'done', 'm', 'low'],
                      ['result', 0, 0, 'anchor', 'm', 'high']]}
    frame.update(over)
    return frame


class EligibleTest(unittest.TestCase):
    def ok(self, prev=None, cur=None, frame=None):
        return eligible(prev or _snap(), cur or _snap(), frame or _frame())

    def test_valid_code(self):
        self.assertTrue(self.ok())

    def test_valid_research_and_extras(self):
        plan = {'mode': 'research', 'extra': 1}
        scope = {'session': 's', 'selection': {'x': [1]}, 'more': 2}
        prev = _snap(plan=plan, scope=scope, titles=['A', 'B', 'x', ''])
        cur = _snap(plan=dict(plan, extra=9), scope=copy.deepcopy(scope))
        self.assertTrue(self.ok(prev, cur))

    def test_scope_counterexamples(self):
        for scope in ({'session': '  ', 'selection': None},
                      {'session': 's1', 'selection': []},
                      {'session': 's1'}, {'session': 1, 'selection': None},
                      None):
            self.assertFalse(self.ok(_snap(scope=scope), _snap(scope=scope)))
        self.assertFalse(self.ok(cur=_snap(scope={'session': 's1',
                                                  'selection': None, 'k': 1})))

    def test_plan_counterexamples(self):
        research_root = {'mode': 'research', 'root': '/repo'}
        self.assertFalse(self.ok(_snap(plan=research_root),
                                 _snap(plan=research_root)))
        self.assertFalse(self.ok(cur=_snap(plan={'mode': 'research'})))
        self.assertFalse(self.ok(cur=_snap(plan={'mode': 'code', 'root': '/x'})))
        blank = {'mode': 'code', 'root': ' '}
        self.assertFalse(self.ok(_snap(plan=blank), _snap(plan=blank)))
        bad = {'mode': 'other'}
        self.assertFalse(self.ok(_snap(plan=bad), _snap(plan=bad)))

    def test_title_counterexamples(self):
        self.assertFalse(self.ok(cur=_snap(titles=['A', 'X', 'c', 'd'])))
        for titles in (['A', 'B', 'c'], [' ', 'B', 'c', 'd'],
                       ['A', 'B', 'c', None], ('A', 'B', 'c', 'd')):
            self.assertFalse(self.ok(_snap(titles=titles), _snap(titles=titles)))

    def test_frame_counterexamples(self):
        result = ['result', 0, 0, 'anchor', 'm', 'h']
        bad_frames = [
            _frame(revision=True), _frame(revision=2), _frame(demo=0),
            _frame(demo=None), _frame(rows=[]), _frame(rows=None),
            _frame(rows=[result, result]),
            _frame(rows=[['result', 1, 0, 'anchor', 'm', 'h']]),
            _frame(rows=[['result', 0, 0, 'done', 'm', 'h']]),
            _frame(rows=[['Result', 0, 0, 'anchor', 'm', 'h']]),
            _frame(rows=[result, ['plan', 1, 0, 'running', 'm', 'h']]),
            _frame(rows=[['result', False, 0, 'anchor', 'm', 'h']]),
            _frame(rows=[['result', 0, 0, 'anchor', 'm']]),
            _frame(rows=[result, ['plan', 0, 0, 'done', 1, 'h']]),
        ]
        for frame in bad_frames:
            self.assertFalse(self.ok(frame=frame), frame)

    def test_sinking_and_revision_bounds(self):
        for state in ('failed', 'revise', 'anchor'):
            frame = _frame(revision=2, rows=[['result', 0, 0, state, 'none', 'none']])
            self.assertTrue(self.ok(prev=_snap(revision=2), frame=frame))
        for n in (0, 255, True):
            self.assertFalse(self.ok(prev=_snap(revision=n), frame=_frame(revision=n)))

    def test_non_dict_inputs(self):
        self.assertFalse(eligible(None, _snap(), _frame()))
        self.assertFalse(eligible(_snap(), [], _frame()))
        self.assertFalse(eligible(_snap(), _snap(), 'frame'))


if __name__ == '__main__':
    unittest.main()
