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
import queue_callbacks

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
        self.functions = dict(self.functions)
        self.functions[ENTRY] = self.driver
        patcher = mock.patch.object(native_metrics, "_functions", self.functions)
        patcher.start()
        self.addCleanup(patcher.stop)

        private = tempfile.TemporaryDirectory(prefix="durable-driver-run-")
        self.addCleanup(private.cleanup)
        self.folder = Path(private.name).resolve()

    def run_graph(self, worker, *, assigned=True):
        if not assigned:
            return queue_callbacks.run_ready(
                dict(GRAPH), {}, worker, threading.Event()
            )
        scheduler = types.SimpleNamespace(folder=self.folder)
        with dispatch_signal.scheduler_context(scheduler, assigned=True):
            return queue_callbacks.run_ready(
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

    def test_nonassigned_graph_uses_driver_once_without_journal(self):
        launches = []

        def worker(lane, inputs):
            launches.append(lane)
            return 1 + sum(inputs.values())

        results = self.run_graph(worker, assigned=False)

        self.assertEqual(sorted(results), [1, 1, 3])
        self.assertEqual(Counter(launches), Counter({1: 1, 2: 1, 3: 1}))
        self.assertEqual(launches[-1], 3)
        self.assertEqual(self.driver.call_count, 1)
        self.assertFalse((self.folder / "queue.journal").exists())

    def test_unavailable_driver_fails_before_worker_without_fallback(self):
        missing_driver = dict(self.functions)
        del missing_driver[ENTRY]
        for label, cached in (("missing driver", missing_driver),
                              ("missing library", None)):
            for assigned in (False, True):
                with self.subTest(state=label, assigned=assigned):
                    worker = mock.Mock()
                    self.driver.reset_mock()
                    with (
                        mock.patch.object(native_metrics, "_functions", cached),
                        mock.patch.object(
                            native_metrics, "_open", return_value=None
                        ) as opener,
                    ):
                        with self.assertRaisesRegex(
                            RuntimeError, r"ccc-wave\s+setup"
                        ):
                            self.run_graph(worker, assigned=assigned)
                    worker.assert_not_called()
                    self.driver.assert_not_called()
                    self.assertTrue(opener.called)

    def test_safe_retry_restores_cached_library_and_missing_driver(self):
        missing_driver = dict(self.functions)
        del missing_driver[ENTRY]
        for label, cached in (("missing library", None),
                              ("missing driver", missing_driver)):
            with self.subTest(state=label):
                launches = []
                self.driver.reset_mock()

                def worker(lane, inputs):
                    launches.append(lane)
                    return 1 + sum(inputs.values())

                calls = mock.Mock()
                with (
                    mock.patch.object(native_metrics, "_functions", cached),
                    mock.patch.object(
                        native_metrics, "_load", wraps=native_metrics._load
                    ) as loader,
                    mock.patch.object(
                        native_metrics, "_open", return_value=self.functions
                    ) as opener,
                ):
                    calls.attach_mock(loader, "load")
                    calls.attach_mock(opener, "open")
                    results = self.run_graph(worker, assigned=False)
                    self.assertIs(
                        native_metrics._functions[ENTRY], self.driver
                    )
                names = [call[0] for call in calls.mock_calls]
                self.assertLess(names.index("load"), names.index("open"))
                opener.assert_called_once()
                self.assertEqual(sorted(results), [1, 1, 3])
                self.assertEqual(
                    Counter(launches), Counter({1: 1, 2: 1, 3: 1})
                )
                self.assertEqual(launches[-1], 3)
                self.assertEqual(self.driver.call_count, 1)
                self.assertFalse((self.folder / "queue.journal").exists())

    def test_assigned_run_rejects_missing_journal_bindings_before_launch(self):
        worker = mock.Mock()
        driver_only = {ENTRY: self.driver}
        with (
            mock.patch.object(native_metrics, "_functions", driver_only),
            mock.patch.object(native_metrics, "_open", return_value=driver_only),
        ):
            with self.assertRaises(RuntimeError):
                self.run_graph(worker)

        worker.assert_not_called()
        self.driver.assert_not_called()
        self.assertFalse((self.folder / "queue.journal").exists())


if __name__ == "__main__":
    unittest.main()
