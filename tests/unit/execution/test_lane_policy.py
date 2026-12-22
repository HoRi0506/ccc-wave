"""Lane policies: native calls, agreement checks and Python fallbacks."""

import sys
import types
import unittest
from unittest import mock

import handoff
import lane_order
import lane_policy
import multi_reuse

SHAPES = ((1, 1, 0), (2, 3, 0), (2, 1, 1), (2, 2, 2))
BAD_RESULTS = (None, True, False, 1.0, "1", -1, 0, 1, 2, 3, 255, 1 << 40)
CHAIN_LO = 0x04020100
CHAIN_HI = 0x40201008


def eight_deps():
    return {1: (), 2: (1,), 3: (1, 2), 4: (3,),
            5: (4,), 6: (5,), 7: (1, 6), 8: (7, 2)}


def chain_table():
    ids = list("abcdefgh")
    nodes = [{"id": key, "depends_on": ids[max(i - 1, 0):i]}
             for i, key in enumerate(ids)]
    return {"nodes": nodes, "groups": [[key] for key in ids]}


def native(call):
    """Install a fake native_metrics module for the lazy imports."""
    module = types.ModuleType("native_metrics")
    module.call = call
    return mock.patch.dict(sys.modules, {"native_metrics": module})


def no_native():
    return mock.patch.dict(sys.modules, {"native_metrics": None})


def calls_to(spy, name):
    return [entry.args for entry in spy.call_args_list if entry.args[0] == name]


class ShapeTests(unittest.TestCase):
    def test_native_agreement(self):
        for n, mask, expected in SHAPES:
            with self.subTest(n=n, mask=mask):
                spy = mock.Mock(return_value=expected)
                with native(spy):
                    self.assertEqual(lane_policy.shape(n, mask), expected)
                spy.assert_called_once_with("ccc_lane_shape", n, mask)

    def test_untrusted_results_fall_back(self):
        for n, mask, expected in SHAPES:
            for bad in BAD_RESULTS:
                with self.subTest(n=n, mask=mask, bad=bad):
                    with native(mock.Mock(return_value=bad)):
                        result = lane_policy.shape(n, mask)
                    self.assertIs(type(result), int)
                    self.assertEqual(result, expected)

    def test_missing_and_raising_native(self):
        for n, mask, expected in SHAPES:
            with self.subTest(n=n, mask=mask):
                with no_native():
                    self.assertEqual(lane_policy.shape(n, mask), expected)
                with native(mock.Mock(side_effect=OSError("no library"))):
                    self.assertEqual(lane_policy.shape(n, mask), expected)

    def test_invalid_shapes_raise_before_native(self):
        spy = mock.Mock(return_value=0)
        cases = ((0, 0), (0, 1), (1, 0), (1, 2), (2, 0), (2, 4), (2, -1),
                 (3, 1), (True, 1), (1, True), (2, 1.0), ("1", 1))
        with native(spy):
            for n, mask in cases:
                with self.subTest(n=n, mask=mask):
                    with self.assertRaises(ValueError):
                        lane_policy.shape(n, mask)
        spy.assert_not_called()


class OrderCodeTests(unittest.TestCase):
    def test_orders_and_masks(self):
        cases = (
            (["a"], [["a"]], 1, 0),
            (["a", "b"], [["a", "b"]], 3, 0),
            (["a", "b"], [["b", "a"]], 3, 0),
            (["a", "b"], [["a"], ["b"]], 1, 1),
            (["a", "b"], [["b"], ["a"]], 2, 2),
            (["b", "a"], [["b"], ["a"]], 1, 1),
        )
        for ids, groups, mask, expected in cases:
            with self.subTest(ids=ids, groups=groups):
                nodes = [{"id": key} for key in ids]
                spy = mock.Mock(return_value=expected)
                with native(spy):
                    self.assertEqual(lane_order.order_code(nodes, groups), expected)
                spy.assert_called_once_with("ccc_lane_shape", len(ids), mask)
                with no_native():
                    self.assertEqual(lane_order.order_code(nodes, groups), expected)

    def test_invalid_input_never_reaches_native(self):
        two = [{"id": "a"}, {"id": "b"}]
        cases = (
            ([], [["a"]]),
            ([{"id": "a"}, {"id": "a"}], [["a"]]),
            (two + [{"id": "c"}], [["a", "b", "c"]]),
            (two, []),
            (two, [[]]),
            (two, [["a"]]),
            (two, [["a"], []]),
            (two, [["a"], ["a"]]),
            (two, [["a"], ["x"]]),
            (two, [["a", 2]]),
            (two, (("a", "b"),)),
        )
        spy = mock.Mock(return_value=0)
        with native(spy):
            for nodes, groups in cases:
                with self.subTest(nodes=nodes, groups=groups):
                    with self.assertRaises(ValueError):
                        lane_order.order_code(nodes, groups)
        spy.assert_not_called()


class PredecessorTests(unittest.TestCase):
    def test_eight_lanes_packing(self):
        spy = mock.Mock(return_value=99)
        with native(spy):
            self.assertEqual(lane_policy.predecessors(eight_deps(), 0b11000000), 99)
        spy.assert_called_once_with(
            "ccc_lane_predecessors", 0x04030100, 0x42211008, 0b11000000)

    def test_missing_lanes_are_zero(self):
        spy = mock.Mock(return_value=3)
        with native(spy):
            result = lane_policy.predecessors({1: (), 2: (1,), 3: (2, 1)}, 0b110)
        self.assertEqual(result, 3)
        spy.assert_called_once_with("ccc_lane_predecessors", 0x00030100, 0, 0b110)

    def test_every_selection_matches_set_union(self):
        deps = eight_deps()
        with no_native():
            for selected in range(256):
                union = set()
                for lane in deps:
                    if selected & (1 << (lane - 1)):
                        union.update(deps[lane])
                expected = sum(1 << (lane - 1) for lane in union)
                self.assertEqual(lane_policy.predecessors(deps, selected), expected)
        self.assertEqual(deps, eight_deps())

    def test_untrusted_results_fall_back(self):
        # Lane 2 depends only on lane 1, so the answer 1 also exposes True.
        for bad in BAD_RESULTS:
            with self.subTest(bad=bad):
                with native(mock.Mock(return_value=bad)):
                    result = lane_policy.predecessors(eight_deps(), 0b10)
                self.assertIs(type(result), int)
                self.assertEqual(result, 1)
        with native(mock.Mock(side_effect=RuntimeError("boom"))):
            self.assertEqual(lane_policy.predecessors(eight_deps(), 0b10), 1)


class ReuseTests(unittest.TestCase):
    def run_reuse(self, spy, deps, approved, failed):
        with native(spy), mock.patch.object(multi_reuse, "_native_call", spy):
            return multi_reuse.reusable(deps, approved, failed)

    def test_masks_reach_both_native_helpers(self):
        def call(name, *args):
            return {"ccc_lane_predecessors": 1, "ccc_reuse": 1}.get(name)

        spy = mock.Mock(side_effect=call)
        deps = {1: (), 2: (1,), 3: (2,)}
        self.assertEqual(self.run_reuse(spy, deps, {1}, {2}), (1,))
        self.assertEqual(calls_to(spy, "ccc_lane_predecessors"),
                         [("ccc_lane_predecessors", 0x00020100, 0, 0b11)])
        self.assertEqual(calls_to(spy, "ccc_reuse"), [("ccc_reuse", 3, 1, 2, 1)])

    def test_wrong_native_masks_do_not_change_reuse(self):
        deps = eight_deps()
        for bad in BAD_RESULTS:
            def call(name, *args, bad=bad):
                return bad if name.startswith(("ccc_lane", "ccc_reuse")) else None

            with self.subTest(bad=bad):
                spy = mock.Mock(side_effect=call)
                self.assertEqual(
                    self.run_reuse(spy, deps, {1, 2, 3}, {4}), (1, 2, 3))
                self.assertEqual(self.run_reuse(spy, deps, {1, 2}, {8}), ())

    def test_invalid_input_skips_predecessors(self):
        deps = {1: (), 2: (1,), 3: (2,)}
        cases = (
            (deps, {1}, {1, 2}),
            (deps, set(), {2}),
            (deps, {1}, {4}),
            (deps, {True}, {2}),
            ({1: (3,), 2: (1,), 3: (2,)}, {1}, {2}),
            ({1: (), 2: (1,)}, {1}, {2}),
        )
        for graph, approved, failed in cases:
            with self.subTest(graph=graph, approved=approved, failed=failed):
                spy = mock.Mock(return_value=None)
                self.assertEqual(self.run_reuse(spy, graph, approved, failed), ())
                self.assertEqual(calls_to(spy, "ccc_lane_predecessors"), [])


class StagePackingTests(unittest.TestCase):
    def test_pack_rows(self):
        self.assertEqual(handoff.pack_rows([0]), (0, 0))
        self.assertEqual(
            handoff.pack_rows([0, 1, 2, 4, 8, 16, 32, 64]), (CHAIN_LO, CHAIN_HI))

    def test_valid_plan_uses_one_native_call(self):
        spy = mock.Mock(return_value=0x87654321)
        with native(spy):
            result = handoff.stages(chain_table(), 8)
        self.assertEqual(result, [[lane] for lane in range(1, 9)])
        spy.assert_called_once_with("ccc_stage_plan", 8, CHAIN_LO, CHAIN_HI)

    def test_readiness_fallback_uses_same_packing(self):
        spy = mock.Mock(return_value=None)
        with native(spy):
            result = handoff.stages(chain_table(), 8)
        self.assertEqual(result, [[lane] for lane in range(1, 9)])
        self.assertEqual(len(calls_to(spy, "ccc_stage_plan")), 1)
        ready = calls_to(spy, "ccc_ready")
        self.assertEqual(ready[0], ("ccc_ready", 8, CHAIN_LO, CHAIN_HI, 0, 0))
        self.assertEqual(len(ready), 8)
        self.assertEqual(calls_to(spy, "ccc_lane_shape"), [])


if __name__ == "__main__":
    unittest.main()
