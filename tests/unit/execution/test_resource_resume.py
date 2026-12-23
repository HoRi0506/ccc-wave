from concurrent.futures import Future, wait
from contextlib import ExitStack, contextmanager
import importlib
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Event, Lock, Thread
from types import SimpleNamespace
import unittest
from unittest import mock


def load():
    # Bind the RUNTIME copy first: the flat copy below has no compiled library beside it.
    native = importlib.import_module('native_metrics')
    if not (Path(native.__file__).resolve().parents[2] / 'target/ccc-shared').is_dir():
        raise RuntimeError(f'native_metrics is outside the test runtime: {native.__file__}')
    temporary = tempfile.TemporaryDirectory()
    try:
        root = next(p for p in Path(__file__).resolve().parents if (p / 'wave').is_dir())
        for source in (root / 'wave').rglob('*.py'):
            if not source.name.startswith('__'):
                shutil.copyfile(source, Path(temporary.name) / source.name)
        with mock.patch.dict(sys.modules), mock.patch.object(sys, 'path', [temporary.name, *sys.path]):
            for name in ('dependencies', 'dispatch_signal', 'ready_queue', 'queue_host',
                         'queue_callbacks'):
                sys.modules.pop(name, None)
            deps = importlib.import_module('dependencies')
            signal = importlib.import_module('dispatch_signal')
        return deps, signal
    finally:
        temporary.cleanup()


dependencies, signal = load()


class ResourceResumeTest(unittest.TestCase):
    def setUp(self):
        self.available, self.busy, self.level, self.capacity = False, True, 2, 1
        self.attempts, self.watches, self.displays = 0, [], []
        self.wake, self.release_on_show, self.on_show = True, False, None
        self.reviewing = None
        self.peers = SimpleNamespace(lock=Lock(), cancel=Event())
        self.slot_fn = self.slot
        modules = {
            'memory_pressure': SimpleNamespace(mac_level=lambda: self.level),
            'runner_lock': SimpleNamespace(busy=lambda folder: self.busy),
            'session_capacity': SimpleNamespace(extra_slot=self.slot_fn),
            'wait_display': SimpleNamespace(show=self.show),
            'resource_watch': SimpleNamespace(watch=self.watch),
        }
        for patcher in (mock.patch.dict(sys.modules, modules),
                        mock.patch.object(signal.sys, 'platform', 'darwin')):
            patcher.start()
            self.addCleanup(patcher.stop)

    @contextmanager
    def slot(self):
        self.attempts += 1
        if self.reviewing is not None:
            self.assertTrue(self.reviewing.wait(3))
        yield self.available

    @contextmanager
    def show(self, peers, lane, reason):
        self.displays.append((peers, lane, reason))
        if self.release_on_show:
            self.available, self.busy, self.capacity, self.level = True, False, 2, 1
        if self.on_show:
            self.on_show()
        yield

    @contextmanager
    def watch(self, reason, notify):
        self.watches.append(reason)
        if self.wake:
            thread = Thread(target=notify)
            thread.start()
            thread.join(3)
            self.assertFalse(thread.is_alive())
        yield

    def gate(self, running, stack, reason='memory', slot=None):
        capacity = (lambda: self.capacity) if reason == 'memory' else (lambda: 2)
        return signal.gate(running, self.peers.cancel, capacity,
                           self.slot_fn if slot is None else slot, stack)

    @staticmethod
    def finish(running, **kwargs):
        future = next(item for item in running if not item.done())
        future.set_result(None)
        return {future}, set(running) - {future}

    def test_resource_hint_is_one_shot_and_gate_is_rechecked(self):
        future, wake = Future(), signal.ReviewSignal()
        running = {future: 7}
        with signal.scheduler_context(self.peers), ExitStack() as stack:
            self.assertIs(self.gate(running, stack), signal.Gate.BLOCKED)
            self.assertIsNone(wake.wait_for(wait, running, True))
            self.assertIs(self.gate(running, stack), signal.Gate.BLOCKED)
            self.assertEqual(wake.wait_for(self.finish, running, True), {future})
        self.assertEqual(self.watches, ['memory'])
        self.assertEqual(self.displays[0], (self.peers, 7, 'memory'))

    def test_linux_refusal_watches_without_probe_and_rechecks_gate(self):
        for released, expected in ((False, signal.Gate.BLOCKED), (True, signal.Gate.OPEN)):
            with self.subTest(released=released):
                self.available, self.capacity, self.release_on_show = False, 1, released
                self.watches.clear()
                future, wake, probe = Future(), signal.ReviewSignal(), mock.Mock(return_value=1)
                running = {future: 3}
                with mock.patch.object(signal.sys, 'platform', 'linux'), \
                        mock.patch.object(sys.modules['memory_pressure'], 'mac_level', probe), \
                        signal.scheduler_context(self.peers), ExitStack() as stack:
                    self.assertIs(self.gate(running, stack), signal.Gate.BLOCKED)
                    self.assertIsNone(wake.wait_for(wait, running, True))
                    self.assertIs(self.gate(running, stack), expected)
                    if not released:
                        self.assertEqual(wake.wait_for(self.finish, running, True), {future})
                probe.assert_not_called()
                self.assertEqual(self.watches, ['memory'])

    def test_normal_unknown_and_unsupported_memory_keep_existing_wait(self):
        for platform, level in (('darwin', 1), ('darwin', None), ('win32', 2)):
            with self.subTest(platform=platform, level=level):
                self.level = level
                future = Future()
                with mock.patch.object(signal.sys, 'platform', platform):
                    with signal.scheduler_context(self.peers), ExitStack() as stack:
                        self.assertIs(self.gate({future: 1}, stack), signal.Gate.BLOCKED)
                        signal.ReviewSignal().wait_for(self.finish, {future: 1}, True)
        self.assertEqual(self.watches, [])

    def test_nonbusy_slot_retries_only_real_slot_once_per_future(self):
        self.busy = False
        future = Future()
        with signal.scheduler_context(self.peers), ExitStack() as stack:
            self.assertIs(self.gate({future: 1}, stack, 'slot'), signal.Gate.BLOCKED)
            self.assertEqual(self.attempts, 2)
            self.assertIs(self.gate({future: 1}, stack, 'slot'), signal.Gate.BLOCKED)
            self.assertEqual(self.attempts, 3)
            signal.ReviewSignal().wait_for(self.finish, {future: 1}, True)
        self.assertEqual(self.watches, [])
        other_slot = mock.Mock(side_effect=self.slot_fn)
        with signal.scheduler_context(self.peers), ExitStack() as stack:
            self.gate({Future(): 1}, stack, 'slot', other_slot)
        self.assertEqual(other_slot.call_count, 1)

    def test_immediate_retry_rechecks_gate_after_slot_release(self):
        self.busy = False
        original = sys.modules['runner_lock'].busy
        def released(folder):
            self.available = True
            return original(folder)
        with mock.patch.object(sys.modules['runner_lock'], 'busy', released):
            with signal.scheduler_context(self.peers), ExitStack() as stack:
                self.assertIs(self.gate({Future(): 1}, stack, 'slot'), signal.Gate.OPEN)
        self.assertEqual(self.attempts, 2)
        self.assertEqual(self.watches, [])

    def test_probe_error_falls_back_without_retry_or_watch(self):
        for reason, module, member in (('memory', 'memory_pressure', 'mac_level'),
                                        ('slot', 'runner_lock', 'busy')):
            future = Future()
            with mock.patch.object(sys.modules[module], member, side_effect=OSError('probe')):
                with self.assertLogs(signal._LOG, 'DEBUG'):
                    with signal.scheduler_context(self.peers), ExitStack() as stack:
                        self.assertIs(self.gate({future: 1}, stack, reason), signal.Gate.BLOCKED)
                        signal.ReviewSignal().wait_for(self.finish, {future: 1}, True)
        self.assertEqual(self.attempts, 1)
        self.assertEqual(self.watches, [])

    def test_completion_failure_and_cancellation_win_during_display(self):
        for outcome in ('complete', 'fail', 'cancel'):
            self.peers.cancel.clear()
            future = Future()
            def change():
                if outcome == 'cancel':
                    self.peers.cancel.set()
                elif outcome == 'fail':
                    future.set_exception(ValueError('worker'))
                else:
                    future.set_result(None)
            self.on_show = change
            with signal.scheduler_context(self.peers), ExitStack() as stack:
                self.gate({future: 1}, stack)
                result = signal.ReviewSignal().wait_for(mock.Mock(), {future: 1}, True)
                self.assertEqual(result, None if outcome == 'cancel' else {future})
                expected = signal.Gate.STOP if outcome == 'cancel' else signal.Gate.COLLECT
                if outcome != 'complete':
                    self.assertIs(self.gate({future: 1}, stack), expected)
        self.assertEqual(self.watches, [])

    def test_mock_lock_and_unsupported_watch_preserve_wait(self):
        self.peers.lock, self.wake = mock.Mock(), False
        future = Future()
        with signal.scheduler_context(self.peers), ExitStack() as stack:
            self.gate({future: 1}, stack)
            self.assertEqual(signal.ReviewSignal().wait_for(self.finish, {future: 1}, True), {future})
        self.assertEqual(self.displays, [])
        self.assertEqual(self.watches, ['memory'])

    def test_direct_calls_and_dispatch_context_restoration(self):
        with ExitStack() as stack:
            self.assertIs(self.gate({Future(): 1}, stack), signal.Gate.BLOCKED)
        self.assertEqual(self.watches, [])
        with signal.scheduler_context(object()):
            previous = signal._scheduler.state
            with mock.patch.object(dependencies, 'run_ready', side_effect=ValueError('run')):
                with self.assertRaises(ValueError):
                    dependencies.dispatch(self.peers, [{}, {}], mock.Mock(), None)
            self.assertIs(signal._scheduler.state, previous)
        self.assertIsNone(signal._scheduler.state)

    def test_release_during_display_resumes_before_review_finishes(self):
        for reason, supported in (('slot', True), ('memory', True), ('memory', False)):
            with self.subTest(reason=reason, supported=supported):
                self.available, self.busy, self.capacity = False, True, 1
                self.level = 2 if supported else 1
                self.release_on_show = supported
                self.watches.clear()
                self.reviewing, second, finished = Event(), Event(), Event()
                overlap = []
                def capacity():
                    self.assertTrue(self.reviewing.wait(3))
                    return self.capacity if reason == 'memory' else 2
                def worker(lane, task):
                    if lane == 1:
                        self.reviewing.set()
                        signal.notify_review()
                        arrived = second.wait(3 if supported else 0.05)
                        finished.set()
                        if supported:
                            self.assertTrue(arrived)
                    else:
                        overlap.append(not finished.is_set())
                        second.set()
                    return {'files': {}}
                with mock.patch.object(dependencies, 'live_capacity', capacity):
                    with mock.patch.object(dependencies, 'extra_slot', self.slot_fn):
                        dependencies.dispatch(self.peers, [{}, {}], worker, None)
                self.assertEqual(overlap, [supported])
                self.assertEqual(self.watches, [reason] if supported else [])


if __name__ == '__main__':
    unittest.main()
