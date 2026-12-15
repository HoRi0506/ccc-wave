"""Tests for review job selection, forwarding, and validation."""

import copy
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))

from review_inputs import review_jobs


class ReviewJobsTests(unittest.TestCase):
    def setUp(self):
        self.roles = [
            [{"name": "worker-1"}, {"name": "reviewer-1"}],
            [{"name": "worker-2"}, {"name": "reviewer-2"}],
        ]
        self.sources = [{"url": "https://example.com/source"}]
        self.report = {
            "questions": ["Question one", "Question two"],
            "limitations": [["Missing date", "Missing author"], ["Missing sample"]],
            "claims": [
                {"id": 12, "result": 2, "text": "Second lane first claim"},
                {"id": 13, "result": 1, "text": "First lane first claim"},
                {"id": 14, "result": 2, "text": "Second lane second claim"},
                {"id": 11, "result": 1, "text": "First lane second claim"},
            ],
            "review_ids": [11, 14, 13],
            "conflicts": [[13, 14]],
        }

    def test_partial_selection_preserves_order_and_forwards_each_lane(self):
        before = copy.deepcopy((self.report, self.sources, self.roles))
        jobs = review_jobs(self.report, self.sources, self.roles)
        self.assertIsInstance(jobs, list)
        self.assertEqual([job[0] for job in jobs], [1, 2])
        self.assertTrue(all(isinstance(job, tuple) for job in jobs))
        self.assertEqual(
            [[claim["id"] for claim in job[2]["selected"]] for job in jobs],
            [[13, 11], [14]],
        )
        for lane, reviewer, payload in jobs:
            self.assertIs(reviewer, self.roles[lane - 1][1])
            self.assertEqual(set(payload), {
                "selected", "question", "limitations", "context",
                "conflicts", "evidence",
            })
            self.assertEqual(payload["question"], self.report["questions"][lane - 1])
            self.assertIs(payload["limitations"], self.report["limitations"][lane - 1])
            self.assertIs(payload["context"], self.report["claims"])
            self.assertIs(payload["conflicts"], self.report["conflicts"])
            self.assertIs(payload["evidence"], self.sources)
            for claim in payload["selected"]:
                self.assertTrue(any(claim is item for item in self.report["claims"]))
        self.assertEqual(jobs[0][2]["limitations"], ["Missing date", "Missing author"])
        self.assertEqual(jobs[1][2]["limitations"], ["Missing sample"])
        self.assertEqual((self.report, self.sources, self.roles), before)

    def test_select_all(self):
        self.report["review_ids"] = [11, 12, 13, 14]
        jobs = review_jobs(self.report, self.sources, self.roles)
        self.assertEqual(
            [[claim["id"] for claim in job[2]["selected"]] for job in jobs],
            [[13, 11], [12, 14]],
        )

    def test_select_none(self):
        self.report["review_ids"] = []
        self.assertEqual(review_jobs(self.report, self.sources, self.roles), [])

    def test_only_selected_lane_is_returned(self):
        self.report["review_ids"] = [14]
        jobs = review_jobs(self.report, self.sources, self.roles)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0][0], 2)
        self.assertIs(jobs[0][1], self.roles[1][1])
        self.assertEqual(jobs[0][2]["selected"], [self.report["claims"][2]])

    def test_single_role(self):
        self.roles = self.roles[:1]
        self.report["questions"] = self.report["questions"][:1]
        self.report["limitations"] = [[]]
        self.report["claims"] = [self.report["claims"][1]]
        self.report["review_ids"] = [13]
        self.report["conflicts"] = []
        jobs = review_jobs(self.report, self.sources, self.roles)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0][0], 1)
        self.assertIs(jobs[0][1], self.roles[0][1])
        self.assertEqual(jobs[0][2]["limitations"], [])

    def test_invalid_limitations_even_in_unselected_lanes(self):
        for review_ids in ([], [13]):
            for lane in range(2):
                for invalid in ("text", ("text",), None, [1], ["text", None]):
                    with self.subTest(ids=review_ids, lane=lane, invalid=invalid):
                        report = copy.deepcopy(self.report)
                        report["review_ids"] = review_ids
                        report["limitations"][lane] = invalid
                        before = copy.deepcopy(report)
                        with self.assertRaises(ValueError):
                            review_jobs(report, self.sources, self.roles)
                        self.assertEqual(report, before)

    def test_question_and_limitation_lengths(self):
        for role_count in (1, 2):
            for field in ("questions", "limitations"):
                for length in (role_count - 1, role_count + 1):
                    with self.subTest(roles=role_count, field=field, length=length):
                        report = copy.deepcopy(self.report)
                        report["questions"] = ["question"] * role_count
                        report["limitations"] = [[] for _ in range(role_count)]
                        report[field] = (["question"] * length if field == "questions"
                                         else [[] for _ in range(length)])
                        report["review_ids"] = []
                        with self.assertRaises(ValueError):
                            review_jobs(report, self.sources, self.roles[:role_count])


if __name__ == "__main__":
    unittest.main()
