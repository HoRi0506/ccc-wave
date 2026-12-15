import copy
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"wave"))

from multi_reuse import reusable


class IntSubclass(int):
    pass


class DictSubclass(dict):
    pass


class TupleSubclass(tuple):
    pass


class SetSubclass(set):
    pass


class ReusablePolicyTests(unittest.TestCase):
    def assert_policy(self, deps, approved, failed, expected=()):
        before = copy.deepcopy((deps, approved, failed))
        result = reusable(deps, approved, failed)
        self.assertIs(type(result), tuple)
        self.assertEqual(result, expected)
        self.assertEqual((deps, approved, failed), before)

    def test_valid_chains_at_every_supported_size(self):
        for size in range(3, 9):
            with self.subTest(size=size):
                deps = {lane: (() if lane == 1 else (lane - 1,))
                        for lane in range(1, size + 1)}
                self.assert_policy(deps, set(range(1, size)), {size},
                                   tuple(range(1, size)))

    def test_fan_in_and_shared_predecessors(self):
        deps = {1: (), 2: (), 3: (2, 1), 4: (1, 2), 5: (4, 3)}
        self.assert_policy(deps, {4, 2, 1, 3}, {5}, (1, 2, 3, 4))

    def test_independent_failures_preserve_approved_branches(self):
        deps = {1: (), 2: (), 3: (), 4: (1,), 5: (1,), 6: (4,)}
        self.assert_policy(deps, {6, 4, 1}, {2, 5}, (1, 4, 6))

    def test_unstarted_lanes_may_depend_on_failed_or_unstarted_lanes(self):
        deps = {1: (), 2: (), 3: (2,), 4: (3,)}
        self.assert_policy(deps, {1}, {2}, (1,))

    def test_dictionary_order_does_not_determine_output(self):
        deps = {4: (), 3: (), 2: (), 1: ()}
        self.assert_policy(deps, {4, 2}, {3}, (2, 4))

    def test_every_started_predecessor_must_be_approved(self):
        cases = [
            ({1: (), 2: (), 3: (2,)}, {1, 3}, {2}),
            ({1: (), 2: (3,), 3: ()}, {1}, {2}),
            ({1: (), 2: (), 3: (2,)}, {1}, {2, 3}),
            ({1: (3,), 2: (), 3: ()}, {1}, {2}),
            ({1: (3,), 2: (), 3: (4,), 4: ()}, {1, 3}, {2}),
        ]
        for deps, approved, failed in cases:
            with self.subTest(deps=deps, approved=approved, failed=failed):
                self.assert_policy(deps, approved, failed)

    def test_invalid_graphs_are_rejected_even_in_unstarted_lanes(self):
        cases = [
            {1: (), 2: (), 3: (3,)},
            {1: (), 2: (), 3: (4,), 4: (3,)},
            {1: (), 2: (), 3: (4,), 4: (5,), 5: (3,)},
            {1: (), 2: (), 3: (9,)},
            {1: (), 2: (), 3: (0,)},
            {1: (), 2: (), 3: (-1,)},
            {1: (), 2: (), 3: (1, 1)},
        ]
        for deps in cases:
            with self.subTest(deps=deps):
                self.assert_policy(deps, {1}, {2})

    def test_lane_count_and_contiguous_key_boundaries(self):
        for size in (0, 1, 2, 9):
            with self.subTest(size=size):
                self.assert_policy(dict.fromkeys(range(1, size + 1), ()), {1}, {2})
        for keys in ((0, 1, 2), (-1, 1, 2), (1, 2, 4)):
            with self.subTest(keys=keys):
                self.assert_policy(dict.fromkeys(keys, ()), {1}, {2})

    def test_dictionary_and_key_types_must_be_exact(self):
        base = {1: (), 2: (), 3: ()}
        for deps in (None, [], (), [(1, ()), (2, ()), (3, ())], DictSubclass(base)):
            with self.subTest(deps=deps):
                self.assert_policy(deps, {1}, {2})
        for key in (True, 1.0, '1', IntSubclass(1)):
            with self.subTest(key=key, key_type=type(key)):
                self.assert_policy({key: (), 2: (), 3: ()}, {1}, {2})

    def test_predecessor_container_types_must_be_exact(self):
        for predecessors in (None, 1, '1', [1], {1}, {1: ()},
                             frozenset({1}), TupleSubclass((1,))):
            with self.subTest(predecessors=predecessors):
                self.assert_policy({1: (), 2: (), 3: predecessors}, {1}, {2})

    def test_malformed_predecessors_do_not_raise(self):
        for member in (True, False, 1.0, '1', None, IntSubclass(1),
                       [], {}, set(), (1,), frozenset({1})):
            with self.subTest(member=member, member_type=type(member)):
                self.assert_policy({1: (), 2: (), 3: (member,)}, {1}, {2})

    def test_status_sets_must_be_exact_nonempty_and_disjoint(self):
        deps = {1: (), 2: (), 3: ()}
        malformed = (None, [], [1], [[1]], [{}], (), (1,), '1',
                     {1: True}, frozenset({1}), SetSubclass({1}))
        for status in malformed:
            with self.subTest(status=status, position='approved'):
                self.assert_policy(deps, status, {2})
            with self.subTest(status=status, position='failed'):
                self.assert_policy(deps, {2}, status)
        for approved, failed in ((set(), {2}), ({1}, set()),
                                 (set(), set()), ({1}, {1}), ({1, 2}, {2, 3})):
            with self.subTest(approved=approved, failed=failed):
                self.assert_policy(deps, approved, failed)

    def test_status_members_must_be_exact_known_integers(self):
        deps = {1: (), 2: (), 3: ()}
        for member in (True, False, 1.0, '1', None, IntSubclass(1),
                       0, -1, 4, (1,), frozenset({1})):
            with self.subTest(member=member, member_type=type(member), side='approved'):
                self.assert_policy(deps, {member}, {2})
            with self.subTest(member=member, member_type=type(member), side='failed'):
                self.assert_policy(deps, {2}, {member})

    def test_repeated_calls_have_no_retained_state(self):
        deps = {1: (), 2: (), 3: ()}
        self.assert_policy(deps, {1}, {2}, (1,))
        self.assert_policy(deps, {3}, {1}, (3,))
        self.assert_policy(deps, {1}, {1})
        self.assert_policy(deps, {1}, {2}, (1,))


if __name__ == '__main__':
    unittest.main()
