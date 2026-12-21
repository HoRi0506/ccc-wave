"""Direct inspect_gap regression checks; all filesystem and native calls are mocked."""
import builtins
import importlib
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


class IntSubclass(int):
    def __eq__(self, other):
        raise AssertionError('non-exact ints must not be compared')


class EqualityTrap:
    def __eq__(self, other):
        raise AssertionError('non-ints must not be compared')


class ReviewModeNativeTests(unittest.TestCase):
    def setUp(self):
        # Initialize the entry module before its helper to avoid circular imports.
        importlib.import_module('recovery')
        self.module = importlib.import_module('review_gap')
        self.folder = Path('/review-gap')
        self.snap = object()
        self.originals = object()
        self.reply = object()
        self.candidate = {'files': {'example.py': 'updated'}}
        self.events = []
        self.failures = {}
        self.present = set()
        self.answer = None
        self.native = ModuleType('native_metrics')
        self.native.call = Mock(side_effect=self._native_call)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(sys.modules, native_metrics=self.native))
        self.lexists = self.stack.enter_context(patch.object(
            self.module.os.path, 'lexists', side_effect=self._exists))
        self.load = self.stack.enter_context(patch.object(
            self.module, 'load', side_effect=self._load))
        self.validate = self.stack.enter_context(patch.object(
            self.module, 'validate', side_effect=self._validate))
        self.check = self.stack.enter_context(patch.object(
            self.module, 'check', side_effect=self._check))

    def _record(self, event):
        self.events.append(event)
        if event in self.failures:
            raise self.failures[event]

    def _exists(self, path):
        self._record('exists:' + path.name)
        return path.name in self.present

    def _load(self, path):
        self._record('load')
        return {'reply': self.reply}

    def _validate(self, reply, originals):
        self._record('validate')
        return self.candidate

    def _check(self, *args, **kwargs):
        self._record('check')

    def _native_call(self, name, state, evidence):
        self._record(('native', state, evidence))
        return self.answer

    def _configure(self, state, evidence, answer):
        rows = [('work', 1, None, 'anchor')]
        if state:
            rows.extend([('review', 1, None, 'passed'),
                         ('review', 1, None, 'anchor' if state == 1 else 'passed')])
        self.frame = {'rows': rows, 'calls': object()}
        self.answer = answer
        self.present = {'review-1.json'} if evidence else set()
        self.events.clear()
        self.failures.clear()
        for mock in (self.lexists, self.load, self.validate, self.check, self.native.call):
            mock.reset_mock()

    def _inspect(self):
        return self.module.inspect_gap(
            self.folder, self.snap, self.originals, self.frame)

    def _assert_path(self, state, evidence, native_called=True):
        if state == 1 and not evidence:
            with self.assertRaisesRegex(
                    ValueError, '^review outcome unknown; automatic retry blocked$'):
                self._inspect()
        else:
            result = self._inspect()
            if state == 2:
                self.assertIsNone(result)
            else:
                self.assertEqual(result[0], 'saved' if state else 'unsent')
                self.assertIs(result[1], self.candidate)
        expected = []
        if state != 2:
            expected.extend('exists:' + name for name in (
                'result.json', 'testing.json', 'checks.json', 'integrated.json'))
            expected.extend(['load', 'validate'])
            self.load.assert_called_once_with(self.folder/'work-1.json')
            self.validate.assert_called_once_with(self.reply, self.originals)
            if state == 1:
                expected.append('exists:review-1.json')
        else:
            self.load.assert_not_called()
            self.validate.assert_not_called()
            self.lexists.assert_not_called()
        native_evidence = evidence if state == 1 else 0
        if native_called:
            expected.append(('native', state, native_evidence))
            self.native.call.assert_called_once_with(
                'ccc_review_mode', state, native_evidence)
        else:
            self.native.call.assert_not_called()
        if state == 0 or (state == 1 and evidence):
            expected.append('check')
            self.check.assert_called_once_with(
                self.folder, self.snap, self.originals, self.candidate,
                self.frame['calls'], True, review_gap='saved' if state else 'unsent')
        else:
            self.check.assert_not_called()
        self.assertEqual(self.events, expected)

    def test_four_paths_preserve_arguments_and_order(self):
        for state, evidence, answer in ((0, 0, 1), (1, 1, 2), (1, 0, 3), (2, 0, 0)):
            with self.subTest(state=state, evidence=evidence):
                self._configure(state, evidence, answer)
                if state != 1:
                    self.present.update(('review-1.json',))
                if state == 2:
                    self.present.add('result.json')
                self._assert_path(state, evidence)

    def test_empty_rows_are_unsent(self):
        self._configure(0, 0, 1)
        self.frame['rows'] = []
        self._assert_path(0, 0)

    def test_untrusted_native_results_preserve_python_decisions(self):
        answers = (None, False, True, -1, 0, 1, 2, 3, 4, 0.0, 1.0, 2.0,
                   3.0, '2', IntSubclass(2), EqualityTrap())
        for state, evidence in ((0, 0), (1, 1), (1, 0), (2, 0)):
            for index, answer in enumerate(answers):
                with self.subTest(state=state, evidence=evidence, answer=index):
                    self._configure(state, evidence, answer)
                    self._assert_path(state, evidence)

    def test_native_call_exceptions_preserve_python_decisions(self):
        for state, evidence in ((0, 0), (1, 1), (1, 0), (2, 0)):
            for error in (RuntimeError('native'), OSError('native'), AttributeError('call')):
                with self.subTest(state=state, evidence=evidence, error=type(error)):
                    self._configure(state, evidence, None)
                    self.failures[('native', state, evidence)] = error
                    self._assert_path(state, evidence)

    def test_missing_import_or_call_preserves_python_decisions(self):
        for module in (None, ModuleType('native_metrics')):
            for state, evidence in ((0, 0), (1, 1), (1, 0), (2, 0)):
                with self.subTest(missing_module=module is None, state=state, evidence=evidence):
                    self._configure(state, evidence, None)
                    with patch.dict(sys.modules, native_metrics=module):
                        self._assert_path(state, evidence, native_called=False)

    def test_import_initialization_exception_preserves_python_decisions(self):
        original_import = builtins.__import__

        def failing_import(name, *args, **kwargs):
            if name == 'native_metrics':
                raise RuntimeError('initialization failed')
            return original_import(name, *args, **kwargs)

        for state, evidence in ((0, 0), (1, 1), (1, 0), (2, 0)):
            with self.subTest(state=state, evidence=evidence):
                self._configure(state, evidence, None)
                with patch.object(builtins, '__import__', side_effect=failing_import):
                    self._assert_path(state, evidence, native_called=False)

    def test_later_evidence_stops_before_candidate_or_native(self):
        names = ('result.json', 'testing.json', 'checks.json', 'integrated.json')
        for state in (0, 1):
            for index, name in enumerate(names):
                with self.subTest(state=state, name=name):
                    self._configure(state, 1, 2)
                    self.present.add(name)
                    with self.assertRaisesRegex(ValueError, '^unexpected later evidence$'):
                        self._inspect()
                    self.assertEqual(self.events, ['exists:' + n for n in names[:index + 1]])
                    self.load.assert_not_called()
                    self.validate.assert_not_called()
                    self.native.call.assert_not_called()
                    self.check.assert_not_called()

    def test_existing_operation_exceptions_propagate_unchanged(self):
        for event in ('exists:result.json', 'load', 'validate',
                      'exists:review-1.json', 'check'):
            with self.subTest(event=event):
                self._configure(1, 1, 2)
                error = OSError(event)
                self.failures[event] = error
                with self.assertRaises(OSError) as caught:
                    self._inspect()
                self.assertIs(caught.exception, error)
                self.assertEqual(self.events[-1], event)
                if event != 'check':
                    self.native.call.assert_not_called()
                    self.check.assert_not_called()
                else:
                    self.native.call.assert_called_once_with('ccc_review_mode', 1, 1)

    def test_native_base_exception_is_not_suppressed(self):
        self._configure(0, 0, None)
        error = KeyboardInterrupt()
        self.failures[('native', 0, 0)] = error
        with self.assertRaises(KeyboardInterrupt) as caught:
            self._inspect()
        self.assertIs(caught.exception, error)
        self.check.assert_not_called()
