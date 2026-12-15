"""Standalone CCC acceptance probe."""

import unittest


def ready(stages) -> bool:
    """Return whether every request contains only terminal stage statuses."""
    terminal = {"verified", "anchor", "failed", "revise"}
    return (
        isinstance(stages, list)
        and bool(stages)
        and all(
            isinstance(request, list)
            and bool(request)
            and all(
                isinstance(status, str) and status in terminal
                for status in request
            )
            for request in stages
        )
    )


class ReadyTests(unittest.TestCase):
    def test_terminal_statuses(self):
        for status in ("verified", "anchor", "failed", "revise"):
            with self.subTest(status=status):
                self.assertIs(ready([[status]]), True)
        self.assertIs(
            ready([["verified", "anchor"], ["failed", "revise", "verified"]]),
            True,
        )

    def test_nonterminal_statuses(self):
        for status in ("running", "reserved", "saved"):
            with self.subTest(status=status):
                self.assertIs(ready([[status]]), False)
                self.assertIs(ready([["verified"], ["anchor", status]]), False)
                self.assertIs(ready([[status, "verified"], ["anchor"]]), False)

    def test_empty_lists(self):
        for stages in ([], [[]], [["verified"], []], [[], ["anchor"]]):
            with self.subTest(stages=stages):
                self.assertIs(ready(stages), False)

    def test_malformed_structure(self):
        for stages in (
            None, True, False, 0, 1.5, "verified", {},
            ["verified"], [None], [True], [0], [{}],
            [["verified"], "anchor"],
        ):
            with self.subTest(stages=stages):
                self.assertIs(ready(stages), False)

    def test_invalid_statuses(self):
        for status in (
            "", "unknown", "Verified", "verified ", " anchor",
            None, True, False, 0, 1.5, [], {}, ["verified"],
        ):
            with self.subTest(status=status):
                self.assertIs(ready([[status]]), False)
                self.assertIs(ready([["verified"], ["anchor", status]]), False)
