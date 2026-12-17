"""Synthetic subscription reports only; no authentication commands are run."""

import json
import subprocess
import unittest
from unittest.mock import patch

import setup_health


ENGINE = '/synthetic/ccc-orchestrator'


def report(codex=True, claude=True, **headers):
    value = {
        'schema': 'ccc.subscription-status.v1',
        'scope': 'authentication_status_only',
        'model_calls': 0,
        'codex': {'subscription_reported': codex},
        'claude': {'subscription_reported': claude},
    }
    value.update(headers)
    return value


class NativeSetupTests(unittest.TestCase):
    def check_report(self, value, native, expected):
        completed = subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(value).encode('utf-8'))
        options = ({'side_effect': native} if isinstance(native, Exception)
                   else {'return_value': native})
        with (
            patch.object(setup_health.subprocess, 'run', return_value=completed) as run,
            patch.object(setup_health.native_metrics, 'call', **options) as call,
        ):
            actual = setup_health.subscriptions(ENGINE)
        self.assertEqual(actual, expected)
        self.assertIs(type(actual), tuple)
        self.assertTrue(all(type(item) is bool for item in actual))
        run.assert_called_once_with(
            [ENGINE, 'csetup', 'subscription-status'], cwd='/',
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=True)
        if isinstance(value, dict):
            self.assertEqual(call.call_count, 1)
        else:
            call.assert_not_called()
        return call

    def test_native_masks_and_fallbacks_for_every_provider_outcome(self):
        candidates = (
            None, -1, 0, 1, 2, 3, 4, True, False,
            0.0, 1.0, '3', {}, [], 2 ** 63,
        )
        for codex in (False, True):
            for claude in (False, True):
                for candidate in candidates:
                    with self.subTest(codex=codex, claude=claude, native=candidate):
                        call = self.check_report(
                            report(codex, claude), candidate, (codex, claude))
                        call.assert_called_once_with(
                            'ccc_setup_checks', 1, 1, 1,
                            7 if codex else 5, 7 if claude else 5)

    def test_native_exceptions_preserve_legacy_outcomes(self):
        for error in (RuntimeError, OSError, TypeError, AttributeError):
            for accepted in (False, True):
                with self.subTest(error=error, accepted=accepted):
                    self.check_report(
                        report(accepted, accepted), error('synthetic'),
                        (accepted, accepted))

    def test_each_provider_bit_uses_original_json_truth_conditions(self):
        cases = (
            (None, 0, False),
            (True, 0, False),
            ([], 0, False),
            ('provider', 0, False),
            ({}, 5, False),
            ({'subscription_reported': False}, 5, False),
            ({'subscription_reported': 1}, 5, False),
            ({'subscription_reported': 'true'}, 5, False),
            ({'subscription_reported': True}, 7, True),
            ({'subscription_reported': True, 'failure': None}, 7, True),
            ({'subscription_reported': True, 'failure': False}, 3, False),
            ({'subscription_reported': True, 'failure': 0}, 3, False),
            ({'subscription_reported': True, 'failure': ''}, 3, False),
            ({'subscription_reported': False, 'failure': 'failed'}, 1, False),
        )
        for index, name in enumerate(('codex', 'claude')):
            for provider, bits, accepted in cases:
                with self.subTest(name=name, provider=provider):
                    value = report()
                    value[name] = provider
                    expected = [True, True]
                    expected[index] = accepted
                    provider_bits = [7, 7]
                    provider_bits[index] = bits
                    call = self.check_report(value, 3, tuple(expected))
                    call.assert_called_once_with(
                        'ccc_setup_checks', 1, 1, 1, *provider_bits)
            value = report()
            del value[name]
            expected = [True, True]
            expected[index] = False
            provider_bits = [7, 7]
            provider_bits[index] = 0
            call = self.check_report(value, 3, tuple(expected))
            call.assert_called_once_with(
                'ccc_setup_checks', 1, 1, 1, *provider_bits)

    def test_invalid_headers_cannot_be_granted_by_native(self):
        cases = (
            ('schema', (None, 'wrong', 1, True, {})),
            ('scope', (None, 'wrong', 1, True, {})),
            ('model_calls', (None, 1, -1, '0', [], {})),
        )
        for index, (name, values) in enumerate(cases):
            for value in values:
                with self.subTest(name=name, value=value):
                    flags = [1, 1, 1]
                    flags[index] = 0
                    call = self.check_report(
                        report(**{name: value}), 3, (False, False))
                    call.assert_called_once_with(
                        'ccc_setup_checks', *flags, 7, 7)
            value = report()
            del value[name]
            flags = [1, 1, 1]
            flags[index] = 0
            call = self.check_report(value, 3, (False, False))
            call.assert_called_once_with('ccc_setup_checks', *flags, 7, 7)

    def test_model_calls_preserves_numeric_equality_to_zero(self):
        for value in (0, 0.0, -0.0, False):
            with self.subTest(value=value, kind=type(value)):
                call = self.check_report(
                    report(model_calls=value), 3, (True, True))
                call.assert_called_once_with('ccc_setup_checks', 1, 1, 1, 7, 7)

    def test_non_object_json_never_reaches_native(self):
        for value in (None, True, 0, [], 'report'):
            with self.subTest(value=value):
                self.check_report(value, 3, (False, False))

    def test_invalid_json_preserves_error_result_without_native(self):
        for output in (b'{', b'', b'\xff'):
            with self.subTest(output=output):
                completed = subprocess.CompletedProcess([], 0, stdout=output)
                with (
                    patch.object(setup_health.subprocess, 'run', return_value=completed) as run,
                    patch.object(setup_health.native_metrics, 'call') as call,
                ):
                    self.assertEqual(setup_health.subscriptions(ENGINE), (False, False))
                run.assert_called_once()
                call.assert_not_called()

    def test_subprocess_errors_preserve_error_result_without_native(self):
        errors = (
            OSError('synthetic'),
            ValueError('synthetic'),
            subprocess.CalledProcessError(1, ['synthetic']),
            subprocess.TimeoutExpired(['synthetic'], 1),
        )
        for error in errors:
            with self.subTest(error=type(error)):
                with (
                    patch.object(setup_health.subprocess, 'run', side_effect=error) as run,
                    patch.object(setup_health.native_metrics, 'call') as call,
                ):
                    self.assertEqual(setup_health.subscriptions(ENGINE), (False, False))
                run.assert_called_once()
                call.assert_not_called()

    def test_missing_optional_export_uses_fallback(self):
        with patch.object(setup_health.native_metrics, '_load', return_value={}):
            completed = subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(report(True, False)).encode('utf-8'))
            with patch.object(setup_health.subprocess, 'run', return_value=completed) as run:
                self.assertEqual(setup_health.subscriptions(ENGINE), (True, False))
            run.assert_called_once()


if __name__ == '__main__':
    unittest.main()
