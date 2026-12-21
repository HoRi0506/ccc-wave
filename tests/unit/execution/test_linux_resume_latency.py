"""Exercise real Linux inotify using private simulated cgroup files."""

import contextlib
import queue
import select
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock


@unittest.skipUnless(sys.platform == "linux", "requires Linux inotify")
class LinuxResumeLatencyTests(unittest.TestCase):
    TIMEOUT = 10

    def _next(self, messages, expected, description):
        try:
            kind, payload = messages.get(timeout=self.TIMEOUT)
        except queue.Empty as error:
            raise AssertionError("Timed out waiting for " + description) from error
        if kind == "outcome":
            returned_at, error = payload
            if error is not None:
                raise AssertionError(
                    "Memory waiter failed while waiting for " + description
                ) from error
            if expected != "outcome":
                raise AssertionError("Memory waiter returned before " + description)
            return returned_at
        self.assertEqual(kind, expected, "Unexpected event awaiting " + description)
        return payload

    def _write_limit(self, path, value):
        self.assertEqual(path.stat().st_size, len(value))
        with path.open("r+b", buffering=0) as stream:
            written_at = time.monotonic_ns()
            self.assertEqual(stream.write(value), len(value))
        return written_at

    def _exercise(self, release_before_check):
        import cgroup_path
        # linux_capacity imports this lazily and it binds ancestors by name, so
        # load it before patching or the mock would leak into later tests.
        import cgroup_pressure
        import linux_memory_wake
        import memory_pressure

        original_ancestors = cgroup_path.ancestors

        def assert_original_ancestors():
            self.assertIs(cgroup_path.ancestors, original_ancestors)
            self.assertIs(cgroup_pressure.ancestors, original_ancestors)

        assert_original_ancestors()
        self.addCleanup(assert_original_ancestors)

        with tempfile.TemporaryDirectory(prefix="linux-resume-") as directory:
            base = Path(directory)
            root = base / "cgroup"
            root.mkdir()
            host = base / "meminfo"
            host.write_text(
                "MemTotal: 1000 kB\nMemAvailable: 1000 kB\n",
                encoding="utf-8",
            )
            membership = base / "membership"
            membership.write_text("0::/\n", encoding="utf-8")
            for name, content in {
                "memory.current": "95\n",
                "memory.max": "100\n",
                "memory.high": "max\n",
                "memory.events": (
                    "low 0\nhigh 0\nmax 0\noom 0\n"
                    "oom_kill 0\noom_group_kill 0\n"
                ),
            }.items():
                (root / name).write_text(content, encoding="utf-8")
            limit = root / "memory.max"
            capacities = []
            messages = queue.Queue()
            allow_first_check = threading.Event()
            stopping = threading.Event()
            if not release_before_check:
                allow_first_check.set()
            real_watch = linux_memory_wake._watch
            real_wait_hint = linux_memory_wake._wait_hint

            @contextlib.contextmanager
            def watched(paths):
                with real_watch(paths) as resources:
                    messages.put(("registered", None))
                    if not allow_first_check.wait(self.TIMEOUT):
                        raise TimeoutError("First capacity check was not released")
                    yield resources

            def capacity():
                if stopping.is_set():
                    raise RuntimeError("Waiter cancelled during test cleanup")
                value = memory_pressure.linux_capacity(
                    host=host, group=root, membership=membership
                )
                capacities.append(value)
                return value

            def bounded_hint(fd, watches, interval):
                if stopping.is_set():
                    raise RuntimeError("Waiter cancelled during test cleanup")
                messages.put(("wait", len(capacities)))
                # Require a genuine event so a quiet recheck cannot pass here.
                readable, _, _ = select.select([fd], [], [], self.TIMEOUT)
                if not readable:
                    raise TimeoutError("No kernel inotify event arrived")
                return real_wait_hint(fd, watches, interval)

            def run():
                try:
                    linux_memory_wake.wait_memory()
                except BaseException as error:
                    messages.put(("outcome", (None, error)))
                else:
                    messages.put(("outcome", (time.monotonic_ns(), None)))

            with contextlib.ExitStack() as patches:
                patches.enter_context(
                    mock.patch.object(linux_memory_wake, "_ROOT", str(root))
                )
                ancestors = patches.enter_context(
                    mock.patch.object(cgroup_path, "ancestors", return_value=[""])
                )
                patches.enter_context(
                    mock.patch.object(memory_pressure, "live_capacity", capacity)
                )
                patches.enter_context(
                    mock.patch.object(linux_memory_wake, "_watch", watched)
                )
                patches.enter_context(
                    mock.patch.object(
                        linux_memory_wake, "_wait_hint", bounded_hint
                    )
                )
                thread = threading.Thread(
                    target=run, name="linux-resume-test", daemon=True
                )
                thread.start()
                try:
                    self._next(messages, "registered", "kernel watch registration")
                    if release_before_check:
                        self.assertEqual(capacities, [])
                        released_at = self._write_limit(limit, b"200\n")
                        allow_first_check.set()
                    else:
                        self.assertEqual(
                            self._next(messages, "wait", "initial low observation"),
                            1,
                        )
                        self.assertEqual(capacities, [1])
                        self._write_limit(limit, b"100\n")
                        self.assertEqual(
                            self._next(
                                messages, "wait", "low observation after hint"
                            ),
                            2,
                        )
                        self.assertEqual(capacities, [1, 1])
                        released_at = self._write_limit(limit, b"200\n")
                    returned_at = self._next(
                        messages, "outcome", "waiter completion"
                    )
                finally:
                    stopping.set()
                    allow_first_check.set()
                    try:
                        self._write_limit(limit, b"200\n")
                    finally:
                        thread.join(timeout=2 * self.TIMEOUT)
                        self.assertFalse(thread.is_alive(), "Waiter did not stop")

                ancestors.assert_called()
                expected = [2] if release_before_check else [1, 1, 2]
                self.assertEqual(capacities, expected)
                self.assertTrue(messages.empty(), "Unexpected additional event")
                elapsed_us = (returned_at - released_at) // 1000
                mode = "before-check" if release_before_check else "after-hint"
                print(
                    "linux inotify simulated-cgroup "
                    f"{mode}: release-to-return {elapsed_us} us",
                    flush=True,
                )

    def test_low_hint_then_release(self):
        self._exercise(release_before_check=False)

    def test_release_after_registration_before_first_check(self):
        self._exercise(release_before_check=True)


if __name__ == "__main__":
    unittest.main()
