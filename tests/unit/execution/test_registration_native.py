"""Direct queue_cleanup.candidate checks; filesystem, process and native calls are mocked."""
import builtins
import importlib
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

GENERATION = '0123456789abcdef' * 2
PID = 4242
# (watch.json present, watcher recorded, removable)
CASES = tuple((w, r, e) for w in (0, 1) for r in (0, 1) for e in (0, 1))


class IntSubclass(int):
    def __eq__(self, other):
        raise AssertionError('non-exact ints must not be compared')


class EqualityTrap:
    def __eq__(self, other):
        raise AssertionError('non-ints must not be compared')


class RegistrationNativeTests(unittest.TestCase):
    def setUp(self):
        # Initialize the entry module first to avoid circular imports.
        importlib.import_module('recovery')
        self.module = importlib.import_module('queue_cleanup')
        self.real_active = self.module.watcher_active
        self.parent = Path('/registration')
        self.pending = ['ticket']
        self.native = ModuleType('native_metrics')
        self.native.call = Mock(side_effect=self._native_call)
        self._start(patch.dict(sys.modules, native_metrics=self.native))
        self.state = self._start(patch.object(
            self.module, 'state', side_effect=self._state))
        self._start(patch.object(self.module, 'load', side_effect=self._load))
        self.active = self._start(patch.object(
            self.module, 'watcher_active', side_effect=self._active))
        self.removable = self._start(patch.object(
            self.module, 'removable', side_effect=self._removable))
        self._configure(1, 1, 1, 1)

    def _start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def _configure(self, watched, recorded, removable, answer):
        self.status = 'recoverable'
        self.record = {'generation': GENERATION, 'watcher': PID if recorded else None}
        self.watch = {'watch': 'present'} if watched else None
        self.is_active = object()
        self.removable_result = removable
        self.answer = answer
        self.events = []
        self.failures = {}
        for mock in (self.state, self.active, self.removable, self.native.call):
            mock.reset_mock()

    def _event(self, name):
        self.events.append(name)
        if name in self.failures:
            raise self.failures[name]

    def _state(self, *args):
        self._event('state')
        return self.status

    def _load(self, path):
        self.assertEqual(path.parent, self.parent/'.queue-ticket')
        self._event(path.name)
        return {'registration.json': self.record, 'watch.json': self.watch}[path.name]

    def _active(self, pid):
        self._event('active')
        return self.is_active

    def _removable(self, status, active):
        self._event('removable')
        return self.removable_result

    def _native_call(self, name, *flags):
        self.assertTrue(all(type(flag) is int and flag in (0, 1) for flag in flags))
        self._event('native')
        return self.answer

    def _candidate(self):
        return self.module.candidate(self.parent, 'ticket', 'head', self.pending)

    def _assert_case(self, watched, recorded, removable, native_called=True):
        result = self._candidate()
        matched = watched == recorded
        if matched and removable:
            self.assertIs(result, self.record['generation'])
        else:
            self.assertIsNone(result)
        self.state.assert_called_once_with(self.parent, 'ticket', 'head', self.pending)
        expected = ['state', 'registration.json', 'watch.json']
        if matched:
            expected.extend(['active', 'removable'])
            self.active.assert_called_once_with(self.record['watcher'])
            self.removable.assert_called_once_with('recoverable', self.is_active)
        else:
            self.active.assert_not_called()
            self.removable.assert_not_called()
        if native_called:
            expected.append('native')
            self.native.call.assert_called_once_with(
                'ccc_registration', watched, recorded, int(matched and bool(removable)))
        else:
            self.native.call.assert_not_called()
        self.assertEqual(self.events, expected)

    def test_truth_table_preserves_arguments_order_and_short_circuit(self):
        for case in CASES:
            with self.subTest(case=case):
                self._configure(*case, int(case[0] == case[1] and case[2]))
                self._assert_case(*case)

    def test_removable_truthiness_becomes_a_flag(self):
        for value in (True, False, 'yes', '', None, [], [0], 7):
            with self.subTest(value=value):
                self._configure(1, 1, value, int(bool(value)))
                self._assert_case(1, 1, value)

    def test_falsy_watch_content_still_counts_as_present(self):
        for content in ({}, [], '', 0, False):
            with self.subTest(content=content):
                self._configure(1, 1, 1, 1)
                self.watch = content
                self._assert_case(1, 1, 1)

    def test_watcher_activity_controls_recovery(self):
        rows = ((None, None, True), (PID, ProcessLookupError(), True),
                (PID, None, False), (PID, PermissionError(), False),
                (True, None, False), (1, None, False), (2147483648, None, False),
                ('4242', None, False))
        for pid, error, recovered in rows:
            with self.subTest(pid=pid, error=type(error)):
                self._configure(int(pid is not None), 1, 1, int(recovered))
                self.record['watcher'] = pid
                with patch.object(self.module, 'watcher_active', self.real_active), \
                        patch.object(self.module, 'removable',
                                     side_effect=lambda status, active: not active), \
                        patch.object(self.module.os, 'kill', side_effect=error) as kill:
                    result = self._candidate()
                self.assertEqual(result, GENERATION if recovered else None)
                if type(pid) is int and pid == PID:
                    kill.assert_called_once_with(PID, 0)
                else:
                    kill.assert_not_called()
                present = int(pid is not None)
                self.native.call.assert_called_once_with(
                    'ccc_registration', present, present, int(recovered))

    def test_other_status_stops_before_loading(self):
        for status in ('active', 'waiting', '', None):
            with self.subTest(status=status):
                self._configure(1, 1, 1, 1)
                self.status = status
                self.assertIsNone(self._candidate())
                self.assertEqual(self.events, ['state'])

    def test_invalid_registration_stops_before_watch_or_native(self):
        records = [None, [], 'text', {}]
        records.extend({'generation': value, 'watcher': PID} for value in (
            None, 1, b'a' * 32, '', 'a' * 31, 'a' * 33, 'A' * 32, 'g' * 32,
            GENERATION + chr(10)))
        for record in records:
            with self.subTest(record=record):
                self._configure(1, 1, 1, 1)
                self.record = record
                self.assertIsNone(self._candidate())
                self.assertEqual(self.events, ['state', 'registration.json'])

    def test_missing_watcher_key_is_not_recovered(self):
        for watched in (0, 1):
            with self.subTest(watched=watched):
                self._configure(watched, 1, 1, 1)
                del self.record['watcher']
                self.assertIsNone(self._candidate())
                self.assertEqual(self.events, ['state', 'registration.json', 'watch.json'])

    def test_untrusted_native_results_preserve_python_decisions(self):
        answers = (None, False, True, -1, 0, 1, 2, 0.0, 1.0, '1',
                   IntSubclass(0), IntSubclass(1), EqualityTrap())
        for case in CASES:
            for index, answer in enumerate(answers):
                with self.subTest(case=case, answer=index):
                    self._configure(*case, answer)
                    self._assert_case(*case)

    def test_native_exceptions_preserve_python_decisions(self):
        # OSError, ValueError and KeyError must not reach candidate's own handler.
        for case in CASES:
            for kind in (RuntimeError, OSError, ValueError, KeyError, AttributeError):
                with self.subTest(case=case, kind=kind):
                    self._configure(*case, None)
                    self.failures['native'] = kind('native')
                    self._assert_case(*case)

    def test_missing_import_or_call_preserves_python_decisions(self):
        for module in (None, ModuleType('native_metrics')):
            for case in CASES:
                with self.subTest(missing_module=module is None, case=case):
                    self._configure(*case, None)
                    with patch.dict(sys.modules, native_metrics=module):
                        self._assert_case(*case, native_called=False)

    def test_import_initialization_exception_preserves_python_decisions(self):
        original_import = builtins.__import__

        def failing_import(name, *args, **kwargs):
            if name == 'native_metrics':
                raise RuntimeError('initialization failed')
            return original_import(name, *args, **kwargs)

        for case in CASES:
            with self.subTest(case=case):
                self._configure(*case, None)
                with patch.object(builtins, '__import__', side_effect=failing_import):
                    self._assert_case(*case, native_called=False)

    def test_existing_operation_exceptions_keep_their_handling(self):
        for event in ('state', 'registration.json', 'watch.json', 'active', 'removable'):
            for kind in (OSError, ValueError, KeyError, RuntimeError):
                with self.subTest(event=event, kind=kind):
                    self._configure(1, 1, 1, 1)
                    error = kind(event)
                    self.failures[event] = error
                    if event == 'state' or kind is RuntimeError:
                        with self.assertRaises(kind) as caught:
                            self._candidate()
                        self.assertIs(caught.exception, error)
                    else:
                        self.assertIsNone(self._candidate())
                    self.assertEqual(self.events[-1], event)
                    self.native.call.assert_not_called()

    def test_native_base_exception_is_not_suppressed(self):
        error = KeyboardInterrupt()
        self.failures['native'] = error
        with self.assertRaises(KeyboardInterrupt) as caught:
            self._candidate()
        self.assertIs(caught.exception, error)
