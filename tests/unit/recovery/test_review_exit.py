"""Recovery selection when one lane's review ends without approval."""

import copy
import unittest

import carry_io

MIRRORED_LANES = ((1, 2), (2, 1))
TERMINAL_REVIEWS = ("failed", "anchor", "revise")
THREE_LANE_DEPS = {1: (), 2: (), 3: (1, 2)}
NO_SELECTION = ((), set())


def row(stage, lane, turn, status):
    return [stage, lane, turn, status, "opus", "medium"]


def first_review_exit(failed, approved, status):
    """Both works verified; one lane's first review ends with status."""
    rows = [row("work", lane, 0, "verified") for lane in (1, 2)]
    outcomes = {failed: status, approved: "verified"}
    rows.extend(row("review", lane, 0, outcomes[lane]) for lane in (1, 2))
    return rows


def second_review_exit(failed, approved, status):
    """One lane is revised once, then its second review ends with status."""
    return first_review_exit(failed, approved, "revise") + [
        row("work", failed, 1, "verified"),
        row("review", failed, 1, status),
    ]


def exit_cases():
    """List (subTest labels, rows, expected selection) for every exit."""
    return [
        (
            {"history": build.__name__, "failed": failed, "status": status},
            build(failed, approved, status),
            ((approved,), {failed}),
        )
        for build in (first_review_exit, second_review_exit)
        for failed, approved in MIRRORED_LANES
        for status in TERMINAL_REVIEWS
    ]


class ReviewExitTests(unittest.TestCase):
    def assert_selection(self, rows, expected):
        before = copy.deepcopy(rows)
        self.assertEqual(carry_io.selection(None, rows, 2), expected)
        self.assertEqual(rows, before)

    def assert_group_plan(self, rows, expected):
        rows_before = copy.deepcopy(rows)
        deps = dict(THREE_LANE_DEPS)
        histories = carry_io._histories(rows, 3)
        histories_before = copy.deepcopy(histories)
        self.assertEqual(carry_io._group_plan(deps, histories, 3), expected)
        self.assertEqual(rows, rows_before)
        self.assertEqual(deps, THREE_LANE_DEPS)
        self.assertEqual(histories, histories_before)

    def test_anchor_review_keeps_verified_peer(self):
        rows = [
            row("work", 1, 0, "verified"),
            row("work", 2, 0, "verified"),
            row("review", 1, 0, "anchor"),
            row("review", 2, 0, "verified"),
        ]
        self.assert_selection(rows, ((2,), {1}))

    def test_terminal_review_selects_failed_lane_and_keeps_peer(self):
        for labels, rows, expected in exit_cases():
            with self.subTest(**labels):
                self.assert_selection(rows, expected)

    def test_three_lane_plan_keeps_peer_before_dependent_starts(self):
        # An absent lane 3 history is rejected, so nothing is selected.
        for labels, rows, _ in exit_cases():
            with self.subTest(**labels):
                self.assert_group_plan(rows, NO_SELECTION)

    def test_three_lane_plan_keeps_peer_with_pending_dependent(self):
        for labels, rows, expected in exit_cases():
            with self.subTest(**labels):
                rows.append(row("work", 3, 0, "pending"))
                self.assert_group_plan(rows, expected)

    def test_peer_continued_after_terminal_review_is_not_approved(self):
        for failed, peer in MIRRORED_LANES:
            for status in ("anchor", "failed"):
                with self.subTest(failed=failed, peer=peer, status=status):
                    rows = [
                        row("work", failed, 0, "failed"),
                        row("work", peer, 0, "verified"),
                        row("review", peer, 0, status),
                        row("work", peer, 1, "verified"),
                        row("review", peer, 1, "verified"),
                    ]
                    self.assert_selection(rows, NO_SELECTION)

    def test_malformed_field_types_are_rejected(self):
        fields = (
            ("stage", 0, None),
            ("lane", 1, "1"),
            ("turn", 2, "0"),
            ("status", 3, None),
        )
        for name, index, value in fields:
            with self.subTest(field=name):
                rows = first_review_exit(1, 2, "anchor")
                rows[2][index] = value
                self.assert_selection(rows, NO_SELECTION)

    def test_malformed_containers_are_rejected(self):
        for name, rows in (("rows", 7), ("row", [7])):
            with self.subTest(container=name):
                self.assert_selection(rows, NO_SELECTION)


if __name__ == "__main__":
    unittest.main()
