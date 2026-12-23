"""Exercise the durable queue run through the actually compiled Rust driver."""

import ctypes
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import dispatch_signal
import native_metrics
import queue_host

ROOT = Path(__file__).resolve().parents[3]
ENTRY = "ccc_queue_drive"
GRAPH = {1: (), 2: (), 3: (1, 2)}


def _library_name():
    if sys.platform == "darwin":
        return "libdurable_driver.dylib"
    if sys.platform == "win32":
        return "durable_driver.dll"
    return "libdurable_driver.so"


class DurableDriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rustc = shutil.which("rustc")
        if rustc is None:
            raise unittest.SkipTest("rustc is not installed")
        build = tempfile.TemporaryDirectory(prefix="durable-driver-build-")
        cls.addClassCleanup(build.cleanup)
        path = Path(build.name) / _library_name()
        compiled = subprocess.run(
            [
                rustc,
                "--edition=2024",
                "--crate-type",
                "cdylib",
                "src/lib.rs",
                "-o",
                str(path),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        # Only a missing compiler skips; a broken build must stay visible.
        if compiled.returncode != 0:
            raise AssertionError(
                f"rustc exited {compiled.returncode}:\n{compiled.stdout}"
            )
        cls.functions = native_metrics._bind(ctypes.CDLL(str(path)))

    def setUp(self):
        self.assertIn(ENTRY, self.functions)
        original = self.functions[ENTRY]
        # The spy forwards to the real native entry; no result is mocked.
        self.driver = mock.Mock(wraps=original)
        self.driver.argtypes = original.argtypes
        functions = dict(self.functions)
        functions[ENTRY] = self.driver
        patcher = mock.patch.object(native_metrics, "_functions", functions)
        patcher.start()
        self.addCleanup(patcher.stop)

        private = tempfile.TemporaryDirectory(prefix="durable-driver-run-")
        self.addCleanup(private.cleanup)
        self.folder = Path(private.name).resolve()

    def run_graph(self, worker):
        scheduler = types.SimpleNamespace(folder=self.folder)
        with dispatch_signal.scheduler_context(scheduler, assigned=True):
            return queue_host.run_ready(
                dict(GRAPH), {}, worker, threading.Event()
            )

    def test_durable_run_enters_native_driver_once(self):
        launches = []

        def worker(lane, inputs):
            launches.append(lane)
            return 1 + sum(inputs.values())

        results = self.run_graph(worker)

        self.assertEqual(sorted(results), [1, 1, 3])
        self.assertEqual(Counter(launches), Counter({1: 1, 2: 1, 3: 1}))
        self.assertEqual(launches[-1], 3)
        self.assertEqual(self.driver.call_count, 1)
        self.assertTrue((self.folder / "queue.journal").is_file())

    def test_worker_failure_propagates_without_redispatch(self):
        launches = []
        failure = ValueError("lane 1 failed")

        def worker(lane, inputs):
            launches.append(lane)
            if lane == 1:
                raise failure
            return 1 + sum(inputs.values())

        with self.assertRaises(ValueError) as caught:
            self.run_graph(worker)

        self.assertIs(caught.exception, failure)
        counts = Counter(launches)
        self.assertEqual(counts[1], 1)
        # Lane 2 is independent, so it may or may not start before the failure.
        self.assertLessEqual(counts[2], 1)
        self.assertNotIn(3, counts)
        self.assertEqual(self.driver.call_count, 1)


if __name__ == "__main__":
    unittest.main()
