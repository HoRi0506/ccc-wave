"""Dispatch policy parity and scheduler probe-order checks using flat imports."""
from concurrent.futures import FIRST_COMPLETED, Future
from contextlib import ExitStack, contextmanager
from importlib import reload
from itertools import product
from threading import Event, Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch
import sys

import dispatch_rules
import dispatch_signal

_TABLES = (
    ((0, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3),
     (0, 3, 2, 3, 1, 3, 2, 3, 4, 3, 2, 3, 1, 3, 2, 3)),
    ((0, 3, 2, 2), (0, 3, 2, 2)),
)
_VALID = [(p, f, r) for p, size in ((0, 16), (1, 4))
          for f, r in product(range(size), (0, 1))]
_NATIVE = object()


def expected(phase, flags, retry):
    if (not all(type(v) is int for v in (phase, flags, retry))
            or phase not in (0, 1) or retry not in (0, 1)):
        return -1
    table = _TABLES[phase][retry]
    return table[flags] if 0 <= flags < len(table) else -1


@contextmanager
def metrics(reply=_NATIVE):
    if reply is _NATIVE:
        native_call = Mock(side_effect=lambda key, *args: expected(*args))
    elif isinstance(reply, Exception):
        native_call = Mock(side_effect=reply)
    else:
        native_call = Mock(return_value=reply)
    with patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=native_call)}):
        yield native_call


class DispatchStateTests(TestCase):
    def test_every_valid_input_matches_native_and_fallback(self):
        for reply in (_NATIVE, None, RuntimeError('unavailable')):
            with metrics(reply) as native_call:
                for args in _VALID:
                    self.assertEqual(dispatch_rules.decision(*args), expected(*args), args)
                self.assertEqual(native_call.call_args_list,
                                 [call('ccc_dispatch_state', *args) for args in _VALID])

    def test_invalid_arguments_never_reach_native(self):
        values = (-(2 ** 63), -1, 0, 1, 2, 3, 4, 8, 15, 16,
                  2 ** 63 - 1, 2 ** 63, None, True, False, 0.0, '0')
        with metrics(0) as native_call:
            for args in product(values, repeat=3):
                if expected(*args) == -1:
                    self.assertEqual(dispatch_rules.decision(*args), -1, args)
            native_call.assert_not_called()

    def test_invalid_native_replies_fall_back(self):
        class Integer(int):
            pass
        invalid = (None, -1, 5, 2 ** 63 - 1, True, False, 0.0,
                   '0', b'0', [], {}, object(), Integer(0))
        for args in _VALID:
            for reply in invalid + ((1, 4) if args[0] == 1 else ()):
                with metrics(reply):
                    self.assertEqual(dispatch_rules.decision(*args), expected(*args))

    def test_exact_in_domain_native_actions_are_trusted(self):
        for phase, domain in ((0, range(5)), (1, (0, 2, 3))):
            for reply in domain:
                with metrics(reply) as native_call:
                    self.assertEqual(dispatch_rules.decision(phase, 0, 0), reply)
                    native_call.assert_called_once_with('ccc_dispatch_state', phase, 0, 0)

    def test_native_import_is_lazy_and_optional(self):
        with patch.dict(sys.modules, {'native_metrics': None}):
            reload(dispatch_rules)
            for args in _VALID:
                self.assertEqual(dispatch_rules.decision(*args), expected(*args))

    def test_gate_probe_order_and_native_calls(self):
        G = dispatch_signal.Gate
        cases = (
            ('cancel', (True,), (), None, None, G.STOP,
             ['cancel'], [(0, 1, 0)]),
            ('failed', (False,), (True,), None, None, G.COLLECT,
             ['cancel', 'failed'], [(0, 2, 0)]),
            ('memory', (False,), (False,), 1, None, G.BLOCKED,
             ['cancel', 'failed', 'capacity', 'blocked:memory'], [(0, 0, 0), (0, 4, 0)]),
            ('slot', (False,), (False,), 2, False, G.BLOCKED,
             ['cancel', 'failed', 'capacity', 'slot', 'blocked:slot'], [(0, 0, 0), (0, 8, 0)]),
            ('post-cancel', (False, True), (False,), 2, True, G.STOP,
             ['cancel', 'failed', 'capacity', 'slot', 'cancel'], [(0, 0, 0), (0, 1, 0)]),
            ('post-failed', (False, False), (False, True), 2, True, G.COLLECT,
             ['cancel', 'failed', 'capacity', 'slot', 'cancel', 'failed'], [(0, 0, 0), (0, 2, 0)]),
            ('open', (False, False), (False, False), 2, True, G.OPEN,
             ['cancel', 'failed', 'capacity', 'slot', 'cancel', 'failed'], [(0, 0, 0), (0, 0, 0)]),
            ('empty', (False, False), (False, False), 1, False, G.OPEN,
             ['cancel', 'failed', 'cancel', 'failed'], [(0, 0, 0), (0, 0, 0)]),
        )
        for reply, case in product((_NATIVE, None, RuntimeError('offline')), cases):
            name, cancels, failures, cap, granted, result, order, decisions = case
            events = []

            def probe(label, values):
                iterator = iter(values)
                return lambda: events.append(label) or next(iterator)

            @contextmanager
            def slot():
                events.append('slot')
                yield granted

            cancel = SimpleNamespace(is_set=probe('cancel', cancels))
            failed = probe('failed', failures)
            capacity = None if cap is None else probe('capacity', (cap,))
            running = {} if name == 'empty' else {object(): 1}
            with metrics(reply) as native_call, ExitStack() as stack:
                stack.enter_context(dispatch_signal.scheduler_context(SimpleNamespace()))
                stack.enter_context(patch.object(dispatch_signal, '_has_failure', lambda r: failed()))
                stack.enter_context(patch.object(dispatch_signal, '_blocked',
                                                lambda r, c, why: events.append('blocked:' + why)))
                self.assertIs(dispatch_signal.gate(running, cancel, capacity,
                                                  slot if granted is not None else None, stack), result)
                self.assertEqual(events, order, name)
                self.assertEqual(native_call.call_args_list,
                                 [call('ccc_dispatch_state', *args) for args in decisions], name)

    def test_slot_retry_is_spent_once_before_recursive_gate(self):
        for reply in (_NATIVE, None, RuntimeError('offline')):
            future, attempts, released = Future(), [], []

            @contextmanager
            def slot():
                attempts.append(1)
                try:
                    yield False
                finally:
                    released.append(1)

            with metrics(reply) as native_call, ExitStack() as stack:
                stack.enter_context(patch.dict(sys.modules, {
                    'session_capacity': SimpleNamespace(extra_slot=slot)}))
                observed = stack.enter_context(patch.object(dispatch_signal, '_observe', return_value=False))
                stack.enter_context(dispatch_signal.scheduler_context(SimpleNamespace()))
                result = dispatch_signal.gate({future: 1}, Event(), lambda: 2, slot, stack)
                self.assertIs(result, dispatch_signal.Gate.BLOCKED)
                self.assertEqual(attempts, [1, 1])
                self.assertEqual(observed.call_count, 2)
                self.assertEqual(dispatch_signal._scheduler.state['retried'], {future})
                self.assertEqual(native_call.call_args_list, [
                    call('ccc_dispatch_state', 0, 0, 0), call('ccc_dispatch_state', 0, 8, 1),
                    call('ccc_dispatch_state', 0, 0, 0), call('ccc_dispatch_state', 0, 8, 0)])
            self.assertEqual(released, [1, 1])

    def test_all_blocked_checkpoints_preserve_priority_and_context_lifetimes(self):
        cases = [(stage, status) for stage in range(3) for status in ('done', 'cancel')]
        for reply, (stage, status) in product((_NATIVE, None, RuntimeError('offline')),
                                             cases + [(3, 'continue')]):
            signal, future = dispatch_signal.ReviewSignal(), Mock(spec=Future)
            state, probes, entered, exited = dict(done=False, cancel=False), [], [], []
            future.done.side_effect = lambda: probes.append('done') or state['done']
            cancel = SimpleNamespace(is_set=lambda: probes.append('cancel') or state['cancel'])

            def transition(point):
                if stage == point:
                    state.update(done=status == 'done', cancel=True)

            @contextmanager
            def show(*args):
                entered.append('display')
                transition(1)
                try:
                    yield
                finally:
                    exited.append('display')

            @contextmanager
            def watch(reason, notify):
                self.assertEqual(reason, 'slot')
                self.assertEqual(signal._watch_key, (future, 'slot'))
                entered.append('watch')
                transition(2)
                try:
                    yield
                finally:
                    self.assertEqual(signal._watch_key, (future, 'slot'))
                    exited.append('watch')

            def complete(futures, return_when):
                self.assertEqual(return_when, FIRST_COMPLETED)
                self.assertIn(future, futures)
                self.assertIn(signal.current(), futures)
                state['done'] = True
                return {future}, set()

            waiter = Mock(side_effect=complete)
            with metrics(reply) as native_call, ExitStack() as stack:
                stack.enter_context(patch.dict(sys.modules, {
                    'wait_display': SimpleNamespace(show=show),
                    'resource_watch': SimpleNamespace(watch=watch)}))
                stack.enter_context(patch.object(dispatch_signal, '_observe', return_value=True))
                stack.enter_context(dispatch_signal.scheduler_context(SimpleNamespace(lock=Lock())))
                running = {future: 1}
                dispatch_signal._blocked(running, cancel, 'slot')
                transition(0)
                result = signal.wait_for(waiter, running, True)
                self.assertEqual(result, None if status == 'cancel' else {future})
                flags = [0] * stage + [2 if status == 'done' else 1]
                if stage == 3:
                    flags = [0, 0, 0]
                self.assertEqual(native_call.call_args_list,
                                 [call('ccc_dispatch_state', 1, flag, 0) for flag in flags])
                wanted = ['done', 'cancel'] * min(stage, 3)
                wanted += ['done'] if status != 'cancel' else ['done', 'cancel']
                self.assertEqual(probes, wanted)
                contexts = ['display', 'watch'][:min(stage, 2)]
                self.assertEqual(entered, contexts)
                self.assertEqual(exited, contexts[::-1])
                self.assertIsNone(signal._watch_key)
                self.assertEqual(waiter.call_count, int(stage == 3))
