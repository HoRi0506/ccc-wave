"""Native cross-check behaviour of queue_claim.claimable."""

import builtins
import importlib.util
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import queue_claim

NAME = "ccc_queue_claim"
# (mode, pending, held, native arguments, expected)
CASES = (
    ("queue", False, False, (0, 0, 0), True),
    ("queue", False, True, (0, 0, 1), False),
    ("queue", True, False, (0, 1, 0), False),
    ("queue", True, True, (0, 1, 1), False),
    ("resume", False, False, (1, 0, 0), False),
    ("resume", False, True, (1, 0, 1), False),
    ("resume", True, False, (1, 1, 0), True),
    ("resume", True, True, (1, 1, 1), False),
)


class StrSubclass(str):
    pass


class IntSubclass(int):
    pass


class HostileEquality:
    def __eq__(self, other):
        raise RuntimeError("comparison must not run")

    __hash__ = None


def load_fresh():
    """Execute a separate copy of the module so its import guard runs again."""
    spec = importlib.util.spec_from_file_location(
        "queue_claim_fresh_copy", queue_claim.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ClaimNativeTests(unittest.TestCase):
    def use_native(self, native):
        patcher = mock.patch.object(queue_claim, "native_metrics", native)
        patcher.start()
        self.addCleanup(patcher.stop)

    def use_call(self, **options):
        call = mock.Mock(**options)
        self.use_native(SimpleNamespace(call=call))
        return call

    def check_all(self, module=queue_claim):
        for mode, pending, held, _, expected in CASES:
            with self.subTest(mode=mode, pending=pending, held=held):
                self.assertIs(module.claimable(mode, pending, held), expected)

    def test_all_combinations_call_once_in_argument_order(self):
        for mode, pending, held, args, expected in CASES:
            with self.subTest(mode=mode, pending=pending, held=held):
                call = mock.Mock(return_value=int(expected))
                with mock.patch.object(
                        queue_claim, "native_metrics", SimpleNamespace(call=call)):
                    result = queue_claim.claimable(mode, pending, held)
                self.assertIs(result, expected)
                call.assert_called_once_with(NAME, *args)
                for value in call.call_args[0][1:]:
                    self.assertIs(type(value), int)

    def test_invalid_modes_are_false_without_native(self):
        call = self.use_call(return_value=1)
        modes = ("", "Queue", "queue ", "RESUME", "other", b"queue", None, 1,
                 True, [], {}, StrSubclass("queue"), StrSubclass("resume"))
        for mode in modes:
            for pending in (False, True):
                for held in (False, True):
                    with self.subTest(mode=mode, pending=pending, held=held):
                        self.assertIs(
                            queue_claim.claimable(mode, pending, held), False)
        call.assert_not_called()

    def test_invalid_flags_are_false_without_native(self):
        call = self.use_call(return_value=1)
        for bad in (0, 1, None, "", "True", 0.0, 1.0, [], {}, IntSubclass(1)):
            for mode in ("queue", "resume"):
                for good in (False, True):
                    with self.subTest(mode=mode, bad=bad, good=good):
                        self.assertIs(
                            queue_claim.claimable(mode, bad, good), False)
                        self.assertIs(
                            queue_claim.claimable(mode, good, bad), False)
                with self.subTest(mode=mode, both=bad):
                    self.assertIs(queue_claim.claimable(mode, bad, bad), False)
        call.assert_not_called()

    def test_nonstandard_results_keep_expected_value(self):
        for code in (None, True, False, -1, 2, 2 ** 63, 0.0, 1.0, "0", "1",
                     [], IntSubclass(0), IntSubclass(1), HostileEquality()):
            with self.subTest(code_type=type(code).__name__):
                call = mock.Mock(return_value=code)
                with mock.patch.object(
                        queue_claim, "native_metrics", SimpleNamespace(call=call)):
                    self.check_all()
                self.assertEqual(call.call_count, len(CASES))

    def test_valid_but_wrong_results_are_rejected(self):
        call = self.use_call(
            side_effect=[1 - int(case[-1]) for case in CASES])
        self.check_all()
        self.assertEqual(call.call_count, len(CASES))

    def test_call_errors_keep_expected_value(self):
        for error in (RuntimeError, OSError, TypeError, AttributeError):
            with self.subTest(error=error.__name__):
                call = mock.Mock(side_effect=error("native failure"))
                with mock.patch.object(
                        queue_claim, "native_metrics", SimpleNamespace(call=call)):
                    self.check_all()
                self.assertEqual(call.call_count, len(CASES))

    def test_interrupts_are_not_swallowed(self):
        self.use_call(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            queue_claim.claimable("queue", False, False)

    def test_missing_module_or_call_keeps_expected_value(self):
        for native in (None, SimpleNamespace(), SimpleNamespace(call=None)):
            with self.subTest(native=native):
                with mock.patch.object(queue_claim, "native_metrics", native):
                    self.check_all()

    def test_missing_import_keeps_expected_value(self):
        with mock.patch.dict(sys.modules, {"native_metrics": None}):
            module = load_fresh()
        self.assertIsNone(module.native_metrics)
        self.check_all(module)

    def test_import_error_of_any_kind_keeps_expected_value(self):
        original = builtins.__import__

        def failing(name, *args, **kwargs):
            if name == "native_metrics":
                raise RuntimeError("broken adapter")
            return original(name, *args, **kwargs)

        with mock.patch.object(builtins, "__import__", failing):
            module = load_fresh()
        self.assertIsNone(module.native_metrics)
        self.check_all(module)

    def test_native_is_consulted_again_after_failures(self):
        call = self.use_call(
            side_effect=[None, RuntimeError("once"), 0, True, 1])
        for _ in range(5):
            self.assertIs(queue_claim.claimable("resume", True, False), True)
        self.assertEqual(
            call.call_args_list, [mock.call(NAME, 1, 1, 0)] * 5)

    def test_real_adapter_routes_export_and_tolerates_old_library(self):
        adapter = queue_claim.native_metrics
        self.assertIsNotNone(adapter)
        export = mock.Mock(side_effect=[int(case[-1]) for case in CASES])
        with mock.patch.object(adapter, "_functions", {NAME: export}):
            self.check_all()
        self.assertEqual(
            export.call_args_list, [mock.call(*case[3]) for case in CASES])
        for functions in ({}, None):
            with self.subTest(functions=functions):
                with mock.patch.object(adapter, "_functions", functions):
                    self.check_all()


if __name__ == "__main__":
    unittest.main()
