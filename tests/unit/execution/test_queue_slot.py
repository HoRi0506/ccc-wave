"""Queue slot admission: native wiring, fallback and evaluation order."""
import importlib.util
import itertools
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import addition_queue
import queue_policy

CODES = {'stop': 0, 'wait': 1, 'start': 2}
FLAGS = (False, True)
COMBINATIONS = tuple(itertools.product(range(8), range(3), FLAGS, FLAGS, FLAGS))
RESULT = ['tasks', 'path result.json', 'exists result.json']
STOP = ['path STOP', 'exists STOP']


def legacy(rank, active, single, collected, stopped):
    """Previous behaviour for valid input, written independently."""
    if stopped:
        return 'stop'
    capacity = 2 if single or collected else 1
    return 'start' if rank == 0 and active < capacity else 'wait'


def legacy_can_start(parent, plan, active, rank):
    """The previous can_start body, kept as the reference for ordering."""
    capacity = 2 if len(plan['tasks']) == 1 or (parent/'result.json').exists() else 1
    return queue_policy.decision(
        rank, 1 + int(active), capacity, (parent/'STOP').exists())


def native(**options):
    return mock.patch.object(queue_policy, '_native_call', mock.Mock(**options))


class Probe:
    """Log every size, truth, integer or existence query, then answer or raise."""

    def __init__(self, events, name, value):
        self.events, self.name, self.value = events, name, value

    def query(self):
        self.events.append(self.name)
        if isinstance(self.value, Exception):
            raise self.value
        return self.value

    __len__ = __bool__ = __int__ = exists = query


class Parent:
    def __init__(self, events, result, stop):
        self.events, self.values = events, {'result.json': result, 'STOP': stop}

    def __truediv__(self, name):
        self.events.append('path ' + name)
        return Probe(self.events, 'exists ' + name, self.values[name])


def run(function, size=2, result=False, truth=None, active=0, stop=False, rank=0):
    """Return (events, outcome) where outcome is a state or the raised error."""
    events = []
    if truth is not None:
        result = Probe(events, 'truth', truth)
    parent = Parent(events, result, stop)
    plan = {'tasks': Probe(events, 'tasks', size)}
    try:
        outcome = function(parent, plan, Probe(events, 'active', active), rank)
    except Exception as error:
        outcome = error
    return events, outcome


class SlotDecisionTest(unittest.TestCase):
    def test_all_valid_combinations_call_native_once_in_order(self):
        self.assertEqual(len(COMBINATIONS), 192)
        for values in COMBINATIONS:
            rank, active, single, collected, stopped = values
            expected = legacy(*values)
            with self.subTest(values=values), native(return_value=CODES[expected]) as call:
                self.assertEqual(queue_policy.slot_decision(*values), expected)
                self.assertEqual(call.mock_calls, [mock.call(
                    'ccc_queue_slot', rank, active,
                    int(single), int(collected), int(stopped))])
                self.assertTrue(all(type(arg) is int for arg in call.call_args[0][1:]))

    def test_unusable_answers_keep_python_decision(self):
        answers = (0, 1, 2, -1, 3, 10 ** 30, None, True, False, 0.0, 1.0, 2.0,
                   '2', 'start', [], object())
        for values in COMBINATIONS:
            for code in answers:
                with self.subTest(values=values, code=code), \
                        native(return_value=code) as call:
                    self.assertEqual(queue_policy.slot_decision(*values), legacy(*values))
                    self.assertEqual(call.call_count, 1)
                    self.assertEqual(call.call_args[0][0], 'ccc_queue_slot')

    def test_native_exception_keeps_python_decision(self):
        for values in COMBINATIONS:
            with self.subTest(values=values), native(side_effect=OSError('broken')) as call:
                self.assertEqual(queue_policy.slot_decision(*values), legacy(*values))
                self.assertEqual(call.call_count, 1)

    def test_missing_native_call_keeps_python_decision(self):
        with mock.patch.object(queue_policy, '_native_call', None):
            for values in COMBINATIONS:
                with self.subTest(values=values):
                    self.assertEqual(queue_policy.slot_decision(*values), legacy(*values))

    def test_missing_adapter_module_keeps_python_decision(self):
        spec = importlib.util.spec_from_file_location(
            'queue_policy_without_native', queue_policy.__file__)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {'native_metrics': None}):
            spec.loader.exec_module(module)
        self.assertIsNone(module._native_call)
        for values in COMBINATIONS:
            with self.subTest(values=values):
                self.assertEqual(module.slot_decision(*values), legacy(*values))

    def test_nonstandard_numbers_and_stop_never_reach_native(self):
        cases = [(rank, 1, True, False, False)
                 for rank in (-1, 8, True, False, 0.0, '0', None)]
        cases += [(0, active, True, False, False)
                  for active in (-1, 3, True, 1.0, '1', None)]
        cases += [(0, 1, True, False, stopped) for stopped in (0, 1, None, '')]
        for values in cases:
            with self.subTest(values=values), native(return_value=2) as call:
                self.assertEqual(queue_policy.slot_decision(*values), 'stop')
                self.assertEqual(call.call_count, 0)

    def test_nonstandard_flags_follow_existing_decision(self):
        for single, collected, capacity in (
                (1, False, 2), (0, False, 1), (False, 'yes', 2), (False, None, 1)):
            expected = 'start' if capacity == 2 else 'wait'
            with self.subTest(single=single, collected=collected), \
                    native(return_value=CODES[expected]) as call:
                self.assertEqual(
                    queue_policy.slot_decision(0, 1, single, collected, False), expected)
                self.assertEqual(call.mock_calls, [mock.call('ccc_admit', 0, 1, capacity, 0)])

    def test_existing_decision_still_uses_admit(self):
        with native(return_value=2) as call:
            self.assertEqual(queue_policy.decision(0, 1, 2, False), 'start')
            self.assertEqual(call.mock_calls, [mock.call('ccc_admit', 0, 1, 2, 0)])


class CanStartTest(unittest.TestCase):
    def compare(self, **options):
        """Run the new and previous bodies; return the new events and outcome."""
        with native(return_value=None):
            before, old = run(legacy_can_start, **options)
        with native(return_value=None) as call:
            events, outcome = run(addition_queue.can_start, **options)
        self.assertEqual(events, before)
        if isinstance(old, Exception):
            self.assertIs(outcome, old)
            self.assertEqual(call.call_count, 0)
        else:
            self.assertEqual(outcome, old)
        return events, outcome

    def test_real_files_match_previous_behaviour(self):
        for collected, stopped in itertools.product(FLAGS, FLAGS):
            with tempfile.TemporaryDirectory() as folder:
                parent = Path(folder)
                if collected:
                    (parent/'result.json').touch()
                if stopped:
                    (parent/'STOP').touch()
                for size, active, rank in itertools.product((1, 2), (0, False, True), range(8)):
                    single = size == 1
                    seen = collected and not single
                    occupied = 1 + int(active)
                    expected = legacy(rank, occupied, single, seen, stopped)
                    with self.subTest(size=size, active=active, rank=rank,
                                      collected=collected, stopped=stopped), \
                            native(return_value=CODES[expected]) as call:
                        state = addition_queue.can_start(
                            parent, {'tasks': [None] * size}, active, rank)
                        self.assertEqual(state, expected)
                        self.assertEqual(call.mock_calls, [mock.call(
                            'ccc_queue_slot', rank, occupied,
                            int(single), int(seen), int(stopped))])

    def test_single_task_skips_result_file(self):
        events, outcome = self.compare(size=1, result=OSError('must not be read'))
        self.assertEqual(events, ['tasks', 'active'] + STOP)
        self.assertEqual(outcome, 'start')

    def test_result_truth_precedes_active_and_stop(self):
        for truth, expected in ((True, 'start'), (False, 'wait')):
            with self.subTest(truth=truth):
                events, outcome = self.compare(truth=truth)
                self.assertEqual(events, RESULT + ['truth', 'active'] + STOP)
                self.assertEqual(outcome, expected)

    def test_errors_stop_later_access(self):
        cases = (
            (dict(result=OSError('result')), RESULT),
            (dict(truth=RuntimeError('truth')), RESULT + ['truth']),
            (dict(active=ValueError('active')), RESULT + ['active']),
            (dict(stop=OSError('stop')), RESULT + ['active'] + STOP),
        )
        for options, expected in cases:
            with self.subTest(options=options):
                events, outcome = self.compare(**options)
                self.assertEqual(events, expected)
                self.assertIsInstance(outcome, Exception)

    def test_stop_keeps_exact_bool_rule(self):
        for stop in (True, 0, 1, None):
            with self.subTest(stop=stop):
                self.assertEqual(self.compare(size=1, stop=stop)[1], 'stop')

    def test_nonstandard_rank_and_active_stop(self):
        for options in (dict(rank=True), dict(rank=-1), dict(rank=8), dict(rank=None),
                        dict(active=2), dict(active=-2)):
            with self.subTest(options=options):
                self.assertEqual(self.compare(size=1, **options)[1], 'stop')
