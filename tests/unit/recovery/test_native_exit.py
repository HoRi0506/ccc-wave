from contextlib import contextmanager, ExitStack, nullcontext
import select
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import exit_notice
import linux_events
import native_metrics


class Queue:
    def __init__(self, pids, fd):
        self.closed = False
        self.control = Mock(side_effect=lambda changes, count: [
            SimpleNamespace(ident=pid) for pid in pids
        ] if changes is None else [])
        if fd is not None:
            self.fileno = Mock(return_value=fd)

    def close(self):
        self.closed = True


@contextmanager
def darwin_wait(pids, result, fd=7, checks=(True, True, False)):
    queue = Queue(pids, fd)
    outstanding = Mock(side_effect=checks)
    with ExitStack() as stack:
        stack.enter_context(patch("sys.platform", "darwin"))
        stack.enter_context(patch.multiple(
            exit_notice.select, kqueue=Mock(return_value=queue), kevent=Mock(),
            KQ_FILTER_PROC=-5, KQ_EV_ADD=1, KQ_EV_ONESHOT=16,
            KQ_NOTE_EXIT=0x80000000, create=True,
        ))
        native = stack.enter_context(patch.object(
            native_metrics, "call", return_value=result,
        ))
        yield lambda: exit_notice.wait_exit(pids, outstanding), queue, native


@contextmanager
def linux_watch(pids, result, events=None, owner=None, paths=()):
    poller = Mock()
    poller.poll.return_value = events or [(70, select.POLLHUP)]
    libc = Mock()
    libc.inotify_init1.return_value = 60
    libc.inotify_add_watch.return_value = 1
    with ExitStack() as stack:
        stack.enter_context(patch.object(
            linux_events.os, "pidfd_open",
            side_effect=range(70, 70 + len(pids)), create=True,
        ))
        stack.enter_context(patch.object(
            linux_events.select, "poll", return_value=poller, create=True,
        ))
        stack.enter_context(patch.object(linux_events.ctypes, "CDLL", return_value=libc))
        closed = stack.enter_context(patch.object(linux_events.os, "close"))
        native = stack.enter_context(patch.object(native_metrics, "call", return_value=result))
        # Dispatch tests deliberately bypass provenance checks for mocked FDs.
        stack.enter_context(patch.object(linux_events, "_native_sources", return_value=True))
        with linux_events.watch(paths=paths, owner=owner, pids=pids) as wait:
            yield wait, poller, native, closed


class NativeExitAdapterTests(unittest.TestCase):
    def test_optional_scalar_and_old_library(self):
        self.assertEqual(native_metrics._OPTIONAL_SCALAR_ARITY["ccc_exit_wait"], 3)
        with patch.object(native_metrics, "_load", return_value={}):
            self.assertIsNone(native_metrics.call("ccc_exit_wait", -1, 70, -1))

    def test_scalar_validation_and_interrupt(self):
        function = Mock(return_value=1)
        with patch.object(native_metrics, "_load", return_value={"ccc_exit_wait": function}):
            self.assertEqual(native_metrics.call("ccc_exit_wait", -1, 70, -1), 1)
            for args in ((-1, True, -1), (-1, 2 ** 63, -1), (-1, 70)):
                self.assertEqual(native_metrics.call("ccc_exit_wait", *args), -1)
            function.assert_called_once_with(-1, 70, -1)
            function.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                native_metrics.call("ccc_exit_wait", -1, 70, -1)


class DarwinNativeExitTests(unittest.TestCase):
    def test_one_and_two_leaders(self):
        for pids, mask in (([41], 1), ([41, 42], 3)):
            with self.subTest(pids=pids), darwin_wait(pids, mask) as (run, queue, native):
                self.assertTrue(run())
                self.assertTrue(queue.closed)
                self.assertEqual(queue.control.call_count, len(pids))
                args = native.call_args.args
                self.assertEqual(args[:2], ("ccc_exit_wait", 7))
                self.assertEqual(set(args[2:]), set(pids) if len(pids) == 2 else {41, -1})

    def test_each_consumed_exit_is_rechecked(self):
        with darwin_wait([41, 42], 0, checks=(True, True, True, False)) as (run, queue, native):
            native.side_effect = [1, 1]
            self.assertTrue(run())
            self.assertEqual(native.call_count, 2)
            self.assertEqual(queue.control.call_count, 2)
            self.assertEqual(native.call_args.args[-1], -1)

    def test_absent_export_and_preconsumption_failure(self):
        for result in (None, -1):
            with self.subTest(result=result), darwin_wait([41], result) as (run, queue, native):
                self.assertTrue(run())
                native.assert_called_once_with("ccc_exit_wait", 7, 41, -1)
                queue.control.assert_called_with(None, 1)
                self.assertTrue(queue.closed)

    def test_legacy_queues_and_unsupported_inputs(self):
        cases = ((None, [41]), (Mock(), [41]), (True, [41]),
                 (2 ** 31, [41]), (7, [2 ** 31]), (7, list(range(41, 50))))
        for fd, pids in cases:
            with self.subTest(pids=pids, fd=fd), darwin_wait(pids, 1, fd) as (run, queue, native):
                self.assertTrue(run())
                native.assert_not_called()
                queue.control.assert_called_with(None, len(pids))

    def test_consumed_invalid_event_never_rewaits(self):
        for result in (-2, 0, 4, "invalid"):
            with self.subTest(result=result), darwin_wait([41], result) as (run, queue, native):
                with self.assertRaises(OSError):
                    run()
                self.assertEqual(queue.control.call_count, 1)
                self.assertTrue(queue.closed)

    def test_interrupt_propagates_and_closes(self):
        with darwin_wait([41], 1) as (run, queue, native):
            native.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                run()
            self.assertTrue(queue.closed)
            self.assertEqual(queue.control.call_count, 1)

    def test_descendants_keep_hold(self):
        with darwin_wait([41], 1, checks=(True, True, True)) as (run, queue, native):
            self.assertFalse(run())
            self.assertTrue(queue.closed)
            native.assert_called_once()

    def test_validation_precedes_outstanding(self):
        for pids in ((41,), [True], [1], [41, 41]):
            outstanding = Mock()
            with self.subTest(pids=pids), self.assertRaises(ValueError):
                exit_notice.wait_exit(pids, outstanding)
            outstanding.assert_not_called()


class LinuxNativeExitTests(unittest.TestCase):
    def test_one_and_two_leader_masks_and_fd_lifecycle(self):
        cases = (([41], 1, [41]), ([41, 42], 1, [41]),
                 ([41, 42], 2, [42]), ([41, 42], 3, [41, 42]))
        for pids, mask, expected in cases:
            with self.subTest(mask=mask, pids=pids):
                with linux_watch(pids, mask) as (wait, poller, native, closed):
                    self.assertCountEqual(wait(), expected)
                    native.assert_called_once_with("ccc_exit_wait", -1, 70, 71 if len(pids) == 2 else -1)
                    poller.poll.assert_not_called()
                    self.assertEqual(poller.unregister.call_count, len(expected))
                    closed.assert_not_called()
                self.assertEqual(closed.call_count, len(pids))

    def test_absent_export_and_nonconsuming_fallback(self):
        for result in (None, -1, 0, 4):
            with self.subTest(result=result), linux_watch([41], result) as (wait, poller, native, closed):
                self.assertEqual(wait(), [41])
                self.assertEqual(wait(), [])
                poller.poll.assert_called_once_with()
                poller.unregister.assert_called_once_with(70)
                native.assert_called_once_with("ccc_exit_wait", -1, 70, -1)

    def test_owner_directory_and_nine_leaders_use_legacy(self):
        for pids, owner, paths in ((list(range(41, 50)), None, ()), ([41], 9, ()), ([41], None, ("/watched",))):
            with self.subTest(owner=owner, paths=paths, pids=pids):
                with linux_watch(pids, 1, owner=owner, paths=paths) as (wait, poller, native, closed):
                    self.assertEqual(wait(), [41])
                    native.assert_not_called()
                    poller.poll.assert_called_once_with()
                    poller.unregister.assert_called_once_with(70)

    def test_linux_mocked_sources_never_call_native_library(self):
        with tempfile.TemporaryFile() as stream:
            poller = Mock()
            poller.poll.return_value = [(stream.fileno(), select.POLLHUP)]
            with ExitStack() as stack:
                stack.enter_context(patch.object(linux_events.os, "pidfd_open", return_value=stream.fileno(), create=True))
                stack.enter_context(patch.object(linux_events.select, "poll", return_value=poller, create=True))
                stack.enter_context(patch.object(linux_events.os, "close"))
                native = stack.enter_context(patch.object(native_metrics, "call"))
                with linux_events.watch(pids=[41]) as wait:
                    self.assertEqual(wait(), [41])
                    self.assertEqual(wait(), [])
                native.assert_not_called()
                poller.poll.assert_called_once_with()
                poller.unregister.assert_called_once_with(stream.fileno())

    def test_native_errors_and_interrupts_do_not_clear(self):
        for failure in (OSError, KeyboardInterrupt):
            with self.subTest(failure=failure):
                with linux_watch([41], -2) as (wait, poller, native, closed):
                    if failure is KeyboardInterrupt:
                        native.side_effect = KeyboardInterrupt
                    with self.assertRaises(failure):
                        wait()
                    poller.poll.assert_not_called()
                closed.assert_called_once_with(70)

    def test_descendants_keep_hold_after_last_fd(self):
        with linux_watch([41], 1) as (wait, poller, native, closed):
            with patch.object(linux_events, "watch", return_value=nullcontext(wait)):
                self.assertFalse(linux_events.wait_exit([41], Mock(return_value=True)))
            native.assert_called_once()
            poller.unregister.assert_called_once_with(70)
