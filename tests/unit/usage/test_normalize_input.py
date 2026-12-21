"""Input normalization boundaries, optional native calls and overlay parity."""

import importlib.util
import itertools
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


_ROOT = Path(__file__).resolve().parents[3]
_MAX = 2 ** 63 - 1
_PERF = (
    b"def tokens(provider, total=None, hit=None, parts=(None, None, None)):\n"
    b" if provider == 'codex':\n"
    b"  return codex(total, hit)\n"
    b" return dict(input=sum(parts) if None not in parts else None, cached=parts[1],\n"
    b"             cache_write=parts[2])\n"
    b"def codex(total, hit):\n"
    b" if total is not None and hit is not None and hit > total:\n"
    b"  return None\n"
    b" return dict(input=total, cached=hit)\n"
)


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, _ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {name: module}):
        spec.loader.exec_module(module)
    return module


def _items():
    sources = {
        'scripts/cgo_peer': b'model == WORKER\n' * 3 + b'    from cgo_usage import observe\n',
        'scripts/cgo_usage': b"'gpt-6.1-sol', REVIEWER",
        'scripts/ccc_diagnostics': b"'gpt-6.1-sol','claude-opus-5-5'",
        'scripts/cgo_live': b"'gpt-6.1-sol': 'sol', 'claude-opus-5-5': 'opus'",
        'scripts/perf_observe': _PERF,
        'examples/managed_repair/transport': b'\n'.join((
            b"REVIEWER = 'claude-opus-5-5'",
            b'    output = bytearray()',
            b'                    require(status == 0,',
            b'                                    output.extend(chunk)',
            b'                    except BlockingIOError:',
        )),
    }
    items = {'payload/' + name + '.py': (data, 0o755) for name, data in sources.items()}
    items['diagnostics.py'] = (b"'gpt-6.1-sol','claude-opus-5-5'", 0o755)
    return items


class NormalizeInputTests(unittest.TestCase):
    def setUp(self):
        native = types.ModuleType('native_metrics')
        native.call = Mock(return_value=None)
        native.count = lambda value: value
        with patch.dict(sys.modules, {'native_metrics': native}):
            self.cost = _load('_normalize_agent_cost', 'wave/usage/agent_cost.py')

    def test_native_boundaries_and_provider_arguments(self):
        cases = (
            ('codex', (0, 0), 0, (0, 0, -1)),
            ('codex', (10 ** 12 + 1, 1), 10 ** 12 + 1, (10 ** 12 + 1, 1, -1)),
            ('codex', (_MAX, _MAX), _MAX, (_MAX, _MAX, -1)),
            ('claude', (0, 0, 0), 0, (0, 0, 0)),
            ('claude', (2, 3, 4), 9, (2, 3, 4)),
            ('claude', (_MAX - 2, 1, 1), _MAX, (_MAX - 2, 1, 1)),
        )
        for provider, parts, expected, native_args in cases:
            with self.subTest(provider=provider, parts=parts):
                self.cost.call = Mock(return_value=expected)
                self.assertEqual(self.cost.normalized_input(provider, *parts), expected)
                self.cost.call.assert_called_once_with('ccc_usage_input', *native_args)

    def test_missing_and_python_sized_components_skip_native(self):
        cases = (
            ('codex', (7, None), 7),
            ('codex', (None, 7), None),
            ('codex', (None, None), None),
            ('codex', (_MAX + 1, 0), _MAX + 1),
            ('codex', (_MAX + 1, _MAX + 2), None),
            ('claude', (None, 1, 2), None),
            ('claude', (1, None, 2), None),
            ('claude', (1, 2, None), None),
            ('claude', (_MAX + 1, 2, 3), _MAX + 6),
        )
        for provider, parts, expected in cases:
            with self.subTest(provider=provider, parts=parts):
                self.cost.call = Mock(return_value=123)
                self.assertEqual(self.cost.normalized_input(provider, *parts), expected)
                self.cost.call.assert_not_called()

    def test_invalid_components_and_provider(self):
        for invalid in (-1, True, False, 1.0, '1', []):
            for provider, parts in (
                    ('codex', (invalid, 0)), ('codex', (1, invalid)),
                    ('claude', (invalid, 0, 0)), ('claude', (0, invalid, 0)),
                    ('claude', (0, 0, invalid))):
                with self.subTest(provider=provider, parts=parts):
                    self.cost.call = Mock(return_value=0)
                    self.assertIsNone(self.cost.normalized_input(provider, *parts))
                    self.cost.call.assert_not_called()
        self.assertIsNone(self.cost.normalized_input('unknown', 1, 2, 3))

    def test_native_failures_and_malformed_results_preserve_python(self):
        for provider, parts, expected in (
                ('codex', (5, 2), 5), ('claude', (2, 3, 4), 9)):
            for response in (None, -1, False, True, float(expected), '9', {}, expected + 1):
                self.cost.call = Mock(return_value=response)
                self.assertEqual(self.cost.normalized_input(provider, *parts), expected)
            for error in (ValueError('bad call'), RuntimeError('unavailable')):
                self.cost.call = Mock(side_effect=error)
                self.assertEqual(self.cost.normalized_input(provider, *parts), expected)
            self.cost.call = None
            self.assertEqual(self.cost.normalized_input(provider, *parts), expected)
        self.cost.call = Mock(return_value=1)
        self.assertIsNone(self.cost.normalized_input('codex', 1, 2))
        self.cost.call = Mock(return_value=-1)
        self.assertEqual(self.cost.normalized_input('claude', _MAX, 1, 0), _MAX + 1)
        self.cost.call.assert_called_once_with('ccc_usage_input', _MAX, 1, 0)
        self.assertEqual(self.cost.normalized_input('claude', _MAX - 1, 1, 1), _MAX + 1)

    def test_optional_adapter_arity_and_old_library(self):
        adapter = _load('_normalize_native_metrics', 'wave/usage/native_metrics.py')
        self.assertEqual(adapter._OPTIONAL_SCALAR_ARITY['ccc_usage_input'], 3)
        self.assertNotIn('ccc_usage_input', adapter._SCALAR_ARITY)
        function = Mock(return_value=6)
        adapter._functions = {'ccc_usage_input': function}
        self.assertEqual(adapter.call('ccc_usage_input', 1, 2, 3), 6)
        self.assertEqual(adapter.call('ccc_usage_input', 1, 2), -1)
        self.assertEqual(adapter.call('ccc_usage_input', True, 2, 3), -1)
        function.assert_called_once_with(1, 2, 3)
        adapter._functions = {}
        with patch.object(self.cost, 'call', adapter.call):
            self.assertEqual(self.cost.normalized_input('codex', 7, 2), 7)
            self.assertEqual(self.cost.normalized_input('claude', 1, 2, 3), 6)

    def test_overlay_is_idempotent_and_preserves_decoded_counts(self):
        overlay = _load('_normalize_provider_overlay', 'tools/packaging/provider_overlay.py')
        items = _items()
        overlay.apply(items)
        snapshot = items.copy()
        overlay.apply(items)
        self.assertEqual(items, snapshot)
        original, updated = {}, {}
        exec(compile(_PERF, 'original_perf_observe.py', 'exec'), original)
        data, mode = items['payload/scripts/perf_observe.py']
        self.assertEqual(mode, 0o755)
        exec(compile(data, 'updated_perf_observe.py', 'exec'), updated)
        values = (None, 0, 1, _MAX, _MAX + 1)
        for loaded in (None, types.ModuleType('agent_cost'), self.cost):
            with patch.dict(sys.modules, {'agent_cost': loaded}):
                with patch.object(self.cost, 'normalized_input',
                                  wraps=self.cost.normalized_input) as hook:
                    for total, hit in itertools.product(values, repeat=2):
                        self.assertEqual(updated['tokens']('codex', total, hit),
                                         original['tokens']('codex', total, hit))
                    for parts in itertools.product(values, repeat=3):
                        self.assertEqual(updated['tokens']('claude', parts=parts),
                                         original['tokens']('claude', parts=parts))
                    if loaded is self.cost:
                        self.assertEqual({entry.args[0] for entry in hook.call_args_list},
                                         {'codex', 'claude'})
                    else:
                        hook.assert_not_called()

    def test_overlay_compiles_and_runs_with_realistic_indentation(self):
        overlay = _load('_indented_provider_overlay', 'tools/packaging/provider_overlay.py')
        source = (
            b"def tokens(provider, total=None, hit=None, parts=(None, None, None)):\n"
            + b' ' * 4 + b'try:\n'
            + b' ' * 8 + b"if provider == 'codex':\n"
            + b' ' * 12 + b'if total is not None and hit is not None and hit > total:\n'
            + b' ' * 16 + b'return None\n'
            + b' ' * 12 + b'return dict(input=total, cached=hit)\n'
            + b' ' * 8 + b'return dict(input=sum(parts) if None not in parts else None, cached=parts[1],\n'
            + b' ' * 20 + b'cache_write=parts[2])\n'
            + b' ' * 4 + b'except ValueError:\n'
            + b' ' * 8 + b'raise\n'
        )
        items = _items()
        items['payload/scripts/perf_observe.py'] = (source, 0o755)
        overlay.apply(items)
        snapshot = items.copy()
        overlay.apply(items)
        self.assertEqual(items, snapshot)
        original, updated = {}, {}
        exec(compile(source, 'original_indented_perf_observe.py', 'exec'), original)
        data, mode = items['payload/scripts/perf_observe.py']
        self.assertEqual(mode, 0o755)
        self.assertEqual(data.count(b'\n'), source.count(b'\n'))
        self.assertIn(b', cached=parts[1],\n' + b' ' * 20 + b'cache_write=parts[2])', data)
        exec(compile(data, 'updated_indented_perf_observe.py', 'exec'), updated)
        hooked = types.ModuleType('agent_cost')
        hook = Mock(wraps=self.cost.normalized_input)
        hooked.normalized_input = hook
        values = (None, 0, 1, _MAX, _MAX + 1)
        for loaded in (None, types.ModuleType('agent_cost'), hooked):
            with patch.dict(sys.modules, {'agent_cost': loaded}):
                for total, hit in itertools.product(values, repeat=2):
                    hook.reset_mock()
                    self.assertEqual(updated['tokens']('codex', total, hit),
                                     original['tokens']('codex', total, hit))
                    if loaded is hooked and total is not None and hit is not None:
                        hook.assert_called_once_with('codex', total, hit)
                    else:
                        hook.assert_not_called()
                for parts in itertools.product(values, repeat=3):
                    hook.reset_mock()
                    self.assertEqual(updated['tokens']('claude', parts=parts),
                                     original['tokens']('claude', parts=parts))
                    if loaded is hooked:
                        hook.assert_called_once_with('claude', *parts)
                    else:
                        hook.assert_not_called()


if __name__ == '__main__':
    unittest.main()
