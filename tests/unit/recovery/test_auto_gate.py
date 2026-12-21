"""Recovery gate checks. Every collaborator is mocked; no process is controlled."""
import contextlib
import importlib.util
import itertools
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

import auto_recovery

MISSING = object()
KEYS = ('reason', 'children_remaining', 'next_run', 'addition_hold')
REFUSED = 'provider still running or exit not confirmed'


class IntSubclass(int):
    pass


class Watched(dict):
    """Record which keys are consulted, in order."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seen = []

    def __contains__(self, key):
        self.seen.append(key)
        return super().__contains__(key)

    def __getitem__(self, key):
        self.seen.append(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.seen.append(key)
        return super().get(key, default)


def old_gate(held, transfer):
    """The two original inline conditions, kept independent of the helper."""
    if 'addition_hold' in held and not transfer:
        return 2
    return int(bool(held.get('reason') == 'runner_exit'
                    and held.get('children_remaining') is False
                    and ('next_run' in held or transfer)))


def old_flags(held, transfer):
    head = (int('addition_hold' in held), int(transfer))
    if head == (1, 0) or held.get('reason') != 'runner_exit':
        return head + (0, 0, 0)
    if held.get('children_remaining') is not False:
        return head + (1, 0, 0)
    return head + (1, 1, int('next_run' in held))


def states():
    """Yield all 192 combinations; next_run is None because presence matters, not truth."""
    for *values, transfer in itertools.product(
            (MISSING, 'runner_exit', 'other', None), (MISSING, False, True, 0, None, ''),
            (MISSING, None), (MISSING, {'admitted': False}), (False, True)):
        yield {key: value for key, value in zip(KEYS, values) if value is not MISSING}, transfer


def load_with(native):
    """Load a separate copy of the module against a given native_metrics."""
    spec = importlib.util.spec_from_file_location('auto_recovery_copy', auto_recovery.__file__)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {'native_metrics': native}):
        spec.loader.exec_module(module)
    return module


class GateTests(unittest.TestCase):
    def test_all_states_and_call_arguments(self):
        for held, transfer in states():
            with self.subTest(held=held, transfer=transfer):
                expected = old_gate(held, transfer)
                call = mock.Mock(return_value=expected)
                with mock.patch.object(auto_recovery, '_native_call', call):
                    actual = auto_recovery._recovery_gate(held, transfer)
                self.assertIs(type(actual), int)
                self.assertEqual(actual, expected)
                call.assert_called_once_with('ccc_recovery_gate', *old_flags(held, transfer))
                self.assertTrue(all(type(flag) is int for flag in call.call_args[0][1:]))

    def test_wrong_answers_never_change_any_state(self):
        answers = (None, True, False, -1, 0, 1, 2, 3, 1.0, '1', IntSubclass(1), object())
        for held, transfer in states():
            for answer in answers:
                with self.subTest(held=held, transfer=transfer, answer=answer):
                    with mock.patch.object(auto_recovery, '_native_call', return_value=answer):
                        actual = auto_recovery._recovery_gate(held, transfer)
                    self.assertIs(type(actual), int)
                    self.assertEqual(actual, old_gate(held, transfer))

    def test_missing_or_failing_native_keeps_python_result(self):
        for held, transfer in states():
            expected = old_gate(held, transfer)
            with mock.patch.object(auto_recovery, '_native_call', None):
                self.assertEqual(auto_recovery._recovery_gate(held, transfer), expected)
            for error in (RuntimeError, OSError, TypeError, AttributeError):
                with mock.patch.object(auto_recovery, '_native_call', side_effect=error) as call:
                    self.assertEqual(auto_recovery._recovery_gate(held, transfer), expected)
                self.assertEqual(call.call_count, 1)

    def test_interrupt_propagates(self):
        with mock.patch.object(auto_recovery, '_native_call', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                auto_recovery._recovery_gate({}, False)

    def test_import_failures_keep_python_result(self):
        def broken_attribute(name):
            raise OSError('library unavailable')

        broken = types.ModuleType('native_metrics')
        broken.__getattr__ = broken_attribute
        for native in (None, types.ModuleType('native_metrics'), broken):
            module = load_with(native)
            self.assertIsNone(module._native_call)
            for held, transfer in states():
                self.assertEqual(module._recovery_gate(held, transfer), old_gate(held, transfer))

    def test_short_circuit_order(self):
        full = {'reason': 'runner_exit', 'children_remaining': False, 'next_run': 'x'}
        order = ['addition_hold', 'reason', 'children_remaining', 'next_run']
        cases = ((dict(full, addition_hold={}), False, 1),
                 (dict(full, reason='other'), False, 2),
                 (dict(full, children_remaining=True), False, 3),
                 (dict(full, children_remaining=0), True, 3),
                 (full, False, 4),
                 (dict(full, addition_hold={}), True, 4))
        for values, transfer, count in cases:
            with self.subTest(values=values, transfer=transfer):
                held = Watched(values)
                with mock.patch.object(auto_recovery, '_native_call', None):
                    auto_recovery._recovery_gate(held, transfer)
                self.assertEqual(held.seen, order[:count])

    def test_real_export_on_reachable_states(self):
        native = auto_recovery._native_call
        if native is None or native('ccc_recovery_gate', 0, 0, 0, 0, 0) is None:
            self.skipTest('ccc_recovery_gate export unavailable')
        for held, transfer in states():
            with self.subTest(held=held, transfer=transfer):
                actual = native('ccc_recovery_gate', *old_flags(held, transfer))
                self.assertIs(type(actual), int)
                self.assertEqual(actual, old_gate(held, transfer))


class ResumeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.draft = {'sha256': 'table'}
        previous = {'assignment': {'source': 'source', 'draft': self.draft},
                    'plan': {'mode': 'code'}, 'roles': [1, 2]}
        self.await_children = mock.Mock()
        self.ready = mock.Mock(return_value={'run': str(self.folder/'next'), 'head': 'new'})
        self.go = mock.Mock(return_value={'state': 'done'})
        self.eligible = mock.Mock(return_value=[])
        fakes = {
            'child_watch': dict(await_children=self.await_children),
            'flow': dict(bound=mock.Mock(return_value=(previous, None)),
                         go=self.go, ready=self.ready),
            'runner_state': dict(marker=mock.Mock(
                return_value={'head': 'head', 'phase': 'go', 'pid': 7})),
            'queue_handoff': dict(eligible_queue=self.eligible, dispatch_next=mock.Mock()),
            'completion': dict(locked=lambda folder: contextlib.nullcontext()),
        }
        modules = {name: types.SimpleNamespace(**names) for name, names in fakes.items()}
        for patch in (mock.patch.dict(sys.modules, modules),
                      mock.patch.object(auto_recovery, 'load', return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def resume(self, held, answer=None):
        self.await_children.return_value = held
        with mock.patch.object(auto_recovery, '_native_call', return_value=answer) as call:
            try:
                return auto_recovery.resume(self.folder, 'head', 7)
            finally:
                self.calls = call.call_count

    def assert_not_started(self):
        self.ready.assert_not_called()
        self.go.assert_not_called()

    def test_proceeds_once_with_unchanged_approval(self):
        result = self.resume({'reason': 'runner_exit', 'children_remaining': False,
                              'next_run': 'x'}, 1)
        self.assertEqual(result, dict(state='done', head='new', run=str(self.folder/'next'),
                                      recovered_from=1, restored_queue=0))
        self.assertEqual(self.calls, 1)
        self.ready.assert_called_once_with('source', self.folder, revised=True,
                                           assignment=(self.draft, 'table'),
                                           recovery_head='head')
        self.go.assert_called_once_with(self.folder/'next', 'new')

    def test_false_permission_cannot_start_a_run(self):
        good = {'reason': 'runner_exit', 'children_remaining': False, 'next_run': 'x'}
        cases = [dict(good, children_remaining=value) for value in (True, 0, None)]
        cases += [dict(good, reason='other'), {'reason': 'runner_exit', 'next_run': 'x'},
                  {'reason': 'runner_exit', 'children_remaining': False}, {}]
        for held in cases:
            with self.subTest(held=held):
                with self.assertRaisesRegex(Exception, REFUSED):
                    self.resume(held, 1)
                self.assertEqual(self.calls, 1)
                self.assert_not_started()

    def test_additions_hold_before_exit_evidence(self):
        for admitted, error in ((True, None), (False, None), (False, ValueError)):
            self.eligible.side_effect = error
            hold = {'admitted': admitted}
            with self.subTest(admitted=admitted, error=error):
                self.assertEqual(self.resume({'addition_hold': hold}, 1),
                                 dict(state='anchor', reason='additional_assignments',
                                      addition_hold=hold))
                self.assert_not_started()
        self.assertEqual(self.eligible.call_count, 2)

    def test_transfer_replaces_next_run_but_not_exit_evidence(self):
        self.eligible.return_value = ['queued']
        held = {'addition_hold': {'admitted': False}, 'reason': 'runner_exit',
                'children_remaining': True}
        with self.assertRaisesRegex(Exception, REFUSED):
            self.resume(held, 1)
        self.assert_not_started()
        self.assertEqual(self.resume(dict(held, children_remaining=False), 1)['state'], 'done')
        self.go.assert_called_once()

    def test_stop_is_checked_before_waiting_or_gating(self):
        (self.folder/'STOP').touch()
        with self.assertRaisesRegex(Exception, 'stopped, already advanced'):
            self.resume({}, 1)
        self.await_children.assert_not_called()
        self.assertEqual(self.calls, 0)
        self.assert_not_started()
