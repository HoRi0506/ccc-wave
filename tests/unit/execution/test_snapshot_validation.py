"""Snapshot validation accepts only plain inputs and otherwise falls back."""
import unittest
from concurrent.futures import Future
from threading import Condition, Event
from unittest import mock

from settle_batch import _snapshot, settle_batch


def finished(value=None, exc=None):
    future = Future()
    if exc is None:
        future.set_result(value)
    else:
        future.set_exception(exc)
    return future


class ForeignKey:
    def __init__(self, target):
        self.value = hash(target)
        self.armed = False
        self.calls = 0

    def __hash__(self):
        return self.value

    def __eq__(self, other):
        if self.armed:
            self.calls += 1
            raise RuntimeError("foreign equality")
        return self is other


class TrapLane(int):
    armed = False
    calls = 0

    def _trap(self, *_):
        if self.armed:
            self.calls += 1
            raise RuntimeError("lane operation")
        return NotImplemented

    __eq__ = __lt__ = __le__ = __gt__ = __ge__ = _trap

    def __hash__(self):
        if self.armed:
            self._trap()
        return int.__hash__(self)


class FutureChild(Future):
    pass


class ConditionChild(Condition):
    pass


class DictChild(dict):
    pass


class SnapshotTests(unittest.TestCase):
    def test_foreign_key_is_rejected_before_membership(self):
        future = finished()
        foreign = ForeignKey(future)
        running = {foreign: 1}
        running[future] = 2
        foreign.armed = True
        self.assertIsNone(_snapshot({future}, running, {}))
        self.assertEqual(foreign.calls, 0)
        # Prove that a premature membership test would have hit the trap.
        with self.assertRaises(RuntimeError):
            future in running
        self.assertEqual(foreign.calls, 1)

    def test_nonplain_lanes_are_never_hashed_or_compared(self):
        for in_results in (False, True):
            with self.subTest(in_results=in_results):
                future, lane = finished(), TrapLane(3)
                running = {future: 1 if in_results else lane}
                results = {lane: None} if in_results else {}
                lane.armed = True
                self.assertIsNone(_snapshot({future}, running, results))
                self.assertEqual(lane.calls, 0)

    def test_one_and_two_items_with_failure(self):
        failure = ValueError("failed")
        low, high = finished(exc=failure), finished("ok")
        self.assertEqual(_snapshot({high}, {high: 8}, {}), [(8, high, None)])
        for running in ({low: 1, high: 8}, {high: 8, low: 1}):
            self.assertEqual(_snapshot({low, high}, running, {}),
                             [(1, low, failure), (8, high, None)])

    def test_many_running_sort_by_lane_for_either_assignment(self):
        first, second = finished(), finished()
        for lanes in ((2, 7), (7, 2)):
            running = {Future(): lane for lane in (8, 1, 3, 4, 5)}
            running.update(zip((first, second), lanes))
            batch = _snapshot({first, second}, running, {6: None})
            self.assertEqual([item[0] for item in batch], [2, 7])
            for lane, future, _ in batch:
                self.assertEqual(running[future], lane)
        full = {Future(): lane for lane in range(1, 8)}
        full[first] = 8
        self.assertEqual(_snapshot({first}, full, {}), [(8, first, None)])

    def test_invalid_containers_and_members(self):
        future, child = finished(), FutureChild()
        child.set_result(None)
        three = {finished(): lane for lane in (1, 2, 3)}
        cases = (
            (set(), {future: 1}, {}), (set(three), three, {}),
            (frozenset({future}), {future: 1}, {}), ([future], {future: 1}, {}),
            ({future}, DictChild({future: 1}), {}),
            ({future}, {future: 1}, DictChild()),
            ({future}, {}, {}), ({future}, {finished(): 1}, {}),
            ({child}, {child: 1}, {}), ({child}, {future: 1}, {}),
            ({future}, {future: 1, child: 2}, {}),
        )
        for index, case in enumerate(cases):
            with self.subTest(index=index):
                self.assertIsNone(_snapshot(*case))

    def test_invalid_lanes_and_collisions(self):
        future = finished()
        for lane in (True, 0, -1, 9, 1.0, "1", None):
            with self.subTest(lane=lane):
                self.assertIsNone(_snapshot({future}, {future: lane}, {}))
                self.assertIsNone(_snapshot({future}, {future: 2}, {lane: None}))
        self.assertIsNone(_snapshot({future}, {future: 1, Future(): 1}, {}))
        self.assertIsNone(_snapshot({future}, {future: 1}, {1: None}))

    def test_unfinished_cancelled_and_custom_condition(self):
        cancelled, custom = Future(), finished()
        cancelled.cancel()
        custom._condition = ConditionChild()
        missing = finished()
        del missing._condition
        for future in (Future(), cancelled, custom, missing):
            self.assertIsNone(_snapshot({future}, {future: 1}, {}))

    def test_method_overrides_are_not_called(self):
        for name in ("done", "cancelled", "exception", "result"):
            with self.subTest(name=name):
                future, override = finished(), mock.Mock()
                setattr(future, name, override)
                self.assertIsNone(_snapshot({future}, {future: 1}, {}))
                override.assert_not_called()
                plain = finished()
                with mock.patch.object(Future, name) as patched:
                    self.assertIsNone(_snapshot({plain}, {plain: 1}, {}))
                    patched.assert_not_called()


class SettlementTests(unittest.TestCase):
    def test_native_success_inserts_results_in_lane_order(self):
        low, high = finished("low"), finished("high")
        running, results = {high: 5, low: 2}, {}
        packed = (2 | 5 << 4) | (0b10010 << 8) | (1 << 22)
        native, collect, action = mock.Mock(return_value=packed), mock.Mock(), mock.Mock()
        outcome = settle_batch({low, high}, running, results, None, Event(),
                               collect, native, action)
        self.assertEqual(outcome, (None, 0))
        self.assertEqual(list(results.items()), [(2, "low"), (5, "high")])
        self.assertEqual(running, {})
        native.assert_called_once_with("ccc_settle", 0b10010, 0, 0)
        collect.assert_not_called()
        action.assert_not_called()

    def test_fallbacks_reach_collect_with_untouched_state(self):
        natives = (None, mock.Mock(side_effect=OSError("native")),
                   mock.Mock(return_value=None), mock.Mock(return_value=0))
        for native in natives:
            with self.subTest(native=native):
                self.check_fallback(finished(), 1, native)
        for future, lane in ((finished(), 9), (Future(), 1)):
            native = mock.Mock()
            self.check_fallback(future, lane, native)
            native.assert_not_called()

    def check_fallback(self, future, lane, native):
        done, running, results = {future}, {future: lane}, {}
        collect, action = mock.Mock(return_value=None), mock.Mock(return_value=0)
        outcome = settle_batch(done, running, results, None, Event(),
                               collect, native, action)
        self.assertEqual(outcome, (None, 0))
        collect.assert_called_once_with(done, running, results, None)
        self.assertEqual((running, results), ({future: lane}, {}))
        action.assert_called_once_with("ccc_after", 0, 0, 0)

    def test_collect_exception_still_propagates(self):
        future = Future()
        collect = mock.Mock(side_effect=LookupError("collect"))
        with self.assertRaises(LookupError):
            settle_batch({future}, {future: 1}, {}, None, Event(),
                         collect, mock.Mock(), mock.Mock())


if __name__ == "__main__":
    unittest.main()
