"""Prove that event-free memory releases are found by quiet capacity rechecks."""

import queue
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


class PatchCase(unittest.TestCase):
    def patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result


class QuietBackoffTests(PatchCase):
    def setUp(self):
        import linux_memory_wake

        self.wake = linux_memory_wake
        self.levels = []
        self.outcomes = []
        self.timeouts = []
        self.capacity = mock.Mock(side_effect=self.read_capacity)
        # Fakes replace both lazy imports, so no real module can bind a mock.
        self.patch(mock.patch.dict(sys.modules, {
            "memory_pressure": SimpleNamespace(live_capacity=self.capacity),
            "cgroup_path": SimpleNamespace(ancestors=lambda _text: [""]),
        }))
        self.patch(mock.patch.object(
            self.wake, "Path",
            return_value=SimpleNamespace(read_text=lambda encoding: "0::/\n"),
        ))
        self.context = mock.MagicMock()
        self.context.__enter__.return_value = (19, {7})
        self.context.__exit__.return_value = False
        self.patch(mock.patch.object(
            self.wake, "_watch", return_value=self.context
        ))
        self.event = self.patch(mock.patch.object(self.wake, "_wait_event"))
        self.patch(mock.patch.object(
            self.wake, "select", SimpleNamespace(select=self.fake_select)
        ))

    def read_capacity(self):
        level = self.levels.pop(0)
        if isinstance(level, Exception):
            raise level
        return level

    def fake_select(self, readers, writers, errors, timeout):
        self.assertEqual((readers, writers, errors), ([19], [], []))
        self.timeouts.append(timeout)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return (readers if outcome else []), [], []

    def assert_all_consumed(self):
        self.assertEqual(self.levels, [])
        self.assertEqual(self.outcomes, [])
        self.context.__exit__.assert_called_once()

    def test_silence_backs_off_to_cap_and_returns_only_when_free(self):
        self.levels = [1] * 8 + [2]
        self.outcomes = [False] * 8
        self.wake.wait_memory()
        self.assertEqual(self.timeouts, [0.25, 0.5, 1, 2, 4, 4, 4, 4])
        self.event.assert_not_called()
        self.assert_all_consumed()

    def test_valid_event_resets_interval_without_implying_release(self):
        self.levels = [1] * 9 + [2]
        self.outcomes = [False] * 5 + [True, False, True, False]
        self.wake.wait_memory()
        self.assertEqual(
            self.timeouts, [0.25, 0.5, 1, 2, 4, 4, 0.25, 0.5, 0.25]
        )
        self.assertEqual(self.event.call_args_list, [mock.call(19, {7})] * 2)
        self.assert_all_consumed()

    def test_already_free_never_waits(self):
        self.levels = [2]
        self.wake.wait_memory()
        self.assertEqual(self.timeouts, [])
        self.assert_all_consumed()

    def test_unknown_capacity_after_silence_fails(self):
        for level in (None, 0, 3):
            with self.subTest(level=level):
                self.context.__exit__.reset_mock()
                self.levels = [1, level]
                self.outcomes = [False]
                with self.assertRaisesRegex(OSError, "capacity unavailable"):
                    self.wake.wait_memory()
                self.assert_all_consumed()

    def test_capacity_error_after_silence_propagates(self):
        failure = OSError("capacity")
        self.levels = [1, failure]
        self.outcomes = [False]
        with self.assertRaises(OSError) as raised:
            self.wake.wait_memory()
        self.assertIs(raised.exception, failure)
        self.assert_all_consumed()

    def test_select_errors_propagate_without_recheck(self):
        for failure in (OSError("select"), ValueError("descriptor range")):
            with self.subTest(failure=failure):
                self.context.__exit__.reset_mock()
                self.capacity.reset_mock()
                self.levels = [1]
                self.outcomes = [failure]
                with self.assertRaises(type(failure)) as raised:
                    self.wake.wait_memory()
                self.assertIs(raised.exception, failure)
                self.capacity.assert_called_once_with()
                self.event.assert_not_called()
                self.assert_all_consumed()

    def test_invalid_event_propagates_without_recheck(self):
        failure = OSError("invalidated")
        self.event.side_effect = failure
        self.levels = [1]
        self.outcomes = [True]
        with self.assertRaises(OSError) as raised:
            self.wake.wait_memory()
        self.assertIs(raised.exception, failure)
        self.capacity.assert_called_once_with()
        self.assert_all_consumed()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux inotify required")
class LinuxQuietReleaseTests(PatchCase):
    TIMEOUT = 10

    def next_message(self, expected):
        try:
            kind, payload = self.messages.get(timeout=self.TIMEOUT)
        except queue.Empty as error:
            raise AssertionError("Timed out waiting for " + expected) from error
        if kind == "failed":
            raise AssertionError("Waiter failed before " + expected) from payload
        self.assertEqual(kind, expected)
        return payload

    def stop_waiter(self):
        self.stopping.set()
        self.released.set()
        self.thread.join(timeout=2 * self.TIMEOUT)
        self.assertFalse(self.thread.is_alive(), "Waiter did not stop")

    def make_group(self):
        temporary = tempfile.TemporaryDirectory(prefix="linux-quiet-")
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        root = base / "cgroup"
        root.mkdir()
        for path, content in {
            base / "meminfo": "MemTotal: 1000 kB\nMemAvailable: 1000 kB\n",
            base / "membership": "0::/\n",
            root / "memory.current": "95\n",
            root / "memory.max": "100\n",
            root / "memory.high": "max\n",
            root / "memory.events": (
                "low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\noom_group_kill 0\n"
            ),
        }.items():
            path.write_text(content, encoding="utf-8")
        return base, root

    def test_usage_drop_without_watched_write_is_found(self):
        import cgroup_path
        # Loaded before patching: it binds ancestors by name, so a lazy import
        # under the patch would leak the mock into later tests.
        import cgroup_pressure
        import linux_memory_wake as wake
        import memory_pressure

        self.assertIs(cgroup_pressure.ancestors, cgroup_path.ancestors)
        base, root = self.make_group()
        self.messages = queue.Queue()
        self.released = threading.Event()
        self.stopping = threading.Event()
        capacities = []
        intervals = []
        real_hint = wake._wait_hint

        def check_stopping():
            if self.stopping.is_set():
                raise RuntimeError("Waiter cancelled during test cleanup")

        def capacity():
            check_stopping()
            value = memory_pressure.linux_capacity(
                host=base / "meminfo", group=root, membership=base / "membership"
            )
            capacities.append(value)
            return value

        def hint(descriptor, watches, interval):
            self.messages.put(("waiting", list(capacities)))
            if not self.released.wait(self.TIMEOUT):
                raise TimeoutError("Usage drop was not made")
            check_stopping()
            following = real_hint(descriptor, watches, interval)
            intervals.append((interval, following))
            return following

        def run():
            try:
                wake.wait_memory()
            except BaseException as error:
                self.messages.put(("failed", error))
            else:
                self.messages.put(("returned", None))

        self.patch(mock.patch.object(wake, "_ROOT", str(root)))
        self.patch(mock.patch.object(cgroup_path, "ancestors", return_value=[""]))
        self.patch(mock.patch.object(memory_pressure, "live_capacity", capacity))
        self.patch(mock.patch.object(wake, "_wait_hint", hint))
        event = self.patch(mock.patch.object(
            wake, "_wait_event", wraps=wake._wait_event
        ))
        self.thread = threading.Thread(
            target=run, name="linux-quiet-test", daemon=True
        )
        self.thread.start()
        # Registered last, so the waiter stops before any patch is undone.
        self.addCleanup(self.stop_waiter)

        self.assertEqual(self.next_message("waiting"), [1])
        (root / "memory.current").write_text("10\n", encoding="utf-8")
        self.released.set()
        self.next_message("returned")

        self.assertEqual(capacities, [1, 2])
        self.assertEqual(intervals, [(0.25, 0.5)])
        event.assert_not_called()
        self.assertEqual((root / "memory.max").read_text(encoding="utf-8"), "100\n")
        self.assertTrue(self.messages.empty(), "Unexpected additional message")


if __name__ == "__main__":
    unittest.main()
