"""Regression tests for independently checked predecessor reuse."""

import itertools
import unittest
from unittest.mock import Mock, patch

import multi_reuse


class ReusePredecessorsTests(unittest.TestCase):
    def test_shared_predecessors_have_exact_arguments_and_sorted_result(self):
        deps = {
            1: (), 2: (), 3: (1, 2),
            4: (1, 2), 5: (1, 2), 6: (5,),
        }
        approved, failed = {4, 2, 3, 1}, {5}
        before = (dict(deps), set(approved), set(failed))
        native = Mock(return_value=15)
        with patch.object(multi_reuse, "_native_call", native):
            result = multi_reuse.reusable(deps, approved, failed)
        self.assertEqual(result, (1, 2, 3, 4))
        self.assertIs(type(result), tuple)
        native.assert_called_once_with("ccc_reuse", 6, 15, 16, 3)
        self.assertEqual((deps, approved, failed), before)

    def test_every_supported_width_includes_highest_lane_bit(self):
        for size in range(3, 9):
            with self.subTest(size=size):
                deps = {lane: () for lane in range(1, size + 1)}
                deps[size] = (1,)
                deps[2] = (size,)
                ok_mask = 1 | (1 << (size - 1))
                native = Mock(return_value=ok_mask)
                with patch.object(multi_reuse, "_native_call", native):
                    result = multi_reuse.reusable(deps, {size, 1}, {2})
                self.assertEqual(result, (1, size))
                native.assert_called_once_with(
                    "ccc_reuse", size, ok_mask, 2, ok_mask
                )

    def test_unsatisfied_predecessors_override_native_success(self):
        cases = [
            ({1: (), 2: (), 3: (2,), 4: ()}, {1}, {3}, 1, 4, 2),
            ({1: (), 2: (1,), 3: (), 4: ()}, {2}, {3}, 2, 4, 1),
            ({1: (), 2: (), 3: (2,), 4: ()}, {1}, {2, 3}, 1, 6, 2),
        ]
        for deps, approved, failed, ok_mask, bad_mask, preds_mask in cases:
            for native_result in (0, ok_mask):
                with self.subTest(deps=deps, native_result=native_result):
                    native = Mock(return_value=native_result)
                    with patch.object(multi_reuse, "_native_call", native):
                        result = multi_reuse.reusable(deps, approved, failed)
                    self.assertEqual(result, ())
                    native.assert_called_once_with(
                        "ccc_reuse", 4, ok_mask, bad_mask, preds_mask
                    )

    def test_cycles_are_rejected_before_native_even_outside_selected_lanes(self):
        cases = [
            ({1: (2,), 2: (1,), 3: ()}, {1}, {3}),
            ({1: (), 2: (), 3: (4,), 4: (3,)}, {1}, {2}),
        ]
        for deps, approved, failed in cases:
            with self.subTest(deps=deps):
                native = Mock(return_value=1)
                with patch.object(multi_reuse, "_native_call", native):
                    self.assertEqual(
                        multi_reuse.reusable(deps, approved, failed), ()
                    )
                native.assert_not_called()

    def test_wrong_missing_and_nonexact_native_results_use_python(self):
        class IntSubclass(int):
            pass

        deps = {1: (), 2: (1,), 3: (1, 2)}
        results = (
            0, 1, 2, 7, 11, -1, None, True, False,
            3.0, "3", IntSubclass(3), {}, object(),
        )
        for native_result in results:
            with self.subTest(native_result=native_result):
                native = Mock(return_value=native_result)
                with patch.object(multi_reuse, "_native_call", native):
                    result = multi_reuse.reusable(deps, {2, 1}, {3})
                self.assertEqual(result, (1, 2))
                native.assert_called_once_with("ccc_reuse", 3, 3, 4, 3)
        for native_result in (True, 3.0, IntSubclass(3)):
            with self.subTest(rejected_type=type(native_result)):
                with patch.object(
                    multi_reuse, "_native_call", Mock(return_value=native_result)
                ):
                    self.assertIs(
                        multi_reuse._native_mask(3, 3, 4, 3),
                        multi_reuse._MISSING,
                    )

    def test_native_absence_and_exceptions_preserve_both_python_outcomes(self):
        cases = [
            ({1: (), 2: (1,), 3: (1, 2)}, {1, 2}, {3}, (1, 2)),
            ({1: (), 2: (), 3: (2,)}, {1}, {3}, ()),
        ]
        for deps, approved, failed, expected in cases:
            for mode in ("absent", "unavailable", "exception"):
                with self.subTest(deps=deps, mode=mode):
                    if mode == "absent":
                        native = None
                    elif mode == "unavailable":
                        native = Mock(return_value=None)
                    else:
                        native = Mock(side_effect=RuntimeError("native failed"))
                    with patch.object(multi_reuse, "_native_call", native):
                        self.assertEqual(
                            multi_reuse.reusable(deps, approved, failed), expected
                        )
                    if native is not None:
                        self.assertEqual(native.call_count, 1)

    def test_invalid_inputs_are_rejected_before_native(self):
        class DictSubclass(dict):
            pass

        class SetSubclass(set):
            pass

        valid = {1: (), 2: (), 3: ()}
        invalid_deps = [
            None, [], {}, DictSubclass(valid),
            {1: (), 2: ()},
            {lane: () for lane in range(1, 10)},
            {0: (), 1: (), 2: ()},
            {True: (), 2: (), 3: ()},
            {1: (), 2: [1], 3: ()},
            {1: (), 2: (True,), 3: ()},
            {1: (), 2: (1, 1), 3: ()},
            {1: (1,), 2: (), 3: ()},
            {1: (), 2: (4,), 3: ()},
        ]
        cases = [(deps, {1}, {2}) for deps in invalid_deps]
        for invalid_set in (None, [], (), set(), frozenset({1}),
                            SetSubclass({1}), {True}, {1.0}, {0}, {4}):
            cases.append((valid, invalid_set, {2}))
            cases.append((valid, {2}, invalid_set))
        cases.append((valid, {1}, {1, 2}))
        for deps, approved, failed in cases:
            with self.subTest(deps=deps, approved=approved, failed=failed):
                native = Mock(return_value=1)
                with patch.object(multi_reuse, "_native_call", native):
                    self.assertEqual(
                        multi_reuse.reusable(deps, approved, failed), ()
                    )
                native.assert_not_called()

    def test_python_fallback_matches_original_rule_for_all_disjoint_sets(self):
        with patch.object(multi_reuse, "_native_call", None):
            for size in range(3, 9):
                deps = {
                    lane: tuple(
                        pred for pred in range(1, lane)
                        if pred == 1 or pred == lane - 1
                    )
                    for lane in range(1, size + 1)
                }
                for assignments in itertools.product((0, 1, 2), repeat=size):
                    approved = {
                        lane for lane, state in enumerate(assignments, 1)
                        if state == 1
                    }
                    failed = {
                        lane for lane, state in enumerate(assignments, 1)
                        if state == 2
                    }
                    if not approved or not failed:
                        continue
                    expected = tuple(sorted(approved)) if all(
                        pred in approved
                        for lane in approved | failed
                        for pred in deps[lane]
                    ) else ()
                    self.assertEqual(
                        multi_reuse.reusable(deps, approved, failed), expected,
                        (size, assignments),
                    )


if __name__ == "__main__":
    unittest.main()
