"""Ticket positions shared by queue cancellation and automatic reconnection."""
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import addition_queue
import resume_ticket

A, B, C, D = ('a' * 64, 'b' * 64, 'c' * 64, 'd' * 64)
EXPORT = 'ccc_ticket_position'
FAULTS = [dict(return_value=answer) for answer in (None, True, False, 2.0, '2', -1, 0, 1, 3, 99)]
FAULTS += [dict(side_effect=kind('broken')) for kind in (RuntimeError, OSError, TypeError)]


class Text(str):
    pass


class Items(list):
    pass


def native(**options):
    """Return a mocked call and the patch installing it as the optional adapter."""
    call = mock.Mock(**options)
    return call, mock.patch.object(
        resume_ticket, 'native_metrics', SimpleNamespace(call=call))


class PositionTest(unittest.TestCase):
    def test_arguments_and_positions_for_both_modes(self):
        full = [digit * 64 for digit in '01234567']
        for resume, head in ((False, (0, 0, 0)), (True, (1, -9, 0))):
            for size in range(9):
                waiting = full[:size]
                for lane, ticket in enumerate(waiting + [A]):
                    found = lane + 1 if lane < size else 0
                    mask = 1 << lane if lane < size else 0
                    call, patched = native(return_value=found)
                    with self.subTest(resume=resume, size=size, lane=lane), patched:
                        result = resume_ticket.ticket_position(ticket, waiting, resume=resume)
                        self.assertIs(type(result), int)
                        self.assertEqual(result, found)
                        call.assert_called_once_with(EXPORT, *head, size, mask)
                        self.assertEqual(waiting, full[:size])

    def test_wrong_results_and_exceptions_keep_python_result(self):
        for resume in (False, True):
            for options in FAULTS:
                call, patched = native(**options)
                with self.subTest(resume=resume, options=options), patched:
                    for ticket, expected in ((B, 2), (D, 0)):
                        result = resume_ticket.ticket_position(ticket, [A, B, C], resume=resume)
                        self.assertIs(type(result), int)
                        self.assertEqual(result, expected)
                    self.assertEqual(call.call_count, 2)

    def test_missing_adapter_or_call_keeps_python_result(self):
        for adapter in (None, SimpleNamespace()):
            with self.subTest(adapter=adapter), \
                    mock.patch.object(resume_ticket, 'native_metrics', adapter):
                self.assertEqual(resume_ticket.ticket_position(B, [A, B]), 2)
                self.assertEqual(resume_ticket.ticket_position(D, []), 0)
                self.assertTrue(resume_ticket.eligible(-9, B, [A, B], 0))

    def test_module_loads_without_adapter(self):
        with mock.patch.dict(sys.modules, {'native_metrics': None}):
            loaded = runpy.run_path(resume_ticket.__file__)
        self.assertIsNone(loaded['native_metrics'])
        self.assertEqual(loaded['ticket_position'](B, [A, B]), 2)
        self.assertTrue(loaded['eligible'](-9, B, [A, B], 0))

    def test_unsupported_input_is_an_error_without_native_call(self):
        cases = (
            (Text(A), [A], False), (None, [A], False), (1, [A], False), ([], [A], False),
            (A, (A,), False), (A, Items([A]), False), (A, None, False),
            (A, [Text(A)], False), (A, [A, 1], False), (A, [A, []], False),
            (A, [A, A], False), (A, [B, B], False),
            (A, [str(number) for number in range(9)], False),
            (A, [A], 1), (A, [A], None),
        )
        call, patched = native(return_value=1)
        with patched:
            for ticket, waiting, resume in cases:
                with self.subTest(ticket=ticket, waiting=waiting, resume=resume):
                    self.assertEqual(
                        resume_ticket.ticket_position(ticket, waiting, resume=resume), -1)
        call.assert_not_called()


class EligibleTest(unittest.TestCase):
    def test_reconnection_uses_resume_arguments(self):
        for ticket, found, mask in ((B, 2, 2), (D, 0, 0)):
            call, patched = native(return_value=found)
            with self.subTest(found=found), patched:
                self.assertIs(resume_ticket.eligible(-9, ticket, [A, B, C], 0), found > 0)
                call.assert_called_once_with(EXPORT, 1, -9, 0, 3, mask)

    def test_native_faults_do_not_change_eligibility(self):
        for options in FAULTS:
            _, patched = native(**options)
            with self.subTest(options=options), patched:
                self.assertIs(resume_ticket.eligible(-9, B, [A, B], 0), True)
                self.assertIs(resume_ticket.eligible(-9, D, [A, B], 0), False)

    def test_invalid_reconnections_are_rejected_before_native(self):
        nine = [digit * 64 for digit in '012345678']
        cases = (
            (0, A, [A], 0), (9, A, [A], 0), (-15, A, [A], 0),
            (-9.0, A, [A], 0), (None, A, [A], 0),
            (-9, A, [A], 1), (-9, A, [A], -1), (-9, A, [A], False), (-9, A, [A], None),
            (-9, 'A' * 64, ['A' * 64], 0), (-9, 'a' * 63, [A], 0),
            (-9, 'g' * 64, [A], 0), (-9, Text(A), [A], 0), (-9, None, [A], 0),
            (-9, A, [], 0), (-9, A, (A,), 0), (-9, A, Items([A]), 0),
            (-9, nine[0], nine, 0), (-9, A, [A, 'short'], 0),
            (-9, A, [A, Text(B)], 0), (-9, A, [A, A], 0), (-9, A, [A, B, B], 0),
        )
        call, patched = native(return_value=1)
        with patched:
            for case in cases:
                with self.subTest(case=case):
                    self.assertIs(resume_ticket.eligible(*case), False)
        call.assert_not_called()


class CancelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.scope = {'session': 'one'}
        self.events = []
        (self.parent/'plan.json').write_text(
            json.dumps({'plan': {}, 'scope': self.scope}), encoding='utf-8')
        self.write([A, B, C])
        patches = [mock.patch('session_scope.binding', self.binding)]
        patches += [mock.patch.object(addition_queue, name, value) for name, value in dict(
            locked=self.locked, load=self.load, persist=self.persist,
            current=lambda parent, snap: self.events.append('current'),
            publish=lambda parent, pending: self.events.append(('publish', list(pending))),
        ).items()]
        for patched in patches:
            patched.start()
            self.addCleanup(patched.stop)

    @contextmanager
    def locked(self, parent):
        self.events.append('lock')
        try:
            yield
        finally:
            self.events.append('unlock')

    def load(self, path):
        self.events.append(path.name)
        return json.loads(path.read_text(encoding='utf-8'))

    def persist(self, path, data):
        self.events.append('persist')
        path.write_text(json.dumps(data), encoding='utf-8')

    def binding(self, plan, parent):
        self.events.append('binding')
        return self.scope

    def write(self, pending):
        (self.parent/'extensions.json').write_text(
            json.dumps({'count': 2, 'waiting': pending}), encoding='utf-8')

    def stored(self):
        return json.loads((self.parent/'extensions.json').read_text(encoding='utf-8'))

    def test_cancel_removes_one_ticket_in_existing_order(self):
        call, patched = native(return_value=2)
        with patched:
            result = addition_queue.cancel(self.parent, B)
        self.assertEqual(result, {'state': 'withdrawn', 'ticket': B})
        call.assert_called_once_with(EXPORT, 0, 0, 0, 3, 2)
        self.assertEqual(self.stored(), {'count': 2, 'waiting': [A, C]})
        self.assertEqual(self.events, [
            'lock', 'plan.json', 'current', 'binding', 'extensions.json',
            'persist', ('publish', [A, C]), 'unlock'])

    def test_native_faults_still_remove_the_right_ticket(self):
        for options in FAULTS:
            self.write([A, B, C])
            _, patched = native(**options)
            with self.subTest(options=options), patched:
                addition_queue.cancel(self.parent, B)
                self.assertEqual(self.stored()['waiting'], [A, C])

    def test_absent_ticket_changes_nothing(self):
        for answer in (0, 1, None):
            self.events.clear()
            call, patched = native(return_value=answer)
            with self.subTest(answer=answer), patched:
                with self.assertRaisesRegex(Exception, 'not queued'):
                    addition_queue.cancel(self.parent, D)
                call.assert_called_once_with(EXPORT, 0, 0, 0, 3, 0)
                self.assertEqual(self.stored(), {'count': 2, 'waiting': [A, B, C]})
                self.assertEqual(self.events, [
                    'lock', 'plan.json', 'current', 'binding', 'extensions.json', 'unlock'])

    def test_changed_session_is_rejected_before_the_queue_is_read(self):
        self.scope = {'session': 'two'}
        call, patched = native(return_value=2)
        with patched, self.assertRaisesRegex(Exception, 'queue session changed'):
            addition_queue.cancel(self.parent, B)
        call.assert_not_called()
        self.assertNotIn('extensions.json', self.events)
        self.assertEqual(self.stored()['waiting'], [A, B, C])

    def test_unsupported_input_keeps_list_semantics(self):
        cases = (
            (Text(B), [A, B, C], [A, C]),
            (B, Items([A, B]), [A]),
            (A, [B, A, C, A], [B, C, A]),
            (B, [A, Text(B)], [A]),
        )
        for ticket, pending, expected in cases:
            call, patched = native(return_value=1)
            with self.subTest(ticket=ticket, pending=pending), patched, \
                    mock.patch.object(addition_queue, 'index', return_value=(2, pending)):
                result = addition_queue.cancel(self.parent, ticket)
                self.assertIs(result['ticket'], ticket)
                self.assertEqual(self.stored(), {'count': 2, 'waiting': expected})
                call.assert_not_called()

    def test_unsupported_absent_tickets_are_not_queued(self):
        call, patched = native(return_value=1)
        with patched:
            for ticket in (Text(D), None, 1, []):
                with self.subTest(ticket=ticket):
                    with self.assertRaisesRegex(Exception, 'not queued'):
                        addition_queue.cancel(self.parent, ticket)
        call.assert_not_called()
        self.assertNotIn('persist', self.events)
