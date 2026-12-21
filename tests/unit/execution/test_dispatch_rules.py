"""Packed dispatch policy validation, scalar parity, and invocation lifetime."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from threading import Barrier, Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import sys

import dispatch_rules
import dispatch_state
import ready_queue

_SUBMIT = (0, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3)
_CHECKPOINT = (0, 3, 2, 2)
_END = (0, 3, 2, 3, 1, 3, 2, 3)
_WORD = (sum(value << (2 * i) for i, value in enumerate(_SUBMIT))
         | (4 << 32)
         | sum(value << (35 + 2 * i) for i, value in enumerate(_CHECKPOINT))
         | sum(value << (43 + 2 * i) for i, value in enumerate(_END)))


class DispatchRulesTests(TestCase):
    def setUp(self):
        self.scalar = Mock(return_value=None)
        modules = patch.dict(sys.modules, native_metrics=SimpleNamespace(call=self.scalar))
        modules.start()
        self.addCleanup(modules.stop)

    def check_all(self):
        for phase, table in ((0, _SUBMIT), (1, _CHECKPOINT)):
            for flags, retry in product(range(len(table)), (0, 1)):
                expected = 4 if (phase, flags, retry) == (0, 8, 1) else table[flags]
                self.assertEqual(dispatch_state.decision(phase, flags, retry), expected)

    def test_all_fields_active_and_scalar_parity(self):
        native = Mock(return_value=_WORD)
        with dispatch_rules.scope(native):
            self.check_all()
            for error, stopped, unresolved in product((0, 1), repeat=3):
                index = error + 2 * stopped + 4 * unresolved
                self.assertEqual(dispatch_rules.terminal(error, stopped, unresolved), _END[index])
        native.assert_called_once_with('ccc_dispatch_rules')
        self.scalar.assert_not_called()
        self.assertIsNone(dispatch_rules.state(0, 0, 0))
        self.assertIsNone(dispatch_rules.terminal(0, 0, 0))
        self.check_all()
        self.assertEqual(self.scalar.call_count, 40)

    def test_validation_precedes_decoding(self):
        values = (-1, 0, 1, 2, 3, 4, 8, 15, 16, True, False, None, 0.0, '0')
        with dispatch_rules.scope(lambda *args: _WORD):
            for phase, flags, retry in product(values, repeat=3):
                valid = (all(type(v) is int for v in (phase, flags, retry))
                         and phase in (0, 1) and retry in (0, 1)
                         and 0 <= flags <= (15 if phase == 0 else 3))
                if not valid:
                    self.assertEqual(dispatch_state.decision(phase, flags, retry), -1)
        self.scalar.assert_not_called()

    def test_entire_word_and_exact_type_are_validated(self):
        class IntSubclass(int):
            pass

        malformed = [None, True, False, -1, 0, 1, float(_WORD), str(_WORD),
                     IntSubclass(_WORD), _WORD | (1 << 59), _WORD | (1 << 63)]
        malformed.extend(_WORD ^ (1 << bit) for bit in range(59))
        for word in malformed:
            with self.subTest(word=word), self.assertLogs('dispatch_rules', level='DEBUG'):
                native = Mock(return_value=word)
                with dispatch_rules.scope(native):
                    self.assertIsNone(dispatch_rules.state(0, 8, 1))
                    self.assertIsNone(dispatch_rules.terminal(1, 1, 1))
                    self.assertEqual(dispatch_state.decision(0, 8, 1), 4)
                native.assert_called_once_with('ccc_dispatch_rules')
        self.assertEqual(self.scalar.call_count, len(malformed))

    def test_optional_lookup_exceptions_are_logged_and_fall_back(self):
        for error in (RuntimeError('unavailable'), AssertionError('unknown'), ImportError('missing')):
            with self.subTest(error=type(error)), self.assertLogs('dispatch_rules', level='DEBUG'):
                native = Mock(side_effect=error)
                with dispatch_rules.scope(native):
                    self.check_all()
                    self.assertIsNone(dispatch_rules.terminal(0, 0, 0))
                native.assert_called_once_with('ccc_dispatch_rules')

    def test_lazy_lookup_and_scalar_behavior_outside_scope(self):
        self.scalar.return_value = _WORD
        with dispatch_rules.scope():
            self.check_all()
        self.scalar.assert_called_once_with('ccc_dispatch_rules')
        self.scalar.reset_mock()
        self.scalar.return_value = 3
        self.assertEqual(dispatch_state.decision(0, 0, 0), 3)
        self.scalar.assert_called_once_with('ccc_dispatch_state', 0, 0, 0)
        self.scalar.return_value = True
        self.assertEqual(dispatch_state.decision(0, 0, 0), 0)

    def test_run_uses_one_table_for_dispatch_and_terminal(self):
        calls, decoded = [], []
        original_gate, original_terminal = ready_queue.gate, dispatch_rules.terminal

        def native(key, *args):
            calls.append((key, args))
            return _WORD if key == 'ccc_dispatch_rules' else None

        def gate(*args):
            self.assertEqual(dispatch_rules.state(0, 8, 1), 4)
            self.assertEqual(dispatch_state.decision(0, 8, 1), 4)
            return original_gate(*args)

        def terminal(*args):
            action = original_terminal(*args)
            decoded.append(action)
            return action

        with patch.object(ready_queue, '_native_call', native), \
                patch.object(ready_queue, 'gate', gate), \
                patch.object(dispatch_rules, 'terminal', terminal):
            result = ready_queue.run_ready({1: (), 2: (1,), 3: (2,)}, {},
                                          lambda lane, inputs: lane, Event())
        self.assertEqual(result, [1, 2, 3])
        self.assertEqual(calls.count(('ccc_dispatch_rules', ())), 1)
        self.assertFalse(any(key == 'ccc_end' for key, args in calls))
        self.assertFalse(any(call.args[0] == 'ccc_dispatch_state' for call in self.scalar.call_args_list))
        self.assertEqual(decoded, [0])
        self.assertIsNone(dispatch_rules.state(0, 8, 1))

    def test_one_lookup_per_run_including_empty_and_failures(self):
        def worker(lane, inputs):
            raise ValueError('worker')

        for word in (_WORD, None):
            for deps, message in (({}, None), ({1: (1,)}, 'stalled graph'), ({1: ()}, 'worker')):
                with self.subTest(word=word, deps=deps):
                    native = Mock(side_effect=lambda key, *args: word if key == 'ccc_dispatch_rules' else None)
                    with patch.object(ready_queue, '_native_call', native):
                        if message is None:
                            self.assertEqual(ready_queue.run_ready(deps, {}, worker, Event()), [])
                        else:
                            with self.assertRaisesRegex((RuntimeError, ValueError), message):
                                ready_queue.run_ready(deps, {}, worker, Event())
                    keys = [call.args[0] for call in native.call_args_list]
                    self.assertEqual(keys.count('ccc_dispatch_rules'), 1)
                    self.assertEqual(keys.count('ccc_end'), int(word is None))
                    self.assertIsNone(dispatch_rules.state(0, 0, 0))

    def test_initial_cancel_precedes_lookup_and_preserves_outer_scope(self):
        cancel = Event()
        cancel.set()
        native = Mock()
        with dispatch_rules.scope(lambda *args: _WORD), patch.object(ready_queue, '_native_call', native):
            with self.assertRaisesRegex(RuntimeError, 'cancellation already requested'):
                ready_queue.run_ready({}, {}, Mock(), cancel)
            self.assertEqual(dispatch_rules.state(0, 8, 1), 4)
        native.assert_not_called()

    def test_nested_run_masks_outer_table_and_restores_it_after_exception(self):
        lookups, entered, observed = [], [], []
        original_gate = ready_queue.gate

        def native(key, *args):
            if key == 'ccc_dispatch_rules':
                lookups.append(key)
                return _WORD if len(lookups) == 1 else None
            if key == 'ccc_end':
                observed.append(dispatch_rules.state(0, 8, 1))
            return None

        def gate(*args):
            if not entered:
                entered.append(True)
                self.assertEqual(dispatch_rules.state(0, 8, 1), 4)
                with self.assertRaisesRegex(RuntimeError, 'stalled graph'):
                    ready_queue.run_ready({1: (1,)}, {}, Mock(), Event())
                self.assertEqual(dispatch_rules.state(0, 8, 1), 4)
            return original_gate(*args)

        with patch.object(ready_queue, '_native_call', native), patch.object(ready_queue, 'gate', gate):
            self.assertEqual(ready_queue.run_ready({1: ()}, {}, lambda *args: 1, Event()), [1])
        self.assertEqual(len(lookups), 2)
        self.assertEqual(observed, [None])
        self.assertIsNone(dispatch_rules.state(0, 8, 1))

    def test_lookup_base_exception_restores_enclosing_table(self):
        with dispatch_rules.scope(lambda *args: _WORD):
            native = Mock(side_effect=KeyboardInterrupt)
            with patch.object(ready_queue, '_native_call', native):
                with self.assertRaises(KeyboardInterrupt):
                    ready_queue.run_ready({}, {}, Mock(), Event())
            self.assertEqual(dispatch_rules.state(0, 8, 1), 4)
        self.assertIsNone(dispatch_rules.state(0, 8, 1))

    def test_contexts_are_isolated_between_concurrent_threads(self):
        barrier = Barrier(2)

        def probe(word):
            with dispatch_rules.scope(lambda *args: word):
                barrier.wait(timeout=5)
                action = dispatch_rules.state(0, 8, 1)
                barrier.wait(timeout=5)
            return action, dispatch_rules.state(0, 8, 1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            active = pool.submit(probe, _WORD)
            fallback = pool.submit(probe, None)
            self.assertEqual(active.result(timeout=10), (4, None))
            self.assertEqual(fallback.result(timeout=10), (None, None))
