"""Batch lane selection: one native pair call, strict checks and safe fallback."""
import threading
import unittest
from concurrent.futures import FIRST_COMPLETED
from unittest import mock

import ready_queue as rq
from dispatch_batch import DispatchBatch

PAIR = "ccc_dispatch_pair"


def reference_pair(n, lo, hi, done, busy):
    word = lo | hi << 32
    lanes = [i + 1 for i in range(n)
             if not ((done | busy) >> i) & 1 and (word >> (8 * i)) & 0xFF & ~done == 0]
    mask = sum(1 << (lane - 1) for lane in lanes)
    picks = lanes[:2 - bin(busy).count("1")] + [0, 0]
    return mask << 8 | picks[1] << 4 | picks[0]


def fake_native(name, *args):
    """Support only the pair call; other names use their Python decisions."""
    return reference_pair(*args) if name == PAIR else None


class NativeCase(unittest.TestCase):
    def install(self, side_effect):
        native = mock.Mock(side_effect=side_effect)
        patcher = mock.patch.object(rq, "_native_call", native)
        patcher.start()
        self.addCleanup(patcher.stop)
        return native

    def pair_calls(self, native):
        return [call.args[1:] for call in native.call_args_list if call.args[0] == PAIR]


class SelectorTests(NativeCase):
    def batch(self):
        self.fallback = mock.Mock(wraps=rq._next_ready)
        return DispatchBatch(rq._encode, rq._try_native_call,
                             rq._mask_is_consistent, self.fallback)

    def test_two_independent_lanes_use_one_call(self):
        native = self.install(fake_native)
        batch, deps = self.batch(), {1: [], 2: []}
        self.assertEqual(batch.next_lane(deps, {}, set()), 1)
        self.assertEqual(batch.next_lane(deps, {}, {1}), 2)
        native.assert_called_once_with(PAIR, 2, 0, 0, 0, 0)
        self.fallback.assert_not_called()

    def test_partial_busy_fills_only_the_free_slot(self):
        native = self.install(fake_native)
        batch, deps = self.batch(), {1: [], 2: [], 3: []}
        self.assertEqual(reference_pair(3, 0, 0, 0, 1), 6 << 8 | 2)
        self.assertEqual(batch.next_lane(deps, {}, {1}), 2)
        self.assertEqual(self.pair_calls(native), [(3, 0, 0, 0, 1)])
        self.fallback.assert_not_called()

    def test_full_slots_skip_the_pair_call(self):
        native = self.install(fake_native)
        self.assertEqual(self.batch().next_lane({1: [], 2: [], 3: []}, {}, {1, 2}), 3)
        self.assertEqual(self.pair_calls(native), [])
        self.fallback.assert_called_once()

    def test_predecessors_are_respected(self):
        cases = [({1: [], 2: [1], 3: []}, {}, 1, 3),
                 ({1: [], 2: [1], 3: [1]}, {1: "a"}, 2, 3),
                 ({1: [], 2: [1]}, {}, 1, None)]
        for deps, results, first, second in cases:
            with self.subTest(deps=deps, results=results):
                native = self.install(fake_native)
                batch = self.batch()
                self.assertEqual(batch.next_lane(deps, results, set()), first)
                self.assertEqual(batch.next_lane(deps, results, {first}), second)
                self.assertEqual(native.call_count, 1)
                self.fallback.assert_not_called()

    def test_nothing_ready_is_a_valid_reply(self):
        native = self.install(fake_native)
        self.assertIsNone(self.batch().next_lane({1: []}, {1: "a"}, set()))
        self.assertEqual(native.call_count, 1)
        self.fallback.assert_not_called()

    def test_eight_lanes_use_the_high_word(self):
        native = self.install(fake_native)
        deps = {lane: [] for lane in range(1, 8)}
        deps[8] = [7]
        results = {lane: lane for lane in range(1, 8)}
        self.assertEqual(self.batch().next_lane(deps, results, set()), 8)
        self.assertEqual(self.pair_calls(native), [(8, 0, 1 << 30, 127, 0)])
        self.fallback.assert_not_called()

    def test_invalid_replies_fall_back(self):
        good = 7 << 8 | 2 << 4 | 1
        bad = [None, True, -1, "x", float(good), 0,
               3 << 8 | 2 << 4 | 1,  # incomplete mask
               15 << 8 | 2 << 4 | 1,  # lane outside the graph
               7 << 8 | 1 << 4 | 2,  # wrong order
               7 << 8 | 3 << 4 | 1,  # skipped lane
               7 << 8 | 1]  # too few picks
        deps = {1: [], 2: [], 3: []}
        for reply in bad:
            with self.subTest(reply=reply):
                native = self.install(lambda name, *_: reply if name == PAIR else None)
                batch = self.batch()
                self.assertEqual(batch.next_lane(deps, {}, set()), 1)
                self.assertEqual(batch.next_lane(deps, {}, {1}), 2)
                self.assertEqual(len(self.pair_calls(native)), 1)
                self.assertEqual(self.fallback.call_count, 2)

    def test_extra_pick_for_one_slot_falls_back(self):
        self.install(lambda name, *_: 6 << 8 | 3 << 4 | 2 if name == PAIR else None)
        self.assertEqual(self.batch().next_lane({1: [], 2: [], 3: []}, {}, {1}), 2)
        self.fallback.assert_called_once()

    def test_changed_state_discards_the_second_pick(self):
        base = {1: [], 2: [], 3: []}
        cases = [({1: [], 2: [3], 3: []}, {}, {1}, 3),
                 (base, {2: "done"}, {1}, 3),
                 (base, {}, {2}, 1),
                 (base, {}, set(), 1),
                 ({1: [], 2: {3}, 3: []}, {}, {1}, 3)]
        for deps, results, busy, expected in cases:
            with self.subTest(deps=deps, results=results, busy=busy):
                native = self.install(fake_native)
                batch = self.batch()
                self.assertEqual(batch.next_lane(base, {}, set()), 1)
                self.assertEqual(batch.next_lane(deps, results, busy), expected)
                self.assertEqual(len(self.pair_calls(native)), 1)
                self.fallback.assert_called_once()

    def test_in_place_dependency_change_is_detected(self):
        self.install(fake_native)
        batch, deps = self.batch(), {1: [], 2: [], 3: []}
        self.assertEqual(batch.next_lane(deps, {}, set()), 1)
        deps[2].append(3)
        self.assertEqual(batch.next_lane(deps, {}, {1}), 3)
        self.fallback.assert_called_once()

    def test_unencodable_graph_skips_the_pair_call(self):
        for deps, first in (({"a": []}, "a"), ({i: [] for i in range(1, 10)}, 1)):
            with self.subTest(first=first):
                native = self.install(fake_native)
                self.assertEqual(self.batch().next_lane(deps, {}, set()), first)
                native.assert_not_called()
                self.fallback.assert_called_once()

    def test_missing_library_skips_encoding(self):
        encode, fallback = mock.Mock(), mock.Mock(return_value=1)
        batch = DispatchBatch(encode, None, rq._mask_is_consistent, fallback)
        self.assertEqual(batch.next_lane({1: []}, {}, set()), 1)
        encode.assert_not_called()
        fallback.assert_called_once_with({1: []}, {}, set())

    def test_lying_equality_and_foreign_plan_are_not_trusted(self):
        self.install(fake_native)
        lying = type("Lying", (tuple,), {"__eq__": lambda *_: True, "__ne__": lambda *_: False})
        for wrap in (lying, lambda e: (e[0], lying(e[1])) + e[2:]):
            batch, deps = self.batch(), {1: [], 2: [], 3: []}
            batch._encode = lambda *state, wrap=wrap: wrap(rq._encode(*state))
            batch._native = mock.Mock(side_effect=fake_native)  # Also exposes a bogus plan.
            self.assertEqual(batch.next_lane(deps, {}, set()), 1)
            deps[2].append(3)
            self.assertEqual(batch.next_lane(deps, {}, {1}), 3)
            self.assertEqual(batch._native.mock_calls, [mock.call(PAIR, 3, 0, 0, 0, 0)])


class RunReadyTests(NativeCase):
    def test_one_pair_call_covers_both_submissions(self):
        native = self.install(fake_native)
        started, counted = threading.Barrier(2), threading.Barrier(2)
        counts = []

        def worker(lane, inputs):
            started.wait(5)
            counts.append(len(self.pair_calls(native)))
            counted.wait(5)
            return lane

        with mock.patch.object(rq, "_next_ready", wraps=rq._next_ready) as fallback:
            self.assertEqual(rq.run_ready({1: [], 2: []}, {}, worker, threading.Event()), [1, 2])
        self.assertEqual(counts, [1, 1])
        fallback.assert_not_called()

    def test_old_or_missing_library_completes_the_graph(self):
        deps = {1: [], 2: [1], 3: [1], 4: [2, 3]}

        def worker(lane, inputs):
            return lane + sum(inputs.values())

        self.install(AttributeError("missing symbol"))
        self.assertEqual(rq.run_ready(deps, {}, worker, threading.Event()), [1, 3, 4, 11])
        with mock.patch.object(rq, "_native_call", None):
            self.assertEqual(rq.run_ready(deps, {}, worker, threading.Event()), [1, 3, 4, 11])

    def test_gate_is_checked_before_the_reserved_lane(self):
        self.install(fake_native)
        seen = []
        with mock.patch.object(rq, "gate", side_effect=[rq.Gate.OPEN, rq.Gate.STOP]) as gate:
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                rq.run_ready({1: [], 2: []}, {}, lambda lane, _: seen.append(lane),
                             threading.Event())
        self.assertEqual(gate.call_count, 2)
        self.assertEqual(seen, [1])

    def test_signal_wakeup_plans_a_new_batch(self):
        native = self.install(fake_native)
        wakeups = []

        class Signal:
            def submit(self, pool, worker, lane, inputs):
                return pool.submit(worker, lane, inputs)

            def wait_for(self, wait, running, blocked):
                wakeups.append(blocked)
                if len(wakeups) == 1:
                    return None
                return wait(list(running), return_when=FIRST_COMPLETED)[0]

        states = iter([rq.Gate.OPEN, rq.Gate.BLOCKED])
        with mock.patch.object(rq, "ReviewSignal", Signal), \
                mock.patch.object(rq, "gate", lambda *_: next(states, rq.Gate.OPEN)):
            result = rq.run_ready({1: [], 2: []}, {}, lambda lane, _: lane, threading.Event())
        self.assertEqual(result, [1, 2])
        self.assertIs(wakeups[0], True)
        self.assertEqual([args[-1] for args in self.pair_calls(native)[:2]], [0, 1])

    def test_failure_drains_the_other_lane_without_new_work(self):
        self.install(fake_native)
        cancel, both, drained = threading.Event(), threading.Barrier(2), []

        def worker(lane, inputs):
            if lane == 3:
                self.fail("lane 3 must not start")
            both.wait(5)
            if lane == 1:
                raise ValueError("boom")
            drained.append(cancel.wait(5))
            return lane

        with self.assertRaisesRegex(ValueError, "boom"):
            rq.run_ready({1: [], 2: [], 3: []}, {}, worker, cancel)
        self.assertEqual(drained, [True])


if __name__ == "__main__":
    unittest.main()
