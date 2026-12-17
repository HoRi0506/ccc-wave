"""Isolated original/native parity; every process and dashboard I/O is fake."""
import importlib.util
from pathlib import Path
import signal
import sys
from types import SimpleNamespace
import unittest
from unittest import mock
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parents[3]
_DASHBOARD = _ROOT / 'wave' / 'dashboard'
with mock.patch.object(sys, 'path', [str(_DASHBOARD), str(_ROOT / 'wave')] + sys.path):
    with mock.patch.dict(sys.modules, {'dashboard': SimpleNamespace()}):
        _spec = importlib.util.spec_from_file_location(
            '_test_handoff_viewer', _DASHBOARD / 'viewer_upgrade.py')
        viewer_upgrade = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(viewer_upgrade)
        import handoff_steps as bridge
        from usage import native_metrics as native

_VIEWER = ('http://127.0.0.1:8765/#secret', '/isolated/socket')
_OLD = Path('/isolated/build-old/ccc_dashboard')


def original(fd, old, viewer, pid, io):
    """Original handoff, with its globals supplied by the isolated I/O fixture."""
    dashboard = io.dashboard
    url, endpoint = viewer
    addr = io.urlsplit(url)
    if not dashboard._lock(fd) or dashboard.shared_viewer() != viewer:
        return False
    root = io.SCRIPTS.parent
    if (root.parent / 'current').resolve() != root or not dashboard._server():
        return False
    state = io.idle(url, False)
    if state is None or not io.saved(fd, addr.fragment, state):
        return False
    if io.owner(old, endpoint, addr.port) != pid or io.idle(url, False) != state:
        return False
    if io.sys.platform == 'linux':
        from linux_listener import retire
        retire(pid, old, endpoint, addr.port)
    else:
        io.os.kill(pid, io.signal.SIGTERM)
    for _ in range(100):
        if dashboard._probe(endpoint) != 'live':
            break
        io.time.sleep(.02)
    else:
        return False
    key_path = str(io.Path.home().joinpath(*dashboard.SHARED_PARTS, 'key'))
    try:
        if dashboard._recover(endpoint, addr.fragment, key_path):
            io.restore_aliases(state, endpoint)
            return True
    finally:
        if dashboard._probe(endpoint) != 'live':
            dashboard.SERVER = old
            dashboard._recover(endpoint, addr.fragment, key_path)
    return False


def fixture(changes=None, platform='darwin'):
    events = []
    root = mock.MagicMock()
    state = {'entries': [], 'version': 1}
    values = dict(lock=True, viewer=_VIEWER, current=root, server=True,
                  idle=[state, state], saved=True, owner=42, kill=None,
                  retire=None, probe=['gone', 'live'], recover=[True],
                  aliases=None, sleep=None)
    values.update({k: list(v) if isinstance(v, list) else v
                   for k, v in (changes or {}).items()})

    def callback(name):
        def execute(*args):
            events.append((name, args))
            value = values[name]
            if isinstance(value, list):
                value = value.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        return execute

    root.parent.__truediv__.return_value.resolve.side_effect = callback('current')
    dashboard = SimpleNamespace(
        _lock=callback('lock'), shared_viewer=callback('viewer'),
        _server=callback('server'), _probe=callback('probe'),
        _recover=callback('recover'), SHARED_PARTS=('private',), SERVER='new',
        retire=callback('retire'))
    io = SimpleNamespace(
        dashboard=dashboard, SCRIPTS=SimpleNamespace(parent=root),
        Path=SimpleNamespace(home=lambda: Path('/isolated/home')),
        sys=SimpleNamespace(platform=platform, modules=sys.modules),
        os=SimpleNamespace(kill=callback('kill')), signal=signal,
        time=SimpleNamespace(sleep=callback('sleep')), urlsplit=urlsplit,
        idle=callback('idle'), saved=callback('saved'), owner=callback('owner'),
        restore_aliases=callback('aliases'))
    return io, events


class HandoffTests(unittest.TestCase):
    def capture(self, function, changes=None, platform='darwin'):
        io, events = fixture(changes, platform)
        listener = SimpleNamespace(retire=io.dashboard.retire)
        with mock.patch.dict(sys.modules, {'linux_listener': listener}):
            try:
                result = function(7, _OLD, _VIEWER, 42, io)
            except RuntimeError as error:
                result = (type(error), str(error))
        # The mocked root has a different identity in each fixture.
        events = [(name, args) for name, args in events if name != 'current']
        return result, events, io.dashboard.SERVER

    def parity(self, decision, changes=None, platform='darwin'):
        expected = self.capture(original, changes, platform)
        with mock.patch.object(bridge, '_native', side_effect=decision):
            actual = self.capture(bridge.run, changes, platform)
        self.assertEqual(actual, expected)
        return actual

    def scenarios(self):
        return [
            {}, {'lock': False}, {'viewer': None}, {'current': None},
            {'server': False}, {'idle': [None]}, {'saved': False},
            {'owner': 99}, {'idle': [{'entries': []}, {'version': 2}]},
            {'probe': ['live', 'gone', 'live']},
            {'probe': ['live'] * 100},
            {'recover': [False]},
            {'recover': [False, True], 'probe': ['gone', 'dead']},
            {'recover': [RuntimeError('recover'), True],
             'probe': ['gone', 'dead']},
            {'aliases': RuntimeError('aliases'), 'probe': ['gone', 'dead'],
             'recover': [True, True]},
            {'aliases': RuntimeError('aliases')},
            {'probe': [RuntimeError('probe')]},
            {'kill': RuntimeError('retire')},
            {'recover': [False, RuntimeError('rollback')],
             'probe': ['gone', 'dead']},
        ]

    def test_pure_fallback_matches_original(self):
        for changes in self.scenarios():
            with self.subTest(changes=changes):
                self.parity(lambda *args: None, changes)
        self.parity(lambda *args: None, platform='linux')

    def test_invalid_decisions_cannot_bypass_preflight(self):
        for invalid in (-1, None, True, 5, 9, 999, '5'):
            for changes in ({'lock': False}, {'server': False},
                            {'saved': False}, {'owner': 99}):
                with self.subTest(invalid=invalid, changes=changes):
                    _, events, _ = self.parity(lambda *args: invalid, changes)
                    self.assertFalse(any(n in ('kill', 'retire') for n, _ in events))

    def test_invalid_or_missing_after_retirement_never_replays(self):
        for invalid in (-1, None, True, 1, 5, 9, 999, '7'):
            def decision(step, outcome, count):
                if step >= bridge.RETIRE:
                    return invalid
                return bridge._pure(step, outcome, count)
            for changes in self.scenarios()[9:]:
                with self.subTest(invalid=invalid, changes=changes):
                    _, events, _ = self.parity(decision, changes)
                    self.assertEqual(sum(n == 'kill' for n, _ in events), 1)
            self.parity(decision, platform='linux')

    def test_native_exceptions_fall_back_at_current_step(self):
        def broken(*args):
            raise RuntimeError('native unavailable')
        self.parity(broken, {'probe': ['live', 'gone', 'live']})

    def test_public_wrapper_uses_adapter(self):
        io, events = fixture()
        modules = {viewer_upgrade.__name__: viewer_upgrade,
                   'handoff_steps': bridge, 'usage.native_metrics': native}
        with mock.patch.multiple(viewer_upgrade, **vars(io)):
            with mock.patch.dict(sys.modules, modules):
                with mock.patch.object(bridge, '_native', return_value=None):
                    self.assertTrue(viewer_upgrade.handoff(7, _OLD, _VIEWER, 42))
        self.assertEqual(sum(name == 'kill' for name, _ in events), 1)

    def test_built_abi_matches_original(self):
        if native.call('ccc_handoff', bridge.START, 1, 0) is None:
            self.skipTest('built ccc_handoff ABI unavailable')
        for changes in self.scenarios():
            with self.subTest(changes=changes):
                self.parity(lambda *args: native.call('ccc_handoff', *args), changes)
        self.parity(lambda *args: native.call('ccc_handoff', *args), platform='linux')
        for args in ((9, 1, 0), (10, 1, 0), (0, 0, 0), (6, 1, 100),
                     (6, 1, -1), (1, 1, 1), (1, 2, 0)):
            self.assertEqual(native.call('ccc_handoff', *args), -1)

    def test_older_library_preserves_every_required_binding(self):
        if native._ctypes is None:
            self.skipTest('ctypes unavailable')
        library = SimpleNamespace(**{
            name: (lambda *args: 17) for name in native._SCALAR_ARITY})
        library.ccc_sum = lambda *args: 17
        functions = native._bind(library)
        with mock.patch.object(native, '_functions', functions):
            self.assertTrue(native.available())
            self.assertIsNone(native.call('ccc_handoff', 0, 1, 0))
            for name, arity in native._SCALAR_ARITY.items():
                self.assertEqual(native.call(name, *([0] * arity)), 17)
            array = (native._ctypes.c_int64 * 4)(1, 2, 3, 4)
            self.assertEqual(native.call('ccc_sum', 0, 1, array), 17)


if __name__ == '__main__':
    unittest.main()
