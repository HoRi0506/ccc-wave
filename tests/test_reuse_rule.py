import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import unittest

from reuse_rule import select_lane

PAR = [[1, 2]]
FWD = [[1], [2]]
REV = [[2], [1]]


def row(stage, lane, turn, status):
    return [stage, lane, turn, status, "model", "high"]


def approved(lane):
    return [row("work", lane, 0, "verified"),
            row("review", lane, 0, "verified")]


def denied(lane, status="revise"):
    return [row("work", lane, 0, "verified"),
            row("review", lane, 0, status)]


class ParallelTests(unittest.TestCase):
    def test_lane_one(self):
        self.assertEqual(select_lane(approved(1) + denied(2), PAR), 1)

    def test_lane_two_interleaved(self):
        rows = [denied(1)[0], approved(2)[0], denied(1)[1], approved(2)[1]]
        self.assertEqual(select_lane(rows, PAR), 2)

    def test_denial_statuses(self):
        for status in ("anchor", "failed", "revise"):
            self.assertEqual(
                select_lane(approved(1) + denied(2, status), PAR), 1)

    def test_other_lane_bad_last_status(self):
        self.assertIsNone(select_lane(approved(1) + denied(2, "pending"), PAR))

    def test_other_lane_needs_work(self):
        rows = approved(1) + [row("review", 2, 0, "failed")]
        self.assertIsNone(select_lane(rows, PAR))
        self.assertIsNone(select_lane(approved(1), PAR))

    def test_ignores_unknown_stages(self):
        rows = [row("plan", 9, 7, "x")] + approved(1) + denied(2)
        self.assertEqual(select_lane(rows, PAR), 1)


class SerialTests(unittest.TestCase):
    def test_forward_first_level(self):
        self.assertEqual(select_lane(approved(1) + denied(2), FWD), 1)
        self.assertIsNone(select_lane(approved(2) + denied(1), FWD))

    def test_reverse_first_level(self):
        self.assertEqual(select_lane(approved(2) + denied(1), REV), 2)
        self.assertIsNone(select_lane(approved(1) + denied(2), REV))


class RejectionTests(unittest.TestCase):
    def test_both_approved(self):
        self.assertIsNone(select_lane(approved(1) + approved(2), PAR))

    def test_none_approved(self):
        self.assertIsNone(select_lane(denied(1) + denied(2), PAR))

    def test_repaired_and_reapproved(self):
        rows = denied(1) + [row("work", 1, 1, "verified"),
                            row("review", 1, 1, "verified")] + denied(2)
        self.assertEqual(select_lane(rows, PAR),1)

    def test_denied_lane_later_verified(self):
        rows = approved(1) + denied(2) + [row("review", 2, 1, "verified")]
        self.assertIsNone(select_lane(rows, PAR))

    def test_extra_row_on_approved_lane(self):
        rows = approved(1) + [row("work", 1, 1, "failed")] + denied(2)
        self.assertIsNone(select_lane(rows, PAR))

    def test_checks_or_final_forbid(self):
        for stage in ("checks", "final"):
            rows = approved(1) + denied(2) + [row(stage, 1, 0, "verified")]
            self.assertIsNone(select_lane(rows, PAR))

    def test_bad_lane_or_turn(self):
        self.assertIsNone(
            select_lane(approved(1) + denied(2) + [row("work", 3, 0, "x")], PAR))
        self.assertIsNone(
            select_lane(approved(1) + denied(2) + [row("work", 2, 2, "x")], PAR))

    def test_bool_lane_and_turn(self):
        rows = approved(1) + denied(2)
        rows[0] = ["work", True, 0, "verified", "m", "e"]
        self.assertIsNone(select_lane(rows, PAR))
        rows = approved(1) + denied(2)
        rows[0] = ["work", 1, False, "verified", "m", "e"]
        self.assertIsNone(select_lane(rows, PAR))

    def test_bool_groups(self):
        good = approved(1) + denied(2)
        self.assertIsNone(select_lane(good, [[True, 2]]))
        self.assertIsNone(select_lane(good, [[True], [2]]))
        self.assertIsNone(select_lane(good, [[1.0, 2]]))

    def test_bad_groups_shape(self):
        good = approved(1) + denied(2)
        for groups in ([[1, 2, 3]], [[2, 1]], [(1, 2)], ([1, 2],), [], None,
                       [[1], [2], []]):
            self.assertIsNone(select_lane(good, groups))

    def test_malformed_rows(self):
        good = approved(1) + denied(2)
        self.assertIsNone(select_lane(tuple(good), PAR))
        self.assertIsNone(select_lane(good + [("work", 1, 0, "v", "m", "e")], PAR))
        self.assertIsNone(select_lane(good + [["work", 1, 0, "v", "m"]], PAR))
        self.assertIsNone(select_lane(good + [["plan", 1, 0, "v", "m", 5]], PAR))
        self.assertIsNone(select_lane(good + [None], PAR))


if __name__ == "__main__":
    unittest.main()
