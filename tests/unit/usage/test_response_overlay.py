"""Response overlay boundaries and optional parsed-usage reuse."""
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import agent_cost
import response_overlay


_LIST = b'[decode(line) for line in raw.splitlines()]'
_USAGE = b"usage = decode(raw)['usage']"
_EVENT = b'event = decode(raw)'
_BOUNDARIES = (
    ('perf_observe', _LIST),
    ('perf_observe', _USAGE),
    ('cgo_codex', _LIST),
    ('cgo_peer', _EVENT),
    ('odyssey_host', _EVENT),
)


def fixtures():
    sources = {
        'perf_observe': (
            b'def usage(raw):\n    ' + _USAGE + b'\n    return usage\n'
            b'def rows(raw):\n    return ' + _LIST + b'\n'
        ),
        'cgo_codex': b'def rows(raw):\n    return ' + _LIST + b'\n',
        'cgo_peer': b'def result(raw):\n    ' + _EVENT + b'\n    return event\n',
        'odyssey_host': b'def result(raw):\n    ' + _EVENT + b'\n    return event\n',
    }
    return {'payload/scripts/' + name + '.py': (body, 0o600 + index)
            for index, (name, body) in enumerate(sources.items())}


def namespaces(items):
    result = {}
    for path, (body, _) in items.items():
        namespace = {'decode': json.loads}
        exec(compile(body, path, 'exec'), namespace)
        result[path.rsplit('/', 1)[1][:-3]] = namespace
    return result


class ResponseOverlayTests(unittest.TestCase):
    def run_sites(self, helper):
        items = fixtures()
        response_overlay.apply(items)
        modules = namespaces(items)
        raw = b'{"usage":{"input":7},"value":1}'
        lines = b'{"value":1}\n{"value":2}\n'
        with patch.dict(sys.modules, {'response_decode': helper}):
            return [modules['perf_observe']['usage'](raw),
                    modules['perf_observe']['rows'](lines),
                    modules['cgo_codex']['rows'](lines),
                    modules['cgo_peer']['result'](raw),
                    modules['odyssey_host']['result'](raw)]

    def test_without_helper_preserves_results(self):
        event = {'usage': {'input': 7}, 'value': 1}
        rows = [{'value': 1}, {'value': 2}]
        self.assertEqual(self.run_sites(None), [{'input': 7}, rows, rows, event, event])

    def test_helper_receives_original_decoder_and_line_mode(self):
        def decode(raw, decoder, lines=False):
            return ([decoder(line) for line in raw.splitlines()]
                    if lines else decoder(raw))

        helper = SimpleNamespace(decode=Mock(side_effect=decode))
        self.assertEqual(self.run_sites(helper), self.run_sites(None))
        self.assertEqual(helper.decode.call_count, 5)
        calls = helper.decode.call_args_list
        self.assertTrue(all(call.args[1] is json.loads for call in calls))
        self.assertEqual([call.kwargs for call in calls],
                         [{}, {'lines': True}, {'lines': True}, {}, {}])

    def test_idempotent_and_preserves_modes_and_unrelated_entries(self):
        items = fixtures()
        items['unrelated'] = b'unchanged', 0o755
        original = dict(items)
        response_overlay.apply(items)
        patched = dict(items)
        response_overlay.apply(items)
        self.assertEqual(items, patched)
        self.assertEqual(items['unrelated'], original['unrelated'])
        for path, (body, mode) in items.items():
            self.assertEqual(mode, original[path][1])
            if path != 'unrelated':
                self.assertNotEqual(body, original[path][0])
                self.assertNotIn(b'import response_decode', body)

    def test_missing_or_duplicate_original_boundary_fails_without_changes(self):
        for name, boundary in _BOUNDARIES:
            for duplicate in (False, True):
                with self.subTest(name=name, boundary=boundary, duplicate=duplicate):
                    items = fixtures()
                    path = 'payload/scripts/' + name + '.py'
                    body, mode = items[path]
                    body = (body + b'\n' + boundary if duplicate
                            else body.replace(boundary, b'drifted'))
                    items[path] = body, mode
                    original = dict(items)
                    with self.assertRaises(ValueError):
                        response_overlay.apply(items)
                    self.assertEqual(items, original)

    def test_duplicate_patched_and_mixed_boundaries_fail(self):
        for name, boundary in _BOUNDARIES:
            for mixed in (False, True):
                with self.subTest(name=name, boundary=boundary, mixed=mixed):
                    items = fixtures()
                    response_overlay.apply(items)
                    path = 'payload/scripts/' + name + '.py'
                    body, mode = items[path]
                    items[path] = body + b'\n' + (boundary if mixed else body), mode
                    original = dict(items)
                    with self.assertRaises(ValueError):
                        response_overlay.apply(items)
                    self.assertEqual(items, original)

    def test_decoder_and_helper_errors_propagate(self):
        items = fixtures()
        response_overlay.apply(items)
        modules = namespaces(items)
        for name, function in (('cgo_peer', 'result'), ('cgo_codex', 'rows')):
            with self.subTest(name=name):
                with patch.dict(sys.modules, {'response_decode': None}):
                    with self.assertRaises(json.JSONDecodeError):
                        modules[name][function](b'invalid')
                helper = SimpleNamespace(decode=Mock(side_effect=RuntimeError('decode')))
                with patch.dict(sys.modules, {'response_decode': helper}):
                    with self.assertRaisesRegex(RuntimeError, 'decode'):
                        modules[name][function](b'{}')


class ParsedUsageTests(unittest.TestCase):
    raw = (b'{"usage":{"cache_creation":{"ephemeral_5m_input_tokens":2,'
           b'"ephemeral_1h_input_tokens":3}}}')

    def extend(self, modules, raw=None, provider='claude'):
        counts = {'cache_write': 5}
        with patch.dict(sys.modules):
            sys.modules.pop('response_decode', None)
            sys.modules.pop('transport', None)
            sys.modules.update(modules)
            with patch.object(agent_cost, 'call', None):
                with patch.object(agent_cost.json, 'loads', wraps=json.loads) as loads:
                    agent_cost.extend(provider, self.raw if raw is None else raw, counts)
        return counts, loads

    def test_peek_hit_uses_cached_event_without_mutation(self):
        event = {'usage': {'cache_creation': {'ephemeral_5m_input_tokens': 1,
                                            'ephemeral_1h_input_tokens': 4}}}
        before = json.dumps(event, sort_keys=True)
        peek = Mock(return_value=event)
        transport = SimpleNamespace(decode=object())
        counts, loads = self.extend({'response_decode': SimpleNamespace(peek=peek),
                                     'transport': transport})
        self.assertEqual(counts['cache_hour'], 4)
        loads.assert_not_called()
        peek.assert_called_once_with(self.raw, transport.decode)
        self.assertEqual(json.dumps(event, sort_keys=True), before)

    def test_peek_miss_or_exception_uses_original_json_parser(self):
        for raises in (False, True):
            with self.subTest(raises=raises):
                peek = Mock(side_effect=RuntimeError('peek')) if raises else Mock(return_value=None)
                counts, loads = self.extend({
                    'response_decode': SimpleNamespace(peek=peek),
                    'transport': SimpleNamespace(decode=object()),
                })
                self.assertEqual(counts['cache_hour'], 3)
                loads.assert_called_once_with(self.raw)
                self.assertEqual(peek.call_count, 1)

    def test_absent_helper_or_transport_uses_original_json_parser(self):
        peek = Mock()
        for modules in ({}, {'transport': SimpleNamespace(decode=object())},
                        {'response_decode': SimpleNamespace(peek=peek)},
                        {'response_decode': SimpleNamespace(),
                         'transport': SimpleNamespace(decode=object())}):
            with self.subTest(modules=modules):
                counts, loads = self.extend(modules)
                self.assertEqual(counts['cache_hour'], 3)
                loads.assert_called_once_with(self.raw)
        peek.assert_not_called()

    def test_peek_lookup_exception_also_falls_back(self):
        class BrokenHelper:
            @property
            def peek(self):
                raise RuntimeError('lookup')

        counts, loads = self.extend({'response_decode': BrokenHelper(),
                                     'transport': SimpleNamespace(decode=object())})
        self.assertEqual(counts['cache_hour'], 3)
        loads.assert_called_once_with(self.raw)

    def test_fallback_parse_error_retains_existing_unknown_count(self):
        counts, loads = self.extend({}, raw=b'invalid')
        self.assertIsNone(counts['cache_hour'])
        loads.assert_called_once_with(b'invalid')

    def test_other_provider_does_not_peek_or_parse(self):
        peek = Mock()
        counts, loads = self.extend({'response_decode': SimpleNamespace(peek=peek),
                                     'transport': SimpleNamespace(decode=object())},
                                    provider='codex')
        self.assertEqual(counts, {'cache_write': 5})
        peek.assert_not_called()
        loads.assert_not_called()
