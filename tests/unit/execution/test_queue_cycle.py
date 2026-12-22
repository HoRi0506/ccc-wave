"""Queue-cycle ABI fallback, routing, cancellation, and hint contracts."""
from concurrent.futures import FIRST_COMPLETED, Future
from contextlib import contextmanager
from pathlib import Path
import sys
from threading import Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

_SCHEDULING = Path(__file__).resolve().parents[3] / 'wave' / 'execution' / 'scheduling'
for _directory in (_SCHEDULING, _SCHEDULING / 'policy'):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))

import dispatch_signal
import ready_queue

_TABLE = 0xD9C0
_ABSENT = object()
_DISABLED = object()
_GATES = (dispatch_signal.Gate.OPEN, dispatch_signal.Gate.BLOCKED,
          dispatch_signal.Gate.COLLECT, dispatch_signal.Gate.STOP)


class _IntWord(int):
    def __rshift__(self, other):
        raise AssertionError('an int subclass must not be used as the table')


class QueueCycleTests(unittest.TestCase):
    def _assert_cycle(self, word, state, has_running):
        calls = []

        def native(name, *args):
            calls.append(name)
            if name == 'ccc_queue_cycle':
                self.assertEqual(args, ())
                if word is _ABSENT:
                    raise AttributeError(name)
                return word
            return None

        def submit(worker, lane, inputs):
            future = Future()
            future.set_result(lane)
            return future

        signal = dispatch_signal.ReviewSignal()
        original_wait = signal.wait_for

        def wait_for(wait, running, blocked):
            self.assertTrue(running, 'an empty queue must finish without waiting')
            return original_wait(wait, running, blocked)

        gate = dispatch_signal.Gate
        deps = {1: ()} if has_running or state is not gate.OPEN else {}
        if has_running and state is not gate.OPEN:
            deps[2] = ()
        decisions = [gate.OPEN, state, gate.OPEN] if has_running else [state]
        pool = Mock()
        pool.submit.side_effect = submit
        error = ('cancelled' if state is gate.STOP else
                 'stalled graph' if not has_running and deps else None)
        with patch.object(ready_queue, '_native_call',
                          None if word is _DISABLED else native), \
                patch.object(ready_queue, 'ThreadPoolExecutor') as executor, \
                patch.object(ready_queue, 'ReviewSignal', return_value=signal), \
                patch.object(ready_queue, 'gate', side_effect=decisions), \
                patch.object(signal, 'wait_for', side_effect=wait_for) as routed:
            executor.return_value.__enter__.return_value = pool
            if error:
                with self.assertRaisesRegex(RuntimeError, error):
                    ready_queue.run_ready(deps, {}, Mock(), Event())
            else:
                self.assertEqual(ready_queue.run_ready(deps, {}, Mock(), Event()), list(deps))
        expected = []
        if has_running and state is gate.OPEN:
            expected = [False]
        elif has_running and state in (gate.BLOCKED, gate.COLLECT):
            expected = [state is gate.BLOCKED, False]
        self.assertEqual([call.args[2] for call in routed.call_args_list], expected)
        self.assertEqual(calls.count('ccc_queue_cycle'), int(word is not _DISABLED))
        expected_submits = 0 if not has_running else 1 if state is gate.STOP else len(deps)
        self.assertEqual(pool.submit.call_count, expected_submits)

    def test_all_eight_states_with_valid_absent_and_malformed_tables(self):
        words = (_TABLE, _ABSENT, _DISABLED, None, True, False, float(_TABLE),
                 str(_TABLE), -1, 0, _TABLE ^ 1, _TABLE | (1 << 16), _IntWord(_TABLE))
        for word in words:
            for has_running in (False, True):
                for state in _GATES:
                    with self.subTest(word=word, running=has_running, state=state):
                        self._assert_cycle(word, state, has_running)

    def test_early_cancellation_does_not_load_native_or_create_pool(self):
        cancel = Event()
        cancel.set()
        with patch.object(ready_queue, '_native_call') as native, \
                patch.object(ready_queue, 'ThreadPoolExecutor') as pool:
            with self.assertRaisesRegex(RuntimeError, 'cancellation already requested'):
                ready_queue.run_ready({1: ()}, {}, Mock(), cancel)
        native.assert_not_called()
        pool.assert_not_called()

    def test_cancellation_after_submission_drains_and_preserves_failure(self):
        for failure in (None, ValueError('worker failed')):
            with self.subTest(failure=failure):
                cancel = Event()
                pool = Mock()

                def submit(worker, lane, inputs):
                    future = Future()
                    if failure is None:
                        future.set_result(lane)
                    else:
                        future.set_exception(failure)
                    cancel.set()
                    return future

                pool.submit.side_effect = submit
                native = Mock(side_effect=lambda name, *args:
                              _TABLE if name == 'ccc_queue_cycle' else None)
                with patch.object(ready_queue, '_native_call', native), \
                        patch.object(ready_queue, 'ThreadPoolExecutor') as executor, \
                        patch.object(dispatch_signal.ReviewSignal, 'wait_for') as routed:
                    executor.return_value.__enter__.return_value = pool
                    with self.assertRaises(ValueError if failure else RuntimeError) as caught:
                        ready_queue.run_ready({1: (), 2: ()}, {}, Mock(), cancel)
                if failure is not None:
                    self.assertIs(caught.exception, failure)
                else:
                    self.assertEqual(str(caught.exception), 'cancelled')
                routed.assert_not_called()
                self.assertEqual(pool.submit.call_count, 1)
                self.assertEqual(sum(c.args == ('ccc_queue_cycle',)
                                     for c in native.call_args_list), 1)

    def test_blocked_checkpoint_completion_wins_over_cancellation(self):
        for completed in (False, True):
            with self.subTest(completed=completed):
                future = Future()
                if completed:
                    future.set_result(1)
                cancel = Event()
                cancel.set()
                running = {future: 1}
                wait = Mock(side_effect=AssertionError('checkpoint must not wait'))
                signal = dispatch_signal.ReviewSignal()
                with dispatch_signal.scheduler_context(object()), \
                        patch.object(dispatch_signal, '_observe', return_value=True):
                    dispatch_signal._blocked(running, cancel, 'memory')
                    self.assertEqual(signal.wait_for(wait, running, True),
                                     {future} if completed else None)
                wait.assert_not_called()
                self.assertIsNone(signal._watch_key)

    def test_resource_and_review_hints_preserve_context_order_and_watch_budget(self):
        for resource_hint in (False, True):
            with self.subTest(resource_hint=resource_hint):
                events = []
                future, cancel = Future(), Event()
                running = {future: 1}
                signal = dispatch_signal.ReviewSignal()
                checkpoint = dispatch_signal._checkpoint
                waits = []

                @contextmanager
                def display(*args):
                    events.append('display enter')
                    try:
                        yield
                    finally:
                        events.append('display exit')

                @contextmanager
                def watch(reason, notify):
                    events.append('watch enter')
                    if resource_hint:
                        notify()
                    else:
                        signal.run(lambda lane, inputs: dispatch_signal.notify_review(), 1, {})
                    try:
                        yield
                    finally:
                        events.append('watch exit')

                def checked(fut, stopped):
                    events.append('checkpoint')
                    return checkpoint(fut, stopped)

                def wait(futures, return_when):
                    events.append('wait')
                    self.assertIs(return_when, FIRST_COMPLETED)
                    waits.append(None)
                    if len(waits) == 1:
                        self.assertTrue(futures[-1].done())
                        return {futures[-1]}, {future}
                    future.set_result(1)
                    return {future}, {futures[-1]}

                modules = {'wait_display': SimpleNamespace(show=display),
                           'resource_watch': SimpleNamespace(watch=watch)}
                with dispatch_signal.scheduler_context(SimpleNamespace(lock=Lock())), \
                        patch.object(dispatch_signal, '_observe', return_value=True), \
                        patch.object(dispatch_signal, '_checkpoint', side_effect=checked), \
                        patch.dict(sys.modules, modules):
                    dispatch_signal._blocked(running, cancel, 'memory')
                    self.assertIsNone(signal.wait_for(wait, running, True))
                    self.assertEqual((future, 'memory') in signal._spent, resource_hint)
                    self.assertEqual(signal.wait_for(wait, running, True), {future})
                watched = ['checkpoint', 'display enter', 'checkpoint', 'watch enter',
                           'checkpoint', 'wait', 'watch exit', 'display exit']
                unwatched = ['checkpoint', 'display enter', 'checkpoint', 'checkpoint',
                             'wait', 'display exit']
                self.assertEqual(events, watched + (unwatched if resource_hint else watched))
                self.assertIsNone(signal._watch_key)
