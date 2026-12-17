"""Post-event recovery grace uses no real process signals or sleeps."""
import sys
import unittest
from pathlib import Path
from unittest import mock

_WAVE = Path(__file__).resolve().parents[3] / 'wave'
sys.path[:0] = [str(_WAVE)] + [
    str(path) for path in sorted(_WAVE.iterdir()) if path.is_dir()
]

import child_watch
import native_metrics

_NATIVE_CALL = native_metrics.call


class ChildReapTests(unittest.TestCase):
    def patch(self, target, **kwargs):
        patcher = mock.patch(target, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def setUp(self):
        self.folder = Path('/unused/wave-child-reap')
        self.held = {'children_remaining': True, 'receipt': 'held'}
        self.clear = {'children_remaining': False, 'receipt': 'clear'}
        self.recover = self.patch('recovery.recover', return_value=self.held)
        self.wait = self.patch('exit_notice.wait_exit')
        self.groups = self.patch('child_watch.groups', return_value=[101])
        self.exists = self.patch('child_watch.group_exists', return_value=True)
        self.pending = self.patch('child_watch.outstanding', return_value=True)
        self.sleep = self.patch('time.sleep')
        self.native = self.patch('native_metrics.call', return_value=None)
        self.patch('sys.platform', new='linux')

        def wait(leaders, pending):
            self.assertEqual(self.recover.call_count, 1)
            self.assertEqual(leaders, [101])
            self.assertTrue(pending())

        self.wait.side_effect = wait

    def test_transient_clear_on_linux_and_darwin(self):
        for platform in ('linux', 'darwin'):
            with self.subTest(platform=platform), mock.patch('sys.platform', platform):
                self.recover.reset_mock()
                self.wait.reset_mock()
                self.sleep.reset_mock()
                self.native.reset_mock()
                self.recover.side_effect = [
                    self.held, self.held, self.held, self.clear,
                ]
                self.native.side_effect = [10, 20]
                self.assertIs(child_watch.await_children(self.folder), self.clear)
                self.assertEqual(self.recover.call_args_list, [mock.call(self.folder)] * 4)
                self.wait.assert_called_once()
                self.assertEqual(self.sleep.call_args_list, [mock.call(.01), mock.call(.02)])
                self.assertEqual(self.native.call_args_list, [
                    mock.call('ccc_child_grace', 1, 1, 1, 0),
                    mock.call('ccc_child_grace', 1, 1, 1, 1),
                ])

    def test_initial_clear_returns_without_waiting(self):
        self.recover.return_value = self.clear
        self.assertIs(child_watch.await_children(self.folder), self.clear)
        self.recover.assert_called_once_with(self.folder)
        self.wait.assert_not_called()
        self.groups.assert_not_called()
        self.native.assert_not_called()
        self.sleep.assert_not_called()

    def test_second_recover_clear_needs_no_grace(self):
        self.recover.side_effect = [self.held, self.clear]
        self.assertIs(child_watch.await_children(self.folder), self.clear)
        self.assertEqual(self.recover.call_count, 2)
        self.wait.assert_called_once()
        self.native.assert_not_called()
        self.sleep.assert_not_called()

    def test_no_live_leaders_preserves_second_recovery(self):
        for groups, exists in (([], True), ([101], False)):
            with self.subTest(groups=groups, exists=exists):
                self.recover.reset_mock()
                self.wait.reset_mock()
                self.groups.return_value = groups
                self.exists.return_value = exists
                self.wait.side_effect = None
                self.assertIs(child_watch.await_children(self.folder), self.held)
                self.assertEqual(self.recover.call_count, 2)
                leaders, pending = self.wait.call_args.args
                self.assertEqual(leaders, [])
                self.assertTrue(pending())
                self.native.assert_not_called()
                self.sleep.assert_not_called()

    def test_persistent_children_stay_held_after_five_retries(self):
        for platform in ('linux', 'darwin'):
            with self.subTest(platform=platform), mock.patch('sys.platform', platform):
                self.recover.reset_mock()
                self.wait.reset_mock()
                self.sleep.reset_mock()
                self.native.reset_mock()
                original = self.held.copy()
                self.assertIs(child_watch.await_children(self.folder), self.held)
                self.assertEqual(self.held, original)
                self.assertEqual(self.recover.call_count, 7)
                self.wait.assert_called_once()
                self.assertEqual(self.sleep.call_args_list, [
                    mock.call(ms / 1000) for ms in (10, 20, 40, 80, 160)
                ])
                self.assertEqual(self.native.call_args_list, [
                    mock.call('ccc_child_grace', 1, 1, 1, index)
                    for index in range(5)
                ])

    def test_other_platform_has_no_grace(self):
        with mock.patch('sys.platform', 'win32'):
            self.assertIs(child_watch.await_children(self.folder), self.held)
        self.assertEqual(self.recover.call_count, 2)
        self.native.assert_called_once_with('ccc_child_grace', 0, 1, 1, 0)
        self.sleep.assert_not_called()

    def test_native_missing_symbol_is_optional(self):
        self.assertEqual(native_metrics._OPTIONAL_SCALAR_ARITY['ccc_child_grace'], 4)
        with mock.patch('native_metrics.call', _NATIVE_CALL):
            with mock.patch.object(native_metrics, '_load', return_value={}) as load:
                self.assertIsNone(native_metrics.call('ccc_child_grace', 1, 1, 1, 0))
                self.assertEqual(child_watch._child_grace(1, 1, 1, 0), 10)
                self.assertEqual(load.call_count, 2)

    def test_fallback_table_and_valid_native_results(self):
        delays = (10, 20, 40, 80, 160, 0)
        for platform in (0, 1):
            for leaders in (0, 1):
                for remaining in (0, 1):
                    for index, delay in enumerate(delays):
                        args = (platform, leaders, remaining, index)
                        expected = delay if all(args[:3]) else 0
                        with self.subTest(args=args):
                            self.native.return_value = None
                            self.assertEqual(child_watch._child_grace(*args), expected)
                            self.native.return_value = expected
                            self.assertEqual(child_watch._child_grace(*args), expected)
                            self.native.assert_called_with('ccc_child_grace', *args)

    def test_invalid_inputs_do_not_call_native(self):
        for position in range(4):
            invalid = (-1, 2, True, 1.0, None, '1') if position < 3 else (
                -1, 6, True, 1.0, None, '1', 2 ** 63,
            )
            for value in invalid:
                args = [0, 0, 0, 5]
                args[position] = value
                with self.subTest(args=args):
                    self.assertEqual(child_watch._child_grace(*args), -1)
        self.native.assert_not_called()

    def test_native_missing_invalid_mismatch_and_errors_use_fallback(self):
        for value in (None, -1, 0, 10, 160, True, 20.0, '20', 2 ** 80):
            with self.subTest(value=value):
                self.native.return_value = value
                self.assertEqual(child_watch._child_grace(1, 1, 1, 1), 20)
        for error in (ImportError('missing'), RuntimeError('native'), TypeError('bad')):
            with self.subTest(error=error):
                self.native.side_effect = error
                self.assertEqual(child_watch._child_grace(1, 1, 1, 1), 20)

    def test_native_interrupt_propagates(self):
        self.native.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            child_watch._child_grace(1, 1, 1, 0)

    def test_initial_recover_failure_propagates(self):
        self.recover.side_effect = RuntimeError('initial')
        with self.assertRaisesRegex(RuntimeError, 'initial'):
            child_watch.await_children(self.folder)
        self.wait.assert_not_called()
        self.sleep.assert_not_called()

    def test_wait_failure_propagates(self):
        self.wait.side_effect = OSError('wait')
        with self.assertRaisesRegex(OSError, 'wait'):
            child_watch.await_children(self.folder)
        self.assertEqual(self.recover.call_count, 1)
        self.sleep.assert_not_called()

    def test_second_recover_failure_propagates(self):
        self.recover.side_effect = [self.held, RuntimeError('second')]
        with self.assertRaisesRegex(RuntimeError, 'second'):
            child_watch.await_children(self.folder)
        self.assertEqual(self.recover.call_count, 2)
        self.sleep.assert_not_called()

    def test_retry_recover_failure_propagates(self):
        self.recover.side_effect = [self.held, self.held, RuntimeError('retry')]
        with self.assertRaisesRegex(RuntimeError, 'retry'):
            child_watch.await_children(self.folder)
        self.sleep.assert_called_once_with(.01)
        self.assertEqual(self.recover.call_count, 3)

    def test_sleep_failure_propagates(self):
        self.sleep.side_effect = RuntimeError('sleep')
        with self.assertRaisesRegex(RuntimeError, 'sleep'):
            child_watch.await_children(self.folder)
        self.assertEqual(self.recover.call_count, 2)


if __name__ == '__main__':
    unittest.main()
