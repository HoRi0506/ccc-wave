"""Runner status keeps host decisions, probe order and errors around native calls.

Every process, lock and kqueue operation is mocked, so this also runs on Linux.
"""
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import runner_state as state

FOLDER = Path('unused-runner-folder')
RECORD = dict(pid=4321, head='head', phase='go')
CHANGED = dict(RECORD, pid=4322)
WATCH = object()
MARK, BUSY = call.marker(FOLDER), call.busy(FOLDER)
REGISTER = [call.kevent(4321, filter=1, flags=6, fflags=8), call.control([WATCH], 0, 0)]

# name, marker answers, busy answers, native arguments, native code, state
CASES = (
    ('absent', [None], [], (0, 0, 0), 0, 'idle'),
    ('held', [RECORD], [True], (1, 1, 0), 1, 'running'),
    ('abandoned', [RECORD, dict(RECORD)], [False], (1, 0, 1), 2, 'interrupted'),
    ('vanished', [RECORD, None], [False], (1, 0, 0), 0, 'idle'),
    ('changed', [RECORD, CHANGED], [False], (1, 0, 0), 0, 'idle'),
)


class Integer(int):
    pass


def native_status(name, present, held, same):
    table = {(0, 0, 0): 0, (1, 1, 0): 1, (1, 0, 1): 2, (1, 0, 0): 0}
    return table[present, held, same]


def native(args):
    return call.native('ccc_runner_status', *args)


def trace(markers, held, answer=native_status, queued=False, control=None, kevent=None):
    """Return the result or raised exception, plus every probe in order."""
    probes = Mock()
    probes.marker.side_effect = list(markers)
    probes.busy.side_effect = list(held)
    probes.native.side_effect = answer
    probes.kevent.return_value = WATCH
    probes.kevent.side_effect = kevent
    probes.control.side_effect = control
    kernel = SimpleNamespace(kevent=probes.kevent, KQ_FILTER_PROC=1, KQ_EV_ADD=2,
                             KQ_EV_ONESHOT=4, KQ_NOTE_EXIT=8)
    queue = SimpleNamespace(control=probes.control) if queued else None
    with patch.multiple(state, marker=probes.marker, busy=probes.busy,
                        select=kernel, _native_call=probes.native):
        try:
            result = state.observe(FOLDER, queue)
        except Exception as error:
            result = error
    return result, probes.mock_calls


def probes_for(name, queued=False):
    if name == 'absent':
        return [MARK]
    calls = [MARK] + (REGISTER if queued else []) + [BUSY]
    return calls if name == 'held' else calls + [MARK]


class RunnerStatusTest(unittest.TestCase):
    def test_states_order_and_single_native_call(self):
        for name, markers, held, args, _, expected in CASES:
            for queued in (False, True):
                with self.subTest(name=name, queued=queued):
                    result, calls = trace(markers, held, queued=queued)
                    self.assertIs(type(result), str)
                    self.assertEqual(result, expected)
                    self.assertEqual(calls, probes_for(name, queued) + [native(args)])
                    self.assertTrue(all(type(v) is int for v in calls[-1].args[1:]))

    def test_wrong_native_answers_never_change_the_state(self):
        faults = [None, True, False, 0.0, 1.0, 2.0, '0', '1', '2', b'1', [], object(),
                  Integer(0), Integer(1), Integer(2), 0, 1, 2, 3, -1, 255, 1 << 100]
        for name, markers, held, args, _, expected in CASES:
            for fault in faults:
                with self.subTest(name=name, fault=fault):
                    result, calls = trace(markers, held, lambda *a: fault)
                    self.assertEqual(result, expected)
                    self.assertEqual(calls, probes_for(name) + [native(args)])

    def test_native_exceptions_use_the_host_decision_without_retry(self):
        for error in (AttributeError('missing export'), OSError('load failed'),
                      RuntimeError('unavailable'), TypeError('bad ABI'),
                      ProcessLookupError('native'), ValueError('native')):
            for name, markers, held, args, _, expected in CASES:
                with self.subTest(name=name, error=error):
                    result, calls = trace(markers, held, error, queued=True)
                    self.assertEqual(result, expected)
                    self.assertEqual(calls, probes_for(name, True) + [native(args)])

    def test_native_interrupt_is_not_swallowed(self):
        with self.assertRaises(KeyboardInterrupt):
            trace([None], [], KeyboardInterrupt())

    def test_status_accepts_the_matching_code(self):
        for name, _, _, args, code, expected in CASES:
            with self.subTest(name=name), patch.object(
                    state, '_native_call', return_value=code) as spy:
                self.assertEqual(state._status(code, *args), expected)
                spy.assert_called_once_with('ccc_runner_status', *args)

    def test_missing_native_module(self):
        with patch.dict(sys.modules, {'native_metrics': None}):
            loaded = runpy.run_path(state.__file__)
        self.assertIsNone(loaded['_native_call'])
        observe = loaded['observe']
        for name, markers, held, _, _, expected in CASES:
            fakes = dict(marker=Mock(side_effect=list(markers)),
                         busy=Mock(side_effect=list(held)))
            with self.subTest(name=name), patch.dict(observe.__globals__, fakes):
                self.assertEqual(observe(FOLDER), expected)
                self.assertEqual(fakes['marker'].call_count, len(markers))
                self.assertEqual(fakes['busy'].call_count, len(held))

    def test_registration_error_rechecks_before_deciding(self):
        # name, marker answers, busy answers, probes after registration, args, state
        cases = (
            ('released', [RECORD, RECORD], [False, False],
             [BUSY, BUSY, MARK], (1, 0, 1), 'interrupted'),
            ('released and gone', [RECORD, None], [False, False],
             [BUSY, BUSY, MARK], (1, 0, 0), 'idle'),
            ('acquired later', [RECORD], [False, True],
             [BUSY, BUSY], (1, 1, 0), 'running'),
            ('replaced and held', [RECORD, CHANGED], [True, True],
             [BUSY, MARK, BUSY], (1, 1, 0), 'running'),
            ('gone then released', [RECORD, None, None], [True, False],
             [BUSY, MARK, BUSY, MARK], (1, 0, 0), 'idle'),
            ('changed then restored', [RECORD, CHANGED, RECORD], [True, False],
             [BUSY, MARK, BUSY, MARK], (1, 0, 1), 'interrupted'),
        )
        for error in (ProcessLookupError('gone'), PermissionError('denied')):
            for name, markers, held, probes, args, expected in cases:
                with self.subTest(name=name, error=error):
                    result, calls = trace(markers, held, queued=True, control=error)
                    self.assertEqual(result, expected)
                    self.assertEqual(calls, [MARK] + REGISTER + probes + [native(args)])

    def test_unobservable_active_runner_raises_before_native(self):
        for error in (ProcessLookupError('gone'), PermissionError('denied')):
            with self.subTest(error=error):
                result, calls = trace([RECORD, dict(RECORD)], [True],
                                      queued=True, control=error)
                self.assertIs(type(result), ValueError)
                self.assertEqual(str(result), 'cannot observe active runner')
                self.assertEqual(calls, [MARK] + REGISTER + [BUSY, MARK])

    def test_probe_errors_propagate_without_native(self):
        error = OSError('probe failed')
        lookup = ProcessLookupError('event construction')
        cases = (
            ('marker', dict(markers=[error], held=[]), error, [MARK]),
            ('busy', dict(markers=[RECORD], held=[error]), error, [MARK, BUSY]),
            ('second marker', dict(markers=[RECORD, error], held=[False]), error,
             [MARK, BUSY, MARK]),
            ('control', dict(markers=[RECORD], held=[], queued=True, control=error),
             error, [MARK] + REGISTER),
            ('kevent', dict(markers=[RECORD], held=[], queued=True, kevent=lookup),
             lookup, [MARK] + REGISTER[:1]),
        )
        for name, setup, expected, probes in cases:
            with self.subTest(name=name):
                result, calls = trace(**setup)
                self.assertIs(result, expected)
                self.assertEqual(calls, probes)

    def test_marker_file_absent_vanishing_and_malformed(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / state.MARKER
            with patch.object(state, '_native_call', side_effect=native_status) as spy, \
                    patch.object(state, 'busy') as busy:
                self.assertEqual(state.observe(folder), 'idle')
                spy.assert_called_once_with('ccc_runner_status', 0, 0, 0)
                spy.reset_mock()

                def vanish(target):
                    target.unlink()
                    raise FileNotFoundError(str(target))

                path.touch()
                with patch.object(state, 'load', side_effect=vanish):
                    self.assertEqual(state.observe(folder), 'idle')
                spy.assert_called_once_with('ccc_runner_status', 0, 0, 0)
                spy.reset_mock()

                path.touch()
                malformed = ValueError('malformed')
                with patch.object(state, 'load', side_effect=malformed):
                    with self.assertRaises(ValueError) as caught:
                        state.observe(folder)
                self.assertIs(caught.exception, malformed)
                spy.assert_not_called()
                busy.assert_not_called()


if __name__ == '__main__':
    unittest.main()
