"""Subscription budget, retained permits, and three-worker drain behavior."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import os
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dependencies
from dispatch_signal import notify_review
import ready_queue
import session_capacity

_WAIT = 10


class _Locks:
    def __init__(self, refuse_third=False):
        self.held = set()
        self.refuse_third = refuse_third
        self.refused = Event()
        self.released = Event()

    @contextmanager
    def __call__(self, name):
        if name in self.held:
            raise AssertionError('scheduler reacquired its own global lock')
        if self.refuse_third and name == 'parallel-slot-third':
            self.refused.set()
            raise BlockingIOError('third slot busy')
        self.held.add(name)
        try:
            yield
        finally:
            self.held.remove(name)
            if not self.held:
                self.released.set()


class ParallelThreeTests(unittest.TestCase):
    @contextmanager
    def budget(self, locks=None, value='3', cpu=4):
        locks = locks if locks is not None else _Locks()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {'CCC_PARALLEL_LIMIT': value}))
            stack.enter_context(patch.object(session_capacity.os, 'cpu_count', return_value=cpu))
            stack.enter_context(patch.object(session_capacity, '_directory', side_effect=lambda n: n))
            stack.enter_context(patch.object(session_capacity, 'exclusive', locks))
            yield locks

    def test_explicit_budget_and_cpu_boundary(self):
        for value, cpu, expected in [('3', 3, 3), ('3', 2, 2), ('3', None, 2),
                                     ('', 4, 2), ('2', 4, 2), (' 3', 4, 2)]:
            with self.subTest(value=value, cpu=cpu), self.budget(value=value, cpu=cpu):
                self.assertEqual(session_capacity.parallel_limit(), expected)
        for limit in (0, 1, 4, True, '3'):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                ready_queue.run_ready({}, {}, None, Event(), limit=limit)

    def test_three_after_memory_recovers_and_review_signals(self):
        normal, denied, review, started, release = (Event() for _ in range(5))
        barrier = Barrier(3, action=started.set)

        def capacity():
            if normal.is_set():
                return 2
            denied.set()
            return 1

        def worker(lane, inputs):
            if lane == 4:
                self.assertEqual(inputs, {1: 1})
                return lane
            if lane == 1:
                self.assertTrue(review.wait(_WAIT))
                notify_review()
            barrier.wait(_WAIT)
            self.assertTrue(release.wait(_WAIT))
            return lane

        deps = {1: (), 2: (), 3: (), 4: (1,)}
        with self.budget() as locks, ThreadPoolExecutor(max_workers=1) as host:
            future = host.submit(ready_queue.run_ready, deps, {}, worker, Event(),
                                 capacity=capacity, slot=session_capacity.extra_slot, limit=3)
            try:
                self.assertTrue(denied.wait(_WAIT))
                self.assertFalse(started.is_set())
                normal.set()
                review.set()
                self.assertTrue(started.wait(_WAIT))
                self.assertEqual(locks.held, {'parallel-slot', 'parallel-slot-third'})
            finally:
                normal.set()
                review.set()
                release.set()
            self.assertEqual(future.result(_WAIT), [1, 2, 3, 4])
            self.assertFalse(locks.held)

    def test_default_and_absent_or_custom_slot_remain_two(self):
        @contextmanager
        def custom():
            yield True

        choices = ({'slot': session_capacity.extra_slot}, {'limit': 3},
                   {'limit': 3, 'slot': custom})
        for options in choices:
            started, third, release = (Event() for _ in range(3))
            barrier = Barrier(2, action=started.set)

            def worker(lane, inputs):
                if lane == 3:
                    third.set()
                else:
                    barrier.wait(_WAIT)
                    self.assertTrue(release.wait(_WAIT))
                return lane

            with self.subTest(options=options), self.budget(), ThreadPoolExecutor(max_workers=1) as host:
                future = host.submit(ready_queue.run_ready, {1: (), 2: (), 3: ()},
                                     {}, worker, Event(), **options)
                try:
                    self.assertTrue(started.wait(_WAIT))
                    self.assertFalse(third.is_set())
                finally:
                    release.set()
                self.assertEqual(future.result(_WAIT), [1, 2, 3])

    def test_third_permit_refusal_preserves_first_and_progress(self):
        started, third, release = (Event() for _ in range(3))
        barrier = Barrier(2, action=started.set)

        def worker(lane, inputs):
            if lane == 3:
                third.set()
            else:
                barrier.wait(_WAIT)
                self.assertTrue(release.wait(_WAIT))
            return lane

        with self.budget(_Locks(refuse_third=True)) as locks, ThreadPoolExecutor(max_workers=1) as host:
            future = host.submit(ready_queue.run_ready, {1: (), 2: (), 3: ()}, {},
                                 worker, Event(), slot=session_capacity.extra_slot, limit=3)
            try:
                self.assertTrue(started.wait(_WAIT))
                self.assertTrue(locks.refused.wait(_WAIT))
                self.assertFalse(third.is_set())
                self.assertEqual(locks.held, {'parallel-slot'})
            finally:
                release.set()
            self.assertEqual(future.result(_WAIT), [1, 2, 3])
            self.assertFalse(locks.held)

    def test_nested_third_retains_first_when_original_owner_exits(self):
        with self.budget() as locks:
            first, third = session_capacity.extra_slot(), session_capacity.extra_slot()
            self.assertTrue(first.__enter__())
            try:
                self.assertTrue(third.__enter__())
            finally:
                first.__exit__(None, None, None)
            try:
                self.assertEqual(locks.held, {'parallel-slot', 'parallel-slot-third'})
            finally:
                third.__exit__(None, None, None)
            self.assertFalse(locks.held)

    def test_failure_and_cancellation_release_before_single_survivor_wait(self):
        for failure in (False, True):
            cancel, started, finish, release, fourth = (Event() for _ in range(5))
            barrier = Barrier(3, action=started.set)

            def worker(lane, inputs):
                if lane == 4:
                    fourth.set()
                    return lane
                barrier.wait(_WAIT)
                if lane == 1:
                    self.assertTrue(finish.wait(_WAIT))
                    if failure:
                        raise RuntimeError('worker failed')
                    cancel.set()
                elif lane == 2:
                    self.assertTrue(cancel.wait(_WAIT))
                else:
                    self.assertTrue(release.wait(_WAIT))
                return lane

            with self.subTest(failure=failure), self.budget() as locks, ThreadPoolExecutor(max_workers=1) as host:
                future = host.submit(ready_queue.run_ready, {i: () for i in range(1, 5)},
                                     {}, worker, cancel, slot=session_capacity.extra_slot, limit=3)
                try:
                    self.assertTrue(started.wait(_WAIT))
                    finish.set()
                    self.assertTrue(cancel.wait(_WAIT))
                    self.assertTrue(locks.released.wait(_WAIT))
                    self.assertFalse(locks.held)
                    self.assertFalse(fourth.is_set())
                    self.assertFalse(future.done())
                finally:
                    finish.set()
                    cancel.set()
                    release.set()
                message = 'worker failed' if failure else 'cancelled'
                with self.assertRaisesRegex(RuntimeError, message):
                    future.result(_WAIT)
                self.assertFalse(fourth.is_set())

    def test_production_dispatch_passes_budget_and_session_slot(self):
        peers = SimpleNamespace(cancel=Event())
        tasks = [{}, {}, {}]
        nodes = [dict(id=name, depends_on=[]) for name in ('a', 'b', 'c')]
        cases = [('3', 4, {'max_parallel': 3}, 3),
                 ('2', 4, {'max_parallel': 3}, 2),
                 ('3', 2, {'max_parallel': 3}, 2),
                 ('3', None, {'max_parallel': 3}, 2),
                 ('3', 4, {'max_parallel': 2}, 2),
                 ('3', 4, {}, 2), ('3', 4, None, 2),
                 ('3', 4, {'max_parallel': 3.0}, 2),
                 ('3', 4, {'max_parallel': '3'}, 2),
                 ('3', 4, {'max_parallel': True}, 2)]
        for value, cpu, options, expected in cases:
            record = (None if options is None else
                      {'draft': {'table': dict(options, nodes=nodes)}})
            with self.subTest(value=value, cpu=cpu, table=options), self.budget(value=value, cpu=cpu):
                with patch.object(dependencies, 'schedule') as schedule:
                    with patch.object(dependencies, 'run_ready', return_value='done') as run:
                        result = dependencies.dispatch(peers, tasks, lambda lane, task: lane, record)
                self.assertEqual(result, 'done')
                schedule.assert_called_once_with(record, 3)
                self.assertEqual(run.call_args.args[0], {1: (), 2: (), 3: ()})
                self.assertIs(run.call_args.args[3], peers.cancel)
                self.assertEqual(run.call_args.kwargs['limit'], expected)
                self.assertIs(run.call_args.kwargs['slot'], session_capacity.extra_slot)
                self.assertIs(run.call_args.kwargs['capacity'], dependencies.live_capacity)
