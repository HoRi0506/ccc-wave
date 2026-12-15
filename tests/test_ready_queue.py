import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))

import threading
import unittest
from ready_queue import run_ready


def wait(event):
    if not event.wait(5):
        raise TimeoutError("worker rendezvous did not complete")


class ReadyQueueTests(unittest.TestCase):
    def test_fork_join_and_isolated_direct_inputs(self):
        deps = {1: (), 2: (1,), 3: (1,), 4: (2, 3)}
        accepted, seen, refs = {}, {}, {}
        siblings = {2: threading.Event(), 3: threading.Event()}
        def worker(lane, inputs):
            seen[lane], refs[lane] = dict(inputs), inputs
            if lane in siblings:
                siblings[lane].set()
                wait(siblings[5 - lane])
            inputs[99] = "local"
            return lane * 10

        cancel = threading.Event()
        self.assertEqual(run_ready(deps, accepted, worker, cancel), [10, 20, 30, 40])
        self.assertEqual(seen, {1: {}, 2: {1: 10}, 3: {1: 10}, 4: {2: 20, 3: 30}})
        self.assertEqual(len({id(value) for value in refs.values()}), 4)
        self.assertEqual(deps, {1: (), 2: (1,), 3: (1,), 4: (2, 3)})
        self.assertEqual(accepted, {})
        self.assertFalse(cancel.is_set())

    def test_successor_released_while_unrelated_root_waits(self):
        deps = {1: (), 2: (), 3: (1,)}
        downstream = threading.Event()
        seen = {}
        def worker(lane, inputs):
            seen[lane] = dict(inputs)
            if lane == 2:
                wait(downstream)
            if lane == 3:
                downstream.set()
            return lane * 10

        cancel = threading.Event()
        self.assertEqual(run_ready(deps, {}, worker, cancel), [10, 20, 30])
        self.assertEqual(seen, {1: {}, 2: {}, 3: {1: 10}})

    def test_preaccepted_predecessors_are_skipped(self):
        deps = {1: (), 2: (1,), 3: (2,)}
        accepted = {1: 10, 2: 20}
        calls = []
        def worker(lane, inputs):
            calls.append((lane, dict(inputs)))
            return 30

        cancel = threading.Event()
        self.assertEqual(run_ready(deps, accepted, worker, cancel), [10, 20, 30])
        self.assertEqual(calls, [(3, {2: 20})])
        self.assertEqual(accepted, {1: 10, 2: 20})

    def test_preset_cancellation_precedes_work_completion_and_stall(self):
        cases = [({1: ()}, {}), ({1: ()}, {1: 10}), ({1: (2,), 2: (1,)}, {})]
        for deps, accepted in cases:
            with self.subTest(deps=deps, accepted=accepted):
                cancel = threading.Event()
                cancel.set()
                calls = []
                with self.assertRaises(RuntimeError):
                    run_ready(deps, accepted, lambda lane, inputs: calls.append(lane), cancel)
                self.assertEqual(calls, [])

    def test_final_completion_cancellation_is_observed(self):
        cancel = threading.Event()
        def worker(lane, inputs):
            cancel.set()
            return lane
        with self.assertRaises(RuntimeError):
            run_ready({1: ()}, {}, worker, cancel)
        self.assertTrue(cancel.is_set())

    def test_failure_cancels_drains_and_leaves_third_root_unstarted(self):
        entered, drained = threading.Event(), threading.Event()
        cancel, error, calls = threading.Event(), ValueError("review failed"), []
        def worker(lane, inputs):
            calls.append(lane)
            if lane == 1:
                wait(entered)
                raise error
            entered.set()
            wait(cancel)
            drained.set()
            return lane
        with self.assertRaises(ValueError) as caught:
            run_ready({1: (), 2: (), 3: ()}, {}, worker, cancel)
        self.assertIs(caught.exception, error)
        self.assertCountEqual(calls, [1, 2])
        self.assertTrue(cancel.is_set())
        self.assertTrue(drained.is_set())

    def test_worker_error_during_cancellation_wins_and_is_preserved(self):
        entered = threading.Event()
        cancel, error = threading.Event(), LookupError("drained worker failed")
        def worker(lane, inputs):
            if lane == 1:
                wait(entered)
                cancel.set()
                return lane
            entered.set()
            wait(cancel)
            raise error
        with self.assertRaises(LookupError) as caught:
            run_ready({1: (), 2: ()}, {}, worker, cancel)
        self.assertIs(caught.exception, error)
        self.assertTrue(cancel.is_set())

    def test_stalled_graph_raises_without_cancelling_or_calling_worker(self):
        cancel, calls = threading.Event(), []
        with self.assertRaises(RuntimeError):
            run_ready({1: (2,), 2: (1,)}, {}, lambda lane, inputs: calls.append(lane), cancel)
        self.assertEqual(calls, [])
        self.assertFalse(cancel.is_set())
