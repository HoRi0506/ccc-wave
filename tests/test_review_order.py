import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import copy
import unittest

from review_order import after_reviews


class IntSubclass(int):
    pass


class TupleSubclass(tuple):
    pass


class DictSubclass(dict):
    pass


class AfterReviewsTests(unittest.TestCase):
    def check(self, expected, required, passed, ordinal):
        actual = after_reviews(required, passed, ordinal)
        self.assertIs(type(actual), bool)
        self.assertIs(actual, expected)

    def test_empty_and_boundary_ordinals(self):
        cases = [
            (True, (), {}, 1),
            (True, (), {}, 42),
            (False, (1,), {1: 2}, 1),
            (True, (8,), {8: 1}, 2),
            (True, (1,), {1: 41}, 42),
            (False, (8,), {8: 42}, 41),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.check(*case)

    def test_every_valid_lane_and_ordinal(self):
        for lane in range(1, 9):
            for ordinal in range(1, 43):
                with self.subTest(lane=lane, ordinal=ordinal):
                    self.check(True, (), {lane: ordinal}, 1 if ordinal > 1 else 2)
                    if ordinal < 42:
                        self.check(True, (lane,), {lane: ordinal}, ordinal + 1)

    def test_missing_predecessors(self):
        for passed in ({}, {1: 1}, {8: 2}, {2: 1, 7: 2}):
            with self.subTest(passed=passed):
                self.check(False, (1, 8), passed, 3)

    def test_lane_and_tuple_order_do_not_determine_call_order(self):
        for required in ((1, 8), (8, 1)):
            for passed in ({1: 1, 8: 2}, {8: 1, 1: 2}):
                with self.subTest(required=required, passed=passed):
                    self.check(True, required, passed, 3)
                    self.check(False, required, passed, 2)
                    self.check(False, required, passed, 1)
        self.check(False, (1,), {1: 3}, 2)

    def test_unrelated_later_reviews_are_allowed(self):
        self.check(True, (1,), {1: 1, 8: 42}, 2)
        self.check(True, (), {8: 42}, 1)
        self.check(False, (1, 2), {1: 1, 8: 42}, 2)
        self.check(False, (1,), {1: 3, 8: 42}, 2)

    def test_equal_and_duplicate_passed_ordinals_are_rejected(self):
        for required in ((), (1,)):
            for passed in ({1: 2}, {1: 1, 8: 2}, {1: 1, 8: 1},
                           {1: 1, 7: 3, 8: 3}):
                with self.subTest(required=required, passed=passed):
                    self.check(False, required, passed, 2)

    def test_duplicate_required_lanes_are_rejected(self):
        for required in ((1, 1), (8, 8), (1, 8, 1)):
            with self.subTest(required=required):
                self.check(False, required, {1: 1, 8: 2}, 3)

    def test_required_and_passed_must_have_exact_container_types(self):
        for required in (None, 1, True, [], [1], {1}, {1: 1}, '1',
                         iter((1,)), TupleSubclass((1,))):
            with self.subTest(required=required):
                self.check(False, required, {1: 1}, 2)
        for passed in (None, 1, True, [], [(1, 1)], (), {1}, '1',
                       DictSubclass({1: 1})):
            with self.subTest(passed=passed):
                self.check(False, (), passed, 2)

    def test_invalid_required_members_and_passed_keys(self):
        for lane in (0, 9, -1, 10**100, True, False, 1.0, '1', None,
                     IntSubclass(1), (), frozenset(), [], {}, set()):
            with self.subTest(lane=lane):
                self.check(False, (lane,), {1: 1}, 2)
                if not isinstance(lane, (list, dict, set)):
                    self.check(False, (), {lane: 1}, 2)

    def test_invalid_worker_and_recorded_ordinals(self):
        for ordinal in (0, 43, -1, 10**100, True, False, 1.0, '1', None,
                        IntSubclass(1), (), [], {}, set()):
            with self.subTest(ordinal=ordinal):
                self.check(False, (), {}, ordinal)
                self.check(False, (), {8: ordinal}, 2)
                self.check(False, (8,), {8: ordinal}, 2)

    def test_inputs_are_not_mutated_on_success_or_failure(self):
        for required, passed, ordinal, expected in (
            ((8, 1), {8: 1, 1: 2, 7: 42}, 3, True),
            ((1, 8), {1: 1}, 3, False),
            (([],), {1: 1}, 3, False),
            ((1,), {1: [1]}, 3, False),
        ):
            with self.subTest(required=required, passed=passed):
                before = copy.deepcopy((required, passed))
                self.check(expected, required, passed, ordinal)
                self.assertEqual((required, passed), before)


if __name__ == '__main__':
    unittest.main()
