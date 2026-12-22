"""Automatic third-worker ceilings and execution record restrictions."""
from contextlib import contextmanager, nullcontext
import os
from threading import local
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch, sentinel

import unit
import dependencies as scheduling
import session_capacity as capacity


class AutoCapacityTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        cpus = patch.object(capacity.os, 'cpu_count', return_value=3)
        self.cpus = cpus.start()
        self.addCleanup(cpus.stop)

    def test_absent_configuration_allows_three(self):
        self.assertEqual(capacity.parallel_limit(), 3)

    def test_cpu_ceiling_for_automatic_and_explicit_three(self):
        for configured in (None, '3'):
            environment = {} if configured is None else {
                'CCC_PARALLEL_LIMIT': configured}
            with patch.dict(os.environ, environment, clear=True):
                for count, expected in ((None, 2), (1, 2), (2, 2),
                                        (3, 3), (4, 3), (64, 3)):
                    with self.subTest(configured=configured, cpus=count):
                        self.cpus.return_value = count
                        self.assertEqual(capacity.parallel_limit(), expected)

    def test_explicit_parallel_limit_requires_exact_three(self):
        for configured in ('2', '', 'invalid', '1', '4', '03', ' 3', '3 '):
            with self.subTest(configured=configured):
                with patch.dict(os.environ, {'CCC_PARALLEL_LIMIT': configured}):
                    self.assertEqual(capacity.parallel_limit(), 2)
        with patch.dict(os.environ, {'CCC_PARALLEL_LIMIT': '3'}):
            self.assertEqual(capacity.parallel_limit(), 3)

    def test_subscription_budget_caps_automatic_and_explicit_three(self):
        for configured in (None, '2', '3'):
            for budget in (None, '2', '3', '', 'invalid', '1', '4', '03', ' 3'):
                environment = {}
                if configured is not None:
                    environment['CCC_PARALLEL_LIMIT'] = configured
                if budget is not None:
                    environment['CCC_SUBSCRIPTION_SLOTS'] = budget
                expected = (3 if configured in (None, '3')
                            and budget in (None, '3') else 2)
                with self.subTest(configured=configured, budget=budget):
                    with patch.dict(os.environ, environment, clear=True):
                        self.assertEqual(capacity.parallel_limit(), expected)

    def dispatch_limit(self, recorded_limit, expected):
        record = (None if recorded_limit is None else
                  {'draft': {'table': {'max_parallel': recorded_limit,
                                       'nodes': []}}})
        peers = SimpleNamespace(cancel=sentinel.cancel)
        with patch.object(scheduling, 'schedule'), \
                patch.object(scheduling, 'predecessors', return_value={}), \
                patch.object(scheduling, 'scheduler_context',
                             return_value=nullcontext()), \
                patch.object(scheduling, 'run_ready',
                             return_value=sentinel.completed) as ready:
            result = scheduling.dispatch(peers, [], Mock(), record)
        self.assertIs(result, sentinel.completed)
        self.assertEqual(ready.call_args.kwargs['limit'], expected)
        self.assertIs(ready.call_args.kwargs['capacity'], scheduling.live_capacity)
        self.assertIs(ready.call_args.kwargs['slot'], capacity.extra_slot)
        self.assertIs(ready.call_args.args[3], peers.cancel)

    def test_only_recorded_integer_three_allows_expansion(self):
        for recorded, expected in ((None, 2), (1, 2), (2, 2), (3, 3),
                                   ('3', 2), (3.0, 2), (True, 2)):
            with self.subTest(recorded=recorded):
                self.dispatch_limit(recorded, expected)

    def test_recorded_three_still_obeys_current_caps(self):
        for environment in ({'CCC_PARALLEL_LIMIT': '2'},
                            {'CCC_SUBSCRIPTION_SLOTS': '2'},
                            {'CCC_SUBSCRIPTION_SLOTS': ''}):
            with self.subTest(environment=environment):
                with patch.dict(os.environ, environment):
                    self.dispatch_limit(3, 2)
        self.cpus.return_value = 2
        self.dispatch_limit(3, 2)

    def test_pressure_does_not_change_static_ceiling(self):
        with patch.object(scheduling, 'live_capacity', return_value=1) as probe:
            self.assertEqual(capacity.parallel_limit(), 3)
            self.dispatch_limit(3, 3)
            probe.assert_not_called()

    def test_automatic_third_permit_retains_first_owner(self):
        events = []

        @contextmanager
        def lock(name):
            events.append(('acquire', name))
            try:
                yield
            finally:
                events.append(('release', name))

        with patch.object(capacity, '_owned', local()), \
                patch.object(capacity, '_directory', side_effect=lambda name: name), \
                patch.object(capacity, 'exclusive', side_effect=lock):
            owner = capacity.extra_slot()
            with owner as first:
                self.assertTrue(first)
                with capacity.extra_slot() as third:
                    self.assertTrue(third)
                    with capacity.extra_slot() as fourth:
                        self.assertFalse(fourth)
                    owner.__exit__(None, None, None)
                    self.assertEqual(events, [
                        ('acquire', 'parallel-slot'),
                        ('acquire', 'parallel-slot-third')])
            self.assertIsNone(capacity._owned.state)
        self.assertEqual(events, [
            ('acquire', 'parallel-slot'),
            ('acquire', 'parallel-slot-third'),
            ('release', 'parallel-slot-third'),
            ('release', 'parallel-slot')])

    def test_subscription_cap_refuses_nested_third(self):
        with patch.dict(os.environ, {'CCC_SUBSCRIPTION_SLOTS': '2'}), \
                patch.object(capacity, '_owned', local()), \
                patch.object(capacity, '_directory', return_value=sentinel.folder), \
                patch.object(capacity, 'exclusive',
                             side_effect=lambda folder: nullcontext()) as lock:
            with capacity.extra_slot() as first:
                self.assertTrue(first)
                with capacity.extra_slot() as third:
                    self.assertFalse(third)
            self.assertIsNone(capacity._owned.state)
            lock.assert_called_once_with(sentinel.folder)
