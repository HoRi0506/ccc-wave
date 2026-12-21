"""A verified lane entering review lets a refused independent lane retry its gate."""
from concurrent.futures import ALL_COMPLETED, Future, wait as real_wait
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest import mock

WAVE = Path(__file__).resolve().parents[3] / 'wave'
sys.path.extend(sorted({str(path.parent) for path in WAVE.rglob('*.py')} - set(sys.path)))

import candidate  # noqa: E402
import dispatch_signal  # noqa: E402
from dispatch_signal import Gate, ReviewSignal, gate, notify_review  # noqa: E402
import ready_queue  # noqa: E402

TIMEOUT = 10  # Deadlock guard only; no test relies on it expiring.
PAIR = {1: [], 2: []}


class Boom(Exception):
    pass


def hold(event):
    if not event.wait(TIMEOUT):
        raise AssertionError('deadlock guard expired')


def run(worker, deps=PAIR, cancel=None, on_wait=lambda number: None, **gates):
    """Run the scheduler; return its result and the size of each wait list."""
    sizes = []

    def recorded(futures, return_when):
        sizes.append(len(futures))
        on_wait(len(sizes))
        return real_wait(futures, return_when=return_when)

    with mock.patch.object(ready_queue, 'wait', recorded):
        return ready_queue.run_ready(deps, {}, worker, cancel or Event(), **gates), sizes


class SignalTest(unittest.TestCase):
    def test_repeats_merge_and_take_rearms(self):
        signal = ReviewSignal()
        self.assertFalse(signal.take())
        first = signal.current()
        signal.notify()
        signal.notify()
        self.assertTrue(first.done())
        self.assertTrue(signal.take())
        self.assertFalse(signal.take())
        self.assertIsNot(signal.current(), first)
        self.assertFalse(signal.current().done())

    def test_binding_is_restored_even_after_an_error(self):
        outer, inner = ReviewSignal(), ReviewSignal()

        def fail(lane, inputs):
            notify_review()
            raise Boom

        def nested(lane, inputs):
            with self.assertRaises(Boom):
                inner.run(fail, lane, inputs)
            self.assertFalse(outer.current().done())
            notify_review()

        outer.run(nested, 1, {})
        self.assertTrue(inner.take() and outer.take())
        notify_review()  # Outside a worker this is a no-op.
        self.assertFalse(inner.take() or outer.take())


class GateTest(unittest.TestCase):
    def decide(self, future, capacity=None):
        with ExitStack() as stack:
            return gate({future: 1}, Event(), capacity, None, stack)

    def test_only_failed_completion_stops_submission(self):
        succeeded, failed, cancelled = Future(), Future(), Future()
        succeeded.set_result(None)
        failed.set_exception(Boom())
        cancelled.cancel()
        self.assertIs(self.decide(Future()), Gate.OPEN)
        self.assertIs(self.decide(succeeded), Gate.OPEN)
        self.assertIs(self.decide(failed), Gate.COLLECT)
        self.assertIs(self.decide(cancelled), Gate.COLLECT)

    def test_failure_during_the_gate_stops_submission(self):
        future = Future()
        decision = self.decide(future, lambda: future.set_exception(Boom()) or 2)
        self.assertIs(decision, Gate.COLLECT)


class RunReadyTest(unittest.TestCase):
    def test_memory_recovery_starts_only_the_independent_lane_during_review(self):
        for early in (True, False):
            with self.subTest(signal_before_gate=early):
                calls, log = [], []
                notified, waiting, started = Event(), Event(), Event()

                def capacity():
                    calls.append('capacity')
                    if early:
                        hold(notified)
                    return len(calls)  # 1 refuses, then 2 allows.

                def worker(lane, inputs):
                    log.append(lane)
                    if lane == 1:
                        if not early:
                            hold(waiting)
                        notify_review()
                        notified.set()
                        hold(started)  # The review is still open here.
                    elif lane == 3:
                        started.set()
                    return lane * 10

                result, sizes = run(worker, {1: [], 2: [1, 3], 3: []}, capacity=capacity,
                                    on_wait=lambda number: waiting.set(),
                                    slot=lambda: calls.append('slot') or nullcontext(True))
                self.assertEqual((result, log), ([10, 20, 30], [1, 3, 2]))
                self.assertEqual(calls, ['capacity', 'capacity', 'slot'])
                self.assertEqual(sizes[:2], [2, 2])

    def test_slot_recovery_releases_refused_slot_first(self):
        grants, log, started = [False, True], [], Event()

        @contextmanager
        def slot():
            allowed = grants.pop(0)
            log.append(('enter', allowed))
            yield allowed
            log.append(('exit', allowed))

        def worker(lane, inputs):
            notify_review()
            if lane == 1:
                hold(started)
            started.set()
            return lane

        self.assertEqual(run(worker, slot=slot)[0], [1, 2])
        self.assertEqual(log, [('enter', False), ('exit', False),
                               ('enter', True), ('exit', True)])

    def test_repeated_refusal_rechecks_once_per_signal(self):
        gates = {'capacity': mock.Mock(return_value=1),
                 'slot': mock.Mock(side_effect=lambda: nullcontext(False))}
        for kind, refusal in gates.items():
            with self.subTest(kind=kind):
                log, release = [], Event()

                def worker(lane, inputs):
                    log.append(('start', lane))
                    if lane == 1:
                        notify_review()
                        hold(release)
                    log.append(('end', lane))
                    return lane

                outcome = run(worker, on_wait=lambda number: number == 2 and release.set(),
                              **{kind: refusal})
                self.assertEqual(outcome, ([1, 2], [2, 2, 1]))
                self.assertEqual(log, [('start', 1), ('end', 1), ('start', 2), ('end', 2)])
                self.assertEqual(refusal.call_count, 2)

    def test_signal_does_not_satisfy_a_dependency(self):
        capacity = mock.Mock(return_value=2)
        outcome = run(lambda lane, inputs: notify_review() or (lane, inputs),
                      {1: [], 2: [1]}, capacity=capacity)
        self.assertEqual(outcome, ([(1, {}), (2, {1: (1, {})})], [1, 1]))
        capacity.assert_not_called()

    def test_cancel_before_signal_drains_without_new_work(self):
        cancel, waiting, release = Event(), Event(), Event()
        capacity, log = mock.Mock(return_value=1), []

        def worker(lane, inputs):
            log.append(('start', lane))
            hold(waiting)
            cancel.set()
            notify_review()
            hold(release)  # Set only by the drain wait.
            log.append(('end', lane))

        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            run(worker, cancel=cancel, capacity=capacity,
                on_wait=lambda number: (waiting if number == 1 else release).set())
        self.assertEqual(log, [('start', 1), ('end', 1)])
        self.assertEqual(capacity.call_count, 1)

    def test_failure_beats_signal(self):
        for signal_only in (False, True):
            with self.subTest(wait_reports_signal_only=signal_only):
                cancel, waiting, log = Event(), Event(), []
                capacity = mock.Mock(return_value=1)

                def worker(lane, inputs):
                    log.append(lane)
                    hold(waiting)
                    notify_review()
                    raise Boom

                def wait_all(futures, return_when):
                    waiting.set()
                    done, pending = real_wait(futures, TIMEOUT, ALL_COMPLETED)
                    self.assertFalse(pending, 'deadlock guard expired')
                    only = signal_only and len(futures) == 2
                    return ({futures[-1]}, {futures[0]}) if only else (done, pending)

                with mock.patch.object(ready_queue, 'wait', wait_all), self.assertRaises(Boom):
                    ready_queue.run_ready(PAIR, {}, worker, cancel, capacity=capacity)
                self.assertEqual((log, capacity.call_count, cancel.is_set()), ([1], 1, True))


class CandidateTest(unittest.TestCase):
    def propose(self, peers, replies, reviews):
        peers.call.side_effect = [{'files': {'a.py': reply}} for reply in replies]
        peers.approve.side_effect = reviews
        with mock.patch.dict(sys.modules, {'bench': mock.Mock()}), \
                mock.patch.object(dispatch_signal, 'notify_review', peers.notify):
            candidate.propose(peers, 1, ('w', 'r'), {'files': ['a.py']},
                              {'a.py': 'old'}, 'do', True)

    def test_notifies_between_verification_and_each_review(self):
        turn = ['call', 'event', 'notify', 'approve']
        revise = candidate.RevisionRequired(['fix'])
        for replies, reviews, expected in (
                (['new'], [None], turn),
                (['new', 'newer'], [revise, None], [*turn, 'next_turn', *turn])):
            with self.subTest(replies=replies):
                peers = mock.Mock()
                self.propose(peers, replies, reviews)
                self.assertEqual([entry[0] for entry in peers.mock_calls], expected)
                peers.event.assert_called_with('work', 'verified', 1, 'w')

    def test_invalid_result_does_not_notify(self):
        peers = mock.Mock()
        with self.assertRaises(Exception):
            self.propose(peers, ['old'], [])
        self.assertEqual([entry[0] for entry in peers.mock_calls], ['call'])
