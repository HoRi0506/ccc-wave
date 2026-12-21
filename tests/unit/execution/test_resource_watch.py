import fcntl
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

EVENTS = Path("wave/execution/capacity/events")
LIMIT = 15


def _flatten(target):
    """Copy the modules side by side, as the installer lays them out."""
    for parent in Path(__file__).resolve().parents:
        if (parent / EVENTS / "resource_watch.py").is_file():
            for source in (parent / "wave").rglob("*.py"):
                if not source.name.startswith("__"):
                    shutil.copyfile(source, target / source.name)
            return
    raise RuntimeError("wave sources not found")


def _load(folder, name):
    spec = importlib.util.spec_from_file_location(f"flat_{name}", folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _listeners():
    return [item for item in threading.enumerate() if item.name == "resource-watch"]


def _join_listeners():
    for listener in _listeners():
        listener.join(LIMIT)


class FlatCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.flat = Path(temporary.name).resolve()
        _flatten(cls.flat)
        cls.watch = _load(cls.flat, "resource_watch")
        cls.child = _load(cls.flat, "resource_child")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        folder = self.home / "Library/Application Support/CCC/parallel-slot"
        folder.mkdir(parents=True, mode=0o700)
        self.lock = folder / ".runner.lock"
        self.make_lock()
        self.patch(mock.patch.dict(os.environ, {"HOME": str(self.home)}))
        self.calls, self.children = [], []
        self.notified = threading.Event()
        real = subprocess.Popen

        def spawn(*args, **kwargs):
            self.children.append(real(*args, **kwargs))
            return self.children[-1]

        self.patch(mock.patch.object(subprocess, "Popen", side_effect=spawn))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_lock(self):
        self.lock.touch(mode=0o600)
        self.lock.chmod(0o600)

    def notify(self):
        self.calls.append(1)
        self.notified.set()

    def hold(self):
        descriptor = os.open(self.lock, os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return descriptor

    def assert_clean(self):
        self.assertEqual(len(self.children), 1)
        self.assertIsNotNone(self.children[0].returncode)
        self.assertTrue(self.children[0].stdin.closed)
        self.assertTrue(self.children[0].stdout.closed)
        self.assertEqual(_listeners(), [])


class SlotWatchTest(FlatCase):
    def test_release_notifies_once_and_leaves_lock_free(self):
        descriptor = self.hold()
        with self.watch.watch("slot", self.notify):
            self.assertFalse(self.notified.wait(0.5))
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            self.assertTrue(self.notified.wait(LIMIT))
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.calls, [1])
        self.assert_clean()

    def test_early_exit_reaps_blocked_helper(self):
        self.hold()
        with self.watch.watch("slot", self.notify):
            self.assertIsNone(self.children[0].poll())
        self.assertEqual(self.calls, [])
        self.assert_clean()

    def test_body_exception_propagates_after_cleanup(self):
        self.hold()
        with self.assertRaisesRegex(KeyError, "body"):
            with self.watch.watch("slot", self.notify):
                raise KeyError("body")
        self.assert_clean()

    def failing_notify(self):
        self.notify()
        raise RuntimeError("consumer")

    def test_notify_exception_is_raised_on_exit(self):
        with self.assertRaisesRegex(RuntimeError, "consumer"):
            with self.watch.watch("slot", self.failing_notify):
                self.assertTrue(self.notified.wait(LIMIT))
        self.assert_clean()

    def test_body_exception_wins_and_notify_exception_is_logged(self):
        with self.assertLogs(self.watch._LOG, "ERROR"):
            with self.assertRaisesRegex(KeyError, "body"):
                with self.watch.watch("slot", self.failing_notify):
                    self.assertTrue(self.notified.wait(LIMIT))
                    raise KeyError("body")

    def test_damaged_lock_never_notifies(self):
        other = self.home / "other"
        damages = {
            "mode": lambda: self.lock.chmod(0o644),
            "hardlink": lambda: os.link(self.lock, other),
            "symlink": lambda: self.lock.symlink_to(self.lock.rename(other)),
            "missing": self.lock.unlink,
        }
        for name, damage in damages.items():
            with self.subTest(name):
                self.children.clear()
                for path in (self.lock, other):
                    path.unlink(missing_ok=True)
                self.make_lock()
                damage()
                with self.watch.watch("slot", self.notify):
                    self.assertGreater(self.children[0].wait(LIMIT), 0)
                    _join_listeners()
                self.assertEqual(self.calls, [])
                self.assert_clean()

    def test_only_exact_output_is_success(self):
        script = self.home / "helper.py"
        for output, expected in (("", 0), ("x", 0), ("11", 0), ("1", 1)):
            with self.subTest(output=output):
                self.calls.clear()
                script.write_text(f"import os; os.write(1, {output.encode()!r})")
                with mock.patch.object(self.watch, "_CHILD", str(script)):
                    with self.watch.watch("slot", self.notify):
                        _join_listeners()
                self.assertEqual(len(self.calls), expected)

    def test_helper_exits_when_parent_pipe_closes(self):
        self.hold()
        command = [sys.executable, "-I", "-B", self.watch._CHILD, "slot"]
        pipe = subprocess.PIPE
        with subprocess.Popen(command, stdin=pipe, stdout=pipe) as helper:
            try:
                helper.stdin.close()
                self.assertEqual(helper.wait(LIMIT), 0)
                self.assertEqual(helper.stdout.read(), b"")
            finally:
                helper.kill()

    def test_unsupported_is_noop(self):
        cases = (("slot", "win32"), ("memory", "win32"), ("unknown", "darwin"))
        for reason, platform in cases:
            fake = SimpleNamespace(platform=platform, executable=sys.executable)
            with self.subTest(reason), mock.patch.object(self.watch, "sys", fake):
                with self.watch.watch(reason, self.notify):
                    self.assertEqual(self.children, [])
        self.assertEqual(self.calls, [])

    def test_spawn_failure_keeps_body_running(self):
        entered = []
        with mock.patch.object(subprocess, "Popen", side_effect=OSError("spawn")):
            with self.watch.watch("slot", self.notify):
                entered.append(1)
        self.assertEqual((entered, self.calls), ([1], []))


class MemoryChildTest(FlatCase):
    def start_wait(self, level):
        self.patch(mock.patch.object(self.child.sys, "platform", "darwin"))
        library = mock.MagicMock()
        library.dispatch_source_create.return_value = 42
        register = library.dispatch_source_set_registration_handler_f
        library.dispatch_resume.side_effect = lambda _: register.call_args[0][1](None)
        checked = threading.Event()
        reader = mock.Mock(side_effect=[level])

        def mac_level():
            library.dispatch_resume.assert_called_once_with(42)
            checked.set()
            return reader()

        pressure = SimpleNamespace(mac_level=mac_level)
        self.patch(mock.patch.dict(sys.modules, {"memory_pressure": pressure}))
        self.patch(mock.patch.object(self.child.ctypes, "CDLL", return_value=library))
        self.patch(mock.patch.object(self.child, "_pressure_type", return_value=7))
        thread = threading.Thread(target=self.child.wait_memory, daemon=True)
        thread.start()
        self.assertTrue(checked.wait(LIMIT))
        return library, thread

    def test_normal_level_after_registration_returns(self):
        library, thread = self.start_wait(1)
        thread.join(LIMIT)
        self.assertFalse(thread.is_alive())
        self.assertEqual(library.dispatch_source_create.call_args[0][:3], (7, 0, 1))

    def test_other_levels_wait_for_event(self):
        for level in (2, None, OSError):
            with self.subTest(level), mock.patch.object(self.child, "print", create=True):
                library, thread = self.start_wait(level)
                thread.join(0.2)
                self.assertTrue(thread.is_alive())
                library.dispatch_source_set_event_handler_f.call_args[0][1](None)
                thread.join(LIMIT)
                self.assertFalse(thread.is_alive())
