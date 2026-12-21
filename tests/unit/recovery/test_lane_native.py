"""Native lane reuse decision: argument order, fallback and unchanged gates."""

import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import reuse_rule

PARALLEL = [[1, 2]]
FORWARD = [[1], [2]]
BACKWARD = [[2], [1]]


def row(stage, lane, status, turn=0):
    return [stage, lane, turn, status, "", ""]


def approved(lane):
    return [row("work", lane, "completed"), row("review", lane, "verified")]


def pending(lane):
    return [row("work", lane, "pending")]


def failed(lane):
    return [row("work", lane, "failed")]


class LaneNativeTest(unittest.TestCase):
    def setUp(self):
        # approved_attempt may use native_metrics itself; isolate this decision.
        patcher = mock.patch.object(reuse_rule, "_approved_attempt", return_value=0)
        self.attempt = patcher.start()
        self.addCleanup(patcher.stop)

    def select(self, rows, groups, native, **options):
        module = SimpleNamespace(call=native)
        with mock.patch.dict(sys.modules, {"native_metrics": module}):
            return reuse_rule.select_lane(rows, groups, **options)

    def assert_lane(self, actual, expected):
        self.assertEqual(actual, expected)
        self.assertIs(type(actual), type(expected))

    def test_directions_and_argument_order(self):
        cases = [
            (1, PARALLEL, 3, 1),
            (2, PARALLEL, 3, 2),
            (1, FORWARD, 1, 1),
            (2, FORWARD, 1, None),
            (1, BACKWARD, 2, None),
            (2, BACKWARD, 2, 2),
        ]
        for lane, groups, mask, expected in cases:
            other = 3 - lane
            for rest, interrupted, flags, allowed in [
                (pending(other), True, (1, 0), True),
                (failed(other), True, (0, 1), True),
                (failed(other), False, (0, 1), True),
                (pending(other), False, (0, 0), False),
                ([], True, (0, 0), False),
                (pending(other) + pending(other), True, (0, 0), False),
                ([row("work", other, "pending", 1)], True, (0, 0), False),
            ]:
                wanted = expected if allowed else None
                with self.subTest(lane=lane, groups=groups, rest=rest,
                                  interrupted=interrupted):
                    native = mock.Mock(return_value=wanted or 0)
                    actual = self.select(approved(lane) + rest, groups, native,
                                         interrupted=interrupted)
                    self.assert_lane(actual, wanted)
                    native.assert_called_once_with(
                        "ccc_reuse_lane", lane, mask, *flags)
                    for value in native.call_args[0][1:]:
                        self.assertIs(type(value), int)

    def test_every_failed_status_is_denied(self):
        for status in ("anchor", "failed", "revise"):
            with self.subTest(status=status):
                native = mock.Mock(return_value=1)
                rows = approved(1) + [row("work", 2, status)]
                self.assert_lane(self.select(rows, PARALLEL, native), 1)
                native.assert_called_once_with("ccc_reuse_lane", 1, 3, 0, 1)

    def test_pending_skips_denied(self):
        native = mock.Mock(return_value=1)
        with mock.patch.object(reuse_rule, "_denied") as denied:
            actual = self.select(approved(1) + pending(2), PARALLEL, native,
                                 interrupted=True)
        self.assert_lane(actual, 1)
        denied.assert_not_called()

    def test_bad_responses_keep_python_decision(self):
        cases = [
            (approved(1) + failed(2), PARALLEL, 1),
            (approved(2) + failed(1), PARALLEL, 2),
            (approved(2) + failed(1), FORWARD, None),
            (approved(1) + pending(2), PARALLEL, None),
        ]
        for rows, groups, expected in cases:
            for response in (None, -1, 0, 1, 2, 3, True, False, 1.0, 2.0, "1"):
                with self.subTest(expected=expected, response=response):
                    native = mock.Mock(return_value=response)
                    self.assert_lane(self.select(rows, groups, native), expected)
                    self.assertEqual(native.call_count, 1)

    def test_call_errors_keep_python_decision(self):
        for error in (RuntimeError("x"), OSError("x"), TypeError("x")):
            for groups, expected in ((FORWARD, 1), (BACKWARD, None)):
                with self.subTest(error=error, groups=groups):
                    native = mock.Mock(side_effect=error)
                    actual = self.select(approved(1) + failed(2), groups, native)
                    self.assert_lane(actual, expected)
                    self.assertEqual(native.call_count, 1)

    def test_missing_module_or_call_keeps_python_decision(self):
        for module in (None, SimpleNamespace()):
            for groups, expected in ((FORWARD, 1), (BACKWARD, None)):
                with self.subTest(module=module, groups=groups):
                    with mock.patch.dict(sys.modules, {"native_metrics": module}):
                        actual = reuse_rule.select_lane(
                            approved(1) + failed(2), groups)
                    self.assert_lane(actual, expected)

    def test_gates_reject_before_native(self):
        good = approved(1) + failed(2)
        cases = [
            ("no approval", failed(1) + failed(2), PARALLEL),
            ("empty", [], PARALLEL),
            ("both approved", approved(1) + approved(2), PARALLEL),
            ("checks started", good + [row("checks", 1, "pending")], PARALLEL),
            ("final started", good + [row("final", 1, "pending")], PARALLEL),
            ("bad lane", good + [row("work", 3, "failed")], PARALLEL),
            ("bad turn", good + [row("work", 2, "failed", 2)], PARALLEL),
            ("bad row", good + [["work", 2]], PARALLEL),
            ("tuple rows", tuple(good), PARALLEL),
            ("empty groups", good, []),
            ("bool group", good, [[True, 2]]),
            ("reversed group", good, [[2, 1]]),
        ]
        for name, rows, groups in cases:
            with self.subTest(name=name):
                native = mock.Mock(return_value=1)
                self.assertIsNone(
                    self.select(rows, groups, native, interrupted=True))
                native.assert_not_called()

    def test_unapproved_attempt_rejects_before_native(self):
        self.attempt.return_value = None
        native = mock.Mock(return_value=1)
        self.assertIsNone(self.select(approved(1) + failed(2), PARALLEL, native))
        self.attempt.assert_called_once_with(approved(1))
        native.assert_not_called()

    def test_nonstandard_interrupted_skips_native(self):
        for value, rest, groups, expected in [
            (1, pending(2), PARALLEL, 1),
            ("yes", pending(2), FORWARD, 1),
            (1, pending(2), BACKWARD, None),
            (0, pending(2), PARALLEL, None),
            (None, pending(2), PARALLEL, None),
            (None, failed(2), PARALLEL, 1),
            (0, failed(2), BACKWARD, None),
        ]:
            with self.subTest(value=value, rest=rest, groups=groups):
                native = mock.Mock(return_value=2)
                actual = self.select(approved(1) + rest, groups, native,
                                     interrupted=value)
                self.assert_lane(actual, expected)
                native.assert_not_called()

    def test_interrupted_bool_may_clear_groups(self):
        groups = [[1, 2]]

        class Clearing:
            def __bool__(self):
                groups.clear()
                return True

        native = mock.Mock(return_value=2)
        actual = self.select(approved(1) + pending(2), groups, native,
                             interrupted=Clearing())
        self.assert_lane(actual, 1)
        self.assertEqual(groups, [])
        native.assert_not_called()

    def test_falsy_interrupted_is_tested_again_as_pending(self):
        answers = [False, True]

        class Changing:
            def __bool__(self):
                return answers.pop(0)

        native = mock.Mock(return_value=2)
        with mock.patch.object(reuse_rule, "_denied") as denied:
            actual = self.select(approved(1) + pending(2), PARALLEL, native,
                                 interrupted=Changing())
        self.assert_lane(actual, 1)
        self.assertEqual(answers, [])
        denied.assert_not_called()
        native.assert_not_called()


if __name__ == "__main__":
    unittest.main()
