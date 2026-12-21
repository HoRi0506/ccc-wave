"""Batch collect rules: one native lookup, unchanged side-effect order."""
from concurrent.futures import CancelledError, Future, wait
from itertools import product
from threading import Event
from unittest import TestCase, main
from unittest.mock import patch

import ready_queue

ACTIONS = 'ccc_collect_actions'


class OddInt(int):
    """Equal to a plain int, but not an exact int."""


class LoggedFuture:
    def __init__(self, lane, log, exc):
        self.lane, self.log, self.exc = lane, log, exc

    def exception(self):
        self.log.append(('exception', self.lane))
        return self.exc

    def result(self):
        self.log.append(('result', self.lane))
        return 'value-%d' % self.lane


class Running(dict):
    def __init__(self, log):
        super().__init__()
        self.log = log

    def pop(self, fut):
        lane = super().pop(fut)
        self.log.append(('pop', lane))
        return lane


class Results(dict):
    def __init__(self, log):
        super().__init__()
        self.log = log

    def __setitem__(self, lane, value):
        self.log.append(('store', lane))
        super().__setitem__(lane, value)


def native(answer, calls, log=None):
    """Fake adapter: only collect decisions answer, everything else is missing."""
    def call(name, *args):
        calls.append((name, args))
        if name == ACTIONS:
            if log is not None:
                log.append(('rules', 0))
            if isinstance(answer, Exception):
                raise answer
            return answer
        if name == 'ccc_collect':
            return 1 if not args[0] else 0 if args[1] else 2
        return None
    return call


class CollectActionsTest(TestCase):
    def check(self, answer, failures, has_prior, installed=True):
        """Collect one batch and compare it with a hand-derived trace."""
        log, calls = [], []
        prior = ValueError('prior') if has_prior else None
        excs = [ValueError(str(i)) if bad else None
                for i, bad in enumerate(failures, 1)]
        running, results = Running(log), Results(log)
        for lane in range(len(failures), 0, -1):
            running[LoggedFuture(lane, log, excs[lane - 1])] = lane
        fake = native(answer, calls, log) if installed else None
        with patch.object(ready_queue, '_native_call', fake):
            error = ready_queue._collect(set(running), running, results, prior)

        trace = [('rules', 0)] if installed and len(failures) > 1 else []
        for lane, bad in enumerate(failures, 1):
            trace += [('pop', lane), ('exception', lane)]
            if not bad:
                trace += [('result', lane), ('store', lane)]
        first = next((exc for exc in [prior] + excs if exc is not None), None)
        self.assertEqual(log, trace)
        self.assertIs(error, first)
        self.assertEqual(dict(results), {lane: 'value-%d' % lane for lane, bad
                                         in enumerate(failures, 1) if not bad})
        self.assertFalse(running)
        return calls

    def batches(self):
        for size in (2, 3):
            for failures in product((False, True), repeat=size):
                for has_prior in (False, True):
                    yield failures, has_prior

    def test_constant_encodes_every_rule(self):
        self.assertEqual(ready_queue._COLLECT_ACTIONS, 37)
        fields = [(ready_queue._COLLECT_ACTIONS >> (2 * i)) & 3 for i in range(4)]
        self.assertEqual(fields, [1, 1, 2, 0])

    def test_batch_asks_for_rules_once(self):
        for failures, has_prior in self.batches():
            with self.subTest(failures=failures, prior=has_prior):
                calls = self.check(37, failures, has_prior)
                self.assertEqual([c for c in calls if c[0] == ACTIONS], [(ACTIONS, ())])
                self.assertNotIn('ccc_collect', [name for name, _ in calls])

    def test_bad_native_rules_use_python_constant(self):
        answers = (None, True, 37.0, '37', OddInt(37), -1, 0, 1, 36, 38,
                   37 | 1 << 6, 37 | 1 << 8, RuntimeError('native'))
        for answer in answers:
            for failures, has_prior in self.batches():
                with self.subTest(answer=repr(answer), failures=failures, prior=has_prior):
                    calls = self.check(answer, failures, has_prior)
                    self.assertEqual([name for name, _ in calls].count(ACTIONS), 1)
                    self.assertNotIn('ccc_collect', [name for name, _ in calls])

    def test_missing_adapter_uses_python_constant(self):
        for failures, has_prior in self.batches():
            with self.subTest(failures=failures, prior=has_prior):
                self.assertEqual(self.check(None, failures, has_prior, installed=False), [])

    def test_single_completion_keeps_scalar_call(self):
        for failed, has_prior in product((False, True), repeat=2):
            with self.subTest(failed=failed, prior=has_prior):
                calls = self.check(37, (failed,), has_prior)
                self.assertEqual(calls, [('ccc_collect', (int(failed), int(has_prior)))])

    def test_empty_batch_makes_no_call(self):
        for has_prior in (False, True):
            self.assertEqual(self.check(37, (), has_prior), [])

    def test_later_futures_are_untouched_when_one_raises(self):
        futures = [Future() for _ in range(3)]
        futures[0].set_result('one')
        futures[1].cancel()
        futures[2].set_result('three')
        running = {fut: lane for lane, fut in enumerate(futures, 1)}
        results = {}
        with patch.object(ready_queue, '_native_call', native(37, [])):
            with self.assertRaises(CancelledError):
                ready_queue._collect(set(futures), running, results, None)
        self.assertEqual(results, {1: 'one'})
        self.assertEqual(running, {futures[2]: 3})

    def test_threaded_pair_uses_one_rule_lookup(self):
        calls = []
        with patch.object(ready_queue, '_native_call', native(37, calls)), \
                patch.object(ready_queue, 'wait', lambda futures, return_when: wait(futures)):
            result = ready_queue.run_ready(
                {1: (), 2: ()}, {}, lambda lane, inputs: lane * 10, Event())
        names = [name for name, _ in calls]
        self.assertEqual(result, [10, 20])
        self.assertEqual(names.count(ACTIONS), 1)
        self.assertNotIn('ccc_collect', names)


if __name__ == '__main__':
    main()
