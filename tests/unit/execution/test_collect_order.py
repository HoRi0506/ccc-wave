"""Completion batches keep ascending lane order with or without the native kernel."""
import threading
import unittest
from concurrent.futures import Future, wait
from unittest import mock

import ready_queue

ORDER = "ccc_collect_order"


class IntSubclass(int):
    pass


class DictSubclass(dict):
    pass


def pack(mask):
    packed = shift = 0
    for bit in range(8):
        if mask >> bit & 1:
            packed |= (bit + 1) << shift
            shift += 4
    return packed


def kernel(order=pack):
    """Fake native call: only the order export exists, others are unavailable."""
    def call(name, *args):
        return order(*args) if name == ORDER else None
    return mock.Mock(side_effect=call)


def broken(mask):
    raise OSError("native failure")


def order_calls(native):
    return [c.args[1:] for c in native.call_args_list if c.args[0] == ORDER]


def settled(value=None, error=None):
    future = Future()
    if error is None:
        future.set_result(value)
    else:
        future.set_exception(error)
    return future


def batch(lanes):
    """Real completed futures, inserted in descending position order."""
    return {settled("r%s" % lane): lane for lane in reversed(list(lanes))}


class CollectOrderTest(unittest.TestCase):
    def collect(self, native, running, done=None, error=None):
        """Return (results, error, number of Python sorts)."""
        results = {}
        done = wait(list(running)).done if done is None else done
        with mock.patch.object(ready_queue, "_native_call", native), \
                mock.patch.object(ready_queue, "sorted", create=True,
                                  side_effect=sorted) as python_sort:
            error = ready_queue._collect(done, running, results, error)
        self.assertEqual(running, {})
        return results, error, python_sort.call_count

    def test_every_native_mask_is_used_in_lane_order(self):
        for mask in range(1, 256):
            lanes = [lane for lane in range(1, 9) if mask >> (lane - 1) & 1]
            if len(lanes) < 2:
                continue
            with self.subTest(mask=mask):
                native = kernel()
                results, error, sorts = self.collect(native, batch(lanes))
                self.assertEqual(list(results.items()),
                                 [(lane, "r%s" % lane) for lane in lanes])
                self.assertIsNone(error)
                self.assertEqual(sorts, 0)
                self.assertEqual(order_calls(native), [(mask,)])

    def test_corrupt_native_order_falls_back(self):
        corrupt = (
            None, True, -1, 0, float(0x752), "1874", IntSubclass(0x752),
            0x52, 0x72, 0x75, 0x572, 0x257, 0x552, 0x753, 0x852, 0x702,
            0x7520, 0x1752, 0x8752, 0x752 | 1 << 32, 0x752 | 1 << 63,
        )
        for value in corrupt:
            with self.subTest(value=value):
                native = kernel(lambda mask: value)
                results, _, sorts = self.collect(native, batch([2, 5, 7]))
                self.assertEqual((list(results), sorts), ([2, 5, 7], 1))
                self.assertEqual(order_calls(native), [(0b1010010,)])

    def test_only_exact_ascending_pair_order_is_used(self):
        pair = [settled(), settled()]  # Swapped lanes cover both unpack orders.
        for lanes in ((1, 2), (2, 1), (1, 8), (8, 1), (7, 8), (8, 7)):
            low, high = sorted(lanes)
            good = high << 4 | low
            with mock.patch.object(ready_queue, "_native_call", kernel(lambda mask: good)):
                order = ready_queue._native_order(set(pair), dict(zip(pair, lanes)))
            self.assertIs(type(order), list)
            self.assertEqual(order, pair if lanes[0] == low else pair[::-1])
            corrupt = (None, True, -1, 0, float(good), str(good), IntSubclass(good),
                       low << 4 | high, low, high << 4, low << 4 | low,
                       high << 4 | high, -good, good | 1 << 8, good | 1 << 63)
            for value in (good,) + corrupt:
                with self.subTest(lanes=lanes, value=value):
                    native = kernel(lambda mask: value)
                    results, _, sorts = self.collect(native, dict(zip(pair, lanes)))
                    self.assertEqual((list(results), sorts), ([low, high], int(value is not good)))
                    self.assertEqual(order_calls(native), [(1 << low - 1 | 1 << high - 1,)])

    def test_missing_or_raising_native_pair_falls_back(self):
        for native in (None, kernel(broken)):
            results, _, sorts = self.collect(native, batch([1, 8]))
            self.assertEqual((list(results), sorts), ([1, 8], 1))
        self.assertEqual(order_calls(native), [(0b10000001,)])

    def test_missing_or_raising_native_falls_back(self):
        for native in (None, kernel(broken)):
            with self.subTest(native=native):
                results, _, sorts = self.collect(native, batch([1, 4, 8]))
                self.assertEqual((list(results), sorts), ([1, 4, 8], 1))

    def test_unusual_lanes_and_sizes_never_reach_native(self):
        for lanes in ([], [3], [0, 1], [8, 9], [-1, 2], [True, 2], [1.0, 2],
                      ["a", "b"], [4, 4], list(range(1, 10))):
            with self.subTest(lanes=lanes):
                native = kernel()
                results, _, sorts = self.collect(native, batch(lanes))
                self.assertEqual((list(results), sorts), (list(dict.fromkeys(lanes)), 1))
                self.assertEqual(order_calls(native), [])

    def test_unusual_containers_never_reach_native(self):
        for convert in (list, tuple, frozenset, lambda fs: (f for f in fs)):
            native = kernel()
            running = batch([2, 6])
            results, _, sorts = self.collect(
                native, running, done=convert(list(running)))
            self.assertEqual((list(results), sorts), ([2, 6], 1))
            self.assertEqual(order_calls(native), [])
        native = kernel()
        results, _, _ = self.collect(native, DictSubclass(batch([2, 6])))
        self.assertEqual(list(results), [2, 6])
        self.assertEqual(order_calls(native), [])

    def test_unknown_future_still_raises_before_any_pop(self):
        native = kernel()
        running = batch([1, 2])
        done = set(running) | {settled()}
        with mock.patch.object(ready_queue, "_native_call", native):
            with self.assertRaises(KeyError):
                ready_queue._collect(done, running, {}, None)
        self.assertEqual(len(running), 2)
        self.assertEqual(order_calls(native), [])

    def test_lowest_failed_lane_wins_and_successes_survive(self):
        for native in (kernel(), None, kernel(broken), kernel(lambda mask: 0)):
            for prior in (None, ValueError("prior")):
                with self.subTest(native=native, prior=prior):
                    low, high = ValueError("low"), KeyError("high")
                    running = {settled("seven"): 7, settled(error=high): 5,
                               settled(error=low): 3, settled("two"): 2}
                    results, error, _ = self.collect(
                        native, running, error=prior)
                    self.assertIs(error, low if prior is None else prior)
                    self.assertEqual(results, {2: "two", 7: "seven"})

    def test_pop_then_exception_then_result_per_lane(self):
        running, events = {}, []

        class Recording(Future):
            def exception(self, timeout=None):
                events.append(("exception", self.lane, self in running))
                return super().exception(timeout)

            def result(self, timeout=None):
                events.append(("result", self.lane, self in running))
                return super().result(timeout)

        for lane in (3, 2, 1):
            future = Recording()
            future.lane = lane
            if lane == 2:
                future.set_exception(ValueError("two"))
            else:
                future.set_result(lane)
            running[future] = lane
        self.collect(kernel(), running)
        self.assertEqual(events, [
            ("exception", 1, False), ("result", 1, False),
            ("exception", 2, False),
            ("exception", 3, False), ("result", 3, False),
        ])


class RunReadyOrderTest(unittest.TestCase):
    def run_pair(self, native, failures, cancelling):
        """Run two overlapping lanes and deliver both in one real wait batch."""
        cancel, barrier = threading.Event(), threading.Barrier(2)

        def worker(lane, inputs):
            barrier.wait(timeout=30)
            if cancelling:
                cancel.set()
            if lane in failures:
                raise failures[lane]
            return lane * 10

        with mock.patch.object(ready_queue, "_native_call", native), \
                mock.patch.object(ready_queue, "wait",
                                  side_effect=lambda fs, return_when: wait(fs)):
            try:
                return ready_queue.run_ready({1: (), 2: ()}, {}, worker, cancel)
            finally:
                self.assertEqual(cancel.is_set(), bool(cancelling or failures))

    def test_success_uses_native_order(self):
        native = kernel()
        self.assertEqual(self.run_pair(native, {}, False), [10, 20])
        self.assertEqual(order_calls(native), [(3,)])

    def test_worker_failure_precedes_simultaneous_cancellation(self):
        for native in (kernel(), None, kernel(broken)):
            for lanes in ((1, 2), (1,), (2,)):
                with self.subTest(native=native, lanes=lanes):
                    failures = {lane: ValueError(lane) for lane in lanes}
                    with self.assertRaises(ValueError) as caught:
                        self.run_pair(native, failures, True)
                    self.assertIs(caught.exception, failures[lanes[0]])

    def test_cancellation_without_failure_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "^cancelled$"):
            self.run_pair(kernel(), {}, True)

    def test_preset_cancellation_starts_nothing(self):
        cancel, worker, native = threading.Event(), mock.Mock(), kernel()
        cancel.set()
        with mock.patch.object(ready_queue, "_native_call", native):
            with self.assertRaisesRegex(RuntimeError, "already requested"):
                ready_queue.run_ready({1: (), 2: ()}, {}, worker, cancel)
        worker.assert_not_called()
        native.assert_not_called()


if __name__ == "__main__":
    unittest.main()
