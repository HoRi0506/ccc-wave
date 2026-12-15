import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
"""Tests for the single-lane integration audit contract."""

import unittest

import lane_audit


WORKERS = (
    ('codex', 'gpt-6.1-sol', 'high'),
    ('claude', 'claude-opus-5-5', 'medium'),
)


def sequence(worker=WORKERS[0], revise=False):
    reviewer = (
        ('claude', 'claude-opus-5-5', 'high')
        if worker[0] == 'codex'
        else ('codex', 'gpt-6.1-sol', 'xhigh')
    )
    rows = [
        ('work', 0, *worker, 'verified'),
        ('review', 0, *reviewer, 'revise' if revise else 'verified'),
    ]
    if revise:
        rows.extend([
            ('work', 1, *worker, 'verified'),
            ('review', 1, *reviewer, 'verified'),
        ])
    rows.append(('final', int(revise), *reviewer, 'verified'))
    return rows


def replace_cell(rows, index, column, value):
    result = list(rows)
    row = list(result[index])
    row[column] = value
    result[index] = tuple(row)
    return result


class AuditTests(unittest.TestCase):
    def test_all_allowed_sequences_without_mutation(self):
        for worker in WORKERS:
            for revise in (False, True):
                with self.subTest(worker=worker, revise=revise):
                    expected = sequence(worker, revise)
                    observed = list(expected)
                    snapshot = list(expected)
                    self.assertIs(lane_audit.audit(expected, observed), True)
                    self.assertEqual(expected, snapshot)
                    self.assertEqual(observed, snapshot)

    def test_failed_work_requires_replacement_and_opposite_review(self):
        for worker in WORKERS:
            rows = [('work',0,*worker,'failed')] + sequence(worker,revise=True)[2:]
            self.assertTrue(lane_audit.audit(rows,rows))
            for index, column, value in [(0,5,'verified'),(1,1,0),(2,1,0),(3,1,0),(1,4,'low')]:
                changed = replace_cell(rows,index,column,value)
                self.assertFalse(lane_audit.audit(changed,changed))

    def test_dashboard_attempts_are_not_collapsed_or_reordered(self):
        observed = [('work',0,*WORKERS[0],'failed')] + sequence(revise=True)[2:-1]
        rows = [['work',1,0,'failed','sol','high'],['work',2,0,'verified','opus','medium'],
                ['work',1,1,'verified','sol','high'],['review',1,1,'verified','opus','high']]
        self.assertTrue(lane_audit.matches_attempts(rows,1,observed))
        for bad in (rows[1:], rows[::-1], rows+rows[:1], replace_cell(rows,0,3,'verified'),
                    replace_cell(rows,2,2,True), replace_cell(rows,3,4,'sol')):
            self.assertFalse(lane_audit.matches_attempts(bad,1,observed))

    def test_order_cardinality_and_exact_equality(self):
        expected = sequence()
        alternatives = [
            [],
            expected[:-1],
            expected + [expected[-1]],
            [expected[0], expected[0], expected[-1]],
            [expected[1], expected[0], expected[2]],
            sequence(WORKERS[1]),
            sequence(revise=True),
        ]
        for observed in alternatives:
            with self.subTest(observed=observed):
                self.assertIs(lane_audit.audit(expected, observed), False)
                self.assertIs(lane_audit.audit(observed, expected), False)

    def test_identical_but_noncanonical_sequences_fail(self):
        for worker in WORKERS:
            for revise in (False, True):
                rows = sequence(worker, revise)
                for index, row in enumerate(rows):
                    changes = (
                        (0, 'unknown'),
                        (1, row[1] + 1),
                        (2, 'claude' if row[2] == 'codex' else 'codex'),
                        (3, 'other-model'),
                        (4, 'low'),
                        (5, 'revise' if row[5] == 'verified' else 'verified'),
                    )
                    for column, value in changes:
                        with self.subTest(worker=worker, revise=revise,
                                          index=index, column=column):
                            invalid = replace_cell(rows, index, column, value)
                            self.assertIs(lane_audit.audit(invalid, invalid), False)

    def test_work_retry_cannot_switch_to_another_valid_worker(self):
        for worker, other in ((WORKERS[0], WORKERS[1]),
                              (WORKERS[1], WORKERS[0])):
            rows = sequence(worker, revise=True)
            rows[2] = ('work', 1, *other, 'verified')
            self.assertIs(lane_audit.audit(rows, rows), False)

    def test_review_and_final_require_exact_opposite_profile(self):
        for worker in WORKERS:
            for revise in (False, True):
                original = sequence(worker, revise)
                for index, row in enumerate(original):
                    if row[0] == 'work':
                        continue
                    invalid = list(original)
                    invalid[index] = (row[0], row[1], *worker, row[5])
                    self.assertIs(lane_audit.audit(invalid, invalid), False)

    def test_malformed_inputs_and_rows(self):
        valid = sequence()
        malformed = [
            None, (), 'rows', {}, tuple(valid),
            [None], [()], [valid[0][:-1]],
            [valid[0] + ('extra',)], [list(valid[0])],
        ]
        for column in (0, 2, 3, 4, 5):
            malformed.append(replace_cell(valid, 0, column, None))
            malformed.append(replace_cell(valid, 0, column, 7))
        for index in range(len(valid)):
            for turn in (False, True, 0.0, '0', None):
                malformed.append(replace_cell(valid, index, 1, turn))
        for invalid in malformed:
            with self.subTest(invalid=invalid):
                self.assertIs(lane_audit.audit(invalid, valid), False)
                self.assertIs(lane_audit.audit(valid, invalid), False)
                self.assertIs(lane_audit.audit(invalid, invalid), False)

    def test_identical_missing_extra_and_duplicate_rows_fail(self):
        rows = sequence(revise=True)
        invalid_sequences = [[], rows + [rows[-1]]]
        for index in range(len(rows)):
            invalid_sequences.append(rows[:index] + rows[index + 1:])
            invalid_sequences.append(rows[:index] + [rows[index]] + rows[index:])
        for invalid in invalid_sequences:
            with self.subTest(invalid=invalid):
                self.assertIs(lane_audit.audit(invalid, invalid), False)


if __name__ == '__main__':
    unittest.main()
