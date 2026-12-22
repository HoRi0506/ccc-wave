"""Recovery bridge tests; actual native ABI checks run in the host suite."""

import copy
import importlib.util
import itertools
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


_ROOT = Path(__file__).resolve().parents[3]


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, _ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _certificate(*lanes):
    return sum(lane << (4 * step) for step, lane in enumerate(lanes))


class _Int(int):
    pass


class ResumeOrderTests(unittest.TestCase):
    def setUp(self):
        self.order = _load("_test_resume_order", "wave/recovery/policy/resume_order.py")
        with patch.dict(sys.modules, {"resume_order": self.order}):
            self.reuse = _load("_test_multi_reuse", "wave/recovery/multi_reuse.py")
        self.reuse._native_call = None
        self.deps = {1: (), 2: (1,), 3: ()}

    def test_native_certificate_skips_python_and_preserves_reuse_call(self):
        self.order._native_call = Mock(return_value=0x321)
        self.reuse._native_call = Mock(return_value=1)
        with patch.object(self.reuse, "_acyclic", side_effect=AssertionError) as fallback:
            self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), (1,))
        fallback.assert_not_called()
        self.order._native_call.assert_called_once_with("ccc_resume_order", 3, 0x100, 0)
        self.reuse._native_call.assert_called_once_with("ccc_reuse", 3, 1, 2, 1)

    def test_packing_all_counts_and_unsigned_low_word(self):
        for n in range(3, 9):
            with self.subTest(n=n):
                deps = {lane: tuple(range(lane + 1, n + 1))
                        for lane in range(1, n + 1)}
                self.order._native_call = Mock(
                    return_value=_certificate(*range(n, 0, -1)))
                fallback = Mock(side_effect=AssertionError)
                self.assertTrue(self.order.acyclic(deps, frozenset(deps), fallback))
                raw = sum(sum(1 << (p - 1) for p in deps[lane]) << (8 * (lane - 1))
                          for lane in deps)
                self.order._native_call.assert_called_once_with(
                    "ccc_resume_order", n, raw & 0xffffffff, raw >> 32)
                fallback.assert_not_called()
        self.order._native_call.assert_called_once_with(
            "ccc_resume_order", 8, 0xf0f8fcfe, 0x0080c0e0)

    def test_any_valid_topological_order_is_safe(self):
        deps = {1: (3,), 2: (), 3: (), 4: ()}
        self.order._native_call = Mock(return_value=_certificate(3, 4, 1, 2))
        with patch.object(self.reuse, "_acyclic", side_effect=AssertionError) as fallback:
            self.assertEqual(self.reuse.reusable(deps, {3}, {1}), (3,))
        fallback.assert_not_called()
        self.order._native_call.assert_called_once_with("ccc_resume_order", 4, 4, 0)

    def test_untrusted_certificates_use_python(self):
        values = (None, -1, 0, True, False, 1.0, "801", [], _Int(0x321),
                  0x21, 0x3211, 0x324, 0x311, 0x320, 0x312,
                  1 << 63, (1 << 4096) | 0x321)
        for value in values:
            with self.subTest(value=value):
                self.order._native_call = Mock(return_value=value)
                with patch.object(self.reuse, "_acyclic", wraps=self.reuse._acyclic) as fallback:
                    self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), (1,))
                fallback.assert_called_once_with(self.deps, frozenset(self.deps))

    def test_missing_and_raising_native_use_python(self):
        for native in (None, Mock(return_value=None), Mock(side_effect=RuntimeError("native"))):
            with self.subTest(native=native):
                self.order._native_call = native
                with patch.object(self.reuse, "_acyclic", wraps=self.reuse._acyclic) as fallback:
                    self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), (1,))
                fallback.assert_called_once_with(self.deps, frozenset(self.deps))

    def test_missing_adapter_import_is_optional(self):
        with patch.dict(sys.modules, {"native_metrics": None}):
            order = _load("_test_resume_order_missing", "wave/recovery/policy/resume_order.py")
        self.assertIsNone(order._native_call)
        fallback = Mock(return_value=True)
        self.assertTrue(order.acyclic(self.deps, frozenset(self.deps), fallback))
        fallback.assert_called_once_with(self.deps, frozenset(self.deps))

    def test_cycles_anywhere_cannot_be_certified(self):
        graphs = (
            {1: (2,), 2: (1,), 3: ()},
            {1: (), 2: (1,), 3: (), 4: (5,), 5: (4,)},
            {**{lane: () for lane in range(1, 7)}, 7: (8,), 8: (7,)},
        )
        for deps in graphs:
            for value in (-1, _certificate(*sorted(deps))):
                with self.subTest(deps=deps, value=value):
                    self.order._native_call = Mock(return_value=value)
                    self.reuse._native_call = Mock(return_value=1)
                    with patch.object(self.reuse, "_acyclic", wraps=self.reuse._acyclic) as fallback:
                        self.assertEqual(self.reuse.reusable(deps, {1}, {2}), ())
                    fallback.assert_called_once_with(deps, frozenset(deps))
                    self.reuse._native_call.assert_not_called()

    def test_malformed_graphs_never_reach_native(self):
        graphs = (
            None, [], {}, {1: (), 2: ()},
            {lane: () for lane in range(1, 10)},
            {1: (), 2: (), 4: ()}, {True: (), 2: (), 3: ()},
            {1.0: (), 2: (), 3: ()}, {1: [], 2: (), 3: ()},
            {1: (2, 2), 2: (), 3: ()}, {1: (True,), 2: (), 3: ()},
            {1: (1,), 2: (), 3: ()}, {1: (4,), 2: (), 3: ()},
        )
        self.order._native_call = Mock(side_effect=AssertionError)
        self.reuse._native_call = Mock(side_effect=AssertionError)
        with patch.object(self.reuse, "_acyclic", side_effect=AssertionError) as fallback:
            for deps in graphs:
                with self.subTest(deps=deps):
                    self.assertEqual(self.reuse.reusable(deps, {1}, {2}), ())
        self.order._native_call.assert_not_called()
        self.reuse._native_call.assert_not_called()
        fallback.assert_not_called()

    def test_lane_set_validation_and_predecessor_decisions_stay_unchanged(self):
        self.order._native_call = Mock(return_value=0x321)
        cases = ((set(), {2}), ({1}, set()), ([1], {2}), ({1}, [2]),
                 ({True}, {2}), ({1}, {False}), ({4}, {2}), ({1}, {4}),
                 ({1}, {1}), ({2}, {3}))
        for approved, failed in cases:
            with self.subTest(approved=approved, failed=failed):
                self.assertEqual(self.reuse.reusable(self.deps, approved, failed), ())
        self.assertEqual(self.reuse.reusable(self.deps, {1, 3}, {2}), (1, 3))

    def test_reuse_native_disagreement_still_uses_python(self):
        self.order._native_call = Mock(return_value=0x321)
        for value in (None, -1, 0, 7, True, 1):
            with self.subTest(value=value):
                self.reuse._native_call = Mock(return_value=value)
                self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), (1,))
                self.reuse._native_call.assert_called_once_with("ccc_reuse", 3, 1, 2, 1)
        self.reuse._native_call = Mock(side_effect=RuntimeError("reuse"))
        self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), (1,))

    def test_python_failure_keeps_public_no_raise_contract(self):
        self.order._native_call = Mock(side_effect=RuntimeError("native"))
        with patch.object(self.reuse, "_acyclic", side_effect=RuntimeError("python")) as fallback:
            self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), ())
        fallback.assert_called_once_with(self.deps, frozenset(self.deps))

    def test_inputs_are_not_mutated(self):
        graphs = (self.deps, {1: (), 2: (1,), 3: (4,), 4: (3,)})
        for deps in graphs:
            for value in (0x321, None, -1, RuntimeError("native")):
                with self.subTest(deps=deps, value=value):
                    self.order._native_call = (Mock(side_effect=value)
                                               if isinstance(value, Exception)
                                               else Mock(return_value=value))
                    approved, failed = {1}, {2}
                    before = copy.deepcopy((deps, approved, failed))
                    expected = (1,) if deps == self.deps else ()
                    self.assertEqual(self.reuse.reusable(deps, approved, failed), expected)
                    self.assertEqual((deps, approved, failed), before)

    def test_all_three_lane_graphs_and_certificate_permutations(self):
        edges = [(lane, pred) for lane in range(1, 4)
                 for pred in range(1, 4) if lane != pred]
        for bits in range(1 << len(edges)):
            deps = {lane: tuple(pred for index, (user, pred) in enumerate(edges)
                                if user == lane and bits & (1 << index))
                    for lane in range(1, 4)}
            lanes = frozenset(deps)
            expected = self.reuse._acyclic(deps, lanes)
            for permutation in itertools.permutations(range(1, 4)):
                with self.subTest(bits=bits, permutation=permutation):
                    positions = {lane: index for index, lane in enumerate(permutation)}
                    valid = all(positions[pred] < positions[lane]
                                for lane in deps for pred in deps[lane])
                    self.order._native_call = Mock(return_value=_certificate(*permutation))
                    fallback = Mock(return_value=expected)
                    self.assertEqual(self.order.acyclic(deps, lanes, fallback), expected)
                    self.assertEqual(fallback.call_count, int(not valid))

    def test_certificate_is_checked_against_live_dependencies(self):
        def insert_cycle(*_args):
            self.deps[1] = (2,)
            return 0x321

        self.order._native_call = Mock(side_effect=insert_cycle)
        self.reuse._native_call = Mock(return_value=1)
        with patch.object(self.reuse, "_acyclic", wraps=self.reuse._acyclic) as fallback:
            self.assertEqual(self.reuse.reusable(self.deps, {1}, {2}), ())
        fallback.assert_called_once_with({1: (2,), 2: (1,), 3: ()}, frozenset({1, 2, 3}))
        self.assertIs(fallback.call_args[0][0], self.deps)
        self.reuse._native_call.assert_not_called()

    def test_reuse_callback_cannot_change_validated_lane_sets(self):
        self.order._native_call = Mock(return_value=0x321)
        for value in (1, 4, None, RuntimeError("reuse")):
            with self.subTest(value=value):
                approved, failed = {1}, {2}

                def mutate(*_args):
                    approved.clear()
                    approved.add(3)
                    failed.clear()
                    if isinstance(value, Exception):
                        raise value
                    return value

                self.reuse._native_call = Mock(side_effect=mutate)
                self.assertEqual(self.reuse.reusable(self.deps, approved, failed), (1,))
                self.assertEqual((approved, failed), ({3}, set()))

    def test_python_cycle_check_handles_chains_in_both_directions(self):
        for n in range(3, 9):
            for step, first, last in ((1, n, 1), (-1, 1, n)):
                with self.subTest(n=n, step=step):
                    deps = {lane: () if lane == first else (lane + step,)
                            for lane in range(1, n + 1)}
                    self.assertTrue(self.reuse._acyclic(deps, frozenset(deps)))
                    deps[first] = (last,)
                    self.assertFalse(self.reuse._acyclic(deps, frozenset(deps)))


if __name__ == "__main__":
    unittest.main()
