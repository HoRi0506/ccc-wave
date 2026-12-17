import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_viewer(native, source=False):
    with patch.dict(sys.modules), patch.object(sys, 'path', sys.path[:]):
        sys.modules['dashboard'] = types.ModuleType('dashboard')
        sys.modules['native_metrics'] = None if source else native
        usage = types.ModuleType('usage')
        usage.__path__ = []
        usage.native_metrics = native
        sys.modules['usage'] = usage if source else None
        sys.modules['usage.native_metrics'] = native if source else None
        return load_file('viewer_upgrade', ROOT / 'wave/dashboard/viewer_upgrade.py')


def native_module(call):
    module = types.ModuleType('native_metrics')
    module.call = call
    return module


def row(name, status):
    return [name, '', '', status]


def frame(rows=(), session='s', ident='i', revision=1, demo=False):
    return dict(rows=list(rows), session=session, id=ident, revision=revision, demo=demo)


def snapshot(*frames):
    return {'entries': [{'frame': value} for value in frames]}


def original_busy(snapshot):
    frames = [e['frame'] for e in snapshot['entries'] if not e['frame']['demo']]
    completed = {}
    for value in frames:
        if value.get('session') and any(r[0] == 'result' and r[3] == 'verified'
                                        for r in value['rows']):
            key = value['session'], value['id']
            completed[key] = max(completed.get(key, 0), value['revision'])
    for value in frames:
        key = value.get('session'), value.get('id')
        if completed.get(key, 0) > value.get('revision', 0):
            continue
        rows = value['rows']
        if any(r[3] in ('running', 'reserved', 'saved') for r in rows):
            return True
        started = any(r[0] in ('work', 'review', 'checks', 'final', 'confirm') for r in rows)
        terminal = any(r[3] in ('anchor', 'failed', 'revise') or
                       (r[0] == 'result' and r[3] == 'verified') for r in rows)
        if started and not terminal:
            return True
    return False


def cases():
    work = frame([row('work', 'done')])
    done = frame([row('result', 'verified')], revision=2)
    values = [snapshot(), snapshot(frame()), snapshot(frame([row('plan', 'idle')])),
              snapshot(work), snapshot(work, done), snapshot(done, work),
              snapshot(work, frame(done['rows'], revision=1)),
              snapshot(frame(work['rows'], revision=3), done),
              snapshot(work, frame(done['rows'], session='other', revision=2)),
              snapshot(work, frame(done['rows'], ident='other', revision=2)),
              snapshot(frame(work['rows'], session=None), done),
              snapshot(frame([[]], demo=True))]
    for status in ('running', 'reserved', 'saved'):
        values.append(snapshot(frame([row('result', 'verified'), row('work', status)])))
    for phase in ('work', 'review', 'checks', 'final', 'confirm'):
        values.append(snapshot(frame([row(phase, 'done')])))
        for status in ('anchor', 'failed', 'revise'):
            values.append(snapshot(frame([row(phase, 'done'), row('plan', status)])))
    return values


class NativeBusyTests(unittest.TestCase):
    def assert_parity(self, viewer, values):
        for state in values:
            with self.subTest(state=state):
                expected = original_busy(state)
                self.assertIs(viewer.busy(state), expected)

    def test_native_matches_original(self):
        call = Mock(side_effect=lambda name, a, s, t: int(a or (s and not t)))
        viewer = load_viewer(native_module(call))
        self.assert_parity(viewer, cases())
        self.assertTrue(call.called)
        for args, kwargs in call.call_args_list:
            self.assertEqual(args[0], 'ccc_viewer_busy')
            self.assertTrue(all(type(value) is int for value in args[1:]))
            self.assertEqual(kwargs, {})

    def test_all_boolean_combinations_and_active_short_circuit(self):
        call = Mock(side_effect=lambda name, a, s, t: int(a or (s and not t)))
        viewer = load_viewer(native_module(call))
        for active in (0, 1):
            for started in (0, 1):
                for terminal in (0, 1):
                    rows = []
                    if active:
                        rows.append(row('plan', 'running'))
                    if started:
                        rows.append(row('work', 'done'))
                    if terminal:
                        rows.append(row('plan', 'anchor'))
                    state = snapshot(frame(rows, session=None))
                    self.assertIs(viewer.busy(state), bool(active or (started and not terminal)))
                    flags = (1, 0, 0) if active else (0, started, terminal)
                    call.assert_called_with('ccc_viewer_busy', *flags)
        state = snapshot(frame([row('work', 'running'), []], session=None))
        self.assertIs(viewer.busy(state), True)
        call.assert_called_with('ccc_viewer_busy', 1, 0, 0)

    def test_native_result_is_primary(self):
        viewer = load_viewer(native_module(Mock(return_value=1)))
        self.assertIs(viewer.busy(snapshot(frame())), True)
        viewer._native_metrics.call.return_value = 0
        self.assertIs(viewer.busy(snapshot(frame([row('work', 'running')]))), False)

    def test_invalid_native_results_fall_back(self):
        class IntSubclass(int):
            pass
        for result in (None, -1, 2, True, False, 0.0, 1.0, '1', [], IntSubclass(1)):
            with self.subTest(result=result):
                viewer = load_viewer(native_module(Mock(return_value=result)))
                self.assert_parity(viewer, cases())

    def test_missing_and_raising_native_fall_back(self):
        for native in (None, types.ModuleType('native_metrics'),
                       native_module(Mock(side_effect=RuntimeError('unavailable')))):
            self.assert_parity(load_viewer(native), cases())

    def test_flat_and_source_imports_restore_modules(self):
        native = native_module(Mock(return_value=0))
        for source in (False, True):
            before = dict(sys.modules)
            old_path = sys.path[:]
            viewer = load_viewer(native, source=source)
            self.assertIs(viewer._native_metrics, native)
            self.assertEqual(sys.modules, before)
            self.assertEqual(sys.path, old_path)
            self.assertIs(viewer.busy(snapshot(frame())), False)
            native.call.assert_called_with('ccc_viewer_busy', 0, 0, 0)

    def test_malformed_inputs_keep_original_exceptions(self):
        viewer = load_viewer(native_module(Mock(return_value=0)))
        values = [{}, {'entries': [{}]}, snapshot({}),
                  snapshot(dict(demo=False, session=None, id='i', revision=1)),
                  snapshot(frame([[]])), snapshot(frame([None])),
                  snapshot(frame([row('result', 'verified')], revision='bad'))]
        for state in values:
            with self.subTest(state=state):
                try:
                    original_busy(state)
                except Exception as expected:
                    with self.assertRaises(type(expected)) as actual:
                        viewer.busy(state)
                    self.assertEqual(str(actual.exception), str(expected))
                else:
                    self.fail('fixture must be invalid')

    def test_row_access_order_matches_original(self):
        class TracedRow(list):
            def __getitem__(self, index):
                accesses.append(index)
                return super().__getitem__(index)
        accesses = []
        state = snapshot(frame([TracedRow(row('plan', 'idle')),
                                TracedRow(row('work', 'done'))], session=None))
        expected = original_busy(state)
        order = accesses[:]
        accesses.clear()
        viewer = load_viewer(native_module(Mock(return_value=1)))
        self.assertIs(viewer.busy(state), expected)
        self.assertEqual(accesses, order)

    def test_adapter_symbol_is_optional_and_checks_scalar_arguments(self):
        adapter = load_file('native_metrics', ROOT / 'wave/usage/native_metrics.py')
        self.assertNotIn('ccc_viewer_busy', adapter._SCALAR_ARITY)
        self.assertEqual(adapter._OPTIONAL_SCALAR_ARITY['ccc_viewer_busy'], 3)
        with patch.object(adapter, '_load', return_value={}):
            self.assertIsNone(adapter.call('ccc_viewer_busy', 1, 0, 0))
        function = Mock(return_value=1)
        with patch.object(adapter, '_load', return_value={'ccc_viewer_busy': function}):
            self.assertEqual(adapter.call('ccc_viewer_busy', 1, 0, 0), 1)
            function.assert_called_once_with(1, 0, 0)
            for args in ((True, 0, 0), (1, 0), (1, 0, 0, 0), (2 ** 63, 0, 0)):
                self.assertEqual(adapter.call('ccc_viewer_busy', *args), -1)
            function.assert_called_once_with(1, 0, 0)


if __name__ == '__main__':
    unittest.main()
