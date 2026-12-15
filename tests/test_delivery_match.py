"""Completion delivery contract."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))

import copy
import unittest

from delivery_match import match

ID = '0123456789abcdef'
OTHER = 'fedcba9876543210'
SESSION = 'aaaaaaaaaaaaaaaa'


def frame(fid=ID, revision=3, seq=5, status='verified', rows=None, **extra):
    if rows is None:
        rows = [['build', 1, 2, 'done', 'm', 'high'],
                ['result', 0, 0, status, 'm', 'high']]
    f = {'id': fid, 'session': SESSION, 'demo': False,
         'revision': revision, 'seq': seq, 'rows': rows}
    f.update(extra)
    return f


def snap(*frames):
    return {'entries': [{'frame': f} for f in frames]}


class ExpectedTests(unittest.TestCase):
    def check(self, exp):
        self.assertEqual(match(snap(frame()), exp), 'conflict')

    def test_only_interrupted_anchor_can_resume(self):
        from delivery import classify
        data = snap(frame(status='anchor', seq=4))
        self.assertEqual(classify(data, frame()), 'conflict')
        data['entries'][0]['interrupted_result'] = True
        self.assertEqual(classify(data, frame()), 'missing')
        self.assertEqual(classify(data, frame(seq=4)), 'conflict')
        self.assertEqual(classify(data, frame(session=OTHER)), 'conflict')
        self.assertEqual(data['entries'][0]['frame']['rows'][-1][3], 'anchor')

    def test_valid_confirmed(self):
        self.assertEqual(match(snap(frame()), frame()), 'confirmed')
        self.assertEqual(match(snap(frame(status='anchor')),
                               frame(status='anchor')), 'confirmed')

    def test_extra_keys_allowed(self):
        e = frame(extra_key=1)
        self.assertEqual(match(snap(frame(other=2)), e), 'confirmed')

    def test_invalid_expected(self):
        self.check(None)
        self.check([])
        self.check(frame(fid='0123456789ABCDEF'))
        self.check(frame(fid='0123456789abcde'))
        self.check(frame(session='g' * 16))
        self.check(frame(demo=True))
        self.check(frame(demo=0))
        e = frame()
        del e['demo']
        self.check(e)
        self.check(frame(revision=0))
        self.check(frame(revision=256))
        self.check(frame(revision=True))
        self.check(frame(revision=3.0))
        self.check(frame(seq=0))
        self.check(frame(seq=True))
        self.check(frame(rows=()))

    def test_invalid_rows(self):
        self.check(frame(rows=[['result', 0, 0, 'verified', 'm']]))
        self.check(frame(rows=[['result', 0, 0, 'verified', 'm', 1]]))
        self.check(frame(rows=[['x', -1, 0, 's', 'm', 'e'],
                               ['result', 0, 0, 'verified', 'm', 'e']]))
        self.check(frame(rows=[['x', False, 0, 's', 'm', 'e'],
                               ['result', 0, 0, 'verified', 'm', 'e']]))
        self.check(frame(rows=[['result', 1, 0, 'verified', 'm', 'e']]))
        self.check(frame(rows=[['result', 0, 0, 'verified', 'm', 'e'],
                               ['result', 0, 0, 'verified', 'm', 'e']]))

    def test_expected_result_required(self):
        self.check(frame(rows=[]))
        self.check(frame(status='failed'))
        self.check(frame(status='revise'))
        self.check(frame(status='pending'))


class SnapshotTests(unittest.TestCase):
    def test_structure(self):
        e = frame()
        self.assertEqual(match(None, e), 'conflict')
        self.assertEqual(match({}, e), 'conflict')
        self.assertEqual(match({'entries': {}}, e), 'conflict')
        self.assertEqual(match({'entries': [1]}, e), 'conflict')
        self.assertEqual(match({'entries': [{'frame': []}]}, e), 'conflict')
        self.assertEqual(match({'entries': [{}]}, e), 'conflict')

    def test_bad_other_id_beats_missing(self):
        bad = {'id': 'XYZ'}
        self.assertEqual(match(snap(bad), frame()), 'conflict')
        self.assertEqual(match(snap(frame(), bad), frame()), 'conflict')

    def test_other_id_skipped(self):
        junk = {'id': OTHER, 'revision': 'nope'}
        self.assertEqual(match(snap(junk, frame()), frame()), 'confirmed')
        self.assertEqual(match(snap(junk), frame()), 'missing')
        self.assertEqual(match({'entries': []}, frame()), 'missing')

    def test_same_id_invalid_past(self):
        past = frame(revision=1, demo=True)
        self.assertEqual(match(snap(past, frame()), frame()), 'conflict')
        self.assertEqual(match(snap(past), frame()), 'conflict')

    def test_session_mismatch(self):
        f = frame(revision=1, session='b' * 16)
        self.assertEqual(match(snap(f, frame()), frame()), 'conflict')

    def test_higher_revision(self):
        self.assertEqual(match(snap(frame(), frame(revision=4)), frame()),
                         'conflict')
        self.assertEqual(match(snap(frame(revision=4)), frame()), 'conflict')

    def test_duplicate_revisions(self):
        p = frame(revision=1)
        self.assertEqual(match(snap(p, copy.deepcopy(p), frame()), frame()),
                         'conflict')
        self.assertEqual(match(snap(frame(), frame()), frame()), 'conflict')
        self.assertEqual(match(snap(p, copy.deepcopy(p)), frame()),
                         'conflict')

    def test_only_lower_missing(self):
        self.assertEqual(match(snap(frame(revision=1), frame(revision=2)),
                               frame()), 'missing')


class DecisionTests(unittest.TestCase):
    def test_terminal_mismatch_beats_seq(self):
        for st in ('failed', 'revise', 'anchor'):
            self.assertEqual(match(snap(frame(seq=1, status=st)), frame()),
                             'conflict')
            self.assertEqual(match(snap(frame(seq=9, status=st)), frame()),
                             'conflict')

    def test_lower_seq_missing(self):
        self.assertEqual(match(snap(frame(seq=4)), frame()), 'missing')
        self.assertEqual(match(snap(frame(seq=4, status='pending')), frame()),
                         'missing')
        self.assertEqual(match(snap(frame(seq=4, rows=[])), frame()),
                         'missing')

    def test_seq_ok_needs_matching_result(self):
        self.assertEqual(match(snap(frame(seq=9)), frame()), 'confirmed')
        self.assertEqual(match(snap(frame(rows=[])), frame()), 'conflict')
        self.assertEqual(match(snap(frame(status='pending')), frame()),
                         'conflict')

    def test_lower_revisions_ignored(self):
        old = frame(revision=1, status='failed', seq=99)
        self.assertEqual(match(snap(old, frame()), frame()), 'confirmed')

    def test_never_raises(self):
        for s in (None, 1, 'x', [], {'entries': None}):
            for e in (None, 1, 'x', {}, []):
                self.assertEqual(match(s, e), 'conflict')


if __name__ == '__main__':
    unittest.main()
