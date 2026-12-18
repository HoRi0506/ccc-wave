"""Exercise native input normalization without requiring an installed library."""
from contextlib import contextmanager
import ctypes
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest import mock


_MAX_I64 = 2 ** 63 - 1
_INPUT_ABI = ctypes.CFUNCTYPE(
    ctypes.c_int64, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64)
_ADAPTER_SOURCE = '''
def _load():
    return _functions


def call(name, *args):
    if not all(type(n) is int and -(2 ** 63) <= n < 2 ** 63 for n in args):
        return None
    function = _load().get(name)
    if function is None:
        return None
    result = function(*args)
    return None if result == -1 else result


def count(value):
    return value
'''


@contextmanager
def _loaded_cost(native):
    path = Path(__file__).resolve().parents[3] / 'wave/usage/agent_cost.py'
    spec = importlib.util.spec_from_file_location('_primary_input_agent_cost', path)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {
            'native_metrics': native, spec.name: module}):
        spec.loader.exec_module(module)
        yield module


class PrimaryInputTests(unittest.TestCase):
    def setUp(self):
        self.native_calls = []

        def usage_input(base, read, written):
            self.native_calls.append((base, read, written))
            if written == -1:
                return base if 0 <= read <= base else -1
            if base < 0 or read < 0 or written < 0:
                return -1
            total = base + read + written
            return total if total <= _MAX_I64 else -1

        self.callback = _INPUT_ABI(usage_input)
        self.native = ModuleType('native_metrics')
        self.native.__file__ = __file__
        self.native.__spec__ = importlib.util.spec_from_loader(
            'native_metrics', loader=None, origin=__file__)
        self.native._functions = {'ccc_usage_input': self.callback}
        exec(compile(_ADAPTER_SOURCE, __file__, 'exec'), vars(self.native))
        context = _loaded_cost(self.native)
        self.cost = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def test_native_claude_success_does_not_calculate_python_sum(self):
        with mock.patch.object(self.cost, 'sum', create=True,
                               side_effect=AssertionError('Python sum used')):
            self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
        self.assertEqual(self.native_calls, [(7, 11, 13)])

    def test_codex_preserves_partial_and_cached_input_rules(self):
        cases = [(9, 4, 9), (4, 9, None), (None, 3, None),
                 (9, None, 9), (None, None, None)]
        with mock.patch.object(self.cost, 'sum', create=True,
                               side_effect=AssertionError('Python sum used')):
            for base, read, expected in cases:
                with self.subTest(base=base, read=read):
                    self.assertEqual(
                        self.cost.normalized_input('codex', base, read), expected)
        self.assertEqual(self.native_calls, [(9, 4, -1), (4, 9, -1)])

    def test_native_overflow_uses_python_sized_total(self):
        with mock.patch.object(self.cost, 'sum', create=True, wraps=sum) as fallback:
            self.assertEqual(
                self.cost.normalized_input('claude', _MAX_I64, 1, 0), 2 ** 63)
        fallback.assert_called_once_with((_MAX_I64, 1, 0))
        self.assertEqual(self.native_calls, [(_MAX_I64, 1, 0)])

    def test_out_of_range_input_skips_native_call(self):
        self.assertEqual(self.cost.normalized_input('claude', 2 ** 70, 2, 3),
                         2 ** 70 + 5)
        self.assertEqual(self.cost.normalized_input('codex', 2 ** 70, 3), 2 ** 70)
        self.assertEqual(self.native_calls, [])

    def test_missing_library_uses_python_sum(self):
        self.native._functions.clear()
        with mock.patch.object(self.cost, 'sum', create=True, wraps=sum) as fallback:
            self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
        fallback.assert_called_once_with((7, 11, 13))
        self.assertEqual(self.native_calls, [])

    def test_missing_ctypes_preserves_python_fallback(self):
        with mock.patch.dict(sys.modules, {'ctypes': None}):
            with _loaded_cost(self.native) as cost:
                with mock.patch.object(cost, 'sum', create=True, wraps=sum) as fallback:
                    self.assertEqual(cost.normalized_input('claude', 7, 11, 13), 31)
                fallback.assert_called_once_with((7, 11, 13))
                self.assertEqual(cost.normalized_input('codex', 9, 4, object()), 9)
                self.assertEqual(cost.normalized_input('codex', 9, None), 9)
                self.assertIsNone(cost.normalized_input('codex', None, 3))
                self.assertIsNone(cost.normalized_input('codex', None, None))
                self.assertIsNone(cost.normalized_input('codex', 4, 9))
                invalid = [
                    ('codex', True, 1), ('codex', 1, False),
                    ('codex', -1, 1), ('codex', 1, -1),
                    ('codex', 1.0, 1), ('claude', True, 1, 2),
                    ('claude', 1, None, 2), ('claude', 1, 2, -1),
                    ('claude', 1, 2, 3.0), ('other', 1, 2, 3),
                ]
                with mock.patch.object(cost, 'call') as adapter:
                    with mock.patch.object(cost, 'sum', create=True) as fallback:
                        for args in invalid:
                            with self.subTest(args=args):
                                self.assertIsNone(cost.normalized_input(*args))
                    fallback.assert_not_called()
                adapter.assert_not_called()

    def test_adapter_exception_uses_python_sum(self):
        adapter = mock.Mock(side_effect=RuntimeError('unavailable'))
        with mock.patch.object(self.cost, 'call', adapter):
            self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
        adapter.assert_called_once_with('ccc_usage_input', 7, 11, 13)

    def test_unverified_binding_cannot_supply_a_plausible_wrong_total(self):
        function = mock.Mock(return_value=99)
        function.argtypes = (ctypes.c_int64,) * 3
        function.restype = ctypes.c_int64
        self.native._functions['ccc_usage_input'] = function
        with mock.patch.object(self.cost, 'sum', create=True, wraps=sum) as fallback:
            self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
        function.assert_called_once_with(7, 11, 13)
        fallback.assert_called_once_with((7, 11, 13))

    def test_replaced_adapter_is_called_once_and_validated_in_python(self):
        for result in (99, 31, True, -1, 2 ** 63, None, '31', 31.0):
            with self.subTest(result=result):
                adapter = mock.Mock(return_value=result)
                with mock.patch.object(self.cost, 'call', adapter):
                    with mock.patch.object(self.cost, 'sum', create=True,
                                           wraps=sum) as fallback:
                        self.assertEqual(
                            self.cost.normalized_input('claude', 7, 11, 13), 31)
                adapter.assert_called_once_with('ccc_usage_input', 7, 11, 13)
                fallback.assert_called_once_with((7, 11, 13))

    def test_wrapped_original_adapter_still_uses_python_validation(self):
        adapter = mock.Mock(wraps=self.cost.call)
        with mock.patch.object(self.cost, 'call', adapter):
            with mock.patch.object(self.cost, 'sum', create=True,
                                   wraps=sum) as fallback:
                self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
        adapter.assert_called_once_with('ccc_usage_input', 7, 11, 13)
        fallback.assert_called_once_with((7, 11, 13))
        self.assertEqual(self.native_calls, [(7, 11, 13)])

    def test_changed_module_or_loader_disables_native_trust(self):
        replacements = [
            mock.patch.object(self.native, 'call', mock.Mock()),
            mock.patch.object(self.native, '_load', lambda: self.native._functions),
            mock.patch.dict(sys.modules, {'native_metrics': ModuleType('native_metrics')}),
        ]
        for replacement in replacements:
            with replacement:
                with mock.patch.object(self.cost, 'sum', create=True,
                                       wraps=sum) as fallback:
                    self.assertEqual(
                        self.cost.normalized_input('claude', 7, 11, 13), 31)
                fallback.assert_called_once_with((7, 11, 13))

    def test_foreign_loader_captured_at_import_is_not_trusted(self):
        self.native._load = lambda: self.native._functions
        with _loaded_cost(self.native) as cost:
            with mock.patch.object(cost, 'sum', create=True, wraps=sum) as fallback:
                self.assertEqual(cost.normalized_input('claude', 7, 11, 13), 31)
            fallback.assert_called_once_with((7, 11, 13))

    def test_legacy_injected_module_with_only_call_and_count(self):
        native = ModuleType('native_metrics')
        native.call = mock.Mock(return_value=99)
        native.count = lambda value: value
        with _loaded_cost(native) as cost:
            self.assertEqual(cost.normalized_input('claude', 7, 11, 13), 31)
            native.call.assert_called_once_with('ccc_usage_input', 7, 11, 13)
            native.call.reset_mock()
            self.assertIsNone(cost.normalized_input('codex', 4, 9))
            native.call.assert_called_once_with('ccc_usage_input', 4, 9, -1)
            native.call.reset_mock()
            self.assertEqual(cost.normalized_input('codex', 9, None), 9)
            native.call.assert_not_called()

    def test_invalid_input_is_rejected_before_call_or_sum(self):
        cases = [
            ('claude', True, 1, 2), ('claude', 1, False, 2),
            ('claude', 1, 2, True), ('claude', -1, 2, 3),
            ('claude', 1, -2, 3), ('claude', 1, 2, -3),
            ('claude', 1.0, 2, 3), ('claude', None, 2, 3),
            ('claude', 1, None, 3), ('claude', 1, 2, None),
            ('codex', True, 1, None), ('codex', 1, False, None),
            ('codex', -1, 1, None), ('codex', 1, -1, None),
            ('codex', 1.0, 1, None), ('other', 1, 2, 3),
        ]
        adapter = mock.Mock(return_value=99)
        with mock.patch.object(self.cost, 'call', adapter):
            with mock.patch.object(self.cost, 'sum', create=True,
                                   side_effect=AssertionError('Python sum used')):
                for args in cases:
                    with self.subTest(args=args):
                        self.assertIsNone(self.cost.normalized_input(*args))
        adapter.assert_not_called()
        self.assertEqual(self.native_calls, [])

    def test_unavailable_adapter_preserves_fallback_and_ignored_codex_write(self):
        with mock.patch.object(self.cost, 'call', None):
            self.assertEqual(self.cost.normalized_input('claude', 7, 11, 13), 31)
            self.assertEqual(self.cost.normalized_input('codex', 9, 4, object()), 9)
            self.assertIsNone(self.cost.normalized_input('codex', 4, 9))


if __name__ == '__main__':
    unittest.main()
