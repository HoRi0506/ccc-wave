"""Synthetic replay shared by unit tests and the installed-library host."""

import json
import unittest
from unittest.mock import patch

import agent_cost
import native_metrics


_MISSING = object()
_MAX = 2 ** 63 - 1
_EXPORT = 'ccc_claude_cache'


def _raw(detail=_MISSING):
    usage = {
        'input_tokens': 11,
        'cache_read_input_tokens': 2,
        'cache_creation_input_tokens': 7,
        'output_tokens': 5,
    }
    if detail is not _MISSING:
        usage['cache_creation'] = detail
    return json.dumps({'usage': usage}).encode('utf-8')


def _detail(short, hour):
    return {'ephemeral_5m_input_tokens': short, 'ephemeral_1h_input_tokens': hour}


def _split(short, hour, written):
    if any(n < 0 or n > _MAX for n in (short, hour, written)):
        return -1
    total = short + hour
    return hour if total <= _MAX and total == written else -1


def _cases():
    cases = []

    def add(name, detail=_MISSING, *, written=7, previous=_MISSING,
            expected=None, native=None, provider='claude', raw=_MISSING):
        counts = {'input': 20, 'cached': 2, 'cache_write': written, 'output': 5}
        if previous is not _MISSING:
            counts['cache_hour'] = previous
        payload = _raw(detail) if raw is _MISSING else raw
        cases.append((name, provider, payload, counts, expected, native))

    add('missing', expected=_MISSING)
    add('missing preserves hour', previous=3, expected=3)
    add('null', None, expected=_MISSING)
    add('null preserves hour', None, previous=3, expected=3)
    add('mixed', _detail(5, 2), expected=2, native=(5, 2, 7))
    add('five minute', {'ephemeral_5m_input_tokens': 7},
        expected=0, native=(7, 0, 7))
    add('one hour', {'ephemeral_1h_input_tokens': 7},
        expected=7, native=(0, 7, 7))
    add('defaults', {}, written=0, expected=0, native=(0, 0, 0))
    add('default mismatch', {}, native=(0, 0, 7))
    add('mismatch', _detail(5, 1), previous=3, native=(5, 1, 7))
    add('negative short', _detail(-1, 8))
    add('negative hour', _detail(8, -1))
    add('negative written', _detail(0, 0), written=-1, native=(0, 0, -1))
    add('bool short', _detail(True, 6))
    add('bool hour', _detail(6, True))
    add('float short', _detail(5.0, 2))
    add('float hour', _detail(5, 2.0))
    add('null count', _detail(None, 7))
    add('string count', _detail('5', 2))
    add('bool written', _detail(1, 0), written=True, expected=0)
    add('float written', _detail(1, 0), written=1.0, expected=0)
    add('null written', _detail(0, 0), written=None)
    add('string written', _detail(5, 2), written='7')
    add('max short', _detail(_MAX, 0), written=_MAX,
        expected=0, native=(_MAX, 0, _MAX))
    add('max hour', _detail(0, _MAX), written=_MAX,
        expected=_MAX, native=(0, _MAX, _MAX))
    add('overflow', _detail(_MAX, 1), written=_MAX, native=(_MAX, 1, _MAX))
    add('oversized short', _detail(_MAX + 1, 0), written=_MAX + 1, expected=0)
    add('oversized hour', _detail(0, _MAX + 1),
        written=_MAX + 1, expected=_MAX + 1)
    add('oversized exact sum', _detail(_MAX, 1), written=_MAX + 1, expected=1)
    add('oversized written', _detail(5, 2), written=_MAX + 1)
    add('missing written', _detail(5, 2))
    cases[-1][3].pop('cache_write')
    for name, detail in [('list split', []), ('string split', 'bad'),
                         ('scalar split', 7)]:
        add(name, detail, previous=3)
    for name, raw in [('broken JSON', b'{'), ('invalid UTF-8', b'\xff'),
                      ('missing usage', b'{}'), ('list root', b'[]'),
                      ('null usage', b'{"usage":null}'),
                      ('list usage', b'{"usage":[]}')]:
        add(name, raw=raw, previous=3)
    add('non-Claude', _detail(5, 2), provider='codex', expected=_MISSING)
    add('non-Claude malformed', provider='codex', raw=b'{', previous=3, expected=3)
    cases.append(('bad counts', 'claude', _raw(_detail(5, 2)), None, None, None))
    return cases


def _outcome(function, *args):
    try:
        return ('ok', function(*args))
    except Exception as error:
        return ('error', type(error), str(error))


def _snapshot(functions, provider, raw, template):
    counts = dict(template) if isinstance(template, dict) else template
    model = 'claude-opus-5-5' if provider == 'claude' else 'gpt-6.1-sol'
    role = {'provider': provider, 'model': model}
    with patch.object(native_metrics, '_load', return_value=functions):
        extension = _outcome(agent_cost.extend, provider, raw, counts)
        cost = _outcome(agent_cost.estimate, role, counts)
    return counts, extension, cost


def run_replay(functions):
    """Replay against a synthetic or installed native_metrics._load() mapping."""
    check = unittest.TestCase()
    check.assertIsNotNone(functions)
    check.assertIn(_EXPORT, functions)
    export = functions[_EXPORT]
    calls = []

    def tracked(*args):
        calls.append(args)
        result = export(*args)
        check.assertIs(type(result), int)
        check.assertEqual(result, _split(*args))
        return result

    bound = dict(functions)
    bound[_EXPORT] = tracked
    with patch.object(agent_cost, 'call', native_metrics.call):
        for name, provider, raw, template, expected, native in _cases():
            fallback = _snapshot(None, provider, raw, template)
            before = len(calls)
            actual = _snapshot(bound, provider, raw, template)
            check.assertEqual(actual, fallback, name)
            check.assertEqual(calls[before:], [] if native is None else [native], name)
            counts, extension, cost = actual
            if isinstance(counts, dict):
                check.assertEqual(extension, ('ok', None), name)
                if expected is _MISSING:
                    check.assertNotIn('cache_hour', counts, name)
                else:
                    check.assertEqual(counts['cache_hour'], expected, name)
                if name == 'mixed':
                    check.assertEqual(cost, ('ok', 1854))
            else:
                check.assertEqual(extension[:2], ('error', TypeError), name)
    check.assertTrue(calls, 'the actual named export must be invoked')
    return calls


class ClaudeReplayTests(unittest.TestCase):
    def test_synthetic_replay(self):
        run_replay({_EXPORT: _split})

    def test_missing_adapter_and_export(self):
        for functions in (None, {}):
            with self.subTest(functions=functions):
                with patch.object(native_metrics, '_load', return_value=functions):
                    counts = {'cache_write': 7}
                    agent_cost.extend('claude', _raw(_detail(5, 2)), counts)
                    self.assertEqual(counts, {'cache_write': 7, 'cache_hour': 2})
        with patch.object(agent_cost, 'call', None):
            counts = {'cache_write': 7}
            agent_cost.extend('claude', _raw(_detail(5, 2)), counts)
            self.assertEqual(counts, {'cache_write': 7, 'cache_hour': 2})

    def test_inconsistent_native_results(self):
        for result in (-1, 0, 2, 3, True, 2.0, None, 2 ** 64, '2'):
            for hour, expected in ((2, 2), (1, None)):
                with self.subTest(result=result, hour=hour):
                    with patch.object(agent_cost, 'call', return_value=result) as call:
                        counts = {'cache_write': 7}
                        agent_cost.extend('claude', _raw(_detail(5, hour)), counts)
                        self.assertEqual(counts['cache_hour'], expected)
                        call.assert_called_once_with(_EXPORT, 5, hour, 7)

    def test_adapter_argument_error_falls_back(self):
        def broken(*args):
            raise ValueError('synthetic adapter failure')

        with patch.object(native_metrics, '_load', return_value={_EXPORT: broken}):
            counts = {'cache_write': 7}
            agent_cost.extend('claude', _raw(_detail(5, 2)), counts)
            self.assertEqual(counts, {'cache_write': 7, 'cache_hour': 2})


if __name__ == '__main__':
    unittest.main()
