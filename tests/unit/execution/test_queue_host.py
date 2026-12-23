"""Contract tests for queue_host.run_ready against the compiled Rust engine."""
import itertools
import os
import shutil
import struct
import tempfile
import threading
import unittest
from unittest import mock

import native_metrics
from queue_host import run_ready

from .queue_fixture import EXPORT, Signal, Worker, build_engine, encode, three_sessions

DIAMOND = {1: (), 2: (1,), 3: (1,), 4: (2, 3)}
STALLED = "stalled graph: unresolved lanes with no ready work"


class NativeQueueHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which("rustc") is None and not os.environ.get("CI"):
            raise unittest.SkipTest("rustc is unavailable; it is mandatory in CI")
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.engine = staticmethod(build_engine(directory.name))

    def setUp(self):
        self.replays = []
        self.force, self.forced = None, Signal()  # force: (minimum event count, reply)
        patcher = mock.patch.object(native_metrics, "call", side_effect=self.route)
        patcher.start()
        self.addCleanup(patcher.stop)

    def route(self, name, *args):
        if name != EXPORT:
            return None
        events = struct.pack("<3q", *args[5:]).rstrip(bytes(1))
        reply = self.engine(*args)
        self.replays.append((args[:5], events, reply))
        if self.force and len(events) >= self.force[0]:
            self.forced.set()
            return self.force[1]
        return reply

    def journal(self):
        """Validate every replay and return the final event history."""
        self.assertTrue(self.replays, "compiled engine was not invoked")
        previous = b""
        for header, events, reply in self.replays:
            self.assertEqual(header, self.replays[0][0])
            self.assertGreaterEqual(reply, 0, list(events))
            self.assertNotIn(0, events)
            self.assertTrue(events.startswith(previous), "history must only be appended")
            launches = [event for event in events if event <= 8]
            self.assertEqual(len(launches), len(set(launches)), "lane launched twice")
            previous = events
        return list(previous)

    def failure(self, expected, deps, worker, cancel, accepted=None):
        with self.assertRaises(expected) as caught:
            run_ready(deps, accepted or {}, worker, cancel)
        return caught.exception

    def test_diamond_events_and_isolated_inputs(self):
        left, right, cancel = Signal(), Signal(), Signal()
        worker = Worker({2: [left.set, right.require], 3: [right.set, left.require]})
        deps, accepted = dict(DIAMOND), {}
        self.assertEqual(run_ready(deps, accepted, worker, cancel), [10, 20, 30, 40])
        self.assertEqual(worker.seen, {1: {}, 2: {1: 10}, 3: {1: 10}, 4: {2: 20, 3: 30}})
        self.assertCountEqual(worker.calls, [1, 2, 3, 4])
        self.assertEqual(len({id(value) for value in worker.inputs.values()}), 4)
        self.assertEqual(deps, {1: (), 2: (1,), 3: (1,), 4: (2, 3)})
        self.assertEqual(accepted, {})
        self.assertFalse(cancel.is_set())
        events = self.journal()
        self.assertEqual(events[:4], [1, 17, 2, 3])
        self.assertCountEqual(events[4:6], [18, 19])
        self.assertEqual(events[6:], [4, 20])

    def test_eight_lanes_honor_each_limit_without_double_launch(self):
        deps = {1: (), 2: (), 3: (), 4: (), 5: (1,), 6: (2,), 7: (3,), 8: (5, 6, 7)}
        for limit in (2, 3):
            with self.subTest(limit=limit), three_sessions() as slot:
                self.replays.clear()
                barrier = threading.Barrier(limit, timeout=5)
                worker = Worker({lane: [barrier.wait] for lane in range(1, limit + 1)})
                result = run_ready(deps, {}, worker, Signal(), limit=limit, slot=slot)
                self.assertEqual(result, list(range(10, 90, 10)))
                self.assertCountEqual(worker.calls, range(1, 9))
                self.assertEqual(max(itertools.accumulate(worker.deltas)), limit)
                self.assertCountEqual(self.journal(), [*range(1, 9), *range(17, 25)])
                self.assertEqual(self.replays[0][0][4], limit)

    def test_successor_runs_while_unrelated_root_waits(self):
        # Lane 1 finishes only once 2 is running; 2 finishes only once 3 is running.
        entered, downstream = Signal(), Signal()
        worker = Worker({1: [entered.require], 2: [entered.set, downstream.require],
                         3: [downstream.set]})
        result = run_ready({1: (), 2: (), 3: (1,)}, {}, worker, Signal())
        self.assertEqual(result, [10, 20, 30])
        self.assertEqual(self.journal()[:4], [1, 2, 17, 3])

    def test_accepted_lanes_are_skipped(self):
        deps, accepted, worker = {1: (), 2: (1,), 3: (2,)}, {1: 10, 2: 20}, Worker()
        self.assertEqual(run_ready(deps, accepted, worker, Signal()), [10, 20, 30])
        self.assertEqual(worker.seen, {3: {2: 20}})
        self.assertEqual(accepted, {1: 10, 2: 20})
        self.assertEqual(self.journal(), [3, 19])
        self.assertEqual(self.replays[0][0][3], 3)
        self.assertEqual(run_ready({1: ()}, {1: 10}, worker, Signal()), [10])
        self.assertEqual(worker.calls, [3])

    def test_failure_cancels_drains_and_stops_launching(self):
        entered, drained, cancel = Signal(), Signal(), Signal()
        error = ValueError("review failed")
        worker = Worker({1: [entered.require, error],
                         2: [entered.set, cancel.require, drained.set]})
        caught = self.failure(ValueError, {1: (), 2: (), 3: ()}, worker, cancel)
        self.assertIs(caught, error)
        self.assertCountEqual(worker.calls, [1, 2])
        self.assertTrue(drained.is_set())
        events = [event for event in self.journal() if event != 48]
        self.assertEqual(events[:3], [1, 2, 33])

    def test_worker_error_during_cancellation_wins(self):
        entered, cancel, error = Signal(), Signal(), LookupError("drained worker failed")
        worker = Worker({1: [entered.require, cancel.set],
                         2: [entered.set, cancel.require, error]})
        self.assertIs(self.failure(LookupError, {1: (), 2: ()}, worker, cancel), error)
        self.assertTrue(cancel.is_set())
        self.assertIn(34, self.journal())

    def test_cancellation_messages_and_third_event_word(self):
        cancel, worker = Signal(), Worker()
        cancel.set()
        for deps, accepted in (({1: ()}, {}), ({1: ()}, {1: 1}), ({1: (2,), 2: (1,)}, {})):
            caught = self.failure(RuntimeError, deps, worker, cancel, accepted)
            self.assertEqual(str(caught), "cancellation already requested")
        self.assertEqual(worker.calls, [])
        chain = {lane: (lane - 1,) if lane > 1 else () for lane in range(1, 9)}
        for last in (1, 8):
            with self.subTest(cancelled_by=last):
                self.replays.clear()
                cancel = Signal()
                worker = Worker({last: [cancel.set]})
                caught = self.failure(RuntimeError, chain, worker, cancel)
                self.assertEqual(str(caught), "cancelled")
                self.assertEqual(worker.calls, list(range(1, last + 1)))
                self.assertEqual(self.journal().count(48), 1)

    def test_stall_before_and_after_progress(self):
        for deps, calls in (({1: (2,), 2: (1,)}, []), ({1: (), 2: (3,), 3: (2,)}, [1])):
            with self.subTest(deps=deps):
                self.replays.clear()
                cancel, worker = Signal(), Worker()
                self.assertEqual(str(self.failure(RuntimeError, deps, worker, cancel)), STALLED)
                self.assertEqual(worker.calls, calls)
                self.assertFalse(cancel.is_set())
                self.journal()

    def test_bad_midrun_replies_drain_and_worker_error_wins(self):
        # After events 1, 2, 17 the only valid reply is encode(1, 2, 3).
        bad_replies = (
            None, -1, encode(0, 2, 3), encode(1, 0, 3),  # missing, rejected, wrong done/busy
            encode(1, 2, 1), encode(1, 2, 2), encode(1, 2, 9),  # next done, busy, out of range
            encode(1, 2, 0, 6), encode(1, 2, 0, 1),  # unknown status, premature success
        )
        for bad, fails in itertools.product(bad_replies, (False, True)):
            with self.subTest(reply=bad, worker_fails=fails):
                self.force, self.forced = (3, bad), Signal()
                entered, drained, error = Signal(), Signal(), LookupError("drained worker failed")
                tail = [error] if fails else []
                worker = Worker({1: [entered.require],
                                 2: [entered.set, self.forced.require, drained.set, *tail]})
                expected = LookupError if fails else RuntimeError
                caught = self.failure(expected, {1: (), 2: (), 3: (1,)}, worker, Signal())
                if fails:
                    self.assertIs(caught, error)
                else:
                    self.assertNotIn(str(caught), ("cancelled", STALLED))
                self.assertTrue(drained.is_set())
                self.assertCountEqual(worker.calls, [1, 2])

    def test_midrun_transport_exception_drains_without_fallback(self):
        # Raise after the first launch, then after lane 1 completes and makes 3 ready.
        for history, launched in (([1], [1]), ([1, 2, 17], [1, 2])):
            with self.subTest(history=history):
                self.replays.clear()
                entered, broken, drained = Signal(), Signal(), Signal()
                error = ConnectionError("native transport lost")

                def transport(name, *args):
                    reply = self.route(name, *args)
                    if name == EXPORT and len(self.replays[-1][1]) == len(history):
                        broken.set()
                        raise error
                    return reply

                worker = Worker({1: [entered.require], 2: [entered.set]})
                if launched == [1]:
                    worker = Worker({1: [broken.require, drained.set]})
                else:
                    worker = Worker({1: [entered.require],
                                     2: [entered.set, broken.require, drained.set]})
                with mock.patch.object(native_metrics, "call", side_effect=transport):
                    caught = self.failure(
                        RuntimeError, {1: (), 2: (), 3: (1,)}, worker, Signal())
                self.assertEqual(str(caught), "native queue replay failed")
                self.assertIs(caught.__cause__, error)
                self.assertTrue(drained.is_set())
                self.assertCountEqual(worker.calls, launched)
                self.assertEqual(self.journal(), history)
                self.assertEqual(len(self.replays), len(history) + 1, "replay was retried")

    def test_initial_none_and_nine_lanes_remain_compatible(self):
        self.force = (0, None)
        self.assertEqual(run_ready(DIAMOND, {}, Worker(), Signal()), [10, 20, 30, 40])
        self.assertTrue(self.forced.is_set())
        caught = self.failure(RuntimeError, {1: (2,), 2: (1,)}, Worker(), Signal())
        self.assertEqual(str(caught), STALLED)
        self.force, worker = None, Worker()
        deps = {lane: (1,) if lane > 1 else () for lane in range(1, 10)}
        self.assertEqual(run_ready(deps, {}, worker, Signal()), list(range(10, 100, 10)))
        self.assertCountEqual(worker.calls, range(1, 10))

    def test_invalid_initial_reply_never_launches(self):
        for bad in (-1, encode(0, 1, 0), encode(0, 0, 9), encode(0, 0, 0, 6)):
            with self.subTest(reply=bad):
                self.force, worker = (0, bad), Worker()
                self.failure(RuntimeError, {1: ()}, worker, Signal())
                self.assertEqual(worker.calls, [])
