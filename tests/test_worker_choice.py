"""Independent tests for worker eligibility selection."""

import copy
import unittest

from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))
from worker_choice import choose


class WorkerChoiceTests(unittest.TestCase):
    def assert_rejected(self, order, availability, allow_fallback):
        inputs = (order, availability, allow_fallback)
        before = copy.deepcopy(inputs)
        with self.assertRaises(ValueError):
            choose(*inputs)
        self.assertEqual(inputs, before)

    def test_all_statuses_flags_and_orders(self):
        statuses = ("ready", "unknown", "unavailable")
        # Expected ranks indexed by the second worker's status; None means error.
        cases = (
            ("ready", False, (1, 1, 1)),
            ("ready", True, (1, 1, 1)),
            ("unknown", False, (1, 1, 1)),
            ("unknown", True, (1, 1, 1)),
            ("unavailable", False, (None, None, None)),
            ("unavailable", True, (2, None, None)),
        )
        for order in (["codex", "claude"], ["claude", "codex"]):
            for first_status, flag, expected_ranks in cases:
                for second_status, expected in zip(statuses, expected_ranks):
                    availability = {
                        order[0]: first_status,
                        order[1]: second_status,
                    }
                    with self.subTest(order=order, availability=availability, flag=flag):
                        if expected is None:
                            self.assert_rejected(order, availability, flag)
                        else:
                            before = copy.deepcopy((order, availability))
                            result = choose(order, availability, flag)
                            self.assertIs(type(result), int)
                            self.assertEqual(result, expected)
                            self.assertEqual((order, availability), before)

    def test_malformed_orders(self):
        invalid_orders = (
            None, False, True, 0, 1.5, "codex", {},
            [], ["codex"], ["codex", "claude", "codex"],
            ["codex", "codex"], ["claude", "claude"],
            ["other", "claude"], ["codex", "other"],
            ["Codex", "claude"], ["codex", "claude "],
        )
        for order in invalid_orders:
            with self.subTest(order=order):
                self.assert_rejected(
                    order, {"codex": "ready", "claude": "ready"}, True
                )
        for bad in (None, False, True, 0, 1.5, [], {}, ["codex"]):
            for position in (0, 1):
                order = ["codex", "claude"]
                order[position] = bad
                with self.subTest(order=order):
                    self.assert_rejected(
                        order, {"codex": "ready", "claude": "ready"}, True
                    )

    def test_malformed_availability_containers_and_keys(self):
        invalid_availability = (
            None, False, True, 0, 1.5, "ready", [],
            [["codex", "ready"], ["claude", "ready"]],
            {}, {"codex": "ready"}, {"claude": "ready"},
            {"codex": "ready", "other": "ready"},
            {"Codex": "ready", "claude": "ready"},
            {"codex": "ready", "claude": "ready", "extra": "ready"},
            {"codex": "ready", "claude": "ready", "reviewer": "ready"},
            {"codex": "ready", "claude": "ready", "plan": "ready"},
        )
        for availability in invalid_availability:
            with self.subTest(availability=availability):
                self.assert_rejected(["codex", "claude"], availability, True)

    def test_every_availability_value_is_validated_before_selection(self):
        invalid_statuses = (
            None, False, True, 0, 1, 1.5, "", "Ready", "ready ",
            "UNKNOWN", "busy", [], {}, ["ready"], {"status": "ready"},
        )
        for order in (["codex", "claude"], ["claude", "codex"]):
            for worker in order:
                for status in invalid_statuses:
                    for flag in (False, True):
                        availability = {"codex": "ready", "claude": "ready"}
                        availability[worker] = status
                        with self.subTest(order=order, worker=worker, status=status, flag=flag):
                            self.assert_rejected(order, availability, flag)

    def test_fallback_requires_an_actual_bool_even_when_first_is_ready(self):
        for flag in (None, 0, 1, 0.0, 1.0, "", "true", "false", [], {}, [True]):
            with self.subTest(flag=flag):
                self.assert_rejected(
                    ["codex", "claude"],
                    {"codex": "ready", "claude": "ready"},
                    flag,
                )


if __name__ == "__main__":
    unittest.main()
