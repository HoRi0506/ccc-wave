import ctypes
import errno
import importlib.util
import os
import select
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

EVENTS = Path("wave/execution/capacity/events")


def _load(folder, name):
    spec = importlib.util.spec_from_file_location(f"linux_test_{name}", folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FlatCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.flat = Path(temporary.name).resolve()
        for parent in Path(__file__).resolve().parents:
            if (parent / EVENTS / "linux_memory_wake.py").is_file():
                for source in (parent / "wave").rglob("*.py"):
                    if not source.name.startswith("__"):
                        shutil.copyfile(source, cls.flat / source.name)
                break
        else:
            raise RuntimeError("wave sources not found")
        cls.wake = _load(cls.flat, "linux_memory_wake")

    def patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result


class MemoryWaitTest(FlatCase):
    def setUp(self):
        self.order = []
        self.levels = [1, 2]
        self.capacity = mock.Mock(side_effect=self.read_capacity)
        self.ancestors = mock.Mock(return_value=["team", ""])
        self.patch(mock.patch.dict(sys.modules, {
            "memory_pressure": SimpleNamespace(live_capacity=self.capacity),
            "cgroup_path": SimpleNamespace(ancestors=self.ancestors),
        }))
        self.membership = self.patch(mock.patch.object(
            Path, "read_text", return_value="0::/team\n"
        ))
        self.context = mock.MagicMock()
        self.context.__enter__.side_effect = self.register
        self.watch = self.patch(mock.patch.object(
            self.wake, "_watch", return_value=self.context
        ))
        self.event = self.patch(mock.patch.object(
            self.wake, "_wait_event", side_effect=lambda *_: self.order.append("event")
        ))
        self.patch(mock.patch.object(self.wake, "select", SimpleNamespace(
            select=mock.Mock(return_value=([19], [], []))
        )))

    def register(self):
        self.order.append("registered")
        return 19, {7}

    def read_capacity(self):
        self.order.append("capacity")
        return self.levels.pop(0)

    def test_low_event_free(self):
        self.wake.wait_memory()
        self.assertEqual(self.order, ["registered", "capacity", "event", "capacity"])
        self.ancestors.assert_called_once_with("0::/team\n")
        self.watch.assert_called_once_with(["team", ""])
        self.event.assert_called_once_with(19, {7})
        self.context.__exit__.assert_called_once_with(None, None, None)

    def test_already_free_still_registers_first(self):
        self.levels = [2]
        self.wake.wait_memory()
        self.assertEqual(self.order, ["registered", "capacity"])
        self.event.assert_not_called()

    def test_invalid_membership_and_ancestor_limit(self):
        for paths in ([], [""] * 66):
            with self.subTest(count=len(paths)):
                self.ancestors.return_value = paths
                with self.assertRaises(OSError):
                    self.wake.wait_memory()
        self.watch.assert_not_called()
        self.capacity.assert_not_called()
        self.ancestors.return_value = [""] * 65
        self.levels = [2]
        self.wake.wait_memory()
        self.watch.assert_called_once_with([""] * 65)

    def test_membership_error_does_not_check_capacity(self):
        self.membership.side_effect = OSError("membership")
        with self.assertRaisesRegex(OSError, "membership"):
            self.wake.wait_memory()
        self.watch.assert_not_called()
        self.capacity.assert_not_called()

    def test_watch_failure_does_not_check_capacity(self):
        self.context.__enter__.side_effect = OSError("watch")
        with self.assertRaisesRegex(OSError, "watch"):
            self.wake.wait_memory()
        self.capacity.assert_not_called()

    def test_unknown_capacity_and_event_failure_exit_context(self):
        for level in (None, 0, 3):
            with self.subTest(level=level):
                self.levels = [level]
                with self.assertRaises(OSError):
                    self.wake.wait_memory()
                self.assertIs(self.context.__exit__.call_args[0][0], OSError)
        self.event.assert_not_called()
        self.levels = [1]
        self.event.side_effect = OSError("event")
        with self.assertRaisesRegex(OSError, "event"):
            self.wake.wait_memory()
        self.assertIs(self.context.__exit__.call_args[0][0], OSError)

    def test_linux_support_and_flat_child_routing(self):
        watch = _load(self.flat, "resource_watch")
        child = _load(self.flat, "resource_child")
        linux = SimpleNamespace(platform="linux")
        with mock.patch.object(watch, "sys", linux):
            self.assertTrue(watch._supported("memory"))
        waiter = mock.Mock()
        with mock.patch.dict(sys.modules, {
            "linux_memory_wake": SimpleNamespace(wait_memory=waiter)
        }), mock.patch.object(child, "sys", linux):
            child.wait_memory()
        waiter.assert_called_once_with()


class EventTest(FlatCase):
    def test_event_validation_and_read_errors(self):
        event = self.wake._EVENT.pack
        valid = event(7, 2, 0, 0)
        invalid = (
            b"", b"x", event(7, 2, 0, 4), event(8, 2, 0, 0),
            event(7, 0, 0, 0), event(-1, 0x4000, 0, 0),
            valid + event(7, 0x8000, 0, 0),
            event(7, 0x400, 0, 0), event(7, 0x800, 0, 0),
            event(7, 0x2000, 0, 0),
        )
        for data in invalid:
            with self.subTest(data=data), mock.patch.object(
                self.wake.os, "read", return_value=data
            ), self.assertRaises(OSError):
                self.wake._wait_event(19, {7})
        with mock.patch.object(self.wake.os, "read", return_value=valid * 2):
            self.wake._wait_event(19, {7})
        with mock.patch.object(self.wake.os, "read", side_effect=OSError("read")):
            with self.assertRaisesRegex(OSError, "read"):
                self.wake._wait_event(19, {7})


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux inotify required")
class LinuxInotifyTest(FlatCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in self.wake._NAMES:
            (self.root / name).write_text("1\n")
        self.patch(mock.patch.object(self.wake, "_ROOT", str(self.root)))

    def assert_closed(self, descriptor):
        with self.assertRaises(OSError) as raised:
            os.fstat(descriptor)
        self.assertEqual(raised.exception.errno, errno.EBADF)

    def test_real_file_event_with_bounded_readiness(self):
        with self.wake._watch([""]) as (descriptor, watches):
            self.assertTrue(os.get_blocking(descriptor))
            self.assertFalse(os.get_inheritable(descriptor))
            (self.root / "memory.high").write_text("2\n")
            ready, _, _ = select.select([descriptor], [], [], 5)
            self.assertEqual(ready, [descriptor])
            self.wake._wait_event(descriptor, watches)
        self.assert_closed(descriptor)

    def assert_registration_failure_closes(self, add_watch=None):
        library = self.wake._libc()
        descriptors = []

        def initialize(flags):
            descriptor = library.inotify_init1(flags)
            descriptors.append(descriptor)
            return descriptor

        fake = SimpleNamespace(
            inotify_init1=initialize,
            inotify_add_watch=add_watch or library.inotify_add_watch,
        )
        with mock.patch.object(self.wake, "_libc", return_value=fake):
            with self.assertRaises(OSError):
                with self.wake._watch([""]):
                    self.fail("failed registration yielded a watch")
        self.assertEqual(len(descriptors), 1)
        self.assertGreaterEqual(descriptors[0], 0)
        self.assert_closed(descriptors[0])

    def test_add_watch_failure_closes(self):
        def fail(*_arguments):
            ctypes.set_errno(errno.EACCES)
            return -1

        self.assert_registration_failure_closes(fail)

    def test_no_existing_files_closes(self):
        for name in self.wake._NAMES:
            (self.root / name).unlink()
        self.assert_registration_failure_closes()

    def test_symlink_file_is_rejected_and_closes(self):
        path = self.root / "memory.high"
        path.unlink()
        path.symlink_to(self.root / "memory.max")
        self.assert_registration_failure_closes()
