"""Inherited queue ownership is checked under the lock and before the lease."""

import io
import sys
import unittest
from collections import namedtuple
from contextlib import ExitStack, contextmanager, redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import addition_queue

PARENT = Path('private-run')
CHILD = {'titles': ['one', 'two', 'three']}
TICKET = 'a' * 64
OTHER = 'c' * 64
GENERATION = 'b1' * 16
REPLACED = 'd2' * 16


class IntSubclass(int):
    pass


class Text(str):
    pass


Pair = namedtuple('Pair', 'ticket generation')


class HandoffGuardTest(unittest.TestCase):
    def setUp(self):
        self.reset()

    def reset(self):
        self.events = []
        self.pending = [TICKET]
        self.generation = GENERATION
        self.guard = mock.Mock()
        self.guard.close.side_effect = lambda: self.events.append('close')
        self.candidate = mock.Mock(side_effect=self.find)
        self.lease = mock.Mock(side_effect=self.take)
        self.native = mock.Mock(side_effect=self.decide)
        self.module = SimpleNamespace(call=self.native)
        self.inner = mock.Mock(side_effect=self.finish)

    def find(self, *args):
        self.events.append('candidate')
        return self.generation

    def take(self, *args):
        self.events.append('lease')
        return self.guard

    def decide(self, name, front, valid, same):
        self.events.append('native')
        return front & valid & same

    def finish(self, *args):
        self.events.append('attach')
        return 'target'

    def admit(self, *args):
        self.events.append('admission')
        return 'head', {}

    @contextmanager
    def locked(self, parent):
        self.events.append('lock')
        try:
            yield
        finally:
            self.events.append('unlock')

    def attach(self, inherited, resume=True):
        modules = {
            'extensions': SimpleNamespace(admission=self.admit),
            'queue_lease': SimpleNamespace(lease=self.lease),
            'queue_cleanup': SimpleNamespace(candidate=self.candidate),
            'queue_handoff': SimpleNamespace(
                remember=lambda *args: self.events.append('remember')),
            'native_metrics': self.module,
        }
        with ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules, modules))
            stack.enter_context(mock.patch.multiple(
                addition_queue, locked=self.locked, _attach=self.inner,
                digest=mock.Mock(return_value=TICKET), publish=mock.Mock(),
                index=lambda parent: (0, list(self.pending))))
            stack.enter_context(redirect_stderr(io.StringIO()))
            return addition_queue.attach(PARENT, CHILD, True, resume, 'watch', inherited)

    def assert_rejected(self, inherited):
        with self.assertRaisesRegex(Exception, '^stale queue handoff$'):
            self.attach(inherited)
        self.assertEqual(self.events[-1], 'unlock')
        self.inner.assert_not_called()

    def assert_flags(self, *flags):
        self.native.assert_called_once_with('ccc_handoff_guard', *flags)
        self.assertTrue(all(type(flag) is int for flag in self.native.call_args[0][1:]))

    def test_valid_handoff_keeps_order_and_arguments(self):
        self.assertEqual(self.attach((TICKET, GENERATION)), 'target')
        self.assertEqual(self.events, [
            'lock', 'admission', 'candidate', 'native', 'lease', 'unlock',
            'lock', 'remember', 'unlock', 'attach', 'close'])
        self.candidate.assert_called_once_with(PARENT, TICKET, 'head', [TICKET])
        self.lease.assert_called_once_with(
            PARENT, TICKET, 'head', [TICKET], True, 'watch')
        self.inner.assert_called_once_with(PARENT, CHILD, True, TICKET, 'head', True)
        self.assert_flags(1, 1, 1)

    def test_changed_front_skips_candidate(self):
        for pending in ([], [OTHER], [OTHER, TICKET]):
            with self.subTest(pending=pending):
                self.reset()
                self.pending = pending
                self.assert_rejected((TICKET, GENERATION))
                self.candidate.assert_not_called()
                self.lease.assert_not_called()
                self.assert_flags(0, 0, 0)

    def test_malformed_generation_is_rejected_even_when_equal(self):
        for generation in (None, '', 'B1' * 16, 'b' * 31, 'b' * 33, 'g' * 32,
                           GENERATION + '\n', '\uff11' * 32, Text(GENERATION),
                           GENERATION.encode(), 1):
            with self.subTest(generation=generation):
                self.reset()
                self.generation = generation
                self.assert_rejected((TICKET, generation))
                self.candidate.assert_called_once()
                self.lease.assert_not_called()
                self.assert_flags(1, 0, int(type(generation) is str))

    def test_stale_or_misshapen_inheritance_is_rejected(self):
        for inherited in ((TICKET, REPLACED), (TICKET, None), (OTHER, GENERATION),
                          (TICKET,), (TICKET, GENERATION, GENERATION),
                          [TICKET, GENERATION], Pair(TICKET, GENERATION),
                          (Text(TICKET), GENERATION), (TICKET, Text(GENERATION)), True):
            with self.subTest(inherited=inherited):
                self.reset()
                self.assert_rejected(inherited)
                self.candidate.assert_called_once()
                self.lease.assert_not_called()
                self.assert_flags(1, 1, 0)

    def test_missing_registration_is_rejected(self):
        self.generation = None
        self.assert_rejected((TICKET, GENERATION))
        self.lease.assert_not_called()
        self.assert_flags(1, 0, 0)

    def test_second_identical_request_fails_after_recovery_replaces_registration(self):
        def replace(*args):
            self.generation = REPLACED
            return self.take(*args)
        self.lease.side_effect = replace
        inherited = (TICKET, GENERATION)
        self.assertEqual(self.attach(inherited), 'target')
        self.events.clear()
        self.inner.reset_mock()
        self.assert_rejected(inherited)
        self.assertEqual(self.events, [
            'lock', 'admission', 'candidate', 'native', 'unlock'])
        self.lease.assert_called_once()
        self.assertEqual(self.native.call_args_list, [
            mock.call('ccc_handoff_guard', 1, 1, 1),
            mock.call('ccc_handoff_guard', 1, 1, 0)])

    def test_bad_or_missing_native_keeps_python_decision(self):
        modules = [None, SimpleNamespace()]
        for response in (None, -1, 0, 1, 2, True, False, 0.0, 1.0, '1', IntSubclass(1)):
            modules.append(SimpleNamespace(call=mock.Mock(return_value=response)))
        for error in (RuntimeError('native'), OSError('native'), TypeError('native')):
            modules.append(SimpleNamespace(call=mock.Mock(side_effect=error)))
        for module in modules:
            with self.subTest(module=module):
                self.reset()
                self.module = module
                self.assertEqual(self.attach((TICKET, GENERATION)), 'target')
                self.lease.assert_called_once()
                self.reset()
                self.module = module
                self.assert_rejected((TICKET, REPLACED))
                self.lease.assert_not_called()

    def test_candidate_error_propagates_before_native_and_lease(self):
        self.candidate.side_effect = OSError('registration')
        with self.assertRaisesRegex(OSError, '^registration$'):
            self.attach((TICKET, GENERATION))
        self.assertEqual(self.events, ['lock', 'admission', 'unlock'])
        self.native.assert_not_called()
        self.lease.assert_not_called()

    def test_ordinary_calls_skip_the_guard(self):
        for resume, pending in ((False, []), (False, [OTHER]), (True, [OTHER, TICKET])):
            with self.subTest(resume=resume, pending=pending):
                self.reset()
                self.pending = pending
                self.assertEqual(self.attach(None, resume), 'target')
                self.candidate.assert_not_called()
                self.native.assert_not_called()
                self.lease.assert_called_once_with(
                    PARENT, TICKET, 'head', pending, resume, 'watch')
                self.inner.assert_called_once_with(
                    PARENT, CHILD, True, TICKET, 'head', resume)
                self.guard.close.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
