"""Two concurrent resource watches keep independent, isolated helpers.

A controlled temporary helper replaces resource_child.py. Each helper records
its interpreter flags, then blocks on its own FIFO and writes the ready byte
only after the test sends it a signal byte. Timeouts are deadlock guards only.
"""

import os
import signal
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

try:
    from wave.execution.capacity.events import resource_watch
except ImportError:
    import resource_watch

_GUARD = 10.0
_HELPER = """\
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
reason = sys.argv[1]
with open(os.path.join(here, reason + ".flags"), "w") as stream:
    stream.write("%d %d %d %d" % (
        sys.flags.isolated,
        sys.flags.no_site,
        sys.flags.dont_write_bytecode,
        "site" in sys.modules,
    ))
with open(os.path.join(here, reason + ".fifo"), "rb") as fifo:
    if fifo.read(1) != b"g":
        os._exit(3)
os.write(1, b"1")
os._exit(0)
"""


def _listeners():
    return sum(1 for thread in threading.enumerate() if thread.name == "resource-watch")


@unittest.skipUnless(
    hasattr(os, "mkfifo")
    and resource_watch._supported("slot")
    and resource_watch._supported("memory"),
    "needs POSIX FIFOs and a supported platform",
)
class WatchIsolationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        helper = os.path.join(self.folder, "helper.py")
        with open(helper, "w", encoding="utf-8") as stream:
            stream.write(_HELPER)
        for reason in ("slot", "memory"):
            os.mkfifo(self._path(reason, "fifo"))
        self.children = {}
        real_popen = subprocess.Popen

        def record(*arguments, **options):
            child = real_popen(*arguments, **options)
            self.children[child.args[-1]] = child
            return child

        for patcher in (
            mock.patch.object(resource_watch, "_CHILD", helper),
            mock.patch.object(resource_watch.subprocess, "Popen", side_effect=record),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _path(self, reason, suffix):
        return os.path.join(self.folder, reason + "." + suffix)

    def _open_writer(self, reason):
        """Open the FIFO writer; this returns only once that helper is blocked."""
        fifo = self._path(reason, "fifo")
        box = {}

        def target():
            box["stream"] = open(fifo, "wb", buffering=0)

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(_GUARD)
        if thread.is_alive():
            # Release the blocked open so the guard thread can finish.
            os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
            thread.join(_GUARD)
            if "stream" in box:
                box["stream"].close()
            self.fail("helper for %s never opened its FIFO" % reason)
        if "stream" not in box:
            self.fail("could not open FIFO for %s" % reason)
        self.addCleanup(box["stream"].close)
        return box["stream"]

    def test_stopping_one_watch_leaves_the_other_running(self):
        fired_slot, fired_memory = threading.Event(), threading.Event()
        before = _listeners()
        with resource_watch.watch("memory", fired_memory.set):
            with resource_watch.watch("slot", fired_slot.set):
                slot_writer = self._open_writer("slot")
                memory_writer = self._open_writer("memory")
                self.assertEqual(_listeners(), before + 2)
            slot, memory = self.children["slot"], self.children["memory"]
            self.assertEqual(slot.returncode, -signal.SIGKILL)
            self.assertTrue(slot.stdout.closed and slot.stdin.closed)
            self.assertFalse(fired_slot.is_set())
            self.assertEqual(_listeners(), before + 1)
            self.assertIsNone(memory.poll())
            slot_writer.close()
            memory_writer.write(b"g")
            self.assertTrue(fired_memory.wait(_GUARD))
        self.assertIn(memory.returncode, (0, -signal.SIGKILL))
        self.assertTrue(memory.stdout.closed and memory.stdin.closed)
        self.assertFalse(fired_slot.is_set())
        self.assertEqual(_listeners(), before)

    def test_each_helper_runs_isolated_without_site(self):
        with resource_watch.watch("slot", lambda: None):
            with resource_watch.watch("memory", lambda: None):
                self._open_writer("slot").close()
                self._open_writer("memory").close()
        self.assertEqual(sorted(self.children), ["memory", "slot"])
        for reason, child in self.children.items():
            self.assertEqual(list(child.args[1:4]), ["-I", "-S", "-B"])
            self.assertEqual(child.args[-1], reason)
            self.assertIsNotNone(child.returncode)
            with open(self._path(reason, "flags"), encoding="utf-8") as stream:
                self.assertEqual(stream.read(), "1 1 1 0")
        self.assertNotEqual(self.children["slot"].pid, self.children["memory"].pid)


if __name__ == "__main__":
    unittest.main()
