"""Packed ready selection must preserve the host scheduler's decisions."""
from concurrent.futures import Future
import random
import runpy
import sys
from threading import Barrier, Event, Lock
import unittest
from unittest.mock import Mock, patch

import ready_queue as queue


def host_pick(deps, done, busy):
    return next((lane for lane in sorted(deps)
                 if lane not in done and lane not in busy
                 and all(parent in done for parent in deps[lane])), None)


def native_pick(name, *args):
    if name != 'ccc_ready_pick':
        return None
    n, lo, hi, done, busy = args
    rows, mask = lo | (hi << 32), 0
    for i in range(n):
        predecessors = (rows >> (8 * i)) & 255
        if not ((done | busy) >> i) & 1 and predecessors & ~done == 0:
            mask |= 1 << i
    return (mask << 4) | (mask & -mask).bit_length()


class Integer(int):
    pass


class ReadyPickTest(unittest.TestCase):
    def test_every_valid_ready_mask_and_lowest_lane(self):
        for n in range(1, 9):
            deps = {i: () for i in range(n, 0, -1)}
            for mask in range(1 << n):
                done = {i: None for i in deps if not mask & (1 << (i - 1))}
                lane = (mask & -mask).bit_length()
                with self.subTest(n=n, mask=mask), patch.object(
                        queue, '_native_call', return_value=(mask << 4) | lane) as call:
                    self.assertEqual(queue._native_next_ready(deps, done, set()), lane or None)
                    call.assert_called_once_with('ccc_ready_pick', n, 0, 0,
                                                 ((1 << n) - 1) ^ mask, 0)

    def test_both_dependency_words_and_busy_lanes(self):
        deps = {i: () for i in range(1, 9)}
        deps[1], deps[5] = (8,), (1,)
        with patch.object(queue, '_native_call', side_effect=native_pick) as call:
            self.assertEqual(queue._native_next_ready(deps, {8: None}, {5}), 1)
            call.assert_called_once_with('ccc_ready_pick', 8, 128, 1, 128, 16)

    def test_malformed_partial_extra_and_wrong_lane_answers_fall_back(self):
        faults = (None, True, False, 49.0, '49', Integer(49), -1, -16,
                  0, 1, 17, 34, 48, 50, 51, 57, 63, 64, 65, 67, 4095, 1 << 100)
        for answer in faults:
            with self.subTest(answer=answer), patch.object(
                    queue, '_native_call', return_value=answer) as call:
                deps = {2: (), 1: ()}
                self.assertIs(queue._native_next_ready(deps, {}, set()), queue._FALLBACK)
                call.assert_called_once_with('ccc_ready_pick', 2, 0, 0, 0, 0)
                call.reset_mock()
                self.assertEqual(queue._next_ready(deps, {}, set()), 1)
                call.assert_called_once_with('ccc_ready_pick', 2, 0, 0, 0, 0)

    def test_no_ready_lane_requires_zero_mask_and_zero_lane(self):
        deps = {1: (2,), 2: (1,)}
        for answer in (0, 1, 17, 49):
            with self.subTest(answer=answer), patch.object(
                    queue, '_native_call', return_value=answer):
                result = queue._native_next_ready(deps, {}, set())
                self.assertIs(result, None if answer == 0 else queue._FALLBACK)
                self.assertIsNone(queue._next_ready(deps, {}, set()))

    def test_exceptions_and_old_library_use_sorted_host_path(self):
        for error in (AttributeError('missing export'), RuntimeError('unavailable'),
                      OSError('load failed'), TypeError('bad ABI')):
            with self.subTest(error=error), patch.object(
                    queue, '_native_call', side_effect=error) as call:
                self.assertIs(queue._native_next_ready({1: ()}, {}, set()), queue._FALLBACK)
                self.assertEqual(queue._next_ready({1: ()}, {}, set()), 1)
                self.assertEqual(call.call_count, 2)
        def old_library(name, *args):
            return 3 if name == 'ccc_ready' else None
        with patch.object(queue, '_native_call', side_effect=old_library) as call:
            self.assertEqual(queue._next_ready({2: (), 1: ()}, {}, set()), 1)
            call.assert_called_once_with('ccc_ready_pick', 2, 0, 0, 0, 0)
        with patch.object(queue, '_native_call', None):
            self.assertIs(queue._native_next_ready({1: ()}, {}, set()), queue._FALLBACK)
            self.assertEqual(queue._next_ready({1: ()}, {}, set()), 1)
        with patch.dict(sys.modules, {'native_metrics': None}):
            loaded = runpy.run_path(queue.__file__)
        self.assertIsNone(loaded['_native_call'])
        self.assertEqual(loaded['_next_ready']({1: ()}, {}, set()), 1)

    def test_unsupported_state_never_reaches_native(self):
        states = (({}, {}, set()), ({2: ()}, {}, set()), ({True: ()}, {}, set()),
                  ({1: (2,)}, {}, set()), ({1: None}, {}, set()),
                  ({i: () for i in range(1, 10)}, {}, set()),
                  ({1: ()}, {True: None}, set()), ({1: ()}, {}, {2}),
                  ({1: ()}, [], set()), ({1: ()}, {}, []))
        with patch.object(queue, '_native_call') as call:
            for state in states:
                with self.subTest(state=state):
                    self.assertIs(queue._native_next_ready(*state), queue._FALLBACK)
            with self.assertRaises(TypeError):
                queue._next_ready({1: None}, {}, set())
            call.assert_not_called()

    def test_dependencies_completion_and_busy_state_are_recomputed(self):
        deps, done, busy = {1: (), 2: (1,), 3: (2,)}, {}, set()
        with patch.object(queue, '_native_call', side_effect=native_pick) as call:
            self.assertEqual(queue._next_ready(deps, done, busy), 1)
            done[1] = 'one'
            self.assertEqual(queue._next_ready(deps, done, busy), 2)
            deps[2] = (3,)
            self.assertIsNone(queue._next_ready(deps, done, busy))
            deps[3] = ()
            self.assertEqual(queue._next_ready(deps, done, busy), 3)
            busy.add(3)
            self.assertIsNone(queue._next_ready(deps, done, busy))
            busy.clear()
            done[3] = 'three'
            self.assertEqual(queue._next_ready(deps, done, busy), 2)
            done[2] = 'two'
            self.assertIsNone(queue._next_ready(deps, done, busy))
            self.assertEqual(call.call_count, 7)
            self.assertTrue(all(c.args[0] == 'ccc_ready_pick' for c in call.call_args_list))

    def test_host_dag_and_cyclic_graph_comparison(self):
        rng = random.Random(566)
        with patch.object(queue, '_native_call', side_effect=native_pick):
            for n in range(1, 9):
                for repeat in range(80):
                    ids = list(range(1, n + 1))
                    rng.shuffle(ids)
                    deps = {lane: tuple(p for p in ids if p != lane
                                        and (repeat % 2 or p < lane)
                                        and rng.randrange(3) == 0) for lane in ids}
                    done = {lane: None for lane in ids if rng.randrange(3) == 0}
                    busy = {lane for lane in ids if rng.randrange(4) == 0}
                    with self.subTest(n=n, repeat=repeat):
                        expected = host_pick(deps, done, busy)
                        self.assertEqual(queue._native_next_ready(deps, done, busy), expected)
                        self.assertEqual(queue._next_ready(deps, done, busy), expected)

    def test_run_ready_dependency_inputs_and_two_worker_limit(self):
        deps = {1: (), 2: (), 3: (1, 2), 4: (3,)}
        gate, lock, calls = Barrier(2, timeout=5), Lock(), []
        active, maximum = 0, 0
        def worker(lane, inputs):
            nonlocal active, maximum
            self.assertEqual(inputs, {p: p * 10 for p in deps[lane]})
            with lock:
                calls.append(lane)
                active += 1
                maximum = max(maximum, active)
            try:
                if lane in (1, 2):
                    gate.wait()
                return lane * 10
            finally:
                with lock:
                    active -= 1
        with patch.object(queue, '_native_call', side_effect=native_pick) as call:
            self.assertEqual(queue.run_ready(deps, {}, worker, Event()), [10, 20, 30, 40])
        self.assertEqual(maximum, 2)
        self.assertEqual(set(calls[:2]), {1, 2})
        self.assertEqual(calls[2:], [3, 4])
        picks = [c for c in call.call_args_list if c.args[0] == 'ccc_ready_pick']
        self.assertTrue(any(c.args[4] for c in picks))
        self.assertFalse(any(c.args[0] == 'ccc_ready' for c in call.call_args_list))

    def test_run_ready_accepted_empty_stall_and_cancellation(self):
        with patch.object(queue, '_native_call', side_effect=native_pick):
            worker = Mock(side_effect=lambda lane, inputs: lane)
            self.assertEqual(queue.run_ready({}, {}, worker, Event()), [])
            self.assertEqual(queue.run_ready({1: (), 2: (1,)}, {1: 1}, worker, Event()), [1, 2])
            worker.assert_called_once_with(2, {1: 1})
            with self.assertRaisesRegex(RuntimeError, 'stalled graph'):
                queue.run_ready({1: (2,), 2: (1,)}, {}, worker, Event())
            cancel = Event()
            cancel.set()
            with self.assertRaisesRegex(RuntimeError, 'already requested'):
                queue.run_ready({1: ()}, {}, worker, cancel)
            worker.assert_called_once()
            cancel.clear()
            calls = []
            def cancelling(lane, inputs):
                calls.append(lane)
                cancel.set()
                return lane
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                queue.run_ready({1: (), 2: ()}, {}, cancelling, cancel, capacity=lambda: 1)
            self.assertEqual(calls, [1])

    def test_run_ready_failure_drains_workers_and_does_not_unblock_dependents(self):
        gate, cancel, finished = Barrier(2, timeout=5), Event(), Event()
        failure = ValueError('worker')
        calls = []
        def worker(lane, inputs):
            calls.append(lane)
            gate.wait()
            if lane == 1:
                raise failure
            finished.set()
            return lane
        with patch.object(queue, '_native_call', side_effect=native_pick):
            with self.assertRaises(ValueError) as caught:
                queue.run_ready({1: (), 2: (), 3: (1, 2)}, {}, worker, cancel)
        self.assertIs(caught.exception, failure)
        self.assertTrue(cancel.is_set())
        self.assertTrue(finished.is_set())
        self.assertCountEqual(calls, [1, 2])

    def test_collection_still_observes_lowest_lane_error_first(self):
        running, results = {}, {}
        errors = {lane: ValueError(str(lane)) for lane in (1, 2)}
        for lane in (2, 1):
            future = Future()
            future.set_exception(errors[lane])
            running[future] = lane
        with patch.object(queue, '_native_call', side_effect=native_pick):
            error = queue._collect(set(running), running, results, None)
        self.assertIs(error, errors[1])
        self.assertEqual(running, {})
        self.assertEqual(results, {})
