import unittest
from unittest.mock import Mock, call, patch

import child_watch
import native_metrics


class NativeGroupTests(unittest.TestCase):
    def setUp(self):
        platform = patch.object(child_watch.sys, 'platform', 'linux')
        platform.start()
        self.addCleanup(platform.stop)

    def test_native_observation_avoids_python_probe(self):
        for platform in ('linux', 'darwin'):
            for result in (0, 1):
                with self.subTest(platform=platform, result=result):
                    with (
                        patch.object(child_watch.sys, 'platform', platform),
                        patch.object(native_metrics, 'call', return_value=result) as native,
                        patch.object(child_watch.os, 'killpg') as killpg,
                    ):
                        self.assertIs(child_watch.group_exists(42), bool(result))
                        native.assert_called_once_with('ccc_group_exists', 42)
                        killpg.assert_not_called()

    def test_invalid_native_results_fall_back(self):
        for result in (None, -1, 2, True, False, '1', 1.0):
            with self.subTest(result=result):
                with (
                    patch.object(native_metrics, 'call', return_value=result),
                    patch.object(child_watch.os, 'killpg') as killpg,
                ):
                    self.assertIs(child_watch.group_exists(42), True)
                    killpg.assert_called_once_with(42, 0)

    def test_native_exceptions_fall_back(self):
        for error in (ImportError('missing'), RuntimeError('failed'), OSError('failed')):
            with self.subTest(error=error):
                with (
                    patch.object(native_metrics, 'call', side_effect=error),
                    patch.object(child_watch.os, 'killpg', side_effect=ProcessLookupError),
                ):
                    self.assertIs(child_watch.group_exists(42), False)

    def test_fallback_preserves_signal_zero_results(self):
        for error, expected in ((None, True), (ProcessLookupError(), False),
                                (PermissionError(), True)):
            with self.subTest(error=error):
                with (
                    patch.object(native_metrics, 'call', return_value=None),
                    patch.object(child_watch.os, 'killpg', side_effect=error) as killpg,
                ):
                    self.assertIs(child_watch.group_exists(42), expected)
                    killpg.assert_called_once_with(42, 0)

    def test_fallback_propagates_other_errors(self):
        for error in (OSError('other'), TypeError('invalid'), OverflowError('large')):
            with self.subTest(error=error):
                with (
                    patch.object(native_metrics, 'call', return_value=-1),
                    patch.object(child_watch.os, 'killpg', side_effect=error),
                ):
                    with self.assertRaises(type(error)):
                        child_watch.group_exists(42)

    def test_unsupported_inputs_use_original_probe(self):
        for group in (-1, 0, 1, True, 2.0, '42', None, 2 ** 31, 2 ** 63):
            with self.subTest(group=group):
                with (
                    patch.object(native_metrics, 'call') as native,
                    patch.object(child_watch.os, 'killpg', side_effect=TypeError),
                ):
                    with self.assertRaises(TypeError):
                        child_watch.group_exists(group)
                    native.assert_not_called()

    def test_unsupported_platform_uses_original_probe(self):
        with (
            patch.object(child_watch.sys, 'platform', 'freebsd'),
            patch.object(native_metrics, 'call') as native,
            patch.object(child_watch.os, 'killpg') as killpg,
        ):
            self.assertIs(child_watch.group_exists(42), True)
            native.assert_not_called()
            killpg.assert_called_once_with(42, 0)

    def test_optional_scalar_dispatch(self):
        function = Mock(return_value=1)
        with patch.object(native_metrics, '_load', return_value={'ccc_group_exists': function}):
            self.assertEqual(native_metrics.call('ccc_group_exists', 42), 1)
            function.assert_called_once_with(42)
            function.reset_mock()
            for args in ((), (42, 0), (True,), ('42',), (2 ** 63,)):
                with self.subTest(args=args):
                    self.assertEqual(native_metrics.call('ccc_group_exists', *args), -1)
            function.assert_not_called()
        for functions in (None, {}):
            with patch.object(native_metrics, '_load', return_value=functions):
                self.assertIsNone(native_metrics.call('ccc_group_exists', 42))
        self.assertNotIn('ccc_group_exists', native_metrics._SCALAR_ARITY)
        self.assertEqual(native_metrics._OPTIONAL_SCALAR_ARITY['ccc_group_exists'], 1)

    def test_remaining_lease_short_circuits_group_probes(self):
        with (
            patch.object(child_watch, 'remaining', return_value=1),
            patch.object(child_watch, 'groups') as groups,
            patch.object(child_watch, 'group_exists') as probe,
        ):
            self.assertIs(child_watch.outstanding(object()), True)
            groups.assert_not_called()
            probe.assert_not_called()


class GroupRecoveryTests(unittest.TestCase):
    def run_recovery(self, states, residual, leaders=(42,)):
        folder = object()
        with (
            patch('recovery.recover', side_effect=states) as recover,
            patch('exit_notice.wait_exit') as wait_exit,
            patch.object(child_watch, 'groups', return_value=iter(leaders)),
            patch.object(child_watch, 'group_exists', return_value=True),
            patch.object(child_watch, 'outstanding', side_effect=residual) as outstanding,
            patch.object(child_watch, '_child_grace', side_effect=(10, 20, 40, 80, 160)) as grace,
            patch('time.sleep') as sleep,
        ):
            result = child_watch.await_children(folder)
        self.assertEqual(recover.call_args_list, [call(folder)] * recover.call_count)
        return result, recover, wait_exit, outstanding, grace, sleep

    def test_immediate_fresh_recovery_clears_without_delay(self):
        initial = {'children_remaining': True, 'receipt': 'initial'}
        stale = {'children_remaining': True, 'receipt': 'stale'}
        fresh = {'children_remaining': False, 'receipt': 'fresh'}
        result, recover, wait_exit, outstanding, grace, sleep = self.run_recovery(
            [initial, stale, fresh], [False],
        )
        self.assertIs(result, fresh)
        self.assertEqual(recover.call_count, 3)
        self.assertEqual(wait_exit.call_args.args[0], [42])
        self.assertEqual(outstanding.call_count, 1)
        grace.assert_not_called()
        sleep.assert_not_called()

    def test_stale_fresh_recovery_continues_bounded_grace(self):
        pending = {'children_remaining': True}
        clear = {'children_remaining': False, 'receipt': 'after-delay'}
        result, recover, _, outstanding, grace, sleep = self.run_recovery(
            [pending, pending, pending, clear], [False],
        )
        self.assertIs(result, clear)
        self.assertEqual(recover.call_count, 4)
        self.assertEqual(outstanding.call_count, 1)
        self.assertEqual(grace.call_count, 1)
        sleep.assert_called_once_with(0.01)

    def test_race_keeps_recovery_held_despite_empty_probes(self):
        pending = {'children_remaining': True, 'receipt': 'held'}
        result, recover, _, outstanding, grace, sleep = self.run_recovery(
            [pending] * 12, [False] * 5,
        )
        self.assertIs(result, pending)
        self.assertTrue(result['children_remaining'])
        self.assertEqual(recover.call_count, 12)
        self.assertEqual(outstanding.call_count, 5)
        self.assertEqual(grace.call_count, 5)
        self.assertEqual(sleep.call_args_list,
                         [call(delay) for delay in (0.01, 0.02, 0.04, 0.08, 0.16)])

    def test_residual_resources_preserve_original_grace(self):
        pending = {'children_remaining': True}
        result, recover, _, outstanding, grace, sleep = self.run_recovery(
            [pending] * 7, [True] * 5,
        )
        self.assertIs(result, pending)
        self.assertEqual(recover.call_count, 7)
        self.assertEqual(outstanding.call_count, 5)
        self.assertEqual(grace.call_count, 5)
        self.assertEqual(sleep.call_count, 5)

    def test_no_leaders_skip_grace(self):
        pending = {'children_remaining': True}
        result, recover, wait_exit, outstanding, grace, sleep = self.run_recovery(
            [pending, pending], [], leaders=(),
        )
        self.assertIs(result, pending)
        self.assertEqual(recover.call_count, 2)
        self.assertEqual(wait_exit.call_args.args[0], [])
        outstanding.assert_not_called()
        grace.assert_not_called()
        sleep.assert_not_called()

    def test_exit_event_recovery_clears_before_grace(self):
        pending = {'children_remaining': True}
        clear = {'children_remaining': False}
        result, recover, wait_exit, outstanding, grace, sleep = self.run_recovery(
            [pending, clear], [],
        )
        self.assertIs(result, clear)
        self.assertEqual(recover.call_count, 2)
        wait_exit.assert_called_once()
        outstanding.assert_not_called()
        grace.assert_not_called()
        sleep.assert_not_called()
