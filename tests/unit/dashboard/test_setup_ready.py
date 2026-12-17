"""Readiness decisions without account calls, native loading, or viewer access."""
from contextlib import ExitStack, redirect_stderr
import io
from itertools import product
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

import setup_health


class SetupReadyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.catalog = ModuleType('codex_catalog')
        self.catalog.selected = Mock(return_value='test-model')
        self.catalog.available = Mock(return_value=True)
        stack.enter_context(patch.dict(sys.modules, {'codex_catalog': self.catalog}))
        self.subscriptions = stack.enter_context(
            patch.object(setup_health, 'subscriptions', return_value=(True, True)))
        self.connection = stack.enter_context(
            patch.object(setup_health, 'connection', return_value='connected'))
        self.native = stack.enter_context(
            patch.object(setup_health.native_metrics, 'call', return_value=None))
        self.stderr = io.StringIO()
        stack.enter_context(redirect_stderr(self.stderr))

    def _main(self):
        self.stderr.seek(0)
        self.stderr.truncate(0)
        for mock in (self.subscriptions, self.connection, self.native,
                     self.catalog.selected, self.catalog.available):
            mock.reset_mock()
        result = setup_health.main()
        self.subscriptions.assert_called_once_with(
            setup_health.Path(setup_health.__file__).resolve().parents[2]
            / 'target/ccc-build/debug/ccc-orchestrator')
        self.connection.assert_called_once_with()
        self.catalog.selected.assert_called_once_with()
        return result

    def test_optional_scalar_registration(self):
        self.assertEqual(
            setup_health.native_metrics._OPTIONAL_SCALAR_ARITY['ccc_setup_ready'], 4)
        self.assertNotIn('ccc_setup_ready', setup_health.native_metrics._SCALAR_ARITY)

    def test_readiness_truth_table(self):
        for flags in product((0, 1), repeat=3):
            for session in (-1, 0, 1, 2, 3):
                with self.subTest(flags=flags, session=session):
                    expected = 0 if all(flags) and session in (1, 2) else 1
                    self.native.return_value = expected
                    self.native.reset_mock()
                    self.assertEqual(setup_health._ready_exit(*flags, session), expected)
                    self.native.assert_called_once_with('ccc_setup_ready', *flags, session)

    def test_missing_invalid_and_inconsistent_native_results(self):
        class IntSubclass(int):
            pass

        cases = ((1, 1, 1, 1), (1, 1, 1, 2), (0, 1, 1, 1),
                 (1, 0, 1, 1), (1, 1, 0, 1), (1, 1, 1, 0))
        for args in cases:
            expected = 0 if all(args[:3]) and args[3] in (1, 2) else 1
            for result in (None, True, False, 0.0, 1.0, '0', '1', -1, 2,
                           IntSubclass(0), IntSubclass(1), 0, 1):
                with self.subTest(args=args, result=repr(result), kind=type(result)):
                    self.native.return_value = result
                    actual = setup_health._ready_exit(*args)
                    self.assertIs(type(actual), int)
                    self.assertEqual(actual, expected)

    def test_native_errors_fall_back(self):
        for error in (OSError, ValueError, TypeError, RuntimeError):
            for args, expected in (((1, 1, 1, 1), 0), ((1, 1, 0, 1), 1)):
                with self.subTest(error=error, args=args):
                    self.native.side_effect = error('native unavailable')
                    self.assertEqual(setup_health._ready_exit(*args), expected)

    def test_malformed_arguments_fail_closed(self):
        for index in range(4):
            invalid_values = [None, True, False, '1', 1.0, -1, 2 ** 63, -(2 ** 63) - 1]
            if index < 3:
                invalid_values.append(2)
            else:
                invalid_values.extend((0, 3))
            for value in invalid_values:
                with self.subTest(index=index, value=value):
                    args = [1, 1, 1, 1]
                    args[index] = value
                    self.native.return_value = 0
                    self.assertEqual(setup_health._ready_exit(*args), 1)

    def test_main_success_messages_order_and_unavailable_catalog(self):
        for status, code in (('connected', 1), ('reconnected', 2)):
            for available in (True, False):
                with self.subTest(status=status, available=available):
                    self.connection.return_value = status
                    self.catalog.available.return_value = available
                    self.native.return_value = 0
                    self.assertEqual(self._main(), 0)
                    self.catalog.available.assert_called_once_with()
                    self.native.assert_called_once_with('ccc_setup_ready', 1, 1, 1, code)
                    evidence = 'local catalog' if available else 'catalog unavailable'
                    self.assertEqual(self.stderr.getvalue(),
                                     'codex subscription: OK\n'
                                     'claude subscription: OK\n'
                                     f'Codex plan: test-model ({evidence}, access unverified)\n'
                                     f'Live Flow session: {status}\n')

    def test_main_subscription_failures_still_check_model_and_connection(self):
        for statuses in ((False, True), (True, False), (False, False)):
            with self.subTest(statuses=statuses):
                self.subscriptions.return_value = statuses
                self.native.return_value = 0
                self.assertEqual(self._main(), 1)
                self.catalog.available.assert_called_once_with()
                self.native.assert_called_once_with(
                    'ccc_setup_ready', int(statuses[0]), int(statuses[1]), 1, 1)
                lines = self.stderr.getvalue().splitlines()
                for name, ok, line in zip(('codex', 'claude'), statuses, lines):
                    message = ('OK' if ok else
                               'unconfirmed; check CLI installation and subscription login')
                    self.assertEqual(line, name + ' subscription: ' + message)
                self.assertEqual(lines[-1], 'Live Flow session: connected')

    def test_main_model_value_and_os_errors(self):
        for method in ('selected', 'available'):
            for error in (ValueError, OSError):
                with self.subTest(method=method, error=error):
                    self.catalog.selected.side_effect = None
                    self.catalog.available.side_effect = None
                    getattr(self.catalog, method).side_effect = error('catalog failure')
                    self.native.return_value = 0
                    self.assertEqual(self._main(), 1)
                    self.native.assert_called_once_with('ccc_setup_ready', 1, 1, 0, 1)
                    if method == 'selected':
                        self.catalog.available.assert_not_called()
                    else:
                        self.catalog.available.assert_called_once_with()
                    self.assertEqual(self.stderr.getvalue(),
                                     'codex subscription: OK\n'
                                     'claude subscription: OK\n'
                                     'Codex model unavailable. Check /model and worker-policy.json.\n'
                                     'Live Flow session: connected\n')

    def test_main_unconfirmed_sessions_and_original_conversation_message(self):
        statuses = (
            'needs_session', 'unconfirmed',
            'custom viewer; managed connection unconfirmed',
            'incompatible or unavailable viewer',
            'viewer unavailable; check the installed dashboard and port',
            'session registration failed',
            'local access denied; retry in the original conversation with local access',
            'unconfirmed; check dashboard compatibility and local access',
        )
        for status in statuses:
            with self.subTest(status=status):
                self.connection.return_value = status
                self.native.return_value = 0
                self.assertEqual(self._main(), 1)
                self.native.assert_called_once_with('ccc_setup_ready', 1, 1, 1, 0)
                lines = self.stderr.getvalue().splitlines()
                self.assertEqual(lines[-1], 'Live Flow session: ' + status)
                instruction = 'Run $csetup inside the original Codex conversation.'
                self.assertEqual(instruction in lines, status == 'needs_session')
                if status == 'needs_session':
                    self.assertEqual(lines[-2], instruction)

    def test_main_fallback_success_and_failure(self):
        for statuses, expected in (((True, True), 0), ((True, False), 1)):
            self.subscriptions.return_value = statuses
            for result in (None, True, False, '0', -1, 2, 0, 1):
                with self.subTest(statuses=statuses, result=result):
                    self.native.return_value = result
                    self.assertEqual(self._main(), expected)
            self.native.side_effect = RuntimeError('native unavailable')
            self.assertEqual(self._main(), expected)
            self.native.side_effect = None


if __name__ == '__main__':
    unittest.main()
