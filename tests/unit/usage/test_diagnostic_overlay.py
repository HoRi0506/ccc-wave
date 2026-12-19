"""Atomic Codex rejection-site overlays, including executable facade spies."""

import sys
from types import SimpleNamespace
import unittest
from unittest import mock

import event_overlay


KEY = 'payload/scripts/cgo_codex.py'
PERF = 'payload/scripts/perf_observe.py'
CALL = ("getattr(__import__('sys').modules.get('response_decode'), "
        "'diagnose', lambda rows, legacy: legacy(rows))")
BEFORE = ('            code = _classify(frames)',
          '                code = _classify(selected)')
AFTER = ('            code = ' + CALL + '(frames, _classify)',
         '                code = ' + CALL + '(selected, _classify)')
SOURCE = '''_PRIOR = {'codex.phase': 2, 'codex.boundary': 1}

def reject(frames, selected, branch=False, phase=False):
    if not branch:
        if True:
            code = _classify(frames)
    else:
        if True:
            if True:
                code = _classify(selected)
    if phase and _PRIOR.get('codex.phase', 0) > _PRIOR.get(code, 0):
        code = 'codex.phase'
    return code
'''


def patched(source=SOURCE):
    for before, after in zip(BEFORE, AFTER):
        source = source.replace(before, after)
    return source


class DiagnosticOverlayTests(unittest.TestCase):
    def test_exact_bytes_mode_and_idempotence(self):
        for newline in ('\n', '\r\n'):
            with self.subTest(newline=repr(newline)):
                source = SOURCE.replace('\n', newline)
                items = {KEY: (source.encode(), 0o640), 'unrelated': (b'untouched', 0o700)}
                event_overlay.apply_diagnostics(items)
                self.assertEqual(items[KEY], (patched(source).encode(), 0o640))
                self.assertEqual(items['unrelated'], (b'untouched', 0o700))
                first = dict(items)
                event_overlay.apply_diagnostics(items)
                self.assertEqual(items, first)
                lines = items[KEY][0].decode().splitlines()
                for before, after in zip(BEFORE, AFTER):
                    self.assertNotIn(before, lines)
                    self.assertEqual(lines.count(after), 1)

    def test_exec_spy_receives_exact_rows_and_classifier(self):
        items = {KEY: (SOURCE.encode(), 0o600)}
        event_overlay.apply_diagnostics(items)
        for branch in (False, True):
            for phase in (False, True):
                with self.subTest(branch=branch, phase=phase):
                    frames, selected = [object()], [object()]
                    legacy = mock.Mock(return_value='legacy')
                    diagnose = mock.Mock(return_value='codex.boundary')
                    namespace = {'_classify': legacy}
                    exec(compile(items[KEY][0], KEY, 'exec'), namespace)
                    module = SimpleNamespace(diagnose=diagnose)
                    with mock.patch.dict(sys.modules, response_decode=module):
                        result = namespace['reject'](frames, selected, branch, phase)
                    self.assertEqual(result, 'codex.phase' if phase else 'codex.boundary')
                    diagnose.assert_called_once_with(selected if branch else frames, legacy)
                    self.assertIs(diagnose.call_args.args[0], selected if branch else frames)
                    legacy.assert_not_called()

    def test_old_or_missing_facade_uses_original_classifier(self):
        items = {KEY: (SOURCE.encode(), 0o600)}
        event_overlay.apply_diagnostics(items)
        for missing in (False, True):
            for branch in (False, True):
                with self.subTest(missing=missing, branch=branch):
                    rows, selected = [], []
                    marker = object()
                    legacy = mock.Mock(return_value=marker)
                    namespace = {'_classify': legacy}
                    exec(compile(items[KEY][0], KEY, 'exec'), namespace)
                    with mock.patch.dict(sys.modules):
                        if missing:
                            sys.modules.pop('response_decode', None)
                        else:
                            sys.modules['response_decode'] = SimpleNamespace()
                        self.assertIs(namespace['reject'](rows, selected, branch), marker)
                    legacy.assert_called_once_with(selected if branch else rows)

    def test_legacy_errors_survive_overlay(self):
        items = {KEY: (SOURCE.encode(), 0o600)}
        event_overlay.apply_diagnostics(items)
        for branch in (False, True):
            with self.subTest(branch=branch):
                error = ValueError('legacy classification')
                legacy = mock.Mock(side_effect=error)
                namespace = {'_classify': legacy}
                exec(compile(items[KEY][0], KEY, 'exec'), namespace)
                with mock.patch.dict(sys.modules, response_decode=SimpleNamespace()):
                    with self.assertRaises(ValueError) as caught:
                        namespace['reject']([], [], branch)
                self.assertIs(caught.exception, error)
                self.assertEqual(legacy.call_count, 1)

    def test_missing_codex_key_rejected_without_touching_observer(self):
        items = {PERF: (b'original observer', 0o600)}
        before = dict(items)
        with self.assertRaises(ValueError):
            event_overlay.apply_diagnostics(items)
        self.assertEqual(items, before)

    def test_drift_and_duplicate_expressions_rejected_atomically(self):
        cases = [('empty', ''), ('mixed', SOURCE.replace(BEFORE[0], AFTER[0]))]
        for index in (0, 1):
            cases.extend([
                ('missing-' + str(index), SOURCE.replace(BEFORE[index], '')),
                ('original-indent-' + str(index), SOURCE.replace(BEFORE[index], BEFORE[index].lstrip())),
                ('patched-indent-' + str(index), patched().replace(AFTER[index], AFTER[index].lstrip())),
                ('original-suffix-' + str(index), SOURCE.replace(BEFORE[index], BEFORE[index] + ' # drift')),
                ('patched-suffix-' + str(index), patched().replace(AFTER[index], AFTER[index] + ' # drift')),
            ])
            for base_name, source in (('original-pair', SOURCE), ('patched-pair', patched())):
                for expression_name, expression in (('original', BEFORE[index]), ('patched', AFTER[index])):
                    extra = '        ' + expression.lstrip() + '\n'
                    cases.append((base_name + '-' + expression_name + '-' + str(index), source + extra))
        for name, source in cases:
            with self.subTest(name=name):
                items = {KEY: (source.encode(), 0o640), 'other': (b'unchanged', 0o600)}
                before = dict(items)
                with self.assertRaises(ValueError):
                    event_overlay.apply_diagnostics(items)
                self.assertEqual(items, before)

    def test_existing_apply_still_requires_only_observer_fixture(self):
        body = b"def observe(events):\n    turns = [e for e in events if e.get('type') == 'turn.completed']\n    return turns\n"
        items = {PERF: (body, 0o640)}
        event_overlay.apply(items)
        self.assertEqual(set(items), {PERF})
        self.assertEqual(items[PERF][1], 0o640)
        first = dict(items)
        event_overlay.apply(items)
        self.assertEqual(items, first)
